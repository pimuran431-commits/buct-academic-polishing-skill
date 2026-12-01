---
name: literature-knowledge-graph
description: Build an evidence-bound literature knowledge graph from the papers supplied in /input, extracting researchers, materials, methods, tasks, metrics and conclusions as nodes, cue-grounded relations as directed edges, with per-paper source_id, paragraph_id and verbatim quotes; align aliases conservatively, log cross-paper merge candidates and conflicts, and execute at least three graph queries. Use when two or more papers must be turned into a queryable, reviewable graph rather than a prose summary.
---

# Literature Knowledge Graph (Evidence-Bound)

Turns the papers in a case into a small graph whose every node and edge can be
traced back to a paper, a paragraph id and a verbatim quote. It is deliberately
conservative: only relations with a cue phrase and two grounded endpoints become
edges, and identical labels in two papers are **not** merged unless identity is
proved.

## Runtime contract

| Item | Path |
| --- | --- |
| Case input | `/input/case.json` (plus `task.md` and material files under `/input`) |
| Work area | `/app/work` |
| Final output | `/app/output/result.json` |
| Skill root | the directory containing this `SKILL.md` |

```sh
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"
```

## Quick start

```sh
python3 "$SKILL_ROOT/scripts/kg_build.py" --case /input/case.json --out /app/output
python3 "$SKILL_ROOT/scripts/verify_contract.py" --case /input/case.json --result /app/output/result.json
```

`kg_build.py` reads the case, discovers materials, builds the graph and writes
`result.json`. The second command must pass.

## Workflow

### 1. Read the case, not the labels

Open `/input/case.json` and `task.md`. `kg_build.py` discovers material in this
order:

1. inline `materials` / `papers` / `corpus` arrays in the case;
2. file paths named anywhere in the case (`.json`, `.md`, `.txt`, `.xml`, `.html`);
3. sibling files in `/input` (manifest, `primary-material.json`,
   `secondary-material.json`, `material.json`).

`corpus-manifest.json` supplies DOI, authors, sha256 and license. The root
`doi`/`title`/`authors` of the case apply to the **first** paper only; they are
never copied onto the second paper.

### 2. Entity extraction

Rule-based, conservative, every entity keeps a quote:

| Type | How it is grounded |
| --- | --- |
| `researcher` | author list from the manifest; `X et al.` in text |
| `material` | curated material lexicon; chemical formulae whose elements all exist |
| `method` | curated method lexicon; `... model/network/method/algorithm/framework/assay` phrases |
| `task` | task lexicon (classification, segmentation, retrieval, ...) |
| `metric` | metric lexicon (accuracy, F1, AUC, RMSE, ...) |
| `conclusion` | verbatim clause after `we show/find/conclude/demonstrate/...` |

No entity is invented from world knowledge. If a term is not literally in the
paper, it does not become a node.

### 3. Relation extraction

A relation becomes an edge only when the sentence contains a cue and both ends
resolve to nodes in that same sentence:

| Type | Example cue |
| --- | --- |
| `uses` | use, employ, based on, 采用 |
| `outperforms` | outperform, better than, 优于 |
| `compared_with` | compared with, versus, 相比 |
| `supports` | support, consistent with, 支持 |
| `contradicts` | contradict, inconsistent with, 不一致 |
| `evaluated_on` | evaluated on, trained on, 测试于 |
| `reports_metric` | achieved, reached, 达到 (+ numeric value) |

Negation (`not`, `did not`, `failed to`) flips `outperforms`/`supports` into
`contradicts`. An antecedent such as “the model” may resolve to the previous
sentence's entity; such edges are marked `anaphora_resolved`. If an endpoint
cannot be grounded, the cue is counted in `unresolved_relations` and **no edge is
created**.

Each edge carries:

`id`, `type`, `head_id`, `head_text`, `tail_id`, `tail_text`, `direction`,
`condition`, `source_id`, `paragraph_id`, `quote`, `evidence_strength`,
`extraction_rule`.

### 4. Alias and cross-paper alignment

Within one paper, an acronym defined in the text (`Long Name (LN)`) is merged
into its long form and recorded in `merges`.

Across papers the default is **keep separate**:

- generic method/material/task terms (`random forest`, `graphene`, `accuracy`) are
  never merged just because the words match — same wording does not prove the
  same sample, model instance, dataset or condition;
- same surface form with different entity types is kept separate;
- a specific label (contains a digit/version/acronym) can become
  `merge_candidate`, always `review_required: true`; it is still not merged
  automatically.

Numeric results per paper are kept apart. `conflicts` records
`cross_paper_value_not_comparable` with each value, source and paragraph, and
`polarity_conflict` when the same pair is both supported and contradicted.

### 5. Queries

At least four queries are executed and stored in `queries`:

| id | Type | Purpose |
| --- | --- | --- |
| Q1 | `entity_neighborhood` | all edges around the best-connected node |
| Q2 | `relation_type` | the most frequent relation type with quotes |
| Q3 | `evidence_trace` | one edge back to source/paragraph/quote |
| Q4 | `cross_paper_identity` | whether two papers share one instance (often `answerable: false`) |

An unanswerable query is a valid result: it is reported with `answerable: false`
and a limitation, never filled with a guess.

## Output schema (`result.json`)

```json
{
  "case_id": "...",
  "status": "success | partial | unable",
  "task": "...",
  "corpus": [{"source_id": "doi:...", "doi": "...", "role": "primary"}],
  "graph": {"nodes": [], "edges": []},
  "nodes": [],
  "edges": [],
  "entity_types": [],
  "relation_types": [],
  "evidence": [{"kind": "edge", "edge_id": "e1", "source_id": "...", "paragraph_id": "...", "quote": "..."}],
  "queries": [{"query_id": "Q1", "question": "...", "executed": true, "answerable": true, "answer": [], "evidence": [], "limitation": null}],
  "query_results": [],
  "merges": [],
  "alias_merges": [],
  "conflicts": [],
  "stats": {},
  "summary": "...",
  "sources": [],
  "uncertainty": [],
  "changes": [],
  "qc": {},
  "output_contract": {},
  "contract_notes": []
}
```

`fill_contract()` copies every field named in the case `output_contract` to the
top level. Known names are mapped to their producer; an unknown name gets a
non-null `{"unmapped": true, ...}` placeholder and a line in `contract_notes`,
so the gap is visible instead of silent.

## Failure handling

| Situation | Action |
| --- | --- |
| No material file found | `status: unable`; empty graph; reason in `uncertainty` |
| Inline material plus duplicate file copies | duplicate papers/index files are skipped and logged |
| No entity matched | `status: partial`; suggests vocabulary or language outside the lexicon |
| Relation cue without two grounded endpoints | counted in `stats.unresolved_relation_cues`; no edge |
| Same label in two papers | `keep_separate` record with basis; never a silent merge |
| Conflicting numbers across papers | `cross_paper_value_not_comparable`; each value keeps its source |
| Unknown `output_contract` field | non-null placeholder + `contract_notes` entry |
| Budget nearly exhausted | the script runs in one pass and writes the result immediately |

## Limits

- Lexicon-driven: papers outside the covered English/Chinese scientific wording
  will yield fewer nodes; `unresolved_relation_cues` makes this visible.
- Paragraph ids come from the supplied JSON/JATS; PDF pages are never invented.
- No OCR, no image/figure understanding, no external database or network.
- Co-occurrence is not treated as a relation; only cue-grounded edges are built.
- Evaluator budget: 64 model requests, 900 s, 16384 tokens per response.
