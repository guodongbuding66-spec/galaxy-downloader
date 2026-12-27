"""Pure display-only collision distinctions and exact local code identity."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'local-engine'))
from desktop_queue_collision import common_title_parts,pending_queue_display_codes
from task_center import _matches_filter,_row_search_text,_tree_values,_queue_code_match_count

class QueueCollisionTests(unittest.TestCase):
    def test_common_middle_keeps_exact_graphemes(self):
        prefix,middle,suffix=common_title_parts(['Owned cafe\u0301 RED final.mp4','Owned cafe\u0301 BLUE final.mp4'])
        self.assertEqual(''.join(prefix),'Owned cafe\u0301 ')
        self.assertEqual([''.join(m) for m in middle],['RED','BLUE'])
        self.assertEqual(''.join(suffix),' final.mp4')
        self.assertIn('e\u0301',prefix)
        p,m,s=common_title_parts(['same name','same name']);self.assertEqual(m,[[],[]])
        self.assertEqual(''.join(p),'same name');self.assertEqual(s,[])
    def test_complete_snapshot_short_prefix_unique_and_stable(self):
        a='1234abcd000000000000000000000001';b='1234abcd100000000000000000000002';c='9876efab000000000000000000000003'
        codes=pending_queue_display_codes([a,b,c],{})
        self.assertEqual(codes[a],'Q-1234ABCD0');self.assertEqual(codes[b],'Q-1234ABCD1');self.assertEqual(codes[c],'Q-9876EFAB')
        self.assertEqual(pending_queue_display_codes([c,b,a],codes),codes)
        self.assertEqual(pending_queue_display_codes([a,c],codes)[a],codes[a])
        self.assertEqual(pending_queue_display_codes([a,a,b],codes),{b:codes[b]})
    def test_new_collision_never_reassigns_already_issued_code(self):
        a='1234abcd000000000000000000000001';b='1234abcd100000000000000000000002'
        before=pending_queue_display_codes([a],{})
        after=pending_queue_display_codes([b,a],before)
        self.assertEqual(before[a],after[a]);self.assertNotEqual(after[a],after[b]);self.assertGreater(len(after[b]),len(after[a]))
    def test_retired_presented_code_never_reused_for_matching_new_id(self):
        a='1234abcd000000000000000000000001';b='1234abcd100000000000000000000002'
        old=pending_queue_display_codes([a],{})[a]
        new=pending_queue_display_codes([b],{},retired={old})[b]
        self.assertNotEqual(old,new);self.assertEqual(new,'Q-1234ABCD1')
        self.assertEqual(_queue_code_match_count([],old.lower(),{old}),2)
        ordinary={'kind':'history','state':'completed','label':'Owned '+old}
        self.assertEqual(_queue_code_match_count([ordinary],old.lower(),{old}),2)

    def test_exact_code_filter_never_prefix_or_other_row(self):
        a={'kind':'queued','state':'queued','label':'Owned', 'queueDisplayCode':'Q-12345678','queueSearchCode':'Q-12345678'}
        b={'kind':'queued','state':'queued','label':'Owned', 'queueDisplayCode':'Q-123456789','queueSearchCode':'Q-123456789'}
        h={'kind':'history','state':'completed','label':'Owned Q-12345678'}
        self.assertEqual(_queue_code_match_count([a,b,h],'q-12345678'),1)
        self.assertTrue(_matches_filter(a,'','q-12345678',exact_queue_code=True));self.assertFalse(_matches_filter(b,'','q-12345678',exact_queue_code=True));self.assertFalse(_matches_filter(h,'','q-12345678',exact_queue_code=True))
        ordinary={'kind':'history','state':'completed','label':'Owned Q-DEADBEEF.mp4'}
        self.assertEqual(_queue_code_match_count([a,b,ordinary],'q-deadbeef'),0);self.assertTrue(_matches_filter(ordinary,'','q-deadbeef'))
        self.assertFalse(_matches_filter(b,'','q-12345678'))
        self.assertEqual(_queue_code_match_count([a,a],'q-12345678'),2)
        self.assertTrue(_matches_filter(a,'','owned'));self.assertTrue(_matches_filter(h,'','owned'));self.assertIn('Q-12345678',_tree_values(a)[4]);self.assertEqual(a['label'],'Owned')
        a['queueDisplayCode']='';self.assertEqual(_tree_values(a)[4],'Owned');self.assertTrue(_matches_filter(a,'','q-12345678',exact_queue_code=True))

if __name__=='__main__':unittest.main(verbosity=2)
