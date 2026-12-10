"""Tests of the run marker (`work-issue:run-stopped`): the RUNSTOP line and the --comments filter of issue-context.py
and the held rule of has-work.py (the third run without result holds an issue back).

No network and no `gh`: both scripts are loaded by path (their names have hyphens), `role_of` and `context()` are
stubbed. Run from the repository root: python3 -m unittest discover -s tests
"""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "plugins" / "work-issue" / "skills"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTEXT = load("issue_context_under_test", SKILLS / "work-issue" / "scripts" / "issue-context.py")
HAS_WORK = load("has_work_run_stop_under_test", SKILLS / "orchestrate-issue" / "scripts" / "has-work.py")

ACCOUNT = "bot-account"
ROLES = {"writer": "write", "reader": "read", ACCOUNT: "admin"}  # "mystery" is missing: unreadable


def fake_role(repo, login):
    role = ROLES.get(login)
    return (role, None) if role else (None, "unreadable")


def marker(plan="100", attempt=1, reason="worker"):
    return f"<!-- work-issue:run-stopped plan={plan} attempt={attempt} reason={reason} -->\n\nbody"


def comment(cid, author, body, minute):
    return {"databaseId": cid, "author": {"login": author, "__typename": "User"}, "body": body,
            "createdAt": f"2026-12-01T10:{minute:02d}:00Z"}


def printed(function, *args):
    """Every line the function prints, the `# SKIPPED` lines included."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        function(*args)
    return out.getvalue().splitlines()


def capture(function, *args):
    return [line for line in printed(function, *args) if not line.startswith("# ")]


class RunStopLineTest(unittest.TestCase):
    def setUp(self):
        CONTEXT._roles.clear()
        CONTEXT._unreadable.clear()
        self._orig = CONTEXT.role_of
        CONTEXT.role_of = fake_role
        self.addCleanup(setattr, CONTEXT, "role_of", self._orig)

    def run_stop(self, comments):
        return capture(CONTEXT.print_run_stop, "o/r", comments, ACCOUNT)

    def test_line(self):
        lines = self.run_stop([comment(1, ACCOUNT, marker("100", 2, "session"), 1)])
        self.assertEqual(lines, ["RUNSTOP\t1\t100\t2\tsession\t-"])

    def test_plan_dash(self):
        lines = self.run_stop([comment(1, ACCOUNT, marker("-", 1), 1)])
        self.assertEqual(lines, ["RUNSTOP\t1\t-\t1\tworker\t-"])

    def test_no_marker_no_line(self):
        self.assertEqual(self.run_stop([comment(1, ACCOUNT, "hello", 1)]), [])

    def test_newest_marker(self):
        lines = self.run_stop([comment(1, ACCOUNT, marker(attempt=1), 1), comment(2, ACCOUNT, marker(attempt=2), 2)])
        self.assertEqual(lines, ["RUNSTOP\t2\t100\t2\tworker\t-"])

    def test_other_login_ignored(self):
        self.assertEqual(self.run_stop([comment(1, "writer", marker(), 1)]), [])

    def test_writer_comment_answers(self):
        lines = self.run_stop([comment(1, ACCOUNT, marker(), 1), comment(2, "writer", "try again", 2)])
        self.assertEqual(lines, ["RUNSTOP\t1\t100\t1\tworker\tanswered"])

    def test_account_comment_answers(self):
        lines = self.run_stop([comment(1, ACCOUNT, marker(), 1), comment(2, ACCOUNT, "plain note", 2)])
        self.assertTrue(lines[0].endswith("answered"))

    def test_markers_do_not_answer(self):
        later = [
            "<!-- work-issue:plan base=abcdef1 -->\nx",
            "<!-- work-issue:questions -->\nx",
            "<!-- work-issue:finish-stopped branch=b head=abcdef1 plan=1 attempt=1 reason=x -->",
            "<!-- work-issue:finish-released branch=b head=abcdef1 plan=1 -->",
            marker(attempt=2),
        ]
        for body in later:
            with self.subTest(body=body.split("\n")[0]):
                lines = self.run_stop([comment(1, ACCOUNT, marker(), 1), comment(2, ACCOUNT, body, 2)])
                self.assertFalse(lines[-1].endswith("answered"))

    def test_untrusted_or_unreadable_author_does_not_answer(self):
        for author in ("reader", "mystery"):
            with self.subTest(author=author):
                lines = self.run_stop([comment(1, ACCOUNT, marker(), 1), comment(2, author, "hi", 2)])
                self.assertEqual(lines, ["RUNSTOP\t1\t100\t1\tworker\t-"])

    def test_reset_marker_replaces_the_count(self):
        lines = self.run_stop([comment(1, ACCOUNT, marker(attempt=2), 1),
                               comment(2, ACCOUNT, marker(attempt=0, reason="reset"), 2)])
        self.assertEqual(lines, ["RUNSTOP\t2\t100\t0\treset\t-"])

    def read(self, comments):
        """The PLAN and RUNSTOP output as one run of issue-context.py prints it, `# SKIPPED` lines included."""
        CONTEXT._roles.clear()
        CONTEXT._unreadable.clear()
        return (printed(CONTEXT.print_plan_state, "o/r", {}, comments, ACCOUNT)
                + printed(CONTEXT.print_run_stop, "o/r", comments, ACCOUNT))

    def test_unreadable_author_does_not_release_the_hold(self):
        comments = [comment(5, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 1),
                    comment(6, ACCOUNT, marker("5", 3), 2)]
        self.assertTrue(HAS_WORK.held(self.read(comments)))
        comments.append(comment(7, "mystery", "hi", 3))
        lines = self.read(comments)
        self.assertTrue(any(line.startswith("# SKIPPED permission:") for line in lines))
        self.assertIn("RUNSTOP\t6\t5\t3\tworker\t-", lines)
        self.assertTrue(HAS_WORK.held(lines))

    def test_unreadable_author_does_not_release_a_hold_on_plan_dash(self):
        comments = [comment(5, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 1),
                    comment(6, ACCOUNT, marker("-", 3), 2),
                    comment(7, "mystery", "hi", 3)]
        lines = self.read(comments)
        self.assertIn("RUNSTOP\t6\t-\t3\tworker\t-", lines)
        self.assertTrue(HAS_WORK.held(lines))

    def test_writer_after_an_unreadable_author_releases_the_hold(self):
        comments = [comment(5, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 1),
                    comment(6, ACCOUNT, marker("5", 3), 2),
                    comment(7, "mystery", "hi", 3),
                    comment(8, "writer", "try again", 4)]
        lines = self.read(comments)
        self.assertIn("RUNSTOP\t6\t5\t3\tworker\tanswered", lines)
        self.assertFalse(HAS_WORK.held(lines))

    def test_plan_dash_marker_is_over_once_a_plan_follows_also_when_it_turns_stale(self):
        comments = [comment(5, ACCOUNT, marker("-", 3), 1)]
        self.assertTrue(HAS_WORK.held(self.run_stop(comments)))
        comments.append(comment(6, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 2))
        self.assertEqual(self.run_stop(comments), [])
        edited = {"lastEditedAt": "2026-12-01T10:03:00Z"}
        plan = capture(CONTEXT.print_plan_state, "o/r", edited, comments, ACCOUNT)
        self.assertIn("stale", plan[0])
        self.assertFalse(HAS_WORK.held(plan + self.run_stop(comments)))

    def test_plan_dash_marker_after_a_plan_still_counts(self):
        lines = self.run_stop([comment(5, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 1),
                               comment(6, ACCOUNT, marker("-", 2), 2)])
        self.assertEqual(lines, ["RUNSTOP\t6\t-\t2\tworker\t-"])

    def test_plan_of_somebody_else_does_not_end_a_plan_dash_marker(self):
        lines = self.run_stop([comment(5, ACCOUNT, marker("-", 2), 1),
                               comment(6, "reader", "<!-- work-issue:plan base=abcdef1 -->\nplan", 2)])
        self.assertEqual(lines, ["RUNSTOP\t5\t-\t2\tworker\t-"])

    def test_earlier_comment_does_not_answer(self):
        lines = self.run_stop([comment(1, "writer", "before", 1), comment(2, ACCOUNT, marker(), 2)])
        self.assertEqual(lines, ["RUNSTOP\t2\t100\t1\tworker\t-"])


class CommentsTest(unittest.TestCase):
    def setUp(self):
        CONTEXT._roles.clear()
        CONTEXT._unreadable.clear()
        self._orig = CONTEXT.role_of
        CONTEXT.role_of = fake_role
        self.addCleanup(setattr, CONTEXT, "role_of", self._orig)

    def printed(self, comments):
        lines = capture(CONTEXT.print_comments, "o/r", {"nodes": comments}, ACCOUNT)
        return [line.split("\t")[1] for line in lines[:-1]], lines[-1]

    def test_run_marker_does_not_displace_the_answer_or_the_closed_comment(self):
        for body in ("1B", "<!-- work-issue:closed -->\nclosed"):
            with self.subTest(body=body.split("\n")[0]):
                ids, omitted = self.printed([comment(1, ACCOUNT, "<!-- work-issue:questions -->\nq", 1),
                                             comment(2, ACCOUNT, body, 2), comment(3, ACCOUNT, marker(), 3)])
                self.assertEqual(ids, ["1", "2"])
                self.assertEqual(omitted, "OMITTED\t0")

    def test_marker_text_of_another_writer_is_printed(self):
        ids, _ = self.printed([comment(1, "writer", marker(), 1)])
        self.assertEqual(ids, ["1"])


class PlanStateTest(unittest.TestCase):
    def setUp(self):
        CONTEXT._roles.clear()
        CONTEXT._unreadable.clear()
        self._orig = CONTEXT.role_of
        CONTEXT.role_of = fake_role
        self.addCleanup(setattr, CONTEXT, "role_of", self._orig)

    def state(self, comments):
        return capture(CONTEXT.print_plan_state, "o/r", {}, comments, ACCOUNT)

    def test_marker_after_plan_keeps_plan_current(self):
        lines = self.state([comment(5, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 1),
                            comment(6, ACCOUNT, marker("5"), 2)])
        self.assertEqual(lines, ["PLAN\t5\t2026-12-01T10:01:00Z\tabcdef1\tcurrent\t-\t-"])

    def test_marker_after_questions_leaves_them_open(self):
        lines = self.state([comment(5, ACCOUNT, "<!-- work-issue:questions -->\nq", 1),
                            comment(6, ACCOUNT, marker("-"), 2)])
        self.assertEqual(lines, ["QUESTIONS\t5\t2026-12-01T10:01:00Z\topen"])

    def test_plain_account_comment_makes_plan_stale(self):
        lines = self.state([comment(5, ACCOUNT, "<!-- work-issue:plan base=abcdef1 -->\nplan", 1),
                            comment(6, ACCOUNT, "plain", 2)])
        self.assertIn("stale", lines[0])


def lines_for(plan="100", runstop=None, extra=()):
    lines = ["ISSUE\to/r#1\topen\tx\thuman\tauto-work\t-", "WORKTREE\tclean\tmain"]
    if plan:
        lines.append(f"PLAN\t{plan}\t2026-12-01T10:00:00Z\tabcdef1\tcurrent\t-\t-")
    if runstop:
        lines.append("RUNSTOP\t" + "\t".join(runstop))
    lines.extend(extra)
    return lines


class HeldTest(unittest.TestCase):
    def hit(self, lines, names=("auto-work",)):
        original = HAS_WORK.context
        HAS_WORK.context = lambda repo, number: lines
        try:
            return HAS_WORK.hit("o/r", 1, set(names), "Fix a bug")
        finally:
            HAS_WORK.context = original

    def test_attempts_one_and_two_are_a_hit_three_is_held(self):
        self.assertEqual(self.hit(lines_for()), "label")
        for attempt, expected in (("1", "label"), ("2", "label"), ("3", None), ("4", None)):
            with self.subTest(attempt=attempt):
                self.assertEqual(self.hit(lines_for(runstop=("9", "100", attempt, "worker", "-"))), expected)

    def test_reset_attempt_zero_is_a_hit(self):
        self.assertEqual(self.hit(lines_for(runstop=("9", "100", "0", "reset", "-"))), "label")

    def test_answered_releases(self):
        self.assertEqual(self.hit(lines_for(runstop=("9", "100", "3", "worker", "answered"))), "label")

    def test_new_plan_releases(self):
        self.assertEqual(self.hit(lines_for(plan="200", runstop=("9", "100", "3", "worker", "-"))), "label")

    def test_no_plan(self):
        self.assertIsNone(self.hit(lines_for(plan=None, runstop=("9", "-", "3", "session", "-"))))
        self.assertEqual(self.hit(lines_for(plan=None, runstop=("9", "100", "3", "session", "-"))), "label")

    def test_plan_dash_with_current_plan_is_a_hit(self):
        self.assertEqual(self.hit(lines_for(runstop=("9", "-", "3", "session", "-"))), "label")

    def test_needs_decision_label_alone_does_not_hold(self):
        # the hold is decided by the marker, not by the label
        self.assertEqual(self.hit(lines_for(runstop=("9", "100", "2", "worker", "-")), ("auto-work", "needs-decision")),
                         "answered-or-unasked")
        self.assertIsNone(self.hit(lines_for(runstop=("9", "100", "3", "worker", "-")), ("auto-work", "needs-decision")))


class AfterPrStopTest(unittest.TestCase):
    """Own PRs and pushed branches: an unanswered stop marker is decided by the RESUME rule; where the stop left no
    marker on the PR or branch, the run marker holds the issue from the third run."""

    def resume(self, answered):
        head = "a" * 40
        return ["RESUME\t#7\t" + head + "\t100\tconflicting\t-\t1\t" + head[:12] + "\tci-red\t" + answered]

    def hit(self, lines):
        original = HAS_WORK.context
        HAS_WORK.context = lambda repo, number: lines
        try:
            return HAS_WORK.hit("o/r", 1, {"auto-work"}, "Fix a bug")
        finally:
            HAS_WORK.context = original

    def test_unanswered_stop_marker_waits(self):
        self.assertIsNone(self.hit(lines_for(extra=self.resume("-"))))

    def test_unknown_resume_without_stop_marker_is_held_from_the_third_run(self):
        head = "a" * 40
        resume = ["RESUME\t#7\t" + head + "\t100\tunknown\t-\t0\t-\t-\t-"]
        for attempt, expected in (("2", "label"), ("3", None)):
            with self.subTest(attempt=attempt):
                lines = lines_for(runstop=("9", "100", attempt, "session", "-"), extra=resume)
                self.assertEqual(self.hit(lines), expected)

    def test_pushed_branch_without_finish_marker_is_held_from_the_third_run(self):
        pushed = ["PUSHED\tfeat/1-x\t" + "b" * 40 + "\t1\t100"]
        for attempt, expected in (("2", "label"), ("3", None)):
            with self.subTest(attempt=attempt):
                lines = lines_for(runstop=("9", "100", attempt, "worker", "-"), extra=pushed)
                self.assertEqual(self.hit(lines), expected)

    def test_answered_stop_marker_is_a_hit(self):
        self.assertEqual(self.hit(lines_for(extra=self.resume("answered"))), "label")


if __name__ == "__main__":
    unittest.main()
