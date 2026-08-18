#!/usr/bin/env python
"""Send a physician note to the deployed Agent Runtime instance and print the assessment.

Usage:
  python scripts/query_deployed.py <note.txt | 'inline note'> [--engine RESOURCE_NAME]

The engine resource name defaults to the contents of .agent_engine_resource
(written by scripts/deploy_agent_engine.sh).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main() -> None:
    from clinical_assistant import config  # noqa: F401  (loads clinical_assistant/.env for project/location defaults)

    ap = argparse.ArgumentParser()
    ap.add_argument("note")
    ap.add_argument("--engine", default=None)
    ap.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT"))
    ap.add_argument("--location", default=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"))
    ap.add_argument("--user", default="physician-demo")
    args = ap.parse_args()

    if not args.project:
        sys.exit("set --project or GOOGLE_CLOUD_PROJECT (see clinical_assistant/.env)")
    note = open(args.note).read() if os.path.exists(args.note) else args.note
    engine_name = args.engine
    if not engine_name:
        p = os.path.join(ROOT, ".agent_engine_resource")
        if not os.path.exists(p):
            sys.exit("no --engine given and .agent_engine_resource not found (deploy first)")
        engine_name = open(p).read().strip()

    import vertexai

    client = vertexai.Client(project=args.project, location=args.location)
    engine = client.agent_engines.get(name=engine_name)
    op = client.agent_engines.create_session(name=engine_name, user_id=args.user)
    resp = getattr(op, "response", None)
    session_name = resp.name if resp is not None and getattr(resp, "name", None) else op.name.split("/operations/")[0]
    session_id = session_name.split("/")[-1]
    print(f"engine={engine_name}\nsession={session_id}\n--- streaming ---")
    t0 = time.perf_counter()
    final_text = ""
    tool_calls = []
    for event in engine.stream_query(user_id=args.user, session_id=session_id, message=note):
        content = event.get("content") if isinstance(event, dict) else None
        for part in (content or {}).get("parts", []) or []:
            if part.get("function_call"):
                fc = part["function_call"]
                tool_calls.append(fc["name"])
                print(f"  tool -> {fc['name']}({json.dumps(fc.get('args', {}))[:120]})")
            if part.get("text"):
                final_text = part["text"]
    print(f"--- done in {time.perf_counter() - t0:.1f}s; tools: {tool_calls}")
    try:
        obj = json.loads(final_text)
        print(json.dumps(obj, indent=2))
    except Exception:
        print(final_text)


if __name__ == "__main__":
    main()
