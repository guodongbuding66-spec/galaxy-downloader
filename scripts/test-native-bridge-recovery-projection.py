"""Real Tk and HTTP bridge recovery projection, synthetic persisted legacy payloads only."""
import argparse, hashlib, json, os, sys, tempfile, threading, time, urllib.request
from pathlib import Path
from PIL import ImageGrab

p=argparse.ArgumentParser()
p.add_argument('--screens',type=Path,required=True)
a=p.parse_args();root=Path(__file__).resolve().parents[1];out=a.screens.resolve();out.mkdir(parents=True,exist_ok=False)
sys.path[0:0]=[str(root/'local-engine'),str(root/'scripts')]
from native_test_runtime import isolated_runtime
with tempfile.TemporaryDirectory(prefix='galaxy-r67-owned-') as tmp:
    os.environ.update(isolated_runtime(Path(tmp)/'runtime'))
    import entrypoint
    from desktop_appearance import save_mode
    save_mode('light')
    # Valid URL syntax using a public-IP literal avoids DNS. The fixture URLs
    # are never contacted: all HTTP calls target the isolated loopback bridge.
    app=entrypoint.engine.EngineWindow(None)
    app.geometry('1366x900+0+0');app.update()
    errors=[];app.report_callback_exception=lambda *e:errors.append(str(e[1]))
    store=app._resume_store
    cases=[
      ('legacy-continue','paused','continue','https://1.1.1.1/asset?token=owned-secret'),
      ('legacy-restart','interrupted','restart','https://1.1.1.1/second?token=owned-other'),
      ('legacy-alternate','paused','continue','https://1.1.1.1/third?token=owned-test'),
    ]
    for ident,state,mode,source in cases:
      job=entrypoint.engine.job_from_payload(dict(sourceUrl=source,videoQuality='best'))
      fixture=entrypoint.engine.job_to_payload(job)
      assert store.upsert(dict(id=ident,state=state,payload=fixture,resumeMode=mode,progress=31,downloaded='31 MB / 100 MB',label=ident)),ident
    before=store.path.read_bytes();raw_modes={r['id']:r['resumeMode'] for r in store.records()}
    def status_get():
      req=urllib.request.Request('http://127.0.0.1:'+os.environ['GALAXY_LOCAL_BRIDGE_PORT']+'/status')
      with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=8) as r:return r.status,json.load(r)
    def result():
      box=[]
      def worker():
        try:box.append(status_get())
        except Exception as exc:box.append(exc)
      thread=threading.Thread(target=worker);thread.start();end=time.monotonic()+12
      while thread.is_alive() and time.monotonic()<end:app.update();time.sleep(.02)
      thread.join(.1);assert box and not isinstance(box[0],Exception),box
      return box[0]
    code,payload=result()
    rows={r['id']:r for r in payload['resumeJobs']}
    actual={k:v['resumeMode'] for k,v in rows.items()}
    checks={'realHTTP200':code==200,'guardEnabled':bool(entrypoint.engine._galaxy_native_media_output_guard),
      'allEffectiveRestart':actual=={ident:'restart' for ident,*_ in cases},
      'recordIdentityPreserved':set(rows)==set(raw_modes) and payload['resumeJobCount']==len(cases),
      'historicalModeUnmodified':{r['id']:r['resumeMode'] for r in store.records()}==raw_modes and store.path.read_bytes()==before,
      'privateSourceNotReturned':not any(x in json.dumps(payload['resumeJobs']) for x in ('owned-secret','owned-other','owned-test','payload','sourceUrl')),
      'noAutoStart':not app.running and not payload.get('busy'),
      'sameProgress':all(r['progress']==31 and r['downloaded']=='31 MB / 100 MB' for r in rows.values()),
      'noErrors':not errors}
    shot=out/'engine.png';ImageGrab.grab(xdisplay=os.environ['DISPLAY']).save(shot)
    report={'checks':checks,'rawModes':raw_modes,'publicModes':actual,'stateSha256':hashlib.sha256(before).hexdigest(),'httpStatus':code,'errors':errors}
    (out/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
    app.bridge.stop();app.destroy()
    raise SystemExit(0 if all(checks.values()) else 1)
