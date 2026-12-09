#!/usr/bin/env python3
"""標準仮定敷地 S0（所在不定・平坦・整形の長方形）の敷地データ data/site_generic.json を spec.yaml の site.generic から生成する（v5.6）。

スキーマは旧 data/site_gsi.json（docs/history/site_gsi_v55.json）と同じ。House のコードを変えずに差し替えられる。
決定的（同じ spec なら同じ出力）。

    python3 tools/make_site_generic.py

建物座標 (x, y) mm → 世界座標 m:  pivot + R(alpha)·((x − FW/2)/1000, (y − FD/2)/1000)
  alpha = −radians(site.generic.north_deviation_deg)、FW, FD = building.frame_mm、pivot = building_origin_m + (FW/2000, FD/2000)。
これで House.m2mm が建物座標を正確に返し、facade_az（真北からの振れ）は仮定値 12.28° のまま。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def build(spec: dict) -> dict:
    g = spec["site"]["generic"]
    b = spec["building"]
    FW, FD = b["frame_mm"]
    ox, oy = spec["site"]["building_origin_m"]
    pivot = (ox + FW / 2000.0, oy + FD / 2000.0)
    alpha = -math.radians(g["north_deviation_deg"])
    ca, sa = math.cos(alpha), math.sin(alpha)

    def w(x, y):
        dx, dy = (x - FW / 2.0) / 1000.0, (y - FD / 2.0) / 1000.0
        return [round(dx * ca - dy * sa + pivot[0], 9), round(dx * sa + dy * ca + pivot[1], 9)]

    # 建物の外装面（House.outer_dims と同じ）
    e = b["wall_rc"] / 2 + b["insulation"] + b["cladding"]
    W, D = sum(b["grid_x"]), sum(b["grid_y"])
    bd = g["bands"]
    x0, x1 = -e - bd["W"], W + e + bd["E"]
    y0, y1 = -e - bd["S"], D + e + bd["N"]
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]            # 南西→南東→北東→北西（辺 0＝南西→南東が門の辺）
    pts = [w(*p) for p in corners]
    cls = list(g["edge_classes"])
    out = dict(
        meta=dict(source="標準仮定敷地 S0（所在不定・平坦・tools/make_site_generic.py で生成）", origin_latlon=None,
                  units="m (local ENU, x=東, y=北)", elev_datum="設計GL=0（TP 不明）"),
        site=dict(pts=pts, kind=["assumed"] * 4, cls=cls, adj=[""] * 4),
        site_gross=dict(pts=pts, kind=["assumed"] * 4, cls=cls, adj=[""] * 4),
        donation=dict(pts=[], area=0, note="v5.6 なし（v5.5 は docs/history/site_v55.json）"),
        road_edges=[], water=[], contours=[],
    )
    blds = []
    for nb in g["neighbors"]:
        a0, b0, a1, b1 = nb["rect"]
        ring = [(a0, b0), (a1, b0), (a1, b1), (a0, b1), (a0, b0)]
        blds.append(dict(ft=3101, name=nb["name"], pts=[w(*p) for p in ring]))
    out["buildings"] = blds
    d = g["dem"]
    out["dem"] = dict(x0=d["x0"], y0=d["y0"], step=d["step"], nx=d["nx"], ny=d["ny"],
                      z=[[d["z"]] * d["nx"] for _ in range(d["ny"])], gl_tp=d["gl_tp"])
    return out


def main(argv=None):
    spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    out = build(spec)
    path = ROOT / spec["site"]["data"]
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}: {len(out['buildings'])} 仮想隣家, 境界 {out['site']['pts']}")


if __name__ == "__main__":
    sys.exit(main())
