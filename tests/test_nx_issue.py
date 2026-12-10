"""Tests of the Nx update issue rule in has-work.py and run-context.py of orchestrate-issue.

No network and no `gh`: the two scripts are loaded by path (their names have hyphens) and the functions that
call `gh` are replaced by stubs. Run from the repository root: python3 -m unittest discover -s tests
"""
import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "plugins" / "work-issue" / "skills" / "orchestrate-issue" / "scripts"


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HAS_WORK = load("has_work_under_test", "has-work.py")
RUN_CONTEXT = load("run_context_under_test", "run-context.py")

RECOGNISED = [
    ("Update Nx to 22.1.0", []),
    ("  UPDATE NX to 21", []),
    ("Update nx to 22", []),
    ("Update Nx to latest", []),
    ("chore(deps): update nx to 22", []),
    ("Update  Nx to v22.1", []),
    ("anything", ["NX-Migrate"]),
    ("anything", ["auto-work", "nx-migrate"]),
]
NOT_RECOGNISED = [
    ("Update Nxtools", []),
    ("update nx", []),
    ("Update Nx", []),
    ("Update nx.json targetDefaults", []),
    ("Update Nx Cloud access token", []),
    ("Update nx-cloud", []),
    ("Update nx/workspace", []),
    ("Update nx to latest-version-x", []),
    ("Update nx packages", []),
    ("Bump nx to 22", []),
    ("Update the Nx docs", []),
    ("", []),
    (None, []),
    ("fix a bug", ["auto-work"]),
]


class RecognitionTest(unittest.TestCase):
    def test_recognised(self):
        for module in (HAS_WORK, RUN_CONTEXT):
            for title, labels in RECOGNISED:
                with self.subTest(script=module.__name__, title=title, labels=labels):
                    self.assertTrue(module.nx_issue(title, labels))

    def test_not_recognised(self):
        for module in (HAS_WORK, RUN_CONTEXT):
            for title, labels in NOT_RECOGNISED:
                with self.subTest(script=module.__name__, title=title, labels=labels):
                    self.assertFalse(module.nx_issue(title, labels))

    def test_scripts_agree(self):
        for title, labels in RECOGNISED + NOT_RECOGNISED:
            with self.subTest(title=title, labels=labels):
                self.assertEqual(HAS_WORK.nx_issue(title, labels), RUN_CONTEXT.nx_issue(title, labels))


class HasWorkHitTest(unittest.TestCase):
    def setUp(self):
        self.original = HAS_WORK.context
        self.calls = []

        def fake(repo, number):
            self.calls.append((repo, number))
            return []

        HAS_WORK.context = fake

    def tearDown(self):
        HAS_WORK.context = self.original

    def test_nx_issue_is_no_hit_and_reads_no_context(self):
        self.assertIsNone(HAS_WORK.hit("o/r", 1, {"auto-work"}, "Update Nx to 22"))
        self.assertIsNone(HAS_WORK.hit("o/r", 2, {"auto-work", "nx-migrate"}, "other"))
        self.assertEqual(self.calls, [])

    def test_other_issue_is_a_hit(self):
        self.assertEqual(HAS_WORK.hit("o/r", 3, {"auto-work"}, "Fix a bug"), "label")
        self.assertEqual(self.calls, [("o/r", 3)])


class RunContextTest(unittest.TestCase):
    def run_main(self, issues):
        module = RUN_CONTEXT
        saved = {n: getattr(module, n) for n in ("repo_info", "required_checks", "print_checkouts", "labelled_issues", "labeler")}
        labeler_calls = []

        def labeler(full, number, label):
            labeler_calls.append(number)
            return "me", "admin", "none"

        module.repo_info = lambda name: (name, "main")
        module.required_checks = lambda repo, default: (set(), "-")
        module.print_checkouts = lambda repo, given: None
        module.labelled_issues = lambda full, label: issues
        module.labeler = labeler
        argv, sys.argv = sys.argv, ["run-context.py", "o/r"]
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                module.main()
        finally:
            sys.argv = argv
            for name, value in saved.items():
                setattr(module, name, value)
        return out.getvalue().splitlines(), labeler_calls

    @staticmethod
    def issue(number, title, labels):
        return {"number": number, "title": title, "created_at": "2026-01-0%dT00:00:00Z" % number,
                "labels": [{"name": name} for name in labels]}

    def test_nx_issue_gets_nxmigrate_line(self):
        lines, calls = self.run_main([
            self.issue(1, "Update Nx to 22", ["auto-work"]),
            self.issue(2, "Something", ["auto-work", "NX-migrate"]),
            self.issue(3, "Fix a bug", ["auto-work"]),
        ])
        self.assertIn("NXMIGRATE\to/r#1\ttitle", lines)
        self.assertIn("NXMIGRATE\to/r#2\tlabel", lines)
        self.assertEqual([l for l in lines if l.startswith("ISSUE\t")], [l for l in lines if l.startswith("ISSUE\to/r#3\t")])
        self.assertEqual(len([l for l in lines if l.startswith("ISSUE\t")]), 1)
        self.assertEqual(calls, [3])


if __name__ == "__main__":
    unittest.main()
