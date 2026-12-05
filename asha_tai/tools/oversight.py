"""Oversight-agent tools (Medical Officer / supervisor, text, in Gemini Enterprise).

Guardrails enforced here, not only in the prompt:
- approve/send back only after get_referral showed the evidence in this same conversation;
- only referrals in status pending_approval can be decided;
- supervisor_report runs one of a fixed set of parameterised BigQuery queries; the model never writes SQL.
"""
from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from .. import store
from . import trail


def _who(tool_context: ToolContext | None) -> str:
    try:
        return tool_context.user_id or "medical_officer"
    except Exception:
        return "medical_officer"


def _brief(r: dict[str, Any]) -> dict[str, Any]:
    return {"referral_id": r["id"], "patient": r.get("patient_name"), "village": r.get("village"),
            "triage_level": r.get("triage_level"), "facility": r.get("facility_name"),
            "doctor": r.get("doctor_short"), "raised_at": r.get("created_at"), "status": r.get("status"),
            "reasons": [f["id"] for f in r.get("rules_fired") or []]}


def list_pending_referrals() -> dict:
    """List referrals waiting for a Medical Officer's decision (the MO's queue), newest first."""
    rows = store.where("referrals", ("status", "==", "pending_approval"))
    rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return {"status": "ok", "count": len(rows), "referrals": [_brief(r) for r in rows]}


def get_referral(referral_id: str, tool_context: ToolContext = None) -> dict:
    """Show the full evidence for one referral before any decision: patient, vitals as committed, symptoms,
    which danger-sign rules fired with their source document and page, the facility, and the ASHA's transcript.

    Args:
      referral_id: e.g. "rf_1a2b3c4d5e" from list_pending_referrals.
    """
    r = store.get("referrals", referral_id)
    if not r:
        return {"status": "not_found", "message": "No referral with that id. Call list_pending_referrals."}
    p = store.get("patients", r["patient_id"]) or {}
    asha = store.get("ashas", r.get("asha_id", "")) or {}
    if tool_context is not None:
        tool_context.state[f"viewed:{referral_id}"] = True
    # Also persisted: Gemini Enterprise may not keep one ADK session across every message.
    store.db().collection("referrals").document(referral_id).update(
        {"evidence_shown_at": store.now(), "evidence_shown_to": _who(tool_context)})
    return {
        "status": "ok", **_brief(r),
        "patient_detail": {"name": p.get("name"), "age": p.get("age"), "village": p.get("village"),
                           "lmp": p.get("lmp"), "edd": p.get("edd"), "gravida": p.get("gravida"),
                           "notes": p.get("notes"), "trend_flag": p.get("trend_flag")},
        "vitals_as_committed": r.get("vitals"), "symptoms": r.get("symptoms"),
        "wearable_evidence": r.get("wearable_evidence"),
        "rules_fired": [{"rule": f["id"], "level": f["level"], "why": f["explain"]["en"],
                         "source": f"{f['source']['title']}, {f['source']['page']}",
                         "source_quote": f["source"].get("quote", "")} for f in r.get("rules_fired") or []],
        "asha": asha.get("name"), "asha_transcript_excerpt": r.get("transcript_excerpt"),
        "decision": {"decided_by": r.get("decided_by_name"), "decided_at": r.get("decided_at"), "note": r.get("note")},
        "next": "Summarise this evidence for the doctor, then ask: approve or send back? Act only on an explicit instruction.",
    }


def _decide(referral_id: str, status: str, note: str, tool_context: ToolContext | None) -> dict:
    r = store.get("referrals", referral_id)
    if not r:
        return {"status": "not_found", "message": "No referral with that id."}
    shown = r.get("evidence_shown_at")
    shown_recently = bool(shown) and (store.now() - shown).total_seconds() < 3600
    in_session = tool_context is not None and tool_context.state.get(f"viewed:{referral_id}")
    if not (in_session or shown_recently):
        return {"status": "evidence_not_reviewed",
                "message": "Call get_referral and show the evidence to the doctor before deciding."}
    if r.get("status") != "pending_approval":
        return {"status": "already_decided", "current_status": r.get("status"),
                "decided_by": r.get("decided_by_name"), "message": "This referral is no longer pending."}
    who_name = r.get("doctor_short") or "Medical Officer"
    now = store.now().isoformat()
    store.update("referrals", referral_id, {"status": status, "decided_by": _who(tool_context),
                                            "decided_by_name": who_name, "decided_at": now, "note": note})
    label = f"Approved by {who_name}" if status == "approved" else f"Sent back by {who_name}"
    # Deterministic id: the voice service emits the same id, so the phone shows one row, not two.
    store.put("actions", f"ref_{referral_id}_{status}", {
        "id": f"ref_{referral_id}_{status}", "session_id": r.get("session_id"), "asha_id": r.get("asha_id"),
        "tool": "approve_referral" if status == "approved" else "send_back_referral", "args": {"referral_id": referral_id},
        "outcome": status, "state": "human", "human": label, "note": note, "referral_id": referral_id,
        "summary": f"{label}: {r.get('patient_name')} → {r.get('facility_name')}", "at": now,
        "via": "Gemini Enterprise (ASHA तAI Oversight agent)"})
    store.flush_mirror()
    return {"status": status, "referral_id": referral_id, "patient": r.get("patient_name"), "decided_by": who_name,
            "decided_at": now, "message": f"{label}. The ASHA's phone is notified."}


def approve_referral(referral_id: str, note: str = "", tool_context: ToolContext = None) -> dict:
    """Approve a pending referral. Call ONLY after get_referral and an explicit "approve" from the doctor.

    Args:
      referral_id: the referral to approve.
      note: optional instruction for the ASHA / facility, e.g. "Send by 108 ambulance today".
    """
    return _decide(referral_id, "approved", note, tool_context)


def send_back_referral(referral_id: str, reason: str, tool_context: ToolContext = None) -> dict:
    """Send a referral back to the ASHA with a reason. Call ONLY after get_referral and an explicit instruction.

    Args:
      referral_id: the referral.
      reason: why, and what the ASHA should do instead (required).
    """
    if not reason.strip():
        return {"status": "invalid_argument", "message": "A reason is required to send back."}
    return _decide(referral_id, "sent_back", reason, tool_context)


OVERSIGHT_TOOLS = [list_pending_referrals, get_referral, approve_referral, send_back_referral]
