"""Open the live app in a real browser, wake it if it's asleep, and fail if it never loads."""
import re
import sys
import time

from playwright.sync_api import sync_playwright

URL = "https://teachback-ai.streamlit.app/"


def loaded(page) -> bool:
    return any(f.get_by_role("button", name="Start teaching").count() for f in page.frames)


with sync_playwright() as p:
    page = p.chromium.launch().new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=90_000)
    end = time.time() + 300
    while time.time() < end:
        try:
            if loaded(page):
                page.wait_for_timeout(15_000)  # stay a moment, so it counts as a visit
                sys.exit(print("The app is awake."))
            wake = page.get_by_role("button", name=re.compile("get this app back up", re.I))
            if wake.count():
                print("It was asleep. Waking it up.")
                wake.first.click()
        except Exception as e:  # the page can reload while we're looking at it
            print("Still waiting:", type(e).__name__)
        page.wait_for_timeout(5_000)
    sys.exit("The app didn't load within 5 minutes.")
