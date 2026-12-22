"""Tests of the "blocked by" rule: the BLOCKEDBY lines of issue-context.py and hit() of has-work.py.

No network and no `gh`: the two scripts are loaded by path (their names have hyphens) and context() of
has-work.py is replaced by a stub. run-marker.py's side is in test_run_marker.py. Run from the repository root:
python3 -m unittest discover -s tests
"""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "plugins" / "work-issue" / "skills"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, SKILLS / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTEXT = load("issue_context_blocked", "work-issue/scripts/issue-context.py")
HAS_WORK = load("has_work_blocked", "orchestrate-issue/scripts/has-work.py")

PLAN = "PLAN\t100\t2026-12-01T10:00:00Z\t" + "c" * 40 + "\tcurrent\t-\t-"
RESUME = "RESUME\t#9\t" + "a" * 40 + "\t100\tmergeable\t-\t0\t-\t-\t-"
PUSHED = "PUSHED\tfix/7-x\t" + "a" * 40 + "\t1\t100"


def node(number=2, state="CLOSED", reason="COMPLETED", repo="o/r"):
    return {"number": number, "state": state, "stateReason": reason, "repository": {"nameWithOwner": repo}}


def blocker(state="open", reason="-", ref="o/r#2"):
    return f"BLOCKEDBY\t{ref}\t{state}\t{reason}"


class PrintBlockersTest(unittest.TestCase):
    def lines(self, *nodes, total=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            CONTEXT.print_blockers({"totalCount": len(nodes) if total is None else total, "nodes": list(nodes)})
        return out.getvalue().splitlines()

    def test_one_line_per_state_and_reason(self):
        cases = {
            "open": (node(state="OPEN", reason=None), "open\t-"),
            "reopened": (node(state="OPEN", reason="REOPENED"), "open\t-"),
            "completed": (node(), "closed\tcompleted"),
            "not planned": (node(reason="NOT_PLANNED"), "closed\tnot_planned"),
            "duplicate": (node(reason="DUPLICATE"), "closed\tduplicate"),
            "no reason": (node(reason=None), "closed\t-"),
        }
        for name, (given, fields) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.lines(given), [f"BLOCKEDBY\to/r#2\t{fields}"])

    def test_several_and_another_repository(self):
        self.assertEqual(
            self.lines(node(), node(number=5, repo="other/repo")),
            ["BLOCKEDBY\to/r#2\tclosed\tcompleted", "BLOCKEDBY\tother/repo#5\tclosed\tcompleted"],
        )

    def test_no_blocker_no_line(self):
        self.assertEqual(self.lines(), [])

    def test_more_blockers_than_read(self):
        lines = self.lines(node(), total=3)
        self.assertEqual(lines[1:], ["# SKIPPED blocked-by: only 1 of 3 blockers were read"])


class HitTest(unittest.TestCase):
    def setUp(self):
        original = HAS_WORK.context
        self.addCleanup(setattr, HAS_WORK, "context", original)

    def hit(self, *lines, names=frozenset({"auto-work"})):
        HAS_WORK.context = lambda repo, number: list(lines)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            kind = HAS_WORK.hit("o/r", 7, set(names), "Fix a bug")
        return kind, err.getvalue()

    def test_open_blocker_is_no_hit_and_silent(self):
        cases = {
            "alone": [blocker()],
            "next to a completed one": [blocker("closed", "completed", "o/r#3"), blocker()],
            "with an own PR": [PLAN, RESUME, blocker()],
            "with an own branch": [PLAN, PUSHED, blocker()],
        }
        for name, lines in cases.items():
            with self.subTest(name):
                self.assertEqual(self.hit(*lines), (None, ""))

    def test_closed_without_completed_is_no_hit_with_a_notice(self):
        for reason in ("not_planned", "duplicate", "-"):
            with self.subTest(reason):
                kind, err = self.hit(blocker("closed", reason, "other/repo#5"))
                self.assertIsNone(kind)
                self.assertEqual(len(err.splitlines()), 1)
                self.assertIn("o/r#7", err)
                self.assertIn(f"other/repo#5 ({reason})", err)

    def test_unread_blockers_are_no_hit_with_a_notice(self):
        kind, err = self.hit("# SKIPPED blocked-by: boom")
        self.assertIsNone(kind)
        self.assertIn("o/r#7 is blocked: the blockers could not be read", err)

    def test_blocked_is_decided_before_open_questions(self):
        self.assertEqual(
            self.hit("# SKIPPED account: no login", blocker(), names={"auto-work", "needs-decision"}), (None, "")
        )

    def test_open_comes_before_the_other_states(self):
        lines = [blocker("closed", "not_planned", "o/r#3"), "# SKIPPED blocked-by: boom", blocker()]
        self.assertEqual(HAS_WORK.blocked(lines), ("open", ["o/r#2"]))

    def test_completed_blockers_or_none_stay_a_hit(self):
        for lines in ([], [blocker("closed", "completed")]):
            with self.subTest(lines=lines):
                self.assertEqual(self.hit(*lines), ("label", ""))


if __name__ == "__main__":
    unittest.main()
