#!/usr/bin/env python3
"""Decompose paper claims into atomic nanopublications with bound evidence.

Deterministic first pass:
  * extracts text with page / paragraph / section anchors;
  * splits sentences into clauses that each carry one checkable claim;
  * maps the main verb to a small controlled relation vocabulary;
  * keeps subject, object, polarity and scope qualifiers;
  * binds a minimal evidence quote and records the provenance chain;
  * runs rule checks (over-broad, hedge dropped, missing object, ...);
  * exports machine-readable JSON plus a non-normative TriG preview.

Usage:
  python3 nanopub.py --case /input/case.json --out /app/output/result.json
  python3 nanopub.py --self-test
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
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "0.1.0"
MAX_ASSERTIONS = 200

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

# Ordered: the first matching relation wins.
RELATIONS: list[tuple[str, str, str]] = [
    ("decreases", r"\b(decreas|reduc|lower|diminish|attenuat|inhibit|suppress|declin)\w*|降低|减少|下降|抑制|减弱",
     "subject lowers / inhibits object"),
    ("increases", r"\b(increas|enhanc|rais|elevat|promot|augment|improv)\w*|升高|增加|提高|促进|增强",
     "subject raises / promotes object"),
    ("causes", r"\b(caus|lead(?:s|ing)?\s+to|result(?:s|ing)?\s+in|induc|trigger)\w*|导致|引起|造成",
     "subject causes / leads to object"),
    ("associated_with", r"\b(associat|correlat|relat|linked)\w*|相关|关联",
     "subject is statistically associated with object"),
    ("predicts", r"\b(predict|forecast)\w*", "subject predicts object"),
    ("measured_as", r"\b(measur|quantif|assess|evaluat|estimat)\w*",
     "object is the measured quantity or method"),
    ("reports", r"\b(show|demonstrat|indicat|suggest|find|found|report|reveal|observ)\w*|显示|表明|发现|提示|报道",
     "the source reports object as a finding"),
    ("uses", r"\b(us|employ|appl|adopt|enrol|enroll|recruit|includ)\w*|采用|使用|应用|纳入|选取|招募", "subject uses object"),
    ("no_effect", r"\b(?:(?:had|has|have|showed|shows?|demonstrated|revealed|found)\s+)?"
     r"(?:no|without)\s+(?:significant\s+)?(?:effect|difference|change|association)\b"
     r"|\b(?:did|does|do)\s+not\s+(?:significantly\s+)?(?:change|affect|alter|differ)\b"
     r"|未见|无显著|没有显著|无差异|无变化",
     "no effect / no difference was reported"),
    ("is_a", r"\b(is|are|was|were|be|been|being|remains?|represents?)\b|是",
     "subject has property / belongs to class object"),
    ("differs_from", r"\b(differ|higher\s+than|lower\s+than|greater\s+than|less\s+than)\w*",
     "subject differs from object"),
    ("acts_on", r"\bact(?:s|ed|ing)?\s+on\b|\u9776\u5411|\u4f5c\u7528\u4e8e",
     "subject acts on / targets object"),
    ("related_to", r"\b(has|have|had|with|among|between)\b",
     "weak/default relation; human review required"),
]
REL_RE = {name: re.compile(pattern, re.I) for name, pattern, _ in RELATIONS}
VOCAB = {name: desc for name, _, desc in RELATIONS}

HEDGE_RE = re.compile(
    r"\b(may|might|could|possibly|potentially|likely|unlikely|appear|appears|"
    r"seem|seems|suggest|suggests|suggested|putative)\b|可能|或许|推测|提示", re.I)
NEG_RE = re.compile(
    r"\b(not|no|never|none|neither|nor|without|cannot|can't|don't|doesn't|"
    r"didn't|isn't|aren't|wasn't|weren't|fail(?:ed|s)?\s+to|lack(?:s|ed)?)\b|"
    r"不|无|未|没|没有|非|并非|不能|无法", re.I)
UNIVERSAL_RE = re.compile(r"\b(all|always|never|every|none|no one)\b|所有|总是|从不", re.I)
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")

QUALIFIERS = [
    ("sample_size", re.compile(r"\bn\s*=\s*\d+|\d+\s*(?:\u4f8b|\u540d|\u4eba|\u53ea)", re.I)),
    ("p_value", re.compile(r"\bp\s*[<>=]\s*0?\.\d+", re.I)),
    ("stat_interval", re.compile(r"\b95\s*%\s*CI\b[^,;.]*", re.I)),
    ("effect_size", re.compile(
        r"[+\-\u2212\u00b1]?\d+(?:\.\d+)?\s*(?:%|mmHg|ms|mg/kg|mg|kg|cm|mm|\u00b5g|\u03bcg|"
        r"fold|\u00b0C|h|hours?|days?|weeks?)", re.I)),
    ("population", re.compile(
        r"\b(?:in|among|for)\s+(?:adults|children|mice|rats|patients|women|men|"
        r"older adults|participants|cells)\b", re.I)),
    ("setting", re.compile(r"\b(?:in vitro|in vivo|ex vivo|in silico)\b", re.I)),
    ("timepoint", re.compile(r"\b(?:at|after)\s+\d+\s*(?:h|hours?|days?|weeks?|months?|years?)\b", re.I)),
    ("comparison", re.compile(r"\bcompared\s+(?:with|to)\s+[^,;.]+", re.I)),
]
CONTEXT_PREFIX_RE = re.compile(
    r"^(in|among|for|at|after|under|with|during|across)\s+([^,]{2,60}),\s*(.+)$", re.I)


# --------------------------------------------------------------------------- #
# input discovery / extraction (standard library only)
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
    candidates = []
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
    out = []
    for key in ("text", "content", "paper_text", "document_text", "full_text",
                "source_text", "abstract"):
        value = case.get(key)
        if isinstance(value, str) and len(value.strip()) >= 40:
            out.append((f"inline:{key}", value))
    return out


def pdf_pages(path: Path):
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        pages = [(i + 1, p.get_text("text")) for i, p in enumerate(doc)]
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


def clean_line(line: str) -> str:
    line = unicodedata.normalize("NFKC", line)
    line = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", line)
    return re.sub(r"[ \t]+", " ", line).strip()


def split_blocks(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for block in re.split(r"\n\s*\n", text):
        lines = [clean_line(l) for l in block.split("\n") if l.strip()]
        if not lines:
            continue
        buf = []
        for line in lines:
            heading = (len(line) <= 120 and
                       (HEADING_NUM_RE.match(line) or
                        (line.rstrip(":").strip().lower() in KNOWN_HEADINGS and len(line) < 80)))
            if CAPTION_RE.match(line) or heading:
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
    if s.lower() in KNOWN_HEADINGS:
        return True
    if HEADING_NUM_RE.match(s) and len(s) <= 120 and not s.endswith("."):
        return True
    return len(s) <= 70 and s.isupper() and len(s.split()) <= 8


def build_paragraphs(pages, file_index: int, multi: bool) -> list[dict]:
    out, section, section_id, counter = [], "", "S00", 0
    for page_no, page_text in pages:
        idx = 0
        for block in split_blocks(page_text):
            idx += 1
            if is_heading(block):
                section = block.strip().rstrip(":")
                counter += 1
                section_id = f"S{counter:02d}"
                kind = "heading"
            elif CAPTION_RE.match(block):
                kind = "caption"
            else:
                kind = "paragraph"
            pid = f"F{file_index}-P{page_no:03d}-{idx:02d}" if multi else f"P{page_no:03d}-{idx:02d}"
            out.append({"pid": pid, "page": page_no, "section": section,
                        "section_id": section_id, "type": kind,
                        "text": block, "chars": len(block)})
    return out


def protect_abbrev(text: str) -> str:
    for i, abbr in enumerate(ABBREV):
        text = text.replace(abbr, abbr.replace(".", f"\x00{i}\x00"))
    return text


def restore_abbrev(text: str) -> str:
    return re.sub(r"\x00(\d+)\x00", ".", text)


def split_sentences(text: str) -> list[str]:
    parts = SENT_SPLIT.split(protect_abbrev(text))
    out = []
    for part in parts:
        sentence = restore_abbrev(part).strip().strip("\u3002\uff01\uff1f\uff1b")
        if sentence:
            out.append(sentence)
    return out


# --------------------------------------------------------------------------- #
# assertion decomposition
# --------------------------------------------------------------------------- #
def cjk_len(text: str) -> int:
    return len([c for c in text if "\u4e00" <= c <= "\u9fff"])


def relation_for(text: str):
    for name, pattern, _ in RELATIONS:
        match = REL_RE[name].search(text)
        if match:
            return name, match
    return None, None


def clause_connectors(clause: str) -> list[str]:
    parts = re.split(
        r"\s*;\s*|,?\s+(?:whereas|while|but|however)\s+|,?\s+and\s+"
        r"|,?\s+because\s+|,?\s+which\s+|,?\s+that\s+"
        r"|\uff0c?\s*(?:\u800c|\u4f46\u662f|\u4f46|\u7136\u800c|\u56e0\u6b64|\u56e0\u4e3a)\s*",
        clause, flags=re.I)
    return [p.strip(" ,;") for p in parts if p and p.strip(" ,;")]


REPORT_PREFIX_RE = re.compile(
    r"^(?:(?:the\s+)?(?:results?|data|findings?|analysis|analyses|experiments?|studies)\s+"
    r"(?:show|shows|showed|indicate|indicates|indicated|suggest|suggests|suggested|"
    r"demonstrate|demonstrates|demonstrated|reveal|reveals|revealed|found|find)\s+"
    r"(?:that\s+)?"
    r"|(?:结果|研究|数据|分析)\s*(?:显示|表明|发现|提示)\s*[,:\uff1a]?\s*)", re.I)


def strip_report_prefix(clause: str) -> str:
    return REPORT_PREFIX_RE.sub("", clause, count=1).strip()


def is_usable_clause(part: str) -> bool:
    name, _ = relation_for(part)
    if not name:
        return False
    if name != "related_to":
        return True
    # keep explicit null results, drop weak "has/with" fragments
    return bool(NEG_RE.search(part) or REL_RE["no_effect"].search(part))


def split_clauses(sentence: str) -> list[str]:
    out = []
    for part in clause_connectors(sentence):
        if is_usable_clause(part):
            out.append(part)
    if not out:
        return [sentence.strip()]
    return out


def clean_phrase(text: str) -> str:
    text = text.strip().strip(" ,;:.\u3002\uff01\uff1f\uff1b\u3001\uff0c")
    text = re.sub(r"^(and|but|that|however|therefore|thus|moreover|furthermore)\s+", "",
                  text, flags=re.I)
    text = re.sub(r"^(?:\u7ed3\u679c|\u7814\u7a76|\u6570\u636e|\u5206\u6790)\s*(?:\u663e\u793a|\u8868\u660e|\u53d1\u73b0|\u63d0\u793a)?\s*[,:\uff1a]\s*", "", text)
    text = re.sub(r"^[\u4e86\u7740\u8fc7]\s*", "", text)
    return text.strip()


def extract_qualifiers(sentence: str, clause: str) -> list[dict]:
    found, seen = [], set()
    for kind, pattern in QUALIFIERS:
        for match in pattern.finditer(clause):
            key = (kind, match.group(0).lower())
            if key in seen:
                continue
            seen.add(key)
            found.append({"type": kind, "text": match.group(0).strip(),
                          "present_in_assertion": match.group(0).lower() in clause.lower()})
    prefix = CONTEXT_PREFIX_RE.match(clause)
    if prefix and relation_for(prefix.group(3))[0]:
        context = f"{prefix.group(1)} {prefix.group(2)}"
        covered = any(q["text"].lower() == context.lower() for q in found)
        if not covered:
            found.append({"type": "context", "text": context,
                          "present_in_assertion": True})
    hedge = HEDGE_RE.search(sentence)
    if hedge and not HEDGE_RE.search(clause):
        found.append({"type": "epistemic", "text": hedge.group(0),
                      "present_in_assertion": False,
                      "note": "hedge carried over from the source sentence"})
    return found


def split_subject_object(clause: str, match: re.Match) -> tuple[str, str]:
    subject = clean_phrase(clause[:match.start()])
    obj = clean_phrase(clause[match.end():])
    # "gene Z may be a target" -> subject "gene Z", modal belongs to the qualifier layer
    subject = re.sub(r"\s+(may|might|could|would|can|should|will)$", "", subject, flags=re.I)
    if not subject and match.start() > 0:
        subject = clean_phrase(clause[:match.start()])
    return subject, obj


def make_assertion(aid: str, clause: str, sentence: str, para: dict,
                   cstart: int, cend: int, sstart: int = 0) -> dict:
    name, match = relation_for(clause)
    if name is None:
        name = "related_to"
        subject, obj = "", ""
    else:
        subject, obj = split_subject_object(clause, match)

    prefix = CONTEXT_PREFIX_RE.match(clause)
    if prefix and relation_for(prefix.group(3))[0]:
        inner = prefix.group(3)
        inner_name, inner_match = relation_for(inner)
        if inner_name and inner_match:
            name = inner_name
            subject, obj = split_subject_object(inner, inner_match)

    if name == "no_effect":
        obj = re.sub(r"^(?:was|were|is|are)\s+(?:seen|observed|found|detected|reported)\s*",
                     "", obj, flags=re.I)
        if not subject and match is not None:
            subject = clean_phrase(re.sub(r"^(?:no|without|未见|无)\s*", "",
                                          match.group(0), flags=re.I))
        if obj in ("", "not_identified"):
            obj = "no effect"
    if subject.lower() in ("we", "our", "our study", "the study", "本研究", "本文"):
        subject = "this study"

    qualifiers = extract_qualifiers(sentence, clause)
    polarity = "negative" if NEG_RE.search(clause) else "positive"

    long_enough = (len(clause) >= 20 or len(clause.split()) >= 5 or
                   cjk_len(clause) >= 6)
    quote = clause if long_enough else sentence
    evidence_start = cstart if quote == clause else sstart
    evidence_end = cend if quote == clause else sstart + len(sentence)

    return {
        "assertion_id": aid,
        "text": clause,
        "sentence": sentence,
        "subject": subject or "not_identified",
        "predicate": name,
        "object": obj or "not_identified",
        "polarity": polarity,
        "qualifiers": qualifiers,
        "evidence": {
            "quote": quote,
            "page": para["page"],
            "paragraph_id": para["pid"],
            "section": para["section"] or "unlabelled",
            "section_id": para["section_id"],
            "char_start": evidence_start,
            "char_end": evidence_end,
            "anchor": f"p.{para['page']}/{para['pid']}",
            "evidence_type": "direct" if name != "related_to" and obj else "inferred",
        },
    }


def check_assertion(item: dict, para_text: str) -> list[dict]:
    issues = []
    ev = item["evidence"]
    quote_found = ev["quote"] in para_text
    if not quote_found:
        issues.append({"kind": "evidence_span_not_found", "severity": "error",
                       "detail": "evidence quote is not a substring of the anchored paragraph"})
    elif para_text[ev["char_start"]:ev["char_end"]] != ev["quote"]:
        issues.append({"kind": "char_span_mismatch", "severity": "warning",
                       "detail": "char_start/char_end do not land exactly on the quote"})

    if item["subject"] == "not_identified":
        issues.append({"kind": "missing_subject", "severity": "warning",
                       "detail": "subject could not be isolated; split this assertion manually"})
    if item["object"] == "not_identified":
        issues.append({"kind": "missing_object", "severity": "warning",
                       "detail": "object could not be isolated"})
    if item["predicate"] == "related_to":
        issues.append({"kind": "relation_default", "severity": "warning",
                       "detail": "no controlled relation matched; relation is a placeholder"})

    src_numbers = set(NUMBER_RE.findall(item["text"]))
    ev_numbers = set(NUMBER_RE.findall(ev["quote"]))
    lost = sorted(src_numbers - ev_numbers)
    if lost:
        issues.append({"kind": "number_outside_evidence", "severity": "warning",
                       "detail": f"numbers in sentence but not in evidence span: {lost[:5]}"})

    if HEDGE_RE.search(item["sentence"]) and not HEDGE_RE.search(item["text"]):
        if not any(q["type"] == "epistemic" for q in item["qualifiers"]):
            issues.append({"kind": "hedge_dropped", "severity": "warning",
                           "detail": "source hedging is absent from the assertion"})

    if UNIVERSAL_RE.search(item["text"]) and not UNIVERSAL_RE.search(item["sentence"]):
        issues.append({"kind": "overbroad_quantifier", "severity": "warning",
                       "detail": "universal quantifier not present in the source sentence"})

    if item["polarity"] == "negative" and not NEG_RE.search(item["text"]):
        issues.append({"kind": "polarity_may_be_lost", "severity": "warning",
                       "detail": "negation detected but the assertion text does not carry it"})
    return issues


def build_nanopubs(paragraphs: list[dict]) -> tuple[list[dict], list[dict]]:
    nanopubs, issues_all = [], []
    seen = set()
    duplicate_count = 0
    counter = 0
    for para in paragraphs:
        if para["type"] in ("heading", "caption") or para["chars"] < 30:
            continue
        for sentence in split_sentences(para["text"]):
            if len(sentence) < 18 and cjk_len(sentence) < 6:
                continue
            sent_start = para["text"].find(sentence)
            if sent_start < 0:
                sent_start = 0
            for clause in split_clauses(sentence):
                clause = strip_report_prefix(clause)
                if len(clause) < 15 and cjk_len(clause) < 6:
                    continue
                if len(clause.split()) < 4 and cjk_len(clause) < 6:
                    continue
                name, _ = relation_for(clause)
                if not name:
                    continue
                cstart = para["text"].find(clause, sent_start)
                if cstart < 0:
                    cstart = sent_start
                cend = cstart + len(clause)
                item = make_assertion(f"A{counter + 1:03d}", clause, sentence,
                                      para, cstart, cend, sent_start)
                key = (item["subject"].lower(), item["predicate"], item["object"].lower())
                if key in seen:
                    duplicate_count += 1
                    continue
                seen.add(key)
                issues = check_assertion(item, para["text"])
                item["checks"] = {
                    "evidence_span_found": all(i["kind"] != "evidence_span_not_found" for i in issues),
                    "issues": issues,
                    "error_count": sum(1 for i in issues if i["severity"] == "error"),
                    "warning_count": sum(1 for i in issues if i["severity"] == "warning"),
                }
                confidence = 0.45
                basis = ["verb mapped to controlled relation vocabulary"]
                if item["subject"] != "not_identified" and item["object"] != "not_identified":
                    confidence += 0.2
                    basis.append("subject and object isolated from clause")
                if item["predicate"] != "related_to":
                    confidence += 0.1
                if item["checks"]["evidence_span_found"]:
                    confidence += 0.1
                    basis.append("evidence quote verified in source paragraph")
                if item["qualifiers"]:
                    confidence += 0.05
                    basis.append("scope qualifiers retained")
                confidence -= 0.1 * item["checks"]["error_count"]
                confidence -= 0.02 * item["checks"]["warning_count"]
                item["confidence"] = round(max(0.1, min(0.9, confidence)), 2)
                item["confidence_basis"] = basis
                item["review_status"] = ("needs_human_review"
                                         if item["checks"]["error_count"] or
                                         item["predicate"] == "related_to"
                                         else "machine_checked")
                nanopubs.append(item)
                issues_all += [dict(issue, assertion_id=item["assertion_id"]) for issue in issues]
                counter += 1
                if counter >= MAX_ASSERTIONS:
                    return nanopubs, issues_all, duplicate_count
    return nanopubs, issues_all, duplicate_count


def build_nanopub_record(item: dict, paper: dict, source_files: list[dict]) -> dict:
    return {
        "id": f"np:{item['assertion_id']}",
        "pubinfo": {"version": "0.1", "creator": "nanopub-rule-extractor",
                    "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        "assertion": {
            "text": item["text"],
            "subject": item["subject"],
            "predicate": item["predicate"],
            "object": item["object"],
            "polarity": item["polarity"],
            "qualifiers": item["qualifiers"],
        },
        "provenance": {
            "source_file": item["evidence"].get("source_file", ""),
            "page": item["evidence"]["page"],
            "paragraph_id": item["evidence"]["paragraph_id"],
            "section": item["evidence"]["section"],
            "anchor": item["evidence"]["anchor"],
            "quote": item["evidence"]["quote"],
            "char_start": item["evidence"]["char_start"],
            "char_end": item["evidence"]["char_end"],
            "evidence_type": item["evidence"]["evidence_type"],
            "method": "sentence-split + clause-split + relation-map v0.1",
            "paper": paper,
            "file_hashes": source_files,
        },
        "publication": {
            "paper_title": paper.get("title", "not_reported"),
            "doi": paper.get("doi", "not_reported"),
            "year": paper.get("year", "not_reported"),
            "authors": paper.get("authors", "not_reported"),
        },
    }


def trig_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def build_trig(records: list[dict]) -> str:
    lines = [
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "# Non-normative preview. Relation tokens are local, not ontology IRIs.",
        "",
    ]
    for rec in records[:50]:
        base = f"https://example.org/nanopub/{rec['id'].replace(':', '-')}"
        a = rec["assertion"]
        p = rec["provenance"]
        lines += [
            f"<{base}> np:hasAssertion <{base}#assertion> .",
            f"<{base}#assertion> {{",
            "  _:a a np:Assertion ;",
            f'     rdfs:label "{trig_escape(a["text"])}" ;',
            f'     np:subject "{trig_escape(a["subject"])}" ;',
            f'     np:relation "{trig_escape(a["predicate"])}" ;',
            f'     np:object "{trig_escape(a["object"])}" ;',
            f'     np:polarity "{trig_escape(a["polarity"])}" .',
            "}",
            f"<{base}#provenance> {{",
            f'  <{base}#assertion> np:sourcePage "{p["page"]}"^^xsd:integer ;',
            f'     np:paragraphId "{trig_escape(p["paragraph_id"])}" ;',
            f'     np:quote "{trig_escape(p["quote"])}" .',
            "}",
            "",
        ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# metadata / contract
# --------------------------------------------------------------------------- #
def derive_metadata(case: dict, paragraphs: list[dict], pages) -> dict:
    meta = case.get("metadata") if isinstance(case.get("metadata"), dict) else {}
    meta = dict(meta)
    for key in ("title", "doi", "year", "authors", "journal"):
        value = case.get(key)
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


def contract_fields(case: dict) -> list[str]:
    contract = (case.get("output_contract") or case.get("output")
                or case.get("expected_output") or case.get("result_contract") or {})
    if isinstance(contract, dict):
        return [str(k) for k in contract]
    if isinstance(contract, list):
        return [str(i) for i in contract]
    return []


ALIASES = {
    "nanopublications": ["nanopubs", "nanopub", "nanopublication", "records",
                         "nanopub_records"],
    "assertions": ["claims", "statements", "assertion_list", "triples", "facts"],
    "evidence": ["evidence_links", "evidences", "support", "evidence_records"],
    "quality_report": ["quality", "checks", "qc", "validation", "audit"],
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
                "nanopublications": len(result.get("nanopublications", []) or []),
                "assertions": len(result.get("assertions", []) or []),
                "errors": (result.get("quality_report") or {}).get("error_count", 0),
            },
        }
        notes.append({"field": field, "mapping": "generic", "reason": "unknown_contract_field"})
    return notes


# --------------------------------------------------------------------------- #
# main pipeline
# --------------------------------------------------------------------------- #
def run(case_path: Path, out_path: Path, work: Path) -> dict:
    case = load_case(case_path)
    case_id = case.get("case_id") or case.get("caseId") or case.get("id") or "unknown-case"
    work.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    files = find_input_files(case, case_path)
    inline = inline_texts(case)
    all_pages, sources, backends, files_meta, empty_pages, errors = [], [], [], [], [], []
    multi = len(files) + len(inline) > 1

    for idx, path in enumerate(files, 1):
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                pages, backend = pdf_pages(path)
            elif suffix == ".docx":
                pages, backend = [(1, docx_text(path))], "docx-zip"
            else:
                pages, backend = [(1, path.read_text(encoding="utf-8", errors="replace"))], "text"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{path.name}: {exc}")
            continue
        backends.append(backend)
        files_meta.append({"path": str(path),
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                           "bytes": path.stat().st_size, "backend": backend,
                           "pages": len(pages)})
        empty_pages += [{"page": p, "file": path.name} for p, t in pages if len(t.strip()) < 40]
        all_pages += list(pages)
        sources.append({"kind": "file", "file": str(path), "pages": len(pages),
                        "backend": backend, "sha256": files_meta[-1]["sha256"]})

    for label, text in inline:
        all_pages.append((1, text))
        backends.append("inline-text")
        sources.append({"kind": "inline", "label": label, "pages": 1})

    if not all_pages:
        result = {
            "case_id": case_id, "status": "unable", "reason": "no_readable_input",
            "message": "No readable PDF/TXT/MD/DOCX and no inline text in case.json.",
            "errors": errors, "sources": sources,
            "nanopublications": [], "assertions": [],
            "quality_report": {"assertions_total": 0, "error_count": 0, "warning_count": 0,
                               "issues": []},
            "controlled_vocabulary": VOCAB,
            "uncertainty": [{"kind": "input", "detail": "no readable material"}],
            "changes": [], "contract_notes": [],
        }
        result["contract_notes"] = complete_contract(result, contract_fields(case))
        write_result(out_path, result)
        return result

    paragraphs = build_paragraphs(all_pages, 1, multi)
    nanopubs, issues, duplicates = build_nanopubs(paragraphs)
    for item in nanopubs:
        item["evidence"]["source_file"] = (files_meta[0]["path"]
                                           if files_meta else "inline")
    meta = derive_metadata(case, paragraphs, all_pages)
    source_files = [{"path": m["path"], "sha256": m["sha256"]} for m in files_meta]

    records = [build_nanopub_record(item, meta, source_files) for item in nanopubs]
    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")
    needs_review = sum(1 for n in nanopubs if n["review_status"] == "needs_human_review")

    uncertainty = []
    if not nanopubs:
        uncertainty.append({"kind": "no_assertions", "count": 0,
                            "detail": "no claim-like clause was extracted",
                            "action": "read the text manually; do not invent assertions"})
    if needs_review:
        uncertainty.append({"kind": "needs_human_review", "count": needs_review,
                            "detail": "assertions with placeholder relation or check errors",
                            "action": "read the anchored quote and confirm the claim"})
    if empty_pages:
        uncertainty.append({"kind": "empty_pages", "count": len(empty_pages),
                            "detail": "pages with <40 characters need OCR",
                            "action": "OCR then re-run"})
    if errors:
        uncertainty.append({"kind": "input_errors", "count": len(errors),
                            "detail": "; ".join(errors[:4]),
                            "action": "inspect the listed files"})
    if duplicates:
        uncertainty.append({"kind": "duplicates_removed", "count": duplicates,
                            "detail": "identical subject/predicate/object triples were merged",
                            "action": "none; count is reported for transparency"})

    status = "success"
    reason = None
    if not nanopubs:
        status, reason = "partial", "no_assertions_extracted"
    elif error_count:
        status, reason = "partial", "evidence_check_failed"

    result = {
        "case_id": case_id,
        "status": status,
        "schema_version": SCHEMA_VERSION,
        "paper": meta,
        "nanopublications": records,
        "assertions": nanopubs,
        "assertion_count": len(nanopubs),
        "evidence": [dict(n["evidence"], assertion_id=n["assertion_id"],
                          subject=n["subject"], predicate=n["predicate"],
                          object=n["object"]) for n in nanopubs],
        "controlled_vocabulary": VOCAB,
        "quality_report": {
            "assertions_total": len(nanopubs),
            "assertions_with_evidence": sum(
                1 for n in nanopubs if n["checks"]["evidence_span_found"]),
            "needs_human_review": needs_review,
            "error_count": error_count,
            "warning_count": warning_count,
            "duplicates_removed": duplicates,
            "issues": issues,
        },
        "sources": sources,
        "extraction": {"backends": sorted(set(backends)), "files": files_meta,
                       "pages": len(all_pages), "paragraphs": len(paragraphs),
                       "chars": sum(p["chars"] for p in paragraphs),
                       "empty_pages": empty_pages, "errors": errors},
        "trig_preview": build_trig(records),
        "uncertainty": uncertainty,
        "changes": [{"action": "generated",
                     "detail": "atomic assertions + evidence + provenance built by rule pass",
                     "review": "confirm each assertion against its quote before publication"}],
        "contract_notes": [],
    }
    result["contract_notes"] = complete_contract(result, contract_fields(case))
    if not result["contract_notes"]:
        result["contract_notes"] = [{"field": "(none)", "mapping": "none",
                                     "reason": "case.json declared no output_contract; generic schema emitted"}]
    result["reason"] = reason
    write_result(out_path, result)
    with (work / "assertions.jsonl").open("w", encoding="utf-8") as fh:
        for item in nanopubs:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    (work / "nanopubs.trig").write_text(result["trig_preview"], encoding="utf-8")
    return result


def write_result(out_path: Path, result: dict) -> None:
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")


def write_failure(case_path: Path, out_path: Path, message: str) -> dict:
    case_id = "unknown-case"
    fields: list[str] = []
    try:
        case = load_case(case_path)
        case_id = case.get("case_id") or case.get("caseId") or case.get("id") or case_id
        fields = contract_fields(case)
    except Exception:
        pass
    result = {
        "case_id": case_id, "status": "unable", "reason": "runtime_error",
        "message": message, "sources": [],
        "nanopublications": [], "assertions": [], "evidence": [],
        "controlled_vocabulary": VOCAB,
        "quality_report": {"assertions_total": 0, "error_count": 0,
                           "warning_count": 0, "issues": []},
        "uncertainty": [{"kind": "runtime", "detail": message}],
        "changes": [], "contract_notes": [],
    }
    result["contract_notes"] = complete_contract(result, fields)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_result(out_path, result)
    return result


# --------------------------------------------------------------------------- #
# self-test
# --------------------------------------------------------------------------- #
SAMPLE = """Title: A Toy Study of Gene Z

Abstract
Gene Z is common in adults. We found that treatment A decreased blood pressure by 8 mmHg (p < 0.05), whereas treatment B had no effect.

Results
In mice, gene Z promotes inflammation. This suggests that gene Z may be a target.
"""


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case = {
            "case_id": "self-test-09",
            "text": SAMPLE,
            "output_contract": {
                "nanopublications": "records",
                "assertions": "flat list",
                "evidence": "bound quotes",
                "quality": "checks",
                "custom_export": "unknown",
            },
        }
        (root / "case.json").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
        out = root / "out" / "result.json"
        result = run(root / "case.json", out, root / "work")

        assert result["case_id"] == "self-test-09"
        assert result["status"] in ("success", "partial"), result["status"]
        assert len(result["assertions"]) >= 4, result["assertion_count"]
        assert result["nanopublications"], "no nanopub records"
        assert result["quality_report"]["assertions_with_evidence"] == len(result["assertions"])
        assert "np:Assertion" in result["trig_preview"]
        for item in result["assertions"]:
            assert item["evidence"]["quote"], item
            assert item["evidence"]["anchor"].startswith("p."), item
            assert item["checks"]["evidence_span_found"], item
            assert not any(i["kind"] == "char_span_mismatch" for i in item["checks"]["issues"]), item
            assert item["predicate"] in result["controlled_vocabulary"], item["predicate"]
        # negation and relation mapping should be visible
        assert any(i["polarity"] == "negative" for i in result["assertions"]), "no negative claim"
        assert any(i["predicate"] in ("decreases", "increases") for i in result["assertions"])
        # hedge is preserved as a qualifier rather than silently dropped
        assert any(HEDGE_RE.search(i["text"]) or
                   any(q["type"] == "epistemic" for q in i["qualifiers"])
                   for i in result["assertions"]), "hedge not retained"
        # every contract field present, unknown one is generic
        for field in case["output_contract"]:
            assert result.get(field) is not None, field
        assert result["custom_export"]["status"] == "best_effort"

        bad = root / "bad.json"
        bad.write_text(json.dumps({"case_id": "no-input"}), encoding="utf-8")
        result2 = run(bad, root / "out2.json", root / "work2")
        assert result2["status"] == "unable", result2
        assert result2["case_id"] == "no-input"

    print(json.dumps({"self_test": "PASS", "skill": "nanopub-assertions",
                      "schema_version": SCHEMA_VERSION}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Decompose paper claims into atomic nanopublications with evidence.")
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

    print(json.dumps({
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "assertions": len(result.get("assertions", [])),
        "needs_human_review": result.get("quality_report", {}).get("needs_human_review"),
        "output": str(out_path),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
