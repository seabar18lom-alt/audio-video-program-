"""Template renderer and atomic CPU H.264 export. No model downloads."""
from __future__ import annotations
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from array import array
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QImage, QImageReader, QPainter, QColor, QFont, QFontMetricsF, QLinearGradient, QPen, QPainterPath
from .project import validate
from .template_catalog import STYLES, CATALOG, LAYOUT_LABELS

TEMPLATES = {key: value['label'] for key, value in CATALOG.items()}
SIZES = {'가로 HD · 1280×720': (1280, 720), '가로 FHD · 1920×1080': (1920, 1080),
         '세로 쇼츠 · 720×1280': (720, 1280), '세로 FHD · 1080×1920': (1080, 1920),
         '정사각 · 1080×1080': (1080, 1080)}
DEFAULTS = dict(template='ytlyrics', size='가로 HD · 1280×720', title='', artist='',
                font='Malgun Gothic', font_size=48, background='')

# Lyric card contrast: one crisp current line, calmer and smaller neighbours.
LYRIC_CURRENT = '#ffffff'
LYRIC_ADJACENT = '#9ea6b2'
LYRIC_ADJACENT_RATIO = .70
LYRIC_BASE_ALPHA = 64

# Every frame of the video is rendered, so the whole song plays at a true 30fps.
FPS = 30

# Offline spectrum: an ffmpeg-decoded low-rate mono stream is plenty for eight
# musical bands, and keeps the analysis to the standard library only (no numpy).
SPECTRUM_RATE = 8000        # Hz of the decoded PCM used for the analysis
SPECTRUM_WINDOW = 512       # 64ms analysis window at 8000Hz
SPECTRUM_BANDS = (60, 110, 170, 260, 400, 620, 950, 1400, 2100, 3200)
SPECTRUM_FLOOR = 26         # dB of dynamic range kept per band
SPECTRUM_SILENT = -42       # a band quieter than this never lights up
SPECTRUM_GATE = 26          # dB below the loudest band at that frame: silent
SPECTRUM_GATE_RAMP = 10     # dB ramp from that gate up to full height

# Lyric line cross-fade for the fade and lyric-card styles.
FADE_IN_SECONDS = .32
FADE_OUT_SECONDS = .24


class Cancelled(Exception): pass


def settings(value=None):
    result = dict(DEFAULTS)
    if isinstance(value, dict):
        for key in result:
            if key in value: result[key] = value[key]
    if result['template'] not in TEMPLATES or result['size'] not in SIZES:
        raise ValueError('지원하지 않는 영상 템플릿 또는 크기입니다.')
    if isinstance(result['font_size'], bool) or not isinstance(result['font_size'], int) or not 20 <= result['font_size'] <= 100:
        raise ValueError('글자 크기는 20~100이어야 합니다.')
    for key in ('title', 'artist', 'font', 'background'):
        if not isinstance(result[key], str): raise ValueError('영상 설정 형식이 잘못되었습니다.')
    return result


def _no_window():
    return subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def find_ffmpeg():
    candidates = [Path(__file__).resolve().parents[1]/'ffmpeg'/'bin'/'ffmpeg.exe',
                  Path(__file__).resolve().parents[1]/'ffmpeg.exe']
    for path in candidates:
        if path.is_file(): return str(path)
    found = shutil.which('ffmpeg')
    if not found:
        raise FileNotFoundError('FFmpeg를 찾을 수 없습니다. PATH에 등록하거나 앱의 ffmpeg/bin 폴더에 ffmpeg.exe를 넣어주세요.')
    return found


def decode_mono_pcm(audio, rate=SPECTRUM_RATE, cancel=None):
    """Decode anything FFmpeg reads into mono s16 samples, without temp files."""
    ffmpeg = find_ffmpeg()
    args = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-i', str(audio),
            '-vn', '-ac', '1', '-ar', str(int(rate)), '-f', 's16le', '-acodec', 'pcm_s16le', 'pipe:1']
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, creationflags=_no_window())
    chunks, errors = [], b''
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            chunk = proc.stdout.read(1 << 18)
            if not chunk:
                break
            chunks.append(chunk)
        errors = proc.stderr.read() or b''
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill(); proc.wait()
        for pipe in (proc.stdout, proc.stderr):
            try: pipe.close()
            except OSError: pass
    if proc.returncode:
        detail = errors.decode('utf8', 'replace')[-800:]
        raise RuntimeError('음원을 디코딩하지 못했습니다.\n' + detail)
    data = b''.join(chunks)
    samples = array('h')
    samples.frombytes(data[:len(data)//2*2])
    if sys.byteorder != 'little':
        samples.byteswap()
    return samples


class Spectrum:
    """Per-video-frame loudness of a few musical bands, each value 0..1."""

    def __init__(self, frames, fps=FPS, bands=SPECTRUM_BANDS):
        self.frames = [tuple(float(value) for value in frame) for frame in frames]
        self.fps = float(fps)
        self.bands = tuple(float(band) for band in bands)

    def __len__(self):
        return len(self.frames)

    def __bool__(self):
        return bool(self.frames)

    @property
    def duration(self):
        return len(self.frames)/self.fps

    def at(self, time):
        """Band values at a moment, blended between the two nearest frames."""
        if time is None or not self.frames:
            return None
        position = max(0.0, min(len(self.frames)-1.0, float(time)*self.fps))
        low = int(position)
        high = min(low+1, len(self.frames)-1)
        weight = position - low
        first, second = self.frames[low], self.frames[high]
        return tuple(a*(1-weight) + b*weight for a, b in zip(first, second))

    def level(self, time):
        values = self.at(time)
        return 0.0 if not values else sum(values)/len(values)

    def bars(self, time, count=35):
        """`count` display bars stretched across the band axis."""
        values = self.at(time)
        if values is None or count < 1:
            return None
        if len(values) == 1:
            return (values[0],)*count
        span = len(values)-1
        result = []
        for index in range(count):
            position = (index/(count-1) if count > 1 else 0)*span
            low = int(math.floor(position))
            high = min(low+1, span)
            weight = position - low
            result.append(values[low]*(1-weight) + values[high]*weight)
        return tuple(result)


def _percentile(values, share):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(round(share*(len(ordered)-1)))
    return ordered[max(0, min(len(ordered)-1, index))]


def _normalise_bands(raw, count):
    """Per-band dB scale plus a per-frame gate against spectral leakage.

    Without the gate a band that only ever hears leakage from a nearby strong
    note would still fill its whole height, because its own history is quiet.
    """
    if not raw:
        return []
    floors = []
    for index in range(count):
        decibels = [20*math.log10(frame[index]+1e-9) for frame in raw]
        top = _percentile(decibels, .90)
        floors.append(None if top < SPECTRUM_SILENT else top-SPECTRUM_FLOOR)
    result = []
    for frame in raw:
        decibels = [20*math.log10(value+1e-9) for value in frame]
        loudest = max(decibels)
        row = []
        for index, value in enumerate(decibels):
            floor = floors[index]
            if floor is None:
                row.append(0.0)
                continue
            relative = max(0.0, min(1.0, (value-(loudest-SPECTRUM_GATE))/(SPECTRUM_GATE_RAMP)))
            row.append(min(max(0.0, min(1.0, (value-floor)/SPECTRUM_FLOOR)), relative))
        result.append(row)
    # A short release keeps the bars from flickering frame to frame.
    smoothed, previous = [], [0.0]*count
    for row in result:
        previous = [max(value, prior*.62) for value, prior in zip(row, previous)]
        smoothed.append(list(previous))
    return smoothed


_SPECTRUM_CACHE = {}
_SPECTRUM_ORDER = []


def analyze_spectrum(audio, duration=None, fps=FPS, rate=SPECTRUM_RATE, window=SPECTRUM_WINDOW,
                     bands=SPECTRUM_BANDS, cancel=None, progress=None):
    """Offline band energy for every frame of the song (standard library only).

    The audio is decoded once by FFmpeg and each frame's window is measured with
    a Goertzel filter per band. No model, no paid API, no numpy.
    """
    progress = progress or (lambda value, message: None)
    path = Path(audio).resolve()
    if not path.is_file():
        raise FileNotFoundError('음원 파일을 찾을 수 없습니다.')
    bands = tuple(float(band) for band in bands)
    try:
        stat = path.stat()
        stamp = (str(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        stamp = None
    key = (stamp, round(float(fps), 3), int(rate), int(window), bands) if stamp else None
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if key is not None and key in _SPECTRUM_CACHE:
        return _SPECTRUM_CACHE[key]
    progress(0, '음원 파형 분석 중')
    samples = decode_mono_pcm(path, rate, cancel)
    total = len(samples)
    if total < window:
        raise ValueError('음원이 너무 짧아 파형을 분석할 수 없습니다.')
    seconds = float(duration) if duration and duration > 0 else total/rate
    frames = max(1, int(round(seconds*fps)))
    step = rate/fps
    coefficients = tuple(2*math.cos(2*math.pi*band/rate) for band in bands)
    # A Hann taper keeps a strong note from leaking into neighbouring bands.
    taper = tuple(.5-.5*math.cos(2*math.pi*index/max(1, window-1)) for index in range(window))
    raw = []
    limit = max(1, total-window)
    for index in range(frames):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        center = int(index*step)
        start = min(max(0, center-window//2), limit)
        chunk = [sample*weight for sample, weight in zip(samples[start:start+window], taper)]
        energies = []
        for coefficient in coefficients:
            first = second = 0.0
            for sample in chunk:
                current = sample + coefficient*first - second
                second = first
                first = current
            power = first*first + second*second - coefficient*first*second
            energies.append(math.sqrt(power if power > 0 else 0.0)/max(1, len(chunk)))
        raw.append(energies)
        if index % 30 == 0:
            progress(min(99, int(index/max(1, frames)*100)), '음원 파형 분석 중')
    spectrum = Spectrum(_normalise_bands(raw, len(bands)), fps, bands)
    if key is not None:
        _SPECTRUM_CACHE[key] = spectrum
        _SPECTRUM_ORDER.append(key)
        while len(_SPECTRUM_ORDER) > 2:
            _SPECTRUM_CACHE.pop(_SPECTRUM_ORDER.pop(0), None)
    progress(100, '음원 파형 분석 완료')
    return spectrum


def timeline(rows, duration, fps=30):
    """Non-overlapping frame ranges, including instrumental gaps, [start,end)."""
    validate(dict(version=2, rows=rows))
    if not math.isfinite(duration) or duration <= 0: raise ValueError('음원 길이를 확인할 수 없습니다. 음원이 로드된 뒤 다시 시도하세요.')
    if not rows or not any(r['text'].strip() for r in rows): raise ValueError('내보낼 가사가 없습니다.')
    cues = [r for r in rows if r['text'].strip()]
    if any(r.get('start') is None for r in cues): raise ValueError('시간이 없는 가사가 있습니다. 모든 줄의 시작 시간을 지정하세요.')
    if any(b['start'] <= a['start'] for a, b in zip(cues, cues[1:])):
        raise ValueError('가사 시작 시간이 중복되거나 순서가 역전되어 있습니다.')
    total = max(1, round(duration*fps))
    result, cursor = [], 0
    for i, row in enumerate(cues):
        if row['start'] >= duration: raise ValueError(f'{i+1}번째 가사가 음원 길이 밖에 있습니다.')
        following = cues[i+1]['start'] if i+1 < len(cues) else duration
        end = min(row.get('end') if row.get('end') is not None else following, following, duration)
        start_frame, end_frame = round(row['start']*fps), min(total, round(end*fps))
        if end_frame <= start_frame:
            raise ValueError(f'{i+1}번째 가사 구간이 영상 한 프레임보다 짧습니다. 시간을 조정하세요.')
        if start_frame > cursor: result.append((cursor, start_frame, ''))
        result.append((start_frame, end_frame, row['text']))
        cursor = end_frame
    if cursor < total: result.append((cursor, total, ''))
    return result


def background_image(path):
    if not path: return None
    reader = QImageReader(path); reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull(): raise ValueError('배경 이미지를 읽을 수 없습니다. JPG 또는 PNG 파일을 다시 선택하세요.')
    return image


def draw_fitted(painter, rect, text, family, size, color, bold=False, alignment=Qt.AlignCenter):
    if not text: return
    flags = alignment | Qt.TextWordWrap
    minimum = max(14, int(size*.45))
    for pixels in range(int(size), minimum-1, -1):
        font = QFont(family); font.setPixelSize(pixels); font.setBold(bold)
        metrics = QFontMetricsF(font)
        bounds = metrics.boundingRect(rect, flags, text)
        if bounds.height() <= rect.height() and bounds.width() <= rect.width()+1:
            painter.setFont(font); painter.setPen(QColor(color)); painter.drawText(rect, flags, text)
            return
    raise ValueError('한 화면에 가사가 너무 깁니다. 줄을 나누거나 글자 크기를 줄여주세요.')


def _wrap_text(metrics, text, width):
    """Wrap at spaces, splitting a single over-long word by character."""
    def split_long(token):
        pieces, current = [], ''
        for character in token:
            if current and metrics.horizontalAdvance(current + character) > width:
                pieces.append(current); current = character
            else:
                current += character
        if current: pieces.append(current)
        return pieces
    lines, current = [], ''
    for word in text.split(' '):
        candidate = f'{current} {word}' if current else word
        if metrics.horizontalAdvance(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current); current = ''
        if metrics.horizontalAdvance(word) > width:
            pieces = split_long(word)
            lines.extend(pieces[:-1]); current = pieces[-1]
        else:
            current = word
    if current: lines.append(current)
    return lines or ['']


def fit_lyric(family, text, rect, size, bold=True, max_lines=2):
    """Largest pixel size up to `size` where text wraps into max_lines inside rect."""
    minimum = max(14, int(size*.45))
    for pixels in range(int(size), minimum-1, -1):
        font = QFont(family); font.setPixelSize(pixels); font.setBold(bold)
        metrics = QFontMetricsF(font)
        lines = _wrap_text(metrics, text, rect.width())
        if len(lines) <= max_lines and all(metrics.horizontalAdvance(line) <= rect.width()+1 for line in lines) \
                and metrics.height()*len(lines) <= rect.height()+1:
            return font, metrics, lines
    return None


def draw_karaoke(p, rect, text, family, size, fill, base, fraction, bold=True, max_lines=2):
    """Dim queue first, then the sung part revealed left to right through a clip."""
    fitted = fit_lyric(family, text.replace('\n', ' '), rect, size, bold, max_lines)
    if fitted is None:
        raise ValueError('한 화면에 가사가 너무 깁니다. 줄을 나누거나 글자 크기를 줄여주세요.')
    font, metrics, lines = fitted
    p.setFont(font)
    step = metrics.height()
    top = rect.center().y() - step*len(lines)/2
    remaining = max(0.0, min(1.0, float(fraction)))*sum(len(line) for line in lines)
    for index, line in enumerate(lines):
        width = metrics.horizontalAdvance(line)
        left = rect.center().x() - width/2
        baseline = top + metrics.ascent() + index*step
        p.setPen(base); p.drawText(QPointF(left, baseline), line)
        if remaining > 0:
            count = min(len(line), remaining)
            whole = int(count)
            reach = metrics.horizontalAdvance(line[:whole])
            if whole < len(line) and count > whole:
                reach += (count - whole)*metrics.horizontalAdvance(line[whole])
            p.save()
            p.setClipRect(QRectF(left - 2, baseline - metrics.ascent() - 2, reach + 2, step + 4))
            p.setPen(fill); p.drawText(QPointF(left, baseline), line)
            p.restore()
            remaining -= len(line)
    return step


def karaoke_fraction(words, time):
    """How much of a line is sung at `time`, weighted by word length.

    Word timestamps let the fill pause on a held note and sit still between
    words instead of sweeping at a constant speed. Returns None when the row
    has no usable word timings, so callers fall back to line progress.
    """
    if not words or time is None:
        return None
    spans = []
    for item in words:
        if not isinstance(item, dict): continue
        label, start, end = item.get('word'), item.get('start'), item.get('end')
        if not isinstance(label, str) or start is None or end is None: continue
        try: start, end = float(start), float(end)
        except (TypeError, ValueError): continue
        if not math.isfinite(start) or not math.isfinite(end) or end < start: continue
        spans.append((start, end, max(1, len(label))))
    if not spans:
        return None
    spans.sort()
    total = sum(weight for _, _, weight in spans)
    done = 0.0
    for start, end, weight in spans:
        if time >= end: done += weight
        elif time > start: done += weight*(time-start)/max(1e-6, end-start)
    return max(0.0, min(1.0, done/total))


def frame_fill(progress, words=None, time=None):
    """Fill 0..1 for a frame: word-based when possible, else line progress."""
    value = karaoke_fraction(words, time)
    return max(0.0, min(1.0, float(progress if value is None else value)))


def phase_count(count):
    """Render steps for one cue: about 20 per second (frames / 30 * 20), 12..60."""
    return min(60, max(12, round(count*2/3)))


def phase_budget(cues):
    """Per-cue cap kept for callers of stage 1; export now renders every frame."""
    return max(12, min(60, 1500 // max(1, cues)))


def transition_alpha(local, remaining, length):
    """Smooth alpha 0..1 for a lyric line at its edges (fade / lyric card)."""
    if length <= .45:
        return 1.0
    fade_in = min(FADE_IN_SECONDS, length*.35)
    fade_out = min(FADE_OUT_SECONDS, length*.30)
    alpha = 1.0
    if local < fade_in:
        alpha = min(alpha, max(0.0, local/fade_in))
    if remaining < fade_out:
        alpha = min(alpha, max(0.0, remaining/fade_out))
    alpha = max(0.0, min(1.0, alpha))
    return alpha*alpha*(3-2*alpha)


def bar_values(spectrum, time, count=35):
    if spectrum is None or time is None:
        return None
    try:
        values = spectrum.bars(time, count)
    except Exception:
        return None
    if not values or max(values) <= .01:
        return None
    return values


def draw_bars(p, rect, colour, values=None, progress=0.0, count=35, gap=.34, mirror=False, alpha=255):
    """Bars growing up from the bottom of rect.

    With real band energy they follow the music; without it the same decorative
    curve as before is drawn, so a song never renders an empty bar strip.
    """
    if rect.width() <= 0 or rect.height() <= 0 or count < 1:
        return
    if values is None:
        values = [(0.2 + 0.8*abs(math.sin(i*.78+progress*4))*abs(math.cos(i*.23))) for i in range(count)]
    base = QColor(colour)
    step = rect.width()/count
    width = max(1.0, step*(1-gap))
    radius = max(1.0, min(width/2, rect.height()*.07))
    p.setPen(Qt.NoPen)
    for index in range(count):
        value = max(0.0, min(1.0, float(values[index] if index < len(values) else 0.0)))
        height = max(rect.height()*.10, value*rect.height())
        x = rect.x() + index*step + (step-width)/2
        shade = QColor(base)
        shade.setAlpha(max(0, min(255, int(alpha*(.55+.45*value)))))
        p.setBrush(shade)
        p.drawRoundedRect(QRectF(x, rect.bottom()-height, width, height), radius, radius)
        if mirror:
            ghost = QColor(base)
            ghost.setAlpha(max(0, min(255, int(alpha*.26*value))))
            p.setBrush(ghost)
            p.drawRoundedRect(QRectF(x, rect.bottom()+max(1., rect.height()*.05), width, height*.45), radius, radius)


def _lyrics_card(p, w, h, options, picture, accent, text, progress, adjacent, words=None, time=None,
                 spectrum=None, transition=1.0):
    # Reuse image for blurred background. QImage scaling is fast and offline.
    if picture is not None:
        small = picture.scaled(max(20,w//28),max(20,h//28),Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
        blur = small.scaled(w,h,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
        p.drawImage(0,0,blur)
    p.fillRect(QRectF(0,0,w,h),QColor(0,0,0,175))
    sc=min(w,h)/720
    # Album art on the left, lyric column on the right. Portrait stacks them.
    if w >= h:
        diameter = min(h*.46, w*.30)
        art = QRectF(w*.215-diameter/2, h*.5375-diameter/2, diameter, diameter)
        panel = QRectF(w*.45, h*.245, w*.50, h*.585)
        title_box, artist_box = QRectF(panel.left(),h*.05,panel.width(),h*.10), QRectF(panel.left(),h*.148,panel.width(),h*.055)
    else:
        diameter = min(w*.60, h*.235)
        art = QRectF(w*.5-diameter/2, h*.345-diameter/2, diameter, diameter)
        panel = QRectF(w*.06, h*.50, w*.88, h*.39)
        title_box, artist_box = QRectF(w*.08,h*.045,w*.84,h*.065), QRectF(w*.12,h*.115,w*.76,h*.045)
    draw_fitted(p,title_box,options['title'],options['font'],45*sc,'#ffffff',True)
    if options['artist']:
        draw_fitted(p,artist_box,options['artist'],options['font'],20*sc,'#e2dce7')
    path=QPainterPath();path.addEllipse(art)
    p.save();p.setClipPath(path)
    if picture is not None:
        cover=picture.scaled(int(diameter),int(diameter),Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
        p.drawImage(int(art.center().x()-cover.width()/2),int(art.center().y()-cover.height()/2),cover)
    else:
        # No artwork yet: a vinyl record reads as "music" without claiming a photo.
        p.fillRect(art,QColor(8,10,16))
        p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(255,255,255,34),max(1.,1.2*sc)))
        for fraction in (.94,.80,.66,.52):
            p.drawEllipse(art.center(),diameter*fraction/2,diameter*fraction/2)
        p.setPen(Qt.NoPen); p.setBrush(QColor(accent)); p.drawEllipse(art.center(),diameter*.17,diameter*.17)
        p.setBrush(QColor(9,11,17)); p.drawEllipse(art.center(),diameter*.025,diameter*.025)
    p.restore()
    p.setPen(QPen(QColor(255,255,255,120),max(1.,2*sc)));p.setBrush(Qt.NoBrush);p.drawEllipse(art)
    p.setPen(Qt.NoPen); p.setBrush(QColor(5,7,12,150)); p.drawRoundedRect(panel,18*sc,18*sc)
    p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(255,255,255,26),max(1.,1.5*sc))); p.drawRoundedRect(panel,18*sc,18*sc)
    previous,nxt=adjacent or ('','')
    if not text: previous,nxt='', ''
    if '\n' in text and not nxt:
        parts=text.split('\n',1);text,nxt=parts[0],parts[1]
    fill=frame_fill(progress,words,time)
    # One opacity group for the lyric block: a line fades in and out as a whole.
    p.save()
    try:
        p.setOpacity(max(0.0, min(1.0, float(transition))))
        shares=((0.0,.28),(.28,.44),(.72,.28))
        def row_rect(index):
            top,share=shares[index]
            return QRectF(panel.x(),panel.y()+panel.height()*top,panel.width(),panel.height()*share)
        band=QRectF(panel.left()+panel.width()*.02,row_rect(1).top(),panel.width()*.96,row_rect(1).height())
        highlight=QColor(accent);highlight.setAlpha(46)
        p.setPen(Qt.NoPen);p.setBrush(highlight);p.drawRoundedRect(band,12*sc,12*sc)
        channel=QRectF(band.left()+band.width()*.02,band.bottom()-max(6.,9*sc),band.width()*.96,max(3.,4*sc))
        track=QColor(accent);track.setAlpha(70)
        p.fillRect(channel,track)
        if fill > 0:
            p.fillRect(QRectF(channel.x(),channel.y(),channel.width()*fill,channel.height()),QColor(accent))
            p.fillRect(QRectF(channel.x()+channel.width()*fill-max(1.,2*sc),channel.y()-max(1.,2*sc),
                              max(2.,3*sc),channel.height()+max(2.,4*sc)),QColor('#ffffff'))
        for i,line in enumerate((previous,nxt)):
            if line:
                area=row_rect(0 if i==0 else 2)
                region=QRectF(area.x()+area.width()*.04,area.y(),area.width()*.92,area.height())
                size=options['font_size']*sc*LYRIC_ADJACENT_RATIO
                # A neighbour is a preview: shorten it rather than fail the whole frame.
                for limit in (len(line),90,60,40):
                    try:
                        draw_fitted(p,region,line if limit==len(line) else line[:limit].rstrip()+'…',options['font'],size,LYRIC_ADJACENT,False)
                        break
                    except ValueError:
                        continue
        if text:
            region=QRectF(band.x()+band.width()*.02,band.top()+band.height()*.06,band.width()*.96,band.height()*.76)
            draw_karaoke(p,region,text,options['font'],options['font_size']*sc,QColor(LYRIC_CURRENT),
                         QColor(255,255,255,LYRIC_BASE_ALPHA),fill,True,2)
    finally:
        p.restore()
    # Real band energy under the lyric column (landscape) or above it (portrait).
    values = bar_values(spectrum, time, 28)
    if values:
        if w >= h:
            strip = QRectF(panel.x(), panel.bottom()+h*.012, panel.width(), h*.042)
        else:
            strip = QRectF(panel.x(), panel.top()-h*.034, panel.width(), h*.024)
        draw_bars(p, strip, accent, values, 0.0, 28, .45, False, 175)


def render_frame(text, options, picture=None, progress=0.0, adjacent=None, words=None, time=None,
                 spectrum=None, transition=1.0):
    options = settings(options)
    w, h = SIZES[options['size']]
    scale = min(w, h)/720
    image = QImage(w, h, QImage.Format_RGB32)
    image.fill(QColor('#101723'))
    p = QPainter(image); p.setRenderHint(QPainter.Antialiasing)
    try:
        design = CATALOG[options['template']]
        if design['layout'] == 'lyricscard':
            _lyrics_card(p,w,h,options,picture,design['accent'],text,progress,adjacent,words,time,
                         spectrum,transition)
            return image
        light = design['palette'] == 'light'
        image_color, ink, accent = design['background'], design['ink'], design['accent']
        p.fillRect(QRectF(0, 0, w, h), QColor(image_color))
        gradient = QLinearGradient(0, 0, w, h)
        gradient.setColorAt(0, QColor(design['gradient']))
        gradient.setColorAt(1, QColor(image_color))
        p.fillRect(QRectF(0, 0, w, h), gradient)
        if picture is not None:
            scaled = picture.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawImage(int((w-scaled.width())/2), int((h-scaled.height())/2), scaled)
            p.fillRect(QRectF(0,0,w,h), QColor(245,240,231,210) if light else QColor(5,10,18,180))
        margin = w*.09
        title_box = QRectF(margin,h*.12,w-2*margin,h*.10)
        artist_box = QRectF(margin,h*.23,w-2*margin,h*.06)
        box = QRectF(margin,h*.36,w-2*margin,h*.37)
        align = Qt.AlignCenter
        layout = design['layout']
        if layout == 'center':
            p.fillRect(QRectF(margin,h*.09,46*scale,4*scale), QColor(accent))
        elif layout == 'frame':
            p.setPen(QPen(QColor(accent), 2*scale)); p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(w*.05,h*.055,w*.9,h*.89))
            p.fillRect(QRectF(w*.42,h*.33,w*.16,3*scale),QColor(accent))
        elif layout == 'left':
            align = Qt.AlignLeft | Qt.AlignVCenter
            p.fillRect(QRectF(margin,h*.35,4*scale,h*.39),QColor(accent))
            box = QRectF(margin+24*scale,h*.36,w-2*margin-24*scale,h*.37)
        elif layout == 'bottom':
            band = QColor(255,255,255,150) if light else QColor(0,0,0,145)
            p.fillRect(QRectF(0,h*.62,w,h*.32), band)
            box = QRectF(margin,h*.65,w-2*margin,h*.25)
        elif layout == 'poster':
            title_box = QRectF(margin,h*.13,w-2*margin,h*.20)
            artist_box = QRectF(margin,h*.35,w-2*margin,h*.06)
            box = QRectF(margin,h*.53,w-2*margin,h*.32)
            p.fillRect(QRectF(w*.32,h*.46,w*.36,3*scale),QColor(accent))
        elif layout == 'split':
            if w > h:
                art = QRectF(w*.07,h*.20,w*.34,h*.60)
                title_box = QRectF(w*.47,h*.16,w*.46,h*.13)
                artist_box = QRectF(w*.47,h*.30,w*.46,h*.07)
                box = QRectF(w*.47,h*.43,w*.46,h*.36)
            else:
                art = QRectF(w*.24,h*.08,w*.52,h*.29)
                title_box = QRectF(margin,h*.40,w-2*margin,h*.09)
                artist_box = QRectF(margin,h*.50,w-2*margin,h*.05)
                box = QRectF(margin,h*.60,w-2*margin,h*.26)
            p.fillRect(art,QColor(design['gradient']))
            if picture is not None:
                p.save(); p.setClipRect(art)
                cover = picture.scaled(int(art.width()),int(art.height()),Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
                p.drawImage(int(art.center().x()-cover.width()/2),int(art.center().y()-cover.height()/2),cover); p.restore()
            else:
                p.setPen(QPen(QColor(accent),2*scale)); p.setBrush(Qt.NoBrush)
                for fraction in (.80,.62,.44,.15):
                    radius = min(art.width(),art.height())*fraction/2
                    p.drawEllipse(art.center(),radius,radius)
        if design['palette'] == 'cinematic':
            p.fillRect(QRectF(0,0,w,h*.035),QColor('#050608'))
            p.fillRect(QRectF(0,h*.965,w,h*.035),QColor('#050608'))
        draw_fitted(p,title_box,options['title'],options['font'],(48 if layout=='poster' else 30)*scale,ink,True,align)
        draw_fitted(p,artist_box,options['artist'],options['font'],20*scale,accent,False,align)
        mode = design['style']
        p.save()
        try:
            p.setOpacity(max(0.0, min(1.0, float(transition))))
            if mode == 'motion':
                # Large typography without assuming word-level alignment.
                draw_fitted(p,box,text,options['font'],min(100, int(options['font_size']*1.5))*scale,ink,True,align)
            else:
                draw_fitted(p,box,text,options['font'],options['font_size']*scale,ink,True,align)
        finally:
            p.restore()
        if mode == 'karaoke' and text:
            # Frame accurate line progress; no inaccurate word/phoneme claims.
            bar = QRectF(margin, h*.88, w-2*margin, max(5, 9*scale))
            p.fillRect(bar,QColor(ink))
            p.fillRect(QRectF(bar.x(),bar.y(),bar.width()*max(0,min(1,progress)),bar.height()),QColor(accent))
        if mode == 'visualizer':
            # Real band energy when the audio was analysed; decorative otherwise.
            bars = QRectF(margin, h*.785, w-2*margin, h*.055)
            draw_bars(p, bars, accent, bar_values(spectrum, time, 35), progress, 35, .34, True)
        if layout not in ('frame','split'):
            p.fillRect(QRectF(margin,h*.92,w-2*margin,max(1,scale)),QColor(accent))
    finally: p.end()
    return image


def frame_bytes(image):
    """Raw BGRA bytes for the FFmpeg rawvideo pipe (Qt ARGB32 is BGRA in memory)."""
    if image.format() != QImage.Format_ARGB32:
        image = image.convertToFormat(QImage.Format_ARGB32)
    width, height = image.width(), image.height()
    stride = image.bytesPerLine()
    expected = width*height*4
    data = image.constBits()
    if stride == width*4 and len(data) >= expected:
        return bytes(data[:expected])
    view = memoryview(data)
    result = bytearray()
    for row in range(height):
        offset = row*stride
        result += view[offset:offset+width*4]
    return bytes(result)


def _segment_plan(segments, cues, design):
    """Per-timeline-segment text, word timings and neighbour lines (fixed per cue)."""
    plan, cue_index = [], -1
    for position, (start, end, text) in enumerate(segments):
        row = None
        if text:
            cue_index += 1
            row = cues[cue_index]
        previous = next((segments[j][2] for j in range(position-1, -1, -1) if segments[j][2]), '')
        following = next((segments[j][2] for j in range(position+1, len(segments)) if segments[j][2]), '')
        plan.append(dict(start=start, end=end, text=text, row=row,
                         adjacent=(previous, following) if design['layout'] == 'lyricscard' else None))
    return plan


def export_video(audio, rows, duration, options, destination, cancel=None, progress=None, spectrum=None):
    """Render all frames at 30fps and stream raw BGRA straight into FFmpeg.

    No thousands of intermediate PNGs on disk: one frame is rendered, written to
    the encoder's stdin and dropped. Progress reporting, immediate cancellation,
    atomic `os.replace` and the preserved `errors.txt` contract are unchanged.
    """
    cancel = cancel or threading.Event()
    progress = progress or (lambda value, message: None)
    options = settings(options)
    fps = FPS
    segments = timeline(rows, duration, fps)
    cues = [r for r in rows if r['text'].strip()]
    audio = Path(audio).resolve(); target = Path(destination).resolve()
    if not audio.is_file(): raise FileNotFoundError('음원 파일을 찾을 수 없습니다.')
    if audio == target: raise ValueError('음원과 출력 파일의 경로가 같습니다.')
    if options['background'] and Path(options['background']).resolve() == target:
        raise ValueError('배경 이미지와 출력 경로가 같습니다.')
    ffmpeg = find_ffmpeg()
    picture = background_image(options['background'])
    design = CATALOG[options['template']]
    fades = design['style'] == 'fade' or design['layout'] == 'lyricscard'
    width, height = SIZES[options['size']]
    total = max(1, int(round(duration*fps)))
    plan = _segment_plan(segments, cues, design)
    if cancel.is_set(): raise Cancelled()
    if spectrum is None:
        try:
            spectrum = analyze_spectrum(audio, duration, fps=fps, cancel=cancel,
                progress=lambda value, message: progress(min(2, int(value*2/100)), message))
        except Cancelled:
            raise
        except Exception:
            # Bars fall back to their decorative curve; never lose the video for it.
            spectrum = None
    if cancel.is_set(): raise Cancelled()
    flags = _no_window()
    # Staging beside the destination permits atomic replacement on the same volume.
    with tempfile.TemporaryDirectory(prefix='lyrics-video-', dir=target.parent) as tmp:
        folder = Path(tmp)
        output = folder/'video.mp4'
        errors_path = folder/'errors.txt'
        command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                   '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', f'{width}x{height}', '-r', str(fps),
                   '-i', 'pipe:0', '-i', str(audio),
                   '-map', '0:v:0', '-map', '1:a:0', '-map_metadata', '-1',
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-b:a', '192k', '-t', f'{duration:.6f}',
                   '-movflags', '+faststart', '-progress', 'progress.txt', str(output)]
        with errors_path.open('wb') as errors:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=errors, cwd=folder, creationflags=flags)
            broken = False
            index = 0
            try:
                for frame_index in range(total):
                    if cancel.is_set(): raise Cancelled()
                    while index+1 < len(plan) and frame_index >= plan[index]['end']:
                        index += 1
                    item = plan[index]
                    start, end = item['start'], item['end']
                    moment = (frame_index+.5)/fps
                    alpha = 1.0
                    if fades and item['text']:
                        alpha = transition_alpha(moment-start/fps, end/fps-moment, (end-start)/fps)
                    portion = (frame_index-start+.5)/max(1, end-start)
                    words = item['row'].get('words') if item['row'] else None
                    image = render_frame(item['text'], options, picture, portion,
                                         item['adjacent'], words, moment, spectrum, alpha)
                    try:
                        proc.stdin.write(frame_bytes(image))
                    except (BrokenPipeError, OSError, ValueError):
                        broken = True
                        break
                    if proc.poll() is not None:
                        broken = True
                        break
                    if frame_index % 10 == 0:
                        progress(2+int(frame_index/total*96), '프레임 렌더링 중')
                if not proc.stdin.closed:
                    try: proc.stdin.close()
                    except (BrokenPipeError, OSError, ValueError): broken = True
                if broken:
                    proc.wait()
                else:
                    while proc.poll() is None:
                        if cancel.is_set(): raise Cancelled()
                        try:
                            if proc.wait(timeout=.15) is not None: break
                        except subprocess.TimeoutExpired:
                            continue
                if cancel.is_set(): raise Cancelled()
            finally:
                if proc.poll() is None:
                    proc.kill(); proc.wait()
                if not proc.stdin.closed:
                    try: proc.stdin.close()
                    except (BrokenPipeError, OSError, ValueError): pass
        if proc.returncode or not output.is_file():
            detail = errors_path.read_text(encoding='utf8', errors='replace')[-3000:]
            raise RuntimeError('영상 내보내기 실패:\n' + (detail or f'FFmpeg 종료 코드 {proc.returncode}'))
        os.replace(output, target)
        progress(100, '영상 저장 완료')
    return str(target)
