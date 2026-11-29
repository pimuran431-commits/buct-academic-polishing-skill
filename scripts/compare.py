#!/usr/bin/env python3
"""Compare baseline polishing with the Skill's polishing on the same input.

Baseline revisions are optional: put them in <work>/baseline.jsonl as
{"pid","revised"} or point --baseline at a file. The comparison reports
fact-preservation and traceability metrics, not a formal score.

Writes <work>/comparison.json and <work>/comparison.md.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import extract_citations, extract_numbers, extract_units  # noqa: E402
from hedge import direction as hedge_direction  # noqa: E402


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_json(path: Path, default):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def paragraph_metrics(source: str, revised: str, locked: list[dict]) -> dict:
    numbers_ok = extract_numbers(source) == extract_numbers(revised)
    units_ok = extract_units(source) <= extract_units(revised)
    citations_ok = all(
        token in re.sub(r"\s+", "", revised) for token in extract_citations(source)
    )
    hedge = hedge_direction(source, revised)
    hedge_ok = hedge["verdict"] in {"preserved", "changed"}
    terms_ok = True
    for term in locked:
        pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term["term_en"]) + r"(?![A-Za-z])", re.IGNORECASE)
        if pattern.search(source) and term["term_zh"].lower() not in revised.lower():
            terms_ok = False
            break
    return {
        "numbers": numbers_ok,
        "units": units_ok,
        "citations": citations_ok,
        "hedge": hedge_ok,
        "terms": terms_ok,
        "hedge_verdict": hedge["verdict"],
    }


def aggregate(paragraphs: list[dict], revisions: dict[str, str], locked: list[dict]) -> dict:
    rows = []
    for paragraph in paragraphs:
        revised = revisions.get(paragraph["pid"], "")
        if not revised:
            rows.append({"pid": paragraph["pid"], "missing": True})
            continue
        metrics = paragraph_metrics(paragraph["text"], revised, locked)
        metrics["pid"] = paragraph["pid"]
        rows.append(metrics)
    total = len(paragraphs)
    completed = [row for row in rows if not row.get("missing")]
    def rate(key):
        return round(sum(1 for row in completed if row.get(key)) / total, 4) if total else 0.0
    weights = {"numbers": 0.30, "units": 0.20, "citations": 0.20, "hedge": 0.15, "terms": 0.15}
    weighted = sum(rate(key) * weight for key, weight in weights.items())
    return {
        "paragraphs": total,
        "completed": len(completed),
        "coverage": round(len(completed) / total, 4) if total else 0.0,
        "numbers_preserved": rate("numbers"),
        "units_preserved": rate("units"),
        "citations_preserved": rate("citations"),
        "hedge_preserved": rate("hedge"),
        "terms_consistent": rate("terms"),
        "weighted_preservation_score": round(weighted * 100, 2),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare baseline and Skill polishing.")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--baseline", default="")
    args = parser.parse_args()

    work = Path(args.work)
    paragraphs = read_jsonl(work / "paragraphs.jsonl")
    skill_rows = read_jsonl(work / "polished.jsonl")
    baseline_path = Path(args.baseline) if args.baseline else work / "baseline.jsonl"
    baseline_rows = read_jsonl(baseline_path)
    glossary = read_json(work / "glossary.json", [])
    locked = [g for g in glossary if g.get("locked") and g.get("term_zh")]

    skill = aggregate(paragraphs, {row["pid"]: row.get("revised", "") for row in skill_rows}, locked)
    baseline = aggregate(paragraphs, {row["pid"]: row.get("revised", "") for row in baseline_rows}, locked) if baseline_rows else None

    result = {
        "input": str(work / "paragraphs.jsonl"),
        "baseline_available": baseline is not None,
        "baseline": baseline,
        "skill": skill,
        "delta": None,
    }
    if baseline:
        result["delta"] = {
            "numbers": round(skill["numbers_preserved"] - baseline["numbers_preserved"], 4),
            "units": round(skill["units_preserved"] - baseline["units_preserved"], 4),
            "citations": round(skill["citations_preserved"] - baseline["citations_preserved"], 4),
            "hedge": round(skill["hedge_preserved"] - baseline["hedge_preserved"], 4),
            "terms": round(skill["terms_consistent"] - baseline["terms_consistent"], 4),
            "weighted": round(skill["weighted_preservation_score"] - baseline["weighted_preservation_score"], 2),
        }

    (work / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with (work / "comparison.md").open("w", encoding="utf-8") as fh:
        fh.write("# Baseline vs Skill — preservation comparison\n\n")
        fh.write("This table is an illustrative, reproducible check on the same input. ")
        fh.write("It is not a formal benchmark score.\n\n")
        fh.write("| Metric | Baseline | Skill | Delta |\n|---|---:|---:|---:|\n")
        keys = [
            ("numbers_preserved", "Numbers preserved"),
            ("units_preserved", "Units preserved"),
            ("citations_preserved", "Citations preserved"),
            ("hedge_preserved", "Hedge preserved"),
            ("terms_consistent", "Terminology consistent"),
            ("weighted_preservation_score", "Weighted preservation"),
        ]
        for key, label in keys:
            base_value = baseline[key] if baseline else "n/a"
            delta = result["delta"][key.replace("_preserved", "").replace("_consistent", "").replace("weighted_preservation_score", "weighted")] if baseline else "n/a"
            fh.write(f"| {label} | {base_value} | {skill[key]} | {delta} |\n")

    print(json.dumps({
        "baseline_available": result["baseline_available"],
        "skill": {k: skill[k] for k in ("coverage", "numbers_preserved", "citations_preserved", "hedge_preserved", "weighted_preservation_score")},
        "baseline": ({k: baseline[k] for k in ("coverage", "numbers_preserved", "citations_preserved", "hedge_preserved", "weighted_preservation_score")} if baseline else None),
        "delta": result["delta"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
