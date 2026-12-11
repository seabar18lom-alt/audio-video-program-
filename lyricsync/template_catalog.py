"""Three design families, each containing six distinct compositions."""
STYLES = {
    'fade': ('한 줄 강조 · 페이드', '한 줄씩 읽기 편한 자막'),
    'karaoke': ('노래방 바', '구간 진행률 표시 · 줄 단위'),
    'visualizer': ('파형 · 플레이어', '곡 정보와 장식형 파형'),
    'motion': ('큰 글자 · 타이포', '큰 가사 중심의 연출'),
}

# The original 18 identifiers remain valid for saved v0.4 projects.
STYLE_MAP = {
    'midnight':'fade','paper':'fade','editorial':'fade','spotlight':'fade','cinema':'fade',
    'neon':'karaoke','nightline':'karaoke','mint':'karaoke','filmframe':'karaoke',
    'vinyl':'visualizer','gallery':'visualizer','cover':'visualizer','ocean':'visualizer',
    'ytlyrics':'karaoke','ytsoft':'fade',
    'ember':'motion','rose':'motion','letter':'motion','premiere':'motion','credits':'motion',
}

# key, label, family, layout, background, gradient, ink, accent
ENTRIES = [
    ('midnight','미드나이트','dark','center','#101723','#20374a','#f4f5f8','#55d6bf'),
    ('neon','네온 프레임','dark','frame','#180e30','#342059','#f8f2ff','#be92ff'),
    ('ocean','딥 오션','dark','left','#061e2b','#123f52','#ebfaff','#54cde1'),
    ('vinyl','바이닐','dark','split','#16181b','#303139','#faf4e8','#dfae69'),
    ('ember','엠버 포스터','dark','poster','#251310','#503029','#fff3e9','#f69c76'),
    ('nightline','나이트 라인','dark','bottom','#101828','#26344f','#edf4ff','#91baff'),
    ('paper','페이퍼','light','center','#f1eadf','#f7f3eb','#242c35','#a9633b'),
    ('editorial','에디토리얼','light','left','#f5f3ed','#ffffff','#243044','#527298'),
    ('mint','민트 프레임','light','frame','#e8f1e9','#f5faf4','#24483c','#5c917c'),
    ('rose','로즈 포스터','light','poster','#f5e8e7','#fff7f3','#633d42','#b87982'),
    ('gallery','갤러리','light','split','#e8ecf1','#f9fafb','#23364a','#6d89aa'),
    ('letter','레터','light','bottom','#f5efdf','#fffdf5','#4f462f','#ae9559'),
    ('cinema','시네마 자막','cinematic','bottom','#101723','#20374a','#f4f5f8','#55d6bf'),
    ('filmframe','필름 프레임','cinematic','frame','#171a1a','#353d39','#fff9df','#d1bf80'),
    ('spotlight','스포트라이트','cinematic','center','#17121c','#493747','#fff6ff','#d0a2c5'),
    ('cover','앨범 커버','cinematic','split','#151e29','#31485d','#f0f6ff','#88badb'),
    ('premiere','프리미어','cinematic','poster','#211713','#513f30','#fff4df','#dfb979'),
    ('credits','엔딩 크레딧','cinematic','left','#171717','#343434','#f3f1ee','#b9b5ae'),
    ('ytlyrics','유튜브 원형 아트 · 가사 강조','karaoke','lyricscard','#15101b','#32202c','#ffffff','#a4436c'),
    ('ytsoft','유튜브 앨범아트 · 부드러운 가사','fade','lyricscard','#101c2a','#28425a','#ffffff','#4278ba'),
]
CATALOG = {key: dict(label=label, style=STYLE_MAP[key], palette=style, layout=layout, background=bg, gradient=gradient, ink=ink, accent=accent)
           for key,label,style,layout,bg,gradient,ink,accent in ENTRIES}
LAYOUT_LABELS = {'center':'중앙에 집중하는 가사', 'frame':'테두리 안에 담은 가사', 'left':'왼쪽 정렬의 여백',
                 'lyricscard':'원형 앨범아트, 배경, 이전·현재·다음 가사, 강조 배경', 'split':'아트 영역과 가사 분할', 'poster':'큰 제목의 포스터 구성', 'bottom':'하단에 배치한 가사'}
