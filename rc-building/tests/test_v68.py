"""v6.8 トイレを北端へ・通路（トイレ前）・居室のクローゼット・PS の再確認・余剰の 9m² 単位集計の試験。

    python3 -m pytest tests/test_v68.py -q
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ap_plan as AP  # noqa: E402
import furniture as FN  # noqa: E402
import history_v66 as H66  # noqa: E402
import history_v68 as H68  # noqa: E402
import house_legal as HL  # noqa: E402
import layout_v66 as LV66  # noqa: E402
import layout_v68 as LV68  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import lifeline_v66 as V66  # noqa: E402
import lighting as LT  # noqa: E402
import maintenance as MT  # noqa: E402
import performance as PF  # noqa: E402
import wifi as WF  # noqa: E402
import wiring as WR  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "d75aacda6dc385ddf0ffec93cf0ef687fa067d5c50ef70721f2115ffcba0714f"


@pytest.fixture(scope="module")
def h():
    return H68.house()      # v6.9: v6.8 の凍結文脈（最新の間取りは v6.9）


@pytest.fixture(scope="module")
def h66():
    return H66.house()


@pytest.fixture(scope="module")
def legal(h):
    return HL.checks(h)


def room(h, f, n):
    return next(r for r in h.rooms if r.floor == f and r.name == n)


def test_01_layout(h):
    assert h.layout_tag == "v6.8" and h.LV.__name__ == "layout_v68"


def test_02_rooms(h):
    assert not [r for r in h.rooms if r.name.startswith("収納（トイレ北")]
    exp = {("1F", "通路（トイレ前）"): ((8300, 8300, 9200, 9750), 1.305, "circ"), ("2F", "通路（トイレ前）"): ((8300, 8300, 9200, 9750), 1.305, "circ"),
           ("1F", "収納（主寝室）"): ((9300, 8300, 10000, 9750), 1.015, "aux"), ("2F", "収納（居室D）"): ((9300, 8300, 10100, 9750), 1.16, "aux"),
           ("1F", "トイレ（手洗い付）"): ((8300, 9850, 9800, 12200), 3.525, "req"), ("2F", "トイレ（手洗い付）"): ((8300, 9850, 9800, 12200), 3.525, "req")}
    for (f, n), (rc, a, k) in exp.items():
        r = room(h, f, n)
        assert tuple(r.rect) == rc and abs(r.area - a) < 0.001 and r.habitable is False and r.kind == k


def test_03_toilet_and_bedrooms(h):
    for f in ("1F", "2F"):
        t = room(h, f, "トイレ（手洗い付）")
        assert tuple(t.rect) == (8300, 9850, 9800, 12200) and abs(t.area - 3.525) < 0.001 and t.rect[3] == 12200
    assert tuple(room(h, "1F", "主寝室").rect) == (10100, 8300, 12600, 12200) and abs(room(h, "1F", "主寝室").area - 9.75) < 0.005
    assert tuple(room(h, "2F", "居室D").rect) == (10200, 8300, 12600, 12200) and abs(room(h, "2F", "居室D").area - 9.36) < 0.005


def test_04_parts():
    got = {(p[0], p[1], p[2], p[3]): p for p in LV68.PARTS}
    assert got[("1F", "y", 9950, 9750)][5:8] == (300, [], "D-60") and got[("2F", "y", 10000, 9750)][5:8] == (400, [], "D-60")
    assert got[("1F", "y", 10050, 8300)][4] == 9750 and got[("2F", "y", 10150, 8300)][4] == 9750
    assert got[("1F", "x", 8250, 8300)][6] == [(8300, 9200, "opening", 1)]
    assert got[("1F", "x", 9800, 8300)][6] == [(8350, 9150, "swing", -1)]
    assert got[("1F", "x", 8250, 9900)] == next(p for p in LV66.PARTS if p[:4] == ("1F", "x", 8250, 9900))
    assert got[("2F", "x", 8250, 9900)] == next(p for p in LV66.PARTS if p[:4] == ("2F", "x", 8250, 9900))
    keep = [p for p in LV66.PARTS if (p[0], p[1], p[2], p[3]) not in {("1F", "x", 8250, 8300), ("1F", "y", 9750, 8300), ("1F", "y", 10050, 8300), ("1F", "x", 10900, 8300),
                                                                     ("2F", "x", 8250, 8300), ("2F", "y", 9750, 8300), ("2F", "y", 10150, 8300), ("2F", "x", 10900, 8300)}]
    assert [p for p in LV68.PARTS if p in keep] == keep and len(LV68.PARTS) == len(LV66.PARTS) + 2


def test_05_area_check(h):
    # 帯 x8,300〜寝室の西面 × y8,300〜12,200: 室＋LGS（壁）＝帯の面積。室面積の合計は v6.6 から +0.525（1F）・+0.670（2F）
    from shapely.geometry import box as sb
    from shapely.ops import unary_union
    for f, xe, band in (("1F", 10100, 7.020), ("2F", 10200, 7.410)):
        bx = sb(8300, 8300, xe, 12200)
        parts = [sb(*r.rect) for r in h.rooms if r.floor == f] + [HL._wall_poly(w) for w in h.walls if w.floor == f and w.mat == "lgs"]
        assert abs(bx.area / 1e6 - band) < 1e-6 and abs(bx.difference(unary_union(parts)).area) < 1
    assert abs(sum(r.area for r in h.rooms if r.floor == "1F") - 137.5225) < 0.001 and abs(sum(r.area for r in h.rooms if r.floor == "2F") - 136.5675) < 0.001


def test_06_gaps(h, h66):
    a, b = HL.space_v68(h), HL.space_v68(h66)
    assert a["gaps"]["1F"][0] < 0.005 and a["gaps"]["2F"][0] < 0.005
    assert abs(b["gaps"]["1F"][0] - 0.78) < 1e-6 and abs(b["gaps"]["2F"][0] - 1.17) < 1e-6
    assert abs(a["gaps_all"]["1F"][0] - 1.6125) < 1e-6 and abs(a["gaps_all"]["2F"][0] - 0.39) < 1e-6


def test_07_surplus9(h):
    s = HL.space_v68(h)["surplus9"]
    for k in ("1F", "2F", "計"):
        assert s[k]["area"] == 0 and s[k]["units"] == 0 and s[k]["rem"] == 0
    u = HL._units
    assert (u(9.7875, 9)["units"], round(u(9.7875, 9)["rem"], 4)) == (1, 0.7875)
    assert (u(18.0, 9)["units"], u(18.0, 9)["rem"]) == (2, 0.0)
    assert (u(8.999, 9)["units"], round(u(8.999, 9)["rem"], 3)) == (0, 8.999)
    assert (u(1.275, 9)["units"], round(u(1.275, 9)["rem"], 3)) == (0, 1.275)


def test_08_no_closet_behind_toilet(h):
    for f in ("1F", "2F"):
        t = room(h, f, "トイレ（手洗い付）")
        near = [r for r in h.rooms if r.floor == f and r.name.startswith("収納") and HL._rect_gap(r, t) <= 150]
        assert {r.name for r in near} == {"収納（主寝室）" if f == "1F" else "収納（居室D）"}
        for r in near:
            assert r.rect[3] <= t.rect[1]
        wx = 10050 if f == "1F" else 10150
        cl = near[0]
        for w in h.walls:
            if w.floor != f or w.mat != "lgs":
                continue
            for op in w.openings:
                from shapely.geometry import box as sb
                p = (sb(w.c - w.t / 2, op.u0, w.c + w.t / 2, op.u1) if w.axis == "y" else sb(op.u0, w.c - w.t / 2, op.u1, w.c + w.t / 2)).buffer(1)
                if p.intersects(sb(*cl.rect)):
                    assert w.axis == "y" and w.c == wx


def test_09_sound(h):
    walls = {(w.floor, w.c, w.a): w for w in h.walls if w.mat == "lgs" and w.axis == "y"}
    assert walls[("1F", 9950, 9750)].t == 300 and walls[("2F", 10000, 9750)].t == 400
    assert abs(HL.space_v68(h)["toilets"]["1F"]["dist"] - 300) < 1e-6 and abs(HL.space_v68(h)["toilets"]["2F"]["dist"] - 400) < 1e-6


def test_10_summary(h, h66):
    assert HL.summary(h) == HL.summary(h66)


def test_11_structure(h, h66):
    s1, s2 = PF.seismic(h), PF.seismic(h66)
    assert {k: v["ecc"] for k, v in s1["stories"].items()} == pytest.approx({k: v["ecc"] for k, v in s2["stories"].items()}, abs=1e-12)
    assert HL.wall_quantity(h) == HL.wall_quantity(h66)
    assert h.LV.RC_LINES == LV66.RC_LINES and h.LV.OPENINGS == LV66.OPENINGS and h.LV.WINDOWS == LV66.WINDOWS


def test_12_legal(legal, h66):
    rows = legal[0]
    from collections import Counter
    c = Counter(r["result"] for r in rows)
    assert len(rows) == 157 and c["不適合"] == 0 and c["要確認"] == 44 and c["適合"] == 109 and c["対象外"] == 4
    assert next(r for r in rows if "トイレの位置・隣接居室の収納" in r["item"])["result"] == "適合"
    assert "9m² 単位" in next(r for r in rows if r["item"].startswith("余剰面積"))["planned"]
    r6 = HL.checks(h66)[0]
    assert len(r6) == 156 and Counter(r["result"] for r in r6)["要確認"] == 44


def test_13_lighting(h):
    its = FN.items(h)
    ls = LT.lines(h, its) if hasattr(LT, "lines") else None
    codes = {r.name: LT.room_code(h, r) for r in h.rooms if r.floor in ("1F", "2F")}
    assert codes["収納（主寝室）"] == "MBS" and codes["収納（居室D）"] == "DCL" and codes["通路（トイレ前）"] in ("CTP1", "CTP2", "CTP")
    lns = LT.lines(h, its)
    assert len(lns) == 37 and len(LT.downlights(h, its, lns)) == 21
    assert round(sum(l["L"] * l["lm_per_m"] for l in lns)) == 217_610_000
    tb = LT.illuminance_table(h, its)
    for r in tb:
        if r["room"] == "通路（トイレ前）":
            assert r["E"] >= 100 if "E" in r else True
        if r["room"].startswith("トイレ"):
            assert r.get("E", 200) >= 200
        if r["room"].startswith("収納（主寝室）") or r["room"].startswith("収納（居室D）"):
            assert r.get("E", 0) == 0


def test_14_furniture(h, h66):
    its = FN.items(h)
    assert FN.check(h, its) == [] and len(its) == 59
    rc = {i.id: tuple(i.rect) for i in its}
    assert rc["T1-W"] == rc["T3-W"] == (8950, 11700, 9450, 12200) and rc["T1-H"] == rc["T3-H"] == (8300, 10500, 8600, 11100)
    rc6 = {i.id: tuple(i.rect) for i in FN.items(h66)}
    assert rc6["T1-W"] == (9200, 9450, 9700, 9950) and rc6["T1-H"] == (9400, 10250, 9700, 10850)


def test_15_wifi(h):
    st = WF.room_stats(h)
    sm = WF.summarize(st, h.spec["wifi"])
    assert sm["general_ok"] if "general_ok" in sm else True
    assert sm["general_cover_1F"] >= 0.90 and sm["general_cover_2F"] >= 0.90 and sm["general_min"] >= -75 and sm["premium_min"] >= -55
    st66 = WF.room_stats(H66.house())
    q = lambda S: sorted((s["floor"], s["name"], round(s["min"], 1)) for s in S if s["cls"] == "premium")
    assert q(st) == q(st66) and sm["quiet_ok"] is False and sm["n_quiet"] == 5 and sm["general_ok"] is True
    wc = lambda S: next(s for s in S if s["floor"] == "1F" and s["name"].startswith("トイレ"))["med"]
    assert wc(st) > wc(st66)                       # トイレの電波は強くなる（水回りは要確認のまま）


def test_16_lifeline(h, h66):
    a = LS.simulate("S66", LS.context(house=h))
    b = LS.simulate("S66", H66.context())
    assert a["annual"] == b["annual"] and a["costs"]["total"] == b["costs"]["total"]
    assert abs(a["costs"]["total"] - 566208.96) < 0.01


def test_17_ps_and_plumbing(h):
    ll = h.spec["long_life"]
    ps = {x[0]: x for x in ll["ps"]}
    assert ps["PS-T"][2] == [8300, 11800, 8700, 12200] and ps["PS-T"][3] == "-y"
    co = {x[0]: x for x in ll["cleanouts"]}
    assert co["CO-2"][1:4] == [8500, 12000, "EN"]
    assert ll["branches"][0] == [[8500, 12000], [8500, 11700], [5600, 11700]]
    sl = {x[0]: x for x in ll["sleeves"]}
    assert sl["SL-P15"][1:3] == ["X3", 11700]
    assert "SF-3" in [x[0] for x in h.spec["mech_rooms"]["sleeves"]]
    fh = {x[0]: x for x in ll["floor_hatches"]}
    assert fh["FH-3"][1] == "トイレ（手洗い付）" and fh["FH-3"][2] == [9100, 10550, 9700, 11150]
    t = room(h, "1F", "トイレ（手洗い付）").rect
    f3 = fh["FH-3"][2]
    assert t[0] <= f3[0] and f3[2] <= t[2] and t[1] <= f3[1] and f3[3] <= t[3]
    assert MT.access(h)["ok"]
    # 枝管・主管が基礎壁を横切る点にはスリーブがある（X3 を横切る枝管は SL-P15）
    assert any(s[1] == "X3" and s[2] == 11700 for s in ll["sleeves"])


def test_18_wiring(h):
    sl = next(s for s in h.spec["wifi"]["sleeves"] if s["id"] == "SL-C10")
    assert sl["xy"] == [8200, 9000]
    assert WR.check(h) == []


def test_19_sheet_labels():
    t = (ROOT / "src" / "long_life_sheets.py").read_text(encoding="utf-8")
    for w in ("2F 収納（トイレ）", "PS-2", "SF7", "x7,000"):
        assert w not in t


def test_20_frozen_v66(tmp_path, h66):
    o1 = V66.write_outputs(tmp_path / "a")
    for p in o1:
        assert p.read_bytes() == (ROOT / p.relative_to(tmp_path / "a")).read_bytes(), p.name
    o2 = AP.write_outputs(tmp_path / "b", tag="v66")
    for k, p in o2.items():
        assert p.read_bytes() == (ROOT / p.relative_to(tmp_path / "b")).read_bytes(), p.name
    ll = h66.spec["long_life"]
    assert [x for x in ll["ps"] if x[0] == "PS-T"][0][2] == [9400, 9950, 9700, 10250]
    assert [x for x in ll["floor_hatches"] if x[0] == "FH-3"][0][2] == [8500, 11600, 9100, 12200]
    assert [x for x in ll["cleanouts"] if x[0] == "CO-2"][0][1:3] == [9550, 10100]


def test_21_finance():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 22 and a.hexdigest() == FINANCE_SHA


def test_22_docs():
    assert "## 74." in (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "layout_v68.py" in rd and "v6.8" in rd
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    # v6.9 で最新の stale は v6.9。v6.8 の記録は stale_note_v68 に残る
    assert d["stale_since"] == "v7.0" and "stale_note_v68" in d and d["rooms"]["cuts"]["R2-04_roomD"]["stale_since"] == "v6.9"


def test_23_deterministic(h):
    assert HL.checks(h) == HL.checks(h)
    assert HL.space_v68(h) == HL.space_v68(h)
