"""Real Tk/HTTP recovery through controlled DNS outage and changed DNS answers."""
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
    import socket
    from unittest.mock import patch
    from url_policy import PublicUrlError
    host="resume-owned.fixture.invalid"
    dns={"mode":"public"}
    orig=socket.getaddrinfo
    def controlled(name,*args,**kwargs):
      if name==host:
        if dns["mode"]=="offline": raise socket.gaierror(socket.EAI_AGAIN,"isolated test DNS outage")
        addr="1.1.1.1" if dns["mode"]=="public" else "127.0.0.1"
        return [(socket.AF_INET,socket.SOCK_STREAM,6,"",(addr,0))]
      return orig(name,*args,**kwargs)
    patcher=patch("url_policy.socket.getaddrinfo",side_effect=controlled)
    patcher.start()
    def seed(ident,source,state="paused"):
      fixture=entrypoint.engine.job_to_payload(entrypoint.engine.job_from_payload(dict(sourceUrl=source,videoQuality="best")))
      return store.upsert(dict(id=ident,state=state,payload=fixture,resumeMode="restart",progress=31,downloaded="31 MB",label=ident))
    assert seed("A","https://"+host+"/asset?token=owned-secret","running")
    original_payload=store.get("A")["payload"]
    before=store.path.read_bytes()
    dns["mode"]="offline"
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
    initial_ids={r["id"] for r in payload["resumeJobs"]}
    refused=app.resume_job("A") is False
    unchanged=store.path.read_bytes()==before
    # Already-admitted job can persist a newly captured pause after DNS fails.
    captured=store.upsert(dict(id="A",state="running",payload=original_payload,resumeMode="restart",progress=31,label="A"))
    # Malformed/local/credentialed literal inputs still cannot create a record.
    unsafe_sources=("http://127.0.0.1/file","http://localhost/file","https://x:y@"+host+"/file","ftp://"+host+"/file")
    unsafe_refused=all(store.upsert(dict(id="invalid-"+str(i),state="paused",payload=dict(sourceUrl=url))) is None for i,url in enumerate(unsafe_sources))
    assert seed("B","https://1.1.1.1/second?token=owned-other")
    store.recover_after_restart()
    _,later=result()
    offline_ids={r["id"] for r in later["resumeJobs"]}
    dns["mode"]="private"
    rejected_private=app.resume_job("A") is False
    private_ids={r["id"] for r in store.records()}
    dns["mode"]="public"
    final={r["id"]:r for r in store.records()}
    checks={
      "initialHTTP200":code==200,
      "outageCanPersistAdmittedJob":bool(captured),
      "unsafeInputsRefused":unsafe_refused,
      "outageKeepsRecordVisible":initial_ids=={"A"},
      "outageResumeRefused":refused,
      "outageAttemptPreservesBytes":unchanged,
      "unrelatedWritePreservesBoth":offline_ids=={"A","B"},
      "privateDNSResumeRefused":rejected_private,
      "privateDNSRetainsDormant":private_ids=={"A","B"},
      "restoreDNSRecoversBoth":set(final)=={"A","B"},
      "recoveredStateInterrupted":final.get("A",{}).get("state")=="interrupted",
      "preservesPayload":final.get("A",{}).get("payload",{}).get("sourceUrl")=="https://"+host+"/asset?token=owned-secret",
      "privacy":not any(x in json.dumps(later["resumeJobs"]) for x in ("owned-secret","owned-other","sourceUrl","payload")),
      "noAutoStart":not app.running and not later.get("busy"),
      "noErrors":not errors
    }
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/"engine.png")
    report={"checks":checks,"initialIds":sorted(initial_ids),"offlineIds":sorted(offline_ids),"privateIds":sorted(private_ids),"finalIds":sorted(final),"errors":errors}
    (out/"report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
    patcher.stop();app.bridge.stop();app.destroy()
    raise SystemExit(0 if all(checks.values()) else 1)
