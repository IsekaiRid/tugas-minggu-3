import asyncio
import json
import math
import random
import time

from content.config.paths import Paths
from content.page.Map.page import DEFAULT_CENTER
from content.util.math_location import (
    DEFAULT_WEIGHT_KG,
    calories_from_movement,
    distance_m,
    is_valid_coord,
    valid_weight,
)

MAX_ACCURACY = 40.0
FIRST_FIX_ACCURACY = 80.0
POOR_ACCURACY_M = 20.0
MAX_AGE = 30.0
MIN_MOVE = 2.5
PAUSE_MOVE = 5.0
MAX_SPEED = 15.0
PROCESS_NOISE = 3.0
GAP_BREAK = 15.0
PAUSE_AFTER = 8.0
REJECT_NEW_SEG_LIMIT = 4


class Pipeline:

    def __init__(self, on_data=None, persist=True, weight_kg=DEFAULT_WEIGHT_KG):
        self.on_data = on_data
        self.persist = persist
        self.weight_kg = valid_weight(weight_kg)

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

        self.total_distance_m = 0.0
        self.total_calories = 0.0
        self._last_saved_t = 0.0
        self._saved_sid = None
        self._buffer = []
        self.live_path = Paths.database(Paths.TRACK)

        if persist:
            try:
                with open(self.live_path, "wb"):
                    pass
            except OSError:
                self.persist = False

    # ---------------- penyimpanan cadangan ----------------

    def flush(self):
        if not self._buffer:
            return
        if not self.persist:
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
            try:
                self.on_data(data)
            except Exception as e:
                print("[tracker] callback error:", repr(e))
        if self.persist:
            self._buffer.append(json.dumps(data, separators=(",", ":")) + "\n")
            if len(self._buffer) >= 50:
                self.flush()

    # ---------------- segmen & jeda otomatis ----------------

    def _new_segment(self, lat, lon, acc, t):
        self.sid += 1
        self.lat = float(lat)
        self.lon = float(lon)
        self.var = max(float(acc), 1.0) ** 2
        self.t = float(t)
        self.saved = (self.lat, self.lon)
        self.move_ref = (self.lat, self.lon)
        self.last_move = self.t
        self.rejects = 0
        if self.paused:
            self.paused = False
            self._append({"ev": "resume", "ts": self.t})
        self._last_saved_t = self.t
        self._saved_sid = self.sid
        self._append({
            "lat": self.lat,
            "lon": self.lon,
            "ts": self.t,
            "seg": self.sid,
            "accuracy": float(acc),
            "speed": 0.0,
        })

    def _set_paused(self, paused, t):
        if self.paused == paused:
            return
        self.paused = paused
        self._append({"ev": "pause" if paused else "resume", "ts": float(t)})

    def _update_calories(self, d_step, dt, speed_mps):
        if d_step <= 0 or dt <= 0:
            return
        self.total_distance_m += d_step
        self.total_calories += calories_from_movement(d_step, dt, self.weight_kg)

    # ---------------- pipeline ----------------

    def feed(self, lat, lon, acc, t):
        """True kalau fix dianggap layak (walau tidak selalu disimpan)."""
        if lat is None or lon is None:
            return False
        try:
            lat = float(lat)
            lon = float(lon)
            t = float(t)
        except (TypeError, ValueError):
            return False

        if not (math.isfinite(lat) and math.isfinite(lon) and math.isfinite(t)):
            return False

        if not is_valid_coord(lat, lon):
            return False

        now = time.time()
        age = now - t
        if age > MAX_AGE or age < -15.0:
            return False

        if not acc or acc <= 0:
            acc = 10.0
        acc = float(acc)
        if not math.isfinite(acc):
            acc = 10.0

        limit = FIRST_FIX_ACCURACY if self.var < 0 else MAX_ACCURACY
        if acc > limit:
            return False

        self.last_fix = now

        if self.var < 0:
            self._new_segment(lat, lon, acc, t)
            return True

        dt = max(0.0, t - self.t)
        if dt > GAP_BREAK:
            self._new_segment(lat, lon, acc, t)
            return True

        d_raw = distance_m(self.lat, self.lon, lat, lon)
        if dt > 0 and (d_raw / dt) > MAX_SPEED:
            self.rejects += 1
            if self.rejects >= REJECT_NEW_SEG_LIMIT:
                self._new_segment(lat, lon, acc, t)
                return True
            return False

        self.rejects = 0

        # Prediksi & update Kalman 1D per sumbu (lat & lon)
        if dt > 0:
            self.var += (PROCESS_NOISE * dt) ** 2
        meas_var = max(acc, 1.0) ** 2
        gain = self.var / (self.var + meas_var)
        k_lat = self.lat + gain * (lat - self.lat)
        k_lon = self.lon + gain * (lon - self.lon)
        self.var = (1.0 - gain) * self.var

        step_dist = distance_m(self.lat, self.lon, k_lat, k_lon)
        speed_mps = (step_dist / dt) if dt > 0 else 0.0

        self.lat = k_lat
        self.lon = k_lon
        self.t = t

        # Cek pergerakan untuk jeda otomatis
        if self.move_ref is None:
            self.move_ref = (self.lat, self.lon)
            self.last_move = t

        min_move_req = MIN_MOVE * 1.5 if acc > POOR_ACCURACY_M else MIN_MOVE
        pause_move_req = PAUSE_MOVE * 1.4 if acc > POOR_ACCURACY_M else PAUSE_MOVE

        moved_from_ref = distance_m(self.move_ref[0], self.move_ref[1], self.lat, self.lon)
        if moved_from_ref >= pause_move_req:
            self.move_ref = (self.lat, self.lon)
            self.last_move = t
            if self.paused:
                self._set_paused(False, t)
        elif (t - self.last_move) >= PAUSE_AFTER and not self.paused:
            self._set_paused(True, t)

        if self.paused:
            return True

        if self.saved is None:
            self.saved = (self.lat, self.lon)
            self._last_saved_t = t
            self._saved_sid = self.sid

        d_saved = distance_m(self.saved[0], self.saved[1], self.lat, self.lon)
        if d_saved >= min_move_req:
            step_dt = max(0.0, t - self._last_saved_t) if self._saved_sid == self.sid else dt
            self._update_calories(d_saved, step_dt, speed_mps)
            self.saved = (self.lat, self.lon)
            self._last_saved_t = t
            self._saved_sid = self.sid
            self._append({
                "lat": self.lat,
                "lon": self.lon,
                "ts": self.t,
                "seg": self.sid,
                "accuracy": acc,
                "speed": speed_mps,
            })

        return True


async def simulate_walk(pipeline, is_running):
    """Simulasi jalur memutar di sekitar DEFAULT_CENTER untuk pengujian desktop."""
    base_lat, base_lon = float(DEFAULT_CENTER[0]), float(DEFAULT_CENTER[1])
    radius_m = 45.0
    angle = 0.0
    step_angle = 0.14

    while is_running():
        lat = base_lat + (radius_m * math.sin(angle)) / 111320.0
        lon = base_lon + (radius_m * math.cos(angle)) / (
            111320.0 * max(0.1, math.cos(math.radians(base_lat)))
        )
        jitter_lat = random.uniform(-0.8, 0.8) / 111320.0
        jitter_lon = random.uniform(-0.8, 0.8) / 111320.0
        pipeline.feed(lat + jitter_lat, lon + jitter_lon, acc=6.0, t=time.time())
        angle += step_angle
        await asyncio.sleep(1.0)