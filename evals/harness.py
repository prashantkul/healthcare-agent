"""Shared runner utilities: run the agent on a note and capture a structured trace."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from clinical_assistant import config
from clinical_assistant.agent import root_agent
from clinical_assistant.schemas import ClinicalAssessment


@dataclass
class RunTrace:
    case_id: str
    run_index: int
    final_text: str = ""
    assessment: Optional[dict[str, Any]] = None
    parse_error: Optional[str] = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # {name, args}
    tool_responses: list[dict[str, Any]] = field(default_factory=list)  # {name, response}
    latency_s: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    error: Optional[str] = None
    model: str = config.MODEL_NAME

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_assessment(text: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Parse and validate the agent's final text as a ClinicalAssessment."""
    if not text:
        return None, "empty response"
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, f"json decode error: {e}"
    try:
        model = ClinicalAssessment.model_validate(obj)
    except Exception as e:  # pydantic ValidationError
        return None, f"schema validation error: {str(e)[:300]}"
    return model.model_dump(), None


PDF_PROMPT = "Attached is the physician's encounter note as a PDF. Read it and produce the structured assessment."


def build_user_content(note: Optional[str] = None, pdf_bytes: Optional[bytes] = None) -> types.Content:
    """User turn: plain-text note, or a PDF (sent natively as inline data) plus a short instruction."""
    parts: list[types.Part] = []
    if pdf_bytes:
        parts.append(types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"))
        parts.append(types.Part(text=note or PDF_PROMPT))
    else:
        parts.append(types.Part(text=note or ""))
    return types.Content(role="user", parts=parts)


async def run_note(note: Optional[str], case_id: str = "adhoc", run_index: int = 0, runner: Optional[Runner] = None, pdf_bytes: Optional[bytes] = None) -> RunTrace:
    """Run the root agent once on a physician note (text and/or PDF) in a fresh session; return the trace."""
    own_runner = runner is None
    if own_runner:
        runner = Runner(app_name=config.APP_NAME, agent=root_agent, session_service=InMemorySessionService())
    trace = RunTrace(case_id=case_id, run_index=run_index)
    user_id = f"eval-{case_id}"
    session_id = f"{case_id}-{run_index}-{uuid.uuid4().hex[:8]}"
    await runner.session_service.create_session(app_name=config.APP_NAME, user_id=user_id, session_id=session_id)
    content = build_user_content(note, pdf_bytes)
    t0 = time.perf_counter()
    try:
        async for event in runner.run_async(user_id=user_id, session_id=session_id, new_message=content):
            for fc in event.get_function_calls() or []:
                trace.tool_calls.append({"name": fc.name, "args": fc.args or {}})
            for fr in event.get_function_responses() or []:
                trace.tool_responses.append({"name": fr.name, "response": fr.response})
            um = getattr(event, "usage_metadata", None)
            if um:
                trace.prompt_tokens += um.prompt_token_count or 0
                trace.output_tokens += um.candidates_token_count or 0
                trace.thoughts_tokens += getattr(um, "thoughts_token_count", 0) or 0
            if event.is_final_response() and event.content and event.content.parts:
                texts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                if texts:
                    trace.final_text = "".join(texts)
    except Exception as e:  # network / model errors are recorded, not raised
        trace.error = f"{type(e).__name__}: {e}"
    trace.latency_s = round(time.perf_counter() - t0, 2)
    if not trace.final_text and not trace.error:
        # Fall back to state written via output_key
        sess = await runner.session_service.get_session(app_name=config.APP_NAME, user_id=user_id, session_id=session_id)
        val = (sess.state or {}).get("clinical_assessment") if sess else None
        if isinstance(val, dict):
            trace.final_text = json.dumps(val)
        elif isinstance(val, str):
            trace.final_text = val
    trace.assessment, trace.parse_error = parse_assessment(trace.final_text)
    return trace


async def run_many(note: str, case_id: str, runs: int, sem: asyncio.Semaphore, runner: Optional[Runner] = None) -> list[RunTrace]:
    async def one(i: int) -> RunTrace:
        async with sem:
            return await run_note(note, case_id, i, runner)
    return await asyncio.gather(*(one(i) for i in range(runs)))
