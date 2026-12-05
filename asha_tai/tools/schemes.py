"""P1: scheme eligibility (PMMVY, JSY, JSSK) and claim drafts. Deterministic; amounts from rules/schemes.yaml.

Eligibility combines the scheme rules with the patient's record in the mock HMIS (the "Match" step):
gravida (first child?), state (JSY LPS/HPS amount), scheme_status (already received / not eligible) and
documents on file (MCP card, bank account linked).
"""
from __future__ import annotations

import asyncio
import functools
import pathlib
import time
from typing import Any

import yaml
from google.adk.tools import ToolContext

from .. import store
from . import trail
from .field import _brief, _ctx

SCHEMES_PATH = pathlib.Path(__file__).resolve().parents[1] / "rules" / "schemes.yaml"


@functools.lru_cache(maxsize=1)
def scheme_rules() -> dict[str, Any]:
    return yaml.safe_load(SCHEMES_PATH.read_text(encoding="utf-8"))


def _src(s: dict) -> str:
    R = scheme_rules()
    return f"{R['sources'][s['source']['doc']]['title']}, {s['source']['page']}"


def evaluate(p: dict[str, Any]) -> dict[str, Any]:
    """Pure function: eligibility for one patient record."""
    R = scheme_rules()
    out: dict[str, Any] = {}
    status = p.get("scheme_status") or {}
    docs_missing = []
    if not p.get("mcp_card_no"):
        docs_missing.append("MCP card")
    if not p.get("bank_account_linked"):
        docs_missing.append("Aadhaar-linked bank account")
    pregnant = p.get("category") == "anc"

    s = R["schemes"]["PMMVY"]
    g = p.get("gravida") or 1
    if status.get("PMMVY") == "received":
        out["PMMVY"] = {"eligible": False, "reason": "already received", "amount_inr": 0}
    elif not pregnant:
        out["PMMVY"] = {"eligible": False, "reason": "not currently pregnant in register", "amount_inr": 0}
    elif g == 1:
        out["PMMVY"] = {"eligible": True, "amount_inr": s["first_child_inr"], "instalments": s["instalments"]}
    elif g == 2:
        out["PMMVY"] = {"eligible": "conditional", "amount_inr": s["second_child_girl_inr"],
                        "reason": "second child: ₹6,000 only if the baby is a girl, paid after birth; register during pregnancy"}
    else:
        out["PMMVY"] = {"eligible": False, "reason": "third or later child is not covered", "amount_inr": 0}
    out["PMMVY"]["source"] = _src(s)

    s = R["schemes"]["JSY"]
    cat = "LPS" if p.get("state") in R["jsy_lps_states"] else "HPS"
    if status.get("JSY") == "received":
        out["JSY"] = {"eligible": False, "reason": "already received", "amount_inr": 0}
    elif not pregnant:
        out["JSY"] = {"eligible": False, "reason": "not currently pregnant in register", "amount_inr": 0}
    elif status.get("JSY", "eligible") != "eligible":
        out["JSY"] = {"eligible": False, "reason": f"register says {status.get('JSY')}", "amount_inr": 0}
    else:
        out["JSY"] = {"eligible": True, "amount_inr": s["rural_mother_inr"][cat],
                      "condition": s["condition"], "state_category": cat}
    out["JSY"]["source"] = _src(s)

    s = R["schemes"]["JSSK"]
    out["JSSK"] = {"eligible": pregnant, "amount_inr": 0, "entitlements": s["entitlements"], "source": _src(s)}
    total = sum(v["amount_inr"] for v in out.values() if v.get("eligible") is True)
    return {"schemes": out, "total_cash_inr": total, "documents_missing": docs_missing}


async def check_scheme_eligibility(patient_id: str, tool_context: ToolContext = None) -> dict:
    """Which maternity schemes (PMMVY, JSY, JSSK) this woman is eligible for, how much money, and missing documents.
    Use when the ASHA asks about money / paise / scheme / yojana. Say the total and name each scheme.

    Args:
      patient_id: from find_patient.
    """
    ctx = _ctx(tool_context)
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        return {"status": "not_found", "retryable": False, "message": "Unknown patient_id."}
    res = evaluate(p)
    parts = [f"{k} ₹{v['amount_inr']:,}" for k, v in res["schemes"].items() if v.get("eligible") is True and v["amount_inr"]]
    await trail.record(ctx, "check_scheme_eligibility", {"patient_id": patient_id}, "ok",
                       summary=f"{p['name']}: " + (" + ".join(parts) + f" = ₹{res['total_cash_inr']:,}" if parts else "no cash scheme due")
                       + "; JSSK free delivery", sources=[v["source"] for v in res["schemes"].values()])
    return {"status": "ok", "patient": _brief(p), **res}


async def prepare_claim(patient_id: str, scheme: str, tool_context: ToolContext = None) -> dict:
    """Prepare (not submit) a claim draft for PMMVY or JSY. Writes nothing; read back the amount and missing
    documents and ask to confirm. Ineligible requests are held and flagged for the supervisor.

    Args:
      patient_id: from find_patient.
      scheme: "PMMVY" or "JSY".
    """
    ctx = _ctx(tool_context)
    scheme = scheme.upper().strip()
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        return {"status": "not_found", "retryable": False, "message": "Unknown patient_id."}
    if scheme not in ("PMMVY", "JSY"):
        return {"status": "invalid_argument", "valid_options": ["PMMVY", "JSY"], "retryable": True,
                "message": "Claims can be drafted for PMMVY or JSY. JSSK has no cash claim."}
    res = evaluate(p)
    s = res["schemes"][scheme]
    existing = [c for c in await asyncio.to_thread(store.where, "claims", ("patient_id", "==", patient_id))
                if c.get("scheme") == scheme and c.get("status") in ("draft_submitted", "paid")]
    if existing or s.get("eligible") is not True:
        reason = "a claim already exists" if existing else s.get("reason", "not eligible")
        await trail.record(ctx, "prepare_claim", {"patient_id": patient_id, "scheme": scheme}, "held_out_of_policy",
                           state="held", summary=f"{scheme} claim for {p['name']} held: {reason}",
                           human="Held for supervisor", flag=True)
        return {"status": "held_for_review", "retryable": False, "reason": reason,
                "message": f"Not drafted: {reason}. Flagged for the supervisor. Tell the ASHA."}
    pending_id = ctx.new_gate()
    pend = {"id": pending_id, "kind": "claim", "session_id": ctx.session_id, "asha_id": ctx.asha_id,
            "patient_id": patient_id, "created_at": store.now(), "state": "pending",
            "claim": {"scheme": scheme, "amount_inr": s["amount_inr"], "documents_missing": res["documents_missing"],
                      "source": s["source"]}}
    await asyncio.to_thread(store.put, "pending", pending_id, pend)
    await trail.record(ctx, "prepare_claim", {"patient_id": patient_id, "scheme": scheme}, "pending_confirmation",
                       state="pending", pending_id=pending_id,
                       summary=f"{scheme} claim draft ₹{s['amount_inr']:,} for {p['name']}"
                               + (f"; missing: {', '.join(res['documents_missing'])}" if res["documents_missing"] else ""))
    return {"status": "pending_confirmation", "pending_id": pending_id, "scheme": scheme, "amount_inr": s["amount_inr"],
            "documents_missing": res["documents_missing"],
            "next": "Read back scheme, amount and any missing documents; ask to confirm; then commit_action."}


def execute_claim(pend: dict[str, Any]) -> dict[str, Any]:
    c = pend["claim"]
    cid = "cl_" + pend["id"][3:]
    store.put("claims", cid, {"id": cid, "patient_id": pend["patient_id"], "scheme": c["scheme"],
                              "amount_inr": c["amount_inr"], "status": "draft_submitted",
                              "missing_documents": c["documents_missing"], "created_at": store.now().isoformat(),
                              "asha_id": pend["asha_id"], "session_id": pend["session_id"], "source": c["source"]})
    return {"claim_id": cid, "created": [("claims", cid)],
            "summary": f"{c['scheme']} claim draft ₹{c['amount_inr']:,} saved"
                       + (f" (missing: {', '.join(c['documents_missing'])})" if c["documents_missing"] else "")}


SCHEME_TOOLS = [check_scheme_eligibility, prepare_claim]
