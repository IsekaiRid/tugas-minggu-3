"""Cuaca BMKG. Jaringan dijalankan di thread (asyncio.to_thread)."""
import asyncio
import json
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime

import flet as ft

from content.config.paths import Paths

API_URL = "https://api.bmkg.go.id/publik/prakiraan-cuaca"
DEFAULT_ADM4 = "32.73.01.1004"
CACHE_TTL = 600
TIMEOUT = 15


def _ssl_context():
    # Python di Android tidak selalu punya CA store sistem -> pakai certifi.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


class WeatherManager:
    _mem = None

    @classmethod
    async def fetch(cls, adm4=DEFAULT_ADM4, force=False):
        """Return (result, error). result bisa tetap ada walau error (cache lama)."""
        mem = cls._mem
        if (not force and mem and mem["adm4"] == adm4
                and time.time() - mem["fetched_at"] < CACHE_TTL):
            return mem, None

        try:
            raw = await asyncio.to_thread(cls._download, adm4)
            result = cls.parse(raw, adm4)
            cls._mem = result
            cls._save(result)
            return result, None
        except Exception as e:
            cached = cls._load(adm4)
            return (dict(cached, stale=True) if cached else None), str(e)

    @staticmethod
    def _download(adm4):
        url = f"{API_URL}?{urllib.parse.urlencode({'adm4': adm4})}"
        req = urllib.request.Request(url, headers={"User-Agent": "JagJag/0.1"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as r:
            return json.loads(r.read().decode("utf-8"))

    # ------------------------------------------------------------------
    @staticmethod
    def _dt(text):
        try:
            return datetime.strptime(str(text)[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None

    @classmethod
    def parse(cls, data, adm4):
        lokasi = data.get("lokasi") or {}
        first = (data.get("data") or [{}])[0]

        slots = []
        for day in first.get("cuaca", []):
            for s in day:
                slots.append({
                    "dt": str(s.get("local_datetime", "")),
                    "t": s.get("t"),
                    "hu": s.get("hu"),
                    "ws": s.get("ws"),
                    "tcc": s.get("tcc"),
                    "desc": s.get("weather_desc") or "",
                })

        slots = [s for s in slots if cls._dt(s["dt"])]
        slots.sort(key=lambda s: s["dt"])
        if not slots:
            raise ValueError("Data cuaca kosong")

        place = ", ".join(
            x for x in (lokasi.get("desa"), lokasi.get("kecamatan"), lokasi.get("kotkab")) if x
        )

        return {
            "adm4": adm4,
            "fetched_at": time.time(),
            "location": place or adm4,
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
        if "hujan" in d:
            return ft.Icons.UMBRELLA
        if "kabut" in d or "kabur" in d:
            return ft.Icons.FOGGY
        if "asap" in d:
            return ft.Icons.DEHAZE
        if "cerah berawan" in d:
            return ft.Icons.NIGHTS_STAY if night else ft.Icons.FILTER_DRAMA
        if "berawan" in d:
            return ft.Icons.CLOUD
        if "cerah" in d:
            return ft.Icons.NIGHTLIGHT_ROUND if night else ft.Icons.WB_SUNNY
        return ft.Icons.CLOUD

    # ------------------------------------------------------------------
    @classmethod
    def _save(cls, result):
        try:
            Paths.write_json(result, Paths.WEATHER_CACHE)
        except OSError as e:
            print("[weather] gagal simpan cache:", e)

    @classmethod
    def _load(cls, adm4):
        data = Paths.read_json(Paths.WEATHER_CACHE)
        return data if isinstance(data, dict) and data.get("adm4") == adm4 else None
