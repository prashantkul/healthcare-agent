# Killercoda scenario

`clinical-agent-demo/` is an interactive version of `DEMO_RUNBOOK.md` for
[Killercoda](https://killercoda.com): step-by-step instructions on the left,
a live Ubuntu terminal on the right, with click-to-run commands.

## How it works

- `index.json` — scenario definition: intro + 6 steps + finish, `ubuntu` backend
- `setup.sh` — background script run at scenario start: installs the gcloud CLI,
  clones this repo (public HTTPS), creates the venv, installs requirements.
  Step 1 waits on the `/opt/.setup-done` marker it leaves behind.
- `stepN.md` — the acts from the runbook. Code blocks tagged `{{exec}}` run in the
  terminal on click; `{{copy}}`-tagged ones (e.g. `export PROJECT_ID=...`) need
  editing first.

The learner authenticates with **their own** GCP account via
`gcloud auth application-default login --no-launch-browser` (device-flow: open URL,
paste code) and their own project — no credentials are baked into the scenario.
The finish page has them revoke ADC before leaving, since the VM is shared
infrastructure. All model calls are live Vertex AI calls billed to their project.

## Publishing

Killercoda serves scenarios from a GitHub repo you link at
<https://killercoda.com/creators> (one linked repo per account; it must be
readable by Killercoda — public is simplest).

Two options:

1. **Dedicated scenarios repo (recommended, matches Killercoda convention):**
   create e.g. `prashantkul/killercoda-scenarios`, copy `clinical-agent-demo/`
   into its root, push, link that repo. The scenario appears at
   `https://killercoda.com/<your-profile>/scenario/clinical-agent-demo`.
2. **Link this repo directly:** Killercoda discovers directories containing an
   `index.json`. Verify after linking that the nested `killercoda/clinical-agent-demo`
   path is picked up; if it isn't, fall back to option 1.

Pushed changes go live on the next scenario start (Killercoda pulls on launch).

## Constraints to know

- Free-tier sessions are time-limited (~1 hour) and the VM is wiped afterwards —
  fine for this demo (~15 min including setup).
- Background setup takes ~2 minutes (apt + pip); the intro text covers the wait.
- `--deployed` (Act 5, optional) requires an Agent Runtime engine already deployed
  in the learner's project; the step shows how to point at it.
