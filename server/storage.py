"""Persistent storage management for arXiv Daily plugin & automation."""

from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from arxiv_time import announcement_meta, latest_arxiv_announcement_date
    from usage_tracker import normalize_conversation_id, resolve_digest_token_usage
except ImportError:  # pragma: no cover - fallback when imported as package
    from .arxiv_time import announcement_meta, latest_arxiv_announcement_date
    from .usage_tracker import normalize_conversation_id, resolve_digest_token_usage

DEFAULT_DATA_DIR = Path.home() / ".gemini" / "config" / "arxiv-daily-data"
DEFAULT_SIDECAR_PATH = (
    Path.home() / ".gemini" / "config" / "sidecars" / "arxiv-daily-digest" / "sidecar.json"
)
DEFAULT_SKILL_SYMLINK = (
    Path.home()
    / ".gemini"
    / "config"
    / "plugins"
    / "arxiv-daily"
    / "skills"
    / "arxiv-daily-digest"
    / "SKILL.md"
)

_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_VALID_ZOTERO_MODES = {"auto", "sqlite", "api", "disabled"}
_VALID_FILTER_MODES = {"exclude", "include"}
_PRESET_MODELS = {"pro", "flash", "flash_lite"}
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")

DEFAULT_CONFIG: dict[str, Any] = {
    "weights": {
        "zotero": 0.25,
        "publications": 0.25,
        "current_research": 0.50,
    },
    "zotero": {
        "mode": "auto",  # "auto" | "sqlite" | "api" | "disabled"
        "sqlite_path": "",  # empty = auto-detect local / WSL Windows zotero.sqlite
        "api_user_id": "",
        "api_key": "",
        "filter_mode": "exclude",  # "exclude" (blacklist) | "include" (whitelist)
        "included_collections": [],
        "excluded_collections": [],
        "max_items": 150,
    },
    "arxiv": {
        "preset_id": "cond-mat",  # "cond-mat" | "quant-ph" | "hep-astro" | "ai-ml" | "math" | "bio-chem" | "custom"
        "primary_categories": ["cond-mat.str-el"],
        "secondary_categories": [
            "cond-mat.mes-hall",
            "cond-mat.supr-con",
            "cond-mat.mtrl-sci",
            "cond-mat.stat-mech",
            "cond-mat.quant-gas",
            "quant-ph",
            "hep-th",
        ],
        "tier3_enabled": True,
        "tier3_sources": ["huggingface_daily", "alphaxiv_trending"],
        "candidate_pool": {
            "max_tier1": 75,
            "max_tier2": 50,
            "max_tier3": 18,
        },
    },
    "output": {
        "language": "zh",
        "briefing_words_min": 200,
        "briefing_words_max": 400,
        "max_tier1_papers": 12,
        "max_tier2_papers": 6,
        "max_tier3_papers": 3,
        "qa_focus_hint": (
            "重点讲解：\n"
            "1. 核心科学问题、理论模型/方法框架与主要结论\n"
            "2. 关键推导、实验或数值验证细节\n"
            "3. 与我的研究背景（Zotero 文献库、既往发表与当前研究）的潜在联系或启发"
        ),
        "qa_presets": [
            "总结这篇文章的核心问题、关键方法与主要结论",
            "这篇文章与我当前研究有哪些可借鉴之处？",
            "检查这篇文章的核心假设、近似条件与局限性",
        ],
    },
    "models": {
        "digest_model": "",  # "" (host default) | "pro" | "flash" | "flash_lite" | custom model ID
        "qa_model": "",  # "" (host default) | "pro" | "flash" | "flash_lite" | custom model ID
    },
    "automation": {
        "schedule_time": "16:00",  # HH:MM
        "timezone": "",  # "" = follow local machine timezone (bare 5-field cron), or IANA timezone
        "weekdays_only": False,
    },
}

DEFAULT_CURRENT_RESEARCH_MD = """# 当前研究方向

> 在这里描述你正在推进的课题、关注的核心问题、研究方法与希望降权的方向。
> 每天生成 arXiv 摘要时，系统默认会赋予这里最高的参考权重。
> 提示：在关键概念旁附上英文专业术语（如 *diffusion model*, *quantum spin liquid*）有助于提升本地词项预筛选的准确度。

## 正在进行的课题
- （在此填写你当前的研究课题与核心科学问题）

## 重点关注的领域、模型与关键词
- （在此填写领域关键词、理论模型、任务或材料/数据集，建议附英文术语）

## 偏好的理论 / 数值 / 实验方法
- （在此填写你常用的方法、工具链或实验表征手段）

## 不感兴趣 / 希望降权的方向（负向过滤）
- （在此填写希望减少推荐的子方向或应用类型）
"""

DEFAULT_PUBLICATIONS: list[dict[str, Any]] = []


def _clean_str_list(val: Any) -> list[str]:
    if not isinstance(val, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in val:
        s = str(item or "").strip()
        if s and s not in seen:
            out.append(s)
            seen.add(s)
    return out


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return max(lo, min(hi, num))


def _normalize_hhmm(val: Any, default: str = "16:00") -> str:
    s = str(val or "").strip()
    m = _HHMM_RE.match(s)
    if not m:
        return default
    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def _normalize_model_value(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if not s or s.lower() in {"default", "host"}:
        return ""
    if any(ch.isspace() for ch in s) or not _MODEL_ID_RE.match(s):
        return ""
    if s.lower() in _PRESET_MODELS:
        return s.lower()
    return s


def _normalize_config(
    raw_merged: dict[str, Any],
    raw_user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = _deep_merge(DEFAULT_CONFIG, raw_merged)
    user = raw_user if isinstance(raw_user, dict) else {}

    # Weights
    w = cfg["weights"] if isinstance(cfg.get("weights"), dict) else {}
    cfg["weights"] = {
        "zotero": _clamp_float(w.get("zotero"), 0.25, 0.0, 1.0),
        "publications": _clamp_float(w.get("publications"), 0.25, 0.0, 1.0),
        "current_research": _clamp_float(w.get("current_research"), 0.50, 0.0, 1.0),
    }

    # Zotero
    z = cfg["zotero"]
    mode = str(z.get("mode", "auto")).strip().lower()
    z["mode"] = mode if mode in _VALID_ZOTERO_MODES else "auto"
    z["sqlite_path"] = str(z.get("sqlite_path") or "").strip()
    z["api_user_id"] = str(z.get("api_user_id") or "").strip()
    z["api_key"] = str(z.get("api_key") or "").strip()
    z["included_collections"] = _clean_str_list(z.get("included_collections"))
    z["excluded_collections"] = _clean_str_list(z.get("excluded_collections"))
    z["max_items"] = _clamp_int(z.get("max_items"), 150, 10, 1000)

    user_z = user.get("zotero") if isinstance(user.get("zotero"), dict) else {}
    raw_fm = str(z.get("filter_mode") or "").strip().lower()
    if "filter_mode" not in user_z and z["included_collections"] and not z["excluded_collections"]:
        z["filter_mode"] = "include"
    elif raw_fm in _VALID_FILTER_MODES:
        z["filter_mode"] = raw_fm
    else:
        z["filter_mode"] = "exclude"

    # arXiv
    ax = cfg["arxiv"]
    ax["preset_id"] = str(ax.get("preset_id") or "custom").strip() or "custom"
    primary = _clean_str_list(ax.get("primary_categories"))
    ax["primary_categories"] = primary if primary else ["cond-mat.str-el"]
    ax["secondary_categories"] = _clean_str_list(ax.get("secondary_categories"))
    ax["tier3_enabled"] = bool(ax.get("tier3_enabled", True))
    ax["tier3_sources"] = _clean_str_list(ax.get("tier3_sources"))

    pool = ax.get("candidate_pool") if isinstance(ax.get("candidate_pool"), dict) else {}
    ax["candidate_pool"] = {
        "max_tier1": _clamp_int(pool.get("max_tier1"), 75, 10, 300),
        "max_tier2": _clamp_int(pool.get("max_tier2"), 50, 10, 300),
        "max_tier3": _clamp_int(pool.get("max_tier3"), 18, 0, 50),
    }

    # Output
    out = cfg["output"]
    out["language"] = str(out.get("language") or "zh").strip() or "zh"
    bmin = _clamp_int(out.get("briefing_words_min"), 200, 50, 1500)
    bmax = _clamp_int(out.get("briefing_words_max"), 400, 50, 1500)
    if bmax < bmin:
        bmax = bmin
    out["briefing_words_min"] = bmin
    out["briefing_words_max"] = bmax
    out["max_tier1_papers"] = _clamp_int(out.get("max_tier1_papers"), 12, 1, 30)
    out["max_tier2_papers"] = _clamp_int(out.get("max_tier2_papers"), 6, 0, 20)
    out["max_tier3_papers"] = _clamp_int(out.get("max_tier3_papers"), 3, 0, 10)
    qa_hint = str(out.get("qa_focus_hint") or "").strip()
    out["qa_focus_hint"] = qa_hint or DEFAULT_CONFIG["output"]["qa_focus_hint"]
    qa_presets = _clean_str_list(out.get("qa_presets"))
    out["qa_presets"] = qa_presets if qa_presets else list(DEFAULT_CONFIG["output"]["qa_presets"])

    # Models (migrate legacy automation.default_model if models fields are absent)
    models = cfg["models"]
    user_models = user.get("models") if isinstance(user.get("models"), dict) else {}
    raw_auto = raw_merged.get("automation") if isinstance(raw_merged.get("automation"), dict) else {}
    legacy_default = raw_auto.get("default_model") if "default_model" in raw_auto else None

    if "digest_model" not in user_models and legacy_default is not None:
        models["digest_model"] = _normalize_model_value(legacy_default)
    else:
        models["digest_model"] = _normalize_model_value(models.get("digest_model"))

    if "qa_model" not in user_models and legacy_default is not None:
        models["qa_model"] = _normalize_model_value(legacy_default)
    else:
        models["qa_model"] = _normalize_model_value(models.get("qa_model"))

    # Automation
    auto = cfg["automation"]
    auto.pop("default_model", None)
    auto["schedule_time"] = _normalize_hhmm(auto.get("schedule_time"), "16:00")
    tz = str(auto.get("timezone") or "").strip()
    auto["timezone"] = "" if any(ch.isspace() for ch in tz) else tz
    auto["weekdays_only"] = bool(auto.get("weekdays_only", False))

    return cfg


def build_cron_spec(schedule_time: str, timezone_name: str, weekdays_only: bool) -> str:
    hhmm = _normalize_hhmm(schedule_time, "16:00")
    hour_str, min_str = hhmm.split(":", 1)
    tz = (timezone_name or "").strip()
    if any(ch.isspace() for ch in tz):
        tz = ""
    dow = "1-5" if weekdays_only else "*"
    bare = f"{int(min_str)} {int(hour_str)} * * {dow}"
    return f"CRON_TZ={tz} {bare}" if tz else bare


def get_automation_status(sidecar_path: Path | None = None) -> dict[str, Any]:
    target = sidecar_path or DEFAULT_SIDECAR_PATH
    if not target.exists():
        return {
            "installed": False,
            "sidecar_path": str(target),
            "cron_expr": None,
            "model": None,
            "display_name": "Daily arXiv Research Digest",
        }
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        args = data.get("args") if isinstance(data.get("args"), list) else []
        cron_expr = str(args[0]) if args else None
        model: str | None = None
        for arg in args[1:]:
            s = str(arg)
            if s == "--":
                break
            if s.startswith("--model="):
                model = s[len("--model=") :].strip() or None
                break
        display_name = str(data.get("display_name") or "Daily arXiv Research Digest")
        return {
            "installed": True,
            "sidecar_path": str(target),
            "cron_expr": cron_expr,
            "model": model,
            "display_name": display_name,
        }
    except (OSError, json.JSONDecodeError):
        return {
            "installed": False,
            "sidecar_path": str(target),
            "cron_expr": None,
            "model": None,
            "display_name": "Daily arXiv Research Digest",
        }


def sync_automation_sidecar(
    automation_cfg: dict[str, Any],
    *,
    plugin_root: Path,
    digest_model: str | None = None,
    sidecar_path: Path | None = None,
) -> dict[str, Any]:
    target = sidecar_path or DEFAULT_SIDECAR_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    schedule_time = _normalize_hhmm(automation_cfg.get("schedule_time"), "16:00")
    tz_name = str(automation_cfg.get("timezone") or "").strip()
    if any(ch.isspace() for ch in tz_name):
        tz_name = ""
    weekdays_only = bool(automation_cfg.get("weekdays_only", False))
    cron_spec = build_cron_spec(schedule_time, tz_name, weekdays_only)

    raw_model = digest_model if digest_model is not None else automation_cfg.get("default_model")
    model_val = _normalize_model_value(raw_model)

    skill_path = (
        DEFAULT_SKILL_SYMLINK
        if DEFAULT_SKILL_SYMLINK.exists()
        else (plugin_root / "skills" / "arxiv-daily-digest" / "SKILL.md")
    )

    prompt = (
        f"Read the skill at {skill_path} and execute Mode 1 (Generate Daily Digest): "
        "(1) Call check_arxiv_updates(force=false) on the arxiv-daily_reader MCP server first; "
        "if has_updates is false, report briefly that arXiv has no new announcements today or that "
        "this batch was already generated (e.g., manually) and exit without writing a duplicate digest. "
        "(2) Otherwise call fetch_daily_candidates(force=false) to retrieve the user's weighted "
        "research profile (Zotero library, past publications, and current research), output preferences, "
        "plus Tier 1, Tier 2, and Tier 3 candidates. "
        "(3) Synthesize an executive briefing and curated Tier 1/2/3 paper recommendations following "
        "profile.output_preferences with TLDR, relevance_score, relevance_stars, and explicit "
        "per-source attribution breakdowns (Zotero, past publications, current research). "
        "(4) Persist via save_daily_digest(digest=..., mark_seen=true) and call "
        "open_arxiv_daily(date=...) so the digest is ready in the arXiv Daily reader."
    )

    args: list[str] = [cron_spec, "agentapi", "new-conversation"]
    if model_val:
        args.append(f"--model={model_val}")
    args.extend(["--", prompt])

    cadence_label = "Mon-Fri" if weekdays_only else "Every day"
    tz_label = tz_name if tz_name else "local time"
    sidecar_data = {
        "builtin": "schedule",
        "args": args,
        "restart_policy": "always",
        "display_name": "Daily arXiv Research Digest",
        "description": (
            f"{cadence_label} at {schedule_time} ({tz_label}), checks whether arXiv has new "
            "announcements and generates a personalized 3-tier digest weighted by Zotero library, "
            "past publications, and current research."
        ),
        "agent_permissions": {
            "access_grants": [
                f"read_file({skill_path})",
                "mcp(arxiv-daily_reader/check_arxiv_updates)",
                "mcp(arxiv-daily_reader/fetch_daily_candidates)",
                "mcp(arxiv-daily_reader/save_daily_digest)",
                "mcp(arxiv-daily_reader/open_arxiv_daily)",
                "mcp(arxiv-daily_reader/get_research_profile)",
                "mcp(arxiv-daily_reader/fetch_paper_details)",
            ]
        },
    }

    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(sidecar_data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)

    return get_automation_status(target)


def get_data_dir(custom_dir: str | None = None) -> Path:
    env_dir = custom_dir or os.environ.get("ARXIV_DAILY_DATA_DIR")
    path = Path(env_dir).expanduser() if env_dir else DEFAULT_DATA_DIR
    path.mkdir(parents=True, exist_ok=True)
    (path / "digests").mkdir(parents=True, exist_ok=True)
    return path


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _has_token_usage(stats: Any) -> bool:
    if not isinstance(stats, dict):
        return False
    tu = stats.get("token_usage")
    if not isinstance(tu, dict) or not tu:
        return False
    for key in ("input_tokens", "cache_read_tokens", "output_tokens", "total_tokens"):
        val = tu.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return True
    return False


def _normalize_digest(
    raw: dict[str, Any],
    *,
    default_date: str | None = None,
) -> dict[str, Any]:
    digest = dict(raw)
    date_str = str(
        digest.get("date") or default_date or latest_arxiv_announcement_date().isoformat()
    ).strip()
    digest["date"] = date_str
    if not digest.get("announcement_date"):
        digest["announcement_date"] = date_str
    try:
        meta = announcement_meta(str(digest["announcement_date"]))
        if not digest.get("announcement_at"):
            digest["announcement_at"] = meta["announcement_at"]
        if not digest.get("announcement_timezone"):
            digest["announcement_timezone"] = meta["announcement_timezone"]
        if not digest.get("announcement_utc_offset"):
            digest["announcement_utc_offset"] = meta["announcement_utc_offset"]
    except ValueError:
        pass
    if digest.get("briefing") is None:
        digest["briefing"] = ""

    raw_tiers = digest.get("tiers")
    tiers: dict[str, list[dict[str, Any]]] = (
        dict(raw_tiers) if isinstance(raw_tiers, dict) else {}
    )
    for tier_key in ("tier1", "tier2", "tier3"):
        papers = tiers.get(tier_key)
        if not isinstance(papers, list):
            papers = []
        norm_papers: list[dict[str, Any]] = []
        for item in papers:
            if not isinstance(item, dict):
                continue
            p = dict(item)
            aid = str(p.get("arxiv_id", "")).strip()
            p.setdefault("bookmarked", False)
            p.setdefault("feedback", None)
            p.setdefault("arxiv_url", f"https://arxiv.org/abs/{aid}" if aid else "")
            p.setdefault("pdf_url", f"https://arxiv.org/pdf/{aid}" if aid else "")
            norm_papers.append(p)
        tiers[tier_key] = norm_papers
    digest["tiers"] = tiers

    raw_stats = digest.get("stats")
    stats: dict[str, Any] = dict(raw_stats) if isinstance(raw_stats, dict) else {}
    stats.setdefault("tier1_count", len(tiers["tier1"]))
    stats.setdefault("tier2_count", len(tiers["tier2"]))
    stats.setdefault("tier3_count", len(tiers["tier3"]))
    digest["stats"] = stats

    top_cid = normalize_conversation_id(digest.get("conversation_id"))
    tu = stats.get("token_usage")
    usage_cid = (
        normalize_conversation_id(tu.get("conversation_id"))
        if isinstance(tu, dict)
        else None
    )
    effective_cid = top_cid or usage_cid
    if effective_cid:
        digest["conversation_id"] = effective_cid
        if isinstance(tu, dict) and not usage_cid:
            tu = dict(tu)
            tu["conversation_id"] = effective_cid
            stats["token_usage"] = tu
    else:
        digest.pop("conversation_id", None)

    return digest


class Storage:
    def __init__(
        self,
        data_dir: str | None = None,
        *,
        brain_dir: Path | None = None,
    ) -> None:
        self.root = get_data_dir(data_dir)
        self.brain_dir = brain_dir
        self.config_path = self.root / "config.json"
        self.publications_path = self.root / "publications.json"
        self.current_research_path = self.root / "current_research.md"
        self.state_path = self.root / "state.json"
        self.digests_dir = self.root / "digests"
        self.ensure_initialized()

    def ensure_initialized(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.digests_dir.mkdir(parents=True, exist_ok=True)
        if not self.config_path.exists():
            self._write_json(self.config_path, DEFAULT_CONFIG)
        if not self.publications_path.exists():
            self._write_json(self.publications_path, DEFAULT_PUBLICATIONS)
        if not self.current_research_path.exists():
            self.current_research_path.write_text(
                DEFAULT_CURRENT_RESEARCH_MD, encoding="utf-8"
            )
        if not self.state_path.exists():
            self._write_json(
                self.state_path,
                {
                    "last_announcement_date": None,
                    "last_run_at": None,
                    "seen_arxiv_ids": [],
                },
            )

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return default

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(path)

    # --- Config & Profile ---

    def get_config(self) -> dict[str, Any]:
        raw = self._read_json(self.config_path, {})
        raw_user = raw if isinstance(raw, dict) else {}
        return _normalize_config(raw_user, raw_user=raw_user)

    def save_config(self, config: dict[str, Any]) -> dict[str, Any]:
        patch = copy.deepcopy(config) if isinstance(config, dict) else {}
        patch_auto = patch.get("automation")
        if isinstance(patch_auto, dict) and "default_model" in patch_auto:
            legacy_dm = patch_auto.pop("default_model")
            patch_models = patch.get("models")
            if not isinstance(patch_models, dict):
                patch_models = {}
                patch["models"] = patch_models
            patch_models.setdefault("digest_model", legacy_dm)
            patch_models.setdefault("qa_model", legacy_dm)
        merged = _deep_merge(self.get_config(), patch)
        normalized = _normalize_config(merged, raw_user=merged)
        self._write_json(self.config_path, normalized)
        return normalized

    def get_publications(self) -> list[dict[str, Any]]:
        data = self._read_json(self.publications_path, [])
        return data if isinstance(data, list) else []

    def save_publications(self, publications: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cleaned: list[dict[str, Any]] = []
        for idx, pub in enumerate(publications):
            if not isinstance(pub, dict):
                continue
            title = str(pub.get("title", "")).strip()
            if not title:
                continue
            cleaned.append(
                {
                    "id": str(pub.get("id") or f"pub-{idx + 1}"),
                    "title": title,
                    "year": str(pub.get("year", "")).strip(),
                    "venue": str(pub.get("venue", "")).strip(),
                    "arxiv_id": str(pub.get("arxiv_id", "")).strip(),
                    "abstract": str(pub.get("abstract", "")).strip(),
                    "keywords": [
                        str(k).strip()
                        for k in (pub.get("keywords") or [])
                        if str(k).strip()
                    ]
                    if isinstance(pub.get("keywords"), list)
                    else [
                        k.strip()
                        for k in str(pub.get("keywords", "")).split(",")
                        if k.strip()
                    ],
                }
            )
        self._write_json(self.publications_path, cleaned)
        return cleaned

    def get_current_research(self) -> str:
        if not self.current_research_path.exists():
            return DEFAULT_CURRENT_RESEARCH_MD
        return self.current_research_path.read_text(encoding="utf-8")

    def save_current_research(self, text: str) -> str:
        self.current_research_path.write_text(text, encoding="utf-8")
        return text

    # --- State ---

    def get_state(self) -> dict[str, Any]:
        return self._read_json(
            self.state_path,
            {
                "last_announcement_date": None,
                "last_run_at": None,
                "seen_arxiv_ids": [],
            },
        )

    def update_state(
        self,
        *,
        announcement_date: str | None = None,
        new_seen_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        state = self.get_state()
        if announcement_date:
            existing_last = str(state.get("last_announcement_date") or "").strip()
            if not existing_last or announcement_date >= existing_last:
                state["last_announcement_date"] = announcement_date
        state["last_run_at"] = datetime.now(timezone.utc).isoformat()
        if new_seen_ids:
            existing = list(state.get("seen_arxiv_ids") or [])
            seen_set = set(existing)
            for aid in new_seen_ids:
                if aid and aid not in seen_set:
                    existing.append(aid)
                    seen_set.add(aid)
            # Keep most recent 4000 IDs to bound file size
            state["seen_arxiv_ids"] = existing[-4000:]
        self._write_json(self.state_path, state)
        return state

    def reset_state(
        self,
        *,
        clear_seen_ids: bool = True,
        clear_last_announcement: bool = True,
    ) -> dict[str, Any]:
        state = self.get_state()
        if clear_seen_ids:
            state["seen_arxiv_ids"] = []
        if clear_last_announcement:
            state["last_announcement_date"] = None
        self._write_json(self.state_path, state)
        return state

    # --- Digests ---

    def list_digest_dates(self) -> list[str]:
        dates: list[str] = []
        for p in self.digests_dir.glob("*.json"):
            dates.append(p.stem)
        dates.sort(reverse=True)
        return dates

    def hydrate_digest(
        self,
        digest: dict[str, Any],
        *,
        persist: bool = True,
        path: Path | None = None,
    ) -> dict[str, Any]:
        """Normalize a digest and lazily backfill missing run telemetry from transcripts."""
        normalized = _normalize_digest(digest)
        stats = normalized["stats"]

        # Priority 1: Primary DB (digests/<date>.json) already has token_usage
        if _has_token_usage(stats):
            return normalized

        # Priority 2: Fallback to Antigravity transcript.jsonl
        usage = resolve_digest_token_usage(
            conversation_id=normalized.get("conversation_id"),
            generated_at=normalized.get("generated_at"),
            digest_date=normalized.get("date"),
            brain_dir=self.brain_dir,
        )
        if usage is not None:
            stats["token_usage"] = usage
            usage_cid = normalize_conversation_id(usage.get("conversation_id"))
            if usage_cid:
                normalized["conversation_id"] = usage_cid
            if persist:
                target_path = path or (self.digests_dir / f"{normalized['date']}.json")
                try:
                    self._write_json(target_path, normalized)
                except OSError:
                    pass

        # Priority 3: Leave empty if unavailable
        return normalized

    def get_digest(
        self,
        date_str: str | None = None,
        *,
        hydrate: bool = True,
        persist_fallback: bool = True,
    ) -> dict[str, Any] | None:
        dates = self.list_digest_dates()
        if not dates:
            return None
        target = date_str if (date_str and (self.digests_dir / f"{date_str}.json").exists()) else dates[0]
        path = self.digests_dir / f"{target}.json"
        raw = self._read_json(path, None)
        if not isinstance(raw, dict):
            return None
        if hydrate:
            return self.hydrate_digest(raw, persist=persist_fallback, path=path)
        return _normalize_digest(raw, default_date=target)

    def save_digest(self, digest: dict[str, Any], mark_seen: bool = True) -> dict[str, Any]:
        date_str = str(
            digest.get("date") or latest_arxiv_announcement_date().isoformat()
        ).strip()
        digest["date"] = date_str
        digest.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
        digest.setdefault("announcement_date", date_str)
        digest.setdefault("briefing", "")
        digest.setdefault("tiers", {"tier1": [], "tier2": [], "tier3": []})
        digest.setdefault("stats", {})

        # Preserve any existing user bookmarks/feedback if overwriting same date
        existing = self._read_json(self.digests_dir / f"{date_str}.json", None)
        existing_meta: dict[str, dict[str, Any]] = {}
        if isinstance(existing, dict) and existing.get("date") == date_str:
            for tier_key in ("tier1", "tier2", "tier3"):
                for p in (existing.get("tiers") or {}).get(tier_key, []):
                    aid = p.get("arxiv_id")
                    if aid:
                        existing_meta[aid] = {
                            "bookmarked": bool(p.get("bookmarked", False)),
                            "feedback": p.get("feedback"),
                        }

        all_ids: list[str] = []
        tiers = digest["tiers"]
        for tier_key in ("tier1", "tier2", "tier3"):
            papers = tiers.get(tier_key) or []
            for p in papers:
                aid = str(p.get("arxiv_id", "")).strip()
                if aid:
                    all_ids.append(aid)
                    if aid in existing_meta:
                        if not p.get("bookmarked"):
                            p["bookmarked"] = existing_meta[aid]["bookmarked"]
                        if p.get("feedback") is None:
                            p["feedback"] = existing_meta[aid]["feedback"]
                    else:
                        p.setdefault("bookmarked", False)
                        p.setdefault("feedback", None)
                p.setdefault("arxiv_url", f"https://arxiv.org/abs/{aid}" if aid else "")
                p.setdefault("pdf_url", f"https://arxiv.org/pdf/{aid}" if aid else "")

        normalized = _normalize_digest(digest, default_date=date_str)
        digest.clear()
        digest.update(normalized)

        self._write_json(self.digests_dir / f"{date_str}.json", digest)

        if mark_seen:
            extra_seen = digest.get("seen_candidate_ids") or []
            self.update_state(
                announcement_date=str(digest.get("announcement_date") or date_str),
                new_seen_ids=all_ids + [str(x) for x in extra_seen],
            )
        return digest

    def update_paper_interaction(
        self,
        date_str: str,
        arxiv_id: str,
        *,
        bookmarked: bool | None = None,
        feedback: str | None = None,
    ) -> dict[str, Any] | None:
        path = self.digests_dir / f"{date_str}.json"
        digest = self._read_json(path, None)
        if not digest:
            return None
        updated_paper = None
        for tier_key in ("tier1", "tier2", "tier3"):
            for p in (digest.get("tiers") or {}).get(tier_key, []):
                if p.get("arxiv_id") == arxiv_id:
                    if bookmarked is not None:
                        p["bookmarked"] = bookmarked
                    if feedback is not None:
                        p["feedback"] = feedback if feedback != "" else None
                    updated_paper = p
                    break
        if updated_paper is not None:
            self._write_json(path, digest)
        return updated_paper

    def list_bookmarked_papers(self, limit: int = 100) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for d in self.list_digest_dates():
            digest = self._read_json(self.digests_dir / f"{d}.json", None)
            if not digest:
                continue
            for tier_key in ("tier1", "tier2", "tier3"):
                for p in (digest.get("tiers") or {}).get(tier_key, []):
                    if p.get("bookmarked"):
                        entry = dict(p)
                        entry["digest_date"] = d
                        entry["tier"] = tier_key
                        results.append(entry)
                        if len(results) >= limit:
                            return results
        return results
