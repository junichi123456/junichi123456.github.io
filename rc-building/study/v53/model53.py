#!/usr/bin/env python3
"""【v5.3 スタディ（本番は v5.2）】v5.3 外形スタディの共通モデル（spec_v53study §2）。

パターン（室の矩形・RC 壁線・扉・窓）から、延床・建築面積・外皮・熱橋込み UA・壁量・偏心率・余剰・動線・費用を出し、
v5.2 の維持要件を判定する。House（src/house.py）は v5.2 の外形に固定されているので組み立てない。
偏心率・壁量は performance._wall_length/_wall_stiff（House と同じ式）をそのまま使い、重心は performance.gravity_center と
同じ定義（層の中間高さより上の RC・均等荷重・機械室の機器）を多角形外形に一般化して計算する（v5.2 で House と一致を確認: calib53.py）。
UA は performance.envelope_tb と同じ式（RC 外面基準・ψ・χ）を多角形外形に一般化。費用は finance/land_option.py の定数を差し替えて totals() を呼ぶ。

座標は v5.2 と同じ建物座標 mm（X1・Y1 壁芯交点が原点、x=東・y=北）。RC t200（壁芯 ±100）、LGS t100。
"""
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from shapely.geometry import box as sbox, Polygon
from shapely.ops import unary_union

REPO = os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2]))
for _p in (os.path.join(REPO, "src"), os.path.join(REPO, "finance")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import performance as PF  # noqa: E402

TAT = 1.62
T = 200
FL = {"1F": 1500, "2F": 4900, "RF": 8300}
SLAB = 220
PARAPET_H = 600
V52 = dict(X=14100, Y=13650, floor=384.93, foot=206.82, env=779.0, ua=0.2474, X_cost_W=34699, X_cost_S=34837)
LIM = dict(axis=0.10, floor=0.10, notch=0.10)

# ---- 要件（v5.2 を維持。許容幅の「余裕」は v5.2 K7 と同じ: 下限 +0.15・上限 −0.05、指示室は ±0.1 畳）
TOL = 0.1 * TAT
REQ = {
    "hall": (6.48 - TOL, 6.48 + TOL),
    "bath": (8.10 - TOL, 8.10 + TOL),
    "bed1F": (8.10 - TOL, 8.10 + TOL),
    "gym": (32.40 - TOL, 32.40 + TOL),
    "bed2F": (8.91 + 0.15, 10.53 - 0.05),
    "lib": (8.10 + 0.15, 10.53 - 0.05),
    "theater": (22.19 + 0.15, 23.17 - 0.05),
    "ante": (3.5, 5.0),
    "mech": (10.0, 11.0),
    "toilet": (3.5, 3.8),
    "battery": (4.1, 4.5),
    "wash": (4.5, 6.5),
    "laundry": (7.0, 10.0),
}
# ---- LDK 共有（§1.2）。機能面積（v5.2 の独立最小）: L 13.52・D 7.56・K 17.70（L+D=21.08）
LDK_FN = dict(L=13.52, D=7.56, K=17.70)
SHARE = 0.15


def ldk_share_lp(fn=LDK_FN, s=SHARE):
    """3 室の対ごとの重ね合わせ o_LD・o_LK・o_DK（各室の重ね合わせの合計 ≦ s×機能面積）の最大と、そのときの物理最小面積。
    3 つの制約を等号にした解（全て非負なら最適。Σo = s×ΣF/2）。"""
    cL, cD, cK = (s * fn[k] for k in ("L", "D", "K"))
    o_LD = (cL + cD - cK) / 2
    o_LK = cL - o_LD
    o_DK = cD - o_LD
    o = dict(LD=o_LD, LK=o_LK, DK=o_DK)
    assert min(o.values()) >= 0, o
    tot = sum(fn.values())
    return dict(o=o, shared=sum(o.values()), phys_min=tot - sum(o.values()),
                excl={k: fn[k] * (1 - s) for k in fn}, two_room_min=(fn["L"] + fn["D"]) + fn["K"] - s * min(fn["L"] + fn["D"], fn["K"]))


LDK = ldk_share_lp()
LDK_MIN = round(LDK["phys_min"], 3)          # 35.87
LDK_MAX = LDK_MIN + 0.5 * TAT                # 共有を使う案の上限（+0.5 畳）。超える分は余剰に回す
K_ZONE = (4600, 3850)                        # 島 2,400 + 通路 1,100×2 ／ 背面 600 + 通路 1,100 + 島 1,000 + 通路 1,100 + ふかし 50


def a(r):
    return (r[2] - r[0]) * (r[3] - r[1]) / 1e6


class Pat:
    """パターン 1 案。rooms: [dict(name, floor, rects, role, hab)]、lines: 内部 RC 壁 [(axis, c, a, b, floors)]
    （axis 'x' は y=c の東西壁、a・b は壁芯の端点）、doors: [(floor, A, B, width, height, label)]、
    win: [(floor, room, side, width, height, sill, label)]、outline: {floor: [壁芯矩形]}。"""

    def __init__(self, family, params, label=""):
        self.family, self.params, self.label = family, params, label
        self.rooms, self.lines, self.doors, self.win, self.extdoors = [], [], [], [], []
        self.outline = {}
        self.rc_open = []          # 明示した RC 開口 (floor, axis, c, u0, u1, h, label)
        self.notes = []
        self.mech_equipment = []   # (rect, z0, kg)
        self.share = None          # LDK の共有の内訳
        self.rej = []

    def add(self, name, floor, rects, role, hab=False):
        if isinstance(rects[0], (int, float)):
            rects = [rects]
        rects = [tuple(int(round(v)) for v in r) for r in rects]
        self.rooms.append(dict(name=name, floor=floor, rects=rects, role=role, hab=hab))

    def room(self, floor, name):
        for r in self.rooms:
            if r["floor"] == floor and r["name"] == name:
                return r
        raise KeyError((floor, name))

    def area(self, r):
        return sum(a(q) for q in r["rects"])

    def poly(self, f):
        return unary_union([sbox(*q) for q in self.outline[f]])

    # ---------------------------------------------------------------- 外形
    def bbox(self):
        x0, y0, x1, y1 = unary_union([self.poly(f) for f in self.outline]).bounds
        return x1 - x0, y1 - y0


# ================================================================== 幾何の補助
def ext_walls(poly):
    """壁芯多角形の外周 → 外壁 [(axis, c, a, b, side)]。House と同じ数え方（x 壁は ±100 延ばし、y 壁は ±100 縮める）。"""
    poly = poly.simplify(0)
    cs = list(poly.exterior.coords)
    if Polygon(cs).exterior.is_ccw is False:
        cs = cs[::-1]
    out = []
    n = len(cs) - 1
    for i in range(n):
        (x0, y0), (x1, y1) = cs[i], cs[i + 1]
        if abs(y0 - y1) < 1e-6:          # x 方向の辺（CCW: 南辺は東向き、北辺は西向き）
            lo, hi = sorted((x0, x1))
            side = "S" if x1 > x0 else "N"
            out.append(("x", y0, lo - T / 2, hi + T / 2, side))
        else:
            lo, hi = sorted((y0, y1))
            side = "E" if y1 > y0 else "W"
            out.append(("y", x0, lo + T / 2, hi - T / 2, side))
    return out


def wall_rect(axis, c, a_, b_):
    return (a_, c - T / 2, b_, c + T / 2) if axis == "x" else (c - T / 2, a_, c + T / 2, b_)


def gap_overlap(r1, r2):
    """2 矩形の隙間（軸、隙間 mm、接する範囲 (lo, hi)、境界の座標 c）。接していなければ None。"""
    # 東西に並ぶ（境界は y 軸方向の線）
    for ax in ("y", "x"):
        if ax == "y":
            if r1[2] <= r2[0]:
                g, c = r2[0] - r1[2], (r1[2] + r2[0]) / 2
            elif r2[2] <= r1[0]:
                g, c = r1[0] - r2[2], (r2[2] + r1[0]) / 2
            else:
                continue
            lo, hi = max(r1[1], r2[1]), min(r1[3], r2[3])
        else:
            if r1[3] <= r2[1]:
                g, c = r2[1] - r1[3], (r1[3] + r2[1]) / 2
            elif r2[3] <= r1[1]:
                g, c = r1[1] - r2[3], (r2[3] + r1[1]) / 2
            else:
                continue
            lo, hi = max(r1[0], r2[0]), min(r1[2], r2[2])
        if hi > lo and g <= 200 + 1e-6:
            return ax, g, lo, hi, c
    return None


# ================================================================== 解決（扉→開口、窓→外壁の開口）
def resolve(p):
    """扉と窓を壁の開口に変換する。RC 壁（内部線・外壁）上の開口は構造計算に入る。戻り値: エラー理由のリスト。"""
    errs = []
    p.walls = []          # dict(floor, axis, c, a, b, side, ext, openings=[(u0,u1,height,z0,kind,label)])
    for f in p.outline:
        for ax, c, a_, b_, side in ext_walls(p.poly(f)):
            p.walls.append(dict(floor=f, axis=ax, c=c, a=a_, b=b_, side=side, ext=True, openings=[]))
    for ax, c, a_, b_, fl in p.lines:
        for f in fl:
            p.walls.append(dict(floor=f, axis=ax, c=c, a=a_ + T / 2, b=b_ - T / 2, side="I", ext=False, openings=[]))

    def find_wall(f, ax, c, lo, hi):
        for w in p.walls:
            if w["floor"] == f and w["axis"] == ax and abs(w["c"] - c) < 1 and w["a"] - 1 <= lo and hi <= w["b"] + 1:
                return w
        return None

    p.lgs_doors = []
    for f, A, B, width, height, label in p.doors:
        try:
            ra, rb = p.room(f, A), p.room(f, B)
        except KeyError as e:
            errs.append(f"扉の室なし {e}")
            continue
        best = None
        for q1 in ra["rects"]:
            for q2 in rb["rects"]:
                go = gap_overlap(q1, q2)
                if go and (best is None or go[3] - go[2] > best[3] - best[2]):
                    best = go
        if best is None:
            errs.append(f"{f} {A}↔{B} が接していない")
            continue
        ax, g, lo, hi, c = best
        if hi - lo < width - 1:
            if ("収納" in A or "収納" in B or "未割当" in A or "未割当" in B) and hi - lo >= 500:
                width = hi - lo - 0
            else:
                errs.append(f"{f} {A}↔{B} の接する長さ {hi - lo:.0f} < 扉 {width}")
                continue
        u0 = (lo + hi) / 2 - width / 2
        u1 = u0 + width
        wax = "x" if ax == "x" else "y"
        if g > 150:                    # RC を挟む
            w = find_wall(f, wax, c, u0, u1)
            if w is None:
                errs.append(f"{f} {A}↔{B} 隙間 {g:.0f} に RC 壁がない")
                continue
            w["openings"].append((u0, u1, height, FL[f], "door", label or f"{A}↔{B}"))
        else:
            p.lgs_doors.append((f, A, B, wax, c, u0, u1, label))
    for f, ax, c, u0, u1, h, label in p.rc_open:
        w = find_wall(f, ax, c, u0, u1)
        if w is None:
            errs.append(f"明示開口の RC 壁なし {f} {ax} {c} {u0}-{u1}")
        else:
            w["openings"].append((u0, u1, h, FL[f], "door", label))
    # 窓（室の矩形の辺が外壁の内面＝壁芯から 100 にあること）
    p.windows = []
    for wspec in p.win:
        f, name, side, width, height, sill, label = wspec[:7]
        at = wspec[7] if len(wspec) > 7 else None
        r = p.room(f, name)
        best = None
        for q in r["rects"]:
            for w in p.walls:
                if w["floor"] != f or not w["ext"] or w["side"] != side:
                    continue
                if w["axis"] == "x":
                    edge = q[1] if side == "S" else q[3]
                    lo, hi = max(q[0], w["a"]), min(q[2], w["b"])
                else:
                    edge = q[0] if side == "W" else q[2]
                    lo, hi = max(q[1], w["a"]), min(q[3], w["b"])
                if abs(abs(edge - w["c"]) - T / 2) < 1 and hi - lo > 0 and (best is None or hi - lo > best[2] - best[1]):
                    best = (w, lo, hi)
        if best is None:
            errs.append(f"{f} {name} の {side} 面が外壁に接しない（窓 {label}）")
            continue
        w, lo, hi = best
        wid = min(width, hi - lo - 300)
        if wid < min(width, 1200) - 1:
            errs.append(f"{f} {name} の {side} 面の窓幅 {wid:.0f} が不足（{label}）")
            continue
        u0 = (lo + hi) / 2 - wid / 2 if at is None else min(max(at - wid / 2, lo + 150), hi - 150 - wid)
        w["openings"].append((u0, u0 + wid, height, FL[f] + sill, "window", label))
        p.windows.append(dict(floor=f, room=name, side=side, u0=u0, u1=u0 + wid, w=wid, h=height, sill=sill, label=label,
                              quad=label in ("AW-LS", "AW-LW")))
    for f, side, u0, u1, height, sill, label in getattr(p, "win_explicit", []):
        w = next((w for w in p.walls if w["floor"] == f and w["ext"] and w["side"] == side), None)
        w["openings"].append((u0, u1, height, FL[f] + sill, "window", label))
        p.windows.append(dict(floor=f, room=None, side=side, u0=u0, u1=u1, w=u1 - u0, h=height, sill=sill, label=label,
                              quad=label in ("AW-LS", "AW-LW")))
    for f, side, width, height, label, roomname in p.extdoors:
        r = p.room(f, roomname)
        q = r["rects"][0]
        w = next((w for w in p.walls if w["floor"] == f and w["ext"] and w["side"] == side
                  and w["axis"] == "x" and abs(abs(q[1 if side == "S" else 3] - w["c"]) - T / 2) < 1), None)
        if w is None:
            errs.append(f"玄関ドアの外壁なし {roomname}")
            continue
        u0 = (q[0] + q[2]) / 2 - width / 2 + 300
        w["openings"].append((u0, u0 + width, height, FL[f], "door", label))
        p.entrance = dict(u0=u0, u1=u0 + width, w=width, h=height, wall=w)
    return errs


# ================================================================== 構造（壁量・偏心率）
def _pf_walls(p):
    out = []
    for w in p.walls:
        ops = [SimpleNamespace(u0=o[0], u1=o[1], height=o[2]) for o in sorted(w["openings"])]
        out.append(SimpleNamespace(floor=w["floor"], cat="wall", axis=w["axis"], c=w["c"], a=w["a"], b=w["b"], t=T,
                                   openings=ops, extra=[]))
    return out


def _wall_above(w, zl, zu, zm):
    """壁 w の zm より上の体積 m³ と図心 (x, y) m。開口は z0..z0+h を抜く。"""
    L = w["b"] - w["a"]
    v = L * (zu - zm)
    mx = (w["a"] + w["b"]) / 2 * v
    for (u0, u1, h, z0, kind, lab) in w["openings"]:
        cut = max(0.0, min(z0 + h, zu) - max(z0, zm))
        dv = (u1 - u0) * cut
        v -= dv
        mx -= (u0 + u1) / 2 * dv
    vol = v * T / 1e9
    um = mx / v if v > 0 else (w["a"] + w["b"]) / 2
    if w["axis"] == "x":
        return vol, um / 1000, w["c"] / 1000
    return vol, w["c"] / 1000, um / 1000


def gravity(p, floor):
    """performance.gravity_center と同じ定義（多角形に一般化）。戻り値 (gx, gy) m。"""
    G = PF.GAMMA_RC
    zl = FL[floor]
    zu = FL["2F" if floor == "1F" else "RF"]
    zm = (zl + zu) / 2
    M = Mx = My = 0.0

    def add(w, x, y):
        nonlocal M, Mx, My
        M += w
        Mx += w * x
        My += w * y
    floors_above = ["1F", "2F"] if floor == "1F" else ["2F"]
    for w in p.walls:
        if w["floor"] not in floors_above:
            continue
        if w["floor"] == floor:
            vol, x, y = _wall_above(w, FL[w["floor"]], FL["2F" if w["floor"] == "1F" else "RF"], zm)
        else:
            vol, x, y = _wall_above(w, FL[w["floor"]], FL["RF"], FL[w["floor"]])
        add(vol * G, x, y)
    # スラブ（RC 外面基準の多角形 × 220）。2F 床スラブは 1F の外形（セットバック部は 1F 屋根）−階段穴、RF は 2F の外形
    def slab(poly, holes=()):
        pg = poly.buffer(T / 2, join_style=2)
        for h in holes:
            pg = pg.difference(sbox(*h))
        c = pg.centroid
        return pg.area / 1e6 * SLAB / 1000, c.x / 1000, c.y / 1000
    p2, p1 = p.poly("2F"), p.poly("1F")
    holes = [r["rects"][0] for r in p.rooms if r["floor"] == "2F" and r["role"] == "stair"]
    if floor == "1F":
        v, x, y = slab(p1, holes)
        add(v * G, x, y)
    v, x, y = slab(p2)
    add(v * G, x, y)
    # パラペット（2F 屋根外周 ＋ 1F 屋根の露出辺）
    for f, pg in (("2F", p2), ("1F", p1)):
        if f == "1F" and floor == "2F":
            continue
        if f == "1F":
            edges = pg.exterior.difference(p2.buffer(1))
            L = edges.length
            c = edges.centroid if L > 0 else None
        else:
            L = pg.exterior.length
            c = pg.exterior.centroid
        if L > 0:
            add(L / 1000 * T / 1000 * PARAPET_H / 1000 * G, c.x / 1000, c.y / 1000)
    # 階段（1F 層のみ、v5.2 の 2.35m³ の半分を中間高さより上とみなす）、庇（1F 層、v5.2 と同じ体積・位置）
    if floor == "1F":
        st = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "stair"]
        if st:
            q = st[0]["rects"][0]
            add(1.17 * G, (q[0] + q[2]) / 2000, (q[1] + q[3]) / 2000)
        for vol, x, y in getattr(p, "canopy_mass", [(1.08, 8.6, -1.25), (3.13, 1.98, -0.48)]):
            add(vol * G, x, y)
    # 均等荷重（RF 1.5kN/m²: 屋根の水平投影＝1F 外形の壁芯、1F 層は 2F 床 2.3kN/m²）
    c1, c2 = p1.centroid, p2.centroid
    A1, A2 = p1.area / 1e6, p2.area / 1e6
    if floor == "1F":
        add(A1 * 1.5, c1.x / 1000, c1.y / 1000)
        add(A2 * (1.2 + 0.5 + 0.6), c2.x / 1000, c2.y / 1000)
        add((A1 - A2) * 0.0, c1.x / 1000, c1.y / 1000)
    else:
        add(A2 * 1.5, c2.x / 1000, c2.y / 1000)
    for rect, z0, kg in p.mech_equipment:
        if floor == "1F" or z0 >= 2200:
            kn = kg * 9.8 / 1000
            add(kn, (rect[0] + rect[2]) / 2000, (rect[1] + rect[3]) / 2000)
    return Mx / M, My / M


def seismic(p):
    walls = _pf_walls(p)
    h = SimpleNamespace(walls=walls)
    out = {}
    for f in ("1F", "2F"):
        A = p.poly(f).area / 1e6
        gx, gy = gravity(p, f)
        for axis, name in (("x", "X"), ("y", "Y")):
            segs = PF._wall_length(h, f, axis)
            Lw = sum(s[0] for s in segs)
            st = PF._wall_stiff(h, f, axis)
            st_o = PF._wall_stiff(h, f, "y" if axis == "x" else "x")
            K = [k for k, _ in st]
            pos = [q for _, q in st]
            rc = sum(k * q for k, q in st) / sum(K)
            Ko = [k for k, _ in st_o]
            ro = sum(k * q for k, q in st_o) / sum(Ko)
            g = gy if axis == "x" else gx
            Kr = sum(k * (q - rc) ** 2 for k, q in zip(K, pos)) + sum(k * (q - ro) ** 2 for k, q in st_o)
            re = math.sqrt(Kr / sum(K))
            out[(f, name)] = dict(wall_rate=Lw * 100 / A, ecc=abs(rc - g) / re, g=g, rc=rc, Lw=Lw)
    return out


# ================================================================== 外皮・UA
def envelope(p):
    """performance.envelope/envelope_tb と同じ式。外壁 = Σ 各階の RC 外面の周長 × 階高 3,400、屋根・床 = 1F の RC 外面の面積。"""
    win = sum(w["w"] * w["h"] for w in p.windows if not w["quad"]) / 1e6
    win_q = sum(w["w"] * w["h"] for w in p.windows if w["quad"]) / 1e6
    door = sum(o[1] - o[0] for w in p.walls if w["ext"] for o in w["openings"] if o[4] == "door") / 1e6 * 2300
    per = {}
    for f in ("1F", "2F"):
        per[f] = p.poly(f).buffer(T / 2, join_style=2).exterior.length / 1000
    o1 = p.poly("1F").buffer(T / 2, join_style=2)
    o2 = p.poly("2F").buffer(T / 2, join_style=2)
    wall_gross = (per["1F"] + per["2F"]) * 3.4
    wall = wall_gross - win - win_q - door
    roof = floor_ = o1.area / 1e6
    parts = [("外壁", wall, 0.18, 1.0), ("屋根", roof, 0.15, 1.0), ("床", floor_, 0.30, 0.7),
             ("窓", win, 0.90, 1.0), ("窓（クアッド）", win_q, 0.65, 1.0), ("玄関ドア", door, 1.50, 1.0)]
    q = sum(a_ * u * f for _, a_, u, f in parts)
    area = sum(a_ for _, a_, _, _ in parts)
    roof_edge = per["2F"] + o1.exterior.difference(o2.buffer(1)).length / 1000
    wins = p.windows
    psi = (0.1 * roof_edge + 0.3 * per["1F"] + 0.05 * sum(2 * (w["w"] + w["h"]) for w in wins) / 1000
           + 0.02 * sum(w["w"] for w in wins) / 1000)
    chi = 0.65
    return dict(area=area, q=q, UA=q / area, UA_tb=(q + psi + chi) / area, win=win + win_q, perim=per, parts=parts,
                roof_edge=roof_edge)


# ================================================================== 面積・費用
def floor_area(p):
    return sum(p.poly(f).area for f in ("1F", "2F")) / 1e6


def building_area(p):
    """建築面積（壁芯）＋庇（先端から 1m 後退した線まで）。庇は v5.2 と同じ形（南 x −1,245〜min(10,400, 東端)・出 2.0m、西 y −245〜4,500・出 1.0m）。"""
    p1 = p.poly("1F")
    xmax = p1.bounds[2]
    parts = [p1, sbox(-245, -1245, min(10400, xmax), 0), sbox(-245, -245, 0, 4500)]
    parts += getattr(p, "extra_foot", [])
    return unary_union(parts).area / 1e6


def outer_dims(p):
    X, Y = p.bbox()
    e = 2 * (T / 2 + 125 + 20)
    return (X + e) / 1000, (Y + e) / 1000


BATT_V52 = (2000, 3000, 4000)      # v5.2 の蓄電系統（室内 200kWh）の建築側費用 低・中・高（万円）。v5.3 の出力はこれで固定
BATT_B = (290, 410, 600)           # v5.4 既定 B（屋外 OB-1 16kWh＋MC-9）
UTIL_V52, UTIL_B = 10.0, 14.7      # 光熱 万円/年（v5.4 は小敷地の買電増 +4.7）


def battery_on():
    """v5.3 の既定（蓄電室あり）か。study/v54.py は families53.BATTERY=False にして蓄電室なしで再計算する。"""
    try:
        import families53 as F_
        return bool(F_.BATTERY)
    except ImportError:
        return True


def face_glass_v56():
    """v5.6 本番の窓の (階, 面) ごとのガラス面積 m²（docs/history/layout_v56.json）。v6.1 で finance/land_option.face_glass は layout_v61（W1）を読むようになったが、
    v5.3〜v5.4 のスタディの数値は変えない（窓を持たない案は v5.6 の窓で防火設備を数える）。"""
    import json
    hist = json.load(open(os.path.join(os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2])), "docs", "history", "layout_v56.json"), encoding="utf-8"))
    out = {}
    for f, side, u0, u1, sill, hh, name in hist["windows"]:
        out[(f, side)] = out.get((f, side), 0.0) + (u1 - u0) * hh / 1e6
    return out


def cost(p, floor=None, foot=None, dims=None, system="v52"):
    """finance/land_option.py の totals('中','中', A-W/A-S) を、延床・建築面積・外装面の外形を差し替えて計算（万円）。
    system: "v52" 蓄電系統は v5.2 のまま（3,000・光熱 10.0。v5.3 の既定。蓄電室なしでは延床の効果だけ）、"B" は v5.4 既定（410・光熱 14.7）。"""
    import land_option as L
    floor = floor if floor is not None else floor_area(p)
    foot = foot if foot is not None else building_area(p)
    dims = dims if dims is not None else outer_dims(p)
    keep = {k: getattr(L, k) for k in ("FLOOR_V52", "FOOT_V52", "FLOOR_V61", "FOOT_V61", "S_FLOOR", "S_FOOT", "REPAIR", "INSURANCE", "HOUSE_EVAL", "building_dims", "UTILITY", "BATTERY_REPLACE", "face_glass")}
    keep_b = L.BUILD_ITEMS["battery"]
    try:
        L.BUILD_ITEMS["battery"], L.UTILITY = (BATT_B, UTIL_B) if system == "B" else (BATT_V52, UTIL_V52)
        L.BATTERY_REPLACE = (0, 0, 0)                      # v5.5: 交換積立は入れない（v5.3・v5.4 の検討資料の数値を変えない）
        L.FLOOR_V52, L.FOOT_V52 = floor, foot
        L.FLOOR_V61, L.FOOT_V61 = floor, foot      # v6.1: land_option は FLOOR_V61・FOOT_V61 を読む
        L.S_FLOOR, L.S_FOOT = floor / L.FLOOR_OLD, foot / L.FOOT_OLD
        L.REPAIR = 164.4 * L.S_FLOOR
        L.INSURANCE = 25 + 10 * (floor - 300) / (L.FLOOR_OLD - 300)
        L.HOUSE_EVAL = tuple(int(round(v * floor / 384.93, -2)) for v in (6700, 8000, 9500))
        L.building_dims = lambda: dims
        L.face_glass = face_glass_v56
        out = {}
        for key in ("A-W", "A-S"):
            t = L.totals("中", "中", key)
            out[key] = dict(site=t["敷地面積"], build=t["建物"], land=t["土地"], X=t["X"], total30=t["総額30"],
                            work=t["建物内訳"]["建築工事費"])
        return out
    finally:
        L.BUILD_ITEMS["battery"] = keep_b
        for k, v in keep.items():
            setattr(L, k, v)


def surplus(p, unit=25.0):
    out = {}
    for f in ("1F", "2F"):
        s = sum(p.area(r) for r in p.rooms if r["floor"] == f and r["role"] == "spare")
        out[f] = s
    out["計"] = out["1F"] + out["2F"]
    return {k: (v, math.floor(v / unit + 1e-9), v - unit * math.floor(v / unit + 1e-9)) for k, v in out.items()}


# ================================================================== 判定
SRC_H = ("gym", "theater", "mech", "laundry", "bath", "toilet")      # 水平の音源（v5.2 の防音判定と同じ）
VERT_BAD = ("gym", "theater", "mech", "laundry", "toilet", "ldk", "lib")   # 寝室の上下に置かない室


def check(p):
    """全要件の判定。戻り値: 不適合の理由リスト（空なら適合）と指標 dict。"""
    R = list(getattr(p, "rej", []))
    m = {}
    errs = resolve(p)
    R += errs
    by = {}
    for r in p.rooms:
        by.setdefault((r["floor"], r["role"]), []).append(r)
    A = lambda r: p.area(r)

    def rng(key, val, label):
        lo, hi = REQ[key]
        if not (lo - 1e-6 <= val <= hi + 1e-6):
            R.append(f"{label} {val:.2f} が {lo:.2f}〜{hi:.2f} の外")
    # 外形の変更量
    X, Y = p.bbox()
    m["X"], m["Y"] = X, Y
    for v, v0, lab in ((X, V52["X"], "東西"), (Y, V52["Y"], "南北")):
        if abs(v / v0 - 1) > LIM["axis"] + 1e-9:
            R.append(f"外形 {lab} {v / 1000:.2f}m が v5.2 ±10% の外")
    fa = floor_area(p)
    m["floor"] = fa
    if abs(fa / V52["floor"] - 1) > LIM["floor"] + 1e-9:
        R.append(f"延床 {fa:.2f} が v5.2 ±10%（{V52['floor'] * 0.9:.2f}〜{V52['floor'] * 1.1:.2f}）の外")
    for f in ("1F", "2F"):
        pg = p.poly(f)
        bb = sbox(*pg.bounds)
        notch = (bb.area - pg.area) / bb.area
        m[f"notch_{f}"] = notch
        if notch > LIM["notch"] + 1e-9:
            R.append(f"{f} の欠き込み {100 * notch:.1f}% > 10%")
    # 室: 外形の内側・RC と重ならない・互いに重ならない
    rc_rects = {f: [] for f in ("1F", "2F")}
    for w in p.walls:
        rc_rects[w["floor"]].append(wall_rect(w["axis"], w["c"], w["a"], w["b"]))
    for f in ("1F", "2F"):
        inner = p.poly(f).buffer(-T / 2, join_style=2)
        rs = [(r, q) for r in p.rooms if r["floor"] == f for q in r["rects"]]
        for r, q in rs:
            if q[2] - q[0] <= 0 or q[3] - q[1] <= 0:
                R.append(f"{f} {r['name']} の矩形が負 {q}")
                continue
            if not inner.buffer(1).contains(sbox(*q)):
                R.append(f"{f} {r['name']} が外形の内側にない {q}")
            for wr in rc_rects[f]:
                if sbox(*q).intersection(sbox(*wr)).area > 1:
                    R.append(f"{f} {r['name']} が RC 壁に重なる {q}")
                    break
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                if rs[i][0] is rs[j][0]:
                    continue
                if sbox(*rs[i][1]).intersection(sbox(*rs[j][1])).area > 1:
                    R.append(f"{f} {rs[i][0]['name']} と {rs[j][0]['name']} が重なる")
    # 面積
    def one(f, role, key, label, n=1):
        lst = by.get((f, role), [])
        if len(lst) != n:
            R.append(f"{f} {label} の数 {len(lst)}≠{n}")
            return
        for r in lst:
            rng(key, A(r), f"{f} {r['name']}")
    one("1F", "hall", "hall", "玄関ホール")
    one("1F", "bath", "bath", "浴室")
    one("1F", "wash", "wash", "洗面・脱衣")
    one("1F", "laundry", "laundry", "ランドリー")
    one("1F", "gym", "gym", "ジム")
    if battery_on():                                      # v5.4 study（families53.BATTERY=False）は蓄電室なし
        one("1F", "battery", "battery", "蓄電室")
    one("1F", "toilet", "toilet", "トイレ")
    one("2F", "toilet", "toilet", "トイレ")
    one("2F", "theater", "theater", "シアター")
    one("2F", "ante", "ante", "前室")
    one("2F", "mech", "mech", "機械室")
    one("2F", "lib", "lib", "図書室")
    one("1F", "bed", "bed1F", "1F 寝室", 2)
    one("2F", "bed", "bed2F", "2F 居室", 4)
    for f in ("2F",):
        for role in ("bath", "wash", "laundry", "ldk"):
            if by.get((f, role)):
                R.append(f"{f} に水回り・LDK（{role}）")
    # LDK（共有）
    ldk = by.get(("1F", "ldk"), [])
    if len(ldk) != 1:
        R.append("LDK が 1 室でない")
    else:
        L_ = ldk[0]
        al = A(L_)
        m["ldk"] = al
        kz = getattr(p, "kzone", None)
        share = getattr(p, "share_mode", True)
        if share:
            if al < LDK_MIN - 1e-6:
                R.append(f"LDK {al:.2f} < 共有後の最小 {LDK_MIN:.2f}")
        else:
            if al < 21.078 - TOL + 17.696 - TOL - 1e-6:
                R.append(f"LDK（共有なし）{al:.2f} < 38.45")
        if kz is None:
            R.append("キッチンの島ゾーンがない")
        else:
            kw, kd = kz[2] - kz[0], kz[3] - kz[1]
            if not (min(kw, kd) >= K_ZONE[1] - 1 and max(kw, kd) >= K_ZONE[0] - 1):
                R.append(f"キッチンの島ゾーン {kw}×{kd} < 4,600×3,850（通路 1,100）")
            if not any(sbox(*q).buffer(1).contains(sbox(*kz)) for q in L_["rects"]):
                R.append("キッチンの島ゾーンが LDK の外")
            kza = a(kz)
            ld_excl = al - kza
            m["k_zone"], m["ld_excl"] = kza, ld_excl
            # 共有の内訳: K の機能面積 17.70 のうち島ゾーンの余り（kza−17.70）は L・D の専用に、通路の重ね合わせ o は ≦ 2.655
            if share:
                need_LD = LDK_FN["L"] + LDK_FN["D"] - LDK["o"]["LD"]     # L↔D の重ね合わせ（0.25）は LD の帯の中で取る
                o_used = max(0.0, need_LD - (ld_excl + max(0.0, kza - LDK_FN["K"])))
                m["o_used"] = o_used
                cap = SHARE * LDK_FN["K"]
                if o_used > cap + 1e-6:
                    R.append(f"LDK の重ね合わせ {o_used:.2f} が K の 15%（{cap:.2f}）を超える")
                if kza < LDK_FN["K"] - 1e-6:
                    R.append("島ゾーンが K の機能面積未満")
        if al > (LDK_MAX if share else 39.0) + 1e-6:
            R.append(f"LDK {al:.2f} が上限 {LDK_MAX if share else 39.0:.2f} を超える（余剰に回すこと）")
    # 階段（1 か所・上下同位置・2,500×(3,450〜3,950)）
    st1, st2 = by.get(("1F", "stair"), []), by.get(("2F", "stair"), [])
    if len(st1) != 1 or len(st2) != 1 or st1[0]["rects"] != st2[0]["rects"]:
        R.append("階段が 1 か所・上下同位置でない")
    else:
        q = st1[0]["rects"][0]
        w_, l_ = sorted((q[2] - q[0], q[3] - q[1]))
        landing = l_ - 2250
        m["landing"] = landing
        if w_ != 2500 or not (1200 <= landing <= 1700):
            R.append(f"階段 {w_}×{l_}（踊場 {landing}）が 2,500×(3,450〜3,950) でない")
    # トイレ・PS 上下同位置
    t1, t2 = by.get(("1F", "toilet"), []), by.get(("2F", "toilet"), [])
    if t1 and t2 and t1[0]["rects"] != t2[0]["rects"]:
        R.append("トイレが上下同位置でない")
    p1_, p2_ = by.get(("1F", "ps"), []), by.get(("2F", "ps"), [])
    if not p1_ or not p2_ or p1_[0]["rects"][0] != p2_[0]["rects"][0]:
        R.append("PS・DS が上下同位置でない")
    # 廊下 有効 1,100
    for r in p.rooms:
        if r["role"] == "circ":
            for q in r["rects"]:
                if min(q[2] - q[0], q[3] - q[1]) < 1100 - 1:
                    R.append(f"{r['floor']} {r['name']} の幅 {min(q[2] - q[0], q[3] - q[1])} < 1,100")
    # 防音（水平）: 寝室どうし >150、音源↔寝室・図書室 >250
    for f in ("1F", "2F"):
        beds = [r for r in p.rooms if r["floor"] == f and r["role"] == "bed"]
        quiet = beds + [r for r in p.rooms if r["floor"] == f and r["role"] == "lib"]
        srcs = [r for r in p.rooms if r["floor"] == f and r["role"] in SRC_H]

        def dist(r1, r2):
            return min(sbox(*q1).distance(sbox(*q2)) for q1 in r1["rects"] for q2 in r2["rects"])
        for i in range(len(beds)):
            for j in range(i + 1, len(beds)):
                if dist(beds[i], beds[j]) <= 150:
                    R.append(f"防音 {f} {beds[i]['name']}↔{beds[j]['name']} {dist(beds[i], beds[j]):.0f} ≦150")
        for qr in quiet:
            for s in srcs:
                d = dist(qr, s)
                if d <= 250:
                    R.append(f"防音 {f} {qr['name']}↔{s['name']} {d:.0f} ≦250")
    # 防音（上下）: 寝室の上下は寝室か非居室（音源・LDK・図書室は不可）、シアター∩ジム > 20m²
    for r in p.rooms:
        if r["role"] != "bed":
            continue
        other = "2F" if r["floor"] == "1F" else "1F"
        for o in p.rooms:
            if o["floor"] != other or o["role"] not in VERT_BAD:
                continue
            ov = sum(sbox(*q1).intersection(sbox(*q2)).area for q1 in r["rects"] for q2 in o["rects"]) / 1e6
            if ov > 1.0:
                R.append(f"上下 {r['floor']} {r['name']} と {other} {o['name']} が {ov:.1f}m² 重なる")
    th, gy = by.get(("2F", "theater"), []), by.get(("1F", "gym"), [])
    if th and gy:
        ov = sum(sbox(*q1).intersection(sbox(*q2)).area for q1 in th[0]["rects"] for q2 in gy[0]["rects"]) / 1e6
        m["theater_over_gym"] = ov
        if ov <= 20:
            R.append(f"シアター∩ジム {ov:.1f} ≦ 20")
    # 機械室の竪シャフト: 機械室の直下にキッチンか PS
    mc = by.get(("2F", "mech"), [])
    if mc:
        ok = False
        for o in p.rooms:
            if o["floor"] == "1F" and o["role"] in ("ldk", "ps"):
                for q2 in o["rects"]:
                    tgt = getattr(p, "kzone", None) if o["role"] == "ldk" else q2
                    if tgt and sbox(*mc[0]["rects"][0]).intersection(sbox(*tgt)).area / 1e6 > 0.3:
                        ok = True
        if not ok:
            R.append("機械室の直下にキッチン・PS がない（PS-M が通らない）")
    # 蓄電室: 外壁に接する・ジムに接する
    bt = by.get(("1F", "battery"), [])
    if bt:
        q = bt[0]["rects"][0]
        inner = p.poly("1F").buffer(-T / 2, join_style=2)
        if inner.exterior.distance(sbox(*q).exterior) > 1 or sbox(*q).exterior.intersection(inner.exterior).length < 500:
            R.append("蓄電室が外壁に接しない（排気 SL-B1）")
    # 採光: 居室は外壁に接する窓を持つ
    for r in p.rooms:
        if r["hab"]:
            if not any(w["room"] == r["name"] and w["floor"] == r["floor"] for w in p.windows):
                R.append(f"{r['floor']} {r['name']} に外壁の窓がない")
    # RC 区画: 面積 ≦ 60m²、短辺 ≦ 6,000（スラブ）
    for f in ("1F", "2F"):
        pg = p.poly(f).buffer(-T / 2, join_style=2)
        cut = pg
        for w in p.walls:
            if w["floor"] == f and not w["ext"]:
                cut = cut.difference(sbox(*wall_rect(w["axis"], w["c"], w["a"] - T / 2, w["b"] + T / 2)))
        cells = list(cut.geoms) if hasattr(cut, "geoms") else [cut]
        m[f"cells_{f}"] = len(cells)
        for c in cells:
            if c.area / 1e6 > 60 + 1e-6:
                R.append(f"{f} RC 区画 {c.area / 1e6:.1f}m² > 60")
            x0, y0, x1, y1 = c.bounds
            if c.area / ((x1 - x0) * (y1 - y0)) > 0.98 and min(x1 - x0, y1 - y0) > 6000:
                R.append(f"{f} RC 区画の短辺 {min(x1 - x0, y1 - y0):.0f} > 6,000")
    # 連結（玄関土間から 1F 全室、階段から 2F 全室）
    for f, start in (("1F", "玄関土間"), ("2F", None)):
        adj = {}
        for (ff, A_, B_) in [(d[0], d[1], d[2]) for d in p.doors] + [(x[0], x[1], x[2]) for x in getattr(p, "open_links", [])]:
            if ff == f:
                adj.setdefault(A_, set()).add(B_)
                adj.setdefault(B_, set()).add(A_)
        names = {r["name"] for r in p.rooms if r["floor"] == f}
        s = start or next(r["name"] for r in p.rooms if r["floor"] == f and r["role"] == "stair")
        seen, stack = {s}, [s]
        while stack:
            u = stack.pop()
            for v in adj.get(u, ()):
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        miss = sorted(names - seen)
        if miss:
            R.append(f"{f} 入れない室 {miss}")
    # 構造・熱
    try:
        se = seismic(p)
        m["seismic"] = se
        for k, v in se.items():
            if v["ecc"] > 0.13:
                R.append(f"偏心率 {k} {v['ecc']:.3f} > 0.13")
            if v["wall_rate"] < 12:
                R.append(f"壁量 {k} {v['wall_rate']:.1f} < 12")
    except Exception as e:  # noqa: BLE001
        R.append(f"構造計算エラー {e}")
    env = envelope(p)
    m["env"] = env
    if env["UA_tb"] >= 0.26:
        R.append(f"熱橋込み UA {env['UA_tb']:.4f} ≧ 0.26")
    m["foot"] = building_area(p)
    m["surplus"] = surplus(p)
    m["circ"] = sum(p.area(r) for r in p.rooms if r["role"] in ("circ", "hall"))
    m["circ_ratio"] = m["circ"] / fa
    m["walk2F"] = walk2f(p)
    if m["walk2F"] > 30000:
        R.append(f"2F 最遠歩行距離 {m['walk2F'] / 1000:.1f}m > 30m")
    return R, m


def walk2f(p):
    """2F 居室の最遠点 → 階段の降り口（階段矩形の入口辺の中点）の直交距離 mm（令120条の参考値）。"""
    st = next(r for r in p.rooms if r["floor"] == "2F" and r["role"] == "stair")["rects"][0]
    ex = getattr(p, "stair_entry", ((st[0] + st[2]) / 2, st[1]))
    best = 0
    for r in p.rooms:
        if r["floor"] == "2F" and r["hab"]:
            for q in r["rects"]:
                for (x, y) in ((q[0], q[1]), (q[2], q[1]), (q[0], q[3]), (q[2], q[3])):
                    best = max(best, abs(x - ex[0]) + abs(y - ex[1]))
    return best
