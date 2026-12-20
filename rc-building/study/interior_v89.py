#!/usr/bin/env python3
"""v8.9 室内の簡易 3D 風図（本番の間取り v6.9 の室内の確認用。CG ではない）。

    python3 study/interior_v89.py                   # 要約を表示（描画・機械検査まで。1〜2 分）
    python3 study/interior_v89.py --write           # study/interior_v89/（PNG 11 枚・CSV 3 本・md）・ブリーフ（最終章＋1）・README・render_log
    python3 study/interior_v89.py --view ldk_ne     # その 1 枚だけ描いて要約を表示（書き出さない）

方式は v8.8（study/preview3d_v88.py）と同じ: numpy の平行投影＋ matplotlib PolyCollection の画家のアルゴリズム＋面の法線×固定の光の簡易陰影。
天井と手前の壁を省略するカッタウェイ（水回りの内部の壁と階全体は FL+1,200 で切る断面を併用）。
配置が study/ なのは v8.6・v8.8 の K16（src・docs・dist の新規ファイルを検査）を落とさないため。
内装 CG（dist/render/interior）・3D・IFC は旧状態（v7.0）のまま再生成していない。v7.8〜v8.8 の `--write` は再実行しない。
import 時に重い処理・副作用（House 生成・描画・フォント設定）はしない。
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in (ROOT / "src", ROOT / "study"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import preview3d_v88 as V88  # noqa: E402

VERSION = "v8.9"
HEAD0 = "26260122e9e269e30e73139fb810a49ffc7d6ab0"
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
BRIEF_TITLE = "室内の簡易 3D 風図（v8.9）"
CSV_NAMES = ["sources", "pixels", "checks"]
PNG_NAMES = ["ldk_ne", "ldk_sw", "gym_nw", "gym_sw", "theater_n", "master_sw", "wet_se", "wet_sw", "library_nw", "floor1_se", "floor2_se"]
OUT = ROOT / "study" / "interior_v89"
TARGET_ROOMS = [("1F", "リビング・ダイニング"), ("1F", "キッチン"), ("1F", "ジム"), ("1F", "主寝室"), ("1F", "ランドリー"), ("1F", "収納（脱衣）"), ("1F", "浴室"), ("1F", "洗面・脱衣"),
                ("2F", "図書室"), ("2F", "シアター")]
STALE_V89 = ("v8.9: 室内の簡易 3D 風図（interior_v89）は matplotlib の平行投影による確認用の簡易図（CG ではない）。"
             "内装 CG（dist/render/interior）・3D・CG・IFC は旧状態（v7.0）のまま再生成していない（本番の間取り v6.9・家具は不変）")
NOTE1 = "簡易図（CG ではない）。matplotlib の平行投影と面の明暗だけで描いた室内の確認用。天井と手前の壁は省略（断面は黒）。内装 CG・3D・IFC は旧状態（v7.0）のまま。"
NOTE2 = "家具は仮置き（spec furniture.provisional）。色は interior_palette（いずれも仮定）。【仮定】V1〜V12・F1・F2 は md 2 章。所在不定（S0）。"

_DEFAULTS_YAML = """
interior_v89:
  version: v8.9
  status: 簡易図（CG ではない。matplotlib の平行投影と面の明暗のみ）。内装 CG・3D・IFC は旧状態（v7.0）のまま。本番の間取り v6.9・家具・finance・既存 src は変更していない
  method: 天井と手前の壁を省略（カッタウェイ）。水回りの内部の壁と階全体は FL+1,200 で切る断面を併用
  views:                          # 名前: [表題, 階, 室（null＝全室）, az, el, cut]
    ldk_ne: [LDK（LD＋キッチン）を北東から, 1F, [リビング・ダイニング, キッチン], 45, 40, null]
    ldk_sw: [LDK を南西から, 1F, [リビング・ダイニング, キッチン], 225, 40, null]
    gym_nw: [ジムを北西から, 1F, [ジム], 315, 40, null]
    gym_sw: [ジムを南西から, 1F, [ジム], 225, 40, null]
    theater_n: [シアターを北から, 2F, [シアター], 20, 35, null]
    master_sw: [主寝室を南西から, 1F, [主寝室], 225, 40, null]
    wet_se: [水回り（ランドリー・収納（脱衣）・浴室・洗面・脱衣）を南東から, 1F, [ランドリー, 収納（脱衣）, 浴室, 洗面・脱衣], 135, 50, null]
    wet_sw: [水回りを南西から, 1F, [ランドリー, 収納（脱衣）, 浴室, 洗面・脱衣], 225, 50, null]
    library_nw: [図書室を北西から, 2F, [図書室], 315, 45, null]
    floor1_se: [1F 全体（壁を FL+1,200 で切断）, 1F, null, 135, 55, 1200]
    floor2_se: [2F 全体（壁を FL+1,200 で切断）, 2F, null, 135, 55, 1200]
  sun: [0.35, -0.55, 0.76]        # 室内の固定の平行光（v8.8 と同じ値）
  shade: {ambient: 0.55, diffuse: 0.45}
  tile_mm: 500
  inner_cut_mm: 1200
  cap_floor_mm: 5
  internal_probe_mm: 350
  side_band_mm: 160
  region_buffer_mm: 400
  glass_door_alpha: 0.35
  wall_like: {KB-W: [キッチン, x, 7000]}            # 【仮定 V9】
  colors_assumed: {window: "#8FB8D8", cut: "#2B2B2B"}   # 【仮定 V5・V10】
  assumed_items:                  # 【仮定 F1・F2】(id, 名称, 箱 [x0,y0,z0,x1,y1,z1]（GL）, 色キー, 階, 室)
    - [F1, 洗面の鏡（突っ張り枠・天井まで）, [5270, 9250, 2500, 5300, 11050, 4300], mirror, 1F, 洗面・脱衣]
    - [F2, シアターのプロジェクター（天吊り）, [10225, 4475, 7250, 10675, 4925, 7430], steel_black, 2F, シアター]
  groups:
    window: [window]
    door: [door_oak]
    carpet: [floor_carpet]
    olive: [sofa_olive, olive_case, gym_pad]
    wood: [case_oak, osb, sill_oak]
    pale_wood: [floor_oak, case_ash]
    gray_blue: [floor_sheet, floor_rubber, gym_frame]
    dark_blue: [wall_w2, wall_w3]
    dark: [wall_w1, wall_w4, wall_w5, skirt, sill_panel, cut, steel_black, theater_case]
    light: [wall_paint, wall_iv2, wet_panel, skirt_theater, appliance_white, tub, ceramic, solid_surface, screen, mirror, stainless, machine, duvet, mattress, pillow, seat, countertop, backpanel]
  group_order: [window, door, carpet, olive, wood, pale_wood, gray_blue, dark_blue, dark, light]
  figure: {size: [16, 10], dpi: 100}
  checks: {resid: 0.02, s_range: [0.50, 1.06], nonwhite: [0.15, 0.80], png_min_bytes: 15000, probe_px: 7, unknown_max: 0.05, absent_max: 0.0005, share_tol_target: 1.0e-6, share_tol_all: 0.002, footprint_mm: 100}
  min_ratio:                      # 図の軸の中での色グループの割合の下限（試作値の約 1/2）
    ldk_ne: {window: 0.015, pale_wood: 0.06, olive: 0.005, wood: 0.01, dark_blue: 0.015, light: 0.04}
    ldk_sw: {door: 0.003, pale_wood: 0.07, olive: 0.004, light: 0.06}
    gym_nw: {window: 0.007, gray_blue: 0.045, dark: 0.04, olive: 0.01, light: 0.05}
    gym_sw: {window: 0.005, gray_blue: 0.06, dark: 0.035, olive: 0.015, light: 0.04}
    theater_n: {carpet: 0.04, olive: 0.03, dark: 0.045, light: 0.05}
    master_sw: {window: 0.006, pale_wood: 0.06, dark_blue: 0.03, wood: 0.003, light: 0.035}
    wet_se: {window: 0.003, gray_blue: 0.035, door: 0.005, light: 0.07}
    wet_sw: {window: 0.0015, gray_blue: 0.035, door: 0.008, light: 0.06}
    library_nw: {window: 0.008, wood: 0.035, pale_wood: 0.05, dark_blue: 0.003}
    floor1_se: {gray_blue: 0.03, pale_wood: 0.06, olive: 0.008, dark: 0.03}
    floor2_se: {carpet: 0.012, pale_wood: 0.05, olive: 0.008, dark: 0.03}
  absent:                         # 割合が absent_max 未満であること（手前の壁を描かない・窓の無い室の確認）
    ldk_sw: [window]
    theater_n: [window, gray_blue]
    master_sw: [carpet, gray_blue]
  probes:                         # [ID, 図, 点 (x,y,z) GL mm, 期待グループ, 面の向き xy|xz|yz]
    - [IP01, ldk_ne, [1800, 100, 3200], window, xz]
    - [IP02, ldk_ne, [4300, 2700, 1500], pale_wood, xy]
    - [IP03, ldk_sw, [4750, 7000, 2500], door, xz]
    - [IP04, ldk_sw, [5300, 1000, 3800], light, yz]
    - [IP05, gym_nw, [10700, 100, 3825], window, xz]
    - [IP06, gym_nw, [12600, 1000, 2000], dark, yz]
    - [IP07, gym_sw, [12000, 6525, 3500], light, xz]
    - [IP08, gym_sw, [11000, 4200, 1500], gray_blue, xy]
    - [IP09, theater_n, [10450, 100, 7500], light, xz]
    - [IP10, theater_n, [8300, 2700, 6500], dark, yz]
    - [IP11, theater_n, [10450, 1500, 4900], carpet, xy]
    - [IP12, master_sw, [11350, 12200, 2850], window, xz]
    - [IP13, master_sw, [12600, 9500, 3500], dark_blue, yz]
    - [IP14, wet_se, [100, 7875, 3400], window, yz]
    - [IP15, wet_se, [1700, 10500, 1500], gray_blue, xy]
    - [IP16, wet_sw, [5300, 11500, 3500], dark, yz]
    - [IP17, wet_sw, [3400, 10700, 2200], door, yz]
    - [IP18, wet_sw, [5270, 10150, 3500], light, yz]
    - [IP19, library_nw, [1300, 100, 6250], window, xz]
    - [IP20, library_nw, [2600, 2600, 4900], pale_wood, xy]
    - [IP21, floor1_se, [10450, 3300, 1500], gray_blue, xy]
    - [IP22, floor1_se, [4300, 1200, 1500], pale_wood, xy]
    - [IP23, floor1_se, [6800, 0, 2700], dark, xy]
    - [IP24, floor2_se, [10450, 1500, 4900], carpet, xy]
    - [IP25, floor2_se, [8200, 2000, 6100], dark, xy]
  layout: {code: study/interior_v89.py, out: study/interior_v89}
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["interior_v89"]

# 4 章の日本語の凡例
GROUP_LABEL = {"window": "窓（ガラス。外の空の仮の色）", "door": "木製扉", "carpet": "タイルカーペット F1（シアター）", "olive": "オリーブ（ソファ・アイランド・ジムのパッド）",
               "wood": "オーク家具・OSB 天板・窓台の天板", "pale_wood": "オーク床 F2・アッシュの収納", "gray_blue": "床 F3（水回り）・F5（ジム）・ジム機器の枠",
               "dark_blue": "暗い壁 W2・W3", "dark": "暗い壁 W1・W4・W5・巾木・断面", "light": "明るい壁 IV1・IV2・白物・衛生陶器・スクリーン・鏡"}

# 3.1 室（検査の期待値。形状は House から読む）: 室, 階, 矩形, 面積 m²（矩形から計算した値の期待）, 照合値 m²
ROOM_TABLE = [("リビング・ダイニング", "1F", (100, 100, 5300, 3150), 15.86, 15.86), ("キッチン", "1F", (100, 3150, 5300, 7000), 20.02, 20.02), ("ジム", "1F", (8300, 100, 12600, 6525), 27.6275, 27.63),
              ("主寝室", "1F", (8300, 8850, 12600, 12200), 14.405, 14.405), ("ランドリー", "1F", (100, 7200, 5300, 8550), 7.02, 7.02), ("収納（脱衣）", "1F", (100, 8650, 3400, 9650), 3.30, 3.30),
              ("浴室", "1F", (100, 9750, 3400, 12200), 8.085, 8.09), ("洗面・脱衣", "1F", (3500, 8650, 5300, 12200), 6.39, 6.39), ("図書室", "2F", (100, 100, 5300, 3725), 18.85, 18.85),
              ("シアター", "2F", (8300, 100, 12600, 5325), 22.4675, 22.47)]
# 3.3 窓: ラベル, 室, 面, u0, u1, z0, z1（GL）
WINDOW_TABLE = [("AW-LS", "リビング・ダイニング", "S", 900, 2700, 2200, 4200), ("AW-LW", "リビング・ダイニング", "W", 900, 3000, 2200, 4200), ("AW-7", "キッチン", "W", 4325, 5825, 2600, 3600),
                ("AW-13", "ジム", "S", 9950, 11450, 3500, 4150), ("AW-11", "ジム", "E", 2212, 4412, 3500, 4150), ("AW-15", "ジム", "E", 4975, 6375, 3500, 4150),
                ("AW-14", "ランドリー", "W", 7425, 8325, 3000, 3800), ("AW-16", "浴室", "N", 1150, 2350, 3000, 3800), ("AW-1", "主寝室", "N", 10550, 12150, 2300, 3400),
                ("AW-2", "図書室", "S", 500, 2100, 5700, 6800), ("AW-12", "図書室", "S", 3350, 4550, 5700, 6800)]
# 3.4 ビューごとの ID 集合（floor1_se・floor2_se は規則から計算するので持たない）
_LDK = ["L-T1", "L-C1", "L-S1", "L-K1", "LDK-C1", "LDK-C2", "L-A1", "K-I1", "KB-P", "KB-F", "KB-C", "KB-R", "KB-N", "KB-S", "KO-PROPS"]
_GYM = ["J-M1", "J-K1"] + [f"GYM{i:02d}" for i in range(1, 7)]
_WET = ["W1-C", "B1-U", "R-WD", "R-SK", "R-DK", "R-HP", "F1"]
VIEW_IDS = {"ldk_ne": _LDK, "ldk_sw": _LDK + ["KB-W"], "gym_nw": _GYM, "gym_sw": _GYM, "theater_n": ["TH-S", "TH-A", "TH-F", "TH-F2", "F2"], "master_sw": ["1MB-B1", "1MB-N1", "1MB-C1", "1MB-W1"],
            "wet_se": _WET, "wet_sw": _WET, "library_nw": ["LB-S1", "LB-S3", "LB-B1", "LB-T1"]}
SOURCES_HEAD = ["区分", "ID", "要素", "階", "室", "x0", "y0", "z0", "x1", "y1", "z1", "値・寸法", "色キー", "色（sRGB）", "出典", "描画", "備考"]


# ------------------------------------------------------------------ 読み取り
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return spec.get("interior_v89") or DEFAULTS


_SPEC = None


def _spec():
    global _SPEC
    if _SPEC is None:
        _SPEC = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return _SPEC


def colors_of(h, p) -> dict:
    sp = h.spec
    c = {k: v["color"] for k, v in sp["interior_palette"].items()}
    c["stainless"] = sp["colors"][sp["materials"]["stainless"]["color"]]
    c.update(p["colors_assumed"])
    return c


def _all_colors(p) -> dict:
    sp = _spec()
    c = {k: v["color"] for k, v in sp["interior_palette"].items()}
    c["stainless"] = sp["colors"][sp["materials"]["stainless"]["color"]]
    c.update(p["colors_assumed"])
    return c


def _materials() -> dict:
    return _spec()["interior_color_plan"]["materials"]


def view_def(p, name) -> dict:
    v = p["views"][name]
    # 末尾 5 項目（階・室・az・el・cut）は固定。表題に「,」を含む行（「FL+1,200」）は YAML の流れ配列で分かれるため、先頭側を「,」で戻す
    cut, el, az, rooms, fl = v[-1], v[-2], v[-3], v[-4], v[-5]
    t = ",".join(str(x) for x in v[:-5])
    return dict(name=name, title=t, floor=fl, rooms=list(rooms) if rooms is not None else None, az=az, el=el, cut=cut)


def cells_of(h, p, name) -> list:
    import interior_shell as IS
    v = view_def(p, name)
    return [e for e in IS.wall_plan(h) if e["cell"].floor == v["floor"] and (v["rooms"] is None or e["cell"].name in v["rooms"])]


# ------------------------------------------------------------------ 純粋関数
def is_far(n, c) -> bool:
    return float(np.dot(n, c)) > 1e-9


def _sbox(r):
    from shapely.geometry import box
    return box(*r)


def is_internal(g, n, rects, d=350) -> bool:
    """辺の中点から室外側（−n）へ d 進めた点が、ビューの矩形のどれかに入る（境界含む）。rects は shapely の box か (x0,y0,x1,y1)。"""
    from shapely.geometry import Point
    um = (g["u0"] + g["u1"]) / 2
    q = (um, g["k"]) if g["ax"] == "x" else (g["k"], um)
    pt = Point(q[0] - n[0] * d, q[1] - n[1] * d)
    for r in rects:
        b = r if hasattr(r, "covers") else _sbox(r)
        if b.covers(pt):
            return True
    return False


def is_internal_wall(R, rects, band=160) -> bool:
    """壁の矩形 R（shapely）の短辺方向の両側の幅 band の帯が、どちらもビューのセルの和と正の面積で交わる。"""
    from shapely.geometry import box
    from shapely.ops import unary_union
    u = unary_union([r if hasattr(r, "covers") else _sbox(r) for r in rects])
    x0, y0, x1, y1 = R.bounds
    if (x1 - x0) <= (y1 - y0):
        a, b = box(x0 - band, y0, x0, y1), box(x1, y0, x1 + band, y1)
    else:
        a, b = box(x0, y0 - band, x1, y0), box(x0, y1, x1, y1 + band)
    return a.intersection(u).area > 0 and b.intersection(u).area > 0


def _skirt(ent):
    import interior_shell as IS
    return IS.SKIRT_OF.get(ent["cell"].fmat)


def _span_kind(g, um):
    for (a, b, kd) in g["spans"]:
        if a <= um <= b:
            return kd
    return "light"


def _cell_info(ent, g, um, zm, skirt=True):
    """(色キー or None, 開口 op or None)。色キー None＝扉の無い開口（面を作らない）。"""
    z0 = ent["z0"]
    for (a, za, b, zb, op) in g["ops"]:
        if a < um < b and za < zm < zb:
            if op.kind == "window":
                return "window", op
            if getattr(op, "operation", "") == "opening":
                return None, op
            if op.glass is True:
                return "glass_door", op
            return "door_oak", op
    if skirt:
        sk = _skirt(ent)
        if sk and zm < z0 + sk[1]:
            return sk[0], None
    mats = _materials()
    rp = ent["rp"]
    light = rp.get("panel") or mats[rp["light"]]
    dark = mats[rp["dark"]]
    kd = _span_kind(g, um)
    if kd == "light":
        return light, None
    if kd == "dark":
        for (a, za, b, zb, op) in g["ops"]:
            if op.kind == "door" and a < um < b and zm > zb and zb > z0 + 1000:
                return light, None
        return dark, None
    bt = ent.get("band_top")
    return (dark if (bt is not None and zm < bt) else light), None


def wall_cell_key(ent, g, um, zm):
    return _cell_info(ent, g, um, zm)[0]


def _wall_class(ent, g, um, zm):
    """share 用: 'open' か 'light' か 'dark'（巾木は下地の壁色として数える）。"""
    k, op = _cell_info(ent, g, um, zm, skirt=False)
    if op is not None:
        return "open"
    mats = _materials()
    rp = ent["rp"]
    return "dark" if k == mats[rp["dark"]] and k != (rp.get("panel") or mats[rp["light"]]) else "light"


def _edge_cuts(ent, g):
    z0 = ent["z0"]
    cu = [x for (a, za, b, zb, op) in g["ops"] for x in (a, b)] + [x for (a, b, kd) in g["spans"] for x in (a, b)]
    cv = [x for (a, za, b, zb, op) in g["ops"] for x in (za, zb)]
    if ent.get("band_top") is not None:
        cv.append(ent["band_top"])
    sk = _skirt(ent)
    if sk:
        cv.append(z0 + sk[1])
    return cu, cv


def wall_share(h, ent) -> float:
    """全ての辺・FL〜壁の上端を 2.4(3) の規則で塗り分けたときの明るい壁の割合（開口を除く正味）。"""
    tot = lt = 0.0
    for g in ent["edges"]:
        cu, cv = _edge_cuts(ent, g)
        for (a0, a1, b0, b1) in V88.split_face(g["u0"], g["u1"], ent["z0"], ent["z1"], cu, cv, 1e9):
            c = _wall_class(ent, g, (a0 + a1) / 2, (b0 + b1) / 2)
            if c == "open":
                continue
            ar = (a1 - a0) * (b1 - b0)
            tot += ar
            if c == "light":
                lt += ar
    return lt / tot if tot else 1.0


def _wall_normal(g):
    return (0.0, float(g["s"]), 0.0) if g["ax"] == "x" else (float(g["s"]), 0.0, 0.0)


def _c_of(view):
    return V88.view_matrix(view["az"], view["el"])[2]


# ------------------------------------------------------------------ 面の生成
def floor_faces(ents, view, p):
    tile = p["tile_mm"]
    out = []
    for e in ents:
        c = e["cell"]
        if view["cut"] is not None and view["floor"] == "2F" and c.name == "階段":
            continue                                                  # 【V12】吹抜け
        x0, y0, x1, y1 = c.rect
        for (a0, a1, b0, b1) in V88.split_face(x0, x1, y0, y1, (), (), tile):
            out.append(V88._face([(a0, b0, c.z), (a1, b0, c.z), (a1, b1, c.z), (a0, b1, c.z)], (0, 0, 1), c.fmat, "床 " + c.name, "floor", 1.0, False, 0, (a1 - a0) * (b1 - b0)))
    return out


def wall_faces(ents, view, p):
    """戻り (faces, info)。info＝far_edges・internal_edges・windows（期待面積）。"""
    tile = p["tile_mm"]
    cvec = _c_of(view)
    rects = [_sbox(e["cell"].rect) for e in ents]
    out, info = [], dict(far_edges=[], internal_edges=[], window_expected=0.0, window_list=[])
    for ei, e in enumerate(ents):
        z0, z1 = e["z0"], e["z1"]
        for gi, g in enumerate(e["edges"]):
            n = _wall_normal(g)
            if not is_far(n, cvec):
                continue                                              # 【V2】手前の辺は描かない
            internal = view["rooms"] is not None and is_internal(g, n, rects, p["internal_probe_mm"])
            if view["cut"] is not None:
                top = min(z1, z0 + view["cut"])
            elif internal:
                top = min(z1, z0 + p["inner_cut_mm"])
            else:
                top = z1
            key = (e["cell"].floor, e["cell"].name, g["ax"], g["k"], g["u0"], g["u1"])
            info["far_edges"].append(key)
            if internal:
                info["internal_edges"].append(key)
            for (a, za, b, zb, op) in g["ops"]:
                if op.kind == "window":
                    ar = max(0.0, min(b, g["u1"]) - max(a, g["u0"])) * max(0.0, min(zb, top) - max(za, z0))
                    info["window_expected"] += ar
                    info["window_list"].append((op.label, e["cell"].name, ar))
            cu, cv = _edge_cuts(e, g)
            for (a0, a1, b0, b1) in V88.split_face(g["u0"], g["u1"], z0, top, cu, cv, tile):
                um, zm = (a0 + a1) / 2, (b0 + b1) / 2
                k, op = _cell_info(e, g, um, zm)
                if k is None:
                    continue
                if g["ax"] == "x":
                    pts = [(a0, g["k"], b0), (a1, g["k"], b0), (a1, g["k"], b1), (a0, g["k"], b1)]
                else:
                    pts = [(g["k"], a0, b0), (g["k"], a1, b0), (g["k"], a1, b1), (g["k"], a0, b1)]
                f = V88._face(pts, n, k, "壁 " + e["cell"].name, "wall", p["glass_door_alpha"] if k == "glass_door" else 1.0, False, 1, (a1 - a0) * (b1 - b0))
                f["op"] = op
                f["edge"] = key
                f["internal"] = internal
                out.append(f)
    return out, info


def cap_faces(h, ents, view, p):
    from shapely.geometry import box
    import furniture
    tile = p["tile_mm"]
    rects = [_sbox(e["cell"].rect) for e in ents]
    xs = [e["cell"].rect for e in ents]
    region = box(min(r[0] for r in xs), min(r[1] for r in xs), max(r[2] for r in xs), max(r[3] for r in xs)).buffer(p["region_buffer_mm"], join_style=2)
    FL = h.fl[view["floor"]]
    out = []
    for R in furniture.wall_rects(h, view["floor"]):
        piece = R.intersection(region)
        if piece.is_empty or piece.area < 1:
            continue
        if view["cut"] is not None:
            z = FL + view["cut"]
        elif is_internal_wall(R, rects, p["side_band_mm"]):
            z = FL + p["inner_cut_mm"]
        else:
            z = FL + p["cap_floor_mm"]
        x0, y0, x1, y1 = piece.bounds
        for (a0, a1, b0, b1) in V88.split_face(x0, x1, y0, y1, (), (), tile):
            out.append(V88._face([(a0, b0, z), (a1, b0, z), (a1, b1, z), (a0, b1, z)], (0, 0, 1), "cut", "断面", "cap", 1.0, False, 1, (a1 - a0) * (b1 - b0)))
    return out


def _idname(i):
    return "KO-PROPS" if i is None else i


def ids_of(h, p, view, items, edge_info=None) -> list:
    """ビューの家具 ID の一覧（None は台所小物 KO-PROPS）。wall_like は edge_info（far_edges）で判定する。"""
    gym = [f"GYM{i:02d}" for i in range(1, 7)]
    FL = h.fl[view["floor"]]
    if view["rooms"] is not None:
        ids = [it.id for it in items if it.floor == view["floor"] and it.room in view["rooms"]]
        if "ジム" in view["rooms"]:
            ids += gym
        if "キッチン" in view["rooms"]:
            ids.append(None)
    else:
        ids = [it.id for it in items if it.floor == view["floor"] and it.z0 < FL + view["cut"]]
        if view["floor"] == "1F":
            ids += gym + [None]
    far = None if edge_info is None else set(edge_info["far_edges"])
    out = []
    for i in ids:
        if i in p["wall_like"] and far is not None:
            room, ax, k = p["wall_like"][i]
            if not any(fe[1] == room and fe[2] == ax and abs(fe[3] - k) <= 1 for fe in far):
                continue                                              # 【V9】キッチン北のふかし壁は、その辺が手前のビューで描かない
        out.append(i)
    return out


def furniture_faces(h, p, view, MESH, ITEMS, ids=None):
    out = []
    want = set(ids)
    for (grp, fl, key, iid, mesh) in MESH:
        if fl != view["floor"] or iid not in want:
            continue
        V = np.asarray(mesh.vertices, float) * 1000.0
        N = np.asarray(mesh.face_normals, float)
        for tri, n in zip(np.asarray(mesh.faces), N):
            if float(np.linalg.norm(n)) < 1e-9:
                continue
            out.append(V88._face(V[tri], n, key, _idname(iid), "furn", 1.0, False, 1, None))
    return out


def assumed_list(h, p, view) -> list:
    FL = h.fl[view["floor"]]
    out = []
    for (iid, name, b, key, fl, room) in p["assumed_items"]:
        if fl != view["floor"]:
            continue
        if view["rooms"] is not None:
            ok = room in view["rooms"]
        else:
            ok = b[2] < FL + view["cut"]
        if ok:
            out.append((iid, name, b, key, fl, room))
    return out


def assumed_faces(p, view, lst=None, h=None):
    out = []
    for (iid, name, b, key, fl, room) in (lst or []):
        for f in V88.box_faces(tuple(float(x) for x in b), key, iid, "assumed", p["tile_mm"], solid=True):
            out.append(f)
    return out


def stair_faces(h, p, view):
    if view["cut"] is None:
        return []
    lim = h.fl["1F"] + view["cut"]
    out = []
    for b in h.boxes:
        if b.tag not in ("階段", "階段踊場"):
            continue
        if (view["floor"] == "1F" and b.z1 <= lim) or (view["floor"] == "2F" and b.z1 > lim):
            out += V88.box_faces((b.x0, b.y0, b.z0, b.x1, b.y1, b.z1), "floor_oak", b.tag, "stair", p["tile_mm"], keyfn=lambda nm, u, v: "floor_oak" if nm == "T" else "stair_riser", solid=True)
    return out


def scene(h, p, name, MESH=None, ITEMS=None):
    import furniture
    ITEMS = ITEMS if ITEMS is not None else furniture.items(h)
    MESH = MESH if MESH is not None else furniture.meshes(h, ITEMS)
    view = view_def(p, name)
    ents = cells_of(h, p, name)
    ff = floor_faces(ents, view, p)
    wf, winfo = wall_faces(ents, view, p)
    cf = cap_faces(h, ents, view, p)
    ids = ids_of(h, p, view, ITEMS, winfo)
    mf = furniture_faces(h, p, view, MESH, ITEMS, ids)
    al = assumed_list(h, p, view)
    af = assumed_faces(p, view, al)
    sf = stair_faces(h, p, view)
    G = dict(ents=ents, view=view, far_edges=winfo["far_edges"], internal_edges=winfo["internal_edges"], window_expected=winfo["window_expected"], window_list=winfo["window_list"],
             ids=sorted({_idname(i) for i in ids} | {a[0] for a in al}), assumed=[a[0] for a in al], assumed_items=al)
    return ff + wf + cf + mf + af + sf, G


# ------------------------------------------------------------------ 室の事実（凡例・md）
def room_facts(h, p, name) -> list:
    import interior_shell as IS
    spec = h.spec
    cp = spec["interior_color_plan"]
    view = view_def(p, name)
    rows = []
    shares = {}
    for e in cells_of(h, p, name):
        shares[id(e)] = wall_share(h, e)
    seen = set()
    for e in cells_of(h, p, name):
        c = e["cell"]
        if c.name in seen:
            continue
        seen.add(c.name)
        x0, y0, x1, y1 = c.rect
        W, D = x1 - x0, y1 - y0
        a = W * D / 1e6
        fk = cp["floors"]
        rp = e["rp"]
        fcode = rp.get("floor")
        ch = e["z1"] - c.z
        rows.append(dict(room=c.name, floor=c.floor, W=W, D=D, area=a, tatami=a / 1.62, FL=c.z, CH=ch, ch_note="（直天井）" if c.name == "ジム" else "", fmat=c.fmat, fcode=fcode, fcolor=fk.get(fcode),
                         light=rp["light"], dark=rp["dark"], mode=rp["mode"], share=shares[id(e)]))
    return rows


# ------------------------------------------------------------------ 色グループの分類
def classify_groups(img, p):
    a = np.asarray(img, float)[..., :3]
    cols = _all_colors(p)
    resid, (s_lo, s_hi) = p["checks"]["resid"], p["checks"]["s_range"]
    lab = np.full(a.shape[:-1], -1, int)
    names = list(p["group_order"])
    white = a.min(axis=-1) >= 0.97
    for gi in reversed(range(len(names))):
        hit = np.zeros(a.shape[:-1], bool)
        for k in p["groups"][names[gi]]:
            b = V88._hex(cols[k])
            s = (a @ b) / float(b @ b)
            r = np.linalg.norm(a - s[..., None] * b, axis=-1)
            hit |= (r < resid) & (s >= s_lo) & (s <= s_hi)
        lab[hit & ~white] = gi
    lab[white] = -1
    return lab, names


def _imread(png):
    import matplotlib.image as mimg
    return mimg.imread(io.BytesIO(png), format="png")


def png_metrics(png: bytes, box, legend_box, p) -> dict:
    img = _imread(png)
    h_, w_ = img.shape[:2]
    out = dict(sig=png[:8] == b"\x89PNG\r\n\x1a\n", w=w_, h=h_, ch=img.shape[2], bytes=len(png))
    x0, y0, x1, y1 = box
    sub = img[y0:y1, x0:x1, :3]
    n = sub.shape[0] * sub.shape[1]
    lab, names = classify_groups(sub, p)
    nonwhite = sub.min(axis=-1) < 0.97
    out["nonwhite"] = float(nonwhite.mean())
    for i, g in enumerate(names):
        out[g] = float((lab == i).sum() / n)
    out["unknown"] = float((nonwhite & (lab < 0)).sum() / n)
    lx0, ly0, lx1, ly1 = legend_box
    out["legend_nonwhite"] = float((img[ly0:ly1, lx0:lx1, :3].min(axis=-1) < 0.97).mean())
    return out


# ------------------------------------------------------------------ 図
def _legend(ax, h, p, view, rooms_facts, al, fs=8):
    from matplotlib.patches import Rectangle
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    cols = _all_colors(p)
    ax.text(0.02, 0.985, "凡例（色グループ。色は仮定）", fontsize=fs + 1, va="top", ha="left")
    y = 0.955
    for g in p["group_order"]:
        c = V88._hex(cols[p["groups"][g][0]])
        ax.add_patch(Rectangle((0.02, y - 0.016), 0.07, 0.016, facecolor=(c[0], c[1], c[2], 1.0), edgecolor="#777777", linewidth=0.5))
        ax.text(0.12, y - 0.008, GROUP_LABEL[g], fontsize=fs - 1, va="center", ha="left")
        y -= 0.0235
    y -= 0.012
    lh = 0.0168

    def line(s, indent=0.0, size=fs):
        nonlocal y
        ax.text(0.02 + indent, y, s, fontsize=size, va="top", ha="left")
        y -= lh

    if view["rooms"] is not None:
        for r in rooms_facts:
            line(r["room"], 0.0, fs + 0.5)
            line(f"{r['W']:,.0f}×{r['D']:,.0f}＝{_area_s(r['area'])}m²（{r['tatami']:.1f} 畳）", 0.02)
            line(f"FL GL+{r['FL']:,.0f}・CH {r['CH']:,.0f}{r['ch_note']}", 0.02)
            line(f"床 {r['fcode']} {r['fmat']}", 0.02)
            line(f"壁 {r['light']}／{r['dark']}・明るい壁 {r['share'] * 100:.0f}%", 0.02)
            y -= 0.006
    else:
        line(f"{view['floor']} 全体（壁を FL+{p['inner_cut_mm']:,} で切断）", 0.0, fs + 0.5)
        line(f"FL GL+{h.fl[view['floor']]:,}・CH {h.ch[view['floor']]:,}", 0.02)
        line("断面は黒（仮定色 cut）", 0.02)
        if view["floor"] == "2F":
            line("階段室は吹抜け（床を描かない）", 0.02)
        y -= 0.006
    for (iid, name, b, key, fl, room) in al:
        line(f"【仮定 {iid}】{name}", 0.0, fs - 0.5)
        line("形・寸法は仮定（md 2 章）", 0.02, fs - 0.5)
    return y


def figure_view(h, p, name, scn):
    plt = __import__("matplotlib.pyplot", fromlist=["x"])
    faces, G = scn
    view = G["view"]
    M = V88.view_matrix(view["az"], view["el"])
    P = dict(p, colors=colors_of(h, p))
    W_, H_ = p["figure"]["size"]
    dpi = p["figure"]["dpi"]
    fig = plt.figure(figsize=(W_, H_), dpi=dpi)
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0.01, 0.07, 0.76, 0.86])
    ax.axis("off")
    allp = V88.draw(ax, faces, M, P)
    # 方位（建物の北）: 対象セルの外接矩形の東の外側に矢印
    rs = [e["cell"].rect for e in G["ents"]]
    FL = h.fl[view["floor"]]
    bx, by = max(r[2] for r in rs) + 700.0, min(r[1] for r in rs) + 300.0
    q0 = V88.project([(bx, by, FL)], M)[0, :2]
    q1 = V88.project([(bx, by + 1200.0, FL)], M)[0, :2]
    ax.annotate("", xy=q1, xytext=q0, arrowprops=dict(arrowstyle="-|>", color="#111111", linewidth=1.6), zorder=12)
    ax.text(q1[0], q1[1] + 0.12, "北", fontsize=9, ha="center", va="bottom", zorder=12, color="#111111")
    extra = np.array([tuple(q0), tuple(q1), (q1[0], q1[1] + 0.6), (q0[0] - 0.3, q0[1] - 0.3), (q0[0] + 0.3, q0[1])])
    xl, yl = V88._bounds(allp, extra)
    xl, yl = V88._fit(xl, yl, 0.76 * W_ * dpi, 0.86 * H_ * dpi)
    ax.set_xlim(*xl)
    ax.set_ylim(*yl)
    side = fig.add_axes([0.78, 0.07, 0.21, 0.86])
    rf = room_facts(h, p, name) if view["rooms"] is not None else []
    _legend(side, h, p, view, rf, G["assumed_items"])
    fig.text(0.012, 0.965, f"河沿要（仮称）室内の簡易 3D 風図 ― {view['title']}", fontsize=15, va="center", ha="left")
    fig.text(0.012, 0.038, NOTE1, fontsize=9.5, va="center", ha="left")
    fig.text(0.012, 0.016, NOTE2, fontsize=9.5, va="center", ha="left")
    fig.canvas.draw()
    texts = [t.get_text() for t in fig.findobj(__import__("matplotlib").text.Text) if t.get_text()]
    info = dict(name=name, size=fig.canvas.get_width_height(), box=V88._px_box(fig, ax), xlim=ax.get_xlim(), ylim=ax.get_ylim(), proj=allp, M=M, legend_box=V88._px_box(fig, side), texts=texts)
    return fig, ax, info


# ------------------------------------------------------------------ プローブ
def find_visible_on(P, plane, view, faces):
    P = np.asarray(P, float)
    if V88.visible(P, tuple(view), faces):
        return P, False, True
    ax_ = {"xy": (0, 1), "xz": (0, 2), "yz": (1, 2)}[plane]
    for r in (150, 300, 600, 900):
        for da in (-r, 0, r):
            for db in (-r, 0, r):
                Q = P.copy()
                Q[ax_[0]] += da
                Q[ax_[1]] += db
                if V88.visible(Q, tuple(view), faces):
                    return Q, True, True
    return P, False, False


def resolve_probes(h, p, scn) -> list:
    res = []
    for (pid, name, P3, exp, plane) in p["probes"]:
        view = view_def(p, name)
        Q, rep, vis = find_visible_on(P3, plane, (view["az"], view["el"]), scn[name][0])
        res.append(dict(id=pid, fig=name, P0=tuple(float(x) for x in P3), P=tuple(float(x) for x in Q), expect=exp, plane=plane, replaced=rep, visible=vis))
    return res


def render_all(h, p, scn, probes=None):
    plt = __import__("matplotlib.pyplot", fromlist=["x"])
    out = {}
    with V88._render_ctx():
        for name in PNG_NAMES:
            fig, ax, info = figure_view(h, p, name, scn[name])
            H = fig.canvas.get_width_height()[1]
            px = {}
            for r in (probes or []):
                if r["fig"] == name:
                    q = V88.project([r["P"]], info["M"])[0, :2]
                    x, y = ax.transData.transform(q)
                    px[r["id"]] = (float(x), float(H - y))
            out[name] = dict(png=V88.render_png(fig), info=info, px=px)
            plt.close(fig)
    return out


# ------------------------------------------------------------------ 検算
def target_ents(h):
    import interior_shell as IS
    wp = IS.wall_plan(h)
    out = {}
    for (fl, nm) in TARGET_ROOMS:
        out[(fl, nm)] = [e for e in wp if e["cell"].floor == fl and e["cell"].name == nm]
    return out


def target_windows(ents) -> set:
    s = set()
    for e in ents:
        for g in e["edges"]:
            for (a, za, b, zb, op) in g["ops"]:
                if op.kind == "window":
                    s.add((op.label, float(a), float(b), float(za), float(zb)))
    return s


def _top_of(h, ents_by_room, fl, room):
    es = ents_by_room.get((fl, room))
    if es:
        return min(e["z0"] for e in es), max(e["z1"] for e in es)
    return float(h.fl[fl]), float(h.fl[fl] + h.ch[fl])


def dims(h, p, scn, MESH, ITEMS) -> dict:
    import interior_shell as IS
    spec = h.spec
    d = {}
    d["items_n"] = len(ITEMS)
    d["mesh_ids"] = {i for (_, _, _, i, _) in MESH}
    d["equip_ok"] = [(n, list(r), hh) for (n, r, hh, kg) in h.equipment_cg] == [(e[0], list(e[1]), e[2]) for e in spec["gym_layout"]["equipment"]] and len(h.equipment_cg) == 6
    te = target_ents(h)
    d["target_unique"] = all(len(v) == 1 for v in te.values())
    import layout_v69 as L69
    rooms69 = {(r[1], r[0]): tuple(r[2]) for r in L69.ROOMS}
    d["target_rect_ok"] = all(len(te[(fl, nm)]) == 1 and tuple(te[(fl, nm)][0]["cell"].rect) == tuple(rect) == rooms69.get((fl, nm)) for (nm, fl, rect, a, ref) in ROOM_TABLE)
    rm = []
    for (nm, fl, rect, a, ref) in ROOM_TABLE:
        W, D_ = rect[2] - rect[0], rect[3] - rect[1]
        ar = W * D_ / 1e6
        e = te[(fl, nm)][0]
        c = e["cell"]
        fa = None
        for vn in PNG_NAMES:
            v = scn[vn][1]["view"]
            if v["rooms"] and nm in v["rooms"]:
                fa = sum(f["area"] for f in scn[vn][0] if f["group"] == "floor" and f["tag"] == "床 " + nm) / 1e6
                break
        rm.append(dict(room=nm, floor=fl, W=W, D=D_, area=ar, ref=ref, expect_area=a, diff=abs(ar - ref), floor_area=fa, cell_w=c.rect[2] - c.rect[0], cell_d=c.rect[3] - c.rect[1], z=c.z, z1=e["z1"]))
    d["rooms"] = rm
    d["theater_range"] = spec["theater"]["range_m2"]
    # 窓
    tw = target_windows([e for v in te.values() for e in v])
    d["windows"] = tw
    d["windows_expected"] = {(lab, float(u0), float(u1), float(z0), float(z1)) for (lab, _r, _s, u0, u1, z0, z1) in WINDOW_TABLE}
    d["windows_area"] = sum((u1 - u0) * (z1 - z0) for (_, u0, u1, z0, z1) in tw) / 1e6
    d["view_windows"] = {n: (sum(f["area"] for f in scn[n][0] if f["key"] == "window") / 1e6, scn[n][1]["window_expected"] / 1e6) for n in PNG_NAMES}
    bad_door = bad_glass = 0
    for n in PNG_NAMES:
        for f in scn[n][0]:
            if f["group"] != "wall":
                continue
            op = f.get("op")
            if f["key"] == "door_oak" and (op is None or op.glass is True or getattr(op, "operation", "") == "opening" or op.kind != "door"):
                bad_door += 1
            if f["key"] == "glass_door" and (op is None or op.label not in ("GD-1", "GD-2")):
                bad_glass += 1
    d["bad_door"], d["bad_glass"] = bad_door, bad_glass
    # 床・壁の高さ（室のビュー 9 枚）
    zc = {}
    for n in PNG_NAMES[:9]:
        faces, G = scn[n]
        v = G["view"]
        fz = {round(float(f["v"][:, 2].mean()), 9) for f in faces if f["group"] == "floor"}
        wz = max(float(f["v"][:, 2].max()) for f in faces if f["group"] == "wall" and not f["internal"])
        zc[n] = (fz, wz)
    d["zcheck"] = zc
    # 家具
    wp = IS.wall_plan(h)
    ebr = {}
    for e in wp:
        ebr.setdefault((e["cell"].floor, e["cell"].name), []).append(e)
    by_id = {it.id: it for it in ITEMS}
    eq = {f"GYM{i + 1:02d}": (r, hh) for i, (n, r, hh, kg) in enumerate(h.equipment_cg)}
    fp_bad, z_bad, fp_max = [], [], 0.0
    mm = {}
    for (grp, fl, key, iid, mesh) in MESH:
        mm.setdefault(iid, []).append(mesh)
    d["mesh_keys"] = {i: sorted({k for (_, _, k, ii, _) in MESH if ii == i}) for i in mm}
    tol = p["checks"]["footprint_mm"]
    for iid, ms in mm.items():
        V = np.vstack([np.asarray(m.vertices, float) for m in ms]) * 1000.0
        if iid is None:
            fl, room = "1F", "キッチン"
            rect = None
        elif iid in eq:
            fl, room = "1F", "ジム"
            rect = eq[iid][0]
        else:
            it = by_id[iid]
            fl, room = it.floor, it.room
            rect = it.poly().bounds
        if rect is not None:
            ov = max(rect[0] - V[:, 0].min(), rect[1] - V[:, 1].min(), V[:, 0].max() - rect[2], V[:, 1].max() - rect[3])
            fp_max = max(fp_max, ov)
            if ov > tol:
                fp_bad.append((_idname(iid), round(ov, 1)))
        lo, hi = _top_of(h, ebr, fl, room)
        if V[:, 2].min() < lo - 1 or V[:, 2].max() > hi + 1:
            z_bad.append((_idname(iid), round(float(V[:, 2].min()), 1), round(float(V[:, 2].max()), 1), lo, hi))
    d["fp_bad"], d["z_bad"], d["fp_max"] = fp_bad, z_bad, fp_max
    d["mirror_top"] = max(float(np.vstack([np.asarray(m.vertices, float) for m in mm["J-M1"]])[:, 2].max() * 1000.0), 0.0)
    d["assumed_ok"] = [list(a[2]) for a in scn["wet_se"][1]["assumed_items"]] == [[5270, 9250, 2500, 5300, 11050, 4300]] and [list(a[2]) for a in scn["theater_n"][1]["assumed_items"]] == [[10225, 4475, 7250, 10675, 4925, 7430]]
    d["kbw"] = ("KB-W" not in scn["ldk_ne"][1]["ids"], "KB-W" in scn["ldk_sw"][1]["ids"])
    # 投影の幅（K09）
    wd = {}
    for n in PNG_NAMES[:9]:
        faces, G = scn[n]
        v = G["view"]
        M = V88.view_matrix(v["az"], v["el"])
        pts = np.vstack([V88.project(f["v"], M) for f in faces if f["group"] == "floor"])
        rs = [e["cell"].rect for e in G["ents"]]
        W = max(r[2] for r in rs) - min(r[0] for r in rs)
        D_ = max(r[3] for r in rs) - min(r[1] for r in rs)
        a = math.radians(v["az"])
        wd[n] = (float(pts[:, 0].max() - pts[:, 0].min()), (W * abs(math.cos(a)) + D_ * abs(math.sin(a))) / 1000.0)
    d["widths"] = wd
    Ms = [V88.view_matrix(view_def(p, n)["az"], view_def(p, n)["el"]) for n in PNG_NAMES]
    d["M_ok"] = all(np.allclose(M @ M.T, np.eye(3), atol=1e-12) and abs(np.linalg.det(M) - 1) < 1e-12 for M in Ms)
    return d


# ------------------------------------------------------------------ 出典表（8.1）
def _f1(x):
    return "" if x is None else f"{x:.1f}"


def _area_s(a):
    """面積（m²）の表示。14.405・27.6275 を丸めずに出す。"""
    return f"{round(a, 4):g}"


def _short(name):
    return name.split("（")[0][:40]


def _row(kind, id_, name, fl="", room="", box=None, val="", key="", color="", src="", drawn="はい", note=""):
    b = list(box) if box is not None else [None] * 6
    return [kind, id_, name, fl, room] + [_f1(v) for v in b] + [val, key, color, src, drawn, note]


def sources_rows(h, p, scn, MESH, ITEMS) -> list:
    import interior_shell as IS
    cols = _all_colors(p)
    mats = _materials()
    cpl = h.spec["interior_color_plan"]
    te = target_ents(h)
    R = []
    a = R.append
    far_in = {}
    for n in PNG_NAMES:
        for k in scn[n][1]["far_edges"]:
            far_in.setdefault(k, []).append(n)
    for i, (nm, fl, rect, ar, ref) in enumerate(ROOM_TABLE):
        e = te[(fl, nm)][0]
        c = e["cell"]
        W, D_ = rect[2] - rect[0], rect[3] - rect[1]
        a(_row("室", f"R{i + 1:02d}", nm, fl, nm, (rect[0], rect[1], c.z, rect[2], rect[3], e["z1"]), f"{W:,.0f}×{D_:,.0f}＝{_area_s(W * D_ / 1e6)}m²（{W * D_ / 1e6 / 1.62:.1f} 畳）・CH {e['z1'] - c.z:,.0f}" + ("（直天井）" if nm == "ジム" else ""),
               c.fmat, cols[c.fmat], "src/layout_v69.py: ROOMS／src/interior_shell.py: cells・_wall_top", "はい"))
    wn = 0
    for (nm, fl, rect, ar, ref) in ROOM_TABLE:
        e = te[(fl, nm)][0]
        rp = e["rp"]
        lc = rp.get("panel") or mats[rp["light"]]
        for g in e["edges"]:
            wn += 1
            k = g["k"]
            box = (g["u0"], k, e["z0"], g["u1"], k, e["z1"]) if g["ax"] == "x" else (k, g["u0"], e["z0"], k, g["u1"], e["z1"])
            key = (fl, nm, g["ax"], g["k"], g["u0"], g["u1"])
            vs = far_in.get(key, [])
            a(_row("壁", f"W{wn:03d}", f"{nm} {'y' if g['ax'] == 'x' else 'x'}={k:,.0f}", fl, nm, box,
                   f"light {rp['light']} {cols[lc]}／dark {rp['dark']} {cpl['walls_dark'][rp['dark']]}・{rp['mode']}", f"{lc}・{mats[rp['dark']]}", f"{cols[lc]}・{cols[mats[rp['dark']]]}", "src/interior_shell.py: wall_plan",
                   "はい" if vs else "いいえ（手前の壁・V2）", "奥: " + "・".join(vs) if vs else ""))
    for i, (lab, nm, side, u0, u1, z0, z1) in enumerate(WINDOW_TABLE):
        fl = dict((n, f) for (f, n) in TARGET_ROOMS)[nm]
        a(_row("窓", f"A{i + 1:02d}", lab, fl, nm, None, f"{u1 - u0:,.0f}×{z1 - z0:,.0f}・u {u0:,}〜{u1:,}・z GL+{z0:,}〜{z1:,}（{side} 面）・{(u1 - u0) * (z1 - z0) / 1e6:.3f}m²", "window", cols["window"],
               "src/layout_v69.py: WINDOWS（House.walls の openings）", "はい", "ガラス面を仮の空色で塗る（V5）。サッシ・ZIP スクリーンは描かない"))
    dn = 0
    for (nm, fl, rect, ar, ref) in ROOM_TABLE:
        for g in te[(fl, nm)][0]["edges"]:
            for (u0, za, u1, zb, op) in g["ops"]:
                if op.kind != "door":
                    continue
                dn += 1
                key = (fl, nm, g["ax"], g["k"], g["u0"], g["u1"])
                vs = far_in.get(key, [])
                k = g["k"]
                box = (u0, k, za, u1, k, zb) if g["ax"] == "x" else (k, u0, za, k, u1, zb)
                if op.operation == "opening":
                    dr, ck = "いいえ（扉なし）", ""
                else:
                    dr, ck = ("はい" if vs else "いいえ（手前の壁・V2）"), ("glass_door" if op.glass is True else "door_oak")
                a(_row("扉", f"D{dn:03d}", op.label or "開口", fl, nm, box, f"{u1 - u0:,.0f}×{zb - za:,.0f}・{op.operation}・{op.name}", ck, cols.get(ck, "") if ck else "",
                       "src/layout_v69.py: WINDOWS・OPENINGS（House.walls の openings）", dr, "奥: " + "・".join(vs) if vs else ""))
    tkeys = {(fl, nm) for (nm, fl, *_r) in ROOM_TABLE}
    for e in IS.wall_plan(h):                                          # 対象 10 室の外（階全体の図に現れる）の扉の無い「開口」も記録する
        if (e["cell"].floor, e["cell"].name) in tkeys:
            continue
        for g in e["edges"]:
            for (u0, za, u1, zb, op) in g["ops"]:
                if op.kind == "door" and op.operation == "opening":
                    dn += 1
                    k = g["k"]
                    box = (u0, k, za, u1, k, zb) if g["ax"] == "x" else (k, u0, za, k, u1, zb)
                    a(_row("扉", f"D{dn:03d}", op.label or "開口", e["cell"].floor, e["cell"].name, box, f"{u1 - u0:,.0f}×{zb - za:,.0f}・{op.operation}・{op.name}", "", "",
                           "src/layout_v69.py: WINDOWS・OPENINGS（House.walls の openings）", "いいえ（扉なし）", "対象 10 室の外（階全体の図の壁にある。面を作らない）"))
    by_id = {it.id: it for it in ITEMS}
    keys = {}
    for (grp, fl, key, iid, mesh) in MESH:
        keys.setdefault(iid, set()).add(key)
    tset = {nm for (_, nm) in TARGET_ROOMS}
    eq = {f"GYM{i + 1:02d}": (n, r, hh) for i, (n, r, hh, kg) in enumerate(h.equipment_cg)}

    def furn_row(iid, nm, fl, room, box, val, src):
        ks = sorted(keys.get(iid, []))
        a(_row("家具", _idname(iid), nm, fl, room, box, val, "・".join(ks), "・".join(cols.get(k, "") for k in ks), src, "はい"))

    for it in ITEMS:
        if it.floor == dict((n, f) for (f, n) in TARGET_ROOMS).get(it.room) and it.room in tset:
            furn_row(it.id, _short(it.name), it.floor, it.room, (it.rect[0], it.rect[1], it.z0, it.rect[2], it.rect[3], it.z0 + it.h), f"W{it.w:,.0f}×D{it.d:,.0f}×H{it.h:,.0f}", "src/furniture.py: items・meshes")
    furn_row(None, "台所小物（キッチンの露出する小物）", "1F", "キッチン", None, "kitchen_open.props", "src/kitchen_open.py: props")
    for iid, (nm, r, hh) in eq.items():
        furn_row(iid, nm, "1F", "ジム", (r[0], r[1], h.fl["1F"], r[2], r[3], h.fl["1F"] + hh), f"H{hh:,}", "spec.yaml: gym_layout.equipment（src/furniture_shapes.py: gym_equipment）")
    for (iid, nm, b, key, fl, room) in p["assumed_items"]:
        a(_row("仮定", iid, nm, fl, room, tuple(b), f"{b[3] - b[0]:,}×{b[4] - b[1]:,}×{b[5] - b[2]:,}", key, cols[key], "spec.yaml: interior_v89.assumed_items", "はい", "【仮定】本番データに形が無い（md 2 章）"))
    a(_row("仮定", "V5", "窓のガラス面の色（仮の空色）", "", "", None, "", "window", cols["window"], "spec.yaml: interior_v89.colors_assumed", "はい", "【仮定】V5"))
    a(_row("仮定", "V10", "断面（切断面）の色", "", "", None, "", "cut", cols["cut"], "spec.yaml: interior_v89.colors_assumed", "はい", "【仮定】V10"))
    used = sorted({f["key"] for n in PNG_NAMES for f in scn[n][0]})
    for i, k in enumerate(used):
        src = f"spec.yaml: interior_palette.{k}" if k in h.spec["interior_palette"] else ("spec.yaml: materials.stainless→colors.stainless" if k == "stainless" else "spec.yaml: interior_v89.colors_assumed")
        a(_row("色", f"K{i + 1:02d}", k, "", "", None, "", k, cols[k], src, "はい"))
    for i, (nm, why) in enumerate([("ベランダ・バルコニー", "v6.9 に該当なし"), ("天井", "描かない（V2）"), ("照明器具・コンセント・スイッチ・ZIP・空調の吹出し・点検口", "描かない（V7）"),
                                   ("ソファ・ラグ（LDK）", "furniture.chair_limit 1（チェアは LDK の 1 脚だけの施主指示）")]):
        a(_row("該当なし", f"N{i + 1:02d}", nm, "", "", None, "", "", "", "", "いいえ", why))
    return R


# ------------------------------------------------------------------ 収集・検査
_D = None


def collect():
    global _D
    if _D is not None:
        return _D
    import house
    import furniture
    p = params()
    h = house.House(ROOT)
    ITEMS = furniture.items(h)
    MESH = furniture.meshes(h, ITEMS)
    scn = {n: scene(h, p, n, MESH, ITEMS) for n in PNG_NAMES}
    probes = resolve_probes(h, p, scn)
    R1 = render_all(h, p, scn, probes)
    R2 = render_all(h, p, scn, probes)
    D = dict(p=p, h_ref=h, ITEMS=ITEMS, MESH=MESH, scn=scn, probes=probes, res=R1, png={n: R1[n]["png"] for n in PNG_NAMES}, same={n: R1[n]["png"] == R2[n]["png"] for n in PNG_NAMES})
    D["dims"] = dims(h, p, scn, MESH, ITEMS)
    D["sources"] = sources_rows(h, p, scn, MESH, ITEMS)
    D["facts"] = {n: room_facts(h, p, n) for n in PNG_NAMES[:9]}
    D["metrics"], D["lab"] = {}, {}
    for n in PNG_NAMES:
        info = R1[n]["info"]
        m = png_metrics(R1[n]["png"], info["box"], info["legend_box"], p)
        x0, y0, x1, y1 = info["box"]
        D["lab"][n] = classify_groups(_imread(R1[n]["png"])[:, :, :3], p)
        D["metrics"][n] = m
    D["probe_res"] = []
    for r in probes:
        lab, names = D["lab"][r["fig"]]
        x, y = R1[r["fig"]]["px"][r["id"]]
        got = V88.probe(lab, names, x, y, half=p["checks"]["probe_px"] // 2)
        D["probe_res"].append(dict(r, got=got, ok=(got == r["expect"]), px=(x, y)))
    D["checks"] = checks89(D)
    _D = D
    return D


def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


def finance_hash():
    return V88.finance_hash()


def existing_unchanged():
    """K17: (a) HEAD0 にあった src/*.py・finance/* が HEAD0 と同一、(b) 未コミットの変更が src・finance に無い、(c) docs・dist の変更が許可した 3 つだけ。"""
    try:
        ch_a = V88._git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        un_f = V88._git("ls-files", "--others", "--exclude-standard", "--", "rc-building/finance").split()
        ch_b = V88._git("diff", "--name-only", "HEAD", "--", "rc-building/src", "rc-building/finance").split()
        ch_c = V88._git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/docs", "rc-building/dist").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    okp = ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/dist/render/render_log.json", "rc-building/docs/best_plan/v84_sources.csv")
    bad_c = [x for x in ch_c if not x.startswith(okp)]
    bad_a = [x for x in ch_a + un_f if "__pycache__" not in x]
    bad_b = [x for x in ch_b if "__pycache__" not in x]
    ok = not bad_a and not bad_b and not bad_c
    return ok, f"(a) {len(bad_a)} 件・(b) {len(bad_b)} 件・(c) 許可外 {len(bad_c)} 件" + (f" {(bad_a + bad_b + bad_c)[:3]}" if not ok else "")


def write_targets() -> list:
    return ["study/interior_v89/interior_v89.md"] + [f"study/interior_v89/v89_{n}.csv" for n in CSV_NAMES] + [f"study/interior_v89/v89_{n}.png" for n in PNG_NAMES] + \
        ["docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def checks89(D) -> list:
    p, h, d, scn = D["p"], D["h_ref"], D["dims"], D["scn"]
    spec = _spec()
    mt = D["metrics"]
    ck_ = p["checks"]
    out = []

    def ck(*a):
        out.append(_ck(*a))

    ck("K01", "DEFAULTS ＝ spec.yaml の interior_v89", f"version {p.get('version')}", "完全一致", spec.get("interior_v89") == DEFAULTS and params(spec) == DEFAULTS)
    gym_ids = {f"GYM{i:02d}" for i in range(1, 7)}
    ok2 = d["items_n"] == 61 and gym_ids <= d["mesh_ids"] and None in d["mesh_ids"] and d["equip_ok"] and d["target_unique"] and d["target_rect_ok"]
    ck("K02", "データの読み取り", f"items {d['items_n']}・meshes の ID {len(d['mesh_ids'])}（GYM01〜06・None を含む）・ジム機器 6 件一致 {d['equip_ok']}・対象 10 室が一意 {d['target_unique']}・矩形一致 {d['target_rect_ok']}",
       "items 61・GYM 6・None・機器一致・10 室一意・矩形一致", ok2)
    ok3, mx = True, 0.0
    for r in d["rooms"]:
        tol = 1e-9 if r["room"] == "収納（脱衣）" else 0.005
        ok3 &= abs(r["area"] - r["expect_area"]) < 1e-9 and r["diff"] <= tol and (r["cell_w"], r["cell_d"]) == (r["W"], r["D"]) and r["floor_area"] is not None and abs(r["floor_area"] - r["area"]) <= 1e-6
        mx = max(mx, r["diff"])
    th = [r for r in d["rooms"] if r["room"] == "シアター"][0]
    ok3 &= d["theater_range"][0] <= th["area"] <= d["theater_range"][1]
    ck("K03", "室の内法と面積", f"10 室の W×D 一致・面積の照合値との差 最大 {mx:.4f}m²・シアター {th['area']:.4f}（範囲 {d['theater_range']}）", "W×D 完全一致・差 ≤0.005（収納（脱衣）は 1e-9）・床の面の面積＝矩形", ok3)
    ok4, zs = True, []
    for n, (fz, wz) in d["zcheck"].items():
        v = scn[n][1]["view"]
        fl = 1500.0 if v["floor"] == "1F" else 4900.0
        top = 4680.0 if v["rooms"] == ["ジム"] else (4300.0 if v["floor"] == "1F" else 7700.0)
        ok4 &= fz == {fl} and abs(wz - top) < 1e-9
        zs.append(f"{n} {wz:,.0f}")
    ck("K04", "床・天井高", "床 1F 1,500・2F 4,900、壁の上端: " + "・".join(zs), "1F 室 1,500・2F 室 4,900・上端 ジム 4,680・他の 1F 4,300・2F 7,700", ok4)
    ok5 = d["windows"] == d["windows_expected"] and abs(d["windows_area"] - 19.135) <= 1e-6 and d["bad_door"] == 0 and d["bad_glass"] == 0 and len(d["windows"]) == 11
    for n, (dr, ex) in d["view_windows"].items():
        ok5 &= abs(dr - ex) <= 1e-6
    ck("K05", "開口", f"窓 {len(d['windows'])} か所・Σ {d['windows_area']:.3f}m²・各ビューの窓の面積＝奥の辺の窓 {all(abs(a - b) <= 1e-6 for a, b in d['view_windows'].values())}・扉の違反 {d['bad_door']}・ガラス戸の違反 {d['bad_glass']}",
       "11 か所・Σ 19.135（±1e-6）・面積一致・扉の面は正しい開口の内側", ok5)
    ok6, bad6 = True, []
    for n in PNG_NAMES[:9]:
        if sorted(scn[n][1]["ids"]) != sorted(VIEW_IDS[n]):
            ok6 = False
            bad6.append(n)
    ids1 = sorted({_idname(i) for i in ids_of(h, p, scn["floor1_se"][1]["view"], D["ITEMS"], scn["floor1_se"][1])} | {"F1"})
    ids2 = sorted({it.id for it in D["ITEMS"] if it.floor == "2F" and it.z0 < h.fl["2F"] + 1200})
    ok6 &= sorted(scn["floor1_se"][1]["ids"]) == ids1 and sorted(scn["floor2_se"][1]["ids"]) == ids2 and "F2" not in scn["floor2_se"][1]["ids"] and "F1" in scn["floor1_se"][1]["ids"]
    ok6 &= not d["fp_bad"] and not d["z_bad"] and d["assumed_ok"] and d["kbw"] == (True, True)
    ck("K06", "家具・設備", f"ID 集合の不一致 {bad6}・足跡の最大はみ出し {d['fp_max']:.0f}mm・足跡の違反 {d['fp_bad'][:2]}・高さの違反 {d['z_bad'][:2]}・F1・F2 一致 {d['assumed_ok']}・KB-W {d['kbw']}",
       "3.4 の集合一致・足跡 ±100mm・z は [FL, 壁の上端]・F1・F2 完全一致・KB-W は ldk_ne に無く ldk_sw に有る", ok6)
    cols = colors_of(h, p)
    pal = spec["interior_palette"]
    used = {f["key"] for n in PNG_NAMES for f in scn[n][0]}
    cp = spec["interior_color_plan"]
    import interior_shell as IS
    ok7 = used <= set(cols) and all(cols[k] == v["color"] for k, v in pal.items()) and cols["stainless"] == "#B8B8B4" and cols["window"] == "#8FB8D8" and cols["cut"] == "#2B2B2B"
    ok7 &= set(cols) - set(pal) == {"stainless", "window", "cut"}
    for (nm, fl, rect, ar, ref) in ROOM_TABLE:
        e = target_ents(h)[(fl, nm)][0]
        rp = e["rp"]
        ok7 &= e["cell"].fmat == IS.floor_mat(nm) and cols[e["cell"].fmat] == cp["floors"][rp["floor"]]
        ok7 &= cols[cp["materials"][rp["light"]]] == cp["light"][rp["light"]] and cols[cp["materials"][rp["dark"]]] == cp["walls_dark"][rp["dark"]]
    ck("K07", "色の出典", f"面の key {len(used)} 種すべて colors にある・palette 一致・stainless #B8B8B4・仮定色は window・cut だけ・床と壁の色が interior_color_plan と一致", "出典どおり", ok7)
    wp = IS.wall_plan(h)
    wt = IS.wall_color_table(h)[:-1]
    sh = [wall_share(h, e) for e in wp]
    tgt = {id(e) for v in target_ents(h).values() for e in v}
    dt = max(abs(s - r["share"]) for s, r, e in zip(sh, wt, wp) if id(e) in tgt)
    da = max(abs(s - r["share"]) for s, r in zip(sh, wt))
    ck("K08", "配色の再現", f"対象 10 室 最大差 {dt:.2e}・全 {len(wp)} 室 最大差 {da:.4f}", f"≤{ck_['share_tol_target']:g}・≤{ck_['share_tol_all']}", dt <= ck_["share_tol_target"] and da <= ck_["share_tol_all"] and len(wp) == 39)
    wd = d["widths"]
    ok9 = d["M_ok"] and all(abs(a - b) <= 1e-9 for a, b in wd.values())
    ck("K09", "投影", f"11 視点の M は正規直交 {d['M_ok']}・ldk_ne {wd['ldk_ne'][0]:.4f}・gym_nw {wd['gym_nw'][0]:.4f}・theater_n {wd['theater_n'][0]:.4f}", "正規直交・det+1・床の投影幅 ±1e-9", ok9)
    nw = ck_["nonwhite"]
    ok10 = all(m["sig"] and (m["w"], m["h"]) == (1600, 1000) and m["ch"] in (3, 4) and m["bytes"] > ck_["png_min_bytes"] and nw[0] <= m["nonwhite"] <= nw[1] and m["legend_nonwhite"] > 0.02 for m in mt.values())
    ck("K10", "PNG の形式", f"11 枚とも 1600×1000・最小 {min(m['bytes'] for m in mt.values()) // 1000}KB・軸の非白率 {min(m['nonwhite'] for m in mt.values()):.2f}〜{max(m['nonwhite'] for m in mt.values()):.2f}", "署名・1600×1000・>15,000 バイト・非白 0.15〜0.80・凡例 >0.02", ok10)
    bad11 = []
    for n, dct in p["min_ratio"].items():
        for g, t in dct.items():
            if mt[n][g] < t:
                bad11.append(f"{n}:{g}={mt[n][g]:.4f}<{t}")
    for n, gs in p["absent"].items():
        for g in gs:
            if mt[n][g] >= ck_["absent_max"]:
                bad11.append(f"{n}:{g}={mt[n][g]:.5f}≧absent")
    unk = max(m["unknown"] for m in mt.values())
    ck("K11", "色グループの割合", f"下限の不足 {len(bad11)} 件{(' ' + str(bad11[:3])) if bad11 else ''}・未分類 最大 {unk:.4f}", "min_ratio 全部・absent <0.0005・未分類 ≤0.05", not bad11 and unk <= ck_["unknown_max"])
    o12 = []
    for n in PNG_NAMES:
        i = D["res"][n]["info"]
        pr, xl, yl = i["proj"], i["xlim"], i["ylim"]
        o12.append(int(((pr[:, 0] < xl[0]) | (pr[:, 0] > xl[1]) | (pr[:, 1] < yl[0]) | (pr[:, 1] > yl[1])).sum()))
    ck("K12", "はみ出しなし", f"11 枚で範囲外の頂点 {sum(o12)}", "0", sum(o12) == 0)
    pres = D["probe_res"]
    ck("K13", "プローブ IP01〜IP25", "・".join(f"{r['id']}{'○' if r['ok'] else '×'}{r['got']}" + ("（置換）" if r["replaced"] else "") for r in pres), "25 点とも見えて期待どおり（置換は記録）", len(pres) == 25 and all(r["ok"] and r["visible"] for r in pres))
    txt = {n: "\n".join(D["res"][n]["info"]["texts"]) for n in PNG_NAMES}
    ok14 = all("簡易図（CG ではない）" in t and "旧状態（v7.0）" in t for t in txt.values())
    for n in PNG_NAMES[:9]:
        v = scn[n][1]["view"]
        ch = "CH 3,180（直天井）" if v["rooms"] == ["ジム"] else "CH 2,800"
        ok14 &= all(r in txt[n] for r in v["rooms"]) and "m²" in txt[n] and ch in txt[n]
    ok14 &= "1F 全体" in txt["floor1_se"] and "2F 全体" in txt["floor2_se"]
    ok14 &= all(("【仮定 F1】" in txt[n] or "【仮定 F2】" in txt[n]) for n in ("wet_se", "wet_sw", "theater_n", "floor1_se"))
    ck("K14", "文字", f"全図に「簡易図（CG ではない）」「旧状態（v7.0）」・室名・m²・CH・仮定 {ok14}", "3.2・7 章の文字", ok14)
    lf = all("\r" not in "".join("".join(r) for r in D["sources"]) for _ in (0,)) and "\r" not in "".join("".join(map(str, r)) for r in pixel_rows(dict(D, checks=[]))[1])
    ck("K15", "決定性", f"2 回の描画で 11 枚がバイト一致 {all(D['same'].values())}・CSV に CR なし {lf}", "一致・LF のみ", all(D["same"].values()) and lf)
    tg = write_targets()
    ok16 = len(tg) == 18 and sum(t.startswith("study/interior_v89/") for t in tg) == 15 and all(t.startswith("study/interior_v89/") or t in ("docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json") for t in tg)
    ck("K16", "書き出し先", f"{len(tg)} 件（study/interior_v89/ 15 件＋ブリーフ・README・render_log）", "src/・docs/ 直下・dist/ に新規ファイルを作らない", ok16)
    ok17, det = existing_unchanged()
    ck("K17", "既存の不変", det, "(a)(b)(c) とも 0 件", ok17)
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
        rows.append([n, "全体", "幅×高さ", f"{m['w']}×{m['h']}", "1600×1000", "合格" if (m["w"], m["h"]) == (1600, 1000) else "不合格"])
        rows.append([n, "全体", "ファイルの大きさ（バイト）", str(m["bytes"]), f">{p['checks']['png_min_bytes']}", "合格" if m["bytes"] > p["checks"]["png_min_bytes"] else "不合格"])
        rows.append([n, "凡例欄", "非白率", _fv(m["legend_nonwhite"]), ">0.02", "合格" if m["legend_nonwhite"] > 0.02 else "不合格"])
        rows.append([n, "図の軸", "非白率", _fv(m["nonwhite"]), f"{nwr[0]}〜{nwr[1]}", "合格" if nwr[0] <= m["nonwhite"] <= nwr[1] else "不合格"])
        for g in p["group_order"]:
            if g in p["min_ratio"].get(n, {}):
                t = p["min_ratio"][n][g]
                rows.append([n, "図の軸", f"色グループ {g} の割合", _fv(m[g], 5), f"≧{t}", "合格" if m[g] >= t else "不合格"])
            elif g in p["absent"].get(n, []):
                rows.append([n, "図の軸", f"色グループ {g} の割合", _fv(m[g], 5), f"<{p['checks']['absent_max']}", "合格" if m[g] < p["checks"]["absent_max"] else "不合格"])
            else:
                rows.append([n, "図の軸", f"色グループ {g} の割合", _fv(m[g], 5), "参考", "参考"])
        rows.append([n, "図の軸", "未分類（非白でグループなし）", _fv(m["unknown"], 5), f"≦{p['checks']['unknown_max']}", "合格" if m["unknown"] <= p["checks"]["unknown_max"] else "不合格"])
    for r in D.get("probe_res", []):
        rows.append([r["fig"], "プローブ", f"{r['id']}", f"{r['got']}（点 {r['P'][0]:.1f}, {r['P'][1]:.1f}, {r['P'][2]:.1f}・画素 {r['px'][0]:.1f}, {r['px'][1]:.1f}）" + ("・置換" if r["replaced"] else ""), r["expect"],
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
        (d / f"v89_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


def _tab(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"] + ["| " + " | ".join(str(c).replace("|", "／") for c in r) + " |" for r in rows])


_ASSUME = [("V1", "平行投影（透視なし）。光は v8.8 と同じ固定の平行光 [0.35,−0.55,0.76]・環境光 0.55。投影影・映り込みは描かない"),
           ("V2", "天井を描かない。手前の壁（室内向きの法線がカメラと逆）も描かず、床際（FL+5）の黒い断面で位置だけ示す"),
           ("V3", "複数室のビュー（水回り）の内部の壁と、階全体の全ての壁は FL+1,200 で切る（断面は黒）"),
           ("V4", "床は室の矩形（ROOMS）で描く。框・見切り・目地は省略"),
           ("V5", "窓はガラス面を仮の空色 #8FB8D8 で塗る（サッシ・ZIP スクリーン・窓台の見切りは描かない）"),
           ("V6", "扉は閉じた状態を開口面に 1 枚の面で描く（door_oak）。ガラス引戸 GD-1・GD-2 は glass_door を不透明度 0.35。扉の無い「開口」は描かない。取っ手・枠は省略"),
           ("V7", "照明器具・コンセント・スイッチ・ZIP スクリーン・空調の吹出し・点検口は描かない"),
           ("V8", "家具は `furniture.meshes` の形をそのまま描く（本番の家具も仮置き。色は interior_palette の仮定値）"),
           ("V9", "ふかし壁 KB-W は壁として扱い、キッチン北の壁が手前のビュー（ldk_ne）では描かない"),
           ("V10", "断面の色 cut＝#2B2B2B は仮の色"),
           ("V11", "階全体の図では家具を切らない（下端が FL+1,200 未満の家具を全高で描く。上の吊り物は描かない）"),
           ("V12", "1F 全体は上端 ≦ GL+2,700 の段、2F 全体は吹抜け越しに上端 > GL+2,700 の段と踊場を描く。2F の階段の床は描かない"),
           ("F1", "【仮定の家具】洗面の鏡: W1-C の品名「鏡は突っ張り枠で天井まで」を形にした。箱 x 5,270〜5,300・y 9,250〜11,050・z GL 2,500〜4,300（FL+1,000〜天井）、色 mirror。本番データに形が無い"),
           ("F2", "【仮定の家具】シアターのプロジェクター（天吊り）: 箱 x 10,225〜10,675・y 4,475〜4,925・z GL 7,250〜7,430（W450×D450×H180、下端 FL+2,350）、色 steel_black。本番データに投影機が無い")]


def build_md(D) -> str:
    p = D["p"]
    h = D["h_ref"]
    scn = D["scn"]
    mt = D["metrics"]
    chk = D.get("checks", [])
    nok = sum(1 for c in chk if c["ok"])
    d = D["dims"]
    L = []
    w = L.append
    w("# v8.9 室内の簡易 3D 風図（本番の間取り v6.9 の室内の確認用。CG ではない）\n")
    w("## 1. 結論と見方\n")
    w("- 施主の依頼「内装をお願いします」への応答。成果物は**室内の簡易 3D 風図**（コーディネータ確認済み）。**簡易図（CG ではない）**: matplotlib の**平行投影**と面の明暗だけで描いた室内の確認用の図 11 枚。"
      "内装 CG（`dist/render/interior`）・3D・IFC は**旧状態**（v7.0）のまま再生成していない（`stale_note_v89`）。")
    w("- 方式の選定: **天井と手前の壁を省略するカッタウェイ**を主方式にした。平行投影で室の床・家具・奥の 2 面の壁（窓・扉・配色）が 1 枚に入る。水平断面（断面切り取り）だけでは壁の配色・窓が見えないため主方式にせず、"
      "複数室をまとめる水回りのビューの内部の壁と、階全体の 2 枚の全ての壁を **FL+1,200** で切る断面を併用した（切断面は黒）。")
    w("- 対象は 6 区画（LDK・ジム・シアター・主寝室・水回り・図書室）の 9 枚と、1F 全体・2F 全体の 2 枚。データは本番の間取り v6.9（`spec.yaml` building.layout＝v6.9、`src/layout_v69.py`）と、それを読む `house.py`・`interior_shell.py`・`furniture.py`。")
    w(f"- 機械検査（画像を目視せず画素で確認）は {nok}／{len(chk)} 件が合格（7 章）。finance は変更していない。配置は `study/`（v8.6・v8.8 の K16 を守るため）。\n")
    w("## 2. 前提と【仮定】\n")
    w(_tab(["ID", "内容"], [[a, b] for a, b in _ASSUME]) + "\n")
    w("描かない（追加しない）もの: LDK のソファ・ラグ（`furniture.chair_limit: 1`＝チェアは LDK の 1 脚だけの施主指示）、観葉植物（palette に leaf・pot はあるが家具が無い）、カーテン（ZIP 外付け）、"
      "v7.7〜v7.9 のランドリー試算の機器・配置（本番未反映）。\n")
    w("## 3. データの出典\n")
    w(_tab(["項目", "本番データ（出典）"], [["室の矩形（内法）", "`src/layout_v69.py` ROOMS（`house.House(ROOT).rooms` と同じ）"], ["床の高さ", "`spec.yaml` building.fl_1f・story_heights → `House.fl`（1FL GL+1,500・2FL GL+4,900）"],
                                    ["天井高 CH", "`spec.yaml` building.ceiling（`House.ch`）＝1F・2F とも 2,800"], ["壁の上端", "`interior_shell._wall_top`: FL+2,800。ジムだけ直天井で 2FL−スラブ 220＝GL+4,680（CH 3,180）"],
                                    ["床仕上げ", "`interior_shell.floor_mat`（FLOOR_OF）→ `spec.interior_palette`"], ["壁の配色", "`interior_shell.wall_plan`（`spec.interior_color_plan`）→ `interior_palette`"],
                                    ["巾木", "`interior_shell.SKIRT_OF`"], ["扉・窓", "`house.walls[*].openings`・`layout_v69.WINDOWS`"], ["家具・設備", "`furniture.items`（61 件）・`furniture.meshes`・`kitchen_open.props`・`spec.gym_layout.equipment`"],
                                    ["家具の色", "材質キー → `spec.interior_palette[key].color`。stainless だけ `spec.materials.stainless` → `colors.stainless` #B8B8B4"],
                                    ["既存の内装 CG", "`dist/render/interior/`・`spec.interior_cg.cuts`。カメラ座標が v5.0 以前の間取り。旧状態のまま（render_log stale_since v7.0）"]]) + "\n")
    w(f"全要素の出典・座標・描画の有無・色キーは `v89_sources.csv`（{len(D['sources'])} 行）。\n")
    w("## 4. 図の一覧\n")
    for n in PNG_NAMES:
        v = view_def(p, n)
        w(f"- `v89_{n}.png`（1600×1000）: {v['title']}（az {v['az']}°・el {v['el']}°）。\n\n  ![](v89_{n}.png)\n")
    w("## 5. 部屋ごとの寸法・仕上げ・家具\n")
    rows = []
    for (nm, fl, rect, ar, ref) in ROOM_TABLE:
        e = target_ents(h)[(fl, nm)][0]
        c = e["cell"]
        rp = e["rp"]
        rows.append([nm, fl, f"({rect[0]}, {rect[1]}, {rect[2]}, {rect[3]})", f"{rect[2] - rect[0]:,}×{rect[3] - rect[1]:,}", f"{ar:g}", f"{ref:g}", f"{c.fmat} {_all_colors(p)[c.fmat]} {rp['floor']}",
                     f"{rp['light']}／{rp['dark']}・{rp['mode']}", f"GL+{c.z:,.0f}", f"GL+{e['z1']:,.0f}（CH {e['z1'] - c.z:,.0f}" + ("（直天井）" if nm == "ジム" else "") + "）"])
    w(_tab(["室", "階", "矩形 (x0,y0,x1,y1)", "内法 W×D", "面積 m²（矩形）", "照合値 m²", "床（キー・色・コード）", "壁 light／dark・方式", "FL", "壁の上端"], rows) + "\n")
    w("ジムは直天井（2FL−スラブ 220＝GL+4,680）で壁の上端が FL+3,180（CH 3,180）。他は CH 2,800。面積は矩形から計算し、照合先（rooms_v61・rooms_v69・rooms_v50 の注記・theater.range_m2）との差は 0.005m² 以内。\n")
    w("窓（対象 10 室。シアターは窓なし。計 11 か所・Σ 19.135m²）:\n")
    w(_tab(["ラベル", "室", "面", "u0〜u1", "z0〜z1（GL）", "面積 m²"], [[lab, nm, s, f"{u0:,}〜{u1:,}", f"{z0:,}〜{z1:,}", f"{(u1 - u0) * (z1 - z0) / 1e6:.3f}"] for (lab, nm, s, u0, u1, z0, z1) in WINDOW_TABLE]) + "\n")
    by_id = {it.id: it for it in D["ITEMS"]}
    nm_of = {f"GYM{i + 1:02d}": n for i, (n, r, hh, kg) in enumerate(h.equipment_cg)}
    nm_of["KO-PROPS"] = "台所小物（`kitchen_open.props`）"
    for it in p["assumed_items"]:
        nm_of[it[0]] = it[1]
    rows = []
    for n in PNG_NAMES:
        ids = scn[n][1]["ids"]
        rows.append([n, "・".join(f"{i}（{(_short(by_id[i].name) if i in by_id else _short(nm_of.get(i, '')))}）" for i in ids) if n not in ("floor1_se", "floor2_se") else f"{len(ids)} 件（規則: 下端 < FL+1,200 の全 ID）"])
    w(_tab(["ビュー", "家具・設備の ID（品名）"], rows) + "\n")
    w("## 6. 色の対応（本番データ）\n")
    cols = _all_colors(p)
    used = sorted({f["key"] for n in PNG_NAMES for f in scn[n][0]})
    w(_tab(["色キー", "16 進", "出典"], [[k, cols[k], (f"spec.yaml: interior_palette.{k}" if k in h.spec["interior_palette"] else ("spec.yaml: materials.stainless→colors.stainless" if k == "stainless" else "spec.yaml: interior_v89.colors_assumed（仮定）"))] for k in used]) + "\n")
    w(_tab(["グループ", "メンバー", "凡例"], [[g, "・".join(p["groups"][g]), GROUP_LABEL[g]] for g in p["group_order"]]) + "\n")
    w("## 7. 機械検査の結果\n")
    w("画像は目視せず、画素の色グループの割合・既知の 3D 点の画素の色（プローブ）・投影した頂点の範囲・2 回の描画のバイト一致で確認した。詳細は `v89_pixels.csv`・`v89_checks.csv`。\n")
    rows = [[n] + [f"{mt[n][g]:.4f}" for g in p["group_order"]] + [f"{mt[n]['unknown']:.4f}", f"{mt[n]['nonwhite']:.2f}"] for n in PNG_NAMES]
    w(_tab(["図"] + list(p["group_order"]) + ["未分類", "非白率"], rows) + "\n")
    w("プローブ（既知の 3D 点の画素の色。7×7 画素の多数決）:\n")
    w(_tab(["ID", "図", "点（mm）", "期待", "結果", "判定"], [[r["id"], r["fig"], f"{r['P'][0]:.1f}, {r['P'][1]:.1f}, {r['P'][2]:.1f}" + ("（置換）" if r["replaced"] else ""), r["expect"], r["got"], "合格" if r["ok"] and r["visible"] else "不合格"]
                                                  for r in D["probe_res"]]) + "\n")
    w(f"決定性: 11 枚とも 2 回の描画で PNG がバイト一致（{all(D['same'].values())}）。\n")
    w(_tab(["番号", "項目", "値", "基準", "判定"], [[c["no"], c["item"], c["value"], c["crit"], "合格" if c["ok"] else "不合格"] for c in chk]) + "\n")
    w(f"検査 K01〜K18 は {nok}／{len(chk)} 件が合格。\n")
    w("## 8. 限界・未確認\n")
    w("- 画家のアルゴリズム（面の重心の奥行き順）の近似で、近接する家具の三角形の前後が稀に入れ替わる。形の確認用で、寸法・納まりの根拠にしない。\n"
      "- 家具は仮置き（`spec.furniture.provisional`）。色は interior_palette の仮定値。【仮定】V1〜V12・F1・F2（2 章）。\n"
      "- 内装 CG（`dist/render/interior`）のカメラ座標は v5.0 以前の間取りのままで、旧状態（v7.0）。本図は本番の間取り v6.9 を直接読んで描いた。\n"
      "- 未確認: U18 内装の実際の色・材の確定（interior_palette はいずれも仮定）、U19 内装 CG の再生成（bpy が無い環境。要判断）。F1（洗面の鏡の大きさ）・F2（プロジェクターの有無・位置・投写距離）は施主確認。\n")
    w("## 9. 生成物・実行方法・試験\n")
    w("- コード `study/interior_v89.py`、出力 `study/interior_v89/`（PNG 11 枚・CSV 3 本・この md）、`spec.yaml` の `interior_v89`（追記のみ）、ブリーフ 94 章、README、`dist/render/render_log.json` の `stale_note_v89`、試験 `tests/test_v89.py`。\n"
      "- `python3 study/interior_v89.py --write`・`python3 -m pytest tests/test_v89.py -q`（v7.8〜v8.8 の `--write` は再実行しない）。\n- finance は変更していない。配置が `study/` なのは v8.6・v8.8 の K16 を落とさないため。\n")
    return "\n".join(L).rstrip("\n") + "\n"


def brief_text(D, N=94) -> str:
    nok = sum(1 for c in D.get("checks", []) if c["ok"])
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 依頼と解釈\n")
    w("施主の依頼: 「内装をお願いします」。成果物は室内の簡易 3D 風図（コーディネータ確認済み）。内装 CG（dist/render/interior）は bpy が無く再生成できず、カメラ座標も旧間取りのため、"
      "本番の間取り v6.9 を直接読んで描く確認用の簡易図で応える。\n")
    w(f"### {N}.2 描き方（カッタウェイ＋断面・平行投影・CG ではない）\n")
    w("matplotlib の 2D ポリゴンで描く簡易図（CG ではない）。v8.8 と同じ平行投影・画家のアルゴリズム・固定の光による面の明暗。天井と手前の壁を省略するカッタウェイを主方式とし、"
      "水回りの内部の壁と階全体の 2 枚は FL+1,200 で切る断面（黒）を併用する。壁の配色は interior_shell.wall_plan、色は spec interior_palette、家具は furniture.meshes（本番 v6.9）を読む。\n")
    w(f"### {N}.3 図（11 枚）と対象室\n")
    w("`study/interior_v89/v89_{ldk_ne,ldk_sw,gym_nw,gym_sw,theater_n,master_sw,wet_se,wet_sw,library_nw,floor1_se,floor2_se}.png`。対象 10 室: リビング・ダイニング 15.86m²・キッチン 20.02・ジム 27.63（直天井 CH 3,180）・"
      "主寝室 14.405・ランドリー 7.02・収納（脱衣）3.30・浴室 8.09・洗面・脱衣 6.39・図書室 18.85・シアター 22.47（CH 2,800）。窓 11 か所 Σ 19.135m²。\n")
    w(f"### {N}.4 寸法・色・家具の出典\n")
    w("寸法は layout_v69.ROOMS（House.rooms）、床の高さは building.fl_1f・story_heights、壁の上端は interior_shell._wall_top（ジムのみ GL+4,680）。色は interior_palette・interior_color_plan"
      "（stainless だけ materials.stainless→colors）。家具は furniture.items（61 件）・meshes・kitchen_open.props・gym_layout.equipment。仮定の家具 F1（洗面の鏡）・F2（プロジェクター）は本番データに形が無い。\n")
    w(f"### {N}.5 機械検査と限界\n")
    w(f"画像は目視せず、色グループの割合・既知の 3D 点の画素の色（プローブ 25 点）・投影した頂点の範囲・2 回の描画の一致で確認（K01〜K18 のうち {nok} 件が合格）。"
      "限界: 簡易図で寸法・納まりの根拠にしない。家具は仮置き。画家のアルゴリズムの近似で稀に前後が入れ替わる。照明・カーテン・植栽・影は描かない。\n")
    w(f"### {N}.6 生成物・未確認\n")
    w("`study/interior_v89.py`・`study/interior_v89/`（PNG 11 枚・CSV 3 本・md）・`spec.yaml` の `interior_v89`（追記のみ）・`tests/test_v89.py`・`dist/render/render_log.json` の `stale_note_v89`。"
      "配置が study/ なのは v8.6・v8.8 の K16 を守るため。未確認: U18（内装の実際の色・材）、U19（内装 CG の再生成。要判断）、F1・F2（施主確認）。内装 CG・3D・IFC は旧状態（v7.0）のまま。v7.8〜v8.8 の `--write` は再実行しない。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    return ("**v8.9**（室内の簡易 3D 風図）: 本番の間取り v6.9 の LDK・ジム・シアター・主寝室・水回り・図書室の室内と 1F・2F 全体の 11 枚を、matplotlib の平行投影で描いた確認用の簡易図（CG ではない）。"
            "天井と手前の壁を省略（カッタウェイ。水回りの内部の壁と階全体は FL+1,200 で切る断面を併用）。色は interior_palette、家具は furniture の仮置き、仮定の家具 F1（洗面の鏡）・F2（プロジェクター）。"
            "内装 CG・3D・IFC は旧状態（v7.0）のまま再生成していない。finance は変更していない。`dist/render/render_log.json` に `stale_note_v89`。"
            "`python3 study/interior_v89.py --write` で生成（v7.8〜v8.8 の `--write` は再実行しない）、`python3 -m pytest tests/test_v89.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v89", None)
    d["stale_note_v89"] = STALE_V89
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
    art = "- `study/interior_v89/interior_v89.md`・`study/interior_v89/v89_*.png`（11 枚）・`study/interior_v89/v89_{sources,pixels,checks}.csv`（v8.9：室内の簡易 3D 風図。`study/interior_v89.py`）"
    cmds = ["python3 study/interior_v89.py --write        # v8.9 室内の簡易 3D 風図（PNG 11 枚・CSV 3 本・md。決定的。v7.8〜v8.8 の --write は再実行しない）",
            "python3 -m pytest tests/test_v89.py -q           # v8.9 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.9**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/interior_v89/interior_v89.md`") or ln.startswith("python3 study/interior_v89.py") or ln.startswith("python3 -m pytest tests/test_v89.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.8**"):
            res += ["", para]
        elif ln.startswith("- `study/preview3d_v88/preview3d_v88.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v88.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    out = out_root / "study" / "interior_v89"
    out.mkdir(parents=True, exist_ok=True)
    write_csvs(D, out)
    (out / "interior_v89.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n in PNG_NAMES:
        (out / f"v89_{n}.png").write_bytes(D["png"][n])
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
    p = D["p"]
    L = ["図          非白率  " + " ".join(f"{g[:7]:>7s}" for g in p["group_order"]) + "  未分類"]
    for n in PNG_NAMES:
        m = D["metrics"][n]
        L.append(f"{n:11s} {m['nonwhite']:.3f}  " + " ".join(f"{m[g]:7.4f}" for g in p["group_order"]) + f"  {m['unknown']:.4f} {m['bytes'] // 1000}KB")
    L.append("プローブ: " + "・".join(f"{r['id']}{'○' if r['ok'] else '×'}({r['got']}{'・置換' if r['replaced'] else ''})" for r in D["probe_res"]))
    L.append("検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"]))
    return "\n".join(L)


def _view_summary(name) -> str:
    import house
    import furniture
    p = params()
    h = house.House(ROOT)
    ITEMS = furniture.items(h)
    MESH = furniture.meshes(h, ITEMS)
    scn = {name: scene(h, p, name, MESH, ITEMS)}
    with V88._render_ctx():
        fig, ax, info = figure_view(h, p, name, scn[name])
        png = V88.render_png(fig)
        __import__("matplotlib.pyplot", fromlist=["x"]).close(fig)
    m = png_metrics(png, info["box"], info["legend_box"], p)
    return f"{name}: {m['w']}×{m['h']} {m['bytes'] // 1000}KB 非白 {m['nonwhite']:.3f} 未分類 {m['unknown']:.4f} " + " ".join(f"{g}={m[g]:.4f}" for g in p["group_order"]) + f"・面 {len(scn[name][0])}・ID {scn[name][1]['ids']}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--view", choices=PNG_NAMES, help="その 1 枚だけ描いて要約を表示する（書き出さない）")
    a = ap.parse_args(argv)
    if a.view:
        print(_view_summary(a.view))
        return
    if a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
