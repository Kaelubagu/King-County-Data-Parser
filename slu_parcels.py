#!/usr/bin/env python3
"""
South Lake Union parcel lister.

Queries the King County parcel layer for every tax parcel whose geometry is
STRICTLY INSIDE a boundary polygon defined as:

    - North of Denny Way
    - East of Aurora Ave N / SR-99
    - West of I-5

Output: parcel numbers (PIN), one per line, to stdout and to a file.

"Strictly inside" is enforced with the ArcGIS spatial relationship
`esriSpatialRelContains` (boundary polygon contains the parcel): any parcel the
boundary line clips is excluded, per the chosen rule.

------------------------------------------------------------------------------
IMPORTANT - YOU MUST RUN THIS YOURSELF
This script needs live internet access to the King County GIS service. It was
NOT run for you (the build environment has no network). Run it locally:

    pip install requests pyproj shapely
    python3 slu_parcels.py                 # writes slu_parcels.txt

------------------------------------------------------------------------------
ACCURACY NOTES - READ BEFORE TRUSTING THE LIST
The boundary polygon below is an APPROXIMATION traced from the three limits you
gave, using hand-picked lon/lat vertices along Denny Way, Aurora Ave N, and the
I-5 corridor. It is good enough to enumerate the neighborhood, but the exact
parcels right on each edge depend on where precisely the line is drawn:
  * Aurora/SR-99: the road transitions to the SR-99 tunnel near the south end;
    vertices follow the surface Aurora Ave N alignment.
  * I-5: vertices follow the approximate western edge of the I-5 right-of-way,
    not the centerline.
  * Denny Way: vertices follow the street centerline.
Verify the edge parcels against the King County Parcel Viewer before relying on
them. Adjust BOUNDARY_LONLAT vertices to tighten/loosen any edge.
"""

import json
import sys

import requests

QUERY_URL = (
    "https://gisdata.kingcounty.gov/arcgis/rest/services/OpenDataPortal/"
    "property__parcel_area/MapServer/439/query"
)

# Boundary polygon, (lon, lat) WGS84. Traced clockwise around the wedge:
# Denny Way on the south, Aurora Ave N / SR-99 on the west, I-5 on the east.
# These are approximate and intended to be tuned after a visual check.
BOUNDARY_LONLAT = [
    (-122.34736, 47.61870),   # SW: Aurora Ave N & Denny Way
    (-122.34736, 47.62520),   # up Aurora Ave N (west edge)
    (-122.34330, 47.62760),   # toward Lake Union shoreline / Mercer area
    (-122.33760, 47.62760),   # east along the north limit
    (-122.33370, 47.62330),   # down the I-5 western ROW edge
    (-122.33480, 47.61905),   # I-5 ROW edge approaching Denny Way
    (-122.34736, 47.61870),   # close polygon back at Denny Way
]

# Layer spatial reference: WA State Plane North, US feet. We send the boundary
# in WGS84 (4326) and let the ArcGIS server reproject via inSR — no client-side
# projection library needed, and fewer ways to get the transform wrong.
LAYER_WKID = 2926
INPUT_WKID = 4326
OUT_FILE = "slu_parcels.txt"


def fetch_pins(ring_lonlat):
    ring_xy = [[lon, lat] for lon, lat in ring_lonlat]
    geometry = {
        "rings": [ring_xy],
        "spatialReference": {"wkid": INPUT_WKID},
    }
    params = {
        "f": "json",
        "where": "1=1",
        "geometry": json.dumps(geometry),
        "geometryType": "esriGeometryPolygon",
        "inSR": INPUT_WKID,
        # Boundary polygon CONTAINS the parcel -> parcel strictly inside.
        "spatialRel": "esriSpatialRelContains",
        "outFields": "PIN",
        "returnGeometry": "false",
        "returnExceededLimitFeatures": "true",
    }
    pins = []
    offset = 0
    page = 2000
    while True:
        params["resultOffset"] = offset
        params["resultRecordCount"] = page
        r = requests.post(QUERY_URL, data=params, timeout=60)
        r.raise_for_status()
        data = r.json()
        if "error" in data:
            raise RuntimeError(f"Service error: {data['error']}")
        feats = data.get("features", [])
        for f in feats:
            pin = f.get("attributes", {}).get("PIN")
            if pin:
                pins.append(str(pin).strip())
        if len(feats) < page:
            break
        offset += page
    # De-dupe (stacked/vertical parcels share footprints) and sort.
    return sorted(set(pins))


def main():
    pins = fetch_pins(BOUNDARY_LONLAT)
    with open(OUT_FILE, "w", encoding="utf-8") as fh:
        fh.write("\n".join(pins) + ("\n" if pins else ""))
    for p in pins:
        print(p)
    print(
        f"\n{len(pins)} parcel(s) strictly inside the boundary. "
        f"Written to {OUT_FILE}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
