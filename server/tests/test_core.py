"""Core unit tests for storage, Zotero SQLite reader, and arXiv feed parsers."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from arxiv_fetcher import (  # noqa: E402
    _build_profile_term_weights,
    _fetch_tier3_candidates,
    _lexical_score,
    _parse_atom_feed,
    _parse_rss_feed,
)
from storage import (  # noqa: E402
    Storage,
    build_cron_spec,
    get_automation_status,
    sync_automation_sidecar,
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
        self.assertEqual(ann_date, "2026-12-04")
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


if __name__ == "__main__":
    unittest.main()
