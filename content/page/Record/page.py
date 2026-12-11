import asyncio
import math
import time
from contextlib import suppress

import flet as ft
import flet_geolocator as fg
import flet_map as fm

from content._components.compass import Compass
from content._components.ui import BG, ERROR, MUTED, ORANGE, SURFACE, button, txt
from content.page.Map.page import DEFAULT_CENTER, make_tile_layer
from content.service.heading import HeadingFilter
from content.service.history_manager import HistoryManager
from content.service.profile_manager import Profiles
from content.service.tracker import Pipeline, simulate_walk
from content.util.math_location import calories_from_movement, fmt_distance, valid_weight

GREY, RED, DARK_RED = "#9E9E9E", "#CA1111", "#7A0A0A"
STOP_CONFIRM_SECONDS = 3
WATCHDOG_STALE, WATCHDOG_FIRST_FIX = 40.0, 180.0
RESTART_COOLDOWN_S = 60.0
GPS_INTERVAL_MS = 2000
FORCE_LOCATION_MANAGER = True   # hindari Fused (GMS) -> sensor gerak tidak dipacu 50-100 Hz
MARKER_SIZE, MAP_INITIAL_ZOOM, MAP_MAX_ZOOM = 20, 16, 21

# jalur
MIN_STEP_M = 0.3
GAP_MARK_SECONDS, BRIDGE_MIN_METERS = 6.0, 10.0
MAX_BRIDGE_SECONDS, MAX_BRIDGE_SPEED = 900.0, 15.0
BRIDGE_OPACITY, SIGNAL_LOST_SECONDS, POLY_CHUNK = 0.55, 6.0, 60

# sensor kompas
USE_MAGNETOMETER = True
MAG_INTERVAL_MS = 250
MAG_PROCESS_GAP_S = 0.10        # proses maks 10 event/dtk
MAG_MAX_RATE_HZ = 25.0          # lebih dari ini = banjir -> sensor dimatikan
MAG_RATE_WINDOW_S = 2.0

# loop UI
TICK_S, UI_EVERY_N = 1 / 3, 3   # kompas ~3x/dtk, status/jalur 1x/dtk
COMPASS_MIN_DELTA, COMPASS_LERP = 3.0, 0.6

# kamera
CENTER_THROTTLE_S, CENTER_MIN_MOVE_M, RECENTER_FAR_M = 2.0, 8.0, 60.0

SHOW_DEBUG = True               # tampilkan laju sensor di kartu status


def _log(msg):
    print(f"[REC] {msg}")


def fmt_clock(seconds, paused=False):
    h, rem = divmod(int(max(0, seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" + ("  (jeda otomatis)" if paused else "")


def _ll(lat, lon):
    return fm.MapLatitudeLongitude(lat, lon)


def _as_latlon(pt):
    if hasattr(pt, "latitude"):
        return float(pt.latitude), float(pt.longitude)
    return float(pt[0]), float(pt[1])


def _haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371000.0 * math.asin(min(1.0, math.sqrt(a)))


def _angle_diff(target, cur):
    return ((target - cur + 180.0) % 360.0) - 180.0


class RecordSession:
    """State rekaman murni (tanpa UI)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.recording = self.paused = False
        self.started_at = self.pause_start = self.paused_total = self.distance_m = 0.0
        self.segments = [[]]
        self.gaps = {}                 # {indeks segmen: {indeks titik awal bridge}}
        self.cur_sid = self.marker_pos = self.last_ts = None

    def add_point(self, lat, lon, sid, ts):
        """Sinyal putus yang masuk akal -> disambung (bridge). Lompatan yang
        mustahil (terlalu jauh/cepat/lama) -> segmen baru, jarak tidak dihitung."""
        ts = float(ts) if ts else time.time()
        seg_changed = sid != self.cur_sid
        self.cur_sid = sid
        new_segment = mark_gap = False

        if self.marker_pos is not None and self.segments[-1]:
            dist = _haversine_m(*self.marker_pos, lat, lon)
            dt = max(0.0, ts - (self.last_ts or ts))
            far = dist >= BRIDGE_MIN_METERS
            implausible = far and (dt > MAX_BRIDGE_SECONDS
                                   or dist / max(dt, 1.0) > MAX_BRIDGE_SPEED)
            if implausible:
                self.segments.append([])
                new_segment = True
            elif far and (seg_changed or dt >= GAP_MARK_SECONDS):
                mark_gap = True

        self.last_ts = ts
        seg = self.segments[-1]
        if seg:
            step = _haversine_m(*seg[-1], lat, lon)
            if step < MIN_STEP_M:
                return new_segment
            self.distance_m += step
            if mark_gap:
                self.gaps.setdefault(len(self.segments) - 1, set()).add(len(seg))
        seg.append((lat, lon))
        self.marker_pos = (lat, lon)
        return new_segment

    def handle_event(self, ev, ts):
        if ev == "pause" and not self.paused:
            self.paused, self.pause_start = True, ts
        elif ev == "resume" and self.paused:
            self.paused_total += max(0, ts - self.pause_start)
            self.paused = False

    def paused_seconds(self, now):
        return self.paused_total + (max(0, now - self.pause_start) if self.paused else 0)

    def active_seconds(self, now):
        return max(0, now - self.started_at - self.paused_seconds(now))


class RecordPage:
    road_snap_fn = None   # dipertahankan agar kompatibel dengan kode lain

    def __init__(self, ctx):
        self.ctx = ctx
        self.session = RecordSession()
        self.pipeline = self.geo = self.mag = None
        self.heading = HeadingFilter()
        self.visible = False
        self.foreground = True
        self.stop_armed = self.centered = False
        self._dialog_open = self._stopping = False
        self._tasks = set()
        self._loop_task = None

        self.gps_status = ""
        self._last_rx = self._started_mono = self._anchor = self._last_restart_mono = 0.0
        self._shown_heading = 0.0
        self._shown_pos = None
        self._last_timer_str = "00:00:00"
        self._last_status_str = "Menunggu GPS..."
        self._last_center_ts = 0.0
        self._last_center_pos = None
        self._center_busy = False
        self._restarting_geo = False

        # jalur
        self._stable, self._tail, self._poly_cache = [], [], {}
        self._geom_dirty = False

        # sensor kompas
        self._mag_blocked = False
        self._mag_n, self._mag_t0, self._mag_last, self._mag_rate = 0, 0.0, 0.0, 0.0

        try:
            c_lat, c_lon = _as_latlon(DEFAULT_CENTER)
        except Exception:
            c_lat, c_lon = -6.9175, 107.6191
        self.human_icon = ft.Container(
            content=ft.Image(src="icon/track.png", width=MARKER_SIZE, height=MARKER_SIZE))
        self.human = fm.Marker(
            coordinates=_ll(c_lat, c_lon), width=MARKER_SIZE, height=MARKER_SIZE,
            content=self.human_icon, visible=False, alignment=ft.Alignment.CENTER)
        self.marker_layer = fm.MarkerLayer(markers=[self.human])
        self.done_layer = fm.PolylineLayer(polylines=[])
        self.live_layer = fm.PolylineLayer(polylines=[])
        self.map = fm.Map(
            expand=True, initial_center=_ll(c_lat, c_lon), initial_zoom=MAP_INITIAL_ZOOM,
            min_zoom=10, max_zoom=MAP_MAX_ZOOM,
            layers=[make_tile_layer(), self.done_layer, self.live_layer, self.marker_layer])

        self.timer = txt("00:00:00", size=22, weight=ft.FontWeight.W_500, max_lines=1)
        self.status = txt("Menunggu GPS...", size=12, color=MUTED)
        self.status_card = ft.Container(
            left=12, top=16, right=144, bgcolor=SURFACE, border_radius=16,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            content=ft.Column([self.timer, self.status], spacing=2, tight=True))
        self.compass = Compass(self._on_toggle_follow)
        self.stop_btn = button("STOP", self._on_stop_pressed, bgcolor=RED)
        self.stop_btn.width = 240
        self.stop_row = ft.Row([self.stop_btn], left=0, right=0, bottom=40,
                               alignment=ft.MainAxisAlignment.CENTER, visible=False)
        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Stack([self.map, self.status_card, self.compass.view, self.stop_row],
                             expand=True))

    # ================= task helper =================
    def _spawn(self, handler, *args):
        task = self.ctx.page.run_task(handler, *args)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _cancel_tasks(self):
        for t in list(self._tasks):
            with suppress(Exception):
                t.cancel()
        self._tasks.clear()
        self._loop_task = None
        self._center_busy = False

    def _ensure_loop(self):
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = self._spawn(self._loop)

    # ================= lifecycle =================
    async def on_enter(self):
        _log("on_enter")
        self.visible = True
        self._mag_blocked = False
        self._ensure_loop()
        if self.session.recording:
            self._attach_mag()
            self._redraw_all()
        elif not self._dialog_open:
            self._spawn(self._open_dialog_delayed)

    async def _open_dialog_delayed(self):
        await asyncio.sleep(0.25)
        if self.visible and not self.session.recording and not self._dialog_open:
            self._open_start_dialog()

    async def on_leave(self):
        _log("on_leave")
        self.visible = False
        self._detach_mag()
        if not self.session.recording:
            self._cancel_tasks()     # rekaman berjalan -> loop tetap hidup (tanpa UI)

    def suspend_ui(self):
        self.foreground = False

    def resume_ui(self):
        self.foreground = True
        if self.session.recording and self.visible:
            self._redraw_all()

    @property
    def ui_active(self):
        return self.foreground and self.visible

    @property
    def follow_heading(self):
        return self.compass.follow

    def _weight(self):
        return valid_weight(getattr(self.ctx, "weight_kg", None))

    # ================= sensor kompas =================
    def _attach_mag(self):
        if (not USE_MAGNETOMETER or not self.ctx.is_mobile
                or self.mag is not None or self._mag_blocked):
            return
        try:
            self._mag_n, self._mag_t0, self._mag_last = 0, time.monotonic(), 0.0
            self.mag = ft.Magnetometer(
                enabled=True, interval=ft.Duration(milliseconds=MAG_INTERVAL_MS),
                on_reading=self._on_mag_reading, on_error=self._on_mag_error)
            self.ctx.page.services.append(self.mag)
        except Exception as e:
            _log(f"mag gagal: {e!r}")
            self.mag = None

    def _detach_mag(self):
        if self.mag is not None:
            with suppress(Exception):
                self.ctx.page.services.remove(self.mag)
            self.mag = None

    async def _on_mag_reading(self, e):
        if self.mag is None:
            return
        now = time.monotonic()
        self._mag_n += 1
        elapsed = now - self._mag_t0
        if elapsed >= MAG_RATE_WINDOW_S:
            self._mag_rate = self._mag_n / elapsed
            self._mag_n, self._mag_t0 = 0, now
            if self._mag_rate > MAG_MAX_RATE_HZ:   # pemutus: sensor membanjir
                _log(f"mag banjir {self._mag_rate:.0f}/dtk -> dimatikan")
                self._mag_blocked = True
                self._detach_mag()
                return
        if now - self._mag_last < MAG_PROCESS_GAP_S:
            return
        self._mag_last = now
        try:
            deg = math.degrees(math.atan2(-float(e.x), float(e.y))) % 360.0
        except (TypeError, ValueError, AttributeError):
            return
        self.heading.update(deg, None, sensor=True)

    async def _on_mag_error(self, e):
        _log(f"mag error: {getattr(e, 'message', e)}")

    # ================= dialog & izin =================
    def _open_start_dialog(self):
        if self._dialog_open:
            return
        self._dialog_open = True
        page = self.ctx.page
        state = {"ok": False, "busy": False}
        message = txt("", size=12, color=ERROR, visible=False)

        def warn(text):
            message.value, message.visible = text, True
            with suppress(Exception):
                message.update()

        async def back(e):
            page.pop_dialog()

        async def start(e):
            if state["ok"] or state["busy"]:
                return
            state["busy"] = True
            try:
                if message.visible:
                    message.visible = False
                    with suppress(Exception):
                        message.update()
                ok, err = await self._preflight()
                if not ok:
                    return warn(err)
                if not await self._begin():
                    return warn("Gagal menjalankan perekaman.")
                state["ok"] = True
                page.pop_dialog()
            finally:
                state["busy"] = False

        def dismissed(e):
            self._dialog_open = False
            if not state["ok"]:
                page.run_task(self.ctx.navigate, "Home")

        page.show_dialog(ft.AlertDialog(
            modal=True, bgcolor=SURFACE, on_dismiss=dismissed, title=ft.Text("Record"),
            content=ft.Column([txt("Siap mulai merekam aktivitasmu?", color=MUTED), message],
                              tight=True, spacing=12, width=280),
            actions=[button("Back", back, bgcolor=GREY),
                     button("Start", start, bgcolor=ORANGE)]))

    async def _preflight(self):
        if not self.ctx.is_mobile:
            return True, ""
        geo, st = self.ctx.geolocator, fg.GeolocatorPermissionStatus
        bad = (st.DENIED, st.UNABLE_TO_DETERMINE)
        try:
            status = await geo.get_permission_status()
            if status in bad:
                status = await geo.request_permission()
            if status == st.DENIED_FOREVER:
                return False, "Izin lokasi ditolak permanen. Aktifkan lewat Pengaturan aplikasi."
            if status in bad:
                return False, "Izin lokasi diperlukan untuk merekam."
            if not await geo.is_location_service_enabled():
                return False, "GPS mati. Nyalakan lokasi dulu, lalu tekan Start lagi."
        except Exception as e:
            _log(f"preflight err: {e!r}")
            return False, "Gagal memeriksa izin atau GPS."
        with suppress(Exception):
            await self.ctx.notifications.request_permissions()
        return True, ""

    # ================= mulai & stream GPS =================
    async def _begin(self):
        _log("_begin")
        s = self.session
        s.reset()
        s.recording, s.started_at = True, time.time()
        self._stopping = False
        self._restarting_geo = False
        self._started_mono = self._anchor = time.monotonic()
        self._last_rx = self._last_restart_mono = 0.0
        self.gps_status = ""
        self.centered = False
        self._shown_pos = None
        self._last_timer_str = "00:00:00"
        self._last_status_str = "Menunggu GPS..."
        self._last_center_ts, self._last_center_pos = 0.0, None
        self.heading.reset()
        self._stable, self._tail, self._poly_cache = [], [], {}
        self._geom_dirty = False
        self.done_layer.polylines, self.live_layer.polylines = [], []
        self.human.visible = False
        self.timer.value, self.status.value = "00:00:00", "Menunggu GPS..."

        weight = valid_weight(Profiles.Read().get("berat_badan") or self._weight())
        self.ctx.weight_kg = weight
        self.pipeline = Pipeline(on_data=self._on_pipeline_data, weight_kg=weight)
        try:
            if self.ctx.is_mobile:
                self._attach_mag()
                await self._start_stream()
            else:
                self._spawn(simulate_walk, self.pipeline, lambda: self.session.recording)
        except Exception as e:
            _log(f"start stream err: {e!r}")
            s.recording = False
            return False
        self.stop_row.visible = True
        self._ensure_loop()
        with suppress(Exception):
            self.stop_row.update()
            self.status_card.update()
        return True

    def _geo_config(self):
        best = fg.GeolocatorPositionAccuracy.BEST
        if self.ctx.page.platform != ft.PagePlatform.ANDROID:
            return fg.GeolocatorConfiguration(accuracy=best, distance_filter=0)
        kw = dict(
            accuracy=best, distance_filter=0,
            interval_duration=ft.Duration(milliseconds=GPS_INTERVAL_MS),
            foreground_notification_config=fg.ForegroundNotificationConfiguration(
                notification_title="JAGJAG sedang merekam",
                notification_text="Rute aktivitasmu sedang direkam.",
                notification_channel_name="Perekaman rute",
                notification_enable_wake_lock=True, notification_set_ongoing=True))
        if FORCE_LOCATION_MANAGER:
            try:
                return fg.GeolocatorAndroidConfiguration(force_location_manager=True, **kw)
            except TypeError:
                _log("force_location_manager tidak didukung versi ini")
        return fg.GeolocatorAndroidConfiguration(**kw)

    async def _start_stream(self):
        if self.geo is not None:
            self._stop_stream()
            await asyncio.sleep(0.25)
        self.geo = fg.Geolocator(
            configuration=self._geo_config(),
            on_position_change=self._on_position,
            on_error=self._on_geo_error)
        self.ctx.page.services.append(self.geo)

    def _stop_stream(self):
        if self.geo is not None:
            with suppress(Exception):
                self.ctx.page.services.remove(self.geo)
            self.geo = None

    async def _on_geo_error(self, e):
        msg = f"GPS error: {str(getattr(e, 'data', e))[:60]}"
        if msg != self.gps_status:
            self.gps_status = msg

    async def _on_position(self, e):
        """Hanya mengisi state — TIDAK menyentuh UI."""
        s = self.session
        pos = e.position
        if not s.recording or pos is None or self.pipeline is None:
            return
        self._last_rx = time.monotonic()
        now = time.time()
        ts = pos.timestamp.timestamp() if pos.timestamp else now
        acc = pos.accuracy or 0.0
        if acc <= 80.0:
            self.heading.update(pos.heading, pos.speed)
        ok = self.pipeline.feed(pos.latitude, pos.longitude, acc, ts)
        new_status = (f"GPS aktif (±{acc:.0f} m)" if ok
                      else f"Sinyal lemah (±{acc:.0f} m)")
        if new_status != self.gps_status:
            self.gps_status = new_status

    def _on_pipeline_data(self, data):
        s = self.session
        if not s.recording:
            return
        if "ev" in data:
            return s.handle_event(data["ev"], float(data.get("ts") or time.time()))
        try:
            lat, lon = float(data["lat"]), float(data["lon"])
            ts = float(data.get("ts") or 0)
        except (KeyError, TypeError, ValueError):
            return
        if ts < s.started_at - 1:
            return
        s.add_point(lat, lon, data.get("seg", 0), ts)
        if s.marker_pos and not self.ctx.is_mobile:
            self.heading.update_track(*s.marker_pos)   # desktop/simulasi: arah dari jalur
        self._geom_dirty = True

    # ================= jalur (polyline) =================
    def _poly(self, coords, bridge=False):
        kw = dict(coordinates=coords, stroke_cap=ft.StrokeCap.ROUND,
                  stroke_join=ft.StrokeJoin.ROUND, stroke_width=3 if bridge else 4,
                  color=ft.Colors.with_opacity(BRIDGE_OPACITY, ORANGE) if bridge else ORANGE)
        if bridge:
            with suppress(TypeError):   # flet_map tanpa `dotted` -> garis pudar
                return fm.PolylineMarker(dotted=True, **kw)
        return fm.PolylineMarker(**kw)

    def _build_markers(self, idx, seg, gaps):
        """Return (stable, tail). stable = potongan penuh + bridge (di-cache);
        tail = potongan terakhir yang masih tumbuh."""
        stable, tail = [], []

        def solid(a, b, final):
            for st in range(a, b, POLY_CHUNK):
                en = min(st + POLY_CHUNK + 1, b)
                if en - st < 2:
                    continue
                full, key = en - st == POLY_CHUNK + 1, (idx, st, en)
                if full and key in self._poly_cache:
                    poly = self._poly_cache[key]
                else:
                    poly = self._poly([_ll(la, lo) for la, lo in seg[st:en]])
                    if full:
                        self._poly_cache[key] = poly
                (tail if final and not full else stable).append(poly)

        begin = 0
        for j in sorted(gaps):
            if begin < j < len(seg):
                solid(begin, j, False)
                stable.append(self._poly([_ll(*seg[j - 1]), _ll(*seg[j])], bridge=True))
                begin = j
        solid(begin, len(seg), True)
        return stable, tail

    def _sync_geometry(self):
        """Bangun ulang HANYA segmen terakhir. Layer 'done' dikirim hanya jika berubah."""
        self._geom_dirty = False
        segs = self.session.segments
        idx = len(segs) - 1
        if idx < 0:
            return
        missing = idx + 1 - len(self._stable)
        if missing > 0:
            self._stable += [[] for _ in range(missing)]
            self._tail += [[] for _ in range(missing)]
        before = len(self._stable[idx])
        self._stable[idx], self._tail[idx] = self._build_markers(
            idx, segs[idx], self.session.gaps.get(idx, ()))
        new_live = [m for ms in self._tail for m in ms]
        if new_live != self.live_layer.polylines:
            self.live_layer.polylines = new_live
            with suppress(Exception):
                self.live_layer.update()
        if len(self._stable[idx]) != before:
            self.done_layer.polylines = [m for ms in self._stable for m in ms]
            with suppress(Exception):
                self.done_layer.update()

    def _redraw_all(self):
        """Dipakai saat kembali ke halaman / aplikasi kembali ke depan."""
        segs = self.session.segments
        built = [self._build_markers(i, seg, self.session.gaps.get(i, ()))
                 for i, seg in enumerate(segs)]
        self._stable = [b[0] for b in built]
        self._tail = [b[1] for b in built]
        self.done_layer.polylines = [m for ms in self._stable for m in ms]
        self.live_layer.polylines = [m for ms in self._tail for m in ms]
        self._geom_dirty = False
        self._shown_pos = None            # paksa marker digambar ulang di flush berikut
        self.stop_row.visible = self.session.recording
        with suppress(Exception):
            self.view.update()

    # ================= kompas & marker =================
    def _update_compass(self):
        h = self.heading.value()
        if h is None:
            return
        diff = _angle_diff(float(h), self._shown_heading)
        if abs(diff) < COMPASS_MIN_DELTA:
            return
        self._shown_heading = (self._shown_heading + diff * COMPASS_LERP) % 360.0
        with suppress(Exception):
            self.compass.rotate(self._shown_heading, update=True)
        if self.human.visible:
            target_rotate = ft.Rotate(
                angle=0 if self.follow_heading else math.radians(self._shown_heading))
            if self.human_icon.rotate != target_rotate:
                self.human_icon.rotate = target_rotate
                with suppress(Exception):
                    self.human_icon.update()

    async def _on_toggle_follow(self, follow):
        self.human.rotate = follow
        self._shown_heading = float(self.heading.value() or 0.0)
        with suppress(Exception):
            self.compass.rotate(self._shown_heading, update=True)
        with suppress(Exception):
            self.marker_layer.update()
        pos = self.session.marker_pos
        if follow and pos:
            await self._center(*pos)
        else:
            with suppress(Exception):
                await self.map.reset_rotation()

    def _maybe_center(self, lat, lon):
        if self._center_busy:
            return
        now = time.monotonic()
        if now - self._last_center_ts < CENTER_THROTTLE_S:
            return
        last = self._last_center_pos
        moved = _haversine_m(*last, lat, lon) if last else 1e9
        if self.centered and not self.follow_heading and moved < RECENTER_FAR_M:
            return
        if self.centered and moved < CENTER_MIN_MOVE_M:
            return
        self._last_center_ts, self._last_center_pos = now, (lat, lon)
        self.centered = True
        self._center_busy = True
        self._spawn(self._center_guarded, lat, lon)

    async def _center_guarded(self, lat, lon):
        try:
            await self._center(lat, lon)
        finally:
            self._center_busy = False

    async def _center(self, lat, lon):
        h = self.heading.value()
        try:
            await self.map.move_to(
                destination=_ll(lat, lon),
                rotation=-h if (self.follow_heading and h is not None) else None,
                animation_duration=ft.Duration(milliseconds=250))
        except Exception as e:
            _log(f"move_to err: {e!r}")

    # ================= loop tunggal =================
    async def _loop(self):
        _log("loop start")
        n = 0
        try:
            while self.visible or self.session.recording:
                await asyncio.sleep(TICK_S)
                n += 1
                try:
                    if n % UI_EVERY_N == 0 and self.pipeline:
                        with suppress(Exception):
                            self.pipeline.flush()
                    if self.ui_active:
                        self._update_compass()
                        if self.session.recording and n % UI_EVERY_N == 0:
                            self._flush_ui()
                    if self.session.recording and n % (UI_EVERY_N * 5) == 0:
                        await self._check_gps()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    _log(f"loop err: {e!r}")
        finally:
            _log("loop stop")

    def _flush_ui(self):
        s = self.session
        now = time.time()
        duration = s.active_seconds(now)
        timer_str = fmt_clock(duration, s.paused)
        calories = calories_from_movement(s.distance_m, duration, self._weight())
        if self._last_rx and time.monotonic() - self._last_rx > SIGNAL_LOST_SECONDS:
            self.gps_status = "Sinyal hilang, jalur akan disambung otomatis"

        pos = (f"{s.marker_pos[0]:.5f}, {s.marker_pos[1]:.5f}" if s.marker_pos
               else self.gps_status or "Menunggu GPS...")
        lines = [pos, f"{fmt_distance(s.distance_m)}  •  {calories:.0f} kcal"]
        direction = HeadingFilter.label(self.heading.value())
        if direction:
            lines.append(direction)
        if s.marker_pos and self.gps_status:
            lines.append(self.gps_status)
        if SHOW_DEBUG:
            tag = "OFF (banjir)" if self._mag_blocked else (
                f"{self._mag_rate:.0f}/dtk" if self.mag is not None else "-")
            lines.append(f"dbg kompas: {tag}")
        status_str = "\n".join(lines)

        changed_controls = []
        if timer_str != self._last_timer_str:
            self._last_timer_str = timer_str
            self.timer.value = timer_str
            changed_controls.append(self.timer)
        if status_str != self._last_status_str:
            self._last_status_str = status_str
            self.status.value = status_str
            changed_controls.append(self.status)
        for ctrl in changed_controls:
            with suppress(Exception):
                ctrl.update()

        if self._geom_dirty:
            self._sync_geometry()
        if s.marker_pos and s.marker_pos != self._shown_pos:
            self._shown_pos = s.marker_pos
            self.human.coordinates = _ll(*s.marker_pos)
            self.human.visible = True
            with suppress(Exception):
                self.marker_layer.update()
            self._maybe_center(*s.marker_pos)

    async def _check_gps(self):
        if not self.ctx.is_mobile or self._restarting_geo:
            return
        now = time.monotonic()
        if self._last_rx:
            stale = (now - self._last_rx > WATCHDOG_STALE) and (now - self._anchor > WATCHDOG_STALE)
        else:
            self.gps_status = f"Menunggu sinyal GPS ({int(now - self._started_mono)} dtk)..."
            stale = (now - self._anchor > WATCHDOG_FIRST_FIX)
        if stale and (now - self._last_restart_mono >= RESTART_COOLDOWN_S):
            self._restarting_geo = True
            self._last_restart_mono = now
            self.gps_status = "Tidak ada sinyal, mendaftar ulang GPS..."
            try:
                await self._start_stream()
            except Exception as e:
                _log(f"restart stream err: {e!r}")
            finally:
                self._anchor = time.monotonic()
                self._restarting_geo = False

    # ================= stop =================
    async def _on_stop_pressed(self, e):
        if not self.session.recording or self._stopping:
            return
        if not self.stop_armed:
            self._set_armed(True)
            self._spawn(self._disarm_later)
            return
        self._set_armed(False)
        self._stopping = True
        try:
            await self.stop_tracking()
        finally:
            self._stopping = False

    async def _disarm_later(self):
        await asyncio.sleep(STOP_CONFIRM_SECONDS)
        self._set_armed(False)

    def _set_armed(self, armed):
        self.stop_armed = armed
        self.stop_btn.content = "Tekan lagi untuk berhenti" if armed else "STOP"
        self.stop_btn.bgcolor = DARK_RED if armed else RED
        with suppress(Exception):
            self.stop_btn.update()

    async def stop_tracking(self):
        s = self.session
        if not s.recording:
            return
        self._set_armed(False)
        self._stop_stream()
        self._detach_mag()
        if self.pipeline:
            with suppress(Exception):
                self.pipeline.flush()
        s.recording = False
        saved, now = None, time.time()
        try:
            duration = s.active_seconds(now)
            calories = calories_from_movement(s.distance_m, duration, self._weight())
            loop = asyncio.get_running_loop()
            saved = await loop.run_in_executor(None, lambda: HistoryManager.add(
                started_at=s.started_at, ended_at=now, paused_s=s.paused_seconds(now),
                segments=s.segments, distance_m=s.distance_m, calories=calories)) or None
        except Exception as e:
            _log(f"simpan riwayat err: {e!r}")

        self._cancel_tasks()
        self.pipeline = None
        with suppress(Exception):
            self.compass.set_follow(False)
        self.stop_row.visible = False
        s.paused = False
        self.human.visible = False
        s.marker_pos = self._shown_pos = None
        self.centered = False
        with suppress(Exception):
            self.stop_row.update()
            self.marker_layer.update()
        with suppress(Exception):
            self.ctx.snack("Perekaman disimpan ke riwayat" if saved
                           else "Perekaman dihentikan (jalur terlalu pendek, tidak disimpan)")
        try:
            await self.ctx.navigate("Home")
        except Exception as e:
            _log(f"navigate err: {e!r}")