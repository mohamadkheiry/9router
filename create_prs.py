#!/usr/bin/env python3
"""Create the two pull requests against decolua/9router via the GitHub API."""
import json
import sys
import urllib.request

TOKEN = open("/home/z/my-project/scripts/.gh-token").read().strip()
API = "https://api.github.com"

def post(path, payload):
    req = urllib.request.Request(
        API + path,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "pr-creator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"_error": e.code, "_body": e.read().decode()[:500]}

pr1_body = open("/home/z/my-project/download/9router-prs/pr1-body.md").read()
pr2_body = open("/home/z/my-project/download/9router-prs/pr2-body.md").read()

prs = [
    {
        "title": "feat(logs): correlate console lines with a per-request id (#6305)",
        "head": "mohamadkheiry:feat/logs-request-id",
        "base": "master",
        "body": pr1_body,
    },
    {
        "title": "fix(antigravity): surface 403 TOS_VIOLATION bans and park the account (#6296)",
        "head": "mohamadkheiry:fix/antigravity-tos-violation",
        "base": "master",
        "body": pr2_body,
    },
]

for pr in prs:
    res = post("/repos/decolua/9router/pulls", pr)
    if res.get("_error"):
        print(f"FAILED {pr['title']}: HTTP {res['_error']} {res.get('_body')}")
    else:
        print(f"CREATED: {res.get('html_url')} (mergeable: {res.get('mergeable')}, state: {res.get('state')})")
