"""Bounded-memory waveform decoding through Qt; no additional dependency."""
import math
from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget
from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat


class Waveform(QWidget):
    seek = Signal(int)
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(145)
        self.setToolTip('클릭: 재생 위치 이동 · 휠: 확대/축소 · 재생 위치를 중심으로 표시')
        self.peaks = []
        self.duration = 0
        self.position = 0
        self.zoom = 1
        self.rows = []
        self.decoder = None
        self.notice = '음원을 열면 파형이 표시됩니다.'

    def load(self, path):
        if self.decoder:
            self.decoder.stop()
            self.decoder.deleteLater()
        self.peaks = []
        self.position = 0
        self.duration = 0
        self.zoom = 1
        self.notice = '파형 분석 중…'
        self.decoder = QAudioDecoder(self)
        # Decode in the native PCM format. Some Qt FFmpeg builds fail to
        # resample MP3 when a forced output format is requested.
        self.decoder.bufferReady.connect(self.consume)
        self.decoder.finished.connect(self.finished)
        self.decoder.error.connect(self.failed)
        self.decoder.setSource(QUrl.fromLocalFile(path))
        self.decoder.start()
        self.update()

    def consume(self):
        import array
        buf = self.decoder.read()
        if not buf.isValid():
            return
        fmt = buf.format()
        formats = {QAudioFormat.Int16: ('h', 32768, 0),
                   QAudioFormat.Int32: ('i', 2147483648, 0),
                   QAudioFormat.Float: ('f', 1, 0),
                   QAudioFormat.UInt8: ('B', 128, 128)}
        if fmt.sampleFormat() not in formats:
            self.decoder.stop()
            self.notice = '파형 형식 미지원 · 재생/편집은 계속 가능합니다.'
            self.update()
            return
        code, scale, center = formats[fmt.sampleFormat()]
        samples = array.array(code, bytes(buf.constData()))
        rate = fmt.sampleRate() * fmt.channelCount()
        offset = max(0, buf.startTime()) / 1_000_000
        # 50 peak buckets per second; memory does not grow at PCM sample rate.
        step = max(1, rate // 50)
        for start in range(0, len(samples), step):
            index = int((offset + start / rate) * 50)
            if index >= len(self.peaks):
                self.peaks.extend([0.0] * (index + 1 - len(self.peaks)))
            self.peaks[index] = max(self.peaks[index], min(1.0, max((abs(v-center) for v in samples[start:start+step]), default=0) / scale))
        self.update()

    def finished(self):
        self.notice = '' if self.peaks else '파형 데이터 없음'
        self.update()

    def failed(self, *_):
        self.notice = '파형 분석 실패 · ' + self.decoder.errorString()
        self.message.emit(self.notice)
        self.update()

    def bounds(self):
        total = max(self.duration / 1000, len(self.peaks) / 50, 1)
        span = total / self.zoom
        left = max(0, min(total - span, self.position / 1000 - span / 2))
        return left, span

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#111c2b'))
        left, span = self.bounds()
        width, height = self.width(), self.height()
        mid = height / 2
        p.setPen(QPen(QColor('#42cbb4'), 1))
        for x in range(width):
            a = int((left + x / max(width, 1) * span) * 50)
            b = int((left + (x + 1) / max(width, 1) * span) * 50) + 1
            peak = max(self.peaks[a:b], default=0)
            p.drawLine(x, int(mid - peak*(mid-25)), x, int(mid + peak*(mid-25)))
        p.setPen(QColor('#7189a7'))
        for i in range(6):
            t = left + i * span / 5
            x = int(i * (width-50) / 5)
            p.drawText(x, height-5, f'{int(t)//60:02}:{t%60:05.2f}')
        p.setPen(QColor('#e6b86b'))
        for i, row in enumerate(self.rows):
            t = row.get('start')
            if t is not None and left <= t <= left+span:
                x = int((t-left)/span*width)
                p.drawLine(x, 18, x, height-20)
                p.drawText(x+3, 16, str(i+1))
        p.setPen(QPen(QColor('#ffffff'), 2))
        x = int((self.position/1000-left)/span*width)
        p.drawLine(x, 20, x, height-20)
        if self.notice:
            p.drawText(self.rect(), Qt.AlignCenter, self.notice)
        p.end()

    def mousePressEvent(self, event):
        left, span = self.bounds()
        self.seek.emit(int((left + event.position().x()/max(1, self.width())*span)*1000))

    def wheelEvent(self, event):
        self.zoom = max(1, min(64, self.zoom * (2 if event.angleDelta().y() > 0 else .5)))
        self.update()
        event.accept()
