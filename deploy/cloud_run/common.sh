# Shared by the scripts here. Usage: export GCP_PROJECT_ID=<project id> first.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID to the Google project ID first}"
REGION=us-west1            # Oregon, next to the Neon database
SERVICE=stratai-api
SITE="${STRATAI_SITE:-mort-stratai}"   # StratAI's own Hosting site; the project's other sites are never touched
SERVICE_ACCOUNT="stratai-api@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
export CLOUDSDK_CORE_PROJECT="$GCP_PROJECT_ID"
# Secret Manager name = environment variable. The first four are required.
REQUIRED_SECRETS=(stratai-database-url=DATABASE_URL stratai-team-join-code=TEAM_JOIN_CODE
  stratai-team-admin-join-code=TEAM_ADMIN_JOIN_CODE stratai-tba-api-key=TBA_API_KEY)
OPTIONAL_SECRETS=(stratai-admin-emails=ADMIN_EMAILS stratai-smtp-from=SMTP_FROM stratai-brevo-api-key=BREVO_API_KEY
  stratai-smtp-host=SMTP_HOST stratai-smtp-username=SMTP_USERNAME stratai-smtp-password=SMTP_PASSWORD)
secret_exists() {  # true when the secret has a usable value
  [ -n "$(gcloud secrets versions list "$1" --filter="state=ENABLED" --limit=1 --format="value(name)" 2>/dev/null || true)" ]
}
