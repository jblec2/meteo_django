from django.shortcuts import render
import datetime
import io
import zipfile
import requests
import time
from pandas import date_range
from django.http import HttpResponse, FileResponse
from django.urls import reverse
from .models import EnvcaWeatherInventory
from .utils import build_bulk_params, download_periods, period_filename, fetch_csv, MAX_REQUESTS, TIMEFRAME_MAPPING
from django.views import generic
from django.utils.text import slugify

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/csv,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-CA,en;q=0.9",
    "Referer": "https://climate.weather.gc.ca/historical_data/search_historic_data_e.html",
    }


class MapView(generic.ListView):
    model = EnvcaWeatherInventory
    template_name="dashboard/map.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        stations = context["object_list"]
        context["stations_json"] = [
            {
                "name": station.name,
                "province": station.province,
                "latitude": station.latitude_decimal_degrees_field,
                "longitude": station.longitude_decimal_degrees_field,
                "climate_id": station.climate_id,
                "station_id": station.station_id,
                "download_url": reverse("dashboard:download_station", args=[station.pk]),
                "elevation_m": station.elevation_m_field,
                "first_year": station.first_year,
                "last_year": station.last_year,
                "hly_first_year": station.hly_first_year,
                "hly_last_year": station.hly_last_year,
                "dly_first_year": station.dly_first_year,
                "dly_last_year": station.dly_last_year,
                "mly_first_year": station.mly_first_year,
                "mly_last_year": station.mly_last_year
            }
            for station in stations
            if station.latitude_decimal_degrees_field is not None
            and station.longitude_decimal_degrees_field is not None
        ]
        context["amount"] = len(stations)
        return context


class DownloadView(generic.DetailView):
    model = EnvcaWeatherInventory
    template_name = "dashboard/station_form.html"

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        error = None
        if {"date_beginning", "date_end", "freq"} <= set(request.GET):
            error = self._validate(request.GET)
            if error is None:
                try:
                    return self._download(request.GET)
                except requests.RequestException:
                    error = "Could not retrieve data from Environment Canada. Please try again later."
        context = self.get_context_data(object=self.object, error=error)
        return self.render_to_response(context)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        station = self.object
        available_freqs = {
            "hourly": bool(station.hly_first_year and station.hly_last_year),
            "daily": bool(station.dly_first_year and station.dly_last_year),
            "monthly": bool(station.mly_first_year and station.mly_last_year),
        }
        context["available_freqs"] = available_freqs
        context["default_freq"] = next((freq for freq in ("hourly", "daily", "monthly") if available_freqs[freq]), None)
        return context

    def _validate(self, params):
        if not self.object.station_id:
            return "This station has no Station ID on file; data cannot be downloaded."
        if params.get("freq") not in TIMEFRAME_MAPPING:
            return "Please choose a valid data frequency."
        try:
            date_begin = datetime.date.fromisoformat(params["date_beginning"])
            date_end = datetime.date.fromisoformat(params["date_end"])
        except ValueError:
            return "Please enter valid dates."
        if date_begin > date_end:
            return "The beginning date must be before the end date."
        if not self.get_context_data()["available_freqs"][params["freq"]]:
            return "This station has no data for that frequency."
        n = sum(1 for _ in download_periods(params["freq"], date_begin, date_end))
        if n > MAX_REQUESTS:
            return f"That range needs {n} downloads; please select a shorter range (max {MAX_REQUESTS})."
        return None


    def _download(self, params):
        station = self.object
        freq = params["freq"]
        begin = datetime.date.fromisoformat(params["date_beginning"])
        end = datetime.date.fromisoformat(params["date_end"])

        buffer = io.BytesIO()
        with requests.Session() as session, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            session.headers.update(BROWSER_HEADERS)
            for i, (year, month) in enumerate(download_periods(freq, begin, end)):
                if i:
                    time.sleep(0.5)  # be polite to the server
                content = fetch_csv(
                    session,
                    build_bulk_params(station.station_id, year, month, freq),
                )
                zf.writestr(period_filename(station, freq, year, month), content)

        buffer.seek(0)
        return FileResponse(
            buffer,
            as_attachment=True,
            filename=f"{slugify(station.name)}_{station.station_id}_{freq}.zip",
            content_type="application/zip",
        )