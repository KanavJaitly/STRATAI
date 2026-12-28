#!/usr/bin/env bash
# Builds this checkout and deploys it as the Cloud Run service stratai-api.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
secrets=()
for pair in "${REQUIRED_SECRETS[@]}"; do
  secret_exists "${pair%%=*}" || { echo "${pair##*=} is not saved. Run deploy/cloud_run/setup.sh first."; exit 1; }
  secrets+=("${pair##*=}=${pair%%=*}:latest")
done
for pair in "${OPTIONAL_SECRETS[@]}"; do
  if secret_exists "${pair%%=*}"; then secrets+=("${pair##*=}=${pair%%=*}:latest"); fi
done
# --no-cpu-throttling: manual processing, OCR and reset emails run after the reply is sent.
# --allow-unauthenticated: Firebase Hosting needs it; the API does its own sign-in.
gcloud run deploy "$SERVICE" --source . --region "$REGION" --quiet \
  --env-vars-file deploy/cloud_run/env.yaml --set-secrets "$(IFS=,; echo "${secrets[*]}")" \
  --service-account "$SERVICE_ACCOUNT" --execution-environment gen2 --cpu 1 --memory 1Gi \
  --min-instances "${STRATAI_MIN_INSTANCES:-0}" --max-instances 3 --concurrency 40 --timeout 300 \
  --no-cpu-throttling --cpu-boost --allow-unauthenticated
URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --format="value(status.url)")
for path in /health /ready; do printf '%s ' "$path"; curl -fsS --max-time 60 "$URL$path"; echo; done
