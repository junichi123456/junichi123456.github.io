"""v7.5 個別空調＋ルール運転と全館空調の比較・室別負荷・機械室の見直し。

    python3 -m pytest tests/test_v75.py -q
"""
from __future__ import annotations

import copy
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

import hvac_v75 as HV  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"


@pytest.fixture(scope="module")
def h():
    return House(ROOT)


@pytest.fixture(scope="module")
def ctx():
    return HV.context()


def test_t01_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA


def test_t02_existing_values(h, ctx):
    hl = ctx["hl"]
    assert hl["V"] == pytest.approx(935.25, abs=0.01) and hl["vent"] == pytest.approx(467.6, abs=0.1)
    assert PF.envelope_tb(h)["UA_tb"] < 0.26
    it = LS.simulate("S66", ctx)["items"]
    for k, v in (("heat", 3170), ("cool", 1550), ("hum", 1503), ("vent", 2102)):
        assert it[k] == pytest.approx(v, abs=1.0)
    assert h.clearance_report()["mech_aisle"] >= 900
    eq = h.spec["mech_rooms"]["equipment"]
    assert [e[0] for e in eq] == ["MC-1", "MC-3", "MC-7", "MC-2", "MC-8", "MC-6", "MC-5", "MC-4", "MC-9"]
    assert eq[0][3] == [150, 4975, 2450, 5875] and eq[7][3] == [5050, 6000, 5300, 6600]


def test_t03_room_closure(h, ctx):
    R = ctx["rooms"]
    tb = PF.envelope_tb(h)
    ua = sum(n["UA_wall"] + n["UA_win"] + n["UA_door"] + n["UA_roof"] + n["UA_floor"] + n["UA_tb"] for n in R)
    assert ua == pytest.approx(tb["q_tb"], rel=0.005)
    assert sum(sum(n["win"].values()) for n in R) == pytest.approx(PF.envelope(h)["win"], abs=0.01)
    assert sum(n["area"] for n in R) == pytest.approx(275.31, abs=0.1)
    by = {n["id"]: n for n in R}
    expect = {"AW-LS": "1F リビング・ダイニング", "AW-7": "1F キッチン", "AW-14": "1F ランドリー", "AW-16": "1F 浴室", "AW-13": "1F ジム", "AW-11": "1F ジム", "AW-1": "1F 主寝室",
              "AW-2": "2F 図書室", "AW-3": "2F 居室A", "AW-4": "2F 居室B", "AW-5": "2F 居室C", "AW-6": "2F 居室D"}
    for n in expect.values():
        assert sum(by[n]["win"].values()) > 0
    assert sum(by["2F シアター"]["win"].values()) == 0


def test_t04_solar(ctx):
    s = HV.room_solar_peak(ctx)
    assert sum(s["coincident"].values()) == pytest.approx(ctx["hl"]["solar"] * 1000, rel=0.01)
    assert s["total_peak"] == pytest.approx(ctx["hl"]["solar"] * 1000, rel=0.01)
    for k, v in s["coincident"].items():
        assert s["per_room"][k] >= v - 1e-6


def test_t05_A_heating_peak(h, ctx):
    hl = ctx["hl"]
    exp = (PF.envelope_tb(h)["q_tb"] + 0.34 * hl["vent"] * 0.3 + 0.34 * 935.25 * 0.03) * 25
    assert sum(r["heat_W"] for r in HV.zone_loads(ctx, "A")) == pytest.approx(exp, rel=0.01)


def test_t06_adjacency(ctx):
    a = HV.adjacency(ctx)
    keys = [(i, j, k) for i, j, _, k in a]
    assert len(keys) == len(set(keys)) and all(i < j and v > 0 for i, j, v, _ in a)
    assert sum(1 for n in ctx["rooms"] if n["name"] == "階段") == 1


def test_t07_ventilation(ctx):
    v = HV.vent_check(ctx, "B")
    for k in ("Q_model", "Q_legal_habitable", "Q_legal_all", "Q_co2", "Q_person"):
        assert v[k] > 0
    assert v["Q_design"] >= v["Q_legal_all"] and v["Q_design"] >= v["Q_co2"]
    sup = v["B"]["supply"]
    assert sum(sup.values()) == pytest.approx(v["B"]["Q"], abs=1)
    for z in ctx["spec"]["lifestyle"]["bedrooms"]:
        assert sup[z] >= 36.8 - 0.1
    assert sum(v["A"]["supply"].values()) == pytest.approx(v["A"]["Q"], abs=1)
    assert v["n_desica"] in (1, 2, 3) and v["n_desica"] * 250 >= v["Q_design"]


def test_t08_units(ctx):
    cl = [c[0] for c in ctx["cfg"]["ac_classes"]]
    sz = ctx["cfg"]["sizing"]
    for r in HV.zone_loads(ctx, "B"):
        if not r["is_zone"]:
            continue
        assert r["unit_kw_cool"] in cl
        assert r["unit_kw_cool"] * r["n_units"] >= r["cool_W"] * sz["cool_margin"] / 1000 - 1e-9
        assert r["unit_kw_heat"] * sz["low_temp_derate"] * r["n_units"] >= r["heat_W"] * sz["pull_up"] / 1000 - 1e-9
    assert HV._select_unit(ctx, 10.0, 3.0)[1] == 2        # 7.1 超は 2 台


def test_t09_annual(ctx):
    ref = HV.annual_ref(ctx)["items"]
    it = LS.simulate("S66", ctx)["items"]
    for k in ("heat", "cool", "hum", "vent"):
        assert ref[k] == pytest.approx(it[k], abs=1.0)
    for cs in ("A", "B", "C"):
        assert all(v >= 0 for v in HV.annual(ctx, cs)["items"].values())
    assert HV.annual(ctx, "C")["items"]["purifier"] - HV.annual(ctx, "B")["items"]["purifier"] == pytest.approx(2 * 15 * 8.76, abs=0.5)
    assert HV.annual(ctx, "C")["total"] - HV.annual(ctx, "B")["total"] == pytest.approx(262.8, abs=0.5)


def test_t10_simulate_patch(ctx):
    sha = hashlib.sha256((ROOT / "spec.yaml").read_bytes()).hexdigest()
    orig = LS.load_profile
    HV.simulate_case(ctx, "B")
    assert LS.load_profile is orig
    with pytest.raises(RuntimeError):
        with HV._patched(1, 1, 1, 0.1):
            assert LS.load_profile is not orig
            raise RuntimeError
    assert LS.load_profile is orig
    assert hashlib.sha256((ROOT / "spec.yaml").read_bytes()).hexdigest() == sha


def test_t11_costs(ctx):
    for cs in ("A", "B", "C"):
        k = HV.costs(ctx, cs)
        assert k["initial_lo"] < k["initial_total"] < k["initial_hi"]
        assert k["cum"][30] == k["total30"] and len(k["cum"]) == 31


def test_t11b_cum_monotone(ctx):
    for cs in ("A", "B", "C"):
        k = HV.costs(ctx, cs)
        if k["annual_running"] >= 0:
            assert all(b >= a for a, b in zip(k["cum"], k["cum"][1:]))


def _rows(a30, b30, gates=None):
    g = gates or dict(H1=True, H2=True, H3=True, H4=True, H5=True)
    return [dict(case="A", total30=a30, gates=dict(g), wins=0, cloudy_units=0, free_m2=1.0),
            dict(case="B", total30=b30, gates=dict(g), wins=0, cloudy_units=0, free_m2=1.0),
            dict(case="C", total30=b30 + 50, gates=dict(g), wins=0, cloudy_units=0, free_m2=1.0)]


def test_t12_decide(ctx):
    cfg = ctx["cfg"]
    r1, r2 = _rows(1000, 1500), _rows(1500, 1000)
    assert HV.decide(r1, cfg) == HV.decide(copy.deepcopy(r1), cfg)
    assert HV.decide(r1, cfg)["case"] == "A" and HV.decide(r2, cfg)["case"] == "B"
    d = HV.decide(_rows(1000, 1050), cfg)
    assert d["tie"] is True
    bad = _rows(1000, 1500)
    bad[0]["gates"]["H3"] = False
    assert HV.decide(bad, cfg)["case"] == "B"


def test_t13_mech_room(ctx):
    for cs in ("A", "B"):
        lay = HV.mech_layout(ctx, cs)
        ck = lay["checks"]
        assert lay["ok"] and not ck["in_rect"] and not ck["overlap"] and not ck["ps_so"] and not ck["swing"] and not ck["front_clear"] and not ck["ceiling"]
        assert ck["floor"]["avg_N_m2"] <= 1800 and ck["floor"]["local_ok"]
        assert all(v["ok"] for v in ck["delivery"].values())
    assert HV.mech_layout(ctx, "B")["checks"]["aisle_mm"] == 1355 and HV.mech_layout(ctx, "B")["n_desica"] == 2
    assert not HV.mech_layout(ctx, "B", n_desica=3)["ok"]


def test_t14_mech_heat(ctx):
    for cs in ("A", "B"):
        m = HV.mech_heat(ctx, cs)
        assert m["Q_W"] > 0 and m["T_passive"] >= m["T_house"]
        assert HV.mech_heat_at(ctx, cs, 50) > HV.mech_heat_at(ctx, cs, 100) > HV.mech_heat_at(ctx, cs, 200)
        assert m["T_after"] <= 30.0 + 1e-9


def test_t15_panel(ctx):
    rc = ctx["spec"]["receptacles"]
    gen = len({i["circuit"] for i in rc["items"]})
    non = sum(d["circuits"] for d in rc["dedicated"] if not d.get("essential"))
    pa = HV.panel_check(ctx, "A")
    assert pa["mc4_circuits"] == gen + non + 12 and gen == 28
    pb = HV.panel_check(ctx, "B")
    assert pb["option"] in ("P0", "P1", "P2") and pb["ok"] and pa["ok"]
    assert HV.mech_layout(ctx, "B")["checks"]["panels_ok"]


def test_t16_spec_types(h):
    d = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    v = d["hvac_v75"]
    assert all(isinstance(x, list) and all(isinstance(y, list) for y in x) for x in v["zones"].values())
    assert isinstance(v["reference_devices"][0]["note"], str)
    for row in v["mech_room"]["B"]["add"]:
        assert len(row) == 7 and isinstance(row[3], list) and len(row[3]) == 4
    fh3 = next(f for f in d["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)
    assert d["mech_rooms"]["equipment"][0][3] == [150, 4975, 2450, 5875]


def test_t17_docs(ctx):
    docs = ROOT / "docs"
    for f in ["hvac_compare_v75.md"] + [f"hvac/v75_{n}.csv" for n in ("rooms", "vent", "cases", "sensitivity", "mech", "pipes")] + [f"hvac_v75_{n}.png" for n in ("loads", "cost", "energy", "mech_room")]:
        assert (docs / f).exists(), f
    md = (docs / "hvac_compare_v75.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    brief = (docs / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    vent = {r["項目"]: r["値"] for r in csv.DictReader(open(docs / "hvac/v75_vent.csv", encoding="utf-8"))}
    cases = {r["ケース"]: r for r in csv.DictReader(open(docs / "hvac/v75_cases.csv", encoding="utf-8"))}
    rec = [k for k, r in cases.items() if r["推奨"] == "1"]
    assert len(rec) == 1
    qd = f"{float(vent['Q_design']):,.0f}"
    b30 = f"{round(float(cases['B']['30年万円'])):,}"
    for txt in (md, readme, brief):
        assert qd in txt and b30 in txt
    assert f"推奨は {rec[0]}" in md and f"推奨は {rec[0]}" in readme and f"推奨は {rec[0]}" in brief
    assert rec[0] == HV.rec_name(ctx)
    assert brief.count("\n## 81. ") == 1
    for txt in (md, readme, brief):
        assert "finance 未反映" in txt and "stale_note_v75" in txt and "±30%" in txt and "メーカー見積なし" in txt


def test_t18_png():
    from PIL import Image
    for n in ("loads", "cost", "energy", "mech_room"):
        im = Image.open(ROOT / "docs" / f"hvac_v75_{n}.png").convert("RGB")
        w, hh = im.size
        assert w >= 1200
        for xy in ((0, 0), (w - 1, 0), (0, hh - 1), (w - 1, hh - 1)):
            assert min(im.getpixel(xy)) >= 250


def test_t19_render_log():
    d = json.load(open(ROOT / "dist/render/render_log.json", encoding="utf-8"))
    assert d["stale_since"] == "v7.0" and "stale_note_v75" in d


def test_t20_deterministic(ctx):
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        HV.write(ctx, a)
        HV.write(ctx, b)
        fa = sorted(p.relative_to(a) for p in Path(a).rglob("*") if p.is_file() and p.suffix in (".md", ".csv"))
        assert len(fa) == 7
        for rel in fa:
            assert (Path(a) / rel).read_bytes() == (Path(b) / rel).read_bytes()
        assert (Path(a) / "docs/hvac_compare_v75.md").read_bytes() == (ROOT / "docs/hvac_compare_v75.md").read_bytes()
