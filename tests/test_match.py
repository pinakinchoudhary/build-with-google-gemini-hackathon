"""Patient name matching (no cloud calls): uses the synthetic seed register."""
from asha_tai import seed
from asha_tai.tools.field import match_score

ALL = seed.build()["patients"]
PTS = [p for p in ALL if p["asha_id"] == "asha_hi_01"]


def _rank(name, village="", pts=None):
    sc = sorted(((match_score(name, village, p), p["name"]) for p in (pts or PTS)), reverse=True)
    good = [x for x in sc if x[0] >= 0.72]
    return good


def test_full_name_beats_same_first_name():
    g = _rank("Geeta Maurya", "Devgarh")
    assert g[0][1] == "Geeta Maurya"
    assert len(g) == 1 or g[0][0] - g[1][0] > 0.12


def test_first_name_only_is_ambiguous():
    g = _rank("Sunita")
    assert len(g) >= 2 and g[0][0] - g[1][0] <= 0.12


def test_sunita_devi_rampur_found():
    g = _rank("Sunita Devi", "Rampur")
    assert g[0][1] == "Sunita Devi" and (len(g) == 1 or g[0][0] - g[1][0] > 0.12)


def test_devanagari_name():
    g = _rank("सुनीता देवी", "रामपुर")
    assert g and g[0][1] == "Sunita Devi"


def test_savitri_devi_not_confused():
    g = _rank("Savitri Devi", "Rampur")
    assert g[0][1] == "Savitri Devi" and (len(g) == 1 or g[0][0] - g[1][0] > 0.12)


def test_every_seeded_full_name_resolves():
    for p in ALL:
        reg = [x for x in ALL if x["asha_id"] == p["asha_id"]]
        g = _rank(p["name"], p["village"], reg)
        same = [x for x in reg if x["name"] == p["name"] and x["village"] == p["village"]]
        if len(same) > 1:
            continue
        assert g[0][1] == p["name"] and (len(g) == 1 or g[0][0] - g[1][0] > 0.12), (p["name"], g[:3])
