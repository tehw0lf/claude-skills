"""Black-box test of plugins/inbox/skills/inbox/scripts/collect.py --owner: the --contributed mode and the
names of the failed queries, and the labels of an issue (the query and the `# SKIPPED labels` line), against a
fake `gh`.

No network and no `gh` login are needed. The script is run as a subprocess with a fake `gh` first on PATH;
the fake answers from a fixture (tests/fixtures/collect/<name>.json, GitHub's GraphQL shape, written by hand,
never checked against GitHub's schema) and logs every call. XDG_CACHE_HOME and XDG_CONFIG_HOME point into the
test's temporary directory, so the real cache, lock and ignore file are never touched.
Run from the repository root: python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "inbox" / "skills" / "inbox" / "scripts" / "collect.py"
FIXTURES = ROOT / "tests" / "fixtures" / "collect"

FAKE_GH = '''#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["api", "graphql"]:
    fields = dict(a.split("=", 1) for a in args[2:] if "=" in a and not a.startswith("-"))
    query = fields.get("query", "")
    fixture = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if "repositoriesContributedTo" in query:
        kind = "contributed"
        answer = fixture["contributed"].get(fields.get("cursor", ""))
    elif "repositoryOwner" in query:
        kind = "repositories"
        answer = fixture["repositories"]
    elif "search(" in query:
        kind = "search"
        answer = fixture["search"]
    elif "repository(" in query:  # after repositoryOwner, whose name contains "repository"
        kind = "repository"
        answer = fixture.get("repository", {{}}).get(fields.get("owner", "") + "/" + fields.get("name", ""))
    else:
        sys.exit("fake gh: unexpected query %r" % (query,))
    if os.environ.get("FAKE_GH_FAIL") == kind:
        sys.exit("fake gh: HTTP 502 for " + kind)
    if answer is None:
        sys.exit("fake gh: no recorded answer for %r" % (args,))
    print(json.dumps(answer))
elif len(args) > 1 and args[0] == "api" and "code-scanning" in args[1]:
    print("0\\t")
elif len(args) > 1 and args[0] == "api" and "actions/runs" in args[1]:
    print("[]")
else:
    sys.exit("fake gh: unexpected call %r" % (args,))
'''


class CollectOwner(unittest.TestCase):
    def run_script(self, args, fail=None, fixture=None, ignore=None):
        """Run the script with `args` against tests/fixtures/collect/owner.json, or against `fixture` (a dict)
        when given; `ignore` is the text of the inbox-ignore file.
        Return (CompletedProcess, [kind of each graphql call], cursors of the contributed calls).
        The fields of each graphql call ({"kind", "query", "q", "owner", "name", ...}) are left in
        self.graphql_calls."""
        with tempfile.TemporaryDirectory() as tmp:
            gh = Path(tmp) / "gh"
            gh.write_text(FAKE_GH.format(python=sys.executable))
            gh.chmod(0o755)
            log = Path(tmp) / "calls.log"
            fixture_file = FIXTURES / "owner.json"
            if fixture is not None:
                fixture_file = Path(tmp) / "fixture.json"
                fixture_file.write_text(json.dumps(fixture))
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                       FAKE_GH_FIXTURE=str(fixture_file), FAKE_GH_LOG=str(log),
                       XDG_CACHE_HOME=str(Path(tmp) / "cache"), XDG_CONFIG_HOME=str(Path(tmp) / "config"))
            if ignore is not None:
                (Path(tmp) / "config").mkdir()
                (Path(tmp) / "config" / "inbox-ignore").write_text(ignore)
            env.pop("INBOX_OWNER", None)
            env.pop("FAKE_GH_FAIL", None)
            if fail:
                env["FAKE_GH_FAIL"] = fail
            proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                                  env=env, timeout=60)
            calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        queries = []
        cursors = []
        self.graphql_calls = []
        for call in calls:
            if call[:2] != ["api", "graphql"]:
                continue
            fields = dict(a.split("=", 1) for a in call[2:] if "=" in a and not a.startswith("-"))
            query = fields["query"]
            kind = ("contributed" if "repositoriesContributedTo" in query else
                    "repositories" if "repositoryOwner" in query else
                    "search" if "search(" in query else "repository")
            queries.append(kind)
            self.graphql_calls.append(dict(fields, kind=kind))
            if kind == "contributed":
                cursors.append(fields.get("cursor"))
        return proc, queries, cursors

    def calls_of(self, kind):
        return [call for call in self.graphql_calls if call["kind"] == kind]

    def header(self, proc):
        return dict(part.split("=", 1) for part in proc.stdout.splitlines()[0].split()[1:])

    def issues_fixture(self, *labels):
        """owner.json with one search hit in acme/full per (number, labels returned, totalCount)."""
        fixture = json.loads((FIXTURES / "owner.json").read_text())
        nodes = [{"__typename": "Issue", "number": number, "title": "t", "url": "https://github.com/x",
                  "updatedAt": "2026-01-01T00:00:00Z", "author": {"__typename": "User", "login": "someone"},
                  "labels": {"totalCount": total, "nodes": [{"name": f"l{i}"} for i in range(returned)]},
                  "repository": {"nameWithOwner": "acme/full"}, "assignees": {"nodes": []},
                  "closedByPullRequestsReferences": {"nodes": []}}
                 for number, returned, total in labels]
        fixture["search"]["data"]["search"].update(issueCount=len(nodes), nodes=nodes)
        return fixture

    def label_lines(self, proc):
        return [line for line in proc.stdout.splitlines() if line.startswith("# SKIPPED labels")]

    def issue_refs(self, proc):
        return [line.split("\t")[3] for line in proc.stdout.splitlines() if line.startswith("5\tISSUE\t")]

    def test_cut_label_list_is_reported(self):
        proc, _, _ = self.run_script(["--owner", "acme"], fixture=self.issues_fixture((7, 100, 101)))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.label_lines(proc), ["# SKIPPED labels acme/full#7: only 100 of 101 labels were read"])
        self.assertEqual(self.issue_refs(proc), ["#7"])

    def test_search_asks_for_100_labels(self):
        self.run_script(["--owner", "acme"])
        (call,) = self.calls_of("search")
        self.assertIn("labels(first: 100) { totalCount nodes { name } }", call["query"])

    def test_complete_label_list_is_not_reported(self):
        proc, _, _ = self.run_script(["--owner", "acme"], fixture=self.issues_fixture((1, 100, 100), (2, 0, 0)))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.label_lines(proc), [])
        self.assertEqual(sorted(self.issue_refs(proc)), ["#1", "#2"])

    def test_ignored_issue_is_not_reported(self):
        proc, _, _ = self.run_script(["--owner", "acme"], fixture=self.issues_fixture((7, 100, 101)),
                                     ignore="acme/full#7\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.label_lines(proc), [])
        self.assertEqual(self.issue_refs(proc), [])

    def test_default_n_and_filter(self):
        proc, queries, cursors = self.run_script(["--owner", "Acme", "--contributed"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        head = self.header(proc)
        self.assertEqual(head["scope"], "Acme")
        self.assertEqual(head["contributed"], "30")
        # owner match is case-insensitive; the other owner, the archived repository and the fork are dropped
        self.assertEqual(head["repos"], "4")
        self.assertEqual(head["owners"], "Acme")
        self.assertEqual(cursors, [None, "c1"])
        self.assertNotIn("repositories", queries)
        self.assertIn("search", queries)
        self.assertIn(" scope=Acme contributed=30 generated=", proc.stdout.splitlines()[0])

    def test_limit_stops_paging(self):
        proc, queries, cursors = self.run_script(["--owner", "acme", "--contributed", "2"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.header(proc)["contributed"], "2")
        self.assertEqual(self.header(proc)["repos"], "2")
        self.assertEqual(cursors, [None])  # two repositories on the first page: the second page is not asked

    def test_limit_across_pages(self):
        proc, queries, cursors = self.run_script(["--owner", "acme", "--contributed", "3"])
        self.assertEqual(self.header(proc)["repos"], "3")
        self.assertEqual(cursors, [None, "c1"])

    def test_empty_result(self):
        proc, _, _ = self.run_script(["--owner", "nobody", "--contributed"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.header(proc)["repos"], "0")
        self.assertIn("# NOTICE none of nobody's repositories that are neither archived nor forks is among the "
                      "viewer's recent contributions", proc.stdout)

    def test_rejected_arguments(self):
        for args in (["--contributed"], ["--repo", "a/b", "--contributed"], ["--here", "--contributed"],
                     ["--summary", "--contributed"], ["--contributed", "--owner", "acme"],
                     ["--owner", "acme", "--contributed", "0"], ["--owner", "acme", "--contributed", "x"],
                     ["--owner", "acme", "--contributed", "-1"], ["--owner", "acme", "--contributed", "2", "3"]):
            with self.subTest(args=args):
                proc, queries, _ = self.run_script(args)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("--contributed", proc.stderr)
                self.assertEqual(queries, [])

    def test_full_run_unchanged(self):
        proc, queries, _ = self.run_script(["--owner", "acme"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("contributed", queries)
        self.assertNotIn("repository", queries)
        self.assertEqual([call["q"] for call in self.calls_of("search")], ["user:acme is:open archived:false"])
        self.assertNotIn("contributed=", proc.stdout.splitlines()[0])
        self.assertEqual(self.header(proc)["repos"], "1")

    def test_contributed_query_is_light(self):
        self.run_script(["--owner", "Acme", "--contributed"])
        for call in self.calls_of("contributed"):
            self.assertNotIn("vulnerabilityAlerts", call["query"])
            self.assertNotIn("statusCheckRollup", call["query"])

    def test_details_read_per_kept_repository(self):
        proc, _, _ = self.run_script(["--owner", "Acme", "--contributed"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # one call per kept repository (from a thread pool, so in any order); none for the other owner, the
        # archived one or the fork
        self.assertEqual(sorted((call["owner"], call["name"]) for call in self.calls_of("repository")),
                         sorted([("Acme", "one"), ("acme", "two"), ("ACME", "three"), ("acme", "four")]))
        self.assertEqual(self.header(proc)["repos"], "4")
        rows = [line.split("\t") for line in proc.stdout.splitlines() if not line.startswith("#")]
        self.assertIn(["1", "SECURITY", "acme/two", "dependabot", "1 open, max high"],
                      [row[:5] for row in rows])

    def test_search_covers_listed_repositories(self):
        proc, _, _ = self.run_script(["--owner", "Acme", "--contributed"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([call["q"] for call in self.calls_of("search")],
                         ["repo:Acme/one repo:acme/two repo:ACME/three repo:acme/four is:open archived:false"])

    def test_empty_list_runs_no_search(self):
        proc, queries, _ = self.run_script(["--owner", "nobody", "--contributed"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(set(queries), {"contributed"})
        self.assertEqual(self.header(proc)["repos"], "0")
        self.assertIn("# NOTICE", proc.stdout)

    def test_search_chunks(self):
        names = [f"many/r{i:02}" for i in range(35)]
        node = {"url": "https://github.com/x", "viewerCanAdminister": True, "hasVulnerabilityAlertsEnabled": True,
                "vulnerabilityAlerts": {"totalCount": 0, "nodes": []}, "defaultBranchRef": None}
        fixture = {
            "contributed": {"": {"data": {"viewer": {"repositoriesContributedTo": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [{"owner": {"login": "many"}, "isArchived": False, "isFork": False, "nameWithOwner": name}
                          for name in names]}}}}},
            "repository": {name: {"data": {"repository": dict(node, nameWithOwner=name)}} for name in names},
            "search": json.loads((FIXTURES / "owner.json").read_text())["search"],
        }
        proc, _, _ = self.run_script(["--owner", "many", "--contributed", "40"], fixture=fixture)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.header(proc)["repos"], "35")
        searches = [call["q"].split() for call in self.calls_of("search")]
        self.assertEqual(len(searches), 2)
        listed = []
        for words in searches:
            qualifiers = [word for word in words if word.startswith("repo:")]
            self.assertLessEqual(len(qualifiers), 30)
            self.assertNotIn("user:many", words)
            listed += [word[len("repo:"):] for word in qualifiers]
        self.assertEqual(sorted(listed), names)

    def test_failed_query_is_named(self):
        for fail, args in (("repositories", ["--owner", "acme"]), ("search", ["--owner", "acme"]),
                           ("contributed", ["--owner", "acme", "--contributed"]),
                           ("repository", ["--owner", "acme", "--contributed"])):
            with self.subTest(query=fail):
                proc, _, _ = self.run_script(args, fail=fail)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(f"collect.py: GitHub query {fail} failed:", proc.stderr)


if __name__ == "__main__":
    unittest.main()
