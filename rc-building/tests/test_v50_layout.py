"""v5.0 間取りの全面作り直しの試験（仕様 §11.1 の検算の pytest 化。v4.4x の施主マークアップ専用試験 5 本の置換）。

    cd rc-building && python3 -m pytest tests/test_v50_layout.py -q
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
    assert h.gx == [0, 5500, 10300, 15700] and h.gy == [0, 5100, 9150, 14150] and h.t == 200
    assert h.spec["building"]["frame_mm"] == [18250, 18250]
    assert abs(sum(h.floor_area(f) for f in h.floors) - 444.31) < 0.05


def test_room_areas(h, rm):
    rng = {("1F", "リビング・ダイニング"): (24.30, 27.54), ("1F", "浴室"): (10.0, 10.8), ("1F", "トイレ（手洗い付）"): (3.5, 3.8),
           ("1F", "主寝室"): (8.91, 9.72), ("1F", "居室1"): (8.91, 9.72), ("1F", "ジム"): (40.0, 42.0),
           ("2F", "シアター"): (32.5, 33.5), ("2F", "図書室"): (8.10, 10.53), ("2F", "トイレ（手洗い付）"): (3.5, 3.8), ("2F", "機械室"): (10.0, 11.0)}
    for n in "ABCD":
        rng[("2F", "居室" + n)] = (8.91, 10.53)
    for k, (lo, hi) in rng.items():
        assert lo <= A(rm, *k) <= hi, (k, A(rm, *k))
    assert 43.74 <= A(rm, "1F", "リビング・ダイニング") + A(rm, "1F", "キッチン") <= 46.98
    assert 4.1 <= h.battery_room.area <= 4.5


def test_genkan_ratio(h, rm):
    tot1 = sum(r.area for r in h.rooms if r.floor == "1F") + h.battery_room.area
    gen = sum(A(rm, "1F", n) for n in ("玄関土間", "式台", "玄関ホール", "玄関収納"))
    assert 0.08 <= gen / tot1 <= 0.10


def test_program(h, rm):
    assert not [k for k in rm if k[0] == "2F" and any(s in k[1] for s in ("浴室", "シャワー", "脱衣", "書庫"))]
    assert sum(1 for k in rm if "トイレ" in k[1] and k[0] == "1F") == 1 and sum(1 for k in rm if "トイレ" in k[1] and k[0] == "2F") == 1
    beds = [k for k in rm if k[1] in ("主寝室", "居室1", "居室A", "居室B", "居室C", "居室D")]
    assert len(beds) == 6
    assert ("2F", "機械室") in rm and ("1F", "機械室") not in rm and h.spec["mech_rooms"]["floor"] == "2F"
    assert rm[("1F", "ジム")][0].rect[0] >= h.gx[2]


def test_corridors_and_stairs(h, rm):
    for (f, n), rs in rm.items():
        if n.startswith("廊下"):
            for r in rs:
                x0, y0, x1, y1 = r.rect
                assert min(x1 - x0, y1 - y0) == 1100, (f, n)
    assert len(h.stairs) == 2 and all(s.width >= 1100 for s in h.stairs)


def test_gym_clearance_and_theater(h, rm):
    cr = h.clearance_report()
    assert cr["min"][1] >= 800 and cr["rack_front"] >= 1000 and not any(cr["mech_swing_hits"].values()) and cr["mech_aisle"] >= 900
    assert not cr["lane_hits"] and not cr["battery_swing_hits"]
    assert sb(*rm[("2F", "シアター")][0].rect).intersection(sb(*rm[("1F", "ジム")][0].rect)).area / 1e6 > 30


def test_sound_adjacency(h, rm):
    beds = [("1F", "主寝室"), ("1F", "居室1"), ("2F", "居室A"), ("2F", "居室B"), ("2F", "居室C"), ("2F", "居室D")]
    for i, ki in enumerate(beds):
        for kj in beds[i + 1:]:
            if ki[0] == kj[0]:
                assert sb(*rm[ki][0].rect).distance(sb(*rm[kj][0].rect)) > 150, (ki, kj)
    for k in beds + [("2F", "図書室")]:
        for s in [("1F", "ジム"), ("2F", "シアター"), ("2F", "機械室"), ("1F", "ランドリー"), ("1F", "浴室")]:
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
    assert len(rows) >= 150
    bad = [x["item"] for x in rows if x["result"] == "不適合"]
    assert not bad, bad


def test_surplus_table(h):
    sp = h.surplus_report()
    assert abs(sp["1F"]["area"] - 4.25) < 0.05 and sp["1F"]["units"] == 0
    assert abs(sp["2F"]["area"] - 47.16) < 0.1 and sp["2F"]["units"] == 1
    assert sp["計"]["units"] == 2 and abs(sp["計"]["rem"] - 1.41) < 0.1


def test_history_saved():
    d = json.load(open(ROOT / "docs/history/layout_v447.json", encoding="utf-8"))
    assert d["version"] == "v4.47" and d["commit"] == "392cdeb"
