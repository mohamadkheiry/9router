#!/usr/bin/env python3
"""Create the i18n sync PR against decolua/9router via the GitHub API."""
import json
import urllib.request

TOKEN = open("/home/z/my-project/scripts/.gh-token").read().strip()

payload = {
    "title": "i18n(fa): sync Persian README with the per-key usage API doc",
    "head": "mohamadkheiry:i18n/sync-fa-readme",
    "base": "master",
    "body": (
        "The English README gained a `Retrieve per-key usage with the dashboard API` bullet "
        "(linking docs/usage-by-key.md, commit 5c916b6) after the Persian translation was "
        "merged in 02ccdc2d. Mirror that one line in `i18n/README.fa_IR.md` so the two "
        "READMEs stay in sync — the rest of the translation already matches the current "
        "English structure.\n\n"
        "- one-line addition to the `📊 تحلیل استفاده` (Usage Analytics) bullet list\n"
        "- no code changes; docs only\n"
    ),
}

req = urllib.request.Request(
    "https://api.github.com/repos/decolua/9router/pulls",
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
        res = json.load(r)
    print("CREATED:", res.get("html_url"), "| state:", res.get("state"))
except urllib.error.HTTPError as e:
    print("FAILED:", e.code, e.read().decode()[:300])
