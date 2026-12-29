import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import ipaddress
import logging
import os
import random
import re
import socket
import sys
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
import pandas as pd
from playwright.sync_api import sync_playwright
import requests

# ================= DEFAULT CONFIGURATION =================
DEFAULT_KEYWORDS = [
    "Plumber",
    "Emergency plumber",
    "Blocked drain plumber",
    "Hot water plumber",
    "Commercial plumber",
]

DEFAULT_CITIES = [
    "Sydney NSW, Australia",
    "Melbourne VIC, Australia",
    "Brisbane QLD, Australia",
    "Perth WA, Australia",
    "Adelaide SA, Australia",
    "Gold Coast QLD, Australia",
    "Canberra ACT, Australia",
    "Newcastle NSW, Australia",
]

LOG_FILE = "scraper_history.log"
MAPS_HOME = "https://www.google.com/maps"
MAX_HTML_BYTES = 512 * 1024  # 500 KB
MAX_REDIRECTS = 3
CAPTCHA_SCREENSHOT = "debug_captcha.png"
DEFAULT_OUTPUT = "leads_output.csv"
DEFAULT_WORKERS = 8
MIN_WORKERS = 1
MAX_WORKERS = 20
CSV_COLUMNS = [
    "Scraped At",
    "Search Query",
    "Business Name",
    "Category",
    "Phone",
    "Email",
    "Website",
    "Facebook",
    "Instagram",
    "LinkedIn",
    "Rating",
    "Reviews",
    "Address",
    "SSL Active",
    "Load Time (s)",
    "Mobile Viewport",
    "Tracking Pixels",
    "Profile Score",
    "Personalized Pitch",
]
# =========================================================

logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    encoding="utf-8",
)

JUNK_EMAIL_DOMAINS = (
    "sentry.io",
    "wixpress.com",
    "example.com",
    "mysite.com",
    "yoursite.com",
    "test.com",
    "sample.com",
    "placeholder.com",
    "domain.com",
    "email.com",
    "google.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
)
JUNK_EMAIL_LOCAL_PREFIXES = (
    "example@",
    "yourname@",
    "test@",
)
JUNK_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.google.com/",
}


class CaptchaDetected(Exception):
    """Raised when Google shows a CAPTCHA or unusual traffic page."""


# ================= CLI ARGUMENTS =================
def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Automated Google Maps B2B Lead Scraper with Email & Social Enrichment"
    )
    parser.add_argument(
        "--keywords",
        nargs="+",
        default=DEFAULT_KEYWORDS,
        help='Target business keywords (e.g., --keywords "Dentist" "Orthodontist")',
    )
    parser.add_argument(
        "--cities",
        nargs="+",
        default=DEFAULT_CITIES,
        help='Target cities/locations (e.g., --cities "London, UK" "Manchester, UK")',
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum leads to scrape per keyword-city search (default: 50)",
    )
    parser.add_argument(
        "--min-reviews",
        type=int,
        default=3,
        help="Minimum customer reviews required to keep a lead (default: 3)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=DEFAULT_OUTPUT,
        help="Output CSV filename in the current directory (default: leads_output.csv)",
    )
    parser.add_argument(
        "--proxy",
        type=str,
        default=None,
        help="Optional HTTP/SOCKS5 proxy URL (e.g., http://user:pass@ip:port)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=(
            "Concurrent website audit workers, between 1 and 20 "
            f"(default: {DEFAULT_WORKERS})"
        ),
    )
    parser.add_argument(
        "--show-browser",
        action="store_true",
        help="Show the browser window (default runs headless)",
    )
    parser.add_argument(
        "--no-website-scrape",
        action="store_true",
        help="Skip visiting business websites for emails and social links",
    )
    args = parser.parse_args()
    try:
        args.workers = validate_workers(args.workers)
    except ValueError as e:
        parser.error(str(e))
    return args


# ================= SECURITY HELPERS =================
def sanitize_csv_cell(value):
    """Prevent CSV formula injection by prefixing risky cells with a quote."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def mask_proxy(proxy):
    """Return a proxy URL with the password hidden."""
    if not proxy:
        return "None"
    try:
        parts = urlsplit(proxy)
        if parts.password is None:
            return proxy
        host = parts.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        if parts.port:
            host = f"{host}:{parts.port}"
        user = parts.username or ""
        netloc = f"{user}:***@{host}" if user else f"***@{host}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception as e:
        logging.debug(f"Proxy mask failed: {e}")
        return "***"


def validate_output_filename(name):
    """Allow only a .csv filename in the current working directory."""
    if not name or not str(name).strip():
        raise ValueError("Output filename is empty.")
    base = os.path.basename(str(name).strip())
    if not base or base in (".", "..") or not base.lower().endswith(".csv"):
        raise ValueError("Output file must be a .csv filename in the current directory.")
    return base


def validate_workers(workers):
    """Return a valid worker count between MIN_WORKERS and MAX_WORKERS."""
    try:
        value = int(workers)
    except (TypeError, ValueError):
        raise ValueError(
            f"Workers must be an integer between {MIN_WORKERS} and {MAX_WORKERS}."
        )
    if value < MIN_WORKERS or value > MAX_WORKERS:
        raise ValueError(
            f"Workers must be between {MIN_WORKERS} and {MAX_WORKERS}."
        )
    return value


def is_public_url(url):
    """Return True only for http/https URLs that resolve to public IP addresses."""
    if not url or not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    host = parts.hostname
    if not host:
        return False
    host_lower = host.lower().rstrip(".")
    if (
        host_lower == "localhost"
        or host_lower.endswith(".localhost")
        or host_lower.endswith(".local")
    ):
        return False
    port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except Exception as e:
        logging.debug(f"DNS resolution failed for {host}: {e}")
        return False
    if not infos:
        return False
    for info in infos:
        ip_str = info[4][0].split("%")[0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local:
            return False
    return True


def fetch_html_limited(url, proxies=None, timeout=6, max_bytes=MAX_HTML_BYTES):
    """Fetch public HTML with SSRF checks, streaming, and a size limit.

    Returns (html, elapsed_seconds, error_message).
    """
    started = time.monotonic()
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not is_public_url(current):
            logging.debug(f"Blocked URL (invalid scheme or non-public host): {current}")
            return None, None, "blocked URL"
        try:
            res = requests.get(
                current,
                headers=REQUEST_HEADERS,
                proxies=proxies,
                timeout=timeout,
                stream=True,
                allow_redirects=False,
            )
        except Exception as e:
            logging.debug(f"Request failed for {current}: {e}")
            return None, None, str(e)

        with res:
            if res.is_redirect and res.headers.get("Location"):
                current = urljoin(current, res.headers["Location"])
                continue

            chunks = []
            total = 0
            try:
                for chunk in res.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    chunks.append(chunk)
                    total += len(chunk)
                    if total >= max_bytes:
                        break
            except Exception as e:
                logging.debug(f"Body read failed for {current}: {e}")
                return None, None, str(e)

            raw = b"".join(chunks)[:max_bytes]
            try:
                html = raw.decode(res.encoding or "utf-8", errors="replace")
            except LookupError:
                html = raw.decode("utf-8", errors="replace")
            elapsed = time.monotonic() - started
            return html, elapsed, None

    logging.debug(f"Too many redirects for {url}")
    return None, None, "too many redirects"


# ================= TEXT / HTML EXTRACTION =================
def clean_text(text):
    if not text or text == "N/A":
        return "N/A"
    cleaned = re.sub(r"[^\w\s\+\-\(\)\.,@:/&]", "", text)
    return " ".join(cleaned.split()).strip()


def clean_phone(text):
    if not text or text == "N/A":
        return "N/A"
    cleaned = re.sub(r"[^\d\+]", "", text)
    return cleaned if len(cleaned) >= 8 else "N/A"


def is_junk_email(email):
    e = email.lower().strip()
    if e.endswith(JUNK_EXTENSIONS):
        return True
    if any(domain in e for domain in JUNK_EMAIL_DOMAINS):
        return True
    if any(e.startswith(prefix) for prefix in JUNK_EMAIL_LOCAL_PREFIXES):
        return True
    return False


def extract_emails_from_html(html):
    raw_emails = re.findall(
        r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", html
    )
    mailto_emails = re.findall(
        r"mailto:([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})",
        html,
        re.IGNORECASE,
    )
    all_emails = set(raw_emails + mailto_emails)

    valid = []
    for e in all_emails:
        e_lower = e.lower().strip()
        if is_junk_email(e_lower):
            continue
        valid.append(e_lower)
    return sorted(list(set(valid)))


def extract_socials_from_html(html):
    socials = {"Facebook": "N/A", "Instagram": "N/A", "LinkedIn": "N/A"}

    fb = re.search(
        r"https?://(?:www\.)?facebook\.com/(?!sharer|share|tr|plugins)[a-zA-Z0-9._-]+",
        html,
        re.IGNORECASE,
    )
    ig = re.search(
        r"https?://(?:www\.)?instagram\.com/(?!p/|reel/|explore/)[a-zA-Z0-9._-]+",
        html,
        re.IGNORECASE,
    )
    li = re.search(
        r"https?://(?:www\.)?linkedin\.com/(?:company|in)/[a-zA-Z0-9._-]+",
        html,
        re.IGNORECASE,
    )

    if fb:
        socials["Facebook"] = fb.group(0)
    if ig:
        socials["Instagram"] = ig.group(0)
    if li:
        socials["LinkedIn"] = li.group(0)

    return socials


def detect_mobile_viewport(html):
    return "Yes" if re.search(
        r"<meta[^>]+name=[\"']viewport[\"']", html, re.IGNORECASE
    ) else "No"


def detect_tracking_pixels(html):
    pixels = []
    has_ga = (
        "gtag(" in html
        or "googletagmanager.com/gtag" in html
        or re.search(r"\bUA-\d+", html) is not None
        or re.search(r"\bG-[A-Z0-9]{4,}", html) is not None
    )
    has_meta = (
        "fbq(" in html
        or "connect.facebook.net" in html
        or "fbevents.js" in html
    )
    if has_ga:
        pixels.append("GA")
    if has_meta:
        pixels.append("Meta Pixel")
    return ", ".join(pixels) if pixels else "None"


# ================= WEBSITE AUDIT & ENRICHMENT =================
def empty_web_data():
    return {
        "Email": "N/A",
        "Facebook": "N/A",
        "Instagram": "N/A",
        "LinkedIn": "N/A",
        "SSL Active": "No",
        "Load Time (s)": "N/A",
        "Mobile Viewport": "No",
        "Tracking Pixels": "None",
    }


def audit_and_enrich_website(url, proxies=None):
    """Fetch the website once and return contact and audit data."""
    result = empty_web_data()
    if not url or url == "N/A":
        return result

    result["SSL Active"] = "Yes" if url.lower().startswith("https://") else "No"

    html, elapsed, error = fetch_html_limited(url, proxies=proxies)
    if html is None:
        logging.debug(f"Website audit skipped for {url}: {error}")
        return result

    result["Load Time (s)"] = round(elapsed, 2)
    result["Mobile Viewport"] = detect_mobile_viewport(html)
    result["Tracking Pixels"] = detect_tracking_pixels(html)
    result.update(extract_socials_from_html(html))

    emails = extract_emails_from_html(html)
    if not emails:
        for slug in ("/contact", "/contact-us"):
            contact_url = urljoin(url, slug)
            if not is_public_url(contact_url):
                continue
            c_html, _, c_err = fetch_html_limited(
                contact_url, proxies=proxies, timeout=5
            )
            if c_html is None:
                logging.debug(f"Contact page fetch failed for {contact_url}: {c_err}")
                continue
            emails = extract_emails_from_html(c_html)
            if emails:
                break

    if emails:
        result["Email"] = ", ".join(emails[:2])
    return result


# ================= SCORING & OUTREACH =================
def _to_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _to_int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def calculate_health_score(record):
    """Return a Google Maps profile score from 0 to 10."""
    score = 10
    website = record.get("Website", "N/A")
    if not website or website == "N/A":
        score -= 3
    if _to_int(record.get("Reviews")) < 10:
        score -= 2
    rating = _to_float(record.get("Rating"))
    if rating is not None and rating < 4.0:
        score -= 2
    email = record.get("Email", "N/A")
    if not email or email == "N/A":
        score -= 1
    socials = [
        record.get(k, "N/A") for k in ("Facebook", "Instagram", "LinkedIn")
    ]
    if all((not s) or s == "N/A" for s in socials):
        score -= 1
    pixels = record.get("Tracking Pixels", "None")
    if not pixels or pixels in ("None", "N/A"):
        score -= 1
    return max(0, min(10, score))


def generate_outreach_pitch(record):
    """Create a short cold outreach message for the top pain point."""
    name = record.get("Business Name") or "your business"
    rating = str(record.get("Rating") or "N/A")
    website = record.get("Website", "N/A")
    reviews = _to_int(record.get("Reviews"))
    rating_num = _to_float(record.get("Rating"))
    ssl = record.get("SSL Active", "No")
    load = _to_float(record.get("Load Time (s)"))
    mobile = record.get("Mobile Viewport", "No")
    pixels = record.get("Tracking Pixels", "None")
    email = record.get("Email", "N/A")
    socials = [record.get(k, "N/A") for k in ("Facebook", "Instagram", "LinkedIn")]

    if not website or website == "N/A":
        return (
            f"Hi {name} team, I found {name} on Google Maps with a {rating}-star "
            "rating, but I could not find a website. A simple website would let "
            "customers call or book you directly and help you win more jobs. "
            "Can I send you a free homepage mockup this week?"
        )
    if ssl == "No":
        return (
            f"Hi {name} team, I noticed your website is not on HTTPS. Browsers "
            f"show a \"Not secure\" warning, and that can cost {name} trust and "
            "enquiries even with your strong rating. I can help you move to HTTPS "
            "quickly. Would a short call this week work?"
        )
    if load is not None and load > 3.0:
        return (
            f"Hi {name} team, your website took about {load:.1f} seconds to load "
            f"for me. Slow pages lose visitors before they see your {rating}-star "
            "service. I can help speed up your site. Would you like a quick review?"
        )
    if reviews < 10:
        return (
            f"Hi {name} team, I found {name} on Google Maps with only {reviews} "
            "reviews. A simple review request flow can add social proof and help "
            "you rank higher in local search. Can I share a short checklist?"
        )
    if rating_num is not None and rating_num < 4.0:
        return (
            f"Hi {name} team, I saw your Google Maps rating is {rating}. "
            "Replying to reviews and adding fresh photos can improve trust and "
            "attract more calls. Could I send you a few practical tips?"
        )
    if mobile == "No":
        return (
            f"Hi {name} team, your website is missing a mobile viewport setting, "
            "so it may look small on phones. Most local searches happen on mobile, "
            "and a quick fix can protect your {rating}-star reputation. "
            "Can I help you fix it?"
        )
    if not pixels or pixels in ("None", "N/A"):
        return (
            f"Hi {name} team, your website has no tracking set up, so you cannot "
            "see which leads become calls. With your {rating}-star profile, a simple "
            "tracking setup would show what brings in customers. Want me to set it up?"
        )
    if not email or email == "N/A":
        return (
            f"Hi {name} team, I could not find a contact email on your website. "
            f"Adding one could help {name} win more enquiries. Can I share a quick fix?"
        )
    if all((not s) or s == "N/A" for s in socials):
        return (
            f"Hi {name} team, your website is solid, but I did not see any social "
            "profiles linked. Social proof can boost trust in your "
            f"{rating}-star service. Would you like a few profile tips?"
        )
    return (
        f"Hi {name} team, I found {name} on Google Maps and checked your website. "
        f"Your {rating}-star profile and site look strong. I help local businesses "
        "like yours get more enquiries online. Would a short call this week work?"
    )


# ================= CSV SAVING =================
def _sanitize_record_for_csv(record):
    clean = {}
    for key, value in record.items():
        if key == "Phone":
            clean[key] = value
        else:
            clean[key] = sanitize_csv_cell(value)
    return clean


def save_batch(leads, filename):
    if not leads:
        return
    safe_leads = [_sanitize_record_for_csv(lead) for lead in leads]
    df_batch = pd.DataFrame(safe_leads)
    df_batch.to_csv(
        filename,
        mode="a",
        header=not os.path.exists(filename),
        index=False,
        encoding="utf-8-sig",
    )


# ================= BROWSER FLOW =================
def check_for_captcha(page, context_label):
    """Raise CaptchaDetected if the current page is a CAPTCHA/block page."""
    try:
        page_text = page.locator("body").inner_text(timeout=5000)
    except Exception as e:
        logging.debug(f"Could not read page text for CAPTCHA check ({context_label}): {e}")
        try:
            page_text = page.content()
        except Exception as e2:
            logging.debug(f"Could not read page HTML for CAPTCHA check: {e2}")
            return False

    lower_text = page_text.lower()
    current_url = ""
    try:
        current_url = (page.url or "").lower()
    except Exception as e:
        logging.debug(f"Could not read page URL: {e}")

    if "/sorry/" in current_url or "unusual traffic" in lower_text or "captcha" in lower_text:
        logging.critical(f"CAPTCHA or unusual traffic page detected ({context_label}).")
        try:
            page.screenshot(path=CAPTCHA_SCREENSHOT)
        except Exception as e:
            logging.debug(f"CAPTCHA screenshot failed: {e}")
        raise CaptchaDetected(f"CAPTCHA detected: {context_label}")
    return False


def search_and_collect_urls(page, query, limit):
    """Search Google Maps for a query and return up to `limit` place URLs."""
    try:
        search_box = page.locator(
            'input#searchboxinput, input[name="q"], input[role="combobox"]'
        ).first
        search_box.wait_for(state="visible", timeout=15000)
        search_box.click()
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        search_box.fill(query)
        time.sleep(0.4)
        page.keyboard.press("Enter")

        page.wait_for_selector('div[role="feed"]', timeout=20000)
        time.sleep(1.5)
    except Exception as e:
        logging.warning(f"Search failed for '{query}': {e}")
        return []

    check_for_captcha(page, f"search '{query}'")

    try:
        feed = page.locator('div[role="feed"]')
        prev_count = 0
        stale_scrolls = 0

        for _ in range(30):
            current_count = page.locator('a[href*="/maps/place/"]').count()
            if current_count >= limit:
                break
            if current_count == prev_count:
                stale_scrolls += 1
                if stale_scrolls >= 3:
                    break
            else:
                stale_scrolls = 0
            prev_count = current_count

            feed.evaluate("el => el.scrollBy(0, 1800)")
            time.sleep(random.uniform(1.0, 1.8))
            if "You've reached the end of the list" in page.content():
                break
    except Exception as e:
        logging.debug(f"Feed scroll stopped early for '{query}': {e}")

    place_urls = []
    try:
        for el in page.locator('a[href*="/maps/place/"]').all():
            href = el.get_attribute("href")
            if href and href not in place_urls:
                place_urls.append(href)
            if len(place_urls) >= limit:
                break
    except Exception as e:
        logging.debug(f"Place URL collection failed for '{query}': {e}")

    return place_urls


def extract_place_details(page, place_url, query, min_reviews, seen_phones):
    """Open one listing sequentially and return a lead record, or None.

    This function only does Google Maps navigation and listing extraction.
    Website auditing is done later in parallel by enrich_records().
    The phone is added to seen_phones before any worker thread starts.
    """
    try:
        page.goto(place_url, timeout=30000)
        page.wait_for_selector("h1.DUwDvf", timeout=10000)
        time.sleep(random.uniform(0.8, 1.4))

        check_for_captcha(page, f"listing {place_url}")

        page_text = page.content()
        if "Permanently closed" in page_text or "Temporarily closed" in page_text:
            return None

        rev_loc = page.locator(
            'div.F7nice span[aria-label*="reviews"], div.F7nice span[aria-label*="review"]'
        )
        reviews_count = 0
        if rev_loc.count() > 0:
            rev_digits = re.sub(r"\D", "", rev_loc.first.inner_text())
            reviews_count = int(rev_digits) if rev_digits else 0
        if reviews_count < min_reviews:
            return None

        phone_loc = page.locator('button[data-item-id^="phone:"]')
        raw_phone = phone_loc.first.inner_text() if phone_loc.count() > 0 else "N/A"
        phone = clean_phone(raw_phone)
        if phone == "N/A" or phone in seen_phones:
            return None

        web_loc = page.locator('a[data-item-id="authority"]')
        website = web_loc.first.get_attribute("href") if web_loc.count() > 0 else "N/A"
        name = clean_text(page.locator("h1.DUwDvf").first.inner_text())

        cat_loc = page.locator('button[jsaction*="category"]')
        category = (
            clean_text(cat_loc.first.inner_text()) if cat_loc.count() > 0 else "N/A"
        )

        addr_loc = page.locator('button[data-item-id="address"]')
        address = (
            clean_text(addr_loc.first.inner_text()) if addr_loc.count() > 0 else "N/A"
        )

        rating_loc = page.locator('div.F7nice span[aria-hidden="true"]')
        rating = (
            clean_text(rating_loc.first.inner_text()) if rating_loc.count() > 0 else "N/A"
        )

        seen_phones.add(phone)

        web_data = empty_web_data()
        return {
            "Scraped At": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Search Query": query,
            "Business Name": name,
            "Category": category,
            "Phone": phone,
            "Email": web_data["Email"],
            "Website": website,
            "Facebook": web_data["Facebook"],
            "Instagram": web_data["Instagram"],
            "LinkedIn": web_data["LinkedIn"],
            "Rating": rating,
            "Reviews": reviews_count,
            "Address": address,
            "SSL Active": web_data["SSL Active"],
            "Load Time (s)": web_data["Load Time (s)"],
            "Mobile Viewport": web_data["Mobile Viewport"],
            "Tracking Pixels": web_data["Tracking Pixels"],
        }
    except CaptchaDetected:
        raise
    except Exception as e:
        logging.debug(f"Failed listing '{place_url}': {e}")
        return None


def enrich_records(records, workers=DEFAULT_WORKERS, proxies=None, skip_website_scrape=False):
    """Audit websites concurrently and return records in the original order.

    Each worker reads one record's Website URL and returns a new web data dict.
    Shared records are updated on the caller thread after all workers finish.
    """
    if not records:
        return []
    worker_count = validate_workers(workers)

    def audit_one(record):
        website = record.get("Website", "N/A")
        if skip_website_scrape or not website or website == "N/A":
            return empty_web_data()
        try:
            return audit_and_enrich_website(website, proxies=proxies)
        except Exception as e:
            logging.debug(f"Website audit failed for {website}: {e}")
            return empty_web_data()

    if skip_website_scrape or worker_count == 1:
        results = [audit_one(record) for record in records]
    else:
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            results = list(executor.map(audit_one, records))

    enriched = []
    for record, web_data in zip(records, results):
        record.update(web_data)
        record["Profile Score"] = calculate_health_score(record)
        record["Personalized Pitch"] = generate_outreach_pitch(record)
        enriched.append(record)
    return enriched


# ================= PIPELINE =================
def run_pipeline(args, progress_callback=None, lead_callback=None):
    """Run the full scrape. Returns a dict with counts."""
    args.output = validate_output_filename(args.output)
    args.workers = validate_workers(getattr(args, "workers", DEFAULT_WORKERS))

    seen_phones = set()
    if os.path.exists(args.output):
        try:
            old_df = pd.read_csv(args.output)
            if "Phone" in old_df.columns:
                seen_phones = set(old_df["Phone"].dropna().astype(str))
        except Exception as e:
            logging.warning(f"Existing CSV read error: {e}")

    initial_count = len(seen_phones)
    search_tasks = [f"{kw} in {city}" for city in args.cities for kw in args.keywords]
    batch_leads = []
    browser = None
    interrupted = False
    captcha_hit = False

    start_msg = (
        f"RUN STARTED | Tasks: {len(search_tasks)} | "
        f"Existing Leads: {initial_count} | Output: {args.output}"
    )
    print(start_msg)
    logging.info(start_msg)

    req_proxies = None
    launch_options = {
        "headless": not args.show_browser,
        "args": ["--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"],
    }
    if args.proxy:
        launch_options["proxy"] = {"server": args.proxy}
        req_proxies = {"http": args.proxy, "https": args.proxy}
        proxy_msg = f"Proxy enabled: {mask_proxy(args.proxy)}"
        print(proxy_msg)
        logging.info(proxy_msg)

    def _report(pct, message):
        if progress_callback:
            try:
                progress_callback(pct, message)
            except Exception as e:
                logging.debug(f"Progress callback failed: {e}")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_options)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            context.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ["image", "media", "font"]
                else route.continue_(),
            )
            page = context.new_page()
            page.goto(MAPS_HOME, timeout=60000)
            check_for_captcha(page, "Google Maps home")
            time.sleep(2)

            for idx, query in enumerate(search_tasks, 1):
                print(f"\n[{idx}/{len(search_tasks)}] Searching: {query}")
                logging.info(f"Query [{idx}/{len(search_tasks)}]: {query}")
                base_pct = int(((idx - 1) / max(len(search_tasks), 1)) * 100)
                _report(base_pct, f"Searching: {query}")

                place_urls = search_and_collect_urls(page, query, args.limit)
                print(f"{len(place_urls)} listings found. Extracting...")

                # Step 1: sequential Maps listing extraction. Phones are
                # deduplicated here, before any worker threads start.
                eligible_records = []
                for place_url in place_urls:
                    record = extract_place_details(
                        page, place_url, query, args.min_reviews, seen_phones
                    )
                    if record:
                        eligible_records.append(record)

                # Step 2: audit websites in parallel. Results keep record order.
                if eligible_records:
                    _report(
                        base_pct,
                        f"Auditing {len(eligible_records)} websites for: {query}",
                    )
                    enriched_records = enrich_records(
                        eligible_records,
                        workers=args.workers,
                        proxies=req_proxies,
                        skip_website_scrape=args.no_website_scrape,
                    )

                    # Step 3: main thread writes batches and sends callbacks.
                    for record in enriched_records:
                        batch_leads.append(record)
                        if lead_callback:
                            try:
                                lead_callback(record)
                            except Exception as e:
                                logging.debug(f"Lead callback failed: {e}")
                        print(
                            f"[{len(seen_phones)}] {record['Business Name']} | "
                            f"{record['Phone']} | Email: {record['Email']} | "
                            f"Score: {record['Profile Score']}"
                        )
                        if len(batch_leads) >= 10:
                            save_batch(batch_leads, args.output)
                            batch_leads = []

                page.goto(MAPS_HOME, timeout=60000)
                check_for_captcha(page, "Google Maps home after search")
                time.sleep(1.5)
    except KeyboardInterrupt:
        interrupted = True
        msg = "Interrupted by user. Saving partial results..."
        print(f"\n{msg}")
        logging.warning(msg)
    except CaptchaDetected as e:
        captcha_hit = True
        msg = f"Stopped safely: {e}. Screenshot saved to {CAPTCHA_SCREENSHOT}."
        print(f"\n{msg}")
        logging.critical(msg)
    except Exception as e:
        logging.error(f"Pipeline error: {e}")
        print(f"ERROR: {e}")
    finally:
        try:
            save_batch(batch_leads, args.output)
        except Exception as e:
            logging.error(f"Failed to save final batch: {e}")
        if browser is not None:
            try:
                browser.close()
            except Exception as e:
                logging.debug(f"Browser close failed: {e}")

    new_leads_added = len(seen_phones) - initial_count
    end_msg = (
        f"RUN COMPLETED | New Leads Added: {new_leads_added} | "
        f"Total Leads in '{args.output}': {len(seen_phones)}"
    )
    print(f"\n{end_msg}")
    logging.info(end_msg)
    _report(100, end_msg)
    return {
        "new_leads": new_leads_added,
        "total_leads": len(seen_phones),
        "output": args.output,
        "interrupted": interrupted,
        "captcha": captcha_hit,
    }


def main():
    args = parse_arguments()
    try:
        args.output = validate_output_filename(args.output)
    except ValueError as e:
        logging.error(f"Invalid output filename: {e}")
        print(f"ERROR: {e}")
        sys.exit(1)
    run_pipeline(args)


if __name__ == "__main__":
    main()
