"""Exercise the registered inventory against pinned Git blobs."""

import json
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import records_inventory


class InventoryTests(unittest.TestCase):
    def test_batch_framing_errors_are_reported(self):
        oid = "a" * 40
        child = Mock()
        child.stdin = io.BytesIO()
        child.stdout = io.BytesIO(f"{oid} blob 12\nshort".encode())
        child.poll.return_value = 0
        with (
            patch.object(
                records_inventory,
                "git",
                side_effect=[b"revision\n", f"100644 blob {oid}\tfile.txt\0".encode()],
            ),
            patch.object(records_inventory.subprocess, "Popen", return_value=child),
        ):
            with self.assertRaisesRegex(ValueError, "git cat-file: truncated blob"):
                list(records_inventory.inventory(Path("/fixture")))

    def test_all_pinned_utf8_text_and_exclusions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()

            def git(*args):
                return subprocess.run(
                    ["git", *args], cwd=root, check=True, capture_output=True, text=True
                ).stdout.strip()

            git("init", "-b", "main")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            (root / "settings.toml").write_text("# Configuration\nTODO toml\n")
            (root / "extensionless").write_text("FIXME extensionless\n")
            (root / "control.txt").write_text("# Control\nTODO pinned\n")
            (root / "nul.txt").write_bytes(b"TODO hidden\0data")
            (root / "invalid.txt").write_bytes(b"TODO hidden\xff")
            (root / "vendor").mkdir()
            (root / "vendor/ignored.txt").write_text("TODO excluded\n")
            (root / "link.txt").symlink_to("control.txt")
            git("add", ".")
            git("commit", "-m", "pinned text")
            revision = git("rev-parse", "HEAD")
            (root / "control.txt").write_text("TODO working tree\n")
            (root / "staged.txt").write_text("TODO staged only\n")
            git("add", "staged.txt")
            (root / "untracked.txt").write_text("TODO untracked\n")
            source = Path(__file__).resolve().parents[3]
            shutil.copytree(source / "global-skills", root / "global-skills")
            shutil.copyfile(source / "package.json", root / "package.json")
            result = subprocess.run(
                ["bun", "run", "plans:records", "inventory"],
                cwd=root,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(
                {row["path"] for row in rows}, {"settings.toml", "extensionless", "control.txt"}
            )
            self.assertTrue(all(row["revision"] == revision for row in rows))
            by_path = {row["path"]: row for row in rows}
            self.assertEqual(
                (by_path["settings.toml"]["line"], by_path["settings.toml"]["section"]),
                (2, "Configuration"),
            )
            self.assertEqual(by_path["extensionless"]["line"], 1)
            self.assertEqual(by_path["control.txt"]["text"], "TODO pinned")


if __name__ == "__main__":
    unittest.main()
