# King County Parcel Data Toolkit

A small pipeline that pulls public King County Assessor (eReal Property)
records and folds them into a single, growing Excel workbook.

All data is public King County Assessor record. These tools only READ pages.

## Pieces

1. **erealproperty_parser.py** — fetches & parses one parcel's detail page
   into JSON + CSVs.
2. **build_workbook.py** — merges parsed JSON into `ParcelData.xlsx`.
   Incremental: adding a new parcel grows the workbook; re-running an
   existing parcel refreshes it in place (no duplicates).
3. **erealproperty-browser-parser.js** — alternative: paste into the browser
   console while on a detail page to grab JSON/CSV without Python.

## Setup

    pip install requests beautifulsoup4 lxml openpyxl

## Usage

    # Parse a parcel
    python3 erealproperty_parser.py 1991201050 --outdir ./data

    # Merge it into the workbook (creates ParcelData.xlsx if missing)
    python3 build_workbook.py ./data/1991201050.json --workbook ParcelData.xlsx

    # Add more parcels later — same workbook just grows
    python3 erealproperty_parser.py 7228500660 --outdir ./data
    python3 build_workbook.py ./data/7228500660.json --workbook ParcelData.xlsx

    # You can also merge several at once
    python3 build_workbook.py ./data/*.json --workbook ParcelData.xlsx

## Workbook sheets

- **Appraised Values** — rows = parcels (+ current owner), columns = years,
  each cell = that year's appraised total value.
- **Owner by Year** — same grid; each cell = owner of record that year,
  reconstructed from the sales history (buyer of a sale owns the parcel from
  that year until the next sale).
- **Sales History** — one row per real sale transaction (date, price,
  seller, buyer, instrument, reason, recording numbers).
- **Parcels** — one row per parcel: current owner, address, land data,
  last-updated timestamp, source URL.

## v2 parser note

The eReal Property page is one giant nested table — section labels and
their data rows are all siblings in the same flattened cell stream, not
separate sub-tables. The parser flattens every leaf cell, finds each
section by its header label, and chunks the following cells into
fixed-width rows using the known stable column names. Empty cells are
preserved so column alignment holds (Omit Year, Tax Value Reason, etc.
are legitimately blank). This is what makes the full 1995–current tax
roll and the complete sales history come through.

## Notes & limits

- Owner-of-record per year is *inferred* from recorded sales. Where the sale
  history is incomplete, early years fall back to the oldest known seller /
  current owner. Treat it as a reconstruction, not a title report.
- Be gentle with request volume — add delays between parcels. The parser
  already retries with backoff. For large-scale collection, King County
  publishes bulk assessor data extracts that are far kinder than scraping
  the detail page repeatedly.
- Parser anchors on section header text, so it tolerates minor layout
  changes; a major page redesign would need the header matching updated.
