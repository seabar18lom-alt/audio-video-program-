"""Frame renderers: one registry entry per template layout.

Stage 3 moves the drawing that used to live inside `video.render_frame` into
small renderer functions collected in `RENDERERS`. `render_frame` keeps its
signature and looks the renderer up by the template catalog's `layout` key, so
the 20 existing templates behave exactly as before while a new look can be
added without touching them:

    from lyricsync.renderers import RenderContext, register_renderer

    @register_renderer('particles')
    def render_particles(context: RenderContext):
        context.painter.fillRect(...)        # draw into context.painter

A catalog entry whose `layout` is `'particles'` then uses it immediately.
Particles, 3D lyric motion, shaders: all of that belongs in a renderer like
this one, not in the template catalog or the encoder.

Everything here is standard-library plus Qt. No model, no paid API.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (QImage, QPainter, QColor, QFont, QFontMetricsF,
                           QLinearGradient, QPen, QPainterPath)

# Lyric card contrast: one crisp current line, calmer and smaller neighbours.
LYRIC_CURRENT = '#ffffff'
LYRIC_ADJACENT = '#9ea6b2'
LYRIC_ADJACENT_RATIO = .70
LYRIC_BASE_ALPHA = 64

# Lyric line cross-fade for the fade and lyric-card styles.
FADE_IN_SECONDS = .32
FADE_OUT_SECONDS = .24


# ---------------------------------------------------------------- text fitting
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


# ---------------------------------------------------------------- fill helpers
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


# ---------------------------------------------------------------- context
@dataclass
class RenderContext:
    """Everything one frame needs: the painter, the template, and the lyric state.

    A renderer receives this and draws. `spectrum`, `words` and `time` may be
    None (a still preview, an untimed line, an unanalysed song), so renderers
    fall back to their decorative look instead of failing the frame.
    """
    painter: QPainter
    width: int
    height: int
    options: dict
    design: dict
    picture: Optional[QImage] = None
    text: str = ''
    progress: float = 0.0
    adjacent: tuple = ('', '')
    words: Optional[list] = None
    time: Optional[float] = None
    spectrum: object = None
    transition: float = 1.0

    @property
    def w(self):
        return self.width

    @property
    def h(self):
        return self.height

    @property
    def scale(self):
        return min(self.width, self.height)/720

    @property
    def layout(self):
        return self.design['layout']

    @property
    def style(self):
        return self.design['style']

    @property
    def light(self):
        return self.design['palette'] == 'light'

    @property
    def ink(self):
        return self.design['ink']

    @property
    def accent(self):
        return self.design['accent']

    @property
    def opacity(self):
        return max(0.0, min(1.0, float(self.transition)))


# ---------------------------------------------------------------- registry
RENDERERS = {}


def register_renderer(layout_key, function=None):
    """Register the renderer used for a template catalog `layout` key.

    Both `register_renderer('key', draw)` and the decorator form
    `@register_renderer('key')` are accepted.
    """
    key = str(layout_key).strip()
    if not key:
        raise ValueError('렌더러 이름이 필요합니다.')
    if function is None:
        def decorate(item):
            return register_renderer(key, item)
        return decorate
    if not callable(function):
        raise TypeError('렌더러는 함수여야 합니다.')
    RENDERERS[key] = function
    return function


def renderer_for(layout_key):
    """The renderer for `layout_key`, falling back to the centred layout."""
    return RENDERERS.get(str(layout_key), RENDERERS.get('center', _render_center))


# ---------------------------------------------------------------- shared pieces
def _draw_plate(ctx):
    """Background colour, diagonal gradient and the optional photo."""
    p, w, h = ctx.painter, ctx.w, ctx.h
    image_color = ctx.design['background']
    p.fillRect(QRectF(0, 0, w, h), QColor(image_color))
    gradient = QLinearGradient(0, 0, w, h)
    gradient.setColorAt(0, QColor(ctx.design['gradient']))
    gradient.setColorAt(1, QColor(image_color))
    p.fillRect(QRectF(0, 0, w, h), gradient)
    if ctx.picture is not None:
        scaled = ctx.picture.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawImage(int((w-scaled.width())/2), int((h-scaled.height())/2), scaled)
        p.fillRect(QRectF(0, 0, w, h),
                   QColor(245, 240, 231, 210) if ctx.light else QColor(5, 10, 18, 180))


def _draw_header(ctx, title_box, artist_box, align, title_size):
    draw_fitted(ctx.painter, title_box, ctx.options['title'], ctx.options['font'],
                title_size, ctx.ink, True, align)
    draw_fitted(ctx.painter, artist_box, ctx.options['artist'], ctx.options['font'],
                20*ctx.scale, ctx.accent, False, align)


def _draw_lyric_line(ctx, box, align):
    """The current lyric line, faded as a whole while a line enters or leaves."""
    p = ctx.painter
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        if ctx.style == 'motion':
            # Large typography without assuming word-level alignment.
            size = min(100, int(ctx.options['font_size']*1.5))*ctx.scale
        else:
            size = ctx.options['font_size']*ctx.scale
        draw_fitted(p, box, ctx.text, ctx.options['font'], size, ctx.ink, True, align)
    finally:
        p.restore()


def _draw_footer(ctx, margin):
    """Karaoke bar, real-band bars and the accent rule under the lyric block."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    if ctx.style == 'karaoke' and ctx.text:
        # Frame accurate line progress; no inaccurate word/phoneme claims.
        bar = QRectF(margin, h*.88, w-2*margin, max(5, 9*scale))
        p.fillRect(bar, QColor(ctx.ink))
        p.fillRect(QRectF(bar.x(), bar.y(), bar.width()*max(0, min(1, ctx.progress)), bar.height()),
                   QColor(ctx.accent))
    if ctx.style == 'visualizer':
        # Real band energy when the audio was analysed; decorative otherwise.
        bars = QRectF(margin, h*.785, w-2*margin, h*.055)
        draw_bars(p, bars, ctx.accent, bar_values(ctx.spectrum, ctx.time, 35), ctx.progress, 35, .34, True)
    if ctx.layout not in ('frame', 'split'):
        p.fillRect(QRectF(margin, h*.92, w-2*margin, max(1, scale)), QColor(ctx.accent))


def _draw_cinematic_bars(ctx):
    if ctx.design['palette'] == 'cinematic':
        ctx.painter.fillRect(QRectF(0, 0, ctx.w, ctx.h*.035), QColor('#050608'))
        ctx.painter.fillRect(QRectF(0, ctx.h*.965, ctx.w, ctx.h*.035), QColor('#050608'))


def _standard_boxes(ctx):
    w, h = ctx.w, ctx.h
    margin = w*.09
    return (margin,
            QRectF(margin, h*.12, w-2*margin, h*.10),
            QRectF(margin, h*.23, w-2*margin, h*.06),
            QRectF(margin, h*.36, w-2*margin, h*.37))


def _draw_album_art(ctx, art, rings=()):
    """Cover photo cropped into `art`, or the ring placeholder without one."""
    p, scale = ctx.painter, ctx.scale
    p.fillRect(art, QColor(ctx.design['gradient']))
    if ctx.picture is not None:
        p.save(); p.setClipRect(art)
        cover = ctx.picture.scaled(int(art.width()), int(art.height()),
                                   Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawImage(int(art.center().x()-cover.width()/2), int(art.center().y()-cover.height()/2), cover)
        p.restore()
    else:
        p.setPen(QPen(QColor(ctx.accent), 2*scale)); p.setBrush(Qt.NoBrush)
        for fraction in rings:
            radius = min(art.width(), art.height())*fraction/2
            p.drawEllipse(art.center(), radius, radius)


# ---------------------------------------------------------------- lyric card
def _render_lyricscard(ctx):
    """Album art, blurred background and previous / current / next lyrics."""
    p, w, h, options = ctx.painter, ctx.w, ctx.h, ctx.options
    # Reuse image for blurred background. QImage scaling is fast and offline.
    if ctx.picture is not None:
        small = ctx.picture.scaled(max(20, w//28), max(20, h//28),
                                   Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        blur = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        p.drawImage(0, 0, blur)
    p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, 175))
    sc = min(w, h)/720
    accent = ctx.accent
    # Album art on the left, lyric column on the right. Portrait stacks them.
    if w >= h:
        diameter = min(h*.46, w*.30)
        art = QRectF(w*.215-diameter/2, h*.5375-diameter/2, diameter, diameter)
        panel = QRectF(w*.45, h*.245, w*.50, h*.585)
        title_box, artist_box = (QRectF(panel.left(), h*.05, panel.width(), h*.10),
                                 QRectF(panel.left(), h*.148, panel.width(), h*.055))
    else:
        diameter = min(w*.60, h*.235)
        art = QRectF(w*.5-diameter/2, h*.345-diameter/2, diameter, diameter)
        panel = QRectF(w*.06, h*.50, w*.88, h*.39)
        title_box, artist_box = (QRectF(w*.08, h*.045, w*.84, h*.065),
                                 QRectF(w*.12, h*.115, w*.76, h*.045))
    draw_fitted(p, title_box, options['title'], options['font'], 45*sc, '#ffffff', True)
    if options['artist']:
        draw_fitted(p, artist_box, options['artist'], options['font'], 20*sc, '#e2dce7')
    path = QPainterPath(); path.addEllipse(art)
    p.save(); p.setClipPath(path)
    if ctx.picture is not None:
        cover = ctx.picture.scaled(int(diameter), int(diameter),
                                   Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawImage(int(art.center().x()-cover.width()/2), int(art.center().y()-cover.height()/2), cover)
    else:
        # No artwork yet: a vinyl record reads as "music" without claiming a photo.
        p.fillRect(art, QColor(8, 10, 16))
        p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(255, 255, 255, 34), max(1., 1.2*sc)))
        for fraction in (.94, .80, .66, .52):
            p.drawEllipse(art.center(), diameter*fraction/2, diameter*fraction/2)
        p.setPen(Qt.NoPen); p.setBrush(QColor(accent)); p.drawEllipse(art.center(), diameter*.17, diameter*.17)
        p.setBrush(QColor(9, 11, 17)); p.drawEllipse(art.center(), diameter*.025, diameter*.025)
    p.restore()
    p.setPen(QPen(QColor(255, 255, 255, 120), max(1., 2*sc))); p.setBrush(Qt.NoBrush); p.drawEllipse(art)
    p.setPen(Qt.NoPen); p.setBrush(QColor(5, 7, 12, 150)); p.drawRoundedRect(panel, 18*sc, 18*sc)
    p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(255, 255, 255, 26), max(1., 1.5*sc)))
    p.drawRoundedRect(panel, 18*sc, 18*sc)
    previous, nxt = ctx.adjacent or ('', '')
    text = ctx.text
    if not text: previous, nxt = '', ''
    if '\n' in text and not nxt:
        parts = text.split('\n', 1); text, nxt = parts[0], parts[1]
    fill = frame_fill(ctx.progress, ctx.words, ctx.time)
    # One opacity group for the lyric block: a line fades in and out as a whole.
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        shares = ((0.0, .28), (.28, .44), (.72, .28))

        def row_rect(index):
            top, share = shares[index]
            return QRectF(panel.x(), panel.y()+panel.height()*top, panel.width(), panel.height()*share)

        band = QRectF(panel.left()+panel.width()*.02, row_rect(1).top(),
                      panel.width()*.96, row_rect(1).height())
        highlight = QColor(accent); highlight.setAlpha(46)
        p.setPen(Qt.NoPen); p.setBrush(highlight); p.drawRoundedRect(band, 12*sc, 12*sc)
        channel = QRectF(band.left()+band.width()*.02, band.bottom()-max(6., 9*sc),
                         band.width()*.96, max(3., 4*sc))
        track = QColor(accent); track.setAlpha(70)
        p.fillRect(channel, track)
        if fill > 0:
            p.fillRect(QRectF(channel.x(), channel.y(), channel.width()*fill, channel.height()), QColor(accent))
            p.fillRect(QRectF(channel.x()+channel.width()*fill-max(1., 2*sc), channel.y()-max(1., 2*sc),
                              max(2., 3*sc), channel.height()+max(2., 4*sc)), QColor('#ffffff'))
        for i, line in enumerate((previous, nxt)):
            if line:
                area = row_rect(0 if i == 0 else 2)
                region = QRectF(area.x()+area.width()*.04, area.y(), area.width()*.92, area.height())
                size = options['font_size']*sc*LYRIC_ADJACENT_RATIO
                # A neighbour is a preview: shorten it rather than fail the whole frame.
                for limit in (len(line), 90, 60, 40):
                    try:
                        draw_fitted(p, region, line if limit == len(line) else line[:limit].rstrip()+'…',
                                    options['font'], size, LYRIC_ADJACENT, False)
                        break
                    except ValueError:
                        continue
        if text:
            region = QRectF(band.x()+band.width()*.02, band.top()+band.height()*.06,
                            band.width()*.96, band.height()*.76)
            draw_karaoke(p, region, text, options['font'], options['font_size']*sc,
                         QColor(LYRIC_CURRENT), QColor(255, 255, 255, LYRIC_BASE_ALPHA), fill, True, 2)
    finally:
        p.restore()
    # Real band energy under the lyric column (landscape) or above it (portrait).
    values = bar_values(ctx.spectrum, ctx.time, 28)
    if values:
        if w >= h:
            strip = QRectF(panel.x(), panel.bottom()+h*.012, panel.width(), h*.042)
        else:
            strip = QRectF(panel.x(), panel.top()-h*.034, panel.width(), h*.024)
        draw_bars(p, strip, accent, values, 0.0, 28, .45, False, 175)


register_renderer('lyricscard', _render_lyricscard)


# ---------------------------------------------------------------- text layouts
def _render_center(ctx):
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin, title_box, artist_box, box = _standard_boxes(ctx)
    p.fillRect(QRectF(margin, h*.09, 46*scale, 4*scale), QColor(ctx.accent))
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*scale)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    _draw_footer(ctx, margin)


register_renderer('center', _render_center)


def _render_frame(ctx):
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin, title_box, artist_box, box = _standard_boxes(ctx)
    p.setPen(QPen(QColor(ctx.accent), 2*scale)); p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(w*.05, h*.055, w*.9, h*.89))
    p.fillRect(QRectF(w*.42, h*.33, w*.16, 3*scale), QColor(ctx.accent))
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*scale)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    _draw_footer(ctx, margin)


register_renderer('frame', _render_frame)


def _render_left(ctx):
    p, h, scale = ctx.painter, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin, title_box, artist_box, box = _standard_boxes(ctx)
    align = Qt.AlignLeft | Qt.AlignVCenter
    p.fillRect(QRectF(margin, h*.35, 4*scale, h*.39), QColor(ctx.accent))
    box = QRectF(margin+24*scale, h*.36, ctx.w-2*margin-24*scale, h*.37)
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, align, 30*scale)
    _draw_lyric_line(ctx, box, align)
    _draw_footer(ctx, margin)


register_renderer('left', _render_left)


def _render_bottom(ctx):
    p, w, h = ctx.painter, ctx.w, ctx.h
    _draw_plate(ctx)
    margin, title_box, artist_box, _box = _standard_boxes(ctx)
    band = QColor(255, 255, 255, 150) if ctx.light else QColor(0, 0, 0, 145)
    p.fillRect(QRectF(0, h*.62, w, h*.32), band)
    box = QRectF(margin, h*.65, w-2*margin, h*.25)
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*ctx.scale)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    _draw_footer(ctx, margin)


register_renderer('bottom', _render_bottom)


def _render_poster(ctx):
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.09
    title_box = QRectF(margin, h*.13, w-2*margin, h*.20)
    artist_box = QRectF(margin, h*.35, w-2*margin, h*.06)
    box = QRectF(margin, h*.53, w-2*margin, h*.32)
    p.fillRect(QRectF(w*.32, h*.46, w*.36, 3*scale), QColor(ctx.accent))
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 48*scale)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    _draw_footer(ctx, margin)


register_renderer('poster', _render_poster)


def _render_split(ctx):
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.09
    title_box = QRectF(margin, h*.12, w-2*margin, h*.10)
    artist_box = QRectF(margin, h*.23, w-2*margin, h*.06)
    box = QRectF(margin, h*.36, w-2*margin, h*.37)
    if w > h:
        art = QRectF(w*.07, h*.20, w*.34, h*.60)
        title_box = QRectF(w*.47, h*.16, w*.46, h*.13)
        artist_box = QRectF(w*.47, h*.30, w*.46, h*.07)
        box = QRectF(w*.47, h*.43, w*.46, h*.36)
    else:
        art = QRectF(w*.24, h*.08, w*.52, h*.29)
        title_box = QRectF(margin, h*.40, w-2*margin, h*.09)
        artist_box = QRectF(margin, h*.50, w-2*margin, h*.05)
        box = QRectF(margin, h*.60, w-2*margin, h*.26)
    _draw_album_art(ctx, art, (.80, .62, .44, .15))
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*scale)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    _draw_footer(ctx, margin)


register_renderer('split', _render_split)
