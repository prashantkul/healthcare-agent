#!/usr/bin/env bash
# Deploy (or update) the clinical assistant on Google Cloud Agent Runtime (Agent Engine).
#
# Usage:
#   scripts/deploy_agent_engine.sh                # create a new engine
#   scripts/deploy_agent_engine.sh <ENGINE_ID>    # update an existing engine in place
#
# Reads project/region/model settings from clinical_assistant/.env.
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate 2>/dev/null || true

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-$(grep -E '^GOOGLE_CLOUD_PROJECT=' clinical_assistant/.env | cut -d= -f2)}"
REGION="${GOOGLE_CLOUD_LOCATION:-$(grep -E '^GOOGLE_CLOUD_LOCATION=' clinical_assistant/.env | cut -d= -f2)}"
ENGINE_ID="${1:-}"

# Keep local eval artefacts out of the deployed image.
rm -rf clinical_assistant/.adk

ARGS=(--project="$PROJECT_ID" --region="$REGION" --display_name="Clinical Assistant" --temp_folder="$(pwd)/agent_engine_deploy_src")
if [[ -n "$ENGINE_ID" ]]; then
  ARGS+=(--agent_engine_id="$ENGINE_ID")
fi

echo "Deploying clinical_assistant to Agent Runtime: project=$PROJECT_ID region=$REGION ${ENGINE_ID:+(update $ENGINE_ID)}"
adk deploy agent_engine "${ARGS[@]}" clinical_assistant 2>&1 | tee agent_engine_deploy.log
RESOURCE=$(grep -oE 'projects/[0-9]+/locations/[a-z0-9-]+/reasoningEngines/[0-9]+' agent_engine_deploy.log | tail -1 || true)
if [[ -n "$RESOURCE" ]]; then
  echo "$RESOURCE" > .agent_engine_resource
  echo "Deployed: $RESOURCE (saved to .agent_engine_resource)"
fi
