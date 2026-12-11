import inspect
import logging
import time
from contextlib import suppress
from datetime import datetime

import flet as ft

from content._components.ui import (
    ACCENT, BG, DIVIDER, ICON_BG, MUTED, SOFT,
    card, section_label, txt,
)
from content.page.Kamala.page import KamalaMascotDialog
from content.service.location_store import get_coords
from content.service.profile_manager import Profiles
from content.service.weather_manager import WeatherManager
from content.util.math_location import distance_m

MIN_REFRESH = 600  # detik; lewati fetch otomatis jika data masih baru

# Home tidak memakai GPS. Posisi cuaca = pusat Kota Bandung sampai halaman
# Record mengirim posisi baru lewat location_store.
MOVE_REFRESH_M = 3000  # pindah lebih dari ini -> muat ulang cuaca

# Dicek sekali saja, bukan di setiap fetch
_FETCH_PARAMS = inspect.signature(WeatherManager.fetch).parameters
_FETCH_HAS_COORDS = "lat" in _FETCH_PARAMS and "lon" in _FETCH_PARAMS


async def fetch_weather(force, coords):
    kwargs = {"force": force}
    if coords:
        if _FETCH_HAS_COORDS:
            kwargs["lat"], kwargs["lon"] = coords
        # kalau fetch() belum menerima lat/lon, WeatherManager memakai
        # lokasi bawaannya sendiri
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
        self._now_signature = None
        self._ok_at = 0.0  # waktu (monotonic) terakhir berhasil memuat cuaca
        self._coords = None  # koordinat yang dipakai pada pemuatan terakhir
        self._fetch_task = None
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
        # Dialog profil tampil duluan, tidak menunggu jaringan.
        # Dibungkus supaya error dialog tidak menghentikan pemuatan cuaca.
        if not Profiles.Exists():
            try:
                self.kamala_dialog.open_profile_setup()
            except Exception:
                logging.exception("Gagal membuka dialog profil")
        if self._fetch_task is None or self._fetch_task.done():
            self._fetch_task = self.ctx.page.run_task(self.refresh_weather)

    async def on_leave(self):
        if self._fetch_task is not None and not self._fetch_task.done():
            with suppress(Exception):
                self._fetch_task.cancel()
        self._fetch_task = None

    # ---------------- cuaca ----------------

    def _set_status(self, text):
        if self.status.value != text:
            self.status.value = text
            with suppress(Exception):
                self.status.update()

    async def _on_refresh(self, e):
        await self.refresh_weather(force=True)

    async def refresh_weather(self, force=False):
        if self._loading:
            return

        coords = get_coords()
        moved = (
            self._coords is None
            or distance_m(self._coords[0], self._coords[1], coords[0], coords[1])
            > MOVE_REFRESH_M
        )
        if not force and not moved and time.monotonic() - self._ok_at < MIN_REFRESH:
            return

        self._loading = True
        result = None
        try:
            self._set_status("Memuat cuaca...")
            result, _ = await fetch_weather(force or moved, coords)
        except Exception:
            logging.exception("Gagal meminta data cuaca")
        finally:
            self._loading = False

        self._apply_weather(result)
        if result and not result.get("stale"):
            self._coords = coords

    def _apply_weather(self, result):
        if not result:
            self._set_status("Gagal memuat cuaca. Periksa koneksi internet.")
            return
        try:
            now_slot, upcoming = WeatherManager.select(result["slots"])
            now_dt = WeatherManager._dt(now_slot["dt"])
            desc = now_slot.get("desc") or ""

            loc_val = str(result.get("location") or "-")
            temp_val = _num(now_slot.get("t"), "°")
            desc_val = desc or "-"
            icon_val = WeatherManager.icon_for(desc, now_dt.hour)
            hu_val = _num(now_slot.get("hu"), "%")
            ws_val = _num(now_slot.get("ws"), " km/j")
            tcc_val = _num(now_slot.get("tcc"), "%")

            now_sig = (loc_val, temp_val, desc_val, str(icon_val), hu_val, ws_val, tcc_val)
            if now_sig != self._now_signature:
                self._now_signature = now_sig
                self.location.value = loc_val
                self.temp.value = temp_val
                self.desc.value = desc_val
                self.icon.icon = icon_val
                self.hu.value = hu_val
                self.ws.value = ws_val
                self.tcc.value = tcc_val
                with suppress(Exception):
                    self.now_card.update()

            if result.get("stale"):
                status_val = "Data tersimpan (offline) · Sumber: BMKG"
            elif result.get("fetched_at"):
                jam = datetime.fromtimestamp(result["fetched_at"]).strftime("%H:%M")
                status_val = f"Diperbarui {jam} · Sumber: BMKG"
            else:
                status_val = "Sumber: BMKG"
            self._set_status(status_val)

            if self._update_forecast(upcoming):
                with suppress(Exception):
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