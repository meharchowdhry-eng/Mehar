#!/usr/bin/env python3
"""
Hyundai India workshop (service centre) scraper -> Excel.

Uses the same public JSON endpoint that the "Find a Dealer" page on
hyundai.com/in uses when you pick the "Service" tab:

    https://api-pp.hyundai.co.in/service/dealer/getDealersByLatLonModel
        ?dealerCategoryId=2&latitude=..&longitude=..&distance=100&modelId=

The endpoint only answers for a limited radius around a point (100 km is the
largest the website offers), so to cover the whole country the script sweeps
a grid of points across India and merges the results, removing duplicates.

Examples
--------
    # Every Hyundai workshop in India (takes a few minutes)
    python hyundai_workshops.py

    # Only Maharashtra and Gujarat
    python hyundai_workshops.py --state Maharashtra --state Gujarat

    # Workshops within ~100 km of a point (Bengaluru)
    python hyundai_workshops.py --near 12.9716,77.5946 -o bengaluru.xlsx
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from collections import Counter
from typing import Iterable

import requests
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

API_HOSTS = [
    "https://api-pp.hyundai.co.in/service/dealer/getDealersByLatLonModel",
    "https://api.hyundai.co.in/service/dealer/getDealersByLatLonModel",
]
SERVICE_CATEGORY = 2  # 1 = showroom, 2 = service / workshop
MAX_RADIUS_KM = 100

# Rough bounding box of India (incl. J&K, North-East, Andaman & Nicobar).
INDIA_BBOX = (6.0, 37.5, 68.0, 97.5)  # lat_min, lat_max, lon_min, lon_max

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Origin": "https://www.hyundai.com",
    "Referer": "https://www.hyundai.com/in/en/click-to-buy/find-a-dealer-and-website",
}

# (Excel header, API field or callable)
COLUMNS = [
    ("Workshop ID", "id"),
    ("Dealer Name", "dealerName"),
    ("Workshop Type", "dealerTypeDesc"),
    ("Location / Area", "location"),
    ("City", "city"),
    ("State", "state"),
    ("PIN Code", "postCode"),
    ("Address", lambda r: _clean(r.get("address1") or r.get("address"))),
    ("Address (City/State/PIN)", lambda r: _clean(r.get("address2"))),
    ("Phone", lambda r: _clean(r.get("phone"))),
    ("Mobile 1", "mobile1"),
    ("Mobile 2", "mobile2"),
    ("Email", lambda r: r.get("email") or r.get("email1")),
    ("Website", "website"),
    ("Latitude", "latitude"),
    ("Longitude", "longitude"),
    ("Google Maps", lambda r: _maps_link(r)),
    ("Body Shop", "bodyShop"),
    ("EV Service", lambda r: bool(r.get("electric") or r.get("cretaEv"))),
    ("Online Booking", "onlineBooking"),
    ("Mobile Service", "mobileService"),
    ("Wheelchair Access", "wheelChair"),
]


def _clean(text) -> str:
    if not text:
        return ""
    parts = [p.strip(" ,") for p in str(text).replace("\r", "\n").split("\n")]
    return ", ".join(p for p in parts if p)


def _maps_link(r: dict) -> str:
    lat, lon = r.get("latitude"), r.get("longitude")
    if lat in (None, "", 0) or lon in (None, "", 0):
        return ""
    return f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #
class HyundaiClient:
    def __init__(self, delay: float = 0.4, retries: int = 4, timeout: int = 30):
        self.s = requests.Session()
        self.s.headers.update(HEADERS)
        self.delay = delay
        self.retries = retries
        self.timeout = timeout

    def workshops_near(self, lat: float, lon: float, radius_km: int = MAX_RADIUS_KM) -> list[dict]:
        params = {
            "dealerCategoryId": SERVICE_CATEGORY,
            "latitude": f"{lat:.5f}",
            "longitude": f"{lon:.5f}",
            "distance": radius_km,
            "modelId": "",
        }
        last_err = None
        for attempt in range(self.retries):
            for url in API_HOSTS:
                try:
                    resp = self.s.get(url, params=params, timeout=self.timeout)
                    if resp.status_code == 200:
                        data = resp.json()  # the API sends JSON as text/html
                        time.sleep(self.delay)
                        return data if isinstance(data, list) else []
                    last_err = f"HTTP {resp.status_code}: {resp.text[:120]}"
                except (requests.RequestException, ValueError) as e:
                    last_err = str(e)
            time.sleep(2 ** attempt)
        print(f"  ! giving up on ({lat:.2f},{lon:.2f}): {last_err}", file=sys.stderr)
        return []


def india_grid(step_deg: float) -> Iterable[tuple[float, float]]:
    """Grid of points over India's bounding box.

    With step <= 1.25 deg the farthest any spot can be from a grid point is
    < 100 km, so a 100 km search radius leaves no gaps.
    """
    lat_min, lat_max, lon_min, lon_max = INDIA_BBOX
    lat = lat_min
    while lat <= lat_max + 1e-9:
        lon = lon_min
        while lon <= lon_max + 1e-9:
            yield round(lat, 4), round(lon, 4)
            lon += step_deg
        lat += step_deg


def scrape(points: list[tuple[float, float]], client: HyundaiClient, radius_km: int) -> dict[int, dict]:
    found: dict[int, dict] = {}
    total = len(points)
    for i, (lat, lon) in enumerate(points, 1):
        rows = client.workshops_near(lat, lon, radius_km)
        new = 0
        for r in rows:
            key = r.get("id") or (r.get("dealerName"), r.get("address1"))
            if key not in found:
                found[key] = r
                new += 1
        print(f"[{i:>4}/{total}] ({lat:6.2f},{lon:6.2f})  {len(rows):>3} hits, "
              f"{new:>3} new  | total {len(found)}", flush=True)
    return found


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
HEADER_FILL = PatternFill("solid", fgColor="002C5F")  # Hyundai navy
HEADER_FONT = Font(bold=True, color="FFFFFF")


def _value(row: dict, src):
    v = src(row) if callable(src) else row.get(src)
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, str):
        return v.strip()
    return "" if v is None else v


def write_excel(rows: list[dict], path: str) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Workshops"
    ws.append([h for h, _ in COLUMNS])
    for r in rows:
        ws.append([_value(r, src) for _, src in COLUMNS])

    for cell in ws[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions

    widths = {"Address": 60, "Address (City/State/PIN)": 32, "Google Maps": 18,
              "Dealer Name": 32, "Email": 34, "Website": 32, "Phone": 26}
    maps_col = [h for h, _ in COLUMNS].index("Google Maps") + 1
    for idx, (h, _) in enumerate(COLUMNS, 1):
        ws.column_dimensions[get_column_letter(idx)].width = widths.get(h, max(12, len(h) + 2))
    for row in ws.iter_rows(min_row=2, min_col=maps_col, max_col=maps_col):
        c = row[0]
        if c.value:
            c.hyperlink, c.value = c.value, "Open map"
            c.font = Font(color="0563C1", underline="single")

    # Summary sheet
    s = wb.create_sheet("Summary")
    s.append(["Total workshops", len(rows)])
    s["A1"].font = Font(bold=True)
    s.append([])
    s.append(["State", "Workshops"])
    for c in s[3]:
        c.fill, c.font = HEADER_FILL, HEADER_FONT
    for state, n in sorted(Counter(r.get("state") or "Unknown" for r in rows).items()):
        s.append([state, n])
    s.append([])
    start = s.max_row + 1
    s.append(["Workshop Type", "Workshops"])
    for c in s[start]:
        c.fill, c.font = HEADER_FILL, HEADER_FONT
    for t, n in Counter(r.get("dealerTypeDesc") or "Unknown" for r in rows).most_common():
        s.append([t, n])
    s.column_dimensions["A"].width = 32
    s.column_dimensions["B"].width = 14

    wb.save(path)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Scrape Hyundai India workshop locations to Excel.")
    p.add_argument("-o", "--output", default="hyundai_india_workshops.xlsx", help="Excel file to write")
    p.add_argument("--near", metavar="LAT,LON", help="only search around this point instead of all India")
    p.add_argument("--radius", type=int, default=MAX_RADIUS_KM, help="search radius in km (max 100)")
    p.add_argument("--step", type=float, default=1.0, help="grid spacing in degrees for the all-India sweep")
    p.add_argument("--state", action="append", help="keep only these states (repeatable)")
    p.add_argument("--city", action="append", help="keep only these cities (repeatable)")
    p.add_argument("--type", action="append", dest="types",
                   help='keep only these workshop types, e.g. "Service Main Workshop" (repeatable)')
    p.add_argument("--delay", type=float, default=0.4, help="seconds to wait between requests")
    a = p.parse_args(argv)

    radius = max(1, min(a.radius, MAX_RADIUS_KM))
    if a.near:
        lat, lon = (float(x) for x in a.near.split(","))
        points = [(lat, lon)]
    else:
        if a.step > 1.25:
            print("warning: --step above 1.25 can leave gaps between search circles", file=sys.stderr)
        points = list(india_grid(a.step))

    print(f"Querying {len(points)} point(s), radius {radius} km ...")
    found = scrape(points, HyundaiClient(delay=a.delay), radius)
    rows = list(found.values())

    def keep(r, field, wanted):
        return not wanted or (r.get(field) or "").strip().lower() in {w.lower() for w in wanted}

    rows = [r for r in rows if keep(r, "state", a.state) and keep(r, "city", a.city)
            and keep(r, "dealerTypeDesc", a.types)]
    rows.sort(key=lambda r: (r.get("state") or "", r.get("city") or "", r.get("dealerName") or ""))

    if not rows:
        print("No workshops found (check your network connection or filters).", file=sys.stderr)
        return 1
    write_excel(rows, a.output)
    print(f"\nSaved {len(rows)} workshops to {a.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
