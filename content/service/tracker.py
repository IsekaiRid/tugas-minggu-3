import json
import math
import os
import sys
import threading
import time
import traceback

ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from content.util.math_location import distance_m, is_valid_coord
from content.util.paths import Paths

LIVE_FILE = Paths.TRACK
STATUS_FILE = os.path.join(
    os.path.dirname(Paths.database(LIVE_FILE)),
    "tracker_status.txt"
)

MAX_ACCURACY = 40.0          # fix setelah tracking berjalan
FIRST_FIX_ACCURACY = 80.0    # fix pertama boleh lebih kasar
MAX_AGE = 15.0
MIN_MOVE = 5.0
PAUSE_MOVE = 6.0
MAX_SPEED = 15.0
PROCESS_NOISE = 3.0
GAP_BREAK = 15.0
PAUSE_AFTER = 8.0

WATCHDOG_STALE = 30.0
WATCHDOG_FIRST_FIX = 90.0

INTERVAL_MS = 1500
MIN_INTERVAL_MS = 1000
MIN_DISTANCE_METERS = 0.0    # 0 = tetap kirim walau HP diam


# ---------------------------------------------------------------
# Log & status (print() di service p4a TIDAK muncul di logcat)
# ---------------------------------------------------------------

_alog = None


def log(msg):
    global _alog

    line = f"[tracker] {msg}"

    try:
        print(line, flush=True)
    except Exception:
        pass

    if _alog is None:
        try:
            from jnius import autoclass
            _alog = autoclass("android.util.Log")
        except Exception:
            _alog = False

    if _alog:
        try:
            _alog.i("JAGJAG", line)
        except Exception:
            pass


def set_status(text):
    """Dibaca layar Record untuk menampilkan kondisi GPS."""
    try:
        tmp = STATUS_FILE + ".tmp"

        with open(tmp, "w", encoding="utf-8") as f:
            f.write(f"{time.time():.0f}|{text}")

        os.replace(tmp, STATUS_FILE)

    except Exception:
        pass


# ---------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------

class Pipeline:

    def __init__(self):
        self.lat = None
        self.lon = None
        self.var = -1.0
        self.t = 0.0
        self.saved = None
        self.rejects = 0
        self.sid = 0
        self.last_fix = 0.0
        self.paused = False
        self.last_move = 0.0
        self.move_ref = None
        self.live_path = Paths.database(LIVE_FILE)

        self._buffer = []
        self._buffer_lock = threading.Lock()
        self._buffer_limit = 50
        self._flush_interval = 4.0

        os.makedirs(os.path.dirname(self.live_path), exist_ok=True)

    def flush(self):
        """Tulis seluruh record buffer dalam satu operasi append ke disk."""
        with self._buffer_lock:
            if not self._buffer:
                return

            batch = "".join(self._buffer)
            self._buffer.clear()

        try:
            with open(self.live_path, "ab", buffering=0) as f:
                f.write(batch.encode("utf-8"))
        except Exception as e:
            log(f"flush tracker buffer gagal: {e!r}")

            # Kembalikan batch agar tidak hilang saat kegagalan I/O sementara.
            with self._buffer_lock:
                self._buffer[0:0] = batch.splitlines(keepends=True)

    def start_flush_loop(self, stop_event):
        """Flush berkala dan final setelah stop_event aktif."""

        def loop():
            while not stop_event.wait(self._flush_interval):
                self.flush()
            self.flush()

        thread = threading.Thread(target=loop, daemon=True)
        thread.start()
        return thread

    def feed(self, lat, lon, acc, t):
        if not is_valid_coord(lat, lon):
            return False

        now = time.time()
        age = now - t

        if age > MAX_AGE or age < -5:
            return False

        if not acc or acc <= 0:
            acc = 10.0

        limit = FIRST_FIX_ACCURACY if self.var < 0 else MAX_ACCURACY

        if acc > limit:
            return False

        if self.var < 0:
            self._new_segment(lat, lon, acc, t)
            return True

        dt = max(0.0, t - self.t)

        if dt > GAP_BREAK:
            self._new_segment(lat, lon, acc, t)
            return True

        d_raw = distance_m(self.lat, self.lon, lat, lon)

        if d_raw / max(dt, 1.0) > MAX_SPEED:
            self.rejects += 1

            if self.rejects < 3:
                return True

            self._new_segment(lat, lon, acc, t)
            return True

        self.rejects = 0

        self.var += dt * PROCESS_NOISE ** 2
        k = self.var / (self.var + acc * acc)

        self.lat += k * (lat - self.lat)
        self.lon += k * (lon - self.lon)

        self.var = (1 - k) * self.var
        self.t = t

        self._update_pause(acc, t)

        if self.saved is not None:
            d = distance_m(
                self.saved[0],
                self.saved[1],
                self.lat,
                self.lon
            )

            if d < max(MIN_MOVE, acc * 0.5):
                return True

        self._save(self.lat, self.lon, acc, t)
        return True

    def _update_pause(self, acc, t):
        if self.move_ref is None:
            self.move_ref = (self.lat, self.lon)
            self.last_move = t
            return

        d = distance_m(
            self.move_ref[0],
            self.move_ref[1],
            self.lat,
            self.lon
        )

        if d >= max(PAUSE_MOVE, acc * 0.5):
            self.move_ref = (self.lat, self.lon)
            self.last_move = t

            if self.paused:
                self.paused = False
                self._append({"ev": "resume", "ts": t})

        elif not self.paused and t - self.last_move >= PAUSE_AFTER:
            self.paused = True
            self._append({"ev": "pause", "ts": self.last_move})

    def _new_segment(self, lat, lon, acc, t):
        self.lat = lat
        self.lon = lon
        self.var = acc * acc
        self.t = t

        self.rejects = 0
        self.move_ref = (lat, lon)
        self.last_move = t

        if self.paused:
            self.paused = False
            self._append({"ev": "resume", "ts": t})

        self.sid = int(t)
        self._save(lat, lon, acc, t)

    def _append(self, data):
        line = json.dumps(data, separators=(",", ":")) + "\n"

        with self._buffer_lock:
            self._buffer.append(line)
            should_flush = len(self._buffer) >= self._buffer_limit

        if should_flush:
            self.flush()

    def _save(self, lat, lon, acc, t):
        self.saved = (lat, lon)

        self._append({
            "lat": round(lat, 7),
            "lon": round(lon, 7),
            "acc": acc,
            "ts": t,
            "seg": self.sid,
        })


# ---------------------------------------------------------------
# Android
# ---------------------------------------------------------------

def run_android():
    from jnius import autoclass, cast, PythonJavaClass, java_method

    PythonService = autoclass("org.kivy.android.PythonService")
    Looper = autoclass("android.os.Looper")
    Context = autoclass("android.content.Context")
    SystemClock = autoclass("android.os.SystemClock")

    service = PythonService.mService

    if service is None:
        log("PythonService.mService kosong")
        set_status("Tracker gagal: service tidak tersedia")
        return

    if Looper.myLooper() is None:
        Looper.prepare()

    looper = Looper.myLooper()

    log("service hidup, mendaftarkan GPS")
    set_status("Mendaftarkan GPS...")

    pipeline = Pipeline()
    stop_event = threading.Event()
    started_at = time.time()

    state = {"mode": None, "client": None, "lm": None, "count": 0}

    # ---------- cek layanan lokasi HP ----------

    def location_enabled():
        try:
            if state["lm"] is None:
                state["lm"] = cast(
                    "android.location.LocationManager",
                    service.getSystemService(Context.LOCATION_SERVICE)
                )

            return bool(state["lm"].isLocationEnabled())

        except Exception:
            return True

    # ---------- penanganan lokasi (Fused & fallback) ----------

    def handle_location(location):

        if stop_event.is_set():
            return

        try:
            lat = location.getLatitude()
            lon = location.getLongitude()

            acc = (
                location.getAccuracy()
                if location.hasAccuracy()
                else 0.0
            )

            # umur fix dari jam monoton -> kebal jam HP salah
            age = (
                SystemClock.elapsedRealtimeNanos()
                - location.getElapsedRealtimeNanos()
            ) / 1e9

            ts = time.time() - max(0.0, age)

            provider = location.getProvider()

            pipeline.last_fix = time.time()

            ok = pipeline.feed(lat, lon, acc, ts)

            state["count"] += 1

            if ok:
                set_status(f"GPS aktif (±{acc:.0f} m, {provider})")
            else:
                set_status(
                    f"Sinyal lemah (±{acc:.0f} m), "
                    "coba di tempat terbuka"
                )

            if state["count"] <= 5 or state["count"] % 20 == 0:
                log(
                    f"fix #{state['count']} acc={acc:.0f}m "
                    f"umur={age:.1f}s {provider} diterima={ok}"
                )

        except Exception as e:
            log(f"callback error: {e!r}")

    # ---------- listener Fused ----------

    class FusedListener(PythonJavaClass):

        __javainterfaces__ = [
            "com/google/android/gms/location/LocationListener"
        ]
        __javacontext__ = "app"

        @java_method("(Landroid/location/Location;)V")
        def onLocationChanged(self, location):
            handle_location(location)

    class SuccessListener(PythonJavaClass):

        __javainterfaces__ = [
            "com/google/android/gms/tasks/OnSuccessListener"
        ]
        __javacontext__ = "app"

        @java_method("(Ljava/lang/Object;)V")
        def onSuccess(self, result):
            log("Fused terdaftar")
            set_status("Menunggu sinyal GPS...")

    class FailureListener(PythonJavaClass):

        __javainterfaces__ = [
            "com/google/android/gms/tasks/OnFailureListener"
        ]
        __javacontext__ = "app"

        @java_method("(Ljava/lang/Exception;)V")
        def onFailure(self, error):
            try:
                msg = str(error.toString())
            except Exception:
                msg = "unknown"

            log(f"Fused gagal daftar: {msg}")
            set_status(f"Gagal daftar GPS: {msg[:80]}")

    # ---------- listener fallback ----------

    class PlatformListener(PythonJavaClass):

        __javainterfaces__ = ["android/location/LocationListener"]
        __javacontext__ = "app"

        @java_method("(Landroid/location/Location;)V")
        def onLocationChanged(self, location):
            handle_location(location)

        @java_method("(Ljava/lang/String;ILandroid/os/Bundle;)V")
        def onStatusChanged(self, provider, status, extras):
            pass

        @java_method("(Ljava/lang/String;)V")
        def onProviderEnabled(self, provider):
            pass

        @java_method("(Ljava/lang/String;)V")
        def onProviderDisabled(self, provider):
            pass

    fused_listener = FusedListener()
    success = SuccessListener()
    failure = FailureListener()
    platform_listener = PlatformListener()

    # ---------- registrasi ----------

    def register_fused():
        LocationServices = autoclass(
            "com.google.android.gms.location.LocationServices"
        )
        RequestBuilder = autoclass(
            "com.google.android.gms.location.LocationRequest$Builder"
        )
        GoogleApiAvailability = autoclass(
            "com.google.android.gms.common.GoogleApiAvailability"
        )
        Priority = autoclass("com.google.android.gms.location.Priority")

        availability = (
            GoogleApiAvailability.getInstance()
            .isGooglePlayServicesAvailable(service)
        )

        if availability != 0:
            log(f"Play Services tidak tersedia: {availability}")
            return False

        request = (
            RequestBuilder(Priority.PRIORITY_HIGH_ACCURACY, INTERVAL_MS)
            .setMinUpdateIntervalMillis(MIN_INTERVAL_MS)
            .setMinUpdateDistanceMeters(float(MIN_DISTANCE_METERS))
            .setWaitForAccurateLocation(False)
            .build()
        )

        if state["client"] is None:
            state["client"] = (
                LocationServices.getFusedLocationProviderClient(service)
            )

        task = state["client"].requestLocationUpdates(
            request, fused_listener, looper
        )

        task.addOnSuccessListener(success)
        task.addOnFailureListener(failure)

        state["mode"] = "fused"
        log("Fused GPS: permintaan dikirim")
        return True

    def register_platform():
        LocationManager = autoclass("android.location.LocationManager")

        if state["lm"] is None:
            state["lm"] = cast(
                "android.location.LocationManager",
                service.getSystemService(Context.LOCATION_SERVICE)
            )

        state["lm"].requestLocationUpdates(
            LocationManager.GPS_PROVIDER,
            INTERVAL_MS,
            float(MIN_DISTANCE_METERS),
            platform_listener,
            looper
        )

        state["mode"] = "platform"
        log("LocationManager GPS jalan (fallback)")
        set_status("Menunggu sinyal GPS (mode cadangan)...")
        return True

    def unregister():
        try:
            if state["mode"] == "fused":
                state["client"].removeLocationUpdates(fused_listener)

            elif state["mode"] == "platform":
                state["lm"].removeUpdates(platform_listener)

        except Exception as e:
            log(f"unregister error: {e!r}")

        state["mode"] = None

    def register():
        try:
            if register_fused():
                return True
        except Exception as e:
            log(f"Fused error: {e!r}")

        try:
            return register_platform()
        except Exception as e:
            log(f"Platform error: {e!r}")
            set_status(f"GPS gagal: {str(e)[:80]}")
            return False

    # ---------- watchdog ----------

    def watchdog():
        while not stop_event.wait(5.0):

            if not location_enabled():
                set_status("Lokasi HP mati. Nyalakan Lokasi/GPS.")
                continue

            if not pipeline.last_fix:
                waited = int(time.time() - started_at)
                set_status(f"Menunggu sinyal GPS ({waited} dtk)...")

            last = pipeline.last_fix or started_at
            limit = (
                WATCHDOG_STALE if pipeline.last_fix
                else WATCHDOG_FIRST_FIX
            )

            if time.time() - last > limit:
                log("watchdog: tidak ada fix, daftar ulang")
                set_status("Tidak ada sinyal, mendaftar ulang GPS...")

                unregister()
                register()

                pipeline.last_fix = time.time()

    # ---------- jalan ----------

    try:
        if not register():
            log("gagal mendaftarkan GPS")
            pipeline.flush()
            return

        pipeline.start_flush_loop(stop_event)
        threading.Thread(target=watchdog, daemon=True).start()

        Looper.loop()

    except Exception:
        log("ERROR: " + traceback.format_exc())
        set_status("Tracker error, lihat log JAGJAG")

    finally:
        stop_event.set()
        unregister()
        pipeline.flush()
        log("service berhenti")


def watch_parent():
    try:
        sys.stdin.buffer.read()
    except Exception:
        pass

    os._exit(0)


def run_desktop():
    import random

    if "--watch-parent" in sys.argv:
        threading.Thread(target=watch_parent, daemon=True).start()

    print("[tracker] bukan Android, simulasi jalan kaki")

    pipe = Pipeline()
    stop_event = threading.Event()
    pipe.start_flush_loop(stop_event)

    lat, lon = -6.9175, 107.6191
    step = 0

    try:
        while True:
            step += 1
            lat += 0.000012
            lon += 0.000015 * math.sin(step / 8.0)

            if step % 60 == 30:
                print("[tracker] simulasi: berdiri diam 15 detik")

                for _ in range(15):
                    pipe.feed(
                        lat + random.gauss(0, 0.000008),
                        lon + random.gauss(0, 0.000008),
                        8.0,
                        time.time()
                    )

                    time.sleep(1)

            if step % 60 == 0:
                print("[tracker] simulasi: sinyal hilang 20 detik + pindah jauh")

                time.sleep(20)
                lat += 0.05

            pipe.feed(
                lat + random.gauss(0, 0.000008),
                lon + random.gauss(0, 0.000008),
                8.0,
                time.time()
            )

            time.sleep(1)

    except KeyboardInterrupt:
        print("[tracker] simulasi dihentikan")
    finally:
        stop_event.set()
        pipe.flush()


if __name__ == "__main__":
    try:
        import jnius  # noqa: F401
    except ImportError:
        run_desktop()
    else:
        try:
            run_android()
        except BaseException:
            log("FATAL: " + traceback.format_exc())
            set_status("Tracker crash, lihat log JAGJAG")