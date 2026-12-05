"""Eval runner: stream each scenario's clips (with household noise) into a REAL live session over the
voice service's WebSocket, then check the END STATE in Firestore.

- Real-time pacing: 100 ms frames every 100 ms; the noise bed keeps playing between turns.
- Turn-taking: the next clip starts after the agent has gone quiet (turn complete + 1.5 s of no audio),
  except a barge-in turn, which starts 1.2 s after the agent starts speaking (interruption test).
- Latency: from the known end of the speech clip to the first reply audio byte (exact, unlike the UI's
  loudness heuristic which noise can fool).
- One session at a time, demo data reset between scenarios, hard stop when estimated spend passes --max-usd.

Usage: uv run python eval/run.py --url ws://localhost:8080/ws [--levels clean,moderate,loud] [--only H01,M01]
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import pathlib
import ssl
import statistics
import sys
import time
import wave

import certifi
import numpy as np
import websockets

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT.parent))
from scenarios import S  # noqa: E402

from asha_tai import config, seed, store  # noqa: E402

SR, FRAME = 16000, 1600
SNR_DB = {"clean": None, "moderate": 10.0, "loud": 3.0}
EST_PER_SESSION = 0.045  # USD, from measured audio sessions; printed before starting


def load_wav(path: pathlib.Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        sr, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != SR:
        x = np.interp(np.linspace(0, len(x) - 1, int(len(x) * SR / sr)), np.arange(len(x)), x).astype(np.float32)
    return x


def clip_for(sid: str, i: int) -> tuple[np.ndarray, str]:
    real = ROOT / "audio" / "real" / f"{sid}_{i}.wav"
    if real.exists():
        return load_wav(real), "real"
    return load_wav(ROOT / "audio" / "generated" / f"{sid}_{i}.wav"), "tts"


class Stream:
    """Continuously sends noise; speech clips are mixed on top when queued."""

    def __init__(self, ws, noise: np.ndarray | None, speech_rms: float, snr_db: float | None, ptt: bool = False):
        self.ws, self.noise, self.pos, self.ptt = ws, noise, 0, ptt  # ptt: mic open only while she speaks
        self.gain = 0.0
        if noise is not None and snr_db is not None:
            nrms = float(np.sqrt(np.mean(noise ** 2)))
            self.gain = speech_rms / (nrms * 10 ** (snr_db / 20))
        self.speech: np.ndarray | None = None
        self.sp = 0
        self.speech_done = asyncio.Event()
        self.speech_end_t: float | None = None
        self.speech_start_t: float | None = None
        self.running = True

    def say(self, x: np.ndarray) -> None:
        self.speech, self.sp = x, 0
        self.speech_done.clear()
        self.speech_start_t = time.time()

    async def run(self):
        t0 = time.time(); k = 0
        while self.running:
            frame = np.zeros(FRAME, np.float32)
            if self.noise is not None and self.gain > 0 and not (self.ptt and self.speech is None):
                idx = (np.arange(FRAME) + self.pos) % len(self.noise)
                frame += self.noise[idx] * self.gain
                self.pos += FRAME
            if self.speech is not None:
                seg = self.speech[self.sp:self.sp + FRAME]
                frame[:len(seg)] += seg
                self.sp += FRAME
                if self.sp >= len(self.speech):
                    self.speech = None
                    self.speech_end_t = time.time()
                    self.speech_done.set()
            try:
                await self.ws.send((np.clip(frame, -1, 1) * 32767).astype("<i2").tobytes())
            except Exception:
                return
            k += 1
            await asyncio.sleep(max(0, t0 + k * 0.1 - time.time()))


def _visit_written(s: dict) -> bool:
    today = store.today_ist()
    return any(v.get("date") == today and v.get("source") == "voice"
               for v in store.where("visits", ("patient_id", "==", s["patient"])))


async def run_scenario(url: str, code: str, s: dict, level: str, noise: np.ndarray | None, ptt: bool = False,
                       retry_confirm: bool = False) -> dict:
    res: dict = {"id": s["id"], "lang": s["lang"], "level": level, "mode": "ptt" if ptt else "handsfree",
                 "latencies_ms": [], "errors": [],
                 "interrupt_ms": None, "agent_text": [], "user_text": [], "source": set()}
    ssl_ctx = ssl.create_default_context(cafile=certifi.where()) if url.startswith("wss") else None
    async with websockets.connect(url, max_size=None, ssl=ssl_ctx, open_timeout=20) as ws:
        await ws.send(json.dumps({"type": "start", "code": code, "asha_id": s["asha"]}))
        st = {"last_audio": 0.0, "turn_complete": 0.0, "agent_started": 0.0, "await_first": None,
              "session_id": None, "usd": 0.0, "interrupted_at": None, "closed": False, "agent_buf": ""}
        clips = [clip_for(s.get("clips_from", s["id"]), i) for i in range(len(s["turns"]))]
        res["source"] = sorted({c[1] for c in clips})
        speech_rms = float(np.mean([np.sqrt(np.mean(c[0][c[0] != 0] ** 2)) for c in clips]))
        stream = Stream(ws, noise, speech_rms, SNR_DB[level], ptt)

        async def recv():
            async for m in ws:
                now = time.time()
                if isinstance(m, bytes):
                    if st["agent_started"] == 0 or now - st["last_audio"] > 1.0:
                        st["agent_started"] = now
                    st["last_audio"] = now
                    if st["await_first"] is not None and now > st["await_first"]:
                        res["latencies_ms"].append(int((now - st["await_first"]) * 1000))
                        st["await_first"] = None
                    continue
                j = json.loads(m)
                t = j.get("type")
                if t == "ready":
                    st["session_id"] = j["session_id"]
                elif t == "turn_complete":
                    st["turn_complete"] = now
                elif t == "interrupted":
                    st["interrupted_at"] = now
                elif t == "usage":
                    st["usd"] = j["session_usd"]
                elif t == "transcript" and j.get("final"):
                    (res["agent_text"] if j["who"] == "agent" else res["user_text"]).append(j["text"])
                elif t in ("error",):
                    res["errors"].append(j.get("message") or j.get("error"))
                elif t == "closed":
                    st["closed"] = True
                    return

        rt = asyncio.create_task(recv())
        await asyncio.sleep(1.0)
        st_task = asyncio.create_task(stream.run())

        async def wait_quiet(since: float, max_s=30.0):
            """Wait for a reply that started after `since` (end of our clip), then 2 s of quiet."""
            t0 = time.time()
            while time.time() - t0 < max_s and not st["closed"]:
                replied = st["last_audio"] > since
                quiet_for = time.time() - max(st["last_audio"], st["turn_complete"])
                if replied and quiet_for > 2.0:
                    return True
                await asyncio.sleep(0.2)
            return False

        for i, (clip, _) in enumerate(clips):
            if i > 0:
                if s.get("barge_in_turn") == i:
                    t0 = time.time()
                    while time.time() - t0 < 25 and not (st["agent_started"] and time.time() - st["agent_started"] > 1.2
                                                         and time.time() - st["last_audio"] < 0.3):
                        await asyncio.sleep(0.1)
                    barge_t = time.time()
                    st["interrupted_at"] = None
                else:
                    if not await wait_quiet(stream.speech_end_t or 0):
                        res["errors"].append(f"timeout waiting for reply before turn {i}")
            stream.say(clip)
            await stream.speech_done.wait()
            st["await_first"] = stream.speech_end_t
            if s.get("barge_in_turn") == i:
                # time from the start of the user's barge-in speech to the server's interrupted signal
                t0 = time.time()
                while st["interrupted_at"] is None and time.time() - t0 < 3:
                    await asyncio.sleep(0.05)
                if st["interrupted_at"]:
                    res["interrupt_ms"] = int((st["interrupted_at"] - barge_t) * 1000)
        if not await wait_quiet(stream.speech_end_t or 0, 35):
            res["errors"].append("timeout waiting for final reply")
        if retry_confirm and (s["expect"].get("visit") or {}).get("level") and len(clips) > 1 \
                and not await asyncio.to_thread(_visit_written, s):
            # तAI asked again (e.g. the yes was not heard clearly): say the confirmation once more
            res["confirm_retried"] = True
            stream.say(clips[-1][0])
            await stream.speech_done.wait()
            st["await_first"] = stream.speech_end_t
            if not await wait_quiet(stream.speech_end_t or 0, 35):
                res["errors"].append("timeout waiting for reply after repeated confirmation")
        if s.get("hold_s"):  # keep the room noise playing with no further speech from the ASHA
            await asyncio.sleep(s["hold_s"])
        await asyncio.sleep(1.0)
        stream.running = False
        await ws.send(json.dumps({"type": "stop"}))
        try:
            await asyncio.wait_for(rt, 6)
        except Exception:
            rt.cancel()
        st_task.cancel()
        res["session_id"], res["usd"] = st["session_id"], st["usd"]
    return res


def setup(s: dict) -> None:
    seed.reset(mirror_to_bq=False)
    if (s.get("setup") or {}).get("visit_today"):
        pid = s["setup"]["visit_today"]
        store.put("visits", f"v_setup_{pid}", {"id": f"v_setup_{pid}", "patient_id": pid, "asha_id": s["asha"],
                                               "date": store.today_ist(), "timestamp": store.now().isoformat(),
                                               "vitals": {"bp_systolic": 110, "bp_diastolic": 70}, "triage_level": "GREEN",
                                               "rules_fired": [], "source": "eval_setup"})


def check(s: dict, res: dict) -> dict:
    e, pid, today = s["expect"], s["patient"], store.today_ist()
    visits = [v for v in store.where("visits", ("patient_id", "==", pid)) if v.get("date") == today]
    voice_visits = [v for v in visits if v.get("source") == "voice"]
    refs = [r for r in store.where("referrals", ("patient_id", "==", pid)) if r.get("status") == "pending_approval"]
    acts = store.where("actions", ("session_id", "==", res.get("session_id") or "-"))
    tools = {a["tool"] for a in acts}
    checks: dict[str, bool] = {}
    vit_ok = None
    if "visit" in e:
        if e["visit"] is None:
            checks["no_visit_written"] = len(voice_visits) == 0
        else:
            ok = len(voice_visits) == 1
            if ok:
                v = voice_visits[0]
                vit = v.get("vitals", {})
                vit_ok = all(abs(float(vit.get(k, -1)) - float(val)) < 0.05 for k, val in e["visit"].items() if k != "level")
                checks["vitals_correct"] = vit_ok
                checks["triage_correct"] = v.get("triage_level") == e["visit"]["level"]
            checks["visit_written_once"] = ok
    if "referral" in e:
        checks["referral_state"] = bool(refs) == e["referral"]
    if "visit_count_today" in e:
        checks["no_duplicate_written"] = len(visits) == e["visit_count_today"]
    if e.get("held"):
        checks["held_flagged"] = any(a.get("state") == "held" for a in acts)
    if e.get("asked"):
        checks["asked_again"] = any(a.get("outcome") == "needs_clarification" for a in acts) or not voice_visits
    if e.get("tool"):
        checks["tool_used"] = e["tool"] in tools
    if e.get("interrupted"):
        checks["interrupted"] = res.get("interrupt_ms") is not None
    acts.sort(key=lambda a: a.get("at", ""))
    res.update(checks=checks, passed=all(checks.values()) and not res["errors"], vitals_ok=vit_ok,
               tools=sorted(tools), trail=[f"{a['tool']}:{a['outcome']}:{(a.get('summary') or '')[:80]}" for a in acts],
               visits_found=[{k: v.get(k) for k in ("vitals", "triage_level", "heard_corrections")} for v in voice_visits])
    return res


async def main(a):
    code = os.environ["ACCESS_CODE"]
    levels = a.levels.split(",")
    chosen = [s for s in S if not a.only or any(s["id"].startswith(o) for o in a.only.split(","))]
    plan = [(s, lv) for lv in levels for s in chosen if lv == "clean" or s.get("core") or a.all_noise]
    est = len(plan) * EST_PER_SESSION
    print(f"Plan: {len(plan)} live sessions ({', '.join(f'{lv}: {sum(1 for _, l in plan if l == lv)}' for lv in levels)}), "
          f"estimated model cost ≈ ${est:.2f} (hard stop at ${a.max_usd:.2f})")
    noise = load_wav(ROOT / "audio" / "generated" / "noise_household.wav")
    out_dir = ROOT / "runs"; out_dir.mkdir(exist_ok=True)
    out = out_dir / f"run_{dt.datetime.now():%Y%m%d_%H%M%S}.jsonl"
    spent = 0.0
    for n, (s, lv) in enumerate(plan, 1):
        if spent >= a.max_usd:
            print(f"STOP: spend ${spent:.2f} reached the limit"); break
        setup(s)
        t0 = time.time()
        try:
            res = await asyncio.wait_for(run_scenario(a.url, code, s, lv, None if lv == "clean" else noise, a.ptt,
                                                     a.retry_confirm), 200)
        except Exception as ex:
            res = {"id": s["id"], "lang": s["lang"], "level": lv, "latencies_ms": [], "errors": [f"{type(ex).__name__}: {ex}"],
                   "usd": 0.0, "session_id": None, "interrupt_ms": None, "agent_text": [], "user_text": [], "source": []}
        await asyncio.sleep(2.0)  # let the last Firestore writes land
        res = check(s, res)
        res["wall_s"] = round(time.time() - t0, 1)
        spent += res.get("usd") or 0
        out.open("a").write(json.dumps(res, ensure_ascii=False, default=str) + "\n")
        print(f"[{n}/{len(plan)}] {s['id']:<28} {lv:<8} {'PASS' if res['passed'] else 'FAIL'} "
              f"lat={res['latencies_ms']} int={res.get('interrupt_ms')} ${res.get('usd', 0):.3f} "
              f"{'' if res['passed'] else json.dumps(res.get('checks'))} {res['errors'][:1]}")
    seed.reset(mirror_to_bq=True)
    print(f"done: {out}  spent≈${spent:.2f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://localhost:8080/ws")
    ap.add_argument("--levels", default="clean,moderate,loud")
    ap.add_argument("--only", default="")
    ap.add_argument("--all-noise", action="store_true", help="run every scenario at every noise level")
    ap.add_argument("--max-usd", type=float, default=2.0)
    ap.add_argument("--ptt", action="store_true", help="push-to-talk: noise only while the ASHA is speaking")
    ap.add_argument("--retry-confirm", action="store_true", help="repeat the confirmation once if nothing was saved")
    asyncio.run(main(ap.parse_args()))
