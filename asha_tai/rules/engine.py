"""Deterministic danger-sign triage. Plain Python over a YAML rules file; no model calls.

The model never supplies or overrides the level: prepare_visit calls evaluate() and the
level it returns is what commit_action stores.
"""
from __future__ import annotations

import functools
import pathlib
from dataclasses import dataclass, field
from typing import Any

import yaml

RULES_PATH = pathlib.Path(__file__).with_name("danger_signs.yaml")
LEVEL_ORDER = {"GREEN": 0, "YELLOW": 1, "RED": 2}


@dataclass
class TriageResult:
    status: str  # "ok" | "needs_clarification"
    level: str | None  # RED / YELLOW / GREEN; None when needs_clarification
    fired: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    out_of_range: list[dict[str, Any]] = field(default_factory=list)
    unknown_symptoms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "level": self.level,
            "rules_fired": self.fired,
            "missing": self.missing,
            "out_of_range": self.out_of_range,
            "unknown_symptoms": self.unknown_symptoms,
        }


@functools.lru_cache(maxsize=4)
def load_rules(path: str | None = None) -> dict[str, Any]:
    with open(path or RULES_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    _validate(data)
    return data


def _validate(data: dict[str, Any]) -> None:
    sources = data.get("sources", {})
    seen = set()
    for r in data["rules"]:
        rid = r["id"]
        if rid in seen:
            raise ValueError(f"duplicate rule id {rid}")
        seen.add(rid)
        if r["level"] not in LEVEL_ORDER:
            raise ValueError(f"{rid}: bad level {r['level']}")
        src = r.get("source") or {}
        if src.get("doc") not in sources or not src.get("page"):
            raise ValueError(f"{rid}: every rule must cite a known source doc and page")
        for lang in ("en", "hi", "mr"):
            if not r.get("explain", {}).get(lang):
                raise ValueError(f"{rid}: missing explanation in {lang}")
        _check_cond(r["when"], data, rid)


def _check_cond(c: dict[str, Any], data: dict[str, Any], rid: str) -> None:
    known_symptoms = set(data["symptoms"].keys())
    if "any" in c or "all" in c:
        for sub in c.get("any", c.get("all")):
            _check_cond(sub, data, rid)
    elif "symptom" in c:
        if c["symptom"] not in known_symptoms:
            raise ValueError(f"{rid}: unknown symptom {c['symptom']}")
    elif "vital" in c:
        if c["vital"] not in data["vitals"]:
            raise ValueError(f"{rid}: unknown vital {c['vital']}")
        if not any(op in c for op in ("gte", "gt", "lte", "lt")):
            raise ValueError(f"{rid}: vital condition needs an operator")
    elif "flag" in c:
        pass
    else:
        raise ValueError(f"{rid}: unknown condition {c}")


def _holds(c: dict[str, Any], vitals: dict[str, float], symptoms: set[str], flags: set[str]) -> bool:
    if "any" in c:
        return any(_holds(s, vitals, symptoms, flags) for s in c["any"])
    if "all" in c:
        return all(_holds(s, vitals, symptoms, flags) for s in c["all"])
    if "symptom" in c:
        return c["symptom"] in symptoms
    if "flag" in c:
        return c["flag"] in flags
    v = vitals.get(c["vital"])
    if v is None:
        return False
    if "gte" in c and not v >= c["gte"]:
        return False
    if "gt" in c and not v > c["gt"]:
        return False
    if "lte" in c and not v <= c["lte"]:
        return False
    if "lt" in c and not v < c["lt"]:
        return False
    return True


def validate_vitals(vitals: dict[str, Any], rules: dict[str, Any] | None = None) -> tuple[dict[str, float], list[str], list[dict]]:
    """Coerce to numbers; return (clean, missing_required, out_of_range)."""
    rules = rules or load_rules()
    clean: dict[str, float] = {}
    out: list[dict] = []
    for name, spec in rules["vitals"].items():
        raw = vitals.get(name)
        if raw is None or raw == "":
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            out.append({"vital": name, "value": raw, "reason": "not a number"})
            continue
        lo, hi = spec["plausible"]
        if not lo <= val <= hi:
            out.append({"vital": name, "value": val, "reason": f"outside plausible range {lo}-{hi}"})
            continue
        clean[name] = val
    if "bp_systolic" in clean and "bp_diastolic" in clean and clean["bp_diastolic"] >= clean["bp_systolic"]:
        out.append({"vital": "bp", "value": f"{clean['bp_systolic']:g}/{clean['bp_diastolic']:g}",
                    "reason": "diastolic must be lower than systolic"})
        clean.pop("bp_systolic"); clean.pop("bp_diastolic")
    missing = [v for v in rules["required_vitals"] if v not in clean and not any(o["vital"] in (v, "bp") for o in out)]
    return clean, missing, out


def evaluate(vitals: dict[str, Any], symptoms: list[str] | None = None, flags: list[str] | None = None,
             rules: dict[str, Any] | None = None) -> TriageResult:
    """vitals: today's measured values merged with any carried-forward history the caller chooses
    (e.g. last Hb); symptoms: canonical codes; flags: patient flags such as 'trend_bp_rising'."""
    rules = rules or load_rules()
    clean, missing, out = validate_vitals(vitals, rules)
    known = set(rules["symptoms"].keys())
    syms = {s for s in (symptoms or []) if s in known}
    unknown = [s for s in (symptoms or []) if s not in known]
    if missing or out:
        # A missing or implausible required vital never yields GREEN.
        return TriageResult("needs_clarification", None, [], missing, out, unknown)
    fired = []
    for r in rules["rules"]:
        if _holds(r["when"], clean, syms, set(flags or [])):
            src = rules["sources"][r["source"]["doc"]]
            fired.append({
                "id": r["id"],
                "level": r["level"],
                "explain": r["explain"],
                "source": {"doc": r["source"]["doc"], "title": src["title"], "page": r["source"]["page"],
                           "quote": r["source"].get("quote", "")},
            })
    level = max((f["level"] for f in fired), key=LEVEL_ORDER.get, default="GREEN")
    fired.sort(key=lambda f: -LEVEL_ORDER[f["level"]])
    return TriageResult("ok", level, fired, [], [], unknown)


def symptom_vocabulary() -> dict[str, dict[str, str]]:
    return load_rules()["symptoms"]
