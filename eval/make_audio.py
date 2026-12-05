"""Generate eval audio: one 16 kHz mono PCM16 WAV per scenario turn (Gemini TTS), plus a household noise bed.

Real recordings take precedence: put eval/audio/real/<scenario_id>_<turn>.wav (any rate, mono) and the runner
uses it instead of eval/audio/generated/<scenario_id>_<turn>.wav.

TTS model: gemini-2.5-flash-tts in us-central1 (Gemini TTS is not served in asia-south1; only used offline here).
Usage: uv run python eval/make_audio.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import wave

import numpy as np
from google import genai
from google.genai import types

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from scenarios import S  # noqa: E402

GEN = ROOT / "audio" / "generated"
GEN.mkdir(parents=True, exist_ok=True)
SR = 16000
TTS_MODEL = os.environ.get("TTS_MODEL", "gemini-2.5-flash-tts")
client = genai.Client(enterprise=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="us-central1")

STYLE = {
    "hinglish": "Speak as a rural ASHA health worker in Uttar Pradesh, natural Hinglish, normal conversational pace. "
                "Where there is '...', pause briefly as if correcting yourself:",
    "hindi": "Speak as a rural ASHA health worker in Uttar Pradesh, natural Hindi, normal conversational pace:",
    "marathi": "Speak as a rural ASHA health worker in Pune district, natural Marathi, normal conversational pace. "
               "Where there is '...', pause briefly as if correcting yourself:",
}
VOICE = {"hinglish": "Kore", "hindi": "Kore", "marathi": "Leda"}


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst:
        return x
    n = int(len(x) * dst / src)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def write_wav(path: pathlib.Path, x: np.ndarray, sr: int = SR) -> None:
    pcm = np.clip(x, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((pcm * 32767).astype("<i2").tobytes())


def tts(text: str, style: str, voice: str) -> np.ndarray:
    r = client.models.generate_content(
        model=TTS_MODEL, contents=f"{style} {text}".strip(),
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)))))
    part = r.candidates[0].content.parts[0].inline_data
    rate = int(part.mime_type.split("rate=")[1].split(";")[0]) if "rate=" in part.mime_type else 24000
    x = np.frombuffer(part.data, dtype="<i2").astype(np.float32) / 32768
    return resample(x, rate, SR)


def _norm(t: str) -> str:
    import re
    return re.sub(r"[^\w]+", "", t.lower())


def transcribe(x: np.ndarray) -> str:
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    c = genai.Client(enterprise=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="asia-south1")
    r = c.models.generate_content(model="gemini-3.5-flash", contents=[
        types.Part.from_bytes(data=buf.getvalue(), mime_type="audio/wav"),
        "Transcribe verbatim in the script used by the speaker (Devanagari for Hindi/Marathi words, Latin for English words and digits as digits). Output only the transcript."])
    return (r.text or "").strip()


def clean_tts(text: str, voice: str, tries: int = 4) -> tuple[np.ndarray, str, float]:
    """Plain-text TTS (style prompts leaked into the audio), verified by transcription; retried on mismatch."""
    import difflib
    best = (None, "", 0.0)
    for _ in range(tries):
        x = tts(text, "", voice)
        heard = transcribe(x)
        a, b = _norm(text), _norm(heard)
        ratio = difflib.SequenceMatcher(None, a, b).ratio()
        # length check catches repeated phrases; ratio is script-sensitive, so also accept close lengths
        if best[0] is None or ratio > best[2]:
            best = (x, heard, ratio)
        if 0.6 <= len(b) / max(1, len(a)) <= 1.5:  # script differs (Latin vs Devanagari); length catches repeats
            return x, heard, ratio
    return best


def make_clips() -> int:
    n = 0
    log = (GEN / "clips_verification.tsv").open("a", encoding="utf-8")
    for s in S:
        for i, text in enumerate(s["turns"]):
            out = GEN / f"{s['id']}_{i}.wav"
            if out.exists():
                continue
            x, heard, ratio = clean_tts(text, VOICE[s["lang"]])
            log.write(f"{out.name}\t{ratio:.2f}\t{text}\t{heard}\n"); log.flush()
            x = np.concatenate([np.zeros(int(0.2 * SR), np.float32), x, np.zeros(int(0.3 * SR), np.float32)])
            write_wav(out, x * (0.6 / max(1e-6, np.abs(x).max())))
            n += 1
            print("clip", out.name, f"{len(x) / SR:.1f}s")
    return n


# ----------------------------------------------------------------- household noise (all generated here)
def make_noise(seconds: int = 90) -> None:
    out = GEN / "noise_household.wav"
    if out.exists():
        return
    rng = np.random.default_rng(7)
    n = seconds * SR
    t = np.arange(n) / SR
    # 1) fan: brown noise + 50 Hz hum
    brown = np.cumsum(rng.standard_normal(n)).astype(np.float32)
    brown -= np.convolve(brown, np.ones(4000) / 4000, mode="same")
    fan = brown / (np.abs(brown).max() + 1e-6) * 0.5 + 0.08 * np.sin(2 * np.pi * 50 * t)
    # 2) people talking: 4 TTS voices of unrelated household chatter, overlapped at random offsets
    chatter = [("Arre beta, khana kha liya? Doodh garam kar do, aur bartan dho dena.", "Puck"),
               ("Kal mandi jaana hai, sabzi bahut mehngi ho gayi hai is baar.", "Charon"),
               ("आई, माझी शाळेची बॅग कुठे आहे? लवकर दे ना.", "Aoede"),
               ("Bhaiya ka phone aaya tha, woh Sunday ko aayenge shaadi ke liye.", "Fenrir")]
    babble = np.zeros(n, np.float32)
    for text, voice in chatter:
        x = tts(text, "Say casually, like people chatting in the next room:", voice)
        for start in rng.integers(0, n - len(x), 3):
            babble[start:start + len(x)] += x * 0.6
    # 3) TV: a news-like voice plus a simple music bed
    tvv = tts("Aaj ki mukhya khabarein. Mausam vibhag ne agle do din barish ki sambhavna jatayi hai.", "Read like a TV news anchor:", "Orus")
    tv = np.zeros(n, np.float32)
    for start in range(0, n - len(tvv), len(tvv) + SR * 4):
        tv[start:start + len(tvv)] += tvv
    tv += 0.15 * (np.sin(2 * np.pi * 220 * t) * np.sin(2 * np.pi * 0.5 * t) + 0.5 * np.sin(2 * np.pi * 330 * t))
    # 4) utensils: random metallic clinks (decaying high sines)
    ut = np.zeros(n, np.float32)
    for start in rng.integers(0, n - SR, 40):
        f = rng.uniform(1800, 4200); d = np.arange(int(0.25 * SR)) / SR
        ut[start:start + len(d)] += np.sin(2 * np.pi * f * d) * np.exp(-d * 25) * rng.uniform(0.3, 0.8)
    # 5) pressure-cooker whistle: ~2.5 s warbling tone every ~25 s
    ck = np.zeros(n, np.float32)
    for start in range(int(12 * SR), n - 3 * SR, 25 * SR):
        d = np.arange(int(2.5 * SR)) / SR
        f = 2600 + 120 * np.sin(2 * np.pi * 6 * d)
        ck[start:start + len(d)] += 0.6 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.minimum(1, d * 4) * np.minimum(1, (2.5 - d) * 4)

    def norm(x):
        return x / (np.sqrt(np.mean(x ** 2)) + 1e-9)
    bed = 0.8 * norm(babble) + 0.7 * norm(tv) + 0.5 * norm(fan) + 0.4 * norm(ut) + 0.35 * norm(ck)
    bed = bed / (np.abs(bed).max() + 1e-9) * 0.9
    write_wav(out, bed)
    print("noise bed", out.name, f"{seconds}s")


if __name__ == "__main__":
    n_turns = sum(len(s["turns"]) for s in S)
    print(f"TTS calls needed: up to {n_turns} clips + 6 noise voices (Gemini TTS, est. < $0.10)")
    make_clips()
    make_noise()
    print("done")
