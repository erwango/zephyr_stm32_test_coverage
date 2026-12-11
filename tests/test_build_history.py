import sys
from pathlib import Path
import json
import tempfile
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_history


class HistoryMetricTest(unittest.TestCase):
    def test_candidate_outcomes_and_unobserved_series(self):
        support = {
            "series": [{"name": "a"}, {"name": "b"}, {"name": "c"}],
            "categories": [
                {"name": "adc", "apis": [{"series_support": {"a": "supported", "b": "supported", "c": "supported"}}]},
                {"name": "spi", "apis": [{"series_support": {"a": "supported", "b": "supported", "c": "absent"}}]},
                {"name": "gpio", "baseline": True, "apis": [{"series_support": {"a": "supported"}}]},
            ],
        }
        reports = [
            {"series": ["a"], "scenarios": [
                {"category": "adc", "passed": 1, "failed": 0, "error": 0, "skipped": 0},
                {"category": "spi", "passed": 0, "failed": 0, "error": 0, "skipped": 2},
                {"category": None, "passed": 1, "failed": 0, "error": 0, "skipped": 0},
            ]},
            {"series": ["b"], "scenarios": [
                {"category": "spi", "passed": 0, "failed": 1, "error": 0, "skipped": 0},
            ]},
        ]
        result = build_history.summarize(support, reports)
        self.assertEqual(result["series"]["a"]["reported"], 1)
        self.assertEqual(result["series"]["a"]["supported"], 2)
        self.assertEqual(result["series"]["a"]["unreported"], ["spi"])
        self.assertEqual(result["series"]["b"]["categories"], ["spi"])
        self.assertIsNone(result["series"]["c"]["reported"])
        self.assertEqual(result["overall"], {
            "supported": 4, "reported": 2, "series_with_reports": 2,
            "series_without_reports": 1, "excluded_supported": 1, "platform_reports": 2,
        })

    def test_duplicate_platforms_do_not_duplicate_category_evidence(self):
        support = {
            "series": [{"name": "a"}],
            "categories": [{"name": "adc", "apis": [{"series_support": {"a": "supported"}}]}],
        }
        case = {"category": "adc", "passed": 0, "failed": 0, "error": 1, "skipped": 0}
        result = build_history.summarize(support, [
            {"series": ["a"], "scenarios": [case]},
            {"series": ["a"], "scenarios": [case]},
        ])
        self.assertEqual(result["series"]["a"]["reported"], 1)
        self.assertEqual(result["series"]["a"]["platform_reports"], 2)

    def test_snapshot_rejects_mismatched_catalogue_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "support.json").write_text(json.dumps({"zephyr_commit": "a" * 40}))
            (path / "catalog.json").write_text(json.dumps({"zephyr_commit": "b" * 40}))
            entry = {
                "support": "support.json", "catalog": "catalog.json",
                "revision": "v1-1-gaaaaaaa",
            }
            with self.assertRaisesRegex(ValueError, "Catalogue revision mismatch"):
                build_history.build_snapshot(entry, path)


if __name__ == "__main__":
    unittest.main()
