"""Fresh, isolated runtime paths for native UI fixtures.

A GALAXY_HOME by itself does not select installed mode. Mark a brand-new test
root as initialized so runtime migration cannot read an existing portable
application's state from beside its source files. The marker is never created
inside a pre-existing root.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

# CI invokes tests directly, without an inherited application PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))

from runtime_storage import KNOWN_STATE_FILES, STATE_IMPORT_LEDGER, STATE_IMPORT_LEDGER_VERSION


def isolated_runtime(root: Path) -> dict[str, str]:
    root.mkdir(parents=True,exist_ok=False)
    state = root / "state"
    state.mkdir()
    (state / STATE_IMPORT_LEDGER).write_text(json.dumps({
        "version":STATE_IMPORT_LEDGER_VERSION,
        "files":list(KNOWN_STATE_FILES),
    }),encoding="utf-8")
    return {"GALAXY_HOME":str(root),"GALAXY_PORTABLE":"0"}
