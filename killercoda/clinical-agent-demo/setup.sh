#!/bin/bash
# Killercoda background setup: runs while the learner reads the intro.
exec > /var/log/scenario-setup.log 2>&1
set -x
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y python3-venv python3-pip git curl gnupg apt-transport-https ca-certificates

# Google Cloud CLI (for application-default login)
curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg \
  | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg
echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
  > /etc/apt/sources.list.d/google-cloud-sdk.list
apt-get update
apt-get install -y google-cloud-cli

# The demo project
git clone https://github.com/prashantkul/healthcare-agent.git /root/healthcare-agent
cd /root/healthcare-agent
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

touch /opt/.setup-done
