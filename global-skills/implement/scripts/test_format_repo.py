"""Offline tests for formatter selection, safety, and CLI behaviour."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("format_repo.py").resolve()
spec = importlib.util.spec_from_file_location("format_repo", SCRIPT)
formatter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(formatter)


class FormatRepoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "calls"
        for name in ("prettier", "dprint", "ruff", "zig"):
            stub = self.bin / name
            stub.write_text(
                '#!/bin/sh\nprintf \'%s\\n\' "$(basename "$0") $*" >> "$FORMAT_LOG"\nexit ${FORMAT_EXIT:-0}\n'
            )
            stub.chmod(0o755)
        self.env = patch.dict(
            os.environ,
            {"PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "FORMAT_LOG": str(self.log)},
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def file(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_partition_and_write_check_flags(self):
        for name in (".prettierrc", "dprint.json", "ruff.toml", "a.js", "a.md", "a.py", "a.zig"):
            self.file(name)
        self.assertEqual(
            formatter.run_paths(self.root, ["a.js", "a.md", "a.py", "a.zig"], False), (True, "")
        )
        calls = self.log.read_text()
        self.assertIn("prettier --write -- a.js", calls)
        self.assertNotIn("--ignore-path", calls)
        self.assertIn(
            "dprint fmt --config dprint.json --incremental=false --allow-no-files -- a.md", calls
        )
        self.assertIn("ruff format --force-exclude -- a.py", calls)
        self.assertIn("zig fmt a.zig", calls)
        self.assertTrue(formatter.check_paths(self.root, ["a.js", "a.md", "a.py", "a.zig"])[0])
        calls = self.log.read_text()
        self.assertIn("prettier --check", calls)
        self.assertIn("dprint check", calls)
        self.assertIn("ruff format --force-exclude --check", calls)
        self.assertIn("zig fmt --check", calls)
        with patch.dict(os.environ, {"FORMAT_EXIT": "1"}):
            self.assertFalse(formatter.check_paths(self.root, ["a.py"])[0])

    def test_archive_only_and_unconfigured(self):
        self.file("specification/plans/archive/a.md")
        self.assertTrue(formatter.check_paths(self.root, ["specification/plans/archive/a.md"])[0])
        self.assertFalse(self.log.exists())
        self.file("dprint.json")
        self.assertTrue(formatter.check_paths(self.root, ["specification/plans/archive/a.md"])[0])
        self.assertIn("--allow-no-files", self.log.read_text())

    def test_paths_symlink_and_missing_binary(self):
        self.file(".prettierrc")
        self.file("a.js")
        (self.root / "CLAUDE.md").symlink_to("a.js")
        self.assertTrue(formatter.check_paths(self.root, ["CLAUDE.md"])[0])
        for path in ("../x", "/tmp/x"):
            with self.subTest(path=path):
                self.assertFalse(formatter.check_paths(self.root, [path])[0])
        with patch.object(formatter, "prettier_binary", return_value=None):
            ok, detail = formatter.check_paths(self.root, ["a.js"])
            self.assertFalse(ok)
            self.assertIn("prettier not found", detail)

    def test_cli_tracked_symlink_and_primary_binary(self):
        self.file(".prettierrc")
        self.file("a.js")
        (self.root / "CLAUDE.md").symlink_to("a.js")
        primary = self.root / "node_modules/.bin/prettier"
        primary.parent.mkdir(parents=True)
        primary.symlink_to(self.bin / "prettier")
        subprocess.run(
            ["git", "add", ".prettierrc", "a.js", "CLAUDE.md"], cwd=self.root, check=True
        )
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--check"], cwd=self.root, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(formatter.prettier_binary(self.root)).resolve(), primary.resolve())
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "-qm",
                "seed",
            ],
            cwd=self.root,
            check=True,
        )
        linked = self.root / "linked"
        subprocess.run(
            ["git", "worktree", "add", "--detach", str(linked), "HEAD"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        self.assertEqual(Path(formatter.prettier_binary(linked)).resolve(), primary.resolve())
        self.assertNotIn("CLAUDE.md", self.log.read_text())
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--write", "--paths", "../x"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--write", "--paths", "-x.zig"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--write", "--paths", "*.js"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)

    def test_leading_dash_and_ignored_zig(self):
        self.file(".gitignore", "ignored.zig\n")
        self.file("ignored.zig")
        self.file("-tracked.zig")
        subprocess.run(["git", "add", "--", "-tracked.zig"], cwd=self.root, check=True)
        self.assertTrue(formatter.check_paths(self.root, ["-tracked.zig", "ignored.zig"])[0])
        self.assertIn("zig fmt --check ./-tracked.zig", self.log.read_text())
        self.assertNotIn("ignored.zig", self.log.read_text())

    def test_colon_path_is_literal_and_real_ignored_path_is_skipped(self):
        self.file(".gitignore", "node_modules/\n")
        self.file("dprint.json")
        self.file(":(glob)note.md", "content\n")
        self.file("node_modules/ignored.md", "ignored\n")
        ok, detail = formatter.check_paths(self.root, [":(glob)note.md", "node_modules/ignored.md"])
        self.assertTrue(ok, detail)
        calls = self.log.read_text()
        self.assertIn(":(glob)note.md", calls)
        self.assertNotIn("node_modules/ignored.md", calls)


class GuidanceTests(unittest.TestCase):
    def test_permissions_and_guidance(self):
        root = SCRIPT.parents[3]
        denies = {
            "Bash(git commit --no-verify)",
            "Bash(git commit *--no-verify*)",
            "Bash(git commit -n)",
            "Bash(git commit -n *)",
            "Bash(git commit * -n)",
            "Bash(git commit * -n *)",
        }
        for name in (
            ".claude/settings.json",
            "templates/claude-settings-web-ml.json",
            "templates/claude-settings-samata-ml.json",
        ):
            settings = json.loads((root / name).read_text())
            self.assertTrue(denies.issubset(settings["permissions"]["deny"]))
        self.assertNotIn("format:files", (root / "AGENTS.md").read_text())
        self.assertNotIn("format:files", (root / "global-skills/implement/SKILL.md").read_text())
        samata = (root / "templates/samata-ml-AGENTS.md").read_text()
        self.assertNotIn("format:check", samata)
        self.assertNotIn("Run `bun run format", samata)
        self.assertNotIn("format:check", (root / "templates/agent-permissions.md").read_text())
        for name in (".editorconfig", ".prettierignore", "dprint.json"):
            self.assertEqual(
                (root / "templates/formatting" / name).read_bytes(), (root / name).read_bytes()
            )


if __name__ == "__main__":
    unittest.main()
