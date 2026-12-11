import sys
from pathlib import Path
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_results


def commit(sha):
    return {"sha": sha, "commit": {"committer": {"date": "2026-12-11T00:00:00Z"}}}


class ResultsCheckTest(unittest.TestCase):
    def test_selects_stm32_change_not_newer_other_vendor_results(self):
        commits = [commit("nxp"), commit("stm"), commit("base")]
        files = {
            "nxp": ["results/v1-2-gabcdef0/mimxrt1050_evk.xml"],
            "stm": ["results/v1-1-gabcdef0/nucleo_f429zi_stm32f429xx.xml"],
        }
        with patch.object(check_results, "fetch_json", return_value=commits), \
             patch.object(check_results, "changed_files", side_effect=lambda sha: files[sha]):
            self.assertEqual(check_results.find_update("base", {"nucleo_f429zi"}), {
                "revision": "v1-1-gabcdef0", "results_repo_ref": "stm",
                "published_at": "2026-12-11T00:00:00Z",
            })

    def test_no_stm32_change_returns_none(self):
        with patch.object(check_results, "fetch_json", return_value=[commit("nxp"), commit("base")]), \
             patch.object(check_results, "changed_files", return_value=["results/v1-1-gabcdef0/nxp.xml"]):
            self.assertIsNone(check_results.find_update("base", {"nucleo_f429zi"}))

    def test_multiple_stm32_revisions_in_commit_fail_explicitly(self):
        files = ["results/v1-1-gabcdef0/board_soc.xml", "results/v1-2-gabcdef0/board_soc.xml"]
        with patch.object(check_results, "fetch_json", return_value=[commit("new"), commit("base")]), \
             patch.object(check_results, "changed_files", return_value=files):
            with self.assertRaisesRegex(ValueError, "Multiple STM32 revisions"):
                check_results.find_update("base", {"board"})

    def test_missing_baseline_does_not_silently_skip(self):
        with patch.object(check_results, "fetch_json", side_effect=[[commit("new")], []]):
            with self.assertRaisesRegex(ValueError, "not found"):
                check_results.find_update("base", {"board"})

    def test_paginates_commit_files_and_checks_renames(self):
        page1 = [{"filename": f"other/{i}"} for i in range(100)]
        page2 = [{"filename": "other/new", "previous_filename": "results/v1-1-gabcdef0/board_soc.xml"}]
        with patch.object(check_results, "fetch_json", side_effect=[{"files": page1}, {"files": page2}]):
            files = list(check_results.changed_files("sha"))
        self.assertEqual(check_results.matching_revisions(files, {"board"}), {"v1-1-gabcdef0"})

    def test_rejects_unexpected_revision_names(self):
        with self.assertRaisesRegex(ValueError, "Unrecognized result revision"):
            check_results.matching_revisions(["results/bad-name/board_soc.xml"], {"board"})


if __name__ == "__main__":
    unittest.main()
