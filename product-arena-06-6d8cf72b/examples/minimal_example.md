# Minimal example — SYNTHETIC, not an official case

> **This is a fabricated example** used only to show the interface. It is not a
> contest case, not a real paper, and not a formal result.

## Input

`/input/case.json`:

```json
{
  "case_id": "example-06",
  "text": "Title: A Toy Study of Widget Latency\n\nAbstract\nWe asked whether widget therapy changes response latency in adults.\n\nMethods\nWe used a sample of 48 participants and measured latency in ms.\n\nResults\nWidget therapy decreased latency by 12 ms (p < 0.05).\n\nDiscussion\nA limitation is the small single-center sample.",
  "output_contract": {
    "paper_card": "structured card",
    "section_notes": "section-aligned notes",
    "evidence": "quotes and anchors"
  }
}
```

## Call

```sh
python3 scripts/paper_notes.py --case /input/case.json \
    --out /app/output/result.json --work /app/work
python3 scripts/verify_contract.py --case /input/case.json \
    --result /app/output/result.json
```

## Illustrative output (excerpt, abridged)

```json
{
  "case_id": "example-06",
  "status": "success",
  "paper": {
    "title": "A Toy Study of Widget Latency",
    "authors": "not_reported",
    "year": "not_reported",
    "doi": "not_reported",
    "journal": "not_reported"
  },
  "paper_card": {
    "research_question": {
      "value": "We asked whether widget therapy changes response latency in adults.",
      "note_ids": ["N001"],
      "anchor": "p.1/P001-03",
      "confidence": "medium",
      "status": "reported"
    },
    "data": {
      "value": "We used a sample of 48 participants and measured latency in ms.",
      "note_ids": ["N002"],
      "anchor": "p.1/P001-05",
      "confidence": "medium",
      "status": "reported"
    },
    "methods": {
      "value": "We used a sample of 48 participants and measured latency in ms.",
      "note_ids": ["N002"],
      "anchor": "p.1/P001-05",
      "confidence": "medium",
      "status": "reported"
    },
    "findings": {
      "value": "Widget therapy decreased latency by 12 ms (p < 0.05).",
      "note_ids": ["N003"],
      "anchor": "p.1/P001-07",
      "confidence": "high",
      "status": "reported"
    },
    "limitations": {
      "value": "A limitation is the small single-center sample.",
      "note_ids": ["N004"],
      "anchor": "p.1/P001-09",
      "confidence": "medium",
      "status": "reported"
    }
  },
  "section_notes": [
    {
      "section_id": "S02",
      "heading": "Methods",
      "role": "data and procedure",
      "page_start": 1,
      "page_end": 1,
      "paragraph_ids": ["P001-05"],
      "key_points": [
        {"text": "We used a sample of 48 participants and measured latency in ms.",
         "anchor": "p.1/P001-05", "note_id": "N002"}
      ],
      "paragraph_count": 1,
      "word_count": 63
    }
  ],
  "notes": [
    {
      "note_id": "N003",
      "field": "findings",
      "fields": ["findings"],
      "text": "Widget therapy decreased latency by 12 ms (p < 0.05).",
      "quote": "Widget therapy decreased latency by 12 ms (p < 0.05).",
      "anchor": "p.1/P001-07",
      "page": 1,
      "paragraph_id": "P001-07",
      "section": "Results",
      "section_id": "S03",
      "char_start": 0,
      "char_end": 53,
      "confidence": "high",
      "machine_checks": {
        "quote_in_source": true,
        "char_span_exact": true,
        "page_matches": true
      }
    }
  ],
  "qc": {
    "quotes_total": 4,
    "quotes_verified": 4,
    "all_quotes_verified": true,
    "sections_detected": true,
    "card_fields_reported": 5,
    "card_fields_total": 5
  },
  "sources": [{"kind": "inline", "label": "inline:text", "pages": 1}],
  "uncertainty": [],
  "changes": [{"action": "generated", "detail": "paper card + section notes built by deterministic rule pass",
               "review": "verify each quote against its anchor before reuse"}],
  "contract_notes": [
    {"field": "paper_card", "mapping": "native"},
    {"field": "section_notes", "mapping": "native"},
    {"field": "evidence", "mapping": "alias:anchors"}
  ]
}
```

## What to look at

- `anchor` values are page/paragraph locators, not a blank "source".
- `note_ids` in the card point to the exact notes that support it.
- `qc.all_quotes_verified` is a machine check, not a claim by the model.
- `not_reported` in `paper.authors` shows how missing metadata is handled:
  it is reported as missing, not guessed.
