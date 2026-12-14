"""v7.2 債券比率の全探索の試験（python3 -m pytest finance/test_allocation_v72.py -q）。"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import allocation_v72 as av  # noqa: E402
import household_v71 as hv  # noqa: E402
import land_option as lo  # noqa: E402
import portfolio_mc as pm  # noqa: E402

N_SMALL = 5000


# ---------------------------------------------------------------- 1 格子
def test_grid():
    assert len(av.BONDS) == 21 and av.BONDS[0] == 0.0 and av.BONDS[-1] == 1.0
    assert 0.35 in av.BONDS and 0.4 in av.BONDS and 0.2 in av.BONDS
    assert all(abs(b - a - 0.05) < 1e-9 for a, b in zip(av.BONDS, av.BONDS[1:]))
    assert len(av.configs("MAIN")) == 189 and len(av.configs("RULE")) == 567
    assert len(av.configs("REB")) == 567 and len(av.configs("OLD")) == 63 and len(av.configs("all")) == 1386
    c = av.configs("MAIN")
    assert [(x["path"], x["mu"], x["b"]) for x in c[:3]] == [("楽観", 0.03, 0.0), ("楽観", 0.03, 0.05), ("楽観", 0.03, 0.1)]
    assert c[21]["mu"] == 0.04 and c[63]["path"] == "中"
    r = av.configs("RULE")
    assert [x["rule"] for x in r[::189]] == ["R0", "R1", "R2"]
    e = av.configs("REB")
    assert [(x["reb"], x["band"]) for x in e[::189]] == [("none", 0.05), ("both", 0.05), ("both", 0.0)]


# ---------------------------------------------------------------- 2 指標
def test_metrics_synthetic():
    path = np.zeros((4, 51))
    path[0, :5] = [100, 50, 100, 25, 80]
    path[0, 5:] = 80
    path[1] = np.linspace(100, 90, 51)
    path[2, :4] = [100, 60, 20, 0]       # 枯渇
    path[3] = 100
    dd = av.dd_array(path)
    assert dd[0] == pytest.approx(0.75)
    assert dd[2] == 1.0 and dd[3] == 0.0
    res = dict(depl_year=np.array([np.inf, np.inf, 4.0, np.inf]), final=path[:, 50].copy(), min_ratio=np.ones(4),
               cut_frac=np.zeros(4), w0=100.0, wr0=0.01, path=path)
    m = av.path_metrics(res)
    assert m["初期10年10%点"] == pytest.approx(float(np.percentile(path[:, 10], 10)))
    assert m["枯渇50年"] == 25.0
    assert m["最大DD90%点"] == pytest.approx(float(np.percentile(dd, 90) * 100))


# ---------------------------------------------------------------- 3 選択（合成）
def _mk(rule, reb, band, path, mu, b, m5, dep=0.0, w10=100.0, dd90=50.0, cut=10.0, m4=1000.0):
    return {"グリッド": "X", "規則": rule, "リバランス": reb, "帯": band, "国保経路": path, "μ(%)": mu,
            "債券比率(%)": b, "元本": 100, "枯渇50年": dep, "初期10年10%点": w10, "最大DD90%点": dd90,
            "削減年割合": cut, "終価中央値": m4, "終価10%点": m5}


def _table(v, f, paths=av.PATHS):
    """f(path, mu, b) -> dict(m5=…, …)。b は 0,20,40,60%。"""
    out = []
    for p in paths:
        for mu in (3, 4, 5):
            for b in (0, 20, 40, 60):
                out.append(_mk(v[0], v[1], v[2], p, mu, b, **f(p, mu, b)))
    return out


V = av.MAIN_V


def test_choose_known():
    # μ3 では債券が多いほど、μ5 では少ないほど良い。b=20 と 40 が釣り合う。
    m5 = {3: {0: 10, 20: 40, 40: 80, 60: 100}, 4: {0: 60, 20: 90, 40: 100, 60: 70}, 5: {0: 100, 20: 95, 40: 70, 60: 40}}
    rows = _table(V, lambda p, mu, b: dict(m5=m5[mu][b], m4=1000 - b))
    c = av.choose(rows, V)
    # 後悔: b0 → 0.9、b20 → 0.6、b40 → max(0.2, 0, 0.3)=0.3、b60 → max(0, 0.3, 0.6)=0.6
    assert c["opt"] == 0.4 and c["feasible"] == [0.0, 0.2, 0.4, 0.6]
    assert c["regret"][0.4][0] == pytest.approx(0.3) and c["regret"][0.4][1][1] == 5
    assert c["regret"][0.0][0] == pytest.approx(0.9)
    # 帯 = 後悔 3pt 以内: 0.4 のみ
    assert c["band"] == [0.4]
    assert av.choose(rows, V) == c   # 決定的


def test_band_three_points():
    m5 = {3: {0: 10, 20: 99, 40: 100, 60: 50}, 4: {0: 10, 20: 99, 40: 100, 60: 50}, 5: {0: 10, 20: 99, 40: 100, 60: 50}}
    rows = _table(V, lambda p, mu, b: dict(m5=m5[mu][b]))
    c = av.choose(rows, V)
    assert c["opt"] == 0.4 and c["band"] == [0.2, 0.4]      # 20% の後悔 1pt ≤ 3pt
    m5b = {k: {**v, 20: 96} for k, v in m5.items()}          # 後悔 4pt → 帯の外
    c = av.choose(_table(V, lambda p, mu, b: dict(m5=m5b[mu][b])), V)
    assert c["band"] == [0.4]


def test_tie_prefers_larger_m4_then_smaller_b():
    same = lambda p, mu, b: dict(m5=100.0 if b in (20, 40) else 10.0, m4={20: 5.0, 40: 9.0}.get(b, 1.0))  # noqa: E731
    assert av.choose(_table(V, same), V)["opt"] == 0.4
    same2 = lambda p, mu, b: dict(m5=100.0 if b in (20, 40) else 10.0, m4=7.0)  # noqa: E731
    assert av.choose(_table(V, same2), V)["opt"] == 0.2


def test_screen_all_fail():
    rows = _table(V, lambda p, mu, b: dict(m5=100.0, dep=5.0))
    c = av.choose(rows, V)
    assert c["opt"] is None and c["band"] == [] and c["feasible"] == []
    assert av.choose_alt_a(rows, V) is None


def test_screen_conditions_and_r3_only():
    # b=0: C1 不満足、b=20: C2、b=40: C3、b=60: C4
    def f(p, mu, b):
        return dict(m5=100.0, dep=2.0 if b == 0 else 0.0, w10=50.0 if b == 20 else 100.0,
                    dd90=80.0 if b == 40 else 50.0, cut=40.0 if b == 60 else 10.0)
    rows = _table(V, f)
    assert av.screen_fail(rows, V) == {0.0: ["C1"], 0.2: ["C2"], 0.4: ["C3"], 0.6: ["C4"]}
    v0 = ("R0", "sell", 0.05)
    rows0 = _table(v0, f)
    assert av.screen_fail(rows0, v0) == {0.0: ["C1"], 0.2: ["C2"], 0.4: [], 0.6: []}   # C3・C4 は R3 のみ
    assert av.choose(rows0, v0)["feasible"] == [0.4, 0.6]


def test_alt_a_and_alt_c():
    # 代替 A: 悲観 μ3 の枯渇が b=40 で 1.04%（>1）→ 45 相当の次点（ここでは 60）
    def f(p, mu, b):
        dep = {0: 3.0, 20: 1.5, 40: 1.04 if p == "悲観" else 0.5, 60: 0.2}[b]
        return dict(m5=100.0, dep=dep, m4=1000.0 - b)
    rows = _table(V, f, paths=av.PATHS)
    assert av.choose_alt_a(rows, V) == 0.6
    rows2 = _table(V, lambda p, mu, b: dict(m5=100.0, dep={0: 3.0, 20: 1.5, 40: 0.5, 60: 0.2}[b], m4=1000.0 - b), paths=av.PATHS)
    assert av.choose_alt_a(rows2, V) == 0.4
    # 代替 C: 6 指標が b=20 で全て中庸なら 20 を選ぶ
    def g(p, mu, b):
        return dict(m5=[0, 9, 10, 0][b // 20], dep=[9, 1, 0, 0][b // 20], w10=[0, 9, 10, 10][b // 20],
                    dd90=[9, 1, 0, 9][b // 20], cut=[0, 1, 2, 9][b // 20], m4=[10, 9, 5, 0][b // 20])
    rows3 = _table(V, g)
    best, rg = av.choose_alt_c(rows3, V)
    assert best in (0.2, 0.4) and rg[best] == min(rg.values())
    assert av.choose_alt_c(rows3, V) == av.choose_alt_c(rows3, V)


def test_summary_rows_marks():
    m5 = {3: {0: 10, 20: 40, 40: 80, 60: 100}, 4: {0: 60, 20: 90, 40: 100, 60: 70}, 5: {0: 100, 20: 95, 40: 70, 60: 40}}
    rows = _table(V, lambda p, mu, b: dict(m5=m5[mu][b]))
    s = av.summary_rows(rows)
    assert [r["債券比率"] for r in s] == [0, 20, 40, 60]
    assert [r["主ルール最適"] for r in s] == ["", "", "★", ""] and [r["最適帯"] for r in s] == ["", "", "●", ""]


# ---------------------------------------------------------------- 4 rebal_mode
def _sim(mode=None, b=0.4, mu=0.03, band=0.05, n=N_SMALL):
    t = lo.totals("中", "中", "S0")
    extra = dict(record_path=True, rebal_band=band)
    if mode is not None:
        extra["rebal_mode"] = mode
    p = lo.sim_params(t, mu, "R3", 0, b, kokuho=hv.kokuho_array("中"), **extra)
    return pm.simulate(p, pm.get_shocks(n, pm.SEED, "normal"))


def _same(a, b):
    for k in ("depl_year", "final", "min_ratio", "tax", "path"):
        assert np.array_equal(a[k], b[k]), k


def test_rebal_default_equals_sell():
    _same(_sim(None), _sim("sell"))


def test_rebal_bond0_all_same():
    a = _sim("sell", b=0.0)
    _same(a, _sim("none", b=0.0))
    _same(a, _sim("both", b=0.0))


def test_rebal_band_100pct_all_same():
    a = _sim("sell", band=1.0)
    _same(a, _sim("none", band=1.0))
    _same(a, _sim("both", band=1.0))


def test_rebal_both_differs():
    a, b = _sim("sell"), _sim("both")
    assert not np.array_equal(a["final"], b["final"])


def test_rebal_invalid():
    with pytest.raises(ValueError):
        _sim("x")


# ---------------------------------------------------------------- 5 v7.1 との整合
@pytest.mark.parametrize("b", [0.4, 0.2])
def test_matches_v71(b):
    t = lo.totals("中", "中", "S0")
    z = pm.get_shocks(N_SMALL, pm.SEED, "normal")
    row, _ = hv.run(t, "中", b, 0.03, N_SMALL, pm.SEED)
    cfg = dict(grid="MAIN", rule="R3", reb="sell", band=0.05, path="中", mu=0.03, b=b)
    mine = av.run_row(cfg, N_SMALL, pm.SEED)
    assert z.shape[0] == N_SMALL
    for k1, k2 in (("枯渇50年", "枯渇50年"), ("終価中央値", "終価中央値"), ("W10年10%点", "初期10年10%点"),
                   ("最大DD中央", "最大DD中央"), ("最大DD90%点", "最大DD90%点"), ("削減年割合", "削減年割合"),
                   ("終価10%点", "終価10%点"), ("終価90%点", "終価90%点")):
        assert row[k1] == mine[k2], k1


# ---------------------------------------------------------------- 6 決定性
def test_run_grid_jobs_independent():
    a = av.run_grid("OLD", 2000, pm.SEED, jobs=1)
    b = av.run_grid("OLD", 2000, pm.SEED, jobs=2)
    assert a == b and len(a) == 63


# ---------------------------------------------------------------- 7 単調性
def test_monotone():
    z = pm.get_shocks(N_SMALL, pm.SEED, "normal")
    cfg = lambda mu, b: dict(grid="MAIN", rule="R3", reb="sell", band=0.05, path="中", mu=mu, b=b)  # noqa: E731
    d = [av.run_row(cfg(0.03, b), N_SMALL, pm.SEED)["枯渇50年"] for b in (0.0, 0.2, 0.4)]
    assert d[0] > d[1] > d[2]
    m = [av.run_row(cfg(0.04, b), N_SMALL, pm.SEED)["終価中央値"] for b in (0.0, 0.4, 0.8)]
    assert m[0] > m[1] > m[2]
    assert z is not None
