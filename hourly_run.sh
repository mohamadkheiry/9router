#!/usr/bin/env bash
# 9router triage — run at the start of every scheduled agent turn.
# Produces /home/z/my-project/scripts/hourly-report.md with:
#   1. upstream master movement + the user's open PRs that are no longer mergeable
#   2. unclaimed open issues (last 2 days) with their linked PRs
#   3. new model families per brand (labs + AI coding tools) from brand_watcher
# Nothing here modifies the repo's feature branches; it only fetches and reports.
set -u
BASE=/home/z/my-project
REPO=$BASE/9router
REPORT=$BASE/scripts/hourly-report.md
export PATH="$BASE/bin:$HOME/.local/bin:$PATH"
mkdir -p "$BASE/scripts" "$BASE/download" "$BASE/bin"

if [ ! -s "$BASE/.secrets/gh_token" ]; then
  echo "BLOCKED: $BASE/.secrets/gh_token is missing — the GitHub token must be re-provided before any triage/PR work." | tee "$REPORT"
  exit 2
fi
export GH_TOKEN="$(cat "$BASE/.secrets/gh_token")"

if ! command -v gh >/dev/null 2>&1 && [ ! -x "$BASE/bin/gh" ]; then
  echo "gh CLI missing — downloading" >&2
  tmp=$(mktemp -d) && curl -sSL -o "$tmp/gh.tgz" https://github.com/cli/cli/releases/download/v2.63.2/gh_2.63.2_linux_amd64.tar.gz \
    && tar -xzf "$tmp/gh.tgz" -C "$tmp" && cp "$tmp"/gh_*/bin/gh "$BASE/bin/gh" && chmod 755 "$BASE/bin/gh"; rm -rf "$tmp"
fi
export PATH="$BASE/bin:$PATH"
command -v gh >/dev/null 2>&1 || { echo "BLOCKED: gh CLI unavailable (download failed)" | tee "$REPORT"; exit 2; }
gh auth status >/dev/null 2>&1 || echo "WARN: gh not authenticated (token invalid?)" >&2

{
  echo "# 9router triage — $(date '+%Y-%m-%d %H:%M %Z') — account: $(gh api user --jq .login 2>/dev/null || echo '?')"
  echo

  # ── 1. upstream + PR health ────────────────────────────────────────────
  echo "## 1. Upstream and PR health"
  if [ -d "$REPO/.git" ]; then
    git -C "$REPO" fetch -q upstream master 2>/dev/null
    git -C "$REPO" fetch -q origin 2>/dev/null
    prev=$(git -C "$REPO" rev-parse master 2>/dev/null | cut -c1-8)
    head=$(git -C "$REPO" rev-parse upstream/master 2>/dev/null | cut -c1-8)
    [ "$(git -C "$REPO" symbolic-ref -q HEAD || true)" = "refs/heads/master" ] || git -C "$REPO" branch -f master upstream/master >/dev/null 2>&1
    echo "- upstream/master: \`$head\` ($(git -C "$REPO" log -1 --format='%cs %s' upstream/master 2>/dev/null | cut -c1-90))"
    if [ "$prev" = "$head" ]; then echo "- no new upstream commits since last check"; else echo "- **upstream moved** ($prev → $head): regenerate scripts/vitest-master.json and rebase open branches before new PRs"; fi
    echo
    echo "Open PRs by mohamadkheiry that are NOT mergeable (need rebase):"
    gh pr list --repo decolua/9router --author mohamadkheiry --state open --limit 100 \
      --json number,title,headRefName,mergeable \
      --jq '.[] | select(.mergeable != "MERGEABLE") | "- #\(.number) [\(.mergeable)] \(.headRefName) :: \(.title)"'
    echo
    echo "Open PR count: $(gh pr list --repo decolua/9router --author mohamadkheiry --state open --limit 200 --json number --jq 'length')"
  else
    echo "- repo clone missing at $REPO"
  fi
  echo

  # ── 2. unclaimed issues ────────────────────────────────────────────────
  echo "## 2. Unclaimed open issues (created in the last 2 days)"
  python3 - "$BASE" <<'EOF'
import json, subprocess, sys
base = sys.argv[1]
try:
    state = json.load(open(f"{base}/scripts/agent-state.json")).get("attempted", {})
except Exception:
    state = {}
done = set()
for k, v in state.items():
    try:
        n = int(k)
    except (TypeError, ValueError):
        continue  # non-numeric keys are model-family candidates, not issues
    if v.get("status") in ("pr_opened", "skipped_not_reproducible", "skipped_too_large", "skipped_claimed"):
        done.add(n)
out = subprocess.run(["python3", f"{base}/scripts/unclaimed_issues.py", "--days", "2", "--limit", "60",
                      "--json", f"{base}/scripts/unclaimed-issues.json"], capture_output=True, text=True)
lines = [l for l in out.stdout.splitlines() if l.startswith("free")]
fresh = [l for l in lines if not any(l.startswith(f"free    #{n} ") for n in done)]
for l in fresh:
    print("- " + l.split(":: ", 1)[-1] + "  (" + l.split(":: ")[0].replace("free    ", "").strip() + ")")
if not fresh:
    print("- none (all recent issues are claimed, already attempted, or none were filed)")
if out.returncode != 0 and not lines:
    print(f"- triage script failed: {out.stderr.strip()[-300:]}")
EOF
  echo
  echo "Already attempted (do not retry unless state says so): scripts/agent-state.json"
  echo

  # ── 3. model watcher (labs + AI coding tools) ──────────────────────────
  echo "## 3. New model families / provider changes"
  if command -v z-ai >/dev/null 2>&1; then
    python3 "$BASE/scripts/brand_watcher.py" 2>/dev/null | sed -n '/^## /,$p' | grep -v -E '^- upstream master registry ids' || echo "- watcher failed"
  else
    echo "- z-ai web_search CLI unavailable; use the WebSearch tool for: new OpenAI/Anthropic/Google/xAI/Mistral/DeepSeek/Qwen model ids, Hugging Face inference-provider additions, Kiro/Windsurf/Cursor/Cline/Trae catalog changes, and new AI coding agents (Mistral Vibe-like) missing from the CLI Tools list"
  fi
  echo
  echo "Hugging Face hint: compare https://huggingface.co/api/models?sort=createdAt&direction=-1&limit=50&expand=inferenceProviderMapping,pipeline_tag (429 from this IP without a token → fall back to WebSearch) against open-sse/providers/registry/huggingface.js models + imageConfig.modelMap."
  echo
  echo "## 4. Priorities"
  echo "1) Rebase any non-mergeable PR listed in section 1."
  echo "2) Fix small, clearly-specified unclaimed bugs from section 2 (one PR each, Refs #issue)."
  echo "3) Add new model families / AI coding-tool integrations from section 3 (one PR each)."
  echo "4) Never exceed 2 new PRs per run. Never claim an issue another PR already references."
} > "$REPORT" 2>&1

echo "report: $REPORT"
sed -n '1,200p' "$REPORT"
