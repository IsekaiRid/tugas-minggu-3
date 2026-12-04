import asyncio
import importlib

import flet as ft
import flet_geolocator as fg

# Notifikasi dibuat opsional supaya aplikasi tetap jalan kalau paketnya belum ada.
try:
    import flet_notifications as fn
except ImportError:
    fn = None

from content._components.Navbar import NavBar
from content._components.ui import BG
from content.config.paths import Paths
from content.service import crash_log
from content.service.alarm_manager import AlarmManager

# Halaman dibuat saat pertama kali dibuka (startup ringan).
PAGES = {
    "Home": ("content.page.Home.page", "HomePage"),
    "Map": ("content.page.Map.page", "MapPage"),
    "Record": ("content.page.Record.page", "RecordPage"),
    "Time": ("content.page.Time.page", "TimePage"),
    "Profile": ("content.page.Profile.page", "ProfilePage"),
}


class App:
    """Konteks bersama: dipakai semua halaman lewat `ctx`."""

    def __init__(self, page: ft.Page):
        self.page = page
        self.is_mobile = page.platform in (ft.PagePlatform.ANDROID, ft.PagePlatform.IOS)
        self.pages = {}
        self.current = None
        self._nav_lock = asyncio.Lock()

        # layanan (service) Flet
        self.clipboard = ft.Clipboard()
        self.share = ft.Share()
        self.geolocator = fg.Geolocator()  # hanya untuk cek/minta izin

        self.notifications = None
        if fn is not None:
            self.notifications = fn.Notifications(
                android_default_icon="@mipmap/ic_launcher"
            )
            AlarmManager.notifications = self.notifications
        else:
            crash_log.append("[WARN] flet_notifications tidak terinstall, alarm nonaktif")

        self.stack = ft.Stack(expand=True)
        self.navbar = NavBar(on_select=self._on_nav)

    # ------------------------------------------------------------------

    async def start(self):
        page = self.page
        page.title = "JAGJAG"
        page.bgcolor = BG
        page.padding = 0
        page.theme_mode = ft.ThemeMode.LIGHT
        page.theme = ft.Theme(color_scheme_seed="#FF6822")
        page.fonts = {"Custard": "fonts/Custard.otf"}
        if not self.is_mobile:
            try:
                page.window.width = 360
                page.window.height = 640
                page.window.resizable = False
            except Exception:
                pass

        services = [self.clipboard, self.share, self.geolocator]
        if self.notifications is not None:
            services.append(self.notifications)
        page.services.extend(services)

        page.on_app_lifecycle_state_change = self._on_lifecycle
        page.add(ft.SafeArea(
            expand=True,
            content=ft.Column([self.stack, self.navbar.view], spacing=0, expand=True),
        ))

        await self.navigate("Home")
        page.run_task(self._startup_tasks)

    async def _startup_tasks(self):
        """Izin awal (Android) + jadwalkan ulang pengingat yang tersimpan."""
        if self.is_mobile:
            try:
                await self.geolocator.request_permission()
            except Exception as e:
                crash_log.append(f"[PERMISSION ERROR] lokasi: {e!r}")
            if self.notifications is not None:
                try:
                    await self.notifications.request_permissions()
                except Exception as e:
                    crash_log.append(f"[PERMISSION ERROR] notifikasi: {e!r}")

        if self.notifications is None:
            return

        data = Paths.read_json(Paths.SCHEDULES)
        for item in data if isinstance(data, list) else []:
            try:
                await AlarmManager.schedule(item["name"], item["times"])
            except Exception as e:
                crash_log.append(f"[ALARM] gagal jadwal ulang: {e!r}")

    # ------------------------------------------------------------------
    # Navigasi
    # ------------------------------------------------------------------

    def _on_nav(self, name):
        self.page.run_task(self.navigate, name)

    def _get_page(self, name):
        obj = self.pages.get(name)
        if obj is None:
            module, cls = PAGES[name]
            obj = getattr(importlib.import_module(module), cls)(self)
            obj.view.visible = False
            self.pages[name] = obj
            self.stack.controls.append(obj.view)
            self.page.update()
        return obj

    async def navigate(self, name):
        if name == self.current or name not in PAGES:
            return

        async with self._nav_lock:
            if name == self.current:
                return

            # Buat halaman baru DULU. Kalau gagal, halaman lama tetap tampil.
            try:
                obj = self._get_page(name)
            except Exception as e:
                import traceback
                crash_log.append(f"[NAV ERROR] {name}\n{traceback.format_exc()}")
                self.snack(f"Gagal membuka {name}: {e!r}")
                if self.current:
                    self.navbar.select(self.current, notify=False)
                return

            old = self.pages.get(self.current)
            if old:
                try:
                    await old.on_leave()
                except Exception as e:
                    crash_log.append(f"[NAV] on_leave {self.current}: {e!r}")
                old.view.visible = False

            obj.view.visible = True
            self.current = name
            self.navbar.select(name, notify=False)
            self.page.update()

            try:
                await obj.on_enter()
            except Exception as e:
                crash_log.append(f"[NAV] on_enter {name}: {e!r}")

    def snack(self, message):
        self.page.show_dialog(ft.SnackBar(ft.Text(message)))

    # ------------------------------------------------------------------
    # Siklus hidup aplikasi
    # ------------------------------------------------------------------

    def _on_lifecycle(self, e):
        state = e.state
        crash_log.append(f"[APP] lifecycle {state}")
        record = self.pages.get("Record")

        if state in (ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.HIDE):
            if record:
                record.suspend_ui()
        elif state in (ft.AppLifecycleState.RESUME, ft.AppLifecycleState.SHOW):
            if record:
                record.resume_ui()
        elif state == ft.AppLifecycleState.DETACH:
            crash_log.append("[CLEAN EXIT]")