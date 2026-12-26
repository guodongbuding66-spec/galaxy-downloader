"""Immutable raw repeated alert dialog evidence. No timing claim from mock files."""
import argparse,json,sys,re
from pathlib import Path
ROOT=Path(__file__).resolve().parent
from visual_evidence_integrity import require,evidence_root,read_json,png_dimensions,digest_file,verify_manifest
from recent_history_visual_evidence import URLS
CASES={'en':(1366,'light'),'zh':(320,'dark'),'ru':(390,'light')}
CHECKS={'actualPhysicalTargetsStable','firstVisibleFiveHits','animationMatchesPreference','noClearOnDismiss','noErrors'}

def geometry(m,width,hit=False):
 require(m['state'] in ('open','closed') and abs(m['scale']-1)<=.002,'Dialog entrance/exit scaled target')
 require(len(m['buttons'])==2,'Missing confirmation controls')
 for b in m['buttons']:
  r=b['rect']
  require(b['layoutHeight']>=44 and r['w']>=44 and r['h']>=44 and len(b['points'])==5,'Physical target below 44px')
  expected=((r['x']+r['w']/2,r['y']+r['h']/2),(r['x']+4,r['y']+4),(r['x']+r['w']-4,r['y']+4),(r['x']+4,r['y']+r['h']-4),(r['x']+r['w']-4,r['y']+r['h']-4))
  for p,(x,y) in zip(b['points'],expected):
   require(abs(p['x']-x)<.5 and abs(p['y']-y)<.5,'Wrong sampled physical point')
   if hit:require(p['hit'] is True and 0<=p['x']<=width and m['headerBottom']<=p['y']<=844,'Obstructed initial button')

def inspect(root):
 root=evidence_root(root);rows=read_json(root/'report.json')
 require(isinstance(rows,list) and len(rows)==18,'Missing repeated cases')
 seen=set();files={'report.json'}
 for r in rows:
  loc=r['locale'];case=(loc,r['reduced'],r['repeat'])
  require(loc in CASES and isinstance(r['reduced'],bool) and r['repeat'] in (0,1,2) and case not in seen,'Bad case identity')
  seen.add(case)
  width,theme=CASES[loc]
  require((r['width'],r['theme'],r['result'])==(width,theme,'PASS') and set(r['checks'])==CHECKS and all(x is True for x in r['checks'].values()) and r['errors']==[],'Failed/missing motion test')
  require(r['storageBefore']==r['storageAfter'] and [x['url'] for x in json.loads(r['storageBefore'])]==URLS,'Stored history changed on dismissal')
  frames=r['frames'];mounts=r['mounts'];require(len(frames)>=8 and len(mounts)>=1 and mounts[0]['state']=='open' and any(m['state']=='removed' for m in frames),'Missing actual open/close observation')
  require(all(b['t']>=a['t'] for a,b in zip(frames,frames[1:])),'Invalid frame sampling sequence')
  active=[m for m in [r['first'],r['settled'],*frames,*mounts] if m['state'] in ('open','closed')]
  for m in active:geometry(m,width)
  geometry(r['first'],width,True);geometry(r['settled'],width,True)
  if r['reduced']:
   require(all(m['animation']=='none' and m['overlayAnimation']=='none' and m['opacity']==1 for m in active),'Reduced motion still animates')
  else:
   require(any(m['state']=='open' and 0<m['opacity']<1 for m in active) and any(m['state']=='closed' and m['animation']!='none' for m in active) and any(m['animation']!='none' for m in active if m['state']=='open'),'Missing real normal opacity entrance/exit')
  prefix=f"{loc}-{'reduce' if r['reduced'] else 'normal'}-{r['repeat']}"
  shots={prefix+'-first.png',prefix+'-closed.png'}
  require(set(r['screens'])==shots and len(r['screens'])==2,'Missing original screenshot')
  for name in shots:require(png_dimensions(root/name)==(width,844),'Damaged screenshot or incorrect viewport')
  files.update(shots)
 require(seen=={(l,m,i) for l in CASES for m in (True,False) for i in (0,1,2)} and {p.name for p in root.iterdir()}-{'manifest.json'}==files,'Wrong evidence inventory')
 return {name:digest_file(root/name) for name in sorted(files)}

def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Dialog raw motion evidence changed')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('root');p.add_argument('--create',action='store_true');a=p.parse_args();print(verify(a.root,a.create))
