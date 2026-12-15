"""Template families: karaoke, lyric card, visualizer, subtitle and typography.

The catalog is grouped in families so the studio can show one clean list per
kind instead of one mixed list: every 노래방 template fills the lyric letters
themselves, every 가사카드 template puts the lyric beside artwork, every 파형
template reacts to the music, 기본 자막 stays quiet and 타이포 shouts.

The five families are also what the style row in the video studio shows, in
this order. Keys never change, so a project saved with an older version keeps
its exact template; only new keys are ever added.
"""
import re
STYLES = {
    'karaoke': ('노래방', '노래에 맞춰 글자 색이 채워짐'),
    'lyriccard': ('가사카드', '유튜브형 · 이전·현재·다음 가사'),
    'visualizer': ('파형 · 플레이어', '음악에 반응하는 비주얼'),
    'fade': ('기본 자막', '한 줄씩 읽기 편한 자막'),
    'motion': ('타이포', '큰 글자 중심의 연출'),
}

# Every identifier below stays valid for saved projects (v0.4 and later).
STYLE_MAP = {
    'midnight': 'fade', 'paper': 'fade', 'editorial': 'fade', 'spotlight': 'fade', 'cinema': 'fade',
    'neon': 'karaoke', 'nightline': 'karaoke', 'mint': 'karaoke', 'filmframe': 'karaoke',
    'noraebang': 'karaoke', 'singalong': 'karaoke', 'glow': 'karaoke',
    'vinyl': 'visualizer', 'gallery': 'visualizer', 'cover': 'visualizer', 'ocean': 'visualizer',
    'spectrum': 'visualizer', 'vinylspin': 'visualizer', 'cassette': 'visualizer', 'rings': 'visualizer',
    'ytlyrics': 'lyriccard', 'ytsoft': 'lyriccard', 'ytcinema': 'lyriccard',
    'glassplayer': 'lyriccard',
    'ember': 'motion', 'rose': 'motion', 'letter': 'motion', 'premiere': 'motion', 'credits': 'motion',
    'focus': 'motion', 'bokeh': 'motion',
    'subbar': 'fade', 'ink': 'fade', 'letterbox': 'fade',
    'realkaraoke': 'karaoke', 'lpplayer': 'visualizer',
}

# key, label, palette, layout, background, gradient, ink, accent
ENTRIES = [
    # ---------------------------------------------------------------- 기본 자막
    ('midnight', '미드나이트', 'dark', 'center', '#101723', '#20374a', '#f4f5f8', '#55d6bf'),
    ('paper', '페이퍼', 'light', 'center', '#f1eadf', '#f7f3eb', '#242c35', '#a9633b'),
    ('editorial', '에디토리얼', 'light', 'left', '#f5f3ed', '#ffffff', '#243044', '#527298'),
    ('spotlight', '스포트라이트', 'cinematic', 'center', '#17121c', '#493747', '#fff6ff', '#d0a2c5'),
    ('cinema', '시네마 자막', 'cinematic', 'bottom', '#101723', '#20374a', '#f4f5f8', '#55d6bf'),
    ('subbar', '시네마 자막 바', 'cinematic', 'bottom', '#0d1117', '#1c2836', '#f6f9ff', '#8fd3ff'),
    ('ink', '먹물 여백', 'light', 'ink', '#f2efe6', '#fbf8f0', '#23201c', '#8d6b4e'),
    ('letterbox', '시네마틱 레터박스', 'cinematic', 'letterbox', '#0b0d10', '#1c222b', '#f4f1ea', '#c8a86a'),
    # ---------------------------------------------------------------- 노래방
    ('neon', '네온 프레임', 'dark', 'frame', '#180e30', '#342059', '#f8f2ff', '#be92ff'),
    ('nightline', '나이트 라인', 'dark', 'bottom', '#101828', '#26344f', '#edf4ff', '#91baff'),
    ('mint', '민트 프레임', 'light', 'frame', '#e8f1e9', '#f5faf4', '#24483c', '#5c917c'),
    ('filmframe', '필름 프레임', 'cinematic', 'frame', '#171a1a', '#353d39', '#fff9df', '#d1bf80'),
    ('noraebang', '정통 노래방', 'dark', 'karaoke', '#141024', '#2b1f57', '#ffffff', '#ffd75e'),
    ('singalong', '싱얼롱 듀얼라인', 'dark', 'dualline', '#0e1a2b', '#1f3a5f', '#f4f9ff', '#62e0c0'),
    ('glow', '네온 글로우', 'dark', 'glow', '#0a0f1a', '#16243a', '#ffffff', '#7cc4ff'),
    ('realkaraoke', '실전 노래방', 'dark', 'realkaraoke', '#070d1a', '#16294a', '#ffffff', '#6ce0ff'),
    # ---------------------------------------------------------------- 가사카드
    ('ytlyrics', '유튜브 원형 아트 · 가사 강조', 'dark', 'lyricscard', '#15101b', '#32202c', '#ffffff', '#a4436c'),
    ('ytsoft', '유튜브 앨범아트 · 부드러운 가사', 'dark', 'lyricscard', '#101c2a', '#28425a', '#ffffff', '#4278ba'),
    ('ytcinema', '유튜브 시네마 카드', 'cinematic', 'lyricscard', '#12100e', '#2b211a', '#ffffff', '#e2b46a'),
    ('glassplayer', '글래스 플레이어', 'dark', 'glassplayer', '#0c1118', '#26313d', '#ffffff', '#8fd0ff'),
    # ---------------------------------------------------------------- 파형 · 플레이어
    ('vinyl', '바이닐', 'dark', 'split', '#16181b', '#303139', '#faf4e8', '#dfae69'),
    ('gallery', '갤러리', 'light', 'split', '#e8ecf1', '#f9fafb', '#23364a', '#6d89aa'),
    ('cover', '앨범 커버', 'cinematic', 'split', '#151e29', '#31485d', '#f0f6ff', '#88badb'),
    ('ocean', '딥 오션', 'dark', 'left', '#061e2b', '#123f52', '#ebfaff', '#54cde1'),
    ('spectrum', '스펙트럼 라인', 'dark', 'spectrum', '#070c14', '#122033', '#f2f7ff', '#46e0b0'),
    ('vinylspin', 'LP 턴테이블', 'cinematic', 'vinyl', '#14110d', '#322a20', '#fdf6e7', '#e6c079'),
    ('cassette', '카세트 테이프', 'light', 'cassette', '#eae6dc', '#f7f4ec', '#2a2620', '#c96a3f'),
    ('rings', '사운드 링', 'dark', 'rings', '#0a0d16', '#1a2138', '#eef3ff', '#8fa8ff'),
    ('lpplayer', '고급 LP 플레이어', 'cinematic', 'lpplayer', '#0e0f12', '#2a2d34', '#f6f7fa', '#c9d6e4'),
    # ---------------------------------------------------------------- 타이포
    ('ember', '엠버 포스터', 'dark', 'poster', '#251310', '#503029', '#fff3e9', '#f69c76'),
    ('rose', '로즈 포스터', 'light', 'poster', '#f5e8e7', '#fff7f3', '#633d42', '#b87982'),
    ('letter', '레터', 'light', 'bottom', '#f5efdf', '#fffdf5', '#4f462f', '#ae9559'),
    ('premiere', '프리미어', 'cinematic', 'poster', '#211713', '#513f30', '#fff4df', '#dfb979'),
    ('credits', '엔딩 크레딧', 'cinematic', 'left', '#171717', '#343434', '#f3f1ee', '#b9b5ae'),
    ('focus', '포커스 타이포', 'dark', 'focus', '#101013', '#26262d', '#ffffff', '#ff8a5c'),
    ('bokeh', '보케 키네틱', 'dark', 'bokeh', '#0b0716', '#331f57', '#ffffff', '#e6b9ff'),
]

CATALOG = {key: dict(label=label, style=STYLE_MAP[key], palette=palette, layout=layout,
                     background=bg, gradient=gradient, ink=ink, accent=accent)
           for key, label, palette, layout, bg, gradient, ink, accent in ENTRIES}

# Catalog order is the display order inside each family.
FAMILIES = {family: tuple(key for key, entry in CATALOG.items() if entry['style'] == family)
            for family in STYLES}

# ---------------------------------------------------------------- colour themes
# `template` (the default) keeps the colours the chosen template was designed
# with. Every other theme replaces all four colours, so the same composition can
# be shown in a completely different mood without changing the template: a
# template is layout + typography, a colour theme is the palette on top of it.
#
# label, palette, background, gradient, ink, accent. A light theme also flips
# `palette`, which is what the renderers use to pick readable outlines, panels
# and photo covers, so a light preset stays readable on a dark template.
COLOR_THEME_ENTRIES = [
    ('template', '템플릿 기본 색', None, None, None, None, None),
    #                                                               어두운 조합
    ('cyber', '사이버 네온', 'dark', '#0a0320', '#29125c', '#f4f0ff', '#17f1c7'),
    ('rosegold', '로즈 골드', 'dark', '#1b1013', '#4a2733', '#fff0f2', '#f2b2a8'),
    ('deepocean', '딥 오션', 'dark', '#03121e', '#0b3a4d', '#e9fbff', '#46d7e6'),
    ('crimson', '크림슨 레드', 'dark', '#150507', '#4b1016', '#fff1ef', '#ff5c50'),
    ('emerald', '에메랄드 민트', 'dark', '#05170f', '#0f4230', '#eafff4', '#4fe3a1'),
    ('sunset', '선셋 앰버', 'dark', '#1d0e05', '#4f2a0e', '#fff6e7', '#ffb45e'),
    ('noir', '느와르 골드', 'dark', '#090807', '#241d14', '#f8f2e4', '#d7b165'),
    ('violet', '바이올렛 스모크', 'dark', '#120a1d', '#341a4a', '#f6f0ff', '#b98bff'),
    #                                                               밝은 조합
    ('mono', '모노크롬 화이트', 'light', '#f4f4f6', '#ffffff', '#16171b', '#3f424c'),
    ('lavender', '라벤더', 'light', '#f2edfb', '#fbf9ff', '#2b2340', '#7a5bc4'),
    ('warmpaper', '웜 페이퍼', 'light', '#f6efe1', '#fffaf1', '#2f2620', '#b27c48'),
    ('ice', '아이스 블루', 'light', '#eaf3f9', '#ffffff', '#14303f', '#357fa8'),
    ('peach', '피치 코랄', 'light', '#fdece5', '#fff7f2', '#4a2a24', '#e0674c'),
]

COLOR_THEMES = {key: dict(label=label, palette=palette, background=background,
                          gradient=gradient, ink=ink, accent=accent)
                for key, label, palette, background, gradient, ink, accent in COLOR_THEME_ENTRIES}

COLOR_THEME_LABELS = {key: theme['label'] for key, theme in COLOR_THEMES.items()}
DEFAULT_COLOR_THEME = 'template'
COLOUR_KEYS = ('palette', 'background', 'gradient', 'ink', 'accent')
HEX_COLOUR = re.compile(r'^#[0-9a-fA-F]{6}$')


def color_theme_key(value):
    """The saved theme key; a project without the key reads as 'template'."""
    return value if value in COLOR_THEMES else DEFAULT_COLOR_THEME


def design_for(template_key, color_theme=DEFAULT_COLOR_THEME, accent=None):
    """One template's design with the chosen colour theme applied.

    Returned fresh (not cached) so a template added or replaced at runtime is
    always read as it is now. With 'template' the catalog entry is returned as
    it is, which keeps every existing project's frames pixel-identical.
    `accent` is the user's own point colour ('#rrggbb'); it wins over the
    preset's accent, so one palette can be tuned without losing the rest.
    """
    design = dict(CATALOG[template_key])
    key = color_theme_key(color_theme)
    design['theme'] = key
    if key != DEFAULT_COLOR_THEME:
        theme = COLOR_THEMES[key]
        for name in COLOUR_KEYS:
            if theme.get(name):
                design[name] = theme[name]
    if isinstance(accent, str) and HEX_COLOUR.match(accent):
        design['accent'] = accent.lower()
    return design


LAYOUT_LABELS = {
    'center': '중앙에 집중하는 가사', 'frame': '테두리 안에 담은 가사', 'left': '왼쪽 정렬의 여백',
    'lyricscard': '앨범아트, 배경, 이전·현재·다음 가사, 강조 배경',
    'split': '아트 영역과 가사 분할', 'poster': '큰 제목의 포스터 구성', 'bottom': '하단에 배치한 가사',
    'karaoke': '큼직한 글자, 외곽선, 노래에 맞춰 채워지는 색',
    'dualline': '현재 줄을 채우고 다음 줄을 미리 보여주는 구성',
    'glow': '글자 주변 광채와 채워지는 색',
    'spectrum': '좌우 대칭 스펙트럼과 가사', 'vinyl': '돌아가는 LP와 가사',
    'cassette': '카세트 테이프 라벨과 가사', 'rings': '음악에 맞춰 퍼지는 동심원과 가사',
    'focus': '큰 타이포와 강조 색',
    'realkaraoke': '화면 아래 두 줄이 번갈아 채워지는 실전 노래방 배치',
    'glassplayer': '흐린 배경 위 반투명 유리 카드에 담은 앨범 정보와 가사',
    'lpplayer': '음구와 톤암까지 그린 고급 LP 플레이어',
    'bokeh': '음악에 반응해 떠오르는 빛 입자와 가사 글로우',
    'ink': '비대칭 여백, 얇은 선과 낙관이 있는 먹물 자막',
    'letterbox': '2.35:1 레터박스 안의 곡 정보와 감성 자막',
}
