"""v8.1 赤枠のソーラーカーポート（人用門扉〜車両門扉の一枚屋根）と余剰電力の扱い（売電・蓄電）の試算（試算版）。

    python3 src/pv_carport_v81.py            # 要約を表示
    python3 src/pv_carport_v81.py --write    # docs/pv_carport/v81_*.csv・docs/pv_carport_v81.md・PNG 4 枚・ブリーフ 87 章・README・render_log

本番の間取り・外構（spec.yaml の既存行）・図面・3D・CG・IFC は変えない。v8.0（pv_walkway_v80）は import するだけ（書き換えない）。
注意: v7.8 / v7.9 / v8.0 の `--write` は自分の章だけを置き換え、87 章は残る。ただし v7.8 / v7.9 の `--write` は 84/85 章以降を
置き換えるので、v7.9 → v8.0 → v8.1 の順に実行する。
税の評価（売電収入の課税）は 2026 年時点の一般論の【仮定】で、最新の法令・自治体の取扱いは未確認。実際の判断は税理士・電力会社・自治体に確認する。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import yaml
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as H76  # noqa: E402
import hvac_v77 as H  # noqa: E402
import house_legal as HL  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402
import pv_walkway_v80 as W  # noqa: E402
import sightshade as SS  # noqa: E402
from house import House  # noqa: E402

VERSION = "v8.1"
STALE_V81 = "v8.1: 赤枠のソーラーカーポート（pv_carport_v81）は試算版。図面・3D・CG・IFC は再生成していない（拡張屋根は図に描かれていない）"
TAN3 = math.tan(math.radians(3.0))
CASES = ("C0", "C3", "C4a", "C4b", "C5a", "C5b")
MODES = ("A", "B", "C", "D")
NEW_CASES = ("C4a", "C4b", "C5a", "C5b")
CSV_NAMES = ["roofs", "layouts", "panels", "posts", "blocks", "cases", "monthly", "profiles", "costs", "surplus", "battery", "breakeven", "checks", "tax"]
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
MOD_AREA = W.MOD_AREA

DEFAULTS = dict(
    version="v8.1",
    status="試算（本番に反映しない・finance 未反映）",
    tilt_deg=3,
    module=dict(w=410, size=[1722, 1134]),
    red_frame=[145, -10745, 13790, -4345],
    west=[145, -10745, 4990, -4345],
    south_strip=[4990, -10745, 13790, -10445],
    hole=[1890, -10295, 4990, -5595],
    c4b_regions=dict(BN=[145, -5595, 4990, -4345], BW=[145, -10745, 1890, -5595], BS=[1890, -10745, 4990, -10295]),
    pack=dict(gap=20, margin=0, mix=True),
    layout_grid=dict(gap=[0, 20, 50], margin=[0, 300, 500], mix=[True, False]),
    posts=[[45, -10400], [45, -7400], [45, -4400], [1845, -10445], [1845, -7400], [1845, -4445], [3400, -10445], [3400, -4445],
           [5190, -10445], [5190, -7400], [5190, -4445]],
    posts_skip_c4b=[[5190, -7400]],
    cases=dict(C0=dict(base="v80", v80_case="C0"), C3=dict(base="v80", v80_case="C3"),
               C4a=dict(west="full", add_segments=[]), C4b=dict(west="hole", add_segments=[]),
               C5a=dict(west="full", add_segments=["S1", "S2"]), C5b=dict(west="hole", add_segments=["S1", "S2"])),
    gates=dict(ob1_carport=1000, headroom_min=2100, ob1_top_clear=600, gate_clear=100, boundary_min=500, span_max=3500, cantilever_max=1300, post_clear=300),
    pcs_options=dict(P95=dict(cp=9.5), P99=dict(cp=9.9), PH=dict(cp=9.5, add=9.9)),
    cost_man=dict(frame_per_m2=6.0, poly_per_m2=1.5, pv_per_kwp=20.0, pcs_swap=5.0, ph_wiring=10.0, grid_connect=15.0, tol=0.30),
    export=dict(price=8.5, prices=[8.5, 15.0, 20.0]),
    battery_add=dict(steps=[0, 42, 84, 126], unit_man_per_kwh=15.0, units=[8.0, 10.0, 15.0, 20.0], life_years=15, cycles=6000, reserve_kwh=21.0),
    decide=dict(years=20, tie_man=1.0, resilience_zero_min=1, h48_min=48),
    sens=dict(pv_per_kwp=[15.0, 20.0, 25.0], sunshine=[0.40, 0.45, 0.50]),
    tax=dict(other_income_man=400.0, income_tax_levels=dict(low=0.05, mid=0.10, high=0.20), level="mid", resident=0.10, recon=0.021,
             kokuho_rate=0.1245, exempt_applicable=False, exempt_limit_man=20.0, life_pv_years=17, life_equip_years=17,
             insurance_rate=0.0, maintenance_rate=0.0, fixed_asset_rate=0.0, fixed_asset_rate_business=0.014, loss_offset=False),
)


def params(spec=None) -> dict:
    """spec.yaml の pv_carport_v81 を読む。キーが無ければ DEFAULTS（同じ値。T01 で一致を確認）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec.get("pv_carport_v81")
    return copy.deepcopy(p if isinstance(p, dict) else DEFAULTS)


# ------------------------------------------------------------------ 割付
def _n(L, s, gap):
    return int(math.floor((L + gap) / (s + gap) + 1e-9)) if L >= s - 1e-9 else 0


def pack(rect, gap, margin, mix=True, mod=None) -> dict:
    """4.1: 横置き L・縦置き P・縦置き＋横置き PL の最大枚数（同数は L→P→PL）。rect を margin だけ縮め、行は x 中央寄せ・積み重ねは y 中央寄せ。"""
    a, b = (mod or DEFAULTS["module"])["size"]
    x0, y0, x1, y1 = rect
    X0, Y0, X1, Y1 = x0 + margin, y0 + margin, x1 - margin, y1 - margin
    Wd, Hd = X1 - X0, Y1 - Y0
    counts = {"L": _n(Wd, a, gap) * _n(Hd, b, gap), "P": _n(Wd, b, gap) * _n(Hd, a, gap)}
    plan = {"L": [("L", _n(Hd, b, gap))], "P": [("P", _n(Hd, a, gap))]}
    if mix:
        rp = _n(Hd, a, gap)
        if rp >= 1:
            rem = Hd - (rp * a + (rp - 1) * gap) - gap
            nr = _n(rem, b, gap) if rem >= b - 1e-9 else 0
            counts["PL"] = _n(Wd, b, gap) * rp + _n(Wd, a, gap) * nr
            plan["PL"] = [("P", rp), ("L", nr)]
    best = None
    for k in ("L", "P", "PL"):
        if k in counts and (best is None or counts[k] > counts[best]):
            best = k
    n = counts[best]
    panels, orients = [], []
    if n > 0:
        rows = []
        for o, nrow in plan[best]:
            rows += [o] * nrow
        hs = [(a if o == "P" else b) for o in rows]
        stack = sum(hs) + (len(rows) - 1) * gap
        y = Y0 + (Hd - stack) / 2.0
        for o, hh in zip(rows, hs):
            pw = b if o == "P" else a
            nc = _n(Wd, pw, gap)
            gw = nc * pw + (nc - 1) * gap
            x = X0 + (Wd - gw) / 2.0
            for i in range(nc):
                panels.append((x + i * (pw + gap), y, x + i * (pw + gap) + pw, y + hh))
                orients.append(o)
            y += hh + gap
    bbox = (min(q[0] for q in panels), min(q[1] for q in panels), max(q[2] for q in panels), max(q[3] for q in panels)) if panels else None
    return dict(kind=best, n=n, panels=panels, orients=orients, counts=counts, bbox=bbox)


def layouts(p) -> list:
    """4.3: W 領域の gap×margin×mix の全 18 通り＋参考行。"""
    g = p["layout_grid"]
    rows = []
    wr = p["west"]
    for mix in g["mix"]:
        for gap in g["gap"]:
            for mg in g["margin"]:
                r = pack(wr, gap, mg, mix, p["module"])
                rows.append(dict(region="W", gap=gap, margin=mg, mix=mix, kind=r["kind"], n=r["n"], kwp=r["n"] * p["module"]["w"] / 1000.0))
    for rn in ("BN", "BW"):
        for mg in (0, 300):
            r = pack(p["c4b_regions"][rn], 20, mg, True, p["module"])
            rows.append(dict(region=rn, gap=20, margin=mg, mix=True, kind=r["kind"], n=r["n"], kwp=r["n"] * p["module"]["w"] / 1000.0))
    r = pack(p["red_frame"], 20, 0, False, p["module"])
    rows.append(dict(region="RF 全体（既存の再割付・mix なし）", gap=20, margin=0, mix=False, kind=r["kind"], n=r["n"], kwp=r["n"] * p["module"]["w"] / 1000.0))
    return rows


# ------------------------------------------------------------------ 屋根・区画
def roofs(h, p, segs80) -> dict:
    """ケースごとの追加屋根（shapely）・全体・面積。"""
    R0 = box(*h.carport)
    Wb, SSb, HOLE = box(*p["west"]), box(*p["south_strip"]), box(*p["hole"])
    seg = {s["id"]: box(*s["rect"]) for s in segs80}
    out = {}
    for c in CASES:
        cfg = p["cases"][c]
        if cfg.get("base") == "v80":
            ids = W.params()["cases"][cfg["v80_case"]]
            add = unary_union([seg[i] for i in ids]) if ids else None
        else:
            west = Wb if cfg["west"] == "full" else Wb.difference(HOLE)
            add = unary_union([west, SSb] + [seg[i] for i in cfg["add_segments"]])
        area = add.area / 1e6 if add is not None else 0.0
        whole = unary_union([R0, add]) if add is not None else R0
        out[c] = dict(add=add, whole=whole, area=area)
    return out


def blocks_of(h, p, segs80, case) -> list:
    """ケースのパネルブロック（C0・C3 は v8.0 の区画を使うので空）。"""
    cfg = p["cases"][case]
    if cfg.get("base") == "v80":
        return []
    cp0 = h.carport
    cp = h.spec["exterior"]["carport"]
    tilt = math.radians(p["tilt_deg"])
    g = p["pack"]
    out = []

    def mk(bid, name, region, kind, n, panels):
        bb = (min(q[0] for q in panels), min(q[1] for q in panels), max(q[2] for q in panels), max(q[3] for q in panels))
        z = h.fgl + cp["h"] + 100 + (bb[1] - cp0[1]) * math.tan(tilt)
        return dict(id=bid, name=name, region=tuple(region), kind=kind, n=n, kwp=n * p["module"]["w"] / 1000.0, panels=panels, rect=bb, bbox=bb, z_panel=z,
                    panel_area_m2=n * MOD_AREA, area_m2=(bb[2] - bb[0]) * (bb[3] - bb[1]) / 1e6)
    if cfg["west"] == "full":
        r = pack(p["west"], g["gap"], g["margin"], g["mix"], p["module"])
        for o, bid, nm in (("P", "A_P", "西区画 縦置き"), ("L", "A_L", "西区画 横置き")):
            pn = [q for q, oo in zip(r["panels"], r["orients"]) if oo == o]
            if pn:
                out.append(mk(bid, nm, p["west"], o, len(pn), pn))
    else:
        for rn, nm in (("BN", "北の帯"), ("BW", "西の帯")):
            r = pack(p["c4b_regions"][rn], g["gap"], g["margin"], g["mix"], p["module"])
            if r["n"]:
                out.append(mk(rn, nm, p["c4b_regions"][rn], r["kind"], r["n"], r["panels"]))
    seg = {s["id"]: s for s in segs80}
    for sid in cfg["add_segments"]:
        out.append(seg[sid])
    return out


def case_blocks(h, p, segs80) -> dict:
    return {c: blocks_of(h, p, segs80, c) for c in CASES}


def block_prism(b):
    return W.seg_prism(None, b)


# ------------------------------------------------------------------ 影・発電
_SHADE81: dict = {}


def shading81(h, blks, case, ids, ob1_drop_ids=()) -> dict:
    """5.1: ブロックごとの影損失、既存カーポートの再計算、OB-1 による影損失の診断。自前キャッシュ。"""
    key = (case,)
    if key in _SHADE81:
        return _SHADE81[key]
    base_all = list(SS.solar_obstacles(h).items)
    base_no = [o for o in base_all if "OB-1" not in str(o[3])]
    cpp = W.carport_prism(h)
    sel = [b for b in blks if b["id"] in ids]
    res, ob1 = {}, {}
    for s in sel:
        others = [W.seg_prism(h, o) for o in sel if o["id"] != s["id"]]
        base = base_no if s["id"] in ob1_drop_ids else base_all
        r = SS.shading_loss(h, s["rect"], s["z_panel"], 3, SS.Prisms(base + [cpp] + others))
        res[s["id"]] = dict(loss=r["loss"], direct_loss=r["direct_loss"], dec=r["by_month"].get(12, 0.0), by_month=r["by_month"])
        if s["id"] not in ob1_drop_ids and s["id"] in ("BN", "BW", "A_P", "A_L"):
            r2 = SS.shading_loss(h, s["rect"], s["z_panel"], 3, SS.Prisms(base_no + [cpp] + others))
            ob1[s["id"]] = r["loss"] - r2["loss"]
    cp = h.spec["exterior"]["carport"]
    old = SS.pv_shading(h)["carport"]
    if sel:
        new = SS.shading_loss(h, h.carport, h.fgl + cp["h"] + 100, 3, SS.Prisms(base_all + [W.seg_prism(h, o) for o in sel]))
    else:
        new = old
    out = dict(segs=res, cp_loss_old=old["loss"], cp_loss_new=new["loss"], cp_loss_delta=new["loss"] - old["loss"], cp_dec_old=old["by_month"].get(12, 0.0), ob1=ob1)
    _SHADE81[key] = out
    return out


def case_gen81(h, en, blks, p, case, segs80, p80) -> dict:
    cfg = p["cases"][case]
    if cfg.get("base") == "v80":
        g = W.case_gen(h, en, segs80, p80, cfg["v80_case"])
        g = dict(g)
        g["case"] = case
        g["ob1_shade"] = {}
        return g
    ids = [b["id"] for b in blks]
    drop = tuple(b["id"] for b in blks if b["id"] in ("A_P", "A_L"))        # B7: OB-1 を移設した場合の参考値（C4a・C5a）
    sh = shading81(h, blks, case, ids, drop)
    y = PF.CLIMATE["pv_yield"]
    f_cp = en["f_cp"]
    gens = {b["id"]: b["kwp"] * y * f_cp * (1 - sh["segs"][b["id"]]["loss"]) for b in blks}
    cp_gen = en["cp_gen"]
    cp_adj = cp_gen
    if abs(sh["cp_loss_delta"]) > 1e-12:
        cp_adj = cp_gen * (1 - sh["cp_loss_new"]) / (1 - sh["cp_loss_old"])
    add_gen = sum(gens.values())
    add_kwp = sum(b["kwp"] for b in blks)
    total = cp_adj + add_gen
    mult = total / cp_gen
    dm = sh["cp_dec_old"]
    r_dec = 1.0 + sum(b["kwp"] * (1 - 0.6 * sh["segs"][b["id"]]["dec"]) for b in blks) / (en["cp_kwp"] * (1 - 0.6 * dm))
    return dict(case=case, ids=ids, gens=gens, add_gen=add_gen, add_kwp=add_kwp, n_add=sum(b["n"] for b in blks), n_total=25 + sum(b["n"] for b in blks),
                kwp_total=en["cp_kwp"] + add_kwp, kwp_nameplate=25 * 0.41 + add_kwp, cp_gen_adj=cp_adj, total_gen=total, mult=mult, r_dec=r_dec,
                kwh_per_kwp=(add_gen / add_kwp if add_kwp else None), shade=sh, panel_area=sum(b["panel_area_m2"] for b in blks), ob1_shade=sh["ob1"], area_add=0.0)


# ------------------------------------------------------------------ PCS・蓄電池の差し替え（必ず戻す）
@contextlib.contextmanager
def pv_patch_ph(mult, cap_cp, cap_add):
    """PH: 既存分は PCS 9.5kW、増設分の直流はハイブリッド PCS の PV 入力（9.9kW）へ。"""
    orig = LS.pv_profile
    LS.pv_profile = lambda ctx, m: tuple(np.minimum(x, cap_cp) + np.minimum(x * (mult - 1.0), cap_add) for x in orig(ctx, m))
    try:
        yield
    finally:
        LS.pv_profile = orig


@contextlib.contextmanager
def battery_patch(c, dB):
    """c["_b0"]["spec"]["battery"]["nominal_kwh"] を一時的に 42＋ΔB にする。停電予約 21kWh は不変（B15）。"""
    bt = c["_b0"]["spec"]["battery"]
    old = bt["nominal_kwh"]
    try:
        bt["nominal_kwh"] = old + dB
        yield
    finally:
        bt["nominal_kwh"] = old


def _pcs_patch(mult, opt):
    if "add" in opt:
        return pv_patch_ph(mult, opt["cp"], opt["add"])
    return W.pv_patch(mult, opt["cp"])


def life81(c, mult, opt, dB=0, fac=None) -> dict:
    """S2（個別空調・家全体）。PCS 案 opt・蓄電池増設 dB。unused＝充電−放電/η（日をまたぐ融通を表せない分）。"""
    an, (kh, kc, kq, vk) = fac or W._s2_factors(c)
    eta = c["_b0"]["spec"]["battery"]["eff"]
    with V._patched(kh, kc, kq, vk), _pcs_patch(mult, opt), battery_patch(c, dB):
        res = LS.simulate("S66", c["_b0"])
    row = W._s66_row(res)
    row["hvac_kwh"] = float(an["total"])
    row["unused"] = max(row["charge"] - row["batt"] / eta, 0.0)
    row["eff_curtail"] = row["curtail"] + row["unused"]
    return row


def outage81(c, r_dec, dB=0) -> dict:
    """7 章: v8.0 outage_calc と同じ貪欲法に蓄電池の増設 dB を足す（E は dB×factor_cold だけ増える）。"""
    o = V.outage_units(c, "B")
    cfg = c["cfg"]
    bs = c["bs"]
    E, days, D, cap_kw = o["E"] + dB * bs["factor_cold"], o["days"], o["D"], o["cap_kw"]
    og = LS.outage(c)
    pv = dict(zero=0.0, cloudy=og["pv_cloudy"] * r_dec, avg=og["pv_avg"] * r_dec)
    S_w = {w: (E + v * days) / days - D for w, v in pv.items()}
    zl = V.zone_loads(c, "B")
    by = {}
    for w in pv:
        tot = kw = 0.0
        rooms = []
        for z in cfg["outage"]["priority"]:
            nu = next(r["n_units"] for r in zl if r["zone"] == z)
            e = o["e_kwh_day"][z]
            ak = e / 24 * 1.5
            if tot + e <= S_w[w] + 1e-9 and kw + ak <= cap_kw + 1e-9:
                tot += e
                kw += ak
                rooms.append((z, nu))
        by[w] = dict(n_units=sum(nu for _, nu in rooms), rooms=[z for z, _ in rooms], used_kwh=tot, margin=S_w[w] - tot)
    nom = c["spec"]["battery"]["nominal_kwh"] + dB
    d_mode = bs["rows"]["D"]["kwh"]
    net = d_mode - bs["pv"]["carport"]["cloudy"] * r_dec
    cloudy_days = (max(nom * bs["factor_cold"] - bs["fixed_kwh"], 0.0) / net) if net > 0 else None
    return dict(by=by, E=E, days=days, D=D, cap_kw=cap_kw, S_w=S_w, pv=pv, cloudy_days=cloudy_days, r_dec=r_dec, h48=E / D * 24, dB=dB)


# ------------------------------------------------------------------ 法規・離隔・柱・雨よけ
def legal81(h, roof) -> dict:
    sm = HL.summary(h)
    cp_area = (h.carport[2] - h.carport[0]) * (h.carport[3] - h.carport[1]) / 1e6
    lim = h.spec["site"]["coverage_limit"]
    add = roof["area"]
    cov = (sm["building_area"] + cp_area + add) / sm["site_area"]
    P = roof["whole"]
    eff = P.buffer(-1000, join_style=2).area / 1e6 if not P.is_empty else 0.0       # 参考: 開放性の高い屋根の 1m 後退（令 2 条 1 項 2 号。判定には使わない）
    cov_rel = (sm["building_area"] + eff) / sm["site_area"]
    return dict(coverage=cov, coverage_c0=(sm["building_area"] + cp_area) / sm["site_area"], coverage_relaxed=cov_rel, margin_m2=lim * sm["site_area"] - (sm["building_area"] + cp_area + add),
                add_area=add, limit=lim, site_area=sm["site_area"], building_area=sm["building_area"], cp_area=cp_area, far=sm["far"])


def _roof_underside(h, y):
    cp = h.spec["exterior"]["carport"]
    return cp["h"] + (y - h.carport[1]) * TAN3          # FGL からの屋根下端


def clearance81(h, p, case, roof, segs80, gens_ids) -> dict:
    g = p["gates"]
    add = roof["add"]
    pad = box(*h.spec["battery"]["pad"])
    top = h.spec["battery"]["base_z"] + h.spec["battery"]["height"]
    res = dict(g2=None, g3=None, g6=None, g6_note="該当なし", g7=None, g8=None)
    if add is None or add.is_empty:
        res.update(g2_ok=True, g3_ok=True, g6_ok=True, g7_ok=True, g8_ok=True)
        return res
    d = add.distance(pad)
    res["g2"] = d
    res["g2_ok"] = d >= g["ob1_carport"] - 1e-6
    # G3: 歩行面（アプローチ ∩ 追加屋根）の有効高さ。屋根下端は y とともに高くなるので、重なりの最南端で最小
    walk = add.intersection(h.approach.buffer(0))
    best = _roof_underside(h, walk.bounds[1]) if not walk.is_empty else 1e9
    # 北の追加区画（S1・S2）は v8.0 の関数（段の天端を含む）
    for sid in p["cases"][case].get("add_segments", []) or []:
        s = next(q for q in segs80 if q["id"] == sid)
        best = min(best, W.min_headroom(h, s)["value"])
    if p["cases"][case].get("base") == "v80":
        for s in segs80:
            if s["id"] in gens_ids:
                best = min(best, W.min_headroom(h, s)["value"])
    res["g3"] = best if best < 1e8 else None
    res["g3_ok"] = best >= g["headroom_min"] - 1e-6 if best < 1e8 else True
    # G6: OB-1 天端と、パッドの上の屋根下端の最小値
    over = add.intersection(pad)
    if not over.is_empty:
        ymin = over.bounds[1]
        diff = _roof_underside(h, ymin) - top
        res["g6"] = diff
        res["g6_note"] = f"{diff:.1f}"
        res["g6_ok"] = diff >= g["ob1_top_clear"] - 1e-6
    else:
        res["g6_ok"] = True
    # G7: 門扉の天端と y_gate での屋根下端
    gate_hit = [lv for lv in h.gate_leaves if add.buffer(1.0).intersects(LineString([(lv[1], lv[3]), (lv[2], lv[3])]))]
    if gate_hit:
        under = _roof_underside(h, h.y_gate)
        dd = min(under - lv[4] for lv in gate_hit)
        res["g7"] = dd
        res["g7_ok"] = dd >= g["gate_clear"] - 1e-6
    else:
        res["g7_ok"] = True
    # G8: 敷地境界との距離
    db = add.distance(h.site.exterior)
    res["g8"] = db
    res["g8_ok"] = db >= g["boundary_min"] - 1e-6
    return res


def _extra_post_hit(h, pt) -> list:
    P = Point(pt)
    hit = []
    st = h.spec["battery"]["step"]
    if P.intersects(box(*st)):
        hit.append("点検ステップ")
    gd = LineString(h.spec["battery"]["guard"]).buffer(100)
    if P.intersects(gd):
        hit.append("ガードパイプ")
    if P.intersects(box(*h.delivery_box)):
        hit.append("宅配ボックス")
    if any(P.intersects(box(*r)) for r in h.gate_piers):
        hit.append("門柱")
    return hit


def posts81(h, p, p80, case, segs80) -> dict:
    cfg = p["cases"][case]
    pts = []
    if cfg.get("base") != "v80":
        skip = {tuple(q) for q in p["posts_skip_c4b"]} if cfg["west"] == "hole" else set()
        pts += [(tuple(q), "W") for q in p["posts"] if tuple(q) not in skip]
        for sid in cfg["add_segments"]:
            s = next(q for q in segs80 if q["id"] == sid)
            pts += [(tuple(q), sid) for q in s["posts"]]
    bat_pad = h.spec["battery"]["pad"]
    gx0, gx1 = h.spec["exterior"]["gate_person_x"]
    swing = box(gx0, h.y_gate, gx1, h.y_gate + (gx1 - gx0))
    out = []
    for k, (pt, seg) in enumerate(pts, 1):
        def okp(q):
            r = W._post_ok(h, p80, q, bat_pad, swing)
            ex = _extra_post_hit(h, q)
            return not r["hit"] and not ex, r["hit"] + ex
        ok, hit = okp(pt)
        fin, moved = pt, 0
        if not ok:
            done = False
            for step in range(1, 11):
                for sgn in (1, -1):
                    q = (pt[0], pt[1] + sgn * 300 * step)
                    if okp(q)[0]:
                        fin, moved, ok, done = q, sgn * 300 * step, True, True
                        break
                if done:
                    break
        out.append(dict(case=case, seg=seg, no=k, x=fin[0], y=fin[1], x0=pt[0], y0=pt[1], moved=moved, ok=ok, hit=hit))
    rows_y = (-10445.0, -7400.0, -4445.0)
    byrow = {}
    for q in out:
        key = min(rows_y, key=lambda r: abs(r - q["y"])) if q["seg"] == "W" else ("S", q["seg"], q["y"])
        byrow.setdefault(key, []).append(q["x"])
    span = max((max(abs(b - a) for a, b in zip(sorted(xs), sorted(xs)[1:])) for xs in byrow.values() if len(xs) > 1), default=0.0)
    cant = 0.0
    if out:
        cant = 300.0
        if any(q["seg"] != "W" for q in out):
            cant = 1300.0
    return dict(posts=out, n=len(out), span_max=span, cantilever_max=cant, ok=all(q["ok"] for q in out), moved=sum(1 for q in out if q["moved"]),
                g5=(all(q["ok"] for q in out) and span <= p["gates"]["span_max"] + 1e-6 and cant <= p["gates"]["cantilever_max"] + 1e-6))


def rain81(h, roof) -> dict:
    cover = unary_union([box(*h.carport)] + ([roof["add"]] if roof["add"] is not None else []) + [box(*r) for r in h.canopies])
    gate = LineString(list(h.approach_line.coords) + [(6800, -2245)])
    car = LineString([(6590, -4645), (6590, -2245)])
    under = h.approach.buffer(0).intersection(roof["add"]).area / 1e6 if roof["add"] is not None else 0.0
    return dict(gate=gate.difference(cover).length / 1000.0, car=car.difference(cover).length / 1000.0, gate_total=gate.length / 1000.0,
                car_total=car.length / 1000.0, covered_walk_m2=under)


def cost81(p, g, area_add) -> dict:
    gg = dict(g)
    gg["area_add"] = area_add
    cr = W.cost_rows(dict(cost_man=p["cost_man"]), gg, 0.0)
    return cr


# ------------------------------------------------------------------ 税（売電収入の課税。2026 年時点の一般論の【仮定】。税理士確認が必要）
LEVEL_JP = dict(low="低", mid="中", high="高")


def marginal_rates(tx, level=None, exempt_income_tax=False) -> dict:
    """売電所得 1 円あたりの限界税率: 所得税×(1+復興 2.1%)＋住民税 10%＋国保の所得割（household_v71 の率）。"""
    lv = level or tx["level"]
    it = 0.0 if exempt_income_tax else tx["income_tax_levels"][lv] * (1.0 + tx["recon"])
    return dict(income=it, resident=tx["resident"], kokuho=tx["kokuho_rate"], total=it + tx["resident"] + tx["kokuho_rate"])


def tax_schedule(tx, revenue_yen, dep_pv_man, dep_conn_man, dep_batt_man, level=None, exempt=None, loss_offset=None, fixed_rate=None, years=20) -> list:
    """売電の年次の収支（20 年）: 収入・経費（按分した減価償却・保険・保守・償却資産税）・所得・税（所得税＋復興＋住民税＋国保増）。
    雑所得（既定）は赤字を他の所得と通算できない（所得の下限 0）。loss_offset=True は事業所得・不動産所得として通算できる場合の参考。"""
    lv = level or tx["level"]
    ex = tx["exempt_applicable"] if exempt is None else exempt
    lo = tx["loss_offset"] if loss_offset is None else loss_offset
    fr = tx["fixed_asset_rate"] if fixed_rate is None else fixed_rate
    rows = []
    base_man = dep_pv_man + dep_conn_man
    for t in range(1, years + 1):
        dep = (dep_pv_man / tx["life_pv_years"] if t <= tx["life_pv_years"] else 0.0) + (dep_conn_man / tx["life_equip_years"] if t <= tx["life_equip_years"] else 0.0) + dep_batt_man / years
        book = max(base_man * (1 - (t - 1) / tx["life_pv_years"]), 0.0)
        other = (tx["insurance_rate"] + tx["maintenance_rate"]) * base_man + fr * book
        exp_yen = (dep + other) * 1e4
        inc = revenue_yen - exp_yen
        taxable = inc if lo else max(inc, 0.0)
        no_it = ex and inc <= tx["exempt_limit_man"] * 1e4
        mr = marginal_rates(tx, lv, exempt_income_tax=no_it)
        t_inc = taxable * tx["income_tax_levels"][lv] if not no_it else 0.0
        t_rec = taxable * tx["income_tax_levels"][lv] * tx["recon"] if not no_it else 0.0
        t_res = taxable * mr["resident"]
        t_kok = taxable * mr["kokuho"]
        tot = t_inc + t_rec + t_res + t_kok
        rows.append(dict(year=t, revenue=revenue_yen, depreciation=dep * 1e4, other=other * 1e4, expense=exp_yen, income=inc, taxable=taxable, income_tax=t_inc, recon=t_rec,
                         resident=t_res, kokuho=t_kok, tax=tot, after_tax=revenue_yen - tot))
    return rows


# ------------------------------------------------------------------ 経済性の評価（方式 A〜D・PCS・ΔB・売電単価・蓄電池単価・税）
def scn_default(p) -> dict:
    tx = p["tax"]
    return dict(sun=0.45, p=p["export"]["price"], u=p["battery_add"]["unit_man_per_kwh"], pv_unit=p["cost_man"]["pv_per_kwp"], scale=1.0, taxed=True,
                level=tx["level"], exempt=tx["exempt_applicable"], loss_offset=tx["loss_offset"], fixed_rate=tx["fixed_asset_rate"])


def pcs_cost_man(p, pcs) -> float:
    cm = p["cost_man"]
    return {"P95": 0.0, "P99": cm["pcs_swap"], "PH": cm["ph_wiring"]}[pcs]


def evaluate(D, case, mode, pcs, dB, scn, sched=False) -> dict:
    """1 つの選択肢の 20 年の収支。基準＝C0・方式 A・P95・ΔB 0。"""
    p = D["p"]
    S = D["sims"][scn["sun"]]
    ref = S[("C0", "P95", 0)]
    use_dB = dB if mode in ("C", "D") else 0
    use_pcs = pcs if mode in ("A", "B", "D") else "P95"
    r = S[(case, use_pcs, use_dB)]
    r0 = S[(case, use_pcs, 0)]
    buy_cut = ref["grid"] - r["grid"]
    sale = 0.0
    if mode == "B":
        sale = r["curtail"]
    elif mode == "D":
        sale = r["eff_curtail"]
    price = scn["p"]
    gain = buy_cut * LS.PRICES["kwh_yen"] + sale * price
    g = D["gens"][case]
    sc = scn["scale"]
    cm = p["cost_man"]
    incr = W.pv_incr_man(dict(add_kwp=g["add_kwp"], panel_area=g["panel_area"]), scn["pv_unit"], cm["poly_per_m2"], 0.0, sc)
    pcs_c = pcs_cost_man(p, use_pcs) * sc
    conn = cm["grid_connect"] * sc if mode in ("B", "D") else 0.0
    ba = p["battery_add"]
    dis = r["batt"] - r0["batt"]
    cyc = dis / (use_dB * 0.9) if use_dB > 0 else 0.0
    life = min(float(ba["life_years"]), ba["cycles"] / cyc) if cyc > 1e-9 else float(ba["life_years"])
    batt20 = scn["u"] * use_dB * 20.0 / life * sc if use_dB else 0.0
    batt0 = scn["u"] * use_dB * sc
    years = p["decide"]["years"]
    net_pre = gain * years / 1e4 - (incr + pcs_c + conn + batt20)
    cost_init = incr + pcs_c + conn + batt0
    tax_total, sch = 0.0, None
    if scn["taxed"] and sale > 0:
        share = min(sale / r["pv"], 1.0) if r["pv"] > 0 else 0.0
        sch = tax_schedule(p["tax"], sale * price, (incr + pcs_c) * share, conn, batt20 * share, scn["level"], scn["exempt"], scn["loss_offset"], scn["fixed_rate"], years)
        tax_total = sum(x["tax"] for x in sch) / 1e4
    net_after = net_pre - tax_total
    upper = min(buy_cut + r["unused"] * ba_eff(D), ref["grid"]) if use_dB else buy_cut
    inc_cut = (r0["grid"] - r["grid"]) if use_dB else 0.0
    inc_cut_upper = min(inc_cut + r["unused"] * ba_eff(D), r0["grid"]) if use_dB else 0.0
    o = D["outage"][(case, use_dB)]
    out = dict(case=case, mode=mode, pcs=use_pcs, dB=use_dB, p=price, u=scn["u"], buy_cut=buy_cut, sale=sale, gain_yen=gain, incr=incr, pcs_cost=pcs_c, conn=conn, batt20=batt20, batt0=batt0,
               cost_init=cost_init, net_pre=net_pre, tax_total=tax_total, net_after=net_after, dis=dis, cycles=cyc, life=life, unused=r["unused"], buy_cut_upper=upper,
               inc_cut=inc_cut, inc_cut_upper=inc_cut_upper, n_zero=o["by"]["zero"]["n_units"], n_cloudy=o["by"]["cloudy"]["n_units"], n_avg=o["by"]["avg"]["n_units"], cloudy_days=o["cloudy_days"], h48=o["h48"],
               d_ok=o["h48"] >= D["req_h_D"], grid=r["grid"], curtail=r["curtail"], eff_curtail=r["eff_curtail"], pv=r["pv"])
    gain_after = gain - tax_total * 1e4 / years
    out["payback_pre"] = cost_init * 1e4 / gain if gain > 1e-9 else None
    out["payback_after"] = cost_init * 1e4 / gain_after if gain_after > 1e-9 else None
    out["batt_value_yen_per_kwh"] = (LS.PRICES["kwh_yen"] * ba_eff(D) - batt20 * 1e4 / (years * dis)) if (use_dB and dis > 1e-9) else None
    if sched:
        out["sched"] = sch
    return out


def ba_eff(D) -> float:
    return D["eta"]


def _bisect(f, lo, hi, it=60):
    """f が単調増加で f(lo)<0<f(hi) のとき根。範囲外は None。"""
    flo, fhi = f(lo), f(hi)
    if flo >= 0:
        return lo
    if fhi < 0:
        return None
    for _ in range(it):
        mid = (lo + hi) / 2
        if f(mid) >= 0:
            hi = mid
        else:
            lo = mid
    return hi


def best_pcs(D, case, mode, dB, scn, metric):
    opts = ("P95", "P99", "PH") if mode in ("A", "B") else ("P95", "PH")
    best = None
    for pc in opts:
        e = evaluate(D, case, mode, pc, dB, scn)
        if best is None or e[metric] > best[metric] + 1e-9:
            best = e
    return best


def breakeven_row(D, case, dB, price, base_scn=None) -> dict:
    """10.6: 損益分岐。税引前（仕様書の式）と税引後（数値で解く）。"""
    p = D["p"]
    scn = dict(base_scn or scn_default(p))
    scn["p"] = price
    yrs = p["decide"]["years"]
    conn = p["cost_man"]["grid_connect"]
    a95 = evaluate(D, case, "A", "P95", 0, scn)
    b95 = evaluate(D, case, "B", "P95", 0, scn)
    c = evaluate(D, case, "C", "P95", dB, scn)
    out = dict(case=case, dB=dB, p=price)
    sale95 = b95["sale"]
    out["p_star_BA_P95"] = conn * 1e4 / (sale95 * yrs) if sale95 > 0 else None
    out["p_star_BC"] = ((c["net_pre"] - a95["net_pre"] + conn) / (sale95 * yrs / 1e4)) if sale95 > 0 else None
    if out["p_star_BC"] is not None and out["p_star_BC"] <= 0:
        out["p_star_BC"] = 0.0

    def netB(pp, metric, mode="B", dd=0):
        s2 = dict(scn)
        s2["p"] = pp
        if mode == "B":
            return best_pcs(D, case, "B", 0, s2, metric)[metric]
        return best_pcs(D, case, "D", dd, s2, metric)[metric]

    for tag, metric in (("", "net_pre"), ("_tax", "net_after")):
        out["p_star_BA" + tag] = _bisect(lambda x: netB(x, metric) - a95[metric], 0.0, 200.0)
        out["p_star_BC" + tag] = _bisect(lambda x: netB(x, metric) - c[metric], 0.0, 200.0)
        nb = netB(price, metric)
        d_gain_c = c["inc_cut"] * LS.PRICES["kwh_yen"] * yrs / 1e4
        den = dB * yrs / c["life"] * 1.0
        # u*_CA: C の純益（電池費を除く）が A に並ぶ電池単価。u*_CB: B に並ぶ単価。税引後は C に売電がないので A・C は税引前と同じ
        out["u_star_CA" + tag] = (d_gain_c / den) if den > 0 else None
        gB = nb - a95[metric]
        v = (d_gain_c - gB) / den if den > 0 else None
        out["u_star_CB" + tag] = v if (v is not None and v > 0) else None
        # u*_DB: D（P95 または PH の良い方）が B に並ぶ単価（数値）
        def fD(u):
            s2 = dict(scn)
            s2["u"] = u
            return best_pcs(D, case, "D", dB, s2, metric)[metric] - nb
        if fD(0.0) < 0:
            out["u_star_DB" + tag] = None
        else:
            r = _bisect(lambda u: -fD(u), 0.0, 100.0)
            out["u_star_DB" + tag] = r
    # 楽観上限（日をまたぐ融通が完全）の u*_CA
    d_up = c["inc_cut_upper"] * LS.PRICES["kwh_yen"] * yrs / 1e4
    den = dB * yrs / c["life"]
    out["u_star_upper"] = (d_up / den) if den > 0 else None
    return out


# ------------------------------------------------------------------ 推奨（純粋関数）
def decide81(rows, p, metric="net_after") -> dict:
    """11 章の数値規則。rows は [{case, mode, pcs, dB, gates, add_kwp, net_pre, net_after, n_zero, n_cloudy, n_avg, h48, cost_init, poly_total, wet_gate, wet_gate_c0}...]。
    必須: G1〜G8 すべて適合・レジリエンスが C0 より悪化しない（曇天 ≧ C0、h48 ≧ 48）。R1 経済・R2 レジリエンス（日射ゼロ 1 台以上）・R3 売電なし（方式 A）。"""
    d = p["decide"]
    rows = [dict(r) for r in rows]
    base = next(r for r in rows if r["case"] == "C0" and r["mode"] == "A")
    cand = [r for r in rows if all(r["gates"].values()) and r["n_cloudy"] >= base["n_cloudy"] and r["n_zero"] >= base["n_zero"] and r["h48"] >= d["h48_min"]]

    def pick(rs):
        if not rs:
            return None
        mx = max(r[metric] for r in rs)
        near = [r for r in rs if r[metric] >= mx - d["tie_man"]]
        return min(near, key=lambda r: (r["add_kwp"], r["dB"], r["cost_init"], r["case"], r["mode"], r["pcs"]))
    r1 = pick(cand)
    r2 = pick([r for r in cand if r["n_zero"] >= d["resilience_zero_min"]])
    r3 = pick([r for r in cand if r["mode"] == "A"])
    pre1 = pick_by(cand, "net_pre")
    per_m = {}
    for r in cand:
        if r["case"] != "C0" and r["mode"] == "A" and r["pcs"] == "P95":
            red = r["wet_gate_c0"] - r["wet_gate"]
            per_m[r["case"]] = (r["poly_total"] / red) if red > 1e-9 else None
    ok = {k: v for k, v in per_m.items() if v is not None}
    rain = min(ok, key=lambda k: (ok[k], k)) if ok else None
    return dict(candidates=sorted({(r["case"]) for r in cand}), r1=r1, r2=r2, r3=r3, r1_pre=pre1,
                resilience_cost=(r1[metric] - r2[metric]) if (r1 and r2) else None, rain_pick=rain, per_m=per_m)


def pick_by(cand, metric, tie=1.0):
    if not cand:
        return None
    mx = max(r[metric] for r in cand)
    near = [r for r in cand if r[metric] >= mx - tie]
    return min(near, key=lambda r: (r["add_kwp"], r["dB"], r["cost_init"], r["case"], r["mode"], r["pcs"]))


def option_rows(D, scn) -> list:
    """決定用の行（ケース × 方式 × PCS × ΔB）。"""
    steps = [s for s in D["p"]["battery_add"]["steps"] if s > 0]
    rows = []
    for case in CASES:
        gates = D["gates"][case]
        combos = [("A", "P95", 0)] + [("B", pc, 0) for pc in ("P95", "P99", "PH")] + [("C", "P95", s) for s in steps] + [("D", pc, s) for s in steps for pc in ("P95", "PH")]
        for mode, pc, dB in combos:
            e = evaluate(D, case, mode, pc, dB, scn)
            e["gates"] = gates
            e["add_kwp"] = D["gens"][case]["add_kwp"]
            e["poly_total"] = D["costs"][case]["total_poly"] * scn["scale"]
            e["wet_gate"] = D["rain"][case]["gate"]
            e["wet_gate_c0"] = D["rain"]["C0"]["gate"]
            rows.append(e)
    return rows


def surplus_rows(D) -> list:
    """10.4: ケース × 方式 × PCS × ΔB × 売電単価 × 蓄電池単価の全行（税引前・税引後・レジリエンス）。"""
    p = D["p"]
    base = scn_default(p)
    ba = p["battery_add"]
    steps = [s for s in ba["steps"] if s > 0]
    rows = []
    for case in CASES:
        for pc in ("P95", "P99", "PH"):
            rows.append(evaluate(D, case, "A", pc, 0, dict(base)))
        for pc in ("P95", "P99", "PH"):
            for pr in p["export"]["prices"]:
                rows.append(evaluate(D, case, "B", pc, 0, dict(base, p=pr)))
        for s in steps:
            for u in ba["units"]:
                rows.append(evaluate(D, case, "C", "P95", s, dict(base, u=u)))
        for s in steps:
            for pc in ("P95", "PH"):
                for pr in p["export"]["prices"]:
                    for u in ba["units"]:
                        rows.append(evaluate(D, case, "D", pc, s, dict(base, p=pr, u=u)))
    return rows


def battery_rows(D) -> list:
    rows = []
    S = D["sims"][0.45]
    for case in CASES:
        r0 = S[(case, "P95", 0)]
        for s in D["p"]["battery_add"]["steps"]:
            r = S[(case, "P95", s)]
            o = D["outage"][(case, s)]
            dis = r["batt"] - r0["batt"]
            cyc = dis / (s * 0.9) if s else 0.0
            life = min(D["p"]["battery_add"]["life_years"], D["p"]["battery_add"]["cycles"] / cyc) if cyc > 1e-9 else float(D["p"]["battery_add"]["life_years"])
            rows.append(dict(case=case, dB=s, grid=r["grid"], buy_cut=S[("C0", "P95", 0)]["grid"] - r["grid"], curtail=r["curtail"], unused=r["unused"], eff_curtail=r["eff_curtail"],
                             charge=r["charge"], discharge=r["batt"], d_charge=r["charge"] - S[("C0", "P95", 0)]["charge"], d_discharge=r["batt"] - S[("C0", "P95", 0)]["batt"],
                             cycles=cyc, life=life, n_zero=o["by"]["zero"]["n_units"], n_cloudy=o["by"]["cloudy"]["n_units"], n_avg=o["by"]["avg"]["n_units"],
                             cloudy_days=o["cloudy_days"], h48=o["h48"], d_ok=o["h48"] >= D["req_h_D"]))
    return rows


# ------------------------------------------------------------------ 全体
_D: dict = {}
_ORIG = dict(pv_profile=LS.pv_profile, simulate_case=V.simulate_case, annual=V.annual, base_ctx=H76.base_ctx)
_NOM0 = None


def _sims_in_env(gens, p, want_extra=False):
    """H.env() の中で S2 を回す。戻り値: (sims, extra)。"""
    steps = p["battery_add"]["steps"]
    opts = p["pcs_options"]
    out, extra = {}, {}
    with H.env() as (hp, b):
        c = H76.case_ctx("S2", H.over76_of(hp))
        base = V.simulate_case(c, "B")                          # S66' を確定（パッチの前に）
        fac = W._s2_factors(c)
        for case in CASES:
            g = gens[case]
            for pn, opt in opts.items():
                if case == "C0" and pn != "P95":
                    # C0 の P99・PH は mult 1 なので P95 と同じ値だが、PCS 案の表のため計算する
                    pass
                out[(case, pn, 0)] = life81(c, g["mult"], opt, 0, fac)
            for s in steps:
                if s == 0:
                    continue
                for pn in ("P95", "PH"):
                    out[(case, pn, s)] = life81(c, g["mult"], opts[pn], s, fac)
        if want_extra:
            extra["base_s2"] = dict(grid=float(base["grid"]), demand=float(base["demand"]), total_yen=float(base["total_yen"]), curtail=float(base["curtail"]), hvac_kwh=float(V.annual(c, "B")["total"]))
            extra["chk_v80"] = W.life_s2_full(c, gens["C4b"]["mult"], opts["P95"]["cp"])
            extra["chk_v81"] = out[("C4b", "P95", 0)]
            outage = {}
            for case in CASES:
                for s in steps:
                    outage[(case, s)] = outage81(c, gens[case]["r_dec"], s)
            extra["outage"] = outage
            ouf = V.outage_units(c, "B")
            extra["out_ref"] = {w: dict(n_units=v["n_units"], rooms=list(v["rooms"])) for w, v in ouf["by_weather"].items()}
            extra["out_ref"]["calc80"] = W.outage_calc(c, 1.0)
            extra["out_ref"]["h48"] = ouf["h48"]
            extra["req_h_D"] = LS.OUTAGE["req_h"]["D"]
            extra["eta"] = c["spec"]["battery"]["eff"]
            extra["nom0"] = c["_b0"]["spec"]["battery"]["nominal_kwh"]
            extra["spec_nom"] = (c["spec"]["battery"]["nominal_kwh"], c["_b0"]["spec"]["battery"]["nominal_kwh"])
    return out, extra


def balance81(D, case, a, b0) -> dict:
    g = D["gens"][case]
    clip = g["mult"] * D["en"]["cp_gen"] - a["pv"]
    d_self, d_cur, d_loss = a["self"] - b0["self"], a["curtail"] - b0["curtail"], a["loss"] - b0["loss"]
    shade = g["cp_gen_adj"] - D["en"]["cp_gen"]                     # 増設屋根が既存パネルに落とす影（C4a・C5a のみ負）
    return dict(add=g["add_gen"], d_self=d_self, d_curtail=d_cur, d_loss=d_loss, clip=clip, shade_existing=shade,
                resid=d_self + d_cur + d_loss + clip - g["add_gen"] - shade)


def collect() -> dict:
    if "D" in _D:
        return _D["D"]
    global _NOM0
    h = House(ROOT)
    hl = PF.heat_load(h)
    en = PF.energy(h, hl)
    p = params()
    p80 = W.params()
    segs80 = W.segments(h, p80)
    rf = roofs(h, p, segs80)
    cb = case_blocks(h, p, segs80)
    gens = {c: case_gen81(h, en, cb[c], p, c, segs80, p80) for c in CASES}
    for c in CASES:
        gens[c]["area_add"] = rf[c]["area"]
    ctx = W.life_ctx()
    peaks = {c: W.peak_kw(ctx, gens[c]["mult"]) for c in CASES}
    leg = {c: legal81(h, rf[c]) for c in CASES}
    clr = {c: clearance81(h, p, c, rf[c], segs80, gens[c]["ids"]) for c in CASES}
    pst = {c: posts81(h, p, p80, c, segs80) for c in CASES}
    rn = {c: rain81(h, rf[c]) for c in CASES}
    costs = {c: cost81(p, gens[c], rf[c]["area"]) for c in CASES}
    pcs_now = h.spec["pv_self"]["pcs_kw"]["carport"]
    batt_pcs = h.spec["pv_self"]["pcs_kw"]["battery"]
    pcs_limit = h.spec["pv_self"]["pcs_limit_kw"]
    gates = {}
    for c in CASES:
        k = clr[c]
        gates[c] = dict(G1=leg[c]["coverage"] <= leg[c]["limit"] + 1e-12, G2=k["g2_ok"], G3=k["g3_ok"], G4=pcs_now <= batt_pcs + 1e-9 and pcs_now + batt_pcs <= pcs_limit + 1e-9,
                        G5=pst[c]["g5"] if c not in ("C0",) else True, G6=k["g6_ok"], G7=k["g7_ok"], G8=k["g8_ok"])
        if p["cases"][c].get("base") == "v80":
            gates[c]["G5"] = True
    base_sims, extra = _sims_in_env(gens, p, want_extra=True)
    sims = {0.45: base_sims}
    for sv in p["sens"]["sunshine"]:
        if abs(sv - 0.45) < 1e-9:
            continue
        with W.sunshine(sv):
            s2, _ = _sims_in_env(gens, p, want_extra=False)
        sims[sv] = s2
    D = dict(h=h, en=en, p=p, p80=p80, segs80=segs80, roofs=rf, blocks=cb, gens=gens, peaks=peaks, leg=leg, clr=clr, posts=pst, rain=rn, costs=costs, gates=gates,
             sims=sims, pcs_now=pcs_now, batt_pcs=batt_pcs, pcs_limit=pcs_limit, d0=LS._existing_d0(), layouts=layouts(p), **extra)
    D["s2c"] = {c: base_sims[(c, "P95", 0)] for c in CASES}
    D["rows"] = option_rows(D, scn_default(p))
    D["dec"] = decide81(D["rows"], p, "net_after")
    D["dec_pre"] = decide81(D["rows"], p, "net_pre")
    D["surplus"] = surplus_rows(D)
    D["battery"] = battery_rows(D)
    D["breakeven"] = [breakeven_row(D, c, s, pr) for c in CASES for s in p["battery_add"]["steps"] if s > 0 for pr in p["export"]["prices"]]
    D["sens"] = sens81(D)
    D["checks"] = checks81(D)
    _D["D"] = D
    return D


def sens81(D) -> list:
    """11 章: 推奨 R1/R2/R3 の感度（売電単価・蓄電池単価・費用 ±30%・PV 単価・日照率・税）。"""
    p = D["p"]
    base = scn_default(p)
    tx = p["tax"]
    out = []

    def run(label, **kw):
        scn = dict(base)
        scn.update(kw)
        rows = option_rows(D, scn)
        d = decide81(rows, p, "net_after" if scn["taxed"] else "net_pre")
        dp = decide81(rows, p, "net_pre")

        def nm(r):
            return None if r is None else f"{r['case']}・{r['mode']}・{r['pcs']}" + (f"・+{r['dB']}" if r["dB"] else "")
        out.append(dict(label=label, r1=nm(d["r1"]), r1_net=d["r1"]["net_after" if scn["taxed"] else "net_pre"] if d["r1"] else None, r1_pre=nm(dp["r1"]),
                        r1_pre_net=dp["r1"]["net_pre"] if dp["r1"] else None, r2=nm(d["r2"]), r2_net=d["r2"]["net_after" if scn["taxed"] else "net_pre"] if d["r2"] else None,
                        r3=nm(d["r3"]), r3_net=d["r3"]["net_after" if scn["taxed"] else "net_pre"] if d["r3"] else None, res_cost=d["resilience_cost"]))
    run("基準（p 8.5・u 15・費用 ±0・PV 20・日照率 0.45・限界税率 中・特例なし）")
    run("税なし（税引前）", taxed=False)
    for pr in p["export"]["prices"]:
        if abs(pr - p["export"]["price"]) > 1e-9:
            run(f"売電単価 {pr:g} 円/kWh", p=pr)
    for u in p["battery_add"]["units"]:
        if abs(u - p["battery_add"]["unit_man_per_kwh"]) > 1e-9:
            run(f"蓄電池単価 {u:g} 万円/kWh", u=u)
    run("費用 −30%", scale=1 - p["cost_man"]["tol"])
    run("費用 +30%", scale=1 + p["cost_man"]["tol"])
    for pv in p["sens"]["pv_per_kwp"]:
        if abs(pv - p["cost_man"]["pv_per_kwp"]) > 1e-9:
            run(f"PV 単価 {pv:g} 万円/kWp", pv_unit=pv)
    for sv in p["sens"]["sunshine"]:
        if abs(sv - 0.45) > 1e-9:
            run(f"日照率 {sv:.2f}", sun=sv)
    for lv in ("low", "mid", "high"):
        if lv != tx["level"]:
            run(f"限界税率 {LEVEL_JP[lv]}（所得税 {tx['income_tax_levels'][lv] * 100:.0f}%）", level=lv)
    run("申告不要の特例が使える場合（所得税なし。住民税・国保は課税）", exempt=True)
    run("事業所得・不動産所得（赤字を通算できる）", loss_offset=True)
    run("償却資産税 1.4%（事業用扱い）", fixed_rate=tx["fixed_asset_rate_business"])
    for pr in p["export"]["prices"]:
        for lv in ("low", "high"):
            run(f"売電単価 {pr:g}・限界税率 {LEVEL_JP[lv]}", p=pr, level=lv)
    return out


def checks81(D) -> list:
    L = []

    def add(no, item, value, crit, ok):
        L.append(dict(no=no, item=item, value=value, crit=crit, ok=bool(ok)))
    p, G, en, rf, h = D["p"], D["gens"], D["en"], D["roofs"], D["h"]
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    add("K01", "DEFAULTS = spec.yaml の pv_carport_v81", "一致" if spec.get("pv_carport_v81") == DEFAULTS else "不一致", "完全一致", spec.get("pv_carport_v81") == DEFAULTS)
    RF = box(*p["red_frame"])
    ok2 = abs(RF.area / 1e6 - 87.328) < 1e-3 and abs(p["red_frame"][1] - h.y_gate) < 1e-3 and tuple(p["red_frame"]) [0] == p["west"][0] and p["red_frame"][2] == h.carport[2] and p["red_frame"][3] == h.carport[3]
    add("K02", "赤枠 RF の座標と面積", f"{RF.area / 1e6:.3f} m²", "87.328", ok2)
    ar = {c: rf_["area"] for c, rf_ in rf.items()}
    ok3 = all(abs(ar[c] - v) < 1e-3 for c, v in (("C4a", 33.648), ("C4b", 19.078), ("C5a", 45.762), ("C5b", 31.192)))
    add("K03", "追加屋根の面積", " / ".join(f"{c} {ar[c]:.3f}" for c in NEW_CASES), "33.648/19.078/45.762/31.192", ok3)
    exp4 = dict(C4a=(14, 5.74), C4b=(6, 2.46), C5a=(18, 7.38), C5b=(10, 4.10))
    ok4 = all(G[c]["n_add"] == n and abs(G[c]["add_kwp"] - k) < 1e-9 for c, (n, k) in exp4.items())
    worst, inside = 0.0, True
    exist = []
    for c in NEW_CASES:
        pn = [(b["id"], box(*q)) for b in D["blocks"][c] for q in b["panels"]]
        for i in range(len(pn)):
            for j in range(i + 1, len(pn)):
                worst = max(worst, pn[i][1].intersection(pn[j][1]).area / 1e6)
        for b in D["blocks"][c]:
            reg = box(*b["region"]) if "region" in b and b.get("kind") not in (None,) and isinstance(b.get("region"), tuple) and len(b["region"]) == 4 and b["id"] in ("A_P", "A_L", "BN", "BW") else box(*b["rect"])
            for q in b["panels"]:
                inside = inside and reg.buffer(1e-6).contains(box(*q))
        if c.endswith("b"):
            hole = box(*p["hole"])
            for b in D["blocks"][c]:
                if b["id"] in ("BN", "BW"):
                    for q in b["panels"]:
                        worst = max(worst, box(*q).intersection(hole).area / 1e6)
    add("K04", "枚数・kWp・パネルの重なり・内側・穴", f"{'・'.join(f'{c} {G[c]['n_add']}枚' for c in NEW_CASES)}・重なり {worst:.1e}", "14/6/18/10・重なり<1e-6", ok4 and worst < 1e-6 and inside)
    add("K05", "C0 の合計発電 = cp_gen", f"{G['C0']['total_gen']:.4f}", f"{en['cp_gen']:.4f}", abs(G["C0"]["total_gen"] - en["cp_gen"]) < 1e-6)
    with open(ROOT / "docs" / "pv_walkway" / "v80_cases.csv", encoding="utf-8") as f:
        rows80 = {r[0]: r for r in list(csv.reader(f))[1:]}
    r3 = rows80["C3"]
    s2 = D["s2c"]
    ok6 = abs(G["C3"]["add_gen"] - float(r3[5])) <= 0.1 and abs(G["C3"]["total_gen"] - float(r3[6])) <= 0.1 and abs(s2["C3"]["grid"] - float(r3[15])) <= 0.1 and abs(s2["C3"]["curtail"] - float(r3[16])) <= 0.1
    add("K06", "C3 が v8.0 の C3 行と一致", f"増設 {G['C3']['add_gen']:.1f}・買電 {s2['C3']['grid']:.1f}", f"v80 {r3[5]}・{r3[15]}", ok6)
    exp7 = dict(C4a=5993, C4b=2574, C5a=7698, C5b=4279)
    ok7 = all(abs(G[c]["add_gen"] / v - 1) <= 0.01 and 1000 <= G[c]["kwh_per_kwp"] <= 1060 for c, v in exp7.items())
    add("K07", "増設発電 ±1%・kWh/kWp 1,000〜1,060", " / ".join(f"{c} {G[c]['add_gen']:,.0f}" for c in NEW_CASES), "5,993/2,574/7,698/4,279", ok7)
    exp8 = dict(C4a=10709.2, C4b=11813.4, C5a=10283.4, C5b=11237.2)
    order = ("C0", "C4b", "C3", "C5b", "C4a", "C5a")
    ok8 = all(abs(s2[c]["grid"] - v) <= 0.5 for c, v in exp8.items()) and all(s2[a]["grid"] >= s2[b]["grid"] - 1e-9 for a, b in zip(order, order[1:]))
    add("K08", "S2 買電（A・P95・ΔB 0）", " / ".join(f"{c} {s2[c]['grid']:,.1f}" for c in NEW_CASES), "10,709.2/11,813.4/10,283.4/11,237.2（±0.5）・単調", ok8)
    worstb = max(abs(balance81(D, c, s2[c], s2["C0"])["resid"]) for c in CASES[1:])
    add("K09", "増設発電の行き先の保存", f"最大残差 {worstb:.3f} kWh", "< 0.5", worstb < 0.5)
    S = D["sims"][0.45]
    dg = max(abs(S[(c, pn, 0)]["grid"] - S[(c, "P95", 0)]["grid"]) for c in CASES for pn in ("P99", "PH"))
    clipph = max(abs(G[c]["mult"] * en["cp_gen"] - S[(c, "PH", 0)]["pv"]) for c in CASES)
    ok10 = dg < 0.5 and clipph < 1e-6 and abs(S[("C4a", "PH", 0)]["curtail"] - 6167) <= 1 and abs(S[("C5b", "PH", 0)]["curtail"] - 4993) <= 1
    add("K10", "PH・P99 は買電を変えない・PH の頭打ち 0", f"買電差 {dg:.3f}・頭打ち {clipph:.1e}・PH 抑制 C4a {S[('C4a', 'PH', 0)]['curtail']:.0f}・C5b {S[('C5b', 'PH', 0)]['curtail']:.0f}", "<0.5・0・6,167・4,993", ok10)
    d0 = abs(D["chk_v80"]["grid"] - D["chk_v81"]["grid"])
    mono = all(S[(c, "P95", a)]["grid"] >= S[(c, "P95", b)]["grid"] - 1e-9 for c in CASES for a, b in ((0, 42), (42, 84), (84, 126)))
    effc = all(S[(c, "P95", s)]["eff_curtail"] >= S[(c, "P95", s)]["curtail"] - 1e-12 for c in CASES for s in (0, 42, 84, 126))
    un0 = max(S[(c, "P95", 0)]["unused"] for c in CASES)
    add("K11", "蓄電池の増設（ΔB 0 一致・単調・C0 +42・実効抑制・未使用）", f"差 {d0:.1e}・C0+42 {S[('C0', 'P95', 42)]['grid']:,.1f}・未使用 {un0:.2f}", "<1e-9・12,537.6±0.5・<1kWh", d0 < 1e-9 and mono and effc and un0 < 1.0 and abs(S[("C0", "P95", 42)]["grid"] - 12537.6) <= 0.5)
    r1 = D["out_ref"]
    c80 = r1["calc80"]
    c81 = outage81_ref(D)
    same = all(c80["by"][w]["n_units"] == c81["by"][w]["n_units"] and c80["by"][w]["rooms"] == c81["by"][w]["rooms"] for w in ("zero", "cloudy", "avg")) and abs(c80["cloudy_days"] - c81["cloudy_days"]) < 1e-9
    o = D["outage"]
    monoo = all(o[(a, s)]["by"][w]["n_units"] <= o[(a, s2_)]["by"][w]["n_units"] for a in CASES for w in ("zero", "cloudy", "avg") for s, s2_ in ((42, 84), (84, 126)))
    ok12 = same and (r1["zero"]["n_units"], r1["cloudy"]["n_units"], r1["avg"]["n_units"]) == (0, 2, 6) and monoo and tuple(o[("C0", 42)]["by"][w]["n_units"] for w in ("zero", "cloudy", "avg")) == (4, 6, 9) and abs(o[("C0", 42)]["h48"] - 128.7) <= 0.1
    add("K12", "停電（ΔB 0 で v8.0 と一致・単調・C0 +42＝4/6/9・h48 128.7）", f"C0+42: {o[('C0', 42)]['by']['zero']['n_units']}/{o[('C0', 42)]['by']['cloudy']['n_units']}/{o[('C0', 42)]['by']['avg']['n_units']}・{o[('C0', 42)]['h48']:.1f}h", "4/6/9・128.7±0.1", ok12)
    lg = D["leg"]
    exp13 = dict(C4a=56.00, C4b=52.84, C5a=58.63, C5b=55.47)
    add("K13", "建蔽率", " / ".join(f"{c} {lg[c]['coverage'] * 100:.2f}%" for c in NEW_CASES), "56.00/52.84/58.63/55.47（±0.01）・全ケース ≦60%", all(abs(lg[c]["coverage"] * 100 - v) <= 0.01 for c, v in exp13.items()) and all(lg[c]["coverage"] <= 0.6 for c in CASES))
    k = D["clr"]
    ok14 = all(abs(k[c]["g2"]) < 1e-6 and abs(k[c]["g6"] - (-89.7)) <= 1 and not k[c]["g2_ok"] and not k[c]["g6_ok"] for c in ("C4a", "C5a")) and all(k[c]["g2_ok"] and abs(k[c]["g2"] - 1000) < 1e-6 and k[c]["g6_ok"] and k[c]["g6"] is None for c in ("C4b", "C5b"))
    add("K14", "G2・G6", f"C4a G2 {k['C4a']['g2']:.0f}・G6 {k['C4a']['g6']:.1f}／C4b G2 {k['C4b']['g2']:.3f}・G6 該当なし", "C4a/C5a 不適合（0・−89.7）、C4b/C5b 適合（1,000・該当なし）", ok14)
    ok15 = all(k[c]["g3_ok"] and k[c]["g7_ok"] and k[c]["g8_ok"] and D["posts"][c]["g5"] for c in CASES) and abs(k["C4a"]["g3"] - 2489.5) <= 1 and abs(k["C5a"]["g3"] - 2413) <= 1 and all(D["posts"][c]["moved"] == 0 for c in CASES) and abs(D["posts"]["C4a"]["span_max"] - 3345) < 1 and abs(k["C4a"]["g7"] - 284) <= 1 and min(k[c]["g8"] for c in NEW_CASES) >= 1155 - 1
    add("K15", "G3・G5・G7・G8", f"有効高さ C4 {k['C4a']['g3']:.1f}・C5 {k['C5a']['g3']:.0f}・スパン {D['posts']['C4a']['span_max']:.0f}・門扉 {k['C4a']['g7']:.1f}・境界 {min(k[c]['g8'] for c in NEW_CASES):.0f}", "2,489.5・2,413・3,345・284・≧1,155", ok15)
    ev = {c: evaluate(D, c, "A", "P95", 0, scn_default(p)) for c in CASES}
    ok16 = all(abs(ev[c]["incr"] - v) <= 0.2 for c, v in (("C4a", 73.8), ("C4b", 31.6), ("C5a", 94.9), ("C5b", 52.7))) and all(abs(ev[c]["net_pre"] - v) <= 0.3 for c, v in (("C4a", 67.1), ("C4b", 32.0), ("C5a", 75.8), ("C5b", 51.2)))
    add("K16", "費用（PV 増分・20 年正味）", " / ".join(f"{c} {ev[c]['incr']:.1f}・{ev[c]['net_pre']:.1f}" for c in NEW_CASES), "73.8/31.6/94.9/52.7・67.1/32.0/75.8/51.2", ok16)
    b0 = evaluate(D, "C0", "B", "P95", 0, scn_default(p))
    ok17 = all(abs(evaluate(D, c, "B", pn, 0, scn_default(p))["sale"] - S[(c, pn, 0)]["curtail"]) < 1e-9 for c in CASES for pn in ("P95", "P99", "PH")) and abs(b0["net_pre"] - 22.7) <= 0.2
    add("K17", "売電量＝方式 A の同じ PCS の抑制量・C0 の B 正味", f"{b0['net_pre']:.2f} 万円", "22.7±0.2", ok17)
    be = {(r["case"], r["dB"], r["p"]): r for r in D["breakeven"]}
    x = be[("C5b", 42, 8.5)]
    ok18 = abs(x["p_star_BA_P95"] - 1.82) <= 0.05 and abs(x["u_star_CA"] - 0.39) <= 0.02 and (x["u_star_CB"] is None or x["u_star_CB"] > 0)
    add("K18", "損益分岐 p*_BA・u*_CA", f"p* {x['p_star_BA_P95']:.2f}・u*_CA {x['u_star_CA']:.3f}", "1.82±0.05・0.39±0.02", ok18)
    d, rwn = D["dec"], D["dec"]
    r1_, r3_, r2_ = d["r1"], d["r3"], d["r2"]
    ok19 = r1_ and r3_ and r2_ and (r1_["case"], r1_["mode"], r1_["pcs"]) == ("C5b", "B", "PH") and (r3_["case"], r3_["mode"]) == ("C5b", "A") and r2_["n_zero"] >= 1 and "C4a" not in d["candidates"] and "C5a" not in d["candidates"]
    add("K19", "推奨 R1/R2/R3", f"R1 {r1_['case']}・{r1_['mode']}・{r1_['pcs']}／R3 {r3_['case']}・{r3_['mode']}／R2 n_zero {r2_['n_zero']}" if ok19 else "不一致", "R1=C5b・B・PH、R3=C5b・A、R2 n_zero≧1、C4a/C5a 候補外", ok19)
    rn = D["rain"]
    add("K20", "雨よけ（門→玄関の濡れる長さ）", f"C4 {rn['C4a']['gate']:.2f}・C5 {rn['C5a']['gate']:.2f}", "8.16±0.01・0", abs(rn["C4a"]["gate"] - 8.16) <= 0.01 and abs(rn["C4b"]["gate"] - 8.16) <= 0.01 and rn["C5a"]["gate"] < 1e-9 and rn["C5b"]["gate"] < 1e-9)
    b = None
    base0 = D["sims"][0.45][("C0", "P95", 0)]
    add("K21", "既存値の不変（cp_gen・S2 C0・建蔽率 C0）", f"{en['cp_gen']:.3f}／{D['base_s2']['grid']:.1f}／{D['base_s2']['demand']:.1f}／{D['base_s2']['total_yen']:.1f}／{D['base_s2']['hvac_kwh']:.1f}／{lg['C0']['coverage'] * 100:.2f}%", "10,644.125/12,721.8/21,058.8/618,523.8/9,791.6/48.69%",
        abs(en["cp_gen"] - 10644.125) < 5e-4 and abs(D["base_s2"]["grid"] - 12721.8) < 0.1 and abs(D["base_s2"]["demand"] - 21058.8) < 0.1 and abs(D["base_s2"]["total_yen"] - 618523.8) < 0.1 and abs(D["base_s2"]["hvac_kwh"] - 9791.6) < 0.1 and abs(lg["C0"]["coverage"] * 100 - 48.69) < 0.01)
    c0 = V.context()
    ok22 = SS.SUNSHINE == 0.45 and LS.pv_profile is _ORIG["pv_profile"] and V.simulate_case is _ORIG["simulate_case"] and V.annual is _ORIG["annual"] and H76.base_ctx is _ORIG["base_ctx"] and \
        c0["spec"]["battery"]["nominal_kwh"] == 42 and h.spec["battery"]["nominal_kwh"] == 42 and D["spec_nom"] == (42, 42)
    add("K22", "状態の復元（SUNSHINE・pv_profile・V・H76・nominal_kwh）", "復元" if ok22 else "未復元", "元と同じ", ok22)
    t1 = csv_text_all(D)
    t2 = csv_text_all(D)
    add("K23", "決定的（CSV を 2 回生成して一致・LF）", "一致" if t1 == t2 and "\r" not in t1 else "不一致", "バイト一致", t1 == t2 and "\r" not in t1)
    fh = finance_hash()
    add("K24", "finance 不変（26 ファイルのハッシュ）", fh[1], FINANCE_SHA[:12], fh[0] == FINANCE_SHA and fh[2] == 26)
    # 追加: 税
    tx = p["tax"]
    sch = evaluate(D, "C5b", "B", "PH", 0, scn_default(p), sched=True)["sched"]
    ok_t = sch is not None and len(sch) == 20 and all(abs(r["tax"] - (r["taxable"] * (tx["income_tax_levels"][tx["level"]] * (1 + tx["recon"]) + tx["resident"] + tx["kokuho_rate"]))) < 1e-6 for r in sch)
    add("K25", "売電の税（年次 20 年・限界税率の一致）", f"20 年の税 {sum(r['tax'] for r in sch) / 1e4:.2f} 万円（C5b・B・PH）" if sch else "売電なし", "税 = 所得×(所得税×1.021＋住民税 10%＋国保 12.45%)", ok_t)
    return L


def outage81_ref(D) -> dict:
    """ΔB 0 の outage81 を再計算せず、D["outage"] の C0 から取り出す（r_dec 1）。"""
    return D["outage"][("C0", 0)]


def finance_hash():
    fs = sorted(q for q in (ROOT / "finance").rglob("*") if q.is_file() and "__pycache__" not in q.parts and q.suffix != ".pyc")
    a = hashlib.sha256()
    for q in fs:
        a.update(q.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(q.read_bytes()).digest())
    return a.hexdigest(), a.hexdigest()[:12], len(fs)


# ------------------------------------------------------------------ CSV
def _r(x, nd=1):
    if x is None:
        return ""
    if isinstance(x, (bool, np.bool_)):
        return "はい" if x else "いいえ"
    if isinstance(x, (int, np.integer)):
        return int(x)
    return round(float(x), nd)


MONTH_JP = [f"{m}月" for m in range(1, 13)]
MODE_JP = dict(A="A 現状（売電なし）", B="B 売電", C="C 蓄電池増設", D="D 売電＋蓄電池増設")
TAX_OPTIONS = (("C0", "B", "P95"), ("C4b", "B", "P95"), ("C5b", "B", "P95"), ("C5b", "B", "PH"))


def csv_tables(D) -> dict:
    p, G, h = D["p"], D["gens"], D["h"]
    S = D["sims"][0.45]
    T = {}
    rows = []
    for nm, rc, ar in (("RF 赤枠", p["red_frame"], None), ("R0 既存カーポート", list(h.carport), None), ("W 西区画", p["west"], None), ("SS 南の帯", p["south_strip"], None),
                       ("HOLE C4b の穴（OB-1 の周り 1,000）", p["hole"], None), ("BN 北の帯", p["c4b_regions"]["BN"], None), ("BW 西の帯", p["c4b_regions"]["BW"], None),
                       ("BS 南の帯（ポリカのみ）", p["c4b_regions"]["BS"], None)):
        rows.append([nm, *[_r(v, 0) for v in rc], _r(box(*rc).area / 1e6, 3)])
    for c in CASES:
        rf = D["roofs"][c]
        rows.append([f"{c} 追加屋根（面積は重なりを 1 回だけ数える）", "", "", "", "", _r(rf["area"], 3)])
    T["roofs"] = (["区画・ケース", "x0", "y0", "x1", "y1", "面積m²"], rows)
    T["layouts"] = (["領域", "gap mm", "margin mm", "mix", "割付", "枚数", "kWp"], [[r["region"], r["gap"], r["margin"], "はい" if r["mix"] else "いいえ", r["kind"], r["n"], _r(r["kwp"], 2)] for r in D["layouts"]])
    rows = []
    for c in NEW_CASES:
        for b in D["blocks"][c]:
            for k, q in enumerate(b["panels"], 1):
                rows.append([c, b["id"], k, *[_r(v, 1) for v in q]])
    T["panels"] = (["ケース", "ブロック", "番号", "x0", "y0", "x1", "y1"], rows)
    rows = []
    for c in NEW_CASES:
        for q in D["posts"][c]["posts"]:
            rows.append([c, q["seg"], q["no"], _r(q["x"], 0), _r(q["y"], 0), _r(q["x0"], 0), _r(q["y0"], 0), _r(q["moved"], 0), "適合" if q["ok"] else "衝突"])
    T["posts"] = (["ケース", "区画", "番号", "x", "y", "初期x", "初期y", "移動mm", "判定"], rows)
    rows = []
    for c in CASES[1:]:
        g = G[c]
        for b in (D["blocks"][c] if c in NEW_CASES else D["segs80"]):
            if c == "C3" or b["id"] in g["gens"]:
                sh = g["shade"]["segs"][b["id"]]
                gen = g["gens"][b["id"]]
                rows.append([c, b["id"], b.get("name", ""), b.get("kind", ""), b["n"], _r(b["kwp"], 3), *[_r(v, 1) for v in b["rect"]], _r(b["z_panel"], 1), _r(sh["loss"], 5), _r(sh["dec"], 5),
                             _r(gen, 1), _r(gen / b["kwp"], 1), _r(g["ob1_shade"].get(b["id"]), 5) if g["ob1_shade"].get(b["id"]) is not None else ""])
    T["blocks"] = (["ケース", "ブロック", "名称", "向き", "枚数", "kWp", "x0", "y0", "x1", "y1", "パネル面南端z", "影損失", "12月の直達影損失", "年間発電kWh", "kWh/kWp", "OB-1による影損失"], rows)
    rows = []
    for c in CASES:
        g, a, k, lg, rn = G[c], S[(c, "P95", 0)], D["clr"][c], D["leg"][c], D["rain"][c]
        o = D["outage"][(c, 0)]
        b = balance81(D, c, a, S[("C0", "P95", 0)]) if c != "C0" else None
        ev = evaluate(D, c, "A", "P95", 0, scn_default(p))
        rows.append([c, g["n_total"], _r(g["kwp_total"], 4), _r(g["add_kwp"], 2), _r(g["add_gen"], 1), _r(g["total_gen"], 1), _r(g["cp_gen_adj"] - D["en"]["cp_gen"], 2), _r(g["mult"], 4),
                     _r(D["peaks"][c], 2), _r(a["grid"], 1), _r(ev["buy_cut"], 1), _r(a["curtail"], 1), _r(g["mult"] * D["en"]["cp_gen"] - a["pv"], 1), _r(b["d_self"] / b["add"] * 100, 1) if b else "",
                     _r(ev["buy_cut"] / g["add_kwp"], 1) if g["add_kwp"] else "", _r(ev["gain_yen"], 0), _r(ev["gain_yen"] / g["add_gen"], 2) if g["add_gen"] else "",
                     _r(S[(c, "PH", 0)]["curtail"], 1), _r(lg["coverage"] * 100, 2), _r(lg["margin_m2"], 2), _r(lg["coverage_relaxed"] * 100, 2),
                     _r(k["g2"], 1), _r(k["g3"], 1), _r(k["g6"], 1), _r(k["g7"], 1), _r(k["g8"], 0), "適合" if all(D["gates"][c].values()) else "不適合",
                     o["by"]["zero"]["n_units"], o["by"]["cloudy"]["n_units"], o["by"]["avg"]["n_units"], _r(o["cloudy_days"], 2), _r(o["h48"], 1), _r(rn["gate"], 2), _r(rn["car"], 2)])
    T["cases"] = (["ケース", "枚数計", "kWp計(モデル)", "増設kWp", "増設発電kWh", "合計発電kWh", "既存への影kWh", "mult", "晴天ピークkW(クリップ前)", "S2買電kWh(A・P95)", "買電減kWh", "抑制kWh", "頭打ちkWh",
                   "増設分の自家消費%", "増設1kWpあたりの買電減kWh", "電気代差円/年", "増設発電1kWhあたりの価値円", "PHの抑制(=売電量)kWh", "建蔽率%", "余裕m²", "建蔽率(1m後退の参考)%",
                   "G2 OB-1との距離mm", "G3 有効高さmm", "G6 OB-1天端との差mm", "G7 門扉との差mm", "G8 境界mm", "G1〜G8", "停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "曇天続き日数", "h48",
                   "門→玄関の濡れるm", "車→玄関の濡れるm"], rows)
    rows = []
    for c in CASES:
        for m in range(12):
            r = S[(c, "P95", 0)]["months"][m]
            rows.append([c, MONTH_JP[m], _r(r["pv"], 1), _r(r["direct"], 1), _r(r["batt"], 1), _r(r["charge"], 1), _r(r["curtail"], 1), _r(r["grid"], 1)])
    T["monthly"] = (["ケース", "月", "PV kWh", "直接 kWh", "蓄電放電 kWh", "充電 kWh", "抑制 kWh", "買電 kWh"], rows)
    rows = []
    ctx = W.life_ctx()
    cap = p["pcs_options"]["P95"]["cp"]
    for c in CASES:
        for m in range(1, 13):
            for wi, wn in enumerate(("晴天", "曇天")):
                prof = np.minimum(LS.pv_profile(ctx, m)[wi] * G[c]["mult"], cap)
                for k in range(48):
                    rows.append([c, MONTH_JP[m - 1], wn, f"{k // 2:02d}:{'30' if k % 2 else '00'}", _r(float(prof[k]), 3)])
    T["profiles"] = (["ケース", "月", "天気", "時刻", "PV kW(クリップ後・P95)"], rows)
    rows = []
    cm = p["cost_man"]
    for c in CASES[1:]:
        cr, ev = D["costs"][c], evaluate(D, c, "A", "P95", 0, scn_default(p))
        lo = W.payback(cr["pv_incr"] * (1 - cm["tol"]), ev["gain_yen"])
        hi = W.payback(cr["pv_incr"] * (1 + cm["tol"]), ev["gain_yen"])
        lo_n = ev["gain_yen"] * 20 / 1e4 - cr["pv_incr"] * (1 - cm["tol"])
        hi_n = ev["gain_yen"] * 20 / 1e4 - cr["pv_incr"] * (1 + cm["tol"])
        rows.append([c, _r(cr["frame"], 2), _r(cr["poly_pv"], 2), _r(cr["pv"], 2), _r(cr["total_pv"], 2), _r(cr["total_poly"], 2), _r(cr["pv_incr"], 2), _r(ev["gain_yen"], 0), _r(ev["payback_pre"], 2), _r(ev["net_pre"], 2),
                     f"{_r(lo, 2)}年／{_r(lo_n, 2)}万円", f"{_r(hi, 2)}年／{_r(hi_n, 2)}万円"])
    T["costs"] = (["ケース", "架台万円", "屋根材(PV屋根)万円", "PV万円", "計(PV屋根)万円", "計(ポリカ屋根)万円", "PV増分万円", "買電減円/年(A)", "回収年(A)", "20年正味万円(A)", "低(−30%)の回収年／正味", "高(+30%)の回収年／正味"], rows)
    rows = []
    for e in D["surplus"]:
        rows.append([e["case"], MODE_JP[e["mode"]], e["pcs"], e["dB"], _r(e["p"], 1) if e["mode"] in ("B", "D") else "", _r(e["u"], 1) if e["mode"] in ("C", "D") else "", _r(e["buy_cut"], 1), _r(e["sale"], 1),
                     _r(e["gain_yen"], 0), _r(e["incr"] + e["pcs_cost"] + e["conn"] + e["batt20"], 2), _r(e["net_pre"], 2), _r(e["tax_total"], 2), _r(e["net_after"], 2), _r(e["payback_pre"], 2), _r(e["payback_after"], 2),
                     e["n_zero"], e["n_cloudy"], e["n_avg"], _r(e["cloudy_days"], 2), _r(e["h48"], 1), "はい" if e["d_ok"] else "いいえ", _r(e["batt_value_yen_per_kwh"], 0), _r(e["buy_cut_upper"], 1), _r(e["life"], 1), _r(e["cycles"], 2)])
    T["surplus"] = (["ケース", "方式", "PCS", "ΔB kWh", "売電単価円/kWh", "蓄電池単価万円/kWh", "買電減kWh", "売電量kWh", "年の利得円", "追加費用(20年)万円", "20年正味(税引前)万円", "20年の税万円", "20年正味(税引後)万円",
                    "回収年(税引前)", "回収年(税引後)", "停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "曇天続き日数", "h48", "D判定48h", "蓄電経由の価値円/kWh", "買電減の楽観上限kWh", "電池寿命年", "年サイクル"], rows)
    T["battery"] = (["ケース", "ΔB kWh", "S2買電kWh", "買電減kWh", "抑制kWh", "未使用の蓄えkWh", "実効抑制kWh", "充電kWh", "放電kWh", "Δ充電kWh", "Δ放電kWh", "年サイクル", "寿命年", "停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "曇天続き日数", "h48", "D判定48h"],
                    [[r["case"], r["dB"], _r(r["grid"], 1), _r(r["buy_cut"], 1), _r(r["curtail"], 1), _r(r["unused"], 1), _r(r["eff_curtail"], 1), _r(r["charge"], 1), _r(r["discharge"], 1), _r(r["d_charge"], 1), _r(r["d_discharge"], 1),
                      _r(r["cycles"], 2), _r(r["life"], 1), r["n_zero"], r["n_cloudy"], r["n_avg"], _r(r["cloudy_days"], 2), _r(r["h48"], 1), "はい" if r["d_ok"] else "いいえ"] for r in D["battery"]])
    T["breakeven"] = (["ケース", "ΔB kWh", "売電単価円/kWh", "p*_BA(P95) 売電が現状に勝つ最低単価", "p*_BA(PCS最良)", "p*_BA 税引後", "p*_BC 売電が蓄電に勝つ最低単価", "p*_BC 税引後", "u*_CA 蓄電が現状に勝つ蓄電池単価万円/kWh",
                       "u*_CB 蓄電が売電に勝つ単価", "u*_CB 税引後", "u*_DB 売電＋蓄電がBに勝つ単価", "u*_DB 税引後", "u*_CA 楽観上限"],
                      [[r["case"], r["dB"], _r(r["p"], 1), _r(r["p_star_BA_P95"], 3), _r(r["p_star_BA"], 3), _r(r["p_star_BA_tax"], 3), _r(r["p_star_BC"], 3), _r(r["p_star_BC_tax"], 3), _r(r["u_star_CA"], 3),
                        _r(r["u_star_CB"], 3) if r["u_star_CB"] is not None else "どの単価でも売電に負ける", _r(r["u_star_CB_tax"], 3) if r["u_star_CB_tax"] is not None else "どの単価でも売電に負ける",
                        _r(r["u_star_DB"], 3) if r["u_star_DB"] is not None else "B に勝てない", _r(r["u_star_DB_tax"], 3) if r["u_star_DB_tax"] is not None else "B に勝てない", _r(r["u_star_upper"], 3)] for r in D["breakeven"]])
    T["checks"] = (["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D.get("checks", [])])
    rows = []
    for case, mode, pc in TAX_OPTIONS:
        for pr in p["export"]["prices"]:
            for lv in ("low", "mid", "high"):
                e = evaluate(D, case, mode, pc, 0, dict(scn_default(p), p=pr, level=lv), sched=True)
                for x in (e["sched"] or []):
                    rows.append([case, f"{mode}・{pc}", _r(pr, 1), LEVEL_JP[lv], x["year"], _r(x["revenue"], 0), _r(x["depreciation"], 0), _r(x["other"], 0), _r(x["income"], 0), _r(x["taxable"], 0), _r(x["income_tax"], 0),
                                 _r(x["recon"], 0), _r(x["resident"], 0), _r(x["kokuho"], 0), _r(x["tax"], 0), _r(x["after_tax"], 0)])
    T["tax"] = (["ケース", "方式・PCS", "売電単価円/kWh", "限界税率", "年", "売電収入円", "減価償却円(按分)", "その他の経費円", "所得円", "課税所得円(雑所得は0以上)", "所得税円", "復興特別所得税円", "住民税円", "国保の増加円", "税合計円", "税引後の売電収入円"], rows)
    return T


def csv_text_all(D) -> str:
    import io
    buf = io.StringIO()
    for name, (head, rows) in csv_tables(D).items():
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(head)
        w.writerows(rows)
    return buf.getvalue()


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        with open(d / f"v81_{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(head)
            w.writerows(rows)


# ------------------------------------------------------------------ グラフ
def _plt():
    import lifeline_graphs as G
    G.setup_font()
    return G.plt, G


CASE_COL = {"C0": "#7a7a7a", "C3": "#e0a000", "C4a": "#d03030", "C4b": "#00a37a", "C5a": "#c060c0", "C5b": "#257de0"}


def _poly_patch(poly, **kw):
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    verts, codes = [], []
    for g in getattr(poly, "geoms", [poly]):
        for ring in [g.exterior] + list(g.interiors):
            xs, ys = ring.xy
            verts += list(zip(xs, ys))
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(xs) - 2) + [MPath.CLOSEPOLY]
    return PathPatch(MPath(verts, codes), **kw)


def _draw_site(ax, D, case, G):
    from matplotlib.patches import Rectangle, Polygon as MPoly
    h = D["h"]
    ax.set_xlim(-2500, 15200)
    ax.set_ylim(-12500, -1500)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    for r in h.canopies:
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#f0e6c8", ec="#9a8a50", lw=0.8, zorder=2))
    px0, py0, px1, py1 = h.porch
    ax.add_patch(Rectangle((px0, py0), px1 - px0, py1 - py0, fc="#cfcfcf", ec="#555555", lw=0.8, zorder=2))
    for ln in h.fence_lines:
        xs, ys = ln.xy
        ax.plot(xs, ys, color="#303030", lw=2.2, zorder=4)
    for nm, a, b in h.gates:
        ax.plot([a[0], b[0]], [a[1], b[1]], color="#d03030", lw=4, zorder=5)
        ax.text((a[0] + b[0]) / 2, a[1] - 330, "車両門扉" if "車両" in nm else "人用門扉", ha="center", va="top", fontsize=9, color="#d03030")
    for ps in getattr(h.pipe_strip, "geoms", [h.pipe_strip]):
        x0, y0, x1, y1 = ps.bounds
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc="none", ec="#999999", hatch="///", lw=0.4, alpha=0.6, zorder=1))
    xs, ys = h.approach.exterior.xy
    ax.add_patch(MPoly(list(zip(xs, ys)), fc="#ffe9c9", ec="none", alpha=0.8, zorder=1))
    cx0, cy0, cx1, cy1 = h.carport
    ax.add_patch(Rectangle((cx0, cy0), cx1 - cx0, cy1 - cy0, fc="#eef3f8", ec="#444444", lw=1.4, zorder=2))
    mw, mh = 1722, 1134
    ox, oy = cx0 + (cx1 - cx0 - 5 * mw) / 2, cy0 + (cy1 - cy0 - 5 * mh) / 2
    for i in range(5):
        for j in range(5):
            ax.add_patch(Rectangle((ox + i * mw, oy + j * mh), mw, mh, fc="#b8b8b8", ec="white", lw=0.6, zorder=3))
    for r in h.stalls:
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="none", ec="#8899aa", lw=0.8, ls="--", zorder=3))
    for u in h.spec["battery"]["units"]:
        r = u["rect"]
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#9bd0a8", ec="#2b6b3a", lw=1.0, zorder=6))
    ax.text(3415, -7650, "OB-1", ha="center", va="center", fontsize=9, color="#1d4d2a", rotation=90, zorder=7)
    add = D["roofs"][case]["add"]
    ax.add_patch(_poly_patch(add, fc="#9ecbf0", ec="#2a6fb0", lw=1.2, alpha=0.45, zorder=3))
    hole = D["p"]["hole"]
    if case.endswith("b"):
        ax.add_patch(Rectangle((hole[0], hole[1]), hole[2] - hole[0], hole[3] - hole[1], fc="white", ec="#555555", lw=1.2, ls=":", zorder=4))
        ax.text((hole[0] + hole[2]) / 2 - 450, hole[3] - 350, "穴（OB-1 の周り 1,000）", ha="center", va="top", fontsize=8.5, color="#444444", zorder=8)
    for b in D["blocks"][case]:
        for q in b["panels"]:
            ax.add_patch(Rectangle((q[0], q[1]), q[2] - q[0], q[3] - q[1], fc="#1f3a5f", ec="white", lw=0.6, zorder=5))
    for sid in ("S1", "S2"):
        if sid not in D["p"]["cases"][case]["add_segments"]:
            s = next(q for q in D["segs80"] if q["id"] == sid)
            ax.add_patch(Rectangle((s["rect"][0], s["rect"][1]), s["rect"][2] - s["rect"][0], s["rect"][3] - s["rect"][1], fc="none", ec="#888888", lw=1.0, ls=":", zorder=3))
    for q in D["posts"][case]["posts"]:
        ax.plot([q["x"]], [q["y"]], "o", color="black", ms=5, zorder=9)
    rf = D["p"]["red_frame"]
    ax.add_patch(Rectangle((rf[0], rf[1]), rf[2] - rf[0], rf[3] - rf[1], fc="none", ec="#e00000", lw=3, ls="--", zorder=10))


def graph_plan(D, path: Path):
    plt, G = _plt()
    fig, axs = plt.subplots(1, 2, figsize=(20, 9.6), facecolor="white")
    for ax, case, ttl in ((axs[0], "C4a", "V1（C4a）赤枠の全面・OB-1 に当たる（不成立）"), (axs[1], "C4b", "V2（C4b）OB-1 の周り 1,000 を抜く（成立）")):
        _draw_site(ax, D, case, G)
        g, lg, k = D["gens"][case], D["leg"][case], D["clr"][case]
        ax.set_title(ttl, loc="left", color=G.INK, fontsize=13)
        txt = f"増設 {g['n_add']} 枚 {g['add_kwp']:.2f}kWp・+{g['add_gen']:,.0f}kWh/年・建蔽率 {lg['coverage'] * 100:.2f}%\n"
        txt += f"G2 {k['g2']:,.0f}mm（≧1,000）{'適合' if k['g2_ok'] else '不適合'}・G6 {k['g6_note']}mm（≧600）{'適合' if k['g6_ok'] else '不適合'}" if case == "C4a" else \
            f"G2 {k['g2']:,.0f}mm（≧1,000）適合・G6 該当なし（屋根がパッドの上にない）"
        ax.text(-2400, -12150, txt, fontsize=11, color=G.INK, va="center")
    axs[0].text(-2300, -11500, "OB-1 天端 FGL+2,650 > 屋根下端 FGL+2,560（−90mm）", fontsize=9.5, color="#d03030", zorder=11)
    fig.suptitle("赤枠のソーラーカーポート 配置平面図（v8.1・北を上。赤の破線＝赤枠、点線の灰色＝C5 で足す S1・S2、試算版・finance 未反映）", x=0.01, ha="left", color=G.INK, fontsize=13)
    fig.tight_layout()
    fig.savefig(path, dpi=130, facecolor="white")
    plt.close(fig)


def graph_monthly(D, path: Path):
    plt, G = _plt()
    fig, ax = plt.subplots(1, 1, figsize=(11.5, 6.2), facecolor="white")
    G._style(ax)
    xs = np.arange(1, 13)
    for c in ("C0", "C3", "C4a", "C4b", "C5b"):
        y = [D["s2c"][c]["months"][m]["pv"] for m in range(12)]
        ax.plot(xs, y, color=CASE_COL[c], lw=2.2, marker="o", ms=4)
        ax.text(12.2, y[-1], f"{c} {D['gens'][c]['total_gen']:,.0f}kWh/年", va="center", fontsize=10, color=CASE_COL[c])
    ax.set_xlim(0.7, 15.8)
    ax.set_xticks(xs)
    ax.set_xlabel("月")
    ax.set_ylabel("PV 発電量 kWh/月（S2・P95・方式 A・PCS 頭打ち後）")
    ax.set_title("月別の発電量（C4a は OB-1 を移設した場合の参考値）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=140, facecolor="white")
    plt.close(fig)


def graph_balance(D, path: Path):
    plt, G = _plt()
    fig, ax = plt.subplots(1, 1, figsize=(11.5, 6.4), facecolor="white")
    G._style(ax)
    cs = ("C3", "C4a", "C4b", "C5a", "C5b")
    for i, c in enumerate(cs):
        b = balance81(D, c, D["s2c"][c], D["s2c"]["C0"])
        parts = [(b["d_self"], "#00a37a", "自家消費"), (b["d_curtail"], "#c8c8c8", "出力抑制（Bなら売電）"), (b["clip"], "#e07b00", "PCS 頭打ち"), (b["d_loss"], "#8a5cc8", "蓄電損失")]
        bot = 0.0
        for v, col, nm in parts:
            ax.bar(i, v, bottom=bot, color=col, width=0.55)
            if v > 150:
                ax.text(i, bot + v / 2, f"{nm}\n{v:,.0f}", ha="center", va="center", fontsize=8.5, color="white" if col != "#c8c8c8" else "#333333")
            bot += v
        ax.text(i, bot + 60, f"買電 −{D['s2c']['C0']['grid'] - D['s2c'][c]['grid']:,.0f}kWh", ha="center", va="bottom", fontsize=10, color=G.INK)
    ax.set_xticks(range(len(cs)))
    ax.set_xticklabels([f"{c}\n+{D['gens'][c]['add_kwp']:.2f}kWp" for c in cs])
    ax.set_ylabel("増設発電の行き先 kWh/年（S2・P95）")
    ax.set_title("増設分の発電はどこへ行くか（売電なし・逆流なし）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=140, facecolor="white")
    plt.close(fig)


def graph_breakeven(D, path: Path):
    plt, G = _plt()
    p = D["p"]
    base = scn_default(p)
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(20, 6.6), facecolor="white")
    for a in (a1, a2, a3):
        G._style(a)
    ps = np.linspace(0, 25, 51)
    A = evaluate(D, "C5b", "A", "P95", 0, base)["net_pre"]
    a1.plot([0, 25], [A, A], color="#7a7a7a", lw=2, label="A 現状（売電なし）")
    for pc, col in (("P95", "#257de0"), ("PH", "#00a37a")):
        a1.plot(ps, [evaluate(D, "C5b", "B", pc, 0, dict(base, p=x))["net_pre"] for x in ps], color=col, lw=2, label=f"B 売電・{pc}（税引前）")
        a1.plot(ps, [evaluate(D, "C5b", "B", pc, 0, dict(base, p=x))["net_after"] for x in ps], color=col, lw=2, ls="--", label=f"B 売電・{pc}（税引後・限界税率 中）")
    a1.plot(ps, [evaluate(D, "C5b", "D", "PH", 42, dict(base, p=x))["net_after"] for x in ps], color="#c0392b", lw=2, label="D +42kWh（u 15・税引後）")
    be = next(r for r in D["breakeven"] if r["case"] == "C5b" and r["dB"] == 42 and r["p"] == 8.5)
    for v, nm in ((be["p_star_BA_P95"], "p*（税引前）"), (be["p_star_BA_tax"], "p*（税引後）")):
        a1.axvline(v, color="#999999", ls=":", lw=1.2)
        a1.text(v + 0.2, A - 25, f"{nm} {v:.2f}", fontsize=9, color="#555555", rotation=90, va="top")
    a1.set_xlabel("売電単価 円/kWh")
    a1.set_ylabel("20 年正味 万円（C5b）")
    a1.set_title("売電単価と 20 年正味（C5b）", loc="left", color=G.INK)
    a1.legend(fontsize=8, loc="center right")
    a1.set_ylim(-800, 260)
    us = np.linspace(0, 20, 41)
    B = best_pcs(D, "C5b", "B", 0, base, "net_pre")["net_pre"]
    Ba = best_pcs(D, "C5b", "B", 0, base, "net_after")["net_after"]
    a2.plot([0, 20], [B, B], color="#257de0", lw=2, label=f"B 売電（p 8.5・税引前 {B:.0f}）")
    a2.plot([0, 20], [Ba, Ba], color="#257de0", lw=2, ls="--", label=f"B 売電（税引後 {Ba:.0f}）")
    a2.plot(us, [evaluate(D, "C5b", "C", "P95", 42, dict(base, u=u))["net_pre"] for u in us], color="#7a7a7a", lw=2, label="C +42kWh")
    a2.plot(us, [best_pcs(D, "C5b", "D", 42, dict(base, u=u), "net_pre")["net_pre"] for u in us], color="#c0392b", lw=2, label="D +42kWh（税引前）")
    a2.plot(us, [best_pcs(D, "C5b", "D", 42, dict(base, u=u), "net_after")["net_after"] for u in us], color="#c0392b", lw=2, ls="--", label="D +42kWh（税引後）")
    a2.plot([0, 20], [A, A], color="#bbbbbb", lw=1.5, label="A 現状")
    for v, nm in ((be["u_star_DB"], "u*_DB"), (be["u_star_DB_tax"], "u*_DB 税引後")):
        if v is not None:
            a2.axvline(v, color="#c0392b", ls=":", lw=1.2)
            a2.text(v + 0.15, -400, f"{nm} {v:.2f}", fontsize=9, color="#c0392b", rotation=90)
    a2.text(8, -700, "u*_CB: どの単価でも売電に負ける（交点なし）", fontsize=9.5, color="#555555")
    a2.set_xlabel("蓄電池単価 万円/kWh")
    a2.set_ylabel("20 年正味 万円（C5b）")
    a2.set_title("蓄電池単価と 20 年正味（C5b・+42kWh）", loc="left", color=G.INK)
    a2.legend(fontsize=8, loc="lower left")
    a2.set_ylim(-850, 260)
    cats = [("C0", "B", "P95"), ("C4b", "B", "P95"), ("C5b", "B", "P95"), ("C5b", "B", "PH")]
    w = 0.26
    for j, pr in enumerate(p["export"]["prices"]):
        pre = [evaluate(D, c, m, pc, 0, dict(base, p=pr))["net_pre"] for c, m, pc in cats]
        aft = [evaluate(D, c, m, pc, 0, dict(base, p=pr))["net_after"] for c, m, pc in cats]
        xs = np.arange(len(cats)) + (j - 1) * w
        a3.bar(xs, aft, width=w * 0.9, color=["#9ecbf0", "#7fc9b0", "#7aa6e0", "#5bc0a0"][0] if False else "#9ecbf0", edgecolor="#2a6fb0")
        a3.bar(xs, [a - b for a, b in zip(pre, aft)], bottom=aft, width=w * 0.9, color="#f0a0a0", edgecolor="#b04040")
        for x, v, a_ in zip(xs, pre, aft):
            a3.text(x, v + 3, f"{pr:g}円", ha="center", fontsize=7.5)
    a3.set_xticks(range(len(cats)))
    a3.set_xticklabels([f"{c}\n{m}・{pc}" for c, m, pc in cats])
    a3.set_ylabel("20 年正味 万円（青＝税引後・赤＝税の分）")
    a3.set_title("売電の税（限界税率 中・雑所得・申告不要の特例なし）", loc="left", color=G.INK)
    fig.suptitle("損益分岐（試算版・finance 未反映・税は 2026 年時点の一般論の【仮定】で税理士確認が必要）", x=0.01, ha="left", color=G.INK, fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_plan(D, docs / "pv_carport_v81_plan.png")
    graph_monthly(D, docs / "pv_carport_v81_monthly.png")
    graph_balance(D, docs / "pv_carport_v81_balance.png")
    graph_breakeven(D, docs / "pv_carport_v81_breakeven.png")


# ------------------------------------------------------------------ 文書
def _tbl(head, rows) -> str:
    L = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    for r in rows:
        L.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(L)


def _f(x, nd=0):
    if x is None:
        return "—"
    return f"{x:,.{nd}f}"


def _sg(x, nd=0):
    if x is None:
        return "—"
    return f"{x:+,.{nd}f}"


def _nm(r):
    if r is None:
        return "該当なし"
    return f"{r['case']}・方式 {r['mode']}・{r['pcs']}" + (f"・+{r['dB']}kWh" if r["dB"] else "")


UNCONFIRMED = [
    ("U1", "所在不定（S0）の日射モデル（v8.0 と同じ）。実敷地の気象データで置換が必要"),
    ("U2", "実際の敷地寸法・隣地建物の高さ・門扉の形式（車両門扉が引戸か跳ね上げか。内開きなら駐車と干渉）"),
    ("U3", "10kW の区分（モジュール合計と PCS 合計のどちらで判定するか）、小規模事業用電気工作物の届出"),
    ("U4", "既存カーポートの柱・梁の位置と、メーカーの延長・連結の可否（SS 帯の片持ち 300 を含む）"),
    ("U5", "垂直積雪量・基準風速・粗度区分、独立上屋の構造計算（吹上げ・柱脚）"),
    ("U6", "穴（C4b）の縁の樋・雨水の処理、OB-1 の上への落雨・落雪"),
    ("U7", "確認申請の要否・開放性の高い屋根の 1m 後退の緩和の適用（特定行政庁）"),
    ("U8", "門の近くの屋根が防犯上の足場にならないか"),
    ("U9", "モジュール・架台・PCS のメーカー仕様"),
    ("U10", "屋外蓄電池を屋根の下に置く場合（C4a）・増設蓄電池を置く場合の火災予防条例（届出・離隔）とメーカーの設置基準、増設蓄電池の置き場所（本試算は場所を決めない）"),
    ("U11", "ハイブリッド PCS（OB-1a）の PV 入力の有無・容量・MPPT 数、増設ユニットの可否"),
    ("U12", "防火地域・準防火地域の指定（指定があれば屋根の飛び火性能）"),
    ("U13", "売電契約（買取制度の区分・単価・期間・地域活用要件）、系統連系の協議・工事費負担金・逆潮流の可否"),
    ("U14", "蓄電池の寿命（年数・サイクル・容量保証）と更新費、日をまたぐ充放電の効果（代表日モデルでは表せない。楽観上限で幅を示す）"),
    ("U15", "税制: 2026 年時点の一般論で、最新の法令・自治体の取扱い（国保料の算定・所得区分・償却資産税・申告不要の扱い）は未確認。実際の判断は税理士・電力会社・自治体に確認する"),
]
ASSUME = [
    ("B0", "赤枠全体に既存と同じ面（3°・方位・高さ）の屋根、同じモジュール（410W・1,722×1,134）"),
    ("B1", "南端は塀線（y_gate）。R0 の部分も南へ 300 延長（SS 帯）"),
    ("B2", "北端は R0 の北縁。S1・S2 は C5 で別に足す"),
    ("B3", "既存 25 枚は位置を変えない（赤枠全体に再割付すると 35〜36 枚で、既存残し＋西区画 14 枚＝39 枚より少ない）"),
    ("B4", "門扉・門柱・塀は変えない"),
    ("B5", "パネル間のすき間 20mm、外周の余白 0"),
    ("B6", "メンテ・落雪の余白 300 は参考（layouts.csv）"),
    ("B7", "C4a・C5a の影は OB-1 を障害物から外す（移設した場合の参考値）"),
    ("B8", "ポリカ・穴の縁は影を作らない"),
    ("B9", "PH: ハイブリッド PCS の PV 入力 9.9kW、蓄電池の充放電との共用は無視"),
    ("B10", "増設蓄電池は同じハイブリッド PCS（停電時の cap_kw 7.9 は不変）"),
    ("B11", "停電は警報連動で満充電から"),
    ("B12", "新しい西の架台は独立（x 4,990 でエキスパンション）。柱は 11 本（C4b は 10 本）"),
    ("B13", "主梁スパン ≦ 3,500（H-200×100 級）、片持ち ≦ 1,300、中間柱の基礎 800×800×D900"),
    ("B14", "積雪 30cm・V0 34m/s・粗度 III（所在不定の一般値）"),
    ("B15", "停電予約 21kWh は不変、増設分は日常の帯"),
    ("B16", "費用単価（架台 6.0・ポリカ 1.5 万円/m²、PV 20 万円/kWp、P99 5・PH 10 万円、連系 15 万円、蓄電池 15 万円/kWh）±30%、メーカー見積なし、割引・劣化・保守費なし、20 年。蓄電池の費用は 20/L で按分"),
    ("B17", "売電単価 8.5（基準）／15／20 円/kWh、買電 35 円/kWh"),
    ("B18", "G6 の上方離隔 600、G7 100、G8 500"),
    ("T1", "税: 売電収入は雑所得（赤字は通算できない）を基準。この世帯は国保・年金加入（大人 2 名 45 歳・子 9 歳。household_v71）で給与所得者ではないので、申告不要の特例（給与所得者の副収入 20 万円以下）は使えない前提。使える場合・事業所得の場合は感度"),
    ("T2", "税: 所得税の限界税率 低 5%・中 10%・高 20%（超過累進）×1.021（復興）＋住民税 10%＋国保の所得割 12.45%（household_v71 の率: med 0.075・sup 0.025・care 0.022・kid 0.0025）。限界税率の合計は 低 27.6%・中 32.7%・高 42.9%。国保料の上限（112 万円/年）は 中経路の所得 400 万円では未達として無視。売電所得は総合課税（株・債券の配当・譲渡益 20.315%、新 NISA 枠内の非課税とは別）"),
    ("T3", "税: 経費＝売電量÷PV 発電量で按分した減価償却（PV 増分＋PCS、耐用年数 17 年・定額法）＋系統連系費（100% 売電に帰属、17 年）＋（D のとき）蓄電池の 20 年費用を按分して 20 年で均等。保険・保守・償却資産税は 0（本体試算と同じ。償却資産税 1.4% は感度）"),
    ("T4", "税: 消費税は免税事業者（課税売上高 1,000 万円以下）でインボイス不要。売電収入は年数万円規模"),
]
DIFFS = [
    "増設発電の行き先の保存式（K09）に「増設屋根が既存パネルに落とす影」の項（C4a・C5a で約 −3.7kWh）を足した（Δ自家消費＋Δ抑制＋Δ蓄電池の損失＋頭打ち＝増設発電＋既存への影）。仕様書の 4 項では残差 3.7kWh が出る。",
    "損益分岐 p*_BC は仕様書の式「(正味_C＋連系費用)÷(売電量×20/1e4)」が C0 以外で A の正味を落とすため、(正味_C−正味_A＋連系費用)÷(売電量×20/1e4) とした（C0 では同じ）。u*_CA・u*_CB・u*_DB は同じ ΔB の増分（ΔB 0 との差）で計算した。",
    "仕様書 4.3 の参考行「25 枚を赤枠全体に再割付」は 36 枚（gap 0・縦置き）。gap 20 では 35 枚。どちらも既存残し＋西区画 14 枚＝39 枚より少ないので B3 は変わらない。layouts.csv に両方出した。",
    "G3（歩行面の有効高さ）は、屋根の下端が y とともに高くなることから、追加屋根と歩行面の重なりの最南端で厳密に計算した（C4 で 2,489.5）。",
    "CSV は 13 本に税の年次表 `v81_tax.csv` を足した 14 本、受入基準は K25（売電の税）を足した。PNG は 4 枚のまま（breakeven に税引前・税引後と税の分を含めた 3 面）。",
    "追加依頼（売電にともなう税金）を反映した: 売電方式 B・D の収支に税引後を足し、R1 は税引後の 20 年正味で判定し税引前も併記した（11・12・14 章）。仕様書の他の部分は変えていない。",
    "tests/test_v80.py の t02・t03・t15 の 3 本だけを、v8.1 の追加（src の新規ファイル・spec.yaml の追記・87 章）を許す形に最小限直した（施主の許可あり）。",
    "PH の抑制量（売電量）は C4a 6,166・C5b 4,994kWh（仕様書の見込み 6,167・4,993 と ±1 の範囲）。",
]


def _row_by(rows, **kw):
    for r in rows:
        if all(r[k] == v for k, v in kw.items()):
            return r
    return None


def tax_summary(D, case, mode, pcs, price, level="mid") -> dict:
    e = evaluate(D, case, mode, pcs, 0, dict(scn_default(D["p"]), p=price, level=level), sched=True)
    sch = e["sched"] or []
    return dict(e=e, revenue=sum(x["revenue"] for x in sch) / 1e4, expense=sum(x["expense"] for x in sch) / 1e4, income=sum(x["income"] for x in sch) / 1e4, tax=sum(x["tax"] for x in sch) / 1e4,
                year1=sch[0] if sch else None)


def conclusion_lines(D) -> list:
    G, p, k, lg = D["gens"], D["p"], D["clr"], D["leg"]
    S = D["sims"][0.45]
    d, dp = D["dec"], D["dec_pre"]
    r1, r2, r3 = d["r1"], d["r2"], d["r3"]
    be = _row_by(D["breakeven"], case="C5b", dB=42, p=8.5)
    ev = {c: evaluate(D, c, "A", "P95", 0, scn_default(p)) for c in CASES}
    return [
        f"- **赤枠**は RF＝[145, −10,745, 13,790, −4,345]（13.645×6.400m＝87.328m²）。既存カーポートの外に増える屋根は C4a {D['roofs']['C4a']['area']:.3f}m²（西区画＋南の帯）・C4b {D['roofs']['C4b']['area']:.3f}m²（OB-1 の周り 1,000 を抜く）。",
        f"- 増設は C4a {G['C4a']['n_add']} 枚 {G['C4a']['add_kwp']:.2f}kWp・C4b {G['C4b']['n_add']} 枚 {G['C4b']['add_kwp']:.2f}kWp・C5b {G['C5b']['n_add']} 枚 {G['C5b']['add_kwp']:.2f}kWp。年間発電は +{G['C4a']['add_gen']:,.0f}／+{G['C4b']['add_gen']:,.0f}／+{G['C5b']['add_gen']:,.0f}kWh、買電減は {ev['C4a']['buy_cut']:,.0f}／{ev['C4b']['buy_cut']:,.0f}／{ev['C5b']['buy_cut']:,.0f}kWh（S2・方式 A）。20 年正味は {ev['C4a']['net_pre']:.1f}／{ev['C4b']['net_pre']:.1f}／{ev['C5b']['net_pre']:.1f} 万円（±30%・メーカー見積なし）。",
        f"- **C4a（赤枠の全面）は成り立たない**: OB-1 の天端 FGL+2,650 が屋根下端 FGL+2,560 を {-k['C4a']['g6']:.1f}mm 突き抜け、OB-1 と屋根の離れ（規則 1,000）も 0（G2・G6 不適合）。C5a も同じ。OB-1 を移設すれば C4a の 20 年正味は C4b より約 {ev['C4a']['net_pre'] - ev['C4b']['net_pre']:.0f} 万円有利（移設費がこれ以下なら C4a）。C4b は穴の縁が OB-1 から 1,000（G2 適合）。",
        f"- **PCS 9.5kW の律速**: 売電なし（逆流なし）では増設分の約 {balance81(D, 'C4b', S[('C4b', 'P95', 0)], S[('C0', 'P95', 0)])['d_self'] / G['C4b']['add_gen'] * 100:.0f}% しか自家消費にならず、残りは出力抑制・頭打ち。増設 1kWp あたりの買電減は C4a {ev['C4a']['buy_cut'] / G['C4a']['add_kwp']:.0f}・C4b {ev['C4b']['buy_cut'] / G['C4b']['add_kwp']:.0f}kWh、増設発電 1kWh あたり約 {ev['C4b']['gain_yen'] / G['C4b']['add_gen']:.1f} 円（35 円の約 1/3）。",
        f"- **売電（B）は現状（A）に勝ち、蓄電池の増設（C）は経済では元が取れない**: C5b の 20 年正味（税引前）は A {ev['C5b']['net_pre']:.1f}・B（PH）{_row_by(D['rows'], case='C5b', mode='B', pcs='PH')['net_pre']:.1f}・C +42kWh {_row_by(D['rows'], case='C5b', mode='C', dB=42)['net_pre']:.0f}・D +42kWh {_row_by(D['rows'], case='C5b', mode='D', pcs='PH', dB=42)['net_pre']:.0f} 万円（蓄電池 15 万円/kWh）。損益分岐は p*（売電が現状に勝つ）{be['p_star_BA_P95']:.2f} 円/kWh、u*（蓄電が現状に勝つ蓄電池単価）{be['u_star_CA']:.2f} 万円/kWh。",
        f"- **売電の税（追加依頼）**: 雑所得・限界税率 中（32.7%）で C5b・B・PH の 20 年の税は約 {tax_summary(D, 'C5b', 'B', 'PH', 8.5)['tax']:.1f} 万円、20 年正味は税引前 {r1['net_pre']:.1f} → 税引後 {r1['net_after']:.1f} 万円。それでも A（{ev['C5b']['net_pre']:.1f}）に勝つ。売電が現状に勝つ最低単価は税引前 {be['p_star_BA_P95']:.2f}・税引後 {be['p_star_BA_tax']:.2f} 円/kWh で、順位が逆転するのは売電単価が 2 円/kWh 前後以下のときだけ。",
        f"- **停電**: 蓄電池 +42kWh で日射ゼロ 0→4 台・曇天 2→6 台・h48 {D['outage'][('C0', 0)]['h48']:.0f}→{D['outage'][('C0', 42)]['h48']:.0f}h。PV の増設だけでは日射ゼロは 0 台のまま。",
        f"- 建蔽率は C4a {lg['C4a']['coverage'] * 100:.2f}%（余裕 {lg['C4a']['margin_m2']:.1f}m²）・C4b {lg['C4b']['coverage'] * 100:.2f}%・C5a {lg['C5a']['coverage'] * 100:.2f}%（余裕 {lg['C5a']['margin_m2']:.1f}m²）・C5b {lg['C5b']['coverage'] * 100:.2f}%（上限 60%）。",
        f"- **推奨**: 経済重視 R1（税引後）＝ **{_nm(r1)}**（20 年正味 {r1['net_after']:.1f} 万円、税引前は {dp['r1']['net_pre']:.1f}）。停電重視 R2 ＝ **{_nm(r2)}**（20 年正味 {r2['net_after']:.0f} 万円、R1 との差＝レジリエンスの費用 約 {d['resilience_cost']:.0f} 万円）。売電なし R3 ＝ **{_nm(r3)}**（{r3['net_after']:.1f} 万円）。",
    ]


def build_md(D) -> str:
    p, G, en, h = D["p"], D["gens"], D["en"], D["h"]
    S = D["sims"][0.45]
    s2c, lg, clr, rn, dec, o = D["s2c"], D["leg"], D["clr"], D["rain"], D["dec"], D["outage"]
    base = scn_default(p)
    tx = p["tax"]
    L = []
    a = L.append
    a("# 仕様 v8.1 赤枠のソーラーカーポート（人用門扉〜車両門扉の一枚屋根）と余剰電力の扱い（売電・蓄電）の試算（試算版）\n")
    a("> 施主の依頼: 「私の想定では、赤枠の範囲がソーラーポートになる案です」「売電か蓄電でどちらの収支が良くなるかも考えてください」「売電にともなって税金を払わないといけないようなら、それも加味した収益性を評価してください」\n")
    a("**試算版**（本番の間取り・外構・図面・3D・CG・IFC は変えない。finance 未反映。`stale_note_v81`）。方式 A（現状）は**逆流なし・売電なし**で余りは蓄電池（停電予約 21kWh より上）に入れ、入らなければ**出力抑制**で捨てる。所在不定（S0）の日射モデルによる。税は 2026 年時点の一般論の【仮定】で、実際の判断は税理士・電力会社・自治体に確認する。\n")
    a("## 1. 結論\n")
    L += conclusion_lines(D)
    a("")
    a("## 2. 前提と【仮定】・未確認事項・仕様書との差異\n")
    a("### 2.1 【仮定】\n")
    a(_tbl(["ID", "内容"], ASSUME))
    a("\n### 2.2 未確認事項\n")
    a(_tbl(["ID", "内容"], UNCONFIRMED))
    a("\n### 2.3 仕様書との差異（実装の判断）\n")
    for t_ in DIFFS:
        a(f"- {t_}")
    a("")
    a("## 3. 赤枠の範囲と座標\n")
    a("赤枠は図の縮尺（約 99px/m）で 13.6m × 6.4m ≒ 87m²。座標は既存の図面データから求めた（西端＝S3 の西縁、南端＝塀線 `y_gate`、東端・北端＝既存カーポート R0 の東縁・北縁）。S1・S2 は含まない。\n")
    rows = [["RF 赤枠", "[145, −10,745, 13,790, −4,345]", "87.328"], ["R0 既存カーポート", "[4,990, −10,445, 13,790, −4,345]", "53.680"], ["W 西区画（OB-1・S3 を含む）", "[145, −10,745, 4,990, −4,345]", "31.008"],
            ["SS 南の帯（既存の南の軒を 300 延長）", "[4,990, −10,745, 13,790, −10,445]", "2.640"], ["HOLE（C4b の穴）", "[1,890, −10,295, 4,990, −5,595]", "14.570"],
            ["OB-1 パッド", "[2,890, −9,295, 3,890, −6,595]（天端 FGL+2,650）", "—"]]
    a(_tbl(["要素", "矩形 [x0, y0, x1, y1] mm", "面積 m²"], rows))
    a("\n解釈 B0: 赤枠の矩形全体に既存と同じ面（傾斜 3°・北が高い・方位 12.28°）の屋根を架け、既存と同じモジュールを増設する。既存の 25 枚は位置を変えない。**赤枠の全面に屋根を架けると OB-1 が屋根の下に入り、物理的に当たる**（9 章）。\n")
    a(_tbl(["ケース", "中身", "追加屋根 m²", "新規パネル", "建蔽率 %"], [[c, t, f"{D['roofs'][c]['area']:.3f}", G[c]["n_add"], f"{lg[c]['coverage'] * 100:.2f}"] for c, t in
           (("C0", "現状"), ("C3", "v8.0 の最大の通路延長（S1＋S2＋S3）"), ("C4a", "赤枠・最大（V1）＝W∪SS 全面屋根"), ("C4b", "赤枠・OB-1 の周り 1,000 を抜く（V2）"), ("C5a", "C4a＋S1＋S2"), ("C5b", "C4b＋S1＋S2"))]))
    a("\n![配置平面図](pv_carport_v81_plan.png)\n")
    a("## 4. パネル割付と配置の組合せ\n")
    a("割付関数 `pack(rect, gap, margin, mix)` は横置き L・縦置き P・縦置き＋横置き PL の最大枚数（同数は L→P→PL）。既定 gap 20・margin 0（B5）。\n")
    rows = []
    for c in NEW_CASES:
        for b in D["blocks"][c]:
            rows.append([c, b["id"], b["name"] if "name" in b else "", b["n"], f"{b['kwp']:.2f}", "[" + ", ".join(f"{v:,.1f}" for v in b["rect"]) + "]", f"{b['z_panel']:,.1f}"])
    a(_tbl(["ケース", "ブロック", "名称", "枚数", "kWp", "パネルの外接矩形", "パネル面南端 z（絶対）"], rows))
    a("\nW 領域の gap × margin × mix（全 18 通り）と参考行:\n")
    a(_tbl(["領域", "gap", "margin", "mix", "割付", "枚数", "kWp"], [[r["region"], r["gap"], r["margin"], "あり" if r["mix"] else "なし", r["kind"], r["n"], f"{r['kwp']:.2f}"] for r in D["layouts"]]))
    a("\nmargin 300 は「メンテ通路・落雪の余白」の目安（B6。傾斜 3° は雪が滑りにくく、南の低い側＝門扉・前庭側へ落ちる。落雪止め・南の樋で受ける）。\n")
    a("## 5. 発電量（年・月・代表日・影・既存への影）\n")
    a("式: ブロックの年間発電 ＝ kWp × 1,050 × f_cp × (1 − 影損失)。影は `SS.shading_loss`（障害物＝本館・隣家・塀・OB-1・カーポートと同ケースの他ブロックの角柱）。C4a・C5a の A ブロックは OB-1 を障害物から外した参考値（B7）。\n")
    rows = []
    for c in CASES[1:]:
        g = G[c]
        for bid, gen in g["gens"].items():
            sh = g["shade"]["segs"][bid]
            ob = g["ob1_shade"].get(bid)
            rows.append([c, bid, f"{sh['direct_loss'] * 100:.2f}", f"{sh['loss'] * 100:.2f}", f"{sh['dec'] * 100:.2f}", f"{gen:,.1f}", f"{gen / next(b['kwp'] for b in (D['blocks'][c] if c in NEW_CASES else D['segs80']) if b['id'] == bid):,.1f}", "—" if ob is None else f"{ob * 100:.3f}"])
    a(_tbl(["ケース", "ブロック", "直達の影損失 %", "影損失 %（散乱込み）", "12 月の直達影損失 %", "年間発電 kWh", "kWh/kWp", "OB-1 による影損失 %"], rows))
    a("")
    a(_tbl(["ケース", "枚数計", "増設 kWp", "増設発電 kWh/年", "既存への影 kWh", "合計 kWh/年", "mult", "晴天ピーク kW（クリップ前）"],
           [[c, G[c]["n_total"], f"{G[c]['add_kwp']:.2f}", _f(G[c]["add_gen"]), _f(G[c]["cp_gen_adj"] - en["cp_gen"], 1), _f(G[c]["total_gen"]), f"{G[c]['mult']:.4f}", f"{D['peaks'][c]:.2f}"] for c in CASES]))
    a(f"\n増設屋根が既存パネルに落とす影は C4a・C5a で {G['C4a']['cp_gen_adj'] - en['cp_gen']:.1f}kWh/年（影損失 +{G['C4a']['shade']['cp_loss_delta'] * 100:.3f}%）、C4b・C5b は 0。\n")
    a("月別（S2・P95・方式 A、kWh/月）:\n")
    a(_tbl(["月"] + list(CASES), [[f"{m + 1}"] + [_f(s2c[c]["months"][m]["pv"]) for c in CASES] for m in range(12)]))
    a("\n![月別](pv_carport_v81_monthly.png)\n")
    a("48 コマ（30 分）の代表日の PV（6 ケース、晴天・曇天、12 か月）は `docs/pv_carport/v81_profiles.csv`。\n")
    a("## 6. 自家消費・抑制・蓄電池（方式 A）、PCS 9.5kW の律速の数値\n")
    rows = []
    for c in CASES:
        r = S[(c, "P95", 0)]
        ev = evaluate(D, c, "A", "P95", 0, base)
        rows.append([c, _f(r["pv"], 1), _f(r["direct"], 1), _f(r["batt"], 1), _f(r["charge"], 1), _f(r["curtail"], 1), _f(G[c]["mult"] * en["cp_gen"] - r["pv"], 1), _f(r["grid"], 1), _f(ev["buy_cut"], 1), _sg(-ev["gain_yen"])])
    a(_tbl(["ケース", "PV kWh", "直接", "蓄電放電", "充電", "抑制", "頭打ち", "買電 kWh", "買電減 kWh", "電気代差 円/年"], rows))
    a("\n**増設発電の行き先**（C0 との差、S2・P95）:\n")
    rows = []
    for c in CASES[1:]:
        b = balance81(D, c, s2c[c], s2c["C0"])
        ev = evaluate(D, c, "A", "P95", 0, base)
        rows.append([c, _f(b["add"]), _f(b["d_self"]), _f(b["d_curtail"]), _f(b["clip"]), _f(b["d_loss"], 1), _f(b["shade_existing"], 1), f"{b['d_self'] / b['add'] * 100:.1f}%", f"{ev['buy_cut'] / G[c]['add_kwp']:.0f}",
                     f"{ev['gain_yen'] / G[c]['add_gen']:.2f}", f"{(b['d_curtail'] + b['clip'] + b['d_loss']) / b['add'] * 100:.0f}%"])
    a(_tbl(["ケース", "増設発電", "Δ自家消費", "Δ出力抑制", "PCS 頭打ち", "Δ蓄電損失", "既存への影", "自家消費の割合", "増設 1kWp あたりの買電減 kWh", "増設発電 1kWh の価値 円", "捨てる割合（抑制＋頭打ち＋損失）"], rows))
    a("\nΔ自家消費＋Δ抑制＋Δ蓄電損失＋頭打ち＝増設発電＋既存への影（残差 < 0.5kWh）。**PCS 9.5kW の律速**: 晴天ピーク（クリップ前）は C4a 約 14.4・C4b 約 11.5・C5a 約 15.9・C5b 約 12.9kW で PCS 9.5kW を超えるが、頭打ちになる時間帯は蓄電池が満充電の昼で、売電なし（方式 A）では PCS を 9.9kW や PH にしても買電は 0.0kWh も変わらない（K10）。増設発電 1kWh の価値は自家消費 35 円の約 1/3。\n")
    pt = []
    for c in CASES[1:]:
        pt.append([c, f"{G[c]['kwp_nameplate']:.2f}", _f(G[c]["mult"] * en["cp_gen"] - S[(c, "P95", 0)]["pv"], 1), _f(G[c]["mult"] * en["cp_gen"] - S[(c, "P99", 0)]["pv"], 1), _f(G[c]["mult"] * en["cp_gen"] - S[(c, "PH", 0)]["pv"], 1),
                   _f(S[(c, "P95", 0)]["curtail"], 1), _f(S[(c, "PH", 0)]["curtail"], 1), _f(S[(c, "P95", 0)]["grid"] - S[(c, "PH", 0)]["grid"], 1)])
    a("PCS 案（P95＝現状 9.5kW、P99＝9.9kW に交換 5 万円、PH＝増設分の直流をハイブリッド PCS の PV 入力へ 10 万円）:\n")
    a(_tbl(["ケース", "モジュール銘板 kWp", "頭打ち P95", "頭打ち P99", "頭打ち PH", "抑制 P95", "抑制 PH（＝売電できる量）", "PH での買電減 kWh"], pt))
    a(f"\n低圧連系: PCS 合計 9.5＋{D['batt_pcs']}＝{9.5 + D['batt_pcs']:.1f}kW ≦ 低圧上限 {D['pcs_limit']}kW。モジュール合計（銘板）は C4b {G['C4b']['kwp_nameplate']:.2f}・C5b {G['C5b']['kwp_nameplate']:.2f}・C5a {G['C5a']['kwp_nameplate']:.2f}kWp で 10kW 以上（区分は U3）。\n")
    a("![行き先](pv_carport_v81_balance.png)\n")
    a("## 7. 停電時の運用\n")
    a(f"v8.0 `outage_calc` と同じ貪欲法に蓄電池の増設 ΔB を足した（E＝E0＋ΔB×0.6498、cap_kw 7.9kW 不変、停電予約は警報連動で満充電から。B10・B11・B15）。h48 ＝ E÷D×24（D 判定は 48h 以上）。\n")
    rows = []
    for c in CASES:
        r = []
        for s in p["battery_add"]["steps"]:
            oo = o[(c, s)]
            r.append(f"{oo['by']['zero']['n_units']}／{oo['by']['cloudy']['n_units']}／{oo['by']['avg']['n_units']}・{oo['cloudy_days']:.2f}日")
        rows.append([c] + r)
    a(_tbl(["ケース（台数＝日射ゼロ／曇天／晴天平均・曇天続き日数）"] + [f"ΔB＝{s}" for s in p["battery_add"]["steps"]], rows))
    a("\nh48（日射ゼロ）: " + "、".join(f"ΔB＝{s} {o[('C0', s)]['h48']:.1f}h" for s in p["battery_add"]["steps"]) + "（PV に依存しない）。売電（B）は停電時の運転に影響しない（停電中は自立運転で売電しない）。\n")
    a("## 8. 建蔽率・容積率・法令\n")
    a(_tbl(["ケース", "追加屋根 m²", "建蔽率 %", "上限 60% までの余裕 m²", "建蔽率（1m 後退の緩和・参考）%"], [[c, f"{lg[c]['add_area']:.3f}", f"{lg[c]['coverage'] * 100:.2f}", f"{lg[c]['margin_m2']:.2f}", f"{lg[c]['coverage_relaxed'] * 100:.2f}"] for c in CASES]))
    a(f"\n（建築面積 {lg['C0']['building_area']:.4f}m²＋カーポート {lg['C0']['cp_area']:.2f}m²＋追加屋根）÷敷地 {lg['C0']['site_area']:.2f}m²。屋根は全面算入（保守側）。C4a・C5a は建蔽率の余裕を大きく使う（C5a の残りは {lg['C5a']['margin_m2']:.1f}m²）。将来の物置・増築の余地が小さくなる。")
    a("緩和（令 2 条 1 項 2 号、平成 5 年建設省告示 1437 号の「高い開放性」: 外壁のない部分が連続 4m 以上・柱の間隔 2m 以上・天井高 2.1m 以上・地階を除く階数 1）は参考列だけで判定に使わない（U7）。容積率は不変（壁のない屋根は床面積に入らない【仮定】）。")
    a("防火地域・準防火地域: spec は「指定なし（仮定）」。準防火地域なら屋根（モジュール・ポリカ）の飛び火性能、延焼のおそれのある部分の扱いの確認が必要（U12）。屋根と柱のあるカーポートは建築物（法 2 条 1 号）で、都市計画区域内の 10m² を超える増築は確認申請の対象【仮定】（C4a 33.6m²・C4b 19.1m²。2025 年 4 月以降の平屋 200m² 以下の扱いは特定行政庁に確認。U7）。\n")
    a("## 9. 離隔・柱・構造・荷重・車両・OB-1\n")
    rows = []
    for c in CASES[1:]:
        k = clr[c]
        rows.append([c, "○" if D["gates"][c]["G1"] else "×", f"{k['g2']:,.1f}" if k["g2"] is not None else "—", "○" if k["g2_ok"] else "×", f"{k['g3']:,.1f}" if k["g3"] is not None else "—", "○" if D["gates"][c]["G4"] else "×",
                     "○" if D["gates"][c]["G5"] else "×", k["g6_note"], "○" if k["g6_ok"] else "×", f"{k['g7']:,.1f}" if k["g7"] is not None else "—", f"{k['g8']:,.0f}" if k["g8"] is not None else "—", "適合" if all(D["gates"][c].values()) else "**不適合**"])
    a(_tbl(["ケース", "G1 建蔽率", "G2 距離 mm", "G2", "G3 有効高さ mm", "G4", "G5 柱", "G6 差 mm", "G6", "G7 門扉 mm", "G8 境界 mm", "判定"], rows))
    a("\n**C4a・C5a は G2（OB-1 と屋根の離れ 0 < 1,000）と G6（OB-1 天端 FGL+2,650 と屋根下端の差 −89.7mm < 600）で不適合**。OB-1 の移設か屋根の嵩上げが必要で、どちらも本番データの変更なので本試算の外（参考の数値だけ出す）。C4b は穴の縁が OB-1 パッドから 1,000.0 ちょうど。")
    a("G6 の屋根下端 ＝ FGL＋2,500＋(y−cy0)·tan3°、パッドの範囲で最小（y＝−9,295）。G7 ＝ 門扉の天端 2,200 と y_gate での屋根下端 FGL+2,484.3 の差 284。G8 ＝ 追加屋根の外周と敷地境界の距離（西 2,390・南 1,500・東 1,155）。\n")
    a("柱（B12: 新しい西の架台は独立し x＝4,990 で既存とエキスパンション。SS 帯は既存の南の梁から片持ち 300）:\n")
    a(_tbl(["ケース", "本数", "最大スパン mm", "最大片持ち mm", "移動した柱", "G5"], [[c, D["posts"][c]["n"], f"{D['posts'][c]['span_max']:,.0f}", f"{D['posts'][c]['cantilever_max']:,.0f}", D["posts"][c]["moved"], "○" if D["posts"][c]["g5"] else "×"] for c in NEW_CASES]))
    a("\n柱は点で判定（配管帯 300・ポーチ・駐車枠・OB-1 パッド・アプローチ・人用門扉の開閉範囲に、点検ステップ・ガード線・宅配ボックス・門柱を足した）。梁: 柱の行（y＝−10,445／−7,400／−4,445）ごとに東西の主梁（H-200×100 級・スパン ≦3,500）、その上に南北の母屋（C-100×50 @≦1,200）【仮定】。独立基礎 600×600×D900、中間柱は 800×800×D900。")
    a("荷重（B14）: 垂直積雪量 30cm（600N/m²）・基準風速 34m/s・粗度区分 III・モジュール約 20kg/枚。片流れ 3° の独立上屋は吹上げで柱脚・基礎の引抜きが支配的になりやすい（数値の構造計算はしない。U5）。所在不定の一般値。")
    a("車両: 駐車枠の上は既存のまま（屋根下端 ≧ FGL＋2,515）、門扉の線で FGL＋2,484。車高 2.1m を超える車は不可。EV 充電は本試算の需要を変えない。OB-1 を屋根の下に置くこと（C4a）の規制確認事項は U10（C4b は穴で OB-1 の上を空けるので避けられる）。\n")
    a("## 10. 費用と回収（方式 A）\n")
    cm = p["cost_man"]
    a(f"単価【仮定・±30%・メーカー見積なし】: 架台 {cm['frame_per_m2']} 万円/m²、ポリカ {cm['poly_per_m2']} 万円/m²、PV {cm['pv_per_kwp']:.0f} 万円/kWp、割引・劣化・保守費なし、20 年。PV 増分＝（PV 屋根の計）−（同じ面積のポリカ屋根の計）。\n")
    rows = []
    for c in CASES[1:]:
        cr, ev = D["costs"][c], evaluate(D, c, "A", "P95", 0, base)
        lo, hi = W.payback(cr["pv_incr"] * 0.7, ev["gain_yen"]), W.payback(cr["pv_incr"] * 1.3, ev["gain_yen"])
        rows.append([c, f"{cr['frame']:.1f}", f"{cr['total_pv']:.1f}", f"{cr['total_poly']:.1f}", f"{cr['pv_incr']:.1f}", _f(ev["gain_yen"]), f"{ev['payback_pre']:.1f}", f"{ev['net_pre']:.1f}", f"{lo:.1f}〜{hi:.1f}"])
    a(_tbl(["ケース", "架台", "計（PV 屋根）", "計（ポリカ屋根）", "PV 増分", "買電減 円/年", "回収 年", "20 年正味 万円", "回収年 ±30%"], rows))
    a(f"\n参考: **OB-1 移設の損益分岐** ＝ 20 年正味(C4a) − 20 年正味(C4b) ＝ {evaluate(D, 'C4a', 'A', 'P95', 0, base)['net_pre'] - evaluate(D, 'C4b', 'A', 'P95', 0, base)['net_pre']:.1f} 万円（方式 A）。移設費（電気工事・基礎・届出）がこれ以下なら C4a のほうが有利。移設先は検討しない。\n")
    a("## 11. 余剰の扱い: 売電か蓄電か\n")
    a("### 11.1 方式とモデルの限界\n")
    a(_tbl(["方式", "内容", "計算"], [["A", "現状。逆流なし・売電なし、余りは出力抑制", "S2・P95"], ["B", "売電あり（系統連系・逆潮流あり）。蓄電池は現状のまま", "売電量＝同じ PCS 案の抑制量"],
                                  ["C", "売電なし。蓄電池を ΔB＝42/84/126kWh 増設", "`battery_patch`。停電予約 21kWh は不変"], ["D", "B＋C。蓄電池を増設し、それでも余った分を売る", "売電量＝C の実効抑制量"]]))
    a("\n**モデルの限界**: 代表日（晴天・曇天 × 平日・休日）ごとに SOC を日内で回す。蓄電池が大きくなると 1 日で使い切れない分が「充電したが放電されない」として残る（日をまたぐ融通を表せない）。未使用の蓄え＝充電−放電/η、実効抑制＝抑制＋未使用の蓄え（方式 D では売電に回る）、楽観上限＝日をまたぐ融通が完全なとき（買電減＋未使用×η）。**+42kWh を超える増設は代表日モデルでは買電をそれ以上減らさない**（夜間の需要は +42 で賄い切る）。\n")
    rows = [[r["case"], r["dB"], _f(r["grid"], 1), _f(r["buy_cut"], 1), _f(r["curtail"], 1), _f(r["unused"], 1), _f(r["eff_curtail"], 1), _f(r["d_discharge"], 1), f"{r['cycles']:.1f}", f"{r['life']:.1f}"] for r in D["battery"] if r["case"] in ("C0", "C4b", "C5b")]
    a(_tbl(["ケース", "ΔB", "買電 kWh", "買電減", "抑制", "未使用の蓄え", "実効抑制", "Δ放電", "年サイクル", "寿命 年"], rows))
    a("\n### 11.2 費用・単価【仮定】\n")
    a(_tbl(["項目", "値"], [["買電単価", "35 円/kWh"], ["売電単価 p", "基準 8.5 円/kWh（FIT 終了後・非 FIT の相場）、感度 15・20 円/kWh（買取制度の区分・単価・地域活用要件は U13）"], ["系統連系・逆潮流の費用", "15 万円（±30%、工事費負担金を除く）"],
                                  ["蓄電池の単価 u", "基準 15 万円/kWh（設置込み）、感度 8・10・20"], ["蓄電池の寿命 L", "min(15 年, 6,000 サイクル÷年サイクル数)、20 年の費用＝u×ΔB×20/L"], ["PCS", "P99 5 万円・PH 10 万円"]]))
    a("\n### 11.3 20 年正味（税引前・税引後）と回収年（p＝8.5・u＝15）\n")
    a("20 年正味（万円）＝ 年の利得 × 20 ÷ 1e4 − 追加費用。年の利得＝買電減×35＋売電量×p。税引後は売電の税（11.5）を引く（A・C は売電収入がなく税なし）。\n")
    rows = []
    for c in CASES:
        row = [c]
        for mode, pc, dB in (("A", "P95", 0), ("B", "P95", 0), ("B", "PH", 0), ("C", "P95", 42), ("D", "PH", 42)):
            e = evaluate(D, c, mode, pc, dB, base)
            row.append(f"{e['net_pre']:.1f}／{e['net_after']:.1f}")
        rows.append(row)
    a(_tbl(["ケース（税引前／税引後）", "A", "B・P95", "B・PH", "C +42", "D +42・PH"], rows))
    a("\nC4a・C5a は G2・G6 不適合（OB-1 を移設した場合の参考値）。")
    a("")
    rows = []
    for c in ("C0", "C4b", "C5b"):
        for pc in ("P95", "PH"):
            for pr in p["export"]["prices"]:
                e = evaluate(D, c, "B", pc, 0, dict(base, p=pr))
                rows.append([c, pc, f"{pr:g}", _f(e["sale"]), f"{e['net_pre']:.1f}", f"{e['tax_total']:.1f}", f"{e['net_after']:.1f}", "—" if e["payback_pre"] is None else f"{e['payback_pre']:.1f}", "—" if e["payback_after"] is None else f"{e['payback_after']:.1f}"])
    a("売電（方式 B）の p 別（限界税率 中）:\n")
    a(_tbl(["ケース", "PCS", "p 円/kWh", "売電量 kWh/年", "20 年正味（税引前）", "20 年の税", "20 年正味（税引後）", "回収年（税引前）", "回収年（税引後）"], rows))
    a("\n全 576 行（ケース × 方式 × PCS × ΔB × p × u）は `docs/pv_carport/v81_surplus.csv`。")
    a("\n### 11.4 1kWh あたりの価値\n")
    e5 = evaluate(D, "C5b", "C", "P95", 42, base)
    a(f"自家消費 35 円/kWh・売電 p（8.5 円/kWh）・蓄電経由 ＝ 35×η(0.95)−蓄電池の費用÷20 年の Δ放電量。C5b +42kWh は Δ放電 約 {e5['dis']:.0f}kWh/年、蓄電池費用（20 年）{e5['batt20']:.0f} 万円で、**蓄電経由 約 {e5['batt_value_yen_per_kwh']:,.0f} 円/kWh（大きなマイナス）**。蓄電池の増設は 1 台（42kWh）で買電減 約 {e5['inc_cut']:.0f}〜{evaluate(D, 'C0', 'C', 'P95', 42, base)['inc_cut']:.0f}kWh/年（約 0.6〜1.1 万円/年）にとどまる。\n")
    a("### 11.5 売電の税（追加依頼）\n")
    a("**一般論と【仮定】（2026 年時点。最新の法令・自治体の取扱いは未確認で、実際の判断は税理士・電力会社・自治体に確認する。U15）**\n")
    a("- **所得区分**: 家庭用の小規模な売電は雑所得が一般的（事業的規模でなければ）。事業所得（事業的規模・開業届・青色申告）・不動産所得として扱われる場合もあり、扱いが分かれうる。基準は雑所得（赤字は他の所得と通算できない）、事業所得の扱い（赤字を通算できる）は感度。自家消費分は収入に含まれない。")
    a("- **申告不要の特例**: 「給与所得者で給与以外の所得が 20 万円以下」の特例は、この世帯が国保・年金加入（給与所得者ではない。大人 2 名 45 歳・子 9 歳、household_v71 の前提）なので使えない前提。使える場合（所得税なし。住民税の申告と国保の算定は別に残る）は感度。")
    a(f"- **所得**＝売電収入−必要経費。経費＝売電に按分した減価償却（PV 増分＋PCS。売電量÷PV 発電量で按分、耐用年数 {tx['life_pv_years']} 年・定額法）＋系統連系費（{p['cost_man']['grid_connect']:.0f} 万円・全額売電に帰属）＋（方式 D の）蓄電池の 20 年費用の按分。保険・保守・償却資産税は 0（本体試算と同じ。償却資産税 1.4% は感度）。売電が小さいと経費が収入を上回り、雑所得は赤字になっても税は 0（赤字は他の所得と通算できず、経費が使い切れない）。")
    mr = {lv: marginal_rates(tx, lv) for lv in ("low", "mid", "high")}
    a("- **税率**（売電所得は総合課税。株・債券の配当・譲渡益の 20.315%・新 NISA 枠内の非課税とは別）: 所得税（超過累進）×1.021（復興特別所得税 2.1%）＋住民税 10%＋国保の所得割（household_v71 の医療 7.5%＋支援金 2.5%＋介護 2.2%＋子ども 0.25%＝12.45%。上限 112 万円/年は世帯所得 400 万円の中経路では未達として無視）。")
    a(_tbl(["限界税率の水準", "所得税の段", "所得税（復興込み）", "住民税", "国保の増加", "合計"], [[LEVEL_JP[lv], f"{tx['income_tax_levels'][lv] * 100:.0f}%", f"{mr[lv]['income'] * 100:.2f}%", f"{mr[lv]['resident'] * 100:.0f}%", f"{mr[lv]['kokuho'] * 100:.2f}%", f"{mr[lv]['total'] * 100:.1f}%"] for lv in ("low", "mid", "high")]))
    a("\n- **消費税**: 免税事業者（課税売上高 1,000 万円以下）の前提でインボイス不要。売電収入は年数万円規模。")
    a("- **固定資産税（償却資産）**: 家庭用（10kW 未満の住宅用）は課税対象外の取扱いが一般的。事業用扱いなら償却資産税（標準税率 1.4%）の対象になりうる（感度）。**届出**: 10kW 以上は小規模事業用電気工作物の基礎情報の届出（低圧 10〜50kW）、開業届の要否は所得区分による（U3・U15）。")
    a("\n**C5b・方式 B・PH（p＝8.5・限界税率 中）の年次（1・10・17・18・20 年目）**:\n")
    tsum = tax_summary(D, "C5b", "B", "PH", 8.5)
    sch = tsum["e"]["sched"]
    a(_tbl(["年", "売電収入 円", "減価償却 円", "所得 円", "所得税＋復興 円", "住民税 円", "国保の増加 円", "税合計 円", "税引後 円"],
           [[x["year"], _f(x["revenue"]), _f(x["depreciation"]), _f(x["income"]), _f(x["income_tax"] + x["recon"]), _f(x["resident"]), _f(x["kokuho"]), _f(x["tax"]), _f(x["after_tax"])] for x in sch if x["year"] in (1, 10, 17, 18, 20)]))
    a("\n17 年で減価償却が終わるため 18 年目から経費が減って税が増える。20 年分は `docs/pv_carport/v81_tax.csv`。\n")
    a("売電（方式 B）の 20 年の収支（限界税率 中、万円）:\n")
    rows = []
    for case, mode, pc in TAX_OPTIONS:
        for pr in p["export"]["prices"]:
            ts = tax_summary(D, case, mode, pc, pr)
            rows.append([f"{case}・{pc}", f"{pr:g}", f"{ts['revenue']:.1f}", f"{ts['expense']:.1f}", f"{ts['income']:.1f}", f"{ts['tax']:.1f}", f"{ts['e']['net_pre']:.1f}", f"{ts['e']['net_after']:.1f}"])
    a(_tbl(["ケース・PCS", "p 円/kWh", "売電収入", "必要経費", "所得", "税", "20 年正味（税引前）", "20 年正味（税引後）"], rows))
    a("")
    a("## 12. 損益分岐（売電単価・蓄電池単価）\n")
    a("p*_BA＝売電が現状（出力抑制）に勝つ最低単価、p*_BC＝売電が蓄電池増設に勝つ最低単価、u*_CA＝蓄電池増設が現状に勝つ蓄電池単価（万円/kWh）、u*_CB＝同じく売電に勝つ単価、u*_DB＝売電しながら蓄電池を足す D が B に勝つ単価。「税引後」は売電の税を引いた数値（数値で解く）。\n")
    rows = []
    for r in D["breakeven"]:
        if r["dB"] == 42 and r["p"] == 8.5:
            rows.append([r["case"], f"{r['p_star_BA_P95']:.2f}", f"{r['p_star_BA']:.2f}", f"{r['p_star_BA_tax']:.2f}", "0 円でも売電が勝つ" if r["p_star_BC"] <= 1e-9 else f"{r['p_star_BC']:.2f}", f"{r['u_star_CA']:.2f}",
                         "どの単価でも売電に負ける" if r["u_star_CB"] is None else f"{r['u_star_CB']:.2f}", "—" if r["u_star_DB"] is None else f"{r['u_star_DB']:.2f}", "—" if r["u_star_DB_tax"] is None else f"{r['u_star_DB_tax']:.2f}", f"{r['u_star_upper']:.2f}"])
    a(_tbl(["ケース（ΔB 42・p 8.5）", "p*_BA(P95) 円/kWh", "p*_BA(PCS 最良)", "p*_BA 税引後", "p*_BC", "u*_CA 万円/kWh", "u*_CB", "u*_DB（税引前）", "u*_DB（税引後）", "u*_CA 楽観上限"], rows))
    a("\nΔB＝84・126、p＝15・20 の全行は `docs/pv_carport/v81_breakeven.csv`。\n")
    bx = _row_by(D["breakeven"], case="C5b", dB=42, p=8.5)
    a(f"**読み方**: C5b で売電（P95）が現状に勝つ最低単価は税引前 {bx['p_star_BA_P95']:.2f}・税引後 {bx['p_star_BA_tax']:.2f} 円/kWh（連系費用 15 万円を 20 年の売電量で回収する単価）。売電単価が 8.5 円/kWh でも税引後の順位は変わらない。蓄電池単価が u*_CA（約 {bx['u_star_CA']:.2f} 万円/kWh）を下回れば蓄電池の増設が現状に勝つが、基準 15 万円/kWh の 1/30 以下で非現実的。売電（B）に勝つ単価は無い（u*_CB＝どの単価でも売電に負ける）。D が B に勝つのは u ≦ u*_DB（税引前 {bx['u_star_DB']:.2f}・税引後 {bx['u_star_DB_tax']:.2f} 万円/kWh）のとき。**税の影響**: 税は売電を目減りさせるが（p*_BA は税引前から約 0.1 円/kWh 上がる）、売電と他の方式の順位が逆転するのは売電単価がこの p*（約 2 円/kWh）以下のときだけで、基準 8.5 円/kWh では逆転しない。\n")
    a("![損益分岐](pv_carport_v81_breakeven.png)\n")
    a("## 13. 比較表\n")
    with open(ROOT / "docs" / "pv_walkway" / "v80_cases.csv", encoding="utf-8") as f:
        r80 = {r[0]: r for r in list(csv.reader(f))[1:]}
    hd = ["項目", "C0", "C3", "C4a", "C4b", "C5a", "C5b", "（参考）v8.0 C1", "（参考）v8.0 C2"]

    def line(nm, fn, ref=None):
        return [nm] + [fn(c) for c in CASES] + (ref or ["", ""])
    ev = {c: evaluate(D, c, "A", "P95", 0, base) for c in CASES}
    rows = [line("枚数計", lambda c: G[c]["n_total"], [r80["C1"][2], r80["C2"][2]]),
            line("増設 kWp", lambda c: f"{G[c]['add_kwp']:.2f}", [r80["C1"][4], r80["C2"][4]]),
            line("増設発電 kWh/年", lambda c: _f(G[c]["add_gen"]), [_f(float(r80["C1"][5])), _f(float(r80["C2"][5]))]),
            line("買電減 kWh/年（S2・A）", lambda c: _f(ev[c]["buy_cut"]), [_f(float(r80["C1"][18])), _f(float(r80["C2"][18]))]),
            line("抑制 kWh/年", lambda c: _f(s2c[c]["curtail"]), [_f(float(r80["C1"][16])), _f(float(r80["C2"][16]))]),
            line("電気代差 円/年", lambda c: _sg(-ev[c]["gain_yen"]), [_sg(-float(r80["C1"][19])), _sg(-float(r80["C2"][19]))]),
            line("20 年正味（A）万円", lambda c: f"{ev[c]['net_pre']:.1f}"),
            line("20 年正味（B・PH・税引後）万円", lambda c: f"{evaluate(D, c, 'B', 'PH', 0, base)['net_after']:.1f}"),
            line("建蔽率 %", lambda c: f"{lg[c]['coverage'] * 100:.2f}", [r80["C1"][22], r80["C2"][22]]),
            line("停電（日射ゼロ／曇天／晴天平均）", lambda c: f"{o[(c, 0)]['by']['zero']['n_units']}／{o[(c, 0)]['by']['cloudy']['n_units']}／{o[(c, 0)]['by']['avg']['n_units']}", [f"{r80['C1'][24]}／{r80['C1'][25]}／{r80['C1'][26]}", f"{r80['C2'][24]}／{r80['C2'][25]}／{r80['C2'][26]}"]),
            line("門→玄関の濡れる m", lambda c: f"{rn[c]['gate']:.2f}", [r80["C1"][28], r80["C2"][28]]),
            line("G1〜G8", lambda c: "適合" if all(D["gates"][c].values()) else "不適合")]
    a(_tbl(hd, rows))
    a("")
    a("## 14. 推奨\n")
    a("規則（`decide81`、純粋関数）: **必須**＝G1〜G8 すべて適合・レジリエンスが C0 より悪化しない（曇天 ≧ C0、h48 ≧ 48）。**R1（経済）**＝必須を満たす中で 20 年正味（p 8.5・u 15）が最大（差 1.0 万円未満なら増設 kWp → ΔB → 初期費用の小さい方）。**税引後の 20 年正味で判定**し、税引前も併記する。**R2（レジリエンス重視）**＝必須を満たし日射ゼロでも 1 台以上運転できる中で最大。**R3（売電しない場合）**＝方式 A に限った R1。不適合ケース（C4a・C5a）は「OB-1 を移設すれば」の参考として残し、推奨から外す。\n")
    d1 = D["dec_pre"]
    rows = [["R1 経済重視", _nm(dec["r1"]), f"{dec['r1']['net_pre']:.1f}", f"{dec['r1']['net_after']:.1f}", f"{dec['r1']['n_zero']}／{dec['r1']['n_cloudy']}／{dec['r1']['n_avg']}", f"{dec['r1']['h48']:.0f}"],
            ["R1（税引前で判定した場合）", _nm(d1["r1"]), f"{d1['r1']['net_pre']:.1f}", f"{d1['r1']['net_after']:.1f}", f"{d1['r1']['n_zero']}／{d1['r1']['n_cloudy']}／{d1['r1']['n_avg']}", f"{d1['r1']['h48']:.0f}"],
            ["R2 停電重視", _nm(dec["r2"]), f"{dec['r2']['net_pre']:.1f}", f"{dec['r2']['net_after']:.1f}", f"{dec['r2']['n_zero']}／{dec['r2']['n_cloudy']}／{dec['r2']['n_avg']}", f"{dec['r2']['h48']:.0f}"],
            ["R3 売電なし", _nm(dec["r3"]), f"{dec['r3']['net_pre']:.1f}", f"{dec['r3']['net_after']:.1f}", f"{dec['r3']['n_zero']}／{dec['r3']['n_cloudy']}／{dec['r3']['n_avg']}", f"{dec['r3']['h48']:.0f}"]]
    a(_tbl(["規則", "選ぶ案", "20 年正味（税引前）万円", "20 年正味（税引後）万円", "日射ゼロ／曇天／晴天平均の台数", "h48"], rows))
    a(f"\n**R1 と R2 の差（＝レジリエンスの費用）は 20 年正味（税引後）で約 {dec['resilience_cost']:.0f} 万円**。停電に強い（D 判定 48h）ことを重視するなら、蓄電池 +42kWh で日射ゼロの運転台数が 0→4 台になる代わりに、経済では約 {dec['resilience_cost']:.0f} 万円の持ち出しになる。売電（B）は停電時の運転に影響しない。")
    rp = dec["rain_pick"]
    a(f"**雨よけ**（v8.0 と同じ規則）: ポリカ屋根の費用÷門→玄関の濡れる長さの減少 m が最小のケースは **{rp}**（{dec['per_m'][rp]:.1f} 万円/m）。C3・C5b は門→玄関が濡れない。屋根の価値は施主の判断。\n")
    a("### 感度（売電単価・蓄電池単価・費用 ±30%・PV 単価・日照率・限界税率・申告不要の特例・事業所得・償却資産税）\n")
    rows = [[s["label"], s["r1"], f"{s['r1_net']:.1f}", s["r1_pre"], f"{s['r1_pre_net']:.1f}", s["r2"], f"{s['r2_net']:.0f}", s["r3"], f"{s['r3_net']:.1f}"] for s in D["sens"]]
    a(_tbl(["条件", "R1（税引後で判定）", "正味", "R1（税引前で判定）", "正味", "R2", "正味", "R3", "正味"], rows))
    chg = [s["label"] for s in D["sens"] if (s["r1"] or "").split("・")[:2] != ["C5b", "B"] or (s["r3"] or "") != "C5b・A・P95"]
    a("\n**逆転する条件**: " + ("基準の R1（C5b・B）・R3（C5b・A）は感度の範囲でほぼ変わらない。変わるのは PCS（P95/PH）の選択だけ（B のとき PH の追加 10 万円が税・費用・日照率で回収できるかどうか）。" if not chg else "R1 または R3 が基準と変わる条件: " + "、".join(chg) + "。") +
      " u ≦ u*_DB なら R1 が D（売電しながら蓄電池）に変わる。p ≦ p*_BA（約 2 円/kWh）なら B が A に負ける。限界税率（低・中・高）と申告不要の特例の有無では R1 は変わらず、20 年正味が約 ±数万円動くだけ。\n")
    a("## 15. 既存値の不変\n")
    bs2 = D["base_s2"]
    a(_tbl(["項目", "既存", "本試算（C0）"], [["cp_gen kWh/年", "10,644.125", f"{G['C0']['total_gen']:,.3f}"], ["S2 買電 kWh/年", "12,721.8", f"{S[('C0', 'P95', 0)]['grid']:,.1f}"], ["S2 需要・ライフライン円", "21,058.8・618,523.8", f"{bs2['demand']:,.1f}・{bs2['total_yen']:,.1f}"],
                                    ["空調 kWh/年", "9,791.6", f"{bs2['hvac_kwh']:,.1f}"], ["停電 日射ゼロ／曇天／晴天平均", "0／2／6", f"{o[('C0', 0)]['by']['zero']['n_units']}／{o[('C0', 0)]['by']['cloudy']['n_units']}／{o[('C0', 0)]['by']['avg']['n_units']}"],
                                    ["建蔽率（C0）", "48.69%", f"{lg['C0']['coverage'] * 100:.2f}%"], ["C3 の増設発電・買電（v8.0 と同じ）", "2,992.7・11,670.9", f"{G['C3']['add_gen']:,.1f}・{s2c['C3']['grid']:,.1f}"]]))
    a("\n既存の src・本番の間取り・外構データ・図面・3D・CG・IFC・finance は変えない（spec.yaml は末尾に追記のみ）。受入基準 K01〜K25 は `docs/pv_carport/v81_checks.csv`。\n")
    a("## 16. 生成物・実行方法・試験\n")
    a("- 生成物: `src/pv_carport_v81.py`・`docs/pv_carport_v81.md`・`docs/pv_carport/v81_*.csv`（14 本）・`docs/pv_carport_v81_{plan,monthly,balance,breakeven}.png`・ブリーフ 87 章・README・`dist/render/render_log.json` の `stale_note_v81`・`spec.yaml` の `pv_carport_v81`（追記のみ）・`tests/test_v81.py`。")
    a("- 実行: `python3 src/pv_carport_v81.py --write`（決定的。約 2 分）。")
    a("- **注意: v7.8 / v7.9 の `--write` は 84/85 章以降を置き換える。v7.9 → v8.0 → v8.1 の順に実行する**（v8.0・v8.1 の `--write` は自分の章だけを置き換え、87 章は残る）。")
    a("- 試験: `python3 -m pytest tests/test_v81.py -q`。")
    a(f"- {STALE_V81.replace('v8.1: ', '')}（`stale_note_v81`。`stale_since` は v7.0 のまま）。")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ ブリーフ・README・render_log
def brief_text(D) -> str:
    G, p, k, lg, dec, o = D["gens"], D["p"], D["clr"], D["leg"], D["dec"], D["outage"]
    base = scn_default(p)
    ev = {c: evaluate(D, c, "A", "P95", 0, base) for c in CASES}
    S = D["sims"][0.45]
    be = _row_by(D["breakeven"], case="C5b", dB=42, p=8.5)
    ts = tax_summary(D, "C5b", "B", "PH", 8.5)
    L = []
    a = L.append
    a("## 87. 赤枠のソーラーカーポート（人用門扉〜車両門扉）と売電・蓄電の比較（v8.1）\n")
    a("### 87.1 依頼と解釈\n")
    a("施主の依頼: 「私の想定では、赤枠の範囲がソーラーポートになる案です」「売電か蓄電でどちらの収支が良くなるかも考えてください」「売電にともなって税金を払わないといけないようなら、それも加味した収益性を評価してください」。"
      "赤枠 RF＝[145, −10,745, 13,790, −4,345]（13.645×6.400m＝87.328m²。S3 の西縁〜既存カーポートの東縁、塀線〜既存カーポートの北縁。S1・S2 は含まない）に、既存と同じ面（3°・方位・高さ）の屋根と同じモジュールを増設する案（解釈 B0）。既存の 25 枚は動かさない。**試算版**（本番の間取り・外構・図面・3D・CG・IFC は変えない）。finance 未反映。\n")
    a("### 87.2 範囲・配置・判定\n")
    rows = [[c, G[c]["n_add"], f"{G[c]['add_kwp']:.2f}", f"{D['roofs'][c]['area']:.3f}", f"{lg[c]['coverage'] * 100:.2f}", "適合" if all(D["gates"][c].values()) else "**不適合**", k[c]["g6_note"]] for c in CASES[1:]]
    a(_tbl(["ケース", "増設枚数", "増設 kWp", "追加屋根 m²", "建蔽率 %", "G1〜G8", "G6 OB-1 天端との差 mm"], rows))
    a(f"\n**C4a（赤枠の全面）は OB-1 に当たり成立しない**: OB-1 天端 FGL+2,650 が屋根下端 FGL+2,560 を {-k['C4a']['g6']:.1f}mm 突き抜け、OB-1 と屋根の離れ（規則 1,000）も 0（G2・G6 不適合。C5a も同じ）。OB-1 の移設か屋根の嵩上げが必要（本番データの変更なので試算の外）。C4b は OB-1 の周り 1,000 を抜いた穴あき屋根で、G2 が 1,000.0 ちょうどで適合。C4a の参考値は OB-1 を移設した場合。OB-1 移設の損益分岐＝20 年正味の差 {ev['C4a']['net_pre'] - ev['C4b']['net_pre']:.1f} 万円（方式 A）。\n")
    a("### 87.3 発電と方式 A の結果\n")
    rows = [[c, G[c]["n_total"], f"{G[c]['add_kwp']:.2f}", _f(G[c]["add_gen"]), _f(ev[c]["buy_cut"]), _f(S[(c, "P95", 0)]["curtail"]), _sg(-ev[c]["gain_yen"]), f"{ev[c]['incr']:.1f}", "—" if ev[c]["payback_pre"] is None else f"{ev[c]['payback_pre']:.1f}", f"{ev[c]['net_pre']:.1f}",
             f"{o[(c, 0)]['by']['zero']['n_units']}／{o[(c, 0)]['by']['cloudy']['n_units']}／{o[(c, 0)]['by']['avg']['n_units']}"] for c in CASES]
    a(_tbl(["ケース", "枚数計", "増設 kWp", "増設発電 kWh/年", "買電減 kWh/年（S2）", "抑制 kWh/年", "電気代差 円/年", "PV 増分 万円", "回収 年", "20 年正味 万円", "停電 日射ゼロ／曇天／晴天平均 台"], rows))
    a("\n**PCS 9.5kW の律速**: 売電なし（逆流なし）では増設分のうち家で使えるのは約 1/3（増設 1kWp あたりの買電減は C4a "
      f"{ev['C4a']['buy_cut'] / G['C4a']['add_kwp']:.0f}・C4b {ev['C4b']['buy_cut'] / G['C4b']['add_kwp']:.0f}kWh、増設発電 1kWh の価値 約 {ev['C4b']['gain_yen'] / G['C4b']['add_gen']:.1f} 円）。残りは出力抑制と頭打ち。PCS を 9.9kW や PH にしても方式 A の買電は変わらない（売電するときだけ価値がある）。影損失は C4a の既存カーポートへ +0.035%（約 −4kWh/年）、C4b は 0。\n")
    a("### 87.4 余剰の扱い（売電・蓄電・損益分岐・レジリエンス・売電の税）\n")
    rows = []
    for c in ("C0", "C4b", "C5b", "C4a"):
        row = [c + ("（参考）" if c == "C4a" else "")]
        for mode, pc, dB in (("A", "P95", 0), ("B", "P95", 0), ("B", "PH", 0), ("C", "P95", 42), ("D", "PH", 42)):
            e = evaluate(D, c, mode, pc, dB, base)
            row.append(f"{e['net_pre']:.1f}／{e['net_after']:.1f}")
        rows.append(row)
    a(_tbl(["ケース（20 年正味 万円、税引前／税引後。p 8.5・u 15）", "A 現状", "B 売電・P95", "B 売電・PH", "C 蓄電池 +42", "D 売電＋蓄電池 +42・PH"], rows))
    a(f"\n経済は **売電（B）> 現状（A）≫ 蓄電池増設（C）**。蓄電池は +42kWh で買電減 約 {evaluate(D, 'C5b', 'C', 'P95', 42, base)['inc_cut']:.0f}kWh/年（約 1 万円/年）にとどまり、630 万円（u 15）に対して元が取れない。損益分岐: 売電が現状に勝つ最低単価 p*＝{be['p_star_BA_P95']:.2f} 円/kWh（税引後 {be['p_star_BA_tax']:.2f}）、蓄電が現状に勝つ蓄電池単価 u*＝{be['u_star_CA']:.2f} 万円/kWh、蓄電が売電に勝つ単価は無い（どの単価でも売電に負ける）、売電しながら蓄電池を足す D が B に勝つ単価 u*_DB＝{be['u_star_DB']:.2f} 万円/kWh（税引後 {be['u_star_DB_tax']:.2f}）。"
      "代表日モデルの限界: +42 を超える増設は買電をそれ以上減らさない（楽観上限は 11.2 節）。\n")
    a(f"**停電**: 蓄電池 +42kWh で日射ゼロ 0→4 台・曇天 2→6 台・晴天平均 6→9 台、h48 {o[('C0', 0)]['h48']:.0f}→{o[('C0', 42)]['h48']:.0f}h（C0）。PV の増設だけでは日射ゼロは 0 台のまま。売電（B）は停電時の運転に影響しない。\n")
    a(f"**売電の税**（雑所得・申告不要の特例なし・限界税率 中 32.7%＝所得税 10%×1.021＋住民税 10%＋国保 12.45%。2026 年時点の一般論の【仮定】で、実際の判断は税理士・電力会社・自治体に確認）: C5b・B・PH（p 8.5）の 20 年の売電収入 {ts['revenue']:.1f} 万円・必要経費 {ts['expense']:.1f} 万円・所得 {ts['income']:.1f} 万円・税 {ts['tax']:.1f} 万円で、20 年正味は税引前 {ts['e']['net_pre']:.1f} → 税引後 {ts['e']['net_after']:.1f} 万円。税を引いても A（{ev['C5b']['net_pre']:.1f}）に勝ち、順位が逆転するのは売電単価が約 2 円/kWh 以下のときだけ。限界税率（低 27.6%・高 42.9%）・申告不要の特例・事業所得（赤字通算）・償却資産税でも R1 は変わらない。\n")
    a("### 87.5 推奨（数値規則）\n")
    a(f"1. **R1 経済重視（税引後の 20 年正味で判定）**: **{_nm(dec['r1'])}**（税引後 {dec['r1']['net_after']:.1f} 万円、税引前 {dec['r1']['net_pre']:.1f}）。\n2. **R2 停電重視**: **{_nm(dec['r2'])}**（{dec['r2']['net_after']:.0f} 万円。R1 との差＝レジリエンスの費用 約 {dec['resilience_cost']:.0f} 万円）。\n3. **R3 売電なし**: **{_nm(dec['r3'])}**（{dec['r3']['net_after']:.1f} 万円）。\n4. 雨よけ: {dec['rain_pick']}（ポリカ屋根 {dec['per_m'][dec['rain_pick']]:.1f} 万円/m。門→玄関が濡れない）。C4a・C5a は OB-1 を移設すれば成立するため参考で、推奨から外す。\n")
    a("### 87.6 生成物・未確認\n")
    a("`src/pv_carport_v81.py`・`docs/pv_carport_v81.md`・`docs/pv_carport/v81_*.csv`（14 本）・`docs/pv_carport_v81_{plan,monthly,balance,breakeven}.png`・`spec.yaml` の `pv_carport_v81`（追記のみ）・`tests/test_v81.py`。`render_log.json` に `stale_note_v81`（図面・3D・CG・IFC は再生成していない）。費用は±30%・メーカー見積なし。所在不定（S0）の日射モデル。")
    a("未確認: " + "／".join(f"{kk} {v.split('。')[0].split('（')[0]}" for kk, v in UNCONFIRMED) + "。詳細は `docs/pv_carport_v81.md` の 2 章。注意: `laundry_v78.py`・`laundry_v79.py` の `--write` は 84/85 章以降を置き換えるので、v7.9 → v8.0 → v8.1 の順に実行する。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    G, dec, lg = D["gens"], D["dec"], D["leg"]
    base = scn_default(D["p"])
    ev = {c: evaluate(D, c, "A", "P95", 0, base) for c in CASES}
    return (f"**v8.1**（赤枠のソーラーカーポートと売電・蓄電の比較）: 人用門扉から車両門扉まで一枚屋根にする赤枠案を試算。C4a（赤枠の全面）は OB-1 の天端が屋根下端を {-D['clr']['C4a']['g6']:.1f}mm 突き抜けて不成立、"
            f"C4b（OB-1 の周り 1,000 を抜く）は +{G['C4b']['n_add']} 枚・+{G['C4b']['add_kwp']:.2f}kWp・+{G['C4b']['add_gen']:,.0f}kWh/年、C5b（＋S1・S2）は +{G['C5b']['n_add']} 枚・+{G['C5b']['add_kwp']:.2f}kWp・+{G['C5b']['add_gen']:,.0f}kWh/年・20 年正味 {ev['C5b']['net_pre']:.1f} 万円。"
            f"PV PCS 9.5kW の律速で売電なしでは増設分の約 1/3 しか使えない。売電（税引後 {dec['r1']['net_after']:.1f} 万円）> 現状 > 蓄電池増設（経済では元が取れないが停電に強くなる）。売電の税を加味した損益分岐も出した。"
            f"推奨: 経済重視 {_nm(dec['r1'])}・停電重視 {_nm(dec['r2'])}・売電なし {_nm(dec['r3'])}。建蔽率 C5b {lg['C5b']['coverage'] * 100:.2f}%。"
            "試算版（本番の間取り・外構・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v81`。"
            "`python3 src/pv_carport_v81.py --write` で生成（v7.9 → v8.0 → v8.1 の順に実行）、`python3 -m pytest tests/test_v81.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d["stale_note_v81"] = STALE_V81
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    """87 章の append。既に 87 章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。86 章以前は変えない。"""
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    new = brief_text(D)
    i = t.find("\n## 87. ")
    if i >= 0:
        j = t.find("\n## ", i + 1)
        t = t[: i + 1] + new + (("\n" + t[j + 1:]) if j >= 0 else "")
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path, D) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    para = readme_text(D)
    art = "- `docs/pv_carport_v81.md`・`docs/pv_carport/v81_*.csv`・`docs/pv_carport_v81_{plan,monthly,balance,breakeven}.png`（v8.1：赤枠のソーラーカーポートと売電・蓄電の比較。`src/pv_carport_v81.py`）"
    cmds = ["python3 src/pv_carport_v81.py --write               # v8.1 赤枠のソーラーカーポートと売電・蓄電の試算（CSV 14 本・PNG 4 枚・md。決定的。v7.9→v8.0 の --write の後に実行する）",
            "python3 -m pytest tests/test_v81.py -q           # v8.1 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.1**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `docs/pv_carport_v81.md`") or ln.startswith("python3 src/pv_carport_v81.py") or ln.startswith("python3 -m pytest tests/test_v81.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.0**"):
            res += ["", para]
        elif ln.startswith("- `docs/pv_walkway_v80.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v80.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "pv_carport").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "pv_carport")
    (docs / "pv_carport_v81.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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
    G, dec, o = D["gens"], D["dec"], D["outage"]
    base = scn_default(D["p"])
    L = []
    for c in CASES:
        ev = evaluate(D, c, "A", "P95", 0, base)
        L.append(f"{c}: {G[c]['n_total']}枚・増設 {G[c]['add_kwp']:.2f}kWp・+{G[c]['add_gen']:,.0f}kWh/年・買電減 {ev['buy_cut']:,.0f}kWh・20年正味(A) {ev['net_pre']:.1f}万円・建蔽率 {D['leg'][c]['coverage'] * 100:.2f}%・"
                 f"G1〜G8 {'適合' if all(D['gates'][c].values()) else '不適合'}・停電 {o[(c, 0)]['by']['zero']['n_units']}／{o[(c, 0)]['by']['cloudy']['n_units']}／{o[(c, 0)]['by']['avg']['n_units']}台")
    L.append(f"推奨: R1 {_nm(dec['r1'])}（税引後 {dec['r1']['net_after']:.1f}・税引前 {dec['r1']['net_pre']:.1f}）・R2 {_nm(dec['r2'])}・R3 {_nm(dec['r3'])}")
    L.append("検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"]))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
