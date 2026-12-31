#!/usr/bin/env python3
"""Add (or remove) a registry file entry in open-sse/providers/registry/index.js.

The index is NOT plain alphabetical: identifier numbers follow append order,
some ids carry letter suffixes (p68z), and commented-out entries with
explanations must be preserved. So this script only appends:

    import pNNN from "./<file>.js";
      -> end of the import block
    pNNN,
      -> end of the export array

Usage: python3 regen_registry_index.py <file.js> [--remove]
"""
import re
import sys
from pathlib import Path

INDEX = Path("/home/z/my-project/9router/open-sse/providers/registry/index.js")


def next_ident(src):
    nums = [int(m) for m in re.findall(r"\bp(\d+)[a-z]?\b", src)]
    return f"p{max(nums) + 1}" if nums else "p0"


def main():
    fname = sys.argv[1]
    remove = "--remove" in sys.argv
    src = INDEX.read_text()
    ident = next_ident(src)

    if remove:
        src = re.sub(rf'\nimport \w+ from "\./{re.escape(fname)}";', "", src)
        # Drop the identifier from the export array (first bare occurrence).
        m = re.search(rf'^\s*(\w+),\s*$', src, flags=re.M)
        ids = re.findall(r'import (\w+) from "\./' + re.escape(fname) + '"', src)
        for i in ids:
            src = re.sub(rf"^\s*{i},\s*$", "", src, count=1, flags=re.M)
        INDEX.write_text(src)
        print(f"removed {fname} ({ids})")
        return

    assert f'"{fname}"' not in src, f"{fname} already imported"
    src = src.replace('import p161 from "./chatgpt.js";',
                      f'import p161 from "./chatgpt.js";\nimport {ident} from "./{fname}";', 1)
    src = src.replace("  p161,\n];", f"  p161,\n  {ident},\n];", 1)
    INDEX.write_text(src)
    print(f"added {fname} as {ident}")


if __name__ == "__main__":
    main()
