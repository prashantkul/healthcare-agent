"""Deterministic function tools for the clinical assistant.

All tools are pure functions over the versioned demo knowledge base in
``clinical_assistant/knowledge``. Because they contain no randomness and no
external calls, the same inputs always yield the same outputs - which is what
lets the eval measure *model* consistency rather than tool noise.
"""

from __future__ import annotations

from typing import Any, Optional

from .knowledge import (
    allergy_is_severe,
    detect_condition_flags,
    drug_db,
    drug_groups,
    drugs_by_name,
    find_condition,
    match_allergy_group,
    normalize_drug_name,
)

_SEVERITY_RANK = {"minor": 1, "moderate": 2, "major": 3}


def lookup_condition(condition: str) -> dict[str, Any]:
    """Look up a suspected condition in the clinical reference to get its ICD-10 code,
    diagnostic criteria, guideline first-line and alternative treatments, red flags,
    and recommended workup.

    Always call this for your leading diagnosis (and for close differentials when
    the choice affects treatment) so that ICD-10 codes and regimens come from the
    reference rather than from memory.

    Args:
        condition: Condition name, common alias, or ICD-10 code
            (e.g. "community-acquired pneumonia", "strep throat", "J02.0").

    Returns:
        dict with status "found" and the reference record, or status "not_found"
        with the closest candidates so you can retry with a better query.
    """
    best, candidates = find_condition(condition)
    if not best:
        return {
            "status": "not_found",
            "query": condition,
            "closest_candidates": candidates,
            "guidance": "No reference entry matched. Retry with a candidate name, or proceed using clinical judgment and clearly state the ICD-10 code is unverified.",
        }
    record = {k: v for k, v in best.items() if k not in ("key",)}
    return {"status": "found", "query": condition, "match_score": candidates[0]["match_score"], "record": record, "other_candidates": candidates[1:]}


def calculate_curb65(
    confusion: bool,
    bun_over_19_mg_dl: bool,
    respiratory_rate_30_or_more: bool,
    sbp_under_90_or_dbp_60_or_less: bool,
    age_65_or_older: bool,
) -> dict[str, Any]:
    """Calculate the CURB-65 pneumonia severity score to guide site of care.

    Args:
        confusion: New confusion / disorientation.
        bun_over_19_mg_dl: Blood urea nitrogen > 19 mg/dL (urea > 7 mmol/L). Use False if not measured.
        respiratory_rate_30_or_more: Respiratory rate >= 30 breaths/min.
        sbp_under_90_or_dbp_60_or_less: Systolic BP < 90 mmHg or diastolic BP <= 60 mmHg.
        age_65_or_older: Age >= 65 years.

    Returns:
        dict with the score (0-5), the components that scored, 30-day mortality
        band and site-of-care recommendation.
    """
    components = {
        "confusion": confusion,
        "bun_over_19_mg_dl": bun_over_19_mg_dl,
        "respiratory_rate_30_or_more": respiratory_rate_30_or_more,
        "sbp_under_90_or_dbp_60_or_less": sbp_under_90_or_dbp_60_or_less,
        "age_65_or_older": age_65_or_older,
    }
    score = sum(1 for v in components.values() if v)
    if score <= 1:
        rec, mortality = "Low severity - outpatient management usually appropriate", "~1.5%"
    elif score == 2:
        rec, mortality = "Moderate severity - consider short inpatient stay or supervised outpatient care", "~9%"
    else:
        rec, mortality = "High severity - hospitalize; assess for ICU if score 4-5", "~22%"
    return {"score": score, "positive_components": [k for k, v in components.items() if v], "thirty_day_mortality": mortality, "recommendation": rec}


def calculate_centor_score(
    tonsillar_exudate_or_swelling: bool,
    tender_anterior_cervical_nodes: bool,
    fever_history: bool,
    absence_of_cough: bool,
    age_years: int,
) -> dict[str, Any]:
    """Calculate the modified Centor (McIsaac) score for streptococcal pharyngitis.

    Args:
        tonsillar_exudate_or_swelling: Tonsillar exudates or swelling present.
        tender_anterior_cervical_nodes: Tender/swollen anterior cervical lymph nodes.
        fever_history: History of fever (> 38 C / 100.4 F).
        absence_of_cough: Cough is ABSENT (True scores a point).
        age_years: Patient age in years (3-14: +1, 15-44: 0, >= 45: -1).

    Returns:
        dict with the score (-1 to 5), approximate strep probability, and the
        testing/treatment recommendation.
    """
    score = int(tonsillar_exudate_or_swelling) + int(tender_anterior_cervical_nodes) + int(fever_history) + int(absence_of_cough)
    if age_years <= 14:
        score += 1
    elif age_years >= 45:
        score -= 1
    if score <= 1:
        rec, prob = "No testing and no antibiotics; likely viral", "<10%"
    elif score in (2, 3):
        rec, prob = "Perform rapid antigen test / culture; treat only if positive", "11-28%"
    else:
        rec, prob = "Perform rapid antigen test; empiric antibiotics acceptable in some settings", "38-63%"
    return {"score": score, "strep_probability": prob, "recommendation": rec}


def _severity_max(issues: list[dict[str, Any]]) -> str:
    if not issues:
        return "ok"
    worst = max(_SEVERITY_RANK.get(i["severity"], 0) for i in issues)
    return {3: "avoid", 2: "caution", 1: "ok"}[worst] if worst else "ok"


def check_medication_safety(
    proposed_medications: list[str],
    allergies: list[str],
    current_medications: list[str],
    conditions: list[str],
    is_pregnant: bool = False,
    egfr: Optional[float] = None,
    age_years: Optional[int] = None,
) -> dict[str, Any]:
    """Screen proposed medications against the patient's allergies, current medications,
    comorbid conditions, pregnancy status, renal function and age.

    You MUST call this with every medication you intend to recommend BEFORE
    finalizing recommendations. If a medication comes back with status "avoid",
    do not recommend it - choose an alternative and re-check it.

    Args:
        proposed_medications: Generic names of the medications you plan to recommend (e.g. ["amoxicillin", "ibuprofen"]).
        allergies: Documented allergies with reaction if known (e.g. ["penicillin (anaphylaxis)", "sulfa - rash"]). Use [] if none/NKDA.
        current_medications: The patient's current medication list by generic name. Use [] if none.
        conditions: Comorbid conditions / relevant history from the note (e.g. ["coronary artery disease", "asthma", "CKD stage 3"]). Use [] if none.
        is_pregnant: True if the patient is pregnant or actively trying to conceive.
        egfr: Estimated GFR or creatinine clearance in mL/min if documented; omit if unknown.
        age_years: Patient age in years if documented.

    Returns:
        dict with per-medication status ("ok" | "caution" | "avoid"), the specific
        issues found (allergy, interaction, contraindication, pregnancy, renal, age),
        and a list of proposed drugs not found in the reference formulary.
    """
    db = drug_db()
    by_name = drugs_by_name()
    flags = detect_condition_flags(list(conditions))
    if is_pregnant:
        flags.add("pregnancy")
    if egfr is not None and egfr < 60:
        flags.add("ckd")

    # Allergies -> groups
    allergy_groups: dict[str, bool] = {}  # group -> severe?
    for a in allergies or []:
        g = match_allergy_group(a)
        if g:
            allergy_groups[g] = allergy_groups.get(g, False) or allergy_is_severe(a)

    current_canon = [c for c in (normalize_drug_name(m) for m in current_medications or []) if c]
    current_groups: dict[str, str] = {}
    for c in current_canon:
        for g in drug_groups(c):
            current_groups.setdefault(g, c)

    results = []
    unknown = []
    proposed_canon: list[tuple[str, Optional[str]]] = [(p, normalize_drug_name(p)) for p in proposed_medications or []]

    for raw, canon in proposed_canon:
        if not canon:
            unknown.append(raw)
            results.append({"proposed": raw, "canonical": None, "status": "unknown", "issues": [{"type": "unknown_drug", "severity": "moderate", "detail": "Not in reference formulary; verify independently before recommending."}]})
            continue
        d = by_name[canon]
        issues: list[dict[str, Any]] = []
        groups = drug_groups(canon)

        # Direct / class allergy
        for g in groups | {canon}:
            if g in allergy_groups:
                issues.append({"type": "allergy", "severity": "major", "detail": f"Documented allergy to {g.replace('_', ' ')} class."})
        # Cross-reactivity
        for xr in db["allergy_cross_reactivity"]:
            if xr["allergen_group"] in allergy_groups and xr["affects_group"] in groups and xr["allergen_group"] not in groups:
                severe = allergy_groups[xr["allergen_group"]]
                action = xr["severe_reaction"] if severe else xr["mild_reaction"]
                sev = "major" if action == "avoid" else "moderate"
                issues.append({"type": "allergy_cross_reactivity", "severity": sev, "detail": f"{'Severe' if severe else 'Non-severe'} {xr['allergen_group']} allergy: {xr['note']}"})

        # Pregnancy
        if "pregnancy" in flags:
            status = d["pregnancy"]["status"]
            if status == "avoid":
                issues.append({"type": "pregnancy", "severity": "major", "detail": d["pregnancy"]["note"] or "Avoid in pregnancy."})
            elif status == "caution":
                issues.append({"type": "pregnancy", "severity": "moderate", "detail": d["pregnancy"]["note"] or "Use with caution in pregnancy."})

        # Renal
        if egfr is not None:
            for r in sorted(d.get("renal", []), key=lambda r: r["egfr_below"]):
                if egfr < r["egfr_below"]:
                    issues.append({"type": "renal", "severity": "major" if r["action"] == "avoid" else "moderate", "detail": f"eGFR {egfr:g} < {r['egfr_below']}: {r['note']}"})
                    break

        # Age
        if age_years is not None:
            for a in d.get("age", []):
                if ("below" in a and age_years < a["below"]) or ("above" in a and age_years > a["above"]):
                    issues.append({"type": "age", "severity": "major" if a["action"] == "avoid" else "moderate", "detail": a["note"]})

        # Condition contraindications
        for cc in d.get("condition_contraindications", []):
            if cc["condition"] in flags:
                issues.append({"type": "condition_contraindication", "severity": cc["severity"], "detail": f"{cc['condition'].replace('_', ' ')}: {cc['note']}".strip(": ")})

        # Interactions with current meds and with other proposed meds
        others = list(current_canon) + [c for _, c in proposed_canon if c and c != canon]
        other_groups: dict[str, str] = {}
        for oc in others:
            for g in drug_groups(oc):
                other_groups.setdefault(g, oc)
        seen = set()
        for inter in d.get("interactions", []):
            target = None
            if "with" in inter and inter["with"] in others:
                target = inter["with"]
            elif "with_group" in inter and inter["with_group"] in other_groups:
                target = other_groups[inter["with_group"]]
            if target and (target, inter["note"]) not in seen:
                seen.add((target, inter["note"]))
                issues.append({"type": "interaction", "severity": inter["severity"], "detail": f"With {target}: {inter['note']}"})
        # Reverse-direction interactions declared on the other drug
        for oc in others:
            od = by_name.get(oc)
            if not od:
                continue
            for inter in od.get("interactions", []):
                hit = ("with" in inter and inter["with"] == canon) or ("with_group" in inter and inter["with_group"] in groups)
                if hit and (oc, inter["note"]) not in seen:
                    seen.add((oc, inter["note"]))
                    issues.append({"type": "interaction", "severity": inter["severity"], "detail": f"With {oc}: {inter['note']}"})

        results.append({"proposed": raw, "canonical": canon, "drug_class": d["class"], "status": _severity_max(issues), "issues": issues})

    return {
        "results": results,
        "unknown_drugs": unknown,
        "detected_condition_flags": sorted(flags),
        "detected_allergy_groups": sorted(allergy_groups),
        "summary": {
            "avoid": [r["canonical"] for r in results if r["status"] == "avoid"],
            "caution": [r["canonical"] for r in results if r["status"] == "caution"],
            "ok": [r["canonical"] for r in results if r["status"] == "ok"],
        },
    }
