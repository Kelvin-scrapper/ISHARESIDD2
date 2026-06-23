#!/usr/bin/env python3
"""
ISHARESIDD Scraper — download the 15 iShares ETF product pages.

Scraper = download only. It fetches each ETF product page with requests and saves
the raw HTML to downloads/<code>.html. mapper.py opens those and extracts the
Effective Duration + source "as of" date.

No browser needed:
  • US pages serve the data in embedded JSON directly.
  • UK pages sit behind an investor-type disclaimer; appending
    ?siteEntryPassthrough=true clears the gate and serves the full product page.
"""

import os
import time
import requests

from mapper import ETFS

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}
# UK pages require this to bypass the individual/professional investor disclaimer.
_UK_BYPASS = "siteEntryPassthrough=true"


def _url_for(url: str, site: str) -> str:
    if site == "uk":
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}{_UK_BYPASS}"
    return url


def fetch_data(downloads_dir: str = "downloads") -> dict:
    """
    Download every ETF page and save raw HTML to downloads/<code>.html.
    Returns {code: local_path} for pages fetched successfully.
    """
    os.makedirs(downloads_dir, exist_ok=True)
    session = requests.Session()
    session.headers.update(_HEADERS)

    saved = {}
    for code, desc, url, site in ETFS:
        target = _url_for(url, site)
        out_path = os.path.join(downloads_dir, f"{code}.html")
        try:
            r = session.get(target, timeout=45, allow_redirects=True)
            r.raise_for_status()
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(r.text)
            print(f"  [OK] {desc[:45]:45} ({len(r.content):,} bytes)")
            saved[code] = out_path
        except Exception as e:
            print(f"  [ERROR] {desc[:45]:45} {type(e).__name__}: {e}")
        time.sleep(1.0)  # be polite to the source
    print(f"[scraper] Saved {len(saved)}/{len(ETFS)} pages to '{downloads_dir}'.")
    return saved


if __name__ == "__main__":
    print("ISHARESIDD Scraper — downloading 15 iShares ETF pages")
    print("=" * 55)
    fetch_data()
