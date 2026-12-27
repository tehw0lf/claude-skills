"""Tests of run-marker.py: whether the orchestrate-issue session posts a run marker, a reset marker or nothing.

No network and no `gh`: the saved issue-context.py outputs are written by hand here, and the one `gh` read of the
script (checks_green() of has-work.py) is stubbed. It is loaded by path (its name has a hyphen); the argument tests
run it as a program. Run from the repository root:
python3 -m unittest discover -s tests
"""
import importlib.util
import itertools
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "work-issue" / "skills" / "orchestrate-issue" / "scripts" / "run-marker.py"

spec = importlib.util.spec_from_file_location("run_marker_under_test", SCRIPT)
RUN_MARKER = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RUN_MARKER)

HEAD = "a" * 40
OTHER_HEAD = "b" * 40


def line(*fields):
    return "\t".join(str(field) for field in fields)


def issue(state="open", labels="auto-work"):
    return line("ISSUE", "o/r#7", state, "owner", "human", labels, "-")


def title(text="fix the thing"):
    return line("TITLE", text)


def pr(number="#9", state="open", head="fix/7-x"):
    return line("PR", number, state, "closes", head, "fix: x")


def questions(state="open", cid=50, created="2026-12-01T10:00:00Z"):
    return line("QUESTIONS", cid, created, state)


def plan(cid=100, state="current", adopted="-", reason="-"):
    return line("PLAN", cid, "2026-12-01T10:00:00Z", "c" * 40, state, reason, adopted)


def resume(head=HEAD, plan_id=100, mergeable="mergeable", verdicts=0, marker="-", reason="-", answered="-"):
    return line("RESUME", "#9", head, plan_id, mergeable, "-", verdicts, marker, reason, answered)


def pushed(plan_id=100, head=HEAD, branch="fix/7-x"):
    return line("PUSHED", branch, head, 2, plan_id)


def blocked_by(ref="o/r#8", state="open", reason="-"):
    return line("BLOCKEDBY", ref, state, reason)


def finish_stop(attempt=2, plan_id=100, head=HEAD, answered="-"):
    return line("FINISHSTOP", "fix/7-x", head, plan_id, attempt, "validation", answered)


def run_stop(attempt=1, plan_id=100, answered="-"):
    return line("RUNSTOP", 900, plan_id, attempt, "worker", answered)


def out(*lines, state="open", labels="auto-work", name="fix the thing"):
    return [issue(state, labels), title(name), *lines]


def alone(lines, **kwargs):
    return RUN_MARKER.decide(None, lines, **kwargs)


def ran(before, after, agent="worker"):
    return RUN_MARKER.decide(before, after, agent)


MARKED = ("MARK", "100", "1", "worker", "-")


class ComparisonTest(unittest.TestCase):
    def test_identical_reads_are_no_result(self):
        read = out(plan(), pr(), resume(), pushed(), questions("answered"), finish_stop(1))
        self.assertEqual(ran(read, list(read)), MARKED)

    def test_each_compared_line_kind_is_a_write(self):
        cases = {
            "ISSUE state": (out(plan()), out(plan(), state="closed")),
            "PR appears": (out(plan()), out(plan(), pr())),
            "PR state": (out(plan(), pr()), out(plan(), pr(state="merged"))),
            "QUESTIONS": (out(plan()), out(plan(), questions())),
            "PLAN": (out(plan(100)), out(plan(101))),
            "RESUME head": (out(plan(), resume()), out(plan(), resume(head=OTHER_HEAD))),
            "RESUME verdicts": (out(plan(), resume()), out(plan(), resume(verdicts=1))),
            "RESUME stop marker": (out(plan(), resume()), out(plan(), resume(marker=HEAD, reason="review"))),
            "PUSHED": (out(plan()), out(plan(), pushed())),
            "PUSHED head": (out(plan(), pushed()), out(plan(), pushed(head=OTHER_HEAD))),
            "FINISHSTOP": (out(plan()), out(plan(), finish_stop(1))),
            "line gone": (out(plan(), pushed()), out(plan())),
        }
        for name, (before, after) in cases.items():
            with self.subTest(name):
                self.assertEqual(ran(before, after), ("NONE", "result"))

    def test_new_blocker_is_a_result(self):
        # the worker marks the issue as blocked by the issue of a default-branch failure (base-failure.md)
        self.assertEqual(ran(out(plan()), out(plan(), blocked_by())), ("NONE", "result"))
        counted = out(plan(), run_stop(1))
        self.assertEqual(ran(counted, out(plan(), run_stop(1), blocked_by())), ("RESET", "100"))

    def test_state_of_a_blocker_is_not_compared(self):
        before = out(plan(), blocked_by())
        after = out(plan(), blocked_by(state="closed", reason="completed"))
        self.assertEqual(ran(before, after), MARKED)

    def test_blockers_missing_in_the_before_read_are_no_write(self):
        for source in ("blocked-by", "query"):
            with self.subTest(source):
                before = out(plan(), f"# SKIPPED {source}: boom")
                self.assertEqual(ran(before, out(plan(), blocked_by())), MARKED)

    def test_mergeable_field_of_resume_is_not_compared(self):
        before = out(plan(), resume(mergeable="unknown"))
        after = out(plan(), resume(mergeable="conflicting"))
        self.assertEqual(ran(before, after), MARKED)

    def test_other_lines_are_not_compared(self):
        before = out(plan(), line("WORKTREE", "clean", "main"))
        after = out(
            plan(), line("WORKTREE", "dirty", "x"), line("BRANCH", "local", "fix/7-x"),
            line("MANIFEST", "package.json", "1.0.0"), line("REF", "#1", "issue", "open", "t"),
            run_stop(2), name="another title", labels="auto-work,bug",
        )
        self.assertEqual(ran(before, after), ("MARK", "100", "3", "worker", "hold"))


class SkippedSourceTest(unittest.TestCase):
    CASES = (
        (pr(), ("pull-requests", "query")),
        (resume(), ("resume", "pull-requests", "query")),
        (pushed(), ("pushed", "remote-branches", "query")),
    )

    def test_line_missing_under_its_skipped_source_counts_as_unchanged(self):
        for missing, sources in self.CASES:
            for source in sources:
                with self.subTest(line=missing.split("\t")[0], source=source):
                    full = out(plan(), missing)
                    partial = out(plan(), f"# SKIPPED {source}: boom")
                    self.assertEqual(ran(full, partial), MARKED, "missing after")
                    self.assertEqual(ran(partial, full), MARKED, "missing before")

    def test_comment_lines_missing_in_the_before_read(self):
        for missing in (questions("answered"), finish_stop(1)):
            with self.subTest(missing.split("\t")[0]):
                before = out(plan(), "# SKIPPED comments: boom")
                self.assertEqual(ran(before, out(plan(), missing)), MARKED)
        self.assertEqual(ran(out("# SKIPPED plan: no account"), out(plan())), MARKED)

    def test_skipped_source_of_another_kind_does_not_excuse(self):
        before = out(plan(), pushed())
        after = out(plan(), "# SKIPPED resume: boom")
        self.assertEqual(ran(before, after), ("NONE", "result"))

    def test_skipped_line_of_the_read_that_has_the_line_does_not_excuse(self):
        before = out(plan(), "# SKIPPED pushed: boom", pushed())
        self.assertEqual(ran(before, out(plan())), ("NONE", "result"))

    def test_window_in_the_before_read_does_not_hide_a_new_line(self):
        comments = "# SKIPPED comments: only the newest 100 of 150 comments were searched for mentions"
        refs = "# SKIPPED pull-requests: only the newest 100 of 150 cross-references were read"
        closing = "# SKIPPED pull-requests: only the newest 100 of 101 pull requests that close the issue were read"
        cases = {
            "first plan": (comments, [], [plan()]),
            "first questions": (comments, [], [questions()]),
            "new PR": (refs, [plan()], [plan(), pr(), resume()]),
            "new closing PR": (closing, [plan()], [plan(), pr()]),
        }
        for name, (skipped, old, new) in cases.items():
            with self.subTest(name):
                self.assertEqual(ran(out(*old, skipped), out(*new, skipped)), ("NONE", "result"))

    def test_line_that_left_the_window_counts_as_unchanged(self):
        before = out(plan(), questions("answered"))
        after = out(plan(), "# SKIPPED comments: only the newest 100 of 101 comments were searched for mentions")
        self.assertEqual(ran(before, after), MARKED)

    def test_null_items_and_a_resume_window_still_excuse_the_before_read(self):
        nulls = out(plan(), "# SKIPPED pull-requests: only the newest 100 of 3 cross-references were read")
        self.assertEqual(ran(nulls, out(plan(), pr())), MARKED)
        long_pr = out(plan(), "# SKIPPED resume: #9: only the newest 100 of 150 comments were read")
        self.assertEqual(ran(long_pr, out(plan(), resume())), MARKED)

    def test_changed_line_is_a_write_even_with_a_skipped_source(self):
        before = out(plan(), pushed())
        after = out(plan(), pushed(head=OTHER_HEAD), "# SKIPPED pushed: other branch")
        self.assertEqual(ran(before, after), ("NONE", "result"))


NO_ROLE = "# SKIPPED permission: someone: HTTP 502"
UNKNOWN = plan(state="stale", reason="unknown-commenter")


class SkippedPermissionTest(unittest.TestCase):
    """A role that cannot be read changes some fields in that read alone. A run's writes show in fields that need no
    lookup, except the cases in test_writes_that_a_failed_lookup_hides."""

    def test_lookup_failed_before_the_run(self):
        before = out(UNKNOWN, run_stop(2), NO_ROLE)
        self.assertEqual(ran(before, out(plan(), run_stop(2))), ("MARK", "100", "3", "worker", "hold"))

    def test_lookup_failed_after_the_run(self):
        after = out(UNKNOWN, run_stop(2), NO_ROLE)
        self.assertEqual(ran(out(plan(), run_stop(2)), after), ("MARK", "100", "3", "worker", "hold"))

    def test_lookup_failed_in_the_single_read(self):
        self.assertEqual(alone(out(UNKNOWN, run_stop(2), NO_ROLE)), ("MARK", "100", "3", "session", "hold"))

    # (the line as a failed lookup shows it, the line as it is)
    LOWERED = {
        "QUESTIONS state": (questions("open"), questions("answered")),
        "PR head and title": (line("PR", "#9", "open", "closes", "-", "-"), pr()),
        "RESUME answered": (resume(marker=HEAD, reason="review"),
                            resume(marker=HEAD, reason="review", answered="answered")),
        "FINISHSTOP answered": (finish_stop(1), finish_stop(1, answered="answered")),
    }

    def test_values_lowered_by_a_failed_lookup_are_no_write(self):
        for name, (lowered, full) in self.LOWERED.items():
            with self.subTest(name):
                failed = out(plan(), lowered, NO_ROLE)
                complete = out(plan(), full)
                self.assertEqual(ran(failed, complete), MARKED, "failed before")
                self.assertEqual(ran(complete, failed), MARKED, "failed after")

    def test_a_change_the_failed_lookup_cannot_explain_is_a_write(self):
        # the read that shows the lowered value read every role, so the other value is new
        for name, (lowered, full) in self.LOWERED.items():
            with self.subTest(name):
                self.assertEqual(ran(out(plan(), lowered), out(plan(), full, NO_ROLE)), ("NONE", "result"), "raised")
                self.assertEqual(ran(out(plan(), full, NO_ROLE), out(plan(), lowered)), ("NONE", "result"), "lowered")

    def test_answer_posted_by_the_session_resets_although_a_later_lookup_fails(self):
        before = out(questions("open"), run_stop(1, plan_id="-"))
        after = out(questions("answered"), run_stop(1, plan_id="-"), NO_ROLE)
        self.assertEqual(ran(before, after, "planner"), ("RESET", "-"))

    def test_writes_of_the_run_still_count(self):
        cases = {
            "new plan": ([plan(100)], [plan(101)]),
            "new questions": ([plan(), questions(cid=50)], [plan(), questions(cid=51)]),
            "RESUME head": ([plan(), resume()], [plan(), resume(head=OTHER_HEAD)]),
            "verdict": ([plan(), resume()], [plan(), resume(verdicts=1)]),
            "pushed branch": ([plan()], [plan(), pushed()]),
            "PR state": ([plan(), pr()], [plan(), pr(state="merged")]),
        }
        for name, (old, new) in cases.items():
            with self.subTest(name):
                self.assertEqual(ran(out(*old, NO_ROLE), out(*new)), ("NONE", "result"))
        self.assertEqual(ran(out(plan(), NO_ROLE), out(plan(), state="closed")), ("NONE", "result"))

    def test_writes_that_a_failed_lookup_hides(self):
        # known and accepted: these change only a field that the failed lookup could have changed too
        answered = resume(marker=HEAD, reason="blocking", answered="answered")
        rewritten = resume(marker=HEAD, reason="blocking")
        cases = {
            "stop marker written again": (out(plan(), answered), out(plan(), rewritten, NO_ROLE)),
            "finish marker written again": (
                out(plan(), finish_stop(1, answered="answered")), out(plan(), finish_stop(1), NO_ROLE),
            ),
            "finish marker written again, answer hidden in the read before": (
                out(plan(), finish_stop(1), NO_ROLE), out(plan(), finish_stop(1)),
            ),
            "stop marker written again, answer hidden in the read before": (
                out(plan(), rewritten, NO_ROLE), out(plan(), rewritten),
            ),
            "answer posted after a read with the line": (
                out(plan(), questions("open"), NO_ROLE), out(plan(), questions("answered")),
            ),
        }
        for name, (before, after) in cases.items():
            with self.subTest(name):
                self.assertEqual(ran(before, after), MARKED)

    def test_hold_engages_while_the_lookup_keeps_failing(self):
        # every read has the failed lookup; each marker is fed back as the next run's RUNSTOP line
        stop = []
        for attempt in (1, 2, 3):
            read = out(UNKNOWN, *stop, NO_ROLE)
            self.assertFalse(RUN_MARKER.has_work.held(read), f"before run {attempt}")
            marked = ran(read, list(read), "planner")
            self.assertEqual(marked[:3], ("MARK", "100", str(attempt)))
            stop = [run_stop(int(marked[2]), plan_id=marked[1])]
        held = out(UNKNOWN, *stop, NO_ROLE)
        self.assertTrue(RUN_MARKER.has_work.held(held))
        self.assertEqual(alone(held), ("NONE", "held"))

    def test_hold_follows_the_counted_plan(self):
        held = RUN_MARKER.has_work.held
        self.assertTrue(held(out(plan(), run_stop(3))), "the lookup works again")
        newer = questions("open", created="2026-12-01T11:00:00Z")
        for name, read in {
            "no skipped line": out(UNKNOWN, run_stop(3)),
            "newer questions": out(UNKNOWN, newer, run_stop(3), NO_ROLE),
            "owner comment": out(plan(state="stale", reason="owner-comment"), run_stop(3), NO_ROLE),
            "issue edited": out(plan(state="stale", reason="issue-edited"), run_stop(3), NO_ROLE),
        }.items():
            with self.subTest(name):
                self.assertFalse(held(read))

    def test_writer_whose_lookup_fails_neither_releases_the_hold_nor_restarts_the_count(self):
        # with a working lookup the plan is stale by the writer's comment, so the markers say plan=-
        held = RUN_MARKER.has_work.held
        self.assertTrue(held(out(UNKNOWN, run_stop(3, plan_id="-"), NO_ROLE)))
        read = out(UNKNOWN, run_stop(2, plan_id="-"), NO_ROLE)
        self.assertEqual(ran(read, list(read), "planner"), ("MARK", "-", "3", "planner", "hold"))

    def spawns(self, working, pattern):
        """How many ticks start a run that leaves nothing, over a pattern of failed (True) and working lookups.
        One outcome per tick: the reads before and after the run see the same. Each marker is fed back; `working`
        is the PLAN line a working lookup prints."""
        stop, count = [], 0
        for failed in pattern:
            read = out(UNKNOWN, *stop, NO_ROLE) if failed else out(working, *stop)
            if RUN_MARKER.has_work.held(read):
                continue
            marked = ran(read, list(read), "planner")
            self.assertEqual(marked[0], "MARK")
            stop, count = [run_stop(int(marked[2]), plan_id=marked[1])], count + 1
        return count

    def test_the_hold_engages_when_each_tick_has_one_lookup_outcome(self):
        stale = plan(state="stale", reason="owner-comment")
        # a commenter without write access: the plan is current, three runs and then held.
        # a writer: at most one release, when a lookup works again after a count that was built without it
        for name, working, most in (("not a writer", plan(), 3), ("writer", stale, 6)):
            with self.subTest(name):
                worst = max(self.spawns(working, pattern) for pattern in itertools.product((True, False), repeat=10))
                self.assertEqual(worst, most)

    def test_writer_whose_lookup_fails_only_after_each_run_is_not_held(self):
        # known: the marker names the plan id, and the next read with a working lookup looks for plan=-
        stale = plan(state="stale", reason="owner-comment")
        stop = []
        for _tick in range(5):
            before = out(stale, *stop)
            self.assertFalse(RUN_MARKER.has_work.held(before))
            marked = ran(before, out(UNKNOWN, *stop, NO_ROLE), "planner")
            self.assertEqual(marked[:2], ("MARK", "100"))
            stop = [run_stop(int(marked[2]), plan_id=marked[1])]

    def test_a_release_that_cannot_be_read_does_not_count(self):
        # a writer released the count; while their role cannot be read it goes on
        released = out(plan(state="stale", reason="owner-comment"), run_stop(3, answered="answered"))
        unread = out(UNKNOWN, run_stop(3), NO_ROLE)
        self.assertEqual(ran(released, unread, "planner"), ("MARK", "100", "4", "planner", "hold"))
        self.assertEqual(ran(released, list(released), "planner"), ("MARK", "-", "1", "planner", "-"))
        # the marker written meanwhile names the plan, which the writer's comment made stale: dropped again
        recovered = out(plan(state="stale", reason="owner-comment"), run_stop(4))
        self.assertFalse(RUN_MARKER.has_work.held(recovered))

    def test_a_marker_on_plan_dash_uses_the_release_up(self):
        # newer than the writer's comment, so it stays unanswered when the lookup works again
        recovered = out(plan(state="stale", reason="owner-comment"), run_stop(4, plan_id="-"))
        self.assertTrue(RUN_MARKER.has_work.held(recovered))

    def test_a_hold_on_plan_dash_goes_on_while_the_lookup_fails(self):
        read = out(UNKNOWN, run_stop(3, plan_id="-"), NO_ROLE)
        self.assertTrue(RUN_MARKER.has_work.held(read))
        self.assertEqual(ran(read, list(read), "planner"), ("MARK", "-", "4", "planner", "hold"))

    def test_reset_under_a_failed_lookup_names_the_plan(self):
        after = out(UNKNOWN, run_stop(2), pushed(), NO_ROLE)
        self.assertEqual(ran(out(plan(), run_stop(2)), after), ("RESET", "100"))

    def test_without_the_line_those_changes_are_writes(self):
        self.assertEqual(ran(out(plan(), questions("open")), out(plan(), questions("answered"))), ("NONE", "result"))
        stale = plan(state="stale", reason="owner-comment")
        self.assertEqual(ran(out(plan()), out(stale)), ("NONE", "result"))

    def test_plans_that_are_not_taken_as_current(self):
        newer = questions("open", created="2026-12-01T11:00:00Z")
        cases = {
            "no skipped line": out(UNKNOWN),
            "newer questions": out(UNKNOWN, newer, NO_ROLE),
            "owner comment": out(plan(state="stale", reason="owner-comment"), NO_ROLE),
            "issue edited": out(plan(state="stale", reason="issue-edited"), NO_ROLE),
        }
        for name, read in cases.items():
            with self.subTest(name):
                self.assertEqual(alone(read)[:2], ("MARK", "-"))

    def test_older_questions_do_not_make_the_plan_stale(self):
        older = questions("answered", created="2026-12-01T09:00:00Z")
        self.assertEqual(alone(out(older, UNKNOWN, NO_ROLE))[:2], ("MARK", "100"))


class IncompleteReadTest(unittest.TestCase):
    INCOMPLETE = (
        "# SKIPPED account: no login",
        "# SKIPPED plan: the account is unknown",
        "# SKIPPED comments: something went wrong",
        "# SKIPPED comments: only the newest 100 of 80 comments were searched for mentions",
        "# SKIPPED comments: only the newest 100 of 100 comments were searched for mentions",
    )

    def test_no_marker_in_either_mode(self):
        for skipped in self.INCOMPLETE:
            with self.subTest(skipped):
                read = out(plan(), skipped)
                self.assertEqual(alone(read), ("NONE", "incomplete-read"))
                self.assertEqual(ran(out(plan()), read), ("NONE", "incomplete-read"))

    def test_no_reset_either(self):
        after = out(plan(), pushed(), run_stop(2), "# SKIPPED account: no login")
        self.assertEqual(ran(out(plan()), after), ("NONE", "incomplete-read"))

    def test_window_of_a_long_thread_is_complete(self):
        read = out(plan(), "# SKIPPED comments: only the newest 100 of 250 comments were searched for mentions")
        self.assertEqual(alone(read), ("MARK", "100", "1", "session", "-"))
        self.assertEqual(ran(read, list(read)), MARKED)


class ExemptionTest(unittest.TestCase):
    def check(self, read, reason, **kwargs):
        self.assertEqual(alone(read, **kwargs), ("NONE", reason))

    def counted_after_a_run(self, read):
        self.assertEqual(ran(read, list(read))[0], "MARK")

    def test_not_taken(self):
        self.check(out(plan()), "not-taken", not_taken=True)

    def test_nx_by_label_and_by_title(self):
        for read in (out(labels="auto-work,nx-migrate"), out(name="chore: update Nx to 22.1.0")):
            self.check(read, "nx")
            self.counted_after_a_run(read)

    def test_feature(self):
        read = out(plan(), labels="auto-work,Feature")
        self.check(read, "feature")
        self.counted_after_a_run(read)

    def test_owner_step(self):
        read = out(plan(), labels="auto-work,Owner-Step")
        self.check(read, "owner-step")
        self.counted_after_a_run(read)

    def test_closed(self):
        self.check(out(plan(), state="closed"), "closed")

    def test_held(self):
        read = out(plan(), run_stop(3))
        self.check(read, "held")
        self.counted_after_a_run(read)

    def test_blocked(self):
        for name, blocker in {
            "open": line("BLOCKEDBY", "o/r#2", "open", "-"),
            "not planned": line("BLOCKEDBY", "o/r#2", "closed", "not_planned"),
            "unread": "# SKIPPED blocked-by: boom",
        }.items():
            with self.subTest(name):
                read = out(plan(), blocker)
                self.check(read, "blocked")
                self.counted_after_a_run(read)

    def test_completed_blocker_is_counted(self):
        self.assertEqual(alone(out(plan(), line("BLOCKEDBY", "o/r#2", "closed", "completed")))[0], "MARK")

    def test_blocker_lines_are_not_compared(self):
        before = out(plan(), line("BLOCKEDBY", "o/r#2", "open", "-"))
        after = out(plan(), line("BLOCKEDBY", "o/r#2", "closed", "completed"))
        self.assertEqual(ran(before, after), MARKED)

    def test_open_questions_with_the_waiting_label(self):
        read = out(questions(), labels="auto-work,needs-decision")
        self.check(read, "questions-open")
        self.counted_after_a_run(read)

    def test_open_questions_without_the_label_are_counted(self):
        self.assertEqual(alone(out(questions())), ("MARK", "-", "1", "session", "-"))

    def test_answered_questions_with_the_label_are_counted(self):
        read = out(questions("answered"), labels="needs-decision")
        self.assertEqual(alone(read)[0], "MARK")

    def test_parked(self):
        read = out(plan(), pushed(), finish_stop(2))
        self.check(read, "parked")
        self.counted_after_a_run(read)

    def stub_checks(self, green):
        calls = []

        def checks_green(repo, pull):
            calls.append((repo, pull))
            return green

        original = RUN_MARKER.has_work.checks_green
        RUN_MARKER.has_work.checks_green = checks_green
        self.addCleanup(setattr, RUN_MARKER.has_work, "checks_green", original)
        return calls

    def test_own_pr_waiting_for_a_person(self):
        calls = self.stub_checks(True)
        for reason in ("review", "conflict"):
            with self.subTest(reason):
                read = out(plan(), resume(marker=HEAD[:12], reason=reason))
                self.check(read, "waiting-pr")
                self.counted_after_a_run(read)
        self.assertEqual(calls, [])

    def test_own_pr_waiting_for_checks(self):
        calls = self.stub_checks(False)
        read = out(plan(), resume(marker=HEAD, reason="pending-check"))
        self.check(read, "waiting-pr")
        self.assertEqual(calls, [("o/r", "#9")])

    def test_pending_check_pr_with_green_checks_is_counted(self):
        self.stub_checks(True)
        self.assertEqual(alone(out(plan(), resume(marker=HEAD, reason="pending-check")))[0], "MARK")

    def test_conflicting_pending_check_pr_is_counted_without_reading_checks(self):
        calls = self.stub_checks(False)
        read = out(plan(), resume(marker=HEAD, reason="pending-check", mergeable="conflicting"))
        self.assertEqual(alone(read)[0], "MARK")
        self.assertEqual(calls, [])

    def test_answered_or_outdated_stop_marker_is_counted(self):
        for read in (
            out(plan(), resume(marker=HEAD, reason="review", answered="answered")),
            out(plan(), resume(marker=OTHER_HEAD, reason="review")),
            out(plan(), resume()),
        ):
            self.assertEqual(alone(read)[0], "MARK")

    def test_branch_or_pr_on_another_plan(self):
        for read in (out(plan(), pushed(plan_id=99)), out(plan(), resume(plan_id=99))):
            self.check(read, "foreign")
            self.counted_after_a_run(read)

    def test_adopted_plan_is_not_foreign(self):
        self.assertEqual(alone(out(plan(adopted=99), pushed(plan_id=99)))[0], "MARK")


class AttemptTest(unittest.TestCase):
    def test_attempt_and_plan(self):
        cases = {
            "no marker": (out(plan()), ("MARK", "100", "1", "session", "-")),
            "same plan": (out(plan(), run_stop(1)), ("MARK", "100", "2", "session", "-")),
            "other plan": (out(plan(), run_stop(2, plan_id=99)), ("MARK", "100", "1", "session", "-")),
            "answered": (out(plan(), run_stop(2, answered="answered")), ("MARK", "100", "1", "session", "-")),
            "no plan": (out(run_stop(1, plan_id="-")), ("MARK", "-", "2", "session", "-")),
            "stale plan": (out(plan(state="stale"), run_stop(1)), ("MARK", "-", "1", "session", "-")),
            "after a reset": (out(plan(), run_stop(0)), ("MARK", "100", "1", "session", "-")),
            "third": (out(plan(), run_stop(2)), ("MARK", "100", "3", "session", "hold")),
        }
        for name, (read, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(alone(read), expected)

    def test_reason_is_the_agent_after_a_run(self):
        read = out(plan(), run_stop(2))
        self.assertEqual(ran(read, list(read), "planner"), ("MARK", "100", "3", "planner", "hold"))

    def test_values_come_from_the_read_after_the_run(self):
        # the lines that differ are excused by a skipped source, so the run is no result
        before = out(plan(), pushed())
        after = out(plan(), run_stop(1), "# SKIPPED pushed: boom")
        self.assertEqual(ran(before, after), ("MARK", "100", "2", "worker", "-"))


class ResetTest(unittest.TestCase):
    def test_write_with_an_open_count_resets(self):
        self.assertEqual(ran(out(plan(), run_stop(2)), out(plan(), run_stop(2), pushed())), ("RESET", "100"))

    def test_reset_without_a_current_plan(self):
        after = out(run_stop(1, plan_id="-"), pushed(plan_id="-"))
        self.assertEqual(ran(out(run_stop(1, plan_id="-")), after), ("RESET", "-"))

    def test_nothing_to_reset(self):
        cases = {
            "attempt 0": out(plan(), pushed(), run_stop(0)),
            "answered": out(plan(), pushed(), run_stop(2, answered="answered")),
            "other plan": out(plan(), pushed(), run_stop(2, plan_id=99)),
            "no marker": out(plan(), pushed()),
            "closed": out(plan(), pushed(), run_stop(2), state="closed"),
        }
        for name, after in cases.items():
            with self.subTest(name):
                self.assertEqual(ran(out(plan()), after), ("NONE", "result"))


class CommandTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def save(self, name, lines):
        path = self.dir / name
        path.write_text("".join(f"{entry}\n" for entry in lines), encoding="utf-8")
        return str(path)

    def call(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=self.dir)

    def test_single_read(self):
        done = self.call(self.save("only", out(plan(), run_stop(2))))
        self.assertEqual((done.returncode, done.stdout), (0, "MARK\t100\t3\tsession\thold\n"))

    def test_two_reads(self):
        before = self.save("before", out(plan(), run_stop(1)))
        after = self.save("after", out(plan(), run_stop(1), pushed()))
        done = self.call("--before", before, "--agent", "worker", after)
        self.assertEqual((done.returncode, done.stdout), (0, "RESET\t100\n"))

    def test_not_taken(self):
        done = self.call("--not-taken", self.save("only", out(plan())))
        self.assertEqual((done.returncode, done.stdout), (0, "NONE\tnot-taken\n"))

    def test_unreadable_checks_exit_2_without_output(self):
        path = self.save("only", out(plan(), resume(marker=HEAD, reason="pending-check")))
        empty_path = self.dir / "bin"
        empty_path.mkdir()  # no `gh` to be found
        done = subprocess.run(
            [sys.executable, str(SCRIPT), path], capture_output=True, text=True, env={"PATH": str(empty_path)},
        )
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("gh not found", done.stderr)

    def test_errors_exit_2_without_output(self):
        good = self.save("good", out(plan()))
        no_issue = self.save("no-issue", [title()])
        empty = self.save("empty", [])
        short = self.save("short", out(line("PLAN", 100, "current")))
        cases = {
            "no argument": [],
            "missing file": [str(self.dir / "nothing")],
            "no ISSUE line": [no_issue],
            "empty file": [empty],
            "wrong field count": [short],
            "unreadable before": ["--before", no_issue, "--agent", "worker", good],
            "not-taken with before": ["--not-taken", "--before", good, "--agent", "worker", good],
            "before without agent": ["--before", good, good],
            "agent without before": ["--agent", "worker", good],
            "bad agent": ["--before", good, "--agent", "reviewer", good],
        }
        for name, args in cases.items():
            with self.subTest(name):
                done = self.call(*args)
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.assertTrue(done.stderr.strip())


if __name__ == "__main__":
    unittest.main()
