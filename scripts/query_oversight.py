"""Talk to the deployed oversight agent (as Gemini Enterprise would). Each argument is one turn in the same session.
Usage: uv run --group deploy python scripts/query_oversight.py "Show pending referrals" "Show the evidence" "Approve it"
"""
import asyncio, os, pathlib, sys, warnings
warnings.filterwarnings("ignore")
import vertexai

NAME = pathlib.Path(__file__).resolve().parents[1].joinpath("deploy/oversight_engine.txt").read_text().strip()
client = vertexai.Client(project=os.environ["GOOGLE_CLOUD_PROJECT"], location=NAME.split("/")[3])

async def main(msgs: list[str]):
    app = client.agent_engines.get(name=NAME)
    sess = await app.async_create_session(user_id="cli")
    for msg in msgs:
        print(">>", msg)
        async for ev in app.async_stream_query(user_id="cli", session_id=sess["id"], message=msg):
            for p in (ev.get("content") or {}).get("parts", []):
                if p.get("text"): print("TEXT:", p["text"])
                if p.get("function_call"): print("CALL:", p["function_call"]["name"], p["function_call"].get("args"))
                if p.get("function_response"): print("RESP:", str(p["function_response"]["response"])[:300])

asyncio.run(main(sys.argv[1:] or ["What is your status and version?"]))
