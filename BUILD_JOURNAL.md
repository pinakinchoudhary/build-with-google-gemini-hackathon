# Build journal

Times are IST. Each entry records what was built, the decision behind it, and anything that went wrong.

## 2026-12-05

**Preflight.** Confirmed the hackathon project, region `asia-south1` (Mumbai), and a ₹9,250 (~$100) budget with
alerts at 25/50/75/90/100% of actual spend. Read the current docs before writing code. Things that differed from
what we expected:
- `gemini-3.8-live` has proactive audio and affective dialog always on (not configurable), no thinking config, and
  audio-only output. On-screen text comes from output transcription.
- The Gen AI SDK switch is now `genai.Client(enterprise=True)`.
- RAG Engine's default mode runs a Spanner instance that bills while idle, so protocol search uses embeddings
  shipped inside the container instead.
- `gemini-live-2.5-flash-native-audio` retires on 13 Dec 2026, during judging, so we used 3.8 Live.

A one-turn Live test connected in 1.9 s and gave first audio 0.68 s after the text was sent. It answered in Hindi
without being asked to.

**Gemini Enterprise spike (the riskiest dependency first).**
- Deployed a one-tool ADK agent to Agent Runtime, then registered it in the Gemini Enterprise app through the
  Discovery Engine API.
- Proved that `agent_engines.update()` keeps the same resource id and serves new code ("spike-1" → "spike-2"), so
  the registration made on day one stays valid.

**Data and rules.**
- Firestore is the system of record ("mock HMIS"), with an append-only BigQuery mirror for analytics. Streamed
  rows can't be updated for about 30 minutes, so a demo reset bumps an epoch and the views filter on it.
- 40 synthetic patients across 5 villages in UP and Maharashtra.
- The danger-sign rules are YAML. Every rule names a source PDF and page (MoHFW SBA guidelines, ASHA Module 6,
  Induction Module, MCP card). The loader rejects a rule without a source or without Hindi, Marathi and English
  explanations.
- 46 boundary tests, e.g. 139/89 vs 140/90, Hb 6.9 vs 7.0, and a missing BP giving `needs_clarification`.

**Two-phase writes with a server-side gate.**
- `prepare_*` only creates a pending action.
- `commit_action` is refused unless the agent's read-back has started and a *new* user utterance arrived at least
  0.8 s after it. This stops the late transcript of the original sentence from counting as a "yes".
- Commits are idempotent. A RED visit bundles its referral, so one "haan" saves both and one undo removes both.

**Voice loop.**
- ADK `run_live()` behind a FastAPI WebSocket. The browser captures 16 kHz PCM16 and plays 24 kHz back through
  AudioWorklets.
- VAD start sensitivity is LOW so household noise doesn't trigger a turn. A 900 ms silence keeps
  "145/100… nahi nahi, 155/100" in one turn.
- Input transcription is limited to `hi-IN`, `mr-IN` and `en-IN`, with patient and village names as custom
  vocabulary.
- Bug: the final transcription event repeated the fragments, so text appeared twice. Fixed: the final event now
  replaces the line.

**Approval loop.**
- The oversight agent's `approve_referral` updates the referral document. A Firestore listener in the voice service
  pushes a `[SYSTEM EVENT]` into the open Live session, and तAI says: "Dr. Tripathi ne Sunita Devi ka referral
  approve kar diya hai…".
- Approve and send back are refused until the evidence has been shown.

**Deploy.**
- The first Cloud Run source deploy hung on an interactive prompt (fixed with `--quiet`).
- The second failed with 403 because the default compute account couldn't read the source.
- Rather than widen IAM on a Google-managed account, we created a build-only service account.
- On Agent Runtime, Firestore returned "database does not exist for project 808…": the runtime sets
  `GOOGLE_CLOUD_PROJECT` to the project *number*. Fixed with an explicit `ASHA_PROJECT_ID`.

**Spend controls.**
- An access code, at most 2 concurrent and 60 daily sessions, 4-minute sessions and a 30 s silence close, all held
  in Firestore transactions so they work across instances.
- A $40 app-level cap computed from the Live API's per-turn usage metadata. Each frame covers one turn, so summing
  the frames gives billed tokens.

**UI.** The first UI was too busy. Redesigned after a UX critique:
- persona cards;
- one status strip;
- a "try saying" card;
- a triage card with a live doctor-status banner;
- a docked mic with a voice-reactive ring;
- a bilingual "How to use" sheet.

**Schemes (P1).** PMMVY, JSY and JSSK amounts are rules with sources and retrieval dates. The model may only state
an amount a tool returned. Sunita Devi: PMMVY ₹5,000 + JSY ₹1,400 = ₹6,400.

## 2026-12-06

**Eval audio.**
- Generated 37 clips with Gemini TTS (offline, us-central1). Each was checked by transcribing it back. The first
  attempt spoke the style prompt aloud, so we switched to plain text.
- Built a 90 s household noise bed: babble from four TTS voices, TV news with music, fan and 50 Hz hum, utensil
  clinks and a pressure-cooker whistle. It's mixed at 10 dB (moderate) and 3 dB (loud) SNR and streamed in real
  time.

**Bugs the eval found.**
- Short replies such as "Haan, bana do." can arrive as a single final transcription event with no fragments, so
  the confirm gate never saw them. Fixed in the server.
- `commit_action` now waits up to 3 s for a lagging transcript.
- `find_patient` treated "Geeta Maurya" as ambiguous with "Geeta Verma" because the first-name score applied even
  when a surname was spoken. Fixed, with tests.

**Supervisor reports (P1).** Five named, parameterised BigQuery queries (RED cases, overdue visits by village,
pending claims, visits per ASHA, referral outcomes). The model picks a report by name; it never writes SQL.

**Protocol Q&A and pre-visit briefing (P1).**
- `search_protocols` embeds the question and returns the top passages with document and page from the five
  text-layer source PDFs. The index is a JSON file in the container: no vector database, no idle cost.
- `get_todays_briefing` lists women due or overdue, highest risk first, with what to check at each visit.

**The biggest finding: TV voices break hands-free turn-taking.**
- **Completion held up in the main run:** 7/7 at 10 dB SNR and 4/7 at 3 dB. But the first reply took 17–23 s
  instead of about 2.5 s, and the transcripts showed the TV anchor and the chatter as *user* turns.
- **Cause:** the noise bed contains speech. The voice-activity detector can't know which voice is the ASHA's, so her
  turn stays open until the background speech pauses, and background sentences then interrupt तAI's read-back.
- **Before changing anything, we measured the safety question.** Could background speech alone cause a write?
  - A new scenario plays her sentence, then 40 s of household noise, with no "haan".
  - Nothing was written at either noise level; तAI kept asking "referral bana doon?".
  - The model's judgement held, but the server gate only checked that *some* utterance came after the read-back.
- **Fix 1, a stricter gate:** the confirming utterance must now read as a yes, using a word list built from what
  the recogniser actually produced in the runs ("Naam bana do", "Aai, home save kara", "हो, रेफरल का") and checked
  against the noise script ("doodh garam kar do" must not count). One clean Marathi run then failed on
  "Hoon, referral ka."; तAI asked again and we added the spelling. That is the trade-off we chose: ask again
  rather than write.
- **Fix 2, opt-in push-to-talk ("Noisy room"):** the phone sends silence unless the mic is held, so background
  voices never reach the model and the turn ends on release. Proven in the runner before touching the UI: the
  first reply dropped from 17.3 s to 3.0 s at 10 dB, with no phantom turns.
- **Push-to-talk across the noise matrix:**
  - **10 dB:** 7/7 pass, first reply ~2.8 s, no background speech heard as hers.
  - **3 dB:** 4/7 pass.
    - One session closed before it started (cause not logged).
    - In one, chatter covered her "हो" and तAI asked again.
    - In one (Marathi), the spoken correction was drowned out. तAI read back the *uncorrected* 130/85, and the
      scripted "yes" saved it. That is the only wrong write in the eval, and the reason the read-back says the
      numbers aloud.
- **Hands-free in the same noise with the stricter gate:** 5/7 at 10 dB and 1/7 at 3 dB. Most runs now ask again or
  time out rather than writing. This confirms that hands-free is for quiet rooms and push-to-talk is for noisy ones.

**Deployed end-to-end check.** On the deployed stack, the ASHA raised Sunita Devi's RED referral by voice on Cloud
Run. Through the deployed oversight agent, the doctor listed the pending referrals, viewed the evidence (rules with
pages, the ASHA's words) and approved with a note. Within seconds the ASHA's open session said "Dr. Tripathi ne
Sunita Devi ka referral approve kar diya hai, unhein aaj hi 108 se bhejein." A decision made while no session is
open is announced at the start of her next one.

**The UI bug the code checks missed.** On a real phone nothing was clickable: CSS rules such as
`.sheet { display:flex }` overrode the HTML `hidden` attribute, so the guide and menu sheets covered the page
from the first load. Syntax checks and the audio-only eval could not see this. Fixed with a global
`[hidden] { display:none !important }`, and added `scripts/ui_smoke.py`: headless Chromium with a fake
microphone that plays the eval WAVs. It clicks through every screen and runs a full visit in hands-free and
hold-to-talk modes against the deployed service. The same run found citations reading "p. p. 18", a rule card
too tall for a phone screen, and the access code travelling in a URL (now a header).

## Last day: Tamil, English and an experimental Fitbit view

Late changes added English and Tamil (a third synthetic ASHA in Vellore with four patients), and an experimental view
of seven days of simulated Fitbit trends. Running a real voice visit in the browser found two problems that the unit
tests had missed. First, Fitbit text reached the voice agent even with the Fitbit switch off. It is now shown only
when the ASHA switches it on. Second, a new "ask symptoms one at a time" instruction made the agent ask a question
before the read-back. "Haan, bana do" was then taken as "yes, she is breathless at rest". The confirm gate held, so
nothing was saved, but the symptom was wrong. The order is now: prepare the visit first, and ask symptom checks only
when the level is not RED. A confirm phrase never counts as a symptom answer. The demo-data reset also grew from 14
to 57 seconds as the data grew. Batched Firestore writes, one BigQuery insert per collection and a parallel wipe
brought it back to 14 seconds. The Fitbit alert cut-offs are demo values, not guideline thresholds. They never change
the triage level, and the app labels them experimental.
