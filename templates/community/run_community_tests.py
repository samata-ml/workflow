#!/usr/bin/env python3
"""Run the community tooling tests found beside this script; fail when none are collected."""

import sys
import unittest
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    suite = unittest.defaultTestLoader.discover(
        str(here), pattern="test_*.py", top_level_dir=str(here)
    )
    count = suite.countTestCases()
    print(f"community tooling: {count} tests", flush=True)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    print(f"Total: {result.testsRun} tests", flush=True)
    return int(not result.wasSuccessful() or result.testsRun == 0)


if __name__ == "__main__":
    sys.exit(main())
