"""Confirm gate: only a yes after the read-back opens it. Utterances are real ASR outputs from eval runs."""
import time

import pytest

from asha_tai import session as S

YES = ["हां, बना दो।", "Haan, bana do.", "Haan, bana dijiye.", "हां, save kar dun.", "हां, सेव करो।", "हाँ, सेव कर दो।",
       "Naam bana do.", "रुको रुको, हाँ, रेफरल बना दो।", "Ruko ruko. Haan, referral bana do.", "Ho, save kara.",
       "Hn, referral bana do.", "Ho, referral kara.", "हां, सेव कर लो।", "Aai, home save kara.", "हो, रेफरल का",
       "Ise save kar lo.", "Haan, haan bana do.", "हो, सेव्ह करा.", "हो, रेफरल करा.", "हाँ, सेव कर दो।", "yes", "ठीक है",
       "हो", "Hoon, referral ka.", "हूं, बना दो",
       "Aama, save pannunga.", "Sari, confirm.", "ஆமா, சேவ் பண்ணுங்க."]
NO = ["आज की मुख्य खबरें। मौसम विभाग ने अगले दो दिन बारिश की संभावना जताई है।",
      "Arey beta, khana kha liya? Doodh garam kar do aur bartan dho dena.", "Doodh garam kar do aur bartan dho dena.",
      "लौकर दे ना।", "लवकर दे ना।", "Laukar de na.", "कल मंडी जाना है। सब्जी बहुत महंगी हो गई है इस बार।",
      "का फोन आया था, वो संडे को आएंगी शादी के लिए।", "Mausam vibhag ne agle do din barish ki sambhavna jatai hai.",
      "आई, माझी शाळेची बॅग कुठे आहे? लवकर दे ना.", "Woh galat tha, hata do.", "Te chukla, kadhun taka.",
      "BP 112/72 है।", "Nahi, mat banao.", "नहीं, अभी मत बनाओ", "नको, थांबा", "Ruko ruko.",
      "Illa, vendam.", "இல்லை, வேண்டாம்.", ""]


@pytest.mark.parametrize("t", YES)
def test_yes(t):
    assert S.is_affirmative(t), t


@pytest.mark.parametrize("t", NO)
def test_not_yes(t):
    assert not S.is_affirmative(t), t


def _ctx_with_readback():
    ctx = S.SessionCtx("s_test", "asha_hi_01")
    pid = ctx.new_gate()
    ctx.on_agent_output()
    ctx.gates[pid].readback_started_at = time.time() - 2  # read-back began 2 s ago
    return ctx, pid


def test_background_speech_does_not_open_gate():
    ctx, pid = _ctx_with_readback()
    ctx.on_user_transcript("आज की मुख्य खबरें।", True)
    ok, why = ctx.gate_ok(pid)
    assert not ok and "not a clear yes" in why
    ctx.on_user_transcript("Haan, bana do.", True)
    assert ctx.gate_ok(pid) == (True, "Haan, bana do.")


def test_yes_streamed_in_fragments():
    ctx, pid = _ctx_with_readback()
    ctx.on_user_transcript("Haan,", False)
    ctx.on_user_transcript(" bana do.", False)
    assert ctx.gate_ok(pid)[0]


def test_triggering_utterance_tail_does_not_count():
    ctx = S.SessionCtx("s_test", "asha_hi_01")
    pid = ctx.new_gate()
    ctx.on_agent_output()  # read-back just started (< 0.8 s ago)
    ctx.on_user_transcript("haan bana do", True)
    assert not ctx.gate_ok(pid)[0]


def test_final_text_can_confirm():
    ctx, pid = _ctx_with_readback()
    ctx.on_user_transcript("Naa", False)  # fragment misheard
    ctx.on_user_final("Haan, bana do.")
    assert ctx.gate_ok(pid)[0]
