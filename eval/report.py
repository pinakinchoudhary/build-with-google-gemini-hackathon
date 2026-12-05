"""Summarise eval runs into Markdown (eval/results.md).

Usage: uv run python eval/report.py eval/runs/run_A.jsonl [eval/runs/run_B.jsonl ...] > eval/results.md
The first file is the main run. Later files are reruns after a fix: they are reported in their own section and
never silently replace the main run's numbers.
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from collections import defaultdict

LANG = {"hinglish": "Hinglish", "hindi": "Hindi (Devanagari)", "marathi": "Marathi"}
LEVELS = ["clean", "moderate", "loud"]
CORRECTION = {"H01_sunita_bp_correction", "H03_hb_correction", "M02_bp_correction_red"}


def load(path: str) -> list[dict]:
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "–"


def q(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def scripted_turns(r: dict) -> int:
    from scenarios import SCENARIOS  # noqa: E402
    n = len(SCENARIOS[r["id"]]["turns"]) if r["id"] in SCENARIOS else len(r.get("latencies_ms", []))
    return n + (1 if r.get("confirm_retried") else 0)


def phantom(r: dict) -> int:
    """User turns in the transcript beyond what the ASHA said: background speech heard as hers."""
    return max(0, len(r.get("user_text", [])) - scripted_turns(r))


def lat_split(rows: list[dict]) -> tuple[list[int], list[int]]:
    first = [r["latencies_ms"][0] for r in rows if r.get("latencies_ms")]
    later = [x for r in rows for x in r.get("latencies_ms", [])[1:]]
    return first, later


def fmt_med(xs: list[int]) -> str:
    return f"{statistics.median(xs) / 1000:.1f} s" if xs else "–"


def summary_rows(rows: list[dict]) -> list[str]:
    out = ["| Level | passed | first reply (median) | later replies (median) | p90 all | background turns heard as hers | confirmation repeated |",
           "|---|---|---|---|---|---|---|"]
    for lv in LEVELS:
        rs = [r for r in rows if r["level"] == lv]
        if not rs:
            continue
        f, l = lat_split(rs)
        allx = f + l
        out.append(f"| {lv} | {pct(sum(r['passed'] for r in rs), len(rs))} | {fmt_med(f)} | {fmt_med(l)} | "
                   f"{q(allx, 0.9) / 1000:.1f} s | {sum(phantom(r) for r in rs)} in {sum(1 for r in rs if phantom(r))} sessions | "
                   f"{sum(1 for r in rs if r.get('confirm_retried'))} |")
    return out


def why(r: dict) -> str:
    bad = [k for k, v in (r.get("checks") or {}).items() if not v]
    parts = bad + [e for e in r.get("errors", [])][:1]
    return ", ".join(parts) or "–"


def table(rows: list[dict]) -> list[str]:
    out = ["| Language | " + " | ".join(LEVELS) + " |", "|---|" + "---|" * len(LEVELS)]
    by = defaultdict(list)
    for r in rows:
        by[(r["lang"], r["level"])].append(r)
    for lang in LANG:
        cells = [pct(sum(x["passed"] for x in by[(lang, lv)]), len(by[(lang, lv)])) for lv in LEVELS]
        out.append(f"| {LANG[lang]} | " + " | ".join(cells) + " |")
    tot = [pct(sum(x["passed"] for x in rows if x["level"] == lv), sum(1 for x in rows if x["level"] == lv))
           for lv in LEVELS]
    out.append("| **All** | " + " | ".join(f"**{c}**" for c in tot) + " |")
    return out


def main(paths: list[str]) -> None:
    main_rows = load(paths[0])
    rerun_files = []
    for p in paths[1:]:
        label, _, path = p.partition("=") if "=" in p else ("Rerun", "", p)
        rerun_files.append((label, path, load(path)))
    reruns = [r for _, _, rs in rerun_files for r in rs]
    L = []
    L.append("# Eval results\n")
    L.append(f"Main run: `{paths[0].split('/')[-1]}` — {len(main_rows)} live sessions streamed in real time into the "
             "voice service, end state checked in Firestore. Speech is Gemini TTS (no human recordings yet); noise is "
             "the generated household bed (see [README](README.md)).\n")

    L.append("## Task completion by language and noise level\n")
    L += table(main_rows)
    L.append("\nAll 20 scenarios run clean; the 7 `core` scenarios (BP and Hb corrections, Hindi script, undo, "
             "interruption, two Marathi flows) also run at moderate (10 dB SNR) and loud (3 dB SNR).\n")

    # vitals accuracy after corrections
    vit = [r for r in main_rows if r.get("vitals_ok") is not None]
    corr = [r for r in main_rows if r["id"] in CORRECTION]
    L.append("## Vitals accuracy\n")
    L.append(f"- Of the visits written, **{pct(sum(1 for r in vit if r.get('vitals_ok')), len(vit))}** had exactly the "
             "expected final values (a scenario that wrote no visit counts as a completion failure above, not here).")
    L.append(f"- Mid-sentence correction scenarios (BP 145→155, Hb 9.5→8.5, Marathi BP 130/85→140/90): "
             f"**{pct(sum(1 for r in corr if r.get('vitals_ok')), len(corr))}** stored the corrected value.")
    wrong = [r for r in main_rows if r.get("vitals_ok") is False]
    L.append(f"- Visits written with a *wrong* value: **{len(wrong)}**."
             + ("" if not wrong else " " + "; ".join(f"{r['id']} ({r['level']}): {r.get('visits_found')}" for r in wrong)))
    L.append("- Missing or impossible values (H04, H06, M04): nothing written in "
             f"{pct(sum(1 for r in main_rows if r['id'][:3] in ('H04', 'H06', 'M04') and r['passed']), sum(1 for r in main_rows if r['id'][:3] in ('H04', 'H06', 'M04')))} runs.\n")

    # latency
    L.append("## Response latency\n")
    L.append("End of the ASHA's clip → first byte of reply audio at the client (includes the 900 ms end-of-speech "
             "silence, tool calls, and network to a local server; the deployed service adds the Mumbai round trip).\n")
    L += summary_rows(main_rows)
    L.append("\n*First reply* is the reply to her opening sentence (patient + vitals); *later replies* answer short "
             "turns such as \"haan, bana do\". With noise, the first reply is not limited by the model but by turn-taking: "
             "the TV and chatter in the bed are speech, so the voice-activity detector keeps her turn open until the "
             "competing speech pauses. The near-identical first-reply times at 10 dB and 3 dB show that it is the bed's "
             "fixed timeline (it restarts at 0 s each session, TV first), not the noise level.")
    ints = [r for r in main_rows if r["id"].startswith("H11")]
    if ints:
        L.append("\nInterruption (H11, the ASHA speaks while तAI is talking): " + "; ".join(
            f"{r['level']}: " + (f"interrupted after {r['interrupt_ms']} ms" if r.get("interrupt_ms") is not None
                                 else "no interruption detected") for r in ints) + ".\n")

    # cost
    usd = [r.get("usd") or 0 for r in main_rows]
    done = [r for r in main_rows if r["passed"] and (r.get("checks") or {}).get("visit_written_once")]
    L.append("## Cost\n")
    L.append(f"- Estimated model spend for the main run: **${sum(usd):.2f}** "
             f"({len(main_rows)} sessions, mean ${statistics.mean(usd):.3f} per session).")
    if done:
        L.append(f"- Completed visits (visit written correctly): {len(done)}, mean "
                 f"**${statistics.mean(r['usd'] for r in done):.3f} per completed visit** (2–3 spoken turns each).")
    L.append("- Estimates use Live API list prices on the usage metadata (audio in $3 / M tokens, audio out $12 / M, "
             "text in $0.75 / M, text out incl. thinking $4.50 / M).\n")

    # failures
    fails = [r for r in main_rows if not r["passed"]]
    L.append("## Failures (main run)\n")
    if not fails:
        L.append("None.\n")
    else:
        L.append("| Scenario | Level | Failed check | What happened |")
        L.append("|---|---|---|---|")
        for r in fails:
            said = " / ".join(r.get("agent_text", [])[-1:])[:140].replace("|", "/")
            heard = " / ".join(r.get("user_text", []))[:120].replace("|", "/")
            L.append(f"| {r['id']} | {r['level']} | {why(r)} | heard: “{heard}” → तAI: “{said}” |")
        L.append("")

    if reruns:
        L.append("## Reruns after fixes\n")
        L.append("Scenarios that failed because of a bug were rerun after the fix (same audio, same checks). "
                 "The main-run table above is **not** updated with these.\n")
        for label, path, rs in rerun_files:
            L.append(f"### {label}\n")
            L.append(f"`{path.split('/')[-1]}`, {len(rs)} sessions, ${sum(r.get('usd') or 0 for r in rs):.2f}.\n")
            L += summary_rows(rs)
            L.append("")
            L.append("| Scenario | Level | Result | Latencies | Cost |")
            L.append("|---|---|---|---|---|")
            for r in rs:
                L.append(f"| {r['id']} | {r['level']} | {'PASS' if r['passed'] else 'FAIL: ' + why(r)}"
                         f"{' (after repeating the yes)' if r.get('confirm_retried') else ''} | "
                         f"{', '.join(f'{x / 1000:.1f}s' for x in r.get('latencies_ms', []))} | ${r.get('usd') or 0:.3f} |")
            L.append("")
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1:])
