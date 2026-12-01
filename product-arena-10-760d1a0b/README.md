# Literature Knowledge Graph — implementation notes

A single-file, standard-library implementation of the `literature-knowledge-graph`
Skill. It builds a small, reviewable graph from the papers in the case input and
refuses to invent facts that are not in the text.

## Architecture

```
/input/case.json
      │
      ▼
load_papers()                inline materials → named files → /input siblings
      │                      corpus-manifest.json gives DOI/authors/license
      ▼
material_mentions()          lexicon + noun-phrase + chemical-formula + author + conclusion
      │                      each mention keeps source_id, paragraph_id, quote, char offset
      ▼
extract_relations()          cue phrase + two grounded endpoints → directed edge
      │                      negation flips polarity; anaphora is marked
      ▼
align_across_papers()        acronym merge inside a paper; keep-separate across papers
      │
find_conflicts()             numeric non-comparability + polarity conflicts
      │
run_queries()                Q1 neighborhood, Q2 relation type, Q3 evidence trace, Q4 identity
      │
      ▼
/app/output/result.json      + output_contract fields + contract_notes
```

## Files

| File | Role |
| --- | --- |
| `SKILL.md` | trigger, runtime contract, workflow, schema, failure handling |
| `scripts/kg_build.py` | the whole pipeline; `--self-test` included |
| `scripts/verify_contract.py` | generic case/result contract check (copied from shared) |
| `examples/minimal_example.md` | synthetic two-paper example, clearly labelled |
| `environment/resources.yaml` | bundled files and expected runtime paths |

## Dependencies

- Python 3.9+ (uses `from __future__ import annotations`).
- Standard library only: `argparse`, `hashlib`, `html`, `json`, `re`, `tempfile`,
  `collections`, `pathlib`. No pip install, no network.

## How to run

```sh
python3 scripts/kg_build.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
python3 scripts/kg_build.py --self-test
```

The self-test builds a synthetic two-paper corpus in a temporary directory,
asserts that at least five nodes and three edges are produced, that every edge has
a quote and paragraph id, that `random forest` across the two papers stays
`keep_separate`, and that contract fields are filled. It prints `"self_test":
"PASS"` and writes nothing to `/app/output`.

## Design decisions

- **No world knowledge.** Entity labels are substrings of the paper or the
  manifest author list. A conclusion node is a verbatim author clause, not a
  paraphrase.
- **No co-occurrence edges.** If a sentence has no cue, or the cue has fewer than
  two grounded endpoints, no edge is created; the count is reported in
  `stats.unresolved_relation_cues`.
- **Conservative alignment.** Cross-paper identical labels default to
  `keep_separate`; only specific labels (digits/versions/acronyms) become
  `merge_candidate`, and even those need human review.
- **Numbers stay per paper.** `conflicts` records every cross-paper metric value
  as `not_comparable` rather than pooling it.
- **Honest contract.** Every `output_contract` field is present and non-null. An
  unknown field is an explicit `unmapped` placeholder plus a `contract_notes`
  line, not a fabricated answer.

## Limitations

- The lexicons cover common materials-science and ML wording (English and some
  Chinese); other domains will extract fewer entities, not wrong ones.
- Relation direction is decided by surface position around the cue; the quote is
  always attached so a reviewer can check it.
- PDF input is not parsed here — this Skill expects paragraph-level text/JSON.
  For PDF layout parsing use the companion document-parsing Skill.
- `paragraph_id` is whatever the organizer supplied (JATS id). A PDF page number
  is never synthesized.
- No OCR, no figure/table image reading, no external citation lookup.

## Maintenance

- Extend `METHODS` / `MATERIALS` / `TASKS` / `METRICS` for a new domain.
- Add a cue to `RELATION_CUES` only if the direction is unambiguous.
- Re-run `--self-test` after any change; it is the regression gate.
