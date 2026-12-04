import flet as ft

from content._components.ui import ORANGE, SURFACE

ITEMS = (
    ("Home", "home"),
    ("Map", "map"),
    ("Record", "record"),
    ("Time", "time"),
    ("Profile", "user"),
)


class NavBar:
    """Navbar kustom: ikon PNG (normal/-active) + pil oranye di item aktif."""

    def __init__(self, on_select):
        self.on_select = on_select
        self.active = "Home"
        self._cells = {}

        row = ft.Row(
            [self._make_cell(name, icon) for name, icon in ITEMS],
            alignment=ft.MainAxisAlignment.SPACE_AROUND,
        )
        self.view = ft.Container(
            content=row,
            bgcolor=SURFACE,
            padding=ft.Padding.only(top=10, bottom=10, left=8, right=8),
            border_radius=ft.BorderRadius.only(top_left=24, top_right=24),
            shadow=ft.BoxShadow(blur_radius=8, color=ft.Colors.with_opacity(0.2, "#000000")),
        )
        self.select("Home", notify=False)

    def _make_cell(self, name, icon):
        img = ft.Image(src=f"icon/{icon}.png", width=24, height=24)
        pill = ft.Container(
            content=img, padding=ft.Padding.symmetric(horizontal=20, vertical=4),
            border_radius=16,
        )
        label = ft.Text(name, size=12, font_family="Custard", color="#1A1A1A")
        cell = ft.Container(
            content=ft.Column([pill, label], spacing=2,
                              horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            expand=True,
            on_click=lambda e, n=name: self.on_select(n),
        )
        self._cells[name] = (icon, img, pill, label)
        return cell

    def select(self, name, notify=True):
        self.active = name
        for n, (icon, img, pill, label) in self._cells.items():
            on = n == name
            img.src = f"icon/{icon}{'-active' if on else ''}.png"
            pill.bgcolor = ft.Colors.with_opacity(0.18, ORANGE) if on else None
            label.color = ORANGE if on else "#1A1A1A"
        if notify and self.view.page:
            self.view.update()
