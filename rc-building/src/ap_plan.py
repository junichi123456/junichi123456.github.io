#!/usr/bin/env python3
"""v6.6 AP 配置図（1 階 E-08・2 階 E-09 の案。図面セット src/build.py・dist/ には入れない）。

spec.yaml の wifi.aps（v6.6 は 14 台。v6.5 の 15 台は src/history_v65.py）・security.cameras（8 台）を、A-03／A-04 と同じ平面・縮尺 1:100・A3 の流儀の図面に重ねる。
カバー半径は自由空間の目安（壁・家具・人体の損失なし）。壁越しの受信強度は src/wifi.py の簡易モデルで計算する（読むだけ）。

  python3 src/ap_plan.py            # 要約を表示
  python3 src/ap_plan.py --write [--tag v65|v66]   # 既定 v66: docs/network/ap_plan_v66_{1F,2F}.png・ap_list_v66.csv・ap_wall_check_v66.csv・docs/network_ap_plan_v66.md を生成（v65 は凍結の記録）
"""
from __future__ import annotations

import argparse
import csv
import math
import random
import sys
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, box as sbox

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import wifi as WF  # noqa: E402
import wiring as WR  # noqa: E402
from cadlib import Sheet, render  # noqa: E402
from house import House  # noqa: E402
import history_v65 as H65  # noqa: E402
import history_v66 as H66  # noqa: E402
from house_sheets import frame, grid, legend, plan_projection, room_labels, stair_marks  # noqa: E402
from sheetlib import T, door_symbol, emit, side_panel, window_symbol  # noqa: E402

HEIGHT_DIFF_M = (WF.AP_H - WF.RX_H) / 1000.0        # AP と受信点の高さの差 1.6m
NUMBER = {"1F": "E-08", "2F": "E-09"}
TITLE = {"1F": "1階 アクセスポイント配置図", "2F": "2階 アクセスポイント配置図"}

# 4.5 の AP 停止状態（lifeline_sim の規則 R1〜R4 に対応）。used＝その時間帯に使う上質室
NIGHT_USED = ["1F 主寝室", "2F 居室A"]
DAY_USED = ["1F リビング・ダイニング", "1F キッチン", "1F 主寝室", "2F 居室A", "2F シアター"]
TOILETS = ["1F トイレ（手洗い付）", "2F トイレ（手洗い付）"]
# (key, ラベル, 停止規則, 使用中の上質室, 使用中の水回り（None＝5 室すべて）)
# 夜・中／高は 1F の浴室・洗面・ランドリーの近くに稼働 AP がなく電波が届かない（0〜6 時は不使用）。使用中の水回りはトイレ 2 室
STATES = [
    ("night_low", "夜・低（0〜6 時）", ["R1"], NIGHT_USED, None),
    ("night_mid", "夜・中／高（0〜6 時）", ["R1", "R2", "R3"], NIGHT_USED, TOILETS),
    ("day_mid", "昼・中", ["R2"], DAY_USED, None),
    ("day_high", "昼・高（12〜16 時）", ["R2", "R4"], DAY_USED, None),
]


# ------------------------------------------------------------------ AP 一覧
def _fspl_radius_m(eirp, target, freq_mhz) -> float:
    """自由空間で受信強度が target になる水平半径 m（AP と受信点の高さの差 1.6m を引く）。"""
    d = 10 ** ((eirp - target + 27.55 - 20 * math.log10(freq_mhz)) / 20)
    return math.sqrt(max(d * d - HEIGHT_DIFF_M ** 2, 0.0))


def _fmt_hours(wins) -> str:
    if list(wins) == [(0, 24)]:
        return "終日停止"
    return "・".join(f"{a:g}〜{b:g}" for a, b in wins) + " 時停止"


TAGS = {
    "v65": dict(files="v65", md="network_ap_plan_v65.md", house=lambda: H65.house(), rules="v65"),
    "v66": dict(files="v66", md="network_ap_plan_v66.md", house=lambda: H66.house(), rules="v66"),
}


def rules_for(h):
    """h.hist == "v6.5"（history_v65.house）なら v6.5 の停止規則、そうでなければ v6.6 の規則。"""
    import lifeline_sim as LS
    return LS.AI_AP_RULES if getattr(h, "hist", None) == "v6.5" else LS.AI_AP_RULES_V66


def ai_rules_by_ap(h) -> dict:
    """AP id → 「R1（0〜6 時停止）」の形の文字列（複数は「、」でつなぐ）。無ければ「常時」。"""
    out: dict[str, list] = {}
    for name, ids, wins, _lmin, _ in rules_for(h):
        for i in ids:
            out.setdefault(i, []).append(f"{name}（{_fmt_hours(wins)}）")
    return {i: "、".join(v) for i, v in out.items()}


def _room_of(h, a):
    x, y = a["xy"]
    cand = [r for r in h.rooms if r.floor == a["floor"] and r.rect[0] <= x <= r.rect[2] and r.rect[1] <= y <= r.rect[3]]
    if cand:
        return min(cand, key=lambda r: (r.rect[2] - r.rect[0]) * (r.rect[3] - r.rect[1]))
    return min((r for r in h.rooms if r.floor == a["floor"]),
               key=lambda r: math.hypot((r.rect[0] + r.rect[2]) / 2 - x, (r.rect[1] + r.rect[3]) / 2 - y))


def ap_rows(h) -> list:
    w = h.spec["wifi"]
    f = w["freq_mhz"]
    routes = {r["id"]: r for r in WR.routes(h)}
    rules = ai_rules_by_ap(h)
    rows = []
    for a in w["aps"]:
        r = _room_of(h, a)
        cls = WF.room_class(w, f"{a['floor']} {r.name}")
        kind = ("居室・LDK" if cls == "premium" else "共用部") + ("・低出力" if a["eirp"] <= 9 else "・標準出力")
        rows.append(dict(id=a["id"], floor=a["floor"], xy=tuple(a["xy"]), eirp=a["eirp"], role=a["role"], room=r.name, cls=cls, kind=kind,
                         r55_m=_fspl_radius_m(a["eirp"], -55, f), r67_m=_fspl_radius_m(a["eirp"], -67, f),
                         cable_m=routes[a["id"]]["length_m"], via=list(a.get("via", [])), ai_rule=rules.get(a["id"], "常時")))
    return rows


# ------------------------------------------------------------------ 壁越しの減衰チェック
def _wall_boxes(h, floor):
    """Model と同じ条件（切断高さ FL+1,200・level != EXT・減衰表にある種別）の壁類。"""
    L = h.spec["wifi"]["loss"]
    z = h.fl[floor] + WF.RX_H
    return [(WF._kind(b), sbox(b.x0, b.y0, b.x1, b.y1)) for b in h.boxes if WF._kind(b) in L and b.z0 < z < b.z1 and b.level != "EXT"]


def wall_check(h, model=None) -> list:
    """上質 10 室＋水回り 5 室（15 行）。主 AP＝室の中心で受信強度が最大の AP。"""
    w = h.spec["wifi"]
    M = model or WF.Model(h)
    stats = {(s["floor"], s["name"]): s for s in WF.room_stats(h, model=M)}
    rooms = {(r.floor, r.name): r for r in h.rooms}
    q = w["quiet"]
    out = []
    for cls, key in (("premium", "premium"), ("quiet", "quiet")):
        for rk in w[key]["rooms"]:
            f, name = rk.split(" ", 1)
            r = rooms[(f, name)]
            c = np.array([[(r.rect[0] + r.rect[2]) / 2, (r.rect[1] + r.rect[3]) / 2]])
            best = max(w["aps"], key=lambda a: float(M.rssi(a, f, c)[0]))
            ln = LineString([tuple(best["xy"]), tuple(c[0])])
            cnt = {"wall": 0, "partition": 0, "door": 0, "glass_door": 0, "glass": 0, "stair": 0}
            for kind, bx in _wall_boxes(h, f):
                if ln.intersects(bx):
                    cnt[kind] += 1
            slab = 1 if best["floor"] != f else 0
            loss = float(M.wall_loss(f, tuple(best["xy"]), c)[0]) + slab * w["loss"]["slab"]
            s = stats[(f, name)]
            if cls == "premium":
                target = f"最小 ≧ {w['premium']['dbm']}"
                verdict = "適合" if s["min"] >= w["premium"]["dbm"] else "不足"
            else:
                target = f"中央値 {q['median'][0]}〜{q['median'][1]}・上位10% ≦ {q['p90_max']}・最小 ≧ {q['min']}"
                ok = q["median"][0] <= s["med"] <= q["median"][1] and s["p90"] <= q["p90_max"] and s["min"] >= q["min"]
                verdict = "帯内" if ok else "帯外（Q11 要確認）"
            out.append(dict(floor=f, room=name, cls=cls, main_ap=best["id"], n_rc=cnt["wall"], n_lgs=cnt["partition"], n_door=cnt["door"] + cnt["glass_door"],
                            n_glass=cnt["glass"], n_stair=cnt["stair"], slab=slab, loss_db=loss, min=s["min"], med=s["med"], p90=s["p90"], target=target, verdict=verdict))
    return out


def attenuation_guide(h) -> list:
    """壁越しの減衰の目安: EIRP 6・14・20 × 経路。受信強度＝EIRP − 自由空間損失（3 次元距離）− 壁・スラブの減衰。"""
    w = h.spec["wifi"]
    L, f = w["loss"], w["freq_mhz"]
    slab_dz = (h.fl["2F"] - h.fl["1F"]) / 1000.0 + HEIGHT_DIFF_M
    paths = [("同室 3m", 3.0, HEIGHT_DIFF_M, 0.0), ("同室 6m", 6.0, HEIGHT_DIFF_M, 0.0), ("LGS 1 枚越し 6m", 6.0, HEIGHT_DIFF_M, L["partition"]),
             ("RC t200 1 枚越し 6m", 6.0, HEIGHT_DIFF_M, L["wall"]), ("RC 2 枚越し 9m", 9.0, HEIGHT_DIFF_M, 2 * L["wall"]),
             ("スラブ越し（直上階、水平 3m）", 3.0, slab_dz, L["slab"])]
    out = []
    for eirp in (6, 14, 20):
        for name, hor, dz, loss in paths:
            d = math.hypot(hor, dz)
            fspl = 20 * math.log10(d) + 20 * math.log10(f) - 27.55
            out.append(dict(eirp=eirp, path=name, horiz_m=hor, dist_m=d, fspl_db=fspl, wall_db=loss, rssi=eirp - fspl - loss))
    return out


# ------------------------------------------------------------------ AI 管理モードの AP 停止状態
def wifi_states(h) -> list:
    """4.5 の 4 状態。稼働中の AP だけで room_stats を取り、使用中の上質室・水回り・一般部の被覆を集計する。"""
    w = h.spec["wifi"]
    M = WF.Model(h)
    out = []
    for key, label, rules, used, quiet_used in STATES:
        stopped = []
        for name, ids, _wins, _lmin, _ in rules_for(h):
            if name in rules:
                stopped += [i for i in ids if i not in stopped]
        active = [a for a in w["aps"] if a["id"] not in stopped]
        st = WF.room_stats(h, aps=active, model=M)
        by = {f"{s['floor']} {s['name']}": s for s in st}
        prem = [(k, by[k]["min"]) for k in used]
        quiet = [(f"{s['floor']} {s['name']}", s["min"]) for s in st if s["cls"] == "quiet"]
        gen = {f: sum(s["c67"] * s["n"] for s in st if s["cls"] == "general" and s["floor"] == f) / sum(s["n"] for s in st if s["cls"] == "general" and s["floor"] == f)
               for f in ("1F", "2F")}
        qu = [(k, v) for k, v in quiet if quiet_used is None or k in quiet_used]
        out.append(dict(key=key, label=label, stopped=stopped, active=[a["id"] for a in active], premium=prem, quiet=quiet, quiet_used=qu, cover=gen,
                        premium_ok=all(v >= w["premium"]["dbm"] for _, v in prem), quiet_ok=all(v >= -90 for _, v in qu),
                        quiet_med={k: by[k]["med"] for k, _ in quiet}))
    return out


# ------------------------------------------------------------------ 図
def _poly_pts(t, geom):
    out = []
    for g in getattr(geom, "geoms", [geom]):
        if g.is_empty or g.geom_type != "Polygon":
            continue
        out.append([t(x, y) for x, y in list(g.exterior.coords)[:-1]])
    return out


def _quiet_rooms(h, floor):
    w = h.spec["wifi"]
    return [r for r in h.rooms if r.floor == floor and WF.room_class(w, f"{floor} {r.name}") == "quiet"]


ALIAS = {"リビング・ダイニング": "LD", "トイレ（手洗い付）": "トイレ", "未割当（2F 南西）": "未割当"}


def _short(s, n):
    s = ALIAS.get(s, s)
    return s if len(s) <= n else s[:n - 1] + "…"


def ap_plan_sheet(h, floor, number=None) -> Sheet:
    number = number or NUMBER[floor]
    w = h.spec["wifi"]
    sh = frame(h, number, TITLE[floor], 100)
    S = sh.S
    t = T(sh, (0, 0), (52, 73))
    fl = h.fl[floor]
    cut = fl + 1100
    emit(sh, plan_projection(h, floor), t)
    grid(h, sh, t)
    for wl in h.walls:                                              # 扉・窓の記号（floor_plan と同じ。開口記号の札は描かない）
        if wl.cat == "insul":
            continue
        for op in wl.openings:
            if op.floor == floor and op.kind == "window" and op.z0 >= cut:
                w_ = op.wall
                p0 = t(op.u0, w_.c) if w_.axis == "x" else t(w_.c, op.u0)
                p1 = t(op.u1, w_.c) if w_.axis == "x" else t(w_.c, op.u1)
                sh.line(p0, p1, "A-HIDDEN", lineweight=35)
                continue
            if op.floor != floor or not (op.z0 < cut < op.z1) or op.operation == "opening":
                continue
            (door_symbol(sh, t, op, label=False) if op.kind == "door" else window_symbol(sh, t, op))
    stair_marks(h, sh, t, floor)
    room_labels(h, sh, t, floor, hgt=2.0)
    M = WF.Model(h)
    stats = {(s["floor"], s["name"]): s for s in WF.room_stats(h, model=M)}
    # Wi-Fi 静音帯（水回り）
    for r in _quiet_rooms(h, floor):
        x0, y0, x1, y1 = r.rect
        sh.hatch_polys([sbox(*t(x0, y0), *t(x1, y1))], layer="A-SYMB", pattern="DOTS", spacing=1.6)
        sh.rect(*t(x0 + 40, y0 + 40), *t(x1 - 40, y1 - 40), "A-ALT", lineweight=35)
        sh.text(f"静音帯 中央値 {stats[(floor, r.name)]['med']:.0f}", t((x0 + x1) / 2, y0 + 330), 1.2, "A-TEXT", "MIDDLE_CENTER")
    rows = [r for r in ap_rows(h) if r["floor"] == floor]
    # カバー範囲の目安（r55 の円を AP のある室で切る）
    for r in rows:
        room = _room_of(h, dict(floor=floor, xy=r["xy"]))
        poly = Point(*r["xy"]).buffer(r["r55_m"] * 1000, 32).intersection(sbox(*room.rect))
        for pts in _poly_pts(t, poly):
            sh.pline(pts, "A-HIDDEN", closed=True, lineweight=30, color=3)
    # 配線（E-07 と同じ扱い）
    routes = WR.routes(h)
    for r in routes:
        if r["floor"] == floor:
            pts = r["path"][r["path"].index(r["pts"][1]):] if floor == "1F" else r["path"]
            sh.pline([t(*p) for p in pts], "E-COMM", lineweight=25)
    rx, ry = w["rack"]["xy"]
    sx, sy = w["riser"]["xy"]
    if floor == "2F":
        sh.pline([t(rx, ry), t(sx, sy)], "E-COMM", lineweight=25)
        sh.rect(*t(rx - 300, ry - 500), *t(rx + 300, ry + 500), "E-COMM", lineweight=50)
        sh.text("MC-6 ラック", t(rx - 1500, ry + 300), 1.5, "A-TEXT", "MIDDLE_CENTER")
        sh.text("ONU・ルーター・PoE SW", t(rx - 1500, ry - 100), 1.2, "A-TEXT", "MIDDLE_CENTER")
    for sid, (sf, wall, ps) in WR.sleeve_pairs(h).items():
        if sf == floor:
            mx, my = (ps[0][0] + ps[1][0]) / 2, (ps[0][1] + ps[1][1]) / 2
            sh.circle(t(mx, my), 1.0 * S, "E-SPARE", lineweight=35)
            sh.text(sid[3:], t(mx + 420, my + (350 if wall.startswith("Y") else 0)), 1.1, "A-TEXT", "LEFT")
    for o in w["lan_outlets"]:
        if o["floor"] == floor:
            x, y = o["xy"]
            sh.rect(*t(x - 150, y - 150), *t(x + 150, y + 150), "A-SYMB", lineweight=35)
    sh.circle(t(sx, sy), 1.0 * S, "E-SPARE", lineweight=50)
    if floor == "1F":
        sh.text("SL-C2（2F MC-6 へ）", t(sx - 650, sy), 1.2, "A-TEXT", "MIDDLE_RIGHT")
        ex, ey = w["entry"]["sleeve_xy"]
        sh.circle(t(ex, ey), 1.0 * S, "E-SPARE", lineweight=50)
        sh.text("SL-C1 光引込（ONU は 2F MC-6 ラック内）", t(ex + 350, ey - 500), 1.2, "A-TEXT", "LEFT")
    else:
        sh.text("SL-C2", t(sx + 350, sy - 500), 1.2, "A-TEXT", "LEFT")
    # カメラ（1F: 建物四隅の 4 台）
    if floor == "1F":
        for k, (cx, cy) in enumerate(h.spec["security"]["cameras"][:4], 1):
            a = 0.8 * S
            sh.pline([t(cx, cy + 1.2 * a), t(cx - a, cy - 0.8 * a), t(cx + a, cy - 0.8 * a)], "A-SYMB", closed=True, lineweight=35)
            sh.text(f"CAM-{k}", t(cx, cy - 1.6 * a), 1.2, "A-TEXT", "TOP_CENTER")
    # AP 記号
    for r in rows:
        x, y = r["xy"]
        sh.hatch_polys([Point(*t(x, y)).buffer(2.0 * S, 24)], layer="A-SYMB", solid=True, rgb=(255, 255, 255))   # 室名・面積の文字に重なっても番号が読めるよう白で塗る
        sh.circle(t(x, y), 2.0 * S, "A-CUT", lineweight=35)
        sh.text(r["id"][2:], t(x, y), 1.2, "A-TEXT", "MIDDLE_CENTER")
        sh.text(f"{r['eirp']}dBm", t(x, y - 2.5 * S), 1.1, "A-TEXT", "TOP_CENTER")
        if r["ai_rule"] != "常時":
            names = sorted({p.split("（")[0] for p in r["ai_rule"].split("、")})
            sh.text("・".join(names), t(x + 2.3 * S, y + 2.3 * S), 1.2, "A-TEXT", "BOTTOM_LEFT")
    sh.north_arrow(sh.P(388, 268), 7, rot=h.facade_az)
    sh.view_title(TITLE[floor], "1:100", (24, 22))
    sh.text("（案・図面セット外）", (24, 14), 2.4, "A-TEXT", paper=True)
    _side(h, sh, floor, rows, stats)
    return sh


def _legend(sh, x, y):
    P, S = sh.P, sh.S
    cy = y
    items = ["AP（○に番号・EIRP dBm）", "カバー範囲の目安（破線・r−55dBm）", "Wi-Fi 静音帯（水回り・点＋赤枠）", "Cat6A 幹線（天井内・一点鎖線）",
             "RC スリーブ SL-C（点線の○）", "MC-6 ラック（2F 機械室）", "有線 LAN 口（□）", "カメラ（△・VLAN30・停電時も稼働）"]
    for k, lab in enumerate(items):
        a, c = P(x, cy), P(x + 12, cy)
        m = ((a[0] + c[0]) / 2, a[1])
        if k == 0:
            sh.circle(m, 1.6 * S, "A-CUT", lineweight=35)
        elif k == 1:
            sh.rect(a[0], a[1] - 1.0 * S, c[0], c[1] + 1.0 * S, "A-HIDDEN", lineweight=30, color=3)
        elif k == 2:
            sh.hatch_polys([sbox(a[0], a[1] - 1.0 * S, c[0], c[1] + 1.0 * S)], layer="A-SYMB", pattern="DOTS", spacing=1.6)
            sh.rect(a[0], a[1] - 1.0 * S, c[0], c[1] + 1.0 * S, "A-ALT", lineweight=35)
        elif k == 3:
            sh.line(a, c, "E-COMM", lineweight=25)
        elif k == 4:
            sh.circle(m, 1.0 * S, "E-SPARE", lineweight=35)
        elif k == 5:
            sh.rect(m[0] - 1.5 * S, a[1] - 1.0 * S, m[0] + 1.5 * S, a[1] + 1.0 * S, "E-COMM", lineweight=50)
        elif k == 6:
            sh.rect(m[0] - 0.8 * S, a[1] - 0.8 * S, m[0] + 0.8 * S, a[1] + 0.8 * S, "A-SYMB", lineweight=35)
        else:
            g = 1.0 * S
            sh.pline([(m[0], a[1] + 1.1 * g), (m[0] - g, a[1] - 0.8 * g), (m[0] + g, a[1] - 0.8 * g)], "A-SYMB", closed=True, lineweight=35)
        sh.text(lab, P(x + 15, cy - 0.7), 1.8, "A-TEXT")
        cy -= 4.2
    return cy


def _is65(h) -> bool:
    return getattr(h, "hist", None) == "v6.5"


def _side(h, sh, floor, rows, stats):
    w = h.spec["wifi"]
    cy = side_panel(sh, 284, 282, [("h", "凡例")])
    cy = _legend(sh, 285, cy - 1)
    # (1) AP 表
    sh.text(f"(1) {floor[:-1]}階の AP（{len(rows)} 台）", (284, cy - 3), 2.4, "A-TEXT", paper=True)
    tab = [["AP", "室", "種別", "EIRP", "r−55/r−67", "配線", "AI 停止規則"]]
    for r in rows:
        tab.append([r["id"], _short(r["room"], 8), r["kind"].replace("・標準出力", "・標準").replace("・低出力", "・低"), f"{r['eirp']}", f"{r['r55_m']:.1f}/{r['r67_m']:.1f}m",
                    f"{r['cable_m']:.0f}m", r["ai_rule"].replace("停止", "").replace("（", " ").replace("）", "") if r["ai_rule"] != "常時" else "常時"])
    cy = sh.table(284, cy - 5.5, [10, 17, 19, 7, 20, 8, 37], tab, row_h=3.4, h=1.4, pad=1.0)
    # (2) 壁越しの減衰チェック
    chk = [c for c in wall_check(h) if c["floor"] == floor]
    sh.text(f"(2) 壁越しの減衰チェック（{floor[:-1]}階の上質室・水回り）", (284, cy - 3), 2.4, "A-TEXT", paper=True)
    tab = [["室", "区分", "主AP", "RC/LGS", "壁dB", "中央", "最小", "判定"]]
    for c in chk:
        tab.append([_short(c["room"], 8), "上質" if c["cls"] == "premium" else "水回り", c["main_ap"][2:], f"{c['n_rc']}/{c['n_lgs']}", f"{c['loss_db']:.0f}",
                    f"{c['med']:.0f}", f"{c['min']:.0f}", c["verdict"].replace("（Q11 要確認）", " Q11")])
    cy = sh.table(284, cy - 5.5, [20, 10, 8, 11, 9, 9, 9, 23], tab, row_h=3.4, h=1.4, pad=1.0)
    if floor == "2F":
        att = [a for a in attenuation_guide(h) if a["eirp"] == 20]
        sh.text("壁越しの減衰の目安（EIRP 20dBm。全 EIRP は md）", (284, cy - 3), 2.0, "A-TEXT", paper=True)
        tab = [["経路", "距離", "壁・スラブ dB", "受信 dBm"]] + [[a["path"], f"{a['dist_m']:.1f}m", f"{a['wall_db']:.0f}", f"{a['rssi']:.1f}"] for a in att]
        cy = sh.table(284, cy - 5.0, [52, 14, 26, 26], tab, row_h=3.2, h=1.4, pad=1.0)
    notes = [
        "機器: Wi-Fi 7 天井埋込・PoE＋・Cat6A 2 本/AP・90m 以内。2F MC-6 に集約し、1F へは SL-C2、各室と DS・機械室の間の RC 壁は SL-C スリーブ（打設前）。水回りの天井内は通さない。",
        "カバー半径は自由空間の目安（家具・人体・ガラスの損失なし）。RC t200 は 1 枚で約 25dB 落ちるため RC 区画ごとに AP を置く。静音帯は LEGAL Q11 要確認（竣工時に実測して出力調整）。",
        ("v6.5: 停電時は AP・ルーター・ONU を切る（通信継続なし。防犯構成のみ OB-1 から）。AI 管理モードの AP 停止規則 R1〜R4（ブリーフ 72 章）。台数の正は AP 15・カメラ 8（旧表記 18・4 は Q7）。"
         if _is65(h) else
         "v6.6: 標準はルール運用 AR（PoE スケジュール R1〜R3）。AP 14 台（AP2-2 は図書室の AP2-1 に統合・欠番）。旧表記 18・4 は Q7。"),
    ]
    if floor == "1F":
        notes.append("敷地内のカメラ 4 台（門・カーポート）は A-02X 参照。")
    else:
        notes.append(f"壁越しの減衰の目安の全 EIRP は docs/network_ap_plan_{'v65' if _is65(h) else 'v66'}.md の 6 章。")
    cy = side_panel(sh, 284, cy - 3, [("t", n) for n in notes], width=118)
    sh.last_panel_bottom = cy


# ------------------------------------------------------------------ 出力
def _r(x, nd=1):
    return round(float(x), nd)


AP_COLS = ["id", "floor", "x_mm", "y_mm", "eirp_dbm", "role", "room", "class", "kind", "r55_m", "r67_m", "cable_m", "via", "ai_rule"]
WALL_COLS = ["floor", "room", "class", "main_ap", "rc", "lgs", "door", "glass", "stair", "slab", "wall_loss_db", "min_dbm", "median_dbm", "p90_dbm", "target", "verdict"]


def _write_csv(path: Path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)


def _table(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def build_md(h, tag="v66") -> str:
    if tag == "v65":
        return _build_md_v65(h)
    return _build_md_v66(h)


def _build_md_v65(h) -> str:
    w = h.spec["wifi"]
    rows = ap_rows(h)
    chk = wall_check(h)
    att = attenuation_guide(h)
    states = wifi_states(h)
    cams = h.spec["security"]["cameras"]
    L = []
    a = L.append
    a("# AP 配置図（v6.5・案）\n")
    a("> `python3 src/ap_plan.py --write` で生成（手書きなし）。図面セット（`src/build.py`・`dist/`）には入れていない案。\n")
    a("## 1 依頼と前提\n")
    a("ユーザー原文「アクセスポイントの配置図をください」。`spec.yaml wifi.aps` の AP 15 台（1F 7 台・2F 8 台）と `security.cameras` の 8 台を、A-03（1 階平面図）・A-04（2 階平面図）と同じ平面・縮尺 1:100・A3 の図面に重ねた。"
      "台数の正は AP 15・カメラ 8（`wifi.rack.poe_loads` の AP 18・カメラ 4 と `services.CONTROL`・E-01 見出しの「18 台」は旧表記で未修正。要確認 Q7）。"
      "図番は E-08（1 階）・E-09（2 階）の案で、`src/build.py` と dist のベースライン試験は変えていない（反映候補はブリーフ 72.7）。\n")
    a("## 2 配置図\n")
    a("![1階 AP 配置図](network/ap_plan_v65_1F.png)\n")
    a("![2階 AP 配置図](network/ap_plan_v65_2F.png)\n")
    a("## 3 AP 一覧（15 台）\n")
    a(_table(["AP", "階", "室", "役割", "種別", "EIRP dBm", "x, y mm", "r−55 m", "r−67 m", "配線 m", "経由 SL-C", "AI 停止規則"],
             [[r["id"], r["floor"], r["room"], r["role"], r["kind"], r["eirp"], f"{r['xy'][0]:,}, {r['xy'][1]:,}", f"{r['r55_m']:.2f}", f"{r['r67_m']:.2f}", f"{r['cable_m']:.1f}",
               "・".join(r["via"]) or "直接", r["ai_rule"]] for r in rows]))
    a("\nr−55・r−67 は自由空間で受信強度が −55・−67dBm になる水平半径（AP と受信点の高さの差 1.6m を引く。壁なし）。\n")
    a("## 4 カメラ 8 台・ラック・ONU・ルーター・PoE SW の位置\n")
    names = ["南西の角", "南東の角", "北西の角", "北東の角"]
    crow = [[f"CAM-{k}", f"建物{names[k - 1]}（1F 平面に図示）", f"{c[0]:,}, {c[1]:,}", "PoE・VLAN 30（有線のみ）・停電時も稼働"] for k, c in enumerate(cams[:4], 1)]
    crow += [[f"CAM-{k}", "門・カーポート（敷地内。A-02X 参照）", f"{c[0]:,}, {c[1]:,}", "PoE・VLAN 30（有線のみ）・停電時も稼働"] for k, c in enumerate(cams[4:], 5)]
    a(_table(["符号", "位置", "x, y mm", "備考"], crow))
    rk = w["rack"]
    a(f"\nラック {rk['id']}: 2F 機械室 x, y＝{rk['xy'][0]:,}, {rk['xy'][1]:,}（ONU・ルーター・PoE スイッチ 24 口（802.3bt・給電 {rk['poe_budget_w']}W 以上）・有線スイッチ・KNX/Matter GW・NVR・UPS 1.5kVA）。"
      f"縦配線 SL-C2 x, y＝{w['riser']['xy'][0]:,}, {w['riser']['xy'][1]:,}（1F の PS・DS の天井⇔2F 機械室）、光引込 SL-C1 x, y＝{w['entry']['sleeve_xy'][0]:,}, {w['entry']['sleeve_xy'][1]:,}（ONU は 2F ラック内）。"
      "v6.5 で予備回線（5G/LTE）はオプションとし、停電時は AP・ルーター・ONU を切る（`docs/lifeline_v65_ai_power.md`）。\n")
    a("## 5 配線方針\n")
    a("各 AP へは Cat6A U/FTP 2 本（90m 以内）を 2F 機械室のラック MC-6 から引く。2F の AP はラックから天井内を直接、1F の AP は SL-C2 で 1F の PS・DS の天井内へ下ろして引く。"
      "各室と DS・機械室の間の RC 壁は、打設前に入れる RC スリーブ SL-C（各 φ100×2・1 本は予備）を通し、後から穴をあけない。LGS は天井内で越え、水回りの天井内は通さない。\n")
    a("## 6 壁越しの減衰の目安\n")
    a(f"受信強度＝EIRP − 自由空間損失（3 次元距離。同階の上下差 {HEIGHT_DIFF_M:.1f}m、スラブ越しは階高差＋{HEIGHT_DIFF_M:.1f}m）− 減衰（`wifi.loss`: RC 壁 {w['loss']['wall']:g}dB・LGS {w['loss']['partition']:g}dB・スラブ {w['loss']['slab']:g}dB、5.5GHz）。\n")
    a(_table(["経路"] + [f"EIRP {e}dBm" for e in (6, 14, 20)],
             [[p] + [f"{next(x for x in att if x['eirp'] == e and x['path'] == p)['rssi']:.1f}" for e in (6, 14, 20)] for p in dict.fromkeys(x["path"] for x in att)]))
    a("\n単位は dBm。RC 1 枚で約 25dB、同じ距離の同室との差は 25dB。\n")
    a("## 7 室ごとの妥当性チェック（上質 10 室・水回り 5 室）\n")
    a(_table(["階", "室", "区分", "主 AP", "RC", "LGS", "扉", "ガラス", "スラブ", "壁減衰 dB", "最小", "中央値", "上位10%", "判定"],
             [[c["floor"], c["room"], "上質" if c["cls"] == "premium" else "水回り", c["main_ap"], c["n_rc"], c["n_lgs"], c["n_door"], c["n_glass"], c["slab"], f"{c['loss_db']:.0f}",
               f"{c['min']:.1f}", f"{c['med']:.1f}", f"{c['p90']:.1f}", c["verdict"]] for c in chk]))
    a("\n目標: 上質＝最小 −55dBm 以上、水回り（Wi-Fi 静音帯）＝中央値 −70〜−65・上位 10% ≦ −62・最小 ≧ −75（LEGAL「Wi-Fi 水回りの受信強度」は要確認 Q11）。主 AP は室の中心で受信強度が最大の AP、RC/LGS 枚数はその AP から室の中心への線分が横切る数。\n")
    a("## 8 AI 管理モードの AP 停止状態の確認\n")
    a("`docs/lifeline_v65_ai_power.md` の停止規則 R1〜R4 で AP を止めた状態の Wi-Fi（稼働中の AP だけで計算）。使用中の上質室は最小 −55dBm 以上、水回りは最小 −90dBm 以上（既存 `test_quiet_rooms_suppressed` と同じ下限）で判定する。一般部の −67dBm 被覆率は表示のみ（合否なし）。\n")
    srows = []
    for s in states:
        qmin = min(v for _, v in s["quiet_used"])
        qall = min(v for _, v in s["quiet"])
        srows.append([s["label"], f"{len(s['stopped'])} 台（{'・'.join(i[2:] for i in s['stopped'])}）", len(s["active"]),
                      "、".join(f"{k.split(' ', 1)[1]} {v:.1f}" for k, v in s["premium"]), f"{qmin:.1f}" + ("" if len(s["quiet_used"]) == len(s["quiet"]) else f"（トイレ 2 室。5 室では {qall:.1f}）"),
                      f"{s['cover']['1F']:.3f}／{s['cover']['2F']:.3f}",
                      "適合" if s["premium_ok"] and s["quiet_ok"] else "要確認"])
    a(_table(["状態", "停止する AP", "稼働", "使用中の上質室の最小 dBm", "水回りの最小 dBm", "一般部の被覆（1F／2F）", "判定"], srows))
    a("\n夜・中／高は 1F の浴室・洗面・ランドリーの近くに稼働 AP がなく電波が届かない（−130dBm 台。0〜6 時は使わない時間帯）。そのため水回りの判定は使用中のトイレ 2 室（1F・2F）に限る。\n")
    a("\n昼・高（12〜16 時）は 2F が無人の時間帯の割り切り（2F 一般部の被覆が下がる）。夜・中／高は稼働 AP1-6（主寝室）・AP2-3（居室A）・AP2-5（シアター）の 3 台。\n")
    a("## 9 仮定と要確認\n")
    a("- カバー半径は自由空間の目安（家具・人体・ガラスの損失なし）。実際の範囲は壁・扉・家具で狭くなる。\n"
      "- RC 壁 25dB は ±5dB の誤差（竣工時に実測して AP の出力を合わせる）。\n"
      "- Q7: `wifi.rack.poe_loads`・`services.CONTROL`・E-01 見出しの旧表記（AP 18・カメラ 4）が未修正。正は AP 15・カメラ 8。\n"
      "- Q11: 水回りの受信強度（LEGAL）。現状の W1 で帯に入る水回りは 洗面・脱衣 の 1 室。\n"
      "- 本図は案で、図面セット（E-08・E-09 の追加は `build.py` とベースライン試験の更新を伴う）には入れていない。")
    return "\n".join(L) + "\n"


def _build_md_v66(h) -> str:
    w = h.spec["wifi"]
    rows = ap_rows(h)
    chk = wall_check(h)
    att = attenuation_guide(h)
    states = wifi_states(h)
    cams = h.spec["security"]["cameras"]
    L = []
    a = L.append
    a("# AP 配置図（v6.6・案）\n")
    a("> `python3 src/ap_plan.py --write` で生成（手書きなし）。図面セット（`src/build.py`・`dist/`）には入れていない案。\n")
    a("## 1 依頼と前提\n")
    n_ap, n1, n2 = len(rows), sum(r["floor"] == "1F" for r in rows), sum(r["floor"] == "2F" for r in rows)
    a("v6.6: 図書室と未割当（2F 南西）を統合し AP2-1・AP2-2 を AP2-1 の 1 台に統合（AP2-2 は欠番）。"
      f"AP {n_ap} 台（1F {n1}・2F {n2}）。v6.5 の AP 15 台の図・表は `docs/network_ap_plan_v65.md`（凍結の記録）。\n")
    a(f"ユーザー原文「アクセスポイントの配置図をください」。`spec.yaml wifi.aps` の AP {n_ap} 台（1F {n1} 台・2F {n2} 台）と `security.cameras` の {len(cams)} 台を、A-03（1 階平面図）・A-04（2 階平面図）と同じ平面・縮尺 1:100・A3 の図面に重ねた。"
      f"台数の正は AP {n_ap}・カメラ {len(cams)}（`wifi.rack.poe_loads` の AP 18・カメラ 4 と `services.CONTROL` は旧表記で未修正。E-01 見出しは v6.6 で spec の台数から生成。要確認 Q7）。"
      "図番は E-08（1 階）・E-09（2 階）の案で、`src/build.py` と dist のベースライン試験は変えていない（反映候補はブリーフ 72.7）。\n")
    a("## 2 配置図\n")
    a("![1階 AP 配置図](network/ap_plan_v66_1F.png)\n")
    a("![2階 AP 配置図](network/ap_plan_v66_2F.png)\n")
    a(f"## 3 AP 一覧（{n_ap} 台）\n")
    a(_table(["AP", "階", "室", "役割", "種別", "EIRP dBm", "x, y mm", "r−55 m", "r−67 m", "配線 m", "経由 SL-C", "AI 停止規則"],
             [[r["id"], r["floor"], r["room"], r["role"], r["kind"], r["eirp"], f"{r['xy'][0]:,}, {r['xy'][1]:,}", f"{r['r55_m']:.2f}", f"{r['r67_m']:.2f}", f"{r['cable_m']:.1f}",
               "・".join(r["via"]) or "直接", r["ai_rule"]] for r in rows]))
    a("\nr−55・r−67 は自由空間で受信強度が −55・−67dBm になる水平半径（AP と受信点の高さの差 1.6m を引く。壁なし）。\n")
    a("## 4 カメラ 8 台・ラック・ONU・ルーター・PoE SW の位置\n")
    names = ["南西の角", "南東の角", "北西の角", "北東の角"]
    crow = [[f"CAM-{k}", f"建物{names[k - 1]}（1F 平面に図示）", f"{c[0]:,}, {c[1]:,}", "PoE・VLAN 30（有線のみ）・停電時も稼働"] for k, c in enumerate(cams[:4], 1)]
    crow += [[f"CAM-{k}", "門・カーポート（敷地内。A-02X 参照）", f"{c[0]:,}, {c[1]:,}", "PoE・VLAN 30（有線のみ）・停電時も稼働"] for k, c in enumerate(cams[4:], 5)]
    a(_table(["符号", "位置", "x, y mm", "備考"], crow))
    rk = w["rack"]
    a(f"\nラック {rk['id']}: 2F 機械室 x, y＝{rk['xy'][0]:,}, {rk['xy'][1]:,}（ONU・ルーター・PoE スイッチ 24 口（802.3bt・給電 {rk['poe_budget_w']}W 以上）・有線スイッチ・KNX/Matter GW・NVR・UPS 1.5kVA）。"
      f"縦配線 SL-C2 x, y＝{w['riser']['xy'][0]:,}, {w['riser']['xy'][1]:,}（1F の PS・DS の天井⇔2F 機械室）、光引込 SL-C1 x, y＝{w['entry']['sleeve_xy'][0]:,}, {w['entry']['sleeve_xy'][1]:,}（ONU は 2F ラック内）。"
      "v6.5 で予備回線（5G/LTE）はオプションとし、停電時は AP・ルーター・ONU を切る（`docs/lifeline_v65_ai_power.md`・`docs/lifeline_v66_rule_standard.md`）。\n")
    a("## 5 配線方針\n")
    a("各 AP へは Cat6A U/FTP 2 本（90m 以内）を 2F 機械室のラック MC-6 から引く。2F の AP はラックから天井内を直接、1F の AP は SL-C2 で 1F の PS・DS の天井内へ下ろして引く。"
      "各室と DS・機械室の間の RC 壁は、打設前に入れる RC スリーブ SL-C（各 φ100×2・1 本は予備）を通し、後から穴をあけない。LGS は天井内で越え、水回りの天井内は通さない。\n")
    a("## 6 壁越しの減衰の目安\n")
    a(f"受信強度＝EIRP − 自由空間損失（3 次元距離。同階の上下差 {HEIGHT_DIFF_M:.1f}m、スラブ越しは階高差＋{HEIGHT_DIFF_M:.1f}m）− 減衰（`wifi.loss`: RC 壁 {w['loss']['wall']:g}dB・LGS {w['loss']['partition']:g}dB・スラブ {w['loss']['slab']:g}dB、5.5GHz）。\n")
    a(_table(["経路"] + [f"EIRP {e}dBm" for e in (6, 14, 20)],
             [[p] + [f"{next(x for x in att if x['eirp'] == e and x['path'] == p)['rssi']:.1f}" for e in (6, 14, 20)] for p in dict.fromkeys(x["path"] for x in att)]))
    a("\n単位は dBm。RC 1 枚で約 25dB、同じ距離の同室との差は 25dB。\n")
    a("## 7 室ごとの妥当性チェック（上質 10 室・水回り 5 室）\n")
    a(_table(["階", "室", "区分", "主 AP", "RC", "LGS", "扉", "ガラス", "スラブ", "壁減衰 dB", "最小", "中央値", "上位10%", "判定"],
             [[c["floor"], c["room"], "上質" if c["cls"] == "premium" else "水回り", c["main_ap"], c["n_rc"], c["n_lgs"], c["n_door"], c["n_glass"], c["slab"], f"{c['loss_db']:.0f}",
               f"{c['min']:.1f}", f"{c['med']:.1f}", f"{c['p90']:.1f}", c["verdict"]] for c in chk]))
    a("\n目標: 上質＝最小 −55dBm 以上、水回り（Wi-Fi 静音帯）＝中央値 −70〜−65・上位 10% ≦ −62・最小 ≧ −75（LEGAL「Wi-Fi 水回りの受信強度」は要確認 Q11）。主 AP は室の中心で受信強度が最大の AP、RC/LGS 枚数はその AP から室の中心への線分が横切る数。\n")
    a("## 8 AI 管理モードの AP 停止状態の確認\n")
    a("`docs/lifeline_v66_rule_standard.md` の停止規則（v6.6 の表。標準はルール運用 AR の R1〜R3、R4 は将来オプションの AI 管理・高）で AP を止めた状態の Wi-Fi（稼働中の AP だけで計算）。使用中の上質室は最小 −55dBm 以上、水回りは最小 −90dBm 以上（既存 `test_quiet_rooms_suppressed` と同じ下限）で判定する。一般部の −67dBm 被覆率は表示のみ（合否なし）。\n")
    import lifeline_sim as LS
    a(_table(["規則", "対象 AP", "停止", "最小水準", "説明"],
             [[nm, "・".join(i[2:] for i in ids), _fmt_hours(wins), {1: "低", 2: "中", 3: "高"}[lm], ds] for nm, ids, wins, lm, ds in LS.AI_AP_RULES_V66]))
    a("")
    srows = []
    for s in states:
        qmin = min(v for _, v in s["quiet_used"])
        qall = min(v for _, v in s["quiet"])
        srows.append([s["label"], f"{len(s['stopped'])} 台（{'・'.join(i[2:] for i in s['stopped'])}）", len(s["active"]),
                      "、".join(f"{k.split(' ', 1)[1]} {v:.1f}" for k, v in s["premium"]), f"{qmin:.1f}" + ("" if len(s["quiet_used"]) == len(s["quiet"]) else f"（トイレ 2 室。5 室では {qall:.1f}）"),
                      f"{s['cover']['1F']:.3f}／{s['cover']['2F']:.3f}",
                      "適合" if s["premium_ok"] and s["quiet_ok"] else "要確認"])
    a(_table(["状態", "停止する AP", "稼働", "使用中の上質室の最小 dBm", "水回りの最小 dBm", "一般部の被覆（1F／2F）", "判定"], srows))
    a("\n夜・中／高は 1F の浴室・洗面・ランドリーの近くに稼働 AP がなく電波が届かない（−130dBm 台。0〜6 時は使わない時間帯）。そのため水回りの判定は使用中のトイレ 2 室（1F・2F）に限る。\n")
    a("\n昼・高（12〜16 時）は 2F が無人の時間帯の割り切り（2F 一般部の被覆が下がる）。夜・中／高は稼働 AP1-6（主寝室）・AP2-3（居室A）・AP2-5（シアター）の 3 台。\n")
    a("## 9 仮定と要確認\n")
    a("- カバー半径は自由空間の目安（家具・人体・ガラスの損失なし）。実際の範囲は壁・扉・家具で狭くなる。\n"
      "- RC 壁 25dB は ±5dB の誤差（竣工時に実測して AP の出力を合わせる）。\n"
      f"- Q7: `wifi.rack.poe_loads`・`services.CONTROL` の旧表記（AP 18・カメラ 4）が未修正（E-01 見出しは v6.6 で解消）。正は AP {n_ap}・カメラ {len(cams)}。\n"
      "- Q11: 水回りの受信強度（LEGAL）。現状の W1 で帯に入る水回りは 洗面・脱衣 の 1 室。\n"
      "- 本図は案で、図面セット（E-08・E-09 の追加は `build.py` とベースライン試験の更新を伴う）には入れていない。")
    return "\n".join(L) + "\n"


def write_outputs(root=None, tag="v66") -> dict:
    """入力は常にリポジトリの spec（v65 は history_v65 の凍結文脈）。root は出力先だけ。"""
    conf = TAGS[tag]
    fs = conf["files"]
    root = Path(root) if root else ROOT
    h = conf["house"]()
    d = root / "docs" / "network"
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for f in ("1F", "2F"):
        p = d / f"ap_plan_{fs}_{f}.png"
        random.seed(0)                       # ezdxf のハッチ描画は線の原点を乱数でずらす。PNG を決定的にするため固定
        render(ap_plan_sheet(h, f), p)
        out[f"png_{f}"] = p
    ap = [dict(id=r["id"], floor=r["floor"], x_mm=r["xy"][0], y_mm=r["xy"][1], eirp_dbm=r["eirp"], role=r["role"], room=r["room"], **{"class": r["cls"]}, kind=r["kind"],
               r55_m=_r(r["r55_m"], 2), r67_m=_r(r["r67_m"], 2), cable_m=_r(r["cable_m"], 1), via="|".join(r["via"]), ai_rule=r["ai_rule"]) for r in ap_rows(h)]
    _write_csv(d / f"ap_list_{fs}.csv", AP_COLS, ap)
    wc = [dict(floor=c["floor"], room=c["room"], **{"class": c["cls"]}, main_ap=c["main_ap"], rc=c["n_rc"], lgs=c["n_lgs"], door=c["n_door"], glass=c["n_glass"], stair=c["n_stair"],
               slab=c["slab"], wall_loss_db=_r(c["loss_db"], 1), min_dbm=_r(c["min"], 1), median_dbm=_r(c["med"], 1), p90_dbm=_r(c["p90"], 1), target=c["target"], verdict=c["verdict"])
          for c in wall_check(h)]
    _write_csv(d / f"ap_wall_check_{fs}.csv", WALL_COLS, wc)
    out["csv_ap"], out["csv_wall"] = d / f"ap_list_{fs}.csv", d / f"ap_wall_check_{fs}.csv"
    md = root / "docs" / conf["md"]
    md.write_text(build_md(h, tag), encoding="utf-8", newline="\n")
    out["md"] = md
    return out


def summary(h) -> str:
    rows = ap_rows(h)
    lines = [f"AP {len(rows)} 台（1F {sum(r['floor'] == '1F' for r in rows)}・2F {sum(r['floor'] == '2F' for r in rows)}）  カメラ {len(h.spec['security']['cameras'])} 台"]
    lines += [f"  {r['id']} {r['room']} EIRP {r['eirp']} r55 {r['r55_m']:.2f}m 配線 {r['cable_m']:.1f}m {r['ai_rule']}" for r in rows]
    for s in wifi_states(h):
        lines.append(f"{s['label']}: 停止 {len(s['stopped'])} 台  上質 " + "、".join(f"{k.split(' ', 1)[1]} {v:.1f}" for k, v in s["premium"]) + f"  使用中の水回り最小 {min(v for _, v in s['quiet_used']):.1f}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="docs/network/*・docs/network_ap_plan_{tag}.md を生成")
    ap.add_argument("--tag", choices=sorted(TAGS), default="v66", help="--tag v65|v66（既定 v66）")
    args = ap.parse_args(argv)
    if args.write:
        for k, p in write_outputs(ROOT, args.tag).items():
            print("wrote", p.relative_to(ROOT))
    else:
        print(summary(House(ROOT)))


if __name__ == "__main__":
    main()
