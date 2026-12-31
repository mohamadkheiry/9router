#!/usr/bin/env bash
# Run the 9router vitest suite with a JSON report.
# Usage: run_tests.sh <output.json> [vitest args...]
set -u
OUT="${1:?output json path required}"; shift || true
cd /home/z/my-project/9router || exit 2
# Dependencies: root first (tests import from src/), then tests/ (vitest).
[ -d node_modules/open ] || npm install --no-audit --no-fund --loglevel=error >/dev/null 2>&1
[ -x tests/node_modules/.bin/vitest ] || (cd tests && npm install --no-audit --no-fund --loglevel=error >/dev/null 2>&1)
cd tests || exit 2
timeout 580 node_modules/.bin/vitest run --reporter=json --outputFile="$OUT" "$@" > "${OUT%.json}.log" 2>&1
rc=$?
python3 - "$OUT" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1]))
print(f"vitest: total={r['numTotalTests']} passed={r['numPassedTests']} failed={r['numFailedTests']} skipped={r['numPendingTests']}")
EOF
exit $rc
