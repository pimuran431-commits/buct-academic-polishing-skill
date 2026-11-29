#!/usr/bin/env python3
"""Build a glossary skeleton from extracted paragraphs plus a seed table.

Writes:
  <work>/glossary.csv   term_en,term_zh,count,pids,pages,locked,notes
  <work>/glossary.json  same data as JSON

The Agent fills empty term_zh values and sets locked=1. A locked term must use the
same Chinese rendering in every paragraph.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

STOPWORDS = set("""
a an the of and or in on for to with by from as at is are was were be been being
this that these those it its their our we they he she his her them us
which who whom whose what when where why how not no nor but if then than so such
can could may might must shall should will would do does did done have has had
also more most less least very much many few both each other same different
using used use based between within during after before under over above
study paper result results data method methods table figure fig section
""".split())

ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,5}\b")
PHRASE_RE = re.compile(r"\b[A-Z][a-z]+(?:\s+(?:of|the|and|in|for|on)?\s*[A-Z][a-z]+){1,3}\b")
WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z\-]{4,}\b")


def load_seed(path: Path | None) -> list[dict]:
    rows = []
    if path and path.is_file():
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                term = (row.get("term_en") or "").strip()
                if term:
                    rows.append({
                        "term_en": term,
                        "term_zh": (row.get("term_zh") or "").strip(),
                        "locked": 1 if (row.get("locked") or "").strip() in {"1", "true", "True"} else 0,
                        "notes": (row.get("notes") or "").strip(),
                    })
    return rows


def occurrences(paragraphs: list[dict], term: str) -> tuple[int, list[str], list[int]]:
    pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.IGNORECASE)
    count = 0
    pids = []
    pages = set()
    for paragraph in paragraphs:
        found = len(pattern.findall(paragraph["text"]))
        if found:
            count += found
            pids.append(paragraph["pid"])
            pages.add(paragraph["page"])
    return count, pids, sorted(pages)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a glossary skeleton.")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--seed", default="templates/glossary_seed.csv")
    parser.add_argument("--min-frequency", type=int, default=3)
    args = parser.parse_args()

    work = Path(args.work)
    paragraphs_path = work / "paragraphs.jsonl"
    if not paragraphs_path.is_file():
        print(f"error: {paragraphs_path} not found; run extract.py first")
        return 1

    paragraphs = [json.loads(line) for line in paragraphs_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    full_text = "\n".join(p["text"] for p in paragraphs)

    candidates: dict[str, dict] = {}

    def add(term: str, source: str) -> None:
        term = term.strip()
        if len(term) < 2:
            return
        key = term.lower()
        if key not in candidates:
            candidates[key] = {"term_en": term, "source": source}
        else:
            # prefer the longer / more specific surface form
            if len(term) > len(candidates[key]["term_en"]):
                candidates[key]["term_en"] = term

    for match in ACRONYM_RE.finditer(full_text):
        add(match.group(0), "acronym")
    for match in PHRASE_RE.finditer(full_text):
        add(match.group(0), "phrase")

    word_counts = defaultdict(int)
    for match in WORD_RE.finditer(full_text):
        word = match.group(0)
        if word.lower() not in STOPWORDS:
            word_counts[word.lower()] += 1
    for word, count in word_counts.items():
        if count >= args.min_frequency and word not in STOPWORDS:
            add(word, "frequent")

    seed = load_seed(Path(args.seed) if args.seed else None)
    seed_map = {row["term_en"].lower(): row for row in seed}

    rows = []
    for key, meta in sorted(candidates.items(), key=lambda item: (-occurrences(paragraphs, item[1]["term_en"])[0], item[0])):
        term = meta["term_en"]
        count, pids, pages = occurrences(paragraphs, term)
        seed_row = seed_map.pop(key, None)
        rows.append({
            "term_en": term,
            "term_zh": seed_row["term_zh"] if seed_row else "",
            "count": count,
            "pids": pids[:20],
            "pages": pages,
            "locked": seed_row["locked"] if seed_row else 0,
            "notes": seed_row["notes"] if seed_row else meta["source"],
        })

    # keep seed terms that never appeared, marked as available
    for key, seed_row in seed_map.items():
        rows.append({
            "term_en": seed_row["term_en"],
            "term_zh": seed_row["term_zh"],
            "count": 0,
            "pids": [],
            "pages": [],
            "locked": seed_row["locked"],
            "notes": seed_row["notes"] + " (seed; not found in source)",
        })

    csv_path = work / "glossary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["term_en", "term_zh", "count", "pids", "pages", "locked", "notes"])
        writer.writeheader()
        for row in rows:
            out = dict(row)
            out["pids"] = ";".join(row["pids"])
            out["pages"] = ";".join(str(page) for page in row["pages"])
            writer.writerow(out)

    (work / "glossary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "terms": len(rows),
        "locked": sum(1 for row in rows if row["locked"]),
        "needs_translation": sum(1 for row in rows if not row["term_zh"]),
        "path": str(csv_path),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
