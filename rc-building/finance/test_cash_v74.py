"""v7.4 株式 100% ＋ 生活防衛資金（現金）の試験（N=5,000）。pytest でも `python3 finance/test_cash_v74.py` でも動く。"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402
import household_v71 as hv  # noqa: E402
import allocation_v72 as av  # noqa: E402
import cash_v74 as cv  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
N = 5000
Z = pm.get_shocks(N, pm.SEED, "normal")
T = lo.totals("中", "中", "S0")
KK = hv.kokuho_array("中")
COST = pm.DEFAULTS["cost"]
KEYS = ("depl_year", "final", "min_ratio", "cut_frac", "tax", "path")
DEF_OFF = dict(cash_rule=None, cash_real=None, r3_cash_hold=False, record_cash=False, cash_dd=0.2, cash_refill_dd=None)


def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def _same(a, b, keys=KEYS):
    return all(np.array_equal(a[k], b[k]) for k in keys)


# ---------------------------------------------------------------- 1. 後方互換
def test_backward_compat_bitwise():
    cases = []
    for b in (0.4, 0.35, 0.2, 0.0):
        cases.append(lo.sim_params(T, 0.04, "R3", 0, b, kokuho=KK, record_path=True))
    for k in (1, 3):
        for b in (0.0, 0.4):
            cases.append(lo.sim_params(T, 0.03, "R3", k, b, kokuho=KK, record_path=True))
    cases.append(lo.sim_params(T, 0.04, "R3", 0, 0.4, kokuho=KK, record_path=True, rebal_mode="both"))
    for rule in ("R0", "R1", "R2", "R4"):
        cases.append(lo.sim_params(T, 0.04, rule, 0, 0.2, kokuho=KK, record_path=True))
    w0 = float(T["W0"])
    S = w0 * 0.6 - 1800.0
    ini = dict(S=S, Bt=S, Sn=1800.0, Bd=w0 * 0.4, C=0.0, prev_stock_ret=0.0, infl_prev=pm.DEFAULTS["infl_mean"])
    cases.append(dict(lo.sim_params(T, 0.04, "R3", 0, 0.4, kokuho=KK, record_path=True), init=ini))
    for p in cases:
        a = pm.simulate(p, Z)
        assert _same(a, pm.simulate(dict(p, **DEF_OFF), Z))
        c = pm.simulate(dict(p, **dict(DEF_OFF, record_cash=True)), Z)
        for k in a:
            assert np.array_equal(a[k], c[k]), k
        assert "path_cash" in c and "path_cash" not in a


# ---------------------------------------------------------------- 2. 現金なしが v7.2 の 100/0 と一致
def test_no_cash_equals_v72():
    ref = pm.simulate(lo.sim_params(T, 0.04, "R3", 0, 0.0, kokuho=KK, record_path=True), Z)
    p = cv.sim_kw("B100", 0.04, "中")
    a = pm.simulate(p, Z)
    for k in ref:
        assert np.array_equal(a[k], ref[k]), k
    b = pm.simulate(dict(p, cash_rule="dd", cash_real=0.0), Z)       # buffer_years=0 なら C≡0
    for k in ref:
        assert np.array_equal(b[k], ref[k]), k


def test_results_match_v72_file():
    path = os.path.join(HERE, "cash_v74_results.csv")
    assert os.path.exists(path)
    new = av.read_csv(path)
    v72 = av._index(av.read_csv(os.path.join(HERE, "allocation_v72_results.csv")), av.MAIN_V, av.PATHS)
    cols = ("枯渇50年", "終価中央値", "終価10%点", "終価90%点", "初期10年10%点", "最大DD中央", "最大DD90%点", "削減年割合")
    bmap = {"B60": 40, "B65": 35, "B80": 20, "B100": 0}
    seen = 0
    for r in new:
        if r["グリッド"] == "MAIN" and r["構成ID"] in bmap:
            ref = v72[(r["国保経路"], int(r["μ(%)"]), bmap[r["構成ID"]])]
            for c in cols:
                assert abs(float(r[c]) - float(ref[c])) < 1e-9, (r["構成ID"], r["国保経路"], r["μ(%)"], c)
            seen += 1
    assert seen == 36
    assert sum(r["グリッド"] == "MAIN" for r in new) == 72 and sum(r["グリッド"] == "SENS" for r in new) == 87


# ---------------------------------------------------------------- 3. 資産保存
def _flat(**kw):
    d = dict(sigma=0.0, infl_mean=0.0, infl_sd=0.0)
    d.update(kw)
    return d


def test_conservation():
    for cid in ("C3", "C5"):
        for over in (dict(), dict(cash_rule=None, cash_real=0.0)):
            p = cv.sim_kw(cid, COST, "中", "R0", **dict(_flat(), **over))
            res = pm.simulate(p, Z)
            alive = res["depl_year"] > 50
            assert alive.all()
            spent = cv.base_path("中").sum()
            assert np.allclose(res["final"][alive], cv.w0() - spent, atol=1e-6), (cid, over)
            assert np.all(res["tax"] == 0.0) or np.abs(res["tax"]).max() < 1e-9
            assert res["path_stock"].min() >= -1e-9 and res["path_cash"].min() >= -1e-9
    p = cv.sim_kw("C3", 0.04, "中", "R3", sigma=0.0, infl_mean=0.0, infl_sd=0.0)      # μ>0・σ=0
    res = pm.simulate(p, Z)
    # 現金は目標額を超えて積まない。目標が下がる年も取り崩さない（dd=0 の間は使わない）ので、上限はそれまでの目標の最大値
    tgt = np.maximum.accumulate(3 * cv.base_path("中"))
    assert np.all(res["path_cash"][:, :50] <= tgt[None, :] * (1 + 1e-9))
    assert res["path_stock"].min() >= 0


# ---------------------------------------------------------------- 4. 決定性
def test_determinism():
    a = cv.run_row("C3", 0.04, "中", n=N)
    b = cv.run_row("C3", 0.04, "中", n=N)
    assert a == b
    c = cv.run_row("C3", 0.04, "中", n=N, seed=pm.SEED + 1)
    assert c["終価中央値"] != a["終価中央値"]


# ---------------------------------------------------------------- 5. 補充ルールの境界
def _run_path(r0, r1, **over):
    """1 年目・2 年目の名目リターンを手で与える（infl=0、σ=0.16、mu=cost なので rs = 0.16·z0）。"""
    r0 = np.atleast_1d(np.asarray(r0, dtype=float))
    n = r0.shape[0]
    z = np.zeros((n, 50, 3))
    z[:, 0, 0] = r0 / 0.16
    z[:, 1, 0] = np.broadcast_to(np.asarray(r1, dtype=float), (n,)) / 0.16
    kw = dict(infl_mean=0.0, infl_sd=0.0, cash_real=0.0, cash_rule="dd")
    kw.update(over)
    p = cv.sim_kw("C3", COST, "中", "R3", record_cash=True, **kw)
    return pm.simulate(p, z)


def test_trigger_boundary():
    res = _run_path([-0.20, -0.199], 0.0)
    assert res["cash_draw"][0, 1] and not res["cash_draw"][1, 1]
    assert not res["cash_draw"][:, 0].any()


def test_refill_boundary():
    # 1 年目 −20% → 2 年目に現金から取り崩す。2 年目のリターンで dd を 0.10 ちょうど / 0.1001 にする
    r1_exact = 0.9 / 0.8 - 1.0
    r1_above = 0.8999 / 0.8 - 1.0
    res = _run_path([-0.2, -0.2], [r1_exact, r1_above])
    assert res["cash_draw"][:, 1].all()
    assert res["cash_below"][:, 1].all()
    assert not res["cash_below"][0, 2]       # dd=0.10 ちょうど → 補充
    assert res["cash_below"][1, 2]           # dd=0.1001 → 補充しない
    # 補充した年は現金から取り崩さない（dd<0.2）
    assert not res["cash_draw"][:, 2].any()
    # A-peak: 高値を回復するまで補充しない
    res2 = _run_path([-0.2], [r1_exact], cash_refill_dd=0.0)
    assert res2["cash_below"][0, 2]
    res3 = _run_path([-0.2], [1.0 / 0.8 - 1.0], cash_refill_dd=0.0)       # 高値を回復（dd=0）
    assert not res3["cash_below"][0, 2]


def test_rule_b_boundary():
    res = _run_path([0.0, -0.001], 0.0, cash_rule=None)
    assert res["cash_draw"][:, 1].all()               # 規則 B は毎年現金から
    assert not res["cash_below"][0, 1]                # 前年 0 ちょうど → 補充
    assert res["cash_below"][1, 1]                    # 前年 −0.1% → 補充しない


def test_r3_cash_hold():
    def run(hold):
        z = np.zeros((1, 2, 3))
        z[0, 0, 0] = -0.25 / 0.16
        kw = dict(infl_mean=0.0, infl_sd=0.0, cash_real=0.0, cash_rule="dd", r3_cash_hold=hold)
        p = cv.sim_kw("C3", COST, "中", "R3", record_cash=True, **kw)
        p["kokuho"] = KK[:2]
        p["lumps"] = {i: v for i, v in p["lumps"].items() if i < 2}
        return pm.simulate(p, z)
    a, b = run(False), run(True)
    assert a["cash_draw"][0, 1] and b["cash_draw"][0, 1]
    assert a["min_ratio"][0] < 0.9999          # 削減あり
    assert abs(b["min_ratio"][0] - 1.0) < 1e-12  # 現金使用年は削減しない


# ---------------------------------------------------------------- 6. 額
def test_amounts():
    assert abs(cv.base0("中") - 758.311) < 1e-3
    assert abs(cv.cash_target(3) - 2274.933) < 2e-3      # 仕様の 2,274.933 は base0 を 758.311 に丸めた値（正確には 2,274.9318）
    assert abs(cv.cash_target(3) - 3 * cv.base0("中")) < 1e-9
    assert abs(sum(v for _, v in cv.base_breakdown()) - cv.base0("中")) < 1e-9
    assert abs(cv.base0("悲観") - 799.211) < 1e-3 and abs(cv.base0("楽観") - 708.511) < 1e-3
    assert abs(cv.base_path("中").min() - 700.653) < 1e-3
    assert cv.w0() == 63371.0


# ---------------------------------------------------------------- 7. 検証エラー
def test_validation():
    p = cv.sim_kw("C3", 0.04, "中")
    assert _raises(lambda: pm.simulate(dict(p, cash_rule="x"), Z))
    w0 = float(T["W0"])
    ini = dict(S=w0, Bt=w0, Sn=0.0, Bd=0.0, C=0.0, prev_stock_ret=0.0, infl_prev=0.02)
    q = dict(lo.sim_params(T, 0.04, "R3", 0, 0.0, kokuho=KK), cash_rule="dd", init=ini)
    assert _raises(lambda: pm.simulate(q, Z))
    assert _raises(lambda: pm.simulate(dict(p, cash_dd=0.2, cash_refill_dd=0.3), Z))
    assert _raises(lambda: pm.simulate(dict(p, cash_dd=0.0), Z))


# ---------------------------------------------------------------- 8. 最大後悔・選定（純関数）
def _mrow(cid, path, mu, m5, dep=0.5, w10=40000.0, dd90=60.0, cut=20.0, med=100000.0):
    return {"グリッド": "MAIN", "構成ID": cid, "国保経路": path, "μ(%)": mu, "終価10%点": m5, "枯渇50年": dep,
            "初期10年10%点": w10, "元本": 63371.0, "最大DD90%点": dd90, "削減年割合": cut, "終価中央値": med}


def _v72row(path, mu, b, m5):
    return {"規則": "R3", "リバランス": "sell", "帯": 0.05, "国保経路": path, "μ(%)": mu, "債券比率(%)": b, "終価10%点": m5}


def _toy(c3_dep=2.0, c3_m5=80.0, c3_mid4=80.0):
    rows, v72 = [], []
    for p in cv.PATHS:
        for mu in (3, 4, 5):
            rows.append(_mrow("B65", p, mu, 100.0, med=150000.0))
            rows.append(_mrow("C3", p, mu, c3_m5, dep=c3_dep if (p, mu) == ("中", 3) else 0.5, med=200000.0))
            v72.append(_v72row(p, mu, 25, 110.0 if (p, mu) == ("中", 4) else 90.0))
            v72.append(_v72row(p, mu, 35, 100.0))
    rows = [r for r in rows]
    return rows, v72


def test_regret_screen_choose():
    rows, v72 = _toy()
    rg = cv.regret_table(rows, v72)
    assert abs(rg["B65"][0] - (1 - 100 / 110)) < 1e-12 and rg["B65"][1] == ("中", 4)
    assert abs(rg["C3"][0] - (1 - 80 / 110)) < 1e-12 and rg["C3"][1] == ("中", 4)
    assert cv.screen_fail(rows) == {"B65": [], "C3": ["C1"]}
    ch = cv.choose(rows, v72)
    assert ch["opt"] == "B65" and ch["feasible"] == ["B65"]
    # 新構成が best(s) になる場合（C3 の (中,4) が 130）
    rows2 = [dict(r, **{"終価10%点": 130.0}) if (r["構成ID"] == "C3" and r["国保経路"] == "中" and r["μ(%)"] == 4) else r for r in rows]
    best = cv.best_by_scenario(rows2, v72)
    assert best[("中", 4)] == 130.0 and best[("楽観", 3)] == 100.0
    assert abs(cv.regret_table(rows2, v72)["B65"][0] - (1 - 100 / 130)) < 1e-12
    # 足切りを外した最小（B65 が足切り × のとき）
    rows3 = [dict(r, **{"枯渇50年": 3.0}) if (r["構成ID"] == "B65" and r["国保経路"] == "中" and r["μ(%)"] == 3) else r for r in rows]
    ch3 = cv.choose(rows3, v72)
    assert ch3["opt"] is None and ch3["feasible"] == []
    assert ch3["opt_noscreen"] == "B65"
    # C3 が足切りを満たして最大後悔が同じなら μ4 中央値の大きい方
    rows4, v724 = _toy(c3_dep=0.5, c3_m5=100.0)
    assert cv.choose(rows4, v724)["opt"] == "C3"
    r_ref = cv.regret_ref(v72, rows, 25)
    assert abs(r_ref[0] - 0.10) < 1e-12


def test_amount_text_helpers():
    assert abs(cv.rc_after_tax(0.0) - (-pm.TAU * 0.02 / 1.02)) < 1e-12
    r = cv.run_row("C3", 0.04, "中", n=N)
    assert abs(r["機会損失_年率近似"] - 2274.9318 * (0.04 - 0.002 + pm.TAU * 0.02 / 1.02)) < 0.01


# ---------------------------------------------------------------- 9. 図・表の生成
def test_outputs_run(tmp_path):
    csv_path = tmp_path / "r.csv"
    md_path = tmp_path / "t.md"
    rc = cv.main(["--grid", "all", "--n", "1500", "--jobs", "1", "--csv", str(csv_path), "--md", str(md_path), "--fig-dir", str(tmp_path)])
    assert rc == 0
    assert csv_path.stat().st_size > 1000 and md_path.stat().st_size > 1000
    for nm in ("finance_cash_v74_risk.png", "finance_cash_v74_balance.png"):
        assert (tmp_path / nm).stat().st_size > 10000


if __name__ == "__main__":
    import tempfile
    import pathlib
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            if fn.__code__.co_argcount:
                with tempfile.TemporaryDirectory() as d:
                    fn(pathlib.Path(d))
            else:
                fn()
            print("ok", name)
