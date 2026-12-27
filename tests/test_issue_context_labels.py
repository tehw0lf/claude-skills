"""Tests of the labels of an issue as issue-context.py (work-issue) reads and reports them.

No network and no `gh`: the script is loaded by path (its name has a hyphen), `main()` is run and the functions
that call `gh` or `git` (`graphql`, `run`, `local_repository`) are replaced by stubs. The stub never checks the
query, so one test reads `QUERY` itself. Run from the repository root: python3 -m unittest discover -s tests
"""
import contextlib
import importlib.util
import io
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "work-issue" / "skills" / "work-issue" / "scripts" / "issue-context.py"


def load():
    spec = importlib.util.spec_from_file_location("issue_context_labels_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def answer(labels):
    """The data QUERY returns for an open issue with this `labels` value and nothing else on it."""
    empty = {"totalCount": 0, "nodes": []}
    issue = {
        "__typename": "Issue", "title": "A title", "state": "OPEN", "body": "", "lastEditedAt": None,
        "author": {"__typename": "User", "login": "owner"},
        "labels": labels, "assignees": dict(empty), "blockedBy": dict(empty), "comments": dict(empty),
        "closedByPullRequestsReferences": dict(empty), "timelineItems": dict(empty),
    }
    return {"repository": {"nameWithOwner": "o/r", "defaultBranchRef": {"name": "main"},
                           "issueOrPullRequest": issue}}


def connection(total, *names):
    return {"totalCount": total, "nodes": [{"name": name} for name in names]}


def lines(labels, reason=None):
    """The ISSUE line (split into fields) and the `# SKIPPED labels` lines main() prints."""
    module = load()
    module.graphql = lambda query, **variables: (answer(labels), reason)
    module.run = lambda args: ("", None)
    module.local_repository = lambda: ("o/r", None)
    out = io.StringIO()
    with mock.patch.object(sys, "argv", ["issue-context.py", "3"]), contextlib.redirect_stdout(out):
        module.main()
    printed = out.getvalue().splitlines()
    (issue,) = [line.split("\t") for line in printed if line.startswith("ISSUE\t")]
    return issue, [line for line in printed if line.startswith("# SKIPPED labels")]


class LabelsTest(unittest.TestCase):
    def test_a_cut_list_is_reported_and_the_read_labels_are_printed(self):
        issue, skips = lines(connection(3, "bug", "auto-work"))
        self.assertEqual(skips, ["# SKIPPED labels: only 2 of 3 labels were read"])
        self.assertEqual(issue[5], "bug,auto-work")

    def test_the_query_asks_for_the_total_and_for_a_full_page(self):
        module = load()
        found = re.search(r"\blabels\(first: (\d+)\) \{([^{}]*\{[^{}]*\}[^{}]*)\}", module.QUERY)
        self.assertIsNotNone(found)
        self.assertEqual(int(found.group(1)), module.PAGE)
        self.assertRegex(found.group(2), r"\btotalCount\b")

    def test_a_complete_list_is_not_reported(self):
        issue, skips = lines(connection(2, "bug", "auto-work"))
        self.assertEqual(skips, [])
        self.assertEqual(issue[5], "bug,auto-work")

    def test_an_issue_without_labels_is_not_reported(self):
        issue, skips = lines(connection(0))
        self.assertEqual(skips, [])
        self.assertEqual(issue[5], "-")

    def test_an_unread_list_gets_one_line_with_the_error(self):
        issue, skips = lines(None, reason="Something went wrong")
        self.assertEqual(skips, ["# SKIPPED labels: Something went wrong"])
        self.assertEqual(issue[5], "-")


if __name__ == "__main__":
    unittest.main()
