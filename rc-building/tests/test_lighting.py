"""照明の再構成（v4.17）の受け入れ試験。

    python3 tests/test_lighting.py        （pytest があれば pytest tests/ でもよい）
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from house import House  # noqa: E402

_H = None


def house():
    global _H
    if _H is None:
        _H = House(ROOT)
    return _H


def test_downlight_is_weak():
    sp = house().spec
    assert sp["lighting"]["downlight"]["max_lm"] <= 300
    assert sp["interior_cg"]["downlight_ratio"] <= 0.35


def test_hex_not_adopted():
    hx = house().spec["lighting"]["hex"]
    assert hx["tested"] is True and hx["adopted"] is False


def test_foot_height_spec():
    ft = house().spec["lighting"]["foot"]
    assert ft["height_from_tread"] == 300 and ft["every_steps"] == 2


def test_kitchen_open_spec():
    ko = house().spec["kitchen_open"]
    assert ko["knife_z"] >= 1550 and ko["pot_rack"] is False


def _its():
    import furniture
    return furniture.items(house())


def test_every_room_has_line_and_enough_lux():
    import lighting as L
    h = house()
    its = _its()
    lns = L.lines(h, its)
    skip = h.spec["lighting"]["no_line_rooms"]
    for row in L.illuminance_table(h, its):
        if any(k in row["room"] for k in skip):
            continue
        assert row["n"] >= 1, row["room"]
        assert row["E"] >= 0.9 * row["target"], (row["room"], row["E"], row["target"])
    assert all(l["lm_per_m"] in h.spec["lighting"]["line"]["classes_lm_per_m"] + [1500, 1000] for l in lns)


def test_downlight_positions():
    import lighting as L
    from shapely.geometry import LineString, Point, box as sbox
    h = house()
    its = _its()
    lns = L.lines(h, its)
    dl = L.downlights(h, its, lns)
    cfg = h.spec["lighting"]["downlight"]
    assert len(dl) > 18      # v6.9: 19 台（寝室が広がりライン 2 本で足りる。v6.8 は 21 台）。 v6.1 壁芯 12.70×12.30m で 26 台（v5.1 は 38 台、v5.0 は 40 台超）
    holes = [sbox(*s.hole) for s in h.stairs]
    for d in dl:
        x, y, z = d["p"]
        room = next(r for r in h.rooms if r.floor == d["floor"] and r.name == d["room"] and r.rect[0] <= x <= r.rect[2] and r.rect[1] <= y <= r.rect[3])
        x0, y0, x1, y1 = room.rect
        assert min(x - x0, x1 - x, y - y0, y1 - y) >= cfg["min_from_wall"] - 1e-6
        for l in lns:
            if l["code"] == d["code"] and l["floor"] == d["floor"] and l["kind"] == "line":
                assert LineString([l["p0"][:2], l["p1"][:2]]).distance(Point(x, y)) >= cfg["min_from_line"] - 1e-6
        if d["floor"] == "1F":
            assert not any(hh.contains(Point(x, y)) for hh in holes)


def test_footlights_300():
    import lighting as L
    h = house()
    ft = L.footlights(h)
    assert len(ft) == 9      # v5.1 階段 1 か所（v5.0 は 2 か所で 18）
    for s in h.stairs:
        mine = [f for f in ft if f["stair"] == s.name]
        assert sum(f["flight"] == "下" for f in mine) == 4 and sum(f["flight"] == "上" for f in mine) == 4 and sum(f["flight"] == "踊場" for f in mine) == 1
    for f in ft:
        assert abs(f["p"][2] - L.tread_top(h, f) - 300) <= 1, f
        x, y, z = f["p"]
        # LGS の壁面上（RC 壁の上にない）
        hit = [b for b in h.boxes if b.x0 - 1 <= x <= b.x1 + 1 and b.y0 - 1 <= y <= b.y1 + 1 and b.z0 <= z <= b.z1]
        assert hit and all(b.mat == "lgs" for b in hit), (f, hit)


def test_footline_hs3():
    """v4.38 H-S3 の台輪 H350 の外周の足元灯ライン。v4.44: ホール・階段1 の収納 H-S3 は撤去（通り芯の均等化でホールが 3,200×1,100 に）。家具の足元灯は 0 本。"""
    import furniture as FU
    import lighting as L
    h = house()
    its = FU.items(h)
    fp, _ = L.footlines(h, its)
    assert not [d for d in fp if d.get("mount") == "家具"] and not [i for i in its if i.footline]
    # v4.44: 足元灯 105 本（1F 延長 21,783）。v4.45: 廊下（西）（1F）が増えて 109 本（1F 延長 24,160）
    assert len(fp) == 75 and sum(d["L"] for d in fp if d["floor"] == "1F") == 10670      # v6.9: 75 区間・1F 10,670（廊下（東）が溜まりになり、トイレ前の通路がなくなった。v6.8 は 73・15,123）。 v6.1 W1（廊下・ホール。2F 32,290）。v5.6 は 106 本・22,650      # v5.2 外形 14.10×13.65m（v5.1 は 100 本・18,970）。v5.0 間取りの作り直し（廊下 7 か所・ホール）      # v4.46: 廊下（北西）・廊下（北東）・廊下（西・前）・廊下（東）ほか


def test_channels_schedule():
    import lighting as L
    sp = house().spec
    c = L.channels(sp, 22.5)
    assert c["L"][1] == 0 and c["D"][0] == 2200 and c["F"][1] > 0
    c = L.channels(sp, 10)
    assert c["L"][1] == 100 and c["D"][1] == 0 and c["F"][1] == 0
    assert sp["smart"]["lighting_schedule"][0] == [0, 2200, 10]       # 既存の全体スケジュールは変えない


def test_glb_nodes():
    """内装 GLB（interior=True）に、ライン・足元灯・ガラス扉・台所小物のノードがあり、六角形の器具がない。"""
    import tempfile
    import model3d as M
    h = house()
    with tempfile.TemporaryDirectory() as d:
        sc = M.export_glb(h, Path(d) / "mi.glb", interior=True)
    names = list(sc.geometry.keys())
    n_line = sum(n.startswith("照明器具|") and "|line_face|" in n for n in names)
    n_foot = sum(n.startswith("照明器具|") and "|foot_face|" in n for n in names)
    assert n_line >= 40 and n_foot == 9, (n_line, n_foot)       # v4.43: 53→49（1F の居室A・WIC・FC の廃止、収納の組み替え）。v4.41: 55→53
    assert any(n.startswith("扉|1F|glass_door|GD-1@") for n in names) and any(n.startswith("扉|1F|glass_door|GD-2@") for n in names)
    assert any(n.startswith("台所小物|1F|stainless") for n in names)
    assert not any("hex" in n.lower() or "六角" in n for n in names)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for f in fns:
        f()
        print("ok", f.__name__)
