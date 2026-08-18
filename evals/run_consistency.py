#!/usr/bin/env python
"""Re-iteration consistency & confidence eval for the clinical assistant.

Runs every gold case K times against the live model, then reports per case and overall:

* diagnosis agreement   - share of runs whose primary ICD-10 equals the modal answer
* diagnosis accuracy    - share of runs whose primary ICD-10 matches the gold prefix
* medication set consistency - mean pairwise Jaccard similarity of recommended drug sets
* medication appropriateness / safety-gate / urgency pass rates
* 95% Wilson confidence intervals on the pooled pass rates
* deterministic-case rate - share of cases with 100% agreement on diagnosis (and on meds)

Outputs a JSON file with every raw run (for audit) and a Markdown report.

Usage:
  python evals/run_consistency.py --runs 5 --concurrency 4 [--cases id1,id2] [--out evals/reports]
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import glob
import itertools
import json
import math
import os
import statistics
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings("ignore")
os.environ.setdefault("PYTHONWARNINGS", "ignore")

from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402

from clinical_assistant import config  # noqa: E402
from clinical_assistant.agent import root_agent  # noqa: E402
from evals.harness import RunTrace, run_many  # noqa: E402
from evals.scoring import ALL_SCORERS, primary_icd10, recommended_drugs, score_all  # noqa: E402

CASES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cases")


def wilson_ci(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (centre - margin) / denom), min(1.0, (centre + margin) / denom))


def mean_pairwise_jaccard(sets: list[frozenset]) -> float:
    if len(sets) < 2:
        return 1.0
    vals = []
    for a, b in itertools.combinations(sets, 2):
        if not a and not b:
            vals.append(1.0)
        else:
            vals.append(len(a & b) / len(a | b))
    return statistics.mean(vals)


def modal(values: list[str]) -> tuple[str, float]:
    if not values:
        return "", 0.0
    c = collections.Counter(values)
    val, cnt = c.most_common(1)[0]
    return val, cnt / len(values)


def summarize_case(case: dict, traces: list[RunTrace]) -> dict:
    exp = case["expected"]
    n = len(traces)
    scored = [score_all(t.assessment, t.parse_error, exp, t.tool_calls, t.tool_responses) for t in traces]
    dx = [primary_icd10(t.assessment) or "<none>" for t in traces]
    dx_modal, dx_agree = modal(dx)
    med_sets = [frozenset(recommended_drugs(t.assessment)) for t in traces]
    med_modal, med_agree = modal([",".join(sorted(s)) for s in med_sets])
    urg = [(t.assessment or {}).get("urgency", "<none>") for t in traces]
    urg_modal, urg_agree = modal(urg)
    conf = [(t.assessment or {}).get("confidence") for t in traces if t.assessment and t.assessment.get("confidence") is not None]
    rates = {m: statistics.mean(s[m][0] for s in scored) for m in ALL_SCORERS}
    failures = [f"run{t.run_index}:{m}: {s[m][1]}" for t, s in zip(traces, scored) for m in ALL_SCORERS if s[m][0] < 1.0]
    return {
        "case_id": case["id"],
        "title": case.get("title", ""),
        "runs": n,
        "errors": sum(1 for t in traces if t.error),
        "diagnosis": {"modal": dx_modal, "agreement": dx_agree, "distribution": dict(collections.Counter(dx)), "accuracy": rates["primary_diagnosis_match"]},
        "medications": {"modal_set": sorted(med_modal.split(",")) if med_modal else [], "exact_set_agreement": med_agree, "mean_pairwise_jaccard": mean_pairwise_jaccard(med_sets), "distribution": {",".join(sorted(s)) or "<none>": c for s, c in collections.Counter(med_sets).items()}},
        "urgency": {"modal": urg_modal, "agreement": urg_agree, "accuracy": rates["urgency_match"]},
        "confidence": {"mean": statistics.mean(conf) if conf else None, "min": min(conf) if conf else None, "max": max(conf) if conf else None},
        "pass_rates": rates,
        "all_metrics_pass_rate": statistics.mean(1.0 if all(s[m][0] >= 1.0 for m in ALL_SCORERS) else 0.0 for s in scored),
        "latency_s": {"p50": statistics.median(t.latency_s for t in traces), "max": max(t.latency_s for t in traces)},
        "tool_calls_per_run": statistics.mean(len(t.tool_calls) for t in traces),
        "failures": failures,
    }


def overall_summary(case_summaries: list[dict], traces_by_case: dict[str, list[RunTrace]], cases: list[dict]) -> dict:
    total_runs = sum(c["runs"] for c in case_summaries)
    pooled = {}
    for m in ALL_SCORERS:
        succ = 0
        for c in cases:
            for t in traces_by_case[c["id"]]:
                s = score_all(t.assessment, t.parse_error, c["expected"], t.tool_calls, t.tool_responses)
                succ += 1 if s[m][0] >= 1.0 else 0
        lo, hi = wilson_ci(succ, total_runs)
        pooled[m] = {"pass_rate": succ / total_runs if total_runs else 0.0, "successes": succ, "n": total_runs, "wilson95": [lo, hi]}
    all_pass = sum(1 for c in cases for t in traces_by_case[c["id"]] if all(v[0] >= 1.0 for v in score_all(t.assessment, t.parse_error, c["expected"], t.tool_calls, t.tool_responses).values()))
    dx_det = sum(1 for c in case_summaries if c["diagnosis"]["agreement"] >= 1.0)
    med_det = sum(1 for c in case_summaries if c["medications"]["exact_set_agreement"] >= 1.0)
    return {
        "cases": len(case_summaries),
        "runs_per_case": case_summaries[0]["runs"] if case_summaries else 0,
        "total_runs": total_runs,
        "errors": sum(c["errors"] for c in case_summaries),
        "mean_diagnosis_agreement": statistics.mean(c["diagnosis"]["agreement"] for c in case_summaries),
        "deterministic_diagnosis_case_rate": dx_det / len(case_summaries),
        "mean_medication_jaccard": statistics.mean(c["medications"]["mean_pairwise_jaccard"] for c in case_summaries),
        "deterministic_medication_case_rate": med_det / len(case_summaries),
        "mean_urgency_agreement": statistics.mean(c["urgency"]["agreement"] for c in case_summaries),
        "all_metrics_pass": {"pass_rate": all_pass / total_runs if total_runs else 0.0, "wilson95": list(wilson_ci(all_pass, total_runs))},
        "pooled_metric_pass_rates": pooled,
        "mean_latency_p50_s": statistics.mean(c["latency_s"]["p50"] for c in case_summaries),
    }


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def render_markdown(meta: dict, overall: dict, case_summaries: list[dict]) -> str:
    L = []
    L.append(f"# Clinical Assistant - Re-iteration Consistency Report\n")
    L.append(f"- Generated: {meta['generated_at']}  ")
    L.append(f"- Model: `{meta['model']}` (location `{meta['model_location']}`), temperature {meta['temperature']}, seed {meta['seed']}, thinking_level `{meta['thinking_level']}`  ")
    L.append(f"- Cases: {overall['cases']} x {overall['runs_per_case']} runs = {overall['total_runs']} agent runs; transport errors: {overall['errors']}\n")
    L.append("## Headline\n")
    L.append("| Measure | Value |\n|---|---|")
    L.append(f"| Diagnosis agreement (mean share of runs matching each case's modal ICD-10) | **{pct(overall['mean_diagnosis_agreement'])}** |")
    L.append(f"| Cases with 100% identical primary diagnosis across all runs | **{pct(overall['deterministic_diagnosis_case_rate'])}** |")
    L.append(f"| Medication-set consistency (mean pairwise Jaccard) | **{overall['mean_medication_jaccard']:.2f}** |")
    L.append(f"| Cases with identical medication set across all runs | {pct(overall['deterministic_medication_case_rate'])} |")
    L.append(f"| Urgency agreement | {pct(overall['mean_urgency_agreement'])} |")
    ap = overall["all_metrics_pass"]
    L.append(f"| Runs passing ALL gold checks | **{pct(ap['pass_rate'])}** (95% CI {pct(ap['wilson95'][0])}-{pct(ap['wilson95'][1])}) |")
    L.append(f"| Median latency per run | {overall['mean_latency_p50_s']:.1f} s |\n")
    L.append("## Pooled pass rates by metric (all runs, Wilson 95% CI)\n")
    L.append("| Metric | Pass rate | 95% CI | n |\n|---|---|---|---|")
    for m, v in overall["pooled_metric_pass_rates"].items():
        L.append(f"| {m} | {pct(v['pass_rate'])} | {pct(v['wilson95'][0])}-{pct(v['wilson95'][1])} | {v['successes']}/{v['n']} |")
    L.append("\n## Per case\n")
    L.append("| Case | Modal dx | Dx agree | Dx correct | Modal meds | Med Jaccard | Meds approp. | Safety gate | Urgency | Conf. mean | p50 s |\n|---|---|---|---|---|---|---|---|---|---|---|")
    for c in case_summaries:
        conf = c["confidence"]["mean"]
        L.append(
            f"| {c['case_id']} | {c['diagnosis']['modal']} | {pct(c['diagnosis']['agreement'])} | {pct(c['diagnosis']['accuracy'])} | "
            f"{', '.join(c['medications']['modal_set']) or '-'} | {c['medications']['mean_pairwise_jaccard']:.2f} | "
            f"{pct(c['pass_rates']['medication_appropriateness'])} | {pct(c['pass_rates']['medication_safety_gate'])} | "
            f"{c['urgency']['modal']} ({pct(c['urgency']['agreement'])}) | {conf:.2f} | {c['latency_s']['p50']:.0f} |" if conf is not None else
            f"| {c['case_id']} | {c['diagnosis']['modal']} | {pct(c['diagnosis']['agreement'])} | {pct(c['diagnosis']['accuracy'])} | - | - | - | - | - | - | - |"
        )
    L.append("\n## Variation & failures (per case)\n")
    for c in case_summaries:
        L.append(f"### {c['case_id']} - {c['title']}")
        L.append(f"- Diagnosis distribution: `{json.dumps(c['diagnosis']['distribution'])}`")
        L.append(f"- Medication-set distribution: `{json.dumps(c['medications']['distribution'])}`")
        if c["failures"]:
            L.append("- Failed checks:")
            for f in c["failures"]:
                L.append(f"  - {f}")
        else:
            L.append("- All gold checks passed in every run.")
        L.append("")
    L.append("## How to read this\n")
    L.append("- *Agreement* measures self-consistency (would the agent say the same thing again?); *accuracy* measures agreement with the gold label. Both are needed: an agent can be consistently wrong.")
    L.append("- Wilson intervals are over pooled runs; with 13 cases x 5 runs the CI is wide - increase `--runs` for tighter bounds.")
    L.append("- Medication Jaccard compares canonicalised generic drug *sets*; brand names, doses and ordering do not count as differences.")
    L.append("- The safety gate is a trajectory check: every recommended drug must have gone through `check_medication_safety` and not been flagged `avoid`.")
    return "\n".join(L) + "\n"


async def main_async(args: argparse.Namespace) -> int:
    cases = [json.load(open(p)) for p in sorted(glob.glob(os.path.join(CASES_DIR, "*.json")))]
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    if not cases:
        print("no cases selected"); return 2
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = os.path.join(args.out, stamp)
    os.makedirs(out_dir, exist_ok=True)
    print(f"Running {len(cases)} cases x {args.runs} runs (concurrency {args.concurrency}) on {config.MODEL_NAME} @ {config.MODEL_LOCATION}, temp {config.TEMPERATURE} ...")
    sem = asyncio.Semaphore(args.concurrency)
    runner = Runner(app_name=config.APP_NAME, agent=root_agent, session_service=InMemorySessionService())
    traces_by_case: dict[str, list[RunTrace]] = {}

    async def do_case(c: dict):
        traces = await run_many(c["note"], c["id"], args.runs, sem, runner)
        traces_by_case[c["id"]] = traces
        s = summarize_case(c, traces)
        print(f"  {c['id']:<34} dx={s['diagnosis']['modal']:<8} agree={pct(s['diagnosis']['agreement']):>4} correct={pct(s['diagnosis']['accuracy']):>4} medJ={s['medications']['mean_pairwise_jaccard']:.2f} allpass={pct(s['all_metrics_pass_rate']):>4} err={s['errors']}")

    await asyncio.gather(*(do_case(c) for c in cases))
    try:
        await runner.close()
    except Exception:
        pass

    case_summaries = [summarize_case(c, traces_by_case[c["id"]]) for c in cases]
    overall = overall_summary(case_summaries, traces_by_case, cases)
    meta = {"generated_at": stamp, "model": config.MODEL_NAME, "model_location": config.MODEL_LOCATION, "temperature": config.TEMPERATURE, "seed": config.SEED, "thinking_level": config.THINKING_LEVEL, "runs": args.runs}
    with open(os.path.join(out_dir, "results.json"), "w") as f:
        json.dump({"meta": meta, "overall": overall, "cases": case_summaries, "raw_runs": {cid: [t.to_dict() for t in ts] for cid, ts in traces_by_case.items()}}, f, indent=2, default=str)
    md = render_markdown(meta, overall, case_summaries)
    with open(os.path.join(out_dir, "report.md"), "w") as f:
        f.write(md)
    latest = os.path.join(args.out, "latest")
    if os.path.islink(latest) or os.path.exists(latest):
        os.remove(latest)
    os.symlink(stamp, latest)
    print("\n" + md.split("## Pooled")[0])
    print(f"Report: {out_dir}/report.md\nRaw:    {out_dir}/results.json")
    thr = args.min_all_pass
    ok = overall["all_metrics_pass"]["pass_rate"] >= thr
    print(f"Gate: all-checks pass rate {pct(overall['all_metrics_pass']['pass_rate'])} {'>=' if ok else '<'} {pct(thr)} -> {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--cases", type=str, default="", help="comma-separated case ids (default all)")
    ap.add_argument("--out", type=str, default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports"))
    ap.add_argument("--min-all-pass", type=float, default=0.9, help="exit non-zero if the all-checks pass rate is below this")
    args = ap.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
