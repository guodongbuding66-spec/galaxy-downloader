"""Deterministic ownership races through the actual headless HTTP API/yt-dlp.

Every source response is generated locally, with a narrow fixture-only URL
admission hook. The real product URL/authorization gates are tested separately.
No third-party media, services, credentials or network access are needed.
"""
from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"local-engine"))
import headless_service as hs
from url_policy import validated_public_http_url

BODY=(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"+
      hashlib.shake_256(b"Galaxy owned headless generation fixture").digest(256*1024))
SHA=hashlib.sha256(BODY).hexdigest()
TOKEN="test-owned-headless-generation-token"


def wait(predicate,label,timeout=8):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.015)
    raise AssertionError(label)


def http(base,path,*,method="GET",data=None,auth=True,origin=None):
    headers={"Authorization":"Bearer "+TOKEN} if auth else {}
    if data is not None:headers["Content-Type"]="application/json"
    if origin:headers["Origin"]=origin
    request=Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers,method=method)
    try:
        with urlopen(request,timeout=6) as response:return response.status,json.loads(response.read())
    except HTTPError as exc:
        with exc:return exc.code,json.loads(exc.read())


class CaseRuntime:
    def __init__(self,root:Path):
        self.root=root;self.runtime=hs.HeadlessRuntime(root,max_queue_size=4)
        self.server=hs.GalaxyHeadlessServer(("127.0.0.1",0),self.runtime,TOKEN,"127.0.0.1")
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base=f"http://127.0.0.1:{self.server.server_address[1]}"
        self.subscriber,self.channel=self.runtime.events.subscribe()
        self.releases=[]
    def close(self):
        for event in self.releases:event.set()
        self.runtime.events.unsubscribe(self.subscriber)
        self.runtime.stop();self.server.shutdown();self.server.server_close();self.thread.join(2)
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def submit(self,url):
        status,payload=http(self.base,"/v1/download",method="POST",data={"sourceUrl":url})
        assert status==202 and payload["ok"],(status,payload)
        return payload["job"]["id"]
    def action(self,job,action):
        code,payload=http(self.base,f"/v1/jobs/{job}/{action}",method="POST")
        assert code==(202 if action=="retry" else 200) and payload["ok"],(code,payload)
        return payload["job"]
    def job(self,job):
        code,payload=http(self.base,f"/v1/jobs/{job}");assert code==200
        return payload["job"]
    def state(self,job,state):
        wait(lambda:self.job(job)["state"]==state,"API state "+state)
        return self.job(job)
    def barrier(self):
        entered,release=threading.Event(),threading.Event();self.releases.append(release);return entered,release
    def events(self,job):
        out=[]
        while True:
            try:e=self.channel.get_nowait()
            except queue.Empty:break
            if e.get("job",{}).get("id")==job:out.append(e)
        return out
    def verify(self,job,expected=BODY):
        record=self.state(job,"completed");assert record["progress"]==100.0 and record["fileName"]
        path=self.root/record["fileName"];assert path.is_file() and path.read_bytes()==expected
        return hashlib.sha256(path.read_bytes()).hexdigest()


def run():
    for key in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy"):
        os.environ[key]="http://127.0.0.1:9"
    os.environ["NO_PROXY"]=os.environ["no_proxy"]="127.0.0.1,localhost"
    source_requests=[];request_lock=threading.Lock();allowed=set();results=[]
    extract_calls={};depth=threading.local();real_extract=hs.YoutubeDL.extract_info
    def counted_extract(ydl,url,*a,**kw):
        level=getattr(depth,"value",0);depth.value=level+1
        if level==0 and url in allowed:
            with request_lock:extract_calls[url]=extract_calls.get(url,0)+1
        try:return real_extract(ydl,url,*a,**kw)
        finally:depth.value=level
    def calls(name):
        with request_lock:return extract_calls.get(origin+name+".mp4",0)
    class Source(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def serve(self,body=True):
            with request_lock:source_requests.append({"method":self.command,"path":self.path})
            if self.path.startswith("/failure-"):self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type","video/mp4");self.send_header("Content-Length",str(len(BODY)));self.end_headers()
            try:
                if body:self.wfile.write(BODY)
            except (BrokenPipeError,ConnectionResetError,OSError):pass
        def do_GET(self):self.serve()
        def do_HEAD(self):self.serve(False)
    server=ThreadingHTTPServer(("127.0.0.1",0),Source);threading.Thread(target=server.serve_forever,daemon=True).start()
    origin=f"http://127.0.0.1:{server.server_port}/"
    def fixture(name):
        url=origin+name+".mp4";allowed.add(url);return url
    def requests(name):
        with request_lock:return [r for r in source_requests if r["path"]=="/"+name+".mp4"]
    def result(case,**values):
        results.append({"case":case,**values});print(json.dumps(results[-1],ensure_ascii=False),flush=True)
    def test_validate(url):
        # Permit exactly the self-generated source URL in this isolated
        # fixture, never relax validation in the application or other URLs.
        return url if url in allowed else validated_public_http_url(url)
    def gate_before_claim(case):
        entered,release=case.barrier();real=case.runtime._claim_queued
        def gate(task):
            if not entered.is_set():entered.set();assert release.wait(5)
            return real(task)
        case.runtime._claim_queued=gate
        return entered,release
    def gate_terminal(case,target="completed"):
        entered,release=case.barrier();real=case.runtime._commit_terminal
        def gate(task,state,detail,file_name="",**publication_evidence):
            if state==target and not entered.is_set():entered.set();assert release.wait(5)
            return real(task,state,detail,file_name,**publication_evidence)
        case.runtime._commit_terminal=gate
        return entered,release
    def ordered(events,*,terminal=None):
        states=[e["job"]["state"] for e in events]
        assert events and states[0]=="queued",states
        assert all(e["job"]["progress"]<100.0 for e in events if e["job"]["state"]!="completed"),events
        if terminal:assert states[-1]==terminal and states.count(terminal)==1,states
        return states
    try:
        with tempfile.TemporaryDirectory(prefix="galaxy-headless-r25-") as folder:
            root=Path(folder)
            # No test URL override here. Actual production security gate.
            with CaseRuntime(root/"security") as c:
                url=fixture("security-reject")
                status,denial=http(c.base,"/v1/download",method="POST",data={"sourceUrl":url})
                assert status==502 and not denial["ok"] and "public http(s)" in denial["error"]
                status,_=http(c.base,"/v1/jobs",auth=False);assert status==401
                status,_=http(c.base,"/v1/jobs",origin="https://untrusted.invalid");assert status==401
                assert not requests("security-reject") and not c.runtime.list_jobs()
                result("production-url-and-auth-gates",loopbackStatus=502,authStatus=401,crossOriginStatus=401,sourceRequests=0)
            with patch("headless_service.validated_public_http_url",side_effect=test_validate), patch.object(hs.YoutubeDL,"extract_info",counted_extract):
                # Same real queued->worker handoff as the original RED case.
                with CaseRuntime(root/"queued-pause") as c:
                    enter,release=gate_before_claim(c);job=c.submit(fixture("queued-pause"));assert enter.wait(3)
                    assert c.job(job)["state"]=="queued";assert c.action(job,"pause")["state"]=="paused"
                    release.set();wait(lambda:c.runtime._active_job is None,"discard stale worker token")
                    assert c.job(job)["state"]=="paused" and not requests("queued-pause") and calls("queued-pause")==0 and not list(c.root.iterdir())
                    assert c.action(job,"resume")["state"] in {"queued","running","completed"};sha=c.verify(job)
                    states=ordered(c.events(job),terminal="completed");assert states.count("paused")==1 and calls("queued-pause")==1
                    result("queued-pause-no-request-then-resume",sourceRequestsWhilePaused=0,backendExecutions=1,actualSha=sha,events=states)
                with CaseRuntime(root/"queued-cancel-retry") as c:
                    enter,release=gate_before_claim(c);job=c.submit(fixture("queued-cancel-retry"));assert enter.wait(3)
                    assert c.action(job,"cancel")["state"]=="cancelled" and not requests("queued-cancel-retry")
                    retried=c.action(job,"retry");assert retried["attempt"]==2 and retried["state"]=="queued"
                    assert not requests("queued-cancel-retry") and calls("queued-cancel-retry")==0 and not list(c.root.iterdir())
                    release.set();sha=c.verify(job);states=ordered(c.events(job),terminal="completed")
                    assert states[:3]==["queued","cancelled","queued"] and calls("queued-cancel-retry")==1 and requests("queued-cancel-retry"),(states,requests("queued-cancel-retry"))
                    result("queued-cancel-retry-before-old-worker-release",oldGenerationRequests=0,newGenerationRequests=len(requests("queued-cancel-retry")),backendExecutions=1,actualSha=sha,events=states)
                with CaseRuntime(root/"fifo") as c:
                    enter,release=gate_before_claim(c);a=c.submit(fixture("fifo-a"));assert enter.wait(3);b=c.submit(fixture("fifo-b"))
                    assert c.action(a,"pause")["state"]=="paused";assert c.action(a,"resume")["state"]=="queued"
                    release.set();c.verify(b);c.verify(a)
                    with request_lock:
                        paths=[r["path"] for r in source_requests if r["path"] in {"/fifo-a.mp4","/fifo-b.mp4"}]
                    groups=[path for i,path in enumerate(paths) if i==0 or path!=paths[i-1]]
                    assert groups==["/fifo-b.mp4","/fifo-a.mp4"] and calls("fifo-a")==calls("fifo-b")==1,paths
                    result("stale-queue-token-fifo",actualRequestOrder=paths,backendExecutionsPerJob=1)
                # Cancellation before the first wait used to kill _run.
                with CaseRuntime(root/"cancel-before-wait") as c:
                    enter,release=c.barrier();base=c.runtime._wait_if_paused
                    def gate(job_id,generation):
                        if not enter.is_set():enter.set();assert release.wait(5)
                        return base(job_id,generation)
                    c.runtime._wait_if_paused=gate
                    job=c.submit(fixture("cancel-before-wait"));assert enter.wait(3)
                    assert c.action(job,"cancel")["state"]=="cancelling";release.set();c.state(job,"cancelled")
                    assert c.runtime._worker.is_alive() and not requests("cancel-before-wait") and calls("cancel-before-wait")==0
                    next_job=c.submit(fixture("after-early-cancel"));sha=c.verify(next_job)
                    result("cancel-before-first-wait-worker-survives",sourceRequests=0,workerAlive=True,nextJobSha=sha)
                with CaseRuntime(root/"pause-before-wait") as c:
                    enter,release=c.barrier();base=c.runtime._wait_if_paused
                    def gate(job_id,generation):
                        if not enter.is_set():enter.set();assert release.wait(5)
                        return base(job_id,generation)
                    c.runtime._wait_if_paused=gate
                    job=c.submit(fixture("pause-before-wait"));assert enter.wait(3)
                    assert c.action(job,"pause")["state"]=="pausing";release.set();c.state(job,"paused")
                    assert not requests("pause-before-wait") and calls("pause-before-wait")==0
                    c.action(job,"resume");sha=c.verify(job);assert calls("pause-before-wait")==1
                    result("admitted-pause-before-provider-io",requestsWhilePaused=0,actualSha=sha)
                with CaseRuntime(root/"shutdown-stale-generation") as c:
                    enter,release=gate_before_claim(c);job=c.submit(fixture("shutdown-stale-generation"));assert enter.wait(3)
                    c.action(job,"pause");c.action(job,"resume")
                    newer=c.runtime.get(job);generation=newer.generation
                    shutdown=threading.Thread(target=c.runtime.stop);shutdown.start();wait(c.runtime._stopping.is_set,"stop begins")
                    release.set();shutdown.join(5)
                    assert not shutdown.is_alive() and not c.runtime._worker.is_alive()
                    assert newer.generation==generation and not newer.cancel_event.is_set() and newer.state=="queued"
                    assert not requests("shutdown-stale-generation") and calls("shutdown-stale-generation")==0
                    result("shutdown-old-token-cannot-mutate-new-generation",sourceRequests=0,workerExited=True)
                # Actual backend completed its file; the lock must arbitrate
                # accepted cancel/pause immediately before terminal commit.
                for action in ("cancel","pause"):
                    with CaseRuntime(root/("terminal-"+action)) as c:
                        name="terminal-"+action;enter,release=gate_terminal(c);job=c.submit(fixture(name));assert enter.wait(6)
                        assert c.job(job)["state"]=="running" and c.job(job)["progress"]==99.0
                        output=list(c.root.glob("*.mp4"));assert len(output)==1 and output[0].read_bytes()==BODY
                        prior=len(requests(name));accepted=c.action(job,action)
                        assert accepted["state"]==("cancelling" if action=="cancel" else "pausing")
                        release.set()
                        if action=="cancel":
                            record=c.state(job,"cancelled");assert record["progress"]<100 and not record["fileName"] and "files preserved" in record["detail"]
                            assert record["verifiedOutputCount"]==record["verifiedItemCount"]==record["expectedItemCount"]==1
                            states=ordered(c.events(job),terminal="cancelled");assert "completed" not in states
                        else:
                            record=c.state(job,"paused");assert record["progress"]<100 and "files retained" in record["detail"]
                            c.action(job,"resume");assert c.verify(job)==SHA
                            states=ordered(c.events(job),terminal="completed");assert "paused" in states
                        assert len(requests(name))==prior and output[0].read_bytes()==BODY
                        result("terminal-"+action,acceptedState=accepted["state"],events=states,preservedFileSha=SHA,extraRequests=0)
                with CaseRuntime(root/"failure-cancel") as c:
                    enter,release=gate_terminal(c,"failed");job=c.submit(fixture("failure-cancel"));assert enter.wait(6)
                    assert c.action(job,"cancel")["state"]=="cancelling";release.set();c.state(job,"cancelled")
                    states=ordered(c.events(job),terminal="cancelled");assert "failed" not in states
                    result("failure-commit-cancel-wins",events=states,sourceRequests=len(requests("failure-cancel")))
                # Real downloader hook at a deterministic boundary between
                # cooperative wait returning and its progress state write.
                for action in ("pause","cancel"):
                    with CaseRuntime(root/("progress-"+action)) as c:
                        enter,release=c.barrier();base_wait=c.runtime._wait_if_paused;base_progress=c.runtime._commit_progress
                        in_progress=threading.Event()
                        def progress(task,**changes):
                            in_progress.set()
                            try:return base_progress(task,**changes)
                            finally:in_progress.clear()
                        def wait_hook(job_id,generation):
                            value=base_wait(job_id,generation)
                            if value and in_progress.is_set() and not enter.is_set():enter.set();assert release.wait(5)
                            return value
                        c.runtime._commit_progress=progress;c.runtime._wait_if_paused=wait_hook
                        name="progress-"+action;job=c.submit(fixture(name));assert enter.wait(6)
                        before=c.job(job);assert before["progress"]==0.0
                        c.action(job,action);release.set()
                        if action=="pause":
                            paused=c.state(job,"paused");assert paused["progress"]==before["progress"] and paused["fileName"]==before["fileName"]
                            c.action(job,"resume");sha=c.verify(job);states=ordered(c.events(job),terminal="completed")
                        else:
                            cancelled=c.state(job,"cancelled");assert cancelled["progress"]==0.0 and not cancelled["fileName"]
                            states=ordered(c.events(job),terminal="cancelled");sha=None
                        result("atomic-progress-"+action,progressBefore=before["progress"],actualSha=sha,events=states)
                # A concurrent publisher used to send completed then queued.
                with CaseRuntime(root/"ordered-events") as c:
                    enter,release=c.barrier();base=c.runtime.events.publish;submitted=[]
                    def publish(event):
                        if event["event"]=="job.queued" and not enter.is_set():enter.set();assert release.wait(5)
                        return base(event)
                    c.runtime.events.publish=publish
                    thread=threading.Thread(target=lambda:submitted.append(c.submit(fixture("ordered-events"))));thread.start();assert enter.wait(3)
                    time.sleep(.15);assert not requests("ordered-events"),"worker bypassed ordered admission publication"
                    release.set();thread.join(5);assert len(submitted)==1
                    assert c.verify(submitted[0])==SHA;states=ordered(c.events(submitted[0]),terminal="completed")
                    result("event-commit-order",events=states,lastEvent=states[-1])
                # Real SSE initial status must not be newer than queued
                # events captured between subscription and status snapshot.
                with CaseRuntime(root/"sse-order") as c:
                    enter,release=c.barrier();base=c.runtime.events.subscribe;messages=[];submitted=[];reader_errors=[]
                    def subscribe():
                        pair=base();enter.set();assert release.wait(5);return pair
                    c.runtime.events.subscribe=subscribe
                    def read_sse():
                        try:
                            req=Request(c.base+"/v1/events",headers={"Authorization":"Bearer "+TOKEN})
                            with urlopen(req,timeout=8) as response:
                                while True:
                                    line=response.readline()
                                    if not line:break
                                    if not line.startswith(b"data:"):continue
                                    e=json.loads(line[5:]);messages.append(e)
                                    if e.get("job",{}).get("state")=="completed":return
                        except Exception as exc:reader_errors.append(str(exc))
                    reader=threading.Thread(target=read_sse,daemon=True);reader.start();assert enter.wait(3)
                    thread=threading.Thread(target=lambda:submitted.append(c.submit(fixture("sse-order"))));thread.start();time.sleep(.15);assert not requests("sse-order")
                    release.set();thread.join(5);assert len(submitted)==1;c.verify(submitted[0]);reader.join(8)
                    assert not reader.is_alive() and not reader_errors and messages[0]["event"]=="status" and not messages[0]["status"]["jobs"],(messages,reader_errors)
                    states=ordered(messages[1:],terminal="completed")
                    result("actual-sse-atomic-initial-snapshot",initialJobs=0,events=states)
    finally:server.shutdown();server.server_close()
    print(json.dumps({"checks":len(results),"results":results,"ownedFixtureBytes":len(BODY),"ownedFixtureSha":SHA,
        "scope":"real headless HTTP API, real yt-dlp on generated loopback responses; deterministic thread barrier timing, no production URL-policy bypass"},ensure_ascii=False),flush=True)


if __name__=="__main__":run()
