#!/usr/bin/env python3
"""List vitest failing test files (path + count of failures) from a JSON results file."""
import json
import sys

with open(sys.argv[1]) as f:
    data = json.load(f)

for file in data.get("testResults", []):
    fails = [a.get("fullName", "") for a in file.get("assertionResults", []) if a.get("status") == "failed"]
    if fails:
        print(f"{file.get('name', '?')}  ({len(fails)} fails)")
