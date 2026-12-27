#!/usr/bin/env python3
"""Say whether the orchestrate-issue session posts a run marker, a reset marker or nothing after a run of one
issue. Reads saved issue-context.py outputs and writes nothing. One case needs `gh` (read-only): when nothing was
spawned and an own PR carries an unanswered `pending-check` stop marker on its head and is not conflicting, the
required checks of the repository and of that PR are read, as has-work.py does.

usage: run-marker.py [--not-taken] <read>
         nothing was spawned for the issue: <read> is the one saved issue-context.py output.
         --not-taken: the issue was not taken because of the limit, which no line shows.
       run-marker.py --before <read> --agent planner|worker <read after>
         agents ran: --before is the output saved before them, <read after> the one saved after the last of them,
         --agent the last agent that was spawned for the issue.

Output, one tab-separated line:
  MARK   <plan comment id or ->  <attempt>  <planner|worker|session>  <hold|->
           the run left no write on GitHub: post a run marker with these values. `session` when nothing was
           spawned, else the --agent value. `hold`: the attempt reached the limit, the label needs-decision follows
  RESET  <plan comment id or ->
           the run left a write and a count is open: post the marker with attempt=0 reason=reset
  NONE   <reason>
           post nothing. incomplete-read: the read could not be taken as complete, say so in the report.
           result: the run left a write and there is no count to reset. The others are exemptions that apply
           only when nothing was spawned: not-taken, nx, feature, owner-step, closed, held, blocked, questions-open, parked, waiting-pr,
           foreign. blocked is blocked() of has-work.py: a blocker that is open, was closed without `completed`,
           or could not be read
           waiting-pr is `waiting` of resume_state() in has-work.py: an unanswered stop marker on the PR head,
           except a `pending-check` one whose PR is conflicting or whose required checks all pass by now

The read that gives the marker its values (the read after the run, or the only read) is incomplete when it has a
`# SKIPPED account` or `# SKIPPED plan` line, or a `# SKIPPED comments` line other than the one for a thread of
more than 100 comments: its PLAN and RUNSTOP lines may be missing, so a marker would replace the real count.

A run left a write when the two reads differ in the ISSUE state, in a PR, QUESTIONS, PLAN, RESUME, PUSHED or
FINISHSTOP line, or in which blockers the BLOCKEDBY lines name (their state and close reason are not compared: a
blocker changes state without the run). The mergeable field of RESUME is not compared (GitHub changes it by itself), and a line that is
missing in one read counts as unchanged when that read has a `# SKIPPED` line for a source of that kind of line:
counting either would reset the count after a run that left nothing. One exception: in the read before the run,
the line for a window (`only the newest 100 of <N>` comments or pull requests, N above 100) excuses nothing. The
window holds the newest items, so a line that first shows up after the run was not hidden before: it is new.

`# SKIPPED permission` means the role of an author could not be read, and does not make a read incomplete. Of the
compared fields, such a lookup can only lower these: PLAN to `stale unknown-commenter`, QUESTIONS to `open`, RESUME
and FINISHSTOP answered to `-`, PR head and title to `-`. A difference in one of them is no write when the read that
shows the lowered value has the line; in the other direction it counts, so an answer that the session posted during
the run still shows when a lookup fails in the read after it. A new plan, questions comment, branch, pull request or
verdict changes a field that needs no lookup and always shows. Two writes are lost, because they change only a field
that a failed lookup could have changed too:
  - an answer posted during the run while the read before it has the line;
  - a stop marker or finish marker that the worker writes again with the same head, reason and attempt after an
    answered one (only `answered` goes back to `-`), while the read before or after the run has the line.
The RUNSTOP line's answered field also comes from a role lookup, and a comment whose author's role cannot be read
never sets it. So while the lookup fails, a writer's release is not seen: the count of the marker continues (attempt
plus 1, `hold` at the limit). A new marker with plan `-` then uses that release up, because it is newer than the
comment. A new marker that names a plan is dropped once the lookup works again, because the writer's comment makes
that plan stale (see counted_plan() in has-work.py). Not releasing is intended: nobody who cannot be shown to be a
writer releases a count. A comment without a marker by the account the agents act as needs no lookup and always
releases.
The plan a MARK or RESET names, and the count it continues, is counted_plan() of has-work.py: in a read with the
line, a plan that is `stale unknown-commenter` counts as current, unless the RUNSTOP line says `-` (the commenter
may be a writer), which then stays, or the read has questions newer than the plan (then `-`). The hold of
has-work.py uses the same function, so an issue is still held at the limit while a lookup keeps failing.

The attempt of a MARK is the RUNSTOP line's attempt plus 1 when that line names that plan (`-` without
one) and is not answered, else 1. A RESET needs such a RUNSTOP line with attempt 1 or more and an open issue.

After a spawned run no exemption applies: an exempt state is one in which nothing is spawned, so after a run it
either shows as a changed line or is a stop that has to be counted (a resumed PR that stops again without a new
stop marker would otherwise count as waiting forever).

Exit 0 with a line. Exit 2 with the reason on stderr and nothing on stdout for a bad argument, a file that
cannot be read, a file without an ISSUE line or required checks that cannot be read.
"""
import argparse
import importlib.util
import os
import re
import sys

HAS_WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "has-work.py")

# the `# SKIPPED` sources of issue-context.py under which a line of that kind can be missing
SOURCES = {
    "PR": {"pull-requests", "query"},
    "RESUME": {"resume", "pull-requests", "account", "query"},
    "PUSHED": {"pushed", "remote-branches", "query"},
    "QUESTIONS": {"comments", "plan", "account", "query"},
    "PLAN": {"comments", "plan", "account", "query"},
    "FINISHSTOP": {"comments", "plan", "account", "query"},
    "BLOCKEDBY": {"blocked-by", "query"},
}
# field counts of the lines that are compared; a line of another shape ends the run instead of being ignored
FIELDS = {"ISSUE": 7, "PR": 6, "QUESTIONS": 4, "PLAN": 7, "RESUME": 10, "PUSHED": 5, "FINISHSTOP": 7, "RUNSTOP": 6,
          "BLOCKEDBY": 4}
RESUME_MERGEABLE = 4
# per kind of line the fields that a failed role lookup lowers: {field index: (index to look at, lowered value)}
LOWERED = {
    "PR": {4: (4, "-"), 5: (5, "-")},
    "QUESTIONS": {3: (3, "open")},
    "PLAN": {4: (5, "unknown-commenter"), 5: (5, "unknown-commenter")},
    "RESUME": {9: (9, "-")},
    "FINISHSTOP": {6: (6, "-")},
}


def load_has_work():
    """has-work.py as a module: its rules per issue are the ones the exemptions use."""
    sys.dont_write_bytecode = True  # no __pycache__ in the installed plugin
    spec = importlib.util.spec_from_file_location("has_work", HAS_WORK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


has_work = load_has_work()


def die(message):
    print(f"run-marker.py: {message}", file=sys.stderr)
    sys.exit(2)


def read(path):
    """The lines of a saved issue-context.py output."""
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError) as error:
        die(f"cannot read {path}: {error}")
    for line in lines:
        fields = line.split("\t")
        if fields[0] in FIELDS and len(fields) != FIELDS[fields[0]]:
            die(f"{path}: a {fields[0]} line has {len(fields)} fields, expected {FIELDS[fields[0]]}")
    if not any(line.startswith("ISSUE\t") for line in lines):
        die(f"{path}: no ISSUE line, so this is not the output of issue-context.py")
    return lines


def first(lines, kind):
    """The fields of the first line of that kind, or None."""
    return next((line.split("\t") for line in lines if line.split("\t")[0] == kind), None)


def window(line):
    """True for the line of a plain window: more than 100 items, of which the newest 100 were read."""
    found = re.search(r"only the newest 100 of (\d+) ", line)
    return bool(found) and int(found.group(1)) > 100


def skipped_sources(lines, unreadable_only=False):
    """The sources of the `# SKIPPED` lines. With `unreadable_only` the windows of comments and pull requests are
    left out (a `resume` window drops the whole RESUME line of its pull request, so that one stays)."""
    found = set()
    for line in lines:
        if not line.startswith("# SKIPPED "):
            continue
        source = line[len("# SKIPPED "):].split(":")[0].strip()
        if not (unreadable_only and source in ("comments", "pull-requests") and window(line)):
            found.add(source)
    return found


def incomplete(lines):
    if skipped_sources(lines) & {"account", "plan"}:
        return True
    # "of N" with N <= 100 means comments came back as null: not the plain window (as in has-work.py)
    return any(line.startswith("# SKIPPED comments:") and not window(line) for line in lines)


def role_unread(lines):
    return "permission" in skipped_sources(lines)


def compared(lines):
    """{(kind, item): fields} for the lines that show a write."""
    found = {}
    for line in lines:
        fields = line.split("\t")
        kind = fields[0]
        if kind == "ISSUE":
            found[(kind, "")] = [fields[2]]
        elif kind in ("QUESTIONS", "PLAN"):
            found[(kind, "")] = fields
        elif kind in ("PR", "PUSHED", "FINISHSTOP", "RESUME"):
            found[(kind, fields[1])] = fields
        elif kind == "BLOCKEDBY":
            found[(kind, fields[1])] = fields[:2]  # the relation only: a blocker changes state without the run
    return found


def changed(kind, old, new, old_unread, new_unread):
    """True when two lines of the same item differ in a way that shows a write. `old_unread` and `new_unread` say
    whether a role lookup failed in that read."""
    for index, (was, now) in enumerate(zip(old, new)):
        if was == now or (kind == "RESUME" and index == RESUME_MERGEABLE):
            continue
        if index in LOWERED.get(kind, {}):
            at, lowered = LOWERED[kind][index]
            if (old_unread and old[at] == lowered) or (new_unread and new[at] == lowered):
                continue
        return True
    return False


def wrote(before, after):
    old, new = compared(before), compared(after)
    old_unread, new_unread = role_unread(before), role_unread(after)
    old_skipped, new_skipped = skipped_sources(before, unreadable_only=True), skipped_sources(after)
    for key in old.keys() | new.keys():
        if key in old and key in new:
            if changed(key[0], old[key], new[key], old_unread, new_unread):
                return True
        elif not SOURCES.get(key[0], set()) & (new_skipped if key in old else old_skipped):
            return True
    return False


def open_count(lines):
    """The attempt of the RUNSTOP line that still counts (plan of counted_plan(), not answered), else 0. A comment
    whose author's role cannot be read leaves it unanswered, so the count goes on."""
    stop = first(lines, "RUNSTOP")
    if stop and stop[2] == has_work.counted_plan(lines) and stop[3].isdigit() and stop[5] == "-":
        return int(stop[3])
    return 0


def exemption(lines, not_taken):
    """Why an issue for which nothing was spawned gets no marker, or None."""
    issue = first(lines, "ISSUE")
    labels = [] if issue[5] == "-" else issue[5].split(",")
    title = first(lines, "TITLE")
    if not_taken:
        return "not-taken"
    if has_work.nx_issue(title[1] if title and len(title) > 1 else None, labels):
        return "nx"
    if has_work.feature_issue(labels):
        return "feature"
    if has_work.owner_step(labels):
        return "owner-step"
    if issue[2] == "closed":
        return "closed"
    if incomplete(lines):
        return "incomplete-read"
    if has_work.held(lines):
        return "held"
    if has_work.blocked(lines):
        return "blocked"
    questions = first(lines, "QUESTIONS")
    # without the label has-work.py still takes the issue, so such a run is counted
    if questions and questions[3] == "open" and has_work.WAITING_LABEL in labels:
        return "questions-open"
    if has_work.parked(lines):
        return "parked"
    if has_work.resume_state(issue[1].split("#")[0], lines) == "waiting":
        return "waiting-pr"
    if has_work.foreign_line(lines):
        return "foreign"
    return None


def mark(lines, reason):
    attempt = open_count(lines) + 1
    hold = "hold" if attempt >= has_work.RUN_LIMIT else "-"
    return ("MARK", has_work.counted_plan(lines), str(attempt), reason, hold)


def decide(before, after, agent=None, not_taken=False):
    """The fields of the output line. `before` is None when nothing was spawned; `after` is then the only read."""
    if before is None:
        reason = exemption(after, not_taken)
        return ("NONE", reason) if reason else mark(after, "session")
    if incomplete(after):
        return ("NONE", "incomplete-read")
    if not wrote(before, after):
        return mark(after, agent)
    if first(after, "ISSUE")[2] == "open" and open_count(after) >= 1:
        return ("RESET", has_work.counted_plan(after))
    return ("NONE", "result")


def main(argv):
    parser = argparse.ArgumentParser(prog="run-marker.py", description=__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("read", help="the saved output after the run, or the only one when nothing was spawned")
    parser.add_argument("--before", help="the saved output from before the run")
    parser.add_argument("--agent", choices=("planner", "worker"), help="the last agent spawned for the issue")
    parser.add_argument("--not-taken", action="store_true", help="the issue was not taken because of the limit")
    args = parser.parse_args(argv)
    if (args.before is None) != (args.agent is None):
        parser.error("--before and --agent go together")
    if args.not_taken and args.before is not None:
        parser.error("--not-taken is for an issue for which nothing was spawned: no --before")
    before = None if args.before is None else read(args.before)
    try:
        decision = decide(before, read(args.read), args.agent, args.not_taken)
    except has_work.Failure as failure:
        die(str(failure))
    print("\t".join(decision))


if __name__ == "__main__":
    main(sys.argv[1:])
