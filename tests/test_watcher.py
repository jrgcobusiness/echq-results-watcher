"""Offline self-checks: fixture extraction, change detection, QA gate.

Run:  python3 -m unittest discover -s tests -v
No API key, no network.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from echq_watcher.extract import extract_results
from echq_watcher.watcher import check_event, content_hash

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "spirit-sports-pittsburgh-2026-results.md"
SOURCE = "https://tv.varsity.com/events/14592256/results"
EVENT = {"name": "2026 Spirit Sports Pittsburgh Nationals", "results_url": SOURCE,
         "check_interval_minutes": 30}


class FixtureExtractionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.extraction = extract_results(
            FIXTURE.read_text(encoding="utf-8"), source_url=SOURCE,
            fetched_at="2026-12-29T20:40:00Z")

    def test_all_tables_accepted(self):
        self.assertEqual(self.extraction.tables_seen, self.extraction.tables_accepted)
        self.assertGreater(self.extraction.tables_accepted, 0)

    def test_row_count_matches_snapshot(self):
        # 83 team rows across 43 division-rounds (29 divisions, prelims +
        # finals counted separately) in the Dec 29, 2026 snapshot.
        self.assertEqual(len(self.extraction.rows), 83)
        self.assertEqual(self.extraction.divisions, 43)

    def test_every_row_source_linked_and_unverified(self):
        for row in self.extraction.rows:
            self.assertEqual(row.source_url, SOURCE)
            self.assertEqual(row.fetched_at, "2026-12-29T20:40:00Z")
            self.assertEqual(row.qa_status, "unverified")

    def test_known_published_score(self):
        # XCA Cadets, Level 1 finals, event score 98.1453 as published.
        match = [r for r in self.extraction.rows
                 if r.program == "XCA" and r.team == "Cadets" and r.round == "Finals"]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0].category, "Level 1")
        self.assertAlmostEqual(float(match[0].event_score), 98.1453)


class ParserGuardrailsTest(unittest.TestCase):
    def test_non_results_table_ignored(self):
        md = "## Level 1\n\n| Foo | Bar |\n| --- | --- |\n| 1 | 2 |\n"
        self.assertEqual(extract_results(md).rows, [])

    def test_glossary_not_parsed_as_data(self):
        md = ("### Glossary\n\nRNK, Rank, RS, Raw Score\n\n"
              "## Level 2\n\n### L2 Junior — Finals\n\n"
              "| RNK | Program | Team | RS | DED | PS | ES |\n"
              "| --- | --- | --- | --- | --- | --- | --- |\n"
              "| 1 | Example All Stars | Example Team | 48.0 | 0 | 96.0 | 96.0 |\n")
        rows = extract_results(md).rows
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].division, "L2 Junior")


class ChangeDetectionTest(unittest.TestCase):
    def test_hash_stable_and_sensitive(self):
        self.assertEqual(content_hash("a  b\n c"), content_hash("a b c"))
        self.assertNotEqual(content_hash("score 96.0"), content_hash("score 96.1"))

    def test_first_check_hands_off_second_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, state = Path(tmp) / "out", {}
            first = check_event(EVENT, "fixture", FIXTURE, state, out, dry_run=False)
            self.assertTrue(first["changed_since_last_check"])
            self.assertEqual(first["rows"], 83)
            payload = json.loads(
                (out / "2026-spirit-sports-pittsburgh-nationals.json").read_text())
            self.assertTrue(all(r["qa_status"] == "unverified" for r in payload["rows"]))
            self.assertTrue((out / "2026-spirit-sports-pittsburgh-nationals.csv").exists())
            self.assertTrue(
                (out / "2026-spirit-sports-pittsburgh-nationals-qa-handoff.md").exists())

            second = check_event(EVENT, "fixture", FIXTURE, state, out, dry_run=False)
            self.assertFalse(second["changed_since_last_check"])


if __name__ == "__main__":
    unittest.main()
