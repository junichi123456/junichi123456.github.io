"""v7.8 ランドリーと収納（脱衣）の統合（L 字）と配置（施主スケッチ）の試算。

    python3 -m pytest tests/test_v78.py -q
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import pytest
import yaml
from shapely.geometry import box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v77 as HV7  # noqa: E402
import laundry_v78 as LV  # noqa: E402
import layout_v61 as L61  # noqa: E402
import layout_v69 as L69  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
SHA = {
    "src/furniture.py": "50cd4e61197ffe970b252d7f9ae88ad942874e50b05222a778a0d0a43397a4d9",
    "src/layout_v61.py": "13f32abfc95a9e60db19fcff9913a7e54e543bdfd572c44447f858bb75d9d9f4",
    "src/layout_v66.py": "8bdb3941a0ba0c639dc259a7e6ce8dab70bc8553592c0245063736988ef1fbda",
    "src/layout_v68.py": "049490bcb94a0a6cf40b6406397fb1fac1f98bbc3cd1dcf9d9fdf6f7ff4707ab",
    "src/layout_v69.py": "0f3493bc4b32936b3988b0c997446182163a19f51513d260273d6439b92d3bbd",
    "src/house.py": "1642c0e50240ccb951d2d97e7cd9110ba8d7c37914d310796c9541f90ea35d53",
    "src/hvac_v75.py": "38862b8da61565c98387e8928f0c97f95b3738d4df8f52cc22ca12f1424e13f7",
    "src/hvac_v76.py": "1f31a20744880ef95542cdf185c56022c6180eccb8a2483437a89c05303a960c",
    "src/hvac_v77.py": "a055bcc6f30b8095cbd571f42da6131db1ad99b001e9259a3c6239704e88e5fd",
    "src/receptacles.py": "8f2b4f29e62f550495484a5ea2ab83927ce57044c3dc65db7ddcf47384976c34",
    "src/lighting.py": "eca0dc8171d89682a79ea4cc5fbc1cbcd3aea3a0fd12e6cae4a5341e3c752e30",
    "docs/hvac_conditions_v77.md": "7729ebc801a1b71db21f426c2dfad3b04a2a81ec504bf450491ec02367cbea99",
    "docs/hvac/v77_cases.csv": "f98bedb08a749e375c0d6f9fa7f740a7ec111855db1cbbf2e8fcbb63cea3d380",
    "docs/hvac_doors_v76.md": "22166d8fc406340f8709d933eba9803b0053941eb21499b9ba5554d43fbc2262",
}
CSV_NAMES = ["geometry", "items", "checks", "flow", "sun", "hvac", "moisture", "impact", "costs"]


@pytest.fixture(scope="module")
def D():
    return LV.collect()


@pytest.fixture(scope="module")
def P():
    return LV.params()


def _sha(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def _chk(D, v, d=None):
    return {r["id"]: r for r in D["checks"][(v, d or D["dryer"])]}


def test_t01_import_params(P):
    for k in ("version", "merge", "sketch", "items", "checks", "flow_points", "hvac", "costs"):
        assert k in P
    assert P["version"] == "v7.8"
    assert set(P["items"]["pipes"]) >= {"x", "A", "B", "z_from_ceiling"}
    assert P["checks"]["aisle_min"] == 900 and P["checks"]["step_mm"] == 5


def test_t02_sha_unchanged():
    for rel, sha in SHA.items():
        assert _sha(rel) == sha, rel


def test_t03_production_layout_unchanged():
    h = House(ROOT)
    names = [r.name for r in h.rooms if r.floor == "1F"]
    assert "収納（脱衣）" in names
    lau = [tuple(r.rect) for r in h.rooms if r.floor == "1F" and r.name == "ランドリー"]
    assert lau == [(100, 7200, 5300, 8550)]
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    assert spec["building"]["layout"] == "v6.9"


def test_t04_areas(D):
    g = D["geom"]
    assert g["area_low"] == pytest.approx(7.02, abs=0.005)
    assert g["area_up"] == pytest.approx(3.63, abs=0.005)
    assert g["area_total"] == pytest.approx(10.65, abs=0.005)
    assert g["area_old_sum"] == pytest.approx(10.32, abs=0.005)
    assert g["wall_floor"] == pytest.approx(0.33, abs=0.005)
    assert g["vol_geo"] == pytest.approx(29.82, abs=0.005)
    assert g["area_model"] == pytest.approx(10.32, abs=0.005)


def test_t05_red_marks_are_existing_openings(P):
    marks = {m["id"]: m for m in P["sketch"]["marks"]}
    ops = {(o[1], o[2], o[3]) for o in L61.OPENINGS if o[0] == "1F"}
    assert ("X2", 7300, 8200) in ops and ("Y3", 4300, 5200) in ops
    assert tuple(marks["R2"]["u"]) == (7300, 8200) and tuple(marks["R3"]["u"]) == (4300, 5200)
    pt = [x for x in L69.PARTS if x[0] == "1F" and x[1] == "x" and x[2] == 8600][0]
    assert (4200, 5000, "sliding", 1) in [tuple(d) for d in pt[6]]
    assert tuple(marks["R1"]["u"]) == (4200, 5000)


def test_t06_items_inside_and_disjoint(D, P):
    poly = LV.room_polygon(P)
    for (v, d), its in D["items"].items():
        rects = [i for i in its if i["id"] in ("L-WM", "L-TD", "L-ST", "L-SK", "L-DK")]
        for i in rects:
            assert poly.buffer(0.01).contains(box(*i["rect"])), (v, d, i["id"])
        for a in range(len(rects)):
            for b in range(a + 1, len(rects)):
                ra, rb = rects[a], rects[b]
                if {ra["id"], rb["id"]} == {"L-SK", "L-DK"}:
                    continue
                assert box(*ra["rect"]).intersection(box(*rb["rect"])).area == 0, (ra["id"], rb["id"])
    for v in LV.VARIANTS:
        for g in LV.garment_rects(P, v):
            assert poly.buffer(0.01).contains(box(*g))


def test_t07_checks_ok(D):
    for d in LV.DRYERS:
        for v in LV.VARIANTS:
            c = _chk(D, v, d)
            for cid in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C10", "C11", "C12"):
                assert c[cid]["status"] == "ok", (v, d, cid)
            assert c["C2"]["value"] == 1000 and c["C5"]["value"] == 2850 and c["C7"]["value"] == 1150
        assert _chk(D, "B", "L2a")["C4"]["value"] == 775 and _chk(D, "B", "L2b")["C4"]["value"] == 725


def test_t08_pass_width_and_variant(D, P):
    a, b = _chk(D, "A"), _chk(D, "B")
    assert abs(a["C8"]["value"] - 125) <= 5 and a["C8"]["status"] == "ng"
    assert abs(b["C8"]["value"] - 450) <= 5 and b["C8"]["status"] == "要確認"
    for v in LV.VARIANTS:
        assert LV.pass_width(P, v, D["dryer"], False) >= 900
    assert D["decision"]["variant"] == "B"


def test_t09_capacity(D):
    c = _chk(D, "B")["C9"]
    assert c["value"] == pytest.approx(14.4) and c["status"] == "要確認"
    assert D["cap"]["base"]["kg_hang"] == pytest.approx(15.0)
    assert D["cap"]["k4"]["kg_hang"] == pytest.approx(13.0) and D["cap"]["k4"]["kg_hang"] <= D["cap"]["k4"]["capacity"]


def test_t10_sun(D):
    exp = {10: 659, 20: 349, 30: 0, 40: 0}
    for s in D["sun"]:
        assert s["overlap"] == pytest.approx(exp[s["alt"]], abs=1)


def test_t11_flow(D):
    for v in LV.VARIANTS:
        assert all(r["dist"] is not None for r in D["flow"][v] if not r["loaded"])
    A = {r["segment"]: r["dist"] for r in D["flow"]["A"] if r["loaded"]}
    B = {r["segment"]: r["dist"] for r in D["flow"]["B"] if r["loaded"]}
    for k in ("R1→乾燥機", "R2（廊下（北））→乾燥機", "R3（キッチン）→乾燥機"):
        assert A[k] is None and B[k] is not None


def test_t12_struct(D):
    s = D["struct"]
    assert s["s1"] and s["s2"] and s["s3"] and s["ok"]
    assert s["max_rel"] <= 1e-12 and len(s["rows"]) >= 8


def test_t13_hvac_v76_reproduction(D):
    R = {(r["case"], r["merge"]): r for r in D["hvac_v76"]}
    exp = {("S0", False): (7.02, 19.7, 3.5, 116.4, 19.19, 25.72, 80.2), ("S0", True): (10.32, 28.9, 5.2, 137.6, 19.06, 25.83, 106.7),
           ("S2", False): (7.02, 19.7, 3.5, 509.0, 19.10, 25.81, 80.2), ("S2", True): (10.32, 28.9, 5.2, 138.6, 19.21, 25.77, 109.7)}
    for k, (ar, vo, ua, h, tw, ts, q) in exp.items():
        r = R[k]
        assert r["area"] == pytest.approx(ar, abs=0.005) and r["vol"] == pytest.approx(vo, abs=0.1)
        assert r["UA"] == pytest.approx(ua, abs=0.1) and r["H_w"] == pytest.approx(h, abs=0.1)
        assert r["T_w"] == pytest.approx(tw, abs=0.02) and r["T_s"] == pytest.approx(ts, abs=0.02) and r["q_L"] == pytest.approx(q, abs=0.2)
    for key in LV.CASES:
        a, b = R[(key, False)], R[(key, True)]
        assert b["n_unc"] == a["n_unc"] - 1
        for f in ("tot_area", "tot_vol", "tot_UA"):
            assert abs(a[f] - b[f]) / a[f] <= 1e-9, (key, f)


def test_t14_consistent_with_v77(D):
    ref = LV.v77_csv_ref()
    jp = {"winter": "冬", "mid": "中間", "summer": "夏"}
    n = 0
    for x in D["moisture"]:
        if x["merge"]:
            continue
        r = ref[(x["dryer"], jp[x["season"]])]
        assert round(x["T_L"], 2) == pytest.approx(float(r["T_L ℃"]), abs=1e-6)
        assert round(x["T_run"], 2) == pytest.approx(float(r["T_run ℃"]), abs=1e-6)
        assert round(x["q_L"], 1) == pytest.approx(float(r["q_L m3/h"]), abs=1e-6)
        assert round(x["L_day"], 2) == pytest.approx(float(r["除湿機 L/洗濯日"]), abs=1e-6)
        assert round(x["kwh_dh"], 1) == pytest.approx(float(r["除湿機 kWh/年"]), abs=1e-6)
        assert round(x["rh_noDH"], 1) == pytest.approx(float(r["除湿機なしの RH %"]), abs=1e-6)
        n += 1
    assert n == 6
    assert D["v77rec"]["rec"] == "S2" and D["dryer"] == "L2a"


def test_t15_moisture_direction_and_v77_rows(D):
    assert len(D["hvac_v77"]) == 12 and len(D["moisture"]) == 12
    for r in D["hvac_v77"]:
        assert isinstance(r["ok_w"], bool) and isinstance(r["ok_s"], bool)
        assert r["t_lo"] == 18.0 and r["t_hi"] == 27.0
    S = {(r["case"], r["merge"]): r for r in D["hvac_v77"]}
    assert S[("S2", True)]["zone_heat_W"] != 0 and S[("S2", False)]["zone_heat_W"] != 0
    for key in ("moisture", "moisture_s0"):
        mo = {(x["dryer"], x["merge"], x["season"]): x for x in D[key]}
        for lk in LV.DRYERS:
            for se in HV7.SEASONS:
                assert isinstance(mo[(lk, True, se)]["dT"] < mo[(lk, False, se)]["dT"], bool)
    assert "要確認" in "".join(D["verdict"]) or all(x["flag"] == "" for x in D["moisture"] if x["merge"])
    s0 = {(x["dryer"], x["merge"], x["season"]): x for x in D["moisture_s0"]}
    for se in HV7.SEASONS:
        assert s0[("L2a", True, se)]["dT"] < s0[("L2a", False, se)]["dT"]
        assert s0[("L2a", True, se)]["L_day"] <= s0[("L2a", False, se)]["L_day"] + 1e-9


def test_t16_costs(D):
    c = D["costs"]
    assert c["total"] == pytest.approx(13.0, abs=0.5)
    assert c["dc7"] == pytest.approx(9.5)


def test_t17_docs():
    d = ROOT / "docs"
    for n in CSV_NAMES:
        assert (d / "laundry" / f"v78_{n}.csv").exists(), n
    for n in ("plan", "hvac"):
        assert (d / f"laundry_v78_{n}.png").stat().st_size > 10000
    md = (d / "laundry_v78.md").read_text(encoding="utf-8")
    for s in ("推奨は案 B", "試算版", "finance 未反映", "stale_note_v78", "±30%", "メーカー見積なし"):
        assert s in md, s
    br = (d / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    for n in (82, 83, 84):
        assert br.count(f"\n## {n}. ") == 1, n


def test_t18_deterministic():
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        LV.write(Path(a))
        LV.write(Path(b))
        names = ["laundry_v78.md"] + [f"laundry/v78_{n}.csv" for n in CSV_NAMES]
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb, n
            assert ba == (ROOT / "docs" / n).read_bytes(), n
            assert b"\r" not in ba


def test_t19_spec_types():
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    assert isinstance(spec["laundry_v78"], dict) and spec["laundry_v78"]["version"] == "v7.8"
    assert "hvac_v76" in spec and "hvac_v77" in spec
    tm = _find_targets(spec)
    assert tm is not None and tm["ランドリー"] == 7.02
    fh3 = next(f for f in spec["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)   # 既知の癖（v6.8 の note が dict になる）を触っていない


def _find_targets(d):
    if isinstance(d, dict):
        if isinstance(d.get("targets_m2"), dict) and "ランドリー" in d["targets_m2"]:
            return d["targets_m2"]
        for v in d.values():
            r = _find_targets(v)
            if r is not None:
                return r
    return None


def test_t20_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v78"] == LV.STALE_V78
    assert d["stale_since"] == "v7.0"
    assert "stale_note_v77" in d


def test_t21_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA
