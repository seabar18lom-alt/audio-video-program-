"""Template renderer and atomic CPU H.264 export. No model downloads."""
from __future__ import annotations
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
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


def find_ffmpeg():
    candidates = [Path(__file__).resolve().parents[1]/'ffmpeg'/'bin'/'ffmpeg.exe',
                  Path(__file__).resolve().parents[1]/'ffmpeg.exe']
    for path in candidates:
        if path.is_file(): return str(path)
    found = shutil.which('ffmpeg')
    if not found:
        raise FileNotFoundError('FFmpeg를 찾을 수 없습니다. PATH에 등록하거나 앱의 ffmpeg/bin 폴더에 ffmpeg.exe를 넣어주세요.')
    return found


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
    """Per-cue cap, so a long song does not fill the disk with intermediate frames."""
    return max(12, min(60, 1500 // max(1, cues)))


def _lyrics_card(p, w, h, options, picture, accent, text, progress, adjacent, words=None, time=None):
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


def render_frame(text, options, picture=None, progress=0.0, adjacent=None, words=None, time=None):
    options = settings(options)
    w, h = SIZES[options['size']]
    scale = min(w, h)/720
    image = QImage(w, h, QImage.Format_RGB32)
    image.fill(QColor('#101723'))
    p = QPainter(image); p.setRenderHint(QPainter.Antialiasing)
    try:
        design = CATALOG[options['template']]
        if design['layout'] == 'lyricscard':
            _lyrics_card(p,w,h,options,picture,design['accent'],text,progress,adjacent,words,time)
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
        if mode == 'motion':
            # Large typography without assuming word-level alignment.
            draw_fitted(p,box,text,options['font'],min(100, int(options['font_size']*1.5))*scale,ink,True,align)
        else:
            draw_fitted(p,box,text,options['font'],options['font_size']*scale,ink,True,align)
        if mode == 'karaoke' and text:
            # Frame accurate line progress; no inaccurate word/phoneme claims.
            bar = QRectF(margin, h*.88, w-2*margin, max(5, 9*scale))
            p.fillRect(bar,QColor(ink))
            p.fillRect(QRectF(bar.x(),bar.y(),bar.width()*max(0,min(1,progress)),bar.height()),QColor(accent))
        if mode == 'visualizer':
            # Decorative bars rather than claiming real spectrum analysis.
            p.setPen(Qt.NoPen)
            for index in range(35):
                magnitude = (0.2 + 0.8 * abs(math.sin(index*.78+progress*4)) * abs(math.cos(index*.23)))
                height = magnitude*h*.055
                x = margin + (w-2*margin)*index/35
                p.fillRect(QRectF(x,h*.84-height,(w-2*margin)/50,height),QColor(accent))
        if layout not in ('frame','split'):
            p.fillRect(QRectF(margin,h*.92,w-2*margin,max(1,scale)),QColor(accent))
    finally: p.end()
    return image


def export_video(audio, rows, duration, options, destination, cancel=None, progress=None):
    cancel = cancel or threading.Event()
    progress = progress or (lambda value, message: None)
    options = settings(options)
    segments = timeline(rows, duration)
    cues = [r for r in rows if r['text'].strip()]
    budget = phase_budget(len(cues))
    audio = Path(audio).resolve(); target = Path(destination).resolve()
    if not audio.is_file(): raise FileNotFoundError('음원 파일을 찾을 수 없습니다.')
    if audio == target: raise ValueError('음원과 출력 파일의 경로가 같습니다.')
    if options['background'] and Path(options['background']).resolve() == target:
        raise ValueError('배경 이미지와 출력 경로가 같습니다.')
    ffmpeg = find_ffmpeg()
    picture = background_image(options['background'])
    if cancel.is_set(): raise Cancelled()
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    # Staging beside the destination permits atomic replacement on the same volume.
    with tempfile.TemporaryDirectory(prefix='lyrics-video-', dir=target.parent) as tmp:
        folder = Path(tmp)
        manifest = ['ffconcat version 1.0']
        cache = {}
        cue_index = -1
        for i, (start, end, text) in enumerate(segments):
            if cancel.is_set(): raise Cancelled()
            source = None
            if text:
                cue_index += 1
                source = cues[cue_index]
            words = source.get('words') if source else None
            count = end-start
            design = CATALOG[options['template']]
            mode = design['style']
            animated = bool(text) and (mode in ('karaoke', 'visualizer', 'fade', 'motion') or design['layout'] == 'lyricscard')
            phases = min(phase_count(count), budget) if animated else 1
            for phase in range(phases):
                if cancel.is_set(): raise Cancelled()
                begin = start + round(count*phase/phases)
                finish = start + round(count*(phase+1)/phases)
                if finish <= begin: continue
                portion = (phase+.5)/phases if phases > 1 else 0.0
                # Midpoint of the phase in seconds: word timestamps are absolute there.
                moment = (begin + (finish-begin)/2)/30
                fill = frame_fill(portion, words, moment)
                previous = next((segments[j][2] for j in range(i-1,-1,-1) if segments[j][2]), '')
                following = next((segments[j][2] for j in range(i+1,len(segments)) if segments[j][2]), '')
                adjacent = (previous, following) if design['layout']=='lyricscard' else None
                key = (text, round(portion, 4), round(fill, 4), adjacent)
                if key not in cache:
                    name = f'frame{len(cache):05d}.png'
                    if not render_frame(text, options, picture, portion, adjacent, words, moment).save(str(folder/name)):
                        raise OSError('영상용 이미지를 저장하지 못했습니다. 디스크 공간을 확인하세요.')
                    cache[key] = name
                manifest.extend([f"file '{cache[key]}'", 'option framerate 30', f'duration {(finish-begin)/30:.9f}'])
                last_frame = cache[key]
            progress(int((i+1)/len(segments)*15), '가사 화면 준비 중')
        manifest.extend([f"file '{last_frame}'", 'option framerate 30'])
        (folder/'frames.txt').write_text('\n'.join(manifest)+'\n', encoding='ascii')
        output = folder/'video.mp4'
        args = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-f', 'concat', '-safe', '0', '-i', 'frames.txt', '-i', str(audio),
                '-map', '0:v:0', '-map', '1:a:0', '-map_metadata', '-1',
                '-vf', 'fps=30', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k',
                '-t', f'{duration:.6f}', '-movflags', '+faststart', '-progress', 'progress.txt', str(output)]
        with (folder/'errors.txt').open('wb') as errors:
            proc = subprocess.Popen(args, cwd=folder, stdout=subprocess.DEVNULL, stderr=errors, creationflags=flags)
            try:
                while proc.poll() is None:
                    if cancel.wait(.15):
                        proc.terminate()
                        try: proc.wait(timeout=5)
                        except subprocess.TimeoutExpired: proc.kill(); proc.wait()
                        raise Cancelled()
                    report = folder/'progress.txt'
                    if report.exists():
                        try:
                            lines = report.read_text(encoding='utf8').splitlines()
                            values = [int(line.split('=',1)[1]) for line in lines if line.startswith('out_time_us=') and line.split('=',1)[1].lstrip('-').isdigit()]
                            if values: progress(min(99, 15+int(max(values)/1_000_000/duration*84)), 'MP4 인코딩 중')
                        except OSError: pass
            finally:
                if proc.poll() is None: proc.kill(); proc.wait()
        if cancel.is_set(): raise Cancelled()
        if proc.returncode or not output.is_file():
            detail = (folder/'errors.txt').read_text(encoding='utf8', errors='replace')[-3000:]
            raise RuntimeError('영상 내보내기 실패:\n' + detail)
        os.replace(output, target)
        progress(100, '영상 저장 완료')
    return str(target)
