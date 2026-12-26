"""Structural evidence-contract fixture. These synthetic PNGs are not browser evidence."""
import copy,json,tempfile,unittest
from pathlib import Path
from importlib import import_module
import alert_dialog_motion_evidence as e
base=import_module('test-recent-history-visual-evidence')


def make_fixture(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    rows=[]
    records=json.dumps([dict(url=u) for u in e.URLS])
    for loc,(width,theme) in e.CASES.items():
        for reduced in (True,False):
            for repeat in range(3):
                def measure(state='open',opacity=1,t=0):
                    anim='none' if reduced else 'enter' if state=='open' else 'exit'
                    def button(text,x):
                        r={'x':x,'y':350,'w':70,'h':44}
                        points=[dict(x=px,y=py,hit=True) for px,py in [(x+35,372),(x+4,354),(x+66,354),(x+4,390),(x+66,390)]]
                        return {'text':text,'rect':r,'layoutHeight':44,'points':points}
                    return dict(state=state,animation=anim,overlayAnimation=anim,opacity=opacity,scale=1,t=t,headerBottom=45,buttons=[button('Cancel',width/2-80),button('Clear',width/2+5)])
                frames=[measure(opacity=1 if reduced else min(1,(i+1)/6),t=i*16) for i in range(8)]
                mounts=[measure(t=0)]
                if not reduced:
                    frames.extend([measure('closed',.7,128),measure('closed',.3,144)])
                    mounts.append(measure('closed',.7,128))
                frames.append(dict(state='removed',t=160))
                name=f"{loc}-{'reduce' if reduced else 'normal'}-{repeat}"
                shots=[name+'-first.png',name+'-closed.png']
                rows.append(dict(locale=loc,width=width,theme=theme,reduced=reduced,repeat=repeat,result='PASS',checks={k:True for k in e.CHECKS},first=measure(t=0),settled=measure(t=112),mounts=mounts,frames=frames,storageBefore=records,storageAfter=records,errors=[],screens=shots))
                for shot in shots:(root/shot).write_bytes(base.png(width,844))
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    return root


class Contract(unittest.TestCase):
    def test_required_raw_motion(self):
        with tempfile.TemporaryDirectory() as t:
            root=make_fixture(t);before=e.verify(root,create=True);raw=(root/'report.json').read_bytes();rows=json.loads(raw)
            faults={
                'missing-cycle':lambda r:r.pop(),
                'scaled-target':lambda r:r[0]['first']['buttons'][0]['rect'].__setitem__('h',43.12),
                'reduced-animation':lambda r:r[0]['first'].__setitem__('animation','enter'),
                'normal-scale':lambda r:r[3]['frames'][0].__setitem__('scale',.98),
                'normal-no-entry':lambda r:r[3].__setitem__('frames',[{**m,'opacity':1} if m['state']=='open' else m for m in r[3]['frames']]),
                'storage-mutation':lambda r:r[0].__setitem__('storageAfter','[]'),
                'wrong-hit':lambda r:r[0]['first']['buttons'][0]['points'][1].__setitem__('hit',False),
                'changed-valid-report':lambda r:r[0].__setitem__('new-property','not original'),
            }
            for name,change in faults.items():
                with self.subTest(name=name):
                    m=copy.deepcopy(rows);change(m);(root/'report.json').write_text(json.dumps(m),encoding='utf-8')
                    with self.assertRaises(ValueError):e.verify(root,create=True)
            (root/'report.json').write_bytes(raw);self.assertEqual(before,e.verify(root))
            shot=root/'en-reduce-0-first.png';png=shot.read_bytes();shot.write_bytes(png+b'garbage')
            with self.assertRaises(ValueError):e.verify(root,create=True)

if __name__=='__main__':unittest.main()
