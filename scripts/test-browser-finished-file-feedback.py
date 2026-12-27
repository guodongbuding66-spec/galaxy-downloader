"""Receipt contract for actual browser-finished-file-smoke measurements only."""
import copy
import unittest
from importlib import import_module

contract=import_module('browser-finished-file-smoke')
validate=contract.require_failure_feedback
GOOD={
    'sameLiveRegion':True,'roleAlert':True,'atomic':True,'descriptionAttached':True,'onlyUniqueId':True,
    'inlineVisible':True,'inlineHit':True,'noOverflow':True,'retryEnabled':True,'retryVisible':True,'noRawDiagnostic':True,
    'inlineCount':1,'duplicateToasts':0,'errorToasts':0,'font':13,'line':20,'retryHeight':40,'retryHits':[True]*5
}

class Feedback(unittest.TestCase):
    def test_readable_unique_associated_feedback(self):
        validate(copy.deepcopy(GOOD))
    def test_every_boolean_is_mandatory(self):
        for key,value in GOOD.items():
            if type(value) is bool:
                with self.subTest(key=key), self.assertRaises(AssertionError):
                    validate({**GOOD,key:False})
    def test_only_pinned_core_assets_can_precede_explicit_recovery(self):
        allowed=[f'https://{h}/npm/@ffmpeg/core@0.12.9/dist/esm/{n}'
                 for h in ('cdn.jsdelivr.net','cdn.jsdmirror.com') for n in ('ffmpeg-core.js','ffmpeg-core.wasm')]
        contract.require_initial_engine_probes('engine-error',allowed)
        contract.require_initial_engine_probes('media-error',[])
        for bad in (allowed[:2],allowed+[allowed[0]],allowed+['https://fixture.invalid/media.mp4'],
                    allowed+['https://cdn.jsdelivr.net/npm/@ffmpeg/core@0.12.8/dist/esm/ffmpeg-core.js']):
            with self.subTest(bad=bad), self.assertRaises(AssertionError):contract.require_initial_engine_probes('engine-error',bad)
        with self.assertRaises(AssertionError):contract.require_initial_engine_probes('media-error',allowed)
    def test_every_old_failure_can_fail_the_gate(self):
        for key,value in (('inlineCount',0),('inlineCount',2),('duplicateToasts',1),('errorToasts',1),
                          ('line',17),('font',12),('retryHeight',39),('retryHits',[True,True,False,True,True]),
                          ('retryHits',[True]*4),('retryHits',[1]*5),('inlineCount',True)):
            with self.subTest(key=key,value=value),self.assertRaises(AssertionError):
                validate({**GOOD,key:value})

if __name__=='__main__':unittest.main(verbosity=2)
