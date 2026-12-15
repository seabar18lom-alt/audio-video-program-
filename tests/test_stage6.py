"""v0.11: six new templates (실전 노래방, 글래스 플레이어, 고급 LP, 보케, 먹물, 레터박스).

The checks are pixel checks on real frames plus the contracts the new templates
depend on:

* the 30 templates that existed in v0.10 keep their keys and layouts,
* 실전 노래방 really alternates its two bottom rows from `line_index`,
* the studio preview and the export draw exactly the same frame (the row index
  has to travel through both paths),
* the glass player's blur is cached instead of being recomputed per frame,
* every new template survives 4 frame ratios, all 13 colour themes, a missing
  background photo, an extreme dim, and a very long Korean/Japanese/English lyric.
"""
import os
import time
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtGui import QImage, QGuiApplication
    from PySide6.QtWidgets import QApplication
    from lyricsync import video, renderers
    from lyricsync.template_catalog import (CATALOG, COLOR_THEMES, FAMILIES, LAYOUT_LABELS,
                                            STYLE_MAP, STYLES)
    QT = True
except ImportError:  # Machines without the UI packages skip instead of erroring.
    QT = False

NEW = {
    'realkaraoke': 'karaoke',
    'glassplayer': 'lyriccard',
    'lpplayer': 'visualizer',
    'bokeh': 'motion',
    'ink': 'fade',
    'letterbox': 'fade',
}

# Every key the app shipped in v0.10, with the layout it has always drawn with.
V010 = {
    'midnight': 'center', 'paper': 'center', 'editorial': 'left', 'spotlight': 'center',
    'cinema': 'bottom', 'subbar': 'bottom',
    'neon': 'frame', 'nightline': 'bottom', 'mint': 'frame', 'filmframe': 'frame',
    'noraebang': 'karaoke', 'singalong': 'dualline', 'glow': 'glow',
    'ytlyrics': 'lyricscard', 'ytsoft': 'lyricscard', 'ytcinema': 'lyricscard',
    'vinyl': 'split', 'gallery': 'split', 'cover': 'split', 'ocean': 'left',
    'spectrum': 'spectrum', 'vinylspin': 'vinyl', 'cassette': 'cassette', 'rings': 'rings',
    'ember': 'poster', 'rose': 'poster', 'letter': 'bottom', 'premiere': 'poster',
    'credits': 'left', 'focus': 'focus',
}

RATIOS = ('가로 HD · 1280×720', '세로 쇼츠 · 720×1280', '정사각 · 1080×1080',
          '세로 4:5 · 1080×1350')
THUMB_RATIOS = ('가로 HD · 1280×720', '세로 쇼츠 · 720×1280', '정사각 · 1080×1080',
                '세로 4:5 · 1080×1350')

ROWS = [dict(start=1.0, end=2.0, text='지나간 계절'),
        dict(start=2.4, end=3.4, text='노래가 되는 순간'),
        dict(start=4.0, end=5.2, text='다시 너를 부르는 밤')]

KOREAN_LONG = '아주 긴 한국어 가사가 한 화면 안에서 줄을 바꾸며 끝까지 보여야 합니다 ' * 4
JAPANESE_LONG = 'とても長い日本語の歌詞が画面の外にはみ出さずに表示されます ' * 4
ENGLISH_LONG = ('a very long english lyric line has to wrap inside the frame instead of '
                'running off the edge of the picture ') * 3


def changed(first, second, threshold=28):
    """Pixels that actually differ between two frames."""
    first = first.convertToFormat(QImage.Format_RGB32)
    second = second.convertToFormat(QImage.Format_RGB32)
    found = []
    for y in range(0, first.height(), 2):
        for x in range(0, first.width(), 2):
            a, b = first.pixel(x, y), second.pixel(x, y)
            gap = abs(((a >> 16) & 255)-((b >> 16) & 255)) \
                + abs(((a >> 8) & 255)-((b >> 8) & 255)) + abs((a & 255)-(b & 255))
            if gap > threshold:
                found.append((x, y))
    return found


def ink_share(image):
    """How many sampled pixels are neither the flat background nor pure black."""
    image = image.convertToFormat(QImage.Format_RGB32)
    total = 0
    for y in range(0, image.height(), 3):
        for x in range(0, image.width(), 3):
            rgb = image.pixel(x, y)
            total += ((rgb >> 16) & 255) + ((rgb >> 8) & 255) + (rgb & 255)
    return total/(image.width()*image.height()/9*3)


def bright_photo(width=400, height=225, colour=0xffd8c8a0):
    picture = QImage(width, height, QImage.Format_RGB32)
    picture.fill(colour)
    return picture


def options_for(key, **extra):
    base = dict(template=key, title='푸른 밤', artist='HAYEON')
    base.update(extra)
    return video.settings(base)


def frame(key, text='노래가 되는 순간', progress=.5, adjacent=('지나간 계절', '다음 가사'),
          picture=None, line_index=0, **extra):
    return video.render_frame(text, options_for(key, **extra), picture, progress, adjacent,
                              None, 2.4, None, 1.0, '', 1.0, False, None, line_index)


@unittest.skipUnless(QT, 'PySide6 required for template tests')
class NewTemplateCatalog(unittest.TestCase):
    """The six new keys, their families, and the 30 keys that must not move."""

    def test_the_six_new_templates_are_where_the_brief_puts_them(self):
        for key, style in NEW.items():
            self.assertIn(key, CATALOG, key)
            self.assertEqual(CATALOG[key]['style'], style, key)
            self.assertEqual(STYLE_MAP[key], style, key)
            self.assertEqual(CATALOG[key]['layout'], key, key)
            self.assertIn(key, FAMILIES[style], key)
            self.assertIn(CATALOG[key]['layout'], LAYOUT_LABELS, key)

    def test_every_v010_template_keeps_its_key_and_layout(self):
        for key, layout in V010.items():
            self.assertIn(key, CATALOG, key)
            self.assertEqual(CATALOG[key]['layout'], layout, key)
        self.assertEqual(set(CATALOG), set(V010) | set(NEW))

    def test_every_new_layout_has_a_renderer(self):
        for key in NEW:
            layout = CATALOG[key]['layout']
            self.assertIn(layout, renderers.RENDERERS, layout)
            self.assertTrue(callable(renderers.renderer_for(layout)), layout)

    def test_the_families_list_every_template_once(self):
        listed = [key for family in STYLES for key in FAMILIES[family]]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(set(listed), set(CATALOG))
        for key, style in NEW.items():
            self.assertEqual(CATALOG[key]['style'], style)

    def test_the_new_colours_are_readable_on_their_own_palette(self):
        def rgb(value):
            return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
        for key in NEW:
            design = CATALOG[key]
            gap = sum(abs(a-b) for a, b in zip(rgb(design['ink']), rgb(design['background'])))
            self.assertGreater(gap, 200, f'{key}: 글자와 배경 대비가 너무 낮습니다')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class RealKaraokeRows(unittest.TestCase):
    """실전 노래방: the two bottom rows alternate and the next lyric waits."""

    @classmethod
    def setUpClass(cls):
        # The studio preview is checked here too, and a QWidget needs QApplication.
        cls.app = QApplication.instance() or QApplication([])
        cls.width, cls.height = video.SIZES['가로 HD · 1280×720']
        row = int(cls.height*.112)
        upper_top = int(cls.height*.700)
        lower_top = upper_top+row+int(cls.height*.014)
        cls.upper = (0, upper_top, cls.width, upper_top+row)
        cls.lower = (0, lower_top, cls.width, lower_top+row)

    def rows_of(self, key, index, progress=.6, adjacent=('', '')):
        empty = frame(key, progress=0.0, adjacent=adjacent, line_index=index)
        filled = frame(key, progress=progress, adjacent=adjacent, line_index=index)
        return changed(empty, filled)

    def test_an_even_line_sings_in_the_upper_left_row(self):
        points = self.rows_of('realkaraoke', 0)
        self.assertGreater(len(points), 150, 'the first line has to fill its letters')
        self.assertTrue(all(self.upper[1] <= y < self.upper[3] for _x, y in points),
                        'line 0 belongs to the upper row')
        self.assertLess(min(x for x, _ in points), self.width*.12, 'the upper row is left aligned')

    def test_an_odd_line_sings_in_the_lower_right_row(self):
        points = self.rows_of('realkaraoke', 1)
        self.assertGreater(len(points), 150)
        self.assertTrue(all(self.lower[1] <= y < self.lower[3] for _x, y in points),
                        'line 1 belongs to the lower row')
        self.assertGreater(min(x for x, _ in points), self.width*.30,
                           'the lower row is right aligned')

    def test_the_next_lyric_waits_in_the_other_row(self):
        for index in (0, 1):
            with self.subTest(line=index):
                points = changed(frame('realkaraoke', adjacent=('', ''), line_index=index),
                                 frame('realkaraoke', adjacent=('', '다음 가사'), line_index=index))
                self.assertGreater(len(points), 100, 'the next line must be previewed')
                band = self.lower if index == 0 else self.upper
                self.assertTrue(all(band[1] <= y < band[3] for _x, y in points),
                                'the preview belongs to the row that is not singing')

    def test_the_two_rows_never_swap_places(self):
        # The upper row is always the left-aligned one, whatever the line number.
        for index in range(4):
            with self.subTest(line=index):
                points = self.rows_of('realkaraoke', index, progress=.75)
                self.assertGreater(len(points), 100)
                upper_used = all(self.upper[1] <= y < self.upper[3] for _x, y in points)
                lower_used = all(self.lower[1] <= y < self.lower[3] for _x, y in points)
                self.assertEqual(upper_used, index % 2 == 0, 'even lines sing in the upper row')
                self.assertEqual(lower_used, index % 2 == 1, 'odd lines sing in the lower row')
                if index % 2 == 0:
                    self.assertLess(min(x for x, _ in points), self.width*.12)
                else:
                    self.assertGreater(min(x for x, _ in points), self.width*.30)

    def test_the_segment_plan_carries_the_line_index(self):
        plan = video.segment_plan(video.timeline(ROWS, 6.0), ROWS, CATALOG['realkaraoke'])
        index = [(item['text'], item['line_index']) for item in plan]
        # A gap carries the row of the line that is coming; after the last lyric
        # the line just sung stays, so its own row number stays with it.
        self.assertEqual(index, [('', 0), ('지나간 계절', 0), ('', 1), ('노래가 되는 순간', 1),
                                 ('', 2), ('다시 너를 부르는 밤', 2), ('', 2)])
        # A card gets no row number beyond the one it shows, but the plan is
        # shared, so every layout can read it without breaking.
        for key in CATALOG:
            plan = video.segment_plan(video.timeline(ROWS, 6.0), ROWS, CATALOG[key])
            self.assertTrue(all(isinstance(item['line_index'], int) for item in plan), key)

    def test_a_gap_previews_the_coming_line_in_its_own_row(self):
        plan = video.segment_plan(video.timeline(ROWS, 6.0), ROWS, CATALOG['realkaraoke'])
        gap = [item for item in plan if not item['text']][0]
        self.assertEqual(gap['upcoming'], '지나간 계절')
        self.assertEqual(gap['line_index'], 0)
        image = frame('realkaraoke', text=gap['upcoming'], progress=0.0, adjacent=gap['adjacent'],
                      line_index=gap['line_index'])
        blank = frame('realkaraoke', text='', progress=0.0, adjacent=('', ''), line_index=0)
        self.assertGreater(len(changed(blank, image)), 100, 'the waiting line must be drawn')

    def test_the_studio_preview_draws_the_same_row_as_the_export(self):
        from lyricsync.video_dialog import VideoDialog
        options = options_for('realkaraoke')
        dialog = VideoDialog('', ROWS, 6.0, options)
        try:
            # 2.4s is inside the second lyric, which is an odd line: the lower row.
            preview = dialog.frame_at(2.9)
            item = video.frame_state(dialog.playback_plan(), 2.9)
            self.assertEqual(item['line_index'], 1)
            values = video.preview_values(item, 2.9, fades=False)
            words = item['row'].get('words')
            direct = video.render_frame(item['text'], options, None, values['portion'],
                                        item['adjacent'], words, 2.9, None, values['alpha'],
                                        item['upcoming'], values['scroll'], item['gap'],
                                        values['span'], item['line_index'])
            self.assertEqual(bytes(preview.convertToFormat(QImage.Format_RGB32).constBits()),
                             bytes(direct.convertToFormat(QImage.Format_RGB32).constBits()))
        finally:
            dialog.close(); dialog.deleteLater()

    def test_the_new_templates_never_draw_the_old_bottom_progress_bar(self):
        original = renderers._draw_footer

        def forbidden(context):
            raise AssertionError('a v0.11 template must not draw the bottom progress bar')

        renderers._draw_footer = forbidden
        try:
            for key in NEW:
                for text in ('노래가 되는 순간', ''):
                    self.assertFalse(frame(key, text=text).isNull(), key)
        finally:
            renderers._draw_footer = original


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class GlassPlayerBlur(unittest.TestCase):
    """The frosted card must blur once and reuse it for every frame."""

    @classmethod
    def setUpClass(cls):
        # QApplication (not only QGuiApplication) because the studio preview is
        # built in one of these classes and a QWidget needs it.
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        renderers.clear_blur_cache()

    def test_the_blur_is_cached_per_photo_and_size(self):
        picture = bright_photo()
        first = renderers.blurred_picture(picture, 1280, 720)
        second = renderers.blurred_picture(picture, 1280, 720)
        self.assertIs(first, second, 'the same photo and size must be reused')
        self.assertEqual((first.width(), first.height()), (1280, 720))
        other = renderers.blurred_picture(picture, 720, 1280)
        self.assertIsNot(first, other, 'a different frame size is a different blur')

    def test_the_cache_stays_small(self):
        picture = bright_photo()
        for index in range(8):
            renderers.blurred_picture(picture, 320+index*8, 180+index*4)
        self.assertLessEqual(len(renderers._GLASS_BLUR_CACHE), renderers.GLASS_BLUR_KEEP,
                             'the blur cache must not grow with the song')

    def test_a_long_song_blurs_once(self):
        picture = bright_photo()
        options = options_for('glassplayer')
        start = time.perf_counter()
        for index in range(24):
            video.render_frame('노래가 되는 순간', options, picture, index/24, ('지나간 계절', '다음 가사'),
                               None, index/4, None, 1.0)
        elapsed = time.perf_counter()-start
        self.assertEqual(len(renderers._GLASS_BLUR_CACHE), 1, 'one blur for the whole song')
        self.assertLess(elapsed/24, .35, f'{elapsed/24:.2f}s per frame is too slow for 30fps')

    def test_the_card_still_draws_without_a_photo(self):
        card = frame('glassplayer', picture=None)
        self.assertGreater(len(changed(frame('glassplayer', picture=None, text='',
                                             progress=0.0, adjacent=('', '')),
                                       card)), 100)
        self.assertGreater(ink_share(card), 8)


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class EveryNewTemplateHoldsUp(unittest.TestCase):
    """Normal cases: every ratio, every colour theme, both ends of the sliders."""

    @classmethod
    def setUpClass(cls):
        # QApplication (not only QGuiApplication) because the studio preview is
        # built in one of these classes and a QWidget needs it.
        cls.app = QApplication.instance() or QApplication([])
        cls.picture = bright_photo()

    def test_every_new_template_renders_in_every_ratio(self):
        for key in NEW:
            for size in THUMB_RATIOS:
                with self.subTest(template=key, size=size):
                    image = frame(key, size=size, picture=self.picture)
                    self.assertFalse(image.isNull())
                    self.assertEqual((image.width(), image.height()), video.SIZES[size])
                    self.assertGreater(ink_share(image), 6, 'the frame must not come out blank')

    def test_every_colour_theme_repaints_every_new_template(self):
        # No photo here: the theme has to repaint the template itself, not just
        # the cover laid over a picture.
        for key in NEW:
            plain = frame(key, picture=None)
            for theme in COLOR_THEMES:
                if theme == 'template':
                    continue
                with self.subTest(template=key, theme=theme):
                    themed = frame(key, picture=None, color_theme=theme)
                    self.assertGreater(len(changed(plain, themed, 30)), 300,
                                       'a colour theme must repaint the template')
                    self.assertFalse(themed.isNull())
                    # And it still renders over a photo, where the photo stays
                    # the dominant element.
                    self.assertFalse(frame(key, picture=self.picture, color_theme=theme).isNull())

    def test_the_new_templates_react_to_the_dim_slider(self):
        for key in NEW:
            with self.subTest(template=key):
                light = frame(key, picture=self.picture, dim=0)
                dark = frame(key, picture=self.picture, dim=85)
                self.assertGreater(len(changed(light, dark, 12)), 200,
                                   'the background dim must reach the photo')

    def test_both_ends_of_the_title_size_still_draw(self):
        for key in NEW:
            for title_size in (video.TITLE_MIN, video.TITLE_MAX):
                for size in RATIOS:
                    with self.subTest(template=key, title_size=title_size, size=size):
                        image = frame(key, size=size, picture=self.picture, title_size=title_size,
                                      title='아주 긴 제목을 가진 노래 '*3, artist='ARTIST NAME')
                        self.assertFalse(image.isNull())

    def test_the_title_really_grows(self):
        for key in NEW:
            with self.subTest(template=key):
                small = changed(frame(key, picture=self.picture, title='', title_size=16),
                                frame(key, picture=self.picture, title='나의 음악 이야기',
                                      title_size=16))
                large = changed(frame(key, picture=self.picture, title='', title_size=64),
                                frame(key, picture=self.picture, title='나의 음악 이야기',
                                      title_size=64))
                self.assertGreater(len(small), 20, 'the small title must be drawn')
                self.assertGreater(len(large), len(small), 'a bigger title must cover more pixels')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class NewTemplateExceptions(unittest.TestCase):
    """Exception 1: no background photo. Exception 3: a very long lyric."""

    @classmethod
    def setUpClass(cls):
        # QApplication (not only QGuiApplication) because the studio preview is
        # built in one of these classes and a QWidget needs it.
        cls.app = QApplication.instance() or QApplication([])

    def test_an_audio_only_project_renders_every_new_template(self):
        for key in NEW:
            for size in RATIOS:
                with self.subTest(template=key, size=size):
                    image = frame(key, size=size, picture=None)
                    self.assertFalse(image.isNull())
                    self.assertGreater(ink_share(image), 6, 'the frame must not come out empty')

    def test_a_long_lyric_is_wrapped_or_shortened_never_dropped(self):
        for key in NEW:
            for text in (KOREAN_LONG, JAPANESE_LONG, ENGLISH_LONG):
                for size in RATIOS:
                    with self.subTest(template=key, size=size, text=text[:6]):
                        image = frame(key, text=text, size=size, picture=bright_photo())
                        self.assertFalse(image.isNull())
                        blank = frame(key, text='', size=size, picture=bright_photo())
                        self.assertGreater(len(changed(blank, image, 30)), 60,
                                           'the lyric has to stay on screen')

    def test_a_two_line_lyric_renders_everywhere(self):
        text = '첫 번째 줄의 가사입니다\n두 번째 줄의 가사입니다'
        for key in NEW:
            for size in RATIOS:
                with self.subTest(template=key, size=size):
                    self.assertFalse(frame(key, text=text, size=size).isNull())

    def test_an_untimed_frame_without_neighbours_still_draws(self):
        for key in NEW:
            with self.subTest(template=key):
                image = video.render_frame('노래가 되는 순간', options_for(key), None, .5, None,
                                          None, None, None, 1.0, '', 1.0, False, None, 0)
                self.assertFalse(image.isNull())

    def test_an_unknown_line_index_is_clamped(self):
        for index in (-3, 0, 7, 999, None, 'x'):
            with self.subTest(index=index):
                self.assertFalse(frame('realkaraoke', line_index=index).isNull())


if __name__ == '__main__':
    unittest.main()
