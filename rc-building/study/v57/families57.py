#!/usr/bin/env python3
"""【v5.7 スタディ（本番は v5.6）】蓄電室を持たない間取りの族（spec_v57study §2.2）。外形は 1F・2F 同一の矩形（N4 のみ参考の凹）。

  R1  3 列 2 段（v5.3 F1 の東列から蓄電室を除いたもの）。西列 LDK 一体｜中央列 玄関・コア・居室1｜東列 ジム／シアター（南）・階段・主寝室／居室C（北）
  R2  R1 のシアターを縦長に（v5.3 F3 の蓄電室なし）
  R3  階段中央（新規）。中央列に階段とコア（トイレ・PS）を集め、東列の北段に寝室 2 室（1F 主寝室＋居室1、2F 居室C＋居室D）を収納を挟んで並べる
  N4  参考: R1 ＋ 南面中央の欠き込み（v5.3 F4 の蓄電室なし。凹形のため本案にはしない）
部品は study/v53/families53.py の関数（BATTERY=False）をそのまま使う。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model57 import nobattery  # noqa: E402
import families53 as F  # noqa: E402
from model53 import Pat, REQ, TOL  # noqa: E402

C25, R25 = F.C25, F.R25
PARAMS = ("W", "C", "E", "D", "notch")
_D = range(11600 if "--relax" in sys.argv else 12250, 15051, 50)   # --relax（参考枠 ±15%）は 11,600 から
RANGES = {
    "R1": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4600, 6401, 100), D=_D),
    "R2": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(5600, 6601, 100), D=_D),
    "R3": dict(W=range(4800, 6001, 100), C=range(3800, 4201, 100), E=range(5000, 6801, 100), D=_D),
    "N4": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4800, 6401, 100), D=_D, notch=range(900, 1501, 100)),
}


def _fix_aw15(p):
    """v5.3 の F1 生成器は AW-15（ジム東面 1,400）を蓄電室の下に置く前提の位置にしており、蓄電室なしでは AW-11 と重なる。
    v5.7 ではジムの東面の北端から 150 離した位置（中心 = ジムの北端 − 850）に移す。"""
    if p.rej:
        return p
    g = next((r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym"), None)
    if g is None:
        return p
    y1 = max(q[3] for q in g["rects"])
    p.win = [w[:7] + (y1 - 850,) if w[6] == "AW-15" else w for w in p.win]
    return p


def gen_R1(W, C, E, D):
    """3 列 2 段・矩形（v5.3 F1 の蓄電室なし）"""
    p = F.gen_F1(W, C, E, D, True, theater="H", fam="R1")
    p.family = "R1"
    return _fix_aw15(p)


def gen_R2(W, C, E, D):
    """3 列 2 段・シアター縦長・矩形（v5.3 F3 の蓄電室なし）"""
    p = F.gen_F1(W, C, E, D, True, theater="V", fam="R2")
    p.family = "R2"
    return _fix_aw15(p)


def gen_N4(W, C, E, D, notch):
    """参考: 3 列 2 段＋南面中央の欠き込み（v5.3 F4 の蓄電室なし・凹形）"""
    p = F.gen_F1(W, C, E, D, True, theater="H", notch=notch, fam="N4")
    p.family = "N4"
    return _fix_aw15(p)


# ================================================================== R3（階段中央）
def two_bed_block(p, f, x0, x1, y0, y1, west, east, key):
    """東列の北段: 廊下（東）1,100（南）＋寝室 2 室（西端・東端、同じ幅）＋間の収納（≧600、両寝室の緩衝）。"""
    sfx = "" if f == "1F" else "（2F）"
    dB = y1 - (y0 + 1200)
    lo, hi = REQ[key]
    tgt = 8.10 if key == "bed1F" else 9.30
    Ei = x1 - x0
    best = None
    for w in range(2100 if key == "bed1F" else 2400, Ei, 50):
        ar = w * dB / 1e6
        if lo <= ar <= hi and Ei - 2 * w - 200 >= 600 and (best is None or abs(ar - tgt) < abs(best[1] - tgt) - 1e-9):
            best = (w, ar)
    if not best:
        p.rej.append(f"{f} 東列北の寝室 2 室（{Ei}×{dB}）が入らない")
        return False
    w = best[0]
    cname = f"廊下（東）{sfx}"
    p.add(cname, f, (x0, y0, x1, y0 + 1100), "circ")
    p.add(west, f, (x0, y0 + 1200, x0 + w, y1), "bed", True)
    p.add(east, f, (x1 - w, y0 + 1200, x1, y1), "bed", True)
    sto = f"収納（{west}・{east}）"
    p.add(sto, f, (x0 + w + 100, y0 + 1200, x1 - w - 100, y1), "aux")
    p.doors += [(f, cname, west, 800, 2000, "D-50"), (f, cname, east, 800, 2000, "D-50"),
                (f, east, sto, 800, 2000, "引戸")]
    p.win += [(f, west, "N", 1600, 1100, 800, "AW"), (f, east, "N", 1600, 1100, 800, "AW")]
    return True


def center_stair_block(p, f, x0, x1, y0, y1):
    """中央列の中段（yC1〜Y3）: 階段（西、2,500×(3,450〜3,950)、上下同位置）＋廊下（中央）（東＝X3 側、幅 ≧1,100）。
    区画の奥行が 3,950 を超える分（≧700）は階段の北に 収納（階段北）。"""
    sfx = "" if f == "1F" else "（2F）"
    Ci, Mc = x1 - x0, y1 - y0
    if Ci < 2500 + 1100:
        p.rej.append(f"中央列の内法 {Ci} < 3,600（階段＋廊下）")
        return False
    if Mc < 3450:
        p.rej.append(f"中央列の階段区画の奥行 {Mc} < 3,450")
        return False
    sl, sto = Mc, None
    if Mc > 3950:
        sl = 3950
        if Mc - 3950 - 100 < 600:
            sl = Mc - 700
            if sl < 3450:
                p.rej.append("中央列の階段区画の余り（<600）")
                return False
        sto = (x0, y0 + sl + 100, x0 + 2500, y1)
    st = (x0, y0, x0 + 2500, y0 + sl)
    cor = f"廊下（中央）{sfx}"
    p.add("階段", f, st, "stair")
    p.add(cor, f, (x0 + 2500, y0, x1, y1), "circ")
    F._link(p, f, cor, "階段")
    p.stair_entry = (x0 + 2500, y0 + 600)
    if sto:
        p.add(f"収納（階段北）{sfx}", f, sto, "aux")
        p.doors.append((f, cor, f"収納（階段北）{sfx}", 600, 2000, ""))
    return True


def center_north_block(p, f, x0, x1, y0, y1):
    """中央列の北段: 廊下（北）1,100（南、X2・X3 の両側へ抜ける）＋トイレ（西）＋PS・DS（トイレの東）＋収納（東＝東列の寝室側の緩衝）。"""
    sfx = "" if f == "1F" else "（2F）"
    Ci = x1 - x0
    tw, td = F.toilet_dims(Ci)
    tw = 1400
    td = C25(3.57e6 / tw)
    dN = y1 - (y0 + 1200)
    if dN < max(td, 1875):
        p.rej.append(f"中央列北の奥行 {dN} < トイレ {td}")
        return False
    xs = x0 + tw + 100
    if x1 - (xs + 800 + 100) < 600:
        p.rej.append("中央列北の収納（緩衝）< 600")
        return False
    cor = f"廊下（北）{sfx}"
    yb = y0 + 1200
    p.add(cor, f, (x0, y0, x1, y0 + 1100), "circ")
    p.add("トイレ（手洗い付）", f, (x0, yb, x0 + tw, yb + td), "toilet")
    p.add("PS・DS", f, (xs, yb, xs + 800, yb + 1875), "ps")
    p.add(f"収納（中央北）{sfx}", f, (xs + 900, yb, x1, y1), "aux")
    p.doors += [(f, cor, "トイレ（手洗い付）", 800, 2000, "D-45"), (f, cor, "PS・DS", 600, 2000, "点検扉"),
                (f, cor, f"収納（中央北）{sfx}", 700, 2000, "")]
    if y1 - (yb + td + 100) >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (x0, yb + td + 100, x0 + tw, y1), "aux")
        F._link(p, f, f"収納（トイレ北）{sfx}", "トイレ（手洗い付）")
    if y1 - (yb + 1875 + 100) >= 500:
        p.add(f"収納（PS 北）{sfx}", f, (xs, yb + 1975, xs + 800, y1), "aux")
        F._link(p, f, f"収納（PS 北）{sfx}", f"収納（中央北）{sfx}")
    return True


def theater_r3(p, x0, x1, y0, y1):
    """東列南の 2F シアター区画（横長）。前室の帯が 3,125（前室 1,600×3,125＝5.0m²）を超えるときは、南の外壁側に
    未割当（2F 南東）（奥行 ≧600）を取ってシアターを北へ寄せる（前室は廊下（東）に接したまま）。"""
    wt = x1 - x0 - 500
    dt = C25(22.45e6 / wt)
    over = (y1 - y0) - dt - 100 - 3125
    if over > 0:
        s = over - 100
        if s < 600:
            s = 600
        if (y1 - y0 - s - 100) - dt - 100 < 1500:
            p.rej.append("2F 東列南（シアター＋前室）の奥行の調整ができない")
            return False
        p.add("未割当（2F 南東）", "2F", (x0, y0, x1, y0 + s), "spare")
        y0 = y0 + s + 100
    return F.theater_cell(p, x0, x1, y0, y1, "H", "N")


def gen_R3(W, C, E, D):
    """階段中央・東列北に寝室 2 室・矩形（新規）"""
    p = Pat("R3", dict(W=W, C=C, E=E, D=D), "")
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    L = F.ldk_depth(Wi, True)
    G = F.gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 32.40 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    dA = C25(REQ["bed2F"][0] * 1e6 / Ci)
    s_need = max(2050 + C25((6.48 - TOL) * 1e6 / Ci), dA + 100 + 1100)
    yC1 = 100 + s_need + 100
    Y3 = 100 + max(L, G, yC1 + 100 + 3450 - 100) + 100
    N = D - Y3 - 200
    if N < 1200 + 3400:
        p.rej.append(f"北の行の奥行 {N} < 4,600（Y3={Y3}、D={D}）")
        return p
    p.outline = {f: [(0, 0, X, D)] for f in ("1F", "2F")}
    fl = ("1F", "2F")
    p.lines += [("y", X2, 0, D, fl), ("y", X3, 0, D, fl), ("x", Y3, 0, X, fl), ("x", yC1, X2, X3, fl)]
    p.grid = dict(X=[0, X2, X3, X], Y3=Y3, yC1=yC1)
    cw = max(1100, Ci - 2500)
    # ---- 1F
    if not F.ldk_west(p, xw0, xw1, Y3 - 100, True):
        return p
    if not F.wet_block(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if F.genkan_block(p, xc0, xc1, 100, yC1 - 100, (xc1 - cw, xc1)) is None:
        return p
    if not center_stair_block(p, "1F", xc0, xc1, yC1 + 100, Y3 - 100):
        return p
    if not center_north_block(p, "1F", xc0, xc1, Y3 + 100, D - 100):
        return p
    if not F.gym_cell(p, xe0, xe1, 100, Y3 - 100, G, "S"):
        return p
    if not two_bed_block(p, "1F", xe0, xe1, Y3 + 100, D - 100, "居室1", "主寝室", "bed1F"):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", "玄関ホール", "ジム", 1200, 2300, "Ts-45（搬入兼用）"),
                ("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"),
                ("1F", "廊下（中央）", "廊下（北）", 1100, 2200, ""), ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"),
                ("1F", "廊下（北）", "廊下（東）", 1100, 2200, "")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "S", 2000, 650, 2000, "AW-13")]
    # ---- 2F
    if not F.west_2f(p, xw0, xw1, Y3 - 100, yC1 - 1200, yC1 - 100):
        return p
    if not F.west_n_2f(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if not F.bed_a(p, xc0, xc1, 100, yC1 - 1300):
        return p
    p.add("ホール（2F）", "2F", (xc0, yC1 - 1200, xc1, yC1 - 100), "circ")
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", 1100, 2200, "")]
    if not center_stair_block(p, "2F", xc0, xc1, yC1 + 100, Y3 - 100):
        return p
    if not center_north_block(p, "2F", xc0, xc1, Y3 + 100, D - 100):
        return p
    p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", 1100, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", 1100, 2200, ""),
                ("2F", "廊下（北）（2F）", "廊下（北西）", 1100, 2200, "")]
    if not theater_r3(p, xe0, xe1, 100, Y3 - 100):
        return p
    if not two_bed_block(p, "2F", xe0, xe1, Y3 + 100, D - 100, "居室D", "居室C", "bed2F"):
        return p
    p.doors += [("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40"), ("2F", "廊下（北）（2F）", "廊下（東）（2F）", 1100, 2200, "")]
    if F._has(p, "2F", "未割当（2F 東）"):
        p.doors.append(("2F", "廊下（東）（2F）", "未割当（2F 東）", 800, 2000, ""))
    if F._has(p, "2F", "未割当（2F 南東）"):
        p.doors.append(("2F", "シアター", "未割当（2F 南東）", 800, 2000, "（機材庫兼用）"))
    return p


def _nb(gen):
    def w(*a, **k):
        with nobattery():
            return gen(*a, **k)
    w.__doc__, w.__name__ = gen.__doc__, gen.__name__
    return w


FAMILIES = {k: _nb(v) for k, v in {"R1": gen_R1, "R2": gen_R2, "R3": gen_R3, "N4": gen_N4}.items()}
