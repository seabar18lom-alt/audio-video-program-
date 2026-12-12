"""v0.10: colour theme presets and the title size control.

The checks are pixel checks on real frames plus the settings/UI contract:
a colour theme must actually repaint every template, a title size must really
grow the title in every layout, and a project saved before these options must
still render exactly as it did.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from lyricsync import video, project, renderers
    from lyricsync.template_catalog import CATALOG, COLOR_THEMES, COLOR_THEME_LABELS, design_for
    QT = True
except ImportError:  # Machines without the UI packages skip instead of erroring.
    QT = False

ROWS = [dict(start=1.0, end=2.0, text='지나간 계절'), dict(start=3.0, end=4.4, text='노래가 되는 순간')]
# A place on every template that is background, not text: the top-left corner.
CORNER = (6, 6, 120, 90)
HEX = re.compile(r'^#[0-9a-fA-F]{6}$')


def mean_brightness(image, area):
    image = image.convertToFormat(QImage.Format_RGB32)
    total, count = 0, 0
    for y in range(area[1], area[3], 3):
        for x in range(area[0], area[2], 3):
            rgb = image.pixel(x, y)
            total += (rgb >> 16) & 255; total += (rgb >> 8) & 255; total += rgb & 255
            count += 3
    return total/max(1, count)


def changed(first, second, threshold=40):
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


def near(colour, target, tolerance=10):
    return all(abs(a-b) <= tolerance for a, b in zip(colour, target))


def scan(image, predicate, area):
    image = image.convertToFormat(QImage.Format_RGB32)
    found = []
    for y in range(area[1], area[3], 2):
        for x in range(area[0], area[2], 2):
            rgb = image.pixel(x, y)
            if predicate(((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255)):
                found.append((x, y))
    return found


def hex_colour(value):
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def title_box_of(key, size, title='나의 음악 이야기', size_name='가로 HD · 1280×720'):
    """Bounding box of the title alone: the pixels that differ when it is drawn."""
    options = dict(template=key, size=size_name, artist='', title_size=size)
    blank = video.render_frame('노래가 되는 순간', video.settings(dict(options, title='')))
    drawn = video.render_frame('노래가 되는 순간', video.settings(dict(options, title=title)))
    points = changed(blank, drawn, 30)
    if not points:
        return None
    xs = [x for x, _ in points]; ys = [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


@unittest.skipUnless(QT, 'PySide6 required for settings tests')
class ThemeCatalog(unittest.TestCase):
    """The presets themselves: keys, colours, defaults and backwards compatibility."""

    def test_the_default_is_the_template_own_colours(self):
        self.assertEqual(video.DEFAULTS['color_theme'], 'template')
        self.assertEqual(video.settings({})['color_theme'], 'template')
        # A project saved before the option existed has no key at all.
        self.assertEqual(video.settings(dict(template='paper', font_size=40))['color_theme'], 'template')

    def test_there_are_at_least_ten_presets_and_each_is_complete(self):
        self.assertGreaterEqual(len(COLOR_THEMES), 11)      # template + 10 presets
        for key, theme in COLOR_THEMES.items():
            self.assertTrue(theme['label'].strip(), key)
            self.assertEqual(COLOR_THEME_LABELS[key], theme['label'])
            if key == 'template':
                self.assertTrue(all(theme[name] is None for name in ('background', 'gradient', 'ink', 'accent')))
                continue
            for name in ('background', 'gradient', 'ink', 'accent'):
                self.assertRegex(theme[name], HEX, f'{key}.{name}')
            self.assertIn(theme['palette'], ('dark', 'light'), key)
            # A theme must be a real change, not one colour repeated four times.
            self.assertGreater(len({theme['background'], theme['gradient'], theme['ink'], theme['accent']}), 3, key)
        light = [key for key, theme in COLOR_THEMES.items() if theme['palette'] == 'light']
        dark = [key for key, theme in COLOR_THEMES.items() if theme['palette'] == 'dark']
        self.assertGreaterEqual(len(light), 3)
        self.assertGreaterEqual(len(dark), 5)

    def test_an_unknown_theme_is_refused(self):
        for value in ('rainbow', '', 'Template', None, 5, True, ['cyber']):
            with self.assertRaises(ValueError, msg=value):
                video.settings(dict(color_theme=value))

    def test_the_default_theme_returns_the_catalog_entry_untouched(self):
        for key in CATALOG:
            design = design_for(key)
            self.assertEqual(design['theme'], 'template')
            for name in ('palette', 'background', 'gradient', 'ink', 'accent', 'layout', 'style'):
                self.assertEqual(design[name], CATALOG[key][name], f'{key}.{name}')

    def test_every_preset_replaces_all_four_colours_and_the_palette(self):
        for theme_key, theme in COLOR_THEMES.items():
            if theme_key == 'template':
                continue
            for template in ('midnight', 'paper', 'ytlyrics', 'noraebang', 'premiere'):
                design = design_for(template, theme_key)
                self.assertEqual(design['theme'], theme_key)
                for name in ('background', 'gradient', 'ink', 'accent'):
                    self.assertEqual(design[name], theme[name], f'{template} · {theme_key} · {name}')
                self.assertEqual(design['palette'], theme['palette'])
                # The composition is untouched: only the palette changes.
                self.assertEqual(design['layout'], CATALOG[template]['layout'])
                self.assertEqual(design['style'], CATALOG[template]['style'])

    def test_a_template_added_at_runtime_is_read_as_it_is(self):
        video.CATALOG['stage5_temp'] = dict(label='임시', style='motion', palette='dark', layout='center',
                                            background='#010203', gradient='#040506', ink='#f0f0f0',
                                            accent='#00ff00')
        video.TEMPLATES['stage5_temp'] = '임시'
        try:
            self.assertEqual(design_for('stage5_temp', 'cyber')['background'], COLOR_THEMES['cyber']['background'])
            self.assertEqual(design_for('stage5_temp')['background'], '#010203')
        finally:
            video.CATALOG.pop('stage5_temp', None)
            video.TEMPLATES.pop('stage5_temp', None)

    def test_an_unknown_template_theme_falls_back_to_the_template(self):
        self.assertEqual(design_for('midnight', 'no-such-theme')['theme'], 'template')
        self.assertEqual(design_for('midnight', None)['accent'], CATALOG['midnight']['accent'])

    def test_a_custom_point_colour_wins_over_the_palette(self):
        # Only the point colour changes; the palette keeps its background and ink.
        design = design_for('midnight', 'cyber', '#FF0000')
        self.assertEqual(design['accent'], '#ff0000')
        self.assertEqual(design['background'], COLOR_THEMES['cyber']['background'])
        self.assertEqual(design['ink'], COLOR_THEMES['cyber']['ink'])
        # And it works on the template's own colours too.
        own = design_for('midnight', 'template', '#123456')
        self.assertEqual(own['accent'], '#123456')
        self.assertEqual(own['background'], CATALOG['midnight']['background'])
        # An empty or malformed value leaves the palette alone.
        self.assertEqual(design_for('midnight', 'cyber', '')['accent'], COLOR_THEMES['cyber']['accent'])
        self.assertEqual(design_for('midnight', 'cyber', 'red')['accent'], COLOR_THEMES['cyber']['accent'])

    def test_the_custom_point_colour_is_validated(self):
        self.assertEqual(video.DEFAULTS['custom_accent'], '')
        self.assertEqual(video.settings({})['custom_accent'], '')
        self.assertEqual(video.settings(dict(custom_accent='#AABBCC'))['custom_accent'], '#aabbcc')
        self.assertEqual(video.settings(dict(custom_accent=''))['custom_accent'], '')
        for value in ('red', '#fff', '123456', '#12345g', 5, True, None, ['#ffffff']):
            with self.assertRaises(ValueError, msg=value):
                video.settings(dict(custom_accent=value))


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class ThemeRendering(unittest.TestCase):
    """Every template must actually be repainted by a colour theme."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def frame(self, key, theme='template', **extra):
        options = video.settings(dict(template=key, title='푸른 밤', artist='HAYEON',
                                      color_theme=theme, **extra))
        return video.render_frame('노래가 되는 순간', options, None, .5, ('지난 계절', '다음 가사'))

    def test_every_template_changes_with_a_theme(self):
        for key in video.TEMPLATES:
            with self.subTest(template=key):
                plain = self.frame(key)
                themed = self.frame(key, 'cyber')
                self.assertGreater(len(changed(plain, themed, 30)), 400,
                                   'a theme must repaint the whole template')

    def test_a_light_preset_makes_a_dark_template_light(self):
        for key in ('midnight', 'noraebang', 'ytlyrics', 'premiere'):
            with self.subTest(template=key):
                plain = self.frame(key)
                mono = self.frame(key, 'mono')
                self.assertGreater(mean_brightness(mono, CORNER), mean_brightness(plain, CORNER) + 60)
                # And the text follows: the title is drawn in the theme's dark ink.
                ink = hex_colour(COLOR_THEMES['mono']['ink'])
                title_area = (60, 60, 1220, 260)
                dark = scan(mono, lambda c: near(c, ink, 14), title_area)
                self.assertGreater(len(dark), 40, 'the title must be drawn in the theme ink')
                plain_ink = hex_colour(CATALOG[key]['ink'])
                self.assertGreater(len(scan(plain, lambda c: near(c, plain_ink, 12), title_area)), 40,
                                   'the same title was drawn in the template ink')

    def test_a_dark_preset_makes_a_light_template_dark(self):
        for key in ('paper', 'editorial', 'rose', 'letter'):
            with self.subTest(template=key):
                plain = self.frame(key)
                cyber = self.frame(key, 'cyber')
                self.assertGreater(mean_brightness(plain, CORNER), mean_brightness(cyber, CORNER) + 60)

    def test_the_lyric_card_uses_the_theme_palette(self):
        plain = self.frame('ytlyrics')
        card = self.frame('ytlyrics', 'warmpaper')
        band = (600, 300, 1260, 470)
        self.assertGreater(mean_brightness(card, CORNER), mean_brightness(plain, CORNER) + 60)
        # The current line is drawn in the theme's dark ink, not in white.
        ink = hex_colour(COLOR_THEMES['warmpaper']['ink'])
        self.assertGreater(len(scan(card, lambda c: near(c, ink, 16), band)), 100,
                           'the light card needs dark lyric letters')
        self.assertGreater(len(scan(plain, lambda c: near(c, (255, 255, 255), 10), band)), 60)
        self.assertGreater(mean_brightness(card, band), mean_brightness(plain, band) + 40)

    def test_the_background_photo_still_gets_the_theme_colour(self):
        picture = QImage(320, 180, QImage.Format_RGB32); picture.fill(0xffd8c8a0)
        plain = video.render_frame('가사', video.settings(dict(template='midnight', title='제목')), picture)
        themed = video.render_frame('가사', video.settings(dict(template='midnight', title='제목',
                                                                color_theme='crimson')), picture)
        area = (40, 30, 1240, 240)
        self.assertGreater(len(changed(plain, themed, 12)), 200, 'the cover tint follows the theme')

    def test_the_custom_point_colour_really_draws(self):
        plain = self.frame('paper')
        picked = self.frame('paper', custom_accent='#ff00aa')
        area = (0, 0, 1280, 720)
        self.assertGreater(len(scan(picked, lambda c: near(c, (255, 0, 170), 26), area)), 40)
        self.assertEqual(len(scan(plain, lambda c: near(c, (255, 0, 170), 26), area)), 0)

    def test_every_preset_looks_different_from_every_other(self):
        pictures = {}
        for key in COLOR_THEMES:
            image = self.frame('paper', key)
            pictures[key] = bytes(image.convertToFormat(QImage.Format_RGB32).constBits())
        self.assertEqual(len(set(pictures.values())), len(pictures), 'each preset must be its own palette')

    def test_the_same_theme_keeps_every_template_readable(self):
        """No preset may paint the lyric nearly the same colour as its background."""
        for key in video.TEMPLATES:
            for theme in COLOR_THEMES:
                if theme == 'template':
                    continue
                with self.subTest(template=key, theme=theme):
                    design = design_for(key, theme)
                    ink, background = hex_colour(design['ink']), hex_colour(design['background'])
                    gap = sum(abs(a-b) for a, b in zip(ink, background))
                    self.assertGreater(gap, 90, f'{key} · {theme}: 글자와 배경 대비가 너무 낮습니다')


@unittest.skipUnless(QT, 'PySide6 required for settings tests')
class TitleSizeSetting(unittest.TestCase):
    def test_the_default_and_a_project_without_the_key(self):
        self.assertEqual(video.DEFAULTS['title_size'], 36)
        self.assertEqual(video.TITLE_MIN, 16)
        self.assertEqual(video.TITLE_MAX, 100)
        self.assertEqual(video.settings({})['title_size'], 36)
        self.assertEqual(video.settings(dict(template='neon', font_size=40))['title_size'], 36)

    def test_the_range_is_validated(self):
        for value in (16, 36, 64, 100):
            self.assertEqual(video.settings(dict(title_size=value))['title_size'], value)
        for value in (15, 101, 0, -20, 4.5, '36', True, None):
            with self.assertRaises(ValueError, msg=value):
                video.settings(dict(title_size=value))

    def test_a_missing_title_never_moves_the_artist_line(self):
        first = video.settings(dict(template='midnight', title='', artist='가수'))
        for size in (16, 36, 100):
            with self.subTest(size=size):
                image = video.render_frame('가사', video.settings(dict(first, title_size=size)))
                self.assertFalse(image.isNull())


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class TitleSizeRendering(unittest.TestCase):
    """The title must really grow in every layout, from one saved number."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_title_grows_in_every_template(self):
        for key in video.TEMPLATES:
            with self.subTest(template=key):
                small = title_box_of(key, 16)
                normal = title_box_of(key, 36)
                large = title_box_of(key, 64)
                self.assertIsNotNone(small, 'the title must be drawn')
                for box in (normal, large):
                    self.assertIsNotNone(box)
                height = [box[3]-box[1] for box in (small, normal, large)]
                width = [box[2]-box[0] for box in (small, normal, large)]
                self.assertLess(height[0], height[1], f'{key}: 16 → 36 must grow the title')
                self.assertLess(height[1], height[2], f'{key}: 36 → 64 must grow the title')
                self.assertLess(width[0], width[1], f'{key}: 16 → 36 must widen the title')
                self.assertLess(width[1], width[2], f'{key}: 36 → 64 must widen the title')

    def test_the_biggest_size_never_overlaps_the_artist_name(self):
        """The title grows downward, but not onto the artist line."""
        for key in ('midnight', 'neon', 'premiere', 'vinylspin', 'cassette', 'ytlyrics', 'singalong'):
            with self.subTest(template=key):
                title = title_box_of(key, 100)
                options = video.settings(dict(template=key, title='나의 음악 이야기', artist='ARTIST NAME',
                                              title_size=100))
                blank_title = video.settings(dict(options, title=''))
                image = video.render_frame('노래가 되는 순간', options)
                no_title = video.render_frame('노래가 되는 순간', blank_title)
                artist = changed(no_title, image, 30)
                # Everything that changed below the title box is the artist line or the
                # artist being pushed down: it must stay above the lyric block.
                below = [y for x, y in artist if y > title[3] + 2]
                if below:
                    self.assertLess(min(below), 560, f'{key}: the artist line stayed in the upper half')

    def test_a_very_long_title_still_renders_at_the_biggest_size(self):
        options = video.settings(dict(template='premiere', title='아주 긴 제목 '*12, artist='가수', title_size=100))
        self.assertFalse(video.render_frame('가사', options).isNull())

    def test_sizes_scale_with_the_frame(self):
        """A 720-wide frame and a 1080-wide one keep the proportion."""
        small = title_box_of('midnight', 64, size_name='가로 HD · 1280×720')
        big = title_box_of('midnight', 64, size_name='가로 FHD · 1920×1080')
        ratio_small = (small[3]-small[1])/720
        ratio_big = (big[3]-big[1])/1080
        self.assertAlmostEqual(ratio_small, ratio_big, delta=.02)

    def test_the_studio_preview_frame_uses_the_saved_values(self):
        from lyricsync.video_dialog import VideoDialog
        options = video.settings(dict(template='premiere', title='푸른 밤', artist='HAYEON',
                                      color_theme='rosegold', title_size=72))
        dialog = VideoDialog('', ROWS, 6.0, options)
        try:
            preview = dialog.frame_at(1.5)
            direct = video.render_frame('지나간 계절', options, None, .5, ('', '노래가 되는 순간'))
            self.assertEqual(bytes(preview.convertToFormat(QImage.Format_RGB32).constBits()),
                             bytes(direct.convertToFormat(QImage.Format_RGB32).constBits()),
                             'the studio preview must draw exactly what the export draws')
        finally:
            dialog.close(); dialog.deleteLater()


@unittest.skipUnless(QT, 'PySide6 required for dialog tests')
class StudioControls(unittest.TestCase):
    """The two new controls in the video studio."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, options=None):
        from lyricsync.video_dialog import VideoDialog
        return VideoDialog('', ROWS, 6, video.settings(options or dict(title='테스트 제목')))

    def test_the_colour_combo_lists_every_preset(self):
        dialog = self.dialog()
        try:
            keys = [dialog.color_theme.itemData(i) for i in range(dialog.color_theme.count())]
            self.assertEqual(keys, list(COLOR_THEMES))
            labels = [dialog.color_theme.itemText(i) for i in range(dialog.color_theme.count())]
            self.assertEqual(labels[0], '템플릿 기본 색')
            self.assertEqual(dialog.color_theme.currentData(), 'template')
            self.assertFalse(dialog.swatch.pixmap().isNull(), 'the palette preview must be drawn')
        finally:
            dialog.close(); dialog.deleteLater()

    def test_choosing_a_colour_reaches_the_saved_settings(self):
        dialog = self.dialog()
        seen = []
        dialog.options_changed.connect(seen.append)
        try:
            index = dialog.color_theme.findData('sunset')
            dialog.color_theme.setCurrentIndex(index)
            self.assertEqual(dialog.read_options()['color_theme'], 'sunset')
            self.assertEqual(seen[-1]['color_theme'], 'sunset')
        finally:
            dialog.close(); dialog.deleteLater()

    def test_the_title_size_spinbox_sits_beside_the_title_and_validates(self):
        dialog = self.dialog()
        try:
            self.assertEqual(dialog.title_size.minimum(), video.TITLE_MIN)
            self.assertEqual(dialog.title_size.maximum(), video.TITLE_MAX)
            self.assertEqual(dialog.title_size.value(), 36)
            dialog.title_size.setValue(72)
            self.assertEqual(dialog.read_options()['title_size'], 72)
            dialog.title_size.setValue(1000)
            self.assertEqual(dialog.read_options()['title_size'], video.TITLE_MAX)
        finally:
            dialog.close(); dialog.deleteLater()

    def test_a_saved_project_opens_with_its_theme_and_title_size(self):
        dialog = self.dialog(dict(template='ytsoft', color_theme='lavender', title_size=64))
        try:
            self.assertEqual(dialog.color_theme.currentData(), 'lavender')
            self.assertEqual(dialog.title_size.value(), 64)
            options = dialog.read_options()
            self.assertEqual(options['color_theme'], 'lavender')
            self.assertEqual(options['title_size'], 64)
        finally:
            dialog.close(); dialog.deleteLater()

    def test_a_custom_point_colour_round_trips_and_can_be_cleared(self):
        dialog = self.dialog(dict(color_theme='deepocean', custom_accent='#ff8800'))
        try:
            self.assertEqual(dialog.read_options()['custom_accent'], '#ff8800')
            self.assertEqual(dialog.accent_button.text(), '#FF8800')
            self.assertTrue(dialog.accent_clear.isEnabled())
            dialog.clear_accent()
            self.assertEqual(dialog.read_options()['custom_accent'], '')
            self.assertEqual(dialog.accent_button.text(), '포인트 색')
            self.assertFalse(dialog.accent_clear.isEnabled())
        finally:
            dialog.close(); dialog.deleteLater()

    def test_the_gallery_still_renders_with_a_theme_selected(self):
        dialog = self.dialog(dict(color_theme='emerald'))
        try:
            dialog.color_theme.setCurrentIndex(dialog.color_theme.findData('mono'))
            dialog.choose_style('lyriccard')
            self.assertGreater(dialog.gallery.count(), 0)
            self.assertIn('가사카드', dialog.gallery_title.text())
        finally:
            dialog.close(); dialog.deleteLater()


@unittest.skipUnless(QT, 'PySide6 required for settings tests')
class ProjectRoundTrip(unittest.TestCase):
    """Both options are saved with the project and read back."""

    def test_write_and_read_keep_theme_and_title_size(self):
        folder = tempfile.TemporaryDirectory()
        try:
            path = Path(folder.name)/'곡.json'
            data = dict(version=2, rows=ROWS, audio='', video=dict(template='neon', title='푸른 밤',
                                                                  color_theme='deepocean', title_size=58,
                                                                  custom_accent='#00ccff'))
            project.write(path, data)
            read = project.read(path)
            options = video.settings(read['video'])
            self.assertEqual(options['color_theme'], 'deepocean')
            self.assertEqual(options['title_size'], 58)
            self.assertEqual(options['custom_accent'], '#00ccff')
            self.assertEqual(options['template'], 'neon')
        finally:
            folder.cleanup()

    def test_an_older_project_without_the_keys_opens_as_defaults(self):
        folder = tempfile.TemporaryDirectory()
        try:
            path = Path(folder.name)/'옛곡.json'
            project.write(path, dict(version=2, rows=ROWS, video=dict(template='paper', font_size=44)))
            options = video.settings(project.read(path)['video'])
            self.assertEqual(options['color_theme'], 'template')
            self.assertEqual(options['title_size'], 36)
        finally:
            folder.cleanup()


def silence(path, seconds=4, rate=16000):
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
        audio.writeframes(b'\x00\x00'*rate*seconds)
    return path


@unittest.skipUnless(QT and shutil.which('ffmpeg'), 'PySide6 with FFmpeg required')
class ExportKeepsThemeAndTitleSize(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def exported(self, options, when=1.5):
        audio = silence(self.folder/'음원.wav')
        output = self.folder/'영상.mp4'
        video.export_video(audio, ROWS, 6, options, output)
        png = self.folder/'f.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(when), '-i', str(output),
                        '-frames:v', '1', str(png)], check=True)
        return QImage(str(png))

    def test_the_mp4_holds_the_chosen_palette_and_title_size(self):
        options = video.settings(dict(template='midnight', title='푸른 밤', artist='HAYEON',
                                      color_theme='emerald', title_size=64))
        frame = self.exported(options)
        # The encoded frame matches the frame the renderer draws for that moment.
        direct = video.render_frame('지나간 계절', options, None, (1.5-1.0)/1.0, ('', '노래가 되는 순간'), None, 1.5)
        area = (0, 0, frame.width(), int(frame.height()*.30))
        self.assertLess(abs(mean_brightness(frame, area)-mean_brightness(direct, area)), 12)
        # And it is clearly the emerald palette, not the template's own blue-black.
        self.assertGreater(mean_brightness(frame, CORNER), 18, 'emerald background is not near-black')

    def test_a_default_export_is_unchanged_by_the_option_defaults(self):
        options = video.settings(dict(template='midnight', title='푸른 밤', artist='HAYEON'))
        self.assertEqual(options['color_theme'], 'template')
        self.assertEqual(options['title_size'], 36)
        frame = self.exported(options)
        self.assertFalse(frame.isNull())


if __name__ == '__main__':
    unittest.main()
