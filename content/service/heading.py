import math
import threading

DIRS = (
    "Utara", "Timur Laut", "Timur", "Tenggara",
    "Selatan", "Barat Daya", "Barat", "Barat Laut",
)

# Smoothing
GPS_SMOOTH = 0.35
SENSOR_SMOOTH = 0.35        # naik dari 0.25 → lebih responsif
MIN_SPEED = 0.6
TRACK_MIN_M = 2.5
M_PER_DEG = 111320.0

# Sensor quality gate
SENSOR_OUTLIER_DEG = 90.0   # naik dari 60 → toleran saat berputar cepat
SENSOR_OUTLIER_MAX = 5      # naik dari 3 → lebih toleran
SENSOR_MIN_MAG = 0.05       # magnitudo vektor minimum (0..1)


class HeadingFilter:
    """Filter arah gabungan GPS + magnetometer dengan smoothing vektor sin/cos.

    Thread-safe: `update()` bisa dipanggil dari thread sensor Flutter,
    `value()` dari event loop utama.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        with self._lock:
            self._sin = self._cos = 0.0
            self._has = False
            self._ref = None
            self._ssin = self._scos = 0.0
            self._shas = False
            self._sensor_outliers = 0

    # ---------- internal ----------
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
            self._sin += GPS_SMOOTH * (s - self._sin)
            self._cos += GPS_SMOOTH * (c - self._cos)

    def _is_sensor_outlier(self, deg):
        if not self._shas:
            return False
        cur = (math.degrees(math.atan2(self._ssin, self._scos)) + 360.0) % 360.0
        diff = abs(((deg - cur + 180.0) % 360.0) - 180.0)
        return diff > SENSOR_OUTLIER_DEG

    # ---------- publik ----------
    def update(self, degrees, speed, sensor=False):
        """Thread-safe. Bisa dipanggil dari thread sensor."""
        if degrees is None:
            return
        try:
            deg = float(degrees)
        except (TypeError, ValueError):
            return
        if not math.isfinite(deg) or deg < 0:
            return
        deg %= 360.0

        with self._lock:
            if sensor:
                # tolak outlier berturut-turut, tapi setelah N kali terima
                if self._is_sensor_outlier(deg):
                    self._sensor_outliers += 1
                    if self._sensor_outliers < SENSOR_OUTLIER_MAX:
                        return
                else:
                    self._sensor_outliers = 0
                self._push(deg, sensor=True)
                return

            # GPS heading hanya valid saat bergerak
            if speed is None or speed < MIN_SPEED:
                return
            self._push(deg)

    def update_track(self, lat, lon):
        with self._lock:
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
        """Thread-safe. Arah aktif: magnetometer jika ada, kalau tidak GPS/track."""
        with self._lock:
            if self._shas:
                # validasi magnitudo — jika noise, fallback ke GPS
                mag = math.hypot(self._ssin, self._scos)
                if mag >= SENSOR_MIN_MAG:
                    return (math.degrees(math.atan2(self._ssin, self._scos)) + 360.0) % 360.0
                # magnetometer noise, coba GPS
            if not self._has:
                return None
            return (math.degrees(math.atan2(self._sin, self._cos)) + 360.0) % 360.0

    def has_sensor(self):
        with self._lock:
            return self._shas

    def has_gps(self):
        with self._lock:
            return self._has

    def magnitude(self):
        with self._lock:
            if self._shas:
                return math.hypot(self._ssin, self._scos)
            if self._has:
                return math.hypot(self._sin, self._cos)
            return 0.0

    @staticmethod
    def label(heading):
        if heading is None:
            return ""
        return DIRS[int(((float(heading) % 360.0) + 22.5) // 45.0) % 8]