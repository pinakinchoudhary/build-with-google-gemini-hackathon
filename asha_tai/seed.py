"""Idempotent synthetic seed for the mock HMIS. This is what "Reset demo data" runs.

All people here are fictional. Names are common Hindi/Marathi given names + surnames combined
at random by a seeded RNG; they are not taken from any real record. Dates are relative to the
day the seed runs (IST), so "Sunita is ~34 weeks pregnant" stays true whenever it is reset.

Usage: uv run python -m asha_tai.seed [--no-bq]
"""
from __future__ import annotations

import argparse
import datetime as dt
import random
from typing import Any

from . import store

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

ASHAS = [
    {"id": "asha_hi_01", "name": "Kamla Yadav", "name_local": "कमला यादव", "language": "hi-IN",
     "villages": ["Rampur", "Devgarh", "Basantpur"], "district": "Sitapur", "state": "Uttar Pradesh",
     "phc": "PHC Rampur"},
    {"id": "asha_mr_01", "name": "Sangita Patil", "name_local": "संगीता पाटील", "language": "mr-IN",
     "villages": ["Wadgaon", "Shirur"], "district": "Pune", "state": "Maharashtra", "phc": "PHC Wadgaon"},
    {"id": "asha_ta_01", "name": "Kavitha Selvam", "name_local": "கவிதா செல்வம்", "language": "ta-IN",
     "villages": ["Katpadi", "Arcot"], "district": "Vellore", "state": "Tamil Nadu", "phc": "PHC Katpadi"},
]

FACILITIES = [
    {"id": "fac_dh_sitapur", "name": "District Hospital Sitapur", "name_local": "जिला अस्पताल सीतापुर",
     "type": "District Hospital (FRU)", "district": "Sitapur", "state": "Uttar Pradesh", "doctor_id": "doc_tripathi"},
    {"id": "fac_rh_shirur", "name": "Rural Hospital Shirur", "name_local": "ग्रामीण रुग्णालय शिरूर",
     "type": "Rural Hospital (FRU)", "district": "Pune", "state": "Maharashtra", "doctor_id": "doc_kulkarni"},
    {"id": "fac_dh_vellore", "name": "District Hospital Vellore", "name_local": "வேலூர் மாவட்ட மருத்துவமனை",
     "type": "District Hospital (FRU)", "district": "Vellore", "state": "Tamil Nadu", "doctor_id": "doc_natarajan"},
]

DOCTORS = [
    {"id": "doc_tripathi", "name": "Dr. Anjali Tripathi", "short": "Dr. Tripathi", "role": "Medical Officer",
     "facility_id": "fac_dh_sitapur"},
    {"id": "doc_kulkarni", "name": "Dr. Mohan Kulkarni", "short": "Dr. Kulkarni", "role": "Medical Officer",
     "facility_id": "fac_rh_shirur"},
    {"id": "doc_natarajan", "name": "Dr. Priya Natarajan", "short": "Dr. Natarajan", "role": "Medical Officer",
     "facility_id": "fac_dh_vellore"},
]

HI_FIRST = ["Rekha", "Pooja", "Anita", "Geeta", "Kavita", "Neha", "Priya", "Rani", "Seema", "Shanti", "Mamta",
            "Radha", "Savitri", "Lakshmi", "Meena", "Suman", "Asha", "Kiran", "Nisha", "Babita", "Sunita"]
HI_LAST = ["Devi", "Yadav", "Verma", "Kumari", "Maurya", "Pal", "Gupta", "Rawat", "Singh", "Prajapati"]
MR_FIRST = ["Priyanka", "Snehal", "Vaishali", "Ashwini", "Manisha", "Jyoti", "Swati", "Rupali", "Sarika",
            "Kalpana", "Archana", "Shubhangi", "Rohini", "Varsha", "Supriya"]
MR_LAST = ["Jadhav", "Shinde", "Pawar", "More", "Kale", "Gaikwad", "Bhosale", "Deshmukh", "Chavan", "Salunkhe"]

DEV = {  # Devanagari spellings for search and display
    "Sunita": "सुनीता", "Devi": "देवी", "Rekha": "रेखा", "Pooja": "पूजा", "Anita": "अनीता", "Geeta": "गीता",
    "Kavita": "कविता", "Neha": "नेहा", "Priya": "प्रिया", "Rani": "रानी", "Seema": "सीमा", "Shanti": "शांति",
    "Mamta": "ममता", "Radha": "राधा", "Savitri": "सावित्री", "Lakshmi": "लक्ष्मी", "Meena": "मीना", "Suman": "सुमन",
    "Asha": "आशा", "Kiran": "किरण", "Nisha": "निशा", "Babita": "बबिता", "Yadav": "यादव", "Verma": "वर्मा",
    "Kumari": "कुमारी", "Maurya": "मौर्य", "Pal": "पाल", "Gupta": "गुप्ता", "Rawat": "रावत", "Singh": "सिंह",
    "Prajapati": "प्रजापति", "Priyanka": "प्रियांका", "Snehal": "स्नेहल", "Vaishali": "वैशाली", "Ashwini": "अश्विनी",
    "Manisha": "मनीषा", "Jyoti": "ज्योती", "Swati": "स्वाती", "Rupali": "रुपाली", "Sarika": "सारिका",
    "Kalpana": "कल्पना", "Archana": "अर्चना", "Shubhangi": "शुभांगी", "Rohini": "रोहिणी", "Varsha": "वर्षा",
    "Supriya": "सुप्रिया", "Jadhav": "जाधव", "Shinde": "शिंदे", "Pawar": "पवार", "More": "मोरे", "Kale": "काळे",
    "Gaikwad": "गायकवाड", "Bhosale": "भोसले", "Deshmukh": "देशमुख", "Chavan": "चव्हाण", "Salunkhe": "साळुंखे",
    "Rampur": "रामपुर", "Devgarh": "देवगढ़", "Basantpur": "बसंतपुर", "Wadgaon": "वडगाव", "Shirur": "शिरूर",
    "Lakshmi": "லட்சுமி", "Divya": "திவ்யா", "Anitha": "அனிதா", "Meenakshi": "மீனாட்சி", "Deepa": "தீபா",
    "Murugan": "முருகன்", "Karthik": "கார்த்திக்", "Sundaram": "சுந்தரம்", "Rajan": "ராஜன்", "Subramanian": "சுப்பிரமணியன்",
    "Katpadi": "காட்பாடி", "Arcot": "ஆற்காடு",
}


def _dev(name: str) -> str:
    return " ".join(DEV.get(p, p) for p in name.split())


def _today() -> dt.date:
    return dt.datetime.now(IST).date()


def _wearable_series(today: dt.date, device: str, rows: list[tuple[float, float, float, float, float, float, int]]) -> dict[str, Any]:
    """Build a 7-day Google Health API v4 / Fitbit wearable record ending on `today`."""
    from . import wearable as W
    n = len(rows)
    daily = []
    for i, (rhr, spo2, temp_d, br, hrv, sleep_h, steps) in enumerate(rows):
        d = (today - dt.timedelta(days=n - 1 - i)).isoformat()
        daily.append({
            "date": d,
            "resting_hr_bpm": rhr,
            "spo2_pct": spo2,
            "skin_temp_delta_c": temp_d,
            "breathing_rate_rpm": br,
            "hrv_rmssd_ms": hrv,
            "sleep_hours": sleep_h,
            "steps": steps,
        })
    return W.normalize_payload({
        "device": device,
        "source": "google_health_api_v4_simulated",
        "daily_readings": daily,
    })


def _patient(pid: str, name: str, age: int, village: str, asha: dict, *, weeks: int | None = None,
             child_months: int | None = None, bp: tuple[int, int] | None = None, hb: float | None = None,
             temperature_c: float | None = None, weight_kg: float | None = None, pulse_bpm: int | None = None,
             urine_protein: str | None = None, fetal_movement: str | None = None,
             last_symptoms: list[str] | None = None, ifa_tablets: int | None = None,
             tt_td_status: str | None = None, anc_visit_no: int | None = None,
             last_visit_days_ago: int = 20, gravida: int = 1, risk: str = "GREEN",
             jsy: str = "eligible", pmmvy: str = "eligible", trend_flag: str | None = None,
             notes: str = "", bank_linked: bool = True,
             wearable: dict[str, Any] | None = None, name_local: str | None = None) -> dict[str, Any]:
    today = _today()
    last_visit = today - dt.timedelta(days=last_visit_days_ago)
    local_nm = name_local or _dev(name)
    p: dict[str, Any] = {
        "id": pid, "name": name, "name_local": local_nm, "age": age, "village": village,
        "village_local": DEV.get(village, village), "district": asha["district"], "state": asha["state"],
        "asha_id": asha["id"], "language": asha["language"], "gravida": gravida,
        "category": "anc" if weeks is not None else "child",
        "risk_level": risk, "trend_flag": trend_flag, "notes": notes,
        "has_wearable": bool(wearable),
        "wearable_device": wearable.get("device") if wearable else None,
        "wearable": wearable,
        "last_symptoms": list(last_symptoms or []),
        "urine_protein": urine_protein or ("negative" if weeks is not None else None),
        "fetal_movement": fetal_movement or ("normal" if weeks and weeks >= 20 else None),
        "ifa_tablets_given": ifa_tablets if ifa_tablets is not None else (60 if weeks and weeks >= 14 else 0),
        "tt_td_status": tt_td_status or ("Td-2 done" if weeks and weeks >= 24 else ("Td-1 done" if weeks else "completed")),
        "anc_visit_no": anc_visit_no if anc_visit_no is not None else (max(1, min(4, weeks // 9)) if weeks else None),
        "bank_account_linked": bank_linked,
        "mcp_card_no": f"MCP-{pid[-4:].upper()}-SYN",
        "last_visit_date": last_visit.isoformat(),
        "next_visit_due": (last_visit + dt.timedelta(days=30)).isoformat(),
        "scheme_status": {"JSY": jsy, "PMMVY": pmmvy, "JSSK": "eligible"},
        "search_keys": sorted({name.lower(), local_nm, village.lower(), DEV.get(village, village)}),
        "synthetic": True,
    }
    if weeks is not None:
        lmp = today - dt.timedelta(weeks=weeks)
        p["lmp"] = lmp.isoformat()
        p["edd"] = (lmp + dt.timedelta(days=280)).isoformat()
    if child_months is not None:
        p["child_dob"] = (today - dt.timedelta(days=int(child_months * 30.4))).isoformat()
        p["child_name"] = f"Baby of {name.split()[0]}"
    if bp or hb or temperature_c or weight_kg or pulse_bpm:
        p["last_vitals"] = {"measured_on": last_visit.isoformat()}
        if bp:
            p["last_vitals"].update({"bp_systolic": bp[0], "bp_diastolic": bp[1]})
        if hb:
            p["last_vitals"]["hb"] = hb
        if temperature_c is not None:
            p["last_vitals"]["temperature_c"] = temperature_c
        if weight_kg is not None:
            p["last_vitals"]["weight_kg"] = weight_kg
        if pulse_bpm is not None:
            p["last_vitals"]["pulse_bpm"] = pulse_bpm
    return p


def build() -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(42)
    rng_rich = random.Random(101)
    hi, mr, ta = ASHAS
    today = _today()
    # 7-day Fitbit profiles: (resting_hr_bpm, spo2_pct, skin_temp_delta_c, breathing_rate_rpm, hrv_rmssd_ms, sleep_hours, steps)
    w_sunita = _wearable_series(today, "Fitbit Inspire 3 (Google Health API v4 · simulated)", [
        (80, 97.6, 0.1, 16.4, 44, 7.1, 4800),
        (82, 97.2, 0.2, 17.0, 42, 6.8, 4500),
        (85, 96.4, 0.2, 18.1, 38, 6.3, 4100),
        (88, 95.5, 0.3, 19.2, 35, 5.9, 3400),
        (91, 94.6, 0.4, 20.1, 31, 5.4, 2900),
        (94, 93.8, 0.5, 21.0, 29, 5.1, 2400),
        (96, 93.2, 0.5, 21.8, 27, 4.9, 2100),
    ])
    w_priyanka = _wearable_series(today, "Fitbit Inspire 3 (Google Health API v4 · simulated)", [
        (72, 98.1, 0.0, 15.0, 56, 7.6, 6100),
        (71, 98.2, 0.1, 14.8, 55, 7.4, 6300),
        (73, 98.0, -0.1, 15.2, 54, 7.5, 5900),
        (72, 98.3, 0.0, 15.1, 57, 7.7, 6200),
        (71, 98.1, 0.1, 14.9, 56, 7.3, 6000),
        (72, 98.0, 0.0, 15.0, 55, 7.5, 6400),
        (72, 98.2, 0.1, 15.1, 56, 7.6, 6150),
    ])
    w_rekha = _wearable_series(today, "Fitbit Charge 6 (Google Health API v4 · simulated)", [
        (74, 97.5, 0.1, 15.8, 52, 7.2, 5400),
        (76, 97.4, 0.1, 16.0, 50, 7.0, 5100),
        (79, 97.1, 0.2, 16.4, 46, 6.5, 4400),
        (82, 96.9, 0.2, 16.8, 41, 6.0, 3900),
        (85, 96.6, 0.3, 17.3, 36, 5.4, 3200),
        (89, 96.4, 0.4, 17.8, 31, 5.0, 2700),
        (91, 96.2, 0.4, 18.2, 28, 4.8, 2500),
    ])
    w_snehal = _wearable_series(today, "Fitbit Charge 6 (Google Health API v4 · simulated)", [
        (70, 98.0, 0.0, 15.2, 58, 7.5, 5800),
        (71, 97.9, 0.1, 15.4, 57, 7.4, 5600),
        (72, 97.8, 0.2, 15.6, 55, 7.1, 5400),
        (75, 97.5, 0.4, 16.2, 51, 6.8, 4900),
        (79, 97.1, 0.7, 17.1, 45, 6.1, 3800),
        (83, 96.8, 1.0, 18.0, 39, 5.5, 3100),
        (86, 96.5, 1.3, 18.8, 35, 5.1, 2600),
    ])
    patients: list[dict[str, Any]] = [
        # Demo flow 1 (Hinglish). Brief: 24, Rampur, ~34 weeks, last Hb 6.5, eligible JSY + PMMVY.
        _patient("pt_sunita_devi", "Sunita Devi", 24, "Rampur", hi, weeks=34, bp=(128, 84), hb=6.5,
                 temperature_c=37.1, weight_kg=54.2, pulse_bpm=92, urine_protein="trace",
                 fetal_movement="normal", last_symptoms=["fatigue", "swelling_feet"],
                 ifa_tablets=90, tt_td_status="Td-2 done", anc_visit_no=3,
                 last_visit_days_ago=21, risk="RED", gravida=1,
                 notes="Severe anaemia at last check (Hb 6.5); therapeutic IFA started. Watch for BP rise & headache.",
                 trend_flag="Fitbit 7-day trend: RHR rising (80 → 96 bpm), SpO2 falling (97.6% → 93.2%), breathing rate rising.",
                 wearable=w_sunita),
        # Ambiguity case: "Sunita" alone matches two people.
        _patient("pt_sunita_yadav", "Sunita Yadav", 29, "Devgarh", hi, weeks=22, bp=(112, 72), hb=10.8,
                 temperature_c=36.8, weight_kg=56.5, pulse_bpm=78, last_symptoms=[],
                 ifa_tablets=60, tt_td_status="Td-1 done", anc_visit_no=2,
                 last_visit_days_ago=12, gravida=2, pmmvy="received"),
        # Demo flow 2 (Marathi), routine visit with healthy normal Fitbit baseline.
        _patient("pt_priyanka_jadhav", "Priyanka Jadhav", 26, "Wadgaon", mr, weeks=24, bp=(110, 70), hb=11.4,
                 temperature_c=36.7, weight_kg=58.0, pulse_bpm=74, last_symptoms=[],
                 ifa_tablets=90, tt_td_status="Td-2 done", anc_visit_no=2,
                 last_visit_days_ago=28, gravida=1, wearable=w_priyanka),
        # Wearable cardiovascular strain trend (pre-eclampsia / BP watch).
        _patient("pt_rekha_verma", "Rekha Verma", 31, "Basantpur", hi, weeks=30, bp=(132, 86), hb=10.2,
                 temperature_c=37.0, weight_kg=62.4, pulse_bpm=86, urine_protein="trace",
                 last_symptoms=["headache", "swelling_feet"], ifa_tablets=90, anc_visit_no=3,
                 last_visit_days_ago=9, gravida=3, risk="YELLOW", pmmvy="not_eligible_third_child",
                 notes="Borderline BP last visit; mild pedal oedema and headache. Monitor closely.",
                 trend_flag="Fitbit 7-day trend: RHR rising (74 → 91 bpm), HRV falling (-46%), sleep & steps dropping.",
                 wearable=w_rekha),
        # Wearable subclinical fever / infection trend (Marathi).
        _patient("pt_snehal_shinde", "Snehal Shinde", 19, "Shirur", mr, weeks=16, bp=(104, 66), hb=9.6,
                 temperature_c=37.2, weight_kg=49.5, pulse_bpm=82, last_symptoms=["fatigue", "vomiting"],
                 ifa_tablets=30, tt_td_status="Td-1 done", anc_visit_no=1,
                 last_visit_days_ago=35, gravida=1, risk="YELLOW",
                 notes="Young primigravida with moderate anaemia (Hb 9.6) and mild nausea.",
                 trend_flag="Fitbit 7-day trend: skin temp rising (+1.3°C above baseline over 3 nights), RHR rising.",
                 wearable=w_snehal),
    ]
    used = {p["name"] for p in patients}
    n_extra = 40 - len(patients)
    for i in range(n_extra):
        asha = hi if i % 5 < 3 else mr
        firsts, lasts = (HI_FIRST, HI_LAST) if asha is hi else (MR_FIRST, MR_LAST)
        while True:
            name = f"{rng.choice(firsts)} {rng.choice(lasts)}"
            if name not in used and not name.startswith("Sunita"):
                used.add(name)
                break
        village = rng.choice(asha["villages"])
        pid = f"pt_{i + 1:03d}"
        if rng.random() < 0.7:
            weeks = rng.randint(8, 38)
            sys_ = rng.randint(98, 128)
            dia = rng.randint(60, min(84, sys_ - 28))
            hb = round(rng.uniform(9.0, 12.8), 1)
            patients.append(_patient(pid, name, rng.randint(19, 34), village, asha, weeks=weeks, bp=(sys_, dia),
                                     hb=hb, last_visit_days_ago=rng.randint(3, 45), gravida=rng.randint(1, 3),
                                     pmmvy=rng.choice(["eligible", "eligible", "received"]),
                                     bank_linked=rng.random() > 0.15))
        else:
            patients.append(_patient(pid, name, rng.randint(20, 33), village, asha,
                                     child_months=rng.randint(1, 18), hb=round(rng.uniform(10.0, 12.5), 1),
                                     last_visit_days_ago=rng.randint(3, 60), gravida=rng.randint(1, 3),
                                     jsy="received", pmmvy="received"))

    # Enrich generated patients with realistic baseline vitals & symptoms (using separate RNG so names never shift)
    for p in patients[5:]:
        lv = p.setdefault("last_vitals", {"measured_on": p["last_visit_date"]})
        lv["temperature_c"] = round(rng_rich.uniform(36.5, 37.3), 1)
        lv["weight_kg"] = round(rng_rich.uniform(47.0, 65.0), 1)
        lv["pulse_bpm"] = rng_rich.randint(70, 88)
        if p["category"] == "anc" and rng_rich.random() < 0.35:
            p["last_symptoms"] = [rng_rich.choice(["fatigue", "headache", "swelling_feet", "vomiting"])]

    # Tamil Nadu patients (asha_ta_01) for Tamil / English demos
    w_divya = _wearable_series(today, "Fitbit Charge 6 (Google Health API v4 · simulated)", [
        (76, 97.8, 0.1, 15.8, 50, 7.2, 5200),
        (78, 97.4, 0.2, 16.4, 47, 6.8, 4800),
        (81, 96.9, 0.4, 17.2, 42, 6.2, 4100),
        (85, 96.0, 0.7, 18.4, 37, 5.7, 3400),
        (89, 95.1, 0.9, 19.6, 33, 5.3, 2800),
        (92, 94.3, 1.1, 20.5, 30, 5.0, 2400),
        (95, 93.8, 1.2, 21.4, 28, 4.8, 2100),
    ])
    w_lakshmi = _wearable_series(today, "Fitbit Inspire 3 (Google Health API v4 · simulated)", [
        (71, 98.3, 0.0, 14.9, 58, 7.7, 6000),
        (72, 98.1, 0.0, 15.1, 57, 7.5, 6200),
        (70, 98.2, 0.1, 15.0, 59, 7.6, 5900),
        (71, 98.0, 0.0, 14.8, 58, 7.4, 6100),
        (72, 98.2, -0.1, 15.2, 56, 7.5, 6300),
        (71, 98.1, 0.0, 15.0, 57, 7.6, 6050),
        (71, 98.2, 0.0, 15.0, 58, 7.6, 6150),
    ])
    patients.extend([
        _patient("pt_divya_murugan", "Divya Murugan", 25, "Katpadi", ta, weeks=32, bp=(134, 88), hb=8.4,
                 temperature_c=37.4, weight_kg=57.0, pulse_bpm=88, urine_protein="trace",
                 last_symptoms=["headache", "fatigue"], ifa_tablets=90, anc_visit_no=3,
                 last_visit_days_ago=18, risk="YELLOW", gravida=1, name_local="திவ்யா முருகன்",
                 notes="Moderate anaemia (Hb 8.4) and rising BP trend; verify headache, vision & fever.",
                 trend_flag="Fitbit 7-day trend: RHR rising (76 → 95 bpm), skin temp +1.2°C, SpO2 falling to 93.8%.",
                 wearable=w_divya),
        _patient("pt_lakshmi_karthik", "Lakshmi Karthik", 27, "Arcot", ta, weeks=26, bp=(112, 72), hb=11.6,
                 temperature_c=36.8, weight_kg=59.2, pulse_bpm=73, last_symptoms=[],
                 ifa_tablets=90, anc_visit_no=2, last_visit_days_ago=25, risk="GREEN", gravida=1,
                 name_local="லட்சுமி கார்த்திக்", wearable=w_lakshmi),
        _patient("pt_anitha_rajan", "Anitha Rajan", 22, "Katpadi", ta, weeks=20, bp=(108, 68), hb=10.4,
                 temperature_c=36.9, weight_kg=51.8, pulse_bpm=79, last_symptoms=["fatigue"],
                 ifa_tablets=60, anc_visit_no=2, last_visit_days_ago=32, risk="YELLOW", gravida=2,
                 name_local="அனிதா ராஜன்", pmmvy="eligible"),
        _patient("pt_meenakshi_sundaram", "Meenakshi Sundaram", 30, "Arcot", ta, weeks=36, bp=(126, 82), hb=9.8,
                 temperature_c=37.0, weight_kg=63.1, pulse_bpm=84, last_symptoms=["swelling_feet"],
                 ifa_tablets=120, anc_visit_no=4, last_visit_days_ago=10, risk="YELLOW", gravida=2,
                 name_local="மீனாட்சி சுந்தரம்", notes="36 weeks: confirm birth preparedness & FRU transport."),
    ])

    today = _today()
    visits = [
        {"id": "v_seed_sunita_1", "patient_id": "pt_sunita_devi", "asha_id": hi["id"],
         "date": (today - dt.timedelta(days=21)).isoformat(),
         "timestamp": dt.datetime.combine(today - dt.timedelta(days=21), dt.time(10, 30), IST).isoformat(),
         "vitals": {"bp_systolic": 128, "bp_diastolic": 84, "hb": 6.5, "temperature_c": 37.1, "weight_kg": 54.2, "pulse_bpm": 92},
         "symptoms": ["fatigue", "swelling_feet"],
         "denied_symptoms": ["vaginal_bleeding", "blurred_vision", "convulsions"],
         "triage_level": "RED", "rules_fired": ["R-HB-LT7"], "language": "hi-IN", "source": "seed",
         "transcript_excerpt": "(seed) Hb 6.5, thakaan, pair mein halki soojan. Koi khoon ya dhundhla dikhna nahi."},
        {"id": "v_seed_rekha_1", "patient_id": "pt_rekha_verma", "asha_id": hi["id"],
         "date": (today - dt.timedelta(days=9)).isoformat(),
         "timestamp": dt.datetime.combine(today - dt.timedelta(days=9), dt.time(11, 15), IST).isoformat(),
         "vitals": {"bp_systolic": 132, "bp_diastolic": 86, "hb": 10.2, "temperature_c": 37.0, "weight_kg": 62.4, "pulse_bpm": 86},
         "symptoms": ["headache", "swelling_feet"],
         "denied_symptoms": ["blurred_vision", "vaginal_bleeding", "reduced_fetal_movement"],
         "triage_level": "YELLOW", "rules_fired": ["Y-HB-7-11"], "language": "hi-IN", "source": "seed",
         "transcript_excerpt": "(seed) BP 132/86, Hb 10.2, halka sir dard."},
        {"id": "v_seed_priyanka_1", "patient_id": "pt_priyanka_jadhav", "asha_id": mr["id"],
         "date": (today - dt.timedelta(days=28)).isoformat(),
         "timestamp": dt.datetime.combine(today - dt.timedelta(days=28), dt.time(11, 0), IST).isoformat(),
         "vitals": {"bp_systolic": 110, "bp_diastolic": 70, "hb": 11.4, "temperature_c": 36.7, "weight_kg": 58.0, "pulse_bpm": 74},
         "symptoms": [], "denied_symptoms": ["severe_headache", "vaginal_bleeding", "fever"],
         "triage_level": "GREEN", "rules_fired": [], "language": "mr-IN", "source": "seed",
         "transcript_excerpt": "(seed) BP 110/70, Hb 11.4, काही त्रास नाही."},
        {"id": "v_seed_divya_1", "patient_id": "pt_divya_murugan", "asha_id": ta["id"],
         "date": (today - dt.timedelta(days=18)).isoformat(),
         "timestamp": dt.datetime.combine(today - dt.timedelta(days=18), dt.time(10, 0), IST).isoformat(),
         "vitals": {"bp_systolic": 134, "bp_diastolic": 88, "hb": 8.4, "temperature_c": 37.4, "weight_kg": 57.0, "pulse_bpm": 88},
         "symptoms": ["headache", "fatigue"],
         "denied_symptoms": ["vaginal_bleeding", "blurred_vision", "reduced_fetal_movement"],
         "triage_level": "YELLOW", "rules_fired": ["Y-HB-7-11"], "language": "ta-IN", "source": "seed",
         "transcript_excerpt": "(seed) BP 134/88, Hb 8.4, தலைவலி மற்றும் சோர்வு."},
    ]
    claims = [
        {"id": "cl_seed_001", "patient_id": "pt_sunita_yadav", "scheme": "PMMVY", "amount_inr": 5000,
         "status": "paid", "missing_documents": [], "created_at": (today - dt.timedelta(days=90)).isoformat(),
         "source": "seed"},
    ]
    return {"ashas": ASHAS, "facilities": FACILITIES, "doctors": DOCTORS, "patients": patients,
            "visits": visits, "claims": claims}


def reset(mirror_to_bq: bool = True) -> dict[str, int]:
    from . import config
    config.BQ_MIRROR = mirror_to_bq
    data = build()
    wiped = store.wipe(store.RESETTABLE)  # never wipes `usage` (spend cap) or `meta`
    store.set_epoch(store.epoch() + 1)
    counts = {"wiped": wiped}
    for coll, docs in data.items():
        store.put_many(coll, docs)
        counts[coll] = len(docs)
    store.flush_mirror(timeout=60)
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-bq", action="store_true", help="skip BigQuery mirror")
    args = ap.parse_args()
    print(reset(mirror_to_bq=not args.no_bq))
