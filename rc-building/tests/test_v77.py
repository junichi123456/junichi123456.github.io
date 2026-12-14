"""v7.7 室内条件・暮らし方・ランドリー機器での空調の再計算。

    python3 -m pytest tests/test_v77.py -q
    python3 -m pytest tests/test_v75.py tests/test_v76.py tests/test_v77.py -q     # 同じプロセスで（差し替えの漏れが v7.5/v7.6 の試験を壊さないこと）
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as H76  # noqa: E402
import hvac_v77 as HV7  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
SHA_FIXED = {"src/hvac_v75.py": "38862b8da61565c98387e8928f0c97f95b3738d4df8f52cc22ca12f1424e13f7",
             "src/hvac_v76.py": "1f31a20744880ef95542cdf185c56022c6180eccb8a2483437a89c05303a960c",
             "docs/hvac_doors_v76.md": "22166d8fc406340f8709d933eba9803b0053941eb21499b9ba5554d43fbc2262",
             "docs/hvac/v76_cases.csv": "2d0fcd874d339d677b2f31e674ea4fa0fe5292f6c426c297011483a7d732e894",
             "docs/hvac_compare_v75.md": "40212065d4ba0800e51218d66ba015dcabaa1f032ab515cc1f01881bb3454c25"}
SHA_FURNITURE = "50cd4e61197ffe970b252d7f9ae88ad942874e50b05222a778a0d0a43397a4d9"
CASES = HV7.CASE_KEYS


@pytest.fixture(scope="module")
def h():
    return House(ROOT)


@pytest.fixture(scope="module")
def D():
    return HV7.collect()


@pytest.fixture(scope="module")
def SC(D):
    return D["c"]


def _sha(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def test_t01_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA


def test_t02_v75_v76_unchanged():
    for rel, sha in SHA_FIXED.items():
        assert _sha(rel) == sha, rel


def test_t03_identity_mode_reproduces_v76(D):
    assert D["ident"]["max_abs"] <= 1e-6
    assert D["ident"]["counts_exact"]
    sc = HV7.identity_rows()
    for k in CASES:
        r, n = H76.case_result(k), sc["rows"][k]
        for f in ("total30", "initial", "d_yen"):
            assert n[f] == pytest.approx(r[f], abs=1e-6), (k, f)
        for f in r["kwh"]:
            assert n["kwh"][f] == pytest.approx(r["kwh"][f], abs=1e-6), (k, f)
        for f in ("n_units", "n_desica", "mc4", "mc5"):
            assert n[f] == r[f]
        assert n["outage"] == r["outage"]


def test_t04_conditions_and_heat_load(D, SC, h):
    ind = SC["ind"]
    assert ind["x_win"] == pytest.approx(PF.abs_humidity(19.0, 45), abs=1e-12) and ind["x_win"] == pytest.approx(6.13, abs=0.01)
    assert ind["x_sum"] == pytest.approx(PF.abs_humidity(25.5, 55), abs=1e-12) and ind["x_sum"] == pytest.approx(11.22, abs=0.01)
    assert ind["t_win"] == 19.0 and ind["t_sum"] == 25.5
    hl = PF.heat_load(h, ind=dict(t_win=19.0, t_sum=25.5, x_win=PF.abs_humidity(19.0, 45), x_sum=PF.abs_humidity(25.5, 55), label="x"))
    en = PF.energy(h, hl)
    bei = PF.bei_estimate(h, hl, en)
    assert SC["hl"]["hum_kwh"] == pytest.approx(hl["hum_kwh"], abs=1e-9)
    assert SC["hl"]["heat_kwh_tb"] == pytest.approx(bei["heat_kwh_tb"], abs=1e-9)
    assert SC["hl"]["cool_kwh_tb"] == pytest.approx(bei["cool_kwh_tb"], abs=1e-9)
    for key, ref in (("hum_kwh", 1702), ("heat_kwh_tb", 8570), ("cool_kwh_tb", 5967)):
        assert SC["hl"][key] == pytest.approx(ref, rel=0.01)
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    assert spec["requirements"]["indoor"]["winter_t"] == [20, 21] or list(spec["requirements"]["indoor"]["winter_t"])[0] == 20


def test_t05_humidity(D, SC):
    for k in ("S0", "S2"):
        v, v6 = SC["rows"][k]["vent"], D["v76"][k]["vent"]
        assert v["n_hum"] <= SC["rows"][k]["n_desica"]
        assert v["rh_winter_design"] >= 44.95 and v["dehum_cap_ok"]
        assert v6["n_hum"] == 3 and v6["rh_winter_design"] == pytest.approx(52.6, abs=0.1)
    assert SC["ref40"]["n_desica"] == 3 and SC["ref40"]["rh"] == 40
    assert SC["ref40"]["x_sum"] == pytest.approx(PF.abs_humidity(25.5, 40), abs=1e-9)
    assert SC["rows"]["S2"]["vent"]["rh27"] >= 40.0


def test_t06_schedules(SC):
    assert SC["sched_ok"] == dict(gym=True, theater=True)
    s6, s7 = SC["sched"]["v76"], SC["sched"]["v77"]
    assert s7["theater_kwh"]["weekday"] == pytest.approx(1.4) and s7["theater_kwh"]["holiday"] == pytest.approx(2.45) and s7["theater_kwh"]["guest"] == pytest.approx(1.4)
    assert s6["theater_kwh"] == s7["theater_kwh"] or (s6["theater_kwh"]["weekday"] == pytest.approx(s7["theater_kwh"]["weekday"]) and s6["theater_kwh"]["holiday"] == pytest.approx(s7["theater_kwh"]["holiday"]))
    assert s6["gym_kwh"]["weekday"] == pytest.approx(s7["gym_kwh"]["weekday"]) and s6["gym_kwh"]["holiday"] == pytest.approx(s7["gym_kwh"]["holiday"])
    for ws in s7["theater_light"].values():
        for a, b in ws:
            assert 10.0 <= a and b <= 18.0
    for ev in s7["theater_events"].values():
        for _, a, b in ev:
            assert 10.0 <= a and b <= 18.0
    for ev in s7["gym_events"].values():
        for _, a, b in ev:
            assert 6.0 <= a and b <= 12.0
    for ws in s7["gym_light"].values():
        for a, b in ws:
            assert 6.0 <= a and b <= 12.0
    assert s7["guest"][1] >= 10.0 and s7["guest"][2] <= 18.0
    assert SC["rows"]["S2"]["zone_hours"]["ジム"] == pytest.approx(HV7.collect()["v76"]["S2"]["zone_hours"]["ジム"], abs=0.01)
    assert SC["rows"]["S2"]["zone_hours"]["シアター"] < HV7.collect()["v76"]["S2"]["zone_hours"]["シアター"]


def test_t07_env_restores():
    saved = [(o, a, getattr(o, a)) for o, a in HV7._STATE]
    with HV7.env(laundry="L1") as (p, b):
        assert LS.GUEST_THEATER == (1.4, 16.0, 18.0)
        assert V.annual is HV7.annual77 and LS.light_profile is not HV7._ORIG_LP
    for o, a, v in saved:
        assert getattr(o, a) is v, a
    with pytest.raises(RuntimeError):
        with HV7.env(laundry="L2a"):
            assert LS.APPLIANCES is not saved[[a for _, a, _ in saved].index("APPLIANCES")][2]
            raise RuntimeError("x")
    for o, a, v in saved:
        assert getattr(o, a) is v, a
    # 入れ子
    with HV7.env(laundry="L1"):
        mid = [(o, a, getattr(o, a)) for o, a in HV7._STATE]
        with HV7.env({"laundry.mix.winter": 0.0}, laundry="L0"):
            assert LS.GUEST_THEATER == (1.4, 16.0, 18.0)
        for o, a, v in mid:
            assert getattr(o, a) is v, a
    for o, a, v in saved:
        assert getattr(o, a) is v, a


def test_t08_winter_aux(SC):
    for k in ("S0", "S1", "S2", "S0o"):
        r = SC["rows"][k]
        sc_ids = {nid for nid, ok in r["scope"].items() if ok}
        for m in r["winter_measures"]:
            assert m["id"] in sc_ids
            assert m["T"] < 18.0
        got = {m["id"] for m in r["winter_measures"]}
        for nid, t in r["temps_w"].items():
            if t < 18.0 and nid in sc_ids:
                assert nid in got
            if nid not in sc_ids:
                assert nid not in got
    # 目標 18.0: need = H_tot × (18 − T)
    with HV7.env(laundry="L1") as (p, b):
        ctx = H76.case_ctx("S2", HV7.over76_of(p))
        ut = V.unconditioned_temps(ctx, "B", "winter")
        m = next(x for x in ut["measures"] if "階段" in x["id"])
        assert m["need_kw"] == pytest.approx(ut["H_tot"][m["id"]] * (18.0 - m["T"]) / 1000.0, rel=1e-12)
    assert any(not v for v in SC["rows"]["S2"]["scope"].values())          # 範囲外の室がある
    assert SC["rows"]["S2"]["out_scope_cold"]


def test_t09_summer_h7(SC):
    r = SC["rows"]["S0"]
    over = [nid for nid, t in r["temps_s"].items() if r["scope"][nid] and t > 27.0 + 1e-9]
    assert sorted(m["id"] for m in r["summer_measures"]) == sorted(over)
    assert "1F 浴室" in over and r["t_max_scope"] > 27.0
    for m in r["summer_measures"]:
        assert m["ok"] == (m["need_kw"] <= 0.5)
    assert r["extra"]["aux_summer"] == pytest.approx(sum(m["kwh"] for m in r["summer_measures"]))
    assert r["extra"]["aux_summer"] > 0
    assert SC["rows"]["S3"]["gates"]["H7"] is True


def test_t10_h6_thresholds(SC):
    with HV7.env(laundry="L1") as (p, b):
        ctx = H76.case_ctx("S1", HV7.over76_of(p))
        cr = ctx["p"]["criteria"]
        assert cr["t_hab_noac_min_w"] == 18.0 and cr["t_hab_noac_max_s"] == 27.0
        tw = V.unconditioned_temps(ctx, "B", "winter")["temps"]["2F 図書室"]
        ts = V.unconditioned_temps(ctx, "B", "summer")["temps"]["2F 図書室"]
        hn = H76.hab_noac(ctx)["rooms"]["図書室"]
        assert hn["ok_w"] == (tw >= 18.0) and hn["ok_s"] == (ts <= 27.0)
        h6 = (tw >= 18.0) and (ts <= 27.0)
    assert SC["rows"]["S1"]["gates"]["H6"] == h6 or SC["rows"]["S1"]["hab"]["ok"] == h6


def test_t11_annual77(SC):
    for k in ("S0", "S2", "S3"):
        r = SC["rows"][k]
        assert all(v >= 0 for v in r["kwh"].values())
    with HV7.env(laundry="L1") as (p, b):
        for k, base in (("S2", "B"), ("S3", "A")):
            ctx = H76.case_ctx(k, HV7.over76_of(p))
            a = V.annual(ctx, base)
            o = HV7._ORIG_ANNUAL(ctx, base)
            L = a["extra"]["laundry"]
            diff = a["total"] - o["total"]
            assert diff == pytest.approx(a["extra"]["aux_summer"] + L["d_heat_kwh"] + L["d_cool_kwh"] + L["d_hum_kwh"] + L["d_dehum_kwh"], abs=1e-6)
            assert all(v >= 0 for v in a["items"].values())


def test_t12_simulate_case77(SC, D):
    sp = SC["life"]["sp"]
    for k in CASES:
        r = SC["rows"][k]
        assert r["d_yen"] == pytest.approx(r["life_total_yen"] - sp["yen"], abs=1e-6)
    # 同一性モードでは S66' = S66、d_yen は V.simulate_case と一致
    idn = HV7.identity_rows()
    assert idn["life"]["sp"]["yen"] == pytest.approx(D["v76_life"]["yen"], abs=1e-6)
    assert idn["rows"]["S2"]["d_yen"] == pytest.approx(H76.case_result("S2")["d_yen"], abs=1e-6)
    assert D["v76_life"]["yen"] == pytest.approx(LS.simulate("S66", V.context())["costs"]["total"], abs=1e-6)


def test_t13_decide(SC, D):
    rows = [SC["rows"][k] for k in H76.params()["candidates"]]
    assert SC["dec"]["case"] == H76.decide_v76(rows, H76.params(), "strict")["case"]
    assert SC["dec_ref"]["case"] == H76.decide_v76(rows, H76.params(), "coincident")["case"]
    import copy
    rows2 = copy.deepcopy(rows)
    rec = SC["dec"]["case"]
    next(r for r in rows2 if r["case"] == rec)["gates"]["H8"] = False
    assert H76.decide_v76(rows2, H76.params(), "strict")["case"] != rec
    rows3 = copy.deepcopy(rows)
    for r in rows3:
        r["gates"]["H7"] = False
    assert H76.decide_v76(rows3, H76.params(), "strict")["case"] is None


def test_t14_laundry_amounts():
    p = HV7.make_params()
    for k in ("L1", "L2a", "L2b"):
        a = HV7.laundry_amounts(p, k)
        assert a["kg_wash"] == 20 and a["kg_dry"] == 5 and a["kg_hang"] == 15 and a["n_load"] == 1
    a0 = HV7.laundry_amounts(p, "L0")
    assert a0["kg_dry"] == 10 and a0["kg_hang"] == 0 and a0["kg_wash"] == 10
    assert a0["E_day"] == pytest.approx(10 * 0.010 + 10 * 0.15)
    assert HV7.laundry_amounts(p, "L1")["E_day"] == pytest.approx((20 * 0.010 + 5 * 0.15) / 2)
    assert HV7.laundry_amounts(p, "L2b")["E_day"] == pytest.approx((20 * 0.010 + 5 * 0.55) / 2)
    b = HV7.laundry_amounts(p, "L2a")
    assert b["t_run"] == 2.5 and b["P_run"] == pytest.approx(5 * 0.15 / 2.5) and b["Q_room"] == pytest.approx(0.3)
    c = HV7.laundry_amounts(p, "L2b")
    assert c["Q_room"] == pytest.approx(5 * 0.55 / 1.0 * 0.10)
    assert b["W_hang"] == pytest.approx(7.5) and b["g_hang"] == pytest.approx(7.5 / 8)
    assert b["hang_check"].startswith("物干しパイプ")
    p2 = HV7.make_params({"laundry.dryer_share": 0.35})
    assert HV7.laundry_amounts(p2, "L2a")["n_load"] == 2
    with pytest.raises(ValueError):
        HV7.laundry_amounts(p, "gas")


def test_t15_laundry_humidity(SC):
    lc = SC["lcmp"]
    p = SC["p"]
    with HV7.env(laundry="L1") as (pp, b):
        ctx = H76.case_ctx("S2", HV7.over76_of(pp))
        q_L = V._tr_flow(ctx, V.case_Q(ctx, "B"))["1F ランドリー"]
    for k in ("L1", "L2a", "L2b"):
        e = lc["evs"][k]
        for s, mix, xh in (("winter", 0.3, SC["ind"]["x_win"]), ("summer", 0.0, SC["ind"]["x_sum"]), ("mid", 0.0, PF.abs_humidity(22.0, 50))):
            x = e["am"]["rooms"][s]
            assert x["q_L"] == pytest.approx(q_L, rel=1e-9)
            g_L = e["am"]["g_hang"] * (1 - mix)
            e_ex = max(0.0, 1.2 * q_L * (PF.abs_humidity(x["T_L"], 65) - xh) / 1000.0)
            d = max(0.0, g_L - e_ex)
            assert x["e_ex"] == pytest.approx(e_ex, rel=1e-9) and x["d"] == pytest.approx(d, rel=1e-9) and x["L_day"] == pytest.approx(d * 8.0, rel=1e-9)
            assert x["ok"] == (x["L_day"] <= 18.0)
    assert lc["evs"]["L0"]["am"]["kwh_dh"] == 0.0
    assert p["laundry"]["rh_max"] == 65


def test_t16_laundry_decision(SC):
    lc = SC["lcmp"]
    d = lc["decision"]
    assert d["case"] in ("L2a", "L2b")
    p = SC["p"]
    ok = [k for k in ("L2a", "L2b") if all(d["rows"][k][f] for f in ("F1", "F2", "F3"))]
    assert sorted(ok) == ["L2a", "L2b"]
    t = {k: d["rows"][k]["total30"] for k in ok}
    lo, hi = min(t, key=t.get), max(t, key=t.get)
    margin = (t[hi] - t[lo]) / t[hi] * 100.0
    if margin >= p["decision"]["tie_pct"]:
        assert d["case"] == lo
    # 規則の純関数（同等のとき貫通の少ない方）
    evs = {k: dict(v) for k, v in lc["evs"].items()}
    evs2 = {k: dict(v, hv=dict(v["hv"], total_kwh=v["hv"]["total_kwh"])) for k, v in evs.items()}
    d2 = HV7.decide_laundry(p, evs2)
    assert d2["case"] == d["case"]
    l2b = dict(evs2["L2b"], layout=dict(evs2["L2b"]["layout"], F3=False))
    assert HV7.decide_laundry(p, dict(evs2, L2b=l2b))["case"] == "L2a"
    la = dict(evs2["L2a"], layout=dict(evs2["L2a"]["layout"], F1=False))
    assert HV7.decide_laundry(p, dict(evs2, L2a=la))["case"] == "L2b"
    assert "gas" not in d["rows"]
    assert p["laundry_cases"]["gas"]["feasible"] is False
    # F1: W の和＋隙間 ≦ 1350、通路 ≧ 900、F3
    for k in ("L2a", "L2b"):
        y = lc["evs"][k]["layout"]
        assert y["span"] + 0 <= 1350 and y["aisle"] >= 900 and y["F1"] and y["F3"]
    assert lc["evs"]["L2a"]["layout"]["span"] == 600 + 600 + 75 and lc["evs"]["L2b"]["layout"]["span"] == 600 + 650 + 75
    assert lc["evs"]["L2b"]["layout"]["aisle"] == 2300 - 750
    assert len(lc["evs"]["L2b"]["layout"]["sleeves"]) == 2 and all(s["ok"] for s in lc["evs"]["L2b"]["layout"]["sleeves"])
    # AW-14 の寸法が layout_v61 の窓表と一致
    src = (ROOT / "src" / "layout_v61.py").read_text(encoding="utf-8")
    assert "('1F', 'W', 7425, 8325, 1500, 800, 'FIX高窓（ランドリー）AW-14')" in src
    assert HV7.AW14 == dict(u0=7425.0, u1=8325.0, z0=1500.0, z1=2300.0)


def test_t17_diff_and_life_tables(D, SC):
    cols, rows = HV7.csv_tables()["v77_diff.csv"]
    for k in CASES:
        sub = [r for r in rows if r["ケース"] == k]
        assert sub
        r6 = H76.case_result(k)
        t30 = next(r for r in sub if r["指標"] == "30 年 万円")
        assert t30["v7.6"] == pytest.approx(round(r6["total30"], 1), abs=1e-9)
        assert t30["v7.7"] == pytest.approx(round(SC["rows"][k]["total30"], 1), abs=1e-9)
        assert t30["差"] == pytest.approx(round(round(SC["rows"][k]["total30"], 1) - round(r6["total30"], 1), 2), abs=0.011)
        for n in ("初期 万円", "合計 kWh", "デシカ台数", "停電 曇天 運転台数"):
            assert any(r["指標"] == n for r in sub)
    cols, life = HV7.csv_tables()["v77_life.csv"]
    names = [r["行"] for r in life]
    assert len(life) == 4 and names[0].startswith("S66（") and names[1].startswith("S66'") and "推奨" in names[2] and "v7.6 推奨" in names[3]
    assert life[0]["年額 円"] == pytest.approx(round(LS.simulate("S66", V.context())["costs"]["total"], 0))
    for r in life:
        if "年額 円" in r and r["年額 円"] != "":
            assert r["(D−ライフライン)÷13 円/月"] == pytest.approx(round(LS.per13_yen(LS._existing_d0(), r["年額 円"]), 0), abs=1.0)


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_t18_docs(D, SC):
    for fn in ("conditions", "cases", "diff", "zones", "temps", "laundry", "laundry_cases", "life", "sensitivity"):
        assert (ROOT / "docs" / "hvac" / f"v77_{fn}.csv").exists()
    for fn in ("compare", "energy", "temps", "schedule", "laundry"):
        assert (ROOT / "docs" / f"hvac_v77_{fn}.png").exists()
    rows = list(csv.DictReader(open(ROOT / "docs/hvac/v77_cases.csv", encoding="utf-8")))
    assert len(rows) == 6
    rec = SC["dec"]["case"]
    assert [r["ケース"] for r in rows if r["推奨（本判定）"] == "1"] == ([rec] if rec else [])
    assert len([r for r in rows if r["参考推奨（同時ピーク）"] == "1"]) == (1 if SC["dec_ref"]["case"] else 0)
    r = SC["rows"][rec]
    md, rd, br = _read("docs/hvac_conditions_v77.md"), _read("README.md"), _read("docs/kawazanyo_design_brief_v3.md")
    for name, t in (("md", md), ("readme", rd), ("brief", br)):
        assert f"推奨は {rec}" in t, name
        assert f"{round(r['total30']):,}" in t, name
        for w in ("finance 未反映", "stale_note_v77", "±30%", "メーカー見積なし"):
            assert w in t, (name, w)
    assert HV7.SOUND_NOTE.split("（")[0] in md
    assert br.count("\n## 83. ") == 1 and br.count("\n## 82. ") == 1 and br.count("\n## 81. ") == 1
    assert md.count("## 15. 差異") == 1 and "不可（ガスなし）" in _read("docs/hvac/v77_laundry_cases.csv")
    assert "**v7.7**" in rd and "hvac_conditions_v77.md" in rd and "python3 src/hvac_v77.py --write" in rd and "tests/test_v77.py" in rd
    for kk in ("U1", "U12", "A1", "A18"):
        assert kk in md


def test_t19_png():
    from PIL import Image
    for fn in ("compare", "energy", "temps", "schedule", "laundry"):
        im = Image.open(ROOT / "docs" / f"hvac_v77_{fn}.png").convert("RGB")
        assert im.width >= 1200
        for c in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)):
            assert min(im.getpixel(c)) >= 250
    src = (ROOT / "src" / "hvac_v77.py").read_text(encoding="utf-8")
    assert "get_legend() is None" in src and not re.search(r"(?<!get_)legend\(", src)


def test_t20_render_log():
    d = json.loads(_read("dist/render/render_log.json"))
    assert d["stale_since"] == "v7.0"
    for k in ("stale_note_v75", "stale_note_v76", "stale_note_v77"):
        assert k in d
    assert d["stale_note_v77"] == HV7.STALE_V77


def test_t21_deterministic():
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        HV7.write(Path(a))
        HV7.write(Path(b))
        names = ["hvac_conditions_v77.md"] + [f"hvac/{p.name}" for p in sorted((Path(a) / "docs" / "hvac").glob("v77_*.csv"))]
        assert len(names) == 10
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb, n
            assert ba == (ROOT / "docs" / n).read_bytes(), n
            assert b"\r" not in ba


def test_t22_spec_types():
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec["hvac_v77"]
    assert p["version"] == "v7.7" and set(p["laundry_cases"]) == {"L0", "L1", "L2a", "L2b", "gas"}
    assert len(spec["hvac_v76"]["cases"]) == 6 and isinstance(spec["hvac_v75"], dict)
    fh3 = next(f for f in spec["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)
    assert spec["requirements"]["indoor"]["winter_t"][0] == 20
    assert p["schedules"]["appliances"]["ジム: トレッドミル"]["weekday"] == [[0.5, 7.0, 7.75], [0.5, 9.0, 9.75]]
    assert HV7.params()["laundry"]["dryer_share"] == 0.25


def test_t23_production_layout_unchanged(h):
    r = next(x for x in h.rooms if x.floor == "1F" and x.name == "ランドリー")
    assert tuple(r.rect) == (100, 7200, 5300, 8550)
    assert _sha("src/furniture.py") == SHA_FURNITURE
