"""Portable project, lyric and subtitle formats (no third party dependencies)."""
from __future__ import annotations
import difflib
import json
import math
import re
from pathlib import Path


def parse_time(value: str) -> float:
    value = value.strip()
    parts = value.split(':')
    if len(parts) == 2:
        minutes, seconds = parts
        total = int(minutes) * 60 + float(seconds)
    elif len(parts) == 3:
        hours, minutes, seconds = parts
        total = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    else:
        total = float(value)
    if not math.isfinite(total) or total < 0:
        raise ValueError('시간은 0 이상이어야 합니다.')
    return total


def lrc_stamp(t: float) -> str:
    cs = max(0, round(float(t) * 100))
    return f'{cs // 6000:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}'


def srt_stamp(t: float) -> str:
    ms = max(0, round(float(t) * 1000))
    h, rest = divmod(ms, 3600000)
    m, rest = divmod(rest, 60000)
    s, rest = divmod(rest, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{rest:03d}'


def lyric_lines(raw: str) -> list[str]:
    return [line.strip() for line in raw.splitlines() if line.strip()]


def untimed_rows(raw: str) -> list[dict]:
    return [{'start': None, 'end': None, 'text': t, 'status': '미정렬'} for t in lyric_lines(raw)]


def export_lrc(rows: list[dict]) -> str:
    return '\n'.join(f"[{lrc_stamp(r['start'])}]{r['text']}" for r in rows if r.get('start') is not None and r.get('text', '').strip()) + '\n'


def export_srt(rows: list[dict]) -> str:
    timed = [r for r in rows if r.get('start') is not None and r.get('text', '').strip()]
    result = []
    for i, r in enumerate(timed):
        start = max(0.0, float(r['start']))
        next_start = float(timed[i+1]['start']) if i + 1 < len(timed) else start + 3.0
        end = r.get('end')
        end = min(float(end), next_start) if end is not None else next_start
        end = max(start + .001, end)
        result.append(f"{i+1}\n{srt_stamp(start)} --> {srt_stamp(end)}\n{r['text']}\n")
    return '\n'.join(result) + ('\n' if result else '')


def import_lrc(raw: str) -> list[dict]:
    rows = []
    pattern = re.compile(r'\[(\d{1,3}:\d{2}(?:\.\d{1,3})?)\]')
    for line in raw.splitlines():
        matches = list(pattern.finditer(line))
        if not matches:
            continue
        text = line[matches[-1].end():].strip()
        if not text:
            continue
        for match in matches:
            rows.append({'start': parse_time(match.group(1)), 'end': None, 'text': text, 'status': '불러옴'})
    return sorted(rows, key=lambda x: x['start'])


def save_project(path: str, audio: str, rows: list[dict], language='ja') -> None:
    data = {'version': 1, 'audio': audio, 'language': language, 'rows': rows}
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def load_project(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if data.get('version') != 1 or not isinstance(data.get('rows'), list):
        raise ValueError('지원하지 않는 프로젝트 형식입니다.')
    return data


def normalise_for_match(text: str) -> str:
    """Comparing form: letters and digits only, case folded.

    Spacing, punctuation and symbols differ constantly between a lyric sheet
    and a speech recogniser, so they are dropped instead of failing a match.
    """
    return re.sub(r'[\W_]+', '', text).casefold()


def _similarity(left: str, right: str) -> float:
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / max(1, max(len(left), len(right)))


def _map_text_to_model(lyric: str, model: str) -> list[float]:
    """Model character position for every lyric character, monotone.

    Equal runs map one to one, replaced runs are interpolated, and lyric
    characters the recogniser missed keep pointing at the nearest model index.
    """
    mapping: list[float] = [0.0] * len(lyric)
    matcher = difflib.SequenceMatcher(None, lyric, model, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for step in range(i2 - i1):
                mapping[i1 + step] = float(j1 + step)
        elif tag == 'replace':
            span = max(1, i2 - i1)
            for step in range(i2 - i1):
                mapping[i1 + step] = j1 + step * (j2 - j1) / span
        elif tag == 'delete':  # Lyric characters the recogniser did not hear.
            for step in range(i2 - i1):
                mapping[i1 + step] = float(min(j1, max(0, len(model) - 1)))
    return mapping


def align_words_to_lines(lines: list[str], word_items: list[dict], strict: bool = False) -> list[dict]:
    """Line timings from a word stream, keeping the words for karaoke display.

    Stable-ts yields a word stream, not guaranteed lyric line boundaries, and the
    recognised text never matches the lyric sheet exactly (spacing, punctuation,
    the odd particle). `strict=True` demands the same characters after
    normalisation; the default also accepts small recognition slips through a
    sequence alignment. A transcript that does not resemble the lyrics at all
    still raises, so a broken alignment is reviewed instead of silently saved.
    """
    spans = []
    for item in word_items or []:
        if not isinstance(item, dict):
            raise ValueError('단어 타임스탬프 형식이 올바르지 않습니다.')
        label = item.get('word')
        if not isinstance(label, str):
            raise ValueError('단어 타임스탬프 형식이 올바르지 않습니다.')
        try:
            start, end = float(item['start']), float(item['end'])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('단어 시간 정보가 올바르지 않습니다.') from exc
        if not math.isfinite(start) or not math.isfinite(end) or end < start:
            raise ValueError('단어 시간 정보가 올바르지 않습니다.')
        text = normalise_for_match(label)
        if text:
            spans.append(dict(word=label, start=start, end=end, text=text))
    if not spans:
        raise ValueError('정렬 결과에 단어가 없습니다. 수동 검토가 필요합니다.')
    model_chars, model_words = [], []
    for index, span in enumerate(spans):
        span['char'] = len(model_chars)
        for character in span['text']:
            model_chars.append(character)
            model_words.append(index)
    model_text = ''.join(model_chars)
    lyric_text = ''.join(normalise_for_match(line) for line in lines)
    if not lyric_text:
        raise ValueError('가사가 비어 있습니다.')
    if lyric_text == model_text:
        mapping = [float(i) for i in range(len(lyric_text))]
    else:
        if strict:
            raise ValueError('정렬 결과가 입력 가사와 다릅니다. 수동 검토가 필요합니다.')
        if _similarity(lyric_text, model_text) < .6:
            raise ValueError('정렬 결과가 입력 가사와 너무 다릅니다. 수동 검토가 필요합니다.')
        mapping = _map_text_to_model(lyric_text, model_text)

    def at(position: float) -> float:
        """Time inside the word that covers a model character position."""
        index = model_words[min(max(int(position), 0), len(model_words) - 1)]
        span = spans[index]
        alpha = (position - span['char']) / max(1, len(span['text']))
        return span['start'] + min(1.0, max(0.0, alpha)) * (span['end'] - span['start'])

    output, cursor = [], 0
    for line in lines:
        length = len(normalise_for_match(line))
        if not length:
            output.append({'start': None, 'end': None, 'text': line, 'status': '미정렬'})
            continue
        first = min(mapping[cursor:cursor + length])
        last = max(mapping[cursor:cursor + length])
        cursor += length
        start = at(first)
        end_index = model_words[min(int(last), len(model_words) - 1)]
        span = spans[end_index]
        end = span['end'] if last + 1 >= span['char'] + len(span['text']) else at(last)
        words = [dict(word=spans[i]['word'], start=round(spans[i]['start'], 3), end=round(spans[i]['end'], 3))
                 for i in range(model_words[min(int(first), len(model_words) - 1)], end_index + 1)]
        output.append({'start': round(start, 3), 'end': round(max(end, start + .001), 3), 'text': line,
                       'status': 'AI 추정·검토 필요', 'words': words})
    if [row['start'] for row in output if row['start'] is not None] != sorted(row['start'] for row in output if row['start'] is not None):
        raise ValueError('가사 줄 경계를 매칭할 수 없습니다. 수동 검토가 필요합니다.')
    return output
