#!/usr/bin/env python3
"""Keep the finished change of an issue outside the checkout and apply it again in a later run.

`work-issue` saves a change that it may not commit because validation fails on the default branch as well
(base-failure.md), and applies it in step 5 of a later run.

usage: saved-change.py save  <owner/repo#n> --plan <plan comment id>
       saved-change.py apply <owner/repo#n> --plan <plan comment id>
       saved-change.py drop  <owner/repo#n>

save and apply run in the checkout (any directory of it). The file is
`<state directory>/work-issue/saved-changes/<owner>/<repo>/<n>.patch`, owner and repo in lower case. The state
directory is $XDG_STATE_HOME when that is absolute, else ~/.local/state. The directories from `work-issue` down
have mode 0700, the file 0600. It starts with the lines `work-issue-saved-change`, `plan <id>` and `base <sha>`,
then the diff (`git apply` ignores text before the first `diff --git`).

  save   writes the staged diff against HEAD and replaces an older file. An empty staged diff is an error.
  apply  applies the saved diff to the working tree only (no index, no 3-way merge, no rejects): completely or not
         at all. git can fail while it writes, after it has rewritten some files; the files the diff names are then
         put back as they were. A changed submodule pointer is not applied: git answers success and the submodule
         does not move. The file is kept.
  drop   deletes the file.

Output, one line per fact:
  SAVED <path>                  the file, followed by one FILE line per changed file
  APPLIED <path>                the file, followed by one FILE line per changed file
  FILE <path>                   relative to the top of the checkout, as git prints it with core.quotePath=false (a
                                path with `"`, `\\` or a control character is C-quoted and starts with `"`)
  NONE missing                  there is no saved change (apply, drop)
  NONE other-plan               the saved change was made for another plan; nothing is applied (apply)
  REFUSED <message>             git does not apply it; its message on one line; nothing is changed (apply)
  DROPPED <path>

Exit 0 with these lines: NONE and REFUSED are answers, not errors. Exit 1 with the reason on stderr for an empty
staged diff, an unreadable file or header, a missing git, no checkout or a failed git command, and exit 2 for a bad
argument; the checkout is not changed in any of these cases, except when the files of a failed apply cannot be
put back, which the reason says.
"""
import argparse
import os
import re
import stat
import subprocess
import sys
import tempfile

# the reference becomes a path, so every part is checked: no separator, and no part that is `.` or `..`
REF = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_-]*)/([A-Za-z0-9._-]+)#([1-9][0-9]*)")
PLAN = re.compile(r"[1-9][0-9]*")
HEADER = re.compile(rb"work-issue-saved-change\nplan ([1-9][0-9]*)\nbase ([0-9a-f]{40,64})\n\n")
# whatever the user's configuration says (prefixes, context, renames, drivers, colour), the diff applies
DIFF = ("diff", "--cached", "--binary", "--full-index", "--no-renames", "--no-ext-diff", "--no-textconv",
        "--no-color", "--no-relative", "--unified=3", "--inter-hunk-context=0", "--submodule=short",
        "--src-prefix=a/", "--dst-prefix=b/")


class Failure(Exception):
    pass


def git(args, cwd=None, check=True):
    try:
        done = subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=cwd, capture_output=True)
    except OSError as error:
        raise Failure(f"cannot run git: {error}") from error
    if check and done.returncode != 0:
        raise Failure(f"git {args[0]} failed: {message(done)}")
    return done


def message(done):
    """git's message on one line."""
    lines = done.stderr.decode("utf-8", "replace").splitlines()
    return "; ".join(line.strip() for line in lines if line.strip()) or f"exit code {done.returncode}"


def top_level():
    return os.fsdecode(git(["rev-parse", "--show-toplevel"]).stdout.rstrip(b"\n"))


def parse_ref(ref):
    found = REF.fullmatch(ref)
    if not found or found.group(2) in (".", ".."):
        raise argparse.ArgumentTypeError(f"not an issue reference of the form owner/repo#n: {ref!r}")
    return found.group(1).lower(), found.group(2).lower(), found.group(3)


def parse_plan(plan):
    if not PLAN.fullmatch(plan):
        raise argparse.ArgumentTypeError(f"not a comment id: {plan!r}")
    return plan


def state_home():
    home = os.environ.get("XDG_STATE_HOME", "")
    if not os.path.isabs(home):
        home = os.path.join(os.path.expanduser("~"), ".local", "state")
    if not os.path.isabs(home):
        raise Failure("no absolute state directory: neither XDG_STATE_HOME nor HOME is usable")
    return home


def patch_path(ref):
    owner, repo, number = ref
    return os.path.join(state_home(), "work-issue", "saved-changes", owner, repo, f"{number}.patch")


def make_directories(path):
    """Create the directory of the patch, mode 0700 from `work-issue` down."""
    home = state_home()
    os.makedirs(home, exist_ok=True)
    current = home
    for part in os.path.relpath(os.path.dirname(path), home).split(os.sep):
        current = os.path.join(current, part)
        os.makedirs(current, mode=0o700, exist_ok=True)
        os.chmod(current, 0o700)  # the umask applies to makedirs, and an older directory may be wider


def emit(*words):
    sys.stdout.buffer.write(b" ".join(os.fsencode(word) for word in words) + b"\n")


def state(path):
    """What is at the path: None, ("link", target), ("file", content, mode) or ("other",)."""
    try:
        mode = os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None
    if stat.S_ISLNK(mode):
        return ("link", os.readlink(path))
    if stat.S_ISREG(mode):
        with open(path, "rb") as handle:
            return ("file", handle.read(), stat.S_IMODE(mode))
    return ("other",)


def snapshot(top, names):
    """The state of the files a diff names, and the directories above them that do not exist yet."""
    files, missing = {}, set()
    for name in names:
        path = os.path.join(os.fsencode(top), name)
        files[path] = state(path)
        parent = os.path.dirname(path)
        while not os.path.lexists(parent):
            missing.add(parent)
            parent = os.path.dirname(parent)
    return files, missing


def restore(files, missing):
    """Put a snapshot back; what did not change is not touched."""
    # A name below a link was read through the link, so it has no state of its own to put back. Where the link
    # became a directory, what is named below it goes, so that the directory is empty and the link can return.
    for link in [path for path, was in files.items() if was is not None and was[0] == "link"]:
        below = [path for path in files if path.startswith(link + b"/")]
        for path in below:
            del files[path]
        if state(link) != ("other",):
            continue
        parents = set()
        for path in below:
            if state(path) not in (None, ("other",)):
                os.unlink(path)
            parent = os.path.dirname(path)
            while parent != link:
                parents.add(parent)
                parent = os.path.dirname(parent)
        for directory in sorted(parents, key=len, reverse=True):
            if os.path.isdir(directory) and not os.listdir(directory):
                os.rmdir(directory)
    for path, was in files.items():
        now = state(path)
        # also a file or link where a directory was, so that the files below it can be written again
        if was in (None, ("other",)) and now is not None and now != ("other",):
            os.unlink(path)
    for directory in sorted(missing, key=len, reverse=True):
        if os.path.isdir(directory) and not os.listdir(directory):
            os.rmdir(directory)
    for path, was in files.items():
        now = state(path)
        if was is None or was == now:
            continue
        if was == ("other",):
            os.makedirs(path, exist_ok=True)
            continue
        if now == ("other",):
            os.rmdir(path)  # a directory where the file was, emptied above
        elif now is not None:
            os.unlink(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if was[0] == "link":
            os.symlink(was[1], path)
        else:
            with open(path, "wb") as handle:
                handle.write(was[1])
            os.chmod(path, was[2])


def save(ref, plan):
    top = top_level()
    path = patch_path(ref)
    base = git(["rev-parse", "--verify", "HEAD"], cwd=top).stdout.strip()
    diff = git([*DIFF, "HEAD"], cwd=top).stdout
    if not diff:
        raise Failure("nothing is staged, so there is no change to save")
    names = git(["diff", "--cached", "--name-only", "--no-renames", "--no-relative", "HEAD"], cwd=top).stdout
    make_directories(path)
    header = b"work-issue-saved-change\nplan " + plan.encode() + b"\nbase " + base + b"\n\n"
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".saving-")
    try:
        with os.fdopen(handle, "wb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(header + diff)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    emit("SAVED", path)
    for name in names.splitlines():
        emit("FILE", name)


def apply(ref, plan):
    top = top_level()
    path = patch_path(ref)
    try:
        with open(path, "rb") as handle:
            content = handle.read()
    except FileNotFoundError:
        emit("NONE", "missing")
        return
    header = HEADER.match(content)
    if not header:
        raise Failure(f"{path} does not start with the header of a saved change")
    if header.group(1) != plan.encode():
        emit("NONE", "other-plan")
        return
    listing = git(["apply", "--numstat", path], cwd=top, check=False)
    if listing.returncode != 0:
        emit("REFUSED", message(listing))
        return
    names = git(["apply", "--numstat", "-z", path], cwd=top).stdout.split(b"\0")
    files, missing = snapshot(top, [name.split(b"\t", 2)[2] for name in names if name])
    done = git(["apply", "--whitespace=nowarn", path], cwd=top, check=False)
    if done.returncode != 0:
        try:
            restore(files, missing)
        except OSError as error:
            raise Failure(f"git failed ({message(done)}) and the files it changed cannot be put back: {error}") from error
        emit("REFUSED", message(done))
        return
    emit("APPLIED", path)
    for line in listing.stdout.splitlines():
        emit("FILE", line.split(b"\t", 2)[2])


def drop(ref):
    path = patch_path(ref)
    try:
        os.unlink(path)
    except FileNotFoundError:
        emit("NONE", "missing")
        return
    emit("DROPPED", path)


def main(argv):
    parser = argparse.ArgumentParser(prog="saved-change.py", description=__doc__.split("\n\n")[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("save", "apply", "drop"):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("ref", type=parse_ref, help="owner/repo#n")
        if name != "drop":
            command.add_argument("--plan", type=parse_plan, required=True, help="the plan comment id")
    args = parser.parse_args(argv)
    try:
        if args.command == "drop":
            drop(args.ref)
        else:
            {"save": save, "apply": apply}[args.command](args.ref, args.plan)
    except (Failure, OSError) as error:
        print(f"saved-change.py: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
