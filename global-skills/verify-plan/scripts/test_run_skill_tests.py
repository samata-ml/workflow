"""Exercise runner outcomes in isolated roots."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).with_name("run_skill_tests.py").resolve()


class RunnerTests(unittest.TestCase):
    def run_fixture(self, body=None):
        with tempfile.TemporaryDirectory() as root:
            if body is not None:
                scripts = Path(root) / "sample" / "scripts"
                scripts.mkdir(parents=True)
                (scripts / "test_sample.py").write_text(body)
            return subprocess.run(
                [sys.executable, str(RUNNER), root], capture_output=True, text=True
            )

    def test_empty_root_fails(self):
        self.assertEqual(self.run_fixture().returncode, 1)

    def test_failure_fails(self):
        result = self.run_fixture(
            "import unittest\nclass T(unittest.TestCase):\n def test_x(self): self.fail()\n"
        )
        self.assertEqual(result.returncode, 1)

    def test_pass_reports_count(self):
        result = self.run_fixture(
            "import unittest\nclass T(unittest.TestCase):\n def test_x(self): pass\n"
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("sample: 1 tests", result.stdout)
        self.assertIn("Total: 1 tests", result.stdout)
