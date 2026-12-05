"""Offline tests for Fitbit / Google Health API v4 ingestion, 7-day trends, corroboration, RAG, and API."""
from __future__ import annotations

import asyncio
import datetime as dt

import pytest

from asha_tai import seed, wearable as W
from asha_tai.tools.wearable_tools import build_wearable_report


def _seeded_patients() -> dict[str, dict]:
    return {p["id"]: p for p in seed.build()["patients"]}


def test_normalize_google_health_api_v4_series_and_filters_implausible():
    payload = {
        "device": "Fitbit Charge 6",
        "series": {
            "daily-resting-heart-rate": [
                {"date": "2026-12-01", "value": 72},
                {"date": "2026-12-02", "value": 999},  # implausible -> ignored
                {"date": "2026-12-03", "value": 86},
            ],
            "daily-oxygen-saturation": [
                {"date": "2026-12-01", "value": 98.0},
                {"date": "2026-12-03", "value": 93.4},
            ],
            "daily-sleep-temperature-derivations": [
                {"date": "2026-12-01", "value": 0.1},
                {"date": "2026-12-03", "value": 1.2},
            ],
            "breathing-rate": [
                {"date": "2026-12-01", "value": 15.5},
                {"date": "2026-12-03", "value": 21.5},
            ],
            "daily-heart-rate-variability": [
                {"date": "2026-12-01", "value": 54},
                {"date": "2026-12-03", "value": 30},
            ],
        },
    }
    norm = W.normalize_payload(payload)
    assert norm["api_schema"] == "google_health_api_v4"
    assert len(norm["daily_readings"]) == 2  # 2026-12-02 had only implausible HR so filtered out
    assert norm["daily_readings"][0]["resting_hr_bpm"] == 72.0
    assert norm["daily_readings"][1]["spo2_pct"] == 93.4
    assert "daily-resting-heart-rate" in norm["metrics_available"]
    assert "daily-sleep-temperature-derivations" in norm["metrics_available"]


def test_normalize_rejects_empty():
    with pytest.raises(ValueError):
        W.normalize_payload({"device": "Fitbit", "daily_readings": []})


def test_seeded_profiles_trends_and_anomalies():
    pts = _seeded_patients()

    # Sunita Devi: anaemia + cardiopulmonary strain trend
    s_an = W.analyze_wearable(pts["pt_sunita_devi"]["wearable"])
    assert s_an["status"] == "anomalies_detected"
    s_ids = {a["id"] for a in s_an["anomalies"]}
    assert {"W-SPO2-DROP", "W-RHR-RISING", "W-BREATH-RISING", "W-HRV-DROP"} <= s_ids
    assert s_an["visit_day_avg"]["spo2_pct"] == 93.2
    assert s_an["visit_day_avg"]["resting_hr_bpm"] == 96.0

    # Rekha Verma: cardiovascular strain (RHR rising + HRV drop + sleep/steps drop)
    r_an = W.analyze_wearable(pts["pt_rekha_verma"]["wearable"])
    r_ids = {a["id"] for a in r_an["anomalies"]}
    assert {"W-RHR-RISING", "W-HRV-DROP", "W-ACTIVITY-SLEEP-DROP"} <= r_ids

    # Snehal Shinde: subclinical fever/infection (skin temp rising +1.3°C + RHR rising)
    sn_an = W.analyze_wearable(pts["pt_snehal_shinde"]["wearable"])
    sn_ids = {a["id"] for a in sn_an["anomalies"]}
    assert {"W-TEMP-RISING", "W-RHR-RISING", "W-HRV-DROP"} <= sn_ids

    # Priyanka Jadhav: healthy stable 7-day baseline
    p_an = W.analyze_wearable(pts["pt_priyanka_jadhav"]["wearable"])
    assert p_an["status"] == "stable" and p_an["anomalies"] == []

    # Sunita Yadav: no wearable linked
    assert pts["pt_sunita_yadav"]["has_wearable"] is False


def test_corroboration_agreements_and_discrepancies():
    pts = _seeded_patients()

    # Case 1: Sunita Devi — ASHA records high BP + Hb 6.5 + severe headache -> corroborated
    s_an = W.analyze_wearable(pts["pt_sunita_devi"]["wearable"])
    corr_s = W.corroborate({"bp_systolic": 155, "bp_diastolic": 100, "hb": 6.5}, ["severe_headache"], s_an)
    assert corr_s["status"] == "corroborated"
    assert len(corr_s["agreements"]) >= 3
    assert corr_s["discrepancies"] == []

    # Case 2: Snehal Shinde — ASHA records normal BP and no fever -> flags discrepancy on skin temp & HR!
    sn_an = W.analyze_wearable(pts["pt_snehal_shinde"]["wearable"])
    corr_sn = W.corroborate({"bp_systolic": 110, "bp_diastolic": 70}, [], sn_an)
    assert corr_sn["status"] == "check_discrepancy"
    assert corr_sn["wearable_alert"] is True
    assert any("skin temp" in d.lower() for d in corr_sn["discrepancies"])
    assert any("thermometer" in f.lower() for f in corr_sn["asha_followups_en"])

    # Case 3: Priyanka Jadhav — stable baseline
    p_an = W.analyze_wearable(pts["pt_priyanka_jadhav"]["wearable"])
    corr_p = W.corroborate({"bp_systolic": 110, "bp_diastolic": 70}, [], p_an)
    assert corr_p["status"] == "stable_baseline"
    assert corr_p["wearable_alert"] is False


def test_wearable_report_retrieves_real_protocol_rag_passages_offline():
    pts = _seeded_patients()
    rep = build_wearable_report(pts["pt_snehal_shinde"], include_protocol_rag=True, allow_embeddings=False)
    assert rep["status"] == "ok"
    assert len(rep["anomalies"]) >= 2
    assert len(rep["protocol_rag"]) >= 1
    assert all(p["source"] and p["text"] for p in rep["protocol_rag"])
    assert rep["protocol_rag"][0]["retrieval"] == "local_index"


def test_prepare_visit_and_sync_tool_with_mock_store(monkeypatch):
    from asha_tai import session as sessions
    from asha_tai import store
    from asha_tai.tools import field as F
    from asha_tai.tools import wearable_tools as WT

    mem: dict[str, dict[str, dict]] = {c: {} for c in store.COLLECTIONS}
    for coll, docs in seed.build().items():
        for d in docs:
            mem[coll][d["id"]] = dict(d)

    monkeypatch.setattr(store, "get", lambda c, i: mem.get(c, {}).get(i))
    monkeypatch.setattr(store, "put", lambda c, i, d, merge=False: (mem.setdefault(c, {}).__setitem__(i, dict(d)) or d))
    monkeypatch.setattr(store, "update", lambda c, i, f: (mem[c][i].update(f) or mem[c][i]))
    monkeypatch.setattr(store, "where", lambda c, *filters, limit=None: [
        d for d in mem.get(c, {}).values()
        if all(d.get(k) == v for k, op, v in filters if op == "==")
    ])
    monkeypatch.setattr(store, "all_docs", lambda c: list(mem.get(c, {}).values()))
    # Force offline local RAG in test so zero cloud calls happen
    from asha_tai.tools import knowledge as K
    orig_search = K.search_protocol_passages
    monkeypatch.setattr(
        K,
        "search_protocol_passages",
        lambda queries, k_per_query=2, max_passages=3, allow_embeddings=True: orig_search(
            queries, k_per_query=k_per_query, max_passages=max_passages, allow_embeddings=False
        ),
    )

    sid = "test_w_sess"
    ctx = sessions.SessionCtx(session_id=sid, asha_id="asha_mr_01", wearable_enabled=True)
    sessions.register(ctx)
    tc = type("TC", (), {"session": type("S", (), {"id": sid})()})()

    # 1) Sync wearable tool on Snehal Shinde
    sync = asyncio.run(WT.sync_wearable_data("pt_snehal_shinde", tool_context=tc))
    assert sync["status"] == "ok" and sync["anomalies"]
    assert sync["protocol_rag"]

    # 2) prepare_visit with normal BP corroborates and surfaces wearable discrepancy + RAG
    prep = asyncio.run(F.prepare_visit("pt_snehal_shinde", 110, 70, symptoms=[], tool_context=tc))
    assert prep["status"] == "pending_confirmation"
    assert prep["triage_level"] == "YELLOW"  # Hb 9.6 carried forward from register
    assert prep["wearable_corroboration"]["status"] in ("check_discrepancy", "corroborated_with_extra_checks")
    assert prep["wearable_corroboration"]["protocol_rag"]

    # 3) Safety invariant: stable Fitbit on Priyanka NEVER downgrades clinical RED BP
    prep_red = asyncio.run(F.prepare_visit("pt_priyanka_jadhav", 150, 96, symptoms=[], tool_context=tc))
    assert prep_red["triage_level"] == "RED"
    assert prep_red["wearable_corroboration"]["status"] == "stable_baseline"
    sessions.unregister(sid)


def test_http_wearable_ingest_and_get_endpoints(monkeypatch):
    from fastapi.testclient import TestClient

    from asha_tai import config, store
    from asha_tai.voice import server

    mem: dict[str, dict[str, dict]] = {c: {} for c in store.COLLECTIONS}
    for coll, docs in seed.build().items():
        for d in docs:
            mem[coll][d["id"]] = dict(d)

    monkeypatch.setattr(config, "ACCESS_CODE", "test-code")
    monkeypatch.setattr(store, "get", lambda c, i: mem.get(c, {}).get(i))
    monkeypatch.setattr(store, "update", lambda c, i, f: (mem[c][i].update(f) or mem[c][i]))
    monkeypatch.setattr(store, "where", lambda c, *filters, limit=None: [
        d for d in mem.get(c, {}).values()
        if all(d.get(k) == v for k, op, v in filters if op == "==")
    ])

    client = TestClient(server.app)
    hdrs = {"X-Access-Code": "test-code"}

    # List patients shows Fitbit-equipped ones first
    r_pts = client.get("/api/patients?asha_id=asha_hi_01", headers=hdrs)
    assert r_pts.status_code == 200
    plist = r_pts.json()["patients"]
    assert plist[0]["has_wearable"] is True

    # GET seeded wearable for Rekha Verma
    r_get = client.get("/api/wearable/pt_rekha_verma", headers=hdrs)
    assert r_get.status_code == 200
    body = r_get.json()
    assert body["status"] == "ok" and body["window_days"] == 7 and body["anomalies"]

    # POST ingest new Fitbit readings onto Sunita Yadav (who had no wearable) + corroborate with ASHA vitals
    today = dt.date(2026, 12, 6)
    readings = [
        {"date": (today - dt.timedelta(days=6 - i)).isoformat(),
         "resting_hr_bpm": 72 + i * 3,
         "spo2_pct": 98.0 - i * 0.8,
         "skin_temp_delta_c": 0.0 + i * 0.2,
         "breathing_rate_rpm": 15.0 + i * 1.1,
         "hrv_rmssd_ms": 55 - i * 4,
         "sleep_hours": 7.5 - i * 0.4,
         "steps": 5500 - i * 500}
        for i in range(7)
    ]
    r_ing = client.post(
        "/api/wearable/ingest",
        headers=hdrs,
        json={
            "patient_id": "pt_sunita_yadav",
            "device": "Fitbit Sense 2",
            "daily_readings": readings,
            "asha_vitals": {"bp_systolic": 116, "bp_diastolic": 74},
            "asha_symptoms": [],
        },
    )
    assert r_ing.status_code == 200
    ing = r_ing.json()
    assert ing["status"] == "ok" and ing["device"] == "Fitbit Sense 2"
    assert ing["anomalies"] and ing["protocol_rag"]
    assert ing["corroboration"]["status"] == "check_discrepancy"
    assert mem["patients"]["pt_sunita_yadav"]["has_wearable"] is True


def test_enriched_seed_data_tamil_and_symptom_checklist():
    from asha_tai.field.agent import build_instruction
    from asha_tai.tools.field import build_symptom_checklist

    data = seed.build()
    asha_ids = {a["id"] for a in data["ashas"]}
    assert {"asha_hi_01", "asha_mr_01", "asha_ta_01"} <= asha_ids

    pts = {p["id"]: p for p in data["patients"]}
    sunita = pts["pt_sunita_devi"]
    assert sunita["last_vitals"]["weight_kg"] > 40
    assert sunita["last_vitals"]["pulse_bpm"] > 50
    assert sunita["last_vitals"]["temperature_c"] > 35
    assert "fatigue" in sunita["last_symptoms"]
    assert sunita["anc_visit_no"] >= 1

    # Tamil patient with Fitbit anomaly prioritizes fever/breathlessness checks
    divya = pts["pt_divya_murugan"]
    assert divya["asha_id"] == "asha_ta_01" and divya["has_wearable"] is True
    an = W.analyze_wearable(divya["wearable"])
    chk = build_symptom_checklist(divya, symptoms=["headache"], denied=["vaginal_bleeding"], wearable_anomalies=an["anomalies"])
    by_code = {c["code"]: c["status"] for c in chk}
    assert by_code["vaginal_bleeding"] == "denied"
    assert by_code["fever"] == "unchecked"
    assert chk[0]["code"] == "fever"  # prioritized by Fitbit skin temp anomaly

    # 4-language instruction builder + one-question-at-a-time pacing
    ta_asha = next(a for a in data["ashas"] if a["id"] == "asha_ta_01")
    for code, label in [("en-IN", "English"), ("hi-IN", "Hindi"), ("ta-IN", "Tamil"), ("mr-IN", "Marathi")]:
        inst = build_instruction(ta_asha, language=code)
        assert label in inst and "ONE QUESTION AT A TIME" in inst


def test_ui_static_files_have_no_emojis():
    import pathlib
    import re

    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    static = pathlib.Path(__file__).resolve().parents[1] / "asha_tai" / "voice" / "static"
    for name in ("index.html", "app.css", "app.js"):
        txt = (static / name).read_text(encoding="utf-8")
        found = emoji_re.findall(txt)
        assert not found, f"Found emojis in {name}: {found}"


def test_clean_cold_import_of_voice_server():
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-c", "import asha_tai.voice.server as s; assert s.app is not None"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr


