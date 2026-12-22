"""Tests of the feature issue rule in has-work.py of orchestrate-issue: an issue labelled `feature` is never a hit.

No network and no `gh`: the script is loaded by path (its name has a hyphen) and `context()` is stubbed.
Run from the repository root: python3 -m unittest discover -s tests
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "work-issue" / "skills" / "orchestrate-issue" / "scripts" / "has-work.py"

SPEC = importlib.util.spec_from_file_location("has_work_feature_under_test", SCRIPT)
HAS_WORK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HAS_WORK)


class FeatureIssueHitTest(unittest.TestCase):
    def setUp(self):
        self.original = HAS_WORK.context
        self.calls = []

        def fake(repo, number):
            self.calls.append((repo, number))
            return []

        HAS_WORK.context = fake

    def tearDown(self):
        HAS_WORK.context = self.original

    def test_feature_issue_is_no_hit_and_reads_no_context(self):
        for labels in ({"feature"}, {"auto-work", "Feature"}, {"auto-work", "FEATURE", "needs-decision"}):
            with self.subTest(labels=labels):
                self.assertIsNone(HAS_WORK.hit("o/r", 1, labels, "Add a thing"))
        self.assertEqual(self.calls, [])

    def test_similar_labels_and_titles_stay_a_hit(self):
        for number, labels in enumerate(({"feature-request"}, {"features"}, {"new feature"}, {"auto-work"})):
            with self.subTest(labels=labels):
                self.assertEqual(HAS_WORK.hit("o/r", number, labels, "feature: add a thing"), "label")
        self.assertEqual(len(self.calls), 4)


if __name__ == "__main__":
    unittest.main()
