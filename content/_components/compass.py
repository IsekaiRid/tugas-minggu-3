import math

import flet as ft

from content._components.ui import ORANGE, button

NEEDLE, IDLE = "#CA1111", "#9E9E9E"


class Compass:
    def __init__(self, on_toggle, right=12, top=16):
        self.follow = False
        self._on_toggle = on_toggle
        self.icon = ft.Icon(ft.Icons.NAVIGATION, size=34, color=NEEDLE,
                            rotate=ft.Rotate(angle=0))
        dial = ft.Container(
            width=56, height=56, border_radius=28,
            bgcolor=ft.Colors.with_opacity(0.9, "#FFFFFF"),
            alignment=ft.Alignment.CENTER, content=self.icon)
        self.btn = button("North-up", self._pressed, bgcolor=IDLE)
        self.btn.width = 120
        self.view = ft.Column([dial, self.btn], right=right, top=top, spacing=12,
                              horizontal_alignment=ft.CrossAxisAlignment.END)

    def set_follow(self, on):
        self.follow = on
        self.btn.content = "Heading-up" if on else "North-up"
        self.btn.bgcolor = ORANGE if on else IDLE

    def rotate(self, heading_deg, update=True):
        sign = -1 if self.follow else 1
        self.icon.rotate = ft.Rotate(angle=sign * math.radians(heading_deg or 0))
        if update:
            self.icon.update()

    async def _pressed(self, e):
        self.set_follow(not self.follow)
        self.btn.update()
        await self._on_toggle(self.follow)