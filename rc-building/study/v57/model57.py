#!/usr/bin/env python3
"""【v5.7 スタディ（本番は v5.6）】蓄電室を持たない間取りの共通モデル（spec_v57study §2）。

model53（v5.3）の幾何・構造・外皮の式をそのまま使い、次を v5.7 用に差し替える。
  - 蓄電室の要件・判定を持たない（families53.BATTERY は常に False。REQ に battery なし）
  - 費用は v5.6 本番の系統（OB-1 42kWh 850・光熱 11.8・交換積立 660/18 年）のまま、延床・建築面積・外寸を差し替える
  - 敷地は A-W・A-S に加え v5.6 標準仮定敷地 S0（外装面から 西・北・東 2m／南 12m）。S0 の外構は
    塀の延長を外形の差で補正（83.83 + 2ΔLx + 2ΔLy）、アプローチは玄関ドアの位置で再計算、他（カーポート・門・ゴミ庫・土間・設備・管）は v5.6 と同じ
  - 防火設備（延焼のおそれのある部分のガラス）は案の窓から数える（v5.6 は layout_v55.WINDOWS）
  - 追加の判定: ジムの搬入（玄関ホールから扉 1 枚、または幅 1,100 以上の廊下 1 本を介して W1,200 の扉）
座標は v5.2〜v5.6 と同じ建物座標 mm（X1・Y1 壁芯交点が原点、x=東・y=北）。
"""
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace

REPO = os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2]))
os.environ["RC_REPO"] = REPO
for _p in (os.path.join(REPO, "study", "v53"), os.path.join(REPO, "src"), os.path.join(REPO, "finance")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402

from contextlib import contextmanager  # noqa: E402


@contextmanager
def nobattery():
    """families53.BATTERY を一時的に False にする（v5.7 は常に蓄電室なし）。モジュールの大域状態は戻す（同じ pytest 実行の test_v53_study を壊さない）。"""
    prev, F.BATTERY = F.BATTERY, False
    try:
        yield
    finally:
        F.BATTERY = prev

V56 = dict(X=14100, Y=13650, floor=384.93, foot=206.82, env=779.0, ua=0.2474,
           XW=32441, XS=32579, X0=35792, site0=523.12, siteW=464.20, siteS=467.35)
LIM = dict(axis=0.10, floor=0.10, notch=0.10)
FLOOR_MIN = V56["floor"] * (1 - LIM["floor"])      # 346.44
FENCE_V56, LX_V56, LY_V56 = 83.83, 18.59, 28.14
APPROACH_V56 = dict(x_gate=1300, y_turn=-3745, run_y=6900, tail=600, width=1200)


def check(p, floor_lim=True):
    """model53.check（蓄電室なし）＋ v5.7 の追加判定。floor_lim=False で延床 ±10% を外す（形の下限の記録用）。"""
    keep = dict(M.LIM)
    if not floor_lim:
        M.LIM["floor"] = 10.0
    try:
        with nobattery():
            R, m = M.check(p)
    finally:
        M.LIM.clear()
        M.LIM.update(keep)
    R = list(R) + gym_access(p, m)
    return R, m


def gym_access(p, m):
    """玄関ホール（または接続部の廊下）→ ジムの扉が W1,200 以上で、ホールから扉 1 枚か廊下 1 本を介すこと。"""
    hall = {"玄関ホール", getattr(p, "hall_conn", "玄関ホール")}
    gd = [d for d in p.doors if d[0] == "1F" and "ジム" in (d[1], d[2])]
    ok, hops = False, None
    for d in gd:
        other = d[2] if d[1] == "ジム" else d[1]
        if d[3] < 1200:
            continue
        if other in hall:
            ok, hops = True, 0
            break
        links = [(x[1], x[2]) for x in p.doors if x[0] == "1F"] + [(x[1], x[2]) for x in getattr(p, "open_links", []) if x[0] == "1F"]
        if any((a in hall and b == other) or (b in hall and a == other) for a, b in links):
            ok, hops = True, 1
    m["gym_hops"] = hops
    return [] if ok else ["ジムの搬入（玄関ホールから W1,200 の扉、または廊下 1 本）がない"]


# ================================================================== 費用（v5.6 の系統、A-W・A-S・S0）
def face_glass(p):
    out = {}
    for w in p.windows:
        k = (w["floor"], w["side"])
        out[k] = out.get(k, 0.0) + w["w"] * w["h"] / 1e6
    return out


def approach_len(p):
    """人用門扉 (1,300, −10,645) → 西の帯を北へ y −3,745 → 東へ玄関ドアの中心 → 北へ 600（ポーチ）。v5.6 は 13.85m。
    玄関ドアが欠き込みの奥にあるときは欠き込みの奥行を足す。"""
    e = getattr(p, "entrance", None)
    xe = (e["u0"] + e["u1"]) / 2 if e else 7650
    yd = e["wall"]["c"] if e else 0
    a = APPROACH_V56
    return (a["run_y"] + abs(xe - a["x_gate"]) + a["tail"] + max(0, yd)) / 1000.0


def cost(p, floor=None, foot=None, dims=None, keys=("A-W", "A-S", "S0")):
    """finance/land_option.totals('中','中', key) を延床・建築面積・外寸・窓・S0 の外構で差し替えて計算（万円）。蓄電系統は v5.6 のまま。"""
    import land_option as L
    floor = floor if floor is not None else M.floor_area(p)
    foot = foot if foot is not None else M.building_area(p)
    dims = dims if dims is not None else M.outer_dims(p)
    keep = {k: getattr(L, k) for k in ("FLOOR_V52", "FOOT_V52", "FLOOR_V61", "FOOT_V61", "S_FLOOR", "S_FOOT", "REPAIR", "INSURANCE", "HOUSE_EVAL",
                                       "building_dims", "face_glass", "outer_s0")}
    orig_outer = L.outer_s0
    fg = face_glass(p) if getattr(p, "windows", None) is not None else None
    ap_len = approach_len(p)

    def outer_s0(bcase):
        it, tot, q = orig_outer(bcase)
        i, U = L._i(bcase), L.OUTER_UNIT
        lx, ly = dims[0] + 4.0, dims[1] + 14.0
        fence = FENCE_V56 + 2 * (lx - LX_V56) + 2 * (ly - LY_V56)
        it2, out = {}, 0
        for k, v in it.items():
            if k.startswith("RC 塀"):
                k, v = "RC 塀 H2.2（%.1fm）" % fence, round(U["fence_per_m"][i] * fence)
            elif k.startswith("土間"):      # v6.1: 本番の土間は 55.0m²ちょうど（v5.6 は 54.9999999988 で 71.5 が 71 に丸まった）。スタディの数値を変えないため v5.6 の値を固定
                k, v = "土間コンクリート（55.0m²）", round(U["dotcon_per_m2"][i] * 54.999999998801)
            elif k.startswith("アプローチ"):
                a2 = ap_len * APPROACH_V56["width"] / 1000
                k, v = "アプローチ（%.1fm²）" % a2, round(U["approach_per_m2"][i] * a2)
            it2[k] = v
            out += v
        q = dict(q, fence_m=fence, approach_m2=ap_len * 1.2)
        return it2, out, q
    try:
        L.FLOOR_V52, L.FOOT_V52 = floor, foot
        L.FLOOR_V61, L.FOOT_V61 = floor, foot      # v6.1: land_option は FLOOR_V61・FOOT_V61 を読む
        L.S_FLOOR, L.S_FOOT = floor / L.FLOOR_OLD, foot / L.FOOT_OLD
        L.REPAIR = 164.4 * L.S_FLOOR
        L.INSURANCE = 25 + 10 * (floor - 300) / (L.FLOOR_OLD - 300)
        L.HOUSE_EVAL = tuple(int(round(v * floor / 384.93, -2)) for v in (6700, 8000, 9500))
        L.building_dims = lambda: dims
        L.face_glass = (lambda: fg) if fg is not None else M.face_glass_v56      # v6.1: 窓を持たない案は v5.6 の窓（history json）で防火設備を数える
        L.outer_s0 = outer_s0
        out = {}
        for key in keys:
            t = L.totals("中", "中", key)
            out[key] = dict(site=t["敷地面積"], build=t["建物"], land=t["土地"], X=t["X"], total30=t["総額30"],
                            work=t["建物内訳"]["建築工事費"], outer=t["建物内訳"]["外構"], fire=t["建物内訳"]["防火設備"])
        return out
    finally:
        for k, v in keep.items():
            setattr(L, k, v)


def surplus(p, unit=25.0):
    return M.surplus(p, unit)


# ================================================================== 基準（v5.6 本番。v6.1 で本番は layout_v61 になったので docs/history/layout_v56.json から読む）
def gen_v56():
    """v5.6 本番の間取り（蓄電室なし）を Pat にする（校正用）。v6.1 で src/layout_v55.py は layout_v61.py（W1）になったため docs/history/layout_v56.json から読む。"""
    import json
    from types import SimpleNamespace
    hist = json.load(open(os.path.join(os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2])), "docs", "history", "layout_v56.json"), encoding="utf-8"))
    LV = SimpleNamespace(**hist["layout_v55"])
    LV.ROOMS = [(n, f, tuple(r), hb, k) for n, f, r, hb, k in LV.ROOMS]
    LV.OPENINGS = [tuple(o) for o in hist["rc_openings"]]
    LV.WINDOWS = [tuple(w) for w in hist["windows"]]
    LV.MECH_EQUIP = [tuple(e) for e in hist["mech_equip"]]
    p = M.Pat("V56", dict(W=LV.GRID_X[0], C=LV.GRID_X[1], E=LV.GRID_X[2], D=LV.D), "v5.6（本番）")
    W, D = LV.W, LV.D
    p.outline = {"1F": [(0, 0, W, D)], "2F": [(0, 0, W, D)]}
    gx, gy = LV.GX, LV.GY
    for x in gx[1:3]:
        p.lines.append(("y", x, 0, D, ("1F", "2F")))
    for y in gy[1:3]:
        p.lines.append(("x", y, 0, W, ("1F", "2F")))
    role = {"リビング・ダイニング": "ldk", "キッチン": "ldk", "洗面・脱衣": "wash", "浴室": "bath", "ランドリー": "laundry",
            "玄関ホール": "hall", "PS・DS": "ps", "トイレ（手洗い付）": "toilet", "ジム": "gym", "階段": "stair",
            "主寝室": "bed", "居室1": "bed", "居室A": "bed", "居室B": "bed", "居室C": "bed", "居室D": "bed", "図書室": "lib",
            "シアター": "theater", "前室（音響ロック）": "ante", "機械室": "mech", "機材収納（シアター）": "av"}
    seen = {}
    for name, f, rect, hab, kind in LV.ROOMS:
        seen.setdefault((f, name), []).append(tuple(rect))
    for (f, name), rects in seen.items():
        rl = role.get(name, "spare" if "未割当" in name else "aux")
        if name.startswith("廊下") or name.startswith("ホール（"):
            rl = "circ"
        hab = name in ("リビング・ダイニング", "キッチン", "主寝室", "居室1", "居室A", "居室B", "居室C", "居室D", "図書室", "ジム")
        p.add(name, f, rects, rl, hab)
    wall = {"S": ("x", 0), "N": ("x", D), "W": ("y", 0), "E": ("y", W), "X2": ("y", gx[1]), "X3": ("y", gx[2]),
            "Y2": ("x", gy[1]), "Y3": ("x", gy[2])}
    for f, wn, u0, u1, h, label in LV.OPENINGS:
        ax, c = wall[wn]
        p.rc_open.append((f, ax, c, u0, u1, h, label))
    p.win_explicit = [(f, s, u0, u1, h, sill, ("AW-LS" if "LDK・南" in lab else "AW-LW" if "LDK・西" in lab else lab))
                      for f, s, u0, u1, sill, h, lab in LV.WINDOWS]
    p.mech_equipment = [(tuple(e[2]), e[4], e[5]) for e in LV.MECH_EQUIP]
    return p
