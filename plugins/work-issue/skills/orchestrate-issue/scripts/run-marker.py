#!/usr/bin/env python3
"""Say whether the orchestrate-issue session posts a run marker, a reset marker or nothing after a run of one
issue. Reads saved issue-context.py outputs and nothing else: no `gh` call, no network, no write.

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
           only when nothing was spawned: not-taken, nx, closed, held, questions-open, parked, waiting-pr, foreign

The read that gives the marker its values (the read after the run, or the only read) is incomplete when it has a
`# SKIPPED account` or `# SKIPPED plan` line, or a `# SKIPPED comments` line other than the one for a thread of
more than 100 comments: its PLAN and RUNSTOP lines may be missing, so a marker would replace the real count.

A run left a write when the two reads differ in the ISSUE state or in a PR, QUESTIONS, PLAN, RESUME, PUSHED or
FINISHSTOP line. The mergeable field of RESUME is not compared (GitHub changes it by itself), and a line that is
missing in one read counts as unchanged when that read has a `# SKIPPED` line for a source of that kind of line:
counting either would reset the count after a run that left nothing.

The attempt of a MARK is the RUNSTOP line's attempt plus 1 when that line names the current plan (`-` without
one) and is not answered, else 1. A RESET needs such a RUNSTOP line with attempt 1 or more and an open issue.

After a spawned run no exemption applies: an exempt state is one in which nothing is spawned, so after a run it
either shows as a changed line or is a stop that has to be counted (a resumed PR that stops again without a new
stop marker would otherwise count as waiting forever).

Exit 0 with a line. Exit 2 with the reason on stderr and nothing on stdout for a bad argument, a file that
cannot be read or a file without an ISSUE line.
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
}
# field counts of the lines that are compared; a line of another shape ends the run instead of being ignored
FIELDS = {"ISSUE": 7, "PR": 6, "QUESTIONS": 4, "PLAN": 7, "RESUME": 10, "PUSHED": 5, "FINISHSTOP": 7, "RUNSTOP": 6}
RESUME_MERGEABLE = 4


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


def skipped_sources(lines):
    return {line[len("# SKIPPED "):].split(":")[0].strip() for line in lines if line.startswith("# SKIPPED ")}


def incomplete(lines):
    if skipped_sources(lines) & {"account", "plan"}:
        return True
    for line in lines:
        if not line.startswith("# SKIPPED comments:"):
            continue
        # "of N" with N <= 100 means comments came back as null: not the plain window (as in has-work.py)
        window = re.search(r"only the newest 100 of (\d+) comments", line)
        if not window or int(window.group(1)) <= 100:
            return True
    return False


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
        elif kind in ("PR", "PUSHED", "FINISHSTOP"):
            found[(kind, fields[1])] = fields
        elif kind == "RESUME":
            found[(kind, fields[1])] = fields[:RESUME_MERGEABLE] + fields[RESUME_MERGEABLE + 1:]
    return found


def wrote(before, after):
    old, new = compared(before), compared(after)
    old_skipped, new_skipped = skipped_sources(before), skipped_sources(after)
    for key in old.keys() | new.keys():
        if key in old and key in new:
            if old[key] != new[key]:
                return True
        elif not SOURCES.get(key[0], set()) & (new_skipped if key in old else old_skipped):
            return True
    return False


def current_plan_id(lines):
    return has_work.current_plan(lines)[0] or "-"


def open_count(lines):
    """The attempt of the RUNSTOP line that still counts (current plan, not answered), else 0."""
    stop = first(lines, "RUNSTOP")
    if stop and stop[2] == current_plan_id(lines) and stop[3].isdigit() and stop[5] == "-":
        return int(stop[3])
    return 0


def waiting_pr(lines):
    """True when an own PR carries an unanswered stop marker on its current head, whatever its reason."""
    for fields in (line.split("\t") for line in lines):
        if fields[0] != "RESUME":
            continue
        head, marker, answered = fields[2], fields[7], fields[9]
        if marker != "-" and answered == "-" and (head.startswith(marker) or marker.startswith(head)):
            return True
    return False


def exemption(lines, not_taken):
    """Why an issue for which nothing was spawned gets no marker, or None."""
    issue = first(lines, "ISSUE")
    labels = [] if issue[5] == "-" else issue[5].split(",")
    title = first(lines, "TITLE")
    if not_taken:
        return "not-taken"
    if has_work.nx_issue(title[1] if title and len(title) > 1 else None, labels):
        return "nx"
    if issue[2] == "closed":
        return "closed"
    if incomplete(lines):
        return "incomplete-read"
    if has_work.held(lines):
        return "held"
    questions = first(lines, "QUESTIONS")
    # without the label has-work.py still takes the issue, so such a run is counted
    if questions and questions[3] == "open" and has_work.WAITING_LABEL in labels:
        return "questions-open"
    if has_work.parked(lines):
        return "parked"
    if waiting_pr(lines):
        return "waiting-pr"
    if has_work.foreign_line(lines):
        return "foreign"
    return None


def mark(lines, reason):
    attempt = open_count(lines) + 1
    hold = "hold" if attempt >= has_work.RUN_LIMIT else "-"
    return ("MARK", current_plan_id(lines), str(attempt), reason, hold)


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
        return ("RESET", current_plan_id(after))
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
    print("\t".join(decide(before, read(args.read), args.agent, args.not_taken)))


if __name__ == "__main__":
    main(sys.argv[1:])
