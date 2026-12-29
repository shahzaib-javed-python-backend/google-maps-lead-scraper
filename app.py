import argparse
import os

import pandas as pd
import streamlit as st

from scraper import (
    CSV_COLUMNS,
    run_pipeline,
    sanitize_csv_cell,
)

st.set_page_config(
    page_title="B2B Lead Intelligence Dashboard",
    page_icon="📈",
    layout="wide",
)

st.title("B2B Lead Intelligence & Outreach Pipeline")
st.caption(
    "Find local businesses on Google Maps, audit their websites, "
    "and get ready-to-send outreach pitches."
)

# ---------------- Sidebar inputs ----------------
with st.sidebar:
    st.header("Search Settings")
    keywords_text = st.text_area(
        "Keywords (comma-separated)",
        value="Plumber, Emergency plumber",
        height=80,
    )
    cities_text = st.text_area(
        "Cities (comma-separated)",
        value="Sydney NSW, Australia",
        height=80,
    )
    max_leads = st.number_input(
        "Max leads per search",
        min_value=1,
        max_value=200,
        value=5,
        step=1,
    )
    min_reviews = st.number_input(
        "Minimum reviews",
        min_value=0,
        max_value=10000,
        value=3,
        step=1,
    )
    skip_audit = st.checkbox("Skip website audit", value=False)
    proxy = st.text_input(
        "Optional proxy",
        value="",
        placeholder="http://user:pass@ip:port",
    )
    workers = st.slider(
        "Website Audit Concurrency (Workers)",
        min_value=1,
        max_value=15,
        value=8,
        step=1,
        help="Number of websites audited at the same time. Higher is faster.",
    )
    run_clicked = st.button("Run scraper", type="primary", use_container_width=True)


def split_list(text):
    return [item.strip() for item in text.split(",") if item.strip()]


keywords = split_list(keywords_text)
cities = split_list(cities_text)

# ---------------- Session state ----------------
if "leads" not in st.session_state:
    st.session_state.leads = []
if "run_done" not in st.session_state:
    st.session_state.run_done = False
if "run_summary" not in st.session_state:
    st.session_state.run_summary = None

if run_clicked:
    if not keywords or not cities:
        st.error("Enter at least one keyword and one city.")
    else:
        output_name = "web_ui_leads.csv"
        if os.path.exists(output_name):
            try:
                os.remove(output_name)
            except OSError as e:
                st.warning(f"Could not clear old output file: {e}")

        st.session_state.leads = []
        st.session_state.run_done = False
        st.session_state.run_summary = None

        args = argparse.Namespace(
            keywords=keywords,
            cities=cities,
            limit=int(max_leads),
            min_reviews=int(min_reviews),
            output=output_name,
            proxy=(proxy.strip() or None),
            workers=int(workers),
            show_browser=False,
            no_website_scrape=bool(skip_audit),
        )

        progress_bar = st.progress(0, text="Starting...")
        status_area = st.empty()
        leads_area = st.empty()

        def on_progress(pct, message):
            progress_bar.progress(min(100, max(0, int(pct))), text=message)

        def on_lead(record):
            st.session_state.leads.append(record)
            leads_area.caption(f"Leads collected: {len(st.session_state.leads)}")

        try:
            with st.spinner("Scraping Google Maps and auditing websites..."):
                summary = run_pipeline(
                    args,
                    progress_callback=on_progress,
                    lead_callback=on_lead,
                )
            st.session_state.run_summary = summary
            st.session_state.run_done = True
            progress_bar.progress(100, text="Run finished")
            st.success(
                f"Run finished. New leads: {summary['new_leads']}. "
                f"Total leads: {summary['total_leads']}."
            )
        except ValueError as e:
            st.error(str(e))
        except Exception as e:
            st.error(f"Run failed: {e}")

# ---------------- Results ----------------
leads = st.session_state.leads
df = pd.DataFrame(leads)

if df.empty:
    if st.session_state.run_done:
        st.info("The run finished, but no leads matched the filters.")
    else:
        st.info("Set your search settings in the sidebar and click 'Run scraper'.")
        st.subheader("Output fields")
        st.write(", ".join(CSV_COLUMNS))
else:
    total_leads = len(df)
    emails_found = int((df["Email"].fillna("N/A") != "N/A").sum()) if "Email" in df else 0
    high_opp = (
        int((pd.to_numeric(df["Profile Score"], errors="coerce") <= 6).sum())
        if "Profile Score" in df
        else 0
    )

    col1, col2, col3 = st.columns(3)
    col1.metric("Total Leads", total_leads)
    col2.metric("Emails Found", emails_found)
    col3.metric("High-Opportunity Leads (Score <= 6)", high_opp)

    st.subheader("Filter leads")
    f1, f2, f3 = st.columns([1, 1, 2])
    with f1:
        max_score = st.slider(
            "Maximum profile score",
            min_value=0,
            max_value=10,
            value=10,
        )
    with f2:
        only_emails = st.checkbox("Only with email", value=False)
    with f3:
        search_text = st.text_input("Search business name, category, or address", value="")

    filtered = df.copy()
    if "Profile Score" in filtered:
        scores = pd.to_numeric(filtered["Profile Score"], errors="coerce")
        filtered = filtered[scores <= max_score]
    if only_emails and "Email" in filtered:
        filtered = filtered[filtered["Email"].fillna("N/A") != "N/A"]
    if search_text.strip():
        needle = search_text.strip().lower()
        mask = pd.Series(False, index=filtered.index)
        for col in ("Business Name", "Category", "Address", "Search Query"):
            if col in filtered:
                mask = mask | filtered[col].fillna("").astype(str).str.lower().str.contains(needle)
        filtered = filtered[mask]

    st.caption(f"Showing {len(filtered)} of {len(df)} leads")
    st.dataframe(filtered, use_container_width=True, hide_index=True)

    safe_df = filtered.copy()
    for col in safe_df.columns:
        if col != "Phone":
            safe_df[col] = safe_df[col].map(sanitize_csv_cell)
    csv_bytes = safe_df.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Download CSV",
        data=csv_bytes,
        file_name="leads_output.csv",
        mime="text/csv",
        use_container_width=True,
    )
