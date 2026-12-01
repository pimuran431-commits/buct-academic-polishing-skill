# Minimal example — SYNTHETIC, not an official case

> **Fabricated example.** The paper, numbers and authors below do not exist.
> This file only demonstrates the interface; it is not a contest case and not a
> formal output.

## Input

`/input/case.json`:

```json
{
  "case_id": "example-09",
  "text": "Title: A Toy Trial of Compound Q\n\nAbstract\nWe enrolled 120 adults. Compound Q reduced systolic pressure by 9 mmHg (p = 0.01), whereas placebo had no effect. In mice, compound Q did not change heart rate.\n\nDiscussion\nThis suggests that compound Q may act on vascular tone.",
  "output_contract": {
    "nanopublications": "one record per assertion",
    "assertions": "flat assertion list",
    "evidence": "bound quotes",
    "quality": "rule checks"
  }
}
```

## Call

```sh
python3 scripts/nanopub.py --case /input/case.json \
    --out /app/output/result.json --work /app/work
python3 scripts/verify_contract.py --case /input/case.json \
    --result /app/output/result.json
```

## Illustrative output (excerpt, abridged)

```json
{
  "case_id": "example-09",
  "status": "success",
  "paper": {
    "title": "A Toy Trial of Compound Q",
    "authors": "not_reported",
    "year": "not_reported",
    "doi": "not_reported",
    "journal": "not_reported"
  },
  "nanopublications": [
    {
      "id": "np:A002",
      "pubinfo": {"version": "0.1", "creator": "nanopub-rule-extractor",
                  "created": "2026-01-01T00:00:00Z"},
      "assertion": {
        "text": "Compound Q reduced systolic pressure by 9 mmHg (p = 0.01)",
        "subject": "Compound Q",
        "predicate": "decreases",
        "object": "systolic pressure by 9 mmHg (p = 0.01)",
        "polarity": "positive",
        "qualifiers": [
          {"type": "p_value", "text": "p = 0.01", "present_in_assertion": true},
          {"type": "effect_size", "text": "9 mmHg", "present_in_assertion": true}
        ]
      },
      "provenance": {
        "source_file": "inline",
        "page": 1,
        "paragraph_id": "P001-03",
        "section": "Abstract",
        "anchor": "p.1/P001-03",
        "quote": "Compound Q reduced systolic pressure by 9 mmHg (p = 0.01)",
        "char_start": 15,
        "char_end": 71,
        "evidence_type": "direct",
        "method": "sentence-split + clause-split + relation-map v0.1"
      },
      "publication": {
        "paper_title": "A Toy Trial of Compound Q",
        "doi": "not_reported",
        "year": "not_reported",
        "authors": "not_reported"
      }
    },
    {
      "id": "np:A003",
      "assertion": {
        "text": "placebo had no effect.",
        "subject": "placebo",
        "predicate": "no_effect",
        "object": "no effect",
        "polarity": "negative",
        "qualifiers": []
      },
      "provenance": {
        "page": 1,
        "paragraph_id": "P001-03",
        "anchor": "p.1/P001-03",
        "quote": "placebo had no effect.",
        "char_start": 91,
        "char_end": 113,
        "evidence_type": "direct"
      }
    }
  ],
  "assertions": [
    {
      "assertion_id": "A004",
      "text": "In mice, compound Q did not change heart rate.",
      "sentence": "In mice, compound Q did not change heart rate.",
      "subject": "compound Q",
      "predicate": "no_effect",
      "object": "heart rate",
      "polarity": "negative",
      "qualifiers": [{"type": "population", "text": "In mice", "present_in_assertion": true}],
      "evidence": {
        "quote": "In mice, compound Q did not change heart rate.",
        "page": 1,
        "paragraph_id": "P001-03",
        "section": "Abstract",
        "anchor": "p.1/P001-03",
        "char_start": 114,
        "char_end": 160,
        "evidence_type": "direct"
      },
      "checks": {"evidence_span_found": true, "issues": [],
                 "error_count": 0, "warning_count": 0},
      "confidence": 0.85,
      "confidence_basis": ["verb mapped to controlled relation vocabulary",
                            "subject and object isolated from clause",
                            "evidence quote verified in source paragraph"],
      "review_status": "machine_checked"
    }
  ],
  "quality_report": {
    "assertions_total": 5,
    "assertions_with_evidence": 5,
    "needs_human_review": 0,
    "error_count": 0,
    "warning_count": 0,
    "duplicates_removed": 0,
    "issues": []
  },
  "controlled_vocabulary": {
    "decreases": "subject lowers / inhibits object",
    "no_effect": "no effect / no difference was reported",
    "acts_on": "subject acts on / targets object",
    "related_to": "weak/default relation; human review required"
  },
  "sources": [{"kind": "inline", "label": "inline:text", "pages": 1}],
  "trig_preview": "@prefix np: <http://www.nanopub.org/nschema#> .\n<https://example.org/nanopub/np-A002> np:hasAssertion <https://example.org/nanopub/np-A002#assertion> .\n<https://example.org/nanopub/np-A002#assertion> {\n  _:a a np:Assertion ;\n     rdfs:label \"Compound Q reduced systolic pressure by 9 mmHg (p = 0.01)\" .\n}",
  "uncertainty": [
    {"kind": "duplicates_removed", "count": 0,
     "detail": "identical subject/predicate/object triples were merged"}
  ],
  "changes": [{"action": "generated",
                "detail": "atomic assertions + evidence + provenance built by rule pass"}],
  "contract_notes": [
    {"field": "nanopublications", "mapping": "native"},
    {"field": "assertions", "mapping": "native"},
    {"field": "evidence", "mapping": "native"},
    {"field": "quality", "mapping": "alias:quality_report"}
  ]
}
```

## What to look at

- `assertion` is a single clause, not a paragraph; `A003` and `A004` keep
  **negative** results instead of dropping them. The run also exports
  `A001` (`uses`, this study enrolled 120 adults) and `A005` (`acts_on`,
  compound Q may act on vascular tone).
- `evidence.anchor` and `char_start/char_end` locate the exact substring.
- `provenance` chains assertion → quote → paragraph → page → paper → file hash.
- `quality_report` separates errors from warnings; warnings do not block export.
- `contract_notes` shows how the case's contract names were satisfied.
