"""Persistent storage management for arXiv Daily plugin & automation."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = Path.home() / ".gemini" / "config" / "arxiv-daily-data"

DEFAULT_CONFIG: dict[str, Any] = {
    "weights": {
        "zotero_1a": 0.25,
        "publications_1b": 0.25,
        "current_research_1c": 0.50,
    },
    "zotero": {
        "mode": "auto",  # "auto" | "sqlite" | "api" | "disabled"
        "sqlite_path": "",  # empty = auto-detect local / WSL Windows zotero.sqlite
        "api_user_id": "",
        "api_key": "",
        "included_collections": [],  # empty = all except excluded
        "excluded_collections": [],
        "max_items": 150,
    },
    "arxiv": {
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
    },
    "output": {
        "language": "zh",
        "briefing_words_min": 200,
        "briefing_words_max": 400,
        "max_tier1_papers": 12,
        "max_tier2_papers": 6,
        "max_tier3_papers": 3,
    },
}

DEFAULT_CURRENT_RESEARCH_MD = """# Current Research Focus (1c)

> Describe your active research projects, core models/methods, and topics you want
> to down-weight. By default this section carries the highest weight in daily ranking.

## Active Projects
- (Add your ongoing research questions here)

## Key Models, Systems & Keywords
- (e.g., strongly correlated electrons, quantum spin liquids, tensor networks, topological phases)

## Preferred Methods
- (e.g., exact diagonalization, DMRG, quantum Monte Carlo, analytical field theory)

## Topics to Down-weight (Negative Filters)
- (e.g., purely applied device engineering or high-throughput screening)
"""

DEFAULT_PUBLICATIONS: list[dict[str, Any]] = []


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


class Storage:
    def __init__(self, data_dir: str | None = None) -> None:
        self.root = get_data_dir(data_dir)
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
        return _deep_merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})

    def save_config(self, config: dict[str, Any]) -> dict[str, Any]:
        merged = _deep_merge(self.get_config(), config)
        self._write_json(self.config_path, merged)
        return merged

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

    # --- Digests ---

    def list_digest_dates(self) -> list[str]:
        dates: list[str] = []
        for p in self.digests_dir.glob("*.json"):
            dates.append(p.stem)
        dates.sort(reverse=True)
        return dates

    def get_digest(self, date_str: str | None = None) -> dict[str, Any] | None:
        dates = self.list_digest_dates()
        if not dates:
            return None
        target = date_str if (date_str and (self.digests_dir / f"{date_str}.json").exists()) else dates[0]
        return self._read_json(self.digests_dir / f"{target}.json", None)

    def save_digest(self, digest: dict[str, Any], mark_seen: bool = True) -> dict[str, Any]:
        date_str = str(
            digest.get("date") or datetime.now().strftime("%Y-%m-%d")
        ).strip()
        digest["date"] = date_str
        digest.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
        digest.setdefault("announcement_date", date_str)
        digest.setdefault("briefing", "")
        digest.setdefault("tiers", {"tier1": [], "tier2": [], "tier3": []})
        digest.setdefault("stats", {})

        # Preserve any existing user bookmarks/feedback if overwriting same date
        existing = self.get_digest(date_str)
        existing_meta: dict[str, dict[str, Any]] = {}
        if existing and existing.get("date") == date_str:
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

        digest["stats"].setdefault("tier1_count", len(tiers.get("tier1") or []))
        digest["stats"].setdefault("tier2_count", len(tiers.get("tier2") or []))
        digest["stats"].setdefault("tier3_count", len(tiers.get("tier3") or []))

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
