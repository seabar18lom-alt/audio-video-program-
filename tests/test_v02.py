import copy
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lyricsync import project
from lyricsync.core import parse_time


class Projects(unittest.TestCase):
    def test_short_srt_gap_does_not_overlap(self):
        from lyricsync.core import export_srt
        text = export_srt([dict(start=1., end=2., text='a'), dict(start=1.05, end=3., text='b')])
        self.assertIn('00:00:01,000 --> 00:00:01,050', text)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / '한글 프로젝트.json'
        self.data = dict(version=2, audio=str(Path(self.tmp.name)/'노래.wav'), lyrics='아직 입력 중\n',
                         rows=[dict(start=1.0, end=2.0, text='한글')], language='ko', model='small')

    def tearDown(self): self.tmp.cleanup()

    def test_roundtrip_relative_audio_and_draft(self):
        project.write(self.path, self.data)
        raw = json.loads(self.path.read_text(encoding='utf8'))
        self.assertEqual(raw['audio'], '노래.wav')
        self.assertEqual(project.read(self.path), self.data)

    def test_failed_replace_preserves_file(self):
        project.write(self.path, self.data)
        before = self.path.read_bytes()
        with patch('lyricsync.project.os.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError): project.write(self.path, self.data)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(len(list(self.path.parent.glob('*.tmp'))), 0)

    def test_v1(self):
        self.path.write_text(json.dumps(dict(version=1, audio='', rows=[], language='ja')))
        self.assertEqual(project.read(self.path)['version'], 1)

    def test_invalid_input(self):
        for value in [float('nan'), float('inf'), -1, True, 'wrong']:
            data = copy.deepcopy(self.data); data['rows'][0]['start'] = value
            with self.assertRaises(ValueError): project.write(self.path, data)
        for value in ['nan', 'inf', '-1']:
            with self.assertRaises(ValueError): parse_time(value)

    def test_shift_atomic(self):
        original = copy.deepcopy(self.data['rows'])
        shifted = project.shift(original, [0], -.05)
        self.assertEqual(shifted[0]['start'], .95)
        self.assertEqual(shifted[0]['end'], 1.95)
        self.assertEqual(original, self.data['rows'])
        with self.assertRaises(ValueError): project.shift(original, [0], -2)
        with self.assertRaises(ValueError): project.shift(original, [0], 2, 'start')


class AlignmentContract(unittest.TestCase):
    def test_original_stable_ts_call(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from lyricsync.ai import align_audio
        stable = MagicMock()
        stable.load_model.return_value.align.return_value = SimpleNamespace(segments=[
            SimpleNamespace(words=[SimpleNamespace(word='안녕', start=1, end=2)])])
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp)/'노래.wav'; audio.touch()
            with patch.dict('sys.modules', {'stable_whisper': stable}):
                rows = align_audio(str(audio), ['안녕'], 'ko', 'small')
        stable.load_model.assert_called_once_with('small')
        stable.load_model.return_value.align.assert_called_once_with(str(audio), '안녕', language='ko', original_split=True)
        self.assertEqual(rows[0]['start'], 1)


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtTest import QTest
    from lyricsync.gui_v2 import MainWindow
    QT = True
except ImportError:
    QT = False


@unittest.skipUnless(QT, 'PySide6 required for UI tests')
class Editor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with patch('lyricsync.gui_v2.QStandardPaths.writableLocation', return_value=self.tmp.name):
            self.window = MainWindow()
        self.window.show(); QTest.qWait(30)

    def tearDown(self):
        self.window.dirty = False
        self.window.close(); self.window.deleteLater(); QTest.qWait(30)
        self.tmp.cleanup()

    def test_edit_undo_redo_and_save(self):
        w = self.window
        w.rows = [dict(start=1., end=2., text='안녕')]; w.refresh(); w.table.selectRow(0)
        w.nudge(1); self.assertEqual(w.rows[0]['start'], 1.05)
        w.undo(); self.assertEqual(w.rows[0]['start'], 1)
        w.redo(); self.assertEqual(w.rows[0]['start'], 1.05)
        w.table.item(0, 2).setText('수정된 가사')
        self.assertEqual(w.rows[0]['text'], '수정된 가사')
        w.undo(); self.assertEqual(w.rows[0]['text'], '안녕')
        w.lyrics.setPlainText('미완성 원문')
        w.project_path = str(Path(self.tmp.name)/'project.json')
        self.assertTrue(w.save_project_file())
        self.assertEqual(project.read(w.project_path)['lyrics'], '미완성 원문')
        self.assertFalse(w.dirty)

    def test_autosave_and_missing_audio(self):
        w = self.window
        w.lyrics.setPlainText('복구할 원문'); w.autosave()
        self.assertTrue(w.recovery.exists())
        self.assertEqual(project.read(w.recovery)['lyrics'], '복구할 원문')
        w.apply_project(dict(version=2, rows=[], audio=str(Path(self.tmp.name)/'missing.mp3')))
        self.assertTrue(w.player.source().isEmpty())
        self.assertIn('missing', w.audio_path)

    def test_waveform_decode_and_seek(self):
        import wave, struct
        path = Path(self.tmp.name)/'테스트.wav'
        with wave.open(str(path), 'wb') as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000)
            audio.writeframes(b''.join(struct.pack('<h', int(16000*math.sin(i*.1))) for i in range(16000)))
        w = self.window; w.load_audio(str(path))
        for _ in range(100):
            QTest.qWait(30)
            if w.wave.notice != '파형 분석 중…': break
        self.assertEqual(w.wave.notice, '')
        self.assertGreater(len(w.wave.peaks), 90)
        self.assertGreater(max(w.wave.peaks), .4)
        w.wave.seek.emit(900)
        self.assertEqual(w.player.position(), 900)

    def test_close_blocked_while_ai_busy(self):
        from PySide6.QtGui import QCloseEvent
        w = self.window; w.busy = True
        event = QCloseEvent(); w.closeEvent(event)
        self.assertFalse(event.isAccepted()); w.busy = False

    def test_invalid_edit_and_export(self):
        w = self.window; w.rows = [dict(start=1., end=2., text='hello')]; w.refresh()
        with patch.object(w, 'show_error') as error:
            w.table.item(0, 0).setText('nan')
            error.assert_called_once()
        self.assertEqual(w.rows[0]['start'], 1.)
        w.rows.append(dict(start=.5, end=3., text='reversed'))
        with patch.object(w, 'show_error') as error:
            w.save_srt(); error.assert_called_once()


if __name__ == '__main__': unittest.main()
