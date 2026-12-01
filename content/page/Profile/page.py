from datetime import date, datetime

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp, sp
from kivy.properties import NumericProperty, StringProperty
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.widget import Widget

from kivymd.app import MDApp
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.button import MDButton, MDButtonText
from kivymd.uix.label import MDLabel
from kivymd.uix.screen import MDScreen
from kivymd.uix.scrollview import MDScrollView
from kivymd.uix.textfield import (
    MDTextField,
    MDTextFieldHelperText,
    MDTextFieldHintText,
)

from content.util.paths import Paths
from content.service import crash_log
from content.service.profile_manager import Profiles
from content.util.math_body_health import BodyMath


# ---- batas wajar input ----
MIN_BERAT, MAX_BERAT = 1, 500
MIN_TINGGI, MAX_TINGGI = 30, 272
MIN_TAHUN = 1900

# ---- batas crash log yang ditampilkan (jaga RAM & texture GPU) ----
CRASH_MAX_ENTRIES = 30
CRASH_MAX_LINES = 400
CRASH_LINES_PER_LABEL = 30


def _fmt(value):
    """60.0 -> '60', 60.5 -> '60.5'."""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _button(text, on_release, style="text", full=False):

    button = MDButton(
        MDButtonText(text=text),
        style=style,
        on_release=lambda *_: on_release(),
    )

    if full:
        button.size_hint_x = 1

    return button


class Sheet(ModalView):
    """
    Pengganti MDDialog. Memakai ModalView + MDBoxLayout biasa,
    tanpa MDCard/ripple, jadi aman dari bug FBO di GPU PowerVR.
    """

    def __init__(self, title, widgets, buttons, top=False, **kwargs):

        super().__init__(
            size_hint=(None, None),
            width=min(dp(340), Window.width - dp(32)),
            auto_dismiss=True,
            background="",
            background_color=(0, 0, 0, 0),
            overlay_color=(0, 0, 0, 0.4),
            **kwargs
        )

        app = MDApp.get_running_app()

        box = MDBoxLayout(
            orientation="vertical",
            adaptive_height=True,
            padding=dp(24),
            spacing=dp(16),
            radius=[dp(24)],
            md_bg_color=app.theme_cls.surfaceContainerColor,
        )

        self.title_label = MDLabel(
            text=title,
            font_style="Title",
            role="large",
            adaptive_height=True,
        )
        box.add_widget(self.title_label)

        for widget in widgets:
            box.add_widget(widget)

        row = MDBoxLayout(
            adaptive_height=True,
            spacing=dp(8),
        )

        for button in buttons:
            row.add_widget(button)

        box.add_widget(row)

        self.add_widget(box)

        box.bind(height=lambda _, h: setattr(self, "height", h))
        self.height = box.height

        if top:
            # form di atas layar supaya tidak tertutup keyboard
            self.anchor_y = "top"
            self.padding = [0, dp(40), 0, 0]


class IconBadge(AnchorLayout):
    icon = StringProperty("")
    bg = StringProperty("#F5EBDD")
    fg = StringProperty("#D87945")
    radius = NumericProperty(16)
    icon_size = NumericProperty(24)


class StatCard(MDBoxLayout):
    icon = StringProperty("")
    caption = StringProperty("")
    text = StringProperty("-")
    hint = StringProperty("Body attribute")


class InfoRow(MDBoxLayout):
    icon = StringProperty("")
    text = StringProperty("")


class Profile(MDScreen):

    # margin kiri-kanan konten, dihitung di page.kv
    side_pad = NumericProperty(0)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._sheet = None
        self._crash_entries = ()

    def on_enter(self, *args):
        self.load_profile()

    def on_leave(self, *args):
        self._close()

    # --------------------------------------------------
    # Tampilan profil
    # --------------------------------------------------

    def load_profile(self):

        data = Profiles.Read() or {}

        nama = data.get("nama", "")
        tanggal_lahir = data.get("tanggal_lahir", "")
        berat = data.get("berat_badan", 0)
        tinggi = data.get("tinggi_badan", 0)

        # berat, tinggi, tanggal_lahir, umur = StatCard/InfoRow
        # (properti `text` diteruskan ke label di dalamnya oleh page.kv)
        self.ids.nama.text = nama or "-"
        self.ids.tanggal_lahir.text = (
            f"Tanggal lahir: {tanggal_lahir or '-'}"
        )
        self.ids.berat.text = f"BB: {_fmt(berat)} kg"
        self.ids.tinggi.text = f"TB: {_fmt(tinggi)} cm"

        try:
            health = BodyMath.GetBodyHealth(
                tanggal_lahir, berat, tinggi
            )

        except Exception as e:
            print("[profile] health error:", repr(e))
            health = {"umur": None, "imt": None, "kategori": "-"}

        umur = health.get("umur")
        imt = health.get("imt")

        self.ids.umur.text = (
            f"Umur: {umur} tahun"
            if umur is not None
            else "Umur: Tidak diketahui"
        )

        self.ids.imt.text = str(imt if imt is not None else "-")
        self.ids.kategori.text = f"Status: {health.get('kategori', '-')}"

    # --------------------------------------------------
    # Helper sheet
    # --------------------------------------------------

    def _show(self, sheet):

        self._close()

        self._sheet = sheet
        sheet.bind(on_dismiss=self._on_sheet_dismiss)
        sheet.open()

    def _on_sheet_dismiss(self, sheet):

        if self._sheet is sheet:
            self._sheet = None

    def _close(self, *_):

        sheet, self._sheet = self._sheet, None

        if sheet is not None:
            sheet.unbind(on_dismiss=self._on_sheet_dismiss)
            sheet.dismiss()

    def _swap(self, action):
        """Tutup sheet sekarang, buka yang baru setelah animasi selesai."""

        self._close()
        Clock.schedule_once(lambda dt: action(), 0.25)

    # --------------------------------------------------
    # Menu pengaturan
    # --------------------------------------------------

    def open_settings_modal(self):

        try:
            jumlah = len(crash_log.read_entries())

        except Exception as e:
            print("[profile] crash count error:", repr(e))
            jumlah = 0

        ringkas = f"Crash log ({jumlah})" if jumlah else "Crash log"

        self._show(
            Sheet(
                "Pengaturan",
                widgets=[
                    _button(
                        "Edit user",
                        lambda: self._swap(self.open_edit_modal),
                        style="tonal",
                        full=True,
                    ),
                    _button(
                        ringkas,
                        lambda: self._swap(self.open_crash_modal),
                        style="tonal",
                        full=True,
                    ),
                ],
                buttons=[
                    Widget(),
                    _button("Tutup", self._close),
                ],
            )
        )

    # --------------------------------------------------
    # Crash log
    # --------------------------------------------------

    def _make_scroller(self, text):

        app = MDApp.get_running_app()

        scroll = MDScrollView(
            size_hint_y=None,
            height=dp(300),
            do_scroll_x=False,
            bar_width=dp(3),
        )

        box = MDBoxLayout(
            orientation="vertical",
            adaptive_height=True,
        )

        lines = text.splitlines() or [""]

        if len(lines) > CRASH_MAX_LINES:
            lines = lines[:CRASH_MAX_LINES] + [
                "... (dipotong, gunakan Salin/Kirim untuk log lengkap)"
            ]

        # dipecah per beberapa baris agar tiap texture tetap kecil
        for i in range(0, len(lines), CRASH_LINES_PER_LABEL):

            label = Label(
                text="\n".join(lines[i:i + CRASH_LINES_PER_LABEL]),
                font_size=sp(11),
                color=app.theme_cls.onSurfaceColor,
                size_hint_y=None,
                halign="left",
                valign="top",
            )

            label.bind(
                width=lambda w, v: setattr(w, "text_size", (v, None))
            )
            label.bind(
                texture_size=lambda w, v: setattr(w, "height", v[1])
            )

            box.add_widget(label)

        scroll.add_widget(box)

        return scroll

    def _crash_full_text(self):

        return "\n\n".join(reversed(self._crash_entries))

    def open_crash_modal(self):

        try:
            self._crash_entries = list(crash_log.read_entries())

        except Exception as e:
            print("[profile] read crash error:", repr(e))
            self._crash_entries = []

        shown = self._crash_entries[-CRASH_MAX_ENTRIES:]

        text = (
            "\n\n".join(reversed(shown))
            or "Belum ada error yang tercatat."
        )

        sheet = Sheet(
            f"Crash log ({len(self._crash_entries)})",
            widgets=[self._make_scroller(text)],
            buttons=[
                _button("Hapus", self._clear_crash),
                Widget(),
                _button("Salin", self._copy_crash),
                _button("Kirim", self._share_crash),
                _button("Tutup", self._close),
            ],
        )

        self._show(sheet)

    def _set_crash_title(self, extra=""):

        if self._sheet is None:
            return

        base = f"Crash log ({len(self._crash_entries)})"

        self._sheet.title_label.text = (
            f"{base} · {extra}" if extra else base
        )

    def _copy_crash(self):

        text = self._crash_full_text()

        if not text:
            self._set_crash_title("kosong")
            return

        try:
            ok = crash_log.copy_text(text)

        except Exception as e:
            print("[profile] copy error:", repr(e))
            ok = False

        self._set_crash_title("tersalin" if ok else "gagal menyalin")

    def _share_crash(self):

        text = self._crash_full_text()

        if not text:
            self._set_crash_title("kosong")
            return

        try:
            ok = crash_log.share_text(text)

        except Exception as e:
            print("[profile] share error:", repr(e))
            ok = False

        self._set_crash_title("" if ok else "gagal mengirim")

    def _clear_crash(self):

        try:
            crash_log.clear()

        except Exception as e:
            print("[profile] clear error:", repr(e))

        self._swap(self.open_crash_modal)

    # --------------------------------------------------
    # Edit profil
    # --------------------------------------------------

    def _make_field(self, hint, text="", helper="", input_filter=None):

        return MDTextField(
            MDTextFieldHintText(text=hint),
            MDTextFieldHelperText(text=helper, mode="on_error"),
            text=text,
            mode="outlined",
            input_filter=input_filter,
            multiline=False,
        )

    def open_edit_modal(self):

        data = Profiles.Read() or {}

        berat = data.get("berat_badan") or ""
        tinggi = data.get("tinggi_badan") or ""

        self.f_nama = self._make_field(
            "Nama",
            data.get("nama", ""),
            "Nama wajib diisi",
        )

        self.f_tgl = self._make_field(
            "Tanggal lahir (dd/mm/yyyy)",
            data.get("tanggal_lahir", ""),
            "Format dd/mm/yyyy, tidak boleh di masa depan",
        )

        self.f_berat = self._make_field(
            "Berat badan (kg)",
            _fmt(berat) if berat != "" else "",
            f"Isi angka {MIN_BERAT}-{MAX_BERAT}",
            input_filter="float",
        )

        self.f_tinggi = self._make_field(
            "Tinggi badan (cm)",
            _fmt(tinggi) if tinggi != "" else "",
            f"Isi angka {MIN_TINGGI}-{MAX_TINGGI}",
            input_filter="float",
        )

        self._show(
            Sheet(
                "Edit Profil",
                widgets=[
                    self.f_nama,
                    self.f_tgl,
                    self.f_berat,
                    self.f_tinggi,
                ],
                buttons=[
                    Widget(),
                    _button("Batal", self._close),
                    _button("Simpan", self.save_profile),
                ],
                top=True,
            )
        )

    def save_profile(self):

        nama = self.f_nama.text.strip()
        tgl = self.f_tgl.text.strip()

        valid = True

        # nama
        nama_ok = bool(nama)
        self.f_nama.error = not nama_ok
        valid &= nama_ok

        # tanggal lahir
        tgl_ok = self._valid_date(tgl)
        self.f_tgl.error = not tgl_ok
        valid &= tgl_ok

        # berat & tinggi
        berat = self._to_float(
            self.f_berat.text, MIN_BERAT, MAX_BERAT
        )
        tinggi = self._to_float(
            self.f_tinggi.text, MIN_TINGGI, MAX_TINGGI
        )

        self.f_berat.error = berat is None
        self.f_tinggi.error = tinggi is None

        valid &= berat is not None and tinggi is not None

        if not valid:
            return

        try:
            Profiles.Update(
                nama=nama,
                tanggal_lahir=tgl,
                berat_badan=berat,
                tinggi_badan=tinggi,
            )

        except Exception as e:
            print("[profile] update error:", repr(e))
            self.f_nama.error = True
            return

        self._close()
        self.load_profile()

    @staticmethod
    def _valid_date(text):

        try:
            parsed = datetime.strptime(text, "%d/%m/%Y").date()

        except ValueError:
            return False

        return MIN_TAHUN <= parsed.year and parsed <= date.today()

    @staticmethod
    def _to_float(value, low, high):

        try:
            number = float(value.replace(",", "."))

        except ValueError:
            return None

        return number if low <= number <= high else None


Builder.load_file(Paths.file("page", "Profile", "page.kv"))