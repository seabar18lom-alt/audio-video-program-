# v0.8 3단계 변경 내역

2단계(실제 음성 파형 · 30fps rawvideo · 실시간 미리보기) 위에 **NVENC 하드웨어 가속 옵션**과 **렌더러 구조 분리**를 올렸습니다. 1·2단계 기능과 기존 20개 템플릿, 프로젝트 파일 형식은 그대로입니다. 유료 API·추가 패키지 없이 PySide6 · FFmpeg · 표준 라이브러리만 씁니다.

## 1. NVENC 하드웨어 가속 옵션 (`lyricsync/video.py`, `lyricsync/video_dialog.py`)

### 저장되는 설정

- `DEFAULTS`에 `encoder='auto'`를 추가했습니다. 값은 `'auto'` · `'cpu'` · `'nvenc'` 세 가지이며 `ENCODERS`/`ENCODER_LABELS`가 UI 문구를 함께 가집니다.
- `settings()`는 이 값을 검증하고, **키가 없는 2단계 프로젝트 dict는 자동으로 `'auto'`로 읽습니다**(`for key in result` 루프가 기본값을 채우는 기존 방식 그대로). 즉 예전 프로젝트를 열어도 실패하지 않고, 다시 저장하면 `encoder`가 함께 기록됩니다.
- 프로젝트 파일 형식(version 1/2)은 바꾸지 않았습니다. `project.validate()`는 `video` dict의 `background` 문자열만 확인하므로 새 키가 그대로 왕복합니다.

### 검출

- `has_nvenc(ffmpeg_path=None)`: `ffmpeg -hide_banner -encoders` 출력에서 `h264_nvenc` 인코더 줄이 있는지 봅니다(`^\s*V\S*\s+h264_nvenc\b`, 디코더 이름이나 다른 문자열은 걸리지 않음). FFmpeg 경로별로 결과를 캐시해 창을 열 때마다 프로세스를 띄우지 않습니다. FFmpeg가 없거나, 실행 실패·시간 초과(20초)면 `False`.
- 검출은 **빌드만** 봅니다. GPU/드라이버가 없어도 목록에는 남아 있을 수 있기 때문에, 실제 초기화 실패는 아래 폴백이 처리합니다.

### 인코딩

- `encoder_args(encoder)`:
  - `cpu` → `-c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p` (2단계와 완전히 동일)
  - `nvenc` → `-c:v h264_nvenc -preset p5 -tune hq -rc vbr -cq 20 -b:v 0 -pix_fmt yuv420p` (CPU의 CRF 20과 비슷한 화질을 목표로 하는 상수 품질 VBR)
  - 오디오·`+faststart`·`-t`·rawvideo 입력 옵션은 두 경우 모두 그대로입니다.
- `encoder_plan(encoder, ffmpeg_path)`가 실제 시도 순서를 만듭니다: `cpu` → `['cpu']`, `nvenc` → `['nvenc']`, `auto` → NVENC가 있으면 `['nvenc', 'cpu']`, 없으면 `['cpu']`.

### `auto` 폴백과 `nvenc` 전용 오류

- `export_video()`는 스테이징 폴더에서 **인코더별로 한 번씩** 인코딩을 시도합니다(`_encode_attempt()`로 분리). NVENC가 열리지 않아 실패하면 그 시도의 `video.mp4`를 지우고 CPU로 다시 그립니다. 그래서 **RTX 3060에서 만든 프로젝트를 GPU 없는 노트북에서 열어도 그대로 저장**됩니다.
- 폴백이 일어나면 진행 메시지가 `NVENC를 시작하지 못해 CPU 인코딩으로 전환합니다`로 바뀌고, 이어서 `프레임 렌더링 중 · CPU`가 표시됩니다.
- `nvenc`를 직접 고른 경우에는 조용히 넘어가지 않습니다. FFmpeg 빌드에 인코더가 없으면 인코딩을 시작하기 전에 `ValueError`로 "NVENC 인코더를 사용할 수 없습니다 … 자동 또는 CPU로 바꿔 주세요"를 알려 주고, 빌드에는 있지만 GPU 초기화가 실패하면 `RuntimeError`에 FFmpeg 원문과 함께 `NVENC를 초기화하지 못했습니다. NVIDIA 드라이버와 GPU를 확인하거나 인코더를 "자동" 또는 "CPU"로 바꿔 주세요.`를 덧붙입니다. 두 경우 모두 기존 출력 파일은 그대로 남습니다.
- 진행률은 재시도해도 뒤로 가지 않도록 `report()` 래퍼로 감쌌습니다(0→100 단조 증가, 마지막 100). 취소·실패 시 원본 보존, 성공 시에만 `os.replace`로 원자적 교체, `errors.txt` 계약도 그대로입니다.

### 영상 스튜디오 UI

- 세부 설정의 **영상 비율** 줄 오른쪽에 **인코더** 콤보박스를 넣었습니다(자동 / CPU · libx264 / GPU · NVENC). 목록은 `video.ENCODERS`·`ENCODER_LABELS`에서 만들고, 저장된 값으로 복원합니다.
- 선택을 바꾸면 툴팁과 상태 문구로 설명합니다. 이 FFmpeg에 NVENC가 없으면 "이 컴퓨터에서는 NVENC를 사용할 수 없습니다. 자동 또는 CPU를 권장합니다."를 보여 줍니다.
- `MP4 저장`을 누를 때 `nvenc`를 골랐는데 인코더가 없으면 저장 파일 대화상자를 열기 전에 경고창으로 알려 줍니다.

## 2. 렌더러 구조 분리 (`lyricsync/renderers.py` 신설, `lyricsync/video.py` 정리)

- 824줄이던 `video.py`에서 그리기 코드를 `renderers.py`로 옮겼습니다. `video.py`는 타임라인 · 파형 분석 · 인코딩 · 설정만 남았습니다.
- `RENDERERS` 딕셔너리와 `register_renderer(layout_key, fn)`(데코레이터 `@register_renderer('key')` 형식도 지원)로 **템플릿 카탈로그의 `layout` 키 하나당 렌더러 하나**를 등록합니다. 기본 등록: `center` · `frame` · `left` · `bottom` · `poster` · `split` · `lyricscard`.
- `RenderContext` dataclass가 한 프레임에 필요한 것을 모두 넘깁니다: `painter` · `width` · `height` · `options` · `design` · `picture` · `text` · `progress` · `adjacent` · `words` · `time` · `spectrum` · `transition`, 그리고 계산 프로퍼티 `w` · `h` · `scale` · `layout` · `style` · `light` · `ink` · `accent` · `opacity`.
- `renderer_for(layout_key)`는 등록되지 않은 layout이면 `center`로 폴백합니다. 그래서 카탈로그에 새 layout을 넣고 렌더러를 아직 안 붙여도 프레임이 깨지지 않습니다.
- 글자 맞춤·노래방 채움·막대·페이드 같은 공용 그리기 함수(`draw_fitted`, `fit_lyric`, `draw_karaoke`, `karaoke_fraction`, `frame_fill`, `transition_alpha`, `bar_values`, `draw_bars`)와 `LYRIC_*`·`FADE_*` 상수는 `renderers.py`로 옮기고 `video`에서도 그대로 import되게 두었습니다. 기존 코드와 테스트가 `video.draw_karaoke`처럼 쓰던 경로가 그대로 동작합니다.
- `render_frame(text, options, picture=None, progress=0.0, adjacent=None, words=None, time=None, spectrum=None, transition=1.0)`의 시그니처·기본값은 바꾸지 않았습니다. 내부에서 `CATALOG[template]['layout']`으로 렌더러를 찾아 호출할 뿐입니다.
- 새 연출(파티클, 3D 가사 모션, 셰이더 등)을 넣는 방법:

```python
# lyricsync/renderers.py 또는 새 모듈
from lyricsync.renderers import RenderContext, register_renderer

@register_renderer('particles')
def render_particles(context: RenderContext):
    p = context.painter
    # context.text, context.progress, context.time, context.spectrum ...
    p.fillRect(...)
```

  템플릿 카탈로그에 `layout='particles'`인 항목을 추가하면 `render_frame`이 자동으로 그 렌더러를 씁니다. 기존 20개 템플릿 코드는 건드릴 필요가 없습니다.
- **화면 동일성 검증**: 2단계 커밋(`c55fe1d`)의 `video.py`와 새 코드로 20개 템플릿 × 5개 화면 크기 × 3가지 상태(가사 있음/간주/줄바꿈 + 파형·페이드 조합) **300프레임을 렌더링해 픽셀 바이트를 비교했고, 300개 모두 일치**했습니다.

## 3. 테스트 (`tests/test_stage3.py` 29개)

- 인코더 설정: 기본 `auto`, 세 값 허용, 잘못된 값 거부, **키 없는 2단계 프로젝트 → `auto`**, 프로젝트 왕복 저장·불러오기.
- 검출: `h264_nvenc`가 있는 빌드/없는 빌드/비슷한 이름의 디코더 구분, FFmpeg 경로별 1회만 호출, 실행 실패·시간 초과 시 `False`, 실제 FFmpeg에서 bool 반환.
- 인코딩 인자·계획: CPU는 2단계 libx264 설정 유지, NVENC는 `-cq 20 -b:v 0`, `auto`가 NVENC 유무에 따라 `['nvenc','cpu']`/`['cpu']`.
- 폴백(모의): NVENC 시도 실패 → CPU로 저장, 호출 순서 `['nvenc','cpu']`, 진행률 단조 증가·100 도달, 전환 메시지.
- 폴백(실제 FFmpeg): `h264_nvenc`만 거부하는 스텁 FFmpeg로 `auto`가 CPU로 저장한 MP4가 h264 · 1280×720 · 30fps인지 ffprobe로 확인. `nvenc` 강제 시 원본 보존과 안내 메시지, `cpu` 선택 시 시도 1회.
- 렌더러 레지스트리: 20개 템플릿의 모든 layout이 등록되어 있는지, `render_frame` 시그니처 고정, 새 렌더러 등록 즉시 사용(빨강 사각형 픽셀 확인 + `RenderContext` 전달값 확인), 미등록 layout의 center 폴백, 잘못된 등록 인자 거부, 데코레이터 형식, 특정 layout만 교체했을 때 다른 템플릿은 그대로인지, 20개 템플릿 × 5개 크기 렌더링.
- 다이얼로그: 콤보 목록·기본값 `auto`, `nvenc` 선택 시 저장·시그널, 저장값 복원, 2단계 설정 열기, NVENC 불가 시 저장 대화상자 없이 경고.

## 4. 측정 (이 컨테이너, GPU 없음)

- 10초 · 720p · `ytlyrics`: `cpu` 1.90초, `auto` 2.42초. 차이 약 0.5초는 NVENC 시도가 열리지 않고 CPU로 다시 시작하는 비용입니다. 곡 한 곡 렌더링(수 분)에 비하면 작고, 드라이버를 나중에 설치해도 앱을 다시 켜지 않고 다음 내보내기에서 GPU를 다시 시도합니다.
- 10초 · FHD · `cpu`: 5.23초.
- 이 컨테이너의 FFmpeg는 `h264_nvenc`를 목록에 가지고 있지만 NVIDIA GPU/드라이버가 없어 `Cannot load libcuda.so.1`로 실패합니다. 그래서 **폴백 경로는 실제로 검증했고, GPU에서의 실제 NVENC 인코딩은 검증하지 못했습니다.**

## 5. 확인이 필요한 부분

- RTX 3060 + NVIDIA 드라이버 환경에서 `nvenc` 선택 시 실제 GPU 인코딩이 되는지, 화질(`-cq 20`)과 속도, 4분 FHD 곡에서의 VRAM 사용량은 Windows에서 확인해야 합니다.
- NVENC는 `yuv420p`만 쓰므로 2단계와 같은 픽셀 형식입니다. 세로 FHD·정사각 크기에서도 같은 옵션을 씁니다.
- `auto`는 매 내보내기마다 GPU를 한 번 시도합니다(캐시하지 않음). 드라이버를 설치한 뒤 앱을 재시작하지 않아도 되게 하려는 선택입니다.
