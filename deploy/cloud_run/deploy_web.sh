#!/usr/bin/env bash
# Builds the web app and deploys it to StratAI's own Firebase Hosting site. Other sites in the project are not touched.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
firebase() { npx -y firebase-tools@15 "$@" --project "$GCP_PROJECT_ID"; }
firebase hosting:sites:get "$SITE" >/dev/null 2>&1 || firebase hosting:sites:create "$SITE"
firebase target:clear hosting stratai >/dev/null 2>&1 || true
firebase target:apply hosting stratai "$SITE"
(cd frontend && npm ci && npm run build)
firebase deploy --only hosting:stratai
echo "Open https://${SITE}.web.app"
