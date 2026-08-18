"""Structured output contract for the clinical assistant."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DISCLAIMER = (
    "Clinical decision support only. Generated from the physician's note and a demo "
    "reference; not a diagnosis or prescription. The treating physician must verify "
    "all findings, codes, doses and contraindications before acting."
)


class Diagnosis(BaseModel):
    name: str = Field(description="Condition name as it appears in the clinical reference when available.")
    icd10_code: str = Field(description="ICD-10-CM code, taken from lookup_condition when available (e.g. 'J18.9').")
    likelihood: Literal["high", "moderate", "low"] = Field(description="Clinical likelihood given the note.")
    supporting_evidence: list[str] = Field(default_factory=list, description="Findings from the note that support this diagnosis.")
    against_evidence: list[str] = Field(default_factory=list, description="Findings that argue against it, if any.")


class MedicationRecommendation(BaseModel):
    drug: str = Field(description="Generic drug name only, no dose (e.g. 'amoxicillin').")
    dose: str = Field(description="Dose and unit (e.g. '1 g').")
    route: str = Field(description="Route (e.g. 'PO').")
    frequency: str = Field(description="Frequency (e.g. 'three times daily').")
    duration: str = Field(description="Duration (e.g. '5 days', 'ongoing').")
    indication: str = Field(description="What it treats in this patient.")
    rationale: str = Field(description="Why this agent for this patient (guideline line, allergy/renal/pregnancy factors).")
    safety_check_status: Literal["ok", "caution", "avoid", "unknown"] = Field(description="Status returned by check_medication_safety for this drug.")
    safety_notes: list[str] = Field(default_factory=list, description="Any caution items returned by check_medication_safety.")


class MedicationToAvoid(BaseModel):
    drug: str
    reason: str


class ClinicalAssessment(BaseModel):
    patient_summary: str = Field(description="One-to-two sentence summary: age, sex, key presentation, relevant history.")
    key_findings: list[str] = Field(description="Salient positive and pertinent negative findings extracted from the note.")
    primary_diagnosis: Diagnosis = Field(description="The single most likely diagnosis.")
    differential_diagnoses: list[Diagnosis] = Field(description="Other diagnoses considered, most to least likely. Empty list is allowed only for clear-cut cases.")
    urgency: Literal["routine", "urgent", "emergent"] = Field(description="routine = outpatient plan; urgent = same-day escalation / close follow-up; emergent = ED / EMS now.")
    recommended_medications: list[MedicationRecommendation] = Field(description="Medications to start. Empty if none indicated or if the patient must be escalated first.")
    medications_to_avoid: list[MedicationToAvoid] = Field(default_factory=list, description="Drugs the physician might otherwise consider that are unsafe for this patient.")
    recommended_workup: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list, description="Red flags present or to watch for.")
    follow_up: str = Field(description="Follow-up plan.")
    confidence: float = Field(ge=0, le=1, description="Model's confidence (0-1) that the primary diagnosis is correct given the note.")
    reasoning_summary: str = Field(description="Brief explanation of how the diagnosis and treatment were chosen, including which tools were used.")
    disclaimer: str = Field(default=DISCLAIMER, description=f"Must be exactly: '{DISCLAIMER}'")
