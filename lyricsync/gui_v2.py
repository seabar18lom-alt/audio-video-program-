"""v0.4 editor built on the original v0.1 alignment and subtitle UI."""
import copy
import sys
from pathlib import Path
from PySide6.QtCore import QTimer, QStandardPaths, QUrl, Qt
from PySide6.QtGui import QShortcut, QKeySequence, QFont
from PySide6.QtWidgets import (QApplication, QFileDialog, QMessageBox, QHBoxLayout,
    QPushButton, QComboBox, QSpinBox, QLabel, QAbstractItemView)
from .gui import MainWindow as OriginalWindow
from .core import parse_time
from . import project
from .waveform import Waveform


class MainWindow(OriginalWindow):
    def __init__(self):
        self.initializing = True
        super().__init__()
        self.project_path = ''
        self.dirty = False
        self.history = []
        self.future = []
        self.last_rows = []
        self.preview_end = None
        self.busy = False
        self.video_settings = {}
        self.setWindowTitle('가사 싱크 메이커 · 통합 v0.8')
        self.resize(1180, 940)
        self.wave = Waveform(self)
        layout = self.centralWidget().layout()
        video_button = QPushButton('영상 템플릿 / MP4 만들기')
        video_button.clicked.connect(self.open_video)
        layout.insertWidget(layout.count()-1, video_button)
        layout.insertWidget(2, self.wave)
        self.wave.seek.connect(self.player.setPosition)
        self.wave.message.connect(self.status.setText)
        self.player.positionChanged.connect(self.track)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.playbackStateChanged.connect(lambda state: self.play_button.setText('⏸ 일시정지' if state == self.player.PlayingState else '▶ 재생'))
        self.player.errorOccurred.connect(lambda *_: self.status.setText('재생 오류: ' + self.player.errorString()))
        bar = QHBoxLayout()
        self.scope = QComboBox(); self.scope.addItems(['선택 행', '전체 행'])
        self.field = QComboBox(); self.field.addItems(['시작+종료', '시작만', '종료만'])
        self.step = QSpinBox(); self.step.setRange(1, 5000); self.step.setValue(50); self.step.setSuffix(' ms')
        for w in (QLabel('미세 조정'), self.scope, self.field, self.step): bar.addWidget(w)
        for label, fn in [('− 이동', lambda: self.nudge(-1)), ('+ 이동', lambda: self.nudge(1)),
                          ('현재 시간 → 종료', self.mark_end), ('구간 미리듣기', self.preview),
                          ('실행 취소', self.undo), ('다시 실행', self.redo)]:
            b = QPushButton(label); b.clicked.connect(fn); bar.addWidget(b)
        self.speed = QComboBox(); self.speed.addItems(['0.5×', '0.75×', '1.0×', '1.25×']); self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(lambda i: self.player.setPlaybackRate([.5,.75,1,1.25][i]))
        bar.addWidget(self.speed)
        layout.insertLayout(layout.count()-1, bar)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setHorizontalHeaderLabels(['시작 (mm:ss.xxx)', '종료 (mm:ss.xxx)', '가사', '상태'])
        self.lyrics.textChanged.connect(self.changed)
        self.language.currentIndexChanged.connect(self.changed)
        self.model.currentIndexChanged.connect(self.changed)
        self.vocals.toggled.connect(self.changed)
        for key, fn in [('Ctrl+S', self.save_project_file), ('Ctrl+Shift+S', self.save_as),
                        ('Ctrl+O', self.open_project), ('Ctrl+Z', self.undo), ('Ctrl+Y', self.redo),
                        ('Ctrl+Left', lambda: self.nudge(-1)), ('Ctrl+Right', lambda: self.nudge(1)),
                        ('F5', self.toggle_play), ('F6', self.mark_selected), ('F7', self.mark_end), ('F8', self.preview)]:
            QShortcut(QKeySequence(key), self, activated=fn)
        self.status.setText('F5 재생/정지 · F6 시작 · F7 종료 · F8 미리듣기 · Ctrl+←/→ 미세 이동 · Ctrl+S 저장')
        self.initializing = False
        recovery_dir = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        recovery_dir.mkdir(parents=True, exist_ok=True)
        self.recovery = recovery_dir / 'recovery.json'
        # Do not let simultaneous editors overwrite each other's recovery file.
        from PySide6.QtCore import QLockFile
        self.recovery_lock = QLockFile(str(recovery_dir / 'editor.lock'))
        self.has_lock = self.recovery_lock.tryLock(0)
        if not self.has_lock:
            import os
            self.recovery = recovery_dir / f'recovery-{os.getpid()}.json'
            self.status.setText('다른 창이 열려 있습니다. 이 창은 별도 자동 복구 파일을 사용합니다.')
        self.timer = QTimer(self); self.timer.timeout.connect(self.autosave); self.timer.start(15000)
        if self.has_lock: QTimer.singleShot(0, self.offer_recovery)

    def changed(self, *_):
        if self.initializing: return
        self.dirty = True
        self.setWindowTitle('가사 싱크 메이커 · 통합 v0.8 · ' + (Path(self.project_path).name if self.project_path else '새 프로젝트') + ' *')

    def refresh(self):
        if not self.initializing and self.rows != self.last_rows:
            self.history.append(copy.deepcopy(self.last_rows)); self.history = self.history[-100:]
            self.future.clear(); self.last_rows = copy.deepcopy(self.rows); self.changed()
        super().refresh()
        self.updating = True
        try:
            for i, row in enumerate(self.rows):
                for col, key in enumerate(('start', 'end')):
                    if row.get(key) is not None:
                        ms = round(row[key] * 1000)
                        self.table.item(i, col).setText(f'{ms//60000:02d}:{ms//1000%60:02d}.{ms%1000:03d}')
        finally:
            self.updating = False
        if hasattr(self, 'wave'):
            self.wave.rows = self.rows; self.wave.update()

    def undo(self):
        if self.busy or not self.history: return
        self.future.append(copy.deepcopy(self.rows)); self.rows = self.history.pop()
        self.last_rows = copy.deepcopy(self.rows); self.refresh(); self.changed()

    def redo(self):
        if self.busy or not self.future: return
        self.history.append(copy.deepcopy(self.rows)); self.rows = self.future.pop()
        self.last_rows = copy.deepcopy(self.rows); self.refresh(); self.changed()

    def on_item_changed(self, item):
        if self.updating or self.busy: return
        proposed = copy.deepcopy(self.rows)
        try:
            row = proposed[item.row()]
            if item.column() in (0, 1):
                row['start' if item.column() == 0 else 'end'] = parse_time(item.text()) if item.text().strip() else None
            elif item.column() == 2:
                row['text'] = item.text().strip()
                # The edited line no longer matches the recognised word timings.
                row.pop('words', None)
            row['status'] = '수동 수정'
            project.validate({'version': 2, 'rows': proposed})
            self.rows = proposed
        except (ValueError, OverflowError) as exc: self.show_error(exc)
        self.refresh()

    def nudge(self, sign):
        if self.busy: return
        indexes = list(range(len(self.rows))) if self.scope.currentIndex() else [i.row() for i in self.table.selectionModel().selectedRows()]
        if not indexes:
            self.status.setText('먼저 조정할 행을 선택하세요.'); return
        try:
            self.rows = project.shift(self.rows, indexes, sign*self.step.value()/1000, ['both','start','end'][self.field.currentIndex()])
            self.refresh()
            from PySide6.QtCore import QItemSelectionModel
            for i in indexes:
                self.table.selectionModel().select(self.table.model().index(i, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
        except ValueError as exc: self.show_error(exc)

    def mark(self, key):
        if self.busy: return
        i = self.selected_index()
        if i is None: return
        proposed = copy.deepcopy(self.rows)
        proposed[i][key] = round(self.player.position()/1000, 3)
        proposed[i]['status'] = '수동 수정'
        try:
            project.validate({'version': 2, 'rows': proposed})
            self.rows = proposed; self.refresh(); self.table.selectRow(i)
        except ValueError as exc: self.show_error(exc)

    def mark_selected(self): self.mark('start')
    def mark_end(self): self.mark('end')

    def preview(self):
        i = self.selected_index()
        if i is None or self.rows[i].get('start') is None: return
        r = self.rows[i]
        end = r.get('end')
        if end is None and i+1 < len(self.rows): end = self.rows[i+1].get('start')
        self.preview_end = int((end if end is not None else r['start']+3)*1000)
        self.player.setPosition(max(0, int((r['start']-.4)*1000))); self.player.play()

    def toggle_play(self):
        self.preview_end = None
        super().toggle_play()

    def track(self, pos):
        self.wave.position = pos; self.wave.update()
        if self.preview_end is not None and pos >= self.preview_end:
            self.preview_end = None; self.player.pause()

    def duration_changed(self, duration):
        self.wave.duration = duration; self.wave.update()

    def load_audio(self, path):
        super().load_audio(str(Path(path).resolve()))
        self.preview_end = None
        self.wave.load(self.audio_path); self.changed()

    def can_replace(self):
        if self.busy:
            self.status.setText('AI 작업이 끝난 뒤 변경할 수 있습니다.'); return False
        if not self.dirty: return True
        answer = QMessageBox.question(self, '저장하지 않은 변경', '현재 프로젝트의 변경 내용을 저장할까요?', QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if answer == QMessageBox.Cancel: return False
        if answer == QMessageBox.Save: return self.save_project_file()
        return True

    def make_rows(self):
        if self.busy: return
        if self.rows and QMessageBox.question(self, '가사 줄 다시 만들기', '기존 싱크 목록을 가사 원문으로 교체할까요? 실행 취소로 되돌릴 수 있습니다.') != QMessageBox.Yes: return
        super().make_rows()

    def open_audio(self):
        if not self.busy: super().open_audio()

    def open_lrc(self):
        if not self.can_replace(): return
        super().open_lrc()

    def payload(self):
        return dict(version=2, audio=self.audio_path, rows=self.rows, lyrics=self.lyrics.toPlainText(),
                    language=self.lang(), model=self.model.currentText(), vocals=self.vocals.isChecked(), video=self.video_settings)

    def open_video(self):
        if self.busy:
            self.status.setText('AI 정렬 완료 후 영상을 만들 수 있습니다.'); return
        if not self.audio_path or self.player.duration() <= 0:
            self.show_error('먼저 음원을 열고 길이가 표시될 때까지 기다려주세요.'); return
        from .video_dialog import VideoDialog
        dialog = VideoDialog(self.audio_path, self.rows, self.player.duration()/1000, self.video_settings, self)
        dialog.options_changed.connect(self.set_video_settings)
        dialog.exec()

    def set_video_settings(self, options):
        if options != self.video_settings:
            self.video_settings = dict(options); self.changed()

    def save_project_file(self, checked=False, force=False):
        path = self.project_path
        if force or not path:
            path, _ = QFileDialog.getSaveFileName(self, '프로젝트 저장', path or 'project.json', 'Sync 프로젝트 (*.json)')
        if not path: return False
        if not Path(path).suffix: path += '.json'
        try:
            project.write(path, self.payload())
            self.project_path = path; self.dirty = False
            self.setWindowTitle('가사 싱크 메이커 · 통합 v0.8 · ' + Path(path).name)
            self.status.setText('저장 완료: ' + path)
            self.remove_recovery()
            return True
        except Exception as exc:
            self.show_error(exc); return False

    def save_as(self): return self.save_project_file(force=True)

    def apply_project(self, data, path=''):
        from .video import settings
        video_options = settings(data.get('video'))
        self.initializing = True
        try:
            self.player.stop(); self.player.setSource(QUrl()); self.audio_path = ''
            self.audio_label.setText('음원 미선택'); self.audio_label.setToolTip('')
            if self.wave.decoder: self.wave.decoder.stop()
            self.wave.peaks = []; self.wave.duration = 0; self.wave.position = 0
            self.wave.notice = '음원을 다시 연결하세요.'
            self.rows = data['rows']; self.project_path = path
            self.video_settings = video_options
            self.lyrics.setPlainText(data.get('lyrics', '\n'.join(r['text'] for r in self.rows)))
            self.set_lang(data.get('language', 'ja'))
            self.model.setCurrentText(data.get('model', 'small')); self.vocals.setChecked(bool(data.get('vocals', False)))
            if data.get('audio'):
                if Path(data['audio']).is_file(): self.load_audio(data['audio'])
                else:
                    self.audio_path = data['audio']
                    self.status.setText('음원 파일을 찾을 수 없습니다. [음원 열기]로 다시 연결하세요.')
            self.refresh()
            self.history.clear(); self.future.clear(); self.last_rows = copy.deepcopy(self.rows)
            self.dirty = False
            self.setWindowTitle('가사 싱크 메이커 · 통합 v0.8 · ' + (Path(path).name if path else '복구 프로젝트'))
        finally: self.initializing = False

    def open_project(self):
        if not self.can_replace(): return
        path, _ = QFileDialog.getOpenFileName(self, '프로젝트 열기', '', 'Sync 프로젝트 (*.json)')
        if path:
            try: self.apply_project(project.read(path), path)
            except Exception as exc: self.show_error(exc)

    def autosave(self):
        if not self.dirty: return
        try: project.write(self.recovery, self.payload())
        except Exception as exc: self.status.setText('자동 복구 저장 실패: ' + str(exc))

    def remove_recovery(self):
        try: self.recovery.unlink(missing_ok=True)
        except OSError: pass

    def offer_recovery(self):
        if not self.recovery.exists(): return
        if QMessageBox.question(self, '자동 저장 복구', '이전 세션의 저장하지 않은 프로젝트를 복구할까요?') == QMessageBox.Yes:
            try:
                self.apply_project(project.read(self.recovery)); self.changed()
            except Exception as exc: self.show_error(exc)

    def start_align(self):
        if self.busy: return
        if self.rows and QMessageBox.question(self, 'AI 자동 싱크', '결과로 현재 싱크 목록을 교체할까요? 실행 취소로 되돌릴 수 있습니다.') != QMessageBox.Yes: return
        super().start_align()
        if self.worker and self.worker.isRunning():
            self.busy = True
            self.table.setEnabled(False); self.lyrics.setEnabled(False)
            self.worker.finished.connect(self.finish_align)

    def finish_align(self):
        self.busy = False; self.table.setEnabled(True); self.lyrics.setEnabled(True)

    def on_aligned(self, rows):
        try: project.validate({'version': 2, 'rows': rows})
        except ValueError as exc:
            self.on_align_failed(str(exc)); return
        super().on_aligned(rows)
        karaoke = sum(1 for row in self.rows if row.get('words'))
        if karaoke:
            self.status.setText(f'정렬 완료: {len(self.rows)}줄 · 단어 타이밍 {karaoke}줄 보존 · 영상 가사 카드에서 노래방 하이라이트로 표시됩니다. 실제 청취 후 확인하세요.')

    def export(self, ext, func):
        try:
            project.validate(self.payload())
            timed = [r['start'] for r in self.rows if r.get('start') is not None and r.get('text', '').strip()]
            if any(b <= a for a, b in zip(timed, timed[1:])):
                raise ValueError('시작 시간이 중복되거나 순서가 역전되어 있습니다. 수정 후 내보내세요.')
            if any(r.get('start') is None and r.get('text', '').strip() for r in self.rows):
                if QMessageBox.question(self, '미정렬 가사', '시간이 없는 줄은 내보내기에서 제외됩니다. 계속할까요?') != QMessageBox.Yes: return
            super().export(ext, func)
        except Exception as exc: self.show_error(exc)

    def closeEvent(self, event):
        if self.busy or (self.worker and self.worker.isRunning()):
            self.status.setText('AI 작업 실행 중입니다. 완료 후 창을 닫아주세요.'); event.ignore(); return
        if not self.can_replace(): event.ignore(); return
        self.timer.stop(); self.player.stop()
        if self.wave.decoder: self.wave.decoder.stop()
        self.remove_recovery()
        if self.has_lock: self.recovery_lock.unlock()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont('Malgun Gothic', 10))
    app.setOrganizationName('LyricsSyncMaker'); app.setApplicationName('LyricsSyncMaker-v04')
    window = MainWindow(); window.show()
    return app.exec()
