#!/usr/bin/env python3
"""Diff the set of FAILING tests between two vitest JSON runs.

Usage: diff_vitest_fails.py <before.json> <after.json>
Exit 1 only if a test fails in `after` but not in `before` (a true regression
introduced by the change). Failures that exist in both runs are reported but do
not fail the gate.
"""
import json
import sys


def fails(path):
    r = json.load(open(path))
    out = {}
    for f in r["testResults"]:
        name = f["name"]
        i = name.find("tests/")
        name = name[i:] if i >= 0 else name
        for a in f["assertionResults"]:
            if a["status"] == "failed":
                out[f"{name} :: {a['fullName']}"] = (a.get("failureMessages") or [""])[0][:160].replace("\n", " ")
    return out, r


before, rb = fails(sys.argv[1])
after, ra = fails(sys.argv[2])
regress = sorted(set(after) - set(before))
gone = sorted(set(before) - set(after))

print(f"before: total={rb['numTotalTests']} failed={len(before)}")
print(f"after : total={ra['numTotalTests']} failed={len(after)}")
print(f"NEW failures (regressions): {len(regress)}")
for k in regress:
    print(f"  ✗ {k}\n      {after[k]}")
print(f"failures gone (fixed/flaky): {len(gone)}")
for k in gone[:20]:
    print(f"  ✓ {k}")
sys.exit(1 if regress else 0)
