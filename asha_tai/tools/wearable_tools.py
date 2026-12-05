"""Fitbit / Google Health API v4 wearable sync tool for the voice field agent & HTTP API."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from google.adk.tools import ToolContext

from .. import store
from .. import wearable as W
from . import knowledge, trail
from .field import _brief, _ctx


def build_wearable_report(
    p: dict[str, Any],
    *,
    include_protocol_rag: bool = True,
    allow_embeddings: bool = True,
    corroborate_vitals: dict[str, Any] | None = None,
    corroborate_symptoms: list[str] | None = None,
) -> dict[str, Any]:
    """Pure-ish helper (no Firestore writes): analyze a patient's wearable + optional RAG + corroboration."""
    wdoc = p.get("wearable")
    if not wdoc or not wdoc.get("daily_readings"):
        return {
            "status": "no_wearable",
            "patient": _brief(p),
            "has_wearable": False,
            "message": f"{p['name']} does not have a Fitbit wearable linked.",
        }
    analysis = W.analyze_wearable(wdoc)
    rag_passages: list[dict[str, Any]] = []
    if include_protocol_rag and analysis.get("rag_queries"):
        rag_passages = knowledge.search_protocol_passages(
            analysis["rag_queries"], k_per_query=2, max_passages=3, allow_embeddings=allow_embeddings
        )
    out: dict[str, Any] = {
        "status": "ok",
        "patient": _brief(p),
        "has_wearable": True,
        "device": analysis["device"],
        "api_schema": analysis["api_schema"],
        "window_days": analysis["window_days"],
        "window_start": analysis["window_start"],
        "window_end": analysis["window_end"],
        "visit_day_avg": analysis["visit_day_avg"],
        "trends": analysis["trends"],
        "anomalies": analysis["anomalies"],
        "high_anomaly_count": analysis["high_anomaly_count"],
        "summary": analysis["summary"],
        "protocol_rag": rag_passages,
    }
    if corroborate_vitals is not None or corroborate_symptoms is not None:
        out["corroboration"] = W.corroborate(
            corroborate_vitals or {}, corroborate_symptoms or [], analysis
        )
    return out


async def sync_wearable_data(
    patient_id: str,
    include_protocol_rag: bool = True,
    tool_context: ToolContext = None,
) -> dict:
    """Sync and analyze the patient's Fitbit / Google Health API v4 wearable data (last 7 days + visit-day avg).

    Call this when the patient has a Fitbit wearable (or the ASHA ticked the Fitbit checkbox or asks
    about the patient's Fitbit / watch / band). Returns visit-day average vitals, 7-day trends
    (resting HR, SpO2, skin temperature variation, breathing rate, HRV, sleep, steps), any multi-day
    anomalies with specific questions for the ASHA to verify, and relevant NHM/MoHFW protocol RAG
    passages. Always remember: Fitbit does NOT measure BP or Hb — the ASHA still takes those today.

    Args:
      patient_id: from find_patient.
      include_protocol_rag: if True and anomalies are found, look up relevant MoHFW/NHM guidelines.
    """
    ctx = _ctx(tool_context)
    t0 = time.time()
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        return {"status": "not_found", "retryable": False, "message": "Unknown patient_id."}

    report = await asyncio.to_thread(
        build_wearable_report,
        p,
        include_protocol_rag=include_protocol_rag,
        allow_embeddings=False,  # local protocol index keeps the voice turn fast
    )
    if report["status"] == "no_wearable":
        await trail.record(
            ctx,
            "sync_wearable_data",
            {"patient_id": patient_id},
            "no_wearable",
            summary=f"{p['name']}: no Fitbit linked",
            latency_ms=int((time.time() - t0) * 1000),
        )
        return report

    ctx.wearable_synced_patients.add(patient_id)
    n_anom = len(report["anomalies"])
    ui_wearable = {
        "patient_id": patient_id,
        "patient_name": p["name"],
        "device": report["device"],
        "window_days": report["window_days"],
        "window_start": report["window_start"],
        "window_end": report["window_end"],
        "visit_day_avg": report["visit_day_avg"],
        "trends": {
            k: {
                "label": v["label"],
                "unit": v["unit"],
                "visit_day": v["visit_day"],
                "baseline": v["baseline"],
                "delta": v["delta"],
                "pct_change": v["pct_change"],
                "direction": v["direction"],
            }
            for k, v in report["trends"].items()
        },
        "anomalies": report["anomalies"],
        "protocol_rag": report["protocol_rag"],
        "summary": report["summary"],
    }
    await trail.record(
        ctx,
        "sync_wearable_data",
        {"patient_id": patient_id},
        "anomalies_detected" if n_anom else "stable",
        state="pending" if n_anom else "info",
        summary=f"Fitbit ({report['window_days']}d): {report['summary']}",
        wearable=ui_wearable,
        latency_ms=int((time.time() - t0) * 1000),
    )
    return {
        **report,
        "next": (
            "Do not ask about these trends yet. Collect today's BP and call prepare_visit first. "
            "Mention the Fitbit trend in one short phrase in the read-back; ask about a suggested check only if the level is not RED."
        ),
    }


WEARABLE_TOOLS = [sync_wearable_data]
