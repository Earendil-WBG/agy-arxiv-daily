"""Core unit tests for storage, Zotero SQLite reader, and arXiv feed parsers."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from arxiv_fetcher import _build_profile_term_weights, _lexical_score, _parse_atom_feed, _parse_rss_feed  # noqa: E402
from storage import Storage  # noqa: E402
from zotero_reader import read_zotero_library  # noqa: E402


class TestStorage(unittest.TestCase):
    def test_profile_and_digest_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(tmp)
            cfg = st.get_config()
            self.assertAlmostEqual(cfg["weights"]["current_research_1c"], 0.50)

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
            [], [], "Kitaev spin liquid on triangular lattice", {"current_research_1c": 1.0}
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


if __name__ == "__main__":
    unittest.main()
