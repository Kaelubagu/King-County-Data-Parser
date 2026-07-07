#!/usr/bin/env python3
"""
King County eReal Property — Detail Page Parser  (PYTHON, v2)

v2 rewrite. The real eReal Property page is ONE giant deeply-nested table:
section labels ("TAX ROLL HISTORY", "SALES HISTORY") and their data live in
the same flattened cell stream, NOT in separate child tables. v1 looked for a
separate <table> after each header and so missed the tax-roll and sales grids.

v2 strategy:
  - Flatten every leaf table cell into one ordered list (text + any href).
  - Find a section by its header label in that stream.
  - Grid sections (TAX ROLL / SALES / REVIEW) have stable known column names.
    Detect the header run, then chunk following cells into fixed-width rows
    until the next section label.
  - Key/value sections (PARCEL / LAND DATA) read as label/value pairs.

Usage:
    python3 erealproperty_parser.py 1991201050 --outdir ./data

Requires: requests, beautifulsoup4, lxml
"""

import argparse
import csv
import json
import os
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

BASE = "https://blue.kingcounty.com/Assessor/eRealProperty/Detail.aspx"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}

TAXROLL_COLS = [
    "Account", "Valued Year", "Tax Year", "Omit Year", "Levy Code",
    "Appraised Land Value ($)", "Appraised Imps Value ($)",
    "Appraised Total Value ($)", "New Dollars ($)",
    "Taxable Land Value ($)", "Taxable Imps Value ($)",
    "Taxable Total Value ($)", "Tax Value Reason",
]
SALES_COLS = [
    "Excise Number", "Recording Number", "Document Date", "Sale Price",
    "Seller Name", "Buyer Name", "Instrument", "Sale Reason",
]
REVIEW_COLS = [
    "Tax Year", "Review Number", "Review Type", "Appealed Value",
    "Hearing Date", "Settlement Value", "Decision", "Status",
]
SECTION_LABELS = [
    "PARCEL DATA", "LAND DATA", "BUILDING", "TAX ROLL HISTORY",
    "SALES HISTORY", "REVIEW HISTORY", "PERMIT HISTORY",
    "HOME IMPROVEMENT EXEMPTION",
]
SECTION_UP = [s.upper() for s in SECTION_LABELS]


def clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def fetch(parcel_nbr, retries=3, pause=2.0):
    url = f"{BASE}?ParcelNbr={parcel_nbr}"
    last = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            return r.text, url
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < retries:
                time.sleep(pause * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last}")


def flatten_cells(soup):
    """Ordered list of {text, href} for leaf table cells. Empty leaf cells are
    KEPT (as text="") because the grid sections rely on fixed column counts and
    have legitimately blank cells (Omit Year, Tax Value Reason, etc.). Dropping
    them would shift every subsequent column."""
    cells = []
    for td in soup.find_all(["td", "th"]):
        if td.find(["td", "th"]):
            # Structural wrapper — its children are visited separately.
            continue
        txt = clean(td.get_text())
        a = td.find("a")
        href = a["href"] if a and a.get("href") else None
        cells.append({"text": txt, "href": href})
    return cells


def find_label_index(cells, label, start=0):
    up = label.upper()
    for i in range(start, len(cells)):
        if cells[i]["text"].upper() == up:
            return i
    for i in range(start, len(cells)):
        t = cells[i]["text"].upper()
        if up in t and len(t) < 40:
            return i
    return -1


def next_section_index(cells, start):
    best = len(cells)
    for lbl in SECTION_LABELS:
        i = find_label_index(cells, lbl, start)
        if 0 <= i < best:
            best = i
    return best


def parse_grid(cells, section_label, columns):
    sec = find_label_index(cells, section_label)
    if sec < 0:
        return {"columns": columns, "rows": []}

    # Find first column-header cell after the section label.
    scan_end = min(sec + 6 + len(columns) * 3, len(cells))
    first_col_idx = -1
    for i in range(sec + 1, scan_end):
        if cells[i]["text"].strip().lower() == columns[0].strip().lower():
            first_col_idx = i
            break
    if first_col_idx < 0:
        return {"columns": columns, "rows": []}

    # Skip past the run of header cells (cells matching any column name).
    colset = {c.strip().lower() for c in columns}
    data_start = first_col_idx
    while (data_start < len(cells)
           and cells[data_start]["text"].strip().lower() in colset):
        data_start += 1

    stop = next_section_index(cells, data_start)
    flat = cells[data_start:stop]

    rows = []
    width = len(columns)
    usable = (len(flat) // width) * width
    for i in range(0, usable, width):
        chunk = flat[i:i + width]
        values = [c["text"] for c in chunk]
        if all(v == "" for v in values):
            continue
        row = {}
        for col, c in zip(columns, chunk):
            row[col] = c["text"]
            if c["href"]:
                row[col + "_link"] = c["href"]
        rows.append(row)
    return {"columns": columns, "rows": rows}


def parse_kv(cells, section_label, stop_labels):
    sec = find_label_index(cells, section_label)
    if sec < 0:
        return {}
    stop = len(cells)
    for lbl in stop_labels:
        i = find_label_index(cells, lbl, sec + 1)
        if 0 <= i < stop:
            stop = i
    out = {}
    seg = [c for c in cells[sec + 1:stop] if c["text"] != ""]
    j = 0
    while j + 1 < len(seg):
        k = seg[j]["text"]
        v = seg[j + 1]["text"]
        if (k and len(k) < 50
                and k.upper() not in SECTION_UP
                and v.upper() not in SECTION_UP):
            out.setdefault(k, v)
        j += 1
    return out


def parse(html, url, parcel_nbr):
    soup = BeautifulSoup(html, "lxml")
    cells = flatten_cells(soup)
    pdat = parse_kv(cells, "PARCEL DATA", ["LAND DATA", "BUILDING"])
    ldat = parse_kv(cells, "LAND DATA", ["BUILDING", "TAX ROLL HISTORY"])
    return {
        "parcelNumber": parcel_nbr,
        "sourceUrl": url,
        "parcelData": {
            "Parcel": pdat.get("Parcel", ""),
            "Name": pdat.get("Name", ""),
            "Site Address": pdat.get("Site Address", ""),
            "Jurisdiction": pdat.get("Jurisdiction", ""),
            "Property Type": pdat.get("Property Type", ""),
            "Property Name": pdat.get("Property Name", ""),
            "Legal Description": pdat.get("Legal Description", ""),
        },
        "landData": {
            "Present Use": ldat.get("Present Use", ""),
            "Land SqFt": ldat.get("Land SqFt", ""),
            "Acres": ldat.get("Acres", ""),
            "Zoning": ldat.get("Zoning", ""),
            "Highest & Best Use As If Vacant":
                ldat.get("Highest & Best Use As If Vacant", ""),
        },
        "taxRollHistory": parse_grid(cells, "TAX ROLL HISTORY", TAXROLL_COLS),
        "salesHistory": parse_grid(cells, "SALES HISTORY", SALES_COLS),
        "reviewHistory": parse_grid(cells, "REVIEW HISTORY", REVIEW_COLS),
    }


def write_csv(path, grid):
    if not grid["columns"]:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=grid["columns"], extrasaction="ignore")
        w.writeheader()
        for r in grid["rows"]:
            w.writerow({c: r.get(c, "") for c in grid["columns"]})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("parcel")
    ap.add_argument("--outdir", default=".")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    html, url = fetch(args.parcel)
    result = parse(html, url, args.parcel)
    jp = os.path.join(args.outdir, f"{args.parcel}.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    write_csv(os.path.join(args.outdir, f"{args.parcel}_taxroll.csv"),
              result["taxRollHistory"])
    write_csv(os.path.join(args.outdir, f"{args.parcel}_sales.csv"),
              result["salesHistory"])
    print(f"Parsed {args.parcel}")
    print(f"  Owner:      {result['parcelData'].get('Name','(n/a)')}")
    print(f"  Tax rows:   {len(result['taxRollHistory']['rows'])}")
    print(f"  Sales rows: {len(result['salesHistory']['rows'])}")
    print(f"  JSON:       {jp}")


if __name__ == "__main__":
    sys.exit(main())
