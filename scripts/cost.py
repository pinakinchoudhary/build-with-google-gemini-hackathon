"""Print estimated model spend from the `usage` collection (app-level cap) and remind to check Billing."""
from asha_tai import config, store, usage

docs = store.all_docs("usage")
live = [d for d in docs if d.get("kind", "live") == "live"]
tok = {k: sum(d.get(f"tokens_{k}", 0) for d in docs) for k in config.RATES}
print(f"Sessions with usage: {len(live)}")
print("Tokens: " + ", ".join(f"{k}={v:,}" for k, v in tok.items()))
print(f"Estimated model spend (sum of sessions): ${sum(d.get('usd', 0) for d in docs):.4f}")
print(f"Spend counter used by the cap:           ${usage.total_spend():.4f}  (cap ${config.SPEND_CAP_USD:.0f})")
if live:
    print(f"Average per session: ${sum(d.get('usd', 0) for d in live) / len(live):.4f}")
print("\nThis is an estimate from token counts at list prices. For the true figure check")
print("Console → Billing → Reports (group by Service and by Credit). Budget alerts: ₹9,250 (~$100).")
