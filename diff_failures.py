#!/usr/bin/env python3
"""Diff the failing-test sets between two vitest JSON results (branch vs master)."""
import json
import sys

def failing_names(path):
    with open(path) as f:
        data = json.load(f)
    names = set()
    for file in data.get("testResults", []):
        for a in file.get("assertionResults", []):
            if a.get("status") == "failed":
                names.add(a.get("fullName", ""))
    return names

branch = failing_names(sys.argv[1])
master = failing_names(sys.argv[2])

only_branch = branch - master
only_master = master - branch
print(f"fails on branch: {len(branch)}")
print(f"fails on master: {len(master)}")
print(f"NEW failures caused by branch changes: {len(only_branch)}")
for n in sorted(only_branch):
    print("  -", n)
print(f"failures fixed by branch changes: {len(only_master)}")
for n in sorted(only_master):
    print("  +", n)
