import math

DIRS = (
    "Utara", "Timur Laut", "Timur", "Tenggara",
    "Selatan", "Barat Daya", "Barat", "Barat Laut",
)

SMOOTH = 0.35
MIN_SPEED = 0.6


class HeadingFilter:
    def __init__(self):
        self._sin = 0.0
        self._cos = 0.0
        self._has = False

    def reset(self):
        self._sin = 0.0
        self._cos = 0.0
        self._has = False

    def update(self, degrees, speed):
        if degrees is None:
            return
        if speed is not None and speed < MIN_SPEED:
            return
        try:
            deg = float(degrees) % 360.0
        except (TypeError, ValueError):
            return
        a = math.radians(deg)
        s = math.sin(a)
        c = math.cos(a)
        if not self._has:
            self._sin, self._cos, self._has = s, c, True
        else:
            self._sin += SMOOTH * (s - self._sin)
            self._cos += SMOOTH * (c - self._cos)

    def value(self):
        if not self._has:
            return None
        return (math.degrees(math.atan2(self._sin, self._cos)) + 360.0) % 360.0

    @staticmethod
    def label(heading):
        if heading is None:
            return ""
        return DIRS[int(((float(heading) % 360.0) + 22.5) // 45.0) % 8]