"""v0.8 stage 3: NVENC option with CPU fallback, and the renderer registry."""
import inspect
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor
    from lyricsync import video, project, renderers
    QT = True
except ImportError:  # Machines without the UI packages skip instead of erroring.
    QT = False


def write_silence(path, seconds=2, rate=16000):
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
        audio.writeframes(b'\x00\x00'*rate*seconds)
    return path


def pixel(image, x, y):
    image = image.convertToFormat(QImage.Format_RGB32)
    rgb = image.pixel(x, y)
    return ((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255)


def encoder_listing(names, layout='V....D'):
    """Stand-in for `ffmpeg -encoders` output."""
    lines = ['Encoders:', ' ------']
    lines += [f' {layout} {name}  some description (codec x)' for name in names]
    return ('\n'.join(lines) + '\n').encode('utf8')


class FakeResult:
    def __init__(self, stdout=b'', returncode=0):
        self.stdout, self.returncode, self.stderr = stdout, returncode, b''


class FakeSpectrum:
    """Cheap stand-in so a test never runs the offline analysis."""

    def bars(self, time, count=35):
        return tuple((index % 5)/5 for index in range(count))


@unittest.skipUnless(QT, 'PySide6 required for video settings tests')
class EncoderSettings(unittest.TestCase):
    """The saved setting: defaults, validation and old projects."""

    def test_default_is_auto_and_all_three_choices_are_accepted(self):
        self.assertEqual(video.settings({})['encoder'], 'auto')
        for key in ('auto', 'cpu', 'nvenc'):
            self.assertEqual(video.settings(dict(encoder=key))['encoder'], key)
            self.assertIn(key, video.ENCODERS)
            self.assertIn(key, video.ENCODER_LABELS)
        self.assertEqual(video.settings()['encoder'], 'auto')

    def test_stage2_project_without_the_key_still_reads_as_auto(self):
        old = dict(template='midnight', size='가로 HD · 1280×720', title='밤', artist='',
                   font='Malgun Gothic', font_size=48, background='')
        self.assertNotIn('encoder', old)
        self.assertEqual(video.settings(old)['encoder'], 'auto')
        self.assertEqual(video.settings(old)['title'], '밤')

    def test_an_unknown_encoder_value_is_rejected(self):
        for value in ('gpu', 'h264_nvenc', '', None, 3, True):
            with self.assertRaises(ValueError):
                video.settings(dict(encoder=value))

    def test_encoder_survives_a_project_roundtrip_and_old_files_open(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            rows = [dict(start=.5, end=1.5, text='가사')]
            options = video.settings(dict(encoder='cpu', title='제목'))
            target = folder/'프로젝트.json'
            project.write(target, dict(version=2, rows=rows, audio='', video=options))
            self.assertEqual(project.read(target)['video']['encoder'], 'cpu')
            self.assertEqual(video.settings(project.read(target)['video'])['encoder'], 'cpu')
            # A stage 2 file has no 'encoder' key at all: it must still open.
            data = json.loads(target.read_text(encoding='utf8'))
            data['video'].pop('encoder')
            target.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
            self.assertEqual(video.settings(project.read(target)['video'])['encoder'], 'auto')


@unittest.skipUnless(QT, 'PySide6 required for rendering tests')
class EncoderDetection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        video._NVENC_CACHE.clear()

    def tearDown(self):
        video._NVENC_CACHE.clear()

    def test_a_build_that_lists_h264_nvenc_is_detected(self):
        with patch('lyricsync.video.subprocess.run',
                   return_value=FakeResult(encoder_listing(['libx264', 'h264_nvenc', 'hevc_nvenc']))):
            self.assertTrue(video.has_nvenc('/fake/ffmpeg'))
        with patch('lyricsync.video.subprocess.run',
                   return_value=FakeResult(encoder_listing(['libx264', 'hevc_nvenc']))):
            self.assertFalse(video.has_nvenc('/fake/other-ffmpeg'))
        with patch('lyricsync.video.subprocess.run',
                   return_value=FakeResult(encoder_listing(['libx264', 'h264_nvenc_decoder'], 'V....D'))):
            self.assertFalse(video.has_nvenc('/fake/third-ffmpeg'))

    def test_the_check_is_asked_once_per_ffmpeg(self):
        listing = FakeResult(encoder_listing(['libx264', 'h264_nvenc']))
        with patch('lyricsync.video.subprocess.run', return_value=listing) as run:
            self.assertTrue(video.has_nvenc('/fake/ffmpeg'))
            self.assertTrue(video.has_nvenc('/fake/ffmpeg'))
        self.assertEqual(run.call_count, 1)

    def test_a_broken_or_missing_ffmpeg_reports_no_nvenc(self):
        with patch('lyricsync.video.subprocess.run', side_effect=OSError('no such file')):
            self.assertFalse(video.has_nvenc('/fake/gone'))
        with patch('lyricsync.video.subprocess.run', side_effect=subprocess.TimeoutExpired('ffmpeg', 20)):
            self.assertFalse(video.has_nvenc('/fake/slow'))
        with patch('lyricsync.video.find_ffmpeg', side_effect=FileNotFoundError('none')):
            self.assertFalse(video.has_nvenc())

    def test_real_ffmpeg_answers_with_a_boolean(self):
        if not shutil.which('ffmpeg'):
            self.skipTest('FFmpeg not installed')
        answer = video.has_nvenc()
        self.assertIsInstance(answer, bool)


@unittest.skipUnless(QT and shutil.which('ffmpeg'), 'PySide6 and FFmpeg required for encoder tests')
class EncoderChoices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        video._NVENC_CACHE.clear()

    def tearDown(self):
        video._NVENC_CACHE.clear()

    def test_cpu_keeps_the_stage2_libx264_settings(self):
        args = video.encoder_args('cpu')
        self.assertEqual(args[:2], ['-c:v', 'libx264'])
        self.assertEqual(args[args.index('-crf')+1], '20')
        self.assertEqual(args[args.index('-pix_fmt')+1], 'yuv420p')
        self.assertEqual(video.encoder_plan('cpu'), ['cpu'])

    def test_nvenc_uses_constant_quality_vbr_on_the_gpu(self):
        args = video.encoder_args('nvenc')
        self.assertEqual(args[:2], ['-c:v', 'h264_nvenc'])
        self.assertEqual(args[args.index('-cq')+1], '20')
        self.assertEqual(args[args.index('-b:v')+1], '0')
        self.assertEqual(args[args.index('-pix_fmt')+1], 'yuv420p')
        self.assertEqual(video.encoder_plan('nvenc'), ['nvenc'])

    def test_auto_tries_the_gpu_only_when_the_build_offers_it(self):
        with patch('lyricsync.video.has_nvenc', return_value=True):
            self.assertEqual(video.encoder_plan('auto'), ['nvenc', 'cpu'])
            self.assertEqual(video.encoder_plan('auto', '/fake/ffmpeg'), ['nvenc', 'cpu'])
        with patch('lyricsync.video.has_nvenc', return_value=False):
            self.assertEqual(video.encoder_plan('auto'), ['cpu'])

    def test_auto_falls_back_to_cpu_when_nvenc_cannot_open(self):
        """No GPU here: the first attempt fails, the retry must still save the MP4."""
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            audio = write_silence(folder/'음원.wav', 2)
            output = folder/'결과.mp4'
            calls, messages = [], []

            def fake_attempt(ffmpeg, work, encoder, *args, **kwargs):
                calls.append(encoder)
                if encoder == 'nvenc':
                    return 'Cannot load libcuda.so.1\nError while opening encoder'
                (work/'video.mp4').write_bytes(b'cpu encoded')
                return None

            with patch('lyricsync.video.has_nvenc', return_value=True), \
                 patch('lyricsync.video._encode_attempt', side_effect=fake_attempt):
                result = video.export_video(audio, [dict(start=.2, end=1., text='가사')], 2,
                                            video.settings({}), output, progress=lambda v, m: messages.append((v, m)),
                                            spectrum=FakeSpectrum())
            self.assertEqual(result, str(output.resolve()))
            self.assertEqual(calls, ['nvenc', 'cpu'])
            self.assertEqual(output.read_bytes(), b'cpu encoded')
            values = [value for value, _ in messages]
            self.assertEqual(values, sorted(values), 'progress must not restart after a retry')
            self.assertEqual(values[-1], 100)
            self.assertTrue(any('전환' in message for _, message in messages), messages)

    def test_explicit_nvenc_without_the_encoder_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            audio = write_silence(folder/'음원.wav', 2)
            output = folder/'결과.mp4'
            with patch('lyricsync.video.has_nvenc', return_value=False):
                with self.assertRaises(ValueError) as error:
                    video.export_video(audio, [dict(start=.2, end=1., text='가사')], 2,
                                       video.settings(dict(encoder='nvenc')), output,
                                       spectrum=FakeSpectrum())
            self.assertIn('NVENC', str(error.exception))
            self.assertIn('CPU', str(error.exception))
            self.assertFalse(output.exists(), 'a refused export must not touch the destination')


@unittest.skipUnless(QT and shutil.which('ffmpeg') and shutil.which('ffprobe') and os.name != 'nt',
                     'PySide6 with FFmpeg (POSIX) required for the wrapper test')
class RealGpuFailureWrapper(unittest.TestCase):
    """A stub FFmpeg that refuses h264_nvenc and otherwise behaves like the real one."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.real = shutil.which('ffmpeg')
        stub = self.folder/'ffmpeg-stub.sh'
        stub.write_text('#!/bin/sh\n'
                        'for arg in "$@"; do\n'
                        '  if [ "$arg" = "h264_nvenc" ]; then\n'
                        '    echo "Cannot load libcuda.so.1" >&2\n'
                        '    echo "Error while opening encoder" >&2\n'
                        '    exit 255\n'
                        '  fi\n'
                        'done\n'
                        f'exec "{self.real}" "$@"\n', encoding='utf8')
        stub.chmod(0o755)
        self.stub = str(stub)
        self.audio = write_silence(self.folder/'음원.wav', 2)
        self.rows = [dict(start=.2, end=1., text='첫 번째 가사')]

    def tearDown(self): self.tmp.cleanup()

    def test_auto_mode_records_the_switch_and_encodes_on_the_cpu(self):
        output = self.folder/'자동.mp4'
        messages = []
        with patch('lyricsync.video.find_ffmpeg', return_value=self.stub), \
             patch('lyricsync.video.has_nvenc', return_value=True):
            video.export_video(self.audio, self.rows, 2, video.settings({}), output,
                               progress=lambda v, m: messages.append((v, m)),
                               spectrum=FakeSpectrum())
        self.assertTrue(output.is_file() and output.stat().st_size > 0)
        self.assertTrue(any('CPU 인코딩으로 전환' in message for _, message in messages), messages)
        data = json.loads(subprocess.check_output(
            ['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(output)]))
        stream = next(s for s in data['streams'] if s['codec_type'] == 'video')
        self.assertEqual(stream['codec_name'], 'h264')
        self.assertEqual((stream['width'], stream['height']), (1280, 720))
        self.assertEqual(stream['r_frame_rate'], '30/1')

    def test_explicit_nvenc_failure_keeps_the_old_file_and_explains_why(self):
        output = self.folder/'기존.mp4'; output.write_bytes(b'old video')
        with patch('lyricsync.video.find_ffmpeg', return_value=self.stub), \
             patch('lyricsync.video.has_nvenc', return_value=True):
            with self.assertRaises(RuntimeError) as error:
                video.export_video(self.audio, self.rows, 2, video.settings(dict(encoder='nvenc')),
                                   output, spectrum=FakeSpectrum())
        message = str(error.exception)
        self.assertIn('영상 내보내기 실패', message)
        self.assertIn('NVENC를 초기화하지 못했습니다', message)
        self.assertIn('libcuda', message)
        self.assertEqual(output.read_bytes(), b'old video')
        self.assertEqual(list(self.folder.glob('lyrics-video-*')), [])

    def test_cpu_choice_runs_one_attempt(self):
        output = self.folder/'cpu.mp4'
        calls = []
        original = video._encode_attempt

        def spy(*args, **kwargs):
            calls.append(args[2])
            return original(*args, **kwargs)

        with patch('lyricsync.video.find_ffmpeg', return_value=self.stub), \
             patch('lyricsync.video._encode_attempt', side_effect=spy):
            video.export_video(self.audio, self.rows, 2, video.settings(dict(encoder='cpu')), output,
                               spectrum=FakeSpectrum())
        self.assertEqual(calls, ['cpu'])
        self.assertTrue(output.is_file())


@unittest.skipUnless(QT, 'PySide6 required for renderer tests')
class RendererRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.added = []
        self.layout_keys = []
        self.tmp = tempfile.TemporaryDirectory()
        self.picture = QImage(120, 80, QImage.Format_RGB32); self.picture.fill(0xff335577)

    def tearDown(self):
        for key in self.added:
            video.CATALOG.pop(key, None)
            video.TEMPLATES.pop(key, None)
        for key in self.layout_keys:
            renderers.RENDERERS.pop(key, None)
        self.tmp.cleanup()

    def add_layout(self, layout, style='motion', palette='dark'):
        key = 'stage3_' + layout
        self.added.append(key)
        self.layout_keys.append(layout)
        video.CATALOG[key] = dict(label='테스트 연출', style=style, palette=palette, layout=layout,
                                  background='#000000', gradient='#000000',
                                  ink='#ffffff', accent='#00ff00')
        video.TEMPLATES[key] = '테스트 연출'
        return key

    def test_render_frame_signature_still_accepts_every_older_call(self):
        parameters = inspect.signature(video.render_frame).parameters
        # The v0.8 stage 1/2 positional contract, unchanged and in order.
        self.assertEqual(list(parameters)[:9],
                         ['text', 'options', 'picture', 'progress', 'adjacent', 'words', 'time',
                          'spectrum', 'transition'])
        self.assertIsNone(parameters['picture'].default)
        self.assertEqual(parameters['progress'].default, 0.0)
        self.assertIsNone(parameters['adjacent'].default)
        self.assertIsNone(parameters['words'].default)
        self.assertIsNone(parameters['time'].default)
        self.assertIsNone(parameters['spectrum'].default)
        self.assertEqual(parameters['transition'].default, 1.0)
        # Continuity extras are optional, so a stage 1 caller still draws the
        # same settled frame without knowing about gaps or the card slide.
        for name in ('upcoming', 'scroll', 'gap'):
            self.assertIsNotNone(parameters[name].default, name)
        self.assertIsNone(parameters['span'].default)

    def test_every_catalog_layout_has_a_renderer(self):
        layouts = {design['layout'] for design in video.CATALOG.values()}
        self.assertTrue(layouts <= set(renderers.RENDERERS), set(layouts) - set(renderers.RENDERERS))
        for layout in layouts:
            self.assertTrue(callable(renderers.renderer_for(layout)))

    def test_a_new_renderer_is_used_as_soon_as_it_is_registered(self):
        seen = []

        def particles(context):
            seen.append(context)
            context.painter.fillRect(QRectF(0, 0, context.w, context.h), QColor('#000000'))
            context.painter.fillRect(QRectF(context.w*.25, context.h*.25, context.w*.5, context.h*.5),
                                     QColor('#ff0000'))

        renderers.register_renderer('particles', particles)
        key = self.add_layout('particles')
        options = video.settings(dict(template=key, title='제목', artist='가수', font_size=48))
        frame = video.render_frame('새 연출 가사', options, self.picture, .42, ('이전', '다음'),
                                   [dict(word='새 연출', start=.1, end=.5)], 1.2, FakeSpectrum(), .8)
        self.assertEqual((frame.width(), frame.height()), (1280, 720))
        self.assertEqual(pixel(frame, 640, 360), (255, 0, 0))
        self.assertEqual(pixel(frame, 40, 40), (0, 0, 0))
        self.assertEqual(len(seen), 1)
        context = seen[0]
        self.assertIsInstance(context, renderers.RenderContext)
        self.assertEqual(context.text, '새 연출 가사')
        self.assertAlmostEqual(context.progress, .42)
        self.assertEqual(context.adjacent, ('이전', '다음'))
        self.assertAlmostEqual(context.time, 1.2)
        self.assertIsNotNone(context.spectrum)
        self.assertIs(context.picture, self.picture)
        self.assertAlmostEqual(context.transition, .8)
        self.assertAlmostEqual(context.scale, 1.0)
        self.assertEqual(context.layout, 'particles')
        self.assertEqual(context.accent, '#00ff00')
        # The same renderer is reused by every later frame of that template.
        video.render_frame('다음 가사', options)
        self.assertEqual(len(seen), 2)

    def test_a_catalog_layout_without_a_renderer_falls_back_to_centered(self):
        key = self.add_layout('not_registered_yet')
        options = video.settings(dict(template=key))
        self.assertIs(renderers.renderer_for('not_registered_yet'), renderers.RENDERERS['center'])
        self.assertFalse(video.render_frame('가사', options).isNull())

    def test_registering_a_renderer_validates_its_arguments(self):
        with self.assertRaises(ValueError):
            renderers.register_renderer('', lambda context: None)
        with self.assertRaises(ValueError):
            renderers.register_renderer('   ', lambda context: None)
        with self.assertRaises(TypeError):
            renderers.register_renderer('broken', 'not a function')

    def test_decorator_form_registers_and_returns_the_function(self):
        @renderers.register_renderer('stage3_decorated')
        def decorated(context):
            context.painter.fillRect(QRectF(0, 0, context.w, context.h), QColor('#ffffff'))

        self.assertIs(renderers.RENDERERS['stage3_decorated'], decorated)
        self.layout_keys = ['stage3_decorated']

    def test_overriding_a_layout_replaces_only_that_renderer(self):
        original = renderers.RENDERERS['poster']

        def flat(context):
            context.painter.fillRect(QRectF(0, 0, context.w, context.h), QColor('#123456'))

        try:
            renderers.register_renderer('poster', flat)
            frame = video.render_frame('가사', video.settings(dict(template='premiere')))
            self.assertEqual(pixel(frame, 5, 5), (0x12, 0x34, 0x56))
            # Other templates keep their own renderer and pixels.
            other = video.render_frame('가사', video.settings(dict(template='midnight')))
            self.assertNotEqual(pixel(other, 5, 5), (0x12, 0x34, 0x56))
            self.assertIn('center', renderers.RENDERERS)
        finally:
            renderers.register_renderer('poster', original)

    def test_all_twenty_templates_still_render_in_every_size(self):
        for template in video.TEMPLATES:
            for size in video.SIZES:
                options = video.settings(dict(template=template, size=size, title='제목', artist='가수'))
                frame = video.render_frame('한글 가사 / English lyrics', options, self.picture, .5,
                                           ('앞 줄', '뒤 줄'), None, 2.0, FakeSpectrum(), 1.0)
                self.assertEqual((frame.width(), frame.height()), video.SIZES[size])


@unittest.skipUnless(QT, 'PySide6 required for dialog tests')
class EncoderDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.rows = [dict(start=.5, end=1.5, text='첫 번째 가사'), dict(start=2., end=3., text='두 번째 가사')]

    def tearDown(self): self.tmp.cleanup()

    def dialog(self, options=None):
        from lyricsync.video_dialog import VideoDialog
        item = VideoDialog('', self.rows, 4, video.settings(options or {}))
        item.show()
        return item

    def test_the_combo_offers_all_three_choices_and_starts_on_auto(self):
        item = self.dialog()
        try:
            values = [item.encoder.itemData(index) for index in range(item.encoder.count())]
            self.assertEqual(values, ['auto', 'cpu', 'nvenc'])
            self.assertEqual(item.encoder.currentData(), 'auto')
            self.assertEqual(item.encoder.currentText(), video.ENCODER_LABELS['auto'])
            self.assertEqual(item.read_options()['encoder'], 'auto')
        finally:
            item.close(); item.deleteLater()

    def test_choosing_nvenc_is_saved_and_reported(self):
        item = self.dialog()
        try:
            emitted = []
            item.options_changed.connect(emitted.append)
            item.encoder.setCurrentIndex(item.encoder.findData('nvenc'))
            self.assertEqual(item.read_options()['encoder'], 'nvenc')
            self.assertEqual(emitted[-1]['encoder'], 'nvenc')
            self.assertTrue(item.encoder.toolTip())
        finally:
            item.close(); item.deleteLater()

    def test_a_saved_choice_is_restored(self):
        item = self.dialog(dict(encoder='cpu'))
        try:
            self.assertEqual(item.encoder.currentData(), 'cpu')
            self.assertEqual(item.read_options()['encoder'], 'cpu')
            item.encoder.setCurrentIndex(item.encoder.findData('nvenc'))
            self.assertEqual(item.read_options()['encoder'], 'nvenc')
        finally:
            item.close(); item.deleteLater()

    def test_a_stage2_project_opens_in_auto_without_failing(self):
        item = self.dialog(dict(template='vinyl', font_size=52))
        try:
            self.assertEqual(item.encoder.currentData(), 'auto')
            self.assertEqual(item.read_options()['font_size'], 52)
        finally:
            item.close(); item.deleteLater()

    def test_export_is_refused_with_a_message_when_nvenc_is_unavailable(self):
        from PySide6.QtWidgets import QMessageBox
        item = self.dialog(dict(encoder='nvenc'))
        shown, save = [], []
        try:
            item.encoder.setCurrentIndex(item.encoder.findData('nvenc'))
            with patch('lyricsync.video.has_nvenc', return_value=False), \
                 patch.object(QMessageBox, 'warning', side_effect=lambda *a, **k: shown.append(a[2])), \
                 patch('lyricsync.video_dialog.QFileDialog.getSaveFileName',
                       side_effect=lambda *a, **k: save.append(a) or ('', '')):
                item.start_export()
            self.assertTrue(shown, 'the user must be told why nothing was encoded')
            self.assertIn('NVENC', shown[0])
            self.assertEqual(save, [], 'no save dialog until the settings are usable')
            self.assertIsNone(item.worker)
        finally:
            item.close(); item.deleteLater()


if __name__ == '__main__':
    unittest.main()
