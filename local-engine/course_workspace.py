from __future__ import annotations

import base64
import hashlib
import html
import math
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import uuid
from contextlib import closing, suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from media_library import _media_type, list_media_items, resolve_media_item_path
from runtime_storage import state_dir as runtime_state_dir
from url_policy import validated_public_http_url

DATABASE_FILENAME = "learning.sqlite3"
SCHEMA_VERSION = 1
MAX_COURSES = 2_000
MAX_ITEMS_PER_COURSE = 10_000
MAX_NOTE_CHARS = 20_000
MAX_NOTES_PER_ITEM = 5_000
MAX_PROGRESS_SECONDS = 30 * 24 * 3600
BROWSERS = frozenset({"none", "edge", "chrome", "firefox", "brave"})
_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class CourseWorkspaceError(RuntimeError):
    pass


def course_database_path(engine_module) -> Path:
    root = runtime_state_dir(engine_module)
    root.mkdir(parents=True, exist_ok=True)
    return root / DATABASE_FILENAME


def _connect(engine_module) -> sqlite3.Connection:
    connection = sqlite3.connect(course_database_path(engine_module), timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA journal_mode=DELETE")
    connection.execute("PRAGMA synchronous=FULL")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS learning_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS courses (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            source_url TEXT NOT NULL DEFAULT '',
            provider TEXT NOT NULL DEFAULT 'generic',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS course_items (
            id TEXT PRIMARY KEY,
            course_id TEXT NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            progress_seconds REAL NOT NULL DEFAULT 0,
            completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(course_id, media_id)
        );
        CREATE TABLE IF NOT EXISTS course_notes (
            id TEXT PRIMARY KEY,
            course_item_id TEXT NOT NULL REFERENCES course_items(id) ON DELETE CASCADE,
            timestamp_seconds REAL NOT NULL DEFAULT 0,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_course_items_course
            ON course_items(course_id, position);
        CREATE INDEX IF NOT EXISTS idx_course_notes_item
            ON course_notes(course_item_id, timestamp_seconds, created_at);
        """
    )
    row = connection.execute("SELECT value FROM learning_meta WHERE key='schema_version'").fetchone()
    if row is None:
        connection.execute(
            "INSERT INTO learning_meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
    else:
        try:
            version = int(row["value"])
        except (TypeError, ValueError) as exc:
            raise CourseWorkspaceError("Learning database schema version is invalid") from exc
        if version != SCHEMA_VERSION:
            raise CourseWorkspaceError(f"Unsupported learning database schema version: {version}")
    connection.commit()
    return connection


def _clean_id(value: object, label: str = "ID") -> str:
    clean = str(value or "").strip().lower()
    if not _ID_RE.fullmatch(clean):
        raise CourseWorkspaceError(f"{label} 无效")
    return clean


def _clean_text(value: object, limit: int) -> str:
    return " ".join(str(value or "").split()).strip()[:limit]


def _persisted_public_url(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    validated = validated_public_http_url(raw)
    parsed = urlsplit(validated)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def _bounded_seconds(value: object) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(parsed):
        return 0.0
    return round(max(0.0, min(parsed, MAX_PROGRESS_SECONDS)), 3)


def create_course(
    engine_module,
    name: object,
    source_url: object = "",
    *,
    provider: object = "generic",
) -> dict[str, Any]:
    clean_name = _clean_text(name, 160)
    if not clean_name:
        raise CourseWorkspaceError("课程名称不能为空")
    clean_provider = _clean_text(provider, 40).lower() or "generic"
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", clean_provider):
        raise CourseWorkspaceError("课程 Provider 无效")
    clean_url = _persisted_public_url(source_url)
    course_id = uuid.uuid4().hex
    with closing(_connect(engine_module)) as connection:
        count = int(connection.execute("SELECT COUNT(*) FROM courses").fetchone()[0])
        if count >= MAX_COURSES:
            raise CourseWorkspaceError("课程数量超过安全上限")
        connection.execute(
            "INSERT INTO courses(id, name, source_url, provider) VALUES(?, ?, ?, ?)",
            (course_id, clean_name, clean_url, clean_provider),
        )
        connection.commit()
    return {"id": course_id, "name": clean_name, "sourceUrl": clean_url, "provider": clean_provider}


def rename_course(engine_module, course_id: object, name: object) -> None:
    clean_id = _clean_id(course_id, "课程 ID")
    clean_name = _clean_text(name, 160)
    if not clean_name:
        raise CourseWorkspaceError("课程名称不能为空")
    with closing(_connect(engine_module)) as connection:
        cursor = connection.execute(
            "UPDATE courses SET name=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (clean_name, clean_id),
        )
        if cursor.rowcount != 1:
            raise CourseWorkspaceError("课程不存在")
        connection.commit()


def delete_course(engine_module, course_id: object) -> bool:
    clean_id = _clean_id(course_id, "课程 ID")
    with closing(_connect(engine_module)) as connection:
        cursor = connection.execute("DELETE FROM courses WHERE id=?", (clean_id,))
        connection.commit()
        return cursor.rowcount == 1


def list_courses(engine_module, *, limit: int = 500) -> list[dict[str, Any]]:
    safe_limit = max(1, min(int(limit), MAX_COURSES))
    with closing(_connect(engine_module)) as connection:
        rows = connection.execute(
            """
            SELECT c.*, COUNT(ci.id) AS item_count,
                   COALESCE(SUM(ci.completed), 0) AS completed_count,
                   COALESCE(MAX(ci.progress_seconds), 0) AS last_progress
            FROM courses c
            LEFT JOIN course_items ci ON ci.course_id=c.id
            GROUP BY c.id
            ORDER BY c.updated_at DESC, c.created_at DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "sourceUrl": row["source_url"],
            "provider": row["provider"],
            "itemCount": int(row["item_count"] or 0),
            "completedCount": int(row["completed_count"] or 0),
            "lastProgressSeconds": float(row["last_progress"] or 0),
        }
        for row in rows
    ]


def add_media_to_course(engine_module, course_id: object, media_id: object) -> str:
    course = _clean_id(course_id, "课程 ID")
    media = _clean_id(media_id, "媒体 ID")
    if resolve_media_item_path(engine_module, media) is None:
        raise CourseWorkspaceError("媒体不存在或已离开 Galaxy 下载目录")
    with closing(_connect(engine_module)) as connection:
        if connection.execute("SELECT 1 FROM courses WHERE id=?", (course,)).fetchone() is None:
            raise CourseWorkspaceError("课程不存在")
        existing = connection.execute(
            "SELECT id FROM course_items WHERE course_id=? AND media_id=?",
            (course, media),
        ).fetchone()
        if existing is not None:
            return str(existing["id"])
        count = int(connection.execute("SELECT COUNT(*) FROM course_items WHERE course_id=?", (course,)).fetchone()[0])
        if count >= MAX_ITEMS_PER_COURSE:
            raise CourseWorkspaceError("课程条目数量超过安全上限")
        position = int(
            connection.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM course_items WHERE course_id=?",
                (course,),
            ).fetchone()[0]
        )
        item_id = uuid.uuid4().hex
        connection.execute(
            "INSERT INTO course_items(id, course_id, media_id, position) VALUES(?, ?, ?, ?)",
            (item_id, course, media, position),
        )
        connection.execute("UPDATE courses SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (course,))
        connection.commit()
    return item_id


def list_course_items(engine_module, course_id: object, *, limit: int = MAX_ITEMS_PER_COURSE) -> list[dict[str, Any]]:
    course = _clean_id(course_id, "课程 ID")
    safe_limit = max(1, min(int(limit), MAX_ITEMS_PER_COURSE))
    media_by_id: dict[str, dict[str, Any]] = {}
    offset = 0
    while offset < 10_000:
        batch = list_media_items(engine_module, limit=500, offset=offset)
        if not batch:
            break
        media_by_id.update({str(item["id"]): item for item in batch})
        if len(batch) < 500:
            break
        offset += 500
    with closing(_connect(engine_module)) as connection:
        rows = connection.execute(
            "SELECT * FROM course_items WHERE course_id=? ORDER BY position, id LIMIT ?",
            (course, safe_limit),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        media = media_by_id.get(str(row["media_id"]), {})
        result.append(
            {
                "id": row["id"],
                "mediaId": row["media_id"],
                "position": int(row["position"]),
                "progressSeconds": float(row["progress_seconds"] or 0),
                "completed": bool(row["completed"]),
                "title": media.get("title") or media.get("fileName") or "Missing media",
                "durationSeconds": float(media.get("durationSeconds") or 0),
                "available": bool(media.get("available")),
                "mediaType": media.get("mediaType") or "",
            }
        )
    return result


def update_course_progress(
    engine_module,
    course_item_id: object,
    seconds: object,
    *,
    completed: bool | None = None,
) -> None:
    item = _clean_id(course_item_id, "课程条目 ID")
    progress = _bounded_seconds(seconds)
    with closing(_connect(engine_module)) as connection:
        if completed is None:
            cursor = connection.execute(
                "UPDATE course_items SET progress_seconds=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (progress, item),
            )
        else:
            cursor = connection.execute(
                "UPDATE course_items SET progress_seconds=?, completed=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (progress, 1 if completed else 0, item),
            )
        if cursor.rowcount != 1:
            raise CourseWorkspaceError("课程条目不存在")
        connection.execute(
            "UPDATE courses SET updated_at=CURRENT_TIMESTAMP WHERE id=(SELECT course_id FROM course_items WHERE id=?)",
            (item,),
        )
        connection.commit()


def add_timestamp_note(
    engine_module,
    course_item_id: object,
    timestamp_seconds: object,
    body: object,
) -> dict[str, Any]:
    item = _clean_id(course_item_id, "课程条目 ID")
    clean_body = str(body or "").strip()[:MAX_NOTE_CHARS]
    if not clean_body:
        raise CourseWorkspaceError("笔记不能为空")
    timestamp = _bounded_seconds(timestamp_seconds)
    note_id = uuid.uuid4().hex
    with closing(_connect(engine_module)) as connection:
        if connection.execute("SELECT 1 FROM course_items WHERE id=?", (item,)).fetchone() is None:
            raise CourseWorkspaceError("课程条目不存在")
        count = int(connection.execute("SELECT COUNT(*) FROM course_notes WHERE course_item_id=?", (item,)).fetchone()[0])
        if count >= MAX_NOTES_PER_ITEM:
            raise CourseWorkspaceError("单个课程条目的笔记数量超过安全上限")
        connection.execute(
            "INSERT INTO course_notes(id, course_item_id, timestamp_seconds, body) VALUES(?, ?, ?, ?)",
            (note_id, item, timestamp, clean_body),
        )
        connection.commit()
    return {"id": note_id, "timestampSeconds": timestamp, "body": clean_body}


def list_notes(engine_module, course_item_id: object, *, limit: int = 1_000) -> list[dict[str, Any]]:
    item = _clean_id(course_item_id, "课程条目 ID")
    safe_limit = max(1, min(int(limit), MAX_NOTES_PER_ITEM))
    with closing(_connect(engine_module)) as connection:
        rows = connection.execute(
            "SELECT * FROM course_notes WHERE course_item_id=? ORDER BY timestamp_seconds, created_at LIMIT ?",
            (item, safe_limit),
        ).fetchall()
    return [
        {"id": row["id"], "timestampSeconds": float(row["timestamp_seconds"]), "body": row["body"]}
        for row in rows
    ]


def delete_note(engine_module, note_id: object) -> bool:
    note = _clean_id(note_id, "笔记 ID")
    with closing(_connect(engine_module)) as connection:
        cursor = connection.execute("DELETE FROM course_notes WHERE id=?", (note,))
        connection.commit()
        return cursor.rowcount == 1


def course_download_payload(source_url: object, *, browser: str = "none") -> dict[str, Any]:
    url = validated_public_http_url(str(source_url or ""))
    browser_id = str(browser or "none").strip().lower()
    if browser_id not in BROWSERS:
        raise CourseWorkspaceError("浏览器 Cookie 来源无效")
    return {
        "sourceUrl": url,
        "videoQuality": "best",
        "audioQuality": "best",
        "includeAudio": True,
        "includeSubtitle": True,
        "subtitleMode": "both",
        "splitChapters": False,
        "browser": browser_id,
        "collectionMode": "all",
        "displayTitle": "在线课程下载",
    }


def _data_root(engine_module) -> Path:
    accessor = getattr(engine_module, "data_dir", None)
    root = Path(accessor()) if callable(accessor) else Path(engine_module.app_dir()) / "data"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_learning_dir(engine_module, child: str) -> Path:
    root = _data_root(engine_module) / "learning"
    root.mkdir(parents=True, exist_ok=True)
    target = root / child
    if target.exists() and target.is_symlink():
        raise CourseWorkspaceError("Learning 目录不能是符号链接")
    target.mkdir(parents=True, exist_ok=True)
    return target


def _course_player_directory_identity(path: Path) -> tuple[int, int]:
    entry = path.lstat()
    if not stat.S_ISDIR(entry.st_mode) or getattr(path, "is_junction", lambda: False)():
        raise CourseWorkspaceError("课程播放器目录必须为真实目录，不能使用链接")
    return entry.st_dev, entry.st_ino


def _course_player_directory(engine_module) -> tuple[Path, tuple[tuple[int, int], tuple[int, int]]]:
    # Leave other learning exports unchanged. Player pages contain local
    # file URIs and may be regenerated repeatedly for the same media ID.
    learning = _data_root(engine_module) / "learning"
    players = learning / "players"
    identities = []
    for directory in (learning, players):
        try:
            if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
                raise CourseWorkspaceError("课程播放器目录不能使用链接")
            directory.mkdir(exist_ok=True)
            identities.append(_course_player_directory_identity(directory))
        except OSError as exc:
            raise CourseWorkspaceError("课程播放器目录不可用") from exc
    return players, (identities[0], identities[1])


def _publish_course_player_page(
    page: Path, identities: tuple[tuple[int, int], tuple[int, int]], document: str,
) -> None:
    # A regular existing page (including a hardlink) is replaced, never
    # opened for truncation. A leaf symlink/non-file is explicitly rejected.
    target = page.parent
    learning_fd = players_fd = fd = None
    temporary: str | None = None
    temporary_identity: tuple[int, int] | None = None

    def validate_directories() -> None:
        if (_course_player_directory_identity(target.parent), _course_player_directory_identity(target)) != identities:
            raise CourseWorkspaceError("课程播放器目录已变化，请重新打开")

    def validate_page() -> None:
        try:
            entry = page.lstat() if players_fd is None else os.stat(
                page.name, dir_fd=players_fd, follow_symlinks=False,
            )
        except FileNotFoundError:
            return
        if not stat.S_ISREG(entry.st_mode):
            raise CourseWorkspaceError("课程播放器页面不能使用链接或非文件")

    try:
        validate_directories()
        # On POSIX, pin both directory entries with no-follow descriptors.
        # Other platforms retain checked directory identities and same-dir
        # exclusive temporary creation; no existing page is ever truncated.
        if (os.name == "posix" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
                and all(method in os.supports_dir_fd for method in (os.open, os.stat, os.rename, os.unlink))):
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            learning_fd = os.open(target.parent, flags)
            players_fd = os.open(target.name, flags, dir_fd=learning_fd)
            pinned = tuple((info.st_dev, info.st_ino) for info in (os.fstat(learning_fd), os.fstat(players_fd)))
            if pinned != identities:
                raise CourseWorkspaceError("课程播放器目录已变化，请重新打开")
        validate_page()
        if players_fd is not None:
            name = f".{page.name}.{uuid.uuid4().hex}.tmp"
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=players_fd)
            temporary = name
        else:
            fd, temporary = tempfile.mkstemp(prefix=f".{page.name}.", suffix=".tmp", dir=target)
        stamp = os.fstat(fd)
        temporary_identity = stamp.st_dev, stamp.st_ino
        handle = os.fdopen(fd, "w", encoding="utf-8")
        fd = None
        with handle:
            handle.write(document)
            handle.flush()
            os.fsync(handle.fileno())
        validate_directories()
        validate_page()
        if players_fd is None:
            os.replace(temporary, page)
        else:
            os.replace(temporary, page.name, src_dir_fd=players_fd, dst_dir_fd=players_fd)
        temporary = None
        # Do not return a path rebound to a different directory/entry
        # during publication. The original descriptor-pinned page is intact.
        validate_directories()
        published = page.lstat()
        if not stat.S_ISREG(published.st_mode) or (published.st_dev, published.st_ino) != temporary_identity:
            raise CourseWorkspaceError("课程播放器页面已变化，请重新打开")
    except OSError as exc:
        raise CourseWorkspaceError("无法保存课程播放器页面") from exc
    finally:
        if fd is not None:
            with suppress(OSError):
                os.close(fd)
        if temporary is not None:
            with suppress(OSError):
                # Cleanup only our exclusively created entry, not another
                # file placed at that name after a directory/leaf rebind.
                entry = Path(temporary).lstat() if players_fd is None else os.stat(
                    temporary, dir_fd=players_fd, follow_symlinks=False,
                )
                if temporary_identity is None or (entry.st_dev, entry.st_ino) == temporary_identity:
                    if players_fd is None:
                        os.unlink(temporary)
                    else:
                        os.unlink(temporary, dir_fd=players_fd)
        for descriptor in (players_fd, learning_fd):
            if descriptor is not None:
                with suppress(OSError):
                    os.close(descriptor)


def _course_player_csp_hash(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def create_local_player(engine_module, media_id: object, *, start_seconds: object = 0) -> Path:
    media = _clean_id(media_id, "媒体 ID")
    source = resolve_media_item_path(engine_module, media)
    if source is None:
        raise CourseWorkspaceError("媒体文件不可用")
    # Use the same classifier as the indexed library. Non-media records must
    # not create a misleading video player (or a persistent player document).
    tag = _media_type(source)
    if tag not in {"video", "audio"}:
        raise CourseWorkspaceError("课程播放器仅支持本地音频或视频文件")
    start = _bounded_seconds(start_seconds)
    target, identities = _course_player_directory(engine_module)
    page = target / f"{media}.html"
    style = (
        "html,body{margin:0;background:#0b0d12;color:#f4f5f7;font-family:system-ui}"
        "main{max-width:1200px;margin:auto;padding:28px}"
        "h2{margin:0 0 16px;overflow-wrap:anywhere}"
        "video,audio{display:block;width:100%;max-height:78vh}"
        ".feedback{display:flex;align-items:center;flex-wrap:wrap;gap:12px;margin-top:14px;color:#c4cdd9;font-size:14px;line-height:1.55}"
        ".feedback p{flex:1 1 220px;min-width:0;margin:0;overflow-wrap:anywhere}"
        ".feedback[data-state=error]{padding:16px;background:#151e2c;border:1px solid #4b3945;border-radius:10px}"
        ".feedback p[data-state=error]{color:#ffb4b4}"
        "button{min-height:44px;padding:8px 16px;color:#f4f5f7;font:inherit;background:#29364a;border:1px solid #687d9a;border-radius:8px;cursor:pointer}"
        "button:hover{background:#354760}button:focus-visible{outline:2px solid #9bc4ff;outline-offset:3px}"
        "button[hidden],video[hidden],audio[hidden]{display:none}"
        "@media(max-width:480px){main{padding:16px}h2{font-size:20px;margin-bottom:12px}.feedback{margin-top:12px}}"
    )
    # No remote URL, inline event attributes or unbounded automatic reload.
    # A genuine media error must be visible even if the native control only
    # shows 0:00. Explicit reload reuses this same local page/saved position;
    # it does not imply playback succeeded and never starts playback itself.
    script = (
        "const m=document.getElementById('m'),status=document.getElementById('status'),retry=document.getElementById('retry');"
        "let ready=false,lastClock=0;"
        "function show(state,text){if(status.dataset.state===state&&status.textContent===text)return;status.parentElement.dataset.state=state;status.dataset.state=state;status.textContent=text;retry.hidden=state!=='error';}"
        "function failed(){const ownedFocus=document.activeElement===m;ready=false;m.hidden=true;show('error','无法播放本地媒体。文件可能已损坏、移动，或浏览器不支持此格式。请确认文件可用后重试。');"
        "if(ownedFocus)retry.focus();}"
        "function metadata(){if(ready||m.error)return;ready=true;"
        f"m.currentTime={start:.3f};"
        "lastClock=m.currentTime;show('ready','已就绪，点击播放器的播放键开始。');}"
        "m.addEventListener('error',failed);m.addEventListener('loadedmetadata',metadata);"
        "m.addEventListener('play',()=>{if(ready&&!m.error){lastClock=m.currentTime;show('loading','正在准备播放…');}});"
        "m.addEventListener('timeupdate',()=>{if(ready&&!m.error&&!m.paused&&!m.ended&&!m.seeking&&m.currentTime>lastClock+.01)show('playing','正在播放');lastClock=m.currentTime;});"
        "m.addEventListener('pause',()=>{if(ready&&!m.error&&!m.ended)show('paused','已暂停');});"
        "m.addEventListener('ended',()=>{if(ready&&!m.error)show('ended','播放完毕');});"
        "m.addEventListener('waiting',()=>{if(ready&&!m.error&&!m.paused)show('loading','正在缓冲…');});"
        "retry.addEventListener('click',()=>location.reload());"
        "if(m.error)failed();else if(m.readyState>=1)metadata();"
    )
    # Keep the existing local file page, but forbid external resource
    # connections. Hash the exact static styles/script rather than permitting
    # arbitrary inline script or relaxing the browser's file-origin policy.
    csp = (
        "default-src 'none'; media-src file:; connect-src 'none'; object-src 'none'; "
        "base-uri 'none'; form-action 'none'; style-src " + _course_player_csp_hash(style) +
        "; script-src " + _course_player_csp_hash(script)
    )
    document = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f'<meta http-equiv="Content-Security-Policy" content="{html.escape(csp, quote=True)}">'
        f"<title>Galaxy 课程播放器</title><style>{style}</style></head>"
        f"<body><main><h2>{html.escape(source.name)}</h2>"
        f"<{tag} id='m' controls src='{html.escape(source.resolve().as_uri(), quote=True)}'></{tag}>"
        "<div class='feedback'><p id='status' role='status' aria-live='polite' data-state='loading'>正在读取本地媒体…</p>"
        "<button id='retry' type='button' hidden>重新加载</button></div>"
        f"</main><script>{script}</script></body></html>"
    )
    _publish_course_player_page(page, identities, document)
    return page


def _course_export_html(engine_module, course_id: str) -> str:
    course = next((item for item in list_courses(engine_module) if item["id"] == course_id), None)
    if course is None:
        raise CourseWorkspaceError("课程不存在")
    sections: list[str] = []
    for item in list_course_items(engine_module, course_id):
        notes = list_notes(engine_module, item["id"])
        note_html = "".join(
            f"<li><b>{note['timestampSeconds']:.1f}s</b> {html.escape(note['body'])}</li>" for note in notes
        ) or "<li>暂无笔记</li>"
        sections.append(
            f"<section><h2>{html.escape(str(item['title']))}</h2>"
            f"<p>进度：{item['progressSeconds']:.1f}s · {'已完成' if item['completed'] else '进行中'}</p>"
            f"<ul>{note_html}</ul></section>"
        )
    return (
        "<!doctype html><meta charset='utf-8'><title>Galaxy Course Notes</title>"
        "<style>body{font-family:system-ui,'Microsoft YaHei',sans-serif;margin:40px;line-height:1.65;color:#111}h1{border-bottom:2px solid #222;padding-bottom:12px}section{break-inside:avoid;margin:28px 0}li{margin:8px 0}</style>"
        f"<h1>{html.escape(course['name'])}</h1>{''.join(sections)}"
    )


def _find_chromium() -> Path | None:
    candidates: list[Path] = []
    if os.name == "nt":
        for env_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            raw = os.environ.get(env_name)
            if not raw:
                continue
            base = Path(raw)
            candidates.extend((base / "Microsoft/Edge/Application/msedge.exe", base / "Google/Chrome/Application/chrome.exe"))
    for name in ("msedge", "google-chrome", "chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    return next((path for path in candidates if path.is_file() and not path.is_symlink()), None)


def export_course_notes(engine_module, course_id: object) -> dict[str, str]:
    course = _clean_id(course_id, "课程 ID")
    target = _safe_learning_dir(engine_module, "exports")
    html_path = target / f"course-{course}.html"
    temporary = html_path.with_suffix(".html.tmp")
    temporary.write_text(_course_export_html(engine_module, course), encoding="utf-8")
    temporary.replace(html_path)
    result = {"html": str(html_path), "pdf": ""}
    browser = _find_chromium()
    if browser is None:
        return result
    pdf_path = target / f"course-{course}.pdf"
    with suppress(OSError, subprocess.SubprocessError):
        completed = subprocess.run(
            [
                str(browser),
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                f"--print-to-pdf={pdf_path}",
                html_path.resolve().as_uri(),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=False,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if completed.returncode == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 0:
            result["pdf"] = str(pdf_path)
    return result


def run_course_workspace_self_test() -> None:
    import tempfile
    from unittest.mock import patch

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        downloads = root / "downloads"
        state = root / "state"
        data = root / "data"
        downloads.mkdir()
        state.mkdir()
        data.mkdir()
        media_file = downloads / "lesson.mp4"
        media_file.write_bytes(b"demo")
        media_id = "a" * 32

        class Engine:
            @staticmethod
            def app_dir() -> Path:
                return root

            @staticmethod
            def state_dir() -> Path:
                return state

            @staticmethod
            def data_dir() -> Path:
                return data

            @staticmethod
            def default_download_dir() -> Path:
                return downloads

        with patch("course_workspace.validated_public_http_url", side_effect=str), patch(
            "course_workspace.resolve_media_item_path", return_value=media_file.resolve()
        ), patch(
            "course_workspace.list_media_items",
            return_value=[
                {
                    "id": media_id,
                    "title": "Lesson 1",
                    "fileName": media_file.name,
                    "mediaType": "video",
                    "available": True,
                    "durationSeconds": 100.0,
                }
            ],
        ):
            course = create_course(Engine, "Demo Course", "https://example.com/course")
            item_id = add_media_to_course(Engine, course["id"], media_id)
            assert add_media_to_course(Engine, course["id"], media_id) == item_id
            update_course_progress(Engine, item_id, 12.5)
            note = add_timestamp_note(Engine, item_id, 12.5, "Important point")
            assert note["body"] == "Important point"
            items = list_course_items(Engine, course["id"])
            assert items[0]["progressSeconds"] == 12.5
            assert items[0]["title"] == "Lesson 1"
            assert list_notes(Engine, item_id)[0]["timestampSeconds"] == 12.5
            page = create_local_player(Engine, media_id, start_seconds=12.5)
            assert page.is_file() and "currentTime=12.500" in page.read_text(encoding="utf-8")
            with patch("course_workspace._find_chromium", return_value=None):
                exported = export_course_notes(Engine, course["id"])
                assert Path(exported["html"]).is_file() and exported["pdf"] == ""
            payload = course_download_payload("https://example.com/course", browser="edge")
            assert payload["collectionMode"] == "all" and payload["browser"] == "edge"
            assert delete_note(Engine, note["id"])
            assert delete_course(Engine, course["id"])
