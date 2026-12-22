#!/usr/bin/env python3
"""v9.3 ジム付室の撤回（採用案 L1'。study。本番の間取り・図面・CG・3D・IFC・finance は変更しない）。

    python3 study/layout_v93.py            # 検査して要約を表示（書かない）
    python3 study/layout_v93.py --write    # study/layout_v93/（PNG 2 枚・CSV 4 本・md）・data/layout_v93/L1r.json・ブリーフ 98 章・README・render_log

v9.2 の改訂案 L1 から「ジム（付室）」と X3 の新開口 W700 をやめた案。検査・作図は study/layout_v92.py を import して差分だけを持つ。
図は matplotlib の 2D 平面図（CG ではない）。import 時に重い処理・副作用はしない。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in (ROOT / "src", ROOT / "study"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import layout_v92 as V  # noqa: E402

from shapely.geometry import box as sbox, Point  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

F, HL, L69, V88, house = V.F, V.HL, V.L69, V.V88, V.house

VERSION = "v9.3"
HEAD0 = "e3c23ea8bd52863da94044033478af7457ce5043"
BRIEF_TITLE = "ジム付室の撤回と改訂案 L1'（v9.3）"
OUT = ROOT / "study" / "layout_v93"
DATA = ROOT / "data" / "layout_v93"
CSV_NAMES = ["v93_areas", "v93_checks", "v93_interp", "v93_accept"]
PNG_NAMES = ["v93_1F", "v93_2F"]

_DEFAULTS_YAML = r"""layout_v93:   # v9.3 ジム付室の撤回（採用案 L1'。試算。本番 v6.9 は不変）。study/layout_v93.py が読む。元は layout_v92 の L1
  version: v9.3
  title: ジム付室の撤回と改訂案 L1'（v9.3）
  base: layout_v92 の L1
  removed_room: ジム（付室）
  storage: {name: 土間収納, floor: 1F, rect: [7300, 100, 8100, 2000], kind: aux}
  door: [300, 1100, sliding, 1]        # 間仕切り x7,225（土間側）の引戸 W800。u は y
  rules: {genkan_clear: 1300, storage_m2: 1.52, door_eff_min: 750}
  expected:
    areas: {1F/土間収納: 1.52, 1F/ジム: 27.6275, 1F/玄関土間: 2.805, 1F/式台: 0.5775, 1F/玄関ホール: 6.355, 1F/ランドリー: 10.65}
    wall_q: {1F/X方向: [30.6, 19.59], 1F/Y方向: [36.0, 23.05], 2F/X方向: [28.1, 17.99], 2F/Y方向: [45.4, 29.06]}
    ecc: {1F/X方向: 0.1002, 1F/Y方向: 0.0649, 2F/X方向: 0.0195, 2F/Y方向: 0.0328}
    judge_ng: [E-02, E-05]
    judge_count: {合格: 26, 注意: 6, 要変更: 2, 参考: 3}
  png:
    titles: {v93_1F: 1階 平面図（改訂案 L1'：ジム付室の撤回）, v93_2F: 2階 平面図（改訂案 L1'：2F は v9.2 L1 と同じ）}
    probes:      # [図の名前, 階の点 x, y, 期待の色キー]
      - [v93_1F, 7400, 1800, changed]
      - [v93_1F, 8200, 1600, rc]
      - [v93_1F, 2900, 9400, changed]
      - [v93_1F, 4700, 5900, white]
      - [v93_2F, 1400, 4400, changed]
      - [v93_2F, 6000, 4925, rc]
  confirm:
    C-11: "余り 800×1,900 は玄関側の収納（土間収納）でよいか。代替: (a) 玄関ホールに含める（床を FL へ上げる） (b) 開口なしの壁内空間（PS・将来用） (c) ホール側から開く収納"
    C-12: 土間収納の扉は土間側の引戸 W800 でよいか。棚の奥行（800 幅のため奥行 350 なら通れる幅 450）
  brief_chapter: 98
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["layout_v93"]
STALE_V93 = ("v9.3: ジム付室を撤回した改訂案 L1'（layout_v93）は study の平面図（matplotlib の 2D。CG ではない）とケースのデータ（data/layout_v93）。"
             "本番の間取り（layout_v69・house.py）・家具・図面・内装 CG・3D・CG・IFC は旧状態のまま再生成していない")
ADOPTED = "採用案は L1'（v9.2 の L1 から、ジム（付室）と X3 の新開口 W700 をやめた案）。"

INTERP = [
    ["解釈11", "ジム付室の撤回", "ジム（付室）と X3（RC 耐力壁）の新開口 W700 をやめる。X3 は現行 v6.9 のまま。玄関の内寸 1,300 と L1 の他の項目は維持", "付室を残す（v9.2 の L1）", "—"],
    ["解釈12", "余った 800×1,900 の使い方", "【解釈】ジムに割り当てず玄関側の収納「土間収納」1.52m²。床は土間レベル、土間側の引戸 W800（y300〜1,100）。ジム側は開口なし", "(a) 玄関ホールに含める（床を FL へ上げる） (b) 開口なしの壁内空間（PS・将来用） (c) ホール側から開く収納", "C-11・C-12"],
]


# ------------------------------------------------------------------ ケース
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    return spec["layout_v93"]


def case_params(p) -> dict:
    """v9.2 の params の L1 を L1' に書き換えた写し（case 名は v9.2 の関数に合わせて "L1" のまま）。"""
    q = copy.deepcopy(V.params())
    c = q["cases"]["L1"]
    s = p["storage"]
    c["label"] = "改訂案 L1'（ジム付室の撤回）"
    c["rooms_add"] = [[s["name"], s["floor"], s["rect"], False, s["kind"]] if r[0] == p["removed_room"] else r for r in c["rooms_add"]]
    parts = []
    for r in c["parts_add"]:
        r = list(r)
        if r[0] == "1F" and r[1] == "y" and r[2] == 7225:
            r[6], r[8] = [list(p["door"])], f"玄関土間・式台 | {s['name']}（v9.3）"
        elif r[0] == "1F" and r[1] == "x" and r[2] == 2075:
            r[8] = f"{s['name']} | 玄関ホール（v9.3）"
        parts.append(r)
    c["parts_add"] = parts
    c["openings_add"] = []
    return q


def houses(p) -> dict:
    return {"L0": house.House(ROOT), "L1": V._case_house(V.params(), "L1"), "L1r": V._case_house(case_params(p), "L1")}


def _openings(h, fl, line):
    return [(o.u0, o.u1, o.height, o.kind) for o in h.rc_walls[fl][line].openings]


def x3_new_openings(H) -> list:
    old = _openings(H["L0"], "1F", "X3")
    return [o for o in _openings(H["L1r"], "1F", "X3") if o not in old]


def x3_same(H) -> bool:
    return all(_openings(H["L1r"], fl, "X3") == _openings(H["L0"], fl, "X3") and
               V._segments(H["L1r"].rc_walls[fl]["X3"]) == V._segments(H["L0"].rc_walls[fl]["X3"]) for fl in ("1F", "2F"))


def _storage_door(h):
    w = [w for w in h.walls if w.floor == "1F" and w.mat == "lgs" and w.axis == "y" and w.c == 7225][0]
    return w, w.openings[0]


def metrics(p, H) -> dict:
    h = H["L1r"]
    q = case_params(p)
    its = {i.id: i for i in V.items_case(h, q, "L1")}
    w, op = _storage_door(h)
    return dict(genkan_clear=(w.c - w.t / 2) - its["G-S1"].rect[2], storage_m2=V.room_area(h)[("1F", p["storage"]["name"])],
                door_eff=op.width - q["rules"]["sleeve_or_door_eff"], pocket_end=op.u1 + op.width, wall_end=w.b)


def v92_rows() -> dict:
    """v9.2 の検査（L1・共通の行）。{id: (値, 判定)}。"""
    rows = list(csv.reader((V.OUT / "v92_checks.csv").open(encoding="utf-8")))[1:]
    return {r[0]: (r[6], r[7]) for r in rows if r[1] != "L2"}


def checks(p, H) -> list:
    h0, h92, h = H["L0"], H["L1"], H["L1r"]
    q = case_params(p)
    ru = q["rules"]
    prev = v92_rows()
    old = {k: v[1] for k, v in prev.items()}
    rows = []

    def add(i, item, required, value, judge, note=""):
        rows.append([i, V.CATS[i[0]], item, required, value, judge, old.get(i, "—"), note])

    def j(ok, bad="要変更"):
        return "合格" if ok else bad

    its = V.items_case(h, q, "L1")
    by = {i.id: i for i in its}
    errs = F.check(h, its)
    a = V.room_area(h)
    m = metrics(p, H)
    s0, s1 = HL.summary(h0), HL.summary(h)
    for i, fl in (("A-01", "1F"), ("A-02", "2F")):
        c, c0 = V.coverage(h, fl), V.coverage(h0, fl)
        add(i, f"{fl} の被覆面積", "L0 と同じ", f"{c:.4f}m²", j(abs(c - c0) <= 1e-6))
    add("A-05", "延べ・建築面積・建蔽率", "L0 と同じ", f"延べ {s1['total']:.2f}・建築面積 {s1['building_area']:.3f}",
        j(abs(s0["total"] - s1["total"]) < 1e-6 and abs(s0["building_area"] - s1["building_area"]) < 1e-6))
    bad = [k for k, v in p["expected"]["areas"].items() if abs(a.get(tuple(k.split("/")), 0) - v) > 1e-4]
    add("A-07", "変更室の面積", "±0.0001m²", "・".join(f"{k} {a.get(tuple(k.split('/')), 0):.4f}" for k in p["expected"]["areas"]), j(not bad))
    tg = dict(h.spec["rooms_v61"]["targets_m2"])
    tg["主寝室"] = h.spec["rooms_v69"]["targets_m2"]["主寝室"]
    tol = h.spec["rooms_v61"]["tol_tatami"] * ru["jo_m2"]
    off = [f"{n} {round(a[('1F', n)], 3):g}（目標 {round(tg[n], 3):g}）" for n in ("リビング・ダイニング", "キッチン", "浴室", "主寝室", "玄関ホール", "洗面・脱衣", "ランドリー")
           if abs(a[("1F", n)] - tg[n]) > tol]
    add("A-09", "面積目標から外れる室", "±0.16m²", "・".join(off) or "なし", "参考")

    wq, e = HL.wall_quantity(h), V._ecc(h)
    add("S-01", "壁量", "4 値 ≧ 12cm/m²", V._qtext(wq), j(all(v[1] >= q["y2_gate"]["wall_min_cm"] for v in wq.values())))
    add("S-03", "偏心率（簡易法）", "最大 ≦ 0.13", V._etext(e), j(max(e.values()) <= q["y2_gate"]["ecc_max"]))
    south = V._sides(h.rc_walls["1F"]["S"], q["cases"]["L1"]["openings_replace"][0]["row"][2])
    add("S-05", "移設の RC 開口の袖（玄関ドア）", "両袖 ≧ max(450, 0.3h)", "S " + "・".join(V._n(x) for x, _ in south), j(all(x >= y for x, y in south)))
    new = x3_new_openings(H)
    mh = q["mh4"]
    ov = sum(max(0, min(o[1], mh[1]) - max(o[0], mh[0])) for o in new)
    add("S-07", "X3 1F 新開口と人通口 MH-4 の重なり", "重なりなし", "X3 の新開口なし" if not new else V._n(ov), j(ov <= 0, "注意"), "v9.2 の 350 の重なりは解消")
    drop = {tuple(x) for x in q["cases"]["L1"]["parts_drop"]}
    gone = [r for r in L69.PARTS if (r[0], r[1], r[2], r[3]) in drop]
    mats = {w.mat for w in h0.walls if w.cat == "partition" and (w.floor, w.axis, w.c, w.a) in drop}
    add("S-10", "撤去する壁の種別", "全て LGS、RC 線の撤去なし", f"LGS {len(gone)} 本", j(mats == {"lgs"} and len(gone) == len(drop) and h.LV.RC_LINES == L69.RC_LINES))
    add("S-11", "X3（RC 耐力壁）が現行どおり", "開口と壁の区間が L0 と一致", "一致" if x3_same(H) else "相違", j(x3_same(H)), "1F・2F")

    gym = a[("1F", "ジム")]
    eg = ru["daylight_eff"]["ジム"]
    add("L-01", "採光 ジム", f"面積/7 ≦ {eg}m²", f"{gym / 7:.3f} ≦ {eg}", j(gym / 7 <= eg), f"面積 {gym:.4f}m²")
    aa, mm_, o = V.corridor_widths(q, h)
    add("L-03", "廊下の幅", "廊下 ≧1,000・主動線 ≧1,100", f"最小 {V._n(aa)}・主動線 {V._n(mm_)}・Y2 開口 {V._n(o)}", j(V._corridor_ok(q, h)))
    add("L-05", "玄関の内寸", "1,300", V._n(m["genkan_clear"]), j(m["genkan_clear"] == p["rules"]["genkan_clear"]), "間仕切りの西面 − G-S1 の扉面")
    hab = lambda hh: sorted((r.floor, r.name) for r in hh.rooms if r.habitable)  # noqa: E731
    add("L-06", "令117条等の適用外の前提", "L0 と同じ", "同じ" if hab(h0) == hab(h) else "変わる", "参考", "延べ・階数・居室の一覧")
    add("L-07", "シアター前室の音響ロック", "扉の数（参考値）", prev["L-07"][0], "注意", "v9.2 の値を引用（2F は不変）")
    add("L-08", "機械室と図書室", "v7.6 の簡易モデル（参考）", prev["L-08"][0], "注意", "v9.2 の値を引用（2F は不変。D-55 の壁 1 枚で接する）")
    add("L-09", "排煙・区画", "区画の変更の有無", prev["L-09"][0], "注意", "v9.2 の値を引用（2F は不変）")

    ok, t = V._risers(q, h)
    add("E-01", "立て管・床点検口", "全て PS 内", t, j(ok))
    hatch = [c for c in h.spec["long_life"]["hatches"] if c[0] == "CH-1"][0][2] if "hatches" in h.spec["long_life"] else V._find_hatch(h.spec, "CH-1")
    walls2 = F.wall_rects(h, "2F")
    rs = [sbox(*r) for r in V._rects_of(h, "2F", "廊下（西）")]
    hb = any(sbox(*hatch).intersection(w).area > 1 for w in walls2) or not any(x.buffer(1).contains(sbox(*hatch)) for x in rs)
    add("E-02", "天井点検口 CH-1", "壁と重ならず室の中", f"壁に重なる／室外 → 提案 {V._r(q['proposals']['CH-1'])}" if hb else "支障なし", j(not hb), "v9.2 L1 と同じ（2F は不変）")
    rec = V.receptacles_moved(q, h)
    add("E-05", "コンセントの付く壁", "外れる個数 0", f"{len(rec)}（{'・'.join(rec)}）", j(not rec), "v9.2 L1 と同じ（2F は不変）")
    rc = h.spec["receptacles"]["items"]
    bed = by["1MB-B1"].rect
    head = [i["id"] for i in rc if i["floor"] == "1F" and i["room"] == "主寝室" and i["side"] == "E" and bed[1] - 300 <= i["xy"][1] <= bed[3] + 300]
    add("E-07", "キングの頭側のコンセント", "ベッドの幅の内か 300 以内", "・".join(head) or "なし", j(bool(head), "注意"))
    anchor = h.spec["receptacles"]["anchor_ok"]
    behind = [f"{i['id']}（{it.id} の背）" for it in its if it.kind in ("cabinet", "tall") and it.h >= 700 and it.id not in anchor
              for i in rc if i["floor"] == it.floor and i.get("side") != "-" and it.poly().distance(Point(*i["xy"])) <= ru["receptacle_behind"] and i["z"] < it.h]
    add("E-08", "家具の背のコンセント", "なし（z が家具より低いもの）", "・".join(behind) or "なし", j(not behind, "注意"))
    inside = V._rect_in(q["pit_sump"], p["storage"]["rect"])
    add("E-09", "釜場と土間収納", "床の点検口の要否", f"{V._r(q['pit_sump'])} ⊂ 土間収納" if inside else "土間収納の外", j(not inside, "注意"), "床の点検口が要る")
    add("E-10", "土間収納の床", "かさ上げなし（土間レベル）", "0", "合格", "v9.2 の付室は FL まで 360 のかさ上げ")
    add("E-12", "空調・換気", "再計算しない", "再計算しない（参考）", "参考")

    ld = unary_union([sbox(*r) for n in ("リビング・ダイニング", "キッチン") for r in V._rects_of(h, "1F", n)])
    ok = [[x, y] for x, y in errs] == V.furniture_rules(q, "L1")["allowed_errors"] and ld.buffer(1).contains(by["L-T1"].poly())
    add("F-01", "家具の干渉", "L-T1 の室外のみ（許容）", f"{len(errs)} 件（" + "・".join(f"{x} {y}" for x, y in errs) + "）", j(ok))
    gap = by["K-I1"].rect[1] - by["L-T1"].rect[3]
    add("F-03", "テーブルとアイランド", "900〜1,000", V._n(gap), j(ru["table_gap"][0] <= gap <= ru["table_gap"][1]))
    b = V.bed_metrics(q, h, its)
    add("F-04", "キングの通路", "帯 600 に障害物なし・足元 ≧600", f"南 {V._n(b['s'])}・北 {V._n(b['n'])}・足元 {V._n(b['foot'])}", j(b["ov_s"] <= 1 and b["ov_n"] <= 1 and b["foot"] >= ru["bed_aisle"]))
    g0, g1 = ru["gap_ok"]
    nt = abs(b["n1_bed"]) < 1 and abs(b["n2_bed"]) < 1 and all(v <= g0 or v >= g1 for v in (b["n1_wall"], b["n2_wall"], b["n1_e"], b["n2_e"]))
    add("F-05", "ナイトテーブル", "ベッドとのすき間 0、壁とは 0〜5 か ≧250", f"N1 北 {V._n(b['n1_wall'])}・N2 南 {V._n(b['n2_wall'])}", j(nt))
    x = h.rc_walls["1F"]["X3"].c + h.t / 2
    zone = unary_union([sbox(x, o[0], x + 600, o[1]) for o in new])
    hit = [f"GYM{k + 1:02d} {n}" for k, (n, r, *_x) in enumerate(h.equipment) if sbox(*r).intersection(zone).area > 1]
    add("F-06", "X3 新開口の通行帯×本番のジム機器", "重ならない", "・".join(hit) or ("新開口なし" if not new else "重ならない"), j(not hit), "v9.2 の GYM03 との干渉は解消")
    for i, key, lab in (("F-07", "rect", "G-DAP の足跡"), ("F-08", "front", "G-DAP の前方の使用域")):
        ov = sbox(*q["v90_dap"][key]).intersection(zone).area
        add(i, f"X3 新開口の通行帯×v9.0 {lab}", "重ならない", "新開口なし" if not new else ("重なる" if ov > 1 else "重ならない"), j(ov <= 1, "要変更" if i == "F-07" else "注意"))
    add("F-09", "腰掛けベンチ G-B1", "玄関の内寸 1,300", "撤去" if "G-B1" not in by else "あり", "注意", "v9.2 L1 と同じ")
    add("F-14", "土間収納の引戸", "有効幅 ≧ 750", V._n(m["door_eff"]), j(m["door_eff"] >= p["rules"]["door_eff_min"], "注意"), "v9.2 の付室の開口（有効 650）に代わる")
    ts = [r for r in h.LV.PARTS if r[0] == "2F" and r[1] == "x" and r[2] == 5375][0]
    u0, u1, face = ts[6][0][0], ts[6][0][1], ts[2] + ts[5] / 2
    arc = (u0, face, u1, face + (u1 - u0))
    inarc = V._rect_in(arc, V._rects_of(h, "2F", "前室・機材（シアター）")[0])
    add("F-15", "Ts-50 の軌跡", "前室・機材の中", V._r(arc) + (" ⊂ 前室・機材" if inarc else " が外"), j(inarc))
    door = sbox(7225 - 75 - 600, p["door"][0], 7225 - 75, p["door"][1])
    obst = [i.id for i in its if i.floor == "1F" and i.base != "ceiling" and i.kind != "art" and i.poly().intersection(door).area > 1]
    add("F-16", "引戸の前 600 と引き代", "家具が掛からず、引き代が壁の中", f"家具 {len(obst)} 件・引き代の端 y{V._n(m['pocket_end'])} ≦ y{V._n(m['wall_end'])}",
        j(not obst and m["pocket_end"] <= m["wall_end"]))
    return rows


# ------------------------------------------------------------------ 面積・図
def area_rows(p, H) -> list:
    q = case_params(p)
    base = V.area_rows(V.params(), {"L0": H["L0"], "L1": H["L1"], "L2": None})
    new = V.area_rows(q, {"L0": H["L0"], "L1": H["L1r"], "L2": None})
    return base + [["L1'", *r[1:]] for r in new if r[0] == "L1"]


def fig_params(p) -> dict:
    q = case_params(p)
    q["png"]["titles"].update(p["png"]["titles"])
    q["png"]["probes"] = p["png"]["probes"]
    q["cases"]["L1"]["openings_add"] = [["1F", "X3", 0, 0]]   # v9.2 の作図は通行帯を読む。幅 0 で何も描かない
    return q


@contextlib.contextmanager
def _changes():
    old = list(V.CHANGES)
    V.CHANGES[:] = [(k, f"1F 土間収納（玄関側。X3 は現行どおり）" if k == "⑧" else s) for k, s in old]
    try:
        yield
    finally:
        V.CHANGES[:] = old


def _figure(p, H, name):
    q = fig_params(p)
    h = H["L1r"]
    fig, info = V.figure(h, q, name, "L1", V.items_case(h, q, "L1"))
    ar = fig.axes[1]
    sub = "L1'＝ジム付室を撤回した採用案（本番への反映は別の版）"
    for t in list(ar.texts):
        if t.get_text().startswith("L1＝"):
            info["texts"][info["texts"].index(t.get_text())] = sub
            t.set_text(sub)
        elif t.get_text().startswith("干渉（新設開口"):   # 凡例の最後の 1 件（新開口がないので除く）
            info["texts"].remove(t.get_text())
            t.remove()
            ar.patches[-1].remove()
    fig.canvas.draw()
    return fig, info


def render(p, H):
    out, infos = {}, {}
    with V88._render_ctx() as plt, _changes():
        for name in PNG_NAMES:
            fig, info = _figure(p, H, name)
            out[name] = V88.render_png(fig)
            infos[name] = info
            plt.close(fig)
    return out, infos


def case_json(p) -> str:
    obj = json.loads(V.case_json(case_params(p), "L1"))
    obj["case"] = "L1'"
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


# ------------------------------------------------------------------ 受入
HEADS = {"v93_areas": V.HEADS["v92_areas"],
         "v93_checks": ["id", "category", "item", "required", "value", "judge", "v92_judge", "note"],
         "v93_interp": V.HEADS["v92_interp"],
         "v93_accept": V.HEADS["v92_accept"]}


def csv_tables(D) -> dict:
    return {n: (HEADS[n], D[n.split("_")[1]]) for n in CSV_NAMES}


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
    ok = cur.startswith(old) and (rest.startswith("layout_v93:") or rest.startswith("\nlayout_v93:"))
    return ok, "HEAD0 の spec.yaml の後ろに layout_v93 を追記" if ok else "追記が layout_v93 でない"


def write_targets() -> list:
    return ["study/layout_v93/layout_v93.md"] + [f"study/layout_v93/{n}.png" for n in PNG_NAMES] + [f"study/layout_v93/{n}.csv" for n in CSV_NAMES] + \
        ["data/layout_v93/L1r.json", "docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _docs_ok(D, check_disk):
    bad = []
    written = (OUT / "layout_v93.md").exists()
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
                if d.get("stale_note_v93") != STALE_V93 or list(d)[-1] != "stale_note_v93":
                    bad.append("render_log の末尾")
            elif rel == "README.md":
                if sum(1 for ln in txt.split("\n") if ln.startswith("**v9.3**")) != 1:
                    bad.append("README")
            elif txt.count(f"\n## {DEFAULTS['brief_chapter']}. {BRIEF_TITLE}") != 1:
                bad.append("ブリーフの章")
    return not bad, "ブリーフ 98 章・README・render_log 末尾が冪等" if not bad else "・".join(bad)


def accept_rows(D, check_disk=True) -> list:
    p, H, q = D["p"], D["H"], case_params(D["p"])
    q92 = V.params()
    h, h92 = H["L1r"], H["L1"]
    rows = []

    def add(k, item, ok, detail):
        rows.append([k, item, "合格" if ok else "不合格", detail])

    spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    ok = params(spec) == DEFAULTS and p["version"] == VERSION
    add("K01", "パラメータ", ok, "spec.yaml の layout_v93＝DEFAULTS・version v9.3")
    m92, m = V.case_module(q92, "L1"), V.case_module(q, "L1")
    name = p["storage"]["name"]
    rd = (sorted({r[0] for r in set(m92.ROOMS) - set(m.ROOMS)}), sorted({r[0] for r in set(m.ROOMS) - set(m92.ROOMS)}))
    op_gone = [o for o in m92.OPENINGS if o not in m.OPENINGS]
    strip = lambda ps: sorted(repr(tuple(x[:7])) for x in ps)  # noqa: E731
    pd = [x for x in strip(m.PARTS) if x not in strip(m92.PARTS)]
    add("K02", "v9.2 L1 との差分",
        rd == ([p["removed_room"]], [name]) and len(op_gone) == 1 and op_gone[0][1] == "X3" and len(m.OPENINGS) == len(m92.OPENINGS) - 1 and len(pd) == 1 and len(m.PARTS) == len(m92.PARTS),
        "室 付室→土間収納・X3 の新開口の削除・土間の間仕切りの引戸")
    add("K03", "X3 が現行どおり", x3_same(H) and not x3_new_openings(H), "1F・2F の開口と壁の区間が L0 と一致")
    mm_ = metrics(p, H)
    x3_doors = [o for o in h.rc_walls["1F"]["X3"].openings if o.u0 < p["storage"]["rect"][3] and o.u1 > p["storage"]["rect"][1] and o.kind == "door"]
    add("K04", "玄関と土間収納",
        mm_["genkan_clear"] == p["rules"]["genkan_clear"] and abs(mm_["storage_m2"] - p["rules"]["storage_m2"]) < 1e-6 and mm_["door_eff"] >= p["rules"]["door_eff_min"] and not x3_doors,
        f"内寸 {mm_['genkan_clear']:.0f}・収納 {mm_['storage_m2']:.2f}m²・引戸の有効 {mm_['door_eff']:.0f}・ジム側の開口 {len(x3_doors)}")
    a, a92 = V.room_area(h), V.room_area(h92)
    keys = [k for k in set(a) | set(a92) if k[1] not in (name, p["removed_room"])]
    same_a = all(abs(a.get(k, 0) - a92.get(k, 0)) < 1e-6 for k in keys)
    it = lambda hh, pp: [(i.id, i.room, tuple(i.rect), i.name) for i in V.items_case(hh, pp, "L1")]  # noqa: E731
    add("K05", "他の室と家具が v9.2 L1 と同じ", same_a and it(h, q) == it(h92, q92), f"室 {len(keys)}・家具 {len(it(h, q))} 点")
    h0 = H["L0"]
    s0, s1 = HL.summary(h0), HL.summary(h)
    add("K06", "被覆面積・延べ・建築面積", all(abs(V.coverage(h, fl) - V.coverage(h0, fl)) <= 1e-6 for fl in ("1F", "2F")) and abs(s0["total"] - s1["total"]) < 1e-6 and
        abs(s0["building_area"] - s1["building_area"]) < 1e-6, f"延べ {s1['total']:.2f}・建築面積 {s1['building_area']:.3f}")
    wq, e = HL.wall_quantity(h), V._ecc(h)
    w_ok = all([round(wq[tuple(k.split("/"))][0], 1), round(wq[tuple(k.split("/"))][1], 2)] == v for k, v in p["expected"]["wall_q"].items())
    e_ok = all(abs(e[k] - v) <= 0.0005 for k, v in p["expected"]["ecc"].items())
    add("K07", "壁量・偏心率", w_ok and e_ok and all(v[1] >= q["y2_gate"]["wall_min_cm"] for v in wq.values()) and max(e.values()) <= q["y2_gate"]["ecc_max"],
        f"{V._qtext(wq)}／{V._etext(e)}")
    by = {r[0]: r for r in D["checks"]}
    ids = ["F-06", "F-08", "S-07", "E-10"]
    add("K08", "v9.2 の X3 由来の指摘の解消", all(by[i][5] == "合格" and by[i][6] != "合格" for i in ids), "・".join(f"{i} {by[i][6]}→{by[i][5]}" for i in ids))
    cnt = _count(D)
    ng = [r[0] for r in D["checks"] if r[5] == "要変更"]
    add("K09", "検査の判定", ng == p["expected"]["judge_ng"] and cnt == p["expected"]["judge_count"], f"{len(D['checks'])} 行・" + "・".join(f"{k} {v}" for k, v in cnt.items()))
    png2, _ = render(p, H)
    facts = {n: V.png_facts(D["png"][n], D["info"][n]["probes"]) for n in PNG_NAMES}
    probe_ok = all(f["got"] == [c for _, c in D["info"][n]["probes"]] for n, f in facts.items())
    add("K10", "PNG の形式・決定性・プローブ", png2 == D["png"] and all((f["w"], f["h"]) == (2200, 1600) for f in facts.values()) and probe_ok,
        f"2 枚 2200×1600・2 回の描画が一致・プローブ {sum(len(D['info'][n]['probes']) for n in PNG_NAMES)} 点")
    texts = [t for n in PNG_NAMES for t in D["info"][n]["texts"]]
    joined = "\n".join(texts)
    add("K11", "PNG の文字", name in joined and "CG ではない" in joined and "付室）" not in joined.replace("ジム付室を撤回", "").replace("ジム付室の撤回", "") and "X3 の開口" not in joined,
        "土間収納・CG ではない・付室の室名と X3 の開口の記載なし")
    gen = lambda: ([csv_text(HEADS["v93_areas"], area_rows(p, H)), csv_text(HEADS["v93_checks"], checks(p, H)), case_json(p), build_md(D)])  # noqa: E731
    g1 = gen()
    add("K12", "CSV・JSON・md", g1 == gen() and not any("\r" in s for s in g1), "2 回の生成が一致・CR なし")
    o1, d1 = existing_unchanged()
    o2, d2 = spec_append_only()
    add("K13", "既存の不変・spec.yaml 追記のみ", o1 and o2, f"{d1}／{d2}")
    add("K14", "文書", *_docs_ok(D, check_disk))
    return rows


def collect(check_disk=True) -> dict:
    p = params()
    H = houses(p)
    D = dict(p=p, H=H)
    D["areas"] = area_rows(p, H)
    D["checks"] = checks(p, H)
    D["interp"] = [list(r) for r in INTERP]
    D["png"], D["info"] = render(p, H)
    D["accept"] = accept_rows(D, check_disk)
    return D


def csv_text(head, rows):
    return V.csv_text(head, rows)


def _count(D):
    out = {k: 0 for k in ("合格", "注意", "要変更", "参考")}
    for r in D["checks"]:
        out[r[5]] += 1
    return out


# ------------------------------------------------------------------ 文書
def _tab(head, rows):
    return V._tab(head, rows)


def _changed_area_table(D):
    order, val = [], {}
    for r in D["areas"]:
        val[(r[0], r[1], r[2])] = r[6]
        if (r[1], r[2]) not in order:
            order.append((r[1], r[2]))
    rows = [[f, n] + [val.get((c, f, n), "—") for c in ("L0", "L1", "L1'")] for f, n in order
            if len({val.get((c, f, n), "—") for c in ("L0", "L1", "L1'")}) > 1]
    return _tab(["階", "室", "L0", "v9.2 L1", "L1'"], rows)


def build_md(D) -> str:
    p = D["p"]
    cnt = _count(D)
    q, e = HL.wall_quantity(D["H"]["L1r"]), V._ecc(D["H"]["L1r"])
    L = ["# ジム付室の撤回と改訂案 L1'（v9.3）", "",
         "> 試算（study）。図は matplotlib の 2D 平面図（CG ではない）。本番の間取り・家具・図面・3D・CG・IFC・finance は変更していない。",
         f"> {ADOPTED}", "",
         "## 1. 依頼と変更", "",
         "依頼（施主・原文）: 「ジム付室は撤回します。」", ""]
    L += _tab(["項目", "v9.2 L1", "v9.3 L1'"], [
        ["800×1,900（1.52m²）", "ジム（付室）。ジム計 29.1475m²", "土間収納（玄関側・土間レベル・引戸 W800）。ジム 27.6275m²"],
        ["X3（RC 耐力壁）", "1F に W700 の開口を新設", "現行 v6.9 のまま"],
        ["玄関の内寸", "1,300", "1,300（不変）"],
        ["その他の L1 の項目", "①〜⑦", "不変"],
    ])
    L += ["", "## 2. 解釈と施主確認事項", ""]
    L += _tab(["ID", "項目", "採用", "代替", "確認"], D["interp"])
    L += [""] + [f"- {k}: {v}" for k, v in p["confirm"].items()]
    L += ["- v9.2 の C-08（X3 の開口）は撤回により不要。C-01〜C-07・C-10 は未回答のまま（C-09 は回答済み）。", "",
          "## 3. v9.2 の指摘の解消", ""]
    ids = ["F-06", "F-08", "S-07", "E-10", "F-14"]
    by = {r[0]: r for r in D["checks"]}
    L += _tab(["ID", "項目", "v9.2", "v9.3", "値"], [[i, by[i][2], by[i][6], by[i][5], by[i][4]] for i in ids])
    L += ["", "F-14 は対象が付室の開口（有効 650）から土間収納の引戸（有効 750）に変わる。", "",
          "## 4. 検査", "",
          f"{len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "（全行は `v93_checks.csv`）。",
          f"壁量 {V._qtext(q)}。偏心率 {V._etext(e)}（簡易法）。", ""]
    L += _tab(["ID", "項目", "値", "判定", "備考"], [[r[0], r[2], r[4], r[5], r[7]] for r in D["checks"] if r[5] != "合格"])
    L += ["", "## 5. 面積（変わる室。m²）", ""]
    L += _changed_area_table(D)
    L += ["", "## 6. 図", "", "![1F](v93_1F.png)", "", "![2F](v93_2F.png)", "",
          "見方: 橙＝現行から変更した室、灰の破線＝撤去した壁・旧位置。",
          "", "## 7. 本番化のときの残り", "",
          "天井点検口 CH-1、コンセント 3 個、PW1-MBR-11、土間収納の下の釜場の点検口、土間収納の照明、図面・3D・CG・IFC の再生成（render_log `stale_note_v93`）。壁量・偏心率は簡易法で、構造の確認は構造設計者による。", "",
          "成果物: `study/layout_v93.py`、`study/layout_v93/`、`data/layout_v93/L1r.json`、`spec.yaml` の `layout_v93`、`tests/test_v93.py`、ブリーフ 98 章、README。"]
    return "\n".join(L) + "\n"


def brief_text(D, N=98) -> str:
    cnt = _count(D)
    L = [f"## {N}. {BRIEF_TITLE}", "",
         "- 施主指示「ジム付室は撤回します。」。97 章の L1 から、ジム（付室）と X3 の新開口 W700 をやめる（X3 は現行どおり）。玄関の内寸 1,300 と L1 の他の項目は維持。",
         f"- **{ADOPTED}**",
         "- 【解釈】余る 800×1,900（1.52m²）は玄関側の土間収納（土間側の引戸 W800、ジム側は開口なし）。代替: 玄関ホールに含める／開口なしの壁内空間／ホール側から開く収納（C-11・C-12）。",
         "- 97 章の F-06（本番 GYM03 との干渉）・F-08・S-07（MH-4 との重なり）・E-10（付室の床）は解消。C-08 は不要。",
         f"- 検査 {len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "。要変更は E-02（天井点検口 CH-1）・E-05（コンセント 3 個）で、97 章の L1 と同じ。",
         "- 詳細は `study/layout_v93/layout_v93.md`。本番の間取り・図面・3D・CG・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。"]
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    return ("**v9.3**（ジム付室の撤回）: 施主指示で v9.2 の改訂案 L1 から「ジム（付室）」と X3 の新開口 W700 をやめた L1' を採用案とする（X3 は現行どおり、玄関内寸 1,300 は維持）。"
            "余る 1.52m² は【解釈】玄関側の土間収納。本番の間取り・図面・3D・CG・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。finance は変更していない。"
            "`dist/render/render_log.json` に `stale_note_v93`。`python3 study/layout_v93.py --write` で生成、`python3 -m pytest tests/test_v93.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v93", None)
    d["stale_note_v93"] = STALE_V93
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
    art = ("- `study/layout_v93/layout_v93.md`・`study/layout_v93/v93_{1F,2F}.png`・`study/layout_v93/v93_{areas,checks,interp,accept}.csv`・`data/layout_v93/L1r.json`"
           "（v9.3：ジム付室の撤回。`study/layout_v93.py`）")
    cmds = ["python3 study/layout_v93.py --write        # v9.3 ジム付室の撤回（PNG 2 枚・CSV 4 本・JSON 1・md。決定的。v7.8〜v9.2 の --write は再実行しない）",
            "python3 -m pytest tests/test_v93.py -q           # v9.3 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v9.3**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/layout_v93/layout_v93.md`") or ln.startswith("python3 study/layout_v93.py") or ln.startswith("python3 -m pytest tests/test_v93.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v9.2**"):
            res += ["", readme_text(D)]
        elif ln.startswith("- `study/layout_v92/layout_v92.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v92.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(D):
    OUT.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        (OUT / f"{name}.csv").write_text(csv_text(head, rows), encoding="utf-8", newline="\n")
    (OUT / "layout_v93.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n, b in D["png"].items():
        (OUT / f"{n}.png").write_bytes(b)
    (DATA / "L1r.json").write_text(case_json(D["p"]), encoding="utf-8", newline="\n")
    update_render_log(ROOT / "dist" / "render" / "render_log.json")
    update_brief(ROOT / "docs" / "kawazanyo_design_brief_v3.md", D)
    update_readme(ROOT / "README.md", D)


def summary(D) -> str:
    L = ["検査: " + "・".join(f"{k} {v}" for k, v in _count(D).items())]
    L += [f"{r[0]} {r[1]} {r[2]} {r[3]}" for r in D["accept"]]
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
