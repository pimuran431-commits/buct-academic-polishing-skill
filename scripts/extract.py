#!/usr/bin/env python3
"""Extract source paragraphs from a case input (PDF / txt / md / docx).

Writes:
  <work>/paragraphs.jsonl  one paragraph per line
  <work>/extract.json      backend, pages, counts, status

Standard library only. PDF text extraction uses an optional installed backend:
PyMuPDF (fitz) -> pdfplumber -> pypdf -> pdftotext.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

CAPTION_RE = re.compile(r"^(figure|fig\.?|table|图|表)\s*\d", re.IGNORECASE)
HEADING_NUM_RE = re.compile(r"^\d+(\.\d+)*\s+\S")
HEADING_WORD_RE = re.compile(r"^[A-Z][A-Za-z0-9 ,:&/\-]{2,90}$")


def load_case(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def walk_strings(obj):
    if isinstance(obj, dict):
        for value in obj.values():
            yield from walk_strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from walk_strings(value)
    elif isinstance(obj, str):
        yield obj


def find_inputs(case: dict, case_path: Path) -> list[Path]:
    candidates: list[str] = []
    for key in ("input_files", "inputs", "files", "materials", "source", "source_file",
                "document", "pdf", "paper", "path"):
        value = case.get(key)
        if isinstance(value, str):
            candidates.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    candidates.append(item)
                elif isinstance(item, dict):
                    for k in ("path", "file", "source", "src"):
                        if isinstance(item.get(k), str):
                            candidates.append(item[k])
    for text in walk_strings(case):
        if re.search(r"\.(pdf|txt|md|markdown|docx)$", text, re.IGNORECASE):
            candidates.append(text)

    bases = [case_path.parent, Path("/input"), Path.cwd()]
    resolved: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        raw = Path(candidate)
        options = [raw] if raw.is_absolute() else [base / raw for base in bases]
        for option in options:
            if option.is_file():
                key = str(option.resolve())
                if key not in seen:
                    seen.add(key)
                    resolved.append(option)
                break
    return resolved


def pdf_pages(path: Path) -> tuple[list[tuple[int, str]], str]:
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        pages = [(i + 1, page.get_text("text")) for i, page in enumerate(doc)]
        doc.close()
        return pages, "pymupdf"
    except Exception:
        pass

    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(path)) as pdf:
            return [(i + 1, page.extract_text() or "") for i, page in enumerate(pdf.pages)], "pdfplumber"
    except Exception:
        pass

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)], "pypdf"
    except Exception:
        pass

    if shutil.which("pdftotext"):
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True, text=True, check=False,
        )
        if result.returncode == 0:
            return [(i + 1, text) for i, text in enumerate(result.stdout.split("\f"))], "pdftotext"

    raise RuntimeError(
        "no PDF text backend found; install PyMuPDF, pdfplumber, pypdf, or pdftotext"
    )


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
    xml = xml.replace("</w:p>", "\n\n")
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return text


def read_plain(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def split_paragraphs(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text)
    out: list[str] = []
    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        buffer: list[str] = []
        for line in lines:
            if CAPTION_RE.match(line) or (HEADING_NUM_RE.match(line) and len(line) < 120):
                if buffer:
                    out.append(" ".join(buffer))
                    buffer = []
                out.append(line)
            else:
                buffer.append(line)
        if buffer:
            out.append(" ".join(buffer))
    return [p for p in out if p.strip()]


def classify(text: str) -> str:
    stripped = text.strip()
    if CAPTION_RE.match(stripped):
        return "caption"
    if HEADING_NUM_RE.match(stripped) and len(stripped) < 120:
        return "heading"
    if stripped.lower() in {"references", "bibliography", "参考文献"}:
        return "heading"
    if HEADING_WORD_RE.match(stripped) and len(stripped) < 90 and not stripped.endswith("."):
        return "heading"
    return "paragraph"


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract paragraphs from a case input.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args()

    case_path = Path(args.case)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    if not case_path.is_file():
        print(f"error: case file not found: {case_path}", file=sys.stderr)
        return 1

    case = load_case(case_path)
    inputs = find_inputs(case, case_path)
    if not inputs:
        result = {
            "status": "unable",
            "reason": "no_input_file",
            "message": "No input file found in case.json or /input.",
        }
        (work / "extract.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1

    multi = len(inputs) > 1
    paragraphs = []
    manifest = []
    empty_pages = []
    backends = []

    for file_index, path in enumerate(inputs, 1):
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                pages, backend = pdf_pages(path)
                backends.append(backend)
            elif suffix == ".docx":
                pages, backend = [(1, docx_text(path))], "python-docx-zip"
                backends.append(backend)
            else:
                pages, backend = [(1, read_plain(path))], "text"
                backends.append(backend)
        except Exception as exc:  # noqa: BLE001
            result = {"status": "unable", "reason": "extract_failed", "message": str(exc), "file": str(path)}
            (work / "extract.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 1

        manifest.append({
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
            "backend": backend,
            "pages": len(pages),
        })

        for page_no, page_text in pages:
            if len(page_text.strip()) < 40:
                empty_pages.append({"file": str(path), "page": page_no})
            current_section = ""
            records = split_paragraphs(page_text)
            for idx, record in enumerate(records, 1):
                kind = classify(record)
                if kind == "heading":
                    current_section = record.strip()
                pid = f"S{file_index}-P{page_no:03d}-{idx:02d}" if multi else f"P{page_no:03d}-{idx:02d}"
                paragraphs.append({
                    "pid": pid,
                    "page": page_no,
                    "section": current_section,
                    "type": kind,
                    "text": record.strip(),
                    "chars": len(record.strip()),
                    "source_file": str(path),
                })

    total_chars = sum(p["chars"] for p in paragraphs)
    status = "success"
    reason = None
    if total_chars < 50:
        status = "partial"
        reason = "no_text_layer"
    elif empty_pages:
        status = "partial"
        reason = "empty_pages"

    result = {
        "status": status,
        "reason": reason,
        "backends": sorted(set(backends)),
        "files": manifest,
        "pages": sum(m["pages"] for m in manifest),
        "paragraphs": len(paragraphs),
        "chars": total_chars,
        "empty_pages": empty_pages,
    }
    (work / "extract.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (work / "paragraphs.jsonl").open("w", encoding="utf-8") as fh:
        for paragraph in paragraphs:
            fh.write(json.dumps(paragraph, ensure_ascii=False) + "\n")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
