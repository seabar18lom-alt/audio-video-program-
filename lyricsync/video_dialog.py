import copy
import threading
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize
from PySide6.QtGui import QPixmap, QFont, QIcon
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QWidget,
    QLabel, QPushButton, QComboBox, QLineEdit, QSpinBox, QFontComboBox, QFileDialog,
    QProgressBar, QMessageBox, QScrollArea, QToolButton, QButtonGroup, QListWidget,
    QListWidgetItem, QListView, QSplitter, QSizePolicy, QGridLayout)
from . import video


class VideoWorker(QThread):
    progress = Signal(int, str)
    ready = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, args, parent=None):
        super().__init__(parent)
        self.args = args
        self.cancel = threading.Event()

    def run(self):
        try:
            result = video.export_video(*self.args, cancel=self.cancel, progress=self.progress.emit)
            self.ready.emit(result)
        except video.Cancelled: self.cancelled.emit()
        except Exception as exc: self.failed.emit(str(exc))


class VideoDialog(QDialog):
    options_changed = Signal(dict)

    def __init__(self, audio, rows, duration, options, parent=None):
        super().__init__(parent)
        self.audio, self.rows, self.duration = audio, copy.deepcopy(rows), duration
        self.options = video.settings(options)
        self.picture = None
        self.picture_path = None
        self.worker = None
        self.setWindowTitle('영상 스튜디오 · 스타일과 템플릿')
        self.resize(1180, 850)
        main = QVBoxLayout(self)
        main.setContentsMargins(16,16,16,16); main.setSpacing(10)
        heading = QLabel('스타일을 고르고, 마음에 드는 템플릿을 선택하세요')
        heading.setStyleSheet('font-size: 17px; font-weight: 600;'); main.addWidget(heading)
        self.style_bar = QWidget(); styles = QHBoxLayout(self.style_bar); styles.setContentsMargins(0,0,0,0)
        self.style_group = QButtonGroup(self); self.style_buttons = {}
        self.style_choices = {}
        self.active_style = video.CATALOG[self.options['template']]['style']
        for family,(name,description) in video.STYLES.items():
            button = QToolButton(); button.setText(f'{name}\n{description}')
            button.setCheckable(True); button.setMinimumHeight(64)
            button.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            button.setStyleSheet('QToolButton {padding: 8px; border: 1px solid #c6cdd5; border-radius: 8px;} QToolButton:checked {background: #dceafb; border: 2px solid #4586c6; color: #193852;}')
            self.style_group.addButton(button); self.style_buttons[family] = button
            button.clicked.connect(lambda checked=False, key=family: self.choose_style(key))
            styles.addWidget(button)
        self.style_buttons[self.active_style].setChecked(True); main.addWidget(self.style_bar)
        splitter = QSplitter(Qt.Horizontal); main.addWidget(splitter,1)
        left = QWidget(); left_layout = QVBoxLayout(left); left_layout.setContentsMargins(0,0,4,0)
        self.gallery_title = QLabel(); left_layout.addWidget(self.gallery_title)
        self.gallery = QListWidget(); self.gallery.setViewMode(QListView.IconMode)
        self.gallery.setResizeMode(QListView.Adjust); self.gallery.setMovement(QListView.Static)
        self.gallery.setIconSize(QSize(184,112)); self.gallery.setGridSize(QSize(200,156))
        self.gallery.setSpacing(4); self.gallery.setWordWrap(True)
        self.gallery.setMinimumWidth(220)
        self.gallery.setStyleSheet('QListWidget {border: 1px solid #d6dce3; border-radius: 6px;} QListWidget::item {border: 2px solid transparent; border-radius: 6px; padding: 4px;} QListWidget::item:selected {background: #dceafb; color: #193852; border-color: #4586c6;}')
        self.gallery.currentItemChanged.connect(self.card_selected)
        left_layout.addWidget(self.gallery,1)
        hint = QLabel('카드: 디자인 예시\n오른쪽: 내 가사와 설정이 적용된 미리보기')
        hint.setWordWrap(True); hint.setStyleSheet('color: #677585;'); left_layout.addWidget(hint)
        splitter.addWidget(left)
        right = QWidget(); right_layout = QVBoxLayout(right); right_layout.setContentsMargins(4,0,0,0)
        self.preview_title = QLabel(); right_layout.addWidget(self.preview_title)
        self.preview = QLabel(); self.preview.setAlignment(Qt.AlignCenter); self.preview.setMinimumSize(240,210)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.preview.setStyleSheet('background: #151c25; border-radius: 8px;')
        right_layout.addWidget(self.preview,1)
        self.form_widget = QWidget(); form = QGridLayout(self.form_widget)
        form.setContentsMargins(0,4,0,4); form.setHorizontalSpacing(8); form.setVerticalSpacing(8)
        self.template = QComboBox(self); self.template.hide()
        for key, label in video.TEMPLATES.items(): self.template.addItem(label, key)
        self.template.setCurrentIndex(self.template.findData(self.options['template']))
        self.size = QComboBox(); self.size.addItems(list(video.SIZES)); self.size.setCurrentText(self.options['size'])
        self.title = QLineEdit(self.options['title']); self.title.setMaxLength(150)
        self.artist = QLineEdit(self.options['artist']); self.artist.setMaxLength(150)
        self.font = QFontComboBox(); self.font.setCurrentFont(QFont(self.options['font']))
        self.font.setMinimumWidth(100); self.font.setMaximumWidth(240)
        self.font_size = QSpinBox(); self.font_size.setRange(20, 100); self.font_size.setValue(self.options['font_size'])
        self.font_size.setFixedWidth(76); self.font_size.setSuffix(' px'); self.font_size.setToolTip('720px 짧은 변 기준 크기 · 영상 크기에 비례해 조정됩니다.')
        self.background = QLineEdit(self.options['background']); self.background.setReadOnly(True)
        bg = QWidget(); bg_layout = QHBoxLayout(bg); bg_layout.setContentsMargins(0,0,0,0)
        bg_layout.addWidget(self.background, 1)
        choose = QPushButton('사진 선택'); choose.clicked.connect(self.choose_background); bg_layout.addWidget(choose)
        clear = QPushButton('지우기'); clear.clicked.connect(lambda: self.background.setText('')); bg_layout.addWidget(clear)
        self.cue = QComboBox(); self.cue.addItem('간주 / 가사 없는 구간', '')
        for i, row in enumerate(rows): self.cue.addItem(f'{i+1}. {row["text"].replace(chr(10), " ")[:55]}', row['text'])
        if rows: self.cue.setCurrentIndex(1)
        self.title.setPlaceholderText('곡 제목'); self.artist.setPlaceholderText('가수명 또는 부제')
        form.addWidget(QLabel('제목'),0,0); form.addWidget(self.title,0,1)
        form.addWidget(QLabel('가수'),0,2); form.addWidget(self.artist,0,3)
        typography = QWidget(); type_row = QHBoxLayout(typography); type_row.setContentsMargins(0,0,0,0)
        type_row.addWidget(self.font,1); type_row.addWidget(QLabel('크기')); type_row.addWidget(self.font_size); type_row.addStretch()
        form.addWidget(QLabel('글꼴'),1,0); form.addWidget(typography,1,1,1,3)
        form.addWidget(QLabel('영상 비율'),2,0); form.addWidget(self.size,2,1,1,3)
        self.size.setMaximumWidth(270)
        form.addWidget(QLabel('배경 사진'),3,0); form.addWidget(bg,3,1,1,3)
        form.addWidget(QLabel('미리 볼 줄'),4,0); form.addWidget(self.cue,4,1,1,3)
        form.setColumnStretch(1,1); form.setColumnStretch(3,1)
        controls_scroll = QScrollArea(); controls_scroll.setWidgetResizable(True); controls_scroll.setFrameShape(QScrollArea.NoFrame)
        controls_scroll.setWidget(self.form_widget); controls_scroll.setMinimumHeight(190); controls_scroll.setMaximumHeight(245)
        right_layout.addWidget(controls_scroll)
        splitter.addWidget(right); splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0,0); splitter.setStretchFactor(1,1); splitter.setSizes([435,700])
        self.status = QLabel('스타일 → 템플릿 → 세부 설정 → MP4 저장')
        self.status.setWordWrap(True); main.addWidget(self.status)
        self.progress = QProgressBar(); self.progress.setRange(0,100); main.addWidget(self.progress)
        bottom = QHBoxLayout(); main.addLayout(bottom)
        self.export_button = QPushButton('MP4 저장'); self.export_button.clicked.connect(self.start_export)
        self.cancel_button = QPushButton('내보내기 취소'); self.cancel_button.setEnabled(False); self.cancel_button.clicked.connect(self.cancel_export)
        self.close_button = QPushButton('닫기'); self.close_button.clicked.connect(self.reject)
        for button in (self.export_button, self.cancel_button, self.close_button): bottom.addWidget(button)
        self.debounce = QTimer(self); self.debounce.setSingleShot(True); self.debounce.setInterval(180)
        self.debounce.timeout.connect(self.update_preview)
        self.template.currentIndexChanged.connect(self.template_changed)
        for widget in (self.size, self.cue): widget.currentIndexChanged.connect(self.schedule)
        for widget in (self.title, self.artist, self.background): widget.textChanged.connect(self.schedule)
        self.font.currentFontChanged.connect(self.schedule); self.font_size.valueChanged.connect(self.schedule)
        self.populate_gallery()
        QTimer.singleShot(0, self.update_preview)

    def choose_style(self, family):
        if family == self.active_style: return
        self.style_choices[self.active_style] = self.template.currentData()
        self.active_style = family
        key = self.style_choices.get(family) or next(k for k,v in video.CATALOG.items() if v['style']==family)
        self.template.setCurrentIndex(self.template.findData(key))

    def template_changed(self, *_):
        self.active_style = video.CATALOG[self.template.currentData()]['style']
        self.style_buttons[self.active_style].setChecked(True)
        self.populate_gallery(); self.schedule()

    def populate_gallery(self):
        self.gallery.blockSignals(True)
        try:
            self.gallery.clear()
            self.gallery_title.setText(video.STYLES[self.active_style][0] + f'  /  {sum(d["style"] == self.active_style for d in video.CATALOG.values())}개 템플릿')
            for key,design in video.CATALOG.items():
                if design['style'] != self.active_style: continue
                # Use stable sample artwork so comparing designs does not trigger
                # six full-size image decodes on every text edit.
                sample = video.settings(dict(template=key,title='나의 음악 이야기',artist='ARTIST NAME'))
                # A partly sung line shows the karaoke highlight in the card preview.
                frame = video.render_frame('우리의 이야기가\n노래가 되는 순간',sample,None,.55)
                pixmap = QPixmap.fromImage(frame).scaled(184,112,Qt.KeepAspectRatio,Qt.SmoothTransformation)
                icon = QIcon(pixmap)
                icon.addPixmap(pixmap,QIcon.Selected,QIcon.Off)
                icon.addPixmap(pixmap,QIcon.Active,QIcon.Off)
                item = QListWidgetItem(icon,design['label'])
                item.setData(Qt.UserRole,key); item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip(video.LAYOUT_LABELS[design['layout']])
                self.gallery.addItem(item)
                if key == self.template.currentData(): self.gallery.setCurrentItem(item)
        finally: self.gallery.blockSignals(False)

    def card_selected(self, current, previous):
        if current:
            key = current.data(Qt.UserRole)
            index = self.template.findData(key)
            if index != self.template.currentIndex(): self.template.setCurrentIndex(index)

    def read_options(self):
        return video.settings(dict(template=self.template.currentData(), size=self.size.currentText(),
            title=self.title.text(), artist=self.artist.text(), font=self.font.currentFont().family(),
            font_size=self.font_size.value(), background=self.background.text()))

    def schedule(self, *_):
        self.options = self.read_options(); self.options_changed.emit(self.options)
        self.debounce.start()

    def choose_background(self):
        path, _ = QFileDialog.getOpenFileName(self, '배경 사진 선택', '', '사진 (*.png *.jpg *.jpeg *.webp *.bmp)')
        if path: self.background.setText(path)

    def preview_neighbours(self):
        index = self.cue.currentIndex() - 1
        if index < 0 or index >= len(self.rows): return ('','')
        return (self.rows[index-1]['text'] if index else '',
                self.rows[index+1]['text'] if index+1<len(self.rows) else '')

    def preview_moment(self):
        """Rows with word timestamps: the absolute time 45% into the cue."""
        index = self.cue.currentIndex() - 1
        if index < 0 or index >= len(self.rows): return None, None
        row = self.rows[index]
        start = row.get('start')
        if start is None: return row.get('words'), None
        end = row.get('end')
        end = start + 3 if end is None else end
        return row.get('words'), start + (end - start)*.45

    def update_preview(self):
        try:
            options = self.read_options()
            self.preview_title.setText(video.TEMPLATES[options['template']] + ' · 내 영상 미리보기')
            if options['background'] != self.picture_path:
                self.picture = video.background_image(options['background']); self.picture_path = options['background']
            words, moment = self.preview_moment()
            image = video.render_frame(self.cue.currentData() or '', options, self.picture, .45,
                                       self.preview_neighbours(), words, moment)
            self.preview.setPixmap(QPixmap.fromImage(image).scaled(max(100,self.preview.width()-12), max(100,self.preview.height()-12), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            if not self.worker or not self.worker.isRunning():
                self.status.setText('미리보기 · 영상에서도 같은 디자인으로 표시됩니다. 가사 전환은 프레임 단위로 반올림됩니다.')
        except Exception as exc:
            self.preview.clear(); self.status.setText(str(exc))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'debounce'): self.debounce.start()

    def start_export(self):
        if self.worker and self.worker.isRunning(): return
        try:
            options = self.read_options()
            video.timeline(self.rows, self.duration)
            video.find_ffmpeg()
            video.background_image(options['background'])
            if not Path(self.audio).is_file(): raise ValueError('음원 파일을 다시 연결하세요.')
        except Exception as exc:
            QMessageBox.warning(self, '영상 설정 확인', str(exc)); return
        path, _ = QFileDialog.getSaveFileName(self, 'MP4 저장', 'lyrics-video.mp4', 'MP4 영상 (*.mp4)')
        if not path: return
        if Path(path).suffix.lower() != '.mp4': path += '.mp4'
        # QFileDialog normally confirms overwrite; an appended extension can
        # resolve to a different existing path, so confirm that case explicitly.
        if Path(path).exists():
            if QMessageBox.question(self, '기존 영상 교체', '이 파일을 새 영상으로 교체할까요? 실패하거나 취소하면 기존 파일을 유지합니다.') != QMessageBox.Yes: return
        self.debounce.stop(); self.options_changed.emit(options)
        self.form_widget.setEnabled(False); self.style_bar.setEnabled(False); self.gallery.setEnabled(False)
        self.export_button.setEnabled(False); self.close_button.setEnabled(False)
        self.cancel_button.setEnabled(True); self.progress.setValue(0)
        self.worker = VideoWorker((self.audio, self.rows, self.duration, options, path), self)
        self.worker.progress.connect(self.on_progress)
        self.worker.ready.connect(lambda result: self.status.setText('저장 완료: ' + result))
        self.worker.failed.connect(lambda error: self.status.setText(error))
        self.worker.cancelled.connect(lambda: self.status.setText('내보내기를 취소했습니다. 기존 파일은 유지됩니다.'))
        self.worker.finished.connect(self.finished_export)
        self.worker.start()

    def on_progress(self, value, message):
        self.progress.setValue(value); self.status.setText(message)

    def finished_export(self):
        self.form_widget.setEnabled(True); self.export_button.setEnabled(True); self.close_button.setEnabled(True)
        self.style_bar.setEnabled(True); self.gallery.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def cancel_export(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set(); self.cancel_button.setEnabled(False)
            self.status.setText('내보내기 취소 중…')

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.cancel_export(); return
        self.options_changed.emit(self.read_options()); super().reject()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning(): self.cancel_export(); event.ignore(); return
        self.options_changed.emit(self.read_options()); super().closeEvent(event)
