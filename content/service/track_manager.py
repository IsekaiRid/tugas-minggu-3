
import atexit
import subprocess
import sys

from kivy.clock import Clock
from kivy.utils import platform

from content.util.paths import Paths


PERMS = (
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
)


class TrackManager:

    _proc = None

    @staticmethod
    def _service():
        from android import mActivity
        from jnius import autoclass

        name = mActivity.getPackageName() + ".ServiceTracker"
        return mActivity, autoclass(name)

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

        from android.permissions import request_permissions

        def done(perms, grants):
            granted = TrackManager.has_permission()
            Clock.schedule_once(
                lambda dt: callback(granted), 0
            )

        request_permissions(list(PERMS), done)

    @staticmethod
    def gps_enabled():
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

            return bool(
                manager.isProviderEnabled(
                    LocationManager.GPS_PROVIDER
                )
            )

        except Exception as e:
            print("[TrackManager] GPS check error:", repr(e))
            return True

    @staticmethod
    def start():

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

            print("[TrackManager] Fused tracker started")
            return True

        except Exception as e:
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
