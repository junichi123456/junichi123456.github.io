#!/usr/bin/env python3
"""【v5.9 スタディ（本番は v5.6）】ジム 17 畳・ジムに収納なしの族（v5.8 と同じ族。spec_v59study §3.1）。外形は 1F・2F 同一の矩形（N5 のみ参考の凹）。

  T1  3 列 2 段（v5.7 R1）。主寝室を中央列北（旧 居室1 の位置）へ。東列北の旧主寝室の位置は 未割当（1F 北東）
  T2  T1 のシアターを縦長に（v5.7 R2）
  T3  階段中央（v5.7 R3）。東列北: 1F 主寝室（東端）＋未割当（1F 北東）、2F 居室D・居室C
  T4  T1 の主寝室を東列北（v5.7 と同じ階段の横）に残し、中央列北（旧 居室1）を 未割当（1F 北中央）にする
  T5  T1 の 2F 東列北で、居室C を階段の降り口の前の溜まり（1,100×2,500）から直接入れる（居室C の前の 2F 廊下をなくす）
  T6  T2 の主寝室を東列北（v5.7 と同じ階段の横）に残し、中央列北を 未割当（1F 北中央）にする（シアター縦長で東列が広いため）
  N5  参考: T5 ＋ 南面中央の欠き込み（凹形）
廊下: 1F の 玄関→階段 の経路は 1,100（p.path1f）、それ以外は 1,000。各廊下の宣言幅は p.cw[(階, 室名)]。
部品は study/v53/families53.py（BATTERY=False）の関数を使い、廊下幅を持つ部品だけここで引数付きに書き直す。
"""
import math
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from model59 import nobattery, gym17, MASTER, CW, CW_PATH  # noqa: E402
import families53 as F  # noqa: E402
from model53 import Pat, REQ, TOL  # noqa: E402

C25, R25 = F.C25, F.R25
PARAMS = ("W", "C", "E", "D", "notch")
RELAX = "--relax" in sys.argv
_D = range(11600 if RELAX else 12250, 15051, 50)
RANGES = {
    "T1": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4600, 6401, 100), D=_D),
    "T2": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(5600, 6601, 100), D=_D),
    "T3": dict(W=range(4800, 6001, 100), C=range(3800, 4201, 100), E=range(5000, 6801, 100), D=_D),
    "T4": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4600, 6601, 100), D=_D),
    "T5": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4600, 6401, 100), D=_D),
    "T6": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(5600, 6601, 100), D=_D),
    "N5": dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4600, 6401, 100), D=_D, notch=range(900, 1501, 100)),
}
KEYRANGE = {"master": MASTER, "bed2F": REQ["bed2F"]}
TGT = {"master": 9.72, "bed2F": 9.30}
WMIN = {"master": 2400, "bed2F": 2400}


def cor(p, f, name, rects, w, path=False):
    """廊下を足し、宣言幅を記録する（path=True は 1F の 玄関→階段）。"""
    p.add(name, f, rects, "circ")
    p.cw = getattr(p, "cw", {})
    p.cw[(f, name)] = w
    if path:
        p.path1f = getattr(p, "path1f", []) + [name]


def bay(p, f, name, rect):
    p.bay = getattr(p, "bay", set()) | {(f, name, tuple(int(v) for v in rect))}


def _fix_aw15(p):
    """v5.7 と同じ（AW-15 の中心をジムの北端 −850 へ）。"""
    if p.rej:
        return p
    g = next((r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym"), None)
    if g is None:
        return p
    y0, y1 = min(q[1] for q in g["rects"]), max(q[3] for q in g["rects"])
    aw11_u1 = (y0 + y1) / 2 + 1100                 # AW-11（W2,200）はジム東面の中央
    if (y1 - 850 - 700) - aw11_u1 < 100:            # v5.9: ジム 17 畳で東面が短いと AW-15 が AW-11 に重なる → AW-15 を設けない
        p.win = [w for w in p.win if w[6] != "AW-15"]
        p.notes.append(f"ジム東面 {y1 - y0} では AW-15 が AW-11 と重なるため AW-15 を設けない")
        return p
    p.win = [w[:7] + (y1 - 850,) if w[6] == "AW-15" else w for w in p.win]
    return p


# ================================================================== 部品（廊下幅つき）
def core_block(p, f, x0, x1, y0, y1, cw):
    """中央列中段のコア（families53.core_block の西廊下型）: PS・DS 800×1,875（西）／廊下（中央）／トイレ（幅 Ci−2,100、東）。
    PS とトイレの位置は 1F・2F で同じ（上下同位置）。廊下は 1F 1,100（x0+900〜x0+2,000）、2F 1,000（両側に LGS ふかし 50＝x0+950〜x0+1,950）。"""
    Ci, Mc = x1 - x0, y1 - y0
    tw, td = F.toilet_dims(Ci)
    if not (1300 <= tw <= 1700):
        p.rej.append(f"コアの幅 {Ci} でトイレ幅 {tw} が 1,300〜1,700 の外")
        return False
    if Mc < max(td, 1875):
        p.rej.append(f"コアの奥行 {Mc} < トイレ {td}")
        return False
    sfx = "" if f == "1F" else "（2F）"
    pad = (1100 - cw) // 2
    name = f"廊下（中央）{sfx}"
    p.add("PS・DS", f, (x0, y0, x0 + 800, y0 + 1875), "ps")
    cor(p, f, name, (x0 + 900 + pad, y0, x0 + 2000 - pad, y1), cw, path=(f == "1F" and cw == CW_PATH))
    p.add("トイレ（手洗い付）", f, (x0 + 2100, y0, x1, y0 + td), "toilet")
    p.doors += [(f, name, "トイレ（手洗い付）", 800, 2000, "D-45"), (f, name, "PS・DS", 600, 2000, "点検扉")]
    if pad:
        p.notes.append(f"{f} 廊下（中央）は 1,000（1F の 1,100 に対し両側 LGS ふかし 50。トイレ・PS は上下同位置）")
    if Mc - 1875 - 100 >= 500:
        p.add(f"収納（PS 北）{sfx}", f, (x0, y0 + 1975, x0 + 800, y1), "aux")
        p.doors.append((f, name, f"収納（PS 北）{sfx}", 700, 2000, ""))
    if Mc - td - 100 >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (x0 + 2100, y0 + td + 100, x1, y1), "aux")
        p.doors.append((f, name, f"収納（トイレ北）{sfx}", 700, 2000, ""))
    return True


def _pick_w(lo_w, hi_w, depth, key):
    lo, hi = KEYRANGE[key]
    best = None
    for w in range(lo_w, hi_w + 1, 25 if key == "master" else 50):      # 主寝室は 25 刻み（6.0 畳＝9.72 に寄せる）
        ar = w * depth / 1e6
        if lo - 1e-9 <= ar <= hi + 1e-9 and (best is None or abs(ar - TGT[key]) < abs(best[1] - TGT[key]) - 1e-9):
            best = (w, ar)
    return best


def north_c_block(p, f, x0, x1, y0, y1, cw, room, key, path=False):
    """中央列北: 廊下（北）（南、幅 cw）＋室。room=None なら 未割当（1F 北中央）（T4）。
    寝室（主寝室・居室D）は東寄り（X3 側）、西（X2 側＝ランドリー・2F 未割当（北西）の側）に 収納（≧600、防音の緩衝）。"""
    sfx = "" if f == "1F" else "（2F）"
    cname = f"廊下（北）{sfx}"
    cor(p, f, cname, (x0, y0, x1, y0 + cw), cw, path)
    yb = y0 + cw + 100
    if room is None:
        p.add("未割当（1F 北中央）", f, (x0, yb, x1, y1), "spare")
        p.doors.append((f, cname, "未割当（1F 北中央）", 800, 2000, ""))
        p.win.append((f, "未割当（1F 北中央）", "N", 1600, 1100, 800, "AW"))
        return True
    best = _pick_w(WMIN[key], x1 - x0 - 700, y1 - yb, key)
    if not best:
        p.rej.append(f"{f} {room}（中央列北 {x1 - x0}×{y1 - yb}）が入らない")
        return False
    w = best[0]
    p.add(room, f, (x1 - w, yb, x1, y1), "bed", True)
    p.add(f"収納（{room}）", f, (x0, yb, x1 - w - 100, y1), "aux")
    p.doors += [(f, cname, room, 800, 2000, "D-50"), (f, room, f"収納（{room}）", 800, 2000, "引戸")]
    p.win.append((f, room, "N", 1600, 1100, 800, "AW"))
    return True


def stair_east_block(p, f, x0, x1, y0, y1, room, key, entry="cor"):
    """東列北: 廊下（東）（南）＋階段 2,500×(3,450〜3,950)（X3 側）＋東端の室。
    1F: 廊下 1,100（玄関→階段の経路）。2F: 廊下 1,000、ただし階段の降り口の前（x0〜x0+2,500）は 1,100 の溜まり（階段の矩形が上下同位置のため）。
    room=None（T1〜T3 の 1F）: 東端は 未割当（1F 北東）（旧 主寝室の位置。採光窓を残す）。"""
    Ei, Ne = x1 - x0, y1 - y0
    sfx = "" if f == "1F" else "（2F）"
    if Ne < 1100 + 3450:
        p.rej.append(f"東列の階段区画の奥行 {Ne} < 4,550")
        return False
    sl = Ne - 1100
    extra = 0
    if sl > 3950:
        extra = sl - 3950 - 100
        sl = 3950
        if extra < 600:
            sl = 3950 - (600 - extra) if 3950 - (600 - extra) >= 3450 else None
            if sl is None:
                p.rej.append("階段区画の余り（<600）")
                return False
            extra = Ne - 1100 - sl - 100
    st = (x0, y0 + 1100, x0 + 2500, y0 + 1100 + sl)
    sto = (x0, y0 + 1100 + sl + 100, x0 + 2500, y1) if extra else None
    cname = f"廊下（東）{sfx}"
    if f == "1F":
        cor(p, f, cname, (x0, y0, x1, y0 + CW_PATH), CW_PATH, path=True)
        yb = y0 + 1200
    elif entry == "bay":
        r1 = (x0, y0, x0 + 2500, y0 + 1100)
        cor(p, f, cname, r1, CW)
        bay(p, f, cname, r1)
        yb = y0
    else:
        r1, r2 = (x0, y0, x0 + 2500, y0 + 1100), (x0 + 2500, y0, x1, y0 + CW)
        cor(p, f, cname, [r1, r2], CW)
        bay(p, f, cname, r1)
        yb = y0 + CW + 100
    p.add("階段", f, st, "stair")
    p.stair_entry = (x0 + 1250, y0 + 1100)
    F._link(p, f, cname, "階段")
    if sto:
        p.add(f"収納（階段奥）{sfx}", f, sto, "aux")
        F._link(p, f, "階段", f"収納（階段奥）{sfx}")
    if room is None:
        if Ei - 2600 < 900:
            p.rej.append("東列北の東端が狭い（<900）")
            return False
        p.add("未割当（1F 北東）", f, (x0 + 2600, yb, x1, y1), "spare")
        p.doors.append((f, cname, "未割当（1F 北東）", 800, 2000, ""))
        p.win.append((f, "未割当（1F 北東）", "N", 1600, 1100, 800, "AW"))
        return True
    if entry == "bay":
        # 2F: 室は階段の降り口の前の溜まり（1,100×2,500）から直接入る。幅 Ei−2,600（溜まりに接する）、南は Y3 の RC、北の余り ≧600 は 収納
        w = Ei - 2600
        lo, hi = KEYRANGE[key]
        best = None
        for d in range(2400, y1 - y0 + 1, 25):
            ar = w * d / 1e6
            rest = (y1 - y0) - d - 100
            if lo - 1e-9 <= ar <= hi + 1e-9 and (d == y1 - y0 or rest >= 600) and (best is None or abs(ar - TGT[key]) < abs(best[1] - TGT[key]) - 1e-9):
                best = (d, ar)
        if w < 2400 or not best:
            p.rej.append(f"{f} {room}（東列・溜まりから入る {w}×≦{y1 - y0}）が入らない")
            return False
        d = best[0]
        p.add(room, f, (x0 + 2600, y0, x1, y0 + d), "bed", True)
        p.doors.append((f, cname, room, 800, 2000, "D-50（階段ホールから）"))
        if d < y1 - y0:
            p.add(f"収納（{room}）", f, (x0 + 2600, y0 + d + 100, x1, y1), "aux")
            p.doors.append((f, room, f"収納（{room}）", 800, 2000, "引戸"))
        p.win.append((f, room, "E", 1600, 1100, 800, "AW"))
        return True
    best = _pick_w(WMIN[key], Ei - 2600, y1 - yb, key)
    if not best:
        p.rej.append(f"{f} {room}（東列 幅 ≦{Ei - 2600}×{y1 - yb}）が入らない")
        return False
    w = best[0]
    p.add(room, f, (x1 - w, yb, x1, y1), "bed", True)
    gapw = (x1 - w - 100) - (x0 + 2600)
    if gapw >= 300:
        p.add(f"収納（{room}）", f, (x0 + 2600, yb, x1 - w - 100, y1), "aux")
        p.doors.append((f, room, f"収納（{room}）", 800, 2000, "引戸"))
    elif gapw > 0:
        p.notes.append(f"{f} {room} と階段の間 LGS ふかし {gapw + 200}")
    p.doors.append((f, cname, room, 800, 2000, "D-50"))
    p.win.append((f, room, "N", 1600, 1100, 800, "AW"))
    return True


def west_2f(p, x0, x1, ytop, yh0, yh1):
    """families53.west_2f と同じ並び（図書室・未割当（2F 南西）／廊下（西）1,000／機械室・未割当（2F 西））。yh1−yh0 = 1,000。"""
    Wi = x1 - x0
    dl = yh0 - 100 - 100
    lo, hi = REQ["lib"]
    wl = next((w for w in range(2400, Wi + 1, 50) if lo <= w * dl / 1e6 <= hi and (Wi - w - 100 >= 600 or w == Wi)), None)
    if wl is None:
        p.rej.append(f"図書室（2F 西列 {Wi}×{dl}）が入らない")
        return False
    dm = ytop - (yh1 + 100)
    wm = next((w for w in range(2400, Wi + 1, 50) if 10.0 <= w * dm / 1e6 <= 11.0 and (Wi - w - 100 >= 600 or w == Wi)), None)
    if wm is None:
        p.rej.append(f"機械室（2F 西列 {Wi}×{dm}）が入らない")
        return False
    p.add("図書室", "2F", (x0, 100, x0 + wl, yh0 - 100), "lib", True)
    esc_room = "図書室"
    if wl < Wi:
        p.add("未割当（2F 南西）", "2F", (x0 + wl + 100, 100, x1, yh0 - 100), "spare")
        p.doors.append(("2F", "廊下（西）", "未割当（2F 南西）", 800, 2000, ""))
        if Wi - wl - 100 >= 1500:
            esc_room = "未割当（2F 南西）"
    if esc_room == "図書室":
        p.win.append(("2F", "図書室", "W", 1200, 1100, 800, "AW-12 避難用開閉窓"))
    else:
        p.win.append(("2F", esc_room, "S", 1200, 1100, 800, "AW-12 避難用開閉窓"))
    cor(p, "2F", "廊下（西）", (x0, yh0, x1, yh1), CW)
    mr = (x1 - wm, yh1 + 100, x1, ytop)
    p.add("機械室", "2F", mr, "mech")
    p.mech_equipment = F.mech_equipment(mr)
    if wm < Wi:
        p.add("未割当（2F 西）", "2F", (x0, yh1 + 100, x1 - wm - 100, ytop), "spare")
        p.doors.append(("2F", "廊下（西）", "未割当（2F 西）", 800, 2000, ""))
        p.win.append(("2F", "未割当（2F 西）", "W", 1500, 1100, 800, "AW-9"))
    p.doors += [("2F", "廊下（西）", "図書室", 800, 2000, "D-50"), ("2F", "廊下（西）", "機械室", 1000, 2000, "MD-1")]
    p.win.append(("2F", "図書室", "S", 1600, 1100, 800, "AW"))
    return True


def west_n_2f(p, x0, x1, y0, y1):
    """families53.west_n_2f と同じ（廊下（北西）1,000＋居室B（西）＋未割当（2F 北西））。"""
    dN = y1 - (y0 + CW + 100)
    lo, hi = REQ["bed2F"]
    W_ = x1 - x0
    wB = next((w for w in range(2400, W_ + 1, 50) if lo <= w * dN / 1e6 <= hi and (W_ - w - 100 >= 600 or w == W_)), None)
    if wB is None:
        p.rej.append(f"居室B（{W_}×{dN}）が入らない")
        return False
    cor(p, "2F", "廊下（北西）", (x0, y0, x1, y0 + CW), CW)
    yb = y0 + CW + 100
    p.add("居室B", "2F", (x0, yb, x0 + wB, y1), "bed", True)
    if wB < W_:
        p.add("未割当（2F 北西）", "2F", (x0 + wB + 100, yb, x1, y1), "spare")
        p.doors.append(("2F", "廊下（北西）", "未割当（2F 北西）", 800, 2000, ""))
        p.win.append(("2F", "未割当（2F 北西）", "N", 1600, 1100, 800, "AW"))
    p.doors.append(("2F", "廊下（北西）", "居室B", 800, 2000, "D-50"))
    p.win.append(("2F", "居室B", "N", 1600, 1100, 800, "AW"))
    return True


# ================================================================== T1 / T2 / T4 / N5（3 列 2 段）
def gen_T(W, C, E, D, theater="H", notch=0, master="C", fam="T1", c2f="cor"):
    """3 列 2 段（v5.7 R1 の骨格）。master='C': 主寝室は中央列北、東列北の東端は 未割当（1F 北東）。master='E': 主寝室は東列北（階段の横）、中央列北は 未割当（1F 北中央）。"""
    p = Pat(fam, dict(W=W, C=C, E=E, D=D, notch=notch, theater=theater, master=master, c2f=c2f), "")
    p.cw, p.path1f, p.bay = {}, [], set()
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    L = F.ldk_depth(Wi, True)
    G = F.gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 27.54 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    dA = C25(REQ["bed2F"][0] * 1e6 / Ci)
    s_need = max(2050 + C25((6.48 - TOL) * 1e6 / Ci), dA + 100 + CW)        # 2F: 居室A＋ホール（2F）1,000
    yC1 = 100 + notch + s_need + 100
    core_min = F.core_depth(Ci)
    Y3 = 100 + max(L, G, yC1 + 100 + core_min - 100) + 100
    N = D - Y3 - 200
    if N < 4550:
        p.rej.append(f"北の行の奥行 {N} < 4,550（Y3={Y3}、D={D}）")
        return p
    if notch:
        p.outline = {f: [(0, notch, X, D), (0, 0, X2, notch), (X3, 0, X, notch)] for f in ("1F", "2F")}
    else:
        p.outline = {f: [(0, 0, X, D)] for f in ("1F", "2F")}
    fl = ("1F", "2F")
    p.lines += [("y", X2, notch, D, fl), ("y", X3, notch, D, fl), ("x", Y3, 0, X, fl), ("x", yC1, X2, X3, fl)]
    p.grid = dict(X=[0, X2, X3, X], Y3=Y3, yC1=yC1)
    # ---- 1F
    if not F.ldk_west(p, xw0, xw1, Y3 - 100, True):
        return p
    if not F.wet_block(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if F.genkan_block(p, xc0, xc1, 100 + notch, yC1 - 100, (xc0 + 900, xc0 + 2000)) is None:
        return p
    if getattr(p, "hall_conn", None):
        p.cw[("1F", p.hall_conn)] = CW_PATH
        p.path1f.append(p.hall_conn)
    if not core_block(p, "1F", xc0, xc1, yC1 + 100, Y3 - 100, CW_PATH):
        return p
    if not north_c_block(p, "1F", xc0, xc1, Y3 + 100, D - 100, CW_PATH, "主寝室" if master == "C" else None, "master", path=True):
        return p
    if not F.gym_cell(p, xe0, xe1, 100, Y3 - 100, G, "S"):
        return p
    if not stair_east_block(p, "1F", xe0, xe1, Y3 + 100, D - 100, "主寝室" if master == "E" else None, "master"):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", "玄関ホール", "ジム", 1200, 2300, "Ts-45（搬入兼用）"),
                ("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"), ("1F", "廊下（中央）", "廊下（北）", 1100, 2200, ""),
                ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"), ("1F", "廊下（北）", "廊下（東）", 1100, 2200, "")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "S", 2000, 650, 2000, "AW-13"), ("1F", "ジム", "E", 1400, 650, 2000, "AW-15", 100 + G - 2100 - 900)]
    # ---- 2F（廊下はすべて 1,000）
    yh0, yh1 = yC1 - 100 - CW, yC1 - 100
    if not west_2f(p, xw0, xw1, Y3 - 100, yh0, yh1):
        return p
    if not west_n_2f(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if not F.bed_a(p, xc0, xc1, 100 + notch, yh0 - 100):
        return p
    cor(p, "2F", "ホール（2F）", (xc0, yh0, xc1, yh1), CW)
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", CW, 2200, "")]
    if not core_block(p, "2F", xc0, xc1, yC1 + 100, Y3 - 100, CW):
        return p
    p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", CW, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", CW, 2200, "")]
    if not north_c_block(p, "2F", xc0, xc1, Y3 + 100, D - 100, CW, "居室D", "bed2F"):
        return p
    p.doors.append(("2F", "廊下（北）（2F）", "廊下（北西）", CW, 2200, ""))
    if not F.theater_cell(p, xe0, xe1, 100, Y3 - 100, theater, "N"):
        return p
    if not stair_east_block(p, "2F", xe0, xe1, Y3 + 100, D - 100, "居室C", "bed2F", c2f):
        return p
    p.doors += [("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40"), ("2F", "廊下（北）（2F）", "廊下（東）（2F）", CW, 2200, "")]
    if F._has(p, "2F", "未割当（2F 東）"):
        p.doors.append(("2F", "廊下（東）（2F）", "未割当（2F 東）", 800, 2000, ""))
    if notch:
        p.notes.append(f"南面中央（中央列 x{X2}〜{X3}）を奥行 {notch} 欠き込み、玄関ポーチを外形の内側に")
    return _fix_aw15(p)


def gen_T1(W, C, E, D):
    """3 列 2 段・主寝室を中央列北（旧 居室1）へ・矩形"""
    return gen_T(W, C, E, D, "H", 0, "C", "T1")


def gen_T2(W, C, E, D):
    """3 列 2 段・シアター縦長・主寝室を中央列北・矩形"""
    return gen_T(W, C, E, D, "V", 0, "C", "T2")


def gen_T4(W, C, E, D):
    """3 列 2 段・主寝室を東列北（階段の横、v5.7 と同じ位置）・中央列北は未割当・矩形"""
    return gen_T(W, C, E, D, "H", 0, "E", "T4")


def gen_T6(W, C, E, D):
    """3 列 2 段・シアター縦長・主寝室を東列北（階段の横、v5.7 と同じ位置）・中央列北は未割当・矩形"""
    return gen_T(W, C, E, D, "V", 0, "E", "T6")


def gen_T5(W, C, E, D):
    """3 列 2 段・主寝室を中央列北・2F 居室C は階段ホールから直接（東列北の 2F 廊下なし）・矩形"""
    return gen_T(W, C, E, D, "H", 0, "C", "T5", "bay")


def gen_N5(W, C, E, D, notch):
    """参考: T5 ＋ 南面中央の欠き込み（凹形）"""
    return gen_T(W, C, E, D, "H", notch, "C", "N5", "bay")


# ================================================================== T3（階段中央）
def two_bed_block(p, f, x0, x1, y0, y1, west, east, key):
    """東列北（T3）: 廊下（東）1,000（南）＋室。2F: 居室D（西端）・居室C（東端）＋間の収納（≧600）。
    1F（west=None）: 主寝室（東端）＋未割当（1F 北東）（西、≧600 なら）。"""
    sfx = "" if f == "1F" else "（2F）"
    cname = f"廊下（東）{sfx}"
    yb = y0 + CW + 100
    dB = y1 - yb
    Ei = x1 - x0
    if west is None:
        best = _pick_w(WMIN[key], Ei - 700, dB, key)
        if not best:
            p.rej.append(f"{f} 東列北の主寝室（{Ei}×{dB}）が入らない")
            return False
        w = best[0]
        cor(p, f, cname, (x0, y0, x1, y0 + CW), CW)
        p.add(east, f, (x1 - w, yb, x1, y1), "bed", True)
        p.add("未割当（1F 北東）", f, (x0, yb, x1 - w - 100, y1), "spare")
        p.doors += [(f, cname, east, 800, 2000, "D-50"), (f, cname, "未割当（1F 北東）", 800, 2000, "")]
        p.win += [(f, east, "N", 1600, 1100, 800, "AW"), (f, "未割当（1F 北東）", "N", 1600, 1100, 800, "AW")]
        return True
    lo, hi = KEYRANGE[key]
    best = None
    for w in range(2400, Ei, 50):
        ar = w * dB / 1e6
        if lo <= ar <= hi and Ei - 2 * w - 200 >= 600 and (best is None or abs(ar - TGT[key]) < abs(best[1] - TGT[key]) - 1e-9):
            best = (w, ar)
    if not best:
        p.rej.append(f"{f} 東列北の寝室 2 室（{Ei}×{dB}）が入らない")
        return False
    w = best[0]
    cor(p, f, cname, (x0, y0, x1, y0 + CW), CW)
    p.add(west, f, (x0, yb, x0 + w, y1), "bed", True)
    p.add(east, f, (x1 - w, yb, x1, y1), "bed", True)
    sto = f"収納（{west}・{east}）"
    p.add(sto, f, (x0 + w + 100, yb, x1 - w - 100, y1), "aux")
    p.doors += [(f, cname, west, 800, 2000, "D-50"), (f, cname, east, 800, 2000, "D-50"), (f, east, sto, 800, 2000, "引戸")]
    p.win += [(f, west, "N", 1600, 1100, 800, "AW"), (f, east, "N", 1600, 1100, 800, "AW")]
    return True


def center_stair_block(p, f, x0, x1, y0, y1):
    """中央列の中段（yC1〜Y3）: 階段（西 2,500、上下同位置）＋廊下（中央）（東＝X3 側）。
    1F は玄関→階段の経路で幅 Ci−2,500（≧1,100）。2F は 1,000（X3 側に LGS ふかし Ci−3,500）。"""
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
    p.add("階段", f, (x0, y0, x0 + 2500, y0 + sl), "stair")
    name = f"廊下（中央）{sfx}"
    if f == "1F":
        cor(p, f, name, (x0 + 2500, y0, x1, y1), CW_PATH, path=True)
    else:
        cor(p, f, name, (x0 + 2500, y0, x0 + 2500 + CW, y1), CW)
        p.notes.append(f"2F 廊下（中央）は 1,000（X3 側 LGS ふかし {Ci - 3500}。階段は上下同位置）")
    F._link(p, f, name, "階段")
    p.stair_entry = (x0 + 2500, y0 + 600)
    if sto:
        p.add(f"収納（階段北）{sfx}", f, sto, "aux")
        p.doors.append((f, name, f"収納（階段北）{sfx}", 600, 2000, ""))
    return True


def center_north_block(p, f, x0, x1, y0, y1):
    """中央列北（T3）: 廊下（北）1,000（南）＋トイレ（西）＋PS・DS＋収納（東）。1F・2F とも 1,000 なのでトイレ・PS は上下同位置。"""
    sfx = "" if f == "1F" else "（2F）"
    tw = 1400
    td = C25(3.57e6 / tw)
    yb = y0 + CW + 100
    if y1 - yb < max(td, 1875):
        p.rej.append(f"中央列北の奥行 {y1 - yb} < トイレ {td}")
        return False
    xs = x0 + tw + 100
    if x1 - (xs + 800 + 100) < 600:
        p.rej.append("中央列北の収納（緩衝）< 600")
        return False
    cname = f"廊下（北）{sfx}"
    cor(p, f, cname, (x0, y0, x1, y0 + CW), CW)
    p.add("トイレ（手洗い付）", f, (x0, yb, x0 + tw, yb + td), "toilet")
    p.add("PS・DS", f, (xs, yb, xs + 800, yb + 1875), "ps")
    p.add(f"収納（中央北）{sfx}", f, (xs + 900, yb, x1, y1), "aux")
    p.doors += [(f, cname, "トイレ（手洗い付）", 800, 2000, "D-45"), (f, cname, "PS・DS", 600, 2000, "点検扉"),
                (f, cname, f"収納（中央北）{sfx}", 700, 2000, "")]
    if y1 - (yb + td + 100) >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (x0, yb + td + 100, x0 + tw, y1), "aux")
        F._link(p, f, f"収納（トイレ北）{sfx}", "トイレ（手洗い付）")
    if y1 - (yb + 1875 + 100) >= 500:
        p.add(f"収納（PS 北）{sfx}", f, (xs, yb + 1975, xs + 800, y1), "aux")
        F._link(p, f, f"収納（PS 北）{sfx}", f"収納（中央北）{sfx}")
    return True


def theater_r3(p, x0, x1, y0, y1):
    """families57.theater_r3 と同じ（前室の帯が 3,125 を超えるときは南の外壁側に 未割当（2F 南東））。"""
    wt = x1 - x0 - 500
    dt = C25(22.45e6 / wt)
    over = (y1 - y0) - dt - 100 - 3125
    if over > 0:
        s = max(over - 100, 600)
        if (y1 - y0 - s - 100) - dt - 100 < 1500:
            p.rej.append("2F 東列南（シアター＋前室）の奥行の調整ができない")
            return False
        p.add("未割当（2F 南東）", "2F", (x0, y0, x1, y0 + s), "spare")
        y0 = y0 + s + 100
    return F.theater_cell(p, x0, x1, y0, y1, "H", "N")


def gen_T3(W, C, E, D):
    """階段中央・東列北に 1F 主寝室＋未割当／2F 居室 2 室・矩形"""
    p = Pat("T3", dict(W=W, C=C, E=E, D=D), "")
    p.cw, p.path1f, p.bay = {}, [], set()
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    L = F.ldk_depth(Wi, True)
    G = F.gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 27.54 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    dA = C25(REQ["bed2F"][0] * 1e6 / Ci)
    s_need = max(2050 + C25((6.48 - TOL) * 1e6 / Ci), dA + 100 + CW)
    yC1 = 100 + s_need + 100
    Y3 = 100 + max(L, G, yC1 + 100 + 3450 - 100) + 100
    N = D - Y3 - 200
    if N < CW + 100 + 3400:
        p.rej.append(f"北の行の奥行 {N} < 4,500（Y3={Y3}、D={D}）")
        return p
    p.outline = {f: [(0, 0, X, D)] for f in ("1F", "2F")}
    fl = ("1F", "2F")
    p.lines += [("y", X2, 0, D, fl), ("y", X3, 0, D, fl), ("x", Y3, 0, X, fl), ("x", yC1, X2, X3, fl)]
    p.grid = dict(X=[0, X2, X3, X], Y3=Y3, yC1=yC1)
    cw1 = Ci - 2500
    # ---- 1F
    if not F.ldk_west(p, xw0, xw1, Y3 - 100, True):
        return p
    if not F.wet_block(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if F.genkan_block(p, xc0, xc1, 100, yC1 - 100, (xc1 - cw1, xc1)) is None:
        return p
    if getattr(p, "hall_conn", None):
        p.cw[("1F", p.hall_conn)] = CW_PATH
        p.path1f.append(p.hall_conn)
    if not center_stair_block(p, "1F", xc0, xc1, yC1 + 100, Y3 - 100):
        return p
    if not center_north_block(p, "1F", xc0, xc1, Y3 + 100, D - 100):
        return p
    if not F.gym_cell(p, xe0, xe1, 100, Y3 - 100, G, "S"):
        return p
    if not two_bed_block(p, "1F", xe0, xe1, Y3 + 100, D - 100, None, "主寝室", "master"):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", "玄関ホール", "ジム", 1200, 2300, "Ts-45（搬入兼用）"),
                ("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"),
                ("1F", "廊下（中央）", "廊下（北）", CW, 2200, ""), ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"),
                ("1F", "廊下（北）", "廊下（東）", CW, 2200, "")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "S", 2000, 650, 2000, "AW-13")]
    # ---- 2F
    yh0, yh1 = yC1 - 100 - CW, yC1 - 100
    if not west_2f(p, xw0, xw1, Y3 - 100, yh0, yh1):
        return p
    if not west_n_2f(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if not F.bed_a(p, xc0, xc1, 100, yh0 - 100):
        return p
    cor(p, "2F", "ホール（2F）", (xc0, yh0, xc1, yh1), CW)
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", CW, 2200, "")]
    if not center_stair_block(p, "2F", xc0, xc1, yC1 + 100, Y3 - 100):
        return p
    if not center_north_block(p, "2F", xc0, xc1, Y3 + 100, D - 100):
        return p
    p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", CW, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", CW, 2200, ""),
                ("2F", "廊下（北）（2F）", "廊下（北西）", CW, 2200, "")]
    if not theater_r3(p, xe0, xe1, 100, Y3 - 100):
        return p
    if not two_bed_block(p, "2F", xe0, xe1, Y3 + 100, D - 100, "居室D", "居室C", "bed2F"):
        return p
    p.doors += [("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40"), ("2F", "廊下（北）（2F）", "廊下（東）（2F）", CW, 2200, "")]
    if F._has(p, "2F", "未割当（2F 東）"):
        p.doors.append(("2F", "廊下（東）（2F）", "未割当（2F 東）", 800, 2000, ""))
    if F._has(p, "2F", "未割当（2F 南東）"):
        p.doors.append(("2F", "シアター", "未割当（2F 南東）", 800, 2000, "（機材庫兼用）"))
    return p


def _nb(gen):
    def w(*a, **k):
        with nobattery(), gym17():
            return gen(*a, **k)
    w.__doc__, w.__name__ = gen.__doc__, gen.__name__
    return w


FAMILIES = {k: _nb(v) for k, v in {"T1": gen_T1, "T2": gen_T2, "T3": gen_T3, "T4": gen_T4, "T5": gen_T5, "T6": gen_T6, "N5": gen_N5}.items()}
