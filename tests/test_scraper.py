import socket
import threading
import time

import pytest

import scraper
from scraper import (
    calculate_health_score,
    clean_phone,
    enrich_records,
    extract_emails_from_html,
    generate_outreach_pitch,
    is_public_url,
    sanitize_csv_cell,
    validate_workers,
)


# ================= CSV FORMULA INJECTION =================
@pytest.mark.parametrize(
    "value",
    [
        "=SUM(A1:A10)",
        "+1-555-0100",
        "-2+3",
        "@evil",
        "\t=cmd",
        "\r=cmd",
    ],
)
def test_sanitize_csv_cell_prefixes_risky_values(value):
    result = sanitize_csv_cell(value)
    assert result == "'" + value
    assert result.startswith("'")


@pytest.mark.parametrize("value", ["Plumber", "123 Main St", "https://a.com", "", "N/A"])
def test_sanitize_csv_cell_leaves_safe_values(value):
    assert sanitize_csv_cell(value) == value


def test_sanitize_csv_cell_ignores_non_strings():
    assert sanitize_csv_cell(None) is None
    assert sanitize_csv_cell(42) == 42
    assert sanitize_csv_cell(3.5) == 3.5


# ================= PHONE NORMALIZATION =================
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+61 2 1234 5678", "+61212345678"),
        ("(02) 1234-5678", "0212345678"),
        ("0412 345 678", "0412345678"),
        ("+1 (555) 123-4567", "+15551234567"),
    ],
)
def test_clean_phone_normalizes_valid_numbers(raw, expected):
    assert clean_phone(raw) == expected


@pytest.mark.parametrize("raw", ["12345", "12 34 56", "   ", "", "N/A", None])
def test_clean_phone_rejects_short_or_missing_numbers(raw):
    assert clean_phone(raw) == "N/A"


# ================= EMAIL EXTRACTION =================
def test_extract_emails_from_html_finds_valid_and_mailto():
    html = """
    <html><body>
      <p>Contact us at info@acme-plumbing.com.au for a quote.</p>
      <a href="mailto:sales@acme-plumbing.com.au">Sales</a>
      <a href="MAILTO:JOBS@ACME-PLUMBING.COM.AU">Jobs</a>
    </body></html>
    """
    emails = extract_emails_from_html(html)
    assert emails == [
        "info@acme-plumbing.com.au",
        "jobs@acme-plumbing.com.au",
        "sales@acme-plumbing.com.au",
    ]


def test_extract_emails_from_html_filters_junk():
    html = """
    <html><body>
      <p>example@example.com</p>
      <p>test@real-business.com</p>
      <p>yourname@real-business.com</p>
      <p>someone@sentry.io</p>
      <p>team@wixpress.com</p>
      <p>logo@mysite.com</p>
      <p>hero@site.com.png</p>
      <p>hello@real-business.com</p>
    </body></html>
    """
    emails = extract_emails_from_html(html)
    assert emails == ["hello@real-business.com"]


def test_extract_emails_from_html_deduplicates_case():
    html = "info@acme.com INFO@ACME.COM <a href='mailto:Info@Acme.com'>mail</a>"
    assert extract_emails_from_html(html) == ["info@acme.com"]


def test_extract_emails_from_html_returns_empty_for_no_emails():
    assert extract_emails_from_html("<html><body>No contacts here.</body></html>") == []


# ================= HEALTH SCORE =================
def _ideal_record():
    return {
        "Business Name": "Acme Plumbing",
        "Website": "https://acme.com",
        "Rating": "4.8",
        "Reviews": 120,
        "Email": "info@acme.com",
        "Facebook": "https://facebook.com/acme",
        "Instagram": "https://instagram.com/acme",
        "LinkedIn": "https://linkedin.com/company/acme",
        "Tracking Pixels": "GA",
        "SSL Active": "Yes",
        "Load Time (s)": 1.2,
        "Mobile Viewport": "Yes",
    }


def test_calculate_health_score_perfect_profile():
    assert calculate_health_score(_ideal_record()) == 10


def test_calculate_health_score_deducts_all_issues():
    record = {
        "Website": "N/A",
        "Reviews": 2,
        "Rating": "3.2",
        "Email": "N/A",
        "Facebook": "N/A",
        "Instagram": "N/A",
        "LinkedIn": "N/A",
        "Tracking Pixels": "None",
    }
    # 10 - 3 - 2 - 2 - 1 - 1 - 1 = 0
    assert calculate_health_score(record) == 0


def test_calculate_health_score_partial_deductions():
    record = _ideal_record()
    record["Email"] = "N/A"
    record["Tracking Pixels"] = "None"
    # 10 - 1 - 1 = 8
    assert calculate_health_score(record) == 8


def test_calculate_health_score_handles_missing_fields():
    assert calculate_health_score({}) == 2


# ================= OUTREACH PITCH =================
def test_generate_outreach_pitch_targets_missing_website():
    record = _ideal_record()
    record["Website"] = "N/A"
    pitch = generate_outreach_pitch(record)
    assert "could not find a website" in pitch
    assert "Acme Plumbing" in pitch


def test_generate_outreach_pitch_targets_no_ssl():
    record = _ideal_record()
    record["SSL Active"] = "No"
    pitch = generate_outreach_pitch(record)
    assert "HTTPS" in pitch
    assert "Acme Plumbing" in pitch


def test_generate_outreach_pitch_targets_slow_load_time():
    record = _ideal_record()
    record["Load Time (s)"] = 5.4
    pitch = generate_outreach_pitch(record)
    assert "5.4 seconds" in pitch


def test_generate_outreach_pitch_targets_low_reviews():
    record = _ideal_record()
    record["Reviews"] = 4
    pitch = generate_outreach_pitch(record)
    assert "only 4 reviews" in pitch


def test_generate_outreach_pitch_targets_low_rating():
    record = _ideal_record()
    record["Reviews"] = 50
    record["Rating"] = "3.5"
    pitch = generate_outreach_pitch(record)
    assert "3.5" in pitch
    assert "Replying to reviews" in pitch


def test_generate_outreach_pitch_targets_missing_mobile_viewport():
    record = _ideal_record()
    record["Mobile Viewport"] = "No"
    pitch = generate_outreach_pitch(record)
    assert "mobile viewport" in pitch


def test_generate_outreach_pitch_targets_missing_tracking_pixels():
    record = _ideal_record()
    record["Tracking Pixels"] = "None"
    pitch = generate_outreach_pitch(record)
    assert "tracking" in pitch.lower()


def test_generate_outreach_pitch_targets_missing_email():
    record = _ideal_record()
    record["Email"] = "N/A"
    pitch = generate_outreach_pitch(record)
    assert "contact email" in pitch


def test_generate_outreach_pitch_targets_missing_socials():
    record = _ideal_record()
    record["Facebook"] = "N/A"
    record["Instagram"] = "N/A"
    record["LinkedIn"] = "N/A"
    pitch = generate_outreach_pitch(record)
    assert "social" in pitch.lower()


def test_generate_outreach_pitch_fallback_for_strong_profile():
    pitch = generate_outreach_pitch(_ideal_record())
    assert "Acme Plumbing" in pitch
    assert "short call" in pitch


def test_generate_outreach_pitch_uses_default_business_name():
    pitch = generate_outreach_pitch({"Website": "N/A"})
    assert "your business" in pitch


# ================= SSRF URL VALIDATION =================
@pytest.mark.parametrize(
    "url",
    [
        "http://localhost",
        "http://localhost:8080/admin",
        "https://app.localhost",
        "http://printer.local",
        "http://127.0.0.1",
        "https://127.0.0.1:443/path",
        "http://10.0.0.5",
        "http://172.16.0.1",
        "http://192.168.1.1",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://[fe80::1]/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "not a url",
        "",
        None,
    ],
)
def test_is_public_url_blocks_private_and_invalid(url):
    assert is_public_url(url) is False


def test_is_public_url_allows_public_ip(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
        ],
    )
    assert is_public_url("https://example.com/page") is True


def test_is_public_url_blocks_host_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 80))],
    )
    assert is_public_url("https://internal.example.com") is False


def test_is_public_url_blocks_when_any_resolved_ip_is_private(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.10", 80)),
        ],
    )
    assert is_public_url("https://mixed.example.com") is False


# ================= PARALLEL WEBSITE ENRICHMENT =================
def _lead(name, website):
    return {
        "Business Name": name,
        "Website": website,
        "Phone": "+61400000000",
        "Reviews": 25,
        "Rating": "4.6",
        "Email": "N/A",
        "Facebook": "N/A",
        "Instagram": "N/A",
        "LinkedIn": "N/A",
        "SSL Active": "No",
        "Load Time (s)": "N/A",
        "Mobile Viewport": "No",
        "Tracking Pixels": "None",
    }


def test_enrich_records_preserves_order_and_handles_mixed_urls(monkeypatch):
    seen_threads = []
    audited_urls = []

    def fake_audit(url, proxies=None):
        seen_threads.append(threading.current_thread().name)
        audited_urls.append(url)
        if "slow" in url:
            time.sleep(0.08)
        else:
            time.sleep(0.01)
        data = scraper.empty_web_data()
        data["Email"] = f"info@{url.split('://', 1)[-1]}"
        data["SSL Active"] = "Yes"
        data["Load Time (s)"] = 0.5
        return data

    monkeypatch.setattr(scraper, "audit_and_enrich_website", fake_audit)

    records = [
        _lead("Slow Co", "https://slow-example.com"),
        _lead("No Site One", "N/A"),
        _lead("Fast Co", "https://fast-example.com"),
        _lead("No Site Two", "N/A"),
    ]

    result = enrich_records(records, workers=4)

    # All input records are returned in the same order.
    assert [r["Business Name"] for r in result] == [
        "Slow Co",
        "No Site One",
        "Fast Co",
        "No Site Two",
    ]
    # Each URL keeps its own audit data, even when a later one finishes first.
    assert result[0]["Email"] == "info@slow-example.com"
    assert result[2]["Email"] == "info@fast-example.com"
    # Missing websites are skipped safely and get default audit values.
    assert result[1]["Email"] == "N/A"
    assert result[3]["Email"] == "N/A"
    assert result[1]["SSL Active"] == "No"
    assert audited_urls == [
        "https://slow-example.com",
        "https://fast-example.com",
    ]
    # Audits run on worker threads, not the main thread.
    assert any(name != "MainThread" for name in seen_threads)
    # Scores and pitches are filled for every lead.
    assert all("Profile Score" in r for r in result)
    assert all("Personalized Pitch" in r for r in result)


def test_enrich_records_handles_audit_error_safely(monkeypatch):
    def fake_audit(url, proxies=None):
        if "broken" in url:
            raise RuntimeError("network down")
        data = scraper.empty_web_data()
        data["Email"] = "info@good-example.com"
        return data

    monkeypatch.setattr(scraper, "audit_and_enrich_website", fake_audit)
    records = [
        _lead("Broken Co", "https://broken-example.com"),
        _lead("Good Co", "https://good-example.com"),
        _lead("No Site", "N/A"),
    ]

    result = enrich_records(records, workers=3)

    assert [r["Business Name"] for r in result] == [
        "Broken Co",
        "Good Co",
        "No Site",
    ]
    assert result[0]["Email"] == "N/A"
    assert result[1]["Email"] == "info@good-example.com"
    assert result[2]["Email"] == "N/A"


def test_enrich_records_skips_websites_when_disabled(monkeypatch):
    def fail_audit(url, proxies=None):
        raise AssertionError("audit should not run when website scraping is skipped")

    monkeypatch.setattr(scraper, "audit_and_enrich_website", fail_audit)
    records = [_lead("Shop", "https://shop-example.com")]

    result = enrich_records(records, workers=4, skip_website_scrape=True)

    assert result[0]["Email"] == "N/A"
    assert result[0]["Website"] == "https://shop-example.com"


@pytest.mark.parametrize("workers", [1, 8, 20])
def test_validate_workers_accepts_valid_range(workers):
    assert validate_workers(workers) == workers


@pytest.mark.parametrize("workers", [0, -1, 21, None, "abc"])
def test_validate_workers_rejects_invalid_values(workers):
    with pytest.raises(ValueError):
        validate_workers(workers)


def test_is_public_url_blocks_when_dns_fails(monkeypatch):
    def raise_gaierror(*args, **kwargs):
        raise socket.gaierror("name not known")

    monkeypatch.setattr(socket, "getaddrinfo", raise_gaierror)
    assert is_public_url("https://does-not-resolve.example") is False
