#!/usr/bin/env python3
"""Exercise the strict Bun JUnit baseline comparison."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("check_baseline.py")
SPEC = importlib.util.spec_from_file_location("check_baseline", SCRIPT)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = module
SPEC.loader.exec_module(module)

# Observed Bun 1.4.3 shape: file wrapper -> describe suites -> testcase with reversed classname.
BUN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="bun test" tests="5" assertions="2" failures="1" skipped="1" time="0.04">
  <testsuite name="tests/b.test.ts" file="tests/b.test.ts" tests="1" failures="0" skipped="0">
    <testcase name="top" classname="" file="tests/b.test.ts" line="2" />
  </testsuite>
  <testsuite name="tests/a.test.ts" file="tests/a.test.ts" tests="4" failures="1" skipped="1">
    <testsuite name="outer" file="tests/a.test.ts" line="2">
      <testsuite name="inner" file="tests/a.test.ts" line="2">
        <testcase name="passes" classname="inner &gt; outer" file="tests/a.test.ts" />
        <testcase name="fails" classname="inner &gt; outer" file="tests/a.test.ts">
          <failure type="AssertionError" message="boom&#10;">trace</failure>
        </testcase>
        <testcase name="skipped" classname="inner &gt; outer" file="tests/a.test.ts"><skipped /></testcase>
      </testsuite>
    </testsuite>
    <testcase name="top" classname="" file="tests/a.test.ts" line="3" />
  </testsuite>
</testsuites>
"""

FAILS = ("tests/a.test.ts", ("outer", "inner"), "fails")
PASSES = ("tests/a.test.ts", ("outer", "inner"), "passes")
SKIPPED = ("tests/a.test.ts", ("outer", "inner"), "skipped")


def allowance(identity: tuple[str, tuple[str, ...], str]) -> dict:
    return {"file": identity[0], "suite": list(identity[1]), "name": identity[2]}


def suite_xml(name: str, body: str, file: str | None = None) -> str:
    return f'<testsuite name="{name}" file="{file or name}">{body}</testsuite>'


def case_xml(name: str, state: str = "", file: str = "tests/x.test.ts", extra: str = "") -> str:
    inner = {"": "", "failure": "<failure/>", "skipped": "<skipped/>", "error": "<error/>"}[
        state
    ] + extra
    return f'<testcase name="{name}" file="{file}">{inner}</testcase>'


def wrap(body: str, attrs: str = "") -> str:
    return f"<testsuites {attrs}>{body}</testsuites>"


def summary(tests: int, errors: int = 0) -> str:
    """Bun 1.4.3 console summary (stderr) for a run of `tests` tests."""
    error_line = f" {errors} error\n" if errors else ""
    return f" 0 pass\n 0 fail\n{error_line} 0 expect() calls\nRan {tests} tests across 2 files. [5.00ms]\n"


class BaselineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.xml_dirs: list[Path] = []

    def baseline(self, *identities: tuple[str, tuple[str, ...], str]) -> None:
        payload = {"version": 1, "allowedFailures": [allowance(i) for i in identities]}
        (self.root / ".test-baseline.json").write_text(json.dumps(payload), encoding="utf-8")

    def execute(
        self, xml: str | None, exit_code: int, console: str | None = None
    ) -> tuple[int, str, str]:
        if console is None:
            console = summary(xml.count("<testcase") if xml else 0)

        def runner(path: Path, root: Path) -> tuple[int, str]:
            self.assertEqual(self.root, root)
            self.assertTrue(path.is_absolute())
            self.xml_dirs.append(path.parent)
            if xml is not None:
                path.write_text(xml, encoding="utf-8")
            return exit_code, console

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.run(self.root, runner)
        for directory in self.xml_dirs:
            self.assertFalse(directory.exists(), "XML temporary directory must be removed")
        return code, out.getvalue(), err.getvalue()


class ParseTests(BaselineTestCase):
    def test_nested_suites_reversed_classname_and_same_names_in_different_files(self):
        path = self.root / "r.xml"
        path.write_text(BUN_XML, encoding="utf-8")
        results, errors = module.parse_report(path, self.root)
        self.assertEqual([], errors)
        self.assertEqual("failed", results[FAILS])
        self.assertEqual("passed", results[PASSES])
        self.assertEqual("skipped", results[SKIPPED])
        self.assertEqual("passed", results[("tests/a.test.ts", (), "top")])
        self.assertEqual("passed", results[("tests/b.test.ts", (), "top")])
        self.assertEqual(5, len(results))

    def test_duplicate_identity_is_an_output_error(self):
        body = suite_xml("tests/x.test.ts", case_xml("t") + case_xml("t"))
        code, _, err = self.execute(wrap(body), 0)
        self.assertEqual(1, code)
        self.assertIn("duplicate test identity", err)

    def test_nested_suite_may_repeat_the_file_attribute_and_name_of_wrapper(self):
        inner = suite_xml("tests/x.test.ts", case_xml("t"))
        outer = suite_xml("tests/x.test.ts", inner)
        path = self.root / "r.xml"
        path.write_text(wrap(outer), encoding="utf-8")
        results, _ = module.parse_report(path, self.root)
        self.assertEqual({("tests/x.test.ts", ("tests/x.test.ts",), "t")}, set(results))

    def test_file_normalisation_and_suite_file_fallback(self):
        absolute = self.root / "tests" / "x.test.ts"
        body = f'<testsuite name="./tests/x.test.ts" file="./tests/x.test.ts"><testcase name="a" file="{absolute}"/><testcase name="b"/></testsuite>'
        path = self.root / "r.xml"
        path.write_text(wrap(body), encoding="utf-8")
        results, _ = module.parse_report(path, self.root)
        self.assertEqual({("tests/x.test.ts", (), "a"), ("tests/x.test.ts", (), "b")}, set(results))

    def test_root_testsuite_is_accepted(self):
        path = self.root / "r.xml"
        path.write_text(suite_xml("tests/x.test.ts", case_xml("t")), encoding="utf-8")
        results, _ = module.parse_report(path, self.root)
        self.assertEqual({("tests/x.test.ts", (), "t"): "passed"}, results)


class ComparisonTests(BaselineTestCase):
    def test_empty_allowance_with_no_failures_passes(self):
        xml = wrap(suite_xml("tests/x.test.ts", case_xml("t")))
        code, out, err = self.execute(xml, 0)
        self.assertEqual((0, ""), (code, err))
        self.assertIn("BASELINE OK", out)

    def test_unknown_failure_is_new(self):
        code, _, err = self.execute(BUN_XML, 1)
        self.assertEqual(1, code)
        self.assertIn("NEW FAILURE: tests/a.test.ts > outer > inner > fails", err)

    def test_exact_failing_set_is_expected(self):
        self.baseline(FAILS)
        code, out, err = self.execute(BUN_XML, 1)
        self.assertEqual((0, ""), (code, err))
        self.assertIn("EXPECTED FAILURES (1): tests/a.test.ts > outer > inner > fails", out)

    def test_additional_failure_beyond_allowance_is_new(self):
        self.baseline(FAILS)
        xml = (
            BUN_XML.replace(
                '<testcase name="passes" classname="inner &gt; outer" file="tests/a.test.ts" />',
                '<testcase name="passes" file="tests/a.test.ts"><failure/></testcase>',
            )
            .replace('tests="5"', 'tests="5"')
            .replace('failures="1"', 'failures="2"', 1)
        )
        code, _, err = self.execute(xml, 1)
        self.assertEqual(1, code)
        self.assertIn("NEW FAILURE: tests/a.test.ts > outer > inner > passes", err)
        self.assertNotIn("NEW FAILURE: tests/a.test.ts > outer > inner > fails", err)

    def test_fixed_allowance_is_reported(self):
        self.baseline(FAILS, PASSES)
        code, _, err = self.execute(BUN_XML, 1)
        self.assertEqual(1, code)
        self.assertIn(
            "FIXED BASELINE TEST — remove reviewed allowance: tests/a.test.ts > outer > inner > passes",
            err,
        )
        self.assertNotIn("NOT EXECUTED", err)

    def test_skipped_and_absent_allowances_are_not_executed(self):
        self.baseline(FAILS, SKIPPED, ("tests/gone.test.ts", (), "ghost"))
        code, _, err = self.execute(BUN_XML, 1)
        self.assertEqual(1, code)
        self.assertIn(
            "BASELINE TEST NOT EXECUTED (skipped): tests/a.test.ts > outer > inner > skipped", err
        )
        self.assertIn("BASELINE TEST NOT EXECUTED (absent): tests/gone.test.ts > ghost", err)
        self.assertNotIn("FIXED", err)

    def test_same_name_in_other_file_does_not_match_allowance(self):
        self.baseline(("tests/b.test.ts", (), "fails"))
        code, _, err = self.execute(BUN_XML, 1)
        self.assertEqual(1, code)
        self.assertIn("NEW FAILURE", err)
        self.assertIn("NOT EXECUTED (absent)", err)

    def test_all_pass_with_stale_allowance_is_fixed(self):
        self.baseline(("tests/x.test.ts", (), "t"))
        code, _, err = self.execute(wrap(suite_xml("tests/x.test.ts", case_xml("t"))), 0)
        self.assertEqual(1, code)
        self.assertIn("FIXED BASELINE TEST", err)


class RunnerErrorTests(BaselineTestCase):
    def assert_runner_error(self, xml: str | None, exit_code: int, fragment: str, allow=()) -> None:
        if allow:
            self.baseline(*allow)
        code, out, err = self.execute(xml, exit_code)
        self.assertEqual(1, code, (out, err))
        self.assertIn("RUNNER ERROR", err)
        self.assertIn(fragment, err)

    def test_zero_tests(self):
        self.assert_runner_error(wrap(suite_xml("tests/x.test.ts", "")), 0, "zero tests")

    def test_missing_malformed_and_wrong_root_report(self):
        self.assert_runner_error(None, 0, "missing or malformed")
        self.assert_runner_error("<testsuites><oops", 0, "missing or malformed")
        self.assert_runner_error("<report/>", 0, "unexpected JUnit root")

    def test_signal_and_unexpected_exit_status(self):
        xml = wrap(suite_xml("tests/x.test.ts", case_xml("t")))
        for status in (-9, -11, 2, 137):
            with self.subTest(status=status):
                self.assert_runner_error(xml, status, "runner exit status")
        self.assert_runner_error(None, -9, "missing or malformed")

    def test_exit_report_contradictions(self):
        self.assert_runner_error(BUN_XML, 0, "exit 0 contradicts")
        self.assert_runner_error(
            wrap(suite_xml("tests/x.test.ts", case_xml("t"))), 1, "exit 1 contradicts"
        )

    def test_count_contradictions(self):
        body = suite_xml("tests/x.test.ts", case_xml("t") + case_xml("u", "failure"))
        self.assert_runner_error(wrap(body, 'tests="3"'), 1, "root tests total 3")
        self.assert_runner_error(wrap(body, 'failures="0"'), 1, "root failure total 0")
        self.assert_runner_error(wrap(body, 'skipped="1"'), 1, "root skipped total 1")
        self.assert_runner_error(wrap(body, 'errors="1"'), 1, "root error total 1")
        self.assert_runner_error(wrap(body, 'tests="x"'), 1, "non-numeric")

    def test_synthetic_tests_cannot_be_allowed(self):
        for name in ("(unhandled error)", "(worker crashed)", "(aborted)", "(interrupted)"):
            with self.subTest(name=name):
                body = suite_xml("tests/x.test.ts", case_xml(name, "failure"))
                self.assert_runner_error(
                    wrap(body), 1, "synthetic runner test", allow=[("tests/x.test.ts", (), name)]
                )

    def test_uncaught_failure_and_error_elements_cannot_be_allowed(self):
        uncaught = suite_xml(
            "tests/x.test.ts",
            '<testcase name="t" file="tests/x.test.ts"><failure uncaught="true"/></testcase>',
        )
        self.assert_runner_error(
            wrap(uncaught), 1, "uncaught failure", allow=[("tests/x.test.ts", (), "t")]
        )
        errored = suite_xml("tests/x.test.ts", case_xml("t", "error"))
        self.assert_runner_error(
            wrap(errored), 1, "<error> result", allow=[("tests/x.test.ts", (), "t")]
        )

    def test_unsupported_retry_elements_and_mixed_states(self):
        for tag in ("flakyFailure", "rerunFailure", "flakyError", "retry"):
            with self.subTest(tag=tag):
                body = suite_xml("tests/x.test.ts", case_xml("t", extra=f"<{tag}/>"))
                self.assert_runner_error(wrap(body), 0, "unsupported element")
        both = suite_xml(
            "tests/x.test.ts",
            '<testcase name="t" file="tests/x.test.ts"><failure/><skipped/></testcase>',
        )
        self.assert_runner_error(wrap(both), 1, "more than one final state")

    def test_wrapper_and_file_problems(self):
        self.assert_runner_error(wrap(case_xml("t")), 0, "no file wrapper")
        wrong = suite_xml("other.test.ts", case_xml("t"), file="other.test.ts")
        self.assert_runner_error(wrap(wrong), 0, "missing or ambiguous file wrapper")
        no_file = '<testsuite name="tests/x.test.ts"><testcase name="t"/></testsuite>'
        self.assert_runner_error(wrap(no_file), 0, "has no file")
        escaping = (
            '<testsuite name="../x.test.ts"><testcase name="t" file="../x.test.ts"/></testsuite>'
        )
        self.assert_runner_error(wrap(escaping), 0, "escapes the repository")

    def test_console_summary_must_confirm_the_report(self):
        cases = {
            "missing summary": (
                "",
                "Bun console summary ('Ran N tests across M files.') not found",
            ),
            "load error between tests": (summary(6, errors=1), "Bun reported 1 error(s)"),
            "omitted file": (summary(6), "Bun ran 6 test(s) but the report contains 5"),
        }
        for label, (console, fragment) in cases.items():
            with self.subTest(label=label):
                self.baseline(FAILS)
                code, out, err = self.execute(BUN_XML, 1, console)
                self.assertEqual(1, code)
                self.assertIn(f"RUNNER ERROR: {fragment}", err)
                self.assertNotIn("EXPECTED FAILURES", out + err)

    def test_coloured_singular_summary_is_accepted(self):
        console = "\x1b[0m\x1b[1mRan\x1b[0m 1 test across 1 file. \x1b[2m[3ms]\x1b[0m\n"
        self.assertEqual([], module.check_summary(console, 1))
        self.assertEqual([], module.check_summary(" 0 errors\n" + summary(5), 5))

    def test_temporary_directory_removed_when_runner_raises(self):
        seen: list[Path] = []

        def runner(path: Path, root: Path) -> int:
            seen.append(path.parent)
            raise module.RunnerError("cannot run bun: missing")

        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(1, module.run(self.root, runner))
        self.assertIn("cannot run bun", err.getvalue())
        self.assertFalse(seen[0].exists())


class BaselineSchemaTests(BaselineTestCase):
    def write(self, payload) -> None:
        text = payload if isinstance(payload, str) else json.dumps(payload)
        (self.root / ".test-baseline.json").write_text(text, encoding="utf-8")

    def test_missing_file_is_empty_allowance(self):
        self.assertEqual(set(), module.load_baseline(self.root))

    def test_valid_allowance_normalises_file(self):
        self.write(
            {
                "version": 1,
                "allowedFailures": [{"file": "./tests//a.test.ts", "suite": ["s"], "name": "n"}],
            }
        )
        self.assertEqual({("tests/a.test.ts", ("s",), "n")}, module.load_baseline(self.root))

    def test_invalid_schemas_are_runner_errors(self):
        good = {"file": "a.test.ts", "suite": [], "name": "n"}
        cases = {
            "malformed json": "{nope",
            "not object": [],
            "missing key": {"version": 1},
            "unknown key": {"version": 1, "allowedFailures": [], "extra": 1},
            "wrong version": {"version": 2, "allowedFailures": []},
            "bool version": {"version": True, "allowedFailures": []},
            "not list": {"version": 1, "allowedFailures": {}},
            "entry not object": {"version": 1, "allowedFailures": ["x"]},
            "entry unknown key": {"version": 1, "allowedFailures": [{**good, "classname": "c"}]},
            "entry missing key": {"version": 1, "allowedFailures": [{"file": "a", "name": "n"}]},
            "empty name": {"version": 1, "allowedFailures": [{**good, "name": " "}]},
            "empty suite part": {"version": 1, "allowedFailures": [{**good, "suite": [""]}]},
            "suite not list": {"version": 1, "allowedFailures": [{**good, "suite": "s"}]},
            "absolute file": {
                "version": 1,
                "allowedFailures": [{**good, "file": "/tmp/a.test.ts"}],
            },
            "escaping file": {"version": 1, "allowedFailures": [{**good, "file": "../a.test.ts"}]},
            "empty file": {"version": 1, "allowedFailures": [{**good, "file": ""}]},
            "duplicate": {"version": 1, "allowedFailures": [good, dict(good)]},
        }
        for label, payload in cases.items():
            with self.subTest(label=label):
                self.write(payload)
                with self.assertRaises(module.RunnerError):
                    module.load_baseline(self.root)

    def test_invalid_baseline_fails_the_run_before_executing_tests(self):
        self.write("{nope")
        called: list[int] = []
        with contextlib.redirect_stderr(io.StringIO()):
            code = module.run(self.root, lambda p, r: (called.append(1), (0, ""))[1])
        self.assertEqual((1, []), (code, called))


class InvocationTests(BaselineTestCase):
    def test_fixed_argv_without_shell_and_stderr_echoed(self):
        with patch.object(module.subprocess, "Popen") as popen:
            process = popen.return_value.__enter__.return_value
            process.stderr = io.StringIO("(fail) bad\nRan 2 tests across 1 file.\n")
            process.wait.return_value = 1
            xml = self.root / "report.xml"
            with contextlib.redirect_stderr(io.StringIO()) as err:
                result = module.run_bun(xml, self.root)
        args, kwargs = popen.call_args
        self.assertEqual(
            ["bun", "test", "--reporter=junit", "--reporter-outfile=" + str(xml)], args[0]
        )
        self.assertIs(False, kwargs["shell"])
        self.assertEqual(self.root, kwargs["cwd"])
        self.assertNotIn("stdout", kwargs)
        self.assertEqual((1, "(fail) bad\nRan 2 tests across 1 file.\n"), result)
        self.assertEqual(result[1], err.getvalue())

    def test_missing_bun_is_a_runner_error(self):
        with patch.object(module.subprocess, "Popen", side_effect=FileNotFoundError("bun")):
            with self.assertRaises(module.RunnerError):
                module.run_bun(self.root / "r.xml", self.root)

    def test_arguments_are_rejected(self):
        for argv in (["--cmd", "ls"], ["tests/a.test.ts"], ["--filter", "x"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(2, module.main(argv))


class ConsumerTemplateTests(unittest.TestCase):
    """Documented composition examples run the baseline exactly once and keep other gates."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "templates"
    WRAPPER = (
        '"plans:baseline": "python3 \\"$HOME/.agents/skills/implement/scripts/check_baseline.py\\""'
    )

    @staticmethod
    def expand(script: str, scripts: dict[str, str]) -> str:
        """Inline `bun run name` references that the example defines."""
        for _ in range(5):
            script = re.sub(
                r"bun run ([\w:-]+)", lambda m: scripts.get(m.group(1), m.group(0)), script
            )
        return script

    def examples(self, name: str) -> list[dict[str, str]]:
        text = (self.TEMPLATES / f"{name}-AGENTS.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```json\n(.*?)\n```", text, re.DOTALL)
        found = [json.loads(block) for block in blocks if '"verify"' in block]
        self.assertGreaterEqual(len(found), 3, name)
        return found

    def test_wrapper_registered_in_both_templates(self):
        for name in ("web-ml", "samata-ml"):
            with self.subTest(name=name):
                text = (self.TEMPLATES / f"{name}-AGENTS.md").read_text(encoding="utf-8")
                self.assertIn(self.WRAPPER, text)
                self.assertIn("never copy historic failing test names", text)
                onboarding = (self.TEMPLATES / f"{name}-onboarding.md").read_text(encoding="utf-8")
                self.assertIn("plans:baseline", onboarding)

    def test_examples_run_baseline_once_and_never_raw_full_tests(self):
        for name in ("web-ml", "samata-ml"):
            for example in self.examples(name):
                with self.subTest(name=name, example=example):
                    expanded = self.expand(example["verify"], example)
                    self.assertEqual(1, expanded.count("bun run plans:baseline"), expanded)
                    self.assertNotIn("bun test", expanded)
                    self.assertTrue("tsc --noEmit" in expanded or "typecheck" in expanded, expanded)

    def test_samata_check_retains_typecheck(self):
        examples = self.examples("samata-ml")
        indirect = next(e for e in examples if "check" in e)
        self.assertIn("tsc --noEmit", indirect["check"])
        self.assertEqual(1, self.expand(indirect["verify"], indirect).count("plans:baseline"))


@unittest.skipUnless(shutil.which("bun"), "bun is not installed")
class DisposableBunFixtureTests(unittest.TestCase):
    """Run the copied wrapper against a real full-suite Bun fixture."""

    FILE_A = (
        'import {describe, test, expect} from "bun:test";\n'
        'describe("outer", () => { describe("inner", () => {\n'
        '  test("passes", () => { expect(1).toBe(1); });\n'
        '  test("fails", () => { expect(1).toBe(2); });\n'
        '  test.skip("skipped", () => {});\n'
        "}); });\n"
        'test("top", () => {});\n'
    )
    FILE_B = 'import {test} from "bun:test";\ntest("top", () => {});\n'

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "tests").mkdir()
        (self.root / "tests" / "a.test.ts").write_text(self.FILE_A, encoding="utf-8")
        (self.root / "tests" / "b.test.ts").write_text(self.FILE_B, encoding="utf-8")
        scripts = self.root / "wrapper"
        scripts.mkdir()
        self.wrapper = scripts / "check_baseline.py"
        shutil.copy(SCRIPT, self.wrapper)

    def wrapper_run(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.wrapper)],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def write_baseline(self, *identities) -> None:
        payload = {"version": 1, "allowedFailures": [allowance(i) for i in identities]}
        (self.root / ".test-baseline.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_pass_fail_skip_outcomes_with_installed_bun(self):
        result = self.wrapper_run()
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("NEW FAILURE: tests/a.test.ts > outer > inner > fails", result.stderr)

        self.write_baseline(FAILS)
        result = self.wrapper_run()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("EXPECTED FAILURES (1)", result.stdout)

        self.write_baseline(FAILS, SKIPPED)
        result = self.wrapper_run()
        self.assertEqual(1, result.returncode)
        self.assertIn("BASELINE TEST NOT EXECUTED (skipped)", result.stderr)

        self.write_baseline(FAILS, PASSES)
        result = self.wrapper_run()
        self.assertEqual(1, result.returncode)
        self.assertIn("FIXED BASELINE TEST", result.stderr)

    def test_allowance_cannot_mask_a_file_that_fails_to_load(self):
        self.write_baseline(FAILS)
        crashes = {
            "module throw": 'throw new Error("boom at load");\n',
            "syntax error": 'import {test} from "bun:test";\ntest("x", () => {\n',
            "failed import": 'import "./missing-module";\n',
            "describe throw": 'import {describe} from "bun:test";\ndescribe("d", () => { throw new Error("boom"); });\n',
        }
        crashed = self.root / "tests" / "c.test.ts"
        for label, source in crashes.items():
            with self.subTest(label=label):
                crashed.write_text(source, encoding="utf-8")
                result = self.wrapper_run()
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertIn("RUNNER ERROR", result.stderr)
                self.assertNotIn("EXPECTED FAILURES", result.stdout + result.stderr)
        crashed.unlink()
        result = self.wrapper_run()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("EXPECTED FAILURES (1)", result.stdout)

    def test_all_passing_fixture_with_empty_allowance(self):
        (self.root / "tests" / "a.test.ts").unlink()
        result = self.wrapper_run()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("BASELINE OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
