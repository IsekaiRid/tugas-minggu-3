"""Arah hadap (heading) yang dihaluskan.

Versi Kivy membaca sensor rotation-vector lewat pyjnius. Flet tidak punya
akses sensor kompas, jadi arah diambil dari `heading` GPS (valid hanya saat
bergerak) dan dihaluskan dengan low-pass pada sin/cos agar tidak melompat
di 359 -> 0.
"""
import math

DIRS = (
    "Utara", "Timur Laut", "Timur", "Tenggara",
    "Selatan", "Barat Daya", "Barat", "Barat Laut",
)

SMOOTH = 0.35
MIN_SPEED = 1.0  # m/s; di bawah ini heading GPS tidak bisa dipercaya


class HeadingFilter:
    def __init__(self):
        self._sin = 0.0
        self._cos = 0.0
        self._has = False

    def reset(self):
        self._has = False

    def update(self, degrees, speed):
        if degrees is None or speed is None or speed < MIN_SPEED:
            return
        a = math.radians(degrees)
        if not self._has:
            self._sin, self._cos, self._has = math.sin(a), math.cos(a), True
        else:
            self._sin += SMOOTH * (math.sin(a) - self._sin)
            self._cos += SMOOTH * (math.cos(a) - self._cos)

    def value(self):
        if not self._has:
            return None
        return (math.degrees(math.atan2(self._sin, self._cos)) + 360) % 360

    @staticmethod
    def label(heading):
        if heading is None:
            return ""
        return DIRS[int((heading + 22.5) // 45) % 8]
