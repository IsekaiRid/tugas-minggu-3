import asyncio
import time

import flet as ft

from content.page.Manager.page import App
from content.service import crash_log


async def main(page: ft.Page):
    crash_log.check_previous_session()
    crash_log.append("[SESSION START] " + time.strftime("%Y-%m-%d %H:%M:%S"))
    crash_log.install_hooks()
    crash_log.install_loop_hook(asyncio.get_running_loop())

    page.on_error = lambda e: crash_log.append("[FLET] " + str(getattr(e, "data", e)))

    try:
        await App(page).start()
    except Exception:
        import traceback
        text = traceback.format_exc()
        crash_log.append("[FATAL]\n" + text)
        page.add(ft.SafeArea(ft.Column([
            ft.Text("JAGJAG gagal start.\nFoto layar ini & kirim.", weight=ft.FontWeight.BOLD),
            ft.Text(text, size=11, selectable=True),
        ], scroll=ft.ScrollMode.AUTO, expand=True), expand=True))
        page.update()


ft.run(main)
