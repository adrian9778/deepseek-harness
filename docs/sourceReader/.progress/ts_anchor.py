#!/usr/bin/env python3
"""TypeScript anchor verifier for sourceReader docs: locate/verify `path:symbol+offset`.

Resolution walks repo root, then the doc's own directory. Never guesses:
unresolved refs are reported NOT FOUND; symbol+offset pairs whose offset falls
outside the symbol's body end are reported OFFSET-OVERFLOW.
"""
import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))


def find_file(rel):
    for base in (REPO, os.path.dirname(os.path.abspath(__file__))):
        p = os.path.join(base, rel)
        if os.path.isfile(p):
            return p
    return None


DECL = re.compile(r'^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)\b')
METHOD = re.compile(r'^\s*(?:(?:private|public|protected|static|abstract|override|async)\s+)*(?:function\s+)?([A-Za-z_$][\w$]*)\s*\(')
STOP = {'if', 'for', 'while', 'switch', 'catch', 'return', 'function', 'constructor', 'super', 'typeof', 'new', 'await', 'throw', 'else', 'do'}


def decl_lines(lines):
    out = []
    for i, ln in enumerate(lines):
        m = DECL.match(ln)
        if not m:
            m = METHOD.match(ln)
            if m and m.group(1) in STOP:
                m = None
        if m:
            out.append((i, m.group(1)))
    return out


def body_end(lines, start):
    depth = 0
    seen = False
    for j in range(start, len(lines)):
        for ch in lines[j]:
            if ch == '{':
                depth += 1
                seen = True
            elif ch == '}':
                depth -= 1
        if seen and depth == 0:
            return j
    return len(lines) - 1


def check(ref):
    m = re.match(r'^(.*?):([A-Za-z_$][\w$.]*)\+(\d+)$', ref)
    if not m:
        return f"BAD FORMAT: {ref}"
    path, sym, off = m.group(1), m.group(2).split('.')[-1], int(m.group(3))
    f = find_file(path)
    if not f:
        return f"NO SUCH FILE: {path}"
    lines = open(f, encoding='utf-8').read().splitlines()
    hits = [(i, n) for i, n in decl_lines(lines) if n == sym]
    if not hits:
        return f"MISS: {sym} in {path}"
    if len(hits) > 1:
        return f"AMBIGUOUS: {sym} x{len(hits)} in {path}"
    i, _ = hits[0]
    end = body_end(lines, i)
    if off > end - i:
        return f"OFFSET-OVERFLOW: {sym}+{off} body-end offset={end - i}"
    return f"OK  {path}:{sym} decl L{i + 1} body-end L{end + 1} (+{end - i})"


if __name__ == '__main__':
    for r in sys.argv[1:]:
        print(check(r))
    sys.exit(0)