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
  letter colour itself; no template draws a separate progress bar.

Everything here is standard-library plus Qt. No model, no paid API.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (QImage, QPainter, QBrush, QColor, QFont, QFontMetricsF,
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
    # Index of the lyric row on screen (0 = the first line of the song). A real
    # karaoke screen needs it to alternate its two rows; every other renderer
    # ignores it, and a still frame drawn without it reads as the first line.
    line_index: int = 0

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


def _draw_footer(ctx, margin):
    """Real-band bars and the accent rule under the lyric block.

    No progress bar: the sung share of the line is shown by the lyric letters
    themselves, never by a filling track along the bottom of the frame.
    """
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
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
            # No progress bar under the line, so the lyric sits centred in the band.
            region = QRectF(band.x()+band.width()*.02, band.top()+band.height()*.10,
                            band.width()*.96, band.height()*.80)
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


register_renderer('spectrum', _render_spectrum)


# ---------------------------------------------------------------- spinning record
# The two record templates (LP 턴테이블 `vinylspin`, 고급 LP `lpplayer`) turn at
# this one speed so they feel like the same turntable. A real 33⅓ LP turns every
# 5.5 seconds, which reads as a blur next to a lyric; one turn per 20 seconds
# keeps the album label legible while it clearly moves. `바이닐`(`vinyl`) is a
# photo panel with no disc, so it has nothing to turn.
SPIN_DEGREES_PER_SECOND = 18.0

# The label photo is scaled once per project and size, like the glass blur.
LABEL_COVER_KEEP = 3
_LABEL_COVER_CACHE = {}
_LABEL_COVER_ORDER = []


def disc_angle(ctx):
    """The record's rotation in degrees at `ctx.time` (seconds into the song).

    A missing, non-numeric, infinite or negative moment is the start of the
    song, so the frame still draws at angle 0 instead of failing: a still
    preview, an un-timed draft and a first frame all land here.
    """
    moment = ctx.time
    if moment is None:
        return 0.0
    try:
        value = float(moment)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value) or value <= 0.0:
        return 0.0
    return (value*SPIN_DEGREES_PER_SECOND) % 360.0


def label_cover(picture, size):
    """The album photo scaled to cover a `size` px circular label, cached.

    Scaling the full-size photo inside every frame would cost 30 scales a
    second during an export, so the copy is stored against the QImage's own
    cache key and the label size — the same trick as the glass player's blur.
    `KeepAspectRatioByExpanding` guarantees the square (or portrait/landscape)
    result contains the label circle at any rotation, so a turned label never
    shows a corner of empty disc.
    """
    size = max(1, int(round(size)))
    key = (picture.cacheKey(), picture.width(), picture.height(), size)
    cached = _LABEL_COVER_CACHE.get(key)
    if cached is not None:
        return cached
    cover = picture.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    _LABEL_COVER_CACHE[key] = cover
    _LABEL_COVER_ORDER.append(key)
    while len(_LABEL_COVER_ORDER) > LABEL_COVER_KEEP:
        _LABEL_COVER_CACHE.pop(_LABEL_COVER_ORDER.pop(0), None)
    return cover


def clear_label_cache():
    """Drop the cached label photos (project closed, or a test)."""
    _LABEL_COVER_CACHE.clear()
    del _LABEL_COVER_ORDER[:]


def _draw_record(ctx, art, angle):
    """A vinyl record with grooves, a lit edge and a label that turns with it.

    `angle` is the disc's rotation in degrees: the glint along the grooves and
    the centre label (the album photo, or the accent colour without one) turn,
    while the record's own body and edge highlight stay where they are.
    """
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
    # Rotating sheen so the record reads as spinning. Qt measures arcs
    # counter-clockwise, so the angle is negated to turn clockwise like a
    # turntable platter.
    p.setPen(QPen(QColor(255, 255, 255, 44), max(2., 3*sc)))
    p.drawArc(art, int(-angle*16), int(54*16))
    p.setPen(QPen(QColor(255, 255, 255, 22), max(1., 1.6*sc)))
    p.drawArc(art, int(-(angle+180)*16), int(40*16))
    # Label: the album photo clipped into the circle and turned with the disc,
    # or the accent colour when the project has no picture. The spindle hole
    # stays put on top of it.
    label = QRectF(0, 0, art.width()*.34, art.width()*.34)
    label.moveCenter(art.center())
    p.setPen(Qt.NoPen)
    # The label is glued to the vinyl, so both of its versions turn with it.
    p.save()
    p.translate(art.center()); p.rotate(angle); p.translate(-art.center())
    if ctx.picture is not None:
        p.save()
        label_path = QPainterPath(); label_path.addEllipse(label)
        p.setClipPath(label_path)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        cover = label_cover(ctx.picture, label.width())
        p.drawImage(QPointF(label.center().x()-cover.width()/2,
                            label.center().y()-cover.height()/2), cover)
        p.restore()
    else:
        p.setBrush(accent); p.drawEllipse(label)
        # A flat colour would look still while the disc turned, so the plain
        # label gets one printed mark that shows the rotation.
        p.setPen(QPen(mix_colours(ctx.accent, '#ffffff', .55), max(1., 1.6*sc)))
        p.drawLine(QPointF(art.center().x(), art.center().y()-label.width()*.16),
                   QPointF(art.center().x(), art.center().y()-label.width()*.40))
    p.restore()
    p.setBrush(QColor(10, 10, 12)); p.drawEllipse(art.center(), art.width()*.022, art.width()*.022)
    p.restore()


def _render_vinyl(ctx):
    """A spinning LP with the lyric beside it (below it in portrait)."""
    p, w, h, scale = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    angle = disc_angle(ctx)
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
    p.fillRect(QRectF(margin, h*.92, w-2*margin, max(1, scale)), QColor(ctx.accent))


register_renderer('focus', _render_focus)


# ---------------------------------------------------------------- v0.11 helpers
# The templates below are new in v0.11 and share a small set of helpers that the
# older layouts did not need: single-line text laid out to one side, an elided
# fallback for a very long lyric, and one cached blur for a frosted glass card.

def fit_single_line(family, text, rect, size, bold=True, floor=10):
    """Largest pixel size at or below `size` that holds `text` on one line.

    Returns (font, metrics, line). When even the smallest size cannot hold the
    text, the line is shortened with '…' instead of raising: a long Korean,
    Japanese or English lyric must never fail a frame, it only shortens.
    """
    text = ' '.join(str(text or '').split())
    floor = max(6, int(floor))
    width, height = max(1.0, rect.width()), max(1.0, rect.height())
    for pixels in range(max(1, int(size)), floor-1, -1):
        font = QFont(family); font.setPixelSize(pixels); font.setBold(bold)
        metrics = QFontMetricsF(font)
        if metrics.horizontalAdvance(text) <= width and metrics.height() <= height:
            return font, metrics, text
    font = QFont(family); font.setPixelSize(floor); font.setBold(bold)
    metrics = QFontMetricsF(font)
    return font, metrics, metrics.elidedText(text, Qt.ElideRight, int(width))


def line_left(rect, metrics, line, align='left'):
    """Left edge of a single line inside `rect` for 'left' / 'center' / 'right'."""
    width = metrics.horizontalAdvance(line)
    if align == 'right':
        return rect.right()-width
    if align == 'center':
        return rect.center().x()-width/2
    return rect.left()


def draw_plain_line(p, rect, text, family, size, colour, align='left', bold=False, floor=10):
    """One line of plain text, laid out to `align`, elided when it is too long.

    `floor` is the smallest size still tried: a long preview line is shortened
    with '…' at that size instead of shrinking to something unreadable.
    """
    if not text or not str(text).strip():
        return
    font, metrics, line = fit_single_line(family, text, rect, size, bold, floor)
    left = line_left(rect, metrics, line, align)
    baseline = rect.center().y() + (metrics.ascent()-metrics.descent())/2
    p.setFont(font)
    shade = QColor(colour)
    p.setPen(shade)
    p.drawText(QPointF(left, baseline), line)


def draw_text_safe(p, rect, text, family, size, colour, bold=True, alignment=Qt.AlignCenter,
                   max_lines=2):
    """`draw_fitted`, but an over-long lyric is shortened instead of failing."""
    try:
        draw_fitted(p, rect, text, family, size, colour, bold, alignment)
    except ValueError:
        align = 'center'
        if alignment & Qt.AlignLeft:
            align = 'left'
        elif alignment & Qt.AlignRight:
            align = 'right'
        draw_plain_line(p, rect, text, family, size, colour, align, bold)


def draw_sung_line(p, rect, text, family, size, fill, base, fraction, align='left',
                   outline=None, outline_width=0.0, glow=None, glow_width=0.0, bold=True, floor=10):
    """One karaoke line, aligned inside `rect`, filled left to right by `fraction`.

    A real karaoke screen pins its two rows to opposite sides, so the fill has to
    start wherever the line starts instead of always in the middle of the frame.
    The unsung part stays in `base` behind a thick `outline`, which keeps it
    readable on any background photo.
    """
    if not text or not str(text).strip():
        return None
    font, metrics, line = fit_single_line(family, text, rect, size, bold, floor)
    width = metrics.horizontalAdvance(line)
    left = line_left(rect, metrics, line, align)
    baseline = rect.center().y() + (metrics.ascent()-metrics.descent())/2
    p.save()
    try:
        path = QPainterPath(); path.addText(QPointF(left, baseline), font, line)
        p.setBrush(Qt.NoBrush)
        if glow is not None and glow_width > 0:
            for factor, alpha in ((1.0, 16), (.68, 26), (.42, 40), (.22, 58)):
                shade = QColor(glow); shade.setAlpha(alpha)
                p.setPen(QPen(shade, glow_width*factor, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(path)
        if outline is not None and outline_width > 0:
            p.setPen(QPen(QColor(outline), outline_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        p.setPen(Qt.NoPen); p.setBrush(QColor(base)); p.drawPath(path)
        share = max(0.0, min(1.0, float(fraction)))
        if share > 0:
            count = min(len(line), share*len(line))
            whole = int(count)
            reach = metrics.horizontalAdvance(line[:whole])
            if whole < len(line) and count > whole:
                reach += (count-whole)*metrics.horizontalAdvance(line[whole])
            pad = outline_width + glow_width*.4 + 4
            p.save()
            p.setClipRect(QRectF(left-pad, baseline-metrics.ascent()-pad,
                                 reach+pad, metrics.height()+pad*2))
            p.setPen(Qt.NoPen); p.setBrush(QColor(fill)); p.drawPath(path)
            p.restore()
    finally:
        p.restore()
    return left, width


def draw_karaoke_safe(p, rect, text, family, size, fill, base, fraction, bold=True, max_lines=2):
    """`draw_karaoke`, falling back to one elided line when the box is too small."""
    if fit_lyric(family, str(text or '').replace('\n', ' '), rect, size, bold, max_lines) is None:
        return draw_sung_line(p, rect, text, family, size*.7, fill, base, fraction, 'center',
                              None, 0, None, 0, bold, max(12, int(size*.55)))
    return draw_karaoke(p, rect, text, family, size, fill, base, fraction, bold, max_lines)


def draw_karaoke_row(p, rect, text, family, size, fill, base, fraction, align='left',
                     outline=None, outline_width=0.0, bold=True):
    """One fixed-height karaoke row: readable line, two wrapped lines, or an elide.

    A real karaoke screen keeps two rows at a fixed height, so one very long lyric
    is first wrapped onto a second line inside its own row and only then shortened
    with '…'. Either way the letters stay readable instead of collapsing to a few
    pixels, and the frame never fails.
    """
    flat = ' '.join(str(text or '').split())
    if not flat:
        return None
    font, metrics, _line = fit_single_line(family, flat, rect, size, bold, 10)
    if metrics.horizontalAdvance(flat) <= rect.width() and metrics.height() <= rect.height() \
            and font.pixelSize() >= size*.72:
        return draw_sung_line(p, rect, flat, family, size, fill, base, fraction, align,
                              outline, outline_width, None, 0, bold)
    if fit_lyric(family, flat, rect, size*.86, bold, 2) is not None:
        # Two lines are centred in the row, so a wrapped row still looks deliberate.
        return draw_karaoke_outlined(p, rect, flat, family, size*.86, fill, base, fraction,
                                     outline, outline_width, None, 0, bold, 2)
    return draw_sung_line(p, rect, flat, family, size*.72, fill, base, fraction, align,
                          outline, outline_width, None, 0, bold, max(12, int(size*.6)))


# ---------------------------------------------------------------- glass blur cache
GLASS_BLUR_FACTOR = 24      # the photo is shrunk this many times before it is stretched back
GLASS_BLUR_KEEP = 3         # blurs kept in memory: one project, never an unbounded cache
_GLASS_BLUR_CACHE = {}
_GLASS_BLUR_ORDER = []


def blurred_picture(picture, width, height):
    """A soft, out-of-focus copy of the background photo, cached per image and size.

    Blurring inside every frame would be far too slow at 30fps, so the result is
    stored against the QImage's own cache key plus the frame size: a song blurs
    its photo once and reuses that image for all of its frames. `renderers`
    keeps the last few so switching size or project does not grow the memory.
    """
    key = (picture.cacheKey(), picture.width(), picture.height(), int(width), int(height))
    cached = _GLASS_BLUR_CACHE.get(key)
    if cached is not None:
        return cached
    small_width = max(8, int(width)//GLASS_BLUR_FACTOR)
    small_height = max(8, int(height)//GLASS_BLUR_FACTOR)
    small = picture.scaled(small_width, small_height, Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation)
    if small.width() > small_width or small.height() > small_height:
        small = small.copy(int((small.width()-small_width)/2), int((small.height()-small_height)/2),
                           small_width, small_height)
    blurred = small.scaled(int(width), int(height), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    _GLASS_BLUR_CACHE[key] = blurred
    _GLASS_BLUR_ORDER.append(key)
    while len(_GLASS_BLUR_ORDER) > GLASS_BLUR_KEEP:
        _GLASS_BLUR_CACHE.pop(_GLASS_BLUR_ORDER.pop(0), None)
    return blurred


def clear_blur_cache():
    """Drop the cached blurs (used by the tests and when a project is closed)."""
    _GLASS_BLUR_CACHE.clear()
    del _GLASS_BLUR_ORDER[:]
    # The record label copies are cached for the same reason and are dropped
    # with the blurs, so closing a project frees the photo either way.
    clear_label_cache()


# ---------------------------------------------------------------- 실전 노래방
def _render_realkaraoke(ctx):
    """실전 노래방: two rows fixed at the bottom, alternating like TJ / 금영.

    The row being sung is the upper (left aligned) one on an even lyric index and
    the lower (right aligned) one on an odd index; the other row already shows the
    next line, waiting and unsung. During an instrumental gap the coming line
    waits in the row it will be sung in, so nothing blanks out.
    """
    p, w, h, sc = ctx.painter, ctx.w, ctx.h, ctx.scale
    _draw_plate(ctx)
    margin = w*.055
    if w >= h:
        title_box = QRectF(margin, h*.055, w*.62, h*.075)
        artist_box = QRectF(margin, h*.135, w*.62, h*.042)
        room, artist_base = h*.02, 16*sc
    else:
        title_box = QRectF(margin, h*.045, w-2*margin, h*.058)
        artist_box = QRectF(margin, h*.108, w-2*margin, h*.034)
        room, artist_base = h*.012, 13*sc
    _draw_header(ctx, title_box, artist_box, Qt.AlignLeft | Qt.AlignVCenter, 24*sc, room, artist_base)
    # A soft shield behind the two rows: thick outlines alone get lost on a photo.
    shield = QLinearGradient(0, h*.58, 0, h)
    if ctx.light:
        edge = QColor(250, 248, 244, 0); solid = QColor(250, 248, 244, 224)
    else:
        edge = QColor(3, 6, 12, 0); solid = QColor(3, 6, 12, 232)
    shield.setColorAt(0, edge)
    shield.setColorAt(.45, QColor(solid.red(), solid.green(), solid.blue(), int(solid.alpha()*.78)))
    shield.setColorAt(1, solid)
    p.fillRect(QRectF(0, h*.58, w, h*.42), shield)
    row_height = h*.112
    upper = QRectF(margin, h*.700, w-2*margin, row_height)
    lower = QRectF(margin, upper.bottom()+h*.014, w-2*margin, row_height)
    even = int(ctx.line_index or 0) % 2 == 0
    current_box, current_align = (upper, 'left') if even else (lower, 'right')
    next_box, next_align = (lower, 'right') if even else (upper, 'left')
    text, waiting = ctx.text, False
    if not str(text or '').strip() and ctx.upcoming:
        # Instrumental gap: the coming line waits where it will be sung.
        text, waiting = ctx.upcoming, True
    _previous, following = ctx.adjacent or ('', '')
    # A portrait frame is narrower, so the same row would hug both edges.
    size = min(100, int(ctx.options['font_size']*1.05))*sc*(1.0 if w >= h else .86)
    fill, base, outline = _karaoke_colours(ctx)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        if str(text or '').strip():
            draw_karaoke_row(p, current_box, text, ctx.options['font'], size, fill, base,
                             0.0 if waiting else ctx.fill, current_align, outline,
                             max(2., 3.2*sc), True)
        if str(following or '').strip():
            preview = QColor(ctx.design['accent'])
            preview.setAlpha(158)
            draw_plain_line(p, next_box, '♪ ' + following, ctx.options['font'], size*.82,
                            preview, next_align, True, max(12, int(size*.55)))
    finally:
        p.restore()


register_renderer('realkaraoke', _render_realkaraoke)


# ---------------------------------------------------------------- 글래스 플레이어
def _render_glassplayer(ctx):
    """A blurred photo under a frosted glass card: Apple Music / Spotify mood.

    The blur is cached per photo and frame size (`blurred_picture`), so the cost
    is paid once for the whole song instead of 30 times a second. Without a photo
    the card sits on the template's own colours, so an audio-only project still
    gets the same composition.
    """
    p, w, h, options, sc = ctx.painter, ctx.w, ctx.h, ctx.options, ctx.scale
    if ctx.picture is not None:
        p.drawImage(0, 0, blurred_picture(ctx.picture, w, h))
        # The blur is already soft, so a little less cover than the slider keeps
        # the photo visible while the card's text stays readable.
        cover = QColor(255, 255, 255) if ctx.light else QColor(6, 9, 14)
        cover.setAlpha(int(dim_alpha(ctx.options)*.72))
        p.fillRect(QRectF(0, 0, w, h), cover)
        if ctx.themed:
            tint = QColor(ctx.design['background'])
            tint.setAlpha(66)
            p.fillRect(QRectF(0, 0, w, h), tint)
    else:
        p.fillRect(QRectF(0, 0, w, h), QColor(ctx.design['background']))
        wash = QLinearGradient(0, 0, w, h)
        wash.setColorAt(0, QColor(ctx.design['gradient']))
        wash.setColorAt(.55, mix_colours(ctx.design['gradient'], ctx.design['background'], .55))
        wash.setColorAt(1, QColor(ctx.design['background']))
        p.fillRect(QRectF(0, 0, w, h), wash)
        # Two soft light pools stand in for a blurred photograph.
        for fx, fy, share in ((.24, .20, .52), (.80, .78, .44)):
            pool = QRadialGradient(QPointF(w*fx, h*fy), min(w, h)*share)
            inner = QColor(ctx.accent); inner.setAlpha(52)
            pool.setColorAt(0, inner)
            outer = QColor(ctx.accent); outer.setAlpha(0)
            pool.setColorAt(1, outer)
            p.fillRect(QRectF(0, 0, w, h), pool)
    if w >= h:
        card = QRectF(w*.085, h*.10, w*.83, h*.80)
        side = min(card.height()*.40, card.width()*.19)
        art = QRectF(card.left()+card.width()*.05, card.top()+card.height()*.10, side, side)
        info_left = art.right()+card.width()*.045
        info_width = card.right()-card.width()*.05-info_left
        title_box = QRectF(info_left, card.top()+card.height()*.11, info_width, card.height()*.16)
        artist_box = QRectF(info_left, title_box.bottom()+card.height()*.012, info_width, card.height()*.085)
        rows_top = max(art.bottom(), artist_box.bottom())+card.height()*.06
    else:
        card = QRectF(w*.06, h*.20, w*.88, h*.64)
        side = min(card.width()*.30, card.height()*.34)
        art = QRectF(card.center().x()-side/2, card.top()+card.height()*.075, side, side)
        title_box = QRectF(card.left()+card.width()*.07, art.bottom()+card.height()*.028,
                           card.width()*.86, card.height()*.085)
        artist_box = QRectF(card.left()+card.width()*.07, title_box.bottom()+card.height()*.008,
                            card.width()*.86, card.height()*.052)
        rows_top = artist_box.bottom()+card.height()*.038
    rows = QRectF(card.left()+card.width()*.055, rows_top, card.width()*.89,
                  max(h*.12, card.bottom()-card.height()*.075-rows_top))
    # The glass itself: a shadow, a translucent pane, a bright edge.
    p.setPen(Qt.NoPen)
    shadow = QColor(0, 0, 0, 96)
    p.setBrush(shadow)
    p.drawRoundedRect(card.adjusted(-2*sc, 7*sc, 2*sc, 9*sc), 34*sc, 34*sc)
    p.setBrush(QColor(255, 255, 255, 44) if not ctx.light else QColor(255, 255, 255, 176))
    p.drawRoundedRect(card, 32*sc, 32*sc)
    path = QPainterPath(); path.addRoundedRect(card, 32*sc, 32*sc)
    p.save()
    p.setClipPath(path)
    sheen = QLinearGradient(card.topLeft(), card.bottomRight())
    sheen.setColorAt(0, QColor(255, 255, 255, 74 if not ctx.light else 140))
    sheen.setColorAt(.52, QColor(255, 255, 255, 18 if not ctx.light else 58))
    sheen.setColorAt(1, QColor(255, 255, 255, 10 if not ctx.light else 40))
    p.fillRect(card, sheen)
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 158 if not ctx.light else 214), max(1., 1.2*sc)))
    p.drawRoundedRect(card, 32*sc, 32*sc)
    p.setPen(QPen(QColor(255, 255, 255, 42), max(.8, .8*sc)))
    p.drawRoundedRect(card.adjusted(2*sc, 2*sc, -2*sc, -2*sc), 30*sc, 30*sc)
    # Album art thumbnail.
    art_path = QPainterPath(); art_path.addRoundedRect(art, 16*sc, 16*sc)
    p.save()
    p.setClipPath(art_path)
    if ctx.picture is not None:
        cover_art = ctx.picture.scaled(int(art.width()), int(art.height()),
                                       Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawImage(int(art.center().x()-cover_art.width()/2),
                    int(art.center().y()-cover_art.height()/2), cover_art)
    else:
        tone = QLinearGradient(art.topLeft(), art.bottomRight())
        tone.setColorAt(0, QColor(ctx.design['gradient']))
        tone.setColorAt(1, mix_colours(ctx.design['gradient'], ctx.design['accent'], .30))
        p.fillRect(art, tone)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 70), max(1., 1.1*sc)))
        for fraction in (.74, .52, .30):
            p.drawEllipse(art.center(), art.width()*fraction/2, art.height()*fraction/2)
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 96), max(1., 1*sc)))
    p.drawRoundedRect(art, 16*sc, 16*sc)
    title_ink = QColor(ctx.ink) if ctx.light else QColor('#ffffff')
    header_align = Qt.AlignLeft | Qt.AlignVCenter if w >= h else Qt.AlignHCenter | Qt.AlignVCenter
    artist_align = 'left' if w >= h else 'center'
    if options['title'].strip():
        draw_text_safe(p, title_box, options['title'], options['font'],
                       title_pixels(ctx, 32*sc), title_ink, True, header_align)
    if options['artist'].strip():
        artist_colour = mix_colours(ctx.ink, ctx.design['background'], .34) if ctx.light else QColor('#c6d0dd')
        draw_plain_line(p, artist_box, options['artist'], options['font'], 17*sc,
                        artist_colour, artist_align, False)
    previous, following = ctx.adjacent or ('', '')
    text, next_line, waiting = ctx.text, following, False
    if not str(text or '').strip() and ctx.upcoming:
        text, waiting, next_line = ctx.upcoming, True, ''
    band = QRectF(rows.x(), rows.y()+rows.height()*.30, rows.width(),
                  rows.height()*(.40 if w >= h else .46))
    highlight = QColor(ctx.accent); highlight.setAlpha(56)
    p.setPen(Qt.NoPen); p.setBrush(highlight)
    p.drawRoundedRect(band, 14*sc, 14*sc)
    dim_colour = mix_colours(ctx.ink, ctx.design['background'], .45) if ctx.light else QColor('#9aa4b2')
    if previous:
        draw_plain_line(p, QRectF(rows.x()+rows.width()*.03, rows.y()+rows.height()*.04,
                                  rows.width()*.94, rows.height()*.22),
                        previous, options['font'], options['font_size']*sc*.62, dim_colour, 'center')
    if next_line:
        draw_plain_line(p, QRectF(rows.x()+rows.width()*.03, rows.y()+rows.height()*.75,
                                  rows.width()*.94, rows.height()*.21),
                        next_line, options['font'], options['font_size']*sc*.62, dim_colour, 'center')
    if str(text or '').strip():
        p.save()
        try:
            p.setOpacity(ctx.opacity)
            current = QColor(dim_colour if waiting else (ctx.ink if ctx.light else '#ffffff'))
            base = QColor(current)
            if not waiting:
                # Unsung letters stay clearly dimmer than the sung ones, even on
                # the bright glass band.
                base.setAlpha(132)
            draw_karaoke_safe(p, QRectF(band.x()+band.width()*.03, band.y()+band.height()*.10,
                                        band.width()*.94, band.height()*.80),
                              text, options['font'],
                              options['font_size']*sc*(1.0 if w >= h else .88),
                              current, base, 0.0 if waiting else ctx.fill, True, 2)
        finally:
            p.restore()


register_renderer('glassplayer', _render_glassplayer)


# ---------------------------------------------------------------- 고급 LP 플레이어
def _draw_detailed_record(ctx, disc, angle=0.0):
    """A record with real grooves, a diagonal sheen and a printed centre label.

    `angle` is the disc's rotation in degrees. The grooves are concentric, so
    the surface also carries a few faint radial marks that turn with the disc:
    without them a spinning record looks frozen. The diagonal lamp sheen waits
    over it and the spindle/hole stays on top, exactly like a turntable under a
    lamp, while the centre label (the album photo) turns with the vinyl.
    """
    p, sc = ctx.painter, ctx.scale
    centre, radius = disc.center(), disc.width()/2
    shadow = QRadialGradient(QPointF(centre.x(), centre.y()+radius*.09), radius*1.04)
    shadow.setColorAt(.70, QColor(0, 0, 0, 120))
    shadow.setColorAt(1, QColor(0, 0, 0, 0))
    p.setPen(Qt.NoPen); p.setBrush(shadow)
    p.drawEllipse(centre, radius*1.04, radius*1.04)
    body = QRadialGradient(centre, radius)
    body.setColorAt(0, QColor('#23252c'))
    body.setColorAt(.68, QColor('#0a0b0e'))
    body.setColorAt(.94, QColor('#111318'))
    body.setColorAt(1, QColor('#383b44'))
    p.setBrush(body); p.drawEllipse(disc)
    p.setBrush(Qt.NoBrush)
    for index in range(25):
        fraction = .93 - index*.027
        p.setPen(QPen(QColor(255, 255, 255, 16 if index % 2 else 9), max(.6, .8*sc)))
        p.drawEllipse(centre, radius*fraction, radius*fraction)
        p.setPen(QPen(QColor(0, 0, 0, 34), max(.6, .7*sc)))
        p.drawEllipse(centre, radius*(fraction-.008), radius*(fraction-.008))
    # Faint marks in the groove field that turn with the disc, so the black
    # vinyl itself visibly moves under the stationary sheen.
    p.save()
    surface = QPainterPath(); surface.addEllipse(disc)
    p.setClipPath(surface)
    for offset in (0.0, 122.0, 241.0):
        theta = math.radians(angle+offset)
        p.setPen(QPen(QColor(255, 255, 255, 22), max(.8, 1*sc)))
        p.drawLine(QPointF(centre.x()+math.cos(theta)*radius*.31, centre.y()+math.sin(theta)*radius*.31),
                   QPointF(centre.x()+math.cos(theta)*radius*.925, centre.y()+math.sin(theta)*radius*.925))
    # One brighter nick, so the turn is legible even in a small preview.
    theta = math.radians(angle+63.0)
    p.setPen(QPen(QColor(255, 255, 255, 46), max(1., 1.6*sc)))
    p.drawLine(QPointF(centre.x()+math.cos(theta)*radius*.52, centre.y()+math.sin(theta)*radius*.52),
               QPointF(centre.x()+math.cos(theta)*radius*.87, centre.y()+math.sin(theta)*radius*.87))
    p.restore()
    # Diagonal light waiting across the disc, like a lamp over vinyl. It does
    # not turn: the light stays, the record moves under it.
    p.save()
    clip = QPainterPath(); clip.addEllipse(disc)
    p.setClipPath(clip)
    sheen = QLinearGradient(disc.topLeft(), disc.bottomRight())
    sheen.setColorAt(0, QColor(255, 255, 255, 0))
    sheen.setColorAt(.38, QColor(255, 255, 255, 0))
    sheen.setColorAt(.49, QColor(255, 255, 255, 58))
    sheen.setColorAt(.58, QColor(255, 255, 255, 0))
    sheen.setColorAt(.78, QColor(255, 255, 255, 26))
    sheen.setColorAt(.86, QColor(255, 255, 255, 0))
    p.fillRect(disc, sheen)
    p.restore()
    label = QRectF(0, 0, radius*.64, radius*.64)
    label.moveCenter(centre)
    p.save()
    label_path = QPainterPath(); label_path.addEllipse(label)
    p.setClipPath(label_path)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    # The printed label is glued to the vinyl, so it turns with it.
    p.translate(centre); p.rotate(angle); p.translate(-centre)
    if ctx.picture is not None:
        cover = label_cover(ctx.picture, label.width())
        p.drawImage(QPointF(label.center().x()-cover.width()/2,
                            label.center().y()-cover.height()/2), cover)
    else:
        tone = QRadialGradient(centre, radius*.32)
        tone.setColorAt(0, mix_colours(ctx.accent, '#ffffff', .34))
        tone.setColorAt(1, QColor(ctx.accent))
        p.fillRect(label, tone)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 74), max(1., 1*sc)))
        p.drawEllipse(label.adjusted(label.width()*.24, label.height()*.24,
                                     -label.width()*.24, -label.height()*.24))
        # A plain gradient would look still while the disc turned, so the
        # fallback label gets one printed tick that shows the rotation.
        p.setPen(QPen(QColor(255, 255, 255, 190), max(1., 1.8*sc)))
        p.drawLine(QPointF(centre.x(), centre.y()-label.height()*.22),
                   QPointF(centre.x(), centre.y()-label.height()*.44))
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, 100), max(1., 1.4*sc)))
    p.drawEllipse(label)
    p.setPen(Qt.NoPen); p.setBrush(QColor('#05070a'))
    p.drawEllipse(centre, radius*.036, radius*.036)
    p.setBrush(QColor(206, 212, 220, 225))
    p.drawEllipse(centre, radius*.020, radius*.020)


def _draw_tonearm(ctx, disc):
    """A metal tonearm from the upper right, its needle resting on the record."""
    p, w, h, sc = ctx.painter, ctx.w, ctx.h, ctx.scale
    radius = disc.width()/2
    pivot = QPointF(min(w-disc.width()*.08, disc.right()+w*.035),
                    max(h*.055, disc.top()-h*.035))
    target = QPointF(disc.center().x()-radius*.28, disc.center().y()+radius*.40)
    arm = target-pivot
    length = math.hypot(arm.x(), arm.y()) or 1.0
    ux, uy = arm.x()/length, arm.y()/length
    weight = QPointF(pivot.x()-ux*27*sc, pivot.y()-uy*27*sc)
    metal = QLinearGradient(pivot, target)
    metal.setColorAt(0, QColor('#f0f3f7'))
    metal.setColorAt(.42, QColor('#aab1bb'))
    metal.setColorAt(.72, QColor('#79808b'))
    metal.setColorAt(1, QColor('#ccd2da'))
    # A small base plate makes the pivot read as the arm's mount, not a line end.
    p.setPen(QPen(QColor('#14171c'), max(1., 1.2*sc)))
    p.setBrush(QColor('#23272e'))
    p.drawRoundedRect(QRectF(pivot.x()-16*sc, pivot.y()-11*sc, 32*sc, 22*sc), 5*sc, 5*sc)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, 120), 10*sc, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(pivot, target)
    p.setPen(QPen(QBrush(metal), 6*sc, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(pivot, target)
    p.setPen(QPen(QColor('#1e2229'), max(1., 1.2*sc)))
    p.setBrush(QColor('#3b414a'))
    p.drawEllipse(weight, 11*sc, 11*sc)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#c4cbd4'))
    p.drawEllipse(pivot, 9*sc, 9*sc)
    p.setBrush(QColor('#5c636d'))
    p.drawEllipse(pivot, 4.5*sc, 4.5*sc)
    angle = math.degrees(math.atan2(arm.y(), arm.x()))
    p.save()
    p.translate(target)
    p.rotate(angle+90)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#14171c'))
    p.drawRoundedRect(QRectF(-7*sc, -5*sc, 14*sc, 27*sc), 3*sc, 3*sc)
    p.setBrush(QColor(ctx.accent))
    p.drawRoundedRect(QRectF(-4*sc, 12*sc, 8*sc, 6*sc), 2*sc, 2*sc)
    p.restore()
    p.setBrush(QColor(255, 255, 255, 205))
    p.drawEllipse(QPointF(target.x(), target.y()+21*sc), 1.7*sc, 1.7*sc)


def _render_lpplayer(ctx):
    """A detailed turntable: grooved disc, sheen, spindle and a metal tonearm."""
    p, w, h, options, sc = ctx.painter, ctx.w, ctx.h, ctx.options, ctx.scale
    _draw_plate(ctx)
    margin = w*.07
    glow = QRadialGradient(QPointF(w*.27, h*.52), min(w, h)*.62)
    inner = QColor(ctx.accent); inner.setAlpha(40)
    glow.setColorAt(0, inner)
    outer = QColor(ctx.accent); outer.setAlpha(0)
    glow.setColorAt(1, outer)
    p.fillRect(QRectF(0, 0, w, h), glow)
    room = h*.05
    if w >= h:
        side = min(h*.74, w*.42)
        disc = QRectF(w*.06, h*.5-side/2, side, side)
        title_box = QRectF(w*.53, h*.165, w*.40, h*.115)
        artist_box = QRectF(w*.53, h*.295, w*.40, h*.05)
        box = QRectF(w*.53, h*.385, w*.40, h*.31)
        rule = QRectF(w*.53, h*.365, w*.10, max(1.5, 3*sc))
        # The lyric column gets a soft darkening, so the record stays clean and
        # the words stay readable over a busy photo.
        wash = QLinearGradient(w*.44, 0, w, 0)
        wash.setColorAt(0, QColor(4, 5, 8, 0))
        wash.setColorAt(.55, QColor(4, 5, 8, 96))
        wash.setColorAt(1, QColor(4, 5, 8, 160))
        p.fillRect(QRectF(w*.44, 0, w*.56, h), wash)
    else:
        side = min(w*.86, h*.36)
        disc = QRectF(w*.5-side/2, h*.10, side, side)
        title_box = QRectF(margin, h*.485, w-2*margin, h*.075)
        artist_box = QRectF(margin, h*.565, w-2*margin, h*.04)
        box = QRectF(margin, h*.63, w-2*margin, h*.215)
        rule = QRectF(w*.5-25*sc, h*.612, 50*sc, max(1.5, 3*sc))
        room = h*.02
        wash = QLinearGradient(0, h*.42, 0, h)
        wash.setColorAt(0, QColor(4, 5, 8, 0))
        wash.setColorAt(.45, QColor(4, 5, 8, 104))
        wash.setColorAt(1, QColor(4, 5, 8, 165))
        p.fillRect(QRectF(0, h*.42, w, h*.58), wash)
    _draw_detailed_record(ctx, disc, disc_angle(ctx))
    _draw_tonearm(ctx, disc)
    _draw_cinematic_bars(ctx)
    p.setPen(Qt.NoPen); p.setBrush(QColor(ctx.accent)); p.drawRect(rule)
    _draw_header(ctx, title_box, artist_box, Qt.AlignCenter, 32*sc, room)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        draw_text_safe(p, box, ctx.text, options['font'], options['font_size']*sc,
                       QColor(ctx.ink), True, Qt.AlignCenter)
    finally:
        p.restore()


register_renderer('lpplayer', _render_lpplayer)


# ---------------------------------------------------------------- 보케 키네틱
def _bokeh_seed(index, salt):
    """A repeatable 0..1 value per particle, so a frame can be rendered twice."""
    value = math.sin((index+1)*12.9898 + salt*78.233)*43758.5453
    return value-math.floor(value)


def _render_bokeh(ctx):
    """Light particles drifting up and pulsing with the audio, lyric glowing."""
    p, w, h, options, sc = ctx.painter, ctx.w, ctx.h, ctx.options, ctx.scale
    _draw_plate(ctx)
    level = 0.0
    if ctx.spectrum is not None and ctx.time is not None:
        try:
            level = max(0.0, min(1.0, float(ctx.spectrum.level(ctx.time))))
        except Exception:
            level = 0.0
    moment = float(ctx.time or 0.0)
    veil = QColor(255, 255, 255, 36) if ctx.light else QColor(4, 3, 10, 54)
    p.fillRect(QRectF(0, 0, w, h), veil)
    p.save()
    p.setPen(Qt.NoPen)
    span = min(w, h)
    for index in range(42):
        x_seed = _bokeh_seed(index, 1)
        y_seed = _bokeh_seed(index, 2)
        speed = .035 + .085*_bokeh_seed(index, 3)
        # Squaring the seed makes a few big soft discs and many small sparks.
        spread = _bokeh_seed(index, 4)**2
        base_size = (.007 + .062*spread)*span
        phase = _bokeh_seed(index, 5)*2*math.pi
        pulse = .5 + .5*math.sin(moment*1.7 + phase)
        energy = max(pulse*.42, level*(.55 + .45*pulse))
        radius = max(1.4, base_size*(.55 + 1.05*energy))
        x = w*(x_seed + .028*math.sin(moment*.6 + phase))
        y = h*(1.06 - ((y_seed + moment*speed*(1 + level*.9)) % 1.12))
        alpha = int(34 + 150*energy)
        shade = mix_colours(ctx.accent, ctx.ink, .22*_bokeh_seed(index, 6))
        glow = QRadialGradient(QPointF(x, y), radius)
        core = QColor(shade); core.setAlpha(min(252, alpha+78))
        glow.setColorAt(0, core)
        middle = QColor(shade); middle.setAlpha(max(6, alpha//2))
        glow.setColorAt(.55, middle)
        edge = QColor(shade); edge.setAlpha(0)
        glow.setColorAt(1, edge)
        p.setBrush(glow)
        p.drawEllipse(QPointF(x, y), radius, radius)
    p.restore()
    # A gentle scrim only behind the words: the particles stay visible elsewhere.
    scrim = QLinearGradient(0, h*.20, 0, h*.84)
    clear = QColor(255, 255, 255, 0) if ctx.light else QColor(0, 0, 0, 0)
    solid = QColor(255, 255, 255, 112) if ctx.light else QColor(0, 0, 0, 108)
    scrim.setColorAt(0, clear)
    scrim.setColorAt(.34, solid)
    scrim.setColorAt(.66, solid)
    scrim.setColorAt(1, clear)
    p.fillRect(QRectF(0, h*.20, w, h*.64), scrim)
    margin = w*.08
    _draw_header(ctx, QRectF(margin, h*.095, w-2*margin, h*.085),
                 QRectF(margin, h*.195, w-2*margin, h*.045), Qt.AlignCenter, 28*sc, h*.05, 17*sc)
    box = QRectF(margin, h*.345, w-2*margin, h*.33)
    fill = QColor(ctx.accent)
    base = QColor(ctx.ink)
    base.setAlpha(92 if ctx.light else 128)
    size = min(100, int(options['font_size']*1.35))*sc
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        try:
            draw_karaoke_outlined(p, box, ctx.text, options['font'], size, fill, base, ctx.fill,
                                  None, 0, QColor(ctx.accent), max(6., 12*sc), True, 2)
        except ValueError:
            draw_sung_line(p, box, ctx.text, options['font'], size*.8, fill, base, ctx.fill,
                           'center', None, 0, QColor(ctx.accent), max(6., 12*sc), True)
    finally:
        p.restore()


register_renderer('bokeh', _render_bokeh)


# ---------------------------------------------------------------- 먹물 여백
def _render_ink(ctx):
    """Quiet asymmetric whitespace: a thin point line and a small red seal."""
    p, w, h, options, sc = ctx.painter, ctx.w, ctx.h, ctx.options, ctx.scale
    _draw_plate(ctx)
    veil = QColor(ctx.design['background'])
    veil.setAlpha(84 if ctx.light else 76)
    p.fillRect(QRectF(0, 0, w, h), veil)
    # The paper is heavier on the left, where the words are: the right side keeps
    # the photo and the empty space that this template is built around.
    wash = QLinearGradient(0, 0, w*.74, 0)
    heavy = QColor(ctx.design['background'])
    heavy.setAlpha(150 if ctx.light else 132)
    light_edge = QColor(ctx.design['background'])
    light_edge.setAlpha(0)
    wash.setColorAt(0, heavy)
    wash.setColorAt(.62, QColor(heavy.red(), heavy.green(), heavy.blue(), int(heavy.alpha()*.58)))
    wash.setColorAt(1, light_edge)
    p.fillRect(QRectF(0, 0, w, h), wash)
    blot = QRadialGradient(QPointF(w*.86, h*.16), min(w, h)*.58)
    tone = QColor(ctx.ink); tone.setAlpha(22)
    blot.setColorAt(0, tone)
    edge = QColor(ctx.ink); edge.setAlpha(0)
    blot.setColorAt(1, edge)
    p.fillRect(QRectF(0, 0, w, h), blot)
    if w >= h:
        left, block_w, line_x = w*.135, w*.55, w*.755
        title_top, block_top, block_h = h*.205, h*.40, h*.23
        title_base, artist_base, room = 26*sc, 15*sc, h*.03
    else:
        left, block_w, line_x = w*.11, w*.77, w*.885
        title_top, block_top, block_h = h*.265, h*.415, h*.20
        title_base, artist_base, room = 24*sc, 13*sc, h*.02
    accent = QColor(ctx.accent)
    p.setPen(Qt.NoPen); p.setBrush(accent)
    p.fillRect(QRectF(line_x, h*.16, max(1., 1.4*sc), h*.43), accent)
    p.fillRect(QRectF(left, block_top-h*.048, block_w*.22, max(1., 1.4*sc)), accent)
    side = 46*sc
    p.save()
    # The seal sits under the point line, like a signature stamp on a page.
    p.translate(line_x-side/2, h*.16+h*.43+22*sc)
    p.rotate(-3)
    stamp_fill = QColor(ctx.accent); stamp_fill.setAlpha(234)
    p.setPen(Qt.NoPen); p.setBrush(stamp_fill)
    p.drawRoundedRect(QRectF(0, 0, side, side), 3*sc, 3*sc)
    mark = QColor(ctx.design['background']); mark.setAlpha(214)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(mark, max(1., 2*sc), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    inset = side*.23
    p.drawRect(QRectF(inset, inset, side-2*inset, side-2*inset))
    p.drawLine(QPointF(side*.5, side*.20), QPointF(side*.5, side*.80))
    p.drawLine(QPointF(side*.24, side*.5), QPointF(side*.76, side*.5))
    p.restore()
    _draw_header(ctx, QRectF(left, title_top, block_w, h*.095),
                 QRectF(left, title_top+h*.108, block_w, h*.048), Qt.AlignLeft | Qt.AlignVCenter,
                 title_base, room, artist_base)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        draw_text_safe(p, QRectF(left, block_top, block_w, block_h), ctx.text, options['font'],
                       options['font_size']*sc*1.12, QColor(ctx.ink), True,
                       Qt.AlignLeft | Qt.AlignVCenter)
    finally:
        p.restore()


register_renderer('ink', _render_ink)


# ---------------------------------------------------------------- 시네마틱 레터박스
def _render_letterbox(ctx):
    """A 2.35:1 cinematic frame: black bars, mini song info, a quiet subtitle."""
    p, w, h, options, sc = ctx.painter, ctx.w, ctx.h, ctx.options, ctx.scale
    _draw_plate(ctx)
    # 2.35:1 where the frame allows it, capped so a tall frame keeps room for text.
    bar = max(h*.045, min(h*.18, (h-w/2.35)/2))
    top, bottom = QRectF(0, 0, w, bar), QRectF(0, h-bar, w, bar)
    black = QColor('#050608')
    p.fillRect(top, black); p.fillRect(bottom, black)
    content = QRectF(0, bar, w, h-2*bar)
    hairline = QColor(ctx.accent); hairline.setAlpha(90)
    p.setPen(Qt.NoPen); p.setBrush(hairline)
    p.fillRect(QRectF(0, content.top()-max(1., 1*sc), w, max(1., 1*sc)), hairline)
    p.fillRect(QRectF(0, content.bottom(), w, max(1., 1*sc)), hairline)
    info_x = w*.075
    info_y = content.top()+content.height()*.07
    dash = QRectF(info_x, info_y+h*.012, w*.026, max(1.4, 2*sc))
    p.fillRect(dash, QColor(ctx.accent))
    title_box = QRectF(info_x+dash.width()+11*sc, info_y-h*.010, w*.58, h*.052)
    artist_box = QRectF(info_x+dash.width()+11*sc, info_y+h*.042, w*.58, h*.032)
    if options['title'].strip():
        draw_text_safe(p, title_box, options['title'], options['font'],
                       title_pixels(ctx, 24*sc), QColor(ctx.ink), True,
                       Qt.AlignLeft | Qt.AlignVCenter)
    if options['artist'].strip():
        draw_plain_line(p, artist_box, options['artist'], options['font'], 13*sc,
                        QColor(ctx.accent), 'left', False)
    subtitle = QRectF(w*.12, content.bottom()-content.height()*.285, w*.76, content.height()*.20)
    scrim_top = max(content.top(), subtitle.top()-h*.05)
    scrim = QLinearGradient(0, scrim_top, 0, content.bottom())
    scrim.setColorAt(0, QColor(0, 0, 0, 0))
    scrim.setColorAt(1, QColor(0, 0, 0, 168))
    p.fillRect(QRectF(0, scrim_top, w, content.bottom()-scrim_top), scrim)
    p.save()
    try:
        p.setOpacity(ctx.opacity)
        shadow = QColor(0, 0, 0, 165)
        draw_text_safe(p, subtitle.translated(0, 2*sc), ctx.text, options['font'],
                       options['font_size']*sc*.95, shadow, True, Qt.AlignCenter)
        draw_text_safe(p, subtitle, ctx.text, options['font'], options['font_size']*sc*.95,
                       QColor(ctx.ink), True, Qt.AlignCenter)
    finally:
        p.restore()


register_renderer('letterbox', _render_letterbox)
