from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENGINE = ROOT / "local-engine"
if str(LOCAL_ENGINE) not in sys.path:
    sys.path.insert(0, str(LOCAL_ENGINE))

from desktop_hooks import registered_after_build_ui_hooks
from desktop_reader import (
    _annotation_summary,
    _normalize_settings,
    _settings_capabilities,
    _settings_payload,
    install_desktop_reader,
    run_desktop_reader_self_test,
)


class FakeWindow:
    pass


class FakeEngine:
    EngineWindow = FakeWindow


def test_settings_helpers() -> None:
    epub = _settings_capabilities("epub")
    assert epub == {
        "font": True,
        "width": True,
        "theme": True,
        "focus": True,
        "readingMode": False,
        "mangaDirection": False,
    }
    cbz = _settings_capabilities("cbz")
    assert cbz["readingMode"] and cbz["mangaDirection"]
    assert not cbz["font"] and not cbz["width"] and not cbz["theme"]
    pdf = _settings_capabilities("pdf")
    assert pdf["focus"] and not pdf["font"] and not pdf["readingMode"]

    normalized = _normalize_settings(
        {
            "format": "cbz",
            "settings": {
                "fontSize": 5,
                "contentWidth": 9999,
                "theme": "bad",
                "focusMode": True,
                "readingMode": "double",
                "mangaDirection": "rtl",
            },
        }
    )
    assert normalized == {
        "fontSize": 10,
        "contentWidth": 1800,
        "theme": "system",
        "focusMode": True,
        "readingMode": "double",
        "mangaDirection": "rtl",
    }

    payload = _settings_payload(
        font_size="72",
        content_width="320",
        theme="sepia",
        focus_mode=True,
        reading_mode="fit-width",
        manga_direction="rtl",
    )
    assert payload["fontSize"] == 72
    assert payload["contentWidth"] == 320
    assert payload["theme"] == "sepia"
    assert payload["focusMode"] is True
    assert payload["readingMode"] == "fit-width"
    assert payload["mangaDirection"] == "rtl"


def test_annotation_helpers_and_wiring() -> None:
    assert _annotation_summary(
        {"kind": "highlight", "locator": "chapter:2", "selectedText": "Important sentence", "note": "Memo"}
    ) == "highlight · chapter:2 · Important sentence"
    long_summary = _annotation_summary({"kind": "note", "locator": "page:1", "note": "x" * 120})
    assert long_summary.endswith("…")
    source = (LOCAL_ENGINE / "desktop_reader.py").read_text(encoding="utf-8")
    for call in (
        "update_reader_settings(engine_module, book[\"id\"], bounded)",
        "add_annotation(",
        "list_annotations(engine_module, book[\"id\"], limit=2000)",
        "delete_annotation(engine_module, item[\"id\"])",
    ):
        assert call in source
    # The former contract required PDF on_change=refresh_detail (which
    # captured no book identity and could update the wrong selected form).
    # Keep the viewer wiring gate, strengthen it for all three visual readers:
    # each actual call must default-bind book["id"] and forward that ID to
    # the single persisted-receipt synchronizer.
    parsed = ast.parse(source)
    for viewer in ("show_pdf_reader", "show_epub_reader", "show_cbz_reader"):
        calls = [n for n in ast.walk(parsed) if isinstance(n, ast.Call) and
                 isinstance(n.func, ast.Name) and n.func.id == viewer]
        assert len(calls) == 1, viewer
        callback = next(k.value for k in calls[0].keywords if k.arg == "on_change")
        assert isinstance(callback, ast.Lambda), viewer
        assert len(callback.args.args) == len(callback.args.defaults) == 1, viewer
        identity = callback.args.args[0].arg
        captured = callback.args.defaults[0]
        assert isinstance(captured, ast.Subscript) and isinstance(captured.value, ast.Name) and captured.value.id == "book", viewer
        assert isinstance(captured.slice, ast.Constant) and captured.slice.value == "id", viewer
        call = callback.body
        assert isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "sync_book", viewer
        assert len(call.args) == 1 and isinstance(call.args[0], ast.Name) and call.args[0].id == identity, viewer
    for action in ("save_progress", "bookmark", "save_settings", "add_reader_annotation", "remove_reader_annotation"):
        function = next(n for n in ast.walk(parsed) if isinstance(n, ast.FunctionDef) and n.name == action)
        first = function.body[0]
        assert isinstance(first, ast.Assign) and isinstance(first.value, ast.Call) and isinstance(first.value.func, ast.Name) and first.value.func.id == "active_book_for_write", action
    for label in (
        "阅读设置",
        "标注与笔记",
        "Focus Mode",
        "阅读模式",
        "漫画方向",
        "打开 PDF 阅读器",
        "Zoom、页码、全文搜索、书签、高亮、笔记",
    ):
        assert label in source


def run_test() -> None:
    install_desktop_reader(FakeEngine)
    assert getattr(FakeWindow, "_galaxy_desktop_reader_installed", False)
    assert registered_after_build_ui_hooks(FakeWindow).count("desktop-reader") == 1
    install_desktop_reader(FakeEngine)
    assert registered_after_build_ui_hooks(FakeWindow).count("desktop-reader") == 1
    test_settings_helpers()
    test_annotation_helpers_and_wiring()
    run_desktop_reader_self_test()


if __name__ == "__main__":
    run_test()
    print("Desktop Reader self-test passed")
