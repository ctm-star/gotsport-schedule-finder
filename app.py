
import re
import requests
import streamlit as st
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse

st.set_page_config(
    page_title="GotSport Schedule Finder",
    page_icon="⚽",
    layout="wide"
)

st.title("⚽ GotSport Schedule Finder")
st.caption("GotSport event discovery and schedule diagnostics")

event_url = st.text_input(
    "GotSport Event URL",
    "https://system.gotsport.com/org_event/events/54578"
)

def inspect_page(url):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/130.0.0.0 Safari/537.36"
        )
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=30
    )

    soup = BeautifulSoup(response.text, "html.parser")

    title = soup.title.get_text(" ", strip=True) if soup.title else "No title"

    links = []

    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"])
        label = a.get_text(" ", strip=True)

        if "system.gotsport.com" in href:
            links.append({
                "Text": label,
                "URL": href
            })

    return {
        "url": url,
        "status": response.status_code,
        "content_type": response.headers.get("Content-Type", ""),
        "title": title,
        "links": links,
        "html": response.text,
        "text": soup.get_text(" ", strip=True)
    }

if st.button("Inspect GotSport Event", type="primary"):

    match = re.search(r"/events/(\d+)", event_url)

    if not match:
        st.error("Invalid GotSport event URL")
        st.stop()

    if urlparse(event_url).hostname != "system.gotsport.com":
        st.error("Please use a GotSport event URL.")
        st.stop()

    event_id = match.group(1)

    root = (
        f"https://system.gotsport.com/"
        f"org_event/events/{event_id}"
    )

    pages = [
        root,
        root + "/schedules"
    ]

    for page_url in pages:

        st.divider()
        st.subheader(page_url)

        try:
            result = inspect_page(page_url)

            st.write("HTTP status:", result["status"])
            st.write("Content type:", result["content_type"])
            st.write("Page title:", result["title"])

            blocked = (
                "challenge" in result["html"].lower()
                or "captcha" in result["html"].lower()
            )

            if blocked:
                st.warning(
                    "A browser verification page may be blocking access."
                )

            relevant = [
                x for x in result["links"]
                if event_id in x["URL"]
            ]

            st.write(
                f"GotSport links discovered: {len(relevant)}"
            )

            if relevant:
                st.dataframe(relevant, use_container_width=True)

            else:
                st.info("No event-specific links found.")

            with st.expander("Page text preview"):
                st.text(result["text"][:5000])

            with st.expander("HTML preview"):
                st.code(result["html"][:4000], language="html")

        except Exception as e:
            st.error(f"Could not inspect page: {e}")

st.info(
    "This is a diagnostic version. It does not yet extract games. "
    "Its purpose is to identify GotSport's actual schedule structure."
)
