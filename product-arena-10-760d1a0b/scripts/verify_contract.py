#!/usr/bin/env python3
"""Generic contract validator for Playground Skill submissions.

Checks that /app/output/result.json carries the case id and every field named in
/input/case.json's output_contract. Zero dependencies.

Usage:
  python3 verify_contract.py --case /input/case.json --result /app/output/result.json
  python3 verify_contract.py --self-test
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def contract_fields(contract) -> list[str]:
    if isinstance(contract, dict):
        return [str(key) for key in contract.keys()]
    if isinstance(contract, list):
        return [str(item) for item in contract]
    return []


def validate(case_path: Path, result_path: Path) -> dict:
    case = read_json(case_path)
    result = read_json(result_path)
    case_id = case.get("case_id") or case.get("caseId") or case.get("id")
    contract = (
        case.get("output_contract")
        or case.get("output")
        or case.get("expected_output")
        or case.get("result_contract")
        or {}
    )
    fields = contract_fields(contract)

    problems = []
    if not case_id:
        problems.append("case.json has no case_id/id")
    if result.get("case_id") != case_id:
        problems.append(f"result.case_id={result.get('case_id')!r} != case.case_id={case_id!r}")
    if "status" not in result:
        problems.append("result.json has no status")
    for field in fields:
        if field not in result:
            problems.append(f"missing contract field: {field}")
        elif result[field] is None:
            problems.append(f"contract field is null: {field}")

    return {
        "ok": not problems,
        "case_id": case_id,
        "contract_fields": fields,
        "problems": problems,
        "result_keys": sorted(result.keys()),
    }


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case = {"case_id": "self-test", "output_contract": {"text": "...", "status": "..."}}
        result = {"case_id": "self-test", "text": "hello", "status": "success"}
        (root / "case.json").write_text(json.dumps(case), encoding="utf-8")
        (root / "result.json").write_text(json.dumps(result), encoding="utf-8")
        report = validate(root / "case.json", root / "result.json")
        assert report["ok"], report
        result["status"] = None
        (root / "result.json").write_text(json.dumps(result), encoding="utf-8")
        report = validate(root / "case.json", root / "result.json")
        assert not report["ok"], report
    print(json.dumps({"self_test": "PASS"}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate result.json against case.json output_contract.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    report = validate(Path(args.case), Path(args.result))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
