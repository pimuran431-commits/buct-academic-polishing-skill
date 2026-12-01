# Minimal example (synthetic, not a formal case answer)

> **This is an illustrative example with invented content.** It is not one of the
> organizer's fixed cases and must not be used as a prepared answer.

## Input

`/input/case.json`:

```json
{
  "case_id": "example-parse-001",
  "document": "paper.md",
  "output_contract": {
    "pages": "page list",
    "tables": "table list",
    "formulas": "formula list",
    "structure": "section hierarchy",
    "no_text_layer": "scan report"
  }
}
```

`/input/paper.md` (excerpt):

```markdown
# Example Paper

## 1 Introduction
We used a synthetic sample of 120 cases. The study asks whether a second model helps.

## 2 Methods
All samples were split into training and test sets.

Table 1: Synthetic baseline
Model | Accuracy | F1
BERT | 0.91 | 0.88
SVM | 0.84 | 0.80

Accuracy = (TP + TN) / N    (1)

## 3 Results
The model achieved an accuracy of 0.91.
```

## Command

```sh
python3 scripts/parse_doc.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## Illustrative output (excerpt, abbreviated)

```json
{
  "case_id": "example-parse-001",
  "status": "success",
  "pages": [
    {"source_id": "src:paper", "page": 1, "chars": 412, "blocks": 9,
     "two_column": false, "empty": false}
  ],
  "blocks": [
    {"pid": "p001-b001", "page": 1, "type": "heading", "level": 0,
     "text": "Example Paper", "section": "Example Paper"},
    {"pid": "p001-b003", "page": 1, "type": "paragraph",
     "text": "We used a synthetic sample of 120 cases.", "section": "Example Paper > 1 Introduction"},
    {"pid": "p001-b006", "page": 1, "type": "table",
     "text": "Model | Accuracy | F1\nBERT | 0.91 | 0.88\nSVM | 0.84 | 0.80"}
  ],
  "tables": [
    {"pid": "p001-b006", "n_rows": 3, "n_cols": 3,
     "rows": [["Model", "Accuracy", "F1"], ["BERT", "0.91", "0.88"], ["SVM", "0.84", "0.80"]],
     "caption_pid": "p001-b005", "irregular_rows": []}
  ],
  "formulas": [
    {"pid": "p001-b007", "raw": "Accuracy = (TP + TN) / N    (1)", "eq_no": "1"}
  ],
  "captions": [
    {"pid": "p001-b005", "kind": "table", "number": "1", "text": "Table 1: Synthetic baseline"}
  ],
  "structure": {"sections": [
    {"pid": "p001-b001", "level": 0, "title": "Example Paper"},
    {"pid": "p001-b002", "level": 2, "title": "1 Introduction"}
  ]},
  "empty_pages": [],
  "no_text_layer": {"detected": false, "pages": [], "ratio": 0.0},
  "qc": {"every_block_has_pid": true, "unique_pids": true,
         "irregular_tables": [], "tables_without_caption": []}
}
```

## What the example demonstrates

1. Every block has a `pid`, a page and a section path, so it can be cited.
2. A caption is a separate block and is bound to its table (`caption_pid`).
3. Table cells are structured rows, not a paragraph that "looks like" a table.
4. The formula keeps its linearized text and equation number `(1)`.
5. `pages`, `tables`, `formulas`, `structure`, `no_text_layer` appear at the top
   level because they are named in `output_contract`.
6. A scanned PDF would set `status: "partial"`, list pages in
   `no_text_layer.pages`, and add an OCR recommendation — it would not invent
   text.

Real fixed cases are supplied by the platform; run the same two commands on each.
