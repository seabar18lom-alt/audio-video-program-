"""v0.8 stage 2: real audio spectrum, 30fps rawvideo pipeline and live preview."""
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtMultimedia import QMediaPlayer
    from lyricsync import video
    QT = True
except ImportError:  # Machines without the UI packages skip instead of erroring.
    from lyricsync import video
    QT = False


def write_tones(path, tones=(0, 260, 950, 2100), rate=16000, amplitude=9000):
    """One second per tone, each sitting on a spectrum band: 0, 260, 950, 2100Hz."""
    frames = bytearray()
    for frequency in tones:
        for index in range(rate):
            value = 0 if not frequency else int(amplitude*math.sin(2*math.pi*frequency*index/rate))
            frames += struct.pack('<h', value)
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
        audio.writeframes(bytes(frames))
    return path


def write_silence(path, seconds=3, rate=16000):
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
        audio.writeframes(b'\x00\x00'*rate*seconds)
    return path


def near(colour, target, tolerance=8):
    return all(abs(a-b) <= tolerance for a, b in zip(colour, target))


def scan(image, predicate, area):
    image = image.convertToFormat(QImage.Format_RGB32)
    found = []
    for y in range(area[1], area[3]):
        for x in range(area[0], area[2], 2):
            rgb = image.pixel(x, y)
            if predicate(((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255)):
                found.append((x, y))
    return found


def region_difference(first, second, area):
    """Mean per-channel difference of two frames inside area."""
    first = first.convertToFormat(QImage.Format_RGB32)
    second = second.convertToFormat(QImage.Format_RGB32)
    total, count = 0, 0
    for y in range(area[1], area[3], 2):
        for x in range(area[0], area[2], 2):
            a, b = first.pixel(x, y), second.pixel(x, y)
            total += abs(((a >> 16) & 255)-((b >> 16) & 255))
            total += abs(((a >> 8) & 255)-((b >> 8) & 255))
            total += abs((a & 255)-(b & 255))
            count += 3
    return total/max(1, count)


@unittest.skipUnless(QT, 'PySide6 required for spectrum tests')
class SpectrumAnalysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.audio = write_tones(self.folder/'톤 음원.wav')

    def tearDown(self): self.tmp.cleanup()

    def test_bands_follow_the_tones_and_stay_quiet_in_silence(self):
        spectrum = video.analyze_spectrum(self.audio, 4)
        self.assertEqual(len(spectrum), 4*video.FPS)
        self.assertEqual(spectrum.fps, 30)
        self.assertAlmostEqual(spectrum.duration, 4, delta=.05)
        silence = spectrum.at(.5)
        self.assertLess(max(silence), .05, silence)
        low = spectrum.at(1.5)
        self.assertGreater(low[3], .8, low)          # 260Hz band carries the note
        self.assertLess(max(low[8], low[9]), .1, low)   # nothing up at 2kHz+
        middle = spectrum.at(2.5)
        self.assertGreater(middle[6], .8, middle)    # 950Hz band
        high = spectrum.at(3.5)
        self.assertGreater(high[8], .8, high)        # 2100Hz band
        self.assertLess(high[0], .1, high)

    def test_values_are_normalised_and_bars_interpolate(self):
        spectrum = video.analyze_spectrum(self.audio, 4)
        for moment in (0, .9, 1.7, 2.9, 3.99, 9):
            values = spectrum.at(moment)
            self.assertEqual(len(values), len(video.SPECTRUM_BANDS))
            self.assertTrue(all(0 <= value <= 1 for value in values), values)
        self.assertIsNone(spectrum.at(None))
        bars = spectrum.bars(1.5, 35)
        self.assertEqual(len(bars), 35)
        self.assertTrue(all(0 <= value <= 1 for value in bars))
        self.assertGreaterEqual(spectrum.level(1.5), spectrum.level(.5))
        self.assertEqual(spectrum.at(9), spectrum.at(3.99))

    def test_analysis_is_cached_and_cancellable(self):
        first = video.analyze_spectrum(self.audio, 4)
        self.assertIs(video.analyze_spectrum(self.audio, 4), first)
        cancel = threading.Event(); cancel.set()
        with self.assertRaises(video.Cancelled):
            video.analyze_spectrum(self.audio, 4, cancel=cancel)

    def test_missing_audio_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            video.analyze_spectrum(self.folder/'없는 파일.wav')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class SpectrumRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.audio = write_tones(self.folder/'톤 음원.wav')
        self.spectrum = video.analyze_spectrum(self.audio, 4)
        self.options = video.settings(dict(template='vinyl', size='가로 HD · 1280×720'))

    def tearDown(self): self.tmp.cleanup()

    def test_visualizer_bars_react_to_the_low_and_high_tones(self):
        bars = (115, 560, 1265, 610)
        low = video.render_frame('가사', self.options, None, 0, None, None, 1.5, self.spectrum)
        high = video.render_frame('가사', self.options, None, 0, None, None, 3.5, self.spectrum)  # 2100Hz
        decorative = video.render_frame('가사', self.options, None, 0, None, None, 1.5)
        self.assertGreater(region_difference(low, decorative, bars), .4,
                           'real spectrum must differ from the decorative curve')
        # The 260Hz note fills the left third; the 2100Hz note fills the right.
        accent = (223, 174, 105)     # vinyl accent #dfae69
        left_low = scan(low, lambda c: near(c, accent, 12), (115, 560, 500, 610))
        right_low = scan(low, lambda c: near(c, accent, 12), (900, 560, 1265, 610))
        left_high = scan(high, lambda c: near(c, accent, 12), (115, 560, 500, 610))
        right_high = scan(high, lambda c: near(c, accent, 12), (900, 560, 1265, 610))
        self.assertGreater(len(left_low), 10)
        self.assertGreater(len(right_high), 10)
        self.assertLess(len(right_low), len(left_low)/3)
        self.assertLess(len(left_high), len(right_high)/3)

    def test_without_a_spectrum_the_bars_stay_decorative(self):
        first = video.render_frame('가사', self.options, None, .2)
        second = video.render_frame('가사', self.options, None, .7)
        self.assertGreater(region_difference(first, second, (115, 560, 1265, 610)), .3)

    def test_lyric_card_adds_a_spectrum_strip_without_touching_the_lyrics(self):
        options = video.settings(dict(template='ytlyrics', size='가로 HD · 1280×720',
                                      title='푸른 밤', artist='HAYEON'))
        plain = video.render_frame('짧은 가사 한 줄', options, None, .5, ('이전 가사', '다음 가사'),
                                   None, 3.5)
        live = video.render_frame('짧은 가사 한 줄', options, None, .5, ('이전 가사', '다음 가사'),
                                  None, 3.5, self.spectrum)
        strip = (576, 600, 1216, 650)
        self.assertGreater(region_difference(plain, live, strip), .5,
                           'the band strip below the card should react to the audio')
        self.assertLess(region_difference(plain, live, (600, 300, 1260, 470)), .2,
                        'the lyric text itself must not change')

    def test_line_fade_lowers_only_the_lyric_opacity(self):
        options = video.settings(dict(template='ytsoft', size='가로 HD · 1280×720'))
        area = (600, 300, 1260, 470)
        full = video.render_frame('부드러운 가사', options, None, .5, ('이전', '다음'), None, 2, None, 1.0)
        half = video.render_frame('부드러운 가사', options, None, .5, ('이전', '다음'), None, 2, None, .5)
        gone = video.render_frame('부드러운 가사', options, None, .5, ('이전', '다음'), None, 2, None, 0.0)
        counts = [len(scan(frame, lambda c: near(c, (255, 255, 255), 12), area))
                  for frame in (full, half, gone)]
        self.assertGreater(counts[0], counts[1])
        self.assertEqual(counts[2], 0)
        self.assertEqual(counts[2], 0)

    def test_transition_alpha_holds_through_the_line(self):
        self.assertEqual(video.transition_alpha(0, 2, 2), 0.0)
        self.assertEqual(video.transition_alpha(1, 1, 2), 1.0)
        self.assertAlmostEqual(video.transition_alpha(2, 0, 2), 0.0)
        self.assertEqual(video.transition_alpha(.1, .1, .3), 1.0)   # short cues do not fade
        self.assertTrue(0 < video.transition_alpha(.16, 1, 2) < 1)


@unittest.skipUnless(QT and shutil.which('ffmpeg') and shutil.which('ffprobe'),
                     'PySide6 with FFmpeg required for encoding tests')
class RawVideoPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.rows = [dict(start=.5, end=1.5, text='첫 번째 가사'),
                     dict(start=2.0, end=3.3, text='두 번째 가사')]

    def tearDown(self): self.tmp.cleanup()

    def probe(self, path, frames=False):
        command = ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json']
        if frames:
            command = ['ffprobe', '-v', 'error', '-count_frames', '-show_streams',
                       '-show_format', '-of', 'json']
        return json.loads(subprocess.check_output(command + [str(path)]))

    def test_mp4_holds_every_30fps_frame(self):
        audio = write_silence(self.folder/'음원.wav', 3)
        output = self.folder/'결과.mp4'
        progress = []
        video.export_video(audio, self.rows, 3, video.settings({}), output,
                           progress=lambda value, message: progress.append(value))
        data = self.probe(output, frames=True)
        stream = next(s for s in data['streams'] if s['codec_type'] == 'video')
        self.assertEqual((stream['width'], stream['height']), (1280, 720))
        self.assertEqual(stream['codec_name'], 'h264')
        self.assertEqual(stream['r_frame_rate'], '30/1')
        self.assertEqual(int(stream['nb_read_frames']), 90)
        self.assertTrue(any(s['codec_name'] == 'aac' for s in data['streams']))
        self.assertAlmostEqual(float(data['format']['duration']), 3, delta=.08)
        self.assertEqual(progress[-1], 100)
        self.assertEqual(progress, sorted(progress), 'progress must never go backwards')

    def test_no_intermediate_frames_are_left_on_disk(self):
        audio = write_silence(self.folder/'음원.wav', 4)
        output = self.folder/'결과.mp4'
        video.export_video(audio, self.rows, 4, video.settings(dict(template='neon')), output)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ['결과.mp4', '음원.wav'])

    def test_fade_reaches_the_encoded_file(self):
        audio = write_silence(self.folder/'음원.wav', 3)
        output = self.folder/'결과.mp4'
        options = video.settings(dict(template='ytsoft'))
        video.export_video(audio, self.rows, 3, options, output)
        area = (600, 300, 1260, 470)
        counts = []
        for when in (0.55, 1.0):
            png = self.folder/f'f{when}.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(when), '-i', str(output),
                            '-frames:v', '1', str(png)], check=True)
            counts.append(len(scan(QImage(str(png)), lambda c: near(c, (255, 255, 255), 12), area)))
        self.assertLess(counts[0], counts[1], counts)

    def test_cancel_midway_preserves_the_old_file(self):
        audio = write_silence(self.folder/'음원.wav', 3)
        output = self.folder/'기존.mp4'; output.write_bytes(b'old video')
        cancel = threading.Event()
        def progress(value, message):
            if value >= 20: cancel.set()
        with self.assertRaises(video.Cancelled):
            video.export_video(audio, self.rows, 3, video.settings({}), output, cancel, progress)
        self.assertEqual(output.read_bytes(), b'old video')
        self.assertEqual(list(self.folder.glob('lyrics-video-*')), [])

    def test_broken_encoder_reports_errors_txt(self):
        import sys
        audio = write_silence(self.folder/'음원.wav', 4)
        output = self.folder/'기존.mp4'; output.write_bytes(b'old video')
        with patch('lyricsync.video.find_ffmpeg', return_value=sys.executable):
            with self.assertRaises(RuntimeError) as error:
                video.export_video(audio, self.rows, 4, video.settings({}), output)
        self.assertIn('영상 내보내기 실패', str(error.exception))
        self.assertEqual(output.read_bytes(), b'old video')


@unittest.skipUnless(QT, 'PySide6 required for dialog tests')
class LivePreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.audio = str(write_tones(self.folder/'톤 음원.wav'))
        self.rows = [dict(start=.5, end=1.2, text='첫 번째 가사'),
                     dict(start=2.0, end=3.2, text='두 번째 가사', words=[
                         dict(word='두 번째', start=2.0, end=2.6), dict(word='가사', start=2.6, end=3.2)])]
        from lyricsync.video_dialog import VideoDialog
        self.dialog = VideoDialog(self.audio, self.rows, 4, video.settings({}))
        self.dialog.show(); QTest.qWait(30)

    def tearDown(self):
        self.dialog.close(); self.dialog.deleteLater(); QTest.qWait(20)
        self.tmp.cleanup()

    def wait_spectrum(self, seconds=8):
        deadline = time.monotonic() + seconds
        while self.dialog.spectrum is None and time.monotonic() < deadline:
            QTest.qWait(50)
        return self.dialog.spectrum

    def test_controls_start_in_a_stopped_state(self):
        self.assertFalse(self.dialog.playing)
        self.assertFalse(self.dialog.tick_timer.isActive())
        self.assertEqual(self.dialog.seek.maximum(), 4000)
        self.assertEqual(self.dialog.time_label.text(), '0:00 / 0:04')
        self.assertEqual(self.dialog.play_button.text(), '▶ 싱크 미리보기')

    def test_play_pause_and_stop_keep_the_player_in_step(self):
        dialog = self.dialog
        dialog.start_sync_preview()
        self.assertTrue(dialog.playing)
        self.assertTrue(dialog.tick_timer.isActive())
        self.assertIn('일시정지', dialog.play_button.text())
        QTest.qWait(200)
        self.assertIsNotNone(dialog.preview.pixmap())
        self.assertFalse(dialog.preview.pixmap().isNull())
        self.assertGreater(dialog.position_seconds, 0)
        dialog.pause_sync_preview()
        self.assertFalse(dialog.playing)
        self.assertFalse(dialog.tick_timer.isActive())
        self.assertIn('이어서', dialog.play_button.text())
        dialog.start_sync_preview()
        self.assertTrue(dialog.tick_timer.isActive())
        dialog.stop_sync_preview()
        self.assertFalse(dialog.playing)
        self.assertFalse(dialog.tick_timer.isActive())
        self.assertEqual(dialog.player.playbackState(), QMediaPlayer.PlaybackState.StoppedState)
        self.assertEqual(dialog.play_button.text(), '▶ 싱크 미리보기')

    def test_seeking_renders_that_moment(self):
        dialog = self.dialog
        dialog.seek_preview(2500)
        self.assertAlmostEqual(dialog.position_seconds, 2.5, delta=.001)
        self.assertFalse(dialog.preview.pixmap().isNull())
        self.assertTrue(dialog.time_label.text().startswith('0:02 /'))
        frame = dialog.frame_at(2.5)
        self.assertFalse(frame.isNull())
        # 2.5s sits inside the second line, so the preview shows that line.
        self.assertGreater(region_difference(frame, dialog.frame_at(.1), (0, 0, 1280, 720)), .2)

    def test_the_preview_uses_the_real_spectrum_once_analysed(self):
        dialog = self.dialog
        dialog.start_spectrum()
        spectrum = self.wait_spectrum()
        self.assertIsNotNone(spectrum, dialog.spectrum_error)
        # The tone WAV is 200Hz around 1.5s and 1800Hz around 3.5s.
        low = dialog.frame_at(1.5)
        high = dialog.frame_at(3.5)
        self.assertGreater(region_difference(low, high, (0, 0, 1280, 720)), .1)
        dialog.seek_preview(3600)
        self.assertFalse(dialog.preview.pixmap().isNull())

    def test_closing_stops_playback_and_the_timer(self):
        dialog = self.dialog
        dialog.start_sync_preview()
        QTest.qWait(80)
        dialog.close()
        self.assertFalse(dialog.playing)
        self.assertFalse(dialog.tick_timer.isActive())
        self.assertEqual(dialog.player.playbackState(), QMediaPlayer.PlaybackState.StoppedState)

    def test_missing_audio_disables_the_live_preview(self):
        from lyricsync.video_dialog import VideoDialog
        dialog = VideoDialog('', self.rows, 4, video.settings({}))
        try:
            self.assertFalse(dialog.play_button.isEnabled())
            dialog.start_sync_preview()
            self.assertFalse(dialog.playing)
            self.assertIn('음원', dialog.status.text())
        finally:
            dialog.close(); dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()
