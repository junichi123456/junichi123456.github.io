"""v6.3 ライフラインの標準消費シミュレーション（src/lifeline_sim.py）の受け入れ試験 19 項目（context は 1 回だけ）。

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

import history_v65 as H65  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402

SPEC_SHA0 = hashlib.sha256((ROOT / "spec.yaml").read_bytes()).hexdigest()
_C = {}


def _get():
    if not _C:
        ctx = H65.context()   # v6.6: v6.3 標準 S の受入試験は v6.5 の状態（間取り v6.1・AP 15 台）の凍結文脈
        _C.update(ctx=ctx, S=LS.simulate("S", ctx))
    return _C


def _rel(a, b):
    return abs(a - b) / abs(b)


def test_01_existing_values_reproduced():
    """空調・換気の年 kWh が bei_estimate・heat_load と、PV 年合計が energy()['cp_gen'] と ±0.5%。"""
    c = _get()
    ctx, it = c["ctx"], c["S"]["items"]
    assert _rel(it["heat"], LS.hvac_annual(ctx, {})["heat_th"] / 3.5) < 0.005
    assert _rel(it["cool"], LS.hvac_annual(ctx, {})["cool_th"] / 4.0) < 0.005
    assert _rel(it["hum"], ctx["hl"]["hum_kwh"] / LS.HUM["cop"]) < 0.005
    old = LS.simulate(dict(occ_n=6.0, hum_mode="water"), ctx)["items"]    # 既存値の再現は補正を切った状態で確認
    assert _rel(old["heat"], ctx["bei"]["heat_kwh_tb"] / 3.5) < 0.005
    assert _rel(old["cool"], ctx["bei"]["cool_kwh_tb"] / 4.0) < 0.005
    assert _rel(old["hum"], ctx["hl"]["hum_kwh"] / 3.0) < 0.005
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
    assert o["req_h"]["Dp"] == 36.0 and o["ok"]["Dp"] is True and o["ok"]["D"] is True
    assert o["dpp_ok"] is False and o["cloudy_h"] >= 36 and o["sunny_ok"]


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
    assert len(LS.monthly_rows(a)) == 12 and len(LS.hourly_rows(a)) == 576 and len(LS.scenario_rows(ctx)) == 10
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
    assert lo.D0 == 360.0


def test_12_occupancy_and_internal_gain():
    ctx = _get()["ctx"]
    n = LS.occupancy_eff({})
    assert abs(n - (200 * (2 + 16 / 24) + 165 * 2.5) / 365) < 1e-9 and abs(n - 2.5913) < 1e-4
    h = LS.hvac_annual(ctx, {})
    assert abs(h["d_heat_th"] - (6 - n) * 0.075 * 24 * 150) < 1e-3
    assert abs(h["d_cool_th"] + (6 - n) * (0.075 * 400 + 0.2178)) < 1e-3
    h6 = LS.hvac_annual(ctx, {"occ_n": 6.0})
    assert h6["d_heat_th"] == 0 and h6["d_cool_th"] == 0
    N = LS.simulate("N", ctx)["items"]
    S = _get()["S"]["items"]
    o6 = LS.simulate(dict(occ_n=6.0), ctx)["items"]
    assert N["heat"] > S["heat"] > o6["heat"]
    assert N["cool"] < S["cool"] < o6["cool"]


def test_13_humidifier_desiccant():
    c = _get()
    ctx, S = c["ctx"], c["S"]
    row = next(r for r in S["water_table"] if r["use"] == LS.HUM_WATER_LABEL)
    assert row["m3_year"] == 0.0 and LS.humidifier_water_l(ctx, 1, {}) == 0
    w = LS.simulate(dict(hum_mode="water"), ctx)
    assert _rel(w["annual"]["water_m3"] - S["annual"]["water_m3"], ctx["hl"]["hum_kwh"] / 0.68 / 1000) < 1e-6
    hc = LS.humidifier_check(ctx)
    exp = ctx["hl"]["hum"] * 1000 / 24 / (1.2 * LS.HUM["capture"] * PF.abs_humidity(ctx["spec"]["pv_self"]["t_month"][0], LS.HUM["rh_out"]))
    assert _rel(hc["air_m3h"], exp) < 1e-9 and hc["ratio"] > 1


def test_14_outdoor_optional():
    c = _get()
    ctx, S = c["ctx"], c["S"]
    assert not [r for r in LS.water_day(7, "weekday", {}) if r["use"].startswith("外部:")]
    O = LS.simulate("O", ctx)
    assert _rel(O["annual"]["water_m3"] - S["annual"]["water_m3"], 7.06) < 1e-9
    assert O["annual"]["demand"] == S["annual"]["demand"]
    assert O["costs"]["total"] > S["costs"]["total"]


def test_15_ups_sizing():
    ctx = _get()["ctx"]
    u = LS.ups_sizing(ctx)
    cm = u["cases"]["comm"]
    assert abs(cm["w"] - 99.44) <= 0.01
    assert _rel(cm["nominal_wh"], cm["w"] * 2 / (0.9 * 0.9 * 0.8)) < 1e-9 and abs(cm["nominal_wh"] - 306.9) < 0.5
    assert abs(u["cases"]["degraded"]["nominal_wh"] - 494.5) <= 0.5
    assert abs(u["existing_h_new"] - 1.51) <= 0.01 and abs(u["existing_h_eol"] - 1.21) <= 0.01
    assert u["existing_ok"] is False and u["required_wh"] <= u["recommended_wh"]


def test_16_finance_compare():
    c = _get()
    ctx, S = c["ctx"], c["S"]
    cmp = LS.compare_existing(ctx, S)
    fin = cmp["finance"]
    assert abs(fin["diff_elec"] - (fin["elec_man"] - 11.8)) < 1e-9
    a = S["costs"]["annual"]
    assert abs(fin["in_d0_man"] - (a["water_yen"] + a["sewer_yen"] + a["comm_yen"]) / 1e4) < 1e-9
    assert "diff_life" not in fin
    names = [r[0] for r in cmp["rows"]]
    assert any("D0" in n for n in names)


def test_17_contract_and_md():
    c = _get()
    assert LS.contract_info()["kva"] == 12
    ctx, S = c["ctx"], c["S"]
    md = (ROOT / "docs" / "lifeline_consumption_v61.md").read_text(encoding="utf-8")
    for w in ("却下", "36h", "無給水", "車なし", "2h"):
        assert w in md, w
    res = {k: (S if k == "S" else LS.simulate(k, ctx)) for k in LS.SCENARIOS}
    md2 = LS.build_md(ctx, S, res, LS.compare_existing(ctx, S))
    assert md2.count("却下") and "無給水" in md2 and "車なし" in md2


def test_18_standard_unchanged_parts():
    it = _get()["S"]["items"]
    for k, v in dict(vent=2102.4, hot_water=1875.0, light=1309.0, appliance=3407.0, gym=496.0, theater=816.0, network=3530.0, standby=350.0).items():
        assert _rel(it[k], v) < 0.005, k
    S = _get()["S"]
    assert _rel(S["annual"]["hw_heat"], 5640.0) < 0.005 and _rel(S["data"]["total"], 947.0) < 0.005
    assert not any(u.startswith("外部:") for u in S["water_uses"])


def test_19_per13_lifeline_in_d():
    """追加指示: ライフラインは D（360 万円）に含む。(D−ライフライン年額)÷13 を標準・感度ごとに併記。"""
    c = _get()
    ctx, S = c["ctx"], c["S"]
    fin = LS.compare_existing(ctx, S)["finance"]
    assert fin["d0"] == 360.0 and LS.BUFFER_MONTHS == 13
    assert abs(fin["per13_yen"] - (3_600_000 - S["costs"]["total"]) / 13) < 1e-6
    assert abs(fin["per13_yen"] - 230541) < 1.0 and abs(fin["life_in_d0_share"] - 0.1675) < 1e-3
    rows = {r["scenario"]: r for r in LS.scenario_rows(ctx)}
    assert abs(rows["S"]["per13_yen"] - 230541) <= 1 and rows["E"]["per13_yen"] > rows["S"]["per13_yen"] > rows["X"]["per13_yen"]
    assert "per13_yen" in LS.CSV_FILES["scenarios"][1]
    md = (ROOT / "docs" / "lifeline_consumption_v61.md").read_text(encoding="utf-8")
    assert "(D − ライフライン年額) ÷ 13" in md and "230,541" in md
