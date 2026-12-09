"""v5.5 の試験（室・外形は v5.4 と同じ: 外形 14.10×13.65m・7 室の縮小は v5.2 のまま・蓄電室の撤廃は v5.4。v5.5 は屋外蓄電池 OB-1 の 2 日化・停電 2 日・LEGAL 167 行。spec_v55 §4.2）。

    cd rc-building && python3 -m pytest tests/test_v55_layout.py -q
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


def test_battery_room_removed(h, rm):
    """蓄電室がない（v5.4）。ROOMS・PARTS・属性・spec のどれにも残らない。"""
    import layout_v55 as LV
    assert not hasattr(h, "battery_room") and not hasattr(h, "battery_walls") and not hasattr(h, "battery_door")
    assert not any(r[0] == "蓄電室" for r in LV.ROOMS) and not any(p[7] == "1h" for p in LV.PARTS)
    assert not hasattr(LV, "BATTERY")
    assert ("1F", "蓄電室") not in rm
    eq = h.spec["mech_rooms"]["equipment"]
    assert not any(e[0].startswith("MB-") for e in eq) and not any(s[0] in ("SL-B1", "SL-B2") for s in h.spec["mech_rooms"]["sleeves"])
    assert not any(w.sound == "1h" for w in h.walls if hasattr(w, "sound"))
    assert h.spec["battery"]["location"] == "outdoor" and h.spec["battery"]["id"] == "OB-1" and "outer" not in h.spec["battery"]


def test_spare_room_merged(h, rm):
    """未割当（1F 東）が 1 室 (8600,6300,14000,8750)・13.23m²（旧 蓄電室 4.30m² を統合）。"""
    sp = rm[("1F", "未割当（1F 東）")]
    assert len(sp) == 1 and tuple(sp[0].rect) == (8600, 6300, 14000, 8750) and abs(sp[0].area - 13.23) < 0.05
    doors = [(w.c, op.u0, op.u1) for w in h.walls if w.floor == "1F" and w.axis == "x" and w.c == 6250 for op in w.openings]
    assert doors == [(6250, 9000, 9800)]                                       # ジムから入る木製片開き戸 1 か所だけ
    assert max(w.b for w in h.walls if w.floor == "1F" and w.axis == "x" and w.c == 6250 and w.cat == "partition") == 14000


def test_outdoor_battery(h):
    """OB-1 の配置判定（spec_v55 §3.3）: 42kWh・21kWh 級×2・カーポート東脇・架台 FGL+1,200。"""
    ob = h.outdoor_battery()
    assert ob["id"] == "OB-1" and ob["nominal_kwh"] == 42 and len(ob["units"]) == 2 and all(u["kwh"] == 21 for u in ob["units"])
    assert ob["base_z"] == 1200 and ob["units"][0].get("pcs") is True
    ck = h.outdoor_battery_check()
    assert ck["water_dist"] >= 200 and ck["building_dist"] >= 3000 and ck["fence_dist"] >= 300
    assert ck["carport_overlap"] == 0 and ck["carport_dist"] >= 1000 and ck["stall_overlap"] == 0
    assert ck["base_ok"] and ck["cross"] == [] and ck["cross_ok"] and abs(ck["feed_len"] - 945) < 1 and ck["cliff_overlap"] == 0      # v5.6: S0 は 12m 帯の門の線の内側（がけなし）


def test_mc9_in_mech_room(h):
    """MC-9 排煙用予備電源盤は 2F 機械室内の壁掛けで、床置き機器・MD-1 の軌跡と重ならない。"""
    mr = h.spec["mech_rooms"]
    mc9 = [e for e in mr["equipment"] if e[0] == "MC-9"]
    assert len(mc9) == 1
    r = sb(*mc9[0][3])
    assert sb(*mr["rect"]).contains(r) and mc9[0][5] == 900                       # 壁掛け（z0=900）
    for e in mr["equipment"]:
        if e[0] != "MC-9" and (len(e) < 6 or e[5] < 2000) and e[5] == 0 if len(e) > 5 else False:
            assert not sb(*e[3]).intersects(r), e[0]                           # 床置き機器
    cr = h.clearance_report()
    assert cr["mech_swing_hits"]["MD-1"] == [] and cr["mech_aisle"] >= 900


def test_grid_and_frame(h):
    assert h.gx == [0, 4800, 8500, 14100] and h.gy == [0, 4800, 8850, 13650] and h.t == 200
    assert abs(sum(h.floor_area(f) for f in h.floors) - 384.93) < 0.05          # v5.1 は 384.93（−16.83）
    assert abs(h.W - 14100) < 1 and abs(h.D - 13650) < 1


def test_room_areas(h, rm):
    """7 室の目標（spec_v52 §1）: ±0.1 畳（±0.162m²）。"""
    tg = {("1F", "リビング・ダイニング"): 21.078, ("1F", "キッチン"): 17.696, ("1F", "浴室"): 8.10, ("1F", "主寝室"): 8.10,
          ("1F", "居室1"): 8.10, ("1F", "ジム"): 32.40}
    for k, v in tg.items():
        assert abs(A(rm, *k) - v) <= 0.162, (k, A(rm, *k), v)
    assert abs(A(rm, "2F", "シアター") - 22.54) < 0.05 and 13.7 <= A(rm, "2F", "シアター") / 1.62 <= 14.3


def test_genkan_ratio(h, rm):
    """v5.2 は 8〜10% の要件を廃止（施主は玄関を縮める指示。割合は参考値）。玄関ホールは 6.48m² ±0.162。"""
    tot1 = sum(r.area for r in h.rooms if r.floor == "1F")                       # v5.4: 171.94（蓄電室を足さない）
    assert abs(tot1 - 171.94) < 0.05
    gen = sum(A(rm, "1F", n) for n in ("玄関土間", "式台", "玄関ホール", "玄関収納"))
    assert 0.07 <= gen / tot1 <= 0.085
    assert abs(A(rm, "1F", "玄関ホール") - 6.48) <= 0.162


def test_program(h, rm):
    assert not [k for k in rm if k[0] == "2F" and any(s in k[1] for s in ("浴室", "シャワー", "脱衣", "書庫"))]
    assert sum(1 for k in rm if k[1].startswith("トイレ") and k[0] == "1F") == 1 and sum(1 for k in rm if k[1].startswith("トイレ") and k[0] == "2F") == 1
    assert rm[("1F", "トイレ（手洗い付）")][0].rect == rm[("2F", "トイレ（手洗い付）")][0].rect          # 上下で同じ矩形
    beds = [k for k in rm if k[1] in ("主寝室", "居室1", "居室A", "居室B", "居室C", "居室D")]
    assert len(beds) == 6
    for n in ("図書室", "シアター", "前室（音響ロック）", "トイレ（手洗い付）", "機械室"):          # 2F の部屋数は維持
        assert ("2F", n) in rm
    assert ("2F", "機械室") in rm and ("1F", "機械室") not in rm and h.spec["mech_rooms"]["floor"] == "2F"
    assert rm[("1F", "ジム")][0].rect[0] >= h.gx[2]


def test_corridors_and_single_stair(h, rm):
    for (f, n), rs in rm.items():
        if n.startswith("廊下"):
            for r in rs:
                x0, y0, x1, y1 = r.rect
                assert min(x1 - x0, y1 - y0) == 1100, (f, n)
    assert len(h.stairs) == 1
    s = h.stairs[0]
    assert s.width >= 1200 and s.landing_depth >= 1200 and s.landing_depth >= s.width
    assert (s.x0, s.x1, s.y_entry, s.direction, s.n, s.tread) == (8600, 11100, 10050, 1, 20, 250)
    assert tuple(s.hole) == (8600, 10050, 11100, 13550)
    assert len(h.slab_holes("2F")) == 1


def test_under_stair_storage(h):
    us = h.under_stair
    assert abs(us["def1_area"] - 4.025) < 0.02 and abs(us["def1_vol"] - 5.8275) < 0.05
    assert abs(us["def2_area"] - 6.425) < 0.02
    assert all(1000 <= z["h"] <= 1600 for z in us["zones"] if z["count"])
    assert all(z["h"] > 1600 for z in us["zones"] if z["aisle"]) and all(z["h"] < 1000 for z in us["zones"] if z["dead"])
    # 床面積に影響しない（階段室の 9.00m² に含まれる）
    assert abs(sum(r.area for r in h.rooms if r.floor == "1F" and r.name == "階段") - 8.75) < 0.01
    import layout_v55 as LV
    assert [(z["kind"], z["rect"], z["h"], z["count"]) for z in us["zones"]] == [tuple(z) for z in LV.UNDER_STAIR]


def test_gym_clearance_and_theater(h, rm):
    cr = h.clearance_report()
    assert not any(cr["mech_swing_hits"].values()) and cr["mech_aisle"] >= 900
    assert not cr["lane_hits"] and abs(cr["usable"] - 32.40) <= 0.162                 # v5.4: 蓄電室との離隔 800 は対象なし
    assert not any(k in cr for k in ("min", "rack_front", "battery_swing_hits", "zone"))
    assert sb(*rm[("2F", "シアター")][0].rect).intersection(sb(*rm[("1F", "ジム")][0].rect)).area / 1e6 > 20


def test_sound_adjacency(h, rm):
    beds = [("1F", "主寝室"), ("1F", "居室1"), ("2F", "居室A"), ("2F", "居室B"), ("2F", "居室C"), ("2F", "居室D")]
    for i, ki in enumerate(beds):
        for kj in beds[i + 1:]:
            if ki[0] == kj[0]:
                assert sb(*rm[ki][0].rect).distance(sb(*rm[kj][0].rect)) > 150, (ki, kj)
    for k in beds + [("2F", "図書室")]:
        for s in [("1F", "ジム"), ("2F", "シアター"), ("2F", "機械室"), ("1F", "ランドリー"), ("1F", "浴室"),
                  ("1F", "トイレ（手洗い付）"), ("2F", "トイレ（手洗い付）")]:
            if k[0] == s[0]:
                assert sb(*rm[k][0].rect).distance(sb(*rm[s][0].rect)) > 250, (k, s)


def test_furniture_and_kitchen(h):
    its = FU.items(h)
    assert not FU.check(h, its)
    assert KO.passages(h, its)["ok"]
    assert min(v for _, v in KO.aisles(h, its)) >= 1100


def test_structure_and_envelope(h):
    se = PF.seismic(h)
    assert max(v["ecc"] for v in se["stories"].values()) <= 0.13
    assert all(v["wall_rate"] >= 12 for v in se["stories"].values())
    tb = PF.envelope_tb(h)
    assert tb["UA_tb"] < 0.26
    env = tb["env"]
    Lx, Ly = (h.W + h.t) / 1000, (h.D + h.t) / 1000
    assert abs(env["area"] - (2 * (Lx + Ly) * env["Hc"] / 1000 + 2 * Lx * Ly)) < 0.5


def test_legal_no_ng(h):
    rows, sm, wq = HL.checks(h)
    assert len(rows) == 155      # v5.6: 167→155
    bad = [x["item"] for x in rows if x["result"] == "不適合"]
    assert not bad, bad
    items = [x["item"] for x in rows]
    for k in ("階段 1 か所・有効 1.2m（v5.1）", "階段下収納（高さ 1.0〜1.6m）", "令5章2節（令117条）の適用と 2F の歩行距離（参考・令120条）", "2 方向避難の代替（避難用開閉窓・避難はしご・庇）", "蓄電室の撤廃（v5.4）", "停電時の電源（v5.5 屋外蓄電池・2 日）", "屋外蓄電池の浸水対策（設計上の浸水余裕 FGL+1.0m）"):
        assert k in items, k
    assert abs(sm["total"] - 384.93) < 0.05


def test_surplus_table(h):
    sp = h.surplus_report()
    assert abs(sp["1F"]["area"] - 13.23) < 0.05 and sp["1F"]["units"] == 0 and abs(sp["1F"]["rem"] - 13.23) < 0.05
    assert abs(sp["2F"]["area"] - 35.42) < 0.1 and sp["2F"]["units"] == 1
    assert sp["計"]["units"] == 1 and abs(sp["計"]["rem"] - 23.65) < 0.1 and abs(sp["計"]["area"] - 48.65) < 0.1


def test_history_saved():
    d = json.load(open(ROOT / "docs/history/layout_v50.json", encoding="utf-8"))
    assert d["version"] == "v5.0" and d["commit"] == "27ca505" and "layout_v50" in d and abs(d["floor_area"] - 444.31) < 0.05
    assert not (ROOT / "src/layout_v50.py").exists()
    d4 = json.load(open(ROOT / "docs/history/layout_v447.json", encoding="utf-8"))
    assert d4["version"] == "v4.47" and d4["commit"] == "392cdeb"
    d5 = json.load(open(ROOT / "docs/history/layout_v51.json", encoding="utf-8"))
    assert d5["version"] == "v5.1" and d5["commit"] == "5148ecd" and "layout_v51" in d5 and abs(d5["floor_area"] - 401.76) < 0.05
    assert not (ROOT / "src/layout_v51.py").exists()
    d52 = json.load(open(ROOT / "docs/history/layout_v52.json", encoding="utf-8"))
    assert d52["version"] == "v5.2" and d52["commit"] == "68501ec" and abs(d52["floor_area"] - 384.93) < 0.05 and "layout_v52" in d52
    assert any(r[1] == "蓄電室" for r in d52["rooms"]) and "rect" in d52["battery"] and any(e[0] == "MB-1" for e in d52["mech_rooms"]["equipment"])
    assert not (ROOT / "src/layout_v52.py").exists()
    d54 = json.load(open(ROOT / "docs/history/layout_v54.json", encoding="utf-8"))
    assert d54["version"] == "v5.4" and d54["commit"] == "5adad78" and abs(d54["floor_area"] - 384.93) < 0.05 and "layout_v54" in d54
    assert d54["battery"]["nominal_kwh"] == 16 and "MC-9" in json.dumps(d54["mech_rooms"], ensure_ascii=False) and abs(d54["ua_tb"] - 0.2474) < 0.0005
    assert not (ROOT / "src/layout_v54.py").exists()


def test_structure_prediction(h):
    """spec_v54 §3.1・§3.2 の予測（偏心率 ±0.002・UA ±0.0005・壁量）。"""
    se = PF.seismic(h)["stories"]
    exp = {("1F", "X方向"): 0.0700, ("1F", "Y方向"): 0.0249, ("2F", "X方向"): 0.0410, ("2F", "Y方向"): 0.0206}
    for k, v in exp.items():
        assert abs(se[k]["ecc"] - v) <= 0.002, (k, se[k]["ecc"])
    wq = {("1F", "X方向"): 19.64, ("1F", "Y方向"): 21.82, ("2F", "X方向"): 20.42, ("2F", "Y方向"): 24.94}
    for k, v in wq.items():
        assert abs(se[k]["wall_rate"] - v) <= 0.02, k
    assert abs(PF.envelope_tb(h)["UA_tb"] - 0.2474) <= 0.0005


def test_battery_two_days(h):
    """v5.5 停電 2 日（spec_v55 §1.2・§3.5）: D モード・寿命末期・低温で 48h。"""
    en = PF.energy(h, PF.heat_load(h))
    bs = PF.battery_sizing(h, en)
    assert abs(bs["factor"] - 0.684) < 1e-4 and abs(bs["factor_cold"] - 0.6498) < 1e-4
    hr = bs["hours_no_sun"]
    for key, v in ((("D", "new"), 72.5), (("D", "eol"), 51.7), (("D", "eol_cold"), 48.4), (("D", "reserve"), 29.4)):
        assert abs(hr[key] - v) <= 0.1, (key, hr[key])
    d = bs["design"]
    assert d["ok"] and abs(d["nominal_min"] - 41.7) <= 0.1 and abs(d["need"] - 27.1) < 1e-6 and d["hours"] >= 48.0 and abs(d["cloudy_days"] - 3.1) <= 0.1
    t = h.spec["battery"]["target"]
    assert abs(t["hours_no_sun_new"] - hr[("D", "new")]) <= 0.1 and abs(t["hours_no_sun_eol"] - hr[("D", "eol")]) <= 0.1
    assert abs(t["hours_no_sun_eol_cold"] - hr[("D", "eol_cold")]) <= 0.1 and abs(t["hours_reserve"] - hr[("D", "reserve")]) <= 0.1
    assert abs(bs["pv"]["carport"]["avg"] - 18.8) <= 0.1 and bs["pv"]["carport"]["avg"] > bs["rows"]["D"]["kwh"]


def test_carport_modules(h):
    """カーポートの PV モジュール割付（25 枚・410W・5×5 横置き）と寸法の不変。"""
    c = h.spec["exterior"]["carport"]
    m = c["modules"]
    en = PF.energy(h, PF.heat_load(h))
    assert abs(m["n"] * m["w"] / 1000 - en["cp_kwp"]) / en["cp_kwp"] <= 0.01
    assert 5 * m["size"][0] <= c["w"] and 5 * m["size"][1] <= c["d"]
    assert (c["w"], c["d"]) == (8800, 6100) and list(h.carport[:2]) == [5545, -10445]      # v5.6: 門の内側（S0）


def test_shading_unchanged_by_ob1(h):
    """OB-1 は solar_obstacles にあり、カーポート・菜園の影損失は変わらない（spec_v55 §3.3）。"""
    import sightshade as SS
    import lifestyle as LS
    assert sum(1 for it in SS.solar_obstacles(h).items if it[3] == "屋外蓄電池 OB-1") == 2
    assert abs(SS.pv_shading(h)["carport"]["loss"] - 0.00576) <= 1e-4      # v5.6: S0 の影損失（菜園は廃案）
    assert LS.farm_sun(h) is None or LS.farm_sun(h).get("farm") is None
