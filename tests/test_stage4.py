"""v0.9: karaoke letter fill, background dimming, template families and the
lyric card's continuous scroll.

The checks below are pixel checks on real rendered frames, not just calls that
return: they fail if the letters stop filling, if the dim slider stops affecting
the photo, if a gap blanks the card or if the slide disappears from the export.
"""
import os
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
    from lyricsync import video, renderers
    from lyricsync.template_catalog import CATALOG, FAMILIES, STYLES
    QT = True
except ImportError:  # Machines without the UI packages skip instead of erroring.
    QT = False

INSTRUMENTAL_ROWS = [dict(start=1.0, end=2.0, text='지나간 계절'),
                     dict(start=3.0, end=4.4, text='노래가 되는 순간')]
BAND = (600, 300, 1200, 470)          # the current-line slot of the lyric card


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


def mean_brightness(image, area):
    image = image.convertToFormat(QImage.Format_RGB32)
    total, count = 0, 0
    for y in range(area[1], area[3], 3):
        for x in range(area[0], area[2], 3):
            rgb = image.pixel(x, y)
            total += (rgb >> 16) & 255; total += (rgb >> 8) & 255; total += rgb & 255
            count += 3
    return total/max(1, count)


def bright_photo(width=320, height=180):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(0xffd8c8a0)
    return image


def changed(first, second, area, threshold=90):
    """Pixels that actually differ between two frames inside area."""
    first = first.convertToFormat(QImage.Format_RGB32)
    second = second.convertToFormat(QImage.Format_RGB32)
    found = []
    for y in range(area[1], area[3], 2):
        for x in range(area[0], area[2], 2):
            a, b = first.pixel(x, y), second.pixel(x, y)
            gap = abs(((a >> 16) & 255)-((b >> 16) & 255)) \
                + abs(((a >> 8) & 255)-((b >> 8) & 255)) + abs((a & 255)-(b & 255))
            if gap > threshold:
                found.append((x, y))
    return found


def hex_colour(value):
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class DimSetting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_default_is_a_photo_you_can_still_see(self):
        self.assertEqual(video.DEFAULTS['dim'], 40)
        self.assertEqual(video.settings({})['dim'], 40)
        # A project saved before the option existed reads as the default.
        self.assertEqual(video.settings(dict(template='paper', font_size=40))['dim'], 40)

    def test_the_range_is_validated(self):
        for value in (0, 1, 40, 90):
            self.assertEqual(video.settings(dict(dim=value))['dim'], value)
        for value in (-1, 91, 100, 4.5, '40', True, None):
            with self.assertRaises(ValueError, msg=value):
                video.settings(dict(dim=value))

    def test_a_higher_dim_really_darkens_the_photo(self):
        picture = bright_photo()
        area = (40, 30, 1240, 230)          # sky, away from the lyric text
        levels = []
        for percent in (0, 20, 40, 70, 90):
            options = video.settings(dict(template='midnight', dim=percent))
            levels.append(mean_brightness(video.render_frame('', options, picture), area))
        self.assertEqual(levels, sorted(levels, reverse=True), levels)
        self.assertGreater(levels[0]-levels[2], 30, '40% must be visibly lighter than none')
        self.assertGreater(levels[2]-levels[4], 40, '90% must be much darker than 40%')

    def test_the_lyric_card_uses_the_same_dim(self):
        picture = bright_photo()
        area = (20, 20, 460, 160)
        light = video.render_frame('가사', video.settings(dict(template='ytlyrics', dim=10)), picture)
        dark = video.render_frame('가사', video.settings(dict(template='ytlyrics', dim=80)), picture)
        self.assertGreater(mean_brightness(light, area), mean_brightness(dark, area)+30)

    def test_every_template_reacts_to_dim(self):
        picture = bright_photo()
        for key in video.TEMPLATES:
            with self.subTest(template=key):
                low = video.render_frame('짧은 가사', video.settings(dict(template=key, dim=0)), picture)
                high = video.render_frame('짧은 가사', video.settings(dict(template=key, dim=85)), picture)
                area = (4, 4, low.width()-40, int(low.height()*.25))
                self.assertGreater(abs(mean_brightness(low, area)-mean_brightness(high, area)), 5,
                                   'the dim setting must change the picture')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class KaraokeLetterFill(unittest.TestCase):
    """Every karaoke-family template fills the letters, not only a bottom bar."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def frame(self, key, progress):
        options = video.settings(dict(template=key, title='푸른 밤', artist='HAYEON'))
        return video.render_frame('노래가 되는 순간', options, None, progress)

    def test_the_letters_fill_from_left_to_right(self):
        area = (80, 140, 1200, 660)
        for key in FAMILIES['karaoke']:
            with self.subTest(template=key):
                empty, half, full = self.frame(key, 0.0), self.frame(key, 0.5), self.frame(key, 1.0)
                grow = changed(empty, half, area)
                finish = changed(half, full, area)
                self.assertGreater(len(grow), 80, 'the first half of the line fills')
                self.assertGreater(len(finish), 80, 'the rest fills by the end')
                # The letters themselves change, not only a thin progress bar:
                # the changed pixels span the height of a text line.
                self.assertGreater(max(y for _, y in grow)-min(y for _, y in grow), 20)
                self.assertGreater(max(y for _, y in finish)-min(y for _, y in finish), 20)
                # And the change sweeps rightwards rather than colouring everything.
                self.assertLess(max(x for x, _ in grow), max(x for x, _ in finish)-20)

    def test_a_fade_template_keeps_its_plain_line(self):
        key = 'paper'
        accent = hex_colour(CATALOG[key]['accent'])
        ink = hex_colour(CATALOG[key]['ink'])
        empty = self.frame(key, 0.0)
        half = self.frame(key, 0.5)
        self.assertEqual(len(scan(empty, lambda c: near(c, accent, 20), (100, 300, 1180, 620))), 0)
        self.assertEqual(len(scan(half, lambda c: near(c, accent, 20), (100, 300, 1180, 620))), 0)
        self.assertGreater(len(scan(empty, lambda c: near(c, ink, 24), (100, 300, 1180, 620))), 100)

    def test_a_fade_template_still_honours_the_fade(self):
        options = video.settings(dict(template='cinema', title='푸른 밤'))
        full = video.render_frame('노래가 되는 순간', options, None, .5, None, None, None, None, 1.0)
        gone = video.render_frame('노래가 되는 순간', options, None, .5, None, None, None, None, 0.0)
        area = (100, 430, 1180, 690)
        self.assertGreater(len(scan(full, lambda c: near(c, (244, 245, 248), 20), area)), 100)
        self.assertEqual(len(scan(gone, lambda c: near(c, (244, 245, 248), 20), area)), 0)

    def test_the_traditional_template_is_big_and_outlined(self):
        image = self.frame('noraebang', 0.5)
        outline = scan(image, lambda c: all(v < 30 for v in c), (150, 250, 1130, 560))
        self.assertGreater(len(outline), 400, 'the dark outline should be clearly drawn')
        target = hex_colour(CATALOG['noraebang']['accent'])
        self.assertGreater(len(scan(image, lambda c: near(c, target, 26), (150, 250, 1130, 500))), 200)


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class LyricCardContinuity(unittest.TestCase):
    """The card keeps a line on screen through gaps and slides instead of fading."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.options = video.settings(dict(template='ytlyrics', title='푸른 밤', artist='HAYEON'))
        segments = video.timeline(INSTRUMENTAL_ROWS, 6.0)
        cls.plan = video.segment_plan(segments, INSTRUMENTAL_ROWS, CATALOG['ytlyrics'])

    def state(self, moment):
        item = video.frame_state(self.plan, moment)
        values = video.preview_values(item, moment, fades=False)
        return item, values

    def frame(self, item, values, moment, picture=None):
        words = item['row'].get('words') if item['row'] else None
        return video.render_frame(item['text'], self.options, picture, values['portion'],
                                  item['adjacent'], words, moment, None, values['alpha'],
                                  item['upcoming'], values['scroll'], item['gap'], values['span'])

    def test_a_gap_shows_the_next_line_dim_instead_of_nothing(self):
        item, values = self.state(2.6)
        self.assertTrue(item['gap'])
        self.assertEqual(item['upcoming'], '노래가 되는 순간')
        self.assertEqual(item['adjacent'], ('지나간 계절', ''))
        self.assertEqual(values['alpha'], 1.0, 'a card never fades its block out')
        image = self.frame(item, values, 2.6)
        grey = scan(image, lambda c: near(c, (158, 166, 178), 16), BAND)
        white = scan(image, lambda c: near(c, (255, 255, 255), 12), BAND)
        self.assertGreater(len(grey), 30, 'the upcoming line waits on screen')
        self.assertLess(len(white), 20, 'the unsung preview is not shown as the current line')
        blank = video.render_frame('', self.options, None, 0, ('', ''))
        self.assertNotEqual(bytes(image.constBits()), bytes(blank.constBits()))

    def test_the_last_line_is_held_after_the_song_ends(self):
        item, values = self.state(5.2)
        self.assertTrue(item['gap'])
        self.assertEqual(item['upcoming'], '노래가 되는 순간')
        grey = scan(self.frame(item, values, 5.2), lambda c: near(c, (158, 166, 178), 16), BAND)
        self.assertGreater(len(grey), 30)

    def test_the_new_line_slides_up_instead_of_appearing(self):
        item, values = self.state(2.0)
        self.assertTrue(item['gap'])
        early = self.frame(item, dict(values, scroll=0.05), 2.0)
        settled = self.frame(item, dict(values, scroll=1.0), 2.0)
        area = (560, 180, 1220, 600)
        grey_early = scan(early, lambda c: near(c, (158, 166, 178), 16), area)
        grey_settled = scan(settled, lambda c: near(c, (158, 166, 178), 16), area)
        self.assertGreater(len(grey_early), 20)
        self.assertGreater(len(grey_settled), 20)
        self.assertGreater(min(y for _, y in grey_early), min(y for _, y in grey_settled)+60,
                           'at the start of the slide the block sits one row lower')

    def test_a_line_that_waited_through_the_gap_does_not_slide_again(self):
        # The leading gap already previews the first line, so it is in place too.
        cue = [item for item in self.plan if item['text'] == '노래가 되는 순간'][0]
        self.assertFalse(cue['scroll'])
        first = [item for item in self.plan if item['text'] == '지나간 계절'][0]
        self.assertFalse(first['scroll'])
        # Back-to-back lines have no gap to wait in, so the next one slides.
        rows = [dict(start=1.0, end=2.0, text='첫 줄'), dict(start=2.0, end=3.0, text='둘째 줄')]
        plan = video.segment_plan(video.timeline(rows, 3.0), rows, CATALOG['ytlyrics'])
        self.assertEqual([item['text'] for item in plan], ['', '첫 줄', '둘째 줄'])
        self.assertFalse(plan[1]['scroll'])     # led by the opening gap
        self.assertTrue(plan[2]['scroll'])      # no gap: it has to slide in

    def test_the_timeline_gap_itself_is_untouched(self):
        segments = video.timeline(INSTRUMENTAL_ROWS, 6.0)
        self.assertEqual(segments, [(0, 30, ''), (30, 60, '지나간 계절'), (60, 90, ''),
                                    (90, 132, '노래가 되는 순간'), (132, 180, '')])

    def test_preview_and_export_share_the_same_curve(self):
        item, values = self.state(2.2)
        # The preview derives the slide from the same seconds the export uses.
        self.assertAlmostEqual(values['scroll'], renderers.scroll_amount(.2/renderers.SCROLL_SECONDS))
        self.assertAlmostEqual(values['span'][0], 2.0)


@unittest.skipUnless(QT, 'PySide6 required for UI tests')
class StudioFamilies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self):
        from lyricsync.video_dialog import VideoDialog
        rows = [dict(start=.5, end=1., text='첫 번째 가사'), dict(start=1.5, end=2.5, text='두 번째 가사')]
        return VideoDialog('', rows, 3, video.settings(dict(title='테스트 제목')))

    def test_one_tile_per_category_and_only_that_category_in_the_list(self):
        dialog = self.dialog()
        self.assertEqual(len(dialog.style_buttons), len(STYLES))
        for family in STYLES:
            dialog.choose_style(family)
            self.assertEqual(dialog.active_style, family)
            keys = [dialog.gallery.item(i).data(Qt.UserRole) for i in range(dialog.gallery.count())]
            self.assertEqual(keys, list(FAMILIES[family]))
            self.assertTrue(all(CATALOG[key]['style'] == family for key in keys))
            self.assertIn(video.STYLES[family][0], dialog.gallery_title.text())
        dialog.close(); dialog.deleteLater()

    def test_a_template_key_still_selects_its_exact_template(self):
        dialog = self.dialog()
        for key in ('neon', 'noraebang', 'ytsoft', 'cassette', 'paper', 'focus'):
            dialog.template.setCurrentIndex(dialog.template.findData(key))
            self.assertEqual(dialog.read_options()['template'], key)
            self.assertEqual(dialog.active_style, CATALOG[key]['style'])
        dialog.close(); dialog.deleteLater()

    def test_the_dim_slider_reaches_the_saved_settings(self):
        dialog = self.dialog()
        self.assertEqual(dialog.dim.value(), 40)
        self.assertEqual(dialog.dim_value.text(), '40%')
        dialog.dim.setValue(75)
        self.assertEqual(dialog.dim_value.text(), '75%')
        self.assertEqual(dialog.read_options()['dim'], 75)
        # The slider cannot leave the validated range.
        dialog.dim.setValue(1000)
        self.assertEqual(dialog.read_options()['dim'], video.DIM_MAX)
        dialog.close(); dialog.deleteLater()

    def test_the_preview_renders_the_gap_frame_the_export_would(self):
        from lyricsync.video_dialog import VideoDialog
        dialog = VideoDialog('', INSTRUMENTAL_ROWS, 6.0,
                             video.settings(dict(template='ytlyrics', title='푸른 밤')))
        image = dialog.frame_at(2.6)
        grey = scan(image, lambda c: near(c, (158, 166, 178), 16), BAND)
        self.assertGreater(len(grey), 30, 'the studio preview keeps the upcoming line too')
        dialog.close(); dialog.deleteLater()


def silence(path, seconds=4, rate=16000):
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
        audio.writeframes(b'\x00\x00'*rate*seconds)
    return path


@unittest.skipUnless(QT and shutil.which('ffmpeg'), 'PySide6 with FFmpeg required')
class ExportKeepsTheCardAlive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def exported(self, template='ytlyrics'):
        audio = silence(self.folder/'음원.wav')
        output = self.folder/'영상.mp4'
        video.export_video(audio, INSTRUMENTAL_ROWS, 6, video.settings(dict(template=template)), output)
        frames = {}
        for when in (1.96, 2.05, 2.6, 3.5, 5.2):
            png = self.folder/f'f{when}.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(when), '-i', str(output),
                            '-frames:v', '1', str(png)], check=True)
            frames[when] = QImage(str(png))
        return frames

    def lyric_pixels(self, image, colour, tolerance=16):
        return scan(image, lambda c: near(c, colour, tolerance), BAND)

    def test_the_line_does_not_vanish_at_its_end(self):
        frames = self.exported()
        # The line ends at 2.0s; with the old fade the block was almost gone here.
        self.assertGreater(len(self.lyric_pixels(frames[1.96], (255, 255, 255))), 40,
                           'the last frame of a line still shows the line')
        self.assertGreater(len(self.lyric_pixels(frames[2.05], (158, 166, 178))), 20,
                           'and the next line is already waiting')

    def test_the_gap_and_the_slide_are_in_the_video(self):
        frames = self.exported()
        early = self.lyric_pixels(frames[2.05], (158, 166, 178))
        later = self.lyric_pixels(frames[2.6], (158, 166, 178))
        self.assertGreater(len(early), 20)
        self.assertGreater(len(later), 20)
        self.assertGreater(min(y for _, y in early), min(y for _, y in later)+30,
                           'the exported frames must move, not jump')
        self.assertGreater(len(self.lyric_pixels(frames[5.2], (158, 166, 178))), 20,
                           'the last line is held after the song ends')
        self.assertGreater(len(self.lyric_pixels(frames[3.5], (255, 255, 255))), 40)


if __name__ == '__main__':
    unittest.main()
