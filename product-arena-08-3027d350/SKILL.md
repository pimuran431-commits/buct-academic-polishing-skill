---
name: document-structure-parser
description: Parse a supplied PDF, DOCX, Markdown, HTML, JATS/XML or plain-text paper into page- and block-addressable structure: body paragraphs, heading hierarchy, figure/table captions, table rows and cells, numbered formulas, footnotes and references, with rebuilt two-column reading order, running header/footer removal, and explicit reporting of empty pages and pages with no text layer. Use when a paper must be turned into a citable structure rather than one flat block of text.
---

# Document Structure Parser (page/block addressable)

Converts the document in a case into blocks that a later reader, translator or
knowledge-graph step can cite:

- every block has `source_id`, `page`, `pid` and `char` count;
- headings keep a level and a section path;
- captions, tables, formulas, footnotes and references are separate types;
- two-column pages are re-ordered left column first;
- empty pages and pages without a text layer are reported, never filled in.

## Runtime contract

| Item | Path |
| --- | --- |
| Case input | `/input/case.json` (plus `task.md` and the document under `/input`) |
| Work area | `/app/work` |
| Final output | `/app/output/result.json` |
| Skill root | the directory containing this `SKILL.md` |

```sh
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"
```

## Quick start

```sh
python3 "$SKILL_ROOT/scripts/parse_doc.py" --case /input/case.json --out /app/output
python3 "$SKILL_ROOT/scripts/verify_contract.py" --case /input/case.json --result /app/output/result.json
```

## Workflow

### 1. Find the real document

`parse_doc.py` looks for the document in this order:

1. an inline `document_text` / `full_text` field (used by tests and text-only cases);
2. paths named anywhere in `case.json` (`.pdf`, `.docx`, `.md`, `.txt`, `.html`, `.xml`);
3. document files next to the case in `/input`.

It reads the actual file; it never assumes content from a filename or a topic
label.

### 2. Extract text per page

| Format | Backend order |
| --- | --- |
| PDF | PyMuPDF → pdfplumber → pypdf → `pdftotext -layout` → built-in stdlib stream reader |
| DOCX | `zipfile` + `word/document.xml` (stdlib) |
| JATS/XML | `<p id="...">` blocks, id preserved |
| HTML | tag stripping with block-level line breaks |
| MD/TXT | form-feed (`\f`) page split, otherwise one page |

Encrypted PDFs raise an explicit `encrypted PDF` error. A PDF with no
extractable text raises `no extractable text layer`; the result is `partial` and
the affected pages are listed for OCR.

### 3. Rebuild reading order

1. Remove lines repeated at the top/bottom of at least 60% of pages (running
   headers/footers); they are listed in `reading_order.furniture_removed`.
2. Detect a recurring whitespace gap (clustered within 6 characters, present on
   ≥45% of lines, both sides non-trivial). If found, emit the left column then
   the right column; `pages[].two_column` records it.
3. Skip column re-ordering on table-heavy pages (>30% table lines) to avoid
   scrambling table rows.
4. Repair end-of-line hyphenation (`analy- sis` → `analysis`) and count it.
5. Join wrapped lines, without a space between two CJK characters.

### 4. Classify blocks

| Type | Rule |
| --- | --- |
| `heading` | Markdown `#`, numbered `1` / `1.2` / `2.1.3`, known section words, short title line before first heading (level 0) |
| `caption` | `Figure/Fig./Table/Scheme/图/表` + number |
| `table` | ≥2 consecutive lines with tabs, pipes or 3+ spaces; rows parsed into cells |
| `formula` | equation number `(1)` with math symbols, or a math-heavy line |
| `footnote` | symbol/number marker at line start, short line |
| `reference` | entry after a References/Bibliography heading |
| `paragraph` | everything else |

Heading level comes from the number of dotted segments (or Markdown `#`), and
`section` is the joined path (`2 Methods > 2.1 Data`).

### 5. Bind and report

- Table captions are bound to the nearest following table on the same or next
  page (`caption_pid`).
- `pid` is `p{page:03d}-b{block:03d}` (prefixed `f{n}-` when several files are
  parsed).
- `bbox` is `null` with an explicit `bbox_note`: a text backend exposes no
  coordinates, so page + block id is the locator. No page number is invented.
- `empty_pages` lists pages with fewer than 40 characters.
- `no_text_layer` gives `detected`, the page list, the ratio and an OCR
  recommendation.

## Output schema (`result.json`)

```json
{
  "case_id": "...",
  "status": "success | partial | unable",
  "task": "...",
  "document": {"page_count": 0, "source_files": 0, "backends": []},
  "pages": [{"source_id": "...", "page": 1, "chars": 0, "blocks": 0, "two_column": false, "empty": false}],
  "blocks": [{"pid": "p001-b001", "source_id": "...", "page": 1, "type": "heading|paragraph|caption|table|formula|footnote|reference", "text": "...", "section": "...", "bbox": null}],
  "paragraphs": [],
  "headings": [{"pid": "...", "level": 1, "text": "...", "title_guess": false}],
  "captions": [{"pid": "...", "kind": "figure|table", "number": "1", "text": "..."}],
  "tables": [{"pid": "...", "n_rows": 3, "n_cols": 3, "rows": [["..."]], "caption_pid": null}],
  "formulas": [{"pid": "...", "raw": "...", "eq_no": "1"}],
  "footnotes": [],
  "references": [],
  "structure": {"sections": []},
  "reading_order": {"method": "...", "two_column_pages": [], "furniture_removed": []},
  "empty_pages": [],
  "no_text_layer": {"detected": false, "pages": [], "ratio": 0.0},
  "full_text": "...",
  "markdown": "...",
  "stats": {},
  "summary": "...",
  "sources": [],
  "uncertainty": [],
  "changes": [],
  "qc": {},
  "output_contract": {},
  "contract_notes": []
}
```

`full_text` and `markdown` are reconstructions from the classified blocks, not a
second extraction. `fill_contract()` puts every field named in the case
`output_contract` at the top level; an unknown name gets a non-null
`{"unmapped": true, ...}` placeholder plus a `contract_notes` line.

## Failure handling

| Situation | Action |
| --- | --- |
| No document found | `status: unable`; reason in `uncertainty`; empty lists |
| Encrypted PDF | `status: partial`; error text in `uncertainty`; no fabricated text |
| Scanned PDF / no text layer | `status: partial`; `no_text_layer.pages` lists pages for OCR |
| Some pages blank | `status: partial`; `empty_pages` lists them |
| Table rows with unequal cells | keep the rows, flag `irregular_rows`, add `human_review` |
| Table without caption | keep the table, flag `tables_without_caption` |
| Formula without equation number | keep it, flag `formulas_without_eq_no` |
| Unknown `output_contract` field | non-null placeholder + `contract_notes` |
| Budget nearly exhausted | one pass writes `result.json`; nothing is held in memory only |

## Limits

- Reading order uses whitespace geometry from the text backend; a PDF with
  irregular gutters may need manual page checks (ids are provided for that).
- No OCR: image-only pages are reported, not guessed.
- No region coordinates (`bbox`) without a layout backend; page + block id is the
  stable locator.
- Equations are kept as linearized text; two-dimensional structure is not
  rebuilt.
- Merged table cells are flattened into the cell count of the widest row.
- No network; standard library only (PDF backends are optional if preinstalled).
