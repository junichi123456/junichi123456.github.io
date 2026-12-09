"""小敷地（外周+2m＋西／南 7m）の試験（N=5,000）。v5.2 室面積の縮小（14.10×13.65・延床 384.93）、v5.4 蓄電室の撤廃（蓄電池 3,000→410・光熱 +4.7）、v5.5 屋外 OB-1 42kWh（蓄電池 410→850・光熱 14.7→11.8・交換積立 年 36.7 万円）で期待値を更新。pytest でも `python3 finance/test_land_option.py` でも動く。"""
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
    assert abs(lo.site_dims("A-W")["area"] - 464.2026) < 1e-3
    assert abs(lo.site_dims("A-S")["area"] - 467.3526) < 1e-3
    assert abs(lo.site_dims("A-0")["area"] - 337.2226) < 1e-3
    bx, by = lo.building_dims()
    assert abs(bx - 14.59) < 1e-6 and abs(by - 14.14) < 1e-6
    h = lo.house()
    assert abs(lo.FLOOR_V52 - sum(h.floor_area(f) for f in h.floors)) < 0.01   # 定数が House と一致
    assert abs(lo.FOOT_V52 - h.building_area()) < 0.01


def test_coverage_and_far():
    for k in ("A-W", "A-S"):
        assert lo.FOOT_V52 / lo.site_dims(k)["area"] <= 0.60
    assert lo.FOOT_V52 / lo.site_dims("A-0")["area"] > 0.60
    for k in ("A-W", "A-S", "A-0"):
        assert lo.FLOOR_V52 / lo.site_dims(k)["area"] <= 2.0
    jud = {r["項目"]: r["判定"] for r in lo.legal_checks("A-0")}
    assert jud["建ぺい率"].startswith("不適合")
    assert lo.legal_checks("A-W")[0]["判定"] == "適合"


def test_building_and_land_cost():
    for key, b in (("A-W", 23061), ("A-S", 23145), ("G", 27907), ("H", 22986)):      # v5.5: 蓄電池 410→850（+440）と予備費 +22 で +462。v5.4 は 22,599／22,683／27,445／22,524。以前 v5.4: 蓄電池 3,000→410（−2,590）と予備費 −130 で −2,720。v5.2 は 25,319／25,403／30,165／25,243
        assert abs(lo.building_cost("中", key)[1] - b) <= 1, key
    for key, l_ in (("A-W", 9380), ("A-S", 9434), ("G", 47902)):
        assert abs(lo.land_side("中", key)[1] - l_) <= 1, key


def test_contingency_includes_fire_and_pv():
    it, _ = lo.building_cost("中", "A-W")
    work = it["建築工事費"] + it["太陽光"] + it["蓄電池"] + it["外構"] + it["防火設備"]
    assert it["防火設備"] > 0 and it["予備費"] == round(work * 0.05)
    assert it["太陽光"] == round(1400 * 10.2 / 37.3) == 383 and it["蓄電池"] == 850 and it["予備費"] == 895      # v5.5: OB-1 42kWh＋MC-9（v5.4 は 410・873）


def test_annual():
    assert abs(lo.REPAIR - 95.00) < 0.01 and abs(lo.INSURANCE - 27.32) < 0.01
    ap = lo.annual_path("中", "中", "A-W")
    assert abs(ap["house_tax"][0] - 232 * lo.S_FLOOR) < 1e-9
    assert abs(ap["land_tax"] - pm.land_tax_resid(lo.site_dims("A-W")["res"], pm.LAND_EVAL_UNIT["中"])) < 1e-9
    assert abs(lo.totals("中", "中", "A-W")["年額0"] - 329.6) < 0.5      # v5.5: 光熱 11.8＋交換積立 36.7。v5.4 は 295.8（光熱 14.7）、v5.2 は 291.1
    assert abs(ap["repair"] - (lo.REPAIR + 660 / 18)) < 1e-9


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
    assert t["判定"] in ("不成立", "実質不成立") and abs(t["W0"] - 2903) < 2      # v5.5: 蓄電池 +462 で W0 3,365→2,903（v5.4 は 3,365、v5.2 は 645）。判定は実質不成立のまま


def test_fire_glass():
    assert abs(lo.fire_glass("A-W") - 14.02) < 0.01
    assert abs(lo.fire_glass("A-S") - 21.37) < 0.01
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
