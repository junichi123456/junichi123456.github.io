"""v7.9 物干しパイプ 2 本で通路を確保・スロップシンクを乾燥機の横へ（v7.8 の L 字ランドリーの試算の続き）。

    python3 src/laundry_v79.py            # 要約（推奨案・C8・容量と乾燥機の割合・電力）
    python3 src/laundry_v79.py --write    # docs/laundry/v79_*.csv・docs/laundry_v79.md・docs/laundry_v79_*.png・render_log の stale_note_v79・ブリーフ 85 章・README
    python3 src/laundry_v79.py --brief    # ブリーフ 85 章の本文
    python3 src/laundry_v79.py --readme   # README の v7.9 段落

試算版: 本番の間取り（v6.9）・家具・図面は変えない。laundry_v78・hvac_v75〜v77 は書き換えず import して使う。
乱数なし・決定的。仮定値は spec.yaml の laundry_v79（欠けたキーは KeyError）。finance 未反映。
注意: laundry_v78.py の --write はブリーフの「## 84.」以降を置き換えるので、v7.9 の後に実行しない（85 章が消える）。
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import sys
from pathlib import Path

import yaml
from shapely.geometry import box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v76 as H76  # noqa: E402
import hvac_v77 as HV7  # noqa: E402
import laundry_v78 as L78  # noqa: E402
import lifeline_sim as LS  # noqa: E402

STALE_V79 = "v7.9 物干しパイプ 2 本・スロップシンクを乾燥機の横へ（v7.8 の L 字ランドリーの試算の続き）。本番の間取り（v6.9）・家具・図面は変えていない。図面・3D・CG・IFC は再生成していない"
OPTIONS = ("2A", "2C", "2N")
DRYERS = L78.DRYERS
SEASON_JP = L78.SEASON_JP

# 仕様との差異（md の 15 章に出す。実装中に見つけた判断をここに足す）
DEVIATIONS: list = [
    "電気代の正味は −88.38kWh/年 × 35 円/kWh＝−3,093 円/年（仕様書は丸めた −88.4kWh を掛けて −3,094 円/年）。差は丸めだけ（テストの許容 ±1 内）。",
    "4 章のシンク候補（SN2・SE・SW）の表は仕様書の記述をそのまま載せた。コードで検証したのは採用の SN1 だけ（C13・C14・C4・C5・C8）。",
    "2N の C4（収納前）は 700（干し物の帯の北端 y8,550 まで。基準 600 内）。仕様書に値の記載はない。",
    "C1・C3・C11・C12 は `L78.checks(p78view, \"B\", dryer)` の同 ID の行を流用した（仕様書が認める流用。パイプの案には依らない）。",
    "仕様書の「未確認事項」のうち、ピット WN 区画がシンクの排水口 (325,8800) の下に及ぶことは確かめていない（推定のまま。U5）。`L78._draw_plan` の上段への流用は想定どおり描けた（目視）。",
    "`HV7.env()` の外で `laundry_calc` を呼ぶと v7.6 条件になるため、割合の表と空調の再確認はすべて env の中で計算した。",
    "図の寸法・注記（CO-8・CO-9・PW1-LDY-05 など）は仕様書の指定に加え、重なりを避けて位置だけ調整した。",
]


# ------------------------------------------------------------------ パラメータ
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return copy.deepcopy(spec["laundry_v79"])


def p78view(q=None) -> dict:
    """L78 の関数に渡す用: L78.params() に v7.9 の値を重ねたもの。"""
    q = q or params()
    p = L78.params()
    p["items"]["storage"]["rect"] = list(q["storage"]["rect"])
    p["items"]["pipes"]["x"] = list(q["pipes"]["x"])
    p["items"]["pipes"]["z_from_ceiling"] = q["pipes"]["z_from_ceiling"]
    for opt, o in q["pipes"]["options"].items():
        p["items"]["pipes"][opt] = list(o["y"])
    p["flow_points"].update({k: list(v) for k, v in q["flow_points"].items()})
    return p


def _sink(q):
    return tuple(q["slop_sink"]["rect"])


def _dryer(q, dryer):
    return L78._dryer_rect(p78view(q), dryer)


# ------------------------------------------------------------------ 配置
def items(q, opt, dryer) -> list:
    p = p78view(q)
    it = p["items"]
    px0, px1 = q["pipes"]["x"]
    s = q["slop_sink"]
    rows = [
        dict(id="L-WM", name="洗濯機（12kg、防振架台 H100 込み）", rect=tuple(it["washer"]["rect"]), h=it["washer"]["h"], front=it["washer"]["front"], note="2F 廊下（北西）の真下"),
        dict(id="L-PAN", name="洗濯機パン 640×640", rect=tuple(it["washer"]["pan"]), h=0, front="", note="排水は CO-7（y7,900）へ。乾燥機のドレンもここへ（ホース ≦1m）"),
        dict(id="L-TD", name=f"衣類乾燥機（{dryer}）", rect=L78._dryer_rect(p, dryer), h=it["dryer"]["h"], front=it["dryer"]["front"],
             note="床置き（積まない）。排熱は室内へ。ドレンは洗濯機パンへ（南へ ≦1m）" if dryer == "L2a" else "床置き（積まない）。排気 y8,450・給気 y7,300（FL+900）で西壁 RC を貫通（参考・不採用）"),
        dict(id="L-SS", name="スロップシンク（乾燥機の北隣・床置き）", rect=_sink(q), h=s["h"], front=s["front"],
             note=f"W500×D450。壁付き混合水栓 FL+{s['faucet_z']:,}（給水・給湯）。器具トラップ（S）。排水口 {tuple(s['drain_xy'])}。品番未定"),
        dict(id="L-ST", name="収納（帯。扉なしの棚 5 段）", rect=tuple(q["storage"]["rect"]), h=q["storage"]["h"], front=q["storage"]["front"], note="W1,700×D400。北は UB 壁（外壁に面しない）。v7.8 の 2,250 から 550 短縮"),
        dict(id="L-CT", name="作業カウンター（シンクなし）", rect=tuple(q["counter"]["rect"]), h=q["counter"]["h"], front=q["counter"]["front"], note="W1,100×D450×H900。作業台のみ（畳み台）。x3,400 の壁に付ける"),
        dict(id="L-DK", name="掃除ロボットのドック（カウンター下・南端）", rect=tuple(q["dock"]["rect"]), h=q["dock"]["h"], front=q["dock"]["front"], note="給排水の分岐を残す（D1a）。排水 (3175,8775)→(3175,7900)・CO-9"),
        dict(id="L-CL", name="掃除用具置き（区画・床・扉なし）", rect=tuple(q["cleaning_corner"]["rect"]), h=None, front="", note="バケツ・モップ・ホース。障害物に数えない"),
    ]
    for i, y in enumerate(q["pipes"]["options"][opt]["y"]):
        rows.append(dict(id=f"L-HP{i + 1}", name=f"物干しパイプ {i + 1}/2（天井付け・取外し式、L{px1 - px0:,}）", rect=(px0, y, px1, y), h=None, front="", note=f"案 {opt}。FL+天井−{q['pipes']['z_from_ceiling']}"))
    return rows


def obstacles(q, dryer) -> list:
    p = p78view(q)
    it = p["items"]
    return [tuple(it["washer"]["rect"]), L78._dryer_rect(p, dryer), tuple(q["storage"]["rect"]), tuple(q["counter"]["rect"]), _sink(q)]


def garment_rects(q, opt) -> list:
    p = p78view(q)
    px0, px1 = q["pipes"]["x"]
    g = p["checks"]["garment_half"]
    return [(px0, y - g, px1, y + g) for y in q["pipes"]["options"][opt]["y"]]


def free_region(q, opt, dryer, loaded):
    p = p78view(q)
    obs = [box(*r) for r in obstacles(q, dryer)]
    if loaded:
        obs += [box(*r) for r in garment_rects(q, opt)]
    return L78.room_polygon(p).difference(unary_union(obs))


def pass_width(q, opt, dryer, loaded=True) -> int:
    p = p78view(q)
    F = free_region(q, opt, dryer, loaded)
    step = p["checks"]["step_mm"]
    lo, hi = 0, int(2400 // step)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if L78._same_component(L78._passable(F, mid * step), L78.E_PT, L78.W_PT):
            lo = mid
        else:
            hi = mid - 1
    return int(lo * step)


# ------------------------------------------------------------------ 容量と乾燥機の割合
def hang_capacity(q, share=None) -> dict:
    p = p78view(q)
    px0, px1 = q["pipes"]["x"]
    L = (px1 - px0) / 1000.0
    n = 2
    kgm = p["checks"]["kg_per_m"]
    hp = HV7.make_params({"laundry.dryer_share": share} if share is not None else {})
    am = HV7.laundry_amounts(hp, "L2a")
    return dict(capacity=n * L * kgm, n=n, L=L, kg_per_m=kgm, share=am["share"], kg_wash=am["kg_wash"], kg_dry=am["kg_dry"], kg_hang=am["kg_hang"],
                n_load=am["n_load"], t_run=am["t_run"], E_day=am["E_day"], n_int=am["n_int"])


def choose_share(q) -> float:
    ok = []
    margin = q["checks"]["hang_margin_kg"]
    for s in sorted(q["share_options"]):
        h = hang_capacity(q, s)
        if h["kg_hang"] <= h["capacity"] + 1e-9 and h["capacity"] - h["kg_hang"] >= margin - 1e-9:
            ok.append(s)
    return ok[0]


def s_min(q) -> float:
    h = hang_capacity(q, None)
    return 1.0 - h["capacity"] / h["kg_wash"]


# ------------------------------------------------------------------ C1〜C16
_C78CK: dict = {}


def _v78_rows(q, dryer) -> dict:
    if dryer not in _C78CK:
        _C78CK[dryer] = {r["id"]: r for r in L78.checks(p78view(q), "B", dryer)}
    return _C78CK[dryer]


def _poly_len(pts) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def checks(q, opt, dryer, share=None) -> list:
    p = p78view(q)
    ck = p["checks"]
    qc = q["checks"]
    it = p["items"]
    share = choose_share(q) if share is None else share
    rows = []

    def add(cid, val, crit, st, txt):
        rows.append(dict(id=cid, option=opt, dryer=dryer, value=val, criterion=crit, status=st, text=txt))

    def st(ok):
        return "ok" if ok else "ng"

    v78 = _v78_rows(q, dryer)
    d = L78._dryer_rect(p, dryer)
    wm = tuple(it["washer"]["rect"])
    sk = _sink(q)
    gar = garment_rects(q, opt)
    px0, px1 = q["pipes"]["x"]
    stor = tuple(q["storage"]["rect"])
    cnt = tuple(q["counter"]["rect"])
    # C1
    r = v78["C1"]
    add("C1", r["value"], r["criterion"], r["status"], r["text"])
    # C2
    xmax = max(wm[2], d[2])
    v2 = px0 - xmax
    add("C2", v2, f"機器前の通路 ≧ {ck['aisle_min']}", st(v2 >= ck["aisle_min"]), f"パイプ西端 x{px0:,} − 機器の東端 x{xmax:,.0f}")
    # C3
    r = v78["C3"]
    add("C3", r["value"], r["criterion"], r["status"], r["text"])
    # C4
    y_front = stor[1]
    dist = []
    for r_ in [d, wm, sk] + gar:
        if min(r_[2], stor[2]) - max(r_[0], stor[0]) > 0 and r_[3] <= y_front:
            dist.append(y_front - r_[3])
    v4 = min(dist)
    add("C4", v4, f"収納の前 ≧ {ck['storage_front_min']}", st(v4 >= ck["storage_front_min"]), "収納の前面 y9,250 から南の障害物（乾燥機・シンク・干し物）の北端まで（収納の x 範囲と重なるもの）")

    # C5・C6
    def front_dist(y0, y1):
        xs = [100.0]
        for r_ in [d, wm, sk, stor] + gar:
            if min(r_[3], y1) - max(r_[1], y0) > 0 and r_[2] <= cnt[0]:
                xs.append(r_[2])
        return cnt[0] - max(xs)
    v5 = front_dist(cnt[1], y_front)
    add("C5", v5, f"カウンターの前 ≧ {ck['counter_front_min']}", st(v5 >= ck["counter_front_min"]), "カウンター前面 x2,950 から西（y8,550〜9,250）の障害物（シンク・乾燥機・洗濯機・収納・干し物。なければ x100）まで")
    dk = tuple(q["dock"]["rect"])
    v6 = front_dist(dk[1], dk[3])
    add("C6", v6, f"ドックの前 ≧ {ck['dock_front_min']}", st(v6 >= ck["dock_front_min"]), "ドック前面 x2,950 から西（y8,550〜9,000）の障害物まで")
    # C7
    v7 = 5300 - px1
    add("C7", v7, f"東の扉まわり ≧ {ck['door_zone_min']}", st(v7 >= ck["door_zone_min"]), f"x5,300 − パイプ東端 x{px1:,}（R1・R2・R3 を結ぶ帯）")
    # C8
    v8 = pass_width(q, opt, dryer, True)
    v8e = pass_width(q, opt, dryer, False)
    if v8 >= qc["pass_target"]:
        st8, tx8 = "ok", "推奨幅（正面で通れる）"
    elif v8 >= ck["pass_ok"]:
        st8, tx8 = "ok", "正面で通れる"
    elif v8 >= ck["pass_side"]:
        st8, tx8 = "要確認", "横向きなら通れる（450〜600）"
    else:
        st8, tx8 = "ng", "干している間は奥へ通れない"
    add("C8", v8, f"通り抜け幅 ≧ {ck['pass_ok']}（推奨 ≧ {qc['pass_target']}）", st8, f"干している間: {tx8}（空のとき {v8e}）")
    # C9
    hc = hang_capacity(q, share)
    h25 = hang_capacity(q, 0.25)
    add("C9", hc["capacity"], f"容量 ≧ 室内干し（乾燥機 {share:.2f}）", "ok" if hc["kg_hang"] <= hc["capacity"] + 1e-9 else "要確認",
        f"{hc['n']}×{hc['L']:.1f}m×{hc['kg_per_m']}kg/m＝{hc['capacity']:.1f}kg。乾燥機の割合 {share:.2f} で室内干し {hc['kg_hang']:.1f}kg（余裕 {hc['capacity'] - hc['kg_hang']:.1f}）。"
        f"割合 0.25 なら {h25['kg_hang']:.0f}kg で不足 {h25['kg_hang'] - hc['capacity']:.1f}")
    # C10
    wy0, wy1 = ck["window"]["y"]
    nov = sum(1 for r_ in gar if min(r_[3], wy1) - max(r_[1], wy0) > 0)
    add("C10", nov, "干し物の帯が AW-14 の y 範囲と重なる（参考）", "ok" if nov == len(gar) else "要確認", "参考。AW-14 は FIX で通風なし")
    # C11・C12
    r = v78["C11"]
    add("C11", r["value"], r["criterion"], r["status"], r["text"])
    r = v78["C12"]
    add("C12", r["value"], r["criterion"], r["status"], r["text"])
    # C13
    v13_xs = [r_[0] for r_ in obstacles(q, dryer) + gar if r_[0] >= sk[2] and min(r_[3], sk[3]) - max(r_[1], sk[1]) > 0]
    v13 = min(v13_xs) - sk[2]
    add("C13", v13, f"シンクの前 ≧ {qc['sink_front_min']}", st(v13 >= qc["sink_front_min"]), "シンク前面 x550 から東（y8,550〜9,050）の最初の障害物の西端まで")
    # C14
    v14 = sk[1] - d[3]
    lo, hi = qc["sink_dryer_gap"]
    add("C14", v14, f"乾燥機との離れ {lo}〜{hi}", st(lo <= v14 <= hi), f"シンク南端 y{sk[1]:,} − 乾燥機北端 y{d[3]:,.0f}")
    # C15
    pts = [(r_[0], r_[1], r_[2], r_[3], r_[4]) for r_ in q["receptacles_move"] if r_[3] == "W"]
    dist15 = []
    for _id, x, y, _f, _z in pts:
        dist15.append(max(sk[1] - y, y - sk[3], 0))
    v15 = min(dist15)
    add("C15", v15, f"西壁コンセントとシンクの離れ ≧ {qc['outlet_sink_min']}", st(v15 >= qc["outlet_sink_min"]), "x=100 の W 面コンセント（PW1-LDY-05・PD1-07）とシンクの y 範囲 [8,550, 9,050] との最小距離")
    # C16
    v16 = _poly_len(q["drain"]["slop"])
    add("C16", v16, "スロップシンクの排水の枝管（参考）", "ok", "排水口 (325,8800)→(460,8800)→(460,7900)。CO-8 新設提案（上流端）。CO-7 は途中になる")
    return rows


def decide_option(q, dryer) -> dict:
    p = p78view(q)
    ok = p["checks"]["pass_ok"]
    info = {}
    for opt in OPTIONS:
        gap = q["pipes"]["options"][opt]["y"][1] - q["pipes"]["options"][opt]["y"][0]
        info[opt] = dict(c8=pass_width(q, opt, dryer, True), c8e=pass_width(q, opt, dryer, False), gap=gap)
    cand = [o for o in OPTIONS if info[o]["c8"] >= ok]
    best = sorted(cand, key=lambda o: (-info[o]["c8"], -info[o]["gap"], o))[0] if cand else sorted(OPTIONS, key=lambda o: (-info[o]["c8"], o))[0]
    return dict(option=best, info=info)


# ------------------------------------------------------------------ 動線
FLOW_SEGS = list(L78.FLOW_SEGS) + [("乾燥機→スロップシンク", "dryer", "slop"), ("R1→スロップシンク", "R1", "slop")]


def flow(q, opt, dryer) -> list:
    p = p78view(q)
    step = 50
    pts = p["flow_points"]
    rows = []
    cache = {}
    for loaded in (False, True):
        F = free_region(q, opt, dryer, loaded)
        xs, ys, inside = L78._grid_region(F, step, p["checks"]["pass_side"])
        for name, a, b in FLOW_SEGS:
            sa = L78._snap(xs, ys, inside, pts[a])
            sb = L78._snap(xs, ys, inside, pts[b])
            dmm = None
            if sa is not None and sb is not None:
                if sa not in cache.get(loaded, {}):
                    cache.setdefault(loaded, {})[sa] = L78._bfs(inside, sa)
                dd = cache[loaded][sa].get(sb)
                if dd is not None:
                    dmm = dd * step
            rows.append(dict(segment=name, option=opt, loaded=loaded, dist=dmm))
    return rows


def _fd(rows, seg, loaded):
    return [r for r in rows if r["segment"] == seg and r["loaded"] == loaded][0]["dist"]


def options_table(q, dryer, flows=None) -> list:
    p = p78view(q)
    wy0, wy1 = p["checks"]["window"]["y"]
    dec = decide_option(q, dryer)
    out = []
    for opt in OPTIONS:
        ys = q["pipes"]["options"][opt]["y"]
        gar = garment_rects(q, opt)
        y0, y1 = min(g[1] for g in gar), max(g[3] for g in gar)
        ov = sum(max(0, min(g[3], wy1) - max(g[1], wy0)) for g in gar)
        fl = (flows or {}).get(opt) or flow(q, opt, dryer)
        info = dec["info"][opt]
        out.append(dict(option=opt, y=ys, gap=ys[1] - ys[0], band=(y0, y1), c8=info["c8"], c8e=info["c8e"], cap=hang_capacity(q, None)["capacity"],
                        gap_s=y0 - 7200, gap_n=8550 - y1, win_overlap=ov, r1_dryer=_fd(fl, "R1→乾燥機", True), pipes_counter=_fd(fl, "物干し→カウンター", True),
                        pick="推奨" if opt == dec["option"] else "不採用", note=q["pipes"]["options"][opt]["note"]))
    return out


# ------------------------------------------------------------------ 湿気・電力・空調
def share_rows(q) -> list:
    rec = L78.v77_recommended()["rec"]
    sm = s_min(q)
    pick = choose_share(q)
    vals = list(q["share_options"]) + [sm]
    out = []
    with HV7.env():
        c = L78.ctx78(rec, True)
        base = None
        for s in vals:
            hp = HV7.make_params({"laundry.dryer_share": s})
            lc = HV7.laundry_calc(hp, "L2a", c, "B")
            R = lc["rooms"]
            cap = hang_capacity(q, s)["capacity"]
            kwh_dh = sum(R[x]["kwh_dh"] for x in HV7.SEASONS)
            e_year = lc["E_day"] * 365
            flags = [R[x]["flag"] for x in HV7.SEASONS if R[x]["flag"]]
            row = dict(share=s, is_smin=(s == sm), kg_dry=lc["kg_dry"], n_load=lc["n_load"], t_run=lc["t_run"], kg_hang=lc["kg_hang"], cap_diff=cap - lc["kg_hang"], E_day=lc["E_day"],
                       e_year=e_year, kwh_dh=kwh_dh, flag="／".join(flags), pick=("採用" if abs(s - pick) < 1e-9 and not s == sm else ""))
            for x in HV7.SEASONS:
                row[f"T_L_{x}"] = R[x]["T_L"]
                row[f"T_run_{x}"] = R[x]["T_run"]
                row[f"L_{x}"] = R[x]["L_day"]
                row[f"rh_{x}"] = R[x]["rh_noDH"]
                row[f"kwh_{x}"] = R[x]["kwh_dh"]
            out.append(row)
            if abs(s - 0.25) < 1e-9:
                base = row
    for r in out:
        r["d_kwh"] = (r["e_year"] + r["kwh_dh"]) - (base["e_year"] + base["kwh_dh"])
        r["d_yen"] = r["d_kwh"] * LS.PRICES["kwh_yen"]
        r["d_e"] = r["e_year"] - base["e_year"]
        r["d_dh"] = r["kwh_dh"] - base["kwh_dh"]
    return out


def hvac_same(D=None) -> dict:
    rec = L78.v77_recommended()["rec"]
    with HV7.env():
        r = L78.hvac_row(rec, True, "v77")
    ref = None
    for x in csv.DictReader(open(ROOT / "docs" / "laundry" / "v78_hvac.csv", encoding="utf-8")):
        if x["条件"] == "v77" and x["ケース"] == rec and x["合併"] == "あり":
            ref = x
    return dict(T_w=r["T_w"], T_s=r["T_s"], ref_w=float(ref["冬 ℃"]), ref_s=float(ref["夏 ℃"]), measures=r["measures"], t_lo=r["t_lo"], t_hi=r["t_hi"], ok_w=r["ok_w"], ok_s=r["ok_s"],
                area=r["area"], vol=r["vol"], H_w=r["H_w"], q_L=r["q_L"])


def v78_moisture_ref() -> dict:
    rec = L78.v77_recommended()["rec"]
    d = {}
    for r in csv.DictReader(open(ROOT / "docs" / "laundry" / "v78_moisture.csv", encoding="utf-8")):
        if r["条件"] == "v77" and r["ケース"] == rec and r["乾燥機"] == "L2a" and r["合併"] == "あり":
            d[r["季節"]] = r
    return d


# ------------------------------------------------------------------ 費用
def costs(q) -> dict:
    dc = H76.params()["door_costs"]
    c78 = L78.params()["costs"]
    c = q["costs"]
    items_ = [
        ("LGS D-45 撤去（3.3m）", -dc["lgs_per_m"] * 3.3, "door_costs.lgs_per_m"),
        ("木製片開き戸 W800 の撤去", -dc["wood_door"], "door_costs.wood_door"),
        ("収納（帯）の棚 1.70m", dc["rack_per_m"] * 1.7, "rack_per_m"),
        ("物干しパイプ（v6.9 と同じ 2 本）", 0.0, "v7.8 の「1 本追加 +2」がなくなる"),
        ("スロップシンクの移設（カウンター組込み → 床置き単体・壁付き混合水栓）", c["slop_move"], "costs.slop_move"),
        ("スロップシンクの排水（1,035mm・スリーブ・CO-8）", c["slop_drain"], "costs.slop_drain"),
        ("給水・給湯の付け替え（HD-1 から、ドックへの給水分岐を含む）", c["supply_move"], "costs.supply_move"),
        ("ドックの給排水の分岐（(3175,8775)→(3175,7900)・CO-9）", c["dock_stub"], "costs.dock_stub（v7.8 の sink_drain_ext と同額）"),
        ("コンセント移設 ×4", c78["outlet_move"] * 4, "laundry_v78.costs.outlet_move 1.5"),
    ]
    total = sum(v for _, v, _ in items_)
    t78 = L78.costs(L78.params())["total"]
    return dict(items=items_, total=total, v78=t78, diff=total - t78)


def utilities_rows(q) -> list:
    sup = q["supply"]
    n = abs(sup["from_xy"][0] - sup["to_xy"][0]) + abs(sup["from_xy"][1] - sup["to_xy"][1])
    return [
        ["排水", "スロップシンクの排水", "R-SK 組込み（本番の家具）", "カウンター組込み (3175,9300)→(3175,7900)・CO-8（提案）", "器具トラップ→スリーブ (325,8800)→ピット WN (460,8800)→(460,7900)。枝管の上流に 1,035mm・CO-8（提案）", "最短。洗濯機パン（CO-7）と同じ枝管 y7,900 に集める"],
        ["排水", "CO-7 (460,7900)", "洗濯機パンの枝管", "同じ", "残す（枝管の途中になる）", "上流端は CO-8 へ"],
        ["排水", "ドックの排水", "R-DK（本番の家具。流しなし）", "シンクと共用（(3175,9300) の枝管）", "(3175,8775)→(3175,7900)（875mm）・CO-9（提案）", "v7.8 の枝管を短くして置き換える"],
        ["排水", "スラブ貫通スリーブ", "—", "1", f"{q['drain']['sleeves_new']}（スロップシンク・ドック）", ""],
        ["排水", "床排水", "なし", "なし", "設けない", "洗濯機パンが漏水受け。ピット上の床排水は封水切れ・臭気の心配（U5）"],
        ["給水・給湯", "スロップシンクの給水・給湯", "R-SK へ", "R-SK（カウンター）へ", f"HD-1 {tuple(sup['from_xy'])} からピット内で {tuple(sup['to_xy'])} へ（各約 {n / 1000:.1f}m）。床から立ち上げ、シンク背面の配管カバー内で水栓へ", "RC 外壁は斫らない"],
        ["給水・給湯", "ドックへの給水", "—", "シンクと共用", "ピット内でスロップシンクの給水から分岐（給水のみ）", "D1a"],
        ["電気", "コンセント数（一般）", "180", "180", "180", "数は変えない"],
        ["電気", "PW1-LDY-04（アイロン）", "(3100,8550,N,z1100)", "(3400,9150,E,z1100)", "(3400,9150,E,z1100)", "カウンター上"],
        ["電気", "PW1-LDY-05", "(950,8550,N,z1100)", "(100,8900,W,z1100)（シンクの真上で不可）", "(100,9400,W,z1100)", "掃除用具置きの上。シンクから 350"],
        ["電気", "PD1-07（乾燥機）", "(650,7200,S,z1300)", "(100,8200,W,z1300)", "(100,8200,W,z1300)", ""],
        ["電気", "PD1-08（ドック）", "(3725,7200,S,z250)", "(3400,8775,E,z250)", "(3400,8775,E,z250)", ""],
        ["電気", "スロップシンクの電源", "—", "—", "不要（給湯は HD-1。電気温水器は使わない）", "【B3】"],
    ]


# ------------------------------------------------------------------ 差分
def _sg(x, nd=0) -> str:
    """符号つき（−は U+2212。0 は "0"）。"""
    v = round(float(x), nd)
    if v == 0:
        return "0"
    s = f"{abs(v):,.{nd}f}"
    return ("+" if v > 0 else "\u2212") + s


def diff_rows(D) -> list:
    q = D["q"]
    dry = D["dryer"]
    p78 = L78.params()
    c8 = {r["id"]: r for r in L78.checks(p78, "B", dry)}
    f8 = {(r["segment"], r["loaded"]): r["dist"] for r in L78.flow(p78, "B", dry)}
    c9 = {r["id"]: r for r in D["checks"][("2A", dry)]}
    f9 = {(r["segment"], r["loaded"]): r["dist"] for r in D["flow"]["2A"]}
    mo8 = {}
    for r in csv.DictReader(open(ROOT / "docs" / "laundry" / "v78_moisture.csv", encoding="utf-8")):
        if r["条件"] == "v77" and r["ケース"] == D["rec"]["rec"] and r["乾燥機"] == "L2a" and r["合併"] == "あり":
            mo8[r["季節"]] = r
    sh = {r["share"]: r for r in D["share"]}
    s25, s60 = sh[0.25], sh[D["share_pick"]]
    g = D["geom"]
    sun9 = {x["alt"]: x["overlap"] for x in D["sun"]}
    sun8 = {x["alt"]: x["overlap"] for x in L78.sun_reach(p78)}
    hv = D["hvac"]
    n = lambda v: f"{v:,.0f}"
    R = []

    def add(kind, name, a, b, diff="", unit="", note=""):
        R.append([kind, name, a, b, diff, unit, note])
    add("面積", "ランドリー（L 字）", f"{g['area_total']:.2f}", f"{g['area_total']:.2f}", "0", "m²")
    add("物干し", "本数・長さ合計", "3・7.2m", "2・4.8m", "−1・−2.4m", "")
    add("通路", "C8 満載", f"{n(c8['C8']['value'])}（{c8['C8']['status']}）", f"{n(c9['C8']['value'])}（{c9['C8']['status']}）", _sg(c9['C8']['value'] - c8['C8']['value']), "mm")
    add("通路", "C8 空", n(L78.pass_width(p78, "B", dry, False)), n(pass_width(q, "2A", dry, False)), _sg(pass_width(q, '2A', dry, False) - L78.pass_width(p78, 'B', dry, False)), "mm")
    add("通路", "C2／C4／C7", f"{n(c8['C2']['value'])}／{n(c8['C4']['value'])}／{n(c8['C7']['value'])}", f"{n(c9['C2']['value'])}／{n(c9['C4']['value'])}／{n(c9['C7']['value'])}", "0", "mm")
    add("通路", "C5／C6", f"{n(c8['C5']['value'])}／{n(c8['C6']['value'])}", f"{n(c9['C5']['value'])}／{n(c9['C6']['value'])}", _sg(c9['C5']['value'] - c8['C5']['value']), "mm", "シンクが西壁に立つ")
    add("流れ", "R2・R3→乾燥機（満載）", n(f8[("R2（廊下（北））→乾燥機", True)]), n(f9[("R2（廊下（北））→乾燥機", True)]), _sg(f9[('R2（廊下（北））→乾燥機', True)] - f8[('R2（廊下（北））→乾燥機', True)]), "mm")
    add("流れ", "カウンター→収納", n(f8[("カウンター→収納", True)]), n(f9[("カウンター→収納", True)]), _sg(f9[('カウンター→収納', True)] - f8[('カウンター→収納', True)]), "mm", "収納の中心が x1,500 へ")
    add("容量", "C9", f"{c8['C9']['value']:.1f}", f"{c9['C9']['value']:.1f}", _sg(c9['C9']['value'] - c8['C9']['value'], 1), "kg")
    add("乾燥機", "割合・回数・運転", f"0.25・{s25['n_load']}回・{s25['t_run']:.1f}h", f"{s60['share']:.2f}・{s60['n_load']}回・{s60['t_run']:.1f}h", "")
    add("室内干し", "kg/洗濯日", f"{s25['kg_hang']:.1f}", f"{s60['kg_hang']:.1f}", _sg(s60['kg_hang'] - s25['kg_hang'], 1), "kg")
    add("日照", "干し物と重なる高さ（10°/20°）", f"{sun8[10]:.0f}／{sun8[20]:.0f}", f"{sun9[10]:.0f}／{sun9[20]:.0f}", "0", "mm")
    add("日照", "窓の y 範囲と重なる帯", f"{c8['C10']['value']} 本", f"{c9['C10']['value']} 本", _sg(c9['C10']['value'] - c8['C10']['value']), "本")
    add("湿気", "除湿機 L/洗濯日（冬/中間/夏）", "／".join(mo8[s]["除湿機 L/洗濯日"] for s in ("冬", "中間", "夏")), "／".join(f"{s60[f'L_{x}']:.2f}" for x in HV7.SEASONS), "", "L")
    add("湿気", "除湿機なしの RH %（冬/中間/夏）", "／".join(mo8[s]["除湿機なしの RH %"] for s in ("冬", "中間", "夏")), "／".join(f"{s60[f'rh_{x}']:.1f}" for x in HV7.SEASONS), "", "%")
    add("電力", "除湿機 kWh/年", f"{s25['kwh_dh']:.1f}", f"{s60['kwh_dh']:.1f}", _sg(s60['d_dh'], 1), "kWh/年")
    add("電力", "洗濯・乾燥 kWh/年（E_day×365）", f"{s25['e_year']:.1f}", f"{s60['e_year']:.1f}", _sg(s60['d_e'], 1), "kWh/年")
    add("電力", "正味", "—", "—", f"{_sg(s60['d_kwh'], 1)}kWh/年・{_sg(s60['d_yen'])} 円/年", "", f"{LS.PRICES['kwh_yen']} 円/kWh")
    add("室温", "ランドリー冬／夏（S2・v7.7 条件）", f"{hv['ref_w']:.2f}／{hv['ref_s']:.2f}", f"{hv['T_w']:.2f}／{hv['T_s']:.2f}", "0", "℃", "室は変わらない")
    add("室温", "乾燥機運転中（冬／夏）", f"{mo8['冬']['T_run ℃']}／{mo8['夏']['T_run ℃']}（夏の上限超）", f"{s60['T_run_winter']:.2f}／{s60['T_run_summer']:.2f}" + ("（夏の上限超）" if s60["T_run_summer"] > hv["t_hi"] else ""),
        _sg(s60['T_run_summer'] - float(mo8['夏']['T_run ℃']), 2), "℃")
    add("室温", "運転中の上昇 T_run−T_L", mo8["夏"]["T_run−T_L K"], f"{s60['T_run_summer'] - s60['T_L_summer']:.2f}", _sg((s60['T_run_summer'] - s60['T_L_summer']) - float(mo8['夏']['T_run−T_L K']), 2), "K")
    ms = hv["measures"]
    mtxt = "・".join(f"{m['measure']} {m['need_kw']:.3f}kW・{m['kwh']:.1f}kWh/年" for m in ms) or "なし"
    add("補助暖房", "ランドリー", mtxt, mtxt, "0", "")
    add("収納", "棚の長さ・棚面積", "2.25m・4.50m²", "1.70m・3.40m²", "−0.55m・−1.10m²", "")
    add("給排水", "流し", "カウンター組込み (3175,9300)", "床置き単体 (325,8800)", "", "")
    add("給排水", "新設 CO", "CO-8（3175 系）", "CO-8 (460,8800)・CO-9 (3175,8775)", "+1", "")
    add("電気", "コンセント数・移設", "180・4 か所", "180・4 か所（LDY-05 の位置だけ変更）", "0", "")
    add("費用", "合計（v6.9 比、参考）", _sg(D['costs']['v78'], 2), _sg(D['costs']['total'], 2), _sg(D['costs']['diff'], 2), "万円")
    return R


# ------------------------------------------------------------------ 収集
def collect() -> dict:
    L78._C78.clear()
    _C78CK.clear()
    q = params()
    p = p78view(q)
    rec = L78.v77_recommended()
    dryer = L78.chosen_dryer()
    D = dict(q=q, p78=p, geom=L78.geometry(L78.params()), dryer=dryer, rec=rec)
    D["items"] = {(o, d): items(q, o, d) for o in OPTIONS for d in DRYERS}
    D["share_pick"] = choose_share(q)
    D["s_min"] = s_min(q)
    D["checks"] = {}
    for o, d in (("2A", "L2a"), ("2A", "L2b"), ("2C", "L2a"), ("2N", "L2a")):
        D["checks"][(o, d)] = checks(q, o, d, D["share_pick"])
    D["decision"] = decide_option(q, dryer)
    D["flow"] = {o: flow(q, o, dryer) for o in OPTIONS}
    D["options"] = options_table(q, dryer, D["flow"])
    D["share"] = share_rows(q)
    D["hvac"] = hvac_same()
    D["sun"] = L78.sun_reach(p)
    D["costs"] = costs(q)
    D["utilities"] = utilities_rows(q)
    D["cap"] = hang_capacity(q, None)
    D["diff"] = diff_rows(D)
    return D


# ------------------------------------------------------------------ CSV
def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def _v(x):
    return f"{x:,.1f}" if isinstance(x, float) and not float(x).is_integer() else f"{x:,.0f}"


def csv_tables(D) -> dict:
    q, dry = D["q"], D["dryer"]
    T = {}
    T["v79_options"] = (["案", "パイプ y", "間隔 mm", "干し物の帯 (y0〜y1)", "C8 満載 mm", "C8 空 mm", "容量 kg", "南壁 y7,200 との隙間", "北壁 y8,550 との隙間", "AW-14 の y 範囲との重なり mm",
                         "R1→乾燥機（満載）mm", "物干し→カウンター（満載）mm", "採否", "備考"],
                        [[o["option"], f"{o['y'][0]:,}・{o['y'][1]:,}", o["gap"], f"{o['band'][0]:,}〜{o['band'][1]:,}", o["c8"], o["c8e"], f"{o['cap']:.1f}", o["gap_s"], o["gap_n"], o["win_overlap"],
                          o["r1_dryer"], o["pipes_counter"], o["pick"], o["note"]] for o in D["options"]])
    rows = []
    for (o, d), its in D["items"].items():
        if (o, d) not in (("2A", "L2a"), ("2A", "L2b"), ("2C", "L2a"), ("2N", "L2a")):
            continue
        for it in its:
            rows.append([o, d, it["id"], it["name"], str(tuple(it["rect"])), "" if it["h"] is None else it["h"], it["front"], it["note"]])
    T["v79_items"] = (["案", "乾燥機", "ID", "名称", "矩形 (x0,y0,x1,y1)", "H mm", "前面", "備考"], rows)
    rows = []
    rec = D["decision"]["option"]
    for (o, d), cs in D["checks"].items():
        for c in cs:
            rows.append([c["id"], o, d, _v(c["value"]), c["criterion"], c["status"], c["text"], "推奨" if (o == rec and d == dry) else ""])
    T["v79_checks"] = (["ID", "案", "乾燥機", "値", "基準", "判定", "説明", "推奨"], rows)
    rows = []
    for o in OPTIONS:
        for r in D["flow"][o]:
            rows.append([r["segment"], o, "満載" if r["loaded"] else "空", "" if r["dist"] is None else r["dist"]])
    T["v79_flow"] = (["区間", "案", "状態", "距離 mm"], rows)
    rows = []
    for r in D["share"]:
        rows.append([f"{r['share']:.2f}" + ("（s_min）" if r["is_smin"] else ""), f"{r['kg_dry']:.1f}", r["n_load"], f"{r['t_run']:.1f}", f"{r['kg_hang']:.1f}", f"{r['cap_diff']:.1f}", f"{r['E_day']:.3f}", f"{r['e_year']:.1f}",
                     *[f"{r[f'T_L_{x}']:.2f}" for x in HV7.SEASONS], *[f"{r[f'T_run_{x}']:.2f}" for x in HV7.SEASONS],
                     *[f"{r[f'L_{x}']:.2f}" for x in HV7.SEASONS], *[f"{r[f'rh_{x}']:.1f}" for x in HV7.SEASONS], f"{r['kwh_dh']:.1f}", r["flag"],
                     _sg(r["d_kwh"], 1), _sg(r["d_yen"]), r["pick"]])
    T["v79_share"] = (["乾燥機の割合", "乾燥機 kg", "回数/洗濯日", "運転 h", "室内干し kg", "容量−室内干し kg", "E_day kWh", "洗濯・乾燥 kWh/年",
                       "T_L 冬 ℃", "T_L 中間 ℃", "T_L 夏 ℃", "T_run 冬 ℃", "T_run 中間 ℃", "T_run 夏 ℃", "除湿機 L/洗濯日 冬", "除湿機 L/洗濯日 中間", "除湿機 L/洗濯日 夏",
                       "RH なし % 冬", "RH なし % 中間", "RH なし % 夏", "除湿機 kWh/年", "運転中の判定", "0.25 との正味差 kWh/年", "同 円/年", "採否"], rows)
    T["v79_utilities"] = (["区分", "項目", "v6.9（本番）", "v7.8", "v7.9", "理由"], D["utilities"])
    T["v79_diff"] = (["区分", "指標", "v7.8（案 B）", "v7.9（2A）", "差", "単位", "備考"], D["diff"])
    c = D["costs"]
    rows = [[n, f"{v:+.2f}", b] for n, v, b in c["items"]]
    rows += [["合計（v7.9）", f"{c['total']:+.2f}", ""], ["（参考）v7.8 の合計", f"{c['v78']:+.2f}", "L78.costs"], ["差（v7.9 − v7.8）", f"{c['diff']:+.2f}", ""]]
    sh = [r for r in D["share"] if abs(r["share"] - D["share_pick"]) < 1e-9 and not r["is_smin"]][0]
    rows.append(["（参考）電気代", f"{sh['d_yen']:,.0f} 円/年", f"正味 {sh['d_kwh']:.1f}kWh/年 × {LS.PRICES['kwh_yen']:.0f} 円"])
    T["v79_costs"] = (["項目", "万円", "根拠"], rows)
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
    return L78._plt()


def _draw_plan79(ax, q, D, opt, dryer, title, full=True):
    from matplotlib.patches import Rectangle, Polygon
    ax.set_title(title, fontsize=12 if full else 10, loc="left")
    ax.set_xlim(-420, 6000)
    ax.set_ylim(6650, 10050)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    fs = 8 if full else 6.5
    ax.add_patch(Rectangle((0, 7100), 100, 2650, fc="#bbbbbb", ec="none"))
    ax.add_patch(Rectangle((5300, 7100), 100, 1550, fc="#bbbbbb", ec="none"))
    ax.add_patch(Rectangle((0, 7100), 5400, 100, fc="#bbbbbb", ec="none"))
    ax.add_patch(Rectangle((100, 9650), 3350, 100, fc="#888888", ec="none"))
    ax.add_patch(Polygon([(100, 7200), (5300, 7200), (5300, 8550), (3400, 8550), (3400, 9650), (100, 9650)], closed=True, fc="#f4f8ff", ec="#444444", lw=0.8))
    ax.plot([100, 3400], [8600, 8600], color="#cc0000", ls="--", lw=1.0, alpha=0.5)
    ax.plot([3400, 5300], [8600, 8600], color="#555555", lw=1.2)
    ax.plot([3450, 3450], [8650, 9650], color="#555555", lw=1.2)
    ax.plot([4200, 5000], [8600, 8600], color="#dd0000", lw=3.5)
    ax.plot([5350, 5350], [7300, 8200], color="#dd0000", lw=3.5)
    ax.plot([4300, 5200], [7150, 7150], color="#dd0000", lw=3.5)
    ax.text(4600, 8680, "R1", color="#dd0000", ha="center", fontsize=9)
    ax.text(5440, 7750, "R2", color="#dd0000", ha="left", fontsize=9, va="center")
    ax.text(4750, 7085, "R3", color="#dd0000", ha="center", fontsize=9, va="top")
    ax.plot([60, 60], [7425, 8325], color="#2255aa", lw=1.4)
    ax.plot([85, 85], [7425, 8325], color="#2255aa", lw=1.4)
    ax.text(-30, 7875, "AW-14", rotation=90, fontsize=7, color="#2255aa", va="center", ha="right")

    def dim(x0, y0, x1, y1, txt, tx, ty, c="#444444", f=fs, rot=0):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="<->", color=c, lw=0.8))
        if txt:
            ax.text(tx, ty, txt, fontsize=f, ha="center", va="center", color=c, rotation=rot, bbox=dict(fc="white", ec="none", pad=0.6, alpha=0.9))

    its = {i["id"]: i for i in D["items"][(opt, dryer)]}

    def rect(i, fc, ec, lbl, rot=0, ls="-", lw=1.0, f=None):
        r = its[i]["rect"]
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc=fc, ec=ec, ls=ls, lw=lw))
        if lbl:
            ax.text((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, lbl, ha="center", va="center", fontsize=f or (7.5 if full else 6), rotation=rot)
    rect("L-WM", "#e2e2e2", "#333333", "洗濯機", 90)
    rect("L-TD", "#e2e2e2", "#333333", "乾燥機", 90)
    rect("L-SS", "#bfe3f5", "#1b6a9a", "スロップ\nシンク", 90)
    rect("L-ST", "#e2e2e2", "#333333", "収納（棚 5 段）")
    rect("L-CT", "#e2e2e2", "#333333", "作業\nカウンター", 90)
    rect("L-DK", "#ffe9b0", "#aa7700", "ドック", 90, lw=0.8)
    rect("L-CL", "none", "#777777", "掃除用具\n置き" if full else "", 0, ls="--", lw=0.9)
    sx, sy = q["slop_sink"]["drain_xy"]
    ax.plot([sx], [sy], marker="o", ms=4, color="#1b6a9a")
    ax.plot([q["dock"]["stub_xy"][0]], [q["dock"]["stub_xy"][1]], marker="o", ms=3, color="#aa7700")
    other = "L2b" if dryer == "L2a" else "L2a"
    ro = L78._dryer_rect(D["p78"], other)
    ax.add_patch(Rectangle((ro[0], ro[1]), ro[2] - ro[0], ro[3] - ro[1], fc="none", ec="#333333", ls=":", lw=1.2))
    for r in garment_rects(q, opt):
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#7ad08a", ec="none", alpha=0.35))
    ys = q["pipes"]["options"][opt]["y"]
    for y in ys:
        ax.plot(q["pipes"]["x"], [y, y], color="#1f8a3a", lw=2.2)
    ax.text(4160, (ys[0] + ys[1]) / 2 - 60, f"物干しパイプ ×2\nL2,400・間隔 {ys[1] - ys[0]}", ha="left", va="center", fontsize=fs, color="#1f8a3a")
    rows = {r["id"]: r for r in D["checks"][(opt, dryer)]} if (opt, dryer) in D["checks"] else {r["id"]: r for r in D["checks"][(opt, "L2a")]}
    c8 = rows["C8"]["value"]
    y_top = 8550
    y_lo = y_top - c8 if opt != "2N" else 7850 - 0
    if opt == "2N":
        y_lo, y_top = 7200 + 0, 7200 + c8
        ax.text(4680, 7200 + c8 / 2, f"通り抜け {c8:,.0f}", fontsize=fs, color="#cc0000", ha="left", va="center")
        dim(4600, y_lo, 4600, y_top, "", 0, 0, c="#cc0000")
    else:
        dim(4600, y_lo, 4600, y_top, "", 0, 0, c="#cc0000")
        ax.text(4680, (y_lo + y_top) / 2, f"通り抜け {c8:,.0f}", fontsize=fs, color="#cc0000", ha="left", va="center")
    if full:
        dim(100, 6740, 5300, 6740, "5,200", 2700, 6740)
        dim(5700, 7200, 5700, 8550, "1,350", 5700, 7875, rot=90)
        dim(-250, 7200, -250, 9650, "2,450（西壁）", -250, 8425, rot=90)
        dim(100, 9880, 3400, 9880, "3,300", 1750, 9880)
        dim(3650, 8550, 3650, 9650, "1,100", 3650, 9100, rot=90)
        dim(750, 6900, 1750, 6900, f"機器前 {rows['C2']['value']:,.0f}", 1250, 6900)
        dim(4150, 6900, 5300, 6900, f"扉帯 {rows['C7']['value']:,.0f}", 4725, 6900)
        dim(1050, 9250, 1050, 9250 - rows["C4"]["value"], f"収納前 {rows['C4']['value']:,.0f}", 1050, 9250 - rows["C4"]["value"] / 2)
        dim(550, 9000, 2950, 9000, f"シンク前 {rows['C13']['value']:,.0f}", 1750, 9000)
        ax.text(1250, 8440, f"乾燥機との隙間 {rows['C14']['value']:,.0f}", fontsize=7, color="#1b6a9a", ha="left", va="top")
        ax.text(800, 7490, "洗濯機 650×600\n乾燥機 650×600", fontsize=6.5, ha="left", va="center")
        ax.text(100, 10010, "シンク 450×500・収納 1,700×400・カウンター 450×1,100・ドック 450×450", fontsize=6.5, ha="left", va="center")
        ax.text(700, 8260, f"乾燥機 実線: {dryer}（採用）\n点線: {other}（不採用）", fontsize=6.5, va="center", ha="left")
        ax.text(560, 8700, "CO-8（提案）\n(460,8800)", fontsize=6.5, color="#1b6a9a", ha="left", va="center")
        ax.text(3500, 8775, "CO-9（提案）\n(3175,8775)", fontsize=6.5, color="#aa7700", ha="left", va="center")
        ax.plot([100], [9400], marker="s", ms=4, color="#555555")
        ax.text(2400, 9800, "PW1-LDY-05 → (100,9400,W)　乾燥機の北隣・シンクから 350", fontsize=6.5, color="#555555", ha="left", va="center")


def graph_plan(D, path: Path):
    plt, G = _plt()
    q = D["q"]
    dry = D["dryer"]
    fig, axs = plt.subplots(2, 1, figsize=(11, 11.5), facecolor="white")
    p78 = L78.params()
    D78 = dict(items={("B", dry): L78.items(p78, "B", dry)}, checks={("B", dry): L78.checks(p78, "B", dry)})
    c78 = {r["id"]: r for r in D78["checks"][("B", dry)]}
    L78._draw_plan(axs[0], p78, D78, "B", dry, f"v7.8 案 B（参考）：物干し 3 本・通り抜け {c78['C8']['value']:,.0f}mm（横向き）")
    c = {r["id"]: r for r in D["checks"][("2A", dry)]}
    _draw_plan79(axs[1], q, D, "2A", dry, f"v7.9 推奨 2A：物干し 2 本・通り抜け {c['C8']['value']:,.0f}mm（正面で通れる）・スロップシンクを乾燥機の北隣に")
    fig.suptitle("v7.9 物干しパイプ 2 本・スロップシンクを乾燥機の横へ。試算版（本番は不変）", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(path, dpi=100, facecolor="white")
    plt.close(fig)


def graph_options(D, path: Path):
    plt, G = _plt()
    q = D["q"]
    dry = D["dryer"]
    fig, axs = plt.subplots(1, 3, figsize=(18, 6), facecolor="white")
    for ax, o in zip(axs, OPTIONS):
        c8 = [r for r in D["checks"][(o, dry)] if r["id"] == "C8"][0]["value"] if (o, dry) in D["checks"] else [x for x in D["options"] if x["option"] == o][0]["c8"]
        ttl = f"案 {o}{'（推奨）' if o == D['decision']['option'] else ''}：通り抜け {c8:,.0f}"
        _draw_plan79(ax, q, D, o, dry, ttl, full=False)
    fig.tight_layout()
    fig.savefig(path, dpi=100, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_plan(D, docs / "laundry_v79_plan.png")
    graph_options(D, docs / "laundry_v79_options.png")


# ------------------------------------------------------------------ md
def _tbl(head, rows) -> str:
    return L78._tbl(head, rows)


def _cmap(D, o, d):
    return {r["id"]: r for r in D["checks"][(o, d)]}


def build_md(D) -> str:
    q, dry, g = D["q"], D["dryer"], D["geom"]
    opt = D["decision"]["option"]
    cA, cA2, cC, cN = _cmap(D, "2A", dry), _cmap(D, "2A", "L2b"), _cmap(D, "2C", dry), _cmap(D, "2N", dry)
    sh = {round(r["share"], 4): r for r in D["share"] if not r["is_smin"]}
    smin = [r for r in D["share"] if r["is_smin"]][0]
    pk = sh[round(D["share_pick"], 4)]
    s25, s35, s50 = sh[0.25], sh[0.35], sh[0.5]
    hv = D["hvac"]
    cs = D["costs"]
    v78c = {r["id"]: r for r in L78.checks(L78.params(), "B", dry)}
    fl = {o: {(r["segment"], r["loaded"]): r["dist"] for r in D["flow"][o]} for o in OPTIONS}
    mo_ref = v78_moisture_ref()
    L = []
    a = L.append
    a("# v7.9 物干しパイプ 2 本で通路を確保・スロップシンクを乾燥機の横へ（ランドリー L 字の試算の続き）\n")
    a("`python3 src/laundry_v79.py --write` が生成（手書きなし）。本番の間取り（v6.9）・家具・図面は変えない**試算版**。finance 未反映。\n")
    a("## 1 依頼と結論\n")
    a("施主の依頼（原文）: 「ものほしを2本に減らし、通路を確保します。乾燥機の横にスロップシンクを備えます。」\n")
    a(f"- **推奨は 2A**（物干しパイプ 2 本 y{q['pipes']['options']['2A']['y'][0]:,}・{q['pipes']['options']['2A']['y'][1]:,}、間隔 300、x1,750〜4,150、FL+2,350）。干している間の**通り抜け {cA['C8']['value']:,.0f}mm**（v7.8 案 B は {v78c['C8']['value']:,.0f}mm・横向き）。目標 600（正面で通れる）・推奨幅 750 を満たす。")
    a(f"- **スロップシンク**: {tuple(q['slop_sink']['rect'])}（W500×D450×H800、乾燥機の北隣・西壁。乾燥機との隙間 {cA['C14']['value']:,.0f}mm）。作業カウンターのシンクは移設のため廃止（シンクなしの作業台）【仮定 B1】。ドック D1 はそのまま（給排水の分岐を残す D1a）。")
    a(f"- **容量**: 2 本で {D['cap']['capacity']:.1f}kg。乾燥機の割合 0.25 では室内干し {s25['kg_hang']:.0f}kg で不足、K4（0.35・2 回/洗濯日）でも {s35['kg_hang']:.0f}kg で補えない。**乾燥機 {pk['share']:.2f}（{pk['n_load']} 回/洗濯日、{pk['t_run']:.1f}h）を採用**し室内干し {pk['kg_hang']:.1f}kg（余裕 {pk['cap_diff']:.1f}kg）。")
    a(f"- **電力**: 洗濯・乾燥 {s25['e_year']:.1f}→{pk['e_year']:.1f}kWh/年（{_sg(pk['d_e'], 1)}）、除湿機 {s25['kwh_dh']:.1f}→{pk['kwh_dh']:.1f}kWh/年（{_sg(pk['d_dh'], 1)}）、正味 **{_sg(pk['d_kwh'], 1)}kWh/年（{_sg(pk['d_yen'])} 円/年）**。")
    a(f"- **給排水**: 排水は (325,8800)→(460,8800)→(460,7900)（{cA['C16']['value']:,.0f}mm）で CO-8（新設提案）。ドックは (3175,8775)→(3175,7900) で CO-9（新設提案）。床排水なし。本番の `spec.yaml long_life` は変えない。")
    a(f"- **収納**: 帯を 2,250→1,700（棚 4.50→3.40m²）。掃除用具置き {tuple(q['cleaning_corner']['rect'])} を区画で設ける。")
    a(f"- **空調**: 室は v7.8 と同じで、ランドリーは冬 {hv['T_w']:.2f}℃・夏 {hv['T_s']:.2f}℃。乾燥機運転中の夏は {pk['T_run_summer']:.2f}℃（上限 27℃ を超える。v7.8 は 28.40℃。要確認 U8）。")
    a(f"- **費用**の増減は参考 {cs['total']:+.2f} 万円（v7.8 比 {cs['diff']:+.2f}）。±30%・メーカー見積なし。図面・3D・CG・IFC は再生成していない。`dist/render/render_log.json` に `stale_note_v79`（`stale_since` は \"v7.0\" のまま）。\n")
    a("## 2 解釈\n")
    a("v7.8 の推奨案 B（パイプ 3 本、間隔 300）の指標で基準を満たしていないのは次の 2 つだけ。\n")
    a(_tbl(["指標", "v7.8 案 B の値", "判定", "意味"], [
        ["C8 通り抜け幅（干している間）", f"{v78c['C8']['value']:,.0f}", f"{v78c['C8']['status']}（横向き）", "東の扉帯（R1・R2・R3、点 E (4700,7875)）から西の機器前（点 W (1250,7875)）→ 乾燥機・収納・カウンターへ行く通路。干し物の帯（y7,200〜8,100）と北の壁 y8,550 の間"],
        ["C9 容量", f"{v78c['C9']['value']:.1f}kg", v78c["C9"]["status"], "室内干し 15kg/洗濯日"]]))
    a(f"\nC2 機器前 {v78c['C2']['value']:,.0f}・C4 収納前 {v78c['C4']['value']:,.0f}・C5 カウンター前 {v78c['C5']['value']:,.0f}・C7 扉帯 {v78c['C7']['value']:,.0f} はすでに基準以上。**依頼の「通路」＝C8（干している間に扉側から奥＝乾燥機・スロップシンク・収納・カウンターへ行く通路）**と確定する。目標は C8 ≧ 600（`pass_ok`）、できれば ≧ 750（`pass_target`）。")
    a("\n【仮定 B1】「スロップシンク」は v6.9 の R-SK（作業カウンター＋スロップシンク）に組み込まれた流しで、これを乾燥機の横へ移す（追加ではない）。カウンターはシンクなしの作業台になる。\n")
    a("## 3 物干しパイプ 2 本の配置案\n")
    a("パイプの東西範囲は v7.8 と同じ x1,750〜4,150（L2,400）、FL+2,350、干し物は中心 ±150・丈 1,000、容量 2.0kg/m。西へ伸ばすと C2（機器前 ≧900）が割れる（x1,750 が限界）。東へ伸ばすと C7（扉帯 ≧900）が x4,400 で限界、C8 の端点 E が干し物の角に近づき C8 が下がる。\n")
    a(_tbl(["案", "パイプ y", "間隔", "干し物の帯", "C8 満載", "C8 空", "容量 kg", "南壁との隙間", "北壁（y8,550）との隙間", "AW-14 との重なり", "R1→乾燥機（満載）", "採否"],
           [[o["option"], f"{o['y'][0]:,}・{o['y'][1]:,}", o["gap"], f"{o['band'][0]:,}〜{o['band'][1]:,}", o["c8"], o["c8e"], f"{o['cap']:.1f}", o["gap_s"], o["gap_n"], o["win_overlap"], o["r1_dryer"], o["pick"]] for o in D["options"]]))
    a("\n日照は 3 案とも同じ（`L78.sun_reach` は x0・高さだけで決まる。10°/20° で 659/349）。通風は間隔が広いほど有利（2C・2N 400 ＞ 2A 300）。2N は通路が南（キッチン側）に回り、R1→乾燥機・R1→スロップシンクが回り道になる。")
    a(f"\n**決定規則（コードで実装）**: (1) C8 満載 ≧ 600 の案に絞る → (2) C8 満載が最大 → (3) 同点なら間隔が広い → (4) 案名順。→ **推奨は 2A**（C8 {cA['C8']['value']:,.0f}）。2A は v7.8 案 B から北の 1 本（y7,950）を外すだけで、工事・照明計画の変更が最小。乾きやすさ（間隔 400）を優先するなら 2C（C8 {cC['C8']['value']:,.0f}）も基準内（U1）。\n")
    a("![options](laundry_v79_options.png)\n")
    a("## 4 スロップシンクの位置・カウンター・ドック\n")
    a("乾燥機 L2a は (100,7875,750,8475)、前面は +x（東）。\n")
    a(_tbl(["候補", "矩形", "乾燥機との離れ", "結果", "採否"], [
        ["SN1 北隣・西壁（収納を x650 から）", "(100,8550,550,9050)", "75（L2b 25）", "C4 775・C5 2,400・C6 2,400・C13 2,400・C8 750 すべて ok", "**採用**"],
        ["SN2 北隣・西壁（収納は v7.8 のまま x100〜2,350）", "同上", "75", "収納の西 450 の前が 200（9,250−9,050）で C4 不合格", "不採用"],
        ["SE 東隣", "(750,7875,1250,8375) 程度", "0", "乾燥機の扉（東向き）の前をふさぐ。C2 が 500（＜900）。背に壁がなく配管が床から露出", "不採用"],
        ["SW 西壁の北端", "(100,9150,550,9650)", "675", "「横」ではない（C14 不合格）。収納を削る量は SN1 と同じ", "不採用"]]))
    a(f"\n**確定（SN1）**:\n")
    a(f"- スロップシンク L-SS: {tuple(q['slop_sink']['rect'])}、W500×D450×H800、前面 +x。壁付き混合水栓 FL+1,100（給水・給湯）。器具トラップ（S）でピットへ。排水口 {tuple(q['slop_sink']['drain_xy'])}。品番未定【仮定 B2】（U11）。")
    a("- 収納（帯）L-ST: (650, 9250, 2350, 9650)、W1,700×D400×H2,000、扉なし棚 5 段（棚面積 4.50→3.40m²）。")
    a("- 掃除用具置き L-CL（区画）: (100, 9050, 650, 9650)。バケツ・モップ・ホース。障害物に数えない【B8】。")
    a("- 作業カウンター L-CT: (2950, 8550, 3400, 9650) W1,100×D450×H900、**シンクなし（作業台のみ）**。理由: (1) シンクは移設であって追加ではない（同じ室に流しを 2 つ置かない、給排水 2 系統・費用増を避ける）、(2) 畳み台が 1,100×450 全面使える、(3) 濡れ作業（予洗い・つけ置き）を西の機器側、乾いた作業（畳む・しまう）を上の部分の東に分けられる。")
    a("- ドック L-DK: D1 (2950, 8550, 3400, 9000) のまま。v7.8 はカウンターのシンクと給排水を共用していたので、**ドック専用の給排水の分岐を残す（D1a、採用）**: 排水 (3175,8775)→(3175,7900)、給水はピット内でスロップシンクの給水から分岐。代案 D1b「給排水なしのタンク式に変える（−5 万円、モップ自動給水がなくなる）」は U7。ドックの前（C6）は 2,400 で影響なし。\n")
    a("## 5 配置\n")
    a(_tbl(["ID", "名称", "矩形", "H", "前面", "備考"], [[i["id"], i["name"], str(tuple(i["rect"])), "" if i["h"] is None else i["h"], i["front"], i["note"]] for i in D["items"][(opt, dry)]]))
    a("\n![plan](laundry_v79_plan.png)\n")
    a("## 6 寸法と動線\n")
    combos = [("2A", dry), ("2A", "L2b"), ("2C", dry), ("2N", dry)]
    rows = []
    for cid in [f"C{i}" for i in range(1, 17)]:
        r0 = D["checks"][combos[0]][int(cid[1:]) - 1]
        row = [cid, r0["criterion"]]
        for cb in combos:
            r = _cmap(D, *cb)[cid]
            row.append(f"{_v(r['value'])} {r['status']}")
        row.append(r0["text"])
        rows.append(row)
    a(_tbl(["ID", "基準", "2A×L2a", "2A×L2b", "2C×L2a", "2N×L2a", "説明（2A×L2a）"], rows))
    a(f"\n**C8 通り抜け幅**: 室の多角形から機器・シンク・収納・カウンター・干し物の帯を引いた自由領域を erosion し、東の扉帯 (4700,7875) と機器前 (1250,7875) がつながる最大幅（5mm 刻み）。2A は帯の北 {7800}〜8,550 で {cA['C8']['value']:,.0f}（空のとき {D['decision']['info']['2A']['c8e']:,}）。")
    a(f"\n**C9 容量**: 2×2.4m×2.0kg/m＝9.6kg。乾燥機の割合 0.25 なら室内干し 15kg で不足 5.4kg。採用の {pk['share']:.2f} で {pk['kg_hang']:.1f}kg（7 章）。\n")
    a("### 流れ（mm）\n")
    segs = [x[0] for x in FLOW_SEGS]
    a(_tbl(["区間", "2A 空", "2A 満載", "2N 満載"], [[s, fl["2A"][(s, False)] if fl["2A"][(s, False)] is not None else "×", fl["2A"][(s, True)] if fl["2A"][(s, True)] is not None else "×", fl["2N"][(s, True)] if fl["2N"][(s, True)] is not None else "×"] for s in segs]))
    a("\n- 2A は満載でも R1→乾燥機が空と同じ（3,800）。2N は満載で R1→乾燥機 4,900・R1→スロップシンク 5,700 と回り道になる。")
    a("- 乾燥機→スロップシンクは 800（隣り合わせ）。\n")
    a("## 7 物干し容量と乾燥機の併用\n")
    a("洗濯は 2 日に 1 回・20kg/洗濯日（10kg/日×2 日）。乾燥機 L2a は 5kg/回・2.5h/回。電力・室温は v7.7 の `laundry_calc` を `HV7.env()` の中で S2（合併後）の文脈で呼んだ値。\n")
    rows = []
    for r in D["share"]:
        rows.append([f"{r['share']:.2f}" + ("（s_min）" if r["is_smin"] else ""), f"{r['kg_dry']:.1f}", r["n_load"], f"{r['t_run']:.1f}", f"{r['kg_hang']:.1f}", f"{r['cap_diff']:+.1f}".replace("-", "−"), f"{r['e_year']:.1f}", f"{r['kwh_dh']:.1f}",
                     "／".join(f"{r[f'L_{x}']:.2f}" for x in HV7.SEASONS), f"{r['T_run_summer']:.2f}", _sg(r["d_kwh"], 1), _sg(r["d_yen"]), r["pick"]])
    a(_tbl(["乾燥機の割合", "乾燥機 kg", "回数", "運転 h", "室内干し kg", "容量−室内干し", "洗濯・乾燥 kWh/年", "除湿機 kWh/年", "除湿機 L/洗濯日（冬/中/夏）", "T_run 夏 ℃", "0.25 との正味差 kWh/年", "円/年", "採否"], rows))
    a(f"\n- s_min＝1−9.6/20＝**{D['s_min']:.2f}**（容量ちょうど）。")
    a(f"- **K4（v7.7 の「2 回/洗濯日」＝割合 0.35）では補えない**: 室内干し {s35['kg_hang']:.0f}kg ＞ 容量 {D['cap']['capacity']:.1f}kg（不足 {-s35['cap_diff']:.1f}）。0.50（2 回満載）でも {s50['kg_hang']:.0f}kg で不足 {-s50['cap_diff']:.1f}。")
    a(f"- **{pk['share']:.2f}（{pk['n_load']} 回/洗濯日、12〜19:30。静音時刻 22 時より前）を採用**。採用規則: `share_options` のうち室内干し ≦ 容量 かつ 容量−室内干し ≧ 1.0kg の最小の値。室内干し {pk['kg_hang']:.1f}kg・余裕 {pk['cap_diff']:.1f}kg。")
    a(f"- 乾燥機の回数が増えても除湿機の減りの方が大きく、正味 {_sg(pk['d_kwh'], 1)}kWh/年（{_sg(pk['d_yen'])} 円/年、{LS.PRICES['kwh_yen']:.0f} 円/kWh）。")
    a("- 代案（U3）: パイプを x4,400 まで伸ばす（L2,650・容量 10.6）と 2 回満載（0.50）で足りるが、C7 が 900（下限ちょうど）・C8 が 620 になる。\n")
    a("## 8 給排水・電気\n")
    a(_tbl(["区分", "項目", "v6.9（本番）", "v7.8", "v7.9", "理由"], D["utilities"]))
    a("\n本番の `spec.yaml long_life.branches/cleanouts` は変えない（12 章の提案に書くだけ）。乾燥機 L2a のドレンは洗濯機パンへ（ホース ≦1m、南へ）でシンクと干渉しない。排熱は室内へ（`heat_to_room` 1.0）で、横の隙間 75 は側面の放熱をふさがない（メーカーの離隔は U11）。L2b（不採用）の排気 y8,450 の西壁貫通はシンクの南端 8,550 から 100（参考）。\n")
    a("## 9 空調・湿気\n")
    a(f"室（L 字 10.65m²・空調モデルは既存 2 矩形の和 {hv['area']:.2f}m²・{hv['vol']:.1f}m³）は v7.8 から変わらないので、v7.7 条件（推奨 {D['rec']['rec']}・合併後）のランドリーは冬 {hv['T_w']:.2f}℃・夏 {hv['T_s']:.2f}℃（v78_hvac.csv と一致: {hv['ref_w']:.2f}／{hv['ref_s']:.2f}）。冬は下限 {hv['t_lo']:.0f}℃ 未満のため v7.7 の対策（"
      + "・".join(f"{m['measure']} {m['need_kw']:.3f}kW・{m['kwh']:.1f}kWh/年" for m in hv["measures"]) + "）で賄う。室内機の追加はない。\n")
    rows = []
    for x, jp in zip(HV7.SEASONS, ("冬", "中間", "夏")):
        rows.append([jp, f"{mo_ref[jp]['T_run ℃']}", f"{pk[f'T_run_{x}']:.2f}", mo_ref[jp]["除湿機 L/洗濯日"], f"{pk[f'L_{x}']:.2f}", mo_ref[jp]["除湿機なしの RH %"], f"{pk[f'rh_{x}']:.1f}", mo_ref[jp]["除湿機 kWh/年"], f"{pk[f'kwh_{x}']:.1f}"])
    a(_tbl(["季節", "T_run v7.8", "T_run v7.9", "除湿機 L/洗濯日 v7.8", "v7.9", "RH なし % v7.8", "v7.9", "除湿機 kWh/年 v7.8", "v7.9"], rows))
    a(f"\n乾燥機の運転が 2.5h→{pk['t_run']:.1f}h に増えるが 1 回あたりの室内干しが減るので、運転中の上昇 T_run−T_L は {pk['T_run_summer'] - pk['T_L_summer']:.2f}K（v7.8 は {mo_ref['夏']['T_run−T_L K']}K）。夏の運転中 {pk['T_run_summer']:.2f}℃ は上限 {hv['t_hi']:.0f}℃ を超える（v7.8 から引き継ぐ要確認。式の簡略化、U8）。\n")
    a("## 10 v7.8 との差分\n")
    a(_tbl(["区分", "指標", "v7.8（案 B）", "v7.9（2A）", "差", "単位", "備考"], D["diff"]))
    a("\n## 11 費用の増減（参考）\n")
    a(_tbl(["項目", "万円", "根拠"], [[n, f"{v:+.2f}", b] for n, v, b in cs["items"]] + [["**合計（v7.9）**", f"**{cs['total']:+.2f}**", ""], ["（参考）v7.8 の合計", f"{cs['v78']:+.2f}", "`L78.costs`"], ["差（v7.9 − v7.8）", f"{cs['diff']:+.2f}", ""],
                                                                                    ["（参考）電気代", f"{pk['d_yen']:,.0f} 円/年", f"正味 {pk['d_kwh']:.1f}kWh/年 × {LS.PRICES['kwh_yen']:.0f} 円"]]))
    a("\nfinance 未反映・±30%・メーカー見積なし。\n")
    a("## 12 本番化（v7.8 付録 A からの変更点）\n")
    a("v7.8 の付録 A（`docs/laundry_v78.md`）に次を重ねる。本番の spec・家具・図面は変えない。\n")
    a("- A.2 家具: R-SS（スロップシンク (100,8550,550,9050)）を新設、R-SK はシンクなしの作業台 (2950,8550,3400,9650)、R-HP ×2（y7,350・7,650）、R-ST 収納（帯）W1,700 (650,9250,2350,9650)。")
    a("- A.3 電気: PW1-LDY-05 の移設先を (100,9400,W,z1100)（シンクの真上を避ける）に変更。PW1-LDY-04 (3400,9150,E,z1100)・PD1-07 (100,8200,W,z1300)・PD1-08 (3400,8775,E,z250) は v7.8 と同じ。")
    a("- A.3 排水: `long_life.branches` に `[[460,8800],[460,7900]]` と `[[3175,8775],[3175,7900]]`、`cleanouts` に CO-8 (460,8800)・CO-9 (3175,8775)（WN）。床排水なし。")
    a("- A.3 照明: パイプの間 1 本 y7,500＋通路 1 本 y8,175＋上の部分 1 本 y8,950。")
    a("- 既存テストが新たに落ちる点は v7.8 の 4.1 と同じ（U9）。\n")
    a("## 13 【仮定】\n")
    a(_tbl(["ID", "内容"], [
        ["B1", "依頼の「スロップシンク」は v6.9 の R-SK（作業カウンター＋スロップシンク）に組み込まれた流しで、これを乾燥機の横へ移す（追加ではない）。カウンターはシンクなしの作業台になる"],
        ["B2", "スロップシンクは床置き W500×D450×H800、壁付き混合水栓 FL+1,100、器具トラップでピットへ。品番未定"],
        ["B3", "給湯はヘッダー HD-1 から（電気温水器なし）。配管は床から立ち上げ、シンク背面の配管カバー内。RC 外壁は斫らない"],
        ["B4", "コンセントとシンクの水平距離 ≧300"],
        ["B5", "パイプの東西範囲・高さ・干し物の幅/丈・容量 2.0kg/m は v7.8 と同じ"],
        ["B6", "乾燥機の割合 0.60（3 回/洗濯日）で運用。乾燥機の寿命・保守費は v7.7 の値のまま（回数増の影響は見ない）"],
        ["B7", "ドックは D1 のまま、給排水の分岐を残す（D1a）。CO-8・CO-9 は提案（本番の spec は変えない）"],
        ["B8", "掃除用具置き (100,9050,650,9650) は区画で障害物に数えない"],
        ["B9", "費用単価: スロップシンク移設 3・排水 3・給水給湯の付け替え 3・ドックの分岐 5 万円。±30%・メーカー見積なし"],
        ["B10", "床排水は設けない（洗濯機パンが漏水受け）"]]))
    a("\n## 14 要確認\n")
    a(_tbl(["ID", "内容", "確認先"], [
        ["U1", "物干し 2A（通路 750・間隔 300）か 2C（通路 650・間隔 400 で乾きやすい）", "施主"],
        ["U2", "スロップシンクは移設（カウンターのシンク廃止）でよいか【B1】", "施主"],
        ["U3", "乾燥機 3 回/洗濯日（0.60）で運用するか。代わりにパイプを L2,650 に伸ばし 2 回満載（0.50）にするか（C7 900・C8 620）", "施主"],
        ["U4", "収納の棚が 2.25→1.70m（4.50→3.40m²）に減る。しまう物の量", "施主"],
        ["U5", "スロップシンクの排水（スラブ貫通スリーブ (325,8800)・CO-8）、ドックの分岐（CO-9）、床排水なしでよいか。ピット WN 区画がシンクの排水口の下に及ぶこと（推定）", "設備設計"],
        ["U6", "撤去する LGS が構造に関係しないこと（v7.8 から継続）", "構造"],
        ["U7", "ドックの給排水を残す（D1a）か、タンク式にする（D1b、−5 万円）", "施主・メーカー"],
        ["U8", f"乾燥機運転中の夏 {pk['T_run_summer']:.2f}℃（上限 27℃超）・デシカ還気グリルの位置", "設備設計"],
        ["U9", "本番化（付録 A）の可否と古い版のテストの書き換え", "施主"],
        ["U10", "乾燥機の方式（L2a 採用のまま。L2b ならシンクとの隙間 25）", "施主"],
        ["U11", "スロップシンクの品番・寸法・水栓、乾燥機の側面の離隔（メーカー）", "メーカー"]]))
    a("\n## 15 仕様からの差異\n")
    a("- 注意: `python3 src/laundry_v78.py --write` はブリーフの「## 84.」以降を置き換えるので、v7.9 の後に実行しない（85 章が消える）。README のコマンド行は v7.8 → v7.9 の順。")
    a("- 仕様書 3.1・3.2 の期待値（C1〜C16・C8 の 3 案・動線・差分表）は、下記の丸めを除いて許容内で一致した。")
    for t in DEVIATIONS:
        a(f"- {t}")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ ブリーフ・README
def brief_text(D) -> str:
    q, dry = D["q"], D["dryer"]
    cA = _cmap(D, "2A", dry)
    pk = [r for r in D["share"] if abs(r["share"] - D["share_pick"]) < 1e-9 and not r["is_smin"]][0]
    s35 = [r for r in D["share"] if abs(r["share"] - 0.35) < 1e-9][0]
    cs = D["costs"]
    hv = D["hvac"]
    L = []
    a = L.append
    a("## 85. 物干しパイプ 2 本で通路を確保・スロップシンクを乾燥機の横へ（v7.9）\n")
    a("### 85.1 指示と生成物\n")
    a("施主の指示: 「ものほしを2本に減らし、通路を確保します。乾燥機の横にスロップシンクを備えます。」生成物: `src/laundry_v79.py`・`docs/laundry_v79.md`・`docs/laundry/v79_*.csv`（8 本）・`docs/laundry_v79_{plan,options}.png`。**試算版**（本番の間取り v6.9・家具・図面は変えない）。finance 未反映。`render_log.json` に `stale_note_v79`（図面・3D・CG・IFC は再生成していない）。\n")
    a("### 85.2 物干し 2 本と通路\n")
    a(f"「通路」＝C8（干している間に東の扉側から奥の乾燥機・収納・カウンターへ行く幅）と特定。推奨は 2A（パイプ y7,350・7,650、間隔 300、x1,750〜4,150、FL+2,350）。通り抜け {cA['C8']['value']:,.0f}mm（v7.8 案 B は 450）、機器前 {cA['C2']['value']:,.0f}・収納前 {cA['C4']['value']:,.0f}・扉帯 {cA['C7']['value']:,.0f}。乾きやすさ優先の 2C（間隔 400）は通り抜け {_cmap(D, '2C', dry)['C8']['value']:,.0f}（U1）。\n")
    a("### 85.3 スロップシンクと収納・カウンター・ドック\n")
    a(f"スロップシンクは {tuple(q['slop_sink']['rect'])}（W500×D450×H800、乾燥機の北隣・西壁、隙間 {cA['C14']['value']:,.0f}）。壁付き混合水栓、排水口 (325,8800)→ピット WN (460,8800)→(460,7900)（{cA['C16']['value']:,.0f}mm）、CO-8（新設提案）、給水・給湯は HD-1 から。床排水なし。作業カウンターはシンクなしの作業台、ドック D1 は給排水の分岐を残す（D1a、CO-9 提案）。収納の帯は 1,700（棚 3.40m²）、掃除用具置きを区画で設ける。PW1-LDY-05 の移設先は (100,9400,W)。\n")
    a("### 85.4 容量と乾燥機の併用\n")
    a(f"2 本の容量は {D['cap']['capacity']:.1f}kg。乾燥機の割合 0.25 では不足、K4（0.35）の室内干し {s35['kg_hang']:.0f}kg でも補えない。**乾燥機 {pk['share']:.2f}（{pk['n_load']} 回/洗濯日）を採用**し室内干し {pk['kg_hang']:.1f}kg。電力は正味 {_sg(pk['d_kwh'], 1)}kWh/年（{_sg(pk['d_yen'])} 円/年）。\n")
    a("### 85.5 空調と費用\n")
    a(f"室は v7.8 と同じでランドリーは冬 {hv['T_w']:.2f}℃・夏 {hv['T_s']:.2f}℃（冬は隣接ゾーンの余裕で賄う）。乾燥機運転中の夏は {pk['T_run_summer']:.2f}℃（上限超、要確認）。費用の増減は参考 {cs['total']:+.2f} 万円（v7.8 比 {cs['diff']:+.2f}。±30%・メーカー見積なし）。\n")
    a("### 85.6 要確認\n")
    a("U1 物干し 2A/2C／U2 スロップシンクの移設／U3 乾燥機 3 回/洗濯日／U4 収納の減少／U5 排水（CO-8・CO-9・床排水なし）／U6 LGS 撤去／U7 ドックの給排水／U8 夏の運転中温度／U9 本番化／U10 乾燥機の方式／U11 品番・離隔。詳細は `docs/laundry_v79.md` の 14 章。注意: `laundry_v78.py --write` はこの 85 章を消すので v7.9 の後に実行しない。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    dry = D["dryer"]
    cA = _cmap(D, "2A", dry)
    pk = [r for r in D["share"] if abs(r["share"] - D["share_pick"]) < 1e-9 and not r["is_smin"]][0]
    return (f"**v7.9**（物干し 2 本で通路を確保・スロップシンクを乾燥機の横へ）: ランドリー L 字の物干しパイプを 3→2 本（2A: y7,350・7,650、間隔 300）にして干している間の通り抜け幅を {cA['C8']['value']:,.0f}mm（v7.8 は 450）に確保し、"
            f"スロップシンクを乾燥機の北隣（(100,8550,550,9050)）へ移設（作業カウンターはシンクなし、ドックは給排水の分岐を残す、CO-8・CO-9 は提案）。容量 9.6kg に収めるため乾燥機の割合を 0.25→{pk['share']:.2f}（{pk['n_load']} 回/洗濯日。K4 の 0.35 では補えない）、電力は正味 {_sg(pk['d_kwh'], 1)}kWh/年。"
            "試算版（本番の間取り・家具・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v79`。"
            "`python3 src/laundry_v79.py --write` で生成（v7.8 の `--write` は 85 章を消すので v7.9 の後に実行しない）、`python3 -m pytest tests/test_v79.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d["stale_note_v79"] = STALE_V79
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    new = brief_text(D)
    i = t.find("\n## 85. ")
    if i >= 0:
        t = t[: i + 1] + new
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path, D) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    para = readme_text(D)
    art = "- `docs/laundry_v79.md`・`docs/laundry/v79_*.csv`・`docs/laundry_v79_{plan,options}.png`（v7.9：物干し 2 本で通路を確保・スロップシンクを乾燥機の横へ。`src/laundry_v79.py`）"
    cmds = ["python3 src/laundry_v79.py --write                  # v7.9 物干し 2 本・スロップシンクの試算（CSV 8 本・PNG 2 枚・md。決定的。v7.8 の --write の後に実行する）",
            "python3 -m pytest tests/test_v79.py -q           # v7.9 の試験"]
    out = [ln for ln in lines if not (ln.startswith("**v7.9**") or ln.startswith("- `docs/laundry_v79.md`") or ln.startswith("python3 src/laundry_v79.py") or ln.startswith("python3 -m pytest tests/test_v79.py"))]
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v7.8**"):
            res += ["", para]
        elif ln.startswith("- `docs/laundry_v78.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v78.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "laundry").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "laundry")
    (docs / "laundry_v79.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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
    dry = D["dryer"]
    opt = D["decision"]["option"]
    c = _cmap(D, opt, dry)
    pk = [r for r in D["share"] if abs(r["share"] - D["share_pick"]) < 1e-9 and not r["is_smin"]][0]
    L = [f"推奨 {opt}（乾燥機 {dry}）: C8 {c['C8']['value']:,.0f}mm（{c['C8']['status']}）・C2 {c['C2']['value']:,.0f}・C4 {c['C4']['value']:,.0f}・C7 {c['C7']['value']:,.0f}・C13 {c['C13']['value']:,.0f}・C14 {c['C14']['value']:,.0f}"]
    for o in D["options"]:
        L.append(f"案 {o['option']}: C8 満載 {o['c8']}・空 {o['c8e']}・間隔 {o['gap']}・{o['pick']}")
    L.append(f"容量 {D['cap']['capacity']:.1f}kg・s_min {D['s_min']:.2f}・採用の割合 {pk['share']:.2f}（{pk['n_load']} 回・室内干し {pk['kg_hang']:.1f}kg）・正味 {pk['d_kwh']:+.1f}kWh/年（{pk['d_yen']:+,.0f} 円/年）")
    L.append(f"ランドリー 冬 {D['hvac']['T_w']:.2f}℃・夏 {D['hvac']['T_s']:.2f}℃・運転中の夏 {pk['T_run_summer']:.2f}℃")
    L.append(f"費用の増減 {D['costs']['total']:+.2f} 万円（v7.8 比 {D['costs']['diff']:+.2f}）")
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
