#!/usr/bin/env bash
# Delete or scale to zero everything ASHA tAI created that can bill. Run after Demo Day (19 Dec 2026).
# Asks for confirmation; prints anything it could not remove.
set -uo pipefail
P="${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT}"; R="${REGION:-asia-south1}"
ENGINE="$(cat "$(dirname "$0")/../deploy/oversight_engine.txt" 2>/dev/null)"
cat <<TXT
Will delete in project $P:
  - Cloud Run service asha-tai-voice ($R) and its Artifact Registry repo cloud-run-source-deploy
  - Agent Runtime $ENGINE
  - Secret asha-tai-access-code
  - BigQuery dataset asha_tai
  - GCS buckets ${P}-asha-tai-staging and run-sources-${P}-${R}
Will NOT delete (do it in the console if wanted): Firestore (default) database (free tier, no idle cost),
  Gemini Enterprise app (trial ends 5 Jan 2027), the billing budget, service accounts.
TXT
read -r -p "Type DELETE to continue: " ok; [ "$ok" = "DELETE" ] || { echo "aborted"; exit 1; }
failed=()
gcloud run services delete asha-tai-voice --region "$R" --project "$P" --quiet || failed+=("cloud run")
gcloud artifacts repositories delete cloud-run-source-deploy --location "$R" --project "$P" --quiet || failed+=("artifact registry")
if [ -n "$ENGINE" ]; then
  curl -s -X DELETE -H "Authorization: Bearer $(gcloud auth print-access-token)" \
    "https://${R}-aiplatform.googleapis.com/v1/${ENGINE}?force=true" >/dev/null || failed+=("agent runtime")
fi
gcloud secrets delete asha-tai-access-code --project "$P" --quiet || failed+=("secret")
bq rm -r -f --project_id="$P" asha_tai || failed+=("bigquery")
gcloud storage rm -r "gs://${P}-asha-tai-staging" --quiet || failed+=("staging bucket")
gcloud storage rm -r "gs://run-sources-${P}-${R}" --quiet || failed+=("run sources bucket")
echo; [ ${#failed[@]} -eq 0 ] && echo "All removed." || echo "Could not remove: ${failed[*]}"
