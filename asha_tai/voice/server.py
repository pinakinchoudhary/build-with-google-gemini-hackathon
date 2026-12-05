"""Voice service: phone web app <-> FastAPI WebSocket <-> ADK run_live <-> gemini-3.8-live.

WebSocket protocol (/ws):
  client -> server: first a JSON text frame {"type":"start","code":...,"asha_id":...};
                    then binary frames of 16 kHz mono PCM16 (~100 ms each);
                    JSON {"type":"text","text":...} for typed input; {"type":"stop"}.
  server -> client: binary frames of 24 kHz mono PCM16 audio;
                    JSON events: ready, transcript, interrupted, turn_complete, action, usage, error, closed.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import pathlib
import time
import uuid

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from google.adk.agents.live_request_queue import LiveRequestQueue  # noqa: E402
from google.adk.agents.run_config import RunConfig  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402

from .. import config, store, usage  # noqa: E402
from .. import session as sessions  # noqa: E402
from .. import wearable as W  # noqa: E402
from ..field.agent import build_agent  # noqa: E402
from ..tools import trail  # noqa: E402
from ..tools.extra import EXTRA_TOOLS  # noqa: E402
from ..tools.wearable_tools import build_wearable_report  # noqa: E402

log = logging.getLogger("asha_tai.voice")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))

APP_NAME = "asha_tai"
STATIC = pathlib.Path(__file__).with_name("static")
app = FastAPI(title="ASHA तAI voice service")
session_service = InMemorySessionService()
_runners: dict[str, Runner] = {}
_queues: dict[str, LiveRequestQueue] = {}


def _check_code(code: str | None) -> bool:
    return bool(config.ACCESS_CODE) and hmac.compare_digest((code or "").strip(), config.ACCESS_CODE)


def _asha(asha_id: str) -> dict:
    a = store.get("ashas", asha_id)
    if not a:
        raise HTTPException(400, "unknown ASHA")
    return a


SUPPORTED_LANGUAGES = ("en-IN", "hi-IN", "ta-IN", "mr-IN")


def _norm_lang(lang: str | None, fallback: str = "hi-IN") -> str:
    return lang if lang in SUPPORTED_LANGUAGES else fallback


def _runner_for(asha: dict, language: str | None = None) -> Runner:
    lang = _norm_lang(language, asha.get("language") or "hi-IN")
    key = f"{asha['id']}:{lang}"
    if key not in _runners:
        _runners[key] = Runner(app_name=APP_NAME, agent=build_agent(asha, EXTRA_TOOLS, language=lang),
                               session_service=session_service)
    return _runners[key]


def _vocabulary(asha: dict) -> list[str]:
    pts = store.where("patients", ("asha_id", "==", asha["id"]))
    words = {p["name"] for p in pts} | set(asha["villages"]) | {"Hb", "BP", "JSY", "PMMVY", "JSSK", "ASHA", "IFA", "Fitbit", "SpO2"}
    words |= {d["short"] for d in store.all_docs("doctors")}
    return sorted(words)[:100]


def _run_config(asha: dict, language: str | None = None) -> RunConfig:
    lang = _norm_lang(language, asha.get("language") or "hi-IN")
    lang_codes = [lang] + [c for c in SUPPORTED_LANGUAGES if c != lang]
    return RunConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=config.VOICE_NAME))),
        input_audio_transcription=types.AudioTranscriptionConfig(
            language_codes=lang_codes, custom_vocabulary=_vocabulary(asha)),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                # LOW start sensitivity: fewer false starts from TV / utensils / background chatter.
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=200,
                # Long enough for "145/100... nahi nahi, 155/100" without cutting her off.
                silence_duration_ms=900,
            )),
        context_window_compression=types.ContextWindowCompressionConfig(
            trigger_tokens=24000, sliding_window=types.SlidingWindow(target_tokens=12000)),
        session_resumption=types.SessionResumptionConfig(),
    )


# ------------------------------------------------------------------ HTTP endpoints
@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/health")
async def healthz():
    return {"ok": True}


@app.post("/api/check")
async def check(req: Request):
    body = await req.json()
    if not _check_code(body.get("code")):
        raise HTTPException(401, "wrong access code")
    st = await asyncio.to_thread(usage.status)
    ashas = await asyncio.to_thread(store.all_docs, "ashas")
    return {"ok": True, "status": st, "ashas": ashas, "disclaimer": config.DISCLAIMER}


@app.get("/api/status")
async def status():
    return await asyncio.to_thread(usage.status)


@app.post("/api/reset")
async def reset(req: Request):
    body = await req.json()
    if not _check_code(body.get("code")):
        raise HTTPException(401, "wrong access code")
    from ..seed import reset as do_reset
    counts = await asyncio.to_thread(do_reset, True)
    return {"ok": True, "counts": counts}


@app.get("/api/actions")
async def recent_actions(req: Request, asha_id: str):
    if not _check_code(req.headers.get("x-access-code")):
        raise HTTPException(401, "wrong access code")
    rows = await asyncio.to_thread(store.where, "actions", ("asha_id", "==", asha_id))
    rows.sort(key=lambda r: r.get("at", ""))
    return {"actions": [{k: v for k, v in r.items() if k != "undo"} for r in rows[-40:]]}


@app.get("/api/patients")
async def list_patients(req: Request, asha_id: str):
    if not _check_code(req.headers.get("x-access-code")):
        raise HTTPException(401, "wrong access code")
    rows = await asyncio.to_thread(store.where, "patients", ("asha_id", "==", asha_id))
    rows.sort(key=lambda p: (0 if p.get("has_wearable") else 1, p.get("name", "")))
    return {"patients": [{
        "id": p["id"], "name": p["name"], "name_local": p.get("name_local"), "village": p.get("village"),
        "risk_level": p.get("risk_level"), "has_wearable": bool(p.get("has_wearable")),
        "wearable_device": p.get("wearable_device"),
    } for p in rows]}


@app.get("/api/wearable/{patient_id}")
async def get_wearable(req: Request, patient_id: str, embed: int = 0):
    if not _check_code(req.headers.get("x-access-code")):
        raise HTTPException(401, "wrong access code")
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        raise HTTPException(404, "unknown patient")
    # Default to local protocol index (zero API cost) when browsing in UI; ?embed=1 uses Gemini embeddings.
    return await asyncio.to_thread(
        build_wearable_report, p, include_protocol_rag=True, allow_embeddings=bool(embed)
    )


@app.post("/api/wearable/ingest")
async def ingest_wearable(req: Request):
    """Ingest a Fitbit / Google Health API v4 payload for a patient, store in Firestore, and analyze trends."""
    if not _check_code(req.headers.get("x-access-code")):
        raise HTTPException(401, "wrong access code")
    body = await req.json()
    patient_id = str(body.get("patient_id") or "").strip()
    if not patient_id:
        raise HTTPException(400, "patient_id is required")
    p = await asyncio.to_thread(store.get, "patients", patient_id)
    if not p:
        raise HTTPException(404, "unknown patient")
    try:
        normalized = W.normalize_payload(body)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    analysis = W.analyze_wearable(normalized)
    trend_flag = analysis["summary"] if analysis.get("anomalies") else None
    updated = await asyncio.to_thread(
        store.update,
        "patients",
        patient_id,
        {
            "has_wearable": True,
            "wearable_device": normalized["device"],
            "wearable": normalized,
            "trend_flag": trend_flag,
        },
    )
    return await asyncio.to_thread(
        build_wearable_report,
        updated,
        include_protocol_rag=True,
        allow_embeddings=bool(body.get("use_embeddings")),
        corroborate_vitals=body.get("asha_vitals"),
        corroborate_symptoms=body.get("asha_symptoms"),
    )


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ------------------------------------------------------------------ approvals coming back
_announced: set[str] = set()
_listener = None


def _announcement(r: dict) -> tuple[str, str]:
    who = r.get("decided_by_name") or r.get("doctor_short") or "Medical Officer"
    if r.get("status") == "approved":
        return (f"[SYSTEM EVENT] {who} approved the referral of {r.get('patient_name')} to {r.get('facility_name')}. "
                f"Note: {r.get('note') or '-'}. Tell the ASHA now, briefly, in her language.", f"Approved by {who}")
    return (f"[SYSTEM EVENT] {who} sent back the referral of {r.get('patient_name')}. Reason: {r.get('note') or '-'}. "
            f"Tell the ASHA now, briefly, in her language, and what to do next.", f"Sent back by {who}")


def _announce_to(ctx: sessions.SessionCtx, r: dict) -> None:
    """Thread-safe: push the decision to the phone and into the live model session."""
    msg, label = _announcement(r)
    status_ = r.get("status")
    ctx.send_threadsafe({"type": "action", "action": {
        "id": f"ref_{r.get('id')}_{status_}", "tool": "medical_officer", "asha_id": r.get("asha_id"),
        "outcome": status_, "state": "human", "human": label,
        "summary": f"{label}: {r.get('patient_name')} → {r.get('facility_name')}",
        "note": r.get("note"), "referral_id": r.get("id"), "at": store.now().isoformat()}})
    q = _queues.get(ctx.session_id)
    if q and ctx.loop:
        ctx.loop.call_soon_threadsafe(q.send_content, types.Content(role="user", parts=[types.Part(text=msg)]))
    ctx.awaiting_referrals.discard(r.get("id"))
    try:
        store.db().collection("referrals").document(r["id"]).update({"announced_at": store.now()})
    except Exception:
        pass


def _on_referrals(snapshots, changes, read_time):
    for ch in changes:
        if ch.type.name != "MODIFIED":
            continue
        r = ch.document.to_dict() or {}
        status_ = r.get("status")
        key = f"{r.get('id')}:{status_}"
        if status_ not in ("approved", "sent_back") or key in _announced:
            continue
        _announced.add(key)
        for ctx in sessions.all_sessions():
            if ctx.asha_id == r.get("asha_id"):
                _announce_to(ctx, r)
                break


@app.on_event("startup")
async def _start_listener():
    global _listener
    try:
        _listener = store.db().collection("referrals").on_snapshot(_on_referrals)
    except Exception as e:  # never block startup
        log.warning("referral listener failed: %s", e)


# ------------------------------------------------------------------ the live session
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
    except Exception:
        await ws.close(code=4400)
        return
    if first.get("type") != "start" or not _check_code(first.get("code")):
        await ws.send_text(json.dumps({"type": "error", "error": "wrong_code", "message": "Wrong access code."}))
        await ws.close(code=4401)
        return
    try:
        asha = await asyncio.to_thread(_asha, first.get("asha_id") or "asha_hi_01")
    except HTTPException:
        await ws.close(code=4400)
        return

    session_id = "s_" + uuid.uuid4().hex[:12]
    ok, why = await asyncio.to_thread(usage.try_start_session, session_id)
    if not ok:
        msg = {"budget": "The demo budget has been reached. Live sessions are closed.",
               "busy": "Two sessions are already running. Please try again in a few minutes.",
               "daily_limit": "Today's session limit has been reached. Please try tomorrow."}[why]
        await ws.send_text(json.dumps({"type": "error", "error": why, "message": msg}))
        await ws.close(code=4429)
        return

    loop = asyncio.get_running_loop()

    async def emit(m: dict) -> None:
        await ws.send_text(json.dumps(m, default=str, ensure_ascii=False))

    lang = _norm_lang(first.get("language"), asha.get("language") or "hi-IN")
    ctx = sessions.SessionCtx(session_id=session_id, asha_id=asha["id"], language_hint=lang,
                              emit=emit, loop=loop, wearable_enabled=bool(first.get("wearable_enabled", False)))
    sessions.register(ctx)
    runner = _runner_for(asha, language=lang)
    await session_service.create_session(app_name=APP_NAME, user_id=asha["id"], session_id=session_id)
    queue = LiveRequestQueue()
    _queues[session_id] = queue
    run_config = await asyncio.to_thread(_run_config, asha, lang)

    state = {"last_activity": time.time(), "agent_speaking": False, "closing": None,
             "last_user_t": None, "first_audio_pending": False, "session_usd": 0.0}
    await emit({"type": "ready", "session_id": session_id, "asha": asha, "limits": {
        "max_session_s": config.MAX_SESSION_SECONDS, "silence_s": config.SILENCE_TIMEOUT_SECONDS}})
    await trail.record(ctx, "session", {"asha_id": asha["id"]}, "started", state="info",
                       summary=f"Session started ({asha['name']})")

    def _missed() -> list[dict]:
        rows = store.where("referrals", ("asha_id", "==", asha["id"]))
        return [r for r in rows if r.get("status") in ("approved", "sent_back") and not r.get("announced_at")]

    async def _announce_missed():
        await asyncio.sleep(1.5)  # let the live connection open first
        for r in await asyncio.to_thread(_missed):
            _announced.add(f"{r.get('id')}:{r.get('status')}")
            _announce_to(ctx, r)

    async def upstream():
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect()
            if msg.get("bytes"):
                queue.send_realtime(types.Blob(mime_type="audio/pcm;rate=16000", data=msg["bytes"]))
            elif msg.get("text"):
                j = json.loads(msg["text"])
                if j.get("type") == "text" and j.get("text"):
                    ctx.on_user_text(j["text"])
                    trail.add_transcript(session_id, "user", j["text"])
                    state["last_activity"] = time.time()
                    state["last_user_t"] = time.time()
                    state["first_audio_pending"] = True
                    queue.send_content(types.Content(role="user", parts=[types.Part(text=j["text"])]))
                elif j.get("type") == "set_wearable":
                    ctx.wearable_enabled = bool(j.get("enabled"))
                elif j.get("type") == "stop":
                    state["closing"] = "user"
                    return

    async def downstream():
        async for ev in runner.run_live(user_id=asha["id"], session_id=session_id, live_request_queue=queue,
                                        run_config=run_config):
            now = time.time()
            # ADK streams transcription fragments (finished=False), then one event with the full
            # text (finished=True). Fragments drive the gate and transcript; the final one replaces.
            if ev.input_transcription and ev.input_transcription.text:
                t = ev.input_transcription
                if t.finished:
                    if ctx._in_user_utterance:  # fragments already counted this utterance
                        ctx.on_user_final(t.text)
                        trail.set_last(session_id, "user", t.text)
                    else:  # short utterances can arrive only as one final event
                        ctx.on_user_transcript(t.text, True)
                        trail.add_transcript(session_id, "user", t.text)
                        state["last_activity"] = now
                else:
                    ctx.on_user_transcript(t.text, False)
                    trail.add_transcript(session_id, "user", t.text)
                    state["last_activity"] = now
                    state["last_user_t"] = now
                    state["first_audio_pending"] = True
                await emit({"type": "transcript", "who": "user", "text": t.text, "final": bool(t.finished)})
            if ev.output_transcription and ev.output_transcription.text:
                t = ev.output_transcription
                ctx.on_agent_output()
                if t.finished:
                    trail.set_last(session_id, "agent", t.text)
                else:
                    trail.add_transcript(session_id, "agent", t.text)
                await emit({"type": "transcript", "who": "agent", "text": t.text, "final": bool(t.finished)})
            if ev.content and ev.content.parts:
                for part in ev.content.parts:
                    if part.inline_data and part.inline_data.data and (part.inline_data.mime_type or "").startswith("audio/"):
                        ctx.on_agent_output()
                        state["agent_speaking"] = True
                        state["last_activity"] = now
                        if state["first_audio_pending"] and state["last_user_t"]:
                            state["first_audio_pending"] = False
                            await emit({"type": "server_latency",
                                        "ms": int((now - state["last_user_t"]) * 1000)})
                        await ws.send_bytes(part.inline_data.data)
            if ev.interrupted:
                state["agent_speaking"] = False
                await emit({"type": "interrupted"})
            if ev.turn_complete:
                state["agent_speaking"] = False
                state["last_activity"] = now
                await emit({"type": "turn_complete"})
            if ev.usage_metadata:
                buckets, usd = usage.cost_of(ev.usage_metadata)
                state["session_usd"] += usd
                await asyncio.to_thread(usage.record, session_id, buckets, usd)
                await emit({"type": "usage", "turn_usd": round(usd, 5), "session_usd": round(state["session_usd"], 4),
                            "tokens": buckets})

    async def watchdog():
        while True:
            await asyncio.sleep(1)
            el = time.time() - ctx.started_at
            if el > config.MAX_SESSION_SECONDS:
                state["closing"] = "max_length"
                return
            silence_limit = config.SILENCE_TIMEOUT_SECONDS
            if ctx.awaiting_referrals:  # waiting for the Medical Officer: keep the line open a little longer
                silence_limit = max(silence_limit, config.AWAITING_APPROVAL_SILENCE_SECONDS)
            if not state["agent_speaking"] and time.time() - state["last_activity"] > silence_limit:
                state["closing"] = "silence"
                return
            if int(el) % 15 == 0:
                await emit({"type": "tick", "elapsed_s": int(el)})

    tasks = [asyncio.create_task(c) for c in (upstream(), downstream(), watchdog(), _announce_missed())]
    try:
        core = tasks[:3]
        done, pending = await asyncio.wait(core, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                log.exception("session task failed", exc_info=t.exception())
                state["closing"] = state["closing"] or "error"
                try:
                    await emit({"type": "error", "error": "session", "message": str(t.exception())[:200]})
                except Exception:
                    pass
    finally:
        for t in tasks:
            t.cancel()
        queue.close()
        _queues.pop(session_id, None)
        sessions.unregister(session_id)
        reason = state["closing"] or "disconnected"
        try:
            await trail.record(None, "session", {"session_id": session_id}, "ended", state="info",
                               summary=f"Session ended ({reason}), est. ${state['session_usd']:.3f}",
                               session_id=session_id, asha_id=asha["id"])
        except Exception:
            pass
        await asyncio.to_thread(usage.end_session, session_id)
        trail.drop_transcript(session_id)
        try:
            await emit({"type": "closed", "reason": reason, "session_usd": round(state["session_usd"], 4)})
            await ws.close()
        except Exception:
            pass
