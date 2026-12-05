"""Every rule, including boundaries (139/89 vs 140/90; Hb 7.0 vs 6.9)."""
import pytest

from asha_tai.rules import engine

OK_BP = {"bp_systolic": 110, "bp_diastolic": 70}


def lvl(vitals=None, symptoms=None, flags=None):
    return engine.evaluate({**OK_BP, **(vitals or {})}, symptoms or [], flags or [])


def ids(r):
    return {f["id"] for f in r.fired}


def test_rules_file_validates_and_every_rule_has_source():
    data = engine.load_rules()
    for r in data["rules"]:
        assert r["source"]["doc"] in data["sources"] and r["source"]["page"]


def test_green_when_normal():
    r = lvl()
    assert r.status == "ok" and r.level == "GREEN" and r.fired == []


# --- BP boundaries
@pytest.mark.parametrize("s,d,level", [(139, 89, "GREEN"), (140, 89, "RED"), (139, 90, "RED"), (140, 90, "RED")])
def test_bp_140_90_boundary(s, d, level):
    r = lvl({"bp_systolic": s, "bp_diastolic": d})
    assert r.level == level
    assert ("R-BP-140-90" in ids(r)) == (level == "RED")


@pytest.mark.parametrize("d,fires", [(110, False), (111, True)])
def test_diastolic_above_110(d, fires):
    r = lvl({"bp_systolic": 170, "bp_diastolic": d})
    assert ("R-DBP-110" in ids(r)) == fires and r.level == "RED"


# --- Hb boundaries
@pytest.mark.parametrize("hb,level,rule", [(6.9, "RED", "R-HB-LT7"), (7.0, "YELLOW", "Y-HB-7-11"),
                                           (10.9, "YELLOW", "Y-HB-7-11"), (11.0, "GREEN", None)])
def test_hb_boundaries(hb, level, rule):
    r = lvl({"hb": hb})
    assert r.level == level
    if rule:
        assert rule in ids(r)
    assert ("R-HB-LT7" in ids(r)) == (hb < 7)


@pytest.mark.parametrize("t,level", [(38.0, "GREEN"), (38.1, "RED")])
def test_temperature_boundary(t, level):
    assert lvl({"temperature_c": t}).level == level


# --- symptom rules
@pytest.mark.parametrize("sym,rule", [
    ("convulsions", "R-CONVULSIONS"), ("vaginal_bleeding", "R-BLEEDING"),
    ("reduced_fetal_movement", "R-FETAL-MOVEMENT"), ("severe_abdominal_pain", "R-ABDO-PAIN"),
    ("leaking_fluid", "R-WATER-BREAK"), ("swelling_face_hands", "R-FACE-HAND-SWELLING"),
    ("breathlessness_at_rest", "R-BREATHLESS"),
])
def test_red_symptoms(sym, rule):
    r = lvl(symptoms=[sym])
    assert r.level == "RED" and rule in ids(r)


@pytest.mark.parametrize("sym,rule", [("fever", "Y-FEVER"), ("painful_urination", "Y-URINE-BURNING")])
def test_yellow_symptoms(sym, rule):
    r = lvl(symptoms=[sym])
    assert r.level == "YELLOW" and rule in ids(r)


@pytest.mark.parametrize("sym", ["swelling_feet", "headache", "fatigue", "vomiting", "severe_headache", "blurred_vision"])
def test_symptoms_without_a_sourced_rule_alone_stay_green(sym):
    assert lvl(symptoms=[sym]).level == "GREEN"


def test_pre_eclampsia_needs_high_bp_and_a_sign():
    assert "R-PE-SIGNS" not in ids(lvl(symptoms=["severe_headache"]))
    assert "R-PE-SIGNS" not in ids(lvl({"bp_systolic": 150, "bp_diastolic": 95}))
    assert "R-PE-SIGNS" in ids(lvl({"bp_systolic": 150, "bp_diastolic": 95}, ["severe_headache"]))
    assert "R-PE-SIGNS" in ids(lvl({"bp_systolic": 130, "bp_diastolic": 90}, ["blurred_vision"]))


@pytest.mark.parametrize("flag,rule", [("age_under_19", "Y-AGE"), ("age_over_40", "Y-AGE"),
                                       ("three_or_more_children", "Y-PARITY")])
def test_flag_rules(flag, rule):
    r = lvl(flags=[flag])
    assert r.level == "YELLOW" and rule in ids(r)


# --- the demo case
def test_sunita_demo_case():
    r = engine.evaluate({"bp_systolic": 155, "bp_diastolic": 100, "hb": 6.5}, ["severe_headache", "swelling_feet"])
    assert r.level == "RED"
    assert {"R-BP-140-90", "R-PE-SIGNS", "R-HB-LT7"} <= ids(r)
    assert r.fired[0]["source"]["page"]


def test_red_beats_yellow():
    assert lvl({"hb": 9.0}, ["convulsions"]).level == "RED"


# --- missing / implausible never GREEN
def test_missing_bp_needs_clarification():
    r = engine.evaluate({"hb": 11.5}, [])
    assert r.status == "needs_clarification" and r.level is None
    assert set(r.missing) == {"bp_systolic", "bp_diastolic"}


def test_missing_only_diastolic():
    r = engine.evaluate({"bp_systolic": 120}, [])
    assert r.status == "needs_clarification" and r.missing == ["bp_diastolic"]


def test_missing_bp_never_green_even_with_red_symptom():
    assert engine.evaluate({}, ["convulsions"]).status == "needs_clarification"


@pytest.mark.parametrize("s,d", [(59, 40), (261, 100), (120, 20), (120, 161)])
def test_out_of_range_bp(s, d):
    r = engine.evaluate({"bp_systolic": s, "bp_diastolic": d}, [])
    assert r.status == "needs_clarification" and r.out_of_range


def test_diastolic_not_below_systolic():
    r = engine.evaluate({"bp_systolic": 90, "bp_diastolic": 100}, [])
    assert r.status == "needs_clarification"


def test_implausible_hb():
    assert engine.evaluate({**OK_BP, "hb": 65}, []).status == "needs_clarification"


def test_unknown_symptom_is_reported_not_used():
    r = lvl(symptoms=["made_up"])
    assert r.level == "GREEN" and r.unknown_symptoms == ["made_up"]


def test_bad_rules_file_rejected(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("sources: {}\nrequired_vitals: []\nvitals: {}\nsymptoms: {}\nrules:\n"
                 "  - {id: X, level: RED, when: {symptom: a}, explain: {en: a, hi: a, mr: a}, source: {doc: nope, page: 1}}\n")
    with pytest.raises(ValueError):
        engine.load_rules(str(p))


# --- schemes (deterministic)
def _p(**kw):
    base = {"category": "anc", "gravida": 1, "state": "Uttar Pradesh", "mcp_card_no": "X", "bank_account_linked": True,
            "scheme_status": {"JSY": "eligible", "PMMVY": "eligible", "JSSK": "eligible"}}
    base.update(kw)
    return base


def test_sunita_schemes_total_6400():
    from asha_tai.tools.schemes import evaluate
    r = evaluate(_p())
    assert r["schemes"]["PMMVY"]["amount_inr"] == 5000 and r["schemes"]["JSY"]["amount_inr"] == 1400
    assert r["total_cash_inr"] == 6400 and r["documents_missing"] == []


def test_jsy_hps_amount_and_third_child_pmmvy():
    from asha_tai.tools.schemes import evaluate
    r = evaluate(_p(state="Maharashtra", gravida=3))
    assert r["schemes"]["JSY"]["amount_inr"] == 700 and r["schemes"]["PMMVY"]["eligible"] is False


def test_second_child_pmmvy_conditional_not_counted():
    from asha_tai.tools.schemes import evaluate
    r = evaluate(_p(gravida=2))
    assert r["schemes"]["PMMVY"]["eligible"] == "conditional" and r["total_cash_inr"] == 1400


def test_missing_bank_account_flagged():
    from asha_tai.tools.schemes import evaluate
    assert evaluate(_p(bank_account_linked=False))["documents_missing"] == ["Aadhaar-linked bank account"]
