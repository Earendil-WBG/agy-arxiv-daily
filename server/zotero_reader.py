"""Read-only Zotero library extractor (Windows SQLite via WSL + Zotero Web API fallback)."""

from __future__ import annotations

import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import httpx

LITERATURE_TYPES = (
    "journalArticle",
    "preprint",
    "manuscript",
    "conferencePaper",
    "book",
    "bookSection",
    "thesis",
    "report",
    "document",
)

ARXIV_RE = re.compile(r"(?:arxiv[:\s/]+|abs/)(\d{4}\.\d{4,5}(?:v\d+)?)", re.IGNORECASE)

_WSL_SKIP_USERS = {"public", "default", "default user", "all users", "defaultuser0"}


def detect_default_zotero_sqlite() -> str:
    """Auto-detect Zotero's SQLite database on Linux, macOS, Windows, or WSL."""
    # 1. Native home directory (Linux / macOS / Windows)
    home_candidate = Path.home() / "Zotero" / "zotero.sqlite"
    if home_candidate.exists():
        return str(home_candidate)

    # 2. WSL -> Windows host user directories (/mnt/c/Users/*/Zotero/zotero.sqlite)
    win_users = Path("/mnt/c/Users")
    if win_users.is_dir():
        found: list[tuple[float, Path]] = []
        try:
            for user_dir in win_users.iterdir():
                if not user_dir.is_dir():
                    continue
                if user_dir.name.lower() in _WSL_SKIP_USERS:
                    continue
                candidate = user_dir / "Zotero" / "zotero.sqlite"
                if candidate.is_file():
                    try:
                        found.append((candidate.stat().st_mtime, candidate))
                    except OSError:
                        found.append((0.0, candidate))
        except OSError:
            pass
        if found:
            found.sort(key=lambda x: x[0], reverse=True)
            return str(found[0][1])

    return ""


def _extract_arxiv_id(text: str) -> str:
    if not text:
        return ""
    m = ARXIV_RE.search(text)
    return m.group(1) if m else ""


def _read_sqlite(
    sqlite_path: str,
    included_collections: list[str],
    excluded_collections: list[str],
    max_items: int,
) -> dict[str, Any]:
    src = Path(sqlite_path).expanduser()
    if not src.exists():
        return {
            "ok": False,
            "source": "sqlite",
            "path": str(src),
            "error": f"Zotero SQLite database not found at {src}",
            "collections": [],
            "items": [],
        }

    tmp_dir = Path(tempfile.mkdtemp(prefix="arxiv_daily_zotero_"))
    try:
        dst = tmp_dir / "zotero.sqlite"
        shutil.copy2(src, dst)
        for suffix in ("-wal", "-shm"):
            side = Path(str(src) + suffix)
            if side.exists():
                try:
                    shutil.copy2(side, Path(str(dst) + suffix))
                except OSError:
                    pass

        conn = sqlite3.connect(f"file:{dst}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # 1. Collections with non-deleted literature counts
        type_placeholders = ",".join("?" for _ in LITERATURE_TYPES)
        collections_rows = cur.execute(
            f"""
            SELECT c.collectionID, c.collectionName, c.parentCollectionID,
                   COUNT(DISTINCT ci.itemID) AS itemCount
            FROM collections c
            LEFT JOIN collectionItems ci ON c.collectionID = ci.collectionID
            LEFT JOIN items i ON ci.itemID = i.itemID
            LEFT JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            WHERE (i.itemID IS NULL OR (
                i.itemID NOT IN (SELECT itemID FROM deletedItems)
                AND it.typeName IN ({type_placeholders})
            ))
            GROUP BY c.collectionID, c.collectionName, c.parentCollectionID
            ORDER BY c.collectionName COLLATE NOCASE
            """,
            LITERATURE_TYPES,
        ).fetchall()

        collections = [
            {
                "id": r["collectionID"],
                "name": r["collectionName"],
                "parent_id": r["parentCollectionID"],
                "count": r["itemCount"],
            }
            for r in collections_rows
        ]

        # 2. Item -> collection names map
        item_col_rows = cur.execute(
            """
            SELECT ci.itemID, c.collectionName
            FROM collectionItems ci
            JOIN collections c ON ci.collectionID = c.collectionID
            """
        ).fetchall()
        item_collections: dict[int, list[str]] = {}
        for r in item_col_rows:
            item_collections.setdefault(r["itemID"], []).append(r["collectionName"])

        # 3. Item -> tags map
        item_tag_rows = cur.execute(
            """
            SELECT it.itemID, t.name
            FROM itemTags it
            JOIN tags t ON it.tagID = t.tagID
            """
        ).fetchall()
        item_tags: dict[int, list[str]] = {}
        for r in item_tag_rows:
            item_tags.setdefault(r["itemID"], []).append(r["name"])

        # 4. Item -> creators (first 5 authors)
        creator_rows = cur.execute(
            """
            SELECT ic.itemID, c.firstName, c.lastName, ic.orderIndex
            FROM itemCreators ic
            JOIN creators c ON ic.creatorID = c.creatorID
            ORDER BY ic.itemID, ic.orderIndex
            """
        ).fetchall()
        item_authors: dict[int, list[str]] = {}
        for r in creator_rows:
            authors = item_authors.setdefault(r["itemID"], [])
            if len(authors) < 6:
                full = f"{r['firstName'] or ''} {r['lastName'] or ''}".strip()
                if full:
                    authors.append(full)

        # 5. Fetch literature items ordered by dateAdded DESC
        item_rows = cur.execute(
            f"""
            SELECT i.itemID, i.key, i.dateAdded, i.dateModified, it.typeName
            FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            WHERE i.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND it.typeName IN ({type_placeholders})
            ORDER BY i.dateAdded DESC
            """,
            LITERATURE_TYPES,
        ).fetchall()

        # 6. Fetch metadata fields (title, abstractNote, date, DOI, url, extra, publicationTitle)
        target_fields = (
            "title",
            "abstractNote",
            "date",
            "DOI",
            "url",
            "extra",
            "publicationTitle",
        )
        f_placeholders = ",".join("?" for _ in target_fields)
        field_rows = cur.execute(
            f"""
            SELECT id.itemID, f.fieldName, idv.value
            FROM itemData id
            JOIN fields f ON id.fieldID = f.fieldID
            JOIN itemDataValues idv ON id.valueID = idv.valueID
            WHERE f.fieldName IN ({f_placeholders})
            """,
            target_fields,
        ).fetchall()
        item_fields: dict[int, dict[str, str]] = {}
        for r in field_rows:
            item_fields.setdefault(r["itemID"], {})[r["fieldName"]] = r["value"] or ""

        conn.close()

        inc_set = {c.strip().lower() for c in included_collections if c.strip()}
        exc_set = {c.strip().lower() for c in excluded_collections if c.strip()}

        total_literature = len(item_rows)
        filtered_items: list[dict[str, Any]] = []
        for r in item_rows:
            iid = r["itemID"]
            fields = item_fields.get(iid, {})
            title = fields.get("title", "").strip()
            if not title:
                continue

            cols = item_collections.get(iid, [])
            cols_lower = {c.lower() for c in cols}

            if inc_set and not (cols_lower & inc_set):
                continue
            if exc_set and cols_lower and cols_lower.issubset(exc_set):
                # Skip items that ONLY live in excluded collections (e.g. "Daily arxiv")
                continue

            abstract = fields.get("abstractNote", "").strip()
            if len(abstract) > 600:
                abstract = abstract[:600].rstrip() + "..."

            arxiv_id = _extract_arxiv_id(
                " ".join(
                    [
                        fields.get("extra", ""),
                        fields.get("url", ""),
                        fields.get("DOI", ""),
                    ]
                )
            )

            filtered_items.append(
                {
                    "key": r["key"],
                    "type": r["typeName"],
                    "title": title,
                    "authors": item_authors.get(iid, []),
                    "date": fields.get("date", ""),
                    "date_added": r["dateAdded"],
                    "venue": fields.get("publicationTitle", ""),
                    "doi": fields.get("DOI", ""),
                    "arxiv_id": arxiv_id,
                    "collections": cols,
                    "tags": item_tags.get(iid, [])[:10],
                    "abstract": abstract,
                }
            )
            if len(filtered_items) >= max_items:
                break

        return {
            "ok": True,
            "source": "sqlite",
            "path": str(src),
            "total_literature_count": total_literature,
            "returned_count": len(filtered_items),
            "collections": collections,
            "items": filtered_items,
        }
    except Exception as exc:
        return {
            "ok": False,
            "source": "sqlite",
            "path": str(src),
            "error": f"Failed to read Zotero SQLite: {exc}",
            "collections": [],
            "items": [],
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _read_web_api(
    user_id: str,
    api_key: str,
    included_collections: list[str],
    excluded_collections: list[str],
    max_items: int,
) -> dict[str, Any]:
    if not user_id or not api_key:
        return {
            "ok": False,
            "source": "api",
            "error": "Zotero Web API credentials (api_user_id and api_key) are not configured.",
            "collections": [],
            "items": [],
        }

    headers = {
        "Zotero-API-Key": api_key,
        "Zotero-API-Version": "3",
    }
    base = f"https://api.zotero.org/users/{user_id}"

    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            col_resp = client.get(f"{base}/collections", params={"limit": 100})
            col_resp.raise_for_status()
            col_map: dict[str, str] = {}
            collections: list[dict[str, Any]] = []
            for entry in col_resp.json():
                data = entry.get("data", {})
                key = data.get("key", "")
                name = data.get("name", "")
                if key and name:
                    col_map[key] = name
                    collections.append(
                        {
                            "id": key,
                            "name": name,
                            "parent_id": data.get("parentCollection") or None,
                            "count": entry.get("meta", {}).get("numItems", 0),
                        }
                    )

            items_resp = client.get(
                f"{base}/items/top",
                params={"limit": min(max_items, 100), "sort": "dateAdded", "direction": "desc"},
            )
            items_resp.raise_for_status()

            inc_set = {c.strip().lower() for c in included_collections if c.strip()}
            exc_set = {c.strip().lower() for c in excluded_collections if c.strip()}

            items: list[dict[str, Any]] = []
            for entry in items_resp.json():
                data = entry.get("data", {})
                item_type = data.get("itemType", "")
                if item_type not in LITERATURE_TYPES:
                    continue
                title = str(data.get("title", "")).strip()
                if not title:
                    continue
                cols = [col_map[k] for k in data.get("collections", []) if k in col_map]
                cols_lower = {c.lower() for c in cols}
                if inc_set and not (cols_lower & inc_set):
                    continue
                if exc_set and cols_lower and cols_lower.issubset(exc_set):
                    continue
                abstract = str(data.get("abstractNote", "")).strip()
                if len(abstract) > 600:
                    abstract = abstract[:600].rstrip() + "..."
                creators = [
                    f"{c.get('firstName', '')} {c.get('lastName', '')}".strip()
                    for c in data.get("creators", [])[:6]
                ]
                items.append(
                    {
                        "key": data.get("key", ""),
                        "type": item_type,
                        "title": title,
                        "authors": [a for a in creators if a],
                        "date": data.get("date", ""),
                        "date_added": data.get("dateAdded", ""),
                        "venue": data.get("publicationTitle", ""),
                        "doi": data.get("DOI", ""),
                        "arxiv_id": _extract_arxiv_id(
                            f"{data.get('extra', '')} {data.get('url', '')}"
                        ),
                        "collections": cols,
                        "tags": [t.get("tag", "") for t in data.get("tags", [])[:10]],
                        "abstract": abstract,
                    }
                )

            return {
                "ok": True,
                "source": "api",
                "total_literature_count": len(items),
                "returned_count": len(items),
                "collections": collections,
                "items": items,
            }
    except Exception as exc:
        return {
            "ok": False,
            "source": "api",
            "error": f"Failed to query Zotero Web API: {exc}",
            "collections": [],
            "items": [],
        }


def read_zotero_library(zotero_cfg: dict[str, Any]) -> dict[str, Any]:
    mode = str(zotero_cfg.get("mode", "auto")).lower()
    if mode == "disabled":
        return {
            "ok": True,
            "source": "disabled",
            "total_literature_count": 0,
            "returned_count": 0,
            "collections": [],
            "items": [],
        }

    sqlite_path = str(zotero_cfg.get("sqlite_path") or "").strip()
    if not sqlite_path:
        sqlite_path = detect_default_zotero_sqlite()
    filter_mode = str(zotero_cfg.get("filter_mode") or "").strip().lower()
    if filter_mode == "include":
        inc = list(zotero_cfg.get("included_collections") or [])
        exc = []
    elif filter_mode == "exclude":
        inc = []
        exc = list(zotero_cfg.get("excluded_collections") or [])
    else:
        inc = list(zotero_cfg.get("included_collections") or [])
        exc = list(zotero_cfg.get("excluded_collections") or [])
    max_items = int(zotero_cfg.get("max_items") or 150)

    if mode in ("auto", "sqlite"):
        if sqlite_path:
            res = _read_sqlite(sqlite_path, inc, exc, max_items)
            if res["ok"] or mode == "sqlite":
                return res
        elif mode == "sqlite":
            return {
                "ok": False,
                "source": "sqlite",
                "error": "Could not auto-detect zotero.sqlite. Please set sqlite_path in Settings.",
                "collections": [],
                "items": [],
            }

    # Fallback to Zotero Web API
    api_res = _read_web_api(
        str(zotero_cfg.get("api_user_id", "")),
        str(zotero_cfg.get("api_key", "")),
        inc,
        exc,
        max_items,
    )
    if api_res["ok"]:
        return api_res

    return {
        "ok": False,
        "source": "none",
        "error": (
            f"SQLite unavailable ({sqlite_path}) and Zotero Web API not configured. "
            f"Details: {api_res.get('error', '')}"
        ),
        "collections": [],
        "items": [],
    }
