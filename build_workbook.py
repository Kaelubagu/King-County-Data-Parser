#!/usr/bin/env python3
"""
King County Parcel Workbook Builder — incremental, mutating spreadsheet.

Takes parsed eReal Property data (from erealproperty_parser.py) and folds it
into a single .xlsx workbook. Running it again for a new parcel ADDS that
parcel; running it again for an existing parcel REFRESHES that parcel's data
in place (no duplicates). The workbook grows as you add parcels.

Sheets:
  - Appraised Values : rows = parcels, cols = years, cell = appraised total ($)
  - Owner by Year    : same grid, cell = owner of record that year
  - Sales History    : one row per real sale transaction
  - Parcels          : one row per parcel, current details + last updated

"Owner of record per year" is reconstructed from the sales history: whoever
BOUGHT the parcel owns it from that sale's year until the next sale.

Usage:
    # parse first, then merge:
    python3 erealproperty_parser.py 1991201050 --outdir ./data
    python3 build_workbook.py ./data/1991201050.json --workbook ParcelData.xlsx

    # add another parcel later — same workbook just grows:
    python3 erealproperty_parser.py 7228500660 --outdir ./data
    python3 build_workbook.py ./data/7228500660.json --workbook ParcelData.xlsx

Requires: openpyxl
    pip install openpyxl
"""

import argparse
import json
import os
import re
from datetime import datetime, date

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

FONT = "Arial"
HEADER_FILL = PatternFill("solid", start_color="1F4E78")
HEADER_FONT = Font(name=FONT, bold=True, color="FFFFFF")
PARCEL_FILL = PatternFill("solid", start_color="DDEBF7")
BASE_FONT = Font(name=FONT)

SHEET_APPRAISED = "Appraised Values"
SHEET_OWNER = "Owner by Year"
SHEET_SALES = "Sales History"
SHEET_PARCELS = "Parcels"

SALES_COLS = [
    "Parcel", "Document Date", "Sale Price", "Seller Name",
    "Buyer Name", "Instrument", "Sale Reason", "Excise Number",
    "Recording Number",
]
PARCEL_COLS = [
    "Parcel", "Owner (current)", "Site Address", "Jurisdiction",
    "Property Type", "Present Use", "Land SqFt", "Acres", "Zoning",
    "Last Updated", "Source URL",
]


def money_to_number(s):
    if s is None:
        return None
    digits = re.sub(r"[^\d.]", "", str(s))
    if digits in ("", "."):
        return None
    try:
        return float(digits)
    except ValueError:
        return None


def parse_year(s):
    if not s:
        return None
    m = re.search(r"(19|20)\d{2}", str(s))
    return int(m.group(0)) if m else None


def extract_parcel_record(data):
    """Turn one parsed JSON blob into normalized structures."""
    pd = data.get("parcelData", {})
    ld = data.get("landData", {})
    parcel = (pd.get("Parcel") or data.get("parcelNumber") or "").replace("-", "")

    # Year -> appraised total value
    year_value = {}
    for row in data.get("taxRollHistory", {}).get("rows", []):
        yr = parse_year(row.get("Tax Year") or row.get("Valued Year"))
        if yr is None:
            continue
        val = None
        for k in row:
            if "Appraised Total" in k:
                val = money_to_number(row[k])
                break
        if val is None:
            for k in row:
                if "Total Value" in k:
                    val = money_to_number(row[k])
                    break
        if val is not None:
            year_value[yr] = val

    # Sales, sorted oldest -> newest
    sales = []
    for row in data.get("salesHistory", {}).get("rows", []):
        d = row.get("Document Date", "")
        dt = None
        for fmt in ("%m/%d/%Y", "%m/%d/%y"):
            try:
                dt = datetime.strptime(d.strip(), fmt).date()
                break
            except (ValueError, AttributeError):
                pass
        sales.append({
            "Parcel": parcel,
            "Document Date": d,
            "_date": dt,
            "Sale Price": money_to_number(row.get("Sale Price")),
            "Seller Name": row.get("Seller Name", ""),
            "Buyer Name": row.get("Buyer Name", ""),
            "Instrument": row.get("Instrument", ""),
            "Sale Reason": row.get("Sale Reason", ""),
            "Excise Number": row.get("Excise Number", ""),
            "Recording Number": row.get("Recording Number", ""),
        })
    sales.sort(key=lambda s: s["_date"] or date.min)

    # Owner of record per year, reconstructed from sale events.
    year_owner = {}
    if year_value:
        years = sorted(year_value)
        current_owner = pd.get("Name", "")
        # Earliest known owner = seller in the oldest sale (they held it before).
        if sales and sales[0]["Seller Name"]:
            earliest = sales[0]["Seller Name"]
        else:
            earliest = current_owner
        for yr in years:
            owner = earliest
            for s in sales:
                if s["_date"] and s["_date"].year <= yr and s["Buyer Name"]:
                    owner = s["Buyer Name"]
            year_owner[yr] = owner

    record = {
        "parcel": parcel,
        "year_value": year_value,
        "year_owner": year_owner,
        "sales": sales,
        "parcel_row": {
            "Parcel": parcel,
            "Owner (current)": pd.get("Name", ""),
            "Site Address": pd.get("Site Address", ""),
            "Jurisdiction": pd.get("Jurisdiction", ""),
            "Property Type": pd.get("Property Type", ""),
            "Present Use": ld.get("Present Use", ""),
            "Land SqFt": ld.get("Land SqFt", ""),
            "Acres": ld.get("Acres", ""),
            "Zoning": ld.get("Zoning", ""),
            "Last Updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "Source URL": data.get("sourceUrl", ""),
        },
    }
    return record


# ---------- workbook read / write helpers --------------------------------

def read_existing(path):
    """Load prior state from an existing workbook into plain dicts."""
    state = {
        "value_grid": {},   # parcel -> {year: value}
        "owner_grid": {},   # parcel -> {year: owner}
        "sales": [],        # list of sale dicts (keyed for dedupe)
        "parcels": {},      # parcel -> parcel_row dict
    }
    if not os.path.exists(path):
        return state
    wb = load_workbook(path, data_only=True)

    if SHEET_APPRAISED in wb.sheetnames:
        ws = wb[SHEET_APPRAISED]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header = rows[0]
            year_cols = {i: int(h) for i, h in enumerate(header)
                         if isinstance(h, (int, float)) or
                         (isinstance(h, str) and h.isdigit())}
            for r in rows[1:]:
                parcel = str(r[0]) if r and r[0] else None
                if not parcel:
                    continue
                state["value_grid"].setdefault(parcel, {})
                for i, yr in year_cols.items():
                    if i < len(r) and r[i] not in (None, ""):
                        state["value_grid"][parcel][yr] = r[i]

    if SHEET_OWNER in wb.sheetnames:
        ws = wb[SHEET_OWNER]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header = rows[0]
            year_cols = {i: int(h) for i, h in enumerate(header)
                         if isinstance(h, (int, float)) or
                         (isinstance(h, str) and h.isdigit())}
            for r in rows[1:]:
                parcel = str(r[0]) if r and r[0] else None
                if not parcel:
                    continue
                state["owner_grid"].setdefault(parcel, {})
                for i, yr in year_cols.items():
                    if i < len(r) and r[i] not in (None, ""):
                        state["owner_grid"][parcel][yr] = r[i]

    if SHEET_SALES in wb.sheetnames:
        ws = wb[SHEET_SALES]
        rows = list(ws.iter_rows(values_only=True))
        for r in rows[1:]:
            if not r or not r[0]:
                continue
            state["sales"].append(dict(zip(SALES_COLS, r)))

    if SHEET_PARCELS in wb.sheetnames:
        ws = wb[SHEET_PARCELS]
        rows = list(ws.iter_rows(values_only=True))
        for r in rows[1:]:
            if not r or not r[0]:
                continue
            d = dict(zip(PARCEL_COLS, r))
            state["parcels"][str(d["Parcel"])] = d

    return state


def merge(state, record):
    """Fold one parcel record into state, replacing that parcel's prior data."""
    p = record["parcel"]
    state["value_grid"][p] = dict(record["year_value"])
    state["owner_grid"][p] = dict(record["year_owner"])
    state["parcels"][p] = record["parcel_row"]

    # Replace this parcel's sales (dedupe by parcel+recording+excise)
    state["sales"] = [s for s in state["sales"] if str(s.get("Parcel")) != p]
    for s in record["sales"]:
        state["sales"].append({k: s.get(k) for k in SALES_COLS})


def style_header(ws, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "B2"


def write_workbook(state, path):
    wb = Workbook()
    wb.remove(wb.active)

    all_years = set()
    for g in state["value_grid"].values():
        all_years.update(int(y) for y in g)
    for g in state["owner_grid"].values():
        all_years.update(int(y) for y in g)
    years = sorted(all_years)
    parcels = sorted(set(state["value_grid"]) | set(state["owner_grid"]) |
                     set(state["parcels"]))

    # --- Appraised Values ---
    ws = wb.create_sheet(SHEET_APPRAISED)
    ws.append(["Parcel", "Owner (current)"] + [str(y) for y in years])
    for p in parcels:
        owner = state["parcels"].get(p, {}).get("Owner (current)", "")
        row = [p, owner]
        for y in years:
            row.append(state["value_grid"].get(p, {}).get(y, None))
        ws.append(row)
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=1).fill = PARCEL_FILL
        ws.cell(row=r, column=1).font = Font(name=FONT, bold=True)
        for c in range(3, 3 + len(years)):
            cell = ws.cell(row=r, column=c)
            cell.number_format = '$#,##0;($#,##0);-'
            cell.font = BASE_FONT
    style_header(ws, 2 + len(years))
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 30
    for i in range(len(years)):
        ws.column_dimensions[get_column_letter(3 + i)].width = 13

    # --- Owner by Year ---
    ws = wb.create_sheet(SHEET_OWNER)
    ws.append(["Parcel"] + [str(y) for y in years])
    for p in parcels:
        row = [p]
        for y in years:
            row.append(state["owner_grid"].get(p, {}).get(y, None))
        ws.append(row)
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=1).fill = PARCEL_FILL
        ws.cell(row=r, column=1).font = Font(name=FONT, bold=True)
        for c in range(2, 2 + len(years)):
            ws.cell(row=r, column=c).font = BASE_FONT
    style_header(ws, 1 + len(years))
    ws.column_dimensions["A"].width = 14
    for i in range(len(years)):
        ws.column_dimensions[get_column_letter(2 + i)].width = 24

    # --- Sales History ---
    ws = wb.create_sheet(SHEET_SALES)
    ws.append(SALES_COLS)
    sales_sorted = sorted(
        state["sales"],
        key=lambda s: (str(s.get("Parcel")), str(s.get("Document Date"))),
    )
    for s in sales_sorted:
        ws.append([s.get(c) for c in SALES_COLS])
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=3).number_format = '$#,##0;($#,##0);-'
        for c in range(1, len(SALES_COLS) + 1):
            ws.cell(row=r, column=c).font = BASE_FONT
    style_header(ws, len(SALES_COLS))
    widths = [14, 14, 14, 26, 26, 22, 14, 13, 18]
    for i, w in enumerate(widths):
        ws.column_dimensions[get_column_letter(i + 1)].width = w

    # --- Parcels ---
    ws = wb.create_sheet(SHEET_PARCELS)
    ws.append(PARCEL_COLS)
    for p in parcels:
        d = state["parcels"].get(p, {"Parcel": p})
        ws.append([d.get(c, "") for c in PARCEL_COLS])
    for r in range(2, ws.max_row + 1):
        for c in range(1, len(PARCEL_COLS) + 1):
            ws.cell(row=r, column=c).font = BASE_FONT
    style_header(ws, len(PARCEL_COLS))
    widths = [14, 30, 26, 14, 8, 22, 12, 8, 20, 16, 40]
    for i, w in enumerate(widths):
        ws.column_dimensions[get_column_letter(i + 1)].width = w

    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description="Merge parcel JSON into a workbook")
    ap.add_argument("json_files", nargs="+", help="Parsed parcel JSON file(s)")
    ap.add_argument("--workbook", default="ParcelData.xlsx",
                    help="Workbook path (created if missing, grown if present)")
    args = ap.parse_args()

    state = read_existing(args.workbook)
    added = []
    for jf in args.json_files:
        with open(jf, encoding="utf-8") as f:
            data = json.load(f)
        record = extract_parcel_record(data)
        merge(state, record)
        added.append(record["parcel"])

    write_workbook(state, args.workbook)
    total = len(set(state["value_grid"]) | set(state["parcels"]))
    print(f"Merged parcel(s): {', '.join(added)}")
    print(f"Workbook now contains {total} parcel(s): {args.workbook}")


if __name__ == "__main__":
    main()
