import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REHEARSE = Path(__file__).with_name("rehearse_export.py").resolve()
AUTHOR = "Release Fixture <release-fixture@example.invalid>"
DATE = "2026-01-05T09:00:00Z"
ENVIRONMENT = {
    **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def git(repository: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repository,
        env=ENVIRONMENT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


class CleanRootTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "--initial-branch=main", "--template=")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        self.files = {
            "LICENSE": "licence\n",
            "NOTICE": "notice\n",
            "README.md": "# Readme\n\n[Plan](plan.md)\n",
            "plan.md": "# Plan\n\n**Status:** draft\n",
        }
        for name, text in self.files.items():
            (self.repo / name).write_text(text, encoding="utf-8")
        self.commit(*self.files)
        self.manifest = {name: {"action": "copy", "destination": name} for name in self.files}
        self.transfers = self.base / "transfers.json"
        self.transfers.write_text(json.dumps({"plans": [{"source": "plan.md"}]}), encoding="utf-8")

    def commit(self, *names: str) -> str:
        git(self.repo, "add", "--", *names)
        git(self.repo, "commit", "-m", "Fixture")
        return git(self.repo, "rev-parse", "HEAD")

    def rehearse(self, manifest=None, name="out", source=None, date=DATE, transfers=True, **extra):
        manifest_path = self.base / "manifest.json"
        manifest_path.write_text(json.dumps(manifest or self.manifest), encoding="utf-8")
        destination = self.base / name
        destination.mkdir(exist_ok=True)
        command = [
            sys.executable,
            str(REHEARSE),
            str(destination),
            "--mode",
            "clean-root",
            "--source",
            source or git(self.repo, "rev-parse", "HEAD"),
            "--manifest",
            str(manifest_path),
            "--author",
            AUTHOR,
            "--date",
            date,
            "--message",
            "Release root",
        ]
        if transfers:
            command += ["--transfers", str(self.transfers)]
        for prefix in extra.get("private", []):
            command += ["--private-path", prefix]
        return subprocess.run(
            command, cwd=self.repo, env=ENVIRONMENT, capture_output=True, text=True, check=False
        )

    def state(self) -> tuple[str, str, str]:
        return (
            git(self.repo, "for-each-ref"),
            git(self.repo, "rev-parse", "HEAD"),
            git(self.repo, "count-objects", "-v"),
        )

    def refuses(self, result, text: str):
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(text, result.stderr)

    def test_real_root_is_one_parentless_commit_matching_the_manifest(self):
        before = self.state()
        result = self.rehearse()
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["source"], git(self.repo, "rev-parse", "HEAD"))
        store = self.base / "out" / "root.git"
        count = git(store, "rev-list", "--count", record["root_commit"])
        self.assertEqual(count, "1")
        parents = git(store, "rev-list", "--parents", record["root_commit"])
        self.assertEqual(parents, record["root_commit"])
        self.assertEqual(git(store, "rev-parse", record["root_commit"] + "^{tree}"), record["tree"])
        self.assertEqual(
            sorted(git(store, "ls-tree", "-r", "--name-only", record["root_commit"]).split()),
            sorted(self.manifest),
        )
        self.assertEqual(
            git(store, "show", "-s", "--format=%an <%ae>|%cn <%ce>|%cI", record["root_commit"]),
            f"{AUTHOR}|{AUTHOR}|2026-01-05T09:00:00Z",
        )
        self.assertEqual(self.state(), before)

    def test_same_inputs_give_the_same_root_and_a_new_date_gives_another(self):
        first = json.loads(self.rehearse(name="one").stdout)
        second = json.loads(self.rehearse(name="two").stdout)
        later = json.loads(self.rehearse(name="three", date="2026-01-06T09:00:00Z").stdout)
        self.assertEqual(first, second)
        self.assertEqual(first["tree"], later["tree"])
        self.assertNotEqual(first["root_commit"], later["root_commit"])

    def test_refuses_an_unlisted_path(self):
        manifest = {name: rule for name, rule in self.manifest.items() if name != "README.md"}
        before = self.state()
        self.refuses(self.rehearse(manifest), "manifest coverage mismatch")
        self.assertEqual(self.state(), before)

    def test_refuses_a_missing_licence_or_notice(self):
        omit = {"action": "omit", "reason": "Fixture omission."}
        self.refuses(self.rehearse({**self.manifest, "LICENSE": omit}), "no licence file")
        self.refuses(self.rehearse({**self.manifest, "NOTICE": omit}, name="two"), "no notice file")

    def test_refuses_a_scan_finding(self):
        (self.repo / "leak.txt").write_text("T=" + "ghp_" + "Q" * 30 + "\n", encoding="utf-8")
        source = self.commit("leak.txt")
        manifest = {**self.manifest, "leak.txt": {"action": "copy", "destination": "leak.txt"}}
        self.refuses(self.rehearse(manifest, source=source), "leak.txt:1: [secret]")

    def test_private_path_option_reaches_the_scan(self):
        prefix = "/" + "srv/private-checkout/"
        (self.repo / "doc.txt").write_text(f"see {prefix}file\n", encoding="utf-8")
        source = self.commit("doc.txt")
        manifest = {**self.manifest, "doc.txt": {"action": "copy", "destination": "doc.txt"}}
        self.assertEqual(self.rehearse(manifest, source=source).returncode, 0)
        result = self.rehearse(manifest, name="two", source=source, private=[prefix])
        self.refuses(result, "doc.txt:1: [private-path]")

    def test_refuses_a_transfer_at_ready_or_later(self):
        for status in ("ready", "implemented", "archived"):
            (self.repo / "plan.md").write_text(
                f"# Plan\n\n**Status:** {status}\n", encoding="utf-8"
            )
            source = self.commit("plan.md")
            result = self.rehearse(source=source, name=status)
            self.refuses(result, f"transferred plan is at {status}")
        (self.repo / "plan.md").write_text("# Plan\n\n**Status:** draft\n", encoding="utf-8")
        self.assertEqual(self.rehearse(source=self.commit("plan.md"), name="draft").returncode, 0)

    def test_refuses_a_transfer_that_differs_from_the_manifest(self):
        self.transfers.write_text(
            json.dumps({"plans": [{"source": "plan.md", "source_blob": "0" * 40}]}),
            encoding="utf-8",
        )
        self.refuses(self.rehearse(), "source blob differs")
        self.transfers.write_text(
            json.dumps(
                {"plans": [{"source": "plan.md", "root": "plan.md", "root_blob": "0" * 40}]}
            ),
            encoding="utf-8",
        )
        self.refuses(self.rehearse(name="two"), "does not match the transfer manifest")

    def test_refuses_a_nonempty_destination(self):
        destination = self.base / "out"
        destination.mkdir()
        (destination / "stale").write_text("x\n", encoding="utf-8")
        self.refuses(self.rehearse(), "empty")
        self.assertEqual(sorted(path.name for path in destination.iterdir()), ["stale"])

    def test_refuses_a_destination_inside_the_checkout(self):
        inside = self.repo / "inside"
        inside.mkdir()
        manifest_path = self.base / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest), encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                str(REHEARSE),
                str(inside),
                "--mode",
                "clean-root",
                "--source",
                git(self.repo, "rev-parse", "HEAD"),
                "--manifest",
                str(manifest_path),
                "--author",
                AUTHOR,
                "--date",
                DATE,
                "--message",
                "Release root",
            ],
            cwd=self.repo,
            env=ENVIRONMENT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.refuses(result, "outside the source checkout")
        self.assertEqual(list(inside.iterdir()), [])

    def test_refuses_bad_identity_date_and_partial_arguments(self):
        self.assertEqual(self.rehearse(date="2026-01-05").returncode, 1)
        partial = subprocess.run(
            [
                sys.executable,
                str(REHEARSE),
                str(self.base / "out"),
                "--mode",
                "clean-root",
                "--source",
                "x",
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
        )
        self.refuses(partial, "the real-root form also needs")

    def test_real_form_options_need_the_clean_root_mode(self):
        result = subprocess.run(
            [sys.executable, str(REHEARSE), str(self.base / "out"), "--source", "x"],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
        )
        self.refuses(result, "need --mode clean-root")


class SyntheticFixtureTests(unittest.TestCase):
    def run_in(self, *args: str) -> tuple[subprocess.CompletedProcess[str], Path]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        destination = Path(tmp.name).resolve() / "fixture"
        destination.mkdir()
        result = subprocess.run(
            [sys.executable, str(REHEARSE), str(destination), *args],
            cwd=REHEARSE.parent,
            capture_output=True,
            text=True,
            check=False,
        )
        return result, destination

    def test_synthetic_clean_root_is_one_parentless_commit_and_refuses_bad_inputs(self):
        result, destination = self.run_in("--mode", "clean-root")
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in (
            "PASS nonempty-destination",
            "PASS unlisted-source",
            "PASS missing-notice",
            "PASS ready-transfer",
            "PASS scan-finding",
        ):
            self.assertIn(line, result.stdout)
        store = destination / "clean-root" / "root.git"
        head = git(store, "rev-parse", "refs/heads/main")
        self.assertEqual(git(store, "rev-list", "--parents", head), head)
        manifest = json.loads((destination / "fixture-manifest.json").read_text())
        self.assertIn("LICENSE", manifest)

    def test_default_mode_still_rehearses_the_snapshot_export(self):
        result, _ = self.run_in()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS scanner-clean", result.stdout)
        self.assertIn("PASS unlisted-source: refused before materialisation", result.stdout)


if __name__ == "__main__":
    unittest.main()
