"""Deterministic, file-backed clinical knowledge base used by the agent's tools.

Everything here is illustrative demo content (see the ``_note`` fields in the
JSON files). It is intentionally small, transparent and versionable so that the
agent's diagnoses and medication choices are anchored to a fixed reference and
therefore reproducible across runs.
"""

from __future__ import annotations

import difflib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

_HERE = Path(__file__).parent


@lru_cache(maxsize=1)
def conditions() -> list[dict[str, Any]]:
    return json.loads((_HERE / "conditions.json").read_text())["conditions"]


@lru_cache(maxsize=1)
def drug_db() -> dict[str, Any]:
    return json.loads((_HERE / "drugs.json").read_text())


@lru_cache(maxsize=1)
def drugs_by_name() -> dict[str, dict[str, Any]]:
    return {d["name"]: d for d in drug_db()["drugs"]}


def _norm(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"\s*/\s*", "-", text)  # amoxicillin / clavulanate -> amoxicillin-clavulanate
    text = re.sub(r"[^a-z0-9\-\. ]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


@lru_cache(maxsize=1)
def _drug_alias_index() -> dict[str, str]:
    idx: dict[str, str] = {}
    for d in drug_db()["drugs"]:
        idx[_norm(d["name"])] = d["name"]
        for a in d.get("aliases", []):
            idx[_norm(a)] = d["name"]
    return idx


def normalize_drug_name(raw: str) -> Optional[str]:
    """Map a free-text drug mention (brand, alias, with dose text) to a canonical name.

    Returns None if the drug is not in the demo formulary.
    """
    if not raw:
        return None
    n = _norm(raw)
    idx = _drug_alias_index()
    if n in idx:
        return idx[n]
    # Strip dose/route/frequency words: "amoxicillin 1 g PO TID" -> "amoxicillin"
    tokens = n.split()
    for k in range(len(tokens), 0, -1):
        cand = " ".join(tokens[:k])
        if cand in idx:
            return idx[cand]
    # Longest alias contained in the string (handles "amoxicillin-clavulanate 875 mg")
    best = None
    for alias, canon in idx.items():
        if len(alias) >= 4 and re.search(rf"(^|[^a-z]){re.escape(alias)}([^a-z]|$)", n):
            if best is None or len(alias) > len(best[0]):
                best = (alias, canon)
    if best:
        return best[1]
    # Fuzzy fallback for typos (high cutoff to stay conservative)
    close = difflib.get_close_matches(tokens[0] if tokens else n, list(idx.keys()), n=1, cutoff=0.9)
    return idx[close[0]] if close else None


def drug_groups(canonical: str) -> set[str]:
    groups = set()
    for g, members in drug_db()["allergy_groups"].items():
        if canonical in members:
            groups.add(g)
    d = drugs_by_name().get(canonical)
    if d and d.get("allergy_group"):
        groups.add(d["allergy_group"])
    return groups


def is_antibiotic(canonical: str) -> bool:
    d = drugs_by_name().get(canonical)
    return bool(d and "antibiotic" in d["class"])


def match_allergy_group(allergy_text: str) -> Optional[str]:
    n = _norm(allergy_text)
    for group, aliases in drug_db()["allergy_aliases"].items():
        for a in aliases:
            if re.search(rf"(^|[^a-z]){re.escape(_norm(a))}([^a-z]|$)", n):
                return group
    canon = normalize_drug_name(n)
    if canon:
        d = drugs_by_name()[canon]
        return d.get("allergy_group") or canon
    return None


def allergy_is_severe(allergy_text: str) -> bool:
    n = _norm(allergy_text)
    return any(k in n for k in drug_db()["severe_reaction_keywords"])


def detect_condition_flags(texts: list[str]) -> set[str]:
    flags = set()
    joined = " || ".join(_norm(t) for t in texts if t)
    for flag, aliases in drug_db()["condition_flags"].items():
        for a in aliases:
            if re.search(rf"(^|[^a-z0-9]){re.escape(_norm(a))}([^a-z0-9]|$)", joined):
                flags.add(flag)
                break
    return flags


def find_condition(query: str) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    """Return (best_match, top_candidates) for a condition name or ICD-10 code."""
    q = _norm(query)
    scored: list[tuple[float, dict[str, Any]]] = []
    for c in conditions():
        names = [c["name"], c["icd10"], c["key"].replace("_", " ")] + c.get("aliases", [])
        best = 0.0
        for nm in names:
            nn = _norm(nm)
            if not nn:
                continue
            if q == nn or q == _norm(c["icd10"]).lower():
                best = max(best, 1.0)
            elif nn in q or q in nn:
                best = max(best, 0.9 * min(len(nn), len(q)) / max(len(nn), len(q)) + 0.1)
            else:
                best = max(best, difflib.SequenceMatcher(None, q, nn).ratio() * 0.85)
        # ICD-10 prefix match (e.g. "J45" vs "J45.901")
        if re.fullmatch(r"[a-z]\d{2}(\.\d{1,3})?", q) and _norm(c["icd10"]).startswith(q):
            best = max(best, 0.95)
        scored.append((best, c))
    scored.sort(key=lambda x: (-x[0], x[1]["key"]))
    top = [{"key": c["key"], "name": c["name"], "icd10": c["icd10"], "match_score": round(s, 3)} for s, c in scored[:3]]
    best_score, best_c = scored[0]
    return (best_c if best_score >= 0.55 else None), top
