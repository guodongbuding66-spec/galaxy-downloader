"""Bind two complete theme inventories, sampled ink receipts and all actual screenshots."""
from __future__ import annotations
import argparse,hashlib,json,math
from importlib import import_module
from pathlib import Path

_dimensions=import_module('verify-qa-evidence').png_dimensions
KEYS=set('bilibili douyin youtube telegram threads wechat niconico weibo xiaohongshu tiktok instagram x vimeo dailymotion streamable reddit tumblr pinterest vk okru twitch soundcloud applePodcasts kuaishou zhihu bluesky rumble snapchat coub imgur odysee rutube'.split())
SPECIAL={'douyin':'douyin.ico','coub':'coub.ico','streamable':'streamable.png','applePodcasts':'apple-podcasts.svg'}
DARK={'threads','niconico','tiktok','x','dailymotion'}
ALLOWED={('pagead2.googlesyndication.com','/pagead/js/adsbygoogle.js'),('www.googletagmanager.com','/gtag/js'),('localhost','/status'),('127.0.0.1','/status'),('127.0.0.1','/api/site-stats'),('localhost','/api/site-stats')}
def req(v,m):
    if not v:raise ValueError(m)
def asset(k,theme):return k+'-dark.svg' if theme=='dark' and k in DARK else SPECIAL.get(k,k+'.svg')
def sha(b):return hashlib.sha256(b).hexdigest()
def verify(root,create=False):
    root=Path(root);raw=(root/'report.json').read_bytes();rows=json.loads(raw);manifest={'report.json':sha(raw)}
    req(len(rows)==2 and {r['theme'] for r in rows}=={'light','dark'},'Missing or duplicate theme')
    for r in rows:
        theme=r['theme'];marks=r['marks'];shots=r['screens']
        req(len(marks)==32 and set(marks)==KEYS,'Incomplete or unexpected logo inventory')
        for k,v in marks.items():
            req(v['key']==k and v['asset']==asset(k,theme),'Wrong visible logo asset')
            req(type(v['ink']) is int and 12<=v['ink']<=400 and type(v['peak']) in (int,float) and math.isfinite(v['peak']) and 2.85<=v['peak']<=21,'Missing painted mark pixels')
        req(isinstance(r['shellServicesBlocked'],list) and all(tuple(v) in ALLOWED for v in r['shellServicesBlocked']),'Unexpected background location')
        req(len(shots)==3 and {s['name'] for s in shots}=={f'{theme}-{n}.png' for n in (0,16,32)},'Omitted or duplicated screenshots')
        for s in shots:
            raw=(root/s['name']).read_bytes();require_size=_dimensions(raw)
            req(require_size==(1366,844) and s['sha256']==sha(raw),'Wrong screenshot bytes or dimensions')
            manifest[s['name']]=sha(raw)
    dest=root/'manifest.json'
    req({p.name for p in root.iterdir()}-{'manifest.json'}==set(manifest),'Unexpected evidence files')
    if not create or dest.exists():req(json.loads(dest.read_text())==manifest,'Manifest mismatch')
    else:dest.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
    return sha(dest.read_bytes())
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--create',action='store_true');a=p.parse_args();print(verify(a.root,a.create))
