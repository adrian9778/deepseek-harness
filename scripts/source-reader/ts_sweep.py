#!/usr/bin/env python3
"""Full-library anchor sweep: extract every `packages/...:Symbol+offset` anchor
from the given markdown files, dedupe, and validate each with ts_anchor.py.

Usage: python scripts/source-reader/ts_sweep.py <md-file-or-dir>...
Exit code 1 iff any anchor fails validation or any bare line number is found.
"""

import re
import subprocess
import sys
from pathlib import Path

ANCHOR_RE = re.compile(r"`(packages/[^`\s]+:\w+(?:\.\w+)?\+\d+(?:\+\d+)?)`")
# Table form: | # | `Symbol+offset` | `packages/path` | (path cell may or may not be backticked)
TABLE_RE = re.compile(
    r"\|\s*\d+\s*\|\s*`(\w+(?:\.\w+)*\+\d+(?:\+\d+)?)`\s*\|\s*`?(packages/[^`|\s]+)`?\s*\|"
)
BARE_RE = re.compile(r"(?<![\w.:/+])(?:src/|packages/)[^\s`]*\.ts:(?!//)\d+(?![+\d])")


def repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    raise SystemExit("ts_sweep.py: cannot locate repository root from script location")


def collect_files(args):
    files = []
    for a in args:
        p = Path(a)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.md")))
        else:
            files.append(p)
    return [f for f in files if f.is_file() and ".progress" not in f.parts]


def main():
    files = collect_files(sys.argv[1:])
    anchors = set()
    bare_hits = []
    for f in files:
        text = f.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), 1):
            anchors.update(m.group(1) for m in ANCHOR_RE.finditer(line))
            anchors.update(f"{m.group(2)}:{m.group(1)}" for m in TABLE_RE.finditer(line))
            if BARE_RE.search(line) and "ts_anchor.py" not in line and "ts_sweep.py" not in line:
                bare_hits.append(f"{f}:{line_no}: {line.strip()[:120]}")

    script = Path(__file__).with_name("ts_anchor.py")
    bad = []
    for a in sorted(anchors):
        r = subprocess.run(
            [sys.executable, str(script), a],
            capture_output=True,
            text=True,
            cwd=repo_root(),
        )
        if r.returncode != 0:
            bad.append(f"BAD {a} :: {r.stdout.strip()[:200]}")

    print(f"files={len(files)} unique_anchors={len(anchors)} BAD={len(bad)} BARE={len(bare_hits)}")
    for b in bad:
        print(b)
    for b in bare_hits:
        print("BARE", b)
    sys.exit(1 if bad or bare_hits else 0)


if __name__ == "__main__":
    main()
