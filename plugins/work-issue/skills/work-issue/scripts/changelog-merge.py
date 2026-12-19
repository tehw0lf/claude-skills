#!/usr/bin/env python3
"""Resolve a CHANGELOG conflict of new version sections: one of the pull request, one or more of the default branch.

usage: changelog-merge.py [--check] <path> <start-version> <pr-version> <base-version> <new-version>

Run in the checkout root during an unfinished `git merge` of the default branch into the pull
request's branch. It reads the three stages of <path> (`git show :1:`, `:2:` the pull request,
`:3:` the default branch). The versions are those of the version file the changelog belongs to:
at the merge base, on the pull request's head, on the default branch, and the re-bumped one.

Output, one tab-separated line on stdout:
  RESOLVED  <path>  <pr-version>  <base-version>  <new-version>
             exit 0; without --check the resolved text is written to <path>
  REFUSED   <path>  <reason>
             exit 1; the file is untouched
Exit 2: usage error (also a path that contains `'` or starts with `"`). Any other failure
(git missing, the file not writable) is a Python traceback without one of the two lines.

The resolved text is the default branch's file with the pull request's section inserted directly
above the default branch's topmost new section, its heading renamed to <new-version>. It is accepted
only when:
  - all four versions are plain X.Y.Z, pr and base are above start, new is above base
  - each side inserted exactly one block at the same place of the merge base's text, in front of a
    heading of the same or a higher level or at the end; the block starts with a Markdown heading
    that names that side's version and holds no heading of a higher level
  - the pull request's block is one section: no other heading of its level. The default branch's
    block may hold further headings of its level, one per section; each names exactly one plain X.Y.Z
    version, above start and below the version of the heading above it (newest first)
  - the PR's heading does not also name the start version (an inline compare link would stay wrong)
  - link references are read from the lines at the end of the file only. The pull request may add one
    reference for its version and the default branch one for each of its sections (labelled with the
    version, with or without a leading `v`), both sides or neither. Each of the default branch's has
    the pull request's target apart from the versions, where the version of the section below it (the
    start version for the lowest) stands for the start version. Each side may move references from
    the start version to its own version (both the same ones, an `[Unreleased]` compare line). The
    PR's added reference goes above the default branch's one for the base version with its version
    replaced by the new one and the start version by the base's; a moved reference takes the default
    branch's line with the base version replaced by the new one.
Every other difference is refused, except two of formatting, which resolve and are not carried over from the
pull request: a final newline it added or removed, and changed spacing in a reference line it moves.
"""
import re
import subprocess
import sys

VERSION = re.compile(r"\d+\.\d+\.\d+")
# a plain X.Y.Z that is not part of a longer version, with the boundaries of token()
ANY_VERSION = re.compile(r"(?<![0-9])(?<![0-9]\.)\d+\.\d+\.\d+(?![0-9A-Za-z]|\.[0-9]|[-+][0-9A-Za-z])")
HEADING = re.compile(r"(#{1,6})[ \t]")
REFERENCE = re.compile(r"\[([^\]]+)\]:[ \t]*(\S.*?)\s*$")


class Refused(Exception):
    pass


def token(version):
    """<version> where it is not part of a longer version (11.0.1, 1.0.10, 1.0.1-rc.1)."""
    return r"(?<![0-9])(?<![0-9]\.)" + re.escape(version) + r"(?![0-9A-Za-z]|\.[0-9]|[-+][0-9A-Za-z])"


def names(text, version):
    return re.search(token(version), text) is not None


def replace(text, mapping):
    """Replace every version of <mapping> in one pass, so that a new value is never replaced again."""
    pattern = "|".join(token(old) for old in mapping)
    return re.sub(pattern, lambda match: mapping[match.group(0)], text)


def ending(line):
    return line[len(line.rstrip("\r\n")):]


def split(text):
    """(body, tail): the tail starts at the first link reference of the trailing references and blanks."""
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\r\n" if "\r\n" in text else "\n"
    start = len(lines)
    for index in range(len(lines) - 1, -1, -1):
        if REFERENCE.match(lines[index]):
            start = index
        elif lines[index].strip():
            break
    return lines[:start], lines[start:]


def level(line):
    match = HEADING.match(line)
    return len(match.group(1)) if match else 0


def number(version):
    return tuple(map(int, version.split(".")))


def section_versions(block, version, start):
    """The versions of the block's sections, newest first, or None when the block is not accepted.

    <version> is the one the first heading names. Without <start> the block is one section only.
    """
    depth = level(block[0])
    found = [version]
    for line in block[1:]:
        if not 0 < level(line) <= depth:
            continue
        named = ANY_VERSION.findall(line)
        if start is None or level(line) < depth or len(named) != 1:
            return None
        if not number(start) < number(named[0]) < number(found[-1]):
            return None
        found.append(named[0])
    return found


def inserted(ancestor, side, version, label, start=None):
    """{position in the ancestor: (the block, its versions)} for every way <side> is the ancestor plus it.

    The block is one section, or with <start> one or more (see section_versions()).
    """
    size = len(side) - len(ancestor)
    if size <= 0:
        raise Refused(f"the {label} side did not add a section")
    found = {}
    for position in range(len(ancestor) + 1):
        block = side[position:position + size]
        if side[:position] != ancestor[:position] or side[position + size:] != ancestor[position:]:
            continue
        depth = level(block[0])
        if not depth or not names(block[0], version):
            continue
        versions = section_versions(block, version, start)
        if versions is None:
            continue
        if position < len(ancestor) and not 0 < level(ancestor[position]) <= depth:
            continue
        found[position] = (block, versions)
    if not found:
        count = "one new section" if start is None else "one or more new sections"
        raise Refused(f"the {label} side is not the merge base plus {count} for {version}")
    return found


def references(lines, label):
    found = {}
    for line in lines:
        match = REFERENCE.match(line)
        if match:
            if match.group(1) in found:
                raise Refused(f"the {label} side has the link reference [{match.group(1)}] twice")
            found[match.group(1)] = (match.group(2), line)
    return found


def reference_changes(ancestor_tail, side_tail, start, versions, label):
    """({version: added label}, moved labels) of one side; refuses every other change of the tail.

    <versions> are those of the side's new sections, newest first. It adds no reference or one for each.
    """
    old = references(ancestor_tail, "merge base")
    new = references(side_tail, label)
    added = [name for name in new if name not in old]
    labels = {version: name for version in versions for name in added if name in (version, "v" + version)}
    if added and not len(added) == len(labels) == len(versions):
        wanted = ", ".join(versions)
        raise Refused(f"the added link references of the {label} side are not exactly one for each of {wanted}")
    version = versions[0]
    moved = {name for name in old if name in new and new[name][0] != old[name][0]}
    for name in moved:
        target = old[name][0]
        if not names(target, start) or new[name][0] != replace(target, {start: version}):
            raise Refused(f"the {label} side changes the link reference [{name}] in another way")
    restored = []
    for line in side_tail:
        match = REFERENCE.match(line)
        name = match.group(1) if match else None
        if name in added:
            continue
        restored.append(old[name][1] if name in moved else line)
    if restored != ancestor_tail:
        raise Refused(f"the {label} side changes the link references in another way")
    return labels, moved


def template(target, own, start):
    marks = {start: "{start}", own: "{own}"}
    return replace(target, marks)


def resolve_tail(ancestor, ours, theirs, start, pr, base_versions, new):
    base = base_versions[0]
    pr_added, pr_moved = reference_changes(ancestor, ours, start, [pr], "PR")
    base_added, base_moved = reference_changes(ancestor, theirs, start, base_versions, "base")
    if pr_moved != base_moved:
        raise Refused("the two sides do not move the same link references")
    if bool(pr_added) != bool(base_added):
        raise Refused("only one side adds link references for its new sections")
    pr_refs = references(ours, "PR")
    base_refs = references(theirs, "base")
    if pr_added:
        pr_target, pr_line = pr_refs[pr_added[pr]]
        form = template(pr_target, pr, start)
        for version, lower in zip(base_versions, base_versions[1:] + [start]):
            if not names(pr_target, pr) or form != template(base_refs[base_added[version]][0], version, lower):
                raise Refused(f"the link references added for {pr} and {version} differ in more than the versions")
    result = []
    for line in theirs:
        match = REFERENCE.match(line)
        name = match.group(1) if match else None
        if name in base_moved:
            line = line.replace(base_refs[name][0], replace(base_refs[name][0], {base: new}))
        if pr_added and name == base_added[base]:
            result.append(replace(pr_line.rstrip("\r\n"), {pr: new, start: base}) + ending(line))
        result.append(line)
    return result


def resolve(ancestor, ours, theirs, start_version, pr_version, base_version, new_version):
    """(resolved text, None) or (None, the reason for the refusal)."""
    try:
        return merge(ancestor, ours, theirs, start_version, pr_version, base_version, new_version), None
    except Refused as refusal:
        return None, str(refusal)


def merge(ancestor, ours, theirs, start, pr, base, new):
    versions = (start, pr, base, new)
    if not all(VERSION.fullmatch(version) for version in versions):
        raise Refused("a version is not a plain X.Y.Z")
    first, second, third, fourth = map(number, versions)
    if not (second > first and third > first and fourth > third):
        raise Refused("the versions are not start < PR and start < base < new")
    old_body, old_tail = split(ancestor)
    pr_body, pr_tail = split(ours)
    base_body, base_tail = split(theirs)
    pr_blocks = inserted(old_body, pr_body, pr, "PR")
    base_blocks = inserted(old_body, base_body, base, "base", start)
    common = sorted(set(pr_blocks) & set(base_blocks))
    if len(common) != 1:
        raise Refused("the new sections of the two sides are not at the same place")
    position = common[0]
    block = list(pr_blocks[position][0])
    if names(block[0], start):
        raise Refused(f"the PR's heading also names {start}")
    block[0] = replace(block[0], {pr: new})
    if position == len(old_body) and block[-1].strip():
        block.append(ending(block[-1]))
    # the default branch's body is old_body with its block at `position`
    body = base_body[:position] + block + base_body[position:]
    text = "".join(body + resolve_tail(old_tail, pr_tail, base_tail, start, pr, base_blocks[position][1], new))
    if theirs and not theirs.endswith("\n"):
        text = text.removesuffix("\n").removesuffix("\r")
    return text


def stage(number, path):
    shown = subprocess.run(["git", "show", f":{number}:{path}"], capture_output=True)
    if shown.returncode != 0:
        raise Refused(f"stage {number} cannot be read")
    try:
        return shown.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(f"stage {number} is not UTF-8")


def main(argv):
    check = argv[:1] == ["--check"]
    args = argv[1:] if check else argv
    if len(args) != 5 or "'" in args[0] or args[0].startswith('"'):
        print("usage: changelog-merge.py [--check] <path> <start-version> <pr-version> <base-version> <new-version>",
              file=sys.stderr)
        return 2
    path, start, pr, base, new = args
    try:
        text, reason = resolve(stage(1, path), stage(2, path), stage(3, path), start, pr, base, new)
    except Refused as refusal:
        text, reason = None, str(refusal)
    if reason:
        print(f"REFUSED\t{path}\t{reason}")
        return 1
    if not check:
        with open(path, "wb") as handle:
            handle.write(text.encode("utf-8"))
    print(f"RESOLVED\t{path}\t{pr}\t{base}\t{new}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
