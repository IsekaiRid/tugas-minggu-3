from datetime import date, datetime

import flet as ft

from content._components.ui import (
    ACCENT, BG, CARD, DIVIDER, ERROR, ICON_BG, MUTED, ORANGE, SOFT, SOFT_ORANGE,
    SURFACE, TEXT, button, card, icon_badge, number_filter, outlined_field, txt,
)
from content.service import crash_log
from content.service.profile_manager import Profiles
from content.util.math_body_health import BodyMath

MIN_BERAT, MAX_BERAT = 1, 500
MIN_TINGGI, MAX_TINGGI = 30, 272
MIN_TAHUN = 1900
CRASH_MAX_ENTRIES = 30
CRASH_MAX_LINES = 400


def _fmt(value):
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def valid_date(text):
    try:
        parsed = datetime.strptime(text, "%d/%m/%Y").date()
    except ValueError:
        return False
    return MIN_TAHUN <= parsed.year and parsed <= date.today()


def to_float(value, low, high):
    try:
        number = float(value.replace(",", "."))
    except ValueError:
        return None
    return number if low <= number <= high else None


class ProfilePage:
    def __init__(self, ctx):
        self.ctx = ctx
        self._crash_entries = []

        self.nama = txt("NAMA", size=22, weight=ft.FontWeight.W_500, max_lines=1)
        self.berat = txt("BB: -", size=16, weight=ft.FontWeight.W_500, max_lines=1)
        self.tinggi = txt("TB: -", size=16, weight=ft.FontWeight.W_500, max_lines=1)
        self.imt = txt("-", size=44, align=ft.TextAlign.CENTER)
        self.kategori = txt("STATUS: -", size=12, color="#FFFFFF",
                            weight=ft.FontWeight.BOLD, align=ft.TextAlign.CENTER)
        self.tanggal_lahir = txt("Tanggal lahir: -")
        self.umur = txt("Umur: -")

        header = ft.Container(
            padding=ft.Padding.only(left=24, right=20, top=16, bottom=16),
            border=ft.Border.only(bottom=ft.BorderSide(1, DIVIDER)),
            content=ft.Row([
                icon_badge(ft.Icons.PERSON, size=76, icon_size=42, bg=CARD, radius=24),
                ft.Column([
                    txt("PLAYER PROFILE", size=11, color=ACCENT, weight=ft.FontWeight.BOLD),
                    self.nama,
                    txt("Your personal character status", size=12, color=MUTED, max_lines=1),
                ], spacing=3, expand=True),
                ft.IconButton(ft.Icons.SETTINGS_OUTLINED, icon_color=ACCENT,
                              on_click=self._open_settings),
            ], spacing=16),
        )

        def stat(icon, caption, value_ctrl):
            return card(ft.Column([
                icon_badge(icon, size=40, icon_size=23),
                txt(caption, size=11, color=MUTED),
                value_ctrl,
                txt("Body attribute", size=12, color=SOFT),
            ], spacing=10), padding=16, radius=20, expand=True)

        health = card(ft.Column([
            ft.Row([ft.Icon(ft.Icons.MONITOR_HEART, size=22, color=ACCENT),
                    txt("HEALTH STATUS", size=12, weight=ft.FontWeight.BOLD),
                    ft.Icon(ft.Icons.AUTO_AWESOME, size=18, color=SOFT_ORANGE)], spacing=10),
            txt("Body Mass Index", color=MUTED, align=ft.TextAlign.CENTER),
            ft.Container(content=self.imt, padding=ft.Padding.symmetric(vertical=12),
                         alignment=ft.Alignment.CENTER),
            ft.Container(content=self.kategori, bgcolor=SOFT_ORANGE, border_radius=12,
                         padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                         alignment=ft.Alignment.CENTER),
            ft.Divider(color=DIVIDER),
            ft.Row([ft.Icon(ft.Icons.CAKE_OUTLINED, size=20, color=ACCENT), self.tanggal_lahir], spacing=10),
            ft.Row([ft.Icon(ft.Icons.CALENDAR_MONTH, size=20, color=ACCENT), self.umur], spacing=10),
        ], spacing=10, horizontal_alignment=ft.CrossAxisAlignment.STRETCH))

        body = ft.Container(
            padding=ft.Padding.only(left=20, right=20, top=20, bottom=24),
            content=ft.Column([
                ft.Row([txt("CHARACTER ATTRIBUTES", size=12, color=ACCENT, weight=ft.FontWeight.BOLD),
                        ft.Icon(ft.Icons.AUTO_AWESOME, size=18, color=SOFT_ORANGE)], spacing=8),
                ft.Row([stat(ft.Icons.MONITOR_WEIGHT_OUTLINED, "WEIGHT", self.berat),
                        stat(ft.Icons.HEIGHT, "HEIGHT", self.tinggi)], spacing=12),
                health,
            ], spacing=18),
        )

        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Column([header, ft.Column([body], scroll=ft.ScrollMode.AUTO, expand=True)],
                              spacing=0, expand=True),
        )

    async def on_enter(self):
        self.load_profile()

    async def on_leave(self):
        pass

    # ---------------- tampilan profil ----------------

    def load_profile(self):
        data = Profiles.Read() or {}
        nama = data.get("nama", "")
        tgl = data.get("tanggal_lahir", "")
        berat = data.get("berat_badan", 0)
        tinggi = data.get("tinggi_badan", 0)

        self.nama.value = nama or "-"
        self.tanggal_lahir.value = f"Tanggal lahir: {tgl or '-'}"
        self.berat.value = f"BB: {_fmt(berat)} kg"
        self.tinggi.value = f"TB: {_fmt(tinggi)} cm"

        try:
            health = BodyMath.GetBodyHealth(tgl, berat, tinggi)
        except Exception as e:
            print("[profile] health error:", repr(e))
            health = {"umur": None, "imt": None, "kategori": "-"}

        umur, imt = health.get("umur"), health.get("imt")
        self.umur.value = f"Umur: {umur} tahun" if umur is not None else "Umur: Tidak diketahui"
        self.imt.value = str(imt if imt is not None else "-")
        self.kategori.value = f"Status: {health.get('kategori', '-')}"
        self.view.update()

    # ---------------- pengaturan ----------------

    def _open_settings(self, e):
        page = self.ctx.page
        try:
            jumlah = len(crash_log.read_entries())
        except Exception:
            jumlah = 0

        def go(fn):
            def handler(e):
                page.pop_dialog()
                fn()
            return handler

        def menu_button(label, icon, on_click):
            return ft.FilledTonalButton(
                label,
                icon=icon,
                on_click=on_click,
                height=48,
                style=ft.ButtonStyle(
                    shape=ft.RoundedRectangleBorder(radius=14),
                ),
            )

        page.show_dialog(ft.AlertDialog(
            bgcolor=SURFACE,
            title=ft.Text("Pengaturan"),
            content=ft.Column(
                [
                    menu_button("Edit user", ft.Icons.EDIT_OUTLINED, go(self._open_edit)),
                    menu_button(
                        f"Crash log ({jumlah})" if jumlah else "Crash log",
                        ft.Icons.BUG_REPORT_OUTLINED,
                        go(self._open_crash),
                    ),
                ],
                tight=True,
                spacing=10,
                width=300,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            actions=[ft.TextButton("Tutup", on_click=lambda e: page.pop_dialog())],
        ))

    # ---------------- crash log ----------------

    def _crash_text(self):
        return "\n\n".join(reversed(self._crash_entries))

    def _open_crash(self):
        page = self.ctx.page
        try:
            self._crash_entries = list(crash_log.read_entries())
        except Exception:
            self._crash_entries = []

        shown = "\n\n".join(reversed(self._crash_entries[-CRASH_MAX_ENTRIES:])) \
            or "Belum ada error yang tercatat."
        lines = shown.splitlines()
        if len(lines) > CRASH_MAX_LINES:
            lines = lines[:CRASH_MAX_LINES] + ["... (dipotong, gunakan Salin/Kirim untuk log lengkap)"]

        title = ft.Text(f"Crash log ({len(self._crash_entries)})")

        def set_title(extra=""):
            base = f"Crash log ({len(self._crash_entries)})"
            title.value = f"{base} · {extra}" if extra else base
            title.update()

        async def copy(e):
            text = self._crash_text()
            if not text:
                return set_title("kosong")
            try:
                await self.ctx.clipboard.set(text)
                set_title("tersalin")
            except Exception:
                set_title("gagal menyalin")

        async def share(e):
            text = self._crash_text()
            if not text:
                return set_title("kosong")
            try:
                await self.ctx.share.share_text(text[-crash_log.MAX_SHARE_CHARS:],
                                                title="Crash log JAGJAG")
                set_title()
            except Exception:
                set_title("gagal mengirim")

        def clear(e):
            crash_log.clear()
            page.pop_dialog()
            self._open_crash()

        page.show_dialog(ft.AlertDialog(
            bgcolor=SURFACE, title=title, scrollable=False,
            content=ft.Container(
                width=320, height=300,
                content=ft.Column([ft.Text("\n".join(lines), size=11, selectable=True,
                                           font_family="monospace")],
                                  scroll=ft.ScrollMode.AUTO),
            ),
            actions=[ft.TextButton("Hapus", on_click=clear),
                     ft.TextButton("Salin", on_click=copy),
                     ft.TextButton("Kirim", on_click=share),
                     ft.TextButton("Tutup", on_click=lambda e: page.pop_dialog())],
        ))

    # ---------------- edit profil ----------------

    def _open_edit(self):
        page = self.ctx.page
        data = Profiles.Read() or {}
        berat = data.get("berat_badan") or ""
        tinggi = data.get("tinggi_badan") or ""

        f_nama = outlined_field("Nama", data.get("nama", ""))
        f_tgl = outlined_field("Tanggal lahir (dd/mm/yyyy)", data.get("tanggal_lahir", ""),
                               helper="Format dd/mm/yyyy, tidak boleh di masa depan")
        f_berat = outlined_field("Berat badan (kg)", _fmt(berat) if berat != "" else "",
                                 helper=f"Isi angka {MIN_BERAT}-{MAX_BERAT}",
                                 keyboard_type=ft.KeyboardType.NUMBER, input_filter=number_filter())
        f_tinggi = outlined_field("Tinggi badan (cm)", _fmt(tinggi) if tinggi != "" else "",
                                  helper=f"Isi angka {MIN_TINGGI}-{MAX_TINGGI}",
                                  keyboard_type=ft.KeyboardType.NUMBER, input_filter=number_filter())

        def save(e):
            nama = f_nama.value.strip()
            tgl = f_tgl.value.strip()
            b = to_float(f_berat.value, MIN_BERAT, MAX_BERAT)
            t = to_float(f_tinggi.value, MIN_TINGGI, MAX_TINGGI)

            f_nama.error = None if nama else "Nama wajib diisi"
            f_tgl.error = None if valid_date(tgl) else "Tanggal tidak valid"
            f_berat.error = None if b is not None else "Berat tidak valid"
            f_tinggi.error = None if t is not None else "Tinggi tidak valid"
            for f in (f_nama, f_tgl, f_berat, f_tinggi):
                f.update()
            if not (nama and valid_date(tgl) and b is not None and t is not None):
                return

            try:
                Profiles.Update(nama=nama, tanggal_lahir=tgl, berat_badan=b, tinggi_badan=t)
            except Exception as ex:
                print("[profile] update error:", repr(ex))
                f_nama.error = "Gagal menyimpan"
                f_nama.update()
                return
            page.pop_dialog()
            self.load_profile()

        page.show_dialog(ft.AlertDialog(
            modal=True, scrollable=True, bgcolor=SURFACE, title=ft.Text("Edit Profil"),
            content=ft.Column([f_nama, f_tgl, f_berat, f_tinggi], tight=True, spacing=14, width=320),
            actions=[ft.TextButton("Batal", on_click=lambda e: page.pop_dialog()),
                     ft.TextButton("Simpan", on_click=save)],
        ))
