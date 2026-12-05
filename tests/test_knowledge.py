"""Protocol index integrity (offline; no embedding calls)."""
import numpy as np
import pytest

from asha_tai.tools import knowledge


@pytest.mark.skipif(not knowledge.INDEX.exists(), reason="index not built")
def test_index_shape_and_norms():
    passages, mat = knowledge._index()
    assert mat.shape == (len(passages), 768)
    norms = np.linalg.norm(mat, axis=1)
    assert np.all(np.abs(norms - 1) < 0.01)
    assert all(p["page"] and p["title"] and len(p["text"]) >= 120 for p in passages)


def test_tidy():
    assert knowledge._tidy("/circle6 Advise her fi rst") == "Advise her first"
