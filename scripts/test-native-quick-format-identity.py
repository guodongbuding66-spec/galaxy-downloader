"""Independent native format identity/presentation audit using self-authored metadata.

The true catalog builder and real Tk quick-preview presentation are exercised.
Validation and the parser return only self-authored metadata. Actual native
dropdown mouse/key selection and the real action callback submit solely to a
controlled rejection fixture; no transfer, network or real queue starts.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from types import SimpleNamespace
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from unittest.mock import patch

from PIL import ImageGrab


def run(args):
    source = args.source.resolve() if args.source else Path(__file__).resolve().parents[1]
    source_commit = args.source_commit or subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    sys.path[:0] = [str(source / 'scripts'), str(source / 'local-engine')]
    from native_test_runtime import isolated_runtime

    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-format-identity-ui-') as td:
        os.environ.update(isolated_runtime(Path(td) / 'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original = tk.Tk.__init__
        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call('tk', 'scaling', args.scale)
        tk.Tk.__init__ = scaled

        import entrypoint
        import bridge
        import desktop_quick_download as quick
        from media_format_catalog import build_media_format_catalog, public_media_format_catalog
        reveal = runpy.run_path(str(source / 'scripts/test-native-transfer-presentation.py'))['reveal']
        Input = runpy.run_path(str(source / 'scripts/test-native-media-library-stable-filters.py'))['Input']

        # Pure, invented format metadata; no real media or protected content.
        # Two video and two audio tracks intentionally have the exact same
        # human labels while their genuine format IDs and ranking differ.
        # The production catalog, not a fake label map, establishes this.
        def metadata(format_id, **fields):
            return {'format_id': format_id, 'url': f'https://example.invalid/owned/{format_id}', **fields}

        duplicate_formats = [
            metadata('owned-v-first', height=1080, width=1920, fps=30, vbr=3100,
                     vcodec='avc1.640028', acodec='none', ext='mp4', protocol='https'),
            metadata('owned-v-second', height=1080, width=1920, fps=30, vbr=1700,
                     vcodec='avc1.64002a', acodec='none', ext='mp4', protocol='m3u8_native'),
            metadata('owned-v-third', height=720, width=1280, fps=30, vbr=900,
                     vcodec='avc1.64001f', acodec='none', ext='mp4'),
            metadata('owned-a-first', abr=128, asr=48000, audio_channels=2,
                     vcodec='none', acodec='mp4a.40.2', ext='m4a', language='en'),
            metadata('owned-a-second', abr=128, asr=44100, audio_channels=2,
                     vcodec='none', acodec='mp4a.40.2', ext='m4a', language='en'),
            metadata('owned-a-third', abr=96, asr=44100, audio_channels=2,
                     vcodec='none', acodec='mp4a.40.2', ext='m4a', language='en'),
        ]
        # Long real catalog labels with differences near the right-hand end.
        # These remain separate by human label; investigate physical prefix
        # truncation without conflating it with the duplicate-identity defect.
        gib = 1024**3
        long_formats = [
            metadata('owned-long-v-one', height=2160, width=3840, fps=60, vbr=12000,
                     vcodec='av01.0.12M.10', acodec='none', ext='webm',
                     dynamic_range='HDR10', filesize=int(2.5*gib)),
            metadata('owned-long-v-two', height=2160, width=3840, fps=60, vbr=9000,
                     vcodec='av01.0.12M.10', acodec='none', ext='webm',
                     dynamic_range='HDR10', filesize=int(1.5*gib)),
            metadata('owned-long-a-one', abr=640, asr=96000, audio_channels=6,
                     vcodec='none', acodec='ec-3', ext='m4a', language='zh-Hans-CN',
                     format_note='Hi-Res Dolby Atmos'),
            metadata('owned-long-a-two', abr=640, asr=96000, audio_channels=6,
                     vcodec='none', acodec='ec-3', ext='m4a', language='zh-Hant-TW',
                     format_note='Hi-Res Dolby Atmos'),
        ]
        identical_formats = [
            metadata("owned-v-same-a", height=1080, width=1920, vbr=1000,
                     vcodec="avc1.640028", acodec="none", ext="mp4"),
            metadata("owned-v-same-b", height=1080, width=1920, vbr=1000,
                     vcodec="avc1.640028", acodec="none", ext="mp4"),
            metadata("owned-a-same-a", abr=128, asr=48000, vcodec="none", acodec="mp4a.40.2", ext="m4a"),
            metadata("owned-a-same-b", abr=128, asr=48000, vcodec="none", acodec="mp4a.40.2", ext="m4a"),
        ]
        extreme_formats = [
            metadata("owned-extreme-v-a", height=2160, width=3840, fps=60, vbr=12000,
                     vcodec="av01.0.12M.10", acodec="none", ext="webm",
                     dynamic_range="HDR10"+"X"*4096, filesize=2*gib),
            metadata("owned-extreme-v-b", height=2160, width=3840, fps=60, vbr=12000,
                     vcodec="av01.0.12M.10", acodec="none", ext="webm",
                     dynamic_range="HDR10"+"X"*4095+"Y", filesize=2*gib),
            metadata("owned-extreme-a-a", abr=128, asr=48000, vcodec="none", acodec="mp4a.40.2",
                     ext="m4a", language="zh-Hans-CN"+"Z"*4096),
            metadata("owned-extreme-a-b", abr=128, asr=48000, vcodec="none", acodec="mp4a.40.2",
                     ext="m4a", language="zh-Hans-CN"+"Z"*4095+"A"),
        ]
        cases = {}
        for name, source_formats in [('duplicate', duplicate_formats), ('long', long_formats),
                                     ('identical', identical_formats), ('extreme', extreme_formats)]:
            catalog = public_media_format_catalog(build_media_format_catalog(source_formats))
            owned_source = f'http://127.0.0.1:12391/owned-format-{name}'
            preview = quick.preview_from_parse_result(owned_source, {
                'success': True,
                'data': {'title': f'自造格式选项验证 {name}', 'platform': 'owned-fixture',
                         'duration': 3, 'formatCatalog': catalog},
            })
            cases[owned_source] = (name, catalog, preview)
        fixture_summary = {
            name: {
                'video': [{k: row.get(k) for k in ('id','formatId','label','videoBitrate','filesize','protocol')} for row in cat['videoOptions']],
                'audio': [{k: row.get(k) for k in ('id','formatId','label','audioBitrate','sampleRate','language','filesize')} for row in cat['audioOptions']],
                'defaultVideoId': cat['defaultVideoId'], 'defaultAudioId': cat['defaultAudioId'],
            } for name, cat, _ in cases.values()
        }

        catalogs_before = deepcopy({url: cat for url, (_name, cat, _preview) in cases.items()})
        responses = {url: {"success": True, "data": {"title": preview.title,
                     "platform": preview.platform, "duration": preview.duration_seconds,
                     "formatCatalog": deepcopy(cat)}} for url, (_name, cat, preview) in cases.items()}
        validation_calls, submissions = [], []

        app = entrypoint.engine.EngineWindow(None)
        app.geometry(args.geometry + '+5+5')
        inp = Input()
        checks, measurements, errors, injections = {}, {}, [], []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand('bgerror', lambda msg: errors.append(str(msg)))

        def check(name, value):
            checks[name] = bool(value)

        def settle(seconds=.12):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.004)

        def shot(name):
            app.update_idletasks()
            ImageGrab.grab().save(args.out/(name+'.png'))

        def descendants(w):
            for child in w.winfo_children():
                yield child
                yield from descendants(child)

        def rect(w):
            return [w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()]

        def hits(w):
            x,y,width,height = rect(w)
            return w.winfo_viewable() and w.winfo_containing(x+width//2,y+height//2) is w

        def click(w, edge=False):
            reveal(app,w)
            settle(.08)
            assert hits(w), (str(w), rect(w))
            x,y,width,height = rect(w)
            px = x+width-8 if edge else x+width//2
            py = y+height//2
            assert w.winfo_containing(px,py) is w
            inp.click(px,py)
            settle(.12)

        # The real parse and submit handlers run. Both external boundaries are
        # controlled so even a mistaken ID cannot create a real task.
        def validate(url):
            assert url in responses
            validation_calls.append(url)
            return url

        def parse_adapter(url, browser, *, cancel_event=None):
            assert url in responses and browser == "none"
            injections.append(url)
            return deepcopy(responses[url])

        def submit_adapter(payload):
            assert payload["sourceUrl"] in responses and payload["browser"] == "none"
            submissions.append(deepcopy(payload))
            return SimpleNamespace(accepted=False, code="QA_OWNED_STOP", message="合成验收，不进入真实队列")

        def wait(pred, seconds=5):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                settle(.03)
                if pred():
                    return
            raise AssertionError(("timeout", app._quick_state_var.get(), len(injections), len(submissions)))

        def reparse(url):
            old_preview = app._quick_preview
            before = len(injections)
            click(app._quick_parse_button)
            wait(lambda: len(injections) == before + 1 and not app._quick_parsing
                 and app._quick_preview is not None and app._quick_preview is not old_preview)
            assert app._quick_preview.source_url == url and app._quick_preview_panel.winfo_ismapped()

        def show_case(url):
            app._quick_url_entry.focus_force()
            reveal(app, app._quick_url_entry)
            app._quick_url_entry.delete(0,'end')
            app._quick_url_entry.insert(0,url)
            settle(.10)
            reparse(url)

        def submit_and_capture():
            before = len(submissions)
            click(app._quick_download_button)
            wait(lambda: len(submissions) == before+1 and not app._quick_submitting)
            assert "QA_OWNED_STOP" in app._quick_state_var.get()
            return submissions[-1]

        def rejects_selection(fragment):
            before = len(submissions)
            click(app._quick_download_button)
            settle(.12)
            return (len(submissions) == before and not app._quick_submitting
                    and fragment in app._quick_state_var.get()
                    and app._quick_preview is not None and app._quick_preview_panel.winfo_ismapped())

        def popup(combo):
            click(combo, edge=True)
            path = str(combo.tk.call('ttk::combobox::PopdownWindow', str(combo)))
            assert int(combo.tk.call('winfo','ismapped',path)), path
            def walk(tcl_path):
                for child in combo.tk.splitlist(combo.tk.call('winfo','children',tcl_path)):
                    yield str(child)
                    yield from walk(str(child))
            lb = next(child for child in walk(path) if combo.tk.call('winfo','class',child)=='Listbox')
            return path, lb

        def popup_click(combo, index):
            _path, lb = popup(combo)
            combo.tk.call(lb,'see',index)
            settle(.06)
            x,y,w,h = map(int, combo.tk.splitlist(combo.tk.call(lb,'bbox',index)))
            px = int(combo.tk.call('winfo','rootx',lb))+x+max(2,min(15,w-1))
            py = int(combo.tk.call('winfo','rooty',lb))+y+h//2
            assert str(combo.tk.call('winfo','containing',px,py))==lb
            inp.click(px,py)
            settle(.12)
            assert combo.current()==index, (combo.current(),index)

        def popup_keyboard(combo, index):
            previous = combo.current()
            _path, _lb = popup(combo)
            # Use genuine relative arrow navigation from the actual selected
            # row. On an unselected control Home establishes the first row.
            # Tk popdown Home can otherwise only set the active cursor.
            if previous < 0:
                inp.key('Home')
                settle(.04)
                previous = 0
            direction = 'Down' if index >= previous else 'Up'
            for _ in range(abs(index-previous)):
                inp.key(direction)
                settle(.04)
            inp.key('Return')
            settle(.12)
            assert combo.current()==index, (combo.current(),index)

        def selected_id(kind):
            # The current implementation uses display text lookups. Capture
            # that exact selected identity, not an invented interpretation
            # of the label. A future candidate can expose a canonical
            # selection resolver here, as long as it is the actual one used
            # by the production submission path.
            resolver = getattr(quick,'_selected_format_id',None)
            if callable(resolver):
                return resolver(app,kind)
            values = getattr(app,f'_quick_{kind}_display')
            selected = getattr(app,f'_quick_{kind}_var').get()
            return values.get(selected)

        def selected_payload():
            video_id, audio_id = selected_id('video'), selected_id('audio')
            payload = quick.build_quick_download_payload(
                app._quick_preview, selected_video_id=video_id,
                selected_audio_id=audio_id, browser='none',
            )
            return {'videoId': video_id, 'audioId': audio_id,
                    'videoFormatId': payload.get('videoFormatId'),
                    'audioFormatId': payload.get('audioFormatId'),
                    'selectedVideoHasAudio': payload.get('selectedVideoHasAudio'),
                    'includeAudio': payload.get('includeAudio')}

        def selected_rows(kind, use_keyboard=False):
            combo = getattr(app,f'_quick_{kind}_combo')
            result = []
            for index in range(len(combo['values'])):
                if use_keyboard:
                    popup_keyboard(combo,index)
                else:
                    popup_click(combo,index)
                calculated = selected_payload()
                receipt = submit_and_capture()
                result.append({'index':index,'selectedText':combo.get(),'payload':calculated,
                               'capturedSubmit': {k:receipt[k] for k in ('videoFormatId','audioFormatId','includeAudio','selectedVideoHasAudio')}})
            return result

        def prefix_at(font, value, width):
            n=0
            for i in range(1,len(value)+1):
                if font.measure(value[:i])>width:
                    break
                n=i
            return value[:n]

        def popup_metrics(combo, name):
            path,lb = popup(combo)
            font = tkfont.Font(master=app,font=combo.tk.call(lb,'cget','-font'))
            body_width = int(combo.tk.call('winfo','width',lb))
            rows=[]
            for i,value in enumerate(tuple(combo['values'])):
                combo.tk.call(lb,'see',i)
                settle(.035)
                x,y,w,h=map(int,combo.tk.splitlist(combo.tk.call(lb,'bbox',i)))
                usable=max(0,body_width-x-4)
                rows.append({'index':i,'value':value,'textPixels':font.measure(value),
                             'availablePixels':usable,'listboxTextBbox':[x,y,w,h],
                             'visiblePrefix':prefix_at(font,value,usable)})
            geometry=[int(combo.tk.call('winfo',k,path)) for k in ('rootx','rooty','width','height')]
            combo.tk.call(lb,'see',0)
            settle(.04)
            shot(name+'-popup')
            inp.key('Escape')
            settle(.14)
            return {'popup':geometry,'listboxWidth':body_width,'rows':rows,
                    'distinctVisiblePrefixes':len({row['visiblePrefix'] for row in rows})==len(rows)}

        def closed_metrics(combo):
            reveal(app, combo)
            settle(.08)
            font = tkfont.Font(master=app,font=combo.cget('font') or ttk.Style(app).lookup(combo.cget('style'),'font'))
            spans=[x for x in range(combo.winfo_width())
                   if 'textarea' in str(combo.identify(x, combo.winfo_height()//2)).lower()]
            available=len(spans)
            return {'text':combo.get(),'widget':rect(combo),'textPixels':font.measure(combo.get()),
                    'textAreaPixels':available,'fits':bool(available) and font.measure(combo.get())<=available,
                    'actualHit':hits(combo)}

        report = {}
        def sequence():
            nonlocal report
            try:
                settle(.30)
                duplicate_url=next(url for url,(name,*_) in cases.items() if name=='duplicate')
                long_url=next(url for url,(name,*_) in cases.items() if name=='long')
                duplicate_catalog=cases[duplicate_url][1]
                long_catalog=cases[long_url][1]
                with patch.object(entrypoint.engine, "_validated_source_url", validate), \
                        patch.object(bridge, "parse_with_bundled_ytdlp", parse_adapter), \
                        patch.object(app, "submit_bridge_job", submit_adapter):
                    show_case(duplicate_url)
                    video=app._quick_video_combo
                    audio=app._quick_audio_combo
                    duplicate={}
                    for kind,combo in [('video',video),('audio',audio)]:
                        options=duplicate_catalog[kind+'Options']
                        labels=[quick._option_label(row) for row in options]
                        check('fixture_'+kind+'_identical_display_labels_and_unique_ids',
                              len(labels)>len(set(labels)) and len({row['id'] for row in options})==len(options))
                        duplicate[kind]={'catalogIds':[row['id'] for row in options],
                                         'catalogLabels':labels,'actualValues':list(combo['values']),
                                         'visibleRowCount':len(combo['values']),
                                         'expectedRowCount':len(options)}
                        check('duplicate_'+kind+'_all_catalog_rows_reachable',len(combo['values'])==len(options))
                    duplicate['actualDefaultPayload']=selected_payload()
                    duplicate['defaultCapturedSubmit']=submit_and_capture()
                    check('default_actual_submit_exact', duplicate['defaultCapturedSubmit']['videoFormatId']=='owned-v-first'
                          and duplicate['defaultCapturedSubmit']['audioFormatId']=='owned-a-first')
                    check('actual_default_video_exact',duplicate['actualDefaultPayload']['videoId']==duplicate_catalog['defaultVideoId'])
                    check('actual_default_audio_exact',duplicate['actualDefaultPayload']['audioId']==duplicate_catalog['defaultAudioId'])
                    reveal(app,video)
                    shot('01-duplicate-default')
                    duplicate['videoPopup']=popup_metrics(video,'02-duplicate-video')
                    duplicate['audioPopup']=popup_metrics(audio,'03-duplicate-audio')
                    duplicate['mouseVideoSelections']=selected_rows('video')
                    duplicate['keyboardAudioSelections']=selected_rows('audio',use_keyboard=True)
                    for kind, key in [('video','mouseVideoSelections'),('audio','keyboardAudioSelections')]:
                        expected=[row['id'] for row in duplicate_catalog[kind+'Options']]
                        actual=[row['payload'][kind+'Id'] for row in duplicate[key]]
                        check('actual_'+kind+'_selects_each_catalog_id_in_order',actual==expected)
                        id_to_format={row['id']:row['formatId'] for row in duplicate_catalog[kind+'Options']}
                        check('actual_selected_'+kind+'_payload_id_corresponds',
                              all(id_to_format.get(row['payload'][kind+'Id'])==row['payload'][kind+'FormatId']
                                  == row['capturedSubmit'][kind+'FormatId'] for row in duplicate[key]))
                    measurements['duplicate']=duplicate

                    # Reorder an updated copy, not the original source catalog.
                    chosen = selected_payload()
                    old_displays = (video.get(),audio.get())
                    updated = deepcopy(duplicate_catalog)
                    updated["videoOptions"].reverse()
                    updated["audioOptions"].reverse()
                    updated["videoOptions"][0]["filesize"] = 5 * 1024**2
                    updated["audioOptions"][0]["filesize"] = 2 * 1024**2
                    responses[duplicate_url]["data"]["formatCatalog"] = updated
                    reparse(duplicate_url)
                    check("same_intent_refresh_preserves_both_exact_ids", selected_payload()==chosen)
                    check("same_intent_refresh_uses_new_order", video.current()==0 and audio.current()==0)
                    check("same_intent_refresh_accepts_updated_display_for_same_ids",
                          video.get()!=old_displays[0] and audio.get()!=old_displays[1])
                    shot("06-refreshed-selection")
                    current = deepcopy(updated)
                    current["videoOptions"] = [row for row in current["videoOptions"] if row["id"]!=chosen["videoId"]]
                    responses[duplicate_url]["data"]["formatCatalog"] = current
                    reparse(duplicate_url)
                    check("removed_video_requires_explicit_reselection", selected_id("video") is None
                          and video.current()==-1 and "请选择" in app._quick_state_var.get()
                          and "请选择视频格式" in app._workbench_format_summary_var.get())
                    check("removed_video_click_never_submits", rejects_selection("有效的视频格式"))
                    shot("07-removed-video-reselect")
                    popup_click(video, 0)
                    check("valid_video_reselect_clears_prompt", "解析完成" in app._quick_state_var.get()
                          and submit_and_capture()["videoFormatId"]==current["videoOptions"][0]["formatId"])
                    current = deepcopy(current)
                    current["audioOptions"] = [row for row in current["audioOptions"] if row["id"]!=chosen["audioId"]]
                    responses[duplicate_url]["data"]["formatCatalog"] = current
                    reparse(duplicate_url)
                    check("removed_audio_requires_explicit_reselection", selected_id("audio") is None
                          and audio.current()==-1 and "请选择" in app._quick_state_var.get())
                    check("removed_audio_click_never_submits_silent_video", rejects_selection("有效的音频格式"))
                    popup_keyboard(audio, 0)
                    check("valid_audio_recovers_exact_payload", submit_and_capture()["audioFormatId"]==current["audioOptions"][0]["formatId"])
                    # Simulate unexpected native text/value drift without using it
                    # as an alternate format identity.
                    app._quick_audio_var.set("不存在的显示值")
                    check("unknown_display_value_has_no_identity", selected_id("audio") is None)
                    check("unknown_display_value_never_submits", rejects_selection("有效的音频格式"))
                    popup_keyboard(audio, 1)
                    check("known_audio_restored", submit_and_capture()["audioFormatId"]==current["audioOptions"][1]["formatId"])
                    saved_values=tuple(video["values"])
                    video.configure(values=tuple(reversed(saved_values)))
                    check("unbound_value_reorder_rejected", selected_id("video") is None)
                    check("unbound_value_reorder_never_submits", rejects_selection("有效的视频格式"))
                    video.configure(values=saved_values)
                    popup_click(video,0)
                    check("catalog_metadata_not_mutated", all(cat==catalogs_before[url] for url,(_name,cat,_) in cases.items()))

                    # The entire independent-audio group may vanish after a
                    # refresh. Do not quietly submit the previous video silent.
                    no_audio = deepcopy(current)
                    no_audio["audioOptions"]=[]
                    no_audio["defaultAudioId"]=None
                    responses[duplicate_url]["data"]["formatCatalog"]=no_audio
                    reparse(duplicate_url)
                    check("entire_audio_group_loss_requires_new_video_choice",
                          selected_id("video") is None and "无独立音频" in app._workbench_format_summary_var.get()
                          and rejects_selection("有效的视频格式"))
                    popup_click(video,0)
                    check("explicit_visible_video_only_choice_supported", submit_and_capture()["includeAudio"] is False)
                    responses[duplicate_url]["data"]["formatCatalog"]=current
                    reparse(duplicate_url)
                    popup_keyboard(audio,0)
                    check("restored_audio_exact_selection",submit_and_capture()["includeAudio"] is True)
                    no_video=deepcopy(current)
                    no_video["videoOptions"]=[]
                    no_video["defaultVideoId"]=None
                    responses[duplicate_url]["data"]["formatCatalog"]=no_video
                    reparse(duplicate_url)
                    check("entire_video_group_loss_requires_new_audio_choice",
                          selected_id("audio") is None and "仅音频" in app._workbench_format_summary_var.get()
                          and rejects_selection("有效的音频格式"))
                    popup_keyboard(audio,0)
                    receipt=submit_and_capture()
                    check("explicit_visible_audio_only_choice_supported", receipt["videoFormatId"] is None
                          and receipt["audioFormatId"]==current["audioOptions"][0]["formatId"])

                    mux_url=duplicate_url+"-muxed"
                    mux_catalog=public_media_format_catalog(build_media_format_catalog([
                        metadata("owned-muxed", height=720, vbr=800, vcodec="avc1.64001f",
                                 acodec="mp4a.40.2", ext="mp4"),
                        metadata("owned-extra-audio", abr=96, vcodec="none", acodec="mp4a.40.2", ext="m4a"),
                    ]))
                    responses[mux_url]={"success":True,"data":{"title":"自造合并流选项",
                                        "platform":"owned-fixture","formatCatalog":deepcopy(mux_catalog)}}
                    show_case(mux_url)
                    check("muxed_ignores_visible_independent_audio", str(audio.cget("state"))=="disabled"
                          and selected_payload()["selectedVideoHasAudio"])
                    mux_with_audio=deepcopy(mux_catalog)
                    mux_catalog["audioOptions"]=[]
                    mux_catalog["defaultAudioId"]=None
                    responses[mux_url]["data"]["formatCatalog"]=mux_catalog
                    reparse(mux_url)
                    receipt=submit_and_capture()
                    check("muxed_preserved_when_independent_group_disappears", selected_id("video")=="video:owned-muxed"
                          and receipt["includeAudio"] and receipt["audioFormatId"] is None)
                    responses[mux_url]["data"]["formatCatalog"]=mux_with_audio
                    reparse(mux_url)
                    receipt=submit_and_capture()
                    check("muxed_preserved_when_independent_group_reappears_without_auto_audio",
                          selected_id("video")=="video:owned-muxed" and selected_id("audio") is None
                          and str(audio.cget("state"))=="disabled"
                          and receipt["includeAudio"] and receipt["audioFormatId"] is None)

                    show_case(long_url)
                    long={}
                    for kind,combo in [('video',video),('audio',audio)]:
                        actual_values=list(combo['values'])
                        check('long_'+kind+'_all_catalog_rows_reachable',len(actual_values)==len(long_catalog[kind+'Options']))
                        long[kind]={'catalogLabels':[quick._option_label(row) for row in long_catalog[kind+'Options']],
                                    'actualValues':actual_values,
                                    'closed':closed_metrics(combo),
                                    'dropdown':popup_metrics(combo,'04-long-'+kind)}
                        check('long_'+kind+'_dropdown_visible_choices_distinguishable',
                              long[kind]['dropdown']['distinctVisiblePrefixes'])
                        check('long_'+kind+'_closed_control_physically_hit',long[kind]['closed']['actualHit'])
                    long['actualDefaultPayload']=selected_payload()
                    check('long_defaults_exact',long['actualDefaultPayload']['videoId']==long_catalog['defaultVideoId'] and long['actualDefaultPayload']['audioId']==long_catalog['defaultAudioId'])
                    long['summary']=app._workbench_format_summary_var.get()
                    check('long_current_summary_retains_selected_labels',
                          video.get() in long['summary'] and audio.get() in long['summary'])
                    summary_widget=next(w for w in descendants(app._quick_preview_panel)
                                        if isinstance(w,tk.Label) and str(w.cget('textvariable'))==str(app._workbench_format_summary_var))
                    reveal(app,summary_widget)
                    settle(.10)
                    shot('05-long-selected-summary')
                    measurements['long']=long

                    extreme_url=next(url for url,(name,*_) in cases.items() if name=="extreme")
                    extreme_catalog=cases[extreme_url][1]
                    show_case(extreme_url)
                    extreme={}
                    for kind,combo in (("video",video),("audio",audio)):
                        raw=extreme_catalog[kind+"Options"]
                        metrics=popup_metrics(combo,"10-extreme-"+kind)
                        extreme[kind]={"displayLengths":[len(v) for v in combo["values"]],
                                       "rawLengths":[len(row["label"]) for row in raw],
                                       "popup":metrics}
                        check("extreme_"+kind+"_bounded_distinct_and_exact_ids",
                              all(len(row["label"])>4000 for row in raw)
                              and len(combo["values"])==2 and all(len(v)<=260 and "…" in v for v in combo["values"])
                              and all("ID "+row["formatId"] in value for row,value in zip(raw,combo["values"]))
                              and metrics["distinctVisiblePrefixes"])
                        popup_click(combo,1)
                        check("extreme_"+kind+"_payload_keeps_exact_id",
                              submit_and_capture()[kind+"FormatId"]==raw[1]["formatId"])
                    summary_widget=next(w for w in descendants(app._quick_preview_panel)
                                    if isinstance(w,tk.Label) and str(w.cget("textvariable"))==str(app._workbench_format_summary_var))
                    reveal(app,summary_widget)
                    settle(.1)
                    shot("11-extreme-summary")
                    extreme["summary"]={"height":summary_widget.winfo_height(),
                                        "length":len(app._workbench_format_summary_var.get())}
                    check("extreme_summary_bounded_and_full_ids_available",
                          extreme["summary"]["height"]<app.winfo_screenheight() and extreme["summary"]["length"]<=560
                          and "ID owned-extreme-v-b" in app._workbench_format_summary_var.get()
                          and "ID owned-extreme-a-b" in app._workbench_format_summary_var.get())
                    reveal(app,app._quick_download_button)
                    settle(.1)
                    shot("12-extreme-cta")
                    check("extreme_cta_remains_physically_reachable",hits(app._quick_download_button))
                    check("extreme_original_metadata_unchanged",extreme_catalog==catalogs_before[extreme_url]
                          and app._quick_preview.video_options[0]["label"]==extreme_catalog["videoOptions"][0]["label"]
                          and app._quick_preview.audio_options[0]["label"]==extreme_catalog["audioOptions"][0]["label"])
                    measurements["extreme"]=extreme

                    identical_url=next(url for url,(name,*_) in cases.items() if name=="identical")
                    identical_catalog=cases[identical_url][1]
                    show_case(identical_url)
                    for kind, combo in (("video",video),("audio",audio)):
                        rows=identical_catalog[kind+"Options"]
                        check("metadata_indistinguishable_"+kind+"_all_rows",
                              len(combo["values"])==2 and len(set(combo["values"]))==2
                              and all("ID "+row["formatId"] in label for row,label in zip(rows,combo["values"])))
                        metrics=popup_metrics(combo,"08-identical-"+kind)
                        check("metadata_indistinguishable_"+kind+"_visible_prefix",metrics["distinctVisiblePrefixes"])
                        popup_click(combo,1)
                        check("metadata_indistinguishable_"+kind+"_exact_identity",selected_id(kind)==rows[1]["id"]
                              and submit_and_capture()[kind+"FormatId"]==rows[1]["formatId"])
                        check("metadata_indistinguishable_"+kind+"_summary_id",
                              "ID "+rows[1]["formatId"] in app._workbench_format_summary_var.get())

                    # Missing or invalid default recommendation is explicit, not
                    # a hidden first-row fallback. A new source must not inherit a
                    # matching-looking ID from the preceding intent.
                    fresh_url=identical_url+"-fresh"
                    fresh=deepcopy(responses[identical_url])
                    fresh["data"]["formatCatalog"]["defaultVideoId"]="video:not-present"
                    fresh["data"]["formatCatalog"].pop("defaultAudioId",None)
                    responses[fresh_url]=fresh
                    show_case(fresh_url)
                    check("missing_unknown_defaults_explicitly_unselected",selected_id("video") is None
                          and selected_id("audio") is None and video.current()==audio.current()==-1
                          and "请选择" in app._quick_state_var.get())
                    check("missing_default_click_rejects",rejects_selection("有效的视频格式"))
                    popup_click(video,0)
                    check("missing_audio_default_still_rejects",rejects_selection("有效的音频格式"))
                    popup_keyboard(audio,0)
                    check("explicit_two_format_selection_recovers",submit_and_capture()["videoFormatId"]==identical_catalog["videoOptions"][0]["formatId"])
                    shot("09-default-reselection")
                    conflict_url=fresh_url+"-conflict"
                    conflict=deepcopy(fresh)
                    first=conflict["data"]["formatCatalog"]["videoOptions"][0]
                    conflict["data"]["formatCatalog"]["videoOptions"].append({**first,"streamType":"muxed"})
                    responses[conflict_url]=conflict
                    app._quick_url_var.set(conflict_url)
                    before=len(submissions)
                    click(app._quick_parse_button)
                    wait(lambda:not app._quick_parsing and "冲突的格式标识" in app._quick_state_var.get())
                    check("conflicting_public_ids_refuse_preview_and_submission",
                          app._quick_preview is None and not app._quick_preview_panel.winfo_ismapped()
                          and str(app._quick_download_button.cget("state"))=="disabled" and len(submissions)==before)
                    # A selected stream can disappear in two successive
                    # refreshes. The second refresh must not convert an
                    # unresolved choice to silent video or audio-only.
                    video = app._quick_video_combo
                    audio = app._quick_audio_combo
                    staged = {}
                    def refused_or_recorded(name, fragment):
                        before = len(submissions)
                        selected = {"video":selected_id("video"), "audio":selected_id("audio")}
                        ready_text = app._quick_state_var.get()
                        click(app._quick_download_button)
                        wait(lambda:not app._quick_submitting)
                        receipts = [
                            {k:item.get(k) for k in ("videoFormatId","audioFormatId","includeAudio","selectedVideoHasAudio")}
                            for item in submissions[before:]
                        ]
                        staged[name]={"selectedBeforeClick":selected,"statusBeforeClick":ready_text,
                                      "statusAfterClick":app._quick_state_var.get(),"controlledReceipts":receipts}
                        check(name+"_requires_reselection_before_submit",
                              not receipts and fragment in app._quick_state_var.get()
                              and app._quick_preview is not None and not app.running)

                    for lost_kind, survivor_kind in (("video","audio"),("audio","video")):
                        url=duplicate_url+"-staged-"+lost_kind
                        cat=deepcopy(duplicate_catalog)
                        responses[url]={"success":True,"data":{"title":"自造连续刷新 "+lost_kind,
                                        "platform":"owned-fixture","formatCatalog":deepcopy(cat)}}
                        show_case(url)
                        lost=selected_id(lost_kind)
                        survivor=selected_id(survivor_kind)
                        # Real parser sees the old selected ID vanish, but a
                        # different format of the same kind is still present.
                        partial=deepcopy(cat)
                        partial[lost_kind+"Options"]=[row for row in partial[lost_kind+"Options"] if row["id"]!=lost]
                        responses[url]["data"]["formatCatalog"]=partial
                        reparse(url)
                        check("staged_"+lost_kind+"_first_loss_preserves_unresolved_selection",
                              bool(partial[lost_kind+"Options"]) and selected_id(lost_kind) is None
                              and selected_id(survivor_kind)==survivor)
                        refused_or_recorded("staged_"+lost_kind+"_first_loss",
                                           "有效的视频格式" if lost_kind=="video" else "有效的音频格式")
                        # Without reselecting, the whole unresolved group now
                        # vanishes. The remaining format is not automatically
                        # authorized as a different single-stream task.
                        empty=deepcopy(partial)
                        empty[lost_kind+"Options"]=[]
                        empty["default"+lost_kind.title()+"Id"]=None
                        responses[url]["data"]["formatCatalog"]=empty
                        reparse(url)
                        check("staged_"+lost_kind+"_entire_group_loss_clears_survivor",
                              selected_id(survivor_kind) is None and "请选择" in app._quick_state_var.get())
                        refused_or_recorded("staged_"+lost_kind+"_entire_group_loss",
                                           "有效的音频格式" if lost_kind=="video" else "有效的视频格式")
                        shot("14-staged-"+lost_kind+"-unresolved")
                        # One more same-intent refresh without selecting
                        # anything must not reinstate that cleared choice.
                        reparse(url)
                        check("staged_"+lost_kind+"_third_refresh_retains_reselection",
                              selected_id(survivor_kind) is None)
                        refused_or_recorded("staged_"+lost_kind+"_third_refresh",
                                           "有效的音频格式" if lost_kind=="video" else "有效的视频格式")
                        combo=audio if survivor_kind=="audio" else video
                        popup_keyboard(combo,0)
                        receipt=submit_and_capture()
                        check("staged_"+lost_kind+"_explicit_single_stream_choice_exact",
                              receipt[survivor_kind+"FormatId"]==empty[survivor_kind+"Options"][0]["formatId"]
                              and receipt[lost_kind+"FormatId"] is None
                              and receipt["includeAudio"]==(survivor_kind=="audio"))
                        # A genuinely new group after the prior directory had
                        # none cannot acquire a selection merely because the
                        # new catalog now includes a valid recommendation.
                        restored=deepcopy(cat)
                        responses[url]["data"]["formatCatalog"]=restored
                        selected_survivor=selected_id(survivor_kind)
                        reparse(url)
                        check("staged_"+lost_kind+"_restored_group_needs_own_choice",
                              selected_id(lost_kind) is None and selected_id(survivor_kind)==selected_survivor
                              and "请选择" in app._quick_state_var.get())
                        refused_or_recorded("staged_"+lost_kind+"_restored_group",
                                           "有效的视频格式" if lost_kind=="video" else "有效的音频格式")
                        reparse(url)
                        check("staged_"+lost_kind+"_restored_group_no_automatic_reselection",
                              selected_id(lost_kind) is None)
                        refused_or_recorded("staged_"+lost_kind+"_restored_group_refresh",
                                           "有效的视频格式" if lost_kind=="video" else "有效的音频格式")
                        shot("16-restored-"+lost_kind+"-unresolved")
                        combo=video if lost_kind=="video" else audio
                        popup_keyboard(combo,0)
                        receipt=submit_and_capture()
                        check("staged_"+lost_kind+"_restored_group_explicit_choice_exact",
                              receipt[lost_kind+"FormatId"]==restored[lost_kind+"Options"][0]["formatId"]
                              and receipt[survivor_kind+"FormatId"]==selected_survivor.split(":",1)[1])

                    # A format's stable ID does not mean its stream semantics
                    # are unchanged. A previously muxed choice is not consent
                    # to silently omit the audio if that very ID becomes
                    # video-only. The converse also needs a visible choice.
                    switch_url=duplicate_url+"-same-id-stream-change"
                    def switch_catalog(muxed):
                        return public_media_format_catalog(build_media_format_catalog([
                            metadata("owned-switch",height=720,width=1280,vbr=800,vcodec="avc1.64001f",
                                     acodec="mp4a.40.2" if muxed else "none",ext="mp4"),
                        ]))
                    old_mux=switch_catalog(True)
                    responses[switch_url]={"success":True,"data":{"title":"自造同ID音轨语义变更",
                                           "platform":"owned-fixture","formatCatalog":old_mux}}
                    show_case(switch_url)
                    check("same_id_initial_muxed_exact",selected_id("video")=="video:owned-switch"
                          and selected_payload()["selectedVideoHasAudio"] and selected_payload()["includeAudio"])
                    for new_muxed in (False,True):
                        label="muxed_to_video_only" if not new_muxed else "video_only_to_muxed"
                        new_cat=switch_catalog(new_muxed)
                        responses[switch_url]["data"]["formatCatalog"]=new_cat
                        reparse(switch_url)
                        check("same_id_"+label+"_requires_explicit_video_choice",
                              selected_id("video") is None and "请选择" in app._quick_state_var.get())
                        refused_or_recorded("same_id_"+label,"有效的视频格式")
                        shot("15-same-id-"+label+"-unresolved")
                        popup_click(video,0)
                        receipt=submit_and_capture()
                        check("same_id_"+label+"_explicit_choice_exact",
                              receipt["videoFormatId"]=="owned-switch" and receipt["audioFormatId"] is None
                              and receipt["selectedVideoHasAudio"]==new_muxed and receipt["includeAudio"]==new_muxed)
                    measurements["sequentialRefreshBoundaries"]=staged

                check('only_owned_boundaries_and_no_actual_worker',
                      injections==validation_calls and all(call in responses for call in injections)
                      and all(receipt["sourceUrl"] in responses for receipt in submissions)
                      and not app.running and not app._galaxy_worker_in_flight)
                check('zero_callback_errors',not errors)
            except Exception as exc:
                checks['test_exception']=False
                measurements['exception']=repr(exc)
                shot('test-exception')
            finally:
                report={'sourceCommit':source_commit,'physicalScreen':[app.winfo_screenwidth(),app.winfo_screenheight()],
                        'geometry':args.geometry,'scale':args.scale,'theme':args.theme,
                        'fixtureCatalog':fixture_summary,'checks':checks,'measurements':measurements,
                        'injections':injections,'submissions':submissions,'errors':errors,
                        'passed':bool(checks) and all(checks.values()) and not errors}
                (args.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print(json.dumps({'checks':checks,'errors':errors,'passed':report['passed']},ensure_ascii=False))
                app.after(10, app.quit)
        try:
            app.after(150, sequence)
            app.mainloop()
        finally:
            inp.close()
            app.destroy()
    return 0 if report['passed'] else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path)
    parser.add_argument('--source-commit')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--theme',choices=('dark','light'),required=True)
    parser.add_argument('--scale',type=float,required=True)
    parser.add_argument('--geometry',required=True)
    raise SystemExit(run(parser.parse_args()))
