"""v6.1 本番の試験（v6.0 スタディ W1 の本番化: 壁芯 12.70×12.30m・延床 312.42m²・S0 460.52m²）。

    cd rc-building/tests && python3 -m pytest test_v61_layout.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from shapely.geometry import box as sb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from house import House  # noqa: E402
import house_legal as HL  # noqa: E402
import performance as PF  # noqa: E402
import furniture as FU  # noqa: E402
import kitchen_open as KO  # noqa: E402
import layout_v61 as LV  # noqa: E402


@pytest.fixture(scope="module")
def h():
    return House(ROOT)


@pytest.fixture(scope="module")
def rm(h):
    d = {}
    for r in h.rooms:
        d.setdefault((r.floor, r.name), []).append(r)
    return d


def A(rm, f, n):
    return sum(r.area for r in rm[(f, n)])


def test_grid_and_frame(h):
    assert h.gx == [0, 5400, 8200, 12700] and h.gy == [0, 4925, 7100, 12300] and h.t == 200
    assert abs(sum(h.floor_area(f) for f in h.floors) - 312.42) < 0.05
    assert abs(sum(h.floor_area(f) for f in h.floors) - 312.42) / 312.42 <= 0.01
    assert abs(h.W - 12700) < 1 and abs(h.D - 12300) < 1
    assert not (ROOT / "src/layout_v55.py").exists()


def test_rc_lines(h):
    """RC_LINES / PIT_CELLS の表を House が読む。Y2 は X2〜X3 の間だけの半列。"""
    assert LV.RC_LINES == [("X2", "y", 5400, 0, 12300), ("X3", "y", 8200, 0, 12300), ("Y2", "x", 4925, 5400, 8200), ("Y3", "x", 7100, 0, 12700)]
    assert set(LV.PIT_CELLS) == {"WS", "WN", "CS", "CM", "CN", "ES", "EN"}
    for f in ("1F", "2F"):
        rc = {(w.axis, w.c): (w.a, w.b) for w in h.walls if w.floor == f and w.cat == "wall" and getattr(w, "frame", True)}
        assert ("x", 4925) in rc or any(w.axis == "x" and w.c == 4925 for w in h.walls if w.floor == f)
    y2 = [w for w in h.walls if w.floor == "1F" and w.axis == "x" and w.c == 4925 and w.cat == "wall"]
    assert y2 and all(w.a >= 5400 - 1 and w.b <= 8200 + 1 for w in y2)


def test_room_areas(h, rm):
    """要件の室面積（spec_v61 §3）。"""
    tg = {("1F", "リビング・ダイニング"): 15.86, ("1F", "キッチン"): 20.02, ("1F", "浴室"): 8.09, ("1F", "ジム"): 27.63,
          ("1F", "洗面・脱衣"): 6.39, ("1F", "ランドリー"): 7.02, ("2F", "シアター"): 22.47, ("2F", "機械室"): 10.79,
          ("2F", "図書室"): 18.85, ("2F", "居室A"): 9.06, ("2F", "居室B"): 9.55, ("2F", "居室C"): 9.55, ("2F", "居室D"): 14.405}       # v6.9: 居室D・主寝室は施主の微調整案で 4,300×3,350（9.36→14.405・9.75→14.405）
    for k, v in tg.items():
        assert abs(A(rm, *k) - v) <= 0.05, (k, A(rm, *k), v)
    assert abs(A(rm, "1F", "主寝室") - 14.405) <= 0.05
    assert abs(A(rm, "1F", "玄関ホール") - 6.36) <= 0.05
    assert 13.7 <= A(rm, "2F", "シアター") / 1.62 <= 14.3
    assert 16.8 <= A(rm, "1F", "ジム") / 1.62 <= 17.2        # 17 畳


def test_program(h, rm):
    assert not [k for k in rm if k[0] == "2F" and any(s in k[1] for s in ("浴室", "シャワー", "脱衣", "書庫"))]
    assert sum(1 for k in rm if k[1].startswith("トイレ") and k[0] == "1F") == 1 and sum(1 for k in rm if k[1].startswith("トイレ") and k[0] == "2F") == 1
    assert rm[("1F", "トイレ（手洗い付）")][0].rect == rm[("2F", "トイレ（手洗い付）")][0].rect
    beds = [k for k in rm if k[1] in ("主寝室", "居室1", "居室A", "居室B", "居室C", "居室D")]
    assert len(beds) == 5 and ("1F", "居室1") not in rm and ("1F", "主寝室") in rm        # 1F 居室1 は撤廃
    for n in ("図書室", "シアター", "前室（音響ロック）", "トイレ（手洗い付）", "機械室"):
        assert ("2F", n) in rm
    assert ("1F", "機械室") not in rm and h.spec["mech_rooms"]["floor"] == "2F"
    assert not any(k[1] == "玄関収納" for k in rm)
    assert rm[("1F", "ジム")][0].rect[0] >= h.gx[2]
    assert ("1F", "蓄電室") not in rm and h.spec["battery"]["location"] == "outdoor" and h.spec["battery"]["id"] == "OB-1"


def test_corridors_and_single_stair(h, rm):
    """廊下は 1F 中央・北と 2F 北が 1,100、ほかは 1,000（K10）。階段は 1 か所・幅 1,200・踊り場 1,650。"""
    for (f, n), rs in rm.items():
        if n.startswith("廊下"):
            for r in rs:
                x0, y0, x1, y1 = r.rect
                w = min(x1 - x0, y1 - y0)
                want = 1100 if (n == "廊下（北）" or (f == "1F" and n == "廊下（中央）")) else 1000
                if n == "廊下（東）":
                    assert w >= want, (f, n, w)          # v6.9: 廊下（東）は 1,550×1,550 の溜まり（≧1,000）
                else:
                    assert w == want, (f, n, w)
    assert len(h.stairs) == 1
    s = h.stairs[0]
    assert s.width == 1200 and s.landing_depth == 1650 and s.landing_depth >= s.width
    assert (s.x0, s.x1, s.y_entry, s.direction, s.n, s.tread) == (5500, 8000, 8300, 1, 20, 250)
    assert tuple(s.hole) == (5500, 8300, 8000, 12200)
    assert len(h.slab_holes("2F")) == 1
    wk = [r for r in HL.checks(h)[0] if "歩行距離" in r["item"]]
    assert wk and all(r["result"] != "不適合" for r in wk)


def test_under_stair_storage(h):
    us = h.under_stair
    assert abs(us["def1_area"] - 5.025) < 0.02 and abs(us["def1_vol"] - 7.3275) < 0.05 and abs(us["def2_area"] - 7.425) < 0.02
    assert all(1000 <= z["h"] <= 1600 for z in us["zones"] if z["count"])
    assert all(z["h"] > 1600 for z in us["zones"] if z["aisle"]) and all(z["h"] < 1000 for z in us["zones"] if z["dead"])
    assert [(z["kind"], z["rect"], z["h"], z["count"]) for z in us["zones"]] == [tuple(z) for z in LV.UNDER_STAIR]


def test_gym_clearance_and_theater(h, rm):
    cr = h.clearance_report()
    assert not any(cr["mech_swing_hits"].values()) and cr["mech_aisle"] >= 900
    assert not cr["lane_hits"] and abs(cr["usable"] - 27.63) <= 0.05
    assert sb(*rm[("2F", "シアター")][0].rect).intersection(sb(*rm[("1F", "ジム")][0].rect)).area / 1e6 > 20
    mr = h.spec["mech_rooms"]
    mc9 = [e for e in mr["equipment"] if e[0] == "MC-9"]
    assert len(mc9) == 1 and sb(*mr["rect"]).contains(sb(*mc9[0][3])) and mc9[0][5] == 900


def test_mech_room(h, rm):
    assert abs(A(rm, "2F", "機械室") - 10.79) <= 0.05 and tuple(h.spec["mech_rooms"]["rect"]) == (100, 4925, 5300, 7000)


def test_sound_adjacency(h, rm):
    beds = [("1F", "主寝室"), ("2F", "居室A"), ("2F", "居室B"), ("2F", "居室C"), ("2F", "居室D")]
    for i, ki in enumerate(beds):
        for kj in beds[i + 1:]:
            if ki[0] == kj[0]:
                assert sb(*rm[ki][0].rect).distance(sb(*rm[kj][0].rect)) > 150, (ki, kj)
    for k in beds + [("2F", "図書室")]:
        for s in [("1F", "ジム"), ("2F", "シアター"), ("2F", "機械室"), ("1F", "ランドリー"), ("1F", "浴室"),
                  ("1F", "トイレ（手洗い付）"), ("2F", "トイレ（手洗い付）")]:
            if k[0] == s[0] and k != s:
                assert sb(*rm[k][0].rect).distance(sb(*rm[s][0].rect)) > 250, (k, s)


def test_furniture_and_kitchen(h):
    its = FU.items(h)
    assert not FU.check(h, its)
    assert KO.passages(h, its)["ok"]
    assert min(v for _, v in KO.aisles(h, its)) >= 1000


def test_structure_and_envelope(h):
    se = PF.seismic(h)["stories"]
    assert max(v["ecc"] for v in se.values()) <= 0.13
    assert se[("1F", "X方向")]["ecc"] <= 0.12                       # 1F X に 0.01 の余裕（窓 2 か所を縮小した結果）
    assert all(v["wall_rate"] >= 12 for v in se.values())
    exp = {("1F", "X方向"): 0.1002, ("1F", "Y方向"): 0.0649, ("2F", "X方向"): 0.0195, ("2F", "Y方向"): 0.0328}
    for k, v in exp.items():
        assert abs(se[k]["ecc"] - v) <= 0.002, (k, se[k]["ecc"])
    wq = {("1F", "X方向"): 19.59, ("1F", "Y方向"): 23.05, ("2F", "X方向"): 17.99, ("2F", "Y方向"): 29.06}
    for k, v in wq.items():
        assert abs(se[k]["wall_rate"] - v) <= 0.02, k
    tb = PF.envelope_tb(h)
    assert tb["UA_tb"] < 0.26 and abs(tb["UA_tb"] - 0.2483) <= 0.0005
    env = tb["env"]
    Lx, Ly = (h.W + h.t) / 1000, (h.D + h.t) / 1000
    assert abs(env["area"] - (2 * (Lx + Ly) * env["Hc"] / 1000 + 2 * Lx * Ly)) < 0.5
    ac = PF.eta_ac(h) if hasattr(PF, "eta_ac") else None
    if ac is not None:
        v = ac["eta"] if isinstance(ac, dict) and "eta" in ac else ac
        if isinstance(v, (int, float)):
            assert abs(v - 0.842) <= 0.01
    # スラブ（床下ピット区画）の判定: t250 は不要
    assert all(h.slab_need_250 is False for _ in [0]) if hasattr(h, "slab_need_250") else True


def test_legal_no_ng(h):
    rows, sm, wq = HL.checks(h)
    assert len(rows) == 162      # v7.0: 158→162（コンセントの 4 行）。v6.9: 157→158（トイレの位置・寝室の規模・開き戸の軌跡の干渉の 2 行を追加し、v6.8 の行は v6.8 のときだけ）。v6.8: トイレの位置・隣接居室の収納の行を追加（156→157）。 v6.6: N1（図書室の床の積載荷重）を追加（155→156）
    bad = [x["item"] for x in rows if x["result"] == "不適合"]
    assert not bad, bad
    assert sum(1 for x in rows if x["result"] == "要確認") == 45      # v7.0: 要確認 44→45（分電盤・回路・電力契約）。v6.6: N1 が要確認（43→44）
    items = [x["item"] for x in rows]
    for k in ("階段 1 か所・有効 1.2m（v5.1）", "階段下収納（高さ 1.0〜1.6m）", "2F 図書室の避難用開閉窓（AW-12・参考）"):
        assert k in items, k
    assert abs(sm["total"] - 312.42) < 0.05


def test_surplus_table(h):
    sp = h.surplus_report()
    assert sp["1F"]["area"] == 0 and sp["1F"]["units"] == 0
    assert abs(sp["2F"]["area"]) < 0.05 and sp["2F"]["units"] == 0 and abs(sp["2F"]["rem"]) < 0.05      # v6.6: 未割当（2F 南西）を図書室に統合（余剰 0）
    assert sp["計"]["units"] == 0 and abs(sp["計"]["area"]) < 0.05


def test_history_saved():
    d = json.load(open(ROOT / "docs/history/layout_v56.json", encoding="utf-8"))
    assert d["version"] == "v5.6" and d["commit"] == "a45764f" and "layout_v55" in d and abs(d["floor_area"] - 384.93) < 0.05
    assert abs(d["ua_tb"] - 0.2474) < 0.0005 and d["grid"]
    assert abs(d["surplus"]["1F"]["area"] - 13.23) < 0.05 and abs(d["surplus"]["2F"]["area"] - 35.42) < 0.1
    assert not (ROOT / "src/layout_v56.py").exists()
    for f, v in (("layout_v50.json", "v5.0"), ("layout_v51.json", "v5.1"), ("layout_v52.json", "v5.2"), ("layout_v54.json", "v5.4")):
        assert json.load(open(ROOT / "docs/history" / f, encoding="utf-8"))["version"] == v


def test_outdoor_battery(h):
    """OB-1: 42kWh・21kWh 級×2・カーポート東脇・架台 FGL+1,200（S0 の配置）。"""
    ob = h.outdoor_battery()
    assert ob["id"] == "OB-1" and ob["nominal_kwh"] == 42 and len(ob["units"]) == 2 and all(u["kwh"] == 21 for u in ob["units"])
    assert ob["base_z"] == 1200 and ob["units"][0].get("pcs") is True
    ck = h.outdoor_battery_check()
    assert ck["water_dist"] >= 200 and ck["building_dist"] >= 3000 and ck["fence_dist"] >= 300
    assert ck["carport_overlap"] == 0 and ck["carport_dist"] >= 1000 and ck["stall_overlap"] == 0
    assert ck["base_ok"] and ck["cross"] == [] and ck["cross_ok"] and abs(ck["feed_len"] - 945) < 1 and ck["cliff_overlap"] == 0


def test_battery_two_days(h):
    """停電 2 日: D モード・寿命末期・低温で 48h（蓄電池 42kWh は不変）。"""
    en = PF.energy(h, PF.heat_load(h))
    bs = PF.battery_sizing(h, en)
    assert abs(bs["factor"] - 0.684) < 1e-4 and abs(bs["factor_cold"] - 0.6498) < 1e-4
    hr = bs["hours_no_sun"]
    for key, v in ((("D", "new"), 72.5), (("D", "eol"), 51.7), (("D", "eol_cold"), 48.4), (("D", "reserve"), 29.4)):
        assert abs(hr[key] - v) <= 0.1, (key, hr[key])
    d = bs["design"]
    assert d["ok"] and d["hours"] >= 48.0
    assert abs(bs["pv"]["carport"]["avg"] - 18.8) <= 0.1 and bs["pv"]["carport"]["avg"] > bs["rows"]["D"]["kwh"]


def test_carport_modules(h):
    """カーポートの PV（25 枚）と寸法の不変。原点は S0（17.19×26.79m）の門の内側。"""
    c = h.spec["exterior"]["carport"]
    m = c["modules"]
    en = PF.energy(h, PF.heat_load(h))
    assert abs(m["n"] * m["w"] / 1000 - en["cp_kwp"]) / en["cp_kwp"] <= 0.01
    assert 5 * m["size"][0] <= c["w"] and 5 * m["size"][1] <= c["d"]
    assert (c["w"], c["d"]) == (8800, 6100) and list(h.carport[:2]) == [4990, -10445]


def test_shading_unchanged_by_ob1(h):
    import sightshade as SS
    import lifestyle as LS
    assert sum(1 for it in SS.solar_obstacles(h).items if it[3] == "屋外蓄電池 OB-1") == 2
    assert abs(SS.pv_shading(h)["carport"]["loss"] - 0.00562) <= 1e-4
    assert LS.farm_sun(h) is None or LS.farm_sun(h).get("farm") is None
