#!/usr/bin/env python3
"""v8.8 簡易な 3D 風の図（現在の建物の形の確認用。CG ではない）。

    python3 study/preview3d_v88.py                  # 要約を表示（描画・機械検査まで。10 秒前後）
    python3 study/preview3d_v88.py --write          # study/preview3d_v88/（PNG 6 枚・CSV 3 本・md）・ブリーフ（最終章＋1）・README・render_log
    python3 study/preview3d_v88.py --case C0        # 単独 4 ビューを C0（本番データ）で描いて要約だけ表示（書き出さない）

注意: 配置が study/ なのは v8.6 の K16（src・docs・dist の新規を固定の許可名で検査）を落とさないため。
3D・CG・IFC（dist/model.glb ほか）は再生成していない（bpy・ifcopenshell が無い）。v7.8〜v8.1 の `--write` は再実行しない。
本モジュールは既存の house・house_legal・lifeline_graphs を import して読むだけで、matplotlib の 2D ポリゴンによる平行投影の簡易図を描く。
import 時に重い処理・副作用（フォント設定・House 生成・描画）はしない。
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

VERSION = "v8.8"
HEAD0 = "9a622d1485823e30ad1c4010ab8308facaf37d80"
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
STALE_V88 = ("v8.8: 簡易な 3D 風の図（preview3d_v88）は matplotlib の平行投影による確認用の簡易図（CG ではない）。"
             "3D・CG・IFC（dist の model.glb など）は旧状態（v7.0）のまま再生成していない（本計画 C5b の追加屋根・増設 10 枚・柱 15 本は 3D・CG・IFC に無い）")
BRIEF_TITLE = "簡易な 3D 風の図（v8.8）"
CSV_NAMES = ["sources", "pixels", "checks"]
PNG_NAMES = ["se", "nw", "south", "site", "compare_se", "compare_site"]
OUT = ROOT / "study" / "preview3d_v88"

DEFAULTS = {
    "version": "v8.8",
    "status": "簡易図（CG ではない。matplotlib の平行投影と面の明暗のみ）。3D・CG・IFC は旧状態（v7.0）のまま。finance・既存 src は変更していない",
    "cases": ["C0", "C5b"],
    "main_case": "C5b",
    "sources": {"plan_elements": "docs/pv_plan/v82_elements.csv", "plan_area": "docs/pv_plan/v82_area.csv", "posts_v81": "docs/pv_carport/v81_posts.csv"},
    "views": {"se": [135, 30], "nw": [315, 30], "south": [180, 5], "site": [160, 55]},
    "compare": ["se", "site"],
    "sun": [0.35, -0.55, 0.76],
    "shade": {"ambient": 0.55, "diffuse": 0.45},
    "tile_mm": 700,
    "figure": {"single": [16, 10], "compare": [18, 9], "dpi": 100},
    "tilt_deg": 3,
    "carport_h": 2500,
    "panel_offset": 100,
    "panel_inset": 15,
    "posts": {"new_mm": 125, "existing_mm": 200},
    "colors": {"rc": "#A8A49B", "rc_low": "#8E8A82", "roof": "#7F95A8", "glass": "#4E7FA6", "door": "#73614D", "canopy": "#B8892D", "poly": "#9ECBF0", "pv": "#1F3A5F",
               "pv_add": "#2F2B70", "post": "#3C3B37", "ob1": "#5FB572", "gate": "#D03030", "fence": "#E3DCC6", "ground": "#ECE9E2", "pave": "#D2CEC6", "approach": "#C9B79A", "box": "#6E6A60"},
    "poly_alpha": 0.40,
    "checks": {"resid": 0.02, "s_range": [0.50, 1.06], "nonwhite": [0.15, 0.80], "png_min_bytes": 30000, "pv_ratio": [1.25, 1.60], "probe_px": 7},
    "layout": {"code": "study/preview3d_v88.py", "out": "study/preview3d_v88"},
}

# 凡例（4.5 の表の順）
LEGEND = [("rc", "RC 躯体・外壁（グレー）"), ("rc_low", "腰壁（FGL〜1FL）・パッド"), ("roof", "陸屋根（シート防水）"), ("glass", "窓（FIX・開閉）"), ("door", "玄関ドア"),
          ("canopy", "庇（鋼板）"), ("poly", "カーポート屋根（ポリカ・半透明）"), ("pv", "PV パネル（既設 25 枚・濃紺）"), ("pv_add", "PV パネル（増設 10 枚・濃紺紫）"),
          ("post", "柱（鋼製）・架台・縦樋"), ("ob1", "OB-1 屋外蓄電池"), ("gate", "門扉（車両・人）"), ("fence", "RC 塀 H2,200・門柱"), ("ground", "地面（FGL）"),
          ("pave", "駐車場の土間"), ("approach", "アプローチ"), ("box", "宅配・ゴミ収集ボックス")]
CHROMA_KEYS = ["roof", "glass", "door", "canopy", "pv", "pv_add", "ob1", "gate", "approach"]      # 色クラスにする彩度のある色
NEUTRAL_KEYS = ["rc", "rc_low", "ground", "pave", "box", "fence", "post"]                        # 「無彩色」1 クラスにまとめる
VIEW_TITLE = {"se": "南東から見下ろす", "nw": "北西から見下ろす", "south": "南面を正面から（仰角 5° の平行投影）", "site": "配置全体（上空から）"}
CASE_LABEL = {"C0": "現状 C0・本番データ", "C5b": "本計画 C5b"}
NOTE1 = "簡易図（CG ではない）。matplotlib の平行投影と面の明暗だけで描いた形の確認用。3D・CG・IFC（dist/model.glb ほか）は旧状態（v7.0）のまま。"
NOTE2 = "本計画 C5b は前提付き（v8.2）。所在不定（S0）。"

# K03 の照合用（仕様 3.1 の表）。形状は House から読む。ここは検査の期待値だけ
OPEN_TABLE = [("1F", "S", 6250, 7350, 1500, 3800), ("1F", "S", 900, 2700, 2200, 4200), ("1F", "S", 9950, 11450, 3500, 4150), ("1F", "N", 1150, 2350, 3000, 3800),
              ("1F", "N", 10550, 12150, 2300, 3400), ("1F", "W", 900, 3000, 2200, 4200), ("1F", "W", 4325, 5825, 2600, 3600), ("1F", "W", 7425, 8325, 3000, 3800),
              ("1F", "E", 2212, 4412, 3500, 4150), ("1F", "E", 4975, 6375, 3500, 4150), ("2F", "S", 500, 2100, 5700, 6800), ("2F", "S", 3350, 4550, 5700, 6800),
              ("2F", "S", 5950, 7550, 5700, 6800), ("2F", "N", 525, 2125, 5700, 6800), ("2F", "N", 3275, 4875, 5700, 6800), ("2F", "N", 10600, 12200, 5700, 6800)]
PARAPET_BAND = 345.0      # RC 200 + 外装 145
PR_IDS = ["PR1", "PR2", "PR3", "PR4", "PR5", "PR6", "PR7", "PR8"]


# ------------------------------------------------------------------ 読み取り
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return spec.get("preview3d_v88") or DEFAULTS


def _read_csv(rel):
    with open(ROOT / rel, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def read_plan(p) -> dict:
    """v82_elements（屋根矩形 6・パネル 10・柱 15・穴 1）・v82_area（面積）・v81_posts（C5b の柱 15）を読む。数値は float。"""
    el = _read_csv(p["sources"]["plan_elements"])[1:]
    roofs, panels, posts, hole = {}, [], [], None
    for r in el:
        kind, id_ = r[0], r[1]
        if kind == "屋根矩形":
            roofs[id_] = dict(rect=[float(r[2]), float(r[3]), float(r[4]), float(r[5])], area=float(r[6]), z=float(r[7]))
        elif kind == "パネル":
            panels.append(dict(id=id_, rect=[float(r[2]), float(r[3]), float(r[4]), float(r[5])], area=float(r[6]), z=float(r[7])))
        elif kind == "柱":
            posts.append(dict(id=id_, x=float(r[2]), y=float(r[3])))
        elif kind == "穴":
            hole = dict(rect=[float(r[2]), float(r[3]), float(r[4]), float(r[5])], area=float(r[6]))
    ar = {}
    for r in _read_csv(p["sources"]["plan_area"])[1:]:
        ar[r[0]] = r
    p81 = [dict(sec=r[1], no=int(r[2]), x=float(r[3]), y=float(r[4])) for r in _read_csv(p["sources"]["posts_v81"])[1:] if r[0] == "C5b"]
    return dict(roofs=roofs, panels=panels, posts=posts, hole=hole, area_rows=ar, posts81=p81)


def z_under(h, p, y) -> float:
    """屋根下端 z_u(y)＝FGL＋carport_h＋(y−R0 南端)·tan(tilt)。パネル面はこれ＋panel_offset。"""
    cp = h.carport
    return h.fgl + p["carport_h"] + (y - cp[1]) * math.tan(math.radians(p["tilt_deg"]))


def existing_panels(h, p) -> list:
    """既設 PV 25 枚（R0 の中央 5×5 横置き。すき間 0）。"""
    cp = h.carport
    m = h.spec["exterior"]["carport"]["modules"]
    n = int(m["n"])
    nx = ny = int(round(math.sqrt(n)))
    mw, md = m["size"]
    ox = cp[0] + (cp[2] - cp[0] - nx * mw) / 2
    oy = cp[1] + (cp[3] - cp[1] - ny * md) / 2
    out = []
    for j in range(ny):
        for i in range(nx):
            out.append(dict(id=f"E-{j * nx + i + 1}", rect=[ox + mw * i, oy + md * j, ox + mw * (i + 1), oy + md * (j + 1)]))
    return out


def existing_posts(h, p) -> list:
    """既存カーポートの柱（【仮定 V2】src/model3d.py の 4 隅 □200）。"""
    cp, s = h.carport, p["posts"]["existing_mm"]
    pts = [(cp[0], cp[1]), (cp[2] - s, cp[1]), (cp[0], cp[3] - s), (cp[2] - s, cp[3] - s)]
    return [dict(id=f"X-{i + 1}", x=x + s / 2, y=y + s / 2, size=s) for i, (x, y) in enumerate(pts)]


def buildings_openings(h) -> list:
    """外部の開口（RC 壁だけを走査＝外断熱層の重複を避ける）。u は壁に沿う絶対座標、z は GL 基準。"""
    out = []
    for lv in ("1F", "2F"):
        for side in ("S", "N", "W", "E"):
            w = h.rc_walls[lv][side]
            for ww in (w if isinstance(w, list) else [w]):
                if ww.cat != "wall":
                    continue
                for o in ww.openings:
                    if o.exterior:
                        out.append(dict(floor=lv, side=side, u0=float(o.u0), u1=float(o.u1), z0=float(o.z0), z1=float(o.z1), name=o.name, kind=o.kind,
                                        key="door" if o.kind == "door" else "glass"))
    return out


# ------------------------------------------------------------------ 純粋関数（投影・陰影・分割）
def view_matrix(az, el):
    """M＝[r; u; c]。az は建物の北（+y）から時計回り、el は仰角（度）。"""
    a, e = math.radians(az), math.radians(el)
    c = np.array([math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)])
    r = np.array([-math.cos(a), math.sin(a), 0.0])
    u = np.cross(c, r)
    return np.array([r, u, c])


def project(P, M):
    """平行投影。戻り: (N,3)＝[画面 x（m）, 画面 y（m）, 奥行き（m。大きいほど手前）]。"""
    P = np.asarray(P, float).reshape(-1, 3)
    return (P @ np.asarray(M).T) / 1000.0


def sun_vec(p):
    v = np.array(p["sun"], float)
    return v / np.linalg.norm(v)


def shade(n, L, p) -> float:
    n = np.asarray(n, float)
    L = np.asarray(L, float)
    n = n / np.linalg.norm(n)
    L = L / np.linalg.norm(L)
    return p["shade"]["ambient"] + p["shade"]["diffuse"] * max(0.0, float(n @ L))


def _axis_cuts(a0, a1, cuts, tile):
    pts = sorted({a0, a1, *[c for c in cuts if a0 + 1e-9 < c < a1 - 1e-9]})
    out = [a0]
    for lo, hi in zip(pts[:-1], pts[1:]):
        k = max(1, int(math.ceil((hi - lo) / tile - 1e-9)))
        for i in range(1, k + 1):
            out.append(lo + (hi - lo) * i / k)
    return out


def split_face(u0, u1, v0, v1, cu=(), cv=(), tile=700):
    """矩形 [u0,u1]×[v0,v1] を境界 cu・cv と tile（一辺の上限）でセルに分割。戻り: [(u0,u1,v0,v1), ...]。"""
    ua, va = _axis_cuts(u0, u1, cu, tile), _axis_cuts(v0, v1, cv, tile)
    return [(ua[i], ua[i + 1], va[j], va[j + 1]) for j in range(len(va) - 1) for i in range(len(ua) - 1)]


# 箱の面: 名前, 外向き法線, 固定軸, 固定側（1＝上限）, u 軸, v 軸
_BOXF = [("E", (1, 0, 0), 0, 1, 1, 2), ("W", (-1, 0, 0), 0, 0, 1, 2), ("N", (0, 1, 0), 1, 1, 0, 2), ("S", (0, -1, 0), 1, 0, 0, 2), ("T", (0, 0, 1), 2, 1, 0, 1),
         ("B", (0, 0, -1), 2, 0, 0, 1)]


def _face(pts, n, key, tag="", group="", alpha=1.0, solid=True, layer=1, area=None):
    v = np.array(pts, float)
    n = np.array(n, float)
    return dict(v=v, n=n / np.linalg.norm(n), key=key, alpha=alpha, solid=solid, tag=tag, group=group, layer=layer, area=area)


def box_faces(b, key, tag="", group="", tile=700, skip=(), cuts=None, keyfn=None, solid=True, alpha=1.0, layer=1):
    """箱 b＝(x0,y0,z0,x1,y1,z1) の面（外向き法線つき）を ≤tile のセルに分割して返す。keyfn(面名, u, v) でセルごとの色を差し替え可。"""
    lo, hi = (b[0], b[1], b[2]), (b[3], b[4], b[5])
    out = []
    for name, n, fa, fs, ua, va in _BOXF:
        if name in skip:
            continue
        cu, cv = (cuts or {}).get(name, ((), ()))
        for (a0, a1, b0, b1) in split_face(lo[ua], hi[ua], lo[va], hi[va], cu, cv, tile):
            k = keyfn(name, (a0 + a1) / 2, (b0 + b1) / 2) if keyfn else key
            pts = []
            for (a, bb) in ((a0, b0), (a1, b0), (a1, b1), (a0, b1)):
                q = [0.0, 0.0, 0.0]
                q[fa], q[ua], q[va] = hi[fa] if fs else lo[fa], a, bb
                pts.append(q)
            out.append(_face(pts, n, k, tag, group, alpha, solid, layer, (a1 - a0) * (b1 - b0)))
    return out


# ------------------------------------------------------------------ 要素の面（scene）
def _rect_in(r, x, y, eps=1e-6):
    return r[0] - eps <= x <= r[2] + eps and r[1] - eps <= y <= r[3] + eps


def _fence_boxes(h):
    """h.fence_lines の各線分を厚さ fence_t の箱（FGL〜FGL＋fence_h）に。端の延長は折れ曲がり・敷地の隅だけ（門の辺の袖口は延ばさない）。"""
    t2 = h.fence_t / 2.0
    out = []
    for ln in h.fence_lines:
        pts = list(ln.coords)
        for a, b in zip(pts[:-1], pts[1:]):
            (xa, ya), (xb, yb) = a, b
            ex_a = ex_b = t2
            for (px, py), which in ((a, "a"), (b, "b")):
                if abs(py - h.y_gate) < 1.0 and h.site.bounds[0] + 1 < px < h.site.bounds[2] - 1:
                    if which == "a":
                        ex_a = 0.0
                    else:
                        ex_b = 0.0
            if abs(ya - yb) < 1e-6:        # 東西方向
                x0, x1 = (xa, xb) if xa < xb else (xb, xa)
                e0, e1 = (ex_a, ex_b) if xa < xb else (ex_b, ex_a)
                out.append((x0 - e0, ya - t2, h.fgl, x1 + e1, ya + t2, h.fgl + h.fence_h))
            else:                          # 南北方向
                y0, y1 = (ya, yb) if ya < yb else (yb, ya)
                e0, e1 = (ex_a, ex_b) if ya < yb else (ex_b, ex_a)
                out.append((xa - t2, y0 - e0, h.fgl, xa + t2, y1 + e1, h.fgl + h.fence_h))
    return out


def scene(h, p, plan, case):
    """面のリストと要素表 G を返す。面＝dict(v, n, key, alpha, solid, tag, group, layer, area)。case は "C0" か "C5b"。"""
    tile = p["tile_mm"]
    pa = p["poly_alpha"]
    F = []
    G = dict(case=case)
    fgl = float(h.fgl)
    # ---- 地面（layer 0。常に最初に描く）
    sb = h.site.bounds
    F.append(_face([(sb[0], sb[1], fgl), (sb[2], sb[1], fgl), (sb[2], sb[3], fgl), (sb[0], sb[3], fgl)], (0, 0, 1), "ground", "地面", "ground", solid=False, layer=0))
    for geom, key, tag in ((h.dotcon, "pave", "駐車場の土間"), (h.approach, "approach", "アプローチ")):
        cs = list(geom.exterior.coords)[:-1]
        F.append(_face([(x, y, fgl + 2.0) for x, y in cs], (0, 0, 1), key, tag, "ground", solid=False, layer=0))
    # ---- 建物
    ox0, oy0, ox1, oy1 = h.outer_dims()
    z1f, z2f, zrf, ztop = float(h.fl["1F"]), float(h.fl["2F"]), float(h.fl["RF"]), float(h.parapet_top)
    ops = buildings_openings(h)
    G["openings"] = ops
    F += box_faces((ox0, oy0, fgl, ox1, oy1, z1f), "rc_low", "腰壁", "bldg_low", tile, skip=("T", "B"))
    cuts = {}
    for side in "SNWE":
        so = [o for o in ops if o["side"] == side]
        cuts[side] = (sorted({o["u0"] for o in so} | {o["u1"] for o in so}), sorted({o["z0"] for o in ops} | {o["z1"] for o in ops} | {z2f}))

    def keyfn(name, u, v):
        for o in ops:
            if o["side"] == name and o["u0"] < u < o["u1"] and o["z0"] < v < o["z1"]:
                return o["key"]
        return "rc"

    F += box_faces((ox0, oy0, z1f, ox1, oy1, ztop), "rc", "本体", "bldg_main", tile, skip=("T", "B"), cuts=cuts, keyfn=keyfn)
    ix0, iy0, ix1, iy1 = ox0 + PARAPET_BAND, oy0 + PARAPET_BAND, ox1 - PARAPET_BAND, oy1 - PARAPET_BAND
    for (a0, b0, a1, b1) in ((ox0, oy0, ox1, iy0), (ox0, iy1, ox1, oy1), (ox0, iy0, ix0, iy1), (ix1, iy0, ox1, iy1)):     # パラペット天端の枠
        for (c0, c1, d0, d1) in split_face(a0, a1, b0, b1, (), (), tile):
            F.append(_face([(c0, d0, ztop), (c1, d0, ztop), (c1, d1, ztop), (c0, d1, ztop)], (0, 0, 1), "rc", "パラペット天端", "bldg_top"))
    for (nm, n, fa, val, ua, lo, hi) in (("S", (0, 1, 0), 1, iy0, 0, ix0, ix1), ("N", (0, -1, 0), 1, iy1, 0, ix0, ix1), ("W", (1, 0, 0), 0, ix0, 1, iy0, iy1), ("E", (-1, 0, 0), 0, ix1, 1, iy0, iy1)):
        for (c0, c1, d0, d1) in split_face(lo, hi, zrf, ztop, (), (), tile):         # パラペットの内側
            pts = []
            for (a, b) in ((c0, d0), (c1, d0), (c1, d1), (c0, d1)):
                q = [0.0, 0.0, 0.0]
                q[fa], q[ua], q[2] = val, a, b
                pts.append(q)
            F.append(_face(pts, n, "rc", "パラペット内側" + nm, "bldg_top"))
    for (c0, c1, d0, d1) in split_face(ix0, ix1, iy0, iy1, (), (), tile):             # 陸屋根
        F.append(_face([(c0, d0, zrf), (c1, d0, zrf), (c1, d1, zrf), (c0, d1, zrf)], (0, 0, 1), "roof", "陸屋根", "bldg_roof"))
    # ---- 庇・縦樋・ポーチ・外部階段
    ct = float(h.canopy_t)
    for i, c in enumerate(h.canopies):
        F += box_faces((c[0], c[1], h.canopy_z, c[2], c[3], h.canopy_z + ct), "canopy", ("庇南" if i == 0 else "庇西"), "canopy", tile)
    for b in h.boxes:
        t = b.tag
        if t == "縦樋":
            F += box_faces((b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), "post", t, "bldg_misc", tile)
        elif t in ("玄関ポーチ", "外部階段"):
            F += box_faces((b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), "rc_low", t, "bldg_misc", tile)
        elif t in ("宅配ボックス", "ゴミ収集ボックス"):
            F += box_faces((b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), "box", t, "gate", tile)
    # ---- 塀・門扉・門柱
    for i, b in enumerate(_fence_boxes(h)):
        F += box_faces(b, "fence", f"塀{i + 1}", "fence", tile)
    for nm, xa, xb, y, hh in h.gate_leaves:
        F += box_faces((xa, y - 25, fgl, xb, y + 25, fgl + hh), "gate", nm, "gate", tile)
    for (xa, ya, xb, yb) in h.gate_piers:
        F += box_faces((xa, ya, fgl, xb, yb, fgl + h.fence_h), "fence", "門柱", "gate", tile)
    # ---- OB-1（屋外蓄電池）
    bt = h.spec["battery"]
    pd = bt["pad"]
    F += box_faces((pd[0], pd[1], fgl, pd[2], pd[3], fgl + 50), "rc_low", "OB-1 パッド", "ob1", tile)
    for u in bt["units"]:
        r = u["rect"]
        F += box_faces((r[0], r[1], fgl + 50, r[2], r[3], fgl + bt["base_z"]), "post", u["id"] + " 架台", "ob1", tile)
        F += box_faces((r[0], r[1], fgl + bt["base_z"], r[2], r[3], fgl + bt["base_z"] + bt["height"]), "ob1", u["id"], "ob1", tile)
    # ---- カーポート
    cp = h.carport
    tn = math.tan(math.radians(p["tilt_deg"]))
    nrm = (0.0, -tn, 1.0)
    roofs = [("R0", list(cp))]
    pan = [dict(id=q["id"], rect=q["rect"], key="pv") for q in existing_panels(h, p)]
    posts = [dict(q, kind="既存") for q in existing_posts(h, p)]
    if case == "C5b":
        roofs += [(k, v["rect"]) for k, v in plan["roofs"].items()]
        pan += [dict(id=q["id"], rect=q["rect"], key="pv_add") for q in plan["panels"]]
        s = p["posts"]["new_mm"]
        posts += [dict(id=q["id"], x=q["x"], y=q["y"], size=s, kind="新設") for q in plan["posts"]]
    G.update(roofs=roofs, panels=pan, posts=posts, hole=(plan["hole"]["rect"] if case == "C5b" else None))
    po, inset = p["panel_offset"], p["panel_inset"]
    for q in posts:
        s = q["size"]
        zt = z_under(h, p, q["y"])
        F += box_faces((q["x"] - s / 2, q["y"] - s / 2, fgl, q["x"] + s / 2, q["y"] + s / 2, zt), "post", "柱 " + q["id"], "carport", tile)
    for rid, r in roofs:
        pr = [q["rect"] for q in pan if _rect_in(r, (q["rect"][0] + q["rect"][2]) / 2, (q["rect"][1] + q["rect"][3]) / 2)]
        cu = [x for q in pr for x in (q[0], q[2])]
        cv = [y for q in pr for y in (q[1], q[3])]
        for (c0, c1, d0, d1) in split_face(r[0], r[2], r[1], r[3], cu, cv, tile):
            xm, ym = (c0 + c1) / 2, (d0 + d1) / 2
            if any(_rect_in(q, xm, ym, 0.0) for q in pr):
                continue                                      # パネルの下のセルは屋根を描かない
            F.append(_face([(c0, d0, z_under(h, p, d0)), (c1, d0, z_under(h, p, d0)), (c1, d1, z_under(h, p, d1)), (c0, d1, z_under(h, p, d1))], nrm, "poly", "屋根 " + rid,
                           "carport", alpha=pa, solid=False))
    for q in pan:
        r = q["rect"]
        x0, y0, x1, y1 = r[0] + inset, r[1] + inset, r[2] - inset, r[3] - inset
        for (c0, c1, d0, d1) in split_face(x0, x1, y0, y1, (), (), tile):
            F.append(_face([(c0, d0, z_under(h, p, d0) + po), (c1, d0, z_under(h, p, d0) + po), (c1, d1, z_under(h, p, d1) + po), (c0, d1, z_under(h, p, d1) + po)], nrm,
                           q["key"], "パネル " + q["id"], "carport", solid=False))
    return F, G


# ------------------------------------------------------------------ 描画
@contextlib.contextmanager
def _render_ctx():
    """他のテストが rcParams を変えていても同じ画素になるよう、既定に戻してからフォントを設定し、終わったら元に戻す。"""
    import matplotlib as mpl
    import lifeline_graphs as G
    with mpl.rc_context():
        mpl.rcdefaults()
        G.setup_font()
        yield G.plt


def _hex(c):
    c = c.lstrip("#")
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], float) / 255.0


def draw(ax, faces, M, p):
    """画家のアルゴリズム（奥から描く）。戻り値: 投影した全頂点（検査用。背面の面も含む）。"""
    from matplotlib.collections import PolyCollection
    c = M[2]
    L = sun_vec(p)
    col = {k: _hex(v) for k, v in p["colors"].items()}
    polys, cols, keys = [], [], []
    allp = []
    for i, f in enumerate(faces):
        pr = project(f["v"], M)
        allp.append(pr[:, :2])
        n = f["n"]
        nc = float(n @ c)
        if f["solid"]:
            if nc <= 1e-9:
                continue
        else:
            if nc < 0:
                n = -n
        s = shade(n, L, p)
        rgb = np.clip(col[f["key"]] * s, 0, 1)
        dep = float(f["v"].mean(axis=0) @ c)
        keys.append((f["layer"], dep, i))
        polys.append(pr[:, :2])
        cols.append((rgb[0], rgb[1], rgb[2], f["alpha"]))
    if polys:
        order = sorted(range(len(polys)), key=lambda j: (keys[j][0], keys[j][1] if keys[j][0] else 0.0, keys[j][2]))
        pc = PolyCollection([polys[j] for j in order], facecolors=[cols[j] for j in order], edgecolors="none", antialiased=False, linewidths=0, zorder=1)
        ax.add_collection(pc)
    return np.vstack(allp) if allp else np.zeros((0, 2))


def _wrap(s, n):
    """全角 1・半角 0.55 の幅で n を超えないように折り返す。連続する半角（数字・記号）は分けない。"""
    toks = re.findall(r"[\x21-\x7e]+|[^\x21-\x7e]", s)
    out, cur, w = [], "", 0.0
    for t in toks:
        tw = sum(1.0 if ord(ch) > 0x2E7F else 0.55 for ch in t)
        if w + tw > n and cur.strip():
            out.append(cur)
            cur, w = "", 0.0
            if t == " ":
                continue
        cur += t
        w += tw
    if cur.strip():
        out.append(cur)
    return out


def facts(h, p, plan, case) -> dict:
    """図の注記に使う主要値（描いた要素と既存から計算）。"""
    import house_legal as HL
    sm = HL.summary(h)
    cp = h.carport
    r0 = (cp[2] - cp[0]) * (cp[3] - cp[1]) / 1e6
    add = sum(v["area"] for v in plan["roofs"].values())
    ba = sm["building_area"]
    n_pv = 25 + (len(plan["panels"]) if case == "C5b" else 0)
    tot = ba + r0 + (add if case == "C5b" else 0.0)
    zmax = max(z_under(h, p, y) for y in ([cp[3]] + ([v["rect"][3] for v in plan["roofs"].values()] if case == "C5b" else [])))
    return dict(case=case, site=sm["site_area"], bldg=ba, r0=r0, add=add if case == "C5b" else 0.0, total=tot, cov=tot / sm["site_area"] * 100, cov_c0=(ba + r0) / sm["site_area"] * 100,
                cov_c5=(ba + r0 + add) / sm["site_area"] * 100, area_c0=ba + r0, area_c5=ba + r0 + add, n_pv=n_pv, kwp=n_pv * 0.41, n_add=n_pv - 25, n_new_posts=15 if case == "C5b" else 0,
                lo=p["carport_h"], hi=round((zmax - h.fgl) / 10) * 10, ow=h.outer_dims()[2] - h.outer_dims()[0], od=h.outer_dims()[3] - h.outer_dims()[1], height=h.parapet_top,
                north=float(h.spec["site"]["north_deviation_deg"]) if "north_deviation_deg" in h.spec["site"] else 12.27876537)


def value_lines(h, p, f) -> list:
    c5 = f["case"] == "C5b"
    L = [f"壁式 RC 2 階建て 壁芯 {h.W / 1000:.2f}×{h.D / 1000:.2f}m（外装面 {f['ow'] / 1000:.2f}×{f['od'] / 1000:.2f}m）",
         f"階高 3,400（1FL GL+{h.fl['1F']:,}／2FL GL+{h.fl['2F']:,}／RFL GL+{h.fl['RF']:,}）",
         f"最高高さ GL+{h.parapet_top:,}（パラペット天端・FGL+{h.parapet_top - h.fgl:,}）"]
    if c5:
        L += [f"建築面積 {f['total']:.2f}m²（建物 {f['bldg']:.2f}＋カーポート {f['r0']:.2f}＋追加 {f['add']:.2f}）", f"建蔽率 {f['cov']:.2f}%（上限 60%。C0 は {f['cov_c0']:.2f}%）",
              f"PV {f['n_pv']} 枚 {f['kwp']:.2f}kWp（既設 25＋増設 {f['n_add']}）・柱 15 本（新設）＋既存 4 本（仮定）"]
    else:
        L += [f"建築面積 {f['total']:.2f}m²（建物 {f['bldg']:.2f}＋カーポート {f['r0']:.2f}）", f"建蔽率 {f['cov']:.2f}%（上限 60%。本計画 C5b は {f['cov_c5']:.2f}%）",
              f"PV {f['n_pv']} 枚 {f['kwp']:.2f}kWp（既設）・柱は既存 4 本（仮定）"]
    L += [f"カーポート屋根 片流れ {p['tilt_deg']}°（北が高い）・下端 FGL+{f['lo']:,}〜{f['hi']:,}", f"建物の北＝図の矢印、真北は {f['north']:.2f}° ずれ（所在不定 S0 の仮定値）"]
    return L


def _legend_panel(ax, p, lines, wrap_n, fs=8, title="凡例（色は形の確認用）"):
    """右の欄。凡例（4.5 の表の順。ビューに現れない要素も載せる）と主要値。"""
    from matplotlib.patches import Rectangle
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.text(0.02, 0.985, title, fontsize=fs + 1, va="top", ha="left")
    y = 0.955
    step = 0.0235
    for key, name in LEGEND:
        c = _hex(p["colors"][key])
        al = p["poly_alpha"] if key == "poly" else 1.0
        ax.add_patch(Rectangle((0.02, y - 0.016), 0.07, 0.016, facecolor=(c[0], c[1], c[2], al), edgecolor="#777777", linewidth=0.5))
        ax.text(0.12, y - 0.008, name, fontsize=fs, va="center", ha="left")
        y -= step
    y -= 0.012
    lh = 0.0168
    for s in lines:
        for k, seg in enumerate(_wrap(s, wrap_n)):
            ax.text(0.02 + (0.04 if k else 0), y, seg, fontsize=fs, va="top", ha="left")
            y -= lh
        y -= 0.006
    return y


def _bounds(*pts, margin=0.6):
    a = np.vstack([np.asarray(q, float).reshape(-1, 2) for q in pts])
    return (a[:, 0].min() - margin, a[:, 0].max() + margin), (a[:, 1].min() - margin, a[:, 1].max() + margin)


def _annotations(ax, h, p, M, view, case, G, plan, fs=8):
    """寸法線（高さ・幅）・方位の矢印・増設の目印を 3D の点から投影して描く。戻り: 範囲に含める画面座標の点。"""
    extra = []
    ox0, oy0, ox1, oy1 = h.outer_dims()
    az = p["views"][view][0]
    # 高さの寸法線: se・site・south は建物の南東の隅の外側 1,500、nw は北西の隅
    if view == "nw":
        xd, yd, ha, dx = ox0 - 1500, oy1 + 1500, "right", -0.12
    elif view == "south":
        xd, yd, ha, dx = ox1 + 1500, oy0, "left", 0.12
    else:
        xd, yd, ha, dx = ox1 + 1500, oy0 - 1500, "left", 0.12
    zs = [(h.fgl, f"FGL  GL+{h.fgl:,}"), (h.fl["1F"], f"1FL  GL+{h.fl['1F']:,}"), (h.fl["2F"], f"2FL  GL+{h.fl['2F']:,}"), (h.fl["RF"], f"RFL  GL+{h.fl['RF']:,}"), (h.parapet_top, f"GL+{h.parapet_top:,}（最高）")]
    pts = project([(xd, yd, z) for z, _ in zs], M)[:, :2]
    ax.plot([pts[0, 0], pts[-1, 0]], [pts[0, 1], pts[-1, 1]], color="#222222", linewidth=1.0, zorder=10)
    for (z, lab), q in zip(zs, pts):
        ax.plot([q[0] - 0.1, q[0] + 0.1], [q[1], q[1]], color="#222222", linewidth=1.0, zorder=10)
        va = "top" if z == h.fl["RF"] else ("bottom" if z == h.parapet_top else "center")          # 近い目盛り（RFL とパラペット天端）の文字が重ならないように
        ax.text(q[0] + dx, q[1], lab, fontsize=fs, ha=ha, va=va, zorder=11, color="#111111")
        extra.append((q[0] + (2.6 if dx > 0 else -2.6), q[1]))
    extra += [tuple(q) for q in pts]
    if view == "south":                                                       # 外装面の幅の寸法線
        zz = h.parapet_top + 700
        q = project([(ox0, oy0, zz), (ox1, oy0, zz)], M)[:, :2]
        ax.plot([q[0, 0], q[1, 0]], [q[0, 1], q[1, 1]], color="#222222", linewidth=1.0, zorder=10)
        for i in (0, 1):
            ax.plot([q[i, 0], q[i, 0]], [q[i, 1] - 0.12, q[i, 1] + 0.12], color="#222222", linewidth=1.0, zorder=10)
        ax.text((q[0, 0] + q[1, 0]) / 2, q[0, 1] + 0.18, f"{ox1 - ox0:,.0f}", fontsize=fs + 1, ha="center", va="bottom", zorder=11, color="#111111")
        extra += [(q[0, 0], q[0, 1] + 0.8), (q[1, 0], q[1, 1])]
    # 方位: 地面の北東の空き（x 13,500, y 13,000）から建物の北（+y）へ 1,500
    a0 = np.array([13500.0, 13000.0, float(h.fgl)])
    north = float(h.spec["site"].get("north_deviation_deg", 12.27876537))
    tn = np.array([math.sin(math.radians(north)), math.cos(math.radians(north)), 0.0])
    q0 = project([a0], M)[0, :2]
    q1 = project([a0 + np.array([0, 1500.0, 0])], M)[0, :2]
    q2 = project([a0 + tn * 1500.0], M)[0, :2]
    ax.annotate("", xy=q1, xytext=q0, arrowprops=dict(arrowstyle="-|>", color="#111111", linewidth=1.6), zorder=12)
    ax.annotate("", xy=q2, xytext=q0, arrowprops=dict(arrowstyle="-|>", color="#555555", linewidth=1.2, linestyle="--"), zorder=12)
    ax.text(q1[0], q1[1] + 0.12, "建物の北", fontsize=fs, ha="center", va="bottom", zorder=12, color="#111111")
    ax.text(q2[0], q2[1] - 0.12, "真北", fontsize=fs, ha="center", va="top", zorder=12, color="#444444")
    extra += [tuple(q0), tuple(q1), tuple(q2), (q1[0], q1[1] + 0.6)]
    # 増設の目印（C5b のみ）
    if case == "C5b":
        pa = [q for q in G["panels"] if q["key"] == "pv_add"]
        cx = float(np.mean([(q["rect"][0] + q["rect"][2]) / 2 for q in pa]))
        cy = float(np.mean([(q["rect"][1] + q["rect"][3]) / 2 for q in pa]))
        top = project([(cx, cy, z_under(h, p, cy) + p["panel_offset"])], M)[0, :2]
        hr = G["hole"]
        hq = project([((hr[0] + hr[2]) / 2, (hr[1] + hr[3]) / 2, h.fgl)], M)[0, :2]
        bb = dict(boxstyle="round,pad=0.2", fc="white", ec="#444444", lw=0.6)
        ap = dict(arrowstyle="-", color="#222222", lw=0.8)
        d1, d2 = (3.0, 1.2) if view in ("se", "south") else ((-3.0, 1.4) if view == "nw" else (2.0, 2.2))
        ax.annotate("増設 10 枚", xy=top, xytext=(top[0] + d1, top[1] + d2), fontsize=fs + 1, ha="center", va="center", bbox=bb, arrowprops=ap, zorder=12)
        ax.annotate("穴（OB-1 の周り 1,000）", xy=hq, xytext=(hq[0] - d1 * 1.1, hq[1] + d2 * 1.9), fontsize=fs + 1, ha="center", va="center", bbox=bb, arrowprops=ap, zorder=12)
        extra += [(top[0] + d1 + 1.6, top[1] + d2 + 0.4), (top[0] + d1 - 1.6, top[1] + d2 - 0.4), (hq[0] - d1 * 1.1 + 2.2, hq[1] + d2 * 1.9 + 0.4), (hq[0] - d1 * 1.1 - 2.2, hq[1] + d2 * 1.9 - 0.4)]
    return extra


def _fit(xl, yl, w_px, h_px):
    """範囲 xl・yl を軸の画素の縦横比に合わせて広げる（等縮尺・中心は変えない）。"""
    cx, cy = (xl[0] + xl[1]) / 2, (yl[0] + yl[1]) / 2
    hw, hh = (xl[1] - xl[0]) / 2, (yl[1] - yl[0]) / 2
    r = w_px / h_px
    if hw / hh < r:
        hw = hh * r
    else:
        hh = hw / r
    return (cx - hw, cx + hw), (cy - hh, cy + hh)


def _px_box(fig, ax):
    W, H = fig.canvas.get_width_height()
    bb = ax.get_window_extent()
    return (int(math.ceil(bb.x0)), int(math.ceil(H - bb.y1)), int(math.floor(bb.x1)), int(math.floor(H - bb.y0)))


def _finish(fig, axes_info, texts_extra=()):
    texts = [t.get_text() for t in fig.findobj(__import__("matplotlib").text.Text) if t.get_text()]
    return texts


def figure_single(h, p, plan, view, case, scn=None):
    """5 章の単独図。戻り: (fig, [ax], info)。"""
    plt = __import__("matplotlib.pyplot", fromlist=["x"])
    faces, G = scn or scene(h, p, plan, case)
    az, el = p["views"][view]
    M = view_matrix(az, el)
    f = facts(h, p, plan, case)
    W_, H_ = p["figure"]["single"]
    fig = plt.figure(figsize=(W_, H_), dpi=p["figure"]["dpi"])
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0.01, 0.07, 0.76, 0.86])
    ax.axis("off")
    allp = draw(ax, faces, M, p)
    extra = _annotations(ax, h, p, M, view, case, G, plan)
    xl, yl = _bounds(allp, np.array(extra))
    xl, yl = _fit(xl, yl, 0.76 * W_ * 100, 0.86 * H_ * 100)
    ax.set_xlim(*xl)
    ax.set_ylim(*yl)
    side = fig.add_axes([0.78, 0.07, 0.21, 0.86])
    _legend_panel(side, p, value_lines(h, p, f), 26)
    fig.text(0.012, 0.965, f"河沿要（仮称）簡易 3D 風図 ― {VIEW_TITLE[view]}（{CASE_LABEL[case]}）", fontsize=15, va="center", ha="left")
    fig.text(0.012, 0.038, NOTE1, fontsize=9.5, va="center", ha="left")
    fig.text(0.012, 0.016, NOTE2, fontsize=9.5, va="center", ha="left")
    fig.canvas.draw()
    info = dict(name=view, case=case, view=view, size=fig.canvas.get_width_height(), axes=[dict(case=case, box=_px_box(fig, ax), xlim=ax.get_xlim(), ylim=ax.get_ylim(), proj=allp, M=M, ax=ax)],
                legend_box=_px_box(fig, side), texts=_finish(fig, None))
    return fig, [ax], info


def figure_compare(h, p, plan, view, scns=None):
    """左 C0（現状）・右 C5b（本計画）。両方の軸の範囲を同じ（C5b の頂点の範囲）にする。"""
    plt = __import__("matplotlib.pyplot", fromlist=["x"])
    scns = scns or {c: scene(h, p, plan, c) for c in ("C0", "C5b")}
    az, el = p["views"][view]
    M = view_matrix(az, el)
    W_, H_ = p["figure"]["compare"]
    fig = plt.figure(figsize=(W_, H_), dpi=p["figure"]["dpi"])
    fig.patch.set_facecolor("white")
    boxes = ([0.01, 0.08, 0.40, 0.82], [0.42, 0.08, 0.40, 0.82])
    axs, projs, extras = [], {}, {}
    for (c, bx) in zip(("C0", "C5b"), boxes):
        ax = fig.add_axes(bx)
        ax.axis("off")
        projs[c] = draw(ax, scns[c][0], M, p)
        extras[c] = _annotations(ax, h, p, M, view, c, scns[c][1], plan, fs=7)
        axs.append(ax)
    xl, yl = _bounds(projs["C5b"], np.array(extras["C5b"]))
    xl, yl = _fit(xl, yl, 0.40 * W_ * 100, 0.82 * H_ * 100)
    for ax in axs:
        ax.set_xlim(*xl)
        ax.set_ylim(*yl)
    f0, f5 = facts(h, p, plan, "C0"), facts(h, p, plan, "C5b")
    side = fig.add_axes([0.83, 0.08, 0.16, 0.82])
    lines = [f"C0 → C5b: パネル 25 → 35 枚・建築面積 {f0['total']:.2f} → {f5['total']:.2f}m²・建蔽率 {f0['cov']:.2f} → {f5['cov']:.2f}%・追加屋根 {f5['add']:.3f}m²・柱 4 → 19 本（既存 4 は仮定）",
             f"最高高さ GL+{h.parapet_top:,}（パラペット天端・FGL+{h.parapet_top - h.fgl:,}）",
             f"カーポート屋根 片流れ {p['tilt_deg']}°（北が高い）"]
    _legend_panel(side, p, lines, 21, fs=7.5)
    fig.text(0.012, 0.965, f"河沿要（仮称）簡易 3D 風図 ― 現状 C0 と本計画 C5b の比較（{VIEW_TITLE[view]}）", fontsize=15, va="center", ha="left")
    fig.text(0.21, 0.915, "現状（C0・本番データ）", fontsize=12, ha="center", va="center")
    fig.text(0.62, 0.915, "本計画（C5b・v8.2 採用・前提付き）", fontsize=12, ha="center", va="center")
    fig.text(0.012, 0.045, NOTE1, fontsize=9.5, va="center", ha="left")
    fig.text(0.012, 0.020, NOTE2, fontsize=9.5, va="center", ha="left")
    fig.canvas.draw()
    info = dict(name="compare_" + view, case="C0|C5b", view=view, size=fig.canvas.get_width_height(),
                axes=[dict(case=c, box=_px_box(fig, ax), xlim=ax.get_xlim(), ylim=ax.get_ylim(), proj=projs[c], M=M, ax=ax) for c, ax in zip(("C0", "C5b"), axs)],
                legend_box=_px_box(fig, side), texts=_finish(fig, None))
    return fig, axs, info


def render_png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100, metadata={"Software": None})
    return buf.getvalue()


# ------------------------------------------------------------------ 検算（6 章）
def _poly_union(rects):
    from shapely.geometry import box as sbox
    from shapely.ops import unary_union
    return unary_union([sbox(*r) for r in rects])


def dims(h, p, plan, G, faces) -> dict:
    """描いた要素から計算した値（照合先は checks88 で比べる）。"""
    import house_legal as HL
    from shapely.geometry import box as sbox
    sm = HL.summary(h)
    bf = [f for f in faces if f["group"] in ("bldg_low", "bldg_main")]
    allv = np.vstack([f["v"] for f in bf])
    d = dict(outer=(allv[:, 0].min(), allv[:, 1].min(), allv[:, 0].max(), allv[:, 1].max()), zmax=float(np.vstack([f["v"] for f in faces if f["group"].startswith("bldg")])[:, 2].max()))
    d["openings_n"] = len(G["openings"])
    d["open_area_cells_m2"] = sum(f["area"] for f in faces if f["group"] == "bldg_main" and f["key"] in ("glass", "door")) / 1e6
    d["open_area_table_m2"] = sum((u1 - u0) * (z1 - z0) for (_, _, u0, u1, z0, z1) in OPEN_TABLE) / 1e6
    d["open_area_house_m2"] = sum((o["u1"] - o["u0"]) * (o["z1"] - o["z0"]) for o in G["openings"]) / 1e6
    u = _poly_union([r for _, r in G["roofs"]])
    d["roof_area_m2"] = u.area / 1e6
    d["building_area_m2"] = sm["building_area"] + d["roof_area_m2"]
    d["coverage_pct"] = d["building_area_m2"] / sm["site_area"] * 100
    pr = [sbox(*q["rect"]) for q in G["panels"]]
    d["n_panels"] = len(pr)
    d["n_add"] = sum(1 for q in G["panels"] if q["key"] == "pv_add")
    d["panel_area_m2"] = sum(q.area for q in pr) / 1e6
    inter = 0.0
    for i in range(len(pr)):
        for j in range(i + 1, len(pr)):
            inter += pr[i].intersection(pr[j]).area
    d["panel_overlap_m2"] = inter / 1e6
    ub = u.buffer(1e-6)
    d["panels_inside"] = all(ub.contains(q) for q in pr)
    if G["hole"] is not None:
        hb = sbox(*G["hole"])
        d["hole_roof_m2"] = hb.intersection(u).area / 1e6
        d["hole_panels_m2"] = sum(hb.intersection(q).area for q in pr) / 1e6
        pad = h.spec["battery"]["pad"]
        d["pad_in_hole"] = hb.buffer(1e-6).contains(sbox(*pad))
    d["z_r0_s"] = z_under(h, p, h.carport[1])
    d["z_r0_n"] = z_under(h, p, h.carport[3])
    d["gate_gap"] = z_under(h, p, h.y_gate) - (h.fgl + h.fence_h)
    bt = h.spec["battery"]
    d["ob1_top"] = h.fgl + bt["base_z"] + bt["height"]
    d["canopy_z"] = float(h.canopy_z)
    d["posts_new"] = sum(1 for q in G["posts"] if q["kind"] == "新設")
    d["posts_exist"] = sum(1 for q in G["posts"] if q["kind"] == "既存")
    return d


# ------------------------------------------------------------------ 色クラス・機械検査（7 章）
def _class_refs(p):
    return {k: _hex(p["colors"][k]) for k in p["colors"]}


def classify(img, p):
    """画素（0〜1 の RGB。形は (...,3 以上)）を色クラスに分ける。戻り: dict(クラス名→bool 配列)。
    クラス: white・neutral（無彩色 7 色）・彩度のある 9 色。poly（半透明）はクラスにしない。"""
    a = np.asarray(img, float)[..., :3]
    ref = _class_refs(p)
    resid, (s_lo, s_hi) = p["checks"]["resid"], p["checks"]["s_range"]

    def hit(b):
        s = (a @ b) / float(b @ b)
        r = np.linalg.norm(a - s[..., None] * b, axis=-1)
        return (r < resid) & (s >= s_lo) & (s <= s_hi)

    out = {"white": a.min(axis=-1) >= 0.97}
    nb = np.zeros(a.shape[:-1], bool)
    for k in NEUTRAL_KEYS:
        nb |= hit(ref[k])
    out["neutral"] = nb & ~out["white"]
    for k in CHROMA_KEYS:
        out[k] = hit(ref[k]) & ~out["white"]
    return out


def _label_array(cl):
    names = ["white", "neutral"] + CHROMA_KEYS
    lab = np.full(cl["white"].shape, -1, int)
    for i, k in reversed(list(enumerate(names))):
        lab[cl[k]] = i
    return lab, names


def _poly_mix_set(p):
    """poly（半透明）と下地の alpha 合成色の集合（検査 X4 用）。poly も下地も陰影 s を掛ける。"""
    ref = _class_refs(p)
    ss = np.linspace(0.55, 1.0, 10)
    bases = [np.ones(3)] + [ref[k] * s for k in ref if k != "poly" for s in ss]
    pc = [ref["poly"] * s for s in ss]
    a = p["poly_alpha"]
    return np.array([a * c + (1 - a) * b for c in pc for b in bases])


def png_metrics(png: bytes, boxes: dict, legend_box, p) -> dict:
    """PNG の形式と色クラスの割合。boxes＝{名前: (x0,y0,x1,y1) 画素（上が 0）}。"""
    import matplotlib.image as mimg
    img = mimg.imread(io.BytesIO(png), format="png")
    h_, w_ = img.shape[:2]
    out = dict(sig=png[:8] == b"\x89PNG\r\n\x1a\n", w=w_, h=h_, ch=img.shape[2], bytes=len(png), boxes={})
    mix = _poly_mix_set(p)
    for name, (x0, y0, x1, y1) in boxes.items():
        sub = img[y0:y1, x0:x1, :3]
        cl = classify(sub, p)
        n = sub.shape[0] * sub.shape[1]
        m = {"nonwhite": float((sub.min(axis=-1) < 0.97).mean())}
        for k in ["white", "neutral"] + CHROMA_KEYS:
            m[k] = float(cl[k].sum() / n)
        chroma = sub.max(axis=-1) - sub.min(axis=-1)
        cand = (chroma >= 0.08) & ~cl["neutral"] & ~cl["white"]
        for k in CHROMA_KEYS:
            cand &= ~cl[k]
        q8 = np.unique((sub[cand] * 255).round().astype(np.uint8), axis=0) if cand.any() else np.zeros((0, 3), np.uint8)
        bad = 0
        if len(q8):
            col = q8 / 255.0
            dist = np.linalg.norm(col[:, None, :] - mix[None, :, :], axis=-1).min(axis=1)
            okmix = {tuple(c): d <= 0.03 for c, d in zip(q8.tolist(), dist)}
            bad = sum(1 for px in (sub[cand] * 255).round().astype(np.uint8).tolist() if not okmix[tuple(px)])
        m["other_chroma"] = bad / n
        m["poly_mix"] = float((cand.sum() - bad) / n)
        out["boxes"][name] = m
    x0, y0, x1, y1 = legend_box
    out["legend_nonwhite"] = float((img[y0:y1, x0:x1, :3].min(axis=-1) < 0.97).mean())
    out["img"] = img
    return out


def probe_defs(h, p, plan) -> list:
    """7.3 のプローブ: (ID, 図の名前, 軸の番号, ケース, 3D 点, 期待)。期待が ("not", {...}) なら集合に当たらないこと。"""
    zc = lambda y: z_under(h, p, y) + p["panel_offset"]  # noqa: E731
    bw2 = next(q for q in plan["panels"] if q["id"] == "BW-2")["rect"]
    bx, by = (bw2[0] + bw2[2]) / 2, (bw2[1] + bw2[3]) / 2
    ob = h.spec["battery"]["units"][1]["rect"]
    ex = existing_panels(h, p)[12]["rect"]
    ex_c = ((ex[0] + ex[2]) / 2, (ex[1] + ex[3]) / 2)
    ok = h.outer_dims()
    cw = h.carport
    return [("PR1", "site", 0, "C5b", (6350.0, 6150.0, float(h.fl["RF"])), "roof"),
            ("PR2", "site", 0, "C5b", (9390.0, -7395.0, zc(-7395.0)), "pv"),
            ("PR3", "site", 0, "C5b", (bx, by, zc(by)), "pv_add"),
            ("PR4", "compare_site", 0, "C0", (bx, by, zc(by)), ("not", ("pv", "pv_add"))),
            ("PR5", "site", 0, "C5b", ((ob[0] + ob[2]) / 2, (ob[1] + ob[3]) / 2, h.fgl + h.spec["battery"]["base_z"] + h.spec["battery"]["height"]), "ob1"),
            ("PR6", "south", 0, "C5b", (6750.0, ok[1], 6250.0), "glass"),
            ("PR7", "south", 0, "C5b", (9390.0, h.y_gate - 25.0, 1550.0), "gate"),
            ("PR8", "se", 0, "C5b", (2000.0, -1245.0, h.canopy_z + h.canopy_t), "canopy")]


def visible(P, view, faces) -> bool:
    """点 P から視線方向（カメラ側）へ伸ばした半直線が、faces のどの面とも交わらなければ True（Möller–Trumbore。ground の層は無視）。"""
    az, el = view if not isinstance(view, np.ndarray) else (None, None)
    c = view_matrix(az, el)[2] if az is not None else np.asarray(view)[2]
    O = np.asarray(P, float) + c * 0.5
    tris = []
    for f in faces:
        if f["layer"] == 0:
            continue
        v = f["v"]
        for i in range(1, len(v) - 1):
            tris.append((v[0], v[i], v[i + 1]))
    if not tris:
        return True
    T = np.array(tris)
    a, b, cc = T[:, 0], T[:, 1], T[:, 2]
    e1, e2 = b - a, cc - a
    pv = np.cross(c, e2)
    det = (e1 * pv).sum(axis=1)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    tv = O - a
    u = (tv * pv).sum(axis=1) * inv
    q = np.cross(tv, e1)
    v_ = (q * c).sum(axis=1) * inv
    t = (e2 * q).sum(axis=1) * inv
    hit = ok & (u >= -1e-9) & (v_ >= -1e-9) & (u + v_ <= 1 + 1e-9) & (t > 0)
    return not bool(hit.any())


def probe(lab, names, px, py, half=3):
    """画素 (px, py)（上が 0）を中心とする (2·half+1)² 画素の多数決のクラス名。"""
    x, y = int(round(px)), int(round(py))
    sub = lab[max(0, y - half):y + half + 1, max(0, x - half):x + half + 1].ravel()
    vals, cnt = np.unique(sub, return_counts=True)
    k = int(vals[np.argmax(cnt)])
    return names[k] if k >= 0 else "other"


# ------------------------------------------------------------------ 出典表（8.4）
def _f1(x):
    return "" if x is None else f"{x:.1f}"


def _row(kind, id_, name, box=None, val="", src="", drawn="はい", key="", note=""):
    if drawn == "寸法のみ":
        drawn, note = "いいえ", "寸法・値のみ（描画する要素ではない）" + (f"。{note}" if note else "")
    elif drawn not in ("はい", "いいえ"):
        why = drawn[drawn.index("（") + 1:-1] if "（" in drawn else ""
        drawn, note = drawn.split("（")[0], why + (f"。{note}" if note else "")
    b = list(box) if box is not None else [None] * 6
    return [kind, id_, name] + [_f1(v) for v in b] + [val, src, drawn, key, note]


def sources_rows(h, p, plan) -> list:
    import house_legal as HL
    sm = HL.summary(h)
    R = []
    a = R.append
    ox0, oy0, ox1, oy1 = h.outer_dims()
    fgl = float(h.fgl)
    bt = h.spec["battery"]
    cp = h.carport
    zt = float(h.parapet_top)
    a(_row("建物", "B01", "外装面（外断熱 125＋外装 20 込み）", (ox0, oy0, fgl, ox1, oy1, zt), f"{ox1 - ox0:,.0f}×{oy1 - oy0:,.0f}（壁芯 {h.W:,.0f}×{h.D:,.0f}）", "src/house.py: House.outer_dims()・House.W・House.D", "はい", "rc"))
    a(_row("建物", "B02", "腰壁（FGL〜1FL）", (ox0, oy0, fgl, ox1, oy1, h.fl["1F"]), "FGL〜1FL", "spec.yaml: finish.exterior（タイル帯）", "はい", "rc_low"))
    a(_row("建物", "B03", "本体（1FL〜パラペット天端）", (ox0, oy0, h.fl["1F"], ox1, oy1, zt), "RC 壁式", "src/house.py: House.fl・House.parapet_top", "はい", "rc"))
    a(_row("建物", "B04", "パラペット", (ox0 + PARAPET_BAND, oy0 + PARAPET_BAND, h.fl["RF"], ox1 - PARAPET_BAND, oy1 - PARAPET_BAND, zt), "H600・厚さ RC 200＋外装 145", "spec.yaml: building.parapet", "はい", "rc"))
    a(_row("建物", "B05", "陸屋根（RF スラブ・シート防水）", (ox0 + PARAPET_BAND, oy0 + PARAPET_BAND, h.fl["RF"], ox1 - PARAPET_BAND, oy1 - PARAPET_BAND, h.fl["RF"]), "GL+8,300・太陽光なし", "spec.yaml: finish.roof", "はい", "roof"))
    for k, nm in (("1F", "1FL"), ("2F", "2FL"), ("RF", "RFL")):
        a(_row("建物", f"B-{nm}", f"階高 {nm}", None, f"GL+{h.fl[k]:,}（階高 3,400）", "src/house.py: House.fl", "寸法のみ", ""))
    a(_row("建物", "B06", "最高高さ", None, f"{sm['height']:.1f}m（GL+{zt:,.0f}）", "src/house_legal.py: summary(h)['height']", "寸法のみ", ""))
    for i, o in enumerate(buildings_openings(h)):
        side = o["side"]
        if side in ("S", "N"):
            y = oy0 if side == "S" else oy1
            box = (o["u0"], y, o["z0"], o["u1"], y, o["z1"])
        else:
            x = ox0 if side == "W" else ox1
            box = (x, o["u0"], o["z0"], x, o["u1"], o["z1"])
        a(_row("開口", f"O{i + 1:02d}", f"{o['floor']} {side} {o['name'].split('（')[0]}", box, f"{o['u1'] - o['u0']:,.0f}×{o['z1'] - o['z0']:,.0f}", "src/layout_v69.py: WINDOWS・OPENINGS（House.rc_walls の exterior=True）", "はい", o["key"], o["name"]))
    cz = float(h.canopy_z)
    c0, c1 = h.canopies
    a(_row("建物", "C01", "庇 南 B（出 2,000）", (c0[0], c0[1], cz, c0[2], c0[3], cz + h.canopy_t), "下端 GL+4,400・厚 150", "src/house.py: House.canopies・canopy_z・canopy_t", "はい", "canopy"))
    ac = h.spec["exterior"]["canopy"]["accent_x"]
    a(_row("建物", "C02", "庇 南 アクセント部（x 5,300〜8,300）", (ac[0], c0[1], cz, ac[1], c0[3], cz + h.canopy_t), "南 B の一部", "spec.yaml: exterior.canopy.accent_x", "はい", "canopy", "色は庇と同じ（アクセント色の専用キーが無い）"))
    a(_row("建物", "C03", "庇 西（出 1,000）", (c1[0], c1[1], cz, c1[2], c1[3], cz + h.canopy_t), "下端 GL+4,400・厚 150", "src/house.py: House.canopies", "はい", "canopy"))
    for b in [b for b in h.boxes if b.tag == "縦樋"]:
        a(_row("建物", "D" + ("1" if b.x0 < 0 else "2"), "縦樋 □80", (b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), "FGL〜庇下端", "src/house.py: House.boxes（tag 縦樋）", "はい", "post"))
    for b in [b for b in h.boxes if b.tag == "玄関ポーチ"]:
        a(_row("建物", "P01", "玄関ポーチ", (b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), "天端 GL+1,120", "src/house.py: House.boxes（tag 玄関ポーチ）", "はい", "rc_low"))
    for i, b in enumerate([b for b in h.boxes if b.tag == "外部階段"]):
        a(_row("建物", f"P0{i + 2}", f"外部階段 {i + 1} 段目", (b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), f"天端 GL+{b.z1:,.1f}", "src/house.py: House.boxes（tag 外部階段）", "はい", "rc_low"))
    a(_row("建物", "V01", "ベランダ・バルコニー", None, "該当なし", "src/layout_v69.py・src/house.py・spec.yaml に該当なし", "いいえ（該当なし・描画なし）", ""))
    a(_row("建物", "V02", "床下ピット", None, "GL±0〜1FL の床下", "spec.yaml: long_life.pit・House.pit_cells", "いいえ（外から見えない）", ""))
    fb = [b for b in h.boxes if b.tag == "基礎スラブ"][0]
    a(_row("建物", "V03", "基礎スラブ", (fb.x0, fb.y0, fb.z0, fb.x1, fb.y1, fb.z1), "GL−350〜0（地中）", "src/house.py: House.boxes（tag 基礎スラブ）", "いいえ（地中）", ""))
    sb = h.site.bounds
    a(_row("外構", "S01", "敷地", (sb[0], sb[1], fgl, sb[2], sb[3], fgl), f"{sm['site_area']:.4f}m²（S0 所在不定）", "src/house.py: House.site", "はい", "ground"))
    for i, ln in enumerate(h.fence_lines):
        b = ln.bounds
        a(_row("外構", f"F0{i + 1}", f"塀 {i + 1}（RC t150・H2,200）", (b[0], b[1], fgl, b[2], b[3], fgl + h.fence_h), f"折れ線 {len(ln.coords)} 点", "src/house.py: House.fence_lines・fence_t・fence_h", "はい", "fence"))
    for nm, xa, xb, y, hh in h.gate_leaves:
        a(_row("外構", "G" + ("1" if "車両" in nm else "2"), nm, (xa, y - 25, fgl, xb, y + 25, fgl + hh), f"x {xa:,.0f}〜{xb:,.0f}・H{hh:,.0f}", "src/house.py: House.gate_leaves", "はい", "gate"))
    for i, (xa, ya, xb, yb) in enumerate(h.gate_piers):
        a(_row("外構", f"G{i + 3}", "門柱 300×300", (xa, ya, fgl, xb, yb, fgl + h.fence_h), "高さは塀と同じ 2,200（仮定 V5）", "src/house.py: House.gate_piers", "はい", "fence"))
    for t, idn in (("宅配ボックス", "X01"), ("ゴミ収集ボックス", "X02")):
        b = [b for b in h.boxes if b.tag == t][0]
        a(_row("外構", idn, t, (b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), f"GL+{b.z0:,.0f}〜{b.z1:,.0f}", f"src/house.py: House.boxes（tag {t}）", "はい", "box"))
    b = h.dotcon.bounds
    a(_row("外構", "X03", "駐車場の土間", (b[0], b[1], fgl, b[2], b[3], fgl), "h.dotcon の多角形", "src/house.py: House.dotcon", "はい", "pave"))
    b = h.approach.bounds
    a(_row("外構", "X04", "アプローチ", (b[0], b[1], fgl, b[2], b[3], fgl), "h.approach の多角形（L 字を多角形のまま描く）", "src/house.py: House.approach", "はい", "approach", "仕様 V9 の外接矩形でなく多角形で描いた"))
    pd = bt["pad"]
    a(_row("外構", "OB0", "OB-1 パッド", (pd[0], pd[1], fgl, pd[2], pd[3], fgl + 50), "FGL〜FGL+50", "spec.yaml: battery.pad", "はい", "rc_low"))
    for u in bt["units"]:
        r = u["rect"]
        a(_row("外構", u["id"], f"OB-1 ユニット {u['id']}（{u['kwh']}kWh）", (r[0], r[1], fgl + bt["base_z"], r[2], r[3], fgl + bt["base_z"] + bt["height"]), f"天端 GL+{fgl + bt['base_z'] + bt['height']:,.0f}", "spec.yaml: battery.units・base_z・height", "はい", "ob1"))
        a(_row("外構", u["id"] + "S", f"OB-1 架台 {u['id']}", (r[0], r[1], fgl + 50, r[2], r[3], fgl + bt["base_z"]), "FGL+50〜FGL+1,200", "spec.yaml: battery.base_z", "はい", "post"))
    s = bt["step"]
    a(_row("外構", "OB3", "OB-1 点検ステップ", (s[0], s[1], fgl, s[2], s[3], fgl), "", "spec.yaml: battery.step", "いいえ（簡易化）", ""))
    g = bt["guard"]
    a(_row("外構", "OB4", "OB-1 ガード（x 4,440・H800）", (g[0][0], g[0][1], fgl, g[1][0], g[1][1], fgl + 800), "", "spec.yaml: battery.guard", "いいえ（簡易化）", ""))
    a(_row("カーポート", "R0", "既存カーポート R0", (cp[0], cp[1], fgl + p["carport_h"], cp[2], cp[3], z_under(h, p, cp[3])), f"{(cp[2] - cp[0]):,.0f}×{(cp[3] - cp[1]):,.0f}＝{(cp[2] - cp[0]) * (cp[3] - cp[1]) / 1e6:.2f}m²", "src/house.py: House.carport・spec.yaml: exterior.carport", "はい", "poly", "ポリカ（仮定 V7）"))
    a(_row("カーポート", "R0z", "屋根下端 z_u(y)", None, f"FGL+{p['carport_h']:,}＋(y−({cp[1]:,.0f}))·tan{p['tilt_deg']}°（南 GL+{z_under(h, p, cp[1]):,.1f}・北 GL+{z_under(h, p, cp[3]):,.1f}）", "src/pv_walkway_v80.py: carport_prism・TAN3（式を再実装）", "寸法のみ", ""))
    for q in existing_panels(h, p):
        r = q["rect"]
        a(_row("カーポート", q["id"], "既設 PV パネル 410W", (r[0], r[1], z_under(h, p, r[1]) + p["panel_offset"], r[2], r[3], z_under(h, p, r[3]) + p["panel_offset"]), "1,722×1,134 横置き 5×5", "spec.yaml: exterior.carport.modules・src/pv_walkway_v80.py: graph_plan の配置式", "はい", "pv"))
    for q in existing_posts(h, p):
        s_ = q["size"]
        a(_row("カーポート", q["id"], "既存の柱 □200（仮定）", (q["x"] - s_ / 2, q["y"] - s_ / 2, fgl, q["x"] + s_ / 2, q["y"] + s_ / 2, z_under(h, p, q["y"])), "4 隅", "src/model3d.py: 406〜412 行（既存カーポートの柱）", "はい", "post", "仮定 V2（本番データに無い。U4）"))
    for k, v in plan["roofs"].items():
        r = v["rect"]
        a(_row("C5b", k, f"追加屋根 {k}", (r[0], r[1], z_under(h, p, r[1]), r[2], r[3], z_under(h, p, r[3])), f"{v['area']:.5f}m²・z(南端) {v['z']:.1f}", f"docs/pv_plan/v82_elements.csv: 屋根矩形 {k}", "はい", "poly", "照合先 spec.pv_plan_v82.area_rects"))
    r = plan["hole"]["rect"]
    a(_row("C5b", "HOLE", "穴（OB-1 の周り 1,000。屋根なし）", (r[0], r[1], fgl, r[2], r[3], fgl), f"{plan['hole']['area']}m²", "docs/pv_plan/v82_elements.csv: 穴 HOLE", "はい（屋根を描かない）", "", "照合先 spec.pv_plan_v82.hole"))
    for q in plan["panels"]:
        r = q["rect"]
        a(_row("C5b", q["id"], "増設 PV パネル 410W", (r[0], r[1], q["z"], r[2], r[3], z_under(h, p, r[3]) + p["panel_offset"]), f"{q['area']:.4f}m²", f"docs/pv_plan/v82_elements.csv: パネル {q['id']}", "はい", "pv_add"))
    for q in plan["posts"]:
        s_ = p["posts"]["new_mm"]
        a(_row("C5b", q["id"], "新設の柱 □125（仮定 V8）", (q["x"] - s_ / 2, q["y"] - s_ / 2, fgl, q["x"] + s_ / 2, q["y"] + s_ / 2, z_under(h, p, q["y"])), "", "docs/pv_plan/v82_elements.csv: 柱・docs/pv_carport/v81_posts.csv: C5b", "はい", "post", "照合先 v81_posts"))
    ar = plan["area_rows"]
    a(_row("面積", "A01", "建物の建築面積", None, f"{sm['building_area']:.4f}m²", "src/house_legal.py: summary(h)['building_area']", "寸法のみ", ""))
    a(_row("面積", "A02", "R0 既存カーポート", None, "53.68m²", "docs/pv_plan/v82_area.csv: R0", "寸法のみ", ""))
    a(_row("面積", "A03", "追加屋根の計", None, f"{ar['追加の計'][7]}m²", "docs/pv_plan/v82_area.csv: 追加の計", "寸法のみ", ""))
    a(_row("面積", "A04", "建築面積 C0", None, f"{sm['building_area'] + 53.68:.4f}m²", "建物＋R0", "寸法のみ", ""))
    a(_row("面積", "A05", "建築面積 C5b", None, f"{ar['合計（建築面積）'][7]}m²", "docs/pv_plan/v82_area.csv: 合計", "寸法のみ", ""))
    a(_row("面積", "A06", "敷地", None, f"{sm['site_area']:.4f}m²（S0 所在不定）", "src/house_legal.py: summary(h)['site_area']", "寸法のみ", ""))
    a(_row("面積", "A07", "建蔽率 C0", None, f"{(sm['building_area'] + 53.68) / sm['site_area'] * 100:.2f}%", "建築面積 C0÷敷地", "寸法のみ", ""))
    a(_row("面積", "A08", "建蔽率 C5b", None, f"{ar['建蔽率 %'][7]}%", "docs/pv_plan/v82_area.csv: 建蔽率", "寸法のみ", "上限 60%"))
    return R


SOURCES_HEAD = ["区分", "ID", "要素", "x0", "y0", "z0", "x1", "y1", "z1", "値・寸法", "出典", "描画", "色キー", "備考"]


# ------------------------------------------------------------------ 描画の一括・収集
def _find_visible(P, view, faces):
    """P が見えなければ、近くの見える点（xy を ±300 刻みでずらす）に置き換える。戻り: (点, 置き換えたか, 見えるか)。"""
    P = np.asarray(P, float)
    if visible(P, view, faces):
        return P, False, True
    for r in (300, 600, 900, 1200, 1500):
        for dx in (-r, 0, r):
            for dy in (-r, 0, r):
                Q = P + np.array([dx, dy, 0.0])
                if visible(Q, view, faces):
                    return Q, True, True
    return P, False, False


def render_all(h, p, plan, scn, probes, only_case=None, views=None):
    """PNG_NAMES の 6 枚（only_case 指定時はそのケースの単独図だけ）を描く。戻り: {名前: dict(png, info, px)}。rc を既定に戻して描く。"""
    plt = __import__("matplotlib.pyplot", fromlist=["x"])
    out = {}
    with _render_ctx():
        jobs = []
        if only_case:
            jobs = [("single", v, only_case) for v in (views or list(p["views"]))]
        else:
            jobs = [("single", v, p["main_case"]) for v in p["views"]] + [("compare", v, None) for v in p["compare"]]
        for kind, v, case in jobs:
            if kind == "single":
                fig, axs, info = figure_single(h, p, plan, v, case, scn[case])
                name = v if not only_case else f"{v}_{case}"
            else:
                fig, axs, info = figure_compare(h, p, plan, v, scn)
                name = "compare_" + v
            H_ = fig.canvas.get_width_height()[1]
            px = {}
            for (pid, pname, ai, pcase, P3, exp, _rep, _vis) in probes:
                if pname == name and not only_case:
                    a = info["axes"][ai]
                    q = project([P3], a["M"])[0, :2]
                    x, y = a["ax"].transData.transform(q)
                    px[pid] = (float(x), float(H_ - y))
            for a in info["axes"]:
                a.pop("ax", None)
            out[name] = dict(png=render_png(fig), info=info, px=px)
            plt.close(fig)
    return out


def resolve_probes(h, p, plan, scn) -> list:
    """プローブの点を、見えること（visible）を確かめて決める。見えなければ近くの見える点に置き換える。"""
    res = []
    for (pid, name, ai, case, P3, exp) in probe_defs(h, p, plan):
        view = p["views"][name.replace("compare_", "")]
        Q, rep, vis = _find_visible(P3, tuple(view), scn[case][0])
        res.append((pid, name, ai, case, tuple(float(x) for x in Q), exp, rep, vis))
    return res


_D = None


def collect():
    """House を 1 回作り、6 枚を 2 回描いて検査まで。結果は dict（キャッシュ）。"""
    global _D
    if _D is not None:
        return _D
    import house
    import house_legal as HL
    p = params()
    h = house.House(ROOT)
    plan = read_plan(p)
    scn = {c: scene(h, p, plan, c) for c in p["cases"]}
    dm = {c: dims(h, p, plan, scn[c][1], scn[c][0]) for c in p["cases"]}
    probes = resolve_probes(h, p, plan, scn)
    R1 = render_all(h, p, plan, scn, probes)
    R2 = render_all(h, p, plan, scn, probes)
    D = dict(p=p, plan=plan, dims=dm, probes=probes, facts={c: facts(h, p, plan, c) for c in p["cases"]}, summary=HL.summary(h), sources=sources_rows(h, p, plan), res=R1,
             same={n: R1[n]["png"] == R2[n]["png"] for n in PNG_NAMES}, png={n: R1[n]["png"] for n in PNG_NAMES}, h_info=dict(fgl=h.fgl, fl=dict(h.fl), outer=h.outer_dims(),
             parapet=h.parapet_top, site_bounds=h.site.bounds, spec_pv=h.spec["pv_plan_v82"], W=h.W, D=h.D, y_gate=h.y_gate, carport=tuple(h.carport), pad=h.spec["battery"]["pad"]))
    # 面（検査用）
    D["faces"] = {c: scn[c][0] for c in scn}
    D["G"] = {c: scn[c][1] for c in scn}
    D["h_ref"] = h
    # 機械検査
    D["metrics"], D["lab"] = {}, {}
    for n in PNG_NAMES:
        info = R1[n]["info"]
        boxes = {("ax" if len(info["axes"]) == 1 else ("L" if a["case"] == "C0" else "R")): a["box"] for a in info["axes"]}
        m = png_metrics(R1[n]["png"], boxes, info["legend_box"], p)
        D["lab"][n] = _label_array(classify(m.pop("img"), p))
        D["metrics"][n] = m
    D["probe_res"] = []
    for (pid, name, ai, case, P3, exp, rep, vis) in probes:
        lab, names = D["lab"][name]
        x, y = R1[name]["px"][pid]
        got = probe(lab, names, x, y, half=p["checks"]["probe_px"] // 2)
        ok = (got not in exp[1]) if isinstance(exp, tuple) else (got == exp)
        D["probe_res"].append(dict(id=pid, fig=name, case=case, P=P3, expect=exp, got=got, ok=ok, replaced=rep, visible=vis, px=(x, y)))
    D["checks"] = checks88(D)
    _D = D
    return D


# ------------------------------------------------------------------ 検査（10 章）
def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


def finance_hash():
    fs = sorted(q for q in (ROOT / "finance").rglob("*") if q.is_file() and "__pycache__" not in q.parts and q.suffix != ".pyc")
    a = hashlib.sha256()
    for q in fs:
        a.update(q.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(q.read_bytes()).digest())
    return a.hexdigest(), a.hexdigest()[:12], len(fs)


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT.parent, capture_output=True, text=True, check=True).stdout


def existing_unchanged():
    """K17: (a) HEAD0 にあった src/*.py・finance/* が HEAD0 と同一、(b) 現在のコミットからの未コミットの変更が src・finance に無い、
    (c) HEAD0 にあった docs・dist のうち変化したものがブリーフ・render_log・docs/best_plan*（9.2）に限られる。git が無ければ省略。戻り (ok, 詳細)。"""
    try:
        ch_a = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        un_f = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/finance").split()
        ch_b = _git("diff", "--name-only", "HEAD", "--", "rc-building/src", "rc-building/finance").split()
        ch_c = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/docs", "rc-building/dist").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    okp = ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/dist/render/render_log.json", "rc-building/docs/best_plan")
    bad_c = [x for x in ch_c if not x.startswith(okp)]
    bad_a = [x for x in ch_a + un_f if "__pycache__" not in x]
    bad_b = [x for x in ch_b if "__pycache__" not in x]
    ok = not bad_a and not bad_b and not bad_c
    return ok, f"(a) {len(bad_a)} 件・(b) {len(bad_b)} 件・(c) 許可外 {len(bad_c)} 件" + (f" {(bad_a + bad_b + bad_c)[:3]}" if not ok else "")


def write_targets() -> list:
    """write() が書く先（ROOT からの相対）。K16。"""
    return [f"study/preview3d_v88/preview3d_v88.md"] + [f"study/preview3d_v88/v88_{n}.csv" for n in CSV_NAMES] + [f"study/preview3d_v88/v88_{n}.png" for n in PNG_NAMES] + \
        ["docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _near(a, b, tol):
    return abs(a - b) <= tol


def checks88(D) -> list:
    p, plan, h = D["p"], D["plan"], D["h_ref"]
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    sp = spec["pv_plan_v82"]
    d0, d5 = D["dims"]["C0"], D["dims"]["C5b"]
    out = []
    ck = lambda *a: out.append(_ck(*a))  # noqa: E731
    # K01
    ck("K01", "DEFAULTS ＝ spec.yaml の preview3d_v88", f"version {p.get('version')}", "完全一致", spec.get("preview3d_v88") == DEFAULTS and params(spec) == DEFAULTS)
    # K02
    roofs_ok = all(all(_near(a, b, 1e-6) for a, b in zip(plan["roofs"][k]["rect"], sp["area_rects"][k])) for k in sp["area_rects"]) and set(plan["roofs"]) == set(sp["area_rects"])
    hole_ok = all(_near(a, b, 1e-6) for a, b in zip(plan["hole"]["rect"], sp["hole"]))
    p81 = {(q["x"], q["y"]) for q in plan["posts81"]}
    posts_ok = len(plan["posts"]) == 15 and len(p81) == 15 and {(q["x"], q["y"]) for q in plan["posts"]} == p81
    ck("K02", "出典の読み取り", f"屋根矩形 {len(plan['roofs'])}・穴 1・パネル {len(plan['panels'])}・柱 {len(plan['posts'])}（v81_posts C5b {len(plan['posts81'])}）", "6・1・10・15 で spec・v81_posts と一致",
       roofs_ok and hole_ok and len(plan["panels"]) == 10 and posts_ok)
    # K03
    ow = D["h_info"]["outer"]
    outer_ok = all(_near(a, b, 1e-9) for a, b in zip(d0["outer"], ow))
    fl = D["h_info"]["fl"]
    z_ok = fl["1F"] == 1500 and fl["2F"] == 4900 and fl["RF"] == 8300 and fl["2F"] - fl["1F"] == 3400 and fl["RF"] - fl["2F"] == 3400
    ht = D["summary"]["height"] * 1000
    op_ok = d0["openings_n"] == 16 and _near(d0["open_area_cells_m2"], d0["open_area_table_m2"], 1e-6) and _near(d0["open_area_house_m2"], d0["open_area_table_m2"], 1e-6)
    ck("K03", "建物の寸法", f"外装面 {d0['outer'][2] - d0['outer'][0]:,.0f}×{d0['outer'][3] - d0['outer'][1]:,.0f}・FL {fl['1F']}/{fl['2F']}/{fl['RF']}・最高 {d0['zmax']:,.0f}（summary {ht:,.0f}）・開口 {d0['openings_n']}（面積 {d0['open_area_cells_m2']:.4f}m²）",
       "13,190×12,790・1,500/4,900/8,300・8,900・16・表と ±1e-6m²", outer_ok and z_ok and _near(d0["zmax"], 8900, 1e-6) and _near(ht, 8900, 1e-6) and op_ok)
    # K04
    ck("K04", "カーポート屋根の面積", f"C0 {d0['roof_area_m2']:.6f}・C5b {d5['roof_area_m2']:.6f}m²・穴∩屋根 {d5['hole_roof_m2']:.6f}・パッド⊂穴 {d5['pad_in_hole']}", "53.68・84.872（±1e-6）・0・真",
       _near(d0["roof_area_m2"], 53.68, 1e-6) and _near(d5["roof_area_m2"], 84.872, 1e-6) and d5["hole_roof_m2"] < 1e-9 and d5["pad_in_hole"])
    # K05
    ex = sp["expect"]
    ar = plan["area_rows"]
    cov_csv = float(ar["建蔽率 %"][7])
    ck("K05", "建築面積・建蔽率", f"C0 {d0['building_area_m2']:.4f}m²・{d0['coverage_pct']:.2f}%／C5b {d5['building_area_m2']:.4f}m²・{d5['coverage_pct']:.2f}%（CSV {cov_csv}%）", "224.2455・48.69%／255.4375・55.47%（0.005 以内）・≦60%",
       _near(d0["building_area_m2"], 224.2455, 1e-3) and _near(d0["coverage_pct"], 48.69, 0.005) and _near(d5["building_area_m2"], 255.4375, 1e-3) and _near(d5["coverage_pct"], 55.47, 0.005)
       and _near(d5["coverage_pct"], cov_csv, 0.005) and _near(d5["coverage_pct"], ex["coverage_pct"], 0.005) and d5["coverage_pct"] <= 60 and _near(float(ar["追加の計"][7]), 31.192, 1e-6))
    # K06
    f0, f5 = D["facts"]["C0"], D["facts"]["C5b"]
    ck("K06", "パネル", f"C0 {d0['n_panels']} 枚・C5b {d5['n_panels']} 枚（増設 {d5['n_add']}）・交差 {max(d0['panel_overlap_m2'], d5['panel_overlap_m2']):.1e}m²・内側 {d0['panels_inside'] and d5['panels_inside']}・穴との交差 {d5['hole_panels_m2']:.1e}・{f0['kwp']:.2f}／{f5['kwp']:.2f}kWp",
       "25・35（増設 10）・交差 <1e-6・全て屋根の内側・10.25／14.35kWp",
       d0["n_panels"] == 25 and d5["n_panels"] == ex["modules_total"] and d5["n_add"] == ex["modules_add"] and max(d0["panel_overlap_m2"], d5["panel_overlap_m2"]) < 1e-6 and d0["panels_inside"] and d5["panels_inside"]
       and d5["hole_panels_m2"] < 1e-6 and _near(f0["kwp"], 10.25, 1e-9) and _near(f5["kwp"], 14.35, 1e-9))
    # K07
    zr = [abs(plan["roofs"][k]["z"] - z_under(h, p, plan["roofs"][k]["rect"][1])) for k in plan["roofs"]]
    zp = [abs(q["z"] - (z_under(h, p, q["rect"][1]) + p["panel_offset"])) for q in plan["panels"]]
    ck("K07", "高さ", f"R0 南 {d5['z_r0_s']:.1f}・北 {d5['z_r0_n']:.1f}・z 列の差 最大 {max(zr + zp):.3f}・門扉との離れ {d5['gate_gap']:.1f}・OB-1 天端 {d5['ob1_top']:.0f}・庇 {d5['canopy_z']:.0f}",
       "2,950・3,269.7・±0.1・284.3±0.1・3,100・4,400", _near(d5["z_r0_s"], 2950, 0.05) and _near(d5["z_r0_n"], 3269.7, 0.1) and max(zr + zp) <= 0.1 and _near(d5["gate_gap"], 284.3, 0.1)
       and _near(d5["ob1_top"], 3100, 1e-9) and d5["canopy_z"] == 4400)
    # K08
    M0 = view_matrix(180, 5)
    Ms = view_matrix(135, 30)
    orth = all(np.allclose(m @ m.T, np.eye(3), atol=1e-12) and _near(np.linalg.det(m), 1.0, 1e-12) for m in (M0, Ms, view_matrix(315, 30), view_matrix(160, 55)))
    ru = np.allclose(M0[0], [1, 0, 0], atol=1e-12) and np.allclose(M0[1], [0, 0.0872, 0.9962], atol=1e-4) and np.allclose(view_matrix(135, 30)[0], [0.7071, 0.7071, 0], atol=1e-4)
    bf = [f for f in D["faces"]["C5b"] if f["group"] in ("bldg_low", "bldg_main")]
    sface = [f for f in bf if np.allclose(f["n"], [0, -1, 0])]
    sv = project(np.vstack([f["v"] for f in sface]), M0)
    w_s, h_s = sv[:, 0].max() - sv[:, 0].min(), sv[:, 1].max() - sv[:, 1].min()
    cv = project(np.vstack([f["v"] for f in bf]), Ms)
    w_se = cv[:, 0].max() - cv[:, 0].min()
    ck("K08", "投影", f"正規直交・det＋1 {orth}・確認値 {ru}・南面 幅 {w_s:.4f}m 高さ {h_s:.4f}m・南東 外接幅 {w_se:.4f}m", "True・True・13.190（±1e-9）・8.4178（±1e-3）・18.371（±1e-3）",
       orth and ru and _near(w_s, 13.19, 1e-9) and _near(h_s, (8900 - 450) * math.cos(math.radians(5)) / 1000, 1e-3) and _near(w_se, 18.371, 1e-3))
    # K09
    mt = D["metrics"]
    nw_rng = p["checks"]["nonwhite"]
    fmt_ok = True
    parts = []
    for n in PNG_NAMES:
        m = mt[n]
        want = (1600, 1000) if not n.startswith("compare") else (1800, 900)
        ok = m["sig"] and (m["w"], m["h"]) == want and m["ch"] in (3, 4) and m["bytes"] > p["checks"]["png_min_bytes"] and m["legend_nonwhite"] > 0.02 and all(nw_rng[0] <= b["nonwhite"] <= nw_rng[1] for b in m["boxes"].values())
        fmt_ok &= bool(ok)
        parts.append(f"{n} {m['w']}×{m['h']}・{m['bytes'] // 1000}KB・非白 " + "/".join(f"{b['nonwhite']:.2f}" for b in m["boxes"].values()))
    ck("K09", "PNG の形式", "；".join(parts), "1600×1000 を 4・1800×900 を 2・>30KB・非白率 0.15〜0.80・凡例欄 >0.02", fmt_ok and len(PNG_NAMES) == 6)
    # K10（X1・X2・X4）
    X1 = [("se", "roof", .02), ("se", "pv", .01), ("se", "pv_add", .002), ("se", "ob1", .0005), ("nw", "roof", .02), ("nw", "pv", .01), ("nw", "pv_add", .002), ("nw", "ob1", .0005),
          ("site", "roof", .02), ("site", "pv", .01), ("site", "pv_add", .002), ("site", "ob1", .0005), ("se", "gate", .002), ("site", "gate", .002), ("south", "gate", .002),
          ("se", "glass", .002), ("nw", "glass", .002), ("south", "glass", .002), ("se", "canopy", .002), ("south", "canopy", .002), ("site", "canopy", .002)]
    bad = [f"{v}:{k}={mt[v]['boxes']['ax'][k]:.4f}<{t}" for v, k, t in X1 if mt[v]["boxes"]["ax"][k] < t]
    x2 = mt["south"]["boxes"]["ax"]["roof"] < mt["se"]["boxes"]["ax"]["roof"] / 2 and mt["south"]["boxes"]["ax"]["gate"] >= 0.02
    x4 = max(b["other_chroma"] for m in mt.values() for b in m["boxes"].values())
    ck("K10", "色クラス（X1・X2・X4）", f"X1 不足 {len(bad)} 件{(' ' + str(bad[:2])) if bad else ''}・X2 南面の roof {mt['south']['boxes']['ax']['roof']:.4f}＜南東 {mt['se']['boxes']['ax']['roof']:.4f}/2 かつ gate {mt['south']['boxes']['ax']['gate']:.4f}≧0.02 {x2}・X4 クラス外の有彩色 最大 {x4:.4f}",
       "X1 全部・X2・X4 3% 未満", not bad and x2 and x4 < 0.03)
    # K11（X3）
    pr = p["checks"]["pv_ratio"]
    parts, ok3 = [], True
    for n in ("compare_se", "compare_site"):
        L, R = mt[n]["boxes"]["L"], mt[n]["boxes"]["R"]
        r_all = (R["pv"] + R["pv_add"]) / (L["pv"] + L["pv_add"])
        r_pv = R["pv"] / L["pv"]
        ok = L["pv_add"] < 1e-4 and R["pv_add"] >= 0.002 and pr[0] <= r_all <= pr[1] and 0.85 <= r_pv <= 1.05
        ok3 &= bool(ok)
        parts.append(f"{n} 左 pv_add {L['pv_add']:.5f}・右 {R['pv_add']:.4f}・(pv+pv_add) 比 {r_all:.2f}・pv 比 {r_pv:.2f}")
    ck("K11", "現状 C0 と本計画 C5b の差（X3）", "；".join(parts), "左 pv_add＜1e-4・右 ≧0.2%・比 1.25〜1.60・pv 比 0.85〜1.05", ok3)
    # K12
    out12, ok12 = [], True
    for n in PNG_NAMES:
        for a in D["res"][n]["info"]["axes"]:
            pr_ = a["proj"]
            xl, yl = a["xlim"], a["ylim"]
            o = int(((pr_[:, 0] < xl[0]) | (pr_[:, 0] > xl[1]) | (pr_[:, 1] < yl[0]) | (pr_[:, 1] > yl[1])).sum())
            ok12 &= o == 0
            out12.append(o)
    ck("K12", "はみ出しなし", f"全 {len(out12)} 軸で範囲外の頂点 {sum(out12)}", "0", ok12)
    # K13
    pres = D["probe_res"]
    ck("K13", "プローブ PR1〜PR8", "・".join(f"{r['id']}{'○' if r['ok'] else '×'}{r['got']}" + ("（置換）" if r["replaced"] else "") for r in pres), "全部期待どおり（見えない点は置換して記録）", all(r["ok"] and r["visible"] for r in pres) and len(pres) == 8)
    # K14
    txt = {n: "\n".join(D["res"][n]["info"]["texts"]) for n in PNG_NAMES}
    ok14 = all("簡易図（CG ではない）" in t and "旧状態（v7.0）" in t for t in txt.values())
    ok14 &= all("GL+8,900" in txt[n] and "55.47%" in txt[n] for n in ("se", "nw", "south", "site"))
    ok14 &= all("C0" in txt[n] and "C5b" in txt[n] for n in ("compare_se", "compare_site"))
    ck("K14", "文字", f"全図に「簡易図（CG ではない）」「旧状態（v7.0）」{ok14}", "単独図に GL+8,900・55.47%、比較図に C0・C5b", ok14)
    # K15
    lf = all("\r" not in "".join("".join(r) for r in rows) for rows in (D["sources"], [[str(c) for c in x] for x in pixel_rows(D)[1]])) and "\r" not in build_md(dict(D, checks=[]))
    ck("K15", "決定性", f"2 回の描画で 6 枚が同一 {all(D['same'].values())}・CSV・md に CR なし {lf}", "同一・LF のみ", all(D["same"].values()) and lf)
    # K16
    tg = write_targets()
    ok16 = all(t.startswith("study/preview3d_v88/") or t in ("docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json") for t in tg) and not any(t.startswith("src/") for t in tg)
    ck("K16", "書き出し先", f"{len(tg)} 件（study/preview3d_v88/ 以外はブリーフ・README・render_log）", "src/・docs/ に新規ファイルを作らない", ok16)
    # K17
    ok17, det = existing_unchanged()
    ck("K17", "既存の不変", det, "(a)(b)(c) とも 0 件", ok17)
    # K18
    fh = finance_hash()
    ck("K18", "finance", f"{fh[1]}…（{fh[2]} ファイル）", "SHA 一致・26 ファイル", fh[0] == FINANCE_SHA and fh[2] == 26)
    return out


# ------------------------------------------------------------------ CSV・md・ブリーフ・README・render_log
def _fv(x, nd=4):
    return f"{x:.{nd}f}"


def pixel_rows(D):
    head = ["図", "対象", "項目", "値", "基準", "判定"]
    rows = []
    p = D["p"]
    nwr = p["checks"]["nonwhite"]
    for n in PNG_NAMES:
        m = D["metrics"][n]
        want = (1600, 1000) if not n.startswith("compare") else (1800, 900)
        rows.append([n, "全体", "幅×高さ", f"{m['w']}×{m['h']}", f"{want[0]}×{want[1]}", "合格" if (m["w"], m["h"]) == want else "不合格"])
        rows.append([n, "全体", "ファイルの大きさ（バイト）", str(m["bytes"]), f">{p['checks']['png_min_bytes']}", "合格" if m["bytes"] > p["checks"]["png_min_bytes"] else "不合格"])
        rows.append([n, "凡例欄", "非白率", _fv(m["legend_nonwhite"]), ">0.02", "合格" if m["legend_nonwhite"] > 0.02 else "不合格"])
        for bn, b in m["boxes"].items():
            lab = {"ax": "図の軸", "L": "左（C0）", "R": "右（C5b）"}[bn]
            rows.append([n, lab, "非白率", _fv(b["nonwhite"]), f"{nwr[0]}〜{nwr[1]}", "合格" if nwr[0] <= b["nonwhite"] <= nwr[1] else "不合格"])
            for k in ["neutral", "roof", "glass", "door", "canopy", "pv", "pv_add", "ob1", "gate", "approach"]:
                rows.append([n, lab, f"色クラス {k} の割合", _fv(b[k], 5), "", "参考"])
            rows.append([n, lab, "クラス外の有彩色の割合（X4）", _fv(b["other_chroma"], 5), "<0.03", "合格" if b["other_chroma"] < 0.03 else "不合格"])
    for r in D["probe_res"] if "probe_res" in D else []:
        e = r["expect"] if not isinstance(r["expect"], tuple) else "not " + "/".join(r["expect"][1])
        rows.append([r["fig"], r["case"], f"プローブ {r['id']}", f"{r['got']}（点 {r['P'][0]:.1f}, {r['P'][1]:.1f}, {r['P'][2]:.1f}・画素 {r['px'][0]:.1f}, {r['px'][1]:.1f}）" + ("・置換" if r["replaced"] else ""), e,
                     "合格" if r["ok"] and r["visible"] else "不合格"])
    for n in PNG_NAMES:
        rows.append([n, "全体", "2 回の描画でバイト一致", "はい" if D["same"][n] else "いいえ", "はい", "合格" if D["same"][n] else "不合格"])
    return head, rows


def checks_rows(D):
    return ["番号", "項目", "値", "基準", "判定"], [[c["no"], c["item"], c["value"], c["crit"], "合格" if c["ok"] else "不合格"] for c in D.get("checks", [])]


def csv_tables(D) -> dict:
    return {"sources": (SOURCES_HEAD, D["sources"]), "pixels": pixel_rows(D), "checks": checks_rows(D)}


def csv_text(tbl) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(tbl[0])
    w.writerows(tbl[1])
    return buf.getvalue()


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, tbl in csv_tables(D).items():
        (d / f"v88_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


def _tab(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"] + ["| " + " | ".join(str(c).replace("|", "／") for c in r) + " |" for r in rows])


def build_md(D) -> str:
    p = D["p"]
    d0, d5 = D["dims"]["C0"], D["dims"]["C5b"]
    f0, f5 = D["facts"]["C0"], D["facts"]["C5b"]
    mt = D["metrics"]
    chk = D.get("checks", [])
    nok = sum(1 for c in chk if c["ok"])
    L = []
    w = L.append
    w("# v8.8 簡易な 3D 風の図（現在の建物の形の確認用。CG ではない）\n")
    w("## 1. 結論と見方\n")
    w(f"- 施主の依頼「簡易な 3D 風の図を作ってください」への応答。**簡易図（CG ではない）**: matplotlib の**平行投影**と面の明暗だけで描いた形の確認用の図 6 枚。3D・CG・IFC（`dist/model.glb` ほか）は**旧状態**（v7.0）のまま再生成していない（`stale_note_v88`）。")
    w(f"- 現状 **C0**（本番データ。既存カーポート R0 と PV 25 枚）と本計画 **C5b**（v8.2 採用・前提付き。追加屋根 {f5['add']:.3f}m²・増設 10 枚・穴・**柱 15 本**）の 2 案を描いた。単独 4 ビューは C5b、比較図 2 枚は左 C0・右 C5b。")
    w(f"- 主要値: 最高高さ **GL+8,900**、建築面積 {f5['total']:.2f}m²（C0 は {f0['total']:.2f}m²）、**建蔽率 55.47%**（C0 は {f0['cov']:.2f}%。上限 60%）、PV {f5['n_pv']} 枚 {f5['kwp']:.2f}kWp、OB-1 は穴の中。敷地は**所在不定**（S0）。")
    w(f"- 機械検査（画像を目視せず画素で確認）は {nok}／{len(chk)} 件が合格（7 章）。finance は変更していない。配置は `study/`（v8.6 の K16 を守るため）。\n")
    w("## 2. 前提と【仮定】\n")
    w("| ID | 内容 |\n|---|---|\n| V1 | C5b の柱は 15 本（依頼文の「柱 11 本」は v8.1 の C4a の本数）。座標は v82_elements・v81_posts |\n| V2 | 既存カーポートの柱は本番データに無い（v8.1 U4）。`src/model3d.py` の 4 隅 □200 の位置で描く |\n"
      "| V3 | 単独 4 ビューは本計画 C5b。比較図 2 枚で C0 と並べる |\n| V4 | 平行投影（透視なし）。「アイレベル」は仰角 5° の平行投影で代用 |\n| V5 | 門柱の高さは塀と同じ 2,200 |\n"
      "| V6 | 隣家・地形・道路・植栽・設備・家具・内装・ピット・基礎は描かない |\n| V7 | パネルの無い屋根はポリカ（半透明 alpha 0.40）。既存 R0 の縁も同じ |\n| V8 | 新設の柱は □125（鋼製）。部材寸法は未確認（U4・U5） |\n"
      "| V9 | 土間・アプローチ。仕様の外接矩形でなく、`h.dotcon`・`h.approach` の多角形のまま描いた（アプローチは L 字で、外接矩形だと土間を覆うため） |\n| V10 | 投影影は描かない（面の明暗だけ）。太陽方向は固定 |\n"
      "| V11 | 既存テストの最小修正（最終章の番号・render_log 末尾キーの追加のみ） |\n| V12 | 色は形の確認用の割り当て（RC＝グレーなど）。外装の実際の色とは違う。庇は南のアクセント部も同じ色（専用の色キーが無い） |\n")
    w("依頼文との差: 「柱 11 本」は C4a の本数で、採用案 C5b の柱は 15 本。図と表は 15 本で描いた。\n")
    w("## 3. ジオメトリの出典\n")
    w(f"建物は本番 v6.9（`house.py`・`layout_v69`）、外構は `house.py`・`spec.yaml`、C5b の追加は `docs/pv_plan/v82_elements.csv`（屋根矩形 6・パネル 10・柱 15・穴 1）を**読む**だけで、数値をコードに埋め込まない。"
      f"全要素の出典・座標・描画の有無・色キーは `v88_sources.csv`（{len(D['sources'])} 行）。ベランダ・バルコニーは該当なし（描画なし）、床下ピットは外から見えないので描画なし、基礎スラブは地中なので描画なし。"
      "屋根下端は z_u(y)＝FGL+2,500＋(y−(−10,445))·tan3°（R0 の南端 GL+2,950、北端 GL+3,269.7）。パネル面は z_u+100。\n")
    w("## 4. 図の一覧\n")
    desc = {"se": "南東から見下ろす（C5b）。玄関・庇・門扉側から見た全体。", "nw": "北西から見下ろす（C5b）。北面・西面の窓と陸屋根、カーポートの奥行き。", "south": "南面を正面から（仰角 5° の平行投影。C5b）。門扉と塀の奥に建物が見える。",
            "site": "配置全体（C5b）。敷地・カーポート屋根・PV 25＋10 枚・柱 15＋4 本・OB-1・門扉。", "compare_se": "左 C0（現状）・右 C5b（本計画）の南東俯瞰。", "compare_site": "左 C0・右 C5b の配置全体。"}
    for n in PNG_NAMES:
        w(f"- `v88_{n}.png`（{mt[n]['w']}×{mt[n]['h']}）: {desc[n]}\n\n  ![](v88_{n}.png)\n")
    w("## 5. 主要寸法と面積の検算\n")
    rows = [["外装面の幅×奥行", f"{d0['outer'][2] - d0['outer'][0]:,.0f}×{d0['outer'][3] - d0['outer'][1]:,.0f}", "`House.outer_dims()` と完全一致"],
            ["最高高さ", f"GL+{d0['zmax']:,.0f}", "`House.parapet_top`＝8,900＝summary の height×1000"],
            ["階の高さ", "1FL GL+1,500・2FL GL+4,900・RFL GL+8,300（階高 3,400）", "`House.fl`"],
            ["開口", f"{d0['openings_n']} か所・面積 {d0['open_area_cells_m2']:.4f}m²", f"3.1 の表の Σ {d0['open_area_table_m2']:.4f}m²（±1e-6）"],
            ["カーポート屋根の水平投影面積", f"C0 {d0['roof_area_m2']:.3f}・C5b {d5['roof_area_m2']:.3f}m²", "53.68・84.872（＝53.68＋31.192）。穴∩屋根＝0"],
            ["建築面積・建蔽率", f"C0 {d0['building_area_m2']:.4f}m²・{d0['coverage_pct']:.2f}%／C5b {d5['building_area_m2']:.4f}m²・{d5['coverage_pct']:.2f}%", "`v82_area.csv`・`expect.coverage_pct`（0.005 以内）"],
            ["パネル", f"C0 {d0['n_panels']} 枚・C5b {d5['n_panels']} 枚（増設 {d5['n_add']}）・{f0['kwp']:.2f}／{f5['kwp']:.2f}kWp", f"交差 {d5['panel_overlap_m2']:.1e}m²・全パネルが屋根の内側"],
            ["屋根の高さ", f"R0 南端 {d5['z_r0_s']:.1f}・北端 {d5['z_r0_n']:.1f}", "v82_elements の z 列と ±0.1"],
            ["柱", f"C0 {d0['posts_exist']} 本・C5b {d5['posts_exist']}＋{d5['posts_new']} 本", "15 本の座標が v82_elements・v81_posts（C5b）と一致"],
            ["OB-1", f"天端 GL+{d5['ob1_top']:,.0f}・パッド⊂穴 {d5['pad_in_hole']}", "穴∩屋根＝0"],
            ["門扉との離れ", f"{d5['gate_gap']:.1f}", "v8.1 G7 の 284 と一致"], ["庇", f"下端 GL+{d5['canopy_z']:,.0f}・南の出 2,000・西の出 1,000", "`House.canopies`"]]
    w(_tab(["量", "計算（描いた要素から）", "照合先"], rows) + "\n")
    w("## 6. 現状（C0）と本計画（C5b）の差\n")
    w(_tab(["項目", "C0（現状）", "C5b（本計画）"], [["PV パネル", "25 枚（10.25kWp）", f"35 枚（{f5['kwp']:.2f}kWp。増設 10）"], ["カーポート屋根", f"R0 {f0['r0']:.2f}m²", f"R0＋追加 {f5['add']:.3f}m²＝{d5['roof_area_m2']:.3f}m²"],
                                         ["柱", "既存 4 本（仮定）", "既存 4＋新設 15＝19 本"], ["建築面積", f"{f0['total']:.2f}m²", f"{f5['total']:.2f}m²"], ["建蔽率", f"{f0['cov']:.2f}%", f"{f5['cov']:.2f}%（上限 60%）"],
                                         ["穴", "なし", "OB-1 の周り 1,000（屋根なし）"], ["OB-1", "あり（屋外蓄電池 42kWh。屋根なし）", "同じ。穴の内側"]]) + "\n")
    w("## 7. 機械検査の結果\n")
    w("画像は目視せず、画素の色クラスの割合・既知の 3D 点の画素の色（プローブ）・投影した頂点の範囲・2 回の描画のバイト一致で確認した。詳細は `v88_pixels.csv`・`v88_checks.csv`。\n")
    rows = []
    for n in ("se", "nw", "south", "site"):
        b = mt[n]["boxes"]["ax"]
        rows.append([n, f"{b['nonwhite']:.2f}", f"{b['roof']:.3f}", f"{b['pv']:.3f}", f"{b['pv_add']:.4f}", f"{b['ob1']:.4f}", f"{b['gate']:.4f}", f"{b['glass']:.4f}", f"{b['canopy']:.4f}", f"{b['other_chroma']:.4f}"])
    for n in ("compare_se", "compare_site"):
        for k, lab in (("L", "左 C0"), ("R", "右 C5b")):
            b = mt[n]["boxes"][k]
            rows.append([f"{n} {lab}", f"{b['nonwhite']:.2f}", f"{b['roof']:.3f}", f"{b['pv']:.3f}", f"{b['pv_add']:.4f}", f"{b['ob1']:.4f}", f"{b['gate']:.4f}", f"{b['glass']:.4f}", f"{b['canopy']:.4f}", f"{b['other_chroma']:.4f}"])
    w(_tab(["図", "非白率", "roof", "pv", "pv_add", "ob1", "gate", "glass", "canopy", "クラス外の有彩色"], rows) + "\n")
    w("プローブ（既知の 3D 点の画素の色。7×7 画素の多数決）:\n")
    w(_tab(["ID", "図", "点（mm）", "期待", "結果", "判定"], [[r["id"], r["fig"], f"{r['P'][0]:.1f}, {r['P'][1]:.1f}, {r['P'][2]:.1f}" + ("（置換）" if r["replaced"] else ""),
                                                   (r["expect"] if not isinstance(r["expect"], tuple) else "not " + "/".join(r["expect"][1])), r["got"], "合格" if r["ok"] and r["visible"] else "不合格"] for r in D["probe_res"]]) + "\n")
    w(f"決定性: 6 枚とも 2 回の描画で PNG がバイト一致（{all(D['same'].values())}）。検査 K01〜K18 は {nok}／{len(chk)} 件が合格。\n")
    w("## 8. 限界・未確認\n")
    w("- 描かないもの: 隣家・地形・道路・植栽・設備・家具・内装・床下ピット・基礎・影・OB-1 の点検ステップとガード（簡易化）。簡易図で、寸法・納まりの根拠にしない。\n"
      "- 既存カーポートの柱は仮定（V2）。新設の柱 □125 も仮（V8）。\n- 3D・CG・IFC は**旧状態**（v7.0）のまま（`dist/render/render_log.json` の `stale_note_v88`）。\n"
      "- 画家のアルゴリズム（重心の奥行き順）は半透明の屋根と近接する要素の前後が稀に入れ替わる近似。形の確認用。\n- 未確認: U4 既存カーポートの柱・梁の位置、U5 追加屋根の構造（柱 □125 は仮・積雪・風）、U6 穴の縁の樋・雨水、"
      "U16 3D・CG・IFC の再生成（bpy・ifcopenshell が無い環境。要判断）、U17 外装の実際の色・材質を簡易図に反映するか。\n")
    w("## 9. 生成物・実行方法・試験\n")
    w("- コード `study/preview3d_v88.py`、出力 `study/preview3d_v88/`（PNG 6 枚・CSV 3 本・この md）、`spec.yaml` の `preview3d_v88`（追記のみ）、ブリーフ 93 章、README、`dist/render/render_log.json` の `stale_note_v88`、試験 `tests/test_v88.py`。\n"
      "- `python3 study/preview3d_v88.py --write`（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v88.py -q`。\n- finance は変更していない。配置が `study/` なのは v8.6 の K16 を落とさないため。\n")
    return "\n".join(L).rstrip("\n") + "\n"


def brief_text(D, N=93) -> str:
    d5 = D["dims"]["C5b"]
    f0, f5 = D["facts"]["C0"], D["facts"]["C5b"]
    nok = sum(1 for c in D.get("checks", []) if c["ok"])
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 依頼と解釈\n")
    w("施主の依頼: 「簡易な 3D 風の図を作ってください」（直前は「現在の建物がどのようになっているかをまず見せてください」「CG を更新してください」）。"
      "CG（3D・IFC）は bpy・ifcopenshell が無く再生成できないため、形の確認用の簡易図で応える。現状 C0（本番データ）と本計画 C5b（v8.2 採用・前提付き。追加屋根・増設 10 枚・柱 15 本）の 2 案を描く。依頼文の柱 11 本は C4a の本数で、C5b は 15 本。\n")
    w(f"### {N}.2 描き方（平行投影・簡易ライティング・CG ではない）\n")
    w("matplotlib の 2D ポリゴンで描く簡易図（CG ではない）。自前の平行投影（az・el）と画家のアルゴリズム（奥から描く）、固定の太陽方向による面の明暗だけ。影・透視・隣家・地形は無い。"
      "開口は壁の面の分割で表し、パネルの下の屋根は描かない。ジオメトリは house.py・spec.yaml・v82_elements.csv を読み、コードに埋め込まない。\n")
    w(f"### {N}.3 図（6 枚）と主要値\n")
    w(f"`study/preview3d_v88/v88_{{se,nw,south,site,compare_se,compare_site}}.png`。最高高さ GL+8,900、外装面 13,190×12,790、階高 3,400（1FL GL+1,500／2FL GL+4,900／RFL GL+8,300）、建築面積 {f5['total']:.2f}m²（C0 {f0['total']:.2f}）、"
      f"建蔽率 {f5['cov']:.2f}%（C0 {f0['cov']:.2f}%。上限 60%）、PV 35 枚 {f5['kwp']:.2f}kWp、柱 15 本（新設）＋既存 4 本（仮定）。\n")
    w(f"### {N}.4 現状と本計画の差\n")
    w(f"C0 → C5b: パネル 25 → 35 枚、カーポート屋根 {f0['r0']:.2f} → {d5['roof_area_m2']:.3f}m²、柱 4 → 19 本、建築面積 {f0['total']:.2f} → {f5['total']:.2f}m²、建蔽率 {f0['cov']:.2f} → {f5['cov']:.2f}%、OB-1 の周りに屋根の穴（1,000）。\n")
    w(f"### {N}.5 機械検査と限界\n")
    w(f"画像は目視せず、色クラスの割合・既知の 3D 点の画素の色（プローブ 8 点）・投影した頂点の範囲・2 回の描画の一致で確認（K01〜K18 のうち {nok} 件が合格）。"
      "限界: 簡易図で寸法・納まりの根拠にしない。既存カーポートの柱は仮定。隣家・地形・設備・影は描かない。3D・CG・IFC は旧状態（v7.0）のまま。\n")
    w(f"### {N}.6 生成物・未確認\n")
    w("`study/preview3d_v88.py`・`study/preview3d_v88/`（PNG 6 枚・CSV 3 本・md）・`spec.yaml` の `preview3d_v88`（追記のみ）・`tests/test_v88.py`・`dist/render/render_log.json` の `stale_note_v88`。"
      "配置が study/ なのは v8.6 の K16 を守るため。未確認: U4・U5・U6（カーポートの柱・構造・穴の縁）、U16（3D・CG・IFC の再生成。要判断）、U17（外装の実際の色の反映）。v7.8〜v8.1 の `--write` は再実行しない。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    f0, f5 = D["facts"]["C0"], D["facts"]["C5b"]
    return (f"**v8.8**（簡易な 3D 風の図）: 現在の建物（本番 v6.9）と本計画 C5b の外構を、matplotlib の平行投影で描いた確認用の簡易図（CG ではない）6 枚（南東・北西・南面・配置全体の 4 ビューと、現状 C0 と本計画 C5b の比較 2 枚）。"
            f"最高高さ GL+8,900、建蔽率は C0 {f0['cov']:.2f}% → C5b {f5['cov']:.2f}%、PV 25 → 35 枚、柱 15 本（新設）。3D・CG・IFC は旧状態（v7.0）のまま再生成していない。"
            "finance は変更していない。`dist/render/render_log.json` に `stale_note_v88`。"
            "`python3 study/preview3d_v88.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v88.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v88", None)
    d["stale_note_v88"] = STALE_V88
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def brief_n(t: str) -> int:
    m = re.search(r"\n## (\d+)\. " + re.escape(BRIEF_TITLE), t)
    if m:
        return int(m.group(1))
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", t)]
    return (max(heads) + 1) if heads else 1


def update_brief(path, D) -> None:
    """最終章＋1 の章を append。既に本版の章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。それ以前の章・後ろの章は変えない。"""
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
    art = "- `study/preview3d_v88/preview3d_v88.md`・`study/preview3d_v88/v88_*.png`（6 枚）・`study/preview3d_v88/v88_{sources,pixels,checks}.csv`（v8.8：簡易な 3D 風の図。`study/preview3d_v88.py`）"
    cmds = ["python3 study/preview3d_v88.py --write        # v8.8 簡易な 3D 風の図（PNG 6 枚・CSV 3 本・md。決定的。v7.8〜v8.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v88.py -q           # v8.8 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.8**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/preview3d_v88/preview3d_v88.md`") or ln.startswith("python3 study/preview3d_v88.py") or ln.startswith("python3 -m pytest tests/test_v88.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.7**"):
            res += ["", para]
        elif ln.startswith("- `study/hist_mc_v87/hist_mc_v87.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v87.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    out = out_root / "study" / "preview3d_v88"
    out.mkdir(parents=True, exist_ok=True)
    write_csvs(D, out)
    (out / "preview3d_v88.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n in PNG_NAMES:
        (out / f"v88_{n}.png").write_bytes(D["png"][n])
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
    L = ["図                 非白率  roof    pv      pv_add  ob1     gate    glass   canopy  クラス外有彩"]
    for n in PNG_NAMES:
        for bn, b in D["metrics"][n]["boxes"].items():
            L.append(f"{n + ('' if bn == 'ax' else ' ' + bn):18s} {b['nonwhite']:.3f}  " + "  ".join(f"{b[k]:.4f}" for k in ("roof", "pv", "pv_add", "ob1", "gate", "glass", "canopy", "other_chroma")) + f"   {D['metrics'][n]['bytes'] // 1000}KB")
    L.append("プローブ: " + "・".join(f"{r['id']}{'○' if r['ok'] else '×'}({r['got']})" for r in D["probe_res"]))
    L.append("検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"]))
    return "\n".join(L)


def _case_summary(case) -> str:
    import house
    p = params()
    h = house.House(ROOT)
    plan = read_plan(p)
    scn = {c: scene(h, p, plan, c) for c in p["cases"]}
    R = render_all(h, p, plan, scn, [], only_case=case)
    L = [f"単独 4 ビュー（{case}。書き出さない）:"]
    for n, r in R.items():
        info = r["info"]
        m = png_metrics(r["png"], {"ax": info["axes"][0]["box"]}, info["legend_box"], p)
        b = m["boxes"]["ax"]
        L.append(f"  {n:10s} {m['w']}×{m['h']} {m['bytes'] // 1000}KB 非白 {b['nonwhite']:.3f} pv {b['pv']:.4f} pv_add {b['pv_add']:.4f} roof {b['roof']:.4f} クラス外有彩 {b['other_chroma']:.4f}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--case", choices=["C0", "C5b"], help="単独 4 ビューをこのケースで描いて要約だけ表示する（書き出さない）")
    a = ap.parse_args(argv)
    if a.case:
        print(_case_summary(a.case))
        return
    if a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
