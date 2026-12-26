from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import web_document as document_base
from home_depot_policy import install_home_depot_document_policy
from image_resolution import build_download_candidates, dedupe_resolution_variants, parse_srcset


def _platform_from_source(value: object) -> str | None:
    source = str(value or "").strip()
    if not source:
        return None
    try:
        host = (urlparse(source).hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    mappings = (
        (("xiaohongshu.com", "xhscdn.com"), "xiaohongshu"),
        (("douyin.com", "iesdouyin.com"), "douyin"),
        (("tiktok.com",), "tiktok"),
        (("instagram.com",), "instagram"),
        (("weibo.com", "weibo.cn"), "weibo"),
        (("weixin.qq.com", "qq.com"), "wechat"),
        (("pinterest.com", "pinimg.com"), "pinterest"),
        (("twitter.com", "x.com"), "x"),
        (("bilibili.com", "b23.tv"), "bilibili"),
        (("homedepot.com", "thdstatic.com"), "homedepot"),
    )
    for suffixes, platform in mappings:
        if any(host == suffix or host.endswith(f".{suffix}") for suffix in suffixes):
            return platform
    return host or None


def build_image_archive_metadata(payload: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """Metadata for the actual verified image members, before publication."""
    images = [str(value or "").strip() for value in payload.get("images", []) if str(value or "").strip()]
    file_map = [
        {"originalImageUrl": source, "localFile": names[index] if index < len(names) else None}
        for index, source in enumerate(images)
    ]
    platform = str(payload.get("platform") or "").strip() or _platform_from_source(payload.get("sourceUrl"))
    return {
        "schemaVersion": 1,
        "title": str(payload.get("title") or "").strip() or None,
        "author": str(payload.get("author") or "").strip() or None,
        "publishedAt": str(payload.get("publishedAt") or "").strip() or None,
        "sourceUrl": str(payload.get("sourceUrl") or "").strip() or None,
        "platform": platform,
        "description": str(payload.get("description") or "").strip() or None,
        "archiveFormat": str(payload.get("archiveFormat") or "zip").strip().lower(),
        "images": file_map,
    }


def _install_document_image_resolution_policy() -> None:
    parser_cls = document_base._DocumentParser
    if getattr(parser_cls, "_galaxy_resolution_policy_installed", False):
        return
    original_starttag = parser_cls.handle_starttag

    def handle_starttag(parser, tag, attrs):
        original_starttag(parser, tag, attrs)
        if tag not in {"img", "source", "picture", "a"}:
            return
        values = parser._attrs(attrs)
        for key in (
            "srcset",
            "data-srcset",
            "data-zoom-image",
            "data-zoom",
            "data-hi-res-src",
            "data-high-res-src",
            "data-image",
            "data-original-src",
            "data-large-image",
        ):
            raw = values.get(key)
            if not raw:
                continue
            candidates = parse_srcset(raw) if "srcset" in key else [raw]
            for candidate in candidates:
                parser._add_image(candidate, key)

    parser_cls.handle_starttag = handle_starttag
    parser_cls._galaxy_resolution_policy_installed = True


def install_image_archive_policy(image_download_module):
    """Install archive metadata, commerce image recovery, and the native original-image action."""
    if getattr(image_download_module, "_galaxy_image_archive_policy_installed", False):
        return

    install_home_depot_document_policy()
    _install_document_image_resolution_policy()

    # Production image_download exposes candidate/dedupe hooks. Older unit-test
    # fakes intentionally model only the archive runner, so keep the archive
    # policy compatible instead of assuming every injected module is complete.
    original_candidates = getattr(image_download_module, "_image_candidates", None)
    original_dedupe = getattr(image_download_module, "_dedupe_images", None)
    if callable(original_candidates):
        def image_candidates(value: str) -> list[str]:
            return build_download_candidates(value, original_candidates(value))
        image_download_module._image_candidates = image_candidates
    if callable(original_dedupe):
        def dedupe_images(values: list[object]) -> list[str]:
            return original_dedupe(dedupe_resolution_variants(values))
        image_download_module._dedupe_images = dedupe_images

    # The real image job now builds ZIP/CBZ metadata inside its private
    # workspace before atomic publication. Never reopen a final user path
    # here, and never implement CBZ as a public replace/rename.
    image_download_module._galaxy_image_archive_policy_installed = True

    # Register the native UI affordance here because this policy is installed by
    # entrypoint before EngineWindow builds its UI. Hook order 45 runs after the
    # Quick Download strip (40), so no HTML/web dashboard is involved.
    try:
        import engine
        from desktop_original_images import install_desktop_original_images
        install_desktop_original_images(engine)
    except Exception:
        # Image download capability must never fail just because the optional UI
        # affordance cannot be registered in a non-desktop/self-test context.
        pass
