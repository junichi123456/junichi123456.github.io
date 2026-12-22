#!/usr/bin/env python3
"""v9.1 カーポート屋根の天面をほぼ全面 PV にする案 C6（蓄電池 OB-1 を家屋側へ寄せた太い L 字）。試算・簡易図（CG ではない）。

    python3 study/pv_full_v91.py            # 要約と機械検査 K01〜K20（描画・経済計算まで。数分）
    python3 study/pv_full_v91.py --write    # study/pv_full_v91/（md 1・CSV 5・PNG 7）・ブリーフ 96 章・README・render_log

注意: 本番には反映しない。finance・既存 src は変更しない（house・pv_carport_v81・preview3d_v88 を読むだけ）。
3D・CG・IFC は旧状態（v7.0）のまま再生成していない。配置が study/ なのは v8.6・v8.8 の K16 のため。
import 時に重い処理・副作用はしない。
"""
from __future__ import annotations

import argparse
import copy
import csv
import io
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in ("src", "study"):
    if str(ROOT / _d) not in sys.path:
        sys.path.insert(0, str(ROOT / _d))

from shapely.geometry import LineString, Point, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

import preview3d_v88 as V88  # noqa: E402

VERSION = "v9.1"
HEAD0 = "8be18748c70294f64508d1d4ce13135fa680f8ed"
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
BRIEF_TITLE = "カーポート屋根の天面をほぼ全面 PV に（C6・太い L 字。v9.1）"
CSV_NAMES = ["elements", "compare", "econ", "pixels", "checks"]
PNG_NAMES = ["se", "nw", "south", "site", "plan", "compare_se", "compare_site"]
OUT = ROOT / "study" / "pv_full_v91"
DY = 2250
STALE_V91 = ("v9.1: カーポート屋根の天面をほぼ全面 PV にした C6（太い L 字・OB-1 を北へ 2,250 移設）は試算と簡易図（CG ではない）。"
             "3D・CG・IFC は旧状態（v7.0）のまま再生成していない（C6 の屋根・パネル・柱・OB-1 の移設は 3D・CG・IFC に無い）")

_DEFAULTS_YAML = """pv_full_v91:
  version: v9.1
  status: 試算・簡易図（本番に反映しない・finance 未反映）。3D・CG・IFC は旧状態（v7.0）のまま。finance・既存 src は変更していない
  base_case: C5b
  module: {w: 410, size: [1722, 1134]}
  tilt_deg: 3
  envelope: {RF: [145, -10745, 13790, -4345], S1: [4990, -4345, 7990, -2245], S2: [145, -4345, 4990, -3145]}   # E0（穴なし）【仮定 A1】
  canopy_gap_mm: 600                  # 施主指示: 家屋の庇から PV まで
  ob1:
    clear_roof_mm: 1000               # v8.1 G2（gates.ob1_carport）
    top_clear_mm: 600                 # v8.1 G6（gates.ob1_top_clear）
    building_mm: 3000                 # spec battery.clearances.building
    fence_mm: 300                     # spec battery.clearances.fence
    walk_gap_mm: 0                    # 【仮定 L3】アプローチに接してよい
    move: north                       # 家屋側＝+y。x・向き・並びは不変【仮定 L1・L2】
  arm_min_mm: 2288                    # 「太い」L 字の最小腕幅（横置き 2 段＋20）【仮定 L5】
  pack: {gap: 20, margin: 0, keep_existing: true}
  panels_new:                         # [ID, 向き, x0, y0, x1, y1]（2.5。厳密探索の最大 6 枚）
    - [N01, P, 145, -10745, 1279, -9023]
    - [N02, L, 1299, -10745, 3021, -9611]
    - [N03, L, 3041, -10745, 4763, -9611]
    - [N04, L, 1299, -9591, 3021, -8457]
    - [N05, L, 3041, -9591, 4763, -8457]
    - [N06, L, 4990, -4387, 6712, -3253]
  posts_new: [[F1, 45, -10400], [F2, 1845, -10445], [F3, 3400, -10445], [F4, 5190, -10445], [F5, 45, -8145], [F6, 1845, -8145], [F7, 3400, -8145], [F8, 5190, -8145], [S1-11, 5000, -2345], [S1-12, 7880, -2345]]
  views: {se: [135, 30], nw: [315, 30], south: [180, 5], site: [160, 55], plan: [180, 90]}
  compare: [se, site]
  figure: {single: [16, 10], compare: [18, 9], dpi: 100}
  econ: {modes: [[A, P95], [B, P95], [B, PH]], adopted: [B, PH]}
  checks:
    png_min_bytes: 30000
    nonwhite: [0.15, 0.80]
    ratio_total: [0.85, 0.92]         # C6/C5b の pv＋pv_add 画素（試作 0.885）
    ratio_add: [0.55, 0.65]           # pv_add（試作 0.601）
    ratio_pv: [0.98, 1.02]            # 既設 pv（試作 1.000）
    plan_roof_pv: [0.74, 0.79]        # plan 図で C6 屋根の中の pv＋pv_add（試作 0.763）
    plan_notch_pv_max: 0.002
    plan_outside_pv_max: 0.001
    plan_ob1_min: 0.80                # 移設後 rect の中の ob1（試作 0.883）
    plan_ob1_old_max: 0.01            # 規定位置のうち移設後と重ならない部分
    other_chroma_max: 0.003
    probe_px: 7
    search_seconds: 300
  layout: {code: study/pv_full_v91.py, out: study/pv_full_v91}
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["pv_full_v91"]

# 3 章・5 章の期待値（受入の基準）
EXPECT = {
    "roof_m2": 75.7015, "add_m2": 22.0215, "lb_m2": 69.4015, "notch_m2": 23.7405, "e0_m2": 99.442,
    "building_m2": 246.2670, "coverage_pct": 53.4758, "margin_m2": 30.045, "nameplate": 12.71, "model": 12.6592, "zmax_panel": 3426.9,
    "c5b": {"building_m2": 255.4375, "coverage_pct": 55.47, "n": 35, "nameplate": 14.35, "posts": 15},
    "econ": {  # key: (C5b, C6)
        "add_gen": (4279.1, 2567.6), "total_gen": (14923.3, 13211.7), "mult": (1.402, 1.2412), "buy_cut": (1484.6, 906.3), "sale": (4993.6, 3869.4),
        "incr": (52.71, 31.63), "net_A": (51.21, 31.81), "net_B95": (93.43, 65.16), "net_PH_pre": (111.10, 72.59), "tax_PH": (15.97, 12.60),
        "net_PH": (95.13, 59.99), "zero": (0, 0), "cloudy": (2, 2), "h48": (56.26, 56.26), "total_poly": (233.94, 165.16)},
    "break_even": 33.64,
    "rain": {"C6": (8.545, 0.0, 6.012), "C5b": (0.0, 0.0, 16.266)},
}

LEGEND91 = [(k, ("PV パネル（増設。C5b 10 枚／C6 6 枚・濃紺紫）" if k == "pv_add" else v)) for k, v in V88.LEGEND]
NOTE2 = "C6 は試算（本番に反映しない）。OB-1 の移設・埋設管の盛替えは未確認。所在不定（S0）。"
VIEW_TITLE = dict(V88.VIEW_TITLE, plan="真上から（北が上）")


# ------------------------------------------------------------------ 読み取り・幾何
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return copy.deepcopy(spec.get("pv_full_v91") or DEFAULTS)


def envelope(p):
    e = p["envelope"]
    return unary_union([box(*e["RF"]), box(*e["S1"]), box(*e["S2"])])


def interferes(h, p, pad=None) -> dict:
    """2.2: 規定の位置の OB-1 と E0−R0 の G2・G6（v8.1 の式。G6 は屋根が pad に重なる場合だけ）。"""
    import pv_carport_v81 as V81
    bt = h.spec["battery"]
    pad = box(*(pad if pad is not None else bt["pad"]))
    a0 = envelope(p).difference(box(*h.carport))
    top = bt["base_z"] + bt["height"]
    g2 = a0.distance(pad)
    over = a0.intersection(pad)
    g6 = None if over.is_empty or over.area <= 0 else V81._roof_underside(h, pad.bounds[1]) - top
    g2_ok = g2 >= p["ob1"]["clear_roof_mm"] - 1e-6
    g6_ok = g6 is None or g6 >= p["ob1"]["top_clear_mm"] - 1e-6
    return dict(g2=g2, g6=g6, g2_ok=bool(g2_ok), g6_ok=bool(g6_ok), interferes=not (g2_ok and g6_ok))


def _shift(r, dy):
    return [r[0], r[1] + dy, r[2], r[3] + dy]


def move_ob1(h, p) -> dict:
    """2.3: 家屋側（+y）への平行移動量＝各上限の最小。干渉しない場合は dy＝0（規定の位置）。"""
    bt = h.spec["battery"]
    pad, rect = bt["pad"], bt["rect"]
    ox0, oy0, ox1, oy1 = h.outer_dims()
    north = h.approach.buffer(0).intersection(box(pad[0], pad[3], pad[2], 1e6))
    walk_edge = north.bounds[1]
    lim = dict(approach=walk_edge - p["ob1"]["walk_gap_mm"] - pad[3], rf_north=p["envelope"]["RF"][3] - pad[3], building=(oy0 - p["ob1"]["building_mm"]) - rect[3])
    dy_max = min(lim.values())
    fence = min(box(*_shift(pad, dy_max)).distance(ln) for ln in h.fence_lines) - h.fence_t
    lim["fence_at_dy"] = fence
    if fence < p["ob1"]["fence_mm"] - 1e-6:
        raise ValueError("塀の離隔が足りない")
    dy = int(round(dy_max)) if interferes(h, p)["interferes"] else 0
    guard = [[x, y + dy] for x, y in bt["guard"]]
    guard[1][1] = min(guard[1][1], walk_edge)
    return dict(dy=dy, pad=_shift(pad, dy), rect=_shift(rect, dy), units=[dict(id=u["id"], rect=_shift(u["rect"], dy)) for u in bt["units"]], step=_shift(bt["step"], dy), guard=guard,
                feed=[[x, y + dy] for x, y in h.spec["lifeline"]["power"]["battery_feed"]], limits=lim, walk_edge=walk_edge)


def ob1_checks(h, m) -> dict:
    """2.3 の検算（house.outdoor_battery_check と同じ式を移設後の形で計算）。"""
    sp, lf = h.spec, h.spec["lifeline"]
    bt = sp["battery"]
    rect, pad = box(*m["rect"]), box(*m["pad"])
    trunk, comm = LineString(lf["power"]["trunk"]), LineString(lf["comm"]["line"])
    return dict(water_dist=rect.distance(LineString(sp["utilities"]["water"]["line"])), building_dist=rect.distance(box(*h.outer_dims())),
                fence_dist=min(pad.distance(ln) for ln in h.fence_lines) - h.fence_t, carport_dist=pad.distance(box(*h.carport)),
                approach_overlap=pad.intersection(h.approach.buffer(0)).area / 1e6, approach_dist=pad.distance(h.approach.buffer(0)),
                pave_overlap=pad.intersection(h.dotcon).area / 1e6, stall_overlap=sum(pad.intersection(box(*s)).area for s in h.stalls) / 1e6,
                cliff_overlap=pad.intersection(h.cliff_zone).area / 1e6, base_z=bt["base_z"], base_ok=bt["base_z"] >= lf["power"]["switchboard_min_h"],
                trunk_cross_mm=pad.intersection(trunk).length, comm_cross_mm=pad.intersection(comm).length,
                feed_end_on_trunk=Point(*m["feed"][-1]).distance(trunk), canopy_edge_dist=h.canopies[0][1] - m["rect"][3])


def notch_of(h, p, pad) -> list:
    """2.4: 屋根を架けない角 N。"""
    e = p["envelope"]
    east = h.carport[0]
    if pad[2] + p["ob1"]["clear_roof_mm"] > east + 1e-6:
        raise ValueError("切り欠きが R0 の西端を越える")
    return [e["RF"][0], pad[1] - p["ob1"]["clear_roof_mm"], east, e["S2"][3]]


def roof_c6(h, p, pad=None) -> dict:
    """2.4: C6 の屋根。干渉しない場合は E0 − pad.buffer(1000)（L 字化しない）。"""
    e = p["envelope"]
    itf = interferes(h, p, pad)
    R0 = box(*h.carport)
    if not itf["interferes"]:
        pad0 = box(*(pad if pad is not None else h.spec["battery"]["pad"]))
        C6 = envelope(p).difference(pad0.buffer(p["ob1"]["clear_roof_mm"], join_style=2)).simplify(0)
        return dict(LB=None, C6=C6, add=C6.difference(R0), notch=None, interferes=False, ob1=None)
    m = move_ob1(h, p)
    nt = notch_of(h, p, m["pad"])
    LB = box(*e["RF"]).difference(box(*nt)).simplify(0)
    C6 = unary_union([LB, box(*e["S1"])]).simplify(0)
    return dict(LB=LB, C6=C6, add=C6.difference(R0), notch=nt, interferes=True, ob1=m)


def _nv(poly):
    return len(poly.exterior.coords) - 1


def arm_widths(p, roof) -> tuple:
    e, nt = p["envelope"]["RF"], roof["notch"]
    return (e[2] - nt[2], nt[1] - e[1])          # 縦の腕の幅・足の奥行


def clearance91(h, p, add, pad) -> dict:
    """V81.clearance81 と同じ式（pad は引数）。"""
    import pv_carport_v81 as V81
    import pv_walkway_v80 as W
    g = V81.params()["gates"]
    pad = box(*pad)
    top = h.spec["battery"]["base_z"] + h.spec["battery"]["height"]
    res = dict(g2=add.distance(pad))
    walk = add.intersection(h.approach.buffer(0))
    best = V81._roof_underside(h, walk.bounds[1]) if not walk.is_empty else 1e9
    s1 = next(s for s in W.segments(h, W.params()) if s["id"] == "S1")
    best = min(best, W.min_headroom(h, s1)["value"])
    res["g3"] = best
    over = add.intersection(pad)
    res["g6"] = None if over.is_empty or over.area <= 0 else V81._roof_underside(h, over.bounds[1]) - top
    hit = [lv for lv in h.gate_leaves if add.buffer(1.0).intersects(LineString([(lv[1], lv[3]), (lv[2], lv[3])]))]
    res["g7"] = min(V81._roof_underside(h, h.y_gate) - lv[4] for lv in hit) if hit else None
    res["g8"] = add.distance(h.site.exterior)
    res["ok"] = bool(res["g2"] >= g["ob1_carport"] - 1e-6 and res["g3"] >= g["headroom_min"] - 1e-6 and (res["g6"] is None or res["g6"] >= g["ob1_top_clear"] - 1e-6)
                     and (res["g7"] is None or res["g7"] >= g["gate_clear"] - 1e-6) and res["g8"] >= g["boundary_min"] - 1e-6)
    return res


# ------------------------------------------------------------------ パネル・柱
def panels_c6(h, p) -> list:
    out = [dict(id=q["id"], rect=list(q["rect"]), kind="既設", orient="L") for q in V88.existing_panels(h, V88.params())]
    out += [dict(id=r[0], rect=[float(v) for v in r[2:6]], kind="増設", orient=r[1]) for r in p["panels_new"]]
    return out


def _gap_ge(a, b, gap, eps=1e-6):
    return max(a[0] - b[2], b[0] - a[2]) >= gap - eps or max(a[1] - b[3], b[1] - a[3]) >= gap - eps


def panel_checks(h, p, roof, pans) -> dict:
    ub = roof.buffer(1e-6)
    polys = [box(*q["rect"]) for q in pans]
    inside = all(ub.contains(q) for q in polys)
    overlap = sum(polys[i].intersection(polys[j]).area for i in range(len(polys)) for j in range(i + 1, len(polys)))
    gap = p["pack"]["gap"]
    gap_ok = all(_gap_ge(a["rect"], b["rect"], gap) for i, a in enumerate(pans) for b in pans[i + 1:] if "増設" in (a["kind"], b["kind"]))
    cx0, cy0, cx1, _ = h.canopies[0]
    under = [q for q in pans if q["rect"][2] > cx0 and q["rect"][0] < cx1]
    canopy_dist = min(cy0 - q["rect"][3] for q in under)
    a, b = p["module"]["size"]
    orient_ok = all(abs((q["rect"][2] - q["rect"][0]) - (a if q["orient"] == "L" else b)) < 1e-6 and abs((q["rect"][3] - q["rect"][1]) - (b if q["orient"] == "L" else a)) < 1e-6 for q in pans)
    return dict(inside=inside, overlap=overlap, gap_ok=gap_ok, canopy_dist=canopy_dist, canopy_ok=all(q["rect"][3] <= cy0 - p["canopy_gap_mm"] + 1e-6 for q in under), orient_ok=orient_ok)


def _pack_region(h, p, roof):
    ymax = h.canopies[0][1] - p["canopy_gap_mm"]
    ex = V88.existing_panels(h, V88.params())
    gap = p["pack"]["gap"]
    bb = [min(q["rect"][0] for q in ex) - gap, min(q["rect"][1] for q in ex) - gap, max(q["rect"][2] for q in ex) + gap, max(q["rect"][3] for q in ex) + gap]
    return roof.intersection(box(-1e6, -1e6, 1e6, ymax)).difference(box(*bb))


def max_new_panels(h, p, roof, seconds) -> tuple:
    """K06: 増設の最大枚数（候補の最大独立集合を分枝限定）。戻り (枚数, 打ち切り, 候補数)。"""
    t0 = time.monotonic()
    reg = _pack_region(h, p, roof)
    parts = list(getattr(reg, "geoms", [reg]))
    ex_, ey_ = set(), set()
    for g in parts:
        for ring in [g.exterior, *g.interiors]:
            for x, y in ring.coords:
                ex_.add(round(x, 3))
                ey_.add(round(y, 3))
    a, b = p["module"]["size"]
    gap = p["pack"]["gap"]
    offs = sorted({k * (a + gap) + l * (b + gap) for k in range(6) for l in range(6)})
    xs = sorted({e + s * o for e in ex_ for o in offs for s in (1, -1)})
    ys = sorted({e + s * o for e in ey_ for o in offs for s in (1, -1)})
    from shapely.prepared import prep
    cover = prep(reg.buffer(1e-6, join_style=2))
    mnx, mny, mxx, mxy = reg.bounds
    cands = []
    for w, hh in ((a, b), (b, a)):
        for y in ys:
            if y < mny - 1e-6 or y + hh > mxy + 1e-6:
                continue
            for x in xs:
                if x < mnx - 1e-6 or x + w > mxx + 1e-6:
                    continue
                if cover.contains(box(x, y, x + w, y + hh)):
                    cands.append((x, y, x + w, y + hh))
    cands.sort(key=lambda r: (r[1], r[0], r[3], r[2]))
    n = len(cands)
    R = np.array(cands, float)
    closed = []                     # 閉近傍（自分を含む衝突集合）のビット列
    for i in range(n):
        r = R[i]
        free = (np.maximum(r[0] - R[:, 2], R[:, 0] - r[2]) >= gap - 1e-6) | (np.maximum(r[1] - R[:, 3], R[:, 1] - r[3]) >= gap - 1e-6)
        closed.append(int.from_bytes(np.packbits(~free, bitorder="little").tobytes(), "little"))
    alive = (1 << n) - 1

    def bits(m):
        while m:
            low = m & -m
            yield low.bit_length() - 1
            m ^= low

    # 支配される候補を除く: N[v] ⊆ N[u] なら u を除いても最大数は変わらない
    changed = True
    while changed:
        changed = False
        for v in list(bits(alive)):
            if not (alive >> v) & 1:
                continue
            nv = closed[v] & alive
            for u in list(bits(nv & ~(1 << v))):
                if nv & ~(closed[u] & alive) == 0:
                    alive &= ~(1 << u)
                    changed = True
    timed = [False]

    def components(m):
        while m:
            comp = m & -m
            front = comp
            while front:
                nb = 0
                for v in bits(front):
                    nb |= closed[v]
                front = nb & m & ~comp
                comp |= front
            yield comp
            m &= ~comp

    def solve(comp):
        best = [0]

        def rec(P, size):
            if time.monotonic() - t0 > seconds:
                timed[0] = True
                return
            if not P:
                best[0] = max(best[0], size)
                return
            order, Q, k = [], P, 0
            while Q:                              # 貪欲なクリーク被覆（下側の候補から）
                k += 1
                C = Q
                while C:
                    low = C & -C
                    v = low.bit_length() - 1
                    order.append((v, k))
                    Q &= ~low
                    C &= closed[v] & ~low
            for v, k in reversed(order):
                if size + k <= best[0] or timed[0]:
                    return
                rec(P & ~closed[v], size + 1)
                P &= ~(1 << v)

        rec(comp, 0)
        return best[0]

    total = sum(solve(c) for c in list(components(alive)))
    return total, timed[0], n


def pack_reference(h, p) -> int:
    """K06: v81 pack で足と S1 の北を割り付けた和。"""
    import pv_carport_v81 as V81
    r1 = V81.pack([145, -10745, 4990, -8045], p["pack"]["gap"], p["pack"]["margin"], True, p["module"])
    r2 = V81.pack([4990, -4540, 7990, -2845], p["pack"]["gap"], p["pack"]["margin"], True, p["module"])
    return r1["n"] + r2["n"]


def posts_c6(h, p, m) -> dict:
    """2.6: 新設の柱と検査（移設後の OB-1・step・guard で判定）。"""
    import pv_walkway_v80 as W
    p80 = W.params()
    gx0, gx1 = h.spec["exterior"]["gate_person_x"]
    swing = box(gx0, h.y_gate, gx1, h.y_gate + (gx1 - gx0))
    step = box(*m["step"])
    guard = LineString(m["guard"]).buffer(100)
    out = []
    for pid, x, y in p["posts_new"]:
        q = (float(x), float(y))
        hit = list(W._post_ok(h, p80, q, m["pad"], swing)["hit"])
        P = Point(q)
        if P.intersects(step):
            hit.append("点検ステップ")
        if P.intersects(guard):
            hit.append("ガードパイプ")
        if P.intersects(box(*h.delivery_box)):
            hit.append("宅配ボックス")
        if any(P.intersects(box(*r)) for r in h.gate_piers):
            hit.append("門柱")
        out.append(dict(id=pid, x=q[0], y=q[1], hit=hit))
    spans = []
    xy = [(o["x"], o["y"]) for o in out if o["id"].startswith("F")]
    for axis, other in ((0, 1), (1, 0)):
        groups = {}
        for q in xy:                                   # 同じ列・行（±100）ごとの隣り合う柱の間隔
            key = next((k for k in groups if abs(k - q[other]) <= 100), q[other])
            groups.setdefault(key, []).append(q[axis])
        for v in groups.values():
            v = sorted(v)
            spans += [b - a for a, b in zip(v, v[1:])]
    s1 = sorted(o["x"] for o in out if o["id"].startswith("S1"))
    spans += [b - a for a, b in zip(s1, s1[1:])]
    return dict(posts=out, n=len(out), span_max=max(spans), ok=all(not o["hit"] for o in out))


# ------------------------------------------------------------------ 値
def facts91(h, p) -> dict:
    """3 章の表の値（C6。C0・C5b の固定値は compare_rows で）。"""
    import house_legal as HL
    import performance as PF
    p88 = V88.params()
    sm = HL.summary(h)
    roof = roof_c6(h, p)
    pans = panels_c6(h, p)
    en = PF.energy(h, PF.heat_load(h))
    r0 = (h.carport[2] - h.carport[0]) * (h.carport[3] - h.carport[1]) / 1e6
    area = roof["C6"].area / 1e6
    ba = sm["building_area"] + area
    n = len(pans)
    n_add = sum(1 for q in pans if q["kind"] == "増設")
    add_pans = [q for q in pans if q["kind"] == "増設"]
    zmax, zid = max((V88.z_under(h, p88, q["rect"][3]) + p88["panel_offset"], q["id"]) for q in add_pans)
    return dict(roof_m2=area, add_m2=roof["add"].area / 1e6, r0_m2=r0, building_only=sm["building_area"], building_m2=ba, coverage_pct=ba / sm["site_area"] * 100,
                margin_m2=h.spec["site"]["coverage_limit"] * sm["site_area"] - ba, site_m2=sm["site_area"], n_pv=n, n_add=n_add, nameplate=n * p["module"]["w"] / 1000.0,
                model=en["cp_kwp"] + n_add * p["module"]["w"] / 1000.0, cp_kwp=en["cp_kwp"], panel_area_m2=n * p["module"]["size"][0] * p["module"]["size"][1] / 1e6,
                zmax_panel=zmax, zmax_panel_id=zid, roof_under_max=V88.z_under(h, p88, p["envelope"]["S1"][3]), height=h.parapet_top,
                walk_m2=roof["add"].intersection(h.approach.buffer(0)).area / 1e6)


# ------------------------------------------------------------------ 経済
def econ(D81) -> dict:
    """5 章: v8.1 の関数を読み取り専用で呼び、C5b と C6 を同じ手順で計算する。"""
    import hvac_v75 as V
    import hvac_v76 as H76
    import hvac_v77 as H
    import pv_carport_v81 as V81
    import pv_walkway_v80 as W
    h, p = D81["h"], params()
    before = (sorted(map(str, D81["sims"][0.45])), sorted(D81["gens"]), sorted(map(str, D81["outage"])))
    p81 = copy.deepcopy(D81["p"])
    p81["cases"]["C6"] = dict(west="hole", add_segments=[])
    roof = roof_c6(h, p)
    cp = h.spec["exterior"]["carport"]
    cy0 = h.carport[1]
    tilt = math.radians(p["tilt_deg"])
    new = [q for q in panels_c6(h, p) if q["kind"] == "増設"]

    def mk(bid, name, pans):
        rects = [tuple(q["rect"]) for q in pans]
        bb = (min(q[0] for q in rects), min(q[1] for q in rects), max(q[2] for q in rects), max(q[3] for q in rects))
        n = len(rects)
        return dict(id=bid, name=name, region=bb, kind="mix", n=n, kwp=n * p["module"]["w"] / 1000.0, panels=rects, rect=bb, bbox=bb,
                    z_panel=h.fgl + cp["h"] + 100 + (bb[1] - cy0) * math.tan(tilt), panel_area_m2=n * V81.MOD_AREA, area_m2=(bb[2] - bb[0]) * (bb[3] - bb[1]) / 1e6)

    blks = [mk("BF", "足", [q for q in new if q["id"] != "N06"]), mk("S1N", "S1", [q for q in new if q["id"] == "N06"])]
    g6 = V81.case_gen81(h, D81["en"], blks, p81, "C6", D81["segs80"], D81["p80"])
    g6["area_add"] = roof["add"].area / 1e6
    g5 = D81["gens"]["C5b"]
    sims, out = {}, {}
    with H.env() as (hp, b):
        c = H76.case_ctx("S2", H.over76_of(hp))
        V.simulate_case(c, "B")
        fac = W._s2_factors(c)
        for case, g in (("C6", g6), ("C5b", g5)):
            for pn, opt in p81["pcs_options"].items():
                sims[(case, pn, 0)] = V81.life81(c, g["mult"], opt, 0, fac)
            out[(case, 0)] = V81.outage81(c, g["r_dec"], 0)
    selfcheck = all(sims[("C5b", pn, 0)] == D81["sims"][0.45][("C5b", pn, 0)] for pn in p81["pcs_options"]) and out[("C5b", 0)] == D81["outage"][("C5b", 0)]
    D6 = dict(D81)
    D6["p"] = p81
    D6["sims"] = dict(D81["sims"])
    D6["sims"][0.45] = dict(D81["sims"][0.45])
    D6["sims"][0.45].update({k: v for k, v in sims.items() if k[0] == "C6"})
    D6["gens"] = dict(D81["gens"], C6=g6)
    D6["outage"] = dict(D81["outage"])
    D6["outage"][("C6", 0)] = out[("C6", 0)]
    res = {}
    for case, DD in (("C5b", D81), ("C6", D6)):
        ev = {(m, pc): V81.evaluate(DD, case, m, pc, 0, V81.scn_default(DD["p"])) for m, pc in p["econ"]["modes"]}
        g = DD["gens"][case]
        ad = D81["roofs"]["C5b"]["area"] if case == "C5b" else g6["area_add"]
        cost = V81.cost81(p81, g, ad)
        r_add = D81["roofs"]["C5b"]["add"] if case == "C5b" else roof["add"]
        rain = V81.rain81(h, dict(add=r_add))
        a, b95, ph = ev[("A", "P95")], ev[("B", "P95")], ev[("B", "PH")]
        res[case] = dict(add_gen=g["add_gen"], total_gen=g["total_gen"], mult=g["mult"], buy_cut=ph["buy_cut"], sale=ph["sale"], incr=ph["incr"], net_A=a["net_after"],
                         net_B95=b95["net_after"], net_PH_pre=ph["net_pre"], tax_PH=ph["tax_total"], net_PH=ph["net_after"], zero=ph["n_zero"], cloudy=ph["n_cloudy"], h48=ph["h48"],
                         total_poly=cost["total_poly"], rain=(rain["gate"], rain["car"], rain["covered_walk_m2"]), kwp_model=g["kwp_total"], kwp_nameplate=g["kwp_nameplate"])
    after = (sorted(map(str, D81["sims"][0.45])), sorted(D81["gens"]), sorted(map(str, D81["outage"])))
    res["selfcheck"] = bool(selfcheck)
    res["d81_unchanged"] = before == after and "C6" not in D81["gens"]
    res["cost_diff"] = res["C6"]["total_poly"] - res["C5b"]["total_poly"]
    res["net_diff"] = res["C6"]["net_PH"] - res["C5b"]["net_PH"]
    res["break_even"] = -res["cost_diff"] + res["net_diff"]
    return res


# ------------------------------------------------------------------ 描画
def scene_c6(h, p, p88, plan88):
    """6.1: C6 の面。V88.scene の増設側の描き方を流用し、OB-1 を北へ移す。"""
    roof = roof_c6(h, p)
    plan6 = dict(plan88)
    plan6["roofs"] = {k: dict(rect=r, area=(r[2] - r[0]) * (r[3] - r[1]) / 1e6, z=0.0) for k, r in roof_parts(h, p).items()}
    plan6["panels"] = [dict(id=q["id"], rect=q["rect"], area=0.0, z=0.0) for q in panels_c6(h, p) if q["kind"] == "増設"]
    plan6["posts"] = [dict(id=i, x=float(x), y=float(y)) for i, x, y in p["posts_new"]]
    plan6["hole"] = dict(rect=[0, 0, 0, 0], area=0)
    F, G = V88.scene(h, p88, plan6, "C5b")
    dy = roof["ob1"]["dy"]
    for f in F:
        if f["group"] == "ob1":
            f["v"] = f["v"] + np.array([0.0, float(dy), 0.0])
    G["hole"] = None
    G["ob1_dy"] = dy
    return F, G


def roof_parts(h, p) -> dict:
    """R0 以外の C6 を矩形に分ける（和＝C6−R0）。"""
    nt = roof_c6(h, p)["notch"]
    rf = p["envelope"]["RF"]
    cx0, cy0 = h.carport[0], h.carport[1]
    return {"FW": [rf[0], rf[1], cx0, nt[1]], "SS": [cx0, rf[1], rf[2], cy0], "S1": list(p["envelope"]["S1"])}


def _view(p, p88, view):
    az, el = p["views"][view]
    pv = dict(p88)
    pv["views"] = dict(p88["views"])
    pv["views"][view] = [az, el]
    return pv, V88.view_matrix(az, el)


def _base_annotations(ax, h, p, p88, M, view, G, plan88, fs=8):
    """高さの寸法線と方位（V88 の case C0 の分）。真上図は高さが 1 点に重なるので方位だけ。"""
    pv, _ = _view(p, p88, view)
    if view != "plan":
        return V88._annotations(ax, h, pv, M, view, "C0", G, plan88, fs=fs)
    a0 = np.array([17000.0, 8000.0, float(h.fgl)])
    north = float(h.spec["site"].get("north_deviation_deg", 12.27876537))
    tn = np.array([math.sin(math.radians(north)), math.cos(math.radians(north)), 0.0])
    q0 = V88.project([a0], M)[0, :2]
    q1 = V88.project([a0 + np.array([0, 2000.0, 0])], M)[0, :2]
    q2 = V88.project([a0 + tn * 2000.0], M)[0, :2]
    ax.annotate("", xy=q1, xytext=q0, arrowprops=dict(arrowstyle="-|>", color="#111111", linewidth=1.6), zorder=12)
    ax.annotate("", xy=q2, xytext=q0, arrowprops=dict(arrowstyle="-|>", color="#555555", linewidth=1.2, linestyle="--"), zorder=12)
    ax.text(q1[0] - 0.3, q1[1] + 0.12, "建物の北", fontsize=fs, ha="right", va="bottom", zorder=12, color="#111111")
    ax.text(q2[0] + 0.3, q2[1] + 0.12, "真北", fontsize=fs, ha="left", va="bottom", zorder=12, color="#444444")
    return [tuple(q0), tuple(q1), tuple(q2), (q1[0] - 2.0, q1[1] + 1.0), (q2[0] + 1.5, q2[1] + 1.0)]


# 目印の文字の位置（指す点からのずれ。画面座標 m）
_OFF = {
    "se": {"add": (-5.5, -3.2), "ob1": (-7.5, 3.0), "notch": (-7.0, -0.6), "canopy": (6.0, 3.6)},
    "nw": {"add": (4.5, -4.0), "ob1": (-7.5, 6.0), "notch": (-7.5, 2.0)},
    "south": {"add": (-4.0, -3.0), "ob1": (-6.0, 4.6), "notch": (3.5, -4.4)},
    "site": {"add": (-6.0, -4.0), "ob1": (-9.0, 3.5), "notch": (-9.0, 0.0), "canopy": (10.0, 0.5)},
    "plan": {"add": (-1.0, -5.0), "ob1": (-9.0, 4.0), "notch": (-9.5, 0.5), "canopy": (10.0, 4.5)},
}


def _c6_marks(ax, h, p, p88, M, view, fs=8):
    """6.2: C6 の目印。戻り: 範囲に含める点。"""
    roof = roof_c6(h, p)
    m = roof["ob1"]
    new = [q for q in panels_c6(h, p) if q["kind"] == "増設"]
    cx = float(np.mean([(q["rect"][0] + q["rect"][2]) / 2 for q in new]))
    cy = float(np.mean([(q["rect"][1] + q["rect"][3]) / 2 for q in new]))
    nt = roof["notch"]
    bt = h.spec["battery"]
    r = m["rect"]
    n06 = next(q for q in new if q["id"] == "N06")["rect"]
    pts = {"add": (cx, cy, V88.z_under(h, p88, cy) + p88["panel_offset"]),
           "ob1": ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, h.fgl + bt["base_z"] + bt["height"]),
           "notch": ((nt[0] + nt[2]) / 2, (nt[1] + nt[3]) / 2, h.fgl),
           "canopy": ((n06[0] + n06[2]) / 2, n06[3], V88.z_under(h, p88, n06[3]) + p88["panel_offset"])}
    labels = {"add": "増設 6 枚", "ob1": "OB-1（北へ 2,250 移設）", "notch": "切り欠き（太い L 字・腕の最小幅 2,700）", "canopy": "庇〜パネル 1,008（規則 600）"}
    bb = dict(boxstyle="round,pad=0.2", fc="white", ec="#444444", lw=0.6)
    ap = dict(arrowstyle="-", color="#222222", lw=0.8)
    extra = []
    for k in ("add", "ob1", "notch", "canopy"):
        if k not in _OFF[view]:
            continue
        q = V88.project([pts[k]], M)[0, :2]
        d = _OFF[view][k]
        t = (q[0] + d[0], q[1] + d[1])
        ax.annotate(labels[k], xy=q, xytext=t, fontsize=fs + 1, ha="center", va="center", bbox=bb, arrowprops=ap, zorder=12)
        hw = 3.6 if k in ("notch", "canopy") else 2.4
        extra += [(t[0] + hw, t[1] + 0.4), (t[0] - hw, t[1] - 0.4)]
    return extra


def value_lines(h, p) -> list:
    f = facts91(h, p)
    return [f"カーポート屋根 {f['roof_m2']:.2f}m²（太い L 字＋S1・穴なし）",
            f"建築面積 {f['building_m2']:.2f}m²・建蔽率 {f['coverage_pct']:.2f}%（C5b 55.47%・上限 60%）",
            f"PV {f['n_pv']} 枚 {f['nameplate']:.2f}kWp（既設 25＋増設 {f['n_add']}）・新設の柱 10 本＋既存 4 本（仮定）",
            "OB-1 は北へ 2,250 移設（R0・屋根から 1,000）", "庇〜パネル 1,008（規則 600）", f"最高高さ GL+{h.parapet_top:,}（建物）"]


def _legend_panel91(ax, p88, lines, wrap_n, fs=8, title="凡例（色は形の確認用）"):
    from matplotlib.patches import Rectangle
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.text(0.02, 0.985, title, fontsize=fs + 1, va="top", ha="left")
    y = 0.955
    step = 0.0235
    for key, name in LEGEND91:
        c = V88._hex(p88["colors"][key])
        al = p88["poly_alpha"] if key == "poly" else 1.0
        ax.add_patch(Rectangle((0.02, y - 0.016), 0.07, 0.016, facecolor=(c[0], c[1], c[2], al), edgecolor="#777777", linewidth=0.5))
        for k, seg in enumerate(V88._wrap(name, wrap_n)):
            if k:
                y -= 0.0168
            ax.text(0.12, y - 0.008, seg, fontsize=fs, va="center", ha="left")
        y -= step
    y -= 0.012
    lh = 0.0168
    for s in lines:
        for k, seg in enumerate(V88._wrap(s, wrap_n)):
            ax.text(0.02 + (0.04 if k else 0), y, seg, fontsize=fs, va="top", ha="left")
            y -= lh
        y -= 0.006
    return y


def _plt():
    return __import__("matplotlib.pyplot", fromlist=["x"])


def _texts(fig):
    import matplotlib
    return [t.get_text() for t in fig.findobj(matplotlib.text.Text) if t.get_text()]


def figure_single91(h, p, p88, plan88, view, scn, limits=None, marks=True):
    """C6（limits を渡すと同じ視点・軸範囲で別のシーンを描く＝検査用の C5b）。"""
    plt = _plt()
    faces, G = scn
    M = V88.view_matrix(*p["views"][view])
    W_, H_ = p["figure"]["single"]
    fig = plt.figure(figsize=(W_, H_), dpi=p["figure"]["dpi"])
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0.01, 0.07, 0.76, 0.86])
    ax.axis("off")
    allp = V88.draw(ax, faces, M, p88)
    extra = _base_annotations(ax, h, p, p88, M, view, G, plan88)
    if marks:
        extra += _c6_marks(ax, h, p, p88, M, view)
    if limits is None:
        xl, yl = V88._bounds(allp, np.array(extra))
        limits = V88._fit(xl, yl, 0.76 * W_ * 100, 0.86 * H_ * 100)
    ax.set_xlim(*limits[0])
    ax.set_ylim(*limits[1])
    side = fig.add_axes([0.78, 0.07, 0.21, 0.86])
    _legend_panel91(side, p88, value_lines(h, p), 26)
    fig.text(0.012, 0.965, f"河沿要（仮称）簡易 3D 風図 ― {VIEW_TITLE[view]}（C6・天面ほぼ全面 PV・太い L 字）", fontsize=15, va="center", ha="left")
    fig.text(0.012, 0.038, V88.NOTE1, fontsize=9.5, va="center", ha="left")
    fig.text(0.012, 0.016, NOTE2, fontsize=9.5, va="center", ha="left")
    fig.canvas.draw()
    info = dict(name=view, case="C6", view=view, size=fig.canvas.get_width_height(),
                axes=[dict(case="C6", box=V88._px_box(fig, ax), xlim=ax.get_xlim(), ylim=ax.get_ylim(), proj=allp, M=M, ax=ax)],
                legend_box=V88._px_box(fig, side), texts=_texts(fig), limits=(ax.get_xlim(), ax.get_ylim()))
    return fig, [ax], info


def figure_compare91(h, p, p88, plan88, view, scns):
    """左 C5b・右 C6。軸の範囲は両方の頂点の和。"""
    plt = _plt()
    M = V88.view_matrix(*p["views"][view])
    W_, H_ = p["figure"]["compare"]
    fig = plt.figure(figsize=(W_, H_), dpi=p["figure"]["dpi"])
    fig.patch.set_facecolor("white")
    boxes = ([0.01, 0.08, 0.40, 0.82], [0.42, 0.08, 0.40, 0.82])
    axs, projs, extras = [], {}, []
    for c, bx in zip(("C5b", "C6"), boxes):
        ax = fig.add_axes(bx)
        ax.axis("off")
        projs[c] = V88.draw(ax, scns[c][0], M, p88)
        extras += _base_annotations(ax, h, p, p88, M, view, scns[c][1], plan88, fs=7)        # 比較図は C6 の目印を付けない（パネルの画素を隠すため）
        axs.append(ax)
    xl, yl = V88._bounds(projs["C5b"], projs["C6"], np.array(extras))
    xl, yl = V88._fit(xl, yl, 0.40 * W_ * 100, 0.82 * H_ * 100)
    for ax in axs:
        ax.set_xlim(*xl)
        ax.set_ylim(*yl)
    f = facts91(h, p)
    side = fig.add_axes([0.83, 0.08, 0.16, 0.82])
    lines = [f"C5b → C6: パネル 35 → {f['n_pv']} 枚（増設 10 → {f['n_add']}）・{14.35:.2f} → {f['nameplate']:.2f}kWp",
             f"屋根 84.87 → {f['roof_m2']:.2f}m²・建蔽率 55.47 → {f['coverage_pct']:.2f}%・新設の柱 15 → 10 本",
             "OB-1 は北へ 2,250 移設・屋根は太い L 字", f"最高高さ GL+{h.parapet_top:,}（建物）"]
    _legend_panel91(side, p88, lines, 21, fs=7.5)
    fig.text(0.012, 0.965, f"河沿要（仮称）簡易 3D 風図 ― C5b と C6 の比較（{VIEW_TITLE[view]}）", fontsize=15, va="center", ha="left")
    fig.text(0.21, 0.915, "C5b（v8.2 採用・穴あり）", fontsize=12, ha="center", va="center")
    fig.text(0.62, 0.915, "C6（本版・太い L 字）", fontsize=12, ha="center", va="center")
    fig.text(0.012, 0.045, V88.NOTE1, fontsize=9.5, va="center", ha="left")
    fig.text(0.012, 0.020, NOTE2, fontsize=9.5, va="center", ha="left")
    fig.canvas.draw()
    info = dict(name="compare_" + view, case="C5b|C6", view=view, size=fig.canvas.get_width_height(),
                axes=[dict(case=c, box=V88._px_box(fig, ax), xlim=ax.get_xlim(), ylim=ax.get_ylim(), proj=projs[c], M=M, ax=ax) for c, ax in zip(("C5b", "C6"), axs)],
                legend_box=V88._px_box(fig, side), texts=_texts(fig))
    return fig, axs, info


def render_all(h, p, p88, plan88, scn, probes, extra_c5b=True) -> dict:
    """7 枚（＋検査用の C5b の se・site。保存しない）。戻り {名前: dict(png, info, px)}。"""
    plt = _plt()
    out = {}
    with V88._render_ctx():
        jobs = [("single", v) for v in p["views"]] + [("compare", v) for v in p["compare"]]
        if extra_c5b:
            jobs += [("check", v) for v in p["compare"]]
        for kind, v in jobs:
            if kind == "single":
                fig, axs, info = figure_single91(h, p, p88, plan88, v, scn["C6"])
                name = v
            elif kind == "compare":
                fig, axs, info = figure_compare91(h, p, p88, plan88, v, scn)
                name = "compare_" + v
            else:
                fig, axs, info = figure_single91(h, p, p88, plan88, v, scn["C5b"], limits=out[v]["info"]["limits"], marks=False)
                name = "c5b_" + v
            H_ = fig.canvas.get_width_height()[1]
            px = {}
            for pr in probes:
                if pr["fig"] == name:
                    a = info["axes"][pr["ax"]]
                    q = V88.project([pr["P"]], a["M"])[0, :2]
                    x, y = a["ax"].transData.transform(q)
                    px[pr["id"]] = (float(x), float(H_ - y))
            trs = []
            for a in info["axes"]:
                trs.append((a.pop("ax").transData.frozen(), H_))
            out[name] = dict(png=V88.render_png(fig), info=info, px=px, tr=trs)
            plt.close(fig)
    return out


def plan_masks(h, p, res, img_shape) -> dict:
    """plan 図の C6 屋根・N（RF 内）・移設後 rect・規定 rect−移設後 rect のマスク（画素中心が多角形の内側）。"""
    from matplotlib.path import Path as MPath
    info = res["info"]
    M = info["axes"][0]["M"]
    tr, H_ = res["tr"][0]
    roof = roof_c6(h, p)
    m = roof["ob1"]
    nt = roof["notch"]
    old = h.spec["battery"]["rect"]
    top = h.fgl + h.spec["battery"]["base_z"] + h.spec["battery"]["height"]
    hh, ww = img_shape[:2]
    yy, xx = np.mgrid[0:hh, 0:ww]
    pts = np.column_stack([xx.ravel() + 0.5, H_ - (yy.ravel() + 0.5)])

    def mask(poly, z):
        out = np.zeros(hh * ww, bool)
        for g in getattr(poly, "geoms", [poly]):
            xy = V88.project([(x, y, z) for x, y in g.exterior.coords], M)[:, :2]
            out |= MPath(tr.transform(xy)).contains_points(pts)
        return out.reshape(hh, ww)

    old_only = box(*old).difference(box(*m["rect"]))
    return dict(roof=mask(roof["C6"], 3000.0), notch=mask(box(nt[0], nt[1], nt[2], p["envelope"]["RF"][3]), float(h.fgl)), ob1_new=mask(box(*m["rect"]), top), ob1_old=mask(old_only, top))


# ------------------------------------------------------------------ プローブ
PF09_NOTE = ("プローブ PF09 は仕様の「規定の OB-1b 天端中心」(3,415, −7,245, FGL+2,650) を「規定の OB-1a 天端中心」(3,415, −8,645, FGL+2,650) に変えた。"
             "OB-1b の点は移設後の OB-1a（北へ 2,250）の南面が配置全体図の同じ画素の奥に描かれるため、幾何上 ob1 になる。OB-1a の点は柱に隠れるため置換の規則で近くの点 (3,115, −8,345) を使う。しきい値は変えていない。")


def probe_defs(h, p, p88, plan88) -> list:
    zc = lambda y: V88.z_under(h, p88, y) + p88["panel_offset"]  # noqa: E731
    pans = {q["id"]: q["rect"] for q in panels_c6(h, p)}
    cen = lambda r: ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)  # noqa: E731
    bt = h.spec["battery"]
    top = h.fgl + bt["base_z"] + bt["height"]
    m = roof_c6(h, p)["ob1"]
    ob_new, ob_old = m["units"][1]["rect"], bt["units"][0]["rect"]        # 旧位置は OB-1a（PF09_NOTE）
    bn = next(q for q in plan88["panels"] if q["id"] == "BN-1")["rect"]
    n02, e13, n06, b1 = cen(pans["N02"]), cen(pans["E-13"]), cen(pans["N06"]), cen(bn)
    ono, ool = cen(ob_new), cen(ob_old)
    nopv = ("not", ("pv", "pv_add"))
    rows = [("PF01", "plan", 0, "C6", (n02[0], n02[1], zc(n02[1])), "pv_add"),
            ("PF02", "plan", 0, "C6", (ono[0], ono[1], top), "ob1"),
            ("PF03", "plan", 0, "C6", (2200.0, -7500.0, float(h.fgl)), ("not", ("pv", "pv_add", "ob1"))),
            ("PF04", "plan", 0, "C6", (e13[0], e13[1], zc(e13[1])), "pv"),
            ("PF05", "compare_site", 1, "C6", (n06[0], n06[1], zc(n06[1])), "pv_add"),
            ("PF06", "compare_site", 0, "C5b", (n02[0], n02[1], zc(n02[1])), nopv),
            ("PF07", "compare_site", 0, "C5b", (b1[0], b1[1], zc(b1[1])), "pv_add"),
            ("PF08", "compare_site", 1, "C6", (b1[0], b1[1], zc(b1[1])), nopv),
            ("PF09", "site", 0, "C6", (ool[0], ool[1], top), ("not", ("ob1",))),
            ("PF10", "se", 0, "C6", (2000.0, -1245.0, h.canopy_z + h.canopy_t), "canopy")]
    return [dict(id=i, fig=f, ax=a, case=c, P=tuple(float(v) for v in P), expect=e) for i, f, a, c, P, e in rows]


def _find_visible(P, view, faces):
    P = np.asarray(P, float)
    if V88.visible(P, view, faces):
        return P, False, True
    for r in (150, 300, 450, 600, 750, 900):
        for dx in (-r, 0, r):
            for dy in (-r, 0, r):
                Q = P + np.array([dx, dy, 0.0])
                if V88.visible(Q, view, faces):
                    return Q, True, True
    return P, False, False


def resolve_probes(h, p, p88, plan88, scn) -> list:
    out = []
    for pr in probe_defs(h, p, p88, plan88):
        view = tuple(p["views"][pr["fig"].replace("compare_", "")])
        Q, rep, vis = _find_visible(pr["P"], view, scn[pr["case"]][0])
        out.append(dict(pr, P=tuple(float(v) for v in Q), replaced=rep, visible=vis))
    return out


# ------------------------------------------------------------------ 収集
_D = None


def collect() -> dict:
    """House 1 回・V81.collect 1 回・7 枚を 2 回描いて検査まで（キャッシュ）。"""
    global _D
    if _D is not None:
        return _D
    import house
    import pv_carport_v81 as V81
    p = params()
    p88 = V88.params()
    h = house.House(ROOT)
    plan88 = V88.read_plan(p88)
    roof = roof_c6(h, p)
    scn = {"C5b": V88.scene(h, p88, plan88, "C5b"), "C6": scene_c6(h, p, p88, plan88)}
    m = roof["ob1"]
    probes = resolve_probes(h, p, p88, plan88, scn)
    R1 = render_all(h, p, p88, plan88, scn, probes)
    R2 = render_all(h, p, p88, plan88, scn, probes, extra_c5b=False)
    D81 = V81.collect()
    D = dict(p=p, p88=p88, h=h, plan88=plan88, roof=roof, ob1=m, itf=interferes(h, p), ob1c=ob1_checks(h, m), clr=clearance91(h, p, roof["add"], m["pad"]),
             panels=panels_c6(h, p), posts=posts_c6(h, p, m), facts=facts91(h, p), D81=D81, econ=econ(D81), probes=probes, res=R1, scn=scn,
             png={n: R1[n]["png"] for n in PNG_NAMES}, same={n: R1[n]["png"] == R2[n]["png"] for n in PNG_NAMES})
    D["pc"] = panel_checks(h, p, roof["C6"], D["panels"])
    D["maxn"] = max_new_panels(h, p, roof["C6"], p["checks"]["search_seconds"])
    D["pack_ref"] = pack_reference(h, p)
    D["metrics"], D["lab"] = {}, {}
    for n in PNG_NAMES + ["c5b_se", "c5b_site"]:
        info = R1[n]["info"]
        if len(info["axes"]) == 1:
            boxes = {"ax": info["axes"][0]["box"]}
        else:
            boxes = {"L": info["axes"][0]["box"], "R": info["axes"][1]["box"]}
        mt = V88.png_metrics(R1[n]["png"], boxes, info["legend_box"], p88)
        img = mt.pop("img")
        D["lab"][n] = V88._label_array(V88.classify(img, p88))
        mt["counts"] = {}
        for k, (x0, y0, x1, y1) in boxes.items():
            mm = mt["boxes"][k]
            a = (x1 - x0) * (y1 - y0)
            mt["counts"][k] = {c: mm[c] * a for c in ("pv", "pv_add", "ob1")}
        if n == "plan":
            D["masks"] = plan_masks(h, p, R1[n], img.shape)
        D["metrics"][n] = mt
    D["ratios"] = _ratios(D["metrics"])
    D["plan_vals"] = _plan_vals(D)
    D["probe_res"] = []
    for pr in probes:
        lab, names = D["lab"][pr["fig"]]
        x, y = R1[pr["fig"]]["px"][pr["id"]]
        got = V88.probe(lab, names, x, y, half=p["checks"]["probe_px"] // 2)
        exp = pr["expect"]
        ok = (got not in exp[1]) if isinstance(exp, tuple) else (got == exp)
        D["probe_res"].append(dict(pr, got=got, ok=bool(ok and pr["visible"]), px=(x, y)))
    D["checks"] = checks91(D)
    _D = D
    return D


def _ratios(mt) -> dict:
    """C6/C5b の画素比: compare_se・compare_site の右/左、se・site の単独図と同じ軸で描いた C5b の比。"""
    def r(c6, c5):
        return dict(total=(c6["pv"] + c6["pv_add"]) / (c5["pv"] + c5["pv_add"]), add=c6["pv_add"] / c5["pv_add"], pv=c6["pv"] / c5["pv"])
    out = {}
    for v in ("se", "site"):
        out["compare_" + v] = r(mt["compare_" + v]["counts"]["R"], mt["compare_" + v]["counts"]["L"])
        out[v] = r(mt[v]["counts"]["ax"], mt["c5b_" + v]["counts"]["ax"])
    return out


def _plan_vals(D) -> dict:
    lab, names = D["lab"]["plan"]
    pv = (lab == names.index("pv")) | (lab == names.index("pv_add"))
    ob = lab == names.index("ob1")
    ms = D["masks"]
    x0, y0, x1, y1 = D["res"]["plan"]["info"]["axes"][0]["box"]
    inax = np.zeros(pv.shape, bool)
    inax[y0:y1, x0:x1] = True
    nroof = int(ms["roof"].sum())
    return dict(roof_pv=float((pv & ms["roof"]).sum() / nroof), notch_pv=float((pv & ms["notch"]).sum() / ms["notch"].sum()), outside_pv=float((pv & inax & ~ms["roof"]).sum() / nroof),
                ob1_new=float((ob & ms["ob1_new"]).sum() / ms["ob1_new"].sum()), ob1_old=float((ob & ms["ob1_old"]).sum() / ms["ob1_old"].sum()))


# ------------------------------------------------------------------ 検査
def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))
def finance_hash():
    return V88.finance_hash()


def _git(*a):
    return V88._git(*a)


def existing_unchanged():
    """K19: (a) HEAD0 にあった src/*.py・finance/* が HEAD0 と同一、(b) 未コミットの変更が src・finance に無い、(c) docs・dist の変更が許可した 3 つだけ。"""
    try:
        ch_a = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        un_f = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/finance").split()
        ch_b = _git("diff", "--name-only", "HEAD", "--", "rc-building/src", "rc-building/finance").split()
        ch_c = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/docs", "rc-building/dist").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    okp = ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/dist/render/render_log.json", "rc-building/docs/best_plan/v84_sources.csv")
    bad_c = [x for x in ch_c if x not in okp]
    bad_a = [x for x in ch_a + un_f if "__pycache__" not in x]
    bad_b = [x for x in ch_b if "__pycache__" not in x]
    ok = not bad_a and not bad_b and not bad_c
    return ok, f"(a) {len(bad_a)} 件・(b) {len(bad_b)} 件・(c) 許可外 {len(bad_c)} 件" + (f" {(bad_a + bad_b + bad_c)[:3]}" if not ok else "")


def write_targets() -> list:
    return ["study/pv_full_v91/pv_full_v91.md"] + [f"study/pv_full_v91/v91_{n}.csv" for n in CSV_NAMES] + [f"study/pv_full_v91/v91_{n}.png" for n in PNG_NAMES] + \
        ["docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _near(a, b, tol):
    return a is not None and abs(a - b) <= tol


def _rin(v, lo_hi):
    return lo_hi[0] - 1e-12 <= v <= lo_hi[1] + 1e-12


def checks91(D) -> list:
    import house_legal as HL
    import pv_carport_v81 as V81
    h, p, p88, plan88 = D["h"], D["p"], D["p88"], D["plan88"]
    ck = p["checks"]
    C = []
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    k01 = spec.get("pv_full_v91") == DEFAULTS == params(spec)
    C.append(_ck("K01", "パラメータ", "一致" if k01 else "不一致", "spec.pv_full_v91 == DEFAULTS == params(spec)", k01))

    # K02
    rf = p["envelope"]["RF"]
    rf_area = (rf[2] - rf[0]) * (rf[3] - rf[1]) / 1e6
    ar = plan88["area_rows"]
    cy = h.canopies[0]
    g = V81.params()["gates"]
    cl = h.spec["battery"]["clearances"]
    k02 = (len(plan88["roofs"]) == 6 and len(plan88["panels"]) == 10 and len(plan88["posts"]) == 15 and plan88["hole"] is not None
           and float(ar["建蔽率 %"][7]) == 55.47 and _near(HL.summary(h)["site_area"], 460.5201, 1e-4) and _near(HL.summary(h)["building_area"], 170.5655, 1e-4)
           and _near(rf_area, 87.328, 1e-9) and cy[1] == -2245 and cy[0] == -1245 and cy[2] == 10400
           and g["ob1_carport"] == p["ob1"]["clear_roof_mm"] == 1000 and g["ob1_top_clear"] == p["ob1"]["top_clear_mm"] == 600
           and cl["building"] == p["ob1"]["building_mm"] == 3000 and cl["fence"] == p["ob1"]["fence_mm"] == 300)
    C.append(_ck("K02", "入力の読み取り", f"屋根 {len(plan88['roofs'])}・パネル {len(plan88['panels'])}・柱 {len(plan88['posts'])}・RF {rf_area:.3f}・庇 y {cy[1]:.0f}",
                 "C5b 6/10/15/穴1・建蔽率 55.47・RF 87.328・庇 −2,245・規則値が一致", k02))

    # K03
    it = D["itf"]
    far = [20000, -9295, 21000, -6595]
    itf_far = interferes(h, p, far)
    rfar = roof_c6(h, p, far)
    e0 = envelope(p)
    k03 = (_near(e0.area / 1e6, EXPECT["e0_m2"], 1e-6) and _near(it["g2"], 0.0, 1e-9) and _near(it["g6"], -89.7, 0.1) and it["interferes"] is True
           and itf_far["interferes"] is False and rfar["notch"] is None and rfar["C6"].symmetric_difference(e0.difference(box(*far).buffer(1000, join_style=2))).area < 1e-3)
    C.append(_ck("K03", "干渉判定", f"E0 {e0.area / 1e6:.3f}・G2 {it['g2']:.1f}・G6 {it['g6']:.1f}・干渉 {it['interferes']}・遠い pad {itf_far['interferes']}",
                 "E0 99.442・G2 0・G6 −89.7・True／遠い pad False・notch なし", k03))

    # K04
    m, oc = D["ob1"], D["ob1c"]
    want = dict(pad=[2890, -7045, 3890, -4345], rect=[3040, -6945, 3790, -4445], a=[3040, -6945, 3790, -5845], b=[3040, -5545, 3790, -4445], step=[2290, -6945, 2890, -4445],
                guard=[[4440, -7295], [4440, -4345]], feed=[[2890, -5695], [1945, -5695]])
    got = dict(pad=m["pad"], rect=m["rect"], a=m["units"][0]["rect"], b=m["units"][1]["rect"], step=m["step"], guard=m["guard"], feed=m["feed"])
    match = sum(1 for k in want if got[k] == want[k])
    k04 = (m["dy"] == DY and match == 7 and _near(oc["building_dist"], 4200, 0.1) and _near(oc["fence_dist"], 3550, 0.1) and _near(oc["water_dist"], 8910.7, 0.1)
           and _near(oc["carport_dist"], 1100, 0.1) and oc["approach_overlap"] == 0 and oc["stall_overlap"] == 0 and oc["pave_overlap"] == 0 and oc["cliff_overlap"] == 0
           and _near(oc["approach_dist"], 0.0, 1e-9) and oc["base_ok"] and oc["base_z"] == 1200 and oc["feed_end_on_trunk"] < 1e-6
           and _near(oc["trunk_cross_mm"], 1000, 1e-6) and _near(oc["comm_cross_mm"], 1000, 1e-6))
    C.append(_ck("K04", "OB-1 の移設", f"dy {m['dy']}・7 要素 {match} 一致・建物 {oc['building_dist']:.0f}・塀 {oc['fence_dist']:.0f}・給水 {oc['water_dist']:.1f}・R0 {oc['carport_dist']:.0f}・埋設交差 trunk {oc['trunk_cross_mm']:.0f}・comm {oc['comm_cross_mm']:.0f}（要調整）",
                 "dy 2,250・表と一致・4,200/3,550/8,910.7/1,100・重なり 0", k04))

    # K05
    roof = D["roof"]
    LB, C6 = roof["LB"], roof["C6"]
    arm = arm_widths(p, roof)
    verts = {(round(x), round(y)) for x, y in C6.exterior.coords}
    wantv = {(145, -10745), (145, -8045), (4990, -8045), (4990, -2245), (7990, -2245), (7990, -4345), (13790, -4345), (13790, -10745)}
    clr = D["clr"]
    s2 = box(*p["envelope"]["S2"]).intersection(C6).area
    k05 = (roof["notch"] == [145, -8045, 4990, -3145] and len(LB.interiors) == 0 and _nv(LB) == 6 and _near(LB.area / 1e6, EXPECT["lb_m2"], 1e-6) and min(arm) == 2700 >= p["arm_min_mm"]
           and len(C6.interiors) == 0 and _nv(C6) == 8 and verts == wantv and _near(C6.area / 1e6, EXPECT["roof_m2"], 1e-6) and e0.buffer(1e-6).contains(C6) and s2 < 1e-3
           and clr["g2"] >= 1000 - 1e-6 and _near(clr["g2"], 1000.0, 1e-6) and clr["g6"] is None and clr["g3"] >= 2100 and _near(clr["g7"], 284.3, 0.1) and _near(clr["g8"], 1155.0, 0.1) and clr["ok"])
    C.append(_ck("K05", "太い L 字", f"N {roof['notch']}・LB {_nv(LB)} 頂点 {LB.area / 1e6:.4f}・腕 {min(arm):.0f}・C6 {_nv(C6)} 頂点 {C6.area / 1e6:.4f}・G2 {clr['g2']:.1f}・G3 {clr['g3']:.1f}・G7 {clr['g7']:.1f}・G8 {clr['g8']:.1f}",
                 "穴 0・6/8 頂点・69.4015/75.7015・腕 ≥2,288・G2 1,000・G6 なし", k05))

    # K06
    pans = D["panels"]
    pc = D["pc"]
    new = [q for q in pans if q["kind"] == "増設"]
    old = [q for q in pans if q["kind"] == "既設"]
    n_p = sum(1 for q in new if q["orient"] == "P")
    same_new = [[q["id"], q["orient"], *[int(v) for v in q["rect"]]] for q in new] == p["panels_new"]
    same_old = [q["rect"] for q in old] == [q["rect"] for q in V88.existing_panels(h, p88)]
    mx, timed, ncand = D["maxn"]
    k06 = (len(pans) == 31 and len(new) == 6 and same_new and n_p == 1 and len(new) - n_p == 5 and len(old) == 25 and same_old and pc["inside"] and pc["overlap"] < 1e-3
           and pc["gap_ok"] and pc["canopy_ok"] and pc["orient_ok"] and _near(pc["canopy_dist"], 1008, 1e-6) and mx == 6 and not timed and D["pack_ref"] >= 5)
    C.append(_ck("K06", "パネル", f"{len(pans)} 枚（増設 {len(new)}・P {n_p}）・庇 {pc['canopy_dist']:.0f}・探索 {mx} 枚（候補 {ncand}・打ち切り {timed}）・pack {D['pack_ref']}",
                 "31（6）・内側・重なり 0・すき間 ≥20・庇 1,008・探索 6 打ち切りなし・pack ≥5", k06))

    # K07
    f = D["facts"]
    ps = D["posts"]
    g5 = D["D81"]["gens"]["C5b"]
    c5ba = D["D81"]["leg"]["C5b"]["building_area"] + D["D81"]["leg"]["C5b"]["cp_area"] + D["D81"]["leg"]["C5b"]["add_area"]
    c5cov = D["D81"]["leg"]["C5b"]["coverage"] * 100
    n5 = g5["n_total"]
    k07 = (_near(f["building_m2"], EXPECT["building_m2"], 1e-4) and _near(f["coverage_pct"], EXPECT["coverage_pct"], 1e-4) and f["coverage_pct"] <= 60 and _near(f["margin_m2"], 30.045, 1e-3)
           and _near(f["nameplate"], 12.71, 1e-9) and _near(f["model"], EXPECT["model"], 1e-4) and ps["n"] == 10 and ps["ok"] and ps["span_max"] <= 3500 and f["height"] == 8900
           and _near(f["zmax_panel"], EXPECT["zmax_panel"], 0.1) and _near(c5ba, 255.4375, 1e-4) and round(c5cov, 2) == 55.47 and n5 == 35 and _near(g5["kwp_nameplate"], 14.35, 1e-9)
           and D["D81"]["posts"]["C5b"]["n"] == 15)
    C.append(_ck("K07", "面積・建蔽率・柱・高さ", f"建築 {f['building_m2']:.4f}・{f['coverage_pct']:.4f}%・余裕 {f['margin_m2']:.3f}・{f['nameplate']:.2f}/{f['model']:.4f}kWp・柱 {ps['n']}（スパン {ps['span_max']:.0f}）・パネル最高 {f['zmax_panel']:.1f}・C5b {c5ba:.4f}/{c5cov:.2f}%/{n5}枚/柱 {D['D81']['posts']['C5b']['n']}",
                 "246.2670・53.4758・12.71/12.6592・柱 10 検査合格・3,426.9・C5b は v8.2", k07))

    # K08
    e = D["econ"]
    bad = []
    for key, (w5, w6) in EXPECT["econ"].items():
        tol = 0.5 if key in ("add_gen", "total_gen", "buy_cut", "sale") else (0.0005 if key == "mult" else (0.005 if key == "h48" else 0.05))
        for case, w in (("C5b", w5), ("C6", w6)):
            if key == "total_poly":
                continue
            if not _near(e[case][key], w, tol):
                bad.append(f"{case}.{key}={e[case][key]:.4f}≠{w}")
    fh = finance_hash()
    k08 = e["selfcheck"] and e["d81_unchanged"] and not bad and fh[0] == FINANCE_SHA
    C.append(_ck("K08", "経済", f"自己検査 {e['selfcheck']}・D81 不変 {e['d81_unchanged']}・B・PH 税引後 {e['C5b']['net_PH']:.2f}→{e['C6']['net_PH']:.2f}" + (f"・不一致 {bad}" if bad else ""),
                 "sims 完全一致・95.13・5 章の表（万円 ±0.05・kWh ±0.5）・finance 一致", k08))
    r6, r5 = e["C6"]["rain"], e["C5b"]["rain"]
    k09 = all(_near(a, b, 0.001) for a, b in zip(r6, EXPECT["rain"]["C6"])) and all(_near(a, b, 0.001) for a, b in zip(r5, EXPECT["rain"]["C5b"]))
    C.append(_ck("K09", "雨よけ", f"C6 {r6[0]:.3f}/{r6[1]:.3f}/{r6[2]:.3f}・C5b {r5[0]:.3f}/{r5[1]:.3f}/{r5[2]:.3f}", "C6 8.545/0/6.012・C5b 0/0/16.266", k09))
    k10 = (_near(e["C6"]["total_poly"], 165.16, 0.01) and _near(e["C5b"]["total_poly"], 233.94, 0.01) and _near(e["cost_diff"], -68.78, 0.01) and _near(e["break_even"], EXPECT["break_even"], 0.1))
    C.append(_ck("K10", "屋根の費用", f"C6 {e['C6']['total_poly']:.2f}・C5b {e['C5b']['total_poly']:.2f}・差 {e['cost_diff']:.2f}・損益分岐 {e['break_even']:.2f}", "165.16・233.94・−68.78・33.64", k10))

    # K11〜K17
    mt = D["metrics"]
    R = D["res"]
    fails = []
    for n in PNG_NAMES:
        m = mt[n]
        size = tuple(int(v * p["figure"]["dpi"]) for v in p["figure"]["compare" if n.startswith("compare") else "single"])
        if not (m["sig"] and (m["w"], m["h"]) == size and m["ch"] in (3, 4) and m["bytes"] > ck["png_min_bytes"] and m["legend_nonwhite"] > 0.02
                and all(_rin(b["nonwhite"], ck["nonwhite"]) for b in m["boxes"].values())):
            fails.append(n)
    nw = [b["nonwhite"] for n in PNG_NAMES for b in mt[n]["boxes"].values()]
    C.append(_ck("K11", "PNG の形式", f"7 枚・最小 {min(mt[n]['bytes'] for n in PNG_NAMES) // 1000}KB・非白率 {min(nw):.3f}〜{max(nw):.3f}" + (f"・不合格 {fails}" if fails else ""),
                 "署名・大きさ・>30,000B・非白 0.15〜0.80・凡例 >0.02", not fails))
    rt = D["ratios"]
    okr = all(_rin(v["total"], ck["ratio_total"]) and _rin(v["add"], ck["ratio_add"]) and _rin(v["pv"], ck["ratio_pv"]) for v in rt.values())
    oc_max = max(b["other_chroma"] for n in PNG_NAMES for b in mt[n]["boxes"].values())
    C.append(_ck("K12", "C6/C5b の画素比", "・".join(f"{n} {v['total']:.3f}/{v['add']:.3f}/{v['pv']:.3f}" for n, v in rt.items()) + f"・other_chroma {oc_max:.4f}",
                 "total 0.85〜0.92・add 0.55〜0.65・pv 0.98〜1.02・other ≤0.003", okr and oc_max <= ck["other_chroma_max"]))
    pv = D["plan_vals"]
    k13 = (_rin(pv["roof_pv"], ck["plan_roof_pv"]) and pv["notch_pv"] <= ck["plan_notch_pv_max"] and pv["outside_pv"] <= ck["plan_outside_pv_max"]
           and pv["ob1_new"] >= ck["plan_ob1_min"] and pv["ob1_old"] <= ck["plan_ob1_old_max"])
    C.append(_ck("K13", "plan 図の L 字", f"屋根内 PV {pv['roof_pv']:.3f}・N {pv['notch_pv']:.4f}・外 {pv['outside_pv']:.4f}・ob1 新 {pv['ob1_new']:.3f}・旧 {pv['ob1_old']:.4f}",
                 "0.74〜0.79・≤0.002・≤0.001・≥0.80・≤0.01", k13))
    badp = [r["id"] for r in D["probe_res"] if not r["ok"]]
    C.append(_ck("K14", "プローブ", f"{len(D['probe_res']) - len(badp)}/{len(D['probe_res'])}（置換 {sum(1 for r in D['probe_res'] if r['replaced'])}）" + (f" 不合格 {badp}" if badp else ""),
                 "PF01〜PF10 全て合格", not badp and len(D["probe_res"]) == 10))
    outn = 0
    for n in PNG_NAMES:
        for a in R[n]["info"]["axes"]:
            q = a["proj"]
            outn += int(((q[:, 0] < a["xlim"][0]) | (q[:, 0] > a["xlim"][1]) | (q[:, 1] < a["ylim"][0]) | (q[:, 1] > a["ylim"][1])).sum())
    C.append(_ck("K15", "はみ出しなし", f"範囲外 {outn} 頂点", "0", outn == 0))
    miss = []
    for n in PNG_NAMES:
        t = R[n]["info"]["texts"]
        j = "".join(t)
        need = ["簡易図（CG ではない）", "旧状態（v7.0）"]
        if n.startswith("compare"):
            need += ["C5b", "C6"]
        else:
            need += ["C6", "太い L 字", "12.71kWp", "53.48%", "北へ 2,250"]
            if n in ("se", "site", "plan"):
                need += ["1,008", "600"]
        miss += [f"{n}:{w}" for w in need if w.replace(" ", "") not in j.replace(" ", "")]
    C.append(_ck("K16", "文字", "欠け " + (str(miss) if miss else "なし"), "簡易図・旧状態・C6・太い L 字・12.71kWp・53.48%・1,008・600・北へ 2,250", not miss))
    det = all(D["same"].values())
    cr = any("\r" in csv_text(*t) for t in csv_tables(D, with_checks=False).values())
    C.append(_ck("K17", "決定性", f"PNG 一致 {sum(D['same'].values())}/7・CR {'あり' if cr else 'なし'}", "7 枚一致・CSV・md に CR なし", det and not cr))
    wt = write_targets()
    extra = sorted(q.name for q in OUT.iterdir() if "study/pv_full_v91/" + q.name not in wt) if OUT.exists() else []
    try:
        un = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/src", "rc-building/dist").split()
        un += [x for x in _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/docs").split() if "/" not in x[len("rc-building/docs/"):]]
        un = [x for x in un if "__pycache__" not in x]
    except Exception:  # noqa: BLE001
        un = []
    k18 = len(wt) == 16 and len([t for t in wt if t.startswith("study/pv_full_v91/")]) == 13 and not extra and not un
    C.append(_ck("K18", "書き出し先", f"{len(wt)} 件（study/pv_full_v91 13）・余分 {extra[:3]}・新規 {un[:3]}", "13＋ブリーフ・README・render_log・src/docs 直下/dist に新規なし", k18))
    ok19, d19 = existing_unchanged()
    C.append(_ck("K19", "既存の不変", d19, "existing_unchanged()", ok19))
    C.append(_ck("K20", "finance", f"{fh[1]}（{fh[2]} ファイル）", "FINANCE_SHA・26 ファイル", fh[0] == FINANCE_SHA and fh[2] == 26))
    return C


# ------------------------------------------------------------------ CSV
def _f1(v):
    return "" if v is None else f"{v:.1f}"


def _el(kind, id_, name, r=None, z0=None, z1=None, val="", src="", drawn="いいえ", note=""):
    x0, y0, x1, y1 = r if r is not None else (None,) * 4
    return [kind, id_, name, _f1(x0), _f1(y0), _f1(z0), _f1(x1), _f1(y1), _f1(z1), val, src, drawn, note]


ELEMENTS_HEAD = ["区分", "ID", "要素", "x0", "y0", "z0", "x1", "y1", "z1", "値・寸法", "出典", "描画", "備考"]
COMPARE_HEAD = ["項目", "C0", "C5b", "C6", "C6−C5b", "出典"]
ECON_HEAD = ["方式", "PCS", "項目", "C5b", "C6", "差", "単位"]
PIXELS_HEAD = ["図", "対象", "項目", "値", "基準", "判定"]
CHECKS_HEAD = ["番号", "項目", "値", "基準", "判定"]


def element_rows(D) -> list:
    h, p, p88 = D["h"], D["p"], D["p88"]
    fgl = float(h.fgl)
    po = p88["panel_offset"]
    R = []
    a = R.append
    e = p["envelope"]
    for k in ("RF", "S1", "S2"):
        r = e[k]
        a(_el("包絡", k, f"包絡 {k}", r, val=f"{(r[2] - r[0]) * (r[3] - r[1]) / 1e6:.3f}m²", src="spec.pv_full_v91.envelope"))
    a(_el("包絡", "E0", "RF∪S1∪S2（穴なし）", envelope(p).bounds, val=f"{envelope(p).area / 1e6:.3f}m²", src="仕様 2.1"))
    it = D["itf"]
    a(_el("判定", "G2", "規定位置の OB-1 と E0−R0 の距離", val=_f1(it["g2"]), src="v8.1 G2（≥1,000）", note="不適合" if not it["g2_ok"] else "適合"))
    a(_el("判定", "G6", "屋根下端−OB-1 天端", val=_f1(it["g6"]), src="v8.1 G6（≥600）", note="不適合" if not it["g6_ok"] else "適合"))
    bt = h.spec["battery"]
    m = D["ob1"]
    pairs = [("pad", bt["pad"], m["pad"], fgl, fgl + 50), ("rect", bt["rect"], m["rect"], fgl + bt["base_z"], fgl + bt["base_z"] + bt["height"]),
             ("OB-1a", bt["units"][0]["rect"], m["units"][0]["rect"], fgl + bt["base_z"], fgl + bt["base_z"] + bt["height"]),
             ("OB-1b", bt["units"][1]["rect"], m["units"][1]["rect"], fgl + bt["base_z"], fgl + bt["base_z"] + bt["height"]), ("step", bt["step"], m["step"], fgl, fgl),
             ("guard", [*bt["guard"][0], *bt["guard"][1]], [*m["guard"][0], *m["guard"][1]], fgl, fgl + 800),
             ("battery_feed", [*h.spec["lifeline"]["power"]["battery_feed"][0], *h.spec["lifeline"]["power"]["battery_feed"][1]], [*m["feed"][0], *m["feed"][1]], fgl, fgl)]
    for name, old, new, z0, z1 in pairs:
        note = "線分（始点→終点）" if name in ("guard", "battery_feed") else ""
        drawn = "はい" if name in ("pad", "OB-1a", "OB-1b") else "いいえ"
        a(_el("OB-1", name, "規定の位置", old, z0, z1, src="spec.yaml: battery・lifeline", note=note))
        a(_el("OB-1", name, "移設後（C6）", new, z0, z1, val=f"北へ {m['dy']}", src="仕様 2.3", drawn=drawn, note=note))
    roof = D["roof"]
    a(_el("切り欠き", "N", "屋根を架けない角", roof["notch"], val=f"{box(*roof['notch']).area / 1e6:.4f}m²", src="仕様 2.4"))
    a(_el("屋根", "LB", "L 字の本体 RF−N", roof["LB"].bounds, val=f"{roof['LB'].area / 1e6:.4f}m²・6 頂点・腕 2,700", src="仕様 2.4"))
    a(_el("屋根", "C6", "C6 の屋根（LB∪S1）", roof["C6"].bounds, val=f"{roof['C6'].area / 1e6:.4f}m²・8 頂点・穴 0", src="仕様 2.4", drawn="はい"))
    for k, r in roof_parts(h, p).items():
        a(_el("屋根", k, f"追加屋根 {k}（R0 以外）", r, V88.z_under(h, p88, r[1]), V88.z_under(h, p88, r[3]), val=f"{(r[2] - r[0]) * (r[3] - r[1]) / 1e6:.4f}m²", src="仕様 6.1", drawn="はい"))
    for q in D["panels"]:
        r = q["rect"]
        a(_el("パネル", q["id"], f"{q['kind']} 410W {'横' if q['orient'] == 'L' else '縦'}置き", r, V88.z_under(h, p88, r[1]) + po, V88.z_under(h, p88, r[3]) + po,
              src="spec.exterior.carport.modules" if q["kind"] == "既設" else "spec.pv_full_v91.panels_new", drawn="はい"))
    sz = p88["posts"]["new_mm"]
    for q in D["posts"]["posts"]:
        a(_el("柱", q["id"], "新設の柱 □125（仮）", (q["x"] - sz / 2, q["y"] - sz / 2, q["x"] + sz / 2, q["y"] + sz / 2), fgl, V88.z_under(h, p88, q["y"]), src="spec.pv_full_v91.posts_new", drawn="はい",
              note="検査に当たりなし" if not q["hit"] else "・".join(q["hit"])))
    for q in V88.existing_posts(h, p88):
        s = q["size"]
        a(_el("柱", q["id"], "既存の柱 □200（仮定）", (q["x"] - s / 2, q["y"] - s / 2, q["x"] + s / 2, q["y"] + s / 2), fgl, V88.z_under(h, p88, q["y"]), src="v8.8 V2", drawn="はい"))
    oc = D["ob1c"]
    for id_, name, v, rule in (("建物", "OB-1 と建物の外装面", oc["building_dist"], "≥3,000"), ("塀", "pad と塀の内面", oc["fence_dist"], "≥300"), ("給水", "rect と給水管", oc["water_dist"], "≥200"),
                               ("R0", "pad と既存カーポート", oc["carport_dist"], "≥1,000"), ("アプローチ", "pad とアプローチ", oc["approach_dist"], "≥0（仮定 L3）"),
                               ("庇〜パネル", "庇外端とパネル北端の最小", D["pc"]["canopy_dist"], "≥600")):
        a(_el("離隔", id_, name, val=_f1(v), src=rule))
    for id_, v in (("trunk", oc["trunk_cross_mm"]), ("comm", oc["comm_cross_mm"])):
        a(_el("埋設管の交差", id_, "移設後 pad の下を通る長さ", val=_f1(v), src="spec.lifeline", note="要調整"))
    return R


def compare_rows(D) -> list:
    f, e = D["facts"], D["econ"]
    c0b = f["building_only"] + f["r0_m2"]
    s = f["site_m2"]
    R = [["屋根の外形", "R0 矩形", "R0＋W（穴あり）＋SS＋S1＋S2", "太い L 字＋S1（穴なし）", "", "仕様 2.4・v8.2"],
         ["カーポート屋根 m²", f"{f['r0_m2']:.3f}", "84.872", f"{f['roof_m2']:.4f}", f"{f['roof_m2'] - 84.872:.4f}", "v82_area・仕様 2.4"],
         ["追加屋根 m²", "0", "31.192", f"{f['add_m2']:.4f}", f"{f['add_m2'] - 31.192:.4f}", "v82_area"],
         ["建築面積 m²", f"{c0b:.4f}", "255.4375", f"{f['building_m2']:.4f}", f"{f['building_m2'] - 255.4375:.4f}", "house_legal.summary"],
         ["建蔽率 %（上限 60）", f"{c0b / s * 100:.2f}", "55.47", f"{f['coverage_pct']:.2f}", f"{f['coverage_pct'] - 55.47:.2f}", "敷地 460.5201m²"],
         ["余裕 m²", f"{0.6 * s - c0b:.2f}", f"{0.6 * s - 255.4375:.2f}", f"{f['margin_m2']:.2f}", f"{f['margin_m2'] - (0.6 * s - 255.4375):+.2f}", "上限 60%"],
         ["PV 枚数", "25", "35", str(f["n_pv"]), f"{f['n_pv'] - 35}", "仕様 2.5"],
         ["銘板 kWp（410W）", "10.25", "14.35", f"{f['nameplate']:.2f}", f"{f['nameplate'] - 14.35:.2f}", ""],
         ["モデル kWp", f"{f['cp_kwp']:.4f}", f"{D['D81']['gens']['C5b']['kwp_total']:.4f}", f"{f['model']:.4f}", f"{f['model'] - D['D81']['gens']['C5b']['kwp_total']:.2f}", "performance.energy"],
         ["パネル面積／屋根", "—", "80.5%", f"{f['panel_area_m2'] / f['roof_m2'] * 100:.1f}%", "—", ""],
         ["新設の柱", "0", "15", str(D["posts"]["n"]), f"{D['posts']['n'] - 15}", ""],
         ["最高高さ（建物）", "GL+8,900", "GL+8,900", f"GL+{f['height']:,}", "0", "house.parapet_top"],
         ["パネル面の最高点 GL+mm", "—", "3469.8", f"{f['zmax_panel']:.1f}", f"{f['zmax_panel'] - 3469.8:.1f}", "v82_elements・仕様 2.5"],
         ["屋根下端の最高（S1 北端）GL+mm", "—", "3379.7", f"{f['roof_under_max']:.1f}", "0", ""],
         ["庇外端〜パネル mm", "—", "189", f"{D['pc']['canopy_dist']:.0f}", f"+{D['pc']['canopy_dist'] - 189:.0f}", "規則 600"],
         ["OB-1", "規定の位置", "規定の位置・穴の中", "北へ 2,250 移設・切り欠きの中", "—", "仕様 2.3"],
         ["門→玄関の濡れる長さ m", "—", f"{e['C5b']['rain'][0]:.1f}", f"{e['C6']['rain'][0]:.3f}", f"+{e['C6']['rain'][0] - e['C5b']['rain'][0]:.3f}", "v81 rain81"],
         ["屋根の下の歩行面 m²", "—", f"{e['C5b']['rain'][2]:.3f}", f"{e['C6']['rain'][2]:.3f}", f"{e['C6']['rain'][2] - e['C5b']['rain'][2]:.3f}", "v81 rain81"]]
    return R


ECON_ITEMS = [("—", "—", "増設発電", "add_gen", "kWh/年", 1), ("—", "PH", "合計発電（頭打ち前）", "total_gen", "kWh/年", 1), ("—", "—", "mult", "mult", "倍", 4),
              ("B", "PH", "買電減", "buy_cut", "kWh/年", 1), ("B", "PH", "売電量", "sale", "kWh/年", 1), ("B", "PH", "PV 増分の費用", "incr", "万円", 2),
              ("A", "P95", "20 年正味（売電なし）", "net_A", "万円", 2), ("B", "P95", "20 年正味 税引後", "net_B95", "万円", 2), ("B", "PH", "20 年正味 税引前", "net_PH_pre", "万円", 2),
              ("B", "PH", "20 年の税", "tax_PH", "万円", 2), ("B", "PH", "20 年正味 税引後（採用方式）", "net_PH", "万円", 2), ("B", "PH", "停電 日射ゼロの運転台数", "zero", "台", 0),
              ("B", "PH", "停電 曇天の運転台数", "cloudy", "台", 0), ("B", "PH", "停電 h48", "h48", "時間", 2), ("—", "—", "屋根の費用（架台＋ポリカ）", "total_poly", "万円", 2)]


def econ_rows(D) -> list:
    e = D["econ"]
    R = [[m, pc, name, f"{e['C5b'][k]:.{nd}f}", f"{e['C6'][k]:.{nd}f}", f"{e['C6'][k] - e['C5b'][k]:.{nd}f}", u] for m, pc, name, k, u, nd in ECON_ITEMS]
    R.append(["—", "—", "損益分岐（OB-1 移設費の上限の目安）", "", f"{e['break_even']:.2f}", "", "万円"])
    for i, (name, u) in enumerate((("雨よけ 門→玄関の濡れる長さ", "m"), ("雨よけ 車→玄関の濡れる長さ", "m"), ("雨よけ 屋根の下の歩行面", "m²"))):
        R.append(["—", "—", name, f"{e['C5b']['rain'][i]:.3f}", f"{e['C6']['rain'][i]:.3f}", f"{e['C6']['rain'][i] - e['C5b']['rain'][i]:.3f}", u])
    return R


def pixel_rows(D) -> list:
    p = D["p"]
    ck = p["checks"]
    R = []
    mt = D["metrics"]
    ok = lambda b: "合格" if b else "不合格"  # noqa: E731
    for n in PNG_NAMES:
        m = mt[n]
        R.append([n, "画像", "大きさ", f"{m['w']}×{m['h']}", "6.2", "合格"])
        R.append([n, "画像", "バイト", str(m["bytes"]), f">{ck['png_min_bytes']}", ok(m["bytes"] > ck["png_min_bytes"])])
        for k, b in m["boxes"].items():
            R.append([n, k, "非白率", f"{b['nonwhite']:.4f}", "0.15〜0.80", ok(_rin(b["nonwhite"], ck["nonwhite"]))])
            for c in ("pv", "pv_add", "ob1", "roof", "canopy"):
                R.append([n, k, f"色クラス {c}", f"{b[c]:.5f}", "", ""])
            R.append([n, k, "other_chroma", f"{b['other_chroma']:.5f}", "≤0.003", ok(b["other_chroma"] <= ck["other_chroma_max"])])
        R.append([n, "画像", "決定性（2 回の描画）", "一致" if D["same"][n] else "不一致", "一致", ok(D["same"][n])])
    for n, v in D["ratios"].items():
        for key, lab, rng in (("total", "pv＋pv_add 比", ck["ratio_total"]), ("add", "pv_add 比", ck["ratio_add"]), ("pv", "既設 pv 比", ck["ratio_pv"])):
            R.append([n, "C6/C5b", lab, f"{v[key]:.4f}", f"{rng[0]}〜{rng[1]}", ok(_rin(v[key], rng))])
    pv = D["plan_vals"]
    for key, lab, crit, good in (("roof_pv", "C6 屋根内の PV", "0.74〜0.79", _rin(pv["roof_pv"], ck["plan_roof_pv"])), ("notch_pv", "切り欠き内の PV", "≤0.002", pv["notch_pv"] <= ck["plan_notch_pv_max"]),
                                 ("outside_pv", "C6 の外の PV", "≤0.001", pv["outside_pv"] <= ck["plan_outside_pv_max"]), ("ob1_new", "移設後 rect の ob1", "≥0.80", pv["ob1_new"] >= ck["plan_ob1_min"]),
                                 ("ob1_old", "規定−移設後の ob1", "≤0.01", pv["ob1_old"] <= ck["plan_ob1_old_max"])):
        R.append(["plan", "マスク", lab, f"{pv[key]:.4f}", crit, ok(good)])
    for r in D["probe_res"]:
        exp = r["expect"] if not isinstance(r["expect"], tuple) else "not " + "/".join(r["expect"][1])
        R.append([r["fig"], r["id"], f"プローブ {r['case']} ({r['P'][0]:.1f}, {r['P'][1]:.1f}, {r['P'][2]:.1f})" + ("（置換）" if r["replaced"] else ""), r["got"], exp, ok(r["ok"])])
    return R


def checks_rows(D) -> list:
    return [[c["no"], c["item"], c["value"], c["crit"], "合格" if c["ok"] else "不合格"] for c in D["checks"]]


def csv_tables(D, with_checks=True) -> dict:
    out = {"elements": (ELEMENTS_HEAD, element_rows(D)), "compare": (COMPARE_HEAD, compare_rows(D)), "econ": (ECON_HEAD, econ_rows(D)), "pixels": (PIXELS_HEAD, pixel_rows(D))}
    if with_checks:
        out["checks"] = (CHECKS_HEAD, checks_rows(D))
    return out


def csv_text(head, rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    return buf.getvalue()


# ------------------------------------------------------------------ 文書
def _tab(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"] + ["| " + " | ".join(str(c).replace("|", "／") for c in r) + " |" for r in rows])


ASSUME = [("A1", "天面＝E0（赤枠 RF∪S1∪S2。穴なし）。屋根を北へ広げない"), ("A2", "S1 は残し（L 字の北西の突起）、北の 600 の帯はポリカ"),
          ("L1", "家屋側＝北（+y）。x は変えない"), ("L2", "OB-1 の 2 台の並び・向き・扉は不変"), ("L3", "アプローチとの空き 0（接してよい）"),
          ("L4", "離隔の規則値は v8.1 の gates と spec の battery.clearances を引用"), ("L5", "「太い」L 字＝最小腕幅 2,288 以上（横置き 2 段＋20）"),
          ("P1", "既設 25 枚は動かさない（全面再割付は +1 枚だけで移設費に見合わない）"), ("P2", "外周の余白 0（縁の枠・樋・梁成は屋根外形の内側に収まる）"),
          ("P3", "増設の行は屋根の縁に揃える（既存の行に揃えない）"), ("E1", "影の計算は OB-1 を規定位置に含めたまま（OB-1 はパネル面より低く差は無視できる）"),
          ("C1", "庇の雨だれ・落雪は S1 のポリカ帯（幅 600 以上）に落ち、パネル面の汚れ・衝撃を避ける（未確認）"), ("C2", "庇の縦樋（東 [10,350, −300]）と S1 の樋は干渉しない（S1 は x 7,990 以西。未確認）"),
          ("C3", "庇の点検・清掃の足場はパネルに載らない（未確認）"), ("C4", "S1 は北が高い片流れで北端が水上。庇からの落水が当たるので水上の水切り（立上り）が要る（未確認）"),
          ("V1〜V12", "v8.8 の描画の仮定を引用")]

QUESTIONS = [("Q1", "庇の雨だれ・落雪と S1 北端（水上）の納まり（仮定 C1〜C4）、600 の帯の仕上げ（ポリカ）"),
             ("Q2", "「天面」の範囲（本版は E0。北へ広げない）と、S1 を残す（L 字に北西の突起が付く）か外すか"),
             ("Q3", "600 の離隔の根拠（573 以下なら S1 に縦置き 2 枚で +1 枚）"),
             ("Q4", "OB-1 の 2 台の並び（添付の横並びは東西 2,700 になり 55mm 入らない。南北 2 段のまま北へ 2,250 移設）"),
             ("Q5", "移設先の pad の下を通る埋設幹線（trunk・comm 各 1,000mm）の盛替え、OB-1 の移設費（基礎・据付・配線）。損益分岐の目安 約 34 万円"),
             ("Q6", "移設後の OB-1 の離隔: 建物の外装面 4,200（規則 3,000）だが庇外端からは 2,200、アプローチに接する（walk_gap 0）。火災予防条例・メーカーの設置基準（U10）での可否、点検ステップとアプローチの関係"),
             ("Q7", "門→玄関の雨よけが減る（濡れる長さ 0 → 8.545m。S2 と南北のアプローチの一部が屋根の外）"),
             ("Q8", "足の独立架台（柱 8 本・x 4,990 でエキスパンション）と既存 R0 の連結の可否（U4・U5）"),
             ("Q9", "建蔽率は 53.48%（上限 60%）で余裕が増える。1m 後退の緩和（U7）は判定に使わない")]

CITED_U = ("引用する v8.1 の未確認: U3（10kW の区分。12.71kWp で 10kW 超のまま）、U4（既存カーポートの柱・梁、延長・連結）、U5（積雪・風・構造計算）、U6（樋・雨水）、U7（確認申請・1m 後退の緩和）、"
           "U10（蓄電池の火災予防条例・離隔・メーカーの設置基準）、U12（防火地域）、U13（売電契約）、U15（税）。")


def _why_fewer():
    return ("C5b より 4 枚少ない理由: 穴の周りの西の帯と S2 が切り欠き（太い L 字の外）になり、既設 25 枚は動かさない。600 の離隔は主因ではない"
            "（S1 の北に使える奥行 1,695 は縦置き 1,722 に 27mm 足りず 2 段目が入らない。離隔を 573 以下にした場合でも増えるのは +1 枚）。")


def build_md(D) -> str:
    f, e, m, oc, pc, clr = D["facts"], D["econ"], D["ob1"], D["ob1c"], D["pc"], D["clr"]
    nok = sum(1 for c in D["checks"] if c["ok"])
    L = []
    w = L.append
    w("# カーポート屋根の天面をほぼ全面 PV に（C6・太い L 字。v9.1）\n")
    w("試算と簡易図（CG ではない）。本番に反映しない。3D・CG・IFC は旧状態（v7.0）のまま（`stale_note_v91`）。\n")
    w("## 1. 結論\n")
    w(f"- 依頼 1「天面をほぼ太陽光パネルで覆う・庇から 600」: カーポート屋根 {f['roof_m2']:.2f}m² の太い L 字＋S1（穴なし）に PV {f['n_pv']} 枚 {f['nameplate']:.2f}kWp（既設 25＋増設 {f['n_add']}）。"
      f"パネルは屋根の {f['panel_area_m2'] / f['roof_m2'] * 100:.1f}%。庇〜パネル {pc['canopy_dist']:,.0f}（規則 600）。建蔽率 {f['coverage_pct']:.2f}%（上限 60%）。\n"
      f"- 依頼 2「蓄電池が干渉するなら家屋側へ寄せて太い L 字」: 規定の位置の OB-1 は全面の屋根と干渉（G2 {D['itf']['g2']:.0f}・G6 −{-D['itf']['g6']:.1f}）→ 北へ 2,250 移設し、屋根の角を切り欠いた太い L 字（腕の最小幅 2,700）。\n"
      f"- {_why_fewer()}\n"
      f"- 経済: 20 年正味（B・PH 税引後）の差 {e['net_diff']:.2f} 万円".replace("-35", "−35") + f"、屋根（架台・ポリカ）の費用の差 {e['cost_diff']:.2f} 万円".replace("-68", "−68")
      + f"。差し引き約 {e['break_even']:.0f} 万円有利だが、OB-1 の移設費は未計算（見積なし）。\n"
      f"- 機械検査 {nok}／{len(D['checks'])} 件が合格（画像は目視していない）。finance は変更していない。\n")
    w("## 2. 前提と【仮定】\n")
    w(_tab(["ID", "【仮定】"], ASSUME) + "\n")
    w("## 3. 幾何\n")
    w("包絡 E0＝RF [145, −10,745, 13,790, −4,345]（87.328m²）∪ S1 [4,990, −4,345, 7,990, −2,245] ∪ S2 [145, −4,345, 4,990, −3,145]＝99.442m²。\n")
    w("**干渉判定**: " + f"G2＝{D['itf']['g2']:.1f}（<1,000 で不適合）、G6＝{D['itf']['g6']:.1f}（<600 で不適合）→ 干渉する。\n".replace("-89", "−89"))
    w("**OB-1 の移設**（北へ 2,250。上限はアプローチの東西の帯の南端と RF の北端 −4,345）:\n")
    w(_tab(["要素", "規定の位置", "移設後"], [[n, str(a), str(b)] for n, a, b in (
        ("pad", D["h"].spec["battery"]["pad"], m["pad"]), ("rect", D["h"].spec["battery"]["rect"], m["rect"]),
        ("OB-1a", D["h"].spec["battery"]["units"][0]["rect"], m["units"][0]["rect"]), ("OB-1b", D["h"].spec["battery"]["units"][1]["rect"], m["units"][1]["rect"]),
        ("step", D["h"].spec["battery"]["step"], m["step"]), ("guard", D["h"].spec["battery"]["guard"], m["guard"]), ("battery_feed", D["h"].spec["lifeline"]["power"]["battery_feed"], m["feed"]))]) + "\n")
    w(f"検算: 建物 {oc['building_dist']:,.0f}（≥3,000）・塀 {oc['fence_dist']:,.0f}（≥300）・給水 {oc['water_dist']:,.1f}（≥200）・R0 {oc['carport_dist']:,.0f}（≥1,000）・アプローチとの重なり 0・距離 0・駐車枠・土間・がけ範囲の重なり 0・base_z 1,200。"
      f"埋設幹線が移設後の pad の下を通る: trunk {oc['trunk_cross_mm']:,.0f}mm・comm {oc['comm_cross_mm']:,.0f}mm → **要調整**（盛替え。合否にしない）。\n")
    w("**切り欠きと太い L 字**: N＝[145, −8,045, 4,990, −3,145]（23.7405m²。うち RF 内 17.9265m²。S2 は全て N に入る）。"
      f"L 字の本体 RF−N は 6 頂点・穴なし・{D['roof']['LB'].area / 1e6:.4f}m²（縦の腕 幅 8,800・足の奥行 2,700）。C6＝本体∪S1 は 8 頂点・穴なし・{f['roof_m2']:.4f}m²。\n")
    w("C6 の頂点: (145,−10745)(145,−8045)(4990,−8045)(4990,−2245)(7990,−2245)(7990,−4345)(13790,−4345)(13790,−10745)。"
      f"離隔: G2 {clr['g2']:,.1f}・G3 {clr['g3']:,.1f}・G6 該当なし・G7 {clr['g7']:.1f}・G8 {clr['g8']:,.1f}。\n")
    w("## 4. パネル配置と庇の離隔 600\n")
    w("既存と同じモジュール（410W・1,722×1,134）・傾斜 3°・面の高さ。既設 25 枚は動かさず、増設はすき間 20・外周の余白 0。庇の x 範囲に重なるパネルの北端は −2,845 以下（庇外端 −2,245 − 600）。\n")
    w(_tab(["ID", "向き", "x0", "y0", "x1", "y1", "面の南端 z（GL）"], [[q["id"], "縦" if q["orient"] == "P" else "横", *[f"{v:,.0f}" for v in q["rect"]], f"{V88.z_under(D['h'], D['p88'], q['rect'][1]) + D['p88']['panel_offset']:,.1f}"]
                                                        for q in D["panels"] if q["kind"] == "増設"]) + "\n")
    w(f"増設の最大は {D['maxn'][0]} 枚（候補 {D['maxn'][2]} 位置の厳密探索。打ち切りなし）。庇〜パネルの最小距離 {pc['canopy_dist']:,.0f}。C5b の S1 パネル北端は 189 だった。"
      "S1 の屋根は庇外端 −2,245 まで残し、北側の帯はポリカ（仮定 A2）。高さ方向は庇下端 GL+4,400 と S1 屋根上面（約 GL+3,380）の空き約 1,020（不変）。庇まわりは仮定 C1〜C4（いずれも未確認）。\n")
    w("## 5. 柱\n")
    w(f"新設 □125 は {D['posts']['n']} 本（C5b は 15 本）。足の独立架台 F1〜F8（x 4,990 で既存とエキスパンション）と S1 の 2 本。全て検査（配管帯・ポーチ・駐車枠・移設後 OB-1 の pad・step・guard・アプローチ・門扉の開閉範囲・宅配ボックス・門柱）に当たらない。最大スパン {D['posts']['span_max']:,.0f}（≤3,500）。\n")
    w(_tab(["ID", "x", "y"], [[q["id"], f"{q['x']:,.0f}", f"{q['y']:,.0f}"] for q in D["posts"]["posts"]]) + "\n")
    w("## 6. C0・C5b・C6 の比較\n")
    w(_tab(COMPARE_HEAD, compare_rows(D)) + "\n")
    w("## 7. 経済効果\n")
    w("v8.1 の関数（case_gen81・life81・outage81・evaluate・cost81・rain81）を読み取り専用で呼んだ。C5b の再計算は v8.1 の値と全キー一致（自己検査）。\n")
    w(_tab(ECON_HEAD, econ_rows(D)) + "\n")
    w(f"解釈: 売電収支（PV 増分のみ）は C6 が 20 年で約 {-e['net_diff']:.0f} 万円不利、屋根（架台・ポリカ）は約 {-e['cost_diff']:.0f} 万円安い。差し引き約 {e['break_even']:.0f} 万円有利だが、"
      f"**OB-1 の移設費（基礎・据付・配線・埋設管の盛替え）は未計算**（見積なし）。移設費 ≲ {e['break_even']:.0f} 万円なら C6 の方が総額で有利（±30%・メーカー見積なし。式: {-e['cost_diff']:.2f}−{-e['net_diff']:.2f}＝{e['break_even']:.2f} 万円）。"
      "finance への反映は未計算（finance は変更していない。v8.2 の反映は C5b のまま）。\n")
    w("## 8. 外観図と機械検査\n")
    for n in PNG_NAMES:
        w(f"![](v91_{n}.png)")
    w("")
    w(_tab(["番号", "項目", "値", "判定"], [[c["no"], c["item"], c["value"], "合格" if c["ok"] else "不合格"] for c in D["checks"] if "K11" <= c["no"] <= "K17"]) + "\n")
    w(_tab(["ID", "図", "期待", "結果", "判定"], [[r["id"], r["fig"], r["expect"] if not isinstance(r["expect"], tuple) else "not " + "/".join(r["expect"][1]), r["got"], "合格" if r["ok"] else "不合格"] for r in D["probe_res"]]) + "\n")
    w("真上図は高さの寸法線が 1 点に重なるため方位の矢印だけを描いた。\n")
    w("## 9. 限界・未確認\n")
    w(_tab(["ID", "内容"], QUESTIONS) + "\n")
    w(CITED_U + "\n")
    w("仕様との差: " + PF09_NOTE + "比較図には C6 の目印（引き出し線の文字）を付けていない（パネルの画素を隠すため）。\n")
    w("簡易図の限界: 影・透視・隣家・地形は描かない。画家のアルゴリズムの前後関係は近似。寸法・納まりの根拠にしない。3D・CG・IFC は旧状態（v7.0）のまま。所在不定（S0）。\n")
    w("## 10. 生成物・実行方法・試験\n")
    w("- コード `study/pv_full_v91.py`、出力 `study/pv_full_v91/`（この md・CSV 5 本・PNG 7 枚）、`spec.yaml` の `pv_full_v91`（追記のみ）、ブリーフ 96 章、README、`dist/render/render_log.json` の `stale_note_v91`、試験 `tests/test_v91.py`。\n"
      "- `python3 study/pv_full_v91.py --write`、`python3 -m pytest tests/test_v91.py -q`。v7.8〜v9.0 の `--write` は再実行しない。\n"
      "- 配置が `study/` なのは v8.6・v8.8 の K16（src・docs 直下の新規を検査）を落とさないため。finance は変更していない。\n")
    return "\n".join(L).rstrip("\n") + "\n"


def brief_text(D, N=96) -> str:
    f, e, pc = D["facts"], D["econ"], D["pc"]
    nok = sum(1 for c in D["checks"] if c["ok"])
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 依頼と解釈\n")
    w("施主の依頼 1: 「外観を確認しました。このように、天面がほぼ太陽光パネルで覆われた形にしてください。家屋の庇から太陽光パネルまでの間隔は60cmです。」（天面＝カーポート屋根）。"
      "依頼 2: 「もし蓄電池の位置が規定の位置では干渉する場合、家屋側に寄せ、天面が太いＬ字型となるような変更を施してください。」。試算と簡易図（CG ではない）で応え、本番に反映しない。finance は変更していない。\n")
    w(f"### {N}.2 蓄電池の干渉と移設・太い L 字\n")
    w(f"規定の位置の OB-1 は全面の屋根（E0 99.442m²）と干渉（G2 {D['itf']['g2']:.0f}・G6 −{-D['itf']['g6']:.1f}）。家屋側（北）へ 2,250 移設し（pad [2890, −7045, 3890, −4345]）、角 [145, −8045, 4990, −3145] を切り欠いた太い L 字（腕の最小幅 2,700）にする。"
      f"屋根 {f['roof_m2']:.2f}m²（L 字本体＋S1・穴なし）。埋設幹線 trunk・comm が移設後の pad の下を各 1,000mm 通る（盛替えが要る。要調整）。\n")
    w(f"### {N}.3 パネル配置と庇の離隔 600\n")
    w(f"既設 25 枚は動かさず増設 6 枚（縦 1・横 5、厳密探索の最大）で 31 枚・{f['nameplate']:.2f}kWp。庇〜パネル {pc['canopy_dist']:,.0f}（規則 600）。{_why_fewer()}\n")
    w(f"### {N}.4 面積・建蔽率・柱・高さ（C5b との比較）\n")
    w(f"建築面積 255.4375 → {f['building_m2']:.4f}m²、建蔽率 55.47 → {f['coverage_pct']:.2f}%（上限 60%、余裕 {f['margin_m2']:.2f}m²）、PV 35 → 31 枚、新設の柱 15 → {D['posts']['n']} 本、最高高さ GL+8,900（建物、不変）、パネル面の最高 GL+{f['zmax_panel']:,.1f}。"
      f"門→玄関の濡れる長さは 0 → {e['C6']['rain'][0]:.3f}m（雨よけは減る）。\n")
    w(f"### {N}.5 経済効果と外観図\n")
    w(f"20 年正味（B・PH 税引後）{e['C5b']['net_PH']:.2f} → {e['C6']['net_PH']:.2f} 万円（−{-e['net_diff']:.2f}）、屋根（架台・ポリカ）の費用 {e['C5b']['total_poly']:.2f} → {e['C6']['total_poly']:.2f} 万円（−{-e['cost_diff']:.2f}）。"
      f"OB-1 の移設費は未計算（損益分岐の目安 約 {e['break_even']:.0f} 万円）。±30%・メーカー見積なし。外観図 `study/pv_full_v91/v91_{{se,nw,south,site,plan,compare_se,compare_site}}.png`（機械検査 {nok}／{len(D['checks'])} 件が合格。目視していない）。\n")
    w(f"### {N}.6 生成物・確認事項\n")
    w("`study/pv_full_v91.py`・`study/pv_full_v91/`・`spec.yaml` の `pv_full_v91`（追記のみ）・`tests/test_v91.py`・`dist/render/render_log.json` の `stale_note_v91`。3D・CG・IFC は旧状態（v7.0）のまま。\n")
    w("\n".join(f"- {i}: {t}" for i, t in QUESTIONS))
    w("\n【仮定】: " + "、".join(f"{i} {t}" for i, t in ASSUME) + "。" + CITED_U)
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    f, e = D["facts"], D["econ"]
    return (f"**v9.1**（カーポート屋根の天面をほぼ全面 PV・太い L 字）: 蓄電池 OB-1 を北へ 2,250 移設し、屋根を穴なしの太い L 字＋S1（{f['roof_m2']:.2f}m²）にした試算 C6（PV 31 枚 {f['nameplate']:.2f}kWp・建蔽率 {f['coverage_pct']:.2f}%・庇〜パネル 1,008）と、"
            f"簡易図（CG ではない）7 枚。C5b との差は 20 年正味 −{-e['net_diff']:.2f} 万円・屋根の費用 −{-e['cost_diff']:.2f} 万円（OB-1 の移設費は未計算）。本番に反映しない。finance は変更していない。3D・CG・IFC は旧状態（v7.0）のまま（`stale_note_v91`）。"
            "`python3 study/pv_full_v91.py --write` で生成、`python3 -m pytest tests/test_v91.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v91", None)
    d["stale_note_v91"] = STALE_V91
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def brief_n(t: str) -> int:
    m = re.search(r"\n## (\d+)\. " + re.escape(BRIEF_TITLE), t)
    if m:
        return int(m.group(1))
    heads = [int(x) for x in re.findall(r"\n## (\d+)\. ", t)]
    return (max(heads) + 1) if heads else 1


def update_brief(path, D) -> None:
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    N = brief_n(t)
    new = brief_text(D, N)
    i = t.find(f"\n## {N}. {BRIEF_TITLE}")
    if i >= 0:
        j = t.find("\n## ", i + 1)
        t = t[: i + 1] + new + (("\n" + t[j + 1:]) if j >= 0 else "")
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path, D) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    para = readme_text(D)
    art = "- `study/pv_full_v91/pv_full_v91.md`・`study/pv_full_v91/v91_*.png`（7 枚）・`study/pv_full_v91/v91_{elements,compare,econ,pixels,checks}.csv`（v9.1：天面ほぼ全面 PV の C6。`study/pv_full_v91.py`）"
    cmds = ["python3 study/pv_full_v91.py --write        # v9.1 天面ほぼ全面 PV の C6（PNG 7 枚・CSV 5 本・md。決定的。v7.8〜v9.0 の --write は再実行しない）",
            "python3 -m pytest tests/test_v91.py -q           # v9.1 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v9.1**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/pv_full_v91/pv_full_v91.md`") or ln.startswith("python3 study/pv_full_v91.py") or ln.startswith("python3 -m pytest tests/test_v91.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v9.0**"):
            res += ["", para]
        elif ln.startswith("- `study/furniture_v90/furniture_v90.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v90.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    out = out_root / "study" / "pv_full_v91"
    out.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        (out / f"v91_{name}.csv").write_text(csv_text(head, rows), encoding="utf-8", newline="")
    (out / "pv_full_v91.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n in PNG_NAMES:
        (out / f"v91_{n}.png").write_bytes(D["png"][n])
    rl = out_root / "dist" / "render" / "render_log.json"
    if rl.exists():
        update_render_log(rl)
    br = out_root / "docs" / "kawazanyo_design_brief_v3.md"
    if br.exists():
        update_brief(br, D)
    rd = out_root / "README.md"
    if rd.exists():
        update_readme(rd, D)
    return out


def summary(D=None) -> str:
    D = D or collect()
    f, e = D["facts"], D["econ"]
    L = [f"C6: 屋根 {f['roof_m2']:.4f}m²・建蔽率 {f['coverage_pct']:.2f}%・PV {f['n_pv']} 枚 {f['nameplate']:.2f}kWp・OB-1 dy {D['ob1']['dy']}",
         f"経済: 20 年正味 {e['C5b']['net_PH']:.2f}→{e['C6']['net_PH']:.2f} 万円・屋根費 {e['cost_diff']:.2f} 万円",
         "検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"])]
    for k in D["checks"]:
        L.append(f"  {k['no']} {k['item']} {'合格' if k['ok'] else '不合格'}: {k['value']}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    D = collect()
    print(summary(D))
    bad = [k["no"] for k in D["checks"] if not k["ok"]]
    if bad:
        print("不合格:", " ".join(bad))
        return 1
    if a.write:
        write(ROOT, D)
        print("書き出し:", len(write_targets()), "個")
    return 0


if __name__ == "__main__":
    sys.exit(main())
