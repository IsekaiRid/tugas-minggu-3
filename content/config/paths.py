"""Lokasi file data & helper baca/tulis JSON.

Di Android/iOS hasil `flet build`, Flet mengisi env FLET_APP_STORAGE_DATA
(folder privat aplikasi yang persisten). Di desktop dipakai folder `data/`
di root proyek, sama seperti versi Kivy.
"""
import json
import os
from pathlib import Path


class Paths:
    SRC_DIR = Path(__file__).resolve().parent.parent.parent
    DATABASE_DIR = Path(
        os.environ.get("FLET_APP_STORAGE_DATA") or SRC_DIR / "data"
    )

    TRACK = "track.jsonl"
    PROFILE = "profiles.json"
    SCHEDULES = "schedules.json"
    HISTORY = "history.json"
    CRASH = "crash.log"
    WEATHER_CACHE = "weather_cache.json"

    @classmethod
    def database(cls, *parts) -> str:
        cls.DATABASE_DIR.mkdir(parents=True, exist_ok=True)
        return str(cls.DATABASE_DIR.joinpath(*parts))

    @classmethod
    def read_json(cls, *parts):
        try:
            with open(cls.database(*parts), encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    @classmethod
    def write_json(cls, data, *parts):
        path = cls.database(*parts)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
