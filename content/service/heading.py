import math

DIRS = (
    "Utara", "Timur Laut", "Timur", "Tenggara",
    "Selatan", "Barat Daya", "Barat", "Barat Laut",
)

SMOOTH = 0.35
SENSOR_SMOOTH = 0.25   # kecilkan (mis. 0.15) kalau jarum gemetar saat diam
MIN_SPEED = 0.6
TRACK_MIN_M = 2.5
M_PER_DEG = 111320.0


class HeadingFilter:
    def __init__(self):
        self.reset()

    def reset(self):
        self._sin = self._cos = 0.0
        self._has = False
        self._ssin = self._scos = 0.0   # arah dari magnetometer
        self._shas = False
        self._ref = None  # titik acuan untuk bearing dari jalur

    def _push(self, deg, sensor=False):
        a = math.radians(deg)
        s, c = math.sin(a), math.cos(a)
        if sensor:
            if not self._shas:
                self._ssin, self._scos, self._shas = s, c, True
            else:
                self._ssin += SENSOR_SMOOTH * (s - self._ssin)
                self._scos += SENSOR_SMOOTH * (c - self._scos)
            return
        if not self._has:
            self._sin, self._cos, self._has = s, c, True
        else:
            self._sin += SMOOTH * (s - self._sin)
            self._cos += SMOOTH * (c - self._cos)

    def update(self, degrees, speed, sensor=False):
        """Arah dari GPS (hanya saat bergerak) atau dari magnetometer (sensor=True)."""
        if degrees is None:
            return
        if not sensor and (speed is None or speed < MIN_SPEED):
            return
        try:
            deg = float(degrees)
        except (TypeError, ValueError):
            return
        if not math.isfinite(deg) or deg < 0:  # -1 / NaN = arah tidak diketahui
            return
        self._push(deg % 360.0, sensor)

    def update_track(self, lat, lon):
        """Arah dari jalur yang direkam. Jalan di desktop/simulasi dan tidak
        bergantung pada kecepatan GPS."""
        if self._ref is None:
            self._ref = (lat, lon)
            return
        dy = lat - self._ref[0]
        dx = (lon - self._ref[1]) * math.cos(math.radians(lat))
        if math.hypot(dx, dy) * M_PER_DEG < TRACK_MIN_M:
            return
        self._push(math.degrees(math.atan2(dx, dy)) % 360.0)
        self._ref = (lat, lon)

    def value(self):
        if self._shas:                      # sensor ada -> selalu dipakai
            return (math.degrees(math.atan2(self._ssin, self._scos)) + 360.0) % 360.0
        if not self._has:
            return None
        return (math.degrees(math.atan2(self._sin, self._cos)) + 360.0) % 360.0

    @staticmethod
    def label(heading):
        if heading is None:
            return ""
        return DIRS[int(((float(heading) % 360.0) + 22.5) // 45.0) % 8]