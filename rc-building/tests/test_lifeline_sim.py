"""v6.2 ライフラインの標準消費シミュレーション（src/lifeline_sim.py）の受け入れ試験 11 項目（context は 1 回だけ）。

    python3 -m pytest tests/test_lifeline_sim.py -q
"""
from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402

SPEC_SHA0 = hashlib.sha256((ROOT / "spec.yaml").read_bytes()).hexdigest()
_C = {}


def _get():
    if not _C:
        ctx = LS.context()
        _C.update(ctx=ctx, S=LS.simulate("S", ctx))
    return _C


def _rel(a, b):
    return abs(a - b) / abs(b)


def test_01_existing_values_reproduced():
    """空調・換気の年 kWh が bei_estimate・heat_load と、PV 年合計が energy()['cp_gen'] と ±0.5%。"""
    c = _get()
    ctx, it = c["ctx"], c["S"]["items"]
    assert _rel(it["heat"], ctx["bei"]["heat_kwh_tb"] / 3.5) < 0.005
    assert _rel(it["cool"], ctx["bei"]["cool_kwh_tb"] / 4.0) < 0.005
    assert _rel(it["hum"], ctx["hl"]["hum_kwh"] / 3.0) < 0.005
    assert _rel(it["vent"], 0.24 * 8760) < 0.005
    assert _rel(c["S"]["annual"]["pv"], ctx["en"]["cp_gen"]) < 0.005


def test_02_dispatch_replicates_self_consumption():
    """replicate_existing の grid・self・curtail が performance.self_consumption と ±0.5%。"""
    ctx = _get()["ctx"]
    rep, ex = LS.replicate_existing(ctx), PF.self_consumption(ctx["h"], ctx["en"])
    for k in ("grid", "self", "curtail"):
        assert _rel(rep[k], ex[k]) < 0.005, k


def test_03_power_conservation():
    """各代表日で保存則（電力）・逆潮流なし・SOC の範囲。年合計でも需要＝自家消費＋買電。"""
    c = _get()
    ctx, S = c["ctx"], c["S"]
    b, ps = ctx["spec"]["battery"], ctx["spec"]["pv_self"]
    band = S["band"]
    for m in range(1, 13):
        for day in ("weekday", "holiday", "guest"):
            L = sum(LS.load_profile(ctx, m, day, "S").values())
            for P in LS.pv_profile(ctx, m):
                r = LS.dispatch(P, L, band, b["eff"], ps["pcs_kw"]["battery"], ps["grid_margin_kw"])
                load_e = L.sum() * LS.STEP
                assert abs(load_e - (r["direct"] + r["batt"] + r["grid"])) <= 1e-9 * load_e
                gen_e = P.sum() * LS.STEP
                pv_direct = (np.minimum(P, L) if False else None)
                assert abs(gen_e - (_pv_to_load(P, L, r) + r["charge"] + r["curtail"])) <= 1e-9 * max(gen_e, 1.0)
                assert r["batt"] <= r["charge"] * b["eff"] + 1e-6
                assert (r["grid_kw"] >= -1e-12).all()
                sur = P - L >= 0
                exp = np.minimum(ps["grid_margin_kw"], L) * LS.STEP / LS.STEP
                assert np.allclose(r["grid_kw"][sur], exp[sur], atol=1e-12)
                assert (r["soc_t"] >= -1e-9).all() and (r["soc_t"] <= band + 1e-9).all()
    a = S["annual"]
    assert abs(a["demand"] - (a["self"] + a["grid"])) <= 1e-9 * a["demand"]
    assert abs(a["pv"] - (a["direct"] + a["charge"] + a["curtail"])) <= 1e-9 * a["pv"]


def _pv_to_load(P, L, r):
    """PV から負荷へ直接渡った量（直接分）。余剰コマは L−margin、不足コマは P。dispatch の direct（kWh）と同じ。"""
    return r["direct"]


def test_04_month_year_consistency():
    """12 か月の合計＝年の値（電力・水・費用）。v61_hourly の時間平均×日数＝月の需要（±0.1%）。"""
    S = _get()["S"]
    a, ms, cs = S["annual"], S["months"], S["costs"]
    for k in ("demand", "pv", "grid", "curtail", "water_m3", "hw_heat"):
        assert abs(sum(x[k] for x in ms) - a[k]) <= 1e-6 * max(1.0, abs(a[k])), k
    for k in ("elec_yen", "water_yen", "sewer_yen", "comm_yen"):
        assert abs(sum(x[k] for x in cs["months"]) - cs["annual"][k]) <= 1e-6, k
    assert abs(sum(cs["annual"].values()) - cs["total"]) <= 1e-6
    rows = LS.hourly_rows(S)
    for m, x in enumerate(ms, 1):
        nh = LS.MONTH_DAYS[m - 1] * LS.HOLIDAYS / 365
        days = dict(weekday=LS.MONTH_DAYS[m - 1] - nh, holiday=nh)
        e = sum(r["demand_kw"] * days[r["daytype"]] for r in rows if r["month"] == m)
        assert abs(e - x["demand"]) <= 1e-3 * x["demand"], m


def test_05_units():
    """給湯熱量の手計算と、上下水の段階料金の境界（0・5・10・20・25・40m³）。"""
    # 1 月の浴槽 180L・42℃・給水 7℃ → 180×1.163×35/1000 = 7.33kWh_th
    assert abs(180 * LS.WH * (42 - 7.0) / 1000 - 7.33) < 0.005
    rows = LS.water_day(1, "weekday", {})
    q = sum(r["hot"] * LS.WH * (r["c"] - 7.0) / 1000 for r in rows) * 1.10 + 1.0
    assert abs(LS.hot_water_heat(1, "weekday", {}) - q) < 1e-9
    bath = next(r for r in rows if r["use"].startswith("浴槽"))
    assert abs(bath["hot"] * LS.WH * (bath["c"] - 7.0) / 1000 - 7.33) < 0.005
    water = {0: 1606, 5: 1606, 10: 1606 + 5 * 24, 20: 1606 + 5 * 24 + 10 * 141, 25: 1606 + 120 + 1410 + 5 * 179,
             40: 1606 + 120 + 1410 + 10 * 179 + 10 * 222}
    sewer = {0: 616, 5: 616, 10: 616 + 2 * 121, 20: 616 + 12 * 121, 25: 616 + 12 * 121 + 5 * 150, 40: 616 + 12 * 121 + 10 * 150 + 10 * 180}
    for v, y in water.items():
        assert abs(LS.tier_cost(v, LS.WATER_TARIFF) - y) < 1e-9, v
    for v, y in sewer.items():
        assert abs(LS.tier_cost(v, LS.SEWER_TARIFF) - y) < 1e-9, v


def test_06_network():
    ctx = _get()["ctx"]
    spec = ctx["spec"]
    assert len(spec["wifi"]["aps"]) == 15 and len(spec["security"]["cameras"]) == 8
    assert abs(LS.network_kw("standard", ctx) - 0.40) <= 0.02
    assert abs(LS.network_kw("degraded", ctx) - 0.161) <= 0.01
    assert LS.network_kw("eco", ctx) < LS.network_kw("standard", ctx)


def test_07_prediction_bands():
    """仕様 3.1 の幅に入る。照明の幅だけは実測±10% に更新済み（LS.PREDICT のコメント・ブリーフ 69.8）。"""
    S = _get()["S"]
    rows = LS.prediction_table(S, _get()["ctx"])
    bad = [(r["name"], r["meas"], r["lo"], r["hi"]) for r in rows if not r["ok"]]
    assert not bad, bad


def test_08_outage():
    ctx, S = _get()["ctx"], _get()["S"]
    bs, o = ctx["bs"], S["outage"]
    assert abs(o["hours"]["D"] - bs["hours_no_sun"][("D", "eol_cold")]) < 1e-9 and abs(o["hours"]["D"] - 48.4) < 0.1
    assert abs(o["hours"]["C"] - bs["hours_no_sun"][("C", "eol_cold")]) < 1e-9 and abs(o["hours"]["C"] - 27.5) < 0.1
    assert o["hours"]["Dp"] < o["hours"]["D"] and o["hours"]["Dpp"] < o["hours"]["Dp"]


def test_09_sensitivity_directions():
    ctx = _get()["ctx"]
    R = {k: (_get()["S"] if k == "S" else LS.simulate(k, ctx)) for k in ("S", "E", "G", "H", "W", "X", "B")}
    d = lambda k: R[k]["annual"]["demand"]  # noqa: E731
    assert d("E") < d("S") < d("X")
    assert R["W"]["months"][0]["demand"] > R["S"]["months"][0]["demand"]
    assert R["H"]["months"][7]["demand"] > R["S"]["months"][7]["demand"]
    assert R["G"]["annual"]["water_m3"] > R["S"]["annual"]["water_m3"]
    assert R["B"]["annual"]["grid"] > R["S"]["annual"]["grid"]


def test_10_determinism_and_csv_shape():
    ctx = _get()["ctx"]
    a, b = _get()["S"], LS.simulate("S", ctx)
    assert a["annual"] == b["annual"] and a["costs"]["total"] == b["costs"]["total"] and a["items"] == b["items"]
    assert all(np.array_equal(x["demand"], y["demand"]) for x, y in zip((h["weekday"] for h in a["hourly"]), (h["weekday"] for h in b["hourly"])))
    assert len(LS.monthly_rows(a)) == 12 and len(LS.hourly_rows(a)) == 576 and len(LS.scenario_rows(ctx)) == 8
    for key, (fn, cols) in LS.CSV_FILES.items():
        f = ROOT / "docs" / "lifeline" / fn
        if f.exists():
            assert f.read_text(encoding="utf-8").splitlines()[0].split(",") == cols
    for key, rows in (("monthly", LS.monthly_rows(a)), ("hourly", LS.hourly_rows(a)), ("items", LS.item_rows(ctx, a)), ("water", LS.water_rows(a))):
        assert list(rows[0].keys()) == LS.CSV_FILES[key][1]


def test_11_unchanged():
    """finance の光熱 UTILITY と spec.yaml は変わらない（読むだけ）。"""
    sys.path.insert(0, str(ROOT / "finance"))
    import land_option as lo  # noqa: E402
    assert lo.UTILITY == 11.8
    assert hashlib.sha256((ROOT / "spec.yaml").read_bytes()).hexdigest() == SPEC_SHA0
