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

Two things are shared by every template and therefore live here:

* `dim_alpha(ctx)` is the single source of the background photo's darkness.
  The user sets `dim` (0..90 %), and each renderer lays that much dark cover
  over the photo instead of a hard-coded alpha.
* `draw_karaoke_line(...)` fills the lyric letters themselves left to right.
  Every karaoke-family template uses it, so the sung part of the line is the
  letter colour and not just a progress bar underneath.

Everything here is standard-library plus Qt. No model, no paid API.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (QImage, QPainter, QColor, QFont, QFontMetricsF,
                           QLinearGradient, QRadialGradient, QPen, QPainterPath)

# Lyric card contrast: one crisp current line, calmer and smaller neighbours.
LYRIC_CURRENT = '#ffffff'
LYRIC_ADJACENT = '#9ea6b2'
LYRIC_ADJACENT_RATIO = .70
LYRIC_BASE_ALPHA = 64

# Lyric line cross-fade for the fade styles.
FADE_IN_SECONDS = .32
FADE_OUT_SECONDS = .24

# A lyric card scrolls one row when the next line takes over. The export and
# the live preview both derive the animation from this one number.
SCROLL_SECONDS = .38

# Background photo cover: percent of black laid over the photo (0 = untouched).
DEFAULT_DIM = 40
DIM_MIN, DIM_MAX = 0, 90

# 제목 크기: the title's pixel size at a 720px short edge. 36 is what every
# template was designed with, so each layout keeps its own proportion by
# scaling from this one number instead of from a per-layout constant.
DEFAULT_TITLE_SIZE = 36
TITLE_MIN, TITLE_MAX = 16, 100
# A title may shrink to this size so an over-large 제목 크기 never fails a frame.
TITLE_FLOOR = 10


# ---------------------------------------------------------------- colour helpers
def mix_colours(first, second, share):
    """A colour `share` of the way from `first` to `second` (0..1)."""
    a, b = QColor(first), QColor(second)
    share = max(0.0, min(1.0, float(share)))
    return QColor(int(round(a.red()*(1-share) + b.red()*share)),
                  int(round(a.green()*(1-share) + b.green()*share)),
                  int(round(a.blue()*(1-share) + b.blue()*share)))


# ---------------------------------------------------------------- title sizing
def title_ratio(ctx):
    """The saved 제목 크기 over the 36 every template was designed with."""
    value = ctx.options.get('title_size', DEFAULT_TITLE_SIZE)
    if isinstance(value, bool) or not isinstance(value, int) or not TITLE_MIN <= value <= TITLE_MAX:
        value = DEFAULT_TITLE_SIZE
    return value/DEFAULT_TITLE_SIZE


def title_pixels(ctx, base):
    """Pixel size of the title; `base` is the size the layout uses at 36.

    Poster, lyric card and the others keep their own proportion this way: a
    layout that draws the title at 48 px at 36 draws it at 96 px at 72.
    """
    return max(8.0, float(base)*title_ratio(ctx))


def title_boxes(ctx, title_box, artist_box, room=None):
    """Title and artist boxes for the current 제목 크기.

    At 36 both boxes are returned untouched, so every template keeps exactly
    the composition it was designed with. A larger title grows downward as far
    as the layout's free `room` below the artist line allows and the artist
    line follows it down, so a big title never lands on the artist name.
    """
    if artist_box is None or title_ratio(ctx) <= 1.0:
        return title_box, artist_box
    gap = max(1.0*ctx.scale, ctx.h*.008)
    room = max(0.0, float(ctx.h*.03 if room is None else room))
    limit = artist_box.bottom() + room - artist_box.height() - gap
    height = min(title_box.height()*title_ratio(ctx),
                 max(title_box.height(), limit - title_box.top()))
    title_box = QRectF(title_box.x(), title_box.y(), title_box.width(), height)
    artist_box = QRectF(artist_box.x(), title_box.bottom()+gap,
                        artist_box.width(), artist_box.height())
    return title_box, artist_box


# ---------------------------------------------------------------- text fitting
def draw_fitted(painter, rect, text, family, size, color, bold=False, alignment=Qt.AlignCenter,
                minimum=None):
    """Draw text at `size` px, shrinking until it fits the rect.

    `minimum` is the smallest size still tried; by default a text may shrink to
    45 % of its size, while the title passes a fixed floor so a large 제목 크기
    that does not fit its box still draws instead of failing the frame.
    """
    if not text: return
    flags = alignment | Qt.TextWordWrap
    floor = max(8, int(size*.45)) if minimum is None else max(6, int(minimum))
    for pixels in range(max(1, int(size)), floor-1, -1):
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


def draw_karaoke_outlined(p, rect, text, family, size, fill, base, fraction, outline=None,
                          outline_width=0.0, glow=None, glow_width=0.0, bold=True, max_lines=2):
    """Karaoke fill drawn as a path, so the letters can carry an outline or glow.

    This is the traditional 노래방 look: a thick contrasting outline keeps the
    unsung letters readable on any photo, and the sung part is filled with the
    accent colour exactly as far as the words have been sung.
    """
    fitted = fit_lyric(family, text.replace('\n', ' '), rect, size, bold, max_lines)
    if fitted is None:
        raise ValueError('한 화면에 가사가 너무 깁니다. 줄을 나누거나 글자 크기를 줄여주세요.')
    font, metrics, lines = fitted
    step = metrics.height()
    top = rect.center().y() - step*len(lines)/2
    remaining = max(0.0, min(1.0, float(fraction)))*sum(len(line) for line in lines)
    p.save()
    try:
        for index, line in enumerate(lines):
            width = metrics.horizontalAdvance(line)
            left = rect.center().x() - width/2
            baseline = top + metrics.ascent() + index*step
            path = QPainterPath(); path.addText(QPointF(left, baseline), font, line)
            p.setBrush(Qt.NoBrush)
            if glow is not None and glow_width > 0:
                for scale, alpha in ((1.0, 16), (.68, 26), (.42, 40), (.22, 58)):
                    shade = QColor(glow); shade.setAlpha(alpha)
                    p.setPen(QPen(shade, glow_width*scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.drawPath(path)
            if outline is not None and outline_width > 0:
                p.setPen(QPen(QColor(outline), outline_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(path)
            p.setPen(Qt.NoPen); p.setBrush(QColor(base)); p.drawPath(path)
            if remaining > 0:
                count = min(len(line), remaining)
                whole = int(count)
                reach = metrics.horizontalAdvance(line[:whole])
                if whole < len(line) and count > whole:
                    reach += (count - whole)*metrics.horizontalAdvance(line[whole])
                pad = outline_width + glow_width*.3 + 3
                p.save()
                p.setClipRect(QRectF(left - pad, baseline - metrics.ascent() - pad, reach + pad,
                                     step + pad*2))
                p.setPen(Qt.NoPen); p.setBrush(QColor(fill)); p.drawPath(path)
                p.restore()
                remaining -= len(line)
    finally:
        p.restore()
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


def scroll_amount(value):
    """Smooth 0..1 for the lyric card's row slide (0 = one row lower)."""
    value = max(0.0, min(1.0, float(value)))
    return value*value*(3-2*value)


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


# ---------------------------------------------------------------- background dim
def dim_percent(options):
    """The saved '배경 어둡기' percent, clamped to the slider's range."""
    try:
        value = float(options.get('dim', DEFAULT_DIM))
    except (TypeError, ValueError):
        value = DEFAULT_DIM
    if not math.isfinite(value):
        value = DEFAULT_DIM
    return max(float(DIM_MIN), min(float(DIM_MAX), value))


def dim_alpha(options, extra=0.0):
    """Alpha 0..255 of the dark cover laid over the background photo."""
    percent = min(100.0, dim_percent(options) + max(0.0, float(extra)))
    return int(round(percent/100*255))


# ---------------------------------------------------------------- context
@dataclass
class RenderContext:
    """Everything one frame needs: the painter, the template, and the lyric state.

    A renderer receives this and draws. `spectrum`, `words` and `time` may be
    None (a still preview, an untimed line, an unanalysed song), so renderers
    fall back to their decorative look instead of failing the frame.

    `upcoming` is the next lyric while an instrumental gap is on screen, and
    `scroll` is 0..1 for a lyric card's row slide (1 = already in place).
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
    upcoming: str = ''
    scroll: float = 1.0
    gap: bool = False
    span: Optional[tuple] = None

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
    def themed(self):
        """True when a colour theme other than the template's own is applied."""
        return self.design.get('theme', 'template') != 'template'

    @property
    def ink(self):
        return self.design['ink']

    @property
    def accent(self):
        return self.design['accent']

    @property
    def opacity(self):
        return max(0.0, min(1.0, float(self.transition)))

    @property
    def fill(self):
        return frame_fill(self.progress, self.words, self.time)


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
    """Background colour, diagonal gradient and the optional photo.

    The photo is covered by exactly the `dim` the user chose, so the same
    project looks the same everywhere and 0 % leaves the photo untouched.
    """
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
        if ctx.themed:
            # The chosen theme's own background tints the photo, like the template does.
            cover = QColor(ctx.design['background'])
            cover.setAlpha(dim_alpha(ctx.options))
        elif ctx.light:
            cover = QColor(245, 240, 231, dim_alpha(ctx.options))
        else:
            cover = QColor(5, 10, 18, dim_alpha(ctx.options))
        p.fillRect(QRectF(0, 0, w, h), cover)


def _draw_header(ctx, title_box, artist_box, align, base, room=None, artist_base=None):
    """Title and artist line, with the saved 제목 크기 and the layout's proportion."""
    if ctx.options['title'].strip():
        title_box, artist_box = title_boxes(ctx, title_box, artist_box, room)
    draw_fitted(ctx.painter, title_box, ctx.options['title'], ctx.options['font'],
                title_pixels(ctx, base), ctx.ink, True, align, minimum=TITLE_FLOOR)
    if artist_box is not None:
        draw_fitted(ctx.painter, artist_box, ctx.options['artist'], ctx.options['font'],
                    artist_base or 20*ctx.scale, ctx.accent, False, align)


def _karaoke_colours(ctx):
    """Sung colour, unsung colour and outline for a karaoke lyric."""
    fill = QColor(ctx.accent)
    base = QColor(ctx.ink); base.setAlpha(70 if ctx.light else 96)
    outline = QColor('#ffffff') if ctx.light else QColor('#05070b')
    outline.setAlpha(210 if ctx.light else 225)
    return fill, base, outline


def _draw_lyric_line(ctx, box, align):
    """The current lyric line, faded as a whole while a line enters or leaves.

    Karaoke-family templates fill the letters themselves; the other families
    keep the plain typographic line.
    """
    p = ctx.painter
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        if ctx.style == 'karaoke':
            fill, base, outline = _karaoke_colours(ctx)
            size = min(100, int(ctx.options['font_size']*1.2))*ctx.scale
            draw_karaoke_outlined(p, box, ctx.text, ctx.options['font'], size,
                                  fill, base, ctx.fill, outline, max(2., 3.5*ctx.scale), None, 0,
                                  True, 2)
            return
        if ctx.style == 'motion':
            # Large typography without assuming word-level alignment.
            size = min(100, int(ctx.options['font_size']*1.5))*ctx.scale
        else:
            size = ctx.options['font_size']*ctx.scale
        draw_fitted(p, box, ctx.text, ctx.options['font'], size, ctx.ink, True, align)
    finally:
        p.restore()


def _draw_progress_bar(ctx, rect):
    """The sung share of the current line, drawn as a clean track and fill."""
    p = ctx.painter
    track = QColor(ctx.ink); track.setAlpha(48)
    p.setPen(Qt.NoPen); p.setBrush(track)
    p.drawRoundedRect(rect, rect.height()/2, rect.height()/2)
    fill = max(0.0, min(1.0, ctx.fill))
    if fill > 0:
        p.setBrush(QColor(ctx.accent))
        p.drawRoundedRect(QRectF(rect.x(), rect.y(), max(rect.height(), rect.width()*fill), rect.height()),
                          rect.height()/2, rect.height()/2)


def _draw_footer(ctx, margin):
    """Karaoke bar, real-band bars and the accent rule under the lyric block."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    if ctx.style == 'karaoke' and ctx.text:
        # Frame accurate line progress; no inaccurate word/phoneme claims.
        bar = QRectF(margin, h*.88, w-2*margin, max(5, 9*scale))
        _draw_progress_bar(ctx, bar)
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
    """Album art, blurred background and previous / current / next lyrics.

    A line never blanks out between two lyrics: while an instrumental gap plays
    the next line waits dim in the current slot (kept from `ctx.upcoming`), and
    when a new line takes over the whole stack slides up one row instead of
    fading to an empty panel.
    """
    p, w, h, options = ctx.painter, ctx.w, ctx.h, ctx.options
    # A colour theme gives the card a background of its own; the template's own
    # look keeps the photo (or the bare dark field) it always had.
    if ctx.themed:
        p.fillRect(QRectF(0, 0, w, h), QColor(ctx.design['background']))
        wash = QLinearGradient(0, 0, w, h)
        wash.setColorAt(0, QColor(ctx.design['gradient']))
        wash.setColorAt(1, QColor(ctx.design['background']))
        p.fillRect(QRectF(0, 0, w, h), wash)
    # Reuse image for blurred background. QImage scaling is fast and offline.
    if ctx.picture is not None:
        small = ctx.picture.scaled(max(20, w//28), max(20, h//28),
                                   Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        blur = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        p.drawImage(0, 0, blur)
    if ctx.picture is not None or not ctx.themed:
        # The photo is darkened from the slider; a theme's own background is not.
        p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, dim_alpha(ctx.options)))
    sc = min(w, h)/720
    accent = ctx.accent
    # The card's own text: the theme's ink stays readable on a light palette.
    if ctx.light:
        current_colour = QColor(ctx.ink)
        adjacent_colour = mix_colours(ctx.ink, ctx.design['background'], .42)
    else:
        current_colour = QColor(LYRIC_CURRENT)
        adjacent_colour = QColor(LYRIC_ADJACENT)
    artist_colour = '#e2dce7' if not ctx.light else mix_colours(ctx.ink, ctx.design['background'], .22).name()
    # Album art on the left, lyric column on the right. Portrait stacks them.
    if w >= h:
        diameter = min(h*.46, w*.30)
        art = QRectF(w*.215-diameter/2, h*.5375-diameter/2, diameter, diameter)
        panel = QRectF(w*.45, h*.245, w*.50, h*.585)
        title_box, artist_box = (QRectF(panel.left(), h*.05, panel.width(), h*.10),
                                 QRectF(panel.left(), h*.148, panel.width(), h*.055))
        room = h*.04
    else:
        diameter = min(w*.60, h*.235)
        art = QRectF(w*.5-diameter/2, h*.345-diameter/2, diameter, diameter)
        panel = QRectF(w*.06, h*.50, w*.88, h*.39)
        title_box, artist_box = (QRectF(w*.08, h*.045, w*.84, h*.065),
                                 QRectF(w*.12, h*.115, w*.76, h*.045))
        room = h*.06
    if options['title'].strip():
        title_box, artist_box = title_boxes(ctx, title_box, artist_box, room)
    draw_fitted(p, title_box, options['title'], options['font'], title_pixels(ctx, 45*sc),
                ctx.ink, True, minimum=TITLE_FLOOR)
    if options['artist']:
        draw_fitted(p, artist_box, options['artist'], options['font'], 20*sc, artist_colour)
    path = QPainterPath(); path.addEllipse(art)
    p.save(); p.setClipPath(path)
    if ctx.picture is not None:
        cover = ctx.picture.scaled(int(diameter), int(diameter),
                                   Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawImage(int(art.center().x()-cover.width()/2), int(art.center().y()-cover.height()/2), cover)
    else:
        # No artwork yet: a vinyl record reads as "music" without claiming a photo.
        _draw_record(ctx, art, (ctx.time or 0)*48 % 360)
    p.restore()
    p.setPen(QPen(QColor(255, 255, 255, 120), max(1., 2*sc))); p.setBrush(Qt.NoBrush); p.drawEllipse(art)
    panel_fill = QColor(255, 255, 255, 176) if ctx.light else QColor(5, 7, 12, 150)
    p.setPen(Qt.NoPen); p.setBrush(panel_fill); p.drawRoundedRect(panel, 18*sc, 18*sc)
    p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(0, 0, 0, 26) if ctx.light else QColor(255, 255, 255, 26),
                                          max(1., 1.5*sc)))
    p.drawRoundedRect(panel, 18*sc, 18*sc)
    previous, nxt = ctx.adjacent or ('', '')
    text = ctx.text
    waiting = False
    if not text and ctx.upcoming:
        # Instrumental gap: keep the next line on screen, dim and unsung.
        text, waiting, nxt = ctx.upcoming, True, ''
    if not text:
        previous, nxt = '', nxt
    if '\n' in text and not nxt:
        parts = text.split('\n', 1); text, nxt = parts[0], parts[1]
    fill = 0.0 if waiting else frame_fill(ctx.progress, ctx.words, ctx.time)
    shares = ((0.0, .28), (.28, .44), (.72, .28))
    row_height = panel.height()*shares[1][1]
    # One row lower until the slide settles; the first line simply appears.
    slide = 0.0 if not previous else (1.0-scroll_amount(ctx.scroll))*row_height
    # One opacity group for the lyric block: a line fades in and out as a whole.
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        p.setClipRect(panel)
        p.translate(0, slide)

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
                              max(2., 3*sc), channel.height()+max(2., 4*sc)), QColor(ctx.ink))
        for i, line in enumerate((previous, nxt)):
            if line:
                area = row_rect(0 if i == 0 else 2)
                region = QRectF(area.x()+area.width()*.04, area.y(), area.width()*.92, area.height())
                size = options['font_size']*sc*LYRIC_ADJACENT_RATIO
                # A neighbour is a preview: shorten it rather than fail the whole frame.
                for limit in (len(line), 90, 60, 40):
                    try:
                        draw_fitted(p, region, line if limit == len(line) else line[:limit].rstrip()+'…',
                                    options['font'], size, adjacent_colour, False)
                        break
                    except ValueError:
                        continue
        if text:
            region = QRectF(band.x()+band.width()*.02, band.top()+band.height()*.06,
                            band.width()*.96, band.height()*.76)
            current = QColor(adjacent_colour) if waiting else QColor(current_colour)
            base = QColor(adjacent_colour) if waiting else QColor(current_colour)
            if not waiting:
                base.setAlpha(LYRIC_BASE_ALPHA)
            draw_karaoke(p, region, text, options['font'], options['font_size']*sc,
                         current, base, fill, True, 2)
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
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*scale, h*.05)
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
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*scale, h*.05)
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
    _draw_header(ctx, title_box, artist_box, align, 30*scale, h*.05)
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
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*ctx.scale, h*.05)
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
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 48*scale, h*.10)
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
    room = h*.05
    if w > h:
        art = QRectF(w*.07, h*.20, w*.34, h*.60)
        title_box = QRectF(w*.47, h*.16, w*.46, h*.13)
        artist_box = QRectF(w*.47, h*.30, w*.46, h*.07)
        box = QRectF(w*.47, h*.43, w*.46, h*.36)
        room = h*.10
    else:
        art = QRectF(w*.24, h*.08, w*.52, h*.29)
        title_box = QRectF(margin, h*.40, w-2*margin, h*.09)
        artist_box = QRectF(margin, h*.50, w-2*margin, h*.05)
        box = QRectF(margin, h*.60, w-2*margin, h*.26)
    _draw_album_art(ctx, art, (.80, .62, .44, .15))
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 30*scale, room)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    _draw_footer(ctx, margin)


register_renderer('split', _render_split)


# ---------------------------------------------------------------- 노래방
def _render_karaoke(ctx):
    """Traditional 노래방: huge outlined letters filled by the song itself."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin, title_box, artist_box, _box = _standard_boxes(ctx)
    # A soft spotlight behind the letters keeps them readable on a photo.
    glow = QRadialGradient(QPointF(w*.5, h*.5), max(w, h)*.55)
    tint = QColor(ctx.accent); tint.setAlpha(46)
    glow.setColorAt(0, tint)
    fade = QColor(ctx.accent); fade.setAlpha(0)
    glow.setColorAt(1, fade)
    p.fillRect(QRectF(0, 0, w, h), glow)
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 26*scale, h*.02)
    box = QRectF(margin, h*.27, w-2*margin, h*.42)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        fill, base, outline = _karaoke_colours(ctx)
        draw_karaoke_outlined(p, box, ctx.text, ctx.options['font'],
                              min(100, int(ctx.options['font_size']*1.45))*scale,
                              fill, base, ctx.fill, outline, max(2., 4.5*scale), None, 0, True, 2)
    finally:
        p.restore()
    # Bottom machine bar: track, fill and the sung percentage in dots.
    bar = QRectF(margin, h*.82, w-2*margin, max(6., 11*scale))
    _draw_progress_bar(ctx, bar)
    p.setPen(Qt.NoPen)
    for index in range(5):
        dot = QColor(ctx.ink); dot.setAlpha(90)
        p.setBrush(dot)
        p.drawEllipse(QPointF(w*.5 + (index-2)*w*.035, h*.90), max(1.5, 2.4*scale), max(1.5, 2.4*scale))


register_renderer('karaoke', _render_karaoke)


def _render_dualline(ctx):
    """Current line sung larger, the next line previewed underneath."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.09
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, QRectF(margin, h*.075, w-2*margin, h*.09),
                 QRectF(margin, h*.17, w-2*margin, h*.045), Qt.AlignCenter, 26*scale, h*.02)
    previous, nxt = ctx.adjacent or ('', '')
    holder = QColor(ctx.ink); holder.setAlpha(120)
    if previous:
        draw_fitted(p, QRectF(margin, h*.245, w-2*margin, h*.07), previous,
                    ctx.options['font'], ctx.options['font_size']*scale*.6, holder, False, Qt.AlignCenter)
    current = QRectF(margin, h*.33, w-2*margin, h*.33)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        fill, base, outline = _karaoke_colours(ctx)
        draw_karaoke_outlined(p, current, ctx.text, ctx.options['font'],
                              min(100, int(ctx.options['font_size']*1.25))*scale,
                              fill, base, ctx.fill, outline, max(2., 3.5*scale), None, 0, True, 2)
    finally:
        p.restore()
    if nxt:
        preview = QColor(ctx.accent); preview.setAlpha(190)
        draw_fitted(p, QRectF(margin, h*.69, w-2*margin, h*.09), '♪ ' + nxt,
                    ctx.options['font'], ctx.options['font_size']*scale*.62, preview, False, Qt.AlignCenter)
    _draw_progress_bar(ctx, QRectF(margin, h*.845, w-2*margin, max(5., 8*scale)))


register_renderer('dualline', _render_dualline)


def _render_glow(ctx):
    """Neon glow around the letters, filled as the line is sung."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.08
    halo = QRadialGradient(QPointF(w*.5, h*.52), max(w, h)*.6)
    inner = QColor(ctx.accent); inner.setAlpha(56)
    halo.setColorAt(0, inner)
    outer = QColor(ctx.accent); outer.setAlpha(0)
    halo.setColorAt(1, outer)
    p.fillRect(QRectF(0, 0, w, h), halo)
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, QRectF(margin, h*.10, w-2*margin, h*.09),
                 QRectF(margin, h*.20, w-2*margin, h*.05), Qt.AlignCenter, 28*scale,
                 h*.06, 18*scale)
    box = QRectF(margin, h*.32, w-2*margin, h*.36)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        fill, base, outline = _karaoke_colours(ctx)
        draw_karaoke_outlined(p, box, ctx.text, ctx.options['font'],
                              min(100, int(ctx.options['font_size']*1.2))*scale,
                              fill, base, ctx.fill, outline, max(1.5, 2.5*scale),
                              QColor(ctx.accent), max(8., 16*scale), True, 2)
    finally:
        p.restore()
    _draw_progress_bar(ctx, QRectF(margin, h*.82, w-2*margin, max(5., 8*scale)))
    p.fillRect(QRectF(margin, h*.92, w-2*margin, max(1, scale)), QColor(ctx.accent))


register_renderer('glow', _render_glow)


# ---------------------------------------------------------------- 파형 · 플레이어
def _render_spectrum(ctx):
    """Wide mirrored spectrum under the line, drawn from the real audio."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.07
    _draw_header(ctx, QRectF(margin, h*.09, w*.62, h*.09), QRectF(margin, h*.18, w*.62, h*.05),
                 Qt.AlignLeft | Qt.AlignVCenter, 36*scale, h*.02, 19*scale)
    box = QRectF(margin, h*.27, w-2*margin, h*.28)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    values = bar_values(ctx.spectrum, ctx.time, 64)
    draw_bars(p, QRectF(margin, h*.58, w-2*margin, h*.26), ctx.accent, values,
              ctx.progress, 64, .26, True, 240)
    _draw_progress_bar(ctx, QRectF(margin, h*.90, w-2*margin, max(4., 6*scale)))


register_renderer('spectrum', _render_spectrum)


def _draw_record(ctx, art, angle):
    """A vinyl record with grooves, a lit edge and a coloured label."""
    p, sc = ctx.painter, ctx.scale
    accent = QColor(ctx.accent)
    p.save()
    p.setPen(Qt.NoPen)
    shade = QRadialGradient(art.center(), art.width()/2)
    shade.setColorAt(0, QColor(24, 24, 28))
    shade.setColorAt(.72, QColor(13, 13, 16))
    shade.setColorAt(1, QColor(34, 34, 38))
    p.setBrush(shade); p.drawEllipse(art)
    p.setBrush(Qt.NoBrush)
    for fraction in (.96, .88, .80, .72, .64, .56):
        p.setPen(QPen(QColor(255, 255, 255, 26), max(1., .9*sc)))
        p.drawEllipse(art.center(), art.width()*fraction/2, art.width()*fraction/2)
    # Rotating sheen so the record reads as spinning.
    p.setPen(QPen(QColor(255, 255, 255, 44), max(2., 3*sc)))
    p.drawArc(art, int(angle*16), int(54*16))
    p.setPen(QPen(QColor(255, 255, 255, 22), max(1., 1.6*sc)))
    p.drawArc(art, int((angle+180)*16), int(40*16))
    # Label and spindle.
    label = QRectF(0, 0, art.width()*.34, art.width()*.34)
    label.moveCenter(art.center())
    p.setPen(Qt.NoPen); p.setBrush(accent); p.drawEllipse(label)
    p.setBrush(QColor(10, 10, 12)); p.drawEllipse(art.center(), art.width()*.022, art.width()*.022)
    p.restore()


def _render_vinyl(ctx):
    """A spinning LP with the lyric beside it (below it in portrait)."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    angle = (ctx.time or 0)*48 % 360
    margin = w*.07
    room = h*.05
    if w >= h:
        side = min(h*.60, w*.34)
        art = QRectF(w*.09, h*.5-side/2, side, side)
        title_box = QRectF(w*.50, h*.16, w*.44, h*.10)
        artist_box = QRectF(w*.50, h*.27, w*.44, h*.05)
        box = QRectF(w*.50, h*.38, w*.44, h*.30)
        strip = QRectF(w*.50, h*.72, w*.44, h*.07)
    else:
        side = min(w*.62, h*.26)
        art = QRectF(w*.5-side/2, h*.14, side, side)
        title_box = QRectF(margin, h*.44, w-2*margin, h*.08)
        artist_box = QRectF(margin, h*.53, w-2*margin, h*.045)
        box = QRectF(margin, h*.60, w-2*margin, h*.24)
        strip = QRectF(margin, h*.85, w-2*margin, h*.05)
        room = h*.02
    _draw_record(ctx, art, angle)
    _draw_cinematic_bars(ctx)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 34*scale, room)
    _draw_lyric_line(ctx, box, Qt.AlignCenter)
    values = bar_values(ctx.spectrum, ctx.time, 32)
    draw_bars(p, strip, ctx.accent, values, ctx.progress, 32, .36, False, 170)


register_renderer('vinyl', _render_vinyl)


def _draw_cassette(ctx, body, angle):
    """A cassette shell: window, two reels, label strip and screws."""
    p, sc = ctx.painter, ctx.scale
    accent = QColor(ctx.accent)
    p.save()
    p.setPen(QPen(QColor(0, 0, 0, 60), max(1., 2*sc)))
    p.setBrush(QColor(255, 255, 255, 216) if ctx.light else QColor(28, 28, 32, 225))
    p.drawRoundedRect(body, 16*sc, 16*sc)
    p.setPen(QPen(QColor(0, 0, 0, 40), max(1., 1.2*sc))); p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(body.adjusted(body.width()*.03, body.height()*.06,
                                    -body.width()*.03, -body.height()*.06), 10*sc, 10*sc)
    window = QRectF(body.x()+body.width()*.09, body.y()+body.height()*.36,
                    body.width()*.82, body.height()*.40)
    p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0, 46)); p.drawRoundedRect(window, 10*sc, 10*sc)
    radius = min(window.height()*.40, body.width()*.10)
    for index, fraction in enumerate((.28, .72)):
        centre = QPointF(window.x()+window.width()*fraction, window.center().y())
        p.setBrush(QColor(30, 30, 34)); p.drawEllipse(centre, radius, radius)
        p.setBrush(QColor(240, 236, 226)); p.drawEllipse(centre, radius*.72, radius*.72)
        p.setPen(QPen(QColor(120, 112, 100), max(1., 2*sc)))
        for spoke in range(6):
            theta = math.radians(angle + spoke*60)
            p.drawLine(centre, QPointF(centre.x()+math.cos(theta)*radius*.66,
                                       centre.y()+math.sin(theta)*radius*.66))
        p.setPen(Qt.NoPen); p.setBrush(QColor(60, 56, 50)); p.drawEllipse(centre, radius*.18, radius*.18)
    # Label strip along the top of the shell, with the accent rule.
    label = QRectF(body.x()+body.width()*.09, body.y()+body.height()*.10,
                   body.width()*.82, body.height()*.20)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(accent)); p.setOpacity(.34); p.drawRoundedRect(label, 6*sc, 6*sc)
    p.setOpacity(1.0)
    p.setBrush(accent); p.drawRect(QRectF(label.x(), label.y(), label.width()*.30, max(2., 3*sc)))
    for sx, sy in ((.06, .06), (.94, .06), (.06, .94), (.94, .94)):
        p.setBrush(QColor(150, 142, 130))
        p.drawEllipse(QPointF(body.x()+body.width()*sx, body.y()+body.height()*sy), 3*sc, 3*sc)
    p.restore()


def _render_cassette(ctx):
    """A cassette label carries the title; the lyric sits on the tape line."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.08
    angle = (ctx.time or 0)*220 % 360
    room = h*.06
    if w >= h:
        body = QRectF(w*.55, h*.14, w*.38, h*.24)
        title_box = QRectF(margin, h*.16, w*.42, h*.10)
        artist_box = QRectF(margin, h*.27, w*.42, h*.05)
        box = QRectF(margin, h*.40, w-2*margin, h*.34)
        strip_y = h*.79
    else:
        body = QRectF(w*.12, h*.10, w*.76, h*.19)
        title_box = QRectF(margin, h*.33, w-2*margin, h*.08)
        artist_box = QRectF(margin, h*.42, w-2*margin, h*.04)
        box = QRectF(margin, h*.50, w-2*margin, h*.28)
        strip_y = h*.81
        room = h*.03
    _draw_cassette(ctx, body, angle)
    _draw_header(ctx, title_box, artist_box, Qt.AlignLeft | Qt.AlignVCenter, 34*scale, room)
    _draw_lyric_line(ctx, box, Qt.AlignLeft | Qt.AlignVCenter)
    values = bar_values(ctx.spectrum, ctx.time, 40)
    draw_bars(p, QRectF(margin, strip_y, w-2*margin, h*.06), ctx.accent, values,
              ctx.progress, 40, .34, False, 190)
    _draw_progress_bar(ctx, QRectF(margin, h*.90, w-2*margin, max(4., 6*scale)))


register_renderer('cassette', _render_cassette)


def _render_rings(ctx):
    """Concentric rings that push out with the music, lyric in the middle."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    centre = QPointF(w*.5, h*.50)
    span = min(w, h)
    level = 0.0
    try:
        values = bar_values(ctx.spectrum, ctx.time, 12)
        if values:
            level = sum(values)/len(values)
    except Exception:
        level = 0.0
    p.save()
    p.setBrush(Qt.NoBrush)
    for index in range(6):
        radius = span*(.18 + index*.075) + span*.035*level*math.sin((ctx.time or 0)*1.6 + index)
        shade = QColor(ctx.accent); shade.setAlpha(max(8, 70 - index*10))
        p.setPen(QPen(shade, max(1., (3.2-index*.35)*scale)))
        p.drawEllipse(centre, radius, radius)
    p.restore()
    margin = w*.08
    _draw_header(ctx, QRectF(margin, h*.10, w-2*margin, h*.09),
                 QRectF(margin, h*.20, w-2*margin, h*.05), Qt.AlignCenter, 30*scale,
                 h*.07, 18*scale)
    _draw_lyric_line(ctx, QRectF(margin, h*.33, w-2*margin, h*.34), Qt.AlignCenter)
    _draw_progress_bar(ctx, QRectF(margin, h*.84, w-2*margin, max(4., 6*scale)))


register_renderer('rings', _render_rings)


# ---------------------------------------------------------------- 타이포
def _render_focus(ctx):
    """One huge line, the sung part in accent, on a quiet poster field."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    # A soft scrim only behind the words, so a photo stays visible everywhere
    # else while the lyric keeps its contrast.
    scrim = QLinearGradient(0, h*.22, 0, h*.82)
    clear = QColor(255, 255, 255, 0) if ctx.light else QColor(0, 0, 0, 0)
    solid = QColor(255, 255, 255, 105) if ctx.light else QColor(0, 0, 0, 105)
    scrim.setColorAt(0, clear); scrim.setColorAt(.35, solid)
    scrim.setColorAt(.65, solid); scrim.setColorAt(1, clear)
    p.fillRect(QRectF(0, h*.22, w, h*.60), scrim)
    margin = w*.08
    p.fillRect(QRectF(margin, h*.10, w*.14, max(3., 4*scale)), QColor(ctx.accent))
    _draw_header(ctx, QRectF(margin, h*.15, w-2*margin, h*.07),
                 QRectF(margin, h*.23, w-2*margin, h*.04), Qt.AlignLeft | Qt.AlignVCenter,
                 24*scale, h*.04, 16*scale)
    box = QRectF(margin, h*.32, w-2*margin, h*.40)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        base = QColor(ctx.ink); base.setAlpha(70 if ctx.light else 150)
        draw_karaoke(p, box, ctx.text, ctx.options['font'],
                     min(100, int(ctx.options['font_size']*1.7))*scale,
                     QColor(ctx.accent), base, ctx.fill, True, 2)
    finally:
        p.restore()
    _draw_progress_bar(ctx, QRectF(margin, h*.80, w*.36, max(4., 7*scale)))
    p.fillRect(QRectF(margin, h*.92, w-2*margin, max(1, scale)), QColor(ctx.accent))


register_renderer('focus', _render_focus)
