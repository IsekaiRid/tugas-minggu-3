import atexit
import os
import subprocess
import sys

from kivy.clock import Clock
from kivy.utils import platform

from content.util.paths import Paths


PERMS = (
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
)

NOTIF_PERM = "android.permission.POST_NOTIFICATIONS"


def _sdk_int():
    try:
        from jnius import autoclass
        return autoclass("android.os.Build$VERSION").SDK_INT
    except Exception:
        return 0


class TrackManager:

    _proc = None

    # --------------------------------------------------
    # Service Android
    # --------------------------------------------------

    @staticmethod
    def _service():
        from android import mActivity
        from jnius import autoclass

        name = mActivity.getPackageName() + ".ServiceTracker"
        return mActivity, autoclass(name)

    # --------------------------------------------------
    # Izin & status lokasi
    # --------------------------------------------------

    @staticmethod
    def has_permission():
        if platform != "android":
            return True

        try:
            from android.permissions import check_permission

            return any(check_permission(p) for p in PERMS)

        except Exception as e:
            print("[TrackManager] Permission error:", repr(e))
            return False

    @staticmethod
    def ask_permission(callback):
        if platform != "android":
            callback(True)
            return

        try:
            from android.permissions import request_permissions

            wanted = list(PERMS)

            # Android 13+ (termasuk 17): notifikasi foreground service
            if _sdk_int() >= 33:
                wanted.append(NOTIF_PERM)

            def done(perms, grants):
                granted = TrackManager.has_permission()
                Clock.schedule_once(
                    lambda dt: callback(granted), 0
                )

            request_permissions(wanted, done)

        except Exception as e:
            print("[TrackManager] Ask permission error:", repr(e))
            Clock.schedule_once(lambda dt: callback(False), 0)

    @staticmethod
    def gps_enabled():
        """True kalau layanan lokasi HP menyala (mode apa pun)."""
        if platform != "android":
            return True

        try:
            from android import mActivity
            from jnius import autoclass, cast

            Context = autoclass("android.content.Context")
            LocationManager = autoclass(
                "android.location.LocationManager"
            )

            manager = cast(
                "android.location.LocationManager",
                mActivity.getSystemService(
                    Context.LOCATION_SERVICE
                )
            )

            if _sdk_int() >= 28:
                return bool(manager.isLocationEnabled())

            return bool(
                manager.isProviderEnabled(
                    LocationManager.GPS_PROVIDER
                )
                or manager.isProviderEnabled(
                    LocationManager.NETWORK_PROVIDER
                )
            )

        except Exception as e:
            print("[TrackManager] GPS check error:", repr(e))
            return True

    # --------------------------------------------------
    # Status dari tracker (file kecil yang ditulis service)
    # --------------------------------------------------

    @staticmethod
    def _status_path():
        return os.path.join(
            os.path.dirname(Paths.database(Paths.TRACK)),
            "tracker_status.txt"
        )

    @staticmethod
    def clear_status():
        try:
            os.remove(TrackManager._status_path())
        except OSError:
            pass

    @staticmethod
    def read_status(since=0.0):
        """Teks status dari tracker, atau '' kalau belum ada/basi."""
        try:
            with open(
                TrackManager._status_path(),
                encoding="utf-8"
            ) as f:
                raw = f.read()

            ts, _, text = raw.partition("|")

            if float(ts) < since - 1:
                return ""

            return text

        except (OSError, ValueError):
            return ""

    # --------------------------------------------------
    # Start / Stop
    # --------------------------------------------------

    @staticmethod
    def start():

        TrackManager.clear_status()

        if platform != "android":

            if TrackManager._proc:
                if TrackManager._proc.poll() is None:
                    return True

            try:
                TrackManager._proc = subprocess.Popen(
                    [
                        sys.executable,
                        Paths.file("service", "tracker.py"),
                        "--watch-parent",
                    ],
                    stdin=subprocess.PIPE,
                )

                atexit.register(TrackManager.stop)
                return True

            except Exception as e:
                print("[TrackManager] Start error:", repr(e))
                return False

        if not TrackManager.has_permission():
            print("[TrackManager] Location permission denied")
            return False

        try:
            activity, service = TrackManager._service()
            service.start(activity, "")

            print("[TrackManager] Tracker started")
            return True

        except Exception as e:
            # Android 14+: SecurityException kalau foregroundServiceType
            # location belum ada di manifest
            print("[TrackManager] Service start error:", repr(e))
            return False

    @staticmethod
    def stop():

        if platform != "android":

            proc = TrackManager._proc

            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()

            TrackManager._proc = None
            return

        try:
            activity, service = TrackManager._service()
            service.stop(activity)

            print("[TrackManager] Tracker stopped")

        except Exception as e:
            print("[TrackManager] Stop error:", repr(e))