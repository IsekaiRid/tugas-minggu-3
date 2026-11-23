import importlib

from kivy.lang import Builder
from kivymd.uix.floatlayout import MDFloatLayout
from kivymd.uix.screenmanager import MDScreenManager

from content._components.Navbar import NavBar
from content.page.Home.page import Home
from content.util.paths import Paths

LAZY_SCREENS = {
    "Map": ("content.page.Map.page", "Map"),
    "Record": ("content.page.Record.page", "Record"),
    "Time": ("content.page.Time.page", "Time"),
    "Profile": ("content.page.Profile.page", "Profile"),
}


class LazyScreenManager(MDScreenManager):
    def get_screen(self, name):
        if name in LAZY_SCREENS and not self._is_loaded(name):
            self._load(name)

        return super().get_screen(name)

    def _is_loaded(self, name):
        return name in self.screen_names

    def _load(self, name):
        module_path, class_name = LAZY_SCREENS[name]

        module = importlib.import_module(module_path)
        screen_class = getattr(module, class_name)

        self.add_widget(screen_class(name=name))


class Manager(MDFloatLayout):

    def open_tab(self, name):
        manager = self.ids.screen_manager

        if name in LAZY_SCREENS or manager.has_screen(name):
            manager.current = name


Builder.load_file(Paths.file("page", "Manager", "page.kv"))