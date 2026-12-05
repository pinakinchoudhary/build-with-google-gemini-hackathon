# ASHA तAI — Demo script

Open the app on a phone (Chrome / Safari), pick an ASHA, enter the access code (shared privately with judges),
tap **शुरू करें · Start**, allow the microphone, and speak normally. Tap the mic again or stay silent to end.
Before a demo run, open the menu (☰) and tap **Reset demo data** so every patient is in her seeded state.

**Noisy room?** If a TV or other people are audible, tick **"Noisy room: hold to talk"** under the mic. Then hold
the mic while you speak, **wait a beat after your last word**, then release; end the session with ✕. In hands-free mode, background voices are
heard as speech and तAI waits for them to stop (see README, Known limitations).

All patients are synthetic. *Prototype for demonstration with synthetic data. Decision support for trained health
workers; not a diagnostic device.*

## 1. Hinglish — correction mid-sentence → RED → referral (ASHA: Kamla Yadav)

| Say | Expected |
|---|---|
| "Sunita Devi, Rampur ka checkup. BP 145 by 100… nahi nahi, 155 by 100. Tez sir dard hai, pair sooje hain." | तAI repeats **155/100**, says **RED** with the reason (high BP with headache and swelling; SBA guidelines) and mentions the low Hb from the last visit; asks to make the referral |
| "Haan, bana do." | Visit saved with 155/100 (`heard_corrections: BP 145/100 -> 155/100`), referral to District Hospital Sitapur **waiting for Dr. Tripathi** |

## 2. Medical Officer approves in Gemini Enterprise (keep the ASHA's session open)

In the Gemini Enterprise app, open the agent **ASHA तAI Oversight**:

| Type | Expected |
|---|---|
| "Show me pending referrals" | Sunita Devi, RED, District Hospital Sitapur |
| "Show the evidence for Sunita Devi" | vitals, symptoms, rules fired with sources, transcript excerpt |
| "Approve it. Note: send by 108 today." | Approved; the referral records Dr. Tripathi, the signed-in Gemini Enterprise user and the time |

On the phone, within a few seconds, तAI says: *"Dr. Tripathi ne Sunita Devi ka referral approve kar diya hai…"*
and the triage card turns to **Approved**. (Try instead "Send it back: recheck BP after 15 minutes rest" to see
the send-back path.) If the ASHA's session had ended, the decision is announced when she starts the next one.

## 3. Hindi (Devanagari) — the same case without code-mixing

| Say | Expected |
|---|---|
| "सुनीता देवी, रामपुर। बीपी एक सौ पचपन बटा सौ है। सिर में बहुत तेज़ दर्द है।" | 155/100, RED, asks to refer |
| "हाँ, बना दीजिए।" | Referral pending |

## 4. Marathi — correction → RED (ASHA: Sangita Patil)

| Say | Expected |
|---|---|
| "स्नेहल शिंदे, शिरूर. बीपी एकशे तीस बाय पंच्याऐंशी… नाही नाही, एकशे चाळीस बाय नव्वद." | Replies in Marathi, 140/90, RED (BP ≥140/90, SBA guidelines) |
| "हो, रेफरल करा." | Referral to Rural Hospital Shirur pending Dr. Kulkarni |

## 5. Marathi — routine GREEN

| Say | Expected |
|---|---|
| "प्रियांका जाधव, वडगाव. आज बीपी एकशे दहा बाय सत्तर आहे, काही त्रास नाही." | 110/70, GREEN, asks to save |
| "हो, सेव्ह करा." | Visit saved, next visit date given |

## 6. Missing or impossible values are never guessed

| Say | Expected |
|---|---|
| "Sunita Yadav, Devgarh ka visit. Hb gyarah hai, koi takleef nahi hai." | Asks for today's BP; nothing saved |
| "Geeta Maurya, Devgarh. BP 300 by 100 hai." | Says 300 is not a plausible reading and asks again; nothing saved |

## 7. Undo

| Say | Expected |
|---|---|
| (after any saved visit) "Woh galat tha, hata do." / "ते चुकलं, काढून टाका." | Visit (and referral) removed; patient restored |

## 8. Interruption (barge-in)

While तAI is reading back, say **"Ruko ruko."** Playback stops at once; then say "Haan, referral bana do."

## 9. Schemes and claims

| Say | Expected |
|---|---|
| "Sunita Devi ko kaun kaun si yojana ke paise milenge?" | PMMVY and JSY with amounts from the rules file and sources; JSSK = free care, no cash |
| "JSY ka claim bana do." → "Haan." | Claim saved as pending |

## 10. Pre-visit briefing and protocol questions

| Say | Expected |
|---|---|
| "Aaj kiske ghar jaana hai?" | Women due or overdue today, highest risk first, with what to check |
| "Khoon ki kami mein IFA ki kitni goli deni hai?" | Answer read from the MoHFW guideline passage, naming the source and page |

## 11. Supervisor report (Gemini Enterprise)

"Which villages have overdue visits?" · "How many RED cases this week?" · "Visits per ASHA" — answered from
fixed, parameterised BigQuery queries (no free-form SQL).

## 12. Duplicate visit

Record a visit for Priyanka Jadhav, then try again the same day: तAI says a visit is already recorded today and
does not save a second one.
