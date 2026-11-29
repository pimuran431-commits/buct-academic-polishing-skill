#!/usr/bin/env python3
"""Regression tests for the academic-polishing Skill.

Runs the example through the full pipeline and asserts the output contract.
Usage: python3 tests/run_tests.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "sample_case"


def run(*args: str) -> None:
    result = subprocess.run([sys.executable, *args], capture_output=True, text=True)
    if result.returncode != 0:
        print("FAILED:", " ".join(args))
        print(result.stdout)
        print(result.stderr)
        raise SystemExit(1)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="polish-test-"))
    out = work / "out"
    try:
        run(str(ROOT / "scripts" / "extract.py"), "--case", str(EXAMPLE / "case.json"), "--work", str(work))
        run(str(ROOT / "scripts" / "glossary.py"), "--work", str(work), "--seed", str(ROOT / "templates" / "glossary_seed.csv"))
        run(str(ROOT / "scripts" / "terms.py"), "--work", str(work))
        shutil.copy(EXAMPLE / "polished.jsonl", work / "polished.jsonl")
        if (EXAMPLE / "baseline.jsonl").is_file():
            shutil.copy(EXAMPLE / "baseline.jsonl", work / "baseline.jsonl")
        run(str(ROOT / "scripts" / "polish.py"), "--work", str(work))
        run(str(ROOT / "scripts" / "compare.py"), "--work", str(work))
        run(str(ROOT / "scripts" / "assemble_polish.py"), "--case", str(EXAMPLE / "case.json"), "--work", str(work), "--out", str(out))

        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        required = ["case_id", "status", "polished_text", "sentence_changes", "changes",
                    "hedge_report", "term_report", "qc", "fact_map", "output_contract"]
        missing = [key for key in required if key not in result]
        assert not missing, f"missing keys: {missing}"
        assert result["status"] == "success", f"status={result['status']}"
        assert result["qc"]["ok"] is True, f"qc not ok: {result['qc']}"
        assert result["sentence_changes"], "no sentence changes"
        assert result["comparison"]["delta"]["weighted"] > 0, "comparison delta should be positive"
        assert all(change.get("sid") for change in result["changes"]), "change without sid"
        print(json.dumps({
            "status": "PASS",
            "sentences": len(result["sentence_changes"]),
            "changes": len(result["changes"]),
            "comparison_delta": result["comparison"]["delta"]["weighted"],
        }, ensure_ascii=False, indent=2))
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
