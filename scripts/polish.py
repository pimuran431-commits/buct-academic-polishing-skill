#!/usr/bin/env python3
"""Sentence-level polishing diff with hedge and fact-preservation checks.

Inputs:
  <work>/paragraphs.jsonl   from extract.py
  <work>/polished.jsonl     written by the Agent: {"pid","revised","notes","uncertainty"}

Outputs:
  <work>/sentences.jsonl
  <work>/changes.jsonl
  <work>/polished_paragraphs.jsonl
  <work>/bilingual.jsonl
  <work>/hedge_report.json
  <work>/qc.json
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import extract_citations, extract_numbers, extract_units, load_glossary, negation_count  # noqa: E402
from hedge import direction as hedge_direction  # noqa: E402

TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[.'’\-][A-Za-z0-9]+)*|[^\sA-Za-z0-9]")
CITATION_RE = re.compile(r"\[\d+(?:\s*[-,–]\s*\d+)*\]|\([A-Z][A-Za-z\-]+(?:\s+et al\.)?,?\s*\d{4}\)")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

PROTECT_RE = re.compile(
    r"(\$\$.*?\$\$|\$[^$]+\$|\\\[.*?\\\]|\\\(.*?\\\)|\\begin\{.*?\}.*?\\end\{.*?\}|"
    r"\\[A-Za-z]+\{[^}]*\}|`[^`]+`|```.*?```)",
    re.DOTALL,
)

ABBREVIATIONS = ["e.g.", "i.e.", "et al.", "Fig.", "Figs.", "Eq.", "Eqs.", "vs.", "Dr.", "Prof.", "Inc.", "Ltd.", "No.", "Ref.", "Refs."]


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text)


def spans(tokens: list[str], start: int, end: int) -> str:
    return " ".join(tokens[start:end]).strip()


def protect(text: str) -> tuple[str, list[str]]:
    protected: list[str] = []

    def stash(match: re.Match) -> str:
        protected.append(match.group(0))
        return f" @@PROTECTED{len(protected) - 1}@@ "

    return PROTECT_RE.sub(stash, text), protected


def restore(text: str, protected: list[str]) -> str:
    for index, value in enumerate(protected):
        text = text.replace(f"@@PROTECTED{index}@@", value)
    return text


def split_sentences(text: str) -> list[str]:
    temp, protected = protect(text)
    for index, abbr in enumerate(ABBREVIATIONS):
        temp = temp.replace(abbr, abbr.replace(".", "@@DOT@@"))
    temp = re.sub(r"(\d)\.(\d)", r"\1@@DOT@@\2", temp)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\[])", temp)
    out = []
    for part in parts:
        for abbr in ABBREVIATIONS:
            part = part.replace(abbr.replace(".", "@@DOT@@"), abbr)
        part = part.replace("@@DOT@@", ".")
        out.append(restore(part, protected).strip())
    return [item for item in out if item]


def reason_for(kind: str, original: str, revised: str) -> str:
    if kind == "number":
        return f"数字变化：{original} -> {revised}；数字不得改变"
    if kind == "unit":
        return f"单位变化：{original} -> {revised}；单位不得改变"
    if kind == "citation":
        return f"引用标记变化：{original} -> {revised}；引用不得改变"
    if kind == "hedging":
        return "限定强度发生变化；需人工确认是否符合作者原意"
    if kind == "terminology":
        return "术语形式变化；需与锁定术语一致"
    if kind == "punctuation":
        return "标点或格式调整"
    return "语法、句法或措辞调整，保持原意"


def classify_span(original: str, revised: str, locked_terms: list[str]) -> str:
    if extract_numbers(original) != extract_numbers(revised):
        return "number"
    if CITATION_RE.findall(original) != CITATION_RE.findall(revised):
        return "citation"
    if extract_units(original) != extract_units(revised):
        return "unit"
    if hedge_direction(original, revised)["verdict"] in {"strengthened", "weakened"}:
        return "hedging"
    for term in locked_terms:
        pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.IGNORECASE)
        if pattern.search(original) or pattern.search(revised):
            return "terminology"
    if re.sub(r"[A-Za-z0-9\s]", "", original) != re.sub(r"[A-Za-z0-9\s]", "", revised):
        return "punctuation"
    return "grammar"


def sentence_pairs(source: str, revised: str) -> list[tuple[str, str]]:
    src = split_sentences(source)
    dst = split_sentences(revised)
    matcher = difflib.SequenceMatcher(None, src, dst, autojunk=False)
    pairs: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            pairs.extend(zip(src[i1:i2], dst[j1:j2]))
        elif tag == "replace":
            for offset in range(max(i2 - i1, j2 - j1)):
                left = src[i1 + offset] if i1 + offset < i2 else ""
                right = dst[j1 + offset] if j1 + offset < j2 else ""
                pairs.append((left, right))
        elif tag == "delete":
            pairs.extend((item, "") for item in src[i1:i2])
        elif tag == "insert":
            pairs.extend(("", item) for item in dst[j1:j2])
    return pairs


def main() -> int:
    parser = argparse.ArgumentParser(description="Sentence-level polishing diff and checks.")
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args()

    work = Path(args.work)
    paragraphs = read_jsonl(work / "paragraphs.jsonl")
    revised_rows = read_jsonl(work / "polished.jsonl")
    if not paragraphs:
        print("error: paragraphs.jsonl is empty; run extract.py first")
        return 1

    glossary = load_glossary(work)
    locked = [g for g in glossary if g.get("locked") and g.get("term_zh")]
    locked_terms = [g["term_en"] for g in locked]
    revised_by_pid = {row.get("pid"): row for row in revised_rows if row.get("pid")}

    sentence_rows: list[dict] = []
    change_rows: list[dict] = []
    polished: list[dict] = []
    bilingual: list[dict] = []
    hedge_report: list[dict] = []
    hard_failures: list[dict] = []
    soft_issues: list[dict] = []
    missing = [p["pid"] for p in paragraphs if p["pid"] not in revised_by_pid]

    for paragraph in paragraphs:
        pid = paragraph["pid"]
        source = paragraph["text"]
        row = revised_by_pid.get(pid, {})
        revised = (row.get("revised") or "").strip()
        if not revised:
            revised = source
            hard_failures.append({"pid": pid, "kind": "missing_revision"})

        # protected spans must survive
        _, protected = protect(source)
        for span in protected:
            if span not in revised:
                hard_failures.append({"pid": pid, "kind": "protected_span_missing", "value": span[:80]})

        # paragraph-level hedge and fact checks
        hedge = hedge_direction(source, revised)
        hedge_report.append({"pid": pid, **hedge})
        if hedge["verdict"] in {"strengthened", "weakened"}:
            soft_issues.append({"pid": pid, "kind": "hedge_strength_changed", "verdict": hedge["verdict"]})

        if extract_numbers(source) != extract_numbers(revised):
            for value in sorted(extract_numbers(source) - extract_numbers(revised)):
                hard_failures.append({"pid": pid, "kind": "number_missing", "value": value})
            for value in sorted(extract_numbers(revised) - extract_numbers(source)):
                hard_failures.append({"pid": pid, "kind": "number_added", "value": value})
        for unit in sorted(extract_units(source) - extract_units(revised)):
            hard_failures.append({"pid": pid, "kind": "unit_missing", "value": unit})
        for token in extract_citations(source):
            if token not in re.sub(r"\s+", "", revised):
                hard_failures.append({"pid": pid, "kind": "citation_missing", "value": token})
        if negation_count(source, english=True) > 0 and negation_count(revised, english=True) == 0:
            hard_failures.append({"pid": pid, "kind": "negation_missing"})
        for term in locked:
            pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term["term_en"]) + r"(?![A-Za-z])", re.IGNORECASE)
            if pattern.search(source) and term["term_zh"].lower() not in revised.lower():
                soft_issues.append({
                    "pid": pid, "kind": "terminology_drift",
                    "term_en": term["term_en"], "expected_form": term["term_zh"],
                })
        if CJK_RE.search(source):
            soft_issues.append({"pid": pid, "kind": "mixed_language"})

        # sentence-level changes
        sentence_count = 0
        for left, right in sentence_pairs(source, revised):
            sentence_count += 1
            sid = f"{pid}-S{sentence_count:02d}"
            old_tokens, new_tokens = tokenize(left), tokenize(right)
            matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
            edits = []
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag == "equal":
                    continue
                original_span = spans(old_tokens, i1, i2)
                revised_span = spans(new_tokens, j1, j2)
                kind = classify_span(original_span, revised_span, locked_terms)
                risk = "high" if kind in {"number", "unit", "citation", "hedging"} else ("medium" if kind == "terminology" else "low")
                edit = {
                    "sid": sid,
                    "pid": pid,
                    "original": original_span,
                    "revised": revised_span,
                    "change_type": kind,
                    "risk": risk,
                    "reason": reason_for(kind, original_span, revised_span),
                }
                edits.append(edit)
                change_rows.append(edit)
            if edits:
                dominant = max(
                    edits,
                    key=lambda item: {"high": 3, "medium": 2, "low": 1}[item["risk"]],
                )
                change_type = dominant["change_type"]
                risk = dominant["risk"]
                reason = dominant["reason"]
            else:
                change_type = "unchanged"
                risk = "none"
                reason = "无需修改"
            sentence_rows.append({
                "sid": sid,
                "pid": pid,
                "page": paragraph["page"],
                "section": paragraph.get("section", ""),
                "original": left,
                "revised": right,
                "change_type": change_type,
                "risk": risk,
                "reason": reason,
                "edits": edits,
                "hedge": hedge_direction(left, right),
                "evidence": f"page {paragraph['page']}, paragraph {pid}, sentence {sentence_count}",
            })

        polished.append({
            "pid": pid,
            "page": paragraph["page"],
            "section": paragraph.get("section", ""),
            "type": paragraph.get("type", "paragraph"),
            "source": source,
            "revised": revised,
            "evidence": f"page {paragraph['page']}, paragraph {pid}",
            "sentence_count": sentence_count,
            "hedge_verdict": hedge["verdict"],
            "notes": (row.get("notes") or "").strip(),
            "uncertainty": (row.get("uncertainty") or "").strip(),
            "source_file": paragraph.get("source_file", ""),
        })
        bilingual.append({
            "pid": pid,
            "page": paragraph["page"],
            "section": paragraph.get("section", ""),
            "type": paragraph.get("type", "paragraph"),
            "source": source,
            "translation": revised,
            "notes": (row.get("notes") or "").strip(),
            "uncertainty": (row.get("uncertainty") or "").strip(),
            "evidence": f"page {paragraph['page']}, paragraph {pid}",
            "source_file": paragraph.get("source_file", ""),
        })

    qc = {
        "ok": not hard_failures,
        "paragraphs": len(paragraphs),
        "sentences": len(sentence_rows),
        "changes": len(change_rows),
        "hard_failures": hard_failures,
        "soft_issues": soft_issues,
        "missing_revisions": missing,
        "human_review": [
            {"pid": row["pid"], "note": row.get("uncertainty") or row.get("notes")}
            for row in polished if (row.get("uncertainty") or row.get("notes"))
        ] + [
            {"pid": item["pid"], "note": item["kind"] + ":" + item.get("verdict", "")}
            for item in soft_issues if item["kind"] in {"hedge_strength_changed", "mixed_language"}
        ],
        "counts": {
            "hard_failures": len(hard_failures),
            "soft_issues": len(soft_issues),
            "sentences": len(sentence_rows),
            "changes": len(change_rows),
        },
    }

    for name, rows in (
        ("sentences.jsonl", sentence_rows),
        ("changes.jsonl", change_rows),
        ("polished_paragraphs.jsonl", polished),
        ("bilingual.jsonl", bilingual),
    ):
        with (work / name).open("w", encoding="utf-8") as fh:
            for item in rows:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    (work / "hedge_report.json").write_text(json.dumps(hedge_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (work / "qc.json").write_text(json.dumps(qc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "ok": qc["ok"],
        "paragraphs": len(paragraphs),
        "sentences": len(sentence_rows),
        "changes": len(change_rows),
        "hard_failures": len(hard_failures),
        "soft_issues": len(soft_issues),
        "hard_failure_sample": hard_failures[:5],
        "soft_issue_sample": soft_issues[:5],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
