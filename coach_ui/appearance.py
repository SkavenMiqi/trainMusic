from kivy.event import EventDispatcher
from kivy.properties import BooleanProperty, NumericProperty
from pathlib import Path


class Appearance(EventDispatcher):
    enhanced = BooleanProperty(True)
    font_scale = NumericProperty(1.0)

    def load(self, directory):
        self.path = Path(directory) / 'coach-appearance.txt'
        try:
            self.enhanced = self.path.read_text(encoding='utf-8') != 'classic'
        except OSError:
            self.enhanced = True

    def select(self, name):
        self.path.write_text(name, encoding='utf-8')
        self.enhanced = name != 'classic'


state = Appearance()
