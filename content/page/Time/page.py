import flet as ft

from content._components.ui import (
    ACCENT, BG, CARD, ERROR, ICON_BG, MUTED, TEXT, button, card, icon_badge,
    number_filter, outlined_field, txt,
)
from content.config.paths import Paths
from content.service.alarm_manager import AlarmManager

DEFAULT_TIMES = {
    1: ["08:00"],
    2: ["08:00", "18:00"],
    3: ["07:00", "12:00", "19:00"],
    4: ["07:00", "11:00", "15:00", "19:00"],
    5: ["06:00", "10:00", "13:00", "16:00", "20:00"],
}


def validate_schedule(name, frequency, times):
    """Return (None, (name, [HH:MM...])) kalau valid, atau (pesan_error, None)."""
    name = name.strip()
    if not name:
        return "Nama jadwal tidak boleh kosong.", None
    if not frequency.isdigit():
        return "Frekuensi harus berupa angka.", None
    count = int(frequency)
    if count not in DEFAULT_TIMES:
        return "Frekuensi harus antara 1 sampai 5.", None

    raw = [v.strip() for v in times.split(",")]
    if len(raw) != count:
        return f"Jumlah jam harus {count}, pisahkan dengan koma.", None

    result = []
    for value in raw:
        try:
            hour, minute = map(int, value.split(":"))
        except ValueError:
            return f"Format jam '{value}' salah (gunakan HH:MM).", None
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return f"Jam '{value}' tidak valid.", None
        result.append(f"{hour:02d}:{minute:02d}")

    if len(set(result)) != len(result):
        return "Ada jam yang sama, setiap jam harus berbeda.", None
    return None, (name, result)


def _chip(text):
    return ft.Container(
        bgcolor=ICON_BG, border_radius=16,
        padding=ft.Padding.only(left=10, right=12, top=6, bottom=6),
        content=ft.Row([ft.Icon(ft.Icons.ACCESS_TIME, size=16, color=ACCENT),
                        txt(text, weight=ft.FontWeight.BOLD)],
                       spacing=4, tight=True),
    )


class TimePage:
    def __init__(self, ctx):
        self.ctx = ctx
        self.schedules = []
        self.list = ft.Column(spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
        self.empty = ft.Container(
            padding=ft.Padding.only(top=48),
            content=ft.Column([
                ft.Icon(ft.Icons.RESTAURANT, size=72, color=ICON_BG),
                txt("Belum ada jadwal makan", size=16, weight=ft.FontWeight.W_500,
                    align=ft.TextAlign.CENTER),
                txt("Tekan tombol Tambah untuk membuat jadwal pertamamu",
                    color=MUTED, align=ft.TextAlign.CENTER),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10),
        )

        header = card(ft.Row([
            ft.Column([txt("Jadwal Makan", size=24, weight=ft.FontWeight.W_500),
                       txt("Atur pengingat waktu makan harianmu", color=MUTED)],
                      spacing=4, expand=True),
            button("Tambah", self._open_add, icon=ft.Icons.ADD),
        ]), radius=28)

        self.view = ft.Container(
            bgcolor=BG, expand=True, padding=16,
            content=ft.Column([header, self.empty, self.list], spacing=16, expand=True),
        )

    async def on_enter(self):
        self._load()
        self._refresh()

    async def on_leave(self):
        pass

    def _load(self):
        data = Paths.read_json(Paths.SCHEDULES)
        self.schedules = data if isinstance(data, list) else []

    def _save(self):
        Paths.write_json(self.schedules, Paths.SCHEDULES)

    def _refresh(self):
        self.empty.visible = not self.schedules
        self.list.controls = [self._schedule_card(i, s) for i, s in enumerate(self.schedules)]
        self.view.update()

    def _schedule_card(self, index, schedule):
        times = schedule["times"]

        async def delete(e, i=index):
            await self._delete(i)

        return card(ft.Column([
            ft.Row([
                icon_badge(ft.Icons.RESTAURANT, size=44, icon_size=22, radius=22),
                ft.Column([txt(schedule["name"], size=16, weight=ft.FontWeight.W_500),
                           txt(f"{len(times)}x makan sehari", color=MUTED)],
                          spacing=0, expand=True),
                ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_color=ERROR, on_click=delete),
            ], spacing=12),
            ft.Row([_chip(t) for t in times], wrap=True, spacing=8, run_spacing=8),
        ], spacing=12), padding=16, radius=20)

    # ---------------- dialog tambah ----------------

    def _open_add(self, e):
        page = self.ctx.page
        name = outlined_field("Nama jadwal", "Jadwal Makan")
        freq = outlined_field("Frekuensi makan per hari (1-5)", "3",
                              keyboard_type=ft.KeyboardType.NUMBER,
                              input_filter=ft.InputFilter(regex_string=r"[0-9]*", allow=True))
        times = outlined_field("Jam (contoh: 07:00, 12:00, 19:00)",
                               ", ".join(DEFAULT_TIMES[3]))
        error = txt("", color=ERROR)

        def freq_changed(e):
            if freq.value.isdigit() and int(freq.value) in DEFAULT_TIMES:
                times.value = ", ".join(DEFAULT_TIMES[int(freq.value)])
                times.update()

        freq.on_change = freq_changed

        async def submit(e):
            err, parsed = validate_schedule(name.value, freq.value, times.value)
            if err:
                error.value = err
                error.update()
                return
            n, ts = parsed
            self.schedules.append({"name": n, "times": ts})
            self._save()
            await AlarmManager.schedule(n, ts)
            page.pop_dialog()
            self._refresh()

        page.show_dialog(ft.AlertDialog(
            modal=True, scrollable=True, bgcolor=BG,
            title=ft.Text("Tambah Jadwal Makan"),
            content=ft.Column([
                name, freq, times,
                txt("Waktu otomatis dapat kamu ubah secara manual.", color=MUTED, size=12),
                error,
            ], tight=True, spacing=14, width=320),
            actions=[ft.TextButton("Batal", on_click=lambda e: page.pop_dialog()),
                     button("Simpan", submit, icon=ft.Icons.CHECK)],
        ))

    async def _delete(self, index):
        if 0 <= index < len(self.schedules):
            s = self.schedules.pop(index)
            await AlarmManager.cancel(s["name"], s["times"])
            self._save()
            self._refresh()
