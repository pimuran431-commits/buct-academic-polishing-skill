# Document Structure Parser — implementation notes

One standard-library parser that turns a paper into page/block-addressable
structure instead of a flat wall of text. Built for the reading-01 case
(`product-arena-08-3027d350`).

## Architecture

```
/input/case.json
      │
      ▼
find_inputs()                inline text → named paths → sibling documents
      │
      ▼
pdf_pages / docx_pages /     per-page text; optional layout backend first,
plain_pages                  stdlib PDF stream reader as the last resort
      │
      ▼
strip_furniture()            drop lines repeated at page top/bottom
order_columns()              recurring whitespace gap → left column then right
segment_page()               table / caption / heading / formula / footnote / paragraph
      │
      ▼
build_document()             pid, section path, caption→table binding, page stats
      │
      ▼
build_result()               full_text + markdown + qc + empty/no-text-layer report
      │
      ▼
/app/output/result.json      + every output_contract field + contract_notes
```

## Files

| File | Role |
| --- | --- |
| `SKILL.md` | trigger, runtime contract, workflow, schema, failure handling |
| `scripts/parse_doc.py` | parser + `--self-test` |
| `scripts/verify_contract.py` | generic case/result contract check (copied from shared) |
| `examples/minimal_example.md` | synthetic input/output example, clearly labelled |
| `environment/resources.yaml` | bundled files and expected runtime paths |

## Dependencies

- Python 3.9+.
- Standard library: `argparse`, `hashlib`, `html`, `json`, `re`, `shutil`,
  `subprocess`, `tempfile`, `zipfile`, `collections`, `pathlib`.
- Optional PDF backends if the image provides them: PyMuPDF, pdfplumber, pypdf,
  or the `pdftotext` binary. If none is present, the built-in stdlib reader
  decodes simple unencrypted PDF content streams; scanned PDFs are reported, not
  invented.

## How to run

```sh
python3 scripts/parse_doc.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
python3 scripts/parse_doc.py --self-test
```

The self-test writes only to a temporary directory. It checks:

1. aligned two-column text is re-ordered (left before right);
2. a synthetic page yields heading, caption, table and formula blocks;
3. the table has 3 columns / ≥3 rows and the formula keeps equation number `1`;
4. page and block ids are present and unique;
5. an empty input returns `unable` with a no-text-layer record;
6. every stated contract field is present and non-null.

## Design decisions

- **Ids before prose.** `pid = p{page}-b{block}` is stable across reruns of the
  same input, so a citation from a later step always points at one block.
- **No invented pages.** A text backend gives no coordinates; `bbox` stays null
  and `bbox_note` says so. A JATS `<p id>` is preserved as `pid` prefix data
  through the block text and source id.
- **Conservative layout.** Column detection needs a recurring gap and a
  non-table page; it would rather leave a page in source order than scramble it.
- **Honest gaps.** Empty pages, missing text layers, irregular table rows and
  uncaptioned tables are reported in `qc.human_review` and `uncertainty`.
- **Contract first.** Known contract names map to real sections; unknown names
  become explicit placeholders, never fabricated content.

## Limitations

- Reading order is a whitespace heuristic, not a learned layout model; complex
  three-column or wrapped-figure layouts may need page-level review.
- Scanned pages require OCR, which this Skill deliberately does not fake.
- Tables are reconstructed from text lines: merged cells are flattened and
  multi-row headers are kept as ordinary rows (flagged when widths differ).
- Formulas keep linearized text and equation numbers; symbol fidelity depends on
  the PDF font encoding.
- DOCX support covers paragraph text and tabs, not embedded images or footnotes.

## Maintenance

- Add a document extension in `find_inputs()` and a reader next to
  `plain_pages()`.
- Add a block rule in `classify_line()` only when it cannot break a normal
  paragraph.
- Re-run `--self-test` and then the contract verifier after any change.
