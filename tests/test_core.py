import tempfile
import unittest
from pathlib import Path
from lyricsync.core import *

class TestFormats(unittest.TestCase):
    def test_time(self):
        self.assertAlmostEqual(parse_time('01:02.34'),62.34)
        self.assertEqual(srt_stamp(3723.456),'01:02:03,456')
        self.assertEqual(lrc_stamp(62.34),'01:02.34')
    def test_lrc(self):
        rows=[{'start':12.34,'text':'가사'},{'start':18.6,'text':'다음'}]
        self.assertEqual([r['text'] for r in import_lrc(export_lrc(rows))],['가사','다음'])
    def test_srt(self):
        output=export_srt([{'start':1.0,'text':'one'},{'start':2.0,'text':'two'}])
        self.assertIn('00:00:01,000 --> 00:00:02,000',output)
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=str(Path(tmp)/'project.json')
            save_project(p,'test.mp3',untimed_rows('안녕\nhello'),'ko')
            self.assertEqual(load_project(p)['language'],'ko')
    def test_alignment_lines(self):
        lines=['안녕하세요','다음 줄']
        words=[{'word':'안녕','start':1,'end':1.3},{'word':'하세요','start':1.3,'end':2},
               {'word':'다음','start':3,'end':3.5},{'word':' 줄','start':3.5,'end':4}]
        rows=align_words_to_lines(lines,words)
        self.assertEqual([r['start'] for r in rows],[1.0,3.0])
    def test_alignment_mismatch(self):
        with self.assertRaises(ValueError):
            align_words_to_lines(['다른 가사'],[{'word':'틀린 가사','start':1,'end':2}])

if __name__=='__main__': unittest.main()
