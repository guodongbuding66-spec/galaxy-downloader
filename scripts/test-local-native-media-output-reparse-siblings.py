"""Independent aria2 OR NFO reparse guard contract (select --scope).
Actual self-owned Linux ordinary files/dirs, POSIX alias controls and actual
producer/publisher operations; st_file_attributes 0x400 supplied only by a
controlled lstat/fstat proxy on selected real fixture entries. This proves
the attribute branch, not actual Windows junctions or Windows rename behavior.
No GUI, network, real extractor/subprocess or user files.
"""
from __future__ import annotations
import argparse, hashlib, io, json, os, socket, stat, subprocess, sys, tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET
REPARSE=0x400
ARCHIVE=0x20

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scope',choices=('aria2','nfo'),required=True);p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    a=p.parse_args();source=a.source.resolve()
    git=lambda *args:subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    assert (git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}'))==(a.expect_commit,a.expect_tree) and not git('status','--porcelain')
    assert not a.out.exists() and os.name=='posix'
    sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
    from native_test_runtime import isolated_runtime
    report={'scope':__doc__,'component':a.scope,'commit':a.expect_commit,'tree':a.expect_tree,'checks':{},'cases':{},'forbiddenCalls':[]}
    def check(k,actual,expected):
        assert k not in report['checks'],k
        report['checks'][k]={'actual':actual,'expected':expected,'pass':actual==expected}
    def forbidden(*args,**kwargs):
        report['forbiddenCalls'].append('forbidden external action')
        raise AssertionError('No GUI, network, actual child process')
    def refusal(fn,kind):
        try:fn()
        except kind as exc:return {'refused':True,'detail':str(exc)}
        return {'refused':False,'detail':''}
    def identity(path):
        if path.is_symlink():return {'link':os.readlink(path),'inode':path.lstat().st_ino}
        if not path.is_file():return None
        x=path.stat()
        return {'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'dev':x.st_dev,'ino':x.st_ino,'mtimeNs':x.st_mtime_ns,'size':x.st_size}
    class Tagged:
        def __init__(self,real,flags):self.real=real;self.st_file_attributes=flags
        def __getattr__(self,k):return getattr(self.real,k)
    @contextmanager
    def tagged_paths(paths,flags=REPARSE):
        real=Path.lstat;visits=[]
        def tagged(path,*args,**kwargs):
            info=real(path,*args,**kwargs)
            if path in paths:
                visits.append(str(path));return Tagged(info,flags)
            return info
        with patch.object(Path,'lstat',tagged):yield visits
    @contextmanager
    def tagged_fd(path,flags=REPARSE):
        real=os.fstat;expected=path.stat();visits=[]
        def tagged(fd):
            info=real(fd)
            if (info.st_dev,info.st_ino)==(expected.st_dev,expected.st_ino):
                visits.append(fd);return Tagged(info,flags)
            return info
        with patch.object(os,'fstat',tagged):yield visits
    with tempfile.TemporaryDirectory(prefix='r130-'+a.scope+'-reparse-') as d:
        root=Path(d).resolve()
        os.environ.update(isolated_runtime(root/'runtime'))
        for key in ('HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME'):
            directory=root/key.lower();directory.mkdir();os.environ[key]=str(directory)
        import tkinter as tk
        with (patch.object(tk.Tk,'__init__',forbidden),patch.object(tk.Toplevel,'__init__',forbidden),
              patch.object(socket,'create_connection',forbidden),
              patch.object(socket,'getaddrinfo',forbidden),patch.object(socket.socket,'connect',forbidden),
              patch.object(socket.socket,'connect_ex',forbidden),patch.object(subprocess,'Popen',forbidden)):
            if a.scope=='aria2':
                import aria2_output_guard as g
                body=b'Self-owned direct file payload, no external transfer.\n'
                check('bit_reparse_recognized',g._reparse(SimpleNamespace(st_file_attributes=REPARSE)),True)
                check('bit_archive_plus_reparse_recognized',g._reparse(SimpleNamespace(st_file_attributes=ARCHIVE|REPARSE)),True)
                check('archive_only_ordinary',g._reparse(SimpleNamespace(st_file_attributes=ARCHIVE)),False)
                check('ordinary_posix_no_flag',g._reparse(SimpleNamespace()),False)
                for scenario in ('ordinary-direct','archive-only-direct','real-root-alias','simulated-root-reparse',
                                 'real-stage-file-alias','simulated-stage-file-reparse','simulated-torrent-child-dir-reparse',
                                 'simulated-stage-reparse-after-child-exit'):
                    case=root/scenario;case.mkdir();downloads=case/'downloads';downloads.mkdir()
                    guardfile=case/'unrelated-owned.bin';guardfile.write_bytes(b'Keep this owned file.');guard_before=identity(guardfile)
                    direct=scenario!='simulated-torrent-child-dir-reparse'
                    if scenario=='real-root-alias':
                        alias=case/'root-alias';alias.symlink_to(downloads,target_is_directory=True)
                        outcome=refusal(lambda:g.directory_identity(alias),g.Aria2TransferError)
                        check(scenario+'_actual_alias_refused',outcome['refused'],True)
                        check(scenario+'_real_root_empty_untouched',list(downloads.iterdir()),[])
                        check(scenario+'_unrelated_file_untouched',identity(guardfile),guard_before)
                        report['cases'][scenario]=outcome;continue
                    guard=g.Aria2OutputGuard(downloads,g.directory_identity(downloads),'Owned.bin' if direct else '',direct=direct)
                    try:
                        if scenario=='simulated-root-reparse':
                            with tagged_paths({downloads}) as obs:decision=refusal(guard.prepare,g.Aria2TransferError)
                            check(scenario+'_attribute_seen',bool(obs),True)
                            check(scenario+'_prepare_refuses',decision['refused'],True)
                            check(scenario+'_no_owned_stage_created',list(downloads.iterdir()),[])
                            report['cases'][scenario]={'decision':decision,'createdStage':str(guard.stage or '')};continue
                        stage,name,_=guard.prepare()
                        artifact=stage/(name or 'Related')
                        if not direct:artifact.mkdir();artifact=artifact/'Owned.bin'
                        artifact.write_bytes(body);before=identity(artifact)
                        if scenario=='real-stage-file-alias':
                            moved=case/'own-moved-source.bin';artifact.rename(moved);artifact.symlink_to(moved)
                            decision=refusal(lambda:guard.child_exited(0),g.Aria2TransferError)
                            check(scenario+'_child_manifest_refuses',decision['refused'],True)
                            check(scenario+'_actual_link_and_original_preserved',artifact.is_symlink() and identity(moved)==before,True)
                            check(scenario+'_not_ready',guard.ready,False)
                            report['cases'][scenario]=decision;continue
                        if scenario in ('simulated-stage-file-reparse','simulated-torrent-child-dir-reparse'):
                            flagged=artifact if direct else artifact.parent
                            with tagged_paths({flagged}) as obs:decision=refusal(lambda:guard.child_exited(0),g.Aria2TransferError)
                            check(scenario+'_attribute_seen',bool(obs),True)
                            check(scenario+'_manifest_refuses',decision['refused'],True)
                            check(scenario+'_not_ready',guard.ready,False)
                            check(scenario+'_integrity_failed',guard.integrity_failed,True)
                            check(scenario+'_actual_source_unchanged',identity(artifact),before)
                            report['cases'][scenario]=decision;continue
                        final=downloads/'Owned.bin'
                        if scenario=='simulated-stage-reparse-after-child-exit':
                            guard.child_exited(0);assert guard.ready
                            with tagged_paths({artifact}) as obs:decision=refusal(guard.publish,g.Aria2TransferError)
                            check(scenario+'_attribute_seen',bool(obs),True)
                            check(scenario+'_actual_publish_refused',decision['refused'],True)
                            check(scenario+'_no_real_final',not final.exists(),True)
                            check(scenario+'_staged_original_preserved',identity(artifact),before)
                            report['cases'][scenario]={'decision':decision,'actualFinal':identity(final),'actualStage':identity(artifact)}
                        else:
                            if scenario=='archive-only-direct':
                                with tagged_paths({downloads,stage,artifact,final},ARCHIVE) as obs:
                                    guard.child_exited(0);guard.publish()
                                check(scenario+'_archive_attr_seen',bool(obs),True)
                            else:guard.child_exited(0);guard.publish()
                            check(scenario+'_actual_no_replace_publication_same_inode_sha',identity(final),before)
                            check(scenario+'_original_owned_stage_file_removed',not artifact.exists(),True)
                            check(scenario+'_confirmed_output_exact',guard.confirmed_output_path(),final)
                            if scenario=='ordinary-direct':
                                for key,flagged in [('final',final),('root',downloads)]:
                                    with tagged_paths({flagged}) as obs:
                                        path=guard.confirmed_output_path()
                                        check('published_'+key+'_simulated_attribute_seen',bool(obs),True)
                                    check('published_'+key+'_simulated_confirmed_path_refused',path is None,True)
                                check('actual_confirmed_output_recovers_when_ordinary',guard.confirmed_output_path(),final)
                                check('actual_published_original_still_unchanged',identity(final),before)
                            report['cases'][scenario]={'actualFinal':identity(final),'sourceBefore':before}
                    finally:
                        guard.release()
                        # Check every case, including the intentional early
                        # exits for root/stage/manifest refusals.
                        check(scenario+'_unrelated_file_untouched',identity(guardfile),guard_before)
                # Verified HTTP ranges imports this same aria2 guard. Check
                # both actual fstat admission points with real owned disk
                # descriptors; the initial response body is a self-generated
                # in-memory fixture, not an HTTP or external request.
                from verified_http_ranges import RangeCheckpoint, VerifiedSpan, VerifiedETagTransfer, PREFIX_BYTES
                from email.message import Message
                case=root/'range-checkpoint-descriptor';case.mkdir();payload=case/'Owned.bin';payload.write_bytes(body)
                before=identity(payload);url='https://fixture.invalid/owned.bin';tag='"owned-r130"'
                def checkpoint():
                    cp=RangeCheckpoint(url,tag,len(body),payload.name,{},(before['dev'],before['ino']))
                    cp.record(VerifiedSpan(0,len(body),hashlib.sha256(body).digest()))
                    return cp
                ordinary=checkpoint()
                with payload.open('rb') as handle:correct=ordinary.verify_local(handle,final=True,cancelled=lambda:False)
                check('range_checkpoint_ordinary_real_descriptor_verified',correct,True)
                check('range_checkpoint_ordinary_full_coverage_and_final_stamp',ordinary.verified_bytes==len(body) and ordinary.final_stamp is not None,True)
                flagged=checkpoint()
                with tagged_fd(payload) as obs,payload.open('rb') as handle:
                    decision=refusal(lambda:flagged.verify_local(handle,final=True,cancelled=lambda:False),g.Aria2TransferError)
                    got=bool(obs)
                check('range_checkpoint_reparse_fstat_observed',got,True)
                check('range_checkpoint_reparse_fstat_refused',decision['refused'],True)
                check('range_checkpoint_reparse_never_receives_final_stamp',flagged.final_stamp is None,True)
                check('range_checkpoint_original_identity_untouched',identity(payload),before)
                report['cases']['range-checkpoint-descriptor']={'ordinaryFinalStamp':ordinary.final_stamp,'reparseDecision':decision,
                    'reparseFinalStamp':flagged.final_stamp,'actualFile':identity(payload)}
                data=bytes(range(256))* (2*PREFIX_BYTES//256)
                class OwnedResponse:
                    status=200
                    def __init__(self):
                        self.headers=Message();self.headers['ETag']=tag;self.headers['Accept-Ranges']='bytes'
                        self.body=io.BytesIO(data);self.read_calls=0
                    def geturl(self):return url
                    def read(self,amount):
                        self.read_calls+=1;return self.body.read(amount)
                for scenario in ('range-initial-ordinary-descriptor','range-initial-reparse-descriptor'):
                    case=root/scenario;case.mkdir();stage=case/'stage';stage.mkdir()
                    path=stage/'Owned.bin';response=OwnedResponse();progress=[]
                    transfer=VerifiedETagTransfer(url,stage,path.name,(),lambda *values:progress.append(values),
                                                 connections=1,checkpoint=None,enable_ranges=True)
                    guard=case/'unrelated-owned.bin';guard.write_bytes(b'Own unrelated original.');guard_before=identity(guard)
                    if scenario=='range-initial-ordinary-descriptor':
                        code,message=transfer._download_response(response,len(data),path.name)
                        check(scenario+'_actual_fixture_bytes_written',(code,identity(path)['sha256'],identity(path)['size']),
                              (0,hashlib.sha256(data).hexdigest(),len(data)))
                        check(scenario+'_actual_checkpoint_full_coverage',transfer.checkpoint is not None and
                              transfer.checkpoint.verified_bytes==len(data) and transfer.checkpoint.final_stamp is not None,True)
                        check(scenario+'_response_body_read',response.read_calls>0,True)
                    else:
                        real=os.fstat;observed=[]
                        def tag_new_fd(fd):
                            info=real(fd)
                            # Only the newly-created, owned staged file gets
                            # the simulated Windows attribute; all data I/O
                            # and identities remain the original Linux ones.
                            if path.exists():
                                actual=path.stat()
                                if (info.st_dev,info.st_ino)==(actual.st_dev,actual.st_ino):
                                    observed.append(fd);return Tagged(info,REPARSE)
                            return info
                        with patch.object(os,'fstat',tag_new_fd):
                            decision=refusal(lambda:transfer._download_response(response,len(data),path.name),g.Aria2TransferError)
                        check(scenario+'_reparse_fstat_observed',bool(observed),True)
                        check(scenario+'_initial_new_descriptor_refuses',decision['refused'],True)
                        check(scenario+'_no_response_body_read',response.read_calls,0)
                        check(scenario+'_no_checkpoint_authority',transfer.checkpoint is None,True)
                        check(scenario+'_no_bytes_written_to_new_stage',path.stat().st_size if path.exists() else 0,0)
                    check(scenario+'_unrelated_guard_unchanged',identity(guard),guard_before)
                    report['cases'][scenario]={'realStageFile':identity(path),'responseReadCalls':response.read_calls,
                        'checkpointExists':transfer.checkpoint is not None,'scope':'self-generated response bytes, real file descriptor, no network'}
            else:
                import nfo_integration_policy as g
                from nfo_sidecar import NfoSidecarError
                sample=json.dumps({'title':'Owner-authored NFO fixture','id':'owned-fixture'}).encode()
                for scenario in ('ordinary-nfo','archive-only-nfo','real-info-file-alias',
                                 'simulated-output-dir-reparse','simulated-temp-dir-reparse','simulated-temp-parent-reparse',
                                 'simulated-info-file-reparse','simulated-info-descriptor-reparse'):
                    case=root/scenario;case.mkdir();downloads=case/'downloads';downloads.mkdir();stage_parent=case/'stages';stage_parent.mkdir()
                    stage=stage_parent/'private';stage.mkdir();info=stage/'Owned.info.json';info.write_bytes(sample);before=identity(info)
                    guard=case/'unrelated-owned.bin';guard.write_bytes(b'Keep this own file.');guard_before=identity(guard)
                    if scenario.startswith('simulated-') and scenario.endswith('dir-reparse') or scenario=='simulated-temp-parent-reparse':
                        flagged={'simulated-output-dir-reparse':downloads,'simulated-temp-dir-reparse':stage,'simulated-temp-parent-reparse':stage_parent}[scenario]
                        with tagged_paths({flagged}) as obs:decision=refusal(lambda:g._workspace_for_paths(stage,downloads),NfoSidecarError)
                        check(scenario+'_attribute_seen',bool(obs),True)
                        check(scenario+'_workspace_admission_refuses',decision['refused'],True)
                        check(scenario+'_original_info_preserved',identity(info),before)
                        check(scenario+'_no_nfo_created',list(downloads.iterdir()),[])
                        report['cases'][scenario]=decision
                    elif scenario=='real-info-file-alias':
                        moved=case/'original-info.json';info.rename(moved);info.symlink_to(moved)
                        workspace=g._workspace_for_paths(stage,downloads)
                        decision=refusal(lambda:workspace.record(info),NfoSidecarError)
                        check(scenario+'_actual_info_link_refused',decision['refused'],True)
                        check(scenario+'_actual_link_original_untouched',info.is_symlink() and identity(moved)==before,True)
                        check(scenario+'_nothing_recorded',len(workspace.recorded),0)
                        report['cases'][scenario]=decision
                    elif scenario=='simulated-info-file-reparse':
                        workspace=g._workspace_for_paths(stage,downloads)
                        with tagged_paths({info}) as obs:decision=refusal(lambda:workspace.record(info),NfoSidecarError)
                        check(scenario+'_attribute_seen',bool(obs),True)
                        check(scenario+'_record_refuses',decision['refused'],True)
                        check(scenario+'_nothing_recorded',len(workspace.recorded),0)
                        check(scenario+'_original_info_preserved',identity(info),before)
                        report['cases'][scenario]=decision
                    elif scenario=='simulated-info-descriptor-reparse':
                        workspace=g._workspace_for_paths(stage,downloads);stamp=workspace.record(info)
                        with tagged_fd(info) as obs:decision=refusal(lambda:g._read_owned_file(workspace,info,stamp,10000),NfoSidecarError)
                        check(scenario+'_attribute_seen',bool(obs),True)
                        check(scenario+'_read_refuses',decision['refused'],True)
                        check(scenario+'_original_info_preserved',identity(info),before)
                        check(scenario+'_no_nfo_created',list(downloads.iterdir()),[])
                        report['cases'][scenario]=decision
                    else:
                        workspace=g._workspace_for_paths(stage,downloads)
                        if scenario=='archive-only-nfo':
                            with tagged_paths({downloads,stage,stage_parent,info},ARCHIVE) as obs:
                                result=g._promote_nfo_sidecars(stage,downloads,workspace=workspace)
                            check(scenario+'_archive_attr_seen',bool(obs),True)
                        else:result=g._promote_nfo_sidecars(stage,downloads,workspace=workspace)
                        final=downloads/'Owned.nfo'
                        check(scenario+'_actual_saved_only_own_nfo',result.saved,(final,))
                        check(scenario+'_no_publication_failure',result.failures,())
                        check(scenario+'_actual_nfo_title_from_owned_metadata',ET.parse(final).findtext('title'),'Owner-authored NFO fixture')
                        report['cases'][scenario]={'actualNfo':identity(final),'actualTitle':ET.parse(final).findtext('title')}
                    check(scenario+'_unrelated_guard_unchanged',identity(guard),guard_before)
    check('no_external_operations',report['forbiddenCalls'],[])
    report['passed']=sum(x['pass'] for x in report['checks'].values());report['total']=len(report['checks'])
    report['failed']=[k for k,v in report['checks'].items() if not v['pass']]
    a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str))
    print(a.scope,f"{report['passed']}/{report['total']}")
    for k in report['failed']:
        v=report['checks'][k];print(k,repr(v['actual']),'!=',repr(v['expected']))
    return int(bool(report['failed']))
if __name__=='__main__':raise SystemExit(main())
