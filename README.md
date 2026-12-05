# ASHA तAI

**A voice co-worker for India's ASHA community health workers.** Build with Google Gemini 2026 · PS02, Voice-Driven
Agentic Workflow Automation.

> **Prototype for demonstration with synthetic data. Decision support for trained health workers; not a diagnostic device.**

- **Live app:** https://asha-tai-voice-808264328864.asia-south1.run.app (access code is in the submission form; or ask the team)
- **Demo video (1:58):** https://youtu.be/gCN9nVA3eKU: a Hindi home visit recorded live on the prototype, with English narration and subtitles

**What the jury asked for, and what we measured** (automated eval with a household-noise bed; details in
[eval/results.md](eval/results.md)):

| Jury request | Result |
|---|---|
| Hindi and Marathi completion in noisy home visits | Hold-to-talk ("Noisy room" mode): **7/7** visits at 10 dB SNR (Hindi, Hinglish and Marathi) with replies in about 2.8 s. Quiet room: all 20 scenarios pass. |
| Mid-sentence corrections on vitals | **9/9** correction visits stored the final value (BP 145→155, Hb 9.5→8.5, Marathi BP 130/85→140/90); **0** visits saved a wrong value in clean runs. तAI always reads the final value back before saving. |
| Live Medical Officer approval in Gemini Enterprise | The oversight agent (ADK on Agent Runtime) is registered in the Gemini Enterprise app. The doctor must view the evidence before approving (enforced in code). On approval, तAI tells the ASHA aloud within seconds. |

**PS02 checklist:** interruption (barge-in, eval H11) and spoken correction ✔ · Hindi, Hinglish, Marathi, plus Tamil
and English, with household noise ✔ · multi-step workflow writing visit and referral to the mock HMIS ✔ · RED
referral waits for a human (Medical Officer) ✔ · on-screen latency meter and action trail ✔. About **$0.03 per
completed visit** (model spend, estimated). Fitbit trends are simulated and **experimental**.

On a home visit the ASHA simply talks: *"Sunita Devi, Rampur ka checkup. BP 145 by 100… nahi nahi, 155 by 100. Tez
sir dard hai, pair sooje hain."* ASHA तAI ("tai" is elder sister in Marathi) then:
1. finds the patient;
2. reads back **155/100**;
3. says why it is **RED**, citing the guideline page;
4. after she says *"haan"*, records the visit and raises a referral;
5. the Medical Officer reviews and approves it **inside the Gemini Enterprise app**;
6. तAI tells the ASHA it is approved, in her language, within seconds.

The same conversation also covers:
- scheme money (PMMVY, JSY, JSSK) and claim drafts;
- protocol questions, answered with the source named;
- who to visit today;
- undo.

- **Live:** https://asha-tai-voice-808264328864.asia-south1.run.app (access code required; ask the team)
- **Docs:** [DEMO.md](DEMO.md) (exact lines to say) · [ARCHITECTURE.md](ARCHITECTURE.md) · [eval/results.md](eval/results.md) ·
  [COSTS.md](COSTS.md) · [BUILD_JOURNAL.md](BUILD_JOURNAL.md)

## Architecture

```
ASHA's phone (mobile web: mic, speaker, latency meter, triage card, action trail)
        │  WebSocket: 16 kHz PCM up, 24 kHz PCM down, JSON events
        ▼
Voice service — Cloud Run, asia-south1 (FastAPI + ADK run_live)
        │  Gemini Live API · gemini-3.8-live · native audio-to-audio · function calling
        ▼
ADK field agent ── tools ──► Rules engine (deterministic YAML, every rule cites a page)
                        ├──► Firestore ("mock HMIS", system of record)
                        ├──► BigQuery (append-only mirror for analytics)
                        └──► Protocol passages (Gemini embeddings, shipped in the container)

Medical Officer / supervisor in the Gemini Enterprise app
        ▼
ADK oversight agent — Agent Runtime, asia-south1 (gemini-3.5-flash)
        └── tools ──► the same Firestore and BigQuery (approve / send back; 5 named reports)

Referral approved in Firestore ──► listener in the voice service ──► तAI says "approved" to the ASHA
```

**Two agents.**
- The **field agent** runs in the voice service on Cloud Run, because the phone needs a streaming WebSocket.
- The **oversight agent** runs on Agent Runtime, because that is where Gemini Enterprise agents must be hosted.
- Both import the same `asha_tai/tools` and `asha_tai/rules` code, so every action has one implementation.
- Firestore is the only contract between them.

Details are in [ARCHITECTURE.md](ARCHITECTURE.md).

## How each PS02 requirement is met

| PS02 asks for | ASHA तAI |
|---|---|
| Native audio-to-audio, real time | `gemini-3.8-live` via the Live API on Gemini Enterprise Agent Platform, Mumbai region; audio streamed both ways in 100 ms frames. The latency of every turn is shown on screen. |
| Interruptions | Barge-in: the server forwards `interrupted` and the phone flushes its playback buffer at once (eval H11). |
| Spoken corrections | "145/100… nahi nahi, 155/100" stores 155/100; the correction is kept on the visit (`heard_corrections`) for audit (eval H01, H03, M02). |
| Vernacular, code-switched speech | Hindi, Hinglish and Marathi (evaluated), plus Tamil and English (not yet evaluated). Transcription is restricted to `hi-IN`, `mr-IN`, `ta-IN` and `en-IN`, with the chosen language first and patient and village names as custom vocabulary. Replies follow her language. |
| Acoustic resilience | VAD start sensitivity LOW, 900 ms end silence; browser noise suppression; an opt-in **push-to-talk "Noisy room" mode** that sends silence unless the mic is held; a confirm gate that ignores background speech. Tested with a household noise bed (TV, chatter, pressure cooker, utensils, fan) at 10 dB and 3 dB SNR, hands-free and push-to-talk. |
| Tool / API calling, multi-step orchestration | find patient → history → validate → triage → confirm → write visit + referral → human approval → spoken confirmation. 10 field tools and 5 oversight tools, all blocking. |
| Intelligent decisions | RED / YELLOW / GREEN from deterministic rules with sources; facility and doctor chosen from the ASHA's district; scheme eligibility from rules. |
| Exceptions | Missing or implausible vital → asks again, writes nothing. Ambiguous name → asks which. Duplicate visit the same day → held and flagged. Out-of-policy claim → held. |
| Human in the loop | Every RED referral waits for the Medical Officer, who must view the evidence before approving or sending back (enforced in code). |
| Transaction safety | Two-phase writes with a server-side confirmation gate; idempotent commits; spoken undo. |
| Workflow visibility | The phone shows an action trail (each tool, its outcome, latency, and "Approved by Dr. Tripathi" when a human acted), a triage card with the doctor's status, a latency meter, cost and timer. |
| Backend integration (mock allowed) | Firestore collections act as the state HMIS ("mock HMIS"); BigQuery for supervisor analytics. |
| Measurable outcomes | An eval harness checks the Firestore end state; see below and [eval/results.md](eval/results.md). |

## Guardrails

- **Rules override the model.**
  - Triage is plain Python over [`asha_tai/rules/danger_signs.yaml`](asha_tai/rules/danger_signs.yaml).
  - Each rule cites a MoHFW / NHM / NHSRC document and page.
  - No tool accepts a risk level from the model.
- **Never GREEN by default.** A missing or implausible required vital returns `needs_clarification`.
- **Confirm before every write.**
  - `prepare_*` writes nothing.
  - The server refuses `commit_action` unless the read-back has started and a *new* utterance came after it that
    reads as a yes (haan / ho / bana do / save…, with no negation). TV or chatter heard after the read-back does
    not count.
  - Commits are idempotent, and the visit and referral are one action with one undo.
- **Doctor sees evidence first.** `approve_referral` and `send_back_referral` refuse until `get_referral` has shown
  the evidence.
- **No free-form SQL.** Supervisor questions map to five named, parameterised BigQuery queries, each capped at
  50 MB billed.
- **Amounts and answers only from sources.**
  - Scheme amounts come from [`schemes.yaml`](asha_tai/rules/schemes.yaml), with sources and retrieval dates.
  - Protocol answers come from retrieved passages, and the document and page are named aloud.
- **Spend and abuse.**
  - An access code, kept in Secret Manager.
  - At most 2 concurrent and 60 daily sessions; 4-minute sessions; a 30 s silence close.
  - A $40 app-level cap from metered tokens.
  - Budget alerts; everything scales to zero.
- **No keys.** No service-account key files anywhere: ADC locally, runtime service accounts in the cloud.

## Eval results

The eval streamed **88 live sessions**, 2 of them against the deployed service, in real time into the voice service,
in Hindi, Hinglish and Marathi, over a household noise bed (TV, chatter, pressure cooker, utensils, fan). Results
are checked against the **end state in Firestore**.

| | Result |
|---|---|
| Quiet room, 20 scenarios | **all 20 pass on the final code** |
| Mid-sentence corrections (BP, Hb, Marathi BP) | **9/9** stored the corrected value |
| Missing or impossible vital | nothing written; तAI asks again (3/3) |
| Reply latency, quiet | ~2.5 s to the opening sentence, ~1.7 s to "haan, bana do" (median) |
| Noisy room (TV + chatter), hold-to-talk | **7/7** at 10 dB SNR; ~2.8 s replies; no background speech heard as hers |
| Noise only, she never says yes (40 s) | nothing written (2/2) |
| Interruption (H11) | barge-in detected in 0.6–0.9 s |
| Cost | ~$0.03 per completed visit |

Full tables and method: [eval/results.md](eval/results.md), [eval/README.md](eval/README.md).

## Setup and deploy

Prerequisites: `gcloud` authenticated to the project, `uv`, Python 3.13.

```bash
cp .env.example .env              # set GOOGLE_CLOUD_PROJECT, ACCESS_CODE, ...
uv sync --all-groups
make test                         # rules, schemes, matching, index (offline)
make seed && make bq-setup        # synthetic data + BigQuery tables/views
make run                          # local voice service → http://localhost:8080
make deploy-voice                 # Cloud Run (needs the asha-tai-runtime and asha-tai-build service accounts)
make deploy-oversight             # Agent Runtime; then register it in the Gemini Enterprise app (below)
make cost                         # estimated model spend
make teardown                     # delete everything billable (asks first)
```

**Browser test of the phone UI** (headless Chromium, fake microphone playing a WAV):
```bash
uv run --no-project --with playwright playwright install chromium     # once
uv run --no-project --with playwright python scripts/ui_smoke.py --url http://localhost:8080      # UI only, no cost
uv run --no-project --with playwright python scripts/ui_smoke.py --voice [--ptt] --wav mic.wav    # one Live session (~$0.03)
```
It clicks through entry, guide, menu, reset and tabs; with `--voice` it runs a full visit and checks the RED card,
the saved visit and the "Awaiting Medical Officer" banner. Screenshots go to `ui_shots/`.

**Google Cloud setup, once:**
- enable `aiplatform`, `run`, `cloudbuild`, `artifactregistry`, `firestore`, `secretmanager` and `discoveryengine`;
- create Firestore Native `(default)` in `asia-south1`;
- create the secret `asha-tai-access-code`;
- create the service account `asha-tai-runtime` (Firestore user, BigQuery data editor and job user, Agent
  Platform user, log writer);
- create the build-only service account `asha-tai-build`.

**Gemini Enterprise:**
1. Create an app (location `global`) with a Standard trial licence.
2. Run `make deploy-oversight`.
3. Register the resource in `deploy/oversight_engine.txt` as an ADK agent. We used the Discovery Engine `v1alpha`
   `agents` API with `adkAgentDefinition.provisionedReasoningEngine`.
4. Later deploys update in place, so the registration stays valid.

Protocol PDFs: run `scripts/fetch_protocols.sh` (sources in [data/protocols/SOURCES.md](data/protocols/SOURCES.md)).
To rebuild the search index, run `uv run python -I scripts/build_protocol_index.py`.

## What is mocked

- **The state HMIS.** Firestore collections stand in for it. All 44 patients, 3 ASHAs, 3 facilities and 3 doctors
  are synthetic; names are random combinations of common names and come from no real record.
- **Claims.** A claim draft is a Firestore document. Nothing is sent to PFMS or a real scheme portal.
- **The Medical Officer's identity.** The decision is recorded in the name of the facility's (synthetic) Medical
  Officer, e.g. Dr. Tripathi, together with the signed-in Gemini Enterprise user's id.
- **Fitbit trends (experimental).** Seven days of simulated Fitbit readings (resting heart rate, SpO2, skin
  temperature, breathing rate, HRV, sleep, steps) on six patients, shaped like Google Health API data, plus an
  ingest endpoint. Shown only when the ASHA switches "Patient has Fitbit wearable" on. The trend alert cut-offs are
  demo values, not from a cited guideline, and they never change the RED / YELLOW / GREEN level.

## Roadmap

- **Field pilot.** Run with ASHAs in one block, with their own phones and voices, and measure visit time saved and
  danger signs caught against paper records.
- **Real system integration.** Replace the mock HMIS with the state RCH portal and ABDM health records; send claims
  to PFMS once approved.
- **More languages.** Bengali, Telugu, Kannada and Odia next; adding a language is a rules translation and a
  language code, not new code.
- **Wearables.** Move the Fitbit trends from simulated data to the Google Health API, with clinician-reviewed alert
  thresholds.
- **Low-connectivity use.** Offline capture with sync, and a phone-call (IVR) channel for basic handsets.
- **More of the ASHA's work.** Immunization tracking from the UIP schedule and scanning of claim papers and lab
  reports.
- **Scale.** Cloud Run and Agent Runtime scale out per session, Firestore and BigQuery scale with visits, and a
  visit costs about $0.03 in model spend, so the cost grows with use rather than with infrastructure.

## Design notes

- **Retrieval.** Protocol passages use `gemini-embedding-001` vectors shipped in the container, which keeps
  retrieval fast and free of an always-on database.
- **Two voice modes.** Hands-free for quiet rooms; "Noisy room" hold-to-talk streams only the ASHA's speech when a
  TV or other voices are on.
- **Sessions** last up to 4 minutes, which fits one visit per session.
- **Read-back is spoken.** तAI says the final values aloud before anything is saved.

## Needs clinical review

Thresholds are copied from the cited sources; none were invented. These points need a clinician before real use:

- **No source found for:**
  - systolic ≥ 160 as a separate band;
  - Hb bands 7–9.9 vs 10–10.9;
  - age > 35 as a risk factor (the Induction Module says over 40).
  - These are **not** implemented.
- **Swollen feet alone** isn't a danger sign in any source we found. Only face and hand swelling (SBA p.18), or
  swelling with high BP, is a rule.
- **Fever:** Module 6 says > 37.8 °C (100 °F) means give paracetamol and observe. The SBA guidelines list > 38 °C
  as a danger sign needing referral. We use RED for a *measured* > 38 °C and YELLOW for fever *reported* without a
  reading.
- **Severe anaemia (Hb < 7):** SBA p.25 says refer immediately to the Medical Officer at the FRU. The ASHA
  training material is less explicit about urgency. We use RED (refer).
- **JSY for Maharashtra:** the High Performing State amount (₹700) is inferred from "remaining states" in the 2010
  annexure and the 2019 PIB release.
- **Plausibility ranges** (e.g. systolic 60–260, Hb 3–20) are input validation to catch mishearing, not clinical
  thresholds.

## Repository

```
asha_tai/
  voice/       FastAPI WebSocket service, ADK run_live, Firestore listener, static PWA
  field/       field agent instruction and construction
  oversight/   oversight agent (Agent Runtime / Gemini Enterprise)
  tools/       field, schemes, knowledge (protocols, briefing), oversight, reports, trail
  rules/       danger_signs.yaml, schemes.yaml, engine.py
  store.py     Firestore + BigQuery mirror     usage.py  metering, cap, limits
  seed.py      synthetic data                  session.py confirmation gate
eval/          scenarios, TTS audio generation, real-time runner, report
deploy/        Cloud Run and Agent Runtime deploy scripts
scripts/       BigQuery setup, cost, teardown, protocol fetch and index build
tests/         rules, schemes, matching, index, Firestore integration (opt-in)
```

Licence: MIT. Built from scratch for this hackathon.
