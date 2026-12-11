import sys
import traceback
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QComboBox, QMessageBox, QCheckBox, QProgressBar, QSlider, QAbstractItemView)
from .core import (untimed_rows, lyric_lines, parse_time, lrc_stamp, export_lrc,
                   export_srt, import_lrc, save_project, load_project)


class AIWorker(QThread):
    ready = Signal(list)
    failed = Signal(str)
    def __init__(self, audio, lines, language, model, vocals):
        super().__init__()
        self.args = (audio, lines, language, model, vocals)
    def run(self):
        try:
            from .ai import align_audio
            self.ready.emit(align_audio(*self.args))
        except Exception:
            self.failed.emit(traceback.format_exc())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('가사 싱크 메이커 · v0.1')
        self.resize(1030, 750)
        self.audio_path = ''
        self.rows = []
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(.65)
        self.worker = None
        self.updating = False
        base = QWidget()
        self.setCentralWidget(base)
        main = QVBoxLayout(base)
        top = QHBoxLayout()
        self.audio_label = QLabel('음원 미선택')
        for name, fn in [('음원 열기', self.open_audio), ('프로젝트 열기', self.open_project), ('프로젝트 저장', self.save_project_file)]:
            b=QPushButton(name); b.clicked.connect(fn); top.addWidget(b)
        top.addWidget(self.audio_label, 1)
        main.addLayout(top)
        player_row = QHBoxLayout()
        self.play_button = QPushButton('▶ 재생')
        self.play_button.clicked.connect(self.toggle_play)
        player_row.addWidget(self.play_button)
        self.position_label = QLabel('00:00.00 / 00:00.00')
        self.position = QSlider(Qt.Horizontal)
        self.position.setRange(0, 0)
        self.position.sliderMoved.connect(self.player.setPosition)
        self.player.positionChanged.connect(self.update_position)
        self.player.durationChanged.connect(lambda dur: self.position.setRange(0, dur))
        self.player.durationChanged.connect(lambda _: self.update_position(self.player.position()))
        player_row.addWidget(self.position, 1)
        player_row.addWidget(self.position_label)
        main.addLayout(player_row)
        main.addWidget(QLabel('가사 원문 (한 줄에 가사 한 줄 입력 · 빈 줄은 제외)'))
        self.lyrics = QPlainTextEdit()
        self.lyrics.setPlaceholderText('가사를 이곳에 붙여넣으세요. 원문 가사일수록 정렬 결과를 확인하기 좋습니다.')
        self.lyrics.setMaximumHeight(145)
        main.addWidget(self.lyrics)
        controls=QHBoxLayout()
        make=QPushButton('가사 줄 만들기'); make.clicked.connect(self.make_rows); controls.addWidget(make)
        self.language=QComboBox()
        self.language.addItems(['일본어 (ja)', '한국어 (ko)', '영어 (en)'])
        controls.addWidget(self.language)
        self.model=QComboBox(); self.model.addItems(['small', 'base', 'medium', 'tiny']); controls.addWidget(self.model)
        self.vocals=QCheckBox('보컬 분리 (더 느림)'); controls.addWidget(self.vocals)
        self.align_button=QPushButton('AI 자동 싱크'); self.align_button.clicked.connect(self.start_align); controls.addWidget(self.align_button)
        main.addLayout(controls)
        main.addWidget(QLabel('싱크 목록: 시작 시간을 더블클릭해 수정 · 행 선택 후 아래 버튼으로 현재 재생 시점 기록'))
        self.table=QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['시작 (mm:ss.xx)', '종료 (mm:ss.xx)', '가사', '상태'])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 145); self.table.setColumnWidth(1, 145); self.table.setColumnWidth(3, 160)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.itemChanged.connect(self.on_item_changed)
        self.table.cellDoubleClicked.connect(self.jump_to_row)
        main.addWidget(self.table, 1)
        edits=QHBoxLayout()
        for name, fn in [('현재 시간으로 시작 찍기', self.mark_selected), ('선택 줄 재생', self.play_selected), ('LRC 불러오기', self.open_lrc), ('LRC 저장', self.save_lrc), ('SRT 저장', self.save_srt)]:
            b=QPushButton(name); b.clicked.connect(fn); edits.addWidget(b)
        main.addLayout(edits)
        self.status = QLabel('준비됨 · AI 분석 기능은 별도 패키지 설치 필요 · 결과는 반드시 검토하세요.')
        main.addWidget(self.status)
        self.setStyleSheet('QWidget { font-size: 13px; } QPushButton { padding: 7px; } QTableWidget { gridline-color: #66666633; }')

    def lang(self):
        return ['ja','ko','en'][self.language.currentIndex()]
    def set_lang(self, code):
        self.language.setCurrentIndex({'ja':0,'ko':1,'en':2}.get(code,0))
    def show_error(self, exc):
        QMessageBox.critical(self, '오류', str(exc))
    def open_audio(self):
        path, _ = QFileDialog.getOpenFileName(self,'음원 선택','','음원 (*.mp3 *.wav *.flac *.m4a *.ogg);;모든 파일 (*)')
        if path:
            self.load_audio(path)
    def load_audio(self, path):
        self.audio_path = path
        self.audio_label.setText(Path(path).name)
        self.audio_label.setToolTip(path)
        self.player.setSource(QUrl.fromLocalFile(path))
    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause(); self.play_button.setText('▶ 재생')
        else:
            self.player.play(); self.play_button.setText('⏸ 일시정지')
    def update_position(self, pos):
        if not self.position.isSliderDown():
            self.position.setValue(pos)
        self.position_label.setText(f'{lrc_stamp(pos/1000)} / {lrc_stamp(self.player.duration()/1000)}')
    def make_rows(self):
        self.rows = untimed_rows(self.lyrics.toPlainText())
        self.refresh()
    def refresh(self):
        self.updating=True
        try:
            self.table.setRowCount(len(self.rows))
            for i, r in enumerate(self.rows):
                values = [lrc_stamp(r['start']) if r.get('start') is not None else '',
                          lrc_stamp(r['end']) if r.get('end') is not None else '', r['text'], r.get('status','')]
                for j, val in enumerate(values):
                    item=QTableWidgetItem(val)
                    if j == 3:
                        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    self.table.setItem(i,j,item)
        finally:
            self.updating=False
    def on_item_changed(self, item):
        if self.updating or item.row() >= len(self.rows): return
        row=self.rows[item.row()]
        try:
            if item.column() in (0,1):
                row['start' if item.column()==0 else 'end'] = parse_time(item.text()) if item.text().strip() else None
            elif item.column()==2:
                row['text']=item.text().strip()
            row['status']='수동 수정'
            self.updating=True
            self.table.item(item.row(),3).setText(row['status'])
        except ValueError as e:
            self.show_error(e)
            self.refresh()
        finally:
            self.updating=False
    def selected_index(self):
        indexes=self.table.selectionModel().selectedRows()
        return indexes[0].row() if indexes else None
    def mark_selected(self):
        i=self.selected_index()
        if i is None: return
        self.rows[i]['start']=round(self.player.position()/1000, 3)
        self.rows[i]['status']='수동 수정'
        self.refresh(); self.table.selectRow(i)
    def jump_to_row(self, row, col):
        if col != 2: return
        start=self.rows[row].get('start')
        if start is not None:
            self.player.setPosition(int(start*1000))
    def play_selected(self):
        i=self.selected_index()
        if i is None: return
        start=self.rows[i].get('start')
        if start is not None:
            self.player.setPosition(int(start*1000)); self.player.play()
    def start_align(self):
        if not self.audio_path:
            self.show_error('먼저 음원을 선택하세요.'); return
        lines=lyric_lines(self.lyrics.toPlainText())
        if not lines:
            self.show_error('먼저 가사 원문을 입력하세요.'); return
        self.align_button.setEnabled(False)
        self.status.setText('AI 정렬 실행 중 · 첫 실행에서는 모델 다운로드가 필요할 수 있습니다.')
        self.worker=AIWorker(self.audio_path, lines, self.lang(), self.model.currentText(), self.vocals.isChecked())
        self.worker.ready.connect(self.on_aligned)
        self.worker.failed.connect(self.on_align_failed)
        self.worker.finished.connect(lambda: self.align_button.setEnabled(True))
        self.worker.start()
    def on_aligned(self, rows):
        self.rows=rows
        self.refresh()
        self.status.setText(f'정렬 완료: {len(rows)}줄 · 실제 청취 후 싱크를 확인하세요.')
    def on_align_failed(self, error):
        self.status.setText('AI 정렬 실패 · 메시지를 확인하세요.')
        self.show_error(error)
    def save_project_file(self):
        path,_=QFileDialog.getSaveFileName(self,'프로젝트 저장','','Sync 프로젝트 (*.json)')
        if path:
            try: save_project(path,self.audio_path,self.rows,self.lang())
            except Exception as e: self.show_error(e)
    def open_project(self):
        path,_=QFileDialog.getOpenFileName(self,'프로젝트 열기','','Sync 프로젝트 (*.json)')
        if path:
            try:
                data=load_project(path)
                self.rows=data['rows']; self.lyrics.setPlainText('\n'.join(r['text'] for r in self.rows)); self.set_lang(data.get('language','ja'))
                if data.get('audio') and Path(data['audio']).exists(): self.load_audio(data['audio'])
                else: self.status.setText('음원 경로를 찾지 못했습니다. 음원을 다시 선택하세요.')
                self.refresh()
            except Exception as e: self.show_error(e)
    def open_lrc(self):
        path,_=QFileDialog.getOpenFileName(self,'LRC 불러오기','','LRC (*.lrc)')
        if path:
            try:
                self.rows=import_lrc(Path(path).read_text(encoding='utf-8-sig'))
                self.lyrics.setPlainText('\n'.join(r['text'] for r in self.rows)); self.refresh()
            except Exception as e: self.show_error(e)
    def save_lrc(self): self.export('lrc',export_lrc)
    def save_srt(self): self.export('srt',export_srt)
    def export(self,ext,func):
        if not any(r.get('start') is not None for r in self.rows):
            self.show_error('저장할 시간 정보가 없습니다. 자동 싱크 또는 수동 시간 기록을 먼저 해주세요.'); return
        path,_=QFileDialog.getSaveFileName(self,f'{ext.upper()} 저장',f'lyrics.{ext}',f'{ext.upper()} (*.{ext})')
        if path:
            try:
                Path(path).write_text(func(self.rows),encoding='utf-8-sig')
                self.status.setText(f'저장 완료: {path}')
            except Exception as e: self.show_error(e)

def main():
    app=QApplication(sys.argv)
    window=MainWindow(); window.show()
    return app.exec()
