#!/usr/bin/env python3
"""Discover each skill's scripts as a separate unittest suite."""

import sys
import unittest
from pathlib import Path


def main(root: str) -> int:
    total = 0
    failed = False
    for scripts in sorted(Path(root).glob("*/scripts")):
        if not scripts.is_dir() or not any(scripts.glob("test_*.py")):
            continue
        suite = unittest.defaultTestLoader.discover(
            str(scripts), pattern="test_*.py", top_level_dir=str(scripts)
        )
        count = suite.countTestCases()
        print(f"{scripts.parent.name}: {count} tests", flush=True)
        result = unittest.TextTestRunner(verbosity=1).run(suite)
        total += result.testsRun
        failed |= not result.wasSuccessful()
        # Each suite may have modules with the same names; do not retain its path.
        sys.path.remove(str(scripts)) if str(scripts) in sys.path else None
    print(f"Total: {total} tests", flush=True)
    return int(failed or total == 0)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: run_skill_tests.py ROOT", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
