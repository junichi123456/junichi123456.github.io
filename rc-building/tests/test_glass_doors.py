"""玄関ホールの透明扉 GD-1・GD-2（v4.17）の受け入れ試験。

    python3 tests/test_glass_doors.py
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


def _find(label):
    h = house()
    return [(w, op) for w in h.walls for op in w.openings if op.label == label]


def test_gd_position():
    for label, wall_c, axis_u in (("GD-1", 5400, (2250, 3450)), ("GD-2", 4925, (7000, 8100))):   # v5.0 間取りの作り直し: GD-1 は X2（ホール↔LD、v6.1 は y2,250〜3,450）、GD-2 は Y2（ホール↔廊下（中央）、v6.1 は x7,000〜8,100）
        r = _find(label)
        assert len(r) == 1, label
        w, op = r[0]
        assert abs(w.c - wall_c) < 1 and (op.u0, op.u1) == axis_u, label
        assert op.operation == "sliding" and op.glass is True
        assert op.z1 - op.z0 == 2200                       # RC の開口寸法は変えない
    assert _find("GD-1")[0][0].axis == "y" and _find("GD-2")[0][0].axis == "x"


def test_head_and_gap():
    h = house()
    g = h.spec["glass_doors"]
    for label in ("GD-1", "GD-2"):
        w, op = _find(label)[0]
        assert h.ch["1F"] - op.head >= 500                 # 防煙垂れ壁 500
    assert g["gap_to_wall"] > 25
    assert g["thickness"] == 10.8


def test_gym_door_unchanged():
    """v5.0 間取りの作り直し: ジムの遮音ドア（Ts-45・W1,200）は X3（RC）の u2,250〜3,450、ジム側へ内開き・蝶番は南。拡張部・LGS 二重壁はない。"""
    h = house()
    ssd = [(w, op) for w in h.walls for op in w.openings if op.kind == "door" and "遮音ドア" in op.name and op.floor == "1F"]
    assert [(w.c, w.cat, op.u0, op.u1, op.height) for w, op in ssd] == [(8200.0, "wall", 2700, 3900, 2300)]      # v6.1: X3 は x8,200、u2,700〜3,900
    assert ssd[0][1].hinge == 0 and ssd[0][1].swing == 1
