"""v0.8 stage 1: karaoke lyric card and word timestamp preservation."""
import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from lyricsync import project
from lyricsync.core import align_words_to_lines

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from lyricsync import video
    QT = True
except ImportError:
    QT = False
try:
    from PySide6.QtMultimedia import QMediaPlayer
    from PySide6.QtTest import QTest
    from lyricsync.gui_v2 import MainWindow
    GUI = QT
except ImportError:
    GUI = False

WORDS = [{'word': '우리의', 'start': 1.0, 'end': 1.3},
         {'word': '이야기가', 'start': 1.3, 'end': 1.9},
         {'word': '노래가', 'start': 2.4, 'end': 2.8},
         {'word': '되는', 'start': 2.8, 'end': 3.1},
         {'word': '순간', 'start': 3.1, 'end': 3.6}]


class AlignmentKeepsWords(unittest.TestCase):
    def test_exact_match_attaches_words_to_each_line(self):
        rows = align_words_to_lines(['우리의 이야기가', '노래가 되는 순간'], WORDS)
        self.assertEqual([r['start'] for r in rows], [1.0, 2.4])
        self.assertEqual([r['end'] for r in rows], [1.9, 3.6])
        self.assertEqual([w['word'] for w in rows[0]['words']], ['우리의', '이야기가'])
        self.assertEqual([w['word'] for w in rows[1]['words']], ['노래가', '되는', '순간'])
        self.assertEqual(rows[1]['words'][1], {'word': '되는', 'start': 2.8, 'end': 3.1})

    def test_recognised_text_with_punctuation_and_spacing_still_matches(self):
        lines = ['사랑이 떠나갔어', '오늘도 그대']
        words = [{'word': '사랑이,', 'start': 1, 'end': 1.5}, {'word': '떠나갔어.', 'start': 1.5, 'end': 2.2},
                 {'word': '오늘도', 'start': 3, 'end': 3.4}, {'word': '그대', 'start': 3.4, 'end': 3.9}]
        rows = align_words_to_lines(lines, words)
        self.assertEqual([r['start'] for r in rows], [1.0, 3.0])
        self.assertEqual(len(rows[0]['words']), 2)

    def test_a_different_particle_is_forgiven(self):
        rows = align_words_to_lines(['사랑은 떠나갔어'], [{'word': '사랑이', 'start': 1, 'end': 1.5},
                                                   {'word': '떠나갔어', 'start': 1.5, 'end': 2.2}])
        self.assertEqual(rows[0]['start'], 1.0)
        self.assertEqual(rows[0]['end'], 2.2)

    def test_strict_mode_rejects_any_difference(self):
        with self.assertRaises(ValueError):
            align_words_to_lines(['사랑은 떠나갔어'], [{'word': '사랑이', 'start': 1, 'end': 1.5}], strict=True)

    def test_unrelated_transcript_still_raises(self):
        with self.assertRaises(ValueError):
            align_words_to_lines(['다른 가사'], [{'word': '틀린 가사', 'start': 1, 'end': 2}])
        with self.assertRaises(ValueError):
            align_words_to_lines(['가사'], [])
        with self.assertRaises(ValueError):
            align_words_to_lines(['가사'], [{'word': '   ', 'start': 1, 'end': 2}])

    def test_blank_line_stays_untimed_without_breaking_the_others(self):
        rows = align_words_to_lines(['우리의 이야기가', '', '노래가 되는 순간'], WORDS)
        self.assertEqual(len(rows), 3)
        self.assertIsNone(rows[1]['start'])
        self.assertEqual(rows[2]['start'], 2.4)

    def test_word_times_must_be_numbers(self):
        for item in ({'word': '가', 'start': 'x', 'end': 2}, {'word': '가', 'start': 2, 'end': 1},
                     {'word': None, 'start': 1, 'end': 2}, 'not a word'):
            with self.assertRaises(ValueError):
                align_words_to_lines(['가'], [item])


def rows_with_words():
    return [dict(start=1.0, end=1.9, text='우리의 이야기가',
                 words=[dict(word='우리의', start=1.0, end=1.3), dict(word='이야기가', start=1.3, end=1.9)]),
            dict(start=2.4, end=3.6, text='노래가 되는 순간',
                 words=[dict(word='노래가', start=2.4, end=2.8), dict(word='되는', start=2.8, end=3.1),
                        dict(word='순간', start=3.1, end=3.6)])]


class ProjectKeepsWords(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.path = self.folder/'단어 프로젝트.json'

    def tearDown(self): self.tmp.cleanup()

    def test_save_and_load_keep_word_timestamps(self):
        data = dict(version=2, audio='', rows=rows_with_words(), language='ko')
        project.write(self.path, data)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf8'))['rows'][0]['words'][0]['word'], '우리의')
        self.assertEqual(project.read(self.path)['rows'], data['rows'])

    def test_v1_project_without_words_still_loads(self):
        self.path.write_text(json.dumps(dict(version=1, audio='', rows=[dict(start=1, text='가사')])), encoding='utf8')
        self.assertNotIn('words', project.read(self.path)['rows'][0])

    def test_malformed_words_are_rejected(self):
        broken = [dict(word='가', start=float('nan'), end=2),
                  dict(word='가', start=2, end=1),
                  dict(word=7, start=1, end=2),
                  'text', {'start': 1, 'end': 2}]
        for words in (broken, 'words', {'word': '가'}):
            data = dict(version=2, audio='', rows=[dict(start=1, end=2, text='가사', words=words)])
            with self.assertRaises(ValueError):
                project.write(self.path, data)

    def test_whole_line_shift_moves_words(self):
        shifted = project.shift(rows_with_words(), [0], .5)
        self.assertEqual(shifted[0]['start'], 1.5)
        self.assertEqual(shifted[0]['words'][0]['start'], 1.5)
        self.assertEqual(shifted[0]['words'][1]['end'], 2.4)

    def test_edge_only_shift_leaves_words_alone(self):
        shifted = project.shift(rows_with_words(), [0], .2, 'start')
        self.assertEqual(shifted[0]['start'], 1.2)
        self.assertEqual(shifted[0]['words'][0]['start'], 1.0)


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class KaraokeMath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fraction_follows_words_and_holds_between_them(self):
        self.assertEqual(video.karaoke_fraction(WORDS, 0.5), 0.0)
        first = video.karaoke_fraction(WORDS, 1.15)     # inside '우리의'
        self.assertTrue(0 < first < .25)
        gap = video.karaoke_fraction(WORDS, 2.0)        # between '이야기가' and '노래가'
        self.assertAlmostEqual(gap, video.karaoke_fraction(WORDS, 2.35))
        self.assertAlmostEqual(gap, video.karaoke_fraction(WORDS, 2.4))
        self.assertEqual(video.karaoke_fraction(WORDS, 4.0), 1.0)

    def test_fraction_without_words_is_the_line_progress(self):
        self.assertIsNone(video.karaoke_fraction(None, 3.0))
        self.assertIsNone(video.karaoke_fraction([], 3.0))
        self.assertEqual(video.frame_fill(.42), .42)
        self.assertAlmostEqual(video.frame_fill(.42, WORDS, 4.0), 1.0)
        for value in (-1, 1.4):
            self.assertTrue(0.0 <= video.frame_fill(value) <= 1.0)

    def test_phase_count_is_smooth_beyond_the_old_cap(self):
        self.assertEqual(video.phase_count(3), 12)      # floor
        self.assertEqual(video.phase_count(30), 20)     # one step per 1.5 frames
        self.assertEqual(video.phase_count(90), 60)     # 2 seconds: ceiling
        self.assertEqual(video.phase_count(600), 60)
        self.assertGreater(video.phase_count(30), 12)

    def test_phase_budget_limits_a_long_song(self):
        self.assertEqual(video.phase_budget(0), 60)
        self.assertEqual(video.phase_budget(20), 60)
        self.assertEqual(video.phase_budget(50), 30)
        self.assertEqual(video.phase_budget(200), 12)


def scan(image, predicate, area):
    """Pixels in area (x0,y0,x1,y1) whose colour satisfies predicate."""
    image = image.convertToFormat(QImage.Format_RGB32)
    found = []
    for y in range(area[1], area[3], 2):
        for x in range(area[0], area[2], 2):
            rgb = image.pixel(x, y)
            if predicate(((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255)):
                found.append((x, y))
    return found


def near(colour, target, tolerance=8):
    return all(abs(a-b) <= tolerance for a, b in zip(colour, target))


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class LyricCardContrast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.options = video.settings(dict(title='푸른 밤', artist='HAYEON'))

    def frame(self, text='짧은 가사 한 줄', progress=.5, adjacent=('지나간 계절', '다음 가사'), words=None, time=None):
        return video.render_frame(text, self.options, None, progress, adjacent, words, time)

    def test_neighbours_are_gray_and_much_smaller_than_the_current_line(self):
        image = self.frame('짧은 가사 한 줄', .5)
        above = scan(image, lambda c: near(c, (158, 166, 178)), (600, 170, 1260, 290))
        below = scan(image, lambda c: near(c, (158, 166, 178)), (600, 480, 1260, 600))
        current = scan(image, lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        self.assertGreater(len(above), 30, 'the previous line should be #9ea6b2')
        self.assertGreater(len(below), 30, 'the next line should be #9ea6b2')
        self.assertGreater(len(current), 60, 'the current line should be drawn in white')
        def height(points): return max(y for _, y in points) - min(y for _, y in points)
        self.assertGreater(height(current), height(above)*1.25)
        self.assertGreater(height(current), height(below)*1.25)
        self.assertLess(max(x for x, _ in above) - min(x for x, _ in above), 200)

    def test_current_line_is_dim_before_it_is_sung(self):
        empty = scan(self.frame(progress=0.0), lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        full = scan(self.frame(progress=1.0), lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        self.assertLess(len(empty), len(full))
        self.assertLess(len(empty), 40, 'unsung text must not be crisp white')

    def test_highlight_sweeps_left_to_right(self):
        early = scan(self.frame(progress=.25), lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        late = scan(self.frame(progress=.85), lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        self.assertGreater(min(x for x, _ in late), min(x for x, _ in early) - 4)
        self.assertGreater(max(x for x, _ in late), max(x for x, _ in early) + 20)

    def test_word_timestamps_place_the_highlight(self):
        # 2.4s is the start of '노래가': the first word is complete, nothing after it.
        image = self.frame('노래가 되는 순간', .5, ('지나간 계절', '다음 가사'), WORDS, 2.4)
        sung = scan(image, lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        whole = scan(self.frame('노래가 되는 순간', 1.0, ('지나간 계절', '다음 가사'), WORDS, 4.0),
                     lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
        self.assertGreater(len(whole), len(sung)*1.6)
        self.assertLess(max(x for x, _ in sung), max(x for x, _ in whole) - 40)

    def test_a_very_long_neighbour_does_not_break_the_frame(self):
        image = self.frame('짧은 가사', .5, ('아주 긴 이전 가사 '*40, '아주 긴 다음 가사 '*40))
        self.assertFalse(image.isNull())

    def test_square_and_portrait_keep_the_card(self):
        for size in ('세로 쇼츠 · 720×1280', '정사각 · 1080×1080'):
            options = video.settings(dict(self.options, size=size))
            image = video.render_frame('우리의 이야기가', options, None, 1.0, ('지나간 계절', '다음 가사'))
            self.assertEqual((image.width(), image.height()), video.SIZES[size])
            self.assertFalse(image.isNull())
            white = scan(image, lambda c: near(c, (255, 255, 255)),
                         (0, int(image.height()*.45), image.width(), int(image.height()*.95)))
            self.assertGreater(len(white), 40)


@unittest.skipUnless(QT and shutil.which('ffmpeg') and shutil.which('ffprobe'), 'PySide6 with FFmpeg required')
class KaraokeExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self): self.tmp.cleanup()

    def make_audio(self, seconds=4):
        path = self.folder/'음원.wav'
        with wave.open(str(path), 'wb') as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000)
            audio.writeframes(b'\x00\x00'*16000*seconds)
        return path

    def test_exported_frames_show_the_wipe_advancing(self):
        rows = [dict(start=1.0, end=3.6, text='노래가 되는 순간', words=WORDS)]
        output = self.folder/'노래방.mp4'
        video.export_video(self.make_audio(), rows, 4, video.settings({}), output)
        positions = []
        # 3.3s: stage 2 fades the last 0.24s of a line out, so sample before it.
        for when in (1.4, 2.0, 3.0, 3.3):
            png = self.folder/f'f{when}.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(when), '-i', str(output),
                            '-frames:v', '1', str(png)], check=True)
            white = scan(QImage(str(png)), lambda c: near(c, (255, 255, 255)), (600, 300, 1260, 470))
            positions.append(max(x for x, _ in white) if white else 0)
        self.assertEqual(positions, sorted(positions))
        self.assertGreater(positions[-1], positions[0] + 40)


@unittest.skipUnless(GUI, 'PySide6 with QtMultimedia required for editor tests')
class WordsInEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with patch('lyricsync.gui_v2.QStandardPaths.writableLocation', return_value=self.tmp.name):
            self.window = MainWindow()
        self.window.show(); QTest.qWait(20)

    def tearDown(self):
        self.window.dirty = False
        self.window.close(); self.window.deleteLater(); QTest.qWait(20)
        self.tmp.cleanup()

    def test_editing_a_lyric_drops_only_its_own_word_times(self):
        w = self.window
        w.rows = rows_with_words(); w.refresh()
        self.assertEqual(w.rows[0]['words'][0]['word'], '우리의')
        w.table.item(0, 2).setText('고친 가사')
        self.assertNotIn('words', w.rows[0])
        self.assertEqual(w.rows[1]['words'][0]['word'], '노래가')

    def test_alignment_status_reports_kept_word_timing(self):
        w = self.window
        w.rows = []
        w.on_aligned(rows_with_words())
        self.assertIn('단어 타이밍 2줄', w.status.text())


if __name__ == '__main__':
    unittest.main()
