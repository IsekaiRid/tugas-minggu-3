import asyncio
import logging
from datetime import date, datetime

import flet as ft

from content._components.ui import (
    ACCENT, CARD, MUTED, ORANGE, TEXT,
    button, number_filter, txt,
)
from content.service.profile_manager import Profiles

DATE_FMT = "%d/%m/%Y"
TYPE_STEP = 2      # karakter per tick
TYPE_DELAY = 0.03  # detik per tick

DEFAULT_LINES = [
    ("Kamala", "Halo! Profil kamu sudah tersimpan. Senang bisa menemani olahraga kamu!",
     "kamala/k_senyum.png"),
    ("Kamala", "Yuk cek kondisi cuaca dulu sebelum mulai lari atau latihan di luar!",
     "kamala/k_semangat.png"),
]


def _outline(color, width):
    return ft.OutlineInputBorder(
        border_radius=12,
        side=ft.BorderSide(width=width, color=color),
    )


def kamala_field(label, read_only=False, suffix_icon=None,
                 keyboard_type=None, input_filter=None):
    return ft.TextField(
        label=label, read_only=read_only, suffix_icon=suffix_icon,
        keyboard_type=keyboard_type, input_filter=input_filter,
        border={
            ft.ControlState.DEFAULT: _outline(ACCENT, 1),
            ft.ControlState.FOCUSED: _outline(ORANGE, 2),
        },
        cursor_color=ORANGE,
        selection_color=ft.Colors.with_opacity(0.2, ORANGE),
    )


def _parse_date(text):
    try:
        return datetime.strptime((text or "").strip(), DATE_FMT)
    except ValueError:
        return None


def _to_float(value):
    try:
        n = float(str(value).strip().replace(",", "."))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


class KamalaMascotDialog:
    def __init__(self, page: ft.Page, lines=None, on_done=None):
        self.page = page
        self.on_done = on_done
        self.lines = lines or DEFAULT_LINES
        self._index = 0
        self._typing_task = None
        self._is_typing = False
        self._full_text = ""
        self._setup_open = False

        self.speaker = txt("", size=14, weight=ft.FontWeight.BOLD, color=ORANGE)
        self.body = txt("", size=15, color=TEXT)
        self.hint = txt("Tap untuk lanjut", size=11, color=MUTED)
        self.portrait = ft.Image(
            src="kamala/k_senyum.png", width=180, height=180, fit=ft.BoxFit.CONTAIN,
        )

        dialogue_box = ft.GestureDetector(
            on_tap=self._on_tap,
            content=ft.Container(
                bgcolor=CARD, border_radius=20,
                border=ft.Border.all(1.5, ACCENT),
                padding=ft.Padding(left=18, right=18, top=16, bottom=14),
                content=ft.Column(
                    [
                        ft.Row([self.speaker, ft.Container(expand=True), self.hint]),
                        ft.Container(content=self.body,
                                     padding=ft.Padding(top=6, bottom=4)),
                    ],
                    tight=True, spacing=4,
                ),
            ),
        )

        vn_panel = ft.Column(
            [
                ft.Row([
                    ft.Container(expand=True),
                    ft.Container(content=self.portrait, padding=ft.Padding(right=12)),
                ]),
                ft.Container(content=dialogue_box, margin=ft.Margin(top=-18)),
            ],
            tight=True, spacing=0,
        )

        self.overlay = ft.Container(
            expand=True, visible=False,
            bgcolor=ft.Colors.with_opacity(0.45, ft.Colors.BLACK),
            alignment=ft.Alignment.BOTTOM_CENTER,
            content=ft.Container(
                padding=ft.Padding(left=16, right=16, top=16, bottom=24),
                content=vn_panel,
            ),
        )

    # ---------------- typewriter ----------------

    def _cancel_typing(self):
        task = self._typing_task
        if task and not task.done():
            task.cancel()
        self._typing_task = None
        self._is_typing = False

    async def _typewriter(self):
        self._is_typing = True
        text = self._full_text
        try:
            for i in range(TYPE_STEP, len(text) + TYPE_STEP, TYPE_STEP):
                self.body.value = text[:i]
                self.body.update()
                await asyncio.sleep(TYPE_DELAY)
        except asyncio.CancelledError:
            return  # flag diurus _cancel_typing, jangan disentuh di sini
        self._is_typing = False

    # ---------------- dialog ----------------

    def show(self, lines=None, on_done=None):
        if lines is not None:
            self.lines = lines
        if not self.lines:
            return
        if on_done is not None:
            self.on_done = on_done

        self._index = 0
        self.overlay.visible = True
        self._show_line(0)  # sudah memanggil overlay.update()

    def _show_line(self, idx):
        if not 0 <= idx < len(self.lines):
            return
        self._cancel_typing()

        name, text, img_src = self.lines[idx]
        self.speaker.value = name
        self._full_text = text
        self.body.value = ""
        self.portrait.src = img_src
        self.hint.value = (
            "Tap untuk lanjut" if idx < len(self.lines) - 1 else "Tap untuk selesai"
        )
        self.overlay.update()
        self._typing_task = self.page.run_task(self._typewriter)

    def _on_tap(self, e):
        if self._is_typing:
            self._cancel_typing()
            self.body.value = self._full_text
            self.body.update()
        elif self._index + 1 < len(self.lines):
            self._index += 1
            self._show_line(self._index)
        else:
            self.hide()

    def hide(self):
        self._cancel_typing()
        self.overlay.visible = False
        self.overlay.update()
        if callable(self.on_done):
            self.on_done()

    # ---------------- setup profil ----------------

    def open_profile_setup(self, on_saved=None):
        if self._setup_open:
            return
        self._setup_open = True
        try:
            self._build_profile_dialog(on_saved)
        except Exception:
            self._setup_open = False  # jangan biarkan macet kalau gagal dibuat
            logging.exception("Gagal membuka dialog profil")
            raise

    def _build_profile_dialog(self, on_saved):
        nama = kamala_field("Nama")
        tanggal = kamala_field("Tanggal lahir", read_only=True,
                               suffix_icon=ft.Icons.CALENDAR_MONTH)
        berat = kamala_field("Berat badan (kg)", keyboard_type=ft.KeyboardType.NUMBER,
                             input_filter=number_filter())
        tinggi = kamala_field("Tinggi badan (cm)", keyboard_type=ft.KeyboardType.NUMBER,
                              input_filter=number_filter())

        def picked(e):
            if e.control.value:
                tanggal.value = e.control.value.strftime(DATE_FMT)
                tanggal.error = None
                tanggal.update()

        def open_picker(e):
            self.page.show_dialog(ft.DatePicker(
                value=_parse_date(tanggal.value) or datetime(2000, 1, 1),
                first_date=datetime(1900, 1, 1),
                last_date=datetime.combine(date.today(), datetime.min.time()),
                on_change=picked,
            ))

        tanggal.on_click = open_picker

        def save(e):
            name = (nama.value or "").strip()
            dob_ok = _parse_date(tanggal.value) is not None
            w, h = _to_float(berat.value), _to_float(tinggi.value)

            errors = {
                nama: None if name else "Wajib diisi",
                tanggal: None if dob_ok else "Pilih tanggal lahir",
                berat: None if w else "Isi angka > 0",
                tinggi: None if h else "Isi angka > 0",
            }
            for field, err in errors.items():
                if field.error != err:  # update hanya yang berubah
                    field.error = err
                    field.update()
            if not (name and dob_ok and w and h):
                return

            try:
                Profiles.CreateData(name, tanggal.value.strip(), w, h)
            except Exception:
                logging.exception("Gagal menyimpan profil")
                nama.error = "Gagal menyimpan profil"
                nama.update()
                return

            self._setup_open = False
            self.page.pop_dialog()
            if callable(on_saved):
                on_saved(name)

            self.show(lines=[
                ("Kamala", f"Halo {name}! Aku Kamala, teman olahragamu. Profilmu sudah tersimpan lho!",
                 "kamala/k_senyum.png"),
                ("Kamala", f"{name}, kamu siap berolahraga hari ini? Tenang, aku temani dari langkah pertama!",
                 "kamala/k_semangat.png"),
                ("Kamala", "JagJag adalah aplikasi khusus olahraga yang akan menjaga kesehatan dan kebugaran kamu setiap hari.",
                 "kamala/k_senyum.png"),
                ("Kamala", "Kalau kamu mahasiswa, ada pengingat jadwal makan supaya tidak telat makan walau tugas menumpuk. "
                           "Ada juga banyak alat bantu untuk mentoring diri dan mengatur waktu olahraga di sela jadwal kuliah.",
                 "kamala/k_semangat.png"),
                ("Kamala", "Oh iya, satu quote buat kamu: \"Tubuh yang sehat adalah investasi terbaik, "
                           "karena dari sanalah semua mimpimu berjalan.\"",
                 "kamala/k_senyum.png"),
                ("Kamala", "Yuk cek cuaca dulu, lalu mulai gerak. Semangat, aku di sini buat kamu!",
                 "kamala/k_semangat.png"),
            ])

        self.page.show_dialog(ft.AlertDialog(
            modal=True, scrollable=True, bgcolor="#F3EDF7",
            title=ft.Text("Buat Profil"),
            content=ft.Column(
                [txt("Isi data dirimu dulu sebelum mulai.", color=MUTED),
                 nama, tanggal, berat, tinggi],
                tight=True, spacing=14, width=320,
            ),
            actions=[button("Simpan", save, bgcolor=ORANGE)],
        ))