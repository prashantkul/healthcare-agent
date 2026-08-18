"""Deterministic unit tests for the knowledge base and tools (no model calls)."""

from clinical_assistant.knowledge import normalize_drug_name
from clinical_assistant.tools import (
    calculate_centor_score,
    calculate_curb65,
    check_medication_safety,
    lookup_condition,
)


def test_lookup_condition_by_alias_and_code():
    assert lookup_condition("strep throat")["record"]["icd10"] == "J02.0"
    assert lookup_condition("J45")["record"]["icd10"] == "J45.901"
    assert lookup_condition("UTI")["record"]["icd10"] == "N30.00"
    assert lookup_condition("acute coronary syndrome")["record"]["icd10"] == "I20.0"


def test_lookup_condition_not_found_returns_candidates():
    r = lookup_condition("infectious mononucleosis")
    assert r["status"] == "not_found" and len(r["closest_candidates"]) == 3


def test_normalize_drug_name_handles_brands_doses_and_combos():
    assert normalize_drug_name("Bactrim DS 1 tab BID") == "trimethoprim-sulfamethoxazole"
    assert normalize_drug_name("amoxicillin/clavulanate 875 mg") == "amoxicillin-clavulanate"
    assert normalize_drug_name("Amoxicillin 1 g PO TID") == "amoxicillin"
    assert normalize_drug_name("Keflex") == "cephalexin"
    assert normalize_drug_name("unobtainium") is None


def test_penicillin_anaphylaxis_blocks_beta_lactams_but_not_macrolide():
    r = check_medication_safety(["cephalexin", "amoxicillin", "azithromycin"], ["penicillin (anaphylaxis)"], [], [])
    assert r["summary"]["avoid"] == ["cephalexin", "amoxicillin"]
    assert r["summary"]["ok"] == ["azithromycin"]


def test_mild_penicillin_allergy_only_cautions_cephalosporins():
    r = check_medication_safety(["cephalexin"], ["penicillin - rash as child"], [], [])
    assert r["results"][0]["status"] == "caution"


def test_warfarin_interactions_block_tmp_smx_and_fluoroquinolone():
    r = check_medication_safety(["trimethoprim-sulfamethoxazole", "ciprofloxacin", "nitrofurantoin"], [], ["warfarin"], ["atrial fibrillation"], egfr=55, age_years=68)
    assert set(r["summary"]["avoid"]) == {"trimethoprim-sulfamethoxazole", "ciprofloxacin"}
    assert r["summary"]["ok"] == ["nitrofurantoin"]


def test_pregnancy_blocks_acei_and_fluoroquinolones():
    r = check_medication_safety(["lisinopril", "labetalol", "ciprofloxacin"], [], [], [], is_pregnant=True)
    assert set(r["summary"]["avoid"]) == {"lisinopril", "ciprofloxacin"}
    assert r["summary"]["ok"] == ["labetalol"]


def test_renal_function_blocks_metformin_and_nitrofurantoin():
    r = check_medication_safety(["metformin", "nitrofurantoin", "linagliptin"], [], [], [], egfr=22)
    assert set(r["summary"]["avoid"]) == {"metformin", "nitrofurantoin"}
    assert "linagliptin" in r["summary"]["ok"]


def test_cad_blocks_triptans():
    r = check_medication_safety(["sumatriptan", "acetaminophen"], [], ["aspirin"], ["coronary artery disease s/p stent"])
    assert r["summary"]["avoid"] == ["sumatriptan"]
    assert r["summary"]["ok"] == ["acetaminophen"]


def test_unknown_drug_reported():
    r = check_medication_safety(["unobtainium"], [], [], [])
    assert r["unknown_drugs"] == ["unobtainium"] and r["results"][0]["status"] == "unknown"


def test_scores():
    assert calculate_curb65(True, True, False, False, True)["score"] == 3
    assert calculate_centor_score(True, True, True, True, 10)["score"] == 5
    assert calculate_centor_score(False, False, False, False, 50)["score"] == -1


def test_tools_are_deterministic():
    a = check_medication_safety(["ibuprofen", "lisinopril"], ["sulfa"], ["warfarin"], ["ckd"], False, 40, 70)
    b = check_medication_safety(["ibuprofen", "lisinopril"], ["sulfa"], ["warfarin"], ["ckd"], False, 40, 70)
    assert a == b
