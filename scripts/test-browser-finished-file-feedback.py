"""Receipt contract for actual browser-finished-file-smoke measurements only."""
import copy
import unittest
from importlib import import_module

validate=import_module('browser-finished-file-smoke').require_failure_feedback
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
    def test_every_old_failure_can_fail_the_gate(self):
        for key,value in (('inlineCount',0),('inlineCount',2),('duplicateToasts',1),('errorToasts',1),
                          ('line',17),('font',12),('retryHeight',39),('retryHits',[True,True,False,True,True]),
                          ('retryHits',[True]*4),('retryHits',[1]*5),('inlineCount',True)):
            with self.subTest(key=key,value=value),self.assertRaises(AssertionError):
                validate({**GOOD,key:value})

if __name__=='__main__':unittest.main(verbosity=2)
