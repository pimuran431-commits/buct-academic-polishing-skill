---
name: paper-card-notes
description: Turn one research paper (PDF, DOCX, Markdown, TXT, or inline text in case.json) into a section-aligned paper card plus anchored, searchable notes. Use when a reader or agent must summarize a paper without flattening its structure, record research question/data/methods/findings/limitations with evidence anchors, verify quotes against page and paragraph ids, or hand a reusable note file to the next reading or writing task.
---

# Paper Card & Anchored Notes

A minimal, deterministic Skill for the "对得上 / 留得住 / 找得回 / 用得上" reading problem:

- notes follow the paper's **own section order** (`section_id`, heading, page range);
- a fixed **paper card** records research question, data, methods, findings, limitations;
- every key note carries `page` + `paragraph_id` + `anchor` + character span;
- the script re-checks each quote against the extracted paragraph and reports
  `quote_in_source`, `char_span_exact`, `page_matches`;
- gaps are written as `uncertainty`, never filled by invention.

## Runtime contract

| Item | Path |
| --- | --- |
| Case input | `/input/case.json` (and `task.md` if present) |
| Work area | `/app/work` |
| Final output | `/app/output/result.json` |
| Human-readable side files | `/app/work/paper_card.md`, `/app/work/notes.jsonl` |
| Skill root | the directory containing this `SKILL.md` |

```sh
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"
```

## Quick start

```sh
python3 "$SKILL_ROOT/scripts/paper_notes.py" \
  --case /input/case.json \
  --out /app/output/result.json \
  --work /app/work

python3 "$SKILL_ROOT/scripts/verify_contract.py" \
  --case /input/case.json \
  --result /app/output/result.json
```

Self-checks:

```sh
python3 "$SKILL_ROOT/scripts/paper_notes.py" --self-test
python3 "$SKILL_ROOT/scripts/verify_contract.py" --self-test
```

## Workflow

1. **Read the case, not the label.** Open `/input/case.json`. The script searches
   `input_files`, `inputs`, `files`, `materials`, `source`, `document`, `pdf`,
   `paper`, `path`, plus inline `text` / `content` / `abstract` fields, and any
   string ending in `.pdf/.txt/.md/.docx`. It never assumes a topic from the
   challenge title.
2. **Extract with anchors.** Run `paper_notes.py`. It writes paragraphs with
   `pid`, page, section, type (heading / paragraph / caption) and sha1, then
   segments sections in document order.
3. **Inspect the card.** `paper_card` has exactly five fields. `status` is
   `reported` only when a matching sentence was found; otherwise it is
   `not_reported` with an empty value. `anchor` and `note_ids` point to the
   supporting notes.
4. **Optional agent refinement (bounded).** The agent may replace a card value
   with a better verbatim sentence from `notes` or add missing fields, but:
   - the new value must be copied verbatim from an extracted paragraph;
   - it must carry the existing `anchor`, `page`, `paragraph_id`;
   - if no evidence exists, keep `status: not_reported` and add an
     `uncertainty` entry. Do not paraphrase into a "fact".
5. **Verify.** Run `verify_contract.py`. It checks `case_id` and every field in
   the case's `output_contract`. Re-run after any edit.

## Output schema (result.json)

| Field | Type | Meaning |
| --- | --- | --- |
| `case_id` | str | copied from `case_id` / `caseId` / `id` |
| `status` | `success\|partial\|unable` | run state |
| `paper` | object | `title, authors, year, doi, journal`; unstated values are `not_reported` |
| `paper_card` | object | five fields, each `{value, note_ids, anchor, confidence, status, supporting_anchors}` |
| `section_notes` | list | one entry per detected section: `section_id, heading, role, page_start, page_end, paragraph_ids, key_points` |
| `notes` | list | `note_id, field, fields, text, quote, anchor, page, paragraph_id, section, section_id, char_start, char_end, confidence, machine_checks` |
| `anchors` | object | `pid -> {page, section, type, sha1}` for every extracted paragraph |
| `figure_table_anchors` | list | captions with `label, page, paragraph_id, anchor, quote` |
| `search_index` | object | token -> note ids (retrieval aid, capped at 200 tokens) |
| `qc` | object | quote-fidelity and card-completeness counters |
| `sources` | list | input files / inline text with page count and backend |
| `extraction` | object | backends, file hashes, page/paragraph counts, empty pages, errors |
| `uncertainty` | list | `{field, kind, detail, action}` for gaps and risks |
| `changes` | list | what the rule pass produced; review note |
| `contract_notes` | list | how each declared `output_contract` field was mapped |

Anonymous contract fields are filled in this order: native key, documented alias
(`evidence` -> `anchors`, `sections` -> `section_notes`, ...), then a
`best_effort` object that lists the available structured outputs. `contract_notes`
records which route was used.

## Anchor format

`anchor = "p.<page>/<pid>"`, e.g. `p.5/P005-03`. `pid` is
`P<page>-<block>` (single file) or `F<file>-P<page>-<block>` (multiple files).
`char_start`/`char_end` are offsets into that paragraph's `text`. To verify:
open `anchors[pid]`, find the page, and search the quoted string.

## Failure handling

| Situation | Behaviour |
| --- | --- |
| No readable file or inline text | `status: unable`, `reason: no_readable_input`, `uncertainty` entry; result is still written |
| No PDF text backend | `partial` is possible via inline text; otherwise `unable`; `uncertainty.kind = backend` |
| Scanned / empty pages | pages listed in `extraction.empty_pages`; `uncertainty.kind = empty_pages` |
| No headings | sections fall back to document order; `uncertainty.kind = structure` |
| Thin text (<200 chars or <2 card fields) | `status: partial`, `reason: thin_or_incomplete_text` |
| Unknown `output_contract` field | non-null `best_effort` object + `contract_notes` entry |
| Runtime exception | `status: unable`, `reason: runtime_error`; failure result still written |

## Limits

- Deterministic extraction is a **first pass**, not a substitute for reading:
  sentence-level cues can miss a field or pick a secondary sentence.
- PDF text order in two-column or table-heavy papers may be wrong; check
  `extraction.empty_pages` and the page anchors.
- Figures are indexed by caption text only; pixels are not analysed.
- Non-English papers work at the sentence level but cue coverage is best for
  English and Chinese.
- No network, no external Python packages required. PDF support uses an optional
  installed backend (PyMuPDF / pdfplumber / pypdf / `pdftotext`).

## Self-review (author's, fixed 4 questions)

1. **Input variants** — file keys, inline text, multiple files, `.pdf/.docx/.txt/.md`
   and unknown contract shapes are auto-detected; the no-input path writes `unable`.
2. **False positives** — card fields are marked `reported` only on cue matches;
   ambiguous matches stay `medium` confidence; nothing is blocked, gaps become
   `uncertainty`.
3. **Real gain** — deterministic section alignment + exact quote re-verification
   (`qc`, per-note `machine_checks`) that a chat-only summary does not provide.
4. **CLI/contract consistency** — every command above exists in `--help`; the
   run ends with `verify_contract.py`, which checks `case_id` and all
   `output_contract` fields.
