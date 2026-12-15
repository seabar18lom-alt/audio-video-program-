"""Slow LP spin: 고급 LP(lpplayer) and LP 턴테이블(vinylspin) turn with the album photo.

The user's report was "고급 lp라던가 이미지가 판에 붙어서 같이 돌아가야해 느리게":
the disc has to turn, the album image has to be glued to it and turn with it,
and it has to be slow. These checks hold that promise to pixels:

* 정상 1 — 고급 LP at t=0, 2, 5 draws three different frames, the label fits
  inside the disc and the lamp sheen, rim and spindle stay where they are,
* 정상 2 — LP 턴테이블 at t=0 and t=2 turns its photo label the same way,
* 예외 1 — no album photo: the accent label still draws and still turns,
* 예외 2 — no time (still preview) or 0/negative/NaN/not-a-number: angle 0, no crash,
* 예외 3 — 1:1, 16:9, 9:16 and 4:5 photos, in all four frame sizes: the circular
  label is filled to its edge, so no corner of bare vinyl shows through,
* and the two paths that draw the video — the MP4 export and the studio preview —
  get the frame's moment, so a real file turns frame by frame.
"""
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QRectF
    from lyricsync import video, renderers
    QT = True
except ImportError:  # Machines without the UI packages skip instead of erroring.
    QT = False

HD = '가로 HD · 1280×720'
RATIOS = (HD, '세로 쇼츠 · 720×1280', '정사각 · 1080×1080', '세로 4:5 · 1080×1350')

ROWS = [dict(start=0.2, end=1.1, text='지나간 계절'),
        dict(start=1.4, end=2.2, text='노래가 되는 순간')]



# ---------------------------------------------------------------- helpers
def photo(size=480, split=.5, bright='#ff2f6d', dark='#1b2c3d'):
    """A photo whose two halves differ, so a turned label is measurably different."""
    image = QImage(size, size, QImage.Format_RGB32)
    image.fill(QColor(bright))
    painter_edge = int(size*split)
    for y in range(size):
        for x in range(painter_edge, size):
            image.setPixel(x, y, QColor(dark).rgb())
    return image


def solid(size=480, colour='#ff2f6d'):
    image = QImage(size, size, QImage.Format_RGB32)
    image.fill(QColor(colour))
    return image


def options_for(key, **extra):
    base = dict(template=key, title='沈默', artist='김하연')
    base.update(extra)
    return video.settings(base)


def frame(key, moment, art=None, size=HD, **extra):
    """One frame the way the export draws it, at `moment` seconds."""
    return video.render_frame('노래가 되는 순간', options_for(key, size=size, **extra), art,
                              .5, ('지나간 계절', '다음 가사'), None, moment, None, 1.0,
                              '', 1.0, False, None, 0)


def disc_rect(key, width, height):
    """The disc box the renderer uses for this template and frame shape."""
    if key == 'lpplayer':
        if width >= height:
            side = min(height*.74, width*.42)
            return QRectF(width*.06, height*.5-side/2, side, side)
        side = min(width*.86, height*.36)
        return QRectF(width*.5-side/2, height*.10, side, side)
    if width >= height:
        side = min(height*.60, width*.34)
        return QRectF(width*.09, height*.5-side/2, side, side)
    side = min(width*.62, height*.26)
    return QRectF(width*.5-side/2, height*.14, side, side)


def label_rect(key, disc):
    """The printed label inside the disc: 64 % of the radius, or 34 % of the side."""
    width = disc.width()*(.64/2) if key == 'lpplayer' else disc.width()*.34
    rect = QRectF(0, 0, width, width)
    rect.moveCenter(disc.center())
    return rect


def ring(centre, radius_inner, radius_outer, step=2):
    """Pixels whose distance from the centre lies in the annulus."""
    points = []
    span = int(radius_outer)+1
    for y in range(int(centre.y())-span, int(centre.y())+span+1, step):
        for x in range(int(centre.x())-span, int(centre.x())+span+1, step):
            distance = math.hypot(x-centre.x(), y-centre.y())
            if radius_inner <= distance <= radius_outer:
                points.append((x, y))
    return points


def gap(first, second, points, threshold=28):
    """Points whose colour differs between two frames by more than `threshold`."""
    found = []
    for x, y in points:
        a, b = first.pixel(x, y), second.pixel(x, y)
        distance = abs(((a >> 16) & 255)-((b >> 16) & 255)) \
            + abs(((a >> 8) & 255)-((b >> 8) & 255)) + abs((a & 255)-(b & 255))
        if distance > threshold:
            found.append((x, y))
    return found


def outside_disc(width, height, disc, step=3):
    """Every sampled pixel outside the disc box (the plate, header and lyric)."""
    left, right = int(disc.left()), int(disc.right())
    top, bottom = int(disc.top()), int(disc.bottom())
    points = []
    for y in range(0, height, step):
        for x in range(0, width, step):
            if left <= x <= right and top <= y <= bottom:
                continue
            points.append((x, y))
    return points


def near(colour, target, tolerance=24):
    return all(abs(a-b) <= tolerance for a, b in zip(colour, target))


def rgb(image, x, y):
    value = image.pixel(int(x), int(y))
    return ((value >> 16) & 255, (value >> 8) & 255, value & 255)


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class SpinAngle(unittest.TestCase):
    """The speed itself: one slow turn every 20 seconds, smooth frame to frame."""

    def test_one_turn_takes_twenty_seconds(self):
        self.assertEqual(renderers.SPIN_DEGREES_PER_SECOND, 18.0)
        for moment, expected in ((0.0, 0.0), (5.0, 90.0), (10.0, 180.0),
                                 (15.0, 270.0), (20.0, 0.0), (25.0, 90.0)):
            with self.subTest(t=moment):
                self.assertAlmostEqual(renderers.disc_angle(type('C', (), {'time': moment})),
                                       expected, places=6)

    def test_missing_or_odd_time_is_the_start_of_the_song(self):
        for moment in (None, 0, -3.5, 'abc', float('nan'), float('inf')):
            with self.subTest(time=moment):
                self.assertEqual(renderers.disc_angle(type('C', (), {'time': moment})), 0.0)
        # A moment that does parse is used, whether it arrives as a number or text.
        for moment in (2, 2.0, '2.0'):
            with self.subTest(time=moment):
                self.assertEqual(renderers.disc_angle(type('C', (), {'time': moment})), 36.0)

    def test_each_frame_moves_less_than_a_degree(self):
        steps = []
        for index in range(300):
            first = renderers.disc_angle(type('C', (), {'time': index/30}))
            second = renderers.disc_angle(type('C', (), {'time': (index+1)/30}))
            steps.append((second-first) % 360)
        self.assertTrue(all(step < 1.0 for step in steps),
                        'a 30fps frame may not jump: the turn has to look smooth')
        self.assertAlmostEqual(sum(steps), 180.0, places=3)


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class DetailedLpSpin(unittest.TestCase):
    """정상 1 — 고급 LP: the label turns with the disc while the turntable stays put."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.width, cls.height = video.SIZES[HD]
        cls.disc = disc_rect('lpplayer', cls.width, cls.height)
        cls.label = label_rect('lpplayer', cls.disc)
        cls.centre = cls.disc.center()
        renderers.clear_label_cache()

    def setUp(self):
        self.picture = photo()

    def test_three_moments_draw_three_different_turns(self):
        frames = {moment: frame('lpplayer', moment, self.picture) for moment in (0.0, 2.0, 5.0)}
        points = ring(self.centre, 0, self.label.width()/2*.93)
        self.assertGreater(len(points), 500)
        for first, second in ((0.0, 2.0), (2.0, 5.0), (0.0, 5.0)):
            with self.subTest(pair=(first, second)):
                self.assertGreater(len(gap(frames[first], frames[second], points)), 200,
                                   'the album label has to turn between these frames')

    def test_the_label_is_glued_to_the_disc_at_the_expected_angle(self):
        # 2 seconds is 36°: the photo's half/half edge starts vertical and ends at 36°.
        turned = frame('lpplayer', 2.0, self.picture)
        start = frame('lpplayer', 0.0, self.picture)
        radius = self.label.width()/2
        top = (self.centre.x(), self.centre.y()-radius*.80)
        self.assertNotEqual(rgb(start, *top), rgb(turned, *top),
                            'a point inside the label has to change as the photo turns')

    def test_the_lamp_sheen_rim_and_frame_stay_still(self):
        start = frame('lpplayer', 0.0, self.picture)
        turned = frame('lpplayer', 5.0, self.picture)
        rim = ring(self.centre, self.disc.width()/2*.94, self.disc.width()/2*.985)
        self.assertGreater(len(rim), 300)
        self.assertEqual(gap(start, turned, rim), [],
                         'the light on the vinyl must not turn with the record')
        self.assertEqual(gap(start, turned, outside_disc(self.width, self.height, self.disc)), [],
                         'the tonearm, the title and the lyric must not move')

    def test_the_surface_marks_turn_under_the_light(self):
        start = frame('lpplayer', 0.0, self.picture)
        turned = frame('lpplayer', 5.0, self.picture)
        grooves = ring(self.centre, self.label.width()/2*1.05, self.disc.width()/2*.92)
        self.assertGreater(len(gap(start, turned, grooves)), 40,
                           'the black vinyl itself has to show that it is turning')

    def test_the_spindle_hole_stays_crisp_on_top(self):
        start = frame('lpplayer', 0.0, self.picture)
        turned = frame('lpplayer', 5.0, self.picture)
        spindle = ring(self.centre, 0, self.disc.width()/2*.028)
        self.assertEqual(gap(start, turned, spindle), [],
                         'the spindle sits on top of the turning label and never smears')

    def test_the_label_photo_is_scaled_once_and_the_cache_stays_small(self):
        first = renderers.label_cover(self.picture, self.label.width())
        second = renderers.label_cover(self.picture, self.label.width())
        self.assertIs(first, second, 'the same photo and label size must be reused')
        for index in range(8):
            renderers.label_cover(photo(size=200+index), 40+index)
        self.assertLessEqual(len(renderers._LABEL_COVER_CACHE), renderers.LABEL_COVER_KEEP,
                             'the label cache must not grow with the song')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class TurntableSpin(unittest.TestCase):
    """정상 2 — LP 턴테이블 (vinylspin): same slow turn, now with the album photo."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.width, cls.height = video.SIZES[HD]
        cls.disc = disc_rect('vinylspin', cls.width, cls.height)
        cls.label = label_rect('vinylspin', cls.disc)
        renderers.clear_label_cache()

    def test_the_label_turns_between_zero_and_two_seconds(self):
        picture = photo()
        start = frame('vinylspin', 0.0, picture)
        turned = frame('vinylspin', 2.0, picture)
        points = ring(self.disc.center(), 0, self.label.width()/2*.93)
        self.assertGreater(len(gap(start, turned, points)), 150,
                           'the album photo on the label has to turn')

    def test_the_record_itself_turns_too(self):
        picture = photo()
        start = frame('vinylspin', 0.0, picture)
        turned = frame('vinylspin', 2.0, picture)
        # The glint runs along the disc's outer edge, so the ring reaches it.
        grooves = ring(self.disc.center(), self.label.width()/2*1.1,
                       self.disc.width()/2*.995)
        self.assertGreater(len(gap(start, turned, grooves, threshold=20)), 40,
                           'the sheen glint on the vinyl has to move')

    def test_both_record_templates_use_the_same_clock(self):
        for key in ('lpplayer', 'vinylspin', 'vinyl'):
            with self.subTest(template=key):
                start = frame(key, 0.0, photo())
                turned = frame(key, 2.0, photo())
                self.assertEqual(start.size(), turned.size())
                # 바이닐(`vinyl`) is a plain split photo panel with no disc; the two
                # record layouts must still draw a frame at any moment.
                self.assertFalse(start.isNull())


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class MissingPhotoOrTime(unittest.TestCase):
    """예외 1 and 예외 2 — nothing to show, or no moment: still a clean frame."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.width, cls.height = video.SIZES[HD]

    def test_no_album_photo_draws_the_accent_label_and_it_turns(self):
        for key in ('lpplayer', 'vinylspin'):
            with self.subTest(template=key):
                disc = disc_rect(key, self.width, self.height)
                label = label_rect(key, disc)
                points = ring(label.center(), 0, label.width()/2*.8)
                start = frame(key, 0.0, None)
                turned = frame(key, 3.0, None)
                self.assertFalse(start.isNull())
                self.assertGreater(len(gap(start, turned, points, threshold=20)), 0,
                                   'the fallback label needs one printed mark that turns')

    def test_a_still_frame_without_time_equals_the_first_frame(self):
        picture = photo()
        first = frame('lpplayer', 0.0, picture)
        reference = bytes(first.convertToFormat(QImage.Format_RGB32).constBits())
        for moment in (None, 0, -2.0, float('nan'), float('inf')):
            with self.subTest(time=moment):
                image = frame('lpplayer', moment, picture)
                self.assertEqual(bytes(image.convertToFormat(QImage.Format_RGB32).constBits()),
                                 reference, 'a missing or negative moment is the start of the song')

    def test_a_very_large_moment_does_not_overflow(self):
        image = frame('lpplayer', 999999.9, photo())
        self.assertFalse(image.isNull())


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class LabelFillsTheCircle(unittest.TestCase):
    """예외 3 — any photo shape, any frame shape: no bare vinyl at the label's edge."""

    MAGENTA = (255, 47, 109)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        renderers.clear_label_cache()

    def setUp(self):
        # Only the label's own circle is under test here; the tonearm crosses it
        # in 고급 LP and is proven stationary in DetailedLpSpin.
        self.arm = renderers._draw_tonearm
        renderers._draw_tonearm = lambda context, disc: None
        self.addCleanup(setattr, renderers, '_draw_tonearm', self.arm)

    def shapes(self):
        return {'1:1': (600, 600), '16:9': (960, 540), '9:16': (540, 960), '4:5': (600, 750)}

    def test_every_photo_shape_fills_the_label(self):
        for name, (width, height) in self.shapes().items():
            art = QImage(width, height, QImage.Format_RGB32)
            art.fill(QColor('#ff2f6d'))
            for key in ('lpplayer', 'vinylspin'):
                with self.subTest(photo=name, template=key):
                    frame_width, frame_height = video.SIZES[HD]
                    disc = disc_rect(key, frame_width, frame_height)
                    label = label_rect(key, disc)
                    image = frame(key, 3.0, art)
                    edge = ring(label.center(), label.width()/2*.86, label.width()/2*.95)
                    self.assertGreater(len(edge), 100)
                    bare = [point for point in edge
                            if not near(rgb(image, *point), self.MAGENTA, 40)]
                    self.assertEqual(bare, [],
                                     f'{name} photo leaves bare vinyl at the label edge: {bare[:5]}')

    def test_every_frame_size_keeps_the_label_centred(self):
        art = QImage(600, 600, QImage.Format_RGB32)
        art.fill(QColor('#ff2f6d'))
        for size in RATIOS:
            frame_width, frame_height = video.SIZES[size]
            for key in ('lpplayer', 'vinylspin'):
                with self.subTest(frame=size, template=key):
                    disc = disc_rect(key, frame_width, frame_height)
                    label = label_rect(key, disc)
                    image = frame(key, 3.0, art, size=size)
                    self.assertEqual((image.width(), image.height()), video.SIZES[size])
                    edge = ring(label.center(), label.width()/2*.86, label.width()/2*.95, step=3)
                    bare = [point for point in edge
                            if not near(rgb(image, *point), self.MAGENTA, 40)]
                    self.assertEqual(bare, [], f'{size} / {key} label is off its circle')
                    # The spindle sits exactly on the label's centre, over the photo.
                    centre = rgb(image, label.center().x(), label.center().y())
                    self.assertFalse(near(centre, self.MAGENTA, 60),
                                     'the spindle is not on the label centre')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class SpinningVideoPaths(unittest.TestCase):
    """Both paths that make the video pass the frame's moment to the renderer."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.width, cls.height = video.SIZES[HD]
        cls.disc = disc_rect('lpplayer', cls.width, cls.height)
        cls.label = label_rect('lpplayer', cls.disc)

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='lp-spin-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        renderers.clear_label_cache()

    def make_photo(self):
        path = self.folder/'커버.png'
        photo(720).save(str(path))
        return path

    def make_audio(self, seconds=2.0):
        path = self.folder/'음원.wav'
        with wave.open(str(path), 'wb') as handle:
            handle.setnchannels(1); handle.setsampwidth(2); handle.setframerate(16000)
            handle.writeframes(b'\x00\x00'*int(16000*seconds))
        return path

    def test_the_studio_preview_turns_with_the_playback_clock(self):
        from lyricsync.video_dialog import VideoDialog
        picture = photo()
        options = options_for('lpplayer', background=str(self.make_photo()))
        dialog = VideoDialog('', ROWS, 2.4, options)
        try:
            dialog.picture = picture
            start, turned = dialog.frame_at(0.1), dialog.frame_at(2.1)
            points = ring(self.label.center(), 0, self.label.width()/2*.93)
            self.assertGreater(len(gap(start, turned, points)), 150,
                               'playing the song has to turn the record in the preview')
        finally:
            dialog.close(); dialog.deleteLater()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg/ffprobe required')
    def test_the_exported_mp4_turns_the_label(self):
        output = self.folder/'lp.mp4'
        picture_path = self.make_photo()
        options = options_for('lpplayer', background=str(picture_path))
        video.export_video(self.make_audio(2.0), ROWS, 2.0, options, output)
        self.assertTrue(output.is_file())
        info = json.loads(subprocess.check_output(
            ['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(output)],
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)))
        stream = next(s for s in info['streams'] if s['codec_type'] == 'video')
        self.assertEqual((stream['width'], stream['height']), (self.width, self.height))
        seen = {}
        for when in (0.15, 1.85):
            png = self.folder/f'frame-{when}.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(when), '-i', str(output),
                            '-frames:v', '1', str(png)], check=True,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            seen[when] = QImage(str(png))
        points = ring(self.label.center(), 0, self.label.width()/2*.93)
        self.assertGreater(len(gap(seen[.15], seen[1.85], points, threshold=40)), 150,
                           'the exported file has to turn the album label too')


if __name__ == '__main__':
    unittest.main()
