"""小敷地（外周+2m＋西／南 7m）の試験（N=5,000）。pytest でも `python3 finance/test_land_option.py` でも動く。"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import land_option as lo  # noqa: E402
import portfolio_mc as pm  # noqa: E402

N = 5000
Z = pm.get_shocks(N, pm.SEED, "normal")


def dep50(t, mu=0.04, rule="R3", k=0, b=0.4):
    p = lo.sim_params(t, mu, rule, k, b)
    return float(np.mean(pm.simulate(p, Z)["depl_year"] <= 50) * 100)


def test_site_dims():
    assert abs(lo.site_dims("A-W")["area"] - 506.8216) < 1e-3
    assert abs(lo.site_dims("A-S")["area"] - 517.6716) < 1e-3
    assert abs(lo.site_dims("A-0")["area"] - 376.3416) < 1e-3
    bx, by = lo.building_dims()
    assert abs(bx - 16.19) < 1e-6 and abs(by - 14.64) < 1e-6
    h = lo.house()
    assert abs(lo.FLOOR_V50 - sum(h.floor_area(f) for f in h.floors)) < 0.01   # 定数が House と一致
    assert abs(lo.FOOT_V50 - h.building_area()) < 0.01


def test_coverage_and_far():
    for k in ("A-W", "A-S"):
        assert lo.FOOT_V50 / lo.site_dims(k)["area"] <= 0.60
    assert lo.FOOT_V50 / lo.site_dims("A-0")["area"] > 0.60
    for k in ("A-W", "A-S", "A-0"):
        assert lo.FLOOR_V50 / lo.site_dims(k)["area"] <= 2.0
    jud = {r["項目"]: r["判定"] for r in lo.legal_checks("A-0")}
    assert jud["建ぺい率"].startswith("不適合")
    assert lo.legal_checks("A-W")[0]["判定"] == "適合"


def test_building_and_land_cost():
    for key, b in (("A-W", 28248), ("A-S", 28346), ("G", 33004), ("H", 28084)):
        assert abs(lo.building_cost("中", key)[1] - b) <= 1, key
    for key, l_ in (("A-W", 10168), ("A-S", 10352), ("G", 47972)):
        assert abs(lo.land_side("中", key)[1] - l_) <= 1, key


def test_contingency_includes_fire_and_pv():
    it, _ = lo.building_cost("中", "A-W")
    work = it["建築工事費"] + it["太陽光"] + it["蓄電池"] + it["外構"] + it["防火設備"]
    assert it["防火設備"] > 0 and it["予備費"] == round(work * 0.05)
    assert it["太陽光"] == round(1400 * 10.2 / 37.3) == 383


def test_annual():
    assert abs(lo.REPAIR - 109.66) < 0.01 and abs(lo.INSURANCE - 28.94) < 0.01
    ap = lo.annual_path("中", "中", "A-W")
    assert abs(ap["house_tax"][0] - 232 * lo.S_FLOOR) < 1e-9
    assert abs(ap["land_tax"] - pm.land_tax_resid(lo.site_dims("A-W")["res"], pm.LAND_EVAL_UNIT["中"])) < 1e-9
    assert abs(lo.totals("中", "中", "A-W")["年額0"] - 331.0) < 0.5


def test_lumps_equivalence():
    """旧主表の 中×中（prop_tax=True）と、同じ固都税経路を lumps で渡した結果が完全一致する。"""
    base = dict(case="中", land_case="中", w0=50000.0, nisa=1800.0, mu=0.04, rule="R3", buffer_years=0, bond_w=0.4)
    a = pm.simulate(dict(base, prop_tax=True), Z)
    path = pm.property_tax_path("中", pm.T_YEARS, "中", pm.LAND_RES_AREA)
    b = pm.simulate(dict(base, prop_tax=False, lumps={i: float(v) for i, v in enumerate(path)}), Z)
    assert np.array_equal(a["depl_year"], b["depl_year"])


def test_monotonic():
    t = {lc: lo.totals("中", lc, "A-W") for lc in ("低", "中", "高")}
    assert t["低"]["X"] <= t["中"]["X"] <= t["高"]["X"]
    d = [dep50(t[lc]) for lc in ("低", "中", "高")]
    assert d[0] <= d[1] <= d[2]
    assert d[1] < 10.0


def test_infeasible():
    t = lo.totals("中", "高", "G")
    assert t["W0"] < 0 and t["判定"] == "不成立"


def test_fire_glass():
    assert abs(lo.fire_glass("A-W") - 14.28) < 0.01
    assert abs(lo.fire_glass("A-S") - 21.63) < 0.01
    assert lo.fire_glass("G") == 0.0


def test_daylight():
    for k in ("A-W", "A-S"):
        assert all(d["ok"] for d in lo.daylight_check(k, "準工業")), k
        bad = {d["room"] for d in lo.daylight_check(k, "住居系") if not d["ok"]}
        assert bad == {"居室1", "主寝室"}, (k, bad)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
