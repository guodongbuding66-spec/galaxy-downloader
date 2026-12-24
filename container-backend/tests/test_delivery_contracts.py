"""Offline transfer, cancellation and metadata contracts. No provider traffic."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import main as core


@pytest.mark.parametrize("port", ["notaport", "99999"])
def test_malformed_source_port_rejected_as_client_error(port):
    with pytest.raises(HTTPException) as exc:
        core.validate_public_source_url(f"https://example.com:{port}/clip")
    assert exc.value.status_code == 400


def test_single_top_level_progressive_format_has_download_actions():
    result = core.normalize_parse_result({
        "title": "Synthetic clip", "url": "https://media.example/asset.mp4",
        "format_id": "direct", "vcodec": "h264", "acodec": "aac", "height": 480,
    }, "https://media.example/fixture", "https://galaxy.example")
    assert result["kind"] == "video"
    assert result["videoAudioMode"] == "muxed"
    assert result["downloadVideoUrl"] and result["downloadAudioUrl"]
    assert [opt["quality"] for opt in result["qualityOptions"]] == ["best", "480"]


@pytest.mark.parametrize(("byte_range", "status", "data"), [
    (None, 200, b"12345"), ("bytes=1-2", 206, b"23"),
    ("bytes=10-12", 416, None), ("invalid", 400, None),
])
def test_temp_and_slot_returned_for_all_file_responses(monkeypatch, byte_range, status, data):
    monkeypatch.setattr(core, "validate_public_source_url", lambda value: value)
    directories = []
    def produce(_url, _media_type, _quality, _id, output):
        directories.append(output)
        file = output / "media.mp4"
        file.write_bytes(b"12345")
        return file

    monkeypatch.setattr(core, "download_with_ytdlp", produce)
    slots = asyncio.BoundedSemaphore(1)
    monkeypatch.setattr(core, "download_slots", slots)
    with TestClient(core.app) as client:
        response = client.get("/api/download", params={"url": "https://media.example/synthetic"},
                              headers={"Range": byte_range} if byte_range else {})
        assert response.status_code == status
        if data is not None:
            assert response.content == data
        assert directories and not directories[0].exists()
        assert not slots.locked()


def test_download_cleanup_runs_on_asgi_send_failure(monkeypatch):
    monkeypatch.setattr(core, "validate_public_source_url", lambda value: value)
    slots = asyncio.BoundedSemaphore(1)
    monkeypatch.setattr(core, "download_slots", slots)
    directories = []

    def produce(_url, _media_type, _quality, _id, output):
        directories.append(output)
        file = output / "media.mp4"
        file.write_bytes(b"123")
        return file

    monkeypatch.setattr(core, "download_with_ytdlp", produce)

    async def test():
        response = await core.download_media(
            SimpleNamespace(method="GET"), "https://media.example/fixture",
            "video", "best", None, "disconnect-test",
        )
        assert slots.locked() and directories[0].exists()

        async def broken(_msg):
            raise OSError("synthetic receiver disconnected")

        async def receive():
            return {"type": "http.disconnect"}

        with pytest.raises(OSError, match="synthetic receiver disconnected"):
            await response({"type": "http", "method": "GET", "headers": []}, receive, broken)
        assert not slots.locked()
        assert not directories[0].exists()

    asyncio.run(test())


@pytest.mark.parametrize("operation", ["download", "parse", "preview"])
def test_cancelled_preparation_keeps_producer_resources_until_worker_stops(monkeypatch, operation):
    from threading import Event
    from app import playback

    started, finish = Event(), Event()
    directories = []

    def producer(*args):
        if operation == "download":
            directories.append(args[-1])
        started.set()
        assert finish.wait(5), "test did not signal worker"
        if directories:
            file = directories[0] / "media.mp4"
            file.write_bytes(b"fixture")
            return file
        return {}

    slots = asyncio.BoundedSemaphore(1)
    monkeypatch.setattr(core, "validate_public_source_url", lambda value: value)
    monkeypatch.setattr(core, "parse_with_ytdlp", producer)
    monkeypatch.setattr(core, "download_with_ytdlp", producer)
    monkeypatch.setattr(core, "download_slots", slots)
    monkeypatch.setattr(core, "parse_slots", slots)

    async def check():
        request = SimpleNamespace(method="GET")
        source = "https://media.example/synthetic"
        if operation == "download":
            task = asyncio.create_task(core.download_media(request, source, "video", "best", None, "cancel"))
        elif operation == "parse":
            task = asyncio.create_task(core.parse_media(request, source, "cancel"))
        else:
            task = asyncio.create_task(playback._resolve_preview(source, "video"))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            for _ in range(2):
                task.cancel()
                await asyncio.sleep(0)
                assert slots.locked()
                assert all(d.exists() for d in directories)
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert not slots.locked()
        assert all(not d.exists() for d in directories)
    asyncio.run(check())
