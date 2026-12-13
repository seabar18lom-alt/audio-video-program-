# 원클릭 설치 · 자동 업데이트 (git 없이)

2026-12-13. Windows에서 ZIP을 풀고 `.bat` 하나만 누르면 끝나는 설치 흐름과, `run.bat`을 켤 때마다 새 버전을 조용히 받아오는 업데이트 구조를 넣었습니다. 파이썬 앱 코드(`lyricsync/`, `main.py`)와 렌더링 결과는 바꾸지 않았습니다.

## 1. `setup_and_run.bat` — 원클릭 설치

- **Python 3.11 자동 설치**: `py -3.11`, `%LocalAppData%\Programs\Python\Python311\python.exe`, `%ProgramFiles%\Python311\python.exe`, PATH의 `python` 순서로 3.11 64비트를 찾습니다. 없으면
  `winget install -e --id Python.Python.3.11 --source winget --accept-package-agreements --accept-source-agreements`
  로 설치를 시도하고, **설치된 경로를 다시 찾아 같은 창에서 바로 `.venv` 생성을 이어갑니다**.
- **FFmpeg 자동 설치**: PATH, 앱 폴더의 `ffmpeg.exe`, `ffmpeg\bin\ffmpeg.exe`를 확인하고 없으면 `winget install -e --id Gyan.FFmpeg ...`를 실행합니다. winget이 설치한 실제 `ffmpeg.exe`(과 옆의 `ffprobe.exe`)를 찾아 앱 폴더의 `ffmpeg\bin\`으로 복사합니다. PATH가 새 창에 반영되기를 기다리지 않아도 MP4 내보내기가 됩니다.
- `.venv` 생성 → `requirements-ui.txt` 설치 → AI 설치 Y/N → `run.bat` 실행. AI를 이미 설치한 PC(`.venv\ai-installed.ok`)는 묻지 않고 넘어갑니다.
- 실패 안내를 원인별로 나눴습니다: winget 없음 / Python 3.11 없음 / `.venv` 생성 실패 / UI 설치 실패 / AI 설치 실패.
- `처음 설치 및 실행.bat`은 계속 `setup_and_run.bat`을 호출하는 한 줄 래퍼입니다(기존 바로가기 유지).

## 2. `updater.py` · `update.bat` · `run.bat` — 자동 업데이트

`updater.py`는 **표준 라이브러리만** 씁니다(`urllib`, `json`, `zipfile`, `shutil`, `hashlib`, `tempfile`). git이 없어도 동작합니다.

- GitHub API `repos/seabar18lom-alt/audio-video-program-/commits/main`에서 최신 SHA를 확인합니다. `run.bat`은 3초 타임아웃(`--quick`), `update.bat`은 6초입니다.
- `.app_version`(JSON)에 저장한 SHA와 다르면 `archive/refs/heads/main.zip`을 내려받습니다.
- **코드 파일만 교체**합니다: 루트의 `*.py` · `*.bat` · `requirements-*.txt` · `README*` · `CHANGELOG*` · `TEST_RESULTS*`, 그리고 `lyricsync/*.py` · `tests/*.py`. 그 밖의 파일은 ZIP에 있어도 건드리지 않습니다.
- **보존**: `.venv/`, `.git/`, `.app_version`, `ffmpeg/`, 프로젝트 `.json`, `.lrc`/`.srt`, 이미지·영상 결과물, 사용자가 만든 폴더와 파일. 삭제 동작 자체가 없습니다(없어진 파일도 지우지 않음).
- **의존성 재설치**: `requirements-ui.txt` / `requirements-ai.txt`의 SHA-256이 이전 업데이트와 다를 때만 해당 pip install을 실행합니다. AI 패키지는 `.venv/ai-installed.ok`가 있을 때만 자동 설치합니다. 설치가 실패하면 코드 변경을 전부 되돌려 이전 버전과 패키지 조합을 유지합니다.
- **폴백**: 오프라인·DNS 실패·타임아웃, GitHub 403/429, ZIP 손상, 압축 해제 크기 초과, 경로 탈출(`../`), 심볼릭 링크, 파일 잠금에서 모두 예외를 삼키고 `main.py` 실행을 막지 않습니다. 코드 파일 쓰기가 중간에 실패하면 이번에 바꾼 파일을 백업에서 복원합니다.
- **실행 중인 배치 파일**: `run.bat`은 `--skip-bat run.bat`, `update.bat`은 `--skip-bat update.bat`으로 자기 자신을 덮어쓰지 않습니다. 바뀐 내용은 `run.bat.new`처럼 저장해 두고, 다음에 다른 배치(주로 `update.bat`)가 시작될 때 적용합니다.
- **원자적 쓰기**: 같은 폴더에 임시 파일로 쓴 뒤 `os.replace`로 교체합니다. 쓰는 도중 앱이 죽어도 반쯤 쓰인 `main.py`가 남지 않습니다.
- **로그**: 앱 폴더의 `update.log`(최대 512KB, 넘으면 새로 시작)에 시각과 함께 남깁니다. `run.bat`의 자동 확인은 조용하고, `update.bat`은 자세히 출력합니다.
- `run.bat --no-update`로 확인을 건너뜁니다.

### `.app_version` 예시

```json
{
  "sha": "0f5e06d...",
  "updated_at": "2026-12-13T03:20:00+00:00",
  "requirements": {
    "requirements-ui.txt": "9f2c...",
    "requirements-ai.txt": "1ab7..."
  }
}
```

`setup_and_run.bat`은 설치가 끝나면 `updater.py --record`로 requirements 해시만 적어 둡니다. 설치한 ZIP이 GitHub 최신 커밋보다 오래됐을 수 있어 SHA는 기록하지 않고, 첫 자동 업데이트가 성공할 때 기록합니다. 그래서 설치 직후 첫 실행에서 최신 코드를 한 번 받아 맞춥니다.

> 이번 커밋 이전의 `run.bat`에는 업데이터 호출이 없습니다. 그래서 예전에 받아 둔 폴더는 **새 ZIP으로 한 번만 다시 풀어야** 자동 업데이트가 시작됩니다. 그다음부터는 `run.bat`만 눌러도 됩니다.

## 3. 바뀐 파일

- 추가: `updater.py`, `update.bat`, `tests/test_updater.py`, `CHANGELOG_oneclick-updater.md`
- 수정: `setup_and_run.bat`, `run.bat`, `README.md`, `README-START.txt`, `.gitignore`, `TEST_RESULTS.md`
- 그대로: `main.py`, `lyricsync/*`, `install_ui.bat`, `install_ai.bat`, `diagnose.bat`, `run_tests.bat`, `run_using_v01.bat`, `처음 설치 및 실행.bat`

모든 `.bat`은 ASCII + CRLF + `set "PYTHONUTF8=1"` 규칙을 지킵니다(`tests/test_updater.py`가 검사).

## 4. 검증과 미검증

- `tests/test_updater.py`: 정상 2건(코드만 교체·사용자 파일 보존, requirements 변경 시 해당 파일만 재설치) + 예외 3건(오프라인/403/타임아웃 폴백, 손상 ZIP 무변경, 모든 `.bat` ASCII+CRLF) 포함 13개 테스트. 로컬 HTTP 서버로 GitHub를 대신했고 pip는 모킹했습니다.
- 전체 `pytest`: 178개 중 177 통과, 1 실패(`test_v02.Editor.test_waveform_decode_and_seek`, 이 컨테이너에 QMediaPlayer 백엔드가 없는 기존 환경 문제).
- **미검증**: 실제 Windows `cmd.exe`에서의 실행, 실제 `winget` 설치, 실제 GitHub API/다운로드, Windows 파일 잠금 동작. 자세한 내용은 `TEST_RESULTS.md`의 “원클릭 설치 · 자동 업데이트” 절.
