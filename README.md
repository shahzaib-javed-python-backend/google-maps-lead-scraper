# Automated Google Maps B2B Lead Scraper

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green.svg)
![CI](https://github.com/OWNER/REPO/actions/workflows/ci.yml/badge.svg)

A Python, Playwright, and Streamlit pipeline built to extract clean, verified, and high-intent B2B leads from Google Maps at scale, audit business websites, score their Google Maps profiles, and generate ready-to-send outreach pitches.

> Replace `OWNER/REPO` in the CI badge URL with your GitHub owner and repository name.

---

## Key Features

- **Multi-City & Keyword Looping:** Iterates through combinations of target keywords and cities across any country (configured for Australian service businesses by default).
- **Active Business Filtering:** Skips permanently or temporarily closed listings and filters out inactive profiles based on minimum customer review thresholds.
- **Parallel Website Auditing:** Audits many business websites at the same time with a thread pool, so large runs finish much faster. Google Maps navigation stays sequential and rate-limited.
- **Automated Website Email Extraction:** Visits listed company websites to extract valid contact emails while filtering system and placeholder addresses (`example@`, `test@`, `mysite.com`, etc.).
- **Website Audit & Pain-Point Detector:** Records SSL status, page load time, mobile viewport support, and tracking pixels (Google Analytics and Meta Pixel).
- **Google Maps Profile Health Score (0-10):** Scores each lead and shows where it loses points.
- **Personalized Outreach Pitch:** Generates a cold outreach message for the lead's top pain point.
- **Data Cleaning & Deduplication:** Cleans phone numbers and addresses, and prevents duplicate phone entries across overlapping searches.
- **Crash-Safe Auto-Saving:** Appends verified leads to a CSV file in small batches so progress is not lost during long runs.
- **CLI and Web UI:** Run from the terminal or from a simple Streamlit dashboard.

---

## Tech Stack

- **Python 3** — Core scripting and pipeline orchestration
- **Playwright** — Browser automation and dynamic scrolling
- **Pandas** — Data structuring and batch CSV export
- **Requests & Regex** — Website fetching, email extraction, and text cleaning
- **ThreadPoolExecutor** — Concurrent website auditing
- **Streamlit** — Web dashboard

---

## Architecture: Sequential Maps + Parallel Website Auditing

The pipeline uses a hybrid design to stay fast without triggering Google Maps rate limits or CAPTCHAs:

1. **Sequential Google Maps scraping.** A single Playwright page visits search results and place listings one at a time with human-like random delays. Eligible listings are checked for minimum reviews, closed status, and duplicate phone numbers before any worker starts.
2. **Parallel website auditing.** For each search query, the collected listings are passed to `enrich_records()`. It uses `ThreadPoolExecutor(max_workers=args.workers)` to call `audit_and_enrich_website()` for all websites at the same time. Listings without a website (`N/A`) skip the audit and get default values. Results keep the original lead order, even when a later website finishes first.
3. **Main-thread writes.** Workers only return audit data; they do not touch shared state. The main thread applies the results, calculates scores and outreach pitches, sends UI callbacks, and writes CSV batches with `save_batch()`. This keeps `seen_phones` and file writes thread-safe.

Use `--workers` (default `8`, range `1` to `20`) to set concurrency. More workers reduce total run time for runs with many websites. Keep the value modest if target websites are slow or if your proxy has connection limits. In the Streamlit sidebar, the **Website Audit Concurrency (Workers)** slider controls the same setting from `1` to `15`.

---

## Installation

```bash
pip install -r requirements.txt
playwright install chromium
```

---

## Docker Quickstart

The Docker image uses the official Playwright Python base image, so Chromium and all system libraries are already installed.

```bash
# Build the image
docker build -t maps-lead-scraper .

# Run the Streamlit dashboard on http://localhost:8501
docker run --rm -p 8501:8501 maps-lead-scraper
```

Open `http://localhost:8501` in your browser. The Streamlit app writes `web_ui_leads.csv` inside the container at `/app`. Use the **Download CSV** button in the dashboard to save results to your host.

---

## Running Tests

Tests use `pytest` and cover the pure helper functions in `scraper.py`. They do not need a browser or network access.

```bash
python -m pytest -v
```

The same checks run in GitHub Actions on every push and pull request to `main` (see `.github/workflows/ci.yml`). See `CONTRIBUTING.md` for local setup and code style rules.

---

## Web UI (Streamlit)

```bash
streamlit run app.py
```

In the sidebar, set:

- **Keywords** (comma-separated)
- **Cities** (comma-separated)
- **Max leads per search**
- **Minimum reviews**
- **Skip website audit** (optional)
- **Optional proxy** (optional)
- **Website Audit Concurrency (Workers)** (1 to 15, default 8)

Then click **Run scraper**. The dashboard shows live progress, summary metrics (Total Leads, Emails Found, High-Opportunity Leads with score <= 6), a filterable table, and a **Download CSV** button.

The Web UI always runs headless and writes its working file to `web_ui_leads.csv` in the current directory.

---

## CLI Usage

```bash
python scraper.py
```

With no arguments, the scraper uses the default plumber keywords and Australian cities and writes to `leads_output.csv`.

### CLI Options

| Argument | Description | Default |
|---|---|---|
| `--keywords` | One or more business keywords | Built-in plumber keywords |
| `--cities` | One or more target locations | Built-in Australian cities |
| `--limit` | Maximum leads per keyword-city search | `50` |
| `--min-reviews` | Minimum number of reviews to keep a lead | `3` |
| `--output` | Output CSV filename in the current directory | `leads_output.csv` |
| `--proxy` | Optional HTTP/SOCKS5 proxy URL | None |
| `--workers` | Number of websites audited at the same time (1 to 20) | `8` |
| `--show-browser` | Show the browser window (default is headless) | Off |
| `--no-website-scrape` | Skip website visits for emails, audit, and social links | Off |

### Examples

```bash
# Custom keywords and cities, save to a custom file
python scraper.py --keywords "Dentist" "Orthodontist" --cities "London, UK" "Manchester, UK" --output uk_dentists.csv

# Faster run without website scraping, fewer leads
python scraper.py --keywords "Plumber" --cities "Sydney NSW, Australia" --limit 20 --min-reviews 10 --no-website-scrape

# Run behind a proxy with more website audit workers
python scraper.py --proxy "http://user:pass@ip:port" --output leads_proxy.csv --workers 12

# Watch the browser window (for debugging)
python scraper.py --keywords "Plumber" --cities "Sydney NSW, Australia" --show-browser
```

Headless mode is the default. It uses safe Chromium flags (`--disable-gpu`, `--no-sandbox`, `--disable-dev-shm-usage`) so it is stable on Windows.

---

## Audit & Scoring

### Website Audit Fields

| Field | Values |
|---|---|
| `SSL Active` | `Yes` if the website uses `https://`, else `No` |
| `Load Time (s)` | Response time in seconds, rounded to 2 decimals |
| `Mobile Viewport` | `Yes` if the HTML has a `<meta name="viewport">` tag, else `No` |
| `Tracking Pixels` | `GA`, `Meta Pixel`, `GA, Meta Pixel`, or `None` |

### Profile Score (0-10)

Starts at 10 and deducts points:

| Issue | Deduction |
|---|---|
| Missing website | `-3` |
| Reviews < 10 | `-2` |
| Rating < 4.0 | `-2` |
| Missing email | `-1` |
| No social profiles | `-1` |
| Missing tracking pixels | `-1` |

The final score is clamped between 0 and 10. A score of **6 or lower** marks a high-opportunity lead.

### Personalized Pitch

Each lead gets a `Personalized Pitch` tailored to its top pain point, using the business name and rating. The order is: no website, no SSL, slow site (over 3 seconds), low review count, low rating, no mobile viewport, missing tracking pixels, missing email, no social profiles, then a general intro.

---

## Output Fields

The output matches `sample_output.csv`.

| Column | Description |
|---|---|
| `Scraped At` | Date and time the lead was saved |
| `Search Query` | Keyword and city that found the business |
| `Business Name` | Name of the business |
| `Category` | Business category on Google Maps |
| `Phone` | Cleaned phone number |
| `Email` | Email found on the business website (`N/A` if none) |
| `Website` | Business website URL (`N/A` if none) |
| `Facebook` | Facebook page URL (`N/A` if none) |
| `Instagram` | Instagram profile URL (`N/A` if none) |
| `LinkedIn` | LinkedIn company or profile URL (`N/A` if none) |
| `Rating` | Average customer rating |
| `Reviews` | Number of customer reviews |
| `Address` | Cleaned street address |
| `SSL Active` | `Yes` or `No` |
| `Load Time (s)` | Website load time in seconds, or `N/A` |
| `Mobile Viewport` | `Yes` or `No` |
| `Tracking Pixels` | `GA`, `Meta Pixel`, both, or `None` |
| `Profile Score` | Profile health score from 0 to 10 |
| `Personalized Pitch` | Ready-to-send cold outreach message |

---

## Security & Engineering Guardrails

- **CSV Formula Injection Protection:** Any non-phone cell that starts with `=`, `+`, `-`, `@`, tab, or carriage return is prefixed with `'` before saving. Phone numbers stay in normalized form.
- **SSRF Protection:** Website URLs must use `http` or `https`, and the host must resolve only to public IP addresses. `localhost` and private, loopback, link-local, reserved, multicast, and unspecified ranges are blocked. Redirects are checked again.
- **Memory Guardrail:** Website HTML is streamed and capped at 500 KB (`512 * 1024` bytes) with a 6-second timeout.
- **Path Traversal Protection:** `--output` accepts only a `.csv` filename in the current working directory (`os.path.basename` is applied).
- **Secret Masking:** Proxy passwords are replaced with `***` in logs and console output.
- **Graceful Shutdown:** Pressing Ctrl+C saves the partial batch and closes the browser cleanly.
- **CAPTCHA Detection:** If Google shows "unusual traffic" or a CAPTCHA page, the scraper logs a critical warning, saves `debug_captcha.png`, saves partial results, and stops safely.

---

## Roadmap / Good First Issues

Contributions are welcome. Pick an item from the list below, comment on the related issue, and open a pull request. See `CONTRIBUTING.md` for setup and testing steps.

- [ ] **Google Sheets export** — write leads directly to a Google Sheet in addition to CSV.
- [ ] **HubSpot / CRM webhook integration** — send new leads to a webhook or CRM automatically.
- [ ] **Unit tests for website enrichment** — add tests for `extract_socials_from_html`, `detect_mobile_viewport`, and `detect_tracking_pixels`.
- [ ] **Configurable output columns** — let users choose which fields to export.
- [ ] **Retry and backoff for slow websites** — retry failed website audits without blocking the run.
- [ ] **Docker Compose example** — add a `docker-compose.yml` with a mounted data volume.
- [ ] **Better CLI progress output** — add a `--quiet` flag and cleaner summary output.
- [ ] **More example configurations** — add sample keyword and city lists for other countries and industries.

---

## Contributing

Read `CONTRIBUTING.md` to set up a local environment, run tests, and submit a pull request. Bug reports and feature requests are welcome through the issue templates in `.github/ISSUE_TEMPLATE/`.

---

## License

Released under the MIT License. See `LICENSE`.

---

## Disclaimer

This tool is built for educational and internal B2B research purposes. Users are responsible for complying with applicable data privacy regulations and platform terms of service.
