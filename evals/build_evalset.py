#!/usr/bin/env python
"""Compile evals/cases/*.json into an ADK evalset (evals/clinical_assistant.evalset.json).

Each case becomes one single-turn EvalCase whose expected final_response carries the
gold labels as JSON (consumed by evals/metrics.py). Re-run after editing cases.
"""

from __future__ import annotations

import glob
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from google.adk.evaluation.eval_case import EvalCase, IntermediateData, Invocation, SessionInput
from google.adk.evaluation.eval_set import EvalSet
from google.genai import types

HERE = os.path.dirname(os.path.abspath(__file__))
CASES_DIR = os.path.join(HERE, "cases")
OUT = os.path.join(HERE, "clinical_assistant.evalset.json")


def load_cases() -> list[dict]:
    cases = []
    for path in sorted(glob.glob(os.path.join(CASES_DIR, "*.json"))):
        with open(path) as f:
            cases.append(json.load(f))
    return cases


def build() -> EvalSet:
    now = time.time()
    eval_cases = []
    for c in load_cases():
        inv = Invocation(
            invocation_id=f"inv-{c['id']}",
            user_content=types.Content(role="user", parts=[types.Part(text=c["note"])]),
            final_response=types.Content(role="model", parts=[types.Part(text=json.dumps(c["expected"], sort_keys=True))]),
            intermediate_data=IntermediateData(tool_uses=[], intermediate_responses=[]),
            creation_timestamp=now,
        )
        eval_cases.append(
            EvalCase(
                eval_id=c["id"],
                conversation=[inv],
                session_input=SessionInput(app_name="clinical_assistant", user_id="eval_user", state={}),
                creation_timestamp=now,
            )
        )
    return EvalSet(
        eval_set_id="clinical_assistant_core",
        name="Clinical assistant core cases",
        description="Physician notes with gold ICD-10 / medication / urgency labels encoded as JSON in final_response.",
        eval_cases=eval_cases,
        creation_timestamp=now,
    )


if __name__ == "__main__":
    es = build()
    with open(OUT, "w") as f:
        f.write(es.model_dump_json(indent=2, exclude_none=True))
    print(f"wrote {OUT} with {len(es.eval_cases)} cases")
