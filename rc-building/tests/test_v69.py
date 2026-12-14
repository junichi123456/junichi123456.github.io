"""v6.9 主寝室・居室D の規模変更・トイレの配置変更（南東の RC 入隅）・PS と収納（PS 東）の扉の干渉の是正の試験。

    python3 -m pytest tests/test_v69.py -q
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pytest
from shapely.geometry import box as sb
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ap_plan as AP  # noqa: E402
import furniture as FN  # noqa: E402
import history_v68 as H68  # noqa: E402
import house_legal as HL  # noqa: E402
import layout_v68 as LV68  # noqa: E402
import layout_v69 as LV69  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import lifeline_v66 as V66  # noqa: E402
import lighting as LT  # noqa: E402
import maintenance as MT  # noqa: E402
import performance as PF  # noqa: E402
import wifi as WF  # noqa: E402
import wiring as WR  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "57468c76b62adff9d3591810c62a6d1efb2fd3060e047f0b43cc49334b5a26d4"
BAND = (8300, 7200, 12600, 12200)


@pytest.fixture(scope="module")
def h():
    return House(ROOT)


@pytest.fixture(scope="module")
def h68():
    return H68.house()


@pytest.fixture(scope="module")
def legal(h):
    import history_v69 as H69
    return HL.checks(H69.house())      # v7.0: v6.9 の LEGAL（158 行・適合 110・要確認 44）は v6.9 の凍結文脈（コンセントなし）で再現


def room(h, f, n):
    return next(r for r in h.rooms if r.floor == f and r.name == n)


def test_01_layout(h, h68):
    assert h.layout_tag == "v6.9" and h.LV.__name__ == "layout_v69"
    assert h68.layout_tag == "v6.8" and h68.LV.__name__ == "layout_v68"


def test_02_rooms(h):
    exp = {("1F", "廊下（東）"): ((8300, 7200, 9850, 8750), 2.4025, "circ", False),
           ("2F", "廊下（東）"): ((8300, 7200, 9850, 8750), 2.4025, "circ", False),
           ("1F", "トイレ（手洗い付）"): ((9950, 7200, 12600, 8550), 3.5775, "req", False),
           ("2F", "トイレ（手洗い付）"): ((9950, 7200, 12600, 8550), 3.5775, "req", False),
           ("1F", "主寝室"): ((8300, 8850, 12600, 12200), 14.405, "req", True),
           ("2F", "居室D"): ((8300, 8850, 12600, 12200), 14.405, "req", True)}
    for (f, n), (rc, a, k, hab) in exp.items():
        r = room(h, f, n)
        assert tuple(r.rect) == rc and abs(r.area - a) < 0.001 and r.kind == k and r.habitable is hab, (f, n)
    names = {(r.floor, r.name) for r in h.rooms}
    for gone in (("1F", "通路（トイレ前）"), ("2F", "通路（トイレ前）"), ("1F", "収納（主寝室）"), ("2F", "収納（居室D）")):
        assert gone not in names
    assert room(h, "1F", "トイレ（手洗い付）").rect == room(h, "2F", "トイレ（手洗い付）").rect
    assert abs(room(h, "1F", "主寝室").area / 1.62 - 8.892) < 0.001                  # 14.405/1.62


def test_03_parts():
    got = {(p[0], p[1], p[2], p[3]): p for p in LV69.PARTS}
    removed = {("1F", "x", 8250, 8300), ("1F", "x", 8250, 9900), ("1F", "y", 9250, 8300), ("1F", "y", 10050, 8300), ("1F", "y", 9950, 9750), ("1F", "x", 9800, 8300),
               ("2F", "x", 8250, 8300), ("2F", "x", 8250, 9900), ("2F", "y", 9250, 8300), ("2F", "y", 10150, 8300), ("2F", "y", 10000, 9750), ("2F", "x", 9800, 8300)}
    assert not (removed & set(got)) and len(LV69.PARTS) == len(LV68.PARTS) - 6
    for f in ("1F", "2F"):
        assert got[(f, "x", 8800, 8300)][4:8] == (9850, 100, [(8600, 9400, "swing", 1)], "D-50")
        assert got[(f, "x", 8700, 9850)][4:8] == (12600, 300, [], "D-60")
        assert got[(f, "y", 9900, 7200)][4:8] == (8550, 100, [(7300, 8100, "swing", 1)], "D-50")
    ds = [(6350, 5025), ]
    for f, c in (("1F", 6950), ("2F", 6975)):
        d = got[(f, "y", 6350, 5025)][6]
        assert d == [(5200, 5500, "swing", 1, "点検扉（DS-1・両開き）", 0), (5500, 5800, "swing", 1, "点検扉（DS-1・両開き）", 1)]
        assert got[(f, "y", c, 5025)][6] == [(5300, 5900, "swing", 1)]
    # v6.8 の表のうち触れていない行は同じ
    touched = removed | {("1F", "y", 6350, 5025), ("2F", "y", 6350, 5025), ("1F", "y", 6950, 5025), ("2F", "y", 6975, 5025)}
    keep = [p for p in LV68.PARTS if (p[0], p[1], p[2], p[3]) not in touched]
    assert [p for p in LV69.PARTS if p in keep] == keep


def test_03b_ps_doors_on_house(h):
    ps = [w for w in h.walls if w.floor == "1F" and w.axis == "y" and w.c == 6350 and w.a == 5025][0]
    leaves = sorted(ps.openings, key=lambda o: o.u0)
    assert [(o.u0, o.u1, o.hinge, o.swing) for o in leaves] == [(5200, 5500, 0, 1), (5500, 5800, 1, 1)]
    for f, c in (("1F", 6950), ("2F", 6975)):
        w = [w for w in h.walls if w.floor == f and w.axis == "y" and w.c == c and w.a == 5025][0]
        assert [(o.u0, o.u1, o.swing) for o in w.openings] == [(5300, 5900, 1)]


def test_04_band(h):
    for f, tot in (("1F", 138.0125), ("2F", 137.3025)):
        parts = [sb(*r.rect) for r in h.rooms if r.floor == f and sb(*r.rect).intersects(sb(*BAND).buffer(-1))]
        rooms_in = [r for r in h.rooms if r.floor == f and sb(*r.rect).within(sb(*BAND))]
        lg = [HL._wall_poly(w) for w in h.walls if w.floor == f and w.mat == "lgs" and HL._wall_poly(w).within(sb(*BAND).buffer(1))]
        bx = sb(*BAND)
        assert abs(bx.area / 1e6 - 21.5) < 1e-9
        assert abs(bx.difference(unary_union([sb(*r.rect) for r in rooms_in] + lg)).area) < 1
        assert abs(sum(r.area for r in rooms_in) - 20.385) < 0.001 and abs(unary_union(lg).area / 1e6 - 1.115) < 0.001
        assert abs(sum(r.area for r in h.rooms if r.floor == f) - tot) < 0.001


def test_05_space(h):
    sv = HL.space_v68(h)
    assert sv["gaps"]["1F"][0] < 0.005 and sv["gaps"]["2F"][0] < 0.005 and sv["band"]["1F"] == BAND
    for k in ("1F", "2F", "計"):
        s = sv["surplus9"][k]
        assert s["area"] == 0 and s["units"] == 0 and s["rem"] == 0
    assert abs(sv["gaps_all"]["1F"][0] - 1.6125) < 1e-6 and abs(sv["gaps_all"]["2F"][0] - 0.39) < 1e-6
    assert abs(sv["toilets"]["1F"]["dist"] - 300) < 1e-6 and abs(sv["toilets"]["2F"]["dist"] - 300) < 1e-6


def test_06_sound(h):
    for f, n in (("1F", "主寝室"), ("2F", "居室D")):
        assert HL._rect_gap(room(h, f, "トイレ（手洗い付）"), room(h, f, n)) > 250
    ps = next(x for x in h.spec["long_life"]["ps"] if x[0] == "PS-T")[2]
    assert ps == [12200, 7200, 12600, 7600]
    assert sb(*ps).distance(sb(*room(h, "1F", "主寝室").rect)) >= 1250 - 1e-6
    assert abs(HL._rect_gap(room(h, "1F", "主寝室"), room(h, "1F", "ジム")) - 2325) < 1e-6
    assert abs(HL._rect_gap(room(h, "2F", "居室D"), room(h, "2F", "シアター")) - 3525) < 1e-6
    walls = {(w.floor, w.c, w.a): w for w in h.walls if w.mat == "lgs" and w.axis == "x"}
    assert walls[("1F", 8700, 9850)].t == 300 and walls[("2F", 8700, 9850)].t == 300


def test_07_swing_conflicts(h, h68):
    for f in ("1F", "2F"):
        ov, wh = HL.swing_conflicts(h, f)
        assert ov == [] and wh == [], (f, ov, wh)
    assert len(HL.swing_polys(h, "1F")) == 9 and len(HL.swing_polys(h, "2F")) == 14
    for f in ("1F", "2F"):                                       # v6.8 は WD-6 の 2 枚が 0.1987m²／階 重なり、壁当たり 4（2 枚×2 面）
        ov, wh = HL.swing_conflicts(h68, f)
        assert len(ov) == 1 and abs(ov[0][2] / 1e6 - 0.1987) < 0.001
        assert len(wh) == 2 and all(abs(x[2] - 22338) < 5 for x in wh)


def test_08_structure(h, h68):
    s1, s2 = PF.seismic(h), PF.seismic(h68)
    assert {k: v["ecc"] for k, v in s1["stories"].items()} == pytest.approx({k: v["ecc"] for k, v in s2["stories"].items()}, abs=1e-12)
    assert HL.wall_quantity(h) == HL.wall_quantity(h68)
    assert h.LV.RC_LINES == LV68.RC_LINES and h.LV.OPENINGS == LV68.OPENINGS and h.LV.WINDOWS == LV68.WINDOWS
    assert HL.summary(h) == HL.summary(h68)


def test_09_legal(legal, h68):
    rows = legal[0]
    c = Counter(r["result"] for r in rows)
    assert len(rows) == 158 and c["不適合"] == 0 and c["要確認"] == 44 and c["適合"] == 110 and c["対象外"] == 4
    for key in ("トイレの位置・寝室の規模（v6.9）", "開き戸の軌跡の干渉", "室面積（v6.1 W1", "寝室の広さ"):
        assert next(r for r in rows if r["item"].startswith(key))["result"] == "適合", key
    r8 = HL.checks(h68)[0]
    assert len(r8) == 157 and Counter(r["result"] for r in r8)["適合"] == 109
    assert next(r for r in r8 if "トイレの位置・隣接居室の収納" in r["item"])["result"] == "適合"
    assert not any("（v6.9）" in r["item"] for r in r8)


def test_10_daylight(h):
    for f, n in (("1F", "主寝室"), ("2F", "居室D")):
        r = room(h, f, n)
        g = h.room_windows(r)
        need = r.area * h.spec["requirements"]["daylight_ratio"]
        assert abs(need - 2.2025) < 0.001 and abs(g * 3.0 - 5.28) < 0.001 and g * 3.0 >= need
    row = next(r for r in HL.checks(h)[0] if r["item"] == "採光 1F 主寝室")
    assert "必要 K ≧1.25" in row["planned"]


def test_11_furniture(h):
    its = FN.items(h)
    assert FN.check(h, its) == [] and len(its) == 61
    rc = {i.id: tuple(i.rect) for i in its}
    assert rc["T1-W"] == rc["T3-W"] == (12100, 7600, 12600, 8100) and rc["T1-H"] == rc["T3-H"] == (10900, 7200, 11500, 7500)
    assert rc["1MB-C1"] == (10000, 8850, 10800, 9300) and rc["1MB-W1"] == rc["D-W1"] == (8300, 10000, 8900, 11800)
    assert {i.id: i.h for i in its}["1MB-W1"] == 2000


def test_12_long_life(h):
    ll = h.spec["long_life"]
    assert {x[0]: x for x in ll["ps"]}["PS-T"][2:4] == [[12200, 7200, 12600, 7600], "-x"]
    assert {x[0]: x for x in ll["cleanouts"]}["CO-2"][1:4] == [12400, 7400, "EN"]
    assert ll["branches"][0] == [[12400, 7400], [12400, 11700], [5600, 11700]]
    L = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(ll["branches"][0], ll["branches"][0][1:]))
    assert L == 11100
    assert {x[0]: x for x in h.spec["mech_rooms"]["sleeves"]}["SF-3"][2] == [12400, 7400]
    fh = {x[0]: x for x in ll["floor_hatches"]}["FH-3"]
    t = room(h, "1F", "トイレ（手洗い付）").rect
    assert fh[2] == [11000, 7900, 11600, 8500] and t[0] <= fh[2][0] and fh[2][2] <= t[2] and t[1] <= fh[2][1] and fh[2][3] <= t[3]
    ch = {x[0]: x for x in ll["ceiling_hatches"]}["CH-3"][2]
    r = room(h, "2F", "廊下（東）").rect
    assert r[0] <= ch[0] and ch[2] <= r[2] and r[1] <= ch[1] and ch[3] <= r[3]
    assert any(s[1] == "X3" and s[2] == 11700 for s in ll["sleeves"])                         # 枝管が X3 を横切る点（u11,700）
    a = MT.access(h)
    assert a["ok"] and (a["manways"], a["hatches"], a["ch"], a["ps"], a["co"]) == (10, 3, 5, 3, 6)
    # 管底（1/100）: CO-2 GL+472.5 → SL-P15（東の外壁から 4,300＋X3 まで 4,200）GL+387.5 → 合流点 GL+361.5 ＞ 主管 約 GL+267
    inv = 472.5 - 4300 / 100 - 4200 / 100
    assert abs(inv - 387.5) < 1e-9 and abs(inv - 2600 / 100 - 361.5) < 1e-9 and 361.5 > 267


def test_13_wifi_wiring(h):
    aps = {a["id"]: a["xy"] for a in h.spec["wifi"]["aps"]}
    assert aps["AP1-6"] == aps["AP2-8"] == [10750, 10750] and aps["AP1-7"] == [9250, 7750] and len(aps) == 14
    st = WF.room_stats(h)
    sm = WF.summarize(st, h.spec["wifi"])
    assert sm["general_ok"] and sm["premium_min"] >= -55 and sm["general_cover_1F"] >= 0.90 and sm["general_cover_2F"] >= 0.90
    assert abs(sm["premium_min"] + 51.6) < 0.1
    wet = [r for r in h.rooms if WF.room_class(h.spec["wifi"], f"{r.floor} {r.name}") == "quiet"]
    for a in h.spec["wifi"]["aps"]:
        for r in wet:
            if r.floor == a["floor"]:
                assert not (r.rect[0] <= a["xy"][0] <= r.rect[2] and r.rect[1] <= a["xy"][1] <= r.rect[3]), (a["id"], r.name)
    assert WR.check(h) == [] and WR.lan_total(h) == 19
    ln = {r["id"]: r["length_m"] for r in WR.routes(h)}
    assert abs(ln["AP1-6"] - 30.02) < 0.01 and abs(ln["AP1-7"] - 25.07) < 0.01 and abs(ln["AP2-8"] - 20.12) < 0.01
    sl = {s["id"]: s for s in h.spec["wifi"]["sleeves"]}
    assert sl["SL-C7"]["xy"] == [9200, 7100] and sl["SL-C10"]["xy"] == [8200, 9000]
    lan = {x["id"]: x for x in h.spec["wifi"]["lan_outlets"]}
    assert lan["LAN-D"]["xy"] == [8300, 9800]


def test_14_lighting(h):
    its = FN.items(h)
    lns = LT.lines(h, its)
    assert len(lns) == 37 and len(LT.downlights(h, its, lns)) == 19
    assert round(sum(l["L"] * l["lm_per_m"] for l in lns if l["kind"] == "line")) == 219_650_000
    for r in LT.illuminance_table(h, its):
        if r["room"].startswith("トイレ") or r["room"] in ("主寝室", "居室D"):
            assert r["E"] >= 200, r
        if r["room"] == "廊下（東）":
            assert r["E"] >= 100, r


def test_15_lifeline(h):
    a = LS.simulate("S66", LS.context(house=h))
    assert abs(a["costs"]["total"] - 565545.77) < 0.01 and abs(a["annual"]["demand"] - 19302.5) < 0.1
    import history_v66 as H66
    b = LS.simulate("S66", H66.context())
    assert abs(b["costs"]["total"] - 566208.96) < 0.01


def test_16_finance():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 13 and a.hexdigest() == FINANCE_SHA


def test_17_docs():
    assert "## 75." in (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "layout_v69.py" in rd and "v6.9" in rd and "layout_v68.py" in rd
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_since"] == "v7.0" and "stale_note_v69" in d and "stale_note_v68" in d
    assert d["rooms"]["cuts"]["R2-04_roomD"]["stale_since"] == "v6.9" and d["rooms"]["cuts"]["R1-17_master1"]["stale_since"] == "v6.9"


def test_18_deterministic(h):
    assert HL.checks(h) == HL.checks(h)
    assert HL.space_v68(h) == HL.space_v68(h)
    a, b = [[(i.id, tuple(i.rect)) for i in FN.items(h)] for _ in range(2)]
    assert a == b


def test_19_frozen(tmp_path, h68):
    o1 = V66.write_outputs(tmp_path / "a")
    for p in o1:
        assert p.read_bytes() == (ROOT / p.relative_to(tmp_path / "a")).read_bytes(), p.name
    o2 = AP.write_outputs(tmp_path / "b", tag="v66")
    for k, p in o2.items():
        assert p.read_bytes() == (ROOT / p.relative_to(tmp_path / "b")).read_bytes(), p.name
    ll = h68.spec["long_life"]
    assert [x for x in ll["ps"] if x[0] == "PS-T"][0][2] == [8300, 11800, 8700, 12200]
    assert [x for x in ll["floor_hatches"] if x[0] == "FH-3"][0][2] == [9100, 10550, 9700, 11150]
    assert [x for x in ll["cleanouts"] if x[0] == "CO-2"][0][1:3] == [8500, 12000]
    assert "rooms_v69" not in h68.spec
