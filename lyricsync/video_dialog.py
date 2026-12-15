import copy
import math
import threading
import time
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize, QUrl
from PySide6.QtGui import QPixmap, QFont, QIcon, QImage, QPainter, QColor, QLinearGradient
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QWidget,
    QLabel, QPushButton, QComboBox, QLineEdit, QSpinBox, QFontComboBox, QFileDialog,
    QProgressBar, QMessageBox, QScrollArea, QToolButton, QButtonGroup, QListWidget,
    QListWidgetItem, QListView, QSplitter, QSizePolicy, QGridLayout, QSlider, QColorDialog)
from . import video


# Live preview threads outlive a closed dialog, so they keep their own reference.
_SPECTRUM_THREADS = set()


def clock_text(seconds):
    if seconds is None or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
        seconds = 0
    total = int(round(seconds))
    return f'{total//60}:{total%60:02d}'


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


class SpectrumWorker(QThread):
    """Offline band analysis for the live preview, off the UI thread."""

    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, audio, duration, parent=None):
        super().__init__(parent)
        self.audio, self.duration = audio, duration
        self.cancel = threading.Event()

    def run(self):
        try:
            self.ready.emit(video.analyze_spectrum(self.audio, self.duration, cancel=self.cancel))
        except video.Cancelled:
            pass
        except Exception as exc:
            self.failed.emit(str(exc))


class VideoDialog(QDialog):
    options_changed = Signal(dict)

    def __init__(self, audio, rows, duration, options, parent=None):
        super().__init__(parent)
        self.audio, self.rows, self.duration = audio, copy.deepcopy(rows), duration or 0
        self.options = video.settings(options)
        self.picture = None
        self.picture_path = None
        self.worker = None
        self.spectrum = None
        self.spectrum_worker = None
        self.spectrum_error = ''
        self.playback_plan_cache = None
        self.playing = False
        self.position_seconds = 0.0
        self.clock_origin = time.monotonic()
        self.last_player_position = None
        self.clock_fallback = False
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
        self.preview = QLabel(); self.preview.setAlignment(Qt.AlignCenter); self.preview.setMinimumSize(240,180)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.preview.setStyleSheet('background: #151c25; border-radius: 8px;')
        right_layout.addWidget(self.preview,1)
        # Live preview: the song plays while every line, highlight and bar follows it.
        playback = QWidget(); play_row = QHBoxLayout(playback); play_row.setContentsMargins(0,0,0,0)
        self.play_button = QPushButton('▶ 싱크 미리보기'); self.play_button.setMinimumWidth(132)
        self.play_button.setToolTip('음원을 재생하면서 가사 전환·하이라이트·파형을 실시간으로 확인합니다.')
        self.play_button.clicked.connect(self.toggle_sync_preview)
        self.seek = QSlider(Qt.Horizontal); self.seek.setRange(0, max(0, int(round(duration*1000))))
        self.seek.setSingleStep(250); self.seek.setPageStep(1000)
        self.seek.setToolTip('재생 위치로 이동')
        self.seek.sliderMoved.connect(self.seek_preview)
        self.seek.sliderReleased.connect(self.seek_committed)
        self.time_label = QLabel(f'0:00 / {clock_text(duration)}')
        self.time_label.setMinimumWidth(96); self.time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        play_row.addWidget(self.play_button); play_row.addWidget(self.seek, 1); play_row.addWidget(self.time_label)
        right_layout.addWidget(playback)
        self.form_widget = QWidget(); form = QGridLayout(self.form_widget)
        form.setContentsMargins(0,4,0,4); form.setHorizontalSpacing(8); form.setVerticalSpacing(8)
        self.template = QComboBox(self); self.template.hide()
        for key, label in video.TEMPLATES.items(): self.template.addItem(label, key)
        self.template.setCurrentIndex(self.template.findData(self.options['template']))
        self.size = QComboBox(); self.size.addItems(list(video.SIZES)); self.size.setCurrentText(self.options['size'])
        # Encoder choice: saved with the project, so a project made on the RTX
        # machine still opens on a laptop without one ('auto' falls back to CPU).
        self.encoder = QComboBox(); self.encoder.setMinimumWidth(150)
        for key in video.ENCODERS: self.encoder.addItem(video.ENCODER_LABELS[key], key)
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(self.options['encoder'])))
        self.encoder.setToolTip('자동: NVENC가 준비돼 있으면 GPU로, 아니면 CPU로 인코딩합니다.')
        self.title = QLineEdit(self.options['title']); self.title.setMaxLength(150)
        self.artist = QLineEdit(self.options['artist']); self.artist.setMaxLength(150)
        self.font = QFontComboBox(); self.font.setCurrentFont(QFont(self.options['font']))
        self.font.setMinimumWidth(100); self.font.setMaximumWidth(240)
        self.font_size = QSpinBox(); self.font_size.setRange(20, 100); self.font_size.setValue(self.options['font_size'])
        self.font_size.setFixedWidth(76); self.font_size.setSuffix(' px'); self.font_size.setToolTip('720px 짧은 변 기준 크기 · 영상 크기에 비례해 조정됩니다.')
        # Title size: every layout keeps its own proportion, scaled from 36 px.
        self.title_size = QSpinBox(); self.title_size.setRange(video.TITLE_MIN, video.TITLE_MAX)
        self.title_size.setValue(self.options['title_size'])
        self.title_size.setFixedWidth(74); self.title_size.setSuffix(' px')
        self.title_size.setToolTip('제목 글씨 크기입니다(기본 36px). 템플릿마다 그 비율대로 커지거나 작아집니다.')
        # Colour theme: one palette for any template; '템플릿 기본 색' keeps it as designed.
        self.color_theme = QComboBox(); self.color_theme.setMinimumWidth(150)
        for key, label in video.COLOR_THEME_LABELS.items():
            self.color_theme.addItem(label, key)
        self.color_theme.setCurrentIndex(max(0, self.color_theme.findData(self.options['color_theme'])))
        self.color_theme.setToolTip('템플릿은 그대로 두고 색 조합만 바꿉니다. 미리보기에서 바로 확인하세요.')
        self.swatch = QLabel(); self.swatch.setFixedSize(74, 26)
        self.swatch.setToolTip('선택한 색 조합: 배경 · 그라데이션 · 글자 · 포인트 색')
        # The user's own point colour, on top of any palette ('자동' = palette's own).
        self.custom_accent = self.options['custom_accent']
        self.accent_button = QPushButton('포인트 색')
        self.accent_button.setFixedWidth(96)
        self.accent_button.setToolTip('강조 색만 직접 고릅니다. 색 조합의 나머지 색은 그대로입니다.')
        self.accent_button.clicked.connect(self.choose_accent)
        self.accent_clear = QPushButton('자동')
        self.accent_clear.setFixedWidth(52)
        self.accent_clear.setToolTip('직접 고른 포인트 색을 지우고 색 조합의 포인트 색으로 돌아갑니다.')
        self.accent_clear.clicked.connect(self.clear_accent)
        self.background = QLineEdit(self.options['background']); self.background.setReadOnly(True)
        bg = QWidget(); bg_layout = QHBoxLayout(bg); bg_layout.setContentsMargins(0,0,0,0)
        bg_layout.addWidget(self.background, 1)
        choose = QPushButton('사진 선택'); choose.clicked.connect(self.choose_background); bg_layout.addWidget(choose)
        clear = QPushButton('지우기'); clear.clicked.connect(lambda: self.background.setText('')); bg_layout.addWidget(clear)
        # Background darkness: the photo stays visible at the default 40 %.
        self.dim = QSlider(Qt.Horizontal); self.dim.setRange(video.DIM_MIN, video.DIM_MAX)
        self.dim.setSingleStep(5); self.dim.setPageStep(10); self.dim.setValue(self.options['dim'])
        self.dim.setToolTip('배경 사진 위에 덮는 어두운 정도입니다. 0%는 사진 그대로, 90%는 거의 검게 나옵니다.')
        self.dim_value = QLabel(f'{self.options["dim"]}%')
        self.dim_value.setMinimumWidth(42); self.dim_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        dim_row = QWidget(); dim_layout = QHBoxLayout(dim_row); dim_layout.setContentsMargins(0,0,0,0)
        dim_layout.addWidget(self.dim, 1); dim_layout.addWidget(self.dim_value)
        dim_row.setToolTip('사진이 너무 어두우면 왼쪽으로, 너무 밝으면 오른쪽으로 옮기세요.')
        self.cue = QComboBox(); self.cue.addItem('간주 / 가사 없는 구간', '')
        for i, row in enumerate(rows): self.cue.addItem(f'{i+1}. {row["text"].replace(chr(10), " ")[:55]}', row['text'])
        if rows: self.cue.setCurrentIndex(1)
        self.title.setPlaceholderText('곡 제목'); self.artist.setPlaceholderText('가수명 또는 부제')
        title_row = QWidget(); title_layout = QHBoxLayout(title_row); title_layout.setContentsMargins(0,0,0,0)
        title_layout.addWidget(self.title, 1)
        title_layout.addWidget(QLabel('제목 크기')); title_layout.addWidget(self.title_size)
        form.addWidget(QLabel('제목'),0,0); form.addWidget(title_row,0,1)
        form.addWidget(QLabel('가수'),0,2); form.addWidget(self.artist,0,3)
        typography = QWidget(); type_row = QHBoxLayout(typography); type_row.setContentsMargins(0,0,0,0)
        type_row.addWidget(self.font,1); type_row.addWidget(QLabel('크기')); type_row.addWidget(self.font_size); type_row.addStretch()
        form.addWidget(QLabel('글꼴'),1,0); form.addWidget(typography,1,1,1,3)
        form.addWidget(QLabel('영상 비율'),2,0); form.addWidget(self.size,2,1)
        self.size.setMaximumWidth(270)
        form.addWidget(QLabel('인코더'),2,2); form.addWidget(self.encoder,2,3)
        form.addWidget(QLabel('배경 사진'),3,0); form.addWidget(bg,3,1,1,3)
        form.addWidget(QLabel('배경 어둡기'),4,0); form.addWidget(dim_row,4,1,1,3)
        colors_row = QWidget(); colors_layout = QHBoxLayout(colors_row); colors_layout.setContentsMargins(0,0,0,0)
        colors_layout.addWidget(self.color_theme, 1); colors_layout.addWidget(self.swatch)
        colors_layout.addWidget(self.accent_button); colors_layout.addWidget(self.accent_clear)
        colors_layout.addStretch()
        colors_row.setToolTip('템플릿은 그대로 두고 색 조합만 바꿉니다.')
        form.addWidget(QLabel('색 조합'),5,0); form.addWidget(colors_row,5,1,1,3)
        form.addWidget(QLabel('미리 볼 줄'),6,0); form.addWidget(self.cue,6,1,1,3)
        form.setColumnStretch(1,1); form.setColumnStretch(3,1)
        self.paint_swatch()
        controls_scroll = QScrollArea(); controls_scroll.setWidgetResizable(True); controls_scroll.setFrameShape(QScrollArea.NoFrame)
        controls_scroll.setWidget(self.form_widget); controls_scroll.setMinimumHeight(190); controls_scroll.setMaximumHeight(280)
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
        # Player and 30fps preview clock for the live sync preview.
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.audio_output.setVolume(.8)
        self.player.setAudioOutput(self.audio_output)
        self.player.positionChanged.connect(self.player_position)
        self.player.durationChanged.connect(self.player_duration)
        self.player.playbackStateChanged.connect(self.player_state)
        self.player.errorOccurred.connect(self.player_error)
        self.tick_timer = QTimer(self); self.tick_timer.setInterval(33)
        self.tick_timer.timeout.connect(self.tick_preview)
        if self.has_audio():
            self.player.setSource(QUrl.fromLocalFile(str(Path(self.audio).resolve())))
        else:
            self.play_button.setEnabled(False)
            self.play_button.setToolTip('음원을 연 뒤 사용할 수 있습니다.')
        self.debounce = QTimer(self); self.debounce.setSingleShot(True); self.debounce.setInterval(180)
        self.debounce.timeout.connect(self.update_preview)
        self.template.currentIndexChanged.connect(self.template_changed)
        for widget in (self.size, self.cue): widget.currentIndexChanged.connect(self.schedule)
        for widget in (self.title, self.artist, self.background): widget.textChanged.connect(self.schedule)
        self.font.currentFontChanged.connect(self.schedule); self.font_size.valueChanged.connect(self.schedule)
        self.title_size.valueChanged.connect(self.schedule)
        self.color_theme.currentIndexChanged.connect(self.color_theme_changed)
        self.dim.valueChanged.connect(self.dim_changed)
        self.encoder.currentIndexChanged.connect(self.encoder_changed)
        self.populate_gallery()
        QTimer.singleShot(0, self.update_preview)

    # ---------------------------------------------------------------- live preview
    def has_audio(self):
        return bool(self.audio) and Path(self.audio).is_file()

    def clock_position(self):
        elapsed = time.monotonic() - self.clock_origin
        limit = float(self.duration) if self.duration and self.duration > 0 else elapsed + 1
        return max(0.0, min(limit, elapsed))

    def timed_rows(self):
        return [i for i, row in enumerate(self.rows)
                if row['text'].strip() and row.get('start') is not None]

    def active_row(self, moment):
        """Index of the lyric line that is singing at `moment`, if any."""
        index = None
        for i in self.timed_rows():
            if float(self.rows[i]['start']) <= moment + 1e-6:
                index = i
        return index

    def cue_span(self, index):
        """Start and end (seconds) of one line, bounded by the next line and the song."""
        row = self.rows[index]
        start = float(row['start'])
        following = None
        for i in self.timed_rows():
            if i > index:
                following = float(self.rows[i]['start'])
                break
        end = float(self.duration) if self.duration and self.duration > 0 else start + 3
        if following is not None:
            end = min(end, following)
        if row.get('end') is not None:
            end = min(end, float(row['end']))
        if end <= start:
            end = start + .5
        return start, end

    def neighbours(self, index):
        previous = next((self.rows[j]['text'] for j in range(index-1, -1, -1) if self.rows[j]['text'].strip()), '')
        following = next((self.rows[j]['text'] for j in range(index+1, len(self.rows)) if self.rows[j]['text'].strip()), '')
        return previous, following

    def frame_at(self, moment, options=None):
        """The frame the MP4 would show at `moment` seconds.

        The timeline, the gap handling and the slide all come from `video`, so
        the live preview shows the same continue-through-the-gap picture the
        export writes, not an approximation of it.
        """
        options = options or self.read_options()
        design = video.design_for(options['template'], options['color_theme'], options['custom_accent'])
        plan = self.playback_plan(design)
        if plan is not None:
            item = video.frame_state(plan, moment)
            values = video.preview_values(item, moment, fades=design['style'] == 'fade')
            words = item['row'].get('words') if item['row'] else None
            return video.render_frame(item['text'], options, self.picture, values['portion'],
                                      item['adjacent'], words, moment, self.spectrum, values['alpha'],
                                      item['upcoming'], values['scroll'], item['gap'], values['span'],
                                      item['line_index'])
        # Untimed draft rows: preview the chosen line without a timeline.
        index = self.active_row(moment)
        text, words, adjacent, portion, alpha = '', None, ('', ''), 0.0, 1.0
        if index is not None:
            start, end = self.cue_span(index)
            if start <= moment < end:
                row = self.rows[index]
                text = row['text']; words = row.get('words')
                portion = max(0.0, min(1.0, (moment-start)/max(1e-6, end-start)))
                adjacent = self.neighbours(index)
                if design['style'] == 'fade':
                    alpha = video.transition_alpha(moment-start, end-moment, end-start)
            else:
                adjacent = self.neighbours(index)
        return video.render_frame(text, options, self.picture, portion, adjacent, words, moment,
                                  self.spectrum, alpha, '', 1.0, False, None,
                                  0 if index is None else index)

    def playback_plan(self, design=None):
        """The export's segment plan, or None while the rows have no usable times.

        Cached per layout kind because only a card (or the glass player) carries
        the gap preview, the scroll flag and the two-row queue carry `line_index`;
        the rows and duration fix the rest.
        """
        design = design or video.design_for(self.options['template'], self.options['color_theme'],
                                           self.options['custom_accent'])
        shape = (design['layout'] in ('lyricscard', 'glassplayer'),
                 design['layout'] == 'realkaraoke')
        cached = self.playback_plan_cache
        if cached is not None and cached[0] == shape:
            return cached[1]
        try:
            cues = [row for row in self.rows if row['text'].strip()]
            segments = video.timeline(self.rows, float(self.duration or 0))
            plan = video.segment_plan(segments, cues, design)
        except (ValueError, TypeError):
            return None
        self.playback_plan_cache = (shape, plan)
        return plan

    def show_frame(self, image):
        self.preview.setPixmap(QPixmap.fromImage(image).scaled(
            max(100, self.preview.width()-12), max(100, self.preview.height()-12),
            Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def render_playback(self, moment):
        try:
            options = self.read_options()
            if options['background'] != self.picture_path:
                self.picture = video.background_image(options['background']); self.picture_path = options['background']
            self.show_frame(self.frame_at(moment, options))
            self.preview_title.setText(video.TEMPLATES[options['template']] + ' · 실시간 싱크 미리보기')
        except Exception as exc:
            self.status.setText(str(exc))

    def tick_preview(self):
        if not self.playing: return
        player_position = self.player.position()/1000
        if self.last_player_position is not None and player_position > self.last_player_position + 1e-6:
            if self.clock_fallback:
                self.clock_fallback = False
            self.position_seconds = player_position
            self.clock_origin = time.monotonic() - player_position
        else:
            self.position_seconds = self.clock_position()
            if self.last_player_position is not None:
                self.clock_fallback = True
        self.last_player_position = player_position
        end = float(self.duration) if self.duration and self.duration > 0 else None
        if end and self.position_seconds >= end:
            self.position_seconds = end
            self.render_playback(end - 1e-3)
            self.finish_playback()
            return
        self.render_playback(self.position_seconds)
        self.seek.blockSignals(True); self.seek.setValue(int(self.position_seconds*1000)); self.seek.blockSignals(False)
        total = self.player.duration()/1000 or self.duration
        self.time_label.setText(f'{clock_text(self.position_seconds)} / {clock_text(total)}')

    def finish_playback(self):
        self.playing = False
        self.tick_timer.stop()
        self.player.stop()
        self.last_player_position = None
        self.play_button.setText('▶ 처음부터 재생')
        self.status.setText('미리보기가 끝까지 재생되었습니다. ▶를 누르면 처음부터 다시 재생합니다.')

    def toggle_sync_preview(self):
        if self.playing: self.pause_sync_preview()
        else: self.start_sync_preview()

    def start_sync_preview(self):
        if not self.has_audio():
            self.status.setText('음원을 먼저 열어야 실시간 미리보기를 재생할 수 있습니다.')
            return
        if self.duration and self.position_seconds >= float(self.duration) - .05:
            self.position_seconds = 0.0
            self.player.setPosition(0)
        self.debounce.stop()
        self.playing = True
        self.clock_fallback = False
        self.last_player_position = None
        self.clock_origin = time.monotonic() - self.position_seconds
        if self.spectrum is None: self.start_spectrum()
        self.player.play()
        self.tick_timer.start()
        self.play_button.setText('⏸ 일시정지')
        note = ' · 음원 파형 분석 중…' if self.spectrum is None else ''
        self.status.setText('실시간 싱크 미리보기 재생 중' + note)

    def pause_sync_preview(self):
        if not self.playing: return
        self.playing = False
        self.tick_timer.stop()
        self.player.pause()
        self.last_player_position = None
        self.play_button.setText('▶ 이어서 재생')
        self.status.setText('미리보기를 일시정지했습니다.')

    def stop_sync_preview(self):
        """Always called before export or closing: no player or timer left running."""
        was_playing = self.playing
        self.playing = False
        self.tick_timer.stop()
        if self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self.player.stop()
        self.last_player_position = None
        self.position_seconds = 0.0
        self.clock_origin = time.monotonic()
        self.play_button.setText('▶ 싱크 미리보기')
        return was_playing

    def seek_preview(self, value):
        moment = value/1000
        self.position_seconds = moment
        self.clock_origin = time.monotonic() - moment
        self.last_player_position = None
        total = self.player.duration()/1000 or self.duration
        self.time_label.setText(f'{clock_text(moment)} / {clock_text(total)}')
        self.render_playback(moment)

    def seek_committed(self):
        moment = self.seek.value()/1000
        self.position_seconds = moment
        self.clock_origin = time.monotonic() - moment
        if self.playing: self.player.setPosition(int(moment*1000))

    def player_position(self, position):
        if self.seek.isSliderDown(): return
        self.seek.blockSignals(True); self.seek.setValue(int(position)); self.seek.blockSignals(False)
        if not self.playing:
            moment = position/1000
            self.position_seconds = moment
            self.clock_origin = time.monotonic() - moment
            self.render_playback(moment)
            total = self.player.duration()/1000 or self.duration
            self.time_label.setText(f'{clock_text(moment)} / {clock_text(total)}')

    def player_duration(self, milliseconds):
        if milliseconds > 0:
            self.seek.setMaximum(int(milliseconds))

    def player_state(self, state):
        if state == QMediaPlayer.PlaybackState.PlayingState:
            if self.playing: self.play_button.setText('⏸ 일시정지')
        elif state == QMediaPlayer.PlaybackState.PausedState and self.playing:
            self.play_button.setText('▶ 이어서 재생')

    def player_error(self, *_):
        message = self.player.errorString() or '알 수 없는 오류'
        self.status.setText('음원 재생 오류: ' + message + ' · 화면 미리보기만 계속합니다.')

    def start_spectrum(self):
        if self.spectrum_worker is not None and self.spectrum_worker.isRunning(): return
        if not self.has_audio(): return
        worker = SpectrumWorker(self.audio, self.duration)
        worker.ready.connect(self.spectrum_ready)
        worker.failed.connect(self.spectrum_failed)
        worker.finished.connect(lambda item=worker: _SPECTRUM_THREADS.discard(item))
        _SPECTRUM_THREADS.add(worker)
        self.spectrum_worker = worker
        worker.start()

    def spectrum_ready(self, spectrum):
        self.spectrum = spectrum
        if self.playing:
            self.render_playback(self.position_seconds)
            self.status.setText('실시간 싱크 미리보기 재생 중 · 실제 음원 파형 반영')

    def spectrum_failed(self, message):
        self.spectrum_error = message
        if self.playing:
            self.status.setText('파형 분석을 건너뜁니다: ' + message)

    # ---------------------------------------------------------------- studio
    def choose_style(self, family):
        if family == self.active_style: return
        self.style_choices[self.active_style] = self.template.currentData()
        self.active_style = family
        key = self.style_choices.get(family) or next(k for k,v in video.CATALOG.items() if v['style']==family)
        self.template.setCurrentIndex(self.template.findData(key))

    def template_changed(self, *_):
        self.active_style = video.CATALOG[self.template.currentData()]['style']
        self.style_buttons[self.active_style].setChecked(True)
        self.populate_gallery(); self.paint_swatch(); self.schedule()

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
                # One card size for every ratio: the 16:9 frame sits on the
                # template's own background instead of a black strip.
                card = QImage(184, 112, QImage.Format_RGB32)
                card.fill(QColor(design['background']))
                painter = QPainter(card)
                scaled = frame.scaled(184, 112, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                painter.drawImage(int((184-scaled.width())/2), int((112-scaled.height())/2), scaled)
                painter.end()
                pixmap = QPixmap.fromImage(card)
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
            font_size=self.font_size.value(), title_size=self.title_size.value(),
            background=self.background.text(), dim=self.dim.value(), encoder=self.encoder.currentData(),
            color_theme=self.color_theme.currentData(), custom_accent=self.custom_accent))

    def paint_swatch(self):
        """A small strip of the chosen palette: background, wash, ink, accent."""
        design = video.design_for(self.template.currentData() or self.options['template'],
                                  self.color_theme.currentData(), self.custom_accent)
        width, height = self.swatch.width(), self.swatch.height()
        image = QImage(width, height, QImage.Format_RGB32)
        painter = QPainter(image)
        try:
            wash = QLinearGradient(0, 0, width, 0)
            wash.setColorAt(0, QColor(design['gradient'])); wash.setColorAt(1, QColor(design['background']))
            painter.fillRect(0, 0, width, height, wash)
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(design['ink']))
            painter.drawRoundedRect(int(width*.10), int(height*.38), int(width*.50), max(2, int(height*.24)), 3, 3)
            painter.setBrush(QColor(design['accent']))
            painter.drawEllipse(int(width*.74), int(height*.30), int(width*.18), int(width*.18))
        finally:
            painter.end()
        self.swatch.setPixmap(QPixmap.fromImage(image.scaled(width, height, Qt.IgnoreAspectRatio,
                                                             Qt.SmoothTransformation)))
        chosen = self.custom_accent or design['accent']
        self.accent_button.setText(self.custom_accent.upper() if self.custom_accent else '포인트 색')
        self.accent_button.setStyleSheet(
            'QPushButton {background: %s; color: %s; border: 1px solid #8b97a5; border-radius: 4px; padding: 2px;}'
            % (chosen, '#ffffff' if QColor(chosen).lightness() < 140 else '#1b1b1f'))
        self.accent_clear.setEnabled(bool(self.custom_accent))

    def choose_accent(self):
        start = QColor(self.custom_accent or self.swatch_accent())
        chosen = QColorDialog.getColor(start, self, '포인트 색 선택')
        if not chosen.isValid():
            return
        self.custom_accent = chosen.name().lower()
        self.paint_swatch()
        self.schedule()

    def clear_accent(self):
        if not self.custom_accent:
            return
        self.custom_accent = ''
        self.paint_swatch()
        self.schedule()

    def swatch_accent(self):
        """The palette's own accent, used as the starting colour of the picker."""
        design = video.design_for(self.template.currentData() or self.options['template'],
                                  self.color_theme.currentData())
        return design['accent']

    def color_theme_changed(self, *_):
        self.paint_swatch()
        self.schedule()

    def dim_changed(self, value):
        self.dim_value.setText(f'{int(value)}%')
        self.schedule()

    def encoder_changed(self, *_):
        """Explain the choice: NVENC needs both an FFmpeg build and a live GPU."""
        key = self.encoder.currentData()
        if key == 'nvenc':
            try: available = video.has_nvenc()
            except Exception: available = False
            if available:
                self.encoder.setToolTip('NVENC로 인코딩합니다. 이 FFmpeg에 h264_nvenc가 있지만, '
                                        'GPU 초기화에 실패하면 오류를 알려줍니다.')
            else:
                self.encoder.setToolTip('이 FFmpeg에서 NVENC(h264_nvenc)를 찾지 못했습니다. '
                                        '"자동"을 고르면 CPU로 인코딩합니다.')
                self.status.setText('이 컴퓨터에서는 NVENC를 사용할 수 없습니다. 자동 또는 CPU를 권장합니다.')
        elif key == 'cpu':
            self.encoder.setToolTip('CPU(libx264)로 인코딩합니다. GPU가 없어도 항상 동작합니다.')
        else:
            self.encoder.setToolTip('자동: NVENC가 준비돼 있으면 GPU로, 아니면 CPU로 인코딩합니다.')
        self.schedule()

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
            if self.playing:
                # The live preview owns the label while the song is playing.
                self.render_playback(self.position_seconds)
                return
            words, moment = self.preview_moment()
            index = self.cue.currentIndex() - 1
            image = video.render_frame(self.cue.currentData() or '', options, self.picture, .45,
                                       self.preview_neighbours(), words, moment, None, 1.0, '', 1.0,
                                       False, None, 0 if index < 0 else index)
            self.show_frame(image)
            if not self.worker or not self.worker.isRunning():
                self.status.setText('미리보기 · ▶ 싱크 미리보기로 음원에 맞춰 재생해 볼 수 있습니다.')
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
            if options['encoder'] == 'nvenc' and not video.has_nvenc(video.find_ffmpeg()):
                raise ValueError('NVENC를 사용할 수 없습니다. 이 FFmpeg에 h264_nvenc가 없거나 NVIDIA 드라이버를 '
                                 '찾지 못했습니다. 인코더를 "자동" 또는 "CPU"로 바꿔 주세요.')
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
        self.debounce.stop()
        self.stop_sync_preview()
        self.options_changed.emit(options)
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
        self.stop_sync_preview()
        self.options_changed.emit(self.read_options()); super().reject()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning(): self.cancel_export(); event.ignore(); return
        self.stop_sync_preview()
        self.options_changed.emit(self.read_options()); super().closeEvent(event)
