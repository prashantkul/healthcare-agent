"""ADK root agent: physician-note -> structured initial assessment + safety-checked meds."""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.models.google_llm import Gemini
from google.genai import types

from . import config
from .prompts import INSTRUCTION
from .schemas import ClinicalAssessment
from .tools import (
    calculate_centor_score,
    calculate_curb65,
    check_medication_safety,
    lookup_condition,
)


def build_model() -> Gemini:
    client_kwargs: dict = {}
    if config.USE_VERTEX:
        client_kwargs = {"vertexai": True, "location": config.MODEL_LOCATION}
        if config.PROJECT:
            client_kwargs["project"] = config.PROJECT
    return Gemini(
        model=config.MODEL_NAME,
        client_kwargs=client_kwargs or None,
        retry_options=types.HttpRetryOptions(initial_delay=1, attempts=3),
    )


generate_content_config = types.GenerateContentConfig(
    temperature=config.TEMPERATURE,
    seed=config.SEED,
    thinking_config=types.ThinkingConfig(thinking_level=config.THINKING_LEVEL),
    max_output_tokens=8192,
)

root_agent = LlmAgent(
    name="clinical_assistant",
    model=build_model(),
    description=(
        "Reads a physician's encounter note and returns a structured initial assessment: "
        "primary diagnosis with ICD-10 code, differential, urgency, guideline-based and "
        "safety-checked medication recommendations, workup, red flags and follow-up."
    ),
    instruction=INSTRUCTION,
    tools=[lookup_condition, calculate_curb65, calculate_centor_score, check_medication_safety],
    output_schema=ClinicalAssessment,
    output_key="clinical_assessment",
    generate_content_config=generate_content_config,
    # Single-shot decision support: each note is assessed on its own.
    include_contents="default",
)
