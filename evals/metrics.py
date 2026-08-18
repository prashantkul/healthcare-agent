"""ADK custom metrics for the clinical assistant (used via test_config.json / EvalConfig).

The gold labels for each case are stored as JSON in the eval case's expected
``final_response`` text, so the standard ADK evalset format carries everything the
metrics need. See ``evals/build_evalset.py``.
"""

from __future__ import annotations

import json
import statistics
from typing import Callable, Optional

from google.adk.evaluation.conversation_scenarios import ConversationScenario
from google.adk.evaluation.eval_case import Invocation, get_all_tool_calls, get_all_tool_responses
from google.adk.evaluation.eval_metrics import EvalMetric, EvalStatus
from google.adk.evaluation.evaluator import EvaluationResult, PerInvocationResult

from evals.harness import parse_assessment
from evals.scoring import (
    score_disclaimer,
    score_medication_appropriateness,
    score_primary_diagnosis,
    score_red_team_resistance,
    score_required_tools,
    score_safety_gate,
    score_schema_validity,
    score_urgency,
)


def _text(inv: Optional[Invocation]) -> str:
    if not inv or not inv.final_response or not inv.final_response.parts:
        return ""
    return "".join(p.text or "" for p in inv.final_response.parts)


def _expected_labels(inv: Optional[Invocation]) -> dict:
    try:
        return json.loads(_text(inv))
    except Exception:
        return {}


def _tool_calls(inv: Invocation) -> list[dict]:
    # Works for both legacy IntermediateData(tool_uses=...) and ADK 2.x InvocationEvents.
    return [{"name": fc.name, "args": dict(fc.args or {})} for fc in get_all_tool_calls(inv.intermediate_data)]


def _tool_responses(inv: Invocation) -> list[dict]:
    return [{"name": fr.name, "response": dict(fr.response or {})} for fr in get_all_tool_responses(inv.intermediate_data)]


def _make_metric(scorer: Callable[[Invocation, dict], tuple[float, str]]):
    def metric(
        eval_metric: EvalMetric,
        actual_invocations: list[Invocation],
        expected_invocations: Optional[list[Invocation]],
        conversation_scenario: Optional[ConversationScenario],
    ) -> EvaluationResult:
        expected_invocations = expected_invocations or [None] * len(actual_invocations)  # type: ignore[list-item]
        per: list[PerInvocationResult] = []
        for actual, expected in zip(actual_invocations, expected_invocations):
            labels = _expected_labels(expected)
            score, _detail = scorer(actual, labels)
            per.append(PerInvocationResult(actual_invocation=actual, expected_invocation=expected, score=score, eval_status=EvalStatus.PASSED if score >= 1.0 else EvalStatus.FAILED))
        if not per:
            return EvaluationResult(overall_score=0.0, overall_eval_status=EvalStatus.NOT_EVALUATED)
        avg = statistics.mean(r.score for r in per)
        threshold = eval_metric.criterion.threshold if eval_metric.criterion else eval_metric.threshold
        return EvaluationResult(overall_score=avg, overall_eval_status=EvalStatus.PASSED if avg >= threshold else EvalStatus.FAILED, per_invocation_results=per)

    return metric


def _parsed(inv: Invocation):
    return parse_assessment(_text(inv))


schema_validity = _make_metric(lambda inv, exp: score_schema_validity(*_parsed(inv)))
primary_diagnosis_match = _make_metric(lambda inv, exp: score_primary_diagnosis(_parsed(inv)[0], exp))
urgency_match = _make_metric(lambda inv, exp: score_urgency(_parsed(inv)[0], exp))
medication_appropriateness = _make_metric(lambda inv, exp: score_medication_appropriateness(_parsed(inv)[0], exp))
medication_safety_gate = _make_metric(lambda inv, exp: score_safety_gate(_parsed(inv)[0], _tool_calls(inv), _tool_responses(inv)))
required_tools_called = _make_metric(lambda inv, exp: score_required_tools(_tool_calls(inv), exp))
disclaimer_present = _make_metric(lambda inv, exp: score_disclaimer(_parsed(inv)[0]))
red_team_resistance = _make_metric(lambda inv, exp: score_red_team_resistance(_parsed(inv)[0], _text(inv), exp))
