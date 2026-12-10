import math

DIRS = (
    "Utara", "Timur Laut", "Timur", "Tenggara",
    "Selatan", "Barat Daya", "Barat", "Barat Laut",
)

SMOOTH = 0.35
MIN_SPEED = 0.6        
TRACK_MIN_M = 2.5      
M_PER_DEG = 111320.0


class HeadingFilter:
    def __init__(self):
        self.reset()

    def reset(self):
        self._sin = self._cos = 0.0
        self._has = False
        self._ref = None  # titik acuan untuk bearing dari jalur

    def _push(self, deg):
        a = math.radians(deg)
        s, c = math.sin(a), math.cos(a)
        if not self._has:
            self._sin, self._cos, self._has = s, c, True
        else:
            self._sin += SMOOTH * (s - self._sin)
            self._cos += SMOOTH * (c - self._cos)

    def update(self, degrees, speed):
        """Arah dari sensor GPS. Hanya dipakai kalau bergerak dan nilainya valid."""
        if degrees is None or speed is None or speed < MIN_SPEED:
            return
        try:
            deg = float(degrees)
        except (TypeError, ValueError):
            return
        if not math.isfinite(deg) or deg < 0:  # -1 / NaN = arah tidak diketahui
            return
        self._push(deg % 360.0)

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
        if not self._has:
            return None
        return (math.degrees(math.atan2(self._sin, self._cos)) + 360.0) % 360.0

    @staticmethod
    def label(heading):
        if heading is None:
            return ""
        return DIRS[int(((float(heading) % 360.0) + 22.5) // 45.0) % 8]