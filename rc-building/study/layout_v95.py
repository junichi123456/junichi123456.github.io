#!/usr/bin/env python3
"""v9.5 PS 点検扉を収納から独立させる（study。本番の間取り・図面・CG・3D・IFC・finance は変更しない）。

    python3 study/layout_v95.py            # 検査して要約を表示（書かない）
    python3 study/layout_v95.py --write    # study/layout_v95/（PNG 4 枚・CSV 6 本・md）・data/layout_v95/L1h.json・ブリーフ 100 章・README・render_log

案 A（採用）＝RC は動かさず点検扉を廊下側の壁へ移し、収納は北へ分けて専用扉。案 B（比較）＝Y2 を南へ 500。
検査・作図は study/layout_v94.py・v93・v92 を import して差分だけを持つ。図は matplotlib の 2D（CG ではない）。import 時に重い処理・副作用はしない。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in (ROOT / "src", ROOT / "study"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import layout_v94 as N  # noqa: E402

from shapely.geometry import box as sbox, Point  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

W, V, F, HL, V88 = N.W, N.V, N.F, N.HL, N.V88
_CASE94 = N.case_params

VERSION = "v9.5"
HEAD0 = "e22c6d388b2a78c948ae4d3fea605b12d8c9d3e2"
BRIEF_TITLE = "PS 点検扉を収納から独立させる（v9.5）"
OUT = ROOT / "study" / "layout_v95"
DATA = ROOT / "data" / "layout_v95"
CSV_NAMES = ["v95_areas", "v95_checks", "v95_ps", "v95_gates", "v95_compare", "v95_accept"]
PNG_NAMES = ["v95_1F", "v95_2F", "v95_ps_1F", "v95_ps_2F"]
FLOORS = ("1F", "2F")

_DEFAULTS_YAML = r"""layout_v95:   # v9.5 PS 点検扉を収納から独立させる（試算。本番 v6.9 は不変）。study/layout_v95.py が読む。元は layout_v94
  version: v9.5
  title: PS 点検扉を収納から独立させる（v9.5）
  base: layout_v94
  adopted: A
  storage_names: {1F: 収納（PS 東）, 2F: 収納（PS 東）（2F）}
  wall_x: {1F: [6950, 100], 2F: [6975, 150]}            # 廊下側の LGS（芯, 厚）
  a:                                                    # 案 A: RC 不動
    ps_front: [6300, 5025, 6900, 5900]                  # PS の点検前室（PS・DS の室に含める。棚なし）
    storage: [6400, 6000, 6900, 6900]
    ps_wall: [6350, 5950, 6900]                         # PS｜収納の LGS（y 軸: 芯, 始, 終）
    split: [5950, 6300, 6900]                           # 前室｜収納の LGS（x 軸: 芯, 始, 終）
    ps_door: [5200, 5500, 5800]                         # 両開き 300＋300（現行と同じ幅・高さ位置）を廊下側の壁へ
    storage_door: [6150, 6750]
    header: {rect: [6150, 5025, 6850, 5125], front: "+y", note: Y2 の RC 北面（PS 点検前室の南の壁）}
  b:                                                    # 案 B: Y2 を南へ 500（v9.2 L2）
    ps_front: [6300, 5950, 6900, 6900]
    storage: [[6400, 4525, 6900, 5850], [5500, 4525, 6400, 4925]]
    ps_wall: [6350, 5025, 5900]
    split: [5900, 6300, 6900]
    ps_door: [6150, 6450, 6750]
    storage_door: [4750, 5350]
    header: {rect: [6150, 6800, 6850, 6900], front: "-y", note: Y3 側ふかしの南面（PS 点検前室の北の壁）}
  rules: {front: 600, corridor_rest: 600}
  expected:
    areas: {1F/PS・DS: 2.025, 2F/PS・DS: 2.025, 1F/収納（PS 東）: 0.45, 2F/収納（PS 東）（2F）: 0.45}
    storage_b_m2: 1.0225
    judge_count: {合格: 28, 注意: 11, 要変更: 2, 参考: 4}
  png:
    titles: {v95_1F: 1階 平面図（改訂案 v9.5：PS 点検扉を廊下側へ）, v95_2F: 2階 平面図（改訂案 v9.5：PS 点検扉を廊下側へ）}
    markers: {"⑫": [1F, 7550, 5500], "⑬": [2F, 7550, 5500]}
    probes:      # [図の名前, 階の点 x, y, 期待の色キー]
      - [v95_1F, 6600, 5300, changed]
      - [v95_1F, 6600, 5950, white]
      - [v95_1F, 6000, 4925, rc]
      - [v95_2F, 6600, 5300, changed]
      - [v95_2F, 6000, 4925, rc]
    detail_window: [5150, 3900, 8450, 7350]
  brief_chapter: 100
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["layout_v95"]
STALE_V95 = ("v9.5: PS 点検扉を廊下側へ移し収納を独立させた改訂案（layout_v95）は study の平面図（matplotlib の 2D。CG ではない）とケースのデータ（data/layout_v95）。"
             "本番の間取り（layout_v69・house.py）・家具・図面・内装 CG・3D・CG・IFC は旧状態のまま再生成していない")
CHANGES = [("⑫", "1F PS 点検扉を廊下側へ。収納は北へ分けて専用扉"), ("⑬", "2F も同じ")]
REQUEST = ("パイプスペース右の収納はクローゼット型とし、パイプスペースの扉の前にものを置けない仕様にしてください。もしくは、Y2の構造躯体(RC)の位置を調整して"
           "パイプスペースと収納を独立にしてください。現状最も気になるのは、このパイプスペースの右の収納がものでパンパンになった場合にどうやってパイプスペースを開けるのかという点です")


# ------------------------------------------------------------------ ケース
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    return spec["layout_v95"]


def _doors(c):
    u0, um, u1 = c["ps_door"]
    s0, s1 = c["storage_door"]
    return [[u0, um, "swing", 1, "点検扉（DS-1・両開き）", 0], [um, u1, "swing", 1, "点検扉（DS-1・両開き）", 1], [s0, s1, "swing", 1, "WD-5", 0]]


def _ps_parts(p, c, y0):
    """PS 東の LGS（両階）。y0 は廊下側の壁の始点（Y2 の北面）。"""
    out = []
    for fl in FLOORS:
        cx, t = p["wall_x"][fl]
        out += [[fl, "y", c["ps_wall"][0], c["ps_wall"][1], c["ps_wall"][2], 100, [], "-", f"PS・DS | {p['storage_names'][fl]}（v9.5）"],
                [fl, "y", cx, y0, 7000, t, _doors(c), "D-45", f"PS 点検扉・{p['storage_names'][fl]} | 廊下（中央）（v9.5）"],
                [fl, "x", c["split"][0], c["split"][1], c["split"][2], 100, [], "-", f"PS 点検前室 | {p['storage_names'][fl]}（v9.5）"]]
    return out


def case_params(p) -> dict:
    """案 A。v9.4 の case_params の写しに、PS 東の収納まわりの差を足す（case 名は "L1" のまま）。"""
    q = copy.deepcopy(_CASE94(N.params()))
    c, a = q["cases"]["L1"], p["a"]
    c["rooms_drop"] = list(c["rooms_drop"]) + [[fl, p["storage_names"][fl]] for fl in FLOORS]
    c["rooms_add"] = list(c["rooms_add"])
    for fl in FLOORS:
        c["rooms_add"] += [["PS・DS", fl, list(a["ps_front"]), False, "aux"], [p["storage_names"][fl], fl, list(a["storage"]), False, "aux"]]
    c["parts_drop"] = list(c["parts_drop"]) + [[fl, "y", 6350, 5025] for fl in FLOORS] + [[fl, "y", p["wall_x"][fl][0], 5025] for fl in FLOORS]
    c["parts_add"] = list(c["parts_add"]) + _ps_parts(p, a, 5025)
    return q


def case_params_b(p) -> dict:
    """案 B。v9.2 の L2（Y2 を南へ 500）を v9.4 に重ね、PS 前室を北、収納を南の L 字にする。"""
    q = copy.deepcopy(_CASE94(N.params()))
    c, b = q["cases"]["L2"], p["b"]
    names = set(p["storage_names"].values())
    c["rooms_add"] = [r for r in c["rooms_add"] if r[0] not in names]
    for fl in FLOORS:
        c["rooms_add"] += [["PS・DS", fl, list(b["ps_front"]), False, "aux"]] + [[p["storage_names"][fl], fl, list(r), False, "aux"] for r in b["storage"]]
    ys = {(fl, p["wall_x"][fl][0]) for fl in FLOORS}
    c["parts_add"] = [r for r in c["parts_add"] if not (r[1] == "y" and (r[0], r[2]) in ys)] + _ps_parts(p, b, 4525)
    c["parts_drop"] = list(c["parts_drop"]) + [[fl, "y", 6350, 5025] for fl in FLOORS]
    return q


def _move(h, p, header):
    """このケースの House の写しだけを書き換える: コンセント（v9.4 と同じ）とヘッダー。"""
    for it in h.spec["receptacles"]["items"]:
        if it["id"] in N.params()["receptacles"]:
            it["xy"] = list(N.params()["receptacles"][it["id"]])
    if header:
        for x in h.spec["long_life"]["headers"]:
            x[2] = list(header["rect"])
    return h


def houses(p) -> dict:
    H0 = N.houses(N.params())                       # L0・L1（v9.2）・L1r（v9.3）・new（v9.4）
    H = dict(H0, v94=H0["new"])
    H["A"] = _move(V._case_house(case_params(p), "L1"), p, p["a"]["header"])
    H["B"] = _move(V._case_house(case_params_b(p), "L2"), p, p["b"]["header"])
    H["L2"] = V._case_house(_CASE94(N.params()), "L2")          # Y2 移動のゲート用
    return H


@contextlib.contextmanager
def _patched(p):
    """layout_v94 の検査を案 A のケースで動かす。抜けると元に戻す。"""
    old = N.case_params
    N.case_params = lambda _p94: case_params(p)
    try:
        yield
    finally:
        N.case_params = old


# ------------------------------------------------------------------ PS の幾何検査
def storage_goods(h, p, fl):
    """収納が満杯のときに物がある領域（収納の室の全面）。"""
    return unary_union([sbox(*r.rect) for r in h.rooms if r.floor == fl and r.name == p["storage_names"][fl]])


def _ps_openings(h, fl):
    return [(w, o) for w in h.walls if w.floor == fl for o in w.openings if (o.label or o.name) == "SD-2"]


def ps_geom(h, p, fl, items, header) -> dict:
    """PS 点検扉の寸法と領域。front＝扉の開く側 600、inner＝反対側 600（扉の幅ぶん）。"""
    pairs = _ps_openings(h, fl)
    w, o = pairs[0]
    u0, u1 = min(x.u0 for _, x in pairs), max(x.u1 for _, x in pairs)
    d, sw = p["rules"]["front"], o.swing
    face_out, face_in = w.c + sw * w.t / 2, w.c - sw * w.t / 2
    xr = lambda a, b: sbox(min(a, b), u0, max(a, b), u1)  # noqa: E731
    zones = F.door_zones(h, fl)
    arcs = unary_union([z for n, z in zones if n == "SD-2の軌跡"])
    others = unary_union([z for n, z in zones if n == "WD-5の軌跡"])
    solid = unary_union(F.wall_rects(h, fl))
    furn = unary_union([i.poly() for i in items if i.floor == fl and i.base != "ceiling" and i.kind not in ("ps", "art")])
    return dict(w=w, u0=u0, u1=u1, sw=sw, face_out=face_out, face_in=face_in, width=u1 - u0, arcs=arcs, others=others, solid=solid, furn=furn,
                goods=storage_goods(h, p, fl), front=xr(face_out, face_out + sw * d), inner=xr(face_in, face_in - sw * d), header=header)


def _header_front(rect, front, d):
    x0, y0, x1, y1 = rect
    return sbox(x0, y1, x1, y1 + d) if front == "+y" else sbox(x0, y0 - d, x1, y0)


PS_ITEMS = [("G-01", "扉の軌跡と満杯の収納の重なり（m²）"), ("G-02", "扉の軌跡と壁・家具の重なり（m²）"), ("G-03", "扉の前（開く側）600 の障害（m²）"),
            ("G-04", "扉の前が廊下の中（廊下外の面積 m²）"), ("G-05", "扉の内側 600 の障害（m²）"), ("G-06", "収納の扉の軌跡との重なり（m²）"),
            ("G-07", "扉を開いた廊下の残り（mm）"), ("G-08", "立て管 SF-2・SL-C2・床点検口 FH-1"), ("G-09", "ヘッダー前面 600 の障害（m²）")]


def ps_check(h, p, fl, items, header) -> list:
    """[(id, 値, 合否)]。"""
    g = ps_geom(h, p, fl, items, header)
    goods, solid, furn, arcs = g["goods"], g["solid"], g["furn"], g["arcs"]
    blocks = unary_union([goods, solid, furn])
    m2 = lambda a: a.area / 1e6  # noqa: E731
    ok0 = lambda v: v <= 1e-4  # noqa: E731
    corr = unary_union([sbox(*r.rect) for r in h.rooms if r.floor == fl and r.name.startswith("廊下")])
    corr_r = [r.rect for r in h.rooms if r.floor == fl and r.name == "廊下（中央）"][0]
    leaf = (g["u1"] - g["u0"]) / 2
    a1 = m2(arcs.intersection(goods))
    a2 = m2(arcs.intersection(unary_union([solid, furn])))
    a3 = m2(g["front"].intersection(blocks))
    a4 = m2(g["front"].difference(corr))
    a5 = m2(g["inner"].intersection(blocks))
    a6 = m2(arcs.intersection(g["others"]))
    rest = (corr_r[2] - g["face_out"] if g["sw"] > 0 else g["face_out"] - corr_r[0]) - leaf
    ps = unary_union([sbox(*r.rect) for r in h.rooms if r.floor == fl and r.name == "PS・DS"])
    pts = [Point(6200, 5600).buffer(25), Point(5800, 5900).buffer(50)] + ([sbox(5850, 5825, 6250, 6225)] if fl == "1F" else [])
    ok8 = all(ps.buffer(1).contains(x) and x.intersection(solid).area < 1 for x in pts)
    hd = _header_front(header["rect"], header["front"], p["rules"]["front"]) if header else None
    if hd is None:
        v9, ok9 = "収納の東の壁（収納の中）", False
    else:
        v = m2(hd.intersection(unary_union([goods, solid])))
        v9, ok9 = f"{v:.4f}", ok0(v)
    return [("G-01", f"{a1:.4f}", ok0(a1)), ("G-02", f"{a2:.4f}", ok0(a2)), ("G-03", f"{a3:.4f}", ok0(a3)), ("G-04", f"{a4:.4f}", ok0(a4)),
            ("G-05", f"{a5:.4f}", ok0(a5)), ("G-06", f"{a6:.4f}", ok0(a6)), ("G-07", f"{rest:.0f}", rest >= p["rules"]["corridor_rest"]),
            ("G-08", "PS の中・壁に掛からない" if ok8 else "PS の外か壁に掛かる", ok8), ("G-09", v9, ok9)]


def _case_items(p, H, key):
    if key == "A":
        return V.items_case(H["A"], case_params(p), "L1")
    if key == "B":
        return V.items_case(H["B"], case_params_b(p), "L2")
    return V.items_case(H["v94"], _CASE94(N.params()), "L1")


CASES = [("v94", "現状 v9.4"), ("A", "案A（採用）"), ("B", "案B（Y2 南へ 500）")]


def _header(p, key):
    return None if key == "v94" else p[key.lower()]["header"]


def ps_results(p, H) -> dict:
    if "_ps" not in H:                              # 同じ House の組に対して 1 回だけ計算する
        H["_ps"] = {(k, fl): ps_check(H[k], p, fl, _case_items(p, H, k), _header(p, k)) for k, _ in CASES for fl in FLOORS}
    return H["_ps"]


def ps_rows(p, H) -> list:
    res, names = ps_results(p, H), dict(PS_ITEMS)
    return [[k, fl, i, names[i], v, "合格" if ok else "不合格"] for k, _ in CASES for fl in FLOORS for i, v, ok in res[(k, fl)]]


# ------------------------------------------------------------------ 検査・面積・比較
def v94_judges() -> dict:
    rows = list(csv.reader((N.OUT / "v94_checks.csv").open(encoding="utf-8")))[1:]
    return {r[0]: r[5] for r in rows}


def checks(p, H) -> list:
    with _patched(p):
        rows = N.checks(N.params(), dict(H, new=H["A"]))
    prev = v94_judges()
    for r in rows:
        r[6] = prev.get(r[0], "—")
    res = ps_results(p, H)
    a = V.room_area(H["A"])

    def add(i, item, required, value, judge, note=""):
        rows.append([i, "PS", item, required, value, judge, "—", note])

    ng = [f"{fl} {i}" for fl in FLOORS for i, _, ok in res[("A", fl)] if not ok]
    add("P-01", "収納が満杯でも PS 点検扉が開く（G-01〜G-09）", "1F・2F とも全て合格", "・".join(ng) or "全て合格", "合格" if not ng else "要変更", "v95_ps.csv")
    add("P-02", "収納（PS 東）の面積", "参考", f"0.9375 → {a[('1F', p['storage_names']['1F'])]:.4f}m²（各階）", "注意", "内法 500×900。容量は約半分")
    add("P-03", "廊下側の点検扉の遮音・気密", "参考", "PS の音が廊下へ直接出る", "注意", "遮音・気密型の点検扉にする（性能は未計算）")
    add("P-04", "ヘッダー HD-1/HD-2 の移設", "参考", "収納の東の壁 → Y2 の RC 北面", "注意", "給水・給湯の配管経路と RC 面の納まりの確認が要る")
    return rows


def area_rows(p, H) -> list:
    base = N.area_rows(N.params(), dict(H, new=H["v94"]))
    new = V.area_rows(case_params(p), {"L0": H["L0"], "L1": H["A"], "L2": None})
    return base + [["v9.5", *r[1:]] for r in new if r[0] == "L1"]


def gate_rows(p, H) -> list:
    return V.gates(_CASE94(N.params()), {"L0": H["L0"], "L1": H["v94"], "L2": H["L2"]})


def compare_rows(p, H) -> list:
    areas = {k: V.room_area(H[k]) for k, _ in CASES}
    res = ps_results(p, H)
    cols = [k for k, _ in CASES]
    stor = p["storage_names"]

    def a(k, fl, n):
        v = areas[k].get((fl, n))
        return "なし" if v is None else f"{v:.4f}"

    ng = lambda k: "・".join(sorted({i for fl in FLOORS for i, _, ok in res[(k, fl)] if not ok})) or "全て合格"  # noqa: E731
    rows = [["PS 点検扉の位置と開く向き", "収納の中の壁 x6,350。収納側へ", "廊下側の壁 x6,950（2F 6,975）。廊下へ", "同左（y6,150〜6,750）"],
            ["収納が満杯のとき扉が開くか", "開かない", "開く", "開く"],
            ["PS の幾何検査の不合格", *(ng(k) for k in cols)],
            ["収納（PS 東）1F m²", *(a(k, "1F", stor["1F"]) for k in cols)],
            ["収納（PS 東）2F m²", *(a(k, "2F", stor["2F"]) for k in cols)],
            ["PS・DS 1F m²（点検前室を含む）", *(a(k, "1F", "PS・DS") for k in cols)],
            ["居室A m²", *(a(k, "2F", "居室A") for k in cols)],
            ["玄関ホール m²", *(a(k, "1F", "玄関ホール") for k in cols)],
            ["コート収納 H-S2（収納（ホール））m²", *(a(k, "1F", "収納（ホール）") for k in cols)],
            ["RC の変更", "なし", "なし", "Y2 を南へ 500（基礎・1F・2F）"],
            ["壁量（4 値）", *(V._qtext(HL.wall_quantity(H[k])) for k in cols)],
            ["偏心率", *(V._etext(V._ecc(H[k])) for k in cols)],
            ["Y2 のスリーブ・人通口の移設", "—", "なし", "SL-C6・SL-C13・SL-P2・SL-P8・MH-7"],
            ["壁から外れるコンセント（本番比）",
             str(len(V.receptacles_moved(_CASE94(N.params()), H["v94"]))), str(len(V.receptacles_moved(case_params(p), H["A"]))),
             str(len(V.receptacles_moved(case_params_b(p), H["B"])))],
            ["Y2 移動のゲート Y-01〜Y-11", "—", "不要", f"可 {sum(1 for r in gate_rows(p, H) if r[4] == '可')}/11（要構造確認）"]]
    return rows


# ------------------------------------------------------------------ 図
def render_plans(p, H):
    """平面図 2 枚（layout_v93 の作図を案 A で）。"""
    q = case_params(p)
    q93 = copy.deepcopy(W.params())
    q93["expected"]["areas"]["1F/ジム"] = N.params()["expected"]["gym_m2"]
    q93["png"] = dict(titles={k.replace("v95", "v93"): v for k, v in p["png"]["titles"].items()},
                      probes=[[n.replace("v95", "v93"), x, y, c] for n, x, y, c in p["png"]["probes"]])
    out, infos = {}, {}
    old_case, old_fig, old_changes = W.case_params, W.fig_params, list(V.CHANGES)

    def fig_params(_p):
        r = old_fig(_p)
        r["png"]["markers"][N.CHANGE[0]] = list(N.params()["png"]["marker"])
        r["png"]["markers"].update(copy.deepcopy(p["png"]["markers"]))
        return r

    W.case_params, W.fig_params = (lambda _p93: copy.deepcopy(q)), fig_params
    V.CHANGES.extend([N.CHANGE] + CHANGES)
    try:
        with V88._render_ctx() as plt, W._changes():
            for name in PNG_NAMES[:2]:
                fg, info = W._figure(q93, {"L0": H["L0"], "L1": H["L1"], "L1r": H["A"]}, name.replace("v95", "v93"))
                for t in fg.axes[1].texts:
                    if t.get_text().startswith("L1'＝"):
                        new = "v9.5＝v9.4 から PS 点検扉を廊下側へ（本番への反映は別の版）"
                        info["texts"][info["texts"].index(t.get_text())] = new
                        t.set_text(new)
                out[name] = V88.render_png(fg)
                infos[name] = info
                plt.close(fg)
    finally:
        W.case_params, W.fig_params = old_case, old_fig
        V.CHANGES[:] = old_changes
    return out, infos


def render_detail(p, H, fl):
    """PS 周りの拡大図（現状・案 A・案 B）。収納は満杯（斜線）として扉の軌跡と比べる。"""
    from matplotlib.patches import Rectangle, Circle
    x0, y0, x1, y1 = p["png"]["detail_window"]
    col = V.DEFAULTS["png"]["colors"]
    res = ps_results(p, H)
    texts = []
    with V88._render_ctx() as plt:
        fig = plt.figure(figsize=[22, 16], dpi=100)

        def T(a, x, y, s, **kw):
            texts.append(s)
            a.text(x, y, s, **kw)

        T(fig, 0.5, 0.92, f"{fl[0]}階 PS 周りの拡大図（収納が満杯のとき PS 点検扉が開くか）　試算の 2D 図（CG ではない）", ha="center", fontsize=18)
        for k, (key, label) in enumerate(CASES):
            h = H[key]
            g = ps_geom(h, p, fl, _case_items(p, H, key), _header(p, key))
            ax = fig.add_axes([0.015 + k * 0.33, 0.33, 0.31, 0.52])
            ax.set_xlim(x0, x1)
            ax.set_ylim(y0, y1)
            ax.set_aspect("equal")
            ax.axis("off")

            def rect(r, z, fc="none", ec="none", lw=1.0, ls="-", hatch=None, ax=ax):
                ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, hatch=hatch, zorder=z))

            def shape(geom, z, fc="none", ec="none", lw=1.0, ls="-", hatch=None):
                for s in getattr(geom, "geoms", [geom]):
                    if not s.is_empty and s.area >= 1:
                        xs, ys = s.exterior.xy
                        ax.fill(xs, ys, facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, hatch=hatch, zorder=z)

            goods = g["goods"]
            shape(goods, 1, fc="#F6C7C7", ec="#B22222", hatch="//")
            for r, _ in V._wall_polys(h, fl, True):
                rect(r, 3, fc=col["rc"], ec="#000000")
            for r, _ in V._wall_polys(h, fl, False):
                rect(r, 4, fc="#FFFFFF", ec="#000000", lw=0.8)
            rect(g["front"].bounds, 5, ec="#1E8E3E", lw=2.0, ls="--")
            shape(g["arcs"], 6, ec=col["door"], lw=2.2)
            shape(g["others"], 6, ec="#8C8C8C", lw=1.4)
            shape(g["arcs"].intersection(goods), 7, fc="#D62728", ec="#D62728")
            for cx, cy, r, s in ((6200, 5600, 25, "SF-2"), (5800, 5900, 50, "SL-C2")):
                ax.add_patch(Circle((cx, cy), max(r, 40), facecolor="#5DA5DA", edgecolor="#000000", zorder=8))
                T(ax, cx - 60, cy, s, ha="right", va="center", fontsize=9, zorder=9)
            if fl == "1F":
                rect((5850, 5825, 6250, 6225), 5, ec="#000000", ls=":")
                T(ax, 6050, 6150, "FH-1", ha="center", va="center", fontsize=9, zorder=9)
            hd = h.spec["long_life"]["headers"][0][2]
            rect(tuple(hd), 8, fc="#E07B00", ec="#000000")
            T(ax, (hd[0] + hd[2]) / 2, (hd[1] + hd[3]) / 2, "HD", ha="center", va="center", fontsize=8, zorder=9)
            T(ax, 5900, 6500, "PS・DS", ha="center", va="center", fontsize=12, zorder=9)
            c = max(getattr(goods, "geoms", [goods]), key=lambda s: s.area).centroid
            T(ax, c.x, c.y, "収納\n（満杯）", ha="center", va="center", fontsize=11, zorder=9, rotation=90 if key != "A" else 0)
            T(ax, 7700, 4750, "廊下", ha="center", va="center", fontsize=12, zorder=9)

            def dim(a, b, s, vertical=False, ax=ax):
                ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="<->", lw=1.0), zorder=10)
                T(ax, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + (0 if vertical else 30), s, ha="center", va="center" if vertical else "bottom", fontsize=10,
                  zorder=11, rotation=90 if vertical else 0, bbox=dict(facecolor="#FFFFFF", edgecolor="none", pad=1))

            yd = 4150 if key == "B" else 4600
            dim((min(g["face_out"], g["face_out"] + g["sw"] * 600), yd), (max(g["face_out"], g["face_out"] + g["sw"] * 600), yd), "扉の前 600")
            dim((8250, g["u0"]), (8250, g["u1"]), f"扉 {g['width']:,.0f}", True)
            for r in [r for r in h.rooms if r.floor == fl and r.name == p["storage_names"][fl]][:1]:
                rx0, ry0, rx1, ry1 = r.rect
                dim((rx0, 7150), (rx1, 7150), f"収納の奥行 {rx1 - rx0:,.0f}")
                dim((5300, ry0), (5300, ry1), f"収納の幅 {ry1 - ry0:,.0f}", True)
            ng = [i for i, _, ok in res[(key, fl)] if not ok]
            T(ax, (x0 + x1) / 2, y1 + 40, label, ha="center", va="bottom", fontsize=16)
            verdict = f"不合格: {'・'.join(ng)}" if ng else "G-01〜G-09 全て合格"
            T(fig, 0.17 + k * 0.33, 0.27, verdict, ha="center", fontsize=13, color="#D62728" if ng else "#1E8E3E")
        notes = ["現状: PS 点検扉は収納の中（奥行 500）へ開く。収納が満杯だと扉の軌跡（赤）が物に当たり開かない。ヘッダー HD も収納の中。",
                 "案A: 点検扉を廊下側の壁へ。収納は北に分けて廊下から別の扉。扉の前は廊下なので物を置けない。RC は不動。収納は 0.94→0.45m²。",
                 "案B: Y2 を南へ 500。収納は南の L 字 1.02m²、PS 点検前室は北。居室A −1.25m²、基礎・スリーブの変更が要る。",
                 "凡例: 赤の斜線＝満杯の収納　青＝PS 点検扉の軌跡　灰＝収納の扉の軌跡　緑の破線＝扉の前 600　橙＝ヘッダー　灰の塗り＝RC"]
        for i, s in enumerate(notes):
            T(fig, 0.03, 0.2 - i * 0.033, s, fontsize=13)
        png = V88.render_png(fig)
        plt.close(fig)
    return png, dict(texts=texts)


def render(p, H):
    out, infos = render_plans(p, H)
    for fl in FLOORS:
        out[f"v95_ps_{fl}"], infos[f"v95_ps_{fl}"] = render_detail(p, H, fl)
    return out, infos


def case_json(p) -> str:
    obj = json.loads(V.case_json(case_params(p), "L1"))
    obj["case"] = "v9.5"
    obj["label"] = "改訂案 v9.5（PS 点検扉を収納から独立）"
    obj["receptacles_moved_to"] = N.params()["receptacles"]
    obj["headers_moved_to"] = p["a"]["header"]["rect"]
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


# ------------------------------------------------------------------ 受入
HEADS = {"v95_areas": V.HEADS["v92_areas"],
         "v95_checks": ["id", "category", "item", "required", "value", "judge", "v94_judge", "note"],
         "v95_ps": ["case", "floor", "id", "item", "value", "result"],
         "v95_gates": ["id", "item", "rule", "value", "judge"],
         "v95_compare": ["item", "v94", "A", "B"],
         "v95_accept": V.HEADS["v92_accept"]}


def csv_tables(D) -> dict:
    return {n: (HEADS[n], D[n.split("_")[1]]) for n in CSV_NAMES}


def csv_text(head, rows):
    return V.csv_text(head, rows)


def existing_unchanged():
    try:
        a = V._git("diff", "--name-only", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        b = [x for x in V._git("diff", "--name-only", HEAD0, "--", "rc-building/dist").split() if x != "rc-building/dist/render/render_log.json"]
        c = [x for x in V._git("diff", "--name-only", HEAD0, "--", "rc-building/docs").split()
             if x not in ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/docs/best_plan/v84_sources.csv")]
        d = V._git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/study", "rc-building/data").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    bad = a + b + c + d
    return not bad, "src・finance・dist（render_log 以外）・study・data・docs（ブリーフと v84_sources 以外）の差分なし" if not bad else f"差分 {bad[:4]}"


def spec_append_only():
    try:
        old = V._git("show", f"{HEAD0}:rc-building/spec.yaml")
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    cur = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    rest = cur[len(old):]
    ok = cur.startswith(old) and (rest.startswith("layout_v95:") or rest.startswith("\nlayout_v95:"))
    return ok, "HEAD0 の spec.yaml の後ろに layout_v95 を追記" if ok else "追記が layout_v95 でない"


def write_targets() -> list:
    return ["study/layout_v95/layout_v95.md"] + [f"study/layout_v95/{n}.png" for n in PNG_NAMES] + [f"study/layout_v95/{n}.csv" for n in CSV_NAMES] + \
        ["data/layout_v95/L1h.json", "docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _docs_ok(D, check_disk):
    bad = []
    written = (OUT / "layout_v95.md").exists()
    with tempfile.TemporaryDirectory() as t:
        for rel, fn in (("docs/kawazanyo_design_brief_v3.md", lambda f: update_brief(f, D)), ("README.md", lambda f: update_readme(f, D)),
                        ("dist/render/render_log.json", update_render_log)):
            f = Path(t) / Path(rel).name
            shutil.copy(ROOT / rel, f)
            fn(f)
            a = f.read_bytes()
            fn(f)
            if f.read_bytes() != a:
                bad.append(f"{rel} が冪等でない")
            if check_disk and written and a != (ROOT / rel).read_bytes():
                bad.append(f"{rel} が update の結果と違う")
            txt = a.decode("utf-8")
            if rel.endswith(".json"):
                d = json.loads(txt)
                if d.get("stale_note_v95") != STALE_V95 or list(d)[-1] != "stale_note_v95":
                    bad.append("render_log の末尾")
            elif rel == "README.md":
                if sum(1 for ln in txt.split("\n") if ln.startswith("**v9.5**")) != 1:
                    bad.append("README")
            elif txt.count(f"\n## {DEFAULTS['brief_chapter']}. {BRIEF_TITLE}") != 1:
                bad.append("ブリーフの章")
    return not bad, "ブリーフ 100 章・README・render_log 末尾が冪等" if not bad else "・".join(bad)


def _count(D):
    out = {k: 0 for k in ("合格", "注意", "要変更", "参考")}
    for r in D["checks"]:
        out[r[5]] += 1
    return out


def accept_rows(D, check_disk=True) -> list:
    p, H = D["p"], D["H"]
    h4, hA = H["v94"], H["A"]
    q94, q = _CASE94(N.params()), case_params(p)
    res = ps_results(p, H)
    rows = []

    def add(k, item, ok, detail):
        rows.append([k, item, "合格" if ok else "不合格", detail])

    add("K01", "パラメータ", params() == DEFAULTS and p["version"] == VERSION, "spec.yaml の layout_v95＝DEFAULTS・version v9.5")
    g1 = [dict((i, ok) for i, _, ok in res[("v94", fl)])["G-01"] for fl in FLOORS]
    add("K02", "現状 v9.4 の再現（満杯の収納で扉が開かない）", g1 == [False, False],
        "v9.4 の扉の軌跡と収納の重なり " + "・".join(f"{fl} {res[('v94', fl)][0][1]}m²" for fl in FLOORS))
    for k, key, name in (("K03", "A", "案A の PS 幾何検査"), ("K04", "B", "案B の PS 幾何検査とゲート")):
        ng = [f"{fl} {i}" for fl in FLOORS for i, _, ok in res[(key, fl)] if not ok]
        ok = not ng and (key == "A" or all(r[4] == "可" for r in D["gates"]))
        add(k, name, ok, "・".join(ng) or ("G-01〜G-09 全て合格" + ("" if key == "A" else "・Y-01〜Y-11 全て可")))
    m4, m = V.case_module(q94, "L1"), V.case_module(q, "L1")
    a4, a = V.room_area(h4), V.room_area(hA)
    changed = {k for k in set(a) | set(a4) if abs(a.get(k, 0) - a4.get(k, 0)) > 1e-6}
    want = {(k.split("/")[0], k.split("/")[1]) for k in p["expected"]["areas"]}
    gone = {(x[0], x[1], x[2]) for x in m4.PARTS if x not in m.PARTS}
    add("K05", "v9.4 との差は PS 東の収納まわりだけ", changed == want and m.RC_LINES == m4.RC_LINES and m.OPENINGS == m4.OPENINGS
        and gone == {(fl, "y", c) for fl in FLOORS for c in (6350, p["wall_x"][fl][0])}
        and all(abs(a[(k.split("/")[0], k.split("/")[1])] - v) < 1e-6 for k, v in p["expected"]["areas"].items())
        and abs(V.room_area(H["B"])[("1F", p["storage_names"]["1F"])] - p["expected"]["storage_b_m2"]) < 1e-6,
        "変わる室 " + "・".join(sorted(f"{f} {n}" for f, n in changed)) + "・RC と RC の開口は不変")
    s4, s = HL.summary(h4), HL.summary(hA)
    cov = [V.coverage(hA, fl) - V.coverage(h4, fl) for fl in FLOORS]
    wq, e = HL.wall_quantity(hA), V._ecc(hA)
    add("K06", "壁量・偏心率・被覆面積・延べ", wq == HL.wall_quantity(h4) and e == V._ecc(h4) and all(abs(c) <= 1e-6 for c in cov)
        and abs(s4["total"] - s["total"]) < 1e-6 and abs(s4["building_area"] - s["building_area"]) < 1e-6, f"{V._qtext(wq)}／{V._etext(e)}")
    i4, iA = _case_items(p, H, "v94"), _case_items(p, H, "A")
    same = {i.id: tuple(i.rect) for i in i4} == {i.id: tuple(i.rect) for i in iA}
    e4, eA = F.check(h4, i4), F.check(hA, iA)
    rc4, rcA = V.receptacles_moved(q94, h4), V.receptacles_moved(q, hA)
    add("K07", "家具・干渉・コンセント", same and e4 == eA and rc4 == rcA, f"家具の移動なし・干渉 {len(eA)} 件・壁から外れるコンセント {len(rcA)} 個（v9.4 と同じ）")
    cnt = _count(D)
    add("K08", "検査の判定", cnt == p["expected"]["judge_count"], f"{len(D['checks'])} 行・" + "・".join(f"{k} {v}" for k, v in cnt.items()))
    png2, _ = render(p, H)
    facts = {n: V.png_facts(D["png"][n], D["info"][n].get("probes", [])) for n in PNG_NAMES}
    probe_ok = all(facts[n]["got"] == [c for _, c in D["info"][n]["probes"]] for n in PNG_NAMES[:2])
    add("K09", "PNG の形式・決定性・プローブ", png2 == D["png"] and all((f["w"], f["h"]) == (2200, 1600) for f in facts.values()) and probe_ok,
        f"4 枚 2200×1600・2 回の描画が一致・プローブ {sum(len(D['info'][n]['probes']) for n in PNG_NAMES[:2])} 点")
    gen = lambda: [csv_text(HEADS["v95_areas"], area_rows(p, H)), csv_text(HEADS["v95_checks"], checks(p, H)), csv_text(HEADS["v95_ps"], ps_rows(p, H)),  # noqa: E731
                   csv_text(HEADS["v95_compare"], compare_rows(p, H)), case_json(p), build_md(D)]
    g = gen()
    add("K10", "CSV・JSON・md", g == gen() and not any("\r" in s for s in g), "2 回の生成が一致・CR なし")
    o1, d1 = existing_unchanged()
    o2, d2 = spec_append_only()
    add("K11", "既存の不変・spec.yaml 追記のみ", o1 and o2, f"{d1}／{d2}")
    add("K12", "文書", *_docs_ok(D, check_disk))
    return rows


def collect(check_disk=True) -> dict:
    p = params()
    H = houses(p)
    D = dict(p=p, H=H)
    D["areas"] = area_rows(p, H)
    D["checks"] = checks(p, H)
    D["ps"] = ps_rows(p, H)
    D["gates"] = gate_rows(p, H)
    D["compare"] = compare_rows(p, H)
    D["png"], D["info"] = render(p, H)
    D["accept"] = accept_rows(D, check_disk)
    return D


# ------------------------------------------------------------------ 文書
NOW = ("いまは開きません（1F・2F とも）。PS の点検扉（両開き 300＋300、y5,200〜5,800）は右の収納の中の壁にあり、収納側へ開きます。収納の内法の奥行は 500 で、"
       "PS へは廊下の扉 → 収納 → 点検扉の順でしか入れません。収納が満杯なら扉は開きません（扉の軌跡と収納の重なり 0.14m²／階）。給水ヘッダー HD も同じ収納の中です。")


def build_md(D) -> str:
    cnt = _count(D)
    L = [f"# {BRIEF_TITLE}", "",
         "> 試算（study）。図は matplotlib の 2D 平面図（CG ではない）。本番の間取り・家具・図面・3D・CG・IFC・finance は変更していない。", "",
         "## 1. 依頼と回答", "", f"依頼（施主・原文）: 「{REQUEST}」", "", NOW, "",
         "**推奨（採用）は案 A**。RC を動かさず、点検扉を廊下側の壁へ移して廊下から直接開けます。扉の前は廊下なので物を置けません。"
         "収納は北側に分けて廊下から別の扉で使うクローゼットにします。", "",
         "## 2. 案の寸法（1F・2F 同じ）", ""]
    L += W._tab(["項目", "案 A（採用）"], [
        ["PS 点検扉", "廊下側の壁 x6,950（2F 6,975）、y5,200〜5,800、両開き 300＋300、廊下へ開く"],
        ["扉の内側（点検前室）", "x6,300〜6,900（奥行 600）× y5,025〜5,900。棚は付けない"],
        ["扉の前", "廊下 幅 1,100（2F 1,000）。扉を開いた残り 800（2F 700）"],
        ["収納", "x6,400〜6,900（奥行 500）× y6,000〜6,900（幅 900）＝0.45m²。扉 y6,150〜6,750（W600。現行の収納の扉と同じ幅）"],
        ["間仕切り", "前室｜収納 LGS t100（y5,900〜6,000）"],
        ["ヘッダー HD-1/HD-2", "Y2 の RC 北面へ移設（前面 600 を確保）"],
    ])
    L += ["", "## 3. 2 案の比較", ""]
    L += W._tab(["項目", "現状 v9.4", "案 A", "案 B（Y2 南へ 500）"], D["compare"])
    L += ["", "- 案 A の長所: RC・基礎・スリーブ・居室を変えない。扉の前が通路になり物を置けない。短所: 収納が 0.94 → 0.45m²（各階）。点検扉が廊下に面するので遮音・気密型が要る。",
          "- 案 B の長所: 収納が 1.02m²（各階）に増え、PS と収納が分かれる。短所: 基礎・1F・2F の RC の変更、居室A −1.25m²、玄関ホールの縮小、コート収納 H-S2 の撤去（差し引きで 1F の収納の増加は小さい）、スリーブ・人通口の打ち直し。",
          "- 案 A を推奨: 依頼の中心（満杯でも PS が開くこと）は RC を動かさずに解決できる。", "",
          "## 4. 確認事項", "",
          "- 収納が約半分（各階 0.45m²）になってよいか。容量を優先するなら案 B。",
          "- 点検扉が廊下の意匠に出る（扉が 2 組並ぶ）。面材と遮音・気密の仕様。",
          "- ヘッダーの移設に伴う給水・給湯の配管経路と、RC 面への取り付け。",
          "- 収納の扉の位置変更に伴うスイッチ・照明の位置は本番化の版で確認。",
          "- 収納の扉（W600、廊下側へ開く）を開くと廊下の残りは 500（2F 400）で、現行の収納の扉と同じ。主動線なので引戸・折れ戸にする選択もある。",
          "- PS の天井内の点検（ダクト）と FH-1（1F の床点検口）は前室から PS に入って行う。", "",
          "## 5. 検査", "",
          f"{len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "（全行は `v95_checks.csv`、PS の幾何検査は `v95_ps.csv`、Y2 のゲートは `v95_gates.csv`）。", ""]
    L += W._tab(["ID", "項目", "値", "判定", "備考"], [[r[0], r[2], r[4], r[5], r[7]] for r in D["checks"] if r[5] != "合格"])
    L += ["", "## 6. 図", "", "![PS 1F](v95_ps_1F.png)", "", "![PS 2F](v95_ps_2F.png)", "", "![1F](v95_1F.png)", "", "![2F](v95_2F.png)", "",
          "成果物: `study/layout_v95.py`、`study/layout_v95/`、`data/layout_v95/L1h.json`、`spec.yaml` の `layout_v95`、`tests/test_v95.py`、ブリーフ 100 章、README。"]
    return "\n".join(L) + "\n"


def brief_text(D, Nn=100) -> str:
    cnt = _count(D)
    L = [f"## {Nn}. {BRIEF_TITLE}", "",
         "- 施主「パイプスペースの右の収納がものでパンパンになった場合にどうやってパイプスペースを開けるのか」。クローゼット型か、Y2 の調整で独立にする指示。",
         f"- {NOW}",
         "- 採用は案 A: 点検扉を廊下側の壁へ移し廊下へ直接開く。収納は北へ分けて専用扉（500×900＝0.45m²）。ヘッダーは Y2 の RC 北面へ。RC・壁量・偏心率・他の室は不変。",
         "- 案 B（Y2 を南へ 500）は収納 1.02m² だが居室A −1.25m²、基礎・スリーブの変更が要るので比較のみ。",
         "- 受入: 収納が満杯でも扉の軌跡が物に当たらず、扉の前 600 が空くこと（1F・2F の幾何検査 G-01〜G-09 が全て合格）。",
         f"- 検査 {len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "。要変更は v9.4 と同じ E-02・E-05。",
         "- 詳細は `study/layout_v95/layout_v95.md`。本番の間取り・図面・3D・CG・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。"]
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    return ("**v9.5**（PS 点検扉を収納から独立）: 収納が満杯でも PS が開くように、点検扉を廊下側の壁へ移し、収納は北へ分けて専用扉にした改訂案（v9.4 の他の内容は維持。RC は不変）。"
            "比較として Y2 を南へ 500 する案も試算。本番の間取り・図面・3D・CG・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。finance は変更していない。"
            "`dist/render/render_log.json` に `stale_note_v95`。`python3 study/layout_v95.py --write` で生成、`python3 -m pytest tests/test_v95.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v95", None)
    d["stale_note_v95"] = STALE_V95
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    Nn = DEFAULTS["brief_chapter"]
    new = brief_text(D, Nn)
    i = t.find(f"\n## {Nn}. {BRIEF_TITLE}")
    if i >= 0:
        j = t.find("\n## ", i + 1)
        t = t[: i + 1] + new + (("\n" + t[j + 1:]) if j >= 0 else "")
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path, D) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    art = ("- `study/layout_v95/layout_v95.md`・`study/layout_v95/v95_{1F,2F,ps_1F,ps_2F}.png`・`study/layout_v95/v95_{areas,checks,ps,gates,compare,accept}.csv`・`data/layout_v95/L1h.json`"
           "（v9.5：PS 点検扉を収納から独立。`study/layout_v95.py`）")
    cmds = ["python3 study/layout_v95.py --write        # v9.5 PS 点検扉を収納から独立（PNG 4 枚・CSV 6 本・JSON 1・md。決定的。v7.8〜v9.4 の --write は再実行しない）",
            "python3 -m pytest tests/test_v95.py -q           # v9.5 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v9.5**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/layout_v95/layout_v95.md`") or ln.startswith("python3 study/layout_v95.py") or ln.startswith("python3 -m pytest tests/test_v95.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v9.4**"):
            res += ["", readme_text(D)]
        elif ln.startswith("- `study/layout_v94/layout_v94.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v94.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(D):
    OUT.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        (OUT / f"{name}.csv").write_text(csv_text(head, rows), encoding="utf-8", newline="\n")
    (OUT / "layout_v95.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n, b in D["png"].items():
        (OUT / f"{n}.png").write_bytes(b)
    (DATA / "L1h.json").write_text(case_json(D["p"]), encoding="utf-8", newline="\n")
    update_render_log(ROOT / "dist" / "render" / "render_log.json")
    update_brief(ROOT / "docs" / "kawazanyo_design_brief_v3.md", D)
    update_readme(ROOT / "README.md", D)


def summary(D) -> str:
    L = ["検査: " + "・".join(f"{k} {v}" for k, v in _count(D).items())]
    L += [" ".join(r) for r in D["accept"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    D = collect(check_disk=not a.write)
    print(summary(D))
    if not all(r[2] == "合格" for r in D["accept"]):
        return 1
    if a.write:
        write(D)
    return 0


if __name__ == "__main__":
    sys.exit(main())
