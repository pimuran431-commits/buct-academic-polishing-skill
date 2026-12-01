# Nanopublication Assertions — README

## What it does

Convert one research paper into **atomic, evidence-bound assertions** and export
them as nanopublication-style JSON records. Each record answers four questions:

1. What exactly is claimed? (`assertion`: subject, predicate, object, polarity,
   qualifiers)
2. Where is it claimed? (`provenance`: page, paragraph id, section, anchor)
3. What is the smallest supporting text? (`quote` with exact character offsets)
4. Which paper and file version? (`publication` + sha256 of the input file)

## Architecture

```
/input/case.json
      │
      ├─ input discovery (file keys / inline text / path scan)
      ├─ extraction: pdf | docx | txt/md → paragraphs with page + section
      ├─ sentence split (abbreviation guarded)
      ├─ clause split (;, whereas, but, that, ，但 …)
      ├─ relation map → controlled vocabulary; subject/object/polarity/qualifiers
      ├─ evidence binding + exact span check
      ├─ quality checks → errors/warnings, review status, confidence
      └─ /app/output/result.json
         /app/work/assertions.jsonl, /app/work/nanopubs.trig
```

Standard library only. PDF support uses an optional backend already present in
the image.

## Files

| Path | Role |
| --- | --- |
| `SKILL.md` | contract, workflow, relation vocabulary, checks, limits |
| `scripts/nanopub.py` | extraction, decomposition, evidence binding, export, self-test |
| `scripts/verify_contract.py` | independent `case_id` / `output_contract` check |
| `examples/minimal_example.md` | synthetic input and illustrative (non-official) output |
| `environment/resources.yaml` | resource list and runtime paths |

## Run

```sh
python3 scripts/nanopub.py --case /input/case.json \
    --out /app/output/result.json --work /app/work
python3 scripts/verify_contract.py --case /input/case.json \
    --result /app/output/result.json
```

Self-tests (synthetic, no `/input` or `/app/output` access):

```sh
python3 scripts/nanopub.py --self-test
python3 scripts/verify_contract.py --self-test
```

## Dependencies and versions

- Python >= 3.9, standard library only (`re`, `json`, `hashlib`, `zipfile`, ...).
- Optional PDF backends, in priority order: PyMuPDF (`fitz`), `pdfplumber`,
  `pypdf`, `pdftotext`. If absent, PDF input is reported as an error and the run
  is `unable` unless inline text is supplied.
- No network access.

## Method notes

- **Granularity rule:** a clause becomes an assertion when it contains a verb in
  the controlled vocabulary and at least 4 Latin words or 6 CJK characters.
  Reporting shells such as "We found" are dropped; the embedded claim
  ("treatment A decreased …") is kept.
- **Null results are assertions.** "treatment B had no effect" maps to
  `no_effect` with `polarity: negative`; it is not discarded.
- **Hedging is preserved** either in the assertion text or as an `epistemic`
  qualifier when a reporting clause such as "This suggests that …" is removed.
- **Evidence minimality:** the clause is used, unless it is shorter than 30
  characters, in which case the whole sentence is used so that population,
  condition or timepoint is not lost.
- **Deduplication:** identical `(subject, predicate, object)` triples are merged;
  the count is reported in `quality_report.duplicates_removed`.
- **Confidence** is a transparent heuristic (0.1–0.9) from subject/object
  isolation, relation specificity, evidence verification and qualifier
  retention, minus check penalties. `confidence_basis` lists the reasons.

## Field dictionary (assertion record)

| Field | Definition |
| --- | --- |
| `assertion_id` | stable id within the run (`A001`) |
| `text` | the atomic claim as written in the clause |
| `sentence` | full source sentence, for context |
| `subject` | surface span before the relation verb |
| `predicate` | controlled relation token |
| `object` | surface span after the relation verb |
| `polarity` | `positive` / `negative` (negation cues in the clause) |
| `qualifiers` | sample size, p-value, effect size, population, setting, timepoint, comparison, context, epistemic hedge |
| `evidence.quote` | minimal supporting text |
| `evidence.char_start/char_end` | exact offsets in the anchored paragraph |
| `evidence.anchor` | `p.<page>/<pid>` |
| `evidence.evidence_type` | `direct` or `inferred` |
| `checks.issues` | rule-check findings with severity |
| `review_status` | `machine_checked` or `needs_human_review` |

## Failure handling

No input, missing PDF backend, no assertions, evidence errors and runtime
exceptions all produce a written `result.json` with a clear `status` and
`reason`. Warnings do not block a result; they remain attached to the affected
assertion. Nothing is invented to fill a missing field.

## Limitations

- Surface-level subject/object spans; no entity linking or coreference.
- Lexical relation mapping; direction and causation must be reviewed.
- Claims supported only by figures/tables are not extracted unless the caption
  text contains a claim.
- Two-column PDFs and equations may break reading order; check `extraction`.
- TriG preview uses local relation tokens, not published ontology IRIs.
- A human must approve `needs_human_review` records before publication.

## Maintenance

`schema_version` is in `SCHEMA_VERSION`. To extend, add a relation to
`RELATIONS` (order matters), a qualifier to `QUALIFIERS`, or a check in
`check_assertion`; keep `--self-test` and the contract check green.
