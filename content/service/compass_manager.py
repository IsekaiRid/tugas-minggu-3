import math
import threading

from kivy.utils import platform

_DIRS = (
    "Utara", "Timur Laut", "Timur", "Tenggara",
    "Selatan", "Barat Daya", "Barat", "Barat Laut",
)

SMOOTH = 0.25  # 0..1, makin kecil makin halus


class CompassManager:

    _lock = threading.Lock()

    _sm = None
    _sensor = None
    _listener = None
    _running = False

    _sin = 0.0
    _cos = 0.0
    _has_value = False

    # ------------------------------------------------------------

    @classmethod
    def _make_listener(cls):
        from jnius import PythonJavaClass, java_method

        class _Listener(PythonJavaClass):

            __javainterfaces__ = [
                "android/hardware/SensorEventListener"
            ]
            __javacontext__ = "app"

            @java_method("(Landroid/hardware/SensorEvent;)V")
            def onSensorChanged(self, event):
                try:
                    cls._on_values(list(event.values))
                except Exception as e:
                    print("[compass] callback error:", repr(e))

            @java_method("(Landroid/hardware/Sensor;I)V")
            def onAccuracyChanged(self, sensor, accuracy):
                pass

        return _Listener()

    @classmethod
    def _on_values(cls, v):

        if len(v) < 3:
            return

        x, y, z = v[0], v[1], v[2]

        w = (
            v[3] if len(v) > 3
            else math.sqrt(max(0.0, 1.0 - x * x - y * y - z * z))
        )

        # elemen rotation matrix (device -> dunia: x=timur, y=utara, z=atas)
        r01 = 2 * (x * y - z * w)
        r11 = 1 - 2 * (x * x + z * z)
        r21 = 2 * (y * z + x * w)

        if abs(r21) < 0.7:
            # HP rebah / agak miring: pakai sumbu atas HP
            azimuth = math.atan2(r01, r11)
        else:
            # HP ditegakkan: pakai arah kamera belakang (-z)
            r02 = 2 * (x * z + y * w)
            r12 = 2 * (y * z - x * w)
            azimuth = math.atan2(-r02, -r12)

        # low-pass pada sin/cos supaya tidak loncat di 359 -> 0
        if not cls._has_value:
            cls._sin = math.sin(azimuth)
            cls._cos = math.cos(azimuth)
            cls._has_value = True
        else:
            cls._sin += SMOOTH * (math.sin(azimuth) - cls._sin)
            cls._cos += SMOOTH * (math.cos(azimuth) - cls._cos)

    # ------------------------------------------------------------

    @classmethod
    def start(cls):

        if platform != "android":
            return

        with cls._lock:

            if cls._running:
                return

            try:
                from android import mActivity
                from jnius import autoclass, cast

                Context = autoclass("android.content.Context")
                Sensor = autoclass("android.hardware.Sensor")
                SensorManager = autoclass(
                    "android.hardware.SensorManager"
                )

                sm = cast(
                    "android.hardware.SensorManager",
                    mActivity.getSystemService(Context.SENSOR_SERVICE)
                )

                sensor = sm.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)

                if sensor is None:
                    print("[compass] sensor rotation vector tidak ada")
                    return

                listener = cls._make_listener()

                # 3 argumen: (SensorEventListener, Sensor, int)
                ok = sm.registerListener(
                    listener,
                    sensor,
                    SensorManager.SENSOR_DELAY_UI
                )

                if not ok:
                    print("[compass] registerListener gagal")
                    return

                cls._sm = sm
                cls._sensor = sensor
                cls._listener = listener  # wajib disimpan agar tidak di-GC
                cls._running = True

            except Exception as e:
                print("[compass] start error:", repr(e))

    @classmethod
    def stop(cls):

        with cls._lock:

            if not cls._running:
                return

            sm, sensor, listener = cls._sm, cls._sensor, cls._listener

            cls._running = False
            cls._sm = cls._sensor = cls._listener = None
            cls._has_value = False

            try:
                # SELALU 2 argumen. Versi 1 argumen memilih overload
                # SensorListener (deprecated) -> JNI abort / SIGABRT.
                sm.unregisterListener(listener, sensor)

            except Exception as e:
                print("[compass] stop error:", repr(e))

    # ------------------------------------------------------------

    @classmethod
    def heading(cls):

        if not cls._has_value:
            return None

        return (math.degrees(math.atan2(cls._sin, cls._cos)) + 360) % 360

    @staticmethod
    def label(heading):

        if heading is None:
            return ""

        return _DIRS[int((heading + 22.5) // 45) % 8]