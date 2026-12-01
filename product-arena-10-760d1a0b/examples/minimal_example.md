# Minimal example (synthetic, not a formal case answer)

> **This is an illustrative example built from invented text.** It is not one of
> the organizer's fixed cases and must not be used as a prepared answer.

## Input

`/input/case.json`:

```json
{
  "case_id": "example-kg-001",
  "doi": "10.0000/example.primary",
  "title": "Example primary paper",
  "authors": ["A. Example"],
  "output_contract": {"graph": "...", "queries": "...", "evidence": "...", "conflicts": "..."},
  "materials": [
    {
      "source_id": "S1",
      "doi": "10.0000/example.primary",
      "paragraphs": [
        {"paragraph_id": "JATS-S1-p1",
         "text": "We used the Random Forest model to classify graphene samples. The model achieved an accuracy of 94.2%."},
        {"paragraph_id": "JATS-S1-p2",
         "text": "Random Forest outperformed the SVM baseline under the same split."}
      ]
    },
    {
      "source_id": "S2",
      "doi": "10.0000/example.secondary",
      "paragraphs": [
        {"paragraph_id": "JATS-S2-p1",
         "text": "We used the Random Forest model to classify perovskite samples. Accuracy reached 91.0%."}
      ]
    }
  ]
}
```

## Command

```sh
python3 scripts/kg_build.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## Illustrative output (excerpt, abbreviated)

```json
{
  "case_id": "example-kg-001",
  "status": "success",
  "corpus": [
    {"source_id": "S1", "role": "primary", "paragraphs": 2},
    {"source_id": "S2", "role": "secondary", "paragraphs": 1}
  ],
  "nodes": [
    {"id": "n1", "label": "Random Forest", "type": "method", "source_id": "S1"},
    {"id": "n2", "label": "graphene", "type": "material", "source_id": "S1"},
    {"id": "n3", "label": "accuracy", "type": "metric", "source_id": "S1"}
  ],
  "edges": [
    {"id": "e1", "type": "uses", "head_text": "we (author, implicit subject)",
     "tail_text": "Random Forest", "source_id": "S1", "paragraph_id": "JATS-S1-p1",
     "quote": "We used the Random Forest model to classify graphene samples."},
    {"id": "e2", "type": "outperforms", "head_text": "Random Forest",
     "tail_text": "SVM", "source_id": "S1", "paragraph_id": "JATS-S1-p2",
     "quote": "Random Forest outperformed the SVM baseline under the same split."}
  ],
  "merges": [
    {"label": "Random Forest", "sources": ["S1", "S2"], "decision": "keep_separate",
     "basis": "generic method/material/task term; identical wording does not prove the same instance"}
  ],
  "conflicts": [
    {"kind": "cross_paper_value_not_comparable", "label": "accuracy",
     "values": [{"source_id": "S1", "value": "94.2%"}, {"source_id": "S2", "value": "91.0%"}],
     "resolution": "keep each value with its own paper; do not pool"}
  ],
  "queries": [
    {"query_id": "Q1", "executed": true, "answerable": true},
    {"query_id": "Q2", "executed": true, "answerable": true},
    {"query_id": "Q3", "executed": true, "answerable": true},
    {"query_id": "Q4", "executed": true, "answerable": false}
  ]
}
```

## What the example demonstrates

1. Every edge has `source_id`, `paragraph_id` and a verbatim `quote`.
2. The same method name in two papers is **not** merged; the reason is recorded.
3. The two accuracy numbers are kept apart, not averaged into one claim.
4. Q4 is answered with `answerable: false` — an honest gap, not a guess.
5. `graph`, `queries`, `evidence`, `conflicts` appear at top level because they
   are named in `output_contract`.

The real fixed cases are supplied by the platform; run the same two commands on
each of them.
