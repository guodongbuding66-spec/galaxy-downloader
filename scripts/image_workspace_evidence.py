"""Independently verify source fixtures, downloads, per-profile count, and screenshot hashes."""
from __future__ import annotations
import argparse, hashlib, io, json, zipfile
from pathlib import Path
from importlib import import_module
import qa_small_png as _png
_dimensions = import_module("verify-qa-evidence").png_dimensions

LOCALES={'en':[(1366,'light'),(320,'dark')],'zh':[(1366,'dark'),(320,'light')],
         'zh-tw':[(1366,'light'),(390,'dark')],'ja':[(1366,'dark'),(320,'light')],
         'es':[(1366,'light'),(320,'dark')],'ru':[(1366,'dark'),(320,'light')]}
SHOTS=['01-empty','02-eight','03-pressed','04-working','05-saved']
KEYS={'responsive_columns','usable_width','initial_action_disabled','local_picker_label','native_keyboard_picker_focus','technical_details_reachable',
      'queue_does_not_bury_desktop_settings','keyboard_row_reorder','focus_stays_with_moved_file',
      'press_no_reflow','short_normal_motion','reduced_motion','cancel_no_save',
      'eight_outputs_in_queue_order','save_44px','save_five_hits','saved_pixels','zip_members',
      'zip_all_pixels','zip_member_matches_single','changed_settings_invalidates_results',
      'old_URL_revoked','no_page_overflow','no_external_or_api_requests','no_runtime_errors',
      *{a+'_'+b for a in ('start','picker','format','remove') for b in ('44px','five_hits')}}
FILES=[f'{i:02d}-owned.png' for i in [2,1,3,4,5,6,7,8]]
def req(v,why):
    if not v: raise ValueError(why)
def digest(b):return hashlib.sha256(b).hexdigest()
def verify_png(data,i):
    req(data.startswith(b'\x89PNG\r\n\x1a\n'),'Not a PNG')
    req(_dimensions(data)==(8,6),'Wrong PNG geometry')
    rows=_png.read_png(data)
    for y in range(6):
        for x in range(8):
            req(rows[y][x]==((i*29+x*7)%256,(y*33+i)%256,(x+y+i)*8,255),'Wrong actual converted pixel')

def verify_folder(root: Path):
    profiles={f'{l}-{w}-{t}':w for l,pairs in LOCALES.items() for w,t in pairs}
    records=json.loads((root/'report.json').read_text())
    req(len(records)==len(profiles)==12 and {r['profile'] for r in records}==set(profiles),'Missing or duplicate real profile')
    inventory={'report.json':digest((root/'report.json').read_bytes())}
    for row in records:
        p=row['profile'];w=profiles[p];f=root/p
        expected=KEYS|{'no_mobile_shortcut_on_desktop' if w>=1024 else 'mobile_settings_shortcut'}
        req(set(row['checks'])==expected and all(x is True for x in row['checks'].values()),'Incomplete or failed check')
        before,after=row['settingsBefore'],row['settingsAfter']
        req(abs(before['y']-after['y'])<2 if w>=1024 else after['y']>before['y'],'Settings displaced')
        req(row['queue']==FILES,'Wrong actual file order')
        names=set([FILES[0],'galaxy-images.zip','receipt.json']+[x+'.png' for x in SHOTS])
        req({k.name for k in f.iterdir()}==names,'Unexpected profile inventory')
        receipt=json.loads((f/'receipt.json').read_text());req(receipt['checks']==row['checks'] and receipt['screens']==row['screens'] and receipt['blocked']==[] and receipt['errors']==[],'Browser rejected work or raised an error')
        req(all(v in [['pagead2.googlesyndication.com','/pagead/js/adsbygoogle.js'],['www.googletagmanager.com','/gtag/js']] for v in receipt['shellServicesBlocked']),'Unexpected blocked service')
        imgs=dict(row['screens']);req(len(row['screens'])==len(SHOTS) and set(imgs)=={x+'.png' for x in SHOTS},'Wrong screenshots')
        for name,h in imgs.items():
            raw=(f/name).read_bytes();req(h==digest(raw),'Wrong screenshot hash')
            req(_dimensions(raw)==(w,844),'Wrong screenshot size')
        raw=(f/FILES[0]).read_bytes();z=(f/'galaxy-images.zip').read_bytes()
        req(row['sha256']=={FILES[0]:digest(raw),'galaxy-images.zip':digest(z)},'Wrong output checksum')
        verify_png(raw,1)
        with zipfile.ZipFile(io.BytesIO(z)) as archive:
            req(archive.namelist()==FILES and all(0<e.file_size<=65536 for e in archive.infolist()),'Wrong ZIP members or sizes')
            req(archive.testzip() is None,'Bad ZIP checksum')
            req(archive.read(FILES[0])==raw,'Individual output differs from ZIP')
            for name in FILES:verify_png(archive.read(name),int(name[:2])-1)
        for name in names:inventory[p+'/'+name]=digest((f/name).read_bytes())
    req({p.name for p in root.iterdir()}-{'manifest.json'}==set(profiles)|{'report.json'},'Unexpected evidence inventory')
    return dict(sorted(inventory.items()))

def verify(root,create=False):
    root=Path(root);manifest=verify_folder(root);dest=root/'manifest.json'
    if not create or dest.exists():req(json.loads(dest.read_text())==manifest,'Manifest mismatch')
    else:dest.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
    return digest(dest.read_bytes())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--create',action='store_true');a=p.parse_args()
    print('Verified 12 profiles, 60 screenshots, 12 individually saved PNGs and 96 decoded ZIP entries:',verify(a.root,a.create))
