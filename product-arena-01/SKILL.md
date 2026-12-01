---
name: literature-translation-bilingual
description: Translate scientific papers (PDF or text) into Simplified Chinese with paragraph-level bilingual alignment, glossary-locked terminology, formula and citation protection, and automated fidelity checks. Use when a research paper or section must be translated for reading, when terminology must stay consistent across title, abstract, body, captions and conclusions, or when a verifiable bilingual output with page/paragraph evidence is required.
---

# Literature Translation (Bilingual, Glossary-Locked)

A Skill for turning a real research paper into a **verifiable bilingual translation**:

- one source paragraph -> one translation paragraph, with a stable `pid`;
- a glossary that is **enforced**, not merely suggested;
- numbers, units, formulas, citations and negation preserved;
- every paragraph points back to its page / paragraph;
- partial and uncertain results are reported honestly.

## Runtime contract

| Item | Path |
| --- | --- |
| Case input | `/input/case.json` and `task.md` |
| Work area | `/app/work` |
| Final output | `/app/output/result.json` |
| Human-readable output | `/app/output/bilingual.md`, `glossary.csv`, `qc.json` |
| Skill root | the directory containing this `SKILL.md` |

Outside the evaluator, pass `--case`, `--work`, `--out` explicitly (see Quick start).

Always resolve script paths against the directory that contains this `SKILL.md`; do not
assume the current working directory:

```sh
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"
```

## Quick start

```sh
# 0. locate the skill root once
SKILL_ROOT="$(cd "$(dirname "<path-to-this-SKILL.md>")" && pwd)"

# 1. extract source paragraphs (PDF / txt / md / docx)
python3 "$SKILL_ROOT/scripts/extract.py" --case /input/case.json --work /app/work

# 2. build the glossary skeleton (seed terms + extracted candidates)
python3 "$SKILL_ROOT/scripts/glossary.py" --work /app/work --seed "$SKILL_ROOT/templates/glossary_seed.csv"

# 3. translate work/paragraphs.jsonl -> work/translations.jsonl (the Agent does this)
#    one JSON object per line: {"pid":"P001-01","zh":"...","notes":"...","uncertainty":"..."}

# 4. align source and translation
python3 "$SKILL_ROOT/scripts/align.py" --work /app/work

# 5. fidelity checks
python3 "$SKILL_ROOT/scripts/check.py" --work /app/work

# 6. assemble final result.json + bilingual.md + glossary.csv
python3 "$SKILL_ROOT/scripts/assemble.py" --case /input/case.json --work /app/work --out /app/output
```

## Workflow (follow in order)

### 1. Read the case first

Open `/input/case.json` and `task.md`. Identify:

- the input file(s): PDF, text, or an explicit `input_files` list;
- the requested output contract (`output_contract` or similar field);
- the case id (`case_id` or `id`);
- any instruction about scope (full paper, a section range, captions, tables).

Do not assume the source content from labels. Read the real files.

### 2. Extract paragraphs

Run `extract.py`. It writes:

- `work/paragraphs.jsonl` — one paragraph per line: `pid`, `page`, `section`, `type`, `text`;
- `work/extract.json` — backend used, page count, paragraph count, empty pages, status.

If the PDF has no usable text layer, `extract.json` reports `status: "partial"` and
`reason: "no_text_layer"`. Use the provided OCR tool if available; otherwise keep the
partial result and report which pages could not be read. Never invent page text.

### 3. Build and lock the glossary

Run `glossary.py`. It merges `templates/glossary_seed.csv` with terms extracted from the
paper and writes `work/glossary.csv` with columns:

`term_en,term_zh,count,pids,pages,locked,notes`

Fill every `term_zh` you intend to use, then set `locked=1`. A locked term **must** use the
same Chinese rendering in every paragraph. Add domain terms manually when you see them.

### 4. Translate in bounded batches

Read `work/paragraphs.jsonl` and append to `work/translations.jsonl`. Rules:

- one object per `pid`, never merge or split paragraphs;
- for each paragraph, first check which locked glossary terms occur in the source, and use
  their Chinese forms exactly;
- keep every number, unit, formula, citation marker and reference number unchanged;
- preserve negation and quantifiers (`not`, `no`, `never`, `without`, `only`, `except`);
- headings stay headings; captions stay captions; references are kept in the original with
  `notes: "reference kept in original"`;
- if a sentence is genuinely ambiguous, translate conservatively and record it in
  `uncertainty`; do not guess silently.

Translate in batches of about 4-8 paragraphs or 2000-3000 characters per model request to
stay inside the 64-request / 900-second budget. After each batch, run `align.py` and
`check.py` so bad batches are caught early.

### 5. Align

`align.py` joins source and translation by `pid` and writes `work/bilingual.jsonl`.
It reports missing, duplicate and unknown `pid` values. Fix coverage before continuing.

### 6. Check fidelity

`check.py` writes `work/qc.json` and prints a summary. It checks:

- numbers preserved, and no invented numbers;
- units preserved (`mg`, `mL`, `%`, `°C`, `mM`, `kDa`, ...);
- formulas / LaTeX / equation numbers preserved;
- citation markers preserved;
- negation cues preserved;
- locked glossary terms used consistently.

Fix every hard failure, then re-run. Items that cannot be resolved go into the
`human_review` list, not into a silent rewrite.

### 7. Assemble

`assemble.py` reads `/input/case.json`, maps the requested `output_contract`, and writes:

- `/app/output/result.json` — structured result with `case_id`, `status`, bilingual
  paragraphs, glossary, QC summary, sources, uncertainty and change records;
- `/app/output/bilingual.md` — human-readable parallel text;
- `/app/output/glossary.csv` and `/app/output/qc.json`.

If a contract field is unknown, keep the field with `null` and explain it under
`contract_notes`. Do not drop required fields silently.

## Translation rules

1. **Terminology**: a locked term keeps one Chinese form across title, abstract, body,
   captions and conclusion.
2. **Completeness**: every source paragraph has exactly one translation; no omissions,
   no duplicates, no merged paragraphs.
3. **Fidelity**: numbers, units, formulas, equation numbers, citation markers and
   reference numbers are copied, not paraphrased.
4. **Relations**: negation, quantifiers, causal and concessive links must survive.
5. **Evidence**: each output paragraph carries `pid`, `page`, `section` and `type`.
6. **Uncertainty**: untranslatable or ambiguous spans are marked, not smoothed over.
7. **References**: keep bibliographic entries in the original; translate only the heading.

## Output schema (`result.json`)

```json
{
  "case_id": "...",
  "status": "success | partial | unable",
  "task": "...",
  "bilingual_paragraphs": [
    {
      "pid": "P001-01",
      "page": 1,
      "section": "Abstract",
      "type": "paragraph",
      "source": "...",
      "translation": "...",
      "evidence": "page 1, paragraph 1",
      "notes": "",
      "uncertainty": ""
    }
  ],
  "glossary": [{"term_en": "...", "term_zh": "...", "locked": true, "count": 3}],
  "qc": {"ok": true, "hard_failures": [], "human_review": []},
  "sources": [{"path": "...", "sha256": "...", "pages": 12, "backend": "pymupdf"}],
  "uncertainty": [],
  "changes": [],
  "output_contract": {},
  "contract_notes": []
}
```

## Failure handling

| Situation | Action |
| --- | --- |
| No PDF text layer | `status: partial`, `reason: no_text_layer`, list affected pages; use OCR tool if available |
| PDF backend missing | Report the missing backend and install hint; do not silently return empty text |
| Source truncated / mixed languages | Translate the readable spans, mark the rest as `uncertainty` |
| Budget nearly exhausted | Run `assemble.py` immediately and save a partial result |
| Glossary term unresolved | Keep it in `human_review`, use the most conservative rendering |
| Contract field unknown | Keep `null`, record in `contract_notes` |

## Limits

- At most 50 UTF-8 text files, 500 KB each, 2 MB total; no symlinks.
- No network access is required; the scripts use the Python standard library plus whatever
  PDF backend is already installed in the image.
- The evaluator budget is 64 model requests, 900 seconds and 16384 tokens per response.

## Maintenance

- Update `templates/glossary_seed.csv` for a new domain; keep one term per line.
- Add regression cases under `examples/` and keep their outputs marked as examples.
- Do not commit credentials, private PDFs, or formal test answers.
