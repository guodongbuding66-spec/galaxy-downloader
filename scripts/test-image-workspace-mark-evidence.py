"""Structural evidence contract fixtures; these are not real browser runs."""
from __future__ import annotations
import functools,hashlib,io,json,struct,tempfile,unittest,zipfile,zlib
from pathlib import Path
import image_workspace_evidence as workspace
import platform_mark_evidence as marks

def chunk(t,b):return struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b)&0xffffffff)
@functools.lru_cache(None)
def png(w,h,i=None):
    if i is None:raw=(b'\0'*(w*3+1))*h
    else:raw=b''.join(b'\0'+bytes(v for x in range(w) for v in ((i*29+x*7)%256,(y*33+i)%256,(x+y+i)*8)) for y in range(h))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
def sha(b):return hashlib.sha256(b).hexdigest()
def dump(p,x):p.write_text(json.dumps(x))
@functools.lru_cache(None)
def archive_bytes():
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as a:
        for name in workspace.FILES:a.writestr(name,png(8,6,int(name[:2])-1))
    return data.getvalue()
def make_workspace(root):
    root.mkdir(parents=True);rows=[]
    for loc,pairs in workspace.LOCALES.items():
        for w,t in pairs:
            key=f'{loc}-{w}-{t}';d=root/key;d.mkdir()
            control='no_mobile_shortcut_on_desktop' if w>=1024 else 'mobile_settings_shortcut'
            checks=dict.fromkeys(workspace.KEYS|{control},True);shots=[]
            for tag in workspace.SHOTS:
                file=tag+'.png';data=png(w,844);(d/file).write_bytes(data);shots.append([file,sha(data)])
            single=png(8,6,1);z=archive_bytes();(d/workspace.FILES[0]).write_bytes(single);(d/'galaxy-images.zip').write_bytes(z)
            dump(d/'receipt.json',dict(checks=checks,screens=shots,errors=[],blocked=[],shellServicesBlocked=[]))
            rows.append(dict(profile=key,checks=checks,screens=shots,queue=workspace.FILES,
                             sha256={workspace.FILES[0]:sha(single),'galaxy-images.zip':sha(z)},
                             settingsBefore={'y':10},settingsAfter={'y':10 if w>=1024 else 700}))
    dump(root/'report.json',rows);return root
def make_marks(root):
    root.mkdir(parents=True);rows=[]
    for t in ('light','dark'):
        entries={k:dict(key=k,asset=marks.asset(k,t),ink=150,peak=7.1) for k in marks.KEYS};shots=[]
        for i in (0,16,32):
            n=f'{t}-{i}.png';raw=png(1366,844);(root/n).write_bytes(raw);shots.append(dict(name=n,sha256=sha(raw)))
        rows.append(dict(theme=t,marks=entries,screens=shots,shellServicesBlocked=[]))
    dump(root/'report.json',rows);return root
class Contracts(unittest.TestCase):
    def test_workspace_faults(self):
        for fault in ['good','duplicate-profile','missing-check','false-check','wrong-pixels','zip-order','wrong-save','missing-png','mutated-screenshot','network','hash']:
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as n:
                d=make_workspace(Path(n)/'qa');workspace.verify(d,True)
                p=d/'report.json';rows=json.loads(p.read_text());r=rows[0];f=d/r['profile']
                if fault=='good':self.assertEqual(len(workspace.verify(d)),64);continue
                if fault=='duplicate-profile':rows[1]=r;dump(p,rows)
                elif fault=='missing-check':del r['checks']['local_picker_label'];dump(p,rows)
                elif fault=='false-check':r['checks']['saved_pixels']=False;dump(p,rows)
                elif fault=='wrong-pixels':
                    b=png(8,6,0);(f/workspace.FILES[0]).write_bytes(b);r['sha256'][workspace.FILES[0]]=sha(b);dump(p,rows)
                elif fault=='zip-order':
                    buf=io.BytesIO()
                    with zipfile.ZipFile(buf,'w') as z:
                        for k in reversed(workspace.FILES):z.writestr(k,png(8,6,int(k[:2])-1))
                    b=buf.getvalue();(f/'galaxy-images.zip').write_bytes(b);r['sha256']['galaxy-images.zip']=sha(b);dump(p,rows)
                elif fault=='wrong-save':(f/workspace.FILES[0]).write_bytes(b'broken')
                elif fault=='missing-png':(f/'04-working.png').unlink()
                elif fault=='mutated-screenshot':(f/'05-saved.png').write_bytes(png(2,2))
                elif fault=='network':
                    q=f/'receipt.json';v=json.loads(q.read_text());v['blocked']=[['POST','/task']];dump(q,v)
                else:dump(d/'manifest.json',{})
                with self.assertRaises((ValueError,AssertionError,OSError,KeyError)):workspace.verify(d)
    def test_mark_faults(self):
        for fault in ['good','missing','wrong-theme','wrong-asset','invisible','nan','dimensions','extra','untyped','hash']:
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as n:
                d=make_marks(Path(n)/'qa');marks.verify(d,True)
                p=d/'report.json';rows=json.loads(p.read_text());r=rows[0];m=r['marks']['snapchat']
                if fault=='good':self.assertEqual(len(marks.verify(d)),64);continue
                if fault=='missing':del r['marks']['reddit']
                elif fault=='wrong-theme':rows[1]=r
                elif fault=='wrong-asset':m['asset']='youtube.svg'
                elif fault=='invisible':m['ink']=0
                elif fault=='nan':m['peak']=float('nan')
                elif fault=='untyped':m['ink']=True
                elif fault=='dimensions':(d/'light-0.png').write_bytes(png(320,844))
                elif fault=='extra':(d/'extra').write_text('x')
                else:dump(d/'manifest.json',{})
                dump(p,rows)
                with self.assertRaises((ValueError,AssertionError,OSError,KeyError)):marks.verify(d)
if __name__=='__main__':unittest.main()
