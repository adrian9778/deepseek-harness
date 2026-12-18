#!/usr/bin/env python3
"""
Validate TypeScript symbol+offset anchors against source files.

Usage: python ts_anchor.py <anchor>
  anchor format: path/to/file.ts:SymbolName+offset
  e.g., packages/jobs/jobs/src/index.ts:JobRegistry+0

Exit codes:
  0 = OK (symbol found at expected location)
  1 = NOT FOUND (symbol not found in file)
  2 = OFFSET MISMATCH (symbol found but at different line)
  3 = FILE NOT FOUND
  4 = INVALID ANCHOR FORMAT
"""

import sys
import re
from pathlib import Path
from typing import Optional, Tuple


def repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    raise SystemExit("ts_anchor.py: cannot locate repository root from script location")


def parse_anchor(anchor: str) -> Optional[Tuple[str, str, int]]:
    """Parse anchor string into (filepath, symbol, offset).

    ``symbol`` keeps its ``Class.member`` form so the member is resolved inside
    that class rather than at the first same-named declaration in the file.
    """
    # Pattern: filepath:SymbolName+offset
    match = re.match(r'^(.+?):([A-Za-z_][A-Za-z0-9_.]*)\+(\d+)$', anchor)
    if not match:
        return None
    filepath, symbol, offset = match.groups()
    return filepath, symbol, int(offset)


def _declaration_patterns(symbol: str) -> list:
    escaped = re.escape(symbol)
    return [
        # class ClassName (including abstract and export default class)
        rf'^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+{escaped}\b',
        # interface InterfaceName
        rf'^\s*(?:export\s+)?(?:default\s+)?interface\s+{escaped}\b',
        # type TypeName =
        rf'^\s*(?:export\s+)?(?:default\s+)?type\s+{escaped}\b',
        # function functionName
        rf'^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+{escaped}\b',
        # const/let/var name = (function|async|arrow)
        rf'^\s*(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+{escaped}\s*=\s*(?:async\s+)?(?:function|\([^)]*\)\s*=>)',
        # const/let/var name = value (constants, object literals, primitives) — also allows type annotation `: type =`
        rf'^\s*(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+{escaped}\s*(?::\s*[^=]+)?=',
        # method: methodName( - with modifiers like private/protected/public/static/async/override
        # supports generator methods: private async * methodName(
        rf'^\s*(?:export\s+)?(?:default\s+)?(?:public|private|protected|static|async|override\s+)*\s*(?:async\s+)?\*?\s*{escaped}\s*(?:<[^>(]*>)?\s*\(',
        # methodName: (
        rf'^\s*{escaped}\s*:\s*(?:async\s+)?\*?\s*(?:function|\([^)]*\)\s*=>)',
        # get/set methodName
        rf'^\s*(?:get|set)\s+{escaped}\s*\(',
        # enum EnumName
        rf'^\s*(?:export\s+)?(?:default\s+)?enum\s+{escaped}\b',
        # namespace NamespaceName
        rf'^\s*(?:export\s+)?(?:default\s+)?namespace\s+{escaped}\b',
    ]


def _member_patterns(member: str) -> list:
    """Declarations that can only be a class member, never a local binding.

    Locals such as ``const route = ...`` inside a method body are excluded: a
    ``Class.member`` anchor names a member, and a same-named local must not
    satisfy it.
    """
    escaped = re.escape(member)
    return [
        # methodName( / async methodName( / *methodName( / override methodName(
        # The trailing group also admits bodyless interface and abstract signatures.
        rf'^  (?:public |private |protected |static |async |override |readonly |abstract )*\*?\s*{escaped}\s*(?:<[^>(]*>)?\s*\(',
        # get/set methodName
        rf'^  (?:public |private |protected |static |abstract )*(?:get|set)\s+{escaped}\s*\(',
        # property: name: T / name?: T / name!: T / name = value
        rf'^  (?:public |private |protected |static |readonly |declare |abstract )*{escaped}\s*[?!]?\s*(?::|=)',
    ]


def _find_declaration(lines: list, symbol: str, start: int = 1, member: bool = False) -> Optional[int]:
    """First line at or after ``start`` (1-based) declaring ``symbol``."""
    patterns = _member_patterns(symbol) if member else _declaration_patterns(symbol)
    for i in range(start - 1, len(lines)):
        for pattern in patterns:
            if re.search(pattern, lines[i]):
                return i + 1
    return None


def _body_end(lines: list, start: int) -> int:
    """Line of the closing brace matching the block opened at ``start``.

    Brace counting is a heuristic over raw text, so an unbalanced line simply
    widens the span to the end of the file; that only relaxes the offset check,
    it never reports a false mismatch.

    Scanning begins at the declaration line so a one-line body (``{ ... }``) or
    a brace that trails the parameter list on that line still opens the block.
    Braces inside a parameter list are ignored: a default such as
    ``options: AgentOptions = {}`` would otherwise open and close the block
    before the body starts.
    """
    opener_line = None
    opener_col = 0
    for i in range(start - 1, len(lines)):
        line = lines[i]
        # The body opens at the last `{` on the line that ends the signature: a
        # return type such as `): { start: SessionSeq } | null {` also contains
        # braces, and only the trailing one starts the body.
        if '{' in line and line.rstrip().endswith('{'):
            opener_line = i
            opener_col = line.rindex('{')
            break
    if opener_line is None:
        return len(lines)

    # The opener itself counts, so scanning starts one column past it at depth 1.
    depth = 1
    for i in range(opener_line, len(lines)):
        line = lines[i]
        begin = opener_col + 1 if i == opener_line else 0
        for char in line[begin:]:
            if char == '{':
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0:
                    return i + 1
    return len(lines)


def find_symbol_in_file(filepath: str, symbol: str) -> Optional[Tuple[int, int]]:
    """
    Locate a symbol declaration and the last line it may point at.

    ``Class.member`` resolves the member *inside* that class, so an earlier
    same-named declaration in the same file cannot satisfy the anchor.

    Returns ``(declaration_line, span_end_line)`` 1-based, or None if not found.
    """
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            lines = f.readlines()
    except FileNotFoundError:
        return None

    if '.' in symbol:
        owner, member = symbol.split('.', 1)
        owner_line = _find_declaration(lines, owner)
        if owner_line is None:
            return None
        member_line = _find_declaration(lines, member, start=owner_line, member=True)
        if member_line is None:
            return None
        owner_end = _body_end(lines, owner_line)
        if member_line > owner_end:
            return None
        return member_line, _body_end(lines, member_line)

    declaration_line = _find_declaration(lines, symbol)
    if declaration_line is None:
        return None
    return declaration_line, _body_end(lines, declaration_line)


def validate_anchor(workspace_root: Path, anchor: str) -> Tuple[int, str]:
    """
    Validate a single anchor.
    Returns (exit_code, message).
    """
    parsed = parse_anchor(anchor)
    if not parsed:
        return 4, f"INVALID FORMAT: {anchor}"

    filepath, symbol, offset = parsed
    full_path = workspace_root / filepath

    if not full_path.exists():
        return 3, f"FILE NOT FOUND: {filepath}"

    located = find_symbol_in_file(str(full_path), symbol)
    if located is None:
        return 1, f"NOT FOUND: {symbol} in {filepath}"
    line_num, span_end = located

    expected_line = line_num + offset
    with open(full_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    if expected_line > span_end:
        return 2, (
            f"OFFSET MISMATCH: {symbol} declares at line {line_num} and ends at line {span_end}, "
            f"so +{offset} points to line {expected_line}, past the declaration"
        )

    context_line = lines[expected_line - 1].rstrip()
    return 0, f"OK: {symbol} at line {line_num} (offset {offset} -> line {expected_line}): {context_line}"


def main():
    if len(sys.argv) != 2:
        print("Usage: python ts_anchor.py <anchor>", file=sys.stderr)
        print("  anchor format: path/to/file.ts:SymbolName+offset", file=sys.stderr)
        sys.exit(4)

    anchor = sys.argv[1]
    workspace_root = repo_root()

    exit_code, message = validate_anchor(workspace_root, anchor)
    print(message)
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
