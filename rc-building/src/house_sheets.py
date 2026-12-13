"""河沿要（仮称）図面シート。すべて house.House モデルから生成する。"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon, box as sbox

from cadlib import Sheet, _text_width, _wrap
from sheetlib import T, emit, hdim, vdim, door_symbol, window_symbol, opening_tag, side_panel, uv_fn
from views import VIEWS, iter_lines, iter_polygons, project
import performance as PF

TATAMI = 1.62


def tp(h, z):
    return h.gl_tp + z / 1000.0


# ================================================================ helpers
def fit(h, sh, center_paper, margin=0):
    """敷地の外接矩形の中心を用紙上 center_paper に置く。"""
    x0, y0, x1, y1 = h.site_gross.bounds       # v4.22: 寄付地を含む旧境界の外接矩形（用紙上の配置を保つ）
    return T(sh, ((x0 + x1) / 2, (y0 + y1) / 2), center_paper)

def frame(h, number, title, scale, label=None):
    sh = Sheet(number, title, scale, h.spec["project"], scale_label=label)
    sh.frame()
    return sh


def grid(h, sh, t, ext=2300, r=3.6):
    R = r * sh.S
    for x, n in zip(h.gx, h.gx_names):
        sh.line(t(x, -ext + R), t(x, h.D + ext - R), "A-GRID")
        sh.grid_bubble(t(x, -ext), n, r)
        sh.grid_bubble(t(x, h.D + ext), n, r)
    for y, n in zip(h.gy, h.gy_names):
        sh.line(t(-ext + R, y), t(h.W + ext - R, y), "A-GRID")
        sh.grid_bubble(t(-ext, y), n, r)
        sh.grid_bubble(t(h.W + ext, y), n, r)


def plan_dims(h, sh, t, floor):
    o = h.outer_dims()
    for side in ("S", "W"):
        ops = [op for op in h.openings(floor=floor, exterior=True) if op.side == side]
        pts = sorted({*h.gx, *[op.u0 for op in ops], *[op.u1 for op in ops]}) if side == "S" else \
            sorted({*h.gy, *[op.u0 for op in ops], *[op.u1 for op in ops]})
        if side == "S":
            hdim(sh, t, pts, -900)
            hdim(sh, t, h.gx, -1450)
            hdim(sh, t, [o[0], o[2]], -2000)
        else:
            vdim(sh, t, pts, -900)
            vdim(sh, t, h.gy, -1450)
            vdim(sh, t, [o[1], o[3]], -2000)
    hdim(sh, t, h.gx, h.D + 1200)
    vdim(sh, t, h.gy, h.W + 1200)


def _equip_by_id(h, prefix):
    return [e for e in h.spec["mech_rooms"]["equipment"] if e[0].startswith(prefix)]


def ob1_draw(h, sh, t, note=True):
    """屋外蓄電池 OB-1（v5.5: 21kWh 級×2 台・カーポート東脇・架台 FGL+1,200・基礎・点検ステップ・ガードパイプ・給電線 battery_feed）。A-02X・A-02Z の配置図に描く。"""
    ob = h.outdoor_battery()
    for u in ob["units"]:
        x0, y0, x1, y1 = u["rect"]
        sh.hatch_polys([sbox(*t(x0, y0), *t(x1, y1))], solid=True, color=1, layer="E-BATT")
        sh.rect(*t(x0, y0), *t(x1, y1), "E-BATT")
    px0, py0, px1, py1 = ob["pad"]
    sh.rect(*t(px0, py0), *t(px1, py1), "E-BATT", lineweight=25)
    sx0, sy0, sx1, sy1 = ob["step"]
    sh.rect(*t(sx0, sy0), *t(sx1, sy1), "E-BATT", lineweight=18)
    sh.pline([t(*p) for p in ob["guard"]], "E-BATT", linetype="DASHED", lineweight=25)
    sh.pline(t.pts(h.spec["lifeline"]["power"]["battery_feed"]), "E-POWER", lineweight=25)
    if note:
        sh.text(f"屋外蓄電池 OB-1（{ob['nominal_kwh']}kWh 級・LFP・{len(ob['units'])} 台、架台 FGL+{ob['base_z']:,}）", t(23350, -14700), 1.4, "A-TEXT", "BOTTOM_CENTER")


def gym_clearance_draw(h, sh, t):
    """搬入動線 R1・R2（A-FLOW）。v5.4 蓄電室の撤去で離隔帯は廃止。"""
    gl = h.spec["gym_layout"]["lanes"]
    r1, r2 = gl["R1"], gl["R2"]
    xm, yc = (r2[0] + r2[2]) / 2, (r1[1] + r1[3]) / 2
    pts = [(r1[0] + 150, yc), (xm, yc), (xm, r2[3] - 250)]
    sh.pline([t(*p) for p in pts], "A-FLOW")
    ex, ey = t(*pts[-1])
    a = 0.9 * sh.S
    sh.line((ex, ey), (ex - a * 0.5, ey - a), "A-FLOW")
    sh.line((ex, ey), (ex + a * 0.5, ey - a), "A-FLOW")
    sh.text("搬入 R1 W1,300 → R2 W900", t(10000, yc + 120), 1.2, "A-FLOW", "BOTTOM_CENTER")


def _swing_leaf(sh, t2, hinge, open_dir, closed_dir, width, scale):
    """詳細図（縮尺 scale）の開き戸: 蝶番 hinge、開いた戸 open_dir、閉じた戸 closed_dir は単位ベクトル（建物座標）。"""
    hp = t2(*hinge)
    R = width / scale * sh.S
    sh.line(hp, (hp[0] + open_dir[0] * R, hp[1] + open_dir[1] * R), "A-DOOR", lineweight=35)
    a0 = math.degrees(math.atan2(closed_dir[1], closed_dir[0])) % 360
    a1 = math.degrees(math.atan2(open_dir[1], open_dir[0])) % 360
    sh.arc(hp, R, a0, a1, "A-DOOR") if (a1 - a0) % 360 == 90 else sh.arc(hp, R, a1, a0, "A-DOOR")


def _mech_floor(mr, room):
    """機器の階（v4.47）: 「機械室」は mech_rooms.floor（2F）。"""
    return mr.get("floor", "1F") if room == "機械室" else "1F"


def _rc_strip(h, sh, t2, floor, wname, win, scale):
    """詳細図に RC 壁（wname）の帯を窓 win で切り取って描く（開口は抜く）。"""
    w = h.rc_walls[floor][wname]
    x0, y0, x1, y1 = win
    lo, hi = (x0, x1) if w.axis == "x" else (y0, y1)
    u = max(w.a, lo)
    gaps = sorted((op.u0, op.u1) for op in w.openings) + [(hi, hi)]
    for a_, b_ in gaps:
        a_ = min(a_, hi)
        if a_ > u:
            if w.axis == "x":
                sh.rect(*t2(u, w.c - w.t / 2), *t2(a_, w.c + w.t / 2), "A-CUT", lineweight=35)
            else:
                sh.rect(*t2(w.c - w.t / 2, u), *t2(w.c + w.t / 2, a_), "A-CUT", lineweight=35)
        u = max(u, b_)


def machine_battery_detail(h, sh, number_xy, scale=100, floor="1F"):
    """差込みの拡大詳細（v5.0）。v5.4 は 2F のみ（蓄電室の拡大詳細は撤去）。floor="2F" は 2F 機械室（西中央。天吊りは破線・MD-1 の軌跡・SO-1・PS-M・SX・SR・SF の記号。A-04）。
    number_xy＝見出しの用紙座標。縮尺 1:scale（本図は 1:100）。室・扉・機器・スリーブはすべて spec の mech_rooms から読む。位置はいずれも仮置き（要確認）。戻り値: 枠の下端（用紙 y）。"""
    mr = h.spec["mech_rooms"]
    assert floor == "2F"
    mrm = next(r for r in h.rooms if r.floor == "2F" and r.name == "機械室")
    wins = [(f"機械室（2F W-M 東 {mrm.area:.2f}m²）― 天吊りは破線・MD-1・SO-1・PS-M・MC-9 排煙用予備電源・屋上フード SR（1:{scale}）", (1800, 4600, 5900, 9100))]
    sh.text(f"拡大詳細 1:{scale}", (number_xy[0], number_xy[1] - 3), 2.0, "A-TEXT", paper=True)
    top = number_xy[1] - 8
    left0 = number_xy[0]
    left = left0
    bottom = top - max((w_[1][3] - w_[1][1]) for w_ in wins) / scale - 4
    for title, win in wins:
        x0, y0, x1, y1 = win
        pw, ph = (x1 - x0) / scale, (y1 - y0) / scale

        class _T:
            def __init__(self, top_):
                self.top = top_

            def __call__(self, u, v, _t=None):
                return sh.P(left + 2 + (u - x0) / scale, self.top - 2 - (y1 - v) / scale)
        t2 = _T(top)
        sh.text(title, (left + 1, top + 1.0), 1.1, "A-TEXT", paper=True)
        sh.rect(*sh.P(left, top - ph - 4), *sh.P(left + pw + 4, top), "G-TABLE")
        sh.text(f"機械室 {mrm.area:.2f}m²（2F）", t2(3350, 7300), 1.2, "A-ROOM", "MIDDLE_CENTER")
        sh.text("DS", t2(5300, 5800), 0.9, "A-ROOM", "MIDDLE_CENTER")
        for wn in ("X2", "Y2", "Y3"):
            _rc_strip(h, sh, t2, "2F", wn, win, scale)
        for w in h.walls:                                              # 西の二重壁 D-55（t200）
            if w.cat == "partition" and w.floor == "2F" and w.axis == "y" and abs(w.c - 1900) < 1:
                sh.rect(*t2(w.c - w.t / 2, w.a), *t2(w.c + w.t / 2, w.b), "A-CUT-LGS")
        for did, room, op in h.mech_doors:                         # 機械室の扉 MD-1（X2、機械室＝西側へ内開き。蝶番は u0）
            _swing_leaf(sh, t2, (op.wall.c - h.t / 2, op.u0), (-1, 0), (0, 1), op.width, scale)
            sh.text(f"{did} W{op.width:.0f} 内開き", t2(op.wall.c + h.t / 2 + 200, (op.u0 + op.u1) / 2), 1.0, "A-TEXT", "MIDDLE_LEFT")
        for sid, fl_, (sx0, sy0, sx1, sy1) in mr.get("slab_openings", []):
            sh.rect(*t2(sx0, sy0), *t2(sx1, sy1), "A-HIDDEN", lineweight=35)
            sh.text(sid, t2((sx0 + sx1) / 2, (sy0 + sy1) / 2), 0.9, "A-TEXT", "MIDDLE_CENTER")
        px0, py0, px1, py1 = mr["ps_m"]
        sh.rect(*t2(px0, py0), *t2(px1, py1), "A-HIDDEN", lineweight=35)
        sh.text("PS-M", t2((px0 + px1) / 2, (py0 + py1) / 2), 0.9, "A-TEXT", "MIDDLE_CENTER")
        # 機器（spec の mech_rooms.equipment。天吊りは破線）
        short = {"排煙用予備電源盤": "MC-9 予備電源", "全館空調・全熱交換ユニット": "空調・全熱交換", "排煙機（西系統）": "排煙機（西）", "排煙機（東系統）": "排煙機（東）",
                 "全館調湿ユニット": "調湿", "ネットワークラック（防振マット": "ラック", "特定負荷分電盤": "特定負荷", "主分電盤": "主分電盤", "浄水器": "浄水器"}
        for eid, room, nm, r, hh, *zz in mr["equipment"]:
            if _mech_floor(mr, room) != floor:
                continue
            z0_ = zz[0] if zz else 0
            lay = "E-POWER" if ("分電盤" in nm or "電源盤" in nm) else ("E-PV" if "PCS" in nm else "A-VIS")
            if z0_ >= 2000:
                lay = "A-HIDDEN"                                     # 天吊り: 破線
            sh.rect(*t2(r[0], r[1]), *t2(r[2], r[3]), lay, lineweight=35)
            lab = next((v for k, v in short.items() if nm.startswith(k)), nm)
            pw_ = (r[2] - r[0]) / scale
            vert = (r[3] - r[1]) > (r[2] - r[0]) * 1.3 and pw_ < 9
            sh.text(lab + ("（天吊り）" if z0_ >= 2000 and "天吊り" not in lab else ""), t2((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), 0.9, "A-TEXT", "MIDDLE_CENTER", rot=90 if vert else 0)
        # スリーブ・貫通（○ と記号のみ。階つき。SR は RF スラブの屋上フードの平面位置）
        for sid, wall, (sx, sy), dia, z_, use, *fl_ in mr["sleeves"]:
            lv = fl_[0] if fl_ else "1F"
            if not (lv == floor or (floor == "2F" and lv == "RF")) or not (x0 <= sx <= x1 and y0 <= sy <= y1):
                continue
            c = t2(sx, sy)
            sh.circle(c, 0.7 * sh.S, "A-SYMB")
            dx = 1.1 if sx < (x0 + x1) / 2 else -1.1
            sh.text(sid, (c[0] + dx * sh.S, c[1]), 0.9, "A-SYMB", "MIDDLE_LEFT" if dx > 0 else "MIDDLE_RIGHT")
        left += pw + 8
    return bottom


def surplus_lines(h, unit=25.0):
    """余剰面積（未割当）を 1F・2F 別に 25m² 単位（単位数＋端数、小数の単位数）で。図の注記・ブリーフに同じ表（v4.47）。"""
    sr = h.surplus_report(unit)
    return [f"{k}: {v['area']:.2f}m²＝{v['units']} 単位＋{v['rem']:.2f}m²（{v['frac']:.2f} 単位）" for k, v in sr.items()]


def room_labels(h, sh, t, floor, hgt=2.6):
    for r in h.rooms:
        if r.floor != floor:
            continue
        x, y = r.label_at
        small = (r.rect[2] - r.rect[0]) < 1800 or (r.rect[3] - r.rect[1]) < 1500
        th = 2.0 if small else hgt
        sh.text(getattr(r, "label_name", r.name), t(x, y + 150), th, "A-ROOM", "MIDDLE_CENTER")
        sub = f"{r.area:.1f}m²"
        if r.habitable or r.area > 12:
            sub += f"（{r.area / TATAMI:.1f}畳）"
        sh.text(sub, t(x, y - (th + 1.2) * sh.S * 0.75), 1.6, "A-ROOM", "MIDDLE_CENTER")


def stair_marks(h, sh, t, floor):
    S = sh.S
    for s in h.stairs:
        d = s.direction
        xa = (s.x0 + s.width / 2) if d > 0 else (s.x1 - s.width / 2)
        xb = (s.x1 - s.width / 2) if d > 0 else (s.x0 + s.width / 2)
        y0 = s.y_entry
        if floor == "1F":
            yc = y0 + d * 5 * s.tread
            sh.circle(t(xa, y0 + d * 150), 0.5 * S, "A-STRS")
            sh.pline(t.pts([(xa, y0 + d * 150), (xa, yc)]), "A-STRS")
            sh.pline(t.pts([(xa - 120, yc - d * 250), (xa, yc), (xa + 120, yc - d * 250)]), "A-STRS")
            for k in (0, 160):
                sh.line(t(s.x0 + 20, yc + d * (180 + k)), t(xa + s.width / 2, yc + d * (480 + k)), "A-STRS", lineweight=25)
            sh.text("UP", t(xa + 120, y0 + d * 400), 1.8, "A-STRS", "MIDDLE_LEFT")
        else:
            yt = s.y_turn
            sh.circle(t(xb, y0 + d * 150), 0.5 * S, "A-STRS")
            sh.pline(t.pts([(xb, y0 + d * 150), (xb, yt - d * 200)]), "A-STRS")
            sh.pline(t.pts([(xb - 120, yt - d * 450), (xb, yt - d * 200), (xb + 120, yt - d * 450)]), "A-STRS")
            sh.text("DN", t(xb - 120, y0 + d * 400), 1.8, "A-STRS", "MIDDLE_RIGHT")


FLOWS = {   # v6.1 動線（座標は layout_v61 の廊下・扉の中心）
    "1F": [("回遊", [(6800, 0), (6800, 2000), (6800, 3300), (7550, 6000), (7550, 7750), (6100, 8300)]),
           ("LD", [(6800, 3300), (5300, 2850), (2700, 1600)]),
           ("家事", [(7550, 7750), (5300, 7750), (3000, 7900), (4600, 8600), (4600, 9800)]),
           ("東", [(7550, 7750), (9050, 7700), (8250, 9050), (8250, 10900)]),
           ("搬入", [(6800, -3000), (6800, 1500), (6800, 3300), (8200, 3300), (11000, 3300)])],
    "2F": [("回遊", [(7400, 8300), (7550, 7750), (7550, 6000), (6800, 4325), (2700, 4325)]),
           ("機械室", [(2700, 4325), (4600, 4325), (4600, 5600)]),
           ("北西", [(7550, 7750), (5400, 7750), (2700, 7700)]),
           ("東", [(7550, 7750), (9050, 7700), (9100, 7100)])],
}


def flows(h, sh, t, floor):
    S = sh.S
    for name, pts in FLOWS.get(floor, []):
        if floor == "1F" and name == "東" and h.layout_tag == "v6.9":
            pts = [(7550, 7750), (9000, 7750), (9000, 9300)]            # v6.9: 廊下（北）→廊下（東）→主寝室の扉（x9,000）
        sh.pline(t.pts(pts), "A-FLOW")
        for (a, b) in zip(pts, pts[1:]):
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            ang = math.atan2(b[1] - a[1], b[0] - a[0])
            L = 350
            for s_ in (2.6, -2.6):
                sh.line(t(*m), t(m[0] - L * math.cos(ang + s_ / 4.5), m[1] - L * math.sin(ang + s_ / 4.5)), "A-FLOW")
        p = pts[0]
        sh.text(name, t(p[0] + 150, p[1] + 250), 1.7, "A-FLOW")


def north_arrow_true(sh, p, r=7):
    sh.north_arrow(p, r)


def legend(sh, x, y, rows):
    P, S = sh.P, sh.S
    cy = y
    for lay, lab, kind in rows:
        a, c = P(x, cy), P(x + 12, cy)
        if kind == "hatch":
            poly = sbox(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S)
            sh.hatch_polys([poly], layer="A-CUT-HATCH")
            sh.rect(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S, lay)
        elif kind == "ins":
            poly = sbox(a[0], a[1] - 0.6 * S, c[0], c[1] + 0.6 * S)
            sh.hatch_polys([poly], pattern="ANSI37", spacing=0.6, layer="A-CUT-INS")
            sh.rect(a[0], a[1] - 0.6 * S, c[0], c[1] + 0.6 * S, "A-CUT-LGS", lineweight=18)
        elif kind == "pave":
            poly = sbox(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S)
            sh.hatch_polys([poly], pattern="NET", spacing=1.2, layer="A-PAVE")
            sh.rect(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S, lay)
        elif kind in ("cw", "sw"):          # 車道・歩道（#333333）
            poly = sbox(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S)
            sh.hatch_polys([poly], pattern="ANSI31", spacing=3.0 if kind == "cw" else 1.5, layer=lay, rgb=ROAD_RGB)
            sh.rect(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S, lay, lineweight=35, true_color=ROAD_TC)
        elif kind == "don":                 # 寄付地: 45°・135° の斜め格子 間隔2.0mm（v4.22）
            poly = sbox(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S)
            for ang in (0.0, 90.0):
                sh.hatch_polys([poly], pattern="ANSI31", spacing=2.0, layer=lay, rgb=ROAD_RGB, angle=ang)
            sh.rect(a[0], a[1] - 1.1 * S, c[0], c[1] + 1.1 * S, lay, true_color=ROAD_TC)
        elif kind == "plnt":                # 植栽: 高木（葉張りの円＋中心の点）と地被（点）
            m = P(x + 3.5, cy)
            sh.circle(m, 1.8 * S, lay)
            sh.hatch_polys([Point(*m).buffer(0.35 * S)], solid=True, color=3, layer=lay)
            sh.hatch_polys([Point(*P(x + 9.5, cy)).buffer(1.5 * S)], pattern="DOTS", spacing=1.6, layer=lay)
        elif kind == "fence":
            sh.rect(a[0], a[1] - 0.5 * S, c[0], c[1] + 0.5 * S, lay)
            sh.hatch_polys([sbox(a[0], a[1] - 0.5 * S, c[0], c[1] + 0.5 * S)])
        else:
            sh.line(a, c, lay)
        sh.text(lab, P(x + 15, cy - 0.9), 2.0, "A-TEXT")
        cy -= 4.6
    return cy


NOTE_S0 = "敷地は標準仮定敷地 S0（所在不定・平坦・仮定）。外構は 4 系統（v5.6）。パーゴラ・菜園・貯留槽・透水舗装・目隠し壁・ボラード・植栽はいったん廃案"


# ================================================================ site
ROAD_RGB = (0x33, 0x33, 0x33)
ROAD_TC = 0x333333


def road_draw(h, sh, t, win, avoid=None):
    """車道（ハッチ間隔 3.0mm）と歩道（同 1.5mm）を #333333 で描く（v4.21）。形状は spec.yaml の roads。"""
    for name, r in h.roads.items():
        if name == "color":
            continue
        for key, lay, sp in (("cw", "A-ROAD-CW", 3.0), ("sw", "A-ROAD-SW", 1.5)):
            if not r.get(key):
                continue
            for p in iter_polygons(Polygon(r[key]).difference(h.site).difference(h.donation_poly).intersection(win)):   # 敷地・寄付地と重なる分は差し引く（v4.22）
                q0 = Polygon(t.pts(p.exterior.coords))
                if avoid:                  # 表題・注記（用紙mm の箱）に重ならないよう道路の描画から除く
                    q0 = q0.difference(sbox(*sh.P(avoid[0], avoid[1]), *sh.P(avoid[2], avoid[3])))
                for q in iter_polygons(q0):
                    sh.hatch_polys([q], pattern="ANSI31", spacing=sp, layer=lay, rgb=ROAD_RGB)
                    sh.pline(list(q.exterior.coords), lay, closed=True, lineweight=35, true_color=ROAD_TC)


DONATE_LABEL = "歩行者専用道路（市へ割譲・舗装要件協議）"


def donation_draw(h, sh, t, label_h=1.6, labels=True):
    if h.donation_poly.is_empty:                      # v5.6 寄付地なし
        return
    """寄付地（塀外の帯）: 45°・135° の斜め格子（間隔2.0mm、#333333）、寄付地境界（旧敷地境界）の破線、ラベル（v4.22）。
    車道（平行 3.0mm）・歩道（平行 1.5mm）と見分けられる。ラベルは東辺（帯に沿って回転）と北東角に1か所ずつ。"""
    polys = [Polygon(t.pts(p.exterior.coords)) for p in iter_polygons(h.donation_poly)]
    for ang in (0.0, 90.0):
        sh.hatch_polys(polys, pattern="ANSI31", spacing=2.0, layer="A-DONATE", rgb=ROAD_RGB, angle=ang)
    for q in polys:
        sh.pline(list(q.exterior.coords), "A-DONATE", closed=True, true_color=ROAD_TC)
    sh.pline(t.pts([p for p in h.gross_edges_pts]), "A-DONATE-BND", closed=True)
    if not labels:
        return
    fl = h.fence_line_pts
    (x1, y1), (x2, y2), (x3, y3) = fl[1], fl[2], fl[3]
    ang = math.degrees(math.atan2(y2 - y3, x2 - x3))             # 東辺（F3→F2）に沿って下から上へ読む
    mx, my = (x2 + x3) / 2, (y2 + y3) / 2
    nx, ny = (y3 - y2), -(x3 - x2)                                 # 塀から外向き（東）の法線
    n = math.hypot(nx, ny) or 1
    sh.text(DONATE_LABEL + "　約%dm²（要確認）" % round(h.donation_poly.area / 1e6), t(mx + nx / n * 1200, my + ny / n * 1200), label_h, "A-DONATE", "MIDDLE_CENTER", rot=ang, true_color=ROAD_TC)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    sh.text("歩行者専用道路", t(cx + 2600, cy + 1500), label_h, "A-DONATE", "MIDDLE_CENTER", true_color=ROAD_TC)
    sh.text("約%dm²（要確認）" % round(h.donation_poly.area / 1e6), t(cx + 2600, cy - 400), label_h, "A-DONATE", "MIDDLE_CENTER", true_color=ROAD_TC)


def site_base(h, sh, t, neighbors=True, contours=False, margin=9000, roads=False, margin_top=None, road_avoid=None, donation=False, label_h=1.6):
    x0, y0, x1, y1 = h.site_gross.bounds
    win = sbox(x0 - margin, y0 - margin, x1 + margin, y1 + (margin if margin_top is None else margin_top))
    sh.pline(t.pts(list(win.exterior.coords)), "A-NEIGH", closed=True, lineweight=9)

    def clip_lines(pts, closed=False, layer="A-ROAD", lw=None):
        g = Polygon(pts).exterior if closed else LineString(pts)
        g = g.intersection(win)
        for part in getattr(g, "geoms", [g]):
            if part.is_empty or part.geom_type not in ("LineString", "LinearRing"):
                continue
            kw = {"lineweight": lw} if lw else {}
            sh.pline(t.pts(part.coords), layer, **kw)

    if neighbors:
        for pts in h.neighbors:
            clip_lines(pts, True, "A-NEIGH")
    for r in h.road_edges:
        clip_lines(r["pts"], False, "A-ROAD")
    if roads:
        road_draw(h, sh, t, win, road_avoid)
    if donation:
        donation_draw(h, sh, t, label_h=label_h)
    for wi, w in enumerate(h.water):
        if roads and wi == 0 and (h.roads.get("north") or {}).get("sw"):
            continue                       # 歩道（水路の蓋掛け部）として描くので水路のハッチは重ねない
        poly = Polygon(w).intersection(win)
        for p in iter_polygons(poly):
            sh.hatch_polys([Polygon(t.pts(p.exterior.coords))], pattern="ANSI31", spacing=1.5, layer="A-WATER")
            sh.pline(t.pts(p.exterior.coords), "A-WATER", closed=True)
    for pts in h.existing:
        sh.pline(t.pts(pts), "A-HIDDEN", closed=True)
    if contours:
        for c in h.contours:
            clip_lines(c["pts"], False, "A-TERRAIN", 9)
    sh.pline(t.pts(h.site_pts), "A-SITE", closed=True)


def fence_draw(h, sh, t, label=False, clip=None):
    from shapely.ops import unary_union
    parts = []
    for ln in h.fence_lines:                 # 塀の芯線を敷地の内側へ t/2 寄せた帯
        for k in range(len(ln.coords) - 1):
            seg = LineString(ln.coords[k:k + 2])
            if seg.length < 1:
                continue
            o = seg.parallel_offset(h.fence_t / 2, "left")
            if not h.fence_poly.contains(o.interpolate(0.5, normalized=True)):
                o = seg.parallel_offset(h.fence_t / 2, "right")
            parts.append(o.buffer(h.fence_t / 2, cap_style=2, join_style=2))
    band = unary_union(parts).buffer(1, join_style=2).buffer(-1, join_style=2)
    if clip is not None:
        band = band.intersection(clip)
    polys = []
    for p in iter_polygons(band):
        polys.append(Polygon(t.pts(p.exterior.coords), [t.pts(r.coords) for r in p.interiors]))
    if polys:
        sh.hatch_polys(polys)
    for p in polys:
        sh.pline(list(p.exterior.coords), "A-FENCE", closed=True)
    for name, a, b in h.gates:
        sh.line(t(*a), t(*b), "A-DOOR", lineweight=35)
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if label:
            sh.text(name, t(m[0], m[1] - 1500), 1.9, "A-TEXT", "MIDDLE_CENTER")


def house_outline(h, sh, t, lw=50):
    o = h.outer_dims()
    sh.rect(*t(o[0], o[1]), *t(o[2], o[3]), "A-CUT", lineweight=lw)


def site_plan(h, number, legal_summary):
    sh = frame(h, number, "配置図・求積図", 200)
    t = fit(h, sh, (125, 160))
    site_base(h, sh, t, contours=False, roads=False, margin=4000, donation=False, label_h=1.7)
    fence_draw(h, sh, t)
    proj = project(h.boxes, "plan", filt=lambda b: b.z1 > h.fgl and b.level != "FDN")
    emit(sh, proj, t, cut_lw=25, vis_lw=9)
    house_outline(h, sh, t)
    sh.hatch_polys([Polygon(t.pts(h.dotcon.exterior.coords))], pattern="NET", spacing=1.0, layer="A-PAVE")
    cp = h.carport
    sh.rect(*t(cp[0], cp[1]), *t(cp[2], cp[3]), "A-HIDDEN")
    # 頂点番号
    for i, p in enumerate(h.site_pts):
        sh.circle(t(*p), 0.9 * sh.S, "A-SYMB")
        c = h.site.centroid
        dx, dy = p[0] - c.x, p[1] - c.y
        n = math.hypot(dx, dy) or 1
        sh.text(str(i + 1), t(p[0] + dx / n * 1100, p[1] + dy / n * 1100), 1.8, "A-SYMB", "MIDDLE_CENTER")
    # 辺の注記
    sb = h.site.bounds
    labels = [(((sb[0] + sb[2]) / 2, sb[1] - 1600), "門の辺（外側の条件は未設定）"),
              (((sb[0] + sb[2]) / 2, sb[3] + 1600), "隣地（仮想隣家 H6.5m・日射検討用）"),
              ((sb[0] - 1400, (sb[1] + sb[3]) / 2), "隣地"), ((sb[2] + 1400, (sb[1] + sb[3]) / 2), "隣地")]
    for (x, y), s_ in labels:
        sh.text(s_, t(x, y), 1.8, "A-TEXT", "MIDDLE_CENTER")
    sh.text("建物（壁式RC造 2階建て）", t(h.W / 2, h.D / 2 + 1500), 2.2, "A-ROOM", "MIDDLE_CENTER")
    sh.text("3台用ソーラーカーポート（駐車場は土間コンクリート）", t((cp[0] + cp[2]) / 2, cp[1] - 600), 1.8, "A-TEXT", "MIDDLE_CENTER")
    sh.text("設計GL±0・FGL+450（平坦の仮定）", t(h.W + 1800, h.D / 2 + 2300), 1.6, "A-TERRAIN", "MIDDLE_LEFT")
    sh.north_arrow(sh.P(30, 270), 6, rot=h.facade_az)
    sh.view_title("配置図", "1:200", (18, 22))
    sh.text("敷地は標準仮定敷地 S0（所在不定・平坦・仮定）。外構は 4 系統（v5.6）。", (18, 15), 2.0, "A-TEXT", paper=True)
    sh.text("パーゴラ・菜園・貯留槽・透水舗装・目隠し壁・ボラード・植栽はいったん廃案（復活可能: docs/history/site_v55.json）", (18, 10), 1.8, "A-TEXT", paper=True)
    # 座標求積表
    pts = [(p[0] / 1000.0, p[1] / 1000.0) for p in h.site_pts]
    n = len(pts)
    rows = [["点", "X(m)", "Y(m)", "Xn(Yn+1−Yn−1)"]]
    tot = 0.0
    for i in range(n):
        x, y = pts[i]
        v = x * (pts[(i + 1) % n][1] - pts[i - 1][1])
        tot += v
        rows.append([str(i + 1), f"{x:.2f}", f"{y:.2f}", f"{v:.2f}"])
    rows.append(["", "", "倍面積", f"{abs(tot):.2f}"])
    rows.append(["", "", "面積", f"{abs(tot) / 2:.2f} m²"])
    sh.text("座標求積表（建物 X1・Y1 壁芯交点を原点、m）", (250, 280), 2.6, "A-TEXT", paper=True)
    sh.table(250, 277, [12, 30, 30, 48], rows, row_h=4.6, h=1.85)
    sm = legal_summary
    cpa = (h.carport[2] - h.carport[0]) * (h.carport[3] - h.carport[1]) / 1e6
    rows2 = [["項目", "面積・比率"],
             ["敷地面積（標準仮定敷地 S0）", f"{sm['site_area']:,.2f} m²（{sm['site_area'] / 3.305785:,.1f}坪）"],
             ["敷地寸法（東西×南北）", f"{(h.site.bounds[2] - h.site.bounds[0]) / 1000:.2f}×{(h.site.bounds[3] - h.site.bounds[1]) / 1000:.2f} m"],
             ["建築面積（壁芯＋庇の先端から1m後退）", f"{sm['building_area']:.2f} m²"],
             ["カーポート（建築物として算入）", f"{cpa:.2f} m²"],
             ["延べ面積", f"{sm['total']:.2f} m²"],
             ["建ぺい率", f"{sm['coverage'] * 100:.2f}%（カーポート含む {(sm['building_area'] + cpa) / sm['site_area'] * 100:.2f}%、≦60%）"],
             ["容積率", f"{sm['far'] * 100:.2f}%（≦200%・前面道路による制限は未設定で要確認）"]]
    sh.table(250, 150, [52, 68], rows2, row_h=5.2, h=2.1)
    sh.text("※ 敷地は仮定（所在不定）。実在の敷地では測量で置き換える。", (250, 98), 1.9, "A-TEXT", paper=True)
    sh.text("※ 門の辺は建物の南面に平行。道路幅員・道路斜線・隅切りは敷地条件が定まり次第確認。", (250, 93), 1.9, "A-TEXT", paper=True)
    sh.text("※ 仮想隣家 4 棟（H6.5m）は日射・視線の検討用の仮定。", (250, 88), 1.9, "A-TEXT", paper=True)
    return sh


def exterior_plan(h, number):
    sh = frame(h, number, "外構・給排水計画図", 200)
    t = fit(h, sh, (125, 160))
    site_base(h, sh, t, contours=False, roads=False, margin=4000, donation=False)
    sh.hatch_polys([Polygon(t.pts(h.dotcon.exterior.coords))], pattern="NET", spacing=0.9, layer="A-PAVE")
    sh.pline(t.pts(h.dotcon.exterior.coords), "A-PAVE", closed=True)
    ap = h.approach.intersection(h.fence_poly.buffer(-h.fence_t))
    for p in iter_polygons(ap):
        sh.pline(t.pts(p.exterior.coords), "A-PAVE", closed=True)
        sh.hatch_polys([Polygon(t.pts(p.exterior.coords))], pattern="ANSI37", spacing=2.5, layer="A-PAVE")
    fence_draw(h, sh, t, label=True)
    proj = project(h.boxes, "plan", filt=lambda b: b.z1 > h.fgl and b.level != "FDN")
    emit(sh, proj, t, cut_lw=25, vis_lw=9)
    house_outline(h, sh, t)
    cp = h.carport
    for s_ in h.stalls:
        sh.rect(*t(s_[0], s_[1]), *t(s_[2], s_[3]), "A-VIS")
    sh.rect(*t(cp[0], cp[1]), *t(cp[2], cp[3]), "A-HIDDEN")
    sh.text(f"3台用ソーラーカーポート {(cp[2] - cp[0]) / 1000:.1f}×{(cp[3] - cp[1]) / 1000:.1f}m", t((cp[0] + cp[2]) / 2, cp[3] + 500), 1.7, "A-TEXT", "MIDDLE_CENTER")
    sh.text("建物（壁式RC造 2階建て）", t(h.W / 2, h.D / 2), 2.0, "A-ROOM", "MIDDLE_CENTER")
    sh.text("駐車場（土間コンクリート）", t((cp[0] + cp[2]) / 2, cp[1] + 400), 1.6, "A-TEXT", "MIDDLE_CENTER")
    sh.text("アプローチ（外せるインターロッキング W1,200）", t(1800, -6700), 1.6, "A-TEXT", "MIDDLE_LEFT")
    gbx = h.garbage_box
    sh.text(f"門を境界から{h.spec['exterior']['gate_setback'] / 1000:.1f}m 後退（門前）", t(3500, h.y_gate - 800), 1.5, "A-TEXT", "MIDDLE_LEFT")
    sh.text("ゴミ収集庫（塀の外・門前）", t(gbx[2] + 400, (gbx[1] + gbx[3]) / 2), 1.4, "A-TEXT", "MIDDLE_LEFT")
    for ln in h.fence_lines:                              # 塀天端高さ
        L = ln.length
        d = 6000
        while d < L:
            p = ln.interpolate(d).coords[0]
            sh.text(f"{(h.fence_top(*p) - h.fgl) / 1000:.1f}", t(*p), 1.4, "A-SYMB", "MIDDLE_CENTER")
            d += 14000
    for (x, y, s_) in [(8600, -1500 - 1800, f"1FL GL+{h.fl['1F']:,}"), (-1800, 6500, f"FGL GL+{h.fgl}")]:
        sh.text(s_, t(x, y), 1.6, "A-SYMB", "MIDDLE_CENTER")
    for cn in h.canopies:
        sh.rect(*t(cn[0], cn[1]), *t(cn[2], cn[3]), "A-HIDDEN")
    for (px, py) in h.spec["exterior"]["canopy"]["downpipes"]:
        sh.circle(t(px, py), abs(t(500, 0)[0] - t(0, 0)[0]), "A-DRAIN")
    sh.text("縦樋（→雨水最終桝）", t(-1700, 5300), 1.5, "A-TEXT", "MIDDLE_CENTER")
    _utilities_draw(h, sh, t, labels=True)
    sh.north_arrow(sh.P(282, 60), 6, rot=h.facade_az)
    sh.view_title("外構・給排水計画図", "1:200", (18, 22))
    sh.text(NOTE_S0, (18, 15), 1.8, "A-TEXT", paper=True)
    ly_ = legend(sh, 300, 280, [("A-FENCE", "RC塀 H2.2 t=150（数値=FGLからの天端高 m）", "fence"),
                          ("A-PAVE", "土間コンクリート（駐車場）", "pave"),
                          ("A-DRAIN", "雨水管・桝", "line"),
                          ("A-SITE", "敷地境界", "line"),
                          ("E-WATER", "上水（給水管・量水器 □）", "line"), ("E-SEWER", "汚水（○×は汚水桝 汚1〜）", "line"),
                          ("E-STRIP", "管路帯（砂利・門前は外せる舗装）", "line")])
    notes = [("h", "外構 4 系統（v5.6）"),
             ("t", f"① RC 壁（塀）H{h.fence_h / 1000:.1f}m・t150（隣地側 3 辺＋門の線）、上部に忍び返し。延長 約{sum(g.length for g in h.fence_lines) / 1000:.1f}m"),
             ("t", "② 3 台用ソーラーカーポート 8.8×6.1m（10.2kWp）。床は土間コンクリート"),
             ("t", f"③ 門: 人用 W{h.spec['exterior']['gate_person']:,}・車用 W{h.spec['exterior']['gate_vehicle']:,}（電動シャッターゲート）。門の線は境界から後退"),
             ("t", "④ ゴミ収集庫は塀の外（門の外）"),
             ("t", "付属: アプローチ（人用門扉→玄関ポーチ）・外構照明・防犯カメラ・インターホン・宅配ボックス。残りの地面は防草シート＋砂利（仕上げ未定）"),
             ("t", "いったん廃案（復活可能・docs/history/site_v55.json）: パーゴラ・菜園・貯留槽・浸透・透水舗装・止水・目隠し壁・ボラード・植栽"),
             ("h", "給排水（仮置き・要確認）"),
             ("t", "管径・勾配は下表。汚水と雨水は別の管・別の最終桝（分流式と仮定）。公共管の位置・深さ・分流式かどうかは上下水道局で確認。塀の基礎はスリーブ貫通"),
             ("t", "レベル: 設計GL±0（門の辺の外）、FGL=GL+450、1FL=GL+1,500。土かぶり 宅地内300mm以上。" + h.spec["utilities"]["levels"]["final_invert"])]
    cy = side_panel(sh, 300, ly_ - 4, notes, width=105)
    u = h.spec["utilities"]
    ln = lambda key: sum(g.length for g in h.pipes[key]) / 1000
    pr = [["管", "管種・口径", "勾配", "延長"],
          ["上水（量水器→ピット→2F 機械室）", u["water"]["dia"], "—", f"約{ln('water'):.0f}m"],
          ["汚水（汚1〜汚%d）" % len(h.sewer_manholes), u["sewer"]["pipe"], u["sewer"]["slope"], f"約{ln('sewer'):.0f}m"],
          ["雨水 西（縦樋→最終桝）", "塩ビ " + u["storm"]["pipe"], u["storm"]["slope"], f"約{ln('storm_w'):.0f}m"],
          ["雨水 東（縦樋→最終桝）", "塩ビ " + u["storm"]["pipe"], u["storm"]["slope"], f"約{ln('storm_e'):.0f}m"]]
    sh.table(300, cy - 1, [48, 33, 11, 13], pr, row_h=4.4, h=1.8)
    return sh


# ================================================================ plans
def plan_projection(h, floor):
    """平面図の切断投影（FL+1,100 で切る）。floor_plan と site_integrated が共用する。"""
    fl = h.fl[floor]
    cut = fl + 1100
    zmin = fl - 1 if floor == "1F" else fl - h.H["1F"] / 2 - 1
    return project(h.boxes, "plan", cut=-cut, depth_limit=-zmin if floor == "2F" else -(h.fgl - 1),
                   filt=lambda b: not ((b.cat in ("glass", "door") and b.z0 < cut < b.z1)
                                       or (b.cat == "stair" and b.level != "EXT" and b.z1 > cut)))


def floor_plan(h, floor, number):
    names = {"1F": "1階平面図", "2F": "2階平面図"}
    sh = frame(h, number, names[floor], 100)
    t = T(sh, (0, 0), (52, 73))
    fl = h.fl[floor]
    cut = fl + 1100
    proj = plan_projection(h, floor)
    emit(sh, proj, t)
    grid(h, sh, t)
    plan_dims(h, sh, t, floor)
    for w in h.walls:
        if w.cat == "insul":
            continue
        for op in w.openings:
            if op.floor == floor and op.kind == "window" and op.z0 >= cut:
                # 切断面より上の高窓は破線で表示
                w_ = op.wall
                p0 = t(op.u0, w_.c) if w_.axis == "x" else t(w_.c, op.u0)
                p1 = t(op.u1, w_.c) if w_.axis == "x" else t(w_.c, op.u1)
                sh.line(p0, p1, "A-HIDDEN", lineweight=35)
                opening_tag(sh, t, op, offset=650)
                continue
            if op.floor != floor or not (op.z0 < cut < op.z1) or op.operation == "opening":
                continue
            if op.kind == "door":
                door_symbol(sh, t, op)
            else:
                window_symbol(sh, t, op)
            if op.label:
                opening_tag(sh, t, op, offset=650)
    stair_marks(h, sh, t, floor)
    if floor == "1F":                                 # v5.1 階段下収納: 有効（h1.0〜1.6m）＝斜線、通路（h＞1.6m）＝点、閉鎖（h＜1.0m）＝×
        from shapely.geometry import box as _sb
        us_ = h.under_stair
        for key_, pat, sp_ in (("count", "ANSI31", 1.2), ("aisle", "DOTS", 1.6), ("dead", "ANSI37", 1.4)):
            zp = [_sb(*t(z["rect"][0], z["rect"][1]), *t(z["rect"][2], z["rect"][3])) for z in us_["zones"] if z[key_]]
            if zp:
                sh.hatch_polys(zp, layer="A-SYMB", pattern=pat, spacing=sp_)
        sh.text(f"階段下収納 {us_['def1_area']:.2f}m²", t(9850, 13250), 1.5, "A-TEXT", "MIDDLE_CENTER")
        sh.text(f"（天井高 1.0〜1.6m の部分。{us_['def1_vol']:.2f}m³）", t(9850, 12950), 1.3, "A-TEXT", "MIDDLE_CENTER")
    if floor == "2F":
        # 階段まわりの手すり壁（すき間なしのパネル）を塗りつぶしで示す
        from shapely.geometry import box as sbox
        gs = [b for _, b in h.guards] + [b for b in h.boxes if b.tag == "手すり壁"]
        polys = [sbox(*t(b.x0, b.y0), *t(b.x1, b.y1)) for b in gs]
        sh.hatch_polys(polys, solid=True, color=8)
        for _, b in h.guards[:1]:
            p = t((b.x0 + b.x1) / 2, b.y0)
            q = (p[0] + 1 * sh.S, p[1] - 3 * sh.S)
            sh.line(p, q, "A-SYMB")
            sh.text(f"手すり壁 H{h.spec['interior']['guard_height']:,}（すき間なし）", (q[0] + 0.5 * sh.S, q[1]), 1.6, "A-TEXT", "MIDDLE_LEFT")
    room_labels(h, sh, t, floor)
    flows(h, sh, t, floor)
    if floor == "1F":
        sh.text(f"玄関ポーチ・外部階段 {h.ext_stair['n']}段", t(6700, -3600), 1.4, "A-TEXT", "MIDDLE_RIGHT")
        for cn in h.canopies:
            sh.rect(*t(cn[0], cn[1]), *t(cn[2], cn[3]), "A-HIDDEN")
        cs = h.canopies[0]
        sh.text("連続庇 南の出2,000・西の出1,000（破線、下端 FL+2,900）", t(cs[2] + 300, cs[1] + 300), 1.4, "A-TEXT", "MIDDLE_LEFT")
        for (lx, ly, _) in h.canopy_lights:
            sh.circle(t(lx, ly), abs(t(60, 0)[0] - t(0, 0)[0]), "A-SYMB")
        # 二重框・下足入れ
        g = h.genkan
        sh.line(t(g["doma"][0], g["doma"][3]), t(g["doma"][2], g["doma"][3]), "A-VIS", lineweight=35)
        sh.text(f"框1 +{g['step']}", t(8000, 1850), 1.4, "A-TEXT", "TOP_CENTER")
        sh.text(f"框2 +{g['step']}", t(8000, 2450), 1.4, "A-TEXT", "BOTTOM_CENTER")
        sh.text(f"土間 1FL-{2 * g['step']}", t(6800, 1000), 1.5, "A-TEXT", "MIDDLE_CENTER")
        sh.rect(*t(*h.bench[:2]), *t(*h.bench[2:]), "A-VIS")
        sh.text("ベンチ", t((h.bench[0] + h.bench[2]) / 2, 800), 1.3, "A-TEXT", "MIDDLE_CENTER", rot=90)
        # ジム機器
        for name, r, hh, kg in h.equipment:
            sh.rect(*t(r[0], r[1]), *t(r[2], r[3]), "A-VIS", lineweight=25)
            vert = (r[3] - r[1]) > (r[2] - r[0]) * 1.3
            sh.text(name, t((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), 1.3, "A-TEXT", "MIDDLE_CENTER", rot=90 if vert else 0)
        gym_clearance_draw(h, sh, t)
        z = h.treadmill_zone
        sh.rect(*t(z[0], z[1]), *t(z[2], z[3]), "A-HIDDEN")
        sh.text("トレッドミル後方 安全帯2.0m", t((z[0] + z[2]) / 2, z[1] + 300), 1.3, "A-TEXT", "MIDDLE_CENTER")

    sh.north_arrow(sh.P(395, 268), 7, rot=h.facade_az)
    sh.view_title(names[floor], "1:100", (24, 22))
    sh.text(f"{floor[:-1]}FL = 設計GL+{fl:,}（TP+{tp(h, fl):.2f}）／天井高 CH={h.ch[floor]:,}", (24, 15), 2.4, "A-TEXT", paper=True)
    cy = side_panel(sh, 284, 282, [("h", "凡例")])
    cy = legend(sh, 285, cy - 1, [("A-CUT", f"RC壁 t={h.t:.0f}（耐力壁）", "hatch"), ("A-CUT-LGS", f"外断熱{h.spec['building']['insulation']}＋外装{h.spec['building']['cladding']}", "ins"),
                                    ("A-CUT-LGS", "乾式間仕切（LGS）t=100", "line"), ("A-GRID", "通り芯（壁芯）", "line"),
                                    ("A-FLOW", "動線（回遊・家事・搬入）", "line")])
    notes = [("h", "計画の考え方（v6.1 W1・壁芯 12.70×12.30m・延床 312.42m²）")]
    seis = PF.seismic(h)["stories"]
    ecc_txt = "・".join(f"{f[0]}{n[0]} {v['ecc']:.3f}" for (f, n), v in seis.items())
    R_ = lambda f_, n_: next(r for r in h.rooms if r.floor == f_ and r.name == n_)
    if floor == "1F":
        cr = h.clearance_report()
        ldk_k = R_("1F", "リビング・ダイニング").area + R_("1F", "キッチン").area
        gen = sum(R_("1F", n_).area for n_ in ("玄関土間", "式台", "玄関ホール"))
        tot1 = sum(r.area for r in h.rooms if r.floor == "1F")
        notes += [("t", f"LDK {ldk_k:.2f}m²（{ldk_k / 1.62:.1f}畳）＝LD {R_('1F', 'リビング・ダイニング').area:.2f}m²（{R_('1F', 'リビング・ダイニング').area / 1.62:.1f}畳）＋キッチン {R_('1F', 'キッチン').area:.2f}m²（アイランド 2,400×1,000・通路 北・西 1,200・東 1,600）。玄関まわり {gen:.2f}m²（1F 有効面積 {tot1:.2f}m² の {gen / tot1 * 100:.1f}%）"),
                  ("t", "動線: 玄関ホール→廊下（中央）→廊下（北）→階段（1 か所・有効 1,200・踊場 1,650）→2F 廊下（北）。家事: 廊下（北）↔ランドリー（X2 の引戸）↔洗面・脱衣↔浴室（北西）。キッチンはランドリーの南"),
                  ("t", f"ジム {R_('1F', 'ジム').area:.2f}m²（X3 より東・北東）。搬入: 玄関→土間→式台→ホール→東へ→遮音ドア Ts-45 W1,200（X3 u2,700〜3,900）→ジム（R1）。搬入通路 R1・R2・遮音ドアの軌跡に機器なし（蓄電室は v5.4 で撤廃）"),
                  ("t", f"寝室 1F 1 室（主寝室 {'%.2f' % (R_('1F', '主寝室').area + 1e-9)}m²＝{R_('1F', '主寝室').area / 1.62:.1f} 畳）は北東の隅で、{'廊下（東）・RC 外壁・X3 の RC に接し、トイレとは遮音二重壁 D-60（t300・中空なし）を挟み（v6.9）、' if h.layout_tag == 'v6.9' else ''}{'廊下（東）・RC 外壁・収納（主寝室）に接し、トイレとは遮音二重壁 D-60（t300・中空なし）を挟み（v6.8）、' if h.layout_tag == 'v6.8' else '' if h.layout_tag == 'v6.9' else 'トイレ・廊下（東）・RC 外壁に接し、'}ランドリー・浴室・ジムと直接接しない。階段下収納 {h.under_stair['def1_area']:.2f}m²（天井高 1.0〜1.6m の部分。踊場の下。1F 廊下（北東）の戸から入る。床面積は階段に含む）"),
                  ("t", "1F に未割当の室はない（v5.6 の 13.23m² は W1 で解消）。余剰（25m² 単位）— " + " ／ ".join(surplus_lines(h))),
                  ] + ([("t", "v6.8: トイレ（手洗い付）を列の北端へ（便器は北の外壁 RC に背、PS-T は北西の RC 入隅）。手前に通路（トイレ前）900×1,450（廊下（東）から開口 W900。FH-3 はトイレの床）と収納（主寝室）1.02m²（入口の西脇、引違い W1,250）。収納（トイレ北）は撤去。トイレ↔主寝室は遮音二重壁 D-60（t300・中空なし）。余剰（9m² 単位）— " + " ／ ".join(surplus_lines(h, 9.0)[:1]))] if h.layout_tag == "v6.8" else []) + ([("t", "v6.9: 施主の微調整案。主寝室を 4,300×3,350（14.41m²）に広げ、トイレ（手洗い付）2,650×1,350＝3.58m² を Y3 の RC と東の外壁の入隅へ（便器は東の外壁に背、PS-T は南東の RC 入隅、扉は内開き・非常解錠）。通路（トイレ前）・収納（主寝室）は廃止。PS の点検扉は両開き・収納（PS 東）の扉は外開き（扉の干渉の是正）。余剰（9m² 単位）— " + " ／ ".join(surplus_lines(h, 9.0)[:1]))] if h.layout_tag == "v6.9" else []) + [
                  ("t", f"偏心率（重心＝荷重の図心）: {ecc_txt}（各 ≦0.13）。壁量は各方向 ≧12cm/m²"),
                  ("t", "要確認: ①1F の居室を主寝室 1 室とすること ②階段 1 か所の避難（避難用開閉窓・はしごの代替）③開口まわりの壁梁（構造設計者）④CG は未撮影（stale）"),
                  ("t", "玄関: SICなし（造作の下足入れ G-S1。ウォークインなし）。二重框: 土間 1FL-360 → 式台 1FL-180 → ホール 1FL。階段は R170・T250・20 段。廊下は内法 1,100（1F 中央・北）と 1,000"),
                  ("t", "ジム床: 5,000N/m²（提案）・浮き床。直天井（CH 約2,900）を推奨。窓は天井際の FIX 高窓（窓台 FL+2,000）に集約。排煙: LDK・ジムは機械排煙（令126条の3）。窓は全窓 FIX の樹脂サッシ・Low-E トリプル（LDK の 2 窓はクアッド）。南・東・西は外付け電動スクリーン"),
                  ]
    else:
        notes += [("t", f"機械室 {R_('2F', '機械室').area:.2f}m²（2F 西。余剰のある階）。寝室・シアター・図書室と接しない。DS-1 に直結、屋上フード SR1〜4。天吊りは破線・扉 MD-1 Ts-35。シアター {R_('2F', 'シアター').area:.2f}m²（{R_('2F', 'シアター').area / 1.62:.1f}畳。1F ジムの真上・浮き床・座席 4＋4）＋前室 {R_('2F', '前室（音響ロック）').area:.2f}m²（Ts-40→前室→Ts-50）"),
                  ("t", f"寝室 2F 4 室（{'居室A〜C は 5.5〜6.5 畳、居室D は 8.9 畳・v6.9）' if h.layout_tag == 'v6.9' else '居室A〜D）は 5.5〜6.5畳'}。図書室 {R_('2F', '図書室').area:.2f}m²（{R_('2F', '図書室').area / 1.62:.1f}畳。v6.6 で未割当（2F 南西）と統合）は北が廊下（西）・東が X2 の RC（居室A 側。壁面書架 LB-S1）。2F の水回りはトイレ（手洗い付）1 か所だけ（浴室・シャワー・脱衣所・書庫なし）"),
                  ("t", "図書室の東寄りの窓 AW-12 は避難用開閉窓（避難はしご格納・補助錠・窓前 1,000 に家具なし）。旧 2 室の照明以外の配線・給気口は残す。余剰（25m² 単位）— " + " ／ ".join(surplus_lines(h))),
                  ] + ([("t", "v6.8: 2F も同じ（トイレ北端・通路・収納（居室D）1.16m²・D-60 t400）。収納（トイレ北）（2F）は撤去。余剰（9m² 単位）— " + " ／ ".join(surplus_lines(h, 9.0)[1:]) + "（壁内の空隙 ジム北ふかし 1.61・居室B↔C 0.39 は対象外の参考）")] if h.layout_tag == "v6.8" else []) + ([("t", "v6.9: 2F も同じ（居室D を 4,300×3,350＝14.41m² に拡大・トイレ南東・D-60 t300・収納（居室D）と通路（トイレ前）は廃止）。余剰（9m² 単位）— " + " ／ ".join(surplus_lines(h, 9.0)[1:]) + "（壁内の空隙 ジム北ふかし 1.61・居室B↔C 0.39 は対象外の参考）")] if h.layout_tag == "v6.9" else []) + [
                  ("t", f"偏心率（重心＝荷重の図心）: {ecc_txt}（各 ≦0.13）"),
                  ("t", "窓: 全窓 FIX（樹脂サッシ・Low-E トリプル、Uw≦0.90）。南・東・西は外付け電動スクリーン（M-03）。排煙は各居室の天井排煙口（機械排煙）"),
                  ("t", "足元灯: 廊下・ホールの壁 床上300 に連続ライン（遠藤照明 Linear 第一候補・仮定値）。死角（曲がり角・戸口・階段口）の前後は警告区間。階段は吹抜けで手すり壁 H1,100（すき間なし）"),
                  ]
    notes += [("t", "寸法: mm、面積: 壁芯内法の概算")]
    cy = side_panel(sh, 284, cy - 3, notes, width=118)
    if floor == "2F":                                   # v4.26 拡大詳細は注記欄の下端から 4mm 下（凡例・注記と重ねない）。v5.4 1F の蓄電室の詳細は撤去、2F の機械室だけ
        btm = machine_battery_detail(h, sh, (284, cy - 4 + 8), floor=floor)
        tb_top = sh.MARGIN + sh.TB[1]
        assert btm >= tb_top + 3, (btm, tb_top)         # 表題欄の上端から 3mm 以上離す
        sh.detail_frame = (btm, cy)
    return sh


def roof_plan(h, number):
    sh = frame(h, number, "屋根伏図", 100)
    t = T(sh, (0, 0), (52, 73))
    proj = project(h.boxes, "plan", cut=-(h.fl["RF"] + 300), depth_limit=-(h.fl["RF"] - 1))
    emit(sh, proj, t)
    grid(h, sh, t)
    hdim(sh, t, h.gx, -1450)
    vdim(sh, t, h.gy, -1450)
    # ドレン（太陽光は屋根に設置しない）
    for (x, y) in [(500, 500), (h.W - 500, 500), (500, h.D - 500), (h.W - 500, h.D - 500)]:
        sh.circle(t(x, y), 1.4 * sh.S, "A-SYMB")
        sh.text("RD", t(x + 300, y + 300), 1.5, "A-SYMB")
    sh.text("屋上: 外断熱防水（シート防水）、水勾配 1/50", t(h.W / 2, h.D / 2), 2.2, "A-TEXT", "MIDDLE_CENTER")
    sh.text("太陽光パネルは設置しない（門の内側の3台用ソーラーカーポートに集約）", t(h.W / 2, h.D / 2 - 1200), 1.8, "A-TEXT", "MIDDLE_CENTER")
    sh.text("排煙機・OA/EA の吐出は屋上フード SR1〜SR4（2F 機械室の真上。外壁の貫通なし）", t(h.W / 2, h.D / 2 - 2200), 1.6, "A-TEXT", "MIDDLE_CENTER")
    for sid, wall, (sx, sy), dia, z_, use, *fl_ in h.spec["mech_rooms"]["sleeves"]:                      # v4.47 屋上フード
        if fl_ and fl_[0] == "RF":
            sh.circle(t(sx, sy), abs(t(dia / 2, 0)[0] - t(0, 0)[0]), "A-SYMB")
            sh.text(sid, t(sx + dia / 2 + 150, sy + 150), 1.4, "A-SYMB", "LEFT")
    sh.north_arrow(sh.P(395, 268), 7, rot=h.facade_az)
    sh.view_title("屋根伏図", "1:100", (24, 22))
    sh.text(f"RFL = 設計GL+{h.fl['RF']:,}／パラペット天端 GL+{h.parapet_top:,}", (24, 15), 2.4, "A-TEXT", paper=True)
    return sh


# ================================================================ elevations / sections
def facade_fill(h, sh, t, view, o):
    """立面の塗り（印刷で淡く出るよう、指定色を白と混ぜる）。ガラス・扉の開口は塗らない。"""
    from shapely.ops import unary_union
    uv = uv_fn(view)
    us = [uv(x, y, 0)[0] for x in (o[0], o[2]) for y in (o[1], o[3])]
    u0, u1 = min(us), max(us)
    z = h.spec["facade_zones"]
    c = h.spec["colors"]
    holes = []
    side = {"S": "S", "N": "N", "E": "E", "W": "W"}[view]
    for op in h.openings(exterior=True):
        if op.wall.side != side:
            continue
        a, b = (op.u0, op.u1) if view in ("S", "E") else (-op.u1, -op.u0)
        holes.append(sbox(a, op.z0, b, op.z1))
    hole = unary_union(holes) if holes else Polygon()

    def soft(hx, k=0.55):
        return tuple(round(v + (255 - v) * k) for v in _hex_rgb(hx))

    def fill(a0, a1, z0, z1, key, k=0.55):
        poly = sbox(a0, z0, a1, z1).difference(hole)
        polys = [Polygon([t(*p) for p in g.exterior.coords], [[t(*p) for p in r.coords] for r in g.interiors]) for g in iter_polygons(poly)]
        if polys:
            sh.hatch_polys(polys, layer="A-COLOR", solid=True, rgb=soft(c[key], k))
    fill(u0, u1, h.fgl, z["tile"]["z"][1], "assort")
    fill(u0, u1, z["tile"]["z"][1], z["top_band"]["z"][0], "base", 0.0)
    fill(u0, u1, z["top_band"]["z"][0], h.parapet_top + 50, "assort")
    fill(u0, u1, z["floor_line"]["z"][0], z["floor_line"]["z"][1], "accent")
    if view == "S":
        en = z["entrance"]
        fill(en["x"][0], en["x"][1], en["z"][0], en["z"][1], "accent")


def elevations(h, number):
    sh = frame(h, number, "立面図", 200)
    o = h.outer_dims()
    g = h.facade_az

    def lab(k, base):
        card = {"S": "南", "W": "西", "N": "北", "E": "東"}[k]
        return f"{card}立面図（{card}から{abs(g):.1f}°{'西' if g > 0 else '東'}回りの面）"
    layout = [("S", lab("S", 0), (40, 175)), ("E", lab("E", -90), (240, 175)), ("N", lab("N", 180), (40, 70)), ("W", lab("W", 90), (240, 70))]
    for view, title, paper in layout:
        uv = uv_fn(view)
        us = [uv(x, y, 0)[0] for x in (o[0], o[2]) for y in (o[1], o[3])]
        t = T(sh, (min(us), 0), paper)
        facade_fill(h, sh, t, view, o)
        proj = project(h.boxes, view, ground=h.fgl, filt=lambda b: b.level != "EXT" or view == "S")
        emit(sh, proj, t, cut_lw=35, vis_lw=18)
        zb = h.spec["facade_zones"]
        for zz in (zb["top_band"]["z"][0], *zb["floor_line"]["z"]):
            sh.line(t(min(us), zz), t(max(us), zz), "A-VIS")
        for op_ in h.openings(exterior=True):                  # v5.1 避難用開閉窓の開閉記号（内倒しの V）
            if "避難用開閉窓" in op_.name and op_.wall.side == view:
                a_, b_ = (op_.u0, op_.u1) if view in ("S", "E") else (-op_.u1, -op_.u0)
                sh.pline([t(a_, op_.z0), t((a_ + b_) / 2, op_.z1), t(b_, op_.z0)], "A-SYMB", lineweight=18)
                sh.text("避難用開閉窓", t((a_ + b_) / 2, op_.z1 + 150), 1.3, "A-TEXT", "BOTTOM_CENTER")
        if view == "S":
            en = zb["entrance"]
            sh.rect(*t(en["x"][0], en["z"][0]), *t(en["x"][1], en["z"][1]), "A-VIS")
            sh.text(f"アクセント {h.spec['colors']['accent']}", t(en["x"][1] + 200, en["z"][0] + 600), 1.5, "A-TEXT", "LEFT")
        u_lo, u_hi = min(us) - 2500, max(us) + 2500
        sh.line(t(u_lo, h.fgl), t(u_hi, h.fgl), "A-GROUND", lineweight=50)
        sh.line(t(u_lo, 0), t(u_hi, 0), "A-HIDDEN")
        sh.line(t(u_lo, h.fgl + h.spec["site"]["flood_depth"]), t(u_hi, h.fgl + h.spec["site"]["flood_depth"]), "A-FLOOD")
        for name, z in [("パラペット", h.parapet_top), ("RFL", h.fl["RF"]), ("2FL", h.fl["2F"]), ("1FL", h.fl["1F"]),
                        ("FGL", h.fgl), ("設計GL", 0)]:
            sh.line(t(u_lo - 200, z), t(u_lo + 1500, z), "A-SYMB")
            va = "BOTTOM_RIGHT" if name != "設計GL" else "TOP_RIGHT"
            sh.text(f"{name} {'+' if z else '±'}{z:,.0f}", t(u_lo - 400, z + (100 if name != "設計GL" else -100)), 1.6, "A-SYMB", va)
        sh.text("想定浸水深 FGL+1.0m", t(u_hi - 200, h.fgl + h.spec["site"]["flood_depth"] + 150), 1.5, "A-FLOOD", "BOTTOM_RIGHT")
        sh.line(t(min(us), h.fl["1F"]), t(max(us), h.fl["1F"]), "A-VIS")
        sh.text(f"腰壁 二丁掛タイル {h.spec['colors']['assort']}（FGL〜1FL）", t(max(us) - 300, h.fgl + 250), 1.4, "A-TEXT", "BOTTOM_RIGHT")
        sh.text(f"頂部帯 {h.spec['colors']['assort']}（z7,600〜）／2FL見切り {h.spec['colors']['accent']}", t(max(us) - 300, zb["top_band"]["z"][0] - 450), 1.4, "A-TEXT", "BOTTOM_RIGHT")
        p = t(u_lo, -2400)
        sh.text(title, p, 3.2, "A-TEXT", "BOTTOM_LEFT")
    ext_txt = h.spec["finish"]["exterior"]
    k = ext_txt.index("、腰壁") + 1
    sh.text(f"外壁: {ext_txt[:k]}", (18, 38), 2.2, "A-TEXT", paper=True)
    sh.text(f"　　　{ext_txt[k:]}", (18, 34), 2.2, "A-TEXT", paper=True)
    sh.text("窓: 全窓 FIX 樹脂サッシ・Low-E トリプル（LDK の 2 窓はクアッド）（UVカット合わせ）。南・東・西の窓上の箱は外付け電動スクリーンのボックス（M-03）", (18, 29), 2.2, "A-TEXT", paper=True)
    return sh


def building_sections(h, number):
    sh = frame(h, number, "断面図（建物）", 100)
    o = h.outer_dims()
    defs = [("A", "W", 9200.0, (75, 170), "A-A（x=9,200、階段 flight 1 と階段下収納を通る南北断面）"),
            ("B", "S", 1500.0, (75, 55), "B-B（Y1–Y2間、LDK・玄関土間・ジム搬入扉を通る東西断面）")]
    for key, view, c, paper, title in defs:
        uv = uv_fn(view)
        us = [uv(x, y, 0)[0] for x in (o[0], o[2]) for y in (o[1], o[3])]
        t = T(sh, (min(us), 0), paper)
        ds = VIEWS[view][5]
        proj = project(h.boxes, view, cut=ds * c, ground=-h.base_t,
                       filt=lambda b: b.level != "EXT")
        emit(sh, proj, t)
        u_lo, u_hi = min(us) - 3000, max(us) + 3000
        sh.line(t(u_lo, h.fgl), t(u_hi, h.fgl), "A-GROUND", lineweight=50)
        sh.line(t(u_lo, h.fgl + h.spec["site"]["flood_depth"]), t(u_hi, h.fgl + h.spec["site"]["flood_depth"]), "A-FLOOD")
        for f in h.floors:
            z = h.fl[f] + h.ch[f]
            sh.line(t(min(us) + 400, z), t(max(us) - 400, z), "A-HIDDEN")
        zs = [0, h.fgl, h.fl["1F"], h.fl["2F"], h.fl["RF"], h.parapet_top]
        xl = u_lo + 600
        vdim(sh, t, [h.fgl, h.fl["1F"], h.fl["2F"], h.fl["RF"], h.parapet_top], xl + 900)
        for name, z in zip(["設計GL", "FGL", "1FL", "2FL", "RFL", "パラペット"], zs):
            sh.line(t(xl - 600, z), t(xl + 700, z), "A-SYMB")
            sh.text(f"{name} {'+' if z else '±'}{z:,.0f}", t(xl - 700, z + 80), 1.6, "A-SYMB", "BOTTOM_RIGHT")
        sh.text("想定浸水深 FGL+1.0m", t(u_hi - 200, h.fgl + h.spec["site"]["flood_depth"] + 120), 1.5, "A-FLOOD", "BOTTOM_RIGHT")
        sh.text("床下 設備ピット", t((min(us) + max(us)) / 2, h.fl["1F"] - 800), 1.8, "A-TEXT", "MIDDLE_CENTER")
        if key == "A":                                  # v5.1 階段下収納: 天井高 1.0m・1.6m の線（踊場の下 y12,500〜13,850 で収納、flight 2 の下は通路）
            us_ = h.under_stair
            ua, ub = uv(0, h.stairs[0].y_entry, 0)[0], uv(0, h.D - h.t / 2, 0)[0]
            for hh_ in (us_["h_min"], us_["h_max"]):
                sh.line(t(min(ua, ub), h.fl["1F"] + hh_), t(max(ua, ub), h.fl["1F"] + hh_), "A-SYMB", lineweight=25)
                sh.text(f"h={hh_ / 1000:.1f}m", t(min(ua, ub) - 100, h.fl["1F"] + hh_), 1.4, "A-SYMB", "MIDDLE_RIGHT")
            sh.text(f"階段下収納 {us_['def1_area']:.2f}m²（h1.0〜1.6m）", t((ua + ub) / 2, h.fl["1F"] + 300), 1.5, "A-TEXT", "MIDDLE_CENTER")
        grid_u = [(uv(0, g, 0)[0] if view == "W" else uv(g, 0, 0)[0], n) for g, n in zip(h.gy if view == "W" else h.gx,
                                                                                 h.gy_names if view == "W" else h.gx_names)]
        for u, n in grid_u:
            sh.line(t(u, -h.base_t - 300), t(u, h.parapet_top + 800), "A-GRID")
            sh.grid_bubble(t(u, h.parapet_top + 1100), n, 3.0)
        sh.text(f"断面図 {title}", t(u_lo, h.parapet_top + 1700), 3.0, "A-TEXT", "BOTTOM_LEFT")
    side_panel(sh, 300, 282, [("h", "特記"),
                              ("t", f"階高 {h.H['1F']:,}×2／スラブ t={h.slab_t}／壁 RC t={h.t}"),
                              ("t", f"天井高 CH={h.ch['1F']:,}（破線）。天井懐にダクト・浮き床"),
                              ("t", f"1FL=GL+{h.fl['1F']:,}: 想定浸水深(FGL+1.0m)より上"),
                              ("t", "基礎: べた基礎 t=350＋地中梁（RC壁を基礎まで連続）"),
                              ("t", f"階段 1 か所: 蹴上 {h.stairs[0].riser:.0f} × {h.stairs[0].n}段、踏面 {h.stairs[0].tread}、有効幅 各 flight {h.stairs[0].width:,.0f}・踊場 {h.stairs[0].landing_depth:,.0f}（令23条 住宅）"),
                              ("t", f"階段下収納（A-A の h=1.0m／1.6m の線）: 天井高 1.0〜1.6m の部分 {h.under_stair['def1_area']:.2f}m²・{h.under_stair['def1_vol']:.2f}m³")], width=105)
    return sh


def site_sections(h, number):
    sh = frame(h, number, "敷地断面図（平坦・浸水余裕）", 100)
    sb = h.site.bounds
    defs = [("N", "S", 8125.0, (-5000, 18500), (22, 175), "南北断面（建物中央 X2–X3間）"),
            ("E", "W", 8425.0, (-5000, 19500), (22, 70), "東西断面（建物中央 Y2–Y3間）")]
    for key, view, c, (a0, a1), paper, title in defs:
        if key == "N":
            a0, a1 = sb[1] - 1500, sb[3] + 1500
            pts = [(c, y) for y in range(int(a0), int(a1) + 1, 500)]
            uofs = lambda x, y, a0=a0: y - a0
        else:
            a0, a1 = sb[0] - 1500, sb[2] + 1500
            pts = [(x, c) for x in range(int(a0), int(a1) + 1, 500)]
            uofs = lambda x, y, a0=a0: x - a0
        t = T(sh, (0, 0), paper)
        prof = [(uofs(x, y), h.ground(x, y)) for x, y in pts]
        sh.pline(t.pts(prof), "A-TERRAIN", lineweight=35)
        o = h.outer_dims()
        if key == "N":
            u0, u1 = o[1] - a0, o[3] - a0
        else:
            u0, u1 = o[0] - a0, o[2] - a0
        poly = sbox(*t(u0, h.fgl), *t(u1, h.parapet_top))
        sh.hatch_polys([poly], pattern="ANSI31", spacing=1.5)
        sh.rect(*t(u0, h.fgl), *t(u1, h.parapet_top), "A-CUT", lineweight=35)
        for f in ("1F", "2F", "RF"):
            sh.line(t(u0, h.fl[f]), t(u1, h.fl[f]), "A-VIS")
        line = LineString(pts)
        for ln_ in h.fence_lines:                       # 塀（敷地境界・門の線）
            inter = line.intersection(ln_)
            for p in getattr(inter, "geoms", [inter]):
                if p.is_empty or p.geom_type != "Point":
                    continue
                u = uofs(p.x, p.y)
                top = h.fence_top(p.x, p.y)
                sh.rect(*t(u - 150, min(h.fgl, h.ground(p.x, p.y)) - 300), *t(u + 150, top), "A-FENCE")
                sh.text(f"RC塀 天端GL+{top / 1000:.2f}", t(u, top + 400), 1.5, "A-TEXT", "BOTTOM_CENTER")
        L = prof[-1][0]
        sh.line(t(0, 0), t(L, 0), "A-HIDDEN")
        sh.line(t(0, h.fgl + h.spec["site"]["flood_depth"]), t(L, h.fgl + h.spec["site"]["flood_depth"]), "A-FLOOD")
        sh.text("設計上の浸水余裕 FGL+1.0m（ハザード想定なし）", t(L, h.fgl + 1100), 1.6, "A-FLOOD", "BOTTOM_RIGHT")
        sh.text("設計GL±0", t(L, 100), 1.6, "A-TEXT", "BOTTOM_RIGHT")
        sh.text(title + "（縦横同縮尺 1:100）", t(0, h.parapet_top + 1800), 2.8, "A-TEXT", "BOTTOM_LEFT")
        lab = (("門の辺（外側）", 600), ("隣地（北）", L - 2400)) if key == "N" else (("隣地（西）", 600), ("隣地（東）", L - 2400))
        for s_, u in lab:
            sh.text(s_, t(u, 7600), 1.8, "A-TEXT", "MIDDLE_CENTER")
    side_panel(sh, 300, 282, [("h", "地盤（仮定）"),
                              ("t", "敷地は平坦（設計GL±0・FGL+450）。切土・盛土・がけ・水路・高低差なし"),
                              ("t", "浸水: ハザード想定なし（敷地ごとに要確認）。1FL=GL+1,500 と OB-1 の架台は設計上の浸水余裕 FGL+1.0m として維持"),
                              ("t", "高低差・表流水の流入は、実在の敷地を当てはめるときに再検討する（v5.5 は docs/history/site_v55.json）")], width=105)
    return sh


# ================================================================ structure / details
def wall_plan(h, number, wall_rows):
    sh = frame(h, number, "基礎伏図・耐力壁配置図", 100)
    t = T(sh, (0, 0), (45, 64))
    e = h.t / 2
    polys = []
    for w in h.walls:
        if w.floor != "1F" or w.cat != "wall":
            continue
        x0, y0, _, x1, y1, _ = w.rect(w.a, w.b, 0, 1)
        polys.append(sbox(*t(x0, y0), *t(x1, y1)))
        for (e0, e1, te, sg) in w.extra:             # 局所の増し打ち（LDK の南・西）
            lo, hi = sorted((w.c + sg * w.t / 2, w.c + sg * (w.t / 2 + te)))
            ex = (e0, lo, e1, hi) if w.axis == "x" else (lo, e0, hi, e1)
            polys.append(sbox(*t(ex[0], ex[1]), *t(ex[2], ex[3])))
        for op in w.openings:
            ox0, oy0, _, ox1, oy1, _ = w.rect(op.u0, op.u1, 0, 1)
            sh.rect(*t(ox0, oy0), *t(ox1, oy1), "A-HIDDEN")
    from shapely.ops import unary_union
    u = unary_union(polys)
    sh.hatch_polys(list(iter_polygons(u)))
    for pts in iter_lines(u):
        sh.pline(pts, "S-COLS")
    b = [bx for bx in h.boxes if bx.tag == "基礎スラブ"][0]
    sh.rect(*t(b.x0, b.y0), *t(b.x1, b.y1), "S-FNDN")
    grid(h, sh, t)
    hdim(sh, t, h.gx, -1450)
    vdim(sh, t, h.gy, -1450)
    sh.text("べた基礎 t=350（外周 500 張出し）。人通口・ピットの点検経路は S-06", t(h.W / 2, -1000), 1.8, "S-TEXT", "MIDDLE_CENTER")
    sh.view_title("基礎伏図・耐力壁配置図（1階）", "1:100", (24, 22))
    sh.text("南西角は RC の耐力壁（L 字窓の撤回 v4.36・西窓 AW-LW u1,900〜4,000 は v4.38）", t(300, -300), 1.6, "S-TEXT", "MIDDLE_LEFT")
    sh.text("網掛け=RC耐力壁 t=250（1・2階 同位置。1階 LDK の南 350・西 300 は室内側へ増し打ち）、破線=開口", (24, 15), 2.2, "A-TEXT", paper=True)
    sh.text(f"階高 {h.H['1F']:,}（構造スラブ天端の間隔 {h.H['1F']:,} 固定。令78条の2・告示1026号の上限 3,500）。壁厚 250 ≧ max(150, {h.H['1F'] / 22:.0f})", (24, 10), 2.0, "A-TEXT", paper=True)
    sh.text("壁量・壁式構造の規定（平13国交告1026号）", (250, 280), 2.6, "A-TEXT", paper=True)
    sh.table(250, 276, [26, 26, 34, 36, 36], wall_rows, row_h=5.4, h=1.9)
    return sh


def details(h, number):
    sh = frame(h, number, "RC塀・門・庇 詳細図", 30)
    P, S = sh.P, sh.S

    def hatch_rect(x0, y0, x1, y1):
        sh.rect(x0, y0, x1, y1, "A-CUT", lineweight=50)
        sh.hatch_polys([sbox(x0, y0, x1, y1)])

    # (1) RC塀 断面
    x, y = P(55, 100)
    hatch_rect(x - 600, y - 900, x + 600, y - 500)
    hatch_rect(x - 75, y - 500, x + 75, y + 2200)
    sh.line((x - 1500, y), (x + 1500, y), "A-GROUND", lineweight=50)
    sh.text("FGL", (x - 1500, y + 60), 1.8, "A-SYMB")
    for zz in range(0, 2600, 200):
        sh.circle((x - 35, y - 450 + zz), 6, "S-REBAR")
        sh.circle((x + 35, y - 450 + zz), 6, "S-REBAR")
    sh.dim((x + 500, y), (x + 500, y + 2200), (x + 500, y), 90)
    sh.dim((x + 1000, y - 900), (x + 1000, y), (x + 1000, y - 900), 90)
    sh.dim((x - 600, y - 1200), (x + 600, y - 1200), (x - 600, y - 1200), 0)
    sh.text("(1) RC塀（2.2m の RC 壁）断面 S=1:30", P(25, 185), 3.0, "A-TEXT")
    sh.text("壁 H2,200（FGL 基準）t=150 縦横 D10@200 ダブル／基礎 1,200×400・根入れ 900", P(25, 179), 1.9, "A-TEXT")
    sh.text("天端に笠木・忍び返し。止水構造（H600）はいったん廃案（v5.6）", P(25, 175), 1.9, "A-TEXT")
    # (2) 門扉部（車用 W8,400 電動シャッターゲート）立面の寸法
    x, y = P(135, 100)
    hatch_rect(x - 75, y, x + 75, y + 2200)
    sh.line((x - 1500, y), (x + 1500, y), "A-GROUND", lineweight=50)
    sh.rect(x + 150, y, x + 1400, y + 2200, "A-DOOR", lineweight=35)
    sh.text("(2) 門扉 H2,200（人用 W1,200・車用 W8,400）S=1:30", P(108, 185), 3.0, "A-TEXT")
    sh.text("車用は電動シャッターゲート（巻取り式・目隠し・施錠・こじ開け検知）。停電時は内側から手動", P(108, 179), 1.9, "A-TEXT")
    # (5) 連続庇のブラケット（南の断面。外断熱の外側へ鋼製片持ち。熱橋を断熱パッドで切る）
    x, y = P(385, 130)
    hatch_rect(x - 125, y - 900, x + 125, y + 600)                         # RC 壁 t250
    sh.rect(x - 245, y - 900, x - 125, y + 600, "A-CUT")                    # 外断熱 120
    cn = h.spec["exterior"]["canopy"]
    sh.line((x - 245 - 2000, y + 150), (x - 245, y + 150), "A-CUT", lineweight=50)                          # 屋根鋼板（下端）
    sh.line((x - 245 - 2000, y + 150 + cn["t"]), (x - 245, y + 150 + cn["t"]), "A-CUT", lineweight=50)    # 屋根鋼板（上端・勾配 1/100）
    sh.pline([(x - 245, y + 150), (x - 245, y + 150 - 220), (x - 245 - 2000, y + 150)], "A-CUT", closed=True)  # テーパー H 形鋼（根元せい 150→先端 100 の目安）
    sh.rect(x - 245, y + 20, x - 215, y + 280, "A-HIDDEN")                  # 断熱パッド
    sh.text("(5) 連続庇ブラケット断面（南）S=1:30", P(300, 185), 3.0, "A-TEXT")
    sh.text("テーパー H 形鋼 @1,500＋鋼板屋根 1/100", P(300, 179), 1.6, "A-TEXT")
    sh.text("RC へはステンレスボルト＋断熱パッド（熱橋を切る）", P(300, 175), 1.6, "A-TEXT")
    sh.text("先端に内樋（立上り 50）。軒天は LDK 側ベース色", P(300, 171), 1.6, "A-TEXT")
    side_panel(sh, 250, 270, [("h", "特記"),
                              ("t", "RC塀は令62条の8（補強コンクリートブロック造の塀）の対象外。風圧力・地震力に対する構造計算で安全を確認する。H2.2m は 2m 超のため工作物の確認申請の要否を確認"),
                              ("t", "塀は境界の内側に設置。門の辺には塀を設けず、門の線（境界から後退）に塀と門扉を設ける"),
                              ("t", "透水舗装・止水・フラップ弁・目隠し壁の詳細はいったん廃案（docs/history/site_v55.json）")], width=150)
    return sh


def cover(h, dl, sm):
    sh = frame(h, "A-00", "表紙・図面リスト・計画概要", 1, label="—")
    pr = h.spec["project"]
    sh.text(pr["name"], (24, 262), 9.0, "A-TEXT", paper=True)
    sh.text(f"{pr['phase']}図　／　{pr['date']}　／　{pr['designer']}", (24, 250), 3.6, "A-TEXT", paper=True)
    sh.line(sh.P(24, 246), sh.P(396, 246), "A-SYMB", lineweight=50)
    rows = [["項目", "内容"],
            ["建設地", pr["location"]],
            ["主要用途", h.spec["requirements"]["use"]],
            ["用途地域", h.spec["site"]["zoning"]],
            ["敷地面積", f"{sm['site_area']:,.2f} m²（標準仮定敷地 S0・仮定）"],
            ["建築面積", f"{sm['building_area']:.2f} m²（建ぺい率 {sm['coverage'] * 100:.2f}%）"],
            ["延べ面積", f"{sm['total']:.2f} m²（容積率 {sm['far'] * 100:.2f}%）"],
            ["構造・階数", "壁式鉄筋コンクリート造 地上2階"],
            ["高さ", f"最高高さ {h.parapet_top / 1000:.2f}m（設計GL基準）"],
            ["階高・床高", f"1FL GL+{h.fl['1F']:,}／階高 {h.H['1F']:,}×2"],
            ["地盤", f"平坦（仮定）。設計GL±0／FGL GL+{h.fgl}"],
            ["外構", "RC塀 H2.2m・3台用ソーラーカーポート・門（人 W1.2／車 W8.4）・塀の外のゴミ収集庫（4系統）"],
            ["根拠資料", "docs/kawazanyo_design_brief_v3.md（63 章）。" + NOTE_S0]]
    sh.text("計画概要", (24, 238), 4.0, "A-TEXT", paper=True)
    sh.table(24, 233, [36, 160], rows, row_h=7.0, h=2.5)
    sh.text("図面リスト", (236, 238), 4.0, "A-TEXT", paper=True)
    half = (len(dl) + 1) // 2                      # 2段組（表題欄・用紙下端にかからない）
    for x, part in ((236, dl[:half]), (322, dl[half:])):
        sh.table(x, 233, [16, 58, 12], [["図番", "図面名称", "縮尺"]] + [list(r) for r in part], row_h=6.6, h=2.0)
    return sh


def openings_smoke_sheet(h, number):
    """開口部仕様・排煙計画（2階窓・排煙方式の検討、ジム開口の改善）。"""
    import house_legal as HL
    sh = frame(h, number, "開口部仕様・排煙計画", 1, label="—")
    sh.text("開口部仕様・排煙計画（2階の窓仕様と排煙方式の検討、ジム開口部の改善）", (12, 280), 3.6, "A-TEXT", paper=True)
    # (1) 採光
    wt = HL.window_table(h)
    rows = [["階", "居室", "床面積", "必要 15.29%", "ガラス", "有効(K3.0)", "余裕"]]
    for w in wt:
        rows.append([w["floor"], w["room"], f"{w['area']:.1f}", f"{w['need']:.2f}", f"{w['glass']:.2f}", f"{w['eff']:.2f}", f"{w['margin']:.2f}倍"])
    sh.text("(1) 居室の窓と採光（m²）", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [10, 40, 17, 22, 15, 20, 16], rows, row_h=5.0, h=2.0)
    # (2) 排煙
    srows, cap = HL.smoke_systems(h)
    rows = [["階", "防煙区画（居室）", "面積", "方式", "系統", "排煙口→最遠", "参考:自然排煙の必要開放"]]
    for r in srows:
        rows.append([r["floor"], r["room"], f"{r['area']:.1f}", "機械排煙", r["system"], f"{r['inlet_dist']:.1f}m", f"{r['natural_need']:.2f}m²"])
    sh.text("(2) 排煙計画（令126条の2・3）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [10, 40, 14, 18, 16, 20, 30], rows, row_h=5.0, h=2.0)
    rows = [["系統", "区画数", "最大区画", "必要能力", "計画"]]
    for k, c in sorted(cap.items()):
        rows.append([k, str(c["rooms"]), f"{c['max_area']:.1f}m²", f"{c['need']:.0f}m³/分", f"{c['plan']:.0f}m³/分×1台"])
    y = sh.table(12, y - 4, [20, 16, 24, 26, 30], rows, row_h=5.0, h=2.0)
    # (3) 2階の排煙方式の比較
    rows = [["比較項目", "A 機械排煙（採用）", "B 自然排煙（高窓の一部を開閉式）"],
            ["窓", "全室 FIX のまま", "各室に内倒し窓（天井下80cm以内、床面積1/50以上）"],
            ["防犯", "開閉部なし（侵入経路にならない）", "開閉部が増え、2階でも足場があれば弱点"],
            ["気密・断熱", "サッシ開閉部の隙間なし", "開閉部の気密・熱貫流が劣る（Uw 約+0.2）"],
            ["設備", "排煙機・ダクト・予備電源（1階と共用）", "手動開放装置のみ（設備は少ない）"],
            ["維持管理", "年1回の作動点検", "開閉装置の点検・雨仕舞"],
            ["判定", "防犯・断熱・FIX方針と整合 → 採用", "不採用"]]
    sh.text("(3) 2階の排煙方式の比較", (190, 271), 2.8, "A-TEXT", paper=True)
    y2 = sh.table(190, 268, [24, 82, 102], rows, row_h=5.0, h=2.0)
    # (4) ジム開口部の改善
    ge = HL.gym_envelope(h)
    b, a = ge["before"], ge["after"]
    rows = [["項目", "改善前（v3.1）", "改善後（v3.2）"],
            ["窓", "腰高窓 1.5×1.0m ×2（窓台 FL+1,000）", "FIX 高窓 2.1×0.6m ×2（窓台 FL+2,000）"],
            ["外部扉", "南面 両開き搬入扉 1.8×2.4m", "廃止（搬入は玄関から）"],
            ["開口面積", f"{b['win'] + b['door']:.2f} m²", f"{a['win']:.2f} m²"],
            ["開口まわり熱損失", f"{ge['q_before']:.1f} W/K", f"{ge['q_after']:.1f} W/K（{(1 - ge['q_after'] / ge['q_before']) * 100:.0f}%減）"],
            ["防犯", "外部から手の届く窓・扉", "窓下端 地盤+3.05m・防犯合わせガラス（CP、耐貫通5分以上）・開閉部なし"],
            ["採光", "9.00 m²（有効）", f"{a['win'] * 3:.2f} m²（必要 {h.gym.area * 0.1529:.2f}）"]]
    sh.text("(4) ジム開口部の改善（防犯・熱貫流）", (190, y2 - 6), 2.8, "A-TEXT", paper=True)
    y2 = sh.table(190, y2 - 9, [32, 80, 96], rows, row_h=5.0, h=2.0)
    notes = [("h", "窓の仕様（全窓 FIX）"),
             ("t", f"枠: 樹脂サッシ、ガラス: 全窓 Low-E トリプル（アルゴン。LDK の 2 窓はクアッド）＋室外側 UVカット合わせガラス（紫外線約99%カット）、Uw≦{HL.U_WIN:.2f} W/m²K。南・東・西は外付け電動スクリーン（M-03）"),
             ("t", "全窓（1・2階）: 外側を防犯合わせガラス（CP 認定品）。窓台: 居室 FL+1,000、ジム FL+2,000"),
             ("t", "換気は全館空調・全熱交換（窓に依存しない）。排煙時は機械室の給気ダンパーが連動して開く"),
             ("t", "開口 H2,200 で天井 2,800 のため防煙垂れ壁 600（≧500）。欄間パネル100 は不要（ガラス扉の欄間は意匠として残す）（要確認）"),
             ("t", "排煙機: 2F 機械室（天吊り）に 120m³/分×2台（西・東系統）。排煙口は各居室の天井、手動開放装置は床から0.8〜1.5m。予備電源は MC-9（2F 機械室、蓄電池内蔵・30 分以上）")]
    side_panel(sh, 190, y2 - 6, notes, width=210)
    return sh


def energy_sheet(h, number):
    import performance as PF
    sh = frame(h, number, "室内環境・冷暖房負荷・必要発電量（概算）", 1, label="—")
    ind = PF.indoor(h)
    sh.text("室内環境目標・冷暖房負荷・年間電力需要・必要発電量（概算）— 壁芯16.25m角", (12, 280), 3.6, "A-TEXT", paper=True)
    old, new = PF.heat_load(h, ind=PF.OLD_INDOOR), PF.heat_load(h)
    c = PF.CLIMATE
    d = h.spec["requirements"]["indoor"]
    rows = [["室内環境目標（全室・通年）", "温度", "湿度", "絶対湿度", "露点"],
            ["夏（冷房・除湿）", f"{d['summer_t'][0]:.0f}〜{d['summer_t'][1]:.0f}℃", f"{d['rh'][0]}〜{d['rh'][1]}%",
             f"{PF.abs_humidity(d['summer_t'][0], d['rh'][0]):.1f}〜{PF.abs_humidity(d['summer_t'][1], d['rh'][1]):.1f}g/kg",
             f"{PF.dew_point(d['summer_t'][0], d['rh'][0]):.1f}〜{PF.dew_point(d['summer_t'][1], d['rh'][1]):.1f}℃"],
            ["冬（暖房・加湿）", f"{d['winter_t'][0]:.0f}〜{d['winter_t'][1]:.0f}℃", f"{d['rh'][0]}〜{d['rh'][1]}%",
             f"{PF.abs_humidity(d['winter_t'][0], d['rh'][0]):.1f}〜{PF.abs_humidity(d['winter_t'][1], d['rh'][1]):.1f}g/kg",
             f"{PF.dew_point(d['winter_t'][0], d['rh'][0]):.1f}〜{PF.dew_point(d['winter_t'][1], d['rh'][1]):.1f}℃"]]
    sh.text("(1) 室内環境目標", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [44, 26, 22, 40, 34], rows, row_h=5.0, h=2.0)
    win_in = ind["t_win"] - PF.U["window"] * 0.13 * (ind["t_win"] - c["t_win"])
    rows = [["項目", "旧目標", "新目標", "増減"]]

    def r(lab, k, fmt="{:.2f}"):
        a_, b_ = old[k], new[k]
        rows.append([lab, fmt.format(a_), fmt.format(b_), f"{(b_ / a_ - 1) * 100:+.1f}%"])
    r("暖房 設計負荷 kW（冬 上限21℃）", "heat")
    r("冷房 顕熱 kW（夏 下限25℃）", "cool_s")
    r("冷房 潜熱（除湿）kW", "cool_l")
    r("除湿量 L/日（ピーク）", "dehum", "{:.0f}")
    r("加湿量 L/日（ピーク）", "hum", "{:.0f}")
    r("年間 暖房熱量 kWh", "heat_kwh", "{:,.0f}")
    r("年間 冷房・除湿熱量 kWh", "cool_kwh", "{:,.0f}")
    r("年間 加湿熱量 kWh", "hum_kwh", "{:,.0f}")
    sh.text("(2) 冷暖房負荷（旧目標 冬22℃/60%・夏26℃/45% との比較）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [62, 32, 32, 22], rows, row_h=5.0, h=2.0)
    rows = [["系統", "暖房", "冷房（顕熱＋潜熱）", "機器選定（提案）"],
            ["西系統（X1–X3）", f"{new['heat'] * 0.5:.1f}kW", f"{new['cool'] * 0.45:.1f}kW", "全館空調 5.6kW級＋デシカント調湿"],
            ["東系統（X3–X4・ジム/シアター）", f"{new['heat'] * 0.5:.1f}kW", f"{new['cool'] * 0.55:.1f}kW", "全館空調 7.1kW級＋デシカント調湿"]]
    sh.text("(3) 空調機の容量（2系統）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [50, 24, 34, 66], rows, row_h=5.0, h=2.0)
    notes = [("t", f"湿度55〜60%を通年保つため、夏は除湿（露点 約{PF.dew_point(25, 55):.0f}℃まで）、冬は加湿が主な負荷。湿度幅は狭いので、全熱交換＋デシカント（調湿）を各系統に設け、室ごとの湿度センサーで制御する"),
             ("t", f"結露: 冬（外気{c['t_win']}℃）の窓の室内表面温度は約{win_in:.1f}℃で、室内露点 {PF.dew_point(21, 60):.1f}℃を上回る。外断熱のため躯体の熱橋も小さい"),
             ("t", f"条件: {c['name']}、外気 冬{c['t_win']}℃・夏{c['t_sum']}℃（{c['x_sum']}g/kg）、換気 {PF.ACH}回/h（全熱交換 {PF.RECOVERY * 100:.0f}%回収）、HDD {new['hdd']:.0f}・CDD {new['cdd']:.0f}")]
    yl = side_panel(sh, 12, y - 6, notes, width=175)
    en = PF.energy(h, new)
    bsz = PF.battery_sizing(h, en)
    sc = PF.self_consumption(h, en, bsz)
    rows = [["用途", "年間電力 kWh"]] + [[k, f"{v:,.0f}"] for k, v in en["items"]] + [["合計", f"{en['total']:,.0f}"]]
    sh.text("(4) 年間電力需要", (200, 271), 2.8, "A-TEXT", paper=True)
    y2 = sh.table(200, 268, [120, 40], rows, row_h=5.0, h=2.0)
    rows = [["項目", "値"],
            ["必要容量（需要÷{:.0f}kWh/kWp）".format(c["pv_yield"]), f"{en['need_kwp']:.1f} kWp"],
            ["必要容量（余裕20%・劣化/天候）", f"{en['need_kwp_margin']:.1f} kWp"],
            ["必要な架台面積（カーポート被覆率 100%）", f"{en['need_area']:.0f} m²（カーポート {en['cp_area']:.0f}m² では不足分は買電）"],
            ["ソーラーパーゴラ", "いったん廃案（v5.6。docs/history/site_v55.json）"],
            ["3台用ソーラーカーポート", f"{en['cp_area']:.0f}m² → {en['cp_kwp']:.1f}kWp・影損失{en['shade']['carport']['loss'] * 100:.1f}% → {en['cp_gen']:,.0f}kWh"],
            ["合計 年間発電量", f"{en['pv_kwp']:.1f}kWp・{en['pv_gen']:,.0f} kWh（需要の {en['pv_gen'] / en['total'] * 100:.0f}%）"],
            ["全量自家消費（逆潮流なし）", f"自家消費 {sc['self']:,.0f}kWh（{sc['sc_rate'] * 100:.0f}%）・出力抑制 {sc['curtail']:,.0f}kWh・買電 {sc['grid']:,.0f}kWh（自給率 {sc['ss_rate'] * 100:.0f}%）"],
            ["蓄電池（停電時）", f"屋外 OB-1 {bsz['nominal']:.0f}kWh 級: D モード {bsz['rows']['D']['kwh']:.1f}kWh/日 日射ゼロ 新品 {bsz['hours_no_sun'][('D', 'new')]:.1f}h／末期 {bsz['hours_no_sun'][('D', 'eol')]:.1f}h／末期・低温 {bsz['hours_no_sun'][('D', 'eol_cold')]:.1f}h（2 日）、12 月平均の PV {bsz['pv']['carport']['avg']:.1f}kWh/日（カーポート {bsz['pv']['carport']['kwp']:.1f}kWp のみ。全体 {bsz['pv']['now']['kwp']:.1f}kWp は {bsz['pv']['now']['avg']:.1f}）＞ D {bsz['rows']['D']['kwh']:.1f}。停電予約 {bsz['reserve_kwh']}kWh"]]
    sh.text("(5) 必要発電量 — 3台用ソーラーカーポートのみ（パーゴラはいったん廃案）", (200, y2 - 6), 2.8, "A-TEXT", paper=True)
    y2 = sh.table(200, y2 - 9, [62, 140], rows, row_h=5.0, h=2.0)
    side_panel(sh, 200, y2 - 6, [("t", "カーポートは本館とは構造的に分離した独立架台（鉄骨・軒高2.5m）。PV 25 枚 10.2kWp。ソーラーパーゴラ・予約ゾーンはいったん廃案（v5.6）"),
                                 ("t", "影損失は各月21日・30分ごとの太陽位置で本館・塀・仮想隣家（高さ6.5m仮定）の影を追跡して算定"),
                                 ("t", "カーポートは屋根と柱をもつため建築物として扱われる見込み（建築面積に算入・確認申請が必要）。売電しない（全量自家消費・逆潮流なし、v4.39）。余剰は昼の給湯・躯体蓄熱・蓄電池へ、残りは PCS で出力抑制"),
                                 ("t", "実施設計で、発電量シミュレーション（建物・塀の影）と住宅の一次エネルギー計算で確定する")], width=205)
    mrows = [["月", "発電", "需要", "自家消費", "出力抑制", "買電"]]
    for mm in sc["months"]:
        mrows.append([f"{mm['m']}月"] + [f"{mm[k]:,.0f}" for k in ("gen", "load", "self", "curtail", "grid")])
    mrows.append(["計", f"{sc['gen']:,.0f}", f"{sc['load']:,.0f}", f"{sc['self']:,.0f}", f"{sc['curtail']:,.0f}", f"{sc['grid']:,.0f}"])
    sh.text("(6) 全量自家消費の月別収支（kWh、蓄電池 新品・概算）", (12, yl - 2), 2.8, "A-TEXT", paper=True)
    yl = sh.table(12, yl - 5, [18, 26, 26, 26, 26, 26], mrows, row_h=4.6, h=1.8)
    ev = h.spec["battery"]["profile_assumptions"]["ev_kwh_day_future"]
    crows = [["ケース", "自家消費", "出力抑制", "買電", "自家消費率"]]
    for lab, kw in (("0 蓄電池を日常に使わない・給湯は夜", dict(band=0, hw_day=False, heat_shift=0)),
                    ("1 ＋給湯を昼に", dict(band=0, heat_shift=0)),
                    (f"2 ＋蓄電池（停電予約 {bsz['reserve_kwh']:g}kWh より上）", dict(heat_shift=0)),
                    ("3 ＋暖房の30%を昼に（基本・新品）", {}),
                    ("3e 同・蓄電池の寿命末期", dict(eol=True)),
                    (f"4 ＋将来EV {ev:g}kWh/日", dict(ev=ev))):
        r_ = PF.self_consumption(h, en, bsz, **kw)
        crows.append([lab, f"{r_['self']:,.0f}", f"{r_['curtail']:,.0f}", f"{r_['grid']:,.0f}", f"{r_['sc_rate'] * 100:.1f}%"])
    sh.text("(7) 余剰の振り分けの効果（年 kWh）", (12, yl - 6), 2.8, "A-TEXT", paper=True)
    yl = sh.table(12, yl - 9, [70, 26, 26, 26, 22], crows, row_h=4.6, h=1.8)
    side_panel(sh, 12, yl - 4, [("t", f"停電予約（{sc['reserve']:.1f}kWh）は日常に使わない。月平均気温・日内の形・暖房の昼移し30%は仮定。実施設計で時刻別の発電・負荷シミュレーションで確定")], width=175)
    return sh


def orientation_sheet(h, number):
    import performance as PF
    import sightshade as SS
    sh = frame(h, number, "建物の向きと日射取得", 1, label="—")
    g = h.facade_az
    sh.text(f"建物の向きと日射取得 — 南側道路に平行・直交（南面は真南から {abs(g):.1f}° {'西' if g > 0 else '東'}向き）", (12, 280), 3.6, "A-TEXT", paper=True)
    w0, w1 = SS.window_solar(h, 0.0), SS.window_solar(h)
    names = {"S": "南面", "E": "東面", "N": "北面", "W": "西面"}
    rows = [["外壁面", "窓ガラス m²", "向き（真北基準→道路基準）", "暖房期 取得 kWh", "冷房期 取得 kWh"]]
    for k in ("S", "E", "N", "W"):
        a0 = PF.SHGC
        base = SS.SIDE_AZ[k]
        rows.append([names[k], f"{w1['glass'][k]:.2f}", f"{base:+.0f}° → {base + g:+.1f}°（真南から西回り）",
                     f"{w0['heat'][k]:,.0f} → {w1['heat'][k]:,.0f}", f"{w0['cool'][k]:,.0f} → {w1['cool'][k]:,.0f}"])
    rows.append(["合計", f"{sum(w1['glass'].values()):.2f}", "", f"{sum(w0['heat'].values()):,.0f} → {sum(w1['heat'].values()):,.0f}",
                 f"{sum(w0['cool'].values()):,.0f} → {sum(w1['cool'].values()):,.0f}"])
    sh.text("(1) 窓からの日射取得（Low-E 南北 g0.45・東西 g0.28、外付けスクリーン 5〜9月、日照率 45%）", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [24, 26, 66, 40, 40], rows, row_h=5.2, h=2.0)
    h0, h1 = PF.heat_load(h, gamma=0.0), PF.heat_load(h)
    e1 = PF.energy(h, h1)
    rows = [["項目", "真北基準（回転前）", "南側道路基準（計画）", "差"],
            ["冷房ピークの窓日射取得 kW", f"{w0['peak']:.2f}", f"{w1['peak']:.2f}", f"{(w1['peak'] - w0['peak']) * 1000:+.0f} W"],
            ["冷房 顕熱 設計負荷 kW", f"{h0['cool_s']:.2f}", f"{h1['cool_s']:.2f}", f"{(h1['cool_s'] - h0['cool_s']) * 1000:+.0f} W"],
            ["年間 暖房熱量 kWh（日射取得控除後）", f"{h0['heat_kwh']:,.0f}", f"{h1['heat_kwh']:,.0f}", f"{h1['heat_kwh'] - h0['heat_kwh']:+,.0f}"],
            ["年間 冷房・除湿熱量 kWh", f"{h0['cool_kwh']:,.0f}", f"{h1['cool_kwh']:,.0f}", f"{h1['cool_kwh'] - h0['cool_kwh']:+,.0f}"],
            ["カーポート（傾斜3°）の年間日射 kWh/m²", f"{SS.annual_poa(3, 0):,.0f}", f"{SS.annual_poa(3, g):,.0f}", f"{(e1['f_cp'] - 1) * 100:+.2f}%"],
            ["影損失（パーゴラ／カーポート）", "—", f"—／{e1['shade']['carport']['loss'] * 100:.2f}%", ""],
            ["年間発電量 kWh", "—", f"{e1['pv_gen']:,.0f}（需要 {e1['total']:,.0f} の {e1['pv_gen'] / e1['total'] * 100:.0f}%）", ""]]
    sh.text("(2) 冷暖房負荷・発電量への影響", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [70, 40, 64, 30], rows, row_h=5.2, h=2.0)
    side_panel(sh, 12, y - 6, [("h", "評価"),
        ("t", f"建物・カーポート・塀を、門の辺（真東西から{abs(g):.1f}°傾く仮定値）に平行・直交させた。南面は真南から{abs(g):.1f}°{'西' if g > 0 else '東'}を向く"),
        ("t", "窓の日射取得は、東面が冬に少し増え、西面が冬・夏とも少し減る。合計ではほぼ変わらない（窓が小さい FIX 窓中心の外皮のため、方位の影響は小さい）"),
        ("t", "太陽光は真南から12°程度の振れでは年間日射の減少が 0.2%未満で、発電量への影響は無視できる"),
        ("t", "敷地との関係では、建物と塀・門の辺が平行になり、南側の駐車場・アプローチの配置に無駄がなくなる。隣地（西・北・東）は外装面から 2.0m、門の辺は 12.0m（標準仮定敷地 S0）")], width=300)
    return sh


def glazing_uv_sheet(h, number):
    """窓仕様（全窓 樹脂サッシ・Low-E トリプル）と紫外線対策（UVカット合わせガラス・外付け電動スクリーン）。"""
    import performance as PF
    import sightshade as SS
    from shapely.geometry import box as sbox
    gz, us = h.spec["glazing"], h.spec["uv_shading"]
    sh = frame(h, number, "窓仕様・紫外線対策", 1, label="—")
    sh.text("窓仕様・紫外線対策 — 全窓 樹脂サッシ＋Low-E トリプルガラス（LDK の 2 窓はクアッド）、UVカット合わせガラス＋外付け電動スクリーン", (12, 280), 3.6, "A-TEXT", paper=True)
    names = {"S": "南", "E": "東", "N": "北", "W": "西"}
    blinded = {id(op) for op, _ in h.blinds}
    rows = [["記号", "階", "名称", "方位", "W×H", "Low-E の種類", "g", "外付けスクリーン"]]
    for op in sorted((o for o in h.openings(exterior=True) if o.kind == "window"), key=lambda o: (o.floor, "SEWN".index(o.side), o.u0)):
        qd = gz.get("quad") or {}
        t = (qd["types"] if op.label in qd.get("labels", []) else gz["types"])[gz["side_type"][op.side]]
        rows.append([op.label, op.floor, op.name.replace("FIX", "FIX "), names[op.side], f"{op.width:,.0f}×{op.height:,.0f}",
                     t["name"].replace(" Low-E トリプル", ""), f"{SS.op_g(h, op):.2f}", "あり（電動）" if id(op) in blinded else "—"])
    sh.text(f"(1) 窓の一覧（全{len(rows) - 1}か所・すべて FIX）", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [14, 10, 36, 12, 24, 24, 12, 30], rows, row_h=4.8, h=2.0)
    rows = [["項目", "仕様"],
            ["サッシ", gz["frame"] + f"、Uw≦{gz['uw']:.2f} W/m²K"],
            ["ガラス（1階）", gz["build_1f"]],
            ["ガラス（LDK の AW-LS・AW-LW）", f"{gz['quad']['build_1f'].split('   #')[0]}。{gz['quad']['name']} Ug {gz['quad']['ug']:.2f}・Uw {gz['quad']['uw']:.2f}。結露は夜間 ZIP で {min(r_[2] for r_ in PF.condensation(h)['rows']):.1f}℃（吹出しなし）"],
            ["ガラス（2階）", gz["build_2f"]],
            ["Low-E", f"膜 {gz['low_e']}面、Ug {gz['ug']:.2f} W/m²K。南・北は日射取得型（冬の日射を取り込む）、東・西は遮熱型（朝夕の低い日射を防ぐ）"],
            ["紫外線", f"室外側の合わせガラス中間膜で紫外線を約{(1 - gz['tuv']) * 100:.0f}%カット（透過率 {gz['tuv'] * 100:.0f}%以下）。全窓共通"],
            ["外付けスクリーン", f"{us['type']}。{'・'.join(names[k] for k in us['sides'])}面の窓 {len(h.blinds)}か所、{us['months'][0]}〜{us['months'][-1]}月は日射センサーで自動降下（遮蔽係数 {us['fc']:.2f}）"]]
    sh.text("(2) 窓の仕様（全窓共通・LDK の 2 窓はクアッド）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [30, 142], rows, row_h=5.0, h=2.0)
    # (3) 紫外線
    uv = SS.uv_exposure(h)
    rows = [["ガラスの種類", "紫外線透過率", "室内に入る紫外線 kWh/年", "カット率"]]
    for n_, t_, kwh in uv["cases"]:
        rows.append([n_, f"{t_ * 100:.1f}%", f"{kwh:.2f}", f"{(1 - kwh / uv['tot_inc']) * 100:.1f}%"])
    sh.text(f"(3) 紫外線のカット効果（窓面に当たる紫外線 年 {uv['tot_inc']:.1f} kWh = 日射の{uv['frac'] * 100:.0f}%）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [70, 26, 46, 30], rows, row_h=5.0, h=2.0)
    # (4) 冷暖房への影響
    base = PF.heat_load(h, shgc=PF.SHGC, blinds=False)
    noblind = PF.heat_load(h, blinds=False)
    plan = PF.heat_load(h)
    rows = [["項目", "旧（全窓 遮熱型・スクリーンなし）", "Low-E 使い分けのみ", "本計画（＋外付けスクリーン）"],
            ["冷房ピークの窓日射取得 kW", f"{base['solar']:.2f}", f"{noblind['solar']:.2f}", f"{plan['solar']:.2f}"],
            ["冷房 顕熱 設計負荷 kW", f"{base['cool_s']:.2f}", f"{noblind['cool_s']:.2f}", f"{plan['cool_s']:.2f}"],
            ["暖房期の窓日射取得 kWh", f"{sum(base['ws']['heat'].values()):,.0f}", f"{sum(noblind['ws']['heat'].values()):,.0f}", f"{sum(plan['ws']['heat'].values()):,.0f}"],
            ["冷房期の窓日射取得 kWh", f"{sum(base['ws']['cool'].values()):,.0f}", f"{sum(noblind['ws']['cool'].values()):,.0f}", f"{sum(plan['ws']['cool'].values()):,.0f}"],
            ["年間 暖房熱量 kWh", f"{base['heat_kwh']:,.0f}", f"{noblind['heat_kwh']:,.0f}", f"{plan['heat_kwh']:,.0f}"],
            ["年間 冷房・除湿熱量 kWh", f"{base['cool_kwh']:,.0f}", f"{noblind['cool_kwh']:,.0f}", f"{plan['cool_kwh']:,.0f}"]]
    sh.text("(4) 冷暖房負荷への影響", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [52, 46, 36, 46], rows, row_h=5.0, h=2.0)
        # (5) 窓上部の詳細（模式図 1:5）
    px0, py0, k = 228, 212, 1 / 8.0

    def Q(x, z):
        return sh.P(px0 + x * k, py0 + z * k)

    def R(x0, z0, x1, z1, layer="A-VIS", **kw):
        a, b = Q(x0, z0), Q(x1, z1)
        sh.rect(a[0], a[1], b[0], b[1], layer, **kw)
        return sbox(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
    sh.text("(5) 窓上部 断面詳細（模式図 1:8）", (200, 271), 2.8, "A-TEXT", paper=True)
    rc = R(120, 0, 370, 420, "A-CUT", lineweight=50)
    sh.hatch_polys([rc], spacing=1.0)
    ins = R(20, 200, 120, 420, "A-CUT-LGS")
    sh.hatch_polys([ins], pattern="ANSI37", spacing=0.6, layer="A-CUT-INS")
    R(0, 200, 20, 420, "A-CUT-LGS")
    R(-30, 0, 120, 200, "A-DOOR", lineweight=35)                       # スクリーンボックス
    sh.circle(Q(45, 110), 55 * k, "A-DOOR")                            # 巻き取った生地（ローラー）
    sh.circle(Q(45, 110), 20 * k, "A-DOOR")
    R(125, -80, 205, 0, "A-DOOR", lineweight=35)                       # サッシ枠（上枠）
    R(140, -420, 190, -80, "A-GLAZ", lineweight=25)                    # ガラス（トリプル 約50mm）
    for xg in (148, 168):
        sh.line(Q(xg, -420), Q(xg, -80), "A-GLAZ")
    sh.line(Q(45, 55), Q(45, -400), "A-DOOR", lineweight=35)           # 下ろした生地
    R(15, -420, 75, -400, "A-DOOR")                                    # 下端バー
    R(30, -400, 60, 0, "A-HIDDEN")                                     # 両側の ZIP レール（奥）
    sh.line(Q(370, -420), Q(370, 420), "A-VIS")
    sh.line(Q(-60, -430), Q(400, -430), "A-HIDDEN")
    labels = [((300, 400), "RC 壁 250"), ((70, 340), "外断熱 100"), ((10, 270), "外装 20"),
              ((60, 100), f"スクリーンボックス H{us['box']['h']}×D{us['box']['d']}（外断熱層に埋込）"),
              ((180, -40), "樹脂サッシ（FIX）"), ((165, -170), "Low-E トリプル（Ar）＋室外側 UVカット合わせ"),
              ((45, -290), "生地（開口率5%・UVカット・雨で洗われる）"), ((60, -390), "ZIP レール（生地端を保持・羽根なし）")]
    for (x_, z_), t_ in labels:
        p = Q(x_, z_)
        q = sh.P(px0 + 58, py0 + z_ * k)
        sh.line(p, q, "A-SYMB")
        sh.circle(p, 0.4, "A-SYMB")
        sh.text(t_, (q[0] + 1, q[1] - 0.8), 1.9, "A-TEXT")
    sh.text("屋外", Q(-60, 430), 2.2, "A-TEXT")
    sh.text("室内", Q(390, 430), 2.2, "A-TEXT")
    notes = [("h", "紫外線対策の考え方"),
             ("t", "① ガラス: 全窓の室外側を UVカット中間膜の合わせガラスとし、紫外線を約99%止める（家具・床の退色、肌への影響を抑える）。1・2階とも防犯合わせガラス（CP）を兼ねる"),
             ("t", "② 外付け電動スクリーン（ZIP型）: 南・東・西の窓は、日射と紫外線をガラスの外で止める。羽根（スラット）がなく、ほこりが溜まらず清掃不要に近い。夏（5〜9月）は日射センサーで自動降下、冬は上げて日射を取り込む。強風時は自動で巻き上げる"),
             ("t", "③ Low-E の使い分け: 南・北は日射取得型で冬の暖房を助け、夏の南面はスクリーンで遮る。東・西は低い朝夕日を防ぐ遮熱型"),
             ("t", "④ 屋外: 玄関庇（出2.0m）、カーポート屋根が、屋外の作業・乗降時の日よけになる"),
             ("t", "数値は概算（日射の5%を紫外線とし、ガラスの透過率は代表値）。実施設計でガラス・スクリーンのメーカー値により確定する")]
    side_panel(sh, 200, 146, notes, width=195)
    return sh


def interior_policy_sheet(h, number):
    """内装設計方針: 安全（子どもの挟み込み・転落ほか）と清掃・メンテナンスの容易さ。"""
    import interior as IN
    sp = h.spec["interior"]
    sh = frame(h, number, "内装設計方針（安全・清掃性）", 1, label="—")
    sh.text("内装設計方針 — 「すばらしいデザインは安全であるべき」「清掃とメンテナンスが簡易であるべき」", (12, 280), 3.6, "A-TEXT", paper=True)
    rows = [["危険", "対策（設計で決めること）", "対象"]] + [list(r) for r in IN.SAFETY]
    sh.text("(1) 安全 — 危険をデザインでなくす", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [24, 136, 28], rows, row_h=5.2, h=1.8)
    rows = [["部位", "清掃・メンテナンスを簡単にする選び方"]] + [list(r) for r in IN.MAINTENANCE]
    sh.text("(2) 清掃・メンテナンス — 手入れの頻度を減らす", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [24, 164], rows, row_h=5.2, h=1.8)
    st = sp["stair"]
    rows = [["階段", "蹴上 R", "踏面 T", "勾配 R/T（≦6/7）", f"2R+T（{st['step_rule'][0]}〜{st['step_rule'][1]}）", "有効幅", "蹴込み", "判定"]]
    for c in IN.stair_checks(h):
        rows.append([c["name"], f"{c['riser']:.1f}", f"{c['tread']:.0f}", f"{c['slope']:.3f}", f"{c['rule']:.0f}", f"{c['width']:,.0f}",
                     f"{st['max_nosing_gap']}以下（蹴込み板あり）", "OK" if c["ok_slope"] and c["ok_rule"] else "NG"])
    sh.text("(3) 階段の寸法（品確法 高齢者等配慮 等級5相当で確認）", (205, 271), 2.8, "A-TEXT", paper=True)
    y2 = sh.table(205, 268, [16, 16, 16, 30, 30, 16, 40, 12], rows, row_h=5.0, h=2.0)
    hg = sp["head_gap"]
    rows = [["位置", "長さ", "高さ", "端部のすき間", "判定"]]
    for g in IN.guard_gaps(h):
        gaps = "・".join("0（壁に接する）" if v < 1 else (f"{v:,.0f}（降り口の通路）" if v > hg[1] else f"{v:.0f}") for v in g["gaps"])
        bad = any(hg[0] <= v <= hg[1] or sp["finger_gap"][0] <= v <= sp["finger_gap"][1] for v in g["gaps"])
        rows.append([f"{g['stair']} 2階開口", f"{g['length']:,.0f}", f"{g['height']:,.0f}", gaps, "NG" if bad else "OK"])
    rows.append(["階段の間の手すり壁", "全長", f"2FL+{sp['guard_height']:,}", "上下の階段で連続（すき間なし）", "OK"])
    sh.text(f"(4) 手すり壁・腰壁（頭部 {hg[0]}〜{hg[1]}mm・指 {sp['finger_gap'][0]}〜{sp['finger_gap'][1]}mm のすき間をつくらない）", (205, y2 - 6), 2.8, "A-TEXT", paper=True)
    y2 = sh.table(205, y2 - 9, [40, 18, 22, 80, 16], rows, row_h=5.0, h=2.0)
    # 手すり壁の模式図（手すり子・横桟なしのパネル）
    bx, by = 215, y2 - 52
    sh.text("(5) 手すり壁の考え方（模式図）", (205, y2 - 6), 2.8, "A-TEXT", paper=True)
    for k, (title, panel) in enumerate((("採用: すき間のないパネル", True), ("不採用: 手すり子・横桟", False))):
        x0 = bx + k * 60
        sh.rect(*sh.P(x0, by), *sh.P(x0 + 40, by + 30), "A-VIS" if panel else "A-HIDDEN", lineweight=35)
        if panel:
            sh.hatch_polys([sbox_(sh, x0, by, x0 + 40, by + 30)], pattern="ANSI37", spacing=1.2, layer="A-CUT-INS")
        else:
            for xx in range(1, 8):
                sh.line(sh.P(x0 + xx * 5, by), sh.P(x0 + xx * 5, by + 30), "A-HIDDEN")
            sh.line(sh.P(x0, by + 8), sh.P(x0 + 40, by + 8), "A-HIDDEN")
            sh.text("すき間に頭・足がかり", (x0 + 20, by + 14), 1.8, "A-TEXT", "MIDDLE_CENTER", paper=True)
        sh.line(sh.P(x0 - 2, by + 30), sh.P(x0 + 42, by + 30), "A-VIS", lineweight=50)
        sh.text(title, (x0, by - 5), 2.0, "A-TEXT", paper=True)
    sh.text(f"H{sp['guard_height']:,}", (bx - 2, by + 15), 1.8, "A-TEXT", "MIDDLE_RIGHT", paper=True)
    side_panel(sh, 205, by - 12, [("h", "一貫させること"),
        ("t", sp["principles"][0]), ("t", sp["principles"][1]),
        ("t", "見た目のための凹凸（オープン棚・間接照明の溝・格子・スリット）は、危険かほこり溜まりになるなら採用しない。意匠は素材の質感・色・光（窓の位置）でつくる"),
        ("t", "各室の仕上げは I-02 内装仕上表による。建具金物（指はさみ防止・ソフトクローズ・非常解錠）は A-09 建具表の全建具に適用")], width=195)
    return sh


def sbox_(sh, x0, y0, x1, y1):
    from shapely.geometry import box as sbox
    a, b = sh.P(x0, y0), sh.P(x1, y1)
    return sbox(a[0], a[1], b[0], b[1])


def color_sheet(h, number):
    """内装配色・壁面積の検証（v4.29）: 明るい壁（アイボリー・オフホワイト系 IV1・IV2）の割合は開口（窓・扉・室内窓）を引いた正味。施主の命令は 50〜70%。"""
    import interior_shell as IS
    sh = frame(h, number, "内装配色・壁面積の検証", 1, label="—")
    sh.text("内装配色・壁面積の検証 — 施主の命令「壁の50%〜70%において、アイボリー、オフホワイト系の色味を使用すること」", (12, 280), 3.6, "A-TEXT", paper=True)
    cp = h.spec["interior_color_plan"]
    rows = IS.wall_color_table(h)
    agg = {}
    for r in rows[:-1]:
        a = agg.setdefault((r["floor"], r["room"]), [0, 0.0, 0.0, r["light_code"], r["dark_code"]])
        a[0] += r["faces"]
        a[1] += r["area"]
        a[2] += r["light"]
    body = [["階", "室", "壁面積 m²", "明るい m²", "割合", "明/暗", "判定"]]
    for (f, n), (nf, A, L, lc, dc) in agg.items():
        body.append([f, n, f"{A:.1f}", f"{L:.1f}", f"{100 * L / A:.1f}%", f"{lc}/{dc}", "OK" if 0.5 - 1e-6 <= L / A <= 0.7 + 1e-6 else "NG"])
    t = rows[-1]
    body.append(["全体", "全室の合計（目標 60±5%）", f"{t['area']:.1f}", f"{t['light']:.1f}", f"{100 * t['share']:.1f}%", "", "OK" if t["ok"] else "NG"])
    half = (len(body) + 1) // 2
    cols = [9, 56, 20, 20, 15, 18, 10]
    sh.text("(1) 壁面積の検証（室＝階・室名ごと。開口を引いた正味）", (12, 273), 2.4, "A-TEXT", paper=True)
    y1 = sh.table(12, 270, cols, body[:half], row_h=3.6, h=1.3)
    y2 = sh.table(12 + sum(cols) + 6, 270, cols, [body[0]] + body[half:], row_h=3.6, h=1.3)
    yy = min(y1, y2) - 6
    sh.text("(2) 色の割当（sRGB。LRV＝相対輝度 Y×100）", (12, yy), 2.4, "A-TEXT", paper=True)
    import lighting as LG
    pal = h.spec["interior_palette"]
    cm = cp["materials"]
    crow = [["記号", "色", "LRV", "使い方", "見本"]]
    use = {"IV1": "明るい壁（主）。LDK・キッチン・動線・水回り・機械室・前室・ジム上部", "IV2": "明るい壁（副）。居室・主寝室・図書室・シアター",
           "W1": "シアター・前室のアクセント壁", "W2": "主寝室のアクセント壁、シアターの天井", "W3": "LDK・動線・図書室・機械室のアクセント壁",
           "W4": "キッチン・居室・収納のアクセント壁、トイレ・玄関土間の腰 H1,000", "W5": "水回りのアクセント壁、ジムの腰 H1,200、巾木、蹴込み板、窓台前面"}
    for k in ("IV1", "IV2", "W1", "W2", "W3", "W4", "W5"):
        hx = cp["light"][k] if k in cp["light"] else cp["walls_dark"][k]
        crow.append([k, hx, f"{LG.lrv(hx) * 100:.1f}", use[k], ""])
    fuse = {"F1": "シアター・前室の床、段鼻", "F2": "居室・LDK・キッチン・動線・図書室・階段の踏面", "F3": "水回りの床（トイレ・洗面・脱衣・ランドリー・浴室）", "F4": "機械室の床", "F5": "玄関土間・ジムの床"}
    for k, hx in cp["floors"].items():
        crow.append([k, hx, f"{LG.lrv(hx) * 100:.1f}", fuse[k], ""])
    crow.append(["C2", cp["ceiling"]["C2"], f"{LG.lrv(cp['ceiling']['C2']) * 100:.1f}", "天井（シアターだけ W2）", ""])
    ccols = [14, 18, 12, 140, 10]
    yb = sh.table(12, yy - 3, ccols, crow, row_h=3.8, h=1.35)
    for ri, row in enumerate(crow):
        if ri == 0:
            continue
        top, bot = sh.last_table_rows[ri]
        x0 = 12 + sum(ccols[:4]) + 1.5
        sh.hatch_polys([sbox_(sh, x0, bot + 0.4, x0 + 7, top - 0.4)], layer="A-COLOR", solid=True, rgb=_hex_rgb(row[1]))
    notes = ["暗い壁（アクセント壁）の位置は I-03・I-04 家具配置図に太線（全高）・細線（腰）で示す。暗い壁は耐汚染の艶消し仕上げ（無機顔料系の塗料は要確認）",
             "動線室（廊下・ホール・階段室）の全高の暗い壁は、角・戸口・階段口から 600 以上離し、階段に直交する面（上り口・下り口の正面）には置かない。不足分は H1,400 以下の腰で補う",
             "反射率は相対輝度 Y（LRV）。照度は天井・壁（面積加重）・床の相互反射で利用率を補正して求め（lighting.refl_factor）、光束は変えない。全室で目標以上",
             "CG は I01・I02・I03・I14 の4カットのみ新配色で再レンダー。I04〜I13 は旧配色のまま（ブリーフ37章・README・render_log に明記）"]
    yn = yb - 6
    for n_ in notes:
        sh.text("・" + n_, (14, yn), 2.0, "A-TEXT", paper=True)
        yn -= 4.2
    print(f"  {number} 下端 y: {min(y1, y2):.0f} / {yb:.0f} / {yn:.0f}")
    return sh


def finish_sheet(h, number):
    import interior as IN
    sh = frame(h, number, "内装仕上表", 1, label="—")
    sh.text("内装仕上表 — 安全で、掃除と手入れが簡単な仕上げに統一", (12, 280), 3.6, "A-TEXT", paper=True)
    rows = [["階", "室名", "面積", "床", "巾木", "壁", "天井", "配色（v4.29）", "安全・清掃の要点"]]
    for f, n, c, a, (fl, sk, wa, ce, note) in IN.finish_schedule(h):
        col = IN.color_of(h, n)["text"]
        rows.append([f, n + (f" ×{c}" if c > 1 else ""), f"{a:.1f}", fl, sk, wa, ce, col, note])
    y = sh.table(12, 272, [8, 28, 9, 60, 34, 54, 30, 66, 103], rows, row_h=3.6, h=1.35)
    sh.text("共通: 出隅 R10（手の届く高さ）、コンセントはシャッター付き、床の段差5mm以下（掃除ロボット走行）、照明は調光・調色 LED、家具は突っ張り式（RC 壁に固定しない）。数量・品番は実施設計で決める",
            (12, y - 5), 2.2, "A-TEXT", paper=True)
    exterior_finish_table(h, sh, y - 14)
    return sh


def _hex_rgb(hx):
    return tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))


def exterior_finish_table(h, sh, y):
    """外部仕上表・色彩計画（色はいずれも仮定。施主指定 2026-10-23）。"""
    c = h.spec["colors"]
    sh.text("外部仕上表・色彩計画 — 色はいずれも仮定（実物の見本板で確認）", (12, y + 4), 3.0, "A-TEXT", paper=True)
    rows = [["部位", "範囲", "仕上げ", "色", "見本"],
            ["外壁 ベース（約70%）", "一般部 1FL〜RFL−300、窓の抱き", "外装塗装（微弾性・つや消し、砂骨の塗り肌）", c["base"], ""],
            ["外壁 アソート（約25%）腰壁", "FGL〜1FL（GL+1,500）外周4面", "磁器質タイル 二丁掛 227×60・半つや・目地8（目地 " + c["tile_joint"] + "）", c["assort"], ""],
            ["アソート 頂部帯・笠木・窓枠・ZIPボックス", "RFL−300〜パラペット天端／窓枠 見付60", "外装塗装／アルミ笠木 フッ素樹脂焼付／樹脂サッシ外観色", c["assort"], ""],
            ["外壁 アクセント（約5%）", "玄関まわり 南面 x7,300〜10,900・庇・玄関扉・2FL見切り", "外装塗装／鋼製防犯扉 焼付／アルミ見切り", c["accent"], ""],
            ["塀（RC＋外装塗装）", "H2.0m以上、区間2mごとに5段階の個体差", "微弾性・つや消し。指定範囲 " + c["fence_range"][0] + "〜" + c["fence_range"][1], c["fence"], ""],
            ["土間コンクリート", "駐車場（カーポートの下）", "金ゴテ・ほうき目", c["dotcon"], ""],
            ["コンクリート（指定のない面）", "門柱・外部階段・ポーチ・基礎・見切り", "RC打放し（撥水クリア）／金ごて・刷毛引き", c["concrete"], ""],
                        ["門扉・忍び返し", "電動スライド／人用 H2,000", "アルミ形材 目隠しパネル（アソート色）／スチール黒", c["assort"], ""],
            ["防草砂利", "外壁まわり 幅1,000", "砕石 5〜13号", c["gravel"], ""]]
    cols = [46, 58, 76, 14, 10]
    bottom = sh.table(12, y, cols, rows, row_h=4.0, h=1.5)
    for ri, row in enumerate(rows):          # 色見本
        if ri == 0:
            continue
        top, bot = sh.last_table_rows[ri]
        x0 = 12 + sum(cols[:4]) + 2
        sh.hatch_polys([sbox_(sh, x0, bot + 0.4, x0 + 6, min(top - 0.4, bot + 4.4))], layer="A-COLOR", solid=True, rgb=_hex_rgb(row[3]))
    return bottom


def wifi_sheet(h, number):
    """館内 Wi-Fi の電波計画（v4.32: 16 台（v4.46: 18 台）・出力表・水回りの抑制・室ごとの集計）。"""
    import wifi as WF
    from shapely.geometry import box as sbox
    from shapely.ops import unary_union
    w = h.spec["wifi"]
    M = WF.Model(h)
    stats = WF.room_stats(h, model=M)
    sm = WF.summarize(stats, w)
    aps = w["aps"]
    sh = frame(h, number, "Wi-Fi 電波計画", 200)
    sh.text("館内 Wi-Fi 電波計画 — 上質な室は全面 −55dBm 以上、水回りは −65〜−70dBm に抑制（5GHz・床上 1.2m・壁とスラブの減衰込みの簡易モデル）", (12, 280), 3.4, "A-TEXT", paper=True)
    bands = [(-55, 999, 3, "−55dBm 以上（上質な室の目標・高速）"), (-67, -55, 4, "−67〜−55dBm（快適）"),
             (-75, -67, 2, "−75〜−67dBm（水回りの目標 −65〜−70・一般部の下限）"), (-999, -75, 1, "−75dBm 未満（不安定）")]
    for k, f in enumerate(("1F", "2F")):
        t = T(sh, (0, 0), (22 + k * 112, 150))
        cut = h.fl[f] + 1200
        g = 250
        solid = unary_union([sbox(*t(b.x0, b.y0), *t(b.x1, b.y1)) for b in h.boxes
                             if b.cat == "wall" and b.level != "EXT" and b.z0 < cut < b.z1])
        pts, vals = [], []
        for r, p in M.room_points(f, 500):
            v = M.best(aps, f, p)
            pts.extend(map(tuple, p))
            vals.extend(v)
        for lo, hi, col, _ in bands:
            polys = [sbox(*t(x - g, y - g), *t(x + g, y + g)) for (x, y), v in zip(pts, vals) if lo <= v < hi]
            if polys:
                u = unary_union(polys).difference(solid)
                sh.hatch_polys(list(iter_polygons(u)), solid=True, color=col)
        for b in h.boxes:
            if b.cat in ("wall", "partition") and b.level != "EXT" and b.z0 < cut < b.z1 and b.mat != "insul":
                sh.rect(*t(b.x0, b.y0), *t(b.x1, b.y1), "A-CUT" if b.cat == "wall" else "A-CUT-LGS", lineweight=35 if b.cat == "wall" else 18)
        for s_ in stats:                                              # 水回り: 枠＋中央値
            if s_["floor"] == f and s_["cls"] == "quiet":
                r = next(r for r in h.rooms if r.floor == f and r.name == s_["name"])
                x0, y0, x1, y1 = r.rect
                sh.rect(*t(x0 + 60, y0 + 60), *t(x1 - 60, y1 - 60), "A-ALT", lineweight=25)
                sh.text(f"{s_['med']:.0f}", t((x0 + x1) / 2, (y0 + y1) / 2), 1.7, "A-TEXT", "MIDDLE_CENTER")
        for a_ in aps:
            if a_["floor"] != f:
                continue
            x, y = a_["xy"]
            sh.circle(t(x, y), 1.6 * sh.S, "A-CUT", lineweight=35)
            sh.text(a_["id"][2:], t(x, y), 1.2, "A-TEXT", "MIDDLE_CENTER")
            if a_.get("tune"):
                sh.text("★", t(x, y + 750), 2.0, "A-TEXT", "MIDDLE_CENTER")
        n_ap = sum(a_["floor"] == f for a_ in aps)
        sh.text(f"{'1階' if f == '1F' else '2階'}（AP {n_ap}台）", t(0, -1500), 2.6, "A-TEXT", "TOP_LEFT")
    x = 22
    for lo, hi, col, lab in bands:                                     # 凡例（図の下に横並び）
        sh.hatch_polys([sbox(*sh.P(x, 133), *sh.P(x + 5, 136.5))], solid=True, color=col)
        sh.text(lab, (x + 6.5, 134.0), 1.7, "A-TEXT", paper=True)
        x += 6.5 + _text_width(lab, 1.7) + 4
    sh.text("赤枠＝水回り（数字は室の受信強度の中央値 dBm）　★＝水回りの調整に使う AP（竣工時に出力を 1dB 刻みで合わせる）　丸の数字＝AP 番号", (22, 128), 1.8, "A-TEXT", paper=True)
    # (2) 水回り
    sh.text("(2) 水回り 9 室の受信強度（dBm）", (12, 122), 2.4, "A-TEXT", paper=True)
    rows = [["室", "最小", "中央値", "上位10%", "判定"]]
    q = w["quiet"]
    for s_ in (s for s in stats if s["cls"] == "quiet"):
        ok = q["median"][0] <= s_["med"] <= q["median"][1] and s_["p90"] <= q["p90_max"] and s_["min"] >= q["min"]
        rows.append([f"{s_['floor']} {s_['name']}", f"{s_['min']:.1f}", f"{s_['med']:.1f}", f"{s_['p90']:.1f}", "適合" if ok else "要調整"])
    yy = sh.table(12, 119, [38, 14, 16, 16, 20], rows, row_h=4.4, h=1.9)
    sh.text("目標: 中央値 −70〜−65・上位10% −62 以下・最小 −75 以上", (12, yy - 4), 1.8, "A-TEXT", paper=True)
    # (3) 上質
    sh.text("(3) 上質な室 12 室（−55dBm 以上の面積）", (130, 122), 2.4, "A-TEXT", paper=True)
    rows = [["室", "AP", "最小", "中央値", "−55 以上", "−60 以上"]]
    for s_ in (s for s in stats if s["cls"] == "premium"):
        r = next(r for r in h.rooms if r.floor == s_["floor"] and r.name == s_["name"])
        n = sum(a_["floor"] == s_["floor"] and r.rect[0] <= a_["xy"][0] <= r.rect[2] and r.rect[1] <= a_["xy"][1] <= r.rect[3] for a_ in aps)
        rows.append([f"{s_['floor']} {s_['name']}", f"{n}台", f"{s_['min']:.1f}", f"{s_['med']:.1f}", f"{s_['c55'] * 100:.0f}%", f"{s_['c60'] * 100:.0f}%"])
    sh.table(130, 119, [38, 10, 13, 13, 17, 17], rows, row_h=4.2, h=1.9)
    # (1) AP 表
    sh.text(f"(1) アクセスポイント {len(h.spec['wifi']['aps'])} 台（天井・FL+2,800）", (250, 271), 2.8, "A-TEXT", paper=True)
    rows = [["AP", "室・役割", "EIRP", "位置 x, y (mm)"]]
    for a_ in aps:
        rows.append([a_["id"] + (" ★" if a_.get("tune") else ""), a_["role"], f"{a_['eirp']}dBm", f"{a_['xy'][0]:,}, {a_['xy'][1]:,}"])
    yy = sh.table(250, 268, [18, 76, 14, 32], rows, row_h=3.9, h=1.7)
    side_panel(sh, 250, yy - 5, [("h", "計画の考え方"),
        ("t", f"機器: {w['standard']}。各 AP は PoE＋の有線（Cat6A）で 2F 機械室のラック MC-6 に集める（E-07）"),
        ("t", f"上質な室（居室 A〜E・主寝室・図書室・LDK・ジム・シアター）: 全面 −55dBm 以上（計算。家具・人体の損失を見込み実測の目標 −60 より 5dB 厳しい）。RC 壁 1 枚で 25dB 落ちるため室ごとに AP を置く。最小 {sm['premium_min']:.1f}dBm"),
        ("t", "水回り（浴室・トイレ 2・洗面・脱衣。v4.46: 2F のトイレは 1 か所、収納（北中央）は撤去）: 施主の決定で −67dBm 程度（中央値 −65〜−70）に抑える。AP も LAN 口も置かず、RC 壁・スラブ越しの漏れ電波を周りの AP の出力で合わせる。切るのではなく悪くする（最小 −75 以上）"),
        ("t", "注意: 水回りの値は簡易モデルの試算で、RC 壁の減衰の誤差（±5dB）で動く（RC 20dB なら中央値 −61〜−66、30dB なら −69〜−75）。竣工時に実測し、★の AP の出力を 1dB 刻みで調整する。位置で合わなければ予備の天井ボックス（1.5m 離れ）へ移す"),
        ("t", "携帯電話の電波は抑えない（施主の指示の対象外）。壁内の電波減衰材は携帯電話も遮り、非常ボタンのない水回りで通報手段を減らすため採らない。住人用 SSID は 5/6GHz のみ（2.4GHz を出すと水回りが −50 程度に戻る）"),
        ("t", "v4.44: 避難室（WIC）の撤去で 24 時間稼働の AP はなし。AP1-5・1-7・2-7・2-8 は水回りの調整用（出力 6〜16dBm）。竣工時に実測して出力を合わせる")], width=155)
    return sh


def control_sheet(h, number):
    """制御（bot 連携）・時刻で変わる照明・掃除ロボット。"""
    import services as SV
    sm = h.spec["smart"]
    sh = frame(h, number, "制御・照明・掃除ロボット計画", 1, label="—")
    sh.text("制御・照明・掃除ロボット計画 — スクリーン・照明・空調・ロボットを bot から操作できる共通の制御基盤", (12, 280), 3.6, "A-TEXT", paper=True)
    # (1) 構成図
    sh.text("(1) 制御の構成", (12, 271), 2.8, "A-TEXT", paper=True)
    boxes = [("bot（AI エージェント・スマホ）", 14, 252), ("ゲートウェイ（ローカル API・認証）", 14, 236),
             ("KNX（有線）", 14, 220), ("Matter（Thread/Wi-Fi）", 74, 220), ("ECHONET Lite（HEMS）", 134, 220)]
    for lab, x, y in boxes:
        sh.rect(*sh.P(x, y), *sh.P(x + (178 if lab.startswith(("bot", "ゲート")) else 56), y + 9), "A-VIS", lineweight=35)
        sh.text(lab, (x + 3, y + 3), 2.2, "A-TEXT", paper=True)
    for x in (42, 102, 162):
        sh.line(sh.P(x, 236), sh.P(x, 229), "A-VIS", lineweight=25)
    sh.line(sh.P(103, 252), sh.P(103, 245), "A-VIS", lineweight=25)
    devs = [(14, f"外付けスクリーン {len(h.blinds)}台", "照明（調光・調色）", "日射・風・雨センサー"),
            (74, "掃除ロボット 2台", "スマートロック（ジム）", ""), (134, "全館空調 2系統", "全熱交換・調湿", "太陽光・蓄電池（逆潮流なし）")]
    for x, *ds in devs:
        sh.line(sh.P(x + 28, 220), sh.P(x + 28, 214), "A-VIS", lineweight=25)
        yy = 210
        for d in ds:
            if d:
                sh.text("・" + d, (x + 2, yy), 2.0, "A-TEXT", paper=True)
                yy -= 4.5
    sh.text(f"優先順位: {sm['safety']}", (14, 192), 2.0, "A-LEGAL-TEXT", paper=True)
    rows = [["対象", "機器", "操作", "優先・安全"]] + [list(r) for r in SV.CONTROL]
    y = sh.table(12, 186, [22, 62, 52, 56], rows, row_h=5.2, h=1.65)
    # (2) 照明スケジュールのグラフ
    gx0, gy0, gw, gh = 222, 196, 170, 62
    sh.text("(2) 照明の時刻スケジュール（全室共通の初期値・室ごと/bot で変更可）", (gx0 - 10, 271), 2.8, "A-TEXT", paper=True)
    sh.rect(*sh.P(gx0, gy0), *sh.P(gx0 + gw, gy0 + gh), "G-TABLE")
    cur = SV.lighting_curve(h)
    for hr in range(0, 25, 3):
        x = gx0 + gw * hr / 24
        sh.line(sh.P(x, gy0), sh.P(x, gy0 + gh), "A-HIDDEN")
        sh.text(f"{hr}時", (x, gy0 - 4), 1.8, "A-TEXT", "MIDDLE_CENTER", paper=True)
    kmin, kmax = 2000, 5500
    ptsK = [sh.P(gx0 + gw * hr / 24, gy0 + gh * (k - kmin) / (kmax - kmin)) for hr, k, _ in cur]
    ptsB = [sh.P(gx0 + gw * hr / 24, gy0 + gh * b / 100) for hr, _, b in cur]
    sh.pline(ptsK, "A-FLOOD", lineweight=50)
    sh.pline(ptsB, "A-CUT", lineweight=50)
    for k in (2200, 3000, 4000, 5000):
        yk = gy0 + gh * (k - kmin) / (kmax - kmin)
        sh.text(f"{k}K", (gx0 - 2, yk), 1.7, "A-TEXT", "MIDDLE_RIGHT", paper=True)
    for b in (0, 50, 100):
        sh.text(f"{b}%", (gx0 + gw + 2, gy0 + gh * b / 100), 1.7, "A-TEXT", "MIDDLE_LEFT", paper=True)
    sh.text("── 色温度（左軸）", (gx0, gy0 - 10), 2.0, "A-FLOOD", paper=True)
    sh.text("── 明るさ（右軸）", (gx0 + 50, gy0 - 10), 2.0, "A-TEXT", paper=True)
    rows = [["時刻", "色温度", "明るさ", "ねらい"],
            ["0〜5時", "2200K", "10%", "夜間の移動は足元だけ（眠りを妨げない）"],
            ["6〜8時", "3000→5000K", "50→100%", "朝日に合わせて上げる（目覚め）"],
            ["8〜16時", "5000→4500K", "100%", "昼の活動・ジム"],
            ["18〜22時", "3000→2200K", "70→15%", "夕方から暖色・暗めへ（就寝前）"]]
    y2 = sh.table(212, gy0 - 14, [24, 30, 26, 100], rows, row_h=5.0, h=1.8)
    # (3) 掃除ロボット
    rp = SV.robot_plan(h)
    rows = [["階", "清掃範囲", "室数", "ドック"]] + [[f, f"{v['area']:.0f}m²", str(v["rooms"]), v["dock"]] for f, v in rp.items()]
    sh.text("(3) 掃除ロボット（床清掃はロボットが行う）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [14, 30, 16, 60], rows, row_h=5.0, h=1.9)
    side_panel(sh, 12, y - 5, [("t", r) for r in SV.ROBOT_RULES], width=190)
    side_panel(sh, 212, y2 - 6, [("h", "照明の仕様"),
        ("t", "主照明は天井直付けのライン LED（調光 1〜100%・調色 2200〜5000K、DALI-2 DT8、製品未確定）、埋込ダウンライトは弱い補助灯（最大250lm・2200〜3000K）、階段は踏面から300の足元灯（停電時点灯）。L・D・F の3チャネルを時刻で自動変化させ、室ごと・bot から変更できる（E-04〜E-06）"),
        ("t", "シアターは上映時に自動で消灯・足元灯のみ。ジムは運動時 5000K・100%"),
        ("h", "スクリーンの bot 制御"),
        ("t", f"全{len(h.blinds)}台を個別・グループ（方位・室）で操作でき、位置を bot に返す。日没後の自動降下で光漏れを防ぐ（虫を寄せない、E-03）"),
        ("t", "強風（10m/s 以上）・凍結時はセンサーで自動巻上げ、この間は bot の降下指令を受け付けない")], width=190)
    return sh


def insect_sheet(h, number):
    """外構の防虫計画（照明の色・向き・時間、たまり水、建物まわり）。"""
    import services as SV
    el = h.spec["exterior_lighting"]
    sh = frame(h, number, "外構照明・防虫計画図", 200)
    t = fit(h, sh, (110, 158))
    site_base(h, sh, t, contours=False)
    fence_draw(h, sh, t)
    house_outline(h, sh, t)
    ap = h.approach.intersection(h.fence_poly.buffer(-h.fence_t))
    for p in iter_polygons(ap):
        sh.pline(t.pts(p.exterior.coords), "A-PAVE", closed=True)
    cp = h.carport
    sh.rect(*t(cp[0], cp[1]), *t(cp[2], cp[3]), "A-HIDDEN")
    # 防草砂利帯（建物まわり 1.0m）
    o = h.outer_dims()
    from shapely.geometry import box as sbox
    band = sbox(o[0] - 1000, o[1] - 1000, o[2] + 1000, o[3] + 1000).difference(sbox(*o))
    sh.hatch_polys([Polygon(t.pts(p.exterior.coords), [t.pts(r.coords) for r in p.interiors]) for p in iter_polygons(band)],
                   pattern="DOTS", spacing=1.0, layer="A-PAVE")
    for name, (x, y) in h.ext_lights:
        c = t(x, y)
        sh.circle(c, 0.9 * sh.S, "A-FLOOD", lineweight=35)
        sh.line((c[0] - 0.9 * sh.S, c[1]), (c[0] + 0.9 * sh.S, c[1]), "A-FLOOD")
    sh.text(f"外構照明 {len(h.ext_lights)}台（{el['cct']}K・下向き・人感センサー）", t(1500, -13300), 1.6, "A-TEXT", "MIDDLE_LEFT")
    sh.text("隣地側（西・北・東）は照明を塀の内側・下向きに限る", t(h.W / 2, h.D + 2400), 1.6, "A-TEXT", "MIDDLE_CENTER")
    sh.text("建物まわり 防草砂利帯 幅1.0m", t(h.W / 2, o[3] + 2500), 1.5, "A-TEXT", "MIDDLE_CENTER")
    sh.north_arrow(sh.P(205, 60), 6, rot=h.facade_az)
    sh.view_title("外構照明・防虫計画図", "1:200", (18, 22))
    rows = [["項目", "虫を寄せない・発生させない工夫"]] + [list(r) for r in SV.INSECT]
    sh.text("防虫の工夫", (222, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(222, 268, [24, 160], rows, row_h=5.2, h=1.8)
    cnt = {}
    for n, _ in h.ext_lights:
        k = n.split("（")[0]
        cnt[k] = cnt.get(k, 0) + 1
    rows = [["器具", "台数", "仕様"]] + [[k, str(v), f"{el['cct']}K・全カットオフ・人感" + ""] for k, v in cnt.items()]
    sh.text("外構照明の器具", (222, y - 6), 2.8, "A-TEXT", paper=True)
    sh.table(222, y - 9, [60, 16, 108], rows, row_h=5.0, h=1.9)
    return sh


def gate_detail(h, number):
    """門まわり詳細図（v5.6）: 門の後退・人用／車用の門扉・ゴミ収集庫（塀の外）・インターホン・宅配ボックス・カメラ。"""
    ex = h.spec["exterior"]
    gb = ex["garbage_box"]
    sh = frame(h, number, "門まわり詳細図（ゴミ収集庫）", 100)
    view = sbox(-3000, -13500, 16800, -3000)
    t = T(sh, (-3000, -13500), (22, 100))
    for (a, b, k), c in zip(h.site_edges, h.edge_class):
        seg = LineString([a, b]).intersection(view)
        if not seg.is_empty:
            for g in getattr(seg, "geoms", [seg]):
                sh.pline(t.pts(g.coords), "A-SITE", lineweight=25)
    sh.text("門の辺（外側の条件は未設定）", t(7000, -13200), 2.4, "A-TEXT", "MIDDLE_CENTER")
    for geom in (h.dotcon.intersection(view), h.approach.intersection(h.fence_poly.buffer(-h.fence_t)).intersection(view)):
        for p_ in iter_polygons(geom):
            sh.pline(t.pts(p_.exterior.coords), "A-PAVE", closed=True)
    cp = h.carport
    sh.rect(*t(cp[0], cp[1]), *t(cp[2], cp[3]), "A-HIDDEN")
    for st in h.stalls:
        sh.rect(*t(st[0], st[1]), *t(st[2], st[3]), "A-VIS")
    sh.text("3台用ソーラーカーポート", t((cp[0] + cp[2]) / 2, cp[3] - 600), 2.2, "A-TEXT", "MIDDLE_CENTER")
    fence_draw(h, sh, t, clip=view)
    for name, a, b in h.gates[:2]:
        sh.text(f"{name} W{abs(b[0] - a[0]):,.0f}", t((a[0] + b[0]) / 2, a[1] + 700), 2.2, "A-TEXT", "MIDDLE_CENTER")
    x0, y0, x1, y1 = h.garbage_box
    sh.rect(*t(x0, y0), *t(x1, y1), "A-DOOR", lineweight=35)
    sh.line(t(x0, y0), t(x1, y1), "A-DOOR")
    sh.line(t(x0, y1), t(x1, y0), "A-DOOR")
    sh.text("ゴミ収集庫（塀の外・扉は南向き）", t((x0 + x1) / 2 + 1000, y0 - 600), 2.0, "A-TEXT", "MIDDLE_LEFT")
    db = h.delivery_box
    sh.rect(*t(db[0], db[1]), *t(db[2], db[3]), "A-DOOR", lineweight=35)
    sh.text("宅配ボックス（貫通型）", t((db[0] + db[2]) / 2, db[3] + 450), 1.6, "A-TEXT", "MIDDLE_CENTER")
    ic = h.spec["security"]["intercom_x"]
    sh.circle(t(ic, h.y_gate - 300), 0.6 * sh.S, "A-DOOR")
    sh.text("インターホン", t(ic, h.y_gate - 900), 1.5, "A-TEXT", "MIDDLE_CENTER")
    y_edge = [e for e, c in zip(h.site_edges, h.edge_class) if c == "門の辺"][0][0][1]
    vdim(sh, t, [y_edge, h.y_gate], 16000)
    sh.text(f"門の後退 {ex['gate_setback'] / 1000:.1f}m", t(16200, (y_edge + h.y_gate) / 2), 1.8, "A-TEXT", "MIDDLE_LEFT")
    hdim(sh, t, [x0, x1], y0 - 900)
    vdim(sh, t, [y0, y1, h.y_gate], x1 + 700)
    hdim(sh, t, [h.gates[1][1][0], h.gates[1][2][0], h.gates[0][1][0], h.gates[0][2][0]], h.y_gate + 1800)
    for cx, cy, lab in [(600, -10500, "CAM"), (14000, -10500, "CAM")]:
        sh.rect(*t(cx - 200, cy - 150), *t(cx + 200, cy + 150), "A-FLOOD")
        sh.text(lab, t(cx, cy + 500), 1.4, "A-FLOOD", "MIDDLE_CENTER")
    sh.view_title("門まわり平面詳細図", "1:100", (18, 22))
    vs = h.spec["vehicle_security"]
    notes = [("h", "計画の考え方（v5.6）"),
             ("t", f"門の線を門の辺から {ex['gate_setback'] / 1000:.1f}m 後退させ、門前にゴミ収集庫・量水器・最終桝を置く（収集は敷地の外から。門を開けない）"),
             ("t", f"ゴミ収集庫 W{gb['w']:,}×D{gb['d']:,}×H{gb['h']:,} を塀の外（門前）に置く。扉は南向き。目隠し壁・袖壁はいったん廃案"),
             ("t", f"人用門扉 W{ex['gate_person']:,}（電気錠）は西寄り（X{ex['gate_person_x'][0] / 1000:.1f}〜{ex['gate_person_x'][1] / 1000:.1f}m）。アプローチは西の帯を北へ上がり、玄関ポーチの階段へ"),
             ("t", f"車用門扉 W{ex['gate_vehicle']:,}（X{ex['gate_vehicle_x'][0] / 1000:.1f}〜{ex['gate_vehicle_x'][1] / 1000:.1f}m）で 3 台を直接出し入れ。門柱・巻取りボックスは門の線の内側"),
             ("t", "門の線の塀（H2,200・RC）に電気錠・インターホン・貫通型宅配ボックスを組み込む"),
             ("h", "車両盗難対策"),
             ("t", f"門: {vs['gate']}"),
             ("t", "電動昇降ボラードはいったん廃案（v5.6）。ほかの対策は下のとおり"),
             ("t", f"駐車: {vs['wheel_stop']}"),
             ("t", f"鍵: {vs['key_box']}（リレーアタック対策）"),
             ("t", f"監視: {vs['camera']}。{vs['sensor']}。勝手口は廃止し、出入口は門の 2 か所に限る")]
    side_panel(sh, 250, 270, notes, width=150)
    return sh


def _integrated_building(h, sh, t):
    """総合配置図の建物: 1階切断（壁・開口の線）＋屋根・庇の外形＋室名＋玄関▲。"""
    cut = h.fl["1F"] + 1100
    emit(sh, plan_projection(h, "1F"), t)
    for w in h.walls:                                # 外壁の開口だけを線で示す
        if w.cat == "insul":
            continue
        ext = (w.axis == "x" and (abs(w.c) < 400 or abs(w.c - h.D) < 400)) or (w.axis == "y" and (abs(w.c) < 400 or abs(w.c - h.W) < 400))
        for op in w.openings:
            if not ext or op.floor != "1F" or op.operation == "opening" or not (op.z0 < cut < op.z1):
                continue
            p0 = t(op.u0, w.c) if w.axis == "x" else t(w.c, op.u0)
            p1 = t(op.u1, w.c) if w.axis == "x" else t(w.c, op.u1)
            sh.line(p0, p1, "A-GLAZ" if op.kind == "window" else "A-DOOR", lineweight=35)
    ob1_draw(h, sh, t, note=False)                    # v5.4 屋外蓄電池 OB-1（旧 蓄電室の E-BATT 塗りに代わる）
    o = h.outer_dims()                               # 屋根（パラペット）外形
    sh.rect(*t(o[0], o[1]), *t(o[2], o[3]), "A-HIDDEN")
    for cn in h.canopies:                            # 連続庇
        sh.rect(*t(cn[0], cn[1]), *t(cn[2], cn[3]), "A-HIDDEN")
    for r in h.rooms:                                # 室名（面積なし・小室は省略）
        if r.floor != "1F" or "階段" in r.name:
            continue
        rw, rd = r.rect[2] - r.rect[0], r.rect[3] - r.rect[1]
        if min(rw, rd) < 1800 or _text_width(r.name, 2.0) * sh.S > rw - 300:
            continue
        sh.text(r.name, t(*r.label_at), 2.0, "A-ROOM", "MIDDLE_CENTER")
    ex = h.entrance                                  # 玄関 ▲
    cx = (ex.u0 + ex.u1) / 2
    r = 1.6 * sh.S
    c = t(cx, -900)
    sh.pline([(c[0] - r, c[1] - r), (c[0] + r, c[1] - r), (c[0], c[1] + r)], "A-SYMB", closed=True)
    sh.hatch_polys([Polygon([(c[0] - r, c[1] - r), (c[0] + r, c[1] - r), (c[0], c[1] + r)])], solid=True, color=7)


def _reserve_draw(h, sh, t, foundations=False):
    """将来ソーラー予約ゾーン RZ（v5.6 いったん廃案。空なら何も描かない）。"""
    if h.pv_reserve.is_empty:
        return
    polys = [Polygon(t.pts(p.exterior.coords)) for p in iter_polygons(h.pv_reserve)]
    sh.hatch_polys(polys, layer="A-PVRES", pattern="DOTS", spacing=3.0)
    for q in polys:
        sh.pline(list(q.exterior.coords), "A-PVRES", closed=True)


def _integrated_exterior(h, sh, t):
    """総合配置図の外構（v5.6・4 系統）: 土間・カーポート・アプローチ・ゴミ収集庫・宅配ボックス・外構照明。小物の位置は _integrated_items が返す。"""
    S = sh.S
    hatch = lambda polys: sh.hatch_polys(polys, pattern="NET", spacing=1.0, layer="A-PAVE")
    hatch([Polygon(t.pts(h.dotcon.exterior.coords))])
    sh.pline(t.pts(h.dotcon.exterior.coords), "A-PAVE", closed=True)
    ap = h.approach.intersection(h.fence_poly.buffer(-h.fence_t))
    for p in iter_polygons(ap):
        sh.pline(t.pts(p.exterior.coords), "A-PAVE", closed=True)
        sh.hatch_polys([Polygon(t.pts(p.exterior.coords))], pattern="ANSI37", spacing=2.5, layer="A-PAVE")
    cp = h.carport
    sh.rect(*t(cp[0], cp[1]), *t(cp[2], cp[3]), "A-VIS")
    for st in h.stalls:
        sh.rect(*t(st[0], st[1]), *t(st[2], st[3]), "A-VIS")
    for p in h.spec["exterior"]["canopy"]["downpipes"]:
        sh.circle(t(*p), 0.7 * S, "A-DRAIN")
    sh.text("ソーラーカーポート（3台）", t((cp[0] + cp[2]) / 2, cp[3] - 500), 1.8, "A-TEXT", "MIDDLE_CENTER")
    for r in (h.delivery_box, h.garbage_box):
        sh.rect(*t(r[0], r[1]), *t(r[2], r[3]), "A-VIS")
    _utilities_draw(h, sh, t)
    for _, p in h.ext_lights:                        # 外構照明 ● φ1.2mm
        sh.hatch_polys([Point(*t(*p)).buffer(0.6 * S)], solid=True, color=6, layer="E-EXLT")
        sh.circle(t(*p), 0.6 * S, "E-EXLT")


def _flow_arrows(sh, t, ln, layer, every=10000, size=650):
    """管に沿って every ごとに流れの向き（→）を描く（線の向き＝流れの向き）。"""
    d = every / 2
    while d < ln.length - 300:
        p, q = ln.interpolate(d), ln.interpolate(d + 50)
        ang = math.atan2(q.y - p.y, q.x - p.x)
        for s_ in (0.45, -0.45):
            sh.line(t(p.x + 150 * math.cos(ang), p.y + 150 * math.sin(ang)),
                    t(p.x + 150 * math.cos(ang) - size * math.cos(ang + s_), p.y + 150 * math.sin(ang) - size * math.sin(ang + s_)), layer)
        d += every


def _utilities_draw(h, sh, t, labels=False):
    """給排水（上水 E-WATER・汚水 E-SEWER・雨水 A-DRAIN）。管径は書かない（A-02 の右欄表）。記号: 量水器 □、汚水桝 ○に×、雨水桝 ○。"""
    S = sh.S
    for key, lay in (("water", "E-WATER"), ("sewer", "E-SEWER"), ("storm_w", "A-DRAIN"), ("storm_e", "A-DRAIN")):
        for ln in h.pipes[key]:
            sh.pline(t.pts(ln.coords), lay)
            _flow_arrows(sh, t, ln, lay)
    x, y = h.water_meter
    sh.rect(*t(x - 450, y - 450), *t(x + 450, y + 450), "E-WATER", lineweight=35)
    for g in (h.pipe_strip, h.pipe_strip_fc):                      # v4.40 管路帯（砂利・外せる舗装）の外形
        for p in iter_polygons(g):
            sh.pline(t.pts(p.exterior.coords), "E-STRIP", closed=True)
    sl = h.water_sleeve                                             # v4.40 さや管 VU75（アプローチの横断）: 二重線＋両端の点検桝
    for off in (120, -120):
        sh.pline(t.pts(sl.parallel_offset(off, "left" if off > 0 else "right").coords), "E-WATER", lineweight=25)
    for p in h.spec["utilities"]["water"]["sleeve"].get("pits", []):
        sh.rect(*t(p[0] - 300, p[1] - 300), *t(p[0] + 300, p[1] + 300), "E-WATER", lineweight=35)
    for i, p in enumerate(h.sewer_manholes, 1):
        r = 0.9 * S
        c = t(*p)
        sh.circle(c, r, "E-SEWER")
        sh.line((c[0] - r * 0.7, c[1] - r * 0.7), (c[0] + r * 0.7, c[1] + r * 0.7), "E-SEWER")
        sh.line((c[0] - r * 0.7, c[1] + r * 0.7), (c[0] + r * 0.7, c[1] - r * 0.7), "E-SEWER")
        if labels:
            sh.text(f"汚{i}", (c[0] + 1.3 * S, c[1] + 0.2 * S), 1.4, "A-TEXT", "MIDDLE_LEFT")
    for i, p in enumerate(h.storm_manholes, 1):
        sh.circle(t(*p), 0.9 * S, "A-DRAIN")
        if labels:
            c = t(*p)
            sh.text(f"雨{i}", (c[0] + 1.3 * S, c[1] + 0.2 * S), 1.4, "A-TEXT", "MIDDLE_LEFT")
    for p in h.storm_finals:                                        # 雨水最終桝（二重丸）
        sh.circle(t(*p), 0.9 * S, "A-DRAIN")
        sh.circle(t(*p), 0.45 * S, "A-DRAIN")


def _planting_draw(h, sh, t):
    """植栽は v5.6 でいったん廃案（h.plants は空）。"""
    return


def _integrated_items(h):
    """番号引出しの対象（名称・数量/寸法・詳細図・位置）。位置はモデル値から取る。"""
    ex = h.spec["exterior"]
    ctr = lambda r: [((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)]
    gb = h.garbage_box
    items = [
        ("宅配ボックス", f"W{h.delivery_box[2] - h.delivery_box[0]:,.0f}×D{h.delivery_box[3] - h.delivery_box[1]:,.0f}", "A-02D", ctr(h.delivery_box)),
        ("ゴミ収集庫（塀の外）", f"W{gb[2] - gb[0]:,.0f}×D{gb[3] - gb[1]:,.0f}×H{ex['garbage_box']['h']:,}", "A-02D", ctr(gb)),
        ("人用門扉", f"W{abs(h.gates[1][2][0] - h.gates[1][1][0]):,.0f}（後退{ex['gate_setback'] / 1000:.1f}m）", "A-02D", ctr(h.gates[1][1] + h.gates[1][2])),
        ("車用門扉", f"W{abs(h.gates[0][2][0] - h.gates[0][1][0]):,.0f} 電動シャッターゲート", "A-02D", ctr(h.gates[0][1] + h.gates[0][2])),
        ("量水器（上水）", "□ 門前の東（仮置き）", "—", [h.water_meter]),
        ("汚水最終桝", "○× 塩ビφ150 → 公共下水（仮置き）", "—", [h.sewer_final]),
        ("雨水最終桝 ×2", "○ φ150 → 公共雨水（仮置き）", "—", [h.storm_finals[0]]),
        (f"縦樋 ×{len(ex['canopy']['downpipes'])}", "西系統・東系統 → 雨水最終桝", "A-02", [tuple(p) for p in ex["canopy"]["downpipes"]]),
        ("防犯カメラ ×2（門）", "赤外線 940nm", "A-02D", [(600, -10500), (14000, -10500)]),
        ("屋外蓄電池 OB-1", f"{h.spec['battery']['nominal_kwh']}kWh 級・LFP・施錠キャビネット {len(h.spec['battery']['units'])} 台（門の帯の西・架台 FGL+{h.spec['battery']['base_z']:,}）", "A-02X", ctr(tuple(h.spec['battery']['rect']))),
    ]
    kinds = {}
    for name, p in h.ext_lights:
        k = "門灯" if name.startswith("門灯") else name.split("（")[0]
        kinds.setdefault(k, []).append(p)
    for k, pts in kinds.items():
        items.append((f"外構照明 {k} ×{len(pts)}", "● 低色温度・下向き・人感", "E-03", pts))
    return items


def _dim_line(sh, p0, p1, label, h=1.8):
    """寸法線（用紙上 p0→p1 はモデル座標）。端部に斜線、中央に寸法値。"""
    sh.line(p0, p1, "A-DIMS")
    ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
    k = 1.0 * sh.S
    for q in (p0, p1):
        sh.line((q[0] - k * math.cos(ang + 0.785), q[1] - k * math.sin(ang + 0.785)),
                (q[0] + k * math.cos(ang + 0.785), q[1] + k * math.sin(ang + 0.785)), "A-DIMS")
    m = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    vert = abs(math.sin(ang)) > 0.7
    off = 1.4 * sh.S
    sh.text(label, (m[0] - off, m[1]) if vert else (m[0], m[1] + off), h, "A-DIMS", "MIDDLE_CENTER", rot=90 if vert else 0)


def _integrated_dims(h, sh, t):
    """建物外形〜敷地境界の離れ（S・E・N・W の4本）。"""
    o = h.outer_dims()
    my, mx = (o[1] + o[3]) / 2, (o[0] + o[2]) / 2
    edge = h.site.exterior
    for name, a, b in (("S", (11500, o[1]), (11500, -1e6)), ("N", (mx, o[3]), (mx, 1e6)),
                       ("E", (o[2], my), (1e6, my)), ("W", (o[0], my), (-1e6, my))):
        pt = LineString([a, b]).intersection(edge)
        hits = [g for g in getattr(pt, "geoms", [pt]) if not g.is_empty]
        if not hits:
            continue
        q = min(hits, key=lambda g: Point(a).distance(g))
        d = Point(a).distance(q) / 1000.0
        _dim_line(sh, t(*a), t(q.x, q.y), f"{d:.2f}m")


def _integrated_cliff(h, sh, t):
    """がけ条例の2H範囲線（v5.6 標準仮定敷地 S0 は平坦・がけなしのため何も描かない）。"""
    return


def _integrated_levels(h, sh, t):
    """道路・水路の TP 点（4点）と、建物まわりのレベル注記。"""
    c = h.site.centroid
    for i in range(len(h.site_pts)):
        x, y = h.site_pts[i]
        dx, dy = c.x - x, c.y - y
        n = math.hypot(dx, dy) or 1
        x2, y2 = x + dx / n * 2200, y + dy / n * 2200
        sh.line(t(x2 - 400, y2), t(x2 + 400, y2), "A-SYMB")
        sh.line(t(x2, y2 - 400), t(x2, y2 + 400), "A-SYMB")
        sh.text(f"TP+{tp(h, h.ground(x, y)):.1f}", t(x2, y2 - 1500), 1.5, "A-SYMB", "MIDDLE_CENTER")
    sh.text(f"1FL=GL+{h.fl['1F']:,}／FGL=GL+{h.fgl}", t(h.W + 1800, h.D / 2 + 3200), 1.5, "A-SYMB", "MIDDLE_LEFT")
    sh.text("設計GL±0（TP+%.1f・仮定。平坦）" % h.gl_tp, t(h.W + 1800, h.D / 2 + 2300), 1.5, "A-SYMB", "MIDDLE_LEFT")


def _integrated_callouts(h, sh, t, items):
    """番号丸 φ3mm を引出し先の近くへ自動配置（建物中心から離れる向き、丸どうしは離す）。戻り値: 描いた番号丸の数。"""
    S = sh.S
    inv = lambda p: ((p[0] - sh.ox) / S, (p[1] - sh.oy) / S)
    bc = inv(t(h.W / 2, h.D / 2))
    anchors, bub = [], []
    for it in items:
        a = inv(t(*it[3][0]))
        dx, dy = a[0] - bc[0], a[1] - bc[1]
        n = math.hypot(dx, dy) or 1
        anchors.append(a)
        bub.append([a[0] + dx / n * 6.0, a[1] + dy / n * 6.0])
    obst = []                                        # すでに描いた文字の外形（用紙mm）。丸はこれを避ける
    for e in sh.msp:
        if e.dxftype() == "TEXT" and e.dxf.layer not in ("G-FRAME", "G-TITLE"):
            hp = e.dxf.height / S
            w = _text_width(e.dxf.text, hp)
            al, p1, _ = e.get_placement()
            x0 = (p1[0] - sh.ox) / S
            y0 = (p1[1] - sh.oy) / S
            x0 -= w / 2 if "CENTER" in al.name else (w if "RIGHT" in al.name else 0)
            y0 -= hp / 2 if al.name.startswith("MIDDLE") else (hp if al.name.startswith("TOP") else 0)
            if e.dxf.get("rotation", 0) % 180 == 90:
                x0, w, hp = x0 + w / 2 - hp / 2, hp, w
                y0 -= hp / 2 - w * 0
            obst.append((x0, y0, x0 + w, y0 + hp))
    lo, hi = (16.0, 54.0), (248.0, 282.0)
    clamp = lambda b: [min(max(b[0], lo[0]), hi[0]), min(max(b[1], lo[1]), hi[1])]
    for _ in range(80):
        moved = False
        for i in range(len(bub)):
            for j in range(i + 1, len(bub)):
                dx, dy = bub[j][0] - bub[i][0], bub[j][1] - bub[i][1]
                d = math.hypot(dx, dy)
                if d < 4.6:
                    ux, uy = (dx / d, dy / d) if d > 1e-6 else (1.0, 0.0)
                    k = (4.6 - d) / 2 + 0.05
                    bub[i][0] -= ux * k; bub[i][1] -= uy * k
                    bub[j][0] += ux * k; bub[j][1] += uy * k
                    moved = True
        for b in bub:
            for (x0, y0, x1, y1) in obst:
                nx, ny = min(max(b[0], x0), x1), min(max(b[1], y0), y1)
                dx, dy = b[0] - nx, b[1] - ny
                d = math.hypot(dx, dy)
                if d < 2.0:                              # 丸の半径1.5＋余白
                    if d < 1e-6:                         # 文字の内側: 最寄りの辺へ出す
                        dx, dy = 0.0, (1.0 if b[1] >= (y0 + y1) / 2 else -1.0)
                        d, nx, ny = 1.0, b[0], (y1 if dy > 0 else y0)
                        dx, dy = 0.0, dy * 1.0
                    k = (2.0 - d) / d if d > 0 else 1.0
                    b[0] += dx * k
                    b[1] += dy * k
                    moved = True
        bub = [clamp(b) for b in bub]
        if not moved:
            break
    for i, (a, b) in enumerate(zip(anchors, bub), 1):
        P = sh.P
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        sh.line(P(*a), P(b[0] - 1.5 * math.cos(ang), b[1] - 1.5 * math.sin(ang)), "A-SYMB")
        sh.circle(P(*b), 1.5 * S, "A-SYMB")
        sh.text(str(i), P(*b), 1.8, "A-SYMB", "MIDDLE_CENTER")
    return len(items)


def site_integrated(h, number, legal_summary):
    """総合配置・外構統合図（A3 横1枚・S=1:300）: 建物1階切断と外構要素を1枚に統合する。
    用紙・縮尺: 標準仮定敷地 S0（18.59×28.14m）に合わせ 1:200（v5.6）。"""
    sm = legal_summary
    sh = frame(h, number, "総合配置・外構統合図", 200)
    t = fit(h, sh, (131, 165))
    site_base(h, sh, t, contours=False, margin=3000, roads=False, margin_top=4500, road_avoid=(14, 266, 112, 288), donation=False)
    _integrated_exterior(h, sh, t)
    fence_draw(h, sh, t)
    _integrated_building(h, sh, t)
    _integrated_cliff(h, sh, t)
    _integrated_levels(h, sh, t)
    _integrated_dims(h, sh, t)
    for i, p in enumerate(h.site_pts):                # 頂点番号
        sh.circle(t(*p), 0.7 * sh.S, "A-SYMB")
        c = h.site.centroid
        dx, dy = p[0] - c.x, p[1] - c.y
        n = math.hypot(dx, dy) or 1
        sh.text(str(i + 1), t(p[0] + dx / n * 1800, p[1] + dy / n * 1800), 1.5, "A-SYMB", "MIDDLE_CENTER")
    for cls, txt in (("門の辺", "門の辺（南・外側の条件は未設定）"),):
        es = [(LineString([a, b]), a, b) for (a, b, _), c in zip(h.site_edges, h.edge_class) if c == cls]
        ln, a, b = max(es, key=lambda e: e[0].length)
        m = ln.interpolate(0.5, normalized=True)
        sh.text(txt, t(m.x, m.y - 1500), 2.0, "A-TEXT", "MIDDLE_CENTER")
    items = _integrated_items(h)
    nb = _integrated_callouts(h, sh, t, items)
    sh.north_arrow(sh.P(364, 268), 6, rot=h.facade_az)
    sh.view_title("総合配置・外構統合図", "1:200", (18, 280))
    # ---- 右欄: 凡例・番号表・注記
    X = 262
    sh.text("凡例", (X, 280), 3.0, "A-TEXT", paper=True)
    rows = [("A-FENCE", "RC塀 t=150（H2,200）", "fence"), ("A-PAVE", "土間コンクリート（駐車場）", "pave"),
            ("A-PAVE", "アプローチ（ANSI37・外せるインターロッキング）", "ins"), ("A-DRAIN", "雨水管・最終桝", "line"),
            ("A-SITE", "敷地境界（塀の外面）", "line"),
            ("E-EXLT", "外構照明（●）", "line"), ("A-SYMB", "番号丸（下表）", "line"),
            ("E-BATT", "屋外蓄電池 OB-1（塗り）", "line"),
            ("E-WATER", "上水（給水管・量水器 □）", "line"), ("E-SEWER", "汚水（○×は汚水桝）", "line")]
    cy = legend(sh, X, 276, rows)
    ly = 276 - 4.6 * 6
    sh.hatch_polys([Point(*sh.P(X + 6, ly)).buffer(0.6 * sh.S)], solid=True, color=6, layer="E-EXLT")
    sh.circle(sh.P(X + 6, ly - 4.6), 1.5 * sh.S, "A-SYMB")
    tab = [["番号", "名称", "寸法・数量", "詳細図"]] + [[str(i), it[0], it[1], it[2]] for i, it in enumerate(items, 1)]
    sh.text("番号表", (X, cy - 2), 3.0, "A-TEXT", paper=True)
    cy = sh.table(X, cy - 4, [9, 56, 48, 14], tab, row_h=4.4, h=1.8)
    notes = [("t", f"敷地面積 {sm['site_area']:,.2f}m²（標準仮定敷地 S0）／建築面積 {sm['building_area']:.2f}m²／建ぺい率 {sm['coverage'] * 100:.2f}%（求積は A-01）"),
             ("t", "給排水の位置は仮置き（要確認）。引込位置・口径・公共管の深さは上下水道局との協議後に確定"),
             ("t", "門まわりの詳細は A-02D。雨水・止水は A-02、外構照明は E-03"),
             ("t", "建物は1階切断（FL+1,100）。破線は屋根（パラペット）・連続庇の外形"),
             ("t", "敷地は仮定（S0・平坦・所在不定）。隣地建物は外装面から 2.0m・高さ 6.5m の仮想（影の検討用）")]
    side_panel(sh, X, cy - 4, notes, width=132)
    return sh


def security_sheet(h, number):
    """強盗（闇バイト型）対策: 手口ごとの評価と、敷地〜避難室までの防御の層。"""
    import security as SC
    sec = h.spec["security"]
    sh = frame(h, number, "防犯計画（強盗対策）", 500)
    t = fit(h, sh, (95, 150))
    site_base(h, sh, t, contours=False)
    fence_draw(h, sh, t)
    house_outline(h, sh, t)
    # 塀の内側のビームセンサー（塀から 0.6m 内側の破線）
    inner = h.fence_poly.buffer(-h.fence_t - 600, join_style=2)
    for p in iter_polygons(inner):
        sh.pline(t.pts(p.exterior.coords), "A-DRAIN")
    for x, y in sec["cameras"]:
        c = t(x, y)
        sh.rect(c[0] - 0.8 * sh.S, c[1] - 0.6 * sh.S, c[0] + 0.8 * sh.S, c[1] + 0.6 * sh.S, "A-FLOOD", lineweight=35)
    db = h.delivery_box
    sh.rect(*t(db[0], db[1]), *t(db[2], db[3]), "A-DOOR", lineweight=35)
    ic = t(sec["intercom_x"], h.y_gate - 300)
    sh.circle(ic, 0.6 * sh.S, "A-DOOR")
    sh.text("インターホン・宅配ボックス", t(sec["intercom_x"] + 3000, h.y_gate - 2600), 1.5, "A-TEXT", "MIDDLE_LEFT")
    for bx, by in h.bollards:
        sh.circle(t(bx, by), 0.4 * sh.S, "A-CUT")
    # 避難室
    rs = [r_ for r_ in h.rooms if r_.name == sec["safe_room"]]        # v4.44: WIC（避難室）は撤去。代替は要確認 Q6
    if rs:
        r = rs[0]
        sh.hatch_polys([sbox(*t(r.rect[0], r.rect[1]), *t(r.rect[2], r.rect[3]))], solid=True, color=1)
        sh.text("2階 避難室（WIC）", t(r.rect[2] + 1500, (r.rect[1] + r.rect[3]) / 2), 1.6, "A-LEGAL-TEXT", "MIDDLE_LEFT")
    else:
        sh.text("避難室なし（v4.44 WIC 撤去・代替は要確認 Q6）", t(h.W + 1500, h.D / 2), 1.6, "A-LEGAL-TEXT", "MIDDLE_LEFT")
    sh.text("玄関（唯一の出入口・CP 防犯扉）", t(h.entrance.u1 + 4500, -1500), 1.5, "A-TEXT", "MIDDLE_LEFT")
    sh.north_arrow(sh.P(185, 60), 6, rot=h.facade_az)
    sh.view_title("防犯計画図", "1:500", (18, 22))
    legend(sh, 18, 46, [("A-FLOOD", "赤外線カメラ", "line"), ("A-DRAIN", "赤外線ビームセンサー（塀の内側）", "line"),
                        ("A-LEGAL-TEXT", "避難室", "line")])
    rows = [["層", "対策"]] + [list(r_) for r_ in SC.LAYERS]
    sh.text("(1) 防御の層 — 見せて諦めさせる → 入らせない → 時間をかけさせる → 知らせる → 逃げ込む", (200, 271), 2.6, "A-TEXT", paper=True)
    y = sh.table(200, 268, [22, 186], rows, row_h=5.0, h=1.8)
    rows = [["手口", "これまでの構成", "追加する対策", "判定"]] + [list(r_) for r_ in SC.THREATS]
    sh.text("(2) 手口ごとの評価（これまでの構成で十分か）", (200, y - 5), 2.6, "A-TEXT", paper=True)
    y = sh.table(200, y - 8, [38, 40, 112, 18], rows, row_h=5.0, h=1.55, pad=6.0)
    side_panel(sh, 200, y - 5, [("h", "住まい方（設備だけでは防げない部分）")] + [("t", o) for o in SC.OPERATION], width=208)
    return sh


def lifestyle_sheet(h, number):
    """Blueprint 型の暮らしへの対応: 寝室の換気（1部屋1人）、睡眠、水、日なたのプランター菜園。"""
    import lifestyle as LS
    ls = h.spec["lifestyle"]
    sh = frame(h, number, "暮らし方への対応（睡眠・空気・水・菜園）", 1, label="—")
    sh.text("暮らし方への対応 — 睡眠・空気・水・食（菜園）・運動・測定（寝室は1部屋に1人）", (12, 280), 3.6, "A-TEXT", paper=True)
    bv = LS.bedroom_ventilation(h)
    rows = [["寝室", "階", "容積", "基本換気 0.5回/h", "就寝中 CO2", "計画換気", "就寝中 CO2"]]
    for r in bv["rows"]:
        rows.append([r["name"], r["floor"], f"{r['V']:.0f}m³", f"{r['q0']:.0f}m³/h", f"{r['c_base']:,.0f}ppm",
                     f"{r['q']:.0f}m³/h（{r['ach']:.2f}回/h）", f"{r['c_plan']:,.0f}ppm"])
    sh.text(f"(1) 寝室の空気 — 就寝中の CO2 を {ls['co2_target']}ppm 以下に（1人 {ls['co2_sleep_m3h'] * 1000:.0f}L/h、外気 {ls['co2_outdoor']}ppm）", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [22, 10, 18, 30, 24, 42, 24], rows, row_h=5.0, h=1.9)
    side_panel(sh, 12, y - 4, [
        ("t", f"寝室ごとに CO2 センサーで換気量を自動で増やす（需要制御）。必要量は1人 約{bv['need']:.0f}m³/h。増える換気は合計 約{bv['dq']:.0f}m³/h で、"
              f"全熱交換で回収するため冷暖房の増加は年 約{bv['extra_kwh']:,.0f}kWh"),
        ("t", ls["filter"])], width=180)
    sp = [("睡眠", f"{ls['blackout']}。{ls['bedroom_setpoint']}。夜（{ls['night'][0]}〜{ls['night'][1]}時）は照明 2200K・10% 以下、寝室の Wi-Fi AP は表示灯を消し電波を止める"),
          ("水", ls["water"]),
          ("運動・測定", ls["measure"]),
          ("温冷浴", "サウナは設けない（施主判断）")]
    sh.text("(2) 睡眠・水・測定", (12, y - 26), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 29, [24, 158], [["項目", "計画"]] + [list(r) for r in sp], row_h=5.0, h=1.9, pad=6.0)
    sh.text("(3) 菜園・プランター・ソーラーパーゴラは v5.6 でいったん廃案（旧定義は docs/history/site_v55.json）", (200, 271), 2.8, "A-TEXT", paper=True)
    side_panel(sh, 200, 264, [("t", "屋外の植栽・菜園は計画しない（外構は 2.2m の RC 塀・3 台用ソーラーカーポート・門・塀の外のゴミ収集庫の 4 系統のみ）"),
        ("t", "将来、室内・テラスでプランターを置く場合は、土・肥料・水を床に直接触れさせない（脚で浮かせ、受け皿は置かない）。コンクリートを傷めるのは、長く湿った状態と肥料の酸・塩分、根の侵入"),
        ("t", "受け皿・水たまりをつくらない（蚊の発生を防ぐ、E-03）")], width=205)
    return sh


def seismic_sheet(h, number):
    import performance as PF
    se = PF.seismic(h)
    sh = frame(h, number, "耐震検討（壁式RC・概算）", 1, label="—")
    sh.text("耐震検討（壁式鉄筋コンクリート造・概算）— B案 構造グリッド 6.125 / 6.0 / 6.125", (12, 280), 3.6, "A-TEXT", paper=True)
    rows = [["項目", "値"],
            ["R階 重量 W2", f"{se['W2']:,.0f} kN"], ["2階 重量 W1", f"{se['W1']:,.0f} kN"],
            ["建物重量 ΣW", f"{se['Wt']:,.0f} kN（単位床面積あたり {se['w_unit']:.1f} kN/m²）"],
            ["固有周期 T", f"{se['T']:.3f} s（Rt=1.0、Z=1.0）"],
            ["2階の Ai", f"{se['A2']:.3f}（α={se['alpha2']:.3f}）"],
            ["短期許容せん断応力度 fs", f"{se['fs']:.2f} N/mm²（Fc24）"],
            ["接地圧（長期）", f"{se['bearing']:.1f} kN/m²（基礎面積 {se['base_area']:.0f}m²、許容150）"]]
    sh.text("(1) 地震力の算定", (12, 271), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, 268, [60, 110], rows, row_h=5.0, h=2.0)
    rows = [["階・方向", "壁長 m", "壁量 cm/m²", "Q (Co0.2) kN", "τ N/mm²", "余裕", "Q (等級3) kN", "τ", "余裕", "Qu/Qun", "偏心率"]]
    for (f, d), v in sorted(se["stories"].items()):
        a = v["建築基準法（Co=0.2）"]
        b = v["耐震等級3（Co=0.3）"]
        rows.append([f"{f} {d}", f"{v['Lw']:.1f}", f"{v['wall_rate']:.1f}", f"{a['Q']:,.0f}", f"{a['tau']:.3f}", f"{a['ratio']:.1f}",
                     f"{b['Q']:,.0f}", f"{b['tau']:.3f}", f"{b['ratio']:.1f}", f"{v['qu_ratio']:.1f}", f"{v['ecc']:.3f}"])
    sh.text("(2) 層せん断力と壁のせん断応力度", (12, y - 6), 2.8, "A-TEXT", paper=True)
    y = sh.table(12, y - 9, [22, 15, 19, 23, 17, 13, 23, 15, 13, 17, 17], rows, row_h=5.0, h=1.9)
    rows = [["区画（壁芯 m）", "短辺内法", "積載＋仕上", "必要厚", "計画"]]
    for x in se["slabs"]:
        rows.append([x["cell"] + ("（ジム）" if x["gym"] else "（書庫）" if x.get("archive") else ""), f"{x['lx'] / 1000:.2f}m", f"{x['wp']:.1f}kN/m²", f"{x['t_req']:.0f}mm", f"{h.slab_t}mm"])
    sh.text("(3) 床スラブ（日本建築学会 RC規準の床厚算定式）", (12, y - 6), 2.8, "A-TEXT", paper=True)
    sh.table(12, y - 9, [62, 20, 24, 20, 18], rows, row_h=4.8, h=1.9)
    notes = [("h", "評価"),
             ("t", "B案で中央スパンを5.0→6.0mにしても、耐力壁で囲まれた面積は最大37.5m²（告示上限60m²）、壁量は15.8〜19.1cm/m²（基準12）で、壁式構造の規定を満たす"),
             ("t", "地震力に対する壁のせん断応力度は、耐震等級3相当（Co=0.3）でも短期許容値の5倍以上の余裕がある。壁式RCは壁量が多く、地震に対して非常に強い構造である"),
             ("t", f"偏心率が最も大きいのは1階X方向（{PF.seismic(h)['stories'][('1F', 'X方向')]['ecc']:.3f}。Y方向{PF.seismic(h)['stories'][('1F', 'Y方向')]['ecc']:.3f}）。Y2通りのジムの開口（幅5.2m）で北側に剛性が偏るためで、0.15以下に収まる。開口上部の2階の壁は壁梁として設計する"),
             ("t", "床スラブ t=220 は全区画で必要厚を満たす。ジム床（積載5kN/m²）の必要厚は約193mm。v4.44: 書庫は撤去（ジム以外は積載 1.8kN/m² の区画）"),
             ("t", "接地圧は約42kN/m²で小さいが、河川近接のため地盤調査（液状化・地下水位）で基礎形式を確定する"),
             ("h", "前提・注意"),
             ("t", "地盤種別は第2種（Rt=1.0）を仮定。重量はモデルの躯体体積×24kN/m³＋仕上・積載。壁の終局せん断強度は2.0N/mm²、Ds=0.55 の目安で、構造計算（許容応力度計算ルート1）で確定する"),
             ("t", "耐震等級3を取得する場合は、品確法の評価（壁量・偏心・床倍率に相当する検討）を別途行う")]
    side_panel(sh, 205, 182, notes, width=195)
    return sh


# ================================================================ v4.23 ライフライン別紙（A-02Z・A-02Z2）
def _leader(sh, t, target, pos, text, layer="A-TEXT", h_=1.6, align="MIDDLE_LEFT"):
    """引出し線＋文字。target・pos はモデル座標 mm。"""
    sh.line(t(*target), t(*pos), "A-SYMB", lineweight=9)
    sh.text(text, t(*pos), h_, layer, align)


def _section_box(sh, x, y, w, hh, title, items, notes):
    """管路断面の模式図（縮尺なし）。用紙 mm の左上 (x, y)。items: (名称, 地表からの深さ m, 左端からの位置 0〜1, 径 mm, layer)。"""
    sh.text(title, (x, y), 2.0, "A-TEXT", paper=True)
    top = y - 4
    sh.rect(*sh.P(x, top - hh), *sh.P(x + w, top), "G-TABLE")
    gl = top - 6
    sh.line(sh.P(x, gl), sh.P(x + w, gl), "A-GROUND")
    sh.text("GL±0", (x + 1, gl + 1.2), 1.3, "A-TEXT", paper=True)
    k = 20.0                                           # 1m あたり用紙 mm（模式）
    for name, d, fx, dia, lay in items:
        cx, cy = x + fx * w, gl - d * k
        sh.circle(sh.P(cx, cy), max(dia, 50) / 1000 * k / 2 * sh.S * 1.0 + 0.6 * sh.S, lay)
        sh.text(name, (cx, cy - 3.2), 1.3, "A-TEXT", "MIDDLE_CENTER", paper=True)
        sh.text(f"-{d:.2f}", (cx, cy + 2.4), 1.2, "A-TEXT", "MIDDLE_CENTER", paper=True)
    cy = top - hh - 3
    for n in notes:
        sh.text(n, (x, cy), 1.4, "A-TEXT", paper=True)
        cy -= 2.8
    return cy


def lifeline_sheet(h, number):
    """A-02Z ライフライン配置・経路図（A3 横・1:300）。引込点・経路・HH・盤・PCS・上下水・雨水・予約ゾーン・屋外蓄電池 OB-1・寄付地。
    すべて新しい境界の内側に置き、東・北の寄付地には何も入れない。位置・深さはすべて仮置き（要確認）。"""
    ll = h.spec["lifeline"]
    pw = ll["power"]
    sh = frame(h, number, "ライフライン配置・経路図", 200)
    t = fit(h, sh, (131, 165))
    site_base(h, sh, t, contours=False, margin=3000, roads=False, margin_top=4500, road_avoid=(14, 266, 112, 288), donation=False)
    fence_draw(h, sh, t)
    house_outline(h, sh, t)
    cp = h.carport
    sh.rect(*t(cp[0], cp[1]), *t(cp[2], cp[3]), "A-VIS")
    sh.text("ソーラーカーポート 10.2kWp", t((cp[0] + cp[2]) / 2, cp[3] - 700), 1.6, "A-TEXT", "MIDDLE_CENTER")
    _utilities_draw(h, sh, t)
    # ---- 電力・通信・PV
    sh.pline(t.pts(pw["trunk"]), "E-POWER", lineweight=35)
    sh.pline(t.pts(ll["comm"]["line"]), "E-COMM", lineweight=25)
    sh.line(t(*pw["entry"]), t(pw["trunk"][0][0], pw["trunk"][0][1]), "E-POWER", lineweight=35)
    for p in pw["hh"]:
        sh.rect(*t(p[0] - 450, p[1] - 450), *t(p[0] + 450, p[1] + 450), "E-POWER", lineweight=35)
    sw = pw["switchboard"]
    sh.rect(*t(sw[0], sw[1] - 250), *t(sw[2], sw[1] + 250), "E-POWER", lineweight=50)
    for nm in ("carport",):
        x, y = pw["pcs"][nm]
        sh.rect(*t(x - 400, y - 400), *t(x + 400, y + 400), "E-PV", lineweight=35)
    for key in ("main", "essential"):
        x, y = pw["panels"][key]
        sh.rect(*t(x - 350, y - 125), *t(x + 350, y + 125), "E-POWER", lineweight=35)
    ob1_draw(h, sh, t)                                                       # v5.4 OB-1（蓄電 PCS 一体）と給電線 battery_feed
    # ---- 番号引出し（番号表は右欄）
    S = sh.S
    call = [("電力・通信 地中引込点（門の辺の外の電柱から。電柱位置は要確認）", (2500, -12245), (3600, -13400)),
            ("引込開閉器盤＋電力量計（門の線の塀に組込む・下端 FGL+1,200 以上・外面を門前へ）", (2500, -10745), (1400, -12300)),
            ("幹線 PE φ65×2（1本予備）＋通信 別管 φ50×2。西の帯を北へ、建物南の砂利帯を東へ", (2500, -6500), (1000, -6500)),
            ("HH ハンドホール（曲がり・約30m ごと）", (2500, -7945), (1000, -8900)),
            ("建物南面で基礎スリーブ（止水）→ 床下ピット → PS・DS → 2F 機械室", (7600, -245), (10200, -1800)),
            ("PCS（カーポートの柱）", (5545, -10445), (5545, -12000)),
            ("主分電盤・特定負荷分電盤（2F 機械室）", (4575, 5750), (-1500, 7500)),
            ("屋外蓄電池 OB-1（42kWh 級・LFP・2 台）・ハイブリッド PCS 9.9kW 内蔵。下端 FGL+1,200。給電 PE φ50 → 幹線 HH（通信管と交差 上下 0.3m）", (3970, -7945), (6900, -6000)),
            ("量水器（上水 φ25・門の線の塀の外面）", (15600, -11900), (15600, -13300)),
            ("汚水最終桝 汚6（管底 約GL−320・1.5/100 で GL−430）", (5100, -11900), (5100, -13300)),
            ("さや管 VU75（門の線の塀の貫通）・点検桝 W-1・W-2", (15600, -10900), (17300, -10900)),
            ("雨水最終桝 ×2（汚水と別桝・分流式と仮定）", (15300, -11900), (17300, -12500))]
    for i, (txt, tg, bp) in enumerate(call, 1):
        sh.line(t(*tg), t(*bp), "A-SYMB", lineweight=9)
        sh.circle(t(*bp), 1.5 * S, "A-SYMB")
        sh.text(str(i), t(*bp), 1.5, "A-SYMB", "MIDDLE_CENTER")
    sh.text("ガス引込なし（オール電化）", t(9000, -13300), 1.6, "A-TEXT", "MIDDLE_CENTER")
    sh.north_arrow(sh.P(370, 120), 6, rot=h.facade_az)
    sh.view_title("ライフライン配置・経路図", "1:200", (18, 280))
    # ---- 右欄: 凡例・管路断面・注記
    X = 262
    sh.text("凡例", (X, 280), 3.0, "A-TEXT", paper=True)
    rows = [("E-POWER", "電力 引込・幹線（地中管路）", "line"), ("E-COMM", "通信 引込（光・別管）", "line"),
            ("E-PV", "太陽光 AC 配線・PCS", "line"),
            ("E-WATER", "上水", "line"), ("E-SEWER", "汚水", "line"), ("A-DRAIN", "雨水（最終桝 2 か所）", "line"),
            ("E-BATT", "屋外蓄電池 OB-1", "line"),
            ("A-SITE", "敷地境界（塀の外面）", "line")]
    cy = legend(sh, X, 276, rows)
    sh.text("管路断面（模式・縮尺なし）", (X, cy - 1), 2.2, "A-TEXT", paper=True)
    cy -= 6
    cy = _section_box(sh, X, cy, 64, 30, "① 門前（x=2,500）",
                      [("電力φ65×2", 0.6, 0.30, 65, "E-POWER"), ("通信φ50×2", 0.6, 0.65, 50, "E-COMM")],
                      ["電力と通信 水平 0.3m（同溝・別管）", "上水は門前の東 x15,600 から東の帯へ（④）"])
    cy -= 2
    cy = _section_box(sh, X, cy, 64, 30, "② 駐車場下（土間コンクリートの下）",
                      [("電力φ65×2", 0.6, 0.35, 65, "E-POWER"), ("通信φ50×2", 0.6, 0.65, 50, "E-COMM")],
                      ["重量物の圧力を受ける場所は 0.6m 以上（管路式・要確認）"])
    cy -= 2
    cy = _section_box(sh, X, cy, 64, 30, "③ 西の帯（雨水管との交差）",
                      [("PV電力", 0.6, 0.30, 65, "E-PV"), ("雨水φ150", 0.9, 0.70, 150, "A-DRAIN")],
                      ["交差は上下 0.3m 以上（要確認）"])
    sh.text("番号表", (332, 280), 3.0, "A-TEXT", paper=True)
    yt = sh.table(332, 276, [8, 66], [["番号", "内容（位置・深さは仮置き・要確認）"]] + [[str(i), c[0]] for i, c in enumerate(call, 1)], row_h=4.4, h=1.7)
    _section_box(sh, 332, yt - 6, 64, 30, "④ 管路帯（東 x=15,600）",      # v4.40: 表題欄を避けて番号表の下に置く
                 [("上水φ25", 0.45, 0.50, 25, "E-WATER")],
                 ["砂利 W600（東の帯・外せる）", "塀の貫通はさや管 VU75（W-1〜W-2）"])
    return sh


LIFELINE_STANDARDS = [
    ["項目", "代表値", "出典", "計画"],
    ["地中電線 埋設深さ（直接埋設）", "重量物の圧力を受ける場所 1.2m、その他 0.6m", "電気設備技術基準の解釈 第120条（改正の有無 要確認）", "管路式とし、駐車場下 0.6m 以上・その他 0.3m 以上（管路式の値は要確認）。安全側に一律 0.6m"],
    ["地中電線と弱電流電線の離隔", "低圧・高圧 0.3m", "電技解釈 第125条（要確認）", "0.3m（同溝・別管）"],
    ["地中電線と水道管・下水管", "規定値は要確認。内線規程の推奨 0.3m 程度（推定）", "内線規程（要確認）", "水平 0.3m 以上、交差は上下 0.3m"],
    ["給水管の土被り（宅地内）", "0.3m 以上（車両部 0.6m、推定）", "給水装置工事設計施工指針（所管の水道事業者。要確認）", "0.45m（凍結深 約0.2〜0.3m 推定）。建物の手前 1.0m は 0.3m＋保護板。Dotcon+ の下を通さない（v4.40）"],
    ["量水器の位置", "宅地内・道路境界の近く・検針と交換が容易", "同上（要確認）", "門の塀の外面（門前広場）。境界から約3.6m・門を開けずに検針"],
    ["排水管 勾配", "1/100 以上（やむを得ない場合を除く）", "下水道法施行令 第8条", "汚水 φ150 出口〜汚2 2/100、以降 1/100（1.5/100 を推奨、要確認）。最終桝の管底 約GL−320（1.5/100 で 約GL−430）。建物出口は基礎立上り GL+100"],
    ["排水管 最小管径", "汚水 100mm 以上（排水人口による）", "施行令 第8条（要確認）", "φ150"],
    ["桝の間隔", "管内径の120倍以下（φ150 で18m）、起点・曲がり・合流に設置", "施行令 第8条", "最大 9.1m（適合）"],
    ["汚水桝と雨水桝", "法定値なし（推定: 1.0m 以上・別系統）", "市の排水設備基準（要確認）", "1.6m"],
    ["最終桝", "境界から1m 以内（推定）", "所管の排水設備基準（要確認）", "約1.5m（門の線の内側、門前に置く。要確認）"],
    ["系統連系（逆潮流なし）", "低圧連系は 50kW 未満。逆潮流なしは逆電力継電器（RPR）等が要る", "電技解釈 第8章（第227条ほか）・系統連系規程 JEAC 9701（要確認）", "売電しない。受電点の CT で PCS を負荷追従制御・RPR で停止。PCS 合計 39.4kW（PV 29.5＋蓄電 9.9。v5.4 は 35.4kW、v5.2 は 49.5kW）。小規模事業用電気工作物の届出・使用前自己確認（要確認）"],
    ["蓄電池の届出・離隔", "定格 10kWh 超で届出・位置構造基準（従前 4,800Ah・セル）。20kWh 超で不燃区画等の可能性", "対象火気省令（令和5年改正）・所管の火災予防条例（閾値・条番号とも要確認）", "屋外 42kWh 級（21kWh 級×2・架台 FGL+1,200）→ 20kWh 超の届出・位置構造（離隔・認証品の緩和）を所管の消防署と事前協議。建物から約 17m、カーポートから 1.0m"],
    ["蓄電池（建築基準法）", "建築設備（法2条3号）。専用の離隔規定は見当たらない（要確認）", "—", "屋外設置のため区画は設けない（v5.4・v5.5。屋内の電池は MC-9 の内蔵電池のみ）。浸水対策で架台は下端 FGL+1,200"],
    ["排煙の予備電源", "30分以上", "令126条の3（告示の適合は要確認）", "特定負荷に排煙機"],
]


def _flow_box(sh, x, y, w, hh, text, layer="G-TABLE", dashed=False):
    sh.rect(*sh.P(x, y - hh), *sh.P(x + w, y), "A-HIDDEN" if dashed else layer, lineweight=25)
    lines = _wrap(text, w - 2, 1.6)
    y0 = y - hh / 2 + (len(lines) - 1) * 1.4
    for k, ln in enumerate(lines):
        sh.text(ln, (x + w / 2, y0 - k * 2.8), 1.6, "A-TEXT", "MIDDLE_CENTER", paper=True)


def _flow_line(sh, pts, layer="E-POWER", arrow=True):
    sh.pline([sh.P(*p) for p in pts], layer, lineweight=25)
    if arrow:
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        d = math.hypot(x1 - x0, y1 - y0) or 1
        ux, uy = (x1 - x0) / d, (y1 - y0) / d
        for sg in (1, -1):
            sh.line(sh.P(x1, y1), sh.P(x1 - 1.6 * ux - sg * 0.8 * uy, y1 - 1.6 * uy + sg * 0.8 * ux), layer)


def lifeline_tables(h, number):
    """A-02Z2 ライフラインの基準表（法定基準・代表値・計画）・電気の系統図（単線結線の簡略）・蓄電容量表・要確認。
    条項は確信のあるものだけ。他は「要確認」「推定」と明記する。"""
    en = PF.energy(h, PF.heat_load(h))
    bs = PF.battery_sizing(h, en)
    sh = frame(h, number, "ライフライン基準表・系統図", 1, label="—")
    sh.text("ライフライン 法定基準・代表値と計画（条項は確信のあるものだけ。他は要確認・推定）", (12, 282), 3.0, "A-TEXT", paper=True)
    y = sh.table(12, 277, [32, 50, 50, 68], LIFELINE_STANDARDS, row_h=5.0, h=1.7)
    side_panel(sh, 12, y - 5, [("t", "代表値は一般的な値の記憶によるもので、最新の条文・自治体の指針・事業者の約款で確認する（すべて要確認）。電柱・公共桝・配水管の位置と深さ、分流式かどうかも未確認。")], width=200)
    # ---- 系統図
    X0 = 228
    sh.text("電気の系統図（単線結線の簡略）", (X0, 282), 3.0, "A-TEXT", paper=True)
    W, H_ = 38, 9
    cx = [X0, X0 + 45, X0 + 90, X0 + 135]
    r1, r2, r3 = 276, 259, 242
    _flow_box(sh, cx[0], r1, W, H_, "配電線（門の辺の外・地中引込）")
    _flow_box(sh, cx[1], r1, W, H_, "引込開閉器盤＋電力量計（門の塀）")
    _flow_box(sh, cx[2], r1, W, H_, "主分電盤（2F 機械室）・CT・RPR")
    _flow_box(sh, cx[3], r1, W, H_, "一般負荷（照明・空調・IH ほか）")
    _flow_line(sh, [(cx[0] + W, r1 - 4.5), (cx[1], r1 - 4.5)])
    _flow_line(sh, [(cx[1] + W, r1 - 4.5), (cx[2], r1 - 4.5)])
    _flow_line(sh, [(cx[2] + W, r1 - 4.5), (cx[3], r1 - 4.5)])
    _flow_box(sh, cx[2], r2, W, H_, "蓄電 PCS（ハイブリッド・屋外）", "E-BATT")
    _flow_box(sh, cx[3], r2, W, H_, "屋外蓄電池 42kWh 級（LFP・OB-1・2 台）・PCS 9.9kW", "E-BATT")
    _flow_line(sh, [(cx[2] + W / 2, r1 - H_), (cx[2] + W / 2, r2)])
    _flow_line(sh, [(cx[2] + W, r2 - 4.5), (cx[3], r2 - 4.5)], "E-BATT")
    _flow_box(sh, cx[2], r3, W, H_, "特定負荷分電盤（2F 機械室）")
    _flow_box(sh, cx[3], r3, W, H_, "特定負荷: 排煙機・排水ポンプ・冷蔵庫・通信警備・照明・HP空調1系統・給湯・IH1口")
    _flow_line(sh, [(cx[2] + W / 2, r2 - H_), (cx[2] + W / 2, r3)])
    _flow_line(sh, [(cx[2] + W, r3 - 4.5), (cx[3], r3 - 4.5)])
    _flow_box(sh, cx[1], r2, W, H_, "PCS カーポート 10.2kWp→9.5kW（柱）", "E-PV")
    bus = r1 - H_ - 4
    _flow_line(sh, [(cx[1] + W / 2, r2), (cx[1] + W / 2, bus), (cx[2] + W / 2, bus)], "E-PV", arrow=False)
    sh.text("平常時は逆潮流なし（売電しない）: 受電点の CT で PV・蓄電 PCS を負荷追従制御、逆電力で RPR が停止。", (X0, r3 - H_ - 4), 1.6, "A-TEXT", paper=True)
    sh.text("商用停電時は蓄電 PCS が自立出力に切り替え、特定負荷だけに給電し、PV が充電", (X0, r3 - H_ - 7), 1.6, "A-TEXT", paper=True)
    # ---- 蓄電容量表（v5.4: OB-1 の自立時間。7 日分は参考）
    yy = r3 - H_ - 14
    sh.text("屋外蓄電池 OB-1 の自立時間（日射ゼロ・初日固定 %.1fkWh 控除後）" % bs["fixed_kwh"], (X0, yy), 2.2, "A-TEXT", paper=True)
    sh.text("参考: 7日分の公称 = 必要値 ÷ (DoD 0.9 × SOH 0.8 × 効率 0.95 = %.3f)" % bs["factor"], (X0, yy - 3), 1.6, "A-TEXT", paper=True)
    yy -= 3
    rows = [["ケース", "kWh/日", "新品", "寿命末期", "末期・低温", "予約のみ", "7日 参考 公称"]]
    for k in "CD":
        r = bs["rows"][k]
        rows.append([f"{k} {r['name']}", f"{r['kwh']:.1f}", f"{bs['hours_no_sun'][(k, 'new')]:.1f} 時間", f"{bs['hours_no_sun'][(k, 'eol')]:.1f} 時間", f"{bs['hours_no_sun'][(k, 'eol_cold')]:.1f} 時間", f"{bs['hours_no_sun'][(k, 'reserve')]:.1f} 時間", f"{r['nominal']:.0f}kWh"])
    for k in "AB":
        r = bs["rows"][k]
        rows.append([f"{k} {r['name']}", f"{r['kwh']:.1f}", "—", "—", "—", "—", f"{r['nominal']:.0f}kWh"])
    yy = sh.table(X0, yy - 3, [46, 14, 22, 24, 24, 22, 24], rows, row_h=4.6, h=1.7)
    a = bs["autonomy"]
    fmt = lambda v: "収支プラス" if v is None else f"約{v:.1f}日"
    notes = [("t", f"v5.5: 停電 2 日（D モード・寿命末期・低温で {bs['design']['hours']:.1f}h）。OB-1 {bs['nominal']:.0f}kWh 級・停電予約 {bs['reserve_kwh']:g}kWh（予告なし停電で D {bs['hours_no_sun'][('D', 'reserve')]:.1f}h、気象警報連動で満充電）。v5.4 の 16kWh・v5.2 の 200kWh／7 日は撤廃。晴れの日は PV（12 月平均 カーポートのみ {bs['pv']['carport']['avg']:.1f}kWh/日）が D の {bs['rows']['D']['kwh']:.1f}kWh/日を上回り継続。排煙の予備電源は MC-9（2F 機械室）が別に持つ。"),
             ("t", f"12月に太陽光で毎日充電する場合（日射は年の5.5%・曇天は平均の20%、推定）。D モード: 全体 平均日 {fmt(a[('D', 'now')]['avg'])}・曇天 {fmt(a[('D', 'now')]['cloudy'])}、カーポートのみ 平均日 {fmt(a[('D', 'carport')]['avg'])}・曇天 {fmt(a[('D', 'carport')]['cloudy'])}。防災モード C: 全体 平均日 {fmt(a[('C', 'now')]['avg'])}・曇天 {fmt(a[('C', 'now')]['cloudy'])}。")]
    yy = side_panel(sh, X0, yy - 4, notes, width=176)
    sh.text("要確認（追加）", (X0, yy - 1), 2.4, "A-TEXT", paper=True)
    chk = ["1 門の辺の外の電柱・通信柱・公共汚水/雨水桝・配水管の位置と深さ、分流式か", "2 地中電線の埋設深さ（電技解釈120条の改正）と離隔", "3 所管の水道事業者の土被り・量水器位置",
           "4 排水管 φ150 の勾配（1/100 か 1.5/100）", "5 屋外蓄電池（42kWh・20kWh 超）の火災予防条例上の閾値・届出・離隔（所管の消防署）", "6 逆潮流なしの系統連系（RPR・単独運転検出）と電気事業法の区分、PCS 合計 39.4kW（蓄電 PCS を含むか）",
           "7 カーポートの建築物該当性", "8 MC-9（排煙用予備電源盤）の認定品・容量", "9 ジム機器の移動の了承（施主）", "10 現地の浸透試験（雨水貯留槽の要否）"]
    side_panel(sh, X0, yy - 6, [("t", "　".join(chk))], width=176)
    return sh
