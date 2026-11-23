import json
import os
import time
from collections import deque

from kivy.clock import Clock
from kivy.factory import Factory
from kivy.metrics import dp
from kivy.properties import BooleanProperty
from kivy.uix.modalview import ModalView
from kivy.graphics import Color, Line
from kivy.lang import Builder

from kivy_garden.mapview import MapLayer, MapView
from kivymd.app import MDApp
from kivymd.uix.screen import MDScreen

from content.util.paths import Paths
from content.service.track_manager import TrackManager
from content.service.history_manager import HistoryManager
from content.service.compass_manager import CompassManager


LIVE_FILE = Paths.TRACK

ORANGE = (1, 0.4, 0.13, 1)

# ---- Parameter performa (silakan disetel) ----
CHUNK = 150            # titik per objek Line (mencegah copy list raksasa)
MIN_PX = 3             # titik < 3 px dari titik sebelumnya tidak digambar
REPOSITION_DELAY = 0.15  # debounce redraw jalur saat peta digeser/zoom
ANIM_FPS = 15          # animasi marker 15 fps (dulu 60 fps)
COMPASS_HZ = 5
COMPASS_MIN_DELTA = 3  # derajat; perubahan lebih kecil diabaikan
MAX_ZOOM = 17          # zoom tinggi = jauh lebih banyak tile di RAM
MIN_ZOOM = 10


class RecordModal(ModalView):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.started = False

    def on_start(self):

        if self.started:
            return

        if not TrackManager.has_permission():
            TrackManager.ask_permission(
                self._after_permission
            )
            return

        if not TrackManager.gps_enabled():
            self._warn(
                "GPS mati. Nyalakan lokasi dulu, lalu tekan Start."
            )
            return

        self._begin()

    def _after_permission(self, granted):

        if granted:
            self.on_start()
        else:
            self._warn(
                "Izin lokasi diperlukan untuk merekam."
            )

    def _begin(self):

        app = MDApp.get_running_app()

        record = app.root.ids.screen_manager.get_screen(
            "Record"
        )

        if not TrackManager.start():
            self._warn(
                "Gagal menjalankan perekaman."
            )
            return

        record.start_timer()

        self.started = True
        self.dismiss()

    def _warn(self, message):

        from kivymd.uix.snackbar import (
            MDSnackbar,
            MDSnackbarText
        )

        MDSnackbar(
            MDSnackbarText(text=message),
            y=dp(24),
            pos_hint={"center_x": 0.5},
            size_hint_x=0.9,
        ).open()

    def on_dismiss(self):

        if not self.started:

            app = MDApp.get_running_app()

            app.root.ids.screen_manager.current = "Home"
            app.root.ids.navbar.select("Home")


class TrackLine(MapLayer):
    """
    Optimasi:
    - Line dipecah per CHUNK titik -> add_point hanya menyentuh <=150 titik,
      bukan seluruh jalur (sebelumnya O(n) per titik, jadi O(n^2) total).
    - Titik yang terlalu dekat (dalam piksel) tidak digambar.
    - reposition() di-debounce, dan menggambar ulang dengan decimation.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.segments = [[]]

        self._cur_line = None
        self._cur_pts = []

        self.tail_line = None
        self.tail_pos = None

        self._repos_trigger = Clock.create_trigger(
            self._do_reposition,
            REPOSITION_DELAY
        )

    # ---------- helper ----------

    def _open_line(self, points):

        with self.canvas:
            Color(*ORANGE)

            line = Line(
                points=points,
                width=3,
                cap="round",
                joint="round"
            )

        self._cur_line = line
        self._cur_pts = list(points)

    # ---------- API ----------

    def add_point(self, lat, lon):

        self.segments[-1].append((lat, lon))

        mapview = self.parent

        if mapview is None:
            return

        x, y = mapview.get_window_xy_from(
            lat,
            lon,
            mapview.zoom
        )

        if self._cur_line is None:
            self._open_line([x, y])
            return

        pts = self._cur_pts

        # lewati titik yang nyaris menumpuk
        if abs(x - pts[-2]) + abs(y - pts[-1]) < MIN_PX:
            return

        pts.extend((x, y))
        self._cur_line.points = pts

        if len(pts) >= CHUNK * 2:
            # mulai Line baru, sambung dari titik terakhir
            self._open_line(pts[-2:])

    def break_line(self):

        if self.segments[-1]:
            self.segments.append([])

        self._cur_line = None
        self._cur_pts = []

        self.clear_tail()

    def set_tail(self, lat, lon):

        mapview = self.parent
        segment = self.segments[-1]

        if mapview is None or not segment:
            return

        self.tail_pos = (lat, lon)

        if self.tail_line is None:

            with self.canvas:
                Color(*ORANGE)

                self.tail_line = Line(
                    width=3,
                    cap="round",
                    joint="round"
                )

        zoom = mapview.zoom
        get_xy = mapview.get_window_xy_from

        ax, ay = get_xy(segment[-1][0], segment[-1][1], zoom)
        bx, by = get_xy(lat, lon, zoom)

        self.tail_line.points = [ax, ay, bx, by]

    def clear_tail(self):

        self.tail_pos = None

        if self.tail_line is not None:
            self.tail_line.points = []

    def clear(self):

        self.segments = [[]]

        self._cur_line = None
        self._cur_pts = []

        self.tail_line = None
        self.tail_pos = None

        self.canvas.clear()

    def reposition(self):
        # dipanggil MapView berkali-kali saat geser/zoom -> debounce
        self._repos_trigger()

    def _do_reposition(self, *_):

        mapview = self.parent

        if mapview is None:
            return

        self.canvas.clear()

        self._cur_line = None
        self._cur_pts = []
        self.tail_line = None

        zoom = mapview.zoom
        get_xy = mapview.get_window_xy_from
        step = CHUNK * 2

        for segment in self.segments:

            if not segment:
                continue

            pts = []
            lx = ly = None
            x = y = None

            for lat, lon in segment:

                x, y = get_xy(lat, lon, zoom)

                if (
                    lx is not None
                    and abs(x - lx) + abs(y - ly) < MIN_PX
                ):
                    continue

                pts.extend((x, y))
                lx, ly = x, y

            # pastikan titik paling akhir ikut tergambar
            if x is not None and (x, y) != (lx, ly):
                pts.extend((x, y))

            n = len(pts)

            for i in range(0, max(n - 2, 1), step):
                self._open_line(pts[i:i + step + 2])

        if not self.segments[-1]:
            self._cur_line = None
            self._cur_pts = []

        if self.tail_pos:
            self.set_tail(*self.tail_pos)


class Record(MDScreen):

    _clock = None
    _compass_clock = None

    _anim = None
    _target = None
    _a_from = None
    _a_dur = 1.0
    _a_t0 = 0.0

    _last_heading = None
    _last_status = ""

    recording = BooleanProperty(False)
    paused = BooleanProperty(False)
    follow_heading = BooleanProperty(False)

    started_at = 0

    marker_pos = None
    cur_sid = None

    centered = False

    pause_start = 0
    paused_total = 0

    last_ts = None

    _offset = 0

    def on_kv_post(self, base_widget):

        self.map_view = self.ids.map_view
        self.human_position = self.ids.human_position
        self.status = self.ids.status

        self.queue = deque()

        self._last_follow_update = 0.0

        try:

            cache = os.path.join(
                MDApp.get_running_app().user_data_dir,
                "map_cache"
            )

            os.makedirs(cache, exist_ok=True)

            self.map_view.map_source.cache_dir = cache

        except Exception as e:

            print(
                "[record] cache_dir error:",
                repr(e)
            )

        # batasi zoom -> jumlah tile di RAM jauh berkurang
        try:
            self.map_view.map_source.max_zoom = MAX_ZOOM
            self.map_view.map_source.min_zoom = MIN_ZOOM
        except Exception as e:
            print("[record] zoom limit error:", repr(e))

        self.map_view.bind(
            zoom=self.update_marker_scale
        )

        self.update_marker_scale(
            self.map_view,
            self.map_view.zoom
        )

    def on_enter(self):

        self._start_compass()

        if self.recording:

            self._schedule()
            self.tick(0)

        else:

            Factory.RecordModal().open()

    def on_leave(self):

        self._stop_compass()
        self.cancel_timers()
        self._flush()

    # --------------------------------------------------
    # Compass
    # --------------------------------------------------

    def _start_compass(self):

        CompassManager.start()

        if self._compass_clock is None:

            self._compass_clock = Clock.schedule_interval(
                self._update_compass,
                1 / COMPASS_HZ
            )

    def _stop_compass(self):

        if self._compass_clock:

            self._compass_clock.cancel()
            self._compass_clock = None

        CompassManager.stop()

    def _update_compass(self, dt):

        heading = CompassManager.heading()

        if heading is None:
            return

        # abaikan getaran kecil -> hindari redraw canvas tiap 0.2 dtk
        if self._last_heading is not None:

            diff = (
                (heading - self._last_heading + 540) % 360
            ) - 180

            if abs(diff) < COMPASS_MIN_DELTA:
                return

        self._last_heading = heading

        self.ids.compass.angle = heading

        if self.follow_heading:

            self.map_view.bearing = heading
            self.human_position.rot = -heading

    def toggle_follow(self):

        self.follow_heading = not self.follow_heading

        # paksa update heading berikutnya
        self._last_heading = None

        if self.follow_heading:

            if self.marker_pos:
                self.map_view.center_on(
                    *self.marker_pos
                )

        else:

            self.map_view.bearing = 0
            self.human_position.rot = 0

    # --------------------------------------------------
    # Read tracker
    # --------------------------------------------------

    def read_new_points(self):

        path = Paths.database(LIVE_FILE)

        if not os.path.exists(path):
            return []

        try:

            with open(path, "rb") as file:

                file.seek(self._offset)
                chunk = file.read()

        except OSError:
            return []

        end = chunk.rfind(b"\n")

        if end < 0:
            return []

        self._offset += end + 1

        result = []

        for line in chunk[:end].split(b"\n"):

            try:
                data = json.loads(line)

            except ValueError:
                continue

            if "ev" in data:

                self.handle_event(data)
                continue

            try:

                lat = float(data["lat"])
                lon = float(data["lon"])

                timestamp = float(
                    data.get("ts", 0)
                )

                sid = data.get("seg", 0)

            except (ValueError, KeyError, TypeError):
                continue

            if not (
                -90 <= lat <= 90
                and -180 <= lon <= 180
            ):
                continue

            if timestamp < self.started_at - 1:
                continue

            result.append(
                (lat, lon, timestamp, sid)
            )

        return result

    def handle_event(self, data):

        try:

            timestamp = float(
                data.get("ts", time.time())
            )

        except (ValueError, TypeError):
            return

        event = data.get("ev")

        if event == "pause" and not self.paused:

            self.paused = True
            self.pause_start = timestamp

        elif event == "resume" and self.paused:

            self.paused_total += max(
                0,
                timestamp - self.pause_start
            )

            self.paused = False

    # --------------------------------------------------
    # Point processing
    # --------------------------------------------------

    def process_new_points(self):

        points = self.read_new_points()

        if not points:
            return

        self.queue.extend(points)

        if len(self.queue) > 4:

            self._stop_anim()

            while len(self.queue) > 4:

                lat, lon, timestamp, sid = (
                    self.queue.popleft()
                )

                self._commit(lat, lon, sid)
                self.last_ts = timestamp

            if self.marker_pos:
                self.move_marker(*self.marker_pos)

            self.ids.track_line.clear_tail()

        if self._anim is None:
            self._next()

    def _commit(self, lat, lon, sid):

        line = self.ids.track_line

        if sid != self.cur_sid:

            self.cur_sid = sid
            line.break_line()

        line.add_point(lat, lon)

        self.marker_pos = (lat, lon)

    def _next(self):

        if not self.queue:

            self._anim = None
            return

        lat, lon, timestamp, sid = (
            self.queue.popleft()
        )

        if sid != self.cur_sid or self.marker_pos is None:

            self._commit(lat, lon, sid)
            self.last_ts = timestamp

            self.move_marker(lat, lon)

            if not self.centered or self.follow_heading:

                self.centered = True

                self.map_view.center_on(
                    lat,
                    lon
                )

            self._next()
            return

        gap = (
            1.0
            if self.last_ts is None
            else timestamp - self.last_ts
        )

        gap = max(
            0.3,
            min(6.0, gap)
        ) / (1 + len(self.queue))

        self.last_ts = timestamp

        self._target = (lat, lon, sid)

        # Interpolasi manual 15 fps, menggantikan kivy Animation 60 fps
        self._a_from = (
            self.human_position.lat,
            self.human_position.lon
        )
        self._a_dur = gap
        self._a_t0 = time.monotonic()

        self._anim = Clock.schedule_interval(
            self._anim_step,
            1 / ANIM_FPS
        )

    def _anim_step(self, dt):

        if self._target is None:
            return

        progress = min(
            1.0,
            (time.monotonic() - self._a_t0) / self._a_dur
        )

        lat0, lon0 = self._a_from
        lat1, lon1, _ = self._target

        lat = lat0 + (lat1 - lat0) * progress
        lon = lon0 + (lon1 - lon0) * progress

        self.move_marker(lat, lon)

        if self.follow_heading:

            now = time.monotonic()

            if now - self._last_follow_update >= 0.2:

                self._last_follow_update = now

                self.map_view.center_on(lat, lon)

        self.ids.track_line.set_tail(lat, lon)

        if progress >= 1.0:

            self._anim.cancel()
            self._anim = None

            self._on_anim_done()

    def _on_anim_done(self):

        if self._target:

            lat, lon, sid = self._target

            self._target = None

            self._commit(lat, lon, sid)

            self.ids.track_line.clear_tail()

        self._next()

    def _stop_anim(self, commit=True):

        if self._anim is None:
            return

        self._anim.cancel()
        self._anim = None

        target = self._target
        self._target = None

        if target and commit:
            self._commit(*target)

    def _flush(self):

        self._stop_anim()

        while self.queue:

            lat, lon, timestamp, sid = (
                self.queue.popleft()
            )

            self._commit(lat, lon, sid)
            self.last_ts = timestamp

        if self.marker_pos:

            self.move_marker(
                *self.marker_pos
            )

        self.ids.track_line.clear_tail()

    def move_marker(self, lat, lon):

        self.human_position.lat = lat
        self.human_position.lon = lon

        layer = getattr(
            self.human_position,
            "_layer",
            None
        )

        if layer:
            layer.reposition()

    def tick(self, dt):

        self.process_new_points()

        now = time.time()

        paused_duration = (
            self.paused_total
            + (
                now - self.pause_start
                if self.paused
                else 0
            )
        )

        seconds = int(
            max(
                0,
                now - self.started_at - paused_duration
            )
        )

        hours, remaining = divmod(seconds, 3600)
        minutes, seconds = divmod(remaining, 60)

        if self.marker_pos:

            position = (
                f"{self.marker_pos[0]:.5f}, "
                f"{self.marker_pos[1]:.5f}"
            )

        else:

            position = "Menunggu GPS..."

        timer = (
            f"{hours:02d}:"
            f"{minutes:02d}:"
            f"{seconds:02d}"
        )

        if self.paused:
            timer += "  (jeda otomatis)"

        direction = CompassManager.label(
            CompassManager.heading()
        )

        text = (
            f"{timer}\n{position}"
            + (f"\n{direction}" if direction else "")
        )

        # jangan sentuh label kalau teks tidak berubah
        if text != self._last_status:
            self._last_status = text
            self.status.text = text

    def update_marker_scale(self, map_view, zoom):

        size = max(
            8,
            min(
                48,
                24 * (2 ** (zoom - 14))
            )
        )

        self.human_position.size = (
            size,
            size
        )

    # --------------------------------------------------
    # Recording controls
    # --------------------------------------------------

    def start_timer(self):

        self.cancel_timers()

        self._stop_anim(commit=False)

        self.recording = True
        self.started_at = time.time()

        self.queue = deque()

        self.marker_pos = None
        self.cur_sid = None

        self.last_ts = None

        self.centered = False

        self.paused = False
        self.pause_start = 0
        self.paused_total = 0

        self._offset = 0
        self._last_status = ""

        self.ids.track_line.clear()

        try:

            path = Paths.database(LIVE_FILE)

            open(path, "ab").close()

            self._offset = os.path.getsize(path)

        except OSError as e:

            print(
                "[record] Track file error:",
                repr(e)
            )

        self._schedule()

    def _schedule(self):

        self.cancel_timers()

        self._clock = Clock.schedule_interval(
            self.tick,
            1
        )

    def cancel_timers(self):

        if self._clock:

            self._clock.cancel()
            self._clock = None

    def save_history(self):

        now = time.time()

        paused = self.paused_total

        if self.paused:

            paused += max(
                0,
                now - self.pause_start
            )

        return HistoryManager.add(
            started_at=self.started_at,
            ended_at=now,
            paused_s=paused,
            segments=self.ids.track_line.segments
        )

    def stop_tracking(self):

        TrackManager.stop()

        self.cancel_timers()

        self.process_new_points()
        self._flush()

        saved = self.save_history()

        self.recording = False
        self.marker_pos = None

        self.status.text = (
            "Perekaman disimpan ke riwayat"
            if saved
            else
            "Perekaman dihentikan "
            "(jalur terlalu pendek, tidak disimpan)"
        )

        app = MDApp.get_running_app()

        app.root.ids.screen_manager.current = "Home"
        app.root.ids.navbar.select("Home")


Builder.load_file(Paths.file("page", "Record", "page.kv"))