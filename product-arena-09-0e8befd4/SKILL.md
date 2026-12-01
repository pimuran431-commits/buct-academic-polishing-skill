---
name: nanopub-assertions
description: Decompose research-paper sentences into atomic, checkable assertions and export each as a nanopublication record with a controlled relation, subject, object, polarity, scope qualifiers, a minimal evidence quote and a page/paragraph provenance chain. Use when claims must be machine-readable, individually verifiable, traceable to exact source text, or exported for downstream curation and comparison.
---

# Nanopublication Assertions (Evidence-Bound)

Turn one paper into a list of claims that can each be judged true or false on
their own, with the smallest supporting quote and a full provenance chain.

Design choices:

- **拆得细** — one clause = one assertion; compound sentences are split at
  `;`, `whereas`, `but`, `that`, `，但` and similar connectors.
- **对得上** — every assertion carries a `quote`, `page`, `paragraph_id`,
  `char_start`, `char_end`; the script re-checks the span exactly.
- **追得回** — `provenance` links assertion → evidence → paragraph → file hash
  → paper title/DOI/year.
- **读得懂** — a fixed JSON schema plus a non-normative TriG preview.

## Runtime contract

| Item | Path |
| --- | --- |
| Case input | `/input/case.json` |
| Work area | `/app/work` |
| Final output | `/app/output/result.json` |
| Side outputs | `/app/work/assertions.jsonl`, `/app/work/nanopubs.trig` |
| Skill root | directory containing this `SKILL.md` |

```sh
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"
```

## Quick start

```sh
python3 "$SKILL_ROOT/scripts/nanopub.py" \
  --case /input/case.json \
  --out /app/output/result.json \
  --work /app/work

python3 "$SKILL_ROOT/scripts/verify_contract.py" \
  --case /input/case.json \
  --result /app/output/result.json
```

Self-checks:

```sh
python3 "$SKILL_ROOT/scripts/nanopub.py" --self-test
python3 "$SKILL_ROOT/scripts/verify_contract.py" --self-test
```

## Workflow

1. **Read the case.** Text comes from `input_files` / `inputs` / `files` /
   `source` / `document` / `pdf` / `paper` / `path`, inline `text` / `content`,
   or any `.pdf/.txt/.md/.docx` string. Labels are never trusted over content.
2. **Extract with anchors.** Paragraphs get `pid`, page, section, type.
   PDF text uses an optional installed backend.
3. **Decompose.** Sentences are split with abbreviation guards; clauses are
   kept only when they contain a mapped relation and enough content
   (4 Latin words or 6 CJK characters).
4. **Bind evidence.** `quote` is the clause, or the full sentence when the
   clause is shorter than 30 characters (so conditions are not lost).
   `char_start`/`char_end` are recomputed and checked.
5. **Map the relation.** First match in the controlled vocabulary wins;
   unmatched claims get `related_to` and `needs_human_review`.
6. **Check quality.** Rule checks produce errors and warnings (below). Only
   errors make `status: partial`; warnings stay visible per assertion.
7. **Optional agent pass (bounded).** The agent may add, split or correct
   assertions — but each must keep a verbatim `quote` that exists in the
   anchored paragraph, and the run must end with `verify_contract.py`.

## Output schema (result.json)

| Field | Type | Meaning |
| --- | --- | --- |
| `case_id` | str | from `case_id` / `caseId` / `id` |
| `status` | `success\|partial\|unable` | `partial` on evidence errors or no assertions |
| `paper` | object | `title, authors, year, doi, journal` (`not_reported` if absent) |
| `nanopublications` | list | `id, pubinfo, assertion, provenance, publication` |
| `assertions` | list | flat records: `assertion_id, text, sentence, subject, predicate, object, polarity, qualifiers, evidence, checks, confidence, confidence_basis, review_status` |
| `assertion_count` | int | number of exported assertions |
| `evidence` | list | one bound evidence record per assertion |
| `controlled_vocabulary` | object | relation token → definition |
| `quality_report` | object | `assertions_total, assertions_with_evidence, needs_human_review, error_count, warning_count, duplicates_removed, issues` |
| `sources` | list | files / inline text with sha256, pages, backend |
| `extraction` | object | backends, hashes, page/paragraph counts, empty pages, errors |
| `trig_preview` | str | non-normative TriG rendering (relation tokens are local) |
| `uncertainty` | list | gaps, review counts, OCR needs, duplicates |
| `changes` | list | what the rule pass produced |
| `contract_notes` | list | how each `output_contract` field was mapped |

Anonymous contract fields are filled natively, then by documented alias
(`claims` → `assertions`, `nanopubs` → `nanopublications`, `qc` →
`quality_report`, ...), then by a non-null `best_effort` object.
`contract_notes` records which route was used.

### Controlled relation vocabulary

`decreases`, `increases`, `causes`, `associated_with`, `predicts`,
`measured_as`, `reports`, `uses`, `is_a`, `differs_from`, `acts_on`,
`no_effect`, `related_to` (placeholder, human review required).

The mapping is intentionally small and local: it is a normalisation aid, not an
ontology claim. Relation direction is `subject → predicate → object` as written
in the source clause.

### Quality checks

| Check | Severity | Meaning |
| --- | --- | --- |
| `evidence_span_not_found` | error | quote is not a substring of the anchored paragraph |
| `char_span_mismatch` | warning | offsets do not land exactly on the quote |
| `missing_subject` / `missing_object` | warning | clause could not be split at the verb |
| `relation_default` | warning | no vocabulary match; relation is a placeholder |
| `number_outside_evidence` | warning | a number in the assertion is outside the evidence quote |
| `hedge_dropped` | warning | source hedging is missing and not kept as a qualifier |
| `overbroad_quantifier` | warning | `all/always/never` added but absent from the source |
| `polarity_may_be_lost` | warning | negation detected but not carried |

Warnings never block export; they tell a reviewer where to look.

## Failure handling

| Situation | Behaviour |
| --- | --- |
| No readable input | `status: unable`, `reason: no_readable_input`, empty lists, written result |
| No PDF backend | file error recorded; `unable` unless inline text exists |
| Empty / scanned pages | listed in `extraction.empty_pages`, `uncertainty.kind = empty_pages` |
| No assertions | `status: partial`, `reason: no_assertions_extracted`, no invented claims |
| Evidence check error | `status: partial`, `reason: evidence_check_failed` |
| Unknown contract field | non-null `best_effort` object + `contract_notes` |
| Runtime exception | `status: unable`, `reason: runtime_error`; failure result still written |

## Limits

- Rule-based decomposition favours precision: it can split a multi-claim
  sentence imperfectly and will miss claims without a mapped verb.
- Subject/object are surface spans, not entity-resolved identifiers; coreference
  ("This", "the same group") needs human resolution.
- Evidence is textual; claims supported only by a figure or table need manual
  binding to the caption anchor.
- Relation direction is lexical, not logical; check `associated_with` and
  `is_a` before downstream use.
- TriG output is a preview with local relation tokens, not a formal
  nanopublication serialization with published ontology IRIs.

## Self-review (author's, fixed 4 questions)

1. **Input variants** — several file keys, inline text, multiple files,
   `.pdf/.docx/.txt/.md`, English and Chinese, unknown `output_contract` shapes
   are handled; the no-input path writes `unable`.
2. **False positives** — universal/hedge/negation checks are warnings, not
   blocks; a null result (`no effect`) is kept as a real assertion; ambiguous
   relations stay `related_to` with review status.
3. **Real gain** — clause-level atomicity plus exact evidence-span verification
   and a provenance chain; a prose summary cannot be checked item by item.
4. **CLI/contract consistency** — every command above exists in `--help`; the
   final step is `verify_contract.py`, checking `case_id` and all
   `output_contract` fields.
