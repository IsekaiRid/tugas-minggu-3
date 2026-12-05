import asyncio
import inspect
import logging
from datetime import date, datetime

import flet as ft
import flet_geolocator as fg

from content._components.ui import (
    ACCENT, BG, CARD, DIVIDER, ERROR, ICON_BG, MUTED, ORANGE, SOFT, TEXT,
    button, card, icon_badge, number_filter, outlined_field, section_label, txt,
)
from content.service.profile_manager import Profiles
from content.service.weather_manager import WeatherManager

GPS_TIMEOUT = 20  # detik

# Lokasi GPS disimpan di level modul: hidup selama aplikasi berjalan,
# jadi GPS cukup dibaca SEKALI per sekali buka aplikasi.
_session_geo = {"coords": None, "tried": False, "lock": None}


async def _read_gps(ctx):
    """Baca posisi GPS satu kali. Hasil: (lat, lon) atau None."""
    geo = ctx.geolocator
    status = await geo.get_permission_status()
    if status in (
        fg.GeolocatorPermissionStatus.DENIED,
        fg.GeolocatorPermissionStatus.UNABLE_TO_DETERMINE,
    ):
        status = await geo.request_permission()
    if status in (
        fg.GeolocatorPermissionStatus.DENIED,
        fg.GeolocatorPermissionStatus.DENIED_FOREVER,
        fg.GeolocatorPermissionStatus.UNABLE_TO_DETERMINE,
    ):
        return None
    if not await geo.is_location_service_enabled():
        return None
    pos = await asyncio.wait_for(geo.get_current_position(), GPS_TIMEOUT)
    if pos is None:
        return None
    return (pos.latitude, pos.longitude)


async def get_session_location(ctx, retry=False):
    """Ambil lokasi untuk cuaca.

    - Kalau sudah pernah berhasil, pakai hasil lama (GPS tidak dibaca lagi).
    - Kalau pernah gagal, tidak dicoba lagi kecuali retry=True (tombol refresh).
    - Di desktop (tanpa GPS) hasilnya None, jadi WeatherManager memakai lokasi bawaannya.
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
    """Panggil WeatherManager.fetch, sertakan lat/lon kalau fungsinya mendukung."""
    kwargs = {"force": force}
    if coords:
        params = inspect.signature(WeatherManager.fetch).parameters
        if "lat" in params and "lon" in params:
            kwargs["lat"], kwargs["lon"] = coords
        else:
            logging.warning("WeatherManager.fetch belum menerima parameter lat/lon")
    return await WeatherManager.fetch(**kwargs)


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
        self._request_id = 0
        self._profile_dialog_open = False

        self.location = txt("Memuat lokasi...", size=14, max_lines=1, expand=True)
        self.temp = txt("--°", size=44, weight=ft.FontWeight.W_500)
        self.desc = txt("Memuat cuaca...", size=14, color=MUTED)
        self.icon = ft.Icon(ft.Icons.CLOUD, size=44, color=ACCENT)
        self.hu_col, self.hu = _stat(ft.Icons.WATER_DROP_OUTLINED, "Kelembapan")
        self.ws_col, self.ws = _stat(ft.Icons.AIR, "Angin")
        self.tcc_col, self.tcc = _stat(ft.Icons.CLOUD_OUTLINED, "Awan")
        self.status = txt("", size=12, color=SOFT, align=ft.TextAlign.CENTER)
        self.forecast = ft.Row(spacing=12, scroll=ft.ScrollMode.AUTO, height=156)

        now_card = card(ft.Column([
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

        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Column([
                ft.Container(
                    padding=ft.Padding.only(left=20, right=20, top=20, bottom=24),
                    content=ft.Column([
                        section_label("CUACA HARI INI"), now_card,
                        section_label("PRAKIRAAN 24 JAM"), self.forecast, self.status,
                    ], spacing=18),
                ),
            ], scroll=ft.ScrollMode.AUTO, expand=True),
        )

    # ---------------- siklus halaman ----------------

    async def on_enter(self):
        await self.refresh_weather()
        if not Profiles.Exists():
            self.show_profile_dialog()

    async def on_leave(self):
        pass

    # ---------------- cuaca ----------------

    async def _on_refresh(self, e):
        # tombol refresh: kalau GPS sebelumnya gagal, boleh dicoba lagi
        await self.refresh_weather(force=True, retry_gps=True)

    async def refresh_weather(self, force=False, retry_gps=False):
        if self._loading:
            return
        self._loading = True
        self._request_id += 1
        rid = self._request_id

        result = None
        try:
            if _session_geo["coords"] is None:
                self.status.value = "Mencari lokasi GPS..."
                self.status.update()
            coords = await get_session_location(self.ctx, retry=retry_gps)

            self.status.value = "Memuat cuaca..."
            self.status.update()
            result, error = await fetch_weather(force, coords)
        except Exception:
            logging.exception("Gagal meminta data cuaca")
            result = None

        self._loading = False
        if rid != self._request_id:
            return
        self._apply_weather(result)

    def _apply_weather(self, result):
        if not result:
            self.status.value = "Gagal memuat cuaca. Periksa koneksi internet."
            self.status.update()
            return
        try:
            now_slot, upcoming = WeatherManager.select(result["slots"])
            now_dt = WeatherManager._dt(now_slot["dt"])

            self.location.value = str(result.get("location") or "-")
            self.temp.value = _num(now_slot.get("t"), "°")
            self.desc.value = now_slot.get("desc") or "-"
            self.icon.icon = WeatherManager.icon_for(now_slot.get("desc") or "", now_dt.hour)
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

            self._update_forecast(upcoming)
            self.view.update()
        except Exception:
            logging.exception("Gagal memproses data cuaca")
            self.status.value = "Data cuaca tidak dapat diproses."
            self.status.update()

    def _update_forecast(self, upcoming):
        today = datetime.now().date()
        cards = []
        for slot in upcoming:
            dt = WeatherManager._dt(slot["dt"])
            stamp = dt.strftime("%H:%M")
            if dt.date() != today:
                stamp = "Bsk " + stamp
            cards.append((
                stamp,
                WeatherManager.icon_for(slot.get("desc") or "", dt.hour),
                _num(slot.get("t"), "°"),
                slot.get("desc") or "-",
            ))

        signature = tuple((s, str(i), t, d) for s, i, t, d in cards)
        if signature == self._signature:
            return
        self._signature = signature
        self.forecast.controls = [_slot_card(*c) for c in cards]

    # ---------------- dialog buat profil ----------------

    def show_profile_dialog(self):
        if self._profile_dialog_open:
            return
        self._profile_dialog_open = True
        page = self.ctx.page

        nama = outlined_field("Nama")
        tanggal = outlined_field("Tanggal lahir", read_only=True,
                                 suffix_icon=ft.Icons.CALENDAR_MONTH)
        berat = outlined_field("Berat badan (kg)", keyboard_type=ft.KeyboardType.NUMBER,
                               input_filter=number_filter())
        tinggi = outlined_field("Tinggi badan (cm)", keyboard_type=ft.KeyboardType.NUMBER,
                                input_filter=number_filter())

        def picked(e):
            if e.control.value:
                tanggal.value = e.control.value.strftime("%d/%m/%Y")
                tanggal.error = None
                tanggal.update()

        def open_picker(e):
            try:
                d = datetime.strptime(tanggal.value, "%d/%m/%Y")
            except (ValueError, TypeError):
                d = datetime(2000, 1, 1)
            page.show_dialog(ft.DatePicker(
                value=d, first_date=datetime(1900, 1, 1),
                last_date=datetime.combine(date.today(), datetime.min.time()),
                on_change=picked,
            ))

        tanggal.on_click = open_picker

        def to_float(text):
            try:
                v = float(str(text).replace(",", "."))
                return v if v > 0 else None
            except ValueError:
                return None

        def save(e):
            n = nama.value.strip()
            try:
                datetime.strptime(tanggal.value.strip(), "%d/%m/%Y")
                tgl_ok = True
            except ValueError:
                tgl_ok = False
            b, t = to_float(berat.value), to_float(tinggi.value)

            nama.error = None if n else "Wajib diisi"
            tanggal.error = None if tgl_ok else "Pilih tanggal lahir"
            berat.error = None if b else "Isi angka > 0"
            tinggi.error = None if t else "Isi angka > 0"
            for f in (nama, tanggal, berat, tinggi):
                f.update()
            if not (n and tgl_ok and b and t):
                return

            try:
                Profiles.CreateData(n, tanggal.value.strip(), b, t)
            except Exception:
                logging.exception("Gagal menyimpan profil")
                return
            self._profile_dialog_open = False
            page.pop_dialog()

        page.show_dialog(ft.AlertDialog(
            modal=True, scrollable=True, bgcolor="#F3EDF7",
            title=ft.Text("Buat Profil"),
            content=ft.Column([
                txt("Isi data dirimu dulu sebelum mulai.", color=MUTED),
                nama, tanggal, berat, tinggi,
            ], tight=True, spacing=14, width=320),
            actions=[button("Simpan", save, bgcolor=ORANGE)],
        ))