#!/usr/bin/env python3
"""Assemble the final result.json and human-readable outputs.

Reads:
  /input/case.json (or --case)
  <work>/bilingual.jsonl, glossary.json, qc.json, extract.json, alignment.json

Writes:
  <out>/result.json
  <out>/bilingual.md
  <out>/glossary.csv
  <out>/qc.json
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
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
    if "bilingual" in key or "paragraph" in key or key in {"translation", "translations", "result"}:
        return data["bilingual_paragraphs"]
    if "glossary" in key or "term" in key:
        return data["glossary"]
    if key in {"qc", "quality", "checks", "check"}:
        return data["qc"]
    if "source" in key or "evidence" in key or "provenance" in key:
        return data["sources"]
    if "status" in key or "state" in key:
        return data["status"]
    if "uncertain" in key:
        return data["uncertainty"]
    if "case" in key and "id" in key:
        return data["case_id"]
    if "change" in key:
        return data["changes"]
    if "note" in key or "limitation" in key:
        return data["uncertainty"]
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble result.json.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--out", default="/app/output")
    args = parser.parse_args()

    case_path = Path(args.case)
    work = Path(args.work)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    case = read_json(case_path, {})
    bilingual = read_jsonl(work / "bilingual.jsonl")
    glossary = read_json(work / "glossary.json", [])
    qc = read_json(work / "qc.json", {})
    extract = read_json(work / "extract.json", {})
    alignment = read_json(work / "alignment.json", {})

    case_id = first_value(case, ["case_id", "caseId", "id", "sample_id"], "unknown")
    task = first_value(case, ["task", "question", "instruction", "prompt", "title"], "")
    contract = first_value(case, ["output_contract", "output", "expected_output", "result_contract"], {})
    fields = contract_fields(contract)
    contract_notes = []

    coverage = alignment.get("coverage", 0.0)
    if not bilingual or coverage <= 0:
        status = "unable"
    elif extract.get("status") == "partial" or coverage < 1.0 or not qc.get("ok", False):
        status = "partial"
    else:
        status = "success"

    uncertainty = [
        {"pid": row["pid"], "note": row.get("uncertainty") or row.get("notes")}
        for row in bilingual
        if (row.get("uncertainty") or row.get("notes"))
    ]
    if extract.get("reason"):
        uncertainty.append({"pid": None, "note": f"extraction: {extract.get('reason')}"})

    changes = [
        {"step": "extract", "backend": extract.get("backends"), "paragraphs": extract.get("paragraphs")},
        {"step": "glossary", "terms": len(glossary), "locked": sum(1 for g in glossary if g.get("locked"))},
        {"step": "align", "coverage": coverage, "missing": len(alignment.get("missing", []))},
        {"step": "check", "ok": qc.get("ok"), "hard_failures": len(qc.get("hard_failures", []))},
        {"step": "assemble", "at": datetime.now(timezone.utc).isoformat()},
    ]

    result = {
        "case_id": case_id,
        "status": status,
        "task": task,
        "bilingual_paragraphs": [
            {
                "pid": row["pid"],
                "page": row.get("page"),
                "section": row.get("section", ""),
                "type": row.get("type", "paragraph"),
                "source": row.get("source", ""),
                "translation": row.get("translation", ""),
                "evidence": row.get("evidence", ""),
                "notes": row.get("notes", ""),
                "uncertainty": row.get("uncertainty", ""),
            }
            for row in bilingual
        ],
        "glossary": [
            {
                "term_en": term.get("term_en"),
                "term_zh": term.get("term_zh"),
                "locked": bool(term.get("locked")),
                "count": term.get("count", 0),
                "pages": term.get("pages", []),
            }
            for term in glossary if term.get("term_zh")
        ],
        "qc": qc,
        "sources": extract.get("files", []),
        "uncertainty": uncertainty,
        "changes": changes,
        "output_contract": contract,
        "contract_notes": contract_notes,
    }

    # Expose each requested contract field at the top level too.
    for field in fields:
        value = map_field(field, result)
        if value is None:
            result[field] = None
            contract_notes.append(f"field '{field}' has no automatic mapping; kept null")
        else:
            result[field] = value

    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "qc.json").write_text(json.dumps(qc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with (out / "bilingual.md").open("w", encoding="utf-8") as fh:
        fh.write(f"# Bilingual translation — {case_id}\n\n")
        fh.write(f"Status: **{status}** | paragraphs: {len(bilingual)} | coverage: {coverage}\n\n")
        for row in bilingual:
            fh.write(f"## {row['pid']} · page {row.get('page')} · {row.get('section') or '—'} · {row.get('type')}\n\n")
            fh.write("**EN**\n\n" + (row.get("source") or "") + "\n\n")
            fh.write("**ZH**\n\n" + (row.get("translation") or "") + "\n\n")
            if row.get("notes") or row.get("uncertainty"):
                fh.write(f"> notes: {row.get('notes')} {row.get('uncertainty')}\n\n")

    csv_path = out / "glossary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["term_en", "term_zh", "locked", "count", "pages"])
        for term in glossary:
            if term.get("term_zh"):
                writer.writerow([
                    term.get("term_en"),
                    term.get("term_zh"),
                    int(bool(term.get("locked"))),
                    term.get("count", 0),
                    ";".join(str(page) for page in term.get("pages", [])),
                ])

    print(json.dumps({
        "status": status,
        "case_id": case_id,
        "paragraphs": len(bilingual),
        "coverage": coverage,
        "out": str(out),
        "result": str(out / "result.json"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
