#!/usr/bin/env python3
"""Structure-aware document parser for the reading-01 case.

Reads /input/case.json, extracts every supplied document (PDF / txt / md /
docx / html / xml), restores column reading order, classifies headings,
captions, tables and formulas, assigns page + block ids, reports empty pages
and pages without a text layer, and writes /app/output/result.json.

Standard library only. PDF text uses an optional installed backend:
PyMuPDF -> pdfplumber -> pypdf -> pdftotext.

Usage:
  python3 parse_doc.py --case /input/case.json --out /app/output
  python3 parse_doc.py --self-test
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

CAPTION_RE = re.compile(
    r"^\s*(?P<label>figure|fig\.?|table|scheme|图|表)\s*(?P<num>\d+(?:[.\-]\d+)?)\s*[:.．、]?\s*(?P<text>.*)$",
    re.IGNORECASE)
HEADING_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,4})\.?\s+(\S.*)$")
HEADING_MD_RE = re.compile(r"^\s*(#{1,6})\s+(\S.*)$")
HEADING_WORDS = {
    "abstract", "introduction", "background", "related work", "methods",
    "method", "materials and methods", "results", "discussion", "conclusion",
    "conclusions", "references", "bibliography", "acknowledgements",
    "acknowledgments", "appendix", "supplementary information", "摘要", "引言",
    "方法", "结果", "讨论", "结论", "参考文献", "致谢",
}
EQ_NO_RE = re.compile(r"[\(（]\s*(\d+(?:\.\d+)?)\s*[\)）]\s*$")
FORMULA_CHARS = set("=+−-×÷∑∏∫√±≤≥≈≠∞∂∇αβγδεζηθικλμνξπρστυφχψωΔΩ^_{}")
MATH_HINT = re.compile(r"[=<>≤≥≈±∑∫√^_]|\\(?:frac|sum|int|alpha|beta|gamma|delta|lambda|sigma|mu|partial)\b")
REF_ENTRY = re.compile(r"^\s*(?:\[\d+\]|\d+\.\s+[A-Z][a-z]+|\d{4}\s*[.,])")
FOOTNOTE_RE = re.compile(r"^\s*(?:[¹²³⁴⁵⁶⁷⁸⁹*†‡§]|\d{1,2}\s+[A-Z])")
HEADER_FOOTER_MAX = 110
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def short(text: str, limit: int = 320) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def load_json(path: Path) -> dict:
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


def strip_markup(text: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h[1-6]>|</li>|</tr>", "\n", text)
    text = re.sub(r"(?i)</t[dh]>", "\t", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(text)


def join_lines(lines: list[str]) -> str:
    out = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if not out:
            out = line
            continue
        if CJK_RE.search(out[-1:]) and CJK_RE.search(line[:1]):
            out += line
        elif out.endswith("-") and len(out) > 2 and out[-2].isalpha() and line[:1].islower():
            out = out[:-1] + line
        else:
            out += " " + line
    return out


# ---------------------------------------------------------------------------
# input discovery / extraction
# ---------------------------------------------------------------------------

SYSTEM_FILES = {"case.json", "task.md", "readme.md"}
INPUT_KEYS = ("document", "documents", "input_files", "inputs", "files", "pdf",
              "paper", "source", "source_file", "path", "material")


def find_inputs(case: dict, case_path: Path) -> list[Path]:
    candidates: list[str] = []
    for key in INPUT_KEYS:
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
        if re.search(r"\.(pdf|txt|md|markdown|docx|html?|xml)$", text, re.I):
            candidates.append(text)

    bases = [case_path.parent, Path("/input"), Path.cwd()]
    resolved: list[Path] = []
    seen = {str(case_path.resolve())}
    for candidate in candidates:
        raw = Path(candidate)
        options = [raw] if raw.is_absolute() else [base / raw for base in bases]
        for option in options:
            if (option.is_file() and option.name.lower() not in SYSTEM_FILES
                    and option.suffix.lower() in {".pdf", ".txt", ".md", ".markdown",
                                                   ".docx", ".html", ".htm", ".xml"}):
                key = str(option.resolve())
                if key not in seen:
                    seen.add(key)
                    resolved.append(option)
                break
    if not resolved:
        for base in (case_path.parent, Path("/input")):
            if not base.is_dir():
                continue
            for option in sorted(base.glob("*")):
                if (option.name.lower() not in SYSTEM_FILES
                        and option.suffix.lower() in {".pdf", ".txt", ".md", ".markdown",
                                                       ".docx", ".html", ".htm", ".xml"}):
                    key = str(option.resolve())
                    if key not in seen:
                        seen.add(key)
                        resolved.append(option)
    return resolved


def _pdf_unescape(raw: bytes) -> str:
    def repl(match):
        token = match.group(0)
        if not token.startswith(b"\\"):
            return token.decode("latin-1", errors="replace")
        body = token[1:]
        simple = {b"n": "\n", b"r": "\r", b"t": "\t", b"b": "\b", b"f": "\f",
                  b"(": "(", b")": ")", b"\\": "\\"}
        if body in simple:
            return simple[body]
        if body.isdigit():
            return chr(int(body, 8))
        return body.decode("latin-1", errors="replace")

    text = re.sub(rb"\\.", repl, raw)
    if text.startswith(b"\xfe\xff"):
        return text[2:].decode("utf-16-be", errors="replace")
    return text.decode("latin-1", errors="replace")


def pdf_stdlib_pages(path: Path) -> tuple[list[str], str]:
    """Last-resort text extraction for simple, unencrypted PDFs (stdlib only)."""
    data = path.read_bytes()
    if b"/Encrypt" in data:
        raise RuntimeError("encrypted PDF: no password supplied")
    objects = {int(m.group(1)): m.group(2)
               for m in re.finditer(rb"(\d+)\s+0\s+obj(.*?)endobj", data, re.DOTALL)}
    page_ids = [oid for oid, body in objects.items()
                if re.search(rb"/Type\s*/Page(?!s)", body)]
    if not page_ids:
        page_ids = [0]
    pages = []
    for oid in page_ids:
        body = objects.get(oid, b"") if oid else data
        contents = re.findall(rb"/Contents\s+(\d+)\s+0\s+R", body)
        streams = []
        for cid in contents:
            stream = objects.get(int(cid), b"")
            match = re.search(rb"stream\r?\n(.*?)endstream", stream, re.DOTALL)
            if not match:
                continue
            raw = match.group(1)
            try:
                import zlib

                raw = zlib.decompress(raw)
            except Exception:
                pass
            streams.append(raw)
        if not streams:
            continue
        text_parts: list[str] = []
        for stream in streams:
            for match in re.finditer(rb"\((?:[^()\\]|\\.)*\)|T\*|TD|Td|ET", stream):
                token = match.group(0)
                if token.startswith(b"("):
                    text_parts.append(_pdf_unescape(token[1:-1]))
                elif token in {b"T*", b"TD", b"Td", b"ET"}:
                    text_parts.append("\n")
                else:
                    text_parts.append(" ")
        page_text = "".join(text_parts)
        page_text = re.sub(r"[ \t]+\n", "\n", page_text)
        page_text = re.sub(r"\n{3,}", "\n\n", page_text)
        if page_text.strip():
            pages.append(page_text)
    if not pages or sum(len(p.strip()) for p in pages) < 40:
        raise RuntimeError("PDF has no extractable text layer (scanned or unsupported encoding)")
    return pages, "pdf-stdlib-fallback"


def pdf_pages(path: Path) -> tuple[list[str], str]:
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        pages = [page.get_text("text") for page in doc]
        doc.close()
        return pages, "pymupdf"
    except Exception:
        pass
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(path)) as pdf:
            return [(page.extract_text() or "") for page in pdf.pages], "pdfplumber"
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        return [(page.extract_text() or "") for page in reader.pages], "pypdf"
    except Exception:
        pass
    if shutil.which("pdftotext"):
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True, text=True, check=False)
        if result.returncode == 0 and result.stdout.strip():
            pages = result.stdout.split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            return pages, "pdftotext-layout"
    return pdf_stdlib_pages(path)


def docx_pages(path: Path) -> tuple[list[str], str]:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
    xml = re.sub(r"(?i)</w:p>", "\n\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return [html.unescape(text)], "python-zip-docx"


def plain_pages(path: Path) -> tuple[list[str], str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() in {".html", ".htm", ".xml"}:
        if path.suffix.lower() == ".xml" and re.search(r"<p[\s>]", text, re.I):
            blocks = []
            for match in re.finditer(r"(?is)<p[^>]*?(?:id=[\"']([^\"']+)[\"'])?[^>]*>(.*?)</p>", text):
                body = strip_markup(match.group(2)).strip()
                if body:
                    pid = match.group(1) or ""
                    blocks.append(f"[{pid}] {body}" if pid else body)
            if blocks:
                return ["\n\n".join(blocks)], "jats-xml"
        return [strip_markup(text)], "html"
    pages = text.split("\f")
    if pages and not pages[-1].strip() and len(pages) > 1:
        pages.pop()
    return pages, "text"


# ---------------------------------------------------------------------------
# reading order and page furniture
# ---------------------------------------------------------------------------

def detect_column_gap(lines: list[str]) -> int | None:
    if len(lines) < 4:
        return None
    positions: list[int] = []
    for line in lines:
        for match in re.finditer(r" {2,}", line):
            if 20 <= match.start() <= 140:
                positions.append(match.start())
    if not positions:
        return None
    positions.sort()
    clusters: list[list[int]] = []
    for pos in positions:
        if clusters and pos - clusters[-1][-1] <= 6:
            clusters[-1].append(pos)
        else:
            clusters.append([pos])
    clusters.sort(key=len, reverse=True)
    best = clusters[0]
    if len(best) < max(3, int(len(lines) * 0.45)):
        return None
    boundary = best[len(best) // 2]
    left_chars = sum(len(line[:boundary].strip()) for line in lines)
    right_lines = sum(1 for line in lines if len(line) > boundary and line[boundary:].strip())
    if left_chars < 80 or right_lines < max(2, int(len(lines) * 0.4)):
        return None
    return boundary


def order_columns(page_text: str) -> tuple[str, bool]:
    lines = page_text.split("\n")
    non_empty = [l for l in lines if l.strip()]
    if len(non_empty) < 6:
        return page_text, False
    table_lines = sum(1 for l in non_empty if is_table_line(l))
    if table_lines >= max(2, int(len(non_empty) * 0.3)):
        return page_text, False
    gap = detect_column_gap(lines)
    if gap is None:
        return page_text, False
    left, right = [], []
    for line in lines:
        if len(line) <= gap:
            left.append(line)
            continue
        left.append(line[:gap].rstrip())
        right.append(line[gap:].strip())
    return "\n".join(left).rstrip() + "\n" + "\n".join(right).lstrip(), True


def strip_furniture(pages: list[str]) -> tuple[list[str], list[dict]]:
    """Remove lines repeated at the top/bottom of many pages (running heads)."""
    if len(pages) < 3:
        return pages, []
    edge_lines = []
    for text in pages:
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        edge_lines.extend(lines[:2] + lines[-2:])
    threshold = max(3, int(len(pages) * 0.6))
    counts = Counter(line for line in edge_lines if 0 < len(line) <= HEADER_FOOTER_MAX)
    repeated = {line for line, n in counts.items() if n >= threshold}
    if not repeated:
        return pages, []
    removed: list[dict] = []
    cleaned = []
    for page_no, text in enumerate(pages, 1):
        kept = []
        for line in text.split("\n"):
            if line.strip() in repeated:
                removed.append({"page": page_no, "line": short(line, 120), "kind": "header_or_footer"})
            else:
                kept.append(line)
        cleaned.append("\n".join(kept))
    return cleaned, removed


# ---------------------------------------------------------------------------
# block segmentation / classification
# ---------------------------------------------------------------------------

def is_table_line(line: str) -> bool:
    if line.count("\t") >= 1 and len(line.strip()) > 4:
        return True
    if line.count("|") >= 1 and len([c for c in line.split("|") if c.strip()]) >= 2:
        return True
    return len(re.findall(r" {3,}", line.strip())) >= 2 and len(line.strip()) > 8


def parse_table_rows(lines: list[str]) -> list[list[str]]:
    rows = []
    for line in lines:
        if "|" in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
        elif "\t" in line:
            cells = [c.strip() for c in line.split("\t")]
        else:
            cells = [c.strip() for c in re.split(r" {3,}", line.strip())]
        cells = [c for c in cells if c != ""]
        if cells:
            rows.append(cells)
    return rows


def classify_line(line: str, in_references: bool) -> str:
    stripped = line.strip()
    if not stripped:
        return "blank"
    caption = CAPTION_RE.match(stripped)
    if caption:
        rest = caption.group("text") or ""
        is_body_reference = re.search(
            r"\b(?:shows?|presents?|lists?|reports?|summari[sz]es?|illustrates?|gives?)\b",
            rest, re.IGNORECASE)
        if not is_body_reference:
            return "caption"
    if HEADING_MD_RE.match(stripped):
        return "heading"
    number = HEADING_NUM_RE.match(stripped)
    if number and len(stripped) < 100 and not stripped.endswith("."):
        token = number.group(1)
        if not re.fullmatch(r"(?:19|20)\d{2}", token):
            return "heading"
    if stripped.lower().rstrip(":") in HEADING_WORDS:
        return "heading"
    if in_references and REF_ENTRY.match(stripped):
        return "reference"
    if EQ_NO_RE.search(stripped) and MATH_HINT.search(stripped):
        return "formula"
    math_symbols = len(re.findall(r"[=<>≤≥≈±∑∫√^_]", stripped))
    if math_symbols >= 1 and "=" in stripped and len(stripped) < 100 and not stripped.endswith("."):
        words = [w.lower() for w in re.findall(r"[A-Za-z]{2,}", stripped)]
        prose = {"the", "is", "was", "are", "were", "we", "this", "that", "with",
                 "from", "for", "and", "set", "used", "using", "shows", "show"}
        if len(words) <= 8 and not (set(words) & prose):
            return "formula"
    if FOOTNOTE_RE.match(stripped) and len(stripped) < 160 and stripped[:1] in "¹²³⁴⁵⁶⁷⁸⁹*†‡§":
        return "footnote"
    return "paragraph"


def heading_level(line: str) -> tuple[int, str]:
    md = HEADING_MD_RE.match(line)
    if md:
        return len(md.group(1)), md.group(2).strip()
    num = HEADING_NUM_RE.match(line)
    if num:
        return num.group(1).count(".") + 1, line.strip()
    return 1, line.strip()


def segment_page(text: str) -> list[dict]:
    lines = text.split("\n")
    blocks: list[dict] = []
    buffer: list[str] = []
    in_references = False

    def flush(kind="paragraph"):
        content = join_lines(buffer)
        if content.strip():
            blocks.append({"type": kind, "text": content.strip(), "lines": len(buffer)})
        buffer.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush()
            i += 1
            continue

        if is_table_line(line):
            # consume a run of table lines (allow a blank line inside a table)
            flush()
            table_lines = []
            while i < len(lines):
                if is_table_line(lines[i]):
                    table_lines.append(lines[i])
                    i += 1
                elif not lines[i].strip() and i + 1 < len(lines) and is_table_line(lines[i + 1]):
                    i += 1
                else:
                    break
            if len(table_lines) >= 2:
                rows = parse_table_rows(table_lines)
                has_separator = any("\t" in l or "|" in l for l in table_lines)
                cells = [c for row in rows for c in row]
                numeric = sum(1 for c in cells if re.search(r"\d", c))
                wide_enough = max((len(r) for r in rows), default=0) >= 2
                if has_separator or (wide_enough and len(rows) >= 3
                                     and cells and numeric / len(cells) >= 0.25):
                    blocks.append({"type": "table", "text": "\n".join(table_lines),
                                   "rows": rows})
                    continue
                buffer.extend(table_lines)
                continue
            buffer.extend(table_lines)
            continue

        kind = classify_line(line, in_references)
        if kind == "header" and in_references:
            kind = "header"
        if kind in {"heading", "caption", "formula", "footnote", "reference"}:
            flush()
            blocks.append({"type": kind, "text": stripped})
            if kind == "heading" and stripped.lower().rstrip(":") in {"references", "bibliography", "参考文献"}:
                in_references = True
            i += 1
            continue
        buffer.append(line)
        if len(join_lines(buffer)) > 800 and re.search(r"[.!?。！？]$", stripped):
            flush()
        i += 1
    flush()
    return blocks


# ---------------------------------------------------------------------------
# document assembly
# ---------------------------------------------------------------------------

def build_document(source_id: str, pages: list[str], backend: str, path: str,
                   file_index: int, multi_file: bool) -> dict:
    pages, furniture = strip_furniture(pages)
    page_records = []
    all_blocks = []
    headings, captions, tables, formulas, footnotes, references = [], [], [], [], [], []
    section_stack: list[tuple[int, str]] = []
    hyphen_fixed = 0
    columns_pages = []
    block_counter = 0

    for page_no, raw_text in enumerate(pages, 1):
        ordered, two_column = order_columns(raw_text)
        if two_column:
            columns_pages.append(page_no)
        if re.search(r"\w-\n\w", ordered):
            hyphen_fixed += len(re.findall(r"\w-\n\w", ordered))
            ordered = re.sub(r"(\w)-\n(\w)", r"\1\2", ordered)
        blocks = segment_page(ordered)
        if page_no == 1 and blocks and blocks[0]["type"] == "paragraph":
            first = blocks[0]["text"]
            if (len(first) < 180 and not re.search(r"[.。!?！？]$", first)
                    and len(blocks) > 1 and blocks[1]["type"] == "heading"):
                blocks[0]["type"] = "heading"
                blocks[0]["level"] = 0
                blocks[0]["title_guess"] = True
        page_records.append({
            "source_id": source_id,
            "page": page_no,
            "chars": len(ordered.strip()),
            "blocks": len(blocks),
            "two_column": two_column,
            "empty": len(ordered.strip()) < 40,
        })
        for block in blocks:
            block_counter += 1
            pid = f"p{page_no:03d}-b{block_counter:03d}"
            if multi_file:
                pid = f"f{file_index}-" + pid
            btype = block["type"]
            text = block["text"]
            record = {
                "pid": pid,
                "source_id": source_id,
                "page": page_no,
                "block_index": block_counter,
                "type": btype,
                "text": text,
                "chars": len(text),
                "section": " > ".join(s[1] for s in section_stack) if section_stack else None,
                "bbox": None,
                "bbox_note": "text backend exposes no coordinates; page + block id is the locator",
            }
            if btype == "heading":
                level = block.get("level")
                if level is None:
                    level = heading_level(text)[0]
                title = text if level == 0 else heading_level(text)[1]
                while section_stack and section_stack[-1][0] >= level:
                    section_stack.pop()
                section_stack.append((level, title))
                record["level"] = level
                if block.get("title_guess"):
                    record["title_guess"] = True
                record["section"] = " > ".join(s[1] for s in section_stack)
                headings.append({"pid": pid, "page": page_no, "level": level,
                                 "text": title, "source_id": source_id,
                                 "title_guess": bool(block.get("title_guess"))})
            elif btype == "caption":
                match = CAPTION_RE.match(text)
                label = (match.group("label") if match else "").lower()
                kind = "table" if label.startswith(("table", "表")) else "figure"
                caption = {
                    "pid": pid, "page": page_no, "kind": kind,
                    "number": match.group("num") if match else None,
                    "text": text, "source_id": source_id,
                }
                record["caption_kind"] = kind
                captions.append(caption)
            elif btype == "table":
                rows = block.get("rows", [])
                widths = [len(r) for r in rows]
                table = {
                    "pid": pid, "page": page_no, "source_id": source_id,
                    "n_rows": len(rows), "n_cols": max(widths) if widths else 0,
                    "irregular_rows": [i for i, w in enumerate(widths, 1)
                                       if w != (max(widths) if widths else 0)],
                    "rows": rows,
                    "caption_pid": None,
                    "quote": short(" / ".join(" | ".join(r) for r in rows[:2])),
                }
                tables.append(table)
            elif btype == "formula":
                eq = EQ_NO_RE.search(text)
                formulas.append({
                    "pid": pid, "page": page_no, "source_id": source_id,
                    "raw": text, "eq_no": eq.group(1) if eq else None,
                })
            elif btype == "footnote":
                footnotes.append({"pid": pid, "page": page_no, "text": text,
                                  "source_id": source_id})
            elif btype == "reference":
                references.append({"pid": pid, "page": page_no, "text": text,
                                   "source_id": source_id})
            all_blocks.append(record)

    # bind captions to the nearest following table (same or next page)
    for caption in captions:
        if caption["kind"] != "table":
            continue
        for table in tables:
            if table["page"] in {caption["page"], caption["page"] + 1} and table["pid"] > caption["pid"]:
                table["caption_pid"] = caption["pid"]
                break

    return {
        "source_id": source_id,
        "path": path,
        "backend": backend,
        "pages": page_records,
        "blocks": all_blocks,
        "headings": headings,
        "captions": captions,
        "tables": tables,
        "formulas": formulas,
        "footnotes": footnotes,
        "references": references,
        "furniture_removed": furniture,
        "two_column_pages": columns_pages,
        "hyphenation_fixed": hyphen_fixed,
    }


def inline_text(case: dict) -> str | None:
    for key in ("document_text", "full_text", "paper_text", "document"):
        value = case.get(key)
        if isinstance(value, str) and len(value.strip()) >= 40:
            return value
    return None


# ---------------------------------------------------------------------------
# result assembly
# ---------------------------------------------------------------------------

CONTRACT_ALIASES = {
    "pages": "pages", "page_count": "stats.page_count", "blocks": "blocks",
    "paragraphs": "paragraphs", "tables": "tables", "formulas": "formulas",
    "equations": "formulas", "captions": "captions", "figures": "captions",
    "headings": "headings", "sections": "structure.sections",
    "structure": "structure", "markdown": "markdown", "full_text": "full_text",
    "text": "full_text", "references": "references",
    "empty_pages": "empty_pages", "no_text_layer": "no_text_layer",
    "reading_order": "reading_order", "qc": "qc", "stats": "stats",
    "statistics": "stats", "summary": "summary", "sources": "sources",
    "uncertainty": "uncertainty", "changes": "changes",
    "change_records": "changes", "status": "status", "case_id": "case_id",
}


def resolve_path(result: dict, dotted: str):
    value = result
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def fill_contract(case: dict, result: dict) -> tuple[dict, list[str]]:
    contract = case.get("output_contract") or case.get("output") or case.get("expected_output") or {}
    fields = list(contract.keys()) if isinstance(contract, dict) else list(contract or [])
    notes: list[str] = []
    for field in fields:
        field = str(field)
        if field in result and result[field] is not None:
            continue
        target = CONTRACT_ALIASES.get(field.lower())
        value = resolve_path(result, target) if target else None
        if value is not None:
            result[field] = value
            notes.append(f"contract field '{field}' mapped to result.{target}")
        else:
            result[field] = {
                "unmapped": True,
                "reason": "field name is not defined by this Skill's schema",
                "available_sections": sorted(k for k, v in result.items() if isinstance(v, (list, dict))),
            }
            notes.append(f"contract field '{field}' has no direct producer; explicit placeholder written")
    return result, notes


def build_result(case: dict, docs: list[dict], inputs: list[Path], backend_errors: list[str],
                 warnings: list[str]) -> dict:
    pages = [p for doc in docs for p in doc["pages"]]
    blocks = [b for doc in docs for b in doc["blocks"]]
    paragraphs = [b for b in blocks if b["type"] == "paragraph"]
    tables = [t for doc in docs for t in doc["tables"]]
    formulas = [f for doc in docs for f in doc["formulas"]]
    captions = [c for doc in docs for c in doc["captions"]]
    headings = [h for doc in docs for h in doc["headings"]]
    footnotes = [f for doc in docs for f in doc["footnotes"]]
    references = [r for doc in docs for r in doc["references"]]
    furniture = [f for doc in docs for f in doc["furniture_removed"]]
    empty_pages = [{"source_id": p["source_id"], "page": p["page"],
                    "reason": "empty_or_image_only"}
                   for p in pages if p["empty"]]
    total_chars = sum(p["chars"] for p in pages)
    total_pages = len(pages)

    no_text = {
        "detected": total_chars < 50 or (total_pages > 0 and len(empty_pages) / total_pages >= 0.8),
        "pages": [{"source_id": p["source_id"], "page": p["page"]} for p in empty_pages],
        "ratio": round(len(empty_pages) / total_pages, 3) if total_pages else 0.0,
        "failed_sources": backend_errors,
        "recommendation": ("run OCR on the listed pages; no text was synthesized" if empty_pages
                           else "no page could be parsed; supply an OCR-capable copy, the PDF password, or a text export"),
    }

    structure_sections = []
    for h in headings:
        structure_sections.append({"pid": h["pid"], "page": h["page"],
                                   "level": h["level"], "title": h["text"]})

    markdown_lines = []
    for block in blocks:
        if block["type"] == "heading":
            markdown_lines.append("#" * min(block.get("level", 1), 6) + " " + block["text"])
        elif block["type"] == "table":
            table = next((t for t in tables if t["pid"] == block["pid"]), None)
            if table and table["rows"]:
                width = table["n_cols"]
                rows = [r + [""] * (width - len(r)) for r in table["rows"]]
                markdown_lines.append("| " + " | ".join(rows[0]) + " |")
                markdown_lines.append("| " + " | ".join(["---"] * width) + " |")
                for row in rows[1:]:
                    markdown_lines.append("| " + " | ".join(row) + " |")
        elif block["type"] == "formula":
            markdown_lines.append("$$ " + block["text"] + " $$")
        else:
            markdown_lines.append(block["text"])
        markdown_lines.append("")

    irregular = [t["pid"] for t in tables if t["irregular_rows"]]
    qc = {
        "every_block_has_pid": all(bool(b["pid"]) for b in blocks),
        "unique_pids": len({b["pid"] for b in blocks}) == len(blocks),
        "paragraph_coverage": round(sum(p["chars"] for p in paragraphs) / total_chars, 3) if total_chars else 0.0,
        "tables": len(tables),
        "irregular_tables": irregular,
        "tables_without_caption": [t["pid"] for t in tables if not t["caption_pid"]],
        "formulas_without_eq_no": [f["pid"] for f in formulas if not f["eq_no"]],
        "headings_without_level": [h["pid"] for h in headings if not h["level"]],
        "human_review": [],
    }
    if irregular:
        qc["human_review"].append("irregular table row widths: " + ", ".join(irregular))
    if qc["tables_without_caption"]:
        qc["human_review"].append("tables without a detected caption: " + ", ".join(qc["tables_without_caption"]))
    if no_text["detected"]:
        qc["human_review"].append("no text layer on listed pages; OCR required")

    status = "success"
    if not docs:
        status = "partial" if inputs else "unable"
    elif no_text["detected"] or backend_errors:
        status = "partial"
    elif len(empty_pages) > 0 or irregular:
        status = "partial"

    stats = {
        "source_files": len(docs),
        "page_count": total_pages,
        "chars": total_chars,
        "blocks": len(blocks),
        "paragraphs": len(paragraphs),
        "headings": len(headings),
        "captions": len(captions),
        "tables": len(tables),
        "formulas": len(formulas),
        "footnotes": len(footnotes),
        "references": len(references),
        "empty_pages": len(empty_pages),
        "two_column_pages": sum(len(d["two_column_pages"]) for d in docs),
        "hyphenation_fixed": sum(d["hyphenation_fixed"] for d in docs),
    }

    uncertainty = list(warnings)
    if no_text["detected"]:
        if empty_pages:
            uncertainty.append("no usable text layer: pages listed in no_text_layer.pages were not parsed")
        elif backend_errors:
            uncertainty.append("no page could be parsed; see no_text_layer.failed_sources")
        else:
            uncertainty.append("no usable text layer: the document has too few characters")
    if backend_errors:
        uncertainty.extend(backend_errors)
    if irregular:
        uncertainty.append("some table rows have a different cell count; merged cells may be flattened")
    if any(p["two_column"] for p in pages):
        uncertainty.append("two-column order was rebuilt from recurring whitespace gaps; verify with page ids")
    if furniture:
        uncertainty.append(f"{len(furniture)} running header/footer line(s) were removed")
    if total_chars and qc["paragraph_coverage"] < 0.5:
        uncertainty.append("less than half of the characters fall in paragraph blocks; check tables/formulas")

    sources = []
    for doc in docs:
        sources.append({
            "source_id": doc["source_id"],
            "path": doc["path"],
            "backend": doc["backend"],
            "pages": len(doc["pages"]),
            "sha256": sha256(Path(doc["path"])) if Path(doc["path"]).is_file() else None,
        })
    for error in backend_errors:
        name = error.split(":", 1)[0]
        sources.append({
            "source_id": f"failed:{name}",
            "path": name,
            "backend": None,
            "pages": 0,
            "error": error,
            "sha256": None,
        })

    result = {
        "case_id": case.get("case_id") or case.get("caseId") or case.get("id"),
        "status": status,
        "task": "Parse the supplied document into page/block-addressable structure: text, headings, captions, tables, formulas, references.",
        "document": {
            "titles": headings[:1],
            "page_count": total_pages,
            "source_files": len(docs),
            "backends": sorted({d["backend"] for d in docs}),
        },
        "pages": pages,
        "blocks": blocks,
        "paragraphs": paragraphs,
        "headings": headings,
        "captions": captions,
        "tables": tables,
        "formulas": formulas,
        "footnotes": footnotes,
        "references": references,
        "structure": {"sections": structure_sections},
        "reading_order": {
            "method": "fixed-width column split at recurring whitespace gap; left column before right",
            "two_column_pages": [{"source_id": p["source_id"], "page": p["page"]}
                                 for p in pages if p["two_column"]],
            "furniture_removed": furniture,
        },
        "empty_pages": empty_pages,
        "no_text_layer": no_text,
        "full_text": "\n\n".join(b["text"] for b in blocks),
        "markdown": "\n".join(markdown_lines).strip(),
        "stats": stats,
        "summary": (f"{stats['page_count']} page(s), {stats['blocks']} blocks, "
                    f"{stats['headings']} headings, {stats['tables']} tables, "
                    f"{stats['formulas']} formulas, {stats['empty_pages']} empty page(s)."),
        "sources": sources,
        "uncertainty": uncertainty,
        "changes": [{
            "action": "initial_parse",
            "detail": "text and structure extracted from the supplied files; no content invented",
        }],
        "qc": qc,
        "output_contract": {},
        "contract_notes": [],
    }
    result, notes = fill_contract(case, result)
    result["contract_notes"] = notes
    if isinstance(case.get("output_contract"), dict):
        result["output_contract"] = {
            str(k): "see result sections" for k in case["output_contract"]
        }
    return result


# ---------------------------------------------------------------------------
# self test
# ---------------------------------------------------------------------------

SELF_TEST_TEXT = """Synthetic Paper Title
1 Introduction
Left column line one describes the cohort and the study design in enough detail.
Left column line two continues the description of the recruitment procedure.
Left column line three reports that all participants provided written consent.
Right column line one explains the imaging protocol used in this work.
Right column line two explains the preprocessing steps for the raw images.
Figure 1: Synthetic workflow of the proposed pipeline.
Table 1: Synthetic baseline results
Model\tAccuracy\tF1
BERT\t0.91\t0.88
SVM\t0.84\t0.80
Accuracy = (TP + TN) / N    (1)
2 Methods
We trained the model on the internal split and evaluated it on a held-out set.
\f
3 Results
The model reached an accuracy of 0.91 on the held-out set.
"""

SELF_TEST_CASE = {
    "case_id": "self-test-parse",
    "output_contract": {
        "pages": "page list",
        "tables": "tables",
        "formulas": "formulas",
        "no_text_layer": "report",
        "structure": "sections",
    },
    "document_text": SELF_TEST_TEXT,
}


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case_path = root / "case.json"
        case_path.write_text(json.dumps(SELF_TEST_CASE, ensure_ascii=False), encoding="utf-8")
        case = load_json(case_path)

        # column helper is deterministic on aligned text
        page = "\n".join([
            "Left alpha beta gamma delta epsilon zeta theta iota.".ljust(62) + "  " + "Right alpha beta gamma delta epsilon zeta theta.",
            "Left mu nu xi omicron pi rho sigma tau upsilon phi.".ljust(62) + "  " + "Right mu nu xi omicron pi rho sigma tau.",
            "Left one two three four five six seven eight nine.".ljust(62) + "  " + "Right one two three four five six seven eight.",
            "Left ten eleven twelve thirteen fourteen fifteen.".ljust(62) + "  " + "Right ten eleven twelve thirteen fourteen.",
            "Left sixteen seventeen eighteen nineteen twenty.".ljust(62) + "  " + "Right sixteen seventeen eighteen nineteen.",
            "Left twentyone twentytwo twentythree twentyfour.".ljust(62) + "  " + "Right twentyone twentytwo twentythree.",
        ])
        ordered, two_column = order_columns(page)
        assert two_column, "aligned columns were not detected"
        assert ordered.index("Left alpha") < ordered.index("Right alpha")

        text = case["document_text"]
        raw_pages = text.split("\f")
        doc = build_document("src:test", raw_pages, "text", str(case_path), 1, False)
        result = build_result(case, [doc], [case_path], [], [])

        types = {b["type"] for b in result["blocks"]}
        assert "heading" in types, types
        assert "caption" in types, types
        assert "table" in types, types
        assert "formula" in types, types
        assert result["tables"][0]["n_cols"] == 3, result["tables"][0]
        assert result["tables"][0]["n_rows"] >= 3
        assert result["formulas"][0]["eq_no"] == "1"
        assert result["stats"]["page_count"] == 2
        assert isinstance(result["pages"][0]["two_column"], bool)
        assert all(b["pid"] for b in result["blocks"])
        assert len({b["pid"] for b in result["blocks"]}) == len(result["blocks"])
        assert result["structure"]["sections"]
        for field in ("pages", "tables", "formulas", "no_text_layer", "structure"):
            assert field in result and result[field] is not None
        assert result["status"] in {"success", "partial"}

        # an empty document must be reported, not guessed
        empty = build_result(case, [], [], [], [])
        assert empty["status"] == "unable"
        assert empty["no_text_layer"]["detected"] is True or empty["stats"]["page_count"] == 0

        out = root / "result.json"
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        assert load_json(out)["case_id"] == "self-test-parse"
    print(json.dumps({"self_test": "PASS", "checks": [
        "two-column order restored", "headings/captions/tables/formulas classified",
        "page and block ids unique", "empty input reported as unable", "contract fields filled",
    ]}, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Parse a document into page/block-addressable structure.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    case_path = Path(args.case)
    if not case_path.is_file():
        print(f"error: case file not found: {case_path}", file=sys.stderr)
        return 1
    try:
        case = load_json(case_path)
    except Exception as exc:  # noqa: BLE001
        print(f"error: cannot read case.json: {exc}", file=sys.stderr)
        case = None
    if not isinstance(case, dict):
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "result.json").write_text(json.dumps({
            "case_id": None,
            "status": "unable",
            "reason": "case.json is missing, unreadable or not a JSON object",
            "sources": [{"path": str(case_path)}],
            "uncertainty": ["no case could be read; no document was parsed"],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 1

    docs: list[dict] = []
    warnings: list[str] = []
    backend_errors: list[str] = []
    text = inline_text(case)
    if text:
        raw_pages = text.split("\f")
        docs.append(build_document("case:text", raw_pages, "inline-text", str(case_path), 1, False))
        warnings.append("document text was inline in case.json; external files were not merged")

    inputs = find_inputs(case, case_path) if not docs else []
    multi = len(inputs) > 1
    for index, path in enumerate(inputs, 1):
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                pages, backend = pdf_pages(path)
            elif suffix == ".docx":
                pages, backend = docx_pages(path)
            else:
                pages, backend = plain_pages(path)
        except Exception as exc:  # noqa: BLE001
            backend_errors.append(f"{path.name}: {exc}")
            continue
        source_id = f"src:{path.stem}"
        docs.append(build_document(source_id, pages, backend, str(path), index, multi))

    if not docs and not backend_errors:
        backend_errors.append("no readable input document was found in case.json or /input")

    result = build_result(case, docs, inputs, backend_errors, warnings)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "case_id": result["case_id"],
        "pages": result["stats"]["page_count"],
        "blocks": result["stats"]["blocks"],
        "tables": result["stats"]["tables"],
        "formulas": result["stats"]["formulas"],
        "empty_pages": result["stats"]["empty_pages"],
        "out": str(out_dir / "result.json"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
