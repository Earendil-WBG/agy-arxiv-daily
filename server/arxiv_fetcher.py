"""arXiv daily update checker, multi-tier candidate fetcher, and paper detail loader."""

from __future__ import annotations

import html
import math
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

USER_AGENT = "Antigravity-ArxivDaily/0.1 (mailto:research@local)"

RSS_NS = {
    "dc": "http://purl.org/dc/elements/1.1/",
    "arxiv": "http://arxiv.org/schemas/atom",
}

ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}

ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")
TAG_STRIP_RE = re.compile(r"<[^>]+>")
TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9\-]{2,}")
CJK_RE = re.compile(r"[\u4e00-\u9fff]{2,}")

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "been", "into", "using", "based", "study", "show", "shows",
    "paper", "model", "models", "system", "systems", "state", "states", "phase",
    "phases", "theory", "method", "approach", "results", "effect", "effects",
    "new", "novel", "two", "one", "three", "can", "also", "such", "between",
    "through", "under", "over", "where", "which", "their", "these", "those",
    "our", "here", "abstract", "announce", "type", "cross", "replace",
}


def _clean_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)
    s = TAG_STRIP_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _extract_id(raw: str) -> str:
    m = ARXIV_ID_RE.search(raw or "")
    return m.group(1) if m else ""


def _parse_rss_feed(xml_text: str, requested_category: str) -> tuple[str | None, list[dict[str, Any]]]:
    root = ET.fromstring(xml_text)
    channel = root.find("channel")
    if channel is None:
        return None, []

    pub_date_str = channel.findtext("pubDate") or channel.findtext("lastBuildDate")
    announcement_date: str | None = None
    if pub_date_str:
        try:
            dt = parsedate_to_datetime(pub_date_str)
            announcement_date = dt.strftime("%Y-%m-%d")
        except Exception:
            announcement_date = None

    papers: list[dict[str, Any]] = []
    for item in channel.findall("item"):
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or "").strip()
        arxiv_id = _extract_id(link) or _extract_id(guid)
        if not arxiv_id:
            continue

        announce_type = (
            item.findtext("arxiv:announce_type", default="", namespaces=RSS_NS) or ""
        ).strip().lower()

        title = _clean_text(item.findtext("title"))
        # Strip trailing "(arXiv:...)" if present in older feeds
        title = re.sub(r"\s*\(arXiv:[^)]+\)\s*$", "", title)

        desc = _clean_text(item.findtext("description"))
        # arXiv RSS description often starts with "arXiv:XXXX.XXXXX Announce Type: new Abstract: ..."
        desc = re.sub(
            r"^arXiv:\S+\s+Announce Type:\s*\S+\s+Abstract:\s*",
            "",
            desc,
            flags=re.IGNORECASE,
        )

        creator_raw = _clean_text(item.findtext("dc:creator", default="", namespaces=RSS_NS))
        authors = [a.strip() for a in creator_raw.split(",") if a.strip()][:8]

        categories = [
            _clean_text(c.text)
            for c in item.findall("category")
            if c.text and c.text.strip()
        ]
        if requested_category not in categories:
            categories.insert(0, requested_category)

        papers.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "abstract": desc,
                "authors": authors,
                "categories": categories,
                "primary_category": categories[0] if categories else requested_category,
                "announce_type": announce_type or "new",
                "arxiv_url": f"https://arxiv.org/abs/{arxiv_id}",
                "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}",
                "source": "arxiv_rss",
            }
        )

    return announcement_date, papers


def _parse_atom_feed(xml_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    papers: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        raw_id = entry.findtext("atom:id", default="", namespaces=ATOM_NS)
        arxiv_id = _extract_id(raw_id)
        if not arxiv_id:
            continue
        title = _clean_text(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        abstract = _clean_text(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "")[:10]
        authors = [
            _clean_text(a.findtext("atom:name", default="", namespaces=ATOM_NS))
            for a in entry.findall("atom:author", ATOM_NS)
        ][:8]
        categories = [
            c.attrib.get("term", "").strip()
            for c in entry.findall("atom:category", ATOM_NS)
            if c.attrib.get("term")
        ]
        prim_el = entry.find("arxiv:primary_category", ATOM_NS)
        primary_cat = (
            prim_el.attrib.get("term", "")
            if prim_el is not None
            else (categories[0] if categories else "")
        )
        papers.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "abstract": abstract,
                "authors": [a for a in authors if a],
                "categories": categories,
                "primary_category": primary_cat,
                "announce_type": "recent",
                "published": published,
                "arxiv_url": f"https://arxiv.org/abs/{arxiv_id}",
                "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}",
                "source": "arxiv_api",
            }
        )
    return papers


def _fetch_rss_category(client: httpx.Client, category: str) -> tuple[str | None, list[dict[str, Any]]]:
    url = f"https://rss.arxiv.org/rss/{category}"
    resp = client.get(url)
    resp.raise_for_status()
    return _parse_rss_feed(resp.text, category)


def _fetch_atom_recent(client: httpx.Client, categories: list[str], max_results: int = 40) -> list[dict[str, Any]]:
    query = " OR ".join(f"cat:{c}" for c in categories)
    resp = client.get(
        "https://export.arxiv.org/api/query",
        params={
            "search_query": query,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "max_results": max_results,
        },
    )
    resp.raise_for_status()
    return _parse_atom_feed(resp.text)


def check_arxiv_updates(
    primary_categories: list[str],
    state: dict[str, Any],
    force: bool = False,
) -> dict[str, Any]:
    """Check whether arXiv has posted a new announcement batch since last run."""
    seen_ids = set(state.get("seen_arxiv_ids") or [])
    last_date = state.get("last_announcement_date")
    cats = primary_categories or ["cond-mat.str-el"]

    all_rss: list[dict[str, Any]] = []
    announcement_date: str | None = None
    errors: list[str] = []

    with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        for cat in cats:
            try:
                ann_date, items = _fetch_rss_category(client, cat)
                if ann_date and not announcement_date:
                    announcement_date = ann_date
                all_rss.extend(items)
            except Exception as exc:
                errors.append(f"{cat}: {exc}")

    # Only count new / cross-listed items (skip pure replacements)
    fresh_candidates = [
        p for p in all_rss
        if p.get("announce_type") != "replace"
    ]
    unseen = [p for p in fresh_candidates if p["arxiv_id"] not in seen_ids]

    if force:
        return {
            "has_updates": True,
            "forced": True,
            "announcement_date": announcement_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "last_announcement_date": last_date,
            "rss_total": len(all_rss),
            "new_unseen_count": len(unseen),
            "sample_ids": [p["arxiv_id"] for p in unseen[:5]],
            "errors": errors,
            "reason": "Forced run requested (will fall back to recent arXiv API papers if RSS is empty on weekends/holidays).",
        }

    if not fresh_candidates:
        return {
            "has_updates": False,
            "forced": False,
            "announcement_date": announcement_date,
            "last_announcement_date": last_date,
            "rss_total": len(all_rss),
            "new_unseen_count": 0,
            "sample_ids": [],
            "errors": errors,
            "reason": "arXiv RSS feed has no new announcements today (typical on weekends or arXiv holidays).",
        }

    if not unseen and announcement_date and announcement_date == last_date:
        return {
            "has_updates": False,
            "forced": False,
            "announcement_date": announcement_date,
            "last_announcement_date": last_date,
            "rss_total": len(all_rss),
            "new_unseen_count": 0,
            "sample_ids": [],
            "errors": errors,
            "reason": f"Announcement batch for {announcement_date} has already been processed.",
        }

    return {
        "has_updates": len(unseen) > 0,
        "forced": False,
        "announcement_date": announcement_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "last_announcement_date": last_date,
        "rss_total": len(all_rss),
        "new_unseen_count": len(unseen),
        "sample_ids": [p["arxiv_id"] for p in unseen[:5]],
        "errors": errors,
        "reason": (
            f"Found {len(unseen)} unseen papers in {', '.join(cats)} "
            f"(announcement date: {announcement_date or 'today'})."
            if unseen
            else "No unseen papers found."
        ),
    }


def _tokenize(text: str) -> list[str]:
    if not text:
        return []
    tokens = [
        t.lower()
        for t in TOKEN_RE.findall(text)
        if t.lower() not in STOPWORDS
    ]
    for seg in CJK_RE.findall(text):
        for i in range(len(seg) - 1):
            tokens.append(seg[i : i + 2])
    return tokens


def _build_profile_term_weights(
    zotero_items: list[dict[str, Any]],
    publications: list[dict[str, Any]],
    current_research_md: str,
    weights: dict[str, float],
) -> Counter[str]:
    w_zotero = float(weights.get("zotero", 0.25))
    w_publications = float(weights.get("publications", 0.25))
    w_current_research = float(weights.get("current_research", 0.50))

    scores: Counter[str] = Counter()

    def _add_terms(text: str, weight: float) -> None:
        if weight <= 0 or not text:
            return
        counts = Counter(_tokenize(text))
        if not counts:
            return
        norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
        for tok, cnt in counts.items():
            scores[tok] += weight * (cnt / norm)

    # Current research
    _add_terms(current_research_md, w_current_research * 4.0)

    # Past publications
    for pub in publications:
        pub_text = " ".join(
            [
                pub.get("title", ""),
                pub.get("abstract", ""),
                " ".join(pub.get("keywords") or []),
            ]
        )
        _add_terms(pub_text, w_publications * 3.0)

    # Zotero library (decay slightly by recency)
    for idx, item in enumerate(zotero_items[:120]):
        recency = 1.0 if idx < 30 else (0.7 if idx < 70 else 0.4)
        z_text = " ".join(
            [
                item.get("title", ""),
                " ".join(item.get("collections") or []),
                " ".join(item.get("tags") or []),
                (item.get("abstract") or "")[:300],
            ]
        )
        _add_terms(z_text, w_zotero * recency * 0.25)

    return scores


def _lexical_score(paper: dict[str, Any], term_weights: Counter[str]) -> float:
    if not term_weights:
        return 0.0
    title_toks = set(_tokenize(paper.get("title", "")))
    abs_toks = set(_tokenize(paper.get("abstract", "")))
    score = 0.0
    for tok in title_toks:
        score += term_weights.get(tok, 0.0) * 2.5
    for tok in abs_toks:
        score += term_weights.get(tok, 0.0)
    return round(score, 4)


def _fetch_tier3_candidates(
    client: httpx.Client,
    max_items: int = 20,
    sources: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch cross-field high-signal landmark/trending papers from external feeds."""
    enabled_sources = (
        {str(s).strip() for s in sources if str(s).strip()}
        if sources is not None
        else {"huggingface_daily", "alphaxiv_trending"}
    )
    if not enabled_sources:
        return []

    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1. HuggingFace Daily Papers (curated + community upvoted)
    if "huggingface_daily" in enabled_sources:
        try:
            resp = client.get("https://huggingface.co/api/daily_papers", timeout=15.0)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    for entry in data:
                        paper = entry.get("paper") or {}
                        arxiv_id = _extract_id(str(paper.get("id") or ""))
                        if not arxiv_id or arxiv_id in seen:
                            continue
                        seen.add(arxiv_id)
                        upvotes = int(paper.get("upvotes") or 0)
                        title = _clean_text(paper.get("title") or entry.get("title"))
                        abstract = _clean_text(paper.get("summary") or entry.get("summary"))
                        authors = [
                            a.get("name", "")
                            for a in (paper.get("authors") or [])[:6]
                            if isinstance(a, dict) and a.get("name")
                        ]
                        candidates.append(
                            {
                                "arxiv_id": arxiv_id,
                                "title": title,
                                "abstract": abstract[:700],
                                "authors": authors,
                                "categories": ["cross-field / AI-ML"],
                                "primary_category": "cs.AI/ML",
                                "signal_source": "HuggingFace Daily Papers",
                                "upvotes": upvotes,
                                "arxiv_url": f"https://arxiv.org/abs/{arxiv_id}",
                                "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}",
                            }
                        )
        except Exception:
            pass

    # 2. AlphaXiv trending / hot papers (best-effort)
    if "alphaxiv_trending" in enabled_sources:
        try:
            resp = client.get(
                "https://api.alphaxiv.org/papers/v3/feed",
                params={"sort": "Hot", "pageSize": 15},
                timeout=12.0,
            )
            if resp.status_code == 200:
                payload = resp.json()
                items = payload.get("papers") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
                for entry in items or []:
                    if not isinstance(entry, dict):
                        continue
                    arxiv_id = _extract_id(str(entry.get("universal_paper_id") or entry.get("id") or ""))
                    if not arxiv_id or arxiv_id in seen:
                        continue
                    seen.add(arxiv_id)
                    votes = int(entry.get("metrics", {}).get("public_total_votes", 0) or entry.get("upvotes", 0) or 0)
                    candidates.append(
                        {
                            "arxiv_id": arxiv_id,
                            "title": _clean_text(entry.get("title")),
                            "abstract": _clean_text(entry.get("abstract") or entry.get("summary"))[:700],
                            "authors": [str(a) for a in (entry.get("authors") or [])[:6]],
                            "categories": entry.get("topics") or ["cross-field"],
                            "primary_category": (entry.get("topics") or ["cross-field"])[0],
                            "signal_source": "alphaXiv Hot",
                            "upvotes": votes,
                            "arxiv_url": f"https://arxiv.org/abs/{arxiv_id}",
                            "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}",
                        }
                    )
        except Exception:
            pass

    candidates.sort(key=lambda x: x.get("upvotes", 0), reverse=True)
    return candidates[:max_items]


def fetch_daily_candidates(
    config: dict[str, Any],
    zotero_items: list[dict[str, Any]],
    publications: list[dict[str, Any]],
    current_research_md: str,
    state: dict[str, Any],
    *,
    force: bool = False,
    max_tier1: int = 75,
    max_tier2: int = 50,
    max_tier3: int = 18,
) -> dict[str, Any]:
    """Fetch and pre-rank Tier 1, Tier 2, and Tier 3 candidate papers."""
    arxiv_cfg = config.get("arxiv") or {}
    primary_cats = list(arxiv_cfg.get("primary_categories") or ["cond-mat.str-el"])
    secondary_cats = list(arxiv_cfg.get("secondary_categories") or [])
    tier3_enabled = bool(arxiv_cfg.get("tier3_enabled", True))
    seen_ids = set(state.get("seen_arxiv_ids") or [])

    term_weights = _build_profile_term_weights(
        zotero_items,
        publications,
        current_research_md,
        config.get("weights") or {},
    )

    announcement_date: str | None = None
    tier1_map: dict[str, dict[str, Any]] = {}
    tier2_map: dict[str, dict[str, Any]] = {}
    used_fallback_api = False
    warnings: list[str] = []

    with httpx.Client(timeout=25.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        # Tier 1 from RSS
        for cat in primary_cats:
            try:
                ann_date, items = _fetch_rss_category(client, cat)
                if ann_date and not announcement_date:
                    announcement_date = ann_date
                for p in items:
                    if p.get("announce_type") == "replace":
                        continue
                    if not force and p["arxiv_id"] in seen_ids:
                        continue
                    tier1_map.setdefault(p["arxiv_id"], p)
            except Exception as exc:
                warnings.append(f"Tier1 RSS {cat}: {exc}")

        # Fallback to Atom API if RSS empty and force=True (e.g. weekend test run)
        if not tier1_map and force:
            used_fallback_api = True
            try:
                for p in _fetch_atom_recent(client, primary_cats, max_results=50):
                    tier1_map.setdefault(p["arxiv_id"], p)
            except Exception as exc:
                warnings.append(f"Tier1 Atom fallback: {exc}")

        # Tier 2 from RSS (secondary categories)
        for cat in secondary_cats:
            try:
                ann_date, items = _fetch_rss_category(client, cat)
                if ann_date and not announcement_date:
                    announcement_date = ann_date
                for p in items:
                    if p.get("announce_type") == "replace":
                        continue
                    aid = p["arxiv_id"]
                    if aid in tier1_map:
                        continue
                    if not force and aid in seen_ids:
                        continue
                    tier2_map.setdefault(aid, p)
            except Exception as exc:
                warnings.append(f"Tier2 RSS {cat}: {exc}")

        if not tier2_map and force and secondary_cats:
            used_fallback_api = True
            try:
                for p in _fetch_atom_recent(client, secondary_cats[:5], max_results=45):
                    if p["arxiv_id"] not in tier1_map:
                        tier2_map.setdefault(p["arxiv_id"], p)
            except Exception as exc:
                warnings.append(f"Tier2 Atom fallback: {exc}")

        # Tier 3 external high-signal cross-field papers
        tier3_list: list[dict[str, Any]] = []
        if tier3_enabled and max_tier3 > 0:
            raw_sources = arxiv_cfg.get("tier3_sources")
            sources_arg = list(raw_sources) if isinstance(raw_sources, list) else None
            raw_t3 = _fetch_tier3_candidates(
                client,
                max_items=max_tier3 + 10,
                sources=sources_arg,
            )
            for p in raw_t3:
                aid = p["arxiv_id"]
                if aid in tier1_map or aid in tier2_map:
                    continue
                if not force and aid in seen_ids:
                    continue
                tier3_list.append(p)
                if len(tier3_list) >= max_tier3:
                    break

    # Pre-score Tier 1 & Tier 2 with local lexical overlap to prioritize best candidates
    tier1_list = list(tier1_map.values())
    for p in tier1_list:
        p["lexical_hint_score"] = _lexical_score(p, term_weights)
        p["abstract"] = p["abstract"][:900]
    tier1_list.sort(key=lambda x: x["lexical_hint_score"], reverse=True)

    tier2_list = list(tier2_map.values())
    for p in tier2_list:
        p["lexical_hint_score"] = _lexical_score(p, term_weights)
        p["abstract"] = p["abstract"][:800]
    tier2_list.sort(key=lambda x: x["lexical_hint_score"], reverse=True)

    return {
        "announcement_date": announcement_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "used_fallback_api": used_fallback_api,
        "counts": {
            "tier1_total": len(tier1_list),
            "tier1_returned": min(len(tier1_list), max_tier1),
            "tier2_total": len(tier2_list),
            "tier2_returned": min(len(tier2_list), max_tier2),
            "tier3_returned": len(tier3_list),
        },
        "all_seen_candidate_ids": (
            [p["arxiv_id"] for p in tier1_list]
            + [p["arxiv_id"] for p in tier2_list]
        ),
        "tier1_candidates": tier1_list[:max_tier1],
        "tier2_candidates": tier2_list[:max_tier2],
        "tier3_candidates": tier3_list,
        "warnings": warnings,
    }


def fetch_paper_details(arxiv_id: str, include_html_excerpt: bool = True) -> dict[str, Any]:
    """Fetch detailed arXiv metadata and (when available) HTML text excerpt for deep Q&A."""
    clean_id = _extract_id(arxiv_id) or arxiv_id.strip()
    if not clean_id:
        return {"ok": False, "error": "Invalid arXiv ID."}

    with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        resp = client.get(
            "https://export.arxiv.org/api/query",
            params={"id_list": clean_id},
        )
        resp.raise_for_status()
        parsed = _parse_atom_feed(resp.text)
        if not parsed:
            return {"ok": False, "error": f"Paper {clean_id} not found on arXiv."}

        paper = parsed[0]
        paper["html_url"] = f"https://arxiv.org/html/{clean_id}"
        paper["ok"] = True

        if include_html_excerpt:
            try:
                h_resp = client.get(paper["html_url"], timeout=15.0)
                if h_resp.status_code == 200 and "<article" in h_resp.text.lower():
                    body = h_resp.text
                    m = re.search(r"<article[^>]*>(.*?)</article>", body, re.IGNORECASE | re.DOTALL)
                    raw_section = m.group(1) if m else body
                    # Strip script/style blocks
                    raw_section = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_section, flags=re.IGNORECASE | re.DOTALL)
                    clean_body = _clean_text(raw_section)
                    paper["full_text_excerpt"] = clean_body[:12000]
                    paper["has_html_fulltext"] = True
                else:
                    paper["has_html_fulltext"] = False
            except Exception:
                paper["has_html_fulltext"] = False

        return paper
