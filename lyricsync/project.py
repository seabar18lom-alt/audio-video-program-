"""Validated, atomic project persistence, compatible with version 1."""
import json
import math
import os
import tempfile
from pathlib import Path


def validate(data):
    if not isinstance(data, dict) or data.get('version') not in (1, 2):
        raise ValueError('지원하지 않는 프로젝트 버전입니다.')
    if not isinstance(data.get('rows'), list):
        raise ValueError('가사 목록이 올바르지 않습니다.')
    for row in data['rows']:
        if not isinstance(row, dict) or not isinstance(row.get('text'), str):
            raise ValueError('가사 형식이 올바르지 않습니다.')
        for key in ('start', 'end'):
            t = row.get(key)
            if t is not None and (isinstance(t, bool) or not isinstance(t, (float, int)) or not math.isfinite(t) or t < 0):
                raise ValueError('시간은 유한한 0 이상의 숫자여야 합니다.')
        if row.get('start') is not None and row.get('end') is not None and row['end'] <= row['start']:
            raise ValueError('종료 시간은 시작 시간보다 커야 합니다.')
        words = row.get('words')
        if words is not None:
            if not isinstance(words, list):
                raise ValueError('단어 타임스탬프 형식이 올바르지 않습니다.')
            for word in words:
                if not isinstance(word, dict) or not isinstance(word.get('word'), str):
                    raise ValueError('단어 타임스탬프 형식이 올바르지 않습니다.')
                for key in ('start', 'end'):
                    t = word.get(key)
                    if t is not None and (isinstance(t, bool) or not isinstance(t, (float, int)) or not math.isfinite(t) or t < 0):
                        raise ValueError('단어 시간은 유한한 0 이상의 숫자여야 합니다.')
                if word.get('start') is not None and word.get('end') is not None and word['end'] < word['start']:
                    raise ValueError('단어 종료 시간은 시작 시간보다 작을 수 없습니다.')
    for key in ('audio', 'lyrics', 'language', 'model'):
        if key in data and not isinstance(data[key], str):
            raise ValueError(f'{key} 형식이 올바르지 않습니다.')
    if 'video' in data:
        if not isinstance(data['video'], dict) or not isinstance(data['video'].get('background', ''), str):
            raise ValueError('영상 설정 형식이 올바르지 않습니다.')
    return data


def write(path, data):
    validate(data)
    target = Path(path).resolve()
    payload = dict(data)
    if isinstance(payload.get('video'), dict):
        payload['video'] = dict(payload['video'])
        background = payload['video'].get('background', '')
        if background:
            try: payload['video']['background'] = os.path.relpath(Path(background).resolve(), target.parent)
            except ValueError: payload['video']['background'] = str(Path(background).resolve())
    audio = payload.get('audio', '')
    if audio:
        try:
            payload['audio'] = os.path.relpath(Path(audio).resolve(), target.parent)
        except ValueError:  # Different Windows drive.
            payload['audio'] = str(Path(audio).resolve())
    raw = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    fd, tmp = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read(path):
    target = Path(path).resolve()
    data = validate(json.loads(target.read_text(encoding='utf-8-sig')))
    if data.get('audio') and not Path(data['audio']).is_absolute():
        data['audio'] = str((target.parent / data['audio']).resolve())
    background = data.get('video', {}).get('background', '')
    if background and not Path(background).is_absolute():
        data['video']['background'] = str((target.parent / background).resolve())
    return data


def shift(rows, indexes, seconds, field='both'):
    import copy
    result = copy.deepcopy(rows)
    keys = ('start', 'end') if field == 'both' else (field,)
    for i in indexes:
        for key in keys:
            if result[i].get(key) is not None:
                result[i][key] = round(result[i][key] + seconds, 3)
        # Word timings belong to the audio, so they move with the whole line only.
        # Nudging a single line edge is a marker fix and leaves the words alone.
        if field == 'both' and result[i].get('words'):
            for word in result[i]['words']:
                for key in ('start', 'end'):
                    if word.get(key) is not None:
                        word[key] = round(word[key] + seconds, 3)
        result[i]['status'] = '수동 수정'
    validate({'version': 2, 'rows': result})
    return result
