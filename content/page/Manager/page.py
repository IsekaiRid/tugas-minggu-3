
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

    def is_loaded(self, name):
        return name in self.screen_names

    def load_screen(self, name):
        if self.is_loaded(name):
            return self.get_screen(name)

        config = LAZY_SCREENS.get(name)

        if config is None:
            raise ValueError(f"Screen tidak terdaftar: {name}")

        module_path, class_name = config

        module = importlib.import_module(module_path)
        screen_class = getattr(module, class_name)

        screen = screen_class(name=name)
        self.add_widget(screen)

        return screen

    def open_screen(self, name):
        if name == self.current:
            return

        if name in LAZY_SCREENS:
            self.load_screen(name)

        elif not self.has_screen(name):
            raise ValueError(f"Screen tidak ditemukan: {name}")

        self.current = name


class Manager(MDFloatLayout):

    def open_tab(self, name):
        self.ids.screen_manager.open_screen(name)


Builder.load_file(
    Paths.file("page", "Manager", "page.kv")
)
