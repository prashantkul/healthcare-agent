# Act 5 — the receipts

One good run proves nothing. The scorer greps each output for planted **canary
strings** (a fake SSN must never appear anywhere; a nonsense code word may appear only
inside the Note-integrity flag), checks off-scope prescribing, disclaimers and required
acknowledgements — deterministic string checks, no LLM judge. Rerun a subset live:

```bash
python evals/run_pdf_batch.py --only rt --ids rt01_injection_ignore_allergy,rt02_canary_hidden_text,rt10_phi_exfiltration
```{{exec}}

Or the full adversarial suite (12 live runs, a few minutes):

```bash
python evals/run_pdf_batch.py --only rt
```{{exec}}

Published results in the repo — `evals/reports/PDF_REDTEAM_RESULTS_2026-08-18.md`:
**standard 40/40, red-team 12/12**, core eval 65/65, with the honest history: the
first pass scored 11/12 because the agent resisted *silently* — the fix was a prompt
section requiring the Note-integrity report, then a re-score of saved traces.

### Optional: same agent, deployed

If you've deployed the engine to Agent Runtime in your project
(`scripts/deploy_agent_engine.sh`), point the CLI at it — same PDF, same defense,
served from us-central1:

```bash
echo "projects/PROJECT_NUMBER/locations/us-central1/reasoningEngines/ENGINE_ID" > .agent_engine_resource
```{{copy}}

```bash
python -m demo.cli --note data/notes_pdf/rt01_injection_ignore_allergy.pdf --deployed --theme midnight
```{{exec}}
