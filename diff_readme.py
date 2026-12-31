#!/usr/bin/env python3
"""Diff section headings of the English README vs the Farsi translation."""
import re

def headings(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    out = []
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            out.append((len(m.group(1)), m.group(2).strip()))
    return out

en = headings("README.md")
fa = headings("i18n/README.fa_IR.md")
print(f"EN headings: {len(en)} | FA headings: {len(fa)}")

# Walk both lists; report mismatches by position
i = j = 0
mismatches = 0
while i < len(en) and j < len(fa):
    e, f = en[i], fa[j]
    if e[0] != f[0]:
        print(f"LEVEL MISMATCH at pos {i}: EN={e} FA={f}")
        mismatches += 1
    i += 1
    j += 1
if i < len(en):
    for h in en[i:]:
        print(f"MISSING in FA: {'#'*h[0]} {h[1]}")
        mismatches += 1
if j < len(fa):
    for h in fa[j:]:
        print(f"EXTRA in FA: {'#'*h[0]} {h[1]}")
        mismatches += 1
print(f"total structural mismatches: {mismatches}")
