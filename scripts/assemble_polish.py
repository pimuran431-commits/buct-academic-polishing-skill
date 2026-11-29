#!/usr/bin/env python3
"""Assemble result.json for the academic-polishing Skill (v2).

Adds sentence-level changes, hedge report, terminology/abbreviation report and an
optional baseline comparison on top of the v1 output.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def read_json(path: Path, default):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def first_value(case: dict, keys: list[str], default=None):
    for key in keys:
        if key in case and case[key] not in (None, "", []):
            return case[key]
    return default


def contract_fields(contract) -> list[str]:
    if isinstance(contract, dict):
        return list(contract.keys())
    if isinstance(contract, list):
        return [str(item) for item in contract]
    return []


def map_field(name: str, data: dict):
    key = name.lower().replace("-", "_")
    if "sentence" in key or "逐句" in key:
        return data["sentence_changes"]
    if "hedge" in key or "限定" in key:
        return data["hedge_report"]
    if "comparison" in key or "compare" in key or "对照" in key or "增益" in key:
        return data["comparison"]
    if "term" in key or "glossary" in key or "术语" in key:
        return data["term_report"]
    if "polished" in key or "revised" in key or key in {"text", "manuscript", "output_text"}:
        return data["polished_text"]
    if "change" in key or "diff" in key or "edit" in key:
        return data["changes"]
    if "fact" in key or "evidence" in key or "source" in key or "mapping" in key:
        return data["fact_map"]
    if "status" in key or "state" in key:
        return data["status"]
    if "qc" in key or "quality" in key or "check" in key:
        return data["qc"]
    if "uncertain" in key or "note" in key or "limitation" in key:
        return data["uncertainty"]
    if "case" in key and "id" in key:
        return data["case_id"]
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble polishing result.json (v2).")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--out", default="/app/output")
    args = parser.parse_args()

    case_path = Path(args.case)
    work = Path(args.work)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    case = read_json(case_path, {})
    paragraphs = read_jsonl(work / "polished_paragraphs.jsonl")
    sentences = read_jsonl(work / "sentences.jsonl")
    changes = read_jsonl(work / "changes.jsonl")
    qc = read_json(work / "qc.json", {})
    extract = read_json(work / "extract.json", {})
    glossary = read_json(work / "glossary.json", [])
    hedge_report = read_json(work / "hedge_report.json", [])
    term_report = read_json(work / "term_report.json", {})
    comparison = read_json(work / "comparison.json", None)

    case_id = first_value(case, ["case_id", "caseId", "id", "sample_id"], "unknown")
    task = first_value(case, ["task", "question", "instruction", "prompt", "title"], "")
    contract = first_value(case, ["output_contract", "output", "expected_output", "result_contract"], {})
    fields = contract_fields(contract)
    contract_notes: list[str] = []

    revised_count = sum(1 for row in paragraphs if row.get("revised"))
    if not paragraphs:
        status = "unable"
    elif revised_count < len(paragraphs) or not qc.get("ok", False):
        status = "partial"
    else:
        status = "success"

    uncertainty = [
        {"pid": row["pid"], "note": row.get("uncertainty") or row.get("notes")}
        for row in paragraphs if (row.get("uncertainty") or row.get("notes"))
    ]
    if extract.get("reason"):
        uncertainty.append({"pid": None, "note": f"extraction: {extract.get('reason')}"})
    for item in qc.get("soft_issues", []):
        if item.get("kind") in {"hedge_strength_changed", "mixed_language"}:
            uncertainty.append({"pid": item.get("pid"), "note": item["kind"]})

    polished_text = "\n\n".join(row.get("revised", "") for row in paragraphs).strip()
    fact_map = [
        {
            "pid": row["pid"],
            "page": row.get("page"),
            "evidence": row.get("evidence", ""),
            "sentence_count": row.get("sentence_count", 0),
            "hedge_verdict": row.get("hedge_verdict", "preserved"),
        }
        for row in paragraphs
    ]

    result = {
        "case_id": case_id,
        "status": status,
        "task": task,
        "polished_text": polished_text,
        "polished_paragraphs": paragraphs,
        "sentence_changes": sentences,
        "changes": changes,
        "hedge_report": hedge_report,
        "term_report": term_report,
        "comparison": comparison,
        "fact_map": fact_map,
        "glossary": [
            {"term_en": term.get("term_en"), "preferred_form": term.get("term_zh"),
             "locked": bool(term.get("locked")), "count": term.get("count", 0)}
            for term in glossary if term.get("term_zh")
        ],
        "qc": qc,
        "sources": extract.get("files", []),
        "uncertainty": uncertainty,
        "changes_summary": {
            "total": len(changes),
            "sentences": len(sentences),
            "by_type": {},
            "by_risk": {},
            "at": datetime.now(timezone.utc).isoformat(),
        },
        "output_contract": contract,
        "contract_notes": contract_notes,
    }
    for change in changes:
        kind = change.get("change_type", "other")
        risk = change.get("risk", "low")
        result["changes_summary"]["by_type"][kind] = result["changes_summary"]["by_type"].get(kind, 0) + 1
        result["changes_summary"]["by_risk"][risk] = result["changes_summary"]["by_risk"].get(risk, 0) + 1

    for field in fields:
        value = map_field(field, result)
        if value is None:
            result[field] = None
            contract_notes.append(f"field '{field}' has no automatic mapping; kept null")
        else:
            result[field] = value

    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "sentence_changes.json").write_text(json.dumps(sentences, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "changes.json").write_text(json.dumps(changes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "qc.json").write_text(json.dumps(qc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if comparison is not None:
        (out / "comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if term_report:
        (out / "term_report.json").write_text(json.dumps(term_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with (out / "polished.md").open("w", encoding="utf-8") as fh:
        fh.write(f"# Polished manuscript — {case_id}\n\n")
        fh.write(f"Status: **{status}** | paragraphs: {len(paragraphs)} | sentences: {len(sentences)} | changes: {len(changes)}\n\n")
        for row in paragraphs:
            fh.write(f"## {row['pid']} · page {row.get('page')} · {row.get('section') or '—'}\n\n")
            fh.write("**Before**\n\n" + (row.get("source") or "") + "\n\n")
            fh.write("**After**\n\n" + (row.get("revised") or "") + "\n\n")
            if row.get("notes") or row.get("uncertainty"):
                fh.write(f"> notes: {row.get('notes')} {row.get('uncertainty')}\n\n")

    with (out / "sentence_changes.md").open("w", encoding="utf-8") as fh:
        fh.write(f"# Sentence-level changes — {case_id}\n\n")
        for row in sentences:
            fh.write(f"### {row['sid']} · {row['change_type']} · risk={row['risk']}\n\n")
            fh.write("**Original**\n\n" + row["original"] + "\n\n")
            fh.write("**Revised**\n\n" + row["revised"] + "\n\n")
            fh.write(f"> {row['reason']}\n\n")

    print(json.dumps({
        "status": status,
        "case_id": case_id,
        "paragraphs": len(paragraphs),
        "sentences": len(sentences),
        "changes": len(changes),
        "has_comparison": comparison is not None,
        "out": str(out),
        "result": str(out / "result.json"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
