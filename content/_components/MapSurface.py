import os

from kivy.lang import Builder
from kivy.properties import NumericProperty
from kivy_garden.mapview import MapMarker, MapView

from content.util.paths import Paths

Builder.load_file(Paths.file("_components", "MapSurface.kv"))


class TrackHumanMarker(MapMarker):
    rot = NumericProperty(0)

    def __init__(self, **kwargs):
        kwargs.setdefault("anchor_x", 0.5)
        kwargs.setdefault("anchor_y", 0.5)
        kwargs.setdefault("source", Paths.asset("icon", "track.png"))
        super().__init__(**kwargs)


# Alias KV untuk mempertahankan nama lama tanpa menduplikasi class marker.
TrackHumanPoin = TrackHumanMarker


class MapSurface(MapView):
    """MapView tunggal yang dipakai bersama oleh layar Map dan Record."""

    bearing = NumericProperty(0)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._cache_dir = None
        self._active_layer = None
        self.human_marker = TrackHumanMarker(size=(24, 24), lat=-6.9175, lon=107.6191)

        self.bind(
            zoom=self._geometry_changed,
            lat=self._geometry_changed,
            lon=self._geometry_changed,
            size=self._geometry_changed,
        )

    def _geometry_changed(self, *_):
        if self._active_layer is not None:
            reposition = getattr(self._active_layer, "reposition", None)
            if reposition is not None:
                reposition()

    def prepare(self, cache_root):
        if self._cache_dir is None:
            self._cache_dir = os.path.join(cache_root, "map_cache")
            os.makedirs(self._cache_dir, exist_ok=True)
            self.map_source.cache_dir = self._cache_dir

        self.zoom = max(10, min(17, self.zoom))

    def set_active_layer(self, layer):
        if self._active_layer is not None:
            try:
                self.remove_widget(self._active_layer)
            except Exception:
                pass

        self._active_layer = layer

        if layer is not None:
            self.add_widget(layer)

    def show_human_marker(self, visible=True):
        marker_parent = self.human_marker.parent

        if visible and marker_parent is not self:
            self.add_widget(self.human_marker)
        elif not visible and marker_parent is self:
            self.remove_widget(self.human_marker)

    def set_human_position(self, lat, lon):
        self.human_marker.lat = lat
        self.human_marker.lon = lon

    def set_human_heading(self, heading):
        self.human_marker.rot = -heading
