"""Exercise reference archive: browsable grid of catalog exercises with guides."""

from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from time import perf_counter
from kivy.uix.label import Label
from kivy.uix.widget import Widget
from kivy.graphics import Color, Rectangle, Line
from kivy.metrics import dp
from kivy.clock import Clock

from curriculum import EXERCISES
from guitar_guides import DRILLS, chord_catalog, chord_name
from .guitar_diagram import GuitarDiagram
from .guide_player import GALLERY, DEMOS, available, demo_thumbnail
from . import theme
from . import sounds
from . import fx
from coach_ui.appearance import state as appearance

_PAGE_SIZE = 12


def demo_catalog(app):
    for clip, index, title in GALLERY:
        if available(clip):
            category = '图解' if clip in ('scale', 'chords') else '电吉他实拍'
            yield dict(name_zh=title, key=f'drill-{index}', clip=clip, category=category,
                       terms=f'动图 {title} {category} {DRILLS[index][1]}',
                       open=lambda i=index, name=clip: app.open_drill(i, clip=name))


def catalog(app, chords):
    if chords:
        for chord in chord_catalog():
            name = chord_name(chord)
            yield dict(name_zh=name, key='chords', category=chord['key'],
                       terms=f"{name} {chord['key']} {chord['suffix']}", chord=chord,
                       open=lambda item=chord: app.open_chord(item))
    else:
        for item in EXERCISES:
            yield dict(name_zh=item.name, key=item.key, category='每日', terms=item.name,
                       open=lambda item=item: app.open_exercise(item))
        for i, (category, title, _, _) in enumerate(DRILLS):
            yield dict(name_zh=title, key=f'drill-{i}', category=category, terms=f'{title} {category}',
                       open=lambda index=i: app.open_drill(index))


class ArchiveCard(Widget):
    """Tappable exercise tile showing thumbnail + name, opens the detail popup."""

    def __init__(self, exercise, **kwargs):
        super().__init__(size_hint=(1, None), height=dp(132), **kwargs)
        self._exercise = exercise
        self._pressed = False
        with self.canvas.before:
            self._bg_color = Color(*theme.METAL_DARK)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            self._edge_color = Color(*theme.BORDER)
            self._edge = Line(rectangle=(*self.pos, *self.size), width=dp(0.8))
        self.bind(pos=self._draw, size=self._draw)
        fx.surface(self, 'panel', theme.VFD_CYAN, cut=6)
        # Keep the interactive orange focus outline above the new surface.
        with self.canvas.after:
            self._focus_color = Color(1, 0.333, 0, 0)
            self._focus_edge = Line(rectangle=(*self.pos, *self.size), width=dp(1))

        box = BoxLayout(orientation="vertical", padding=[dp(7), dp(6)], spacing=dp(3))
        self._box = box
        self.add_widget(box)

        chord = exercise.get('chord')
        options = dict(chord=exercise['name_zh'], position=chord['positions'][0]) if chord else {}
        box.add_widget(demo_thumbnail(exercise['clip']) if 'clip' in exercise
                       else GuitarDiagram(exercise['key'], compact=True, **options))

        name = Label(text=exercise["name_zh"], color=theme.TEXT_PRIMARY,
                     font_size=dp(11), bold=True, halign="left", valign="middle",
                     size_hint_y=None, height=dp(18))
        name.bind(size=name.setter("text_size"))
        box.add_widget(name)

        eq = exercise['category']
        if 'clip' not in exercise and not chord and any(available(c) for c in DEMOS.get(exercise['key'], ())):
            eq += ' · 动图'
        tag = Label(text=eq, color=theme.VFD_CYAN, font_size=dp(9),
                    halign="left", valign="middle", size_hint_y=None, height=dp(14))
        tag.bind(size=tag.setter("text_size"))
        box.add_widget(tag)

        appearance.bind(enhanced=self._apply_theme)
        self._apply_theme()

    def _apply_theme(self, *_):
        self._box.padding = [dp(7), dp(6)] if appearance.enhanced else [dp(4), dp(4)]
        self._box.spacing = dp(3 if appearance.enhanced else 2)

    def _draw(self, *_):
        self._focus_edge.rectangle = (*self.pos, *self.size)
        self._focus_color.a = 1 if self._pressed else 0
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._edge.rectangle = (*self.pos, *self.size)
        self._box.pos = self.pos
        self._box.size = self.size
        if self._pressed:
            self._bg_color.rgba = theme.PANEL_RAISED
            self._edge_color.rgba = theme.VFD_ORANGE
        else:
            self._bg_color.rgba = theme.METAL_DARK
            self._edge_color.rgba = theme.BORDER

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            touch.grab(self)
            self._pressed = True
            self._draw()
            return True
        return super().on_touch_down(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self._pressed = False
            self._draw()
            if self.collide_point(*touch.pos):
                sounds.play_click()
                self._exercise['open']()
            return True
        return super().on_touch_up(touch)


class ArchivePanel(BoxLayout):
    def __init__(self, app, chords=False, **kwargs):
        super().__init__(orientation="vertical", spacing=dp(8),
                         padding=[dp(theme.PAGE_MARGIN)] * 4, **kwargs)
        self.chords = chords
        self.app = app
        self._catalog = None
        self._clips = [] if chords else list(demo_catalog(app))
        categories = list('CDEFGAB') if chords else ['每日', *dict.fromkeys(item[0] for item in DRILLS)]
        self._filters = [('', '全部')] + [(name, name) for name in categories]
        self._active_filter = ""
        self._search_ev = None
        self._render_signature = None
        self._build_event = None
        self._pending_rows = []
        self._page = 0
        fx.chassis(self)

        header = BoxLayout(size_hint_y=None, height=dp(26))
        title_text = 'CHORDS / 和弦指法库' if chords else 'ARCHIVE / 练习资料馆'
        title = Label(text=f"[color=ff9d24][b]{title_text}[/b][/color]",
                      markup=True, color=theme.TEXT_PRIMARY,
                      font_size=dp(theme.FONT_H3), bold=True,
                      halign="left", valign="middle", size_hint_x=1)
        title.bind(size=title.setter("text_size"))
        header.add_widget(title)
        self._count = Label(text="", color=theme.VFD_CYAN, font_size=dp(theme.FONT_CAPTION),
                            bold=True, halign="right", valign="middle",
                            size_hint_x=None, width=dp(90))
        self._count.bind(size=self._count.setter("text_size"))
        header.add_widget(self._count)
        self.add_widget(header)

        search_row = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(6))
        inp = TextInput(text="", hint_text="搜索名称 / 分类", multiline=False,
                        font_size=dp(theme.FONT_BODY),
                        background_normal="", background_active="",
                        background_color=theme.DISPLAY_GLASS,
                        foreground_color=theme.TEXT_PRIMARY,
                        hint_text_color=theme.TEXT_MUTED,
                        cursor_color=theme.VFD_CYAN, padding=(dp(10), dp(8)))
        inp.bind(text=self._on_search_text)
        self._search = inp
        search_row.add_widget(inp)
        self.add_widget(search_row)

        filter_bar = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(4))
        self._filter_btns = {}
        if self._clips:
            gallery = self._make_filter_btn(f'动图 {len(self._clips)}', '动图')
            gallery.size_hint_x = None
            gallery.width = dp(72)
            self._filter_btns['动图'] = gallery
            search_row.add_widget(gallery)
        for value, label in self._filters:
            btn = self._make_filter_btn(label, value)
            self._filter_btns[value] = btn
            filter_bar.add_widget(btn)
        self.add_widget(filter_bar)

        scroll = ScrollView(do_scroll_x=False)
        self._scroll = scroll
        grid = GridLayout(cols=3, spacing=dp(6), size_hint=(1, None), padding=[dp(2), dp(2)])
        self._grid = grid
        grid.bind(minimum_height=grid.setter("height"))
        scroll.add_widget(grid)
        self.add_widget(scroll)

        pager = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(6))
        self._prev = Button(text='上一页', background_normal='', background_color=theme.PANEL_RAISED)
        self._next = Button(text='下一页', background_normal='', background_color=theme.PANEL_RAISED)
        self._page_label = Label(text='—', color=theme.VFD_CYAN, font_size=dp(theme.FONT_CAPTION))
        self._prev.bind(on_release=lambda _: self._change_page(-1))
        self._next.bind(on_release=lambda _: self._change_page(1))
        pager.add_widget(self._prev)
        pager.add_widget(self._page_label)
        pager.add_widget(self._next)
        self.add_widget(pager)
        self._prev.disabled = self._next.disabled = True

    def _change_page(self, step):
        if self._search_ev is None:
            self._page = max(0, self._page + step)
        self._refresh()

    def _make_filter_btn(self, label, value):
        btn = Button(text=label, size_hint_x=1, height=dp(30),
                     background_normal="", background_color=theme.METAL_DARK,
                     color=theme.TEXT_SECONDARY, font_size=dp(theme.FONT_CAPTION), bold=True)
        with btn.canvas.before:
            Color(*theme.BORDER_DIM)
            btn._edge = Line(rectangle=(0, 0, 0, 0), width=dp(0.8))
        btn.bind(pos=lambda w, _: setattr(w._edge, "rectangle", (w.x, w.y, w.width, w.height)),
                 size=lambda w, _: setattr(w._edge, "rectangle", (w.x, w.y, w.width, w.height)))
        btn.bind(on_release=lambda _b, v=value: self._set_filter(v))
        return btn

    def _set_filter(self, value):
        if value == '动图' and self._active_filter == value:
            value = ''
        elif value == '动图':
            self._search.text = ''
        if self._active_filter == value:
            return
        self._active_filter = value
        self._page = 0
        for v, btn in self._filter_btns.items():
            active = v == value
            btn.background_color = theme.VFD_ORANGE if active else theme.METAL_DARK
            btn.color = theme.CHASSIS if active else theme.TEXT_SECONDARY
        sounds.play_click()
        self._refresh()

    def _on_search_text(self, _instance, _text):
        self._page = 0
        if self._search_ev:
            Clock.unschedule(self._search_ev)
        self._search_ev = Clock.schedule_once(lambda _dt: self._refresh(), 0.25)

    def _refresh(self):
        if self._search_ev is not None:
            self._search_ev.cancel()
            self._search_ev = None
        if self._catalog is None:
            self._catalog = list(catalog(self.app, self.chords))
        query = self._search.text.strip().casefold().replace('♯', '#').replace('♭', 'b')
        if self._active_filter == '动图' or (self._clips and query == '动图' and not self._active_filter):
            matches = [item for item in self._clips if query in item['terms'].casefold()]
        else:
            matches = [item for item in self._catalog if query in item['terms'].casefold() and
                       (not self._active_filter or (item['category'][:1] if self.chords else item['category']) == self._active_filter)]
        if query:
            matches.sort(key=lambda entry: entry['name_zh'].casefold() != query)
        total = len(matches)
        page_count = (total + _PAGE_SIZE - 1) // _PAGE_SIZE
        self._page = min(self._page, max(0, page_count - 1))
        rows = matches[self._page * _PAGE_SIZE:(self._page + 1) * _PAGE_SIZE]
        self._count.text = f"{total} ITEMS"
        self._page_label.text = f'{self._page + 1} / {page_count}' if total else '0 / 0'
        self._prev.disabled = self._page == 0
        self._next.disabled = self._page + 1 >= page_count
        # Include ordering and visible metadata so completed exercises can still
        # reorder common entries while unchanged visits preserve every widget.
        signature = (query, self._active_filter, self._page, tuple(ex['name_zh'] for ex in rows))
        if signature == self._render_signature:
            return
        self._render_signature = signature
        if self._build_event is not None:
            self._build_event.cancel()
            self._build_event = None
        self._grid.clear_widgets()
        self._scroll.scroll_y = 1
        self._pending_rows = list(rows)
        self._build_index = 0
        if rows:
            self._build_batch(0)
            if self._build_index < len(rows):
                self._build_event = Clock.schedule_interval(self._build_batch, 0)
        if not rows:
            msg = "NO ENTRIES / 无匹配资料"
            empty = Label(text=msg, color=theme.TEXT_MUTED,
                          font_size=dp(theme.FONT_BODY), size_hint_y=None,
                          height=dp(160), halign="center", valign="middle")
            self._grid.add_widget(empty)

    def _build_batch(self, _dt):
        """Build only the selected page and bound widget work per frame."""
        started = perf_counter()
        count = 0
        while self._build_index < len(self._pending_rows):
            ex = self._pending_rows[self._build_index]
            self._grid.add_widget(ArchiveCard(ex))
            self._build_index += 1
            count += 1
            if count >= 6 or perf_counter() - started >= 0.004:
                break
        if self._build_index >= len(self._pending_rows):
            self._build_event = None
            return False
        return True
