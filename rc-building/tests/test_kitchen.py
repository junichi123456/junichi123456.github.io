"""キッチン（v4.18）の受け入れ試験。

    python3 tests/test_kitchen.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from house import House  # noqa: E402
import furniture as FU  # noqa: E402
import kitchen_open as KO  # noqa: E402

_H = None


def house():
    global _H
    if _H is None:
        _H = House(ROOT)
    return _H


def test_shelf_tops_within_1550():
    h = house()
    assert max(v for *_, v in KO.support_tops(h)) <= h.spec["kitchen_open"]["shelf_max_z"]
    # 実際に作った形状でも、水平面が 1,550 以下（v4.44: KS-W は撤去）
    its = {i.id: i for i in FU.items(h)}
    for iid in ("KB-S", "KB-N"):
        mb = FU.build_item(h, its[iid])
        zmax = max(V[:, 2].max() for lst in mb.parts.values() for V, F in lst) - h.fl["1F"]
        assert zmax <= 1550 + 70, (iid, zmax)    # 落下防止バーは棚の縁（天端+60）
    assert its["KB-N"].z0 + its["KB-N"].h - h.fl["1F"] <= 1550


def test_aisles_at_least_1100():   # v5.0 キッチンの動線 1.1m（アイランド）
    h = house()
    ai = KO.aisles(h)
    assert len(ai) == 7 and min(v for _, v in ai) >= h.spec["kitchen_open"]["aisle_min"] == 1100, ai


def test_passages_1200():
    assert "テーブル南" in house().spec["passage_check"]["portals"]       # v5.0 LD の通行帯 1,200
    h = house()
    r = KO.passages(h)
    assert r["ok"], r


def test_island_kitchen():   # v5.0 アイランド（L 字・東カウンターは撤去）
    h = house()
    its = {i.id: i for i in FU.items(h)}
    assert "KB-C2" not in its
    assert its["KB-C"].rect == (1000, 8100, 3300, 8700) and its["KB-F"].rect == (100, 8100, 1000, 8700)      # v5.2（KB-C は Y3 の引戸 WD-2 u3,300 の前を避けて x3,300 まで）
    assert its["K-I1"].rect == (1200, 6000, 3600, 7000)   # v5.2 アイランド W2,400×D1,000。北 1,100・南 1,100・西 1,100・東 1,100


def test_pantry_removed():
    h = house()
    assert not any(r.name == "パントリー" for r in h.rooms)
    ids = {i.id for i in FU.items(h)}
    assert "P-O1" not in ids and "KB-K" not in ids and "KS-W" not in ids      # v4.44: 西の目隠し収納 KS-W は撤去
    kit = next(r for r in h.rooms if r.name == "キッチン")
    assert kit.rect == (100, 4900, 4700, 8750)      # v5.2: キッチン 17.71m²（v5.1 は (100,5100,5200,8950)・LDK＋キッチン 44.12m²）


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
