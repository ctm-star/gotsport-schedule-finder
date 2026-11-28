
import re
import time
from io import BytesIO
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup

st.set_page_config(
    page_title="GotSport Schedule Finder",
    page_icon="⚽",
    layout="wide"
)

st.title("⚽ GotSport Schedule Finder")
st.caption("Find and organize tournament games across divisions.")

DEFAULT_URL = "https://system.gotsport.com/org_event/events/54578"

with st.sidebar:
    st.header("Search settings")
    event_url = st.text_input("GotSport event URL", DEFAULT_URL)
    venue_filter = st.text_input("Venue filter (optional)", "A-Borges")
    future_only = st.checkbox("Future games only", True)
    st.caption("Leave venue blank to include all venues.")

def get_page(url):
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; ScheduleFinder/1.0)"
    }
    response = requests.get(
        url, headers=headers, timeout=25
    )
    response.raise_for_status()

    if "javascript" in response.text[:3000].lower() and \
       "challenge" in response.text[:5000].lower():
        raise RuntimeError(
            "GotSport returned a browser verification page."
        )

    return response.text

def discover_links(html, base_url, event_id):
    soup = BeautifulSoup(html, "lxml")
    found = set()

    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"])
        parsed = urlparse(url)

        if parsed.hostname != "system.gotsport.com":
            continue

        if f"/org_event/events/{event_id}" not in parsed.path:
            continue

        if url.split("#")[0] != base_url.split("#")[0]:
            found.add(url.split("#")[0])

    return sorted(found)

def normalize_name(value):
    return re.sub(r"\s+", " ", str(value)).strip().lower()

def extract_tables(html, page_url):
    results = []

    try:
        tables = pd.read_html(html)
    except ValueError:
        return results

    for table in tables:
        table.columns = [
            str(c).strip().lower() for c in table.columns
        ]

        columns = list(table.columns)

        def find_column(words):
            for col in columns:
                if any(word in col for word in words):
                    return col
            return None

        date_col = find_column(["date"])
        time_col = find_column(["time"])
        home_col = find_column(["home"])
        away_col = find_column(["away", "visitor", "opponent"])
        venue_col = find_column(["venue", "field", "location"])
        division_col = find_column(["division", "bracket"])
        status_col = find_column(["status"])

        if not date_col or not (home_col or away_col):
            continue

        for _, row in table.iterrows():
            date_value = row.get(date_col, "")
            parsed_date = pd.to_datetime(
                date_value, errors="coerce"
            )

            if pd.isna(parsed_date):
                continue

            results.append({
                "Date": parsed_date,
                "Time": row.get(time_col, "") if time_col else "",
                "Division": row.get(division_col, "") if division_col else "",
                "Home Team": row.get(home_col, "") if home_col else "",
                "Away Team": row.get(away_col, "") if away_col else "",
                "Venue": row.get(venue_col, "") if venue_col else "",
                "Status": row.get(status_col, "") if status_col else "",
                "Source": page_url
            })

    return results

def scan_event(url):
    match = re.search(r"/events/(\d+)", url)

    if not match:
        raise ValueError("That does not look like a valid GotSport event URL.")

    event_id = match.group(1)
    root = f"https://system.gotsport.com/org_event/events/{event_id}"

    html = get_page(root)
    links = discover_links(html, root, event_id)

    pages = {root}
    pages.update(links)

    # Keep the initial scan bounded and report what was checked.
    pages = list(pages)[:60]

    games = []
    errors = []

    progress = st.progress(0)
    status = st.empty()

    for index, page in enumerate(pages):
        status.write(f"Scanning page {index + 1} of {len(pages)}")

        try:
            page_html = html if page == root else get_page(page)
            games.extend(extract_tables(page_html, page))
        except Exception as exc:
            errors.append(f"{page}: {exc}")

        progress.progress((index + 1) / len(pages))
        time.sleep(0.5)

    progress.empty()
    status.empty()

    if not games:
        raise RuntimeError(
            "No recognizable match tables were found. "
            "GotSport may be rendering the schedule with JavaScript "
            "or using a different page structure."
        )

    df = pd.DataFrame(games)
    df = df.drop_duplicates()

    return df, len(pages), errors

if st.button("🔎 Find Games", type="primary", use_container_width=True):
    try:
        if urlparse(event_url).hostname != "system.gotsport.com":
            st.error("Please enter a valid GotSport event URL.")
            st.stop()

        with st.spinner("Discovering divisions and scanning schedules..."):
            df, page_count, errors = scan_event(event_url)

        st.session_state["games"] = df
        st.session_state["pages"] = page_count
        st.session_state["errors"] = errors
        st.success("Schedule scan completed.")

    except Exception as exc:
        st.error(str(exc))
        st.info(
            "If GotSport requires JavaScript or browser verification, "
            "we will upgrade the scraper to use a supported browser-based "
            "extraction method."
        )

if "games" in st.session_state:
    df = st.session_state["games"].copy()

    st.subheader("Schedule results")

    st.metric("Games extracted", len(df))
    st.metric("Pages scanned", st.session_state["pages"])

    if venue_filter.strip():
        df = df[
            df["Venue"].astype(str).str.contains(
                venue_filter, case=False, na=False
            )
        ]

    if future_only:
        today = pd.Timestamp.now().normalize()
        df = df[df["Date"] >= today]

    df = df.sort_values("Date")

    st.metric("Games matching filters", len(df))

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True
    )

    csv = df.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download CSV",
        csv,
        "gotsport_schedule.csv",
        "text/csv"
    )

    excel = BytesIO()
    df.to_excel(excel, index=False)

    st.download_button(
        "Download Excel",
        excel.getvalue(),
        "gotsport_schedule.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    errors = st.session_state.get("errors", [])
    if errors:
        with st.expander(f"Pages with errors ({len(errors)})"):
            for error in errors:
                st.write(error)
