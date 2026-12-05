# ASHA तAI — Architecture

```
 ASHA's phone (browser PWA)                         Medical Officer (Gemini Enterprise app)
 ┌──────────────────────────┐                        ┌─────────────────────────────────────┐
 │ mic → AudioWorklet 16 kHz│                        │ "Show pending referrals"            │
 │ speaker ← 24 kHz PCM     │                        │ "Approve Sunita Devi's referral"    │
 │ triage card, action trail│                        └──────────────────┬──────────────────┘
 └────────────┬─────────────┘                                           │ Gemini Enterprise calls it
              │ WebSocket (binary PCM + JSON events)                    ▼
              ▼                                        ┌─────────────────────────────────────┐
 ┌──────────────────────────────────────────┐          │ Agent Runtime (asia-south1)         │
 │ Cloud Run: asha-tai-voice (asia-south1)  │          │ ADK agent "ASHA तAI Oversight"      │
 │ FastAPI + ADK Runner.run_live()          │          │ gemini-3.5-flash                    │
 │  ├─ access code, limits, spend cap       │          │ tools: list_pending_referrals,      │
 │  ├─ confirm gate (server-side)           │          │   get_referral (evidence first),    │
 │  ├─ field tools (BLOCKING)               │          │   approve_referral, send_back_...,  │
 │  └─ Firestore on_snapshot(referrals) ────┼──┐       │   supervisor_report (5 named SQL)   │
 └────────────┬─────────────────────────────┘  │       └──────────┬──────────────────────────┘
              │ Live API (bidi audio)          │                  │
              ▼                                │                  │
   gemini-3.8-live (asia-south1)               │                  │
                                               ▼                  ▼
                         ┌─────────────────────────────────────────────────────┐
                         │ Firestore (default), asia-south1 — system of record │
                         │ ashas, facilities, doctors, patients, visits,       │
                         │ referrals, claims, pending, actions, usage, meta    │
                         └──────────────────────────┬──────────────────────────┘
                                                    │ append-only mirror (every write)
                                                    ▼
                         ┌─────────────────────────────────────────────────────┐
                         │ BigQuery asha_tai: tables + <table>_latest views    │
                         │ (supervisor reports; parameterised named queries)   │
                         └─────────────────────────────────────────────────────┘
```

## Why two agents

The phone needs a long-lived WebSocket that streams audio both ways, so the field agent runs on Cloud Run with
ADK's `run_live()`. Gemini Enterprise can only call agents hosted on Agent Runtime, so the Medical Officer's
agent is a separate ADK agent deployed there and registered in the Gemini Enterprise app. The two never call
each other: Firestore is the contract between them. When the doctor approves, the referral document changes,
the voice service's Firestore listener fires, and a `[SYSTEM EVENT]` is pushed into the ASHA's live session so
तAI says it aloud. A decision made while the ASHA was offline is announced at the start of her next session.

## Voice loop

| Piece | Setting | Why |
|---|---|---|
| Model | `gemini-3.8-live`, Live API, `asia-south1` | native audio in/out, Indian region for latency and data residency |
| Input | 16 kHz PCM16, 100 ms chunks from an AudioWorklet | Live API input format |
| Output | 24 kHz PCM16, ring-buffer AudioWorklet; flushed on `interrupted` | barge-in stops playback at once |
| VAD | start sensitivity LOW, end sensitivity LOW, prefix 200 ms, silence 900 ms | fewer false triggers from steady noise; keeps "145… nahi, 155" in one turn. Competing *speech* (TV, people nearby) keeps the turn open; see push-to-talk |
| Push-to-talk (opt-in, "Noisy room") | the phone sends silence unless the mic is held | background voices are never sent, and the turn ends on release (eval: first reply ~3 s instead of ~17–23 s with TV/chatter) |
| Transcription | input `language_codes=[hi-IN, mr-IN, en-IN]` + custom vocabulary (patient and village names); output transcription on | captions, trail, confirm gate |
| Context | compression trigger 24k → 12k tokens; session resumption on | sessions stay cheap |
| Tools | every `FunctionTool` has `behavior=BLOCKING` | the model waits for the tool result before speaking |

## Guardrails (where each one is enforced)

| Guardrail | Enforced in |
|---|---|
| Triage level comes only from rules | `asha_tai/rules/engine.py` + `danger_signs.yaml` (each rule has a source document and page). No tool takes a level as an argument. |
| Missing / implausible vital → ask, never GREEN | `engine.validate_vitals`, `evaluate()` returns `needs_clarification` |
| Mid-sentence corrections | prompt (last value wins) + `heard_corrections` stored on the visit for audit |
| Confirm before every write | two-phase write: `prepare_*` creates a `pending` doc only; `commit_action` is refused by the **server** unless the agent's read-back has started and a *new* user utterance that reads as a yes (`is_affirmative`: haan / ho / bana do / save…, no negation) arrived ≥0.8 s later (`asha_tai/session.py`). Background speech after the read-back does not open the gate. |
| Idempotent writes | visit / referral ids derive from the pending id; a repeated commit returns `already_committed` |
| Duplicate visit same day | `prepare_visit` holds it and says so |
| Undo | `undo_last_action` deletes what was created and restores the patient's previous fields |
| Doctor sees evidence before deciding | `approve_referral` / `send_back_referral` refuse unless `get_referral` was called for that id (this session or within 1 h) |
| No free-form SQL | supervisor reports are 5 named, parameterised queries (`asha_tai/tools/reports.py`), `maximum_bytes_billed` 50 MB |
| Scheme amounts only from rules | `asha_tai/rules/schemes.yaml` (sources + retrieval date); prompt forbids amounts not returned by a tool |
| Protocol answers only from documents | `search_protocols` returns passages with document and page; prompt forbids answering from model knowledge |
| Spend and abuse | access code (Secret Manager), max 2 concurrent / 60 a day sessions, 4-min session, 30 s silence close, app-level $40 cap from token usage (`asha_tai/usage.py`) |

## Data model (Firestore)

| Collection | Key fields |
|---|---|
| `ashas` | name, villages, district, state, language, facility |
| `facilities`, `doctors` | facility name and Medical Officer (synthetic) |
| `patients` | name, village, age, LMP, gravida, last_vitals, risk_level, next_visit_due, flags |
| `pending` | kind (visit / referral / claim), payload, read_back, created_at, session |
| `visits` | patient_id, vitals, symptoms, triage_level, rules_fired, heard_corrections |
| `referrals` | patient_id, facility, status (pending_approval / approved / sent_back), evidence, decided_by, note |
| `claims` | patient_id, scheme, amount, status |
| `actions` | the trail shown on the phone (tool, outcome, summary, latency) |
| `usage` | per-session token buckets and estimated USD |
| `meta` | `spend` counter, session limits, data epoch |

BigQuery holds an append-only copy (`id, op, epoch, written_at, data JSON`) of patients, visits, referrals,
claims, actions and usage. `<table>_latest` views pick the newest row per id for the current data epoch
(bumped on every demo reset).

## Protocol search

The five text-layer source PDFs are split into ~900-character passages and embedded once with
`gemini-embedding-001` (768 dims). Passages and float16 vectors ship in the container (`data/index/protocols.json`);
a query is one embedding call plus a dot product. No vector database, nothing running when idle.

## Deployment

| Service | Command | Settings |
|---|---|---|
| Voice (Cloud Run) | `make deploy-voice` | min 0 / max 2 instances, 1 vCPU / 1 GiB, CPU throttled, timeout 600 s, runtime SA `asha-tai-runtime`, build SA `asha-tai-build`, access code from Secret Manager |
| Oversight (Agent Runtime) | `make deploy-oversight` | min 0 / max 1, 1 vCPU / 2 GiB; update keeps the same resource id, so the Gemini Enterprise registration stays valid |
| Data | `make seed`, `make bq-setup` | synthetic seed, idempotent |

No service-account keys exist: Application Default Credentials locally, the runtime service account in the cloud.
