"""v6.4 ライフライン用途別グラフの受入テスト（lifeline_sim は import しない）。"""
import csv
import hashlib
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import lifeline_graphs as LG  # noqa: E402


def _hashes():
    files = [p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += sorted((ROOT / "docs" / "lifeline").glob("v61_*.csv")) + [ROOT / "src" / "lifeline_sim.py"]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


@pytest.fixture(scope="module")
def outputs(tmp_path_factory):
    before = _hashes()
    root = tmp_path_factory.mktemp("out")
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        out = LG.write_outputs(root=root)
    yield dict(out=out, root=root, warnings=w, before=before)


@pytest.fixture(scope="module")
def inp():
    return LG.load_inputs()


@pytest.fixture(scope="module")
def fin():
    return LG.finance_inputs()


def test_font():
    from matplotlib import font_manager
    name = LG.setup_font()
    path = font_manager.findfont(name, fallback_to_default=False)
    assert Path(path).exists() and any(k in path for k in ("ipa", "gothic", "wqy", "CJK", "Noto"))


def test_no_missing_glyph_warnings(outputs):
    assert not [str(x.message) for x in outputs["warnings"] if issubclass(x.category, UserWarning) and "missing from" in str(x.message)]


def test_pngs(outputs):
    import matplotlib.image as mi
    pngs = [outputs["out"][n] for n in LG.FIG_FILES]
    assert len(pngs) == 6
    for p in pngs:
        assert p.stat().st_size > 20_000
        im = mi.imread(p)
        assert im.shape[1] >= 1600
        for y, x in ((0, 0), (0, -1), (-1, 0), (-1, -1)):
            assert im[y, x][:3].min() >= 0.97


def test_use_costs(inp):
    rows = {r["key"]: r for r in LG.use_costs(inp)}
    assert len(rows) == 14
    assert abs(sum(rows[k]["yen_year"] for k in LG.ITEM_KEYS) - sum(m["elec_yen"] for m in inp["monthly"])) <= 1
    assert abs(sum(r["yen_year"] for r in rows.values()) - inp["scenarios"]["S"]["total_yen"]) <= 2
    assert abs(rows["heat"]["yen_year"] - 81631) <= 2
    assert abs(rows["network"]["yen_year"] - 78407) <= 2
    assert rows["comm"]["yen_year"] == 81840


def test_kwh_columns(inp):
    items = {r["item"]: r for r in LG._read(ROOT / "docs" / "lifeline" / "v61_items.csv")}
    for r in LG.use_costs(inp):
        if r["utility"] == "電力":
            assert abs(r["kwh_year"] - sum(m[r["key"]] for m in inp["monthly"])) <= 0.15
            assert abs(r["kwh_year"] - items[r["key"]]["kwh_year"]) <= 0.5


def test_living_cost(inp):
    lv = LG.living_cost(inp)
    assert lv["rest_yen"] == 3_600_000 - lv["total_yen"]
    assert abs(lv["rest_yen"] / 13 - inp["scenarios"]["S"]["per13_yen"]) <= 1
    assert lv["per13_yen"] == 230541
    for s in lv["scenarios"]:
        assert abs(s["per13_calc"] - s["per13_yen"]) <= 1


def test_asset_path(fin):
    assert fin["W0"] == 63371
    p = LG.asset_path(fin)
    assert len(p) == 51
    assert abs(p[0]["spend"] - 774.20) <= 0.01
    assert abs(p[30]["cum_spend"] - 22979.85) <= 0.05
    assert abs(p[30]["w_r0"] - 40391) <= 1 and abs(p[50]["w_r0"] - 25104) <= 1
    for r in p[:50]:
        assert abs(r["lifeline"] + r["d0_rest"] - 360) < 1e-9


def test_solve_rate(fin):
    mc = fin["mc"][4.0]
    rm, rp = LG.solve_rate(fin, mc["median"]), LG.solve_rate(fin, mc["p10"])
    assert abs(LG._balance(fin, rm)[-1] - 73896.02) <= 1
    assert abs(LG._balance(fin, rp)[-1] - 22088.58) <= 1
    assert rp < rm


def test_csv_roundtrip(outputs, inp, fin):
    rows = {r["key"]: r for r in LG.use_costs(inp)}
    with open(outputs["out"]["use_cost"], encoding="utf-8") as f:
        got = list(csv.DictReader(f))
    assert len(got) == 14
    for g in got:
        assert abs(float(g["yen_year"]) - rows[g["key"]]["yen_year"]) <= 0.5
    path = LG.asset_path(fin)
    with open(outputs["out"]["asset_path"], encoding="utf-8") as f:
        got = list(csv.DictReader(f))
    assert len(got) == 51
    for g, r in zip(got, path):
        assert abs(float(g["cum_spend"]) - r["cum_spend"]) <= 0.01
        assert abs(float(g["w_rmed"]) - r["w_rmed"]) <= 0.01
    assert got[50]["spend"] == ""


def test_md(outputs):
    md = outputs["out"]["md"].read_text(encoding="utf-8")
    for n in LG.FIG_FILES:
        assert f"lifeline/graphs/{n}" in md
        assert (outputs["root"] / "docs" / "lifeline" / "graphs" / n).exists()
    assert "230,541" in md and "602,965" in md


def test_protected_files_unchanged(outputs):
    assert _hashes() == outputs["before"]
