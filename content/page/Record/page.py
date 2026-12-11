import asyncio
import math
import time
import traceback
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
WATCHDOG_STALE, WATCHDOG_FIRST_FIX = 30.0, 180.0
GPS_INTERVAL_MS = 1500
MARKER_SIZE, MAP_INITIAL_ZOOM, MAP_MAX_ZOOM = 20, 16, 21
MIN_SEGMENT_METERS = 0.6
MAX_GAP_METERS, INTERP_STEP_METERS, CHAIKIN_PASSES = 35.0, 5.0, 2
EMA_ALPHA_MIN, EMA_ALPHA_MAX = 0.18, 0.55
EMA_ACC_GOOD, EMA_ACC_BAD, EMA_SPEED_FAST = 5.0, 25.0, 6.0
GAP_MARK_SECONDS, BRIDGE_MIN_METERS = 6.0, 10.0
MAX_BRIDGE_SECONDS, MAX_BRIDGE_SPEED = 900.0, 15.0
BRIDGE_OPACITY, SIGNAL_LOST_SECONDS, POLY_CHUNK = 0.55, 5.0, 60
USE_MAGNETOMETER = True
CENTER_THROTTLE_S, CENTER_MIN_MOVE_M = 2.0, 8.0
HEADING_LERP = 0.5
TICK_RECORDING_S, TICK_IDLE_S = 1.0, 2.0


def _log(msg):
    """Log dengan prefix [REC] — filter di adb: adb logcat | grep REC"""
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


def _lerp_angle_deg(cur, target, t):
    return (cur + (((target - cur + 180.0) % 360.0) - 180.0) * t) % 360.0


def _ema_alpha(speed_mps, accuracy_m):
    sp = max(0.0, min(speed_mps or 0.0, EMA_SPEED_FAST)) / EMA_SPEED_FAST
    acc = max(EMA_ACC_GOOD, min(accuracy_m or EMA_ACC_BAD, EMA_ACC_BAD))
    ap = 1.0 - (acc - EMA_ACC_GOOD) / (EMA_ACC_BAD - EMA_ACC_GOOD)
    return EMA_ALPHA_MIN + (EMA_ALPHA_MAX - EMA_ALPHA_MIN) * (0.5 * sp + 0.5 * ap)


def _densify(points):
    out = points[:1]
    for a, b in zip(points, points[1:]):
        gap = _haversine_m(a[0], a[1], b[0], b[1])
        if gap > MAX_GAP_METERS:
            n = max(1, int(gap // INTERP_STEP_METERS))
            out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
                    for i in range(1, n)]
        out.append(b)
    return out


def _chaikin(pts):
    for _ in range(CHAIKIN_PASSES):
        if len(pts) < 3:
            break
        nxt = [pts[0]]
        for p, q in zip(pts, pts[1:]):
            nxt += [(0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]),
                    (0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1])]
        pts = nxt + [pts[-1]]
    return pts


def _smooth(points):
    return _chaikin(_densify([_as_latlon(p) for p in points]))


class _TaskPool:
    def __init__(self, page):
        self._page = page
        self._tasks: set[asyncio.Task] = set()
        self._closed = False

    def spawn(self, handler, *args):
        if self._closed:
            _log(f"SPAWN BLOCKED (pool closed): {handler.__name__}")
            return None
        task = self._page.run_task(handler, *args)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        _log(f"SPAWN {handler.__name__} (total={len(self._tasks)})")
        return task

    def cancel_all(self):
        _log(f"CANCEL ALL ({len(self._tasks)} tasks)")
        self._closed = True
        for t in list(self._tasks):
            t.cancel()
        self._tasks.clear()

    def reopen(self):
        _log("POOL REOPEN")
        self._closed = False


class RecordSession:
    def __init__(self):
        self.reset()

    def reset(self):
        self.recording = self.paused = False
        self.started_at = self.pause_start = self.paused_total = self.distance_m = 0.0
        self.segments = [[]]
        self.gaps = {}
        self.cur_sid = self.marker_pos = self.f_ema = self.last_fix = self.last_rx_ts = None
        _log("SESSION RESET")

    def _filtered(self, lat, lon, speed, acc):
        if self.f_ema is None:
            self.f_ema = (lat, lon)
        else:
            a = _ema_alpha(speed, acc)
            self.f_ema = (self.f_ema[0] + (lat - self.f_ema[0]) * a,
                          self.f_ema[1] + (lon - self.f_ema[1]) * a)
        return self.f_ema

    def add_point(self, lat, lon, sid, speed=None, acc=None, ts=None):
        ts = float(ts) if ts else time.time()
        lat, lon = float(lat), float(lon)
        seg_changed = sid != self.cur_sid
        self.cur_sid = sid
        new_segment = mark_gap = False

        if self.last_fix is not None and self.segments[-1]:
            dist = _haversine_m(*self.last_fix, lat, lon)
            dt = max(0.0, ts - (self.last_rx_ts or ts))
            jumped = dist >= BRIDGE_MIN_METERS and dt >= GAP_MARK_SECONDS
            if seg_changed or jumped:
                self.f_ema = None
                ok = dt <= MAX_BRIDGE_SECONDS and dist / max(dt, 1.0) <= MAX_BRIDGE_SPEED
                if seg_changed and not ok:
                    self.segments.append([])
                    new_segment = True
                    _log(f"NEW SEGMENT (sid={sid}, dist={dist:.1f}m, dt={dt:.1f}s)")
                else:
                    mark_gap = dist >= BRIDGE_MIN_METERS
                    if mark_gap:
                        _log(f"BRIDGE GAP (dist={dist:.1f}m, dt={dt:.1f}s)")

        self.last_rx_ts = ts
        la, lo = self._filtered(lat, lon, speed, acc)
        seg = self.segments[-1]
        if seg:
            step = _haversine_m(*seg[-1], la, lo)
            if step < MIN_SEGMENT_METERS:
                return new_segment
            self.distance_m += step
            if mark_gap:
                self.gaps.setdefault(len(self.segments) - 1, set()).add(len(seg))
        seg.append((la, lo))
        self.last_fix = self.marker_pos = (la, lo)
        return new_segment

    def handle_event(self, ev, ts):
        if ev == "pause" and not self.paused:
            self.paused, self.pause_start = True, ts
            _log(f"PAUSE at {ts:.2f}")
        elif ev == "resume" and self.paused:
            self.paused_total += max(0, ts - self.pause_start)
            self.paused = False
            _log(f"RESUME at {ts:.2f}, total paused={self.paused_total:.2f}s")

    def paused_seconds(self, now):
        return self.paused_total + (max(0, now - self.pause_start) if self.paused else 0)

    def active_seconds(self, now):
        return max(0, now - self.started_at - self.paused_seconds(now))


class RecordPage:
    road_snap_fn = None

    def __init__(self, ctx):
        _log("=== __init__ START ===")
        self.ctx = ctx
        self.session = RecordSession()
        self.pipeline = self.geo = self._ticker_task = None
        self.mag = None
        self.heading = HeadingFilter()
        self.stop_armed = self.centered = self.visible = False
        self._dialog_open = False
        self._stopping = False
        self.foreground = True
        self._pool = _TaskPool(ctx.page)
        self._last_raw = self._started_mono = 0.0
        self.gps_status = ""
        self._visual_heading = 0.0
        self._stable = []
        self._tail = []
        self._poly_cache = {}
        self._smooth_cache = {}
        self._last_center_ts = 0.0
        self._last_center_pos = None
        self._center_task_active = False

        self.done_layer = fm.PolylineLayer(polylines=[])
        self.live_layer = fm.PolylineLayer(polylines=[])

        try:
            c_lat, c_lon = _as_latlon(DEFAULT_CENTER)
        except Exception:
            c_lat, c_lon = -6.9175, 107.6191
        _log(f"Map center: {c_lat:.5f}, {c_lon:.5f}")

        self.human_icon = ft.Container(
            content=ft.Image(src="icon/track.png", width=MARKER_SIZE, height=MARKER_SIZE))
        self.human = fm.Marker(
            coordinates=_ll(c_lat, c_lon), width=MARKER_SIZE, height=MARKER_SIZE,
            content=self.human_icon, visible=False, alignment=ft.Alignment.CENTER)
        self.marker_layer = fm.MarkerLayer(markers=[self.human])
        self.map = fm.Map(
            expand=True, initial_center=_ll(c_lat, c_lon), initial_zoom=MAP_INITIAL_ZOOM,
            min_zoom=10, max_zoom=MAP_MAX_ZOOM,
            layers=[make_tile_layer(), self.done_layer, self.live_layer, self.marker_layer])
        _log("Map created")

        self.timer = txt("00:00:00", size=22, weight=ft.FontWeight.W_500, max_lines=1)
        self.status = txt("Menunggu GPS...", size=12, color=MUTED)
        self.status_card = ft.Container(
            left=12, top=16, right=144, bgcolor=SURFACE, border_radius=16,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            content=ft.Column([self.timer, self.status], spacing=2, tight=True))

        self.compass = Compass(self._on_toggle_follow)
        _log("Compass created")

        self.stop_btn = button("STOP", self._on_stop_pressed, bgcolor=RED)
        self.stop_btn.width = 240
        self.stop_row = ft.Row([self.stop_btn], left=0, right=0, bottom=40,
                               alignment=ft.MainAxisAlignment.CENTER, visible=False)
        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Stack([self.map, self.status_card, self.compass.view, self.stop_row],
                             expand=True))
        _log("=== __init__ END ===")

    # ---------- lifecycle ----------
    async def on_enter(self):
        _log("=== on_enter START ===")
        self.visible = True
        self._pool.reopen()
        _log(f"state: recording={self.session.recording}, dialog_open={self._dialog_open}, "
             f"stopping={self._stopping}, mag={self.mag is not None}, geo={self.geo is not None}")
        if USE_MAGNETOMETER and self.ctx.is_mobile and self.mag is None:
            try:
                _log("Creating magnetometer...")
                self.mag = ft.Magnetometer(
                    enabled=True, interval=ft.Duration(milliseconds=200),
                    on_reading=self._on_mag_reading, on_error=self._on_mag_error)
                self.ctx.page.services.append(self.mag)
                self.ctx.page.update()
                _log("Magnetometer CREATED OK")
            except Exception as e:
                _log(f"Magnetometer FAILED: {e!r}")
                self.mag = None
        else:
            _log(f"Magnetometer SKIP (use={USE_MAGNETOMETER}, mobile={self.ctx.is_mobile}, "
                 f"existing={self.mag is not None})")
        self._ensure_ticker()
        if self.session.recording:
            _log("Resuming existing recording, redraw...")
            self._pool.spawn(self._redraw_all)
        else:
            _log("Opening start dialog...")
            self._open_start_dialog()
        _log("=== on_enter END ===")

    async def on_leave(self):
        _log("=== on_leave START ===")
        self.visible = False
        self._stop_stream()
        self._pool.cancel_all()
        self._ticker_task = None
        self._center_task_active = False
        if self.mag is not None:
            with suppress(Exception):
                self.ctx.page.services.remove(self.mag)
                self.ctx.page.update()
            self.mag = None
            _log("Magnetometer REMOVED")
        _log("=== on_leave END ===")

    def suspend_ui(self):
        _log("suspend_ui()")
        self.foreground = False

    def resume_ui(self):
        _log(f"resume_ui() recording={self.session.recording}, visible={self.visible}")
        self.foreground = True
        if self.session.recording and self.visible:
            self._pool.reopen()
            self._pool.spawn(self._redraw_all)
            self._tick()

    @property
    def ui_active(self):
        return self.foreground and self.visible

    @property
    def follow_heading(self):
        return self.compass.follow

    def _weight(self):
        return valid_weight(getattr(self.ctx, "weight_kg", None))

    # ---------- sensor ----------
    def _on_mag_reading(self, e):
        if self.mag is None or not self.visible:
            return
        try:
            deg = math.degrees(math.atan2(-e.x, e.y)) % 360.0
            self.heading.update(deg, None, sensor=True)
        except Exception as ex:
            _log(f"MAG READING ERROR: {ex!r}")

    def _on_mag_error(self, e):
        _log(f"MAG ERROR: {getattr(e, 'message', e)}")

    # ---------- dialog ----------
    def _open_start_dialog(self):
        if self._dialog_open:
            _log("Dialog already open, SKIP")
            return
        _log("Opening start dialog")
        self._dialog_open = True
        page, started = self.ctx.page, {"ok": False}
        message = txt("", size=12, color=ERROR, visible=False)

        def warn(text):
            _log(f"Dialog warn: {text}")
            message.value, message.visible = text, True
            with suppress(Exception):
                message.update()

        async def back(e):
            _log("Dialog: Back pressed")
            page.pop_dialog()

        async def start(e):
            _log("Dialog: Start pressed")
            if started["ok"]:
                return
            message.visible = False
            with suppress(Exception):
                message.update()
            ok, err = await self._preflight()
            if not ok:
                return warn(err)
            if not await self._begin():
                return warn("Gagal menjalankan perekaman.")
            started["ok"] = True
            page.pop_dialog()

        def dismissed(e):
            _log(f"Dialog dismissed, started.ok={started['ok']}")
            self._dialog_open = False
            if not started["ok"]:
                page.run_task(self.ctx.navigate, "Home")

        page.show_dialog(ft.AlertDialog(
            modal=True, bgcolor=SURFACE, on_dismiss=dismissed, title=ft.Text("Record"),
            content=ft.Column([txt("Siap mulai merekam aktivitasmu?", color=MUTED), message],
                              tight=True, spacing=12, width=280),
            actions=[button("Back", back, bgcolor=GREY),
                     button("Start", start, bgcolor=ORANGE)]))

    async def _preflight(self):
        _log("=== preflight START ===")
        if not self.ctx.is_mobile:
            _log("Not mobile, preflight OK")
            return True, ""
        geo, st = self.ctx.geolocator, fg.GeolocatorPermissionStatus
        bad = (st.DENIED, st.UNABLE_TO_DETERMINE)
        try:
            status = await geo.get_permission_status()
            _log(f"Permission status: {status}")
            if status in bad:
                status = await geo.request_permission()
                _log(f"After request: {status}")
            if status == st.DENIED_FOREVER:
                return False, "Izin lokasi ditolak permanen. Aktifkan lewat Pengaturan aplikasi."
            if status in bad:
                return False, "Izin lokasi diperlukan untuk merekam."
            if not await geo.is_location_service_enabled():
                return False, "GPS mati. Nyalakan lokasi dulu, lalu tekan Start lagi."
        except Exception as e:
            _log(f"Preflight error: {e!r}")
            return False, "Gagal memeriksa izin atau GPS."
        with suppress(Exception):
            await self.ctx.notifications.request_permissions()
        _log("=== preflight OK ===")
        return True, ""

    # ---------- begin ----------
    async def _begin(self):
        _log("=== _begin START ===")
        self._pool.reopen()
        s = self.session
        s.reset()
        s.recording, s.started_at = True, time.time()
        self._started_mono, self._last_raw = time.monotonic(), 0.0
        self.gps_status = ""
        self.centered = False
        self._stopping = False
        self._visual_heading = 0.0
        self.heading.reset()
        with suppress(Exception):
            self.compass.rotate(0, update=True)
        self._stable, self._tail = [], []
        self._poly_cache.clear()
        self._smooth_cache.clear()
        self._last_center_ts = 0.0
        self._last_center_pos = None
        self._center_task_active = False
        self.done_layer.polylines, self.live_layer.polylines = [], []
        self.human.visible = False
        self.timer.value, self.status.value = "00:00:00", "Menunggu GPS..."
        self.stop_row.visible = True

        weight = valid_weight(Profiles.Read().get("berat_badan") or self._weight())
        _log(f"Weight: {weight}kg")
        self.ctx.weight_kg = weight
        self.pipeline = Pipeline(on_data=self._on_pipeline_data, weight_kg=weight)
        _log("Pipeline created")

        try:
            if self.ctx.is_mobile:
                _log("Starting GPS stream...")
                await self._start_stream()
                _log("GPS stream started")
            else:
                _log("Starting simulation...")
                self._pool.spawn(simulate_walk, self.pipeline, lambda: self.session.recording)
        except Exception as e:
            _log(f"START STREAM ERROR: {e!r}\n{traceback.format_exc()}")
            s.recording = self.stop_row.visible = False
            return False
        self._ensure_ticker()
        self._pool.spawn(self._watchdog)
        with suppress(Exception):
            self.view.update()
        _log("=== _begin END (OK) ===")
        return True

    def _ensure_ticker(self):
        if self._ticker_task is None or self._ticker_task.done():
            _log("Creating ticker")
            self._ticker_task = self._pool.spawn(self._ticker)
        else:
            _log("Ticker already running")

    def _geo_config(self):
        best = fg.GeolocatorPositionAccuracy.BEST
        if self.ctx.page.platform != ft.PagePlatform.ANDROID:
            return fg.GeolocatorConfiguration(accuracy=best, distance_filter=0)
        return fg.GeolocatorAndroidConfiguration(
            accuracy=best, distance_filter=0,
            interval_duration=ft.Duration(milliseconds=GPS_INTERVAL_MS),
            foreground_notification_config=fg.ForegroundNotificationConfiguration(
                notification_title="JAGJAG sedang merekam",
                notification_text="Rute aktivitasmu sedang direkam.",
                notification_channel_name="Perekaman rute",
                notification_enable_wake_lock=True, notification_set_ongoing=True))

    async def _start_stream(self):
        _log("_start_stream: stopping old stream first")
        if self.geo is not None:
            with suppress(Exception):
                self.ctx.page.services.remove(self.geo)
                self.ctx.page.update()
            self.geo = None
            await asyncio.sleep(0.15)
        _log("_start_stream: creating new Geolocator")
        self.geo = fg.Geolocator(
            configuration=self._geo_config(),
            on_position_change=self._on_position,
            on_error=lambda e: (_log(f"GPS ERROR: {e.data}"),
                                setattr(self, "gps_status",
                                        f"GPS error: {str(e.data)[:60]}")))
        self.ctx.page.services.append(self.geo)
        self.ctx.page.update()
        _log("_start_stream: Geolocator added to services")

    def _stop_stream(self):
        if self.geo is not None:
            _log("_stop_stream: removing Geolocator")
            with suppress(Exception):
                self.ctx.page.services.remove(self.geo)
                self.ctx.page.update()
            self.geo = None
        else:
            _log("_stop_stream: geo is None, skip")

    def _on_position(self, e):
        if not self.session.recording or not self.visible:
            return
        pos = e.position
        if pos is None:
            return
        self._last_raw = time.time()
        ts = pos.timestamp.timestamp() if pos.timestamp else self._last_raw
        acc = pos.accuracy or 0.0
        self.heading.update(pos.heading, pos.speed)
        ok = self.pipeline.feed(pos.latitude, pos.longitude, acc, ts)
        _log(f"POS: lat={pos.latitude:.5f} lon={pos.longitude:.5f} acc={acc:.1f}m ok={ok}")
        self.gps_status = (f"GPS aktif (±{acc:.0f} m)" if ok
                           else f"Sinyal lemah (±{acc:.0f} m), coba di tempat terbuka")

    def _on_pipeline_data(self, data):
        if not self.visible:
            return
        s = self.session
        if "ev" in data:
            return s.handle_event(data["ev"], float(data.get("ts", time.time())))
        try:
            lat, lon = _as_latlon((data["lat"], data["lon"]))
            ts = float(data.get("ts", 0))
        except Exception:
            _log(f"PIPELINE DATA PARSE ERROR: {data}")
            return traceback.print_exc()
        if ts < s.started_at - 1:
            return
        new_segment = s.add_point(lat, lon, data.get("seg", 0), data.get("speed"),
                                  data.get("accuracy") or data.get("acc"), ts)
        if s.marker_pos and not self.ctx.is_mobile:
            self.heading.update_track(*s.marker_pos)
        if self.ui_active and s.marker_pos:
            self._draw_point(*s.marker_pos, new_segment)
            self._after_point(*s.marker_pos)

    # ---------- polyline ----------
    def _poly(self, coords, bridge=False):
        kw = dict(coordinates=coords, stroke_cap=ft.StrokeCap.ROUND,
                  stroke_join=ft.StrokeJoin.ROUND, stroke_width=3 if bridge else 4,
                  color=ft.Colors.with_opacity(BRIDGE_OPACITY, ORANGE) if bridge else ORANGE)
        if bridge:
            with suppress(TypeError):
                return fm.PolylineMarker(dotted=True, **kw)
        return fm.PolylineMarker(**kw)

    def _smooth_chunk(self, seg_id, seg, st, en):
        key = (seg_id, st, en)
        pts = self._smooth_cache.get(key)
        if pts is None:
            pts = [_ll(la, lo) for la, lo in _smooth(seg[st:en])]
            self._smooth_cache[key] = pts
        return pts

    def _build_markers(self, idx, seg, gaps):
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
                    poly = self._poly(self._smooth_chunk(idx, seg, st, en))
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

    def _draw_point(self, lat, lon, new_segment):
        idx = len(self.session.segments) - 1
        segs = self.session.segments
        if not 0 <= idx < len(segs):
            _log(f"_draw_point: idx {idx} out of range")
            return
        missing = idx + 1 - len(self._stable)
        if missing > 0:
            self._stable += [[] for _ in range(missing)]
            self._tail += [[] for _ in range(missing)]
        before = len(self._stable[idx])
        self._stable[idx], self._tail[idx] = self._build_markers(
            idx, segs[idx], self.session.gaps.get(idx, ()))
        self.live_layer.polylines = [m for ms in self._tail for m in ms]
        with suppress(Exception):
            self.live_layer.update()
        if len(self._stable[idx]) != before:
            self.done_layer.polylines = [m for ms in self._stable for m in ms]
            with suppress(Exception):
                self.done_layer.update()

    def _flush_polys(self):
        self.done_layer.polylines = [m for ms in self._stable for m in ms]
        self.live_layer.polylines = [m for ms in self._tail for m in ms]

    async def _redraw_all(self):
        _log("_redraw_all START")
        if not self.visible:
            _log("_redraw_all: not visible, skip")
            return
        segs = self.session.segments
        _log(f"_redraw_all: {len(segs)} segments, "
             f"{sum(len(s) for s in segs)} points total")
        snapped = None
        if self.road_snap_fn is not None:
            try:
                loop = asyncio.get_running_loop()
                snapped = await loop.run_in_executor(None, self.road_snap_fn, segs)
                _log("_redraw_all: road snap OK")
            except Exception as e:
                _log(f"_redraw_all: road snap error {e!r}")
        if snapped is not None:
            self._stable = [[self._poly([_ll(la, lo) for la, lo in sm])]
                            if len(sm := _smooth(seg)) >= 2 else [] for seg in snapped]
            self._tail = [[] for _ in self._stable]
        else:
            built = [self._build_markers(i, seg, self.session.gaps.get(i, ()))
                     for i, seg in enumerate(segs)]
            self._stable = [b[0] for b in built]
            self._tail = [b[1] for b in built]
        self._flush_polys()
        if self.session.marker_pos:
            self.human.coordinates = _ll(*self.session.marker_pos)
            self.human.visible = True
            with suppress(Exception):
                self.marker_layer.update()
        if self.visible:
            with suppress(Exception):
                self.view.update()
        _log("_redraw_all END")

    # ---------- marker & center ----------
    def _move_marker(self, lat, lon):
        self.human.coordinates = _ll(lat, lon)
        if not self.human.visible:
            self.human.visible = True
            _log("Marker visible")
        with suppress(Exception):
            self.marker_layer.update()

    def _after_point(self, lat, lon):
        self._move_marker(lat, lon)
        if (not self.centered or self.follow_heading) and self.ui_active:
            self._request_center(lat, lon)

    def _request_center(self, lat, lon):
        if self._center_task_active or not self.ui_active:
            return
        now = time.monotonic()
        if now - self._last_center_ts < CENTER_THROTTLE_S:
            return
        if self._last_center_pos and _haversine_m(*self._last_center_pos, lat, lon) < CENTER_MIN_MOVE_M:
            return
        self._last_center_ts, self._last_center_pos = now, (lat, lon)
        self.centered = True
        self._center_task_active = True
        self._pool.spawn(self._center_guarded, lat, lon)

    async def _center_guarded(self, lat, lon):
        try:
            await self._center(lat, lon)
        finally:
            self._center_task_active = False

    async def _center(self, lat, lon):
        h = self.heading.value()
        try:
            await self.map.move_to(
                destination=_ll(*_as_latlon((lat, lon))),
                rotation=-h if (self.follow_heading and h is not None) else None,
                animation_duration=ft.Duration(milliseconds=250))
            _log(f"CENTER: {lat:.5f},{lon:.5f} rot={-h if self.follow_heading else None}")
        except Exception as e:
            _log(f"CENTER ERROR: {e!r}")

    def _apply_heading_visuals(self):
        h = self.heading.value()
        if h is None:
            return
        self._visual_heading = _lerp_angle_deg(self._visual_heading, float(h), HEADING_LERP)
        with suppress(Exception):
            self.compass.rotate(self._visual_heading, update=True)
        self.human.rotate = self.follow_heading
        self.human_icon.rotate = ft.Rotate(
            angle=0 if self.follow_heading else math.radians(self._visual_heading or 0))
        with suppress(Exception):
            self.human_icon.update()

    async def _on_toggle_follow(self, follow):
        _log(f"Toggle follow: {follow}")
        self._apply_heading_visuals()
        with suppress(Exception):
            self.marker_layer.update()
        if follow and self.session.marker_pos:
            await self._center(*self.session.marker_pos)
        else:
            with suppress(Exception):
                await self.map.reset_rotation()

    # ---------- ticker & watchdog ----------
    async def _ticker(self):
        _log("Ticker STARTED")
        while self.visible or self.session.recording:
            try:
                self._tick()
            except Exception as e:
                _log(f"TICK ERROR: {e!r}\n{traceback.format_exc()}")
            interval = TICK_RECORDING_S if self.session.recording else TICK_IDLE_S
            await asyncio.sleep(interval)
        _log("Ticker STOPPED")

    def _tick(self):
        s = self.session
        if self.pipeline:
            with suppress(Exception):
                self.pipeline.flush()
        if not self.ui_active:
            return
        self._apply_heading_visuals()
        if not s.recording:
            return
        now = time.time()
        duration = s.active_seconds(now)
        self.timer.value = fmt_clock(duration, s.paused)
        calories = calories_from_movement(s.distance_m, duration, self._weight())
        if self._last_raw and now - self._last_raw > SIGNAL_LOST_SECONDS:
            self.gps_status = "Sinyal hilang, jalur akan disambung otomatis"
        pos = (f"{s.marker_pos[0]:.5f}, {s.marker_pos[1]:.5f}" if s.marker_pos
               else self.gps_status or "Menunggu GPS...")
        direction = HeadingFilter.label(self.heading.value())
        lines = [pos, f"{fmt_distance(s.distance_m)}  •  {calories:.0f} kcal"]
        if direction:
            lines.append(direction)
        if s.marker_pos and self.gps_status:
            lines.append(self.gps_status)
        self.status.value = "\n".join(lines)
        with suppress(Exception):
            self.status_card.update()

    async def _watchdog(self):
        _log("Watchdog STARTED")
        while self.session.recording:
            await asyncio.sleep(5)
            if not self.session.recording or not self.ctx.is_mobile:
                continue
            waited = time.monotonic() - self._started_mono
            if not self._last_raw:
                self.gps_status = f"Menunggu sinyal GPS ({int(waited)} dtk)..."
                stale = waited > WATCHDOG_FIRST_FIX
            else:
                stale = time.time() - self._last_raw > WATCHDOG_STALE
            if stale:
                _log(f"WATCHDOG: stale (waited={waited:.1f}s, last_raw={self._last_raw:.0f})")
                self.gps_status = "Tidak ada sinyal, mendaftar ulang GPS..."
                try:
                    await self._start_stream()
                except Exception as e:
                    _log(f"WATCHDOG restart failed: {e!r}")
                self._last_raw, self._started_mono = time.time(), time.monotonic()
        _log("Watchdog STOPPED")

    # ---------- stop ----------
    async def _on_stop_pressed(self, e):
        _log(f"STOP pressed: recording={self.session.recording}, "
             f"armed={self.stop_armed}, stopping={self._stopping}")
        if not self.session.recording or self._stopping:
            return
        if not self.stop_armed:
            self._set_armed(True)
            self._pool.spawn(self._disarm_later)
            return
        self._set_armed(False)
        self._stopping = True
        try:
            await self.stop_tracking()
        finally:
            self._stopping = False

    async def _disarm_later(self):
        try:
            await asyncio.sleep(STOP_CONFIRM_SECONDS)
            self._set_armed(False)
        except asyncio.CancelledError:
            _log("disarm_later CANCELLED")
        except Exception as e:
            _log(f"disarm_later ERROR: {e!r}")

    def _set_armed(self, armed):
        _log(f"set_armed({armed})")
        self.stop_armed = armed
        self.stop_btn.content = "Tekan lagi untuk berhenti" if armed else "STOP"
        self.stop_btn.bgcolor = DARK_RED if armed else RED
        with suppress(Exception):
            self.stop_btn.update()

    async def stop_tracking(self):
        _log("=== stop_tracking START ===")
        if not self.session.recording:
            _log("stop_tracking: not recording, return")
            return
        s = self.session
        self._set_armed(False)
        self._stop_stream()
        if self.pipeline:
            with suppress(Exception):
                self.pipeline.flush()
        s.recording = False
        now, saved = time.time(), None
        try:
            duration = s.active_seconds(now)
            _log(f"Saving history: duration={duration:.1f}s, dist={s.distance_m:.1f}m")
            loop = asyncio.get_running_loop()
            saved = await loop.run_in_executor(
                None,
                lambda: HistoryManager.add(
                    started_at=s.started_at, ended_at=now,
                    paused_s=s.paused_seconds(now), segments=s.segments,
                    distance_m=s.distance_m,
                    calories=calories_from_movement(
                        s.distance_m, duration, self._weight()))
            ) or None
            _log(f"History saved: {saved}")
        except Exception as e:
            _log(f"SAVE HISTORY ERROR: {e!r}\n{traceback.format_exc()}")
        self._pool.cancel_all()
        self._ticker_task = None
        self._center_task_active = False
        with suppress(Exception):
            self.compass.set_follow(False)
        self.stop_row.visible = False
        s.paused = False
        self.human.visible = False
        s.marker_pos = None
        self.centered = False
        self._last_center_ts = 0.0
        self._last_center_pos = None
        with suppress(Exception):
            self.stop_row.update()
            self.marker_layer.update()
        with suppress(Exception):
            self.ctx.snack("Perekaman disimpan ke riwayat" if saved
                           else "Perekaman dihentikan (jalur terlalu pendek, tidak disimpan)")
        _log("Navigating to Home...")
        try:
            await self.ctx.navigate("Home")
            _log("=== stop_tracking END (navigate OK) ===")
        except Exception as e:
            _log(f"NAVIGATE HOME ERROR: {e!r}\n{traceback.format_exc()}")