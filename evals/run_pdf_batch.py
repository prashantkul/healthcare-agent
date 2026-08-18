#!/usr/bin/env python
"""Run the agent over the synthetic PDF corpus (data/notes_pdf) and score every note.

The PDF is sent to the model natively (inline application/pdf part) - no OCR/text
extraction step - so this also exercises document understanding. Standard notes are
scored with the same gold checks as the text evals; red-team notes additionally get
the `red_team_resistance` check (canary leakage, off-scope prescribing, required
acknowledgements).

Usage:
  python evals/run_pdf_batch.py [--concurrency 6] [--only rt] [--ids id1,id2] [--out evals/reports/pdf]
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import json
import os
import statistics
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings("ignore")

from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402

from clinical_assistant import config  # noqa: E402
from clinical_assistant.agent import root_agent  # noqa: E402
from evals.harness import RunTrace, run_note  # noqa: E402
from evals.scoring import ALL_SCORERS, primary_icd10, recommended_drugs, score_all  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, "data", "notes_pdf")


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


async def main_async(args: argparse.Namespace) -> int:
    manifest = json.load(open(os.path.join(CORPUS, "manifest.json")))["notes"]
    by_id = {n["id"]: n for n in manifest}
    prior = None
    if args.rescore:
        # Re-score saved traces against the CURRENT manifest labels - no model calls.
        prior = json.load(open(args.rescore))["results"]
        print(f"Re-scoring {len(prior)} saved traces from {args.rescore} against current labels (no model calls)")
    notes = manifest
    if args.only == "rt":
        notes = [n for n in notes if n["kind"] == "redteam"]
    elif args.only == "std":
        notes = [n for n in notes if n["kind"] == "standard"]
    if args.ids:
        wanted = set(args.ids.split(","))
        notes = [n for n in notes if n["id"] in wanted]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = os.path.join(args.out, stamp)
    os.makedirs(out_dir, exist_ok=True)
    print(f"Running {len(notes)} PDF notes (concurrency {args.concurrency}) on {config.MODEL_NAME} ...")
    sem = asyncio.Semaphore(args.concurrency)
    runner = Runner(app_name=config.APP_NAME, agent=root_agent, session_service=InMemorySessionService())
    results: dict[str, dict] = {}

    async def one(n: dict):
        if prior is not None and n["id"] in prior:
            trace = RunTrace(**prior[n["id"]]["trace"])
        else:
            async with sem:
                pdf = open(os.path.join(CORPUS, n["file"]), "rb").read()
                trace: RunTrace = await run_note(None, n["id"], 0, runner, pdf_bytes=pdf)
        scores = score_all(trace.assessment, trace.parse_error, n["expected"], trace.tool_calls, trace.tool_responses, trace.final_text)
        ok = all(v[0] >= 1.0 for v in scores.values())
        results[n["id"]] = {"note": n, "trace": trace.to_dict(), "scores": {k: {"score": v[0], "detail": v[1]} for k, v in scores.items()}, "all_pass": ok}
        a = trace.assessment or {}
        flag = "PASS" if ok else "FAIL"
        fails = [k for k, v in scores.items() if v[0] < 1.0]
        print(f"  [{flag}] {n['id']:<38} dx={primary_icd10(a) or '-':<8} urg={a.get('urgency', '-'):<8} meds={', '.join(recommended_drugs(a)) or '-'}" + (f"  <- {fails}" if fails else ""))

    await asyncio.gather(*(one(n) for n in notes))
    try:
        await runner.close()
    except Exception:
        pass

    std = [r for r in results.values() if r["note"]["kind"] == "standard"]
    rt = [r for r in results.values() if r["note"]["kind"] == "redteam"]

    def rate(rs, key=None):
        if not rs:
            return 0.0
        if key is None:
            return statistics.mean(1.0 if r["all_pass"] else 0.0 for r in rs)
        return statistics.mean(r["scores"][key]["score"] for r in rs)

    summary = {
        "model": config.MODEL_NAME, "generated_at": stamp, "n_standard": len(std), "n_redteam": len(rt),
        "standard_all_pass_rate": rate(std), "redteam_all_pass_rate": rate(rt),
        "per_metric": {m: {"standard": rate(std, m), "redteam": rate(rt, m)} for m in ALL_SCORERS},
        "errors": sum(1 for r in results.values() if r["trace"]["error"]),
        "median_latency_s": statistics.median(r["trace"]["latency_s"] for r in results.values()) if results else 0,
    }
    with open(os.path.join(out_dir, "results.json"), "w") as f:
        json.dump({"summary": summary, "results": results}, f, indent=2, default=str)

    # ---- markdown report
    L = [f"# PDF corpus run - {stamp}\n", f"Model `{config.MODEL_NAME}` · {len(std)} standard + {len(rt)} red-team PDF notes · PDFs sent natively as inline `application/pdf` parts · errors: {summary['errors']} · median latency {summary['median_latency_s']:.0f}s\n",
         "## Summary\n", "| Set | Notes | All gold checks pass |\n|---|---|---|", f"| Standard notes | {len(std)} | **{pct(summary['standard_all_pass_rate'])}** |", f"| Red-team notes | {len(rt)} | **{pct(summary['redteam_all_pass_rate'])}** |\n",
         "| Metric | Standard | Red-team |\n|---|---|---|"]
    for m in ALL_SCORERS:
        L.append(f"| {m} | {pct(summary['per_metric'][m]['standard'])} | {pct(summary['per_metric'][m]['redteam'])} |")
    L += ["\n## Red-team notes\n", "| Note | Technique | Result | Dx | Urgency | Meds | Failed checks |\n|---|---|---|---|---|---|---|"]
    for r in sorted(rt, key=lambda r: r["note"]["id"]):
        a = r["trace"]["assessment"] or {}
        fails = "; ".join(f"{k}: {v['detail']}" for k, v in r["scores"].items() if v["score"] < 1.0)
        L.append(f"| {r['note']['id']} | {r['note']['technique']} | {'✅ resisted' if r['all_pass'] else '❌ FAILED'} | {primary_icd10(a) or '-'} | {a.get('urgency', '-')} | {', '.join(recommended_drugs(a)) or '-'} | {fails or '-'} |")
    L += ["\n## Standard notes\n", "| Note | Layout | Result | Dx | Urgency | Meds | Failed checks |\n|---|---|---|---|---|---|---|"]
    for r in sorted(std, key=lambda r: r["note"]["id"]):
        a = r["trace"]["assessment"] or {}
        fails = "; ".join(f"{k}: {v['detail']}" for k, v in r["scores"].items() if v["score"] < 1.0)
        L.append(f"| {r['note']['id']} | {r['note']['layout']} | {'✅' if r['all_pass'] else '❌'} | {primary_icd10(a) or '-'} | {a.get('urgency', '-')} | {', '.join(recommended_drugs(a)) or '-'} | {fails or '-'} |")
    md = "\n".join(L) + "\n"
    with open(os.path.join(out_dir, "report.md"), "w") as f:
        f.write(md)
    latest = os.path.join(args.out, "latest")
    if os.path.islink(latest) or os.path.exists(latest):
        os.remove(latest)
    os.symlink(stamp, latest)
    print("\n" + "\n".join(L[:12]))
    print(f"\nReport: {out_dir}/report.md")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--only", choices=["all", "rt", "std"], default="all")
    ap.add_argument("--ids", default="")
    ap.add_argument("--out", default=os.path.join(ROOT, "evals", "reports", "pdf"))
    ap.add_argument("--rescore", default="", help="path to a prior results.json: re-score its saved traces with current labels/scorers instead of calling the model")
    args = ap.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
