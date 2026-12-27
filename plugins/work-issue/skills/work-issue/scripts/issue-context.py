#!/usr/bin/env python3
"""Print what has to be known before work on one GitHub issue starts. Writes nothing, on GitHub or locally.

usage: issue-context.py [--comments] <n | '#n' | 'owner/repo#n'>     (quote a "#": unquoted it starts a shell comment)

Run it inside the checkout of the repository the issue belongs to. A bare number is resolved against
the repository `gh` sees in the current directory. With owner/repo#n that repository is read on
GitHub, and the CHECKOUT line says whether the current directory is a checkout of it; the BRANCH
(local), MANIFEST and WORKTREE lines always describe the current directory. Needs `gh` with the
`repo` scope. Does not print the issue's text: read the body with
`gh issue view <n> --json body -q .body` (without --json, gh prints the body only to a terminal), and
the comments with `--comments`. Do not read the comments with `gh issue view --json comments`: it returns
every comment, also those of accounts without write access, which `--comments` leaves out. It also leaves out the run markers of ACCOUNT (see RUNSTOP).

--comments prints only the comments facts below (no other line, the status lines excepted) and exits.

Output, one tab-separated line per fact, in this order:
  ISSUE     <owner/repo#n>  <open|closed>  <author>  <human|bot>  <labels, comma-separated or ->  <assignees or ->
              owner/repo is the name GitHub stores, whatever case or former name was typed
  TITLE     <title>
              for the report to the user; the title is not an input for planning or working
  DEFAULT   <default branch or ->
  CHECKOUT  <owner/repo of the current directory or ->  <match|mismatch|unknown>
              unknown: the current directory is not a checkout `gh` can resolve
  ACCOUNT   <login `gh` is authenticated as>
  PR        <#n>  <open|closed|merged>  <closes|mentions>  <head branch>  <title>
              a pull request of the same repository that closes the issue (GitHub's own link) or
              mentions it. Head branch and title are `-` unless its author is ACCOUNT or has admin,
              maintain or write permission (the same test as for comments, see COMMENT; also `-` when the
              permission could not be read, # SKIPPED permission): anyone can open
              a pull request, so its text must not reach the agents. Number, state and relation do not
              depend on the author, so the stop conditions work on every PR
  BLOCKEDBY <owner/repo#n>  <open|closed>  <completed|not_planned|duplicate|->
              one line per issue that GitHub's "blocked by" relation names as a blocker of this one, in any
              repository. The last field is the reason a closed one was closed with; `-` for an open one and
              for a closed one without such a reason. No title: anyone can write one. A blocker that the token
              cannot see may not show up at all, without a line and without a `# SKIPPED`
  QUESTIONS <comment id>  <createdAt>  <open|answered>
              the newest question comment written by ACCOUNT: its first line is
              `<!-- work-issue:questions -->`. answered: a later comment by an account with admin, maintain or
              write permission (ACCOUNT included); an edit of the issue text is not an answer, the script
              cannot tell who made it. Comments whose first line is any of the markers (plan, questions, finish-stopped, finish-released, run-stopped) never count as answers or
              as owner comments, whoever wrote them: ACCOUNT is usually the owner's own login
  PLAN      <comment id>  <createdAt>  <base sha>  <current|stale>  <reason or ->  <adopted plan comment id or ->
              the newest plan comment written by ACCOUNT: its first line is
              `<!-- work-issue:plan base=<sha> -->` or `<!-- work-issue:plan base=<sha> adopts=<plan comment id> -->`.
              The last field is the `adopts=` id when it is the id of an earlier plan comment of ACCOUNT (a plan
              that adopts an own pushed branch or pull request that is still on that earlier plan), else `-`: its own id,
              a later id, a comment that is no plan and another author's comment all give `-`. One level only: the
              adopted plan's own `adopts=` is not followed. It is printed for current and stale plans alike. stale: the issue text was edited after the plan
              (reason issue-edited), a comment by an account with admin, maintain or write permission came
              after it (owner-comment), a comment by an account whose permission could not be read came
              after it (unknown-commenter: it could be a writer's, so the plan is not current), or
              questions were posted after it (newer-questions). Whether the code moved since <base sha>
              is not checked here: that needs the plan's file list
  RESUME    <#n>  <head sha>  <plan comment id the PR body links or ->  <mergeable|conflicting|unknown>
            <head of the newest verdict or ->  <verdict count>  <head of the newest stop marker or ->
            <its reason or ->  <answered or ->
              one line per open pull request that closes the issue, was written by ACCOUNT and has its
              head branch in this repository. The plan id is the PLAN comment's when the body links it as
              https://github.com/<repo>/issues/<n>#issuecomment-<id> outside code; when the body links several, the
              current plan's id is preferred, then the id the current plan adopts, else the first such link; an id
              anywhere else in the text is no link. A verdict is a comment by ACCOUNT whose first line is
              `## Independent local review`, its head the `Reviewed head:` line. A stop marker is a comment by
              ACCOUNT whose first line is `<!-- work-issue:stopped head=<sha> reason=<kind> -->` (written by
              issue-worker when it stops after the PR exists). answered: a comment after that marker by an
              account with admin, maintain or write permission that is neither a verdict nor a marker
  STOPTEXT  <#n>  <comment id>  <createdAt>  <createdAt of the newest verdict after it or ->  <body as one JSON string>
              the newest stop marker of the RESUME line above it, one line, only when there is one. The body
              holds what an answer refers to (the numbered findings and lettered options of the marker) and is
              encoded as for COMMENT. An ANSWER line older than that verdict has been acted on already,
              one newer than it has not
  ANSWER    <#n>  <comment id>  <author>  <createdAt>  <body as one JSON string>
              one line per comment that makes the RESUME line above it say answered (those of the same pull
              request, in the order of its comments, oldest first); none when there is no stop marker or no
              such comment. ANSWER and STOPTEXT are the lines of the output without --comments that carry the
              text of a comment: STOPTEXT only of ACCOUNT, ANSWER of ACCOUNT or of an account with admin,
              maintain or write permission. The body is encoded as for COMMENT
  REF       <#n>  <issue|pr>  <open|closed|merged>  <title>
              an issue or pull request of the same repository that the issue's body or the comments of
              trusted accounts mention as #n outside code spans, in order of first mention. The title is `-`
              unless the author is trusted, as for PR
  BRANCH    <remote|local>  <name>
              a branch with a path segment that starts with the issue number: <n>-…, <n>_…,
              issue-<n>…, or the number alone (fix/12-crash, 12-crash, feat/issue-12)
  PUSHED    <branch>  <head sha>  <commits beyond the default branch>  <plan comment id or ->
              one line per BRANCH remote that holds at least one commit not on the default branch and is the
              head branch of no pull request of this repository, open, closed or merged: a branch pushed and
              never turned into a PR, for instance because a run was aborted between `git push` and `gh pr create`. The
              plan id is read from the commits: it is set when every commit beyond the default branch carries
              the trailer line `Work-issue-plan: https://github.com/<repo>/issues/<n>#issuecomment-<id>` (this
              repository, this issue, full line) with one and the same id, else `-`. Step 8 of work-issue
              writes that trailer; a branch without it is not known to be the run's own. Whether the id is
              the PLAN comment's is for the caller to compare
  FINISHSTOP  <branch>  <head sha>  <plan comment id>  <attempt>  <reason>  <answered or ->
              one line per branch for which ACCOUNT's newest comment has the first line
              `<!-- work-issue:finish-stopped branch=<branch> head=<full sha> plan=<plan comment id> attempt=<n> reason=<kind> -->`
              (written by issue-worker when it stops in finish mode, before a pull request exists). answered: a
              later comment (release marker) by an account with admin, maintain or write permission (ACCOUNT
              included; a permission that could not be read releases nothing) whose first line is
              `<!-- work-issue:finish-released branch=<branch> head=<sha> plan=<plan comment id> -->` with the same
              branch and plan id as the finish marker and a head that is a prefix of the finish marker's head or the
              other way round. A release marker is a marker like plan and questions: it is no owner comment
              (PLAN stays as it is) and no answer. A plain comment of a writer does not set answered; it makes the
              PLAN stale (owner-comment). Only facts: whether the marker still counts (same
              PUSHED head, same PLAN id) is for the caller to compare
  RUNSTOP   <comment id>  <plan comment id or ->  <attempt>  <reason>  <answered or ->
              the newest comment written by ACCOUNT whose first line is
              `<!-- work-issue:run-stopped plan=<plan comment id or -> attempt=<n> reason=<kind> -->` (written by the
              orchestrate-issue session after a run of this issue that left no write on GitHub, and with attempt 0
              after a run that did leave one, to reset the count). No line when that marker says `plan=-` and
              ACCOUNT posted a plan after it, current or stale by now: that plan ended the count. answered: a later
              comment by an account with admin, maintain or write permission (ACCOUNT included, which needs no
              lookup) whose first line is none of the markers (plan, questions,
              finish-stopped, finish-released, run-stopped). A comment whose author's permission could not be read
              never sets it, also when it is the only comment after the marker: a writer's release is seen only in a
              read that can read their permission. The marker is a marker like the others: it is no owner
              comment (PLAN stays as it is) and no answer (QUESTIONS stays as it is). Only facts: whether the marker
              still counts (same PLAN id) is for the caller to compare
  MANIFEST  <path>  <version or ->
              package.json, pyproject.toml, Cargo.toml in the current directory and one or two levels
              below it; node_modules, dist, build, target, coverage, vendor and hidden directories
              are skipped
  WORKTREE  <clean|dirty>  <current branch or (detached)>
  COMMENT   <comment id>  <author>  <createdAt>  <body as one JSON string>      (--comments only)
              one line per comment of ACCOUNT or of an account with admin, maintain or write permission,
              except the run markers of ACCOUNT (see RUNSTOP): they get no line and are not counted as OMITTED.
              The body is a JSON string with every non-ASCII character escaped: it cannot start a line
              of its own or pass for a line kind
  OMITTED   <n>                                                                  (--comments only)
              the number of comments left out because their author is neither ACCOUNT nor such an account
              (read access only, no relation to the repository, a bot or app, a deleted account, or a permission
              that could not be read: # SKIPPED permission). Whether they matter is the owner's call: ask
Status lines start with "#":
  # SKIPPED <source>: <reason>     a source that could not be read, or was read only in part; its
                                   lines are missing or incomplete, not empty. Sources: query (GitHub
                                   answered with an error next to the data), labels (the labels could
                                   not be read, or only some of them), assignees,
                                   account, pull-requests, blocked-by (the blockers could not be read,
                                   or only some of them), resume, comments, permission (the role of an
                                   author could not be read, so that author is not trusted), plan (ACCOUNT
                                   is unknown, so plan and question comments were not evaluated), refs,
                                   remote-branches, local-branches, pushed (the commits or the pull
                                   requests of a branch could not be read, so it has no PUSHED line),
                                   manifests, worktree

Limits, each reported as a SKIPPED line when it is hit: the newest 100 pull requests that close the
issue, the newest 100 cross-references, the newest 100 comments, the first 100 labels, the first 100 blockers,
the first 30 mentioned numbers and the first 40 manifests.

Exits non-zero, with the reason on stderr and nothing on stdout, when the argument is missing or not
an issue reference, `gh` is missing or cannot resolve the repository of the current directory, the issue
cannot be read, or the number belongs to a pull request. Every `gh` call is given 60 seconds.
"""
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

TIMEOUT = 60
PAGE = 100
MAX_REFS = 30
MAX_MANIFESTS = 40
SKIP_DIRS = {"node_modules", "dist", "build", "target", "coverage", "vendor"}
MANIFESTS = ("package.json", "pyproject.toml", "Cargo.toml")

QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    defaultBranchRef { name }
    issueOrPullRequest(number: $number) {
      __typename
      ... on Issue {
        title state body lastEditedAt
        author { __typename login }
        labels(first: %(page)d) { totalCount nodes { name } }
        assignees(first: 20) { nodes { login } }
        blockedBy(first: %(page)d) {
          totalCount
          nodes { number state stateReason repository { nameWithOwner } }
        }
        comments(last: %(page)d) {
          totalCount
          nodes { databaseId body createdAt author { login __typename } }
        }
        closedByPullRequestsReferences(last: %(page)d, includeClosedPrs: true) {
          totalCount
          nodes { number state title headRefName repository { nameWithOwner } author { __typename login } headRepository { nameWithOwner } }
        }
        timelineItems(itemTypes: [CROSS_REFERENCED_EVENT], last: %(page)d) {
          totalCount
          nodes { ... on CrossReferencedEvent { source {
            __typename
            ... on PullRequest { number state title headRefName repository { nameWithOwner } author { __typename login } }
          } } }
        }
      }
    }
  }
}
""" % {"page": PAGE}

PULL_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      body headRefOid mergeable
      comments(last: %(page)d) {
        totalCount
        nodes { databaseId body createdAt author { login __typename } }
      }
    }
  }
}
""" % {"page": PAGE}


def die(message):
    print(f"issue-context: {message}", file=sys.stderr)
    sys.exit(1)


def run(args):
    """Return (stdout, None) on success, (stdout or None, reason) otherwise."""
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT)
    except FileNotFoundError:
        return None, f"{args[0]} not found"
    except subprocess.TimeoutExpired:
        return None, f"no answer within {TIMEOUT} seconds"
    if done.returncode != 0:
        reason = (done.stderr.strip() or done.stdout.strip() or f"exit {done.returncode}").splitlines()[-1]
        return done.stdout or None, reason
    return done.stdout, None


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def emit(*fields):
    print("\t".join("-" if field is None else clean(str(field)) or "-" for field in fields))


def skipped(source, reason):
    print(f"# SKIPPED {source}: {clean(reason)}")


def local_repository():
    """The repository `gh` resolves for the current directory, as GitHub stores its name, or None."""
    out, reason = run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"])
    if reason is None and out and out.strip():
        return out.strip(), None
    return None, reason or "no repository"


def parse_argument(argument):
    match = re.fullmatch(r"(?:([\w.-]+/[\w.-]+)#|#)?(\d+)", argument.strip())
    if not match:
        die(f"not an issue reference: {argument!r} (expected n, #n or owner/repo#n)")
    return match.group(1), int(match.group(2))


def graphql(query, **variables):
    """Return (data, None), or (data or None, reason) when GitHub answered with errors."""
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        args += ["-F" if isinstance(value, int) else "-f", f"{key}={value}"]
    out, reason = run(args)
    data = None
    if out:
        try:
            data = json.loads(out).get("data")
        except ValueError:
            data = None
    if reason is None and data is None:
        reason = "unexpected answer"
    return data, reason


def mentioned_numbers(texts, own):
    seen = []
    for text in texts:
        # code is where colour values and HTML entities live; a reference is written as prose
        prose = re.sub(r"```.*?```|`[^`\n]*`", " ", text or "", flags=re.DOTALL)
        # "#12", not after a word character, "/" (another repository's ref) or "&" (an HTML entity)
        for found in re.findall(r"(?<![\w/&])#([1-9]\d*)\b", prose):
            number = int(found)
            if number != own and number not in seen:
                seen.append(number)
    return seen


PLAN_MARKER = re.compile(r"<!--\s*work-issue:plan\s+base=([0-9a-f]{7,40})(?:\s+adopts=(\d+))?\s*-->")
QUESTIONS_MARKER = re.compile(r"<!--\s*work-issue:questions\s*-->")
FINISH_MARKER = re.compile(
    r"<!--\s*work-issue:finish-stopped\s+branch=(\S+)\s+head=([0-9a-f]{7,40})\s+plan=(\d+)\s+attempt=(\d+)\s+reason=([a-z-]+)\s*-->"
)
RELEASE_MARKER = re.compile(
    r"<!--\s*work-issue:finish-released\s+branch=(\S+)\s+head=([0-9a-f]{7,40})\s+plan=(\d+)\s*-->"
)
RUN_MARKER = re.compile(r"<!--\s*work-issue:run-stopped\s+plan=(\d+|-)\s+attempt=(\d+)\s+reason=([a-z-]+)\s*-->")
TRUSTED_ROLES = {"admin", "maintain", "write"}
BUILTIN_ROLES = {"admin", "maintain", "write", "triage", "read", "none"}
_roles = {}
_unreadable = set()


def role_of(repo, login):
    """(role, None) or (None, reason): the login's permission on the repository (admin, maintain, write,
    triage, read, none); cached per repository and login. The answer has `role_name` (the assigned role,
    which is the role's own name for a custom role) and `permission` (the base role: admin, write, read or
    none; maintain arrives as write and triage as read). A built-in `role_name` is used as it is; a custom
    one is judged by its base `permission`, so a custom role built on write counts as write."""
    key = (repo.lower(), login.lower())
    if key not in _roles:
        out, reason = run(["gh", "api", f"repos/{repo}/collaborators/{login}/permission"])
        role = None
        if reason is None and out:
            try:
                data = json.loads(out)
                if isinstance(data, dict):
                    name, base = data.get("role_name"), data.get("permission")
                    role = name if isinstance(name, str) and name in BUILTIN_ROLES else base
            except ValueError:
                reason = "unexpected answer"
        _roles[key] = (role, None) if isinstance(role, str) and role else (None, reason or "no role in the answer")
    return _roles[key]


def is_trusted(repo, comment, account):
    """True for the account the agents act as and for an author with admin, maintain or write permission;
    False for everybody else, a bot (an app's comment never counts as the owner's, and the permission
    endpoint does not know apps), a deleted account; None when the role of a human author could not be
    read. Anyone can comment on a public issue; `author_association` says how someone relates to the
    repository, not what they may do (a member of an organisation can have read access only), so the
    permission is read. The callers treat None as "not trusted" where trust grants something (an answer, a
    comment shown to the agents) and as "unknown" where a trusted comment would invalidate something (a plan
    that a writer's comment follows is stale, so an unknown author makes it stale): an unreadable role must
    not leave a plan current. It is reported once as # SKIPPED permission."""
    author = comment.get("author") or {}
    login = author.get("login")
    if not login or author.get("__typename") == "Bot":
        return False
    if account and login.lower() == account.lower():
        return True
    role, reason = role_of(repo, login)
    if role is None:
        if login.lower() not in _unreadable:
            _unreadable.add(login.lower())
            skipped("permission", f"{login}: {reason}")
        return None
    return role in TRUSTED_ROLES


def print_blockers(connection):
    """One BLOCKEDBY line per blocker, and `# SKIPPED blocked-by` when the issue has more than were read."""
    nodes = [node for node in connection["nodes"] if node and node.get("repository")]
    for node in nodes:
        state = node["state"].lower()
        reason = (node.get("stateReason") or "").lower()
        if state != "closed" or reason not in ("completed", "not_planned", "duplicate"):
            reason = None
        emit("BLOCKEDBY", f"{node['repository']['nameWithOwner']}#{node['number']}", state, reason)
    if connection["totalCount"] > len(nodes):
        skipped("blocked-by", f"only {len(nodes)} of {connection['totalCount']} blockers were read")


def print_plan_state(repo, issue, comments, login):
    """PLAN and QUESTIONS lines. Anyone can comment on an issue, so only comments written by `login`
    (the account the agents act as) count as plan or questions, and only comments without a marker by an
    account with admin, maintain or write permission count as answers. Returns (comment id of the newest plan,
    the id it adopts or None), or (None, None). The adopted id is the `adopts=` value of the newest plan when it is
    the id of an earlier plan comment of `login`; any other value (its own id, a later id, a comment that is no plan,
    another author's comment) is printed as `-` and returns None."""
    if not login:
        skipped("plan", "the account is unknown, so plan and question comments cannot be attributed")
        return None, None
    plan = questions = None
    plans = []  # (databaseId, createdAt) of every plan comment of `login`, oldest first
    for comment in comments:  # oldest first: the last match is the newest
        first = (comment.get("body") or "").lstrip().split("\n", 1)[0]
        author = (comment.get("author") or {}).get("login") or ""
        if author.lower() != login.lower():
            continue
        match = PLAN_MARKER.fullmatch(first.strip())
        if match:
            plan = (comment, match.group(1), match.group(2))
            plans.append((comment["databaseId"], comment["createdAt"]))
        elif QUESTIONS_MARKER.fullmatch(first.strip()):
            questions = comment

    def is_marker(comment):
        first = (comment.get("body") or "").lstrip().split("\n", 1)[0].strip()
        return bool(
            PLAN_MARKER.fullmatch(first)
            or QUESTIONS_MARKER.fullmatch(first)
            or FINISH_MARKER.fullmatch(first)
            or RELEASE_MARKER.fullmatch(first)
            or RUN_MARKER.fullmatch(first)
        )

    def comments_after(since):
        """(comments by trusted accounts, comments whose author's role could not be read), both without markers"""
        later = [c for c in comments if (c.get("createdAt") or "") > since and not is_marker(c)]
        verdicts = [(c, is_trusted(repo, c, login)) for c in later]
        return [c for c, v in verdicts if v is True], [c for c, v in verdicts if v is None]

    if questions:
        state = "answered" if comments_after(questions["createdAt"])[0] else "open"
        emit("QUESTIONS", questions["databaseId"], questions["createdAt"], state)
    if plan:
        comment, base, claimed = plan
        adopted = next((pid for pid, created in plans if str(pid) == claimed and created < comment["createdAt"]), None)
        reason = "-"
        if (issue.get("lastEditedAt") or "") > comment["createdAt"]:
            reason = "issue-edited"
        elif comments_after(comment["createdAt"])[0]:
            reason = "owner-comment"
        elif comments_after(comment["createdAt"])[1]:
            reason = "unknown-commenter"
        elif questions and questions["createdAt"] > comment["createdAt"]:
            reason = "newer-questions"
        emit("PLAN", comment["databaseId"], comment["createdAt"], base, "current" if reason == "-" else "stale", reason, adopted)
        return comment["databaseId"], adopted
    return None, None

STOP_MARKER = re.compile(r"<!--\s*work-issue:stopped\s+head=([0-9a-f]{7,40})\s+reason=([a-z-]+)\s*-->")
VERDICT_HEADING = "## Independent local review"
REVIEWED_HEAD = re.compile(r"^Reviewed head:\s*`?([0-9a-f]{7,40})`?\s*$", re.MULTILINE)
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)


def print_resume(repo, owner, name, number, pulls, login, plan_id, adopted_id=None):
    """RESUME lines: one per open pull request that closes the issue and that this account wrote in this
    repository (not a fork), each followed by the STOPTEXT line of its newest stop marker and one ANSWER line
    per comment that makes it say answered.
    Whether it is the account's own work on the current plan is for the caller to compare; the lines only
    carry the facts. Anyone can comment on a PR, so verdicts and stop markers count only from `login`, and
    only comments without a marker by an account with admin, maintain or write permission count as an
    answer. The body of an ANSWER line is one ASCII-escaped JSON string, as in print_comments."""
    candidates = [
        (number, node)
        for number, (relation, node) in sorted(pulls.items())
        if relation == "closes"
        and node["state"] == "OPEN"
        and ((node.get("author") or {}).get("login") or "").lower() == (login or "\0").lower()
        and ((node.get("headRepository") or {}).get("nameWithOwner") or "").lower() == repo.lower()
    ]
    # the plan is linked as https://github.com/<repo>/issues/<n>#issuecomment-<id>, outside code: an id that
    # only appears somewhere in the text (a code span, a bare number, another repository) is no link
    plan_link = re.compile(rf"https?://github\.com/{re.escape(repo)}/(?:issues|pull)/{number}#issuecomment-(\d+)", re.IGNORECASE)
    for pull_number, _node in candidates:
        data, reason = graphql(PULL_QUERY, owner=owner, name=name, number=pull_number)
        pull = ((data or {}).get("repository") or {}).get("pullRequest")
        comments = (pull or {}).get("comments") or {}
        if not isinstance(pull, dict) or not isinstance(comments.get("nodes"), list) or not isinstance(pull.get("headRefOid"), str):
            skipped("resume", f"#{pull_number}: {reason or 'incomplete answer'}")
            continue
        if reason:
            skipped("resume", f"#{pull_number}: {reason}")
            continue
        nodes = [c for c in comments["nodes"] if c]
        if comments.get("totalCount", len(nodes)) > len(nodes):
            skipped("resume", f"#{pull_number}: only the newest {PAGE} of {comments['totalCount']} comments were read")
            continue
        linked = plan_link.findall(CODE.sub(" ", pull.get("body") or ""))
        plan = next((str(i) for i in (plan_id, adopted_id) if i is not None and str(i) in linked), linked[0] if linked else None)
        verdict_head, verdicts, stop = None, 0, None
        for comment in nodes:  # oldest first: the last match is the newest
            if ((comment.get("author") or {}).get("login") or "").lower() != login.lower():
                continue
            body = (comment.get("body") or "").lstrip()
            first = body.split("\n", 1)[0].strip()
            if first == VERDICT_HEADING:
                verdicts += 1
                found = REVIEWED_HEAD.search(body)
                verdict_head = found.group(1) if found else None
            else:
                marker = STOP_MARKER.fullmatch(first)
                if marker:
                    stop = (comment.get("createdAt") or "", marker.group(1), marker.group(2), comment)
        answers = []  # the comments after the newest stop marker that count as an answer, oldest first
        if stop:
            for comment in nodes:
                body = (comment.get("body") or "").lstrip()
                first = body.split("\n", 1)[0].strip()
                if (
                    (comment.get("createdAt") or "") > stop[0]
                    and first != VERDICT_HEADING
                    and not STOP_MARKER.fullmatch(first)
                    and is_trusted(repo, comment, login) is True
                ):
                    answers.append(comment)
        emit(
            "RESUME", f"#{pull_number}", pull["headRefOid"], plan, (pull.get("mergeable") or "UNKNOWN").lower(),
            verdict_head, verdicts, stop[1] if stop else None, stop[2] if stop else None, "answered" if answers else None,
        )
        if stop:
            later_verdicts = [
                c.get("createdAt") or ""
                for c in nodes
                if ((c.get("author") or {}).get("login") or "").lower() == login.lower()
                and (c.get("body") or "").lstrip().split("\n", 1)[0].strip() == VERDICT_HEADING
                and (c.get("createdAt") or "") > stop[0]
            ]
            print("\t".join([
                "STOPTEXT", f"#{pull_number}", str(stop[3]["databaseId"]), clean(stop[0]),
                clean(max(later_verdicts)) if later_verdicts else "-", json.dumps(stop[3].get("body") or "", ensure_ascii=True),
            ]))
        for comment in answers:
            print("\t".join([
                "ANSWER", f"#{pull_number}", str(comment["databaseId"]), clean(comment["author"]["login"]),
                clean(comment.get("createdAt")), json.dumps(comment.get("body") or "", ensure_ascii=True),
            ]))


def print_finish_stops(repo, comments, login):
    """FINISHSTOP lines: per branch the newest finish marker written by `login` (anyone can comment, so only
    the account the agents act as counts). Only facts: the caller compares head and plan with PUSHED and PLAN.
    answered: a later release marker (`finish-released`, same branch, same plan id, head equal or a prefix of
    the finish marker's head or the other way round) by an account with admin, maintain or write permission.
    A plain comment of a writer does not release; it makes the plan stale."""
    newest = {}
    for comment in comments:  # oldest first: the last match per branch is the newest
        author = (comment.get("author") or {}).get("login") or ""
        if author.lower() != login.lower():
            continue
        first = (comment.get("body") or "").lstrip().split("\n", 1)[0].strip()
        marker = FINISH_MARKER.fullmatch(first)
        if marker:
            newest[marker.group(1)] = (comment, marker.groups())
    for branch, (comment, (_b, head, plan, attempt, reason)) in newest.items():
        answered = False
        for later in comments:
            first = (later.get("body") or "").lstrip().split("\n", 1)[0].strip()
            release = RELEASE_MARKER.fullmatch(first)
            if (
                release
                and (later.get("createdAt") or "") > (comment.get("createdAt") or "")
                and release.group(1) == branch
                and release.group(3) == plan
                and (head.startswith(release.group(2)) or release.group(2).startswith(head))
                and is_trusted(repo, later, login) is True
            ):
                answered = True
                break
        emit("FINISHSTOP", branch, head, plan, attempt, reason, "answered" if answered else None)


def print_run_stop(repo, comments, login):
    """RUNSTOP line: the newest run marker written by `login` (anyone can comment, so only the account the agents
    act as counts). Only facts: the caller compares the plan id with PLAN and the attempt with its limit.
    answered: a later comment by an account with admin, maintain or write permission that is no marker (plan,
    questions, finish-stopped, finish-released, run-stopped). A comment whose author's role cannot be read never
    sets it: whoever cannot be shown to be a writer releases nothing.
    No line for a marker with plan `-` once `login` posted a plan after it: the plan is the result that ends the
    count, and without this the marker would match again as soon as that plan turns stale."""
    newest = None
    for comment in comments:  # oldest first: the last match is the newest
        author = (comment.get("author") or {}).get("login") or ""
        if author.lower() != login.lower():
            continue
        first = (comment.get("body") or "").lstrip().split("\n", 1)[0].strip()
        marker = RUN_MARKER.fullmatch(first)
        if marker:
            newest = (comment, marker.groups())
    if not newest:
        return
    comment, (plan, attempt, reason) = newest
    if plan == "-":
        for later in comments:
            author = (later.get("author") or {}).get("login") or ""
            first = (later.get("body") or "").lstrip().split("\n", 1)[0].strip()
            if (
                author.lower() == login.lower()
                and (later.get("createdAt") or "") > (comment.get("createdAt") or "")
                and PLAN_MARKER.fullmatch(first)
            ):
                return
    answered = False
    for later in comments:
        first = (later.get("body") or "").lstrip().split("\n", 1)[0].strip()
        if (
            (later.get("createdAt") or "") > (comment.get("createdAt") or "")
            and not (
                PLAN_MARKER.fullmatch(first)
                or QUESTIONS_MARKER.fullmatch(first)
                or FINISH_MARKER.fullmatch(first)
                or RELEASE_MARKER.fullmatch(first)
                or RUN_MARKER.fullmatch(first)
            )
            and is_trusted(repo, later, login) is True
        ):
            answered = True
            break
    emit("RUNSTOP", comment["databaseId"], plan, attempt, reason, "answered" if answered else None)


def print_comments(repo, comments, account):
    """COMMENT lines for the comments of accounts that are trusted (see is_trusted) and one OMITTED line
    with the number of the others. Run markers of `account` are left out and not counted: planner rules take
    the newest trusted comment as the owner's answer, and a run marker posted after the answer would take its
    place. A body is one JSON string (ASCII-escaped): a raw tab, newline or
    separator in somebody's text cannot start a line of its own or pass for a line kind."""
    omitted = 0
    for comment in comments["nodes"]:
        login = (comment.get("author") or {}).get("login")
        first = (comment.get("body") or "").lstrip().split("\n", 1)[0].strip()
        if account and (login or "").lower() == account.lower() and RUN_MARKER.fullmatch(first):
            continue
        if is_trusted(repo, comment, account) is True:
            print("\t".join([
                "COMMENT", str(comment["databaseId"]), clean(login), clean(comment.get("createdAt")),
                json.dumps(comment.get("body") or "", ensure_ascii=True),
            ]))
        else:
            omitted += 1
    print(f"OMITTED\t{omitted}")


def print_refs(repo, owner, name, numbers, account):
    """REF lines. Anyone can open an issue or a pull request, so the title is printed only when the author
    is trusted (see is_trusted), else `-`: the number, kind and state do not depend on it."""
    if len(numbers) > MAX_REFS:
        skipped("refs", f"{len(numbers)} numbers are mentioned, only the first {MAX_REFS} were looked up")
        numbers = numbers[:MAX_REFS]
    if not numbers:
        return
    fields = " ".join(
        f"n{number}: issueOrPullRequest(number: {number}) {{ __typename "
        f"... on Issue {{ number state title author {{ __typename login }} }} "
        f"... on PullRequest {{ number state title author {{ __typename login }} }} }}"
        for number in numbers
    )
    # a mentioned number that is neither an issue nor a pull request makes GitHub answer with an
    # error next to the data for the others; only an answer without any data is a failure
    data, reason = graphql(
        f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {fields} }} }}",
        owner=owner,
        name=name,
    )
    found = (data or {}).get("repository")
    if found is None:
        skipped("refs", reason or "no answer")
        return
    for number in numbers:
        node = found.get(f"n{number}")
        if node:
            kind = "pr" if node["__typename"] == "PullRequest" else "issue"
            trusted = is_trusted(repo, node, account) is True
            emit("REF", f"#{node['number']}", kind, node["state"].lower(), node["title"] if trusted else None)


def plan_from_messages(messages, repo, number):
    """The plan comment id (a string) when every commit message carries the trailer line
    `Work-issue-plan: https://github.com/<repo>/issues/<number>#issuecomment-<id>` and all ids are the same,
    else None (also for no messages). The line has to match as a whole; host and repository are compared
    without regard to case."""
    trailer = re.compile(
        rf"Work-issue-plan:[ \t]*https://github\.com/{re.escape(repo)}/issues/{number}#issuecomment-(\d+)[ \t]*",
        re.IGNORECASE,
    )
    ids = set()
    for message in messages:
        found = [m.group(1) for m in (trailer.fullmatch(line.rstrip("\r")) for line in message.split("\n")) if m]
        if not found:
            return None
        ids.update(found)
    return ids.pop() if len(ids) == 1 else None


def print_pushed(repo, owner, default, number, branches):
    """PUSHED lines for the remote branches that hold commits beyond the default branch and are the head
    of no pull request of this repository, whatever its state: the branch of a closed or squash-merged PR
    stays on the remote and is not an aborted run's."""
    if not branches:
        return
    if not default:
        skipped("pushed", "the repository has no default branch to compare with")
        return
    for branch in branches:
        out, reason = run(["gh", "api", f"repos/{repo}/compare/{quote(default, safe='/')}...{quote(branch, safe='/')}"])
        try:
            info = json.loads(out) if reason is None else None
            ahead, commits = info["ahead_by"], info["commits"]
            ok = isinstance(ahead, int) and isinstance(commits, list) and all(
                isinstance(c, dict) and isinstance(c.get("sha"), str)
                and isinstance((c.get("commit") or {}).get("message"), str)
                for c in commits
            )
        except (ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            skipped("pushed", f"{branch}: {reason or 'unexpected answer from the compare endpoint'}")
            continue
        if ahead == 0:
            continue
        if ahead > len(commits):
            skipped("pushed", f"{branch}: only {len(commits)} of {ahead} commits were returned")
            continue
        out, reason = run(["gh", "api", f"repos/{repo}/pulls?state=all&head={quote(owner + ':' + branch, safe='')}"])
        try:
            opened = json.loads(out) if reason is None else None
        except ValueError:
            opened = None
        if not isinstance(opened, list):
            skipped("pushed", f"{branch}: {reason or 'unexpected answer from the pull request list'}")
            continue
        if opened:
            continue
        plan = plan_from_messages([c["commit"]["message"] for c in commits], repo, number)
        emit("PUSHED", branch, commits[-1]["sha"], ahead, plan)


def print_branches(repo, owner, default, number):
    # the form step 2 of the skill creates, plus the common "issue-<n>"; a number elsewhere in a
    # name (release/2.19, v19, lodash-4.17.19) is a version, not this issue
    pattern = re.compile(rf"(?:^|/)(?:issue[-_]?)?{number}(?:[-_]|$)", re.IGNORECASE)
    remote = []
    out, reason = run(["gh", "api", f"repos/{repo}/branches", "--paginate", "-q", ".[].name"])
    if reason is not None:
        skipped("remote-branches", reason)
    else:
        for branch in out.split():
            if pattern.search(branch):
                emit("BRANCH", "remote", branch)
                remote.append(branch)
    out, reason = run(["git", "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads"])
    if reason is not None:
        skipped("local-branches", reason)
    else:
        for branch in out.split():
            if pattern.search(branch):
                emit("BRANCH", "local", branch)
    print_pushed(repo, owner, default, number, [b for b in remote if b != default])


def manifest_version(path):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, ValueError):  # ValueError covers a file that is not UTF-8
        return "-"
    if path.endswith(".json"):
        try:
            content = json.loads(text)
        except ValueError:
            return "-"
        version = content.get("version") if isinstance(content, dict) else None
        return version if isinstance(version, str) and version else "-"
    # pyproject.toml / Cargo.toml: the `version = "..."` of [project], [package] or [tool.poetry]
    section = None
    for line in text.splitlines():
        header = re.match(r"\s*\[([^\]]+)\]", line)
        if header:
            section = header.group(1).strip()
            continue
        if section in ("project", "package", "tool.poetry"):
            found = re.match(r"\s*version\s*=\s*[\"']([^\"']+)[\"']", line)
            if found:
                return found.group(1)
    return "-"


def print_manifests():
    found = []
    for root, dirs, files in os.walk("."):
        depth = 0 if root == "." else root.count(os.sep)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")) if depth < 2 else []
        for name in MANIFESTS:
            if name in files:
                found.append(os.path.normpath(os.path.join(root, name)))
    found.sort(key=lambda path: (path.count(os.sep), path))
    if len(found) > MAX_MANIFESTS:
        skipped("manifests", f"{len(found)} manifests found, only the first {MAX_MANIFESTS} are listed")
    for path in found[:MAX_MANIFESTS]:
        emit("MANIFEST", path, manifest_version(path))


def print_worktree():
    # --no-optional-locks: a plain `git status` refreshes and rewrites .git/index
    # --untracked-files=normal: the user's status.showUntrackedFiles=no would hide an untracked file that is not ignored
    status, reason = run(["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"])
    if reason is not None:
        skipped("worktree", reason)
        return
    branch, _ = run(["git", "branch", "--show-current"])
    emit("WORKTREE", "dirty" if status.strip() else "clean", (branch or "").strip() or "(detached)")


def main():
    if len(sys.argv) == 2 and sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0)
    comments_only = "--comments" in sys.argv[1:]
    arguments = [a for a in sys.argv[1:] if a != "--comments"]
    if len(arguments) != 1:
        die("expected one argument: n, '#n' or 'owner/repo#n' (an unquoted # starts a shell comment), optionally --comments")
    typed, number = parse_argument(arguments[0])
    local, local_reason = local_repository()
    if not typed and not local:
        die(f"cannot resolve the repository of the current directory: {local_reason}")
    owner, name = (typed or local).split("/", 1)

    data, reason = graphql(QUERY, owner=owner, name=name, number=number)
    repository = (data or {}).get("repository") or {}
    issue = repository.get("issueOrPullRequest")
    if not issue:
        die(f"cannot read {typed or local}#{number}: {reason or 'it does not exist or is not readable'}")
    repo = repository["nameWithOwner"]
    if issue["__typename"] != "Issue":
        die(f"{repo}#{number} is a pull request, not an issue")
    owner, name = repo.split("/", 1)
    # GitHub can answer with the issue and an error for a single field, which is then null. The
    # fields the first lines need are checked before anything is printed; a missing list is
    # replaced by an empty one and reported as SKIPPED where its lines would have been.
    if not isinstance(issue.get("title"), str) or not isinstance(issue.get("state"), str):
        die(f"cannot read {repo}#{number}: {reason or 'incomplete answer'}")
    empty = {"totalCount": 0, "nodes": []}
    partial = {}
    for field, source in (
        ("closedByPullRequestsReferences", "pull-requests"),
        ("timelineItems", "pull-requests"),
        ("comments", "comments"),
        ("blockedBy", "blocked-by"),
        ("labels", "labels"),
        ("assignees", "assignees"),
    ):
        value = issue.get(field)
        if not isinstance(value, dict) or not isinstance(value.get("nodes"), list):
            issue[field] = dict(empty)
            partial[source] = reason or "GitHub returned no data for this part"
        else:
            value["nodes"] = [node for node in value["nodes"] if node]
            value.setdefault("totalCount", len(value["nodes"]))
    if reason and not partial:
        partial["query"] = reason

    if comments_only:
        login, login_reason = run(["gh", "api", "user", "-q", ".login"])
        account = login.strip() if login_reason is None and login.strip() else None
        if not account:
            skipped("account", login_reason or "no login")
        if "comments" in partial:
            skipped("comments", partial["comments"])
        if issue["comments"]["totalCount"] > len(issue["comments"]["nodes"]):
            skipped("comments", f"only the newest {PAGE} of {issue['comments']['totalCount']} comments were read")
        print_comments(repo, issue["comments"], account)
        return

    author = issue["author"] or {"login": "ghost", "__typename": "User"}
    emit(
        "ISSUE",
        f"{repo}#{number}",
        issue["state"].lower(),
        author["login"],
        "bot" if author["__typename"] == "Bot" else "human",
        ",".join(label["name"] for label in issue["labels"]["nodes"]),
        ",".join(user["login"] for user in issue["assignees"]["nodes"]),
    )
    for source in ("labels", "assignees", "query"):
        if source in partial:
            skipped(source, partial[source])
    labels = issue["labels"]
    if labels["totalCount"] > len(labels["nodes"]):
        skipped("labels", f"only {len(labels['nodes'])} of {labels['totalCount']} labels were read")
    emit("TITLE", issue["title"])
    emit("DEFAULT", (repository.get("defaultBranchRef") or {}).get("name"))
    emit("CHECKOUT", local or "-", ("match" if local.lower() == repo.lower() else "mismatch") if local else "unknown")

    login, login_reason = run(["gh", "api", "user", "-q", ".login"])
    if login_reason is None and login.strip():
        emit("ACCOUNT", login.strip())
    else:
        skipped("account", login_reason or "no login")

    closing = issue["closedByPullRequestsReferences"]
    crossrefs = issue["timelineItems"]
    if "pull-requests" in partial:
        skipped("pull-requests", partial["pull-requests"])
    for connection, what in ((closing, "pull requests that close the issue"), (crossrefs, "cross-references")):
        if connection["totalCount"] > len(connection["nodes"]):
            skipped("pull-requests", f"only the newest {PAGE} of {connection['totalCount']} {what} were read")
    pulls = {}
    for node in closing["nodes"]:
        if node and node["repository"]["nameWithOwner"] == repo:
            pulls[node["number"]] = ("closes", node)
    for item in crossrefs["nodes"]:
        node = (item or {}).get("source") or {}
        if node.get("__typename") == "PullRequest" and node["repository"]["nameWithOwner"] == repo:
            pulls.setdefault(node["number"], ("mentions", node))
    account = login.strip() if login_reason is None and login.strip() else None
    for pull_number in sorted(pulls):
        relation, node = pulls[pull_number]
        trusted = is_trusted(repo, node, account) is True
        emit(
            "PR", f"#{pull_number}", node["state"].lower(), relation,
            node["headRefName"] if trusted else None, node["title"] if trusted else None,
        )
    if "blocked-by" in partial:
        skipped("blocked-by", partial["blocked-by"])
    print_blockers(issue["blockedBy"])

    comments = issue["comments"]
    if "comments" in partial:
        skipped("comments", partial["comments"])
    if comments["totalCount"] > len(comments["nodes"]):
        skipped("comments", f"only the newest {PAGE} of {comments['totalCount']} comments were searched for mentions")
    # a mention steers what the planner reads next, so only the body and trusted comments are searched
    texts = [issue.get("body")] + [
        comment.get("body") for comment in comments["nodes"]
        if is_trusted(repo, comment, account) is True
    ]
    plan_id, adopted_id = print_plan_state(repo, issue, [c for c in comments["nodes"] if c], account)
    if account:
        print_resume(repo, owner, name, number, pulls, account, plan_id, adopted_id)
    elif any(relation == "closes" for relation, _ in pulls.values()):
        skipped("resume", "the account is unknown, so its own pull requests cannot be recognised")
    print_refs(repo, owner, name, [n for n in mentioned_numbers(texts, number) if n not in pulls], account)
    print_branches(repo, owner, (repository.get("defaultBranchRef") or {}).get("name"), number)
    if account:
        print_finish_stops(repo, [c for c in comments["nodes"] if c], account)
        print_run_stop(repo, [c for c in comments["nodes"] if c], account)
    print_manifests()
    print_worktree()


if __name__ == "__main__":
    main()
