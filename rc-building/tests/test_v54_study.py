"""v5.4 蓄電室なしの外形スタディ（study/v54.py）の受け入れ検査。全探索（約 300 秒）は呼ばない。"""
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study"))
import v54  # noqa: E402

# spec_v54 §5.2（X② ±1・延床 ±0.01）
EXPECT = {
    "P1": (348.34, (29665, 29967)), "P1′": (347.40, (29585, 29941)), "P2": (351.78, (29768, 30110)),
    "P2′": (351.78, (29768, 30110)), "P3′": (356.70, (30073, 30439)),
}


@pytest.fixture(scope="module")
def res():
    return v54.run_all()


def test_floor_and_cost(res):
    rows, base = res
    for k, (fl, (xw, xs)) in EXPECT.items():
        mt = rows[k]["mt"]
        assert not mt["R"], k
        assert abs(mt["floor"] - fl) <= 0.01, k
        assert abs(mt["XW"] - xw) <= 1 and abs(mt["XS"] - xs) <= 1, k
        assert max(mt["ecc"]) <= 0.13 and mt["ua"] < 0.26, k
    assert abs(base["XW"] - 31979) <= 1 and abs(base["XS"] - 32117) <= 1


def test_p4_unassemblable(res):
    rows, _ = res
    assert "rej" in rows["P4"] and "mt" not in rows["P4"]
    assert abs(rows["P4ref"]["mt"]["floor"] - 365.76) <= 0.01


def test_md_and_pngs_idempotent():
    def sig():
        fs = [ROOT / "docs/study/v54_nobattery.md"] + sorted((ROOT / "docs/study").glob("v54_P?_?F.png"))
        return [hashlib.sha256(f.read_bytes()).hexdigest() for f in fs]
    subprocess.run([sys.executable, str(ROOT / "study/v54.py")], check=True, capture_output=True, cwd=ROOT)
    a = sig()
    subprocess.run([sys.executable, str(ROOT / "study/v54.py")], check=True, capture_output=True, cwd=ROOT)
    assert a == sig()
    pngs = sorted((ROOT / "docs/study").glob("v54_P?_?F.png"))
    assert len(pngs) == 6 and all(p.stat().st_size >= 10_000 for p in pngs)


def test_v53_outputs_untouched():
    r = subprocess.run(["git", "diff", "--stat", "--", "docs/study/v53_patterns.md"] + [f"docs/study/v53_P{i}_{f}.png" for i in range(1, 5) for f in ("1F", "2F")],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == ""
