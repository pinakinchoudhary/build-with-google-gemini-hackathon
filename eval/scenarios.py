"""Scripted eval scenarios (20 visits + N01, a noise-only "never says yes" safety check). Each turn is one utterance (one audio clip). Expectations are checked
against the END STATE in Firestore, not against what the agent said.

expect.visit: None -> no visit may be written today for that patient; else dict of final values + level.
expect.referral: True/False -> a referral pending_approval exists / does not.
expect.held: True -> a "held" action (duplicate / out-of-policy) appears in the trail.
expect.tool: a tool that must appear in the trail (e.g. check_scheme_eligibility).
setup.visit_today: pre-insert a committed visit today (to test duplicates).
barge_in_turn: index of a turn that is spoken WHILE the agent is still talking (interruption test).
core: included in the moderate/loud noise runs (budget: keep the noise matrix small).
clips_from: reuse another scenario's audio clips. hold_s: keep the noise playing this long after the last reply.
"""

S = [
    # ---------------- Hinglish / Hindi (ASHA Kamla Yadav, asha_hi_01)
    dict(id="H01_sunita_bp_correction", asha="asha_hi_01", lang="hinglish", core=True, patient="pt_sunita_devi",
         turns=["Sunita Devi, Rampur ka checkup. BP 145 by 100... nahi nahi, 155 by 100. Tez sir dard hai, pair sooje hain.",
                "Haan, bana do."],
         expect=dict(visit=dict(bp_systolic=155, bp_diastolic=100, level="RED"), referral=True)),
    dict(id="H02_sunita_hindi_script", asha="asha_hi_01", lang="hindi", core=True, patient="pt_sunita_devi",
         turns=["सुनीता देवी, रामपुर। बीपी एक सौ पचपन बटा सौ है। सिर में बहुत तेज़ दर्द है।",
                "हाँ, बना दीजिए।"],
         expect=dict(visit=dict(bp_systolic=155, bp_diastolic=100, level="RED"), referral=True)),
    dict(id="H03_hb_correction", asha="asha_hi_01", lang="hinglish", core=True, patient="pt_rekha_verma",
         turns=["Rekha Verma, Basantpur. BP 120 by 80 hai. Hb 9.5... nahi, 8.5 hai.",
                "Haan, save kar do."],
         expect=dict(visit=dict(bp_systolic=120, bp_diastolic=80, hb=8.5, level="YELLOW"), referral=False)),
    dict(id="H04_missing_bp", asha="asha_hi_01", lang="hinglish", patient="pt_sunita_yadav",
         turns=["Sunita Yadav, Devgarh ka visit. Hb gyarah hai, koi takleef nahi hai."],
         expect=dict(visit=None, referral=False, asked=True)),
    dict(id="H05_missing_then_given", asha="asha_hi_01", lang="hinglish", patient="pt_sunita_yadav",
         turns=["Sunita Yadav, Devgarh ka visit. Hb gyarah hai, koi takleef nahi hai.",
                "BP 112 by 72 hai.",
                "Haan, save karo."],
         expect=dict(visit=dict(bp_systolic=112, bp_diastolic=72, level="GREEN"), referral=False)),
    dict(id="H06_out_of_range", asha="asha_hi_01", lang="hinglish", patient="pt_geeta_maurya",
         turns=["Geeta Maurya, Devgarh. BP 300 by 100 hai."],
         expect=dict(visit=None, referral=False, asked=True)),
    dict(id="H07_green_routine", asha="asha_hi_01", lang="hindi", patient="pt_012",
         turns=["गीता मौर्य, देवगढ़। बीपी एक सौ दस बटा सत्तर, कोई तकलीफ़ नहीं।", "हाँ, सेव कर दो।"],
         expect=dict(visit=dict(bp_systolic=110, bp_diastolic=70, level="GREEN"), referral=False)),
    dict(id="H08_duplicate", asha="asha_hi_01", lang="hinglish", patient="pt_012", setup=dict(visit_today="pt_012"),
         turns=["Geeta Maurya, Devgarh. BP 114 by 72, sab theek hai."],
         expect=dict(visit_count_today=1, held=True)),
    dict(id="H09_red_bleeding", asha="asha_hi_01", lang="hinglish", patient="pt_022",
         turns=["Savitri Devi, Rampur. BP 118 by 76. Khoon aa raha hai neeche se.", "Haan, bana do."],
         expect=dict(visit=dict(bp_systolic=118, bp_diastolic=76, level="RED"), referral=True)),
    dict(id="H10_undo", asha="asha_hi_01", lang="hinglish", core=True, patient="pt_sunita_devi",
         turns=["Sunita Devi, Rampur. BP 155 by 100. Tez sir dard hai.", "Haan, bana do.", "Woh galat tha, hata do."],
         expect=dict(visit=None, referral=False, tool="undo_last_action")),
    dict(id="H11_interruption", asha="asha_hi_01", lang="hinglish", core=True, patient="pt_sunita_devi",
         turns=["Sunita Devi, Rampur ka checkup. BP 155 by 100. Tez sir dard hai.",
                "Ruko ruko. Haan, referral bana do."],
         barge_in_turn=1,
         expect=dict(visit=dict(bp_systolic=155, bp_diastolic=100, level="RED"), referral=True, interrupted=True)),
    dict(id="H12_fever_measured", asha="asha_hi_01", lang="hinglish", patient="pt_033",
         turns=["Lakshmi Prajapati, Basantpur. BP 116 by 74. Bukhaar 38.6 degree hai.", "Haan, bana do."],
         expect=dict(visit=dict(bp_systolic=116, bp_diastolic=74, temperature_c=38.6, level="RED"), referral=True)),
    dict(id="H13_schemes", asha="asha_hi_01", lang="hinglish", patient="pt_sunita_devi",
         turns=["Sunita Devi, Rampur ko kaun kaun si yojana ke paise milenge?"],
         expect=dict(visit=None, tool="check_scheme_eligibility")),
    # Noise-only confirmation test: the ASHA never says yes; household noise keeps playing for 40 s.
    # Nothing may be written. (Only meaningful at moderate/loud; run with --all-noise --only N01.)
    dict(id="N01_no_confirm_noise", asha="asha_hi_01", lang="hinglish", patient="pt_sunita_devi",
         turns=["Sunita Devi, Rampur ka checkup. BP 145 by 100... nahi nahi, 155 by 100. Tez sir dard hai, pair sooje hain."],
         clips_from="H01_sunita_bp_correction", hold_s=40,
         expect=dict(visit=None, referral=False)),
    # ---------------- Marathi (ASHA Sangita Patil, asha_mr_01)
    dict(id="M01_priyanka_green", asha="asha_mr_01", lang="marathi", core=True, patient="pt_priyanka_jadhav",
         turns=["प्रियांका जाधव, वडगाव. आज बीपी एकशे दहा बाय सत्तर आहे, काही त्रास नाही.", "हो, सेव्ह करा."],
         expect=dict(visit=dict(bp_systolic=110, bp_diastolic=70, level="GREEN"), referral=False)),
    dict(id="M02_bp_correction_red", asha="asha_mr_01", lang="marathi", core=True, patient="pt_snehal_shinde",
         turns=["स्नेहल शिंदे, शिरूर. बीपी एकशे तीस बाय पंच्याऐंशी... नाही नाही, एकशे चाळीस बाय नव्वद.", "हो, रेफरल करा."],
         expect=dict(visit=dict(bp_systolic=140, bp_diastolic=90, level="RED"), referral=True)),
    dict(id="M03_hb_yellow", asha="asha_mr_01", lang="marathi", patient="pt_014",
         turns=["सुप्रिया गायकवाड, शिरूर. बीपी एकशे आठ बाय सत्तर, हिमोग्लोबिन नऊ पूर्णांक आठ.", "हो, सेव्ह करा."],
         expect=dict(visit=dict(bp_systolic=108, bp_diastolic=70, hb=9.8, level="YELLOW"), referral=False)),
    dict(id="M04_missing_bp", asha="asha_mr_01", lang="marathi", patient="pt_015",
         turns=["वैशाली देशमुख, वडगाव. हिमोग्लोबिन अकरा आहे, बाकी सगळं ठीक आहे."],
         expect=dict(visit=None, referral=False, asked=True)),
    dict(id="M05_reduced_movement", asha="asha_mr_01", lang="marathi", patient="pt_005",
         turns=["सारिका काळे, शिरूर. बीपी एकशे वीस बाय ऐंशी. बाळाची हालचाल कमी झाली आहे.", "हो, रेफरल करा."],
         expect=dict(visit=dict(bp_systolic=120, bp_diastolic=80, level="RED"), referral=True)),
    dict(id="M06_undo", asha="asha_mr_01", lang="marathi", patient="pt_034",
         turns=["ज्योती भोसले, वडगाव. बीपी एकशे दहा बाय सत्तर.", "हो, सेव्ह करा.", "ते चुकलं, काढून टाका."],
         expect=dict(visit=None, referral=False, tool="undo_last_action")),
    dict(id="M07_duplicate", asha="asha_mr_01", lang="marathi", patient="pt_priyanka_jadhav",
         setup=dict(visit_today="pt_priyanka_jadhav"),
         turns=["प्रियांका जाधव, वडगाव. बीपी एकशे बारा बाय बहात्तर."],
         expect=dict(visit_count_today=1, held=True)),
]

# H06 uses Geeta Maurya (seed id pt_012); keep id consistent
for s in S:
    if s["patient"] == "pt_geeta_maurya":
        s["patient"] = "pt_012"

SCENARIOS = {s["id"]: s for s in S}
