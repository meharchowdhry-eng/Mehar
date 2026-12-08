# Hyundai India Workshop Scraper

Pulls every Hyundai service workshop listed on the Hyundai India website and saves the list to an Excel file.

It reads the same data the website's **Find a Dealer → Service** page uses (`api-pp.hyundai.co.in/service/dealer/getDealersByLatLonModel`, dealer category 2). That service only answers within 100 km of a point. To cover the whole country, the script checks a grid of points across India and drops duplicates.

## Setup

```bash
pip install -r requirements.txt
```

## Usage

```bash
# All workshops in India (about 900 lookups, roughly 6–10 minutes)
python hyundai_workshops.py

# Only some states or cities (it still searches all of India, then filters)
python hyundai_workshops.py --state Maharashtra --state Gujarat -o west.xlsx
python hyundai_workshops.py --city Pune

# Around one place only (fast): within about 100 km of Bengaluru
python hyundai_workshops.py --near 12.9716,77.5946 -o bengaluru.xlsx

# Only certain workshop types
python hyundai_workshops.py --type "Service Main Workshop" --type "Service Branch Workshop"
```

Options: `-o/--output`, `--near LAT,LON`, `--radius` (max 100 km), `--step` (grid spacing in degrees, default 1.0, keep it at 1.25 or less), `--state`, `--city`, `--type`, `--delay` (seconds between requests, default 0.4).

## What's in the Excel file

**Workshops sheet**: one row per workshop with these columns: ID, dealer name, workshop type, area, city, state, PIN, full address, phone, mobiles, email, website, latitude/longitude, a clickable Google Maps link, and Yes/No flags for body shop, EV service, online booking, mobile service and wheelchair access. The header row stays visible as you scroll, and every column has a filter.

**Summary sheet**: the total, plus counts by state and by workshop type.

Workshop types the site uses include *Service Main Workshop*, *Service Branch Workshop*, *HASC-A / HASC-B* (Hyundai Authorised Service Centres) and *Service RSO*.

`sample_mumbai_workshops.xlsx` is real output for the Mumbai area (28 workshops) so you can see the format.

## Notes

- This is not an official API. If Hyundai changes its website the script may stop working. To find the new address, open the dealer page in your browser, open DevTools → Network, pick the **Service** tab and look for the `getDealers…` request.
- Requests are spaced out on purpose. Please keep the delay and don't run many copies at the same time.
