#!/usr/bin/env python3
"""
AI brand model watcher for 9router (decolua/9router).

Hourly/daily monitor that:
  1. Reads a curated list of "brand release feeds" (changelog URLs + docs).
  2. Detects new model ids per brand (OpenAI, Anthropic, Google, xAI,
     Mistral, DeepSeek, Qwen, Meta...).
  3. Diffs against the local checkout of upstream master registries.
  4. Dedupes against open AND closed upstream PRs/issues (searches the
     exact model id) so we never file a duplicate PR.
  5. Records every filed/skipped model in scripts/watcher-state.json
     so the same model is never processed twice.
  6. Emits a markdown report; PR creation stays manual-optional
     (--pr flag) because a human should review the diff first.

Usage:
  python3 brand_watcher.py                 # scan + report
  python3 brand_watcher.py --pr            # also open PRs (auto, small)
  python3 brand_watcher.py --brand openai  # single brand
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

REPO_API = "https://api.github.com"
UPSTREAM = "decolua/9router"
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".gh-token")
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watcher-state.json")
REPO_DIR = "/home/z/my-project/9router"
FORK = "mohamadkheiry/9router"

# ── Curated brand feeds ─────────────────────────────────────────────
# Each brand: docs/changelog pages that enumerate current API models,
# plus a coarse regex for that brand's id convention.
BRANDS = {
    "openai": {
        "pages": [
            "https://platform.openai.com/docs/models",
            "https://developers.openai.com/api/docs/guides/voice-sip",
        ],
        "pattern": r"\b(?:gpt|o\d|tts|whisper|dall-e|sora)[a-z0-9.\-]*\b",
    },
    "anthropic": {
        "pages": [
            "https://docs.anthropic.com/en/docs/about-claude/models",
            "https://platform.claude.com/docs/en/release-notes/overview",
        ],
        "pattern": r"\bclaude-[a-z0-9.\-]+",
    },
    "google": {
        "pages": [
            "https://aistudio.google.com/gemini-api/docs/models/gemini",
        ],
        "pattern": r"\bgemini-[a-z0-9.\-]+",
    },
    "xai": {
        "pages": ["https://docs.x.ai/docs/models"],
        "pattern": r"\bgrok-[a-z0-9.\-]+",
    },
    "mistral": {
        "pages": [
            "https://docs.mistral.ai/resources/release-notes",
            "https://docs.mistral.ai/models",
        ],
        "pattern": r"\b(?:mistral|voxtral|codestral|ministral|pixtral|magistral|devstral)[a-z0-9.\-]*",
    },
    "deepseek": {
        "pages": ["https://api-docs.deepseek.com/"],
        "pattern": r"\bdeepseek-[a-z0-9.\-]+",
    },
    "qwen": {
        "pages": [
            "https://help.aliyun.com/zh/model-studio/models",
        ],
        "pattern": r"\bqwen[a-z0-9.\-]*",
    },
    # ── AI IDE / coding-tool subscriptions ────────────────────────
    # These resell frontier models under their own ids, so their catalogs
    # drift independently of the base labs. Docs pages are behind auth/CDN
    # (403 from datacenter IPs), so web_search is the primary source here.
    "kiro": {
        "pages": ["https://kiro.dev/docs/models"],
        "pattern": r"\b(?:claude-(?:opus|sonnet|haiku|fable)[a-z0-9.\-]*|gpt-[a-z0-9.\-]+|kimi-k\d[^ ]*|grok-[a-z0-9.\-]+)",
    },
    "windsurf": {
        "pages": ["https://docs.windsurf.com/windsurf/models"],
        "pattern": r"\b(?:claude|gpt|gemini|swe)[a-z0-9.\-]*",
    },
    "cursor": {
        "pages": ["https://docs.cursor.com/settings/models"],
        "pattern": r"\b(?:claude|gpt|gemini|composer)[a-z0-9.\-]*",
    },
    "cline": {
        "pages": ["https://docs.cline.bot/provider-config"],
        "pattern": r"\b(?:claude|gpt|gemini)[a-z0-9.\-]*",
    },
    "trae": {
        "pages": ["https://docs.trae.ai/"],
        "pattern": r"\b(?:claude|gpt|gemini|kimi|minimax)[a-z0-9.\-]*",
    },
    "kimchi": {
        "pages": [],
        "pattern": r"\b(?:claude|kimi|minimax)[a-z0-9.\-]*",
    },
    "agnes": {
        "pages": ["https://agnes.ai/docs"],
        "pattern": r"\bagnes-[a-z0-9.\-]*",
    },
}


def gh_token():
    with open(TOKEN_FILE) as f:
        return f.read().strip()


def api_get(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {gh_token()}",
        "Accept": accept,
        "User-Agent": "brand-watcher",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def api_post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {gh_token()}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "brand-watcher",
    }, method="POST")
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def search_mentions(term):
    """Search upstream issues AND PRs for a term. Returns list of (kind, state, number, title)."""
    q = urllib.parse.quote(f'repo:{UPSTREAM} "{term}"')
    try:
        data = api_get(f"{REPO_API}/search/issues?q={q}&per_page=10")
    except Exception:
        return []
    out = []
    for it in data.get("items", []):
        kind = "PR" if "pull_request" in it else "issue"
        out.append((kind, it["state"], it["number"], it["title"]))
    return out


def fetch_page_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception as e:
        print(f"  ! fetch failed {url}: {e}", file=sys.stderr)
        return ""


def web_search_models(brand, cfg):
    """Fallback/primary source: z-ai web_search for the brand's latest models.

    Some vendor doc pages (platform.openai.com etc.) block datacenter IPs,
    so search results are the reliable discovery channel in this sandbox."""
    queries = {
        "openai": ["OpenAI new model release API model id announcement"],
        "anthropic": ["Anthropic Claude new model API id release announcement"],
        "google": ["Gemini new model API id release announcement"],
        "xai": ["xAI Grok new model API id release announcement"],
        "mistral": ["Mistral new model API id release notes"],
        "deepseek": ["DeepSeek new model API changelog release"],
        "qwen": ["Qwen new model API id release"],
        # AI IDE / coding-tool subscriptions
        "kiro": ["Kiro IDE new model available announcement"],
        "windsurf": ["Windsurf new model available announcement"],
        "cursor": ["Cursor IDE new model available announcement"],
        "cline": ["Cline new model available announcement"],
        "trae": ["Trae IDE new model available announcement"],
        "kimchi": ["Kimchi AI new model available"],
        "agnes": ["Agnes AI new model available"],
    }
    ids = set()
    for q in queries.get(brand, []):
        try:
            out = subprocess.run(
                ["z-ai", "function", "-n", "web_search",
                 "-a", json.dumps({"query": q, "num": 10})],
                capture_output=True, text=True, timeout=60, check=True).stdout
            start = out.find("[")
            items = json.loads(out[start:out.rfind("]") + 1]) if start >= 0 else []
            blob = " ".join(
                i.get("name", "") + " " + i.get("snippet", "") for i in items)
            ids |= set(re.findall(cfg["pattern"], blob.lower()))
        except Exception as e:
            print(f"  ! search failed for {brand}: {e}", file=sys.stderr)
    return ids


def registry_models(brand):
    """Model ids currently listed in the local checkout of upstream master."""
    path_map = {
        "openai": "open-sse/providers/registry/openai.js",
        "anthropic": "open-sse/providers/registry/anthropic.js",
        "google": "open-sse/providers/registry/gemini.js",
        "xai": "open-sse/providers/registry/xai.js",
        "mistral": "open-sse/providers/registry/mistral.js",
        "deepseek": "open-sse/providers/registry/deepseek.js",
        "qwen": "open-sse/providers/registry/qwencloud.js",
        "kiro": "open-sse/providers/registry/kiro.js",
        "windsurf": "open-sse/providers/registry/windsurf.js",
        "cursor": "open-sse/providers/registry/cursor.js",
        "cline": "open-sse/providers/registry/cline.js",
        "trae": "open-sse/providers/registry/trae.js",
        "kimchi": "open-sse/providers/registry/kimchi.js",
        "agnes": "open-sse/providers/registry/agnes.js",
    }
    path = os.path.join(REPO_DIR, path_map[brand])
    if not os.path.exists(path):
        return set()
    src = open(path).read()
    return set(re.findall(r'id:\s*"([^"]+)"', src))


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"processed": {}}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)


def sync_master():
    """Fast-forward the local clone to upstream master (read-only for our work)."""
    subprocess.run(["git", "-C", REPO_DIR, "fetch", "upstream", "master"],
                   check=False, capture_output=True)
    head = subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "upstream/master"],
                          check=True, capture_output=True, text=True).stdout.strip()
    cur = subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "HEAD"],
                         check=True, capture_output=True, text=True).stdout.strip()
    if head != cur:
        # detach a scratch view instead of moving any branch
        subprocess.run(["git", "-C", REPO_DIR, "checkout", "-q", "-d", head],
                       check=False, capture_output=True)
        # registry_models() reads the working tree; use git show instead
        return head
    return cur


def registry_models_at(rev, brand):
    path_map = {
        "openai": "open-sse/providers/registry/openai.js",
        "anthropic": "open-sse/providers/registry/anthropic.js",
        "google": "open-sse/providers/registry/gemini.js",
        "xai": "open-sse/providers/registry/xai.js",
        "mistral": "open-sse/providers/registry/mistral.js",
        "deepseek": "open-sse/providers/registry/deepseek.js",
        "qwen": "open-sse/providers/registry/qwencloud.js",
        "kiro": "open-sse/providers/registry/kiro.js",
        "windsurf": "open-sse/providers/registry/windsurf.js",
        "cursor": "open-sse/providers/registry/cursor.js",
        "cline": "open-sse/providers/registry/cline.js",
        "trae": "open-sse/providers/registry/trae.js",
        "kimchi": "open-sse/providers/registry/kimchi.js",
        "agnes": "open-sse/providers/registry/agnes.js",
    }
    src = subprocess.run(["git", "-C", REPO_DIR, "show", f"{rev}:{path_map[brand]}"],
                          check=True, capture_output=True, text=True).stdout
    return set(re.findall(r'id:\s*"([^"]+)"', src))


# Tokens that never appear inside a real API model id (doc-site noise:
# file names, anchors, release-post slugs, plan names, etc.)
ID_JUNK = re.compile(
    r"(?:\.svg|\.png|\.md|release$|paid$|api$|-api$|and-|-and-|vibe|cli$|-cli$|"
    r"docs?$|-docs?$|small$|-small$|family$|-family$|page$|"
    r"microsoft|office|365|teams|slack|zoom|guard|shield|moderation|"
    r"available|latest-only|preview-only)"
)
# Variant suffixes folded into one family entry during clustering. Match is
# anchored at the END; each alternative is a plain suffix (leading "-").
# Version tokens like 3-1 / 3.2 are NOT stripped — only markers and dates.
VARIANT_SUFFIX = re.compile(
    r"(?:-(?:beta|alpha|preview|latest|reasoning|non-reasoning|"
    r"instruct|base|fast|paid|free|"
    r"high|low|medium|max|priority|xhigh|none|"
    r"\d{2}-\d{2}|\d{4}|\d{6}))+$"
)
# Size markers (-24b, -12b...) stripped only when followed by more suffixes;
# a trailing -flash/-mini/-pro/-nano is part of the family name.
SIZE_MARKER = re.compile(r"-\d+b(?=-)")


def family_of(mid):
    """Collapse a variant id to its family base.

    mistral-small-3.2-24b-instruct-2506 → mistral-small-3.2
    deepseek-v4.1-flash-1214 → deepseek-v4.1-flash (version + name kept)
    voxtral-mini-transcribe-3-1 → unchanged (3-1 is the version)
    """
    fam = SIZE_MARKER.sub("", mid)
    prev = None
    while fam != prev:
        prev = fam
        fam = VARIANT_SUFFIX.sub("", fam)
    return fam or mid
# A plausible API id: has a digit or version marker, no stray slashes/spaces
ID_PLAUSIBLE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9.]+)+$")


# Newest model currently in each registry — anything older than this in the
# docs is history we deliberately do not backfill; the watcher only surfaces
# ids that are NEWER than what the registry already serves.
BASELINES = {
    "openai": "6.3",
    "anthropic": "5.6",                # PR #6313 adds 5.6 on top of master's 4
    "google": "4.0",
    "xai": "4.20",                     # xai numbers 4.20 > 4.7 (their scheme)
    "mistral": "3.1",                  # PR #6316 adds 3.1 on top
    "deepseek": "4.1",
    "qwen": "3.8",
    # AI tools (they resell frontier models; baselines = newest catalog gen)
    "kiro": "5.6",                      # PR #6318 brings kiro to 5.6 Sonnet
    "windsurf": "4.7",
    "cursor": "4.6",
    "cline": "4.7",
    "trae": "3.1",
    "kimchi": "2.7",                    # kimi-k2.7 generation
    "agnes": "3.0",
}

# How many newest families to report per brand after clustering
TOP_N = 5


def _version_key(mid):
    """Sortable version tuple: numeric markers, ignoring date-like ones.

    Rules, in order:
    - 4+ digit runs ≥ 2000 (codestral-2508, claude-sonnet-4-20250514) are
      release dates → dropped.
    - 2-digit runs 20-99 followed by [-.] and a 1-2 digit run (ministral-24-1,
      24-05 style dates) are month-year markers → dropped.
    - runs immediately followed by b/B (7b, 12b, 24b sizes) or by fp (fp8)
      are capacities → dropped.
    - runs after 'v' at the string start (v0.2) are library versions of the
      docs site, not model generations → kept but they sort low."""
    s = mid
    # strip size/precision markers
    s = re.sub(r"-\d+b\b", "", s)
    s = re.sub(r"-?\d*(?:fp|awq|gptq)\d*", "", s, flags=re.I)
    # strip yy-mm / yy-mm style dates (2-digit year 20-99)
    s = re.sub(r"(?<![\d.])(2[0-9])[-._](0?[1-9]|1[0-2])(?![\d])", "", s)
    return tuple(int(p) for p in re.findall(r"\d+", s)
                 if not (len(p) >= 4 and int(p) >= 2000))


def newer_than_baseline(mid, baseline):
    """True when the id's version is strictly greater than the baseline's.

    Ids without digits (e.g. 'codestral') can't be ordered and are treated as
    not-newer — they are aliases the registry already covers or renames."""
    if not re.search(r"\d", mid):
        return False
    return _version_key(mid) > _version_key(baseline)


def clean_ids(raw):
    ids = {i for i in raw if len(i) > 4 and ID_PLAUSIBLE.match(i)}
    return {i for i in ids if not ID_JUNK.search(i)}


def scan(brand, cfg):
    print(f"== {brand}")
    candidates = clean_ids(web_search_models(brand, cfg))
    print(f"   {len(candidates):3d} ids from web search")
    for page in cfg["pages"]:
        text = fetch_page_text(page)
        if not text:
            continue
        ids = clean_ids(re.findall(cfg["pattern"], text.lower()))
        candidates |= ids
        print(f"   {len(ids):3d} ids from {page}")
    baseline = BASELINES.get(brand)
    if baseline:
        before = len(candidates)
        candidates = {c for c in candidates if newer_than_baseline(c, baseline)}
        print(f"   {before - len(candidates):3d} ids dropped as older-or-equal than baseline '{baseline}'")
    return candidates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pr", action="store_true", help="open PRs automatically")
    ap.add_argument("--brand", help="restrict to one brand")
    ap.add_argument("--daily", action="store_true",
                    help="deep scan: add capability/endpoint news search per brand")
    args = ap.parse_args()

    state = load_state()
    rev = sync_master()
    report = ["# Brand watcher report", ""]

    if args.daily:
        # Deep capability scan (daily): endpoint/protocol news that is not a
        # simple model id — e.g. OpenAI SIP/Realtime, new API surfaces.
        report.append("## capability scan (daily)")
        for topic in [
            "OpenAI Realtime API SIP telephony new endpoint",
            "Gemini API new capability Live API",
            "Anthropic Messages API new beta feature",
            "xAI Grok API new endpoint feature",
            "Mistral API new endpoint feature",
            "DeepSeek API new endpoint feature",
            "Qwen API new endpoint feature",
        ]:
            try:
                out = subprocess.run(
                    ["z-ai", "function", "-n", "web_search",
                     "-a", json.dumps({"query": topic, "num": 5})],
                    capture_output=True, text=True, timeout=60, check=True).stdout
                start = out.find("[")
                items = json.loads(out[start:out.rfind("]") + 1]) if start >= 0 else []
                cutoff = time.strftime("%Y-%m-")
                # keep only items dated in the last ~30 days (current month
                # plus the tail of the previous one is close enough for news)
                prev = time.strftime("%Y-%m", time.gmtime(time.time() - 30 * 86400))
                fresh = [i for i in items
                         if i.get("date", "") >= prev and i["date"] <= time.strftime("%Y-%m-%d")]
                if fresh:
                    report.append(f"- **{topic}**")
                    for i in fresh[:3]:
                        report.append(f"  - [{i.get('date')}] {i.get('name','')[:80]} — {i.get('url','')[:90]}")
            except Exception as e:
                print(f"  ! daily topic failed: {topic}: {e}", file=sys.stderr)
        report.append("")

    brands = {args.brand: BRANDS[args.brand]} if args.brand else BRANDS
    for brand, cfg in brands.items():
        try:
            in_repo = registry_models_at(rev, brand)
        except Exception:
            in_repo = set()
        found = scan(brand, cfg)
        candidates = found or set()
        # Only ids not already in the registry are interesting
        missing = sorted(candidates - {i for i in in_repo if i in candidates})
        missing = [m for m in missing if m not in state["processed"]]

        # Cluster variant ids into families so one release reads as one line:
        # grok-4.20-beta-0309-reasoning → family "grok-4.20".
        fams = {}
        lines_drop_note = None
        for m in missing:
            fams.setdefault(family_of(m), []).append(m)

        # Doc pages also list historical generations; keep only the families
        # whose version is within TOP_N of the highest version seen for the
        # brand, so old stock (mistral-v0.x, pixtral-12b...) drops out.
        def fam_rank(item):
            fam, _ = item
            return _version_key(fam)
        if fams:
            ordered = sorted(fams.items(), key=fam_rank, reverse=True)
            top_versions = [fam_rank((f, None)) for f, _ in ordered[:TOP_N]]
            cutoff = min(top_versions)
            kept = [(f, ms) for f, ms in ordered if fam_rank((f, None)) >= cutoff]
            dropped = len(fams) - len(kept)
            fams = dict(kept)
            if dropped:
                lines_drop_note = f"- {dropped} older families below the top-{TOP_N} version cutoff"
        else:
            lines_drop_note = None

        lines = [f"## {brand}", f"- upstream master registry ids: {len(in_repo)}"]
        if lines_drop_note:
            lines.append(lines_drop_note)
        if not fams:
            lines.append("- no new untracked model families found")
        for fam, members in sorted(fams.items()):
            key = fam if len(members) == 1 else f"{fam} ({len(members)} variants)"
            if fam in state["processed"] or key in state["processed"]:
                continue
            mentions = search_mentions(fam)
            state["processed"][key] = {
                "seen": time.strftime("%Y-%m-%d %H:%M:%S"),
                "members": members,
                "in_open_or_closed_pr": bool(mentions),
                "mentions": [f"{k}/{s}#{n}" for k, s, n, t in mentions],
            }
            if not mentions:
                lines.append(f"- NEW candidate: `{key}` (no PR/issue mention)")
            elif any(k == "PR" for k, s, n, t in mentions):
                lines.append(f"- skip (already in a PR): `{key}` → " +
                             ", ".join(f"{k}/{s}#{n}" for k, s, n, t in mentions[:3]))
            else:
                lines.append(f"- mentioned only in issues: `{key}` → " +
                             ", ".join(f"{k}/{s}#{n}" for k, s, n, t in mentions[:3]))
        report.extend(lines + [""])
        save_state(state)

    out = "\n".join(report)
    print(out)
    reports_dir = os.path.join(os.path.dirname(REPO_DIR), "download")
    with open(os.path.join(reports_dir, "brand-watcher-report.md"), "w") as f:
        f.write(out)
    print("\nreport saved to download/brand-watcher-report.md")


if __name__ == "__main__":
    main()
