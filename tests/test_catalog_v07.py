import unittest
from lyricsync.template_catalog import CATALOG, STYLES, STYLE_MAP, FAMILIES

# The 20 identifiers that existed before the families were cleaned up, with the
# layout each one has always used. A saved project must keep drawing the same way.
ORIGINAL = {
    'midnight': 'center', 'neon': 'frame', 'ocean': 'left', 'vinyl': 'split',
    'ember': 'poster', 'nightline': 'bottom', 'paper': 'center', 'editorial': 'left',
    'mint': 'frame', 'rose': 'poster', 'gallery': 'split', 'letter': 'bottom',
    'cinema': 'bottom', 'filmframe': 'frame', 'spotlight': 'center', 'cover': 'split',
    'premiere': 'poster', 'credits': 'left', 'ytlyrics': 'lyricscard', 'ytsoft': 'lyricscard',
}


class CatalogTest(unittest.TestCase):
    def test_every_original_template_is_still_there(self):
        for key, layout in ORIGINAL.items():
            self.assertIn(key, CATALOG)
            self.assertEqual(CATALOG[key]['layout'], layout, key)
        self.assertGreaterEqual(len(CATALOG), 28)

    def test_all_templates_belong_to_one_of_the_five_families(self):
        self.assertEqual(list(STYLES), ['karaoke', 'lyriccard', 'visualizer', 'fade', 'motion'])
        self.assertTrue(all(d['style'] in STYLES for d in CATALOG.values()))
        self.assertEqual(set(STYLE_MAP), set(CATALOG))
        for key, design in CATALOG.items():
            self.assertEqual(STYLE_MAP[key], design['style'])

    def test_lyric_cards_are_their_own_family(self):
        self.assertEqual(CATALOG['ytlyrics']['layout'], 'lyricscard')
        self.assertEqual(CATALOG['ytlyrics']['style'], 'lyriccard')
        self.assertEqual(CATALOG['ytsoft']['style'], 'lyriccard')
        # v0.11 adds a second card composition (글래스 플레이어) to this family,
        # so the family is the set of card layouts, not one layout key.
        cards = [key for key, d in CATALOG.items() if d['layout'] in ('lyricscard', 'glassplayer')]
        self.assertEqual(set(cards), set(FAMILIES['lyriccard']))

    def test_karaoke_family_is_only_karaoke_templates(self):
        self.assertIn('noraebang', FAMILIES['karaoke'])
        for key in FAMILIES['karaoke']:
            self.assertNotEqual(CATALOG[key]['layout'], 'lyricscard', key)
        # Every family lists every template of that family exactly once.
        listed = [key for family in STYLES for key in FAMILIES[family]]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(set(listed), set(CATALOG))
