"""Strict inventory and hashes of the real R38 browser screenshots/report."""
import hashlib
import json
from pathlib import Path
import struct

LOCALES={'en':1366,'zh':320,'zh-tw':320,'ja':390,'es':390,'ru':320}
MANIFEST='manifest.json'
COMMON={'inlineParseStatus','parseToastAbsent','pointerNextControl','keyboardFocusVisible','unknownReceiptReadable',
        'persistentInlineWarning','warningStillVisible','retryFence','noAccidentalDuplicate','opaqueMarker',
        'reviewControlVisible','keyboardReviewFocus','reviewWithoutWrite','reviewClearedMarker','noHorizontalOverflow','noErrors'}
PRIMARY={'cancelIndependent','reloadReview','acceptedClearsFence','definiteRejectionClearsFence'}
SHOTS=('parse-next-control','parse-keyboard-focus','ack-unknown-immediate','ack-unknown-after-4s','explicit-review-unlocked')
PRIMARY_SHOTS=('same-tab-reloaded-warning','explicit-later-accept','definite-rejection-unlocked')

def require(ok,message):
    if not ok:raise ValueError(message)

def expected_checks(locale):
    return COMMON | (PRIMARY if locale in ('en','zh') else set())

def expected_shots(locale):
    return {locale+'-'+name+'.png' for name in SHOTS+(PRIMARY_SHOTS if locale in ('en','zh') else ())}

def inspect(root):
    root=Path(root)
    rows=json.loads((root/'report.json').read_text(encoding='utf-8'))
    require(isinstance(rows,list) and len(rows)==len(LOCALES),'Incorrect toast-interruption locale count')
    seen=set();files={'report.json'}
    for row in rows:
        locale=row.get('locale')
        require(locale in LOCALES and locale not in seen and row.get('width')==LOCALES[locale],'Missing or duplicate toast locale/width')
        seen.add(locale);checks=row.get('checks')
        require(isinstance(checks,dict) and set(checks)==expected_checks(locale) and all(v is True for v in checks.values()),'Missing or failed toast assertion')
        require(row.get('result')=='PASS' and row.get('errors')==[] and row.get('successToastRect') is None,'Toast overlay or browser errors')
        require(row.get('postCount')==(3 if locale in ('en','zh') else 1) and row.get('cancelCount')==(1 if locale in ('en','zh') else 0),'Unexpected local bridge dispatch count')
        shots=row.get('screens');expected=expected_shots(locale)
        require(isinstance(shots,list) and len(shots)==len(expected) and set(shots)==expected,'Unexpected toast screenshot inventory')
        for name in expected:
            path=root/name;require(path.is_file() and not path.is_symlink(),'Unsafe or missing screenshot')
            header=path.read_bytes()[:24]
            require(len(header)==24 and header[:8]==b'\x89PNG\r\n\x1a\n' and header[12:16]==b'IHDR' and struct.unpack('>II',header[16:24])==(LOCALES[locale],844),'Incorrect raw viewport capture')
        files.update(expected)
    require(seen==set(LOCALES),'Toast coverage mismatch')
    require({p.name for p in root.iterdir()}-{MANIFEST}==files,'Missing or unexpected toast evidence file')
    return {name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in sorted(files)}

def verify(root,create=False):
    root=Path(root);actual=inspect(root);manifest=root/MANIFEST
    if create:manifest.write_text(json.dumps(actual,sort_keys=True),encoding='utf-8')
    require(json.loads(manifest.read_text(encoding='utf-8'))==actual,'Toast-interruption raw evidence changed')
    return hashlib.sha256(manifest.read_bytes()).hexdigest()
