import datetime
import math

import flet as ft
import flet_charts as fch
import flet_map as fm

from content._components.ui import BG, MUTED, ORANGE, SURFACE, button, txt
from content.service.history_manager import MONTHS, HistoryManager
from content.util.math_location import DEFAULT_WEIGHT_KG, path_length_haversine, valid_weight

DEFAULT_CENTER = (-6.9175, 107.6191)
MIN_ALPHA = 0.12
TILE_URL = "https://a.piano.tiles.quaidorsay.fr/fr/{z}/{x}/{y}.png"
APP_PACKAGE = "org.isekairid.jagjag"

MAP_INITIAL_ZOOM = 14
MAP_MIN_ZOOM = 8
MAP_MAX_ZOOM = 21
TILE_MAX_NATIVE_ZOOM = 19

KCAL_PER_KG_PER_KM = 0.9

GREY = "#9E9E9E"
CHART_H = 220


# ---------- Helper peta ----------
def age_alpha(days):
    if days <= 0:
        return 1.0
    return max(MIN_ALPHA, 0.6 / days)


def _history_signature(entries):
    if not entries:
        return ()
    parts = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        segs = item.get("segments") or []
        seg_counts = tuple(len(s) for s in segs if isinstance(s, (list, tuple)))
        parts.append((
            item.get("id"),
            item.get("date"),
            item.get("distance_m"),
            item.get("calories"),
            seg_counts,
        ))
    return tuple(parts)


def build_items(entries, today=None):
    """Ubah riwayat jadi daftar item gambar (segmen, alpha, label, jangkar)."""
    today = today or datetime.date.today()
    items = []
    for entry in reversed(entries):
        if not isinstance(entry, dict):
            continue
        try:
            day = datetime.date.fromisoformat(entry["date"])
        except (KeyError, ValueError, TypeError):
            continue
        segments = [
            s for s in entry.get("segments", [])
            if isinstance(s, (list, tuple)) and len(s) >= 2
        ]
        if not segments:
            continue
        days = (today - day).days
        longest = max(segments, key=len)
        anchor = longest[len(longest) // 2]
        if not isinstance(anchor, (list, tuple)) or len(anchor) < 2:
            continue
        items.append({
            "segments": segments,
            "alpha": age_alpha(days),
            "width": 4 if days <= 0 else 3,
            "label": f"{day.day} {MONTHS[day.month - 1]} {day.year}",
            "anchor": anchor,
        })
    return items


def make_tile_layer():
    return fm.TileLayer(
        url_template=TILE_URL,
        user_agent_package_name=APP_PACKAGE,
        max_native_zoom=TILE_MAX_NATIVE_ZOOM,
    )


# ---------- Helper statistik ----------
def _entry_distance_km(entry):
    d = entry.get("distance_m")
    if isinstance(d, (int, float)) and math.isfinite(d):
        return max(0.0, float(d)) / 1000.0
    return path_length_haversine(entry.get("segments", [])) / 1000.0


def _entry_kcal(entry, km, weight_kg):
    c = entry.get("calories")
    if isinstance(c, (int, float)) and math.isfinite(c):
        return max(0.0, float(c))
    return km * weight_kg * KCAL_PER_KG_PER_KM


def daily_stats(entries, days, weight_kg=DEFAULT_WEIGHT_KG, today=None):
    """Hasil: list berurutan (hari tertua -> hari ini) berisi tanggal, km, kcal, jumlah sesi."""
    today = today or datetime.date.today()
    buckets = {}
    for i in range(days):
        d = today - datetime.timedelta(days=days - 1 - i)
        buckets[d] = {"date": d, "km": 0.0, "kcal": 0.0, "sessions": 0}

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        try:
            day = datetime.date.fromisoformat(entry["date"])
        except (KeyError, ValueError, TypeError):
            continue
        if day not in buckets:
            continue
        km = _entry_distance_km(entry)
        b = buckets[day]
        b["km"] += km
        b["kcal"] += _entry_kcal(entry, km, weight_kg)
        b["sessions"] += 1
    return list(buckets.values())


def nice_max(value):
    """Batas atas sumbu Y yang rapi."""
    if value <= 0 or not math.isfinite(value):
        return 4.0
    exp = math.floor(math.log10(value))
    base = 10 ** exp
    for m in (1, 2, 2.5, 5, 10):
        if value <= m * base:
            return m * base
    return 10 * base


def fmt_axis(v):
    return f"{v:.0f}" if v >= 10 or float(v).is_integer() else f"{v:.1f}"


def _extract_start_latlon(entry):
    if not isinstance(entry, dict):
        return None
    start = entry.get("start")
    if isinstance(start, dict):
        lat, lon = start.get("lat"), start.get("lon")
    elif isinstance(start, (list, tuple)) and len(start) >= 2:
        lat, lon = start[0], start[1]
    else:
        return None
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        return None
    return lat_f, lon_f


class MapPage:
    def __init__(self, ctx):
        self.ctx = ctx
        self._latest_id = None
        self._last_sig = None

        self.polylines = fm.PolylineLayer(polylines=[])
        self.labels = fm.MarkerLayer(markers=[])
        self.map = fm.Map(
            expand=True,
            initial_center=fm.MapLatitudeLongitude(*DEFAULT_CENTER),
            initial_zoom=MAP_INITIAL_ZOOM,
            min_zoom=MAP_MIN_ZOOM,
            max_zoom=MAP_MAX_ZOOM,
            layers=[make_tile_layer(), self.polylines, self.labels],
        )
        self.empty = ft.Container(
            top=12, left=0, right=0, visible=True,
            content=ft.Row([txt("Belum ada riwayat perjalanan", color=MUTED)],
                           alignment=ft.MainAxisAlignment.CENTER),
        )

        # tombol grafik di kanan atas
        self.chart_btn = ft.Container(
            top=12, right=12,
            width=44, height=44, border_radius=22,
            bgcolor=SURFACE,
            alignment=ft.Alignment.CENTER,
            content=ft.IconButton(
                icon=ft.Icons.SHOW_CHART,
                icon_color=ORANGE,
                tooltip="Grafik aktivitas",
                on_click=self._open_chart_dialog,
            ),
        )

        self.view = ft.Container(
            bgcolor=BG, expand=True,
            content=ft.Stack([self.map, self.empty, self.chart_btn], expand=True),
        )

    async def on_enter(self):
        raw_history = HistoryManager.load()
        history = raw_history if isinstance(raw_history, list) else []
        has_history = len(history) > 0
        sig = _history_signature(history)

        need_update = False
        if self.empty.visible != (not has_history):
            self.empty.visible = not has_history
            need_update = True

        if sig != self._last_sig:
            self._last_sig = sig
            self._draw(build_items(history))
            need_update = True

        if need_update:
            try:
                self.view.update()
            except Exception as e:
                print("[map] view.update gagal:", repr(e))

        if has_history:
            first = history[0] if isinstance(history[0], dict) else {}
            entry_id = first.get("id")
            if entry_id != self._latest_id:
                coords = _extract_start_latlon(first)
                if coords is not None:
                    self._latest_id = entry_id
                    try:
                        await self.map.move_to(
                            destination=fm.MapLatitudeLongitude(*coords))
                    except Exception as e:
                        print("[map] move_to gagal:", repr(e))

    async def on_leave(self):
        pass

    def _draw(self, items):
        lines, labels = [], []
        for it in items:
            color = ft.Colors.with_opacity(it["alpha"], ORANGE)
            for seg in it["segments"]:
                coords = []
                for pt in seg:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        try:
                            la, lo = float(pt[0]), float(pt[1])
                            if math.isfinite(la) and math.isfinite(lo):
                                coords.append(fm.MapLatitudeLongitude(la, lo))
                        except (TypeError, ValueError):
                            continue
                if len(coords) >= 2:
                    lines.append(fm.PolylineMarker(
                        coordinates=coords,
                        color=color,
                        stroke_width=it["width"],
                        stroke_cap=ft.StrokeCap.ROUND,
                        stroke_join=ft.StrokeJoin.ROUND,
                    ))
            try:
                la, lo = float(it["anchor"][0]), float(it["anchor"][1])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(la) and math.isfinite(lo):
                labels.append(fm.Marker(
                    coordinates=fm.MapLatitudeLongitude(la, lo),
                    width=140,
                    height=32,
                    content=ft.Container(
                        alignment=ft.Alignment.CENTER,
                        content=ft.Container(
                            content=ft.Text(
                                it["label"],
                                size=11,
                                color="#1A1A1A",
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            bgcolor=ft.Colors.with_opacity(0.9 * it["alpha"], "#FFFFFF"),
                            border_radius=8,
                            padding=ft.Padding.symmetric(horizontal=6, vertical=4),
                            opacity=max(it["alpha"], 0.4),
                        ),
                    ),
                ))
        self.polylines.polylines = lines
        self.labels.markers = labels

    # ---------- Grafik aktivitas ----------
    def _weight(self):
        return valid_weight(getattr(self.ctx, "weight_kg", None))

    def _build_chart(self, stats, metric):
        n = len(stats)
        key = "km" if metric == "km" else "kcal"
        values = [s[key] for s in stats]
        max_y = nice_max(max(values) if values else 0)

        points = [fch.LineChartDataPoint(i, v) for i, v in enumerate(values)]

        # label sumbu X: hitung dari hari ini mundur supaya tidak bertabrakan
        step = 1 if n <= 7 else 5
        bottom_labels = []
        for i, s in enumerate(stats):
            if (n - 1 - i) % step == 0:
                d = s["date"]
                text = f"{d.day} {MONTHS[d.month - 1][:3]}"
                bottom_labels.append(
                    fch.ChartAxisLabel(
                        value=i,
                        label=ft.Container(
                            content=ft.Text(text, size=9, color=MUTED),
                            padding=ft.Padding.only(top=6),
                        ),
                    )
                )

        left_labels = [
            fch.ChartAxisLabel(
                value=max_y * k / 4,
                label=ft.Text(fmt_axis(max_y * k / 4), size=10, color=MUTED),
            )
            for k in range(0, 5)
        ]

        return fch.LineChart(
            data_series=[
                fch.LineChartData(
                    points=points,
                    stroke_width=3,
                    color=ORANGE,
                    curved=True,
                    point=True,
                    below_line_bgcolor=ft.Colors.with_opacity(0.15, ORANGE),
                )
            ],
            min_x=0,
            max_x=max(n - 1, 1),
            min_y=0,
            max_y=max_y,
            horizontal_grid_lines=fch.ChartGridLines(
                interval=max_y / 4,
                color=ft.Colors.with_opacity(0.15, "#FFFFFF"),
                width=1,
            ),
            left_axis=fch.ChartAxis(labels=left_labels, label_size=38),
            bottom_axis=fch.ChartAxis(labels=bottom_labels, label_size=28),
            height=CHART_H,
            expand=False,
        )

    async def _open_chart_dialog(self, e):
        page = self.ctx.page
        raw_history = HistoryManager.load()
        history = raw_history if isinstance(raw_history, list) else []
        weight = self._weight()
        state = {"metric": "km", "days": 7}

        chart_box = ft.Container(height=CHART_H + 10)
        summary = txt("", size=12, color=MUTED)
        unit_label = txt("", size=12, color=MUTED)

        def make_toggle(label, handler):
            b = button(label, handler, bgcolor=GREY)
            b.expand = True
            return b

        async def pick_metric_km(ev):
            state["metric"] = "km"
            refresh()

        async def pick_metric_kcal(ev):
            state["metric"] = "kcal"
            refresh()

        async def pick_7(ev):
            state["days"] = 7
            refresh()

        async def pick_30(ev):
            state["days"] = 30
            refresh()

        async def close(ev):
            page.pop_dialog()

        btn_km = make_toggle("Jarak", pick_metric_km)
        btn_kcal = make_toggle("Kalori", pick_metric_kcal)
        btn_7 = make_toggle("7 hari", pick_7)
        btn_30 = make_toggle("30 hari", pick_30)

        def refresh():
            stats = daily_stats(history, state["days"], weight)
            chart_box.content = self._build_chart(stats, state["metric"])

            total_km = sum(s["km"] for s in stats)
            total_kcal = sum(s["kcal"] for s in stats)
            active = sum(1 for s in stats if s["sessions"] > 0)
            summary.value = (
                f"Total {state['days']} hari: {total_km:.2f} km  •  "
                f"{total_kcal:.0f} kcal  •  {active} hari aktif"
            )
            unit_label.value = (
                "Jarak per hari (km)" if state["metric"] == "km"
                else "Kalori terbakar per hari (kcal)"
            )

            btn_km.bgcolor = ORANGE if state["metric"] == "km" else GREY
            btn_kcal.bgcolor = ORANGE if state["metric"] == "kcal" else GREY
            btn_7.bgcolor = ORANGE if state["days"] == 7 else GREY
            btn_30.bgcolor = ORANGE if state["days"] == 30 else GREY

            for c in (chart_box, summary, unit_label, btn_km, btn_kcal, btn_7, btn_30):
                try:
                    c.update()
                except Exception:
                    pass  # belum terpasang di halaman saat render pertama

        stats0 = daily_stats(history, state["days"], weight)
        chart_box.content = self._build_chart(stats0, state["metric"])
        summary.value = (
            f"Total 7 hari: {sum(s['km'] for s in stats0):.2f} km  •  "
            f"{sum(s['kcal'] for s in stats0):.0f} kcal  •  "
            f"{sum(1 for s in stats0 if s['sessions'] > 0)} hari aktif"
        )
        unit_label.value = "Jarak per hari (km)"
        btn_km.bgcolor = ORANGE
        btn_7.bgcolor = ORANGE

        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                bgcolor=SURFACE,
                title=ft.Text("Aktivitas"),
                content=ft.Container(
                    width=340,
                    content=ft.Column(
                        [
                            ft.Row([btn_km, btn_kcal], spacing=8),
                            ft.Row([btn_7, btn_30], spacing=8),
                            unit_label,
                            chart_box,
                            summary,
                        ],
                        tight=True,
                        spacing=10,
                    ),
                ),
                actions=[button("Tutup", close, bgcolor=GREY)],
            )
        )