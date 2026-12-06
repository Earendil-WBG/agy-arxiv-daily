"""Core unit tests for storage, Zotero SQLite reader, and arXiv feed parsers."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import httpx

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from arxiv_fetcher import (  # noqa: E402
    _build_profile_term_weights,
    _fetch_tier3_candidates,
    _lexical_score,
    _parse_atom_feed,
    _parse_rss_feed,
    check_arxiv_updates,
    fetch_daily_candidates,
)
from arxiv_time import (  # noqa: E402
    announcement_meta,
    latest_arxiv_announcement_date,
    parse_rss_pubdate_to_announcement,
    submission_window_utc,
)
from storage import (  # noqa: E402
    Storage,
    build_cron_spec,
    get_automation_status,
    sync_automation_sidecar,
)
from updater import (  # noqa: E402
    apply_plugin_update,
    check_for_updates,
    get_cached_update_status,
    is_newer_version,
    parse_semver,
)
from usage_tracker import collect_digest_token_usage  # noqa: E402
from zotero_reader import read_zotero_library  # noqa: E402


class TestStorage(unittest.TestCase):
    def test_profile_and_digest_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(tmp, brain_dir=Path(tmp) / "brain")
            cfg = st.get_config()
            self.assertEqual(
                set(cfg["weights"].keys()),
                {"zotero", "publications", "current_research"},
            )
            self.assertAlmostEqual(cfg["weights"]["zotero"], 0.25)
            self.assertAlmostEqual(cfg["weights"]["publications"], 0.25)
            self.assertAlmostEqual(cfg["weights"]["current_research"], 0.50)

            pubs = st.save_publications(
                [
                    {
                        "title": "Topological Magnons in Kitaev Magnets",
                        "year": "2025",
                        "venue": "PRB",
                        "keywords": ["Kitaev", "magnon"],
                    }
                ]
            )
            self.assertEqual(len(pubs), 1)

            digest = {
                "date": "2026-12-04",
                "briefing": "Test briefing",
                "tiers": {
                    "tier1": [
                        {
                            "arxiv_id": "2612.00001",
                            "title": "Sample Paper",
                            "tldr": "Short summary",
                        }
                    ],
                    "tier2": [],
                    "tier3": [],
                },
                "seen_candidate_ids": ["2612.00001", "2612.00002"],
            }
            saved = st.save_digest(digest, mark_seen=True)
            self.assertEqual(saved["stats"]["tier1_count"], 1)
            self.assertIn("2612.00002", st.get_state()["seen_arxiv_ids"])

            # Bookmark + feedback persist across digest regeneration
            st.update_paper_interaction("2026-12-04", "2612.00001", bookmarked=True, feedback="up")
            self.assertEqual(len(st.list_bookmarked_papers()), 1)

            st.save_digest(digest, mark_seen=False)
            reloaded = st.get_digest("2026-12-04")
            assert reloaded is not None
            self.assertTrue(reloaded["tiers"]["tier1"][0]["bookmarked"])
            self.assertEqual(reloaded["tiers"]["tier1"][0]["feedback"], "up")

    def test_config_normalization_and_reset_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(tmp)
            default_cfg = st.get_config()
            self.assertEqual(default_cfg["models"], {"digest_model": "", "qa_model": ""})
            self.assertEqual(default_cfg["automation"]["timezone"], "")
            self.assertNotIn("default_model", default_cfg["automation"])

            saved = st.save_config(
                {
                    "zotero": {"max_items": 99999, "filter_mode": "invalid_mode"},
                    "arxiv": {
                        "primary_categories": [],
                        "candidate_pool": {"max_tier1": 5000, "max_tier2": 2, "max_tier3": -3},
                    },
                    "output": {
                        "briefing_words_min": 500,
                        "briefing_words_max": 100,
                        "max_tier1_papers": 99,
                    },
                    "models": {
                        "digest_model": "flash_lite",
                        "qa_model": "gemini-3.8-flash-high",
                    },
                    "automation": {
                        "schedule_time": "bad-time",
                        "timezone": "",
                    },
                }
            )
            self.assertEqual(saved["zotero"]["max_items"], 1000)
            self.assertEqual(saved["zotero"]["filter_mode"], "exclude")
            self.assertEqual(saved["arxiv"]["primary_categories"], ["cond-mat.str-el"])
            self.assertEqual(saved["arxiv"]["candidate_pool"]["max_tier1"], 300)
            self.assertEqual(saved["arxiv"]["candidate_pool"]["max_tier2"], 10)
            self.assertEqual(saved["arxiv"]["candidate_pool"]["max_tier3"], 0)
            self.assertEqual(saved["output"]["briefing_words_min"], 500)
            self.assertEqual(saved["output"]["briefing_words_max"], 500)
            self.assertEqual(saved["output"]["max_tier1_papers"], 30)
            self.assertEqual(saved["models"]["digest_model"], "flash_lite")
            self.assertEqual(saved["models"]["qa_model"], "gemini-3.8-flash-high")
            self.assertEqual(saved["automation"]["schedule_time"], "16:00")
            self.assertEqual(saved["automation"]["timezone"], "")

            # Invalid model IDs (spaces or leading hyphen) and whitespace timezone sanitize to ""
            sanitized = st.save_config(
                {
                    "models": {
                        "digest_model": "--bad-flag",
                        "qa_model": "bad model name",
                    },
                    "automation": {
                        "timezone": "Asia/Shanghai extra",
                    },
                }
            )
            self.assertEqual(sanitized["models"]["digest_model"], "")
            self.assertEqual(sanitized["models"]["qa_model"], "")
            self.assertEqual(sanitized["automation"]["timezone"], "")

            # Legacy save_config patch migration from automation.default_model
            migrated_patch = st.save_config({"automation": {"default_model": "flash"}})
            self.assertEqual(migrated_patch["models"]["digest_model"], "flash")
            self.assertEqual(migrated_patch["models"]["qa_model"], "flash")
            self.assertNotIn("default_model", migrated_patch["automation"])

            st.update_state(announcement_date="2026-12-04", new_seen_ids=["2612.00001", "2612.00002"])
            after_lock = st.reset_state(clear_seen_ids=False, clear_last_announcement=True)
            self.assertIsNone(after_lock["last_announcement_date"])
            self.assertEqual(len(after_lock["seen_arxiv_ids"]), 2)

            after_full = st.reset_state(clear_seen_ids=True, clear_last_announcement=True)
            self.assertIsNone(after_full["last_announcement_date"])
            self.assertEqual(after_full["seen_arxiv_ids"], [])

    def test_legacy_config_migration_from_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(tmp)
            st.config_path.write_text(
                json.dumps(
                    {
                        "automation": {
                            "default_model": "pro",
                            "schedule_time": "09:15",
                            "timezone": "",
                            "weekdays_only": True,
                        }
                    }
                ),
                encoding="utf-8",
            )
            loaded = st.get_config()
            self.assertEqual(loaded["models"]["digest_model"], "pro")
            self.assertEqual(loaded["models"]["qa_model"], "pro")
            self.assertNotIn("default_model", loaded["automation"])
            self.assertEqual(loaded["automation"]["schedule_time"], "09:15")
            self.assertEqual(loaded["automation"]["timezone"], "")
            self.assertTrue(loaded["automation"]["weekdays_only"])

    def test_sync_automation_sidecar_and_template(self) -> None:
        self.assertEqual(build_cron_spec("16:00", "", False), "0 16 * * *")
        self.assertEqual(build_cron_spec("16:00", "", True), "0 16 * * 1-5")
        self.assertEqual(
            build_cron_spec("08:30", "Asia/Shanghai", False),
            "CRON_TZ=Asia/Shanghai 30 8 * * *",
        )

        with tempfile.TemporaryDirectory() as tmp:
            sidecar_path = Path(tmp) / "sidecar.json"
            status_before = get_automation_status(sidecar_path)
            self.assertFalse(status_before["installed"])
            self.assertIsNone(status_before["model"])

            # Local timezone (bare 5-field cron) + host default model (no --model= flag)
            status_local = sync_automation_sidecar(
                {
                    "schedule_time": "16:00",
                    "timezone": "",
                    "weekdays_only": False,
                },
                plugin_root=SERVER_DIR.parent,
                digest_model="",
                sidecar_path=sidecar_path,
            )
            self.assertTrue(status_local["installed"])
            self.assertEqual(status_local["cron_expr"], "0 16 * * *")
            self.assertIsNone(status_local["model"])
            raw_local = json.loads(sidecar_path.read_text(encoding="utf-8"))
            self.assertEqual(raw_local["args"][:4], ["0 16 * * *", "agentapi", "new-conversation", "--"])
            self.assertIn("(local time)", raw_local["description"])

            # Local timezone weekdays + preset model "pro"
            status_pro = sync_automation_sidecar(
                {
                    "schedule_time": "16:00",
                    "timezone": "",
                    "weekdays_only": True,
                },
                plugin_root=SERVER_DIR.parent,
                digest_model="pro",
                sidecar_path=sidecar_path,
            )
            self.assertEqual(status_pro["cron_expr"], "0 16 * * 1-5")
            self.assertEqual(status_pro["model"], "pro")
            raw_pro = json.loads(sidecar_path.read_text(encoding="utf-8"))
            self.assertEqual(
                raw_pro["args"][:5],
                ["0 16 * * 1-5", "agentapi", "new-conversation", "--model=pro", "--"],
            )

            # Fixed timezone + custom model ID
            status_fixed = sync_automation_sidecar(
                {
                    "schedule_time": "20:05",
                    "timezone": "America/New_York",
                    "weekdays_only": True,
                },
                plugin_root=SERVER_DIR.parent,
                digest_model="gemini-3.8-flash-high",
                sidecar_path=sidecar_path,
            )
            self.assertTrue(status_fixed["installed"])
            self.assertEqual(status_fixed["cron_expr"], "CRON_TZ=America/New_York 5 20 * * 1-5")
            self.assertEqual(status_fixed["model"], "gemini-3.8-flash-high")
            raw_fixed = json.loads(sidecar_path.read_text(encoding="utf-8"))
            self.assertEqual(raw_fixed["builtin"], "schedule")
            self.assertEqual(raw_fixed["restart_policy"], "always")
            self.assertEqual(
                raw_fixed["args"][:5],
                [
                    "CRON_TZ=America/New_York 5 20 * * 1-5",
                    "agentapi",
                    "new-conversation",
                    "--model=gemini-3.8-flash-high",
                    "--",
                ],
            )

        template_path = SERVER_DIR.parent / "examples" / "sidecar.template.json"
        template_data = json.loads(template_path.read_text(encoding="utf-8"))
        self.assertEqual(template_data["args"][0], "0 16 * * *")


class TestZoteroReader(unittest.TestCase):
    def test_reads_mock_zotero_sqlite_and_excludes_collections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "zotero.sqlite"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
                CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, key TEXT, dateAdded TEXT, dateModified TEXT);
                CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
                CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
                CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
                CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
                CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INTEGER);
                CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
                CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);
                CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT);
                CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, orderIndex INTEGER);

                INSERT INTO itemTypes VALUES (1, 'journalArticle'), (2, 'attachment');
                INSERT INTO items VALUES
                  (10, 1, 'KEY1', '2026-12-01 10:00:00', '2026-12-01 10:00:00'),
                  (11, 1, 'KEY2', '2026-12-02 10:00:00', '2026-12-02 10:00:00'),
                  (12, 2, 'KEY3', '2026-12-03 10:00:00', '2026-12-03 10:00:00'),
                  (13, 1, 'KEY4', '2026-12-04 10:00:00', '2026-12-04 10:00:00');
                INSERT INTO deletedItems VALUES (13);

                INSERT INTO fields VALUES (1, 'title'), (2, 'abstractNote'), (3, 'extra');
                INSERT INTO itemDataValues VALUES
                  (1, 'Altermagnetic Spin Splitting'),
                  (2, 'Study of altermagnetism.'),
                  (3, 'arXiv:2612.12345'),
                  (4, 'Music Theory Essay');
                INSERT INTO itemData VALUES
                  (10, 1, 1), (10, 2, 2), (10, 3, 3),
                  (11, 1, 4);

                INSERT INTO collections VALUES (1, 'Altermagnetism', NULL), (2, 'Music', NULL);
                INSERT INTO collectionItems VALUES (1, 10), (2, 11);
                INSERT INTO creators VALUES (1, 'Jane', 'Doe');
                INSERT INTO itemCreators VALUES (10, 1, 0);
                """
            )
            conn.commit()
            conn.close()

            res = read_zotero_library(
                {
                    "mode": "sqlite",
                    "sqlite_path": str(db_path),
                    "excluded_collections": ["Music"],
                    "max_items": 50,
                }
            )
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["items"]), 1)
            self.assertEqual(res["items"][0]["title"], "Altermagnetic Spin Splitting")
            self.assertEqual(res["items"][0]["arxiv_id"], "2612.12345")
            self.assertEqual(res["items"][0]["authors"], ["Jane Doe"])

    def test_zotero_include_vs_exclude_filter_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "zotero.sqlite"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
                CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, key TEXT, dateAdded TEXT, dateModified TEXT);
                CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
                CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
                CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
                CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
                CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INTEGER);
                CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
                CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);
                CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT);
                CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, orderIndex INTEGER);

                INSERT INTO itemTypes VALUES (1, 'journalArticle');
                INSERT INTO items VALUES
                  (10, 1, 'KEY1', '2026-12-01 10:00:00', '2026-12-01 10:00:00'),
                  (11, 1, 'KEY2', '2026-12-02 10:00:00', '2026-12-02 10:00:00');
                INSERT INTO fields VALUES (1, 'title');
                INSERT INTO itemDataValues VALUES (1, 'Paper In Physics'), (2, 'Paper In Music');
                INSERT INTO itemData VALUES (10, 1, 1), (11, 1, 2);
                INSERT INTO collections VALUES (1, 'Physics', NULL), (2, 'Music', NULL);
                INSERT INTO collectionItems VALUES (1, 10), (2, 11);
                """
            )
            conn.commit()
            conn.close()

            inc_res = read_zotero_library(
                {
                    "mode": "sqlite",
                    "sqlite_path": str(db_path),
                    "filter_mode": "include",
                    "included_collections": ["Physics"],
                    "excluded_collections": ["Physics"],  # ignored in include mode
                    "max_items": 50,
                }
            )
            self.assertTrue(inc_res["ok"])
            self.assertEqual([it["title"] for it in inc_res["items"]], ["Paper In Physics"])

            exc_res = read_zotero_library(
                {
                    "mode": "sqlite",
                    "sqlite_path": str(db_path),
                    "filter_mode": "exclude",
                    "included_collections": ["Music"],  # ignored in exclude mode
                    "excluded_collections": ["Music"],
                    "max_items": 50,
                }
            )
            self.assertTrue(exc_res["ok"])
            self.assertEqual([it["title"] for it in exc_res["items"]], ["Paper In Physics"])


class TestArxivParsers(unittest.TestCase):
    def test_parse_rss_and_lexical_scoring(self) -> None:
        sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <channel>
            <pubDate>Fri, 04 Dec 2026 05:00:00 GMT</pubDate>
            <item>
              <title>Chiral Spin Liquid on the Triangular Lattice</title>
              <link>https://arxiv.org/abs/2612.09999</link>
              <description>arXiv:2612.09999 Announce Type: new Abstract: We study a frustrated Kitaev spin liquid.</description>
              <dc:creator>Alice Smith, Bob Jones</dc:creator>
              <category>cond-mat.str-el</category>
              <arxiv:announce_type>new</arxiv:announce_type>
            </item>
          </channel>
        </rss>
        """
        ann_date, papers = _parse_rss_feed(sample_rss, "cond-mat.str-el")
        # Fri, 04 Dec 2026 05:00:00 GMT == Fri 00:00 EST -> Thursday 2026-12-03 8pm (UTC-5) announcement
        self.assertEqual(ann_date, "2026-12-03")
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0]["arxiv_id"], "2612.09999")
        self.assertEqual(papers[0]["announce_type"], "new")

        weights = _build_profile_term_weights(
            [], [], "Kitaev spin liquid on triangular lattice", {"current_research": 1.0}
        )
        self.assertGreater(_lexical_score(papers[0], weights), 0.0)

    def test_parse_atom(self) -> None:
        sample_atom = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>http://arxiv.org/abs/2612.08888v1</id>
            <published>2026-12-04T00:00:00Z</published>
            <title>Test Atom Paper</title>
            <summary>Summary text.</summary>
            <author><name>Carl Gauss</name></author>
            <arxiv:primary_category term="cond-mat.str-el" />
            <category term="cond-mat.str-el" />
          </entry>
        </feed>
        """
        papers = _parse_atom_feed(sample_atom)
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0]["arxiv_id"], "2612.08888")

    def test_tier3_empty_sources_skips_fetch(self) -> None:
        mock_client = MagicMock()
        res = _fetch_tier3_candidates(mock_client, max_items=10, sources=[])
        self.assertEqual(res, [])
        mock_client.get.assert_not_called()


class TestUsageTracker(unittest.TestCase):
    @staticmethod
    def _write_transcript(brain_dir: Path, cid: str, lines: list[dict[str, object]]) -> Path:
        log_path = brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "\n".join(json.dumps(item) for item in lines) + "\n",
            encoding="utf-8",
        )
        return log_path

    def test_token_usage_single_and_multi_turn_scoping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            cid = "conv-12345678"
            self._write_transcript(
                brain,
                cid,
                [
                    # Earlier unrelated turn in the same conversation (should be excluded)
                    {"step_index": 0, "type": "USER_INPUT", "content": "hello"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 5000,
                        "cache_read_tokens": 0,
                        "output_tokens": 300,
                    },
                    # Digest generation turn
                    {"step_index": 2, "type": "USER_INPUT", "content": "run digest"},
                    {
                        "step_index": 3,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 12000,
                        "cache_read_tokens": 0,
                        "output_tokens": 200,
                        "tool_calls": [{"name": "fetch_daily_candidates", "args": "{}"}],
                    },
                    {
                        "step_index": 4,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 3500,
                        "cache_read_tokens": 12200,
                        "output_tokens": 1500,
                        "tool_calls": [{"name": "save_daily_digest", "args": "{}"}],
                    },
                ],
            )
            usage = collect_digest_token_usage(conversation_id=cid, brain_dir=brain)
            assert usage is not None
            self.assertEqual(usage["conversation_id"], cid)
            self.assertEqual(usage["primary_model"], "gemini-4-neon-high")
            self.assertEqual(usage["steps"], 2)
            # input_tokens is uncached input only (not subtracted by cache_read_tokens)
            self.assertEqual(usage["input_tokens"], 15500)
            self.assertEqual(usage["cache_read_tokens"], 12200)
            self.assertEqual(usage["output_tokens"], 1700)
            self.assertEqual(usage["total_tokens"], 29400)
            self.assertFalse(usage["input_includes_cache"])

    def test_token_usage_multi_model_and_auto_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            # Reject path-traversal conversation_id safely
            self.assertIsNone(collect_digest_token_usage(conversation_id="../etc", brain_dir=brain))

            # Unrelated recent transcript (no digest tools)
            self._write_transcript(
                brain,
                "unrelated-99999999",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "fix bug"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-flash",
                        "input_tokens": 1000,
                        "cache_read_tokens": 0,
                        "output_tokens": 100,
                        "tool_calls": [{"name": "run_command", "args": "{}"}],
                    },
                ],
            )

            # Digest transcript using call_mcp_tool and multiple models
            digest_cid = "digest-87654321"
            self._write_transcript(
                brain,
                digest_cid,
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "Mode 1"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-flash",
                        "input_tokens": 8000,
                        "cache_read_tokens": 0,
                        "output_tokens": 400,
                        "tool_calls": [
                            {
                                "name": "call_mcp_tool",
                                "args": '{"ToolName":"fetch_daily_candidates"}',
                            }
                        ],
                    },
                    {
                        "step_index": 2,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 14000,
                        "cache_read_tokens": 8400,
                        "output_tokens": 2200,
                        "tool_calls": [
                            {
                                "name": "call_mcp_tool",
                                "args": '{"ToolName":"save_daily_digest"}',
                            }
                        ],
                    },
                ],
            )

            usage = collect_digest_token_usage(brain_dir=brain, max_age_seconds=300)
            assert usage is not None
            self.assertEqual(usage["conversation_id"], digest_cid)
            self.assertEqual(usage["primary_model"], "gemini-4-neon-high")
            self.assertEqual(usage["models"], ["gemini-4-flash", "gemini-4-neon-high"])
            self.assertEqual(usage["input_tokens"], 22000)
            self.assertEqual(usage["cache_read_tokens"], 8400)
            self.assertEqual(usage["output_tokens"], 2600)
            self.assertEqual(usage["by_model"]["gemini-4-flash"]["steps"], 1)
            self.assertEqual(usage["by_model"]["gemini-4-neon-high"]["steps"], 1)

    def test_save_digest_preserves_token_usage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(tmp)
            token_usage = {
                "source": "antigravity_transcript",
                "conversation_id": "conv-12345678",
                "primary_model": "gemini-4-flash",
                "models": ["gemini-4-flash"],
                "steps": 3,
                "input_tokens": 21000,
                "cache_read_tokens": 42000,
                "output_tokens": 3100,
                "total_tokens": 66100,
                "input_includes_cache": False,
            }
            st.save_digest(
                {
                    "date": "2026-12-04",
                    "briefing": "Summary",
                    "tiers": {"tier1": [], "tier2": [], "tier3": []},
                    "stats": {"token_usage": token_usage},
                },
                mark_seen=False,
            )
            reloaded = st.get_digest("2026-12-04")
            assert reloaded is not None
            self.assertEqual(reloaded["stats"]["token_usage"], token_usage)
            self.assertEqual(reloaded["conversation_id"], "conv-12345678")

    def test_hydrate_digest_primary_db_wins_over_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            cid = "conv-primary-001"
            self._write_transcript(
                brain,
                cid,
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "run digest"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-04T23:38:05Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 99999,
                        "cache_read_tokens": 0,
                        "output_tokens": 999,
                        "tool_calls": [
                            {
                                "name": "save_daily_digest",
                                "args": {"digest": {"date": "2026-12-04"}},
                            }
                        ],
                    },
                ],
            )
            st = Storage(Path(tmp) / "data", brain_dir=brain)
            stored_usage = {
                "source": "antigravity_transcript",
                "conversation_id": cid,
                "primary_model": "gemini-4-flash",
                "models": ["gemini-4-flash"],
                "steps": 2,
                "input_tokens": 1200,
                "cache_read_tokens": 300,
                "output_tokens": 150,
                "total_tokens": 1650,
                "input_includes_cache": False,
            }
            st.save_digest(
                {
                    "date": "2026-12-04",
                    "generated_at": "2026-12-04T23:38:07+00:00",
                    "conversation_id": cid,
                    "briefing": "Primary DB wins",
                    "tiers": {"tier1": [], "tier2": [], "tier3": []},
                    "stats": {"token_usage": stored_usage},
                },
                mark_seen=False,
            )
            loaded = st.get_digest("2026-12-04")
            assert loaded is not None
            self.assertEqual(loaded["stats"]["token_usage"], stored_usage)
            self.assertEqual(loaded["conversation_id"], cid)

    def test_hydrate_legacy_digest_fallback_and_lazy_persist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            # Transcript for a different date (should be ignored despite close timestamp)
            wrong_date_path = self._write_transcript(
                brain,
                "wrong-date-11111111",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "run 12-03"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-04T23:38:06Z",
                        "model": "gemini-4-flash",
                        "input_tokens": 5000,
                        "cache_read_tokens": 0,
                        "output_tokens": 200,
                        "tool_calls": [
                            {
                                "name": "call_mcp_tool",
                                "args": '{"ToolName":"save_daily_digest","Arguments":{"digest":{"date":"2026-12-03"}}}',
                            }
                        ],
                    },
                ],
            )
            # Matching transcript where user kept chatting later (mtime > generated_at)
            target_cid = "match-digest-22222222"
            match_path = self._write_transcript(
                brain,
                target_cid,
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "Mode 1"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-04T23:37:50Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 10000,
                        "cache_read_tokens": 0,
                        "output_tokens": 300,
                        "tool_calls": [
                            {"name": "fetch_daily_candidates", "args": "{}"}
                        ],
                    },
                    {
                        "step_index": 2,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-04T23:38:05Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 4000,
                        "cache_read_tokens": 8000,
                        "output_tokens": 1100,
                        "tool_calls": [
                            {
                                "name": "save_daily_digest",
                                "args": {"digest": {"date": "2026-12-04"}},
                            }
                        ],
                    },
                    {
                        "step_index": 3,
                        "type": "GENERIC",
                        "created_at": "2026-12-04T23:38:08Z",
                        "content": "saved",
                    },
                    # Later follow-up chat in same conversation (should NOT be counted)
                    {"step_index": 4, "type": "USER_INPUT", "content": "follow-up"},
                    {
                        "step_index": 5,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-05T02:00:00Z",
                        "model": "gemini-4-flash",
                        "input_tokens": 7777,
                        "cache_read_tokens": 0,
                        "output_tokens": 777,
                    },
                ],
            )
            os.utime(wrong_date_path, (1796427486.0, 1796427486.0))
            os.utime(match_path, (1796436000.0, 1796436000.0))

            data_dir = Path(tmp) / "data"
            st = Storage(str(data_dir), brain_dir=brain)
            digest_path = st.digests_dir / "2026-12-04.json"
            digest_path.write_text(
                json.dumps(
                    {
                        "date": "2026-12-04",
                        "announcement_date": "2026-12-04",
                        "generated_at": "2026-12-04T23:38:07.384556+00:00",
                        "briefing": "Legacy digest",
                        "tiers": {"tier1": [], "tier2": [], "tier3": []},
                        "stats": {"scanned_total": 100, "tier1_count": 0, "tier2_count": 0, "tier3_count": 0},
                    }
                ),
                encoding="utf-8",
            )

            loaded = st.get_digest("2026-12-04")
            assert loaded is not None
            self.assertEqual(loaded["conversation_id"], target_cid)
            tu = loaded["stats"]["token_usage"]
            self.assertEqual(tu["conversation_id"], target_cid)
            self.assertEqual(tu["primary_model"], "gemini-4-neon-high")
            self.assertEqual(tu["steps"], 2)
            self.assertEqual(tu["input_tokens"], 14000)
            self.assertEqual(tu["cache_read_tokens"], 8000)
            self.assertEqual(tu["output_tokens"], 1400)

            # Scheme A: Verify lazy atomic persistence back to digests/<date>.json
            on_disk = json.loads(digest_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["conversation_id"], target_cid)
            self.assertEqual(on_disk["stats"]["token_usage"], tu)

            # Delete transcript and confirm data remains available from JSON primary DB
            match_path.unlink()
            reloaded = st.get_digest("2026-12-04")
            assert reloaded is not None
            self.assertEqual(reloaded["stats"]["token_usage"], tu)
            self.assertEqual(reloaded["conversation_id"], target_cid)

    def test_hydrate_explicit_cid_fallback_and_missing_transcript_stays_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            cid = "explicit-cid-33333333"
            self._write_transcript(
                brain,
                cid,
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "Mode 1"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "model": "gemini-4-flash",
                        "input_tokens": 3200,
                        "cache_read_tokens": 1800,
                        "output_tokens": 450,
                        "tool_calls": [{"name": "save_daily_digest", "args": "{}"}],
                    },
                ],
            )
            st = Storage(Path(tmp) / "data", brain_dir=brain)
            path_with_cid = st.digests_dir / "2026-12-03.json"
            path_with_cid.write_text(
                json.dumps(
                    {
                        "date": "2026-12-03",
                        "conversation_id": cid,
                        "briefing": "Has cid only",
                        "tiers": {"tier1": [], "tier2": [], "tier3": []},
                        "stats": {},
                    }
                ),
                encoding="utf-8",
            )
            loaded = st.get_digest("2026-12-03")
            assert loaded is not None
            self.assertEqual(loaded["stats"]["token_usage"]["input_tokens"], 3200)
            self.assertEqual(
                json.loads(path_with_cid.read_text(encoding="utf-8"))["stats"]["token_usage"]["output_tokens"],
                450,
            )

            # Missing transcript: leave empty and do not rewrite file
            missing_path = st.digests_dir / "2026-12-02.json"
            raw_missing = json.dumps(
                {
                    "date": "2026-12-02",
                    "generated_at": "2026-12-02T16:00:00Z",
                    "briefing": "No transcript",
                    "tiers": {"tier1": [], "tier2": [], "tier3": []},
                    "stats": {"tier1_count": 0},
                }
            )
            missing_path.write_text(raw_missing, encoding="utf-8")
            missing_loaded = st.get_digest("2026-12-02")
            assert missing_loaded is not None
            self.assertNotIn("token_usage", missing_loaded["stats"])
            self.assertNotIn("conversation_id", missing_loaded)
            self.assertEqual(missing_path.read_text(encoding="utf-8"), raw_missing)

    def test_save_digest_overwrite_preserves_interaction_without_stale_usage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            st = Storage(Path(tmp) / "data", brain_dir=brain)
            st.save_digest(
                {
                    "date": "2026-12-04",
                    "conversation_id": "old-conv-44444444",
                    "briefing": "Old run",
                    "tiers": {
                        "tier1": [{"arxiv_id": "2612.00001", "title": "Paper", "tldr": "T"}],
                        "tier2": [],
                        "tier3": [],
                    },
                    "stats": {
                        "token_usage": {
                            "conversation_id": "old-conv-44444444",
                            "primary_model": "gemini-4-flash",
                            "input_tokens": 100,
                            "cache_read_tokens": 0,
                            "output_tokens": 50,
                        }
                    },
                },
                mark_seen=False,
            )
            st.update_paper_interaction("2026-12-04", "2612.00001", bookmarked=True, feedback="down")

            # Overwrite with a new run lacking token_usage
            saved = st.save_digest(
                {
                    "date": "2026-12-04",
                    "briefing": "New run",
                    "tiers": {
                        "tier1": [{"arxiv_id": "2612.00001", "title": "Paper", "tldr": "T"}],
                        "tier2": [],
                        "tier3": [],
                    },
                    "stats": {},
                },
                mark_seen=False,
            )
            self.assertTrue(saved["tiers"]["tier1"][0]["bookmarked"])
            self.assertEqual(saved["tiers"]["tier1"][0]["feedback"], "down")
            self.assertNotIn("token_usage", saved["stats"])
            self.assertNotIn("conversation_id", saved)


class TestArxivTimeAndHistoricalFetch(unittest.TestCase):
    def test_announcement_meta_est_edt_and_dst_boundaries(self) -> None:
        winter = announcement_meta("2026-12-03")
        self.assertEqual(winter["announcement_utc_offset"], "UTC-5")
        self.assertEqual(winter["announcement_at"], "2026-12-03T20:00:00-05:00")
        self.assertEqual(winter["announcement_display"], "2026-12-03 8pm (UTC-5)")
        self.assertEqual(winter["date_option_label"], "2026-12-03 (UTC-5)")
        self.assertTrue(winter["is_announcement_day"])

        summer = announcement_meta("2026-07-01")
        self.assertEqual(summer["announcement_utc_offset"], "UTC-4")
        self.assertEqual(summer["announcement_at"], "2026-07-01T20:00:00-04:00")
        self.assertEqual(summer["announcement_display"], "2026-07-01 8pm (UTC-4)")
        self.assertEqual(summer["date_option_label"], "2026-07-01 (UTC-4)")
        self.assertTrue(summer["is_announcement_day"])

        # 2026 US DST: starts Sun 2026-03-08 02:00 ET, ends Sun 2026-11-01 02:00 ET
        spring_dst = announcement_meta("2026-03-08")
        self.assertEqual(spring_dst["announcement_utc_offset"], "UTC-4")
        fall_dst = announcement_meta("2026-11-01")
        self.assertEqual(fall_dst["announcement_utc_offset"], "UTC-5")

        friday = announcement_meta("2026-12-04")
        self.assertFalse(friday["is_announcement_day"])

    def test_rss_pubdate_mapping_and_latest_announcement(self) -> None:
        # Midnight EST -> previous evening's announcement
        self.assertEqual(
            parse_rss_pubdate_to_announcement("Fri, 04 Dec 2026 00:00:00 -0500"),
            date(2026, 12, 3),
        )
        # Midnight EDT -> previous evening's announcement (Sunday 2026-07-05)
        self.assertEqual(
            parse_rss_pubdate_to_announcement("Mon, 06 Jul 2026 00:00:00 -0400"),
            date(2026, 7, 5),
        )
        # Direct 20:00 ET pubDate stays same day
        self.assertEqual(
            parse_rss_pubdate_to_announcement("Thu, 03 Dec 2026 20:00:00 -0500"),
            date(2026, 12, 3),
        )

        # Thursday 19:59 ET -> Wednesday; Thursday 20:00 ET -> Thursday
        et = ZoneInfo("America/New_York")
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 3, 19, 59, tzinfo=et)),
            date(2026, 12, 2),
        )
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 3, 20, 0, tzinfo=et)),
            date(2026, 12, 3),
        )
        # Friday & Saturday -> Thursday; Sunday 19:59 ET -> Thursday; Sunday 20:00 ET -> Sunday
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 4, 23, 0, tzinfo=et)),
            date(2026, 12, 3),
        )
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 5, 15, 0, tzinfo=et)),
            date(2026, 12, 3),
        )
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 6, 19, 59, tzinfo=et)),
            date(2026, 12, 3),
        )
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 6, 20, 0, tzinfo=et)),
            date(2026, 12, 6),
        )
        # Asia/Shanghai morning (Fri 10:00 UTC+8 == Thu 21:00 EST) -> Thursday 2026-12-03
        sh = ZoneInfo("Asia/Shanghai")
        self.assertEqual(
            latest_arxiv_announcement_date(datetime(2026, 12, 4, 10, 0, tzinfo=sh)),
            date(2026, 12, 3),
        )

    def test_submission_windows_all_weekdays_est_and_edt(self) -> None:
        # Sun 2026-12-06 (EST) -> Thu Dec 03 14:00 EST (19:00 UTC) .. Fri Dec 04 14:00 EST (19:00 UTC)
        s_sun, e_sun = submission_window_utc(date(2026, 12, 6))
        self.assertEqual((s_sun.isoformat(), e_sun.isoformat()), ("2026-12-03T19:00:00+00:00", "2026-12-04T19:00:00+00:00"))

        # Mon 2026-12-07 (EST) -> Fri Dec 04 14:00 EST .. Mon Dec 07 14:00 EST
        s_mon, e_mon = submission_window_utc(date(2026, 12, 7))
        self.assertEqual((s_mon.isoformat(), e_mon.isoformat()), ("2026-12-04T19:00:00+00:00", "2026-12-07T19:00:00+00:00"))

        # Tue/Wed/Thu (EST)
        s_tue, e_tue = submission_window_utc(date(2026, 12, 8))
        self.assertEqual((s_tue.isoformat(), e_tue.isoformat()), ("2026-12-07T19:00:00+00:00", "2026-12-08T19:00:00+00:00"))
        s_wed, e_wed = submission_window_utc(date(2026, 12, 9))
        self.assertEqual((s_wed.isoformat(), e_wed.isoformat()), ("2026-12-08T19:00:00+00:00", "2026-12-09T19:00:00+00:00"))
        s_thu, e_thu = submission_window_utc(date(2026, 12, 10))
        self.assertEqual((s_thu.isoformat(), e_thu.isoformat()), ("2026-12-09T19:00:00+00:00", "2026-12-10T19:00:00+00:00"))

        # EDT summer day: Wed 2026-07-01 -> Tue Jun 30 14:00 EDT (18:00 UTC) .. Wed Jul 01 14:00 EDT (18:00 UTC)
        s_edt, e_edt = submission_window_utc(date(2026, 7, 1))
        self.assertEqual((s_edt.isoformat(), e_edt.isoformat()), ("2026-06-30T18:00:00+00:00", "2026-07-01T18:00:00+00:00"))

        # Fri/Sat rejected
        with self.assertRaises(ValueError):
            submission_window_utc(date(2026, 12, 4))
        with self.assertRaises(ValueError):
            submission_window_utc(date(2026, 12, 5))

    def test_historical_fetch_and_validation_with_mocked_http(self) -> None:
        # Friday / Saturday / future rejected by check_arxiv_updates & fetch_daily_candidates
        bad_fri = check_arxiv_updates(["cs.LG"], {}, force=True, target_date="2026-12-04")
        self.assertFalse(bad_fri["ok"])
        self.assertFalse(bad_fri["has_updates"])
        self.assertIn("2026-12-03", bad_fri["reason"])

        bad_future = fetch_daily_candidates(
            {"arxiv": {"primary_categories": ["cs.LG"], "secondary_categories": []}},
            [],
            [],
            "",
            {},
            force=True,
            target_date="2099-01-04",
        )
        self.assertFalse(bad_future["ok"])
        self.assertEqual(bad_future["tier1_candidates"], [])

        sample_atom = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>http://arxiv.org/abs/2611.01234v1</id>
            <published>2026-11-10T16:30:00Z</published>
            <title>Historical Paper Title</title>
            <summary>Study of quantum spin liquid.</summary>
            <author><name>Ada Lovelace</name></author>
            <arxiv:primary_category term="cond-mat.str-el" />
            <category term="cond-mat.str-el" />
          </entry>
        </feed>
        """
        hf_payload = [
            {
                "paper": {
                    "id": "2611.99999",
                    "title": "HF Landmark Paper",
                    "summary": "Landmark summary",
                    "upvotes": 88,
                    "authors": [{"name": "Alan Turing"}],
                }
            }
        ]
        captured_calls: list[tuple[str, dict[str, object] | None]] = []

        def fake_get(url: str, params: dict[str, object] | None = None, **_: object) -> MagicMock:
            captured_calls.append((url, params))
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            if "export.arxiv.org" in url:
                resp.text = sample_atom
            elif "huggingface.co" in url:
                resp.json.return_value = hf_payload
            return resp

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.get.side_effect = fake_get

        with patch("arxiv_fetcher.httpx.Client", return_value=mock_client):
            res = fetch_daily_candidates(
                {
                    "arxiv": {
                        "primary_categories": ["cond-mat.str-el"],
                        "secondary_categories": [],
                        "tier3_enabled": True,
                        "tier3_sources": ["huggingface_daily", "alphaxiv_trending"],
                    }
                },
                [],
                [],
                "quantum spin liquid",
                {"seen_arxiv_ids": ["2611.01234"]},  # should NOT be skipped for explicit target_date
                force=True,
                target_date="2026-11-10",  # Tue EST
            )

        self.assertTrue(res["ok"])
        self.assertTrue(res["historical_mode"])
        self.assertEqual(res["announcement_date"], "2026-11-10")
        self.assertEqual(res["announcement_utc_offset"], "UTC-5")
        self.assertEqual(res["announcement_display"], "2026-11-10 8pm (UTC-5)")
        self.assertEqual(len(res["tier1_candidates"]), 1)
        self.assertEqual(res["tier1_candidates"][0]["arxiv_id"], "2611.01234")
        self.assertEqual(len(res["tier3_candidates"]), 1)
        self.assertEqual(res["tier3_candidates"][0]["arxiv_id"], "2611.99999")

        # Verify exact Atom window query and HF ?date=2026-11-11 (mailing day), and NO alphaxiv call
        atom_calls = [p for u, p in captured_calls if "export.arxiv.org" in u]
        self.assertEqual(len(atom_calls), 1)
        assert atom_calls[0] is not None
        self.assertIn("submittedDate:[202611091900 TO 202611101900]", str(atom_calls[0]["search_query"]))

        hf_calls = [p for u, p in captured_calls if "huggingface.co" in u]
        self.assertEqual(hf_calls, [{"date": "2026-11-11"}])
        self.assertFalse(any("alphaxiv.org" in u for u, _ in captured_calls))

    def test_storage_backfill_preserves_cursor_and_hydrates_legacy_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(tmp)
            st.update_state(announcement_date="2026-12-03", new_seen_ids=["2612.00001"])
            # Saving an older historical date with mark_seen=True must not regress last_announcement_date
            st.update_state(announcement_date="2026-11-10", new_seen_ids=["2611.00001"])
            self.assertEqual(st.get_state()["last_announcement_date"], "2026-12-03")
            # A newer announcement date DOES advance it
            st.update_state(announcement_date="2026-12-06")
            self.assertEqual(st.get_state()["last_announcement_date"], "2026-12-06")

            # Legacy digest file without announcement_at / announcement_utc_offset gets backfilled in memory
            legacy_path = st.digests_dir / "2026-07-01.json"
            legacy_path.write_text(
                json.dumps(
                    {
                        "date": "2026-07-01",
                        "briefing": "Legacy EDT digest",
                        "tiers": {"tier1": [], "tier2": [], "tier3": []},
                        "stats": {},
                    }
                ),
                encoding="utf-8",
            )
            loaded = st.get_digest("2026-07-01")
            assert loaded is not None
            self.assertEqual(loaded["date"], "2026-07-01")
            self.assertEqual(loaded["announcement_utc_offset"], "UTC-4")
            self.assertEqual(loaded["announcement_at"], "2026-07-01T20:00:00-04:00")
            self.assertEqual(loaded["announcement_timezone"], "America/New_York")

    def test_check_updates_skips_if_digest_already_archived(self) -> None:
        sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <channel>
            <pubDate>Fri, 04 Dec 2026 00:00:00 -0500</pubDate>
            <item>
              <title>Unseen Cross-Listed Paper</title>
              <link>https://arxiv.org/abs/2612.77777</link>
              <description>arXiv:2612.77777 Announce Type: cross Abstract: Study of spin liquids.</description>
              <category>cond-mat.str-el</category>
              <arxiv:announce_type>cross</arxiv:announce_type>
            </item>
          </channel>
        </rss>
        """

        def fake_get(url: str, **_: object) -> MagicMock:
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            resp.text = sample_rss
            return resp

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.get.side_effect = fake_get

        with patch("arxiv_fetcher.httpx.Client", return_value=mock_client):
            # Non-forced scheduled check skips when 2026-12-03 is already archived, even with unseen RSS items
            skipped = check_arxiv_updates(
                ["cond-mat.str-el"],
                {"last_announcement_date": None, "seen_arxiv_ids": []},
                force=False,
                existing_digest_dates=["2026-12-03"],
            )
            self.assertTrue(skipped["ok"])
            self.assertFalse(skipped["has_updates"])
            self.assertTrue(skipped["already_archived"])
            self.assertEqual(skipped["announcement_date"], "2026-12-03")
            self.assertEqual(skipped["new_unseen_count"], 1)
            self.assertIn("already exists", skipped["reason"])

            # Without archived digest, non-forced run detects update
            proceed = check_arxiv_updates(
                ["cond-mat.str-el"],
                {"last_announcement_date": None, "seen_arxiv_ids": []},
                force=False,
                existing_digest_dates=["2026-12-02"],
            )
            self.assertTrue(proceed["ok"])
            self.assertTrue(proceed["has_updates"])
            self.assertFalse(proceed["already_archived"])

            # Forced manual regeneration still proceeds while reporting already_archived=True
            forced = check_arxiv_updates(
                ["cond-mat.str-el"],
                {"last_announcement_date": "2026-12-03", "seen_arxiv_ids": ["2612.77777"]},
                force=True,
                existing_digest_dates=["2026-12-03"],
            )
            self.assertTrue(forced["ok"])
            self.assertTrue(forced["has_updates"])
            self.assertTrue(forced["already_archived"])


class TestUpdater(unittest.TestCase):
    @staticmethod
    def _build_tar_gz(files: dict[str, bytes]) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for rel, content in files.items():
                info = tarfile.TarInfo(name=rel)
                info.size = len(content)
                info.mode = 0o755 if rel.endswith((".sh", "arxiv-daily-server")) else 0o644
                tf.addfile(info, io.BytesIO(content))
        return buf.getvalue()

    @staticmethod
    def _seed_plugin_dir(root: Path, version: str = "0.1.0", *, with_git: bool = False) -> None:
        (root / "bin").mkdir(parents=True, exist_ok=True)
        (root / "scripts").mkdir(parents=True, exist_ok=True)
        (root / "server" / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
        (root / "ui" / "dist").mkdir(parents=True, exist_ok=True)
        (root / "assets").mkdir(parents=True, exist_ok=True)
        (root / "skills").mkdir(parents=True, exist_ok=True)
        (root / "examples").mkdir(parents=True, exist_ok=True)

        (root / "plugin.json").write_text(
            json.dumps({"name": "arxiv-daily", "version": version}),
            encoding="utf-8",
        )
        (root / "mcp_config.json").write_text("{}", encoding="utf-8")
        (root / "LICENSE").write_text("MIT", encoding="utf-8")
        (root / "README.md").write_text("old readme", encoding="utf-8")
        (root / "README-en.md").write_text("old readme en", encoding="utf-8")
        (root / "bin" / "arxiv-daily-server").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        (root / "scripts" / "build.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        (root / "scripts" / "install.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        (root / "server" / "arxiv_daily_server.py").write_text("VER = '0.1.0'\n", encoding="utf-8")
        (root / "server" / "legacy_helper.py").write_text("OLD = True\n", encoding="utf-8")
        (root / "server" / "pyproject.toml").write_text("[project]\nversion='0.1.0'\n", encoding="utf-8")
        (root / "server" / "uv.lock").write_text("lock-v1\n", encoding="utf-8")
        (root / "server" / ".venv" / "bin" / "python").write_text("keep-venv", encoding="utf-8")
        (root / "ui" / "dist" / "index.html").write_text("<html>v0.1.0</html>", encoding="utf-8")
        if with_git:
            (root / ".git").mkdir(exist_ok=True)

    def test_semver_comparison(self) -> None:
        self.assertGreater(parse_semver("v0.2.0"), parse_semver("0.1.9"))
        self.assertGreater(parse_semver("0.1.1"), parse_semver("0.1.1-beta.1"))
        self.assertTrue(is_newer_version("v0.1.1", "0.1.0"))
        self.assertFalse(is_newer_version("v0.1.0", "0.1.0"))
        self.assertFalse(is_newer_version(None, "0.1.0"))

    def test_check_for_updates_respects_12h_cache_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "plugin"
            cache = Path(tmp) / "data" / "update_cache.json"
            self._seed_plugin_dir(root, version="0.1.0")

            calls = 0

            def handler(request: httpx.Request) -> httpx.Response:
                nonlocal calls
                calls += 1
                if str(request.url).endswith("/releases/latest"):
                    return httpx.Response(
                        200,
                        json={
                            "tag_name": "v0.2.0",
                            "html_url": "https://github.com/Earendil-WBG/agy-arxiv-daily/releases/tag/v0.2.0",
                            "body": "New features!",
                            "published_at": "2026-12-06T00:00:00Z",
                            "assets": [
                                {
                                    "name": "arxiv-daily-v0.2.0.tar.gz",
                                    "browser_download_url": "https://github.com/Earendil-WBG/agy-arxiv-daily/releases/download/v0.2.0/arxiv-daily-v0.2.0.tar.gz",
                                }
                            ],
                        },
                    )
                return httpx.Response(404)

            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                s1 = check_for_updates(root, cache, force=False, now_ts=1000.0, http_client=client)
                self.assertTrue(s1["ok"])
                self.assertFalse(s1["from_cache"])
                self.assertTrue(s1["update_available"])
                self.assertEqual(s1["latest_version"], "0.2.0")
                self.assertEqual(calls, 1)

                # Within 12h TTL: hits cache without HTTP request
                s2 = check_for_updates(root, cache, force=False, now_ts=1000.0 + 3600.0, http_client=client)
                self.assertTrue(s2["from_cache"])
                self.assertTrue(s2["update_available"])
                self.assertEqual(calls, 1)

                # Local version upgraded to 0.2.0 -> cached status recomputes update_available=False
                (root / "plugin.json").write_text(json.dumps({"version": "0.2.0"}), encoding="utf-8")
                cached_view = get_cached_update_status(root, cache)
                self.assertFalse(cached_view["update_available"])

                # force=True bypasses TTL
                s3 = check_for_updates(root, cache, force=True, now_ts=1000.0 + 3600.0, http_client=client)
                self.assertFalse(s3["from_cache"])
                self.assertEqual(calls, 2)

    def test_apply_update_ui_only_vs_backend_and_safety_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Git installation refuses self-update
            git_root = Path(tmp) / "git_plugin"
            self._seed_plugin_dir(git_root, version="0.1.0", with_git=True)
            git_res = apply_plugin_update(git_root, Path(tmp) / "git_cache.json")
            self.assertFalse(git_res["ok"])
            self.assertIn("Git", git_res["error"])

            # 2. UI-only update preserves server/.venv and reports restart_required=False
            rel_root = Path(tmp) / "rel_plugin"
            cache = Path(tmp) / "rel_data" / "update_cache.json"
            self._seed_plugin_dir(rel_root, version="0.1.0")

            tar_ui_only = self._build_tar_gz(
                {
                    "arxiv-daily/plugin.json": json.dumps({"name": "arxiv-daily", "version": "0.1.1"}).encode("utf-8"),
                    "arxiv-daily/mcp_config.json": b"{}",
                    "arxiv-daily/LICENSE": b"MIT",
                    "arxiv-daily/README.md": b"new readme",
                    "arxiv-daily/README-en.md": b"new readme en",
                    "arxiv-daily/bin/arxiv-daily-server": b"#!/usr/bin/env bash\n",
                    "arxiv-daily/scripts/build.sh": b"#!/usr/bin/env bash\n",
                    "arxiv-daily/scripts/install.sh": b"#!/usr/bin/env bash\n",
                    "arxiv-daily/server/arxiv_daily_server.py": b"VER = '0.1.0'\n",
                    "arxiv-daily/server/legacy_helper.py": b"OLD = True\n",
                    "arxiv-daily/server/pyproject.toml": b"[project]\nversion='0.1.0'\n",
                    "arxiv-daily/server/uv.lock": b"lock-v1\n",
                    "arxiv-daily/ui/dist/index.html": b"<html>v0.1.1</html>",
                }
            )
            sha_ui_only = hashlib.sha256(tar_ui_only).hexdigest()

            def make_transport(
                tag: str,
                tar_bytes: bytes,
                checksums_text: str,
            ) -> httpx.MockTransport:
                tar_name = f"arxiv-daily-{tag}.tar.gz"
                tar_url = f"https://github.com/Earendil-WBG/agy-arxiv-daily/releases/download/{tag}/{tar_name}"
                cs_url = f"https://github.com/Earendil-WBG/agy-arxiv-daily/releases/download/{tag}/SHA256SUMS.txt"

                def _h(request: httpx.Request) -> httpx.Response:
                    u = str(request.url)
                    if u.endswith("/releases/latest"):
                        return httpx.Response(
                            200,
                            json={
                                "tag_name": tag,
                                "html_url": f"https://github.com/Earendil-WBG/agy-arxiv-daily/releases/tag/{tag}",
                                "body": f"Release {tag}",
                                "published_at": "2026-12-06T00:00:00Z",
                                "assets": [
                                    {"name": tar_name, "browser_download_url": tar_url},
                                    {"name": "SHA256SUMS.txt", "browser_download_url": cs_url},
                                ],
                            },
                        )
                    if u == tar_url:
                        return httpx.Response(200, content=tar_bytes)
                    if u == cs_url:
                        return httpx.Response(200, text=checksums_text)
                    return httpx.Response(404)

                return httpx.MockTransport(_h)

            with httpx.Client(
                transport=make_transport("v0.1.1", tar_ui_only, f"{sha_ui_only}  arxiv-daily-v0.1.1.tar.gz\n")
            ) as client:
                res_ui = apply_plugin_update(rel_root, cache, http_client=client, run_uv_sync=False)
            self.assertTrue(res_ui["ok"], res_ui)
            self.assertFalse(res_ui["backend_changed"])
            self.assertFalse(res_ui["restart_required"])
            self.assertEqual(res_ui["new_version"], "0.1.1")
            self.assertEqual((rel_root / "ui" / "dist" / "index.html").read_text(encoding="utf-8"), "<html>v0.1.1</html>")
            self.assertEqual((rel_root / "server" / ".venv" / "bin" / "python").read_text(encoding="utf-8"), "keep-venv")
            self.assertFalse(res_ui["update_status"]["update_available"])

            # 3. SHA-256 mismatch aborts without modifying files
            with httpx.Client(
                transport=make_transport("v0.1.2", tar_ui_only, f"{'0' * 64}  arxiv-daily-v0.1.2.tar.gz\n")
            ) as client:
                bad_sha = apply_plugin_update(rel_root, cache, http_client=client, run_uv_sync=False)
            self.assertFalse(bad_sha["ok"])
            self.assertIn("SHA-256", bad_sha["error"])
            self.assertEqual((rel_root / "ui" / "dist" / "index.html").read_text(encoding="utf-8"), "<html>v0.1.1</html>")

            # 4. Path traversal archive is rejected
            bad_tar = self._build_tar_gz({"../evil.txt": b"pwn"})
            bad_tar_sha = hashlib.sha256(bad_tar).hexdigest()
            with httpx.Client(
                transport=make_transport("v0.1.2", bad_tar, f"{bad_tar_sha}  arxiv-daily-v0.1.2.tar.gz\n")
            ) as client:
                bad_path = apply_plugin_update(rel_root, cache, http_client=client, run_uv_sync=False)
            self.assertFalse(bad_path["ok"])
            self.assertIn("解压", bad_path["error"])

            # 5. Backend code update sets restart_required=True and prunes stale server/*.py
            tar_backend = self._build_tar_gz(
                {
                    "arxiv-daily/plugin.json": json.dumps({"name": "arxiv-daily", "version": "0.2.0"}).encode("utf-8"),
                    "arxiv-daily/mcp_config.json": b"{}",
                    "arxiv-daily/LICENSE": b"MIT",
                    "arxiv-daily/README.md": b"v0.2.0 readme",
                    "arxiv-daily/README-en.md": b"v0.2.0 readme en",
                    "arxiv-daily/bin/arxiv-daily-server": b"#!/usr/bin/env bash\n",
                    "arxiv-daily/scripts/build.sh": b"#!/usr/bin/env bash\n",
                    "arxiv-daily/scripts/install.sh": b"#!/usr/bin/env bash\n",
                    "arxiv-daily/server/arxiv_daily_server.py": b"VER = '0.2.0'\n",
                    "arxiv-daily/server/pyproject.toml": b"[project]\nversion='0.2.0'\n",
                    "arxiv-daily/server/uv.lock": b"lock-v2\n",
                    "arxiv-daily/ui/dist/index.html": b"<html>v0.2.0</html>",
                }
            )
            sha_backend = hashlib.sha256(tar_backend).hexdigest()
            with httpx.Client(
                transport=make_transport("v0.2.0", tar_backend, f"{sha_backend}  arxiv-daily-v0.2.0.tar.gz\n")
            ) as client:
                res_be = apply_plugin_update(rel_root, cache, http_client=client, run_uv_sync=False)
            self.assertTrue(res_be["ok"], res_be)
            self.assertTrue(res_be["backend_changed"])
            self.assertTrue(res_be["deps_changed"])
            self.assertTrue(res_be["restart_required"])
            self.assertFalse((rel_root / "server" / "legacy_helper.py").exists())
            self.assertEqual((rel_root / "server" / "arxiv_daily_server.py").read_text(encoding="utf-8"), "VER = '0.2.0'\n")


if __name__ == "__main__":
    unittest.main()
