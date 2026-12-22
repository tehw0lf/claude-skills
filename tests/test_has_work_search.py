"""Tests of how has-work.py reads the issue search of an --owner argument: page by page in the single check, all
pages in list mode.

No network and no `gh`: the script is loaded by path (its name has a hyphen), run() is replaced by a paged search
that records the requested pages, and context() by a stub. Run from the repository root:
python3 -m unittest discover -s tests
"""
import contextlib
import importlib.util
import io
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "work-issue" / "skills" / "orchestrate-issue" / "scripts" / "has-work.py"


def load():
    spec = importlib.util.spec_from_file_location("has_work_search", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HAS_WORK = load()
BLOCKED = "BLOCKEDBY\to/r#999999\topen\t-"


def item(number, repo="o/r"):
    return {
        "number": number, "repository_url": f"https://api.github.com/repos/{repo}",
        "labels": [{"name": "auto-work"}], "title": "Fix a bug",
    }


def page(items, total, incomplete=False):
    return {"total_count": total, "incomplete_results": incomplete, "items": items}


def pages_of(items):
    return [page(items[start:start + 100], len(items)) for start in range(0, len(items), 100)]


class SearchTest(unittest.TestCase):
    def setUp(self):
        for name in ("run", "context"):
            self.addCleanup(setattr, HAS_WORK, name, getattr(HAS_WORK, name))
        self.pages, self.free, self.requested, self.read = [], set(), [], []
        HAS_WORK.run = self.run_stub
        HAS_WORK.context = self.context_stub

    def run_stub(self, args):
        if args[:3] == ["gh", "issue", "list"]:
            raise HAS_WORK.Failure("gh issue list failed")
        if args[:2] == ["gh", "api"] and args[2].startswith("users/"):
            return "o\n"
        self.assertIn("search/issues", args)
        number = next((int(arg[5:]) for arg in args if arg.startswith("page=")), 1)
        self.requested.append(number)
        return json.dumps(self.pages[number - 1])

    def context_stub(self, repo, number):
        self.read.append(f"{repo}#{number}")
        return [] if f"{repo}#{number}" in self.free else [BLOCKED]

    def call(self, function, targets=(), owners=("o",)):
        """(exit code or the Failure, stdout)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                function("auto-work", list(targets), list(owners))
            except SystemExit as done:
                return done.code, out.getvalue()
            except HAS_WORK.Failure as failure:
                return failure, out.getvalue()
        self.fail("neither exit nor Failure")

    def single(self, **kwargs):
        return self.call(HAS_WORK.first_hit, **kwargs)

    def listed(self, **kwargs):
        return self.call(HAS_WORK.every_hit, **kwargs)

    def assert_failure(self, result, text):
        code, out = result
        self.assertIsInstance(code, HAS_WORK.Failure)
        self.assertIn(text, str(code))
        self.assertEqual(out, "")

    def test_the_only_hit_is_on_page_two(self):
        self.pages = pages_of([item(number) for number in range(1, 151)])
        self.free = {"o/r#101"}
        self.assertEqual(self.single(), (0, "WORK\to/r#101\tlabel\n"))
        self.assertEqual(self.requested, [1, 2])

    def test_no_hit_on_any_page(self):
        self.pages = pages_of([item(number) for number in range(1, 251)])
        self.assertEqual(self.single(), (1, "NONE\n"))
        self.assertEqual(self.requested, [1, 2, 3])
        self.assertEqual(len(self.read), 250)

    def test_a_hit_on_page_one_requests_no_further_page(self):
        self.pages = pages_of([item(number) for number in range(1, 151)])
        self.free = {"o/r#1"}
        self.assertEqual(self.single(), (0, "WORK\to/r#1\tlabel\n"))
        self.assertEqual(self.requested, [1])

    def test_more_than_the_search_returns(self):
        self.pages = [page([item(1)], 1001)]
        self.free = {"o/r#1"}
        for name, call in (("single", self.single), ("all", self.listed)):
            with self.subTest(name):
                self.assert_failure(call(), "holds 1001 results")
        self.assertEqual(self.read, [])

    def test_a_broken_second_page(self):
        first = page([item(number) for number in range(1, 101)], 150)
        cases = {
            "incomplete": (page([item(101)], 150, incomplete=True), "incomplete result"),
            "empty before the total": (page([], 150), "returned 100 of 150 results"),
        }
        for name, (second, text) in cases.items():
            for mode, call in (("single", self.single), ("all", self.listed)):
                with self.subTest(name, mode=mode):
                    self.pages = [first, second]
                    self.assert_failure(call(), text)

    def test_the_total_shrinks_to_what_page_one_held(self):
        self.pages = [page([item(number) for number in range(1, 101)], 150), page([], 100)]
        self.assertEqual(self.single(), (1, "NONE\n"))
        self.assertEqual(self.requested, [1, 2])

    def test_list_mode_reads_every_page(self):
        self.pages = pages_of([item(number, "o/a" if number <= 100 else "o/b") for number in range(1, 151)])
        self.free = {"o/a#1", "o/b#101"}
        self.assertEqual(self.listed(), (0, "WORK\to/a#1\tlabel\nWORK\to/b#101\tlabel\n"))
        self.assertEqual(self.requested, [1, 2])

    def test_list_mode_prints_nothing_when_page_two_fails(self):
        self.pages = [page([item(number) for number in range(1, 101)], 150), page([], 150)]
        self.free = {"o/r#1"}
        self.assert_failure(self.listed(), "returned 100 of 150 results")
        self.assertEqual(self.read, [])

    def test_list_mode_names_a_repository_whose_listing_fails(self):
        self.assertEqual(
            self.listed(targets=["o/r"], owners=[]), (2, "ERROR\to/r\tgh issue list failed\n")
        )


if __name__ == "__main__":
    unittest.main()
