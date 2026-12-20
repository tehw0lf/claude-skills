#!/usr/bin/env python3
"""Resolve a CHANGELOG conflict of new version sections, or rename the pull request's section to a re-bumped version.

usage: changelog-merge.py [--check] <path> <start-version> <pr-version> <base-version> <new-version>
       changelog-merge.py --rename [--check] <path> <base-ref> <version> <new-version> [<previous-version>]

The first form resolves a conflict of one new section of the pull request and one or more of the default branch.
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
  - all four versions are plain X.Y.Z, pr and base are above start, pr differs from start only in the patch
    (the base may differ in any part), new is above base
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
Lines of a fenced code block (backticks or tildes, also one inside a list item, which
ends with that item at the latest; its fence lines included) are not read as headings; a section whose fence is still open at its end is refused. Fences and list
items are read line by line, not by a Markdown parser: block quotes, HTML blocks (a lone fence line in a comment
counts as a fence) and some list forms can be read differently from how CommonMark renders them.

The second form (--rename) gives the pull request's section a new version without moving it. Run in the
checkout root. It compares `git show <base-ref>:<path>` with `git show HEAD:<path>`; <version> is the value
the head holds for the section, <new-version> the re-bumped one. <previous-version> is the one the added
link reference compares from; without it <version>. It has two uses:
  - on a pull request's head that already contains the default branch (no merge in progress) and whose
    version the base already holds, so the version files are bumped again; without <previous-version>
  - during an unfinished merge of the default branch whose changelog merged cleanly while the version file
    conflicts (HEAD is then the pull request's head); <previous-version> is the default branch's version. A
    changelog with a section of the pull request is refused when the merge changed the file: the head is
    then not the base plus that section, or the file differs from HEAD:<path>

Output, one tab-separated line on stdout:
  RENAMED    <path>  <version>  <new-version>
             exit 0; without --check the renamed text is written to <path>
  UNCHANGED  <path>
             exit 0, file untouched: compared with the base the head adds no `#` heading that names <version>
             and no link reference labelled <version> or v<version>; also when the file in the working
             tree differs from HEAD (nothing is written). A file that HEAD or the base lacks is REFUSED
             before this is decided
  REFUSED    <path>  <reason>
             exit 1; the file is untouched
Exit 2 as above (also for a base ref that contains `'` or starts with `"`).

Lines of a fenced code block are not read as headings here either, and a section whose fence is still open
at its end is refused. Where <version> would be found nowhere (UNCHANGED) but the head's body ends inside a
fenced block as read here, the head is REFUSED, because a fence line read wrongly could hide the section.

A section is recognised by a `#` heading in the first column. The head is REFUSED when it adds a line that
names <version> and is one of these: a `#` heading indented by one to three spaces; a line that is bold
(`**` or `__`) from start to end, a date may follow; a line that starts with an HTML heading tag; an
unindented line, no list item or quote, directly above a `===` or `---` line (setext). A section introduced
in any other way (also a setext heading with the version on an earlier line) is not recognised and keeps its
version.

The renamed text is the head's text with the section's heading and the link references changed, nothing else:
the added reference gets <new-version> in its label and target and <previous-version> in place of the other
version its target names; a changed reference gets the base's target with that one version replaced by <new-version>.
It is accepted only when:
  - all versions are plain X.Y.Z, new is above version and above previous-version (checked, like the two
    files, also without a section)
  - HEAD and the base have the file, and for a rename the file in the working tree equals `HEAD:<path>`
    (another edit would be lost)
  - the base's body has no heading that names <version>
  - the head's body is the base's body plus exactly one inserted section (placed as described above), which
    stands above every heading of its or a higher level that names a plain version, and whose heading
    names no other plain version
  - the link references at the end of the file differ from the base's by at most one added reference for
    <version> (label <version> or v<version>, its target naming <version> and at most one other plain
    version) and by references whose target the head changed only by putting <version> in place of one
    other plain version; no label occurs twice, also after the rename
"""
import re
import subprocess
import sys
from collections import Counter

USAGE = """usage: changelog-merge.py [--check] <path> <start-version> <pr-version> <base-version> <new-version>
       changelog-merge.py --rename [--check] <path> <base-ref> <version> <new-version> [<previous-version>]"""

VERSION = re.compile(r"\d+\.\d+\.\d+")
# a plain X.Y.Z that is not part of a longer version, with the boundaries of token()
ANY_VERSION = re.compile(r"(?<![0-9])(?<![0-9]\.)\d+\.\d+\.\d+(?![0-9A-Za-z]|\.[0-9]|[-+][0-9A-Za-z])")
HEADING = re.compile(r"(#{1,6})[ \t]")
# list markers at the start of a line (none for another line), and the line that breaks a list instead
MARKERS = re.compile(r"[ \t]*(?:(?:[-+*]|\d{1,9}[.)])(?:[ \t]{1,4}|$))*")
MARKER = re.compile(r"(?:[-+*]|\d{1,9}[.)])(?:[ \t]{1,4}|$)")
BREAK = re.compile(r"[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*")
# the opening of a fenced code block, behind them; a backtick fence has no backtick after it
FENCE = re.compile(r"`{3,}(?=[^`]*$)|~{3,}")
REFERENCE = re.compile(r"\[([^\]]+)\]:[ \t]*(\S.*?)\s*$")
# what --rename does not rewrite but reads as a heading: an indented `#` heading, a line that is bold from start
# to end (a date may follow), an HTML heading, and the title of a setext heading (not indented, no list or quote)
OTHER_HEADING = re.compile(
    r" {1,3}#{1,6}[ \t]|[ \t]*<[hH][1-6]"
    r"|[ \t]*(\*\*|__)(?:(?!\1).)+\1(?:[ \t]*[-\u2013\u2014(/:]?[ \t]*\d{4}-\d{2}-\d{2}\)?)?[ \t]*$")
NOT_A_TITLE = re.compile(r"[ \t]|[-*+>][ \t]|\d+[.)][ \t]")
UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*\r?\n?$")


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


def lines_of(text):
    return re.findall(r"[^\n]*\n|[^\n]+$", text)


def split(text):
    """(body, tail): the tail starts at the first link reference of the trailing references and blanks."""
    lines = lines_of(text)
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


def indentation(text):
    text = text.expandtabs(4)
    return len(text) - len(text.lstrip(" "))


def fenced(lines):
    """For each line whether it belongs to a fenced code block.

    An unclosed fence runs to the last line. One inside a list item (on the marker's line or indented below it) ends
    with the item, before the first line that is not blank and is indented less than the item's text.
    """
    result = []
    closing = None
    width = 0  # the column of the text of the list item that holds the open fence, 0 outside a list
    items = []  # the text columns of the open list items, outermost first
    bare = False  # whether the line before is a list marker without text, whose item a blank line ends
    closed = True  # whether the line before is blank or one that no paragraph continues
    for line in lines:
        text = line.rstrip("\r\n")
        blank, indent = not text.strip(), indentation(text)
        if closing and not blank and indent < width:
            closing = None
            closed = True  # no paragraph continues a fence, so this line ends the item
        if closing:
            result.append(True)
            if indent <= width + 3 and closing.fullmatch(text.lstrip(" \t")):
                closing = None
            closed = True
            continue
        prefix = "" if BREAK.fullmatch(text) else MARKERS.match(text).group()
        marked = bool(prefix.strip())
        if marked and not closed and not items and re.match(r"[ \t]*(?!1[.)])\d", prefix):
            prefix, marked = "", False  # a number other than 1 does not interrupt a paragraph
        start = len(prefix) if marked else len(text) - len(text.lstrip(" \t"))
        opening = FENCE.match(text, start)
        # a line that only continues a paragraph leaves the list items open
        heading = HEADING.match(text[start:])
        thematic = BREAK.fullmatch(text) is not None
        if not blank and (closed or marked or opening or heading or thematic):
            while items and items[-1] > indent:
                items.pop()
        outer = max((column for column in items if column <= indent), default=0)
        if indent > outer + 3:  # an indented code block or a paragraph's continuation
            opening, marked = None, False
        if marked:
            for marker in MARKER.finditer(prefix):
                end = prefix[:marker.end()]
                outer = len(end.expandtabs(4)) + (not end.endswith((" ", "\t")))
                items.append(outer)
        elif blank and bare:
            items.pop()
        bare = marked and not text[len(prefix):].strip()
        result.append(opening is not None)
        if opening:
            fence = opening.group()
            width = outer
            closing = re.compile(f"{fence[0]}{{{len(fence)},}}[ \\t]*")
        closed = blank or bool(heading) or thematic
    return result


def levels(lines):
    """The heading level of each line, 0 for a line of a fenced code block."""
    return [0 if inside else level(line) for line, inside in zip(lines, fenced(lines))]


def number(version):
    return tuple(map(int, version.split(".")))


def section_versions(block, depths, version, start):
    """The versions of the block's sections, newest first, or None when the block is not accepted.

    <depths> are the levels() of the block's lines, <version> is the one the first heading names.
    Without <start> the block is one section only.
    """
    depth = depths[0]
    found = [version]
    for line, own in zip(block[1:], depths[1:]):
        if not 0 < own <= depth:
            continue
        named = ANY_VERSION.findall(line)
        if start is None or own < depth or len(named) != 1:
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
    side_levels, ancestor_levels = levels(side), levels(ancestor)
    for position in range(len(ancestor) + 1):
        block = side[position:position + size]
        if side[:position] != ancestor[:position] or side[position + size:] != ancestor[position:]:
            continue
        depth = side_levels[position]
        if not depth or not names(block[0], version):
            continue
        if fenced(block + [""])[-1]:  # a fence left open would turn what follows into code
            continue
        versions = section_versions(block, side_levels[position:position + size], version, start)
        if versions is None:
            continue
        if position < len(ancestor) and not 0 < ancestor_levels[position] <= depth:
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
    if second[:2] != first[:2]:
        raise Refused(f"the PR's version {pr} is not a patch bump of {start}")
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


def rename(base, head, version, new_version, previous=None):
    """(renamed text, None), (None, None) when there is nothing to rename, or (None, the reason)."""
    try:
        return renamed(base, head, version, new_version, previous), None
    except Refused as refusal:
        return None, str(refusal)


def adds_version(base_body, base_tail, head_body, head_tail, version):
    def headings(body):
        return Counter(line.rstrip("\r\n") for line, depth in zip(body, levels(body))
                       if depth and names(line, version))

    def labels(tail):
        return {match.group(1) for match in map(REFERENCE.match, tail) if match} & {version, "v" + version}

    return bool(headings(head_body) - headings(base_body) or labels(head_tail) - labels(base_tail))


def other_headings(body, version):
    """The lines that name <version> as a heading of a form that is not rewritten (setext included)."""
    inside = fenced(body) + [False]
    return Counter(line.rstrip("\r\n") for index, (line, below) in enumerate(zip(body, body[1:] + [""]))
                   if not inside[index] and names(line, version) and not level(line)
                   and (OTHER_HEADING.match(line.rstrip("\r\n"))
                        or not inside[index + 1] and UNDERLINE.match(below) and not NOT_A_TITLE.match(line)))


def renamed(base, head, version, new, previous=None):
    """The head's text with the pull request's section renamed, or None when there is none."""
    previous = version if previous is None else previous
    if not all(VERSION.fullmatch(value) for value in (version, new, previous)):
        raise Refused("a version is not a plain X.Y.Z")
    if not number(new) > number(version):
        raise Refused("the new version is not above the version")
    if not number(new) > number(previous):
        raise Refused("the new version is not above the previous version")
    base_body, base_tail = split(base)
    head_body, head_tail = split(head)
    if other_headings(head_body, version) - other_headings(base_body, version):
        raise Refused(f"the PR adds a heading for {version} in a form that is not renamed")
    if not adds_version(base_body, base_tail, head_body, head_tail, version):
        if fenced(head_body + [""])[-1]:
            raise Refused("a code fence is open at the end of the body, a section could be hidden in it")
        return None
    base_levels = levels(base_body)
    if any(depth and names(line, version) for line, depth in zip(base_body, base_levels)):
        raise Refused(f"the base already has a heading for {version}")
    blocks = inserted(base_body, head_body, version, "PR")
    if len(blocks) != 1:
        raise Refused("the place of the PR's section is ambiguous")
    position, (block, _) = next(iter(blocks.items()))
    depth = level(block[0])
    if any(0 < own <= depth and ANY_VERSION.search(line)
           for line, own in zip(base_body[:position], base_levels)):
        raise Refused("the PR's section is below an older version heading")
    if any(found != version for found in ANY_VERSION.findall(block[0])):
        raise Refused("the PR's heading also names another version")
    lines = lines_of(head)
    lines[position] = replace(lines[position], {version: new})

    old = references(base_tail, "base")
    refs = references(head_tail, "PR")
    added = [name for name in refs if name not in old]
    if len(added) > 1 or any(name not in (version, "v" + version) for name in added):
        raise Refused(f"the PR adds link references other than one for {version}")
    restored = []
    labels = set()
    for index, line in enumerate(head_tail, len(head_body)):
        match = REFERENCE.match(line)
        if not match:
            restored.append(line)
            continue
        name, target = match.group(1), match.group(2)
        label, wanted = name, target
        if name in added:
            others = set(ANY_VERSION.findall(target)) - {version}
            if not names(target, version) or len(others) > 1:
                raise Refused(f"the target of the link reference [{name}] does not fit {version}")
            label = replace(name, {version: new})
            wanted = replace(target, {version: new, **{other: previous for other in others}})
        else:
            before = old[name][0]
            restored.append(old[name][1])
            if target != before:
                others = set(ANY_VERSION.findall(before)) - {version}
                moved = [other for other in others if replace(before, {other: version}) == target]
                if len(moved) != 1:
                    raise Refused(f"the PR changes the link reference [{name}] in another way")
                wanted = replace(before, {moved[0]: new})
        if label in labels:
            raise Refused(f"the link reference [{label}] would be there twice")
        labels.add(label)
        original = lines[index]
        lines[index] = (original[:match.start(1)] + label + original[match.end(1):match.start(2)]
                        + wanted + original[match.end(2):])
    if restored != base_tail:
        raise Refused("the PR changes the link references in another way")
    return "".join(lines)


def show(spec, label):
    shown = subprocess.run(["git", "show", spec], capture_output=True)
    if shown.returncode != 0:
        raise Refused(f"{label} cannot be read")
    return shown.stdout


def decode(data, label):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(f"{label} is not UTF-8")


def stage(number, path):
    return decode(show(f":{number}:{path}", f"stage {number}"), f"stage {number}")


def rename_main(argv):
    check = argv[:1] == ["--check"]
    args = argv[1:] if check else argv
    if len(args) not in (4, 5) or any("'" in arg or arg.startswith('"') for arg in args[:2]):
        print(USAGE, file=sys.stderr)
        return 2
    path, ref, version, new = args[:4]
    previous = args[4] if len(args) == 5 else None
    try:
        head = show(f"HEAD:{path}", "the file on HEAD")
        base = decode(show(f"{ref}:{path}", "the file on the base"), "the file on the base")
        text, reason = rename(base, decode(head, "the file on HEAD"), version, new, previous)
        if text is not None:
            try:
                with open(path, "rb") as handle:
                    current = handle.read()
            except FileNotFoundError:
                current = None
            if current != head:
                raise Refused("the file in the working tree differs from HEAD")
    except Refused as refusal:
        text, reason = None, str(refusal)
    if reason:
        print(f"REFUSED\t{path}\t{reason}")
        return 1
    if text is None:
        print(f"UNCHANGED\t{path}")
        return 0
    if not check:
        with open(path, "wb") as handle:
            handle.write(text.encode("utf-8"))
    print(f"RENAMED\t{path}\t{version}\t{new}")
    return 0


def main(argv):
    if argv[:1] == ["--rename"]:
        return rename_main(argv[1:])
    check = argv[:1] == ["--check"]
    args = argv[1:] if check else argv
    if len(args) != 5 or "'" in args[0] or args[0].startswith('"'):
        print(USAGE, file=sys.stderr)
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
