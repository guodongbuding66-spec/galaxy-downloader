"""Real Dashboard credential-editor refresh races against an isolated production API.

Only synthetic bearer strings and an empty runtime. No user data, downloads,
external service, credential-gate changes, or modified API handlers. A real
SSE EventBroker event triggers each quiet refresh. A browser route holds only
the actual fixture server's jobs response so the user can type before release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

sys.dont_write_bytecode = True
TOKEN_A = "owned-credential-panel-fixture-A"
TOKEN_B = "owned-credential-panel-fixture-B"
REJECTED = "owned-credential-panel-real-401"

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--expect-commit", required=True)
    ap.add_argument("--expect-tree", required=True)
    ap.add_argument("--chromium", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--theme", choices=("light", "dark"), default="light")
    args = ap.parse_args()
    source, out = args.source.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    def fingerprint():
        commit, tree = subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        app = source/"local-engine/web-dashboard/app.js"
        return {"commit": commit, "tree": tree, "app_sha256": hashlib.sha256(app.read_bytes()).hexdigest(),
                "app_clean": not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--","local-engine/web-dashboard/app.js"])}
    before = fingerprint()
    if before["commit"] != args.expect_commit or before["tree"] != args.expect_tree or not before["app_clean"]:
        raise AssertionError("wrong exact product source")

    report = {"source_before": before, "viewport": [args.width,args.height], "theme": args.theme,
              "checks": {}, "metrics": {}, "held_real_responses": [],
              "api_request_classes": [], "external_blocked": [], "page_errors": [], "harness_errors": []}

    def check(name, condition):
        report["checks"][name] = bool(condition)
        print(("PASS" if condition else "FAIL"), name, flush=True)
        return bool(condition)

    def redact(message):
        for token in (TOKEN_A,TOKEN_B,REJECTED):
            message = str(message).replace(token,"<synthetic-credential>")
        return message[:500]

    def authority(header):
        return {"Bearer "+TOKEN_A:"fixture-A","Bearer "+TOKEN_B:"fixture-B",
                "Bearer "+REJECTED:"fixture-rejected","":"none"}.get(header or "", "other")

    with tempfile.TemporaryDirectory(prefix="galaxy-owned-credential-panel-", dir="/tmp") as tmp:
        base = Path(tmp)
        for key, name in (("HOME","home"),("TMPDIR","tmp"),("XDG_CONFIG_HOME","cfg"),
                          ("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),
                          ("XDG_STATE_HOME","xdgstate"),("XDG_RUNTIME_DIR","xdgrun")):
            directory=base/name;directory.mkdir(mode=0o700)
            os.environ[key]=str(directory)
        sys.path[:0] = [str(source/"scripts"),str(source/"local-engine")]
        from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(base/"runtime"))
        from headless_api import GalaxyApiServer
        from headless_media_api import HeadlessMediaApi, HeadlessMediaContext
        from headless_transcript_api import HeadlessTranscriptApi,HeadlessTranscriptContext
        from headless_service import HeadlessRuntime
        import headless_web_dashboard
        assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/"local-engine/web-dashboard").resolve()
        downloads, program, state, data = (base/x for x in ("downloads","program","state","media-data"))
        for directory in (downloads,program,state,data):directory.mkdir()
        media = HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
        transcripts = HeadlessTranscriptApi(downloads,context=HeadlessTranscriptContext(program,data,state,downloads))
        runtime = HeadlessRuntime(downloads,max_queue_size=2)
        server = GalaxyApiServer(("127.0.0.1",0),runtime,TOKEN_A,"127.0.0.1",media,transcripts)
        worker = threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=str(args.chromium.resolve()),headless=True,
                    chromium_sandbox=True,args=["--disable-background-networking","--disable-sync",
                        "--disable-component-update","--disable-domain-reliability","--no-first-run",
                        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                context = browser.new_context(viewport={"width":args.width,"height":args.height},
                                              color_scheme=args.theme,reduced_motion="reduce",service_workers="block")
                def origin_route(route):
                    u=urlsplit(route.request.url)
                    if u.scheme=="http" and f"{u.scheme}://{u.netloc}"==origin:
                        route.continue_()
                    elif u.scheme=="data":
                        route.continue_()
                    else:
                        report["external_blocked"].append(u.scheme+"://"+u.netloc)
                        route.abort()
                context.route("**/*",origin_route)
                # Fixture initialization only. Production code promotes any
                # pending switch in the freshly initialized document.
                context.add_init_script(f"""(() => {{
                  if (sessionStorage.getItem('galaxy.headless.token')===null && sessionStorage.getItem('galaxy.headless.pending-token')===null)
                    sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN_A)});
                }})()""")
                page=context.new_page()
                page.set_default_timeout(3500)
                page.on("pageerror", lambda e:report["page_errors"].append(redact(e)))
                received=[]
                def on_response(response):
                    u=urlsplit(response.url)
                    if u.netloc==urlsplit(origin).netloc and u.path in ("/v1/jobs","/v1/status","/v1/events"):
                        received.append((u.path,response.status))
                def on_request(request):
                    u=urlsplit(request.url)
                    if u.netloc==urlsplit(origin).netloc and u.path.startswith("/v1/"):
                        report["api_request_classes"].append({"path":u.path,"method":request.method,
                                                             "credential":authority(request.header_value("authorization") or "")})
                page.on("request",on_request)
                page.on("response",on_response)

                held=[]
                control={"mode":None,"label":None}
                # Page route takes precedence over the context origin filter,
                # so scope it to the exact isolated origin and known GET.
                def jobs_route(route):
                    if control["mode"] is None or route.request.method!="GET":
                        route.continue_()
                        return
                    headers=dict(route.request.all_headers())
                    original_credential=authority(headers.get("authorization",""))
                    if control["mode"]=="401":
                        # Real production authorization rejection: only the
                        # intercepted request to this owned fixture gets an
                        # invalid synthetic bearer. No client token changes.
                        headers["authorization"]="Bearer "+REJECTED
                    actual=route.fetch(headers=headers,timeout=4000) if control["mode"]=="401" else route.fetch(timeout=4000)
                    report["held_real_responses"].append({"label":control["label"],"status":actual.status,
                        "request_credential":original_credential,
                        "supplied_credential":authority(headers.get("authorization",""))})
                    held.append((route,actual))

                page.route(origin+"/v1/jobs",jobs_route)
                def wait(pred, seconds=5):
                    deadline=time.monotonic()+seconds
                    while time.monotonic()<deadline:
                        if pred():return True
                        page.wait_for_timeout(45)
                    return False
                def shot(name):
                    page.screenshot(path=str(out/(name+".png")),timeout=5000)
                panel=page.locator("#credentialsPanel")
                inputbox=page.locator("#tokenInput")
                opener=page.locator("#credentialsButton")
                submit=page.locator('#credentialsForm button[type="submit"]')
                connection=page.locator("#connectionLabel")
                def value_is(token):
                    return inputbox.input_value()==token
                def current_is(token):
                    return page.evaluate("(expected)=>sessionStorage.getItem('galaxy.headless.token')===expected && sessionStorage.getItem('galaxy.headless.pending-token')===null",token)
                def focused(selector):
                    return page.evaluate("(selector)=>document.activeElement===document.querySelector(selector)",selector)
                def visible():
                    return panel.is_visible()
                def close_if_visible():
                    if visible():
                        opener.click()
                        assert wait(lambda:not visible()), "explicit toggle must close"
                def open_if_hidden():
                    if not visible():
                        opener.click()
                        assert wait(visible), "explicit toggle must open"
                def quiet_hold(label, mode):
                    assert not held and control["mode"] is None
                    control.update(mode=mode,label=label)
                    # A synthetic *status notification*, never a job. The
                    # production EventBroker/SSE client schedules quiet refresh.
                    runtime.events.publish({"event":"status","status":runtime.status()})
                    assert wait(lambda:bool(held)), "actual SSE refresh did not reach jobs handler"
                    expected=401 if mode=="401" else 200
                    assert all(actual.status==expected for _,actual in held), "unexpected fixture status"
                    return expected
                def release(expected):
                    count_before=sum(path=="/v1/jobs" and status==expected for path,status in received)
                    control.update(mode=None,label=None)
                    pending=held[:];held.clear()
                    for route, actual in pending:
                        route.fulfill(response=actual)
                    assert wait(lambda:sum(path=="/v1/jobs" and status==expected for path,status in received)>=count_before+len(pending)), "actual browser response not delivered"
                    # Browser response + Promise.all/json render settle; no
                    # synthetic source hooks or private JS state assignment.
                    page.wait_for_timeout(260)
                def quiet(label,mode="200"):
                    expected=quiet_hold(label,mode)
                    release(expected)
                def track(label, draft=None, target="#tokenInput"):
                    result={"visible":visible(),"input_focused":focused("#tokenInput"),
                            "expected_focus_held":focused(target),"api_current_A":current_is(TOKEN_A),
                            "connection":connection.text_content()}
                    if draft is not None:result["draft_preserved"]=value_is(draft)
                    report["metrics"][label]=result
                    return result

                try:
                    page.goto(origin+"/dashboard/",wait_until="domcontentloaded",timeout=8000)
                    assert wait(lambda:connection.text_content()=="已连接" and ("/v1/events",200) in received), "real authenticated dashboard not ready"
                    # Let the initial SSE frame's scheduled quiet refresh
                    # complete before the explicitly held next response.
                    page.wait_for_timeout(400)
                    # The application defaults to its own light skin; the
                    # browser color-scheme preference alone doesn't set it.
                    # Select the actual preset with real user-visible actions.
                    if args.theme=="dark":
                        page.locator("#skinStudioButton").click()
                        page.locator('[data-skin-preset="studio-graphite"]').click()
                        assert wait(lambda:page.evaluate("()=>document.documentElement.dataset.gleTone")=="dark"), "actual dark skin not applied"
                        page.locator("button[data-skin-close]").click()
                    actual_skin=page.evaluate("()=>({tone:document.documentElement.dataset.gleTone,skin:document.documentElement.dataset.gleSkin,scheme:getComputedStyle(document.documentElement).colorScheme})")
                    report["metrics"]["actual_skin"]=actual_skin
                    check("actual_app_theme_matches_requested_not_only_browser_preference",actual_skin["tone"]==args.theme and actual_skin["scheme"]==args.theme)
                    check("initial_actual_authorized_empty_dashboard",current_is(TOKEN_A) and not visible() and runtime.list_jobs()==[])
                    first_context=page.evaluate("()=>sessionStorage.getItem('galaxy.headless.connection-context')")
                    page.evaluate("()=>{window.__credentialFixtureDocument='original';}")

                    # Deterministic original red: actual authorized quiet
                    # response arrives after manual settings open and typing.
                    expected=quiet_hold("manual-draft-success","200")
                    open_if_hidden()
                    inputbox.fill(TOKEN_B)
                    check("manual_editor_visible_before_response",visible() and value_is(TOKEN_B) and focused("#tokenInput"))
                    shot("01-manual-draft-awaiting-refresh")
                    release(expected)
                    observed=track("manual_draft_after_background_success",TOKEN_B)
                    check("manual_draft_and_focus_survive_actual_success",observed["visible"] and observed["draft_preserved"] and observed["expected_focus_held"])
                    check("draft_is_not_effective_credential_before_explicit_submit",observed["api_current_A"] and not any(x["credential"]=="fixture-B" for x in report["api_request_classes"]))
                    shot("02-manual-draft-after-refresh")

                    # Repeat with a real server 401 while the already open
                    # editor has a draft and keyboard focus on its submit.
                    open_if_hidden()
                    inputbox.fill(TOKEN_B);page.keyboard.press("Tab")
                    check("real_Tab_reaches_connect_button",focused('#credentialsForm button[type="submit"]'))
                    quiet("manual-draft-first-real-401","401")
                    result=track("manual_draft_first_401",TOKEN_B,'#credentialsForm button[type="submit"]')
                    check("manual_draft_401_no_reset_or_focus_steal",result["visible"] and result["draft_preserved"] and result["expected_focus_held"])
                    quiet("manual-draft-second-real-401","401")
                    result=track("manual_draft_second_401",TOKEN_B,'#credentialsForm button[type="submit"]')
                    check("repeated_actual_401_preserves_draft_and_focus",result["visible"] and result["draft_preserved"] and result["expected_focus_held"])
                    shot("03-repeated-401-draft")
                    close_if_visible()
                    check("explicit_close_discards_editor_intent",not visible())
                    open_if_hidden()
                    check("fresh_explicit_open_uses_current_credential",value_is(TOKEN_A))
                    close_if_visible()

                    # An untouched auto-opened authentication prompt should
                    # retain existing automatic success-dismissal behavior.
                    quiet("auto-untouched-real-401","401")
                    check("automatic_401_opens_prefilled_prompt",visible() and value_is(TOKEN_A) and focused("#tokenInput"))
                    shot("04-auto-auth-prompt")
                    quiet("auto-untouched-real-200","200")
                    check("untouched_automatic_prompt_closes_after_success",not visible() and connection.text_content()=="已连接")
                    shot("05-auto-prompt-recovered")
                    close_if_visible()

                    # Typing in an automatic prompt is explicit editing intent.
                    # A successful background refresh must no longer hide it.
                    quiet("auto-edited-real-401","401")
                    assert visible(), "automatic prompt did not reopen"
                    inputbox.fill(TOKEN_B)
                    quiet("auto-edited-real-200","200")
                    result=track("auto_draft_after_success",TOKEN_B)
                    check("typed_automatic_prompt_kept_open",result["visible"] and result["draft_preserved"] and result["expected_focus_held"])
                    shot("06-auto-draft-after-success")

                    # Same-token explicit reconnect closes the panel without
                    # navigating or promoting any pending credential.
                    open_if_hidden()
                    inputbox.fill(TOKEN_A)
                    submit.click()
                    assert wait(lambda:connection.text_content()=="已连接")
                    page.wait_for_timeout(250)
                    check("same_token_submit_closes_editor_without_reload",not visible() and current_is(TOKEN_A)
                          and page.evaluate("()=>window.__credentialFixtureDocument==='original'")
                          and page.evaluate("()=>sessionStorage.getItem('galaxy.headless.connection-context')")==first_context)
                    shot("07-same-token-reconnect")

                    # A deliberately configured new *fixture* token becomes
                    # active only on explicit submit + real document reload.
                    open_if_hidden()
                    inputbox.fill(TOKEN_B)
                    check("all_pre_submit_requests_use_only_current_A",current_is(TOKEN_A)
                          and not any(x["credential"] in ("fixture-B","other") for x in report["api_request_classes"]))
                    server.auth_token=TOKEN_B
                    with page.expect_navigation(wait_until="domcontentloaded",timeout=8000):
                        submit.click()
                    assert wait(lambda:current_is(TOKEN_B) and connection.text_content()=="已连接"), "real switched credential not connected"
                    new_context=page.evaluate("()=>sessionStorage.getItem('galaxy.headless.connection-context')")
                    check("changed_token_explicit_submit_promotes_pending_in_new_document",new_context!=first_context
                          and current_is(TOKEN_B) and page.evaluate("()=>window.__credentialFixtureDocument===undefined")
                          and not visible())
                    check("post_switch_requests_use_new_fixture_credential",any(x["credential"]=="fixture-B" for x in report["api_request_classes"]))
                    check("actual_app_theme_retained_after_credential_reload",wait(lambda:page.evaluate("()=>document.documentElement.dataset.gleTone")==args.theme))
                    shot("08-real-credential-switch")
                    check("all_controlled_responses_are_real_200_or_401",bool(report["held_real_responses"])
                          and all(x["status"] in (200,401) for x in report["held_real_responses"])
                          and any(x["status"]==401 for x in report["held_real_responses"]))
                    check("only_original_separate_loopback_probe_blocked",all(x=="http://127.0.0.1:17837" for x in report["external_blocked"]))
                    check("no_real_download_jobs",runtime.list_jobs()==[])
                    check("no_uncaught_page_errors",not report["page_errors"])
                except Exception as exc:
                    report["harness_errors"].append(redact(exc))
                    try:shot("failure")
                    except Exception:pass
                finally:
                    control.update(mode=None,label=None)
                    for route, actual in held:
                        try:route.fulfill(response=actual)
                        except Exception:pass
                    context.close();browser.close()
        finally:
            server.shutdown();server.server_close();worker.join(timeout=4);runtime.stop()

    report["source_after"]=fingerprint()
    check("source_unchanged",report["source_after"]==report["source_before"])
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"checks_total":len(report["checks"]),"checks_passed":sum(report["checks"].values()),
                      "harness_errors":report["harness_errors"]},ensure_ascii=False,indent=2),flush=True)
    return 0 if all(report["checks"].values()) and not report["harness_errors"] else 1

if __name__=="__main__":
    raise SystemExit(main())
