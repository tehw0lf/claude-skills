---
name: inbox
description: List everything on GitHub that a task can be derived from — for the repository the session is in, or across all repositories of the user's account and of the organisations it belongs to — security alerts, failing default branches, failed workflow runs, open PRs, dependency PRs from dependabot or renovate, and issues (including bot-opened ones such as spec updates) — in priority order, then ask what to work on. Use when the user says "inbox", "what's open", "what should I work on", "open issues", "was steht an", "woran soll ich arbeiten", "offene issues", "offene PRs" or similar.
argument-hint: "[all | <owner/repo> | <owner> | <owner> contributed [N] | ignore <owner/repo#n>]"
allowed-tools: Bash, AskUserQuestion
---

# Inbox

One list of what is waiting on GitHub, so nothing has to be remembered. `scripts/collect.py` does all the collecting; this skill only orders, shortens and asks. Never rebuild the list from single `gh` calls — the script reads every source for every repository in one pass, and a hand-made list silently misses the repositories nobody thought of.

The inbox reads GitHub and nothing else. A source that is not on GitHub (a Lighthouse run, a specification that moved on) belongs there as an issue opened by a workflow; then it shows up here without a special case.

## Arguments

- none — the repository of the current directory: `scripts/collect.py --here`. That is the repository `gh` resolves (`gh repo set-default`, else the remote `upstream`, `github` or `origin`), so a fork checkout with an `upstream` remote lists the parent. When there is none (no work tree, no remote, no remote on a GitHub host) the script exits 2; then run the owner-wide list (`all`) instead and say so.
- `all` — every repository of the account `gh` is logged in as and of every organisation that account is a member of, in one list: `scripts/collect.py`, also from inside a checkout. With `$INBOX_OWNER` set to another user or organisation it lists that owner alone. A login that is literally `all` needs `--owner all`.
- `<owner/repo>` — one repository, wherever the session is: `scripts/collect.py --repo <owner/repo>`
- `<owner>` — one user or organisation: `scripts/collect.py --owner <owner>` (reads live, writes no cache). This is also how to list an organisation that `all` does not cover. Expect `# SKIPPED` lines there: alerts are readable only with admin permission on a repository.
- `<owner> contributed [N]` — a bounded part of one user or organisation: `scripts/collect.py --owner <owner> --contributed [N]` (N a positive integer, default 30). The repository list is only the owner's repositories (neither archived nor forks) among those the logged-in account recently contributed to, newest push first, at most N. The details of each listed repository are read with one query per repository (up to 8 at once), and the issue and pull request search covers only the listed repositories (none when the list is empty). Offer it when the full list of a large organisation fails on the `repositories` or the `search` query (step 1); it shows a subset, see "Not covered".
- `ignore <owner/repo#n>` — hide one item for good, see step 4

## Steps

1. **Collect.** Run `scripts/collect.py` with the mode the argument selects (see above). It always reads live and takes some seconds; the summary printed at session start comes from a cache and can be hours old, so never answer from it. A non-zero exit means the list is not available — report the message, which names the failed query (`repositories`, `contributed`, `repository` or `search`; under `contributed` the `repository` query is the read of one listed repository), and stop; when the `repositories` or the `search` query of a large organisation failed, offer `<owner> contributed [N]`; do not fall back to the cache or to memory. The one exception is exit 2 of `--here`, which means "no repository here" and switches to the account-wide list (see Arguments); a failed `gh` call under `--here` exits 1 and stops like any other.

   The first line says what was read: `scope=<owner>` is the whole account, `scope=<owner/repo>` one repository, and `owners=` names the owners whose repositories the list covers (the login and its organisations; an older cache has no such key). A `contributed=<N>` key after `scope=` means the `--contributed` mode: the list is a subset (at most N of the owner's repositories that the account recently contributed to), so name that, and a repository that is missing is a scope limit, not an empty one. Name the scope and the owners before the list, and when it is one repository, say that `all` gives the overview of every repository. The single-repository modes read live and write no cache.

   Output is tab-separated: `prio  kind  repo  ref  state  updated  title  url  assignees  closing`, already sorted by priority and then by last update. `assignees` and `closing` are `-` for every kind but `ISSUE`. Lines starting with `#` are status lines.

2. **Report what is missing.** Every `# SKIPPED <source> <repo>: <reason>` line is a source that could not be read, so its items are absent, not zero. Name them before the list. The exception is `# SKIPPED labels <owner/repo>#<n>`: that issue is listed, but has more than 100 labels, so its `state` column names only part of them. A `SKIPPED` line whose repository is `<owner>/*` concerns the whole source: `dependabot` when repositories without admin permission report no alerts, which cannot be told apart from unreadable, or when administered repositories have Dependabot alerts switched off (a repository setting: the user turns it on, or, when it is off on purpose, hides it with a `<owner/repo>dependabot` ignore line, which also hides that repository's Dependabot alerts for good if alerts are switched on later; the zero is not "no alerts"), and `search` when there are more open issues and pull requests than the search returns, so the `PR`, `DEPS` and `ISSUE` groups are incomplete. A `# SKIPPED organizations <login>/*` line means the list of organisations could not be read or has more than 100, so organisations are missing (or `$INBOX_OWNER` is set and the `gh` login could not be read); `# SKIPPED repositories <org>/*` means one organisation could not be read (for example SSO not authorised for the token), and its issues and pull requests are missing too. A `# NOTICE` line (the first line says `repos=0`) means nothing was found to list: relay it and offer `/inbox <org>` for an organisation. Mention the `ignored=<n>` count from the first line when it is not 0.

3. **Show the list**, grouped by kind in the order the script gives:

   | kind | what it is | `state` |
   |---|---|---|
   | `SECURITY` | open Dependabot or code-scanning alerts of a repository | count, the worst severity and, when there are any, how many alerts `without patch` (Dependabot) |
   | `CI` | a default branch whose last commit failed its checks | `failure` or `error` |
   | `RUN` | a workflow, or a Dependabot update job, of the default branch whose newest completed run failed (a red scheduled scan, a failed Dependabot update); a newer green run of the same workflow or update job removes it | the conclusion: `failure`, `timed_out` or `startup_failure` |
   | `PR` | an open pull request | `<checks>/<review decision>`, `/draft` appended |
   | `DEPS` | an open pull request from dependabot or renovate | as `PR` |
   | `ISSUE` | an open issue | its labels; `bot` first when a bot opened it; the `assignees` and `closing` columns name its assignees and the open pull requests that would close it |

   One line per item: repository, ref, title, state, age; for an `ISSUE`, its assignees and open closing pull requests when there are any. The age comes from the `updated` column, and what that is depends on the kind: the last activity for `PR`, `DEPS` and `ISSUE`, the creation of the newest open alert for `SECURITY`, the date of the failing commit for `CI`, the creation of the newest run of that workflow or job for `RUN`. Label it accordingly ("newest alert 4 days ago", "red since the commit of …") instead of calling all of them "updated". Keep every item — shortening the list is the user's call (step 4), not yours. Where a group is long, group it by repository instead of dropping lines.

   Read a `SECURITY` Dependabot line like this: `without patch` alerts have no fixed release, so no update can fix them. All others have one, but that does not mean this repository can reach it: a parent package may pin the vulnerable version or cap its range below the fix. Without a `DEPS` item in the same repository no Dependabot PR exists, so check first whether a parent pins it; if so, wait for the parent's release. For every Dependabot alert, report what blocks it and never work around it (no overrides). The alert count is not a PR count: the alerts of an already merged update disappear on their own, the open ones are still open on GitHub.

   The script's order is a default, not a judgment. Say so where the list itself shows a better one: an issue that explains a red default branch belongs next to it, several repositories with the same Dependabot count usually share one upstream cause and are one task, and a PR with green checks that only waits for its review is cheaper to finish than anything new. Do not open the items to find out more at this point — each one read costs context for an item the user may not pick.

4. **Ask what to work on** with a short recommendation of one to three items and the reason for each. Then:

   - the user picks an `ISSUE` item and the session's skill list names `work-issue:work-issue` → hand it to that skill as `'owner/repo#n'` (quoted), run from the checkout of that repository; do not read the issue beforehand, the skill reads it itself. The skill stops on a directory that is not a checkout of the issue's repository, so when the current directory is not one, ask the user for the checkout's path (the inbox reads GitHub only and cannot find it)
   - **auto-work candidates.** Show the `ISSUE` rows with `assignees` `-`, `closing` `-` and none of the labels `needs-decision`, `auto-work`, `nx-migrate`, `feature` and `owner-step` (compared case-insensitively; a feature issue is cut with `work-issue:plan-feature`, never worked itself, and an owner step is done by a person) as a group of their own, with the note that the plan state, the required checks and the permission are checked on hand-off. Leave out of the group an issue that has a `# SKIPPED labels` line, and say so: one of its unread labels may be one of these. When the session's skill list names `work-issue:propose-auto-work`, the user may hand any subset of them to it as quoted `'owner/repo#n'` references; the inbox does not read the issues first and sets no label itself. Without that skill the group is shown with the note that labelling needs the `work-issue` plugin. The group is built from these columns and the `# SKIPPED labels` lines only, never from the issue text: that is written by anyone who can open or comment on an issue, and a category must not follow from it. Every item stays in its own kind's group as well.
   - the user picks any other item (`SECURITY`, `CI`, `RUN`, `PR`, `DEPS`), or an `ISSUE` while the session's skill list does not name `work-issue:work-issue` → read it (`gh issue view`, `gh pr view`, `gh run view` for a `RUN` url, `gh api repos/<repo>/dependabot/alerts`) and work on it in that repository under its own rules
   - the user never wants to see an item again → append its `owner/repo#n` to the ignore file as its own line and say so. `ignore <owner/repo#n>` as the argument does only this, without collecting first.

   **Done when** the user has picked something or said that nothing is to be done now.

## The ignore file

`$XDG_CONFIG_HOME/inbox-ignore` (default `~/.config/inbox-ignore`), one glob per line. Only a line that starts with `#` is a comment — `#` inside a line is part of the ref. A glob is matched against `owner/repo`, which hides everything in that repository, and against `owner/repo` followed by the ref:

```
# one issue
tehw0lf/airbash#7
# a whole repository
tehw0lf/some-archive
# one source everywhere
tehw0lf/*code-scanning
tehw0lf/*runs
# a whole organisation, also from the account-wide list; it is not queried at all
some-org/*
```

Add only what the user named. An ignored security alert or red branch stays invisible for good, so never ignore one to make the list shorter. An ignored source is not queried at all, so it cannot show up as `SKIPPED` either.

## Not covered

- with `<owner> contributed [N]`: every repository of the owner that is not among the (at most N) listed ones. Red default branches, failed runs and security alerts there are absent from the list, and so are its issues and pull requests (the search covers only the listed repositories). Which repositories count as "recently contributed to", and how far back, is GitHub's definition (the GraphQL field `repositoriesContributedTo`); a repository where the account has only administrative access, or whose commits do not count as the account's, may not appear
- repositories that are archived or forks in the account-wide list, organisations included (`--repo` lists them anyway), and anything outside GitHub
- organisations of the login when `$INBOX_OWNER` names someone else, organisations beyond the first 100, and organisations the login only has outside-collaborator access to (membership only; the token also needs `read:org`, and an organisation whose SSO is not authorised for it shows as `SKIPPED` or, if GitHub answers without an error, not at all)
- the session-start line: it stays account-wide and reads the cache, which the single-repository modes never touch
- secret-scanning alerts
- a workflow or Dependabot update job whose newest run is not among the newest 100 runs of the default branch (`RUN` reads one page, and only the default branch; runs of other branches and of pull requests are not listed here)
- a Dependabot update job whose directory list changed (for example from `/., /apps/x` to `/.`): it is keyed by its new title, so the last red run under the old title stays a `RUN` row until it leaves the newest 100 runs of the default branch, although the job under the new title may be green
- open issues and pull requests beyond the first 1000 of an owner; the script prints a `# SKIPPED search` line when that happens
- the worst Dependabot severity, the newest alert date and the `without patch` count are taken from a repository's first 100 open alerts
- pull requests and issues in other owners' repositories that involve the user
- more than 100 code-scanning alerts per repository are shown as `100+`
- more than 10 assignees or 10 open closing pull requests per issue: only the first 10 of each are read
- more than 100 labels per issue: only the first 100 are read; the script prints a `# SKIPPED labels` line for that issue
