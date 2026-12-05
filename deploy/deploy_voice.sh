#!/usr/bin/env bash
# Deploy the voice service to Cloud Run (scale to zero; max 2 instances; long timeout for WebSockets).
set -euo pipefail
cd "$(dirname "$0")/.."
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT}"
REGION="${REGION:-asia-south1}"
SA="asha-tai-runtime@${GOOGLE_CLOUD_PROJECT}.iam.gserviceaccount.com"
gcloud run deploy asha-tai-voice --quiet \
  --project "$GOOGLE_CLOUD_PROJECT" --region "$REGION" --source . \
  --service-account "$SA" --build-service-account "projects/${GOOGLE_CLOUD_PROJECT}/serviceAccounts/asha-tai-build@${GOOGLE_CLOUD_PROJECT}.iam.gserviceaccount.com" \
  --min-instances 0 --max-instances 2 --concurrency 10 \
  --cpu 1 --memory 1Gi --cpu-throttling --timeout 600 \
  --no-session-affinity \
  --allow-unauthenticated \
  --set-env-vars "GOOGLE_CLOUD_PROJECT=${GOOGLE_CLOUD_PROJECT},GOOGLE_CLOUD_LOCATION=${REGION},GOOGLE_GENAI_USE_ENTERPRISE=TRUE,LIVE_MODEL=${LIVE_MODEL:-gemini-3.8-live},TEXT_MODEL=${TEXT_MODEL:-gemini-3.5-flash},SPEND_CAP_USD=${SPEND_CAP_USD:-40},BQ_DATASET=asha_tai" \
  --set-secrets "ACCESS_CODE=asha-tai-access-code:latest" \
  --labels app=asha-tai
gcloud run services describe asha-tai-voice --project "$GOOGLE_CLOUD_PROJECT" --region "$REGION" --format 'value(status.url)'
