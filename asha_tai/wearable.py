"""Fitbit / Google Health API v4 wearable data ingestion, 7-day trend analysis, and corroboration.

What Fitbit (via Google Health API v4) actually provides:
  - daily-resting-heart-rate            (resting_hr_bpm)
  - daily-oxygen-saturation             (spo2_pct)
  - daily-sleep-temperature-derivations (skin_temp_delta_c, °C relative to personal baseline)
  - breathing-rate                      (breathing_rate_rpm, breaths/min during sleep)
  - daily-heart-rate-variability        (hrv_rmssd_ms, RMSSD in ms)
  - sleep                               (sleep_hours)
  - steps                               (steps, daily activity count)

Note: Consumer Fitbit wearables do NOT measure blood pressure (BP) or haemoglobin (Hb); those come
from the ASHA's BP cuff and Hb meter at the home visit. The clinical value of the wearable is
longitudinal multi-day trends (last 7 days) + visit-day averages corroborated against the ASHA's
home-visit measurements and checked against the NHM/MoHFW protocol RAG index.

Safety invariant: wearable data NEVER downgrades a deterministic clinical triage level (RED/YELLOW).
It surfaces multi-day anomalies, corroborates or highlights discrepancies with ASHA measurements,
and suggests follow-up checks + protocol RAG lookups.
"""
from __future__ import annotations

import datetime as dt
import statistics
from typing import Any

# Official Google Health API v4 (Fitbit successor) data type identifiers offered by Fitbit wearables.
FITBIT_DATA_TYPES: dict[str, dict[str, Any]] = {
    "resting_hr_bpm": {
        "api_type": "daily-resting-heart-rate",
        "label": "Resting Heart Rate",
        "unit": "bpm",
        "plausible": (35.0, 180.0),
    },
    "spo2_pct": {
        "api_type": "daily-oxygen-saturation",
        "label": "Blood Oxygen (SpO2)",
        "unit": "%",
        "plausible": (70.0, 100.0),
    },
    "skin_temp_delta_c": {
        "api_type": "daily-sleep-temperature-derivations",
        "label": "Skin Temp Variation",
        "unit": "°C vs baseline",
        "plausible": (-3.0, 4.0),
    },
    "breathing_rate_rpm": {
        "api_type": "breathing-rate",
        "label": "Breathing Rate (sleep)",
        "unit": "br/min",
        "plausible": (6.0, 45.0),
    },
    "hrv_rmssd_ms": {
        "api_type": "daily-heart-rate-variability",
        "label": "Heart Rate Variability (HRV)",
        "unit": "ms",
        "plausible": (5.0, 200.0),
    },
    "sleep_hours": {
        "api_type": "sleep",
        "label": "Sleep Duration",
        "unit": "hrs",
        "plausible": (0.0, 18.0),
    },
    "steps": {
        "api_type": "steps",
        "label": "Daily Steps",
        "unit": "steps",
        "plausible": (0.0, 60000.0),
    },
}


def normalize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a Fitbit / Google Health API v4 ingestion payload.

    Accepts either:
      - compact daily rows: {"device": ..., "daily_readings": [{"date": "YYYY-MM-DD", "resting_hr_bpm": ...}, ...]}
      - Google Health API v4 keyed series: {"device": ..., "series": {"daily-resting-heart-rate": [{"date": ..., "value": ...}], ...}}
    Returns a clean normalized wearable record ready to store on a patient document.
    """
    device = str(payload.get("device") or "Fitbit Wearable (Google Health API v4)").strip()
    source = str(payload.get("source") or "google_health_api_v4_simulated").strip()
    by_date: dict[str, dict[str, Any]] = {}

    # 1) Compact daily_readings format
    for row in payload.get("daily_readings") or []:
        date_str = str(row.get("date") or "").strip()[:10]
        if not date_str:
            continue
        dt.date.fromisoformat(date_str)  # validate YYYY-MM-DD
        entry = by_date.setdefault(date_str, {"date": date_str})
        for field, spec in FITBIT_DATA_TYPES.items():
            raw = row.get(field)
            if raw is None or raw == "":
                continue
            val = float(raw)
            lo, hi = spec["plausible"]
            if lo <= val <= hi:
                entry[field] = round(val, 2) if field != "steps" else int(round(val))

    # 2) Google Health API v4 series format (keyed by api_type)
    api_to_field = {spec["api_type"]: field for field, spec in FITBIT_DATA_TYPES.items()}
    for api_type, points in (payload.get("series") or {}).items():
        field = api_to_field.get(api_type)
        if not field:
            continue
        lo, hi = FITBIT_DATA_TYPES[field]["plausible"]
        for pt in points or []:
            date_str = str(pt.get("date") or "").strip()[:10]
            if not date_str or pt.get("value") is None:
                continue
            dt.date.fromisoformat(date_str)
            val = float(pt["value"])
            if lo <= val <= hi:
                entry = by_date.setdefault(date_str, {"date": date_str})
                entry[field] = round(val, 2) if field != "steps" else int(round(val))

    readings = [by_date[d] for d in sorted(by_date.keys())][-14:]
    if not readings:
        raise ValueError("No valid daily wearable readings found in payload.")

    return {
        "device": device,
        "source": source,
        "api_schema": "google_health_api_v4",
        "metrics_available": [
            FITBIT_DATA_TYPES[f]["api_type"]
            for f in FITBIT_DATA_TYPES
            if any(f in r for r in readings)
        ],
        "daily_readings": readings,
        "synced_at": payload.get("synced_at") or dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def _metric_trend(readings: list[dict[str, Any]], field: str) -> dict[str, Any] | None:
    vals = [(r["date"], float(r[field])) for r in readings if r.get(field) is not None]
    if not vals:
        return None
    numbers = [v for _, v in vals]
    visit_day_val = numbers[-1]
    week_avg = statistics.mean(numbers)
    if len(numbers) >= 4:
        split = max(2, len(numbers) // 2)
        baseline = statistics.mean(numbers[:split])
        recent = statistics.mean(numbers[-2:])
    elif len(numbers) >= 2:
        baseline = numbers[0]
        recent = numbers[-1]
    else:
        baseline = numbers[0]
        recent = numbers[0]
    delta = recent - baseline
    pct_change = (delta / baseline * 100.0) if baseline else 0.0
    direction = "stable"
    if abs(delta) > 1e-6:
        if field == "skin_temp_delta_c":
            direction = "rising" if delta >= 0.4 else ("falling" if delta <= -0.4 else "stable")
        elif field == "spo2_pct":
            direction = "falling" if delta <= -1.5 else ("rising" if delta >= 1.5 else "stable")
        elif field == "resting_hr_bpm":
            direction = "rising" if delta >= 6.0 else ("falling" if delta <= -6.0 else "stable")
        elif field == "breathing_rate_rpm":
            direction = "rising" if delta >= 2.0 else ("falling" if delta <= -2.0 else "stable")
        elif field == "hrv_rmssd_ms":
            direction = "falling" if pct_change <= -20.0 else ("rising" if pct_change >= 20.0 else "stable")
        elif field == "sleep_hours":
            direction = "falling" if delta <= -1.0 else ("rising" if delta >= 1.0 else "stable")
        elif field == "steps":
            direction = "falling" if pct_change <= -30.0 else ("rising" if pct_change >= 30.0 else "stable")

    return {
        "field": field,
        "api_type": FITBIT_DATA_TYPES[field]["api_type"],
        "label": FITBIT_DATA_TYPES[field]["label"],
        "unit": FITBIT_DATA_TYPES[field]["unit"],
        "visit_day": round(visit_day_val, 2) if field != "steps" else int(round(visit_day_val)),
        "week_avg": round(week_avg, 2) if field != "steps" else int(round(week_avg)),
        "baseline": round(baseline, 2) if field != "steps" else int(round(baseline)),
        "recent_avg": round(recent, 2) if field != "steps" else int(round(recent)),
        "delta": round(delta, 2) if field != "steps" else int(round(delta)),
        "pct_change": round(pct_change, 1),
        "direction": direction,
        "min": round(min(numbers), 2) if field != "steps" else int(round(min(numbers))),
        "max": round(max(numbers), 2) if field != "steps" else int(round(max(numbers))),
        "days": len(numbers),
        "series": [{"date": d, "value": round(v, 2) if field != "steps" else int(round(v))} for d, v in vals],
    }


def analyze_wearable(wearable: dict[str, Any] | None) -> dict[str, Any]:
    """Deterministic multi-day trend & anomaly analysis over a patient's Fitbit readings.

    Returns visit-day averages, 7-day trends per metric, detected anomalies (with ASHA
    check prompts in EN/HI/MR and suggested RAG queries for the NHM/MoHFW protocol index),
    and a short human-readable summary.
    """
    if not wearable or not wearable.get("daily_readings"):
        return {
            "has_data": False,
            "status": "no_wearable_data",
            "visit_day_avg": {},
            "trends": {},
            "anomalies": [],
            "rag_queries": [],
            "summary": "No wearable data available.",
        }

    readings = sorted(wearable["daily_readings"], key=lambda r: r.get("date", ""))
    trends: dict[str, dict[str, Any]] = {}
    visit_day_avg: dict[str, Any] = {}
    for field in FITBIT_DATA_TYPES:
        t = _metric_trend(readings, field)
        if t:
            trends[field] = t
            visit_day_avg[field] = t["visit_day"]

    anomalies: list[dict[str, Any]] = []

    # 1) Skin temperature variation rising (infection / fever signal)
    st = trends.get("skin_temp_delta_c")
    if st:
        last2 = [r.get("skin_temp_delta_c") for r in readings[-2:] if r.get("skin_temp_delta_c") is not None]
        sustained_rise = len(last2) == 2 and all(v >= 0.6 for v in last2)
        if st["visit_day"] >= 0.8 or sustained_rise:
            sev = "high" if st["visit_day"] >= 1.0 or (len(last2) == 2 and all(v >= 0.8 for v in last2)) else "watch"
            anomalies.append({
                "id": "W-TEMP-RISING",
                "severity": sev,
                "metric": "skin_temp_delta_c",
                "summary_en": (f"Skin temperature elevated +{st['visit_day']:.1f}°C above baseline "
                               f"(7-day trend {st['baseline']:+.1f} → {st['recent_avg']:+.1f}°C)."),
                "summary_hi": f"Fitbit में त्वचा का तापमान सामान्य से +{st['visit_day']:.1f}°C बढ़ा हुआ है (पिछले कुछ दिनों से ऊपर जा रहा है)।",
                "summary_mr": f"Fitbit मध्ये त्वचेचे तापमान नेहमीपेक्षा +{st['visit_day']:.1f}°C जास्त आहे (मागील काही दिवसांत वाढत आहे).",
                "summary_ta": f"Fitbit-இல் தோல் வெப்பநிலை இயல்பை விட +{st['visit_day']:.1f}°C உயர்ந்துள்ளது.",
                "asha_check_en": "Measure temperature with thermometer and ask about fever, chills, or burning urination.",
                "asha_check_hi": "थर्मामीटर से बुखार नापें और ठंड लगने या पेशाब में जलन के बारे में पूछें।",
                "asha_check_mr": "थर्मामीटरने ताप मोजा आणि थंडी किंवा लघवीला जळजळ आहे का विचारा.",
                "asha_check_ta": "தெர்மாமீட்டரில் காய்ச்சலை அளவிட்டு, குளிர் அல்லது சிறுநீர் எரிச்சல் உள்ளதா எனக் கேளுங்கள்.",
                "rag_query": "fever temperature more than 38 danger sign infection pregnancy referral",
            })

    # 2) Blood Oxygen (SpO2) drop (anaemia / cardiopulmonary strain)
    sp = trends.get("spo2_pct")
    if sp and (sp["visit_day"] < 94.5 or sp["delta"] <= -2.5):
        sev = "high" if sp["visit_day"] < 94.0 or sp["delta"] <= -3.5 else "watch"
        anomalies.append({
            "id": "W-SPO2-DROP",
            "severity": sev,
            "metric": "spo2_pct",
            "summary_en": (f"Blood oxygen (SpO2) fell to {sp['visit_day']:.1f}% "
                           f"(down from {sp['baseline']:.1f}% baseline over {sp['days']} days)."),
            "summary_hi": f"Fitbit में ऑक्सीजन (SpO2) {sp['baseline']:.1f}% से गिरकर {sp['visit_day']:.1f}% हो गया है।",
            "summary_mr": f"Fitbit मध्ये ऑक्सिजन (SpO2) {sp['baseline']:.1f}% वरून {sp['visit_day']:.1f}% पर्यंत खाली आले आहे.",
            "summary_ta": f"Fitbit-இல் ஆக்சிஜன் (SpO2) {sp['baseline']:.1f}% இலிருந்து {sp['visit_day']:.1f}% ஆக குறைந்துள்ளது.",
            "asha_check_en": "Check for breathlessness at rest, pallor, dizziness, and check haemoglobin (Hb).",
            "asha_check_hi": "आराम में सांस फूलना, पीलापन या चक्कर की जाँच करें और Hb देखें।",
            "asha_check_mr": "विश्रांतीत दम लागणे, फिकटपणा किंवा चक्कर तपासणी करा आणि Hb तपासा.",
            "asha_check_ta": "ஓய்வில் மூச்சுத்திணறல், வெளுப்பு அல்லது தலைசுற்றல் உள்ளதா எனப் பார்த்து Hb சரிபார்க்கவும்.",
            "rag_query": "breathlessness at rest severe anaemia haemoglobin less than 7 referral",
        })

    # 3) Resting Heart Rate rising over the week (cardiovascular / hypertensive / infection / anaemia stress)
    hr = trends.get("resting_hr_bpm")
    if hr and (hr["delta"] >= 10.0 or hr["visit_day"] >= 100.0):
        sev = "high" if hr["delta"] >= 14.0 or hr["visit_day"] >= 105.0 else "watch"
        anomalies.append({
            "id": "W-RHR-RISING",
            "severity": sev,
            "metric": "resting_hr_bpm",
            "summary_en": (f"Resting heart rate rose +{hr['delta']:.0f} bpm over {hr['days']} days "
                           f"({hr['baseline']:.0f} → {hr['visit_day']:.0f} bpm)."),
            "summary_hi": f"पिछले {hr['days']} दिनों में दिल की धड़कन (resting HR) {hr['baseline']:.0f} से बढ़कर {hr['visit_day']:.0f} हो गई है।",
            "summary_mr": f"मागील {hr['days']} दिवसांत हृदयाचे ठोके (resting HR) {hr['baseline']:.0f} वरून {hr['visit_day']:.0f} पर्यंत वाढले आहेत.",
            "summary_ta": f"கடந்த {hr['days']} நாட்களில் ஓய்வு இதயத் துடிப்பு {hr['baseline']:.0f}-இலிருந்து {hr['visit_day']:.0f} ஆக உயர்ந்துள்ளது.",
            "asha_check_en": "Carefully check blood pressure (BP), fever, headache, swelling, and Hb.",
            "asha_check_hi": "BP ध्यान से नापें और सिर दर्द, सूजन, बुखार या कमजोरी पूछें।",
            "asha_check_mr": "BP काळजीपूर्वक मोजा आणि डोकेदुखी, सूज, ताप किंवा अशक्तपणा विचारा.",
            "asha_check_ta": "BP-ஐ கவனமாக அளவிட்டு, தலைவலி, வீக்கம், காய்ச்சல் அல்லது சோர்வு உள்ளதா எனக் கேளுங்கள்.",
            "rag_query": "high blood pressure pre-eclampsia headache oedema severe anaemia danger signs",
        })

    # 4) Breathing rate rising (respiratory / anaemia / fever strain)
    br = trends.get("breathing_rate_rpm")
    if br and (br["visit_day"] >= 20.5 or br["delta"] >= 3.0):
        sev = "high" if br["visit_day"] >= 22.0 or br["delta"] >= 4.0 else "watch"
        anomalies.append({
            "id": "W-BREATH-RISING",
            "severity": sev,
            "metric": "breathing_rate_rpm",
            "summary_en": (f"Sleep breathing rate increased to {br['visit_day']:.1f} br/min "
                           f"(from {br['baseline']:.1f} br/min baseline)."),
            "summary_hi": f"सांस की गति {br['baseline']:.1f} से बढ़कर {br['visit_day']:.1f} प्रति मिनट हो गई है।",
            "summary_mr": f"श्वासोच्छवासाचा वेग {br['baseline']:.1f} वरून {br['visit_day']:.1f} प्रति मिनिट वाढला आहे.",
            "summary_ta": f"சுவாச வேகம் {br['baseline']:.1f}-இலிருந்து {br['visit_day']:.1f} / நிமிடமாக உயர்ந்துள்ளது.",
            "asha_check_en": "Ask about breathlessness at rest or when lying down, and check anaemia/fever.",
            "asha_check_hi": "पूछें कि क्या आराम करते या लेटते समय सांस फूलती है।",
            "asha_check_mr": "विश्रांती घेताना किंवा झोपताना दम लागतो का ते विचारा.",
            "asha_check_ta": "ஓய்வில் அல்லது படுக்கும்போது மூச்சுத்திணறல் உள்ளதா எனக் கேளுங்கள்.",
            "rag_query": "breathlessness at rest danger sign antenatal referral PHC FRU",
        })

    # 5) HRV sustained drop (autonomic / hypertensive / physiological stress)
    hrv = trends.get("hrv_rmssd_ms")
    if hrv and hrv["pct_change"] <= -28.0:
        sev = "high" if hrv["pct_change"] <= -38.0 else "watch"
        anomalies.append({
            "id": "W-HRV-DROP",
            "severity": sev,
            "metric": "hrv_rmssd_ms",
            "summary_en": (f"HRV dropped {abs(hrv['pct_change']):.0f}% over {hrv['days']} days "
                           f"({hrv['baseline']:.0f} → {hrv['visit_day']:.0f} ms), indicating physiological strain."),
            "summary_hi": f"पिछले {hrv['days']} दिनों में HRV {abs(hrv['pct_change']):.0f}% गिरा है ({hrv['baseline']:.0f} → {hrv['visit_day']:.0f} ms), शरीर पर तनाव का संकेत है।",
            "summary_mr": f"मागील {hrv['days']} दिवसांत HRV {abs(hrv['pct_change']):.0f}% कमी झाले आहे ({hrv['baseline']:.0f} → {hrv['visit_day']:.0f} ms), शरीरावर ताण असल्याचे लक्षण आहे.",
            "summary_ta": f"கடந்த {hrv['days']} நாட்களில் HRV {abs(hrv['pct_change']):.0f}% குறைந்துள்ளது ({hrv['baseline']:.0f} → {hrv['visit_day']:.0f} ms).",
            "asha_check_en": "Check BP, headache, blurred vision, face/hand swelling, and rest.",
            "asha_check_hi": "BP, सिर दर्द, धुंधला दिखना और चेहरे/हाथ की सूजन की जाँच करें।",
            "asha_check_mr": "BP, डोकेदुखी, अंधुक दिसणे आणि चेहरा/हातावरील सूज तपासा.",
            "asha_check_ta": "BP, தலைவலி, மங்கலான பார்வை மற்றும் முகம்/கை வீக்கத்தைச் சரிபார்க்கவும்.",
            "rag_query": "pre-eclampsia high blood pressure headache visual disturbances oedema",
        })

    # 6) Sleep / daily activity steep decline (malaise / pain / fatigue)
    sl = trends.get("sleep_hours")
    stp = trends.get("steps")
    sleep_bad = bool(sl and sl["recent_avg"] < 5.5 and sl["delta"] <= -1.2)
    steps_bad = bool(stp and stp["pct_change"] <= -45.0)
    if sleep_bad or steps_bad:
        parts = []
        if sleep_bad and sl:
            parts.append(f"sleep fell from {sl['baseline']:.1f} to {sl['recent_avg']:.1f} hrs")
        if steps_bad and stp:
            parts.append(f"daily steps dropped {abs(stp['pct_change']):.0f}% ({stp['baseline']} → {stp['visit_day']})")
        anomalies.append({
            "id": "W-ACTIVITY-SLEEP-DROP",
            "severity": "watch",
            "metric": "sleep_hours" if sleep_bad else "steps",
            "summary_en": "Sharp drop in rest/activity: " + " and ".join(parts) + ".",
            "summary_hi": "नींद और रोज़ाना चलना-फिरना काफ़ी कम हुआ है — कमजोरी या दर्द के बारे में पूछें।",
            "summary_mr": "झोप आणि रोजची हालचाल खूप कमी झाली आहे — अशक्तपणा किंवा वेदनांबद्दल विचारा.",
            "summary_ta": "தூக்கம் மற்றும் தினசரி நடமாட்டம் கணிசமாக குறைந்துள்ளது — சோர்வு அல்லது வலியைப் பற்றி கேளுங்கள்.",
            "asha_check_en": "Ask about unusual fatigue, abdominal pain, or reduced fetal movement.",
            "asha_check_hi": "अधिक थकान, पेट दर्द या बच्चे के हिलने में कमी के बारे में पूछें।",
            "asha_check_mr": "जास्त थकवा, पोटदुखी किंवा बाळाची हालचाल कमी झाली का विचारा.",
            "asha_check_ta": "அதிக சோர்வு, வயிற்று வலி அல்லது குழந்தையின் அசைவு குறைந்துள்ளதா எனக் கேளுங்கள்.",
            "rag_query": "reduced fetal movement severe abdominal pain weakness anaemia pregnancy",
        })

    sev_rank = {"high": 0, "watch": 1}
    anomalies.sort(key=lambda a: sev_rank.get(a["severity"], 2))
    rag_queries: list[str] = []
    for a in anomalies:
        if a["rag_query"] not in rag_queries:
            rag_queries.append(a["rag_query"])

    high_count = sum(1 for a in anomalies if a["severity"] == "high")
    if anomalies:
        status = "anomalies_detected"
        summary = f"{len(anomalies)} wearable trend anomaly(s) over {len(readings)} days: " + "; ".join(
            a["summary_en"] for a in anomalies[:2]
        )
    else:
        status = "stable"
        bits = []
        if hr:
            bits.append(f"RHR {hr['visit_day']:.0f} bpm")
        if sp:
            bits.append(f"SpO2 {sp['visit_day']:.1f}%")
        if st:
            bits.append(f"skin temp {st['visit_day']:+.1f}°C")
        summary = f"7-day Fitbit trends stable ({', '.join(bits)})."

    return {
        "has_data": True,
        "status": status,
        "device": wearable.get("device", "Fitbit Wearable"),
        "source": wearable.get("source", "google_health_api_v4_simulated"),
        "api_schema": wearable.get("api_schema", "google_health_api_v4"),
        "window_days": len(readings),
        "window_start": readings[0]["date"],
        "window_end": readings[-1]["date"],
        "visit_day_avg": visit_day_avg,
        "trends": trends,
        "anomalies": anomalies,
        "high_anomaly_count": high_count,
        "rag_queries": rag_queries,
        "summary": summary,
    }


def corroborate(
    measured_vitals: dict[str, Any],
    symptoms: list[str] | None,
    analysis: dict[str, Any],
) -> dict[str, Any]:
    """Corroborate ASHA's home-visit measurements & symptoms against Fitbit 7-day trends.

    Returns:
      - status: "corroborated" | "check_discrepancy" | "stable_baseline" | "no_wearable_data"
      - agreements: list of aligned clinical + wearable signals
      - discrepancies: wearable anomalies NOT yet measured/reported by the ASHA today
      - asha_followups_en / hi / mr: concise prompts for the ASHA to verify
      - note: safety reminder that ASHA clinical measurements take precedence
    """
    if not analysis or not analysis.get("has_data"):
        return {
            "status": "no_wearable_data",
            "agreements": [],
            "discrepancies": [],
            "asha_followups_en": [],
            "asha_followups_hi": [],
            "asha_followups_mr": [],
            "asha_followups_ta": [],
            "note": "No Fitbit wearable linked.",
        }

    syms = set(symptoms or [])
    bp_sys = measured_vitals.get("bp_systolic")
    bp_dia = measured_vitals.get("bp_diastolic")
    hb = measured_vitals.get("hb")
    temp = measured_vitals.get("temperature_c")

    high_bp = (bp_sys is not None and float(bp_sys) >= 140) or (bp_dia is not None and float(bp_dia) >= 90)
    borderline_bp = (bp_sys is not None and float(bp_sys) >= 130) or (bp_dia is not None and float(bp_dia) >= 85)
    anaemic_hb = hb is not None and float(hb) < 11.0
    fever_reported = ("fever" in syms) or (temp is not None and float(temp) > 37.8)
    breathless_reported = "breathlessness_at_rest" in syms
    pe_sym = bool(syms & {"severe_headache", "blurred_vision", "upper_abdominal_pain", "swelling_face_hands"})
    fatigue_or_pain = bool(syms & {"fatigue", "reduced_fetal_movement", "severe_abdominal_pain", "headache"})

    agreements: list[str] = []
    discrepancies: list[str] = []
    followups_en: list[str] = []
    followups_hi: list[str] = []
    followups_mr: list[str] = []
    followups_ta: list[str] = []

    for a in analysis.get("anomalies") or []:
        aid = a["id"]
        if aid == "W-TEMP-RISING":
            if fever_reported:
                agreements.append(f"Fitbit skin temp trend ({a['summary_en']}) corroborates today's fever finding.")
            else:
                discrepancies.append(
                    f"Fitbit shows rising skin temp ({a['summary_en']}), but no fever/temperature was recorded today."
                )
                followups_en.append(a["asha_check_en"])
                followups_hi.append(a["asha_check_hi"])
                followups_mr.append(a["asha_check_mr"])
                followups_ta.append(a["asha_check_ta"])
        elif aid in ("W-SPO2-DROP", "W-BREATH-RISING"):
            if breathless_reported or anaemic_hb:
                agreements.append(f"Fitbit respiratory/SpO2 trend ({a['summary_en']}) corroborates anaemia/breathlessness.")
            else:
                discrepancies.append(
                    f"Fitbit shows respiratory/SpO2 anomaly ({a['summary_en']}) not yet noted in today's check."
                )
                followups_en.append(a["asha_check_en"])
                followups_hi.append(a["asha_check_hi"])
                followups_mr.append(a["asha_check_mr"])
                followups_ta.append(a["asha_check_ta"])
        elif aid in ("W-RHR-RISING", "W-HRV-DROP"):
            if high_bp or borderline_bp or pe_sym or fever_reported or anaemic_hb:
                agreements.append(f"Fitbit cardiovascular trend ({a['summary_en']}) corroborates today's clinical strain.")
            else:
                discrepancies.append(
                    f"Fitbit shows multi-day HR/HRV strain ({a['summary_en']}), while today's BP/symptoms look quiet."
                )
                followups_en.append(a["asha_check_en"])
                followups_hi.append(a["asha_check_hi"])
                followups_mr.append(a["asha_check_mr"])
                followups_ta.append(a["asha_check_ta"])
        elif aid == "W-ACTIVITY-SLEEP-DROP":
            if fatigue_or_pain or high_bp or anaemic_hb:
                agreements.append(f"Fitbit rest/activity drop ({a['summary_en']}) aligns with today's visit findings.")
            else:
                discrepancies.append(
                    f"Fitbit shows sharp drop in sleep/activity ({a['summary_en']}); verify hidden fatigue or fetal movement."
                )
                followups_en.append(a["asha_check_en"])
                followups_hi.append(a["asha_check_hi"])
                followups_mr.append(a["asha_check_mr"])
                followups_ta.append(a["asha_check_ta"])

    if discrepancies and agreements:
        status = "corroborated_with_extra_checks"
    elif discrepancies:
        status = "check_discrepancy"
    elif agreements:
        status = "corroborated"
    else:
        status = "stable_baseline"

    return {
        "status": status,
        "agreements": agreements,
        "discrepancies": discrepancies,
        "asha_followups_en": followups_en,
        "asha_followups_hi": followups_hi,
        "asha_followups_mr": followups_mr,
        "asha_followups_ta": followups_ta,
        "wearable_alert": bool(discrepancies or analysis.get("high_anomaly_count", 0) > 0),
        "note": "Clinical triage level comes strictly from MoHFW/NHM rules on ASHA measurements; wearable trends add longitudinal context and follow-up checks.",
    }
