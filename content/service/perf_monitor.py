import faulthandler
import functools
import importlib
import os
import threading
import time

from kivy.clock import Clock

try:
    _TICKS = os.sysconf("SC_CLK_TCK")
    _PAGE = os.sysconf("SC_PAGE_SIZE")
except Exception:
    _TICKS = 100
    _PAGE = 4096


def _cpu_ticks():
    try:
        with open("/proc/self/stat", encoding="utf-8") as f:
            parts = f.read().rsplit(")", 1)[1].split()
        return int(parts[11]) + int(parts[12])  # utime + stime
    except Exception:
        return 0


def _rss_mb():
    try:
        with open("/proc/self/statm", encoding="utf-8") as f:
            return int(f.read().split()[1]) * _PAGE / 1048576
    except Exception:
        try:
            psutil = importlib.import_module("psutil")
            return psutil.Process().memory_info().rss / 1048576
        except Exception:
            return 0.0


def _threads():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("Threads:"):
                    return int(line.split()[1])
    except Exception:
        pass
    return -1


def timed(limit_ms=8):
    """Decorator sementara: cetak [SLOW] kalau fungsi lebih lama dari limit_ms."""

    def deco(fn):
        @functools.wraps(fn)
        def wrap(*a, **k):
            t = time.perf_counter()
            try:
                return fn(*a, **k)
            finally:
                ms = (time.perf_counter() - t) * 1000
                if ms > limit_ms:
                    print(f"[SLOW] {fn.__qualname__} {ms:.1f}ms")

        return wrap

    return deco


class PerfMonitor:
    INTERVAL = 5      # detik antar laporan
    CPU_WARN = 60     # % dari 1 core
    RAM_WARN = 350    # MB
    JANK_MS = 150     # frame > 150 ms dianggap macet
    STALL_S = 3       # main thread diam > 3 dtk -> dump stack

    def __init__(self, log, fault_stream=None):
        self.log = log
        self.fault_stream = fault_stream

        self._t0 = time.monotonic()
        self._c0 = _cpu_ticks()
        self._cpu_supported = bool(os.path.exists("/proc/self/stat"))
        self._max_dt = 0.0
        self._jank = 0
        self._beat = time.monotonic()

        self._running = False
        self._suspended = False
        self._ev = None
        self._frame_ev = None

    def start(self):
        if self._running:
            return

        self._running = True
        self._frame_ev = Clock.schedule_interval(self._frame, 0)
        self._ev = Clock.schedule_interval(self._report, self.INTERVAL)

        threading.Thread(target=self._watchdog, daemon=True).start()

    def stop(self):
        self._running = False

        for ev in (self._frame_ev, self._ev):
            if ev:
                ev.cancel()

    def pause(self):
        """Dipanggil saat app ke background (frame berhenti itu normal)."""
        self._suspended = True

    def resume(self):
        self._beat = time.monotonic()
        self._t0 = time.monotonic()
        try:
            self._c0 = _cpu_ticks()
        except Exception:
            pass
        self._suspended = False

    def _frame(self, dt):
        self._beat = time.monotonic()

        if dt > self._max_dt:
            self._max_dt = dt

        if dt * 1000 > self.JANK_MS:
            self._jank += 1

    def _report(self, dt):
        if self._suspended:
            return

        try:
            now = time.monotonic()
            c = _cpu_ticks()

            if self._cpu_supported:
                cpu = (c - self._c0) / _TICKS / max(now - self._t0, 1e-6) * 100
                cpu_text = f"cpu={cpu:.0f}%"
            else:
                cpu = 0.0
                cpu_text = "cpu=n/a"

            self._t0, self._c0 = now, c

            ram = _rss_mb()

            line = (
                f"[PERF] {cpu_text} ram={ram:.0f}MB threads={_threads()} "
                f"maxframe={self._max_dt * 1000:.0f}ms jank={self._jank} "
                f"fps={Clock.get_fps():.0f}"
            )

            self._max_dt = 0.0
            self._jank = 0

            if cpu > self.CPU_WARN or ram > self.RAM_WARN:
                self.log("[PERF-WARN] " + line)
            else:
                print(line)

        except Exception as e:
            print("[PERF] report error:", repr(e))

    def _watchdog(self):
        """Kalau main thread macet (loop/blocking), dump stack semua thread."""
        dumped = False

        while self._running:
            time.sleep(1)

            if self._suspended:
                dumped = False
                continue

            stale = time.monotonic() - self._beat

            if stale > self.STALL_S and not dumped:
                dumped = True
                self.log(f"[STALL] main thread diam {stale:.1f}s, stack dump:")

                try:
                    if self.fault_stream is not None:
                        faulthandler.dump_traceback(
                            file=self.fault_stream,
                            all_threads=True,
                        )
                except Exception:
                    pass

            elif stale < 1:
                dumped = False