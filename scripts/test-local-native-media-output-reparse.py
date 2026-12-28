"""Native output guard reparse-attribute contract: actual Linux ordinary files,
POSIX symlinks and atomic local no-replace publication, plus a simulated Windows
st_file_attributes bit on those disposable ordinary entries. Only lstat/fstat
metadata is controlled for tagged paths. No Windows OS/junction/rename claim,
network, GUI, extractor, real external process, or user files.
"""
from __future__ import annotations
import argparse, hashlib, json, os, socket, stat, subprocess, sys, tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPARSE=0x400  # stat.FILE_ATTRIBUTE_REPARSE_POINT (Windows ABI)
ARCHIVE=0x20

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    a=p.parse_args();source=a.source.resolve()
    git=lambda *args:subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    assert (git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}'))==(a.expect_commit,a.expect_tree) and not git('status','--porcelain')
    assert not a.out.exists() and os.name=='posix'
    sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
    from native_test_runtime import isolated_runtime
    report={'scope':__doc__,'commit':a.expect_commit,'tree':a.expect_tree,'checks':{},'cases':{},'forbiddenCalls':[],
            'attributes':{'standardPythonConstant':getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',None),
                          'incorrectNamePresent':hasattr(stat,'ST_FILE_ATTRIBUTE_REPARSE_POINT'),'simulatedBit':REPARSE}}
    def check(key,actual,expected):
        assert key not in report['checks'],key
        report['checks'][key]={'actual':actual,'expected':expected,'pass':actual==expected}
    def reject(fn,expected_exception):
        try:fn()
        except expected_exception as exc:return {'rejected':True,'detail':str(exc)}
        return {'rejected':False,'detail':''}
    def forbidden(*args,**kwargs):
        report['forbiddenCalls'].append('forbidden external action')
        raise AssertionError('GUI, network or actual subprocess forbidden')
    def identity(path):
        if path.is_symlink():return {'link':os.readlink(path),'inode':path.lstat().st_ino}
        if not path.is_file():return None
        info=path.stat()
        return {'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'dev':info.st_dev,'ino':info.st_ino,
                'size':info.st_size,'mtimeNs':info.st_mtime_ns}
    class TaggedStat:
        def __init__(self,actual,flags):
            self.actual=actual;self.st_file_attributes=flags
        def __getattr__(self,key):return getattr(self.actual,key)
    @contextmanager
    def tagged_lstat(paths,flags):
        real=Path.lstat;observations=[]
        def observed(path,*args,**kwargs):
            info=real(path,*args,**kwargs)
            if path in paths:
                observations.append(str(path))
                return TaggedStat(info,flags)
            return info
        with patch.object(Path,'lstat',observed):yield observations
    with tempfile.TemporaryDirectory(prefix='r130-native-reparse-') as d:
        root=Path(d).resolve()
        os.environ.update(isolated_runtime(root/'runtime'))
        for key in ('HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME'):
            directory=root/key.lower();directory.mkdir();os.environ[key]=str(directory)
        import tkinter as tk
        with (patch.object(tk.Tk,'__init__',forbidden),patch.object(tk.Toplevel,'__init__',forbidden),
              patch.object(socket,'create_connection',forbidden),patch.object(socket,'getaddrinfo',forbidden),
              patch.object(socket.socket,'connect',forbidden),patch.object(socket.socket,'connect_ex',forbidden),
              patch.object(subprocess,'Popen',forbidden)):
            import native_media_output as n
            body=b'Owner-authored ordinary local safety fixture; not external media.\n'
            digest=hashlib.sha256(body).hexdigest()
            check('native_attr_bit_only_is_reparse',n._reparse(SimpleNamespace(st_file_attributes=REPARSE)),True)
            check('native_attr_combined_archive_and_reparse',n._reparse(SimpleNamespace(st_file_attributes=REPARSE|ARCHIVE)),True)
            check('native_archive_only_not_reparse',n._reparse(SimpleNamespace(st_file_attributes=ARCHIVE)),False)
            check('native_no_windows_attribute_not_reparse',n._reparse(SimpleNamespace()),False)
            for scenario in ('ordinary','archive-only-simulated','actual-source-symlink','actual-target-parent-symlink',
                             'simulated-source-reparse','simulated-source-parent-reparse','simulated-target-root-reparse',
                             'simulated-target-parent-reparse'):
                case=root/scenario;case.mkdir();src_root=case/'source';dst_root=case/'destination';src_root.mkdir();dst_root.mkdir()
                src_parent=src_root/'nested';dst_parent=dst_root/'nested';src_parent.mkdir();dst_parent.mkdir()
                src=src_parent/'Owned.bin';dst=dst_parent/src.name
                guard=case/'unrelated-owned-guard.bin';guard.write_bytes(b'Unrelated own file intact.');guard_before=identity(guard)
                src.write_bytes(body);src_before=identity(src)
                src_root_id=n._dir_identity(src_root);dst_root_id=n._dir_identity(dst_root)
                real_alias=None
                if scenario=='actual-source-symlink':
                    real_alias=case/'original-source';src.rename(real_alias);src.symlink_to(real_alias)
                if scenario=='actual-target-parent-symlink':
                    real_alias=case/'alternate-parent';dst_parent.rename(real_alias);dst_parent.symlink_to(real_alias,target_is_directory=True)
                observations=[];flags=REPARSE
                paths={'simulated-source-reparse':{src},
                       'simulated-source-parent-reparse':{src_parent},
                       'simulated-target-root-reparse':{dst_root},
                       'simulated-target-parent-reparse':{dst_parent},
                       'archive-only-simulated':{src,src_parent,dst_parent,dst_root}}.get(scenario,set())
                if scenario=='archive-only-simulated':flags=ARCHIVE
                with tagged_lstat(paths,flags) as seen:
                    outcome=reject(lambda:n._publish_no_replace(src,dst,src_root,dst_root,src_root_id,dst_root_id,lambda:False),n.MediaOutputError)
                    observations=list(seen)
                expect_block=scenario not in ('ordinary','archive-only-simulated')
                ncheck=lambda key,actual,expected:check(scenario+'_'+key,actual,expected)
                ncheck('expected_decision',outcome['rejected'],expect_block)
                ncheck('actual_original_guard_unmodified',identity(guard),guard_before)
                if paths:ncheck('actual_tagged_lstat_path_observed',bool(observations),True)
                if expect_block:
                    ncheck('no_final_file_after_refusal',not dst.exists(),True)
                    if scenario=='actual-source-symlink':
                        ncheck('own_symlink_and_original_unchanged',src.is_symlink() and identity(real_alias)==src_before,True)
                    else:ncheck('private_original_not_removed_or_changed',identity(src),src_before)
                    if scenario=='actual-target-parent-symlink':
                        ncheck('alternate_directory_untouched',not list(real_alias.iterdir()),True)
                else:
                    ncheck('actual_ordinary_published_same_inode_sha_mtime',identity(dst),src_before)
                    ncheck('published_only_own_original_source_removed',not src.exists(),True)
                report['cases'][scenario]={'decision':outcome,'taggedAttribute':flags if paths else None,
                    'taggedPathsObserved':observations,'originalIdentity':src_before,'sourceAfter':identity(src),'finalAfter':identity(dst)}
            # Real path metadata and descriptor metadata separately exercise
            # the same ordinary-file guard. A flagged actual fixture must not
            # be read/copied even when path/descriptor inode and size agree.
            for scenario in ('read-path-reparse','read-descriptor-reparse'):
                case=root/scenario;case.mkdir();src=case/'source.bin';dst=case/'new-copy.bin';src.write_bytes(body);before=identity(src)
                observed=[]
                if scenario=='read-path-reparse':
                    with tagged_lstat({src},REPARSE) as obs:
                        outcome=reject(lambda:n._read_checked(src,lambda:False,target=dst),n.MediaOutputError);observed=list(obs)
                else:
                    real_fstat=os.fstat
                    def observed_fd(fd):
                        actual=real_fstat(fd)
                        if (actual.st_dev,actual.st_ino)==(before['dev'],before['ino']):
                            observed.append(fd);return TaggedStat(actual,REPARSE)
                        return actual
                    with patch.object(os,'fstat',observed_fd):
                        outcome=reject(lambda:n._read_checked(src,lambda:False,target=dst),n.MediaOutputError)
                check(scenario+'_attribute_observed',bool(observed),True)
                check(scenario+'_checked_read_refused',outcome['rejected'],True)
                check(scenario+'_private_copy_not_created',not dst.exists(),True)
                check(scenario+'_ordinary_original_unchanged',identity(src),before)
                report['cases'][scenario]={'decision':outcome,'attributeObserved':bool(observed),'sourceAfter':identity(src),'copyAfter':identity(dst)}
            # A real publication produces a final folder receipt. Later
            # simulated reparse metadata must invalidate that explicit final
            # authority, even with the identical actual local inode/hash.
            case=root/'published-folder-recheck';case.mkdir();src_root=case/'source';dst_root=case/'destination'
            src_root.mkdir();dst_root.mkdir();dst_parent=dst_root/'nested';dst_parent.mkdir()
            src=src_root/'Owned.bin';src.write_bytes(body);dst=dst_parent/src.name;before=identity(src)
            n._publish_no_replace(src,dst,src_root,dst_root,n._dir_identity(src_root),n._dir_identity(dst_root),lambda:False)
            proof=n.PublishedFolderReceipt(dst,n._identity_chain(dst_root,dst_parent),n._file_stamp(dst))
            check('actual_published_folder_receipt_valid',proof.current_folder()==dst_parent,True)
            receipts={}
            for key,path in [('file',dst),('parent',dst_parent),('root',dst_root)]:
                with tagged_lstat({path},REPARSE) as obs:
                    folder=proof.current_folder()
                    check('simulated_published_'+key+'_tag_observed',bool(obs),True)
                check('simulated_published_'+key+'_receipt_rejected',folder is None,True)
                receipts[key]={'folder':str(folder or ''),'actualFinalAfter':identity(dst)}
            check('published_receipt_recovers_when_ordinary_again',proof.current_folder()==dst_parent,True)
            check('actual_final_file_preserved_exact_identity',identity(dst),before)
            report['cases']['published-folder-recheck']=receipts
            # Ordinary empty private folders are not final output. A flagged
            # descendant makes presence/cleanup/navigation uncertain.
            stage=root/'recovery';stage.mkdir();subdir=stage/'empty';subdir.mkdir();stage_id=n._dir_identity(stage)
            check('actual_empty_recovery_no_content',n.recovery_has_content(stage,stage_id),False)
            with tagged_lstat({subdir},REPARSE) as obs:
                uncertain=n.recovery_has_content(stage,stage_id)
                check('simulated_recovery_tag_observed',bool(obs),True)
            check('simulated_recovery_reparse_is_uncertain_content',uncertain,True)
            check('actual_empty_recovery_untouched',list(subdir.iterdir()),[])
    check('forbidden_external_calls',report['forbiddenCalls'],[])
    report['passed']=sum(x['pass'] for x in report['checks'].values());report['total']=len(report['checks'])
    report['failed']=[k for k,v in report['checks'].items() if not v['pass']]
    a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(f"{report['passed']}/{report['total']}")
    for k in report['failed']:
        v=report['checks'][k];print(k,repr(v['actual']),'!=',repr(v['expected']))
    return int(bool(report['failed']))
if __name__=='__main__':raise SystemExit(main())
