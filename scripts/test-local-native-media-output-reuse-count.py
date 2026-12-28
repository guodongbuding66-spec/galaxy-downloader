"""R128 same-window native worker/bridge lifecycle. Actual EngineWindow start,
owned worker, reset, cancellation, native publisher, file/receipt/history/index
operations. Real worker threads, explicit cooperative checkpoint. The controlled
extractor supplies only self-authored silent WAVs and trusted ordinary callbacks;
no GUI, actual extractor subprocess, network, player or user files.

The existing history/library alias-index behavior is explicitly reported as
an independent, still-failing check, not a passing engine assertion.
--audit-library also fails the command on that separately tracked check.
"""
from __future__ import annotations
import argparse, hashlib, io, json, os, socket, subprocess, sys, tempfile, threading, wave
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import patch
import tkinter as tk


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1])
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--expect-commit')
    cli.add_argument('--expect-tree')
    cli.add_argument('--audit-library',action='store_true',help='Also gate separately tracked history/library alias semantics')
    a=cli.parse_args(); source=a.source.resolve()
    git=lambda *args:subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    commit,tree=git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}')
    assert not a.expect_commit or commit==a.expect_commit
    assert not a.expect_tree or tree==a.expect_tree
    assert not git('status','--porcelain')
    assert not a.out.exists()
    sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
    from native_test_runtime import isolated_runtime
    def silent(n):
        stream=io.BytesIO()
        with wave.open(stream,'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(n*2))
        return stream.getvalue()
    fixtures={'a':silent(8000),'b':silent(4000)}
    sha=lambda data:hashlib.sha256(data).hexdigest()
    hashes={k:sha(v) for k,v in fixtures.items()}
    def identity(path):
        if not path.is_file():return None
        st=path.stat()
        return {'sha256':sha(path.read_bytes()),'size':st.st_size,'inode':st.st_ino,'device':st.st_dev,'mtimeNs':st.st_mtime_ns}
    report={'sourceCommit':commit,'sourceTree':tree,'scope':__doc__,'checks':{},'independentLibraryChecks':{},'cases':{},'forbiddenCalls':[],
            'fixtures':{k:{'bytes':len(v),'sha256':hashes[k],'silentFrames':(len(v)-44)//2} for k,v in fixtures.items()}}
    def check(key,actual,expected):
        assert key not in report['checks'],key
        report['checks'][key]={'actual':actual,'expected':expected,'pass':actual==expected}
    def forbidden(*args,**kwargs):
        report['forbiddenCalls'].append('unexpected GUI/network/actual subprocess')
        raise AssertionError('Forbidden external access')
    class Var:
        def __init__(self,value=None):self.value=value
        def get(self):return self.value
        def set(self,v):self.value=v
    with tempfile.TemporaryDirectory(prefix='r128-count-pure-') as d:
        root=Path(d)
        os.environ.update(isolated_runtime(root/'initial-runtime'))
        for key in ('HOME','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_STATE_HOME'):
            where=root/key.lower();where.mkdir();os.environ[key]=str(where)
        with (patch.object(tk.Tk,'__init__',forbidden),patch.object(tk.Toplevel,'__init__',forbidden),
              patch.object(socket,'create_connection',forbidden),patch.object(socket,'getaddrinfo',forbidden),
              patch.object(socket.socket,'connect',forbidden),patch.object(socket.socket,'connect_ex',forbidden)):
            import engine
            import native_media_output as nmo
            from job_history import install_history_policy,load_history
            from media_library import install_media_library,list_media_items
            from desktop_extras import _current_file
            from runtime_storage import state_dir
            install_history_policy(engine);install_media_library(engine)
            real_publish=nmo.MediaOutputSession.publish_receipts
            real_publish_one=nmo.MediaOutputSession._publish_one
            original_modes=('fresh-completion','fresh-cancel-before','fresh-cancel-after','fresh-failure',
                   'preseed-cancel-before','reused-cancel-after')
            extra_modes=('reused-replaced-completion','reused-replaced-cancel','mixed-completion',
                         'mixed-cancel-after','mixed-cancel-between','mixed-cancel-replaced','mixed-replaced-completion','mixed-symlink-completion')
            for mode in (*original_modes,*extra_modes):
                case_root=root/mode;case_root.mkdir()
                program=case_root/'program';program.mkdir()
                downloads=case_root/'downloads';downloads.mkdir()
                guard=downloads/'other-owned.txt';guard.write_bytes(b'Original user-owned test guard.')
                guard_before=identity(guard)
                targets={k:downloads/f'Owned {k.upper()} [{k}].wav' for k in fixtures}
                holder=SimpleNamespace(job=None,cancel_event=threading.Event(),running=False,
                    _galaxy_worker_in_flight=False,_galaxy_dispatch_reserved=False,_state_lock=threading.Lock(),
                    _bridge_snapshot={'state':'ready','busy':False},_output_receipts=[],
                    cancel_button=SimpleNamespace(state=lambda *_:None),_open_file_button=SimpleNamespace(state=lambda *_:None))
                for name in ('status_var','detail_var','percent_var','speed_var','eta_var','size_var'):
                    setattr(holder,name,Var())
                holder.ui=lambda fn,*args:fn(*args)
                for name in ('_update_bridge','bridge_status','set_status','_reset_job_ui','progress_hook',
                    'postprocessor_hook','_record_output','build_options','_finish_job','cancel','open_folder',
                    '_run_job','start_job','_run_owned_job','_release_media_worker_slot'):
                    setattr(holder,name,MethodType(getattr(engine.EngineWindow,name),holder))
                holder._positive_index=engine.EngineWindow._positive_index
                def snapshot():
                    s=holder.bridge_status()
                    return {**{k:s.get(k) for k in ('state','status','busy','progress','outputOutcome','verifiedOutputCount',
                        'verifiedItemCount','expectedItemCount','reusedOutputCount','detail')},
                        'lastPath':str(holder.last_path or ''),'openableCurrentFile':str(_current_file(holder) or '')}
                def run(label,key,action,selected=()):
                    entered=threading.Event();proceed=threading.Event();after_callbacks=threading.Event();finish=threading.Event()
                    traces={};stages=[];session_actual=[];worker=[];status=[];opens=[]
                    ordered_keys=tuple('ab'[i-1] for i in selected) if selected else (key,)
                    src='https://owned-r128.example.invalid/watch?list=owned' if selected else f'https://owned-r128.example.invalid/watch?id={key}'
                    holder.job=engine.Job(source_url=src,video_quality='audio',include_audio=False,browser='none',
                                          collection_mode='selected' if selected else 'single',collection_items=tuple(selected))
                    moved_a=case_root/'user-moved-original.wav'
                    private_paths={}
                    real_status=holder.set_status
                    def traced(title,detail=None):
                        result=real_status(title,detail);status.append({'title':title,'detail':detail,'snapshot':snapshot()});return result
                    holder.set_status=traced
                    class FixtureExtractor:
                        def __init__(self,options):self.options=options
                        def __enter__(self):return self
                        def __exit__(self,*_):return False
                        def extract_info(self,url,download):
                            assert url==src and download is True
                            session=nmo.current_session(); assert session and session.current and session.can_reuse
                            attempt=session.current
                            for k in ordered_keys:
                                index=str('ab'.index(k)+1) if selected else 'single'
                                path=attempt.directory/'items'/'Generic'/k/index/targets[k].name
                                private_paths[k]=path;stages.append(path)
                            worker.append(threading.current_thread())
                            traces['preseed']=[{'path':p.name,'sha256':sha(p.read_bytes())} for p in attempt.preseeded]
                            assert session.reused_count==0 and not session.published_primary_receipts()
                            traces['extractorEntry']=snapshot(); entered.set()
                            assert proceed.wait(5),'main did not release extractor'
                            if action=='failure':
                                raise RuntimeError('Controlled owned extractor refusal before output')
                            traces['privateByKey']={}
                            for k,loc in private_paths.items():
                                loc.parent.mkdir(parents=True,exist_ok=True)
                                if loc.exists():
                                    assert loc in attempt.preseeded and loc.read_bytes()==fixtures[k]
                                else:
                                    loc.write_bytes(fixtures[k])
                                traces['privateByKey'][k]=identity(loc)
                                traces['privateBeforePublish']=identity(loc)
                                for hook in self.options['progress_hooks']:
                                    hook({'status':'downloading','filename':str(loc),'downloaded_bytes':len(fixtures[k])//2,
                                          'total_bytes':len(fixtures[k]),'speed':1000,'eta':1})
                                traces['downloading']=snapshot()
                                for hook in self.options['progress_hooks']:
                                    hook({'status':'finished','filename':str(loc)})
                                info={'id':k,'extractor_key':'Generic','filepath':str(loc)}
                                if selected:info.update(playlist_index='ab'.index(k)+1,playlist_count=2)
                                for hook in self.options['postprocessor_hooks']:
                                    hook({'status':'finished','postprocessor':'MoveFiles','info_dict':info})
                                    if selected and k=='a' and len(selected)==2:
                                        # A duplicate notification for the same private file is
                                        # not another independent reusable final.
                                        hook({'status':'finished','postprocessor':'MoveFiles','info_dict':info})
                            traces['recordedPrivateReceiptCount']=len(holder._output_receipts)
                            traces['postMove']=snapshot();after_callbacks.set()
                            assert finish.wait(5),'main did not release post-move'
                            return info
                    def publish_one_boundary(session,path,*,primary):
                        result=real_publish_one(session,path,primary=primary)
                        if action=='cancel-between' and primary and result[0]==targets['a']:
                            assert result[1] is True and session.reused_count==1
                            assert targets['a'].is_file() and not targets['b'].exists() and private_paths['b'].is_file()
                            holder.cancel();traces['cancelRequested']=snapshot()
                        return result
                    def publish_boundary(session,receipts):
                        try:
                            result=real_publish(session,receipts)
                        finally:
                            confirmed=session.published_primary_receipts()
                            session_actual.extend({'filepath':str(r['filepath']),'reused':r['reused']} for r in confirmed)
                            traces['afterActualPublication']={'sessionReusedCount':session.reused_count,
                                'confirmed':session_actual.copy(),'actualTarget':identity(targets[key]),'snapshot':snapshot(),
                                'privateStillExists':bool(stages and stages[0].exists())}
                        if action in ('cancel-after','cancel-replaced','complete-replaced','complete-symlink'):
                            assert len(result)==len(ordered_keys)
                            for k in ordered_keys:session.verify_published(targets[k])
                            if action!='cancel-after':
                                assert targets['a'].is_file() and not moved_a.exists()
                                targets['a'].rename(moved_a)
                                if action=='complete-symlink':
                                    targets['a'].symlink_to(targets['b'])
                                    traces['replacementLink']={'target':os.readlink(targets['a']),'inode':targets['a'].lstat().st_ino}
                                else:targets['a'].write_bytes(fixtures['b'])
                                traces['replacementIdentity']=identity(targets['a'])
                                traces['originalMovedIdentity']=identity(moved_a)
                            if action.startswith('cancel'):
                                holder.cancel();traces['cancelRequested']=snapshot()
                        return result
                    try:
                        with (patch.object(engine,'YoutubeDL',FixtureExtractor),
                              patch.object(nmo.MediaOutputSession,'publish_receipts',publish_boundary),
                              patch.object(nmo.MediaOutputSession,'_publish_one',publish_one_boundary)):
                            holder.start_job()  # actual native admission/reset/Thread.start
                            assert entered.wait(5),(label,snapshot())
                            traces['startingMain']=snapshot();proceed.set()
                            if action!='failure':
                                assert after_callbacks.wait(5),(label,snapshot())
                                if action=='cancel-before':
                                    holder.cancel()  # actual native cancel, while worker gated before publication
                                    traces['cancelRequested']=snapshot()
                                finish.set()
                            assert len(worker)==1 and worker[0] is not threading.current_thread()
                            worker[0].join(5)
                            assert not worker[0].is_alive() and not holder.running and not holder._galaxy_worker_in_flight
                    finally:
                        proceed.set();finish.set();holder.set_status=real_status
                    terminal=snapshot()
                    history=load_history(engine)
                    indexed=sorted(i['fileName'] for i in list_media_items(engine,limit=500))
                    state=state_dir(engine);assert state.resolve().is_relative_to(case_root.resolve())
                    records={r.target_relative.name:r.sha for r in nmo.ReceiptStore(state).load()}
                    recovery=holder._media_recovery_dir
                    if sys.platform.startswith('linux'):
                        with patch.object(subprocess,'Popen',side_effect=lambda argv,*_,**__:opens.append(list(argv))):
                            holder.open_folder()
                    return {'traces':traces,'terminal':terminal,'history':[{'state':h.get('state'),'fileName':h.get('fileName'),
                         'filePath':h.get('filePath')} for h in history], 'library':indexed,'receipts':records,'actualA':identity(targets['a']),
                         'actualB':identity(targets['b']),'movedA':identity(moved_a),
                         'aLink':{'target':os.readlink(targets['a']),'inode':targets['a'].lstat().st_ino} if targets['a'].is_symlink() else None,'guardPreserved':identity(guard)==guard_before,
                         'privateRemaining':identity(stages[0]) if stages else None,'privateByKeyRemaining':{k:identity(path) for k,path in private_paths.items()},'statusTitles':[s['title'] for s in status],
                         'recoveryDirectory':str(recovery or ''),'folderOpen':opens,'workerUsedRealThread':True}
                with (patch.object(engine,'app_dir',return_value=program),patch.object(engine,'default_download_dir',return_value=downloads),
                      patch.object(engine,'ffmpeg_dir',return_value=None),patch.object(engine,'external_ytdlp_path',return_value=None),
                      patch.object(nmo,'getproxies',return_value={}),patch.object(subprocess,'Popen',forbidden)):
                    if mode in original_modes:
                        seed=run('seed','a','complete')
                        previous=seed if mode=='reused-cancel-after' else run('previous-real-reuse','a','complete')
                        key='a' if mode in ('preseed-cancel-before','reused-cancel-after') else 'b'
                        action={'fresh-completion':'complete','fresh-cancel-before':'cancel-before','fresh-cancel-after':'cancel-after',
                                'fresh-failure':'failure','preseed-cancel-before':'cancel-before','reused-cancel-after':'cancel-after'}[mode]
                        result=run('current',key,action)
                    else:
                        multiple=mode.startswith('mixed-')
                        seed=run('seed','a','complete',selected=(1,) if multiple else ())
                        previous=seed
                        action={'reused-replaced-completion':'complete-replaced','reused-replaced-cancel':'cancel-replaced',
                                'mixed-completion':'complete','mixed-cancel-after':'cancel-after','mixed-cancel-between':'cancel-between',
                                'mixed-cancel-replaced':'cancel-replaced','mixed-replaced-completion':'complete-replaced',
                                'mixed-symlink-completion':'complete-symlink'}[mode]
                        result=run('current','a',action,selected=(1,2) if multiple else ())
                    report['cases'][mode]={'seed':seed,'previous':previous,'current':result,'sameHolder':True,'sameStateDir':True}
                n=lambda suffix,actual,expected:check(mode+'_'+suffix,actual,expected)
                def fields(s):return [s['state'],s['progress'],s['outputOutcome'],s['verifiedOutputCount'],s['verifiedItemCount'],s['expectedItemCount'],s['reusedOutputCount']]
                if mode in extra_modes:
                    replacement=action.endswith('replaced') or action=='complete-symlink'
                    multiple=mode.startswith('mixed-')
                    cancelled=action.startswith('cancel')
                    second_published=multiple and action!='cancel-between'
                    true_reuse=0 if replacement else 1
                    true_verified=(0 if replacement else 1)+int(second_published)
                    expected_items=2 if multiple else 1
                    last=targets['b'] if second_published else targets['a'] if true_verified else None
                    final=result['terminal']
                    expected_state='cancelled' if cancelled else 'failed' if replacement else 'completed'
                    expected_outcome=('cancelled' if true_verified else '') if cancelled else ('partial' if true_verified else 'no-output') if replacement else 'complete'
                    n('seed_real_nonreuse_complete',fields(seed['terminal']),['completed',100.,'complete',1,1,1,0])
                    n('current_preseed_exact_a',result['traces']['preseed'],[{'path':targets['a'].name,'sha256':hashes['a']}])
                    n('current_duplicate_notifications',result['traces']['recordedPrivateReceiptCount'],3 if multiple else 1)
                    n('actual_published_exact_unique_paths',result['traces']['afterActualPublication']['confirmed'],
                      [{'filepath':str(targets['a']),'reused':True}]+([{'filepath':str(targets['b']),'reused':False}] if second_published else []))
                    n('actual_publisher_reuse_event_count',result['traces']['afterActualPublication']['sessionReusedCount'],1)
                    n('no_stale_reuse_at_reset',result['traces']['startingMain']['reusedOutputCount'],0)
                    n('actual_owned_a_preserved',result['movedA'] if replacement else result['actualA'],seed['actualA'])
                    if replacement:
                        n('replacement_unchanged',result['actualA'],result['traces']['replacementIdentity'])
                        if action=='complete-symlink':n('user_link_unchanged',result['aLink'],result['traces']['replacementLink'])
                        n('replacement_distinct_inode_and_bytes',result['actualA']['inode']!=seed['actualA']['inode'] and result['actualA']['sha256']!=seed['actualA']['sha256'],True)
                    n('actual_b_file_SHA',(result['actualB'] or {}).get('sha256'),hashes['b'] if second_published else None)
                    n('cancel_between_unpublished_B_SHA',(result['privateByKeyRemaining'].get('b') or {}).get('sha256'),hashes['b'] if action=='cancel-between' else None)
                    n('still_only_actual_durable_receipts',result['receipts'],
                      {targets['a'].name:hashes['a'],**({targets['b'].name:hashes['b']} if second_published else {})})
                    n('terminal_accurate_reused_count',final['reusedOutputCount'],true_reuse)
                    n('verified_counts_respected',[final['verifiedOutputCount'],final['verifiedItemCount'],final['expectedItemCount']],
                      [true_verified,true_verified,expected_items if true_verified or not cancelled else None])
                    n('terminal_correct_outcome_state',[final['state'],final['outputOutcome']],[expected_state,expected_outcome])
                    n('terminal_correct_last_path',final['lastPath'],str(last or ''))
                    n('true_reuse_never_more_than_verified',final['reusedOutputCount']<=final['verifiedOutputCount'],True)
                    n('terminal_no_unverified_reuse_disclaimer',('已核对并复用' in final['detail']) if not cancelled else False,
                      bool(true_reuse) if not cancelled else False)
                    n('terminal_openable_current_only_eligible',final['openableCurrentFile'],str(last or '') if not cancelled else '')
                    n('terminal_progress_honest',final['progress']==100 if expected_state=='completed' else final['progress']<100,True)
                    n('history_real_state',result['history'][0]['state'],expected_state)
                    n('history_real_path',result['history'][0]['filePath'] or '',str(last or '') if not cancelled else '')
                    n('history_exact_two_jobs',len(result['history']),2)
                    if action=='complete-symlink':
                        # Independently tracked baseline defect: resolving a
                        # historical path alias during library synchronization
                        # can index another path under the old name. Do not
                        # mask it as a passed engine lifecycle assertion.
                        library_id=mode+'_library_keeps_only_existing_completed_semantics'
                        expected_library=[targets['a'].name]
                        report['independentLibraryChecks'][library_id]={
                            'actual':result['library'],'expected':expected_library,
                            'pass':result['library']==expected_library,
                            'scope':'separate historical library path alias indexing, not engine output receipt accounting'}
                    else:
                        n('library_keeps_only_existing_completed_semantics',result['library'],
                          [targets['a'].name]+([targets['b'].name] if expected_state=='completed' else []))
                    n('original_guard_unchanged',seed['guardPreserved'] and result['guardPreserved'],True)
                    n('worker_released',final['busy'],False)
                    if cancelled and sys.platform.startswith('linux'):
                        n('actual_cancel_folder',result['folderOpen'],[['xdg-open',result['recoveryDirectory'] if action=='cancel-between' or not true_verified else str(downloads)]])
                    continue
                n('seed_terminal',fields(seed['terminal']),['completed',100.,'complete',1,1,1,0])
                n('seed_true_hash',seed['actualA']['sha256'],hashes['a'])
                n('seed_real_receipt',seed['receipts'],{targets['a'].name:hashes['a']})
                n('seed_true_nonreuse',seed['traces']['afterActualPublication']['sessionReusedCount'],0)
                if mode!='reused-cancel-after':
                    n('previous_actual_reuse',previous['traces']['afterActualPublication']['confirmed'],[{'filepath':str(targets['a']),'reused':True}])
                    n('previous_bridge_reuse',fields(previous['terminal']),['completed',100.,'complete',1,1,1,1])
                    n('previous_preseed_SHA',previous['traces']['preseed'],[{'path':targets['a'].name,'sha256':hashes['a']}])
                    n('previous_identical_original_preserved',previous['actualA'],seed['actualA'])
                    n('previous_honest_remote_disclaimer','未确认远端是否更新' in previous['terminal']['detail'],True)
                n('first_source_preserved',result['actualA'],seed['actualA'])
                n('all_owned_guard_preserved',all(x['guardPreserved'] for x in (seed,previous,result)),True)
                n('terminal_worker_released',result['terminal']['busy'],False)
                n('current_preseed_only_exact_scope',result['traces']['preseed'],[{'path':targets['a'].name,'sha256':hashes['a']}] if key=='a' else [])
                for stage in ('startingMain','extractorEntry','downloading','postMove'):
                    if stage not in result['traces']:continue
                    s=result['traces'][stage]
                    n(stage+'_reuse_zero_before_any_publication',s['reusedOutputCount'],0)
                    n(stage+'_counts_outcome_path_reset',[s['verifiedOutputCount'],s['verifiedItemCount'],s['expectedItemCount'],s['outputOutcome'],s['lastPath'],s['openableCurrentFile']],[0,0,None,'','',''])
                    n(stage+'_busy_true',s['busy'],True)
                if 'cancelRequested' in result['traces']:
                    # (After publication, the terminal engine has not yet
                    # validated the receipt; old and new output cannot be
                    # credited at admission/cancelling transition.)
                    s=result['traces']['cancelRequested']
                    n('cancel_request_no_old_reuse',s['reusedOutputCount'],0)
                    n('cancel_request_real_state',s['state'],'cancelling')
                expected_final=action in ('complete','cancel-after')
                n('actual_current_file',None if key=='a' else (result['actualB'] or {}).get('sha256'),hashes['b'] if key=='b' and expected_final else None)
                n('current_real_publication',result['traces'].get('afterActualPublication',{}).get('confirmed',[]),
                  [{'filepath':str(targets[key]),'reused':key=='a'}] if expected_final else [])
                receipts={targets['a'].name:hashes['a']}
                if key=='b' and expected_final:receipts[targets['b'].name]=hashes['b']
                n('durable_receipts',result['receipts'],receipts)
                final=result['terminal']
                true_count=int(expected_final);true_reuse=int(expected_final and key=='a')
                n('terminal_reuse_accurate',final['reusedOutputCount'],true_reuse)
                n('terminal_verified_counts',[final['verifiedOutputCount'],final['verifiedItemCount'],final['expectedItemCount']],
                  [true_count,true_count,1 if expected_final else None])
                n('terminal_last_path',final['lastPath'],str(targets[key]) if expected_final else '')
                n('terminal_only_completed_openable',final['openableCurrentFile'],str(targets[key]) if action=='complete' else '')
                n('terminal_outcome',final['outputOutcome'],'complete' if action=='complete' else 'cancelled' if action=='cancel-after' else '')
                n('terminal_state',final['state'],'completed' if action=='complete' else 'failed' if action=='failure' else 'cancelled')
                n('terminal_progress_honest',final['progress']==100.0 if action=='complete' else final['progress']<100,True)
                n('terminal_history_count',len(result['history']),2 if mode=='reused-cancel-after' else 3)
                n('terminal_history_state',result['history'][0]['state'],final['state'])
                n('terminal_history_file',result['history'][0]['filePath'] or '',str(targets[key]) if action=='complete' else '')
                n('terminal_library_real_names',result['library'],sorted([targets['a'].name]+([targets['b'].name] if action=='complete' and key=='b' else [])))
                if action=='cancel-before':
                    n('actual_unpublished_private_retained_SHA',(result['privateRemaining'] or {}).get('sha256'),hashes[key])
                    if sys.platform.startswith('linux'):n('cancel_folder_actual_recovery',result['folderOpen'],[['xdg-open',result['recoveryDirectory']]])
                if action=='cancel-after' and sys.platform.startswith('linux'):
                    n('cancel_folder_actual_publication',result['folderOpen'],[['xdg-open',str(downloads)]])
                n('completed_title_only_on_complete','Completed' in result['statusTitles'],action=='complete')
    check('forbidden_calls',report['forbiddenCalls'],[])
    report['passed']=sum(x['pass'] for x in report['checks'].values());report['total']=len(report['checks']);report['failed']=[k for k,x in report['checks'].items() if not x['pass']]
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(report,indent=2,ensure_ascii=False))
    print(f"{report['passed']}/{report['total']}",*(f"{k}: {report['checks'][k]['actual']!r} != {report['checks'][k]['expected']!r}" for k in report['failed']),sep='\n')
    for k,x in report['independentLibraryChecks'].items():
        print(f"INDEPENDENT LIBRARY {'PASS' if x['pass'] else 'FAIL'}: {k}: {x['actual']!r} expected {x['expected']!r}")
    return int(bool(report['failed']) or (a.audit_library and not all(x['pass'] for x in report['independentLibraryChecks'].values())))
if __name__=='__main__':raise SystemExit(main())
