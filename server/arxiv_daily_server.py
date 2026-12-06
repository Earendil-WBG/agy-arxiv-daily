"""Antigravity MCP App & Automation server for personalized daily arXiv digests."""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
from mcp import types
from mcp.server.mcpserver import MCPServer

# Ensure sibling modules are importable regardless of working directory
SERVER_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SERVER_DIR.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from arxiv_fetcher import (  # noqa: E402
    check_arxiv_updates as _check_updates,
    fetch_daily_candidates as _fetch_candidates,
    fetch_paper_details as _fetch_details,
)
from arxiv_time import build_schedule_info  # noqa: E402
from storage import (  # noqa: E402
    Storage,
    _has_token_usage,
    get_automation_status,
    sync_automation_sidecar,
)
from usage_tracker import (  # noqa: E402
    collect_digest_token_usage,
    normalize_conversation_id,
)
from updater import (  # noqa: E402
    apply_plugin_update,
    check_for_updates,
    get_cached_update_status,
)
from zotero_reader import read_zotero_library  # noqa: E402

APP_URI = "ui://arxiv-daily/app.html"

PANE_META: dict[str, Any] = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "arXiv Daily"},
            {"type": "global", "title": "arXiv Daily"},
        ]
    },
}

APP_ONLY_META: dict[str, Any] = {
    "ui": {"visibility": ["app"]},
}

_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = Storage()
    return _storage


def _load_app_html() -> str:
    override = os.environ.get("ARXIV_DAILY_APP_HTML")
    html_path = Path(override) if override else (PLUGIN_ROOT / "ui" / "dist" / "index.html")
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    return (
        "<!doctype html><html><body style='font-family:system-ui;padding:24px'>"
        "<h2>arXiv Daily UI bundle not built yet</h2>"
        f"<p>Expected single-file HTML at <code>{html_path}</code>.</p>"
        "</body></html>"
    )


def _ok_result(summary_text: str, payload: dict[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=summary_text)],
        structured_content=payload,
    )


mcp = MCPServer("arxiv-daily")


# ---------------------------------------------------------------------------
# UI Resource
# ---------------------------------------------------------------------------


def _public_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of config with sensitive credentials redacted."""
    clean = copy.deepcopy(config)
    zotero = clean.get("zotero")
    if isinstance(zotero, dict) and zotero.get("api_key"):
        zotero["api_key"] = ""
    return clean


def _update_cache_path(st: Storage) -> Path:
    return st.root / "update_cache.json"


def _can_create_conversation() -> bool:
    return bool(
        os.environ.get("ANTIGRAVITY_LS_ADDRESS")
        and os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    )


def _create_conversation_via_ls(
    title: str,
    prompt: str,
    model: str = "",
) -> dict[str, Any]:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not token:
        return {
            "ok": False,
            "error": "ANTIGRAVITY_LS_ADDRESS / ANTIGRAVITY_CSRF_TOKEN not available in MCP server environment.",
        }
    body: dict[str, Any] = {
        "title": title[:120],
        "tags": ["arxiv-daily"],
        "prompt": [{"text": prompt}],
    }
    clean_model = (model or "").strip()
    if clean_model and clean_model.lower() != "default":
        body["model"] = clean_model
    proj = os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()
    if proj:
        body["projectId"] = proj
    try:
        resp = httpx.post(
            f"http://{addr}/product.v1.ConversationService/CreateConversation",
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": token,
            },
            json=body,
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        conv = data.get("conversation") or {}
        return {
            "ok": True,
            "conversation_id": conv.get("id", ""),
            "title": title[:120],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _copy_to_host_clipboard(text: str) -> dict[str, Any]:
    """Copy text to Windows/Linux host clipboard (handles WSL UTF-16LE via clip.exe)."""
    # 1. WSL -> Windows clipboard via PowerShell Set-Clipboard (lossless UTF-8/Chinese!)
    pwsh = shutil.which("powershell.exe") or (
        "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
        if Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe").exists()
        else None
    )
    if pwsh:
        try:
            proc = subprocess.run(
                [
                    pwsh,
                    "-NoProfile",
                    "-Command",
                    "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())",
                ],
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=8,
            )
            if proc.returncode == 0:
                return {"ok": True, "method": "powershell"}
        except Exception:
            pass

    # 2. WSL clip.exe fallback (UTF-16LE)
    clip = shutil.which("clip.exe") or (
        "/mnt/c/Windows/System32/clip.exe"
        if Path("/mnt/c/Windows/System32/clip.exe").exists()
        else None
    )
    if clip:
        try:
            proc = subprocess.run(
                [clip],
                input=text.encode("utf-16le"),
                capture_output=True,
                timeout=5,
            )
            if proc.returncode == 0:
                return {"ok": True, "method": "clip.exe"}
        except Exception:
            pass

    # 3. Linux native clipboard tools
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        if shutil.which(cmd[0]):
            try:
                proc = subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True, timeout=5)
                if proc.returncode == 0:
                    return {"ok": True, "method": cmd[0]}
            except Exception:
                pass

    return {"ok": False, "error": "No host clipboard helper available."}


@mcp.resource(
    APP_URI,
    name="arXiv Daily Reader",
    title="arXiv Daily Reader",
    description="Interactive daily arXiv digest reader, research profile editor, and Q&A launcher.",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False, "permissions": {"clipboardWrite": {}}}},
)
def arxiv_daily_app_html() -> str:
    return _load_app_html()


# ---------------------------------------------------------------------------
# Entrypoint Tool (Side Pane + Left Sidebar Global App + Agent Callable)
# ---------------------------------------------------------------------------


@mcp.tool(
    name="open_arxiv_daily",
    title="arXiv Daily",
    description=(
        "Open the interactive arXiv Daily reader UI showing the daily executive briefing, "
        "3-tier personalized paper recommendations (primary categories, cross-section, landmark), "
        "historical archive, research profile, and plugin settings."
    ),
    meta=PANE_META,
)
def open_arxiv_daily(date: str | None = None) -> types.CallToolResult:
    st = get_storage()
    dates = st.list_digest_dates()
    digest = st.get_digest(date)
    config = st.get_config()
    pubs = st.get_publications()
    state = st.get_state()
    bookmarks = st.list_bookmarked_papers(limit=100)

    active_date = digest["date"] if digest else None
    payload = {
        "dates": dates,
        "active_date": active_date,
        "digest": digest,
        "bookmarks": bookmarks,
        "config": _public_config(config),
        "arxiv_schedule": build_schedule_info(),
        "server_capabilities": {
            "can_create_conversation": _can_create_conversation(),
        },
        "update_status": get_cached_update_status(PLUGIN_ROOT, _update_cache_path(st)),
        "profile_summary": {
            "weights": config.get("weights"),
            "zotero_mode": (config.get("zotero") or {}).get("mode"),
            "zotero_path": (config.get("zotero") or {}).get("sqlite_path"),
            "publications_count": len(pubs),
            "last_announcement_date": state.get("last_announcement_date"),
            "last_run_at": state.get("last_run_at"),
            "data_dir": str(st.root),
            "server_capabilities": {
                "can_create_conversation": _can_create_conversation(),
            },
        },
    }

    if digest:
        stats = digest.get("stats") or {}
        summary = (
            f"Opened arXiv Daily digest for {active_date}: "
            f"Tier 1 ({stats.get('tier1_count', 0)}), "
            f"Tier 2 ({stats.get('tier2_count', 0)}), "
            f"Tier 3 ({stats.get('tier3_count', 0)}). "
            f"{len(dates)} total archived digests available."
        )
    else:
        summary = (
            "Opened arXiv Daily reader. No digests have been generated yet. "
            "Configure your research profile or run the daily digest generator."
        )
    return _ok_result(summary, payload)


# ---------------------------------------------------------------------------
# App-Only Tools (called by the MCP App UI via app.callServerTool)
# ---------------------------------------------------------------------------


@mcp.tool(
    name="app_get_digest",
    title="Load Digest by Date",
    description="App-only tool to fetch a specific historical digest.",
    meta=APP_ONLY_META,
)
def app_get_digest(date: str | None = None) -> types.CallToolResult:
    st = get_storage()
    dates = st.list_digest_dates()
    digest = st.get_digest(date)
    bookmarks = st.list_bookmarked_papers(limit=100)
    config = st.get_config()
    return _ok_result(
        f"Loaded digest {digest['date'] if digest else 'none'}",
        {
            "dates": dates,
            "active_date": digest["date"] if digest else None,
            "digest": digest,
            "bookmarks": bookmarks,
            "config": _public_config(config),
            "arxiv_schedule": build_schedule_info(),
        },
    )


@mcp.tool(
    name="app_get_profile",
    title="Load Research Profile",
    description="App-only tool to fetch the full research profile, weights, and Zotero status.",
    meta=APP_ONLY_META,
)
def app_get_profile() -> types.CallToolResult:
    st = get_storage()
    config = st.get_config()
    pubs = st.get_publications()
    current_research = st.get_current_research()
    state = st.get_state()

    z_cfg = dict(config.get("zotero") or {})
    z_cfg["max_items"] = 15
    zotero_preview = read_zotero_library(z_cfg)

    return _ok_result(
        "Loaded research profile",
        {
            "config": config,
            "publications": pubs,
            "current_research": current_research,
            "state": {
                "last_announcement_date": state.get("last_announcement_date"),
                "last_run_at": state.get("last_run_at"),
                "seen_count": len(state.get("seen_arxiv_ids") or []),
            },
            "zotero_preview": zotero_preview,
            "automation_status": get_automation_status(),
            "data_dir": str(st.root),
            "server_capabilities": {
                "can_create_conversation": _can_create_conversation(),
            },
            "update_status": get_cached_update_status(PLUGIN_ROOT, _update_cache_path(st)),
        },
    )


@mcp.tool(
    name="app_save_profile",
    title="Save Research Profile",
    description="App-only tool to persist edits to config weights, Zotero settings, past publications, or current research.",
    meta=APP_ONLY_META,
)
def app_save_profile(
    config: dict[str, Any] | None = None,
    publications: list[dict[str, Any]] | None = None,
    current_research: str | None = None,
) -> types.CallToolResult:
    st = get_storage()
    saved_config = st.save_config(config) if config is not None else st.get_config()
    saved_pubs = st.save_publications(publications) if publications is not None else st.get_publications()
    saved_cr = st.save_current_research(current_research) if current_research is not None else st.get_current_research()

    return _ok_result(
        "Saved research profile",
        {
            "ok": True,
            "config": saved_config,
            "publications": saved_pubs,
            "current_research": saved_cr,
        },
    )


@mcp.tool(
    name="app_refresh_zotero",
    title="Refresh Zotero Preview",
    description="App-only tool to re-scan Zotero SQLite/API and list collections and recent items.",
    meta=APP_ONLY_META,
)
def app_refresh_zotero(zotero_config: dict[str, Any] | None = None) -> types.CallToolResult:
    st = get_storage()
    z_cfg = dict(st.get_config().get("zotero") or {})
    if isinstance(zotero_config, dict):
        z_cfg.update(zotero_config)
    z_cfg["max_items"] = 20
    preview = read_zotero_library(z_cfg)
    return _ok_result(
        f"Zotero status: {'ok' if preview.get('ok') else 'error'}",
        {"zotero_preview": preview},
    )


@mcp.tool(
    name="app_reset_state",
    title="Reset Seen Cache & Announcement Lock",
    description="App-only tool to reset last_announcement_date and/or clear seen_arxiv_ids cache.",
    meta=APP_ONLY_META,
)
def app_reset_state(
    clear_seen_ids: bool = True,
    clear_last_announcement: bool = True,
) -> types.CallToolResult:
    st = get_storage()
    state = st.reset_state(
        clear_seen_ids=clear_seen_ids,
        clear_last_announcement=clear_last_announcement,
    )
    return _ok_result(
        "Reset digest state",
        {
            "ok": True,
            "state": {
                "last_announcement_date": state.get("last_announcement_date"),
                "last_run_at": state.get("last_run_at"),
                "seen_count": len(state.get("seen_arxiv_ids") or []),
            },
        },
    )


@mcp.tool(
    name="app_sync_automation",
    title="Sync Scheduled Automation Sidecar",
    description="App-only tool to persist automation schedule settings and write the Antigravity schedule sidecar.json.",
    meta=APP_ONLY_META,
)
def app_sync_automation(
    schedule_time: str = "16:00",
    timezone_name: str = "",
    weekdays_only: bool = False,
    digest_model: str | None = None,
    default_model: str | None = None,
) -> types.CallToolResult:
    st = get_storage()
    patch: dict[str, Any] = {
        "automation": {
            "schedule_time": schedule_time,
            "timezone": timezone_name,
            "weekdays_only": weekdays_only,
        }
    }
    effective_model = digest_model if digest_model is not None else default_model
    if effective_model is not None:
        patch["models"] = {"digest_model": effective_model}
    saved_cfg = st.save_config(patch)
    status = sync_automation_sidecar(
        saved_cfg.get("automation") or {},
        plugin_root=PLUGIN_ROOT,
        digest_model=(saved_cfg.get("models") or {}).get("digest_model", ""),
    )
    return _ok_result(
        "Synchronized scheduled automation sidecar",
        {
            "ok": True,
            "config": saved_cfg,
            "automation_status": status,
        },
    )


@mcp.tool(
    name="app_toggle_interaction",
    title="Toggle Paper Bookmark or Feedback",
    description="App-only tool to bookmark a paper or record relevance feedback (up/down).",
    meta=APP_ONLY_META,
)
def app_toggle_interaction(
    date: str,
    arxiv_id: str,
    bookmarked: bool | None = None,
    feedback: str | None = None,
) -> types.CallToolResult:
    st = get_storage()
    updated = st.update_paper_interaction(
        date,
        arxiv_id,
        bookmarked=bookmarked,
        feedback=feedback,
    )
    bookmarks = st.list_bookmarked_papers(limit=100)
    return _ok_result(
        f"Updated interaction for {arxiv_id}",
        {
            "ok": updated is not None,
            "paper": updated,
            "bookmarks": bookmarks,
        },
    )


@mcp.tool(
    name="app_start_new_chat",
    title="Start New Antigravity Conversation",
    description="App-only tool to create a new Antigravity conversation for a paper or manual digest run.",
    meta=APP_ONLY_META,
)
def app_start_new_chat(
    title: str,
    prompt: str,
    model: str = "",
) -> types.CallToolResult:
    res = _create_conversation_via_ls(title=title, prompt=prompt, model=model)
    return _ok_result(
        f"Created conversation {res.get('conversation_id', '')}" if res.get("ok") else f"Failed: {res.get('error')}",
        res,
    )


@mcp.tool(
    name="app_copy_to_clipboard",
    title="Copy Text to Host Clipboard",
    description="App-only tool to reliably copy a prompt to the host OS clipboard when iframe clipboard is restricted.",
    meta=APP_ONLY_META,
)
def app_copy_to_clipboard(text: str) -> types.CallToolResult:
    res = _copy_to_host_clipboard(text)
    return _ok_result(
        "Copied to clipboard" if res.get("ok") else f"Copy failed: {res.get('error')}",
        res,
    )


@mcp.tool(
    name="app_check_update",
    title="Check Plugin Updates",
    description="App-only tool to check GitHub Releases for a newer plugin version (12-hour cached unless force=true).",
    meta=APP_ONLY_META,
)
def app_check_update(force: bool = False) -> types.CallToolResult:
    st = get_storage()
    status = check_for_updates(PLUGIN_ROOT, _update_cache_path(st), force=force)
    if status.get("update_available"):
        summary = f"Update available: v{status.get('latest_version')} (current v{status.get('current_version')})"
    elif status.get("ok"):
        summary = f"Up to date: v{status.get('current_version')}"
    else:
        summary = f"Update check failed: {status.get('error')}"
    return _ok_result(summary, {"update_status": status})


@mcp.tool(
    name="app_apply_update",
    title="Apply Prebuilt Plugin Update",
    description="App-only tool to download, SHA-256 verify, and apply the latest prebuilt GitHub Release update.",
    meta=APP_ONLY_META,
)
def app_apply_update() -> types.CallToolResult:
    st = get_storage()
    res = apply_plugin_update(PLUGIN_ROOT, _update_cache_path(st))
    return _ok_result(
        res.get("message") or res.get("error") or "Update finished",
        res,
    )


# ---------------------------------------------------------------------------
# Model Tools (used by Scheduled Automation & Interactive Chat Agent)
# ---------------------------------------------------------------------------


@mcp.tool(
    name="check_arxiv_updates",
    title="Check arXiv Daily Updates",
    description=(
        "Check whether arXiv has posted a new announcement batch for the configured "
        "primary categories (e.g. cond-mat.str-el, cs.LG, quant-ph) since the last processed digest, "
        "or validate an optional target_date (YYYY-MM-DD in America/New_York, Sun-Thu 8pm ET). "
        "When force is false, also returns has_updates=false (already_archived=true) if a digest for "
        "the current announcement batch already exists on disk (e.g., manually generated). "
        "Call this first in every scheduled run; if has_updates is false and force is false, "
        "stop cleanly without creating a duplicate digest."
    ),
)
def check_arxiv_updates(
    force: bool = False,
    target_date: str | None = None,
) -> str:
    st = get_storage()
    cfg = st.get_config()
    primary = (cfg.get("arxiv") or {}).get("primary_categories") or ["cond-mat.str-el"]
    res = _check_updates(
        primary,
        st.get_state(),
        force=force,
        target_date=target_date,
        existing_digest_dates=st.list_digest_dates(),
    )
    return json.dumps(res, ensure_ascii=False, indent=2)


@mcp.tool(
    name="fetch_daily_candidates",
    title="Fetch Daily arXiv Candidates & Research Profile",
    description=(
        "Fetch today's or a historical target_date's (YYYY-MM-DD, US Eastern Sun-Thu 8pm announcement date) "
        "pre-ranked arXiv candidates across Tier 1 (configured primary categories), "
        "Tier 2 (configured secondary categories), and Tier 3 (cross-field "
        "landmark/trending papers), together with the user's weighted research profile "
        "(Zotero library, past publications, and current research)."
    ),
)
def fetch_daily_candidates(
    force: bool = False,
    target_date: str | None = None,
    max_tier1: int | None = None,
    max_tier2: int | None = None,
    max_tier3: int | None = None,
) -> str:
    st = get_storage()
    cfg = st.get_config()
    pubs = st.get_publications()
    current_research = st.get_current_research()
    state = st.get_state()

    pool = (cfg.get("arxiv") or {}).get("candidate_pool") or {}
    eff_t1 = max_tier1 if max_tier1 is not None else int(pool.get("max_tier1", 75))
    eff_t2 = max_tier2 if max_tier2 is not None else int(pool.get("max_tier2", 50))
    eff_t3 = max_tier3 if max_tier3 is not None else int(pool.get("max_tier3", 18))

    zotero = read_zotero_library(cfg.get("zotero") or {})
    zotero_items = zotero.get("items") or []

    candidates = _fetch_candidates(
        cfg,
        zotero_items,
        pubs,
        current_research,
        state,
        force=force,
        target_date=target_date,
        max_tier1=eff_t1,
        max_tier2=eff_t2,
        max_tier3=eff_t3,
    )

    # Build a compact Zotero profile summary so we stay well within token budgets
    compact_zotero_items = [
        {
            "title": it["title"],
            "year": (it.get("date") or "")[:4],
            "collections": it.get("collections") or [],
            "tags": it.get("tags") or [],
        }
        for it in zotero_items[:80]
    ]

    result = {
        "profile": {
            "weights": cfg.get("weights"),
            "arxiv_config": cfg.get("arxiv"),
            "output_preferences": cfg.get("output"),
            "zotero": {
                "ok": zotero.get("ok"),
                "source": zotero.get("source"),
                "error": zotero.get("error"),
                "total_literature_count": zotero.get("total_literature_count", 0),
                "collections": [
                    f"{c['name']} ({c['count']})"
                    for c in (zotero.get("collections") or [])
                    if c.get("count", 0) > 0
                ],
                "recent_papers": compact_zotero_items,
            },
            "publications": pubs,
            "current_research": current_research,
        },
        "candidates": candidates,
    }
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="save_daily_digest",
    title="Save Daily arXiv Digest",
    description=(
        "Validate and persist a newly generated daily arXiv digest JSON to disk, "
        "updating seen arXiv IDs and announcement date state so it immediately appears "
        "in the arXiv Daily MCP App reader."
    ),
)
def save_daily_digest(
    digest: dict[str, Any],
    mark_seen: bool = True,
    conversation_id: str | None = None,
) -> str:
    st = get_storage()
    digest_payload = dict(digest)
    stats = dict(digest_payload.get("stats") or {})
    digest_payload["stats"] = stats

    cid = normalize_conversation_id(conversation_id) or normalize_conversation_id(
        digest_payload.get("conversation_id")
    )
    if cid:
        digest_payload["conversation_id"] = cid

    if not _has_token_usage(stats):
        usage = collect_digest_token_usage(conversation_id=cid)
        if usage is not None:
            stats["token_usage"] = usage
            if not digest_payload.get("conversation_id"):
                usage_cid = normalize_conversation_id(usage.get("conversation_id"))
                if usage_cid:
                    digest_payload["conversation_id"] = usage_cid

    saved = st.save_digest(digest_payload, mark_seen=mark_seen)
    return json.dumps(
        {
            "ok": True,
            "date": saved["date"],
            "announcement_date": saved.get("announcement_date"),
            "conversation_id": saved.get("conversation_id"),
            "stats": saved.get("stats"),
            "saved_path": str(st.digests_dir / f"{saved['date']}.json"),
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool(
    name="fetch_paper_details",
    title="Fetch Full arXiv Paper Details",
    description=(
        "Fetch full arXiv metadata and (when available) HTML full-text excerpt for a "
        "specific arXiv paper ID to answer deep technical follow-up questions."
    ),
)
def fetch_paper_details(
    arxiv_id: str,
    include_html_excerpt: bool = True,
) -> str:
    details = _fetch_details(arxiv_id, include_html_excerpt=include_html_excerpt)
    return json.dumps(details, ensure_ascii=False)


@mcp.tool(
    name="get_research_profile",
    title="Get Research Profile",
    description="Read the user's current research profile (Zotero config, past publications, current research) and preference weights.",
)
def get_research_profile() -> str:
    st = get_storage()
    cfg = st.get_config()
    z_cfg = dict(cfg.get("zotero") or {})
    z_cfg["max_items"] = 10
    z_preview = read_zotero_library(z_cfg)
    return json.dumps(
        {
            "config": _public_config(cfg),
            "publications": st.get_publications(),
            "current_research": st.get_current_research(),
            "zotero_status": {
                "ok": z_preview.get("ok"),
                "source": z_preview.get("source"),
                "total_literature_count": z_preview.get("total_literature_count", 0),
                "collections": z_preview.get("collections", []),
                "error": z_preview.get("error"),
            },
            "data_dir": str(st.root),
            "server_capabilities": {
                "can_create_conversation": _can_create_conversation(),
            },
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool(
    name="update_research_profile",
    title="Update Research Profile",
    description=(
        "Update the user's past publications, current research markdown, "
        "preference weights, or Zotero configuration."
    ),
)
def update_research_profile(
    publications: list[dict[str, Any]] | None = None,
    current_research: str | None = None,
    config_patch: dict[str, Any] | None = None,
) -> str:
    st = get_storage()
    if config_patch is not None:
        st.save_config(config_patch)
    if publications is not None:
        st.save_publications(publications)
    if current_research is not None:
        st.save_current_research(current_research)
    return json.dumps(
        {
            "ok": True,
            "config": _public_config(st.get_config()),
            "publications": st.get_publications(),
            "current_research_length": len(st.get_current_research()),
        },
        ensure_ascii=False,
        indent=2,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="arXiv Daily MCP Server")
    parser.add_argument("--data-dir", default=None, help="Persistent data directory")
    args, _ = parser.parse_known_args()
    if args.data_dir:
        os.environ["ARXIV_DAILY_DATA_DIR"] = args.data_dir
    get_storage()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
