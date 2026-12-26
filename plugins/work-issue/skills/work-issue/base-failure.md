## A failure that also happens on the default branch

The change is finished, but validation stays red for a reason that is not the change's. Nothing is committed or pushed: the change is saved outside the checkout, the failure gets an issue of its own, and the worked issue is marked as blocked by it. A later run applies the saved change (step 5 of `SKILL.md`), validates it and goes on as usual. Without this, the clean-up's `abandoned.diff` in a temporary directory would be all that is left of the change, and no run reads that file.

**Conditions.** All of them have to hold; otherwise this is an ordinary stop: with the clean-up of `stopping.md` while nothing is committed, and, for a run that has committed, resume mode and finish mode, as their own rules say:

- no commit of this run exists yet: step 8 has not committed. A validation that fails later, after a review fix or a branch update, stops as the rules for an open pull request say (stop marker, no clean-up of `stopping.md`): the change is already committed, and the order below would save only what came after it, with the version bump reverted
- every remaining failure is shown to be the same on the untouched default branch, in the separate working tree of step 7: the same command, and the same failing tests or the same error
- every other validation command passed or is recorded as not runnable. Each one was run: a chain such as `a && b` stops at its first failure, so the commands after it are run on their own before they count
- not resume mode and not finish mode: their change is already on the remote, so there is nothing to save, and they stop as their files say
- the worked issue is not itself the one for this failure (its body starts with the marker below, or the plan's goal is to fix the failing test or command): then the change is not finished

**Order.**

1. **Stage the change without the version bump.** First step 7's restore and removal of validation output, then step 8 (a) and (b) without a commit: stage the files the change touched on purpose and every file of the bump's list, then take the bump out of the index with `git apply --cached -R <temporary directory>/bump.patch`. With an empty bump list there is no (b). The bump stays out because the fix of the default branch may bump the same version, and a saved diff that holds the bump then no longer applies.
2. **Save it**, with the id of the `PLAN … current` line:

   ```bash
   <skill directory>/scripts/saved-change.py save '<owner/repo>#<n>' --plan <plan comment id>
   ```

   It prints `SAVED <path>` and the files it holds. Call it by its full path.
3. **Clean up** as `stopping.md` says, without `abandoned.diff` when the save succeeded. When (b) or the save failed, write `abandoned.diff` as that file says, carry on with 4 and say in the report that a later run redoes the change from the plan.
4. **The issue for the failure.** First look for one, among the open issues of `ACCOUNT` only, so that no text of strangers is read:

   ```bash
   gh issue list -R <owner/repo> --author <ACCOUNT> --state open --limit 1000 --json number,title,body --jq '.[] | select(.body | startswith("<!-- work-issue:base-failure -->"))'
   ```

   One that names every remaining failing command and test is used. Otherwise create one issue for all remaining failures, not one per failing command: with two issues, the fix of each would fail on the other's failure, and the two would block each other. Write the body with the file tools into the temporary directory: the first line `<!-- work-issue:base-failure -->`, a blank line, the origin line `*[work-issue] issue for a failure of the default branch, written by the work-issue skill*`, a blank line, then the failing commands, the failing tests with `file:line` (or the error where no test fails), that they fail on the untouched default branch at which commit, and the cause only when you saw it in the code. No log output, no local paths, no links, no label (a person decides whether it gets `auto-work`), and no mention of the worked issue: the relation of 6 shows it.

   ```bash
   gh issue create -R <owner/repo> --title '<what fails on the default branch>' --body-file <temporary directory>/base-failure-issue.md
   ```

   The title is single-quoted and contains no `'`: it names commands and tests, and inside double quotes the shell would run a backtick or `$(...)` in such a name.

5. **Before an existing issue is used**, read its blockers: `gh issue view <m> -R <owner/repo> --json blockedBy`. When it is blocked by the worked issue, add no relation: report that the two wait for each other and that a person decides.
6. **Mark the worked issue**, as its own command:

   ```bash
   gh issue edit <n> -R <owner/repo> --add-blocked-by <m>
   ```

   A failure is reported and not worked around. The next run finds the issue of 4 again instead of opening a second one.
7. **With a user present**, show the issue text and ask before 4 and 6 write anything. Unsupervised, both are done without asking.
8. **Report** the failing commands and tests, the path of the saved change (in the report only, never on GitHub), the issue and the relation, and, when the relation was added (or was there), that a later run works this issue again once that issue is closed as completed; without it, that no relation holds this issue back: the next run takes it again, until the run marker of an orchestrated run holds it (from the third run in a row without a write on the same plan).
