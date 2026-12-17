"""v8.0 ソーラーカーポートを人の通路まで延長したときの発電量（試算版）。

    python3 src/pv_walkway_v80.py            # 要約を表示
    python3 src/pv_walkway_v80.py --write    # docs/pv_walkway/v80_*.csv・docs/pv_walkway_v80.md・PNG 3 枚・ブリーフ 86 章・README・render_log

本番の間取り・外構（spec.yaml の既存行）・図面・3D・CG・IFC は変えない。既存モジュールは import するだけ（書き換えない）。
注意: v7.8 / v7.9 の `--write` はブリーフの 84/85 章以降を置き換える。v7.9 → v8.0 の順に実行する。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import json
import math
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
import sightshade as SS  # noqa: E402
from house import House  # noqa: E402

VERSION = "v8.0"
STALE_V80 = "v8.0: ソーラーカーポートの通路延長（pv_walkway_v80）は試算版。図面・3D・CG・IFC は再生成していない（延長屋根は図に描かれていない）"
TAN3 = math.tan(math.radians(3.0))
CASES = ("C0", "C1", "C2", "C3")
MOD_AREA = 1.722 * 1.134            # m²/枚

DEFAULTS = dict(
    version="v8.0",
    status="試算（本番に反映しない・finance 未反映）",
    tilt_deg=3,
    module=dict(w=410, size=[1722, 1134]),
    segments=[
        dict(id="S1", name="車→玄関", rect=[4990, -4345, 7990, -2245], posts=[[5000, -2345], [7880, -2345]]),
        dict(id="S2", name="横通路", rect=[145, -4345, 4990, -3145], posts=[[300, -3045], [2600, -3045], [4900, -3045]]),
        dict(id="S3", name="縦通路", rect=[145, -10645, 1345, -4345], posts=[[45, -10400], [45, -7400], [45, -4400]]),
    ],
    cases=dict(C0=[], C1=["S1"], C2=["S1", "S2"], C3=["S1", "S2", "S3"]),
    headroom_min=2100,
    post_clear=300,
    pcs_options=dict(P95=9.5, P99=9.9),
    cost_man=dict(frame_per_m2=6.0, poly_per_m2=1.5, pv_per_kwp=20.0, pcs_swap=5.0, tol=0.30),
    decide=dict(years=20, tie_man=1.0),
    sens=dict(pv_per_kwp=[15.0, 20.0, 25.0], sunshine=[0.40, 0.45, 0.50]),
)


def params(spec=None) -> dict:
    """spec.yaml の pv_walkway_v80 を読む。キーが無ければ DEFAULTS（同じ値。T01 で一致を確認）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec.get("pv_walkway_v80")
    return copy.deepcopy(p if isinstance(p, dict) else DEFAULTS)


# ------------------------------------------------------------------ 区画・パネル
def _panels(rect, mod):
    """A2: 横置き（1,722 が x）と縦置き（1,134 が x）の多い方（同数は横置き）。区画の中央に寄せる。余白 0。"""
    x0, y0, x1, y1 = rect
    a, b = mod["size"]
    Lx, Ly = x1 - x0, y1 - y0
    nh = (Lx // a) * (Ly // b)
    nv = (Lx // b) * (Ly // a)
    if nh >= nv:
        orient, px, py, nx, ny = "横置き", a, b, int(Lx // a), int(Ly // b)
    else:
        orient, px, py, nx, ny = "縦置き", b, a, int(Lx // b), int(Ly // a)
    n = nx * ny
    if n == 0:
        return orient, 0, []
    ox = x0 + (Lx - nx * px) / 2.0
    oy = y0 + (Ly - ny * py) / 2.0
    rects = [(ox + i * px, oy + j * py, ox + (i + 1) * px, oy + (j + 1) * py) for j in range(ny) for i in range(nx)]
    return orient, n, rects


def segments(h, p) -> list:
    cp0 = h.carport
    cp = h.spec["exterior"]["carport"]
    out = []
    for s in p["segments"]:
        rect = tuple(s["rect"])
        orient, n, panels = _panels(rect, p["module"])
        z_panel = h.fgl + cp["h"] + 100 + (rect[1] - cp0[1]) * math.tan(math.radians(p["tilt_deg"]))
        out.append(dict(id=s["id"], name=s["name"], rect=rect, area_m2=(rect[2] - rect[0]) * (rect[3] - rect[1]) / 1e6, orient=orient, n=n,
                        kwp=n * p["module"]["w"] / 1000.0, panels=panels, z_panel=z_panel, posts=[tuple(q) for q in s["posts"]],
                        panel_area_m2=n * MOD_AREA))
    return out


def carport_prism(h):
    cp = h.spec["exterior"]["carport"]
    cx0, cy0, cx1, cy1 = h.carport
    z_cp = h.fgl + cp["h"] + 100
    return (box(*h.carport), h.fgl + cp["h"], z_cp + (cy1 - cy0) * TAN3, "カーポート")


def seg_prism(h, s):
    x0, y0, x1, y1 = s["rect"]
    return (box(*s["rect"]), s["z_panel"] - 100, s["z_panel"] + (y1 - y0) * TAN3, s["id"])


_SHADE_CACHE: dict = {}


def shading(h, segs, case_ids) -> dict:
    """区画ごとの影損失（自分以外の同ケースの区画・カーポートは障害物）とカーポート自身の再計算。"""
    key = tuple(case_ids)
    if key in _SHADE_CACHE:
        return _SHADE_CACHE[key]
    base = list(SS.solar_obstacles(h).items)
    cpp = carport_prism(h)
    sel = [s for s in segs if s["id"] in case_ids]
    res = {}
    for s in sel:
        obs = SS.Prisms(base + [cpp] + [seg_prism(h, o) for o in sel if o["id"] != s["id"]])
        r = SS.shading_loss(h, s["rect"], s["z_panel"], 3, obs)
        res[s["id"]] = dict(loss=r["loss"], direct_loss=r["direct_loss"], dec=r["by_month"].get(12, 0.0), by_month=r["by_month"])
    cp = h.spec["exterior"]["carport"]
    old = SS.pv_shading(h)["carport"]
    if sel:
        obs = SS.Prisms(base + [seg_prism(h, o) for o in sel])
        new = SS.shading_loss(h, h.carport, h.fgl + cp["h"] + 100, 3, obs)
    else:
        new = old
    out = dict(segs=res, cp_loss_old=old["loss"], cp_loss_new=new["loss"], cp_loss_delta=new["loss"] - old["loss"], cp_dec_old=old["by_month"].get(12, 0.0))
    _SHADE_CACHE[key] = out
    return out


def case_gen(h, en, segs, p, case) -> dict:
    ids = p["cases"][case]
    sh = shading(h, segs, ids)
    sel = [s for s in segs if s["id"] in ids]
    y = PF.CLIMATE["pv_yield"]
    f_cp = en["f_cp"]
    gens = {}
    for s in sel:
        gens[s["id"]] = s["kwp"] * y * f_cp * (1 - sh["segs"][s["id"]]["loss"])
    cp_gen = en["cp_gen"]
    cp_adj = cp_gen
    if abs(sh["cp_loss_delta"]) > 1e-12:
        cp_adj = cp_gen * (1 - sh["cp_loss_new"]) / (1 - sh["cp_loss_old"])
    add_gen = sum(gens.values())
    add_kwp = sum(s["kwp"] for s in sel)
    total = cp_adj + add_gen
    mult = total / cp_gen
    dm_cp = sh["cp_dec_old"]
    r_dec = 1.0 + sum(s["kwp"] * (1 - 0.6 * sh["segs"][s["id"]]["dec"]) for s in sel) / (en["cp_kwp"] * (1 - 0.6 * dm_cp))
    return dict(case=case, ids=list(ids), gens=gens, add_gen=add_gen, add_kwp=add_kwp, n_add=sum(s["n"] for s in sel), n_total=25 + sum(s["n"] for s in sel),
                kwp_total=en["cp_kwp"] + add_kwp, kwp_nameplate=25 * 0.41 + add_kwp, cp_gen_adj=cp_adj, total_gen=total, mult=mult, r_dec=r_dec,
                kwh_per_kwp=(add_gen / add_kwp if add_kwp else None), shade=sh, area_add=sum(s["area_m2"] for s in sel),
                panel_area=sum(s["panel_area_m2"] for s in sel))


# ------------------------------------------------------------------ 30 分プロファイルと PCS の頭打ち
def peak_kw(ctx, mult) -> float:
    return max(float(np.max(LS.pv_profile(ctx, m)[0])) for m in range(1, 13)) * mult


@contextlib.contextmanager
def pv_patch(mult, cap_kw):
    """LS.pv_profile を（定数倍→PV PCS で頭打ち）に差し替える。必ず元に戻す。"""
    orig = LS.pv_profile
    LS.pv_profile = lambda ctx, m: tuple(np.minimum(x * mult, cap_kw) for x in orig(ctx, m))
    try:
        yield
    finally:
        LS.pv_profile = orig


_LCTX: dict = {}


def life_ctx():
    if "c" not in _LCTX:
        _LCTX["c"] = LS.context()
    return _LCTX["c"]


def _s66_row(res) -> dict:
    a = res["annual"]
    row = {k: float(a[k]) for k in ("demand", "pv", "direct", "batt", "charge", "curtail", "grid", "self", "sc_rate", "ss_rate")}
    row["loss"] = row["charge"] - row["batt"]
    row["total_yen"] = float(res["costs"]["total"])
    row["months"] = [{k: float(m[k]) for k in ("pv", "direct", "batt", "charge", "curtail", "grid")} for m in res["months"]]
    return row


def life_s66(mult, cap_kw, ctx=None) -> dict:
    ctx = ctx or life_ctx()
    with pv_patch(mult, cap_kw):
        res = LS.simulate("S66", ctx)
    return _s66_row(res)


def _s2_factors(c):
    an = V.annual(c, "B")
    base = H._s66_life(c)
    bi, it = base["items"], an["items"]
    kh = (it["heat"] + it["aux"]) / bi["heat"]
    kc = (it["cool"] + it["dehum"]) / bi["cool"]
    kq = it["hum"] / bi["hum"]
    vk = (it["vent"] + it["fan"] + it["purifier"]) / 8760.0
    return an, (kh, kc, kq, vk)


def life_s2_full(c, mult, cap_kw) -> dict:
    """H.env() の中で、simulate_case77 と同じ係数で S66 を回し、月別まで返す（クリップ込み）。"""
    an, (kh, kc, kq, vk) = _s2_factors(c)
    with V._patched(kh, kc, kq, vk), pv_patch(mult, cap_kw):
        res = LS.simulate("S66", c["_b0"])
    row = _s66_row(res)
    row["hvac_kwh"] = float(an["total"])
    return row


def life_s2(c, mult, cap_kw) -> dict:
    """V.simulate_case（キャッシュを一時的に空にして）で回した年値（T08 の照合用）。"""
    orig = V._SIM_CACHE
    V._SIM_CACHE = {}
    try:
        with pv_patch(mult, cap_kw):
            r = V.simulate_case(c, "B")
    finally:
        V._SIM_CACHE = orig
    return dict(grid=float(r["grid"]), demand=float(r["demand"]), total_yen=float(r["total_yen"]), curtail=float(r["curtail"]))


# ------------------------------------------------------------------ 停電
def outage_calc(c, r_dec) -> dict:
    """hvac_v75.outage_units と同じ貪欲法。PV（曇天・平均）に 12 月の比 r_dec を掛ける。"""
    o = V.outage_units(c, "B")
    cfg = c["cfg"]
    E, days, D, cap_kw = o["E"], o["days"], o["D"], o["cap_kw"]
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
    bs = c["bs"]
    nom = c["spec"]["battery"]["nominal_kwh"]
    d_mode = bs["rows"]["D"]["kwh"]
    pc = bs["pv"]["carport"]["cloudy"] * r_dec
    net = d_mode - pc
    cloudy_days = (max(nom * bs["factor_cold"] - bs["fixed_kwh"], 0.0) / net) if net > 0 else None
    return dict(by=by, E=E, days=days, D=D, cap_kw=cap_kw, S_w=S_w, pv=pv, cloudy_days=cloudy_days, r_dec=r_dec)


# ------------------------------------------------------------------ 法規・離隔・柱
def legal(h, segs, case_ids) -> dict:
    sm = HL.summary(h)
    cp_area = h.carport_area if hasattr(h, "carport_area") else (h.carport[2] - h.carport[0]) * (h.carport[3] - h.carport[1]) / 1e6
    sel = [s for s in segs if s["id"] in case_ids]
    add = sum(s["area_m2"] for s in sel)
    lim = h.spec["site"]["coverage_limit"]
    cov = (sm["building_area"] + cp_area + add) / sm["site_area"]
    cov0 = (sm["building_area"] + cp_area) / sm["site_area"]
    # 区画どうし・カーポート・庇との平面の重なり
    geoms = [("カーポート", box(*h.carport))] + [(f"庇{i + 1}", box(*r)) for i, r in enumerate(h.canopies)] + [(s["id"], box(*s["rect"])) for s in sel]
    ov = 0.0
    for i in range(len(geoms)):
        for j in range(i + 1, len(geoms)):
            ov += geoms[i][1].intersection(geoms[j][1]).area / 1e6
    return dict(coverage=cov, coverage_c0=cov0, margin_m2=lim * sm["site_area"] - (sm["building_area"] + cp_area + add), add_area=add, overlap_m2=ov, limit=lim,
                site_area=sm["site_area"], building_area=sm["building_area"], cp_area=cp_area, far=sm["far"])


def _stair(h):
    x0, x1 = h.spec["genkan"]["porch_x"]
    st = h.ext_stair
    y_land = h.porch[3] - 0.0
    y_top = y_land - 2000
    treads = []
    for i in range(1, st["n"] if "n" in st else 4):
        y1 = y_top - (3 - i) * st["tread"]
        treads.append((x0, y1 - st["tread"], x1, y1, h.fgl + i * st["riser"]))
    return treads


def min_headroom(h, s) -> dict:
    """歩行面（FGL、S1 の段の上は段の天端）と屋根の下端（FGL＋カーポート高さ＋(y−cy0)·tan3°）の差の最小。"""
    cp = h.spec["exterior"]["carport"]
    x0, y0, x1, y1 = s["rect"]
    treads = _stair(h)
    best = (1e9, None)
    nx, ny = 24, 60
    for i in range(nx + 1):
        for j in range(ny + 1):
            x = x0 + (x1 - x0) * i / nx
            y = y0 + (y1 - y0) * j / ny
            walk = Point(x, y).intersects(h.approach.buffer(0)) or any(tx0 <= x <= tx1 and ty0 <= y <= ty1 for tx0, ty0, tx1, ty1, _ in treads)
            if not walk:
                continue
            surf = h.fgl
            for tx0, ty0, tx1, ty1, tz in treads:
                if tx0 <= x <= tx1 and ty0 <= y <= ty1:
                    surf = tz
            under = h.fgl + cp["h"] + (y - h.carport[1]) * TAN3
            v = under - surf
            if v < best[0]:
                best = (v, (x, y))
    return dict(value=best[0], at=best[1])


def _post_ok(h, p, pt, bat_pad, gate_swing) -> dict:
    P = Point(pt)
    d_pipe = h.pipe_strip.distance(P)
    hit = []
    if d_pipe < p["post_clear"] - 1e-6:
        hit.append("配管帯")
    if P.intersects(box(*h.porch)):
        hit.append("ポーチ")
    if any(P.intersects(box(*r)) for r in h.stalls):
        hit.append("駐車枠")
    if P.intersects(box(*bat_pad)):
        hit.append("OB-1")
    if P.intersects(h.approach):
        hit.append("アプローチ")
    if P.intersects(gate_swing):
        hit.append("門扉の開閉範囲")
    return dict(ok=not hit, hit=hit, d_pipe=d_pipe)


def posts(h, segs, p) -> list:
    """柱の初期位置を確認し、衝突があれば y 方向に 300 mm ずつ（＋・−の順）動かして避ける。"""
    bat_pad = h.spec["battery"]["pad"]
    gx0, gx1 = h.spec["exterior"]["gate_person_x"]
    gate_swing = box(gx0, h.y_gate, gx1, h.y_gate + (gx1 - gx0))          # 【仮定】人用門扉は内開き（北）。開閉範囲＝扉幅の正方形
    out = []
    for s in segs:
        for k, pt in enumerate(s["posts"], 1):
            r0 = _post_ok(h, p, pt, bat_pad, gate_swing)
            fin, moved, ok = pt, 0, r0["ok"]
            if not ok:
                for step in range(1, 11):
                    for sgn in (1, -1):
                        c = (pt[0], pt[1] + sgn * 300 * step)
                        if _post_ok(h, p, c, bat_pad, gate_swing)["ok"]:
                            fin, moved, ok = c, sgn * 300 * step, True
                            break
                    if ok:
                        break
            out.append(dict(seg=s["id"], no=k, x=fin[0], y=fin[1], x0=pt[0], y0=pt[1], moved=moved, ok=ok, hit=r0["hit"], d_pipe=r0["d_pipe"]))
    return out


def clearance(h, segs, case_ids, posts_) -> dict:
    sel = [s for s in segs if s["id"] in case_ids]
    pad = box(*h.spec["battery"]["pad"])
    need = h.spec["battery"]["clearances"]["carport"]
    per = {}
    for s in sel:
        per[s["id"]] = dict(ob1=box(*s["rect"]).distance(pad), head=min_headroom(h, s)["value"])
    ob1 = min((v["ob1"] for v in per.values()), default=None)
    head = min((v["head"] for v in per.values()), default=None)
    pk = [q for q in posts_ if q["seg"] in case_ids]
    return dict(per=per, ob1_min=ob1, ob1_need=need, head_min=head, posts_ok=all(q["ok"] for q in pk), post_moved=sum(1 for q in pk if q["moved"]))


def rain(h, segs, case_ids) -> dict:
    """濡れる長さ（カーポート ∪ 区画 ∪ 庇に入らない中心線の長さ）。"""
    sel = [s for s in segs if s["id"] in case_ids]
    cover = unary_union([box(*h.carport)] + [box(*s["rect"]) for s in sel] + [box(*r) for r in h.canopies])
    gate = LineString(list(h.approach_line.coords) + [(6800, -2245)])            # 門→アプローチ→ポーチの段（玄関ドアの前の庇まで）
    car = LineString([(6590, -4645), (6590, -2245)])                              # 中央の駐車枠の北端→庇
    return dict(gate=gate.difference(cover).length / 1000.0, car=car.difference(cover).length / 1000.0, gate_total=gate.length / 1000.0, car_total=car.length / 1000.0)


# ------------------------------------------------------------------ 費用
def cost_rows(p, g, pcs_cost_man) -> dict:
    c = p["cost_man"]
    area = g["area_add"]
    frame = area * c["frame_per_m2"]
    poly_pv = (area - g["panel_area"]) * c["poly_per_m2"]
    pv = g["add_kwp"] * c["pv_per_kwp"]
    tot_pv = frame + poly_pv + pv + pcs_cost_man
    poly_all = area * c["poly_per_m2"]
    tot_poly = frame + poly_all
    return dict(frame=frame, poly_pv=poly_pv, pv=pv, pcs=pcs_cost_man, total_pv=tot_pv, poly_all=poly_all, total_poly=tot_poly, pv_incr=tot_pv - tot_poly)


def pv_incr_man(row, pv_unit, poly_unit, pcs_man, scale=1.0) -> float:
    """PV 増分（万円）＝ add_kwp×PV 単価 − パネル面積×ポリカ単価 ＋ PCS 差額（cost を scale 倍）。"""
    return (row["add_kwp"] * pv_unit - row["panel_area"] * poly_unit + pcs_man) * scale


def payback(incr_man, saving_yen):
    return incr_man * 1e4 / saving_yen if saving_yen > 0 else None


# ------------------------------------------------------------------ 推奨（純粋関数）
def decide(rows, p) -> dict:
    """10 章の数値規則。rows は [{case, gates, add_kwp, grid_cut_yen, incr_man, poly_total_man, wet_gate, wet_gate_c0, wet_car, outage_cloudy, outage_cloudy_c0}...]。"""
    yrs, tie = p["decide"]["years"], p["decide"]["tie_man"]
    rows = [dict(r) for r in rows]
    cand = [r for r in rows if r["case"] == "C0" or all(r["gates"].values())]
    net = {}
    for r in cand:
        net[r["case"]] = 0.0 if r["case"] == "C0" else r["grid_cut_yen"] * yrs / 1e4 - r["incr_man"]
    ext = [r for r in cand if r["case"] != "C0"]
    pv_pick = "C0"
    if ext:
        mx = max(net[r["case"]] for r in ext)
        if mx > 0:
            near = [r for r in ext if net[r["case"]] >= mx - tie]
            pv_pick = min(near, key=lambda r: (r["add_kwp"], r["case"]))["case"]
    rain_pick, per_m = None, {}
    for r in ext:
        red = r["wet_gate_c0"] - r["wet_gate"]
        per_m[r["case"]] = (r["poly_total_man"] / red) if red > 1e-9 else None
    ok = {k: v for k, v in per_m.items() if v is not None}
    if ok:
        rain_pick = min(ok, key=lambda k: (ok[k], k))
    inc = [r["case"] for r in ext if r["outage_cloudy"] > r["outage_cloudy_c0"]]
    return dict(candidates=[r["case"] for r in cand], net20=net, pv_pick=pv_pick, rain_pick=rain_pick, per_m=per_m, outage_increase=inc)


# ------------------------------------------------------------------ 日照率の感度（一時的に変える）
@contextlib.contextmanager
def sunshine(s):
    """SS.SUNSHINE と、V.context()（H.env の元）の k を一時的に変える。終わったら必ず戻す。"""
    c0 = V.context()
    old_s, old_k = SS.SUNSHINE, c0["k"]
    try:
        SS.SUNSHINE = s
        tot = 0.0
        for m in range(1, 13):
            c, cl = c0["irr"][m]
            tot += (s * sum(c) + (1 - s) * sum(cl)) * LS.STEP * LS.MONTH_DAYS[m - 1]
        c0["k"] = c0["en"]["cp_gen"] / c0["en"]["cp_kwp"] / tot
        yield
    finally:
        SS.SUNSHINE = old_s
        c0["k"] = old_k


# ------------------------------------------------------------------ 全体
_D: dict = {}
_ORIG = dict(pv_profile=LS.pv_profile, simulate_case=V.simulate_case, annual=V.annual, base_ctx=H76.base_ctx)


def collect() -> dict:
    if "D" in _D:
        return _D["D"]
    h = House(ROOT)
    hl = PF.heat_load(h)
    en = PF.energy(h, hl)
    p = params()
    segs = segments(h, p)
    gens = {c: case_gen(h, en, segs, p, c) for c in CASES}
    ps = posts(h, segs, p)
    ctx = life_ctx()
    pcs_opt = p["pcs_options"]
    batt_pcs = h.spec["pv_self"]["pcs_kw"]["battery"]
    pcs_limit = h.spec["pv_self"]["pcs_limit_kw"]
    pcs_now = h.spec["pv_self"]["pcs_kw"]["carport"]
    peaks = {c: peak_kw(ctx, gens[c]["mult"]) for c in CASES}
    # 既存（パッチなし）の S66 と、C0（mult 1・PCS 9.5）のパッチ入り
    s66_ref = _s66_row(LS.simulate("S66", ctx))
    s66_c0 = life_s66(1.0, pcs_opt["P95"], ctx)
    s2, s2_chk, out, out_ref = {}, {}, {}, {}
    pcs_pick, pcs_tab = {}, {}
    sun_grid = {}
    with H.env() as (hp, b):
        c = H76.case_ctx("S2", H.over76_of(hp))
        base = V.simulate_case(c, "B")                          # S66' を確定（パッチの前に）
        base_s2 = dict(grid=float(base["grid"]), demand=float(base["demand"]), total_yen=float(base["total_yen"]), curtail=float(base["curtail"]), hvac_kwh=float(V.annual(c, "B")["total"]))
        for case in CASES:
            g = gens[case]
            for pn, cap in pcs_opt.items():
                if case == "C0" and pn != "P95":
                    continue
                s2[(case, pn)] = life_s2_full(c, g["mult"], cap)
        chk = life_s2(c, 1.0, pcs_opt["P95"])
        s2_chk = dict(sim=chk, full=s2[("C0", "P95")], base=base_s2)
        ouf = V.outage_units(c, "B")
        out_ref = {w: dict(n_units=v["n_units"], rooms=list(v["rooms"])) for w, v in ouf["by_weather"].items()}
        out_ref.update(E=ouf["E"], days=ouf["days"], D=ouf["D"], cap_kw=ouf["cap_kw"], e_kwh_day=dict(ouf["e_kwh_day"]), priority=list(c["cfg"]["outage"]["priority"]))
        out_ref["calc1"] = outage_calc(c, 1.0)
        out_ref["design_cloudy_days"] = c["bs"]["design"]["cloudy_days"]
        out_ref["d_mode"] = c["bs"]["rows"]["D"]["kwh"]
        for case in CASES:
            out[case] = outage_calc(c, gens[case]["r_dec"])
        # 費用・買電から PCS 案を決める
        yrs = p["decide"]["years"]
        for case in CASES:
            if case == "C0":
                pcs_pick[case] = "P95"
                pcs_tab[case] = dict(P95=dict(grid=s2[(case, "P95")]["grid"], clip=0.0))
                continue
            t = {}
            for pn in pcs_opt:
                r = s2[(case, pn)]
                t[pn] = dict(grid=r["grid"], clip=gens[case]["mult"] * en["cp_gen"] - r["pv"], pv=r["pv"])
            gain_yen = (t["P95"]["grid"] - t["P99"]["grid"]) * LS.PRICES["kwh_yen"]
            t["gain_yen"] = gain_yen
            t["gain_20y_man"] = gain_yen * yrs / 1e4
            pcs_pick[case] = "P99" if gain_yen * yrs / 1e4 >= p["cost_man"]["pcs_swap"] else "P95"
            pcs_tab[case] = t
    # 日照率の感度（S2。選んだ PCS で）
    for sv in p["sens"]["sunshine"]:
        if abs(sv - 0.45) < 1e-9:
            continue
        with sunshine(sv):
            with H.env() as (hp, b):
                c = H76.case_ctx("S2", H.over76_of(hp))
                V.simulate_case(c, "B")
                sun_grid[sv] = {case: life_s2_full(c, gens[case]["mult"], pcs_opt[pcs_pick[case]])["grid"] for case in CASES}
    # S66（選んだ PCS）
    s66 = {case: (s66_c0 if case == "C0" else life_s66(gens[case]["mult"], pcs_opt[pcs_pick[case]], ctx)) for case in CASES}
    s2c = {case: s2[(case, pcs_pick[case])] for case in CASES}
    # 区画・ケースごとの表
    leg = {case: legal(h, segs, gens[case]["ids"]) for case in CASES}
    clr = {case: clearance(h, segs, gens[case]["ids"], ps) for case in CASES}
    rn = {case: rain(h, segs, gens[case]["ids"]) for case in CASES}
    d0 = LS._existing_d0()
    cost = {}
    gridc0 = s2c["C0"]["grid"]
    for case in CASES:
        pcs_man = p["cost_man"]["pcs_swap"] if pcs_pick[case] == "P99" else 0.0
        cr = cost_rows(p, gens[case], pcs_man)
        sav = (gridc0 - s2c[case]["grid"]) * LS.PRICES["kwh_yen"]
        cr["saving_yen"] = sav
        cr["payback"] = payback(cr["pv_incr"], sav) if case != "C0" else None
        cr["net20"] = (sav * p["decide"]["years"] / 1e4 - cr["pv_incr"]) if case != "C0" else 0.0
        cost[case] = cr
    rows = []
    for case in CASES:
        g = gens[case]
        rows.append(dict(case=case, gates=gates_of(p, leg[case], clr[case], pcs_opt[pcs_pick[case]], batt_pcs, pcs_limit), add_kwp=g["add_kwp"],
                         grid_cut_yen=cost[case]["saving_yen"], incr_man=cost[case]["pv_incr"], poly_total_man=cost[case]["total_poly"],
                         wet_gate=rn[case]["gate"], wet_gate_c0=rn["C0"]["gate"], wet_car=rn[case]["car"],
                         outage_cloudy=out[case]["by"]["cloudy"]["n_units"], outage_cloudy_c0=out["C0"]["by"]["cloudy"]["n_units"]))
    dec = decide(rows, p)
    D = dict(h=h, en=en, p=p, segs=segs, gens=gens, posts=ps, peaks=peaks, s66_ref=s66_ref, s66=s66, s2=s2, s2c=s2c, s2_chk=s2_chk, out=out, out_ref=out_ref,
             pcs_pick=pcs_pick, pcs_tab=pcs_tab, leg=leg, clr=clr, rain=rn, cost=cost, rows=rows, dec=dec, sun_grid=sun_grid, d0=d0,
             batt_pcs=batt_pcs, pcs_limit=pcs_limit, pcs_now=pcs_now, base_s2=base_s2)
    D["sens"] = sens_table(D)
    D["checks"] = checks(D)
    _D["D"] = D
    return D


def gates_of(p, leg, clr, pcs_pv, batt_pcs, pcs_limit) -> dict:
    return dict(G1=leg["coverage"] <= leg["limit"] + 1e-12,
                G2=(clr["ob1_min"] is None) or clr["ob1_min"] >= clr["ob1_need"],
                G3=(clr["head_min"] is None) or clr["head_min"] >= p["headroom_min"],
                G4=pcs_pv <= batt_pcs + 1e-9 and pcs_pv + batt_pcs <= pcs_limit + 1e-9,
                G5=clr["posts_ok"])


def sens_table(D) -> list:
    """推奨の感度（費用 ±30%、PV 単価、日照率）。"""
    p = D["p"]
    cm = p["cost_man"]
    out = []

    def run(label, scale=1.0, pv_unit=None, grids=None):
        rows = []
        for r in D["rows"]:
            r = dict(r)
            case = r["case"]
            g = D["gens"][case]
            if case != "C0":
                pcs_man = cm["pcs_swap"] if D["pcs_pick"][case] == "P99" else 0.0
                r["incr_man"] = pv_incr_man(dict(add_kwp=g["add_kwp"], panel_area=g["panel_area"]), pv_unit if pv_unit is not None else cm["pv_per_kwp"], cm["poly_per_m2"], pcs_man, scale)
                r["poly_total_man"] = D["cost"][case]["total_poly"] * scale
            if grids is not None:
                r["grid_cut_yen"] = (grids["C0"] - grids[case]) * LS.PRICES["kwh_yen"]
            rows.append(r)
        d = decide(rows, p)
        out.append(dict(label=label, pv_pick=d["pv_pick"], rain_pick=d["rain_pick"], net20=d["net20"],
                        payback={r["case"]: payback(r["incr_man"], r["grid_cut_yen"]) for r in rows if r["case"] != "C0"}))

    run("基準（費用 ±0・PV 20 万円/kWp・日照率 0.45）")
    run("費用 −30%", scale=1 - cm["tol"])
    run("費用 +30%", scale=1 + cm["tol"])
    for u in p["sens"]["pv_per_kwp"]:
        if abs(u - cm["pv_per_kwp"]) > 1e-9:
            run(f"PV 単価 {u:.0f} 万円/kWp", pv_unit=u)
    for sv, gr in sorted(D["sun_grid"].items()):
        run(f"日照率 {sv:.2f}", grids=gr)
    return out


def checks(D) -> list:
    """受入の判定（v80_checks.csv）。"""
    L = []

    def add(no, item, value, crit, ok):
        L.append(dict(no=no, item=item, value=value, crit=crit, ok=bool(ok)))
    G, en = D["gens"], D["en"]
    ref, c0, s2c = D["s66_ref"], D["s66"]["C0"], D["s2c"]
    add("K01", "C0 の合計発電 = cp_gen", f"{G['C0']['total_gen']:.4f}", f"{en['cp_gen']:.4f}", abs(G["C0"]["total_gen"] - en["cp_gen"]) < 1e-6)
    mono = all(G[a]["add_gen"] < G[b]["add_gen"] for a, b in zip(CASES, CASES[1:]))
    add("K02", "増設発電は C0<C1<C2<C3", " < ".join(f"{G[c]['add_gen']:.0f}" for c in CASES), "単調増加", mono)
    same = all(abs(ref[k] - c0[k]) < 1e-9 for k in ("demand", "pv", "direct", "batt", "charge", "curtail", "grid")) and abs(ref["total_yen"] - c0["total_yen"]) < 1e-6
    add("K03", "C0（mult 1・PCS 9.5）の S66 が既存と一致", f"買電 {c0['grid']:.1f}", f"既存 {ref['grid']:.1f}", same)
    b = D["base_s2"]
    add("K04", "S2 の C0 の買電・需要・ライフライン・空調", f"{b['grid']:.1f}/{b['demand']:.1f}/{b['total_yen']:.1f}/{b['hvac_kwh']:.1f}", "12,721.8/21,058.8/618,523.8/9,791.6",
        abs(b["grid"] - 12721.8) < 0.1 and abs(b["demand"] - 21058.8) < 0.1 and abs(b["total_yen"] - 618523.8) < 0.1 and abs(b["hvac_kwh"] - 9791.6) < 0.1)
    d = abs(D["s2_chk"]["sim"]["grid"] - D["s2_chk"]["full"]["grid"])
    add("K05", "life_s2_full と simulate_case の年値の差", f"{d:.2e}", "< 1e-6", d < 1e-6)
    ok_bal = True
    worst = 0.0
    for case in CASES[1:]:
        for nm, a, b0 in (("S66", D["s66"][case], D["s66"]["C0"]), ("S2", D["s2c"][case], D["s2c"]["C0"])):
            r = balance(D, case, a, b0)
            worst = max(worst, abs(r["resid"]))
            ok_bal = ok_bal and abs(r["resid"]) < 0.5
    add("K06", "増設発電の行き先の保存（Δ自家消費＋Δ抑制＋Δ蓄電損失＋クリップ＝増設発電）", f"最大残差 {worst:.3f} kWh", "< 0.5 kWh", ok_bal)
    gm = all(D["s2c"][a]["grid"] >= D["s2c"][b2]["grid"] - 1e-9 for a, b2 in zip(CASES, CASES[1:]))
    cm = all(D["s2c"][a]["curtail"] <= D["s2c"][b2]["curtail"] + 1e-9 for a, b2 in zip(CASES, CASES[1:]))
    add("K07", "買電は単調減・抑制は単調増（S2）", " ≥ ".join(f"{D['s2c'][c]['grid']:.0f}" for c in CASES), "C0≥C1≥C2≥C3", gm and cm)
    r1 = D["out_ref"]
    same_o = all(r1["calc1"]["by"][w]["n_units"] == r1[w]["n_units"] and r1["calc1"]["by"][w]["rooms"] == r1[w]["rooms"] for w in ("zero", "cloudy", "avg"))
    add("K08", "r_dec=1 の停電台数・室が hvac_v75.outage_units と一致", f"{r1['zero']['n_units']}／{r1['cloudy']['n_units']}／{r1['avg']['n_units']}", "0／2／6", same_o and (r1["zero"]["n_units"], r1["cloudy"]["n_units"], r1["avg"]["n_units"]) == (0, 2, 6))
    mon = all(D["out"][a]["by"][w]["n_units"] <= D["out"][b2]["by"][w]["n_units"] for a, b2 in zip(CASES, CASES[1:]) for w in ("zero", "cloudy", "avg")) and all(D["out"][c]["by"]["zero"]["n_units"] == 0 for c in CASES)
    add("K09", "停電台数は各天気で単調非減少・日射ゼロは 0", "／".join(f"{D['out'][c]['by']['cloudy']['n_units']}・{D['out'][c]['by']['avg']['n_units']}" for c in CASES), "単調・ゼロ 0", mon)
    add("K10", "C0 の日射ピーク < PV PCS 9.5（クリップなし）", f"{D['peaks']['C0']:.3f} kW", "< 9.5", D["peaks"]["C0"] < 9.5)
    add("K11", "建蔽率 ≦ 0.60（全ケース）", f"{D['leg']['C3']['coverage'] * 100:.2f}%（C3）", "≦ 60%", all(D["leg"][c]["coverage"] <= 0.6 for c in CASES))
    add("K12", "OB-1 離隔 ≧ 1,000・有効高さ ≧ 2,100・柱の衝突なし", f"{D['clr']['C3']['ob1_min']:.0f}／{D['clr']['C3']['head_min']:.0f}／移動 {D['clr']['C3']['post_moved']}", "≧1,000／≧2,100／衝突なし",
        all(D["clr"][c]["posts_ok"] and (D["clr"][c]["ob1_min"] is None or D["clr"][c]["ob1_min"] >= 1000) and (D["clr"][c]["head_min"] is None or D["clr"][c]["head_min"] >= 2100) for c in CASES))
    add("K13", "区画・カーポート・庇の平面の重なり", f"{max(D['leg'][c]['overlap_m2'] for c in CASES):.6f} m²", "0", all(D["leg"][c]["overlap_m2"] < 1e-9 for c in CASES))
    return L


def balance(D, case, a, b0) -> dict:
    """増設発電の行き先。Δ自家消費・Δ抑制・Δ蓄電池の損失（充電−放電）・クリップ。"""
    g = D["gens"][case]
    en = D["en"]
    clip = g["mult"] * en["cp_gen"] - a["pv"]
    d_self = a["self"] - b0["self"]
    d_cur = a["curtail"] - b0["curtail"]
    d_loss = a["loss"] - b0["loss"]
    return dict(add=g["add_gen"], d_self=d_self, d_curtail=d_cur, d_loss=d_loss, clip=clip, resid=d_self + d_cur + d_loss + clip - g["add_gen"],
                resid_spec=d_self + d_cur + clip - g["add_gen"])


# ------------------------------------------------------------------ CSV
def _r(x, nd=1):
    if x is None:
        return ""
    if isinstance(x, bool):
        return "はい" if x else "いいえ"
    if isinstance(x, (int, np.integer)):
        return int(x)
    return round(float(x), nd)


MONTH_JP = [f"{m}月" for m in range(1, 13)]


def csv_tables(D) -> dict:
    p, G, segs = D["p"], D["gens"], D["segs"]
    T = {}
    sh = G["C3"]["shade"]["segs"]
    rows = []
    for s in segs:
        sid = s["id"]
        gen = G["C3"]["gens"][sid]
        rows.append([sid, s["name"], *[_r(v, 0) for v in s["rect"]], _r(s["area_m2"], 3), s["orient"], s["n"], _r(s["kwp"], 3), _r(s["z_panel"], 0), _r(sh[sid]["loss"], 5),
                     _r(sh[sid]["dec"], 5), _r(gen, 1), _r(gen / s["kwp"], 1), _r(D["clr"]["C3"]["per"][sid]["ob1"], 0), _r(D["clr"]["C3"]["per"][sid]["head"], 0)])
    T["segments"] = (["区画", "名称", "x0", "y0", "x1", "y1", "面積m²", "向き", "枚数", "kWp", "パネル面南端z", "影損失", "12月の直達影損失", "年間発電kWh", "kWh/kWp", "OB-1離隔mm", "最小有効高さmm"], rows)
    rows = []
    for s in segs:
        for k, r in enumerate(s["panels"], 1):
            rows.append([s["id"], k, *[_r(v, 1) for v in r]])
    T["panels"] = (["区画", "番号", "x0", "y0", "x1", "y1"], rows)
    T["posts"] = (["区画", "番号", "x", "y", "初期x", "初期y", "移動mm", "判定"],
                  [[q["seg"], q["no"], _r(q["x"], 0), _r(q["y"], 0), _r(q["x0"], 0), _r(q["y0"], 0), _r(q["moved"], 0), "適合" if q["ok"] else "衝突"] for q in D["posts"]])
    rows = []
    for c in CASES:
        g, s6, s2, o, lg, rn = G[c], D["s66"][c], D["s2c"][c], D["out"][c], D["leg"][c], D["rain"][c]
        b2 = balance(D, c, s2, D["s2c"]["C0"]) if c != "C0" else None
        pcs_cap = p["pcs_options"][D["pcs_pick"][c]]
        rows.append([c, "+".join(g["ids"]) or "なし", g["n_total"], _r(g["kwp_total"], 4), _r(g["add_kwp"], 2), _r(g["add_gen"], 1), _r(g["total_gen"], 1), _r(g["mult"], 4), _r(D["peaks"][c], 2),
                     f"{D['pcs_pick'][c]}（{pcs_cap}kW）", _r(g["mult"] * D["en"]["cp_gen"] - s2["pv"], 1),
                     _r(s6["grid"], 1), _r(s6["curtail"], 1), _r(s6["self"], 1), _r(s6["sc_rate"] * 100, 1),
                     _r(s2["grid"], 1), _r(s2["curtail"], 1), _r(s2["total_yen"], 0),
                     _r(D["s2c"]["C0"]["grid"] - s2["grid"], 1), _r(D["cost"][c]["saving_yen"], 0),
                     _r(LS.per13_yen(D["d0"], s2["total_yen"]), 0), _r(LS.per13_yen(D["d0"], s2["total_yen"]) - LS.per13_yen(D["d0"], D["s2c"]["C0"]["total_yen"]), 0),
                     _r(lg["coverage"] * 100, 2), _r(lg["margin_m2"], 2), o["by"]["zero"]["n_units"], o["by"]["cloudy"]["n_units"], o["by"]["avg"]["n_units"], _r(o["cloudy_days"], 2),
                     _r(rn["gate"], 2), _r(rn["car"], 2)])
    T["cases"] = (["ケース", "区画", "枚数計", "kWp計(モデル)", "増設kWp", "増設発電kWh", "合計発電kWh", "mult", "晴天ピークkW(クリップ前)", "PCS案", "クリップkWh",
                   "S66買電kWh", "S66抑制kWh", "S66自家消費kWh", "S66自家消費率%", "S2買電kWh", "S2抑制kWh", "S2ライフライン円", "買電差kWh", "電気代差円/年",
                   "(D−ライフライン)÷13 円/月", "同・C0との差 円/月", "建蔽率%", "余裕m²", "停電台数 日射ゼロ", "停電台数 曇天", "停電台数 晴天平均", "曇天続き日数",
                   "門→玄関の濡れるm", "車→玄関の濡れるm"], rows)
    rows = []
    for c in CASES:
        for m in range(12):
            r = D["s2c"][c]["months"][m]
            rows.append([c, MONTH_JP[m], _r(r["pv"], 1), _r(r["direct"], 1), _r(r["batt"], 1), _r(r["charge"], 1), _r(r["curtail"], 1), _r(r["grid"], 1)])
    T["monthly"] = (["ケース", "月", "PV kWh", "直接 kWh", "蓄電放電 kWh", "充電 kWh", "抑制 kWh", "買電 kWh"], rows)
    rows = []
    ctx = life_ctx()
    for c in ("C0", "C3"):
        cap = p["pcs_options"][D["pcs_pick"][c]]
        for m in range(1, 13):
            for wi, wn in enumerate(("晴天", "曇天")):
                prof = np.minimum(LS.pv_profile(ctx, m)[wi] * G[c]["mult"], cap)
                for k in range(48):
                    rows.append([c, MONTH_JP[m - 1], wn, f"{k // 2:02d}:{'30' if k % 2 else '00'}", _r(float(prof[k]), 3)])
    T["profiles"] = (["ケース", "月", "天気", "時刻", "PV kW(クリップ後)"], rows)
    rows = []
    cm = p["cost_man"]
    for c in CASES[1:]:
        cr = D["cost"][c]
        g = G[c]
        for fin in ("PV 屋根", "ポリカ屋根"):
            if fin == "PV 屋根":
                a = [_r(cr["frame"], 2), _r(cr["poly_pv"], 2), _r(cr["pv"], 2), _r(cr["pcs"], 2), _r(cr["total_pv"], 2), _r(cr["pv_incr"], 2), _r(cr["saving_yen"], 0), _r(cr["payback"], 2), _r(cr["net20"], 2)]
                lo = payback(cr["pv_incr"] * (1 - cm["tol"]), cr["saving_yen"])
                hi = payback(cr["pv_incr"] * (1 + cm["tol"]), cr["saving_yen"])
                lo_n = cr["saving_yen"] * p["decide"]["years"] / 1e4 - cr["pv_incr"] * (1 - cm["tol"])
                hi_n = cr["saving_yen"] * p["decide"]["years"] / 1e4 - cr["pv_incr"] * (1 + cm["tol"])
                a += [f"{_r(lo, 2)}年／{_r(lo_n, 2)}万円", f"{_r(hi, 2)}年／{_r(hi_n, 2)}万円"]
            else:
                a = [_r(cr["frame"], 2), _r(cr["poly_all"], 2), 0, 0, _r(cr["total_poly"], 2), "", "", "", "", "", ""]
            rows.append([c, fin, *a])
    T["costs"] = (["ケース", "仕上げ", "架台万円", "屋根材万円", "PV万円", "PCS万円", "計万円", "PV増分万円", "買電減円/年", "回収年", "20年正味万円", "低(−30%)の回収年／正味", "高(+30%)の回収年／正味"], rows)
    T["checks"] = (["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D["checks"]])
    return T


CSV_NAMES = ["segments", "panels", "posts", "cases", "monthly", "profiles", "costs", "checks"]


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        with open(d / f"v80_{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(head)
            w.writerows(rows)


# ------------------------------------------------------------------ グラフ
def _plt():
    import lifeline_graphs as G
    G.setup_font()
    return G.plt, G


COL = {"S1": "#e07b00", "S2": "#257de0", "S3": "#00a37a"}
CASE_COL = {"C0": "#7a7a7a", "C1": "#e0a000", "C2": "#257de0", "C3": "#00a37a"}


def graph_plan(D, path: Path):
    plt, G = _plt()
    from matplotlib.patches import Rectangle, Polygon as MPoly
    h = D["h"]
    fig, ax = plt.subplots(figsize=(13.5, 9.6), facecolor="white")
    ax.set_xlim(-2500, 15200)
    ax.set_ylim(-12500, 1000)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    o = h.outer_dims()
    ax.add_patch(Rectangle((o[0], o[1]), o[2] - o[0], 1245, fc="#dddddd", ec="#444444", lw=1.2, zorder=2))
    ax.text((o[0] + o[2]) / 2, 400, "建物（1・2 階。南側のみ表示）", ha="center", va="center", fontsize=11, color=G.MUTED, zorder=3)
    for r in h.canopies:
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#f0e6c8", ec="#9a8a50", lw=0.8, zorder=2))
    ax.text(5000, -1200, "庇（FGL+3,950）", ha="center", va="center", fontsize=10, color="#6a5a20", zorder=3)
    px0, py0, px1, py1 = h.porch
    ax.add_patch(Rectangle((px0, py0), px1 - px0, py1 - py0, fc="#cfcfcf", ec="#555555", lw=0.8, zorder=2))
    ax.text((px0 + px1) / 2, py1 - 450, "ポーチ", ha="center", fontsize=9, color="#333333", zorder=6)
    ax.text(px1 + 150, py0 + 250, "段", ha="left", va="center", fontsize=9, color="#333333", zorder=6)
    for ln in h.fence_lines:
        xs, ys = ln.xy
        ax.plot(xs, ys, color="#303030", lw=2.2, zorder=4)
    for nm, a, b in h.gates:
        ax.plot([a[0], b[0]], [a[1], b[1]], color="#d03030", lw=4, zorder=5)
        ax.text((a[0] + b[0]) / 2, a[1] - 330, "車両門扉" if "車両" in nm else "人用門扉", ha="center", va="top", fontsize=10, color="#d03030")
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
            ax.add_patch(Rectangle((ox + i * mw, oy + j * mh), mw, mh, fc="#b8b8b8", ec="white", lw=0.8, zorder=3))
    ax.text(10900, cy1 + 250, f"既存カーポート 8.8×6.1m\n25 枚 {D['en']['cp_kwp']:.2f}kWp（灰色）", ha="center", va="bottom", fontsize=10, color="#444444")
    for r in h.stalls:
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="none", ec="#8899aa", lw=0.8, ls="--", zorder=3))
    for u in h.spec["battery"]["units"]:
        r = u["rect"]
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#9bd0a8", ec="#2b6b3a", lw=1.0, zorder=3))
    ax.text(3415, -7650, "OB-1", ha="center", va="center", fontsize=10, color="#1d4d2a", rotation=90, zorder=4)
    for s in D["segs"]:
        x0, y0, x1, y1 = s["rect"]
        col = COL[s["id"]]
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc=col, alpha=0.18, ec=col, lw=2.2, zorder=3))
        for r in s["panels"]:
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#1f3a5f", ec="white", lw=0.8, zorder=5))
        w, d_ = x1 - x0, y1 - y0
        lab = f"{s['id']} {s['name']}\n{w / 1000:.2f}×{d_ / 1000:.2f}m\n{s['n']}枚 {s['kwp']:.2f}kWp"
        if s["id"] == "S3":
            ax.text(x1 + 200, y0 + 1900, lab, ha="left", va="center", fontsize=10.5, color=col)
        elif s["id"] == "S2":
            ax.text((x0 + x1) / 2, y1 + 450, lab.replace("\n", "・", 1), ha="center", va="center", fontsize=10.5, color=col)
        else:
            ax.text(x1 + 200, (y0 + y1) / 2 + 200, lab, ha="left", va="center", fontsize=10.5, color=col)
    for q in D["posts"]:
        ax.plot([q["x"]], [q["y"]], "o", color="black", ms=6, zorder=7)
    ax.text(-2100, -9800, "● 柱（独立基礎）", fontsize=10, color="black")
    # 方位記号（北＝建物の北。真北は facade_az 分だけ回る）
    a = math.radians(getattr(h, "facade_az", 0.0))
    cx, cy, L = 14200, -2600, 900
    ax.annotate("", xy=(cx + L * math.sin(-a) * 0 + 0, cy + L), xytext=(cx, cy), arrowprops=dict(arrowstyle="->", lw=2, color="#333333"))
    ax.text(cx - 120, cy - 100, "建物の北", ha="right", va="top", fontsize=10)
    ax.annotate("", xy=(cx + L * math.sin(a), cy + L * math.cos(a)), xytext=(cx, cy), arrowprops=dict(arrowstyle="->", lw=1.2, color="#999999", ls="--"))
    ax.text(cx + L * math.sin(a) + 80, cy + L * math.cos(a) + 150, f"真北（{h.facade_az:.1f}°ずれ）", ha="left", fontsize=8.5, color="#777777")
    L0, L3 = D["leg"]["C0"]["coverage"] * 100, D["leg"]["C3"]["coverage"] * 100
    ax.text(-2400, -11600, f"建蔽率（カーポート込み・屋根全面算入）  C0 {L0:.2f}% → C1 {D['leg']['C1']['coverage'] * 100:.2f}% → C2 {D['leg']['C2']['coverage'] * 100:.2f}% → C3 {L3:.2f}%（上限 60%）",
            fontsize=11.5, color=G.INK)
    ax.text(-2400, -12150, "試算版: 延長屋根は本番の図面・3D・CG・IFC に描かれていない（finance 未反映）", fontsize=9.5, color=G.MUTED)
    ax.set_title("ソーラーカーポートの通路延長 配置平面図（v8.0・北を上）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def graph_monthly(D, path: Path):
    plt, G = _plt()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13.4, 6.2), facecolor="white", gridspec_kw=dict(width_ratios=[1.15, 1]))
    G._style(a1)
    G._style(a2)
    xs = np.arange(1, 13)
    for c in CASES:
        y = [D["s2c"][c]["months"][m]["pv"] for m in range(12)]
        a1.plot(xs, y, color=CASE_COL[c], lw=2.2, marker="o", ms=4)
        a1.text(12.2, y[-1], f"{c} {D['gens'][c]['total_gen']:,.0f}kWh/年", va="center", fontsize=10, color=CASE_COL[c])
    a1.set_xlim(0.7, 15.6)
    a1.set_xticks(xs)
    a1.set_xticklabels([f"{m}" for m in xs])
    a1.set_xlabel("月")
    a1.set_ylabel("PV 発電量 kWh/月（PCS 頭打ち後）")
    a1.set_title("月別の発電量（S2 基準）", loc="left", color=G.INK)
    c0, c3 = D["s2c"]["C0"]["months"], D["s2c"]["C3"]["months"]
    self_ = np.array([(c3[m]["direct"] + c3[m]["batt"]) - (c0[m]["direct"] + c0[m]["batt"]) for m in range(12)])
    cur = np.array([c3[m]["curtail"] - c0[m]["curtail"] for m in range(12)])
    loss = np.array([(c3[m]["pv"] - c0[m]["pv"]) - (self_[m] + cur[m]) for m in range(12)])
    a2.bar(xs, self_, color="#00a37a", width=0.7)
    a2.bar(xs, cur, bottom=self_, color="#c8c8c8", width=0.7)
    a2.bar(xs, loss, bottom=self_ + cur, color="#e07b00", width=0.7)
    top = float((self_ + cur + loss).max())
    a2.text(12.6, top * 0.97, "■ 自家消費（直接＋蓄電経由）", va="center", fontsize=9.5, color="#00765a")
    a2.text(12.6, top * 0.89, "■ 出力抑制（売電なし）", va="center", fontsize=9.5, color="#888888")
    a2.text(12.6, top * 0.81, "■ 蓄電損失", va="center", fontsize=9.5, color="#b05d00")
    a2.set_xlim(0.4, 19.5)
    a2.set_xticks(xs)
    a2.set_xlabel("月")
    a2.set_ylabel("C3 − C0 の増分 kWh/月")
    a2.set_title("C3 の増分の行き先（S2 基準・PCS 頭打ち後）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def graph_balance(D, path: Path):
    plt, G = _plt()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13.4, 6.4), facecolor="white", gridspec_kw=dict(width_ratios=[1.25, 1]))
    G._style(a1)
    G._style(a2)
    cs = CASES[1:]
    for i, c in enumerate(cs):
        b = balance(D, c, D["s2c"][c], D["s2c"]["C0"])
        parts = [(b["d_self"], "#00a37a", "自家消費"), (b["d_curtail"], "#c8c8c8", "出力抑制"), (b["clip"], "#e07b00", "PCS 頭打ち"), (b["d_loss"], "#8a5cc8", "蓄電損失")]
        bot = 0.0
        for v, col, nm in parts:
            a1.bar(i, v, bottom=bot, color=col, width=0.55)
            if v > 120:
                a1.text(i, bot + v / 2, f"{nm}\n{v:,.0f}", ha="center", va="center", fontsize=9, color="white" if col != "#c8c8c8" else "#333333")
            bot += v
        saving = D["cost"][c]["saving_yen"]
        a1.text(i, bot + 60, f"買電 −{D['s2c']['C0']['grid'] - D['s2c'][c]['grid']:,.0f}kWh\n（−{saving:,.0f} 円/年）", ha="center", va="bottom", fontsize=10, color=G.INK)
    a1.set_xticks(range(3))
    a1.set_xticklabels([f"{c}\n+{D['gens'][c]['add_kwp']:.2f}kWp" for c in cs])
    a1.set_ylim(0, D["gens"]["C3"]["add_gen"] * 1.22)
    a1.set_ylabel("増設発電の行き先 kWh/年（S2 基準）")
    a1.set_title("増設分の発電はどこへ行くか（売電なし）", loc="left", color=G.INK)
    w = 0.36
    for i, c in enumerate(CASES):
        n1 = D["out"][c]["by"]["cloudy"]["n_units"]
        n2 = D["out"][c]["by"]["avg"]["n_units"]
        a2.bar(i - w / 2, n1, width=w, color="#7a8fa6")
        a2.bar(i + w / 2, n2, width=w, color="#257de0")
        a2.text(i - w / 2, n1 + 0.1, str(n1), ha="center", fontsize=10)
        a2.text(i + w / 2, n2 + 0.1, str(n2), ha="center", fontsize=10)
    a2.set_xticks(range(4))
    a2.set_xticklabels([f"{c}\n曇天｜晴天平均" for c in CASES])
    a2.set_ylim(0, 10)
    a2.set_ylabel("停電時に運転できる室内機の台数")
    a2.set_title("停電 2 日・個別空調 S2（日射ゼロは全ケース 0）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_plan(D, docs / "pv_walkway_v80_plan.png")
    graph_monthly(D, docs / "pv_walkway_v80_monthly.png")
    graph_balance(D, docs / "pv_walkway_v80_balance.png")


# ------------------------------------------------------------------ 文書
def _tbl(head, rows) -> str:
    L = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    for r in rows:
        L.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(L)


def _n(x, nd=0):
    if x is None:
        return "—"
    return f"{x:,.{nd}f}"


def _sg(x, nd=0):
    if x is None:
        return "—"
    return f"{x:+,.{nd}f}"


def _yen_man(x):
    return f"{x / 1e4:+.2f}"


def _facts(D) -> dict:
    G, cost = D["gens"], D["cost"]
    b = {c: balance(D, c, D["s2c"][c], D["s2c"]["C0"]) for c in CASES[1:]}
    return dict(b=b)


UNCONFIRMED = [
    ("U1", "所在不定（S0）の日射: 緯度 35.667・日照率 0.45・晴天/曇天の 2 状態の簡易モデル。実敷地の気象データ（日射量の月別値）で置換が必要"),
    ("U2", "実際の敷地寸法・隣地建物の高さ（仮想隣家 6.5m）。通路の位置が変われば区画も変わる"),
    ("U3", "10 kW の区分（モジュール合計と PCS 合計のどちらで判定するか）と、小規模事業用電気工作物の届出の要否。系統連系の協議"),
    ("U4", "構造: カーポートの梁への S1 の連結、片持ち 1.3 m の柱・基礎、メーカーの延長可否（既製カーポートは延長不可の製品が多い）"),
    ("U5", "地域の垂直積雪量・基準風速・地表面粗度区分（S0 では未設定）"),
    ("U6", "S1 の北端と庇の間の段差（約 0.9 m）からの吹き込み・雨水の処理、樋の経路"),
    ("U7", "開放性の高い屋根の建築面積の緩和（1m 後退）の適用可否、特定行政庁の扱い"),
    ("U8", "門の近くの屋根（S3）が防犯上の足場にならないか、門扉の開閉範囲との干渉"),
    ("U9", "メーカー仕様（モジュールの寸法・重量・保証、PCS の過積載の許容、シースルー型の出力と価格）"),
]
ASSUME = [
    ("A0", "「通路まで被せる」＝ カーポートの面（傾斜 3°・同じ方位・同じ高さ）を延長した屋根に、既存と同じモジュール（410W・1,722×1,134）を載せる。パネルの無い部分はポリカ波板"),
    ("A1", "延長面の高さ・傾斜・方位はカーポートと同じ面の延長（パネル面の南端 z＝FGL＋2,500＋100＋(y−cy0)·tan3°、屋根の下端は 100 を引いた値）"),
    ("A2", "パネル割付は区画内に余白 0・中央寄せ・横置き／縦置きの多い方（同数は横置き）"),
    ("A3", "増設 kWp は銘板（0.41 kW/枚）、既存はモデル値 10.1992 kWp のまま"),
    ("A4", "年間発電＝kWp×1,050×f_cp×(1−影損失)。影は直達のみ・散乱 40% は影なし（既存と同じ）"),
    ("A5", "30 分プロファイルは既存の定数倍（mult）＋PV PCS でクリップ"),
    ("A6", "停電の PV は 12 月の影を反映した比 r_dec で既存の曇天・平均日の PV を拡大"),
    ("A7", "費用単価（架台 6.0・ポリカ 1.5 万円/m²、PV 20 万円/kWp、PCS 交換 5 万円）±30%、メーカー見積なし、割引・劣化・保守費なし、20 年"),
    ("A8", "有効高さ 2,100 mm、柱と配管帯 300 mm、柱 @≦3,000・片持ち 1.3 m、独立基礎 600×600×D900、パネル約 20 kg/枚"),
    ("A9", "通路屋根は建築面積に全面算入（緩和を使わない）、容積率には入らない"),
    ("A10", "電気代 35 円/kWh（`LS.PRICES`）、売電なし（逆潮流なし）のまま"),
    ("A11", "透光性モジュールの出力は通常の約 0.7 倍（参考 1 行のみ）"),
]


def conclusion_lines(D) -> list:
    G, cost, s2c, out, leg = D["gens"], D["cost"], D["s2c"], D["out"], D["leg"]
    b = _facts(D)["b"]
    c3 = b["C3"]
    d = D["dec"]
    return [
        f"- 延長しても**パネルが載るのは 2＋2＋3 枚（C3 で +7 枚・+{G['C3']['add_kwp']:.2f}kWp）**。屋根の面積は 6.3＋5.8＋7.6＝19.7m² だが、横幅 1.2m の通路にはモジュール 1 枚（1,134 または 1,722）の幅しか入らない。",
        f"- 年間発電は C0 {G['C0']['total_gen']:,.0f} → C1 {G['C1']['total_gen']:,.0f}（+{G['C1']['add_gen']:,.0f}）→ C2 {G['C2']['total_gen']:,.0f}（+{G['C2']['add_gen']:,.0f}）→ C3 {G['C3']['total_gen']:,.0f}kWh/年（+{G['C3']['add_gen']:,.0f}・+{(G['C3']['mult'] - 1) * 100:.1f}%）。影損失は S1 {G['C3']['shade']['segs']['S1']['loss'] * 100:.2f}%・S2 {G['C3']['shade']['segs']['S2']['loss'] * 100:.2f}%・S3 {G['C3']['shade']['segs']['S3']['loss'] * 100:.2f}%（12 月は 0）。",
        f"- **家で使えるのは増設分の約 {c3['d_self'] / c3['add'] * 100:.0f}%**（C3: 自家消費 {c3['d_self']:,.0f}kWh）。残りは**逆流なし・売電なし**のため、出力抑制 {c3['d_curtail']:,.0f}kWh、PV PCS 9.5kW の頭打ち {c3['clip']:,.0f}kWh、蓄電池の損失 {c3['d_loss']:,.0f}kWh で捨てる（S2 基準）。",
        f"- 買電は C1 −{D['s2c']['C0']['grid'] - s2c['C1']['grid']:,.0f}／C2 −{D['s2c']['C0']['grid'] - s2c['C2']['grid']:,.0f}／C3 −{D['s2c']['C0']['grid'] - s2c['C3']['grid']:,.0f}kWh/年（電気代 −{cost['C1']['saving_yen']:,.0f}／−{cost['C2']['saving_yen']:,.0f}／−{cost['C3']['saving_yen']:,.0f} 円/年、35 円/kWh）。",
        f"- 停電時の個別空調（2 日）の運転台数は日射ゼロ 0 のまま、曇天 {out['C0']['by']['cloudy']['n_units']}→{out['C3']['by']['cloudy']['n_units']}台（変わらず）、晴天平均 {out['C0']['by']['avg']['n_units']}→{out['C1']['by']['avg']['n_units']}（C1・C2）→{out['C3']['by']['avg']['n_units']}（C3）台。",
        f"- 建蔽率（カーポート込み・全面算入）は C0 {leg['C0']['coverage'] * 100:.2f}% → C3 {leg['C3']['coverage'] * 100:.2f}%（上限 60%、余裕 {leg['C3']['margin_m2']:.1f}m²）。OB-1 との離隔 {D['clr']['C3']['ob1_min']:,.0f}mm（≧1,000）・有効高さ {D['clr']['C3']['head_min']:,.0f}mm（≧2,100）。",
        f"- PV 増分の費用（ポリカ屋根との差）は C1 {cost['C1']['pv_incr']:.1f}／C2 {cost['C2']['pv_incr']:.1f}／C3 {cost['C3']['pv_incr']:.1f} 万円、回収 {cost['C1']['payback']:.1f}／{cost['C2']['payback']:.1f}／{cost['C3']['payback']:.1f} 年（±30%・メーカー見積なし）。",
        f"- 推奨（10 章の規則）: 発電は **{d['pv_pick']}**、雨よけの費用対効果は **{d['rain_pick']}**、停電は{'増えるケースなし' if not d['outage_increase'] else '曇天の台数が増えるケースあり'}。屋根の価値（濡れない通路）の判断は施主に残す。",
    ]


def build_md(D) -> str:
    p, G, en, h = D["p"], D["gens"], D["en"], D["h"]
    s66, s2c, out, leg, clr, cost, rn, dec = D["s66"], D["s2c"], D["out"], D["leg"], D["clr"], D["cost"], D["rain"], D["dec"]
    b = _facts(D)["b"]
    c0, c3 = s2c["C0"], s2c["C3"]
    L = []
    a = L.append
    a("# 仕様 v8.0 ソーラーカーポートを人の通路まで延長したときの発電量（試算版）\n")
    a("> 施主の依頼: 「屋外のソーラーカーポートですが、これを人のための通路まで被せると発電量はどう変わりますか」\n")
    a("**試算版**（本番の間取り・外構・図面・3D・CG・IFC は変えない。finance 未反映。`stale_note_v80`）。本計画は**逆流なし・売電なし**で、余りは蓄電池（停電予約 21kWh より上）に入れ、入らなければ**出力抑制**で捨てる。所在不定（S0）の日射モデルによる。\n")
    a("## 1. 結論\n")
    L += conclusion_lines(D)
    a("")
    a("## 2. 前提と【仮定】・未確認事項\n")
    a("**解釈（A0）**: 「人のための通路まで被せる」を、現状のカーポート屋根の外にある歩行通路（アプローチとポーチの段）の上に、カーポートと同じ面を延長した屋根を架け、同じモジュールを載せる、と読んだ（パネルで覆えない部分はポリカ波板）。\n")
    a("### 2.1 【仮定】\n")
    a(_tbl(["ID", "内容"], ASSUME))
    a("")
    a("### 2.2 未確認事項\n")
    a(_tbl(["ID", "内容"], UNCONFIRMED))
    a("")
    a("### 2.3 仕様書との差異（実装の判断）\n")
    for t_ in DIFFS:
        a(f"- {t_}")
    a("")
    a("## 3. 現状のカーポートと通路\n")
    a(_tbl(["項目", "値"], [
        ["カーポート屋根", f"W8,800×D6,100・H2,500（FGL から）・面積 {leg['C0']['cp_area']:.2f}m²・南西角 (4990, −10445)"],
        ["モジュール・容量", f"25 枚・410W・1,722×1,134（5×5 横置き）。モデル {en['cp_kwp']:.4f}kWp（銘板 10.25）"],
        ["傾斜・方位", f"傾斜 3°（北が高い）・方位 {h.facade_az:.2f}°（真南から西回り）。パネル面の南端 FGL+3,050"],
        ["年間発電", f"{en['cp_gen']:,.1f}kWh/年（{en['cp_gen'] / en['cp_kwp']:,.1f}kWh/kWp、影損失 {G['C0']['shade']['cp_loss_old'] * 100:.3f}%）。晴天ピーク {D['peaks']['C0']:.2f}kW（PCS {D['pcs_now']}kW）"],
        ["通路（人）", f"人用門扉 x145〜1,345（y {h.y_gate:,.0f}）→ アプローチ W1,200（縦 y−10,645〜−4,345、横 x145〜7,400）→ 玄関ポーチの段（4 段・y−3,145〜−2,245）"],
        ["濡れる区間（C0）", f"門→玄関 {rn['C0']['gate']:.2f}m（全 {rn['C0']['gate_total']:.2f}m）・車→玄関 {rn['C0']['car']:.2f}m（駐車枠の北端から庇まで）"],
    ]))
    a("\n![配置平面図](pv_walkway_v80_plan.png)\n")
    a("## 4. 区画とケース\n")
    rows = []
    for s in D["segs"]:
        sh = G["C3"]["shade"]["segs"][s["id"]]
        rows.append([s["id"], s["name"], f"[{s['rect'][0]:,}, {s['rect'][1]:,}, {s['rect'][2]:,}, {s['rect'][3]:,}]".replace(".0", ""), f"{s['area_m2']:.3f}", s["orient"], s["n"], f"{s['kwp']:.2f}", f"{s['z_panel']:,.0f}"])
    a(_tbl(["区画", "名称", "矩形 [x0,y0,x1,y1] mm", "面積 m²", "パネル向き", "枚数", "kWp", "パネル面南端 z"], rows))
    a("\nケース（入れ子）: **C0** なし（現状）／**C1** S1（車→玄関）／**C2** S1＋S2（＋横通路）／**C3** S1＋S2＋S3（門→玄関の全部）。\n")
    rows = []
    for s in D["segs"]:
        rows.append([s["id"], "、".join(f"({r[0]:,.1f}, {r[1]:,.0f})–({r[2]:,.1f}, {r[3]:,.0f})" for r in s["panels"])])
    a(_tbl(["区画", "パネル（x0,y0）–（x1,y1）"], rows))
    a("\n柱（独立基礎 600×600×D900【仮定】。S2・S3 は通路の外 100 に柱を置き通路側へ片持ち 1.3m）:\n")
    a(_tbl(["区画", "番号", "x", "y", "判定", "最も近い配管帯まで mm"], [[q["seg"], q["no"], f"{q['x']:,.0f}", f"{q['y']:,.0f}", "適合（移動なし）" if q["ok"] and not q["moved"] else (f"適合（{q['moved']:+d}mm 移動）" if q["ok"] else "衝突"), f"{q['d_pipe']:,.0f}"] for q in D["posts"]]))
    a("\n柱は点（中心）で判定する（配管帯の外 300mm・ポーチ・駐車枠・OB-1 パッド・アプローチ・人用門扉の開閉範囲）。S1 の柱 1 は配管帯の外 300mm にちょうど載る。\n")
    a("## 5. 発電量\n")
    a("式: 区画 i の年間発電 ＝ kWp_i × 1,050（`CLIMATE.pv_yield`）× f_cp × (1 − 影損失_i)。f_cp は方位補正（既存と同じ）、影損失は直達の影 ×(1−0.4)（`SS.shading_loss`、障害物＝本館・隣家・塀・OB-1・カーポートの角柱・同ケースの他の区画）。\n")
    rows = []
    for s in D["segs"]:
        sh = G["C3"]["shade"]["segs"][s["id"]]
        gen = G["C3"]["gens"][s["id"]]
        rows.append([s["id"], f"{s['kwp']:.2f}", f"{sh['direct_loss'] * 100:.2f}", f"{sh['loss'] * 100:.2f}", f"{sh['dec'] * 100:.2f}", f"{gen:,.1f}", f"{gen / s['kwp']:,.1f}"])
    a(_tbl(["区画", "kWp", "直達の影損失 %", "影損失 %（散乱込み）", "12 月の直達影損失 %", "年間発電 kWh", "kWh/kWp"], rows))
    a(f"\n既存カーポート自身の影損失は延長屋根の追加で変わらない（差 {G['C3']['shade']['cp_loss_delta']:.2e}）。既存の発電量 {en['cp_gen']:,.1f}kWh は変えない。\n")
    a(_tbl(["ケース", "枚数計", "増設 kWp", "増設発電 kWh/年", "合計 kWh/年", "mult", "晴天ピーク kW（クリップ前）", "DC/AC（銘板÷PCS 9.5）"],
           [[c, G[c]["n_total"], f"{G[c]['add_kwp']:.2f}", _n(G[c]["add_gen"]), _n(G[c]["total_gen"]), f"{G[c]['mult']:.4f}", f"{D['peaks'][c]:.2f}", f"{G[c]['kwp_nameplate'] / D['pcs_now']:.2f}"] for c in CASES]))
    a("\n月別（S2 基準・PCS 頭打ち後、kWh/月）:\n")
    a(_tbl(["月"] + list(CASES), [[f"{m + 1}"] + [_n(s2c[c]["months"][m]["pv"]) for c in CASES] for m in range(12)]))
    a("\n![月別](pv_walkway_v80_monthly.png)\n")
    a("48 コマ（30 分）の代表日の PV（C0・C3、晴天・曇天、12 か月）は `docs/pv_walkway/v80_profiles.csv`。\n")
    a("## 6. 自家消費・抑制・蓄電池\n")
    a("S66＝v6.6 標準の生活（需要 19,302.5kWh/年）、S2＝v7.7 推奨の個別空調（家全体、需要 21,058.8kWh/年・空調 9,791.6kWh/年）。PV は mult 倍し、PV PCS の上限で 30 分ごとに頭打ち。\n")
    hd = ["ケース", "PV kWh", "直接", "蓄電放電", "充電", "抑制", "買電", "自家消費率 %"]
    a("**S66**\n")
    a(_tbl(hd, [[c, _n(s66[c]["pv"], 1), _n(s66[c]["direct"], 1), _n(s66[c]["batt"], 1), _n(s66[c]["charge"], 1), _n(s66[c]["curtail"], 1), _n(s66[c]["grid"], 1), f"{s66[c]['sc_rate'] * 100:.1f}"] for c in CASES]))
    a("\n**S2（家全体）**\n")
    a(_tbl(hd, [[c, _n(s2c[c]["pv"], 1), _n(s2c[c]["direct"], 1), _n(s2c[c]["batt"], 1), _n(s2c[c]["charge"], 1), _n(s2c[c]["curtail"], 1), _n(s2c[c]["grid"], 1), f"{s2c[c]['sc_rate'] * 100:.1f}"] for c in CASES]))
    a("\n**増設発電の行き先**（C0 との差。S2 基準／S66 基準は括弧）:\n")
    rows = []
    for c in CASES[1:]:
        bb, b6 = b[c], balance(D, c, s66[c], s66["C0"])
        rows.append([c, _n(bb["add"]), f"{_n(bb['d_self'])}（{_n(b6['d_self'])}）", f"{_n(bb['d_curtail'])}（{_n(b6['d_curtail'])}）", f"{_n(bb['clip'])}", f"{_n(bb['d_loss'], 1)}（{_n(b6['d_loss'], 1)}）",
                     f"{bb['d_self'] / bb['add'] * 100:.1f}%"])
    a(_tbl(["ケース", "増設発電 kWh", "Δ自家消費（直接＋蓄電経由）", "Δ出力抑制", "PCS 頭打ち", "Δ蓄電池の損失", "自家消費の割合"], rows))
    a("\nΔ自家消費＋Δ抑制＋Δ蓄電池の損失＋頭打ち＝増設発電（残差 1e-12 kWh）。蓄電池の損失（充電−放電）は増設分でも増えるため、仕様書の 3 項の式（Δ自家消費＋Δ抑制＋頭打ち）では 4〜18kWh 足りない（2.3 節）。\n")
    a("OB-1（42kWh）の停電予約 21kWh は不変。増設分の昼の余剰は、夏はすでに蓄電池が満充電になるため抑制され、冬と春秋の朝夕に自家消費される。充電量は C0→C3 で "
      f"{s2c['C0']['charge']:,.1f}→{s2c['C3']['charge']:,.1f}kWh（S2）。\n")
    a("![行き先](pv_walkway_v80_balance.png)\n")
    a("## 7. 停電時の運用\n")
    o0 = D["out_ref"]
    a(f"v7.5〜v7.7 の個別空調 S2（OB-1 42kWh・寿命末期・低温、判定 2 日）。E＝{o0['E']:.4f}kWh、D＝{o0['D']:.2f}kWh/日、PCS 余力 {o0['cap_kw']}kW。PV は 12 月の比 r_dec（影の差を反映）で曇天・平均日の PV を拡大（日射ゼロは PV に依存しない）。\n")
    rows = []
    for c in CASES:
        oc = out[c]
        rows.append([c, f"{oc['r_dec']:.4f}", f"{oc['by']['zero']['n_units']}", f"{oc['by']['cloudy']['n_units']}（{'・'.join(oc['by']['cloudy']['rooms'])}）", f"{oc['by']['avg']['n_units']}（{'・'.join(oc['by']['avg']['rooms'])}）", f"{oc['cloudy_days']:.2f}"])
    a(_tbl(["ケース", "r_dec", "日射ゼロ", "曇天（台・室）", "晴天平均（台・室）", "曇天続きの日数（D モード）"], rows))
    a(f"\nD モード 48 時間（日射ゼロ）は PV に依存せず不変。曇天続きの日数は式 (42kWh×f_cold−初日固定)÷(D−曇天 PV×r_dec)（C0 {out['C0']['cloudy_days']:.2f} 日、`battery_sizing` の設計値 {o0['design_cloudy_days']:.2f} 日と同じ式）。\n")
    a("## 8. 年間電力収支と (D−ライフライン)÷13（参考・finance 非反映）\n")
    rows = []
    for c in CASES:
        pc = LS.per13_yen(D["d0"], s2c[c]["total_yen"])
        pc0 = LS.per13_yen(D["d0"], s2c["C0"]["total_yen"])
        rows.append([c, _n(s66[c]["grid"], 1), _n(s2c[c]["grid"], 1), _sg(s2c[c]["grid"] - c0["grid"], 1), _n(s2c[c]["total_yen"]), _sg(-cost[c]["saving_yen"]), _n(pc), _sg(pc - pc0)])
    a(_tbl(["ケース", "S66 買電 kWh", "S2 買電 kWh", "S2 買電の差", "S2 ライフライン 円/年", "電気代の差 円/年", "(D−ライフライン)÷13 円/月", "同・差"], rows))
    a("\n空調 9,791.6kWh/年は PV で変わらない（全ケース同じ）。電気代は 35 円/kWh。D は生活費 360 万円（既存の読み取りのみ）。\n")
    a("## 9. PCS・系統連系・10 kW の区分\n")
    pt = D["pcs_tab"]
    rows = []
    for c in CASES[1:]:
        rows.append([c, f"{G[c]['kwp_nameplate']:.2f}", f"{G[c]['kwp_nameplate'] / 9.5:.2f}", _n(pt[c]["P95"]["clip"], 1), _n(pt[c]["P99"]["clip"], 1), _n(pt[c]["P95"]["grid"] - pt[c]["P99"]["grid"], 1), f"{pt[c]['gain_20y_man']:.2f}", D["pcs_pick"][c]])
    a(_tbl(["ケース", "モジュール銘板 kWp", "DC/AC（9.5kW）", "クリップ P95 kWh", "クリップ P99 kWh", "P99 での買電減 kWh", "P99 の 20 年利得 万円", "採用"], rows))
    a(f"\nPV PCS は現状 {D['pcs_now']}kW、P99＝9.9kW に交換すると {p['cost_man']['pcs_swap']:.0f} 万円。頭打ちで捨てる分は蓄電池が満充電の時間帯（買電の減少には寄与しない）なので、P99 にしても買電は減らず（0.0kWh）、**P95（現状）のまま**でよい。別の PCS の増設（例 3kW）は PV PCS の合計が蓄電 PCS 9.9kW を超え、停電時の AC 結合充電の条件（PV PCS ≦ 蓄電 PCS）を破るため対象外。蓄電 PCS {D['batt_pcs']}kW・PCS 合計 {9.5 + D['batt_pcs']:.1f}kW ≦ 低圧上限 {D['pcs_limit']}kW。\n")
    a("10 kW の区分: 既存の LEGAL 行は「10.2kWp は小規模事業用電気工作物の見込み」。太陽電池発電設備の出力をモジュール合計と PCS 合計の小さい方とする扱いがあり、その場合は PCS 9.5kW（蓄電 PCS と合わせて判断）で 10kW 未満となる可能性があるため、**断定せず U3 として要確認**。逆潮流なしなので FIT の区分は関係しない。契約（電灯＋動力）は変えない。\n")
    a("## 10. 屋根荷重・基礎・柱・建蔽率・容積率・離隔・有効高さ\n")
    a("- 荷重: 増設パネル約 20kg/枚【仮定】（C3 で 7 枚＝約 140kg）＋ポリカ＋鋼製架台。柱 S1 2・S2 3・S3 3 本（独立基礎 600×600×D900）。S1 はカーポートの北の梁に連結するため、カーポート側の構造の確認が必要（U4）。積雪・風は所在不定（U5）。")
    a(f"- 建築面積・建蔽率: 屋根と柱をもつ通路屋根は建築物（法 2 条 1 号）として建築面積に算入する見込みで、既存の LEGAL 行と同じ全面算入（保守側）。開放性の高い構造の緩和（令 2 条 1 項 2 号）は使わない（U7）。容積率は不変（壁のない屋根は床面積に入らない【仮定】）。")
    rows = [[c, f"{leg[c]['add_area']:.3f}", f"{leg[c]['coverage'] * 100:.2f}", f"{leg[c]['margin_m2']:.2f}", f"{leg[c]['overlap_m2']:.3f}"] for c in CASES]
    a(_tbl(["ケース", "追加面積 m²", "建蔽率 %（カーポート込み）", "上限 60% までの余裕 m²", "区画・カーポート・庇の重なり m²"], rows))
    a(f"\n（建築面積 {leg['C0']['building_area']:.4f}m²＋カーポート {leg['C0']['cp_area']:.2f}m²＋追加面積）÷敷地 {leg['C0']['site_area']:.2f}m²。")
    rows = [[s["id"], f"{clr['C3']['per'][s['id']]['ob1']:,.0f}", f"{clr['C3']['per'][s['id']]['head']:,.0f}"] for s in D["segs"]]
    a("\n" + _tbl(["区画", "OB-1 パッドとの最短距離 mm（≧1,000）", "歩行面上の最小有効高さ mm（≧2,100）"], rows))
    a("\n有効高さは屋根の下端（FGL＋2,500＋(y−cy0)·tan3°）と歩行面（FGL、S1 は段の天端）の差の最小。S1 は最上段の北端で最小（仕様書の見込み「約 2,318」とは段の高さの取り方が違い 2,413）。庇（下端 FGL+3,950）との間に約 0.9m の段差が残る（U6）。\n")
    a("## 11. 費用と回収\n")
    cm = p["cost_man"]
    a(f"単価【仮定・±30%・メーカー見積なし】: 架台 {cm['frame_per_m2']} 万円/m²（鋼製柱・梁・独立基礎・樋）、ポリカ波板 {cm['poly_per_m2']} 万円/m²、PV {cm['pv_per_kwp']:.0f} 万円/kWp（モジュール・取付・直流配線。PCS を除く）、PV PCS 交換 {cm['pcs_swap']} 万円。PV 増分＝（PV 屋根の計）−（同じ面積のポリカ屋根の計）。\n")
    rows = []
    for c in CASES[1:]:
        cr = cost[c]
        lo, hi = payback(cr["pv_incr"] * 0.7, cr["saving_yen"]), payback(cr["pv_incr"] * 1.3, cr["saving_yen"])
        rows.append([c, f"{cr['frame']:.1f}", f"{cr['poly_pv']:.1f}", f"{cr['pv']:.1f}", f"{cr['pcs']:.1f}", f"{cr['total_pv']:.1f}", f"{cr['total_poly']:.1f}", f"{cr['pv_incr']:.1f}", _n(cr["saving_yen"]), f"{cr['payback']:.1f}", f"{cr['net20']:.1f}", f"{lo:.1f}〜{hi:.1f}"])
    a(_tbl(["ケース", "架台", "屋根材（PV 屋根）", "PV", "PCS", "計（PV 屋根）", "計（ポリカ屋根）", "PV 増分", "買電減 円/年", "回収 年", "20 年正味 万円", "回収年 ±30%"], rows))
    a("\n（万円。20 年正味＝買電減×20 年−PV 増分、割引・劣化なし【仮定】。S2 基準の買電減。）\n")
    a("### 透光性の選択肢（定性。数値の試算は (a) のみ）\n")
    a(_tbl(["案", "光", "発電", "費用", "備考"], [
        ["(a) 通常モジュール", "通さない（通路が暗い）", f"本試算（C3 +{G['C3']['add_gen']:,.0f}kWh/年）", "PV 20 万円/kWp", "本計算"],
        ["(b) 両面ガラスのシースルー型", "セルの間から通す（透過率 10〜40%）", f"同面積で約 6〜8 割【仮定】。参考 ×0.7＝C3 +{G['C3']['add_gen'] * 0.7:,.0f}kWh/年", "単価高め（要見積）", "U9"],
        ["(c) ポリカ", "通す", "なし", f"{cm['poly_per_m2']} 万円/m²", "安い。ポリカ屋根の費用は上表"],
    ]))
    a("")
    a("## 12. 推奨\n")
    a("規則（`decide()`）: 必須条件 G1 建蔽率 ≦ 0.60・G2 OB-1 離隔 ≧ 1,000・G3 有効高さ ≧ 2,100・G4 PV PCS ≦ 蓄電 PCS かつ PCS 合計 ≦ 49.5kW・G5 柱の衝突なし。発電の観点は 20 年の正味（買電減×20 年−PV 増分）が最大のケース（差 1.0 万円未満なら kWp の小さい方、全部 0 以下なら C0）。雨よけは金額にせず、ポリカ屋根の費用÷濡れる長さ（門→玄関）の減少 m で比べるだけ。\n")
    rows = [[r["case"], "／".join("○" if v else "×" for v in r["gates"].values()), f"{dec['net20'][r['case']]:.1f}", f"{rn[r['case']]['gate']:.2f}", f"{rn[r['case']]['car']:.2f}",
             (f"{dec['per_m'][r['case']]:.1f}" if dec["per_m"].get(r["case"]) else "—")] for r in D["rows"]]
    a(_tbl(["ケース", "G1／G2／G3／G4／G5", "20 年正味 万円", "門→玄関の濡れる m", "車→玄関の濡れる m", "ポリカ屋根の費用 万円/m（濡れ減）"], rows))
    a("")
    a(f"1. **発電の推奨: {dec['pv_pick']}**（20 年正味 {dec['net20'][dec['pv_pick']]:.1f} 万円。延長しても元は取れる試算。ただし増設分の約 {100 - b['C3']['d_self'] / b['C3']['add'] * 100:.0f}% は使えず捨てる）。")
    a(f"2. **雨よけの費用対効果が最もよい案: {dec['rain_pick']}**（ポリカ屋根で {dec['per_m'][dec['rain_pick']]:.1f} 万円/m。C3 は門から玄関まで濡れない唯一の案）。屋根の価値は施主の判断。")
    a(f"3. **停電**: 曇天の台数は {'増えるケースなし（2 台のまま）' if not dec['outage_increase'] else '、'.join(dec['outage_increase']) + ' で増える'}。晴天平均は C3 で {out['C0']['by']['avg']['n_units']}→{out['C3']['by']['avg']['n_units']} 台。\n")
    a("### 感度（費用 ±30%・PV 単価 15/20/25 万円/kWp・日照率 0.40/0.45/0.50）\n")
    rows = [[s["label"], s["pv_pick"], s["rain_pick"], f"{s['net20']['C1']:.1f}", f"{s['net20']['C2']:.1f}", f"{s['net20']['C3']:.1f}", "／".join(f"{s['payback'][c]:.1f}" for c in CASES[1:])] for s in D["sens"]]
    a(_tbl(["条件", "発電の推奨", "雨よけの案", "C1 正味 万円", "C2 正味", "C3 正味", "回収年 C1／C2／C3"], rows))
    a("\n日照率の感度は `SS.SUNSHINE` と `V.context()` の k を一時的に変えて S2 を再計算（終わったら元に戻す）。どの条件でも推奨は変わらない。\n" if all(s["pv_pick"] == dec["pv_pick"] for s in D["sens"]) else "\n日照率の感度は `SS.SUNSHINE` と `V.context()` の k を一時的に変えて S2 を再計算（終わったら元に戻す）。条件によって推奨が変わる行がある（上表）。\n")
    a("## 13. 既存値の不変\n")
    rf = D["s66_ref"]
    bs2 = D["base_s2"]
    a(_tbl(["項目", "既存", "C0（本試算）"], [
        ["cp_gen kWh/年", f"{en['cp_gen']:,.4f}", f"{G['C0']['total_gen']:,.4f}"],
        ["S66 買電 kWh/年（パッチなし／mult 1・PCS 9.5）", f"{rf['grid']:,.1f}", f"{s66['C0']['grid']:,.1f}"],
        ["S66 抑制・ライフライン円", f"{rf['curtail']:,.1f}・{rf['total_yen']:,.0f}", f"{s66['C0']['curtail']:,.1f}・{s66['C0']['total_yen']:,.0f}"],
        ["S2 買電 kWh/年", "12,721.8", f"{c0['grid']:,.1f}"],
        ["S2 需要・ライフライン円", "21,058.8・618,523.8", f"{bs2['demand']:,.1f}・{bs2['total_yen']:,.1f}"],
        ["空調 kWh/年", "9,791.6（文書の 9,792）", f"{bs2['hvac_kwh']:,.1f}"],
        ["停電 日射ゼロ／曇天／晴天平均", "0／2／6", f"{out['C0']['by']['zero']['n_units']}／{out['C0']['by']['cloudy']['n_units']}／{out['C0']['by']['avg']['n_units']}"],
        ["建蔽率（カーポート込み）", "48.69%", f"{leg['C0']['coverage'] * 100:.2f}%"],
    ]))
    a("")
    a("## 14. 生成物・実行方法・試験\n")
    a("- 生成物: `src/pv_walkway_v80.py`・`docs/pv_walkway_v80.md`・`docs/pv_walkway/v80_*.csv`（8 本）・`docs/pv_walkway_v80_{plan,monthly,balance}.png`・ブリーフ 86 章・README・`dist/render/render_log.json` の `stale_note_v80`・`spec.yaml` の `pv_walkway_v80`（追記のみ）。")
    a("- 実行: `python3 src/pv_walkway_v80.py --write`（決定的。約 1 分）。")
    a("- **注意: v7.9 の `--write`（`laundry_v79.py --write`）や v7.8 の `--write` を後から実行するとブリーフの 86 章が消える。v7.9 → v8.0 の順に実行する。**")
    a("- 試験: `python3 -m pytest tests/test_v80.py -q`。")
    a(f"- {STALE_V80.replace('v8.0: ', '')}（`stale_note_v80`。図面・3D・CG・IFC は再生成していない。finance 未反映。`stale_since` は v7.0 のまま）。")
    return "\n".join(L) + "\n"


DIFFS = [
    "増設発電の行き先の保存式に「蓄電池の損失（充電−放電）の増分」を足した（Δ自家消費＋Δ抑制＋Δ蓄電池の損失＋頭打ち＝増設発電）。仕様書の 3 項の式では C1 −3.4〜C3 −11.5kWh（S2）の残差が出るため。T09 は 4 項で確認し、3 項の残差も md に示した。",
    "仕様書の要点にある「増設分のうち家で使えるのは約 6 割強」は、実装の計算値（S2: C1 38%・C2 36%・C3 35%）と合わない。仕様書 3.3 の表の買電・抑制の概算（C3 買電 11,670・抑制 4,149）とは整合するので、要点の文言のほうを計算値で置き換えた。",
    "S1 の最小有効高さは 2,413mm（仕様書の見込み「約 2,318」）。実際の段の蹴上（`h.ext_stair`）で計算した値。",
    "柱は点（中心）で衝突を判定した。S1 の柱 1 は配管帯の外 300mm ちょうど（適合）。柱の断面を 150mm 角として箱で判定すると 300mm 離れが破れるため、柱の位置の最終確認は構造設計で行う（U4）。人用門扉の開閉範囲は内開きの正方形（扉幅 1,200）と仮定した。",
    "S2 の影損失は仕様書の概算 0.0098 に対し 0.0101（同ケースの他の区画の角柱を障害物に入れたため。許容 ±3% の発電量では差 0.3% 以内）。",
    "P95／P99 の PCS 案は、どのケースも買電が同じ（頭打ちで捨てる分は蓄電池が満充電の時間帯のため）。P95 を採用。",
]


# ------------------------------------------------------------------ ブリーフ・README・render_log
def brief_text(D) -> str:
    G, cost, out, leg, s2c = D["gens"], D["cost"], D["out"], D["leg"], D["s2c"]
    dec = D["dec"]
    b = _facts(D)["b"]
    L = []
    a = L.append
    a("## 86. ソーラーカーポートを人の通路まで延長したときの発電量（v8.0）\n")
    a("### 86.1 依頼と解釈\n")
    a("施主の依頼: 「屋外のソーラーカーポートですが、これを人のための通路まで被せると発電量はどう変わりますか」。解釈（A0）: 現状のカーポートの外にある歩行通路（アプローチ・ポーチの段）の上に、カーポートと同じ面（傾斜 3°・同じ方位・同じ高さ）の屋根を延ばし、既存と同じモジュール（410W・1,722×1,134）を載せる。パネルが載らない部分はポリカ波板。**試算版**（本番の間取り・外構・図面・3D・CG・IFC は変えない）。finance 未反映。\n")
    a("### 86.2 ケースと結果\n")
    rows = []
    for c in CASES:
        o = out[c]
        rows.append([c, "+".join(G[c]["ids"]) or "なし", G[c]["n_total"], f"{G[c]['add_kwp']:.2f}", _n(G[c]["add_gen"]), _n(D["s2c"]["C0"]["grid"] - s2c[c]["grid"]), _n(cost[c]["saving_yen"]), f"{o['by']['cloudy']['n_units']}／{o['by']['avg']['n_units']}",
                     f"{leg[c]['coverage'] * 100:.2f}", f"{cost[c]['pv_incr']:.1f}" if c != "C0" else "—", f"{cost[c]['payback']:.1f}" if c != "C0" else "—"])
    a(_tbl(["ケース", "区画", "枚数計", "増設 kWp", "増設発電 kWh/年", "買電減 kWh/年（S2）", "電気代差 円/年", "停電 曇天／晴天平均 台", "建蔽率 %", "PV 増分 万円", "回収 年"], rows))
    a("")
    a(f"増設分の行き先（C3・S2）: 自家消費 {b['C3']['d_self']:,.0f}kWh（{b['C3']['d_self'] / b['C3']['add'] * 100:.0f}%）・出力抑制 {b['C3']['d_curtail']:,.0f}・PV PCS 9.5kW の頭打ち {b['C3']['clip']:,.0f}・蓄電池の損失 {b['C3']['d_loss']:,.0f}（**逆流なし・売電なし**）。影損失は S1 {G['C3']['shade']['segs']['S1']['loss'] * 100:.2f}%・S2 {G['C3']['shade']['segs']['S2']['loss'] * 100:.2f}%・S3 {G['C3']['shade']['segs']['S3']['loss'] * 100:.2f}%（12 月は 0）。PCS は P95（現状）のまま（P99 でも買電は減らない）。OB-1 離隔 {D['clr']['C3']['ob1_min']:,.0f}mm・有効高さ {D['clr']['C3']['head_min']:,.0f}mm・柱の衝突なし。\n")
    a("### 86.3 推奨（数値規則）\n")
    a(f"1. 発電の推奨: **{dec['pv_pick']}**（20 年正味 {dec['net20'][dec['pv_pick']]:.1f} 万円、感度でも変わらない）。")
    a(f"2. 雨よけの費用対効果: **{dec['rain_pick']}**（ポリカ屋根 {dec['per_m'][dec['rain_pick']]:.1f} 万円/m。C3 は門→玄関が濡れない）。屋根の価値は施主の判断。")
    a(f"3. 停電: 曇天の台数は {'増えず 2 台のまま' if not dec['outage_increase'] else '増えるケースあり'}、晴天平均は C3 で {out['C0']['by']['avg']['n_units']}→{out['C3']['by']['avg']['n_units']} 台。\n")
    a("### 86.4 生成物・未確認\n")
    a("`src/pv_walkway_v80.py`・`docs/pv_walkway_v80.md`・`docs/pv_walkway/v80_*.csv`（8 本）・`docs/pv_walkway_v80_{plan,monthly,balance}.png`・`spec.yaml` の `pv_walkway_v80`（追記のみ）・`tests/test_v80.py`。`render_log.json` に `stale_note_v80`（図面・3D・CG・IFC は再生成していない）。費用は±30%・メーカー見積なし。所在不定（S0）の日射モデル。")
    a("未確認: " + "／".join(f"{k} {v.split('。')[0].split('（')[0]}" for k, v in UNCONFIRMED) + "。詳細は `docs/pv_walkway_v80.md` の 2 章。注意: `laundry_v78.py`・`laundry_v79.py` の `--write` はこの 86 章を消すので、v7.9 → v8.0 の順に実行する。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    G, cost, out, leg = D["gens"], D["cost"], D["out"], D["leg"]
    dec = D["dec"]
    b = _facts(D)["b"]
    return (f"**v8.0**（ソーラーカーポートを人の通路まで延長したときの発電量）: カーポートと同じ面の屋根を通路（S1 車→玄関・S2 横通路・S3 縦通路）に延ばして既存と同じモジュールを載せる案 C1〜C3 を試算。"
            f"増設 +{G['C1']['add_kwp']:.2f}／+{G['C2']['add_kwp']:.2f}／+{G['C3']['add_kwp']:.2f}kWp（{G['C3']['n_add']} 枚）、年間発電 +{G['C1']['add_gen']:,.0f}／+{G['C2']['add_gen']:,.0f}／+{G['C3']['add_gen']:,.0f}kWh。"
            f"逆流なし・売電なしのため家で使えるのは増設分の約 {b['C3']['d_self'] / b['C3']['add'] * 100:.0f}%（残りは出力抑制・PCS 頭打ち）、買電 −{D['s2c']['C0']['grid'] - D['s2c']['C1']['grid']:,.0f}／−{D['s2c']['C0']['grid'] - D['s2c']['C2']['grid']:,.0f}／−{D['s2c']['C0']['grid'] - D['s2c']['C3']['grid']:,.0f}kWh/年。"
            f"停電の曇天は 2 台のまま、建蔽率 {leg['C0']['coverage'] * 100:.2f}→{leg['C3']['coverage'] * 100:.2f}%。推奨: 発電 {dec['pv_pick']}・雨よけの費用対効果 {dec['rain_pick']}。"
            "試算版（本番の間取り・外構・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v80`。"
            "`python3 src/pv_walkway_v80.py --write` で生成（v7.9 の `--write` を後から実行すると 86 章が消えるので v7.9 → v8.0 の順に実行する）、`python3 -m pytest tests/test_v80.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d["stale_note_v80"] = STALE_V80
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    """86 章の append。既に 86 章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。85 章以前は変えない。"""
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    new = brief_text(D)
    i = t.find("\n## 86. ")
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
    art = "- `docs/pv_walkway_v80.md`・`docs/pv_walkway/v80_*.csv`・`docs/pv_walkway_v80_{plan,monthly,balance}.png`（v8.0：ソーラーカーポートを人の通路まで延長したときの発電量。`src/pv_walkway_v80.py`）"
    cmds = ["python3 src/pv_walkway_v80.py --write               # v8.0 カーポートの通路延長の試算（CSV 8 本・PNG 3 枚・md。決定的。v7.9 の --write の後に実行する）",
            "python3 -m pytest tests/test_v80.py -q           # v8.0 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.0**"):
            if out and out[-1] == "":                       # 段落の前の空行も除く（冪等）
                out.pop()
            continue
        if ln.startswith("- `docs/pv_walkway_v80.md`") or ln.startswith("python3 src/pv_walkway_v80.py") or ln.startswith("python3 -m pytest tests/test_v80.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v7.9**"):
            res += ["", para]
        elif ln.startswith("- `docs/laundry_v79.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v79.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "pv_walkway").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "pv_walkway")
    (docs / "pv_walkway_v80.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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
    G, cost, out, leg, s2c = D["gens"], D["cost"], D["out"], D["leg"], D["s2c"]
    b = _facts(D)["b"]
    L = []
    for c in CASES:
        o = out[c]["by"]
        L.append(f"{c}: {G[c]['n_total']}枚・増設 {G[c]['add_kwp']:.2f}kWp・+{G[c]['add_gen']:,.0f}kWh/年（合計 {G[c]['total_gen']:,.0f}）・ピーク {D['peaks'][c]:.2f}kW・買電(S2) {s2c[c]['grid']:,.0f}（{s2c[c]['grid'] - s2c['C0']['grid']:+,.0f}）・"
                 f"抑制 {s2c[c]['curtail']:,.0f}・停電 {o['zero']['n_units']}／{o['cloudy']['n_units']}／{o['avg']['n_units']}台・建蔽率 {leg[c]['coverage'] * 100:.2f}%"
                 + (f"・PV 増分 {cost[c]['pv_incr']:.1f}万円・回収 {cost[c]['payback']:.1f}年" if c != "C0" else ""))
    for c in CASES[1:]:
        L.append(f"{c} 行き先: 自家消費 {b[c]['d_self']:,.0f}・抑制 {b[c]['d_curtail']:,.0f}・頭打ち {b[c]['clip']:,.0f}・蓄電損失 {b[c]['d_loss']:,.1f}（自家消費 {b[c]['d_self'] / b[c]['add'] * 100:.0f}%）")
    L.append(f"推奨: 発電 {D['dec']['pv_pick']}・雨よけ {D['dec']['rain_pick']}")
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
