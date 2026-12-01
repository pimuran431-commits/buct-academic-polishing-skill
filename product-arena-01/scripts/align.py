#!/usr/bin/env python3
"""Join source paragraphs and translations by pid.

Inputs:
  <work>/paragraphs.jsonl    from extract.py
  <work>/translations.jsonl  written by the Agent: {"pid","zh","notes","uncertainty"}

Outputs:
  <work>/bilingual.jsonl
  <work>/alignment.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Align paragraphs and translations.")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--strict", action="store_true", help="exit 1 when coverage is incomplete")
    args = parser.parse_args()

    work = Path(args.work)
    paragraphs = read_jsonl(work / "paragraphs.jsonl")
    translations = read_jsonl(work / "translations.jsonl")

    if not paragraphs:
        print("error: paragraphs.jsonl is empty; run extract.py first")
        return 1

    by_pid: dict[str, dict] = {}
    duplicates = []
    for item in translations:
        pid = item.get("pid")
        if not pid:
            continue
        if pid in by_pid:
            duplicates.append(pid)
        by_pid[pid] = item

    source_pids = {p["pid"] for p in paragraphs}
    missing = [p["pid"] for p in paragraphs if p["pid"] not in by_pid]
    unknown = [pid for pid in by_pid if pid not in source_pids]

    aligned = []
    for paragraph in paragraphs:
        item = by_pid.get(paragraph["pid"], {})
        aligned.append({
            "pid": paragraph["pid"],
            "page": paragraph["page"],
            "section": paragraph.get("section", ""),
            "type": paragraph.get("type", "paragraph"),
            "source": paragraph["text"],
            "translation": (item.get("zh") or "").strip(),
            "notes": (item.get("notes") or "").strip(),
            "uncertainty": (item.get("uncertainty") or "").strip(),
            "evidence": f"page {paragraph['page']}, paragraph {paragraph['pid']}",
            "source_file": paragraph.get("source_file", ""),
        })

    coverage = (len(paragraphs) - len(missing)) / len(paragraphs) if paragraphs else 0.0
    summary = {
        "paragraphs": len(paragraphs),
        "translated": len(paragraphs) - len(missing),
        "coverage": round(coverage, 4),
        "missing": missing,
        "duplicates": sorted(set(duplicates)),
        "unknown": unknown,
        "ok": not missing and not duplicates and not unknown,
    }

    with (work / "bilingual.jsonl").open("w", encoding="utf-8") as fh:
        for row in aligned:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    (work / "alignment.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if (args.strict and not summary["ok"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
