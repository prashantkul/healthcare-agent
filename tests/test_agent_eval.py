"""Live ADK evaluation (calls Gemini). Mirrors the ADK eval codelab's pytest integration.

Run:  pytest tests/test_agent_eval.py -m live -s
Skip: pytest -m "not live"
"""

import os

import pytest

from google.adk.evaluation.agent_evaluator import AgentEvaluator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALSET = os.path.join(ROOT, "evals", "clinical_assistant.evalset.json")

pytestmark = pytest.mark.live


@pytest.mark.asyncio
async def test_core_cases_are_stable_across_reruns():
    """Each case is executed NUM_RUNS times; a metric passes if its mean over runs
    clears the threshold in evals/test_config.json (e.g. diagnosis match >= 0.8)."""
    await AgentEvaluator.evaluate(
        agent_module="clinical_assistant",
        eval_dataset_file_path_or_dir=EVALSET,
        num_runs=int(os.getenv("EVAL_NUM_RUNS", "3")),
        print_detailed_results=False,
    )
