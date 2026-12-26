"""Synthetic structural regressions, not live-browser acceptance."""
import json, struct, tempfile, unittest, zlib
from pathlib import Path
from feedback_flow_evidence import EXPECTED, CHECKS, verify

def png(w,h=844):
    def chunk(k,v):return struct.pack('>I',len(v))+k+v+struct.pack('>I',zlib.crc32(k+v))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,0,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'*(w+1))*h))+chunk(b'IEND',b'')

def make_fixture(root):
    root.mkdir(parents=True)
    rows=[]
    for l,data in EXPECTED.items():
        for w in (390,1366):
            checks=CHECKS|({'localizedTerms'} if l=='ru' else set())
            rows.append(dict(data,locale=l,width=w,checks={k:True for k in checks},errors=[],externalBlocked=0))
            for shot in ('contact','feedback','nav','terms') if l=='ru' else ('contact','feedback','nav'):
                (root/f'{l}-{w}-{shot}.png').write_bytes(png(w))
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False))
    return root

class Contract(unittest.TestCase):
    def test_all_and_mutations(self):
        for mutation in ('none','missing','wrong_label','wrong_body','wrong_href','wrong_subject','wrong_size','missing_check','tamper'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as tmp:
                root=make_fixture(Path(tmp)/'fixture')
                if mutation=='none':
                    self.assertEqual(verify(root,create=True),verify(root));continue
                r=root/'report.json';rows=json.loads(r.read_text())
                if mutation=='missing':rows.pop()
                elif mutation=='wrong_label':rows[0]['heading']='English'
                elif mutation=='wrong_body':rows[0]['body']='send secrets'
                elif mutation=='wrong_href':rows[0]['githubHref']='https://example.invalid'
                elif mutation=='wrong_subject':rows[0]['subject']='wrong'
                elif mutation=='wrong_size':(root/'zh-390-contact.png').write_bytes(png(391))
                elif mutation=='missing_check':rows[0]['checks'].pop('localizedNav')
                elif mutation=='tamper':
                    verify(root,create=True)
                    rows[0]['externalBlocked']+=1
                r.write_text(json.dumps(rows))
                with self.assertRaises(ValueError):verify(root,create=True)

if __name__=='__main__':unittest.main()
