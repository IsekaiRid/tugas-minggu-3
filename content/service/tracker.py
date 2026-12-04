"""Pipeline filter GPS + simulator desktop.

Logika filter (akurasi, umur fix, lompatan, Kalman sederhana, jeda otomatis)
dipindahkan apa adanya dari versi Kivy. Bedanya: titik tidak lagi dikirim
lewat file antar-proses, melainkan lewat callback `on_data`. File
track.jsonl tetap ditulis sebagai cadangan kalau aplikasi dimatikan OS.
"""
import json
import math
import os
import random
import time

from content.config.paths import Paths
from content.util.math_location import distance_m, is_valid_coord

MAX_ACCURACY = 40.0
FIRST_FIX_ACCURACY = 80.0
MAX_AGE = 15.0
MIN_MOVE = 5.0
PAUSE_MOVE = 6.0
MAX_SPEED = 15.0
PROCESS_NOISE = 3.0
GAP_BREAK = 15.0
PAUSE_AFTER = 8.0


class Pipeline:

    def __init__(self, on_data=None, persist=True):
        self.on_data = on_data
        self.persist = persist

        self.lat = None
        self.lon = None
        self.var = -1.0
        self.t = 0.0
        self.saved = None
        self.rejects = 0
        self.sid = 0
        self.last_fix = 0.0
        self.paused = False
        self.last_move = 0.0
        self.move_ref = None

        self._buffer = []
        self.live_path = Paths.database(Paths.TRACK)

        if persist:
            # mulai sesi baru -> kosongkan file cadangan
            try:
                open(self.live_path, "wb").close()
            except OSError:
                self.persist = False

    # ---------------- penyimpanan cadangan ----------------

    def flush(self):
        if not self._buffer or not self.persist:
            self._buffer.clear()
            return
        batch = "".join(self._buffer)
        self._buffer.clear()
        try:
            with open(self.live_path, "ab") as f:
                f.write(batch.encode("utf-8"))
        except OSError as e:
            print("[tracker] flush gagal:", repr(e))

    def _append(self, data):
        if self.on_data:
            self.on_data(data)
        if self.persist:
            self._buffer.append(json.dumps(data, separators=(",", ":")) + "\n")
            if len(self._buffer) >= 50:
                self.flush()

    # ---------------- pipeline ----------------

    def feed(self, lat, lon, acc, t):
        """True kalau fix dianggap layak (walau tidak selalu disimpan)."""
        if lat is None or lon is None or not is_valid_coord(lat, lon):
            return False

        age = time.time() - t
        if age > MAX_AGE or age < -5:
            return False

        if not acc or acc <= 0:
            acc = 10.0

        limit = FIRST_FIX_ACCURACY if self.var < 0 else MAX_ACCURACY
        if acc > limit:
            return False

        self.last_fix = time.time()

        if self.var < 0:
            self._new_segment(lat, lon, acc, t)
            return True

        dt = max(0.0, t - self.t)

        if dt > GAP_BREAK:
            self._new_segment(lat, lon, acc, t)
            return True

        d_raw = distance_m(self.lat, self.lon, lat, lon)

        if d_raw / max(dt, 1.0) > MAX_SPEED:
            self.rejects += 1
            if self.rejects < 3:
                return True
            self._new_segment(lat, lon, acc, t)
            return True

        self.rejects = 0

        self.var += dt * PROCESS_NOISE ** 2
        k = self.var / (self.var + acc * acc)

        self.lat += k * (lat - self.lat)
        self.lon += k * (lon - self.lon)

        self.var = (1 - k) * self.var
        self.t = t

        self._update_pause(acc, t)

        if self.saved is not None:
            d = distance_m(self.saved[0], self.saved[1], self.lat, self.lon)
            if d < max(MIN_MOVE, acc * 0.5):
                return True

        self._save(self.lat, self.lon, acc, t)
        return True

    def _update_pause(self, acc, t):
        if self.move_ref is None:
            self.move_ref = (self.lat, self.lon)
            self.last_move = t
            return

        d = distance_m(self.move_ref[0], self.move_ref[1], self.lat, self.lon)

        if d >= max(PAUSE_MOVE, acc * 0.5):
            self.move_ref = (self.lat, self.lon)
            self.last_move = t

            if self.paused:
                self.paused = False
                self._append({"ev": "resume", "ts": t})

        elif not self.paused and t - self.last_move >= PAUSE_AFTER:
            self.paused = True
            self._append({"ev": "pause", "ts": self.last_move})

    def _new_segment(self, lat, lon, acc, t):
        self.lat = lat
        self.lon = lon
        self.var = acc * acc
        self.t = t

        self.rejects = 0
        self.move_ref = (lat, lon)
        self.last_move = t

        if self.paused:
            self.paused = False
            self._append({"ev": "resume", "ts": t})

        self.sid = int(t)
        self._save(lat, lon, acc, t)

    def _save(self, lat, lon, acc, t):
        self.saved = (lat, lon)
        self._append({
            "lat": round(lat, 7),
            "lon": round(lon, 7),
            "acc": acc,
            "ts": t,
            "seg": self.sid,
        })


async def simulate_walk(pipeline, running):
    """Jalan kaki simulasi di sekitar Bandung (hanya untuk desktop).

    `running` adalah callable yang mengembalikan False saat harus berhenti.
    """
    import asyncio

    lat, lon = -6.9175, 107.6191
    step = 0
    while running():
        step += 1
        lat += 0.000012
        lon += 0.000015 * math.sin(step / 8.0)

        if step % 60 == 30:  # berdiri diam 15 detik -> jeda otomatis
            for _ in range(15):
                if not running():
                    return
                pipeline.feed(lat + random.gauss(0, 0.000008),
                              lon + random.gauss(0, 0.000008), 8.0, time.time())
                await asyncio.sleep(1)

        if step % 60 == 0:  # sinyal hilang 20 detik + pindah jauh -> segmen baru
            await asyncio.sleep(20)
            lat += 0.05

        pipeline.feed(lat + random.gauss(0, 0.000004),
                      lon + random.gauss(0, 0.000004), 8.0, time.time())
        await asyncio.sleep(1.5)
