#!/usr/bin/env python3
"""Build a section-aligned paper card and anchored notes from a case input.

Deterministic, zero-dependency skeleton:
  * extracts paragraphs with page / paragraph / section anchors;
  * aligns candidate notes to the paper's own section order;
  * fills a fixed paper card (question, data, methods, findings, limitations);
  * emits a searchable note list, an anchor index and honest gaps.

Usage:
  python3 paper_notes.py --case /input/case.json --out /app/output/result.json
  python3 paper_notes.py --self-test
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

SCHEMA_VERSION = "0.1.0"

CAPTION_RE = re.compile(r"^(figure|fig\.?|table|图|表)\s*\d", re.IGNORECASE)
HEADING_NUM_RE = re.compile(r"^(\d+(\.\d+)*)[.)]?\s+\S")
KNOWN_HEADINGS = {
    "abstract", "summary", "introduction", "background", "related work",
    "materials and methods", "methods", "method", "methodology", "results",
    "results and discussion", "discussion", "conclusion", "conclusions",
    "limitations", "references", "bibliography", "acknowledgements",
    "acknowledgments", "supplementary information", "data availability",
    "摘要", "引言", "前言", "方法", "材料与方法", "结果", "讨论", "结论",
    "参考文献", "致谢", "局限",
}
SENT_SPLIT = re.compile(
    r"(?<=[。！？；])|(?<=[.!?])\s+(?=[A-Z0-9\u201c(\[\u4e00-\u9fff])"
)
ABBREV = ["et al.", "e.g.", "i.e.", "Fig.", "Figs.", "Eq.", "Eqs.", "vs.",
          "approx.", "Ref.", "Refs.", "No.", "Dr.", "cf.", "ca.", "resp."]

FIELD_CUES = {
    "research_question": [
        "we aim", "we aimed", "this study", "we investigate", "we examined",
        "we test", "research question", "objective", "here we", "we asked",
        "the purpose", "本研究", "本文", "目的", "探讨", "旨在",
    ],
    "data": [
        "dataset", "data set", "samples", "participants", "cohort", "patients",
        "mice", "rats", "cells", "specimens", "images", "records", "survey",
        "n =", "n=", "we collected", "were collected", "data were",
        "样本", "数据", "受试者", "患者", "例",
    ],
    "methods": [
        "we used", "we performed", "we measured", "we analyzed", "we analysed",
        "method", "protocol", "assay", "model", "regression", "randomized",
        "randomised", "trained", "sequenced", "stained", "问卷", "实验", "方法",
        "采用", "检测",
    ],
    "findings": [
        "we found", "we show", "results show", "results indicate", "observed",
        "increased", "decreased", "significant", "p <", "p=", "p =",
        "correlat", "associated", "higher", "lower", "no difference",
        "结果表明", "发现", "显著", "升高", "降低",
    ],
    "limitations": [
        "limitation", "limited", "small sample", "cannot", "cannot be",
        "future work", "further studies", "further research", "however",
        "not generalize", "single center", "single-centre", "bias",
        "局限", "不足", "有待", "未来", "无法",
    ],
}
FIELD_ORDER = ["research_question", "data", "methods", "findings", "limitations"]

NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
UNIVERSAL_RE = re.compile(r"\b(all|always|never|every|none|no one|所有|总是|从不)\b", re.I)


# --------------------------------------------------------------------------- #
# input discovery
# --------------------------------------------------------------------------- #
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


def find_input_files(case: dict, case_path: Path) -> list[Path]:
    candidates: list[str] = []
    for key in ("input_files", "inputs", "files", "materials", "source",
                "source_file", "document", "pdf", "paper", "path"):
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
    resolved, seen = [], set()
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


def inline_texts(case: dict) -> list[tuple[str, str]]:
    """Return (label, text) pairs embedded directly in case.json."""
    out = []
    for key in ("text", "content", "paper_text", "document_text", "full_text",
                "source_text", "abstract"):
        value = case.get(key)
        if isinstance(value, str) and len(value.strip()) >= 40:
            out.append((f"inline:{key}", value))
    material = case.get("material")
    if isinstance(material, dict):
        for key in ("text", "content"):
            value = material.get(key)
            if isinstance(value, str) and len(value.strip()) >= 40:
                out.append((f"inline:material.{key}", value))
    return out


# --------------------------------------------------------------------------- #
# text backends
# --------------------------------------------------------------------------- #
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
            return [(i + 1, p.extract_text() or "") for i, p in enumerate(pdf.pages)], "pdfplumber"
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(path))
        return [(i + 1, p.extract_text() or "") for i, p in enumerate(reader.pages)], "pypdf"
    except Exception:
        pass
    if shutil.which("pdftotext"):
        proc = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                              capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return [(i + 1, t) for i, t in enumerate(proc.stdout.split("\f"))], "pdftotext"
    raise RuntimeError("no PDF text backend (PyMuPDF / pdfplumber / pypdf / pdftotext)")


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
    xml = xml.replace("</w:p>", "\n\n")
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    return re.sub(r"<[^>]+>", "", xml)


def read_plain(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# paragraph / section segmentation
# --------------------------------------------------------------------------- #
def clean_line(line: str) -> str:
    line = unicodedata.normalize("NFKC", line)
    line = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", line)
    return re.sub(r"[ \t]+", " ", line).strip()


def split_blocks(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        lines = [clean_line(l) for l in block.split("\n") if l.strip()]
        if not lines:
            continue
        buf = []
        for line in lines:
            short_heading = (len(line) <= 120 and HEADING_NUM_RE.match(line))
            known = line.rstrip(":").strip().lower() in KNOWN_HEADINGS and len(line) < 80
            if CAPTION_RE.match(line) or short_heading or known:
                if buf:
                    out.append(" ".join(buf))
                    buf = []
                out.append(line)
            else:
                buf.append(line)
        if buf:
            out.append(" ".join(buf))
    return [b for b in out if b.strip()]


def is_heading(text: str) -> bool:
    s = text.strip().rstrip(":").strip()
    low = s.lower()
    if low in KNOWN_HEADINGS:
        return True
    if HEADING_NUM_RE.match(s) and len(s) <= 120 and not s.endswith("."):
        return True
    if len(s) <= 70 and s.isupper() and len(s.split()) <= 8:
        return True
    return False


def build_paragraphs(pages: list[tuple[int, str]], file_index: int,
                     multi: bool) -> list[dict]:
    paragraphs = []
    section = ""
    section_id = "S00"
    sec_counter = 0
    for page_no, page_text in pages:
        idx = 0
        for block in split_blocks(page_text):
            idx += 1
            if is_heading(block):
                section = block.strip().rstrip(":")
                sec_counter += 1
                section_id = f"S{sec_counter:02d}"
                kind = "heading"
            elif CAPTION_RE.match(block):
                kind = "caption"
            else:
                kind = "paragraph"
            pid = f"F{file_index}-P{page_no:03d}-{idx:02d}" if multi else f"P{page_no:03d}-{idx:02d}"
            paragraphs.append({
                "pid": pid, "page": page_no, "section": section,
                "section_id": section_id, "type": kind, "text": block,
                "chars": len(block),
            })
    return paragraphs


def protect_abbrev(text: str) -> str:
    for i, abbr in enumerate(ABBREV):
        text = text.replace(abbr, abbr.replace(".", f"\x00{i}\x00"))
    return text


def restore_abbrev(text: str) -> str:
    return re.sub(r"\x00(\d+)\x00", lambda m: ".", text)


def split_sentences(text: str) -> list[str]:
    guarded = protect_abbrev(text)
    parts = [p for p in SENT_SPLIT.split(guarded) if p and p.strip()]
    return [restore_abbrev(p).strip() for p in parts]


def sentence_offsets(paragraph: str) -> list[tuple[str, int, int]]:
    """Sentence text with character offsets valid against the original paragraph."""
    out, cursor = [], 0
    for sent in split_sentences(paragraph):
        start = paragraph.find(sent, cursor)
        if start < 0:  # whitespace-normalised variant; fall back to a loose search
            start = paragraph.lower().find(sent.lower(), cursor)
        if start < 0:
            continue
        cursor = start + len(sent)
        out.append((sent, start, cursor))
    return out


# --------------------------------------------------------------------------- #
# note extraction
# --------------------------------------------------------------------------- #
def cue_hits(text: str, field: str) -> int:
    low = text.lower()
    return sum(1 for cue in FIELD_CUES[field] if cue in low)


def has_number(text: str) -> bool:
    return bool(NUMBER_RE.search(text))


def word_count(text: str, cjk: bool) -> int:
    if cjk:
        return len([c for c in text if "\u4e00" <= c <= "\u9fff"])
    return len(re.findall(r"[A-Za-z0-9]+", text))


def is_cjk(text: str) -> bool:
    cjk = len([c for c in text if "\u4e00" <= c <= "\u9fff"])
    return cjk >= max(6, len(text) // 4)


def make_note(note_id: str, field: str, sentence: str, para: dict,
              start: int, end: int, confidence: str) -> dict:
    anchor = f"p.{para['page']}/{para['pid']}"
    return {
        "note_id": note_id,
        "field": field,
        "fields": [field],
        "text": sentence,
        "quote": sentence,
        "anchor": anchor,
        "page": para["page"],
        "paragraph_id": para["pid"],
        "section": para["section"] or "unlabelled",
        "section_id": para["section_id"],
        "char_start": start,
        "char_end": end,
        "confidence": confidence,
        "machine_checks": ["quote_in_source", "anchor_page_matches"],
    }


def build_card(paragraphs: list[dict]) -> tuple[dict, list[dict], list[dict]]:
    candidates = []
    for para in paragraphs:
        if para["type"] == "heading" or para["chars"] < 20:
            continue
        for sent, start, end in sentence_offsets(para["text"]):
            cjk = is_cjk(sent)
            n_words = word_count(sent, cjk)
            if n_words < (6 if cjk else 5) or n_words > (300 if cjk else 90):
                continue
            low = sent.lower()
            if low.startswith(("references", "acknowledg")):
                continue
            for field in FIELD_ORDER:
                score = cue_hits(sent, field)
                if field == "findings" and score and has_number(sent):
                    score += 1
                if score:
                    candidates.append({
                        "field": field, "sentence": sent, "para": para,
                        "start": start, "end": end, "score": score,
                    })

    card, used = {}, {}
    notes: list[dict] = []
    by_span: dict[tuple[str, int], dict] = {}
    counter = 0
    for field in FIELD_ORDER:
        pool = [c for c in candidates if c["field"] == field]
        pool.sort(key=lambda c: (-c["score"], c["para"]["page"], c["start"]))
        chosen, seen = [], set()
        for cand in pool:
            key = cand["sentence"][:120].lower()
            if key in seen:
                continue
            seen.add(key)
            span = (cand["para"]["pid"], cand["start"])
            if span in by_span:
                note = by_span[span]
                if field not in note["fields"]:
                    note["fields"].append(field)
            else:
                counter += 1
                note = make_note(f"N{counter:03d}", field, cand["sentence"],
                                 cand["para"], cand["start"], cand["end"],
                                 "high" if cand["score"] >= 2 else "medium")
                by_span[span] = note
                notes.append(note)
            chosen.append(note)
            if len(chosen) >= 3:
                break
        if chosen:
            ids = [n["note_id"] for n in chosen]
            card[field] = {
                "value": chosen[0]["text"],
                "note_ids": ids,
                "anchor": chosen[0]["anchor"],
                "confidence": "high" if len(chosen) >= 2 else "medium",
                "status": "reported",
            }
            used[field] = chosen
        else:
            card[field] = {
                "value": "",
                "note_ids": [],
                "anchor": "",
                "confidence": "none",
                "status": "not_reported",
            }

    # attach anchors of supporting notes to each card field
    for field in FIELD_ORDER:
        if field in used:
            card[field]["supporting_anchors"] = [n["anchor"] for n in used[field]]
    return card, notes, [c for c in candidates]


def build_section_notes(paragraphs: list[dict], notes: list[dict]) -> list[dict]:
    order: list[str] = []
    by_section: dict[str, list[dict]] = {}
    for para in paragraphs:
        key = para["section_id"]
        if key not in by_section:
            by_section[key] = []
            order.append(key)
        by_section[key].append(para)

    section_notes = []
    for sid in order:
        paras = by_section[sid]
        heading = next((p["text"] for p in paras if p["type"] == "heading"), "")
        if not heading:
            heading = "Front matter / unlabelled"
        pages = [p["page"] for p in paras]
        key_points = [n for n in notes if n["section_id"] == sid][:4]
        role = "unknown"
        low = heading.lower()
        if any(k in low for k in ("introduction", "background", "引言", "前言")):
            role = "motivation and question"
        elif any(k in low for k in ("method", "material", "方法")):
            role = "data and procedure"
        elif any(k in low for k in ("result", "结果")):
            role = "findings"
        elif any(k in low for k in ("discussion", "讨论")):
            role = "interpretation and limits"
        elif any(k in low for k in ("conclusion", "结论", "摘要", "abstract")):
            role = "claim summary"
        section_notes.append({
            "section_id": sid,
            "heading": heading,
            "role": role,
            "page_start": min(pages),
            "page_end": max(pages),
            "paragraph_ids": [p["pid"] for p in paras if p["type"] != "heading"],
            "key_points": [
                {"text": n["text"], "anchor": n["anchor"], "note_id": n["note_id"]}
                for n in key_points
            ],
            "paragraph_count": len([p for p in paras if p["type"] == "paragraph"]),
            "word_count": sum(p["chars"] for p in paras),
        })
    return section_notes


def build_figure_anchors(paragraphs: list[dict]) -> list[dict]:
    out = []
    for para in paragraphs:
        if para["type"] != "caption":
            continue
        label = re.match(r"^((?:figure|fig\.?|table|图|表)\s*\d+[A-Za-z]?)", para["text"], re.I)
        out.append({
            "label": label.group(1) if label else "caption",
            "page": para["page"],
            "paragraph_id": para["pid"],
            "anchor": f"p.{para['page']}/{para['pid']}",
            "quote": para["text"][:300],
        })
    return out


def build_index(notes: list[dict]) -> dict:
    index: dict[str, list[str]] = {}
    for note in notes:
        tokens = set(re.findall(r"[a-z][a-z\-]{3,}", note["text"].lower()))
        cjk = re.findall(r"[\u4e00-\u9fff]{2,}", note["text"])
        tokens.update(cjk)
        for token in list(tokens)[:40]:
            index.setdefault(token, [])
            if note["note_id"] not in index[token]:
                index[token].append(note["note_id"])
    trimmed = dict(sorted(index.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:200])
    return trimmed


def derive_metadata(case: dict, paragraphs: list[dict], pages: list[tuple[int, str]]) -> dict:
    meta = case.get("metadata") if isinstance(case.get("metadata"), dict) else {}
    meta = dict(meta)
    for key in ("title", "doi", "year", "authors", "journal"):
        for source in (case, meta):
            value = source.get(key) if isinstance(source, dict) else None
            if value and key not in meta:
                meta[key] = value
    joined = "\n".join(t for _, t in pages[:2]) if pages else ""
    if not meta.get("title"):
        first = next((p["text"] for p in paragraphs
                      if p["type"] in ("heading", "paragraph") and 10 < len(p["text"]) < 200), "")
        meta["title"] = re.sub(r"^(title|标题)\s*[:：]\s*", "", first, flags=re.I) or "not_reported"
    if not meta.get("doi"):
        m = DOI_RE.search(joined)
        meta["doi"] = m.group(0) if m else "not_reported"
    if not meta.get("year"):
        years = [int(y) for y in YEAR_RE.findall(joined)]
        meta["year"] = str(max(years)) if years else "not_reported"
    meta.setdefault("authors", "not_reported")
    meta.setdefault("journal", "not_reported")
    return {k: meta.get(k) for k in ("title", "authors", "year", "doi", "journal")}


# --------------------------------------------------------------------------- #
# contract completion
# --------------------------------------------------------------------------- #
def contract_fields(case: dict) -> list[str]:
    contract = (case.get("output_contract") or case.get("output")
                or case.get("expected_output") or case.get("result_contract") or {})
    if isinstance(contract, dict):
        return [str(k) for k in contract]
    if isinstance(contract, list):
        return [str(i) for i in contract]
    return []


ALIASES = {
    "paper_card": ["card", "papercard", "structured_card", "paper_information"],
    "section_notes": ["sections", "section_summary", "section_summaries",
                      "section_notes_list", "outline"],
    "notes": ["note_items", "structured_notes", "knowledge_notes",
              "note_list", "notes_list"],
    "anchors": ["evidence", "evidence_links", "citations", "references",
                "source_anchors"],
    "sources": ["source", "provenance", "source_list"],
    "uncertainty": ["uncertainties", "gaps", "limitations"],
    "changes": ["change_records", "change_log", "edits"],
}


def complete_contract(result: dict, fields: list[str]) -> list[dict]:
    notes = []
    for field in fields:
        if result.get(field) is not None:
            notes.append({"field": field, "mapping": "native"})
            continue
        mapped = None
        for native, aliases in ALIASES.items():
            if field == native or field in aliases or field.lower() in [a.lower() for a in aliases]:
                mapped = native
                break
        if mapped and result.get(mapped) is not None:
            result[field] = result[mapped]
            notes.append({"field": field, "mapping": f"alias:{mapped}"})
            continue
        result[field] = {
            "status": "best_effort",
            "note": "field not defined by this Skill; nearest structured outputs attached",
            "available_fields": sorted(k for k in result if k not in fields),
            "summary": {
                "card_fields_reported": sum(
                    1 for k, v in result.get("paper_card", {}).items()
                    if isinstance(v, dict) and v.get("status") == "reported"
                ),
                "notes": len(result.get("notes", []) or []),
            },
        }
        notes.append({"field": field, "mapping": "generic", "reason": "unknown_contract_field"})
    return notes


# --------------------------------------------------------------------------- #
# main pipeline
# --------------------------------------------------------------------------- #
def extract(pages: list[tuple[int, str]], file_index: int, multi: bool):
    return build_paragraphs(pages, file_index, multi)


def run(case_path: Path, out_path: Path, work: Path) -> dict:
    case = load_case(case_path)
    case_id = case.get("case_id") or case.get("caseId") or case.get("id") or "unknown-case"
    work.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    files = find_input_files(case, case_path)
    inline = inline_texts(case)
    all_pages: list[tuple[int, str]] = []
    sources: list[dict] = []
    backends: list[str] = []
    files_meta: list[dict] = []
    empty_pages: list[dict] = []
    errors: list[str] = []
    multi = len(files) + len(inline) > 1

    for idx, path in enumerate(files, 1):
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                pages, backend = pdf_pages(path)
            elif suffix == ".docx":
                pages, backend = [(1, docx_text(path))], "docx-zip"
            else:
                pages, backend = [(1, read_plain(path))], "text"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{path.name}: {exc}")
            continue
        backends.append(backend)
        files_meta.append({
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
            "backend": backend,
            "pages": len(pages),
        })
        empty_pages += [{"page": p, "file": path.name} for p, t in pages if len(t.strip()) < 40]
        all_pages += [(p, t) for p, t in pages]
        sources.append({"kind": "file", "file": str(path), "pages": len(pages), "backend": backend})

    for label, text in inline:
        all_pages += [(1, text)]
        backends.append("inline-text")
        sources.append({"kind": "inline", "label": label, "pages": 1})

    if not all_pages:
        result = {
            "case_id": case_id,
            "status": "unable",
            "reason": "no_readable_input",
            "message": "No readable PDF/TXT/MD/DOCX and no inline text in case.json.",
            "errors": errors,
            "sources": sources,
            "uncertainty": [{"kind": "input", "detail": "no readable material"}],
            "changes": [],
            "notes": [],
            "paper_card": {},
            "section_notes": [],
            "anchors": {},
            "contract_notes": [],
        }
        result["contract_notes"] = complete_contract(result, contract_fields(case))
        write_result(out_path, result)
        return result

    if files:
        paragraphs = extract(all_pages, 1, multi)
    else:
        paragraphs = extract(all_pages, 1, multi)

    total_chars = sum(p["chars"] for p in paragraphs)
    card, notes, candidates = build_card(paragraphs)
    sections = build_section_notes(paragraphs, notes)
    anchored = {p["pid"]: {"page": p["page"], "section": p["section"],
                           "type": p["type"], "sha1": hashlib.sha1(
                               p["text"].encode("utf-8")).hexdigest()[:12]}
                for p in paragraphs}
    figures = build_figure_anchors(paragraphs)
    meta = derive_metadata(case, paragraphs, all_pages)

    para_by_pid = {p["pid"]: p for p in paragraphs}
    verified = 0
    for note in notes:
        para = para_by_pid.get(note["paragraph_id"])
        quote_ok = bool(para and note["quote"] in para["text"])
        span_ok = bool(para and para["text"][note["char_start"]:note["char_end"]] == note["quote"])
        page_ok = bool(para and para["page"] == note["page"])
        note["machine_checks"] = {
            "quote_in_source": quote_ok,
            "char_span_exact": span_ok,
            "page_matches": page_ok,
        }
        verified += int(quote_ok and page_ok)

    reported = [f for f in FIELD_ORDER if card[f]["status"] == "reported"]
    missing = [f for f in FIELD_ORDER if card[f]["status"] != "reported"]
    uncertainty = []
    for field in missing:
        uncertainty.append({
            "field": field,
            "kind": "not_reported",
            "detail": f"no sentence cue for '{field}' found in the supplied text",
            "action": "read the full text manually; do not invent a value",
        })
    if not any(p["type"] == "heading" for p in paragraphs):
        uncertainty.append({
            "field": "sections",
            "kind": "structure",
            "detail": "no section headings detected; section order falls back to document order",
            "action": "confirm headings from the PDF layout",
        })
    if empty_pages:
        uncertainty.append({
            "field": "text_layer",
            "kind": "empty_pages",
            "detail": f"{len(empty_pages)} page(s) yielded <40 characters",
            "action": "run OCR on those pages and re-run",
        })
    if any("no PDF text backend" in e for e in errors):
        uncertainty.append({
            "field": "pdf_backend",
            "kind": "backend",
            "detail": "no PDF text backend available",
            "action": "install PyMuPDF or pdftotext, or supply a text layer",
        })

    status = "success"
    reason = None
    if total_chars < 200 or len(reported) < 2:
        status, reason = "partial", "thin_or_incomplete_text"
    elif not notes:
        status, reason = "partial", "no_note_candidates"

    qc = {
        "quotes_total": len(notes),
        "quotes_verified": verified,
        "all_quotes_verified": bool(notes) and verified == len(notes),
        "sections_detected": any(p["type"] == "heading" for p in paragraphs),
        "card_fields_reported": len(reported),
        "card_fields_total": len(FIELD_ORDER),
    }
    if notes and verified < len(notes):
        uncertainty.append({
            "field": "anchors",
            "kind": "quote_fidelity",
            "detail": f"{len(notes) - verified} note(s) failed exact quote/offset verification",
            "action": "re-read those anchors before citing",
        })

    result = {
        "case_id": case_id,
        "status": status,
        "schema_version": SCHEMA_VERSION,
        "paper": meta,
        "paper_card": card,
        "section_notes": sections,
        "notes": notes,
        "note_count": len(notes),
        "anchors": anchored,
        "figure_table_anchors": figures,
        "search_index": build_index(notes),
        "qc": qc,
        "sources": sources,
        "extraction": {
            "backends": sorted(set(backends)),
            "files": files_meta,
            "pages": len(all_pages),
            "paragraphs": len(paragraphs),
            "chars": total_chars,
            "empty_pages": empty_pages,
            "errors": errors,
        },
        "uncertainty": uncertainty,
        "changes": [{
            "action": "generated",
            "detail": "paper card + section notes built by deterministic rule pass",
            "review": "verify each quote against its anchor before reuse",
        }],
        "contract_notes": [],
    }
    result["contract_notes"] = complete_contract(result, contract_fields(case))
    if not result["contract_notes"]:
        result["contract_notes"] = [{
            "field": "(none)",
            "mapping": "none",
            "reason": "case.json declared no output_contract; generic schema emitted",
        }]
    result["reason"] = reason

    write_result(out_path, result)
    write_side_outputs(work, result)
    return result


def write_result(out_path: Path, result: dict) -> None:
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")


def write_side_outputs(work: Path, result: dict) -> None:
    (work / "notes.jsonl").write_text(
        "\n".join(json.dumps(n, ensure_ascii=False) for n in result.get("notes", [])) + "\n",
        encoding="utf-8")
    card = result.get("paper_card", {})
    lines = [f"# Paper card — {result.get('paper', {}).get('title', '')}", ""]
    for field in FIELD_ORDER:
        entry = card.get(field) if isinstance(card, dict) else None
        if not isinstance(entry, dict):
            continue
        value = entry.get("value") or "(not reported)"
        lines.append(f"## {field}")
        lines.append(value)
        lines.append(f"anchor: {entry.get('anchor') or '-'} | confidence: {entry.get('confidence')}")
        lines.append("")
    lines.append("## Sections")
    for sec in result.get("section_notes", []):
        lines.append(f"- [{sec['section_id']}] {sec['heading']} "
                     f"(p.{sec['page_start']}-{sec['page_end']}, {sec['paragraph_count']} paragraphs)")
    (work / "paper_card.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_failure(case_path: Path, out_path: Path, message: str) -> dict:
    case_id = "unknown-case"
    try:
        case = load_case(case_path)
        case_id = case.get("case_id") or case.get("caseId") or case.get("id") or case_id
        fields = contract_fields(case)
    except Exception:
        fields = []
    result = {
        "case_id": case_id,
        "status": "unable",
        "reason": "runtime_error",
        "message": message,
        "sources": [],
        "uncertainty": [{"kind": "runtime", "detail": message}],
        "changes": [],
        "paper_card": {"research_question": {"value": "", "status": "not_reported"},
                       "data": {"value": "", "status": "not_reported"},
                       "methods": {"value": "", "status": "not_reported"},
                       "findings": {"value": "", "status": "not_reported"},
                       "limitations": {"value": "", "status": "not_reported"}},
        "section_notes": [],
        "notes": [],
        "anchors": {},
        "contract_notes": [],
    }
    result["contract_notes"] = complete_contract(result, fields)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_result(out_path, result)
    return result


# --------------------------------------------------------------------------- #
# self-test
# --------------------------------------------------------------------------- #
SAMPLE = """Title: Sample Study of Widget Responses

Abstract
We investigated whether widget therapy changes response latency in adults.

Introduction
Prior work reports mixed effects of widget therapy on response latency.

Materials and Methods
We used a randomized sample of 48 participants (n = 48) and measured latency in ms.

Results
We found that widget therapy decreased response latency by 12 ms (p < 0.05).
No difference was observed in error rate.

Discussion
A key limitation is the small single-center sample; further studies are needed.
"""


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case = {
            "case_id": "self-test-06",
            "text": SAMPLE,
            "output_contract": {
                "paper_card": "card fields with anchors",
                "section_notes": "notes aligned to sections",
                "evidence": "quote anchors",
                "custom_score": "unknown field",
            },
        }
        (root / "case.json").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
        out = root / "out" / "result.json"
        result = run(root / "case.json", out, root / "work")

        assert result["case_id"] == "self-test-06", result
        assert result["status"] == "success", result["status"]
        assert result["paper_card"]["findings"]["status"] == "reported", result["paper_card"]
        assert result["section_notes"], "no sections"
        assert any(s["heading"].lower().startswith("results") for s in result["section_notes"])
        for note in result["notes"]:
            assert note["anchor"].startswith("p."), note
            assert note["quote"], note
            assert note["paragraph_id"] in result["anchors"], note

        # every contract field present and non-null
        for field in case["output_contract"]:
            assert result.get(field) is not None, field
        assert result["evidence"], "alias mapping for evidence failed"
        assert result["custom_score"]["status"] == "best_effort"
        assert any(n["mapping"] == "generic" for n in result["contract_notes"])

        # no-input path
        bad = root / "bad.json"
        bad.write_text(json.dumps({"case_id": "no-input"}), encoding="utf-8")
        result2 = run(bad, root / "out2.json", root / "work2")
        assert result2["status"] == "unable", result2
        assert result2["case_id"] == "no-input"

    print(json.dumps({"self_test": "PASS", "skill": "paper-card-notes",
                      "schema_version": SCHEMA_VERSION}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build section-aligned paper card and anchored notes from case.json.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--out", default="/app/output/result.json")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--self-test", action="store_true",
                        help="run built-in synthetic checks and exit")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    case_path, out_path = Path(args.case), Path(args.out)
    if not case_path.is_file():
        result = write_failure(case_path, out_path, f"case file not found: {case_path}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    try:
        result = run(case_path, out_path, Path(args.work))
    except Exception as exc:  # noqa: BLE001
        result = write_failure(case_path, out_path, f"{type(exc).__name__}: {exc}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1

    summary = {
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "notes": len(result.get("notes", [])),
        "sections": len(result.get("section_notes", [])),
        "reported_card_fields": [
            k for k, v in result.get("paper_card", {}).items()
            if isinstance(v, dict) and v.get("status") == "reported"
        ],
        "output": str(out_path),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
