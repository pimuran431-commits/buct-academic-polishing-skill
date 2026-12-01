# Paper Card & Anchored Notes — README

## What it does

Given one research paper, produce a **section-aligned paper card** plus
**anchored, searchable notes**. The goal is not a shorter abstract; it is a
reusable note file in which every claim can be traced back to a page, a
paragraph and an exact quote.

Typical use: "read this PDF and give me structured notes" / "build a paper card
with evidence anchors" / "extract question, data, methods, findings and
limitations from this paper".

## Architecture

```
/input/case.json
      │
      ├─ input discovery (input_files / inline text / path scan)
      ├─ extraction: pdf (fitz|pdfplumber|pypdf|pdftotext) | docx | txt/md
      ├─ paragraph records: pid, page, section, section_id, type, sha1
      ├─ section segmentation in document order
      ├─ cue-based note candidates → paper card (5 fields) → notes
      ├─ quote/offset/page re-verification → qc
      └─ /app/output/result.json
         /app/work/paper_card.md, /app/work/notes.jsonl
```

Only the Python 3 standard library is required. PDF text extraction is optional
and uses whichever backend is already installed in the image.

## Files

| Path | Role |
| --- | --- |
| `SKILL.md` | loading contract, workflow, schema, limits |
| `scripts/paper_notes.py` | extraction, card, notes, anchors, contract fill, self-test |
| `scripts/verify_contract.py` | independent `case_id` / `output_contract` check |
| `examples/minimal_example.md` | synthetic input and illustrative (non-official) output |
| `environment/resources.yaml` | resource list and runtime paths |

## Run

```sh
python3 scripts/paper_notes.py --case /input/case.json \
    --out /app/output/result.json --work /app/work
python3 scripts/verify_contract.py --case /input/case.json \
    --result /app/output/result.json
```

Self-tests:

```sh
python3 scripts/paper_notes.py --self-test
python3 scripts/verify_contract.py --self-test
```

`--self-test` uses a small synthetic paper and a temporary directory; it does not
read `/input` or write `/app/output`.

## Dependencies and versions

- Python >= 3.9, standard library only.
- Optional PDF backends, in priority order: PyMuPDF (`fitz`), `pdfplumber`,
  `pypdf`, `pdftotext` command. If none exists, PDF input yields `unable` with a
  clear `uncertainty` entry; inline text still works.
- No network access is used.

## Method (short)

1. Split the document into paragraph blocks; keep headings, captions and body
   text as separate types.
2. Carry the current heading across page boundaries so section ids do not reset
   per page.
3. Split body paragraphs into sentences with abbreviation guards
   (`et al.`, `e.g.`, `Fig.`, decimals).
4. Score sentences against five small cue lexicons (English + Chinese) and keep
   up to three supporting notes per card field.
5. Re-check every note: the quote must occur in the paragraph, the character
   span must match it exactly, and the page must match.
6. Write `uncertainty` for every missing field, missing heading, empty page or
   missing backend; never invent a value.

## Field dictionary

| Field | Definition |
| --- | --- |
| `paper_card.research_question` | the question or aim the paper states |
| `paper_card.data` | sample, dataset, participants, material, n |
| `paper_card.methods` | design, assay, model, measurement, analysis |
| `paper_card.findings` | reported result, direction, effect, significance |
| `paper_card.limitations` | stated limits, caveats, future work |
| `notes[].anchor` | `p.<page>/<pid>` locator |
| `notes[].char_start/char_end` | offsets inside the anchored paragraph |
| `qc.all_quotes_verified` | true only if all note quotes re-check exactly |

## Failure handling

Missing input, no text layer, missing PDF backend, thin text and runtime errors
all produce a written `result.json` with `status` = `unable` or `partial` and a
reason. A failure is never reported as `success`.

## Limitations

- Cue-based extraction can miss fields stated indirectly or pick a secondary
  sentence; `confidence` and `uncertainty` expose this.
- Two-column PDFs, tables and equations may be extracted out of order.
- Captions are indexed as text; figure content is not interpreted.
- The card is a reading aid, not a verified literature review.

## Maintenance

Single-file script, schema version in `SCHEMA_VERSION`. To extend a field, add a
cue list in `FIELD_CUES` and keep `FIELD_ORDER` in sync; `--self-test` guards the
contract and the anchor invariants.
