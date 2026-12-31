#!/usr/bin/env python3
"""Check status of candidate 9router issues and look for linked PRs."""
import json
import urllib.request

REPO = "decolua/9router"
CANDIDATES = [6305, 6252, 6228, 6289, 6285, 6296, 6220, 6212, 6279, 6247, 6243]

def get(url):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "contrib-check",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r), r.headers
    except urllib.error.HTTPError as e:
        return {"_error": e.code, "url": url}, {}

def main():
    # 1) recent PRs (2 pages, 200 items) to grep for keywords
    pr_titles = []
    for page in (1, 2):
        data, hdr = get(f"https://api.github.com/repos/{REPO}/pulls?state=all&sort=created&direction=desc&per_page=100&page={page}")
        if isinstance(data, list):
            for pr in data:
                pr_titles.append((pr["number"], pr["state"], pr["title"]))
            if hdr.get("Link") and 'rel="next"' in hdr["Link"]:
                continue
        else:
            print("PR list error:", data)
            break

    print("=== Recent PR scan (newest 200) ===")
    keywords = {
        6305: ["request id", "request_id", "requestid", "request-id"],
        6252: ["scroll", "shell scroll"],
        6289: ["cursor", "keychain"],
        6285: ["gzip", "content-encoding", "mitm"],
        6296: ["tos_violation", "tos violation", "403"],
        6220: ["ai ultra", "loopback", "oauth"],
        6212: ["nested combo", "modality"],
        6279: ["maxoutput", "max output"],
        6247: ["capabilit"],
        6243: ["quota cap", "hard quota"],
    }
    for num, state, title in pr_titles:
        t = title.lower()
        for issue, kws in keywords.items():
            if any(k in t for k in kws):
                print(f"  PR #{num} [{state}] (may relate to #{issue}): {title}")

    # 2) per-issue state + timeline (cross-referenced PRs)
    print("\n=== Candidate issues ===")
    for n in CANDIDATES:
        data, _ = get(f"https://api.github.com/repos/{REPO}/issues/{n}")
        if data.get("_error"):
            print(f"#{n}: HTTP {data['_error']}")
            continue
        state = data.get("state")
        title = data.get("title", "")[:90]
        comments = data.get("comments")
        closed_by = ""
        # timeline for cross-refs (linked PRs)
        tl, _ = get(f"https://api.github.com/repos/{REPO}/issues/{n}/timeline?per_page=100")
        cross = []
        if isinstance(tl, list):
            for ev in tl:
                if ev.get("event") == "cross-referenced":
                    src = ev.get("source", {}).get("issue", {})
                    if src.get("pull_request"):
                        cross.append(f'PR#{src.get("number")} "{src.get("title","")[:60]}"')
                elif ev.get("event") == "closed":
                    commit = ev.get("commit_id")
                    if commit:
                        closed_by = f"closed by commit {commit[:10]}"
        print(f"#{n} [{state}] {title}")
        print(f"    comments={comments} {'| ' + closed_by if closed_by else ''}")
        for c in cross:
            print(f"    xref: {c}")

if __name__ == "__main__":
    main()
