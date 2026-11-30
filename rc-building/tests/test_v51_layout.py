"""v5.1 シアター 14 畳・階段 1 か所（有効 1.2m）・階段下収納・外形の縮小の試験（仕様 §10.1 の検算の pytest 化。v5.0 専用試験 test_v50_layout.py の置換）。

    cd rc-building && python3 -m pytest tests/test_v51_layout.py -q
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


def test_grid_and_frame(h):
    assert h.gx == [0, 5300, 9000, 14400] and h.gy == [0, 5000, 9050, 13950] and h.t == 200
    assert h.spec["building"]["frame_mm"] == [18250, 18250]
    assert abs(sum(h.floor_area(f) for f in h.floors) - 401.76) < 0.05


def test_room_areas(h, rm):
    rng = {("1F", "リビング・ダイニング"): (24.30, 27.54), ("1F", "浴室"): (10.0, 10.8), ("1F", "トイレ（手洗い付）"): (3.5, 3.8),
           ("1F", "主寝室"): (8.91, 9.72), ("1F", "居室1"): (8.91, 9.72), ("1F", "ジム"): (40.0, 42.0), ("1F", "ランドリー"): (7.0, 10.0),
           ("2F", "シアター"): (22.19, 23.17), ("2F", "前室（音響ロック）"): (3.5, 5.0), ("2F", "図書室"): (8.10, 10.53),
           ("2F", "トイレ（手洗い付）"): (3.5, 3.8), ("2F", "機械室"): (10.0, 11.0)}
    for n in "ABCD":
        rng[("2F", "居室" + n)] = (8.91, 10.53)
    for k, (lo, hi) in rng.items():
        assert lo <= A(rm, *k) <= hi, (k, A(rm, *k))
    assert abs(A(rm, "2F", "シアター") - 22.56) < 0.05
    assert 13.7 <= A(rm, "2F", "シアター") / 1.62 <= 14.3
    assert 43.74 <= A(rm, "1F", "リビング・ダイニング") + A(rm, "1F", "キッチン") <= 46.98
    assert 4.1 <= h.battery_room.area <= 4.5


def test_genkan_ratio(h, rm):
    tot1 = sum(r.area for r in h.rooms if r.floor == "1F") + h.battery_room.area
    gen = sum(A(rm, "1F", n) for n in ("玄関土間", "式台", "玄関ホール", "玄関収納"))
    assert 0.08 <= gen / tot1 <= 0.10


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
    assert (s.x0, s.x1, s.y_entry, s.direction, s.n, s.tread) == (9100, 11600, 10250, 1, 20, 250)
    assert tuple(s.hole) == (9100, 10250, 11600, 13850)
    assert len(h.slab_holes("2F")) == 1


def test_under_stair_storage(h):
    us = h.under_stair
    assert abs(us["def1_area"] - 4.275) < 0.02 and abs(us["def1_vol"] - 6.202) < 0.05
    assert abs(us["def2_area"] - 6.675) < 0.02
    assert all(1000 <= z["h"] <= 1600 for z in us["zones"] if z["count"])
    assert all(z["h"] > 1600 for z in us["zones"] if z["aisle"]) and all(z["h"] < 1000 for z in us["zones"] if z["dead"])
    # 床面積に影響しない（階段室の 9.00m² に含まれる）
    assert abs(sum(r.area for r in h.rooms if r.floor == "1F" and r.name == "階段") - 9.0) < 0.01
    import layout_v51 as LV
    assert [(z["kind"], z["rect"], z["h"], z["count"]) for z in us["zones"]] == [tuple(z) for z in LV.UNDER_STAIR]


def test_gym_clearance_and_theater(h, rm):
    cr = h.clearance_report()
    assert cr["min"][1] >= 800 and cr["rack_front"] >= 1000 and not any(cr["mech_swing_hits"].values()) and cr["mech_aisle"] >= 900
    assert not cr["lane_hits"] and not cr["battery_swing_hits"]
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
    assert len(rows) >= 160
    bad = [x["item"] for x in rows if x["result"] == "不適合"]
    assert not bad, bad
    items = [x["item"] for x in rows]
    for k in ("階段 1 か所・有効 1.2m（v5.1）", "階段下収納（高さ 1.0〜1.6m）", "令5章2節（令117条）の適用と 2F の歩行距離（参考・令120条）", "2 方向避難の代替（避難用開閉窓・避難はしご・庇）"):
        assert k in items, k
    assert abs(sm["total"] - 401.76) < 0.05


def test_surplus_table(h):
    sp = h.surplus_report()
    assert sp["1F"]["area"] < 0.05 and sp["1F"]["units"] == 0
    assert abs(sp["2F"]["area"] - 44.31) < 0.1 and sp["2F"]["units"] == 1
    assert sp["計"]["units"] == 1 and abs(sp["計"]["rem"] - 19.31) < 0.1


def test_history_saved():
    d = json.load(open(ROOT / "docs/history/layout_v50.json", encoding="utf-8"))
    assert d["version"] == "v5.0" and d["commit"] == "27ca505" and "layout_v50" in d and abs(d["floor_area"] - 444.31) < 0.05
    assert not (ROOT / "src/layout_v50.py").exists()
    d4 = json.load(open(ROOT / "docs/history/layout_v447.json", encoding="utf-8"))
    assert d4["version"] == "v4.47" and d4["commit"] == "392cdeb"
