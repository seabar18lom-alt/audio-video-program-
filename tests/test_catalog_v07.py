import unittest
from lyricsync.template_catalog import CATALOG, STYLES

class CatalogTest(unittest.TestCase):
    def test_all_templates_mapped(self):
        self.assertEqual(len(CATALOG),20)
        self.assertTrue(all(d['style'] in STYLES for d in CATALOG.values()))
        self.assertEqual(CATALOG['ytlyrics']['layout'],'lyricscard')
        self.assertEqual(CATALOG['ytsoft']['style'],'fade')
