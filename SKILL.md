---
name: academic-language-polishing
description: Polish academic English manuscripts sentence by sentence while preserving meaning, hedging strength, numbers, units, citations and cross-references, and produce a sentence-level review log with original/revised spans, change types and reasons plus a baseline comparison. Use when a manuscript or section needs grammar, syntax, terminology and register correction, or when every edit must be traceable and safe against silent meaning changes.
---

# Academic Language Polishing (Traceable, Sentence-Level)

A Skill for revising real academic text without "polishing away" the science:

- sentence-level before/after with stable `sid` / `pid`;
- every edit has a type, risk level and reason;
- numbers, units, citations, figure/table pointers and **hedging strength** are checked;
- terminology and abbreviations stay consistent across the whole manuscript;
- a baseline-vs-Skill comparison makes the gain inspectable;
- partial and uncertain edits are reported, not hidden.

## Runtime contract

| Item | Path |
| --- | --- |
| Case input | `/input/case.json` and `task.md` |
| Work area | `/app/work` |
| Final output | `/app/output/result.json` |
| Human-readable output | `/app/output/polished.md`, `sentence_changes.md`, `changes.json`, `qc.json` |
| Skill root | the directory containing this `SKILL.md` |

Resolve scripts against the skill root:

```sh
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"
```

## Quick start

```sh
# 1. extract paragraphs
python3 "$SKILL_ROOT/scripts/extract.py" --case /input/case.json --work /app/work

# 2. terminology skeleton + global audit
python3 "$SKILL_ROOT/scripts/glossary.py" --work /app/work --seed "$SKILL_ROOT/templates/glossary_seed.csv"
python3 "$SKILL_ROOT/scripts/terms.py" --work /app/work

# 3. revise paragraphs -> work/polished.jsonl (the Agent does this)
#    one JSON object per line: {"pid":"P001-03","revised":"...","notes":"...","uncertainty":"..."}

# 4. sentence-level diff, hedge check, fact-preservation checks
python3 "$SKILL_ROOT/scripts/polish.py" --work /app/work

# 5. optional but recommended: baseline comparison on the same input
#    put baseline revisions in work/baseline.jsonl
python3 "$SKILL_ROOT/scripts/compare.py" --work /app/work

# 6. assemble result.json + polished.md + sentence_changes.md
python3 "$SKILL_ROOT/scripts/assemble_polish.py" --case /input/case.json --work /app/work --out /app/output
```

## Workflow

### 1. Read the case

Open `/input/case.json` and `task.md`. Identify the source file(s), the target register
(journal article, grant, thesis), the citation style and the requested output contract.

### 2. Extract and audit terminology

Run `extract.py` to get `work/paragraphs.jsonl`. Run `glossary.py` and put the preferred
English form in the `term_zh` column for this task, then set `locked=1`. Run `terms.py` to
report variants, undefined abbreviations, glossary conflicts and mixed-language spans.

### 3. Revise in bounded batches

Write `work/polished.jsonl`, one object per `pid`. Follow the **minimal-edit principle**:
change only what is wrong; keep the author's sentence structure where it is already sound.

Revise for:

- grammar and syntax: agreement, tense, articles, prepositions, number, dangling modifiers;
- sentence flow: split overloaded sentences, fix punctuation, remove redundancy;
- academic register: replace colloquial or vague wording, keep the same claim strength;
- terminology: use the locked form for every term.

Do **not** change: numbers, units, p-values, citation markers, figure/table pointers,
reference numbers, or the strength of hedges. If a sentence is ambiguous, revise
conservatively and record it in `uncertainty`.

Batch 4-8 paragraphs per model request to stay inside 64 requests / 900 seconds.

### 4. Sentence-level diff and checks

`polish.py` splits each paragraph into sentences, aligns them, and writes
`work/sentences.jsonl` plus `work/changes.jsonl`. Each change has:

`sid`, `pid`, `original`, `revised`, `change_type`, `risk`, `reason`.

It also checks:

- numbers / units / citations / negation unchanged;
- **hedging strength** not strengthened or weakened (`may` -> `proves` is flagged);
- LaTeX / Markdown protected spans survive;
- locked terminology not drifted;
- mixed-language spans reported.

### 5. Baseline comparison (gain evidence)

Put a baseline revision in `work/baseline.jsonl` (same `pid` keys) and run
`compare.py`. It reports numbers / units / citations / hedge / terminology preservation for
baseline and Skill, plus the delta. The table is illustrative and reproducible; it is not a
formal benchmark score. If no baseline is provided, only the Skill metrics are reported.

### 6. Assemble

`assemble_polish.py` writes `result.json` with `polished_text`, `polished_paragraphs`,
`sentence_changes`, `changes`, `hedge_report`, `term_report`, `comparison`, `fact_map`,
`qc`, `sources`, `uncertainty`, `status`, and maps the case `output_contract` fields.

## Editing rules

1. **Meaning first**: never strengthen or weaken a claim; keep hedges and quantifiers.
2. **Numbers safe**: copy every number, unit, p-value and CI verbatim.
3. **Citations safe**: keep `[12]`, `(Smith et al., 2020)`, `Fig. 3`, `Table 2`, `Eq. (1)`.
4. **LaTeX/Markdown safe**: do not edit inside `$...$`, `\cite{}`, `\ref{}`, code fences.
5. **Terminology locked**: same term, same form, whole manuscript; define abbreviations once.
6. **Minimal edit**: do not rewrite a correct sentence just to sound different.
7. **Traceable**: every sentence change has a type, risk and one-line reason.
8. **Uncertain stays uncertain**: mark it, do not smooth it over.

## Output schema (`result.json`)

```json
{
  "case_id": "...",
  "status": "success | partial | unable",
  "task": "...",
  "polished_text": "...",
  "polished_paragraphs": [],
  "sentence_changes": [
    {"sid": "P001-03-S02", "original": "...", "revised": "...", "change_type": "grammar", "risk": "low", "reason": "..."}
  ],
  "changes": [],
  "hedge_report": [{"pid": "P001-03", "verdict": "preserved", "source": {"strong": 0}}],
  "term_report": {"term_variants": [], "undefined_abbreviations": [], "glossary_conflicts": []},
  "comparison": {"baseline": {}, "skill": {}, "delta": {}},
  "fact_map": [{"pid": "P001-03", "evidence": "page 1, paragraph P001-03"}],
  "glossary": [],
  "qc": {"ok": true, "hard_failures": [], "soft_issues": [], "human_review": []},
  "sources": [],
  "uncertainty": [],
  "output_contract": {},
  "contract_notes": []
}
```

## Failure handling

| Situation | Action |
| --- | --- |
| No text layer | `status: partial`, list affected pages; use OCR tool if available |
| Missing revision for a pid | keep the original, report `missing_revision` |
| Number / citation changed | restore the original value; if intentional, mark `human_review` |
| Hedge strength changed | flag `hedge_strength_changed`; restore unless the case allows it |
| Protected LaTeX/Markdown span missing | restore it; report `protected_span_missing` |
| Term drift / undefined abbreviation | report; use the locked form |
| Mixed language / term conflict | report; do not silently normalize |
| Budget nearly exhausted | run `assemble_polish.py` immediately and save a partial result |

## Limits

- At most 50 UTF-8 text files, 500 KB each, 2 MB total; no symlinks.
- No network access required.
- Evaluator budget: 64 model requests, 900 seconds, 16384 tokens per response.
