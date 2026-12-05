"""Read-only token usage collector from Antigravity conversation transcripts."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

_SAFE_CID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_TOKEN_FIELDS = ("input_tokens", "cache_read_tokens", "output_tokens")


def _default_brain_dir() -> Path:
    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if app_data:
        return Path(app_data).expanduser() / "brain"
    return Path.home() / ".gemini" / "antigravity" / "brain"


def _step_calls_tool(rec: dict[str, Any], needle: str) -> bool:
    tool_calls = rec.get("tool_calls")
    if not isinstance(tool_calls, list):
        return False
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        if needle in str(tc.get("name") or "") or needle in str(tc.get("args") or ""):
            return True
    return False


def _has_token_metrics(rec: dict[str, Any]) -> bool:
    return any(rec.get(k) is not None for k in _TOKEN_FIELDS)


def _to_nonneg_int(val: Any) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return 0
    return max(0, num)


def _parse_digest_run_usage(
    transcript_path: Path,
    conversation_id: str,
    *,
    require_digest_marker: bool = False,
) -> dict[str, Any] | None:
    if not transcript_path.is_file():
        return None
    try:
        lines = transcript_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None

    records: list[dict[str, Any]] = []
    for line in lines:
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            records.append(obj)

    if not records:
        return None

    end_idx: int | None = None
    for idx in range(len(records) - 1, -1, -1):
        if _step_calls_tool(records[idx], "save_daily_digest"):
            end_idx = idx
            break

    if end_idx is None:
        if require_digest_marker:
            for idx in range(len(records) - 1, -1, -1):
                if _step_calls_tool(records[idx], "fetch_daily_candidates"):
                    end_idx = idx
                    break
            if end_idx is None:
                return None
        else:
            for idx in range(len(records) - 1, -1, -1):
                if _has_token_metrics(records[idx]):
                    end_idx = idx
                    break
            if end_idx is None:
                return None

    start_idx = 0
    for idx in range(end_idx, -1, -1):
        if records[idx].get("type") == "USER_INPUT":
            start_idx = idx
            break

    total_steps = 0
    total_input = 0
    total_cache_read = 0
    total_output = 0
    by_model: dict[str, dict[str, int]] = {}

    for rec in records[start_idx : end_idx + 1]:
        if not _has_token_metrics(rec):
            continue
        inp = _to_nonneg_int(rec.get("input_tokens"))
        cr = _to_nonneg_int(rec.get("cache_read_tokens"))
        out = _to_nonneg_int(rec.get("output_tokens"))
        model = str(rec.get("model") or "unknown").strip() or "unknown"

        total_steps += 1
        total_input += inp
        total_cache_read += cr
        total_output += out

        bucket = by_model.setdefault(
            model,
            {
                "steps": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
            },
        )
        bucket["steps"] += 1
        bucket["input_tokens"] += inp
        bucket["cache_read_tokens"] += cr
        bucket["output_tokens"] += out

    if total_steps == 0:
        return None

    primary_model = max(
        by_model.items(),
        key=lambda kv: (
            kv[1]["input_tokens"] + kv[1]["output_tokens"],
            kv[1]["cache_read_tokens"],
        ),
    )[0]

    return {
        "source": "antigravity_transcript",
        "conversation_id": conversation_id,
        "primary_model": primary_model,
        "models": list(by_model.keys()),
        "steps": total_steps,
        "input_tokens": total_input,
        "cache_read_tokens": total_cache_read,
        "output_tokens": total_output,
        "total_tokens": total_input + total_cache_read + total_output,
        "input_includes_cache": False,
        "by_model": by_model,
    }


def collect_digest_token_usage(
    conversation_id: str | None = None,
    *,
    brain_dir: Path | None = None,
    max_age_seconds: int = 300,
) -> dict[str, Any] | None:
    """Collect token usage for the current digest generation run from Antigravity transcripts."""
    root = brain_dir or _default_brain_dir()
    if not root.is_dir():
        return None

    def _transcript_for(cid: str) -> Path:
        return root / cid / ".system_generated" / "logs" / "transcript.jsonl"

    # Priority 1: Explicit conversation_id passed by caller
    cid_arg = (conversation_id or "").strip()
    if cid_arg and _SAFE_CID_RE.match(cid_arg):
        usage = _parse_digest_run_usage(
            _transcript_for(cid_arg),
            cid_arg,
            require_digest_marker=False,
        )
        if usage is not None:
            return usage

    # Priority 2: ANTIGRAVITY_CONVERSATION_ID from environment
    env_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if env_cid and env_cid != cid_arg and _SAFE_CID_RE.match(env_cid):
        usage = _parse_digest_run_usage(
            _transcript_for(env_cid),
            env_cid,
            require_digest_marker=True,
        )
        if usage is not None:
            return usage

    # Priority 3: Auto-discover recently modified digest transcript
    now = time.time()
    candidates: list[tuple[float, str, Path]] = []
    for path in root.glob("*/.system_generated/logs/transcript.jsonl"):
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if max_age_seconds > 0 and (now - mtime) > max_age_seconds:
            continue
        cid = path.parents[2].name
        if not _SAFE_CID_RE.match(cid):
            continue
        candidates.append((mtime, cid, path))

    candidates.sort(key=lambda item: item[0], reverse=True)
    for _, cid, path in candidates[:15]:
        usage = _parse_digest_run_usage(path, cid, require_digest_marker=True)
        if usage is not None:
            return usage

    return None
