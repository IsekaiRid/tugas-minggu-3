"""Pengingat makan memakai notifikasi lokal terjadwal (flet-notifications).

Pengganti AlarmClock intent di versi Kivy. Notifikasi berulang setiap hari
pada jam yang sama (DateTimeComponents.TIME) dan dipulihkan otomatis setelah
reboot oleh plugin.
"""
import zlib
from datetime import datetime, timedelta

import flet_notifications as fn

CHANNEL_ID = "jagjag_meal"


class AlarmManager:
    notifications = None  # diisi App saat start

    @staticmethod
    def label(name, hhmm):
        return f"Waktunya makan: {name} ({hhmm})"

    @staticmethod
    def notif_id(name, hhmm) -> int:
        return zlib.crc32(f"{name}|{hhmm}".encode("utf-8")) & 0x7FFFFFFF

    @staticmethod
    def next_occurrence(hhmm, now=None) -> datetime:
        now = now or datetime.now()
        hour, minute = map(int, hhmm.split(":"))
        when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if when <= now:
            when += timedelta(days=1)
        return when

    @classmethod
    def _options(cls):
        return fn.NotificationOptions(
            android=fn.AndroidOptions(
                channel=fn.NotificationChannel(
                    id=CHANNEL_ID,
                    name="Pengingat makan",
                    description="Pengingat jadwal makan harian",
                    importance=fn.AndroidImportance.HIGH,
                ),
                priority=fn.AndroidPriority.HIGH,
            )
        )

    @classmethod
    async def schedule(cls, name, times) -> bool:
        svc = cls.notifications
        if svc is None:
            return False

        try:
            exact = await svc.can_schedule_exact_alarms()
        except Exception:
            exact = False
        mode = (fn.AndroidScheduleMode.EXACT_ALLOW_WHILE_IDLE if exact
                else fn.AndroidScheduleMode.INEXACT_ALLOW_WHILE_IDLE)

        ok = True
        for hhmm in times:
            try:
                await svc.schedule(
                    cls.notif_id(name, hhmm),
                    when=cls.next_occurrence(hhmm),
                    title="Waktunya makan",
                    body=cls.label(name, hhmm),
                    match_components=fn.DateTimeComponents.TIME,
                    options=cls._options(),
                    schedule_mode=mode,
                )
            except Exception as e:
                print(f"[alarm] gagal jadwal {name} {hhmm}:", repr(e))
                ok = False
        return ok

    @classmethod
    async def cancel(cls, name, times) -> bool:
        svc = cls.notifications
        if svc is None:
            return False
        ok = True
        for hhmm in times:
            try:
                await svc.cancel(cls.notif_id(name, hhmm))
            except Exception as e:
                print(f"[alarm] gagal batal {name} {hhmm}:", repr(e))
                ok = False
        return ok
