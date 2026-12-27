"""Synthetic receipt contracts only; never claims real browser validation."""
from functools import lru_cache
from importlib import import_module
import json
from pathlib import Path
import tempfile
import unittest
from platform_directory_design_evidence import CASES,CHECKS,TARGETS,SHOTS,STATUS,verify
from platform_directory_late_layout import LATE_CASES,validate_late
png=lru_cache(maxsize=3)(import_module('test-feedback-flow-evidence').png)

def make_fixture(root):
    root.mkdir(parents=True,exist_ok=False);rows=[]
    for locale,cases in CASES.items():
        for width,theme in cases:
            screenshots=[f'{locale}-{width}-{theme}-{tag}.png' for tag in sorted(SHOTS)]
            for name in screenshots:(root/name).write_bytes(png(width,844))
            target={'normal':{'w':100,'h':44,'font':14,'disabled':False,'points':[{'x':x,'y':y,'hit':True} for x,y in ((54,122),(8,104),(100,104),(8,140),(100,140))]},'focus':{'focused':True,'focusVisible':True,'outline':'solid','outlineWidth':2,'shadow':'none'}}
            panel={'width':width,'documentWidth':width,'overflow':[],'rows':[{'font':13,'contrast':5,'box':{'w':100,'h':18}} for _ in range(12)]}
            normal={'transform':'none','duration':'0.12s','layout':[100,44]};reduced={**normal,'duration':'0s'}
            layout={'rootWidth':width-50,'panelWidth':width-24,'firstEntryOffset':240,'nameRight':150,'statusLeft':200,
                    'nameTop':200,'statusTop':240,'scrollers':[],'railOverlap':0,'instances':1,'inDetails':False,'inModal':False,'withinPanel':True}
            interaction={**dict.fromkeys(('initialHeadingFocus','closed','focusReturned','reopenedHeadingFocus','mainInputSame'),True),
                         'query':'bluesky','before':['bluesky'],'after':['bluesky'],'mainInputValue':'https://owned.invalid/r83-directory-do-not-submit',
                         'originScroll':{'top':200,'left':0},'returnedScroll':{'top':200,'left':0}}
            rows.append({'workspaceLayout':layout,'workspaceInteraction':interaction,'locale':locale,'width':width,'theme':theme,'checks':dict.fromkeys(CHECKS,True),'pageErrors':[],'indexRequests':['/assets/platform-extractor-catalog-qa.js'],'blockedRequests':[],'source':'929 1121 98','statusSeen':STATUS,'initialKeys':[f'a{i}' for i in range(12)],'secondKeys':[f'b{i}' for i in range(12)],'targets':dict.fromkeys(TARGETS,target),'featured':panel,'browse':panel,'filtered':panel,'motion':{'normal':{'before':normal,'pressed':{**normal,'transform':'matrix(0.98,0,0,0.98,0,0)'},'after':normal},'reduced':dict.fromkeys(('before','pressed','after'),reduced)},'screens':screenshots})
    (root/'report.json').write_text(json.dumps(rows))
    late=[]
    for case,(locale,width,theme,user) in LATE_CASES.items():
        shots=[f'late-{case}-before-release.png',f'late-{case}-after-release.png']
        for name in shots:(root/name).write_bytes(png(width,844))
        before={'lowerMounted':False,'rowHeight':350}
        opened={**before,'headingTop':96,'headerBottom':45,'headingFocused':True}
        after={**opened,'lowerMounted':True,'rowHeight':549,'headingTop':42 if user else 96}
        closed={'scrollY':0,'focused':True,'hit':True,'openerTop':170,'openerBottom':214,'headerBottom':45,'viewportHeight':844}
        item=dict(case=case,locale=locale,width=width,theme=theme,userScrollCase=user,before=before,opened=opened,after=after,closed=closed,
                  clickOrigin=0,userScrollBefore=370,userScrollAfter=690 if user else 370,
                  heldRequests=['/assets/unified-downloader-lower-sections-qa.js'],pageErrors=[],parserRequests=[],screens=shots)
        item['checks']=validate_late(item)
        late.append(item)
    (root/'late-layout.json').write_text(json.dumps(late))
    return root

class Gate(unittest.TestCase):
    def test_valid_and_unmodified(self):
        with tempfile.TemporaryDirectory() as d:
            root=make_fixture(Path(d)/'evidence')
            self.assertEqual(verify(root,create=True),verify(root))
    def test_raw_rejections(self):
        def change(r,case):
            x=r[0]
            if case=='target':next(iter(x['targets'].values()))['normal']['h']=43
            elif case=='hit':next(iter(x['targets'].values()))['normal']['points'][0]['hit']=False
            elif case=='focus':next(iter(x['targets'].values()))['focus']['focusVisible']=False
            elif case=='contrast':x['featured']['rows'][0]['contrast']=4.49
            elif case=='font':x['featured']['rows'][0]['font']=11
            elif case=='parser':x['blockedRequests']=['https://fixture.invalid/api/parse']
            elif case=='status':x['statusSeen']['youtube']='downloadVerified'
            elif case=='page':x['secondKeys']=x['initialKeys']
            elif case=='motion':x['motion']['reduced']['pressed']['transform']='matrix(0.9,0,0,0.9,0,0)'
            elif case=='profile':r[1]=r[0]
            elif case=='nested':x['workspaceLayout']['scrollers']=['ASIDE']
            elif case=='overlap':x['workspaceLayout']['railOverlap']=100
            elif case=='narrow':x['workspaceLayout']['rootWidth']=236
            elif case=='buried':x['workspaceLayout']['firstEntryOffset']=859
            elif case=='focusLost':x['workspaceInteraction']['focusReturned']=False
            elif case=='mainLost':x['workspaceInteraction']['mainInputValue']=''
            elif case=='queryLost':x['workspaceInteraction']['query']=''
            elif case=='scrollLost':x['workspaceInteraction']['returnedScroll']['top']=245
        for case in ('target','hit','focus','contrast','font','parser','status','page','motion','profile','nested','overlap','narrow','buried','focusLost','mainLost','queryLost','scrollLost','missing','changed'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as d:
                root=make_fixture(Path(d)/'evidence');verify(root,create=True)
                if case in ('missing','changed'):
                    p=next(root.glob('*.png'))
                    if case=='missing':p.unlink()
                    else:p.write_bytes(p.read_bytes()+b'bad')
                else:
                    p=root/'report.json';r=json.loads(p.read_text());change(r,case);p.write_text(json.dumps(r))
                with self.assertRaises((ValueError,KeyError)):verify(root,create=True)

    def test_delayed_layout_raw_rejections(self):
        for kind in ('no-real-delay','lost-heading','stolen-user-scroll','missing-shot'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as d:
                root=make_fixture(Path(d)/'evidence');verify(root,create=True)
                late=root/'late-layout.json';rows=json.loads(late.read_text())
                if kind=='no-real-delay':rows[0]['after']['rowHeight']=350
                elif kind=='lost-heading':rows[0]['after']['headingTop']=212
                elif kind=='stolen-user-scroll':next(x for x in rows if x['case']=='user-scroll')['after']['headingTop']=96
                elif kind=='missing-shot':(root/rows[0]['screens'][0]).unlink()
                late.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,KeyError)):verify(root,create=True)

if __name__=='__main__':unittest.main()
