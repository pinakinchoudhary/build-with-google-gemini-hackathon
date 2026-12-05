"""Integration: the two-phase write against real Firestore. Run with: RUN_FIRESTORE_TESTS=1 pytest -q -s tests/test_flow_firestore.py
Resets demo data at start and end."""
import asyncio
import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("RUN_FIRESTORE_TESTS") != "1", reason="needs Firestore")


class TC:  # minimal stand-in for ADK ToolContext
    def __init__(self, sid):
        self.session = type("S", (), {"id": sid})()


def test_sunita_flow_end_to_end():
    from asha_tai import config, seed, store
    from asha_tai import session as sessions
    from asha_tai.tools import field as F

    config.BQ_MIRROR = False
    seed.reset(mirror_to_bq=False)
    sid = "test_" + str(int(time.time()))
    ctx = sessions.SessionCtx(session_id=sid, asha_id="asha_hi_01")
    sessions.register(ctx)
    tc = TC(sid)
    run = asyncio.run

    amb = run(F.find_patient("Sunita", "", tool_context=tc))
    assert amb["status"] == "ambiguous" and len(amb["candidates"]) == 2
    f = run(F.find_patient("Sunita Devi", "Rampur", tool_context=tc))
    assert f["status"] == "found" and f["patient"]["patient_id"] == "pt_sunita_devi"
    f2 = run(F.find_patient("सुनीता देवी", "", tool_context=tc))
    assert f2["status"] == "found" and f2["patient"]["patient_id"] == "pt_sunita_devi"
    s = run(F.get_patient_summary("pt_sunita_devi", tool_context=tc))
    assert s["last_vitals"]["hb"] == 6.5 and 33 <= s["pregnancy_weeks"] <= 35

    # missing BP -> ask again, nothing written
    m = run(F.prepare_visit("pt_sunita_devi", bp_systolic=None, bp_diastolic=None, symptoms=["severe_headache"], tool_context=tc))
    assert m["status"] == "needs_clarification"

    p = run(F.prepare_visit("pt_sunita_devi", 155, 100, symptoms=["severe_headache", "swelling_feet"],
                            heard_corrections="BP 145/100 -> 155/100", tool_context=tc))
    assert p["status"] == "pending_confirmation" and p["triage_level"] == "RED" and "referral_bundled" in p
    assert {r["id"] for r in p["rules_fired"]} >= {"R-BP-140-90", "R-HB-LT7", "R-PE-SIGNS"}
    pid = p["pending_id"]

    # commit before read-back / confirmation is refused
    assert run(F.commit_action(pid, tool_context=tc))["status"] == "not_confirmed"
    ctx.on_agent_output()  # read-back starts
    ctx.on_user_transcript("Sunita Devi ka checkup", finished=True)  # late tail of triggering utterance: too soon
    assert run(F.commit_action(pid, tool_context=tc))["status"] == "not_confirmed"
    time.sleep(0.9)
    ctx.on_agent_output()
    ctx.on_user_transcript("Haan, bana do.", finished=True)
    c = run(F.commit_action(pid, tool_context=tc))
    assert c["status"] == "committed" and c["triage_level"] == "RED" and c["referral_status"] == "pending_approval"
    assert run(F.commit_action(pid, tool_context=tc))["status"] == "already_committed"  # idempotent

    v = store.get("visits", c["visit_id"])
    assert v["vitals"] == {"bp_systolic": 155, "bp_diastolic": 100} and v["triage_level"] == "RED"
    r = store.get("referrals", c["referral_id"])
    assert r["status"] == "pending_approval" and r["doctor_short"] == "Dr. Tripathi"
    assert store.get("patients", "pt_sunita_devi")["last_vitals"]["bp_systolic"] == 155

    # duplicate same day -> held, not written
    d = run(F.prepare_visit("pt_sunita_devi", 150, 100, tool_context=tc))
    assert d["status"] == "duplicate"
    assert len(store.where("visits", ("patient_id", "==", "pt_sunita_devi"))) == 2  # seed + today

    # undo removes visit + referral and restores patient
    u = run(F.undo_last_action(tool_context=tc))
    assert u["status"] == "undone"
    assert store.get("visits", c["visit_id"]) is None and store.get("referrals", c["referral_id"]) is None
    assert store.get("patients", "pt_sunita_devi")["last_vitals"]["bp_systolic"] == 128
    assert run(F.undo_last_action(tool_context=tc))["status"] == "no_results"

    trail_rows = store.where("actions", ("session_id", "==", sid))
    assert {"find_patient", "prepare_visit", "commit_action", "undo_last_action", "referral"} <= {a["tool"] for a in trail_rows}
    seed.reset(mirror_to_bq=False)
