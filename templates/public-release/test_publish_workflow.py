import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "templates/github"))

import lint_workflows  # noqa: E402

WORKFLOW = ROOT / ".github/workflows/publish-workflow.yml"


class PublishWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.lines = [lint_workflows.strip_comment(line) for line in self.text.splitlines()]
        self.jobs = {
            name: "\n".join(self.lines[start:end])
            for name, start, end in lint_workflows.workflow_jobs(self.lines)
        }

    def test_lints_clean(self):
        self.assertEqual(lint_workflows.lint_text(self.text), [])

    def test_only_trigger_is_workflow_dispatch(self):
        self.assertEqual(lint_workflows.workflow_triggers(self.lines), {"workflow_dispatch"})

    def test_refuses_refs_other_than_main(self):
        self.assertIn('if [ "$GITHUB_REF" != "refs/heads/main" ]; then', self.jobs["build"])
        self.assertIn("exit 1", self.jobs["build"])
        self.assertIn("    needs: build\n", self.jobs["publish"])
        self.assertIn("    if: github.ref == 'refs/heads/main'\n", self.jobs["publish"])

    def test_write_permissions_only_in_the_release_job(self):
        self.assertEqual(set(self.jobs), {"build", "publish"})
        self.assertIn("    environment: release\n", self.jobs["publish"])
        for permission in ("contents: write", "id-token: write", "attestations: write"):
            self.assertIn(permission, self.jobs["publish"])
            self.assertNotIn(permission, self.jobs["build"])
        self.assertNotIn(": write", self.jobs["build"])
        self.assertIn("permissions: {}\n", self.text)

    def test_every_action_is_pinned_by_commit(self):
        uses = re.findall(r"^\s*(?:- )?uses:\s*(\S+)", "\n".join(self.lines), re.M)
        self.assertGreaterEqual(len(uses), 5)
        for value in uses:
            with self.subTest(uses=value):
                self.assertIsNone(lint_workflows.uses_pin_problem(value))


if __name__ == "__main__":
    unittest.main()
