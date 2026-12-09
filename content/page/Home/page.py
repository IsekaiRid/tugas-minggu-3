import asyncio
import inspect
import logging
import time
from datetime import datetime

import flet as ft
import flet_geolocator as fg

from content._components.ui import (
    ACCENT, BG, DIVIDER, ICON_BG, MUTED, SOFT,
    card, section_label, txt,
)
from content.page.Kamala.page import KamalaMascotDialog
from content.service.profile_manager import Profiles
from content.service.weather_manager import WeatherManager

GPS_TIMEOUT = 12        # detik; posisi baru untuk cuaca
LAST_KNOWN_TIMEOUT = 3  # detik
MIN_REFRESH = 600       # detik; lewati fetch otomatis jika data masih baru
_session_geo = {"coords": None, "tried": False, "lock": None}
_geo_setup = {"lock": None}

# Dicek sekali saja, bukan di setiap fetch
_FETCH_PARAMS = inspect.signature(WeatherManager.fetch).parameters
_FETCH_HAS_COORDS = "lat" in _FETCH_PARAMS and "lon" in _FETCH_PARAMS


# ---------------- helper GPS (dipakai juga oleh halaman Record) ----------------

async def ensure_geo(ctx):
    """Pastikan Geolocator terdaftar di page.services sebelum dipakai.

    Tanpa ini, semua `await geo...` bisa menggantung tanpa error.
    Dilindungi lock supaya pemanggilan bersamaan (mis. preflight + warm start
    di halaman Record) tidak memakai geolocator yang belum siap.
    """
    if _geo_setup["lock"] is None:
        _geo_setup["lock"] = asyncio.Lock()
    async with _geo_setup["lock"]:
        geo = getattr(ctx, "geolocator", None)
        if geo is None:
            geo = getattr(ctx, "_geo_ready", None)
        if geo is None:
            geo = fg.Geolocator()
            try:
                ctx.geolocator = geo
            except Exception:
                ctx._geo_ready = geo
        if geo not in ctx.page.services:
            ctx.page.services.append(geo)
            ctx.page.update()
            await asyncio.sleep(0.5)  # beri waktu service terpasang di sisi Flutter
        return geo


def remember_coords(lat, lon):
    """Simpan posisi terakhir yang valid supaya halaman lain bisa memakainya."""
    _session_geo["coords"] = (lat, lon)


def last_known_coords():
    return _session_geo["coords"]


def _android_config(accuracy, force_lm=False):
    """Konfigurasi Android untuk get_current_position."""
    try:
        return fg.GeolocatorAndroidConfiguration(
            accuracy=accuracy,
            force_location_manager=force_lm,
        )
    except TypeError:
        # Versi flet_geolocator lama tanpa force_location_manager
        return fg.GeolocatorConfiguration(accuracy=accuracy)


async def _read_gps(ctx):
    """Baca posisi GPS satu kali. Hasil: (lat, lon) atau None.

    Urutan: posisi terakhir (hampir instan) -> posisi baru (akurasi LOW)
    -> posisi baru lewat LocationManager langsung (untuk HP yang fused-nya lambat).
    """
    geo = await ensure_geo(ctx)
    print("[gps] geolocator siap")

    status = await asyncio.wait_for(geo.get_permission_status(), 5)
    if status in (
        fg.GeolocatorPermissionStatus.DENIED,
        fg.GeolocatorPermissionStatus.UNABLE_TO_DETERMINE,
    ):
        print("[gps] minta izin...")
        # beri waktu cukup supaya user sempat menjawab dialog izin
        status = await asyncio.wait_for(geo.request_permission(), 30)
    if status in (
        fg.GeolocatorPermissionStatus.DENIED,
        fg.GeolocatorPermissionStatus.DENIED_FOREVER,
        fg.GeolocatorPermissionStatus.UNABLE_TO_DETERMINE,
    ):
        print("[gps] izin ditolak:", status)
        return None

    print("[gps] cek GPS aktif...")
    if not await asyncio.wait_for(geo.is_location_service_enabled(), 5):
        print("[gps] GPS mati")
        return None

    # 1) Posisi terakhir: hampir instan, cukup untuk cuaca
    print("[gps] coba posisi terakhir...")
    try:
        last = await asyncio.wait_for(geo.get_last_known_position(), LAST_KNOWN_TIMEOUT)
        if last:
            return (last.latitude, last.longitude)
    except Exception as e:
        print("[gps] posisi terakhir gagal:", repr(e))

    # 2) Tidak ada cache: minta posisi baru (cuaca tidak butuh akurasi tinggi)
    attempts = [
        ("fused", fg.GeolocatorConfiguration(accuracy=fg.GeolocatorPositionAccuracy.LOW)),
    ]
    if ctx.page.platform == ft.PagePlatform.ANDROID:
        attempts.append(
            ("location_manager",
             _android_config(fg.GeolocatorPositionAccuracy.LOW, force_lm=True))
        )

    for name, cfg in attempts:
        print(f"[gps] ambil posisi baru ({name})...")
        try:
            pos = await asyncio.wait_for(
                geo.get_current_position(configuration=cfg), GPS_TIMEOUT
            )
            if pos:
                return (pos.latitude, pos.longitude)
        except asyncio.TimeoutError:
            print(f"[gps] timeout ({name})")
        except Exception as e:
            print(f"[gps] gagal ({name}):", repr(e))
    return None


async def get_session_location(ctx, retry=False):
    """Ambil lokasi untuk cuaca (di-cache per sesi).

    - Kalau sudah pernah berhasil, pakai hasil lama.
    - Kalau pernah gagal, tidak dicoba lagi kecuali retry=True.
    - Di desktop hasilnya None, jadi WeatherManager memakai lokasi bawaannya.
    """
    s = _session_geo
    if s["coords"] is not None:
        return s["coords"]
    if s["tried"] and not retry:
        return None

    if s["lock"] is None:
        s["lock"] = asyncio.Lock()
    async with s["lock"]:
        if s["coords"] is not None:
            return s["coords"]
        if s["tried"] and not retry:
            return None
        s["tried"] = True
        if not ctx.is_mobile:
            return None
        try:
            s["coords"] = await _read_gps(ctx)
        except asyncio.TimeoutError:
            logging.warning("GPS timeout saat mengambil lokasi cuaca")
        except Exception:
            logging.exception("Gagal membaca GPS untuk cuaca")
        return s["coords"]


async def fetch_weather(force, coords):
    kwargs = {"force": force}
    if coords:
        if _FETCH_HAS_COORDS:
            kwargs["lat"], kwargs["lon"] = coords
        else:
            logging.warning("WeatherManager.fetch belum menerima parameter lat/lon")
    return await WeatherManager.fetch(**kwargs)


# ---------------- UI helper ----------------

def _num(value, suffix=""):
    try:
        return f"{round(float(value))}{suffix}"
    except (TypeError, ValueError):
        return "-"


def _stat(icon, caption):
    value = txt("-", size=14, weight=ft.FontWeight.BOLD, align=ft.TextAlign.CENTER)
    col = ft.Column(
        [ft.Icon(icon, size=22, color=ACCENT), value,
         txt(caption, size=11, color=MUTED, align=ft.TextAlign.CENTER)],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=4, expand=True,
    )
    return col, value


def _slot_card(stamp, icon, temp, desc):
    return card(
        ft.Column(
            [txt(stamp, size=12, color=MUTED, weight=ft.FontWeight.BOLD,
                 align=ft.TextAlign.CENTER),
             ft.Icon(icon, size=36, color=ACCENT),
             txt(temp, size=20, weight=ft.FontWeight.BOLD, align=ft.TextAlign.CENTER),
             txt(desc, size=12, color=SOFT, align=ft.TextAlign.CENTER, max_lines=1)],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6,
        ),
        padding=12, radius=20, width=112, height=148,
    )


class HomePage:
    def __init__(self, ctx):
        self.ctx = ctx
        self._loading = False
        self._signature = None
        self._ok_at = 0.0  # waktu (monotonic) terakhir berhasil memuat cuaca
        self.kamala_dialog = KamalaMascotDialog(ctx.page)

        self.location = txt("Memuat lokasi...", size=14, max_lines=1, expand=True)
        self.temp = txt("--°", size=44, weight=ft.FontWeight.W_500)
        self.desc = txt("Memuat cuaca...", size=14, color=MUTED)
        self.icon = ft.Icon(ft.Icons.CLOUD, size=44, color=ACCENT)
        self.hu_col, self.hu = _stat(ft.Icons.WATER_DROP_OUTLINED, "Kelembapan")
        self.ws_col, self.ws = _stat(ft.Icons.AIR, "Angin")
        self.tcc_col, self.tcc = _stat(ft.Icons.CLOUD_OUTLINED, "Awan")
        self.status = txt("", size=12, color=SOFT, align=ft.TextAlign.CENTER)
        self.forecast = ft.ListView(horizontal=True, spacing=12, height=156)

        self.now_card = card(ft.Column([
            ft.Row([
                ft.Icon(ft.Icons.LOCATION_ON_OUTLINED, size=22, color=ACCENT),
                self.location,
                ft.IconButton(ft.Icons.REFRESH, icon_color=ACCENT,
                              on_click=self._on_refresh),
            ], spacing=8),
            ft.Row([
                ft.Container(width=76, height=76, bgcolor=ICON_BG, border_radius=24,
                             alignment=ft.Alignment.CENTER, content=self.icon),
                ft.Column([self.temp, self.desc], spacing=0),
            ], spacing=16),
            ft.Divider(color=DIVIDER),
            ft.Row([self.hu_col, self.ws_col, self.tcc_col], spacing=8),
        ], spacing=14))

        main_content = ft.Column([
            ft.Container(
                padding=ft.Padding.only(left=20, right=20, top=20, bottom=24),
                content=ft.Column([
                    section_label("CUACA HARI INI"), self.now_card,
                    section_label("PRAKIRAAN 24 JAM"), self.forecast, self.status,
                ], spacing=18),
            ),
        ], scroll=ft.ScrollMode.AUTO, expand=True)

        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Stack([main_content, self.kamala_dialog.overlay], expand=True),
        )

    # ---------------- siklus halaman ----------------

    async def on_enter(self):
        # Dialog profil tampil duluan, tidak menunggu GPS/jaringan.
        # Dibungkus supaya error dialog tidak menghentikan pemuatan cuaca.
        if not Profiles.Exists():
            try:
                self.kamala_dialog.open_profile_setup()
            except Exception:
                logging.exception("Gagal membuka dialog profil")
        await self.refresh_weather()

    async def on_leave(self):
        pass

    # ---------------- cuaca ----------------

    def _set_status(self, text):
        if self.status.value != text:
            self.status.value = text
            self.status.update()

    async def _on_refresh(self, e):
        await self.refresh_weather(force=True, retry_gps=True)

    async def refresh_weather(self, force=False, retry_gps=False):
        if self._loading:
            return
        if not force and time.monotonic() - self._ok_at < MIN_REFRESH:
            return

        self._loading = True
        result = None
        try:
            searching_gps = (
                self.ctx.is_mobile
                and _session_geo["coords"] is None
                and (retry_gps or not _session_geo["tried"])
            )
            self._set_status("Mencari lokasi GPS..." if searching_gps else "Memuat cuaca...")
            coords = await get_session_location(self.ctx, retry=retry_gps)

            if searching_gps:
                self._set_status("Memuat cuaca...")
            result, _ = await fetch_weather(force, coords)
        except Exception:
            logging.exception("Gagal meminta data cuaca")
        finally:
            self._loading = False

        self._apply_weather(result)

    def _apply_weather(self, result):
        if not result:
            self._set_status("Gagal memuat cuaca. Periksa koneksi internet.")
            return
        try:
            now_slot, upcoming = WeatherManager.select(result["slots"])
            now_dt = WeatherManager._dt(now_slot["dt"])
            desc = now_slot.get("desc") or ""

            self.location.value = str(result.get("location") or "-")
            self.temp.value = _num(now_slot.get("t"), "°")
            self.desc.value = desc or "-"
            self.icon.icon = WeatherManager.icon_for(desc, now_dt.hour)
            self.hu.value = _num(now_slot.get("hu"), "%")
            self.ws.value = _num(now_slot.get("ws"), " km/j")
            self.tcc.value = _num(now_slot.get("tcc"), "%")

            if result.get("stale"):
                self.status.value = "Data tersimpan (offline) · Sumber: BMKG"
            elif result.get("fetched_at"):
                jam = datetime.fromtimestamp(result["fetched_at"]).strftime("%H:%M")
                self.status.value = f"Diperbarui {jam} · Sumber: BMKG"
            else:
                self.status.value = "Sumber: BMKG"

            # Hanya update bagian yang berubah, bukan seluruh halaman
            self.now_card.update()
            self.status.update()
            if self._update_forecast(upcoming):
                self.forecast.update()

            if not result.get("stale"):
                self._ok_at = time.monotonic()
        except Exception:
            logging.exception("Gagal memproses data cuaca")
            self._set_status("Data cuaca tidak dapat diproses.")

    def _update_forecast(self, upcoming):
        """Return True kalau isi forecast berubah."""
        today = datetime.now().date()
        cards = []
        for slot in upcoming:
            dt = WeatherManager._dt(slot["dt"])
            stamp = dt.strftime("%H:%M")
            if dt.date() != today:
                stamp = "Bsk " + stamp
            desc = slot.get("desc") or ""
            cards.append((
                stamp,
                WeatherManager.icon_for(desc, dt.hour),
                _num(slot.get("t"), "°"),
                desc or "-",
            ))

        signature = tuple((s, str(i), t, d) for s, i, t, d in cards)
        if signature == self._signature:
            return False
        self._signature = signature
        self.forecast.controls = [_slot_card(*c) for c in cards]
        return True