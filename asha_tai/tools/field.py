"""Field-agent tools (voice). Two-phase writes: prepare_* creates a pending action and writes
nothing to the visit/referral/claim records; commit_action executes it only after the server
gate in session.py has seen a read-back followed by a fresh user utterance.

No tool accepts a risk level: the level always comes from rules.engine.evaluate().
"""
from __future__ import annotations

import asyncio
import datetime as dt
import difflib
import time
import uuid
from typing import Any

from google.adk.tools import ToolContext

from .. import session as sessions
from .. import store
from .. import wearable as W
from ..rules import engine
from . import trail

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _ctx(tool_context: ToolContext | None) -> sessions.SessionCtx:
    sid = tool_context.session.id if tool_context is not None else "local"
    ctx = sessions.get(sid)
    if ctx is None:  # e.g. adk web / unit tests
        ctx = sessions.SessionCtx(session_id=sid, asha_id="asha_hi_01")
        sessions.register(ctx)
    return ctx


def _weeks(p: dict[str, Any]) -> int | None:
    if not p.get("lmp"):
        return None
    lmp = dt.date.fromisoformat(p["lmp"])
    return (dt.datetime.now(IST).date() - lmp).days // 7


def _brief(p: dict[str, Any]) -> dict[str, Any]:
    out = {"patient_id": p["id"], "name": p["name"], "name_local": p.get("name_local"), "age": p.get("age"),
           "village": p["village"]}
    w = _weeks(p)
    if w is not None:
        out["pregnancy_weeks"] = w
    if p.get("child_dob"):
        out["child_dob"] = p["child_dob"]
    return out


def _norm(s: str) -> str:
    return " ".join(s.lower().replace(".", " ").split())


def match_score(name: str, village: str, p: dict[str, Any]) -> float:
    """Fuzzy name (+ village) score in 0..1. A first name alone ("Sunita") matches every Sunita; once a surname
    is spoken, only the full name counts, so "Geeta Maurya" does not tie with "Geeta Verma"."""
    q, qv = _norm(name), _norm(village)
    keys = [k for k in (_norm(p["name"]), _norm(p.get("name_local", ""))) if k]
    s = max(difflib.SequenceMatcher(None, q, k).ratio() for k in keys)
    if len(q.split()) == 1:
        s = max(s, max(difflib.SequenceMatcher(None, q, k.split()[0]).ratio() for k in keys) * 0.85)
    if qv:
        vs = max(difflib.SequenceMatcher(None, qv, _norm(v)).ratio()
                 for v in (p["village"], p.get("village_local", "")) if v)
        s = s * 0.75 + vs * 0.25 if vs > 0.6 else s * 0.6
    return s


# --------------------------------------------------------------------------------------------
async def find_patient(name: str, village: str = "", tool_context: ToolContext = None) -> dict:
    """Find the woman this visit is about in the ASHA's register.

    Args:
      name: the patient's name as spoken (Latin or Devanagari script), e.g. "Sunita Devi".
      village: village name if said, e.g. "Rampur". Empty if not said.
    Returns status "found" with one patient, "ambiguous" with candidates to ask about, or "not_found".
    """
    ctx = _ctx(tool_context)
    t0 = time.time()
    patients = await asyncio.to_thread(store.where, "patients", ("asha_id", "==", ctx.asha_id))
    scored = sorted(((match_score(name, village, p), p) for p in patients), key=lambda x: -x[0])
    good = [(s, p) for s, p in scored if s >= 0.72]
    if not good:
        res = {"status": "not_found", "retryable": True,
               "message": "No patient with that name in this ASHA's register. Ask for the full name and village."}
    elif len(good) == 1 or good[0][0] - good[1][0] > 0.12:
        res = {"status": "found", "patient": _brief(good[0][1])}
    else:
        res = {"status": "ambiguous", "retryable": True,
               "candidates": [_brief(p) for _, p in good[:4]],
               "message": "More than one match. Ask which one (village or surname)."}
    await trail.record(ctx, "find_patient", {"name": name, "village": village}, res["status"],
                       summary=(res.get("patient") or {}).get("name") or
                       ", ".join(c["name"] + " (" + c["village"] + ")" for c in res.get("candidates", [])) or "no match",
                       latency_ms=int((time.time() - t0) * 1000))
    return res


def build_symptom_checklist(
    p: dict[str, Any],
    symptoms: list[str] | None = None,
    denied: list[str] | None = None,
    wearable_anomalies: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Ordered one-by-one antenatal symptom confirmation checklist tailored to gestation & wearable alerts."""
    present = set(symptoms or [])
    absent = set(denied or [])
    weeks = _weeks(p) or 0
    anom_ids = {a.get("id") for a in (wearable_anomalies or [])}
    items = [
        ("severe_headache", "Any severe headache or blurred vision?"),
        ("swelling_face_hands", "Any swelling on the face or hands (not just feet)?"),
        ("vaginal_bleeding", "Any vaginal bleeding or leaking fluid?"),
        ("fever", "Any fever, chills, or burning when urinating?"),
        ("breathlessness_at_rest", "Any breathlessness even while resting?"),
    ]
    if weeks >= 20:
        items.insert(2, ("reduced_fetal_movement", "Is the baby moving normally today?"))
    # Prioritize items matching Fitbit anomalies to the top of the checklist
    priority = []
    if "W-TEMP-RISING" in anom_ids:
        priority.append("fever")
    if anom_ids & {"W-SPO2-DROP", "W-BREATH-RISING"}:
        priority.append("breathlessness_at_rest")
    if anom_ids & {"W-RHR-RISING", "W-HRV-DROP"}:
        priority.extend(["severe_headache", "swelling_face_hands"])
    items.sort(key=lambda it: (priority.index(it[0]) if it[0] in priority else 99))
    out = []
    for code, question in items:
        state = "present" if code in present else ("denied" if code in absent else "unchecked")
        out.append({"code": code, "question": question, "status": state})
    return out


async def get_patient_summary(patient_id: str, tool_context: ToolContext = None) -> dict:
    """History for one patient: last vitals, last visit, pregnancy weeks, scheme status, wearable summary,
    and the one-by-one symptom confirmation checklist. Call this after find_patient, before discussing the visit."""
    ctx = _ctx(tool_context)
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        return {"status": "not_found", "retryable": False, "message": "Unknown patient_id."}
    visits = await asyncio.to_thread(store.where, "visits", ("patient_id", "==", patient_id))
    visits.sort(key=lambda v: v.get("timestamp", ""), reverse=True)
    has_wearable = bool(p.get("has_wearable") and (p.get("wearable") or {}).get("daily_readings"))
    wearable_summary = None
    w_anoms: list[dict[str, Any]] = []
    if has_wearable and ctx.wearable_enabled:
        analysis = W.analyze_wearable(p.get("wearable"))
        ctx.wearable_synced_patients.add(patient_id)
        w_anoms = analysis["anomalies"]
        wearable_summary = {
            "device": analysis["device"],
            "status": analysis["status"],
            "window_days": analysis["window_days"],
            "visit_day_avg": analysis["visit_day_avg"],
            "anomalies": w_anoms,
            "summary": analysis["summary"],
        }
    checklist = build_symptom_checklist(p, wearable_anomalies=w_anoms)
    res = {"status": "ok", **_brief(p), "risk_level_last": p.get("risk_level"),
           "last_vitals": p.get("last_vitals"), "last_visit_date": p.get("last_visit_date"),
           "last_symptoms": p.get("last_symptoms") or [],
           "urine_protein": p.get("urine_protein"), "fetal_movement": p.get("fetal_movement"),
           "ifa_tablets_given": p.get("ifa_tablets_given"), "tt_td_status": p.get("tt_td_status"),
           "anc_visit_no": p.get("anc_visit_no"),
           "next_visit_due": p.get("next_visit_due"), "scheme_status": p.get("scheme_status"),
           "trend_flag": p.get("trend_flag") if ctx.wearable_enabled else None, "notes": p.get("notes"),
           "has_wearable": has_wearable, "wearable_device": p.get("wearable_device"),
           "wearable_enabled_in_ui": ctx.wearable_enabled,
           "wearable_sync_recommended": has_wearable and ctx.wearable_enabled,
           "wearable_summary": wearable_summary,
           "symptom_checklist": checklist,
           "recent_visits": [{"date": v["date"], "vitals": v.get("vitals"), "symptoms": v.get("symptoms"),
                              "triage_level": v.get("triage_level")} for v in visits[:3]]}
    await trail.record(ctx, "get_patient_summary", {"patient_id": patient_id}, "ok",
                       summary=f"{p['name']}: last {_fmt_vitals(p.get('last_vitals') or {})}"
                               + (f" · Fitbit: {wearable_summary['summary']}" if wearable_summary else ""))
    return res


def _fmt_vitals(v: dict[str, Any]) -> str:
    parts = []
    if v.get("bp_systolic") and v.get("bp_diastolic"):
        parts.append(f"BP {v['bp_systolic']:g}/{v['bp_diastolic']:g}")
    if v.get("hb"):
        parts.append(f"Hb {v['hb']:g}")
    if v.get("temperature_c"):
        parts.append(f"Temp {v['temperature_c']:g}°C")
    if v.get("weight_kg"):
        parts.append(f"Wt {v['weight_kg']:g} kg")
    if v.get("pulse_bpm"):
        parts.append(f"Pulse {v['pulse_bpm']:g}")
    return ", ".join(parts) or "no vitals"


def patient_flags(p: dict[str, Any]) -> list[str]:
    """Facts from the register that rules can use (never supplied by the model)."""
    flags = []
    age = p.get("age")
    if age is not None and age < 19:
        flags.append("age_under_19")
    if age is not None and age > 40:
        flags.append("age_over_40")
    if p.get("category") == "anc" and (p.get("gravida") or 1) >= 4:  # 3 children already + this pregnancy
        flags.append("three_or_more_children")
    return flags


def _default_facility(p: dict[str, Any]) -> dict[str, Any]:
    facs = store.where("facilities", ("state", "==", p["state"]))
    return facs[0] if facs else store.all_docs("facilities")[0]


async def prepare_visit(patient_id: str, bp_systolic: float | None = None, bp_diastolic: float | None = None,
                        hb: float | None = None, temperature_c: float | None = None,
                        weight_kg: float | None = None, pulse_bpm: float | None = None,
                        symptoms: list[str] | None = None, denied_symptoms: list[str] | None = None,
                        other_symptoms: str = "", heard_corrections: str = "",
                        tool_context: ToolContext = None) -> dict:
    """Check today's home-visit values against the danger-sign rules and prepare (not save) the visit.

    Writes nothing. Returns a pending_id, the triage level decided by the rules engine, the rules
    that fired with their source, symptom confirmation coverage, and what to read back. If the level
    is RED a referral is bundled into the same pending action. Read it back with the FINAL numbers
    and ask to confirm before calling commit_action.

    Args:
      patient_id: from find_patient.
      bp_systolic, bp_diastolic: today's BP. If the ASHA corrected herself, pass the LAST value she said.
      hb: haemoglobin g/dL if measured today, else leave empty (last Hb on record is used).
      temperature_c: body temperature in Celsius if measured.
      weight_kg: mother's weight in kg if measured today.
      pulse_bpm: pulse rate in bpm if measured today.
      symptoms: canonical symptom codes confirmed PRESENT today (e.g. "severe_headache").
      denied_symptoms: canonical symptom codes explicitly confirmed ABSENT today (e.g. "vaginal_bleeding").
      other_symptoms: anything said that has no code, in plain words.
      heard_corrections: if a value was corrected mid-sentence, what was heard, e.g. "BP 145/100 -> 155/100".
    """
    ctx = _ctx(tool_context)
    t0 = time.time()
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        return {"status": "not_found", "retryable": False, "message": "Unknown patient_id; call find_patient."}
    args = {"patient_id": patient_id, "bp_systolic": bp_systolic, "bp_diastolic": bp_diastolic, "hb": hb,
            "temperature_c": temperature_c, "weight_kg": weight_kg, "pulse_bpm": pulse_bpm,
            "symptoms": symptoms or [], "denied_symptoms": denied_symptoms or [],
            "other_symptoms": other_symptoms, "heard_corrections": heard_corrections}

    today = store.today_ist()
    dups = await asyncio.to_thread(store.where, "visits", ("patient_id", "==", patient_id), ("date", "==", today))
    if dups:
        res = {"status": "duplicate", "retryable": False,
               "message": (f"A visit for {p['name']} was already saved today. Not saving another; "
                           "it is held for the supervisor to review. Tell the ASHA."),
               "existing_visit": {"id": dups[0]["id"], "vitals": dups[0].get("vitals"),
                                  "triage_level": dups[0].get("triage_level")}}
        await trail.record(ctx, "prepare_visit", args, "held_duplicate", state="held",
                           summary=f"Duplicate visit for {p['name']} today: held for human review",
                           human="Held for supervisor", flag=True)
        return res

    measured = {"bp_systolic": bp_systolic, "bp_diastolic": bp_diastolic, "hb": hb,
                "temperature_c": temperature_c, "weight_kg": weight_kg, "pulse_bpm": pulse_bpm}
    measured = {k: v for k, v in measured.items() if v is not None}
    effective = dict(measured)
    hb_note = "measured today" if hb is not None else None
    lv = p.get("last_vitals") or {}
    if hb is None and lv.get("hb") is not None and (not p.get("lmp") or lv.get("measured_on", "") >= p["lmp"]):
        effective["hb"] = lv["hb"]
        hb_note = f"last recorded {lv['hb']:g} on {lv.get('measured_on')}"

    tri = engine.evaluate(effective, symptoms or [], patient_flags(p))
    if tri.status == "needs_clarification":
        res = {"status": "needs_clarification", "retryable": True, "missing": tri.missing,
               "out_of_range": tri.out_of_range,
               "message": "Nothing saved. Ask the ASHA again for: " +
                          ", ".join(tri.missing + [f"{o['vital']} ({o['value']}: {o['reason']})" for o in tri.out_of_range])}
        await trail.record(ctx, "prepare_visit", args, "needs_clarification", state="asked_again",
                           summary="Asked again: " + ", ".join(tri.missing + [str(o["vital"]) for o in tri.out_of_range]),
                           heard=heard_corrections)
        return res

    pending_id = ctx.new_gate()
    vocab = engine.symptom_vocabulary()
    sym_labels = [vocab[s] for s in (symptoms or []) if s in vocab]

    # Fitbit wearable trend corroboration + protocol RAG (when wearable tickbox is on or synced this session).
    # Safety invariant: wearable trends NEVER downgrade or override the deterministic clinical triage level.
    wearable_bundle: dict[str, Any] | None = None
    if (p.get("wearable") or {}).get("daily_readings") and (
        ctx.wearable_enabled or patient_id in ctx.wearable_synced_patients
    ):
        w_analysis = W.analyze_wearable(p["wearable"])
        w_corr = W.corroborate(effective, symptoms or [], w_analysis)
        from . import knowledge
        w_rag = (
            await asyncio.to_thread(knowledge.search_protocol_passages, w_analysis["rag_queries"], 2, 3, False)  # local index: no extra latency
            if w_analysis.get("rag_queries")
            else []
        )
        wearable_bundle = {
            "device": w_analysis["device"],
            "api_schema": w_analysis["api_schema"],
            "window_days": w_analysis["window_days"],
            "window_start": w_analysis["window_start"],
            "window_end": w_analysis["window_end"],
            "visit_day_avg": w_analysis["visit_day_avg"],
            "trends": {
                k: {
                    "label": v["label"], "unit": v["unit"], "visit_day": v["visit_day"],
                    "baseline": v["baseline"], "delta": v["delta"],
                    "pct_change": v["pct_change"], "direction": v["direction"],
                }
                for k, v in w_analysis["trends"].items()
            },
            "anomalies": w_analysis["anomalies"],
            "summary": w_analysis["summary"],
            "corroboration": w_corr,
            "protocol_rag": w_rag,
        }

    checklist = build_symptom_checklist(
        p, symptoms=symptoms, denied=denied_symptoms,
        wearable_anomalies=(wearable_bundle["anomalies"] if wearable_bundle else None),
    )
    unchecked = [c for c in checklist if c["status"] == "unchecked"]

    pending: dict[str, Any] = {
        "id": pending_id, "kind": "visit", "session_id": ctx.session_id, "asha_id": ctx.asha_id,
        "patient_id": patient_id, "created_at": store.now(), "state": "pending",
        "visit": {"vitals_measured": measured, "vitals_effective": effective, "hb_note": hb_note,
                  "symptoms": symptoms or [], "denied_symptoms": denied_symptoms or [],
                  "unknown_symptoms": tri.unknown_symptoms,
                  "other_symptoms": other_symptoms, "heard_corrections": heard_corrections,
                  "triage": tri.to_dict(), "wearable": wearable_bundle,
                  "symptom_checklist": checklist},
    }
    res: dict[str, Any] = {
        "status": "pending_confirmation", "pending_id": pending_id, "patient": _brief(p),
        "triage_level": tri.level,
        "rules_fired": [{"id": f["id"], "level": f["level"], "why_hi": f["explain"]["hi"],
                         "why_mr": f["explain"]["mr"], "why_ta": f["explain"].get("ta", f["explain"]["en"]),
                         "why_en": f["explain"]["en"],
                         "source": f"{f['source']['page']} · {f['source']['title']}"} for f in tri.fired],
        "read_back": {"values": _fmt_vitals(measured), "hb_note": hb_note, "symptoms": sym_labels,
                      "denied_symptoms": denied_symptoms or [], "other_symptoms": other_symptoms},
        "symptom_checklist": checklist,
        "unchecked_symptoms": unchecked,
        "next": "Read back the final values and the triage level with the main reason, then ask the ASHA to confirm. Do not call commit_action until she says yes.",
    }
    if wearable_bundle:
        res["wearable_corroboration"] = {
            "status": wearable_bundle["corroboration"]["status"],
            "summary": wearable_bundle["summary"],
            "visit_day_avg": wearable_bundle["visit_day_avg"],
            "agreements": wearable_bundle["corroboration"]["agreements"],
            "discrepancies": wearable_bundle["corroboration"]["discrepancies"],
            "asha_followups_hi": wearable_bundle["corroboration"]["asha_followups_hi"],
            "asha_followups_mr": wearable_bundle["corroboration"]["asha_followups_mr"],
            "asha_followups_ta": wearable_bundle["corroboration"]["asha_followups_ta"],
            "asha_followups_en": wearable_bundle["corroboration"]["asha_followups_en"],
            "protocol_rag": wearable_bundle["protocol_rag"],
        }
        if wearable_bundle["corroboration"]["discrepancies"]:
            res["wearable_review_recommended"] = True
    if tri.level == "RED":
        fac = await asyncio.to_thread(_default_facility, p)
        doc = await asyncio.to_thread(store.get, "doctors", fac["doctor_id"])
        pending["referral"] = {"facility_id": fac["id"], "facility_name": fac["name"], "doctor_id": doc["id"],
                               "doctor_name": doc["name"], "doctor_short": doc["short"]}
        res["referral_bundled"] = {"facility": fac["name"], "facility_local": fac.get("name_local"),
                                   "approver": doc["short"],
                                   "note": "RED: a referral to this facility is part of this action and needs Medical Officer approval after saving. Offer it in the same read-back."}
        res["next"] = "Say it is RED with the main reason, read back the final values, offer the referral to the facility, and ask to confirm. Do not call commit_action until she says yes."
    await asyncio.to_thread(store.put, "pending", pending_id, pending)
    corr_tag = ""
    if wearable_bundle:
        st_ = wearable_bundle["corroboration"]["status"]
        corr_tag = " · Fitbit corroborated" if st_ == "corroborated" else (
            " · Fitbit extra check" if "discrepancy" in st_ or "extra" in st_ else " · Fitbit stable"
        )
    await trail.record(ctx, "prepare_visit", args, "pending_confirmation", state="pending", pending_id=pending_id,
                       summary=f"{p['name']}: {_fmt_vitals(measured)} → {tri.level}"
                               + (" + referral" if tri.level == "RED" else "") + corr_tag,
                       triage={"level": tri.level, "rules": res["rules_fired"]},
                       wearable=({**wearable_bundle, "patient_id": patient_id, "patient_name": p["name"]}
                                 if wearable_bundle else None),
                       heard=heard_corrections,
                       latency_ms=int((time.time() - t0) * 1000))
    return res


async def prepare_referral(patient_id: str, reason: str = "", tool_context: ToolContext = None) -> dict:
    """Prepare (not save) a referral to the nearest First Referral Unit for a patient, when the ASHA asks
    for one outside a RED visit. RED visits already bundle a referral; do not call this for them.
    Writes nothing; read it back and ask to confirm.

    Args:
      patient_id: from find_patient.
      reason: why the ASHA wants the referral, in plain words.
    """
    ctx = _ctx(tool_context)
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        return {"status": "not_found", "retryable": False, "message": "Unknown patient_id."}
    open_refs = [r for r in await asyncio.to_thread(store.where, "referrals", ("patient_id", "==", patient_id))
                 if r.get("status") == "pending_approval"]
    if open_refs:
        res = {"status": "duplicate", "retryable": False,
               "message": f"A referral for {p['name']} is already awaiting {open_refs[0]['doctor_short']}. Not creating another."}
        await trail.record(ctx, "prepare_referral", {"patient_id": patient_id, "reason": reason}, "held_duplicate",
                           state="held", summary=f"Referral already pending for {p['name']}: held", flag=True)
        return res
    fac = await asyncio.to_thread(_default_facility, p)
    doc = await asyncio.to_thread(store.get, "doctors", fac["doctor_id"])
    pending_id = ctx.new_gate()
    pending = {"id": pending_id, "kind": "referral", "session_id": ctx.session_id, "asha_id": ctx.asha_id,
               "patient_id": patient_id, "created_at": store.now(), "state": "pending",
               "referral": {"facility_id": fac["id"], "facility_name": fac["name"], "doctor_id": doc["id"],
                            "doctor_name": doc["name"], "doctor_short": doc["short"], "reason": reason}}
    await asyncio.to_thread(store.put, "pending", pending_id, pending)
    await trail.record(ctx, "prepare_referral", {"patient_id": patient_id, "reason": reason}, "pending_confirmation",
                       state="pending", pending_id=pending_id, summary=f"Referral {p['name']} → {fac['name']}")
    return {"status": "pending_confirmation", "pending_id": pending_id, "patient": _brief(p),
            "facility": fac["name"], "approver": doc["short"],
            "next": "Read back the referral and ask to confirm. Do not call commit_action until she says yes."}


async def commit_action(pending_id: str, tool_context: ToolContext = None) -> dict:
    """Save a prepared action AFTER the ASHA has heard the read-back and said yes (haan / ho / theek hai).
    The server refuses if she has not spoken since the read-back.

    Args:
      pending_id: from prepare_visit / prepare_referral / prepare_claim.
    """
    ctx = _ctx(tool_context)
    t0 = time.time()
    pend = await asyncio.to_thread(store.get, "pending", pending_id)
    if not pend or pend.get("session_id") != ctx.session_id:
        return {"status": "invalid_argument", "retryable": False, "message": "Unknown pending_id in this session."}
    if pend["state"] == "committed":  # idempotent
        return {"status": "already_committed", "retryable": False, "result": pend.get("result"),
                "message": "Already saved."}
    if pend["state"] != "pending":
        return {"status": "invalid_argument", "retryable": False, "message": f"Action is {pend['state']}."}
    ok, conf = ctx.gate_ok(pending_id)
    # Native audio: the model hears "haan" directly and may call commit_action before the side-channel
    # input transcription of that "haan" reaches us. Give the transcription up to 3 s to arrive.
    waited = 0.0
    while not ok and waited < 3.0 and ctx.gates.get(pending_id) and ctx.gates[pending_id].readback_started:
        await asyncio.sleep(0.15)
        waited += 0.15
        ok, conf = ctx.gate_ok(pending_id)
    if not ok:
        await trail.record(ctx, "commit_action", {"pending_id": pending_id}, "refused_unconfirmed",
                           state="refused", summary=f"Refused: {conf}")
        return {"status": "not_confirmed", "retryable": True,
                "message": f"Not saved: {conf}. Read back and wait for her yes."}
    result = await asyncio.to_thread(_execute, pend, ctx)
    await asyncio.to_thread(store.update, "pending", pending_id,
                            {"state": "committed", "result": result, "confirmation_text": conf})
    action_id = await trail.record(ctx, "commit_action", {"pending_id": pending_id}, "committed", state="committed",
                                   pending_id=pending_id, summary=result["summary"], confirmation=conf,
                                   undo=result["undo"], latency_ms=int((time.time() - t0) * 1000))
    ctx.committed_stack.append(action_id)
    if result.get("referral_id"):
        ctx.awaiting_referrals.add(result["referral_id"])
    if result.get("referral_id"):
        await trail.record(ctx, "referral", {"referral_id": result["referral_id"]}, "pending_approval",
                           state="awaiting_human", summary=f"Awaiting Medical Officer ({result['doctor_short']})",
                           human=f"Awaiting {result['doctor_short']}", referral_id=result["referral_id"])
    out = {k: v for k, v in result.items() if k != "undo"}
    out["status"] = "committed"
    return out


def _execute(pend: dict[str, Any], ctx: sessions.SessionCtx) -> dict[str, Any]:
    p = store.get("patients", pend["patient_id"]) or {}
    created: list[tuple[str, str]] = []
    patient_before = {k: p.get(k) for k in ("last_vitals", "risk_level", "last_visit_date", "next_visit_due")}
    summary = []
    res: dict[str, Any] = {}
    now = store.now()
    today = store.today_ist()
    visit_id = None
    if pend["kind"] == "visit":
        v = pend["visit"]
        visit_id = "v_" + pend["id"][3:]  # derived from pending_id: a retried commit cannot create a 2nd visit
        lang = ctx.language_hint
        store.put("visits", visit_id, {
            "id": visit_id, "patient_id": p["id"], "asha_id": pend["asha_id"], "date": today,
            "timestamp": now.isoformat(), "vitals": v["vitals_measured"], "vitals_effective": v["vitals_effective"],
            "hb_note": v["hb_note"], "symptoms": v["symptoms"],
            "denied_symptoms": v.get("denied_symptoms") or [], "other_symptoms": v["other_symptoms"],
            "triage_level": v["triage"]["level"], "rules_fired": [r["id"] for r in v["triage"]["rules_fired"]],
            "rules_detail": v["triage"]["rules_fired"], "heard_corrections": v["heard_corrections"],
            "wearable": v.get("wearable"),
            "transcript_excerpt": trail.recent_transcript(ctx), "language": lang,
            "session_id": ctx.session_id, "pending_id": pend["id"], "source": "voice"})
        created.append(("visits", visit_id))
        lv = dict(p.get("last_vitals") or {})
        lv.update(v["vitals_measured"])
        lv["measured_on"] = today
        store.update("patients", p["id"], {
            "last_vitals": lv, "risk_level": v["triage"]["level"], "last_visit_date": today,
            "next_visit_due": (dt.date.fromisoformat(today) + dt.timedelta(days=7 if v["triage"]["level"] != "GREEN" else 30)).isoformat()})
        res.update(visit_id=visit_id, triage_level=v["triage"]["level"])
        summary.append(f"Visit saved: {p['name']} {_fmt_vitals(v['vitals_measured'])}, {v['triage']['level']}")
    if pend["kind"] == "claim":
        from .schemes import execute_claim
        c = execute_claim(pend)
        created += c["created"]
        res["claim_id"] = c["claim_id"]
        summary.append(c["summary"])
    if pend.get("referral"):
        r = pend["referral"]
        ref_id = "rf_" + pend["id"][3:]
        tri = (pend.get("visit") or {}).get("triage") or {}
        store.put("referrals", ref_id, {
            "id": ref_id, "patient_id": p["id"], "patient_name": p["name"], "village": p["village"],
            "visit_id": visit_id, "asha_id": pend["asha_id"], "facility_id": r["facility_id"],
            "facility_name": r["facility_name"], "doctor_id": r["doctor_id"], "doctor_name": r["doctor_name"],
            "doctor_short": r["doctor_short"], "status": "pending_approval", "created_at": now.isoformat(),
            "reason": r.get("reason") or ", ".join(f["id"] for f in tri.get("rules_fired", [])),
            "triage_level": tri.get("level"), "rules_fired": tri.get("rules_fired", []),
            "vitals": (pend.get("visit") or {}).get("vitals_effective"),
            "symptoms": (pend.get("visit") or {}).get("symptoms"),
            "denied_symptoms": (pend.get("visit") or {}).get("denied_symptoms") or [],
            "wearable_evidence": (pend.get("visit") or {}).get("wearable"),
            "transcript_excerpt": trail.recent_transcript(ctx),
            "session_id": ctx.session_id, "decided_by": None, "decided_at": None, "note": None})
        created.append(("referrals", ref_id))
        res.update(referral_id=ref_id, referral_status="pending_approval", doctor_short=r["doctor_short"],
                   facility=r["facility_name"])
        summary.append(f"Referral to {r['facility_name']} awaiting {r['doctor_short']}")
    res["summary"] = "; ".join(summary)
    res["undo"] = {"created": created, "patient_id": p.get("id") if pend["kind"] == "visit" else None,
                   "patient_before": patient_before}
    return res


async def undo_last_action(tool_context: ToolContext = None) -> dict:
    """Undo the most recent action saved in this conversation (e.g. "woh galat tha, hata do" / "te chuklay, kadhun taka").
    Deletes the saved visit/referral/claim and restores the patient's previous record."""
    ctx = _ctx(tool_context)
    if not ctx.committed_stack:
        await trail.record(ctx, "undo_last_action", {}, "nothing_to_undo", state="noop", summary="Nothing to undo")
        return {"status": "no_results", "retryable": False, "message": "Nothing has been saved in this conversation."}
    action_id = ctx.committed_stack.pop()
    act = await asyncio.to_thread(store.get, "actions", action_id)
    undo = (act or {}).get("undo") or {}

    def _do() -> list[str]:
        removed = []
        for coll, doc_id in undo.get("created", []):
            data = store.get(coll, doc_id)
            if data:
                store.delete(coll, doc_id, data)
                removed.append(f"{coll}/{doc_id}")
        if undo.get("patient_id"):
            store.update("patients", undo["patient_id"], undo.get("patient_before") or {})
        store.update("actions", action_id, {"state": "undone", "undone_at": store.now()})
        return removed

    removed = await asyncio.to_thread(_do)
    await trail.record(ctx, "undo_last_action", {"action_id": action_id}, "undone", state="undone",
                       summary=f"Undone: {(act or {}).get('summary', action_id)}", undoes=action_id)
    return {"status": "undone", "undone": (act or {}).get("summary"), "removed": removed}


FIELD_TOOLS = [find_patient, get_patient_summary, prepare_visit, prepare_referral, commit_action, undo_last_action]
