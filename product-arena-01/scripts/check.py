#!/usr/bin/env python3
"""Fidelity checks for a bilingual translation.

Checks per paragraph:
  numbers preserved / no invented numbers
  units preserved
  formulas, equation numbers and citation markers preserved
  negation cues preserved
  locked glossary terms rendered consistently

Writes <work>/qc.json. Exit 0 unless --strict is given.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
UNIT_RE = re.compile(
    r"(?<![A-Za-z])("
    r"mg|kg|µg|ug|ng|pg|mL|ml|µL|uL|L|mM|µM|uM|nM|pM|%|°C|℃|K|kDa|Da|"
    r"nm|µm|um|mm|cm|km|m|ms|s|min|h|Hz|kHz|MHz|Pa|kPa|MPa|GPa|eV|keV|MeV|"
    r"Gy|mSv|rpm|M|N|V|mA|W|J|kJ|cal|kcal"
    r")(?![A-Za-z])"
)
FORMULA_PATTERNS = [
    re.compile(r"\$[^$]+\$"),
    re.compile(r"\\\(.+?\\\)"),
    re.compile(r"\\[A-Za-z]+"),
    re.compile(r"\\begin\{[^}]+\}"),
]
EQNUM_RE = re.compile(r"(?:Eq\.|Equation|式)\s*\(?\d+(?:\.\d+)?\)?|\(\d+(?:\.\d+)?\)")
CITATION_PATTERNS = [
    re.compile(r"\[\d+(?:\s*[-,–]\s*\d+)*\]"),
    re.compile(r"\([A-Z][A-Za-z\-]+(?:\s+et al\.)?,?\s*\d{4}[a-z]?\)"),
    re.compile(r"\b[A-Z][A-Za-z\-]+\s+et al\."),
]
NEGATION_EN = [
    r"\bnot\b", r"\bno\b", r"\bnever\b", r"\bnone\b", r"\bneither\b", r"\bnor\b",
    r"\bwithout\b", r"\bcannot\b", r"\bcan't\b", r"\bdon't\b", r"\bdoesn't\b",
    r"\bdidn't\b", r"\bisn't\b", r"\baren't\b", r"\bwasn't\b", r"\bweren't\b",
    r"\bfail(?:ed|s)?\s+to\b", r"\black(?:s|ed)?\b", r"\babsent\b",
    r"\bexclud(?:e|es|ed|ing)\b", r"\bexcept\b", r"\bonly\b", r"\bsol(?:e|ely)\b",
    r"\bmerely\b",
]
NEGATION_ZH = ["不", "无", "未", "没", "没有", "非", "并非", "不能", "无法", "不含", "除外", "仅", "只"]


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def norm_number(value: str) -> str:
    return value.replace(",", "")


def extract_numbers(text: str) -> set[str]:
    return {norm_number(m.group(0)) for m in NUMBER_RE.finditer(text)}


def extract_units(text: str) -> set[str]:
    return {m.group(1) for m in UNIT_RE.finditer(text)}


def extract_formula_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for pattern in FORMULA_PATTERNS:
        tokens.extend(match.group(0) for match in pattern.finditer(text))
    # "Eq. (1)" / "式 (1)" -> keep only the number token "(1)"; the label is translatable.
    tokens.extend(f"({value})" for value in re.findall(r"\((\d+(?:\.\d+)?)\)", text))
    return tokens


def extract_citations(text: str) -> list[str]:
    tokens: list[str] = []
    for pattern in CITATION_PATTERNS:
        tokens.extend(re.sub(r"\s+", "", match.group(0)) for match in pattern.finditer(text))
    return tokens


def negation_count(text: str, english: bool) -> int:
    if english:
        return sum(len(re.findall(pattern, text, re.IGNORECASE)) for pattern in NEGATION_EN)
    return sum(text.count(cue) for cue in NEGATION_ZH)


def load_glossary(work: Path) -> list[dict]:
    path = work / "glossary.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Run fidelity checks on bilingual output.")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    work = Path(args.work)
    rows = read_jsonl(work / "bilingual.jsonl")
    if not rows:
        print("error: bilingual.jsonl is empty; run align.py first")
        return 1
    glossary = load_glossary(work)
    locked = [g for g in glossary if g.get("locked") and g.get("term_zh")]

    issues = []
    glossary_missing = []
    for row in rows:
        pid = row["pid"]
        source = row["source"]
        translation = row["translation"]

        if not translation:
            issues.append({"pid": pid, "kind": "missing_translation"})
            continue

        src_numbers = extract_numbers(source)
        dst_numbers = extract_numbers(translation)
        for value in sorted(src_numbers - dst_numbers):
            issues.append({"pid": pid, "kind": "number_missing", "value": value})
        for value in sorted(dst_numbers - src_numbers):
            issues.append({"pid": pid, "kind": "number_added", "value": value})

        for unit in sorted(extract_units(source) - extract_units(translation)):
            issues.append({"pid": pid, "kind": "unit_missing", "value": unit})

        for token in extract_formula_tokens(source):
            compact = re.sub(r"\s+", "", token)
            if compact and compact not in re.sub(r"\s+", "", translation):
                issues.append({"pid": pid, "kind": "formula_missing", "value": token[:80]})

        for token in extract_citations(source):
            if token and token not in re.sub(r"\s+", "", translation):
                issues.append({"pid": pid, "kind": "citation_missing", "value": token})

        if negation_count(source, english=True) > 0 and negation_count(translation, english=False) == 0:
            issues.append({"pid": pid, "kind": "negation_missing"})

        for term in locked:
            pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term["term_en"]) + r"(?![A-Za-z])", re.IGNORECASE)
            if pattern.search(source) and term["term_zh"] not in translation:
                glossary_missing.append({
                    "pid": pid,
                    "term_en": term["term_en"],
                    "expected_zh": term["term_zh"],
                })

    hard_kinds = {"missing_translation", "number_missing", "number_added", "unit_missing",
                  "formula_missing", "citation_missing"}
    hard_failures = [issue for issue in issues if issue["kind"] in hard_kinds]
    soft_issues = [issue for issue in issues if issue["kind"] not in hard_kinds]

    summary = {
        "ok": not hard_failures and not glossary_missing,
        "paragraphs": len(rows),
        "hard_failures": hard_failures,
        "soft_issues": soft_issues,
        "glossary_missing": glossary_missing,
        "human_review": [
            {"pid": row["pid"], "note": row.get("uncertainty") or row.get("notes")}
            for row in rows if (row.get("uncertainty") or row.get("notes"))
        ],
        "counts": {
            "hard_failures": len(hard_failures),
            "glossary_missing": len(glossary_missing),
            "soft_issues": len(soft_issues),
        },
    }
    (work / "qc.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": summary["ok"],
        "counts": summary["counts"],
        "glossary_missing_sample": glossary_missing[:5],
        "hard_failure_sample": hard_failures[:5],
    }, ensure_ascii=False, indent=2))
    return 1 if (args.strict and not summary["ok"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
