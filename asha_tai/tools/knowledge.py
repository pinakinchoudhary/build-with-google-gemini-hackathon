"""P1: protocol Q&A with citations, and the pre-visit briefing."""
from __future__ import annotations

import asyncio
import base64
import functools
import json
import pathlib
import re
import time

import numpy as np
from google import genai
from google.genai import types
from google.adk.tools import ToolContext

from .. import config, store
from . import trail
from .field import _brief, _ctx, _weeks

INDEX = pathlib.Path(__file__).resolve().parents[2] / "data" / "index" / "protocols.json"


@functools.lru_cache(maxsize=1)
def _index():
    d = json.loads(INDEX.read_text(encoding="utf-8"))
    mat = np.frombuffer(base64.b64decode(d["vectors_f16_b64"]), dtype=np.float16).astype(np.float32)
    return d["passages"], mat.reshape(len(d["passages"]), d["dims"])


@functools.lru_cache(maxsize=1)
def _client():
    return genai.Client(enterprise=True, project=config.PROJECT, location=config.LOCATION)


def _search(query: str, k: int = 3) -> list[dict]:
    passages, mat = _index()
    r = _client().models.embed_content(model="gemini-embedding-001", contents=[query],
                                       config=types.EmbedContentConfig(output_dimensionality=768,
                                                                       task_type="RETRIEVAL_QUERY"))
    q = np.array(r.embeddings[0].values, dtype=np.float32)
    q /= np.linalg.norm(q) + 1e-9
    scores = mat @ q
    top = np.argsort(-scores)[:k]
    return [{**passages[i], "text": _tidy(passages[i]["text"]), "score": round(float(scores[i]), 3)} for i in top]


def _search_local(query: str, k: int = 3) -> list[dict]:
    """Offline lexical retriever over the indexed MoHFW/NHM protocol passages (zero API cost fallback)."""
    if not INDEX.exists():
        return []
    passages, _ = _index()
    tokens = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) >= 3]
    if not tokens:
        return []
    uniq = set(tokens)
    scored = []
    for p in passages:
        txt = _tidy(p["text"])
        low = txt.lower()
        hits = sum(1 for t in uniq if t in low)
        if hits == 0:
            continue
        # Mild boost for clinical danger-sign / guideline docs over scheme press releases
        title_l = p["title"].lower()
        boost = 1.15 if ("antenatal" in title_l or "asha" in title_l or "protection card" in title_l) else 0.85
        score = (hits / len(uniq)) * boost
        scored.append((score, p, txt))
    scored.sort(key=lambda x: -x[0])
    return [{**p, "text": txt, "score": round(float(sc), 3)} for sc, p, txt in scored[:k]]


def search_protocol_passages(queries: list[str], k_per_query: int = 2, max_passages: int = 3,
                             allow_embeddings: bool = True) -> list[dict]:
    """Retrieve grounded MoHFW/NHM protocol passages for one or more clinical queries.

    Uses Gemini embeddings when configured & reachable, and falls back to offline lexical
    retrieval over data/index/protocols.json so triage & wearable checks always cite real guidelines.
    """
    if not queries or not INDEX.exists():
        return []
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    use_embed = allow_embeddings and bool(config.PROJECT)
    for q in queries:
        hits: list[dict] = []
        if use_embed:
            try:
                hits = _search(q, k=k_per_query)
                hits = [h for h in hits if h["score"] >= 0.55] or hits[:1]
            except Exception:
                use_embed = False  # fall back offline for remaining queries too
        if not hits:
            hits = _search_local(q, k=k_per_query)
        for h in hits:
            key = (h["title"], h["page"])
            if key in seen:
                continue
            seen.add(key)
            snippet = h["text"][:360].rsplit(" ", 1)[0] + ("…" if len(h["text"]) > 360 else "")
            out.append({
                "query": q,
                "source": f"{h['title']}, {h['page']}",
                "text": snippet,
                "score": h["score"],
                "retrieval": "embedding" if use_embed else "local_index",
            })
            if len(out) >= max_passages:
                return out
    return out


def _tidy(t: str) -> str:
    """Drop PDF bullet glyph names and rejoin split ligatures ("fi rst")."""
    t = re.sub(r"/circle\d+|/square\w*|/bullet\w*", " ", t)
    t = re.sub(r"\b(f[il]|ff|ft) (?=[a-z])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


async def search_protocols(query: str, tool_context: ToolContext = None) -> dict:
    """Look up official NHM / MoHFW guidance (ANC guidelines, ASHA induction module, MCP card, JSSK) for a
    question, e.g. "IFA dose for anaemia in pregnancy". Answer ONLY from the returned passages, in her language,
    and name the source aloud (e.g. "MoHFW guideline ke anusaar"). If nothing relevant is returned, say so.

    Args:
      query: the question in English keywords (translate if she asked in Hindi/Marathi).
    """
    ctx = _ctx(tool_context)
    t0 = time.time()
    if not INDEX.exists():
        return {"status": "unavailable", "message": "Protocol index not built."}
    hits = await asyncio.to_thread(_search, query)
    hits = [h for h in hits if h["score"] >= 0.55] or hits[:1]
    await trail.record(ctx, "search_protocols", {"query": query}, "ok",
                       summary=f"“{query}” → " + "; ".join(f"{h['title'].split('(')[0].strip()}, {h['page']}" for h in hits[:2]),
                       latency_ms=int((time.time() - t0) * 1000))
    return {"status": "ok", "passages": [{"source": f"{h['title']}, {h['page']}", "text": h["text"], "score": h["score"]}
                                         for h in hits]}


async def get_todays_briefing(tool_context: ToolContext = None) -> dict:
    """Who is due for a home visit today (or overdue), highest risk first, and what to check at each visit.
    Use when the ASHA asks "aaj kiske ghar jaana hai" / "आज कोणाकडे जायचं".
    """
    ctx = _ctx(tool_context)
    today = store.today_ist()
    pts = await asyncio.to_thread(store.where, "patients", ("asha_id", "==", ctx.asha_id))
    due = [p for p in pts if p.get("category") == "anc" and (p.get("next_visit_due") or "9999") <= today]
    order = {"RED": 0, "YELLOW": 1, "GREEN": 2}
    due.sort(key=lambda p: (order.get(p.get("risk_level"), 3), p.get("next_visit_due", "")))
    items = []
    for p in due[:6]:
        lv = p.get("last_vitals") or {}
        check = ["BP"]
        if lv.get("hb") is not None and lv["hb"] < 11:
            check.append(f"Hb (last {lv['hb']:g})")
        w = _weeks(p)
        if w and w >= 36:
            check.append("birth plan / facility for delivery")
        if p.get("trend_flag") and ctx.wearable_enabled:  # Fitbit trends only when the ASHA switched Fitbit on
            check.append(p["trend_flag"])
        items.append({**_brief(p), "last_risk": p.get("risk_level"), "due_since": p.get("next_visit_due"),
                      "check": check, "note": p.get("notes") or ""})
    await trail.record(ctx, "get_todays_briefing", {}, "ok",
                       summary=f"{len(due)} due/overdue; first: " + ", ".join(i["name"] for i in items[:3]))
    return {"status": "ok", "date": today, "due_count": len(due), "visits": items}


KNOWLEDGE_TOOLS = [search_protocols, get_todays_briefing]
