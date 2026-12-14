"""v7.3 購入を 1 年遅らせる試算の試験（N=5,000）。pytest でも `python3 finance/test_delay_v73.py` でも動く。"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402
import household_v71 as hv  # noqa: E402
import delay_v73 as dv  # noqa: E402

N = 5000
Z = pm.get_shocks(N, pm.SEED, "normal")
T = lo.totals("中", "中", "S0")
TAU = pm.TAU


def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def test_p1_matches_current():
    for alloc, b in dv.ALLOCS.items():
        c = dv._simulate_case("P1", alloc, 0.03, N)
        ref = pm.simulate(lo.sim_params(T, 0.03, "R3", 0, b, kokuho=hv.kokuho_array("中"), record_path=True), Z)
        for k in ("depl_year", "final", "path"):
            assert np.array_equal(c["res"][k], ref[k]), (alloc, k)
        assert np.array_equal(c["depl_cal"], ref["depl_year"])
        if alloc != "100/0":
            row, _ = hv.run(T, "中", b, 0.03, N)
            assert np.array_equal(row["枯渇50年"], float(np.mean(ref["depl_year"] <= 50) * 100))
            assert abs(row["終価中央値"] - float(np.median(ref["final"]))) < 1e-9


def test_init_identity():
    for b in (0.4, 0.0):
        w0 = float(T["W0"])
        p = lo.sim_params(T, 0.04, "R3", 0, b, kokuho=hv.kokuho_array("中"))
        a = pm.simulate(p, Z)
        S = w0 * (1 - b) - 1800.0
        ini = dict(S=S, Bt=S, Sn=1800.0, Bd=w0 * b, C=0.0, prev_stock_ret=0.0, infl_prev=pm.DEFAULTS["infl_mean"])
        c = pm.simulate(dict(p, init=ini), Z)
        for k in ("depl_year", "final", "tax", "min_ratio"):
            assert np.array_equal(a[k], c[k]), (b, k)


def test_init_validation():
    p = lo.sim_params(T, 0.04, "R3", 0, 0.4, kokuho=hv.kokuho_array("中"))
    ini = dict(S=1.0, Bt=1.0, Sn=0.0, Bd=1.0, C=0.0, prev_stock_ret=0.0, infl_prev=0.02)
    assert _raises(lambda: pm.simulate(dict(p, init=ini, buffer_years=1), Z))
    assert _raises(lambda: pm.simulate(dict(p, init=dict(ini, S=np.ones(N - 1))), Z))


def test_conservation():
    z0 = Z[:, 0, :]
    for pat in ("P2", "P3", "P4"):
        sf = dv.PATTERNS[pat]["safe_frac"]
        for alloc, b in dv.ALLOCS.items():
            L1 = pm.DEFAULTS["d0"] + hv.kokuho_array("中")[0] + dv.RENT_WAIT
            wy = dv.wait_year(z0, 0.04, b, sf, L1, dv.R_SAFE)
            assert abs(dv.A_INV - (L1 + wy["pre0"][0])) < 1e-9
            ok = ~wy["short"]
            d = 1 + wy["i0"]
            lhs = wy["pre"][ok]
            rhs = (dv.K * d + wy["tx"] + wy["post"])[ok]
            assert np.all(np.abs(lhs - rhs) <= 1e-9 * np.abs(lhs))
            assert np.allclose(wy["W"], wy["post"] / d, rtol=1e-12, atol=0)
            assert not wy["short"].any()


def test_zero_return():
    prm = dict(sigma=0.0, bond_sd=0.0, infl_sd=0.0, infl_mean=0.0, mu=0.002, bond_mu=0.0)
    z0 = Z[:, 0, :]
    L1 = pm.DEFAULTS["d0"] + hv.kokuho_array("中")[0] + dv.RENT_WAIT
    assert abs(L1 - 834.108) < 1e-9
    for pat in ("P2", "P3", "P4"):
        for b in dv.ALLOCS.values():
            wy = dv.wait_year(z0, 0.002, b, dv.PATTERNS[pat]["safe_frac"], L1, 0.0, prm=prm)
            assert np.allclose(wy["W"], 62536.892, atol=1e-6, rtol=0)
            assert np.allclose(wy["tax"], 0.0, atol=1e-9)
            assert np.allclose(wy["F"], dv.K, atol=1e-6, rtol=0)


def test_safe_asset():
    z0 = Z[:, 0, :]
    L1 = pm.DEFAULTS["d0"] + hv.kokuho_array("中")[0] + dv.RENT_WAIT
    wy = dv.wait_year(z0, 0.04, 0.4, 1.0, L1, 0.0)
    i0 = wy["i0"]
    assert np.allclose(wy["F"], dv.K - TAU * dv.K * np.maximum(i0, 0) / (1 + i0), atol=1e-9, rtol=0)
    wy = dv.wait_year(z0, 0.04, 0.4, 1.0, L1, 0.0075)
    g = 1.0075 * (1 + i0)
    assert np.allclose(wy["F"], dv.K * (g - TAU * np.maximum(g - 1, 0)) / (1 + i0), atol=1e-9, rtol=0)


def test_ordering():
    for alloc in dv.ALLOCS:
        r = {p: dv.run_case(p, alloc, 0.04, N)[0] for p in dv.PATTERNS}
        assert r["P1"]["暦1年後10%点"] > r["P3"]["暦1年後10%点"] > r["P4"]["暦1年後10%点"] > r["P2"]["暦1年後10%点"], alloc
        assert r["P2"]["W0標準偏差"] > r["P4"]["W0標準偏差"] > r["P3"]["W0標準偏差"], alloc
    d = {a: dv.run_case("P1", a, 0.04, N)[0]["枯渇50年"] for a in dv.ALLOCS}
    assert d["100/0"] >= d["80/20"] >= d["60/40"]


def test_calendar():
    c = dv._simulate_case("P2", "60/40", 0.04, N)
    path = c["path"]
    assert path.shape == (N, 51)
    assert np.all(path[:, 0] == 63371.0)
    assert np.array_equal(path[:, 50], c["res"]["final"])
    assert c["depl_cal"].min() >= 2


def test_100_0():
    z0 = Z[:, 0, :]
    L1 = pm.DEFAULTS["d0"] + hv.kokuho_array("中")[0] + dv.RENT_WAIT
    for pat in ("P2", "P3", "P4"):
        wy = dv.wait_year(z0, 0.04, 0.0, dv.PATTERNS[pat]["safe_frac"], L1, 0.0)
        assert np.all(wy["init"]["Bd"] == 0.0)
        assert np.all(wy["pre0"] == wy["pre0"][0])


def test_patterns_table():
    assert list(dv.PATTERNS) == ["P1", "P2", "P3", "P4"]
    assert [dv.PATTERNS[k]["safe_frac"] for k in dv.PATTERNS] == [None, 0.0, 1.0, 0.5]
    assert abs(dv.PATTERNS["P4"]["safe_frac"] * dv.K - 16814.5) < 1e-9
    assert dv.ALLOCS == {"60/40": 0.4, "80/20": 0.2, "100/0": 0.0}
    assert (dv.K, dv.W0_PLAN, dv.BUILD) == (33629.0, 63371.0, 21750.0)


def test_determinism():
    a, _ = dv.run_case("P4", "80/20", 0.04, N)
    b, _ = dv.run_case("P4", "80/20", 0.04, N)
    assert a == b


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
