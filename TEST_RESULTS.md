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

