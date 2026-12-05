"""Per-voice-session state, including the server-side confirm-before-write gate.

The gate: a pending action created by a prepare_* tool can only be committed after
  1) the agent has started speaking after the prepare returned (the read-back), and then
  2) a NEW user utterance has been heard (input transcription that began after (1)).
Speech that triggered the prepare call, even if its transcription arrives late, cannot satisfy
(2) because it began before the read-back started. The prompt asks the model to read back and
wait for "haan"; this check is what guarantees it.

The utterance must also LOOK like a confirmation (`is_affirmative`). In a noisy home the TV or people nearby are
transcribed as user speech too; without this check any background sentence after the read-back would open the gate.
"""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

READBACK_MARGIN_S = 0.8

# Yes-words count only at the start of an utterance ("हो" also appears mid-sentence in Hindi: "महंगी हो गई है").
_YES_LEAD = {"haan", "han", "haa", "ha", "hn", "hnn", "hmm", "haanji", "hanji", "ji", "jee", "yes", "yeah", "ok",
             "okay", "theek", "thik", "sahi", "bilkul", "ho", "hoy", "hoo", "hoon", "hun", "hu", "barobar", "chalel", "confirm",
             "aama", "aamaa", "aam", "ama", "sari", "seri", "shari",
             "हां", "हाँ", "हा", "हूं", "हूँ", "हुं", "जी", "हाँजी", "ठीक", "सही", "बिल्कुल", "हो", "होय", "बरोबर", "चालेल", "ओके",
             "ஆமா", "ஆமாம்", "ஆம்", "சரி", "ஓகே"}
# Action phrases count anywhere ("Naam bana do" is how ASR sometimes renders "Haan, bana do"). A bare "kar do"
# is deliberately absent: household chatter ("doodh garam kar do") would match it.
_YES_PHRASE = re.compile(r"\bban(a|aa)\s*(do|dijiye|dena|diya|de)\b|\bbanao\b|\bsave\b|\bsev\b|सेव|सेव्ह|சேவ்|"
                         r"बना\s*(दो|दीजिए|दीजिये|दें|दे|देना)|बनाओ|\breferral\s*(kar|kara|karo|bana|pannu|pannung)|रेफरल\s*(कर|बना)|"
                         r"\bsave\s*pannu|\bpannunga\b|பண்ணுங்க|சேமி|"
                         r"\bgo ahead\b|\bconfirm\b")
_NO = re.compile(r"\b(nahi|nahin|nahee|mat|no|nako|illa|illai|venda|vendam)\b|नहीं|नही|मत|नको|नाही|இல்லை|வேண்டாம்")


def is_affirmative(text: str) -> bool:
    """True if a transcribed utterance reads as the ASHA saying yes / go ahead (EN, HI, MR, TA)."""
    t = re.sub(r"[^\w\s\u0900-\u097F\u0B80-\u0BFF]|[\u0964\u0965]", " ", text.lower()).strip()
    if not t or _NO.search(t):
        return False
    words = t.split()
    return any(w in _YES_LEAD for w in words[:2]) or bool(_YES_PHRASE.search(t))
Emit = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class PendingGate:
    pending_id: str
    created_at: float
    readback_started: bool = False
    readback_started_at: float = 0.0
    confirmed: bool = False
    confirmation_text: str = ""
    heard_other: str = ""  # last non-confirming utterance heard after the read-back (for the refusal message)


@dataclass
class SessionCtx:
    session_id: str
    asha_id: str
    language_hint: str = "hi-IN"
    emit: Emit | None = None
    started_at: float = field(default_factory=time.time)
    gates: dict[str, PendingGate] = field(default_factory=dict)
    committed_stack: list[str] = field(default_factory=list)  # action ids, newest last
    awaiting_referrals: set[str] = field(default_factory=set)  # referral ids pending MO decision
    wearable_enabled: bool = False  # set when the ASHA ticks "Patient has Fitbit wearable"
    wearable_synced_patients: set[str] = field(default_factory=set)
    user_utterances: int = 0
    _in_user_utterance: bool = False
    _utterance_text: str = ""
    loop: asyncio.AbstractEventLoop | None = None

    # ---- gate bookkeeping, driven by the voice server's event loop ----
    def new_gate(self) -> str:
        pid = "pa_" + uuid.uuid4().hex[:10]
        self.gates[pid] = PendingGate(pid, time.time())
        return pid

    def on_agent_output(self) -> None:
        """Agent audio/transcript seen: arms every gate waiting for its read-back."""
        for g in self.gates.values():
            if not g.readback_started:
                g.readback_started = True
                g.readback_started_at = time.time()
        self._in_user_utterance = False

    def on_user_transcript(self, text: str, finished: bool = False) -> None:
        if not text.strip():
            if finished:
                self._in_user_utterance = False
            return
        if not self._in_user_utterance:
            self._in_user_utterance = True
            self._utterance_text = ""
            self.user_utterances += 1
            # Only gates whose read-back already started are confirmed by this new utterance.
            # The 0.8 s margin keeps a late transcription tail of the triggering utterance from counting.
            t = time.time()
            self._armed_for_this_utterance = [g for g in self.gates.values()
                                              if g.readback_started and not g.confirmed
                                              and t - g.readback_started_at >= READBACK_MARGIN_S]
        self._utterance_text += text
        said = self._utterance_text.strip()
        for g in getattr(self, "_armed_for_this_utterance", []):
            if is_affirmative(said):
                g.confirmed = True
                g.confirmation_text = said
            elif not g.confirmed:
                g.heard_other = said
        if finished:
            self._in_user_utterance = False

    def on_user_final(self, text: str) -> None:
        """The full-text event that closes a fragmented utterance: re-judge armed gates on the final wording."""
        if self._in_user_utterance and text.strip():
            said = text.strip()
            for g in getattr(self, "_armed_for_this_utterance", []):
                if not g.confirmed and is_affirmative(said):
                    g.confirmed, g.confirmation_text = True, said
                elif not g.confirmed:
                    g.heard_other = said
        self._in_user_utterance = False

    def on_user_text(self, text: str) -> None:
        """Typed input (eval/debug): counts as a complete utterance."""
        self._in_user_utterance = False
        self.on_user_transcript(text, finished=True)

    def gate_ok(self, pending_id: str) -> tuple[bool, str]:
        g = self.gates.get(pending_id)
        if g is None:
            return False, "unknown pending_id for this session"
        if not g.readback_started:
            return False, "read the action back to the ASHA first"
        if not g.confirmed:
            if g.heard_other:
                return False, (f"what was heard after the read-back (\"{g.heard_other[:60]}\") is not a clear yes; "
                               "ask her to say haan / ho clearly")
            return False, "wait for the ASHA to confirm aloud after the read-back"
        return True, g.confirmation_text

    async def send(self, msg: dict[str, Any]) -> None:
        if self.emit:
            try:
                await self.emit(msg)
            except Exception:
                pass

    def send_threadsafe(self, msg: dict[str, Any]) -> None:
        if self.emit and self.loop:
            asyncio.run_coroutine_threadsafe(self.send(msg), self.loop)


_SESSIONS: dict[str, SessionCtx] = {}


def register(ctx: SessionCtx) -> None:
    _SESSIONS[ctx.session_id] = ctx


def unregister(session_id: str) -> None:
    _SESSIONS.pop(session_id, None)


def get(session_id: str) -> SessionCtx | None:
    return _SESSIONS.get(session_id)


def all_sessions() -> list[SessionCtx]:
    return list(_SESSIONS.values())
