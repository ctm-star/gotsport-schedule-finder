
import re
import io
import sys
import subprocess
from datetime import datetime
from urllib.parse import urlparse, urljoin, parse_qs

import pandas as pd
import streamlit as st
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

st.set_page_config(
    page_title="GotSport Schedule Finder",
    page_icon="⚽",
    layout="wide"
)

st.title("⚽ GotSport Schedule Finder")
st.caption("Automatically collect and combine GotSport club schedules.")

# --------------------------------------------------
# SETTINGS
# --------------------------------------------------

DEFAULT_URL = "https://system.gotsport.com/org_event/events/54578"

st.sidebar.header("Event settings")

event_url = st.sidebar.text_input(
    "GotSport Event URL",
    DEFAULT_URL
)

future_only = st.sidebar.checkbox(
    "Future games only",
    value=True
)

st.sidebar.caption(
    "All downloaded report columns will be available as filters."
)

# --------------------------------------------------
# BROWSER SETUP
# --------------------------------------------------

def start_browser():
    subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=True,
        timeout=240
    )

    pw = sync_playwright().start()

    browser = pw.chromium.launch(
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"]
    )

    return pw, browser


def check_verification(page):
    text = page.locator("body").inner_text(timeout=10000).lower()

    phrases = [
        "please verify to continue",
        "verifying, please wait",
        "javascript is required to verify",
        "captcha"
    ]

    return any(phrase in text for phrase in phrases)



# --------------------------------------------------
# DISCOVER CLUBS
# --------------------------------------------------

def discover_clubs(page, root, event_id):

    clubs_url = root + "/clubs"

    page.goto(
        clubs_url,
        wait_until="domcontentloaded",
        timeout=60000
    )

    page.wait_for_timeout(5000)

    st.write("DEBUG: Schedule page loaded")
    st.write("URL:", page.url)
    st.write("TITLE:", page.title())
    st.write("EXPORT LINKS:", page.locator(
    'a[href*="matches_export"]'
    ).count())

    page.wait_for_timeout(3000)

    if check_verification(page):
        raise RuntimeError(
            "GotSport browser verification encountered."
        )

    # Collect all links, including their visible labels.
    links = page.locator("a[href]").evaluate_all(
        """els => els.map(a => ({
            text: (a.innerText || '').trim(),
            href: a.href
        }))"""
    )

    clubs = {}

    for item in links:

        href = item["href"]
        label = item["text"]

        if not href:
            continue

        parsed = urlparse(href)

        if parsed.hostname != "system.gotsport.com":
            continue

        if event_id not in parsed.path:
            continue

        params = parse_qs(parsed.query)

        # Look for club IDs in query parameters.
        for key in ["club", "club_id", "id"]:

            for club_id in params.get(key, []):

                if club_id.isdigit():

                    # Exclude generic navigation links.
                    if label.lower() not in [
                        "schedule",
                        "clubs",
                        "home",
                        "scoring input"
                    ]:

                        clubs[club_id] = (
                            label or f"Club {club_id}"
                        )

        # Look for club IDs in path structures.
        patterns = [
            r"/clubs/(\d+)",
            r"/club/(\d+)"
        ]

        for pattern in patterns:

            found = re.search(pattern, parsed.path)

            if found:

                club_id = found.group(1)

                if label.lower() not in [
                    "schedule",
                    "clubs",
                    "home",
                    "scoring input"
                ]:

                    clubs[club_id] = (
                        label or f"Club {club_id}"
                    )

    # Always include our known test club.
    clubs.setdefault("3360", "Test Club 3360")

    return clubs



# --------------------------------------------------
# DOWNLOAD CLUB EXPORTS
# --------------------------------------------------


# --------------------------------------------------
# DOWNLOAD CLUB EXPORT
# --------------------------------------------------

def download_club_export(page, root, event_id, club_id):

    schedule_url = f"{root}/schedules?club={club_id}"

    debug = []

    try:

        debug.append(f"Opening: {schedule_url}")

        response = page.goto(
            schedule_url,
            wait_until="domcontentloaded",
            timeout=60000
        )

        # Allow GotSport to finish rendering.
        page.wait_for_timeout(8000)

        debug.append(f"Page URL: {page.url}")
        debug.append(f"Page title: {page.title()}")

        if response:
            debug.append(f"HTTP status: {response.status}")

        # Allow additional time for dynamic content.
        page.wait_for_timeout(5000)

        body_text = page.locator("body").inner_text(
            timeout=15000
        )

        debug.append("Page text:")
        debug.append(body_text[:3000])

        if check_verification(page):
            raise RuntimeError(
                "GotSport verification page detected."
            )

        # Find the actual visible export hyperlink.
        links = page.locator(
            'a[href*="matches_export"]'
        )

        debug.append(
            f"Export links found: {links.count()}"
        )

        links.first.wait_for(
            state="visible",
            timeout=30000
        )

        link = links.first

        href = link.get_attribute("href")
        link_text = link.inner_text()

        debug.append(f"Export link text: {link_text}")
        debug.append(f"Export link href: {href}")

        # Perform an actual browser click.
        debug.append("Attempting browser hyperlink click.")

        with page.expect_download(
            timeout=60000
        ) as download_info:

            link.scroll_into_view_if_needed()

            page.wait_for_timeout(2000)

            link.click(timeout=30000)

        download = download_info.value

        debug.append(
            f"Downloaded filename: {download.suggested_filename}"
        )

        # Save download to a temporary file.
        with tempfile.NamedTemporaryFile(
            delete=False
        ) as temp:

            temp_path = temp.name

        try:

            download.save_as(temp_path)

            with open(temp_path, "rb") as file:
                content = file.read()

        finally:

            if os.path.exists(temp_path):
                os.remove(temp_path)

        if not content:
            raise RuntimeError(
                "Downloaded file was empty."
            )

        debug.append(
            f"Downloaded bytes: {len(content)}"
        )

        return (
            content,
            download.suggested_filename or "schedule.csv"
        )

    except Exception as exc:

        debug.append("DOWNLOAD ERROR:")
        debug.append(str(exc))

        try:
            debug.append(f"Final URL: {page.url}")
            debug.append(f"Final title: {page.title()}")

            debug.append(
                page.locator("body").inner_text()[:2000]
            )

        except Exception:
            pass

        raise RuntimeError("\n".join(debug))


# --------------------------------------------------
# READ CSV OR EXCEL DOWNLOAD
# --------------------------------------------------

def read_schedule(content, filename):
    lower = filename.lower()

    if lower.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(content))

    # Try CSV parsing with automatic delimiter detection.
    try:
        return pd.read_csv(
            io.BytesIO(content),
            sep=None,
            engine="python"
        )
    except Exception:
        pass

    # Fallback for unusual CSV formatting.
    for encoding in ["utf-8-sig", "cp1252", "latin1"]:
        for delimiter in [",", "\t", ";"]:
            try:
                return pd.read_csv(
                    io.BytesIO(content),
                    encoding=encoding,
                    sep=delimiter
                )
            except Exception:
                continue

    raise RuntimeError(
        f"Could not read downloaded file: {filename}"
    )


# --------------------------------------------------
# COMBINE AND DEDUPLICATE
# --------------------------------------------------

def combine_reports(reports):
    if not reports:
        raise RuntimeError("No club reports were downloaded.")

    combined = pd.concat(
        reports,
        ignore_index=True,
        sort=False
    )

    combined.columns = [
        str(column).strip()
        for column in combined.columns
    ]

    # Identify Match # without depending on capitalization.
    match_column = next(
        (
            col for col in combined.columns
            if col.strip().lower() in [
                "match #",
                "match#",
                "match number",
                "match no"
            ]
        ),
        None
    )

    if match_column:
        combined[match_column] = (
            combined[match_column]
            .astype("string")
            .str.strip()
        )

        before = len(combined)

        # Retain one record for each match number.
        # Missing match numbers are retained.
        valid_ids = combined[match_column].notna()

        identified = combined[valid_ids].drop_duplicates(
            subset=[match_column],
            keep="first"
        )

        unidentified = combined[~valid_ids]

        combined = pd.concat(
            [identified, unidentified],
            ignore_index=True
        )

        duplicates_removed = before - len(combined)

    else:
        duplicates_removed = 0

    return combined, duplicates_removed



# --------------------------------------------------
# RUN SCAN
# --------------------------------------------------

if st.button(
    "🔎 Scan all clubs and download schedules",
    type="primary",
    use_container_width=True
):

    match = re.search(r"/events/(\d+)", event_url)

    if not match:
        st.error("Please enter a valid GotSport event URL.")
        st.stop()

    if urlparse(event_url).hostname != "system.gotsport.com":
        st.error("Please enter a valid GotSport event URL.")
        st.stop()

    event_id = match.group(1)

    root = (
        f"https://system.gotsport.com/"
        f"org_event/events/{event_id}"
    )

    reports = []
    scan_log = []

    progress = st.progress(0)
    status = st.empty()

    pw = None
    browser = None
    context = None

    try:

        with st.spinner("Starting browser..."):
            pw, browser = start_browser()

        context = browser.new_context(
            accept_downloads=True
        )

        page = context.new_page()

        status.write("Discovering clubs...")

        clubs = discover_clubs(
            page, root, event_id
        )

        if not clubs:
            raise RuntimeError(
                "No club IDs were discovered on the clubs page. "
                "The page structure may need further investigation."
            )

        total_clubs = len(clubs)

        st.info(f"Discovered {total_clubs} clubs.")

        # TEST MODE: only process the first club.
        # Once successful, change this to list(clubs.items())
        test_clubs = [("3360", "Test Club 3360")]
        
        total = len(test_clubs)

        for index, (club_id, club_name) in enumerate(test_clubs):

            status.write(
                f"Downloading {index + 1} of {total}: {club_name}"
            )

            try:

                content, filename = download_club_export(
                    page, root, event_id, club_id
                )

                df = read_schedule(content, filename)

                if df.empty:
                    raise RuntimeError(
                        "Export contained no records"
                    )

                reports.append(df)

                scan_log.append({
                    "Club": club_name,
                    "Club ID": club_id,
                    "Result": "Success",
                    "Games retrieved": len(df),
                    "Details": filename
                })

            except Exception as exc:

                scan_log.append({
                    "Club": club_name,
                    "Club ID": club_id,
                    "Result": "Failed",
                    "Games retrieved": 0,
                    "Details": str(exc)
                })

            progress.progress(
                (index + 1) / total
            )

        # Save scan diagnostics.
        st.session_state["scan_log"] = pd.DataFrame(scan_log)

        # Stop cleanly if no downloads succeeded.
        if not reports:

            st.error(
                "No exports downloaded successfully."
            )

            st.subheader("Download diagnostics")

            st.dataframe(
                st.session_state["scan_log"],
                use_container_width=True,
                hide_index=True
            )

            st.stop()

        # Combine and deduplicate successful reports.
        combined, removed = combine_reports(reports)

        st.session_state["combined"] = combined

        st.session_state["scan_log"] = pd.DataFrame(scan_log)

        st.session_state["duplicates_removed"] = removed

        st.success(
            f"Schedule collection completed! "
            f"{len(combined)} records collected. "
            f"{removed} duplicates removed."
        )

    except Exception as exc:

        st.error(str(exc))

        st.warning(
            "If GotSport requires verification or an authorized "
            "browser session, we will need to address that before "
            "automated collection can work."
        )

    finally:

        status.empty()
        progress.empty()

        try:
            if context:
                context.close()
        except Exception:
            pass

        try:
            if browser:
                browser.close()
        except Exception:
            pass

        try:
            if pw:
                pw.stop()
        except Exception:
            pass


# --------------------------------------------------
# DYNAMIC FILTERING
# --------------------------------------------------

if "combined" in st.session_state:

    original = st.session_state["combined"].copy()

    st.divider()
    st.header("Combined schedule")

    col1, col2, col3 = st.columns(3)

    col1.metric("Total unique games", len(original))

    col2.metric(
        "Duplicate matches removed",
        st.session_state["duplicates_removed"]
    )

    col3.metric(
        "Columns discovered",
        len(original.columns)
    )

    st.subheader("Filter your data")

    filtered = original.copy()

    if future_only:
        date_column = next(
            (
                c for c in filtered.columns
                if c.strip().lower() == "date"
            ),
            None
        )

        if date_column:
            parsed_dates = pd.to_datetime(
                filtered[date_column],
                errors="coerce"
            )

            filtered = filtered[
                parsed_dates.isna()
                | (parsed_dates.dt.date >= datetime.now().date())
            ]

    with st.expander(
        f"Show filters for all {len(original.columns)} columns",
        expanded=True
    ):

        st.caption(
            "Every column is filterable. You can combine "
            "multiple filters. Leave a field blank to ignore it."
        )

        if st.button("Clear all filters"):
            for column in original.columns:
                st.session_state.pop(
                    f"filter_text_{column}", None
                )
                st.session_state.pop(
                    f"filter_values_{column}", None
                )
            st.rerun()

        for index, column in enumerate(original.columns):

            st.markdown(f"**{column}**")

            values = original[column].dropna().astype(str)
            unique_values = sorted(values.unique().tolist())

            # Exact-value selection for manageable lists.
            if len(unique_values) <= 150:

                selected = st.multiselect(
                    f"Select {column}",
                    options=unique_values,
                    key=f"filter_values_{column}",
                    placeholder="All values"
                )

                if selected:
                    filtered = filtered[
                        filtered[column].astype(str).isin(selected)
                    ]

            # Text search is available for every column,
            # including columns with many thousands of values.
            search = st.text_input(
                f"Search within {column}",
                key=f"filter_text_{column}",
                placeholder=f"Contains text in {column}..."
            )

            if search.strip():
                filtered = filtered[
                    filtered[column]
                    .astype(str)
                    .str.contains(
                        search.strip(),
                        case=False,
                        na=False,
                        regex=False
                    )
                ]

            if index < len(original.columns) - 1:
                st.divider()

    st.subheader("Results")

    st.metric(
        "Games matching filters",
        len(filtered)
    )

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True
    )

    # --------------------------------------------------
    # EXPORTS
    # --------------------------------------------------

    st.subheader("Download results")

    col1, col2 = st.columns(2)

    with col1:
        csv = filtered.to_csv(
            index=False
        ).encode("utf-8-sig")

        st.download_button(
            "⬇ Download filtered CSV",
            csv,
            "gotsport_filtered.csv",
            "text/csv",
            use_container_width=True
        )

    with col2:
        excel = io.BytesIO()

        with pd.ExcelWriter(
            excel,
            engine="openpyxl"
        ) as writer:
            filtered.to_excel(
                writer,
                index=False,
                sheet_name="Filtered Games"
            )

        st.download_button(
            "⬇ Download filtered Excel",
            excel.getvalue(),
            "gotsport_filtered.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )

    # Complete dataset downloads
    with st.expander("Download complete combined dataset"):

        st.download_button(
            "Download all games (CSV)",
            original.to_csv(index=False).encode("utf-8-sig"),
            "gotsport_all_games.csv",
            "text/csv"
        )

        full_excel = io.BytesIO()

        with pd.ExcelWriter(
            full_excel,
            engine="openpyxl"
        ) as writer:
            original.to_excel(
                writer,
                index=False,
                sheet_name="All Games"
            )

        st.download_button(
            "Download all games (Excel)",
            full_excel.getvalue(),
            "gotsport_all_games.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    # --------------------------------------------------
    # SCAN REPORT
    # --------------------------------------------------

    with st.expander("Club scan report"):

        st.dataframe(
            st.session_state["scan_log"],
            use_container_width=True,
            hide_index=True
        )
