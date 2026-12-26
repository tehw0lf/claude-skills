"""Tests of saved-change.py: the finished change is saved outside the checkout and applied to a later base.

The script runs as a program in throwaway repositories. HOME and XDG_STATE_HOME point into a temporary directory and
the Git configuration of the machine is not read. No network and no `gh`; needs `git` on PATH. Run from the
repository root: python3 -m unittest discover -s tests
"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "work-issue" / "skills" / "work-issue" / "scripts" / "saved-change.py"

REF = "Owner/Repo#7"
BINARY = bytes(range(256)) * 4


class SavedChangeCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        self.repo = self.dir / "repo"
        self.state = self.dir / "state"
        self.patch = self.state / "work-issue" / "saved-changes" / "owner" / "repo" / "7.patch"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(
            HOME=str(self.dir), XDG_STATE_HOME=str(self.state), XDG_CONFIG_HOME=str(self.dir / "config"),
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.dir / "gitconfig"), LC_ALL="C",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("modified.txt", "one\ntwo\nthree\n")
        self.write("deleted.txt", "gone\n")
        self.write("version.json", '{\n  "name": "x",\n  "version": "1.0.0"\n}\n')
        self.commit("base")

    def git(self, *args, check=True):
        done = subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True)
        if check:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def clean_up(self):
        self.git("reset", "--hard", "-q")
        self.git("clean", "-fdq")

    def status(self):
        return self.git("status", "--porcelain", "--untracked-files=all").decode()

    def run_script(self, *args, cwd=None, env=None):
        done = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo, env=env or self.env, capture_output=True,
        )
        return done.returncode, done.stdout.decode(), done.stderr.decode()

    def save(self, plan=100):
        code, output, error = self.run_script("save", REF, "--plan", str(plan))
        self.assertEqual(code, 0, error)
        return output.splitlines()

    def apply(self, plan=100, cwd=None):
        code, output, error = self.run_script("apply", REF, "--plan", str(plan), cwd=cwd)
        self.assertEqual(code, 0, error)
        return output.splitlines()


class RoundTripTest(SavedChangeCase):
    FILES = ["FILE deleted.txt", "FILE modified.txt", "FILE new.bin", "FILE sub/with space.txt"]

    def change(self):
        self.write("modified.txt", "one\nTWO\nthree\n")
        (self.repo / "deleted.txt").unlink()
        self.write("new.bin", BINARY)
        self.write("sub/with space.txt", "new\n")
        self.git("add", "-A")

    def check_applied(self):
        self.assertEqual((self.repo / "modified.txt").read_text(), "one\nTWO\nthree\n")
        self.assertFalse((self.repo / "deleted.txt").exists())
        self.assertEqual((self.repo / "new.bin").read_bytes(), BINARY)
        self.assertEqual((self.repo / "sub" / "with space.txt").read_text(), "new\n")

    def test_round_trip(self):
        self.change()
        self.assertEqual(self.save(), [f"SAVED {self.patch}", *self.FILES])
        self.clean_up()
        self.assertEqual(self.apply(), [f"APPLIED {self.patch}", *self.FILES])
        self.check_applied()
        self.assertEqual(self.git("diff", "--cached"), b"", "the index is left alone")
        self.assertTrue(self.patch.exists(), "apply keeps the file")

    def test_apply_from_a_subdirectory(self):
        self.change()
        self.save()
        self.clean_up()
        (self.repo / "other").mkdir()
        self.assertEqual(self.apply(cwd=self.repo / "other")[0], f"APPLIED {self.patch}")
        self.check_applied()

    def test_user_configuration_does_not_change_the_format(self):
        (self.dir / "gitconfig").write_text(
            "[diff]\n\tnoprefix = true\n\tmnemonicPrefix = true\n\tcontext = 0\n\trenames = copies\n"
            "[color]\n\tui = always\n[apply]\n\twhitespace = error\n"
        )
        self.change()
        self.save()
        self.clean_up()
        self.assertEqual(self.apply()[0], f"APPLIED {self.patch}")
        self.check_applied()

    def test_paths_are_printed_as_git_prints_them(self):
        self.write("ü.txt", "x\n")
        self.write('a"b.txt', "x\n")
        self.git("add", "-A")
        files = ['FILE "a\\"b.txt"', "FILE ü.txt"]
        self.assertEqual(self.save()[1:], files)
        self.clean_up()
        self.assertEqual(self.apply()[1:], files)


class BaseFailureSequenceTest(SavedChangeCase):
    def test_saved_without_the_bump_applies_after_the_default_branch_bumped_the_same_version(self):
        version = (self.repo / "version.json").read_text()
        self.write("modified.txt", "one\nTWO\nthree\n")
        before = self.git("stash", "create").decode().strip()
        self.write("version.json", version.replace("1.0.0", "1.0.1"))
        after = self.git("stash", "create").decode().strip()
        bump = self.dir / "bump.patch"
        bump.write_bytes(self.git("diff", "--binary", before, after))
        self.git("add", "--", "modified.txt", "version.json")
        self.git("apply", "--cached", "-R", str(bump))
        self.assertEqual(self.save()[1:], ["FILE modified.txt"])
        self.clean_up()

        self.write("version.json", version.replace("1.0.0", "1.0.1"))
        self.write("fixed.txt", "fixed\n")
        self.commit("fix of the default branch, with a bump")
        self.assertEqual(self.apply()[0], f"APPLIED {self.patch}")
        self.assertEqual(self.status(), " M modified.txt\n")


class NotAppliedTest(SavedChangeCase):
    def saved(self):
        self.write("modified.txt", "one\nTWO\nthree\n")
        self.write("new.txt", "new\n")
        self.git("add", "-A")
        self.save()
        self.clean_up()

    def test_conflict_changes_nothing(self):
        self.saved()
        self.write("modified.txt", "one\nzwei\nthree\n")
        self.commit("moved")
        lines = self.apply()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("REFUSED "), lines)
        self.assertIn("modified.txt", lines[0])
        self.assertEqual(self.status(), "", "not even the new file")

    def test_write_that_fails_half_way_is_undone(self):
        # git finds no conflict here, rewrites modified.txt and then cannot create sub/new.txt: `sub` is a file
        self.write("modified.txt", "one\nTWO\nthree\n")
        (self.repo / "deleted.txt").unlink()
        self.write("added/new.txt", "new\n")
        self.write("sub/new.txt", "new\n")
        self.git("add", "-A")
        self.save()
        self.clean_up()
        self.write("sub", "a file\n")
        self.commit("moved")
        self.write("modified.txt", "one\ntwo\nthree\nedited before the call\n")
        lines = self.apply()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("REFUSED "), lines)
        self.assertIn("sub/new.txt", lines[0])
        self.assertEqual(self.status(), " M modified.txt\n")
        self.assertEqual((self.repo / "modified.txt").read_text(), "one\ntwo\nthree\nedited before the call\n")
        self.assertEqual((self.repo / "deleted.txt").read_text(), "gone\n")
        self.assertFalse((self.repo / "added").exists())

    def test_failed_write_after_a_link_became_a_directory_is_undone(self):
        # the link's target holds files of the same names, so the names below the link are read through it
        self.write("real/x", "x\n")
        self.write("real/sub/y", "y\n")
        self.write("keep", "keep\n")
        os.symlink("real", self.repo / "link")
        self.commit("a link")
        (self.repo / "link").unlink()
        self.write("link/x", "new x\n")
        self.write("link/sub/y", "new y\n")
        self.write("keep", "kept\n")
        self.write("zz/new", "new\n")
        self.git("add", "-A")
        self.save()
        self.clean_up()
        self.write("zz", "a file\n")
        self.commit("moved")
        lines = self.apply()
        self.assertTrue(lines[0].startswith("REFUSED "), lines)
        self.assertEqual(self.status(), "")
        self.assertEqual(os.readlink(self.repo / "link"), "real")
        self.assertEqual((self.repo / "real" / "x").read_text(), "x\n")
        self.assertEqual((self.repo / "real" / "sub" / "y").read_text(), "y\n")
        self.assertEqual((self.repo / "keep").read_text(), "keep\n")

    def test_failed_write_after_a_directory_became_a_file_is_undone(self):
        self.write("d/a", "a\n")
        self.write("keep", "keep\n")
        self.commit("a directory")
        (self.repo / "d" / "a").unlink()
        (self.repo / "d").rmdir()
        self.write("d", "now a file\n")
        self.write("keep", "kept\n")
        self.write("zz/new", "new\n")
        self.git("add", "-A")
        self.save()
        self.clean_up()
        self.write("zz", "a file\n")
        self.commit("moved")
        lines = self.apply()
        self.assertTrue(lines[0].startswith("REFUSED "), lines)
        self.assertEqual(self.status(), "")
        self.assertEqual((self.repo / "d" / "a").read_text(), "a\n")
        self.assertEqual((self.repo / "keep").read_text(), "keep\n")

    def test_no_file(self):
        self.assertEqual(self.apply(), ["NONE missing"])
        self.assertEqual(self.status(), "")

    def test_file_of_another_plan(self):
        self.saved()
        self.assertEqual(self.apply(plan=101), ["NONE other-plan"])
        self.assertEqual(self.status(), "")

    def test_bad_header(self):
        self.saved()
        self.patch.write_text("diff --git a/x b/x\n")
        code, output, error = self.run_script("apply", REF, "--plan", "100")
        self.assertEqual((code, output), (1, ""))
        self.assertIn("header", error)


class SaveAndDropTest(SavedChangeCase):
    def test_second_save_replaces_the_first_and_an_empty_one_keeps_it(self):
        self.write("modified.txt", "first\n")
        self.git("add", "-A")
        self.save(100)
        self.write("modified.txt", "second\n")
        self.git("add", "-A")
        self.save(101)
        kept = self.patch.read_bytes()
        self.assertIn(b"+second\n", kept)
        self.assertNotIn(b"+first\n", kept)

        self.clean_up()
        self.write("modified.txt", "not staged\n")
        code, output, error = self.run_script("save", REF, "--plan", "102")
        self.assertEqual((code, output), (1, ""))
        self.assertIn("nothing is staged", error)
        self.assertEqual(self.patch.read_bytes(), kept)
        self.assertEqual(os.listdir(self.patch.parent), ["7.patch"])

    def test_header(self):
        self.write("modified.txt", "x\n")
        self.git("add", "-A")
        self.save(100)
        head = self.git("rev-parse", "HEAD").decode().strip()
        self.assertEqual(
            self.patch.read_text().split("\n")[:4], ["work-issue-saved-change", "plan 100", f"base {head}", ""],
        )

    def test_modes(self):
        self.write("modified.txt", "x\n")
        self.git("add", "-A")
        old = os.umask(0o022)
        try:
            self.save()
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(self.patch.stat().st_mode), 0o600)
        for directory in list(self.patch.parents)[:4]:
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700, directory)
        self.assertEqual(self.patch.parents[3], self.state / "work-issue")

    def test_state_directory_that_is_not_absolute_is_ignored(self):
        self.write("modified.txt", "x\n")
        self.git("add", "-A")
        env = dict(self.env, XDG_STATE_HOME="relative")
        code, output, error = self.run_script("save", REF, "--plan", "100", env=env)
        self.assertEqual(code, 0, error)
        path = self.dir / ".local" / "state" / "work-issue" / "saved-changes" / "owner" / "repo" / "7.patch"
        self.assertEqual(output.splitlines()[0], f"SAVED {path}")
        self.assertFalse((self.repo / "relative").exists())

    def test_drop(self):
        self.write("modified.txt", "x\n")
        self.git("add", "-A")
        self.save()
        self.assertEqual(self.run_script("drop", REF)[:2], (0, f"DROPPED {self.patch}\n"))
        self.assertFalse(self.patch.exists())
        self.assertEqual(self.run_script("drop", REF)[:2], (0, "NONE missing\n"))

    def test_owner_with_an_underscore(self):
        # issue-context.py and has-work.py accept it, so the change of such an issue has to be saved too
        self.write("modified.txt", "x\n")
        self.git("add", "-A")
        code, output, error = self.run_script("save", "Octo_Corp/r#1", "--plan", "100")
        self.assertEqual(code, 0, error)
        path = self.state / "work-issue" / "saved-changes" / "octo_corp" / "r" / "1.patch"
        self.assertEqual(output.splitlines()[0], f"SAVED {path}")

    def test_outside_a_checkout(self):
        outside = self.dir / "outside"
        outside.mkdir()
        env = dict(self.env, GIT_CEILING_DIRECTORIES=str(self.dir))
        for command in ("save", "apply"):
            with self.subTest(command):
                code, output, error = self.run_script(command, REF, "--plan", "100", cwd=outside, env=env)
                self.assertEqual((code, output), (1, ""))
                self.assertTrue(error)

    def test_bad_arguments(self):
        references = (
            "../x#1", "x/..#1", "x/.#1", "o/r", "o/r#0", "o/r#x", "o/r/s#1", "o#1", "/r#1", "o/#1", ".o/r#1", "o/r#1\n",
        )
        for ref in references:
            with self.subTest(ref):
                code, output, _error = self.run_script("drop", ref)
                self.assertEqual((code, output), (2, ""))
        for plan in ("-", "1a", "0", ""):
            with self.subTest(plan=plan):
                self.assertEqual(self.run_script("apply", REF, f"--plan={plan}")[:2], (2, ""))
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
