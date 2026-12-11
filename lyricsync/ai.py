"""Optional local inference; imported inside worker so UI can run without AI installed."""
import sys
import subprocess
import tempfile
from pathlib import Path
from .core import align_words_to_lines


def align_audio(audio: str, lines: list[str], language: str = 'ja', model_name: str = 'small', separate_vocals: bool = False) -> list[dict]:
    if not Path(audio).is_file():
        raise FileNotFoundError(audio)
    if not lines:
        raise ValueError('가사 입력이 필요합니다.')
    source = audio
    with tempfile.TemporaryDirectory(prefix='lyricsync_') as tmp:
        if separate_vocals:
            # First download of model weights may require internet.
            command = [sys.executable, '-m', 'demucs', '--two-stems', 'vocals', '-n', 'htdemucs', '-o', tmp, audio]
            subprocess.run(command, check=True)
            source_file = Path(tmp) / 'htdemucs' / Path(audio).stem / 'vocals.wav'
            if not source_file.exists():
                raise RuntimeError('보컬 분리 결과 파일을 찾을 수 없습니다.')
            source = str(source_file)
        try:
            import stable_whisper
        except ImportError as e:
            raise RuntimeError('AI 패키지가 설치되지 않았습니다. install_ai.bat를 먼저 실행하세요.') from e
        model = stable_whisper.load_model(model_name)
        result = model.align(source, '\n'.join(lines), language=language, original_split=True)
        if result is None:
            raise RuntimeError('AI 정렬에 실패했습니다. 다른 모델이나 보컬 분리를 시도하세요.')
        words = []
        for segment in result.segments:
            if getattr(segment, 'words', None):
                for word in segment.words:
                    words.append({'word': word.word, 'start': word.start, 'end': word.end})
            else:
                words.append({'word': segment.text, 'start': segment.start, 'end': segment.end})
        return align_words_to_lines(lines, words, strict=False)
