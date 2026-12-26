"""Strict original R40b screenshot and measured browser receipt verification.

This verifies an entire report and hashes the actual PNGs. It cannot substitute
for executing the Playwright test on the exact served source/build.
"""
import argparse
import math
from pathlib import Path
from visual_evidence_integrity import (digest_file, evidence_root, png_dimensions, read_json, require, verify_manifest)

MANIFEST = 'manifest.json'
VERSION = '1.7.0-fixture-20261226-release'
LOCALES = {
    'en':(1366,'Local download','Connected','Open folder','Partial output'),
    'zh':(320,'本机下载','已连接','打开文件夹','部分完成'),
    'zh-tw':(320,'本機下載','已連線','開啟資料夾','部分完成'),
    'ja':(390,'ローカル保存','接続済み','フォルダーを開く','一部のみ完成'),
    'es':(390,'Descarga local','Conectado','Abrir carpeta','Resultado parcial'),
    'ru':(320,'Локальная загрузка','Подключено','Открыть папку','Частичный результат'),
}
TONES = {'partial':'warning','complete':'success','legacy':'warning','empty':'error',
         'archive':'neutral','uncertain':'warning','cancelled':'neutral','malformed-busy':'neutral'}
COMMON_STATUS = {'headerNoClipping','allHeaderText','textReadable','touchTargets',
    'folderOneAction','partialTruthfulTone','partialLocaleAndCounts','warningToneAndTarget',
    'receiptNoAutoRepeat','reviewNoWrite','noOverflow','noPageErrors'}
AD_COMMON = {'initialReserved','scriptLoaded','filledPreserved','optimizedPreserved',
    'visibleReservationUnchanged','lateFillRestores','noPageErrors','onlyOneSyntheticAdScript'}
AD_CHECKS = {
    'mobile-success': AD_COMMON | {'unfilledCollapse','noHasFallback','noLargeShiftFromTop',
        'aboveOffscreenCollapse','visibleAnchorStable','belowCollapseCLS'},
    'mobile-error': {'actualScriptError','errorCollapse','noPageErrors','onlyOneSyntheticAdScript'},
    'desktop-success': AD_COMMON | {'desktopOffscreenCollapse','desktopNoPageCLS'},
}
AD_SHOTS = {
    'mobile-success': ('visible-zero','collapsed','collapsed-full','above-before-collapse','above-collapse'),
    'mobile-error': ('',),
    'desktop-success': ('visible-zero','final'),
}
AD_MEASUREMENTS = {'pending','filled','optimized','before-visible-unfill',
                   'visible-zero-ins','top-before-collapse','late-fill'}


def num(v):
    return type(v) in (int,float) and math.isfinite(v)


def close(a,b,tolerance=1):
    return num(a) and num(b) and abs(a-b)<=tolerance


def exact(value,keys,label):
    require(isinstance(value,dict) and set(value)==set(keys),f'Missing/unexpected {label} fields')


def checks_true(value,keys):
    exact(value,keys,'assertion')
    require(all(v is True for v in value.values()),'Missing or failed presentation assertion')


def status_cases(locale):
    return tuple(TONES) if locale=='en' else ('partial',)


def status_checks(locale):
    return COMMON_STATUS | {k+'TruthfulTone' for k in status_cases(locale)}


def status_shots(locale):
    return {locale+'-'+k+'.png' for k in ('header',*status_cases(locale),'warning')}


def ad_shots(case):
    return {case+('-'+k if k else '')+'.png' for k in AD_SHOTS[case]}


def require_rect(rect,width,min_height,label):
    exact(rect,{'x','y','width','height'},label)
    require(all(num(v) for v in rect.values()) and rect['width']>0 and rect['height']>=min_height
        and rect['x']>=-1 and rect['x']+rect['width']<=width+1,f'Invalid {label} geometry')


def inspect_status(row,mobile_all):
    exact(row,{'group','locale','width','checks','evidence','pageErrors','screens','result'},'status row')
    locale=row['locale'];width,title,connection,folder,partial=LOCALES[locale]
    if mobile_all: width=320
    require(row['width']==width,'Unexpected locale viewport')
    checks_true(row['checks'],status_checks(locale))
    evidence=row['evidence'];cases=status_cases(locale)
    exact(evidence,{'header','folderRect','ctaRect','warningRect','stats',*cases},'status measurements')
    header=evidence['header']
    exact(header,{'text','geometry','clips','truncated','textSizes'},'header measurements')
    require(isinstance(header['text'],str) and all(s in header['text'] for s in (title,connection,folder,VERSION,'7/42')),
        'Missing complete localized connection/version/queue text')
    require(header['clips']==[] and header['truncated']==[],'Clipped status header')
    exact(header['geometry'],{'w','h'},'header geometry')
    require(all(num(v) and v>0 for v in header['geometry'].values()) and header['geometry']['w']<=width,
        'Invalid header size')
    sizes=header['textSizes']
    require(isinstance(sizes,list) and len(sizes)>=4,'Missing measured header labels')
    for label in sizes:
        exact(label,{'text','size'},'header text')
        require(isinstance(label['text'],str) and label['text'].strip() and num(label['size']) and label['size']>=12,'Unreadable measured header text')
    for key in ('folderRect','ctaRect'):
        require_rect(evidence[key],width,44 if width<768 else 32,key)
    require_rect(evidence['warningRect'],width,44,'review')
    exact(evidence['stats'],{'adScript','folders','posts','polls'},'bridge counts')
    require(all(type(v) is int and v>=0 for v in evidence['stats'].values())
        and evidence['stats']['adScript']==1 and evidence['stats']['folders']==1 and evidence['stats']['posts']==1
        and evidence['stats']['polls']>=1,'Repeated bridge action or missing poll')
    for case in cases:
        item=evidence[case]
        exact(item,{'tone','border','background','icon','role','text','whiteSpace'},'terminal measurements')
        require(item['tone']==TONES[case] and item['icon'] is True and item['role']=='status',
            'Incorrect measured terminal semantics')
        require(all(isinstance(item[k],str) and item[k].strip() for k in ('text','border','background','whiteSpace'))
            and 'Owned '+case+' detail' in item['text'],'Missing terminal evidence')
        require(item['background'] not in ('transparent','rgba(0, 0, 0, 0)'),'Missing semantic status surface')
    require(partial in evidence['partial']['text'] and '1/2' in evidence['partial']['text'],
        'Missing partial result label or verified counts')
    if locale=='en':
        require('2/2' in evidence['complete']['text'] and len({evidence[k]['background'] for k in ('partial','complete','empty','archive')})==4,
            'Invalid measured verified count or semantic palette')
    return status_shots(locale)


def metric_checks(m,width,script):
    exact(m,{'ins','reservation','outer','pageHeight','scrollY','viewport','mark','scriptState','pageWidth','cls'},'ad measurements')
    for key in ('ins','reservation','outer'):
        r=m[key];exact(r,{'top','bottom','height','width','display'},'ad rectangle')
        require(all(num(r[k]) for k in ('top','bottom','height','width')) and r['height']>=0 and r['width']>=0
            and close(r['bottom']-r['top'],r['height']) and isinstance(r['display'],str),'Invalid ad geometry')
    require(m['viewport']==844 and num(m['pageHeight']) and m['pageHeight']>=844 and num(m['scrollY'])
        and 0<=m['scrollY']<=m['pageHeight']-844+1 and num(m['pageWidth']) and m['pageWidth']<=width
        and num(m['cls']) and m['cls']>=0 and m['scriptState']==script,'Invalid measured page/script state')


def reserved(m,height):
    require(close(m['reservation']['height'],height) and m['mark'] is None
        and m['reservation']['display']!='none','Ad reservation not retained')


def collapsed(m,mobile=False):
    require(m['reservation']['height']==0 and m['reservation']['display']=='none'
        and m['mark']=='true' and (not mobile or m['outer']['height']==0),'Ad reservation not collapsed')


def no_shift(after,before):
    require(0<=after['cls']-before['cls']<.01,'Unexpected layout shift')


def inspect_ad(row):
    exact(row,{'group','case','locale','width','checks','evidence','pageErrors','screens','result'},'ad row')
    case=row['case'];desktop=case=='desktop-success';width=1366 if desktop else 320
    require(row['width']==width and row['locale']==('en' if desktop else 'zh'),'Unexpected ad viewport')
    checks_true(row['checks'],AD_CHECKS[case])
    ev=row['evidence']
    if case=='mobile-error':
        exact(ev,{'network-error'},'script-error measurements')
        metric_checks(ev['network-error'],width,'error')
        collapsed(ev['network-error'],True)
        return ad_shots(case)
    additional={'desktop-final-unfill'} if desktop else {'below-before-collapse','below-after-collapse','anchor'}
    exact(ev,AD_MEASUREMENTS | additional,'reservation measurements')
    for key,m in ev.items():
        if key!='anchor':
            metric_checks(m,width,'loaded')
    height=90 if desktop else 250
    for key in ('pending','filled','optimized','before-visible-unfill','visible-zero-ins','late-fill'):
        reserved(ev[key],height)
    before=ev['before-visible-unfill'];zero=ev['visible-zero-ins']
    require(before['reservation']['top']>=0 and before['reservation']['bottom']<=844
        and zero['ins']['height']==0 and close(zero['reservation']['top'],before['reservation']['top']),
        'Visible zero-content reservation changed')
    if desktop:
        collapsed(ev['desktop-final-unfill'])
        no_shift(ev['desktop-final-unfill'],ev['top-before-collapse'])
    else:
        top=ev['top-before-collapse'];collapsed(top,True)
        require(249<=ev['pending']['pageHeight']-top['pageHeight']<=263,'Missing mobile blank-space reduction')
        no_shift(top,before)
        pre=ev['below-before-collapse'];post=ev['below-after-collapse']
        reserved(pre,height);collapsed(post,True)
        require(pre['reservation']['bottom']<=0 and 249<=pre['pageHeight']-post['pageHeight']<=263
            and close(pre['scrollY']-post['scrollY'],pre['pageHeight']-post['pageHeight'],2),
            'Above-viewport collapse did not preserve scroll position')
        anchor=ev['anchor'];exact(anchor,{'before','after'},'anchor measurements')
        exact(anchor['before'],{'text','top','hit'},'anchor before')
        exact(anchor['after'],{'text','top'},'anchor after')
        require(anchor['before']['hit'] is True and anchor['before']['text']==anchor['after']['text']=='Owned scroll-anchor stress fixture'
            and num(anchor['before']['top']) and 0<=anchor['before']['top']<844
            and close(anchor['before']['top'],anchor['after']['top'],2),'Unstable visible scroll anchor')
        no_shift(post,pre)
    return ad_shots(case)


def inspect(root,mobile_all=False):
    root=evidence_root(root)
    rows=read_json(root/'report.json')
    require(isinstance(rows,list) and len(rows)==9,'Expected six status and three ad cases')
    seen=set();files={'report.json'}
    for row in rows:
        require(isinstance(row,dict) and row.get('result')=='PASS' and row.get('pageErrors')==[],
            'Failed presentation case or browser error')
        group=row.get('group');key=row.get('locale') if group=='status' else row.get('case')
        require(isinstance(key,str) and ((group=='status' and key in LOCALES) or (group=='ad' and key in AD_CHECKS)),'Unexpected presentation case')
        require((group,key) not in seen,'Duplicate presentation case');seen.add((group,key))
        expected=inspect_status(row,mobile_all) if group=='status' else inspect_ad(row)
        shots=row.get('screens')
        require(isinstance(shots,list) and len(shots)==len(expected) and all(isinstance(s,str) for s in shots) and set(shots)==expected,'Unexpected screenshot inventory')
        for name in expected:
            w,h=png_dimensions(root/name)
            if group=='ad':
                height=row['evidence']['top-before-collapse']['pageHeight'] if name.endswith('-full.png') else 844
                require(w==row['width'] and close(h,height,2),'Incorrect raw ad viewport capture')
            else:
                header=row['evidence']['header']['geometry']
                require(close(w,header['w'],2) and 20<=h<16000,'Incorrect raw status crop')
                if name.endswith('-header.png'):
                    require(close(h,header['h'],2),'Incorrect header crop')
                if name.endswith('-warning.png'):
                    require(h>=row['evidence']['warningRect']['height'],'Incorrect warning crop')
        files.update(expected)
    require(seen=={('status',k) for k in LOCALES}|{('ad',k) for k in AD_CHECKS},'Presentation coverage mismatch')
    require(len(files)==34 and {p.name for p in root.iterdir()}-{MANIFEST}==files,
        'Missing/unexpected raw evidence files')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False,mobile_all=False):
    return verify_manifest(root,inspect(root,mobile_all),create,'Raw presentation evidence changed')


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path);ap.add_argument('--create',action='store_true')
    ap.add_argument('--mobile-all',action='store_true')
    args=ap.parse_args();print(verify(args.root,args.create,args.mobile_all))
