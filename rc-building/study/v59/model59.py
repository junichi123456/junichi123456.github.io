#!/usr/bin/env python3
"""【v5.9 スタディ（本番は v5.6）】ジム 17 畳・ジムに収納なし（v5.8 の廊下 2 区分・主寝室 6.0 畳の枠組み）の共通モデル（spec_v59study §3.1）。

model57（= model53.check ＋ ジム搬入・費用 v5.6 系統・S0）をそのまま使い、次だけ差し替える。
  - 1F 寝室は 主寝室 1 室（9.72±0.162 m²＝6.0±0.1 畳）。model53.check の「1F 寝室 の数 1≠2」を外し、MASTER で判定する
  - 廊下: model53.check の「廊下 ≧1,100」を外し、生成器が宣言した幅（p.cw）で判定する
      玄関→階段の経路（p.path1f、1F のみ）: 宣言 1,100・全矩形の短辺 ≧1,100
      それ以外（1F の残り・2F 全部）: 宣言 1,000・全矩形の短辺 = 1,000
    （例外: 2F の階段の降り口の前の溜まり＝p.bay の矩形は短辺 1,100 可。1F と同じ階段の矩形に接するため）
  - 経路の検証: 1F の扉・開口の隣接で 玄関ホール → 階段 の最短経路（廊下・ホールだけを通る）上の廊下の集合が p.path1f と一致
  - 追加の指標: 玄関ドア中心 → 階段の昇り口の直交距離（walk1F）
座標は v5.2〜v5.7 と同じ建物座標 mm（X1・Y1 壁芯交点が原点、x=東・y=北）。
"""
import collections
import os
import sys
from pathlib import Path

REPO = os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2]))
os.environ["RC_REPO"] = REPO
for _p in (os.path.join(REPO, "study", "v57"), os.path.join(REPO, "study", "v53")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
from model57 import nobattery, V56, FLOOR_MIN, cost, gen_v56, FENCE_V56, LX_V56, LY_V56  # noqa: E402,F401

TAT = M.TAT
TOL = M.TOL
CW_PATH = 1100          # 玄関→階段の廊下（有効幅）
CW = 1000               # それ以外の廊下（有効幅）
MASTER = (9.72 - TOL, 9.72 + TOL)      # 主寝室 6.0 畳 ±0.1 畳 = 9.558〜9.882
GYM = 17 * TAT                          # v5.9: ジム 17 畳 = 27.54（±0.1 畳 = 27.378〜27.702）。ジム本体の運動スペースのみ、ジム付随の収納なし
GYM_RANGE = (GYM - TOL, GYM + TOL)
import families53 as F53  # noqa: E402
from contextlib import contextmanager  # noqa: E402


def gym_depth59(Ei):
    d = F53.C25(GYM * 1e6 / Ei)
    return d if abs(Ei * d / 1e6 - GYM) <= TOL else None


def gym_cell_nb59(p, x0, x1, y0, y1, gd, at="S"):
    """v5.9: ジムは矩形 Ei×gd（17 畳）。ジム付随の収納（収納（ジム）・ジム倉庫）は作らない。
    区画の余り rest_d=Dc−gd−100: ≧600 は 未割当（1F 東）（扉はジムからではなく 1F 廊下（東）から＝Y3 の RC 開口）、<600 は LGS ふかし。"""
    Ei, Dc = x1 - x0, y1 - y0
    if abs(Ei * Dc / 1e6 - GYM) <= TOL:
        gd = Dc
    if gd > Dc:
        p.rej.append(f"ジム {gd} が区画 {Dc} を超える")
        return False
    rest_d = Dc - gd - 100
    if at == "S":
        g, rest = (x0, y0, x1, y0 + gd), (x0, y0 + gd + 100, x1, y1)
    else:
        g, rest = (x0, y1 - gd, x1, y1), (x0, y0, x1, y1 - gd - 100)
    p.add("ジム", "1F", g, "gym", True)
    if gd == Dc:
        pass
    elif rest_d < 600:
        p.notes.append(f"1F ジムの余り {Dc - gd} は LGS ふかし（ジムの収納は設けない）")
    else:
        p.add("未割当（1F 東）", "1F", rest, "spare")
        p.doors.append(("1F", "廊下（東）", "未割当（1F 東）", 800, 2000, "（ジムからは入らない）"))
    p.battery_outer = None
    return True


@contextmanager
def gym17():
    keep = (F53.gym_depth, F53._gym_cell_nb, M.REQ["gym"])
    F53.gym_depth, F53._gym_cell_nb, M.REQ["gym"] = gym_depth59, gym_cell_nb59, GYM_RANGE
    try:
        yield
    finally:
        F53.gym_depth, F53._gym_cell_nb, M.REQ["gym"] = keep


def _drop(r):
    return r.startswith("1F 1F 寝室 の数") or (" の幅 " in r and r.endswith("< 1,100"))


def corridor_check(p):
    R = []
    cw = getattr(p, "cw", {})
    path = set(getattr(p, "path1f", []))
    bay = set(getattr(p, "bay", []))
    for r in p.rooms:
        if r["role"] != "circ":
            continue
        k = (r["floor"], r["name"])
        if k not in cw:
            R.append(f"{r['floor']} {r['name']} の幅の宣言がない")
            continue
        on = r["floor"] == "1F" and r["name"] in path
        want = CW_PATH if on else CW
        if cw[k] != want:
            R.append(f"{r['floor']} {r['name']} の宣言幅 {cw[k]} ≠ {want}")
        mins = [min(q[2] - q[0], q[3] - q[1]) for q in r["rects"]]
        if min(mins) < want - 1:
            R.append(f"{r['floor']} {r['name']} の幅 {min(mins)} < {want:,}")
        if not on:
            for q in r["rects"]:
                if (r["floor"], r["name"], tuple(q)) in bay:
                    continue
                if min(q[2] - q[0], q[3] - q[1]) != CW:
                    R.append(f"{r['floor']} {r['name']} の幅 {min(q[2] - q[0], q[3] - q[1])} ≠ 1,000（縮減の対象）")
    return R


def path_rooms(p):
    """1F: 玄関ホール → 階段 の最短経路（中間は role circ の室だけ）。戻り値: 中間の室名のリスト（経路順）。"""
    circ = {r["name"] for r in p.rooms if r["floor"] == "1F" and r["role"] == "circ"}
    adj = collections.defaultdict(set)
    for f, A, B in [(d[0], d[1], d[2]) for d in p.doors] + [(x[0], x[1], x[2]) for x in getattr(p, "open_links", [])]:
        if f == "1F":
            adj[A].add(B)
            adj[B].add(A)
    start, goal = "玄関ホール", "階段"
    prev, q = {start: None}, collections.deque([start])
    while q:
        u = q.popleft()
        if u == goal:
            break
        for v in sorted(adj[u]):
            if v in prev:
                continue
            if v != goal and v not in circ:
                continue
            prev[v] = u
            q.append(v)
    if goal not in prev:
        return None
    out, u = [], prev[goal]
    while u and u != start:
        out.append(u)
        u = prev[u]
    return out[::-1]


def master_check(p):
    beds = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "bed"]
    if len(beds) != 1 or beds[0]["name"] != "主寝室":
        return [f"1F の寝室が 主寝室 1 室でない {[r['name'] for r in beds]}"]
    a = p.area(beds[0])
    if not (MASTER[0] - 1e-6 <= a <= MASTER[1] + 1e-6):
        return [f"1F 主寝室 {a:.2f} が {MASTER[0]:.2f}〜{MASTER[1]:.2f}（6.0 畳）の外"]
    return []


def walk1f(p):
    e = getattr(p, "entrance", None)
    st = getattr(p, "stair_entry", None)
    if not e or not st:
        return None
    x = (e["u0"] + e["u1"]) / 2
    y = e["wall"]["c"] + 100
    return abs(x - st[0]) + abs(y - st[1])


def check(p, floor_lim=True):
    """model57.check（model53＋ジム搬入）から 1F 寝室 2 室・廊下 1,100 の判定を外し、v5.8・v5.9 の判定を足す。"""
    with gym17():
        R, m = G.check(p, floor_lim)
    R = [r for r in R if not _drop(r)]
    R += master_check(p)
    R += corridor_check(p)
    pr = path_rooms(p)
    m["path1f"] = pr
    if pr is None:
        R.append("1F 玄関ホール → 階段 の経路がない")
    elif set(pr) != set(getattr(p, "path1f", [])):
        R.append(f"玄関→階段の経路 {pr} ≠ 宣言 {getattr(p, 'path1f', [])}")
    m["walk1F"] = walk1f(p)
    nb = len([r for r in p.rooms if r["role"] == "bed"])
    m["beds"] = nb
    if nb != 5:
        R.append(f"寝室の数 {nb} ≠ 5（主寝室＋2F 居室 4）")
    for i, w1 in enumerate(p.windows):
        for w2 in p.windows[i + 1:]:
            if w1["floor"] == w2["floor"] and w1["room"] == w2["room"] and w1["side"] == w2["side"] and min(w1["u1"], w2["u1"]) - max(w1["u0"], w2["u0"]) > -100:
                R.append(f"{w1['floor']} {w1['room']} の窓 {w1['label']}・{w2['label']} が重なる（間 <100）")
    gs = [r for r in p.rooms if r["floor"] == "1F" and ("ジム" in r["name"]) and r["role"] != "gym"]
    gd = [d for d in p.doors if d[0] == "1F" and "ジム" in (d[1], d[2]) and "未割当" in (d[1] + d[2])]
    if gs or gd:
        R.append(f"ジム付随の収納がある {[r['name'] for r in gs]} {len(gd)}")
    m["cor_len"] = {k: v for k, v in getattr(p, "cw", {}).items()}
    return R, m


def surplus(p, unit=25.0):
    return M.surplus(p, unit)
