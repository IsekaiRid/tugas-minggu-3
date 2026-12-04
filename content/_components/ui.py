"""Warna & helper UI kecil yang dipakai bersama."""
import flet as ft

BG = "#FFF9F0"
CARD = "#F5EBDD"
ACCENT = "#D87945"
ORANGE = "#FF6822"
SOFT_ORANGE = "#E99A62"
TEXT = "#49372D"
MUTED = "#A18D7A"
SOFT = "#B49D87"
ICON_BG = "#FCE2CF"
DIVIDER = "#E8D8C5"
SURFACE = "#F3EDF7"
ERROR = "#B3261E"


def txt(value="", size=14, color=TEXT, weight=None, align=None,
        max_lines=None, **kw):
    return ft.Text(
        value, size=size, color=color, weight=weight, text_align=align,
        max_lines=max_lines,
        overflow=ft.TextOverflow.ELLIPSIS if max_lines else None, **kw,
    )


def card(content, padding=20, radius=22, bgcolor=CARD, **kw):
    return ft.Container(
        content=content, padding=padding, bgcolor=bgcolor,
        border_radius=radius, **kw,
    )


def icon_badge(icon, size=40, icon_size=22, bg=ICON_BG, color=ACCENT, radius=13):
    return ft.Container(
        width=size, height=size, bgcolor=bg, border_radius=radius,
        alignment=ft.Alignment.CENTER,
        content=ft.Icon(icon, size=icon_size, color=color),
    )


def section_label(text):
    return txt(text, size=12, color=ACCENT, weight=ft.FontWeight.BOLD)


def button(text, on_click, bgcolor=ACCENT, color="#FFFFFF", icon=None, expand=False):
    return ft.Button(
        content=text, icon=icon, on_click=on_click,
        bgcolor=bgcolor, color=color, expand=expand,
    )


def outlined_field(label, value="", **kw):
    return ft.TextField(
        label=label, value=value, border_color=DIVIDER,
        focused_border_color=ACCENT, color=TEXT, **kw,
    )


def number_filter():
    return ft.InputFilter(regex_string=r"[0-9.,]*", allow=True)
