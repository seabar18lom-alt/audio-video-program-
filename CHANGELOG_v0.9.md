# v0.9 — 노래방 글자 채움 · 배경 어둡기 · 템플릿 카테고리 · 가사 이어짐

작업일: 2026-12-12. 기준: `main` `58983fc` (v0.8 3단계).

사용자가 앱을 직접 실행해 보고 요청한 네 가지를 반영했습니다.

## 1. 노래방 가사 글자 자체가 채워집니다

- **문제**: `ytlyrics`(가사카드)만 현재 줄 글자가 채워졌고, `neon`·`nightline`·`mint`·`filmframe` 같은 노래방 계열은 가사 글자는 그대로인 채 맨 아래 진행 바만 채워졌습니다.
- **수정**: `renderers.draw_karaoke_outlined()`를 추가해 글자를 `QPainterPath`로 그립니다. 아직 부르지 않은 부분은 외곽선 + 흐린 기본색, 부른 부분은 강조색으로 클립해 채웁니다. 채움량은 기존과 같은 `frame_fill(progress, words, time)`이라 단어 타임스탬프가 있으면 단어 단위로 멈추고 이어집니다.
- `_draw_lyric_line()`이 `style == 'karaoke'`인 모든 템플릿에서 이 함수를 씁니다. 하단 진행 바(`_footer`)도 같은 값(`ctx.fill`)을 쓰도록 통일했습니다.
- 카드 레이아웃(`lyricscard`)은 기존 `draw_karaoke`를 그대로 씁니다(외곽선이 필요 없음).

## 2. 배경 이미지 어둡기(%) 옵션

- `video.DEFAULTS['dim'] = 40`, `video.settings()`가 0~90 정수만 허용하고 `dim` 키가 없는 이전 프로젝트는 40으로 읽습니다.
- `renderers.dim_alpha(options)`가 유일한 기준입니다. `_draw_plate()`의 사진 덮개(예전 `alpha 180/210`)와 `_render_lyricscard()`의 덮개(예전 `alpha 175`)가 모두 이 값을 씁니다. 어두운 테마는 검정, 라이트 테마는 크림색 덮개입니다.
- 영상 스튜디오 폼에 **배경 어둡기** 슬라이더(0~90, 5단계)와 % 라벨을 추가했습니다. 값은 미리보기·실시간 미리보기·MP4·프로젝트 JSON에 그대로 저장됩니다.

## 3. 템플릿 카테고리 재정리 + 템플릿 확충

- `STYLES`를 5계열로: `karaoke`(노래방) · `lyriccard`(가사카드) · `visualizer`(파형 · 플레이어) · `fade`(기본 자막) · `motion`(타이포). 스튜디오 위쪽 타일이 이 순서로 나오고, 고른 계열의 템플릿만 카드로 보입니다.
- `template_catalog.FAMILIES`가 계열별 템플릿 키 목록입니다(표시 순서 = 카탈로그 순서).
- 키 호환성: 기존 20개 키는 그대로이고 `STYLE_MAP`/`CATALOG`의 layout·색상·라벨도 유지했습니다. `ytlyrics`·`ytsoft`의 계열만 `fade`/`karaoke`에서 `lyriccard`로 옮겼습니다(레이아웃이 lyricscard이므로 렌더링 결과는 같습니다). 이전 `fades` 판정은 `style == 'fade'`만 보도록 바꿔 카드가 페이드아웃하지 않게 했습니다.
- 새 템플릿 10개(총 30개)와 새 레이아웃 8개:
  | 키 | 이름 | 계열 | 레이아웃 |
  |---|---|---|---|
  | `noraebang` | 정통 노래방 | karaoke | karaoke |
  | `singalong` | 싱얼롱 듀얼라인 | karaoke | dualline |
  | `glow` | 네온 글로우 | karaoke | glow |
  | `ytcinema` | 유튜브 시네마 카드 | lyriccard | lyricscard |
  | `spectrum` | 스펙트럼 라인 | visualizer | spectrum |
  | `vinylspin` | LP 턴테이블 | visualizer | vinyl |
  | `cassette` | 카세트 테이프 | visualizer | cassette |
  | `rings` | 사운드 링 | visualizer | rings |
  | `focus` | 포커스 타이포 | motion | focus |
  | `subbar` | 시네마 자막 바 | fade | bottom |
- `noraebang`·`singalong`·`glow`는 2번의 채움을 쓰고, `spectrum`·`vinyl`·`cassette`·`rings`는 실제 음원 밴드 에너지(`analyze_spectrum`)를, `vinyl`·`cassette`는 재생 위치에 맞춰 회전합니다.

## 4. 가사카드의 끊김 제거 + 자연스러운 스크롤

- **문제**: 줄이 끝날 때 `transition_alpha`가 블록 전체를 0까지 페이드아웃해 가사가 사라졌고, 간주 구간에는 현재 줄이 비어 카드가 빈 채로 남았습니다.
- **수정**:
  - 가사카드 내보내기/미리보기에서 페이드아웃을 끕니다(`fades = style == 'fade'`). `render_frame(transition=...)`은 그대로 받아서 스틸 테스트·외부 호출 호환은 유지합니다.
  - `video.segment_plan()`이 간주 구간에 `upcoming`(다음 가사)과 `scroll`(슬라이드 필요 여부)을 붙입니다. 간주에는 다음 줄이 현재 줄 자리에 흐린 회색으로 대기하고, 마지막 가사 뒤에는 직전 가사를 유지합니다. 같은 줄이 세 번째 줄과 중복되지 않도록 그 자리는 비웁니다.
  - `_render_lyricscard()`는 `scroll` 0→1 동안 패널을 클립한 채 세 줄을 한 줄 높이만큼 아래에서 위로 이동시킵니다(`SCROLL_SECONDS = 0.38`).
  - 간주에서 이미 대기한 줄은 다시 슬라이드하지 않습니다(`scroll=False`).
- **미리보기 일치**: `video_dialog.frame_at()`이 `video.segment_plan()`/`frame_state()`/`preview_values()`를 그대로 써서 MP4와 같은 프레임을 그립니다(이전에는 자체 계산이라 간주 화면이 달랐습니다).

## 호환성

- `render_frame(text, options, picture, progress, adjacent, words, time, spectrum, transition)`에 `upcoming`, `scroll`, `gap`, `span`이 **기본값 있는 키워드**로 추가됐습니다. 기존 호출은 같은 결과입니다(테스트로 확인).
- `video.timeline()`은 손대지 않았습니다(간주 구간 자체는 그대로). 카드가 간주를 어떻게 그리는지만 바뀝니다.
- 프로젝트 `video` 설정에 `dim`이 추가됩니다. 이전 앱(v0.8 이하)은 모르는 키를 무시하므로 열 수 있습니다.

## 테스트

- `tests/test_stage4.py` 추가(21개): 어둡기 기본/검증/픽셀 변화, 노래방 7종 글자 채움(좌→우, 글자 높이만큼 변화), 기본 자막 불변, 정통 노래방 외곽선, 간주 대기/마지막 가사 유지/슬라이드 이동량/재슬라이드 방지, 계열별 카드 목록, 템플릿 키 호환, 어둡기 슬라이더, 미리보기-내보내기 일치, 실제 MP4 프레임 검사.
- 기존 테스트 중 의도적으로 바뀐 기대값만 수정했습니다: `test_catalog_v07`(템플릿 20→30, `ytsoft` 계열 lyriccard), `test_stage3`(카탈로그 개수·시그니처 검사를 "기존 계약 유지 + 선택 인자" 검사로), `test_video.test_real_mp4_streams_and_lyric_frames`(간주가 빈 화면이 아니라 다음 줄 대기 화면).
