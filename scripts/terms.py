#!/usr/bin/env python3
"""Global terminology and abbreviation audit.

Checks:
  - every locked term keeps its preferred surface form across the manuscript;
  - abbreviations are defined at first use and used consistently;
  - the glossary has no conflicting preferred forms;
  - mixed-language spans are reported (CJK in an English manuscript).

Writes <work>/term_report.json.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ABBR_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,6}\b")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DEFINITION_AFTER = re.compile(r"^\s*\(([^)]{3,80})\)")
DEFINITION_BEFORE = re.compile(r"([A-Za-z][A-Za-z0-9 ,\-]{3,80})\s*$")


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_json(path: Path, default):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def term_variants(paragraphs: list[dict], term: str, preferred: str) -> list[dict]:
    pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.IGNORECASE)
    variants = []
    for paragraph in paragraphs:
        for match in pattern.finditer(paragraph["text"]):
            found = match.group(0)
            if found != preferred:
                variants.append({
                    "pid": paragraph["pid"],
                    "found": found,
                    "expected": preferred,
                })
    return variants


def abbreviation_audit(paragraphs: list[dict]) -> list[dict]:
    first_seen: dict[str, dict] = {}
    for paragraph in paragraphs:
        for match in ABBR_RE.finditer(paragraph["text"]):
            abbr = match.group(0)
            if abbr in first_seen:
                continue
            start, end = match.start(), match.end()
            before = paragraph["text"][max(0, start - 90):start]
            after = paragraph["text"][end:end + 90]
            defined = bool(DEFINITION_AFTER.search(after)) or bool(DEFINITION_BEFORE.search(before))
            first_seen[abbr] = {
                "abbr": abbr,
                "pid": paragraph["pid"],
                "defined_at_first_use": defined,
                "context": paragraph["text"][max(0, start - 60):end + 80],
            }
    return list(first_seen.values())


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit terminology and abbreviations.")
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args()

    work = Path(args.work)
    paragraphs = read_jsonl(work / "paragraphs.jsonl")
    glossary = read_json(work / "glossary.json", [])
    if not paragraphs:
        print("error: paragraphs.jsonl is empty; run extract.py first")
        return 1

    locked = [g for g in glossary if g.get("locked") and g.get("term_zh")]
    term_rows = []
    for term in locked:
        variants = term_variants(paragraphs, term["term_en"], term["term_zh"])
        total = sum(
            1 for paragraph in paragraphs
            for _ in re.finditer(r"(?<![A-Za-z])" + re.escape(term["term_en"]) + r"(?![A-Za-z])", paragraph["text"], re.IGNORECASE)
        )
        term_rows.append({
            "term_en": term["term_en"],
            "preferred": term["term_zh"],
            "occurrences": total,
            "variant_count": len(variants),
            "variants": variants[:10],
        })

    conflicts = {}
    for term in glossary:
        key = term["term_en"].lower()
        conflicts.setdefault(key, set()).add(term.get("term_zh", ""))
    glossary_conflicts = [
        {"term_en": key, "preferred_forms": sorted(value)}
        for key, value in conflicts.items() if len(value) > 1
    ]

    abbreviations = abbreviation_audit(paragraphs)
    undefined = [item for item in abbreviations if not item["defined_at_first_use"]]

    cjk_paragraphs = [
        paragraph["pid"] for paragraph in paragraphs
        if CJK_RE.search(paragraph["text"])
    ]

    report = {
        "locked_terms": len(locked),
        "term_variants": term_rows,
        "term_variant_total": sum(row["variant_count"] for row in term_rows),
        "glossary_conflicts": glossary_conflicts,
        "abbreviations": abbreviations,
        "undefined_abbreviations": undefined,
        "mixed_language_pids": cjk_paragraphs,
        "ok": not any(row["variant_count"] for row in term_rows) and not glossary_conflicts,
    }
    (work / "term_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": report["ok"],
        "locked_terms": report["locked_terms"],
        "term_variant_total": report["term_variant_total"],
        "glossary_conflicts": len(glossary_conflicts),
        "abbreviations": len(abbreviations),
        "undefined_abbreviations": len(undefined),
        "mixed_language_pids": cjk_paragraphs,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
