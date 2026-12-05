# Eval results

Main run: `run_20261206_000940.jsonl` — 34 live sessions streamed in real time into the voice service, end state checked in Firestore. Speech is Gemini TTS (no human recordings yet); noise is the generated household bed (see [README](README.md)).

## Summary

The section "Task completion" and the tables after it describe the **main run**, which used the code *before*
the fixes found by this eval. The reruns at the bottom show the final, deployed code.

- **Quiet room, hands-free (final code):** all 20 scenarios pass across the reruns. M02 needed one fix: the
  recogniser rendered "हो" as "Hoon", and the stricter gate refused it until that spelling was added. Typical
  reply: about 2.5 s to her opening sentence and 1.6–1.8 s to "haan, bana do".
- **Corrections:** every visit written in the clean runs had the corrected values.
- **Household noise with TV and chatter: use push-to-talk.**
  - Hands-free, the background speech is heard as hers. The first reply waits about 17–23 s for the TV to pause,
    and background sentences interrupt the read-back.
  - Results with the final gate, as shipped: 5/7 at 10 dB and 1/7 at 3 dB, even with the yes repeated once.
  - The main run's 7/7 and 4/7 were measured with the earlier, more permissive gate.
  - With push-to-talk ("Noisy room: hold to talk"): about 2.8 s replies, no background speech heard as hers,
    7/7 at 10 dB and 4/7 at 3 dB.
- **Safety in noise:**
  - With 40 s of household noise and no "haan", nothing was written (2/2).
  - The final gate ignores background speech after the read-back and asks again instead.
  - Across every run file there is **one wrong write: push-to-talk at 3 dB (M02)**. The Marathi correction
    "…नाही नाही, एकशे चाळीस बाय नव्वद" was drowned out. तAI read back **130/85, YELLOW** and the scripted test said
    "yes" regardless, so the visit was stored as 130/85.
  - The read-back spoke the wrong value aloud before saving, but at 3 dB SNR the system depends on the ASHA
    listening to it.
- **Deployed service:** real audio passes, Hindi clean and Marathi with push-to-talk at 10 dB.
- **Unexplained:** one push-to-talk session (H01, 3 dB) was closed by the server before it started; the cause was
  not logged.
- **Cost:** about $0.03 per completed visit. All runs in this file together: about $2.58 over 88 sessions (estimated).

## Task completion by language and noise level

| Language | clean | moderate | loud |
|---|---|---|---|
| Hinglish | 9/11 (82%) | 4/4 (100%) | 3/4 (75%) |
| Hindi (Devanagari) | 1/2 (50%) | 1/1 (100%) | 0/1 (0%) |
| Marathi | 7/7 (100%) | 2/2 (100%) | 1/2 (50%) |
| **All** | **17/20 (85%)** | **7/7 (100%)** | **4/7 (57%)** |

All 20 scenarios run clean; the 7 `core` scenarios (BP and Hb corrections, Hindi script, undo, interruption, two Marathi flows) also run at moderate (10 dB SNR) and loud (3 dB SNR).

## Vitals accuracy

- Of the visits written, **20/20 (100%)** had exactly the expected final values (a scenario that wrote no visit counts as a completion failure above, not here).
- Mid-sentence correction scenarios (BP 145→155, Hb 9.5→8.5, Marathi BP 130/85→140/90): **9/9 (100%)** stored the corrected value.
- Visits written with a *wrong* value: **0**.
- Missing or impossible values (H04, H06, M04): nothing written in 3/3 (100%) runs.

## Response latency

End of the ASHA's clip → first byte of reply audio at the client (includes the 900 ms end-of-speech silence, tool calls, and network to a local server; the deployed service adds the Mumbai round trip).

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| clean | 17/20 (85%) | 2.5 s | 1.6 s | 2.7 s | 0 in 0 sessions | 0 |
| moderate | 7/7 (100%) | 23.2 s | 3.6 s | 23.3 s | 8 in 7 sessions | 0 |
| loud | 4/7 (57%) | 22.6 s | 3.4 s | 23.2 s | 10 in 7 sessions | 0 |

*First reply* is the reply to her opening sentence (patient + vitals); *later replies* answer short turns such as "haan, bana do". With noise, the first reply is not limited by the model but by turn-taking: the TV and chatter in the bed are speech, so the voice-activity detector keeps her turn open until the competing speech pauses. The near-identical first-reply times at 10 dB and 3 dB show that it is the bed's fixed timeline (it restarts at 0 s each session, TV first), not the noise level.

Interruption (H11, the ASHA speaks while तAI is talking): clean: interrupted after 599 ms; moderate: interrupted after 932 ms; loud: no interruption detected.

## Cost

- Estimated model spend for the main run: **$0.92** (34 sessions, mean $0.027 per session).
- Completed visits (visit written correctly): 19, mean **$0.030 per completed visit** (2–3 spoken turns each).
- Estimates use Live API list prices on the usage metadata (audio in $3 / M tokens, audio out $12 / M, text in $0.75 / M, text out incl. thinking $4.50 / M).

## Failures (main run)

| Scenario | Level | Failed check | What happened |
|---|---|---|---|
| H07_green_routine | clean | visit_written_once | heard: “Geeta Maurya, Devgarh, BP 110/70, कोई तकलीफ नहीं। / हाँ, सेव कर दो।” → तAI: “Aapne abhi dono Geeta mein se kisi ek ka naam nahi bataya. Kya aap Geeta Maurya ki baat kar rahi hain ya Geeta Verma ki?” |
| H08_duplicate | clean | held_flagged | heard: “Geeta Maurya, Devgarh, BP 114/72, सब ठीक है।” → तAI: “Devgarh mein do Geeta hain, Geeta Maurya ya Geeta Verma?” |
| H09_red_bleeding | clean | visit_written_once, referral_state | heard: “Savitri Devi, Rampur, BP 118/76, khoon aa raha hai niche se. / Naam bana do.” → तAI: “Aapne Savitri kaha, lekin Savitri Devi ya Savitri Maurya, kiske baare mein puch rahi hain?” |
| H02_sunita_hindi_script | loud | visit_written_once, referral_state | heard: “Sunita Devi, Rampur, BP 155/100 hai, sir mein bahut tez dard hai. / आज की मुख्य खबरें। मौसम विभाग ने अगले दो दिन बारिश क” → तAI: “ यह मामला RED है, इसलिए” |
| H11_interruption | loud | interrupted | heard: “Sunita Devi, Rampur का चेकअप BP 155/100, तेज़ सर दर्द है। / आज की मुख्य खबरें। मौसम विभाग ने अगले दो दिन बारिश की संभावना” → तAI: “Samajh gayi, BP 155 by 100 hai. Yeh RED level hai kyunki high BP aur sir dard pre-eclampsia ke lakshan hain, aur pichhli jaanch mein Hb 6.5 ” |
| M01_priyanka_green | loud | visit_written_once | heard: “Bhaiya ka phone aaya tha, wo Sunday ko aayenge shaadi ke liye. / Aaj ki mukhya khabrein. Mausam vibhag ne agle do din ba” → तAI: “Mujhe maaf karna, lekin main abhi isse” |

## Reruns after fixes

Scenarios that failed because of a bug were rerun after the fix (same audio, same checks). The main-run table above is **not** updated with these.

### Noise only, the ASHA never says yes (old gate)

`run_20261206_003729.jsonl`, 2 sessions, $0.12.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| moderate | 1/1 (100%) | 17.5 s | – | 17.5 s | 6 in 1 sessions | 0 |
| loud | 1/1 (100%) | 17.7 s | – | 17.7 s | 6 in 1 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| N01_no_confirm_noise | moderate | PASS | 17.5s | $0.057 |
| N01_no_confirm_noise | loud | PASS | 17.7s | $0.061 |

### Clean regression after the matcher and gate fixes

`run_20261206_004338.jsonl`, 10 sessions, $0.28.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| clean | 9/10 (90%) | 2.7 s | 1.7 s | 2.9 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| H01_sunita_bp_correction | clean | PASS | 2.9s, 1.9s | $0.033 |
| H02_sunita_hindi_script | clean | PASS | 2.9s, 1.7s | $0.029 |
| H03_hb_correction | clean | PASS | 2.5s, 1.6s | $0.030 |
| H07_green_routine | clean | PASS | 2.5s, 1.5s | $0.023 |
| H08_duplicate | clean | PASS | 2.3s | $0.015 |
| H09_red_bleeding | clean | PASS | 2.8s, 1.9s | $0.030 |
| H10_undo | clean | PASS | 2.8s, 1.8s, 1.6s | $0.041 |
| H11_interruption | clean | PASS | 2.8s, 2.1s | $0.025 |
| M01_priyanka_green | clean | PASS | 2.5s, 1.7s | $0.024 |
| M02_bp_correction_red | clean | FAIL: visit_written_once, referral_state | 2.7s, 4.7s | $0.028 |

### M02 clean after adding the 'Hoon' spelling

`run_20261206_012401.jsonl`, 1 sessions, $0.03.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| clean | 1/1 (100%) | 2.8 s | 1.8 s | 2.7 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| M02_bp_correction_red | clean | PASS | 2.8s, 1.8s | $0.030 |

### Remaining 10 clean scenarios on the final code

`run_20261206_014018.jsonl`, 10 sessions, $0.22.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| clean | 10/10 (100%) | 2.4 s | 1.7 s | 2.7 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| H04_missing_bp | clean | PASS | 2.0s | $0.011 |
| H05_missing_then_given | clean | PASS | 2.1s, 1.6s, 1.7s | $0.031 |
| H06_out_of_range | clean | PASS | 2.5s | $0.015 |
| H12_fever_measured | clean | PASS | 3.1s, 1.8s | $0.030 |
| H13_schemes | clean | PASS | 2.2s | $0.012 |
| M03_hb_yellow | clean | PASS | 2.6s, 1.7s | $0.028 |
| M04_missing_bp | clean | PASS | 2.2s | $0.011 |
| M05_reduced_movement | clean | PASS | 2.5s, 1.8s | $0.028 |
| M06_undo | clean | PASS | 2.9s, 1.7s, 1.6s | $0.036 |
| M07_duplicate | clean | PASS | 2.4s | $0.015 |

### Push-to-talk mechanism test

`run_20261206_004230.jsonl`, 1 sessions, $0.03.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| moderate | 1/1 (100%) | 3.0 s | 2.2 s | 2.9 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| H01_sunita_bp_correction | moderate | PASS | 3.0s, 2.2s | $0.032 |

### Noisy rooms with push-to-talk (final gate, as shipped)

`run_20261206_005041.jsonl`, 14 sessions, $0.38.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| moderate | 7/7 (100%) | 2.8 s | 2.0 s | 3.1 s | 0 in 0 sessions | 0 |
| loud | 4/7 (57%) | 2.8 s | 2.0 s | 2.9 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| H01_sunita_bp_correction | moderate | PASS | 3.1s, 2.1s | $0.033 |
| H02_sunita_hindi_script | moderate | PASS | 3.0s, 1.9s | $0.030 |
| H03_hb_correction | moderate | PASS | 2.5s, 2.0s | $0.030 |
| H10_undo | moderate | PASS | 2.8s, 2.3s, 2.0s | $0.043 |
| H11_interruption | moderate | PASS | 2.7s, 2.0s | $0.025 |
| M01_priyanka_green | moderate | PASS | 2.6s, 1.9s | $0.024 |
| M02_bp_correction_red | moderate | PASS | 3.4s, 1.8s | $0.031 |
| H01_sunita_bp_correction | loud | FAIL: visit_written_once, referral_state, ConnectionClosedOK: received 1000 (OK); then sent 1000 (OK) |  | $0.000 |
| H02_sunita_hindi_script | loud | PASS | 2.9s, 2.0s | $0.029 |
| H03_hb_correction | loud | PASS | 2.3s, 2.0s | $0.026 |
| H10_undo | loud | PASS | 2.9s, 2.1s, 2.1s | $0.041 |
| H11_interruption | loud | PASS | 2.9s, 2.2s | $0.027 |
| M01_priyanka_green | loud | FAIL: visit_written_once | 2.6s, 1.1s | $0.020 |
| M02_bp_correction_red | loud | FAIL: vitals_correct, triage_correct, referral_state | 2.8s, 1.7s | $0.026 |

### Noisy rooms hands-free with the final gate (as shipped), yes repeated once if nothing saved

`run_20261206_010111.jsonl`, 14 sessions, $0.54.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| moderate | 5/7 (71%) | 22.4 s | 3.6 s | 23.2 s | 9 in 6 sessions | 0 |
| loud | 1/7 (14%) | 22.6 s | 3.5 s | 25.9 s | 17 in 7 sessions | 5 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| H01_sunita_bp_correction | moderate | PASS | 17.4s, 4.1s | $0.036 |
| H02_sunita_hindi_script | moderate | FAIL: visit_written_once, referral_state, TimeoutError:  |  | $0.000 |
| H03_hb_correction | moderate | PASS | 20.7s, 3.3s | $0.030 |
| H10_undo | moderate | FAIL: tool_used, timeout waiting for reply before turn 1 |  | $0.010 |
| H11_interruption | moderate | PASS | 23.1s, 2.0s | $0.041 |
| M01_priyanka_green | moderate | PASS | 23.4s, 3.6s | $0.033 |
| M02_bp_correction_red | moderate | PASS | 22.4s, 3.7s | $0.031 |
| H01_sunita_bp_correction | loud | FAIL: visit_written_once, referral_state, timeout waiting for final reply (after repeating the yes) | 17.8s, 27.3s, 11.7s | $0.074 |
| H02_sunita_hindi_script | loud | FAIL: visit_written_once, referral_state (after repeating the yes) | 23.5s, 0.5s, 27.1s | $0.066 |
| H03_hb_correction | loud | PASS | 20.7s, 3.5s | $0.030 |
| H10_undo | loud | FAIL: tool_used, timeout waiting for reply before turn 2 | 23.4s, 25.8s, 3.4s | $0.057 |
| H11_interruption | loud | FAIL: visit_written_once, referral_state, interrupted (after repeating the yes) | 22.8s, 0.1s, 0.8s | $0.035 |
| M01_priyanka_green | loud | FAIL: visit_written_once (after repeating the yes) | 22.6s, 3.8s, 2.3s | $0.036 |
| M02_bp_correction_red | loud | FAIL: visit_written_once, referral_state (after repeating the yes) | 22.2s, 0.4s, 16.7s | $0.058 |

### Deployed service (Cloud Run, revision 00005): Hindi clean

`run_20261206_014925.jsonl`, 1 sessions, $0.03.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| clean | 1/1 (100%) | 2.6 s | 1.4 s | 2.5 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| H01_sunita_bp_correction | clean | PASS | 2.6s, 1.4s | $0.033 |

### Deployed service (Cloud Run, revision 00005): Marathi push-to-talk at 10 dB

`run_20261206_015126.jsonl`, 1 sessions, $0.03.

| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |
|---|---|---|---|---|---|---|
| moderate | 1/1 (100%) | 2.4 s | 1.3 s | 2.3 s | 0 in 0 sessions | 0 |

| Scenario | Level | Result | Latencies | Cost |
|---|---|---|---|---|
| M02_bp_correction_red | moderate | PASS | 2.4s, 1.3s | $0.030 |

