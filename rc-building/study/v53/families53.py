#!/usr/bin/env python3
"""【v5.3 スタディ（本番は v5.2）】v5.3 外形スタディの案の族（spec_v53study §2.2）。各関数はスパン（壁芯 mm）から Pat を組み立てる。組めないときは Pat.rej に理由。

  F0  v5.2（基準。layout_v52 の表をそのまま読む。校正用）
  F1  LDK 一体（西列）× 東列 2 段・シアター南（横長、機材収納を X3 側）。Y3 は全列共通、Y2 は中央列だけ
  F2  LDK 一体 × 東列の南北入れ替え（主寝室・居室C・階段を南、ジム・シアターを北）。線は 西＋中央の yW、中央＋東の yE
  F3  F1 のシアターを縦長に（前室・機材収納を X3 側の帯 1,300 に並べて居室A との緩衝）
  F4  F1 ＋ 南面中央（中央列）の欠き込み＝凹字。玄関ポーチを外形の内側へ
  F1n F1 と同じ配置で LDK の共有なし（参考: 共有の効果）
"""
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model53 import Pat, REQ, TOL, LDK_MIN, LDK_MAX, K_ZONE, a  # noqa: E402

BATTERY = True     # True: v5.3 の既定（蓄電室あり）。False: v5.4 の蓄電室なし（study/v54.py が切り替える）。gym_depth・gym_cell・model53.check が参照
R25 = lambda v: int(round(v / 25.0) * 25)              # noqa: E731
C25 = lambda v: int(math.ceil(v / 25.0 - 1e-9) * 25)   # noqa: E731
MECH = [  # v5.2 の機械室機器（機械室 2,700×3,850 の南西隅からの相対位置 mm、z0、kg）。spec mech_rooms.equipment と同じ
    ((50, 50, 2350, 950), 2300, 250), ((50, 1050, 1000, 1950), 2200, 120), ((1100, 1050, 2050, 1950), 2200, 120),
    ((50, 2500, 950, 3800), 0, 180), ((50, 1750, 650, 2400), 0, 150), ((1050, 3200, 1650, 3800), 0, 200),
    ((2450, 50, 2700, 650), 900, 50), ((2450, 1050, 2700, 1650), 900, 60)]


def mech_equipment(rect):
    x0, y0, x1, y1 = rect
    sx, sy = (x1 - x0) / 2700.0, (y1 - y0) / 3850.0
    return [((x0 + a0 * sx, y0 + b0 * sy, x0 + a1 * sx, y0 + b1 * sy), z0, kg) for (a0, b0, a1, b1), z0, kg in MECH]


def _link(p, f, A, B):
    p.open_links = getattr(p, "open_links", []) + [(f, A, B)]


def _has(p, f, name):
    return any(r["floor"] == f and r["name"] == name for r in p.rooms)


# ================================================================== F0（v5.2 の再現）
def gen_F0():
    import json
    from types import SimpleNamespace
    # v5.4: 基準 F0 は v5.2 のまま（docs/history/layout_v52.json から読む。src/layout_v52.py は v5.4 で layout_v54.py に、v5.5 で layout_v55.py になった）
    hist = json.load(open(os.path.join(os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2])), "docs", "history", "layout_v52.json"), encoding="utf-8"))
    LV = SimpleNamespace(**hist["layout_v52"])
    LV.ROOMS = [(n, f, tuple(r), hb, k) for n, f, r, hb, k in LV.ROOMS]
    p = Pat("F0", dict(W=LV.GRID_X[0], C=LV.GRID_X[1], E=LV.GRID_X[2], D=LV.D), "v5.2（基準）")
    W, D = LV.W, LV.D
    p.outline = {"1F": [(0, 0, W, D)], "2F": [(0, 0, W, D)]}
    gx, gy = LV.GX, LV.GY
    for x in gx[1:3]:
        p.lines.append(("y", x, 0, D, ("1F", "2F")))
    for y in gy[1:3]:
        p.lines.append(("x", y, 0, W, ("1F", "2F")))
    role = {"リビング・ダイニング": "ldk", "キッチン": "ldk", "洗面・脱衣": "wash", "浴室": "bath", "ランドリー": "laundry",
            "玄関ホール": "hall", "PS・DS": "ps", "トイレ（手洗い付）": "toilet", "ジム": "gym", "蓄電室": "battery", "階段": "stair",
            "主寝室": "bed", "居室1": "bed", "居室A": "bed", "居室B": "bed", "居室C": "bed", "居室D": "bed", "図書室": "lib",
            "シアター": "theater", "前室（音響ロック）": "ante", "機械室": "mech", "機材収納（シアター）": "av"}
    seen = {}
    for name, f, rect, hab, kind in LV.ROOMS:
        seen.setdefault((f, name), []).append(rect)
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
    p.mech_equipment = [(tuple(e[3]), e[5], e[6]) for e in hist["mech_rooms"]["equipment"] if e[1] == "機械室"]      # v5.2 の機器（MC-9 を含まない）
    return p


# ================================================================== 部品
def ldk_depth(Wi, share=True):
    """LDK 一体の奥行（25 刻み）。共有あり: 35.87m² 以上、共有なし: LD 21.078＋K 17.696（各 −0.1 畳）以上。"""
    tgt = LDK_MIN if share else (21.078 - TOL + 17.696 - TOL)
    return max(C25(tgt * 1e6 / Wi), 3850 + 2400)


def ldk_west(p, x0, x1, y1, share=True):
    """西列南の LDK 一体（y100〜y1）: キッチンの島ゾーン（北、幅×3,850、背面カウンターは北の RC 線）＋LD（南）。"""
    Wi = x1 - x0
    if Wi < K_ZONE[0]:
        p.rej.append(f"西列の内法 {Wi} < 4,600（島 2,400＋通路 1,100×2）")
        return False
    ar = Wi * (y1 - 100) / 1e6
    if ar > (LDK_MAX if share else 39.0) + 1e-6:
        p.rej.append(f"LDK {ar:.2f} が上限を超える（列の奥行が余る）")
        return False
    p.add("LDK", "1F", (x0, 100, x1, y1), "ldk", True)
    p.kzone = (x0, y1 - 3850, x1, y1)
    p.share_mode = share
    p.win += [("1F", "LDK", "S", 2100, 2000, 700, "AW-LS", x0 + 1850), ("1F", "LDK", "W", 2100, 2000, 700, "AW-LW", 100 + 1850),
              ("1F", "LDK", "W", 1500, 1000, 1100, "AW-10 キッチン", y1 - 1925)]
    return True


def wet_block(p, x0, x1, y0, y1):
    """西列北の水回り: 浴室（北西）・洗面脱衣（浴室の南）・ランドリー（東、幅 ≧1,700）。洗面が 6.5 を超える分は 収納（脱衣）。
    区画が深すぎるときは南（LDK 側）に パントリー（全幅、奥行 ≧700、キッチンから入る）を取る。"""
    Wi = x1 - x0

    def fit(Nw):
        best = None
        for wb in range(1800, Wi - 1800 + 1, 50):
            lw = Wi - wb - 100
            if lw < 1700 or not (7.0 <= lw * Nw / 1e6 <= 10.0):
                continue
            for bd in range(1800, Nw - 1400 + 1, 25):
                ab = wb * bd / 1e6
                if abs(ab - 8.10) > TOL:
                    continue
                sd = Nw - bd - 100
                store = 0
                if wb * sd / 1e6 > 6.5:
                    sd2 = int(6.5e6 / wb // 25 * 25)
                    store = Nw - bd - 100 - sd2 - 100
                    if store < 600:
                        continue
                    sd = sd2
                if sd < 1300 or wb * sd / 1e6 < 4.5:
                    continue
                cand = (abs(ab - 8.10) + 0.05 * (store > 0) + 0.0001 * abs(wb - 2800), wb, bd, sd, store, lw)
                best = min(best, cand) if best else cand
        return best
    pan = 0
    best = fit(y1 - y0)
    if not best:
        for pan in range(700, y1 - y0 - 4000, 50):
            best = fit(y1 - y0 - pan - 100)
            if best:
                break
    if not best:
        p.rej.append(f"水回り（{Wi}×{y1 - y0}）が入らない")
        return False
    if pan:
        p.add("パントリー", "1F", (x0, y0, x1, y0 + pan), "aux")
        p.doors.append(("1F", "LDK", "パントリー", 900, 2000, "引戸"))
        y0 = y0 + pan + 100
    _, wb, bd, sd, store, lw = best
    p.add("浴室", "1F", (x0, y1 - bd, x0 + wb, y1), "bath")
    p.add("洗面・脱衣", "1F", (x0, y1 - bd - 100 - sd, x0 + wb, y1 - bd - 100), "wash")
    if store:
        p.add("収納（脱衣）", "1F", (x0, y0, x0 + wb, y0 + store), "aux")
        p.doors.append(("1F", "洗面・脱衣", "収納（脱衣）", 600, 2000, ""))
    p.add("ランドリー", "1F", (x0 + wb + 100, y0, x1, y1), "laundry")
    p.doors += [("1F", "ランドリー", "洗面・脱衣", 800, 2000, "D-45 引戸"), ("1F", "洗面・脱衣", "浴室", 800, 2000, "UB 折戸")]
    if not pan:
        p.doors.append(("1F", "LDK", "ランドリー", 900, 2000, "引戸（キッチン↔ランドリー）"))
    else:
        _link(p, "1F", "パントリー", "ランドリー")
    p.win.append(("1F", "ランドリー", "N", 1400, 800, 1500, "AW-14"))
    return True


def genkan_block(p, x0, x1, y0, ytop, cx):
    """中央列南の玄関（区画の内法 y0〜ytop）: 玄関収納 1,000×1,950・土間（幅 Ci−1,100）×1,700・式台 ×350・
    玄関ホール 4 畳（主部 Ci×h ＋ 北のコア廊下 cx=(cx0,cx1) へつなぐ接続部）。接続部の両側は 収納（ホール西／東）。"""
    Ci = x1 - x0
    if Ci < 3500:
        p.rej.append("中央列の内法 < 3,500（玄関）")
        return None
    yh = y0 + 2050                       # 式台の北端＝ホールの南端
    cw = cx[1] - cx[0]
    h = None
    for hh in range(1200, 2600, 25):
        rest = ytop - (yh + hh)
        ar = (Ci * hh + cw * max(rest, 0)) / 1e6
        if abs(ar - 6.48) <= TOL and (rest == 0 or rest >= 700):
            h = hh
            break
    sep = False
    if h is None:                         # 接続部を ホールに数えると 4 畳を超える → 接続部は 廊下（ホール北）
        h = C25((6.48 - TOL) * 1e6 / Ci)
        if abs(Ci * h / 1e6 - 6.48) > TOL or not (ytop - (yh + h) == 0 or ytop - (yh + h) >= 700):
            p.rej.append(f"玄関ホール 4 畳（中央列 {Ci}×{ytop - yh}）が取れない")
            return None
        sep = ytop - (yh + h) > 0
    rest = ytop - (yh + h)
    p.add("玄関収納", "1F", (x0, y0, x0 + 1000, y0 + 1950), "aux")
    p.add("玄関土間", "1F", (x0 + 1100, y0, x1, y0 + 1700), "genkan")
    p.add("式台", "1F", (x0 + 1100, y0 + 1700, x1, yh), "genkan")
    hall = [(x0, yh, x1, yh + h)] + ([(cx[0], yh + h, cx[1], ytop)] if rest and not sep else [])
    p.add("玄関ホール", "1F", hall, "hall")
    if sep:
        p.add("廊下（ホール北）", "1F", (cx[0], yh + h, cx[1], ytop), "circ")
        _link(p, "1F", "玄関ホール", "廊下（ホール北）")
        p.hall_conn = "廊下（ホール北）"
    p.doors += [("1F", "玄関土間", "式台", 2000, 0, ""), ("1F", "式台", "玄関ホール", 2000, 0, ""), ("1F", "玄関ホール", "玄関収納", 800, 2000, "")]
    p.extdoors.append(("1F", "S", 1100, 2300, "SD-1 玄関ドア", "玄関土間"))
    if rest:
        for nm, q in (("収納（ホール西）", (x0, yh + h + 100, cx[0] - 100, ytop)), ("収納（ホール東）", (cx[1] + 100, yh + h + 100, x1, ytop))):
            if q[2] - q[0] >= 600:
                p.add(nm, "1F", q, "aux")
                p.doors.append(("1F", "玄関ホール", nm, min(800, q[2] - q[0] - 100), 2000, ""))
            elif q[2] - q[0] > 0:
                p.rej.append("ホールの接続部の脇に半端な隙間（<600）")
                return None
    p.hall_main = (x0, yh, x1, yh + h)
    return p.hall_main


def toilet_dims(Ci):
    tw = Ci - 2100
    td = C25(3.57e6 / tw) if tw > 0 else 0
    if tw > 0 and not (3.5 <= tw * td / 1e6 <= 3.8):
        td = R25(3.6e6 / tw)
    return tw, td


def core_depth(Ci):
    tw, td = toilet_dims(Ci)
    return max(td, 1875)


def core_block(p, f, x0, x1, y0, y1, corridor_east=False):
    """中央列中段のコア: PS・DS 800×1,875＋収納、廊下（中央）1,100、トイレ（幅 Ci−2,100）＋収納。corridor_east で廊下を X3 側へ。"""
    Ci, Mc = x1 - x0, y1 - y0
    tw, td = toilet_dims(Ci)
    if not (1300 <= tw <= 1700):
        p.rej.append(f"コアの幅 {Ci} でトイレ幅 {tw} が 1,300〜1,700 の外")
        return False
    if Mc < max(td, 1875):
        p.rej.append(f"コアの奥行 {Mc} < トイレ {td}")
        return False
    sfx = "" if f == "1F" else "（2F）"
    if corridor_east:
        xs = dict(ps=(x0, x0 + 800), toilet=(x0 + 900, x0 + 900 + tw), cor=(x1 - 1100, x1))
    else:
        xs = dict(ps=(x0, x0 + 800), cor=(x0 + 900, x0 + 2000), toilet=(x0 + 2100, x1))
    cor = f"廊下（中央）{sfx}"
    p.add("PS・DS", f, (xs["ps"][0], y0, xs["ps"][1], y0 + 1875), "ps")
    p.add(cor, f, (xs["cor"][0], y0, xs["cor"][1], y1), "circ")
    p.add("トイレ（手洗い付）", f, (xs["toilet"][0], y0, xs["toilet"][1], y0 + td), "toilet")
    p.doors.append((f, cor, "トイレ（手洗い付）", 800, 2000, "D-45"))
    if Mc - 1875 - 100 >= 500:
        p.add(f"収納（PS 北）{sfx}", f, (xs["ps"][0], y0 + 1975, xs["ps"][1], y1), "aux")
    if Mc - td - 100 >= 500:
        p.add(f"収納（トイレ北）{sfx}", f, (xs["toilet"][0], y0 + td + 100, xs["toilet"][1], y1), "aux")
    if corridor_east:
        # PS・収納（PS 北）は トイレ北の収納（または トイレ内の点検口）から。収納（トイレ北）は廊下から
        _link(p, f, "PS・DS", "トイレ（手洗い付）")
        if _has(p, f, f"収納（PS 北）{sfx}"):
            _link(p, f, f"収納（PS 北）{sfx}", f"収納（トイレ北）{sfx}" if _has(p, f, f"収納（トイレ北）{sfx}") else "トイレ（手洗い付）")
        if _has(p, f, f"収納（トイレ北）{sfx}"):
            p.doors.append((f, cor, f"収納（トイレ北）{sfx}", 700, 2000, ""))
    else:
        p.doors.append((f, cor, "PS・DS", 600, 2000, "点検扉"))
        if _has(p, f, f"収納（PS 北）{sfx}"):
            p.doors.append((f, cor, f"収納（PS 北）{sfx}", 700, 2000, ""))
        if _has(p, f, f"収納（トイレ北）{sfx}"):
            p.doors.append((f, cor, f"収納（トイレ北）{sfx}", 700, 2000, ""))
    return True


def north_c_block(p, f, x0, x1, y0, y1, bed, key, both=False):
    """中央列北: 廊下（北）（南、幅 1,100〜1,600）＋寝室（東寄り）＋収納（西＝X2 側の緩衝 ≧600）。
    both で東（X3 側）にも 収納 ≧600（F2: 東がジム／シアター）。区画が深いときは廊下を広げて寝室の面積を合わせる。"""
    sfx = "" if f == "1F" else "（2F）"
    lo, hi = REQ[key]
    tgt = 8.10 if key == "bed1F" else 9.30
    wmin = 2100 if key == "bed1F" else 2400
    wmax = x1 - x0 - (1400 if both else 700)
    best = None
    for cw in range(1100, 1601, 50):
        dN = y1 - (y0 + cw + 100)
        for w in range(wmin, wmax + 1, 50):
            ar = w * dN / 1e6
            if lo <= ar <= hi and (best is None or abs(ar - tgt) < abs(best[1] - tgt) - 1e-9):
                best = (w, ar, cw)
        if best:
            break
    if not best:
        p.rej.append(f"{f} {bed}（中央列北 {x1 - x0}×{y1 - y0}{'・両側収納' if both else ''}）が入らない")
        return False
    w, _, cw = best
    xe = x1 - 700 if both else x1
    p.add(f"廊下（北）{sfx}", f, (x0, y0, x1, y0 + cw), "circ")
    p.add(bed, f, (xe - w, y0 + cw + 100, xe, y1), "bed", True)
    p.add(f"収納（{bed}）", f, (x0, y0 + cw + 100, xe - w - 100, y1), "aux")
    p.doors += [(f, f"廊下（北）{sfx}", bed, 800, 2000, "D-50"), (f, bed, f"収納（{bed}）", 800, 2000, "引戸")]
    if both:
        p.add(f"収納（{bed} 東）", f, (xe + 100, y0 + cw + 100, x1, y1), "aux")
        p.doors.append((f, bed, f"収納（{bed} 東）", 600, 2000, "引戸"))
    p.win.append((f, bed, "N", 1600, 1100, 800, "AW"))
    return True


def stair_bed_block(p, f, x0, x1, y0, y1, bed, key, entry="S"):
    """東列の階段区画: 廊下（東）1,100（entry 側）＋階段 2,500×(3,450〜3,950)（X3 側）＋寝室（東端）＋収納（間、≧300）。
    entry='S': 廊下が南・階段と寝室が北（v5.2 と同じ）。entry='N': 廊下が北・階段と寝室が南（F2）。
    階段の奥の余り ≧600 は 収納（階段奥）。寝室と階段の間の 100〜299 は LGS のふかし（室にしない）。"""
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
    if entry == "S":
        cor, st = (x0, y0, x1, y0 + 1100), (x0, y0 + 1100, x0 + 2500, y0 + 1100 + sl)
        bed_y, stx = (y0 + 1200, y1), (x0 + 1250, y0 + 1100)
        sto = (x0, y0 + 1100 + sl + 100, x0 + 2500, y1) if extra else None
    else:
        cor, st = (x0, y1 - 1100, x1, y1), (x0, y1 - 1100 - sl, x0 + 2500, y1 - 1100)
        bed_y, stx = (y0, y1 - 1200), (x0 + 1250, y1 - 1100)
        sto = (x0, y0, x0 + 2500, y1 - 1100 - sl - 100) if extra else None
    dB = bed_y[1] - bed_y[0]
    lo, hi = REQ[key]
    tgt = 8.10 if key == "bed1F" else 9.30
    best = None
    for w in range(2100 if key == "bed1F" else 2400, Ei - 2600 + 1, 50):
        ar = w * dB / 1e6
        if lo <= ar <= hi and (best is None or abs(ar - tgt) < abs(best[1] - tgt)):
            best = (w, ar)
    if not best:
        p.rej.append(f"{f} {bed}（東列 幅 ≦{Ei - 2600}×{dB}）が入らない")
        return False
    w = best[0]
    cname = f"廊下（東）{sfx}"
    p.add(cname, f, cor, "circ")
    p.add("階段", f, st, "stair")
    p.stair_entry = stx
    _link(p, f, cname, "階段")
    p.add(bed, f, (x1 - w, bed_y[0], x1, bed_y[1]), "bed", True)
    gapw = (x1 - w - 100) - (x0 + 2600)
    if gapw >= 300:
        p.add(f"収納（{bed}）", f, (x0 + 2600, bed_y[0], x1 - w - 100, bed_y[1]), "aux")
        p.doors.append((f, bed, f"収納（{bed}）", 800, 2000, "引戸"))
    elif gapw > 0:
        p.notes.append(f"{f} {bed} と階段の間 LGS ふかし {gapw + 200}")
    if sto:
        p.add(f"収納（階段奥）{sfx}", f, sto, "aux")
        _link(p, f, "階段", f"収納（階段奥）{sfx}")
    p.doors.append((f, cname, bed, 800, 2000, "D-50"))
    p.win.append((f, bed, "S" if entry == "N" else "N", 1600, 1100, 800, "AW"))
    return True


def gym_depth(Ei):
    """ジム 32.40 ＋蓄電室の外形 2,250×2,100 が入る区画の奥行（25 刻みで 32.40±0.162 に入る最小）。
    BATTERY=False（v5.4・蓄電室なし）: ジム 32.40 だけが入る区画の奥行。"""
    if not BATTERY:
        d = C25(32.40 * 1e6 / Ei)
        return d if abs(Ei * d / 1e6 - 32.40) <= TOL else None
    d = C25((32.40 * 1e6 + 2250 * 2100) / Ei)
    g = (Ei * d - 2250 * 2100) / 1e6
    return d if abs(g - 32.40) <= TOL else None


def _gym_cell_nb(p, x0, x1, y0, y1, gd, at="S"):
    """v5.4（蓄電室なし）: ジムは矩形 Ei×gd。区画が 32.40±0.162 ならジムが全部。余り ≧700（rest_d≧600）は 未割当（1F 東）、
    400〜699 は 収納（ジム）、それ未満は LGS ふかし（死に代）。at='S': ジムが区画の南、'N': 北。"""
    Ei, Dc = x1 - x0, y1 - y0
    if abs(Ei * Dc / 1e6 - 32.40) <= TOL:
        gd = Dc
    if gd > Dc:
        p.rej.append(f"ジム {gd} が区画 {Dc} を超える")
        return False
    rest_d = Dc - gd - 100
    if at == "S":
        g = (x0, y0, x1, y0 + gd)
        rest = (x0, y0 + gd + 100, x1, y1)
    else:
        g = (x0, y1 - gd, x1, y1)
        rest = (x0, y0, x1, y1 - gd - 100)
    p.add("ジム", "1F", g, "gym", True)
    if gd == Dc:
        pass
    elif rest_d < 300:
        p.notes.append(f"1F ジムの余り {Dc - gd} は LGS ふかし")
    else:
        nm, rl = ("未割当（1F 東）", "spare") if rest_d >= 600 else ("収納（ジム）", "aux")
        p.add(nm, "1F", rest, rl)
        p.doors.append(("1F", "ジム", nm, 800, 2000, "ジム倉庫"))
    p.battery_outer = None
    return True


def gym_cell(p, x0, x1, y0, y1, gd, at="S"):
    """ジム（L 字）＋蓄電室（ジムの東端の外壁の角、内法 2,150×(2,000〜2,090)）。区画の奥行 Dc に対して:
    ジムが Dc 全部で 32.40±0.162 に入れば余りなし。入らなければジムの奥行 gd とし、余り ≧700 は 未割当（1F 東）、400〜699 は 収納（ジム）、
    それ未満は蓄電室を深くして吸収（4.1〜4.5）。at='S': ジムが区画の南、'N': 北（蓄電室はジムの北東＝外壁の角）。"""
    if not BATTERY:
        return _gym_cell_nb(p, x0, x1, y0, y1, gd, at)
    Ei, Dc = x1 - x0, y1 - y0
    bd = 2000
    rest_d = Dc - gd - 100
    if rest_d < 300:
        gd, ok = Dc, False
        for b in range(2000, 2095, 5):
            g = (Ei * Dc - 2250 * (b + 100)) / 1e6
            if abs(g - 32.40) <= TOL and 4.1 <= 2.15 * b / 1e3 <= 4.5:
                bd, ok = b, True
                break
        if not ok:
            p.rej.append(f"ジム区画の余り {Dc - gd} を吸収できない")
            return False
        rest = None
    if at == "S":
        gy0, gy1 = y0, y0 + gd
        rest = (x0, gy1 + 100, x1, y1) if gd < Dc else None
    else:
        gy0, gy1 = y1 - gd, y1
        rest = (x0, y0, x1, gy0 - 100) if gd < Dc else None
    if at == "S":       # 蓄電室はジムの北東（外壁 E の角）
        bo = (x1 - 2250, gy1 - bd - 100, x1, gy1)
        bi = (x1 - 2150, gy1 - bd, x1, gy1)
        g = [(x0, gy0, x1, gy1 - bd - 100), (x0, gy1 - bd - 100, x1 - 2250, gy1)]
    else:               # 蓄電室はジムの南東（外壁 E に接し、北のシアターの下を避ける）
        bo = (x1 - 2250, gy0, x1, gy0 + bd + 100)
        bi = (x1 - 2150, gy0, x1, gy0 + bd)
        g = [(x0, gy0 + bd + 100, x1, gy1), (x0, gy0, x1 - 2250, gy0 + bd + 100)]
    p.add("ジム", "1F", g, "gym", True)
    p.add("蓄電室", "1F", bi, "battery")
    p.doors.append(("1F", "ジム", "蓄電室", 900, 2000, "特定防火設備（ジム側へ外開き）"))
    if rest:
        nm, rl = ("未割当（1F 東）", "spare") if rest[3] - rest[1] >= 600 else ("収納（ジム）", "aux")
        p.add(nm, "1F", rest, rl)
        p.doors.append(("1F", "ジム", nm, 800, 2000, "ジム倉庫"))
    p.battery_outer = bo
    return True


def theater_cell(p, x0, x1, y0, y1, mode="H", ante="N"):
    """2F シアター区画。mode H（横長）: 機材収納 400 を X3 側（西）、シアター（幅 Ei−500）、廊下側（ante）の帯に 前室＋未割当（2F 東）。
    mode V（縦長）: X3 側の帯 1,300 に 前室（廊下側）＋機材収納、シアター（幅 Ei−1,400、奥行 ≧ 幅）、残りは 未割当（2F 東）。"""
    Ei, Se = x1 - x0, y1 - y0
    lo, hi = REQ["theater"]
    north = ante == "N"
    if mode == "H":
        wt = Ei - 500
        dt = C25(22.45e6 / wt)
        if not (lo <= wt * dt / 1e6 <= hi) or max(wt, dt) / min(wt, dt) > 1.4 or min(wt, dt) < 4000:
            p.rej.append(f"シアター（横長）{wt}×{dt} が不適")
            return False
        rest = Se - dt - 100
        if rest < 1500:
            p.rej.append(f"シアターの廊下側に前室の奥行 {rest} < 1,500")
            return False
        th = (x0 + 500, y0, x1, y0 + dt) if north else (x0 + 500, y1 - dt, x1, y1)
        av = (x0, th[1], x0 + 400, th[3])
        band = (y0 + dt + 100, y1) if north else (y0, y1 - dt - 100)
        wa = max(1600, int(math.ceil(3.6e6 / rest / 50) * 50))      # Ts-50（W1,000）がシアター（x0+500〜）に接する幅
        if not (3.5 <= wa * rest / 1e6 <= 5.0):
            p.rej.append(f"前室 {wa}×{rest} が 3.5〜5.0 の外")
            return False
        p.add("シアター", "2F", th, "theater")
        p.add("機材収納（シアター）", "2F", av, "av")
        p.add("前室（音響ロック）", "2F", (x0, band[0], x0 + wa, band[1]), "ante")
        if Ei - wa - 100 >= 600:
            p.add("未割当（2F 東）", "2F", (x0 + wa + 100, band[0], x1, band[1]), "spare")
        p.doors += [("2F", "前室（音響ロック）", "シアター", 1000, 2000, "Ts-50"), ("2F", "シアター", "機材収納（シアター）", 800, 2000, "")]
        return True
    wt = Ei - 1400
    if wt < 4000:
        p.rej.append(f"シアター（縦長）の幅 {wt} < 4,000")
        return False
    dt = C25(22.45e6 / wt)
    if not (lo <= wt * dt / 1e6 <= hi) or dt / wt > 1.4 or dt < wt:
        p.rej.append(f"シアター（縦長）{wt}×{dt} が不適（縦横比 1.0〜1.4）")
        return False
    if Se < dt:
        p.rej.append("シアター（縦長）が区画に入らない")
        return False
    th = (x0 + 1400, y0, x1, y0 + dt) if north else (x0 + 1400, y1 - dt, x1, y1)
    da = C25(4.2e6 / 1300)
    ante_r = (x0, y1 - da, x0 + 1300, y1) if north else (x0, y0, x0 + 1300, y0 + da)
    av = (x0, y0, x0 + 1300, y1 - da - 100) if north else (x0, y0 + da + 100, x0 + 1300, y1)
    p.add("シアター", "2F", th, "theater")
    p.add("前室（音響ロック）", "2F", ante_r, "ante")
    p.doors.append(("2F", "前室（音響ロック）", "シアター", 1000, 2000, "Ts-50"))
    if av[3] - av[1] >= 600:
        p.add("機材収納（シアター）", "2F", av, "av")
        p.doors.append(("2F", "シアター", "機材収納（シアター）", 800, 2000, ""))
    rest = Se - dt - 100
    if rest >= 600:
        sp = (x0 + 1400, y0 + dt + 100, x1, y1) if north else (x0 + 1400, y0, x1, y1 - dt - 100)
        p.add("未割当（2F 東）", "2F", sp, "spare")
    elif Se - dt > 1:
        p.rej.append("シアター（縦長）の奥に半端な隙間（<700）")
        return False
    return True


def west_2f(p, x0, x1, ytop, yh0, yh1):
    """2F 西列（LDK の上、区画は y100〜ytop）: 図書室（南西）＋未割当（2F 南西、避難用開閉窓）、
    廊下（西）（ホール（2F）と同じ y 帯 yh0〜yh1）、機械室（北東＝キッチンの上、2,700 前後×奥行）＋未割当（2F 西）。"""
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
    p.add("廊下（西）", "2F", (x0, yh0, x1, yh1), "circ")
    mr = (x1 - wm, yh1 + 100, x1, ytop)
    p.add("機械室", "2F", mr, "mech")
    p.mech_equipment = mech_equipment(mr)
    if wm < Wi:
        p.add("未割当（2F 西）", "2F", (x0, yh1 + 100, x1 - wm - 100, ytop), "spare")
        p.doors.append(("2F", "廊下（西）", "未割当（2F 西）", 800, 2000, ""))
        p.win.append(("2F", "未割当（2F 西）", "W", 1500, 1100, 800, "AW-9"))
    p.doors += [("2F", "廊下（西）", "図書室", 800, 2000, "D-50"), ("2F", "廊下（西）", "機械室", 1000, 2000, "MD-1")]
    p.win.append(("2F", "図書室", "S", 1600, 1100, 800, "AW"))
    return True


def west_n_2f(p, x0, x1, y0, y1, ycor=None):
    """2F 西列北（水回りの上）: 廊下（北西）1,100＋居室B（西）＋未割当（2F 北西）。
    ycor: 廊下の南端（中央列の 廊下（北）（2F）と X2 で接するよう揃える）。y0 との間 ≧600 は 未割当（2F 西北）。"""
    if ycor is not None and ycor > y0:
        if ycor - y0 - 100 < 600:
            p.rej.append("2F 西列北の廊下の南に半端な隙間")
            return False
        p.add("未割当（2F 西北）", "2F", (x0, y0, x1, ycor - 100), "spare")
        p.doors.append(("2F", "廊下（北西）", "未割当（2F 西北）", 800, 2000, ""))
        y0 = ycor
    dN = y1 - (y0 + 1200)
    lo, hi = REQ["bed2F"]
    W_ = x1 - x0
    wB = next((w for w in range(2400, W_ + 1, 50) if lo <= w * dN / 1e6 <= hi and (W_ - w - 100 >= 600 or w == W_)), None)
    if wB is None:
        p.rej.append(f"居室B（{W_}×{dN}）が入らない")
        return False
    p.add("廊下（北西）", "2F", (x0, y0, x1, y0 + 1100), "circ")
    p.add("居室B", "2F", (x0, y0 + 1200, x0 + wB, y1), "bed", True)
    if wB < W_:
        p.add("未割当（2F 北西）", "2F", (x0 + wB + 100, y0 + 1200, x1, y1), "spare")
        p.doors.append(("2F", "廊下（北西）", "未割当（2F 北西）", 800, 2000, ""))
        p.win.append(("2F", "未割当（2F 北西）", "N", 1600, 1100, 800, "AW"))
    p.doors.append(("2F", "廊下（北西）", "居室B", 800, 2000, "D-50"))
    p.win.append(("2F", "居室B", "N", 1600, 1100, 800, "AW"))
    return True


def bed_a(p, x0, x1, y0, y1):
    """2F 中央列南: 居室A（南面）。広すぎる分は 収納（居室A）（東＝X3 側）。"""
    lo, hi = REQ["bed2F"]
    d = y1 - y0
    if x1 - x0 < 2400 or (x1 - x0) * d / 1e6 < lo:
        p.rej.append(f"2F 居室A（{x1 - x0}×{d}）が小さい")
        return False
    w = x1 - x0
    if w * d / 1e6 > hi:
        w = next((ww for ww in range(x1 - x0 - 700, 2399, -50) if lo <= ww * d / 1e6 <= hi), None)
        if w is None:
            p.rej.append(f"2F 居室A（{x1 - x0}×{d}）が 6.5 畳を超え、収納で調整できない")
            return False
    p.add("居室A", "2F", (x0, y0, x0 + w, y1), "bed", True)
    if w < x1 - x0:
        p.add("収納（居室A）", "2F", (x0 + w + 100, y0, x1, y1), "aux")
        p.doors.append(("2F", "居室A", "収納（居室A）", 600, 2000, "引戸"))
    p.win.append(("2F", "居室A", "S", 1600, 1100, 800, "AW"))
    return True


# ================================================================== F1 / F3 / F4 / F1n
def gen_F1(W, C, E, D, share=True, theater="H", notch=0, fam="F1"):
    """東列 2 段（南: ジム＋蓄電室／シアター＋前室、北: 廊下・階段・主寝室／居室C）。Y3 は全列共通の東西 RC 線、
    Y2 は中央列だけ（玄関｜コア）。西列は LDK 一体（Y2 なし）。notch>0 で中央列の南を欠き込む（凹字、F4）。"""
    p = Pat(fam, dict(W=W, C=C, E=E, D=D, notch=notch, theater=theater, share=share), "")
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    L = ldk_depth(Wi, share)
    G = gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 32.40 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    # 中央列南: 1F 玄関（2,050＋ホール≧1,200＋接続部）／2F 居室A（≧9.06）＋ホール（2F）1,100
    dA = C25(REQ["bed2F"][0] * 1e6 / Ci)
    s_need = max(2050 + C25((6.48 - TOL) * 1e6 / Ci), dA + 100 + 1100)
    yC1 = 100 + notch + s_need + 100
    core_min = core_depth(Ci)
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
    if not ldk_west(p, xw0, xw1, Y3 - 100, share):
        return p
    if not wet_block(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if genkan_block(p, xc0, xc1, 100 + notch, yC1 - 100, (xc0 + 900, xc0 + 2000)) is None:
        return p
    if not core_block(p, "1F", xc0, xc1, yC1 + 100, Y3 - 100):
        return p
    if not north_c_block(p, "1F", xc0, xc1, Y3 + 100, D - 100, "居室1", "bed1F"):
        return p
    if not gym_cell(p, xe0, xe1, 100, Y3 - 100, G, "S"):
        return p
    if not stair_bed_block(p, "1F", xe0, xe1, Y3 + 100, D - 100, "主寝室", "bed1F", "S"):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", "玄関ホール", "ジム", 1200, 2300, "Ts-45（搬入兼用）"),
                ("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"), ("1F", "廊下（中央）", "廊下（北）", 1100, 2200, ""),
                ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸"),
                ("1F", "廊下（北）", "廊下（東）", 1100, 2200, "")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "S", 2000, 650, 2000, "AW-13"), ("1F", "ジム", "E", 1400, 650, 2000, "AW-15", 100 + G - 2100 - 900)]
    # ---- 2F
    if not west_2f(p, xw0, xw1, Y3 - 100, yC1 - 1200, yC1 - 100):
        return p
    if not west_n_2f(p, xw0, xw1, Y3 + 100, D - 100):
        return p
    if not bed_a(p, xc0, xc1, 100 + notch, yC1 - 1300):
        return p
    p.add("ホール（2F）", "2F", (xc0, yC1 - 1200, xc1, yC1 - 100), "circ")
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", 1100, 2200, "")]
    if not core_block(p, "2F", xc0, xc1, yC1 + 100, Y3 - 100):
        return p
    p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", 1100, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", 1100, 2200, "")]
    if not north_c_block(p, "2F", xc0, xc1, Y3 + 100, D - 100, "居室D", "bed2F"):
        return p
    p.doors.append(("2F", "廊下（北）（2F）", "廊下（北西）", 1100, 2200, ""))
    if not theater_cell(p, xe0, xe1, 100, Y3 - 100, theater, "N"):
        return p
    if not stair_bed_block(p, "2F", xe0, xe1, Y3 + 100, D - 100, "居室C", "bed2F", "S"):
        return p
    p.doors += [("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40"), ("2F", "廊下（北）（2F）", "廊下（東）（2F）", 1100, 2200, "")]
    if _has(p, "2F", "未割当（2F 東）"):
        p.doors.append(("2F", "廊下（東）（2F）", "未割当（2F 東）", 800, 2000, ""))
    if notch:
        p.notes.append(f"南面中央（中央列 x{X2}〜{X3}）を奥行 {notch} 欠き込み、玄関ポーチを外形の内側に")
    return p


def gen_F3(W, C, E, D):
    return gen_F1(W, C, E, D, True, theater="V", fam="F3")


def gen_F4(W, C, E, D, notch=1000):
    return gen_F1(W, C, E, D, True, theater="H", notch=notch, fam="F4")


def gen_F1n(W, C, E, D):
    return gen_F1(W, C, E, D, share=False, fam="F1n")


# ================================================================== F2（東列の南北入れ替え）
def gen_F2(W, C, E, D, share=True):
    """東列: 南の区画 = 階段（X3 側、入口は北）＋主寝室／居室C（南面）＋廊下（東、北 1,100）。北の区画 = ジム（北、蓄電室は北東の角）／シアター＋前室（前室は南＝廊下側）。
    中央列: 南の区画（玄関。ホールの接続部を X3 沿いに北へ伸ばし、コアの廊下（X3 側）と 廊下（東）に接続）。
    RC 線: 西＋中央の yW（LDK｜水回り・コア｜中央北）、中央＋東の yE（玄関｜コア・東南｜東北）。"""
    p = Pat("F2", dict(W=W, C=C, E=E, D=D, share=share), "")
    X2, X3, X = W, W + C, W + C + E
    xw0, xw1, xc0, xc1, xe0, xe1 = 100, X2 - 100, X2 + 100, X3 - 100, X3 + 100, X - 100
    Wi, Ci, Ei = xw1 - xw0, xc1 - xc0, xe1 - xe0
    L = ldk_depth(Wi, share)
    G = gym_depth(Ei)
    if G is None:
        p.rej.append(f"ジム 32.40 が東列 {Ei} で ±0.1 畳に入らない")
        return p
    yW = 100 + L + 100
    yE = D - 100 - G - 100
    # 2F 居室C は南の区画（yE−200）に: 廊下 1,100＋居室（奥行 yE−200−1,200）
    if yE - 200 < 4550:
        p.rej.append(f"東列南の区画 {yE - 200} < 4,550（階段＋廊下）")
        return p
    yC2 = max(yW, yE + 200 + core_depth(Ci))       # 中央列の北の線（西列の yW より北にずれてよい＝段違いの壁）
    if yC2 > yW and yC2 - yW < 700:
        yC2 = yW + 700
    p.outline = {f: [(0, 0, X, D)] for f in ("1F", "2F")}
    fl = ("1F", "2F")
    if yC2 == yW:
        p.lines += [("y", X2, 0, D, fl), ("y", X3, 0, D, fl), ("x", yW, 0, X3, fl), ("x", yE, X2, X, fl)]
    else:
        p.lines += [("y", X2, 0, D, fl), ("y", X3, 0, D, fl), ("x", yW, 0, X2, fl), ("x", yC2, X2, X3, fl), ("x", yE, X2, X, fl)]
    p.grid = dict(X=[0, X2, X3, X], yW=yW, yC2=yC2, yE=yE)
    if not ldk_west(p, xw0, xw1, yW - 100, share):
        return p
    if not wet_block(p, xw0, xw1, yW + 100, D - 100):
        return p
    if genkan_block(p, xc0, xc1, 100, yE - 100, (xc1 - 1100, xc1)) is None:
        return p
    if not core_block(p, "1F", xc0, xc1, yE + 100, yC2 - 100, corridor_east=True):
        return p
    if not north_c_block(p, "1F", xc0, xc1, yC2 + 100, D - 100, "居室1", "bed1F", both=True):
        return p
    if not stair_bed_block(p, "1F", xe0, xe1, 100, yE - 100, "主寝室", "bed1F", entry="N"):
        return p
    if not gym_cell(p, xe0, xe1, yE + 100, D - 100, G, "N"):
        return p
    p.doors += [("1F", "玄関ホール", "LDK", 1200, 2200, "GD-1 ガラス引戸"), ("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（東）", 1100, 2200, ""),
                ("1F", getattr(p, "hall_conn", "玄関ホール"), "廊下（中央）", 1100, 2200, "開口＋GD-2"), ("1F", "廊下（東）", "ジム", 1200, 2300, "Ts-45（搬入兼用）"),
                ("1F", "廊下（中央）", "廊下（北）", 1100, 2200, ""), ("1F", "廊下（北）", "ランドリー", 900, 2000, "引戸")]
    p.win += [("1F", "ジム", "E", 2200, 650, 2000, "AW-11"), ("1F", "ジム", "N", 2000, 650, 2000, "AW-13")]
    if not west_2f(p, xw0, xw1, yW - 100, yE - 1200, yE - 100):
        return p
    if not west_n_2f(p, xw0, xw1, yW + 100, D - 100, ycor=yC2 + 100 if yC2 > yW else None):
        return p
    if not bed_a(p, xc0, xc1, 100, yE - 1300):
        return p
    p.add("ホール（2F）", "2F", (xc0, yE - 1200, xc1, yE - 100), "circ")
    p.doors += [("2F", "ホール（2F）", "居室A", 800, 2000, "D-50"), ("2F", "ホール（2F）", "廊下（西）", 1100, 2200, ""),
                ("2F", "ホール（2F）", "廊下（東）（2F）", 1100, 2200, "")]
    if not core_block(p, "2F", xc0, xc1, yE + 100, yC2 - 100, corridor_east=True):
        return p
    p.doors += [("2F", "廊下（中央）（2F）", "ホール（2F）", 1100, 2200, ""), ("2F", "廊下（中央）（2F）", "廊下（北）（2F）", 1100, 2200, "")]
    if not north_c_block(p, "2F", xc0, xc1, yC2 + 100, D - 100, "居室D", "bed2F", both=True):
        return p
    p.doors.append(("2F", "廊下（北）（2F）", "廊下（北西）", 1100, 2200, ""))
    if not stair_bed_block(p, "2F", xe0, xe1, 100, yE - 100, "居室C", "bed2F", entry="N"):
        return p
    if not theater_cell(p, xe0, xe1, yE + 100, D - 100, "H", ante="S"):
        return p
    p.doors.append(("2F", "廊下（東）（2F）", "前室（音響ロック）", 1000, 2000, "Ts-40"))
    if _has(p, "2F", "未割当（2F 東）"):
        p.doors.append(("2F", "廊下（東）（2F）", "未割当（2F 東）", 800, 2000, ""))
    return p


FAMILIES = {"F1": gen_F1, "F2": gen_F2, "F3": gen_F3, "F4": gen_F4, "F1n": gen_F1n}
