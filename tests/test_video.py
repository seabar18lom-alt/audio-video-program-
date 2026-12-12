import copy
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage, QFontDatabase
    from lyricsync import video, project
    QT = True
except ImportError:  # A machine without the UI packages skips instead of erroring.
    from lyricsync import project
    QT = False


@unittest.skipUnless(QT, 'PySide6 required for video tests')
class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        font = Path('C:/Windows/Fonts/malgun.ttf')
        if font.exists(): QFontDatabase.addApplicationFont(str(font))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.rows = [dict(start=.5, end=1., text='첫 번째 가사'), dict(start=1.5, end=2.5, text='두 번째 가사')]
        self.options = video.settings(dict(title='테스트 제목', artist='Test artist'))

    def tearDown(self): self.temp.cleanup()

    def test_timeline_has_instrumental_gaps(self):
        self.assertEqual(video.timeline(self.rows, 3), [(0,15,''), (15,30,'첫 번째 가사'), (30,45,''), (45,75,'두 번째 가사'), (75,90,'')])

    def test_missing_end_and_overlap(self):
        self.rows[0]['end'] = 2
        self.rows[1]['end'] = None
        spans = video.timeline(self.rows, 3)
        self.assertEqual(spans, [(0,15,''), (15,45,'첫 번째 가사'), (45,90,'두 번째 가사')])

    def test_invalid_timing(self):
        for rows in [[dict(start=None, text='x')], [dict(start=4, text='x')],
                     [dict(start=1, text='a'), dict(start=1, text='b')], [dict(start=.5,end=.501,text='x')]]:
            with self.assertRaises(ValueError): video.timeline(rows, 3)

    def test_templates_all_ratios(self):
        for template in video.TEMPLATES:
            for size in video.SIZES:
                options = dict(self.options, template=template, size=size)
                frame = video.render_frame('한글 가사 / English lyrics', options)
                self.assertEqual((frame.width(),frame.height()), video.SIZES[size])
                self.assertFalse(frame.isNull())

    def test_long_text_rejected_not_silently_clipped(self):
        with self.assertRaises(ValueError): video.render_frame('너무 긴 가사 '*500, self.options)

    def test_literal_special_characters(self):
        self.assertFalse(video.render_frame('괄호 {text} \\ N : 100% "test"', self.options).isNull())

    def test_background_settings_roundtrip(self):
        image = QImage(50,50,QImage.Format_RGB32); image.fill(0xff336688)
        path = self.folder/'배경 사진.png'; image.save(str(path))
        options = dict(self.options, background=str(path))
        data = dict(version=2,rows=self.rows,audio='',video=options)
        target = self.folder/'프로젝트.json'; project.write(target, data)
        self.assertEqual(json.loads(target.read_text(encoding='utf8'))['video']['background'], path.name)
        self.assertEqual(project.read(target)['video'], options)
        self.assertEqual(data['video']['background'], str(path))
        self.assertFalse(video.render_frame('사진 배경', options, video.background_image(str(path))).isNull())

    def test_missing_background_is_error(self):
        with self.assertRaises(ValueError): video.background_image(str(self.folder/'missing.png'))

    def make_audio(self):
        path = self.folder/'음원 공백.wav'
        with wave.open(str(path), 'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000)
            f.writeframes(b'\x00\x00'*48000)
        return path

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg/ffprobe required')
    def test_real_mp4_streams_and_lyric_frames(self):
        output = self.folder/'완성 영상.mp4'
        video.export_video(self.make_audio(), self.rows, 3, self.options, output)
        report = subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(output)], creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        data = json.loads(report)
        video_stream = next(s for s in data['streams'] if s['codec_type']=='video')
        self.assertEqual((video_stream['width'],video_stream['height']),(1280,720))
        self.assertEqual(video_stream['codec_name'],'h264')
        self.assertTrue(any(s['codec_name']=='aac' for s in data['streams']))
        self.assertAlmostEqual(float(data['format']['duration']),3,delta=.08)
        # Verify actual encoded imagery. The card keeps a line on screen through
        # an instrumental gap: the next line waits dim there instead of blanking.
        def scan(image, predicate, area):
            image = image.convertToFormat(QImage.Format_RGB32)
            found = []
            for y in range(area[1], area[3], 2):
                for x in range(area[0], area[2], 2):
                    rgb = image.pixel(x, y)
                    if predicate(((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255)):
                        found.append((x, y))
            return found

        def near(colour, target, tolerance=10):
            return all(abs(a-b) <= tolerance for a, b in zip(colour, target))

        band = (600, 300, 1200, 470)          # the current-line slot of the card
        grey = lambda image: len(scan(image, lambda c: near(c, (158, 166, 178), 16), band))
        white = lambda image: len(scan(image, lambda c: near(c, (255, 255, 255), 12), band))
        seen = {}
        for when in (.2, .7, 1.2, 1.8, 2.8):
            png = self.folder/f'check{when}.png'
            subprocess.run(['ffmpeg','-v','error','-y','-ss',str(when),'-i',str(output),'-frames:v','1',str(png)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            seen[when] = QImage(str(png))
        # Sung lines are crisp white; a gap previews the coming line in grey.
        self.assertGreater(white(seen[.7]), 40, 'first line should be crisp while sung')
        self.assertGreater(white(seen[1.8]), 40, 'second line should be crisp while sung')
        self.assertGreater(grey(seen[.2]), 30, 'the first line waits dim before it starts')
        self.assertGreater(grey(seen[1.2]), 30, 'the next line stays on screen through the gap')
        self.assertLess(white(seen[1.2]), 20, 'the gap must not show an unsung line as crisp white')

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
    def test_cancellation_preserves_existing_output(self):
        output = self.folder/'existing.mp4'; output.write_bytes(b'old video')
        cancel = threading.Event()
        def progress(value, _):
            if value >= 15: cancel.set()
        with self.assertRaises(video.Cancelled):
            video.export_video(self.make_audio(),self.rows,3,self.options,output,cancel,progress)
        self.assertEqual(output.read_bytes(),b'old video')
        self.assertFalse(list(self.folder.glob('lyrics-video-*')))

    def test_failed_encoder_preserves_existing_output(self):
        import sys
        output = self.folder/'existing.mp4'; output.write_bytes(b'old video')
        with patch('lyricsync.video.find_ffmpeg', return_value=sys.executable):
            with self.assertRaises(RuntimeError): video.export_video(self.make_audio(),self.rows,3,self.options,output)
        self.assertEqual(output.read_bytes(),b'old video')

    def test_dialog_preview(self):
        from lyricsync.video_dialog import VideoDialog
        dialog = VideoDialog('', self.rows, 3, self.options)
        dialog.update_preview()
        self.assertFalse(dialog.preview.pixmap().isNull())
        dialog.template.setCurrentIndex(dialog.template.findData('paper'))
        self.assertEqual(dialog.read_options()['template'], 'paper')
        dialog.close(); dialog.deleteLater()

    def test_style_gallery_and_compact_controls(self):
        from lyricsync.video_dialog import VideoDialog
        from lyricsync.template_catalog import CATALOG, STYLES
        from PySide6.QtCore import Qt
        dialog = VideoDialog('',self.rows,3,self.options)
        # One tile per style family, one card per template of the active family.
        self.assertEqual(len(dialog.style_buttons),len(STYLES))
        family = CATALOG[self.options['template']]['style']
        self.assertEqual(dialog.gallery.count(),sum(d['style']==family for d in CATALOG.values()))
        dialog.template.setCurrentIndex(dialog.template.findData('neon'))
        self.assertEqual(dialog.active_style,'karaoke')
        dialog.choose_style('fade')
        self.assertEqual(dialog.gallery.count(),sum(d['style']=='fade' for d in CATALOG.values()))
        dialog.gallery.setCurrentRow(3)
        selected = dialog.gallery.currentItem().data(Qt.UserRole)
        self.assertEqual(dialog.read_options()['template'],selected)
        dialog.choose_style('karaoke')
        self.assertEqual(dialog.read_options()['template'],'neon')
        self.assertLessEqual(dialog.font_size.maximumWidth(),80)
        dialog.size.setCurrentIndex(2)
        self.assertEqual(dialog.active_style,'karaoke')
        dialog.close(); dialog.deleteLater()

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
    def test_background_worker_completes(self):
        from PySide6.QtTest import QTest
        from lyricsync.video_dialog import VideoWorker
        output = self.folder/'worker.mp4'
        worker = VideoWorker((self.make_audio(), self.rows, 3, self.options, output))
        completed, errors = [], []
        worker.ready.connect(completed.append); worker.failed.connect(errors.append)
        worker.start()
        import time
        for _ in range(400):
            self.app.processEvents(); time.sleep(.025)
            if not worker.isRunning(): break
        if worker.isRunning(): worker.cancel.set(); worker.wait(10000)
        QTest.qWait(25)
        self.assertFalse(worker.isRunning())
        self.assertEqual(errors, [])
        self.assertEqual(completed, [str(output.resolve())])


if __name__ == '__main__': unittest.main()
