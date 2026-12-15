import datetime
import io
import zipfile

import requests
from django.http import FileResponse
from django.utils.text import slugify

BULK_URL = "https://climate.weather.gc.ca/climate_data/bulk_data_e.html"
TIMEFRAME_MAPPING = {"hourly": "1", "daily": "2", "monthly": "3"}
MAX_REQUESTS = 120


def build_bulk_params(station_id, year, month, freq):
    return {
        "format": "csv",
        "stationID": station_id,
        "Year": year,
        "Month": month,
        "Day": 14,  # ignored by the endpoint, but required
        "timeframe": TIMEFRAME_MAPPING[freq],
        "submit": "Download Data",
    }


def download_periods(freq, begin, end):
    """Yield (year, month) for each request needed, one per file the endpoint serves."""
    if freq == "hourly":
        y, m = begin.year, begin.month
        while (y, m) <= (end.year, end.month):
            yield y, m
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    elif freq == "daily":
        for y in range(begin.year, end.year + 1):
            yield y, 1
    else:  # monthly: one request returns the full record
        yield begin.year, 1


def period_filename(station, freq, year, month):
    base = f"{slugify(station.name)}_{station.station_id}"
    return {
        "hourly": f"{base}_{year}_{month:02d}.csv",
        "daily": f"{base}_{year}.csv",
        "monthly": f"{base}_all.csv",
    }[freq]

def fetch_csv(session, params):
    response = session.get(BULK_URL, params=params, timeout=30, allow_redirects=False)
    if response.is_redirect:
        raise requests.RequestException(
            f"Environment Canada redirected to {response.headers.get('Location')}"
        )
    response.raise_for_status()
    if "html" in response.headers.get("Content-Type", "").lower():
        raise requests.RequestException(f"Expected CSV but got HTML from {response.url}")
    return response.content