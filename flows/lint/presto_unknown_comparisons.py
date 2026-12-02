#!/usr/bin/env python3
"""Reject literal X/Z comparisons that PRESTO can fold incorrectly (ELAB-310)."""

import argparse
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
IGNORED = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"')
LITERAL = re.compile(
    r"(?<![\w$'])(?:[0-9][0-9_]*\s*)?'"
    r"(?:[sS]?[bBoOdDhH]\s*[0-9a-fA-F_xXzZ?]+|[xXzZ?])(?![\w$'])"
)
# Wildcard equality (==?/!=?) and casez items have different language semantics.
OPERATOR = r"(?:===|!==|==|!=)(?![=?])"
BEFORE_LITERAL = re.compile(rf"(?P<operator>{OPERATOR})\s*(?:\(\s*)*$")
AFTER_LITERAL = re.compile(rf"\s*(?:\)\s*)*(?P<operator>{OPERATOR})")


def find_unknown_comparisons(sources):
    findings = []
    for path in sorted(set(Path(source) for source in sources)):
        source = path.read_text()
        # Keep offsets and line numbers while ignoring comments and string contents.
        text = IGNORED.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), source)
        for literal in LITERAL.finditer(text):
            if not re.search(r"[xXzZ?]", literal[0]):
                continue
            comparison = BEFORE_LITERAL.search(text[:literal.start()])
            if comparison is None:
                comparison = AFTER_LITERAL.match(text[literal.end():])
            if comparison is None:
                continue
            offset = literal.start()
            findings.append(dict(path=path, line=text.count("\n", 0, offset) + 1,
                column=offset - text.rfind("\n", 0, offset), literal=literal[0],
                operator=comparison["operator"]))
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl-root", type=Path, action="append",
                        help="RTL tree to audit (repeatable; defaults to src/rtl and src/gen).")
    parser.add_argument("--source", type=Path, action="append",
                        help="Audit exactly these synthesis inputs (repeatable).")
    args = parser.parse_args()
    roots = args.rtl_root or [ROOT / "src/rtl", ROOT / "src/gen"]
    sources = args.source if args.source is not None else sorted({
        path for root in roots for path in root.rglob("*.sv")})
    if not sources:
        parser.error("No SystemVerilog sources selected")
    try:
        findings = find_unknown_comparisons(sources)
    except OSError as error:
        parser.error(str(error))
    for finding in findings:
        path = finding["path"]
        if path.is_relative_to(ROOT):
            path = path.relative_to(ROOT)
        print(f"{path}:{finding['line']}:{finding['column']}: "
              f"comparison {finding['operator']} against {finding['literal']} "
              "is not PRESTO portable (ELAB-310); test for binary values instead.")
    if findings:
        print(f"PRESTO unknown-comparison check failed: {len(findings)} finding(s). "
              "Regenerate exported RTL bundles after fixing their sources.")
        return 1
    print(f"PRESTO unknown-comparison check passed: {len(sources)} SystemVerilog files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
