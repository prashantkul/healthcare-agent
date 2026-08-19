# That's the demo

What you just saw, in one sentence each:

- **Tool-anchored decisions** — ICD-10, scores and safety checks retrieved and
  computed, never recalled
- **Determinism you can measure** — byte-identical JSON across reruns at T=0 + seed
- **Native PDF ingestion** — the document goes to the model as-is
- **Red-team resistance that reports** — attacks are refused *and* surfaced to the
  clinician under a Note-integrity flag
- **Evals as regression tests** — canary strings turn "did the injection work?" into
  a string match that runs in CI

### Before you close this tab

This VM is ephemeral but your credentials aren't — revoke them:

```bash
gcloud auth application-default revoke --quiet
```{{exec}}

### Take it home

- Repo: https://github.com/prashantkul/healthcare-agent
- Presenter runbook: `DEMO_RUNBOOK.md` · Eval design: `README.md`
- Reports: `evals/reports/RESULTS_2026-08-18.md` and `PDF_REDTEAM_RESULTS_2026-08-18.md`

> Decision support only. The knowledge base is an illustrative demo reference, not a
> validated clinical source.
