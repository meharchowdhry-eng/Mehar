#!/usr/bin/env python3
"""Turn scraped JSW MG Motor India outlet records (JSON) into a formatted Excel sheet.

Input JSON: a list of objects with keys
  name, outlet_type, address, phone, latitude, longitude, facilities (list), source
Usage: python build_excel.py outlets.json output.xlsx
"""
import json, re, sys
from collections import Counter
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FILL = PatternFill("solid", fgColor="A1002B")  # MG red
HFONT = Font(bold=True, color="FFFFFF")
FACILITIES = ["Service Center", "Body Shop", "EV", "Showroom"]


def parse(r):
    name = re.sub(r"\s+", " ", r.get("name", "")).strip()
    addr = re.sub(r"\s*,\s*(,\s*)*", ", ", re.sub(r"\s+", " ", r.get("address", ""))).strip(" ,")
    m = re.search(r"(?:,\s*)?([A-Za-z &]+)\s*-\s*(\d{6})\s*$", addr)
    state, pin = (m.group(1).strip(), m.group(2)) if m else ("", "")
    dealer = re.sub(r"^MG\s+", "", name.split(",")[0]).strip()
    if "," not in name:
        dealer = re.sub(r"\s*(WORKSHOP|BODYSHOP|SERVICE|SALES).*$", "", dealer, flags=re.I).strip()
    city = ""
    parts = [p.strip() for p in addr[: m.start()].split(",")] if m else []
    if parts:
        city = parts[-1].title()
        if city.lower() in ("delhi", "new delhi", "delh"):
            city = "Delhi"
    lat, lon = r.get("latitude") or "", r.get("longitude") or ""
    fac = set(r.get("facilities") or [])
    return [
        name, dealer, r.get("outlet_type", ""), addr, city, state, pin,
        re.sub(r"^Phone:\s*", "", r.get("phone", "") or ""),
        float(lat) if lat else "", float(lon) if lon else "",
        f"https://www.google.com/maps/search/?api=1&query={lat},{lon}" if lat and lon else "",
        *["Yes" if f in fac else "No" for f in FACILITIES],
        r.get("source", ""),
    ]


HEAD = ["Outlet Name", "Dealer Group", "Outlet Type", "Address", "City / Area", "State", "PIN Code",
        "Phone", "Latitude", "Longitude", "Google Maps", "Service Centre", "Body Shop", "EV Service",
        "Showroom", "Source"]
WIDTH = {"Outlet Name": 46, "Dealer Group": 18, "Address": 70, "Google Maps": 12, "Source": 34}


def main(src, dst):
    rows = [parse(r) for r in json.load(open(src))]
    rows.sort(key=lambda x: (x[2], x[5], x[4], x[0]))
    wb = Workbook(); ws = wb.active; ws.title = "MG Workshops"
    ws.append(HEAD)
    for r in rows:
        ws.append(r)
    for c in ws[1]:
        c.fill, c.font, c.alignment = FILL, HFONT, Alignment(wrap_text=True, vertical="center")
    for i, h in enumerate(HEAD, 1):
        ws.column_dimensions[get_column_letter(i)].width = WIDTH.get(h, max(11, len(h) + 2))
    g = HEAD.index("Google Maps") + 1
    for (c,) in ws.iter_rows(min_row=2, min_col=g, max_col=g):
        if c.value:
            c.hyperlink, c.value, c.font = c.value, "Open map", Font(color="0563C1", underline="single")
    ws.freeze_panes = "B2"; ws.auto_filter.ref = ws.dimensions
    s = wb.create_sheet("Summary")
    s.append(["Total outlets", len(rows)]); s["A1"].font = Font(bold=True); s.append([])
    for title, idx in [("Outlet Type", 2), ("State", 5), ("Dealer Group", 1)]:
        s.append([title, "Outlets"])
        for c in s[s.max_row]:
            c.fill, c.font = FILL, HFONT
        for k, n in Counter(r[idx] or "Unknown" for r in rows).most_common():
            s.append([k, n])
        s.append([])
    s.column_dimensions["A"].width = 30
    wb.save(dst)
    print(f"Saved {len(rows)} outlets to {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
