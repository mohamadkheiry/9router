#!/usr/bin/env python3
"""Compare vitest failures against known-fails.txt by test full name.

The repo's verify-no-regression.mjs prefixes failures with the file path from a
CI layout (`/app/...`); our checkout lives elsewhere, so the script yields
`undefined :: name` for everything. Compare by the test full name instead:
a failure is a known fail iff its full name appears in known-fails.txt.
"""
import json
import sys

results_path, known_path = sys.argv[1], sys.argv[2]

with open(results_path) as f:
    data = json.load(f)

known_names = set()
with open(known_path) as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        # lines look like "tests/unit/foo.test.js :: full name"
        name = line.split("::", 1)[1].strip() if "::" in line else line
        known_names.add(name)

now_fails = []
total = 0
for file in data.get("testResults", []):
    for a in file.get("assertionResults", []):
        total += 1
        if a.get("status") == "failed":
            now_fails.append(a.get("fullName", ""))

regressions = [n for n in now_fails if n not in known_names]
print(f"total tests: {total}")
print(f"failing now: {len(now_fails)}")
print(f"known fails: {len(known_names)}")
new_known = sum(1 for n in now_fails if n in known_names)
print(f"failing & known: {new_known}")
print(f"REGRESSIONS (failing but not in baseline): {len(regressions)}")
for n in regressions:
    print("  -", n)
