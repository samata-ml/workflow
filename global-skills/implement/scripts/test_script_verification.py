"""Fixtures for the read-only verification inventory."""

import json
import contextlib
import io
import sys
import subprocess
import hashlib
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import script_verification as verification


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "AGENTS.md").write_text(
            "## Verification Commands\n\nSee the [inventory](script-verification.json).\n- `bun run release` (maintainer only)\n"
        )
        (self.root / "package.json").write_text(
            json.dumps({"scripts": {"build": "true", "preview": "true", "release": "true"}})
        )
        self.data = {
            "version": 1,
            "checks": {
                "build": {
                    "runner": "agent",
                    "scope": "full",
                    "mode": "default",
                    "argv": ["bun", "run", "build"],
                },
                "preview": {
                    "runner": "agent",
                    "scope": "scoped",
                    "mode": "default",
                    "argv": ["bun", "run", "preview"],
                },
                "ci": {"runner": "ci", "scope": "full", "mode": "default", "manual": "CI run"},
            },
            "verify": ["build"],
        }
        self.tasks = {
            "T1": SimpleNamespace(depends=(), done=True),
            "T2": SimpleNamespace(depends=("T1",), done=False),
            "T3": SimpleNamespace(depends=(), done=False),
        }

    def run_preflight(self, checks="build, preview, ci", required="build"):
        (self.root / "script-verification.json").write_text(json.dumps(self.data))
        text = f"- **Verification:** checks: {checks}\n- **Required full checks:** {required}\n"
        return verification.preflight(self.root, text, self.tasks, {"T2": (0, len(text))})

    def test_valid_and_manual(self):
        result = self.run_preflight()
        self.assertTrue(
            any("owner=ci" in item and "manual evidence required" in item for item in result)
        )
        self.run_preflight("preview", "None")

    def test_legacy_needs_no_manifest(self):
        self.assertIn("Legacy", verification.preflight(self.root, "legacy", {}, {})[0])

    def test_required_full(self):
        for checks, required in (
            ("preview", "build"),
            ("build, preview", "preview"),
            ("build, build", "build"),
            ("build", "build, build"),
        ):
            with self.subTest(checks=checks, required=required), self.assertRaises(ValueError):
                self.run_preflight(checks, required)
        text = "- **Verification:** checks: build\n"
        with self.assertRaises(ValueError):
            verification.preflight(self.root, text, self.tasks, {"T2": (0, len(text))})

    def test_authority_and_timing(self):
        self.data["checks"]["build"]["argv"] = ["bun", "run", "release"]
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.data["checks"]["build"]["argv"] = ["bun", "run", "build"]
        self.data["checks"]["build"]["introduced_by"] = "T3"
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.data["checks"]["build"]["introduced_by"] = "T2"
        self.run_preflight()
        self.data["checks"]["build"]["introduced_by"] = "T1"
        self.run_preflight()

    def test_read_only(self):
        marker = self.root / "marker"
        self.data["checks"]["ci"]["argv"] = ["sh", "-c", f"touch {marker}"]
        del self.data["checks"]["ci"]["manual"]
        self.run_preflight()
        self.assertFalse(marker.exists())

    def test_invalid_inventory_and_missing_entrypoint(self):
        self.data["checks"]["bad id"] = self.data["checks"]["build"]
        with self.assertRaises(ValueError):
            self.run_preflight()
        del self.data["checks"]["bad id"]
        self.data["verify"] = ["build", "build"]
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.data["verify"] = ["build"]
        (self.root / "package.json").write_text('{"scripts": {}}')
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.data["checks"]["build"]["introduced_by"] = "T2"
        self.data["checks"]["preview"]["introduced_by"] = "T2"
        self.run_preflight()
        text = "- **Verification:** checks: build\n- **Required full checks:** build\n"
        with self.assertRaises(ValueError):
            verification.preflight(
                self.root, text, self.tasks, {"T2": (0, len(text))}, target="T2", execution=True
            )
        self.data["checks"]["build"]["introduced_by"] = "T1"
        with self.assertRaises(ValueError):
            self.run_preflight()

    def test_cycle_and_duplicate_declaration(self):
        self.tasks["T1"].depends = ("T2",)
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.tasks["T1"].depends = ()
        text = "- **Verification:** checks: build\n- **Required full checks:** build\n- **Required full checks:** build\n"
        (self.root / "script-verification.json").write_text(json.dumps(self.data))
        with self.assertRaises(ValueError):
            verification.preflight(self.root, text, self.tasks, {"T2": (0, len(text))})

    def test_runner_exact_steps_and_independent_run(self):
        marker = self.root / "calls"
        command = [
            sys.executable,
            "-c",
            f"from pathlib import Path; p=Path({str(marker)!r}); p.write_text(p.read_text()+'x' if p.exists() else 'x')",
        ]
        self.data["checks"]["build"]["argv"] = command
        self.data["checks"]["preview"]["argv"] = command
        self.data["checks"]["preview"]["mode"] = "probe"
        self.data["verify"] = ["build", "preview"]
        (self.root / "script-verification.json").write_text(json.dumps(self.data))
        for run_id in ("first", "audit"):
            dest = self.root / run_id
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    0,
                    verification.run_steps(
                        self.root, self.data["checks"], self.data["verify"], dest, run_id
                    ),
                )
            self.assertEqual(
                [step["id"] for step in verification.validate_results(self.root, dest, run_id)],
                ["build", "preview"],
            )
        self.assertEqual(marker.read_text(), "xxxx")
        path = self.root / "first" / "steps.json"
        good = json.loads(path.read_text())
        for variant in ("missing", "duplicate", "mode", "argv", "failed", "stale", "malformed"):
            payload = json.loads(json.dumps(good))
            if variant == "missing":
                payload["steps"].pop()
            if variant == "duplicate":
                payload["steps"][1] = payload["steps"][0]
            if variant == "mode":
                payload["steps"][0]["mode"] = "wrong"
            if variant == "argv":
                payload["steps"][0]["argv"] = ["wrong"]
            if variant == "failed":
                payload["steps"][0]["exit"] = 1
            if variant == "stale":
                payload["run"] = "other"
            path.write_text("{" if variant == "malformed" else json.dumps(payload))
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verification.validate_results(self.root, path.parent, "first")

    def test_counts_are_validated(self):
        self.assertTrue(verification.valid_counts({"passed": 2, "failed": 0}))
        for invalid in (
            {"passed": True, "failed": 0},
            {"passed": -1, "failed": 0},
            {"passed": 2},
            None,
        ):
            self.assertFalse(verification.valid_counts(invalid))
        self.data["checks"]["build"]["argv"] = [
            sys.executable,
            "-c",
            'print(\'{"counts":{"passed":2,"failed":0}}\')',
        ]
        (self.root / "script-verification.json").write_text(json.dumps(self.data))
        dest = self.root / "counts"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                verification.run_steps(
                    self.root, self.data["checks"], self.data["verify"], dest, "counts"
                ),
            )
        self.assertEqual(
            verification.validate_results(self.root, dest, "counts")[0]["counts"],
            {"passed": 2, "failed": 0},
        )

    def test_spawn_failure_records_failed_step(self):
        self.data["checks"]["build"]["argv"] = [str(self.root / "does-not-exist")]
        dest = self.root / "failure"
        (self.root / "script-verification.json").write_text(json.dumps(self.data))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                1,
                verification.run_steps(
                    self.root, self.data["checks"], self.data["verify"], dest, "failure"
                ),
            )
        self.assertIn("STEP build: exit=127", output.getvalue())
        self.assertEqual(json.loads((dest / "steps.json").read_text())["steps"][0]["exit"], 127)

    def test_manual_observation_samples_and_refusals(self):
        # This is an auditor fixture, not a task-gate evidence ingestion API.
        expected_digest = hashlib.sha256(b"current artefact").hexdigest()
        scenarios = {
            "valid": ("rev-1", "probe", b"current artefact"),
            "missing": None,
            "stale-revision": ("rev-0", "probe", b"current artefact"),
            "stale-artefact": ("rev-1", "probe", b"old artefact"),
            "wrong-mode": ("rev-1", "current", b"current artefact"),
        }

        def manual_verdict(sample):
            return bool(
                sample
                and sample.get("id") == "manual"
                and sample.get("owner") == "agent"
                and sample.get("command") == "probe"
                and sample.get("revision") == "rev-1"
                and sample.get("inputs") == expected_digest
                and sample.get("scope") == "scoped"
                and sample.get("mode") == "probe"
                and sample.get("outcome") == "pass"
                and sample.get("log")
                and Path(sample["log"]).is_file()
            )

        for label, scenario in scenarios.items():
            if scenario is not None:
                revision, mode, content = scenario
                fixture = self.root / label
                fixture.mkdir()
                (fixture / "metadata.json").write_text(
                    json.dumps({"revision": revision, "mode": mode})
                )
                (fixture / "artefact.bin").write_bytes(content)
                source = "import hashlib,json,sys; from pathlib import Path; p=Path(sys.argv[1]); m=json.loads((p/'metadata.json').read_text()); print(json.dumps({'id':'manual','owner':'agent','command':'probe','revision':m['revision'],'inputs':hashlib.sha256((p/'artefact.bin').read_bytes()).hexdigest(),'scope':'scoped','mode':m['mode'],'outcome':'pass','log':str(p/'probe.log')}))"
                command = [sys.executable, "-c", source, str(fixture)]
                result = subprocess.run(command, check=True, capture_output=True, text=True)
                (fixture / "probe.log").write_text(result.stdout)
                actual = json.loads(result.stdout)
            else:
                actual = None
            with self.subTest(label=label):
                self.assertEqual(manual_verdict(actual), label == "valid")
        owner_file = self.root / "owner-result.json"
        owner_file.write_text(
            json.dumps(
                {
                    "id": "owner",
                    "owner": "ci",
                    "command": "CI run",
                    "revision": "rev-1",
                    "inputs": expected_digest,
                    "scope": "full",
                    "mode": "current",
                    "outcome": "pass",
                    "log": "ci://fixture/run",
                }
            )
        )
        owner_command = [
            sys.executable,
            "-c",
            "from pathlib import Path; import sys; print(Path(sys.argv[1]).read_text())",
            str(owner_file),
        ]
        owner = json.loads(
            subprocess.run(owner_command, check=True, capture_output=True, text=True).stdout
        )
        self.assertEqual(
            (
                owner["id"],
                owner["owner"],
                owner["command"],
                owner["revision"],
                owner["inputs"],
                owner["scope"],
                owner["mode"],
                owner["outcome"],
                owner["log"],
            ),
            (
                "owner",
                "ci",
                "CI run",
                "rev-1",
                expected_digest,
                "full",
                "current",
                "pass",
                "ci://fixture/run",
            ),
        )


class OfflineAdoptionTests(unittest.TestCase):
    def test_five_profiles_have_valid_standalone_inventories(self):
        source = Path(__file__).resolve().parents[3] / "templates" / "script-verification"
        for profile in ("web-ml", "samata-ml", "governance", "app", "datasets"):
            with self.subTest(profile=profile), TemporaryDirectory() as temp:
                root = Path(temp)
                shutil.copyfile(source / f"{profile}.json", root / "script-verification.json")
                checks, verify = verification.manifest(root)
                self.assertEqual(
                    verify,
                    ["build", "pack", "check"] if profile == "web-ml" else ["build", "check"],
                )
                if profile == "governance":
                    self.assertTrue(
                        all(check.get("argv", [""])[0] != "bun" for check in checks.values())
                    )

    def test_standalone_clones_migrate_and_roll_back(self):
        source = Path(__file__).resolve().parents[3] / "templates" / "script-verification"
        runner = Path(__file__).with_name("script_verification.py")
        for profile in ("web-ml", "samata-ml"):
            with self.subTest(profile=profile), TemporaryDirectory() as temp:
                top = Path(temp)
                seed, clone = top / "seed", top / "clone"
                seed.mkdir()
                env = {
                    "PATH": os.environ["PATH"],
                    "HOME": str(top),
                    "XDG_CONFIG_HOME": str(top),
                    "GIT_CONFIG_NOSYSTEM": "1",
                }

                def command(cwd, *argv, expected=0):
                    result = subprocess.run(
                        list(argv), cwd=cwd, env=env, text=True, capture_output=True
                    )
                    self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                    return result

                command(seed, "git", "init", "-q")
                command(seed, "git", "config", "user.email", "fixture@example.invalid")
                command(seed, "git", "config", "user.name", "Fixture")
                shutil.copyfile(source / "fixture.py", seed / "fixture.py")
                command(seed, "git", "add", "fixture.py")
                command(seed, "git", "commit", "-qm", "legacy fixture")
                command(top, "git", "clone", "-q", "--no-local", str(seed), str(clone))
                command(clone, "git", "config", "user.email", "fixture@example.invalid")
                command(clone, "git", "config", "user.name", "Fixture")
                command(clone, sys.executable, "fixture.py", "legacy")
                if profile == "samata-ml":
                    command(clone, sys.executable, "fixture.py", "prerequisite", expected=1)
                mode = "current" if profile == "web-ml" else "probe"
                for action in ("build", "build", "check", "check"):
                    command(
                        clone,
                        sys.executable,
                        "fixture.py",
                        action,
                        *([mode] if action == "build" else []),
                    )
                baseline = json.loads((clone / "counts.json").read_text())
                self.assertEqual((baseline["build"], baseline["check"]), (2, 2))
                (clone / "counts.json").unlink()
                shutil.copyfile(source / f"{profile}.json", clone / "script-verification.json")
                shutil.copyfile(runner, clone / "script_verification.py")
                (clone / "AGENTS.md").write_text(
                    "## Verification Commands\n[Inventory](script-verification.json)\n"
                )
                (clone / "prerequisite.json").write_text('{"verify":true,"command_hook":true}')
                command(
                    clone,
                    "git",
                    "add",
                    "script-verification.json",
                    "script_verification.py",
                    "AGENTS.md",
                    "prerequisite.json",
                )
                command(clone, "git", "commit", "-qm", "adopt fixture")
                command(clone, sys.executable, "fixture.py", "prerequisite")
                declaration = "- **Verification:** checks: build, check, other-mode, owner\n- **Required full checks:** build, check\n"
                report = verification.preflight(
                    clone,
                    declaration,
                    {"T1": SimpleNamespace(depends=(), done=False)},
                    {"T1": (0, len(declaration))},
                )
                self.assertTrue(
                    any(
                        "owner=ci" in line and "manual evidence required" in line for line in report
                    )
                )
                self.assertTrue(any("build: root" in line for line in report))
                command(clone, sys.executable, "script_verification.py", "--run")
                counts = json.loads((clone / "counts.json").read_text())
                self.assertEqual((counts["build"], counts["check"]), (1, 1))
                if profile == "web-ml":
                    self.assertEqual(counts["pack"], 1)
                    self.assertEqual(
                        (clone / "package.tar").read_bytes(), (clone / "artifact.bin").read_bytes()
                    )
                command(clone, sys.executable, "fixture.py", "owner", "fixture-rev-1", mode)
                command(clone, sys.executable, "fixture.py", "owner", "stale-rev", mode, expected=1)
                command(
                    clone,
                    sys.executable,
                    "fixture.py",
                    "owner",
                    "fixture-rev-1",
                    "wrong-mode",
                    expected=1,
                )
                (clone / "artifact.bin").write_bytes(b"corrupt")
                command(
                    clone, sys.executable, "fixture.py", "owner", "fixture-rev-1", mode, expected=1
                )
                command(clone, sys.executable, "fixture.py", "build", "other")
                self.assertEqual(json.loads((clone / "counts.json").read_text())["build"], 2)
                command(clone, sys.executable, "fixture.py", "owner", "fixture-rev-1", "other")
                print(
                    f"ADOPTION {profile}: baseline builds=2 checks=2; root builds=1 checks=1; distinct-mode builds=1"
                    + ("; root packs=1" if profile == "web-ml" else "")
                )
                command(clone, "git", "revert", "--no-edit", "HEAD")
                self.assertFalse((clone / "script-verification.json").exists())
                command(clone, sys.executable, "fixture.py", "legacy")


if __name__ == "__main__":
    unittest.main()
