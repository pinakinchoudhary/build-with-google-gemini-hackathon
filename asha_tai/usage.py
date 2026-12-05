"""Application-level spend cap and session limits, shared across Cloud Run instances via Firestore.

Measured on 2026-12-05 against gemini-3.8-live: the Live API sends ONE usage_metadata frame per
model turn, covering that turn only (prompt_token_count already includes the re-processed context),
so summing frames gives billed tokens. thoughts_token_count appears even though 3.8 Live has no
thinking config; we bill it at the text-output rate to stay conservative.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from google.cloud import firestore

from . import config, store

META = ("meta", "spend")
LIMITS = ("meta", config.LIMITS_DOC)


def cost_of(usage: Any) -> tuple[dict[str, int], float]:
    """usage: genai UsageMetadata (live or ADK-remapped). Returns token buckets and USD."""
    def details(name_live: str, name_adk: str):
        return getattr(usage, name_live, None) or getattr(usage, name_adk, None) or []

    buckets = {"audio_in": 0, "text_in": 0, "audio_out": 0, "text_out": 0}
    for d in details("prompt_tokens_details", "prompt_tokens_details"):
        key = "audio_in" if str(getattr(d.modality, "value", d.modality)).upper() == "AUDIO" else "text_in"
        buckets[key] += d.token_count or 0
    for d in details("response_tokens_details", "candidates_tokens_details"):
        key = "audio_out" if str(getattr(d.modality, "value", d.modality)).upper() == "AUDIO" else "text_out"
        buckets[key] += d.token_count or 0
    # If details are missing, fall back to totals billed at the higher (audio) rates.
    if not any(buckets.values()):
        buckets["audio_in"] = getattr(usage, "prompt_token_count", 0) or 0
        buckets["audio_out"] = (getattr(usage, "response_token_count", None)
                                or getattr(usage, "candidates_token_count", 0) or 0)
    buckets["text_out"] += getattr(usage, "thoughts_token_count", 0) or 0
    usd = sum(buckets[k] * config.RATES[k] / 1e6 for k in buckets)
    return buckets, usd


def record(session_id: str, buckets: dict[str, int], usd: float, kind: str = "live") -> None:
    db = store.db()
    inc = {f"tokens.{k}": firestore.Increment(v) for k, v in buckets.items()}
    db.collection("usage").document(session_id).set(
        {"session_id": session_id, "kind": kind, "updated_at": store.now(), "usd": firestore.Increment(usd),
         "turns": firestore.Increment(1), **{f"tokens_{k}": firestore.Increment(v) for k, v in buckets.items()}},
        merge=True)
    db.collection(*META[:1]).document(META[1]).set(
        {"total_usd": firestore.Increment(usd), "updated_at": store.now(), **inc}, merge=True)


def total_spend() -> float:
    snap = store.db().collection(META[0]).document(META[1]).get()
    return float((snap.to_dict() or {}).get("total_usd", 0.0)) if snap.exists else 0.0


def _today() -> str:
    return store.today_ist()


@firestore.transactional
def _try_start(tx: firestore.Transaction, ref, session_id: str) -> tuple[bool, str]:
    snap = ref.get(transaction=tx)
    d = snap.to_dict() or {}
    now = dt.datetime.now(dt.timezone.utc)
    active = {k: v for k, v in (d.get("active") or {}).items()
              if (now - v).total_seconds() < config.MAX_SESSION_SECONDS + 60}  # drop stale entries
    day = _today()
    count = d.get("count", 0) if d.get("day") == day else 0
    if len(active) >= config.MAX_CONCURRENT_SESSIONS:
        return False, "busy"
    if count >= config.MAX_SESSIONS_PER_DAY:
        return False, "daily_limit"
    active[session_id] = now
    tx.set(ref, {"active": active, "day": day, "count": count + 1})
    return True, "ok"


def try_start_session(session_id: str) -> tuple[bool, str]:
    if total_spend() >= config.SPEND_CAP_USD:
        return False, "budget"
    ref = store.db().collection(LIMITS[0]).document(LIMITS[1])
    return _try_start(store.db().transaction(), ref, session_id)


def end_session(session_id: str) -> None:
    ref = store.db().collection(LIMITS[0]).document(LIMITS[1])
    try:
        ref.update({f"active.{session_id}": firestore.DELETE_FIELD})
    except Exception:
        pass


def status() -> dict[str, Any]:
    snap = store.db().collection(LIMITS[0]).document(LIMITS[1]).get()
    d = snap.to_dict() or {}
    spend = total_spend()
    return {"spend_usd": round(spend, 4), "cap_usd": config.SPEND_CAP_USD, "budget_reached": spend >= config.SPEND_CAP_USD,
            "sessions_today": d.get("count", 0) if d.get("day") == _today() else 0,
            "max_per_day": config.MAX_SESSIONS_PER_DAY, "active": len(d.get("active") or {})}
