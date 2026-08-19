# Act 2 — determinism: five runs, one answer

The customer question this demo answers: *"If I run it again, do I get the same
diagnosis?"* Don't argue — measure. Rerun the same note **five times, live**:

```bash
python -m demo.cli --case strep_pcn_anaphylaxis --runs 5 --show-last --theme midnight
```{{exec}}

This takes a minute or two (five real model calls). While it runs, the config doing the
work — from `clinical_assistant/.env`:

- `temperature=0.0` + fixed `seed=42` + `thinking_level=low` — lowest-variance decoding
- Deterministic tools anchor every fact, so there's nothing for sampling to disagree about
- Strict `output_schema` — no free-text drift to hide in

The agreement table at the end shows diagnosis / ICD-10 / urgency / medication-set match
rates across runs. At this configuration the JSON comes back **byte-identical**.

In the full eval (195 live runs, 13 cases × 15 runs, Wilson 95% CIs) that held at
13/13 byte-identical — and even *unseeded at T=1*, the clinical decisions stayed stable;
only wording drifted. Same note in, same assessment out: that's what makes it auditable.
