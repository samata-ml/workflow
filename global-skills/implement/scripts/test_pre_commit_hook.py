"""Exercise the self-contained hook in disposable Git repositories."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".githooks/pre-commit"
STUB = """#!{python}
import json, os, pathlib, sys
tool = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["HOOK_LOG"], "a") as log:
    log.write(tool + " " + " ".join(args) + "\\n")
if "--file-info" in args:
    print(json.dumps({{"ignored": "excluded" in args[-1], "inferredParser": None if "excluded" in args[-1] else "babel"}}))
elif "output-file-paths" in args:
    print("\\n".join(str(p.resolve()) for p in pathlib.Path('.').rglob('*.md') if 'archive' not in str(p) and 'excluded' not in str(p)))
elif "--stdin" in args or "--stdin-filepath" in args or "--stdin-filename" in args:
    data = sys.stdin.buffer.read()
    path = args[args.index('--stdin-filename') + 1] if '--stdin-filename' in args else ''
    sys.stdout.buffer.write(data if 'excluded' in path else data.replace(b'raw', b'formatted'))
else:
    paths = args[args.index('--') + 1:] if '--' in args else args[1:]
    for name in paths:
        p = pathlib.Path(name)
        if p.is_file() and 'archive' not in str(p) and 'excluded' not in str(p):
            p.write_bytes(p.read_bytes().replace(b'raw', b'formatted'))
"""


class HookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for tool in ("prettier", "dprint", "ruff", "zig"):
            path = self.bin / tool
            path.write_text(STUB.format(python=sys.executable))
            path.chmod(0o755)
        self.env = os.environ.copy()
        self.env.update(
            PATH=str(self.bin) + os.pathsep + self.env["PATH"], HOOK_LOG=str(self.root / "log")
        )
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.write(".prettierrc", "{}")
        self.write("dprint.json", "{}")
        self.write("ruff.toml", "")
        self.write("deleted.py", "seed\n")
        self.write(".gitignore", "node_modules/\n")
        (self.repo / ".githooks").mkdir()
        shutil.copy2(HOOK, self.repo / ".githooks/pre-commit")
        self.git(
            "add",
            "--",
            ".prettierrc",
            "dprint.json",
            "ruff.toml",
            ".gitignore",
            ".githooks/pre-commit",
            "deleted.py",
        )
        self.git("commit", "-qm", "seed")
        self.git("config", "core.hooksPath", ".githooks")

    def git(self, *args, cwd=None, check=True):
        return subprocess.run(
            ["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True, check=check
        )

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return target

    def test_full_files_and_template(self):
        self.assertEqual(HOOK.read_bytes(), (ROOT / "templates/githooks/pre-commit").read_bytes())
        self.assertTrue(HOOK.stat().st_mode & 0o111)
        paths = ("a.js", "a.md", "a.py", "a.zig", "-leading.js", "group[a].js")
        for path in paths:
            self.write(path, "raw\n")
        self.write("groupa.js", "untouched\n")
        self.git("--literal-pathspecs", "add", "--", *paths)
        self.git("commit", "-qm", "format all")
        for path in paths:
            self.assertEqual(self.git("show", f"HEAD:{path}").stdout, b"formatted\n")
        self.assertEqual((self.repo / "groupa.js").read_text(), "untouched\n")

    def test_partial_and_excluded(self):
        paths = ("a,one.js", "a.md", "a.py", "a.zig", "excluded.js", "excluded.md", "excluded.py")
        for path in paths:
            self.write(path, "raw staged\n")
        self.git("add", "--", *paths)
        for path in paths:
            self.write(path, "raw staged\nunstaged\n")
        self.git("commit", "-qm", "partial")
        for path in paths:
            expected = b"raw staged\n" if path.startswith("excluded") else b"formatted staged\n"
            self.assertEqual(self.git("show", f"HEAD:{path}").stdout, expected)
            self.assertEqual((self.repo / path).read_bytes(), b"raw staged\nunstaged\n")
        self.assertEqual(self.git("stash", "list").stdout, b"")

    def test_archive_symlink_delete_and_missing_tool(self):
        self.write("specification/plans/archive/a.md", "raw\n")
        (self.repo / "link.md").symlink_to("specification/plans/archive/a.md")
        self.git("add", "--", "specification/plans/archive/a.md", "link.md")
        oid = self.git("rev-parse", "HEAD").stdout.decode().strip()
        self.git("update-index", "--add", "--cacheinfo", "160000", oid, "gitlink.md")
        self.git("commit", "-qm", "archive")
        self.assertEqual(self.git("show", "HEAD:specification/plans/archive/a.md").stdout, b"raw\n")
        log = (self.root / "log").read_text()
        self.assertIn("--allow-no-files", log)
        self.assertNotIn("gitlink.md", log)
        self.assertTrue(
            self.git("ls-tree", "HEAD", "gitlink.md").stdout.startswith(b"160000 commit ")
        )
        (self.repo / "link.md").unlink()
        (self.repo / "deleted.py").unlink()
        self.git("add", "--", "link.md", "deleted.py")
        self.git("commit", "-qm", "delete")
        self.write("missing.py", "raw\n")
        self.git("add", "--", "missing.py")
        (self.bin / "ruff").unlink()
        self.env["PATH"] = str(self.bin) + ":/usr/bin:/bin"
        result = self.git("commit", "-m", "missing", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"ruff not found", result.stderr)

    def test_linked_worktree_uses_primary_prettier(self):
        primary = self.repo / "node_modules/.bin"
        primary.mkdir(parents=True)
        shutil.copy2(self.bin / "prettier", primary / "prettier")
        (self.bin / "prettier").unlink()
        linked = self.root / "linked"
        self.git("worktree", "add", "--detach", str(linked), "HEAD")
        (linked / "linked.js").write_text("raw\n")
        self.git("add", "--", "linked.js", cwd=linked)
        self.git("commit", "-qm", "linked", cwd=linked)
        self.assertEqual(self.git("show", "HEAD:linked.js", cwd=linked).stdout, b"formatted\n")


if __name__ == "__main__":
    unittest.main()
