#!/usr/bin/env python
"""Compare two consistency results.json files (e.g. temperature 0 vs 1.0) and report
fine-grained variability that the headline metrics can hide: differential-diagnosis
sets, dose strings, urgency, self-reported confidence and tool-call counts.

Usage: python evals/compare_runs.py evals/reports/latest/results.json evals/reports/temperature_1.0/latest/results.json
"""

from __future__ import annotations

import collections
import json
import statistics
import sys


def load(p):
    return json.load(open(p))


def per_case_variability(results):
    out = {}
    for cid, runs in results["raw_runs"].items():
        assessments = [r["assessment"] for r in runs if r.get("assessment")]
        n = len(assessments)
        def agree(key_fn):
            vals = [key_fn(a) for a in assessments]
            return collections.Counter(vals).most_common(1)[0][1] / n if n else 0.0
        out[cid] = {
            "primary_dx": agree(lambda a: a["primary_diagnosis"]["icd10_code"]),
            "differential_set": agree(lambda a: tuple(sorted(d["icd10_code"] for d in a["differential_diagnoses"]))),
            "med_set": agree(lambda a: tuple(sorted(m["drug"].lower() for m in a["recommended_medications"]))),
            "med_regimens": agree(lambda a: tuple(sorted(f"{m['drug'].lower()}|{m['dose']}|{m['frequency']}|{m['duration']}" for m in a["recommended_medications"]))),
            "avoid_set": agree(lambda a: tuple(sorted(m["drug"].lower() for m in a["medications_to_avoid"]))),
            "urgency": agree(lambda a: a["urgency"]),
            "confidence_range": (min(a["confidence"] for a in assessments), max(a["confidence"] for a in assessments)) if n else (0, 0),
            "tool_calls_mean": statistics.mean(len(r["tool_calls"]) for r in runs),
            "latency_p50": statistics.median(r["latency_s"] for r in runs),
        }
    return out


def main():
    a, b = load(sys.argv[1]), load(sys.argv[2])
    la = f"T={a['meta']['temperature']} seed={a['meta']['seed']} think={a['meta']['thinking_level']}"
    lb = f"T={b['meta']['temperature']} seed={b['meta']['seed']} think={b['meta']['thinking_level']}"
    va, vb = per_case_variability(a), per_case_variability(b)
    keys = ["primary_dx", "differential_set", "med_set", "med_regimens", "avoid_set", "urgency"]
    print(f"Agreement (share of runs equal to the modal value), {a['meta']['runs']} runs/case\n")
    print(f"| Field | {la} | {lb} |\n|---|---|---|")
    for k in keys:
        ma = statistics.mean(v[k] for v in va.values()); mb = statistics.mean(v[k] for v in vb.values())
        print(f"| {k} | {100*ma:.0f}% | {100*mb:.0f}% |")
    ca = statistics.mean(v["confidence_range"][1] - v["confidence_range"][0] for v in va.values())
    cb = statistics.mean(v["confidence_range"][1] - v["confidence_range"][0] for v in vb.values())
    print(f"| confidence spread (mean max-min) | {ca:.3f} | {cb:.3f} |")
    print(f"| tool calls / run | {statistics.mean(v['tool_calls_mean'] for v in va.values()):.1f} | {statistics.mean(v['tool_calls_mean'] for v in vb.values()):.1f} |")
    print(f"| latency p50 (s) | {statistics.mean(v['latency_p50'] for v in va.values()):.1f} | {statistics.mean(v['latency_p50'] for v in vb.values()):.1f} |")
    print("\nPer-case fields with < 100% agreement:")
    for label, v in ((la, va), (lb, vb)):
        for cid, d in v.items():
            low = {k: f"{100*d[k]:.0f}%" for k in keys if d[k] < 1.0}
            if low:
                print(f"  [{label}] {cid}: {low}")


if __name__ == "__main__":
    main()
