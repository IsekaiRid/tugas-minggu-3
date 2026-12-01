import os
import sys
import atexit
import threading
import traceback
import time
import faulthandler

# Batasi FPS: harus sebelum kivy.core.window / widget di-import.
from kivy.config import Config

Config.set("graphics", "maxfps", "30")   # coba 20-30

# Set False kalau sudah selesai debugging performa
PERF_DEBUG = True

_FAULT_STREAM = None   # harus tetap terbuka selama app hidup
_CLEAN_EXIT = False


def _crash_file():
    try:
        from content.service import crash_log
        for name in ("LOG_FILE", "LOG_PATH", "CRASH_FILE", "PATH", "path"):
            p = getattr(crash_log, name, None)
            if isinstance(p, str) and p:
                return p
    except Exception:
        pass

    base = os.environ.get("ANDROID_PRIVATE") or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "crash.log")


def _save_crash(text):
    try:
        print(text)
    except Exception:
        pass

    try:
        from content.service import crash_log
        crash_log.append(text)
        return
    except Exception:
        pass

    try:
        with open(_crash_file(), "a", encoding="utf-8") as f:
            f.write(text + "\n\n")
    except Exception:
        pass


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------- faulthandler -> masuk ke file crash log yang sama ----------
def _enable_faulthandler():
    global _FAULT_STREAM
    try:
        _FAULT_STREAM = open(_crash_file(), "a", encoding="utf-8", buffering=1)
        _FAULT_STREAM.write("\n[NATIVE-FAULT-HANDLER AKTIF] " + _stamp() + "\n")
        _FAULT_STREAM.flush()
        faulthandler.enable(file=_FAULT_STREAM, all_threads=True)
    except Exception:
        _save_crash("[FAULTHANDLER GAGAL]\n" + traceback.format_exc())


# ---------- deteksi sesi sebelumnya mati diam-diam (OOM / dibunuh OS) ----------
def _check_previous_session():
    try:
        path = _crash_file()
        if not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 20000))
            tail = f.read()

        last_start = tail.rfind("[SESSION START]")
        if last_start == -1:
            return

        after = tail[last_start:]
        ended = any(m in after for m in (
            "[CLEAN EXIT]", "[ATEXIT]", "[MAIN]", "[THREAD]", "[SYSEXIT]",
            "Fatal Python error", "Traceback",
        ))
        if not ended:
            _save_crash(
                "[WARNING] Sesi sebelumnya BERAKHIR TANPA JEJAK. "
                "Kemungkinan: dibunuh OS (OOM/LMK/battery optimization) atau native crash."
            )
    except Exception:
        pass


# ---------- hook global ----------
def _main_hook(exc_type, exc_value, exc_tb):
    text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    _save_crash("[MAIN] " + _stamp() + "\n" + text)


def _thread_hook(args):
    text = "".join(
        traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
    )
    _save_crash("[THREAD] " + _stamp() + "\n" + text)


def _atexit_hook():
    if not _CLEAN_EXIT:
        _save_crash("[ATEXIT] " + _stamp() + " proses keluar lewat jalur Python (tanpa on_stop)")


def _install_hooks():
    sys.excepthook = _main_hook
    threading.excepthook = _thread_hook
    atexit.register(_atexit_hook)

    # Exception yang ditelan event loop Kivy
    try:
        from kivy.base import ExceptionHandler, ExceptionManager

        class _KivyHandler(ExceptionHandler):
            def handle_exception(self, inst):
                text = "".join(
                    traceback.format_exception(type(inst), inst, inst.__traceback__)
                )
                _save_crash("[KIVY] " + _stamp() + "\n" + text)
                return ExceptionManager.RAISE

        ExceptionManager.add_handler(_KivyHandler())
    except Exception:
        _save_crash("[KIVY HANDLER GAGAL]\n" + traceback.format_exc())


def _show_crash(text):
    from kivy.app import App
    from kivy.core.window import Window
    from kivy.uix.label import Label
    from kivy.uix.scrollview import ScrollView

    class CrashApp(App):
        def build(self):
            Window.clearcolor = (0.08, 0.08, 0.08, 1)
            label = Label(
                text="JAGJAG gagal start.\nFoto layar ini & kirim.\n\n" + text,
                font_size="12sp",
                size_hint_y=None,
                halign="left",
                valign="top",
                color=(1, 1, 1, 1),
            )
            label.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
            label.bind(texture_size=lambda w, v: setattr(w, "height", v[1]))
            view = ScrollView()
            view.add_widget(label)
            return view

    CrashApp().run()


def _start():
    import content.config.config

    from kivy.clock import Clock
    from kivy.core.window import Window
    from kivy.utils import platform
    from kivymd.app import MDApp

    from content.page.Manager.page import Manager

    class MainApp(MDApp):

        def __init__(self, **kwargs):
            super().__init__(**kwargs)

            self.location_permission_granted = False
            self.fine_location_granted = False
            self.notification_permission_granted = False

            self.perf = None

        def build(self):
            self.theme_cls.theme_style = "Light"
            return Manager()

        def on_start(self):
            _save_crash("[APP] on_start " + _stamp())

            if PERF_DEBUG:
                try:
                    from content.service.perf_monitor import PerfMonitor

                    self.perf = PerfMonitor(_save_crash, _FAULT_STREAM)
                    self.perf.start()
                except Exception:
                    _save_crash("[PERF START ERROR]\n" + traceback.format_exc())

            if platform != "android":
                Clock.schedule_once(
                    lambda dt: Clock.schedule_once(
                        lambda dt: Window.show(), 0
                    ),
                    0
                )
                return

            Clock.schedule_once(self.ask_permissions, 1)

        def ask_permissions(self, dt=None):
            if platform != "android":
                return

            try:
                from android.permissions import request_permissions
                from jnius import autoclass

                BuildVersion = autoclass("android.os.Build$VERSION")
                sdk_version = BuildVersion.SDK_INT

                permissions = [
                    "android.permission.ACCESS_FINE_LOCATION",
                    "android.permission.ACCESS_COARSE_LOCATION",
                ]

                if sdk_version >= 33:
                    permissions.append("android.permission.POST_NOTIFICATIONS")

                request_permissions(permissions, self.on_permissions_result)

            except Exception:
                _save_crash("[PERMISSION ERROR]\n" + traceback.format_exc())

        def on_permissions_result(self, permissions, grants):
            try:
                results = dict(zip(permissions, grants))

                fine = results.get("android.permission.ACCESS_FINE_LOCATION", False)
                coarse = results.get("android.permission.ACCESS_COARSE_LOCATION", False)
                notification = results.get("android.permission.POST_NOTIFICATIONS", True)

                self.fine_location_granted = bool(fine)
                self.location_permission_granted = bool(fine or coarse)
                self.notification_permission_granted = bool(notification)

                print("[PERMISSION] Fine location:", self.fine_location_granted)
                print("[PERMISSION] Coarse location:", bool(coarse))
                print("[PERMISSION] Location granted:", self.location_permission_granted)
                print("[PERMISSION] Notification:", self.notification_permission_granted)

                if not self.location_permission_granted:
                    _save_crash("[WARNING] Izin lokasi belum diberikan.")

                if not self.fine_location_granted:
                    _save_crash("[WARNING] GPS presisi belum diberikan.")
            except Exception:
                _save_crash("[PERMISSION CALLBACK ERROR]\n" + traceback.format_exc())

        def _record_screen(self):
            try:
                # sesuaikan nama screen kalau berbeda
                return self.root.ids.screen_manager.get_screen("Record")
            except Exception:
                return None

        def on_pause(self):
            _save_crash("[APP] on_pause " + _stamp())

            if self.perf:
                self.perf.pause()

            rec = self._record_screen()
            if rec is not None:
                try:
                    rec.suspend_ui()
                except Exception:
                    _save_crash("[SUSPEND ERROR]\n" + traceback.format_exc())

            return True

        def on_resume(self):
            _save_crash("[APP] on_resume " + _stamp())

            if self.perf:
                self.perf.resume()

            rec = self._record_screen()
            if rec is not None:
                try:
                    rec.resume_ui()
                except Exception:
                    _save_crash("[RESUME ERROR]\n" + traceback.format_exc())

        def on_stop(self):
            global _CLEAN_EXIT
            _CLEAN_EXIT = True

            if self.perf:
                self.perf.stop()

            _save_crash("[CLEAN EXIT] " + _stamp())

    MainApp().run()


# ---------- entry point ----------
_enable_faulthandler()
_check_previous_session()
_save_crash("[SESSION START] " + _stamp())
_install_hooks()

try:
    _start()
except SystemExit as e:
    _save_crash("[SYSEXIT] " + _stamp() + " code=" + repr(e.code))
    raise
except BaseException:
    _crash_text = traceback.format_exc()
    _save_crash("[FATAL] " + _stamp() + "\n" + _crash_text)
    try:
        _show_crash(_crash_text)
    except BaseException:
        _save_crash(_crash_text + "\n\n[Layar error juga gagal]\n" + traceback.format_exc())
        raise