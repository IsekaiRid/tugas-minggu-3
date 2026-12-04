"""Log crash sederhana (file teks). Salin/kirim dilakukan di layer UI."""
import re
import time

from content.config.paths import Paths

MAX_CHARS = 200000
MAX_SHARE_CHARS = 100000


def file_path() -> str:
    return Paths.database(Paths.CRASH)


def read() -> str:
    try:
        with open(file_path(), encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def append(text) -> None:
    entry = "===== {} =====\n{}\n\n".format(
        time.strftime("%Y-%m-%d %H:%M:%S"), str(text).rstrip()
    )
    data = (read() + entry)[-MAX_CHARS:]

    if not data.startswith("===== "):
        cut = data.find("\n===== ")
        data = data[cut + 1:] if cut != -1 else entry

    try:
        with open(file_path(), "w", encoding="utf-8") as f:
            f.write(data)
    except Exception:
        pass


def read_entries() -> list:
    parts = re.split(r"(?m)^(?=[=]{5} )", read())
    return [p.strip("\n") for p in parts if p.strip()]


def clear() -> None:
    try:
        import os
        os.remove(file_path())
    except Exception:
        pass


# ---------------------------------------------------------------------
# Deteksi sesi sebelumnya yang mati diam-diam (dibunuh OS / OOM / native crash)
# ---------------------------------------------------------------------

END_MARKERS = ("[CLEAN EXIT]", "[MAIN]", "[THREAD]", "[ASYNC]", "[FLET]", "[SYSEXIT]", "Traceback")


def check_previous_session() -> None:
    tail = read()[-20000:]
    start = tail.rfind("[SESSION START]")
    if start == -1:
        return
    if not any(m in tail[start:] for m in END_MARKERS):
        append(
            "[WARNING] Sesi sebelumnya BERAKHIR TANPA JEJAK. Kemungkinan: dibunuh OS "
            "(OOM/battery optimization) atau native crash."
        )


def install_hooks() -> None:
    import sys
    import threading
    import traceback

    def main_hook(t, v, tb):
        append("[MAIN]\n" + "".join(traceback.format_exception(t, v, tb)))

    def thread_hook(args):
        append("[THREAD]\n" + "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    sys.excepthook = main_hook
    threading.excepthook = thread_hook


def install_loop_hook(loop) -> None:
    def handler(_loop, context):
        exc = context.get("exception")
        text = context.get("message", "")
        if exc:
            import traceback
            text += "\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        append("[ASYNC]\n" + text)

    loop.set_exception_handler(handler)
