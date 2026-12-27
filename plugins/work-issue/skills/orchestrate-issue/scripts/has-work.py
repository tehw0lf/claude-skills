#!/usr/bin/env python3
"""Say whether a scheduled orchestrate-issue run has anything to do, without starting a session. Read-only: writes nothing on GitHub, clones nothing, changes no checkout. Meant for `ExecCondition=` of a systemd unit.

usage: has-work.py [--all] [--label <name>] [--owner <login>]... [<owner/repo>]...

  --label    the opt-in label (default `auto-work`)
  --all      list mode, for dispatch.py: one line per repository instead of stopping at the first hit
             (see "List mode" below)

Needs `gh` with the `repo` scope. For each argument, in the given order (the `owner/repo` arguments first, then the
`--owner` ones), it lists the open issues that carry the label and stops at the first hit. For
`owner/repo` that is one `gh issue list` (at most 1000); for `--owner` (an account or an organisation,
as for run-context.py; a bare word is an error) one issue search (`user:<login>`, archived repositories
left out, oldest first), read in pages of 100: the next page is requested only when no issue of the pages so far is
a hit, until there is a hit or all results have been seen. Each further issue without a hit costs one more
`issue-context.py` run (unless it is an Nx update issue, a feature issue or an owner step). The search index can lag behind a label set just before the
call, so such an issue is found by the next tick. Checking a page takes time, and an issue that leaves the search
meanwhile shifts the later results forward, so an issue at a page boundary can be missed in this check; the next
tick finds it. A search that reports itself incomplete, holds more than 1000 results or whose pages end before its
total is a failed check (255), unless a hit on an earlier page ended the check before that page was read. Every
listed issue that is none of a
recognised Nx update issue, a feature issue and an owner step (the first three rules) is read with
`issue-context.py` (work-issue skill),
and the rule per issue is:
  - a recognised Nx update issue (it carries the label `nx-migrate`, compared case-insensitively, or its title,
    stripped, contains `update` (not preceded by a letter, digit or `_`), whitespace, `nx`, whitespace, `to`,
    whitespace and then either a digit, optionally after a `v`, or `latest` not followed by a letter, digit, `_`
    or `-`, case-insensitively): no hit, and `issue-context.py` is not run
    for it. Nx updates are run with the `nx-migrate` skill or the `nx-migrator` agent, never through
    work-issue (the decision recorded in #356); the `orchestrate-issue` session replaces a mistaken `auto-work`
    on such an issue, this script stays read-only. The same rule is in run-context.py and in the text of
    `orchestrate-issue` and `propose-auto-work` (docs/coupling.md)
  - a feature issue (it carries the label `feature`, compared case-insensitively): no hit, and `issue-context.py` is
    not run for it. A feature is cut into sub-issues with the `plan-feature` skill and is never planned or worked
    itself; its sub-issues are issues like any other. The same rule is in the text of `plan-issue`, `work-issue`,
    `orchestrate-issue`, `propose-auto-work` and `inbox` (docs/coupling.md)
  - an owner step (it carries the label `owner-step`, compared case-insensitively): no hit, and `issue-context.py`
    is not run for it. A person does such a step by hand and closes the issue; `plan-feature` sets the label. The
    same rule is in the text of `plan-issue`, `work-issue`, `orchestrate-issue`, `propose-auto-work` and `inbox`
    (docs/coupling.md)
  - a blocked issue: no hit, also when it has an own PR or pushed branch. Blocked is a `BLOCKEDBY` line for an
    open issue, or for a closed one whose reason is not `completed`, or a `# SKIPPED blocked-by` line (the
    blockers could not be read). An issue with an open blocker is silent, whatever its other blockers are.
    Without one, the session could only report an issue with one of the other two, so it is named in one line
    on stderr, with what releases it: a closed blocker needs a person, who removes the "blocked by" relation or
    closes the blocker as `completed`; unread blockers are tried again at the next check. No exit code or stdout
    line changes
  - an issue with `needs-decision`: no hit while its newest `QUESTIONS` line is `open`, i.e. it waits
    for the owner. The planner removes the label only after it has read the answer, so a label-only
    test would skip an answered issue for good. The session does not read the label either: it decides
    by the `QUESTIONS` and `PLAN` lines, so an issue with the label and no questions of the account's
    own (a label set by hand) goes on to the next rule
  - an issue with a `RESUME` line whose stop marker names the PR's current head (compared by prefix)
    and is not `answered`: no hit, the PR waits. Reason `pending-check` is the exception: the worker
    stopped because a required check had not concluded, not for a person, so the issue is a hit at once,
    without reading the checks, when the PR's `RESUME` mergeable field is `conflicting` (a required check
    may never report on a conflicting head, and such a head cannot be merged whatever its checks say).
    Otherwise it is a hit once every required check of the default branch (active rulesets and classic branch protection, every
    page, as in run-context.py) is listed with the bucket `pass` in `gh pr checks --required --json
    name,bucket` on that PR: the same listing the worker stops on, so a PR is not released into a
    session that would stop again at the same check. A required check that is missing there, pending,
    skipped or red keeps it waiting: a red or skipped one for a person, who re-runs it or pushes, a
    missing or pending one for the next tick. No other reason is released here: a push or an owner
    comment on the PR does that, as in the session
  - an issue with a parked branch: no hit. Parked is a `PUSHED` line whose plan field equals the id of the
    `PLAN … current` line or the plan id that line adopts (its 7th field), together with a `FINISHSTOP` line (finish marker of a worker that stopped in finish
    mode) for the same branch with the same head (compared by prefix), the current plan id, attempt 2 or more and not
    `answered` (released by a matching `finish-released` marker of a writer). Attempt 1 (the one automatic
    retry), another head or another plan make it a hit again; so does a release marker, which keeps the plan
    current, so the retry is taken. A plain comment of a writer does not release: it makes the plan stale, and
    `parked` is then false because there is no `PLAN … current` line (a stale plan makes the issue a hit again: the session sends the planner, which asks the owner before it adopts a branch with such a marker)
  - an issue that is held back: a `RUNSTOP` line (the run marker the `orchestrate-issue` session writes after a run
    that left no write on GitHub) with attempt 3 or more, not `answered`, whose plan field is the id of the
    `PLAN … current` line (or `-` when there is no such line; the one exception is below): no hit, the third run in a row without result has
    happened (after a run with a result the session writes a marker with attempt 0, which resets the count).
    Attempts 1 and 2 are a hit (the retry). A later comment without a marker by ACCOUNT or an account with write
    access (`answered`) or a different current plan id makes it a hit again; so does a plan named by the marker
    that is no longer current (stale, for example after an edit of the issue text). A plan that is stale because
    the role of a later commenter cannot be read (`unknown-commenter` with `# SKIPPED permission`, and no
    questions newer than the plan) does not release a hold, whether the marker names that plan or `-`
    (`counted_plan`), and it does not set `answered` either: a writer's comment releases the hold only in a read
    that can read their role (ACCOUNT needs no lookup). A stop after a PR exists with a
    stop marker is decided by the `RESUME` rule (the session writes no run marker for an own PR waiting for a person
    or for checks); an own PR whose runs left no write and no stop marker (`RESUME … unknown`) is held from the
    third run too, and a push does not release it
  - an issue with a current plan and an own `PUSHED` or `RESUME` line whose plan field is neither `-`, nor the
    current plan id, nor the plan id it adopts: no hit. The session could only report it (the branch or PR
    is on another plan; the current plan stands, so a planner would change nothing)
  - any other issue: a hit

This is the simple test of the selection, not the whole of it. It does not look at the labeler's
permission, the edit history, an assignee other than the account, a pull request of somebody else that
already closes the issue; such an issue is a hit here and the session then
reports it and spawns nothing (from the third such run in a row on the same plan the run marker of the session holds it
back, rule above). An own conflicting PR is a hit too, and the session gives it to the
worker, which resolves a version-only conflict or stops with the marker `conflict`; the `RESUME` rule
above then holds the PR back. An own PR that does not link the current plan is a hit too, unless it
carries an unanswered stop marker on its head (the rule above does not compare the plan). A
`# SKIPPED resume` line leaves the PR unread, and the issue is a hit as before. The same holds for an
own pushed branch (a `PUSHED` line of issue-context.py) or own PR on a plan other than the current one and
the one it adopts, with a stale plan or none: it is a hit, and the session sends the planner, which adopts the
branch or PR (an `adopts=` plan) or asks the owner (a `needs-decision` question, which the rule above then
holds back). With a current plan the same line is no hit (rule above). One on the current plan or the plan
it adopts is finished or resumed by the worker, unless it is parked (rule above).

Output, one line:
  WORK  <owner/repo#n>  <label|answered-or-unasked|checks-green|conflicting>     a hit
  NONE                                                    no hit in any argument

Exit codes, as systemd.service(5) reads them for ExecCondition=:
  0    a hit: the unit goes on
  1    no hit: the unit is skipped and is not marked failed
  255  the check itself failed (bad argument, an owner that does not exist, `gh` missing or failing,
       time-out, an incomplete search, more than 1000 search results, search pages that end before the total,
       an unexpected error,
       or `issue-context.py` reporting `# SKIPPED account` or `plan`, or `# SKIPPED comments` while it
       printed no `QUESTIONS` line or for any reason but a thread of more than 100 comments, which leaves the
       questions unreadable, the required checks of a repository with a `pending-check` marker that
       cannot be read in full, or `gh pr checks` failing for any reason but "no checks reported" or
       "no required checks reported"):
       the unit is marked failed and no session starts. A `QUESTIONS` line is used as it stands under the `# SKIPPED comments` line
       of a thread of more than 100 comments: the window cut itself loses nothing (the newest 100 hold
       the newest questions and every answer after them), but a comment that GitHub returned as null
       inside that window is not seen, so the check can then report a hit or a wait that the session
       would decide the other way. `# SKIPPED permission` leaves `open` where an answer
       might exist, as the session reads it, and keeps a hold that a stale plan would release
       (counted_plan). Neither fails the check on its own. The reason is on stderr, nothing on stdout. Every `gh` call is given 60
       seconds, the `issue-context.py` call 600 (it makes one role lookup per commenter).
       A script that systemd cannot start at all (path missing, `python3` not on the unit's PATH) is
       not 255: systemd skips the unit, see scheduling.md

List mode (`--all`): the same rules per issue, but every repository is read to its first hit or to its
end, so that each repository with work gets one line; a repository is done once it has a line, and its
further issues are not read. For `--owner` every page of the search is read (at most 1000 results) before
its first issue is decided. A failure that belongs to one repository (its `gh issue list`, `issue-context.py` for one
of its issues, its required checks or `gh pr checks` on one of its PRs, or an unexpected error while it
is read) ends that repository with an `ERROR` line and the next one is read; a failure
that belongs to no repository (bad argument, an owner that cannot be resolved, a search that fails, is
incomplete, holds more than 1000 results or whose pages end before its total) is still 255 with nothing on
stdout. Lines, in the order in
which the repositories are decided (`owner/repo` arguments first, then the search, oldest issue first):
  WORK   <owner/repo#n>  <label|answered-or-unasked|checks-green|conflicting>    the repository's first hit
  ERROR  <owner/repo>    <reason>                                    its check failed; no session for it
  NONE                                                               neither a WORK nor an ERROR line
Exit codes: 0 at least one WORK line, 1 NONE, 2 ERROR lines and no WORK line, 255 as above. Not meant for
`ExecCondition=`: there 2 would skip the unit silently.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

TIMEOUT = 60
CONTEXT_TIMEOUT = 600  # issue-context.py makes one 60-second role lookup per distinct commenter
SEARCH_LIMIT = 1000  # the search API returns at most this many results
DEFAULT_LABEL = "auto-work"
NX_LABEL = "nx-migrate"
FEATURE_LABEL = "feature"
OWNER_STEP_LABEL = "owner-step"
NX_TITLE = re.compile(r"\bupdate\s+nx\s+to\s+(latest(?![\w-])|v?\d)", re.IGNORECASE)
WAITING_LABEL = "needs-decision"
UNREADABLE = {"account", "plan"}  # always fail; "comments" fails only without a QUESTIONS line
ISSUE_CONTEXT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "work-issue", "scripts", "issue-context.py"
)


class Failure(Exception):
    """The check failed; exit 255, or in list mode an ERROR line when it belongs to one repository."""


def fail(message):
    raise Failure(message)


def nx_issue(title, labels):
    """True for an Nx update issue: it carries the label `nx-migrate` (case-insensitive) or its stripped title
    contains `update` (not preceded by a letter, digit or `_`), whitespace, `nx`, whitespace, `to`, whitespace
    and then either a digit, optionally after a `v`, or `latest` not followed by a letter, digit, `_` or `-`
    (case-insensitive). Kept the same in run-context.py."""
    if any(isinstance(name, str) and name.casefold() == NX_LABEL for name in labels or ()):
        return True
    return isinstance(title, str) and NX_TITLE.search(title.strip()) is not None


def feature_issue(labels):
    """True for a feature issue: it carries the label `feature` (case-insensitive)."""
    return any(isinstance(name, str) and name.casefold() == FEATURE_LABEL for name in labels or ())


def owner_step(labels):
    """True for an owner step: it carries the label `owner-step` (case-insensitive)."""
    return any(isinstance(name, str) and name.casefold() == OWNER_STEP_LABEL for name in labels or ())


def run(command, cwd=None, timeout=TIMEOUT):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except FileNotFoundError:
        fail(f"{command[0]} not found")
    except subprocess.TimeoutExpired:
        fail(f"{' '.join(command[:3])} timed out after {timeout} seconds")
    if done.returncode != 0:
        reason = (done.stderr.strip() or done.stdout.strip() or f"exit {done.returncode}").splitlines()[-1]
        fail(f"{' '.join(command[:3])} failed: {reason}")
    return done.stdout


def parse(argv):
    label, targets, owners, index, every = DEFAULT_LABEL, [], [], 0, False
    while index < len(argv):
        arg = argv[index]
        if arg == "--all":
            every = True
            index += 1
            continue
        if arg == "--label":
            if index + 1 >= len(argv) or not argv[index + 1] or '"' in argv[index + 1]:
                fail("--label needs a name without a double quote")
            label = argv[index + 1]
            index += 2
            continue
        if arg == "--owner":
            if index + 1 >= len(argv) or not re.fullmatch(r"[\w.-]+", argv[index + 1]):
                fail("--owner needs an account or organisation name")
            owners.append(argv[index + 1])
            index += 2
            continue
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", arg):
            fail(f"not owner/repo: {arg!r}")
        targets.append(arg)
        index += 1
    if not targets and not owners:
        fail("usage: has-work.py [--all] [--label <name>] [--owner <login>]... [<owner/repo>]...")
    return label, targets, owners, every


def context(repo, number):
    """The output lines of issue-context.py for the issue."""
    with tempfile.TemporaryDirectory() as scratch:
        out = run([sys.executable, ISSUE_CONTEXT, f"{repo}#{number}"], cwd=scratch,
                  timeout=CONTEXT_TIMEOUT)
    return out.splitlines()


def blocked(lines):
    """None, or (state, blockers) of an issue that its "blocked by" relations hold back. The states, in order of
    precedence: `open` (the open blockers, as `owner/repo#n`), `check` (the closed ones whose reason is not
    `completed`, each as `owner/repo#n (<reason or ->)`), `unread` (a `# SKIPPED blocked-by` line; no names)."""
    still_open, unfinished, unread = [], [], False
    for line in lines:
        fields = line.split("\t")
        if fields[0] == "BLOCKEDBY" and len(fields) == 4:
            if fields[2] != "closed":
                still_open.append(fields[1])
            elif fields[3] != "completed":
                unfinished.append(f"{fields[1]} ({fields[3]})")
        elif line.startswith("# SKIPPED blocked-by:"):
            unread = True
    if still_open:
        return "open", still_open
    if unfinished:
        return "check", unfinished
    if unread:
        return "unread", []
    return None


def blocked_notice(repo, number, state, blockers):
    """The stderr line for a blocked issue without an open blocker: states `check` and `unread`."""
    if state == "check":
        text = (f"closed without `completed`: {', '.join(blockers)}; a person checks whether the issue still "
                'applies and removes the "blocked by" relation, or closes the blocker as completed')
    else:
        text = "the blockers could not be read; it is decided again once they can be read"
    print(f"has-work.py: {repo}#{number} is blocked: {text}", file=sys.stderr)


def waiting(repo, number, lines):
    """True when the newest questions of the account are still open."""
    questions, skipped, incomplete = None, set(), False
    for line in lines:
        fields = line.split("\t")
        if fields[0] == "QUESTIONS":
            questions = fields[-1]
        elif line.startswith("# SKIPPED "):
            source = line[len("# SKIPPED "):].split(":")[0].strip()
            skipped.add(source)
            if source == "comments":
                # only a thread of more than 100 comments is a plain window; "of N" with N <= 100 means that
                # comments the query returned as null were dropped, which may be the newest questions or an answer
                window = re.search(r"only the newest 100 of (\d+) comments", line)
                if not window or int(window.group(1)) <= 100:
                    incomplete = True
    for source in sorted(skipped & UNREADABLE):
        fail(f"issue-context.py could not read {source} of {repo}#{number}")
    if incomplete or ("comments" in skipped and questions is None):
        fail(f"issue-context.py could not read the comments of {repo}#{number}")
    return questions == "open"


_required = {}


def required_checks(repo):
    """The names of the status checks the default branch requires, from the active rulesets and classic
    branch protection; a source that cannot be read fails the check."""
    if repo not in _required:
        default = run(["gh", "api", f"repos/{repo}", "-q", ".default_branch"]).strip()
        if not default:
            fail(f"cannot read the default branch of {repo}")
        names = set()
        try:
            pages = json.loads(run(["gh", "api", "--paginate", "--slurp", f"repos/{repo}/rules/branches/{default}"]))
            branch = json.loads(run(["gh", "api", f"repos/{repo}/branches/{default}"]))
        except json.JSONDecodeError:
            fail(f"the rules or the protection of {repo} did not return JSON")
        if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages) or not isinstance(branch, dict):
            fail(f"the rules or the protection of {repo} did not return the expected shape")
        for rule in (rule for page in pages for rule in page):
            if isinstance(rule, dict) and rule.get("type") == "required_status_checks":
                for check in (rule.get("parameters") or {}).get("required_status_checks") or []:
                    if check.get("context"):
                        names.add(check["context"])
        status = (branch.get("protection") or {}).get("required_status_checks") or {}
        names.update(check["context"] for check in status.get("checks") or [] if check.get("context"))
        names.update(context for context in status.get("contexts") or [] if context)
        _required[repo] = names
    return _required[repo]


def checks_green(repo, pull):
    """True when the default branch requires at least one check and every required check is listed with
    the bucket `pass` by `gh pr checks --required` on the pull request, the listing the worker reads."""
    names = required_checks(repo)
    if not names:
        return False
    try:
        done = subprocess.run(
            ["gh", "pr", "checks", pull.lstrip("#"), "-R", repo, "--required", "--json", "name,bucket"],
            capture_output=True, text=True, timeout=TIMEOUT,
        )
    except FileNotFoundError:
        fail("gh not found")
    except subprocess.TimeoutExpired:
        fail(f"gh pr checks {pull} timed out after {TIMEOUT} seconds")
    if done.returncode != 0:
        if "checks reported" in done.stderr + done.stdout:  # "no checks reported", "no required checks reported"
            return False
        if done.returncode != 8:  # 8: checks pending, the JSON is still printed
            reason = (done.stderr.strip() or done.stdout.strip() or f"exit {done.returncode}").splitlines()[-1]
            fail(f"gh pr checks {pull} of {repo} failed: {reason}")
    try:
        checks = json.loads(done.stdout)
    except json.JSONDecodeError:
        fail(f"gh pr checks {pull} of {repo} did not return JSON")
    if not isinstance(checks, list):
        fail(f"gh pr checks {pull} of {repo} did not return a list")
    buckets = {}
    for check in checks:
        buckets.setdefault(check.get("name"), set()).add(check.get("bucket"))
    return all(buckets.get(name) == {"pass"} for name in names)


def resume_state(repo, lines):
    """'waiting' when an own PR carries an unanswered stop marker on its current head and does not wait
    on checks that are green by now, 'checks-green' when such a marker has reason pending-check and its
    checks are green, 'conflicting' when such a marker has reason pending-check and the PR is conflicting
    (its checks are not read), else None."""
    state = None
    for line in lines:
        fields = line.split("\t")
        if fields[0] != "RESUME" or len(fields) != 10:
            continue
        pull, head, mergeable, marker, reason, answered = fields[1], fields[2], fields[4], fields[7], fields[8], fields[9]
        if marker == "-" or answered != "-" or not (head.startswith(marker) or marker.startswith(head)):
            continue
        if reason == "pending-check" and mergeable == "conflicting":
            state = state or "conflicting"
        elif reason == "pending-check" and checks_green(repo, pull):
            state = state or "checks-green"
        else:
            return "waiting"
    return state


def current_plan(lines):
    """(plan id, adopted plan id or None) of the `PLAN … current` line (7 fields), or (None, None)."""
    for fields in (line.split("\t") for line in lines):
        if fields[0] == "PLAN" and len(fields) == 7 and fields[4] == "current":
            return fields[1], (None if fields[6] == "-" else fields[6])
    return None, None


def foreign_line(lines):
    """True when the issue has a current plan and an own PUSHED or RESUME line whose plan field is neither `-`,
    nor the current plan, nor the plan it adopts: the session could only report it and spawns nothing."""
    plan, adopted = current_plan(lines)
    if plan is None:
        return False
    for fields in (line.split("\t") for line in lines):
        if fields[0] == "PUSHED" and len(fields) == 5:
            found = fields[4]
        elif fields[0] == "RESUME" and len(fields) == 10:
            found = fields[3]
        else:
            continue
        if found != "-" and found != plan and found != adopted:
            return True
    return False


def parked(lines):
    """True when the output has a PUSHED line on the current plan or the plan it adopts and a FINISHSTOP line for
    the same branch, head (by prefix) and the current plan id with attempt 2 or more that is not answered: the
    worker stopped twice on this head and nobody has acted since."""
    plan, adopted = current_plan(lines)
    if plan is None:
        return False
    for line in lines:
        pushed = line.split("\t")
        if pushed[0] != "PUSHED" or len(pushed) != 5 or pushed[4] not in (plan, adopted):
            continue
        for other in lines:
            stop = other.split("\t")
            if (
                stop[0] == "FINISHSTOP" and len(stop) == 7 and stop[1] == pushed[1]
                and (stop[2].startswith(pushed[2]) or pushed[2].startswith(stop[2]))
                and stop[3] == plan and stop[4].isdigit() and int(stop[4]) >= 2 and stop[6] == "-"
            ):
                return True
    return False


RUN_LIMIT = 3


def counted_plan(lines):
    """The id of the plan a count of runs without result belongs to, or `-`: the plan of the `PLAN … current` line.

    A plan that is `stale unknown-commenter` in an output with `# SKIPPED permission` may be either: current (the
    commenter has no write access) or stale by that comment (the commenter is a writer, `owner-comment` with a
    working lookup, and the count is on `-`). The count then follows the marker that is there: `-` when the RUNSTOP
    line says `-` (issue-context.py prints such a line next to a plan only when the marker came after the plan),
    else the plan id. So a read with a failed lookup keeps the hold and the count that are there. With questions newer
    than the plan it is `-`: issue-context.py names unknown-commenter first, so such a plan is stale either way.

    It does not cover a writer whose lookup works again: a count built while it failed names the plan id, and a
    working read says `-`, so that hold is released once and the count starts again. A writer whose lookup works
    before every run and fails after it is never held, because each run writes the plan id and the next read looks
    for `-`.

    The hold below and run-marker.py both use this, so the marker that is written is one the hold finds again while
    the lookup keeps failing."""
    current = current_plan(lines)[0]
    if current:
        return current
    if not any(line.startswith("# SKIPPED permission:") for line in lines):
        return "-"
    found = {fields[0]: fields for fields in (line.split("\t") for line in lines)}
    plan, questions, stop = found.get("PLAN"), found.get("QUESTIONS"), found.get("RUNSTOP")
    if stop and len(stop) == 6 and stop[2] == "-":
        return "-"
    if plan and len(plan) == 7 and plan[4:6] == ["stale", "unknown-commenter"]:
        if not (questions and len(questions) == 4 and questions[2] > plan[2]):
            return plan[1]
    return "-"


def held(lines):
    """True when the output has a RUNSTOP line (6 fields) with attempt 3 or more that is not answered and whose plan
    field is counted_plan(): the third run in a row of the issue on this plan ended without a write on GitHub and
    nobody who can be shown to have write access has acted since (a comment whose author's role cannot be read
    leaves the marker unanswered). A marker that names any other plan does not match."""
    plan = counted_plan(lines)
    for line in lines:
        stop = line.split("\t")
        if (
            stop[0] == "RUNSTOP" and len(stop) == 6 and stop[2] == plan
            and stop[3].isdigit() and int(stop[3]) >= RUN_LIMIT and stop[5] == "-"
        ):
            return True
    return False


def listing(target, label, is_owner):
    """Yields the open issues of the target that carry the label, oldest first, as lists of
    (owner/repo, number, label names, title): one list for a repository, one per search page for an owner. A page
    is requested only when the caller asks for it."""
    if not is_owner:
        out = run([
            "gh", "issue", "list", "-R", target, "--label", label, "--state", "open",
            "--limit", "1000", "--json", "number,labels,title",
        ])
        try:
            issues = json.loads(out)
        except json.JSONDecodeError:
            fail(f"gh issue list for {target} did not return JSON")
        if not isinstance(issues, list):
            fail(f"gh issue list for {target} did not return a list")
        yield [
            (target, issue["number"], {entry["name"] for entry in issue["labels"]}, issue.get("title"))
            for issue in sorted(issues, key=lambda item: item["number"])
        ]
        return
    login = run(["gh", "api", f"users/{target}", "-q", ".login"]).strip()
    if not login:
        fail(f"cannot resolve {target}")
    seen, number = 0, 1
    while True:
        out = run([
            "gh", "api", "-X", "GET", "search/issues", "-f",
            f'q=label:"{label}" is:issue is:open user:{login} archived:false',
            "-f", "sort=created", "-f", "order=asc", "-f", "per_page=100", "-f", f"page={number}",
        ])
        try:
            page = json.loads(out)
        except json.JSONDecodeError:
            fail(f"the search for {target} did not return JSON")
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            fail(f"the search for {target} did not return a page")
        if page.get("incomplete_results") is not False:
            fail(f"the search for {target} reported an incomplete result")
        total = page.get("total_count")
        if not isinstance(total, int) or total > SEARCH_LIMIT:
            fail(f"the search for {target} holds {total} results, at most {SEARCH_LIMIT} are returned")
        found = []
        for item in page["items"]:
            match = re.search(r"/repos/([\w.-]+/[\w.-]+)$", item.get("repository_url") or "")
            if not match or not isinstance(item.get("number"), int):
                fail(f"the search for {target} returned an entry without repository or number")
            found.append((match.group(1), item["number"], {entry["name"] for entry in item["labels"]}, item.get("title")))
        yield found
        seen += len(found)
        # the total comes first: it can shrink between pages, and then an empty last page is no error
        if seen >= total:
            return
        if not found:
            fail(f"the search for {target} returned {seen} of {total} results")
        number += 1


def hit(repo, number, names, title=None):
    """The kind of hit for the issue, or None when it waits, is blocked or is an Nx update issue, a feature issue or an owner step."""
    if nx_issue(title, names) or feature_issue(names) or owner_step(names):
        return None
    lines = context(repo, number)
    block = blocked(lines)
    if block:
        if block[0] != "open":
            blocked_notice(repo, number, *block)
        return None
    if WAITING_LABEL in names and waiting(repo, number, lines):
        return None
    if parked(lines) or foreign_line(lines) or held(lines):
        return None
    state = resume_state(repo, lines)
    if state == "waiting":
        return None
    return state or ("answered-or-unasked" if WAITING_LABEL in names else "label")


def first_hit(label, targets, owners):
    for target, is_owner in [(t, False) for t in targets] + [(o, True) for o in owners]:
        for page in listing(target, label, is_owner):
            for repo, number, names, title in page:
                kind = hit(repo, number, names, title)
                if kind:
                    print(f"WORK\t{repo}#{number}\t{kind}")
                    sys.exit(0)
    print("NONE")
    sys.exit(1)


def every_hit(label, targets, owners):
    decided, lines = set(), []  # printed only at the end: a 255 later on leaves stdout empty

    def error(repo, reason):
        lines.append(f"ERROR\t{repo}\t{' '.join(str(reason).split())}")
        decided.add(repo.lower())

    for target, is_owner in [(t, False) for t in targets] + [(o, True) for o in owners]:
        if not is_owner:
            if target.lower() in decided:
                continue
            try:
                found = [entry for page in listing(target, label, False) for entry in page]
            except Failure as failure:
                error(target, failure)
                continue
            except Exception as unexpected:
                error(target, f"unexpected {type(unexpected).__name__}: {unexpected}")
                continue
        else:
            # every page before the first issue: a failed search belongs to no repository, so 255 and nothing on stdout
            found = [entry for page in listing(target, label, True) for entry in page]
        for repo, number, names, title in found:
            if repo.lower() in decided:
                continue
            try:
                kind = hit(repo, number, names, title)
            except Failure as failure:
                error(repo, failure)
                continue
            except Exception as unexpected:
                error(repo, f"unexpected {type(unexpected).__name__}: {unexpected}")
                continue
            if kind:
                lines.append(f"WORK\t{repo}#{number}\t{kind}")
                decided.add(repo.lower())
    print("\n".join(lines or ["NONE"]))
    if any(line.startswith("WORK") for line in lines):
        sys.exit(0)
    sys.exit(2 if lines else 1)


def main():
    label, targets, owners, every = parse(sys.argv[1:])
    (every_hit if every else first_hit)(label, targets, owners)


if __name__ == "__main__":
    try:
        main()
    except Failure as failure:
        print(f"has-work.py: {failure}", file=sys.stderr)
        sys.exit(255)
    except Exception as error:  # an uncaught exception would exit 1, which systemd reads as "skip"
        print(f"has-work.py: unexpected {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(255)
