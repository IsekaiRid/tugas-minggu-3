import json
import math
import os
import sys
import threading
import time

ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from content.util.math_location import distance_m, is_valid_coord
from content.util.paths import Paths

LIVE_FILE = Paths.TRACK

MAX_ACCURACY = 25.0
MAX_AGE = 10.0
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
MIN_DISTANCE_METERS = 2.0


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

        os.makedirs(os.path.dirname(self.live_path), exist_ok=True)

    def feed(self, lat, lon, acc, t):
        if not is_valid_coord(lat, lon):
            return False

        now = time.time()
        age = now - t

        if age > MAX_AGE or age < -5:
            return False

        if not acc or acc <= 0:
            acc = 10.0

        if acc > MAX_ACCURACY:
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
        line = json.dumps(data) + "\n"

        with open(self.live_path, "ab") as f:
            f.write(line.encode("utf-8"))

    def _save(self, lat, lon, acc, t):
        self.saved = (lat, lon)

        self._append({
            "lat": round(lat, 7),
            "lon": round(lon, 7),
            "acc": acc,
            "ts": t,
            "seg": self.sid,
        })


def run_android():
    from jnius import autoclass, cast, PythonJavaClass, java_method

    PythonService = autoclass("org.kivy.android.PythonService")
    Looper = autoclass("android.os.Looper")
    Context = autoclass("android.content.Context")

    service = PythonService.mService

    if service is None:
        print("[tracker] PythonService unavailable")
        return

    if Looper.myLooper() is None:
        Looper.prepare()

    looper = Looper.myLooper()

    pipeline = Pipeline()
    stop_event = threading.Event()
    started_at = time.time()

    state = {"mode": None, "client": None, "lm": None}

    # ---------- penanganan lokasi (dipakai Fused & fallback) ----------

    def handle_location(location):

        if stop_event.is_set():
            return

        try:
            lat = location.getLatitude()
            lon = location.getLongitude()

            accuracy = (
                location.getAccuracy()
                if location.hasAccuracy()
                else 0.0
            )

            timestamp = location.getTime() / 1000.0

            pipeline.last_fix = time.time()
            pipeline.feed(lat, lon, accuracy, timestamp)

        except Exception as e:
            print("[tracker] Location callback error:", repr(e))

    # ---------- listener Fused (Google Play Services) ----------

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
            print("[tracker] Fused Location registered")

    class FailureListener(PythonJavaClass):

        __javainterfaces__ = [
            "com/google/android/gms/tasks/OnFailureListener"
        ]
        __javacontext__ = "app"

        @java_method("(Ljava/lang/Exception;)V")
        def onFailure(self, error):
            print("[tracker] Fused registration failed:", error)

    # ---------- listener fallback (android.location) ----------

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
            print("[tracker] Play Services unavailable:", availability)
            return False

        request = (
            RequestBuilder(Priority.PRIORITY_HIGH_ACCURACY, INTERVAL_MS)
            .setMinUpdateIntervalMillis(MIN_INTERVAL_MS)
            .setMinUpdateDistanceMeters(MIN_DISTANCE_METERS)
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
        print("[tracker] Fused GPS running")
        return True

    def register_platform():
        LocationManager = autoclass("android.location.LocationManager")

        lm = cast(
            "android.location.LocationManager",
            service.getSystemService(Context.LOCATION_SERVICE)
        )

        state["lm"] = lm

        # 5 argumen: (String, long, float, LocationListener, Looper)
        lm.requestLocationUpdates(
            LocationManager.GPS_PROVIDER,
            INTERVAL_MS,
            float(MIN_DISTANCE_METERS),
            platform_listener,
            looper
        )

        state["mode"] = "platform"
        print("[tracker] LocationManager GPS running (fallback)")
        return True

    def unregister():
        try:
            if state["mode"] == "fused":
                state["client"].removeLocationUpdates(fused_listener)

            elif state["mode"] == "platform":
                state["lm"].removeUpdates(platform_listener)

        except Exception as e:
            print("[tracker] Remove location error:", repr(e))

        state["mode"] = None

    def register():
        try:
            if register_fused():
                return True
        except Exception as e:
            print("[tracker] Fused error:", repr(e))

        try:
            return register_platform()
        except Exception as e:
            print("[tracker] Platform error:", repr(e))
            return False

    # ---------- watchdog ----------

    def watchdog():
        while not stop_event.wait(5.0):

            last = pipeline.last_fix or started_at
            limit = WATCHDOG_STALE if pipeline.last_fix else WATCHDOG_FIRST_FIX

            if time.time() - last > limit:
                print("[tracker] watchdog: tidak ada fix, daftar ulang GPS")

                unregister()
                register()

                pipeline.last_fix = time.time()

    # ---------- jalan ----------

    try:
        if not register():
            print("[tracker] Gagal mendaftarkan GPS")
            return

        threading.Thread(target=watchdog, daemon=True).start()

        Looper.loop()

    except Exception as e:
        print("[tracker] Android tracker error:", repr(e))

    finally:
        stop_event.set()
        unregister()
        print("[tracker] Service stopped")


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

    lat, lon = -6.9175, 107.6191
    step = 0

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


if __name__ == "__main__":
    try:
        import jnius
    except ImportError:
        run_desktop()
    else:
        run_android()