"""v7.1 世帯年次経路の試験（N=5,000）。pytest でも `python3 finance/test_household_v71.py` でも動く。"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402
import household_v71 as hv  # noqa: E402

N = 5000
Z = pm.get_shocks(N, pm.SEED, "normal")
T = lo.totals("中", "中", "S0")


def arr(m, **kw):
    return hv.household_path(m, **kw)


def mc(mode, b=0.4, mu=0.03, **kw):
    p = lo.sim_params(T, mu, "R3", 0, b, kokuho=hv.kokuho_for(mode), **kw)
    return pm.simulate(p, Z)


def dep(res):
    return float(np.mean(res["depl_year"] <= 50) * 100)


def test_first_year_and_diff():
    for m, v, d in (("楽観", 64.308, -65.692), ("中", 114.108, -15.892), ("悲観", 155.008, 25.008)):
        a = hv.kokuho_array(m)
        assert abs(a[0] - v) < 1e-9
        assert abs(a[0] - 130.0 - d) < 1e-9


def test_50y_total():
    for m, v in (("楽観", 1827.17), ("中", 4207.63), ("悲観", 8353.808)):
        assert abs(hv.kokuho_array(m).sum() - v) < 1e-6


def test_age_boundaries():
    a = hv.kokuho_array("中")
    h = arr("中")
    assert abs(a[10] - a[9] - 0.15) < 1e-9
    assert abs(a[13] - a[12] + 4.95) < 1e-9
    assert abs(a[15] - a[14] + 43.008) < 1e-9
    assert h["care"][19] > 0 and h["care"][20] == 0 and abs(h["kaigo1"][20] - 19.422) < 1e-9
    assert h["kokuho"][29] > 0 and h["kokuho"][30] == 0 and abs(h["kouki"][30] - 52.4) < 1e-9
    b = hv.kokuho_array("悲観")
    assert abs(b[11] - 176.512) < 1e-9 and abs(b[12] - 176.512) < 1e-9


def test_caps():
    h = arr("悲観")
    for k, cap in (("med", 66.0), ("sup", 26.0), ("care", 17.0), ("kid", 3.0)):
        assert abs(h[k][0] - cap) < 1e-9
    for m in ("中", "楽観"):
        hm = arr(m)
        for k, cap in (("med", 66.0), ("sup", 26.0), ("care", 17.0), ("kid", 3.0)):
            assert hm[k].max() <= cap + 1e-12
    saved = dict(hv.MODES)
    try:
        hv.MODES["高所得"] = dict(I=10000.0, k1=2.4, stud=False)
        hi, pe = arr("高所得"), arr("悲観")
        assert np.allclose(hi["kokuho"], pe["kokuho"])
    finally:
        hv.MODES.clear()
        hv.MODES.update(saved)


def test_sensitivity_boundaries():
    h = arr("中", a0=40)
    assert int((h["care"] > 0).sum()) == 25 and int((h["nenkin_a"] > 0).sum()) == 20
    h = arr("中", a0=49)
    assert int((h["care"] > 0).sum()) == 16 and int((h["nenkin_a"] > 0).sum()) == 11
    h = arr("中", care=False)
    assert h["care"].sum() == 0 and h["kaigo1"].sum() == 0
    h = arr("中", c0=12)
    t_out = int(np.argmax(h["age_c"] >= hv.CHILD_OUT))
    assert t_out == 10


def test_determinism():
    for m in ("楽観", "中", "悲観"):
        assert np.array_equal(hv.kokuho_array(m), hv.kokuho_array(m))
    r1, r2 = mc("中"), mc("中")
    assert np.array_equal(r1["final"], r2["final"]) and np.array_equal(r1["depl_year"], r2["depl_year"])


def test_backward_compat_and_path():
    base = lo.sim_params(T, 0.03, "R3", 0, 0.4)
    r0 = pm.simulate(base, Z)
    r1 = pm.simulate(dict(base, kokuho=np.full(50, 130.0)), Z)
    r2 = pm.simulate(dict(base, record_path=True), Z)
    for k in ("depl_year", "final", "min_ratio", "tax"):
        assert np.array_equal(r0[k], r1[k]) and np.array_equal(r0[k], r2[k])
    assert "path" not in r0
    assert np.array_equal(r2["path"][:, 0], np.full(N, r0["w0"])) and np.array_equal(r2["path"][:, -1], r0["final"])
    try:
        pm.simulate(dict(base, kokuho=np.zeros(10)), Z)
        raise AssertionError("ValueError が必要")
    except ValueError:
        pass


def test_mc_ordering():
    o, m, p, old = (dep(mc(x)) for x in ("楽観", "中", "悲観", "旧130"))
    assert o <= m <= p
    assert m <= old
    assert dep(mc("中", b=0.2)) >= dep(mc("中", b=0.4))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
