import os
import pwd
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIFECYCLE = (
    "create-plan",
    "verify-plan",
    "implement",
    "verify-implementation",
    "review-codebase",
    "finalise-plan",
)


def script() -> Path:
    for relative in (
        "scripts/dev/profile-skills.py",
        "templates/public-release/v1-overlays/scripts/dev/profile-skills.py",
    ):
        if (ROOT / relative).is_file():
            return ROOT / relative
    raise FileNotFoundError("profile-skills.py is in neither the root nor the hub overlay path")


def listing(path: Path) -> list[str]:
    return sorted(
        os.path.relpath(os.path.join(directory, name), path)
        for directory, names, files in os.walk(path)
        for name in [*names, *files]
    )


class ProfileSkillsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.profile = self.base / "profile"
        self.profile.mkdir()
        self.work = self.base / "work"
        self.work.mkdir()

    def run_script(self, home: str | None, cwd: Path | None = None):
        environment = {key: value for key, value in os.environ.items() if key != "HOME"}
        if home is not None:
            environment["HOME"] = home
        return subprocess.run(
            [sys.executable, str(script())],
            cwd=cwd or self.work,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_links_skills_clients_and_scout_into_the_profile(self):
        result = self.run_script(str(self.profile))
        self.assertEqual(result.returncode, 0, result.stderr)
        shared = self.profile / ".agents" / "skills"
        names = sorted(path.name for path in (ROOT / "global-skills").iterdir() if path.is_dir())
        self.assertTrue(set(LIFECYCLE) <= set(names))
        for name in names:
            link = shared / name
            self.assertTrue(link.is_symlink(), name)
            self.assertEqual(link.readlink(), ROOT / "global-skills" / name)
            self.assertTrue((link / "SKILL.md").is_file(), name)
        self.assertEqual(sorted(path.name for path in shared.iterdir()), names)
        for client in (
            self.profile / ".claude" / "skills",
            self.profile / ".gemini" / "config" / "skills",
        ):
            self.assertTrue(client.is_symlink(), client)
            self.assertEqual(client.readlink(), shared)
        scout = self.profile / ".claude" / "agents" / "codebase-scout.md"
        self.assertTrue(scout.is_symlink())
        self.assertEqual(scout.readlink(), ROOT / "subagents" / "codebase-scout.md")

    def test_rerun_changes_nothing_and_a_foreign_path_is_refused(self):
        self.assertEqual(self.run_script(str(self.profile)).returncode, 0)
        before = listing(self.profile)
        again = self.run_script(str(self.profile))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("0 link(s) changed", again.stdout)
        self.assertEqual(listing(self.profile), before)
        other = self.base / "other"
        (other / ".claude" / "skills").mkdir(parents=True)
        refused = self.run_script(str(other))
        self.assertEqual(refused.returncode, 1)
        self.assertIn("not a link", refused.stderr)

    def test_writes_nothing_outside_the_profile(self):
        sentinel = self.base / "sentinel.txt"
        sentinel.write_text("unchanged\n", encoding="utf-8")
        outside = listing(self.base)
        clone = {name: listing(ROOT / name) for name in ("global-skills", "subagents")}
        self.assertEqual(self.run_script(str(self.profile)).returncode, 0)
        self.assertEqual(
            [name for name in listing(self.base) if not name.startswith("profile")],
            [name for name in outside if not name.startswith("profile")],
        )
        self.assertEqual(listing(self.work), [])
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged\n")
        self.assertEqual(clone, {name: listing(ROOT / name) for name in clone})

    def test_refuses_the_accounts_real_home_directory(self):
        real = pwd.getpwuid(os.getuid()).pw_dir
        before = sorted(os.listdir(real))
        result = self.run_script(real)
        self.assertEqual(result.returncode, 1)
        self.assertIn("real home directory", result.stderr)
        self.assertEqual(sorted(os.listdir(real)), before)
        alias = self.base / "alias"
        alias.symlink_to(real)
        self.assertEqual(self.run_script(str(alias)).returncode, 1)
        self.assertEqual(sorted(os.listdir(real)), before)

    def test_refuses_an_unset_or_relative_home(self):
        for home in (None, "", "relative/profile"):
            with self.subTest(home=home):
                result = self.run_script(home)
                self.assertEqual(result.returncode, 1)
                self.assertIn("HOME must be an absolute path", result.stderr)
        self.assertEqual(listing(self.work), [])


if __name__ == "__main__":
    unittest.main()
