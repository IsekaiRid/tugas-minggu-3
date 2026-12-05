"""Cuaca via Open-Meteo (langsung pakai latitude & longitude)."""
import asyncio
import json
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime

import flet as ft

from content.config.paths import Paths

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_COORDS = (-6.9147, 107.6098) 
CACHE_TTL = 600
TIMEOUT = 15

WMO_DESC = {
    0: "Cerah",
    1: "Cerah Berawan",
    2: "Berawan",
    3: "Mendung",
    45: "Kabut",
    48: "Kabut",
    51: "Gerimis",
    53: "Gerimis",
    55: "Gerimis",
    61: "Hujan",
    63: "Hujan",
    65: "Hujan Lebat",
    80: "Hujan Lokal",
    81: "Hujan",
    82: "Hujan Lebat",
    95: "Hujan Petir",
    96: "Hujan Petir",
    99: "Hujan Petir",
}


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


class WeatherManager:
    _mem = None

    @classmethod
    async def fetch(cls, lat=None, lon=None, force=False, **kwargs):
        if lat is None or lon is None:
            lat, lon = DEFAULT_COORDS
        lat, lon = float(lat), float(lon)
        key = f"{lat:.3f},{lon:.3f}"

        mem = cls._mem
        if (not force and mem and mem.get("coord_key") == key
                and (time.time() - mem["fetched_at"]) < CACHE_TTL):
            return mem, None

        try:
            raw = await asyncio.to_thread(cls._download, lat, lon)
            result = cls.parse(raw, lat, lon, key)
            cls._mem = result
            cls._save(result)
            return result, None
        except Exception as e:
            cached = cls._load(key)
            return (dict(cached, stale=True) if cached else None), str(e)

    @staticmethod
    def _download(lat, lon):
        query = urllib.parse.urlencode({
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,cloud_cover,weather_code",
            "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m,cloud_cover,weather_code",
            "timezone": "auto",
            "forecast_days": 2,
        })
        url = f"{OPEN_METEO_URL}?{query}"
        req = urllib.request.Request(url, headers={"User-Agent": "JagJag/0.1"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as r:
            return json.loads(r.read().decode("utf-8"))

    @staticmethod
    def _dt(text):
        try:
            clean = str(text).replace("T", " ")[:19]
            if len(clean) == 16:
                clean += ":00"
            return datetime.strptime(clean, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None

    @classmethod
    def parse(cls, data, lat, lon, key):
        hourly = data.get("hourly") or {}
        times = hourly.get("time") or []
        temps = hourly.get("temperature_2m") or []
        hus = hourly.get("relative_humidity_2m") or []
        wss = hourly.get("wind_speed_10m") or []
        tccs = hourly.get("cloud_cover") or []
        codes = hourly.get("weather_code") or []

        slots = []
        for i, t_str in enumerate(times):
            dt_obj = cls._dt(t_str)
            if not dt_obj:
                continue
            code = codes[i] if i < len(codes) else 0
            desc = WMO_DESC.get(int(code) if code is not None else -1, "Berawan")
            slots.append({
                "dt": dt_obj.strftime("%Y-%m-%d %H:%M:%S"),
                "t": temps[i] if i < len(temps) else None,
                "hu": hus[i] if i < len(hus) else None,
                "ws": wss[i] if i < len(wss) else None,
                "tcc": tccs[i] if i < len(tccs) else None,
                "desc": desc,
            })

        if not slots:
            raise ValueError("Data cuaca kosong")

        return {
            "coord_key": key,
            "fetched_at": time.time(),
            "location": f"{lat:.4f}, {lon:.4f}",
            "slots": slots,
            "stale": False,
        }

    @classmethod
    def select(cls, slots, count=8):
        now = datetime.now()
        current = 0
        for i, s in enumerate(slots):
            if cls._dt(s["dt"]) <= now:
                current = i
            else:
                break
        return slots[current], slots[current + 1: current + 1 + count]

    @staticmethod
    def icon_for(desc, hour):
        d = (desc or "").lower()
        night = hour < 6 or hour >= 18
        if "petir" in d:
            return ft.Icons.THUNDERSTORM
        if "lebat" in d:
            return ft.Icons.WATER_DROP
        if "hujan" in d or "gerimis" in d:
            return ft.Icons.UMBRELLA
        if "kabut" in d:
            return ft.Icons.FOGGY
        if "cerah berawan" in d:
            return ft.Icons.NIGHTS_STAY if night else ft.Icons.FILTER_DRAMA
        if "berawan" in d or "mendung" in d:
            return ft.Icons.CLOUD
        if "cerah" in d:
            return ft.Icons.NIGHTLIGHT_ROUND if night else ft.Icons.WB_SUNNY
        return ft.Icons.CLOUD

    @classmethod
    def _save(cls, result):
        try:
            Paths.write_json(result, Paths.WEATHER_CACHE)
        except OSError as e:
            print("[weather] gagal simpan cache:", e)

    @classmethod
    def _load(cls, key):
        data = Paths.read_json(Paths.WEATHER_CACHE)
        return data if isinstance(data, dict) and data.get("coord_key") == key else None