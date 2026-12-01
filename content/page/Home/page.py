import logging
from datetime import datetime, date

from kivy.clock import Clock
from kivy.lang import Builder
from kivy.properties import StringProperty
from kivy.uix.modalview import ModalView

from kivymd.uix.screen import MDScreen
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.relativelayout import MDRelativeLayout  # noqa: F401
from kivymd.uix.label import MDLabel, MDIcon  # noqa: F401
from kivymd.uix.textfield import MDTextField, MDTextFieldTrailingIcon  # noqa: F401
from kivymd.uix.button import MDButton, MDButtonText, MDIconButton  # noqa: F401
from kivymd.uix.scrollview import MDScrollView  # noqa: F401
from kivymd.uix.divider import MDDivider  # noqa: F401
from kivymd.uix.pickers import MDModalDatePicker

from content.util.paths import Paths
from content.service.profile_manager import Profiles
from content.service.weather_manager import WeatherManager


def _num(value, suffix=""):
    try:
        return f"{round(float(value))}{suffix}"
    except (TypeError, ValueError):
        return "-"


class WeatherSlotCard(MDBoxLayout):
    stamp = StringProperty("")
    icon = StringProperty("weather-cloudy")
    temp = StringProperty("")
    desc = StringProperty("")


class WeatherStat(MDBoxLayout):
    icon = StringProperty("")
    value = StringProperty("")
    caption = StringProperty("")


class ModalCreateProfile(ModalView):
    auto_dismiss = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._date_picker = None
        self._date_touch = None

    def date_touch_down(self, field, touch):
        self._date_touch = touch.uid if field.collide_point(*touch.pos) else None

    def date_touch_up(self, field, touch):
        if self._date_touch == touch.uid and field.collide_point(*touch.pos):
            self._date_touch = None
            self.open_date_picker()

    def open_date_picker(self):
        field = self.ids.tanggal

        if self._date_picker is not None and self._date_picker.parent:
            return

        try:
            d = datetime.strptime(field.text, "%d/%m/%Y").date()
        except (ValueError, TypeError):
            d = date(2000, 1, 1)

        picker = MDModalDatePicker(
            year=d.year,
            month=d.month,
            day=d.day,
            max_date=date.today(),
        )
        picker.bind(
            on_ok=self._on_date_ok,
            on_cancel=self._on_date_cancel,
        )
        self._date_picker = picker
        picker.open()

    def _on_date_cancel(self, picker, *args):
        picker.dismiss()
        self._date_picker = None

    def _on_date_ok(self, picker, *args):
        selected = picker.get_date()
        if selected:
            self.ids.tanggal.text = selected[0].strftime("%d/%m/%Y")
            self.ids.tanggal.error = False
        picker.dismiss()
        self._date_picker = None

    def save(self):
        nama = self.ids.nama.text.strip()
        tanggal = self.ids.tanggal.text.strip()
        berat = self.ids.berat.text.strip()
        tinggi = self.ids.tinggi.text.strip()

        nama_ok = bool(nama)

        try:
            datetime.strptime(tanggal, "%d/%m/%Y")
            tanggal_ok = True
        except (ValueError, TypeError):
            tanggal_ok = False

        try:
            berat_value = float(berat)
            berat_ok = berat_value > 0
        except (ValueError, TypeError):
            berat_value = 0
            berat_ok = False

        try:
            tinggi_value = float(tinggi)
            tinggi_ok = tinggi_value > 0
        except (ValueError, TypeError):
            tinggi_value = 0
            tinggi_ok = False

        self.ids.nama.error = not nama_ok
        self.ids.tanggal.error = not tanggal_ok
        self.ids.berat.error = not berat_ok
        self.ids.tinggi.error = not tinggi_ok

        if not all((nama_ok, tanggal_ok, berat_ok, tinggi_ok)):
            return

        try:
            Profiles.CreateData(nama, tanggal, berat_value, tinggi_value)
        except Exception:
            logging.exception("Gagal menyimpan profil")
            return

        self.dismiss()


class Home(MDScreen):
    weather_location = StringProperty("Memuat lokasi...")
    weather_temp = StringProperty("--°")
    weather_desc = StringProperty("Memuat cuaca...")
    weather_icon = StringProperty("weather-cloudy")
    weather_hu = StringProperty("-")
    weather_ws = StringProperty("-")
    weather_tcc = StringProperty("-")
    weather_status = StringProperty("")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.profile_modal = None
        self.profile_event = None
        self._weather_loading = False
        self._forecast_signature = None
        self._weather_request_id = 0

    def on_enter(self, *args):
        self.refresh_weather()

        if Profiles.Exists():
            return

        if self.profile_modal is not None and self.profile_modal.parent:
            return

        if self.profile_event is not None:
            self.profile_event.cancel()

        self.profile_event = Clock.schedule_once(self.show_profile_modal, 0.2)

    def on_leave(self, *args):
        if self.profile_event is not None:
            self.profile_event.cancel()
            self.profile_event = None

    def show_profile_modal(self, dt):
        self.profile_event = None

        if Profiles.Exists():
            return

        if self.profile_modal is not None and self.profile_modal.parent:
            return

        self.profile_modal = ModalCreateProfile()
        self.profile_modal.open()

    def refresh_weather(self, force=False):
        if self._weather_loading:
            return

        self._weather_loading = True
        self.weather_status = "Memuat cuaca..."
        self._weather_request_id += 1
        request_id = self._weather_request_id

        try:
            WeatherManager.fetch(
                lambda result, error: Clock.schedule_once(
                    lambda dt: self._on_weather(result, error, request_id), 0
                ),
                force=force,
            )
        except Exception:
            self._weather_loading = False
            logging.exception("Gagal meminta data cuaca")
            self.weather_status = "Gagal memuat cuaca. Periksa koneksi internet."

    def _on_weather(self, result, error=None, request_id=None):
        if request_id is not None and request_id != self._weather_request_id:
            return

        self._weather_loading = False

        if not result:
            self.weather_status = "Gagal memuat cuaca. Periksa koneksi internet."
            return

        try:
            now_slot, upcoming = WeatherManager.select(result["slots"])
            now_dt = WeatherManager._dt(now_slot["dt"])

            self.weather_location = str(result.get("location") or "-")
            self.weather_temp = _num(now_slot.get("t"), "°")
            self.weather_desc = now_slot.get("desc") or "-"
            self.weather_icon = WeatherManager.icon_for(
                now_slot.get("desc") or "", now_dt.hour
            )
            self.weather_hu = _num(now_slot.get("hu"), "%")
            self.weather_ws = _num(now_slot.get("ws"), " km/j")
            self.weather_tcc = _num(now_slot.get("tcc"), "%")

            if result.get("stale"):
                self.weather_status = "Data tersimpan (offline) · Sumber: BMKG"
            else:
                fetched_at = result.get("fetched_at")
                if fetched_at:
                    jam = datetime.fromtimestamp(fetched_at).strftime("%H:%M")
                    self.weather_status = f"Diperbarui {jam} · Sumber: BMKG"
                else:
                    self.weather_status = "Sumber: BMKG"

            self._update_forecast(upcoming)
        except Exception:
            logging.exception("Gagal memproses data cuaca")
            self.weather_status = "Data cuaca tidak dapat diproses."

    def _update_forecast(self, upcoming):
        today = datetime.now().date()
        cards = []
        signature = []

        for slot in upcoming:
            dt = WeatherManager._dt(slot["dt"])
            stamp = dt.strftime("%H:%M")
            if dt.date() != today:
                stamp = "Bsk " + stamp

            icon = WeatherManager.icon_for(slot.get("desc") or "", dt.hour)
            temp = _num(slot.get("t"), "°")
            desc = slot.get("desc") or "-"

            signature.append((stamp, icon, temp, desc))
            cards.append((stamp, icon, temp, desc))

        signature = tuple(signature)
        if signature == self._forecast_signature:
            return

        row = self.ids.forecast_row
        row.clear_widgets()

        for stamp, icon, temp, desc in cards:
            row.add_widget(WeatherSlotCard(
                stamp=stamp,
                icon=icon,
                temp=temp,
                desc=desc,
            ))

        self._forecast_signature = signature


Builder.load_file(Paths.file("page", "Home", "page.kv"))
