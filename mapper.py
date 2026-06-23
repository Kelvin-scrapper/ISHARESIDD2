#!/usr/bin/env python3
"""
ISHARESIDD Mapper — iShares Effective Duration Data.

Extracts the "Effective Duration" (modelOad / Option-Adjusted Duration) for 15
iShares bond ETFs from the raw HTML saved by scraper.py, then applies the runbook's
DUAL-DATE mapping to build the AfricaAI 2-header-row DATA frame.

Two page layouts (both read with requests — no browser):
  • US  (/us/products/...)   — JSON: "modelOad":{...,"formattedValue":"6.62 yrs"};
                                date "as of Jun 22, 2026"
  • UK  (/uk/individual/...)  — HTML: .product-data-item.col-modelOad .data = "6.64";
                                date "as of 19/Jun/2026" (page via ?siteEntryPassthrough=true)

DUAL-DATE mapping (per runbook + workflow example):
  STEP 1 — Historical correction: write/correct the row at each series' own source
           "As of" date (only if that row already exists), so a value revised by the
           source updates the earlier carried-forward point.
  STEP 2 — Last business day: write the current value to the last business day before
           the run date (weekend skip: Mon→Fri, Sat→Fri, Sun→Fri, else→yesterday).

  Invalid / zero value → carry the previous day's value for that series.
  History is never deleted — the existing DATA file is loaded and extended.
"""

import os
import re
import html as _html
from datetime import date, datetime, timedelta
from typing import Dict, Optional, Tuple

import pandas as pd
from bs4 import BeautifulSoup

# 15 ETFs (≤ 20 series → headers hardcoded here, not headers.json).
# (code, description, url, site)  site ∈ {"us","uk"}
ETFS = [
    ("ISHARESIDD.JPMEMBONDSETF.EFFECTDUR.B", "JPM EM Bonds ETF",
     "https://www.ishares.com/us/products/239572/ishares-jp-morgan-usd-emerging-markets-bond-etf", "us"),
    ("ISHARESIDD.IBOXXHIGHYIELDCORPBONDETF.EFFECTDUR.B", "Iboxx High Yield Corp Bond ETF",
     "https://www.ishares.com/us/products/239565/ishares-iboxx-high-yield-corporate-bond-etf", "us"),
    ("ISHARESIDD.IBOXXIGCORPBONDETF.EFFECTDUR.B", "Iboxx IG Corp Bond ETF",
     "https://www.ishares.com/us/products/239566/ishares-iboxx-investment-grade-corporate-bond-etf", "us"),
    ("ISHARESIDD.TIPSBONDETF.EFFECTDUR.B", "TIPS Bond ETF",
     "https://www.ishares.com/us/products/239467/ishares-tips-bond-etf", "us"),
    ("ISHARESIDD.20YRTREASURYBONDETF.EFFECTDUR.B", "20 Yr Treasury Bond ETF",
     "https://www.ishares.com/us/products/239454/ishares-20-year-treasury-bond-etf", "us"),
    ("ISHARESIDD.710YEARTREASURYBONDETF.EFFECTDUR.B", "7-10 Year Treasury Bond ETF",
     "https://www.ishares.com/us/products/239456/", "us"),
    ("ISHARESIDD.JPMORGANEMBONDUCITSETFUSD.EFFECTDUR.B", "iShares J.P. Morgan $ EM Bond UCITS ETF",
     "https://www.ishares.com/uk/individual/en/products/251824/ishares-jp-morgan-emerging-markets-bond-ucits-etf", "uk"),
    ("ISHARESIDD.TREASURYBOND13YRUCITSETFUSD.EFFECTDUR.B", "iShares $ Treasury Bond 1-3yr UCITS ETF",
     "https://www.ishares.com/uk/individual/en/products/251715/ishares-treasury-bond-13yr-ucits-etf", "uk"),
    ("ISHARESIDD.HIGHYIELDCORPBONDUCITSETFUSD.EFFECTDUR.B", "iShares $ High Yield Corp Bond UCITS ETF",
     "https://www.ishares.com/uk/individual/en/products/251833/ishares-high-yield-corporate-bond-ucits-etf", "uk"),
    ("ISHARESIDD.CORPBOND15YRUCITSETFEUR.EFFECTDUR.B", "iShares € Corp Bond 1-5yr UCITS ETF",
     "https://www.ishares.com/uk/individual/en/products/251728/ishares-euro-corporate-bond-15yr-ucits-etf", "uk"),
    ("ISHARESIDD.HIGHYIELDCORPBONDUCITSETFEUR.EFFECTDUR.B", "iShares € High Yield Corp Bond UCITS ETF",
     "https://www.ishares.com/uk/individual/en/products/251843/ishares-euro-high-yield-corporate-bond-ucits-etf", "uk"),
    ("ISHARESIDD.CORECORPBONDUCITSETFEUR.EFFECTDUR.B", "iShares Core € Corp Bond UCITS ETF",
     "https://www.ishares.com/uk/individual/en/products/251726/ishares-euro-corporate-bond-ucits-etf", "uk"),
    ("ISHARESIDD.MBSETF.EFFECTDUR.B", "iShares MBS ETF",
     "https://www.ishares.com/us/products/239465/ishares-mbs-etf", "us"),
    ("ISHARESIDD.SHORTTERMCORPORATEBONDETF.EFFECTDUR.B", "iShares Short-Term Corporate Bond ETF",
     "https://www.ishares.com/us/products/239451/ishares-13-year-credit-bond-etf", "us"),
    ("ISHARESIDD.INTERMEDIATETERMCORPORATEBONDETF.EFFECTDUR.B", "iShares Intermediate-Term Corporate Bond ETF",
     "https://www.ishares.com/us/products/239463/ishares-intermediate-credit-bond-etf", "us"),
]

COLUMN_HEADERS = {
    "codes": [None] + [c for c, _d, _u, _s in ETFS],
    "descriptions": [None] + [d for _c, d, _u, _s in ETFS],
}

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


# --------------------------------------------------------------- date helpers
def _norm_date(s: str) -> Optional[str]:
    """'Jun 22, 2026' or '19/Jun/2026' → 'YYYY-MM-DD'."""
    s = s.strip()
    m = re.match(r"([A-Za-z]{3})\.?\s+(\d{1,2}),?\s+(\d{4})", s)        # Jun 22, 2026
    if m:
        mon = _MONTHS.get(m.group(1).lower())
        if mon:
            return f"{int(m.group(3)):04d}-{mon:02d}-{int(m.group(2)):02d}"
    m = re.match(r"(\d{1,2})/([A-Za-z]{3})/(\d{4})", s)                 # 19/Jun/2026
    if m:
        mon = _MONTHS.get(m.group(2).lower())
        if mon:
            return f"{int(m.group(3)):04d}-{mon:02d}-{int(m.group(1)):02d}"
    return None


def get_last_business_date(run_date: date) -> str:
    """
    Last business day before run_date (weekend skip), as 'YYYY-MM-DD':
      Mon → Fri (−3), Sat → Fri (−1), Sun → Fri (−2), Tue–Fri → yesterday (−1).
    """
    wd = run_date.weekday()  # Mon=0 … Sun=6
    delta = {0: 3, 5: 1, 6: 2}.get(wd, 1)
    return (run_date - timedelta(days=delta)).strftime("%Y-%m-%d")


# ----------------------------------------------------------------- extraction
def parse_value(raw) -> Optional[float]:
    """'6.62 yrs' / '6.64' → 6.62 / 6.64 ; non-numeric → None."""
    if raw is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(raw).replace(",", ""))
    return float(m.group(0)) if m else None


def _valid(value) -> bool:
    """Numeric and non-zero (runbook: 0 / invalid → carry previous day)."""
    return value is not None and value != 0


def extract_effective_duration(raw_html: str, site: str) -> Tuple[Optional[str], Optional[float]]:
    """Return (as_of 'YYYY-MM-DD' | None, effective_duration float | None) from one page."""
    if site == "us":
        txt = _html.unescape(raw_html)
        m = re.search(r'"modelOad":\{[^}]*?"formattedValue":"([^"]+)"', txt)
        value = parse_value(m.group(1)) if m else None
        d = re.search(r"as of (\w{3} \d{1,2}, \d{4})", txt)
        return (_norm_date(d.group(1)) if d else None), value

    soup = BeautifulSoup(raw_html, "html.parser")          # UK — rendered HTML
    el = soup.select_one(".product-data-item.col-modelOad")
    if not el:
        return None, None
    data = el.select_one(".data")
    value = parse_value(data.get_text(strip=True)) if data else None
    d = re.search(r"as of (\d{1,2}/[A-Za-z]{3}/\d{4})", el.get_text(" ", strip=True))
    return (_norm_date(d.group(1)) if d else None), value


def extract_all(downloads_dir: str) -> Dict[str, Dict]:
    """Read each saved page → { code: {"asof": 'YYYY-MM-DD'|None, "value": float|None} }."""
    out = {}
    for code, _desc, _url, site in ETFS:
        path = os.path.join(downloads_dir, f"{code}.html")
        if not os.path.exists(path):
            print(f"  [WARN] missing source file: {os.path.basename(path)}")
            out[code] = {"asof": None, "value": None}
            continue
        with open(path, encoding="utf-8") as f:
            asof, value = extract_effective_duration(f.read(), site)
        out[code] = {"asof": asof, "value": value}
    return out


# -------------------------------------------------------------- grid plumbing
def _load_existing_grid(existing_path: Optional[str]) -> Dict[str, Dict[str, float]]:
    """Read an existing DATA .xlsx into { period: { code: value } }."""
    grid: Dict[str, Dict[str, float]] = {}
    if not existing_path or not os.path.exists(existing_path):
        return grid
    prev = pd.read_excel(existing_path, header=None)
    codes = list(prev.iloc[0])
    for r in range(2, len(prev)):
        period = prev.iloc[r, 0]
        if pd.isna(period):
            continue
        row = {}
        for c in range(1, len(codes)):
            code, val = codes[c], prev.iloc[r, c]
            if code and not pd.isna(val) and val != "":
                row[code] = val
        grid[str(period)] = row
    return grid


def _prev_value(grid: Dict[str, Dict[str, float]], code: str, before_period: str):
    """Latest stored value for `code` at a period strictly before `before_period`."""
    earlier = sorted(p for p in grid if p < before_period and code in grid[p])
    return grid[earlier[-1]][code] if earlier else None


def build_dataframe(grid: Dict[str, Dict[str, object]]) -> pd.DataFrame:
    """grid → AfricaAI 2-header-row frame (row0 codes, row1 descriptions, rows2+ data)."""
    codes = COLUMN_HEADERS["codes"]
    rows = [list(codes), list(COLUMN_HEADERS["descriptions"])]
    for period in sorted(grid):
        rows.append([period] + [grid[period].get(c, "") for c in codes[1:]])
    return pd.DataFrame(rows)


# --------------------------------------------------------------------- public
def map_to_output(downloads_dir: str, existing_path: Optional[str] = None,
                  run_date: Optional[date] = None) -> pd.DataFrame:
    """
    Build the DATA frame from the saved pages, applying the dual-date mapping.

    downloads_dir: folder with the scraper's <code>.html files.
    existing_path: prior DATA .xlsx to extend (history is preserved).
    run_date:      override for testing/backfill (defaults to today).
    """
    run_date = run_date or date.today()
    business_day = get_last_business_date(run_date)
    extracted = extract_all(downloads_dir)
    grid = _load_existing_grid(existing_path)

    # STEP 2 — last business day (carry-forward; 0/invalid → previous day's value)
    grid.setdefault(business_day, {})
    for code, _d, _u, _s in ETFS:
        val = extracted[code]["value"]
        if not _valid(val):
            prev = _prev_value(grid, code, business_day)
            if prev is not None:
                print(f"  [CARRY] {code}: invalid ({val}) → previous {prev}")
                val = prev
        if val is not None:
            grid[business_day][code] = val

    # STEP 1 — historical correction at each series' own as-of date (existing rows only)
    for code, _d, _u, _s in ETFS:
        asof = extracted[code]["asof"]
        val = extracted[code]["value"]
        if not asof or asof == business_day or asof not in grid or not _valid(val):
            continue
        if grid[asof].get(code) != val:
            print(f"  [REVISE] {code} @ {asof}: {grid[asof].get(code)} → {val}")
            grid[asof][code] = val

    return build_dataframe(grid)


def build_metadata_rows() -> list:
    """One metadata row per series for the META file."""
    meta = []
    for code, desc, url, _site in ETFS:
        meta.append({
            "CODE": code,
            "DESCRIPTION": desc,
            "FREQUENCY": "Daily",
            "UNIT": "Years (effective duration)",
            "SOURCE_NAME": "iShares (BlackRock)",
            "SOURCE_URL": url,
            "DATASET": "ISHARESIDD",
            "NEXT_RELEASE_DATE": "",
        })
    return meta
