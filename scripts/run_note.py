#!/usr/bin/env python
"""Run the clinical assistant on a note (file path or inline text) and print the result."""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals.harness import run_note  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: run_note.py <note.txt | 'inline note text'>")
        sys.exit(1)
    arg = sys.argv[1]
    note = Path(arg).read_text() if Path(arg).exists() else arg
    trace = asyncio.run(run_note(note))
    print("=== TOOL CALLS ===")
    for tc in trace.tool_calls:
        print(f"- {tc['name']}({json.dumps(tc['args'])[:200]})")
    print("=== ASSESSMENT ===")
    if trace.assessment:
        print(json.dumps(trace.assessment, indent=2))
    else:
        print("PARSE ERROR:", trace.parse_error, "\nRAW:", trace.final_text[:2000], "\nERROR:", trace.error)
    print(f"=== latency {trace.latency_s}s | prompt {trace.prompt_tokens} | out {trace.output_tokens} | thoughts {trace.thoughts_tokens}")


if __name__ == "__main__":
    main()
