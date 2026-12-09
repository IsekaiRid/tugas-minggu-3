import asyncio
import math
import time

import flet as ft
import flet_geolocator as fg
import flet_map as fm

from content._components.ui import BG, ERROR, MUTED, ORANGE, SURFACE, button, txt
from content.page.Map.page import DEFAULT_CENTER, make_tile_layer
from content.service import location_store
from content.service.heading import HeadingFilter
from content.service.history_manager import HistoryManager
from content.service.tracker import Pipeline, simulate_walk
from content.util.math_location import (
    distance_m,
    fmt_clock,
    fmt_distance,
    movement_meters_calories,
    valid_weight,
)

# ---------- Ringkas: satu stream GPS, satu ticker, sensor ringan ----------
ENABLE_COMPASS = True
SHOW_DEBUG = True
STOP_CONFIRM_SECONDS = 3
GPS_INTERVAL_MS = 2000
GPS_DISTANCE_FILTER = 5
GPS_LOST_AFTER = 30.0
GPS_HEARTBEAT_LOG = 10.0
TICK_SECONDS = 0.5

# ---------- Gerak marker mulus ----------
ENABLE_GLIDE = True
GLIDE_SECONDS = GPS_INTERVAL_MS / 1000 * 0.95
GLIDE_FPS = 8
GLIDE_MAX_M = 60.0
GLIDE_LAG_LIMIT = 0.3
MARKER_MIN_MOVE_M = 2.0

PREVIEW_MAX_ACCURACY = 150.0

MAP_INITIAL_ZOOM = 16
MAP_MIN_ZOOM = 10
MAP_MAX_ZOOM = 21
MARKER_SIZE = 20

# ---------- Kompas ----------
ACC_INTERVAL_MS = 1000
MAG_INTERVAL_MS = 400
COMPASS_UI_MIN_DELTA = 5.0
HEADING_UI_EVERY = 2
GPS_HEADING_MIN_SPEED = 1.0
GPS_HEADING_FRESH_S = 4.0
ACC_ALPHA = 0.2
MAG_ALPHA = 0.25
HEADING_ALPHA = 0.3
TILT_FLAT_THRESHOLD = 0.7


def tilt_compensated_heading(acc, mag):
    ax, ay, az = acc
    ex, ey, ez = mag
    hx = ey * az - ez * ay
    hy = ez * ax - ex * az
    hz = ex * ay - ey * ax
    h_sq = hx * hx + hy * hy + hz * hz

    if h_sq < 0.1:
        return None

    inv_h = 1.0 / math.sqrt(h_sq)
    hx, hy, hz = hx * inv_h, hy * inv_h, hz * inv_h

    a_len = math.sqrt(ax * ax + ay * ay + az * az)
    if a_len < 1e-6:
        return None

    ax, ay, az = ax / a_len, ay / a_len, az / a_len
    mx = ay * hz - az * hy
    my = az * hx - ax * hz
    mz = ax * hy - ay * hx

    if abs(az) >= TILT_FLAT_THRESHOLD:
        east, north = hy, my
    else:
        east, north = -hz, -mz

    return math.degrees(math.atan2(east, north)) % 360.0


class MagCompass:
    """Arah kompas dari sensor, dihaluskan (aman di sekitar 0/360)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.acc = None
        self.mag = None
        self._sin = None
        self._cos = None
        self.value = None

    @staticmethod
    def _lp(old, new, k):
        if old is None:
            return tuple(new)
        return tuple(o + k * (n - o) for o, n in zip(old, new))

    def feed_acc(self, x, y, z):
        self.acc = self._lp(self.acc, (x, y, z), ACC_ALPHA)

    def feed_mag(self, x, y, z):
        self.mag = self._lp(self.mag, (x, y, z), MAG_ALPHA)

        if self.acc is None:
            return self.value

        raw = tilt_compensated_heading(self.acc, self.mag)
        if raw is None:
            return self.value

        r = math.radians(raw)
        s, c = math.sin(r), math.cos(r)

        if self._sin is None:
            self._sin, self._cos = s, c
        else:
            self._sin += HEADING_ALPHA * (s - self._sin)
            self._cos += HEADING_ALPHA * (c - self._cos)

        self.value = math.degrees(
            math.atan2(self._sin, self._cos)
        ) % 360.0

        return self.value


class RecordSession:
    def __init__(self):
        self.reset()

    def reset(self):
        self.recording = False
        self.started_at = 0.0
        self.paused = False
        self.pause_start = 0.0
        self.paused_total = 0.0
        self.segments = [[]]
        self.cur_sid = None
        self.marker_pos = None
        self.distance_m = 0.0
        self.calories = 0.0
        self._last_pt = None
        self._last_ts = None

    def add_point(self, lat, lon, sid, ts, weight_kg):
        new_segment = sid != self.cur_sid

        if new_segment:
            self.cur_sid = sid
            self._last_pt = None
            self._last_ts = None

            if self.segments[-1]:
                self.segments.append([])

        self.segments[-1].append((lat, lon))
        self.marker_pos = (lat, lon)

        if (
            self._last_pt is not None
            and self._last_ts is not None
            and not self.paused
        ):
            dt = ts - self._last_ts

            d, kcal = movement_meters_calories(
                self._last_pt[0],
                self._last_pt[1],
                lat,
                lon,
                dt,
                weight_kg,
            )

            self.distance_m += d
            self.calories += kcal

        self._last_pt = (lat, lon)
        self._last_ts = ts

        return new_segment

    def handle_event(self, ev, ts):
        if ev == "pause" and not self.paused:
            self.paused = True
            self.pause_start = ts

        elif ev == "resume" and self.paused:
            self.paused_total += max(0, ts - self.pause_start)
            self.paused = False

    def paused_seconds(self, now):
        return self.paused_total + (
            max(0, now - self.pause_start) if self.paused else 0
        )

    def active_seconds(self, now):
        return max(
            0,
            now - self.started_at - self.paused_seconds(now),
        )


class RecordPage:
    def __init__(self, ctx):
        self.ctx = ctx
        self.session = RecordSession()
        self.pipeline = None
        self.heading = HeadingFilter()

        self.follow_heading = False
        self.stop_armed = False
        self.centered = False
        self.foreground = True
        self.visible = False
        self._dialog_open = False
        self._starting = False

        self._perm_geo = None
        self._geo = None
        self._stream_attached = False

        self._last_fix_log = 0.0
        self._last_fix_at = 0.0

        self._tasks = []
        self._stop_task = None
        self._ticker_task = None
        self._center_task = None
        self._glide_task = None
        self._shown_pos = None

        self._last_raw = 0.0
        self._started_mono = 0.0
        self._got_first = False
        self.gps_status = ""
        self._tick_n = 0
        self._lag_max = 0.0

        self.compass = MagCompass()
        self._acc_sensor = None
        self._mag_sensor = None
        self._compass_err = False
        self._gps_heading = None
        self._gps_heading_ts = 0.0
        self._last_vis = None

        self._segment_polys = []
        self.poly_layer = fm.PolylineLayer(polylines=[])

        self.human_img = ft.Image(
            src="icon/track.png",
            width=MARKER_SIZE,
            height=MARKER_SIZE,
        )

        self.human_icon = ft.Container(content=self.human_img)

        self.human = fm.Marker(
            coordinates=fm.MapLatitudeLongitude(*DEFAULT_CENTER),
            width=MARKER_SIZE,
            height=MARKER_SIZE,
            content=self.human_icon,
            visible=False,
        )

        self.marker_layer = fm.MarkerLayer(markers=[self.human])

        self.map = fm.Map(
            expand=True,
            initial_center=fm.MapLatitudeLongitude(*DEFAULT_CENTER),
            initial_zoom=MAP_INITIAL_ZOOM,
            min_zoom=MAP_MIN_ZOOM,
            max_zoom=MAP_MAX_ZOOM,
            on_position_change=None,
            layers=[
                make_tile_layer(),
                self.poly_layer,
                self.marker_layer,
            ],
        )

        self.timer = txt(
            "00:00:00",
            size=22,
            weight=ft.FontWeight.W_500,
            max_lines=1,
        )

        self.stats = txt(
            "0.00 km  •  0 kcal",
            size=14,
            color=ORANGE,
            max_lines=1,
        )

        self.status = txt(
            "Menunggu GPS...",
            size=12,
            color=MUTED,
        )

        status_card = ft.Container(
            left=12,
            top=16,
            right=144,
            bgcolor=SURFACE,
            border_radius=16,
            padding=ft.Padding.symmetric(
                horizontal=12,
                vertical=8,
            ),
            content=ft.Column(
                [self.timer, self.stats, self.status],
                spacing=2,
                tight=True,
            ),
        )

        self.compass_icon = ft.Icon(
            ft.Icons.NAVIGATION,
            size=34,
            color="#CA1111",
            rotate=ft.Rotate(angle=0),
        )

        compass = ft.Container(
            width=56,
            height=56,
            border_radius=28,
            bgcolor=ft.Colors.with_opacity(0.9, "#FFFFFF"),
            alignment=ft.Alignment.CENTER,
            content=self.compass_icon,
        )

        self.follow_btn = button(
            "North-up",
            self._on_toggle_follow,
            bgcolor="#9E9E9E",
        )
        self.follow_btn.width = 120

        right_col = ft.Column(
            [compass, self.follow_btn],
            right=12,
            top=16,
            horizontal_alignment=ft.CrossAxisAlignment.END,
            spacing=12,
        )

        self.stop_btn = button(
            "STOP",
            self._on_stop_pressed,
            bgcolor="#CA1111",
        )
        self.stop_btn.width = 240

        self.stop_row = ft.Row(
            [self.stop_btn],
            left=0,
            right=0,
            bottom=40,
            alignment=ft.MainAxisAlignment.CENTER,
            visible=False,
        )

        self.view = ft.Container(
            bgcolor=BG,
            expand=True,
            content=ft.Stack(
                [
                    self.map,
                    status_card,
                    right_col,
                    self.stop_row,
                ],
                expand=True,
            ),
        )

    def _weight(self):
        return valid_weight(getattr(self.ctx, "weight_kg", None))

    async def on_enter(self):
        self.visible = True

        if self.session.recording:
            self._set_compass_enabled(True)
            self._redraw_all()
            self._ensure_ticker()
        else:
            self._open_start_dialog()

    async def on_leave(self):
        self.visible = False
        self._set_compass_enabled(False)

    def suspend_ui(self):
        self.foreground = False
        self._set_compass_enabled(False)

    def resume_ui(self):
        self.foreground = True

        if self.visible:
            self._set_compass_enabled(True)

        if self.session.recording and self.visible:
            self._redraw_all()
            self._tick()

    @property
    def ui_active(self):
        return self.foreground and self.visible

    def _open_start_dialog(self):
        if self._dialog_open:
            return

        self._dialog_open = True
        page = self.ctx.page
        started = {"ok": False}

        message = txt(
            "",
            size=12,
            color=ERROR,
            visible=False,
        )

        def warn(text):
            message.value = text
            message.visible = True
            message.update()

        async def back(e):
            page.pop_dialog()

        async def start(e):
            if started["ok"] or self._starting:
                return

            self._starting = True

            try:
                message.visible = False
                message.update()

                ok, err = await self._preflight()

                if not ok:
                    return warn(err)

                if not await self._begin():
                    return warn("Gagal menjalankan perekaman.")

                started["ok"] = True
                page.pop_dialog()

            finally:
                self._starting = False

        def dismissed(e):
            self._dialog_open = False

            if not started["ok"]:
                self._cleanup_permission_service()
                self.ctx.page.run_task(
                    self.ctx.navigate,
                    "Home",
                )

        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                bgcolor=SURFACE,
                on_dismiss=dismissed,
                title=ft.Text("Record"),
                content=ft.Column(
                    [
                        txt(
                            "Siap mulai merekam aktivitasmu?",
                            color=MUTED,
                        ),
                        message,
                    ],
                    tight=True,
                    spacing=12,
                    width=280,
                ),
                actions=[
                    button(
                        "Back",
                        back,
                        bgcolor="#9E9E9E",
                    ),
                    button(
                        "Start",
                        start,
                        bgcolor=ORANGE,
                    ),
                ],
            )
        )

    async def _ensure_perm_geo(self):
        """Geolocator sementara untuk pemeriksaan izin dan status GPS."""

        if self._perm_geo is None:
            self._perm_geo = fg.Geolocator()

        if self._perm_geo not in self.ctx.page.services:
            self.ctx.page.services.append(self._perm_geo)
            self.ctx.page.update()
            await asyncio.sleep(0.5)

        return self._perm_geo

    def _cleanup_permission_service(self):
        """Lepaskan Geolocator sementara setelah pemeriksaan izin."""

        service = self._perm_geo

        if service is None:
            return

        try:
            services = self.ctx.page.services

            if service in services:
                services.remove(service)

        except Exception as e:
            print(
                "[record] permission cleanup error:",
                repr(e),
            )

        finally:
            self._perm_geo = None

    async def _preflight(self):
        if not self.ctx.is_mobile:
            return True, ""

        try:
            geo = await self._ensure_perm_geo()

            status = await asyncio.wait_for(
                geo.get_permission_status(),
                5,
            )

            if status in (
                fg.GeolocatorPermissionStatus.DENIED,
                fg.GeolocatorPermissionStatus.UNABLE_TO_DETERMINE,
            ):
                status = await asyncio.wait_for(
                    geo.request_permission(),
                    30,
                )

            if status == fg.GeolocatorPermissionStatus.DENIED_FOREVER:
                return (
                    False,
                    "Izin lokasi ditolak permanen. Aktifkan lewat Pengaturan aplikasi.",
                )

            if status in (
                fg.GeolocatorPermissionStatus.DENIED,
                fg.GeolocatorPermissionStatus.UNABLE_TO_DETERMINE,
            ):
                return (
                    False,
                    "Izin lokasi diperlukan untuk merekam.",
                )

            if not await asyncio.wait_for(
                geo.is_location_service_enabled(),
                5,
            ):
                return (
                    False,
                    "GPS mati. Nyalakan lokasi dulu, lalu tekan Start lagi.",
                )

        except asyncio.TimeoutError:
            print("[record] preflight timeout")
            return (
                False,
                "Layanan lokasi tidak merespons. Tutup lalu buka ulang aplikasi.",
            )

        except Exception as e:
            print(
                "[record] cek izin/GPS error:",
                repr(e),
            )
            return (
                False,
                "Gagal memeriksa izin atau GPS.",
            )

        if self.ctx.notifications is not None:
            try:
                await asyncio.wait_for(
                    self.ctx.notifications.request_permissions(),
                    5,
                )
            except Exception:
                pass

        return True, ""

    # ---------- Mulai rekam ----------
    async def _begin(self):
        s = self.session
        s.reset()
        s.recording = True
        s.started_at = time.time()

        self._started_mono = time.monotonic()
        self._last_raw = 0.0
        self._last_fix_log = 0.0
        self._last_fix_at = 0.0
        self._got_first = False
        self._stream_attached = False

        self.gps_status = ""
        self._tick_n = 0
        self._lag_max = 0.0
        self.centered = False

        self.heading.reset()
        self.compass.reset()
        self._gps_heading = None
        self._gps_heading_ts = 0.0
        self._last_vis = None

        self._segment_polys = []
        self.poly_layer.polylines = []

        self._cancel_glide()
        self._shown_pos = None
        self.human.visible = False

        self.timer.value = "00:00:00"
        self.stats.value = "0.00 km  •  0 kcal"
        self.status.value = "Menunggu GPS..."
        self.stop_row.visible = True

        self.pipeline = Pipeline(
            on_data=self._on_pipeline_data
        )

        try:
            if self.ctx.is_mobile:
                self._start_stream()

                if ENABLE_COMPASS:
                    self._start_compass()

                self.ctx.page.update()

            else:
                self._spawn(
                    simulate_walk,
                    self.pipeline,
                    lambda: self.session.recording,
                )

        except Exception as e:
            print("[record] start gagal:", repr(e))

            self._stop_stream()
            self._cleanup_permission_service()
            self._stop_compass()
            self._safe_page_update()

            s.recording = False
            self.stop_row.visible = False
            return False

        self._ensure_ticker()
        self.view.update()
        return True

    def _safe_page_update(self):
        try:
            self.ctx.page.update()
        except Exception:
            pass

    def _spawn(self, handler, *args):
        task = self.ctx.page.run_task(handler, *args)

        if len(self._tasks) > 32:
            self._tasks = [
                t for t in self._tasks
                if not t.done()
            ]

        self._tasks.append(task)
        return task

    def _ensure_ticker(self):
        if self._ticker_task is None or self._ticker_task.done():
            self._ticker_task = self._spawn(self._ticker)

    # ---------- GPS ----------
    def _geo_config(self):
        if self.ctx.page.platform == ft.PagePlatform.ANDROID:
            return fg.GeolocatorAndroidConfiguration(
                accuracy=fg.GeolocatorPositionAccuracy.BEST,
                distance_filter=GPS_DISTANCE_FILTER,
                interval_duration=ft.Duration(
                    milliseconds=GPS_INTERVAL_MS
                ),
                foreground_notification_config=(
                    fg.ForegroundNotificationConfiguration(
                        notification_title="JAGJAG sedang merekam",
                        notification_text="Rute aktivitasmu sedang direkam.",
                        notification_channel_name="Perekaman rute",
                        notification_enable_wake_lock=False,
                        notification_set_ongoing=True,
                    )
                ),
            )

        return fg.GeolocatorConfiguration(
            accuracy=fg.GeolocatorPositionAccuracy.BEST,
            distance_filter=GPS_DISTANCE_FILTER,
        )

    def _start_stream(self):
        """
        Memasang satu Geolocator untuk satu sesi recording.

        Stream tidak dibuat berulang kali.
        Geolocator hanya dilepas ketika tracking dihentikan.
        """

        services = self.ctx.page.services

        # Lepas service sementara yang digunakan untuk cek izin.
        self._cleanup_permission_service()

        # Buat Geolocator hanya jika belum tersedia.
        if self._geo is None:
            self._geo = fg.Geolocator(
                configuration=self._geo_config(),
                on_position_change=self._on_position,
                on_error=self._on_geo_error,
            )

        # Hindari pemasangan service dua kali.
        if self._geo in services:
            self._stream_attached = True
            print("[record] stream GPS sudah aktif; tidak restart")
            return

        services.append(self._geo)
        self._stream_attached = True

        print("[record] stream GPS dipasang untuk sesi recording")

    def _stop_stream(self):
        """Hentikan stream GPS ketika recording benar-benar berhenti."""

        geo = self._geo

        if geo is None:
            self._stream_attached = False
            return

        services = self.ctx.page.services

        try:
            if geo in services:
                services.remove(geo)

            self._stream_attached = False
            self._geo = None

            print("[record] stream GPS dihentikan")

        except Exception as e:
            self._stream_attached = geo in services

            print(
                "[record] stop stream error:",
                repr(e),
            )

    def _on_geo_error(self, e):
        msg = str(getattr(e, "data", e))

        print("[record] geo error:", msg)
        self.gps_status = f"GPS error: {msg[:60]}"

    def _on_position(self, e):
        s = self.session
        pos = e.position

        if not s.recording or pos is None:
            return

        now = time.time()
        self._last_raw = now

        acc = pos.accuracy or 0.0

        # Diagnostik ringan untuk memantau interval GPS.
        if self._last_fix_at:
            fix_gap = now - self._last_fix_at
        else:
            fix_gap = 0.0

        self._last_fix_at = now

        if now - self._last_fix_log >= GPS_HEARTBEAT_LOG:
            self._last_fix_log = now

            print(
                f"[GPS] callback aktif | acc={acc:.1f}m "
                f"| jeda_fix={fix_gap:.1f}s "
                f"| stream_attached={self._stream_attached}"
            )

        if not self._got_first:
            self._got_first = True

            print(
                "[record] fix pertama:",
                pos.latitude,
                pos.longitude,
                "acc",
                acc,
            )

        self.heading.update(
            pos.heading,
            pos.speed,
        )

        speed = pos.speed or 0.0
        hd = pos.heading

        if (
            hd is not None
            and 0 <= hd <= 360
            and speed >= GPS_HEADING_MIN_SPEED
        ):
            fh = self.heading.value()

            self._gps_heading = (
                fh if fh is not None else hd
            ) % 360

            self._gps_heading_ts = now

        # Preview posisi awal sebelum titik masuk pipeline.
        if (
            self.ui_active
            and not s.marker_pos
            and acc <= PREVIEW_MAX_ACCURACY
        ):
            self._move_marker(
                pos.latitude,
                pos.longitude,
            )

            self._follow_camera(
                pos.latitude,
                pos.longitude,
            )

        try:
            # Gunakan waktu perangkat agar konsisten.
            ok = self.pipeline.feed(
                pos.latitude,
                pos.longitude,
                acc,
                now,
            )

        except Exception as ex:
            print(
                "[record] pipeline error:",
                repr(ex),
            )
            return

        if ok:
            self.gps_status = f"GPS aktif (±{acc:.0f} m)"
            self._track_marker()

        else:
            self.gps_status = (
                f"Sinyal lemah (±{acc:.0f} m), "
                "coba di tempat terbuka"
            )

    def _on_pipeline_data(self, data):
        s = self.session

        if "ev" in data:
            s.handle_event(
                data["ev"],
                float(data.get("ts", time.time())),
            )
            return

        try:
            lat = float(data["lat"])
            lon = float(data["lon"])
            ts = float(data.get("ts", 0))

        except (KeyError, ValueError, TypeError):
            return

        if ts < s.started_at - 1:
            return

        new_segment = s.add_point(
            lat,
            lon,
            data.get("seg", 0),
            ts or time.time(),
            self._weight(),
        )

        # Posisi terbaru juga digunakan oleh halaman Home.
        location_store.set_coords(lat, lon)

        if self.ui_active:
            self._draw_point(
                lat,
                lon,
                new_segment,
            )

            self._after_point(
                lat,
                lon,
            )

    # ---------- Gambar jalur ----------
    def _poly(self, pts):
        return fm.PolylineMarker(
            coordinates=[
                fm.MapLatitudeLongitude(la, lo)
                for la, lo in pts
            ],
            color=ORANGE,
            stroke_width=3,
            stroke_cap=ft.StrokeCap.ROUND,
            stroke_join=ft.StrokeJoin.ROUND,
        )

    def _draw_point(self, lat, lon, new_segment):
        p = (lat, lon)

        if new_segment or not self._segment_polys:
            poly = self._poly([p])
            self._segment_polys.append(poly)
            self.poly_layer.polylines.append(poly)
        else:
            poly = self._segment_polys[-1]
            poly.coordinates.append(
                fm.MapLatitudeLongitude(*p)
            )

        self.poly_layer.update()

    def _redraw_all(self):
        self._segment_polys = [
            self._poly(seg)
            for seg in self.session.segments
            if len(seg) >= 2
        ]

        self.poly_layer.polylines = self._segment_polys

        if self.session.marker_pos:
            self._move_marker(*self.session.marker_pos)

        self.view.update()

    # ---------- Marker ----------
    def _cancel_center(self):
        if (
            self._center_task is not None
            and not self._center_task.done()
        ):
            try:
                self._center_task.cancel()
            except Exception:
                pass

        self._center_task = None

    def _cancel_glide(self):
        task = self._glide_task

        if task is not None and not task.done():
            try:
                task.cancel()
            except Exception:
                pass

        self._glide_task = None

    def _move_marker(self, lat, lon):
        self._cancel_glide()

        self._shown_pos = (lat, lon)
        self.human.visible = True
        self.human.coordinates = fm.MapLatitudeLongitude(
            lat,
            lon,
        )

        self._apply_heading_visuals(update=False)
        self.marker_layer.update()

    def _track_marker(self):
        p = self.pipeline

        if (
            p is None
            or p.lat is None
            or p.lon is None
            or not self.session.marker_pos
        ):
            return

        self._glide_to(p.lat, p.lon)
        self._follow_camera(p.lat, p.lon)

    def _glide_to(self, lat, lon):
        if not self.ui_active:
            return

        start = self._shown_pos

        if start is None:
            self._move_marker(lat, lon)
            return

        d = distance_m(
            start[0],
            start[1],
            lat,
            lon,
        )

        if d < MARKER_MIN_MOVE_M:
            return

        if (
            not ENABLE_GLIDE
            or d > GLIDE_MAX_M
            or self._lag_max > GLIDE_LAG_LIMIT
        ):
            self._move_marker(lat, lon)
            return

        self._cancel_glide()

        self.human.visible = True
        self._apply_heading_visuals(update=False)

        self._glide_task = self._spawn(
            self._glide,
            start,
            (lat, lon),
        )

    async def _glide(self, start, end):
        (la0, lo0), (la1, lo1) = start, end

        delay = 1.0 / GLIDE_FPS
        t0 = time.monotonic()

        try:
            while True:
                f = min(
                    1.0,
                    (time.monotonic() - t0) / GLIDE_SECONDS,
                )

                lat = la0 + (la1 - la0) * f
                lon = lo0 + (lo1 - lo0) * f

                self._shown_pos = (lat, lon)

                self.human.coordinates = fm.MapLatitudeLongitude(
                    lat,
                    lon,
                )

                self.marker_layer.update()

                if f >= 1.0:
                    break

                await asyncio.sleep(delay)

        except asyncio.CancelledError:
            raise

        except Exception as e:
            print("[record] glide error:", repr(e))

    def _follow_camera(self, lat, lon):
        if not self.ui_active:
            return

        if self.centered and not self.follow_heading:
            return

        first = not self.centered
        self.centered = True

        self._cancel_center()

        ms = (
            300
            if first
            else int(GLIDE_SECONDS * 1000)
        )

        self._center_task = self._spawn(
            self._center,
            lat,
            lon,
            ms,
        )

    def _after_point(self, lat, lon):
        if not self.ctx.is_mobile:
            self._glide_to(lat, lon)
            self._follow_camera(lat, lon)

    async def _center(self, lat, lon, ms=300):
        h = self._heading_value()

        rotation = (
            -h
            if self.follow_heading and h is not None
            else None
        )

        kwargs = dict(
            destination=fm.MapLatitudeLongitude(lat, lon),
            rotation=rotation,
            animation_duration=ft.Duration(
                milliseconds=ms
            ),
        )

        try:
            try:
                await self.map.move_to(
                    animation_curve=ft.AnimationCurve.LINEAR,
                    **kwargs,
                )
            except (TypeError, AttributeError):
                await self.map.move_to(**kwargs)

        except asyncio.CancelledError:
            pass

        except Exception as e:
            print("[record] move_to gagal:", repr(e))

        finally:
            self._center_task = None

    # ---------- Kompas ----------
    def _heading_value(self):
        if (
            self._gps_heading is not None
            and time.time() - self._gps_heading_ts
            <= GPS_HEADING_FRESH_S
        ):
            return self._gps_heading

        if self.compass.value is not None:
            return self.compass.value

        return self.heading.value()

    def _start_compass(self):
        self._stop_compass()
        self.compass.reset()
        self._compass_err = False

        try:
            self._acc_sensor = ft.Accelerometer(
                enabled=True,
                interval=ft.Duration(
                    milliseconds=ACC_INTERVAL_MS
                ),
                on_reading=self._on_acc,
                on_error=self._on_compass_error,
            )

            self._mag_sensor = ft.Magnetometer(
                enabled=True,
                interval=ft.Duration(
                    milliseconds=MAG_INTERVAL_MS
                ),
                on_reading=self._on_mag,
                on_error=self._on_compass_error,
            )

            self.ctx.page.services.append(self._acc_sensor)
            self.ctx.page.services.append(self._mag_sensor)

        except Exception as e:
            print(
                "[record] sensor kompas gagal dibuat:",
                repr(e),
            )

            self._acc_sensor = None
            self._mag_sensor = None

    def _stop_compass(self):
        for name in ("_acc_sensor", "_mag_sensor"):
            sensor = getattr(self, name)

            if sensor is not None:
                try:
                    if sensor in self.ctx.page.services:
                        self.ctx.page.services.remove(sensor)

                except Exception as e:
                    print(
                        "[record] stop sensor kompas error:",
                        repr(e),
                    )

                setattr(self, name, None)

    def _set_compass_enabled(self, enabled):
        if not self.session.recording:
            return

        for sensor in (
            self._acc_sensor,
            self._mag_sensor,
        ):
            if sensor is not None and sensor.enabled != enabled:
                try:
                    sensor.enabled = enabled
                    sensor.update()
                except Exception:
                    pass

    def _on_acc(self, e):
        self.compass.feed_acc(
            e.x,
            e.y,
            e.z,
        )

    def _on_mag(self, e):
        if self.session.recording:
            self.compass.feed_mag(
                e.x,
                e.y,
                e.z,
            )

    def _on_compass_error(self, e):
        if not self._compass_err:
            self._compass_err = True

            print(
                "[record] sensor kompas error:",
                getattr(e, "message", e),
            )

    def _apply_heading_visuals(self, update=True):
        h = self._heading_value() or 0.0
        last = self._last_vis

        if last is not None and last[1] == self.follow_heading:
            if abs((h - last[0] + 180) % 360 - 180) < COMPASS_UI_MIN_DELTA:
                return

        self._last_vis = (h, self.follow_heading)

        self.compass_icon.rotate = ft.Rotate(
            angle=-math.radians(h)
        )

        self.human.rotate = self.follow_heading

        self.human_icon.rotate = ft.Rotate(
            angle=(
                0
                if self.follow_heading
                else math.radians(h)
            )
        )

        if update:
            self.compass_icon.update()
            self.human_icon.update()

    async def _on_toggle_follow(self, e):
        self.follow_heading = not self.follow_heading

        self.follow_btn.content = (
            "Heading-up"
            if self.follow_heading
            else "North-up"
        )

        self.follow_btn.bgcolor = (
            ORANGE
            if self.follow_heading
            else "#9E9E9E"
        )

        self.follow_btn.update()

        self._apply_heading_visuals()
        self.marker_layer.update()

        if self.follow_heading and self.session.marker_pos:
            await self._center(*self.session.marker_pos)

        else:
            try:
                await self.map.reset_rotation()
            except Exception:
                pass

    # ---------- Ticker ----------
    async def _ticker(self):
        last = time.monotonic()

        while self.session.recording:
            try:
                self._tick()

            except Exception as e:
                print("[record] tick error:", repr(e))

            await asyncio.sleep(TICK_SECONDS)

            now = time.monotonic()

            lag = max(
                0.0,
                now - last - TICK_SECONDS,
            )

            last = now

            self._lag_max = max(
                lag,
                self._lag_max * 0.95,
            )

            if lag > 0.5:
                print(f"[record] loop lag {lag:.2f}s")

    @staticmethod
    def _set_text(ctrl, value):
        if ctrl.value != value:
            ctrl.value = value
            ctrl.update()

    def _tick(self):
        s = self.session

        if not self.ui_active:
            return

        now = time.time()

        self._set_text(
            self.timer,
            fmt_clock(
                s.active_seconds(now),
                s.paused,
            ),
        )

        self._set_text(
            self.stats,
            f"{fmt_distance(s.distance_m)}  •  {s.calories:.0f} kcal",
        )

        if s.marker_pos:
            pos = (
                f"{s.marker_pos[0]:.5f}, "
                f"{s.marker_pos[1]:.5f}"
            )

        elif self._last_raw:
            pos = self.gps_status or "Menunggu GPS..."

        else:
            waited = int(
                time.monotonic() - self._started_mono
            )

            pos = f"Mencari sinyal GPS ({waited} dtk)..."

        lines = [pos]

        direction = HeadingFilter.label(
            self._heading_value()
        )

        if direction:
            lines.append(direction)

        if (
            self._last_raw
            and now - self._last_raw > GPS_LOST_AFTER
        ):
            lines.append("Sinyal GPS hilang, menunggu...")

        elif s.marker_pos and self.gps_status:
            lines.append(self.gps_status)

        if SHOW_DEBUG:
            lines.append(f"lag {self._lag_max:.2f}s")

        self._set_text(
            self.status,
            "\n".join(lines),
        )

        self._tick_n += 1

        if self._tick_n % HEADING_UI_EVERY == 0:
            self._apply_heading_visuals(update=True)

    # ---------- Stop ----------
    async def _on_stop_pressed(self, e):
        if not self.session.recording:
            return

        if not self.stop_armed:
            self._set_armed(True)

            self._stop_task = self.ctx.page.run_task(
                self._disarm_later
            )

            return

        self._set_armed(False)
        await self.stop_tracking()

    async def _disarm_later(self):
        await asyncio.sleep(STOP_CONFIRM_SECONDS)
        self._set_armed(False)

    def _set_armed(self, armed):
        self.stop_armed = armed

        self.stop_btn.content = (
            "Tekan lagi untuk berhenti"
            if armed
            else "STOP"
        )

        self.stop_btn.bgcolor = (
            "#7A0A0A"
            if armed
            else "#CA1111"
        )

        try:
            self.stop_btn.update()
        except Exception:
            pass

    def _save_history(self, s, now):
        return HistoryManager.add(
            started_at=s.started_at,
            ended_at=now,
            paused_s=s.paused_seconds(now),
            segments=s.segments,
            distance_m=s.distance_m,
            calories=s.calories,
        )

    async def stop_tracking(self):
        s = self.session
        self._set_armed(False)

        # Matikan GPS, permission service, dan sensor.
        self._stop_stream()
        self._cleanup_permission_service()
        self._stop_compass()
        self._safe_page_update()

        if self.pipeline:
            self.pipeline.flush()

        now = time.time()
        s.recording = False

        saved = None

        try:
            saved = self._save_history(s, now)

        except Exception as e:
            print(
                "[record] simpan riwayat error:",
                repr(e),
            )

        self._cancel_center()
        self._cancel_glide()
        self._shown_pos = None

        for t in self._tasks:
            try:
                t.cancel()
            except Exception:
                pass

        self._tasks.clear()
        self._ticker_task = None

        if self.follow_heading:
            self.follow_heading = False
            self.follow_btn.content = "North-up"
            self.follow_btn.bgcolor = "#9E9E9E"

        self.stop_row.visible = False
        s.marker_pos = None
        s.paused = False
        self.human.visible = False

        self.ctx.snack(
            (
                f"Tersimpan: {fmt_distance(s.distance_m)}, "
                f"{s.calories:.0f} kcal"
            )
            if saved
            else (
                "Perekaman dihentikan "
                "(jalur terlalu pendek, tidak disimpan)"
            )
        )

        await self.ctx.navigate("Home")