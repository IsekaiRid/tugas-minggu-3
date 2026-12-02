import json
import os
import time
from collections import deque

from kivy.clock import Clock
from kivy.graphics import Color, Line, PopMatrix, PushMatrix, Translate
from kivy.lang import Builder
from kivy.properties import BooleanProperty, ObjectProperty, StringProperty
from kivy.uix.modalview import ModalView

# MapView/MapMarker diimpor supaya terdaftar di Factory untuk dipakai kv
from kivy_garden.mapview import MapLayer, MapMarker, MapView  # noqa: F401
from kivymd.app import MDApp
from kivymd.uix.screen import MDScreen

from content._components.MapSurface import MapSurface, TrackHumanMarker  # noqa: F401
from content.util.paths import Paths
from content.service.track_manager import TrackManager
from content.service.history_manager import HistoryManager
from content.service.compass_manager import CompassManager
from content.service.perf_monitor import timed


LIVE_FILE = Paths.TRACK

ORANGE = (1, 0.4, 0.13, 1)

# ---- Parameter performa ----
CHUNK = 150
MIN_PX = 3
REPOSITION_DELAY = 0.15
ANIM_FPS = 5
COMPASS_HZ = 3
COMPASS_MIN_DELTA = 6
TAIL_UPDATE_INTERVAL = 0.4
MAX_ZOOM = 17
MIN_ZOOM = 10

COMPASS_STOP_ON_LEAVE = True

STOP_CONFIRM_SECONDS = 3


class RecordModal(ModalView):

    record = ObjectProperty(None)
    started = BooleanProperty(False)
    message = StringProperty("")

    def start_pressed(self):

        if self.started:
            return

        self.message = ""

        try:

            if not TrackManager.has_permission():
                TrackManager.ask_permission(
                    self._after_permission
                )
                return

            if not TrackManager.gps_enabled():
                self._warn(
                    "GPS mati. Nyalakan lokasi dulu, "
                    "lalu tekan Start lagi."
                )
                return

        except Exception as e:

            print("[record] cek izin/GPS error:", repr(e))

            self._warn("Gagal memeriksa izin atau GPS.")
            return

        self._begin()

    def _after_permission(self, granted):

        # callback izin bisa datang dari thread lain -> pindah ke main thread
        granted = bool(granted)

        Clock.schedule_once(
            lambda dt: self._permission_result(granted),
            0
        )

    def _permission_result(self, granted):

        if granted:
            self.start_pressed()
        else:
            self._warn("Izin lokasi diperlukan untuk merekam.")

    def _begin(self):

        record = self.record

        if record is None:
            self._warn("Halaman Record tidak ditemukan.")
            return

        # siapkan state & offset file SEBELUM service jalan,
        # supaya titik pertama tidak terlewat
        record.start_timer()

        try:
            ok = TrackManager.start()

        except Exception as e:

            print("[record] TrackManager.start error:", repr(e))
            ok = False

        if not ok:

            record.abort_timer()
            self._warn("Gagal menjalankan perekaman.")
            return

        self.started = True
        self.dismiss()

    def _warn(self, message):
        # pesan inline (tanpa Snackbar -> tanpa FBO ripple)
        self.message = message

    def on_dismiss(self):

        if self.record is not None:
            self.record._modal = None

        if not self.started:

            app = MDApp.get_running_app()

            app.root.ids.screen_manager.current = "Home"
            app.root.ids.navbar.select("Home")


class TrackLine(MapLayer):
    """
    Optimasi:
    - Line dipecah per CHUNK titik -> add_point hanya menyentuh <=150 titik.
    - Titik yang terlalu dekat (dalam piksel) tidak digambar.
    - Peta hanya bergeser -> cukup ubah Translate (O(1)), tanpa rebuild.
    - Rebuild penuh (di-debounce) hanya saat zoom/skala berubah.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.segments = [[]]

        self._cur_line = None
        self._cur_pts = []

        self.tail_line = None
        self.tail_pos = None

        # Translate di canvas.before/after (tidak terhapus oleh canvas.clear())
        with self.canvas.before:
            PushMatrix()
            self._trans = Translate(0, 0)

        with self.canvas.after:
            PopMatrix()

        self._anchor = None       # (lat, lon) titik jangkar
        self._anchor_ls = None    # posisi jangkar di "line space"
        self._built_key = None    # (zoom, scale) saat jalur terakhir dibangun

        self._repos_trigger = Clock.create_trigger(
            self._do_reposition,
            REPOSITION_DELAY
        )

    # ---------- helper ----------

    def _xy(self, lat, lon):
        """Koordinat window dikurangi translate saat ini = line space."""
        mv = self.parent

        x, y = mv.get_window_xy_from(lat, lon, mv.zoom)

        return x - self._trans.x, y - self._trans.y

    def _key(self):
        mv = self.parent

        return (mv.zoom, round(getattr(mv, "_scale", 1.0), 3))

    def _first_point(self):

        for segment in self.segments:
            if segment:
                return segment[0]

        return None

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

        if self._anchor is None:

            self._anchor = (lat, lon)
            self._trans.xy = (0, 0)
            self._anchor_ls = self._xy(lat, lon)
            self._built_key = self._key()

        x, y = self._xy(lat, lon)

        if self._cur_line is None:
            self._open_line([x, y])
            return

        pts = self._cur_pts

        if abs(x - pts[-2]) + abs(y - pts[-1]) < MIN_PX:
            return

        pts.extend((x, y))
        self._cur_line.points = pts

        if len(pts) >= CHUNK * 2:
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

        if mapview is None or not segment or self._anchor is None:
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

        ax, ay = self._xy(*segment[-1])
        bx, by = self._xy(lat, lon)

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

        self._anchor = None
        self._anchor_ls = None
        self._built_key = None
        self._trans.xy = (0, 0)

        self.canvas.clear()

    def reposition(self):

        mv = self.parent

        if mv is None:
            return

        if self._anchor is None:

            # belum ada jangkar (titik datang sebelum layer terpasang)
            if self._first_point() is not None:
                self._repos_trigger()

            return

        if self._built_key == self._key():

            # hanya geser -> murah, langsung
            ax, ay = mv.get_window_xy_from(*self._anchor, mv.zoom)

            self._trans.xy = (
                ax - self._anchor_ls[0],
                ay - self._anchor_ls[1]
            )

        else:
            # zoom/skala berubah -> rebuild (di-debounce)
            self._repos_trigger()

    @timed(30)
    def _do_reposition(self, *_):

        mapview = self.parent

        if mapview is None:
            return

        if self._anchor is None:

            first = self._first_point()

            if first is None:
                return

            self._anchor = first

        self.canvas.clear()

        self._cur_line = None
        self._cur_pts = []
        self.tail_line = None

        # reset translate, jadikan posisi sekarang sebagai basis baru
        self._trans.xy = (0, 0)
        self._anchor_ls = self._xy(*self._anchor)
        self._built_key = self._key()

        step = CHUNK * 2

        for segment in self.segments:

            if not segment:
                continue

            pts = []
            lx = ly = None
            x = y = None

            for lat, lon in segment:

                x, y = self._xy(lat, lon)

                if (
                    lx is not None
                    and abs(x - lx) + abs(y - ly) < MIN_PX
                ):
                    continue

                pts.extend((x, y))
                lx, ly = x, y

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

    recording = BooleanProperty(False)
    paused = BooleanProperty(False)
    follow_heading = BooleanProperty(False)
    stop_armed = BooleanProperty(False)

    started_at = 0

    marker_pos = None
    cur_sid = None

    centered = False

    pause_start = 0
    paused_total = 0

    last_ts = None

    _offset = 0

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        # State runtime harus per-instance, bukan dibagi antar layar.
        self._clock = None
        self._compass_clock = None
        self._compass_on = False
        self._modal = None

        self._anim = None
        self._target = None
        self._a_from = None
        self._a_dur = 1.0
        self._a_t0 = 0.0

        self._last_heading = None
        self._last_status = ""
        self._stop_reset = None

        self.started_at = 0
        self.marker_pos = None
        self.cur_sid = None
        self.centered = False
        self.pause_start = 0
        self.paused_total = 0
        self.last_ts = None
        self._offset = 0

        self.queue = deque()
        self._last_follow_update = 0.0
        self._last_tail_update = 0.0

    def on_kv_post(self, base_widget):

        self.map_view = self.ids.map_view
        self.human_position = self.map_view.human_marker
        self.status = self.ids.status
        self.timer_label = self.ids.timer

        self.map_view.show_human_marker(True)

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
            print("[record] cache_dir error:", repr(e))

        try:
            self.map_view.map_source.max_zoom = MAX_ZOOM
            self.map_view.map_source.min_zoom = MIN_ZOOM
        except Exception as e:
            print("[record] zoom limit error:", repr(e))

        self.map_view.bind(zoom=self.update_marker_scale)

        # Zoom/pindah/ubah ukuran peta harus mem-build ulang koordinat layar jalur.
        # Sebelumnya hanya marker yang di-scale, sehingga translate jalur bisa usang.
        self.map_view.bind(
            zoom=self._on_map_geometry_changed,
            lat=self._on_map_geometry_changed,
            lon=self._on_map_geometry_changed,
            size=self._on_map_geometry_changed,
        )

        self.update_marker_scale(
            self.map_view,
            self.map_view.zoom
        )

    def _on_map_geometry_changed(self, *_):
        """Debounced rebuild agar marker dan TrackLine selalu memakai ruang peta baru."""
        if hasattr(self, "ids") and "track_line" in self.ids:
            self.ids.track_line.reposition()

    def on_enter(self):

        self._start_compass()

        if self.recording:

            self._schedule()
            self.tick(0)

        else:

            self._open_modal()

        try:
            self.map_view.show_human_marker(True)
            self.map_view.set_active_layer(self.ids.track_line)
        except Exception:
            pass

    def on_leave(self):

        self._stop_compass()
        self.cancel_timers()
        self._disarm_stop()
        if hasattr(self, "ids") and "track_line" in self.ids:
            self._flush()

    # --------------------------------------------------
    # Background / foreground (service tetap merekam)
    # --------------------------------------------------

    def suspend_ui(self):
        """App ke background: hentikan semua kerja UI."""

        self._stop_compass()
        self._stop_anim()
        self.cancel_timers()
        self._disarm_stop()

    def resume_ui(self):
        """App kembali: lanjutkan UI, titik yang menumpuk di-commit sekaligus."""

        manager = self.manager

        if manager is None or manager.current != self.name:
            return

        self._start_compass()

        if self.recording:

            self._schedule()
            self.tick(0)

    def _open_modal(self):

        # cegah modal ganda kalau on_enter terpanggil berulang
        if self._modal is not None:
            return

        self._modal = RecordModal(record=self)
        self._modal.open()

    # --------------------------------------------------
    # Compass
    # --------------------------------------------------

    def _start_compass(self):

        if not self._compass_on:

            try:
                CompassManager.start()
                self._compass_on = True

            except Exception as e:
                print("[record] compass start error:", repr(e))

        if self._compass_clock is None:

            self._compass_clock = Clock.schedule_interval(
                self._update_compass,
                1 / COMPASS_HZ
            )

    def _stop_compass(self):

        if self._compass_clock:

            self._compass_clock.cancel()
            self._compass_clock = None

        if COMPASS_STOP_ON_LEAVE and self._compass_on:

            try:
                CompassManager.stop()

            except Exception as e:
                print("[record] compass stop error:", repr(e))

            self._compass_on = False

    @timed(8)
    def _update_compass(self, dt):

        heading = CompassManager.heading()

        if heading is None:
            return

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

        self._last_heading = None

        if self.follow_heading:

            lat = self.human_position.lat
            lon = self.human_position.lon

            self.marker_pos = (lat, lon)
            self.map_view.center_on(lat, lon)
            self.map_view.zoom = self.map_view.zoom

            heading = CompassManager.heading()

            if heading is not None:

                self.map_view.bearing = heading
                self.human_position.rot = -heading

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

            # file dipotong/diganti -> mulai dari awal lagi
            if os.path.getsize(path) < self._offset:
                self._offset = 0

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

            if not isinstance(data, dict):
                continue

            if "ev" in data:

                self.handle_event(data)
                continue

            try:

                lat = float(data["lat"])
                lon = float(data["lon"])

                timestamp = float(data.get("ts", 0))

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

            result.append((lat, lon, timestamp, sid))

        return result

    def handle_event(self, data):

        try:
            timestamp = float(data.get("ts", time.time()))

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

                lat, lon, timestamp, sid = self.queue.popleft()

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

        if self.follow_heading:
            self.map_view.center_on(lat, lon)

    def _next(self):

        if not self.queue:

            self._anim = None
            return

        lat, lon, timestamp, sid = self.queue.popleft()

        if sid != self.cur_sid or self.marker_pos is None:

            self._commit(lat, lon, sid)
            self.last_ts = timestamp

            self.move_marker(lat, lon)

            if not self.centered or self.follow_heading:

                self.centered = True

                self.map_view.center_on(lat, lon)

            self._next()
            return

        gap = (
            1.0
            if self.last_ts is None
            else timestamp - self.last_ts
        )

        gap = max(0.3, min(6.0, gap)) / (1 + len(self.queue))

        self.last_ts = timestamp

        self._target = (lat, lon, sid)
        self._last_tail_update = 0.0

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

    @timed(8)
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

        now = time.monotonic()

        if self.follow_heading:

            if now - self._last_follow_update >= 0.2:

                self._last_follow_update = now

                self.map_view.center_on(lat, lon)

        if (
            now - self._last_tail_update >= TAIL_UPDATE_INTERVAL
            or progress >= 1.0
        ):
            self._last_tail_update = now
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

            lat, lon, timestamp, sid = self.queue.popleft()

            self._commit(lat, lon, sid)
            self.last_ts = timestamp

        if self.marker_pos:
            self.move_marker(*self.marker_pos)

        self.ids.track_line.clear_tail()

    def move_marker(self, lat, lon):

        self.human_position.lat = lat
        self.human_position.lon = lon

    @timed(8)
    def tick(self, dt):

        self.process_new_points()

        now = time.time()

        paused_duration = (
            self.paused_total
            + (now - self.pause_start if self.paused else 0)
        )

        seconds = int(
            max(0, now - self.started_at - paused_duration)
        )

        hours, remaining = divmod(seconds, 3600)
        minutes, seconds = divmod(remaining, 60)

        timer = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

        if self.paused:
            timer += "  (jeda otomatis)"

        if self.timer_label.text != timer:
            self.timer_label.text = timer

        if self.marker_pos:

            position = (
                f"{self.marker_pos[0]:.5f}, "
                f"{self.marker_pos[1]:.5f}"
            )

        else:

            position = "Menunggu GPS..."

        direction = CompassManager.label(CompassManager.heading())

        text = position + (f"\n{direction}" if direction else "")

        if text != self._last_status:
            self._last_status = text
            self.status.text = text

    def update_marker_scale(self, map_view, zoom):

        size = max(8, min(48, 24 * (2 ** (zoom - 14))))

        self.human_position.size = (size, size)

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

        self.timer_label.text = "00:00:00"
        self.status.text = "Menunggu GPS..."

        self.ids.track_line.clear()

        try:

            path = Paths.database(LIVE_FILE)

            open(path, "ab").close()

            self._offset = os.path.getsize(path)

        except OSError as e:

            print("[record] Track file error:", repr(e))

        self._schedule()

    def abort_timer(self):
        """Dipanggil kalau TrackManager.start() gagal."""

        self.cancel_timers()
        self._stop_anim(commit=False)

        self.recording = False
        self.marker_pos = None

    def _schedule(self):

        self.cancel_timers()

        self._clock = Clock.schedule_interval(self.tick, 1)

    def cancel_timers(self):

        if self._clock:

            self._clock.cancel()
            self._clock = None

    def save_history(self):

        now = time.time()

        paused = self.paused_total

        if self.paused:
            paused += max(0, now - self.pause_start)

        return HistoryManager.add(
            started_at=self.started_at,
            ended_at=now,
            paused_s=paused,
            segments=self.ids.track_line.segments
        )

    # ---- STOP: tekan 2x dalam 3 detik biar tidak kepencet ----

    def stop_pressed(self):

        if not self.recording:
            return

        if not self.stop_armed:

            self.stop_armed = True

            if self._stop_reset:
                self._stop_reset.cancel()

            self._stop_reset = Clock.schedule_once(
                self._disarm_stop,
                STOP_CONFIRM_SECONDS
            )
            return

        self._disarm_stop()
        self.stop_tracking()

    def _disarm_stop(self, *_):

        self.stop_armed = False

        if self._stop_reset:
            self._stop_reset.cancel()
            self._stop_reset = None

    def stop_tracking(self):

        self._disarm_stop()

        try:
            TrackManager.stop()

        except Exception as e:
            print("[record] TrackManager.stop error:", repr(e))

        self.cancel_timers()

        saved = False

        try:

            self.process_new_points()
            self._flush()

            saved = self.save_history()

        except Exception as e:
            print("[record] stop/save error:", repr(e))

        finally:

            # state selalu dibersihkan walau simpan gagal
            self.recording = False
            self.marker_pos = None
            self.paused = False

            if self.follow_heading:
                self.toggle_follow()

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