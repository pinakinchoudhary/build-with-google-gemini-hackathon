# Submission — Build with Google Gemini 2026, PS02 (voice-driven agentic workflow)

## Brief (916 / 1,024 characters)

ASHA तAI is a voice co-worker for India's ASHA health workers. She speaks a home visit in Hindi, Hinglish or Marathi, even over household noise and with corrections ("BP 145/100… nahi, 155/100"). Gemini 3.8 Live on Gemini Enterprise Agent Platform (Mumbai) finds the patient, reads back the values, and records the visit only after she says yes. A deterministic rules engine, citing MoHFW/NHM pages, decides RED/YELLOW/GREEN; the model never sets risk. A RED case raises a referral that the Medical Officer reviews and approves inside the Gemini Enterprise app through a second ADK agent on Agent Runtime; the decision is spoken back to the ASHA within seconds. Also: scheme eligibility (PMMVY, JSY, JSSK) and claims, cited protocol answers, today's visit list, supervisor reports from BigQuery, undo, and duplicate checks. Firestore acts as a mock HMIS. Serverless, scales to zero, synthetic data, ~$0.03 per visit.

## Links

- **Prototype:** https://asha-tai-voice-808264328864.asia-south1.run.app — access code: `<shared privately with the jury>`
- **Medical Officer view:** Gemini Enterprise app → agent "ASHA तAI Oversight" (judges' accounts can be added on request)
- **Code:** https://github.com/pinakinchoudhary/build-with-google-gemini-hackathon
- **Demo script:** [DEMO.md](DEMO.md) · **Eval:** [eval/results.md](eval/results.md) · **Costs:** [COSTS.md](COSTS.md)

## Demo video script (about 2 minutes)

| Time | Screen | Voice-over / what is said |
|---|---|---|
| 0:00–0:12 | Title card, then a phone with the app open | "India's 10 lakh ASHAs record home visits on paper and in apps they type into. ASHA तAI lets them just speak." |
| 0:12–0:45 | Phone, Kamla Yadav selected, "Noisy room: hold to talk" on, TV and kitchen noise playing in the background (hold the mic while speaking) | ASHA: "Sunita Devi, Rampur ka checkup. BP 145 by 100… nahi nahi, 155 by 100. Tez sir dard hai, pair sooje hain." तAI reads back **155/100**, says **RED** with the reason and the guideline, and asks to refer. ASHA: "Haan, bana do." The triage card turns RED: "Waiting for Dr. Tripathi". |
| 0:45–1:15 | Laptop: Gemini Enterprise, agent "ASHA तAI Oversight" | Doctor: "Show pending referrals" → "Show the evidence for Sunita Devi" (vitals, rules fired with page numbers, the ASHA's words) → "Approve it, send by 108 today." |
| 1:15–1:30 | Back to the phone | Within seconds तAI says "Dr. Tripathi ne Sunita Devi ka referral approve kar diya hai…" and the card turns green: "Approved". |
| 1:30–1:45 | Phone, Sangita Patil | Marathi: "स्नेहल शिंदे, शिरूर. बीपी एकशे तीस बाय पंच्याऐंशी… नाही नाही, एकशे चाळीस बाय नव्वद." → RED, referral, in Marathi. |
| 1:45–1:55 | Phone | "Sunita Devi ko kaun si yojana ke paise milenge?" → PMMVY ₹5,000 + JSY ₹1,400, with sources. |
| 1:55–2:05 | Architecture slide, eval table | "Rules decide risk, not the model. Every write is confirmed. Tested over household noise in Hindi and Marathi. About 3 US cents a visit." Disclaimer on screen. |

Recording tips: use a real phone over the deployed URL, reset demo data first, and keep the ASHA's session open
while approving in Gemini Enterprise.

## Build-journey post (LinkedIn / X)

> Built **ASHA तAI** for #BuildwithGemini: a voice co-worker for India's ASHA health workers. She speaks a home
> visit in Hindi or Marathi, corrects herself mid-sentence ("145… nahi, 155"), and Gemini 3.8 Live records it only
> after she confirms. Rules from MoHFW guidelines, not the model, decide RED/YELLOW/GREEN. A RED case goes to the
> Medical Officer, who approves it inside the Gemini Enterprise app, and the ASHA hears the decision seconds later.
> Tested with household noise at 10 dB and 3 dB SNR; the lesson was that TV voices fool hands-free turn-taking, so
> there is a push-to-talk mode for noisy rooms. Serverless on Google Cloud (Mumbai), about /bin/zsh.03 a visit.
> What surprised me most: the hard part was not the AI but knowing *when* a "haan" really means yes.
> @Google Cloud @YourStory @Hack2skill #BuildwithGemini #GeminiLive #HealthTech
