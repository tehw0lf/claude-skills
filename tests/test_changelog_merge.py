"""changelog-merge.py: the resolution of a CHANGELOG conflict of new version sections, and --rename.

resolve() and rename() are called directly; some cases run the command line in a throwaway repository with the host's `git`.
Run from the repository root: python3 -m unittest discover -s tests
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent
          / "plugins" / "work-issue" / "skills" / "work-issue" / "scripts" / "changelog-merge.py")
spec = importlib.util.spec_from_file_location("changelog_merge", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

URL = "https://example.invalid/r/compare/"


def section(version, entry, date=""):
    return f"## [{version}]{date}\n\n### Fixed\n\n- {entry}\n\n"


HEAD = "# Changelog\n\n"
OLD = section("1.0.0", "old")


def log(*sections, head=HEAD, tail=""):
    return head + "".join(sections) + OLD + tail


class Resolved(unittest.TestCase):
    def check(self, ancestor, ours, theirs, expected, pr="1.0.1", base="1.0.1", new="1.0.2"):
        self.assertEqual(module.resolve(ancestor, ours, theirs, "1.0.0", pr, base, new), (expected, None))

    def test_same_value_on_both_sides(self):
        self.check(log(), log(section("1.0.1", "mine")), log(section("1.0.1", "theirs")),
                   log(section("1.0.2", "mine"), section("1.0.1", "theirs")))

    def test_different_values(self):
        self.check(log(), log(section("1.0.1", "mine")), log(section("1.0.2", "theirs")),
                   log(section("1.0.3", "mine"), section("1.0.2", "theirs")), base="1.0.2", new="1.0.3")

    def test_unreleased_above_the_sections(self):
        head = HEAD + "## [Unreleased]\n\n"
        self.check(log(head=head), log(section("1.0.1", "mine"), head=head),
                   log(section("1.0.1", "theirs"), head=head),
                   log(section("1.0.2", "mine"), section("1.0.1", "theirs"), head=head))

    def test_link_references(self):
        def tail(unreleased, *added):
            refs = [f"[Unreleased]: {URL}v{unreleased}...HEAD\n"]
            refs += [f"[{new}]: {URL}v{old}...v{new}\n" for old, new in added]
            return "".join(refs) + f"[1.0.0]: {URL}v0.9.0...v1.0.0\n"

        self.check(log(tail=tail("1.0.0")),
                   log(section("1.0.1", "mine"), tail=tail("1.0.1", ("1.0.0", "1.0.1"))),
                   log(section("1.0.1", "theirs"), tail=tail("1.0.1", ("1.0.0", "1.0.1"))),
                   log(section("1.0.2", "mine"), section("1.0.1", "theirs"),
                       tail=tail("1.0.2", ("1.0.1", "1.0.2"), ("1.0.0", "1.0.1"))))

    def test_spacing_of_the_added_reference_is_kept(self):
        def ref(old, new, gap=" "):
            return f"[{new}]:{gap}{URL}v{old}...v{new}\n"

        self.check(log(tail=ref("0.9.0", "1.0.0")),
                   log(section("1.0.1", "mine"), tail=ref("1.0.0", "1.0.1", "   ") + ref("0.9.0", "1.0.0")),
                   log(section("1.0.1", "theirs"), tail=ref("1.0.0", "1.0.1") + ref("0.9.0", "1.0.0")),
                   log(section("1.0.2", "mine"), section("1.0.1", "theirs"),
                       tail=ref("1.0.1", "1.0.2", "   ") + ref("1.0.0", "1.0.1") + ref("0.9.0", "1.0.0")))

    def test_crlf_line_endings_stay(self):
        def crlf(text):
            return text.replace("\n", "\r\n")

        def tail(version):
            return f"[{version}]: {URL}v1.0.0...v{version}\n"

        old = f"[1.0.0]: {URL}v0.9.0...v1.0.0\n"
        self.check(crlf(log(tail=old)),
                   crlf(log(section("1.0.1", "mine"), tail=tail("1.0.1") + old)),
                   crlf(log(section("1.0.1", "theirs"), tail=tail("1.0.1") + old)),
                   crlf(log(section("1.0.2", "mine"), section("1.0.1", "theirs"),
                            tail=f"[1.0.2]: {URL}v1.0.1...v1.0.2\n" + tail("1.0.1") + old)))
        self.check(crlf(HEAD), crlf(HEAD + "## 1.0.1\n\n- mine\n"), crlf(HEAD + "## 1.0.1\n\n- theirs\n"),
                   crlf(HEAD + "## 1.0.2\n\n- mine\n\n## 1.0.1\n\n- theirs\n"))

    def test_date_in_the_heading_is_kept(self):
        self.check(log(), log(section("1.0.1", "mine", " - 2026-01-02")), log(section("1.0.1", "theirs")),
                   log(section("1.0.2", "mine", " - 2026-01-02"), section("1.0.1", "theirs")))

    def test_first_section_at_the_end(self):
        self.check(HEAD, HEAD + "## 1.0.1\n\n- mine\n", HEAD + "## 1.0.1\n\n- theirs\n",
                   HEAD + "## 1.0.2\n\n- mine\n\n## 1.0.1\n\n- theirs\n")

    def test_a_minor_bump_of_the_base_only(self):
        self.check(log(), log(section("1.0.1", "mine")), log(section("1.1.0", "theirs")),
                   log(section("1.1.1", "mine"), section("1.1.0", "theirs")), base="1.1.0", new="1.1.1")


class Refused(unittest.TestCase):
    mine = log(section("1.0.1", "mine"))
    theirs = log(section("1.0.1", "theirs"))

    def check(self, ours=None, theirs=None, ancestor=None, start="1.0.0", pr="1.0.1", base="1.0.1", new="1.0.2"):
        text, reason = module.resolve(ancestor or log(), ours or self.mine, theirs or self.theirs,
                                      start, pr, base, new)
        self.assertIsNone(text)
        self.assertTrue(reason)

    def test_a_minor_bump_of_the_pr(self):
        self.check(ours=log(section("1.1.0", "mine")), pr="1.1.0")

    def test_a_major_bump_of_the_pr(self):
        self.check(ours=log(section("2.0.0", "mine")), pr="2.0.0")

    def test_the_pr_side_edits_an_existing_line(self):
        self.check(ours=self.mine.replace("- old", "- changed"))

    def test_the_base_side_edits_an_existing_line(self):
        self.check(theirs=self.theirs.replace("- old", "- changed"))

    def test_an_entry_in_an_existing_section_only(self):
        self.check(ours=log().replace("- old\n", "- old\n- more\n"))

    def test_a_second_inserted_block(self):
        self.check(ours=self.mine.replace("- old\n", "- old\n- more\n"))

    def test_two_new_sections_on_one_side(self):
        self.check(ours=log(section("1.0.1", "mine"), section("0.9.9", "other")))

    def test_a_section_that_takes_over_existing_entries(self):
        self.check(ours=log().replace("## [1.0.0]\n\n", "## [1.0.0]\n\n## [1.0.1]\n\n- mine\n\n"))

    def test_heading_without_the_version(self):
        self.check(ours=log(section("Unreleased", "mine")))

    def test_version_only_part_of_a_longer_one(self):
        for longer in ("11.0.1", "1.0.10", "1.0.1-rc.1", "1.0.1.4"):
            with self.subTest(longer):
                self.check(ours=log(section(longer, "mine")))

    def test_blocks_at_different_positions(self):
        self.check(ours=log() + section("1.0.1", "mine"))

    def test_link_reference_changes_of_another_form(self):
        old = f"[1.0.0]: {URL}v0.9.0...v1.0.0\n"
        added = f"[1.0.1]: {URL}v1.0.0...v1.0.1\n"
        ancestor = log(tail=old)
        both = log(section("1.0.1", "theirs"), tail=added + old)
        for name, tail in {
            "changed": added + old.replace("v0.9.0", "v0.8.0"),
            "removed": added,
            "other label": added.replace("[1.0.1]", "[docs]") + old,
            "other target": added.replace("compare", "tree") + old,
            "only one side": old,
        }.items():
            with self.subTest(name):
                self.check(ancestor=ancestor, ours=log(section("1.0.1", "mine"), tail=tail), theirs=both)

    def test_heading_with_an_inline_compare_link(self):
        self.check(ours=log(f"## [1.0.1]({URL}v1.0.0...v1.0.1)\n\n- mine\n\n"))

    def test_version_that_is_not_plain(self):
        self.check(new="1.0.2-rc.1")

    def test_new_not_above_base(self):
        self.check(new="1.0.1")


def ref(old, new, form="compare/"):
    return f"[{new}]: https://example.invalid/r/{form}v{old}...v{new}\n"


def refs(unreleased, *added):
    """The tail: the `[Unreleased]` line, one compare reference per (old, new), the one of 1.0.0."""
    lines = [f"[Unreleased]: {URL}v{unreleased}...HEAD\n", *(ref(old, new) for old, new in added)]
    return "".join(lines) + ref("0.9.0", "1.0.0")


class SeveralBaseSections(unittest.TestCase):
    """The default branch gained more than one version section since the merge base."""

    mine = log(section("1.0.1", "mine"))
    second = section("1.0.2", "second")
    first = section("1.0.1", "first")

    def resolve(self, ours, theirs, ancestor=None, base="1.0.2"):
        new = base.rsplit(".", 1)[0] + "." + str(int(base.rsplit(".", 1)[1]) + 1)
        return module.resolve(ancestor or log(), ours, theirs, "1.0.0", "1.0.1", base, new)

    def refused(self, theirs, ours=None, ancestor=None):
        text, reason = self.resolve(ours or self.mine, theirs, ancestor)
        self.assertIsNone(text)
        self.assertTrue(reason)

    def test_two_sections(self):
        self.assertEqual(self.resolve(self.mine, log(self.second, self.first)),
                         (log(section("1.0.3", "mine"), self.second, self.first), None))

    def test_three_sections(self):
        third = section("1.0.3", "third")
        self.assertEqual(self.resolve(self.mine, log(third, self.second, self.first), base="1.0.3"),
                         (log(section("1.0.4", "mine"), third, self.second, self.first), None))

    def test_link_references(self):
        ancestor = log(tail=refs("1.0.0"))
        ours = log(section("1.0.1", "mine"), tail=refs("1.0.1", ("1.0.0", "1.0.1")))
        theirs = log(self.second, self.first,
                     tail=refs("1.0.2", ("1.0.1", "1.0.2"), ("1.0.0", "1.0.1")))
        expected = log(section("1.0.3", "mine"), self.second, self.first,
                       tail=refs("1.0.3", ("1.0.2", "1.0.3"), ("1.0.1", "1.0.2"), ("1.0.0", "1.0.1")))
        self.assertEqual(self.resolve(ours, theirs, ancestor), (expected, None))

    def test_crlf_line_endings_stay(self):
        def crlf(text):
            return text.replace("\n", "\r\n")

        self.assertEqual(self.resolve(crlf(self.mine), crlf(log(self.second, self.first)), crlf(log())),
                         (crlf(log(section("1.0.3", "mine"), self.second, self.first)), None))

    def test_refused_blocks(self):
        inline = f"## [1.0.1]({URL}v1.0.0...v1.0.1)\n\n- first\n\n"
        for name, sections in {
            "ascending": (self.first, self.second),
            "no version": (self.second, section("Unreleased", "first")),
            "not above start": (self.second, section("1.0.0", "first")),
            "below start": (self.second, section("0.9.9", "first")),
            "same version twice": (self.second, self.second),
            "two versions": (self.second, inline),
            "higher level": (self.second, "# Older\n\n", self.first),
        }.items():
            with self.subTest(name):
                self.refused(log(*sections))

    def test_refused_link_references(self):
        ancestor = log(tail=refs("1.0.0"))
        ours = log(section("1.0.1", "mine"), tail=refs("1.0.1", ("1.0.0", "1.0.1")))
        top, low = ("1.0.1", "1.0.2"), ("1.0.0", "1.0.1")
        for name, tail in {
            "only the top section": refs("1.0.2", top),
            "only the lower section": refs("1.0.2", low),
            "both labels of one section": refs("1.0.2", low).replace(ref(*low), ref(*low) + ref(*low).replace("[", "[v")),
            "intermediate from start": refs("1.0.2", ("1.0.0", "1.0.2"), low),
            "intermediate of another target": refs("1.0.2", top, low).replace(ref(*top), ref(*top, "tree/")),
            "lowest of another target": refs("1.0.2", top, low).replace(ref(*low), ref(*low, "tree/")),
            "none": refs("1.0.2"),
        }.items():
            with self.subTest(name):
                self.refused(log(self.second, self.first, tail=tail), ours, ancestor)
        with self.subTest("only the base adds"):
            self.refused(log(self.second, self.first, tail=refs("1.0.2", top, low)),
                         log(section("1.0.1", "mine"), tail=refs("1.0.1")), ancestor)


class Renamed(unittest.TestCase):
    def check(self, base, head, expected):
        self.assertEqual(module.rename(base, head, "1.0.1", "1.0.2"), (expected, None))

    def test_one_section(self):
        for above, date in (("", ""), ("## [Unreleased]\n\n", ""), ("", " - 2026-01-02")):
            with self.subTest(above=above, date=date):
                head = HEAD + above
                self.check(log(head=head), log(section("1.0.1", "mine", date), head=head),
                           log(section("1.0.2", "mine", date), head=head))

    def test_link_references(self):
        self.check(log(tail=refs("1.0.0")),
                   log(section("1.0.1", "mine"), tail=refs("1.0.1", ("1.0.0", "1.0.1"))),
                   log(section("1.0.2", "mine"), tail=refs("1.0.2", ("1.0.1", "1.0.2"))))

    def test_previous_version(self):
        for prefix in ("", "v"):
            with self.subTest(prefix=prefix):
                unreleased = f"[Unreleased]: {URL}v{{}}...HEAD\n"
                base = log(tail=unreleased.format("1.0.0") + ref("0.9.0", "1.0.0"))
                head = log(section("1.0.1", "mine"), tail=unreleased.format("1.0.1")
                           + ref("1.0.0", "1.0.1").replace("[", f"[{prefix}") + ref("0.9.0", "1.0.0"))
                expected = log(section("1.0.3", "mine"), tail=unreleased.format("1.0.3")
                               + ref("1.0.2", "1.0.3").replace("[", f"[{prefix}") + ref("0.9.0", "1.0.0"))
                self.assertEqual(module.rename(base, head, "1.0.1", "1.0.3", "1.0.2"), (expected, None))

    def test_refused_previous_version(self):
        for previous, wanted in (("v1.0.2", "not a plain"), ("1.0.2-rc.1", "not a plain"),
                                 ("1.0.3", "above the previous"), ("1.0.4", "above the previous")):
            for head in (log(section("1.0.1", "mine")), log()):
                with self.subTest(previous=previous, section=head != log()):
                    text, reason = module.rename(log(), head, "1.0.1", "1.0.3", previous)
                    self.assertIsNone(text)
                    self.assertIn(wanted, reason)

    def test_prefixed_label_and_crlf_without_a_final_newline(self):
        def text(version, *lines):
            return "\r\n".join(["# Changelog", "", *lines, "## 1.0.0", "", "- old", "", *version])

        old = f"[v1.0.0]:  {URL}v0.9.0...v1.0.0"
        self.check(text([old]),
                   text([f"[v1.0.1]:  {URL}v1.0.0...v1.0.1", old], "## 1.0.1", "", "- mine", ""),
                   text([f"[v1.0.2]:  {URL}v1.0.1...v1.0.2", old], "## 1.0.2", "", "- mine", ""))

    def test_nothing_to_rename(self):
        for name, head in {
            "equal": log(),
            "older section edited": log().replace("- old\n", "- old\n- more\n"),
        }.items():
            with self.subTest(name):
                self.check(log(), head, None)
        with self.subTest("the base's own section"):
            based = log(section("1.0.1", "theirs"))
            self.check(based, based, None)

    def test_refused(self):
        mine = section("1.0.1", "mine")
        old = ref("0.9.0", "1.0.0")
        added = ref("1.0.0", "1.0.1")
        based = log(tail=old)
        for name, (base, head, wanted) in {
            "the base has the heading": (log(section("1.0.1", "theirs")),
                                         log(mine, section("1.0.1", "theirs")), "already has a heading"),
            "two new sections": (log(), log(mine, section("0.9.9", "other")), "one new section"),
            "an edit elsewhere": (log(), log(mine).replace("- old", "- changed"), "one new section"),
            "below an older version": (log(), log() + mine, "below an older version"),
            "two versions in the heading": (log(), log(f"## [1.0.1] after 1.0.0\n\n- mine\n\n"),
                                            "also names another version"),
            "reference without a section": (based, log(tail=added + old), "did not add a section"),
            "reference for another version": (based, log(mine, tail=ref("1.0.0", "1.0.3") + old),
                                              "other than one for"),
            "two references": (based, log(mine, tail=added + added.replace("[", "[v") + old), "other than one for"),
            "target without the version": (based, log(mine, tail=f"[1.0.1]: {URL}v1.0.0...HEAD\n" + old),
                                           "does not fit"),
            "target with two other versions": (based, log(mine, tail=f"[1.0.1]: {URL}v0.8.0/v1.0.0...v1.0.1\n" + old),
                                               "does not fit"),
            "reference changed": (based, log(mine, tail=added + old.replace("v0.9.0", "v0.8.0")),
                                  "changes the link reference [1.0.0] in another way"),
            "reference removed": (based, log(mine, tail=added), "changes the link references in another way"),
            "duplicate label": (based, log(mine, tail=added + added + old), "has the link reference [1.0.1] twice"),
            "new label taken": (log(tail=ref("1.0.0", "1.0.2")),
                                log(mine, tail=added + ref("1.0.0", "1.0.2")), "would be there twice"),
        }.items():
            with self.subTest(name):
                text, reason = module.rename(base, head, "1.0.1", "1.0.2")
                self.assertIsNone(text)
                self.assertIn(wanted, reason)

    def test_refused_heading_forms(self):
        for name, heading in {
            "setext": "1.0.1 / 2026-01-02\n------------------\n",
            "setext of the first level": "[1.0.1]\n=====\n",
            "indented": "  ## [1.0.1]\n",
            "bold": "**1.0.1**\n",
            "bold with a date": "**[1.0.1]** - 2026-01-02\n",
            "underscores": "__1.0.1__ (2026-01-02)\n",
            "html": "<h2>1.0.1</h2>\n",
        }.items():
            with self.subTest(name):
                text, reason = module.rename(log(), log(f"{heading}\n- mine\n\n"), "1.0.1", "1.0.2")
                self.assertIsNone(text)
                self.assertIn("a form that is not renamed", reason)

    def test_lines_that_are_no_heading(self):
        for name, entry in {
            "bold label with a link": f"**Full Changelog**: {URL}v1.0.0...v1.0.1\n",
            "bold label": "**Note:** run the 1.0.1 migration\n",
            "underscores": "__init__ reports 1.0.1 now\n",
            "list item above a break": "- pin x to 1.0.1\n---\n",
            "code in a list": "- run\n\n      # 1.0.1\n",
        }.items():
            with self.subTest(name):
                self.check(log(), log(section("1.0.1", entry)), log(section("1.0.2", entry)))
            with self.subTest(name, section=False):
                head = HEAD + "## [Unreleased]\n\n"
                self.check(log(head=head), log(head=head + entry + "\n"), None)

    def test_refused_versions(self):
        for version, new, wanted in (("1.0.1", "1.0.1", "not above"), ("1.0.1", "1.0.0", "not above"),
                                     ("1.0.1", "1.0.2-rc.1", "not a plain"), ("v1.0.1", "1.0.2", "not a plain")):
            with self.subTest(version=version, new=new):
                text, reason = module.rename(log(), log(section("1.0.1", "mine")), version, new)
                self.assertIsNone(text)
                self.assertIn(wanted, reason)


def code(entry, fence="```", indent="", opening=""):
    opening = opening or indent + fence + "sh\n"
    return f"- run\n\n{opening}{indent}{entry}\n{indent}{fence}\n"


class Fences(unittest.TestCase):
    # every entry holds a line that would be a heading outside the code block
    BLOCKS = {
        "backticks": "```sh\n# install the package\n```\n",
        "tildes": "~~~\n# install the package\n~~~\n",
        "longer closing fence": "````\n```\n# install the package\n`````  \n",
        "other fence inside": "```\n~~~\n# install the package\n```\n",
        "on a list marker line": "- ```sh\n  # install the package\n\n  ```\n",
        "on a numbered marker line": "10. ~~~\n    # install the package\n    ~~~\n",
    }

    def test_resolved_and_renamed(self):
        for name, block in self.BLOCKS.items():
            for newline in ("\n", "\r\n"):
                with self.subTest(name, newline=newline):
                    def text(*sections):
                        return log(*sections).replace("\n", newline)

                    mine, theirs = section("1.0.1", "mine\n\n" + block), section("1.0.1", "theirs")
                    renamed = section("1.0.2", "mine\n\n" + block)
                    self.assertEqual(module.resolve(text(), text(mine), text(theirs), "1.0.0", "1.0.1", "1.0.1",
                                                    "1.0.2"), (text(renamed, theirs), None))
                    self.assertEqual(module.rename(text(), text(mine), "1.0.1", "1.0.2"), (text(renamed), None))

    def test_nothing_to_rename(self):
        head = HEAD + "## [Unreleased]\n\n"
        for name, entry in {
            "comment": code("# upgrade to 1.0.1"),
            "indented in a list item": code("# upgrade to 1.0.1", indent="  "),
            "setext": "```\n1.0.1\n=====\n```\n",
            "bold": "```\n**1.0.1**\n```\n",
        }.items():
            with self.subTest(name):
                self.assertEqual(module.rename(log(head=head), log(head=head + entry + "\n"), "1.0.1", "1.0.2"),
                                 (None, None))

    def test_a_fenced_heading_of_an_older_section_is_none(self):
        base = log() + "\n" + code("## [1.0.1]")
        head = log(section("1.0.1", "mine")) + "\n" + code("## [1.0.1]")
        expected = log(section("1.0.2", "mine")) + "\n" + code("## [1.0.1]")
        self.assertEqual(module.rename(base, head, "1.0.1", "1.0.2"), (expected, None))

    def test_a_backtick_line_with_backticks_behind_it_opens_nothing(self):
        mine = section("1.0.1", "```make``` works")
        self.assertEqual(module.rename(log(), log(mine), "1.0.1", "1.0.2"),
                         (log(section("1.0.2", "```make``` works")), None))

    def test_a_fence_in_a_list_item_ends_with_the_item(self):
        for name, entry in {
            "a heading in the item's fence": "- ```sh\n# install the package\n  ```",
            "closing fence not indented": "- ```sh\n  code\n```",
            "numbered, content below the text column": "10. ~~~\n  # install\n# more\n    ~~~",
        }.items():
            mine, theirs = section("1.0.1", "mine\n\n" + entry), section("1.0.1", "theirs")
            with self.subTest(name):
                for text, reason in (module.resolve(log(), log(mine), log(theirs), "1.0.0", "1.0.1", "1.0.1", "1.0.2"),
                                     module.rename(log(), log(mine), "1.0.1", "1.0.2")):
                    self.assertIsNone(text)
                    self.assertIn("not the merge base plus", reason)
        # without a closing fence the item's end closes the block, so what follows is read again
        lines = ["- ```\n", "  code\n", "\n", "## [1.0.0]\n"]
        self.assertEqual(module.fenced(lines), [True, True, True, False])

    def test_a_fence_below_a_list_marker(self):
        base = log()
        # closed by a fence indented up to three spaces more than the item's text: nothing below is hidden
        mine = section("1.0.1", "run\n\n  ```\n  make\n    ```")
        head = HEAD + "- run\n\n  ```\n  make\n    ```\n\n" + section("1.0.1", "mine") + OLD
        self.assertEqual(module.fenced(head.splitlines(True))[-1], False)
        self.assertEqual(module.rename(base, log(mine), "1.0.1", "1.0.2"),
                         (log(mine.replace("## [1.0.1]", "## [1.0.2]")), None))
        self.assertNotEqual(module.rename(base, head, "1.0.1", "1.0.2"), (None, None))
        # content in the first column ends the item and its fence: a real heading inside the section
        for name, entry in {"below a marker": "run\n\n  ```\n# install\n  ```",
                            "below a number": "a\n\n1. run\n   ~~~\n# install\n   ~~~"}.items():
            with self.subTest(name):
                text, reason = module.rename(base, log(section("1.0.1", entry)), "1.0.1", "1.0.2")
                self.assertIsNone(text)
                self.assertIn("not the merge base plus", reason)

    def test_the_lines_of_a_fence(self):
        for name, lines, wanted in (
                ("nested item", ["- a\n", "  - b\n", "\n", "    ```\n", "    # c\n", "    ```\n", "d\n"],
                 [False, False, False, True, True, True, False]),
                ("indented without a list", ["  ```\n", "# c\n", "  ```\n", "d\n"], [True, True, True, False]),
                ("after a list has ended", ["- a\n", "\n", "b\n", "\n", "  ```\n", "# c\n", "  ```\n"],
                 [False, False, False, False, True, True, True]),
                ("lazy line keeps the item", ["- a\n", "b\n", "  ```\n", "# c\n"], [False, False, True, False]),
                ("indented code", ["    ```\n", "d\n"], [False, False]),
                ("markers on one line", ["- - ```\n", "  ```\n", "# c\n"], [True, True, False]),
                ("empty item before a blank line", ["-\n", "\n", "  ```\n", "# c\n"], [False, False, True, True]),
                ("fence ended by its item", ["- ```\n", "text\n", "  ```\n", "## c\n"], [True, False, True, True]),
                ("after an indented heading", ["- a\n", "\n", "  # c\n", "b\n", "  ```\n", "## c\n"],
                 [False, False, False, False, True, True]),
                ("a break ends the list", ["- a\n", "* * *\n", "  ~~~\n", "# c\n"], [False, False, True, True]),
                ("after a heading behind a marker", ["- ## a\n", "b\n", "  ```\n", "# c\n"],
                 [False, False, True, True]),
                ("a number that does not interrupt", ["a:\n", "2. ```sh\n", "```\n", "## c\n"],
                 [False, False, True, True]),
                ("thematic break", ["* * *\n", "  ```\n", "# c\n"], [False, True, True])):
            with self.subTest(name):
                self.assertEqual(module.fenced(lines), wanted)

    def test_nothing_found_but_a_fence_is_open(self):
        # the lone fence line of the comment is read as a fence and hides the PR's section
        above = "<!--\n```\n-->\n\n"
        head = HEAD + above
        text, reason = module.rename(log(head=head), log(section("1.0.1", "mine"), head=head), "1.0.1", "1.0.2")
        self.assertIsNone(text)
        self.assertIn("a code fence is open", reason)

    def test_refused_unclosed_fence(self):
        mine, theirs = section("1.0.1", "mine\n\n```\ncode"), section("1.0.1", "theirs")
        for name, ancestor, ours, other in (
                ("above a section", log(), log(mine), log(theirs)),
                ("at the end", HEAD, HEAD + mine, HEAD + theirs)):
            with self.subTest(name):
                for text, reason in (module.resolve(ancestor, ours, other, "1.0.0", "1.0.1", "1.0.1", "1.0.2"),
                                     module.rename(ancestor, ours, "1.0.1", "1.0.2")):
                    self.assertIsNone(text)
                    self.assertIn("not the merge base plus", reason)


class CommandLine(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

    def git(self, *args, expect=0):
        done = subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, expect, done.stderr)

    def commit(self, text):
        (self.root / "CHANGELOG.md").write_text(text)
        self.git("add", "CHANGELOG.md")
        self.git("commit", "-q", "-m", "c")

    def conflict(self, mine, theirs):
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.commit(log())
        self.git("checkout", "-q", "-b", "pr")
        self.commit(mine)
        self.git("checkout", "-q", "main")
        self.commit(theirs)
        self.git("checkout", "-q", "pr")
        self.git("merge", "--no-ff", "--no-commit", "main", expect=1)
        return (self.root / "CHANGELOG.md").read_text()

    def run_script(self, *options, pr="1.0.1"):
        return subprocess.run([sys.executable, str(SCRIPT), *options, "CHANGELOG.md",
                               "1.0.0", pr, "1.0.1", "1.0.2"],
                              cwd=self.root, env=self.env, capture_output=True, text=True)

    def test_check_then_write(self):
        conflicted = self.conflict(log(section("1.0.1", "mine")), log(section("1.0.1", "theirs")))
        line = "RESOLVED\tCHANGELOG.md\t1.0.1\t1.0.1\t1.0.2\n"
        done = self.run_script("--check")
        self.assertEqual((done.returncode, done.stdout), (0, line))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), conflicted)
        done = self.run_script()
        self.assertEqual((done.returncode, done.stdout), (0, line))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(),
                         log(section("1.0.2", "mine"), section("1.0.1", "theirs")))

    def test_refused_leaves_the_file(self):
        conflicted = self.conflict(log(section("1.0.1", "mine")).replace("- old", "- mine"),
                                   log(section("1.0.1", "theirs")))
        done = self.run_script()
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stdout.startswith("REFUSED\tCHANGELOG.md\t"), done.stdout)
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), conflicted)

    def test_a_minor_bump_of_the_pr_leaves_the_file(self):
        conflicted = self.conflict(log(section("1.1.0", "mine")), log(section("1.0.1", "theirs")))
        done = self.run_script(pr="1.1.0")
        self.assertEqual((done.returncode, done.stdout),
                         (1, "REFUSED\tCHANGELOG.md\tthe PR's version 1.1.0 is not a patch bump of 1.0.0\n"))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), conflicted)

    def merged(self, mine):
        """A `pr` branch that holds `main` and, where given, its own change of the changelog."""
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.commit(log())
        self.git("checkout", "-q", "-b", "pr")
        if mine:
            self.commit(mine)

    def run_rename(self, *options):
        done = subprocess.run([sys.executable, str(SCRIPT), "--rename", *options, "CHANGELOG.md",
                               "main", "1.0.1", "1.0.2"],
                              cwd=self.root, env=self.env, capture_output=True, text=True)
        return done.returncode, done.stdout

    def test_rename_check_then_write(self):
        mine = log(section("1.0.1", "mine"))
        self.merged(mine)
        line = "RENAMED\tCHANGELOG.md\t1.0.1\t1.0.2\n"
        self.assertEqual(self.run_rename("--check"), (0, line))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), mine)
        self.assertEqual(self.run_rename(), (0, line))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), log(section("1.0.2", "mine")))

    def test_rename_unchanged(self):
        self.merged(None)
        self.assertEqual(self.run_rename(), (0, "UNCHANGED\tCHANGELOG.md\n"))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), log())

    def test_rename_refuses_an_edited_file(self):
        self.merged(log(section("1.0.1", "mine")))
        edited = log(section("1.0.1", "mine"), section("0.9.9", "script"))
        (self.root / "CHANGELOG.md").write_text(edited)
        self.assert_refused("the working tree differs from HEAD")
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), edited)

    def assert_refused(self, wanted):
        code, out = self.run_rename()
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("REFUSED\tCHANGELOG.md\t"), out)
        self.assertIn(wanted, out)

    def test_rename_unchanged_with_an_edited_file(self):
        self.merged(None)
        edited = log(section("1.0.2", "script"))
        (self.root / "CHANGELOG.md").write_text(edited)
        self.assertEqual(self.run_rename(), (0, "UNCHANGED\tCHANGELOG.md\n"))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), edited)

    def test_rename_refuses_a_file_the_base_lacks(self):
        self.merged(None)
        self.git("checkout", "-q", "main")
        self.git("rm", "-q", "CHANGELOG.md")
        self.git("commit", "-q", "-m", "r")
        self.git("checkout", "-q", "pr")
        self.assert_refused("the file on the base cannot be read")

    def test_rename_refuses_a_file_head_lacks(self):
        self.merged(None)
        self.git("rm", "-q", "CHANGELOG.md")
        self.git("commit", "-q", "-m", "r")
        self.assert_refused("the file on HEAD cannot be read")

    def test_rename_refuses_a_file_that_is_not_utf_8(self):
        self.merged(None)
        (self.root / "CHANGELOG.md").write_bytes(b"\xff\n")
        self.git("commit", "-q", "-a", "-m", "b")
        self.assert_refused("the file on HEAD is not UTF-8")


    def version_conflict(self, mine, theirs):
        """An unfinished merge of `main` into `pr` in which the version file conflicts, the changelog not."""
        def write(version, changelog=None):
            (self.root / "version.txt").write_text(version + "\n")
            if changelog is not None:
                (self.root / "CHANGELOG.md").write_text(changelog)
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "c")

        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        write("1.0.0", log(tail=refs("1.0.0")))
        self.git("checkout", "-q", "-b", "pr")
        write("1.0.1", mine)
        self.git("checkout", "-q", "main")
        write("1.0.2", theirs)
        self.git("checkout", "-q", "pr")
        self.git("merge", "--no-ff", "--no-commit", "main", expect=1)
        unmerged = subprocess.run(["git", "diff", "--name-only", "--diff-filter=U"], cwd=self.root,
                                  env=self.env, capture_output=True, text=True).stdout
        self.assertEqual(unmerged, "version.txt\n")
        return (self.root / "CHANGELOG.md").read_text()

    def run_merge_rename(self, *options):
        done = subprocess.run([sys.executable, str(SCRIPT), "--rename", *options, "CHANGELOG.md",
                               "main", "1.0.1", "1.0.3", "1.0.2"],
                              cwd=self.root, env=self.env, capture_output=True, text=True)
        return done.returncode, done.stdout

    def test_rename_during_a_merge(self):
        mine = log(section("1.0.1", "mine"), tail=refs("1.0.1", ("1.0.0", "1.0.1")))
        self.assertEqual(self.version_conflict(mine, None), mine)
        line = "RENAMED\tCHANGELOG.md\t1.0.1\t1.0.3\n"
        self.assertEqual(self.run_merge_rename("--check"), (0, line))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), mine)
        self.assertEqual(self.run_merge_rename(), (0, line))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(),
                         log(section("1.0.3", "mine"), tail=refs("1.0.3", ("1.0.2", "1.0.3"))))

    def test_rename_during_a_merge_refuses_a_merged_changelog(self):
        mine = log(section("1.0.1", "mine"), tail=refs("1.0.1", ("1.0.0", "1.0.1")))
        theirs = log(tail=refs("1.0.0")).replace("- old", "- older")
        merged = self.version_conflict(mine, theirs)
        self.assertNotIn(merged, (mine, theirs))
        code, out = self.run_merge_rename()
        self.assertEqual(code, 1)
        self.assertIn("REFUSED\tCHANGELOG.md\t", out)
        self.assertIn("not the merge base plus one new section", out)
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), merged)

    def test_rename_during_a_merge_refuses_an_edited_file(self):
        mine = log(section("1.0.1", "mine"), tail=refs("1.0.1", ("1.0.0", "1.0.1")))
        self.version_conflict(mine, None)
        edited = mine.replace("- old", "- edited")
        (self.root / "CHANGELOG.md").write_text(edited)
        code, out = self.run_merge_rename()
        self.assertEqual(code, 1)
        self.assertIn("the working tree differs from HEAD", out)
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), edited)

    def test_rename_during_a_merge_without_a_section(self):
        merged = self.version_conflict(None, None)
        self.assertEqual(self.run_merge_rename(), (0, "UNCHANGED\tCHANGELOG.md\n"))
        self.assertEqual((self.root / "CHANGELOG.md").read_text(), merged)


if __name__ == "__main__":
    unittest.main()
