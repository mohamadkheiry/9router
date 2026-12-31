#!/usr/bin/env python3
"""Compare a vitest JSON run against tests/__baseline__/baseline-results.json.

PASS if no test goes pass(baseline) -> fail(now). Paths are normalised to the
`tests/...` suffix so the check works from any checkout location (the shipped
verify-no-regression.mjs assumes the repo lives at /app).
"""
import json
import sys


def norm(path):
    i = path.find("tests/")
    return path[i:] if i >= 0 else path.split("/")[-1]


def load(path):
    r = json.load(open(path))
    out = {}
    for f in r["testResults"]:
        for a in f["assertionResults"]:
            out[f"{norm(f['name'])} :: {a['fullName']}"] = a["status"]
    return out, r


base, _ = load(sys.argv[1])
cur, raw = load(sys.argv[2])

known_fail = set(l.strip() for l in open(sys.argv[3]) if l.strip()) if len(sys.argv) > 3 else set()

regress = sorted(k for k, s in base.items() if s == "passed" and cur.get(k) == "failed")
new_fails = sorted(k for k, s in cur.items() if s == "failed" and k not in base)
fixed = sorted(k for k, s in cur.items() if s == "passed" and base.get(k) == "failed")

print(f"baseline: {len(base)} tests, {sum(1 for s in base.values() if s=='failed')} failing")
print(f"current : {len(cur)} tests, {sum(1 for s in cur.values() if s=='failed')} failing "
      f"(raw: total={raw['numTotalTests']} passed={raw['numPassedTests']} failed={raw['numFailedTests']} skipped={raw['numPendingTests']})")
print(f"pass->fail regressions: {len(regress)}")
for k in regress:
    flag = "KNOWN-FAIL" if any(k.endswith(x) or x in k for x in known_fail) else "NEW"
    print(f"  [{flag}] {k}")
print(f"new failing tests not in baseline: {len(new_fails)}")
for k in new_fails[:30]:
    print(f"  - {k}")
print(f"fail->pass fixes: {len(fixed)}")
for k in fixed[:15]:
    print(f"  + {k}")
sys.exit(1 if any(not any(k.endswith(x) or x in k for x in known_fail) for k in regress) else 0)
