"""Strict inventory and hashes of the real R38 browser screenshots/report."""
from visual_evidence_integrity import (digest_file, evidence_root, png_dimensions, read_json, require, verify_manifest)

LOCALES={'en':1366,'zh':320,'zh-tw':320,'ja':390,'es':390,'ru':320}
MANIFEST='manifest.json'
COMMON={'inlineParseStatus','parseToastAbsent','pointerNextControl','keyboardFocusVisible','unknownReceiptReadable',
        'persistentInlineWarning','warningStillVisible','retryFence','noAccidentalDuplicate','opaqueMarker',
        'reviewControlVisible','keyboardReviewFocus','reviewWithoutWrite','reviewClearedMarker','noHorizontalOverflow','noErrors'}
PRIMARY={'cancelIndependent','reloadReview','acceptedClearsFence','definiteRejectionClearsFence'}
SHOTS=('parse-next-control','parse-keyboard-focus','ack-unknown-immediate','ack-unknown-after-4s','explicit-review-unlocked')
PRIMARY_SHOTS=('same-tab-reloaded-warning','explicit-later-accept','definite-rejection-unlocked')

def expected_checks(locale):
    return COMMON | (PRIMARY if locale in ('en','zh') else set())

def expected_shots(locale):
    return {locale+'-'+name+'.png' for name in SHOTS+(PRIMARY_SHOTS if locale in ('en','zh') else ())}

def inspect(root):
    root=evidence_root(root)
    rows=read_json(root/'report.json')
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
            require(png_dimensions(root/name)==(LOCALES[locale],844),'Incorrect raw viewport capture')
        files.update(expected)
    require(seen==set(LOCALES),'Toast coverage mismatch')
    require({p.name for p in root.iterdir()}-{MANIFEST}==files,'Missing or unexpected toast evidence file')
    return {name:digest_file(root/name) for name in sorted(files)}

def verify(root,create=False):
    return verify_manifest(root,inspect(root),create,'Toast-interruption raw evidence changed')
