"""Local stand-in for the Medical Officer: approve the newest pending referral via the oversight tools.
Usage: uv run python scripts/approve_latest.py [delay_seconds] [note]"""
import sys, time
from asha_tai.tools import oversight as O

class TC:
    user_id = "local-mo"
    def __init__(self): self.state = {}

for _ in range(120):  # wait for a referral to appear, then wait the given delay
    q = O.list_pending_referrals()
    if q["count"]:
        break
    time.sleep(1)
time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 0)
q = O.list_pending_referrals()
print("pending:", q["count"])
if q["count"]:
    rid = q["referrals"][0]["referral_id"]; tc = TC()
    print("approve without evidence ->", O.approve_referral(rid, "x", tool_context=tc)["status"])
    ev = O.get_referral(rid, tool_context=tc)
    print("evidence rules:", [r["rule"] for r in ev["rules_fired"]], "| transcript:", (ev["asha_transcript_excerpt"] or "")[:80])
    print("approve ->", O.approve_referral(rid, sys.argv[2] if len(sys.argv) > 2 else "Send by 108 today.", tool_context=tc))
    print("approve again ->", O.approve_referral(rid, "", tool_context=tc)["status"])
