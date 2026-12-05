"""Drive a live session with typed turns (no mic) and print transcripts, actions and latency.
Usage: uv run python scripts/ws_text_client.py [--url ws://localhost:8080/ws] [--asha asha_hi_01] "turn 1" "turn 2" ...
A turn of the form "@wait:N" just waits N seconds (e.g. for an approval to arrive)."""
import argparse, asyncio, json, os, time
import ssl
import certifi
import websockets

async def main(a):
    ctx = ssl.create_default_context(cafile=certifi.where()) if a.url.startswith("wss") else None
    async with websockets.connect(a.url, max_size=None, ssl=ctx) as ws:
        await ws.send(json.dumps({"type": "start", "code": os.environ["ACCESS_CODE"], "asha_id": a.asha}))
        audio_bytes = 0
        async def drain(timeout):
            nonlocal audio_bytes
            t0 = time.time(); first = None; agent = ""
            while True:
                try:
                    m = await asyncio.wait_for(ws.recv(), timeout=timeout)
                except asyncio.TimeoutError:
                    return agent, first
                if isinstance(m, bytes):
                    audio_bytes += len(m); first = first or (time.time() - t0); continue
                j = json.loads(m)
                if j["type"] == "transcript" and j["who"] == "agent": agent = j["text"] if j.get("final") else agent + j["text"]
                elif j["type"] == "action": print(f"   [trail] {j['action'].get('tool')}: {j['action'].get('summary')} ({j['action'].get('outcome')})")
                elif j["type"] == "usage": print(f"   [usage] turn ${j['turn_usd']} session ${j['session_usd']}")
                elif j["type"] in ("error", "closed", "ready"): print("  ", j["type"], {k: v for k, v in j.items() if k not in ("asha",)})
                if j["type"] == "turn_complete" or j["type"] == "closed": return agent, first
        await drain(5)
        for turn in a.turns:
            if turn.startswith("@wait:"):
                print(f"-- waiting {turn[6:]}s"); agent, first = await drain(float(turn[6:]))
                if agent: print("तAI:", agent)
                continue
            print("ASHA:", turn)
            await ws.send(json.dumps({"type": "text", "text": turn}))
            agent, first = await drain(25)
            # tool calls can split a reply across several model turns; keep draining briefly
            more, _ = await drain(3)
            print("तAI:", agent + more, f"(first audio {first:.2f}s)" if first else "")
        await ws.send(json.dumps({"type": "stop"}))
        await drain(3)
        print(f"audio received: {audio_bytes/48000:.1f}s")

ap = argparse.ArgumentParser(); ap.add_argument("--url", default="ws://localhost:8080/ws"); ap.add_argument("--asha", default="asha_hi_01")
ap.add_argument("turns", nargs="+"); asyncio.run(main(ap.parse_args()))
