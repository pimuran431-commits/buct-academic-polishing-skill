#!/usr/bin/env python3
"""Evidence-bound literature knowledge graph builder.

Reads /input/case.json, loads every paper material it can locate (inline JSON,
primary/secondary material files, corpus manifest, JATS/HTML/plain text),
extracts entities and relations with exact quote locators, aligns aliases
conservatively (no forced cross-paper merges), executes at least three graph
queries and writes /app/output/result.json.

Standard library only. No network.

Usage:
  python3 kg_build.py --case /input/case.json --out /app/output
  python3 kg_build.py --self-test
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

TEXT_KEYS = ("text", "content", "body", "paragraph", "passage", "sentence", "abstract")
PID_KEYS = ("paragraph_id", "paragraphId", "pid", "para_id", "passage_id", "id")
SEC_KEYS = ("section", "section_title", "heading", "section_path")
PAGE_KEYS = ("page", "page_number", "page_no")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def short(text: str, limit: int = 320) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def first_str(obj: dict, keys) -> str | None:
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def walk_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from walk_dicts(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from walk_dicts(value)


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
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h[1-6]>", "\n\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", text)


# ---------------------------------------------------------------------------
# lexicons (bilingual, deliberately small and conservative)
# ---------------------------------------------------------------------------

METHODS = [
    "PCR", "qPCR", "RT-PCR", "Western blot", "ELISA", "RNA-seq", "scRNA-seq",
    "mass spectrometry", "X-ray diffraction", "XRD", "SEM", "TEM", "NMR", "MRI",
    "CT", "deep learning", "machine learning", "neural network", "random forest",
    "support vector machine", "SVM", "BERT", "transformer", "CRISPR",
    "immunofluorescence", "chromatography", "electrophoresis", "simulation",
    "molecular dynamics", "finite element", "regression", "clustering",
    "attention", "fine-tuning", "transfer learning", "gradient boosting",
    "卷积神经网络", "随机森林", "支持向量机", "质谱", "磁共振",
]
MATERIALS = [
    "graphene", "carbon nanotube", "nanoparticle", "liposome", "hydrogel",
    "polymer", "alloy", "catalyst", "antibody", "protein", "mRNA", "DNA", "RNA",
    "serum", "plasma", "tissue", "cell line", "mouse", "mice", "rat", "patient cohort",
    "soil", "water sample", "electrode", "membrane", "MOF", "perovskite",
    "silicon", "gold", "silver", "titanium dioxide", "TiO2", "石墨烯", "纳米颗粒",
    "水凝胶", "钙钛矿", "催化剂",
]
TASKS = [
    "classification", "segmentation", "detection", "prediction", "translation",
    "summarization", "retrieval", "question answering", "regression", "clustering",
    "forecasting", "diagnosis", "annotation", "alignment", "分类", "分割", "检测",
    "预测", "翻译", "问答",
]
METRICS = [
    "accuracy", "precision", "recall", "F1-score", "F1", "AUC", "ROC-AUC", "RMSE",
    "MAE", "MSE", "BLEU", "ROUGE", "IoU", "sensitivity", "specificity",
    "correlation", "R2", "R²", "p-value", "odds ratio", "hazard ratio",
    "准确率", "召回率", "精确率",
]

GENERIC_TERMS = {norm(t) for t in METHODS + MATERIALS + TASKS + METRICS}

PAPER_KEYS = ("source_id", "paper_id", "doc_id", "doi", "title")


def lexicon_pattern(terms: list[str]) -> re.Pattern:
    ordered = sorted(terms, key=len, reverse=True)
    return re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(t) for t in ordered) + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )


PATTERNS = {
    "method": lexicon_pattern(METHODS),
    "material": lexicon_pattern(MATERIALS),
    "task": lexicon_pattern(TASKS),
    "metric": lexicon_pattern(METRICS),
}
NOUN_PHRASE = re.compile(
    r"\b[A-Za-z][A-Za-z0-9\-]*(?:\s+[A-Za-z][A-Za-z0-9\-]*){0,2}\s+"
    r"(?:network|model|algorithm|method|framework|assay|classifier|transformer|pipeline)\b",
    re.IGNORECASE,
)
DETERMINER = re.compile(r"^(?:the|a|an|this|that|these|those|its|their|our)\s+", re.IGNORECASE)
NEGATION = re.compile(r"\b(?:not|no|never|none|didn't|doesn't|don't|did not|does not|do not|failed to|fail to)\b", re.I)
VALID_TAIL = {
    "uses": {"method", "material", "task"},
    "outperforms": {"method", "material", "task"},
    "compared_with": {"method", "material", "task", "metric"},
    "supports": {"method", "material", "task", "conclusion"},
    "contradicts": {"method", "material", "task", "conclusion"},
    "evaluated_on": {"material", "task", "method"},
    "reports_metric": {"metric"},
}
CHEM_FORMULA = re.compile(
    r"\b(?:[A-Z][a-z]?\d{0,2}){2,6}\b"
)
ELEMENTS = set(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni "
    "Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe "
    "Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au "
    "Hg Tl Pb Bi Po At Rn".split()
)
ACRONYM_DEF = re.compile(r"\b([A-Z][A-Za-z0-9\-]*(?:\s+[A-Z][A-Za-z0-9\-]*){0,4})\s*\(([A-Z][A-Z0-9\-]{1,10})\)")
ACRONYM_DEF_REV = re.compile(r"\b([A-Z][A-Z0-9\-]{1,10})\s*\(([A-Z][A-Za-z0-9\-]*(?:\s+[A-Z][A-Za-z0-9\-]*){1,4})\)")
RESEARCHER = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\s+et al\.")

RELATION_CUES = [
    ("contradicts", re.compile(r"\b(?:contradict(?:s|ed|ing)?|inconsistent with|conflict(?:s|ed)? with|contrary to|fails? to (?:support|reproduce)|矛盾|不一致)\b", re.I)),
    ("outperforms", re.compile(r"\b(?:outperform(?:s|ed|ing)?|surpass(?:es|ed)?|better than|superior to|improv(?:e|es|ed|ing)|优于|提高|超越)\b", re.I)),
    ("compared_with", re.compile(r"\b(?:compared (?:with|to)|versus|vs\.?|relative to|相比|对照)\b", re.I)),
    ("supports", re.compile(r"\b(?:support(?:s|ed|ing)?|consistent with|in line with|corroborat(?:e|es|ed)|支持|与.{0,12}一致)\b", re.I)),
    ("evaluated_on", re.compile(r"\b(?:evaluated on|tested on|trained on|benchmarked on|评估于|测试于)\b", re.I)),
    ("uses", re.compile(r"\b(?:us(?:e|es|ed|ing)|employ(?:s|ed|ing)?|adopt(?:s|ed)?|based on|rely(?:ing)? on|采用|使用|基于)\b", re.I)),
    ("reports_metric", re.compile(r"\b(?:achiev(?:e|es|ed|ing)|reach(?:es|ed)?|report(?:s|ed)?|obtain(?:s|ed)?|达到|取得)\b", re.I)),
]

CONCLUSION_CUE = re.compile(
    r"\b(?:we|this study|these results?|our results?)\s+"
    r"(?:show|shows|showed|find|finds|found|demonstrate|demonstrates|demonstrated|"
    r"conclude|concludes|concluded|indicate|indicates|suggest|suggests)\b",
    re.I,
)
CONDITION = re.compile(
    r"\b(?:under|at|on|in the presence of|with)\s+([A-Za-z0-9°%.,\-+/ ]{2,50})", re.I
)
VALUE = re.compile(r"(?<![A-Za-z0-9.\-])(\d+(?:\.\d+)?)\s*(%|percent)?")


# ---------------------------------------------------------------------------
# input discovery
# ---------------------------------------------------------------------------

def load_case(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


SYSTEM_FILES = {"case.json", "task.md", "readme.md"}


def find_material_files(case: dict, case_path: Path) -> list[Path]:
    candidates: list[str] = []
    for key in ("materials", "material", "input_files", "inputs", "files",
                "documents", "papers", "sources", "source", "pdf", "paper"):
        value = case.get(key)
        if isinstance(value, str):
            candidates.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    candidates.append(item)
                elif isinstance(item, dict):
                    for k in ("path", "file", "source", "src", "material_path"):
                        if isinstance(item.get(k), str):
                            candidates.append(item[k])
    for text in walk_strings(case):
        if re.search(r"\.(json|md|markdown|txt|xml|html|htm)$", text, re.I):
            candidates.append(text)

    bases = [case_path.parent, Path("/input"), Path.cwd()]
    resolved: list[Path] = []
    seen = {str(case_path.resolve())}
    for candidate in candidates:
        raw = Path(candidate)
        options = [raw] if raw.is_absolute() else [base / raw for base in bases]
        for option in options:
            if option.is_file() and option.name.lower() not in SYSTEM_FILES:
                key = str(option.resolve())
                if key not in seen:
                    seen.add(key)
                    resolved.append(option)
                break
    # sibling files in the input directory (manifest, material, papers)
    for base in (case_path.parent, Path("/input")):
        if not base.is_dir():
            continue
        for option in sorted(base.glob("*")):
            if option.suffix.lower() not in {".json", ".md", ".txt", ".xml", ".html", ".htm"}:
                continue
            if option.name.lower() in SYSTEM_FILES:
                continue
            key = str(option.resolve())
            if key not in seen:
                seen.add(key)
                resolved.append(option)
    return resolved


def load_manifest(case: dict, files: list[Path]) -> dict:
    """Collect DOI / authors / license / hash records keyed by normalized name."""
    records: dict[str, dict] = {}

    def absorb(obj, origin: str):
        for item in walk_dicts(obj):
            doi = item.get("doi") or item.get("DOI")
            if not isinstance(doi, str) or not doi.strip():
                continue
            rec = {
                "doi": doi.strip(),
                "title": item.get("title") if isinstance(item.get("title"), str) else None,
                "authors": item.get("authors") if isinstance(item.get("authors"), (list, str)) else None,
                "license": item.get("license") if isinstance(item.get("license"), str) else None,
                "sha256": item.get("sha256") or item.get("hash"),
                "origin": origin,
            }
            keys = [norm(doi)]
            for k in ("source_id", "paper_id", "id", "file", "path", "name"):
                if isinstance(item.get(k), str):
                    keys.append(norm(item[k]))
            for key in keys:
                records.setdefault(key, rec)

    absorb(case, "case.json")
    for path in files:
        if path.suffix.lower() == ".json" and "manifest" in path.name.lower():
            try:
                absorb(load_case(path), path.name)
            except Exception:
                continue
    return records


def match_manifest(records: dict, path: Path, doi: str | None) -> dict | None:
    for key in (norm(doi) if doi else None, norm(path.name), norm(path.stem)):
        if key and key in records:
            return records[key]
    for key, rec in records.items():
        if key and (key in norm(path.name) or norm(path.stem) in key):
            return rec
    return None


# ---------------------------------------------------------------------------
# paper loading
# ---------------------------------------------------------------------------

def paragraphs_from_text(text: str) -> list[dict]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"<p[\s>]", text, re.I):
        out = []
        for match in re.finditer(r"(?is)<p[^>]*?(?:id=[\"']([^\"']+)[\"'])?[^>]*>(.*?)</p>", text):
            body = strip_markup(match.group(2))
            if len(body.strip()) >= 20:
                out.append({"pid": match.group(1) or None, "text": body.strip()})
        if out:
            return out
    if re.search(r"<(html|body|div|h[1-6])[\s>]", text, re.I):
        text = strip_markup(text)
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        block = re.sub(r"\s+", " ", block).strip()
        if len(block) >= 20 and not block.startswith("#"):
            out.append({"pid": None, "text": block})
    return out


def paragraphs_from_obj(obj) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for item in walk_dicts(obj):
        text = first_str(item, TEXT_KEYS)
        if not text or len(text) < 20:
            continue
        key = sha(text)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "pid": first_str(item, PID_KEYS),
            "section": first_str(item, SEC_KEYS),
            "page": item.get("page") if isinstance(item.get("page"), int) else None,
            "text": re.sub(r"\s+", " ", text).strip(),
        })
    return out


def inline_papers(case: dict) -> list[dict]:
    papers = []
    for key in ("materials", "papers", "corpus", "documents"):
        value = case.get(key)
        if not isinstance(value, list):
            continue
        for item in value:
            if not isinstance(item, dict):
                continue
            paras = paragraphs_from_obj(item)
            if len(paras) < 1:
                continue
            papers.append({
                "source_id": item.get("source_id") or item.get("paper_id") or item.get("doi"),
                "doi": item.get("doi"),
                "title": item.get("title"),
                "authors": item.get("authors"),
                "license": item.get("license"),
                "paragraphs": paras,
                "origin": "case.json#materials",
            })
    return papers


def paper_from_file(path: Path, index: int, records: dict, root_doi: str | None,
                    root_title: str | None = None, root_authors=None) -> dict | None:
    suffix = path.suffix.lower()
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    if suffix == ".json":
        try:
            obj = json.loads(raw)
        except Exception:
            return None
        paras = paragraphs_from_obj(obj)
        doi = None
        for item in walk_dicts(obj):
            if isinstance(item.get("doi"), str):
                doi = item["doi"]
                break
        role = "secondary" if "secondary" in path.name.lower() else (
            "primary" if "primary" in path.name.lower() else None)
    else:
        paras = paragraphs_from_text(raw)
        doi = None
        role = None
    if not paras:
        return None

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    rec = match_manifest(records, path, doi) or {}
    # Root DOI/title/authors belong to the primary paper only.
    use_root = index == 0 and role != "secondary"
    source_id = (
        (rec.get("doi") and f"doi:{rec['doi']}")
        or (use_root and root_doi and f"doi:{root_doi}")
        or f"src:{path.stem}"
    )
    return {
        "source_id": source_id,
        "doi": rec.get("doi") or doi or (root_doi if use_root else None),
        "title": rec.get("title") or (root_title if use_root else None),
        "authors": rec.get("authors") or (root_authors if use_root else None),
        "license": rec.get("license"),
        "sha256": rec.get("sha256") or digest,
        "path": str(path),
        "role": role,
        "paragraphs": [
            {
                "pid": p.get("pid") or f"{path.stem}-p{i:03d}",
                "section": p.get("section"),
                "page": p.get("page"),
                "text": p["text"],
            }
            for i, p in enumerate(paras, 1)
        ],
    }


def load_papers(case: dict, case_path: Path) -> tuple[list[dict], list[dict], list[str]]:
    warnings: list[str] = []
    papers = inline_papers(case)
    files = find_material_files(case, case_path)
    records = load_manifest(case, files)
    root_doi = case.get("doi") if isinstance(case.get("doi"), str) else None
    root_title = case.get("title") if isinstance(case.get("title"), str) else None
    root_authors = case.get("authors")
    if papers:
        warnings.append("materials were inline in case.json; sibling files were not merged")
    else:
        seen_sig: set[str] = set()
        for path in files:
            paper = paper_from_file(path, len(papers), records, root_doi,
                                    root_title, root_authors)
            if not paper:
                continue
            # avoid counting the same paper twice (JSON index + its text export)
            sig = (paper["source_id"], sha(paper["paragraphs"][0]["text"]))
            if sig in seen_sig:
                warnings.append(f"duplicate material skipped: {path.name}")
                continue
            seen_sig.add(sig)
            papers.append(paper)
    if len(papers) > 1:
        papers[0]["role"] = papers[0].get("role") or "primary"
        for paper in papers[1:]:
            paper["role"] = paper.get("role") or "secondary"

    # A material.json "aggregate index" repeats paragraphs that live in the real
    # paper files. Drop such duplicates instead of doubling every node.
    if len(papers) > 1:
        kept: list[dict] = []
        for paper in papers:
            own = {sha(p["text"]) for p in paper["paragraphs"]}
            others: set[str] = set()
            for other in papers:
                if other is not paper:
                    others |= {sha(p["text"]) for p in other["paragraphs"]}
            overlap = len(own & others) / max(1, len(own))
            is_index = "primary" not in paper.get("path", "").lower() and \
                "secondary" not in paper.get("path", "").lower()
            if is_index and overlap >= 0.8 and not paper.get("doi"):
                warnings.append(f"aggregate index skipped to avoid duplicate nodes: {paper.get('path')}")
                continue
            kept.append(paper)
        papers = kept
    return papers, files, warnings


# ---------------------------------------------------------------------------
# entity and relation extraction
# ---------------------------------------------------------------------------

def sentence_split(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9(\[\u4e00-\u9fff])", text)
    return [p.strip() for p in parts if len(p.strip()) >= 8]


def acronym_pairs(paper: dict) -> dict[str, tuple[str, str]]:
    """norm(acronym) -> (acronym_surface, long_form_surface)."""
    pairs: dict[str, tuple[str, str]] = {}
    for para in paper["paragraphs"]:
        for match in ACRONYM_DEF.finditer(para["text"]):
            long_form, acr = match.group(1).strip(), match.group(2).strip()
            if len(acr) >= 2 and len(long_form) > len(acr):
                pairs[norm(acr)] = (acr, long_form)
        for match in ACRONYM_DEF_REV.finditer(para["text"]):
            acr, long_form = match.group(1).strip(), match.group(2).strip()
            if len(acr) >= 2 and len(long_form) > len(acr):
                pairs[norm(acr)] = (acr, long_form)
    return pairs


def material_mentions(paper: dict, aliases: dict[str, tuple[str, str]]) -> list[dict]:
    found: dict[tuple[str, str], dict] = {}
    for para in paper["paragraphs"]:
        text = para["text"]
        for etype, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                surface = match.group(0)
                key = (etype, norm(surface))
                found.setdefault(key, {
                    "type": etype,
                    "surface": surface,
                    "source_id": paper["source_id"],
                    "paragraph_id": para["pid"],
                    "quote": short(text),
                    "char_start": match.start(),
                })
        for match in NOUN_PHRASE.finditer(text):
            surface = DETERMINER.sub("", match.group(0)).strip()
            head = surface.split()[-1].lower() if surface.split() else ""
            if len(surface) < 8 or len(surface.split()) < 2:
                continue
            if surface.lower() in {"the model", "the method", "this model", "this method"}:
                continue
            if any(norm(term) in norm(surface) and norm(term) != norm(surface)
                   for term in METHODS + MATERIALS + TASKS):
                continue
            key = ("method", norm(surface))
            found.setdefault(key, {
                "type": "method",
                "surface": surface,
                "source_id": paper["source_id"],
                "paragraph_id": para["pid"],
                "quote": short(text),
                "char_start": match.start(),
            })
        for match in CHEM_FORMULA.finditer(text):
            token = match.group(0)
            letters = re.findall(r"[A-Z][a-z]?", token)
            if len(letters) >= 2 and all(letter in ELEMENTS for letter in letters):
                key = ("material", norm(token))
                found.setdefault(key, {
                    "type": "material",
                    "surface": token,
                    "source_id": paper["source_id"],
                    "paragraph_id": para["pid"],
                    "quote": short(text),
                    "char_start": match.start(),
                })
        for match in RESEARCHER.finditer(text):
            key = ("researcher", norm(match.group(1)))
            found.setdefault(key, {
                "type": "researcher",
                "surface": match.group(1),
                "source_id": paper["source_id"],
                "paragraph_id": para["pid"],
                "quote": short(text),
                "char_start": match.start(),
            })
        if CONCLUSION_CUE.search(text):
            clause_match = re.search(
                r"(?:we|this study|these results?|our results?)\s+"
                r"(?:show|shows|showed|find|finds|found|demonstrate|demonstrates|demonstrated|"
                r"conclude|concludes|concluded|indicate|indicates|suggest|suggests)\s+"
                r"(?:that\s+)?(.{8,180})", text, re.I)
            if clause_match:
                clause = clause_match.group(1).strip(" .,;")
                key = ("conclusion", norm(clause))
                found.setdefault(key, {
                    "type": "conclusion",
                    "surface": short(clause, 180),
                    "source_id": paper["source_id"],
                    "paragraph_id": para["pid"],
                    "quote": short(text),
                    "char_start": clause_match.start(1),
                })
        # authors declared in the manifest are real paper entities
        authors = paper.get("authors")
        if isinstance(authors, str):
            authors = [a for a in re.split(r";|,| and ", authors) if a.strip()]
        if isinstance(authors, list):
            for author in authors:
                if isinstance(author, str) and 2 < len(author) < 80:
                    key = ("researcher", norm(author))
                    found.setdefault(key, {
                        "type": "researcher",
                        "surface": author.strip(),
                        "source_id": paper["source_id"],
                        "paragraph_id": None,
                        "quote": f"author list: {author.strip()}",
                        "char_start": None,
                    })
    # resolve acronym surface forms to their long form label
    for key, item in list(found.items()):
        if key[1] in aliases:
            acr, long_form = aliases[key[1]]
            item["aliases"] = [acr]
            item["surface"] = long_form
    return list({(i["type"], norm(i["surface"])): i for i in found.values()}.values())


def entity_spans(text: str, nodes: list[dict], alias_lookup: dict[str, dict]) -> list[tuple[int, int, dict]]:
    spans: list[tuple[int, int, dict]] = []
    covered: list[tuple[int, int]] = []
    for surface_norm, node in alias_lookup.items():
        if len(surface_norm) < 2:
            continue
        for match in re.finditer(r"(?<![A-Za-z0-9])" + re.escape(surface_norm) + r"(?![A-Za-z0-9])", text.lower()):
            if any(not (match.end() <= a or match.start() >= b) for a, b in covered):
                continue
            spans.append((match.start(), match.end(), node))
            covered.append((match.start(), match.end()))
    return sorted(spans, key=lambda x: x[0])


def extract_relations(paper: dict, nodes: list[dict]) -> list[dict]:
    alias_lookup: dict[str, dict] = {}
    for node in nodes:
        alias_lookup[norm(node["label"])] = node
        for alias in node.get("aliases", []):
            alias_lookup.setdefault(norm(alias), node)
    edges: list[dict] = []
    seen: set[tuple] = set()
    unresolved = 0
    for para in paper["paragraphs"]:
        sentence_list = sentence_split(para["text"])
        previous_entity = None
        for sentence in sentence_list:
            cue_type = None
            cue_match = None
            for rtype, pattern in RELATION_CUES:
                match = pattern.search(sentence)
                if match:
                    cue_type, cue_match = rtype, match
                    break
            spans = entity_spans(sentence, nodes, alias_lookup)
            if not cue_type or not cue_match:
                if spans:
                    previous_entity = spans[-1][2]
                continue
            before = [s for s in spans if s[1] <= cue_match.start()]
            after = [s for s in spans if s[0] >= cue_match.end()]
            head = before[-1][2] if before else None
            tail = after[0][2] if after else None
            head_resolution = "entity" if head else None
            if head is None and re.search(r"\b(?:the|this|its)\s+(?:model|method|approach|system)\b|\bit\b", sentence, re.I):
                if previous_entity is not None:
                    head = previous_entity
                    head_resolution = "anaphora"
            # negation flips a positive cue into a contradiction
            negated = bool(NEGATION.search(sentence[: cue_match.end()]))
            if negated and cue_type in {"outperforms", "supports"}:
                cue_type = "contradicts"
            if cue_type == "reports_metric":
                metric = tail if tail and tail["type"] == "metric" else next(
                    (s[2] for s in spans if s[2]["type"] == "metric"), None)
                if metric:
                    tail = metric
                    if head is None or head["id"] == tail["id"]:
                        if previous_entity is not None and previous_entity["id"] != tail["id"]:
                            head = previous_entity
                            head_resolution = "anaphora"
                        else:
                            head = None
            if tail is None or tail["type"] not in VALID_TAIL.get(cue_type, set()):
                if spans:
                    previous_entity = spans[-1][2]
                unresolved += 1
                continue
            if head is None and not re.search(r"\b(?:we|our|this study|authors?)\b", sentence, re.I):
                if spans:
                    previous_entity = spans[-1][2]
                unresolved += 1
                continue
            if head is not None and head["id"] == tail["id"]:
                continue
            key = (paper["source_id"], cue_type, head["id"] if head else None, tail["id"], sha(sentence))
            if key in seen:
                continue
            seen.add(key)
            condition = None
            cond = CONDITION.search(sentence)
            if cond:
                condition = cond.group(1).strip(" .,;")
            edge = {
                "id": None,
                "type": cue_type,
                "head_id": head["id"] if head else None,
                "head_text": head["label"] if head else "we (author, implicit subject)",
                "head_resolution": head_resolution or "author_implicit",
                "tail_id": tail["id"],
                "tail_text": tail["label"],
                "direction": "head->tail",
                "condition": condition,
                "source_id": paper["source_id"],
                "paragraph_id": para["pid"],
                "page": para.get("page"),
                "quote": short(sentence),
                "evidence_strength": "direct" if head_resolution == "entity" else (
                    "direct_subject_implicit" if head is None else "anaphora_resolved"),
                "extraction_rule": cue_type,
            }
            if cue_type == "reports_metric":
                value = VALUE.search(sentence)
                if value:
                    edge["value"] = value.group(1) + (value.group(2) or "")
            edges.append(edge)
            previous_entity = tail
    return edges, unresolved


# ---------------------------------------------------------------------------
# graph assembly, alignment, conflicts
# ---------------------------------------------------------------------------

def build_graph(papers: list[dict]) -> dict:
    nodes: list[dict] = []
    edges: list[dict] = []
    node_index: dict[tuple, dict] = {}
    unresolved_total = 0
    alias_records: list[dict] = []

    for paper in papers:
        aliases = acronym_pairs(paper)
        mentions = material_mentions(paper, aliases)
        paper_nodes: list[dict] = []
        for mention in mentions:
            key = (paper["source_id"], mention["type"], norm(mention["surface"]))
            node = node_index.get(key)
            if node is None:
                node = {
                    "id": f"n{len(nodes) + 1}",
                    "label": mention["surface"],
                    "norm": norm(mention["surface"]),
                    "type": mention["type"],
                    "source_id": paper["source_id"],
                    "aliases": mention.get("aliases", []),
                    "evidence": [{
                        "source_id": paper["source_id"],
                        "paragraph_id": mention["paragraph_id"],
                        "quote": mention["quote"],
                        "char_start": mention["char_start"],
                    }],
                    "merge_status": "single_source",
                }
                nodes.append(node)
                node_index[key] = node
                paper_nodes.append(node)
            else:
                if len(node["evidence"]) < 3:
                    node["evidence"].append({
                        "source_id": paper["source_id"],
                        "paragraph_id": mention["paragraph_id"],
                        "quote": mention["quote"],
                        "char_start": mention["char_start"],
                    })
        paper_edges, unresolved = extract_relations(paper, paper_nodes)
        unresolved_total += unresolved
        for edge in paper_edges:
            edge["id"] = f"e{len(edges) + 1}"
            edges.append(edge)
        # record acronym merges actually applied inside this paper
        for acr_norm, (acr, long_form) in aliases.items():
            long_node = node_index.get((paper["source_id"], "method", norm(long_form))) or \
                node_index.get((paper["source_id"], "material", norm(long_form)))
            if long_node and acr not in long_node["aliases"]:
                long_node["aliases"].append(acr)
                alias_records.append({
                    "source_id": paper["source_id"],
                    "action": "merge_aliases",
                    "canonical": long_node["label"],
                    "aliases": [acr],
                    "basis": "acronym defined in the same paper text",
                    "confidence": "high",
                })

    # drop isolated nodes that carry no relation and no query value? keep them:
    # they are real mentions and can be queried.
    return {"nodes": nodes, "edges": edges, "alias_records": alias_records,
            "unresolved_relations": unresolved_total}


def align_across_papers(nodes: list[dict]) -> list[dict]:
    """Conservative cross-paper alignment. Never forces a merge."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for node in nodes:
        groups[node["norm"]].append(node)
    merges: list[dict] = []

    for label_norm, group in groups.items():
        sources = sorted({n["source_id"] for n in group})
        if len(sources) < 2:
            continue
        types = sorted({n["type"] for n in group})
        is_generic = label_norm in GENERIC_TERMS or len(label_norm.split()) <= 2 and label_norm.islower()
        record = {
            "label": group[0]["label"],
            "sources": sources,
            "types": types,
            "node_ids": [n["id"] for n in group],
            "generic_term": is_generic,
            "decision": "keep_separate",
            "basis": "",
            "review_required": True,
        }
        if is_generic:
            record["basis"] = ("generic method/material/task term; identical wording does not prove the "
                               "same physical sample, model instance, dataset or experimental condition")
            for node in group:
                node["merge_status"] = "kept_separate_generic"
        elif len(types) > 1:
            record["basis"] = "same surface form but different entity types; merging would be wrong"
            for node in group:
                node["merge_status"] = "kept_separate_type_conflict"
        elif re.search(r"\d", label_norm) or re.search(r"[A-Z]{2,}", group[0]["label"]):
            record["decision"] = "merge_candidate"
            record["basis"] = "identical specific surface form (digit/version/acronym) and same type"
            record["review_required"] = True
            for node in group:
                node["merge_status"] = "candidate_cross_paper"
        else:
            record["basis"] = "same surface form, but no paper-internal identifier confirms identity"
            for node in group:
                node["merge_status"] = "kept_separate_unverified"
        merges.append(record)
    return merges


def find_conflicts(edges: list[dict], nodes: list[dict]) -> list[dict]:
    node_by_id = {n["id"]: n for n in nodes}
    conflicts: list[dict] = []
    pairs: dict[tuple, list[dict]] = defaultdict(list)
    for edge in edges:
        pairs[(edge["head_id"], edge["tail_id"])].append(edge)
    for (head, tail), group in pairs.items():
        types = {e["type"] for e in group}
        if "supports" in types and "contradicts" in types:
            conflicts.append({
                "kind": "polarity_conflict",
                "head": node_by_id.get(head, {}).get("label"),
                "tail": node_by_id.get(tail, {}).get("label"),
                "edge_ids": [e["id"] for e in group],
                "resolution": "report both; do not collapse into one claim",
                "sources": sorted({e["source_id"] for e in group}),
            })

    # numeric results reported per paper: never pool them into one conclusion
    by_metric: dict[str, list[dict]] = defaultdict(list)
    for edge in edges:
        if edge["type"] == "reports_metric" and edge.get("value"):
            by_metric[edge["tail_text"].lower()].append(edge)
    for label, group in by_metric.items():
        sources = sorted({e["source_id"] for e in group})
        if len(sources) > 1:
            conflicts.append({
                "kind": "cross_paper_value_not_comparable",
                "label": label,
                "values": [{"source_id": e["source_id"], "value": e["value"],
                            "paragraph_id": e["paragraph_id"], "edge_id": e["id"]} for e in group],
                "resolution": "keep each value with its own paper, sample and condition; do not pool or average",
                "detail": "identical metric names do not make the reported numbers comparable",
            })
    return conflicts


# ---------------------------------------------------------------------------
# queries
# ---------------------------------------------------------------------------

def run_queries(graph: dict) -> tuple[list[dict], list[dict]]:
    nodes = graph["nodes"]
    edges = graph["edges"]
    node_by_id = {n["id"]: n for n in nodes}
    degree: dict[str, int] = defaultdict(int)
    for edge in edges:
        degree[edge["head_id"]] += 1
        degree[edge["tail_id"]] += 1

    queries: list[dict] = []
    results: list[dict] = []

    def evidence_for(edge_ids):
        return [{
            "edge_id": eid,
            "source_id": next(e["source_id"] for e in edges if e["id"] == eid),
            "paragraph_id": next(e["paragraph_id"] for e in edges if e["id"] == eid),
            "quote": next(e["quote"] for e in edges if e["id"] == eid),
        } for eid in edge_ids]

    # Q1: relations around the best-connected entity
    if nodes:
        top = max(nodes, key=lambda n: degree.get(n["id"], 0))
        related = [e for e in edges if top["id"] in (e["head_id"], e["tail_id"])]
        q1 = {
            "query_id": "Q1",
            "question": f"Which evidence-bound relations involve '{top['label']}'?",
            "type": "entity_neighborhood",
            "executed": True,
            "answerable": bool(related),
            "answer": [{
                "edge_id": e["id"], "type": e["type"], "head": e["head_text"],
                "tail": e["tail_text"], "source_id": e["source_id"],
                "paragraph_id": e["paragraph_id"],
            } for e in related],
            "evidence": evidence_for([e["id"] for e in related]),
            "limitation": None if related else "entity has no extracted relation",
        }
        queries.append(q1)
    else:
        q1 = {"query_id": "Q1", "question": "Which entities exist?", "type": "entity_neighborhood",
              "executed": True, "answerable": False, "answer": [], "evidence": [],
              "limitation": "no entity was extracted from the supplied text"}
        queries.append(q1)

    # Q2: strongest relation type across the corpus
    by_type: dict[str, list[dict]] = defaultdict(list)
    for edge in edges:
        by_type[edge["type"]].append(edge)
    if by_type:
        rtype, group = max(by_type.items(), key=lambda kv: len(kv[1]))
        q2 = {
            "query_id": "Q2",
            "question": f"Which '{rtype}' relations are reported, with which sources?",
            "type": "relation_type",
            "executed": True,
            "answerable": True,
            "answer": [{
                "edge_id": e["id"], "head": e["head_text"], "tail": e["tail_text"],
                "source_id": e["source_id"], "paragraph_id": e["paragraph_id"],
                "quote": e["quote"],
            } for e in group],
            "evidence": evidence_for([e["id"] for e in group]),
            "limitation": "relation labels follow surface cue words; verify the direction in the quote",
        }
        queries.append(q2)
    else:
        queries.append({"query_id": "Q2", "question": "Which relations are reported?",
                        "type": "relation_type", "executed": True, "answerable": False,
                        "answer": [], "evidence": [], "limitation": "no relation cue with two entities"})

    # Q3: evidence traceability for one edge
    if edges:
        edge = edges[0]
        q3 = {
            "query_id": "Q3",
            "question": f"Can edge {edge['id']} be traced back to the paper text?",
            "type": "evidence_trace",
            "executed": True,
            "answerable": True,
            "answer": {
                "edge_id": edge["id"], "source_id": edge["source_id"],
                "paragraph_id": edge["paragraph_id"], "quote": edge["quote"],
                "type": edge["type"],
            },
            "evidence": evidence_for([edge["id"]]),
            "limitation": "paragraph id is the organizer JATS id when present, never a synthesized PDF page",
        }
        queries.append(q3)
    else:
        queries.append({"query_id": "Q3", "question": "Can an edge be traced back?",
                        "type": "evidence_trace", "executed": True, "answerable": False,
                        "answer": None, "evidence": [], "limitation": "no edge exists"})

    # Q4: a deliberately cross-paper question that the graph refuses to over-answer
    generic = [m for m in graph.get("merges", []) if m.get("generic_term")]
    if generic:
        m = generic[0]
        queries.append({
            "query_id": "Q4",
            "question": f"Do the two papers study the same '{m['label']}' instance?",
            "type": "cross_paper_identity",
            "executed": True,
            "answerable": False,
            "answer": {"decision": "keep_separate", "sources": m["sources"]},
            "evidence": [{"node_id": nid} for nid in m["node_ids"]],
            "limitation": m["basis"],
        })
    else:
        queries.append({
            "query_id": "Q4",
            "question": "Do two sources share one entity instance?",
            "type": "cross_paper_identity",
            "executed": True,
            "answerable": False,
            "answer": {"decision": "not_applicable", "sources": sorted({n['source_id'] for n in nodes})},
            "evidence": [],
            "limitation": "no repeated label across sources was found",
        })

    for query in queries:
        results.append({
            "query_id": query["query_id"],
            "executed": query["executed"],
            "answerable": query["answerable"],
            "n_results": len(query["answer"]) if isinstance(query["answer"], list) else (1 if query["answer"] else 0),
        })
    return queries, results


# ---------------------------------------------------------------------------
# contract handling and output
# ---------------------------------------------------------------------------

CONTRACT_ALIASES = {
    "graph": "graph", "knowledge_graph": "graph", "kg": "graph",
    "nodes": "nodes", "entities": "nodes", "entity_list": "nodes",
    "edges": "edges", "relations": "edges", "triples": "edges", "relation_list": "edges",
    "queries": "queries", "query_results": "query_results", "answers": "queries",
    "evidence": "evidence", "citations": "evidence", "locators": "evidence",
    "sources": "sources", "uncertainty": "uncertainty",
    "conflicts": "conflicts", "alias_merges": "merges", "merges": "merges",
    "alignment": "merges", "summary": "summary", "statistics": "stats",
    "changes": "changes", "change_records": "changes", "status": "status",
    "case_id": "case_id",
}


def fill_contract(case: dict, result: dict) -> tuple[dict, list[str]]:
    contract = case.get("output_contract") or case.get("output") or case.get("expected_output") or {}
    fields = list(contract.keys()) if isinstance(contract, dict) else list(contract or [])
    notes: list[str] = []
    for field in fields:
        field = str(field)
        if field in result and result[field] is not None:
            continue
        target = CONTRACT_ALIASES.get(field.lower())
        if target and result.get(target) is not None:
            result[field] = result[target]
            notes.append(f"contract field '{field}' mapped to result.{target}")
        else:
            result[field] = {
                "unmapped": True,
                "reason": "field name is not defined by this Skill's schema",
                "available_sections": sorted(k for k in result if isinstance(result[k], (list, dict))),
            }
            notes.append(f"contract field '{field}' has no direct producer; explicit placeholder written")
    return result, notes


def build_result(case: dict, papers: list[dict], files: list[Path], warnings: list[str]) -> dict:
    graph = build_graph(papers)
    graph["merges"] = align_across_papers(graph["nodes"])
    conflicts = find_conflicts(graph["edges"], graph["nodes"])
    queries, query_results = run_queries(graph)

    evidence = []
    for edge in graph["edges"]:
        evidence.append({
            "kind": "edge",
            "edge_id": edge["id"],
            "source_id": edge["source_id"],
            "paragraph_id": edge["paragraph_id"],
            "quote": edge["quote"],
        })
    for node in graph["nodes"]:
        if node["evidence"]:
            first = node["evidence"][0]
            evidence.append({
                "kind": "node",
                "node_id": node["id"],
                "source_id": first["source_id"],
                "paragraph_id": first["paragraph_id"],
                "quote": first["quote"],
            })

    stats = {
        "papers": len(papers),
        "paragraphs": sum(len(p["paragraphs"]) for p in papers),
        "nodes": len(graph["nodes"]),
        "edges": len(graph["edges"]),
        "node_types": dict(sorted({
            t: sum(1 for n in graph["nodes"] if n["type"] == t)
            for t in {n["type"] for n in graph["nodes"]}
        }.items())),
        "edge_types": dict(sorted({
            t: sum(1 for e in graph["edges"] if e["type"] == t)
            for t in {e["type"] for e in graph["edges"]}
        }.items())),
        "unresolved_relation_cues": graph["unresolved_relations"],
    }

    sources = []
    for paper in papers:
        sources.append({
            "source_id": paper["source_id"],
            "path": paper.get("path", "case.json"),
            "doi": paper.get("doi"),
            "title": paper.get("title"),
            "role": paper.get("role"),
            "license": paper.get("license"),
            "sha256": paper.get("sha256"),
            "paragraphs": len(paper["paragraphs"]),
        })
    for path in files:
        if not any(s["path"] == str(path) for s in sources):
            sources.append({
                "source_id": f"file:{path.name}",
                "path": str(path),
                "doi": None,
                "title": None,
                "role": "auxiliary input (manifest or index)",
                "license": None,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
                "paragraphs": 0,
            })

    uncertainty = list(warnings)
    if not graph["nodes"]:
        uncertainty.append("no entity was extracted; the material may use out-of-lexicon wording")
    if graph["unresolved_relations"]:
        uncertainty.append(
            f"{graph['unresolved_relations']} relation cue(s) were skipped because one endpoint "
            "could not be grounded in the same sentence")
    if any(m["decision"] == "merge_candidate" for m in graph["merges"]):
        uncertainty.append("cross-paper merge_candidate records require human confirmation")
    if any(n["type"] == "conclusion" for n in graph["nodes"]):
        uncertainty.append("conclusion nodes are verbatim author claims, not independently verified facts")
    if len(papers) > 1:
        uncertainty.append("values and conditions are kept per paper and were not pooled")

    status = "success"
    if not papers:
        status = "unable"
    elif not graph["nodes"] or len(graph["edges"]) < 3 or len(queries) < 3:
        status = "partial"
    elif any(s.get("role") == "secondary" for s in sources) is False and len(papers) > 1:
        status = "partial"

    result = {
        "case_id": case.get("case_id") or case.get("caseId") or case.get("id"),
        "status": status,
        "task": "Build an evidence-bound literature knowledge graph across the supplied papers and answer at least three queries.",
        "corpus": [{
            "source_id": p["source_id"],
            "doi": p.get("doi"),
            "title": p.get("title"),
            "role": p.get("role"),
            "paragraphs": len(p["paragraphs"]),
        } for p in papers],
        "graph": {"nodes": graph["nodes"], "edges": graph["edges"]},
        "nodes": graph["nodes"],
        "edges": graph["edges"],
        "entity_types": ["researcher", "material", "method", "task", "metric", "conclusion"],
        "relation_types": ["uses", "outperforms", "compared_with", "supports", "contradicts", "evaluated_on", "reports_metric"],
        "evidence": evidence,
        "queries": queries,
        "query_results": query_results,
        "merges": graph["merges"],
        "alias_merges": graph["merges"],
        "conflicts": conflicts,
        "stats": stats,
        "summary": (f"{stats['papers']} paper(s), {stats['nodes']} nodes, {stats['edges']} edges, "
                    f"{len(queries)} executed queries; cross-paper identity is kept conservative."),
        "sources": sources,
        "uncertainty": uncertainty,
        "changes": [{
            "action": "initial_build",
            "detail": "graph built from the supplied material only; no external facts added",
        }],
        "qc": {
            "every_edge_has_quote": all(bool(e.get("quote")) for e in graph["edges"]),
            "every_edge_has_paragraph_id": all(bool(e.get("paragraph_id")) for e in graph["edges"]),
            "queries_executed": sum(1 for q in queries if q["executed"]),
            "cross_paper_forced_merges": sum(1 for m in graph["merges"] if m["decision"] == "merge" and not m.get("review_required")),
            "human_review": [m["label"] for m in graph["merges"] if m["decision"] == "merge_candidate"],
        },
        "output_contract": {},
        "contract_notes": [],
    }
    result, notes = fill_contract(case, result)
    result["contract_notes"] = notes
    result["output_contract"] = {
        str(k): (v if not isinstance(v, (dict, list)) else "see result sections")
        for k, v in (case.get("output_contract") or {}).items()
    } if isinstance(case.get("output_contract"), dict) else {}
    return result


# ---------------------------------------------------------------------------
# self test
# ---------------------------------------------------------------------------

SELF_TEST_CASE = {
    "case_id": "self-test-kg",
    "doi": "10.0000/primary.example",
    "output_contract": {
        "graph": "nodes and edges",
        "queries": "executed queries",
        "evidence": "locators",
        "conflicts": "conflict records",
    },
    "materials": [
        {
            "source_id": "S1",
            "doi": "10.0000/primary.example",
            "title": "Synthetic primary paper (example only)",
            "authors": ["A. Example", "B. Sample"],
            "license": "CC0",
            "paragraphs": [
                {"paragraph_id": "JATS-S1-p1", "text": "We used the Random Forest model to classify graphene samples. The model achieved an accuracy of 94.2% on the held-out set."},
                {"paragraph_id": "JATS-S1-p2", "text": "Random Forest outperformed the SVM baseline (accuracy 88.1%) under the same data split."},
            ],
        },
        {
            "source_id": "S2",
            "doi": "10.0000/secondary.example",
            "title": "Synthetic secondary paper (example only)",
            "authors": ["C. Demo"],
            "license": "CC0",
            "paragraphs": [
                {"paragraph_id": "JATS-S2-p1", "text": "We used the Random Forest model to classify perovskite samples. Accuracy reached 91.0%."},
                {"paragraph_id": "JATS-S2-p2", "text": "In contrast to earlier reports, the Random Forest model did not improve accuracy for the perovskite samples."},
            ],
        },
    ],
}


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case_path = root / "case.json"
        case_path.write_text(json.dumps(SELF_TEST_CASE, ensure_ascii=False), encoding="utf-8")
        case = load_case(case_path)
        papers, files, warnings = load_papers(case, case_path)
        assert len(papers) == 2, papers
        result = build_result(case, papers, files, warnings)
        assert result["case_id"] == "self-test-kg"
        assert result["status"] == "success", result["status"]
        assert len(result["nodes"]) >= 5, len(result["nodes"])
        assert len(result["edges"]) >= 3, len(result["edges"])
        assert len(result["queries"]) >= 3
        assert all(e["quote"] for e in result["edges"])
        assert all(e["paragraph_id"] for e in result["edges"])
        assert result["qc"]["cross_paper_forced_merges"] == 0
        rf = [m for m in result["merges"] if m["label"].lower() == "random forest"]
        assert rf and rf[0]["decision"] == "keep_separate", rf
        assert result["conflicts"], "expected a cross-paper non-comparability record"
        for field in ("graph", "queries", "evidence", "conflicts"):
            assert field in result and result[field] is not None
        out = root / "result.json"
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        assert json.loads(out.read_text(encoding="utf-8"))["case_id"] == "self-test-kg"
    print(json.dumps({"self_test": "PASS", "checks": [
        "two synthetic papers loaded", "entities and relations extracted with quote locators",
        "no forced cross-paper merge", "four queries executed", "contract fields filled",
    ]}, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Build an evidence-bound literature knowledge graph from /input/case.json.")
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
        case = load_case(case_path)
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
            "uncertainty": ["no case could be read; no graph was built"],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 1
    papers, files, warnings = load_papers(case, case_path)

    result = build_result(case, papers, files, warnings)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "status": result["status"],
        "case_id": result["case_id"],
        "papers": len(papers),
        "nodes": len(result["nodes"]),
        "edges": len(result["edges"]),
        "queries": len(result["queries"]),
        "conflicts": len(result["conflicts"]),
        "out": str(out_dir / "result.json"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
