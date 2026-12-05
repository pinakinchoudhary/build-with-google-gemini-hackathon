"""Build the protocol passage index used by search_protocols (P1).

Reads the text-layer PDFs in data/protocols/, splits each page into ~900-character passages, embeds them with
gemini-embedding-001 (768 dims, RETRIEVAL_DOCUMENT) and writes data/index/protocols.json (passages + float16
vectors, base64). The index ships inside the container: retrieval has no always-on database and no idle cost.

ASHA Module 6/7 are scanned (no text layer) and are not indexed; their pages are cited by the rules file only.
Usage: uv run python -I scripts/build_protocol_index.py
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import re
import time

import numpy as np
from google import genai
from google.genai import types
from pypdf import PdfReader

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS = [
    # file, short title, printed-page offset (printed = physical - offset), or None if no printed numbers
    ("mohfw_sba_guidelines_anc_skilled_attendance_2010.pdf",
     "MoHFW Guidelines for Antenatal Care and Skilled Attendance at Birth (2010)", 13),
    ("asha_induction_module_english.pdf", "NHM Induction Training Module for ASHAs", 2),
    ("mcp_card_english_nhm.pdf", "Mother and Child Protection Card (MoHFW/NHM)", None),
    ("jssk_dietary_norms_operational_guidelines_2018.pdf", "JSSK Dietary Norms Operational Guidelines (MoHFW 2018)", 10),
    ("pib_pmmvy_backgrounder_2025-08-24.pdf", "PIB backgrounder: PMMVY (Aug 2025)", None),
]
OUT = ROOT / "data" / "index" / "protocols.json"


def clean(t: str) -> str:
    t = t.replace("­", "")
    t = re.sub(r"(?<=\w) (?=(?:e|i|ft|fi|fl|ff)\b)", "", t)  # pypdf ligature splits ("aft er")
    return re.sub(r"\s+", " ", t).strip()


def passages() -> list[dict]:
    out = []
    for fname, title, offset in DOCS:
        path = ROOT / "data" / "protocols" / fname
        if not path.exists():
            print("missing", fname); continue
        reader = PdfReader(str(path))
        for i, page in enumerate(reader.pages, start=1):
            try:
                text = clean(page.extract_text() or "")
            except Exception as e:  # malformed content streams in some govt PDFs
                print("skip", fname, "page", i, type(e).__name__); continue
            if len(text) < 120:
                continue
            printed = (i - offset) if offset is not None and i - offset > 0 else None
            label = f"p. {printed} (PDF p. {i})" if printed else f"PDF p. {i}"
            for k in range(0, len(text), 800):
                chunk = text[k:k + 950]
                if len(chunk) < 120:
                    continue
                out.append({"doc": fname, "title": title, "page": label, "text": chunk})
    return out


def main() -> None:
    ps = passages()
    print(f"{len(ps)} passages")
    client = genai.Client(enterprise=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="asia-south1")
    vecs = []
    for n, p in enumerate(ps):
        for attempt in range(4):
            try:
                r = client.models.embed_content(model="gemini-embedding-001", contents=[p["text"]],
                                                config=types.EmbedContentConfig(output_dimensionality=768,
                                                                                task_type="RETRIEVAL_DOCUMENT",
                                                                                title=p["title"]))
                v = np.array(r.embeddings[0].values, dtype=np.float32)
                vecs.append(v / (np.linalg.norm(v) + 1e-9))
                break
            except Exception as e:
                print("retry", n, str(e)[:80]); time.sleep(2 * (attempt + 1))
        else:
            raise SystemExit("embedding failed")
        if n % 100 == 0:
            print("embedded", n)
    mat = np.stack(vecs).astype(np.float16)
    OUT.write_text(json.dumps({"model": "gemini-embedding-001", "dims": 768, "passages": ps,
                               "vectors_f16_b64": base64.b64encode(mat.tobytes()).decode()}, ensure_ascii=False))
    print("wrote", OUT, f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
