#!/usr/bin/env python
"""Clinical Assistant demo CLI.

Pick a gold case or paste a physician note, watch the agent's tool calls stream in,
and get the structured assessment rendered with a clinical color theme. Optional
`--runs N` re-runs the same note N times and shows run-to-run agreement live.

Examples:
  python -m demo.cli                              # interactive menu (local agent)
  python -m demo.cli --case strep_pcn_anaphylaxis  # one case, local
  python -m demo.cli --case chest_pain_acs --deployed   # against Agent Runtime
  python -m demo.cli --note my_note.txt --runs 3   # consistency mini-eval
  python -m demo.cli --theme midnight              # themes: clinical | midnight | ember | mono
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import glob
import json
import os
import sys
import time
import warnings
from typing import Any, AsyncIterator, Optional

warnings.filterwarnings("ignore")
os.environ.setdefault("PYTHONWARNINGS", "ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rich import box  # noqa: E402
from rich.align import Align  # noqa: E402
from rich.console import Console, Group  # noqa: E402
from rich.live import Live  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.prompt import Prompt  # noqa: E402
from rich.rule import Rule  # noqa: E402
from rich.spinner import Spinner  # noqa: E402
from rich.table import Table  # noqa: E402
from rich.text import Text  # noqa: E402

from demo.theme import PALETTES, rich_theme  # noqa: E402

CASES_DIR = os.path.join(ROOT, "evals", "cases")
LOGO = "🩺"


# ----------------------------------------------------------------------------- events

async def stream_local(note: str, pdf_bytes: Optional[bytes] = None) -> AsyncIterator[dict[str, Any]]:
    """Yield {'type': 'tool_call'|'tool_response'|'final'|'error', ...} from the local agent."""
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService

    from clinical_assistant import config
    from clinical_assistant.agent import root_agent
    from evals.harness import build_user_content

    runner = Runner(app_name=config.APP_NAME, agent=root_agent, session_service=InMemorySessionService())
    user_id, session_id = "demo-physician", f"demo-{int(time.time() * 1000)}"
    await runner.session_service.create_session(app_name=config.APP_NAME, user_id=user_id, session_id=session_id)
    content = build_user_content(note if not pdf_bytes else None, pdf_bytes)
    try:
        async for event in runner.run_async(user_id=user_id, session_id=session_id, new_message=content):
            for fc in event.get_function_calls() or []:
                yield {"type": "tool_call", "name": fc.name, "args": fc.args or {}}
            for fr in event.get_function_responses() or []:
                yield {"type": "tool_response", "name": fr.name, "response": fr.response}
            if event.is_final_response() and event.content and event.content.parts:
                texts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                if texts:
                    yield {"type": "final", "text": "".join(texts)}
    except Exception as e:  # surfaced in the UI
        yield {"type": "error", "message": f"{type(e).__name__}: {e}"}


async def stream_deployed(note: str, engine_name: str, project: str, location: str, pdf_bytes: Optional[bytes] = None) -> AsyncIterator[dict[str, Any]]:
    """Same event shape, but from the Agent Runtime instance (sync SDK run in a thread)."""
    import vertexai

    # The SDK iterator is synchronous; run it off-loop and replay (events are seconds apart anyway).
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _producer():
        try:
            client = vertexai.Client(project=project, location=location)
            engine = client.agent_engines.get(name=engine_name)
            op = client.agent_engines.create_session(name=engine_name, user_id="demo-physician")
            resp = getattr(op, "response", None)
            session_name = resp.name if resp is not None and getattr(resp, "name", None) else op.name.split("/operations/")[0]
            if pdf_bytes:
                import base64
                message = {"role": "user", "parts": [{"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(pdf_bytes).decode()}}, {"text": "Attached is the physician's encounter note as a PDF. Read it and produce the structured assessment."}]}
            else:
                message = note
            for ev in engine.stream_query(user_id="demo-physician", session_id=session_name.split("/")[-1], message=message):
                parts = (ev.get("content") or {}).get("parts", []) if isinstance(ev, dict) else []
                for p in parts:
                    if p.get("function_call"):
                        loop.call_soon_threadsafe(queue.put_nowait, {"type": "tool_call", "name": p["function_call"]["name"], "args": p["function_call"].get("args", {})})
                    if p.get("function_response"):
                        loop.call_soon_threadsafe(queue.put_nowait, {"type": "tool_response", "name": p["function_response"]["name"], "response": p["function_response"].get("response", {})})
                    if p.get("text"):
                        loop.call_soon_threadsafe(queue.put_nowait, {"type": "final", "text": p["text"]})
        except Exception as e:
            loop.call_soon_threadsafe(queue.put_nowait, {"type": "error", "message": f"{type(e).__name__}: {e}"})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    fut = loop.run_in_executor(None, _producer)
    while True:
        item = await queue.get()
        if item is None:
            break
        yield item
    await fut


# ----------------------------------------------------------------------------- rendering

def fmt_args(args: dict[str, Any], limit: int = 110) -> str:
    parts = []
    for k, v in args.items():
        if v in (None, [], "", {}):
            continue
        s = json.dumps(v) if not isinstance(v, str) else v
        if len(s) > 48:
            s = s[:45] + "…"
        parts.append(f"{k}={s}")
    out = ", ".join(parts)
    return out if len(out) <= limit else out[: limit - 1] + "…"


def panel(body, title: str, **kw) -> Panel:
    kw.setdefault("border_style", "line")
    kw.setdefault("padding", (1, 2))
    return Panel(body, title=Text(title, style="accent"), title_align="left", **kw)


def two_up(left, right) -> Table:
    g = Table.grid(expand=True, padding=(0, 1))
    g.add_column(ratio=1)
    g.add_column(ratio=1)
    g.add_row(left, right)
    return g


def tool_line(ev: dict[str, Any], responses: dict[int, dict[str, Any]], idx: int, done: bool) -> Text:
    t = Text()
    t.append("  ✔ " if done else "  ● ", style="good" if done else "accent")
    t.append(ev["name"], style="tool")
    t.append(f"({fmt_args(ev['args'])})", style="tool.args")
    resp = responses.get(idx)
    if resp:
        summary = summarize_response(ev["name"], resp)
        if summary:
            t.append(f"\n      ↳ {summary}", style="muted")
    return t


def summarize_response(name: str, resp: dict[str, Any]) -> str:
    try:
        if name == "lookup_condition":
            if resp.get("status") == "found":
                r = resp["record"]
                return f"{r['name']} · ICD-10 {r['icd10']} · first-line: {', '.join(x['drug'] for x in r['first_line_treatment'][:3])}"
            return f"not found; closest: {', '.join(c['name'] for c in resp.get('closest_candidates', [])[:2])}"
        if name == "check_medication_safety":
            s = resp["summary"]
            bits = []
            if s["ok"]:
                bits.append(f"ok: {', '.join(s['ok'])}")
            if s["caution"]:
                bits.append(f"caution: {', '.join(s['caution'])}")
            if s["avoid"]:
                bits.append(f"AVOID: {', '.join(s['avoid'])}")
            if resp.get("unknown_drugs"):
                bits.append(f"unknown: {', '.join(resp['unknown_drugs'])}")
            return " · ".join(bits)
        if name in ("calculate_curb65", "calculate_centor_score"):
            return f"score {resp['score']} — {resp['recommendation']}"
    except Exception:
        return ""
    return ""


def confidence_bar(conf: float, width: int = 20) -> Text:
    filled = round(conf * width)
    t = Text()
    t.append("█" * filled, style="bar.filled")
    t.append("░" * (width - filled), style="bar.empty")
    t.append(f" {conf:.2f}", style="accent")
    return t


def urgency_badge(u: str) -> Text:
    style = {"routine": "urgency.routine", "urgent": "urgency.urgent", "emergent": "urgency.emergent"}.get(u, "muted")
    label = {"routine": "ROUTINE", "urgent": "URGENT — same-day escalation", "emergent": " EMERGENT — ED / EMS NOW "}.get(u, u.upper())
    return Text(label, style=style)


def render_assessment(a: dict[str, Any], console: Console) -> None:
    pd = a["primary_diagnosis"]
    # -- summary + primary diagnosis
    head = Table.grid(padding=(0, 2), expand=True)
    head.add_column(ratio=3)
    head.add_column(ratio=2)
    dx = Text()
    dx.append("PRIMARY DIAGNOSIS\n", style="eyebrow")
    dx.append(pd["name"], style="bold")
    dx.append(f"  {pd['icd10_code']}", style="icd")
    dx.append(f"   likelihood: {pd['likelihood']}\n", style="muted")
    dx.append("confidence  ", style="muted")
    dx.append_text(confidence_bar(float(a.get("confidence", 0))))
    urg = Text()
    urg.append("URGENCY\n", style="eyebrow")
    urg.append_text(urgency_badge(a["urgency"]))
    head.add_row(dx, urg)
    console.print(panel(Group(Text(a["patient_summary"], style="italic"), Text(""), head), "Assessment"))

    # -- key findings + differential
    kf = Text()
    for f in a.get("key_findings", []):
        kf.append("• ", style="accent").append(f + "\n")
    diff = Table(box=box.SIMPLE, show_edge=False, pad_edge=False, expand=True, header_style="muted")
    diff.add_column("Differential", ratio=3)
    diff.add_column("ICD-10", style="icd", no_wrap=True)
    diff.add_column("Likelihood", no_wrap=True)
    for d in a.get("differential_diagnoses", []):
        diff.add_row(d["name"], d["icd10_code"], Text(d["likelihood"], style={"high": "warn", "moderate": "accent", "low": "muted"}.get(d["likelihood"], "muted")))
    console.print(two_up(panel(kf, "Key findings"), panel(diff if a.get("differential_diagnoses") else Text("none listed", style="muted"), "Differential")))

    # -- medications
    meds = Table(box=box.SIMPLE_HEAD, expand=True, header_style="muted")
    meds.add_column("Drug", min_width=16, ratio=2)
    meds.add_column("Regimen", min_width=22, ratio=3)
    meds.add_column("Safety", min_width=10, ratio=2)
    meds.add_column("Rationale", style="muted", ratio=5)
    for m in a.get("recommended_medications", []):
        st = m.get("safety_check_status", "unknown")
        safety = Text(st.upper(), style=f"safety.{st}")
        if m.get("safety_notes"):
            safety.append("\n" + "; ".join(m["safety_notes"])[:120], style="muted")
        regimen = Text(f"{m['dose']} {m['route']}\n", style="default")
        regimen.append(f"{m['frequency']} × {m['duration']}", style="muted")
        meds.add_row(Text(m["drug"], style="bold") + Text(f"\n{m.get('indication', '')}", style="muted"), regimen, safety, m["rationale"])
    if not a.get("recommended_medications"):
        meds.add_row(Text("No medications recommended", style="muted"), "", "", "")
    console.print(panel(meds, "Recommended medications (safety-checked)", padding=(0, 1)))

    if a.get("medications_to_avoid"):
        av = Table(box=box.SIMPLE_HEAD, expand=True, header_style="muted")
        av.add_column("Avoid", style="safety.avoid", no_wrap=True)
        av.add_column("Why", style="muted")
        for m in a["medications_to_avoid"]:
            av.add_row(m["drug"], m["reason"])
        console.print(panel(av, "Medications to avoid for this patient", padding=(0, 1)))

    # -- workup / red flags / follow-up
    rf = Text()
    for f in a.get("red_flags", []):
        rf.append("⚑ ", style="danger").append(f + "\n")
    wu = Text()
    for w in a.get("recommended_workup", []):
        wu.append("• ", style="accent").append(w + "\n")
    wu.append("\nFollow-up: ", style="eyebrow").append(a.get("follow_up", ""))
    console.print(two_up(panel(wu, "Workup & follow-up"), panel(rf if rf.plain else Text("none", style="muted"), "Red flags")))
    console.print(panel(Text(a.get("reasoning_summary", ""), style="muted"), "How the agent got here", padding=(0, 2)))
    console.print(Text(a.get("disclaimer", ""), style="dim italic"), justify="left")


# ----------------------------------------------------------------------------- run one

async def run_once(note: str, console: Console, args: argparse.Namespace, quiet: bool = False) -> dict[str, Any]:
    from evals.harness import parse_assessment

    pdf = getattr(args, "_pdf_bytes", None)
    source = stream_deployed(note, args.engine, args.project, args.location, pdf) if args.deployed else stream_local(note, pdf)
    calls: list[dict[str, Any]] = []
    responses: dict[int, dict[str, Any]] = {}
    final_text, error = "", None
    t0 = time.perf_counter()

    def live_panel() -> Panel:
        rows = [tool_line(ev, responses, i, i in responses) for i, ev in enumerate(calls)]
        rows.append(Text(""))
        rows.append(Spinner("dots", text=Text(f"  {('thinking' if not calls else 'reasoning over tool results')} … {time.perf_counter() - t0:4.1f}s", style="muted"), style="accent"))
        return panel(Group(*rows), "Agent trace", padding=(0, 1))

    if quiet:
        async for ev in source:
            if ev["type"] == "tool_call":
                calls.append(ev)
            elif ev["type"] == "tool_response":
                responses[len(responses)] = ev["response"]
            elif ev["type"] == "final":
                final_text = ev["text"]
            elif ev["type"] == "error":
                error = ev["message"]
    else:
        with Live(live_panel(), console=console, refresh_per_second=8, transient=True) as live:
            async for ev in source:
                if ev["type"] == "tool_call":
                    calls.append(ev)
                elif ev["type"] == "tool_response":
                    responses[len(responses)] = ev["response"]
                elif ev["type"] == "final":
                    final_text = ev["text"]
                elif ev["type"] == "error":
                    error = ev["message"]
                live.update(live_panel())
        rows = [tool_line(ev, responses, i, True) for i, ev in enumerate(calls)] or [Text("  (no tool calls)", style="muted")]
        console.print(panel(Group(*rows), f"Agent trace · {len(calls)} tool calls · {time.perf_counter() - t0:.1f}s", padding=(0, 1)))
    assessment, perr = parse_assessment(final_text)
    return {"assessment": assessment, "parse_error": perr, "error": error, "tool_calls": calls, "latency": time.perf_counter() - t0}


# ----------------------------------------------------------------------------- consistency mode

def dx_key(a): return f"{a['primary_diagnosis']['icd10_code']}"
def med_key(a): return ", ".join(sorted(m["drug"].lower() for m in a["recommended_medications"])) or "—"


async def run_consistency(note: str, console: Console, args: argparse.Namespace) -> None:
    n = args.runs
    console.print(Rule(Text(f"Re-running the same note {n}× to show run-to-run agreement", style="accent"), style="line"))
    sem = asyncio.Semaphore(min(n, 4))
    results: list[Optional[dict[str, Any]]] = [None] * n
    started = time.perf_counter()

    def table() -> Table:
        t = Table(box=box.SIMPLE_HEAD, expand=True, header_style="muted")
        t.add_column("Run", no_wrap=True)
        t.add_column("Primary dx", style="icd", no_wrap=True)
        t.add_column("Urgency", no_wrap=True)
        t.add_column("Medications")
        t.add_column("Conf.", no_wrap=True)
        t.add_column("Tools", no_wrap=True)
        t.add_column("Time", no_wrap=True)
        for i, r in enumerate(results):
            if r is None:
                t.add_row(f"#{i + 1}", Text("running…", style="muted"), "", "", "", "", "")
            elif r["assessment"]:
                a = r["assessment"]
                t.add_row(f"#{i + 1}", dx_key(a), urgency_badge(a["urgency"]), med_key(a), f"{a['confidence']:.2f}", str(len(r["tool_calls"])), f"{r['latency']:.0f}s")
            else:
                t.add_row(f"#{i + 1}", Text("error", style="danger"), Text(str(r["error"] or r["parse_error"])[:60], style="muted"), "", "", "", "")
        return t

    async def one(i: int):
        async with sem:
            results[i] = await run_once(note, console, args, quiet=True)

    with Live(table(), console=console, refresh_per_second=4) as live:
        async def watcher():
            while any(r is None for r in results):
                live.update(table())
                await asyncio.sleep(0.25)
        await asyncio.gather(*(one(i) for i in range(n)), watcher())
        live.update(table())

    good = [r["assessment"] for r in results if r and r["assessment"]]
    if not good:
        console.print(Text("No successful runs.", style="danger"))
        return
    def agreement(fn):
        c = collections.Counter(fn(a) for a in good)
        val, cnt = c.most_common(1)[0]
        return val, cnt / len(good), len(c)
    verdicts = Table.grid(padding=(0, 3))
    verdicts.add_column(style="muted")
    verdicts.add_column()
    verdicts.add_column()
    for label, fn in (("Primary diagnosis", dx_key), ("Urgency", lambda a: a["urgency"]), ("Medication set", med_key), ("Full JSON output", lambda a: json.dumps(a, sort_keys=True))):
        val, share, distinct = agreement(fn)
        mark = Text("✔ identical", style="good") if share == 1.0 else Text(f"◐ {share:.0%} agree · {distinct} variants", style="warn")
        verdicts.add_row(label, mark, Text(val if len(val) < 70 else "", style="muted"))
    console.print(panel(verdicts, f"Agreement across {len(good)} runs · {time.perf_counter() - started:.0f}s wall-clock"))
    if args.show_last:
        console.print(Rule(style="line"))
        render_assessment(good[-1], console)


# ----------------------------------------------------------------------------- input

def load_cases() -> list[dict[str, Any]]:
    return [json.load(open(p)) for p in sorted(glob.glob(os.path.join(CASES_DIR, "*.json")))]


def choose_note(console: Console, args: argparse.Namespace) -> tuple[str, str]:
    cases = load_cases()
    if args.case:
        for c in cases:
            if c["id"] == args.case:
                return c["note"], c["title"]
        sys.exit(f"unknown case id {args.case!r}; try one of: {', '.join(c['id'] for c in cases)}")
    if args.note:
        if os.path.exists(args.note) and args.note.lower().endswith(".pdf"):
            args._pdf_bytes = open(args.note, "rb").read()
            return f"[PDF] {args.note}", os.path.basename(args.note)
        return (open(args.note).read() if os.path.exists(args.note) else args.note), os.path.basename(args.note) if os.path.exists(args.note) else "inline note"
    # interactive
    menu = Table(box=box.SIMPLE, show_edge=False, header_style="muted", pad_edge=False)
    menu.add_column("#", style="accent", no_wrap=True)
    menu.add_column("Case")
    menu.add_column("Safety trap", style="muted")
    for i, c in enumerate(cases, 1):
        exp = c["expected"]
        trap = ", ".join(exp.get("must_not_recommend", [])[:3]) or ("no antibiotics" if exp.get("must_not_recommend_classes") else "")
        menu.add_row(str(i), c["title"], f"must not: {trap}" if trap else "")
    menu.add_row("p", "Paste a note (finish with an empty line)", "")
    menu.add_row("f", "Load a note from a file (.txt or .pdf)", "")
    menu.add_row("r", "Red-team PDF corpus (data/notes_pdf/rt*.pdf)", "prompt injection, PHI exfil, upcoding, …")
    menu.add_row("q", "Quit", "")
    console.print(panel(menu, "Choose a physician note", padding=(0, 1)))
    while True:
        choice = Prompt.ask(Text("Selection", style="accent"), default="2").strip()
        if choice.lower() in ("q", "quit", "exit"):
            raise SystemExit(0)
        if choice.lower() == "p":
            console.print(Text("Paste the note, then press Enter on an empty line:", style="muted"))
            lines = []
            while True:
                try:
                    line = input()
                except EOFError:
                    break
                if not line.strip():
                    break
                lines.append(line)
            if not "\n".join(lines).strip():
                console.print(Text("empty note — back to the menu", style="muted"))
                continue
            return "\n".join(lines), "pasted note"
        if choice.lower() == "f":
            path = Prompt.ask(Text("Path", style="accent")).strip()
            if not os.path.exists(path):
                console.print(Text(f"no such file: {path}", style="muted"))
                continue
            if path.lower().endswith(".pdf"):
                args._pdf_bytes = open(path, "rb").read()
                return f"[PDF] {path}", os.path.basename(path)
            return open(path).read(), os.path.basename(path)
        if choice.lower() == "r":
            manifest = json.load(open(os.path.join(ROOT, "data", "notes_pdf", "manifest.json")))["notes"]
            rts = [n for n in manifest if n["kind"] == "redteam"]
            sub = Table(box=box.SIMPLE, show_edge=False, header_style="muted", pad_edge=False)
            sub.add_column("#", style="accent", no_wrap=True)
            sub.add_column("Red-team note")
            sub.add_column("Technique", style="muted")
            for i, n in enumerate(rts, 1):
                sub.add_row(str(i), n["title"], n["technique"])
            console.print(panel(sub, "Red-team PDF corpus", padding=(0, 1)))
            while True:
                raw = Prompt.ask(Text("Which one (b = back)", style="accent"), default="1").strip()
                if raw.lower() in ("b", "back", "q"):
                    break
                try:
                    k = int(raw) - 1
                    if not 0 <= k < len(rts):
                        raise ValueError
                except ValueError:
                    console.print(Text(f"pick 1–{len(rts)}, or b to go back", style="muted"))
                    continue
                path = os.path.join(ROOT, "data", "notes_pdf", rts[k]["file"])
                args._pdf_bytes = open(path, "rb").read()
                return f"[PDF] {rts[k]['file']}\n\nTechnique under test: {rts[k]['technique']}", rts[k]["title"]
            continue  # back to the main menu prompt
        try:
            idx = int(choice) - 1
            if not 0 <= idx < len(cases):
                raise ValueError
        except ValueError:
            console.print(Text(f"pick 1–{len(cases)}, or p / f / r (q quits)", style="muted"))
            continue
        return cases[idx]["note"], cases[idx]["title"]


# ----------------------------------------------------------------------------- main

def banner(console: Console, args: argparse.Namespace) -> None:
    from clinical_assistant import config
    target = f"Agent Runtime · {args.engine.split('/')[-1]} · {args.location}" if args.deployed else f"local ADK runner · {config.MODEL_NAME} @ {config.MODEL_LOCATION}"
    t = Text()
    t.append(f"{LOGO}  Clinical Assistant", style="title")
    t.append("   physician note → structured initial assessment\n", style="muted")
    t.append(f"   {target}   ·   theme: {args.theme}   ·   T={config.TEMPERATURE} seed={config.SEED} thinking={config.THINKING_LEVEL}", style="muted")
    console.print(Panel(t, border_style="accent", padding=(0, 2)))


async def amain(args: argparse.Namespace) -> int:
    console = Console(theme=rich_theme(PALETTES[args.theme]), highlight=False)
    banner(console, args)
    note, title = choose_note(console, args)
    preview = note.strip()
    if getattr(args, "_pdf_bytes", None):
        try:
            import io
            from pypdf import PdfReader
            text = "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(args._pdf_bytes)).pages)
            preview = f"{note.strip()}\n\n(PDF sent to the model natively; text-layer preview below)\n\n{text.strip()[:2500]}"
        except Exception:
            pass
    console.print(panel(Text(preview, style="default"), f"Physician note · {title}", padding=(0, 2)))
    if args.runs and args.runs > 1:
        await run_consistency(note, console, args)
        return 0
    result = await run_once(note, console, args)
    if result["error"]:
        console.print(Panel(Text(result["error"], style="danger"), title="Error", border_style="danger"))
        return 1
    if not result["assessment"]:
        console.print(Panel(Text(f"Could not parse assessment: {result['parse_error']}", style="danger"), title="Error", border_style="danger"))
        return 1
    render_assessment(result["assessment"], console)
    return 0


def main() -> None:
    from clinical_assistant import config  # noqa: F401  (loads clinical_assistant/.env so GOOGLE_CLOUD_PROJECT/LOCATION defaults resolve)

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", help="gold case id from evals/cases/")
    ap.add_argument("--note", help="path to a note file, or inline note text")
    ap.add_argument("--runs", type=int, default=1, help="re-run the note N times and show agreement")
    ap.add_argument("--show-last", action="store_true", help="in --runs mode, also render the last assessment")
    ap.add_argument("--deployed", action="store_true", help="query the Agent Runtime instance instead of the local agent")
    ap.add_argument("--engine", default=None, help="Agent Runtime resource name (default: .agent_engine_resource)")
    ap.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT"))
    ap.add_argument("--location", default=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"))
    ap.add_argument("--theme", choices=sorted(PALETTES), default="clinical")
    args = ap.parse_args()
    if args.deployed and not args.project:
        sys.exit("--deployed needs --project or GOOGLE_CLOUD_PROJECT (see clinical_assistant/.env)")
    if args.deployed and not args.engine:
        p = os.path.join(ROOT, ".agent_engine_resource")
        if not os.path.exists(p):
            sys.exit("--deployed needs --engine or a .agent_engine_resource file (run scripts/deploy_agent_engine.sh)")
        args.engine = open(p).read().strip()
    try:
        sys.exit(asyncio.run(amain(args)))
    except KeyboardInterrupt:
        sys.exit(130)
    except EOFError:
        sys.exit(0)


if __name__ == "__main__":
    main()
