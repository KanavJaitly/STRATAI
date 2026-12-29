#!/usr/bin/env bash
# Read-only: shows what the Google project already has. Changes nothing and prints no secret.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
set +e
echo "Project:        $(gcloud projects describe "$GCP_PROJECT_ID" --format='value(name)')"
echo "Billing on:     $(gcloud billing projects describe "$GCP_PROJECT_ID" --format='value(billingEnabled)')"
echo "Your roles:     $(gcloud projects get-iam-policy "$GCP_PROJECT_ID" --flatten='bindings[].members' \
  --filter="bindings.members:$(gcloud config get-value account 2>/dev/null)" --format='value(bindings.role)' | tr '\n' ' ')"
echo "Cloud Run:"; gcloud run services list --format='table(metadata.name,region)' --quiet </dev/null 2>&1 | head -20
echo "Hosting sites:"; npx -y firebase-tools@15 hosting:sites:list --project "$GCP_PROJECT_ID" 2>&1 | tail -20
