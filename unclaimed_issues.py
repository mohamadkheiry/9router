#!/usr/bin/env python3
"""Find open 9router issues that nobody has claimed with a PR yet.

For each open issue (not a PR) created within --days:
  * collect cross-referenced PRs from the timeline (GraphQL)
  * search open PR bodies for "#<n>" / "Refs #<n>" (REST search)
An issue is CLAIMED if any open PR references it.
Prints a compact table of UNCLAIMED issues, newest first.

Usage: python3 unclaimed_issues.py [--days 20] [--limit 120] [--all] [--json out.json]
Token: /home/z/my-project/.secrets/gh_token (or GH_TOKEN env)
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

UPSTREAM = "decolua/9router"
TOKEN_FILE = "/home/z/my-project/.secrets/gh_token"


def token():
    if os.environ.get("GH_TOKEN"):
        return os.environ["GH_TOKEN"].strip()
    with open(TOKEN_FILE) as f:
        return f.read().strip()


def api(url, data=None):
    headers = {"Authorization": f"Bearer {token()}", "Accept": "application/vnd.github+json",
               "User-Agent": "unclaimed-issues"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None,
                                 headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def list_open_issues(days, limit):
    since = subprocess.run(["date", "-d", f"-{days} days", "+%Y-%m-%d"],
                           capture_output=True, text=True).stdout.strip()
    q = f"repo:{UPSTREAM} is:issue is:open created:>={since}"
    items, page = [], 1
    while len(items) < limit:
        data = api(f"https://api.github.com/search/issues?q={urllib.parse.quote(q)}"
                   f"&sort=created&order=desc&per_page=100&page={page}")
        got = data.get("items", [])
        items.extend(got)
        if len(got) < 100:
            break
        page += 1
    return items[:limit]


def cross_ref_prs(number):
    """Open PRs that cross-reference this issue, via GraphQL timeline."""
    q = """query($n:Int!){ repository(owner:"decolua",name:"9router"){
      issue(number:$n){ timelineItems(last:60,itemTypes:[CROSS_REFERENCED_EVENT]){
        nodes{ ... on CrossReferencedEvent{ source{ ... on PullRequest{ number state isDraft title } } } } } } } }"""
    try:
        data = api("https://api.github.com/graphql", {"query": q, "variables": {"n": number}})
        nodes = data["data"]["repository"]["issue"]["timelineItems"]["nodes"]
    except Exception as e:
        print(f"  ! xref fail #{number}: {e}", file=sys.stderr)
        return []
    return [src for nd in nodes if isinstance((src := (nd or {}).get("source")), dict) and src.get("number")]


def prs_mentioning(number):
    """Open PRs whose body/title mention the issue number (REST search)."""
    q = f"repo:{UPSTREAM} is:pr is:open {number} in:body,title"
    try:
        data = api(f"https://api.github.com/search/issues?q={urllib.parse.quote(q)}&per_page=20")
    except Exception:
        return []
    out = []
    for it in data.get("items", []):
        body = (it.get("title", "") + " " + (it.get("body") or ""))
        if re.search(rf"#\s?{number}\b(?!\d)|\b{number}\b", body):
            out.append({"number": it["number"], "state": "OPEN", "isDraft": it.get("draft", False),
                        "title": it["title"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--limit", type=int, default=120)
    ap.add_argument("--all", action="store_true", help="print claimed ones too")
    ap.add_argument("--json", help="write results to this json file")
    a = ap.parse_args()

    issues = list_open_issues(a.days, a.limit)
    print(f"open issues (last {a.days}d): {len(issues)}", file=sys.stderr)

    rows = []
    for it in issues:
        n = it["number"]
        labels = [l["name"] for l in it.get("labels", [])]
        open_prs = [p for p in cross_ref_prs(n) if p.get("state") == "OPEN"] + prs_mentioning(n)
        claimed = bool(open_prs)
        rows.append({
            "number": n, "title": it["title"], "created": it["created_at"][:10],
            "comments": it.get("comments", 0), "labels": labels,
            "assignees": [x["login"] for x in it.get("assignees", [])],
            "claimed": claimed,
            "prs": sorted({p["number"] for p in open_prs}),
        })
        if a.all or not claimed:
            flag = "CLAIMED" if claimed else "free   "
            prs = ",".join(f"#{p}" for p in sorted({p['number'] for p in open_prs})) or "-"
            print(f"{flag} #{n:<5} {it['created_at'][:10]} c={it.get('comments',0):<2} "
                  f"[{','.join(labels) or '-'}] prs={prs} :: {it['title'][:80]}")

    free = [r for r in rows if not r["claimed"]]
    print(f"\nUNCLAIMED: {len(free)} / {len(rows)}", file=sys.stderr)
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"generated": subprocess.run(["date", "-Iseconds"], capture_output=True,
                                                   text=True).stdout.strip(), "issues": rows}, f, indent=1)


if __name__ == "__main__":
    main()
