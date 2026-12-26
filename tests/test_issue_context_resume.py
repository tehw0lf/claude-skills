"""Tests of the RESUME, STOPTEXT and ANSWER lines that print_resume of issue-context.py (work-issue) writes.

No network and no `gh`: the script is loaded by path (its name has a hyphen) and the functions that call `gh`
(`graphql`, `role_of`) are replaced by stubs. Run from the repository root: python3 -m unittest discover -s tests
"""
import contextlib
import importlib.util
import io
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "work-issue" / "skills" / "work-issue" / "scripts" / "issue-context.py"

HEAD = "a" * 40
ACCOUNT = "owner"
ROLES = {"writer": ("write", None), "reader": ("read", None), "unknown": (None, "HTTP 404")}
STOP = f"<!-- work-issue:stopped head={HEAD} reason=blocking -->\n\nA finding needs a decision."
VERDICT = f"## Independent local review\n\nReviewed head: {HEAD}\n"


def load():
    spec = importlib.util.spec_from_file_location("issue_context_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def comment(number, author, body, kind="User"):
    """A comment node as PULL_QUERY returns it; `number` also orders the comments in time."""
    return {
        "databaseId": number,
        "body": body,
        "createdAt": f"2026-01-01T00:00:{number:02d}Z",
        "author": {"login": author, "__typename": kind},
    }


def resume(comments, body=""):
    """The lines print_resume writes for one own open pull request with these comments, split into fields."""
    module = load()  # a fresh module per call: the script remembers the authors it already reported
    pull = {"body": body, "headRefOid": HEAD, "mergeable": "MERGEABLE",
            "comments": {"totalCount": len(comments), "nodes": comments}}
    module.graphql = lambda query, **variables: ({"repository": {"pullRequest": pull}}, None)
    module.role_of = lambda repo, login: ROLES[login]
    pulls = {7: ("closes", {"state": "OPEN", "author": {"login": ACCOUNT},
                            "headRepository": {"nameWithOwner": "o/r"}})}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        module.print_resume("o/r", "o", "r", 3, pulls, ACCOUNT, None)
    return [line.split("\t") for line in out.getvalue().splitlines()]


def of_kind(lines, kind):
    return [fields for fields in lines if fields[0] == kind]


class AnswerLineTest(unittest.TestCase):
    def assert_resume(self, lines, answered):
        (fields,) = of_kind(lines, "RESUME")
        self.assertEqual(len(fields), 10)
        self.assertEqual(fields[1:3], ["#7", HEAD])
        self.assertEqual(fields[9], answered)

    def test_resume_line_carries_the_facts_of_the_pull_request(self):
        # different heads and reasons, so that a field taken from the wrong comment shows up
        old_head, verdict_head, marker_head = "b" * 40, "c" * 40, "d" * 12
        lines = resume(
            [
                comment(1, ACCOUNT, VERDICT.replace(HEAD, old_head)),
                comment(2, ACCOUNT, STOP.replace("reason=blocking", "reason=other")),
                comment(3, ACCOUNT, VERDICT.replace(HEAD, verdict_head)),
                comment(4, ACCOUNT, STOP.replace(HEAD, marker_head)),
                comment(5, ACCOUNT, "An answer."),
            ],
            body="Plan: https://github.com/o/r/issues/3#issuecomment-55",
        )
        self.assertEqual(
            of_kind(lines, "RESUME"),
            [["RESUME", "#7", HEAD, "55", "mergeable", verdict_head, "2", marker_head, "blocking", "answered"]],
        )

    def test_trusted_comments_after_the_marker_are_printed_in_order(self):
        body = "Fix it:\tuse the  other name.\nThanks, Jürgen ANSWER\t#7"
        lines = resume([
            comment(1, ACCOUNT, VERDICT),
            comment(2, ACCOUNT, STOP),
            comment(3, ACCOUNT, body),
            comment(4, "writer", "Agreed."),
        ])
        self.assert_resume(lines, "answered")
        self.assertEqual([fields[0] for fields in lines], ["RESUME", "STOPTEXT", "ANSWER", "ANSWER"])
        first, second = of_kind(lines, "ANSWER")
        self.assertEqual(first[:5], ["ANSWER", "#7", "3", ACCOUNT, "2026-01-01T00:00:03Z"])
        self.assertEqual(second[:5], ["ANSWER", "#7", "4", "writer", "2026-01-01T00:00:04Z"])
        self.assertEqual(len(first), 6)
        self.assertTrue(first[5].isascii())
        self.assertEqual(json.loads(first[5]), body)
        self.assertEqual(json.loads(second[5]), "Agreed.")

    def test_other_comments_are_no_answer(self):
        later_stop = STOP.replace("reason=blocking", "reason=other")
        cases = {
            "before the marker": [comment(1, ACCOUNT, "Early remark."), comment(2, ACCOUNT, STOP)],
            "verdict": [comment(2, ACCOUNT, STOP), comment(3, ACCOUNT, VERDICT)],
            "stop marker of a writer": [comment(2, ACCOUNT, STOP), comment(3, "writer", later_stop)],
            "before a later stop marker": [
                comment(2, ACCOUNT, STOP), comment(3, ACCOUNT, "Old answer."), comment(4, ACCOUNT, later_stop),
            ],
            "read role": [comment(2, ACCOUNT, STOP), comment(3, "reader", "Do it.")],
            "bot": [comment(2, ACCOUNT, STOP), comment(3, "writer", "Do it.", kind="Bot")],
            "unreadable role": [comment(2, ACCOUNT, STOP), comment(3, "unknown", "Do it.")],
        }
        for name, comments in cases.items():
            with self.subTest(name):
                lines = resume(comments)
                self.assert_resume(lines, "-")
                self.assertEqual(of_kind(lines, "ANSWER"), [])
                # with a real answer behind it, that one is the only ANSWER line
                lines = resume(comments + [comment(9, ACCOUNT, "Real answer.")])
                self.assert_resume(lines, "answered")
                self.assertEqual([fields[2] for fields in of_kind(lines, "ANSWER")], ["9"])

    def test_without_a_stop_marker_there_is_no_answer(self):
        comments = [comment(1, ACCOUNT, VERDICT), comment(3, ACCOUNT, "A remark.")]
        lines = resume(comments)
        self.assert_resume(lines, "-")
        self.assertEqual(of_kind(lines, "ANSWER"), [])
        # the same comment is an answer once a marker stands before it
        lines = resume([comments[0], comment(2, ACCOUNT, STOP), comments[1]])
        self.assert_resume(lines, "answered")
        self.assertEqual([fields[2] for fields in of_kind(lines, "ANSWER")], ["3"])

    def test_the_text_of_the_newest_stop_marker_is_printed(self):
        old = STOP.replace("A finding", "The old finding")
        newest = STOP.replace("A finding needs a decision.", "1. A finding.\n\n- **A:** fix it\n- **B:** waive finding 1 – Jürgen")
        lines = resume([
            comment(1, ACCOUNT, VERDICT),
            comment(2, ACCOUNT, old),
            comment(3, ACCOUNT, newest),
            comment(4, "writer", STOP),  # only the account the agents act as writes markers
            comment(5, ACCOUNT, "B"),
        ])
        self.assertEqual([fields[0] for fields in lines], ["RESUME", "STOPTEXT", "ANSWER"])
        (fields,) = of_kind(lines, "STOPTEXT")
        self.assertEqual(len(fields), 6)
        self.assertEqual(fields[:5], ["STOPTEXT", "#7", "3", "2026-01-01T00:00:03Z", "-"])
        self.assertTrue(fields[5].isascii())
        self.assertEqual(json.loads(fields[5]), newest)

    def test_without_a_stop_marker_there_is_no_stop_text(self):
        lines = resume([comment(1, ACCOUNT, VERDICT), comment(2, "writer", STOP)])
        self.assertEqual(of_kind(lines, "STOPTEXT"), [])

    def test_a_verdict_after_the_marker_is_named(self):
        before = [comment(1, ACCOUNT, VERDICT), comment(2, ACCOUNT, STOP), comment(3, ACCOUNT, "B")]
        cases = {
            "own verdict": (comment(4, ACCOUNT, VERDICT), "2026-01-01T00:00:04Z"),
            "verdict text of a writer": (comment(4, "writer", VERDICT), "-"),
            "own remark": (comment(4, ACCOUNT, "A remark."), "-"),
        }
        for name, (later, expected) in cases.items():
            with self.subTest(name):
                (fields,) = of_kind(resume(before + [later]), "STOPTEXT")
                self.assertEqual(fields[4], expected)
        # an answer given after the verdict is newer than the time on the line, the one before it is not
        lines = resume(before + [comment(4, ACCOUNT, VERDICT), comment(5, ACCOUNT, "C")])
        (fields,) = of_kind(lines, "STOPTEXT")
        self.assertEqual([answer[4] > fields[4] for answer in of_kind(lines, "ANSWER")], [False, True])
        # a marker written after that verdict starts over
        lines = resume(before + [comment(4, ACCOUNT, VERDICT), comment(5, ACCOUNT, STOP)])
        (fields,) = of_kind(lines, "STOPTEXT")
        self.assertEqual(fields[2:5], ["5", "2026-01-01T00:00:05Z", "-"])


if __name__ == "__main__":
    unittest.main()
