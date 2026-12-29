#!/usr/bin/env bash
# One-time setup of the Google project for StratAI. Safe to run again: it keeps whatever already exists.
# Secret values are typed here, hidden, and go straight to Secret Manager. Nothing else in the project is changed.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

echo "Turning on the Google services StratAI needs..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com firebasehosting.googleapis.com iam.googleapis.com

if ! gcloud iam service-accounts describe "$SERVICE_ACCOUNT" >/dev/null 2>&1; then
  echo "Creating the account the API runs as (it can read StratAI's secrets and nothing else)..."
  gcloud iam service-accounts create stratai-api --display-name="StratAI API"
fi

# `gcloud run deploy --source` builds as the project's default compute account, which newer projects give no rights.
NUMBER=$(gcloud projects describe "$GCP_PROJECT_ID" --format="value(projectNumber)")
gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" --condition=None --quiet \
  --member="serviceAccount:${NUMBER}-compute@developer.gserviceaccount.com" --role=roles/run.builder >/dev/null

ask() {  # ask <secret name> <variable> <required|optional>
  local name=$1 variable=$2 need=$3 value
  if secret_exists "$name"; then
    echo "  $variable: already saved, kept"
  else
    read -rsp "  $variable ($need; typing stays hidden, Enter to skip): " value; echo
    value="${value#"${value%%[![:space:]]*}"}"; value="${value%"${value##*[![:space:]]}"}"  # a pasted space or newline
    if [ -z "$value" ]; then
      [ "$need" = optional ] || { echo "  $variable is required. Run this again when you have it."; exit 1; }
      return 0
    fi
    gcloud secrets describe "$name" >/dev/null 2>&1 || gcloud secrets create "$name" --replication-policy=automatic >/dev/null
    printf '%s' "$value" | gcloud secrets versions add "$name" --data-file=- >/dev/null
    echo "  $variable: saved"
  fi
  for i in 1 2 3 4 5; do  # a new service account can take a few seconds to be recognised
    gcloud secrets add-iam-policy-binding "$name" --member="serviceAccount:$SERVICE_ACCOUNT" \
      --role=roles/secretmanager.secretAccessor >/dev/null 2>&1 && return 0
    sleep 5
  done
  echo "  Could not let the API read $name. Run this again."; exit 1
}
echo "Copy each value from Render > stratai-api > Environment. TBA_API_KEY is a Read API key from thebluealliance.com/account:"
for pair in "${REQUIRED_SECRETS[@]}"; do ask "${pair%%=*}" "${pair##*=}" required; done
for pair in "${OPTIONAL_SECRETS[@]}"; do ask "${pair%%=*}" "${pair##*=}" optional; done
echo "Setup done. Next: deploy/cloud_run/deploy_api.sh"
