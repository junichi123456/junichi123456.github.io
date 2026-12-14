"""v7.6 扉の廃止と空調の簡略化の試算。

    python3 -m pytest tests/test_v76.py -q
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as HV6  # noqa: E402
import layout_v69 as L69  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
SHA_V75 = {"src/hvac_v75.py": "38862b8da61565c98387e8928f0c97f95b3738d4df8f52cc22ca12f1424e13f7",
           "docs/hvac_compare_v75.md": "40212065d4ba0800e51218d66ba015dcabaa1f032ab515cc1f01881bb3454c25",
           "docs/hvac/v75_cases.csv": "abead22cf0434324c36dad2ab58f3fa55dcb6bbd6d95b0a40986599301a4ae63"}


@pytest.fixture(scope="module")
def h():
    return House(ROOT)


@pytest.fixture(scope="module")
def base():
    return HV6.base_ctx()


@pytest.fixture(scope="module")
def D():
    return HV6.collect()


def test_t01_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA


def test_t02_s0_reproduces_v75(D, base):
    s0, a0 = D["rows"]["S0"], D["rows"]["A0"]
    k = V.costs(base, "B")
    assert s0["total30"] == pytest.approx(k["total30"], abs=1e-6)
    assert s0["initial"] == pytest.approx(k["initial_total"], abs=1e-6)
    assert s0["n_units"] == 9 and s0["n_desica"] == 2 and s0["Q_design"] == 360
    rows = list(csv.DictReader(open(ROOT / "docs/hvac/v75_cases.csv", encoding="utf-8")))
    txt = open(ROOT / "docs/hvac/v75_cases.csv", encoding="utf-8").read()
    assert f"{round(s0['total30'], 1)}" in txt or f"{s0['total30']:.1f}" in txt
    ka = V.costs(base, "A")
    assert a0["total30"] == pytest.approx(ka["total30"], abs=1e-6)
    assert f"{a0['total30']:.1f}" in txt


def test_t03_door_changes_exist():
    dcs = HV6.door_changes()
    assert [d["id"] for d in dcs] == [f"DC-{i}" for i in range(1, 8)]
    parts = {(p[0], p[1], p[2], p[3]): p for p in L69.PARTS}
    for did, key, k, uu in (("DC-1", ("2F", "x", 3775, 100), 0, (1200, 2000)), ("DC-2", ("2F", "x", 3775, 100), 1, (3400, 4200)),
                            ("DC-3", ("2F", "x", 5375, 8300), 0, (8600, 9600)), ("DC-6", ("2F", "x", 5375, 8300), 1, (11300, 12100))):
        d = next(x for x in dcs if x["id"] == did)
        door = parts[key][6][k]
        assert (door[0], door[1]) == uu == (d["u0"], d["u1"])
    assert ("2F", "y", 10650, 5425, 7000) == parts[("2F", "y", 10650, 5425)][:5]
    ts40 = [o for o in L69.OPENINGS if o[0] == "2F" and o[1] == "Y3" and "Ts-40" in o[5]]
    d5 = next(x for x in dcs if x["id"] == "DC-5")
    assert len(ts40) == 1 and (ts40[0][2], ts40[0][3], ts40[0][4]) == (d5["u0"], d5["u1"], d5["h"])
    p7 = parts[("1F", "x", 8600, 100)]
    assert (1200, 2000) == tuple(p7[6][0][:2])


def test_t04_production_layout_unchanged(h):
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    assert spec["building"]["layout"] == "v6.9"
    names = {r.name for r in h.rooms}
    assert {"前室（音響ロック）", "機材収納（シアター）", "収納（脱衣）"} <= names and "前室・機材（シアター）" not in names


def test_t05_room_closure(D):
    s0 = D["rows"]["S0"]["ctx"]["rooms"]
    for k in ("S1", "S2", "S3", "S0o"):
        r = D["rows"][k]["ctx"]["rooms"]
        if k == "S0o":
            assert len(r) == len(s0)
            continue
        assert len(r) == len(s0) - 1
        for f in ("UA", "area", "vol"):
            assert sum(n[f] for n in r) == pytest.approx(sum(n[f] for n in s0), rel=1e-9)
        assert sum(sum(n["win"].values()) for n in r) == pytest.approx(sum(sum(n["win"].values()) for n in s0), rel=1e-9)
    r = D["rows"]["S1"]["ctx"]["rooms"]
    assert next(n for n in r if n["id"] == "2F 前室・機材（シアター）")["area"] == pytest.approx(6.61, abs=0.01)
    assert next(n for n in r if n["id"] == "1F 収納ラック（ランドリー）")["area"] == pytest.approx(3.30, abs=0.01)
    sh = lambda k: sum(x["heat_W"] for x in V.zone_loads(D["rows"][k]["ctx"], "A"))
    assert abs(sh("A0") - 5578) <= 1 and abs(sh("S3") - 5578) <= 1


def test_t06_open_model(D):
    om = HV6.params()["open_model"]
    assert HV6.open_H(800, 2000, om) == pytest.approx(101.4, abs=0.5)
    assert HV6.open_H(1000, 2000, om) == pytest.approx(126.7, abs=0.5)
    assert HV6.open_H(1600, 2000, om) == pytest.approx(2 * HV6.open_H(800, 2000, om), rel=1e-9)
    assert HV6.open_H(800, 4000, om) == pytest.approx(HV6.open_H(800, 2000, om) * 2 ** 1.5, rel=1e-9)
    assert len([o for o in D["opens_v69"] if o["kind"] == "既存"]) == 7
    ctx = D["rows"]["S1"]["ctx"]
    nm = lambda i: ctx["rooms"][i]["id"]
    pairs = {frozenset((nm(o["i"]), nm(o["j"]))) for o in D["opens"] if o["kind"] == "DC"}
    assert frozenset(("2F 図書室", "2F 廊下（西）")) in pairs
    assert frozenset(("2F 前室・機材（シアター）", "2F 廊下（東）")) in pairs
    assert frozenset(("1F ランドリー", "1F 収納ラック（ランドリー）")) in pairs
    HV6._CC.clear()
    c0 = HV6.case_ctx("S0")
    c1 = HV6.case_ctx("S0o", {"open_model.k_open": 0.0})
    t0 = V.unconditioned_temps(c0, "B", "winter")["temps"]
    t1 = V.unconditioned_temps(c1, "B", "winter")["temps"]
    assert all(abs(t0[k] - t1[k]) < 1e-9 for k in t0)
    HV6._CC.clear()
    HV6._CR.clear()


def test_t07_open_cooling_once(D):
    ctx = D["rows"]["S2"]["ctx"]
    before = [r["cool_W"] for r in V.zone_loads(ctx, "B")]
    HV6.zone_rows(ctx, "B")
    HV6.zone_rows(ctx, "B")
    assert before == [r["cool_W"] for r in V.zone_loads(ctx, "B")]
    assert all(r["cool_open_W"] == 0 for r in V.zone_loads(D["rows"]["S0"]["ctx"], "B"))


def test_t08_h6(D):
    s1 = D["rows"]["S1"]
    cr = HV6.params()["criteria"]
    t = s1["hab"]["rooms"]["図書室"]
    exp = t["winter"] >= cr["t_hab_noac_min_w"] and t["summer"] <= cr["t_hab_noac_max_s"]
    assert s1["gates"]["H6"] == exp
    assert D["rows"]["S0"]["gates"]["H6"] and D["rows"]["S2"]["gates"]["H6"]
    assert D["rows"]["S0"]["hab"]["rooms"] == {} and D["rows"]["S2"]["hab"]["rooms"] == {}


def test_t09_capacity(D):
    sz = D["rows"]["S0"]["ctx"]["cfg"]["sizing"]
    for k in ("S0", "S0o", "S1", "S2"):
        for r in D["rows"][k]["zl"]:
            if r["is_zone"]:
                assert r["unit_kw_cool"] * r["n_units"] >= r["cool_W"] * sz["cool_margin"] / 1000.0 - 1e-9
                assert r["unit_kw_heat"] * sz["low_temp_derate"] * r["n_units"] >= r["heat_W"] * sz["pull_up"] / 1000.0 - 1e-9


def test_t10_coincident(D):
    a0, s3 = D["coin"]["A0"], D["coin"]["S3"]
    assert s3["cool_c"] <= s3["cool_sum"] + 1e-6
    assert abs(a0["heat"] - s3["heat"]) <= 1
    assert abs(s3["cool_sum"] - a0["cool_sum"]) / a0["cool_sum"] < 0.01
    assert D["rows"]["S3"]["gates"]["H3"] == D["rows"]["A0"]["gates"]["H3"]


def _row(case, t30, g, n=5, cl=1, free=1.0):
    return dict(case=case, total30=t30, gates=g, n_equip=n, cloudy_units=cl, free_m2=free)


def test_t11_decide_pure():
    cfg = HV6.params()
    ok = dict(H1=True, H2=True, H3=True, H4=True, H5=True, H6=True)
    bad = dict(ok, H6=False)
    d = HV6.decide_v76([_row("S1", 1000, bad), _row("S2", 1500, ok), _row("S3", 1400, dict(ok, H3c=True))], cfg)
    assert d["case"] == "S2" or d["case"] == "S3"
    assert "S1" not in [d["case"]]
    assert HV6.decide_v76([_row("S1", 1000, ok), _row("S2", 1500, ok), _row("S3", 1600, ok)], cfg)["case"] == "S1"
    assert HV6.decide_v76([_row("S1", 1000, ok, n=10), _row("S2", 1050, ok, n=8), _row("S3", 1900, bad)], cfg)["case"] == "S2"
    assert HV6.decide_v76([_row("S1", 1000, ok, n=8, cl=1), _row("S2", 1050, ok, n=8, cl=3)], cfg)["case"] == "S2"
    assert HV6.decide_v76([_row("S1", 1000, bad), _row("S2", 1050, bad)], cfg)["case"] is None
    a = dict(ok, H3=False, H3c=True)
    rows = [_row("S2", 1500, ok, n=11), _row("S3", 1450, a, n=3)]
    assert HV6.decide_v76(rows, cfg, "strict")["case"] == "S2"
    assert HV6.decide_v76(rows, cfg, "coincident")["case"] == "S3"


def test_t12_simplify_verdict():
    ok = dict(H1=True)
    rows = [_row("S0", 1600, ok, n=11), _row("S1", 1500, ok, n=10), _row("S2", 1700, ok, n=10), _row("S3", 1590, ok, n=11), _row("S4", 1600, ok, n=12)]
    assert HV6.simplify_verdict(rows, dict(case=None), "S0")["kind"] == 1
    assert HV6.simplify_verdict(rows, dict(case="S1"), "S0")["kind"] == 2
    assert HV6.simplify_verdict(rows, dict(case="S2"), "S0")["kind"] == 3
    assert HV6.simplify_verdict(rows, dict(case="S3"), "S0")["kind"] == 4
    assert HV6.simplify_verdict(rows, dict(case="S4"), "S0")["kind"] == 5


def test_t13_sound(D):
    assert HV6.Rc_comp([(3.0, 40.0)]) == pytest.approx(40.0)
    assert HV6.L2_room(100, 50, 4.0, 4.0) == pytest.approx(50.0)
    assert HV6.L2_room(100, 50, 8.0, 4.0) == pytest.approx(50.0 + 10 * math.log10(2))
    s = D["sound"]
    assert s["L_corr_now"] < s["L_corr_v76"] < s["wood_door_corr"]
    assert HV6.verdict_db(35, 35, 5) == "適合" and HV6.verdict_db(40, 35, 5) == "要確認" and HV6.verdict_db(40.1, 35, 5) == "不合格"
    assert all("度外視" in r["note"] for r in s["rows"] if r["room"] == "廊下（東）")


def test_t14_stair_smoke_daylight(h):
    sd = HV6.stair_delta(h)
    assert abs(sd["walk_v76"] - sd["walk"]) <= 0.01 and abs(sd["escape_v76"] - sd["escape"]) <= 0.01
    sm = HV6.smoke_daylight(h)
    assert all(v == 800 and v >= 500 for v in sm["hang"].values())
    assert sm["daylight_combined"] >= 1 and sm["daylight_single"] > sm["daylight_combined"]


def test_t15_rack_moisture(D):
    r = D["rack"]["S1"]
    assert r["shelf_m2"] == pytest.approx(9.3, abs=0.01)
    assert math.isfinite(r["dew"]) and math.isfinite(r["Ts"])
    assert r["Ts"] > r["dew"] and r["verdict"] in ("結露しない見込み", "余裕が小さい（要確認）", "結露のおそれ")
    # 判定の分岐
    import copy
    sp = HV6.params()
    assert HV6._dewpoint(20.0, 100.0) == pytest.approx(20.0, abs=1e-6)
    assert sp["moisture"]["rh_laundry_w"] == 70


def test_t16_door_cost(D):
    c = HV6.params()["door_costs"]
    exp = (-2 * c["wood_door"] + 2 * c["opening_frame"]) + (-c["ts50"] + c["lgs_per_m"]) - c["lgs_per_m"] * 1.575 + (-c["ts40"] + c["opening_frame"]) + (-c["wood_door"] + c["ts50"]) + (-c["wood_door"] + c["opening_frame"] + 3.1 * c["rack_per_m"])
    assert D["cost_door"]["total"] == pytest.approx(exp)
    for k in ("S1", "S2", "S3"):
        r = D["rows"][k]
        base = "A" if r["base"] == "A" else "B"
        assert r["total30"] == pytest.approx(V.costs(r["ctx"], base)["total30"], abs=1e-6)


def test_t17_docs(D):
    docs = ROOT / "docs"
    for n in ("cases", "zones", "temps", "openings", "sound", "legal", "sensitivity"):
        assert (docs / "hvac" / f"v76_{n}.csv").exists()
    for n in ("plan", "cases", "temps", "sound"):
        assert (docs / f"hvac_v76_{n}.png").exists()
    rows = list(csv.DictReader(open(docs / "hvac/v76_cases.csv", encoding="utf-8")))
    rec = [r for r in rows if r["推奨（本判定）"] == "1"]
    assert len(rec) == 1 and rec[0]["ケース"] == D["decision"]["case"]
    md = (docs / "hvac_doors_v76.md").read_text(encoding="utf-8")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    br = (docs / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    sx = D["decision"]["case"]
    for t in (md, rd, br):
        assert f"推奨は {sx}" in t
        assert f"{round(D['rows']['S0']['total30']):,}" in t and f"{round(D['rows'][sx]['total30']):,}" in t
        for w in ("finance 未反映", "stale_note_v76", "±30%", "メーカー見積なし"):
            assert w in t
    assert br.count("\n## 82. ") == 1 and br.count("\n## 81. ") == 1


def test_t18_png():
    from PIL import Image
    for n in ("plan", "cases", "temps", "sound"):
        im = Image.open(ROOT / "docs" / f"hvac_v76_{n}.png").convert("RGB")
        w, hh = im.size
        assert w >= 1200
        for xy in ((0, 0), (w - 1, 0), (0, hh - 1), (w - 1, hh - 1)):
            assert min(im.getpixel(xy)) >= 250


def test_t19_render_log():
    d = json.load(open(ROOT / "dist/render/render_log.json", encoding="utf-8"))
    assert d["stale_since"] == "v7.0" and "stale_note_v75" in d and "stale_note_v76" in d


def test_t20_deterministic():
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        HV6.write(a)
        HV6.write(b)
        fa = sorted(p.relative_to(a) for p in Path(a).rglob("*") if p.is_file() and p.suffix in (".md", ".csv"))
        assert len(fa) == 8
        for rel in fa:
            assert (Path(a) / rel).read_bytes() == (Path(b) / rel).read_bytes()
        assert (Path(a) / "docs/hvac_doors_v76.md").read_bytes() == (ROOT / "docs/hvac_doors_v76.md").read_bytes()


def test_t21_spec_types():
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec["hvac_v76"]
    for d in p["door_changes"]:
        assert all(isinstance(v, (str, int, list)) for v in d.values())
    assert set(p["cases"]) == {"S0", "S0o", "S1", "S2", "S3", "A0"}
    assert "hvac_v75" in spec and set(spec["hvac_v75"]["zones"]) == {"LDK", "ジム", "主寝室", "居室A", "居室B", "居室C", "居室D", "図書室", "シアター"}
    fh3 = next(f for f in spec["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)   # 既知の癖（v6.8 の note が dict になる）を触っていない


def test_t22_v75_untouched():
    for rel, sha in SHA_V75.items():
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha
