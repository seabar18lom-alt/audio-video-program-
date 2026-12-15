# v0.4 검증 기록

검증일: 2026-10-25. Windows / Python 3.11.9 / PySide6 6.12.0 / 로컬 FFmpeg.

## 통과한 검사

- 기존 가사 편집/프로젝트/LRC/SRT/자동 정렬 호출 계약 테스트 18개.
- 영상 관련 추가 테스트 14개: 간주 포함 타임라인, 종료 생략 및 중첩 처리, 잘못된 시간 거부, 18개 템플릿과 5개 화면 크기(90조합) 렌더링, 긴 가사 넘침 방지, 특수문자, 배경 사진과 설정 저장/복원, 누락 이미지 오류, 실제 MP4 생성, 취소 시 원본 보존, 인코더 실패 시 원본 보존, 설정 창 미리보기, 별도 작업 스레드 인코딩, 스타일별 카드 6개/선택 기억/짧은 숫자 입력/화면 비율 분리.
- 실제 3초짜리 무음 WAV로 1280×720 MP4 생성 후 H.264 영상, AAC 음원, 길이를 ffprobe로 확인.
- 완성 MP4의 5개 시점에서 프레임을 추출해 첫 가사/둘째 가사/간주 화면이 올바른 시간에 표시되는지 비교.
- 한글과 공백이 있는 파일 경로로 인코딩 확인.
- 영상 설정 창 및 템플릿 이미지 렌더링을 시각적으로 확인.
- v0.1 AI 정렬 모듈은 변경하지 않음.

## 미검증 범위

- GPU에서 모델 다운로드부터 실제 곡 정렬까지 전체 과정, RTX 3060 성능/VRAM.
- NVENC(구현하지 않음), Demucs 실제 보컬 분리.
- 장시간/FHD 전체 노래 렌더링, 모든 코덱, 모든 글꼴/화면 배율.
- 깨끗한 Windows에서 신규 설치 배치 실행.
- 실제 스피커 청취. 통합 영상 검사는 합성 무음 입력을 사용함.

실행: python -m unittest discover -s tests -v
영상 테스트에는 PySide6가 필요하며 실제 인코딩 검사는 FFmpeg/ffprobe가 없으면 건너뜁니다.


v0.4 최종 결과: 32개 테스트 통과. 1180×850 및 1000×720 크기로 영상 설정 창을 렌더링하여 카드 목록, 숫자 입력칸, 세로 미리보기와 스크롤 배치를 확인했습니다. GPU 자동 정렬 전체 과정은 이번 작업에서도 검증하지 않았습니다.

# v0.8 1단계 검증 기록

검증일: 2026-12-12. Linux 컨테이너 / Python 3.12 / PySide6 6.12.1(offscreen) / FFmpeg·ffprobe.

## 실행 결과

- `python3 -m unittest discover -s tests` (PySide6 없이): 58개 중 26개 통과, 32개 스킵, 실패 0.
  - `PySide6 required for video tests` 14개, `PySide6 required for UI tests` 5개,
    `PySide6 required for rendering tests` 10개, `PySide6 with FFmpeg required` 1개,
    `PySide6 with QtMultimedia required for editor tests` 2개.
- 같은 명령 (PySide6 6.12.1 + FFmpeg 있음): 57개 통과, 1개 실패.
  - 실패 1개는 `test_v02.Editor.test_waveform_decode_and_seek` — 이 컨테이너에는
    QMediaPlayer 백엔드가 없어 재생 위치가 0으로 남습니다(`Failed to initialize QMediaPlayer`).
    코드 문제가 아니며 Windows에서는 통과하던 테스트입니다.
- `python3 -m py_compile main.py diagnose.py lyricsync/*.py tests/*.py` 통과.

## 이번에 추가한 검사 (`tests/test_stage1.py`, 25개)

- 정렬: 단어가 줄마다 보존, 구두점·띄어쓰기 허용, 조사 차이 허용, `strict=True` 거부,
  무관한 가사 거부, 빈 줄 처리, 단어 시간 형식 오류 거부.
- 프로젝트: `words` 저장/불러오기 왕복, v1 호환, 잘못된 `words` 거부, 줄 이동 시 단어 시간 동반 이동.
- 렌더링(픽셀 검사): 이전·다음 줄이 `#9ea6b2`이고 현재 줄보다 뚜렷이 작음(높이 1.25배 이상),
  부르기 전에는 선명한 흰색이 아님, 하이라이트가 왼쪽에서 오른쪽으로 이동, 단어 시간이 채움 위치를 결정,
  세로·정사각에서도 카드 유지.
- 내보내기: 실제 MP4에서 네 시점의 프레임을 뽑아 하이라이트 오른쪽 끝이 단조 증가하는지 확인.
- 편집기: 가사 글자를 고치면 그 줄의 단어 시간만 지워짐, 정렬 후 상태 문구에 단어 타이밍 표시.

## 함께 고친 기존 테스트

- `test_video.VideoTests.test_style_gallery_and_compact_controls`가 v0.5 이후 카탈로그와 맞지 않아
  실패하고 있었습니다(스타일 타일 3개, 활성 스타일 `dark`/`light`, 카드 6개 고정).
  실제 카탈로그(4개 스타일, 스타일별 4~6개 템플릿)를 기준으로 검사하도록 고쳤습니다.

## 미검증 범위

- Windows 실기에서 Malgun Gothic 글꼴·실제 스피커·QMediaPlayer 재생. 이 컨테이너에는 해당 글꼴이 없어 대체 글꼴로 렌더링했습니다.
- GPU에서 stable-ts 모델 다운로드부터 실제 곡 정렬까지의 전체 과정(단어 타임스탬프는 모의 데이터로 검증).
- 4분 내외 실제 곡 전체를 FHD로 내보내는 시간·용량.

# v0.8 2단계 검증 기록

검증일: 2026-12-12. Linux 컨테이너 / Python 3.12.16 / PySide6 6.12.1(offscreen) / FFmpeg 9.0.2 · ffprobe.
numpy 없음(표준 라이브러리 · Goertzel 필터로 파형 분석).

## 실행 결과

명령:

```
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

- 전체 **78개 중 77개 통과, 실패 1개**.
  - 실패 1개는 1단계에서도 같았던 `test_v02.Editor.test_waveform_decode_and_seek`
    (`self.assertEqual(w.player.position(), 900)` → `0 != 900`).
    이 컨테이너에는 QMediaPlayer 백엔드가 없어(`Failed to initialize QMediaPlayer "Not available"`,
    `PulseAudioService: pa_context_connect() failed`) 재생 위치가 0으로 남습니다.
    코드 문제가 아니며 Windows 실기에서는 통과하던 검사입니다.
- 새 `tests/test_stage2.py` **20개 전부 통과**.
- `python -m py_compile lyricsync/*.py tests/*.py` 통과.

## `tests/test_stage2.py` (20개)

- 파형 분석: 톤 음원(1초 무음 · 260Hz · 950Hz · 2100Hz)에서 프레임 수(4초×30fps=120), 무음 구간 0,
  각 톤이 해당 밴드에서 0.8 이상, 먼 밴드(2kHz 이상)는 0.1 미만. 값 범위 0~1, `bars()` 35개 보간,
  `level()` 증가, 곡 끝을 넘는 시각은 마지막 프레임, 같은 파일 재분석은 같은 객체(캐시),
  취소 이벤트 즉시 중단, 없는 파일은 `FileNotFoundError`.
- 렌더링(픽셀): `visualizer`(바이닐)에서 실제 파형이 장식 막대와 다르고, 260Hz 구간은 왼쪽 1/3,
  2100Hz 구간은 오른쪽 1/3의 막대가 가까운 액센트 색으로 솟는지. 파형이 없으면 장식 막대가 계속 움직이는지.
  가사 카드(`ytlyrics`)의 스트립 영역만 변하고 가사 글자 영역(600~1260 × 300~470)은 변하지 않는지.
  투명도 1.0/0.5/0.0에서 흰 글자 픽셀 수가 줄고 0.0에서는 0인지, `transition_alpha`가 줄 중간에서 1.0,
  양 끝에서 0, 0.45초 이하 짧은 줄은 페이드 없음.
- 파이프라인: 3초 음원 → 1280×720 H.264 + AAC, `r_frame_rate=30/1`, `nb_read_frames=90`,
  길이 3초±0.08, 진행률 100에서 끝나고 단조 증가. 내보낸 폴더에 MP4와 음원만 남는지(임시 PNG·작업 폴더 없음).
  1.0초 시점 프레임이 0.55초보다 흰 글자가 많은지(페이드가 실제 파일에 들어갔는지).
  진행률 20%에서 취소하면 기존 파일이 그대로이고 임시 폴더도 남지 않는지.
  FFmpeg 대신 파이썬 실행 파일을 넣으면 `영상 내보내기 실패` + 원본 보존.
- 영상 스튜디오: 시작 상태(정지 · 슬라이더 최대 4000ms · `0:00 / 0:04`), 재생 시 타이머 동작과 버튼 문구,
  200ms 뒤 미리보기 픽스맵과 재생 위치 진행, 일시정지/재개/정지 시 플레이어 `StoppedState`,
  탐색 시 그 시점 렌더링과 시간 표시, 파형 분석 스레드 결과로 1.5초(260Hz)와 3.5초(2100Hz) 화면이 달라지는지,
  창을 닫으면 재생과 타이머가 멈추는지, 음원이 없으면 버튼이 비활성이고 재생하지 않는지.

## 시간 측정 (이 컨테이너)

| 항목 | 값 |
|---|---|
| 파형 분석 | 12초 음원 0.13초 (4분 곡 약 7초, 같은 파일은 캐시) |
| 30초 · 720p · `ytlyrics` | 1단계 PNG+concat 15.64초 → 2단계 rawvideo 파이프 4.97초 (약 3.1배) |
| 30초 · FHD(1920×1080) | 900프레임 10.4초 (4분 곡 약 1.4분 예상) |
| 결과물 | 30초 720p 1.0MB / 30초 FHD 1.3MB (CRF 20) |

## 미리보기 이미지

`tmp/lyrics-sync-maker-v0.8-stage2-previews/` 에 저장했습니다(작업공간, 저장소에는 넣지 않음).

- `01-visualizer-real-spectrum.png` — 바이닐 템플릿, 실제 밴드 에너지 막대
- `02-visualizer-decorative-fallback.png` — 같은 시점, 파형 정보 없음(장식 막대)
- `03-lyriccard-spectrum-strip.png` — 가사 카드 아래 밴드 스트립
- `04-fade-alpha-0.0.png` · `04-fade-alpha-0.5.png` · `04-fade-alpha-1.0.png`, `05-fade-sequence.png` — 줄 페이드 3단계
- `06-live-preview-dialog.png` — 실시간 싱크 미리보기 컨트롤과 파형이 반영된 미리보기

## 미검증 범위

- Windows 실기에서 QMediaPlayer로 실제 소리와 30fps 미리보기가 어긋나지 않는지(이 컨테이너에는 오디오 백엔드가
  없어 화면 진행만 대체 시계로 확인했습니다). 실시간 미리보기의 소리 동기와 스피커 출력은 Windows에서 확인이 필요합니다.
- 실제 상용 곡을 FHD로 끝까지 내보내는 시간·용량(합성 음원으로 측정).
- Linux/Windows 이외 플랫폼, 하드웨어 가속 인코더(NVENC는 여전히 미포함).
- 파형 분석은 8kHz · 64ms 창 · 10밴드 근사라 스펙트럼 분석기의 정밀 측정값이 아니라 시각 반응용입니다.


# v0.8 3단계 검증 기록

검증일: 2026-12-12. Linux 컨테이너 / Python 3.12 / PySide6 6.12.1(offscreen) / FFmpeg·ffprobe.
GPU 없음(FFmpeg는 `h264_nvenc`를 목록에 포함하지만 `Cannot load libcuda.so.1`로 실패).

## 실행 결과

명령:

```
LD_LIBRARY_PATH=/workspace/.debs/root/usr/lib/x86_64-linux-gnu:/workspace/.debs/root/lib/x86_64-linux-gnu:/workspace/.debs/root/usr/lib/x86_64-linux-gnu/pulseaudio \
QT_QPA_PLATFORM=offscreen /workspace/.venv-test/bin/python -m unittest discover -s tests -v
```

- 결과: **107개 중 106개 통과, 실패 1개, 스킵 0개**.
  - 실패 1개는 1·2단계와 같은 `test_v02.Editor.test_waveform_decode_and_seek`입니다.
    이 컨테이너에는 QMediaPlayer 백엔드가 없어 재생 위치가 0으로 남습니다(`Failed to initialize QMediaPlayer "Not available"`).
    코드 문제가 아니며 Windows에서는 통과하던 테스트입니다. 2단계 커밋(`c55fe1d`)에서도 같은 1건만 실패했습니다(78개 중 77 통과).
- PySide6 없이 `python3 -m unittest discover -s tests`: 88개 중 26개 통과, 61개 스킵, 오류 1개.
  - 오류는 `test_stage2` 모듈 import 오류로, 2단계 커밋에서도 동일하게 발생합니다(`from lyricsync import video`가 PySide6를 요구).
  - 이번에 추가한 `test_stage3`는 PySide6가 없으면 모듈이 정상 import되고 29개가 모두 스킵됩니다.
- `python3 -m py_compile main.py diagnose.py lyricsync/*.py tests/*.py` 통과.

## 이번에 추가한 검사 (`tests/test_stage3.py`, 29개)

- **인코더 설정**: 기본값 `auto`, `auto`·`cpu`·`nvenc` 허용과 라벨 존재, 잘못된 값(`gpu`, `None`, `True` 등) 거부,
  `encoder` 키가 없는 2단계 프로젝트 dict가 `auto`로 읽히는지, 프로젝트 저장/불러오기 왕복 후에도 유지되는지.
- **검출**: `ffmpeg -encoders` 형식 출력에서 `h264_nvenc`만 True(`hevc_nvenc`·`h264_nvenc_decoder`는 False),
  FFmpeg 경로별 1회만 호출(캐시), 실행 실패·시간 초과·FFmpeg 없음에서 False, 실제 FFmpeg에서 bool 반환.
- **인코딩 인자·계획**: CPU가 2단계와 같은 `libx264 / -crf 20 / yuv420p`인지, NVENC가 `-cq 20 -b:v 0`인지,
  `auto`가 NVENC 유무에 따라 `['nvenc','cpu']` / `['cpu']`인지.
- **모의 폴백**: NVENC 시도 실패 → CPU 시도로 저장, 시도 순서 `['nvenc','cpu']`, 진행률이 재시도 후에도 단조 증가하고 100으로 끝나는지,
  "CPU 인코딩으로 전환" 메시지.
- **실제 FFmpeg 폴백**: `h264_nvenc` 인자만 받으면 실패하는 스텁 FFmpeg로 `auto` 내보내기 → 결과 MP4가 h264 · 1280×720 · 30fps(ffprobe).
  `nvenc` 강제 시 `RuntimeError`에 `영상 내보내기 실패` + `NVENC를 초기화하지 못했습니다` + FFmpeg 원문(`libcuda`)이 담기고 기존 파일 보존,
  임시 `lyrics-video-*` 폴더 미잔류. `cpu` 선택 시 시도 1회.
- **렌더러 레지스트리**: `render_frame` 시그니처·기본값 고정(9개 인자), 20개 템플릿의 모든 layout이 등록되어 있는지,
  새 렌더러를 등록하면 즉시 그 layout으로 렌더링되는지(빨강 사각형 픽셀 + `RenderContext`의 text/progress/adjacent/time/spectrum/picture/
  transition/scale/layout/accent 값 확인), 미등록 layout은 center로 폴백, 빈 이름·비함수 등록 거부, 데코레이터 형식,
  특정 layout만 교체했을 때 다른 템플릿 픽셀은 그대로인지, 20개 템플릿 × 5개 크기 렌더링.
- **다이얼로그**: 콤보 값 순서 `['auto','cpu','nvenc']`와 기본 `auto`, `nvenc` 선택 시 `read_options()`·`options_changed` 반영과 툴팁,
  저장된 `cpu`/`nvenc` 복원, 2단계 설정(키 없음) 열기, NVENC 불가 시 **저장 파일 대화상자를 열기 전에** 경고를 보여 주는지.

## 회귀 확인

- **화면 동일성**: 2단계 커밋(`c55fe1d`)의 `video.py`와 새 `renderers.py` 경로로
  20개 템플릿 × 5개 화면 크기 × 3가지 상태(가사 있음 · 간주 · 줄바꿈, 파형·페이드·배경사진 조합) = **300프레임을 렌더링해
  픽셀 바이트를 비교한 결과 300개 모두 일치**했습니다. 렌더러 분리가 화면을 바꾸지 않았습니다.
- 1·2단계 테스트 78개는 손대지 않고 그대로 통과합니다(환경 제약 1건 제외). 기존 테스트를 수정하지 않았습니다.
- 기존 프로젝트(dict에 `encoder` 없음)를 열고 저장해도 실패하지 않습니다. `video.settings()`가 기본값으로 채웁니다.

## 시간 측정 (이 컨테이너, GPU 없음)

| 항목 | 값 |
|---|---|
| 10초 · 720p · `cpu` | 1.90초 |
| 10초 · 720p · `auto`(NVENC 실패 후 CPU 전환) | 2.42초 (NVENC 재시도 비용 약 0.5초) |
| 10초 · FHD · `cpu` | 5.23초 |
| 3초 · 720p · `auto` | 0.74초 (결과 51KB) |

## 미검증 범위

- **RTX 3060 + NVIDIA 드라이버에서 실제 NVENC 인코딩**. 이 컨테이너에는 GPU가 없어 `nvenc`가 열리지 않습니다.
  따라서 폴백(실패 시 CPU)은 실제로 검증했지만, GPU 성공 경로의 속도·화질·VRAM 사용량은 Windows에서 확인해야 합니다.
- NVENC의 `-preset p5 -tune hq` 조합과 `-cq 20`이 CPU CRF 20과 체감 화질이 비슷한지(청취·시각 비교 필요).
- FHD·세로 FHD에서 GPU 인코딩 실패 시 재시도 시간(합성 음원·720p로만 측정).
- Windows 실기에서의 인코더 콤보 레이아웃(이 컨테이너는 offscreen 렌더링으로 1180×850 화면을 확인했습니다).


# Windows 배치 · requirements 인코딩 수정 검증

검증일: 2026-12-12. Linux 컨테이너 / Python 3.12.16 / PySide6 6.12.1(offscreen) / FFmpeg.
**실제 Windows cmd.exe에서의 실행은 이 환경에서 할 수 없어 검증하지 못했습니다**(아래 미검증 참고).

## 확인한 것

- 원 오류 재현: 수정 전 `requirements-ai.txt`를 cp949로 읽으면 `UnicodeDecodeError: 'cp949' codec can't decode byte 0xec in position 21`. 사용자가 본 메시지와 같은 위치·바이트입니다. 수정 후 같은 파일이 cp949 · utf-8 · utf-8-sig 세 코덱 모두에서 오류 없이 읽힙니다(`requirements-ui.txt` 포함).
- `run.bat` 수정 전 한글 파일명 바이트 `ec b2 98 ec 9d 8c ...`는 cp949 해석에서 position 7에 이미 잘못된 멀티바이트 시퀀스가 있습니다. 그 결과 인용부호·`&` 경계가 밀려 cmd가 명령을 잘못 쪼갭니다. 수정 후 8개 `.bat` 모두 비ASCII 바이트 0개입니다.
- 정적 검사(8개 `.bat`): ASCII 전용, UTF-8 BOM 없음, CRLF만 사용(홑 LF 0개), `goto` 대상 레이블 존재, 괄호 균형.
- `python -m py_compile main.py diagnose.py lyricsync/*.py tests/*.py` 통과.
- `python -m unittest discover -s tests`: 수정 전(HEAD)과 수정 후 동일하게 **107개 중 실패 1개**.
  실패는 `test_v02.Editor.test_waveform_decode_and_seek` 하나이고, 이 컨테이너에 QMediaPlayer 백엔드가 없어 재생 위치가 0으로 남는 기존 환경 문제입니다(1단계 기록과 동일). 이번에 파이썬 코드는 바꾸지 않았습니다.

## 미검증

- 한국어 Windows 10/11 로캘의 실제 `cmd.exe`에서 `setup_and_run.bat` → `run.bat` 흐름, `choice` 프롬프트, `.venv` 생성, pip 설치 화면.
- 한국어 사용자 폴더 경로(예: `C:\Users\김하연\Downloads\...`)에서의 실행.
- `chcp 65001`을 켠 콘솔에서 한글이 깨지지 않고 보이는지(파이썬 트레이스백 포함).


# v0.9 검증 기록 (노래방 글자 채움 · 배경 어둡기 · 카테고리 · 가사 이어짐)

검증일: 2026-12-12. Linux 컨테이너 / Python 3.12.16 / PySide6 6.8.3(offscreen) / FFmpeg 9.0.2.
컨테이너에 한국어 글꼴이 없어 미리보기 이미지는 `WenQuanYi Zen Hei`로 그렸습니다(앱 기본값은 Windows의 Malgun Gothic).

## 실행 결과

- `python3 -m unittest discover -s tests`: **131개 중 130개 통과, 실패 1개**.
  - 실패 1개는 `test_v02.Editor.test_waveform_decode_and_seek` — 이 컨테이너에 QMediaPlayer 백엔드가 없어 재생 위치가 0으로 남는 **기존 환경 문제**입니다(v0.8 기록과 동일, 이번 변경과 무관).
  - v0.9 이전 기준선(같은 컨테이너): 107개 중 106개 통과. 이번에 테스트 24개가 늘었습니다(신규 21 + 카탈로그/시그니처/MP4 기대값 갱신 3).
- `python3 -m py_compile main.py diagnose.py lyricsync/*.py tests/*.py` 통과.
- 실제 MP4를 만들어 프레임을 뽑는 검사(`test_stage4.ExportKeepsTheCardAlive`, `test_video.test_real_mp4_streams_and_lyric_frames`)가 통과했습니다.

## 이번에 추가한 검사 (`tests/test_stage4.py`, 21개)

- **배경 어둡기**: 기본 40, 0~90 정수만 허용(‑1/91/4.5/'40'/True/None 거부), `dim` 키 없는 프로젝트는 40.
  - 픽셀: 0% > 20% > 40% > 70% > 90% 순으로 화면 평균 밝기가 단조 감소(0%와 40% 차이 30 이상, 40%와 90% 차이 40 이상).
  - 가사카드도 같은 값을 쓰고, 30개 템플릿 모두 0%와 85%에서 화면이 실제로 달라집니다.
- **노래방 글자 채움**: 노래방 계열 7개 모두 0%→50%→100%에서 바뀐 픽셀이 생기고, 그 변화가 글자 높이(20px 이상)만큼 세로로 퍼지며(진행 바만 움직이지 않음), 0→50% 변화의 오른쪽 끝이 50→100% 변화의 오른쪽 끝보다 왼쪽에 있습니다(좌→우 채움).
  - 기본 자막(`paper`)은 강조색 글자가 생기지 않고, 페이드(`cinema`)는 `transition=0`에서 글자가 사라집니다(기존 동작 유지).
  - `정통 노래방`은 어두운 외곽선 픽셀 400개 이상 + 강조색 채움 200개 이상.
- **가사 이어짐**: 간주 구간에 다음 가사가 회색으로 대기(흰색 20개 미만), 페이드 없음(`alpha == 1.0`), 마지막 가사 뒤에는 직전 가사 유지, 슬라이드 시작(`scroll=0.05`)이 정착(`scroll=1.0`)보다 60px 이상 아래, 간주에서 대기한 줄은 다시 슬라이드하지 않음, `timeline()`의 간주 구간 자체는 그대로.
- **미리보기 일치**: `preview_values()`가 내보내기와 같은 `scroll_amount`/`SCROLL_SECONDS`를 쓰는지, 스튜디오 `frame_at(2.6)`이 간주 대기 화면을 그리는지.
- **MP4**: 1.96초(줄 끝)에도 가사가 남아 있고, 2.05초에 다음 줄이 대기하며, 2.05초와 2.6초 프레임의 세로 위치가 30px 이상 달라 슬라이드가 영상에 실제로 들어갔고, 5.2초에 직전 가사가 남습니다.
- **카테고리/UI**: 스타일 타일 5개, 계열별 카드 목록이 `FAMILIES`와 정확히 일치, 기존 키 선택이 그대로 동작, 어둡기 슬라이더 값이 `read_options()`에 반영되고 90을 넘지 않음.

## 미리보기 이미지

`downloads/lyrics-sync-previews/`에 생성했습니다(사용자에게 보여줄 용도).

- `01-노래방-글자채움.png` — 노래방 6종 × 채움 12/50/95%
- `02-배경-어둡기-비교.png` — 0/20/40/70/90% (미드나이트, 유튜브 가사카드)
- `03-새-템플릿-10종.png`
- `04-가사카드-전환.png` — 줄 끝 → 간주 슬라이드 → 다음 줄 채움 → 마지막 간주
- `05-카테고리-karaoke.png`, `05-카테고리-lyriccard.png`, `05-카테고리-visualizer.png` — 실제 스튜디오 화면(계열 타일 + 카드 목록 + 어둡기 슬라이더)

## 미검증 범위

- **Windows 실기 GUI**: 이 컨테이너에서는 offscreen 렌더링만 했습니다. 창 크기·한글 글꼴(Malgun Gothic)·슬라이더 드래그 느낌·실시간 미리보기 재생은 Windows에서 확인해야 합니다(QMediaPlayer 백엔드도 이 컨테이너에는 없습니다).
- **실제 사진 배경**: 합성 그라데이션 사진으로만 확인했습니다. 실제 인물/풍경 사진에서 기본 40%가 적당한지는 취향 차이라 사용자가 조절해야 합니다.
- MP3/M4A 실제 음원의 파형 반응과 30개 템플릿 × 5비율 전체 내보내기 속도(무음 WAV로 기능만 확인).
- 장편(3분 이상) 곡에서의 슬라이드 체감과 단어 싱크 정확도(AI 정렬 결과에 의존).


# v0.10 검증 기록 (색 조합 프리셋 · 제목 글씨 크기)

검증일: 2026-12-12. Linux 컨테이너 / Python 3.12.16 / PySide6 6.12.1(offscreen) / FFmpeg 9.0.2.
컨테이너에 한국어 글꼴이 없어 미리보기 이미지는 `Noto Sans CJK KR`로 그렸습니다(앱 기본값은 Windows의 Malgun Gothic).

## 실행 결과

명령:

```
LD_LIBRARY_PATH=/workspace/.debs/root/usr/lib/x86_64-linux-gnu:/workspace/.debs/root/lib/x86_64-linux-gnu:/workspace/.debs/root/usr/lib/x86_64-linux-gnu/pulseaudio \
QT_QPA_PLATFORM=offscreen /workspace/.venv-test/bin/python -m unittest discover -s tests -v
```

- 결과: **166개 중 165개 통과, 실패 1개, 스킵 0개**.
  - 실패 1개는 v0.8·v0.9와 같은 `test_v02.Editor.test_waveform_decode_and_seek`입니다.
    이 컨테이너에는 QMediaPlayer 백엔드가 없어 재생 위치가 0으로 남습니다(`Failed to initialize QMediaPlayer "Not available"`).
    코드 문제가 아니며 Windows 실기에서는 통과하던 검사입니다.
  - v0.9 기준선(같은 컨테이너): 131개 중 130개 통과. 이번에 테스트 35개가 늘었습니다(`tests/test_stage5.py`).
- PySide6 없이 `python3 -m unittest discover -s tests`: 147개 중 29개 통과, 117개 스킵, 오류 1개.
  오류는 `test_stage2` 모듈 import 오류로 v0.8 3단계 커밋에서도 동일하게 발생합니다(환경 문제, 이번 변경과 무관).
  이번에 추가한 `test_stage5`는 PySide6가 없으면 모듈이 정상 import되고 35개가 모두 스킵됩니다.
- `python3 -m py_compile main.py diagnose.py lyricsync/*.py tests/*.py` 통과.

## 회귀 확인 (기본값 픽셀 동일성)

- 30개 템플릿 × 5개 화면 크기 × 3가지 상태(가사 · 간주 · 줄바꿈/긴 가사), 배경 사진 포함 **450프레임**을
  이번 커밋과 v0.9(`0215062`) 양쪽에서 렌더링해 SHA-1을 비교했습니다: **450개 모두 일치**.
  `color_theme='template'`(기본), `title_size=36`(기본), `custom_accent=''`에서 화면이 v0.9와 완전히 같습니다.
- 14개 팔레트가 서로 다른 화면을 만드는지(픽셀 바이트 비교), 30개 템플릿 전부가 테마로 다시 칠해지는지 확인했습니다.

## 이번에 추가한 검사 (`tests/test_stage5.py`, 35개)

- **색 조합**: 기본값 `template`, 키가 없는 프로젝트는 `template`, 프리셋 14종의 라벨·`#rrggbb` 네 색·팔레트,
  잘못된 값(`rainbow`·`''`·`None`·`5`·`True`·리스트) 거부, `design_for`가 기본에서 카탈로그 항목을 그대로 돌려주는지,
  프리셋이 네 색과 팔레트만 덮고 `layout`·`style`은 건드리지 않는지, 런타임에 추가한 템플릿도 즉시 반영되는지.
- **픽셀**: 30개 템플릿 모두 `template`↔`cyber`에서 400픽셀 이상 달라짐, 밝은 프리셋(`mono`)이 어두운 템플릿 4종을
  실제로 밝히고 제목이 테마 글자색으로 그려지는지, 어두운 프리셋이 밝은 템플릿 4종을 어둡게 하는지,
  가사카드의 제목·현재 줄·패널이 밝은 팔레트로 바뀌는지, 배경 사진 덮개 색이 테마를 따르는지,
  14개 팔레트가 모두 다른 화면인지, 모든 템플릿 × 프리셋에서 글자/배경 대비(채널 합 90 이상)가 유지되는지.
- **커스텀 포인트 색**: `custom_accent` 기본 `''`, `#rrggbb`만 허용(소문자 정규화, `red`·`#fff`·`5`·`None` 거부),
  프리셋의 포인트 색만 덮고 배경·글자색은 유지, 실제 프레임에 그 색 픽셀이 생기는지, 대화상자 왕복·초기화.
- **제목 크기**: 기본 36, 16~100 정수만 허용(15·101·4.5·`'36'`·`True`·`None` 거부), 키 없는 프로젝트는 36,
  빈 제목이면 가수 줄이 움직이지 않는지.
  - 30개 템플릿 전부에서 16 → 36 → 64로 제목 글자의 **바운딩박스 높이와 너비가 단조 증가**하는지(픽셀 측정).
  - 100px에서 제목이 가사 영역까지 내려오지 않는지(7개 레이아웃), 아주 긴 제목도 프레임이 실패하지 않는지,
    화면 크기에 비례하는지(1280×720과 1920×1080의 제목 높이/화면 높이 비율 차이 0.02 이내).
  - 스튜디오 `frame_at()`이 `render_frame()`과 **바이트 단위로 같은 프레임**을 그리는지(테마+제목 크기 포함).
- **UI**: 색 조합 콤보 항목 순서 = `COLOR_THEMES`, 기본 `템플릿 기본 색`, 견본 픽스맵 생성, 선택 시 `read_options()`와
  `options_changed` 반영, 제목 크기 스핀박스 범위(16~100)와 값 반영, 저장된 프로젝트(테마·제목 크기·포인트 색) 복원,
  포인트 색 버튼 문구/초기화 버튼 상태, 테마를 바꾼 뒤에도 갤러리 카드가 그려지는지.
- **프로젝트/MP4**: `project.write`→`read` 왕복에서 세 키 유지, 키 없는 옛 프로젝트는 기본값,
  실제 MP4 프레임이 스튜디오가 그린 프레임과 평균 밝기 차 12 이내이고 팔레트도 테마 색인지.

## 시간 측정 (이 컨테이너, GPU 없음)

| 항목 | 값 |
|---|---|
| 10초 · 720p · 기본 설정 | 2.12초 (103KB) |
| 10초 · 720p · `emerald` + 제목 64px | 2.42초 (94KB) |

색 조합은 그리기 값만 바꾸므로 렌더링 비용이 사실상 같습니다(측정 차이는 인코더 편차).

## 미리보기 이미지

`downloads/lyrics-sync-previews/`에 생성했습니다(사용자에게 보여줄 용도).

- `07-색조합-비교.png` — 4개 템플릿(가사카드·미드나이트·정통 노래방·프리미어 포스터) × 7가지 색 조합
  (템플릿 기본 · 사이버 네온 · 로즈 골드 · 딥 오션 · 선셋 앰버 · 모노크롬 화이트 · 라벤더) + 포인트 색 직접 지정
- `08-제목크기-UI.png` — 제목 크기 16/36/64/100px 비교와, 새 컨트롤(제목 크기 스핀박스 · 색 조합 콤보 · 팔레트 견본 ·
  포인트 색 버튼)이 들어간 실제 비디오 스튜디오 화면

## 미검증 범위

- **Windows 실기 GUI**: 이 컨테이너에서는 offscreen 렌더링만 했습니다. 창 크기·한글 글꼴(Malgun Gothic)·
  색 조합 콤보의 드롭다운 느낌·`QColorDialog`(포인트 색 선택) 표시·실시간 미리보기 재생은 Windows에서 확인해야 합니다
  (QMediaPlayer 백엔드도 이 컨테이너에는 없습니다).
- **실제 사진 배경 + 밝은 팔레트**: 합성 단색 사진으로만 확인했습니다. 실제 인물/풍경 사진에서 밝은 테마의
  덮개 색이 어떤 느낌인지는 사용자가 조절해야 합니다.
- **제목 크기 상한의 레이아웃별 체감**: 100px에서 레이아웃에 따라 제목 상자가 더 커지지 못하고 글자가 상자에 맞춰
  줄어듭니다(가사카드·스펙트럼처럼 아래 공간이 좁은 레이아웃). 숫자상 한계는 테스트로 확인했지만,
  어느 값이 보기 좋은지는 취향이라 사용자가 정해야 합니다.
- 장편(3분 이상) 곡 전체를 FHD로 내보내는 시간·용량(무음 WAV·10초로 측정).

# 원클릭 설치 · 자동 업데이트 검증 기록

검증일: 2026-12-13. Linux 컨테이너 / Python 3.12 / PySide6 6.12.1(offscreen, 로컬에 푼 Qt 라이브러리) / FFmpeg·ffprobe.
업데이터는 Python 3.11에서도 돌도록 표준 라이브러리만 사용하지만, 이 컨테이너에는 3.11이 없어 3.12로 실행했습니다.

## 실행 결과

- `python -m pytest tests/test_updater.py -q`: **13 passed, 12 subtests passed**.
- `python -m pytest tests -q`: **178 passed, 1 failed, 517 subtests passed**.
  - 실패 1개는 기존 환경 문제인 `test_v02.Editor.test_waveform_decode_and_seek`입니다(`Failed to initialize QMediaPlayer "Not available"`). 이번 변경과 무관하며 Windows에서는 통과하던 테스트입니다.
- `python -m py_compile updater.py main.py diagnose.py lyricsync/*.py tests/*.py`: 통과.
- 모든 `.bat` 9개: ASCII, CRLF, 첫 줄 `@echo off` 정적 검사 통과.
- 실제 GitHub API·ZIP으로 임시 폴더에서 끝까지 업데이트 1회 성공(0f5e06d9, `README.md`만 최신 GitHub 내용으로 교체, `updater.py`/`update.bat`은 ZIP에 없어 그대로 남음). 사용자 파일 보존은 단위 테스트로 확인했습니다.

## 요구된 테스트 표

| 구분 | 테스트 | 확인한 것 | 결과 |
|---|---|---|---|
| 정상 1 | `test_normal_update_replaces_code_and_keeps_user_files` | 새 SHA 감지 → `main.py`·`lyricsync/*.py`·`README.md` 교체, 새 모듈 추가. `.venv`의 `python.exe`, `song.json`, `output/render.mp4`, `projects/*.lrc`, 사용자 `projects/notes.bat`은 바이트 그대로. `.app_version` SHA 갱신. pip 미실행 | 통과 |
| 정상 2 | `test_requirements_change_installs_only_changed_file` | `requirements-ui.txt`만 바뀐 ZIP → `_run_pip`이 `requirements-ui.txt`로 1회만 호출. AI는 미설치 상태라 `requirements-ai.txt`가 바뀌어도 호출 안 함. 두 파일의 새 해시가 `.app_version`에 기록됨 | 통과 |
| 예외 1 | `test_offline_and_rate_limited_keep_current_version` | (a) 닫힌 포트(오프라인) (b) GitHub 403 (c) API 지연 1.5초 + 0.2초 타임아웃 — 세 경우 모두 반환 0, `main.py`와 SHA 그대로, 예외 없음 | 통과 |
| 예외 2 | `test_corrupt_zip_leaves_everything_untouched` | `PK\x03\x04`로 시작하는 가짜 ZIP → 코드·버전 무변경, `*.new`·`.~*` 임시 파일 없음, pip 미실행 | 통과 |
| 예외 3 | `test_all_batch_files_are_ascii_and_crlf` | 루트의 모든 `.bat`(한글 파일명 포함 9개)이 순수 ASCII, CRLF만 사용(홑 LF/홑 CR 없음), `@echo off`로 시작 | 통과 |

## 추가로 넣은 검사 (같은 파일)

| 테스트 | 확인한 것 | 결과 |
|---|---|---|
| `test_ai_requirements_install_only_when_ai_was_opted_in` | `.venv/ai-installed.ok`가 있을 때만 `requirements-ai.txt` pip 실행 | 통과 |
| `test_record_keeps_the_existing_sha_and_stores_hashes` | `--record`가 설치된 SHA는 건드리지 않고 requirements 해시만 기록(ZIP이 최신 커밋보다 오래돼도 첫 업데이트를 건너뛰지 않음) | 통과 |
| `test_first_update_without_version_file_installs_ui_requirements` | `.app_version`이 없는 기존 설치의 첫 업데이트는 UI requirements를 한 번 설치(기준선 없음) | 통과 |
| `test_unsafe_zip_path_is_rejected` | ZIP 안의 `../evil.txt`를 거부하고 앱 폴더 밖에 파일을 만들지 않음 | 통과 |
| `test_locked_code_file_rolls_back_whole_update` | `main.py` 쓰기가 `PermissionError` → 이미 바꾼 `lyricsync/__init__.py` 복원, 새 파일 제거, SHA 유지 | 통과 |
| `test_locked_batch_is_saved_as_new_for_next_update` | `run.bat` 잠금 → `run.bat`은 그대로, `run.bat.new` 저장, 코드 업데이트와 SHA 기록은 완료 | 통과 |
| `test_pending_batch_is_applied_by_a_later_run` | 다음 실행에서 `run.bat.new`가 `run.bat`으로 적용되고 `.new`가 사라짐 | 통과 |
| `test_one_click_entry_points_exist` | `setup_and_run.bat`에 Python 3.11·FFmpeg winget 명령과 `updater.py --record`, `run.bat`에 `--quick`·`--skip-bat run.bat`, `update.bat`에 업데이터 호출, 래퍼가 `setup_and_run.bat` 호출 | 통과 |

네트워크는 `127.0.0.1`의 `ThreadingHTTPServer`가 GitHub API·ZIP 응답을 대신했고, `pip`는 `updater._run_pip`을 모킹해 실제 설치를 하지 않았습니다.

## 미검증 범위

- 실제 Windows 11 `cmd.exe`(cp949 콘솔)에서의 더블클릭 실행. 정적 검사만 했습니다.
- 실제 `winget install`(Python 3.11, Gyan.FFmpeg)과 설치 후 경로 탐색·`ffmpeg\bin` 복사.
- Windows에서 실행 중인 `.bat`의 `os.replace` 잠금 동작. 잠기면 `.new`로 남기는 경로를 코드로만 확인했습니다.
- 관리자 권한이 필요한 환경, 공백·한글 경로에서의 실제 실행.
- 첫 실행 시 PySide6 다운로드 시간, AI 패키지 대용량 다운로드.

# v0.11 검증 기록 (고퀄리티 신규 템플릿 6종 · 4:5 세로 크기)

검증일: 2026-12-15. Linux 컨테이너 / Python 3.12 / PySide6 6.8.3(offscreen) / FFmpeg 9.x.
컨테이너에 Malgun Gothic이 없어 미리보기 이미지는 `NanumGothic`(Regular/Bold 등록)으로 그렸습니다(앱 기본값은 Windows의 Malgun Gothic).
Qt 라이브러리는 `/workspace/tmp/sysroot/usr/lib/x86_64-linux-gnu`(+`/pulseaudio`)를 `LD_LIBRARY_PATH`로 연결했습니다.

## 실행 결과

명령:

```
LD_LIBRARY_PATH=/workspace/tmp/sysroot/usr/lib/x86_64-linux-gnu/pulseaudio:/workspace/tmp/sysroot/usr/lib/x86_64-linux-gnu \
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

- 결과: **206개 중 205개 통과, 실패 1개, 스킵 0개**.
  - 실패 1개는 v0.8·v0.9·v0.10과 같은 환경 문제 `test_v02.Editor.test_waveform_decode_and_seek`입니다.
    이 컨테이너에는 QMediaPlayer 백엔드가 없어 재생 위치가 0으로 남습니다(`Failed to initialize QMediaPlayer "Not available"`).
    v0.11 변경 전 커밋(`0e057bd`)을 그대로 클론해 같은 검사를 돌려 **동일하게 실패**하는 것을 확인했습니다(코드 문제 아님).
  - v0.10 기준선(같은 컨테이너): 166개 중 165개 통과. 이번에 27개가 늘었습니다(`tests/test_stage6.py`).
- `python3 -m py_compile main.py diagnose.py lyricsync/*.py tests/*.py` 통과.

## 회귀 확인 (기존 30개 템플릿 픽셀 동일성)

- 30개 템플릿 × 5개 화면 크기 × 3가지 상태(가사 · 간주 · 줄바꿈/긴 가사), 배경 사진 포함 **450프레임**을
  이번 트리와 `0e057bd` 클론에서 각각 렌더링해 SHA-1을 비교했습니다: **450개 모두 일치, diff 0줄**.
  `line_index`를 추가했지만 기본값이 0이고 기존 렌더러는 이 값을 읽지 않으므로 화면이 완전히 같습니다.

## 정상 2 / 예외 3 (비개발자 디렉터 검증 프로토콜)

| 구분 | 테스트 | 확인한 것 | 결과 |
|---|---|---|---|
| 정상 1 | `test_every_new_template_renders_in_every_ratio` 등 `EveryNewTemplateHoldsUp` 5개 | 신규 6종 × 4개 비율(16:9·9:16·1:1·4:5) 렌더링, 13개 색 조합 전수 재칠(각 300px 이상 변화), 배경 어둡기 0/85 반응, 제목 16/100px + 아주 긴 제목, 제목 크기 증가(픽셀 바운딩박스) | 통과 |
| 정상 2 | `RealKaraokeRows` 8개 | 짝수 줄은 윗줄(왼쪽)·홀수 줄은 아랫줄(오른쪽)에서 채워짐, 다음 가사가 반대 줄에 대기, 간주에는 곧 부를 줄이 그 줄 자리에서 대기, `segment_plan`의 `line_index` 값, 스튜디오 `frame_at()`과 `render_frame()`의 **바이트 단위 동일 프레임**, 신규 6종이 `_draw_footer`(하단 진행 바)를 호출하지 않음 | 통과 |
| 예외 1 | `test_an_audio_only_project_renders_every_new_template` | 배경 사진이 없는 오디오 전용 상태에서 6종 × 4개 비율 모두 렌더링(빈 화면 아님, 평균 밝기 6 이상) | 통과 |
| 예외 2 | `GlassPlayerBlur` 4개 | 같은 사진·크기는 **같은 블러 객체 재사용**, 다른 크기는 새 블러, 캐시 3개 제한(8가지 크기로 확인), 24프레임 연속 렌더에서 캐시 항목 1개 유지 + 프레임당 0.35초 미만 | 통과 |
| 예외 3 | `test_a_long_lyric_is_wrapped_or_shortened_never_dropped` 외 `NewTemplateExceptions` 5개 | 200자 이상 한국어·일본어·영어 가사를 6종 × 4개 비율에서 렌더링(프레임 실패 없음, 가사가 사라지지 않음), 두 줄 가사, 이웃 가사 없는 정지 프레임, 잘못된 `line_index`(-3·999·None·'x') 클램프 | 통과 |

## 취약 지점 3곳과 보완

1. **블러를 프레임마다 계산하면 30fps가 무너짐** → `blurred_picture()`가 이미지 cacheKey + 크기로 결과를 캐시(최대 3개)하고,
   테스트가 캐시 항목 수와 프레임당 시간(0.35초 미만)을 검사합니다.
2. **아주 긴 가사에서 `draw_fitted`/`draw_karaoke`가 `ValueError`로 프레임을 실패시킴** → 신규 템플릿은
   `draw_text_safe`·`draw_karaoke_safe`·`draw_sung_line`(한 줄 축소 + `…` 말줄임)을 쓰도록 하고, 실제로 200자 가사 3개 언어 ×
   6종 × 4비율을 렌더링해 실패 0을 확인했습니다. (검증 중 `lpplayer` 1:1에서 실제로 실패해 이 경로로 고쳤습니다.)
3. **`line_index`가 미리보기와 내보내기 중 한쪽에만 전달되면 화면이 달라짐** → `segment_plan`이 줄 번호를 계산해
   `video_dialog.frame_at`과 `_encode_attempt`가 같은 값을 넘기고, 테스트가 두 프레임을 바이트로 비교합니다.

## 실제 MP4 확인 (`scripts/stage6_export_check.py`)

4.5초 무음 WAV + 배경 사진으로 신규 6종을 실제 인코딩하고 ffprobe로 확인했습니다(모두 1280×720, `30/1`, 135프레임).

| 템플릿 | 파일 크기 | 프레임 |
|---|---|---|
| `realkaraoke` | 49,791 B | 135 |
| `glassplayer` | 62,855 B | 135 |
| `lpplayer` | 66,826 B | 135 |
| `bokeh` | 109,791 B | 135 |
| `ink` | 73,745 B | 135 |
| `letterbox` | 50,225 B | 135 |

## 미리보기 이미지

`screenshots/new-templates/`에 27개를 저장했습니다(사용자에게 보여줄 용도).

- `contact-sheet-6.png` — 신규 6종 16:9 한 장 요약, `contact-sheet-4x5.png` — 6종 4:5 세로 요약
- `<템플릿>-16x9.png`, `<템플릿>-4x5.png` — 6종 각각, `<템플릿>-9x16.png` — 실전 노래방 · 글래스 플레이어 · LP · 레터박스
- `realkaraoke-odd-line.png` — 홀수 줄(아랫줄 오른쪽)에서 채워지고 다음 줄이 윗줄에 대기하는 장면
- `glassplayer·bokeh·ink-no-photo.png` — 배경 사진 없는 상태
- `glassplayer-theme-sunset.png`, `ink-theme-cyber.png`, `lpplayer-theme-lavender.png` — 색 조합 적용
- `realkaraoke-mp4-frame.png`, `glassplayer-mp4-frame.png` — 실제 MP4에서 뽑은 프레임

## 미검증 범위

- Windows 실기(Malgun Gothic, 실제 GPU/NVENC), 실제 곡 음원으로의 장시간 렌더링.
- 이 컨테이너에는 QMediaPlayer 백엔드가 없어 실시간 싱크 미리보기의 **재생**은 확인하지 못했습니다(프레임 경로는 바이트 비교로 확인).

# v0.12 검증 기록 — LP 판 느린 회전 · 앨범 이미지가 판에 붙어 함께 회전

검증일: 2026-12-16. Linux 컨테이너 / Python 3.12.16 / PySide6 6.12.1(offscreen) / FFmpeg 9.0.2.
사용자 요청: "싱크프로그램 봤는데 다좋은데 고급 lp라던가 이미지가 판에 붙어서 같이 돌아가야해 느리게"

## 실행 결과

- `QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests`: **225개 중 224개 통과, 실패 1개.**
  실패 1개는 기존 환경 문제인 `test_v02.Editor.test_waveform_decode_and_seek`입니다(`Failed to initialize QMediaPlayer "Not available"` — v0.8 기록부터 동일, 이번 변경과 무관).
- `python -m pytest tests`: **224 passed, 1 failed, 958 subtests passed** (같은 1건).
- `python -m pytest tests/test_disc_spin.py -v`: **19 passed, 44 subtests passed** (신규 파일, 아래 표).
- `python -m py_compile lyricsync/renderers.py tests/test_disc_spin.py`: 통과.

## 요구된 테스트 표

| 구분 | 테스트 | 확인한 것 | 결과 |
|---|---|---|---|
| 정상 1 | `DetailedLpSpin::test_three_moments_draw_three_different_turns` | `lpplayer` + 앨범 사진, t=0·2·5초의 라벨 원 안 픽셀이 세 쌍 모두 200곳 이상 다름(실제로 돌아감) | 통과 |
| 정상 1 | `DetailedLpSpin::test_the_lamp_sheen_rim_and_frame_stay_still` | 판 바깥 링(0.94~0.985R)과 판 밖 전체(톤암·제목·가사)에서 t=0과 t=5 프레임 차이 **0픽셀** — 조명 반사와 톤암이 제자리 | 통과 |
| 정상 2 | `TurntableSpin::test_the_label_turns_between_zero_and_two_seconds` | `vinylspin` + 앨범 사진, t=0과 t=2 라벨 원 안 150곳 이상 다름 | 통과 |
| 정상 2 | `TurntableSpin::test_the_record_itself_turns_too` | 판 가장자리의 회전 반사(glint)가 t=0과 t=2에서 이동 | 통과 |
| 예외 1 | `MissingPhotoOrTime::test_no_album_photo_draws_the_accent_label_and_it_turns` | 사진 없음(`ctx.picture is None`)에서 `lpplayer`·`vinylspin` 모두 크래시 없이 포인트 색 라벨이 그려지고, 회전 표시가 돌아감 | 통과 |
| 예외 2 | `MissingPhotoOrTime::test_a_still_frame_without_time_equals_the_first_frame` | `time`이 `None`·0·-2·`NaN`·`inf`일 때 첫 프레임(t=0)과 **바이트 동일** — 각도 0으로 안전하게 떨어짐 | 통과 |
| 예외 3 | `LabelFillsTheCircle::test_every_photo_shape_fills_the_label` | 사진 비율 1:1·16:9·9:16·4:5 × 두 템플릿: 라벨 원 가장자리(0.86~0.95R)에 **빈 판이 비치는 픽셀 0곳** | 통과 |
| 예외 3 | `LabelFillsTheCircle::test_every_frame_size_keeps_the_label_centred` | 화면 비율 16:9·9:16·1:1·4:5 × 두 템플릿: 라벨 원이 꽉 차고 스핀들이 라벨 중심에 옴 | 통과 |

## 추가로 넣은 검사 (같은 파일)

| 테스트 | 확인한 것 | 결과 |
|---|---|---|
| `SpinAngle::test_one_turn_takes_twenty_seconds` | `SPIN_DEGREES_PER_SECOND = 18.0` — 5s=90°, 10s=180°, 20s=0°(한 바퀴) | 통과 |
| `SpinAngle::test_each_frame_moves_less_than_a_degree` | 30fps 300프레임에서 프레임 간 각도 차가 모두 1° 미만(0.6°) — 끊김 없이 부드러움 | 통과 |
| `SpinAngle::test_missing_or_odd_time_is_the_start_of_the_song` | 숫자가 아닌 문자열 등은 0°, 파싱되는 값은 그대로 사용 | 통과 |
| `DetailedLpSpin::test_the_surface_marks_turn_under_the_light` | 동심원 음구만으로는 회전이 안 보이므로 넣은 판 표면 스크래치가 실제로 돌아감 | 통과 |
| `DetailedLpSpin::test_the_spindle_hole_stays_crisp_on_top` | 스핀들 구멍(중심 2.8%R)은 라벨 위에서 픽셀 변화 0 — 회전해도 뭉개지지 않음 | 통과 |
| `DetailedLpSpin::test_the_label_photo_is_scaled_once_and_the_cache_stays_small` | 같은 사진·라벨 크기는 같은 객체 재사용, 캐시는 `LABEL_COVER_KEEP(3)` 이하 | 통과 |
| `TurntableSpin::test_both_record_templates_use_the_same_clock` | `lpplayer`·`vinylspin`·`vinyl` 모두 어떤 시각에도 프레임이 그려짐(`vinyl`은 판이 없는 사진 패널) | 통과 |
| `MissingPhotoOrTime::test_a_very_large_moment_does_not_overflow` | t=999999.9초에서도 프레임 실패 없음 | 통과 |
| `SpinningVideoPaths::test_the_studio_preview_turns_with_the_playback_clock` | `VideoDialog.frame_at(0.1)`과 `frame_at(2.1)`의 라벨이 다름 — 실시간 미리보기가 재생 시계를 넘겨 회전 | 통과 |
| `SpinningVideoPaths::test_the_exported_mp4_turns_the_label` | 실제 FFmpeg로 2초 MP4를 인코딩하고 0.15s·1.85s 프레임을 뽑아 라벨 원 안이 150곳 이상 다름 | 통과 |

## 렌더 성능 (720p, 1600×900 사진, 60프레임 최소값)

| 템플릿 | 변경 전(HEAD `12b88be`) | 변경 후 |
|---|---|---|
| `lpplayer` | 4.7 ms/프레임 | 4.2 ms/프레임 |
| `vinylspin` | 1.9 ms/프레임 | 2.2 ms/프레임 |

측정 오차 범위이며, 라벨 사진을 프로젝트당 1회만 축소해 캐시하므로 회전이 렌더 시간을 늘리지 않습니다.

## 미리보기 이미지

`screenshots/lp-spin/` (작업 컨테이너 경로, 사용자에게 보여줄 용도)

- `lpplayer-0s.png`·`lpplayer-3s.png`·`lpplayer-6s.png` — 고급 LP 16:9 전경(앨범 사진 = 沈默 커버)
- `lpplayer-label-row.png` — 같은 라벨 확대를 t=0·3·6초로 나란히(회전 확인용), 낱장 `lpplayer-label-{0,3,6}s.png`
- `lpplayer-spin.gif` — 4초(10fps) 회전, `lpplayer-spin-6s.mp4` — 6초 720p 30fps 영상
- `vinylspin-0s.png`·`vinylspin-3s.png`, `vinylspin-label-row.png` — LP 턴테이블
- `lpplayer-nophoto-row.png` — 앨범 사진이 없을 때 포인트 색 라벨 + 회전 표시
- `label-ratios.png` — 1:1·16:9·9:16·4:5 사진에서 라벨 원이 비지 않는지(낱장 `ratio-*.png`)

## 미검증 범위

- Windows 실기(Malgun Gothic 글꼴, 실제 GPU/NVENC)에서의 재생·인코딩. 이 컨테이너는 offscreen 렌더링만 했습니다.
- 실시간 미리보기의 **음원 재생 위치** 연동(`QMediaPlayer`): 이 컨테이너에는 백엔드가 없어 `frame_at(moment)` 경로만 확인했습니다. 재생이 멈춰도 `clock_position()` 폴백으로 시계가 흐르므로 회전 자체는 확인됩니다.
- 판 회전 속도를 사용자가 조절하는 설정(이번 요청에는 없음). 필요하면 `SPIN_DEGREES_PER_SECOND` 하나로 조정됩니다.
