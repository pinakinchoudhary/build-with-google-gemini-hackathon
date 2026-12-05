# Costs

The target was under $40 for the whole hackathon, with a hard ceiling of $100. Everything runs on serverless or
pay-per-use services in `asia-south1`, so an idle day costs close to nothing. The only meaningful variable cost
is Live API tokens, which the app meters and caps.

## Every billable resource

| Resource | Configuration | Idle cost / day | Cost when used |
|---|---|---|---|
| Gemini Live API, `gemini-3.8-live` | per-session tokens, metered by the app | $0 | measured **≈ $0.03 per visit** (2–3 turns); see below |
| Gemini text model, `gemini-3.5-flash` | oversight agent turns | $0 | fractions of a cent per question |
| `gemini-embedding-001` | protocol index built once (~850 passages); one embedding per question | $0 | the build is about $0.01, a question is negligible |
| Cloud Run `asha-tai-voice` | min 0 / max 2 instances, 1 vCPU / 1 GiB, request-based CPU | $0 (scales to zero) | per second while a WebSocket is open; demo use stays inside the monthly free tier |
| Agent Runtime (oversight agent) | min 0 / max 1, 1 vCPU / 2 GiB | $0 (no idle billing, min_instances 0) | per second while answering |
| Gemini Enterprise app | free trial licence (50 seats, until 5 Jan 2027) | $0 | $0 during the trial |
| Firestore (Native, `asia-south1`) | about 10 small collections | $0 (well inside the free tier: 1 GiB, 50k reads/day) | $0 at demo scale |
| BigQuery `asha_tai` | append-only mirror + views; every query capped at 50 MB billed | ~$0 (KB of storage) | first 1 TB of queries per month free |
| Artifact Registry | the voice service images (a few hundred MB) | < $0.01 | — |
| Cloud Build | source deploys | $0 | inside the free build minutes |
| Cloud Storage | Agent Runtime staging bucket | < $0.01 | — |
| Secret Manager | one secret (access code) | $0 (free tier) | — |
| Gemini TTS (eval only, us-central1) | 37 clips + noise voices, generated once | $0 | ≈ $0.10 one-off |

Nothing always-on was created: no Spanner (which is why RAG Engine's default mode wasn't used), no Cloud SQL, no
vector database, no minimum instances, no load balancer.

## Measured model spend

The voice service sums the Live API's per-turn `usage_metadata` (audio in, audio out, text in, text out including
thinking tokens) at list prices:

| Bucket | List price (per 1M tokens) |
|---|---|
| audio in | $3.00 |
| audio out | $12.00 |
| text in | $0.75 |
| text out (incl. thinking) | $4.50 |

- As of 6 Dec 2026, 01:40 IST: **$2.76** estimated model spend over all development, demo and eval sessions
  (93 sessions with usage, including the eval sessions, which came to about $2.60).
- Average **$0.030 per session**, about $0.03 per completed visit.
- Add the one-off Gemini TTS and embedding costs (about $0.10). The rest of the stack sits inside free tiers at this
  scale, so the true bill to date should be well under $5. Confirm it in Billing → Reports.
- Most tokens are text input: every turn re-reads the context (system prompt, tool results). Context compression
  is set at 24k → 12k tokens to keep this flat in long sessions.

`make cost` prints the current estimate. The true figure is in Console → Billing → Reports (group by Service).

## Controls

| Control | Value | Where |
|---|---|---|
| Budget alerts | ₹9,250 (~$100); alerts at 25/50/75/90/100% of actual spend and 50% of forecast | Cloud Billing |
| App-level spend cap | $40 estimated model spend; new sessions are refused above it | `asha_tai/usage.py` |
| Access code | required for every session | Secret Manager → env |
| Session limits | max 2 concurrent, 60 a day, 4-minute session, 30 s silence close | Firestore transaction (`meta/limits`) |
| Cloud Run | max 2 instances, concurrency 10 | `deploy/deploy_voice.sh` |
| Agent Runtime | max 1 instance | `deploy/deploy_oversight.py` |
| BigQuery | `maximum_bytes_billed` 50 MB per query | `asha_tai/store.py` |
| Eval | prints its estimate first, hard stop at `--max-usd` (default $2) | `eval/run.py` |

## At scale (rough)

- At about $0.03 per visit, 1,000 ASHAs × 5 visits a day is about $150 a day in model spend, ₹2.7 per visit at
  ₹92/USD.
- The rest stays small, because Firestore, Cloud Run and BigQuery are priced per use.
- The biggest lever is the context re-read per turn: a shorter system prompt and fewer tool round trips cut text
  input directly.

## Teardown

`make teardown` lists and deletes everything that can bill. It asks you to type `DELETE` first:
- the Cloud Run service and its Artifact Registry repo;
- the Agent Runtime resource;
- the secret;
- the BigQuery dataset;
- the staging and source buckets.

It deliberately leaves these for the console:
- the Firestore database (no idle cost);
- the Gemini Enterprise app (the trial ends 5 Jan 2027);
- the budget;
- the service accounts.

Run it after Demo Day (19 Dec 2026).
