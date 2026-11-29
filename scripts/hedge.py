#!/usr/bin/env python3
"""Hedge / claim-strength lexicons and comparison.

The goal is to catch silent strengthening or weakening during polishing:
  "may be associated with" -> "proves" is a strengthening error;
  "demonstrates" -> "may suggest" is a weakening error.
"""

from __future__ import annotations

import re

STRONG = [
    r"proves?", r"proved", r"proven",
    r"demonstrates?", r"demonstrated",
    r"shows?", r"showed", r"shown",
    r"establishes?", r"established",
    r"confirms?", r"confirmed",
    r"causes?", r"caused",
    r"leads? to", r"led to",
    r"results? in", r"resulted in",
    r"reveals?", r"revealed",
]

MODERATE = [
    r"suggests?", r"suggested",
    r"indicates?", r"indicated",
    r"is associated with", r"was associated with", r"are associated with", r"were associated with",
    r"associates? with", r"associated with",
    r"correlates? with", r"correlated with",
    r"is linked to", r"was linked to", r"are linked to", r"were linked to",
    r"may", r"might", r"could", r"can",
    r"likely", r"probably",
    r"appears? to", r"seems? to",
    r"tends? to",
    r"is consistent with", r"was consistent with",
]

WEAK = [
    r"possibly", r"potentially",
    r"unclear", r"uncertain", r"inconclusive",
    r"may not", r"might not", r"cannot", r"can not",
    r"cannot rule out", r"could not rule out",
    r"no evidence", r"not known", r"remains? unclear",
    r"is not clear", r"was not clear",
]

COMPILED = {
    "strong": [re.compile(r"\b" + p + r"\b", re.IGNORECASE) for p in STRONG],
    "moderate": [re.compile(r"\b" + p + r"\b", re.IGNORECASE) for p in MODERATE],
    "weak": [re.compile(r"\b" + p + r"\b", re.IGNORECASE) for p in WEAK],
}


def profile(text: str) -> dict:
    counts = {}
    terms = []
    for level, patterns in COMPILED.items():
        total = 0
        for pattern in patterns:
            found = pattern.findall(text)
            if found:
                total += len(found)
                terms.extend(f"{level}:{item}" for item in found)
        counts[level] = total
    return {"counts": counts, "terms": terms}


def direction(source: str, revised: str) -> dict:
    src = profile(source)
    dst = profile(revised)
    src_s, dst_s = src["counts"], dst["counts"]
    if dst_s["strong"] > src_s["strong"] and (
        dst_s["moderate"] < src_s["moderate"] or dst_s["weak"] < src_s["weak"]
    ):
        verdict = "strengthened"
    elif dst_s["strong"] < src_s["strong"] or (
        dst_s["moderate"] < src_s["moderate"] and src_s["moderate"] > 0
    ):
        verdict = "weakened"
    elif dst_s == src_s:
        verdict = "preserved"
    else:
        verdict = "changed"
    return {
        "verdict": verdict,
        "source": src_s,
        "revised": dst_s,
        "source_terms": src["terms"][:20],
        "revised_terms": dst["terms"][:20],
    }
