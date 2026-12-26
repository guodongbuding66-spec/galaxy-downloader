"""Validate browser terminal-state report inventory and original PNG hashes.

This is a receipt integrity check, not an independent substitute for the real
browser assertions or proof of actual native media transfers.
"""
import hashlib
import json
from pathlib import Path
import struct

LOCALES = ('en','zh','zh-tw','ja','es','ru')
CASES = ('track','job-progress','processing','partial','archive','empty',
         'archive-uncertain','legacy-failed','cancelled','completed','legacy-completed',
         'legacy-busy','malformed-busy','terminal-busy')
EXPECTED = {(locale,case) for locale in LOCALES for case in (CASES if locale in ('en','zh') else ('partial',))}
MANIFEST = 'manifest.json'

def required_checks(case):
    checks={'detail','terminal','latestInLocale','localizedLabel','boundedOrUnknown','progressSemantics','noHorizontalOverflow','statusFontReadable'}
    if case in ('track','job-progress'):checks.add('ariaPercent')
    if case not in ('track','job-progress','processing','legacy-busy','malformed-busy'):
        checks.add('terminalNoProgressbar')
        if case in ('partial','terminal-busy','completed'):checks.add('partialCounts')
        if case!='terminal-busy':checks.add('nextActionEnabled')
    return checks


def require(condition,message):
    if not condition:raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect(root):
    root=Path(root)
    report=root/'report.json'
    rows=json.loads(report.read_text(encoding='utf-8'))
    require(isinstance(rows,list) and len(rows)==len(EXPECTED),'Missing or duplicate terminal UI cases')
    seen=set()
    names={'report.json'}
    for row in rows:
        key=(row.get('locale'),row.get('case'))
        require(key in EXPECTED and key not in seen,'Unexpected or duplicate terminal UI case')
        seen.add(key)
        require(row.get('result')=='PASS' and row.get('pageErrors')==[],'Terminal UI assertion failed')
        checks=row.get('checks')
        require(isinstance(checks,dict) and set(checks)==required_checks(key[1]) and all(value is True for value in checks.values()),'Missing or failed terminal UI check')
        shot=f'{key[0]}-{key[1]}.png'
        require(row.get('screenshot')==shot,'Unexpected screenshot filename')
        header=(root/shot).read_bytes()[:24]
        require(len(header)==24 and header[:8]==b'\x89PNG\r\n\x1a\n' and header[12:16]==b'IHDR' and all(0<n<16000 for n in struct.unpack('>II',header[16:24])),'Invalid original PNG')
        names.add(shot)
    require(seen==EXPECTED,'Terminal UI coverage mismatch')
    require({p.name for p in root.iterdir()}-{MANIFEST}==names,'Missing/unexpected terminal UI report files')
    return {name:digest(root/name) for name in sorted(names)}


def verify(root,create=False):
    root=Path(root)
    manifest=root/MANIFEST
    actual=inspect(root)
    if create:
        manifest.write_text(json.dumps(actual,sort_keys=True),encoding='utf-8')
    require(json.loads(manifest.read_text(encoding='utf-8'))==actual,'Terminal UI original evidence changed')
    return digest(manifest)
