"""Independent history/library original-path alias regression. Real disposable
download-history JSON, SQLite, native library APIs and HeadlessMediaApi public
views; only self-authored silent WAV fixtures; no GUI/network or external data.

The library is path-indexed, not a content-receipt store. A regular replacement
at the same ordinary path is an explicit existing-semantics control, not proof
that older download bytes remained identical. Existing aliases must never
authorize a different path, corrupt other metadata, or rewrite old path history.
"""
from __future__ import annotations
import argparse, hashlib, io, json, os, socket, sqlite3, stat, subprocess, sys, tempfile, wave
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--expect-commit');p.add_argument('--expect-tree')
    a=p.parse_args();source=a.source.resolve()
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
    fixtures={k:silent(n) for k,n in [('a',8000),('b',4000),('outside',2000)]}
    sha=lambda data:hashlib.sha256(data).hexdigest()
    hashes={k:sha(v) for k,v in fixtures.items()}
    report={'commit':commit,'tree':tree,'scope':__doc__,'checks':{},'cases':{},'forbiddenCalls':[],
            'fixtures':{k:{'sha256':hashes[k],'bytes':len(v)} for k,v in fixtures.items()}}
    def forbidden(*args,**kwargs):
        report['forbiddenCalls'].append('unexpected network/subprocess/GUI')
        raise AssertionError('External access forbidden')
    def check(k,actual,expected):
        assert k not in report['checks'],k
        report['checks'][k]={'actual':actual,'expected':expected,'pass':actual==expected}
    def identity(path):
        if path.is_symlink():
            return {'link':os.readlink(path),'inode':path.lstat().st_ino}
        if not path.is_file():return None
        st=path.stat();return {'sha256':sha(path.read_bytes()),'inode':st.st_ino,'mtimeNs':st.st_mtime_ns,'size':st.st_size}
    with tempfile.TemporaryDirectory(prefix='r129-library-alias-') as d:
        root=Path(d)
        os.environ.update(isolated_runtime(root/'runtime'))
        for key in ('HOME','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_STATE_HOME'):
            where=root/key.lower();where.mkdir();os.environ[key]=str(where)
        import tkinter as tk
        with (patch.object(tk.Tk,'__init__',forbidden),patch.object(tk.Toplevel,'__init__',forbidden),
              patch.object(socket,'create_connection',forbidden),patch.object(socket,'getaddrinfo',forbidden),
              patch.object(socket.socket,'connect',forbidden),patch.object(socket.socket,'connect_ex',forbidden),
              patch.object(subprocess,'Popen',forbidden)):
            from headless_media_api import HeadlessMediaContext,HeadlessMediaApi
            from job_history import append_history,load_history,record_aria2_terminal_history,HISTORY_FILENAME
            from media_library import (list_media_items,search_media_items,sync_media_library,resolve_media_item_path,
                                       set_media_item_tags,media_library_path,media_library_summary)
            def make_ctx(name):
                case=root/name;case.mkdir()
                program=case/'program';program.mkdir();state=case/'state';state.mkdir();downloads=case/'downloads';downloads.mkdir()
                ctx=HeadlessMediaContext(program,state,downloads)
                return case,ctx,downloads,HeadlessMediaApi(downloads,context=ctx)
            def record(path,key,*,rec_id=None,file_name=None):
                return {'id':rec_id or key,'state':'completed','filePath':str(path),'fileName':file_name or path.name,
                        'label':f'Own {key} title','finishedAt':f'2026-12-24T00:00:{10 if key=="a" else 20}Z',
                        'sourceUrl':f'https://owned-{key}.example.invalid/watch','audioQuality':'best','durationSeconds':1 if key=='a' else .5}
            def actual_history_raw(ctx):
                file=ctx.state_path/HISTORY_FILENAME
                return json.loads(file.read_text()) if file.exists() else []
            def snapshot(ctx,api):
                db=media_library_path(ctx)
                public=list_media_items(ctx,limit=500);api_public=api.list_items(limit=100)['items']
                assert {p['id'] for p in public}=={p['id'] for p in api_public}
                with closing(sqlite3.connect(db)) as connection:
                    connection.row_factory=sqlite3.Row
                    rows=[dict(r) for r in connection.execute('SELECT id,file_path,file_name,title,size_bytes,source_host,available,tags_json FROM media_items ORDER BY file_path')]
                items={r['file_path']:r for r in rows}
                resolved={r['id']:str(resolve_media_item_path(ctx,r['id']) or '') for r in public}
                return {'rows':items,'resolved':resolved,'public':public,'summary':api.summary(),
                        'historyRaw':actual_history_raw(ctx),'historyPublic':load_history(ctx)}
            def hpath(snap,id,which):
                matches=[r['filePath'] for r in snap[which] if r.get('id')==id]
                assert len(matches)==1,(id,which,matches)
                return matches[0]
            def public_row(snap,mid):
                return next((r for r in snap['public'] if r['id']==mid),{})
            def row_id(snap,path):return snap['rows'].get(str(path),{}).get('id')
            for name in ('alias-unindexed-target','alias-indexed-target','directory-alias','dangling-alias','outside-alias','root-alias'):
                case,ctx,downloads,api=make_ctx(name)
                paths={'a':downloads/'Original A.wav','b':downloads/'Actual B.wav'}
                if name=='directory-alias':
                    paths={'a':downloads/'Folder A'/'same.wav','b':downloads/'Folder B'/'same.wav'}
                    for path in paths.values():path.parent.mkdir()
                if name=='root-alias':
                    alternative=case/'replacement-root';alternative.mkdir()
                    paths['b']=alternative/paths['a'].name
                A,B=paths['a'],paths['b']
                A.write_bytes(fixtures['a'])
                if name!='dangling-alias':B.write_bytes(fixtures['b'])
                outside=case/'outside-owned.wav';outside.write_bytes(fixtures['outside'])
                ident_A,ident_B,ident_out=identity(A),identity(B),identity(outside)
                assert append_history(ctx,record(A,'a'))
                if name in ('alias-indexed-target','directory-alias'):assert append_history(ctx,record(B,'b'))
                sync_media_library(ctx)
                pre=snapshot(ctx,api);id_a=row_id(pre,A);id_b=row_id(pre,B)
                assert id_a and (id_b if name in ('alias-indexed-target','directory-alias') else not id_b)
                assert set_media_item_tags(ctx,id_a,['A-OWNED'])==('A-OWNED',)
                if id_b:assert set_media_item_tags(ctx,id_b,['B-OWNED'])==('B-OWNED',)
                pre=snapshot(ctx,api)
                moved=case/'original-a-preserved'
                if name=='directory-alias':
                    A.parent.rename(moved);A.parent.symlink_to(B.parent,target_is_directory=True);link=A.parent
                    moved_file=moved/A.name
                elif name=='root-alias':
                    downloads.rename(moved);downloads.symlink_to(B.parent,target_is_directory=True)
                    link=downloads;moved_file=moved/A.name
                else:
                    A.rename(moved);A.symlink_to(outside if name=='outside-alias' else B);link=A;moved_file=moved
                link_id=identity(link)
                # Even without a refresh, an existing ID must not resolve to a
                # different ordinary file through a substituted link.
                immediate=str(resolve_media_item_path(ctx,id_a) or '')
                api.sync()
                alias=snapshot(ctx,api)
                safe_public=hpath(alias,'a','historyPublic')
                # UI history callers currently use Path.exists and hand it
                # to the OS; unsafe paths must not be exposed to them.
                n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
                n('initial_original_history_path',hpath(pre,'a','historyPublic'),str(A))
                n('initial_original_resolver',pre['resolved'][id_a],str(A))
                n('initial_original_tag',public_row(pre,id_a)['tags'],['A-OWNED'])
                n('immediate_resolver_never_follows_substitution',immediate,'')
                n('alias_history_no_openable_path',safe_public,'')
                n('alias_history_raw_unchanged_by_read',hpath(alias,'a','historyRaw'),str(A))
                n('no_phantom_target_row',sorted(alias['rows']),sorted(pre['rows']))
                n('old_row_id_stable',row_id(alias,A),id_a)
                n('old_row_missing',public_row(alias,id_a).get('available'),False)
                n('old_row_not_resolvable',alias['resolved'].get(id_a),'')
                n('old_tag_preserved',public_row(alias,id_a).get('tags'),['A-OWNED'])
                n('summary_truthful_counts',[alias['summary']['total'],alias['summary']['available'],alias['summary']['missing']],
                  [len(pre['rows']),len(pre['rows'])-1,1])
                if id_b:
                    meta=lambda row:[row.get(k) for k in ('fileName','title','sourceHost','sizeBytes','available','tags')]
                    n('unrelated_B_metadata_unchanged',meta(public_row(alias,id_b)),meta(public_row(pre,id_b)))
                    n('unrelated_B_resolver_exact',alias['resolved'].get(id_b),str(B))
                # Completed history is rewritten by an unrelated append.
                # The unsafe alias must not become durable source provenance
                # or erase the original path that could become safe again.
                assert append_history(ctx,{'id':'unrelated-failed','state':'failed','sourceUrl':'https://owned-unrelated.example.invalid/'})
                after_append=snapshot(ctx,api)
                n('unrelated_append_preserves_raw_original',hpath(after_append,'a','historyRaw'),str(A))
                n('unrelated_append_never_leaks_alias',hpath(after_append,'a','historyPublic'),'')
                n('physical_original_unchanged',identity(moved_file),ident_A)
                n('physical_alias_unchanged',identity(link),link_id)
                n('physical_B_unchanged',identity(B),ident_B)
                n('outside_guard_unchanged',identity(outside),ident_out)
                link.unlink()
                if name=='directory-alias':moved.rename(A.parent)
                elif name=='root-alias':moved.rename(downloads)
                else:moved.rename(A)
                sync_media_library(ctx)
                recovered=snapshot(ctx,api)
                n('restored_history_original_path',hpath(recovered,'a','historyPublic'),str(A))
                n('restored_history_raw_original_path',hpath(recovered,'a','historyRaw'),str(A))
                n('restored_no_phantom_rows',sorted(recovered['rows']),sorted(pre['rows']))
                n('restored_same_id_and_tag', [row_id(recovered,A),public_row(recovered,id_a).get('tags')],[id_a,['A-OWNED']])
                n('restored_available_and_exact_path',[public_row(recovered,id_a).get('available'),recovered['resolved'].get(id_a)],[True,str(A)])
                n('restored_exact_inode_bytes',identity(A),ident_A)
                report['cases'][name]={'before':pre,'afterAlias':alias,'afterAppend':after_append,'restoredOriginal':recovered,'immediateResolved':immediate}
            # Caller-provided history arrays bypass job_history cleaning, so
            # the library boundary must itself guard alias paths.
            name='direct-library-alias'
            case,ctx,downloads,api=make_ctx(name);A=downloads/'Alias A.wav';B=downloads/'Real B.wav';B.write_bytes(fixtures['b'])
            before_b=identity(B);A.symlink_to(B);before_link=identity(A)
            sync_media_library(ctx,[record(B,'b')]);pre=snapshot(ctx,api);id_b=row_id(pre,B)
            set_media_item_tags(ctx,id_b,['B-OWNED']);pre=snapshot(ctx,api)
            sync_media_library(ctx,[record(A,'a')]);post=snapshot(ctx,api)
            n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
            n('target_not_relabelled', [post['rows'][str(B)][k] for k in ('id','file_name','title','source_host','tags_json')],
                [pre['rows'][str(B)][k] for k in ('id','file_name','title','source_host','tags_json')])
            n('only_legitimate_row_available',[r['id'] for r in post['public'] if r['available']],[id_b])
            n('no_alias_resolves_target_twice',sum(path==str(B) for path in post['resolved'].values()),1)
            n('filesystem_untouched',[identity(A),identity(B)],[before_link,before_b])
            # Also test new-history admission for an alias that was never an
            # ordinary recorded path.
            new=append_history(ctx,record(A,'a',rec_id='new-alias'));assert new
            n('new_alias_not_admitted_to_openable_history',new['filePath'],'')
            n('new_alias_no_persisted_target',hpath(snapshot(ctx,api),'new-alias','historyRaw'),'')
            report['cases'][name]={'before':pre,'afterDirectSync':post,'newAliasHistory':new}
            # Both existing history writers must preserve the old source path.
            for name in ('aria2-writer-preserves-media-history','media-writer-preserves-aria2-history'):
                case,ctx,downloads,api=make_ctx(name)
                A=downloads/'Original A.wav';B=downloads/'Real B.wav';A.write_bytes(fixtures['a']);B.write_bytes(fixtures['b'])
                old_id='a'
                if name.startswith('media-writer'):
                    old_id='aria2-0000000000000001'
                    assert record_aria2_terminal_history(ctx,old_id,'HTTP','completed',completed_file=A)[1]=='saved'
                else:assert append_history(ctx,record(A,'a'))
                sync_media_library(ctx);pre=snapshot(ctx,api);mid=row_id(pre,A);assert mid
                set_media_item_tags(ctx,mid,['KEEP']);orig=identity(A);orig_b=identity(B)
                moved=case/'owned-original';A.rename(moved);A.symlink_to(B);link_id=identity(A)
                if name.startswith('aria2-writer'):
                    assert record_aria2_terminal_history(ctx,'aria2-0000000000000002','HTTP','completed',completed_file=B)[1]=='saved'
                else:assert append_history(ctx,record(B,'b'))
                sync_media_library(ctx);during=snapshot(ctx,api)
                n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
                n('writer_preserves_original_raw',hpath(during,old_id,'historyRaw'),str(A))
                n('unsafe_old_public_path_blank',hpath(during,old_id,'historyPublic'),'')
                n('unsafe_old_id_unavailable_and_not_openable',[public_row(during,mid).get('available'),during['resolved'].get(mid)],[False,''])
                n('legal_B_exact_path_and_distinct_id',[during['resolved'].get(row_id(during,B)),row_id(during,B)!=mid],[str(B),True])
                n('writer_keeps_original_and_link_and_b_untouched',[identity(moved),identity(A),identity(B)],[orig,link_id,orig_b])
                A.unlink();moved.rename(A);sync_media_library(ctx);restored=snapshot(ctx,api)
                n('restored_exact_raw_public_path',[hpath(restored,old_id,'historyRaw'),hpath(restored,old_id,'historyPublic')],[str(A),str(A)])
                n('restored_original_id_and_tag',[row_id(restored,A),public_row(restored,mid).get('tags'),restored['resolved'].get(mid)],[mid,['KEEP'],str(A)])
                report['cases'][name]={'before':pre,'during':during,'restored':restored}
            # Linux cannot create Windows junctions. Exercise the actual
            # validator with an observed lstat reparse attribute on physical
            # fixture paths; this is a simulated attribute contract, not a
            # Windows OS/reparse filesystem acceptance claim.
            for name in ('simulated-reparse-file','simulated-reparse-parent'):
                case,ctx,downloads,api=make_ctx(name)
                A=downloads/'Nested'/'A.wav';A.parent.mkdir();A.write_bytes(fixtures['a'])
                assert append_history(ctx,record(A,'a'));sync_media_library(ctx);pre=snapshot(ctx,api);mid=row_id(pre,A)
                assert mid;orig=identity(A);target=A if name.endswith('file') else A.parent
                original_lstat=Path.lstat
                class ObservedReparse:
                    def __init__(self,actual):self.actual=actual;self.st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                    def __getattr__(self,key):return getattr(self.actual,key)
                def reparse_lstat(path):
                    actual=original_lstat(path)
                    return ObservedReparse(actual) if path==target else actual
                with patch.object(Path,'lstat',reparse_lstat):
                    immediate=str(resolve_media_item_path(ctx,mid) or '')
                    sync_media_library(ctx);observed=snapshot(ctx,api)
                n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
                n('resolver_blocks_reparse_contract',immediate,'')
                n('existing_row_not_available',public_row(observed,mid)['available'],False)
                n('history_public_path_hidden',hpath(observed,'a','historyPublic'),'')
                n('raw_history_preserved',hpath(observed,'a','historyRaw'),str(A))
                n('physical_file_untouched',identity(A),orig)
                sync_media_library(ctx);restored=snapshot(ctx,api)
                n('same_path_returns_when_safe',[row_id(restored,A),restored['resolved'][mid],public_row(restored,mid)['available']],[mid,str(A),True])
                report['cases'][name]={'before':pre,'simulatedAttribute':observed,'restored':restored,'scope':'simulated Windows reparse lstat attribute on ordinary local fixture; not actual Windows junction test'}
            # Exact paths can contain significant spaces. Only the name
            # recorded by the user/application is a path; display metadata
            # may be shortened independently. Relative paths must not gain
            # authority because the current process directory changes.
            for name in ('significant-path-spaces','relative-path-not-authority','parent-component-not-authority'):
                case,ctx,downloads,api=make_ctx(name)
                A=downloads/('  own space.wav  ' if name=='significant-path-spaces' else 'Owned.wav')
                A.write_bytes(fixtures['a']);orig=identity(A)
                if name=='significant-path-spaces':
                    assert append_history(ctx,record(A,'a'));sync_media_library(ctx);observed=snapshot(ctx,api)
                    mid=row_id(observed,A)
                    n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
                    n('exact_spaces_in_raw_history',hpath(observed,'a','historyRaw'),str(A))
                    n('exact_spaces_in_public_history',hpath(observed,'a','historyPublic'),str(A))
                    n('exact_spaces_in_index',list(observed['rows']),[str(A)])
                    n('exact_spaces_resolve_actual_original',observed['resolved'].get(mid),str(A))
                    n('size_from_actual_original',public_row(observed,mid).get('sizeBytes'),len(fixtures['a']))
                else:
                    previous_cwd=Path.cwd();os.chdir(downloads)
                    try:
                        if name=='relative-path-not-authority':typed=Path(A.name)
                        else:
                            folder=downloads/'Nested';folder.mkdir()
                            typed=folder/'..'/A.name
                        assert append_history(ctx,record(typed,'a'))
                        sync_media_library(ctx,[record(typed,'a')]);before=snapshot(ctx,api)
                        n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
                        n('ambiguous_new_history_path_blank',hpath(before,'a','historyRaw'),'')
                        n('ambiguous_public_path_blank',hpath(before,'a','historyPublic'),'')
                        n('direct_ambiguous_input_does_not_index',before['summary']['total'],0)
                        assert append_history(ctx,record(A,'a',rec_id='explicit'));sync_media_library(ctx)
                        observed=snapshot(ctx,api);mid=row_id(observed,A);assert mid
                        n('later_explicit_path_admitted_once',observed['summary']['total'],1)
                        n('explicit_path_returns_actual_original',observed['resolved'][mid],str(A))
                        n('explicit_history_exact_path',hpath(observed,'explicit','historyPublic'),str(A))
                    finally:os.chdir(previous_cwd)
                n('ordinary_original_inode_and_bytes_untouched',identity(A),orig)
                report['cases'][name]={'after':observed}
            # Pure missing/reappearance and ordinary same-path replacement
            # controls remain valid. No schema identity is fabricated.
            for name in ('ordinary-missing-restored','ordinary-path-replacement','same-path-repeat','legal-same-name-different-dirs'):
                case,ctx,downloads,api=make_ctx(name)
                A=downloads/'A'/'same.wav';A.parent.mkdir();A.write_bytes(fixtures['a']);orig=identity(A)
                assert append_history(ctx,record(A,'a',rec_id='a-one'));sync_media_library(ctx)
                pre=snapshot(ctx,api);id_a=row_id(pre,A);set_media_item_tags(ctx,id_a,['KEEP'])
                pre=snapshot(ctx,api);n=lambda k,actual,expected:check(name+'_'+k,actual,expected)
                moved=case/'original-preserved.wav'
                if name=='ordinary-missing-restored':
                    A.rename(moved);sync_media_library(ctx);mid=snapshot(ctx,api)
                    n('missing_path_original_history_preserved',hpath(mid,'a-one','historyPublic'),str(A))
                    n('missing_row_unavailable_exact',[row_id(mid,A),public_row(mid,id_a)['available'],mid['resolved'][id_a]],[id_a,False,''])
                    n('missing_keeps_tag',public_row(mid,id_a)['tags'],['KEEP'])
                    moved.rename(A)
                elif name=='ordinary-path-replacement':
                    A.rename(moved);A.write_bytes(fixtures['b'])
                    n('ordinary_original_preserved',identity(moved),orig)
                    n('ordinary_replacement_is_new_bytes',identity(A)['sha256'],hashes['b'])
                elif name=='same-path-repeat':
                    assert append_history(ctx,record(A,'a',rec_id='a-two'))
                else:
                    B=downloads/'B'/'same.wav';B.parent.mkdir();B.write_bytes(fixtures['b'])
                    assert append_history(ctx,record(B,'b'))
                sync_media_library(ctx);post=snapshot(ctx,api)
                n('stable_A_id_tag_availability',[row_id(post,A),public_row(post,id_a)['tags'],public_row(post,id_a)['available']],[id_a,['KEEP'],True])
                n('stable_A_exact_path_not_rebound',post['resolved'][id_a],str(A))
                n('ordinary_A_current_size',public_row(post,id_a)['sizeBytes'],A.stat().st_size)
                n('original_history_path',hpath(post,'a-one','historyPublic'),str(A))
                n('ordinary_expected_total',post['summary']['total'],2 if name=='legal-same-name-different-dirs' else 1)
                n('ordinary_expected_available',post['summary']['available'],2 if name=='legal-same-name-different-dirs' else 1)
                if name=='same-path-repeat':
                    n('two_history_runs_preserved',len(post['historyRaw']),2)
                    n('repeat_same_path_one_row',len(post['rows']),1)
                    n('same_path_bytes_unmodified',identity(A),orig)
                if name=='legal-same-name-different-dirs':
                    id_b=row_id(post,B)
                    n('same_filename_distinct_ids',id_a!=id_b and bool(id_b),True)
                    n('same_filename_both_available',sorted(r['fileName'] for r in post['public']),['same.wav','same.wav'])
                    n('both_paths_correct',sorted(post['resolved'].values()),sorted([str(A),str(B)]))
                    n('same_filename_distinct_SHA',identity(A)['sha256']!=identity(B)['sha256'],True)
                if name=='ordinary-missing-restored':
                    n('restored_original_exact_inode_SHA',identity(A),orig)
                record_case={'before':pre,'after':post}
                if name=='ordinary-missing-restored':record_case['missing']=mid
                report['cases'][name]=record_case
    check('no_external_calls',report['forbiddenCalls'],[])
    report['passed']=sum(v['pass'] for v in report['checks'].values());report['total']=len(report['checks'])
    report['failed']=[k for k,v in report['checks'].items() if not v['pass']]
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(f"{report['passed']}/{report['total']}")
    for k in report['failed']:
        v=report['checks'][k];print(k,repr(v['actual']),'!=',repr(v['expected']))
    return int(bool(report['failed']))
if __name__=='__main__':raise SystemExit(main())
