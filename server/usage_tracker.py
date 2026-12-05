"""Read-only token usage collector from Antigravity conversation transcripts."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SAFE_CID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_DATE_STR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_ARG_RE = re.compile(r"""["']date["']\s*:\s*["'](\d{4}-\d{2}-\d{2})["']""")
_TOKEN_FIELDS = ("input_tokens", "cache_read_tokens", "output_tokens")


def normalize_conversation_id(conversation_id: str | None) -> str | None:
    """Return a validated conversation ID string, or None if missing/unsafe."""
    cid = (conversation_id or "").strip()
    if not cid or not _SAFE_CID_RE.match(cid):
        return None
    return cid


def _parse_iso_timestamp(value: Any) -> float | None:
    """Parse an ISO-8601 timestamp string into a UTC POSIX timestamp."""
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _find_date_in_value(value: Any, *, depth: int = 0) -> str | None:
    if depth > 4 or value is None:
        return None
    if isinstance(value, dict):
        direct = value.get("date")
        if isinstance(direct, str) and _DATE_STR_RE.match(direct.strip()):
            return direct.strip()
        for sub in value.values():
            found = _find_date_in_value(sub, depth=depth + 1)
            if found:
                return found
        return None
    if isinstance(value, str):
        m = _DATE_ARG_RE.search(value)
        if m:
            return m.group(1)
        stripped = value.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                return None
            return _find_date_in_value(parsed, depth=depth + 1)
    return None


def _extract_digest_date_from_step(rec: dict[str, Any]) -> str | None:
    """Extract the YYYY-MM-DD digest date from a save_daily_digest tool call step."""
    tool_calls = rec.get("tool_calls")
    if not isinstance(tool_calls, list):
        return None
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "")
        args = tc.get("args")
        if "save_daily_digest" not in name and "save_daily_digest" not in str(args or ""):
            continue
        found = _find_date_in_value(args)
        if found:
            return found
    return None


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


def _parse_transcript_lines(raw_text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            records.append(obj)
    return records


def _read_transcript_records(transcript_path: Path) -> list[dict[str, Any]] | None:
    if not transcript_path.is_file():
        return None
    try:
        raw_text = transcript_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    records = _parse_transcript_lines(raw_text)
    return records if records else None


def _summarize_run_slice(
    records: list[dict[str, Any]],
    end_idx: int,
    conversation_id: str,
) -> dict[str, Any] | None:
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


def _parse_digest_run_usage(
    transcript_path: Path,
    conversation_id: str,
    *,
    require_digest_marker: bool = False,
) -> dict[str, Any] | None:
    records = _read_transcript_records(transcript_path)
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

    return _summarize_run_slice(records, end_idx, conversation_id)


def _find_matching_digest_run_in_records(
    records: list[dict[str, Any]],
    conversation_id: str,
    *,
    target_ts: float | None,
    digest_date: str | None,
    file_mtime: float | None,
    max_time_diff_seconds: int,
    allow_unbounded_without_ts: bool = False,
) -> tuple[tuple[int, float], dict[str, Any]] | None:
    if target_ts is None and not allow_unbounded_without_ts:
        return None

    best_score: tuple[int, float] | None = None
    best_usage: dict[str, Any] | None = None

    for idx, rec in enumerate(records):
        if not _step_calls_tool(rec, "save_daily_digest"):
            continue

        step_date = _extract_digest_date_from_step(rec)
        if digest_date and step_date and step_date != digest_date:
            continue
        date_matched = bool(digest_date and step_date == digest_date)

        if target_ts is not None:
            step_ts = _parse_iso_timestamp(rec.get("created_at"))
            next_ts = (
                _parse_iso_timestamp(records[idx + 1].get("created_at"))
                if idx + 1 < len(records)
                else None
            )
            if step_ts is not None:
                if next_ts is not None and step_ts - 5.0 <= target_ts <= next_ts + 15.0:
                    delta = 0.0
                elif next_ts is not None:
                    delta = min(abs(target_ts - step_ts), abs(target_ts - next_ts))
                else:
                    delta = abs(target_ts - step_ts)
            elif next_ts is not None:
                delta = abs(target_ts - next_ts)
            elif file_mtime is not None:
                delta = abs(target_ts - file_mtime)
            else:
                continue

            if delta > max_time_diff_seconds:
                continue
        else:
            delta = float(len(records) - idx)

        usage = _summarize_run_slice(records, idx, conversation_id)
        if usage is None:
            continue

        score = (0 if date_matched else 1, delta)
        if best_score is None or score < best_score:
            best_score = score
            best_usage = usage

    if best_score is None or best_usage is None:
        return None
    return best_score, best_usage


def resolve_digest_token_usage(
    *,
    conversation_id: str | None = None,
    generated_at: str | None = None,
    digest_date: str | None = None,
    brain_dir: Path | None = None,
    max_time_diff_seconds: int = 600,
) -> dict[str, Any] | None:
    """Resolve historical digest token usage from Antigravity transcripts as a read-time fallback."""
    root = brain_dir or _default_brain_dir()
    if not root.is_dir():
        return None

    target_ts = _parse_iso_timestamp(generated_at)
    clean_date = (digest_date or "").strip() or None

    def _transcript_for(cid: str) -> Path:
        return root / cid / ".system_generated" / "logs" / "transcript.jsonl"

    # Priority 1: Explicit conversation_id stored on the digest
    cid_arg = normalize_conversation_id(conversation_id)
    if cid_arg:
        transcript_path = _transcript_for(cid_arg)
        records = _read_transcript_records(transcript_path)
        if records:
            try:
                file_mtime = transcript_path.stat().st_mtime
            except OSError:
                file_mtime = None
            matched = _find_matching_digest_run_in_records(
                records,
                cid_arg,
                target_ts=target_ts,
                digest_date=clean_date,
                file_mtime=file_mtime,
                max_time_diff_seconds=max_time_diff_seconds,
                allow_unbounded_without_ts=True,
            )
            if matched is not None:
                return matched[1]
            usage = _parse_digest_run_usage(
                transcript_path,
                cid_arg,
                require_digest_marker=False,
            )
            if usage is not None:
                return usage

    # Priority 2: Timestamp + digest_date matching across brain transcripts
    if target_ts is None:
        return None

    best_score: tuple[int, float] | None = None
    best_usage: dict[str, Any] | None = None

    for path in root.glob("*/.system_generated/logs/transcript.jsonl"):
        cid = normalize_conversation_id(path.parents[2].name)
        if not cid:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime < target_ts - max_time_diff_seconds:
            continue
        try:
            raw_text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "save_daily_digest" not in raw_text:
            continue
        records = _parse_transcript_lines(raw_text)
        if not records:
            continue
        matched = _find_matching_digest_run_in_records(
            records,
            cid,
            target_ts=target_ts,
            digest_date=clean_date,
            file_mtime=mtime,
            max_time_diff_seconds=max_time_diff_seconds,
            allow_unbounded_without_ts=False,
        )
        if matched is None:
            continue
        score, usage = matched
        if best_score is None or score < best_score:
            best_score = score
            best_usage = usage

    return best_usage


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
    cid_arg = normalize_conversation_id(conversation_id)
    if cid_arg:
        usage = _parse_digest_run_usage(
            _transcript_for(cid_arg),
            cid_arg,
            require_digest_marker=False,
        )
        if usage is not None:
            return usage

    # Priority 2: ANTIGRAVITY_CONVERSATION_ID from environment
    env_cid = normalize_conversation_id(os.environ.get("ANTIGRAVITY_CONVERSATION_ID"))
    if env_cid and env_cid != cid_arg:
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
        cid = normalize_conversation_id(path.parents[2].name)
        if not cid:
            continue
        candidates.append((mtime, cid, path))

    candidates.sort(key=lambda item: item[0], reverse=True)
    for _, cid, path in candidates[:15]:
        usage = _parse_digest_run_usage(path, cid, require_digest_marker=True)
        if usage is not None:
            return usage

    return None
