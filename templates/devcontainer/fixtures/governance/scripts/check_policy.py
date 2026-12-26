#!/usr/bin/env python3
"""Check the synthetic policy input of the governance fixture."""

import json
import sys
from pathlib import Path

policy = json.loads(Path("policy/policy.json").read_text(encoding="utf-8"))
ids = [rule["id"] for rule in policy["rules"] if rule.get("text")]
if policy.get("format") != 1 or not ids or len(set(ids)) != len(policy["rules"]):
    sys.exit("governance verification: invalid policy input")
print(f"governance verification: PASS ({len(ids)} rule)")
