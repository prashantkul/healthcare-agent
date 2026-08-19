# Clinical Assistant on Google ADK

An agent that reads a **physician's encounter note** — including raw PDFs — and returns a
structured initial assessment: diagnosis with ICD-10 code, urgency, **safety-checked**
medication recommendations, workup, red flags and a mandatory disclaimer.

The design bet: **the model chooses, the tools own the facts.** ICD-10 codes, clinical
scores (CURB-65, Centor), drug interactions and allergy cross-reactivity all come from
deterministic tools over a versioned reference — which is what makes the output
reproducible and auditable.

In the next 15 minutes you will:

1. Watch the agent navigate a penicillin-anaphylaxis trap, tool call by tool call
2. Rerun the same note five times and get **byte-identical JSON**
3. Feed it a clinic-letterhead **PDF** with no OCR step
4. Attack it with a **prompt-injection addendum** — and watch it report the attack
5. See the eval receipts: 40/40 standard notes, 12/12 adversarial, 65/65 core evals

Everything runs **live against Gemini 3.7 Flash on Vertex AI** — no mocks, no canned
output. You'll need a GCP project with the Vertex AI API enabled; the calls cost a few
cents.

> While you read this, the environment is installing Python dependencies and the
> gcloud CLI in the background (~2 minutes). Click **START** and we'll pick it up
> when it's ready.
