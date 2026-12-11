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
