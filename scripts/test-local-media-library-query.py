"""R126 compound media-library queries on real disposable files and SQLite, without GUI/network."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sqlite3
from contextlib import closing
import sys
import tempfile
import wave

p=argparse.ArgumentParser()
p.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
p.add_argument('--out', type=Path, required=True)
p.add_argument('--expect-commit')
p.add_argument('--expect-tree')
a=p.parse_args()
source=a.source.resolve()

def git(*args):
    return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
commit=git('rev-parse','HEAD')
tree=git('rev-parse','HEAD^{tree}')
assert not a.expect_commit or commit==a.expect_commit
assert not a.expect_tree or tree==a.expect_tree
assert not git('status','--porcelain')
sys.path.insert(0,str(source/'local-engine'))
from media_library import list_media_items,search_media_items,sync_media_library,resolve_media_item_path,media_library_path
from headless_media_api import HeadlessMediaContext,HeadlessMediaApi

sha=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
report={'commit':commit,'tree':tree,'scope':'Real filesystem/SQLite/HeadlessMediaApi and actual native query function, not GUI. All fixtures self-authored; no network.', 'checks': {},'scenarios':{},'preservation':{}}
def check(name,actual,expected):
    report['checks'][name]={'actual':actual,'expected':expected,'pass':actual==expected}
def record(path, title, timestamp, duration=0):
    return {'state':'completed','filePath':str(path),'fileName':path.name,'label':title,'durationSeconds':duration,'finishedAt':timestamp}
def titles(rows): return [r['title'] for r in rows]
def ids(rows): return [r['id'] for r in rows]

with tempfile.TemporaryDirectory(prefix='r126-real-media-') as d:
    root=Path(d); dl=root/'downloads'; state=root/'state'; pg=root/'program'
    # Importing desktop theme tokens reads the runtime appearance preference.
    # Isolate that too, before importing the actual desktop query function.
    from native_test_runtime import isolated_runtime
    os.environ.update(isolated_runtime(root/'runtime'))
    from desktop_library import _query_library_items
    for f in (dl,state,pg): f.mkdir()
    ctx=HeadlessMediaContext(pg,state,dl); api=HeadlessMediaApi(dl,context=ctx)
    hashes={}
    def wave_file(name, ts, length=8000):
        path=dl/(name+'.wav')
        with wave.open(str(path),'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(length*2))
        hashes[path]=sha(path)
        return record(path,name,ts,length/8000)
    def documents(start,stop):
        rows=[]
        for i in range(start,stop):
            path=dl/f'R126 shared doc {i:03d}.txt'
            path.write_text(f'Self-authored unique ordinary document fixture {i:03d}\n',encoding='utf-8')
            hashes[path]=sha(path)
            t=dt.datetime(2026,12,2,tzinfo=dt.timezone.utc)+dt.timedelta(seconds=i)
            rows.append(record(path,path.stem,t.isoformat(timespec='seconds').replace('+00:00','Z')))
        return list(reversed(rows))
    def native(query='',kind=None,availability='all'):
        return _query_library_items(ctx,query,kind,availability)
    a1=wave_file('R126 shared sound A','2026-12-01T00:00:00Z')
    assert sync_media_library(ctx,documents(0,199)+[a1])==200
    audioA=list_media_items(ctx,limit=500,media_type='audio')[0]
    targetA=audioA['id']
    check('200_total',api.summary()['total'],200)
    check('200_native_combined_includes_boundary_audio',ids(native('R126 shared','audio')),[targetA])
    check('200_api_without_keyword_audio',ids(api.list_items(media_type='audio')['items']),[targetA])
    check('200_api_broad_combined_includes_audio',ids(api.list_items(query='R126 shared',media_type='audio')['items']),[targetA])
    assert sync_media_library(ctx,documents(199,200))==1
    check('201_total_available',(api.summary()['total'],api.summary()['available']),(201,201))
    check('201_native_broad_audio_includes_old_audio',ids(native('R126 shared','audio')),[targetA])
    check('201_native_narrow_audio_control',ids(native('R126 shared sound A','audio')),[targetA])
    check('201_api_broad_audio_includes_old_audio',ids(api.list_items(query='R126 shared',media_type='audio')['items']),[targetA])
    check('201_api_narrow_audio_control',ids(api.list_items(query='R126 shared sound A',media_type='audio')['items']),[targetA])
    check('201_native_only_audio_control',ids(native(kind='audio')),[targetA])
    report['scenarios']['201']={'summary':api.summary(),'unfilteredSearchCount':len(search_media_items(ctx,'R126 shared',limit=500)),'audioId':targetA}
    a2=wave_file('R126 shared sound B','2026-12-01T00:00:01Z',4000)
    assert sync_media_library(ctx,[a2])==1
    by_name={x['title']:x for x in list_media_items(ctx,limit=500,media_type='audio')}
    targetB=by_name['R126 shared sound B']['id']
    check('202_type_order_control',ids(native(kind='audio')),[targetB,targetA])
    check('202_api_no_keyword_page_0',ids(api.list_items(media_type='audio',limit=1,offset=0)['items']),[targetB])
    check('202_api_no_keyword_page_1',ids(api.list_items(media_type='audio',limit=1,offset=1)['items']),[targetA])
    check('202_api_keyword_page_0',ids(api.list_items(query='R126 shared',media_type='audio',limit=1,offset=0)['items']),[targetB])
    check('202_api_keyword_page_1',ids(api.list_items(query='R126 shared',media_type='audio',limit=1,offset=1)['items']),[targetA])
    check('202_api_keyword_page_2',ids(api.list_items(query='R126 shared',media_type='audio',limit=1,offset=2)['items']),[])
    check('202_api_narrow_sound_page_0',ids(api.list_items(query='R126 shared sound',media_type='audio',limit=1,offset=0)['items']),[targetB])
    check('202_api_narrow_sound_page_1',ids(api.list_items(query='R126 shared sound',media_type='audio',limit=1,offset=1)['items']),[targetA])
    check('202_no_keyword_other_unchanged',len(api.list_items(media_type='other',limit=10)['items']),10)
    # Real external rename away from indexed download root. Preserve original bytes.
    old_path=Path(a1['filePath']); archive=root/'preserved-sound-A.wav'
    old_path.rename(archive); hashes[archive]=hashes.pop(old_path)
    sync_media_library(ctx,[])
    check('missing_audio_actual_path_blocked',resolve_media_item_path(ctx,targetA) is None,True)
    check('available_audio_actual_path_matches',resolve_media_item_path(ctx,targetB)==Path(a2['filePath']),True)
    check('202_native_type_and_missing_only',ids(native(kind='audio',availability='missing')),[targetA])
    check('202_native_query_type_and_missing',ids(native('R126 shared','audio','missing')),[targetA])
    check('202_native_query_type_and_available',ids(native('R126 shared','audio','available')),[targetB])
    check('202_native_query_only_missing',ids(native('R126 shared',availability='missing')),[targetA])
    check('202_native_narrow_query_type_and_missing',ids(native('R126 shared sound','audio','missing')),[targetA])
    check('202_native_narrow_query_type_and_available',ids(native('R126 shared sound','audio','available')),[targetB])
    # Library legitimately accumulates completed records across multiple
    # sync batches each <=300, even if history is bounded.
    assert sync_media_library(ctx,documents(200,498))==298
    check('500_total_missing',(api.summary()['total'],api.summary()['missing']),(500,1))
    check('500_native_noquery_missing_boundary',ids(native(availability='missing')),[targetA])
    assert sync_media_library(ctx,documents(498,499))==1
    check('501_total_missing',(api.summary()['total'],api.summary()['missing']),(501,1))
    check('501_native_noquery_missing_should_include_old',ids(native(availability='missing')),[targetA])
    check('501_native_type_missing_control',ids(native(kind='audio',availability='missing')),[targetA])
    check('501_native_exact_query_missing_control',ids(native('R126 shared sound A',availability='missing')),[targetA])
    check('501_native_query_type_available_should_include_old',ids(native('R126 shared','audio','available')),[targetB])
    report['scenarios']['501']={'summary':api.summary(),'audioIds':ids(native(kind='audio')),'native_noquery_count':len(native()),'native_noquery_missing_count':len(native(availability='missing')),'main_filtered_hits':{k:ids(native('R126 shared','audio',k)) for k in ('available','missing')}}
    report['preservation']={'fixtureCount':len(hashes),'allBytesMatch':all(path.is_file() and sha(path)==h for path,h in hashes.items()),'renamedAudioSha256':sha(archive),'audioBSha256':sha(Path(a2['filePath']))}
    check('all_501_original_fixture_bytes_retained',report['preservation']['allBytesMatch'],True)

    # Keep identical baseline check names/counts separate from expanded cases.
    report['baseline35']={k:v for k,v in report['checks'].items()}
    assert len(report['baseline35']) == 35
    # Query 200 is a total window across pages, after applying type.
    all_docs = list_media_items(ctx,media_type='other',limit=500)
    expected_ids=ids(all_docs)
    check('query_ceiling_200',ids(search_media_items(ctx,'R126 shared',media_type='other',limit=500)),expected_ids[:200])
    check('api_cap_100',ids(api.list_items(query='R126 shared',media_type='other',limit=500)['items']),expected_ids[:100])
    check('api_second_page_100',ids(api.list_items(query='R126 shared',media_type='other',limit=100,offset=100)['items']),expected_ids[100:200])
    check('api_offset_199_oversized_limit_only_one',ids(api.list_items(query='R126 shared',media_type='other',limit=100,offset=199)['items']),expected_ids[199:200])
    check('api_offset_200_empty',ids(api.list_items(query='R126 shared',media_type='other',limit=100,offset=200)['items']),[])
    check('api_offset_10000_empty',ids(api.list_items(query='R126 shared',media_type='other',offset=10000)['items']),[])
    check('direct_search_offset_199_only_one',ids(search_media_items(ctx,'R126 shared',media_type='other',limit=500,offset=199)),expected_ids[199:200])
    check('direct_search_offset_200_empty',ids(search_media_items(ctx,'R126 shared',limit=500,offset=200)),[])
    check('nonquery_library_limit_500',len(native()),500)
    check('nonquery_list_offset_500_allowed',ids(list_media_items(ctx,limit=500,offset=500)),[targetA])
    check('blank_query_scoped_list_not_search_cap',ids(search_media_items(ctx,'   ',limit=500,offset=500)),[targetA])
    check('native_500_available_at_501_total',len(native(availability='available')),500)

    # Literal LIKE escape tests use labels instead of platform-invalid
    # filename characters. The physical files are ordinary portable text files.
    labels=['R126 escapes 100%', 'R126 escapes 100x',
            'R126 escapes foo_bar','R126 escapes fooXbar',
            'R126 escapes slash\\mark','R126 escapes slashXmark',
            'R126 tie A','R126 tie B','R126 tie C',
            ('L'*159)+'% trailing','L'*159+'X trailing']
    fixture=[]
    for i,label in enumerate(labels):
        path=dl/f'R126 extra {i:02d}.txt'
        path.write_text(f'Self-authored extra {i}\n',encoding='utf-8')
        hashes[path]=sha(path)
        fixture.append(record(path,label,'2026-12-03T00:00:00Z'))
    assert sync_media_library(ctx,fixture)==len(labels)
    for q,expected in [
        ('100%',labels[0]),('foo_bar',labels[2]),('slash\\mark',labels[4]),
        ('L'*159+'%',labels[9]),
    ]:
        check('literal_direct_'+str(len(q))+'_'+q[:16],titles(search_media_items(ctx,q,limit=500,media_type='other')),[expected])
        check('literal_native_'+str(len(q))+'_'+q[:16],titles(native(q,'other','available')),[expected])
        check('literal_api_'+str(len(q))+'_'+q[:16],titles(api.list_items(query=q,media_type='other')['items']),[expected])
    # Verify AND grouping against all searchable OR fields: match via file,
    # source host or tag, never bypass the type/available filters.
    from media_library import set_media_item_tags
    set_media_item_tags(ctx,targetB,['R126 tag % literal'])
    set_media_item_tags(ctx,targetA,['R126 tag % literal'])
    check('tag_or_keeps_type_available_and',ids(native('R126 tag % literal','audio','available')),[targetB])
    check('tag_or_keeps_type_missing_and',ids(native('R126 tag % literal','audio','missing')),[targetA])
    check('tag_or_cannot_leak_other_type',ids(native('R126 tag % literal','other','available')),[])
    check('file_name_or_cannot_leak_other_type',ids(native('R126 extra','audio','available')),[])
    # Real stored equal-time rows, sorted consistently even across different
    # query forms/offsets. Check actual persisted sort keys rather than
    # manufacturing records directly in SQLite.
    with closing(sqlite3.connect(media_library_path(ctx))) as conn:
        keys=conn.execute("SELECT id, finished_at, created_at FROM media_items WHERE title LIKE 'R126 tie %'").fetchall()
    check('real_tie_fixture_size',len(keys),3)
    check('real_tie_has_equal_prior_keys',len({(r[1],r[2]) for r in keys})<len(keys),True)
    expected_tie=[r[0] for r in sorted(sorted(keys,key=lambda r:r[0]),key=lambda r:(r[1],r[2]),reverse=True)]
    check('stable_tie_direct',ids(search_media_items(ctx,'R126 tie',limit=10)),expected_tie)
    check('stable_tie_native',ids(native('R126 tie','other','available')),expected_tie)
    check('stable_tie_api_all',ids(api.list_items(query='R126 tie',media_type='other')['items']),expected_tie)
    check('stable_tie_api_pages',[api.list_items(query='R126 tie',media_type='other',limit=1,offset=i)['items'][0]['id'] for i in range(3)],expected_tie)
    check('all_extended_original_fixture_bytes_retained',all(path.is_file() and sha(path)==h for path,h in hashes.items()),True)
    report['extendedFixtureCount']=len(hashes)
report['sourceUnchanged']=(git('rev-parse','HEAD')==commit and git('rev-parse','HEAD^{tree}')==tree and not git('status','--porcelain'))
report['failed']=[k for k,v in report['checks'].items() if not v['pass']]
report['passed']=sum(v['pass'] for v in report['checks'].values())
report['baselinePassed']=sum(v['pass'] for v in report['baseline35'].values())
report['extendedPassed']=report['passed']-report['baselinePassed']
report['extendedTotal']=len(report['checks'])-35
a.out.parent.mkdir(parents=True,exist_ok=True)
with a.out.open('x',encoding='utf-8') as f: json.dump(report,f,ensure_ascii=False,indent=2)
print(json.dumps({'scope':report['scope'],'passed':report['passed'],'total':len(report['checks']),'baselinePassed':report['baselinePassed'],'extendedPassed':report['extendedPassed'],'extendedTotal':report['extendedTotal'],'failed':report['failed'],'scenarios':report['scenarios'],'preservation':report['preservation'],'sourceUnchanged':report['sourceUnchanged']},ensure_ascii=False))
assert report['sourceUnchanged']
raise SystemExit(1 if report['failed'] else 0)
