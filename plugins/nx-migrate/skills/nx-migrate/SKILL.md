---
name: nx-migrate
description: Migrate an Nx monorepo to the latest Nx version, or to a given target version — applies migrations, resolves dependency conflicts, fixes lint/test/build errors, opens a PR. Use when the user says "nx migrate", "update nx", or "upgrade nx".
argument-hint: "[<version>] [--skip-e2e]"
allowed-tools: Bash, Read, Edit, Write, TodoWrite
---

# Nx Migrate

## Steps

### 1. Pre-flight

Stop unless `nx.json` exists and `git status --short --untracked-files=normal` is empty — ask the user to commit or stash.

Then check the install configuration, before any branch or install exists:

```bash
<skill directory>/scripts/check-install-config.py "$PWD"
```

Call it by its full path, the base directory of this skill plus `scripts/check-install-config.py`; the argument is the working directory, the one holding `nx.json` and where every `npm install` of this skill runs. The script prints one line per finding and nothing when the repository is clean; the docstring of the script is the list of what it checks. **Stop before step 2 (no branch, no install) if it prints any line or exits non-zero**, and report the lines. Do not work around a finding with command-line flags or by editing the setting inside this run's branch. The run edits no configuration outside the repository either (an ignored file such as an ignored `.npmrc`, the user or global npm configuration, the environment): a session running unsupervised only reports these lines. Such a file can hold other settings, a registry token for example, and an edit there changes the machine for every later run without showing up in the PR, so only the person whose configuration it is can make it.

The reason: with `legacy-peer-deps` or `force` in effect, `npm install` in step 4 does not report peer conflicts, and an existing override pins a version without a message, so the ban in step 4 never gets the chance to fire. The install goes green on a combination no package declared compatible, and the migration's lockfile records it. `packageExtensions` and an npm extension file (`.npm-extension.mjs`, `.npm-extension.cjs`) rewrite peer requirements in the same way. The script also reads Yarn and pnpm sources; this skill stays npm-only.

What follows from a line:

- `NPMRC`, `OVERRIDE`, `EXTENSION`, `YAML`, or `CONFIG … project`: the setting is the repository's own state when git tracks the file it comes from (`git ls-files --error-unmatch <file>`; for `NPMRC` and `CONFIG … project` the `.npmrc` in the working directory, for `OVERRIDE` its `package.json`, for `EXTENSION` and `YAML` the file the line names). It is then fixed in the repository's own PR first; the migration waits for it. A file that git does not track is the configuration of the person who started the run, like the next bullet: no change to the repository removes the setting. Report it; the person who started the run removes the setting from that file, outside this run (not the file, which may hold other configuration such as a registry token), then the run is repeated. Because the clean-tree check above already stops on any untracked file that is not ignored, this is an ignored file.
- `CONFIG … user`, `global`, `builtin`, `env` or `cli`: the setting is the configuration of the machine or session that runs the skill, not of the repository. Report it; the person who started the run removes it there, outside this run, then the run is repeated.
- `CONFIG … unknown`: the origin could not be determined. Report it and decide nothing.
- `SKIPPED`: the value could not be read, which is not a pass. Report the line.

Then record the installed version: `node -p "require('./node_modules/nx/package.json').version"`.

**Target version.** The skill takes an optional exact version as its argument (`nx-migrate 23.3.1`); `<target>` below is that version when it is given and `latest` otherwise. Without the argument nothing in this paragraph runs and the skill migrates to the latest release as before. With it, check it before step 2:

```bash
<skill directory>/scripts/check-target.js <installed version> <version>
```

Call it by its full path, the base directory of this skill plus `scripts/check-target.js`. The script accepts only an exact, published version (no range, dist-tag, `v` prefix or partial version) and prints `TARGET`, `INSTALLED`, `ORDER`, `PRERELEASE` and `LATEST` lines; the docstring of the script is the full description. If the installed version could not be read (no `node_modules` yet, a fresh clone), pass `-` instead: the script then checks the version and its publication only and prints `ORDER unknown`, and the order is decided by the check after `npm ci` in step 2. **Stop before step 2 (no branch, no install)** and report the output if it exits non-zero or prints `ORDER equal` or `ORDER older`: an equal version leaves nothing to migrate and a lower one would be a downgrade. The reason for the script: the version ends up in a branch name, a PR title and the provenance check (`verify-nx-provenance.js` runs it inside a shell command), so it is validated as strict semver before any of them sees it. The skill does not decide whether a prerelease target is acceptable: `PRERELEASE yes` is reported, and the caller (for `nx-migrator` a stop) decides.

### 2. Branch

Record the current branch (`git branch --show-current`; empty output means a detached HEAD, record `git rev-parse HEAD` instead), then create the branch from the fetched default branch:

```bash
git fetch origin
gh repo view --json defaultBranchRef -q .defaultBranchRef.name    # <default>
git rev-parse --verify --quiet refs/heads/chore/nx-migrate-<target>    # exit 0: the branch exists, stop (below)
git ls-remote --exit-code --heads origin refs/heads/chore/nx-migrate-<target>    # exit 0: the remote branch exists, stop (below); exit 2: it does not
git switch --no-overwrite-ignore -c chore/nx-migrate-<target> refs/remotes/origin/<default>
```

(`chore/nx-migrate-latest` without a target version, `chore/nx-migrate-<version>` with one.)

Then record the commit the branch starts from (`git rev-parse HEAD`, called the start commit below): steps 10, 11 and 12 measure against it, because Nx may commit during step 5. After a branch update by `nx-migrator`, step 10 and the PR body lines of step 12 measure against the merged base instead (step 10, "After a branch update").

**Stop before the switch (no branch, no install)** when the `rev-parse` line exits 0 or the `ls-remote` line exits 0 (when both do, report both). A local branch already exists: `git switch -c` would refuse its name, and deleting or resetting it (`git switch -C`, `git branch -D`) or taking another name could discard commits of an earlier run or of an open PR. A remote branch already exists: unless its tip is already in the default branch's history, the push in step 12 would be refused as non-fast-forward after the whole run (and when it is, the push would succeed and move that branch, and any open pull request on it, onto this run's commits), and the branch may belong to an open pull request of an earlier run, so the same holds for it. When the `rev-parse` line exited 0, report the local branch and what it holds beyond the default branch (`git log --oneline refs/remotes/origin/<default>..refs/heads/chore/nx-migrate-<target>`), together with the local tip (run both only then: without a local branch they fail). When the `ls-remote` line exited 0, report for the remote branch the remote tip (the SHA of the `ls-remote` line) and, when `refs/remotes/origin/chore/nx-migrate-<target>` resolves to that same SHA after the fetch, `git log --oneline refs/remotes/origin/<default>..refs/remotes/origin/chore/nx-migrate-<target>`; otherwise say that the log was not available (the fetch did not bring that ref, for example a clone with a narrowed refspec). The remote is asked with `ls-remote` and not by the remote-tracking ref, because the `--delete-branch` merge of `nx-migrator` deletes the remote branch and a fetch without `--prune` leaves its tracking ref behind, so the reused name `chore/nx-migrate-latest` would stop on a branch that no longer exists. An `ls-remote` exit other than 0 and 2 (network, authentication) also stops before the switch and is reported as unverified, not read as "no remote branch". Then list the pull requests that use the branch as their head:

```bash
git rev-parse refs/heads/chore/nx-migrate-<target>    # the local tip, only when the local branch exists
gh pr list --head chore/nx-migrate-<target> --state all --json number,state,headRefOid,isCrossRepository,mergedAt
```

Read each pull request against the local tip, the remote tip, or both, whichever exist. Read them together, because the log alone cannot tell merged work from unmerged work: `nx-migrator` merges with `--squash`, which puts a new commit on the default branch and leaves the branch's own commits out of its ancestry, so the log lists them all even though their content is merged. A `MERGED` pull request with `isCrossRepository` false whose `headRefOid` equals the tip it is compared with means the branch's content was merged and the log is only that effect. An `OPEN` pull request with `isCrossRepository` false whose `headRefOid` equals the tip it is compared with means the branch belongs to that pull request; with several pull requests under one name (`chore/nx-migrate-latest` is reused by every run without a target), each is read on its own by the same two checks, and a state that differs between them is reported as it is. No such pull request, or a tip that differs from every head, means the branch may hold work that is not merged (or the pull request's head moved on remotely). `--head` filters by branch name only, so a pull request from a fork with the same branch name shows up with `isCrossRepository` true and says nothing about this repository's branch. A `gh pr list` that fails is reported as unverified, not read as "no pull request". Report all of it as it is; the stop stays in every case, and a person decides whether to delete, merge or keep the branch. The switch follows only when the `rev-parse` line exits 1 and the `ls-remote` line exits 2.

`--no-overwrite-ignore` because the switch changes the tree and step 1's clean check does not see ignored files: git would otherwise replace an ignored file where `refs/remotes/origin/<default>` tracks something, and a later switch back would delete it. When git refuses, it names the paths and creates no branch: stop and report those paths, a person decides whether the local file may move.

Step 1 checked the tree that was checked out before the switch, so run the check again on the tree the migration installs on (no install has happened yet):

```bash
<skill directory>/scripts/check-install-config.py "$PWD"
```

If it prints any line or exits non-zero, switch back (`git switch <recorded branch>`, or `git switch --detach <recorded commit>`), delete the empty branch with `git branch -D chore/nx-migrate-<target>` (it holds no commits of this run), and handle the lines as step 1 says.

Then install what the new tree declares, with a plain `npm ci` (no flags; a failing install is the repository's own state: stop and report the output). Step 3's `npx nx@<target> migrate <target>` chooses its migrations by comparing against the Nx and plugin versions in `node_modules`, which still hold the tree checked out before the switch. Record the installed version again with the command from step 1: this is the "from" version, and it replaces the one step 1 recorded. With a target version, run `check-target.js` again with this "from" version: the one from step 1 was read on the tree checked out before the switch. On a non-zero exit or any `ORDER` other than `newer`, switch back and delete the empty branch as for the check above (`npm ci` changed only `node_modules`), then report the output and state that `node_modules` now holds the install of the default branch, so the recorded branch needs its own `npm ci` before it is used again.

### 3. Migrate

```bash
npx nx@<target> migrate <target> --interactive=false 2>&1
```

That is `npx nx@latest migrate latest --interactive=false 2>&1` without a target version and `npx nx@<version> migrate <version> --interactive=false 2>&1` with one.

The flag is there because, on a major migration outside CI, Nx offers to connect the workspace to Nx Cloud: the prompt defaults to "Yes" and waits for an answer when a TTY is attached, and Nx Cloud is not used with these repositories. The flag also leaves the `--include` and multi-major choices at the defaults a run without a TTY gets (`all`, direct).

If it fails a **provenance or supply-chain check**, read `supply-chain.md` and follow it before anything else. If it fails mid-run otherwise, `git diff package.json` shows what was partially updated.

### 4. Install

`npm install`. On peer conflicts, fix the incompatible ranges in `package.json` (pin to a version compatible with both sides) and reinstall.

**Lockfile-induced conflict.** When `npm install` still reports ERESOLVE although the ranges in the root and workspace `package.json` files admit a common version (the report's "Found" side is a version recorded in `package-lock.json`; no range in the root or a workspace `package.json` requires it, and the ranges that do require it come only from packages that are themselves still at their locked, pre-migration versions, such as an exact pin of a sibling at the old version), the lockfile is the cause. The observed case: the root bump moved a family of packages that pin each other exactly (`angular-eslint` and the `@angular-eslint/*` packages, 22.5.0 to 22.6.0), and the locked 22.5.0 of one member conflicted with the migrated 22.6.0 of another. Installing the family at exact versions, `npm update`, `npm install --package-lock-only`, uninstalling and reinstalling, and deleting `node_modules` alone did not help; do not spend time on them. Regenerate the lockfile, once: `rm -rf node_modules package-lock.json` in the working directory (the one holding `nx.json`), then a plain `npm install` without any flag. If there is no `package-lock.json` in the working directory, regenerate nothing: stop and report, because the lockfile lies elsewhere and another directory's lockfile is not deleted. The fresh install also refreshes every other dependency within its range, which the validation of steps 8 and 9 covers. Record the conflict as the requirement in the code, not as npm's report: which package at which version requires which peer at which version, and the version the start commit's lockfile holds for it (`git show <start commit>:./package-lock.json`). The churn figure is not taken here: it is `git diff --shortstat <start commit> HEAD -- package-lock.json`, taken after the step 11 commit (and again after any later commit that changes the lockfile), because a figure taken earlier does not match the lockfile of the PR once the Nx migrations, step 6 and the bump of step 10 have changed it; it is named with its range. Where it is named (the commit and the PR body name the regeneration and the requirement; the churn figure with its range goes into the PR body and the report only, because it is taken after the step 11 commit): in a classic run without commits, in the step 11 commit, the PR body and the report. In an orchestrated run (step 5) that creates commits, or a classic run with commits enabled (`migrate.createCommits: true` in `nx.json` or `--create-commits`), in the PR body (the "Lockfile regenerated" line) and the report only, because Nx's checkpoint commit already holds the regenerated lockfile and the migrated `package.json`, and the step 11 commit holds only what came after the run; in an orchestrated run without commits (`migrate.createCommits: false`) as in a classic run without commits. A regeneration that happens in step 6 is the exception: it is named in the step 11 commit as well.

A `legacy-peer-deps` or `force` setting or an override that is already present is caught by step 1; this rule covers what the migration itself would add.

**Never `--force`, `--legacy-peer-deps`, `legacy-peer-deps=true`, or `overrides`/`resolutions`** — npm's own error message suggests the first two. None of them resolves the conflict: the flags and the `.npmrc` setting make npm install past the peer ranges instead of honouring them, and an override forces a version the dependent package never declared support for. Either way the install goes green on a combination no package declared compatible, and the lockfile records it. If no released version satisfies both sides, stop and report the conflicting packages and ranges; the migration waits for the upstream release. The same holds for a conflict that the fresh install of the lockfile regeneration above still reports: it is a real one; stop and report it, and say that a regeneration was attempted. A failing fresh install writes no lockfile, so the stopped tree has `package-lock.json` deleted and no `node_modules`; the report says so. The committed lockfile is still in the start commit (`git show <start commit>:./package-lock.json`), but it does not match the migrated `package.json`, so the tree is not installable until the upstream release or a changed range; the report says that too.

### 5. Run migrations

Before the check of untracked entries below, and for the same reason, confirm that the repository ignores what Nx writes on every run: `git check-ignore .nx/cache/probe .nx/workspace-data/probe`, run in the directory that holds `nx.json`, prints the probe paths that an ignore rule matches. Stop and report, before the migrations run, if one of the two is missing from the output, naming the missing entries (`.nx/cache`, `.nx/workspace-data`). The reason: Nx's orchestrated run commits with `git add -A` and unstages nothing but `.nx/migrate-runs` (and `migrations.json` and `tools/ai-migrations` while they are uncommitted), so an unignored `.nx/workspace-data` or `.nx/cache` (database files, `daemon.log` with absolute paths of this machine) would be committed, pushed and merged. `.nx/migrate-runs` is not checked here: Nx adds that entry itself or refuses to start an orchestrated run (`orchestrated-run.md`), while it checks neither of the other two. The entries are the ones the Nx documentation names, and a person adds them to the repository's `.gitignore`: do not edit it here (step 11). A blanket `.nx` entry satisfies the check, but the Nx documentation recommends the specific ones, because `.nx/version-plans/` has to be tracked for `nx release`. The probe paths need not exist; a trailing-slash entry such as `.nx/cache/` matches them too. The check runs before it is known whether Nx will orchestrate, so it also stops a classic run (Nx 23.x, or under `CI`), which commits with `git add -A` too when commits are enabled (`migrate.createCommits: true` in `nx.json` or `--create-commits`) and otherwise would have listed the untracked directory in step 11: that is accepted because the check is made once, before anything can be committed, and the missing entries are a one-line fix in the repository.

If `migrations.json` exists, first list the untracked entries: `git -c core.quotePath=false status --porcelain --untracked-files=all`. Stop and report, before the migrations run, if a `??` entry is anything other than `migrations.json` or an entry under `tools/ai-migrations/` (relative to the workspace prefix, as in step 11). The reason: when Nx starts an orchestrated run (below) it commits with `git add -A`, which would commit such an entry, while step 11 deliberately leaves such entries out. The check runs before it is known whether Nx will orchestrate, so it also stops a classic run (Nx 23.x, or under `CI`), which, without commits, would have listed such an entry in step 11 and, with commits enabled, would commit it too: that is accepted because the check is made once, before anything can be committed. Nothing else is exempt: an untracked entry under `.nx/` or at the root (`package-lock.json`, `nx.json`, `tsconfig*.json`) stops the run too, because Nx would commit it, and the check does not decide which `.nx/` entries belong in a commit. The check only guarantees that no such entry exists before the migrations run; entries created later (by the migrations, noted above, or in steps 6 to 10) are handled in step 11 (staged or listed there; untracked `.nx/` entries are never staged).

Then `npx nx migrate --run-migrations 2>&1`. Fix each failing migration's underlying cause (usually a config format change) and re-run. Note every file the migrations create (the migration output names them): step 11 stages them, except untracked entries under `.nx/`. When Nx commits (an orchestrated run that creates commits, or a classic run with commits enabled) they are already in Nx's per-migration commits, and step 11 stages only what is still uncommitted.

**Orchestrated run.** Nx 24 starts an orchestrated run by itself when the command runs inside an agent, outside CI, without `--no-agentic`; Nx 23.x does so only with `NX_MIGRATE_ORCHESTRATOR=true`. The sign is an `<nx_migrate_runbook run-id="…">` block in the output. Then read `orchestrated-run.md` in the directory of this skill and follow it instead of the classic text of this step and of the AI-prompt paragraph below: Nx drives the run and makes its own commits. Do not pass `--no-agentic` or `--no-create-commits` and do not set `CI`. If `orchestrated-run.md` cannot be read, stop and report that. Without the block (Nx 23.x by default, a run under `CI`) the text below applies unchanged.

**AI-prompt migrations** (Nx 23.1+, "N prompt migrations deferred", written to `tools/ai-migrations/`): apply each in the listed order, honouring its stated preconditions. A no-op is often the correct outcome — e.g. `migrate-ban-types-rule` changes nothing when `@typescript-eslint/ban-types` appears only inside `migrations.json`. Do not invent work. If a prompt names a target the workspace lacks (e.g. `typecheck`), say so and rely on step 8. Note the files an applied prompt creates as well; the prompt files in `tools/ai-migrations/` are not workspace content and are not noted.

When cleaning up, `tools/ai-migrations/` may hold *tracked* files from earlier runs: list them with `git -c core.quotePath=false status --porcelain --untracked-files=no -- ':(top,literal)<prefix>tools/ai-migrations/'` (`<prefix>` from `git rev-parse --show-prefix`, as in step 11) and restore every unexpected `D` entry that you did not create with `git checkout -- ':(top,literal)<entry>'`, one argument per entry, the entry as the listing printed it without the status columns. An entry whose path contains `'` or starts with `"` (C-quoted) is not put into the command, unquoted or escaped by hand: report it as git printed it and stop. The reasons are those of step 11: porcelain paths are relative to the git root (`top`), and without `literal` a name such as `a*` or `b[1]` would also restore other files.

### 6. Sync sub-package dependencies

The sub-packages are the directories that `<skill directory>/scripts/project-packages.sh` prints (run in the workspace root): every Nx project other than the workspace root whose directory holds a regular `package.json`, nested ones (`libs/<group>/<name>`) and ones outside `libs/` and `apps/` (`packages/*`) included. If it exits 1 (Nx cannot compute the project graph, or a command failed), stop and report its message: nothing is synced from a partial graph. For the `package.json` of each printed directory, align versions bumped by the migration with the root:

| Sub-package | Root |
|---|---|
| `peerDependencies` | `dependencies` |
| `devDependencies` | `devDependencies` |
| `dependencies` | `dependencies` |

Then `npm install` again. An ERESOLVE there is handled as in step 4; a lockfile that was already regenerated in this run is not regenerated again.

### 7. Remove migrations.json

```bash
git ls-files --error-unmatch migrations.json 2>/dev/null && echo TRACKED || echo untracked
rm -f migrations.json
```

If it was **tracked** (leftover from an unfinished run), call the deletion out explicitly in the commit message and PR body.

### 8. Validate: lint → test → build

This step runs once the migrations are done (after an orchestrated run: reported `complete`); Nx's own final validation pass does not replace it.

Before the first of the three runs, once, in the directory that holds `nx.json`: `npx nx reset --only-cache`. A non-zero exit stops the run and is reported; do not fall back to a plain `nx reset` (it also stops the daemon and clears workspace data) or to `--skip-nx-cache`. The reason: a cache entry written before this step (before the migration, by Nx's final validation pass of an orchestrated run, or by another checkout of the same workspace, because Nx can keep one cache directory per user for all of them) replays the result of a different run, so a full or partial cache hit validates nothing. After the reset, every entry the local cache replays was written by this step, so the runs, and the reruns after a fix, use the local cache. `--skip-nx-cache` is not used because a run with it also writes no cache entries, so a later cached rerun could again replay only entries from before this step. The reset clears the local cache only; the remote cache is not touched, and a local miss falls through to a configured remote cache (Nx Cloud or a remote cache plugin; none of these repositories is expected to have one, but check `nx.json` and the environment). When one is configured, add `--skip-remote-cache` to each of the three commands below, so that no entry written before this step is replayed from it.

Use the repo's CLAUDE.md commands, but first confirm they exist — `npx nx show projects` and the `scripts` in `package.json`. A command failing on a missing target is neither a failure nor a pass: run the existing equivalent and note the discrepancy in the PR body. Default:

```bash
npx nx run-many -t lint 2>&1
npx nx run-many -t test 2>&1
npx nx run-many -t build 2>&1
```

Fix root causes (renamed APIs, config options, removed features); no `@ts-ignore` or similar unless unavoidable. Note every file you create while fixing (step 11 stages them, except untracked entries under `.nx/`). Done when the last run of each of the three exits 0.

### 9. E2E (unless `--skip-e2e`)

`npm run e2e`, fixing failures the same way, and noting every file you create.

### 10. Bump the version

Whether to bump depends only on whether there is a version for CI to read — never on whether the repo "looks like" it publishes anything:

```bash
jq -r '.version // empty' package.json    # non-empty → bump it as described below (the order there matters)
cat VERSION 2>/dev/null                   # only if package.json has none: bump the patch number in the file
```

`npm version` runs the root package's `preversion`, `version` and `postversion` scripts, and it is run without `--ignore-scripts`: the repository's own scripts belong to its version bump. Before the root bump (and before `bump-subpackages.sh`, whose `npm install --ignore-scripts` runs no package scripts), read those three scripts and record the state of the tree: the status in a file in a scratch directory, and a snapshot of the tracked content that is printed and kept (no file). Create the scratch directory so that a failure stops you: run `mktemp -d` as its own command (`mktemp -d -p <scratch directory>` when one was given); it prints the absolute path of the new directory, and a non-zero exit or an empty output ends the step. No shell variable holds the path, so every later command uses the printed absolute path literally (`<printed path>` in the block below is that path, not the scratch directory that was given); a file written into the checkout would count as script output below and be committed in step 11. Remove every directory this step created at the end of the run, as the last local action before the report, on every stop from here on as well: `rm -rf <printed path>` as its own command, with the literal absolute path, without a variable, a glob or a trailing slash, never a directory you were given, the system temp directory or the checkout. A removal that is denied or fails is not retried in another form; report the path and whether it holds links that point out of it. Run by `nx-migrator`, the agent does this at the end of its own run, because a branch update can repeat this step. The status shows new untracked entries; the snapshot of the tracked content, which is kept in the session, shows edits to files that were already modified (the sub-package manifests of step 6, for example), which a status line does not:

```bash
jq -c '.scripts // {} | {preversion, version, postversion} | with_entries(select(.value != null))' package.json   # prints {} when none is set
git status --porcelain --untracked-files=normal > <printed path>/status-before-bump.txt
git stash create
```

`git stash create` prints the sha of a commit holding the tracked content, or nothing on a clean tree (then the snapshot is `HEAD`); it stores nothing in the stash list and leaves the tree alone. Keep what it printed, and run it as the bare command, without a trailing comment (an exact permission rule such as `Bash(git stash create)` does not match text after the command).

Run `npm version patch --no-git-tag-version`, then sync the lockfile with `npm install --package-lock-only --ignore-scripts` (no lifecycle script runs in it and no package is installed or removed; npm only rewrites `package-lock.json` and its hidden copy `node_modules/.package-lock.json`, and `bump-subpackages.sh` resyncs `node_modules` when sub-packages are bumped), and take the same two snapshots again (`git stash create` printed and kept, `HEAD` when it prints nothing) after both, since no script runs in the sync. Then `git diff --name-status <sha before> <sha after>` lists every tracked file the bump changed: `package.json` and `package-lock.json` are the bump itself, every other file listed is output of the version scripts that are set. The difference of the two status files shows new untracked entries. With `--untracked-files=normal` a new untracked directory is one `?? <dir>/` entry, not one per file; it is allowed as a whole when a named script ran, and it is named as `git status` printed it. Every new untracked entry, a file or a `?? <dir>/` entry (checked before that directory is listed) as well as each entry of the directory listing below, whose path (the part after the `?? ` prefix) contains `'` or starts with `"` (C-quoted) is reported as git printed it, and the run stops here, before step 11, without listing that directory. It is not unquoted or escaped by hand: inside single quotes `'` ends the quoting, and the C-quoted text is not the path, so a transformation that goes wrong acts on another path. Only for a `?? <dir>/` entry that passed this check, list the files inside with `git status --porcelain --untracked-files=all -- '<dir>/'` and check each of those entries the same way. The comparison cannot see two things: a script's edit of an untracked file that already existed before the bump, and a file a script adds inside an untracked directory that already existed before the bump (its `?? <dir>/` line does not change); only entries a named script can have produced are counted. Note the scripts that ran and the files and entries they changed, or "none set".

CI derives the image tag, the git tag and the release from that value and does not fail when it already exists: the image is published as `latest` only, the tag and the release are skipped with a warning, and every job stays green. A missing bump is therefore silent — nothing points at it until someone looks for the version that was never published. If neither source holds a version there is nothing to bump — say so in the PR body instead of adding a version field.

Sub-packages are bumped the same way. Every package that `project-packages.sh` lists (step 6) and that already exists on the base commit, has a `version` and anything changed in its directory (so changes from steps 5, 6 and 8 all count) gets a patch bump. A package the run created is left alone, since it has no earlier version to move on from:

```bash
<skill directory>/scripts/bump-subpackages.sh --base <start commit>    # run in the workspace root, before the commit in step 11
```

`--base` is the start commit of step 2: "changed" is measured against it, so that what Nx committed (an orchestrated run, or a classic run with commits enabled; step 5) counts as well. The script reads `HEAD` as the base when `--base` is left out, which is right only while nothing is committed before step 11.

It prints one line per bumped package (directory, old version, new version) on stdout, runs one `npm install --ignore-scripts` after all bumps, and reports everything else on stderr or by its exit status:

- **Bumped:** a package that is in the base (the start commit; `HEAD` without `--base`) with a non-empty string `version` and has changes in its directory: a tracked difference from the base (staged or not) or an untracked file that is not git-ignored. Build or test output that is not ignored therefore also counts, which at worst gives a harmless bump. Versions follow `npm version patch` (`2.0.0-rc.1` becomes `2.0.0`, `1.0.0+build` becomes `1.0.1`), as for the root bump. No package scripts run (`--ignore-scripts`), so a library's `preversion`/`postversion` cannot act during the migration.
- **Already bumped** (the version differs from the base): not bumped again, but printed again and the lockfile is synced again, so running it twice, or rerunning after a failed `npm install`, is safe. It counts as a bump only if the version ranks above the base's by semantic-version precedence; a lower or equal one, or one that is not valid semver, stops the script (a hand-edited downgrade is not reported as a bump). The script checks every package before it bumps the first one, so an invalid manifest stops it with nothing bumped; if `npm version` itself fails in the middle (not for an invalid version, which pass 1 stops on), the message names the packages bumped so far and says the lockfile is not synced. Fix the cause and rerun the script: it picks up where it stopped.
- **Skipped with a `# note:` line:** a symlinked package directory; a directory name with a tab or newline; a package that is not in the base (new or renamed in this run; a git-ignored package directory has its own note); a package without a `version` in the base whose directory has changes (none is added); a directory with changes but no regular `package.json` (deleted, a directory, a symlink); a directory directly under `libs/` or `apps/` with a regular `package.json` that is not an Nx project and has changes (not bumped); no project with a `package.json` in the Nx graph at all. A change below the root of a nested Nx project (with or without its own `package.json`) counts for that project only, not for the package around it.
- **Skipped silently**, because nothing is hidden: an unchanged package, with or without a `version`; an unchanged project or directory without a `package.json`; a package directory that was deleted. The one silent skip that can hide a change: a `package.json` that is not the manifest of an Nx project and does not sit directly under `libs/` or `apps/` (for example `packages/x` where Nx does not infer a project from it); it is outside the scan and gets no note.
- **Exit 1 with a message** (stop and report): a missing `git`, `jq`, `npm` or `node`; `HEAD` unresolvable, or a `--base` that names no commit, or an argument other than `--base <rev>`; no `nx.json` (the script must run in the Nx workspace root, not inside a package), or an empty, whitespace-only or non-file one; a root `package.json` that is not one valid JSON object (its own `version` is not checked: the script never bumps the root), or whose `workspaces` field, if present, is not an array of strings or an object with a `packages` array of strings (`null`, a string, a boolean and an object without `packages` are rejected; a missing field or `[]` is accepted on purpose, because publishable libraries need not be npm workspaces); Nx unable to compute the project graph (`project-packages.sh` exits 1: a failing Nx command, output that is not the expected JSON, an absolute root or one with a `..` segment; nothing is bumped); an empty, multi-document, non-object or invalid manifest in the base or in the working tree; a `version` that is not a non-empty string or contains a control character, or that is not valid semver in a package about to be bumped (`npm`'s loose spellings `v1.0.0`, `=1.0.0` and surrounding whitespace are accepted; a version at the base that is not semver stops the script with nothing bumped, and this run cannot fix the base: report it for the owner); a version removed in this run; `npm version` failing or not changing the version; a failing `npm install`; a dependency spec in the root manifest or in a workspace manifest (workspaces as npm maps them: explicit entries, `libs/**`, other globs, `!` exclusions) on a package about to be bumped that its current version satisfies and its bumped version does not (`"1.0.0"`, `"=1.0.0"`, `^0.0.1`, `<=0.0.1`, `"1.0.0"` against `1.0.0+build`, an alias of the package onto itself such as `npm:<name>@1.0.0`; decided by npm's own `semver`, so `~0.0.1`, `>=0.0.1` and `*` pass), which no longer resolves to the workspace package once it has moved (npm looks the spec up in the registry: a 404 if it was never published); the npm modules for that check (`semver`, `npm-package-arg`, `@npmcli/map-workspaces`, found from the `npm` on `PATH`, also through a version manager's shim) not loadable, or the workspaces not mappable (a duplicate workspace name, for example). A package outside the mapped workspaces or without a `name` gets a note, and its pins are not checked. The script lists each pin and this run bumps nothing: report it, do not edit the pin yourself, and let the owner decide between a range and the new version.

`npm version` rewrites the whole `package.json`, for the root bump as for the sub-packages. Observed with npm 12.2.0 on an indented manifest: arrays expanded to one element per line, `\uXXXX` escapes written as the literal characters, a final newline added. The diff of a bumped manifest can therefore show more than the version line; say so in the PR body, so a reviewer does not take it for an unrelated change.

"Changed" is measured against the start commit because step 1 requires a clean tree and only the commits Nx made in step 5 lie between it and the working tree: those of an orchestrated run that creates commits, and those of a classic run with commits enabled (`migrate.createCommits: true` in `nx.json` or `--create-commits`: a checkpoint commit before the first migration, then one per migration, made with `git add -A` and unstaging only `.nx/migrate-runs` and, while uncommitted, `migrations.json` and `tools/ai-migrations`). A classic run without commits has none. In both cases the bump measures against the start commit, so Nx's commits count. The reason is the one above, applied to each library: a publish keyed on the library's own version skips an unchanged version without failing, so the rule is "has a version and changed", never "looks published". A sub-package without a `version` gets none added. Put the printed lines and the notes in the PR body. A `# note:` line is informational and needs no action in this run: nothing is bumped, no `version` is added and no manifest or pin is edited by hand because of it (for example a directory with changes but no regular `package.json`, or a package outside the mapped workspaces). The note goes into the PR body as it stands. After a bump, re-run validation.

**After a branch update.** This applies only when `nx-migrator` merged the default branch into the PR branch (`nx-migrator.md`, Merging); a run of this skill alone never gets here. `<merged base>` is `git merge-base HEAD refs/remotes/origin/<default>`, read after `git fetch origin`. The root: compare the value on `HEAD` (`jq -r '.version // empty' package.json`, or `VERSION`) with the same read of `git show <merged base>:./<path>` (`./` so that a workspace below the git root reads its own file). Equal: bump by the procedure above (read the three scripts, take both status and `git stash create` snapshots, `npm version patch --no-git-tag-version`, the lockfile sync, note the scripts that ran and what they changed). Above: nothing to do. Below, unreadable or not valid semver: stop and report the file and both values. Then run `bump-subpackages.sh --base <merged base>`: it then measures what the PR adds on top of the base, so a package whose version equals the base's is bumped again only when its directory still differs from the merged base (a package that both sides bumped to the same value and that still holds this PR's changes), and one that only this branch bumped is "already bumped". The PR body lines of step 12 that name a diff, a log or a range from `<start commit>` are taken again with `<merged base>` in its place, and the lines "Bumped patch versions of changed sub-packages" and "Root version scripts run by the bump" are replaced by the re-bump's output, measured against `<merged base>`, with the version scripts that ran in the re-bump. The commit, validation, push and review of this case are described in `nx-migrator.md`, not in steps 11 and 12.

### 11. Commit

After an orchestrated run that created commits, or a classic run with commits enabled, Nx's commits are already on the branch (with `migrate.createCommits: false`, or a classic run without `createCommits`, there are none; `git log --format='%h %s' <start commit>..HEAD` lists them, and is empty otherwise); this commit holds only what came after the run (steps 6 to 10) and, in a classic run with commits enabled, also the AI-prompt migrations applied in step 5, which Nx does not commit there (an orchestrated run commits them itself). Run the commands below, and if `git diff --cached --quiet` then exits 0 (nothing staged), make no commit.

```bash
git add -u
git -c core.quotePath=false status --porcelain --untracked-files=all   # every ?? entry, file by file
git add -- ':(top,literal)<entry>' …   # the ?? entries noted in steps 5, 8, 9 and 10 (migration output, your own fixes, version-script output; none of them under `.nx/`) and the ?? entries of the root `package.json`, `package-lock.json`, `nx.json` and root-level `tsconfig*.json`, one argument per entry; `git add -u` adds tracked files only
git -c core.quotePath=false status --porcelain --untracked-files=normal -- ':(top,literal)<prefix>.nx/'   # untracked .nx/ entries, one line per directory, for the PR body (<prefix> from git rev-parse --show-prefix, empty at the git root)
```

Step 1 required a clean tree, but its check does not see ignored files, so a file that only the branch you started from ignores can show up as `??` after the switch in step 2. A `??` entry is therefore not necessarily from this run, and not every one is workspace content: lint, test, build, e2e or install output that the repository does not ignore shows up too. Stage only the entries noted in steps 5, 8, 9 and 10 (except those under `.nx/`) and the `??` entries of the paths `package.json`, `package-lock.json`, `nx.json` (all at the root) and the root-level `tsconfig*.json` files (no `/` in the path), all relative to the Nx workspace root: when the workspace is a subdirectory of the git root, `git rev-parse --show-prefix` prints its prefix, and the status entries carry that prefix. Only entries that start with the prefix are candidates, and the part after it is matched against these paths; an entry without the prefix lies outside the workspace (a file of the git root) and is treated like any other unattributed `??` entry. Those paths are not passed to `git add` by name: a `git add` with a fixed list aborts as a whole, staging nothing, when one path does not exist, and an unmatched `tsconfig*.json` glob reaches git literally and fails the same way. Tracked changes to them, deletions included, are staged by `git add -u`, and their untracked files come from the status listing, which can only name paths that exist. Do not use `git add -A`, and do not edit `.gitignore`. Untracked entries under `.nx/` are never staged: Nx writes its cache and workspace data there during the run's own lint, test and build (`orchestrated-run.md` already treats every `.nx/` entry as not migration content), and tracked files under `.nx/` are staged by `git add -u` anyway. List them in the PR body under "Untracked files not committed" as the `--untracked-files=normal` listing above prints them (one line per directory, for example `?? .nx/cache/`, because `--untracked-files=all` would print every cache file), and add the note that the repository does not ignore that directory. List every other `??` entry that is output of a command you ran in this run in the PR body under "Untracked files not committed" (step 12), as git printed it, instead of dropping it silently; an entry you cannot attribute to a command of this run (a local file such as `.env.local`) stays out of the PR body and goes into your report. Each staged entry is a `:(top,literal)` argument because git reads the arguments as pathspecs: without `literal` a `*`, `?` or `[` in a name would also stage other untracked files, and `top` is needed because `git status --porcelain` prints paths relative to the git root while pathspecs are resolved from the current directory, so the entry as printed fails with exit 128 when the Nx workspace is a subdirectory of the git root. A staged entry (one noted in steps 5, 8, 9 or 10, or one of the paths above) whose status line contains `'` or starts with `"` (C-quoted, which git also does for a name with a space) is reported as git printed it and stops the run before the commit: the path cannot be put inside `':(top,literal)…'` safely and is not unquoted or escaped by hand. Entries of step 10 have passed that check already.

Done when `git status --porcelain --untracked-files=all` shows no `??` entry except those listed in the PR body (an entry under a `.nx/` directory listed there counts as listed) or named in your report.

```
chore(deps): migrate nx to vX.Y.Z

- Run nx migrate <target> (a run without Nx commits: classic without `createCommits`, or orchestrated with `migrate.createCommits: false`; otherwise Nx's checkpoint commit holds it)
- Apply generated migrations (a run without Nx commits; otherwise Nx committed the generated ones itself; AI-prompt migrations applied in step 5 are named here in a classic run with commits)
- Resolve peer dependency conflicts (if any; a run without Nx commits, for the same reason)
- Regenerate package-lock.json (lockfile-induced peer conflict, if any; in a run with Nx commits only when it happened in step 6, since Nx's checkpoint commit holds a step 4 regeneration)
- Sync sub-package dependency versions (if any)
- Bump patch versions of changed sub-packages (if any)
- Fix lint/test/build issues (list specific fixes if any)
```

In a run with Nx commits (orchestrated, or classic with commits enabled) the commit text therefore does not name a step 4 lockfile regeneration; the PR body ("Lockfile regenerated") carries it. In a run without Nx commits (orchestrated with `migrate.createCommits: false`, or classic without `createCommits`) this commit holds the regeneration and names it.

### 12. Push and open PR

```bash
git push -u origin chore/nx-migrate-<target>
gh pr create --base <default> --title "chore(deps): migrate nx to <target>" --body "$(cat <<'EOF'
## Summary

- Migrated Nx workspace to vX.Y.Z (the target version, when one was given; then also the newest stable release from the `LATEST` line of `check-target.js`, when it is newer)
- Migrations: <the migrations that changed files, by name, with their Nx commit when there is one (`git log --format='%h %s' <start commit>..HEAD`); the ones that changed nothing, by name; each AI-prompt migration by name with what it changed or, for a no-op, why in terms of the code>. No counts and no outcomes taken from the run's output; a migration that Nx's own commits do not show as applied is not described by its outcome, which goes to the report (in an interactive run, tell the user)
- Lockfile regenerated: <no, or the requirement as in step 4 (package and version, required peer and version, the version the start commit's lockfile holds), that the regeneration re-resolved every dependency within its range, and the `git diff --shortstat <start commit> HEAD -- package-lock.json` output with its range `<start sha>..<head sha>` (short SHAs), taken at the head>
- Dependency changes outside nx and @nx/*: <per package and manifest path: the old spec and the new spec ("added" or "removed" in place of the missing one), and the source: the package updates of `nx migrate <target>`, a migration of step 5 (named as in the Migrations line, with its Nx commit when there is one), the peer-conflict fix of step 4 with its requirement (package and version, required peer and range), the sub-package sync of step 6, or a fix of steps 8 and 9 with its requirement in the code; taken from `git diff <start commit> HEAD -- ':(glob)**/package.json'` at the head; or none>
- Bumped patch versions of changed sub-packages: <list, or none>
- Root version scripts run by the bump: <names and the files and entries they changed, or none set>
- Untracked files not committed: <paths, or none; untracked `.nx/` directories one line each, with the note that the repository does not ignore them>
- All lint, test, and build checks pass

## Test plan

- [ ] `npm run lint` passes
- [ ] `npm run test` passes
- [ ] `npm run build` passes
- [ ] `npm run e2e` passes
EOF
)"
```

The PR is always opened against the default branch, never on the branch of another PR (no stacked PRs). Reason: the merge deletes the head branch, and an open PR based on it would be closed or retargeted without anybody deciding it.

Every statement in the body is one the reviewer can derive again from the base, the head or the published packages: `pr-review` verifies the description first-hand and makes any other figure a finding. Results of local runs are stated as the commands that pass on the head, without counts, messages or excerpts and without earlier runs. The dependency changes outside `nx` and `@nx/*` are listed one by one from `git diff <start commit> HEAD -- ':(glob)**/package.json'` (every `package.json` in the diff), taken at the head, never as a summary such as "updated dependencies"; a package that the diff changes and the line does not name is a finding. The step outcomes, whether a prompt left work after its generator had run, npm's own output and the run id go to the report, not into the body.

Done when the PR is open and lint, test, build (and e2e unless skipped) pass locally.
