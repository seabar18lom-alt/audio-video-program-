"""Template rendering (via `lyricsync.renderers`) and atomic H.264 export.

Stage 3 moves the per-template drawing into `renderers.py` and adds an encoder
choice (`auto` / `cpu` / `nvenc`), while keeping the stage 1/2 contract: the
same `render_frame` signature, every frame drawn at 30fps and streamed straight
into FFmpeg, and an interrupted export that leaves the previous file untouched.
No model downloads, no paid API.
"""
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
from PySide6.QtGui import QImage, QImageReader, QPainter, QColor
from .project import validate
from .template_catalog import (CATALOG, COLOR_THEMES, COLOR_THEME_LABELS, FAMILIES, LAYOUT_LABELS,
                               STYLES, design_for)
from .renderers import (DEFAULT_DIM, DIM_MAX, DIM_MIN, FADE_IN_SECONDS, FADE_OUT_SECONDS,
                        LYRIC_ADJACENT, LYRIC_ADJACENT_RATIO, LYRIC_BASE_ALPHA, LYRIC_CURRENT,
                        RENDERERS, SCROLL_SECONDS, RenderContext, bar_values, dim_alpha,
                        dim_percent, draw_bars, draw_fitted, draw_karaoke, draw_karaoke_outlined,
                        fit_lyric, frame_fill, karaoke_fraction, register_renderer, renderer_for,
                        scroll_amount, transition_alpha)


TEMPLATES = {key: value['label'] for key, value in CATALOG.items()}
SIZES = {'가로 HD · 1280×720': (1280, 720), '가로 FHD · 1920×1080': (1920, 1080),
         '세로 쇼츠 · 720×1280': (720, 1280), '세로 FHD · 1080×1920': (1080, 1920),
         '정사각 · 1080×1080': (1080, 1080), '세로 4:5 · 1080×1350': (1080, 1350)}
# `dim` is the darkness left over the background photo, in percent. 40 % keeps
# a photo visible instead of the fixed 70~80 % cover the first versions used.
# `color_theme` is a palette preset ('template' = the colours the template was
# designed with) and `title_size` the title's pixel size at a 720px short edge;
# both have a default, so a project saved before them keeps drawing as it did.
DEFAULTS = dict(template='ytlyrics', size='가로 HD · 1280×720', title='', artist='',
                font='Malgun Gothic', font_size=48, background='', dim=DEFAULT_DIM,
                encoder='auto', color_theme='template', title_size=36, custom_accent='')

# The title size is a pixel size at a 720px short edge, like `font_size`.
TITLE_MIN, TITLE_MAX, TITLE_DEFAULT = 16, 100, 36

# `auto` keeps a saved project working on a machine without an NVIDIA GPU: the
# project stores the choice, not the encoder that happened to run last time.
ENCODERS = ('auto', 'cpu', 'nvenc')
ENCODER_LABELS = {
    'auto': '자동 · NVENC가 되면 GPU, 실패하면 CPU',
    'cpu': 'CPU · libx264 (가장 안전)',
    'nvenc': 'GPU · NVENC (RTX 3060 등)',
}
NVENC_CODEC = 'h264_nvenc'
CPU_CODEC = 'libx264'
ENCODER_SHORT = {'auto': '자동', 'cpu': 'CPU', 'nvenc': 'NVENC'}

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
    # Projects saved before the title size existed have no key: they read as 36.
    if isinstance(result['title_size'], bool) or not isinstance(result['title_size'], int) \
            or not TITLE_MIN <= result['title_size'] <= TITLE_MAX:
        raise ValueError(f'제목 크기는 {TITLE_MIN}~{TITLE_MAX} 사이 정수여야 합니다.')
    # Same for the colour theme: an unknown key is refused rather than guessed.
    if not isinstance(result['color_theme'], str) or result['color_theme'] not in COLOR_THEMES:
        raise ValueError('지원하지 않는 색 조합입니다.')
    # The user's own point colour ('#rrggbb'), empty when the palette decides it.
    accent = result['custom_accent']
    if not isinstance(accent, str) or (accent and not re.fullmatch(r'#[0-9a-fA-F]{6}', accent)):
        raise ValueError('포인트 색은 #rrggbb 형식이거나 비어 있어야 합니다.')
    result['custom_accent'] = accent.lower()
    # Projects saved before the dim option have no key and read as the default.
    if isinstance(result['dim'], bool) or not isinstance(result['dim'], int) \
            or not DIM_MIN <= result['dim'] <= DIM_MAX:
        raise ValueError(f'배경 어둡기는 {DIM_MIN}~{DIM_MAX} 사이 정수여야 합니다.')
    for key in ('title', 'artist', 'font', 'background'):
        if not isinstance(result[key], str): raise ValueError('영상 설정 형식이 잘못되었습니다.')
    # Projects saved before stage 3 have no 'encoder' key: they read as 'auto'.
    if result['encoder'] not in ENCODERS:
        raise ValueError('인코더 설정이 올바르지 않습니다.')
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


_NVENC_CACHE = {}


def has_nvenc(ffmpeg_path=None):
    """True when this FFmpeg build offers the h264_nvenc encoder.

    Only the build is inspected (`ffmpeg -encoders`), because asking whether a
    GPU can actually initialise costs a real encode. A build can list NVENC
    while the driver or GPU is missing, which is exactly why `auto` mode also
    falls back to CPU when the encoder fails to open.
    """
    path = str(ffmpeg_path) if ffmpeg_path else None
    if path is None:
        try:
            path = find_ffmpeg()
        except (FileNotFoundError, OSError):
            return False
    if path in _NVENC_CACHE:
        return _NVENC_CACHE[path]
    supported = False
    try:
        result = subprocess.run([path, '-hide_banner', '-loglevel', 'error', '-encoders'],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=20, creationflags=_no_window())
        output = (result.stdout or b'').decode('utf8', 'replace')
        # Encoder lines look like ` V....D h264_nvenc  NVIDIA NVENC H.264 encoder`.
        supported = bool(re.search(r'^\s*V\S*\s+' + re.escape(NVENC_CODEC) + r'\b', output,
                                   re.MULTILINE))
    except Exception:
        supported = False
    _NVENC_CACHE[path] = supported
    return supported


def encoder_args(encoder):
    """FFmpeg video options for one concrete encoder ('cpu' or 'nvenc')."""
    if encoder == 'nvenc':
        # Constant-quality VBR: the GPU keeps the same 20-ish CRF feel as CPU.
        return ['-c:v', NVENC_CODEC, '-preset', 'p5', '-tune', 'hq', '-rc', 'vbr',
                '-cq', '20', '-b:v', '0', '-pix_fmt', 'yuv420p']
    return ['-c:v', CPU_CODEC, '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p']


def encoder_plan(encoder, ffmpeg_path=None):
    """Concrete encoders to try, in order, for a saved `encoder` setting."""
    encoder = encoder if encoder in ENCODERS else 'auto'
    if encoder == 'nvenc':
        return ['nvenc']
    if encoder == 'cpu':
        return ['cpu']
    return ['nvenc', 'cpu'] if has_nvenc(ffmpeg_path) else ['cpu']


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


def phase_count(count):
    """Render steps for one cue: about 20 per second (frames / 30 * 20), 12..60."""
    return min(60, max(12, round(count*2/3)))


def phase_budget(cues):
    """Per-cue cap kept for callers of stage 1; export now renders every frame."""
    return max(12, min(60, 1500 // max(1, cues)))


def render_frame(text, options, picture=None, progress=0.0, adjacent=None, words=None, time=None,
                 spectrum=None, transition=1.0, upcoming='', scroll=1.0, gap=False, span=None,
                 line_index=0):
    """Draw one frame with the renderer registered for the template's layout.

    The signature and behaviour are the stage 1/2 contract: the original 20
    templates draw exactly as before. The drawing itself lives in `renderers.py`,
    so a new look is added by registering one renderer for a new `layout` key in
    the template catalog, with no change to this function.

    `upcoming` carries the next lyric while an instrumental gap is on screen,
    `scroll` is the 0..1 row slide of a lyric card and `span` the current
    segment's (start, end) in seconds. `line_index` is which lyric row is on
    screen (0 = the first line), which 실전 노래방 uses to alternate its two rows;
    it defaults to 0, so a still frame and every older renderer are unaffected.
    """
    options = settings(options)
    w, h = SIZES[options['size']]
    image = QImage(w, h, QImage.Format_RGB32)
    image.fill(QColor('#101723'))
    p = QPainter(image); p.setRenderHint(QPainter.Antialiasing)
    try:
        design = design_for(options['template'], options['color_theme'], options['custom_accent'])
        try:
            row_index = max(0, int(line_index))
        except (TypeError, ValueError):
            row_index = 0
        context = RenderContext(painter=p, width=w, height=h, options=options, design=design,
                                picture=picture, text='' if text is None else text,
                                progress=progress, adjacent=adjacent or ('', ''),
                                words=words, time=time, spectrum=spectrum, transition=transition,
                                upcoming=upcoming or '', scroll=scroll, gap=bool(gap), span=span,
                                line_index=row_index)
        renderer_for(design['layout'])(context)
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


def segment_plan(segments, cues, design):
    """Per-timeline-segment text, word timings and neighbour lines (fixed per cue).

    A lyric card (and the glass player) also gets `upcoming` for its instrumental
    gaps: while no line is being sung the next one waits dim in the current slot,
    so the panel never empties between two lyrics, and `scroll` says whether the
    line still has to slide in (a line that waited through the gap is already in
    place). 실전 노래방 gets the same waiting line, because its two rows alternate
    and it needs to know which row is which: `line_index` carries the row number
    (0 = the song's first line), and during a gap it is the row that is coming.
    """
    panel = design['layout'] in ('lyricscard', 'glassplayer')
    queue = design['layout'] == 'realkaraoke'
    plan, cue_index = [], -1
    for position, (start, end, text) in enumerate(segments):
        row = None
        if text:
            cue_index += 1
            row = cues[cue_index]
        previous = next((segments[j][2] for j in range(position-1, -1, -1) if segments[j][2]), '')
        following = next((segments[j][2] for j in range(position+1, len(segments)) if segments[j][2]), '')
        upcoming = ''
        adjacent = None
        if panel or queue:
            if text:
                adjacent = (previous, following)
            else:
                # A gap keeps a line on screen: the next one waits dim, and
                # after the last lyric the line just sung stays instead of
                # leaving an empty panel. The row that would repeat it is blank.
                upcoming = following or previous
                adjacent = ('' if upcoming == previous else previous,
                            '' if upcoming else following)
        plan.append(dict(start=start, end=end, text=text, row=row, adjacent=adjacent,
                         upcoming=upcoming, gap=not text, scroll=True,
                         line_index=cue_index if text or not following else cue_index+1))
    for before, here in zip(plan, plan[1:]):
        if before['upcoming'] and before['upcoming'] == here['text'] and here['text']:
            here['scroll'] = False
    return plan


def frame_state(plan, moment):
    """The plan entry on screen at `moment` seconds."""
    index = 0
    for position, item in enumerate(plan):
        if item['start']/FPS <= moment + 1e-9:
            index = position
        else:
            break
    return plan[index]


def preview_values(item, moment, fades=True):
    """Portion, opacity and slide for one segment at a moment (live preview).

    Uses the same `transition_alpha` and `scroll_amount` curves as the export,
    so what the studio shows while the song plays is what the MP4 will hold.
    """
    start, end = item['start']/FPS, item['end']/FPS
    length = max(1e-6, end-start)
    local = max(0.0, min(length, moment-start))
    alpha = transition_alpha(local, length-local, length) if (fades and item['text']) else 1.0
    scroll = scroll_amount((moment-start)/SCROLL_SECONDS) if item.get('scroll', True) else 1.0
    return dict(portion=max(0.0, min(1.0, local/length)), alpha=alpha,
                scroll=scroll, span=(start, end))


def _encode_attempt(ffmpeg, folder, encoder, width, height, fps, audio, duration, total, plan,
                    options, picture, spectrum, fades, cancel, report):
    """Render every frame into one FFmpeg process.

    Returns None on success, or FFmpeg's error text so the caller can decide
    whether another encoder is worth trying. Nothing is placed at the
    destination here: the finished file stays in the staging folder.
    """
    output = folder/'video.mp4'
    errors_path = folder/'errors.txt'
    command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
               '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', f'{width}x{height}', '-r', str(fps),
               '-i', 'pipe:0', '-i', str(audio),
               '-map', '0:v:0', '-map', '1:a:0', '-map_metadata', '-1',
               *encoder_args(encoder),
               '-c:a', 'aac', '-b:a', '192k', '-t', f'{duration:.6f}',
               '-movflags', '+faststart', '-progress', 'progress.txt', str(output)]
    with errors_path.open('wb') as errors:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=errors, cwd=folder, creationflags=_no_window())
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
                slide = scroll_amount((moment-start/fps)/SCROLL_SECONDS) if item.get('scroll', True) else 1.0
                words = item['row'].get('words') if item['row'] else None
                image = render_frame(item['text'], options, picture, portion,
                                     item['adjacent'], words, moment, spectrum, alpha,
                                     item['upcoming'], slide, item['gap'], (start/fps, end/fps),
                                     item['line_index'])
                try:
                    proc.stdin.write(frame_bytes(image))
                except (BrokenPipeError, OSError, ValueError):
                    broken = True
                    break
                if proc.poll() is not None:
                    broken = True
                    break
                if frame_index % 10 == 0:
                    report(2+int(frame_index/total*96),
                           f'프레임 렌더링 중 · {ENCODER_SHORT.get(encoder, encoder)}')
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
        # A half-written attempt must not be mistaken for the next one's output.
        try: output.unlink()
        except OSError: pass
        return detail or f'FFmpeg 종료 코드 {proc.returncode}'
    return None


def export_video(audio, rows, duration, options, destination, cancel=None, progress=None, spectrum=None):
    """Render all frames at 30fps and stream raw BGRA straight into FFmpeg.

    No thousands of intermediate PNGs on disk: one frame is rendered, written to
    the encoder's stdin and dropped. Progress reporting, immediate cancellation,
    atomic `os.replace` and the preserved `errors.txt` contract are unchanged.
    With `encoder='auto'` an NVENC attempt that cannot open (no GPU or driver)
    is retried on the CPU, so a saved project never fails just because it was
    made on a different machine.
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
    if options['encoder'] == 'nvenc' and not has_nvenc(ffmpeg):
        raise ValueError('NVENC 인코더를 사용할 수 없습니다. 이 FFmpeg 빌드에 h264_nvenc가 없거나 '
                         'NVIDIA 드라이버/GPU를 찾지 못했습니다. 인코더를 "자동" 또는 "CPU"로 바꿔 주세요.')
    encoders = encoder_plan(options['encoder'], ffmpeg)
    picture = background_image(options['background'])
    design = design_for(options['template'], options['color_theme'], options['custom_accent'])
    # Only the quiet subtitle family cross-fades; a card keeps its lines on
    # screen and slides them instead, so the lyric never blanks out.
    fades = design['style'] == 'fade'
    width, height = SIZES[options['size']]
    total = max(1, int(round(duration*fps)))
    plan = segment_plan(segments, cues, design)
    if cancel.is_set(): raise Cancelled()
    # Progress never goes backwards, even when a GPU attempt is retried on the CPU.
    reported = [-1]

    def report(value, message):
        value = max(reported[0], min(100, int(value)))
        reported[0] = value
        progress(value, message)

    if spectrum is None:
        try:
            spectrum = analyze_spectrum(audio, duration, fps=fps, cancel=cancel,
                progress=lambda value, message: report(min(2, int(value*2/100)), message))
        except Cancelled:
            raise
        except Exception:
            # Bars fall back to their decorative curve; never lose the video for it.
            spectrum = None
    if cancel.is_set(): raise Cancelled()
    names = ENCODER_SHORT
    # Staging beside the destination permits atomic replacement on the same volume.
    with tempfile.TemporaryDirectory(prefix='lyrics-video-', dir=target.parent) as tmp:
        folder = Path(tmp)
        last_error, saved = '', False
        for position, encoder in enumerate(encoders):
            if cancel.is_set(): raise Cancelled()
            if position:
                report(2, f'{names.get(encoders[0], encoders[0])}를 시작하지 못해 '
                          f'{names.get(encoder, encoder)} 인코딩으로 전환합니다')
            last_error = _encode_attempt(ffmpeg, folder, encoder, width, height, fps, audio, duration,
                                         total, plan, options, picture, spectrum, fades, cancel, report)
            if last_error is None:
                saved = True
                break
        if not saved:
            hint = ''
            if 'nvenc' in encoders:
                hint = ('\nNVENC를 초기화하지 못했습니다. NVIDIA 드라이버와 GPU를 확인하거나 '
                        '인코더를 "자동" 또는 "CPU"로 바꿔 주세요.')
            raise RuntimeError('영상 내보내기 실패:\n' + (last_error or '알 수 없는 FFmpeg 오류') + hint)
        os.replace(folder/'video.mp4', target)
        report(100, '영상 저장 완료')
    return str(target)
