from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENGINE = ROOT / "local-engine"
if str(LOCAL_ENGINE) not in sys.path:
    sys.path.insert(0, str(LOCAL_ENGINE))

from reader_workspace import (  # noqa: E402
    ReaderWorkspaceError, get_book, import_book, list_books,
    run_reader_workspace_self_test, update_reading_position,
)
from runtime_storage import run_runtime_storage_self_test  # noqa: E402


def test_exact_public_book_lookup():
    # Equal titles are not identities. A viewer receipt for one imported
    # self-authored book must never resolve the other or expose local paths.
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        one, two = root / "one", root / "two"
        one.mkdir(); two.mkdir()
        a, b = one / "same.txt", two / "same.txt"
        a.write_text("Owned entry A", encoding="utf8")
        b.write_text("Owned entry B", encoding="utf8")
        class Engine:
            app_dir = staticmethod(lambda: root)
            state_dir = staticmethod(lambda: root / "state")
            data_dir = staticmethod(lambda: root / "data")
        # Match normal engine accessors: create the owned workspace roots.
        (root / "state").mkdir(); (root / "data").mkdir()
        left, right = import_book(Engine, a), import_book(Engine, b)
        assert left["id"] != right["id"] and left["title"] == right["title"]
        update_reading_position(Engine, left["id"], 71.5, "owned-left")
        current = get_book(Engine, left["id"])
        assert current is not None and current["progressPercent"] == 71.5 and current["locator"] == "owned-left"
        assert get_book(Engine, right["id"])["progressPercent"] == 0
        assert current == next(x for x in list_books(Engine) if x["id"] == left["id"])
        assert set(current) == {"id", "title", "format", "sourceName", "sizeBytes", "progressPercent", "locator", "settings"}
        assert get_book(Engine, "0" * 32) is None
        try:
            get_book(Engine, "' OR 1=1 --")
        except ReaderWorkspaceError:
            pass
        else:
            raise AssertionError("invalid book identity accepted")


if __name__ == "__main__":
    run_reader_workspace_self_test()
    test_exact_public_book_lookup()
    run_runtime_storage_self_test()
    print("Reader workspace and runtime migration self-tests passed")
