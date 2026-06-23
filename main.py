#!/usr/bin/env python3
"""
ISHARESIDD main — pipeline entry point.

  scraper.fetch_data()  → download 15 iShares ETF pages to downloads/
  mapper.map_to_output() → dual-date mapping → AfricaAI 2-header-row DataFrame
  _save_data / _save_metadata / _create_zip → output/

Outputs:
  output/ISHARESIDD_DATA_{YYYYMMDD}.xlsx
  output/ISHARESIDD_META_{YYYYMMDD}.xlsx
  output/ISHARESIDD_{YYYYMMDD}.ZIP

Usage:
  python main.py            # scrape, map, write outputs (run daily before 10am EST)
  python main.py --local    # skip scraping; re-map from pages already in downloads/

Error handling (per workflow spec):
  • missing source page  → mapper logs a clear [WARN]; that series carries forward
  • invalid/zero value    → previous day's value is used
  • historical mismatch   → corrected automatically at the source as-of row
  • any failure           → reported with full detail and a non-zero exit code
"""

import os
import sys
import glob
import zipfile
import traceback
from datetime import datetime

import pandas as pd
import openpyxl

import mapper

OUTPUT_DIR = "output"
DOWNLOADS_DIR = "downloads"
OUTPUT_PREFIX = "ISHARESIDD"


def _datestamp() -> str:
    return datetime.now().strftime("%Y%m%d")


def _latest_existing_data() -> str | None:
    files = sorted(glob.glob(os.path.join(OUTPUT_DIR, f"{OUTPUT_PREFIX}_DATA_*.xlsx")))
    return files[-1] if files else None


def _apply_number_format(filepath: str):
    wb = openpyxl.load_workbook(filepath)
    ws = wb.active
    for row in ws.iter_rows(min_row=3, min_col=2):
        for cell in row:
            if isinstance(cell.value, (int, float)):
                cell.number_format = "0.00"
    wb.save(filepath)


def _save_data(df: pd.DataFrame, datestamp: str) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    path = os.path.join(OUTPUT_DIR, f"{OUTPUT_PREFIX}_DATA_{datestamp}.xlsx")
    df.to_excel(path, index=False, header=False)
    _apply_number_format(path)
    print(f"[OK] DATA  -> {path}")
    return path


def _save_metadata(datestamp: str) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    path = os.path.join(OUTPUT_DIR, f"{OUTPUT_PREFIX}_META_{datestamp}.xlsx")
    pd.DataFrame(mapper.build_metadata_rows()).to_excel(path, index=False)
    print(f"[OK] META  -> {path}")
    return path


def _create_zip(data_path: str, meta_path: str, datestamp: str) -> str:
    path = os.path.join(OUTPUT_DIR, f"{OUTPUT_PREFIX}_{datestamp}.ZIP")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(data_path, os.path.basename(data_path))
        z.write(meta_path, os.path.basename(meta_path))
    print(f"[OK] ZIP   -> {path}")
    return path


def scrape(local_only: bool = False):
    """Full pipeline: (scrape →) map → save DATA/META/ZIP."""
    if local_only:
        pages = glob.glob(os.path.join(DOWNLOADS_DIR, "*.html"))
        if not pages:
            print(f"[ERROR] No saved pages in '{DOWNLOADS_DIR}'. Run without --local first.")
            return
        print(f"[INFO] Local mode: re-mapping {len(pages)} saved page(s).")
    else:
        from scraper import fetch_data
        saved = fetch_data(DOWNLOADS_DIR)
        if not saved:
            print("[ERROR] Scraper downloaded no pages.")
            return

    existing = _latest_existing_data()
    if existing:
        print(f"[INFO] Extending existing history: {existing}")

    df = mapper.map_to_output(DOWNLOADS_DIR, existing_path=existing)
    if len(df) <= 2:
        print("[ERROR] No data rows produced — nothing to write.")
        return

    datestamp = _datestamp()
    data_path = _save_data(df, datestamp)
    meta_path = _save_metadata(datestamp)
    _create_zip(data_path, meta_path, datestamp)
    print(f"\n[SUCCESS] {len(df) - 2} period row(s) in {OUTPUT_PREFIX}_DATA_{datestamp}.xlsx")


def main():
    args = set(sys.argv[1:])
    try:
        scrape(local_only="--local" in args)
    except Exception as e:
        print(f"\n[ERROR] Pipeline failed: {type(e).__name__}: {e}")
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
