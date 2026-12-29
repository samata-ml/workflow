"""Tests for the workflow lint and the GitHub tooling test runner."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lint_workflows  # noqa: E402
import run_github_tests  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CHECKOUT_SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
CHECKOUT = "actions/checkout@" + CHECKOUT_SHA
VALID = f"""name: fixture
on:
  pull_request:
permissions: {{}}
jobs:
  verify:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    steps:
      - uses: {CHECKOUT}
        with:
          persist-credentials: false
      - run: echo ok
"""


def mutate(old: str, new: str) -> str:
    assert old in VALID, old
    return VALID.replace(old, new)


class RepositoryFilesTest(unittest.TestCase):
    def test_repository_workflows_and_callers_pass(self) -> None:
        files = lint_workflows.default_files(ROOT)
        names = {f.name for f in files}
        for expected in ("verify.yml", "library-verify.yml", "app-verify.yml"):
            self.assertIn(expected, names)
        for path in files:
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertEqual(
                    lint_workflows.lint_text(path.read_text(encoding="utf-8"), str(path)), []
                )

    def test_cli_passes_on_repository(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(lint_workflows.main([]), 0)
        self.assertIn("RESULT: PASS", out.getvalue())

    def test_cli_reports_unreadable_file(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(lint_workflows.main(["/nonexistent/workflow.yml"]), 2)


class RuleTest(unittest.TestCase):
    def assertOnly(self, text: str, fragment: str) -> None:
        problems = lint_workflows.lint_text(text)
        self.assertTrue(problems, "expected a violation")
        self.assertTrue(all(fragment in p for p in problems), problems)

    def test_valid_fixture_passes(self) -> None:
        self.assertEqual(lint_workflows.lint_text(VALID), [])

    def test_rejects_pull_request_target(self) -> None:
        self.assertOnly(
            mutate("  pull_request:\n", "  pull_request_target:\n"), "pull_request_target"
        )

    def test_rejects_workflow_run(self) -> None:
        self.assertOnly(mutate("  pull_request:\n", "  workflow_run:\n"), "workflow_run")

    def test_rejects_missing_workflow_permissions(self) -> None:
        self.assertOnly(mutate("permissions: {}\n", ""), "workflow-level permissions")

    def test_rejects_non_empty_workflow_permissions(self) -> None:
        self.assertOnly(mutate("permissions: {}\n", "permissions: read-all\n"), "exactly {}")

    def test_rejects_job_write_permission(self) -> None:
        self.assertOnly(mutate("contents: read", "contents: write"), "must be read or none")

    def test_rejects_inline_write_all(self) -> None:
        self.assertOnly(
            mutate("    permissions:\n      contents: read\n", "    permissions: write-all\n"),
            "must be read or none",
        )

    def test_accepts_none_permission(self) -> None:
        self.assertEqual(lint_workflows.lint_text(mutate("contents: read", "contents: none")), [])

    def test_rejects_checkout_without_persist_credentials(self) -> None:
        self.assertOnly(
            mutate("        with:\n          persist-credentials: false\n", ""),
            "persist-credentials",
        )

    def test_rejects_checkout_with_persist_credentials_true(self) -> None:
        self.assertOnly(
            mutate("persist-credentials: false", "persist-credentials: true"), "persist-credentials"
        )

    def test_persist_credentials_must_belong_to_the_checkout_step(self) -> None:
        text = mutate(
            "        with:\n          persist-credentials: false\n      - run: echo ok\n",
            "      - run: echo ok\n        env:\n          persist-credentials: false\n",
        )
        self.assertOnly(text, "persist-credentials")

    def test_rejects_self_hosted_runner(self) -> None:
        self.assertOnly(mutate("ubuntu-24.04", "self-hosted"), "self-hosted")

    def test_rejects_full_cache_action(self) -> None:
        text = mutate(
            "      - run: echo ok\n",
            "      - uses: actions/cache@" + "a" * 40 + "\n",
        )
        self.assertOnly(text, "actions/cache/restore")

    def test_accepts_cache_restore(self) -> None:
        text = mutate(
            "      - run: echo ok\n",
            "      - uses: actions/cache/restore@" + "a" * 40 + "\n",
        )
        self.assertEqual(lint_workflows.lint_text(text), [])

    def test_rejects_cache_save(self) -> None:
        text = mutate(
            "      - run: echo ok\n",
            "      - uses: actions/cache/save@" + "a" * 40 + "\n",
        )
        self.assertOnly(text, "actions/cache/restore")

    def test_rejects_other_secret(self) -> None:
        text = mutate("      - run: echo ok\n", "      - run: echo ${{ secrets.DEPLOY_KEY }}\n")
        self.assertOnly(text, "secrets.DEPLOY_KEY")

    def test_allows_github_token_secret(self) -> None:
        text = mutate("      - run: echo ok\n", "      - run: echo ${{ secrets.GITHUB_TOKEN }}\n")
        self.assertEqual(lint_workflows.lint_text(text), [])

    def test_rejects_secrets_inherit(self) -> None:
        text = mutate(
            "    runs-on: ubuntu-24.04\n",
            "    uses: ./.github/workflows/other.yml\n    secrets: inherit\n",
        ).replace("    steps:", "    x:")
        self.assertTrue(any("secrets: inherit" in p for p in lint_workflows.lint_text(text)))

    def test_rejects_tag_pinned_action(self) -> None:
        self.assertOnly(mutate(CHECKOUT, "actions/checkout@v4"), "40-hex")

    def test_rejects_short_sha_action(self) -> None:
        self.assertOnly(mutate(CHECKOUT, "actions/checkout@" + CHECKOUT_SHA[:7]), "40-hex")

    def test_accepts_local_action_and_digest_docker(self) -> None:
        text = mutate(
            "      - run: echo ok\n",
            "      - uses: ./.github/actions/local\n      - uses: docker://alpine@sha256:"
            + "b" * 64
            + "\n",
        )
        self.assertEqual(lint_workflows.lint_text(text), [])

    def test_rejects_unpinned_docker_uses(self) -> None:
        text = mutate("      - run: echo ok\n", "      - uses: docker://alpine:3\n")
        self.assertOnly(text, "sha256")

    def test_rejects_unpinned_image(self) -> None:
        text = mutate(
            "    runs-on: ubuntu-24.04\n",
            "    runs-on: ubuntu-24.04\n    container:\n      image: node:22\n",
        )
        self.assertOnly(text, "sha256")

    def test_rejects_plain_value_containing_colon_space(self) -> None:
        line = "      - run: pip install --only-binary :all: -r requirements.txt"
        problems = lint_workflows.lint_text(mutate("      - run: echo ok", line))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(":14: run: plain value contains ': '", problems[0])

    def test_rejects_plain_value_ending_in_colon(self) -> None:
        self.assertOnly(mutate("      - run: echo ok", "      - run: echo ok:"), "ends in ':'")

    def test_rejects_plain_value_on_a_key_after_the_list_item(self) -> None:
        text = mutate("      - run: echo ok", "      - name: Step: one\n        run: echo ok")
        self.assertOnly(text, "name: plain value contains ': '")

    def test_accepts_colon_space_in_block_scalar_quotes_flow_and_urls(self) -> None:
        cases = (
            "      - run: |\n          pip install --only-binary :all: -r requirements.txt\n"
            "          echo key: value:\n        shell: bash",
            "      - run: >-\n          echo a: b",
            '      - run: "pip install --only-binary :all: -r requirements.txt"',
            "      - run: 'echo a: b'",
            "      - run: echo https://example.test/a",
            "      - run: echo ok\n        env: { A: b, C: d }",
        )
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(lint_workflows.lint_text(mutate("      - run: echo ok", case)), [])

    def test_block_scalar_ends_at_a_sibling_key(self) -> None:
        text = mutate(
            "      - run: echo ok", "      - run: |\n          echo ok\n        name: Step: two"
        )
        self.assertOnly(text, "name: plain value contains ': '")

    def test_comments_do_not_trigger_rules(self) -> None:
        text = VALID + "# pull_request_target and self-hosted and secrets.X are forbidden\n"
        self.assertEqual(lint_workflows.lint_text(text), [])


RELEASE = VALID.replace("  pull_request:\n", "  workflow_dispatch:\n").replace(
    "  verify:\n    runs-on: ubuntu-24.04\n    permissions:\n      contents: read\n",
    "  publish:\n    runs-on: ubuntu-24.04\n    environment: release\n"
    "    permissions:\n      contents: write\n      id-token: write\n      attestations: write\n",
)
OTHER_JOB = f"""  other:
    runs-on: ubuntu-24.04
    permissions:
      contents: write
    steps:
      - uses: {CHECKOUT}
        with:
          persist-credentials: false
"""


class ReleaseEnvironmentTest(unittest.TestCase):
    def assertWriteRejected(self, text: str) -> None:
        problems = lint_workflows.lint_text(text)
        self.assertTrue(problems, text)
        self.assertTrue(all("must be read or none" in p for p in problems), problems)

    def release(self, old: str, new: str) -> str:
        assert old in RELEASE, old
        return RELEASE.replace(old, new)

    def test_release_job_of_a_dispatch_only_workflow_may_write(self) -> None:
        for trigger in (
            "on:\n  workflow_dispatch:\n",
            "on: workflow_dispatch\n",
            "on: [workflow_dispatch]\n",
            "on:\n  - workflow_dispatch\n",
            "on:\n- workflow_dispatch\n",
            '"on":\n  workflow_dispatch:\n    inputs:\n      tag:\n        type: string\n',
        ):
            with self.subTest(trigger=trigger):
                text = self.release("on:\n  workflow_dispatch:\n", trigger)
                self.assertEqual(lint_workflows.lint_text(text), [])

    def test_mapping_environment_forms_pass(self) -> None:
        for form in (
            "environment:\n      name: release\n      url: https://example.test\n",
            "environment: {name: release}\n",
        ):
            with self.subTest(form=form):
                text = self.release("environment: release\n", form)
                self.assertEqual(lint_workflows.lint_text(text), [])

    def test_write_without_the_release_environment_fails(self) -> None:
        for form in (
            "",
            "    environment: staging\n",
            "    env:\n      environment: release\n",
            "    environment:\n      name: staging\n",
        ):
            with self.subTest(form=form):
                self.assertWriteRejected(self.release("    environment: release\n", form))

    def test_write_in_a_job_beside_the_release_job_fails(self) -> None:
        for text in (RELEASE + OTHER_JOB, self.release("jobs:\n", "jobs:\n" + OTHER_JOB)):
            with self.subTest(text=text):
                self.assertWriteRejected(text)
                self.assertEqual(len(lint_workflows.lint_text(text)), 1)

    def test_write_with_any_other_trigger_fails(self) -> None:
        for trigger in (
            "on: push\n",
            "on: [workflow_dispatch, pull_request]\n",
            "on:\n  - workflow_dispatch\n  - push\n",
            "on:\n  workflow_dispatch:\n  pull_request:\n",
            "on: {workflow_dispatch: {}, push: {}}\n",
        ):
            with self.subTest(trigger=trigger):
                self.assertWriteRejected(self.release("on:\n  workflow_dispatch:\n", trigger))

    def test_packages_write_passes_only_in_the_release_job(self) -> None:
        added = "      attestations: write\n      packages: write\n"
        release = self.release("      attestations: write\n", added)
        self.assertEqual(lint_workflows.lint_text(release), [])
        other = OTHER_JOB.replace("contents: write", "packages: write")
        self.assertWriteRejected(release + other)

    def test_other_write_permissions_fail_in_the_release_job(self) -> None:
        self.assertWriteRejected(self.release("contents: write", "actions: write"))

    def test_inline_read_all_and_empty_pass_and_write_all_fails_in_any_job(self) -> None:
        block = (
            "    permissions:\n      contents: write\n      id-token: write\n"
            "      attestations: write\n"
        )
        for inline in ("read-all", "{}"):
            with self.subTest(inline=inline):
                replacement = f"    permissions: {inline}\n"
                self.assertEqual(lint_workflows.lint_text(self.release(block, replacement)), [])
                text = mutate("    permissions:\n      contents: read\n", replacement)
                self.assertEqual(lint_workflows.lint_text(text), [])
        self.assertWriteRejected(self.release(block, "    permissions: write-all\n"))


class RunnerTest(unittest.TestCase):
    def run_in(self, directory: Path) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return run_github_tests.main(directory)

    def test_zero_tests_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_in(Path(tmp)), 1)

    def test_passing_test_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_ok.py").write_text(
                "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n",
                encoding="utf-8",
            )
            self.assertEqual(self.run_in(Path(tmp)), 0)

    def test_failing_test_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_bad.py").write_text(
                "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail()\n",
                encoding="utf-8",
            )
            self.assertEqual(self.run_in(Path(tmp)), 1)


if __name__ == "__main__":
    unittest.main()
