"""v7.8 ランドリーと収納（脱衣）の統合（L 字）と配置（施主スケッチ）の試算。

    python3 src/laundry_v78.py            # 要約（推奨案・面積・C8/C9・空調の結論）
    python3 src/laundry_v78.py --write    # docs/laundry/v78_*.csv・docs/laundry_v78.md・docs/laundry_v78_*.png・render_log の stale_note_v78
    python3 src/laundry_v78.py --brief    # ブリーフ 84 章の本文
    python3 src/laundry_v78.py --readme   # README の v7.8 段落

試算版: 本番の間取り（v6.9）・家具・図面は変えない。hvac_v75・hvac_v76・hvac_v77 は書き換えず再利用する。
乱数なし・決定的。仮定値は spec.yaml の laundry_v78（欠けたキーは KeyError）。finance 未反映。
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import sys
import types
from pathlib import Path

import yaml
from shapely.geometry import Point, box
from shapely.ops import unary_union
import shapely

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as H76  # noqa: E402
import hvac_v77 as HV7  # noqa: E402
import house_legal as HLG  # noqa: E402
import performance as PF  # noqa: E402
import layout_v69 as L69  # noqa: E402
from house import House  # noqa: E402

STALE_V78 = "v7.8 ランドリーと収納（脱衣）の統合（L 字）と配置の試算。本番の間取り（v6.9）・家具・図面は変えていない。図面・3D・CG・IFC は再生成していない"
VARIANTS = ("A", "B")
DRYERS = ("L2a", "L2b")
CASES = ("S0", "S0o", "S1", "S2", "S3", "A0")
SEASON_JP = {"winter": "冬", "mid": "中間", "summer": "夏"}
LAUNDRY_ID = "1F ランドリー"


# ------------------------------------------------------------------ パラメータ・幾何
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return copy.deepcopy(spec["laundry_v78"])


def _area(r) -> float:
    return (r[2] - r[0]) * (r[3] - r[1]) / 1e6


def room_polygon(p):
    return unary_union([box(*r) for r in p["merge"]["rects"]])


def geometry(p) -> dict:
    r_low, r_up = p["merge"]["rects"]
    rw = p["merge"]["removed_wall"]
    rm_len = rw["u1"] - rw["u0"]
    a_low, a_up = _area(r_low), _area(r_up)
    old_laundry = _area(r_low)
    old_storage = _area((100, 8650, 3400, 9650))
    ceil_m = 2.8
    wall_floor = rm_len * rw["t"] / 1e6
    return dict(rect_low=list(r_low), rect_up=list(r_up), area_low=a_low, area_up=a_up, area_total=a_low + a_up,
                area_old_laundry=old_laundry, area_old_storage=old_storage, area_old_sum=old_laundry + old_storage, wall_floor=wall_floor,
                tatami=(a_low + a_up) / 1.62, ceil_m=ceil_m, vol_geo=(a_low + a_up) * ceil_m,
                vol_model=(old_laundry + old_storage) * ceil_m, area_model=old_laundry + old_storage,
                inner_low=(r_low[2] - r_low[0], r_low[3] - r_low[1]), inner_up=(r_up[2] - r_up[0], r_up[3] - r_up[1]),
                west_wall=r_up[3] - r_low[1], removed_len=rm_len, removed_t=rw["t"])


def chosen_dryer() -> str:
    """v7.7 の採否（docs/hvac/v77_laundry_cases.csv の「採用」の行）。"""
    for r in csv.DictReader(open(ROOT / "docs" / "hvac" / "v77_laundry_cases.csv", encoding="utf-8")):
        if r["採否"] == "採用":
            return r["洗濯ケース"]
    raise ValueError("v77_laundry_cases.csv に採用の行がない")


def v77_recommended() -> dict:
    """v7.7 の推奨ケース（docs/hvac/v77_cases.csv の「推奨（本判定）」が 1 の行）。"""
    rows = list(csv.DictReader(open(ROOT / "docs" / "hvac" / "v77_cases.csv", encoding="utf-8")))
    rec = [r["ケース"] for r in rows if r["推奨（本判定）"] == "1"]
    ref = [r["ケース"] for r in rows if r["参考推奨（同時ピーク）"] == "1"]
    return dict(rec=rec[0] if rec else "S2", ref=ref[0] if ref else "", laundry=chosen_dryer())


def _dryer_rect(p, dryer):
    d = p["items"]["dryer"]
    y0 = d["y0"]
    w, dd = d[dryer]["w"], d[dryer]["d"]
    return (100, y0, 100 + dd, y0 + w)


def items(p, variant, dryer) -> list:
    it = p["items"]
    pipes = it["pipes"]
    px0, px1 = pipes["x"]
    rows = [
        dict(id="L-WM", name="洗濯機（12kg、防振架台 H100 込み）", rect=tuple(it["washer"]["rect"]), h=it["washer"]["h"], front=it["washer"]["front"], note="2F 廊下（北西）の真下"),
        dict(id="L-PAN", name="洗濯機パン 640×640", rect=tuple(it["washer"]["pan"]), h=0, front="", note="トラップは北西寄り。CO-7（y7,900）への立下りはピット内（U5）"),
        dict(id="L-TD", name=f"衣類乾燥機（{dryer}）", rect=_dryer_rect(p, dryer), h=it["dryer"]["h"], front=it["dryer"]["front"],
             note="床置き（積まない）。ドレンは洗濯機パンへ（ホース ≦1m）" if dryer == "L2a" else "床置き（積まない）。排気 y8,450・給気 y7,300（FL+900）で西壁 RC を貫通"),
        dict(id="L-ST", name="収納（帯。扉なしの棚 5 段）", rect=tuple(it["storage"]["rect"]), h=it["storage"]["h"], front=it["storage"]["front"], note="北は UB 壁（外壁に面しない）"),
        dict(id="L-SK", name="作業カウンター＋スロップシンク（縦置き）", rect=tuple(it["counter"]["rect"]), h=it["counter"]["h"], front=it["counter"]["front"],
             note=f"シンク中心 {tuple(it['counter']['sink_xy'])}。x3,400 の壁（洗面・脱衣側）に付ける"),
        dict(id="L-DK", name="掃除ロボットのドック（カウンター下・南端）", rect=tuple(it["dock"]["rect"]), h=it["dock"]["h"], front=it["dock"]["front"], note="提案 D1（スケッチに無い）。シンクの給排水を分岐"),
    ]
    for i, y in enumerate(pipes[variant]):
        rows.append(dict(id=f"L-HP{i + 1}", name=f"物干しパイプ {i + 1}/3（天井付け・取外し式、L{px1 - px0:,}）", rect=(px0, y, px1, y), h=None, front="", note=f"案 {variant}。FL+天井−{pipes['z_from_ceiling']}"))
    return rows


def garment_rects(p, variant) -> list:
    px0, px1 = p["items"]["pipes"]["x"]
    g = p["checks"]["garment_half"]
    return [(px0, y - g, px1, y + g) for y in p["items"]["pipes"][variant]]


def _obstacles(p, dryer):
    it = p["items"]
    return [tuple(it["washer"]["rect"]), _dryer_rect(p, dryer), tuple(it["storage"]["rect"]), tuple(it["counter"]["rect"])]


def free_region(p, variant, dryer, loaded):
    obs = [box(*r) for r in _obstacles(p, dryer)]
    if loaded:
        obs += [box(*r) for r in garment_rects(p, variant)]
    return room_polygon(p).difference(unary_union(obs))


def _passable(F, w) -> list:
    """幅 w で通れる自由領域（erosion。0.5mm の許容）。"""
    return F.buffer(-(w / 2.0 - 0.5))


def _same_component(G, a, b) -> bool:
    if G.is_empty:
        return False
    geoms = list(G.geoms) if hasattr(G, "geoms") else [G]
    for g in geoms:
        if g.buffer(1.0).contains(Point(a)) and g.buffer(1.0).contains(Point(b)):
            return True
    return False


E_PT = (4700.0, 7875.0)
W_PT = (1250.0, 7875.0)


def pass_width(p, variant, dryer, loaded=True) -> int:
    F = free_region(p, variant, dryer, loaded)
    step = p["checks"]["step_mm"]
    lo, hi = 0, int(2400 // step)
    # 二分探索（幅は単調に減る性質）。k*step が通れる最大の k
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _same_component(_passable(F, mid * step), E_PT, W_PT):
            lo = mid
        else:
            hi = mid - 1
    return int(lo * step)


# ------------------------------------------------------------------ C1〜C12
def _status(ok) -> str:
    return "ok" if ok else "ng"


def hang_capacity(p, share=None, key="L2a") -> dict:
    ck = p["checks"]
    px0, px1 = p["items"]["pipes"]["x"]
    L = (px1 - px0) / 1000.0
    cap = 3 * L * ck["kg_per_m"]
    hp = HV7.make_params({"laundry.dryer_share": share} if share is not None else {})
    am = HV7.laundry_amounts(hp, key)
    return dict(capacity=cap, L=L, ref=ck["kg_hang_ref"], kg_hang=am["kg_hang"], share=am["share"], kg_wash=am["kg_wash"])


def checks(p, variant, dryer) -> list:
    ck = p["checks"]
    it = p["items"]
    px0, px1 = it["pipes"]["x"]
    rows = []

    def add(cid, val, crit, st, txt):
        rows.append(dict(id=cid, variant=variant, dryer=dryer, value=val, criterion=crit, status=st, text=txt))

    d = _dryer_rect(p, dryer)
    wm = tuple(it["washer"]["rect"])
    gar = garment_rects(p, variant)
    # C1
    add("C1", d[3], "乾燥機の北端 ≦ 8,550", _status(d[3] <= 8550), f"乾燥機の北端 y{d[3]:,.0f}")
    # C2
    xmax = max(wm[2], d[2])
    v2 = px0 - xmax
    add("C2", v2, f"機器前の通路 ≧ {ck['aisle_min']}", _status(v2 >= ck["aisle_min"]), f"パイプ西端 x{px0:,} − 機器の東端 x{xmax:,.0f}")
    # C3
    lim = ck["window"]["z_fl"][0] - 50
    hm = max(it["washer"]["h"], it["dryer"]["h"])
    add("C3", hm, f"機器の高さ ≦ 窓下端 {ck['window']['z_fl'][0]:,}−50", _status(hm <= lim), f"洗濯機 {it['washer']['h']:,}・乾燥機 {it['dryer']['h']:,}")
    # C4
    y_front = it["storage"]["rect"][1]
    sx0, sx1 = it["storage"]["rect"][0], it["storage"]["rect"][2]
    dist = []
    for r in [d, wm] + gar:
        if min(r[2], sx1) - max(r[0], sx0) > 0 and r[3] <= y_front:
            dist.append(y_front - r[3])
    v4 = min(dist)
    add("C4", v4, f"収納の前 ≧ {ck['storage_front_min']}", _status(v4 >= ck["storage_front_min"]), "収納の前面 y9,250 から南の障害物（乾燥機・干し物）の北端まで")
    # C5
    cx = it["counter"]["rect"][0]
    cy0, cy1 = it["counter"]["rect"][1], y_front

    def front_dist(y0, y1):
        xs = [100.0]
        for r in [d, wm, tuple(it["storage"]["rect"])] + gar:
            if min(r[3], y1) - max(r[1], y0) > 0 and r[2] <= cx:
                xs.append(r[2])
        return cx - max(xs)
    v5 = front_dist(cy0, cy1)
    add("C5", v5, f"カウンターの前 ≧ {ck['counter_front_min']}", _status(v5 >= ck["counter_front_min"]), "カウンター前面 x2,950 から西の障害物（なければ外壁内面 x100）まで")
    # C6
    dk = it["dock"]["rect"]
    v6 = front_dist(dk[1], dk[3])
    add("C6", v6, f"ドックの前 ≧ {ck['dock_front_min']}", _status(v6 >= ck["dock_front_min"]), "ドック前面 x2,950 から西（y8,550〜9,000）の障害物まで")
    # C7
    v7 = 5300 - px1
    add("C7", v7, f"東の扉まわり ≧ {ck['door_zone_min']}", _status(v7 >= ck["door_zone_min"]), f"x5,300 − パイプ東端 x{px1:,}（R1・R2・R3 を結ぶ帯）")
    # C8
    v8 = pass_width(p, variant, dryer, True)
    v8e = pass_width(p, variant, dryer, False)
    if v8 >= ck["pass_ok"]:
        st8, tx8 = "ok", "正面で通れる"
    elif v8 >= ck["pass_side"]:
        st8, tx8 = "要確認", "横向きなら通れる（450〜600）"
    else:
        st8, tx8 = "ng", "干している間は奥（西の機器・収納・カウンター）へ通れない"
    add("C8", v8, f"通り抜け幅 ≧ {ck['pass_ok']}（横向き ≧ {ck['pass_side']}）", st8, f"干している間: {tx8}（空のとき {v8e}）")
    # C9
    hc = hang_capacity(p, None, dryer)
    add("C9", hc["capacity"], f"容量 ≧ {ck['kg_hang_ref']}kg/洗濯日", "ok" if hc["capacity"] >= hc["ref"] else "要確認", f"3×{hc['L']:.1f}m×{ck['kg_per_m']}kg/m（室内干し {hc['kg_hang']:.0f}kg/洗濯日）")
    # C10
    wy0, wy1 = ck["window"]["y"]
    inside = all(min(r[3], wy1) - max(r[1], wy0) > 0 for r in gar)
    add("C10", sum(1 for r in gar if min(r[3], wy1) - max(r[1], wy0) > 0), "干し物の帯が AW-14 の y 範囲と重なる（参考）", "ok" if inside else "要確認", "参考。AW-14 は FIX で通風なし")
    # C11
    if dryer == "L2b":
        lay = HV7.params()["laundry_layout"]
        ex_y, in_y = 8450.0, 7300.0
        in_back = d[1] <= ex_y <= d[3]
        gap = ck["window"]["z_fl"][0] - (lay["sleeve_z_fl"] + lay["sleeve_od"] / 2.0)
        ok11 = in_back and gap >= lay["edge_min"] and in_y >= 7200 + lay["edge_min"]
        add("C11", gap, f"窓下端との離れ ≧ {lay['edge_min']}", _status(ok11), f"排気 y{ex_y:,.0f} は乾燥機背面（y{d[1]:,.0f}〜{d[3]:,.0f}）内・給気 y{in_y:,.0f}（FL+{lay['sleeve_z_fl']}）")
    else:
        add("C11", 0, "L2b のみ", "ok", "L2a は貫通なし（対象外）")
    # C12
    swing = swing_doors()
    add("C12", len(swing), "開き戸 0", _status(len(swing) == 0), "統合後の室に開き戸なし（収納の片開き戸は壁ごと撤去）" if not swing else "開き戸あり: " + "・".join(swing))
    return rows


def swing_doors() -> list:
    """統合後の室に面する開き戸（layout_v69 の PARTS・OPENINGS から）。撤去する壁の戸は除く。"""
    out = []
    rm_u0, rm_u1 = 100, 3400
    for pt in L69.PARTS:
        fl, ax, c, a, b, t, doors = pt[0], pt[1], pt[2], pt[3], pt[4], pt[5], pt[6]
        if fl != "1F":
            continue
        for dr in doors:
            u0, u1, kind = dr[0], dr[1], dr[2]
            if kind != "swing":
                continue
            if ax == "x" and c == 8600 and u0 >= rm_u0 and u1 <= rm_u1:
                continue
            touch = False
            if ax == "x" and c in (8600,) and a < 5300:
                touch = True
            if ax == "y" and c == 3450 and 8650 <= u0 <= 9650:
                touch = True
            if touch:
                out.append(f"{ax}{c} u{u0}〜{u1}")
    return out


def decide_variant(p, dryer=None) -> dict:
    dryer = dryer or chosen_dryer()
    ck = p["checks"]
    info = {}
    for v in VARIANTS:
        rows = {r["id"]: r for r in checks(p, v, dryer)}
        info[v] = dict(c8=rows["C8"]["value"], c9=rows["C9"]["value"])
    cand = [v for v in VARIANTS if info[v]["c8"] >= ck["pass_side"]]
    if cand:
        best = sorted(cand, key=lambda v: (-info[v]["c9"], -info[v]["c8"], v))[0]
    else:
        best = "A"
    return dict(variant=best, info=info, dryer=dryer)


# ------------------------------------------------------------------ 動線（5.2）
def _grid_region(F, step, tol_pass):
    import numpy as np
    G = F.buffer(-(tol_pass / 2.0 - step / 2.0) + 1.0)
    xs = np.arange(0, 5400 + 1, step, dtype=float)
    ys = np.arange(7100, 9800 + 1, step, dtype=float)
    X, Y = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(G, X.ravel(), Y.ravel()).reshape(X.shape) if not G.is_empty else np.zeros(X.shape, bool)
    return xs, ys, inside


def _bfs(inside, start):
    from collections import deque
    ny, nx = inside.shape
    dist = {start: 0}
    dq = deque([start])
    while dq:
        i, j = dq.popleft()
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = i + di, j + dj
            if 0 <= a < ny and 0 <= b < nx and inside[a, b] and (a, b) not in dist:
                dist[(a, b)] = dist[(i, j)] + 1
                dq.append((a, b))
    return dist


def _snap(xs, ys, inside, pt, maxd=400.0):
    import numpy as np
    best = None
    ii, jj = np.nonzero(inside)
    for i, j in zip(ii, jj):
        d = math.hypot(xs[j] - pt[0], ys[i] - pt[1])
        if d <= maxd and (best is None or d < best[0] - 1e-9 or (abs(d - best[0]) <= 1e-9 and (i, j) < best[1])):
            best = (d, (int(i), int(j)))
    return best[1] if best else None


FLOW_SEGS = [("洗濯機→乾燥機", "washer", "dryer"), ("乾燥機→物干し", "dryer", "pipes"), ("物干し→カウンター", "pipes", "counter"),
             ("カウンター→収納", "counter", "storage"), ("収納→R1（洗面・脱衣）", "storage", "R1"), ("R1→乾燥機", "R1", "dryer"),
             ("R2（廊下（北））→乾燥機", "R2", "dryer"), ("R3（キッチン）→乾燥機", "R3", "dryer")]


def flow(p, variant, dryer=None) -> list:
    dryer = dryer or chosen_dryer()
    ck = p["checks"]
    step = 50
    pts = p["flow_points"]
    rows = []
    cache = {}
    for loaded in (False, True):
        F = free_region(p, variant, dryer, loaded)
        xs, ys, inside = _grid_region(F, step, ck["pass_side"])
        for name, a, b in FLOW_SEGS:
            sa = _snap(xs, ys, inside, pts[a])
            sb = _snap(xs, ys, inside, pts[b])
            dmm = None
            if sa is not None and sb is not None:
                if sa not in cache.get(loaded, {}):
                    cache.setdefault(loaded, {})[sa] = _bfs(inside, sa)
                dd = cache[loaded][sa].get(sb)
                if dd is not None:
                    dmm = dd * step
            rows.append(dict(segment=name, variant=variant, loaded=loaded, dist=dmm))
    return rows


# ------------------------------------------------------------------ 日照（3.3）
def sun_reach(p) -> list:
    ck = p["checks"]
    d = p["items"]["pipes"]["x"][0] - ck["window"]["inner_x"]
    z_top = 2800 - p["items"]["pipes"]["z_from_ceiling"]
    z_bot = z_top - p["checks"]["garment_len"]
    out = []
    for a in ck["sun_alt"]:
        t = math.tan(math.radians(a))
        lo = ck["window"]["z_fl"][0] - d * t
        hi = ck["window"]["z_fl"][1] - d * t
        ov = max(0.0, min(hi, z_top) - max(lo, z_bot))
        out.append(dict(alt=a, lo=lo, hi=hi, overlap=ov, d=d, z_bot=z_bot, z_top=z_top))
    return out


# ------------------------------------------------------------------ 構造（6 章）
class _WallProxy:
    """y8,600 の LGS（撤去する範囲 u100〜3,400）を外した House の代理。"""

    def __init__(self, h, p):
        self._h = h
        rw = p["merge"]["removed_wall"]
        walls = []
        for w in h.walls:
            if w.floor == rw["floor"] and w.axis == rw["axis"] and abs(w.c - rw["c"]) < 1 and w.mat == "lgs" and w.a <= rw["u0"] and w.b >= rw["u1"]:
                w2 = copy.copy(w)
                w2.a = rw["u1"]
                w2.openings = [op for op in w.openings if op.u0 >= rw["u1"]]
                walls.append(w2)
            else:
                walls.append(w)
        self.walls = walls

    def __getattr__(self, k):
        return getattr(self._h, k)


def struct_check(h, p=None) -> dict:
    p = p or params()
    rw = p["merge"]["removed_wall"]
    # S1: RC の壁（cat == "wall"）に y8,600（±100）で x100〜3,400 にかかる壁がない
    rc_hits = [(w.floor, w.axis, w.c, w.a, w.b) for w in h.walls
               if w.floor == "1F" and w.cat == "wall" and w.axis == "x" and abs(w.c - rw["c"]) <= 100 and min(w.b, rw["u1"]) - max(w.a, rw["u0"]) > 0]
    rc_lines = [ln for ln in L69.RC_LINES if ln[1] == "x" and abs(ln[2] - rw["c"]) <= 100]
    s1 = not rc_hits and not rc_lines
    # S2: PARTS に LGS D-45
    s2_rows = [pt for pt in L69.PARTS if pt[0] == "1F" and pt[1] == "x" and pt[2] == rw["c"] and pt[3] == rw["u0"] and pt[4] == 5300 and pt[7] == "D-45"]
    s2 = len(s2_rows) == 1
    # S3: 壁量・偏心率
    wq0 = HLG.wall_quantity(h)
    st0 = PF.seismic(h)["stories"]
    px = _WallProxy(h, p)
    wq1 = HLG.wall_quantity(px)
    st1 = PF.seismic(px)["stories"]
    max_rel = 0.0
    rows = []
    for k in sorted(wq0):
        for i, nm in enumerate(("L", "rate")):
            a, b = wq0[k][i], wq1[k][i]
            rel = abs(a - b) / max(abs(a), 1e-30)
            max_rel = max(max_rel, rel)
        rows.append(dict(kind="壁量", key=f"{k[0]} {k[1]}", before=wq0[k][0], after=wq1[k][0], rate_before=wq0[k][1], rate_after=wq1[k][1]))
    for k in sorted(st0):
        a, b = st0[k]["ecc"], st1[k]["ecc"]
        rel = abs(a - b) / max(abs(a), 1e-30)
        max_rel = max(max_rel, rel)
        rows.append(dict(kind="偏心率", key=f"{k[0]} {k[1]}", before=a, after=b, rate_before=None, rate_after=None))
    s3 = max_rel <= 1e-12
    s4_text = ("2F の床（ピット WN 区画上のスラブ、RC 壁 X1・X2・Y3・北外壁で囲む 5.3×5.2m）は RC 壁で支持され、y8,600 の LGS D-45（間仕切り・撤去する u100〜3,400）を支点にしない。"
               "UB（浴室）の壁 y9,700・x3,450 は残す。構造設計者に確認（U6）。")
    return dict(s1=s1, s2=s2, s3=s3, s4=True, max_rel=max_rel, rc_hits=rc_hits, rc_lines=[list(x[:3]) for x in rc_lines], rows=rows, s4_text=s4_text, ok=s1 and s2 and s3)


# ------------------------------------------------------------------ 本番化の影響（4.1）
def impact_rows() -> list:
    R = [
        ("構造（壁量・偏心率）", "撤去する y8,600 は PARTS（LGS、House._lgs(cat=\"partition\")）。house_legal.wall_quantity は cat==\"wall\"（RC）だけを数え、performance.gravity_center は 1F 層の間仕切を均等荷重 0.5kN/m² で入れる → 変化なし見込み",
         "6 章の必須確認（数値で同一を確認）", "src/house_legal.py・src/performance.py", "tests/test_v78.py::t12"),
        ("LEGAL「水回り（浴室・洗面脱衣・ランドリー）の位置・面積」", "requirements.targets_m2.ランドリー 7.02±tol → 10.65 で不合格になる。R[(\"1F\",\"ランドリー\")][0]（先頭矩形だけ）で隙間を見ている",
         "requirements.targets_m2 の変更（spec の既存行の変更）、house_legal の L 字対応", "spec.yaml・src/house_legal.py", "tests/test_v61_layout.py"),
        ("LEGAL「室面積（v6.1 W1 の目標）」", "同上", "同上", "spec.yaml・src/house_legal.py", "tests/test_v61_layout.py::test_room_areas"),
        ("LEGAL「家事動線（洗う→乾かす→しまう）」", "文言が「ドラム式洗濯乾燥機 ×2」「洗面・脱衣↔ランドリーは Y3 側の引戸」、面積は [...][0].area（7.02 のまま出る）",
         "文言・L 字の面積和", "src/house_legal.py", "tests/test_v61_layout.py"),
        ("LEGAL 音源の距離", "ランドリー（音源）の矩形が北へ伸び、上の部分が 2F 居室B・C の下に入る。洗濯機は 2F 廊下（北西）の下へ移る（有利）", "再計算", "src/house_legal.py", "tests/test_v70.py"),
        ("面積集計・9m² 単位", "延床（壁芯）不変。室面積の和 +0.33m²。space_v68 の対象帯（東列）は無関係、gaps_all（参考）は壁 0.33m² が室に変わる", "再計算のみ", "src/layout_v68.py（参照のみ）", "—"),
        ("PS・配管・FH・CO", "PS-M・DS-1 は無関係。FH なし。CO-7 (460,7900) はピット内（床に出ない）で洗濯機パンの立下りから接続。シンクが (3175, 9300) へ移るので、ピット WN 区画内に枝管 (3175,9300)→(3175,7900) の延長と CO-8（新設提案）。マンホール MH-3・MH-8 から点検",
         "long_life.branches・cleanouts・wet_points の変更", "spec.yaml", "tests/test_long_life.py"),
        ("CO-7 と洗濯機パン", "パンのトラップ（北西寄り）と CO-7 の位置関係", "U5（設備設計）", "spec.yaml", "—"),
        ("電気コンセント（receptacles.py、180 口）", "個数は不変。PW1-LDY-04 (3100,8550,N)・-05 (950,8550,N) は撤去する壁の上→移設。PD1-07（乾燥機）は乾燥機の背面へ、L2b なら 200V 30A。PD1-08（ドック）はカウンター下へ。receptacles.counters・wet_points の R-SK も移る",
         "付録 A.3 の移設案", "src/receptacles.py・spec.yaml", "tests/test_v70.py"),
        ("照明（lighting.py _override）", "ランドリーの線照明は y7,875・x900〜5,200 の 1 本（r.name.startswith(\"ランドリー\") で矩形ごとに同じ線を返す＝L 字の 2 つ目の矩形で誤る）。パイプ y7,875 の真上で影になる",
         "パイプの間に 2 本＋上の部分に 1 本（付録 A.3）、照度 300lx の再計算", "src/lighting.py", "tests/test_lighting.py"),
        ("換気", "ランドリーはデシカの還気室（hvac_v75.desica.ra_rooms）。統合で容積比の配分が増える（8 章で数値）。旧 収納（脱衣）は還気なし", "RA グリルの位置（物干しの上が望ましい。U8）", "spec.yaml", "tests/test_v75.py"),
        ("Wi-Fi AP", "LGS 1 枚分の減衰が減る（ランドリー・旧収納の範囲）。test_wifi の水回り 5 室の数は不変", "再計算", "src/wifi.py", "tests/test_wifi.py"),
        ("図面 A-03（1F 平面）", "壁・扉・室名・家具・寸法", "再生成（本番化時）", "src/house_sheets.py", "tests/baseline_dxf_normalized.json"),
        ("3D・CG・IFC", "間取りが変われば stale", "render_log に stale_note（stale_since は \"v7.0\" のまま）", "dist/render/render_log.json", "—"),
        ("家具（furniture.py）", "R-WD×2→洗濯機＋乾燥機、R-SK・R-DK 移設、R-HP ×3、収納（帯）新設", "付録 A.2", "src/furniture.py", "tests/test_furniture.py"),
        ("空調（v7.5〜v7.7）", "v7.6 の DC-7（扉→開口・収納ラック（ランドリー））が無効になり、室モデルの rename を「収納（脱衣）→ランドリー」に置き換える", "8 章", "src/hvac_v76.py・spec.yaml", "tests/test_v76.py"),
        ("既存テスト", "本番化すると新たに落ちる: test_v61_layout.py::test_room_areas（ランドリー 7.02）、test_v76.py::test_t03（PARTS (1F,x,8600,100) の扉 1200〜2000）、::test_t04（収納（脱衣）の存在）、::test_t05（収納ラック 3.30m²）、::test_t06（ランドリー↔収納ラックの開口対）、test_v70.py（コンセントの位置規則で PW1-LDY-04/05）、DXF 基準（tests/baseline_dxf_normalized.json・baseline_outputs.json）、test_v77.py::t23（ランドリーの rect）ほか",
         "古い版のテストの書き換えが要る（U9）", "tests/", "上記"),
    ]
    return [dict(区分=a, 影響=b, 作業=c, 関係ファイル=d, 関係テスト=e) for a, b, c, d, e in R]


# ------------------------------------------------------------------ 費用（参考）
def costs(p) -> dict:
    dc = H76.params()["door_costs"]
    c78 = p["costs"]
    items_ = [
        ("LGS D-45 撤去（3.3m）", -dc["lgs_per_m"] * 3.3),
        ("木製片開き戸 W800 の撤去", -dc["wood_door"]),
        ("収納（帯）の棚 2.25m", dc["rack_per_m"] * 2.25),
        ("物干しパイプ 1 本追加（2→3）", c78["pipe_each"]),
        ("シンクの排水延長（ピット WN）", c78["sink_drain_ext"]),
        ("コンセント移設 ×4（PW1-LDY-04・-05・PD1-07・PD1-08）", c78["outlet_move"] * 4),
    ]
    total = sum(v for _, v in items_)
    dc7 = -dc["wood_door"] + dc["opening_frame"] + dc["rack_per_m"] * 3.1
    return dict(items=items_, total=total, dc7=dc7, diff=total - dc7)


# ------------------------------------------------------------------ 空調（7 章）
_C78: dict = {}


def ctx78(key, merge) -> dict:
    ck = (key, bool(merge), id(H76.base_ctx()))
    if ck in _C78:
        return _C78[ck]
    p = H76.params()
    if merge:
        p["rename"]["収納（脱衣）"] = "ランドリー"
        p["door_changes"] = [d for d in p["door_changes"] if d["id"] != "DC-7"]
    cs = p["cases"][key]
    base = H76.base_ctx()
    c = dict(base)
    c["_cache"] = {}
    c["p"] = p
    c["case_key"] = key
    c["base_h"] = base["h"]
    cfg = copy.deepcopy(base["cfg"])
    for z in cs.get("drop_zones", []):
        del cfg["zones"][z]
    for z, lst in cs.get("zones_override", {}).items():
        cfg["zones"][z] = [list(x) for x in lst]
    cfg["outage"]["priority"] = [z for z in cfg["outage"]["priority"] if z in cfg["zones"]]
    c["cfg"] = cfg
    if cs["layout"] == "v76":
        REN = p["rename"]
    else:
        REN = {"収納（脱衣）": "ランドリー"} if merge else {}
    if REN:
        rooms = []
        for r in base["h"].rooms:
            d = dict(vars(r))
            d["name"] = REN.get(r.name, r.name)
            rooms.append(types.SimpleNamespace(**d))
        c["h"] = H76._HouseProxy(base["h"], rooms)
    else:
        c["h"] = base["h"]
    rw = dict(base["room_w"])
    for new in set(REN.values()):
        olds = [o for o, n in REN.items() if n == new]
        rw[new] = sum(base["room_w"].get(o, 0.0) for o in olds) + (base["room_w"].get(new, 0.0) if new not in REN else 0.0)
    c["room_w"] = rw
    c["rooms"] = V.room_model(c)
    c["layout"] = cs["layout"]
    c["_open"] = bool(cs["open"])
    c["_base"] = cs["base"]
    if cs["open"]:
        adj0 = V.adjacency(c)
        pairs = H76.open_pairs(c, cs["layout"], True)
        assert all(i != j for i, j, *_ in pairs), "開口の自己対（i==j）"
        c["_cache"]["adj"] = list(adj0) + [(i, j, H, "open") for i, j, H, _, _ in pairs]
    H76.zone_rows(c, cs["base"])
    _C78[ck] = c
    return c


def _node(c, nid=LAUNDRY_ID):
    for n in c["rooms"]:
        if n["id"] == nid:
            return n
    raise KeyError(nid)


def hvac_row(key, merge, mode) -> dict:
    c = ctx78(key, merge)
    n = _node(c)
    ind = c["hl"]["indoor"]
    uw = V.unconditioned_temps(c, "B", "winter")
    us = V.unconditioned_temps(c, "B", "summer")
    Q = V.case_Q(c, "B")
    q_L = V._tr_flow(c, Q)[LAUNDRY_ID]
    names = {x["idx"]: x["name"] for x in c["rooms"]}
    hp = V._H_pair(c)
    nb = []
    for (i, j), v in sorted(hp.items()):
        if n["idx"] in (i, j):
            o = j if i == n["idx"] else i
            on = c["rooms"][o]
            nb.append((("2F " if on.get("floor") == "2F" else "") + on["name"], v))
    nb.sort(key=lambda t: -t[1])
    ms = [m for m in uw["measures"] if m["id"].split(" ", 1)[-1] in ("ランドリー", "収納（脱衣）", "収納ラック（ランドリー）")]
    zl = V.zone_loads(c, c["_base"])
    heatW = sum(r["heat_W"] for r in zl if r["is_zone"])
    coolW = sum(r["cool_W"] for r in zl if r["is_zone"])
    n_unc = sum(1 for x in c["rooms"] if not x["conditioned"])
    row = dict(mode=mode, case=key, merge=bool(merge), area=n["area"], vol=n["vol"], UA=n["UA"], H_inf=n["H_inf"], H_w=uw["H_tot"][LAUNDRY_ID],
               T_w=uw["temps"][LAUNDRY_ID], T_s=us["temps"][LAUNDRY_ID], q_L=q_L, neighbors=nb[:4],
               T_bath_w=uw["temps"].get("1F 浴室"), T_wash_w=uw["temps"].get("1F 洗面・脱衣"), T_store_w=uw["temps"].get("1F 収納（脱衣）", uw["temps"].get("1F 収納ラック（ランドリー）")),
               measures=[dict(id=m["id"], need_kw=m["need_kw"], measure=m["measure"], kwh=m["kwh_year"]) for m in ms],
               zone_heat_W=heatW, zone_cool_W=coolW, n_unc=n_unc, n_nodes=len(c["rooms"]), tot_area=sum(x["area"] for x in c["rooms"]), tot_vol=sum(x["vol"] for x in c["rooms"]),
               tot_UA=sum(x["UA"] for x in c["rooms"]))
    if mode == "v77":
        hv = HV7.params()
        t_lo, t_hi = HV7.t_lo_hi(hv, ind)
        row.update(t_lo=t_lo, t_hi=t_hi, ok_w=row["T_w"] >= t_lo - 1e-9, ok_s=row["T_s"] <= t_hi + 1e-9)
    return row


def hvac_rows(mode) -> list:
    return [hvac_row(k, m, mode) for k in CASES for m in (False, True)]


def moisture_rows(case_key=None) -> list:
    """v7.7 条件（env の中で呼ぶ）。乾燥機 L2a・L2b × 合併 × 季節。v7.7 の laundry_calc を直接呼ぶ。"""
    out = []
    hp = HV7.make_params({})
    case_key = case_key or "S2"
    for lk in DRYERS:
        for merge in (False, True):
            c = ctx78(case_key, merge)
            lc = HV7.laundry_calc(hp, lk, c, "B")
            for s in HV7.SEASONS:
                r = lc["rooms"][s]
                out.append(dict(dryer=lk, merge=merge, season=s, T_L=r["T_L"], T_run=r["T_run"], dT=r["T_run"] - r["T_L"], H_L=r["H_L"], q_L=r["q_L"], e_ex=r["e_ex"],
                                L_day=r["L_day"], ok=r["ok"], rh_noDH=r["rh_noDH"], kwh_dh=r["kwh_dh"], flag=r["flag"], case=case_key))
    return out


def v77_csv_ref() -> dict:
    """docs/hvac/v77_laundry.csv の値（合併前の再現確認用）。{(洗濯ケース, 季節): row}"""
    d = {}
    for r in csv.DictReader(open(ROOT / "docs" / "hvac" / "v77_laundry.csv", encoding="utf-8")):
        d[(r["洗濯ケース"], r["季節"])] = r
    return d


def hvac_verdict(D) -> list:
    r76 = {(r["case"], r["merge"]): r for r in D["hvac_v76"]}
    r77 = {(r["case"], r["merge"]): r for r in D["hvac_v77"]}
    rec = D["v77rec"]["rec"]
    a, b = r77[(rec, False)], r77[(rec, True)]
    s0 = r76[("S0", False)]
    meas0 = [m for m in s0["measures"] if "収納" in m["id"]]
    l1 = ("(1) 合併で非空調ノードが {0} 減り、v7.6 で必要だった「収納（脱衣）の補助（隣接ゾーンの余裕 {1}）」「収納ラックの結露確認（外壁 3.1m の陰）」が不要になる"
          "（収納（帯）は UB 壁に面し外壁に面しない。西の外壁 y8,550〜9,250 は家具を置かない）。").format(
        s0["n_unc"] - r76[("S0", True)]["n_unc"], ("%.3fkW" % meas0[0]["need_kw"]) if meas0 else "なし")
    ok_w, ok_s = b["ok_w"], b["ok_s"]
    mk = lambda r: "・".join(f"{m['measure']}（必要 {m['need_kw']:.3f}kW）" for m in r["measures"]) or "なし"
    l2 = (f"(2) v7.7 条件（推奨 {rec}）でランドリーは冬 {b['T_w']:.2f}℃（下限 {b['t_lo']:.0f}℃ {'○' if ok_w else '×'}）・夏 {b['T_s']:.2f}℃（上限 {b['t_hi']:.0f}℃ {'○' if ok_s else '×'}）"
          f"（合併前 冬 {a['T_w']:.2f}・夏 {a['T_s']:.2f}）。")
    if ok_w and ok_s:
        l2 += "室内機・補助暖房の追加なし。"
    else:
        l2 += f"冬の下限未満は v7.7 の対策関数の出す対策（合併後: {mk(b)}。合併前: {mk(a)}）で賄い、室内機の追加はない。"
    mo = {(x["dryer"], x["merge"], x["season"]): x for x in D["moisture"]}
    d0 = D["dryer"]
    l2 += (f"乾燥機運転中（{d0}）は夏 {mo[(d0, True, 'summer')]['T_run']:.2f}℃（合併前 {mo[(d0, False, 'summer')]['T_run']:.2f}℃）。"
           + ("夏の上限超（要確認。合併前の S2 は収納ラックとの開口 H392.7W/K で H_L が大きく出る式のため）。" if mo[(d0, True, 'summer')]['T_run'] > b["t_hi"] else ""))
    dh = b["zone_heat_W"] - a["zone_heat_W"]
    dc = b["zone_cool_W"] - a["zone_cool_W"]
    rh = dh / a["zone_heat_W"] * 100 if a["zone_heat_W"] else 0.0
    rc = dc / a["zone_cool_W"] * 100 if a["zone_cool_W"] else 0.0
    l3 = f"(3) ゾーン暖冷房 W の合計の変化（{rec}、v7.7 条件）: 暖房 {dh:+.1f}W（{rh:+.3f}%）・冷房 {dc:+.1f}W（{rc:+.3f}%）。v7.5〜v7.7 のゾーン定義・推奨は変えない（本番化するときに rename を合併に置き換え、DC-7 を外すだけ）。"
    return [l1, l2, l3]


# ------------------------------------------------------------------ 収集
def collect() -> dict:
    _C78.clear()
    p = params()
    h = House(ROOT)
    rec = v77_recommended()
    dryer = rec["laundry"]
    D = dict(p=p, geom=geometry(p), dryer=dryer, v77rec=rec)
    D["items"] = {(v, d): items(p, v, d) for v in VARIANTS for d in DRYERS}
    D["checks"] = {(v, d): checks(p, v, d) for v in VARIANTS for d in DRYERS}
    D["decision"] = decide_variant(p, dryer)
    D["flow"] = {v: flow(p, v, dryer) for v in VARIANTS}
    D["sun"] = sun_reach(p)
    D["struct"] = struct_check(h, p)
    D["impact"] = impact_rows()
    D["costs"] = costs(p)
    D["cap"] = dict(base=hang_capacity(p, None, dryer), k4=hang_capacity(p, 0.35, dryer))
    D["hvac_v76"] = hvac_rows("v76")
    with HV7.env():
        D["hvac_v77"] = hvac_rows("v77")
        D["moisture"] = moisture_rows(rec["rec"])
        D["moisture_s0"] = moisture_rows("S0")
    D["v77csv"] = {f"{k[0]}|{k[1]}": v for k, v in v77_csv_ref().items()}
    D["verdict"] = hvac_verdict(D)
    D["dock_opts"] = dock_options(p)
    return D


def dock_options(p) -> list:
    return [
        dict(id="D1", name="カウンター下の南端（採用）", rect=tuple(p["items"]["dock"]["rect"]), front=">=1,200（x1,750〜2,950）", water="シンクと共用（自動給排水型）", floor="床に出ない", pick="採用"),
        dict(id="D2", name="従来位置（南壁）", rect=tuple(p["items"]["dock"]["alt"]["D2"]), front="干し物の下（ロボットは通れる）", water="新たに引く（R-SK が移るため）", floor="物干しの真下・キッチン引戸の脇", pick="不採用"),
        dict(id="D3", name="収納とカウンターの隙間", rect=tuple(p["items"]["dock"]["alt"]["D3"]), front="600（カウンター前の立ち位置をふさぐ）", water="新たに引く", floor="床に出る", pick="不採用"),
    ]


# ------------------------------------------------------------------ CSV
def _r(x, nd=1):
    return round(float(x), nd)


def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def _fx(x, nd):
    return "" if x is None else f"{x:.{nd}f}"


def csv_tables(D) -> dict:
    T = {}
    g = D["geom"]
    T["v78_geometry"] = (["項目", "矩形 (x0,y0,x1,y1)", "値", "単位", "備考"], [
        ["下の帯", str(tuple(g["rect_low"])), f"{g['area_low']:.2f}", "m²", f"{g['inner_low'][0]:,}×{g['inner_low'][1]:,}"],
        ["上の部分", str(tuple(g["rect_up"])), f"{g['area_up']:.2f}", "m²", f"{g['inner_up'][0]:,}×{g['inner_up'][1]:,}（旧 収納（脱衣）3.30＋撤去壁の床 0.33）"],
        ["ランドリー（L 字）計", "", f"{g['area_total']:.2f}", "m²", f"{g['tatami']:.2f} 畳"],
        ["旧 2 室の和", "", f"{g['area_old_sum']:.2f}", "m²", f"ランドリー {g['area_old_laundry']:.2f}＋収納（脱衣）{g['area_old_storage']:.2f}"],
        ["撤去壁の床", "", f"{g['wall_floor']:.2f}", "m²", f"LGS D-45 u100〜3,400（長さ {g['removed_len']:,}・t{g['removed_t']}）"],
        ["西の外壁（室に面する長さ）", "", f"{g['west_wall']:,}", "mm", "y7,200〜9,650"],
        ["天井高", "", "2,800", "mm", ""],
        ["容積（幾何）", "", f"{g['vol_geo']:.2f}", "m³", ""],
        ["容積（空調の室モデル＝既存 2 矩形の和）", "", f"{g['vol_model']:.2f}", "m³", f"面積 {g['area_model']:.2f}m²（撤去壁の床 0.33m² は入れない）"],
    ])
    rows = []
    for (v, d), its in D["items"].items():
        for it in its:
            rows.append([v, d, it["id"], it["name"], str(tuple(it["rect"])), "" if it["h"] is None else it["h"], it["front"], it["note"]])
    for o in D["dock_opts"]:
        rows.append(["", "", f"R-DK {o['id']}", o["name"], str(o["rect"]), "", "", f"前方 {o['front']}／給排水 {o['water']}／{o['floor']}／{o['pick']}"])
    T["v78_items"] = (["案", "乾燥機", "ID", "名称", "矩形 (x0,y0,x1,y1)", "H mm", "前面", "備考"], rows)
    rows = []
    rec = D["decision"]["variant"]
    for (v, d), cs in D["checks"].items():
        for c in cs:
            mark = "推奨" if (v == rec and d == D["dryer"]) else ""
            rows.append([c["id"], v, d, f"{c['value']:,.1f}" if isinstance(c["value"], float) and not float(c["value"]).is_integer() else f"{c['value']:,.0f}", c["criterion"], c["status"], c["text"], mark])
    s = D["struct"]
    for sid, ok, txt in (("S1", s["s1"], f"RC の壁・RC_LINES に y8,600（±100）で x100〜3,400 にかかる壁なし（該当 {len(s['rc_hits']) + len(s['rc_lines'])}）"),
                         ("S2", s["s2"], "layout_v69.PARTS に ('1F','x',8600,100,5300,…,'D-45') が 1 つある（LGS D-45）"),
                         ("S3", s["s3"], f"壁量・偏心率が撤去前後で同一（最大相対差 {s['max_rel']:.2e}）"),
                         ("S4", s["s4"], s["s4_text"])):
        rows.append([sid, "", "", "○" if ok else "×", "", "ok" if ok else "ng", txt, ""])
    T["v78_checks"] = (["ID", "案", "乾燥機", "値", "基準", "判定", "説明", "推奨案"], rows)
    rows = []
    for v in VARIANTS:
        for r in D["flow"][v]:
            rows.append([r["segment"], v, "満載（干している間）" if r["loaded"] else "空（パイプのみ）", "" if r["dist"] is None else r["dist"], "×" if r["dist"] is None else ""])
    T["v78_flow"] = (["区間", "案", "状態", "距離 mm", "通れない"], rows)
    T["v78_sun"] = (["太陽高度 °", "光の帯 下端 FL+mm", "光の帯 上端 FL+mm", "干し物（FL+1,350〜2,350）と重なる高さ mm", "窓から物干し西端までの水平距離 mm"],
                    [[s_["alt"], _fx(s_["lo"], 0), _fx(s_["hi"], 0), _fx(s_["overlap"], 0), _fx(s_["d"], 0)] for s_ in D["sun"]])
    rows = []
    for mode, key in (("v76", "hvac_v76"), ("v77", "hvac_v77")):
        for r in D[key]:
            nb = "・".join(f"{n} {v:.1f}" for n, v in r["neighbors"])
            ms = "・".join(f"{m['id']} {m['need_kw']:.3f}kW {m['measure']} {m['kwh']:.0f}kWh/年" for m in r["measures"])
            rows.append([mode, r["case"], "あり" if r["merge"] else "なし", f"{r['area']:.2f}", f"{r['vol']:.2f}", f"{r['UA']:.2f}", f"{r['H_inf']:.2f}", f"{r['H_w']:.1f}", nb,
                         f"{r['T_w']:.2f}", f"{r['T_s']:.2f}", f"{r['q_L']:.1f}", _fx(r["T_bath_w"], 2), _fx(r["T_wash_w"], 2), ms,
                         f"{r['zone_heat_W']:.1f}", f"{r['zone_cool_W']:.1f}", r["n_unc"],
                         ("○" if r.get("ok_w") else "×") if mode == "v77" else "", ("○" if r.get("ok_s") else "×") if mode == "v77" else ""])
    T["v78_hvac"] = (["条件", "ケース", "合併", "ランドリー面積 m²", "容積 m³", "UA W/K", "H_inf W/K", "H_tot 冬 W/K", "隣室との H W/K", "冬 ℃", "夏 ℃", "還気 q_L m³/h", "浴室 冬 ℃", "洗面・脱衣 冬 ℃",
                      "冬の対策（ランドリー・収納）", "ゾーン暖房 W 計", "ゾーン冷房 W 計", "非空調ノード数", "冬 ≧下限", "夏 ≦上限"], rows)
    rows = []
    for r in D["moisture"] + D["moisture_s0"]:
        rows.append(["v77", r["case"], r["dryer"], "あり" if r["merge"] else "なし", SEASON_JP[r["season"]], f"{r['T_L']:.2f}", f"{r['T_run']:.2f}", f"{r['dT']:.2f}", f"{r['H_L']:.1f}", f"{r['q_L']:.1f}",
                     f"{r['e_ex']:.3f}", f"{r['L_day']:.2f}", "○" if r["ok"] else "×", f"{r['rh_noDH']:.1f}", f"{r['kwh_dh']:.1f}", r["flag"]])
    T["v78_moisture"] = (["条件", "ケース", "乾燥機", "合併", "季節", "T_L ℃", "T_run ℃", "T_run−T_L K", "H_L W/K", "q_L m³/h", "e_ex kg/h", "除湿機 L/洗濯日", "18L/日以下", "除湿機なしの RH %", "除湿機 kWh/年", "運転中の判定"], rows)
    T["v78_impact"] = (["区分", "影響", "本番化で要る作業", "関係ファイル", "関係テスト"], [[r["区分"], r["影響"], r["作業"], r["関係ファイル"], r["関係テスト"]] for r in D["impact"]])
    c = D["costs"]
    rows = [[n, f"{v:+.2f}", ""] for n, v in c["items"]]
    rows.append(["合計（v7.8）", f"{c['total']:+.2f}", "万円。finance 未反映・±30%・メーカー見積なし"])
    rows.append(["（参考）v7.6 DC-7（木製扉→開口・収納ラック 3.1m）", f"{c['dc7']:+.2f}", "v7.8 で置き換え"])
    rows.append(["差（v7.8 − DC-7）", f"{c['diff']:+.2f}", ""])
    T["v78_costs"] = (["項目", "万円", "備考"], rows)
    return T


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        with open(d / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(head)
            w.writerows(rows)


# ------------------------------------------------------------------ グラフ
def _plt():
    return V._plt()


def _draw_plan(ax, p, D, variant, dryer, title, current=False):
    from matplotlib.patches import Rectangle, Polygon
    ax.set_title(title, fontsize=12, loc="left")
    ax.set_xlim(-420, 6000)
    ax.set_ylim(6650, 10050)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    # 外壁 RC（グレー）・UB 壁
    ax.add_patch(Rectangle((0, 7100), 100, 2650, fc="#bbbbbb", ec="none"))
    ax.add_patch(Rectangle((5300, 7100), 100, 1550, fc="#bbbbbb", ec="none"))
    ax.add_patch(Rectangle((0, 7100), 5400, 100, fc="#bbbbbb", ec="none"))
    ax.add_patch(Rectangle((100, 9650), 3350, 100, fc="#888888", ec="none"))
    if current:
        ax.add_patch(Rectangle((100, 7200), 5200, 1350, fc="#f4f8ff", ec="#444444", lw=0.8))
        ax.add_patch(Rectangle((100, 8650), 3300, 1000, fc="#fff8ee", ec="#444444", lw=0.8))
        ax.plot([100, 3400], [8600, 8600], color="#cc0000", ls="--", lw=1.6)
        ax.text(1750, 8600, "\u00d7", color="#cc0000", ha="center", va="center", fontsize=16)
        ax.text(2900, 7950, "ランドリー 7.02m\u00b2", ha="center", va="center", fontsize=10)
        ax.text(1750, 9150, "収納（脱衣） 3.30m\u00b2", ha="center", va="center", fontsize=10)
        ax.text(1750, 8470, "撤去する壁（LGS D-45 u100\u20133,400）", ha="center", va="top", fontsize=8, color="#cc0000")
    else:
        ax.add_patch(Polygon([(100, 7200), (5300, 7200), (5300, 8550), (3400, 8550), (3400, 9650), (100, 9650)], closed=True, fc="#f4f8ff", ec="#444444", lw=0.8))
        ax.plot([100, 3400], [8600, 8600], color="#cc0000", ls="--", lw=1.0, alpha=0.6)
        ax.text(2000, 8850, "ランドリー 10.65m\u00b2（L 字）", ha="center", va="center", fontsize=9)
    ax.plot([3400, 5300], [8600, 8600], color="#555555", lw=1.2)
    ax.plot([3450, 3450], [8650, 9650], color="#555555", lw=1.2)
    # 既存 3 開口（赤線）
    ax.plot([4200, 5000], [8600, 8600], color="#dd0000", lw=3.5)
    ax.plot([5350, 5350], [7300, 8200], color="#dd0000", lw=3.5)
    ax.plot([4300, 5200], [7150, 7150], color="#dd0000", lw=3.5)
    ax.text(4600, 8680, "R1", color="#dd0000", ha="center", fontsize=9)
    ax.text(5440, 7750, "R2", color="#dd0000", ha="left", fontsize=9, va="center")
    ax.text(4750, 7085, "R3", color="#dd0000", ha="center", fontsize=9, va="top")
    # 窓 AW-14（西、二重線）
    ax.plot([60, 60], [7425, 8325], color="#2255aa", lw=1.4)
    ax.plot([85, 85], [7425, 8325], color="#2255aa", lw=1.4)
    ax.text(-30, 7875, "AW-14", rotation=90, fontsize=7, color="#2255aa", va="center", ha="right")

    def dim(x0, y0, x1, y1, txt, tx, ty, c="#444444", fs=8, rot=0):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="<->", color=c, lw=0.8))
        ax.text(tx, ty, txt, fontsize=fs, ha="center", va="center", color=c, rotation=rot, bbox=dict(fc="white", ec="none", pad=0.6, alpha=0.9))
    dim(100, 6740, 5300, 6740, "5,200", 2700, 6740)
    dim(5700, 7200, 5700, 8550, "1,350", 5700, 7875, rot=90)
    dim(-250, 7200, -250, 9650, "2,450（西壁）", -250, 8425, rot=90)
    if current:
        for r, nm in (((100, 7200, 820, 8550), "洗濯乾燥機×2"), ((2300, 7200, 3500, 7650), "作業\nカウンター"), ((3500, 7200, 3950, 7650), "ドック")):
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#dddddd", ec="#555555", lw=0.8))
            ax.text((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, nm, ha="center", va="center", fontsize=7, rotation=90 if r[0] == 100 else 0)
        for y in (7600, 8200):
            ax.plot([1000, 4200], [y, y], color="#2a9d4a", lw=2.2)
        ax.text(2600, 8330, "物干しパイプ×2（L3,200）", fontsize=8, ha="center", color="#2a9d4a")
        dim(100, 9650, 3400, 9650, "", 0, 0)
        dim(3650, 8650, 3650, 9650, "1,000", 3650, 9150, rot=90)
        dim(100, 9880, 3400, 9880, "3,300", 1750, 9880)
        return
    labels = {"L-WM": "洗濯機", "L-TD": "乾燥機", "L-ST": "収納（棚 5 段）", "L-SK": "作業カウンター"}
    for it in D["items"][(variant, dryer)]:
        r = it["rect"]
        if it["id"] in labels:
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#e2e2e2", ec="#333333", lw=1.0))
            vert = it["id"] in ("L-WM", "L-TD", "L-SK")
            cy = 9300 if it["id"] == "L-SK" else (r[1] + r[3]) / 2
            ax.text((r[0] + r[2]) / 2, cy, labels[it["id"]], ha="center", va="center", fontsize=8, rotation=90 if vert else 0)
        elif it["id"] == "L-DK":
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#ffe9b0", ec="#aa7700", lw=0.8))
            ax.text((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, "ドック", ha="center", va="center", fontsize=7, rotation=90)
    other = "L2b" if dryer == "L2a" else "L2a"
    ro = _dryer_rect(p, other)
    ax.add_patch(Rectangle((ro[0], ro[1]), ro[2] - ro[0], ro[3] - ro[1], fc="none", ec="#333333", ls=":", lw=1.2))
    ax.text(800, 8330, f"乾燥機 実線: {dryer}（採用）\n点線: {other}（不採用）", fontsize=7, va="center", ha="left")
    for r in garment_rects(p, variant):
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#7ad08a", ec="none", alpha=0.35))
    for y in p["items"]["pipes"][variant]:
        ax.plot(p["items"]["pipes"]["x"], [y, y], color="#1f8a3a", lw=2.2)
    gap = p["items"]["pipes"][variant][1] - p["items"]["pipes"][variant][0]
    ax.text(4160, 7480, f"物干しパイプ ×3\n（間隔 {gap}）", ha="left", va="center", fontsize=8, color="#1f8a3a")
    rows = {r["id"]: r for r in D["checks"][(variant, dryer)]}
    dim(750, 6900, 1750, 6900, f"機器前 {rows['C2']['value']:,.0f}", 1250, 6900, fs=8)
    dim(4150, 6900, 5300, 6900, f"扉帯 {rows['C7']['value']:,.0f}", 4725, 6900, fs=8)
    dim(425, 9250, 425, 9250 - rows["C4"]["value"], f"収納前 {rows['C4']['value']:,.0f}", 425, 9250 - rows["C4"]["value"] / 2, fs=8)
    dim(3650, 8550, 3650, 9650, "1,100", 3650, 9100, rot=90)
    dim(100, 9880, 3400, 9880, "3,300", 1750, 9880)
    v8 = rows["C8"]["value"]
    y_top, y_lo = 8550, (8550 - v8 if variant == "B" else 8425)
    dim(4600, y_lo, 4600, y_top, "", 0, 0, c="#cc0000")
    ax.text(4680, (y_lo + y_top) / 2 - (60 if variant == "A" else 0), f"通り抜け {v8:,.0f}", fontsize=8, color="#cc0000", ha="left", va="center")


def graph_plan(D, path: Path):
    plt, G = _plt()
    p = D["p"]
    fig, axs = plt.subplots(3, 1, figsize=(11, 17), facecolor="white")
    dryer = D["dryer"]
    cA = {r["id"]: r for r in D["checks"][("A", dryer)]}
    cB = {r["id"]: r for r in D["checks"][("B", dryer)]}
    _draw_plan(axs[0], p, D, "A", dryer, "現況（v6.9）：ランドリー 7.02m\u00b2＋収納（脱衣）3.30m\u00b2", current=True)
    _draw_plan(axs[1], p, D, "A", dryer, f"案 A（スケッチ通り・間隔 400）：干している間の通り抜け {cA['C8']['value']:,.0f}mm（奥へ通れない）")
    _draw_plan(axs[2], p, D, "B", dryer, f"案 B（推奨・間隔 300）：干している間の通り抜け {cB['C8']['value']:,.0f}mm（横向きで通れる）")
    fig.suptitle("v7.8 ランドリーと収納（脱衣）の統合（L 字）10.65m\u00b2。赤破線＝撤去する LGS D-45。試算版（本番は不変）", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(path, dpi=100, facecolor="white")
    plt.close(fig)


def graph_hvac(D, path: Path):
    plt, G = _plt()
    fig, axs = plt.subplots(1, 2, figsize=(14, 5.6), facecolor="white", gridspec_kw=dict(width_ratios=[1.4, 1]))
    ax = axs[0]
    rows = D["hvac_v77"]
    labels = [f"{r['case']}\n{'合併後' if r['merge'] else '合併前'}" for r in rows]
    xs = list(range(len(rows)))
    ax.scatter(xs, [r["T_w"] for r in rows], c=["#d6336c" if r["merge"] else "#e8a0b8" for r in rows], s=45, zorder=3, label="冬")
    ax.scatter(xs, [r["T_s"] for r in rows], c=["#1c7ed6" if r["merge"] else "#9cc3ee" for r in rows], marker="s", s=45, zorder=3, label="夏")
    for x, r in zip(xs, rows):
        ax.text(x, r["T_w"] + 0.25, f"{r['T_w']:.1f}", ha="center", fontsize=6.5)
        ax.text(x, r["T_s"] + 0.25, f"{r['T_s']:.1f}", ha="center", fontsize=6.5)
    t_lo, t_hi = rows[0]["t_lo"], rows[0]["t_hi"]
    ax.axhline(t_lo, color="#d6336c", ls="--", lw=0.9)
    ax.axhline(t_hi, color="#1c7ed6", ls="--", lw=0.9)
    ax.text(len(rows) - 0.5, t_lo - 0.4, f"下限 {t_lo:.0f}℃", ha="right", fontsize=8, color="#d6336c")
    ax.text(len(rows) - 0.5, t_hi + 0.2, f"上限 {t_hi:.0f}℃", ha="right", fontsize=8, color="#1c7ed6")
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=7)
    ax.set_ylabel("ランドリーの室温 ℃（v7.7 条件）")
    ax.set_title("ランドリーの冬・夏の室温（合併前後）", fontsize=11)
    ax.legend(fontsize=8, loc="center left")
    ax.grid(axis="y", alpha=0.3)
    ax = axs[1]
    wd = 0.2
    keys = [(lk, m) for lk in DRYERS for m in (False, True)]
    for i, s in enumerate(HV7.SEASONS):
        for k, (lk, m) in enumerate(keys):
            r = [x for x in D["moisture"] if x["dryer"] == lk and x["merge"] == m and x["season"] == s][0]
            c = ("#2a9d8f" if lk == "L2a" else "#e76f51")
            ax.bar(i + (k - 1.5) * wd, r["L_day"], wd * 0.9, color=c, alpha=1.0 if m else 0.45)
            ax.text(i + (k - 1.5) * wd, r["L_day"] + 0.08, f"{r['L_day']:.2f}", ha="center", fontsize=6.5)
    ax.set_xticks(range(3))
    ax.set_xticklabels([SEASON_JP[s] for s in HV7.SEASONS])
    ax.set_ylabel("除湿機 L/洗濯日")
    ax.set_title("除湿機の水量（L2a 緑・L2b 橙。濃い＝合併後）", fontsize=11)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_plan(D, docs / "laundry_v78_plan.png")
    graph_hvac(D, docs / "laundry_v78_hvac.png")


# ------------------------------------------------------------------ md
def _tbl(head, rows) -> str:
    L = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    for r in rows:
        L.append("| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in r) + " |")
    return "\n".join(L)


def build_md(D) -> str:
    p, g, rec, dry = D["p"], D["geom"], D["decision"]["variant"], D["dryer"]
    ck = p["checks"]
    cA = {r["id"]: r for r in D["checks"][("A", dry)]}
    cB = {r["id"]: r for r in D["checks"][("B", dry)]}
    cB2 = {r["id"]: r for r in D["checks"][("B", "L2b" if dry == "L2a" else "L2a")]}
    cap = D["cap"]
    s = D["struct"]
    cs = D["costs"]
    vr = D["v77rec"]
    r77 = {(r["case"], r["merge"]): r for r in D["hvac_v77"]}
    r76 = {(r["case"], r["merge"]): r for r in D["hvac_v76"]}
    L = []
    a = L.append
    if not s["ok"]:
        a("**撤去不可（要確認）**: 6 章の構造確認で S1〜S3 のどれかが満たされていない。配置案は v7.6 の開口（DC-7）に戻した表も参照。\n")
    a("# v7.8 ランドリーと収納（脱衣）の統合（L 字）と配置（施主スケッチ）の試算\n")
    a("`python3 src/laundry_v78.py --write` が生成（手書きなし）。本番の間取り（v6.9）・家具・図面は変えない**試算版**。finance 未反映。\n")
    a("## 1 依頼と結論\n")
    a("施主の依頼: ランドリー隣接の収納用空間（収納（脱衣））はランドリーに統合されたので、L 字のランドリー（上辺左に「収納」、その右に縦長の「さぎょうカウンター」、左下に西壁沿いで上「乾燥機」・下「洗濯機」、中央に「物干しパイプ x3」、東側に赤線 3 か所）で考える。"
      "直前の指示（v7.7 で取り込み済み）: 洗濯機 1 台＋乾燥機 1 台。ガス式は不可（オール電化）、電気式でヒートポンプ式（L2a）／電気ヒーター式（L2b）。\n")
    a(f"- **試算版**（本番の間取り・家具・図面・3D は変えない）。理由は 9 章。本番化の手順は付録 A。finance 未反映。")
    a(f"- 統合後のランドリーは L 字 **{g['area_total']:.2f}m²**（下の帯 {g['area_low']:.2f}＋上の部分 {g['area_up']:.2f}。うち {g['wall_floor']:.2f}m² は撤去する LGS の床）。")
    a(f"- **推奨は案 {rec}**（物干しパイプ 3 本の間隔 {'300' if rec == 'B' else '400'}、通り抜け幅 {cB['C8']['value']:,.0f}mm＝横向きで通れる）。"
      f"スケッチ通りの案 A（間隔 400）は通り抜け幅 {cA['C8']['value']:,.0f}mm で、干している間は奥（西の機器・収納・カウンター）へ通れない。案 A の長所: パイプ間隔が広く乾きやすい。採否は施主（U1）。")
    a(f"- 撤去する壁は LGS D-45（間仕切り。RC 線ではない）。壁量・偏心率は撤去前後で同一（最大相対差 {s['max_rel']:.1e}）。構造設計者の確認は U6。")
    a(f"- 空調: {D['verdict'][1]}")
    a("- 図面・3D・CG・IFC は再生成していない。`dist/render/render_log.json` に `stale_note_v78` を足した（`stale_since` は \"v7.0\" のまま）。")
    a("- 費用の増減は参考値（±30%・メーカー見積なし）。\n")
    a("## 2 スケッチの解釈\n")
    a("北が上・ほぼ縮尺どおり（横 7.38mm/px・縦 7.30mm/px）。目視 ±10px を壁・既存開口に合わせて丸めた。\n")
    a(_tbl(["スケッチの要素", "採用値"], [
        ["上の部分（旧 収納（脱衣））", "x100〜3,400、y8,550〜9,650"],
        ["収納（帯）", "(100, 9250, 2350, 9650) W2,250×D400（扉なし棚 5 段）"],
        ["さぎょうカウンター（縦）", "(2950, 8550, 3400, 9650) W1,100×D450（x3,400 の壁に付ける）"],
        ["収納とカウンターの隙間", "600（2350〜2950）"],
        ["乾燥機（上）・洗濯機（下）", "洗濯機 y7,250〜7,850、乾燥機 y7,875〜"],
        ["物干しパイプ ×3", "案 A: x1,750〜4,150、y7,475・7,875・8,275（間隔 400）／案 B: y7,350・7,650・7,950（間隔 300）"],
        ["赤線 R1", "既存の y8,600 の木製引戸 u4,200〜5,000（洗面・脱衣へ）"],
        ["赤線 R2", "既存の X2 の木製引戸 u7,300〜8,200（廊下（北）へ）"],
        ["赤線 R3", "既存の Y3 の木製引戸 u4,300〜5,200（キッチンへ）"]]))
    a("\n赤線 3 か所は既存の 3 開口をそのまま残す印と読んだ【仮定 A1】（新設と読む解釈もあるので U2）。収納（脱衣）の木製片開き戸 W800 は壁ごと消える。窓 AW-14 はスケッチに無いが残す（FIX 高窓）。\n")
    a("## 3 統合後の室\n")
    a(_tbl(["項目", "値"], [[r[0], f"{r[2]} {r[3]}（{r[1]}）{'' if not r[4] else ' ' + r[4]}"] for r in csv_tables(D)["v78_geometry"][1]]))
    a("\n![plan](laundry_v78_plan.png)\n")
    a("## 4 配置\n")
    its = D["items"][("B", dry)]
    a(_tbl(["ID", "名称", "矩形", "H", "前面", "備考"], [[i["id"], i["name"], str(tuple(i["rect"])), "" if i["h"] is None else i["h"], i["front"], i["note"]] for i in its if not i["id"].startswith("L-HP")]))
    a(f"\n物干しパイプ: 案 A y{p['items']['pipes']['A']}／案 B y{p['items']['pipes']['B']}、x{p['items']['pipes']['x'][0]:,}〜{p['items']['pipes']['x'][1]:,}（L2,400）、FL+2,350。")
    a(f"乾燥機は {dry}（v7.7 の採用）の外形で描く。L2b は W650×D600 で排気・給気の貫通が 2 か所（C11）。\n")
    a("### R-DK（掃除ロボットのドック）の置き場所の比較\n")
    a(_tbl(["案", "位置", "矩形", "前方", "給排水", "床", "採否"], [[o["id"], o["name"], str(o["rect"]), o["front"], o["water"], o["floor"], o["pick"]] for o in D["dock_opts"]]))
    a("\n規則: 前方の空き ≧ 600 を満たし、給排水の新設が少ない順 → D1。\n")
    a("## 5 寸法と動線\n")
    rows = []
    for cid in [f"C{i}" for i in range(1, 13)]:
        ra, rb, rb2 = cA[cid], cB[cid], cB2[cid]
        fv = lambda v: f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"
        rows.append([cid, rb["criterion"], f"{fv(ra['value'])} {ra['status']}", f"{fv(rb['value'])} {rb['status']}", f"{fv(rb2['value'])} {rb2['status']}", rb["text"]])
    a(_tbl(["ID", "基準", f"案 A（{dry}）", f"案 B（{dry}）", f"案 B（{'L2b' if dry == 'L2a' else 'L2a'}）", "説明"], rows))
    a(f"\n**C8 通り抜け幅**: 室の多角形（下の帯∪上の部分）から機器・収納・カウンター・干し物の帯を引いた自由領域を erosion し、東の扉帯 (4700,7875) と機器前 (1250,7875) がつながる最大幅（5mm 刻み）。案 A {cA['C8']['value']:,.0f}（干し物の帯の南北の隙間 125）→ ng＝干している間は奥へ通れない。案 B {cB['C8']['value']:,.0f}（帯の北 8,100〜8,550）→ 要確認（横向きなら通れる）。")
    a(f"\n**C9 容量**: 3×{cap['base']['L']:.1f}m×{ck['kg_per_m']}kg/m＝{cap['base']['capacity']:.1f}kg ＜ 室内干し {cap['base']['kg_hang']:.0f}kg/洗濯日 → 要確認（U3）。乾燥機の割合を 0.35（2 回/洗濯日、v7.7 の K4）にすると室内干しは {cap['k4']['kg_hang']:.0f}kg/洗濯日 → {('ok' if cap['k4']['kg_hang'] <= cap['k4']['capacity'] else '要確認')}。\n")
    a("### 流れ（洗う→乾燥→干す→しまう）\n")
    fl = []
    segs = [x[0] for x in FLOW_SEGS]
    for sg in segs:
        row = [sg]
        for v in VARIANTS:
            for ld in (False, True):
                r = [x for x in D["flow"][v] if x["segment"] == sg and x["loaded"] == ld][0]
                row.append("×" if r["dist"] is None else f"{r['dist']:,}")
        fl.append(row)
    a(_tbl(["区間（mm）", "A 空", "A 満載", "B 空", "B 満載"], fl))
    a("\n- 洗う→乾燥: 隣り合わせ（650）。従来の洗濯乾燥機 2 台と同じ西壁。")
    a("- 乾燥→干す: 乾燥機前から物干しへ 1.0m 程度。保水性の高いもの（バスタオル・デニム）は乾燥機、残り（v7.7 の室内干し）を干す。")
    a("- 干す→たたむ→しまう: カウンター（上の部分）で畳み、背後の収納（帯）か R1 から洗面・脱衣（タオル）へ。上の部分は干し物の外なので、干している間も畳む場所が使える。")
    a("- 案 A は干している 8h（v7.7 の仮定 12〜20 時）に乾燥機へ行くには干し物をかき分けることになる（C8）。案 B は横向きで通れる。\n")
    a("## 6 物干し場・日照・通風\n")
    a(f"干し物の帯の面積: 案 A 2.4×1.1＝2.64m²、案 B 2.4×0.9＝2.16m²。パイプの長さ合計 7.2m（従来 6.4m）。AW-14 は西向き FIX 高窓（W900×H800＝0.72m²、FL+1,500〜2,300）で、開けられないので通風（自然換気）は無い。乾燥は v7.7 の還気（デシカの還気室）＋除湿機＋サーキュレーター【仮定 A9】。\n")
    a(_tbl(["太陽高度", "光の帯（FL+）", "干し物（FL+1,350〜2,350）と重なる高さ"], [[f"{x['alt']}°", f"{x['lo']:,.0f}〜{x['hi']:,.0f}", f"{x['overlap']:,.0f}"] for x in D["sun"]]))
    a("\n冬の午後の低い西日（高度 20°前後以下）だけが物干しの西端に届く。窓が 0.72m² と小さく、乾燥への寄与は小さい。方位角は扱わない（参考）。\n")
    a("## 7 構造の確認（撤去する壁が構造壁でないこと）\n")
    a(f"- S1（RC に y8,600 で x100〜3,400 にかかる壁なし）: {'○' if s['s1'] else '×'}")
    a(f"- S2（PARTS に LGS D-45）: {'○' if s['s2'] else '×'}")
    a(f"- S3（壁量・偏心率が撤去前後で同一、最大相対差 {s['max_rel']:.1e}）: {'○' if s['s3'] else '×'}（House から該当 LGS を外した代理 `_WallProxy` で再計算）")
    a(f"- S4: {s['s4_text']}\n")
    a(_tbl(["区分", "対象", "撤去前", "撤去後"], [[r["kind"], r["key"], f"{r['before']:.6g}", f"{r['after']:.6g}"] for r in s["rows"]]))
    a("\n## 8 空調への影響\n")
    a("B 系（個別＋ルール運転）でランドリーは非空調の水回りのまま（ゾーンに入れない・室内機を足さない）。還気室 `[1F, ランドリー]` はそのまま。v7.6 の rename `収納（脱衣）: 収納ラック（ランドリー）` と DC-7 は使わず、`収納（脱衣）: ランドリー` に合併して DC-7 を開口リストから外す。hvac_v75・v76・v77 は書き換えない。\n")
    a("結論:\n")
    for t in D["verdict"]:
        a(f"- {t}")
    a("")
    for mode, key, ttl in (("v77", "hvac_v77", "v7.7 条件（`HV7.env()` の中）"), ("v76", "hvac_v76", "v7.6 条件（env の外。再現確認用）")):
        a(f"### {ttl}\n")
        rows = []
        for r in D[key]:
            nb = "・".join(f"{n} {v:.1f}" for n, v in r["neighbors"][:3])
            row = [r["case"], "あり" if r["merge"] else "なし", f"{r['area']:.2f}", f"{r['vol']:.1f}", f"{r['UA']:.1f}", f"{r['H_w']:.1f}", f"{r['T_w']:.2f}", f"{r['T_s']:.2f}", f"{r['q_L']:.1f}", nb, f"{r['zone_heat_W']:.0f}/{r['zone_cool_W']:.0f}", r["n_unc"]]
            if mode == "v77":
                row += [("○" if r["ok_w"] else "×") + ("○" if r["ok_s"] else "×")]
            rows.append(row)
        head = ["ケース", "合併", "面積 m²", "容積 m³", "UA", "H_tot 冬", "冬 ℃", "夏 ℃", "q_L m³/h", "隣室 H", "ゾーン暖/冷 W", "非空調ノード"]
        a(_tbl(head + (["冬≧下限・夏≦上限"] if mode == "v77" else []), rows))
        a("")
    a(f"v7.7 の推奨ケースは {vr['rec']}（`docs/hvac/v77_cases.csv` の「推奨（本判定）」が 1 の行）、洗濯ケースは {vr['laundry']}（採用）。\n")
    a("### ランドリーの熱・湿気（乾燥機 L2a・L2b、v7.7 の `laundry_calc` を合併後の文脈で呼ぶ）\n")
    rows = [[x["case"], x["dryer"], "あり" if x["merge"] else "なし", SEASON_JP[x["season"]], f"{x['T_L']:.2f}", f"{x['T_run']:.2f}", f"{x['dT']:.2f}", f"{x['H_L']:.1f}", f"{x['q_L']:.1f}", f"{x['L_day']:.2f}", "○" if x["ok"] else "×", f"{x['rh_noDH']:.1f}", f"{x['kwh_dh']:.1f}", x["flag"]] for x in D["moisture"] + D["moisture_s0"]]
    a(_tbl(["ケース", "乾燥機", "合併", "季節", "T_L", "T_run", "T_run−T_L", "H_L", "q_L", "除湿機 L/洗濯日", "≦18L", "RH なし %", "kWh/年", "判定"], rows))
    a("")
    for lab, key in (("推奨ケース " + vr["rec"], "moisture"), ("S0（扉あり・開口なしの参考）", "moisture_s0")):
        mo = {(x["dryer"], x["merge"], x["season"]): x for x in D[key]}
        dT_dn = all(mo[(lk, True, se)]["dT"] < mo[(lk, False, se)]["dT"] for lk in ("L2a",) for se in HV7.SEASONS)
        dl_ok = all(mo[(lk, True, se)]["L_day"] <= mo[(lk, False, se)]["L_day"] + 1e-9 for lk in DRYERS for se in HV7.SEASONS)
        a(f"- {lab}: 合併で T_run−T_L（L2a）は{'小さくなる' if dT_dn else '**小さくならない（要確認）**'}、除湿機 L/洗濯日は{'同じか少ない' if dl_ok else '**増える（要確認）**'}。")
    mo = {(x["dryer"], x["merge"], x["season"]): x for x in D["moisture"]}
    d0 = dry
    a(f"\n推奨ケース {vr['rec']} の合併前は DC-7 の開口で収納ラックと結合しており、v7.7 の式（隣室を固定温度とみなす）では H_L が {mo[(d0, False, 'winter')]['H_L']:.0f}W/K と大きく出て T_run−T_L が小さく出る（{d0} の夏 {mo[(d0, False, 'summer')]['dT']:.2f}K）。"
      f"合併後は H_L が {mo[(d0, True, 'winter')]['H_L']:.0f}W/K なので乾燥機運転中の室温上昇は大きく出る（同 {mo[(d0, True, 'summer')]['dT']:.2f}K）。式の簡略化の差で、実際は収納ラックの空気も温まる。要確認（U8・U10）。仕様の期待（合併で小さくなる）は S0 では成り立つ。\n")
    a("![hvac](laundry_v78_hvac.png)\n")
    a("## 9 本番化の判断\n")
    a("**判断: 試算版（v7.8）とする。** 理由:\n")
    a("1. 本番化すると既存テスト（v6.1・v7.0・v7.6・v7.7 の各版の確認）が新たに落ち、「failed/errors の集合が着手前と同一」を守れない。古い版のテストを書き換えるのは施主の確認事項。")
    a("2. `spec.yaml` の既存行（`targets_m2.ランドリー`・`receptacles`・`long_life.branches/cleanouts`・`building.layout`）の変更が要り、「追記のみ」の方針に反する。")
    a("3. 乾燥機の方式（L2a/L2b）で 200V 回路・外壁貫通の有無が変わる。物干しの案 A/B（C8）・収納の容量（U4）・シンクの排水（U5）など施主の確認が残っている。")
    a("4. 図面・3D はどちらにしても再生成できない（stale のまま）。\n")
    a(_tbl(["区分", "影響", "本番化で要る作業", "関係ファイル", "関係テスト"], [[r["区分"], r["影響"], r["作業"], r["関係ファイル"], r["関係テスト"]] for r in D["impact"]]))
    a("\n### 付録 A 本番化するとき（v7.9 以降、U9 の了承後）の作業一覧\n")
    a("- A.1 間取り: 新規 `src/layout_v78.py`（`from layout_v69 import *`）で ROOMS から `収納（脱衣）` を外し `ランドリー` を 2 矩形に、PARTS の `('1F','x',8600,100,…)` を `('1F','x',8600,3400,5300,100,[(4200,5000,'sliding',1)],'D-45','ランドリー | 洗面・脱衣')` に置換。`house.py` の layout 表に `\"v7.8\"`、`spec.yaml building.layout: v7.8`。")
    a("- A.2 家具: R-WD×2 → R-WM・R-TD、R-SK → (2950,8550,3400,9650) front −x、R-DK → (2950,8550,3400,9000)、R-HP ×3、R-ST 収納（帯）新設。")
    a("- A.3 設備・電気・照明: PW1-LDY-04 → (3400,9150,E,z1100)、-05 → (100,8900,W,z1100)、PD1-07 → (100,8200,W,z1300)（L2b は 200V 30A）、PD1-08 → (3400,8775,E,z250)。照明は下の帯にパイプの間 2 本（案 A: y7,675・y8,075、案 B: y7,500・y7,800）＋上の部分 1 本（y8,950）。排水 `long_life.branches` に [[3175,9300],[3175,7900]]、`cleanouts` に CO-8。")
    a("- A.4 LEGAL・面積: `targets_m2.ランドリー` 7.02 → 10.65、`house_legal` の水回り・室面積・家事動線・音源の行を L 字に対応。")
    a("- A.5 テスト・図面: 4.1 の最下行のテスト・DXF 基準の更新、A-03 の再生成、render_log の stale_note。\n")
    a("## 10 費用の増減（参考）\n")
    a(_tbl(["項目", "万円"], [[n, f"{v:+.2f}"] for n, v in cs["items"]] + [["**合計**", f"**{cs['total']:+.2f}**"], ["（参考）v7.6 DC-7", f"{cs['dc7']:+.2f}"], ["差", f"{cs['diff']:+.2f}"]]))
    a("\nfinance 未反映・±30%・メーカー見積なし。\n")
    a("## 11 【仮定】\n")
    a(_tbl(["ID", "内容"], [
        ["A1", "スケッチの赤線 3 か所は既存の 3 開口を残す印（新設ではない）"],
        ["A2", "収納（脱衣）との間の LGS D-45（u100〜3,400）は撤去。洗面・脱衣との壁（u3,400〜5,300）と UB の壁は残す"],
        ["A3", "スケッチはほぼ縮尺どおり（7.38／7.30mm/px）。±10px を壁・既存開口に合わせて丸めた"],
        ["A4", "収納（帯）は奥行 400・幅 2,250・扉なし棚 5 段（H2,000）"],
        ["A5", "作業カウンターは W1,100×D450×H900、スロップシンク付きを x3,400 の壁に付ける"],
        ["A6", "洗濯機は南（スケッチの下）、乾燥機は北（上）。v7.7 の 7.8 は逆順だったがスケッチを優先"],
        ["A7", "物干しパイプ ×3 は東西方向・L2,400・FL+2,350。干し物は中心±150・丈 1,000。容量 2.0kg/m（乾燥重量）"],
        ["A8", "通れる幅: 正面 600・横向き 450"],
        ["A9", "AW-14 は FIX のまま（通風なし）。乾燥は還気・除湿機・サーキュレーター"],
        ["A10", "ドックはカウンター下の南端（前方 ≧600 で給排水をシンクと共用）"],
        ["A11", "室モデルの合併は既存 2 矩形の和（撤去壁の床 0.33m² は入れない）"],
        ["A12", "費用の単価（パイプ 2・排水延長 5・コンセント移設 1.5 万円/か所）。±30%・メーカー見積なし"]]))
    a("\n## 12 要確認\n")
    a(_tbl(["ID", "内容", "影響", "確認先"], [
        ["U1", "物干しの案 A（スケッチ通り、間隔 400・干している間は奥へ通れない）か案 B（間隔 300・横向きで通れる）", "配置・C8", "施主"],
        ["U2", "赤線 3 か所は既存の開口のままでよいか（新設・拡幅の意図はないか）", "開口", "施主"],
        ["U3", "室内干し 15kg/洗濯日に対しパイプ 3 本（14.4kg）で足りるか。乾燥機を 2 回/洗濯日にするか", "C9・電力", "施主"],
        ["U4", "収納の容量が減る（v7.6 の収納ラック棚 9.3m² → 帯 4.5m²）。しまう物の量", "収納", "施主"],
        ["U5", "洗濯機パンのトラップ位置と CO-7（y7,900）・シンクの排水延長（ピット WN）と CO-8 の新設", "排水", "設備設計"],
        ["U6", "撤去する LGS が 2F 床・UB の支持に関係しないこと（構造設計者の確認）", "構造", "構造"],
        ["U7", "ロボット掃除機のドックの設置条件（前方・側方の空き、カウンター下の高さ）", "R-DK", "メーカー"],
        ["U8", "デシカの還気グリル（RA）の位置（物干しの上が望ましい）と除湿機の置き場", "乾燥", "設備設計"],
        ["U9", "本番化（付録 A）を行うか。行う場合は古い版のテスト（v6.1・v7.0・v7.6・v7.7）の書き換えを認めるか", "本番", "施主"],
        ["U10", "乾燥機の方式（v7.7 の採否）。L2b なら 200V 30A・西壁 RC 貫通 2 か所", "電気・構造", "施主"]]))
    a("\n## 13 仕様からの差異\n")
    a(f"- 空調の室モデルに撤去壁の床 0.33m² は入れない（既存 2 矩形の和 {g['area_model']:.2f}m²・{g['vol_model']:.2f}m³。建物全体の UA・容積の合計に合わせる仕組みを崩さないため）。")
    a("- 熱・湿気は v7.7 の関数 `HV7.laundry_calc(p, key, ctx, base)` を合併後の文脈でそのまま呼んだ（式の写しはない）。合併前の値は `docs/hvac/v77_laundry.csv` と一致することをテストで確認する（L1 行はなし。L2a・L2b のみ）。")
    a(f"- v7.7 の推奨ケースは `docs/hvac/v77_cases.csv` の「推奨（本判定）」が 1 の行（{vr['rec']}）から読み、熱・湿気の文脈にもそのケースを使う（仕様の「S2 の文脈」と同じ）。")
    a("- 仕様の「v7.7 に依存しない書き方」は、v7.7 がコミット済み（c9a6755）なので `HV7.env()`・`HV7.laundry_calc` を実際に使うと読み替えた。")
    a("- S3 の代理（`_WallProxy`）は House の該当 LGS の範囲 u100〜3,400 を外し、残り u3,400〜5,300 と引戸を残す（壁量・偏心率は RC だけを数えるので結果は同じ）。")
    a("- 動線の格子 BFS の通行領域は、格子 50mm の半分の許容（erosion 幅 450−50＝400）を入れた（450 幅の通路上に格子点がなくなるのを避けるため）。")
    a("- 乾燥機 L2b の C11 は v7.7 の `laundry_layout`（sleeve_od・sleeve_z_fl・edge_min）の値を使った。")
    a(f"- 費用の LGS 単価・木製扉・棚単価は `hvac_v76.door_costs` を使った。")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ ブリーフ・README
def brief_text(D) -> str:
    p, g, rec, dry = D["p"], D["geom"], D["decision"]["variant"], D["dryer"]
    cA = {r["id"]: r for r in D["checks"][("A", dry)]}
    cB = {r["id"]: r for r in D["checks"][("B", dry)]}
    cap = D["cap"]
    s = D["struct"]
    L = []
    a = L.append
    a("## 84. ランドリーと収納（脱衣）の統合（L 字）と配置（v7.8）\n")
    a("### 84.1 指示と生成物\n")
    a("施主の指示: 「ランドリー隣接の収納用空間はランドリーに統合されたので、次のような構成を考えます」＋スケッチ（L 字のランドリー。上辺左に収納、その右に縦長のさぎょうカウンター、左下に西壁沿いで上乾燥機・下洗濯機、中央に物干しパイプ x3、東側に赤線 3 か所）。"
      "生成物: `src/laundry_v78.py`・`docs/laundry_v78.md`・`docs/laundry/v78_*.csv`（9 本）・`docs/laundry_v78_{plan,hvac}.png`。**試算版**（本番の間取り v6.9・家具・図面は変えない）。finance 未反映。`render_log.json` に `stale_note_v78`（図面・3D・CG・IFC は再生成していない）。\n")
    a("### 84.2 統合後の室\n")
    a(f"L 字 {g['area_total']:.2f}m²（下の帯 {g['area_low']:.2f}＋上の部分 {g['area_up']:.2f}。うち撤去壁の床 {g['wall_floor']:.2f}）。撤去は LGS D-45 の u100〜3,400（長さ 3,300・t100。RC 線ではない）。残す壁は u3,400〜5,300（洗面・脱衣との壁。引戸 u4,200〜5,000 を含む）と UB の壁。壁量・偏心率は撤去前後で同一（最大相対差 {s['max_rel']:.1e}）。\n")
    a("### 84.3 配置\n")
    a(_tbl(["ID", "名称", "矩形", "H", "前面"], [[i["id"], i["name"], str(tuple(i["rect"])), "" if i["h"] is None else i["h"], i["front"]] for i in D["items"][(rec, dry)]]))
    a("\n赤線 R1・R2・R3 は既存の引戸 3 か所を残す印と読んだ（U2）。ドックはカウンター下の南端（D1）。\n")
    a("### 84.4 動線と物干し\n")
    a(f"C2 機器前 {cB['C2']['value']:,.0f}mm・C4 収納前 {cB['C4']['value']:,.0f}mm・C7 扉まわり {cB['C7']['value']:,.0f}mm はいずれも基準以上。C8 通り抜け幅は案 A（スケッチ通り・間隔 400）{cA['C8']['value']:,.0f}mm＝干している間は奥へ通れない、案 B（間隔 300）{cB['C8']['value']:,.0f}mm＝横向きで通れる。"
      f"C9 容量は 3 本で {cap['base']['capacity']:.1f}kg（基準 15kg）で要確認（乾燥機 2 回/洗濯日なら室内干し {cap['k4']['kg_hang']:.0f}kg で足りる）。**推奨は案 {rec}**。\n")
    a("### 84.5 空調への影響\n")
    for t in D["verdict"]:
        a(t + "\n")
    a("### 84.6 本番化の判断\n")
    a("試算版とする。理由: (1) 本番化すると v6.1・v7.0・v7.6・v7.7 の既存テストが新たに落ちる、(2) `spec.yaml` の既存行の変更が要る、(3) 乾燥機の方式・物干しの案・収納の容量・排水など施主の確認が残る、(4) 図面・3D はどちらでも再生成できない。手順は `docs/laundry_v78.md` の付録 A。\n")
    a("### 84.7 要確認\n")
    a("U1 物干しの案 A/B／U2 赤線 3 か所は既存の開口か／U3 室内干しの容量／U4 収納の容量／U5 洗濯機パン・シンクの排水（CO-8）／U6 撤去する LGS が構造に関係しないこと／U7 ドックの設置条件／U8 デシカの還気グリル位置・除湿機の置き場／U9 本番化の可否と古い版のテストの書き換え／U10 乾燥機の方式。詳細は `docs/laundry_v78.md` の 12 章。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    g, rec, dry = D["geom"], D["decision"]["variant"], D["dryer"]
    cA = {r["id"]: r for r in D["checks"][("A", dry)]}
    cB = {r["id"]: r for r in D["checks"][("B", dry)]}
    return (f"**v7.8**（ランドリーと収納の統合の試算）: ランドリーと収納（脱衣）を統合した L 字 {g['area_total']:.2f}m²（LGS D-45 u100〜3,400 を撤去。壁量・偏心率は不変）に、洗濯機・乾燥機・収納・作業カウンター・物干しパイプ ×3 を施主スケッチの位置関係で配置。"
            f"推奨は案 {rec}（物干し間隔 300、干している間の通り抜け幅 {cB['C8']['value']:,.0f}mm＝横向き。スケッチ通りの案 A は {cA['C8']['value']:,.0f}mm で通れない）。"
            "ランドリーは冬 18℃ 以上・夏 27℃ 以下を保ち室内機の追加なし。試算版（本番の間取り・家具・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v78`（図面・3D・CG・IFC は再生成していない）。"
            "`python3 src/laundry_v78.py --write` で生成、`python3 -m pytest tests/test_v78.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d["stale_note_v78"] = STALE_V78
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    new = brief_text(D)
    i = t.find("\n## 84. ")
    if i >= 0:
        t = t[: i + 1] + new
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path, D) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    para = readme_text(D)
    art = "- `docs/laundry_v78.md`・`docs/laundry/v78_*.csv`・`docs/laundry_v78_{plan,hvac}.png`（v7.8：ランドリーと収納（脱衣）の統合の試算。`src/laundry_v78.py`）"
    cmds = ["python3 src/laundry_v78.py --write                  # v7.8 ランドリーと収納（脱衣）の統合の試算（CSV 9 本・PNG 2 枚・md。決定的）", "python3 -m pytest tests/test_v78.py -q           # v7.8 の試験"]
    out = [ln for ln in lines if not (ln.startswith("**v7.8**") or ln.startswith("- `docs/laundry_v78.md`") or ln.startswith("python3 src/laundry_v78.py") or ln.startswith("python3 -m pytest tests/test_v78.py"))]
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v7.7**"):
            res += ["", para]
        elif ln.startswith("- `docs/hvac_conditions_v77.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v77.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "laundry").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "laundry")
    (docs / "laundry_v78.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    write_graphs(D, docs)
    rl = out_root / "dist" / "render" / "render_log.json"
    if rl.exists():
        update_render_log(rl)
    br = docs / "kawazanyo_design_brief_v3.md"
    if br.exists():
        update_brief(br, D)
    rd = out_root / "README.md"
    if rd.exists():
        update_readme(rd, D)
    return docs


def summary(D=None) -> str:
    D = D or collect()
    g, rec, dry = D["geom"], D["decision"]["variant"], D["dryer"]
    L = [f"統合後のランドリー {g['area_total']:.2f}m²（下の帯 {g['area_low']:.2f}＋上の部分 {g['area_up']:.2f}）・推奨 案 {rec}（乾燥機 {dry}）"]
    for v in VARIANTS:
        c = {r["id"]: r for r in D["checks"][(v, dry)]}
        L.append(f"案 {v}: C8 {c['C8']['value']:,.0f}mm（{c['C8']['status']}）・C9 {c['C9']['value']:.1f}kg（{c['C9']['status']}）・C2 {c['C2']['value']:,.0f}・C4 {c['C4']['value']:,.0f}・C7 {c['C7']['value']:,.0f}")
    s = D["struct"]
    L.append(f"構造 S1 {s['s1']}・S2 {s['s2']}・S3 {s['s3']}（最大相対差 {s['max_rel']:.1e}）")
    L += D["verdict"]
    L.append(f"費用の増減 {D['costs']['total']:+.2f} 万円（参考）")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--readme", action="store_true")
    a = ap.parse_args(argv)
    if a.brief:
        print(brief_text(collect()))
    elif a.readme:
        print(readme_text(collect()))
    elif a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
