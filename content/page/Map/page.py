import datetime

import flet as ft
import flet_map as fm

from content._components.ui import BG, MUTED, ORANGE, txt
from content.service.history_manager import MONTHS, HistoryManager

DEFAULT_CENTER = (-6.9175, 107.6191)
MIN_ALPHA = 0.12
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
APP_PACKAGE = "org.isekairid.jagjag"


def age_alpha(days):
    if days <= 0:
        return 1.0
    return max(MIN_ALPHA, 0.6 / days)


def build_items(entries, today=None):
    """Ubah riwayat jadi daftar item gambar (segmen, alpha, label, jangkar)."""
    today = today or datetime.date.today()
    items = []
    for entry in reversed(entries):
        try:
            day = datetime.date.fromisoformat(entry["date"])
        except (KeyError, ValueError):
            continue
        segments = [s for s in entry.get("segments", []) if len(s) >= 2]
        if not segments:
            continue
        days = (today - day).days
        longest = max(segments, key=len)
        items.append({
            "segments": segments,
            "alpha": age_alpha(days),
            "width": 4 if days <= 0 else 3,
            "label": f"{day.day} {MONTHS[day.month - 1]} {day.year}",
            "anchor": longest[len(longest) // 2],
        })
    return items


def make_tile_layer():
    return fm.TileLayer(
        url_template=TILE_URL,
        user_agent_package_name=APP_PACKAGE,
        max_native_zoom=19,
    )


class MapPage:
    def __init__(self, ctx):
        self.ctx = ctx
        self._latest_id = None

        self.polylines = fm.PolylineLayer(polylines=[])
        self.labels = fm.MarkerLayer(markers=[])
        self.map = fm.Map(
            expand=True, initial_center=fm.MapLatitudeLongitude(*DEFAULT_CENTER),
            initial_zoom=14, min_zoom=10, max_zoom=17,
            layers=[make_tile_layer(), self.polylines, self.labels],
        )
        self.empty = ft.Container(
            top=12, left=0, right=0, visible=True,
            content=ft.Row([txt("Belum ada riwayat perjalanan", color=MUTED)],
                           alignment=ft.MainAxisAlignment.CENTER),
        )
        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Stack([self.map, self.empty], expand=True),
        )

    async def on_enter(self):
        history = HistoryManager.load()
        self.empty.visible = not history
        self._draw(build_items(history))
        self.view.update()

        if history and history[0].get("id") != self._latest_id:
            self._latest_id = history[0].get("id")
            start = history[0]["start"]
            try:
                await self.map.move_to(
                    destination=fm.MapLatitudeLongitude(start["lat"], start["lon"]))
            except Exception as e:
                print("[map] move_to gagal:", repr(e))

    async def on_leave(self):
        pass

    def _draw(self, items):
        lines, labels = [], []
        for it in items:
            color = ft.Colors.with_opacity(it["alpha"], ORANGE)
            for seg in it["segments"]:
                lines.append(fm.PolylineMarker(
                    coordinates=[fm.MapLatitudeLongitude(la, lo) for la, lo in seg],
                    color=color, stroke_width=it["width"],
                    stroke_cap=ft.StrokeCap.ROUND, stroke_join=ft.StrokeJoin.ROUND,
                ))
            la, lo = it["anchor"]
            labels.append(fm.Marker(
                coordinates=fm.MapLatitudeLongitude(la, lo), width=120, height=30,
                content=ft.Container(
                    alignment=ft.Alignment.CENTER,
                    content=ft.Container(
                        content=ft.Text(it["label"], size=12, color="#1A1A1A"),
                        bgcolor=ft.Colors.with_opacity(0.9 * it["alpha"], "#FFFFFF"),
                        border_radius=8, padding=5, opacity=max(it["alpha"], 0.4),
                    ),
                ),
            ))
        self.polylines.polylines = lines
        self.labels.markers = labels
