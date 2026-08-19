# Connect to Google Cloud

First, wait for the background install to finish:

```bash
while [ ! -f /opt/.setup-done ]; do echo "installing…"; sleep 5; done; echo "READY"
```{{exec}}

Log in with Application Default Credentials — this prints a URL: open it in a new
browser tab, approve, and paste the code back into the terminal:

```bash
gcloud auth application-default login --no-launch-browser
```{{exec}}

Point the demo at **your** project (edit before running):

```bash
export PROJECT_ID=your-project-id
```{{copy}}

```bash
gcloud auth application-default set-quota-project $PROJECT_ID
cd /root/healthcare-agent
sed "s/YOUR_PROJECT_ID/$PROJECT_ID/" .env.example > clinical_assistant/.env
source .venv/bin/activate
```{{exec}}

Smoke test — one uncomplicated pneumonia case (~30s):

```bash
python -m demo.cli --case cap_healthy_adult --theme midnight
```{{exec}}

If you see a structured assessment with a green urgency badge, you're live. The model
is `gemini-3.7-flash` on the Vertex `global` endpoint, `T=0`, fixed seed — that
configuration is the whole point of Act 2.
