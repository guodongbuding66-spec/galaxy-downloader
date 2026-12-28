from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))

from image_archive_policy import build_image_archive_metadata, install_image_archive_policy  # noqa: E402


payload = {
    "images": ["https://example.com/1.jpg", "https://example.com/2.png"],
    "title": "demo",
    "author": "Owned fixture author",
    "publishedAt": "2026-09-01",
    "sourceUrl": "https://example.com/post",
    "platform": "example",
    "archiveFormat": "cbz",
}
metadata = build_image_archive_metadata(payload, ["demo-1.jpg", "demo-2.png"])
assert metadata["author"] == "Owned fixture author"
assert metadata["sourceUrl"] == "https://example.com/post"
assert metadata["archiveFormat"] == "cbz"
assert metadata["images"] == [
    {"originalImageUrl": "https://example.com/1.jpg", "localFile": "demo-1.jpg"},
    {"originalImageUrl": "https://example.com/2.png", "localFile": "demo-2.png"},
]
# The actual image worker builds the complete archive inside its private
# workspace. The installer must no longer wrap a completed output with an
# unsafe public append or CBZ replace operation. The real image output
# safety gate checks actual ZIP/CBZ bytes and metadata before publication.
def run_image_job(payload):
    return payload

module = SimpleNamespace(_run_image_job=run_image_job)
install_image_archive_policy(module)
assert module._run_image_job is run_image_job
assert module._galaxy_image_archive_policy_installed is True
install_image_archive_policy(module)
assert module._run_image_job is run_image_job
print("local image archive policy tests OK")
