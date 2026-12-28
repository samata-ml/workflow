#!/usr/bin/env python3
"""Dummy repository-local verification for the adopter fixture."""

import os
import shutil
import sys

missing = [tool for tool in ("bun", "node", "git", "dprint", "ruff") if not shutil.which(tool)]
if missing:
    sys.exit(f"adopter verification: missing tools: {', '.join(missing)}")
if os.getuid() == 0:
    sys.exit("adopter verification: must not run as root")
print("adopter verification: PASS")
