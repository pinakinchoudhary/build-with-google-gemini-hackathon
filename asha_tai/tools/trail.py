"""Action trail: one `actions` row per tool call or human step, pushed live to the phone UI.

The server writes these, not the model, so the trail is truthful even if the model's narration
is cut off by an interruption.
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from .. import session as sessions
from .. import store


async def record(ctx: sessions.SessionCtx | None, tool: str, args: dict[str, Any], outcome: str, *,
                 state: str = "info", summary: str = "", latency_ms: int | None = None, **extra: Any) -> str:
    action_id = "ac_" + uuid.uuid4().hex[:12]
    row = {"id": action_id, "session_id": ctx.session_id if ctx else None, "asha_id": ctx.asha_id if ctx else None,
           "tool": tool, "args": args, "outcome": outcome, "state": state, "summary": summary,
           "latency_ms": latency_ms, "at": store.now().isoformat()}
    row.update({k: v for k, v in extra.items() if v not in (None, "", [], {})})
    await asyncio.to_thread(store.put, "actions", action_id, row)
    if ctx:
        ui = {k: v for k, v in row.items() if k not in ("undo",)}
        await ctx.send({"type": "action", "action": ui})
    return action_id


def record_sync(ctx: sessions.SessionCtx | None, tool: str, args: dict[str, Any], outcome: str, **kw: Any) -> str:
    """For callers outside the event loop (oversight agent, Firestore listener thread)."""
    action_id = "ac_" + uuid.uuid4().hex[:12]
    row = {"id": action_id, "session_id": ctx.session_id if ctx else kw.pop("session_id", None),
           "asha_id": ctx.asha_id if ctx else kw.pop("asha_id", None), "tool": tool, "args": args,
           "outcome": outcome, "at": store.now().isoformat()}
    row.update({k: v for k, v in kw.items() if v not in (None, "", [], {})})
    store.put("actions", action_id, row)
    if ctx:
        ctx.send_threadsafe({"type": "action", "action": row})
    return action_id


# Rolling transcript per session, used as the "ASHA's transcript excerpt" on visits and referrals.
_TRANSCRIPTS: dict[str, list[tuple[str, str]]] = {}


def add_transcript(session_id: str, who: str, text: str) -> None:
    lines = _TRANSCRIPTS.setdefault(session_id, [])
    if lines and lines[-1][0] == who:
        lines[-1] = (who, lines[-1][1] + text)
    else:
        lines.append((who, text))
    del lines[:-12]


def set_last(session_id: str, who: str, full_text: str) -> None:
    """Replace the current line of `who` with the final full transcription."""
    lines = _TRANSCRIPTS.setdefault(session_id, [])
    if lines and lines[-1][0] == who:
        lines[-1] = (who, full_text)
    else:
        lines.append((who, full_text))


def recent_transcript(ctx: sessions.SessionCtx, n: int = 6) -> str:
    lines = _TRANSCRIPTS.get(ctx.session_id, [])[-n:]
    return "\n".join(f"{'ASHA' if w == 'user' else 'तAI'}: {t.strip()}" for w, t in lines)


def drop_transcript(session_id: str) -> None:
    _TRANSCRIPTS.pop(session_id, None)
