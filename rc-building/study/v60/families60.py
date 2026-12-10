#!/usr/bin/env python3
"""【v6.0 スタディ（本番は v5.6）】東西幅の縮減（X 下限 v5.6 比 −15%）に向けた新しい族（試作・scratchpad）。

  E1  3 列 2 段・東列を細く（Ei 4,100〜）。2F シアターは東列の全幅（機材収納は前室の帯へ）＝縦長化。
      2F 居室C は西列北（居室B と並べる）へ。1F 水回りはランドリーを南の帯に回す（2F 居室の下に洗濯機を置かない）。
      階段は東列北（v5.9 T1 と同じ）、1F 主寝室・2F 居室D は中央列北。
  E2  E1 の階段を中央列の中段へ（v5.9 T3 と同じ階段中央）。1F 主寝室・2F 居室D は東列北（全幅）。
  H1  2.5 列: 中央列を半列（内法 2,500〜2,700）にし、玄関（土間・式台・ホール）・廊下・PS と階段（中央列北）だけを置く。
      トイレは東列北へ（1F 主寝室・2F 居室D の西隣、間 ≧300）。2F 居室C は西列北、シアターは東列全幅。
  H2  2.5 列: 中央列北に 1F 主寝室・2F 居室D（西に収納 ≧600 で ランドリー・2F 居室C から離す）、階段は東列北（トイレをその東隣）。
  HN  参考: H1 ＋ 南面中央（半列）の欠き込み（凹形、玄関ポーチを外形の内側へ）。
"""
import math
import os
import sys
from pathlib import Path

REPO = os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2]))
os.environ["RC_REPO"] = REPO
for _p in (os.path.join(REPO, "study", "v59"), os.path.join(REPO, "study", "v57"), os.path.join(REPO, "study", "v53")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import families59 as F9  # noqa: E402
from families59 import cor, bay, core_block, north_c_block, west_2f, _pick_w, _fix_aw15, KEYRANGE, TGT  # noqa: E402
from model59 import nobattery, gym17, MASTER, CW, CW_PATH  # noqa: E402
import families53 as F  # noqa: E402
from model53 import Pat, REQ, TOL  # noqa: E402

C25, R25 = F.C25, F.R25
PARAMS = ("W", "C", "E", "D", "notch")
_D = range(11600 if "--relaxy" in sys.argv else 12250, 15051, 50)
RANGES = {
    "E1": dict(W=range(5000, 6001, 100), C=range(3700, 4001, 100), E=range(4200, 5201, 100), D=_D),
    "E2": dict(W=range(5000, 6001, 100), C=range(3700, 4201, 100), E=range(4200, 5201, 100), D=_D),
    "H1": dict(W=range(5000, 6001, 100), C=range(2600, 3301, 100), E=range(4200, 5401, 100), D=_D),
    "H2": dict(W=range(5000, 6001, 100), C=range(2600, 3601, 100), E=range(4200, 5401, 100), D=_D),
    "HN": dict(W=range(5000, 6001, 100), C=range(2600, 3301, 100), E=range(4200, 5401, 100), D=_D, notch=range(900, 1501, 100)),
}


# ================================================================== 部品
def wet_rot(p, x0, x1, y0, y1):
    """1F 西列北の水回り（v6.0）: ランドリー（南の帯・全幅、Y3 側＝キッチンの北）、その北に 浴室（西）＋洗面・脱衣（東）。
    2F 居室B・居室C は 廊下（北西）1,000＋100 の北から始まるので、ランドリーの奥行は 1,100＋≦400（下の判定 ≦1.0m²）に収める。"""
    Wi, Nn = x1 - x0, y1 - y0
    best = None
    for dl in range(1300, 2201, 25):
        if not (7.0 <= Wi * dl / 1e6 <= 10.0):
            continue
        Hn = Nn - dl - 100
        for wb in range(1800, Wi - 1800 + 1, 50):
            for bd in range(1800, Hn + 1, 25):
                if abs(wb * bd / 1e6 - 8.10) > TOL:
                    continue
                ww = Wi - wb - 100
                store = Hn - bd - 100            # 浴室の南（ランドリーとの間）の収納
                if store != -100 and 0 < store + 100 < 700:
                    continue
                sd = Hn                          # 洗面はランドリーの北から北端まで（浴室の東）
                wa = ww * sd / 1e6
                if wa > 6.5 or wa < 4.5 or ww < 1300:
                    continue
                cand = (dl, abs(wb * bd / 1e6 - 8.10), abs(wb - 2800), wb, bd, sd)
                best = min(best, cand) if best else cand
        if best:
            break
    if not best:
        p.rej.append(f"水回り（ランドリー南帯、{Wi}×{Nn}）が入らない")
        return False
    dl, _, _, wb, bd, sd = best
    yl1 = y0 + dl
    Hn = Nn - dl - 100
    p.add("ランドリー", "1F", (x0, y0, x1, yl1), "laundry")
    p.add("浴室", "1F", (x0, y1 - bd, x0 + wb, y1), "bath")
    if Hn - bd - 100 >= 600:
        p.add("収納（脱衣）", "1F", (x0, yl1 + 100, x0 + wb, y1 - bd - 100), "aux")
    p.add("洗面・脱衣", "1F", (x0 + wb + 100, y1 - sd, x1, y1), "wash")
    p.doors += [("1F", "ランドリー", "洗面・脱衣", 800, 2000, "D-45 引戸"), ("1F", "洗面・脱衣", "浴室", 800, 2000, "UB 折戸"),
                ("1F", "LDK", "ランドリー", 900, 2000, "引戸（キッチン↔ランドリー）")]
    if F._has(p, "1F", "収納（脱衣）"):
        p.doors.append(("1F", "ランドリー", "収納（脱衣）", 800, 2000, ""))
    p.win.append(("1F", "ランドリー", "W", 900, 800, 1500, "AW-14"))
    p.win.append(("1F", "浴室", "N", 1200, 800, 1500, "AW-16 浴室"))
    return True


def west_n_2f_two(p, x0, x1, y0, y1, names=("居室B", "居室C")):
    """2F 西列北: 廊下（北西）1,000（南）＋居室B（西）・居室C（東）。2 室の間は ≧200（LGS 二重壁、寝室どうし >150）。
    広すぎる分は間の 収納（≧600）。"""
    W_ = x1 - x0
    dN = y1 - (y0 + CW + 100)
    lo, hi = REQ["bed2F"]
    best = None
    for w in range(2400, W_ // 2 + 1, 50):
        ar = w * dN / 1e6
        gap = W_ - 2 * w
        if lo - 1e-9 <= ar <= hi + 1e-9 and (gap == 200 or 200 <= gap - 0 and gap >= 800 or 200 <= gap < 800 and gap <= 300):
            cand = (abs(ar - 9.30), w)
            best = min(best, cand) if best else cand
    if not best:
        p.rej.append(f"2F 西列北の居室 2 室（{W_}×{dN}）が入らない")
        return False
    w = best[1]
    gap = W_ - 2 * w
    cor(p, "2F", "廊下（北西）", (x0, y0, x1, y0 + CW), CW)
    yb = y0 + CW + 100
    a, b = names
    p.add(a, "2F", (x0, yb, x0 + w, y1), "bed", True)
    p.add(b, "2F", (x1 - w, yb, x1, y1), "bed", True)
    p.doors += [("2F", "廊下（北西）", a, 800, 2000, "D-50"), ("2F", "廊下（北西）", b, 800, 2000, "D-50")]
    p.win += [("2F", a, "N", 1600, 1100, 800, "AW"), ("2F", b, "N", 1600, 1100, 800, "AW")]
    if gap >= 800:
        p.add(f"収納（{a}・{b}）", "2F", (x0 + w + 100, yb, x1 - w - 100, y1), "aux")
        p.doors.append(("2F", a, f"収納（{a}・{b}）", 600, 2000, "引戸"))
    else:
        p.notes.append(f"2F {a}↔{b} は LGS 遮音二重壁 {gap}")
    return True


def theater_full(p, x0, x1, y0, y1):
    """2F 東列南: シアターを東列の全幅（Ei×dt、縦長〜正方形、縦横比 ≦1.4、短辺 ≧4,000）。北の帯に 前室（X3 側）＋機材収納（東）。"""
    Ei, Se = x1 - x0, y1 - y0
    lo, hi = REQ["theater"]
    wt = Ei
    dt = C25(22.45e6 / wt)
    if not (lo <= wt * dt / 1e6 <= hi) or max(wt, dt) / min(wt, dt) > 1.4 or min(wt, dt) < 4000:
        p.rej.append(f"シアター（全幅）{wt}×{dt} が不適")
        return False
    rest = Se - dt - 100
    if rest < 1500:
        p.rej.append(f"シアター（全幅）の北に前室の奥行 {rest} < 1,500")
        return False
    wa = max(1600, int(math.ceil(3.6e6 / rest / 50) * 50))
    if not (3.5 <= wa * rest / 1e6 <= 5.0):
        p.rej.append(f"前室 {wa}×{rest} が 3.5〜5.0 の外")
        return False
    p.add("シアター", "2F", (x0, y0, x1, y0 + dt), "theater")
    p.add("前室（音響ロック）", "2F", (x0, y0 + dt + 100, x0 + wa, y1), "ante")
    p.doors.append(("2F", "前室（音響ロック）", "シアター", 1000, 2000, "Ts-50"))
    if Ei - wa - 100 >= 600:
        p.add("機材収納（シアター）", "2F", (x0 + wa + 100, y0 + dt + 100, x1, y1), "av")
        p.doors.append(("2F", "シアター", "機材収納（シアター）", 800, 2000, ""))
    p.notes.append(f"2F シアターは東列の全幅 {wt}×{dt}（機材収納は前室の東）")
    return True


def bed_a60(p, x0, x1, y0, y1):
    """2F 中央列南の居室A。東（X3 側）はシアターと RC 200 で接するので、居室A を X3 から ≧100 離す（LGS ふかし 100 か 収納 ≧600）。"""
    lo, hi = REQ["bed2F"]
    d = y1 - y0
    for w in range(x1 - x0 - 100, 2399, -50):
        rest = x1 - x0 - w
        if not (lo <= w * d / 1e6 <= hi):
            continue
        if rest == 100 or rest >= 700:
            p.add("居室A", "2F", (x0, y0, x0 + w, y1), "bed", True)
            if rest >= 700:
                p.add("収納（居室A）", "2F", (x0 + w + 100, y0, x1, y1), "aux")
                p.doors.append(("2F", "居室A", "収納（居室A）", 600, 2000, "引戸"))
            else:
                p.notes.append("2F 居室A の東は LGS ふかし 100（シアターと >250）")
            p.win.append(("2F", "居室A", "S", 1600, 1100, 800, "AW"))
            return True
    p.rej.append(f"2F 居室A（{x1 - x0}×{d}）が入らない")
    return False


def east_strip_n(p, f, x0, x1, y0, y1, entry):
    """東列北（E1・2F）: 階段の降り口の前の溜まり（1,100×2,500）＋階段（X3 側）＋東の帯（未割当（2F 北東））。"""
    Ei, Ne = x1 - x0, y1 - y0
    if Ne < 1100 + 3450:
        p.rej.append(f"東列の階段区画の奥行 {Ne} < 4,550")
        return False
    sl = min(Ne - 1100, 3950)
    extra = Ne - 1100 - sl - 100
    if 0 < extra + 100 and extra < 600 and Ne - 1100 > 3950:
        sl = 3950 - (600 - extra)
        if sl < 3450:
            p.rej.append("階段区画の余り（<600）")
            return False
        extra = Ne - 1100 - sl - 100
    cname = "廊下（東）（2F）"
    r1 = (x0, y0, x0 + 2500, y0 + 1100)
    cor(p, f, cname, r1, CW)
    bay(p, f, cname, r1)
    p.add("階段", f, (x0, y0 + 1100, x0 + 2500, y0 + 1100 + sl), "stair")
    F._link(p, f, cname, "階段")
    if extra >= 600:
        p.add("収納（階段奥）（2F）", f, (x0, y0 + 1100 + sl + 100, x0 + 2500, y1), "aux")
        F._link(p, f, "階段", "収納（階段奥）（2F）")
    if Ei - 2600 >= 600:
        p.add("未割当（2F 北東）", f, (x0 + 2600, y0, x1, y1), "spare")
        p.doors.append((f, cname, "未割当（2F 北東）", 800, 2000, ""))
        p.win.append((f, "未割当（2F 北東）", "E", 1600, 1100, 800, "AW"))
    return True


def gym_cell60(p, x0, x1, y0, y1, gd, X3, X):
    """1F 東列南（v6.0）: ジム Ei×gd（17 畳、南）。区画の余り Dc−gd−200 ≧600 は ジムの北に RC 壁（1F のみ、X 方向の壁量・偏心の補い）を立て
    未割当（1F 東）（扉は 廊下（東）から Y3 の RC を抜く。ジムからは入らない）。<600 は LGS ふかし。"""
    Dc = y1 - y0
    if gd > Dc:
        p.rej.append(f"ジム {gd} が区画 {Dc} を超える")
        return False
    p.add("ジム", "1F", (x0, y0, x1, y0 + gd), "gym", True)
    rest_d = Dc - gd - 200
    if rest_d >= 600:
        p.lines.append(("x", y0 + gd + 100, X3, X, ("1F",)))
        p.add("未割当（1F 東）", "1F", (x0, y0 + gd + 200, x1, y1), "spare")
        p.doors.append(("1F", "廊下（東）", "未割当（1F 東）", 800, 2000, "（ジムからは入らない）"))
        p.notes.append(f"1F ジムの北に RC 壁（1F のみ、y={y0 + gd + 100}）")
    elif Dc > gd:
        p.notes.append(f"1F ジムの余り {Dc - gd} は LGS ふかし（ジムの収納は設けない）")
    p.battery_outer = None
    return True


def center_north_m(p, f, x0, x1, y0, y1):
    """中央列北（E2、families59.center_north_block の東西反転）: 廊下（北）1,000（南）＋トイレ（東＝X3 側）＋PS・DS＋収納（西＝X2 側、
    2F 居室C との緩衝）。トイレ・PS は上下同位置。"""
    sfx = "" if f == "1F" else "（2F）"
    tw = 1400
    td = C25(3.57e6 / tw)
    yb = y0 + CW + 100
    if y1 - yb < max(td, 1875):
        p.rej.append(f"中央列北の奥行 {y1 - yb} < トイレ {td}")
        return False
    xt = x1 - tw
    xs = xt - 100 - 800
    if xs - 100 - x0 < 600:
        p.rej.append("中央列北の収納（緩衝）< 600")
        return False
    cname = f"廊下（北）{sfx}"
    cor(p, f, cname, (x0, y0, x1, y0 + CW), CW)
    p.add("トイレ（手洗い付）", f, (xt, yb, x1, yb + td), "toilet")
    p.add("PS・DS", f, (xs, yb, xs + 800, yb + 1875), "ps")
    p.add(f"収納（中央北）{sfx}", f, (x0, yb, xs - 100, y1), "aux")
    p.doors += [(f, cname, "トイレ（手洗い付）", 800, 2000, "D-45"), (f, cname, "PS・DS", 600, 2000, "点検扉"),
                (f, cname, f"収納（中央北）{sfx}", 700, 2000, "")]
    if y1 - (yb + td + 100) >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (xt, yb + td + 100, x1, y1), "aux")
        F._link(p, f, f"収納（トイレ北）{sfx}", "トイレ（手洗い付）")
    if y1 - (yb + 1875 + 100) >= 500:
        p.add(f"収納（PS 北）{sfx}", f, (xs, yb + 1975, xs + 800, y1), "aux")
        F._link(p, f, f"収納（PS 北）{sfx}", f"収納（中央北）{sfx}")
    return True


# ================================================================== E1（3 列・東列縮小）
def gen_E(W, C, E, D, fam="E1", stair="E"):
    p = Pat(fam, dict(W=W, C=C, E=E, D=D, stair=stair), "")
    p.cw, p.path1f, p.bay = {}, [], set()
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    L = F.ldk_depth(Wi, True)
    G = F.gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 27.54 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    dt = C25(22.45e6 / Ei)
    dA = C25(REQ["bed2F"][0] * 1e6 / (Ci - 100))
    s_need = max(2050 + C25((6.48 - TOL) * 1e6 / Ci), dA + 100 + CW)
    yC1 = 100 + s_need + 100
    mid_need = (F.core_depth(Ci) if stair == "E" else 3450)
    Y3 = 100 + max(L, G, dt + 100 + 1500, yC1 + 100 + mid_need - 100) + 100
    N = D - Y3 - 200
    if N < 4550:
        p.rej.append(f"北の行の奥行 {N} < 4,550（Y3={Y3}、D={D}）")
        return p
    p.outline = {f: [(0, 0, X, D)] for f in ("1F", "2F")}
    fl = ("1F", "2F")
    p.lines += [("y", X2, 0, D, fl), ("y", X3, 0, D, fl), ("x", Y3, 0, X, fl), ("x", yC1, X2, X3, fl)]
    p.grid = dict(X=[0, X2, X3, X], Y3=Y3, yC1=yC1)
    # ---- 1F
    if not F.ldk_west(p, xw0, xw1, Y3 - 100, True):
        return p
    if not wet_rot(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if stair == "E":
        cx = (xc0 + 900, xc0 + 2000)
    else:
        cx = (xc1 - (Ci - 2500), xc1)
    if F.genkan_block(p, xc0, xc1, 100, yC1 - 100, cx) is None:
        return p
    if getattr(p, "hall_conn", None):
        p.cw[("1F", p.hall_conn)] = CW_PATH
        p.path1f.append(p.hall_conn)
    if not gym_cell60(p, xe0, xe1, 100, Y3 - 100, G, X3, X):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", "玄関ホール", "ジム", 1200, 2300, "Ts-45（搬入兼用）")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "S", 2000, 650, 2000, "AW-13"),
              ("1F", "ジム", "E", 1400, 650, 2000, "AW-15", 100 + G - 2100 - 900)]
    if stair == "E":
        if not core_block(p, "1F", xc0, xc1, yC1 + 100, Y3 - 100, CW_PATH):
            return p
        if not north_c_block(p, "1F", xc0, xc1, Y3 + 100, D - 100, CW_PATH, "主寝室", "master", path=True):
            return p
        if not F9.stair_east_block(p, "1F", xe0, xe1, Y3 + 100, D - 100, None, "master"):
            return p
        p.doors += [("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"), ("1F", "廊下（中央）", "廊下（北）", 1100, 2200, ""),
                    ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"), ("1F", "廊下（北）", "廊下（東）", 1100, 2200, "")]
    else:
        if not F9.center_stair_block(p, "1F", xc0, xc1, yC1 + 100, Y3 - 100):
            return p
        if not center_north_m(p, "1F", xc0, xc1, Y3 + 100, D - 100):
            return p
        if not east_bed_n(p, "1F", xe0, xe1, Y3 + 100, D - 100, "主寝室", "master"):
            return p
        p.doors += [("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"), ("1F", "廊下（中央）", "廊下（北）", CW, 2200, ""),
                    ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"), ("1F", "廊下（北）", "廊下（東）", CW, 2200, "")]
    # ---- 2F
    yh0, yh1 = yC1 - 100 - CW, yC1 - 100
    if not west_2f(p, xw0, xw1, Y3 - 100, yh0, yh1):
        return p
    if not west_n_2f_two(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if not bed_a60(p, xc0, xc1, 100, yh0 - 100):
        return p
    cor(p, "2F", "ホール（2F）", (xc0, yh0, xc1, yh1), CW)
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", CW, 2200, "")]
    if stair == "E":
        if not core_block(p, "2F", xc0, xc1, yC1 + 100, Y3 - 100, CW):
            return p
        p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", CW, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", CW, 2200, "")]
        if not north_c_block(p, "2F", xc0, xc1, Y3 + 100, D - 100, CW, "居室D", "bed2F"):
            return p
        if not east_strip_n(p, "2F", xe0, xe1, Y3 + 100, D - 100, "bay"):
            return p
    else:
        if not F9.center_stair_block(p, "2F", xc0, xc1, yC1 + 100, Y3 - 100):
            return p
        if not center_north_m(p, "2F", xc0, xc1, Y3 + 100, D - 100):
            return p
        p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", CW, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", CW, 2200, "")]
        if not east_bed_n(p, "2F", xe0, xe1, Y3 + 100, D - 100, "居室D", "bed2F"):
            return p
    p.doors += [("2F", "廊下（北）（2F）", "廊下（北西）", CW, 2200, ""), ("2F", "廊下（北）（2F）", "廊下（東）（2F）", CW, 2200, ""),
                ("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40")]
    if not theater_full(p, xe0, xe1, 100, Y3 - 100):
        return p
    return _fix_aw15(p)


def east_bed_n(p, f, x0, x1, y0, y1, room, key):
    """東列北（E2）: 廊下（東）1,000（南）＋室（東端、幅 ≦Ei）＋西の 未割当／収納。"""
    sfx = "" if f == "1F" else "（2F）"
    cname = f"廊下（東）{sfx}"
    yb = y0 + CW + 100
    Ei = x1 - x0
    best = _pick_w(2400, Ei, y1 - yb, key)
    if not best:
        p.rej.append(f"{f} 東列北の {room}（{Ei}×{y1 - yb}）が入らない")
        return False
    w = best[0]
    if 0 < Ei - w < 700:
        w2 = None
        for ww in range(w, Ei + 1, 25):
            if KEYRANGE[key][0] <= ww * (y1 - yb) / 1e6 <= KEYRANGE[key][1] and (Ei - ww == 0 or Ei - ww >= 700):
                w2 = ww
                break
        if w2 is None:
            p.notes.append(f"{f} {room} の西 {Ei - w} は LGS ふかし")
        else:
            w = w2
    cor(p, f, cname, (x0, y0, x1, y0 + CW), CW)
    p.add(room, f, (x1 - w, yb, x1, y1), "bed", True)
    p.doors.append((f, cname, room, 800, 2000, "D-50"))
    p.win.append((f, room, "N", 1600, 1100, 800, "AW"))
    if Ei - w >= 700:
        nm = "未割当（1F 北東）" if f == "1F" else "収納（東列北）（2F）"
        p.add(nm, f, (x0, yb, x1 - w - 100, y1), "spare" if f == "1F" else "aux")
        p.doors.append((f, cname, nm, 800, 2000, ""))
    return True


# ================================================================== H1 / H2 / HN（2.5 列）
def genkan_half(p, x0, x1, y0):
    """半列の玄関: 土間（全幅×1,700）・式台（×350）・玄関ホール 4 畳（全幅×h）。玄関収納は土間の西の造作（下足入れ W1,700×D400）。"""
    Ci = x1 - x0
    h = C25((6.48 - TOL) * 1e6 / Ci)
    if abs(Ci * h / 1e6 - 6.48) > TOL:
        p.rej.append(f"玄関ホール 4 畳（半列 {Ci}）が取れない")
        return None
    p.add("玄関土間", "1F", (x0, y0, x1, y0 + 1700), "genkan")
    p.add("式台", "1F", (x0, y0 + 1700, x1, y0 + 2050), "genkan")
    p.add("玄関ホール", "1F", (x0, y0 + 2050, x1, y0 + 2050 + h), "hall")
    p.doors += [("1F", "玄関土間", "式台", 2000, 0, ""), ("1F", "式台", "玄関ホール", 2000, 0, "")]
    p.extdoors.append(("1F", "S", 1100, 2300, "SD-1 玄関ドア", "玄関土間"))
    p.notes.append("玄関収納は土間の西壁の造作 下足入れ（W1,700×D400×H2,100）")
    return y0 + 2050 + h


def toilet_bed_n(p, f, x0, x1, y0, y1, room, key, cname, path=False, cw=CW):
    """東列北（H1）: 廊下（東）（南）＋トイレ（西＝X3 側、上下同位置）＋室（東端）。トイレ↔室 ≧300（音源↔寝室 >250）。"""
    Ei = x1 - x0
    yb = y0 + cw + 100
    tw = 1400
    td = C25(3.57e6 / tw)
    if y1 - yb < td:
        p.rej.append(f"東列北の奥行 {y1 - yb} < トイレ {td}")
        return False
    best = _pick_w(2400, Ei - tw - 300, y1 - yb, key)
    if not best:
        p.rej.append(f"{f} 東列北の {room}（{Ei - tw - 300}×{y1 - yb}）が入らない")
        return False
    w = best[0]
    gap = Ei - tw - w
    cor(p, f, cname, (x0, y0, x1, y0 + cw), cw, path)
    p.add("トイレ（手洗い付）", f, (x0, yb, x0 + tw, yb + td), "toilet")
    p.add(room, f, (x1 - w, yb, x1, y1), "bed", True)
    sfx = "" if f == "1F" else "（2F）"
    p.doors += [(f, cname, "トイレ（手洗い付）", 800, 2000, "D-45"), (f, cname, room, 800, 2000, "D-50")]
    p.win.append((f, room, "N", 1600, 1100, 800, "AW"))
    if gap >= 800:
        p.add(f"収納（{room}）", f, (x0 + tw + 100, yb, x1 - w - 100, y1), "aux")
        p.doors.append((f, room, f"収納（{room}）", 600, 2000, "引戸"))
    else:
        p.notes.append(f"{f} トイレ↔{room} LGS 遮音二重壁 {gap}")
    if y1 - (yb + td + 100) >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (x0, yb + td + 100, x0 + tw, y1), "aux")
        F._link(p, f, "トイレ（手洗い付）", f"収納（トイレ北）{sfx}")
    return True


def stair_n_half(p, f, x0, x1, y0, y1, cname, cw):
    """半列北: 廊下（北）（南、1F 1,100 経路／2F 溜まり 1,100）＋階段 2,500×(3,450〜3,950)（西）＋東の帯・北の余り。"""
    Ci, Ne = x1 - x0, y1 - y0
    if Ne < 1100 + 3450:
        p.rej.append(f"半列北の奥行 {Ne} < 4,550")
        return False
    sl = min(Ne - 1100, 3950)
    extra = Ne - 1100 - sl - 100
    if Ne - 1100 > 3950 and extra < 600:
        sl = 3950 - (600 - extra)
        if sl < 3450:
            p.rej.append("半列北の階段の余り（<600）")
            return False
        extra = Ne - 1100 - sl - 100
    r1 = (x0, y0, x1, y0 + 1100)
    if f == "1F":
        cor(p, f, cname, r1, CW_PATH, path=True)
    else:
        cor(p, f, cname, r1, CW)
        bay(p, f, cname, r1)
    p.add("階段", f, (x0, y0 + 1100, x0 + 2500, y0 + 1100 + sl), "stair")
    p.stair_entry = (x0 + 1250, y0 + 1100)
    F._link(p, f, cname, "階段")
    sfx = "" if f == "1F" else "（2F）"
    if extra >= 600:
        p.add(f"収納（階段奥）{sfx}", f, (x0, y0 + 1100 + sl + 100, x0 + 2500, y1), "aux")
        F._link(p, f, "階段", f"収納（階段奥）{sfx}")
    if Ci - 2600 >= 600:
        p.add(f"収納（階段東）{sfx}", f, (x0 + 2600, y0 + 1100, x1, y1), "aux")
        p.doors.append((f, cname, f"収納（階段東）{sfx}", 600, 2000, ""))
    elif Ci > 2500:
        p.notes.append(f"{f} 階段の東 {Ci - 2500} は LGS ふかし")
    return True


def gen_H(W, C, E, D, fam="H1", notch=0):
    p = Pat(fam, dict(W=W, C=C, E=E, D=D, notch=notch), "")
    p.cw, p.path1f, p.bay = {}, [], set()
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    if Ci < 2500:
        p.rej.append(f"半列の内法 {Ci} < 2,500（階段）")
        return p
    L = F.ldk_depth(Wi, True)
    G = F.gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 27.54 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    dt = C25(22.45e6 / Ei)
    # 1F 半列: 土間 1,700＋式台 350＋ホール h、2F: 居室A（幅 Ci−100）＋ホール（2F）1,000。PS（800×1,875）は両階で同位置
    h = C25((6.48 - TOL) * 1e6 / Ci)
    hall_top = 100 + notch + 2050 + h
    if fam == "H2":
        wA = Ci - 100
    else:
        wA = Ci - 100
    dA = C25(REQ["bed2F"][0] * 1e6 / wA)
    yC = max(hall_top, 100 + notch + dA + 100 + CW) + 100     # 半列の東西 RC 線（1F ホール｜廊下、2F ホール（2F）｜廊下）
    yh1 = yC - 100
    yh0 = yh1 - CW
    ys = yC + 100
    Y3 = 100 + max(L, G, dt + 100 + 1500, ys + 1875 - 100) + 100
    N = D - Y3 - 200
    if N < 4550:
        p.rej.append(f"北の行の奥行 {N} < 4,550（Y3={Y3}、D={D}）")
        return p
    if notch:
        p.outline = {f: [(0, notch, X, D), (0, 0, X2, notch), (X3, 0, X, notch)] for f in ("1F", "2F")}
    else:
        p.outline = {f: [(0, 0, X, D)] for f in ("1F", "2F")}
    fl = ("1F", "2F")
    p.lines += [("y", X2, notch, D, fl), ("y", X3, notch, D, fl), ("x", Y3, 0, X, fl), ("x", yC, X2, X3, fl)]
    p.grid = dict(X=[0, X2, X3, X], Y3=Y3, yC1=yC)
    # ---- 1F
    if not F.ldk_west(p, xw0, xw1, Y3 - 100, True):
        return p
    if not wet_rot(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if genkan_half(p, xc0, xc1, 100 + notch) is None:
        return p
    # 中段: 廊下（中央）1,100（東＝X3 側、ホールに直結）＋西の帯（PS・DS＋収納）
    cname = "廊下（中央）"
    cor(p, "1F", cname, (xc1 - 1100, yC + 100, xc1, Y3 - 100), CW_PATH, path=True)
    hc = "玄関ホール"
    if hall_top < yC - 100:
        # ホールを L 字に（主部 Ci×h'＋北の接続部 1,100×rest、計 4 畳 ±0.1）。接続部の西は 収納（≧600）か LGS
        hr = next(r for r in p.rooms if r["floor"] == "1F" and r["name"] == "玄関ホール")
        yb0 = hr["rects"][0][1]
        ok = None
        for hh in range(1200, yC - 100 - yb0 + 1, 25):
            rest = yC - 100 - (yb0 + hh)
            ar = (Ci * hh + 1100 * rest) / 1e6
            if abs(ar - 6.48) <= TOL:
                ok = (hh, rest)
                break
        if ok is None:
            p.rej.append(f"玄関ホール（L 字）4 畳が取れない（半列 {Ci}×{yC - 100 - yb0}）")
            return p
        hh, rest = ok
        hr["rects"] = [(xc0, yb0, xc1, yb0 + hh)] + ([(xc1 - 1100, yb0 + hh, xc1, yC - 100)] if rest else [])
        if rest >= 600 and Ci - 1200 >= 600:
            p.add("収納（ホール北）", "1F", (xc0, yb0 + hh + 100, xc1 - 1200, yC - 100), "aux")
            p.doors.append(("1F", "玄関ホール", "収納（ホール北）", 600, 2000, ""))
    p.doors.append(("1F", hc, cname, 1100, 2200, "開口＋GD-2"))
    sw = Ci - 1200
    if sw < 800:
        p.rej.append("半列の PS の帯 < 800")
        return p
    for f in ("1F", "2F"):
        sfx = "" if f == "1F" else "（2F）"
        cn = cname + sfx
        p.add("PS・DS", f, (xc0, ys, xc0 + 800, ys + 1875), "ps")
        if (Y3 - 100) - (ys + 1875 + 100) >= 500:
            p.add(f"収納（PS 北）{sfx}", f, (xc0, ys + 1975, xc0 + sw, Y3 - 100), "aux")
        if sw - 900 >= 400:
            p.add(f"収納（PS 東）{sfx}", f, (xc0 + 900, ys, xc0 + sw, ys + 1875), "aux")
    p.doors += [("1F", cname, "収納（PS 北）", 700, 2000, "")] if F._has(p, "1F", "収納（PS 北）") else []
    if not F._has(p, "1F", "収納（PS 東）"):
        p.doors.append(("1F", cname, "PS・DS", 600, 2000, "点検扉"))
    else:
        p.doors += [("1F", cname, "収納（PS 東）", 600, 2000, ""), ("1F", "収納（PS 東）", "PS・DS", 600, 2000, "点検扉")]
    if not gym_cell60(p, xe0, xe1, 100, Y3 - 100, G, X3, X):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", "玄関ホール", "ジム", 1200, 2300, "Ts-45（搬入兼用）")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "S", 2000, 650, 2000, "AW-13"),
              ("1F", "ジム", "E", 1400, 650, 2000, "AW-15", 100 + G - 2100 - 900)]
    if fam in ("H1", "HN"):
        if not stair_n_half(p, "1F", xc0, xc1, Y3 + 100, D - 100, "廊下（北）", CW_PATH):
            return p
        if not toilet_bed_n(p, "1F", xe0, xe1, Y3 + 100, D - 100, "主寝室", "master", "廊下（東）"):
            return p
        p.doors += [("1F", cname, "廊下（北）", 1100, 2200, ""), ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"),
                    ("1F", "廊下（北）", "廊下（東）", CW, 2200, "")]
    else:   # H2: 中央列北に主寝室、階段は東列北
        if not north_c_block(p, "1F", xc0, xc1, Y3 + 100, D - 100, CW_PATH, "主寝室", "master", path=True):
            return p
        if not stair_toilet_e(p, "1F", xe0, xe1, Y3 + 100, D - 100):
            return p
        p.doors += [("1F", cname, "廊下（北）", 1100, 2200, ""), ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"),
                    ("1F", "廊下（北）", "廊下（東）", 1100, 2200, "")]
    # ---- 2F
    if not west_2f(p, xw0, xw1, Y3 - 100, yh0, yh1):
        return p
    if not west_n_2f_two(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if not bed_a60(p, xc0, xc1, 100 + notch, yh0 - 100):
        return p
    cor(p, "2F", "ホール（2F）", (xc0, yh0, xc1, yh1), CW)
    cor(p, "2F", "廊下（中央）（2F）", (xc1 - 1050, yC + 100, xc1 - 50, Y3 - 100), CW)
    p.doors.append(("2F", "ホール（2F）", "廊下（中央）（2F）", CW, 2200, ""))
    if F._has(p, "2F", "収納（PS 東）（2F）"):
        p.doors += [("2F", "廊下（中央）（2F）", "収納（PS 東）（2F）", 600, 2000, ""), ("2F", "収納（PS 東）（2F）", "PS・DS", 600, 2000, "点検扉")]
    else:
        p.doors.append(("2F", "廊下（中央）（2F）", "PS・DS", 600, 2000, "点検扉"))
    if F._has(p, "2F", "収納（PS 北）（2F）"):
        p.doors.append(("2F", "廊下（中央）（2F）", "収納（PS 北）（2F）", 700, 2000, ""))
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", CW, 2200, "")]
    p.notes.append("2F 廊下（中央）は 1,000（1F の 1,100 に対し両側 LGS ふかし 50。PS は上下同位置）")
    if fam in ("H1", "HN"):
        if not stair_n_half(p, "2F", xc0, xc1, Y3 + 100, D - 100, "廊下（北）（2F）", CW):
            return p
        if not toilet_bed_n(p, "2F", xe0, xe1, Y3 + 100, D - 100, "居室D", "bed2F", "廊下（東）（2F）"):
            return p
    else:
        if not north_c_block(p, "2F", xc0, xc1, Y3 + 100, D - 100, CW, "居室D", "bed2F"):
            return p
        if not stair_toilet_e(p, "2F", xe0, xe1, Y3 + 100, D - 100):
            return p
    p.doors += [("2F", "廊下（中央）（2F）", "廊下（北）（2F）", CW, 2200, ""), ("2F", "廊下（北）（2F）", "廊下（北西）", CW, 2200, ""),
                ("2F", "廊下（北）（2F）", "廊下（東）（2F）", CW, 2200, ""), ("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40")]
    if not theater_full(p, xe0, xe1, 100, Y3 - 100):
        return p
    if notch:
        p.notes.append(f"南面中央（半列 x{X2}〜{X3}）を奥行 {notch} 欠き込み、玄関ポーチを外形の内側に")
    return _fix_aw15(p)


def stair_toilet_e(p, f, x0, x1, y0, y1):
    """東列北（H2）: 廊下（東）（南、1F 1,100 経路／2F 1,000＋溜まり 1,100）＋階段（X3 側）＋トイレ（東、幅 Ei−2,600、上下同位置）＋収納。"""
    Ei, Ne = x1 - x0, y1 - y0
    tw = Ei - 2600
    if not (1300 <= tw <= 1700):
        p.rej.append(f"東列北のトイレ幅 {tw} が 1,300〜1,700 の外")
        return False
    td = C25(3.57e6 / tw)
    if not (3.5 <= tw * td / 1e6 <= 3.8):
        td = R25(3.6e6 / tw)
    sfx = "" if f == "1F" else "（2F）"
    cname = f"廊下（東）{sfx}"
    if Ne < 1100 + 3450:
        p.rej.append(f"東列の階段区画の奥行 {Ne} < 4,550")
        return False
    sl = min(Ne - 1100, 3950)
    extra = Ne - 1100 - sl - 100
    if Ne - 1100 > 3950 and extra < 600:
        sl = 3950 - (600 - extra)
        if sl < 3450:
            p.rej.append("階段区画の余り（<600）")
            return False
        extra = Ne - 1100 - sl - 100
    if f == "1F":
        cor(p, f, cname, (x0, y0, x1, y0 + CW_PATH), CW_PATH, path=True)
        yb = y0 + 1200
    else:   # 2F: 階段の降り口の前の溜まりをトイレの前まで延ばす（全幅 1,100。トイレが上下同位置のため）
        r1 = (x0, y0, x1, y0 + 1100)
        cor(p, f, cname, r1, CW)
        bay(p, f, cname, r1)
        yb = y0 + 1100
    p.add("階段", f, (x0, y0 + 1100, x0 + 2500, y0 + 1100 + sl), "stair")
    p.stair_entry = (x0 + 1250, y0 + 1100)
    F._link(p, f, cname, "階段")
    if extra >= 600:
        p.add(f"収納（階段奥）{sfx}", f, (x0, y0 + 1100 + sl + 100, x0 + 2500, y1), "aux")
        F._link(p, f, "階段", f"収納（階段奥）{sfx}")
    yt = y0 + 1200
    p.add("トイレ（手洗い付）", f, (x0 + 2600, yt, x1, yt + td), "toilet")
    p.doors.append((f, cname, "トイレ（手洗い付）", 800, 2000, "D-45"))
    if y1 - (yt + td + 100) >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (x0 + 2600, yt + td + 100, x1, y1), "aux")
        F._link(p, f, "トイレ（手洗い付）", f"収納（トイレ北）{sfx}")
    return True


def _nb(gen):
    def w(*a, **k):
        with nobattery(), gym17():
            return gen(*a, **k)
    w.__doc__, w.__name__ = gen.__doc__, gen.__name__
    return w


def gen_E1(W, C, E, D):
    """3 列・東列縮小（シアター全幅）・階段は東列北・居室C を西列北へ"""
    return gen_E(W, C, E, D, "E1", "E")


def gen_E2(W, C, E, D):
    """3 列・東列縮小（シアター全幅）・階段中央・主寝室／居室D は東列北"""
    return gen_E(W, C, E, D, "E2", "C")


def gen_H1(W, C, E, D):
    """2.5 列（中央を半列）・階段は半列北・トイレ＋主寝室は東列北"""
    return gen_H(W, C, E, D, "H1")


def gen_H2(W, C, E, D):
    """2.5 列（中央を半列）・主寝室は半列北・階段＋トイレは東列北"""
    return gen_H(W, C, E, D, "H2")


def gen_HN(W, C, E, D, notch):
    """参考: H1 ＋ 南面中央（半列）の欠き込み（凹形）"""
    return gen_H(W, C, E, D, "HN", notch)


FAMILIES = {k: _nb(v) for k, v in {"E1": gen_E1, "E2": gen_E2, "H1": gen_H1, "H2": gen_H2, "HN": gen_HN}.items()}
