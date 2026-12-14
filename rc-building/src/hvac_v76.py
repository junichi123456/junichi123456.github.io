"""v7.6 扉の廃止（図書室の常時開口・シアター前室と機材収納の合併・ランドリー収納の扉なしラック）と空調の簡略化の試算。

    python3 src/hvac_v76.py            # 要約
    python3 src/hvac_v76.py --write    # docs/hvac/v76_*.csv・docs/hvac_doors_v76.md・docs/hvac_v76_*.png・render_log の stale_note_v76
    python3 src/hvac_v76.py --brief    # ブリーフ 82 章の本文
    python3 src/hvac_v76.py --readme   # README の v7.6 段落

hvac_v75 を再利用する（hvac_v75.py は変更しない）。乱数なし・決定的。仮定値は spec.yaml の hvac_v76（欠けたキーは KeyError）。
本番の間取り（v6.9）・図面・3D は変更しない。変更は spec.yaml の hvac_v76.door_changes のデータとして持ち、室モデル・図・LEGAL 影響表に適用する。
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import sys
import types
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v75 as V  # noqa: E402
import house_legal as HLG  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402

CORRIDOR_TARGET_DB = 35.0     # シアター→廊下の目標（現行の LEGAL の遮音の行と同じ）。spec.yaml には無いので定数で持つ（差異欄に記載）
CEIL_M = 2.8
USE_CONTACT = False           # 壁のない接触（3.3 の (b)）を熱の結合に入れるか。True だと V.annual の補助暖房の算式（H_tot×不足温度）が膨らみ S0o が目安から大きく外れるため False（差異欄に記載）
SOUND_NOTE = "ユーザー判断で度外視（静寂が必要な時間帯にシアターを使用しないため）。合否・推奨・結論に入れない参考値"


# ------------------------------------------------------------------ パラメータ
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return copy.deepcopy(spec["hvac_v76"])


def _apply_over(p, over):
    for path, v in (over or {}).items():
        d = p
        ks = path.split(".")
        for k in ks[:-1]:
            d = d[k]
        d[ks[-1]] = v
    return p


def base_ctx() -> dict:
    return V.context()


def door_changes() -> list:
    return params()["door_changes"]


class _HouseProxy:
    """室名だけ付け替えた House の代理（その他の属性は元の House）。"""

    def __init__(self, h, rooms):
        self._h = h
        self.rooms = rooms

    def __getattr__(self, k):
        return getattr(self._h, k)


# ------------------------------------------------------------------ 開口の空気の結合（3.3）
def open_H(w_mm, h_mm, om) -> float:
    Q = 3600.0 * (om["cd"] / 3.0) * (w_mm / 1000.0) * math.sqrt(om["g"] * (h_mm / 1000.0) ** 3 * om["dT_ref"] / om["T_ref"])
    return 0.34 * Q * om["k_open"]


def existing_openings(h) -> list:
    out = []
    for w in h.walls:
        if w.floor not in ("1F", "2F"):
            continue
        for op in w.openings:
            if op.operation == "opening" and not op.exterior:
                out.append(dict(id=op.name, floor=w.floor, axis=w.axis, c=w.c, u0=op.u0, u1=op.u1, h=op.height))
    return out


def _nodes_for(ctx, floor, axis, c, u0, u1, tol, label=""):
    """壁（axis=="x": y＝c の水平な壁、"y": x＝c）の両側のノード idx（重なり最大）。"""
    side = []
    for sgn in (-1, 1):
        best = None
        for n in ctx["rooms"]:
            ov = 0.0
            for fl, (x0, y0, x1, y1) in n["rects"]:
                if fl != floor:
                    continue
                if axis == "x":
                    a0, a1, lo, hi = x0, x1, y0, y1
                else:
                    a0, a1, lo, hi = y0, y1, x0, x1
                edge = hi if sgn < 0 else lo
                if abs(edge - c) > tol:
                    continue
                ov = max(ov, min(a1, u1) - max(a0, u0))
            if ov > 0 and (best is None or ov > best[0]):
                best = (ov, n["idx"])
        if best is None:
            raise ValueError(f"開口 {label} {floor} {axis}{c} の{'南・西' if sgn < 0 else '北・東'}側の室が見つからない")
        side.append(best[1])
    return side


def contact_openings(ctx) -> list:
    """壁のない接触（辺の隙間 ≦ contact_gap_max）→ [dict(id, floor, i, j, w_mm, h_mm)]。"""
    om = ctx["p"]["open_model"]
    res = []
    rl = [(n["idx"], n["id"], fl, rc) for n in ctx["rooms"] for fl, rc in n["rects"]]
    for a in range(len(rl)):
        ia, na, fa, ra = rl[a]
        for b in range(a + 1, len(rl)):
            ib, nb, fb, rb = rl[b]
            if ia == ib or fa != fb:
                continue
            gx = max(rb[0] - ra[2], ra[0] - rb[2])
            gy = max(rb[1] - ra[3], ra[1] - rb[3])
            oy = min(ra[3], rb[3]) - max(ra[1], rb[1])
            ox = min(ra[2], rb[2]) - max(ra[0], rb[0])
            for gap, ov in ((gx, oy), (gy, ox)):
                if 0 <= gap <= om["contact_gap_max"] and ov > 0:
                    res.append(dict(id=f"接触（{na}↔{nb}）", floor=fa, i=min(ia, ib), j=max(ia, ib), w_mm=ov, h_mm=om["contact_h"]))
    return res


def open_list(ctx, layout) -> list:
    """開口の一覧 [dict(id, kind, floor, i, j, w_mm, h_mm, H)]（kind: 既存・接触・DC）。"""
    om = ctx["p"]["open_model"]
    h = ctx["base_h"]
    rows = []
    for e in existing_openings(h):
        i, j = _nodes_for(ctx, e["floor"], e["axis"], e["c"], e["u0"], e["u1"], om["wall_tol"], e["id"])
        rows.append(dict(id=e["id"], kind="既存", floor=e["floor"], i=min(i, j), j=max(i, j), w_mm=e["u1"] - e["u0"], h_mm=e["h"]))
    for e in contact_openings(ctx):
        rows.append(dict(e, kind="接触"))
    if layout == "v76":
        for d in ctx["p"]["door_changes"]:
            if d["after"] == "opening":
                i, j = _nodes_for(ctx, d["floor"], d["axis"], d["c"], d["u0"], d["u1"], om["wall_tol"], d["id"])
                rows.append(dict(id=d["id"], kind="DC", floor=d["floor"], i=min(i, j), j=max(i, j), w_mm=d["u1"] - d["u0"], h_mm=d["h"]))
    for r in rows:
        r["H"] = open_H(r["w_mm"], r["h_mm"], om)
        r["used"] = USE_CONTACT or r["kind"] != "接触"
    return rows


def open_pairs(ctx, layout, use_open) -> list:
    if not use_open:
        return []
    acc: dict = {}
    for r in open_list(ctx, layout):
        if not r["used"]:
            continue
        k = (r["i"], r["j"])
        a = acc.setdefault(k, [0.0, []])
        a[0] += r["H"]
        a[1].append(r["id"])
    return [(i, j, v[0], "open", "+".join(v[1])) for (i, j), v in sorted(acc.items())]


# ------------------------------------------------------------------ ケースの文脈（3.2）
_CC: dict = {}


def case_ctx(key, over=None) -> dict:
    over = over or {}
    ck = (key, tuple(sorted(over.items())))
    if ck in _CC:
        return _CC[ck]
    p = _apply_over(params(), over)
    if over and all(k.split(".")[0] in ("criteria", "coincident") for k in over):
        c = dict(case_ctx(key))
        c["p"] = p
        _CC[ck] = c
        return c
    cs = p["cases"][key]
    base = base_ctx()
    c = dict(base)
    c["_cache"] = {}
    c["p"] = p
    c["case_key"] = key
    c["base_h"] = base["h"]
    cfg = copy.deepcopy(base["cfg"])
    for z in cs.get("drop_zones", []):
        del cfg["zones"][z]
    for z, lst in cs.get("zones_override", {}).items():
        cfg["zones"][z] = [list(x) for x in lst]
    cfg["outage"]["priority"] = [z for z in cfg["outage"]["priority"] if z in cfg["zones"]]
    c["cfg"] = cfg
    REN = p["rename"]
    if cs["layout"] == "v76":
        rooms = []
        for r in base["h"].rooms:
            d = dict(vars(r))
            d["name"] = REN.get(r.name, r.name)
            rooms.append(types.SimpleNamespace(**d))
        c["h"] = _HouseProxy(base["h"], rooms)
    else:
        c["h"] = base["h"]
    rw = dict(base["room_w"])
    if cs["layout"] == "v76":
        for new in set(REN.values()):
            olds = [o for o, n in REN.items() if n == new]
            rw[new] = sum(base["room_w"].get(o, 0.0) for o in olds)
    c["room_w"] = rw
    c["rooms"] = V.room_model(c)
    c["layout"] = cs["layout"]
    c["_open"] = bool(cs["open"])
    c["_base"] = cs["base"]
    if cs["open"]:
        adj0 = V.adjacency(c)
        c["_cache"]["adj"] = list(adj0) + [(i, j, H, "open") for i, j, H, _, _ in open_pairs(c, cs["layout"], True)]
    zone_rows(c, cs["base"])
    _CC[ck] = c
    return c


def zone_rows(ctx, base) -> list:
    """V.zone_loads に開口の夏の項を足す（B 系・open のときだけ。行はキャッシュの dict をその場で更新）。"""
    rows = V.zone_loads(ctx, base)
    for r in rows:
        r.setdefault("cool_open_W", 0.0)
    if base != "B" or not ctx.get("_open"):
        return rows
    ind = ctx["hl"]["indoor"]
    t_sum = ind["t_sum"]
    sz = ctx["cfg"]["sizing"]
    Ts = V.unconditioned_temps(ctx, "B", "summer")["temps"]
    by_idx = {n["idx"]: n for n in ctx["rooms"]}
    id2idx = {n["id"]: n["idx"] for n in ctx["rooms"]}
    for r in rows:
        if not r["is_zone"] or r.get("open_cool_added"):
            continue
        ids = {id2idx[i] for i in r["nodes"]}
        add = 0.0
        for i, j, v, k in V.adjacency(ctx):
            if k != "open" or (i in ids) == (j in ids):
                continue
            o = j if i in ids else i
            nd = by_idx[o]
            if nd["conditioned"]:
                continue
            add += v * max(0.0, Ts[nd["id"]] - t_sum)
        r["cool_open_W"] = add
        r["cool_s_W"] += add
        r["cool_W"] += add
        r["req_kW"] = max(r["heat_W"] * sz["pull_up"], r["cool_W"] * sz["cool_margin"]) / 1000.0
        k, nu = V._select_unit(ctx, r["cool_W"] * sz["cool_margin"] / 1000.0, r["heat_W"] * sz["pull_up"] / 1000.0)
        kk = min(k, len(ctx["cfg"]["ac_classes"]) - 1)
        c_, hr, cost = ctx["cfg"]["ac_classes"][kk]
        r.update(unit_class=kk, unit_kw_cool=c_, unit_kw_heat=hr, n_units=nu, unit_cost_man=cost)
        r["open_cool_added"] = True
    return rows


# ------------------------------------------------------------------ 室内機のない居室（H6）・必須条件
def hab_noac(ctx) -> dict:
    zoned = {(fl, nm) for lst in ctx["cfg"]["zones"].values() for fl, nm in lst}
    cr = ctx["p"]["criteria"]
    res = dict(rooms={}, ok=True)
    if ctx.get("_base") != "B":
        return res
    tw = V.unconditioned_temps(ctx, "B", "winter")["temps"]
    ts = V.unconditioned_temps(ctx, "B", "summer")["temps"]
    for r in ctx["h"].rooms:
        if getattr(r, "habitable", False) and (r.floor, r.name) not in zoned:
            nid = f"{r.floor} {r.name}"
            ok_w = tw[nid] >= cr["t_hab_noac_min_w"]
            ok_s = ts[nid] <= cr["t_hab_noac_max_s"]
            res["rooms"][r.name] = dict(winter=tw[nid], summer=ts[nid], ok_w=ok_w, ok_s=ok_s)
            res["ok"] = res["ok"] and ok_w and ok_s
    return res


def _occ_windows(ctx):
    """ゾーンごとの在室の窓（予冷・予暖なし）{day: {zone: [[a,b],...]}}。"""
    ls = ctx["spec"]["lifestyle"]
    cfg = ctx["cfg"]
    out = {}
    for day in ("weekday", "holiday"):
        out[day] = {}
        for z in V.zones(ctx):
            names = [nm for _, nm in cfg["zones"][z]]
            wins = []
            for k, d in LS.LIGHT_SCHED.items():
                if any(nm in d["rooms"] for nm in names) and day in d:
                    wins += [tuple(w) for w in d[day]]
            if z in ("主寝室", "居室A", "居室D"):
                a, b = ls["night"]
                wins += [(a, 24.0), (0.0, b)]
            out[day][z] = V._union(wins)
    return out


def coincident_peak(ctx) -> dict:
    p = ctx["p"]["coincident"]
    cfg = ctx["cfg"]
    ind = ctx["hl"]["indoor"]
    dTs = PF.CLIMATE["t_sum"] - ind["t_sum"]
    rows = V.zone_loads(ctx, "A")
    zrows = {r["zone"]: r for r in rows if r["is_zone"]}
    rest = next(r for r in rows if not r["is_zone"])
    trans = sum((r["UA"] + r["H_inf"] + r["Hv"]) * dTs for r in rows)
    sol = V.room_solar_peak(ctx)
    solar = sol["total_peak"]
    wins = _occ_windows(ctx)
    guest_on = p["guest_rooms_occupied"]

    def occ(day, z, t):
        if z in ("居室B", "居室C") and not guest_on:
            return 0.0
        return 1.0 if any(a <= t < b for a, b in wins[day][z]) else 0.0

    rest_nodes = [n for n in ctx["rooms"] if not n["conditioned"]]
    light_rest = sum(ctx["room_w"].get(n["name"], 2.0 * n["area"]) for n in rest_nodes) * p["nonzone_light_factor"]
    best = None
    nsteps = int(round(24.0 / p["step_h"]))
    zn = {z: V.zone_nodes(ctx, z) for z in zrows}
    for day in ("weekday", "holiday"):
        for s in range(nsteps):
            t = s * p["step_h"]
            I = light_rest + sum(occ(day, z, t) * V._internal_W(ctx, z, zn[z]) for z in zrows)
            Lp = sum(occ(day, z, t) * V._latent_people_W(ctx, z) for z in zrows)
            if best is None or I + Lp > best[0] + 1e-9:
                best = (I + Lp, I, Lp, t, day)
    _, I, Lp, t_star, day_star = best
    vent_lat = sum(r["cool_l_W"] - V._latent_people_W(ctx, z) for z, r in zrows.items())
    cool_c = trans + solar + I + Lp + vent_lat
    heat = sum(r["heat_W"] for r in rows)
    cool_sum = sum(r["cool_W"] for r in rows)
    sysk = cfg["cases"]["A"]["systems_kw"]
    peak_c = max(heat, cool_c)
    # 系統別（参考。西＝重心 x＜5,400。systems_kw[0] を西と仮定）
    node_co = sol["node_coincident"]

    def cx(nodes):
        r0 = nodes[0]["rects"][0][1]
        return (r0[0] + r0[2]) / 2

    west = dict(cool=0.0, heat=0.0)
    east = dict(cool=0.0, heat=0.0)
    for z, r in zrows.items():
        tgt = west if cx(zn[z]) < 5400 else east
        tgt["cool"] += (r["UA"] + r["H_inf"] + r["Hv"]) * dTs + sum(node_co[n["id"]] for n in zn[z]) + occ(day_star, z, t_star) * (V._internal_W(ctx, z, zn[z]) + V._latent_people_W(ctx, z)) + (r["cool_l_W"] - V._latent_people_W(ctx, z))
        tgt["heat"] += r["heat_W"]
    for n in rest_nodes:
        tgt = west if cx([n]) < 5400 else east
        tgt["cool"] += (n["UA"] + n["H_inf"]) * dTs + node_co[n["id"]] + p["nonzone_light_factor"] * ctx["room_w"].get(n["name"], 2.0 * n["area"])
    nz = {n["id"] for z in zrows for n in zn[z]}
    for n in rest_nodes:
        tgt = west if cx([n]) < 5400 else east
        tgt["heat"] += 0.0
    tot_rest_heat = rest["heat_W"]
    # その他の室の暖房は重心で按分せず、UA+H_inf で配分
    uas = {n["id"]: n["UA"] + n["H_inf"] for n in rest_nodes}
    s_ua = sum(uas.values())
    for n in rest_nodes:
        tgt = west if cx([n]) < 5400 else east
        tgt["heat"] += tot_rest_heat * uas[n["id"]] / s_ua
    systems = dict(west=dict(peak_kW=max(west["cool"], west["heat"]) / 1000.0, cap_kW=sysk[0], ratio=max(west["cool"], west["heat"]) / 1000.0 / sysk[0]),
                   east=dict(peak_kW=max(east["cool"], east["heat"]) / 1000.0, cap_kW=sysk[1], ratio=max(east["cool"], east["heat"]) / 1000.0 / sysk[1]))
    return dict(cool_sum=cool_sum, cool_c=cool_c, parts=dict(transmission=trans, solar=solar, internal=I, latent_people=Lp, vent_latent=vent_lat), t_star=t_star,
                day_star=day_star, heat=heat, H3c=bool(sum(sysk) >= peak_c / 1000.0 - 1e-9), systems=systems)


def gates_v76(ctx, key) -> dict:
    base = ctx["_base"]
    g = dict(V.gates(ctx, base))
    if base == "A":
        g["H3c"] = coincident_peak(ctx)["H3c"]
    g["H6"] = True if base == "A" else bool(hab_noac(ctx)["ok"])
    return g


# ------------------------------------------------------------------ ケースの結果（3.5）
_CR: dict = {}


def _mix(ctx, base):
    if base == "A":
        return "全館 2 系統（5.6＋7.1kW）"
    cnt: dict = {}
    for r in V.zone_loads(ctx, "B"):
        if r["is_zone"]:
            cnt[r["unit_kw_cool"]] = cnt.get(r["unit_kw_cool"], 0) + r["n_units"]
    if V.mech_heat(ctx, "B")["measure_key"] == "ac":
        cnt[2.2] = cnt.get(2.2, 0) + 1
    return "・".join(f"{k:g}×{v}" for k, v in sorted(cnt.items(), reverse=True))


def case_result(key, over=None) -> dict:
    ck = (key, tuple(sorted((over or {}).items())))
    if ck in _CR:
        return _CR[ck]
    ctx = case_ctx(key, over)
    p = ctx["p"]
    cs = p["cases"][key]
    base = cs["base"]
    zone_rows(ctx, base)
    vc = V.vent_check(ctx, base)
    res = V.simulate_case(ctx, base)
    k = V.costs(ctx, base, res)
    an = res["annual"]["items"]
    og = V.outage_units(ctx, base)
    ml = V.mech_layout(ctx, base)
    mh = V.mech_heat(ctx, base)
    pn = V.panel_check(ctx, base)
    zl = V.zone_loads(ctx, base)
    r = dict(case=key, label=cs["label"], layout=cs["layout"], open=cs["open"], base=base, ctx=ctx)
    if base == "B":
        n_ac, _ = V._units_total(ctx, "B")
        ps = V.pipe_summary(ctx, "B")
        rows_p = V.pipe_routes(ctx, "B")
        r.update(n_zones=len(V.zones(ctx)), n_units=n_ac, n_desica=vc["B"]["n_desica"], n_equip=n_ac + vc["B"]["n_desica"],
                 pen=dict(rc_wall=ps["rc_wall"], slab=ps["slab"], roof=ps["roof"]), pipe_len=sum(x["L"] for x in rows_p))
        ut = V.unconditioned_temps(ctx, "B", "winter")
        hn = hab_noac(ctx)
        cand = {n: t for n, t in ut["temps"].items() if n.split(" ", 1)[-1] not in hn["rooms"]}
        mz = min(cand, key=cand.get)
        r.update(min_temp=cand[mz], min_room=mz)
        r["measures"] = ut["measures"]
        r["hab"] = hn
    else:
        n_sys = len(ctx["cfg"]["cases"]["A"]["systems_kw"])
        r.update(n_zones=len(V.zones(ctx)), n_units=0, n_desica=vc["A"]["n_desica"], n_equip=n_sys + vc["A"]["n_desica"], pen=dict(rc_wall=0, slab=0, roof=0), pipe_len=0.0,
                 min_temp=None, min_room="", measures=[], hab=dict(rooms={}, ok=True))
    r["unit_mix"] = _mix(ctx, base)
    r["Q_design"] = vc["Q_design"]
    r["kwh"] = dict(heat=an["heat"], cool=an["cool"], hum=an["hum"], dehum=an["dehum"], fan=an["vent"] + an["fan"], aux=an["aux"] + an["purifier"], total=sum(an.values()))
    r.update(d_yen=res["d_yen"], initial=k["initial_total"], init_lo=k["initial_lo"], init_hi=k["initial_hi"], maint=k["maint_year"], elec_man=k["elec_man_year"],
             total30=k["total30"], total15=k["total15"], initial_items=k["initial"])
    r["outage"] = {w: og["by_weather"][w]["n_units"] for w in ("zero", "cloudy", "avg")}
    r["outage_rooms_cloudy"] = list(og["by_weather"]["cloudy"]["rooms"])
    r["cloudy_units"] = og["by_weather"]["cloudy"]["n_units"]
    r["mc4"], r["mc5"], r["panel_opt"] = pn["mc4_circuits"], pn["mc5_circuits"], pn["option"]
    r["mech_W"] = mh["Q_W"]
    r["free_m2"] = ml["free_floor_m2"]
    r["gates"] = gates_v76(ctx, key)
    r["zl"] = zl
    _CR[ck] = r
    return r


# ------------------------------------------------------------------ 判定（8 章）
def _gate_ok(row, h3):
    g = row["gates"]
    use = {kk: v for kk, v in g.items() if kk not in ("H3", "H3c")}
    if row["case"] in ("S3", "A0") or "H3c" in g:
        use["H3" if h3 == "strict" else "H3c"] = g["H3" if h3 == "strict" else "H3c"]
    else:
        use["H3"] = g["H3"]
    return use


def decide_v76(rows, cfg, h3="strict") -> dict:
    tie_pct = cfg["decision"]["tie_pct"]
    cands = [r for r in rows if r["case"] in cfg["candidates"]]
    ok, rej = [], []
    for r in cands:
        use = _gate_ok(r, h3)
        bad = [k for k, v in use.items() if not v]
        if bad:
            rej.append((r["case"], bad))
        else:
            ok.append(r)
    rej_s = [f"{c}（{'・'.join(b)} 不合格）" for c, b in rej]
    if not ok:
        return dict(case=None, reason=["必須条件をすべて満たす案がない"], tie=False, margin_pct=None, ranking=[], rejected=rej_s)
    reason = []
    if rej_s:
        reason.append("必須条件を満たさない案: " + "・".join(rej_s))
    if len(ok) == 1:
        reason.append(f"必須条件を満たす案は {ok[0]['case']} だけ")
        return dict(case=ok[0]["case"], reason=reason, tie=False, margin_pct=None, ranking=[ok[0]["case"]], rejected=rej_s)
    ok.sort(key=lambda r: (r["total30"], r["case"]))
    best, second = ok[0], ok[1]
    margin = (second["total30"] - best["total30"]) / second["total30"] * 100.0
    ranking = [r["case"] for r in ok]
    if margin >= tie_pct:
        reason.append(f"30 年総費用が最小（次点との差 {margin:.1f}% ≧ {tie_pct}%）")
        return dict(case=best["case"], reason=reason, tie=False, margin_pct=margin, ranking=ranking, rejected=rej_s)
    reason.append(f"30 年総費用の差 {margin:.1f}% は {tie_pct}% 未満で、仮定の幅の内（同等）")
    pick = None
    for kk, lab, sgn in (("n_equip", "機器台数（少ない方）", -1), ("cloudy_units", "停電の曇天で運転できる台数", 1), ("free_m2", "機械室の床の空き面積", 1)):
        a, b = best[kk], second[kk]
        if abs(a - b) > 1e-9:
            pick = best if (a - b) * sgn > 0 else second
            reason.append(f"{lab}: {best['case']}＝{a:g}・{second['case']}＝{b:g} → {pick['case']}")
            break
        reason.append(f"{lab}は同じ（{a:g}）")
    if pick is None:
        pick = best
        reason.append("すべて同じ → 30 年総費用が小さい方")
    return dict(case=pick["case"], reason=reason, tie=True, margin_pct=margin, ranking=ranking, rejected=rej_s)


def simplify_verdict(rows, rec, baseline) -> dict:
    tie = params()["decision"]["tie_pct"]
    by = {r["case"]: r for r in rows}
    b = by[baseline]
    if rec["case"] is None:
        return dict(kind=1, text="扉廃止後に必須条件を満たす案がなく、簡略化はできない")
    r = by[rec["case"]]
    d = r["total30"] - b["total30"]
    pct = d / b["total30"] * 100.0
    if r["n_equip"] < b["n_equip"]:
        if d <= 0:
            return dict(kind=2, text=f"簡略化できる（機器 {b['n_equip']}→{r['n_equip']} 台・30 年 {d:+,.0f} 万円）")
        return dict(kind=3, text=f"台数は減る（機器 {b['n_equip']}→{r['n_equip']} 台）が 30 年総費用は増える（{d:+,.0f} 万円）")
    if r["n_equip"] == b["n_equip"]:
        within = "仮定の幅の内" if abs(pct) < tie else "仮定の幅を超える"
        return dict(kind=4, text=f"機器の台数・構成は変わらず、空調の簡略化はできない（差は 30 年 {d:+,.0f} 万円＝S0 比 {pct:+.1f}%。tie_pct {tie}% 未満なら仮定の幅の内: {within}）")
    return dict(kind=5, text=f"機器が増える（{b['n_equip']}→{r['n_equip']} 台）")


# ------------------------------------------------------------------ 副作用: 音（11.1）
def _rect_of(h, floor, name):
    return next(tuple(r.rect) for r in h.rooms if r.floor == floor and r.name == name)


def _shared(a, b, tol=300.0):
    gx = max(b[0] - a[2], a[0] - b[2])
    gy = max(b[1] - a[3], a[1] - b[3])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    ox = min(a[2], b[2]) - max(a[0], b[0])
    if 0 <= gx <= tol and oy > 0:
        return oy / 1000.0
    if 0 <= gy <= tol and ox > 0:
        return ox / 1000.0
    return 0.0


def _surf(rects):
    a = sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects) / 1e6
    per = sum(2 * ((r[2] - r[0]) + (r[3] - r[1])) for r in rects) / 1000.0
    return 2 * a + per * CEIL_M


def Rc_comp(parts) -> float:
    """合成透過損失 dB。parts＝[(面積 m², R dB)]。R が None の要素は理想（透過 0）。"""
    S = sum(s for s, _ in parts)
    tau = sum(s * (0.0 if R is None else 10 ** (-R / 10.0)) for s, R in parts)
    return float("inf") if tau <= 0 else -10 * math.log10(tau / S)


def L2_room(L1, Rc, S_part, A2) -> float:
    return max(0.0, L1 - Rc + 10 * math.log10(S_part / A2))     # 拡散音場の簡易式が負になる場合は 0dB で打ち切る（差異欄に記載）


def L_sum(ls) -> float:
    return 10 * math.log10(sum(10 ** (x / 10.0) for x in ls))


def verdict_db(L, target, tol) -> str:
    if L <= target + 1e-9:
        return "適合"
    if L <= target + tol + 1e-9:
        return "要確認"
    return "不合格"


def sound_model() -> dict:
    p = params()
    sp = p["sound"]
    R, al = sp["R"], sp["alpha"]
    tol = sp["tol_db"]
    h = base_ctx()["h"]
    T = _rect_of(h, "2F", "シアター")
    F = _rect_of(h, "2F", "前室（音響ロック）")
    K = _rect_of(h, "2F", "機材収納（シアター）")
    E = _rect_of(h, "2F", "廊下（東）")
    D = _rect_of(h, "2F", "居室D")
    M = (F[0], F[1], K[2], K[3])
    mechr = _rect_of(h, "2F", "機械室")
    cw = _rect_of(h, "2F", "廊下（西）")
    lib = _rect_of(h, "2F", "図書室")
    ex = existing_openings(h)
    e_open_E = sum((o["u1"] - o["u0"]) * o["h"] / 1e6 for o in ex if o["floor"] == "2F" and "廊下（東）" in o["id"])
    cw_open = sum((o["u1"] - o["u0"]) * o["h"] / 1e6 for o in ex if o["floor"] == "2F" and "廊下（西）" in o["id"])
    L1 = 100.0

    def wall_parts(length_m, door_w, door_R, rest_R, door_h=2.0):
        S = length_m * CEIL_M
        sd = door_w * door_h
        return S, [(S - sd, rest_R), (sd, door_R)]

    out = {}
    aF = al["前室"] * _surf([F])
    aK = al["機材"] * _surf([K])
    aE = al["廊下"] * _surf([E]) + e_open_E
    aD = al["寝室"] * _surf([D])
    Y3len = _shared(F, E)
    # --- 現行
    S1, pt1 = wall_parts(_shared(T, F), 1.0, R["Ts-50"], R["D-55"])
    Rc1 = Rc_comp(pt1)
    A2F = aF + 2.0
    LF1 = L2_room(L1, Rc1, S1, A2F)
    S2, pt2 = wall_parts(_shared(T, K), 0.8, R["wood"], R["D-55"])
    Rc2 = Rc_comp(pt2)
    LK = L2_room(L1, Rc2, S2, aK)
    S3 = _shared(F, K) * CEIL_M
    LF2 = L2_room(LK, R["D-50"], S3, A2F)
    LF = L_sum([LF1, LF2])
    S4, pt4 = wall_parts(Y3len, 1.0, R["Ts-40"], R["RC"])
    Rc4 = Rc_comp(pt4)
    LE0 = L2_room(LF, Rc4, S4, aE)
    # --- v7.6
    aM = al["合併室"] * _surf([M]) + 2.0
    Sm, ptm = wall_parts(_shared(T, M), 0.8, R["Ts-50"], R["D-55"])
    Rcm = Rc_comp(ptm)
    LM = L2_room(L1, Rcm, Sm, aM)
    Sy = Y3len * CEIL_M
    pty = [(Sy - 2.0, R["RC"]), (2.0, R["opening"])]
    Rcy = Rc_comp(pty)
    LE1 = L2_room(LM, Rcy, Sy, aE)
    # 参考: 扉を R20（格上げしない）／理想の扉
    LMw = L2_room(L1, Rc_comp([(Sm - 1.6, R["D-55"]), (1.6, R["wood"])]), Sm, aM)
    LEw = L2_room(LMw, Rcy, Sy, aE)
    LMi = L2_room(L1, Rc_comp([(Sm - 1.6, R["D-55"])] + [(1.6, None)]), Sm, aM)
    LEi = L2_room(LMi, Rcy, Sy, aE)
    # 廊下（東）→居室D
    Sd, ptd = wall_parts(_shared(E, D), 0.8, R["wood"], R["D-50"])
    Rcd = Rc_comp(ptd)
    LD0 = L2_room(LE0, Rcd, Sd, aD)
    LD1 = L2_room(LE1, Rcd, Sd, aD)
    # 図書室（機械室 → 廊下（西）→ 図書室）
    Sm1 = _shared(mechr, cw) * CEIL_M
    ptm1 = [(Sm1 - 2.2, R["D-55"]), (1.0 * 2.2, R["Ts-35"])]
    Rm1 = Rc_comp(ptm1)
    aCW0 = al["廊下"] * _surf([cw]) + cw_open
    aCW1 = aCW0 + 3.2
    aLib = al["図書室"] * _surf([lib])
    LCW0 = L2_room(sp["mech_db"], Rm1, Sm1, aCW0)
    LCW1 = L2_room(sp["mech_db"], Rm1, Sm1, aCW1)
    Sl = _shared(cw, lib) * CEIL_M
    Rl0 = Rc_comp([(Sl - 3.2, R["D-50"]), (3.2, R["wood"])])
    Rl1 = Rc_comp([(Sl - 3.2, R["D-50"]), (3.2, R["opening"])])
    LL0 = L2_room(LCW0, Rl0, Sl, aLib)
    LL1 = L2_room(LCW1, Rl1, Sl, aLib)
    tgt_c = CORRIDOR_TARGET_DB
    rows = [
        dict(state="現行", path="シアター →［x5,375 の 前室部：D-55＋Ts-50］→ 前室 ＋ 機材 →［D-50］→ 前室 →［Y3 RC＋Ts-40］→ 廊下（東）", room="廊下（東）", L=LE0, target=tgt_c, ref=True),
        dict(state="v7.6", path="シアター →［x5,375 全長：D-55＋Ts-50 W800］→ 合併室 →［開口 W1,000＋RC 残り］→ 廊下（東）", room="廊下（東）", L=LE1, target=tgt_c, ref=True),
        dict(state="v7.6（DC-6 を格上げしない・参考）", path="同上で扉 R20", room="廊下（東）", L=LEw, target=tgt_c, ref=True),
        dict(state="v7.6（扉を理想の遮音・参考）", path="同上で扉の透過 0", room="廊下（東）", L=LEi, target=tgt_c, ref=True),
        dict(state="現行", path="シアター → 前室（Ts-50・D-55）", room="前室", L=LF, target=None, ref=True),
        dict(state="v7.6", path="シアター → 合併室", room="合併室", L=LM, target=None, ref=True),
        dict(state="現行", path="廊下（東）→［扉 R20＋D-50］→ 居室D", room="居室D", L=LD0, target=sp["bedroom_target_db"], ref=False),
        dict(state="v7.6", path="廊下（東）→［扉 R20＋D-50］→ 居室D", room="居室D", L=LD1, target=sp["bedroom_target_db"], ref=False),
        dict(state="現行", path=f"機械室 {sp['mech_db']}dB →［D-55＋MD-1 Ts-35］→ 廊下（西）→［D-50＋扉 2 枚 R20］→ 図書室", room="図書室", L=LL0, target=sp["library_target_db"], ref=False),
        dict(state="v7.6", path=f"機械室 {sp['mech_db']}dB →［D-55＋MD-1 Ts-35］→ 廊下（西）→［D-50＋開口 2 か所］→ 図書室", room="図書室", L=LL1, target=sp["library_target_db"], ref=False),
    ]
    for r in rows:
        r["verdict"] = verdict_db(r["L"], r["target"], tol) if r["target"] is not None else "—"
        r["note"] = SOUND_NOTE if r["room"] == "廊下（東）" else ""
    out["rows"] = rows
    out["L_corr_now"], out["L_corr_v76"] = LE0, LE1
    out["L_src_max"] = L1 - (LE1 - tgt_c)
    out["ideal_door_corr"] = LEi
    out["wood_door_corr"] = LEw
    out["lib_chain"] = dict(L_cw_now=LCW0, L_cw_v76=LCW1)
    out["rc_door"] = dict(Rc_now=Rc1, Rc_v76=Rcm)
    out["note"] = SOUND_NOTE
    return out


# ------------------------------------------------------------------ 防煙・避難・採光（11.2）
def stair_delta(h) -> dict:
    sw = HLG.stair_walk(h)
    w0, e0 = sw["walk"]["シアター"], sw["escape"]["シアター"]
    dd = -abs(12600 - 9100) + abs(12600 - 11700) + abs(11700 - 9100)
    return dict(walk=w0, walk_v76=w0 + dd / 1000.0, escape=e0, escape_v76=e0 + dd / 1000.0, delta=dd / 1000.0)


def smoke_daylight(h) -> dict:
    p = params()
    hang = {d["id"]: 2800 - d["h"] for d in p["door_changes"] if d["after"] == "opening"}
    req = h.spec["requirements"]
    lib = next(r for r in h.rooms if r.floor == "2F" and r.name == "図書室")
    cw = next(r for r in h.rooms if r.floor == "2F" and r.name == "廊下（西）")
    g = h.room_windows(lib)
    A1 = getattr(lib, "daylight_area", lib.area)
    k, ratio = req["daylight_k"], req["daylight_ratio"]
    single = g * k / (A1 * ratio)
    comb = g * k / ((A1 + cw.area) * ratio)
    return dict(hang=hang, hang_min=p["smoke"]["hanging_wall_min"], hang_ok=all(v >= p["smoke"]["hanging_wall_min"] for v in hang.values()), daylight_single=single, daylight_combined=comb,
                glass=g, lib_area=A1, cw_area=cw.area)


# ------------------------------------------------------------------ 収納ラック（11.3）
def _dewpoint(T, rh):
    a, b = 17.62, 243.12
    g = math.log(rh / 100.0) + a * T / (b + T)
    return b * g / (a - g)


def rack_moisture(ctx) -> dict:
    p = ctx["p"]
    mo = p["moisture"]
    T = V.unconditioned_temps(ctx, "B", "winter")["temps"]["1F ランドリー"]
    U = ctx["spec"]["building"]["u_wall"]
    T_out = PF.CLIMATE["t_win"]
    Td = _dewpoint(T, mo["rh_laundry_w"])
    Ts = T - U * (T - T_out) / mo["h_i"]
    Tss = T - U * (T - T_out) / mo["h_i_stagnant"]
    shelf = 3.1 * p["rack"]["shelf_depth"] / 1000.0 * p["rack"]["tiers"]
    mg = Tss - Td
    if mg < 0:
        verdict = "結露のおそれ"
    elif mg < 2.0:
        verdict = "余裕が小さい（要確認）"
    else:
        verdict = "結露しない見込み"
    return dict(T_laundry=T, dew=Td, Ts=Ts, Ts_stagnant=Tss, margin=Ts - Td, margin_stagnant=mg, shelf_m2=shelf, verdict=verdict)


# ------------------------------------------------------------------ 建具・間仕切りの増減（6 章）
def door_cost() -> dict:
    c = params()["door_costs"]
    items = [
        ("DC-1・DC-2 木製扉 2 枚→開口", -c["wood_door"] * 2 + c["opening_frame"] * 2),
        ("DC-3 遮音ドア Ts-50 を撤去し LGS で塞ぐ（1.0m）", -c["ts50"] + c["lgs_per_m"] * 1.0),
        ("DC-4 LGS D-50 撤去（1.575m）", -c["lgs_per_m"] * 1.575),
        ("DC-5 遮音ドア Ts-40 を撤去し開口に", -c["ts40"] + c["opening_frame"]),
        ("DC-6 木製扉→遮音ドア Ts-50", -c["wood_door"] + c["ts50"]),
        ("DC-7 木製扉→開口（収納ラック 3.1m）", -c["wood_door"] + c["opening_frame"] + c["rack_per_m"] * 3.1),
    ]
    return dict(items=items, total=sum(v for _, v in items))


# ------------------------------------------------------------------ LEGAL への影響（9.2）・壁量
def wall_struct(h) -> dict:
    wq = HLG.wall_quantity(h)
    st = PF.seismic(h)["stories"]
    return dict(rows=[(f, a, L, rate) for (f, a), (L, rate) in sorted(wq.items())], ecc={f"{f} {a}": v["ecc"] for (f, a), v in st.items()})


def legal_impact(h) -> list:
    sd = stair_delta(h)
    sm = smoke_daylight(h)
    snd = sound_model()
    sc_now = HLG.swing_conflicts(h, "2F")
    removed = {("x", 3775), ("x", 5375)}
    n_now = len(sc_now[0]) + len(sc_now[1])
    sw = [(nm) for nm, poly, w, op in HLG.swing_polys(h, "2F")]
    n_rm = sum(1 for nm, poly, w, op in HLG.swing_polys(h, "2F") if (w.axis, w.c) in removed and (round(op.u0) in (1200, 3400, 8600)))
    ws = wall_struct(h)
    f = SOUND_NOTE
    rows = [
        ("ブリーフ", "シアター 14 畳＋前室（音響ロック）: 前室（扉 2 枚）を維持・前室 3.5〜5.0m²", "前室 3.62m²・扉 2 枚", "合併室 6.61（6.77）m²・扉 1 枚", "要件の変更が要る（施主指示 v7.6 で更新）"),
        ("遮音", "シアター↔隣接の非居室（廊下（東））", f"約 {snd['L_corr_now']:.0f}dB（前室の Ts-50・Ts-40 で緩衝）", f"約 {snd['L_corr_v76']:.0f}dB", f"参考値。{f}"),
        ("遮音", "隣室の防音（寝室・図書室が音源と直接接しない）", "図書室｜廊下（西）は扉 2 枚", "常時開口 2 か所", "接しない条件は保つ（機械室とは廊下を挟む）。図書室の背景音は 11.1 の値"),
        ("単体規定", "2F 歩行距離（stair_walk）シアター", f"{sd['walk']:.1f}m（避難窓まで {sd['escape']:.1f}m）", f"{sd['walk_v76']:.1f}m（避難窓まで {sd['escape_v76']:.1f}m）", "変わらない"),
        ("単体規定", "排煙（2 階）・防煙区画", "居室ごと", "図書室の開口上 垂れ壁 800", "垂れ壁 ≧500 を不燃で作れば区画は保てる（要確認）"),
        ("単体規定", "採光（図書室）", f"{sm['daylight_single']:.2f} 倍", f"単独 {sm['daylight_single']:.2f} 倍／廊下（西）と 1 室とみなす場合 {sm['daylight_combined']:.2f} 倍", "適合"),
        ("単体規定", "シックハウスの換気（令 20 条の 8）", "廊下・水回りを通気上一体", "同じ（扉のアンダーカット不要に）", "変わらない"),
        ("構造", "壁量・偏心率", "・".join(f"{a}{b} {L:.1f}m/{r:.1f}cm/m²" for a, b, L, r in [(x[0], x[1], x[2], x[3]) for x in ws["rows"]]), "同じ（RC の開口寸法は不変、他は LGS）", "変わらない"),
        ("平面", "開き戸の軌跡の干渉（swing_conflicts・2F）", f"{n_now} 件", f"{n_now}（扉 {n_rm} 枚減・DC-6 は同寸。増えない）", "増えない"),
    ]
    return [dict(区分=a, 項目=b, 現行=c, v76=d, 判定の見込み=e) for a, b, c, d, e in rows]


# ------------------------------------------------------------------ 感度（12 章）
SENS = [("K0", "中央", {}), ("K1", "open_model.dT_ref＝0.5", {"open_model.dT_ref": 0.5}), ("K2", "open_model.dT_ref＝2.0", {"open_model.dT_ref": 2.0}),
        ("K3", "室内機のない居室の冬の下限 18℃", {"criteria.t_hab_noac_min_w": 18.0}), ("K4", "来客あり（居室B・C も同時在室）", {"coincident.guest_rooms_occupied": True})]


def _rows_for(over):
    return [case_result(k, over) for k in params()["candidates"]]


def sensitivity() -> list:
    out = []
    p = params()
    for sid, label, over in SENS:
        rows = _rows_for(over)
        by = {r["case"]: r for r in rows}
        d1 = decide_v76(rows, p, "strict")
        d2 = decide_v76(rows, p, "coincident")
        s2 = by["S2"]
        zl = next(r for r in s2["zl"] if r["zone"] == "図書室")
        hn = by["S1"]["hab"]["rooms"].get("図書室", {})
        out.append(dict(id=sid, label=label, s1_lib_winter=hn.get("winter"), s1_lib_summer=hn.get("summer"), s1_h6=by["S1"]["gates"]["H6"],
                        s2_unit=f"{zl['unit_kw_cool']:g}kW×{zl['n_units']}", s3_cool_c=coincident_peak(by["S3"]["ctx"])["cool_c"] / 1000.0,
                        s3_h3c=coincident_peak(by["S3"]["ctx"])["H3c"], dec=d1["case"], dec_ref=d2["case"]))
    return out


# ------------------------------------------------------------------ 集計
_COL: dict = {}


def collect() -> dict:
    if "d" in _COL:
        return _COL["d"]
    p = params()
    D = {"p": p}
    D["rows"] = {k: case_result(k) for k in p["cases"]}
    base = D["rows"][p["baseline"]]
    for r in D["rows"].values():
        r["d30"] = r["total30"] - base["total30"]
    cand_rows = [D["rows"][k] for k in p["candidates"]]
    D["decision"] = decide_v76(cand_rows, p, "strict")
    D["decision_ref"] = decide_v76(cand_rows, p, "coincident")
    all_rows = list(D["rows"].values())
    D["verdict"] = simplify_verdict(all_rows, D["decision"], p["baseline"])
    D["verdict_ref"] = simplify_verdict(all_rows, D["decision_ref"], p["baseline"])
    D["coin"] = {k: coincident_peak(D["rows"][k]["ctx"]) for k in ("A0", "S3")}
    h = base_ctx()["h"]
    D["sound"] = sound_model()
    D["stair"] = stair_delta(h)
    D["smoke"] = smoke_daylight(h)
    D["rack"] = {k: rack_moisture(D["rows"][k]["ctx"]) for k in ("S0", "S1", "S2")}
    D["cost_door"] = door_cost()
    D["legal"] = legal_impact(h)
    D["struct"] = wall_struct(h)
    D["sens"] = sensitivity()
    D["opens"] = open_list(D["rows"]["S1"]["ctx"], "v76")
    D["opens_v69"] = open_list(D["rows"]["S0o"]["ctx"], "v69")
    _COL["d"] = D
    return D


# ------------------------------------------------------------------ CSV
def _r(x, nd=1):
    return round(float(x), nd)


def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def _ok(b):
    return "○" if b else "×"


def csv_tables() -> dict:
    D = collect()
    p = D["p"]
    out = {}
    cols = ["ケース", "ラベル", "間取り", "開口の結合", "方式", "ゾーン数", "室内機台数", "機種の内訳", "デシカ台数", "機器台数", "Q_design m3/h", "暖房kWh", "冷房kWh", "加湿kWh", "除湿kWh", "送風kWh", "補助kWh", "合計kWh",
            "電気代 S66比 円/年", "初期 万円", "初期 -30%", "初期 +30%", "維持 万円/年", "30年 万円", "Δ30年（S0比）万円", "新設貫通 RC壁", "新設貫通 2Fスラブ", "新設貫通 RF", "配管長合計 m",
            "停電運転台数 日射ゼロ", "停電運転台数 曇天", "停電運転台数 晴天平均", "停電曇天で運転できる室", "MC-4 回路", "MC-5 回路", "盤の案", "機械室の発熱 W", "非空調室の冬の最低 ℃", "最低の室",
            "H1", "H2", "H3", "H3c（同時ピーク）", "H4", "H5", "H6", "推奨（本判定）", "参考推奨（同時ピーク）"]
    rows = []
    for k, r in D["rows"].items():
        g = r["gates"]
        rows.append({"ケース": k, "ラベル": r["label"], "間取り": r["layout"], "開口の結合": "あり" if r["open"] else "なし", "方式": r["base"], "ゾーン数": r["n_zones"], "室内機台数": r["n_units"], "機種の内訳": r["unit_mix"],
                     "デシカ台数": r["n_desica"], "機器台数": r["n_equip"], "Q_design m3/h": _r(r["Q_design"], 0), "暖房kWh": _r(r["kwh"]["heat"], 0), "冷房kWh": _r(r["kwh"]["cool"], 0), "加湿kWh": _r(r["kwh"]["hum"], 0),
                     "除湿kWh": _r(r["kwh"]["dehum"], 0), "送風kWh": _r(r["kwh"]["fan"], 0), "補助kWh": _r(r["kwh"]["aux"], 0), "合計kWh": _r(r["kwh"]["total"], 0), "電気代 S66比 円/年": _r(r["d_yen"], 0),
                     "初期 万円": _r(r["initial"], 1), "初期 -30%": _r(r["init_lo"], 1), "初期 +30%": _r(r["init_hi"], 1), "維持 万円/年": _r(r["maint"], 2), "30年 万円": _r(r["total30"], 1),
                     "Δ30年（S0比）万円": _r(r["d30"], 1), "新設貫通 RC壁": r["pen"]["rc_wall"], "新設貫通 2Fスラブ": r["pen"]["slab"], "新設貫通 RF": r["pen"]["roof"], "配管長合計 m": _r(r["pipe_len"], 1),
                     "停電運転台数 日射ゼロ": r["outage"]["zero"], "停電運転台数 曇天": r["outage"]["cloudy"], "停電運転台数 晴天平均": r["outage"]["avg"], "停電曇天で運転できる室": "・".join(r["outage_rooms_cloudy"]),
                     "MC-4 回路": r["mc4"], "MC-5 回路": r["mc5"], "盤の案": r["panel_opt"] or "", "機械室の発熱 W": _r(r["mech_W"], 0),
                     "非空調室の冬の最低 ℃": "" if r["min_temp"] is None else _r(r["min_temp"], 1), "最低の室": r["min_room"],
                     "H1": _ok(g["H1"]), "H2": _ok(g["H2"]), "H3": _ok(g["H3"]), "H3c（同時ピーク）": _ok(g["H3c"]) if "H3c" in g else "", "H4": _ok(g["H4"]), "H5": _ok(g["H5"]), "H6": _ok(g["H6"]),
                     "推奨（本判定）": 1 if D["decision"]["case"] == k else 0, "参考推奨（同時ピーク）": 1 if D["decision_ref"]["case"] == k else 0})
    out["v76_cases.csv"] = (cols, rows)
    # zones
    cols = ["ケース", "ゾーン", "面積m2", "暖房W", "冷房W", "開口の夏の項W", "要求kW", "室内機"]
    rows = []
    for k, r in D["rows"].items():
        for z in r["zl"]:
            u = "" if not z["is_zone"] or z["unit_kw_cool"] is None else f"{z['unit_kw_cool']:g}kW×{z['n_units']}"
            rows.append({"ケース": k, "ゾーン": z["zone"], "面積m2": _r(z["area"], 2), "暖房W": _r(z["heat_W"], 0), "冷房W": _r(z["cool_W"], 0), "開口の夏の項W": _r(z.get("cool_open_W", 0.0), 0),
                         "要求kW": _r(z["req_kW"], 2), "室内機": u})
    out["v76_zones.csv"] = (cols, rows)
    # temps
    names = []
    for k, r in D["rows"].items():
        if r["base"] != "B":
            continue
        for n in r["ctx"]["rooms"]:
            if not n["conditioned"] and n["id"] not in names:
                names.append(n["id"])
    bk = [k for k, r in D["rows"].items() if r["base"] == "B"]
    cols = ["室"] + [f"{k} {s}" for k in bk for s in ("冬℃", "夏℃")]
    tw = {k: V.unconditioned_temps(D["rows"][k]["ctx"], "B", "winter")["temps"] for k in bk}
    ts = {k: V.unconditioned_temps(D["rows"][k]["ctx"], "B", "summer")["temps"] for k in bk}
    ren = p["rename"]

    def has(k, nid):
        return nid in tw[k]
    rows = []
    cand = list(names)
    for nid in cand:
        row = {"室": nid}
        for k in bk:
            row[f"{k} 冬℃"] = _r(tw[k][nid], 1) if has(k, nid) else ""
            row[f"{k} 夏℃"] = _r(ts[k][nid], 1) if has(k, nid) else ""
        rows.append(row)
    out["v76_temps.csv"] = (cols, rows)
    # openings
    cols = ["id", "種別", "階", "ノード対", "W mm", "H mm", "H_open W/K", "扉があった場合の扉の熱貫流 W/K", "比（開口/扉）"]
    rows = []
    du = p["door_u"]["wood"]
    for lab, lst, ctxk in (("S0o", D["opens_v69"], "S0o"), ("S1", D["opens"], "S1")):
        nodes = D["rows"][ctxk]["ctx"]["rooms"]
        for o in lst:
            dd = o["w_mm"] * 2000 / 1e6 * du if o["kind"] == "DC" else None
            rows.append({"id": f"{lab}:{o['id']}", "種別": o["kind"] + ("" if o["used"] else "（結合に不使用）"), "階": o["floor"], "ノード対": f"{nodes[o['i']]['id']}↔{nodes[o['j']]['id']}", "W mm": _r(o["w_mm"], 0), "H mm": _r(o["h_mm"], 0),
                         "H_open W/K": _r(o["H"], 1), "扉があった場合の扉の熱貫流 W/K": "" if dd is None else _r(dd, 2), "比（開口/扉）": "" if dd is None else _r(o["H"] / dd, 1)})
    out["v76_openings.csv"] = (cols, rows)
    cols = ["状態", "経路", "受音室", "L dB", "目標 dB", "判定", "扱い"]
    rows = [{"状態": r["state"], "経路": r["path"], "受音室": r["room"], "L dB": _r(r["L"], 1), "目標 dB": "" if r["target"] is None else r["target"], "判定": r["verdict"], "扱い": r["note"] or "参考"} for r in D["sound"]["rows"]]
    out["v76_sound.csv"] = (cols, rows)
    cols = ["区分", "項目", "現行", "v7.6", "判定の見込み"]
    out["v76_legal.csv"] = (cols, [{"区分": r["区分"], "項目": r["項目"], "現行": r["現行"], "v7.6": r["v76"], "判定の見込み": r["判定の見込み"]} for r in D["legal"]])
    cols = ["ID", "変更", "S1 図書室 冬℃", "S1 H6", "S2 図書室ゾーンの室内機", "S3 cool_c kW", "S3 H3c", "本判定", "参考判定"]
    rows = [{"ID": s["id"], "変更": s["label"], "S1 図書室 冬℃": "" if s["s1_lib_winter"] is None else _r(s["s1_lib_winter"], 1), "S1 H6": _ok(s["s1_h6"]), "S2 図書室ゾーンの室内機": s["s2_unit"],
             "S3 cool_c kW": _r(s["s3_cool_c"], 2), "S3 H3c": _ok(s["s3_h3c"]), "本判定": s["dec"] or "なし", "参考判定": s["dec_ref"] or "なし"} for s in D["sens"]]
    out["v76_sensitivity.csv"] = (cols, rows)
    return out


def write_csvs(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    for fn, (cols, rows) in csv_tables().items():
        with open(d / fn, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", restval="")
            w.writeheader()
            w.writerows(rows)


# ------------------------------------------------------------------ グラフ
def _plt():
    return V._plt()


def graph_plan(path: Path):
    plt, G = _plt()
    from matplotlib.patches import Rectangle
    h = base_ctx()["h"]
    p = params()
    fig, axs = plt.subplots(1, 2, figsize=(14, 7.6), facecolor="white", gridspec_kw=dict(width_ratios=[1.0, 0.9]))

    def draw(ax, floor, lim):
        x0, y0, x1, y1 = lim
        for w in h.walls:
            if w.floor != floor or w.cat not in ("wall", "partition"):
                continue
            t = w.t
            if w.axis == "x":
                r = (w.a, w.c - t / 2, w.b, w.c + t / 2)
            else:
                r = (w.c - t / 2, w.a, w.c + t / 2, w.b)
            if r[2] < x0 or r[0] > x1 or r[3] < y0 or r[1] > y1:
                continue
            col = "#8a8a8a" if w.mat == "concrete" else "#d4d4d4"
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc=col, ec="none", zorder=1))
        for rm in h.rooms:
            if rm.floor != floor:
                continue
            a, b, c, d = rm.rect
            if c < x0 or a > x1 or d < y0 or b > y1:
                continue
            ax.add_patch(Rectangle((a, b), c - a, d - b, fc="none", ec="#555555", lw=0.6, zorder=2))
            ax.text((a + c) / 2, (b + d) / 2, rm.name, fontsize=6.5, ha="center", va="center", color="#333333", zorder=3)
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_color("#c2c2c2")

    draw(axs[0], "2F", (-200, -200, 12800, 12400))
    draw(axs[1], "1F", (-200, 7000, 5500, 12400))
    axs[0].set_title("2F（変更箇所。本番の間取り v6.9 は不変）", loc="left", color=G.INK, fontsize=11)
    axs[1].set_title("1F 西列北（x0〜5,400・y7,100〜12,300）", loc="left", color=G.INK, fontsize=11)
    GRN, RED, ORG = "#1a9850", "#d73027", "#f28c00"
    for d in p["door_changes"]:
        ax = axs[0] if d["floor"] == "2F" else axs[1]
        u0, u1, c = d["u0"], d["u1"], d["c"]
        if d["axis"] == "x":
            xs, ys = [u0, u1], [c, c]
            tx, ty = (u0 + u1) / 2, c
        else:
            xs, ys = [c, c], [u0, u1]
            tx, ty = c, (u0 + u1) / 2
        if d["after"] == "opening":
            ax.plot(xs, ys, color=GRN, lw=4, zorder=5)
            ax.text(tx, ty + (350 if d["axis"] == "x" else 0), f"{d['id']} 開口 W{int(u1 - u0)}", color=GRN, fontsize=7.5, ha="center", va="bottom", zorder=6, fontweight="bold")
        elif d["after"] == "wall":
            ax.plot(xs, ys, color=RED, lw=4, zorder=5)
            ax.text(tx, ty - 350, f"{d['id']} 扉を壁で塞ぐ", color=RED, fontsize=7.5, ha="center", va="top", zorder=6, fontweight="bold")
        elif d["after"] == "removed":
            ax.plot(xs, ys, color=RED, lw=2.4, ls="--", zorder=5)
            ax.text(tx + 150, ty, f"{d['id']} LGS 撤去", color=RED, fontsize=7.5, ha="left", va="center", zorder=6, fontweight="bold")
        else:
            ax.add_patch(Rectangle((u0, c - 150), u1 - u0, 300, fc="none", ec=ORG, lw=2, zorder=5))
            ax.text(tx, ty + 300, f"{d['id']} Ts-50", color=ORG, fontsize=7.5, ha="center", va="bottom", zorder=6, fontweight="bold")
        if d["after"] in ("opening", "wall") and "Ts" in d["before"] or d["id"] in ("DC-1", "DC-2", "DC-7"):
            ax.plot([tx - 200, tx + 200], [ty - 200, ty + 200], color=RED, lw=1.2, zorder=6)
            ax.plot([tx - 200, tx + 200], [ty + 200, ty - 200], color=RED, lw=1.2, zorder=6)
    # 合併室・収納ラック
    axs[0].add_patch(Rectangle((8300, 5425), 4300, 1575, fc="none", ec=GRN, hatch="///", lw=0.5, zorder=4))
    axs[0].text(10450, 6750, "前室・機材（シアター）6.61m²", fontsize=7.5, ha="center", color="#116633", zorder=6)
    axs[1].add_patch(Rectangle((100, 8650), 3300, 1000, fc="none", ec=GRN, hatch="///", lw=0.5, zorder=4))
    axs[1].text(1750, 9150, "収納ラック（ランドリー）3.30m²", fontsize=7.5, ha="center", color="#116633", zorder=6)
    # 動線
    axs[0].annotate("", xy=(11700, 6200), xytext=(9100, 7900), arrowprops=dict(arrowstyle="->", color="#2c5aa0", lw=1.6), zorder=7)
    axs[0].text(9500, 8250, "廊下 → 合併室 → シアター（扉 1 枚）", fontsize=7.5, color="#2c5aa0", zorder=7)
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def graph_cases(path: Path):
    plt, G = _plt()
    D = collect()
    ks = ["S0", "S0o", "S1", "S2", "S3"]
    fig, ax = plt.subplots(figsize=(11, 5.6), facecolor="white")
    G._style(ax, grid="x")
    vals = [D["rows"][k]["total30"] for k in ks]
    mx = max(vals)
    for i, k in enumerate(ks):
        r = D["rows"][k]
        y = len(ks) - 1 - i
        bad = [kk for kk, v in _gate_ok(r, "strict").items() if not v] if k in D["p"]["candidates"] else []
        col = "#b5b5b5" if bad else ("#257de0" if D["decision"]["case"] == k else "#6f9fd8")
        ax.barh(y, r["total30"], color=col, height=0.6)
        t = f"{r['total30']:,.0f} 万円  機器 {r['n_equip']} 台"
        if bad:
            t += f"  {'・'.join(bad)} 不合格"
        if D["decision"]["case"] == k:
            t += "  推奨"
        ax.text(r["total30"] + mx * 0.01, y, t, va="center", fontsize=10, color=G.INK)
    ax.set_yticks(range(len(ks)))
    ax.set_yticklabels([f"{k}  {D['rows'][k]['label'][:22]}" for k in ks][::-1])
    ax.set_xlim(0, mx * 1.55)
    ax.set_xlabel("30 年総費用 万円（空調のみ。建具の増減は別掲・finance 未反映）")
    ax.set_title("扉廃止後のケース別 30 年総費用（v7.6・仮定 ±30%）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def graph_temps(path: Path):
    plt, G = _plt()
    D = collect()
    bk = ["S0", "S0o", "S1", "S2"]
    rooms = ["2F 図書室", "2F 廊下（西）", "階段", "2F 廊下（東）", "2F 前室（音響ロック）", "2F 前室・機材（シアター）", "2F 機材収納（シアター）", "1F 収納（脱衣）", "1F 収納ラック（ランドリー）", "1F ランドリー", "1F トイレ（手洗い付）", "2F トイレ（手洗い付）"]
    cols = {"S0": "#888888", "S0o": "#e0a030", "S1": "#d73027", "S2": "#257de0"}
    tw = {k: V.unconditioned_temps(D["rows"][k]["ctx"], "B", "winter")["temps"] for k in bk}
    shown = [r for r in rooms if any(r in tw[k] for k in bk)]
    fig, ax = plt.subplots(figsize=(11, 6.4), facecolor="white")
    G._style(ax, grid="x")
    for i, rm in enumerate(shown):
        y = len(shown) - 1 - i
        for j, k in enumerate(bk):
            if rm in tw[k]:
                ax.plot([tw[k][rm]], [y + (j - 1.5) * 0.14], "o", color=cols[k], ms=6)
    for j, k in enumerate(bk):
        ax.text(0.99, 0.02 + j * 0.05, k, transform=ax.transAxes, ha="right", color=cols[k], fontsize=10, fontweight="bold")
    ax.axvline(18, color=G.MUTED, ls="--", lw=1)
    ax.axvline(20, color=G.INK, ls=":", lw=1)
    ax.text(18, len(shown) - 0.3, "非空調 18℃", fontsize=8.5, ha="right", color=G.MUTED)
    ax.text(20, len(shown) - 0.3, "居室 20℃", fontsize=8.5, ha="left", color=G.INK)
    ax.set_yticks(range(len(shown)))
    ax.set_yticklabels(shown[::-1])
    ax.set_xlabel("冬の推定温度 ℃（外気 −4℃・定常）。S1 の 図書室 は室内機なし")
    ax.set_title("主要な室の冬の推定温度（ケース別・v7.6）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def graph_sound(path: Path):
    plt, G = _plt()
    D = collect()
    rows = [r for r in D["sound"]["rows"] if r["room"] in ("廊下（東）", "居室D", "図書室") and "参考" not in r["state"]]
    fig, ax = plt.subplots(figsize=(11, 5.4), facecolor="white")
    G._style(ax, grid="x")
    for i, r in enumerate(rows):
        y = len(rows) - 1 - i
        ax.barh(y, r["L"], color="#d73027" if r["state"] == "v7.6" else "#888888", height=0.6)
        ax.text(r["L"] + 0.8, y, f"{r['L']:.0f}dB", va="center", fontsize=10, color=G.INK)
    ax.axvline(35, color=G.INK, ls="--", lw=1)
    ax.text(35.5, len(rows) - 0.4, "廊下の目標 35dB（参考・度外視）", fontsize=8.5, color=G.INK)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{r['state']}  →{r['room']}" for r in rows][::-1])
    ax.set_xlim(0, 60)
    ax.set_xlabel("推定音圧 dB（シアター 100dB・機械室 65dB。簡易式・側路伝搬なし）")
    ax.set_title("音の簡易推定（シアターの遮音はユーザー判断で度外視・参考値）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def write_graphs(docs: Path):
    graph_plan(docs / "hvac_v76_plan.png")
    graph_cases(docs / "hvac_v76_cases.png")
    graph_temps(docs / "hvac_v76_temps.png")
    graph_sound(docs / "hvac_v76_sound.png")


# ------------------------------------------------------------------ 文書
def _tbl(head, rows):
    L = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    for r in rows:
        L.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(L)


ASSUMPTIONS = [
    ("A1", "前室｜シアターの扉（DC-3）は開口にせず壁で塞ぐ（「経由する扉は 1 枚」を満たし、シアターを廊下に直結させないため）"),
    ("A2", "残る 1 枚（DC-6、旧機材収納｜シアター、現行は遮音等級なし）を遮音ドア Ts-50 に格上げ。位置・W800・開き勝手は現行のまま"),
    ("A3", "ランドリーの収納は前面を W3,100×H2,000 の開口（扉なしラック）にし、両端 100 の袖壁と上部 800 の垂れ壁を残す。室名 `収納ラック（ランドリー）`"),
    ("A4", "室モデルでは撤去した LGS（DC-4）の帯 0.16m² を合併室に足さない（建物全体の合計を変えない）"),
    ("A5", "開口の結合は cd 0.6・ΔT 1.0K・T 293.15K で線形化、k_open 1.0。壁のない接触は高さ 2,800 の開口とみなす"),
    ("A6", "既存の開口（廊下どうし等）にも同じ結合を入れたケース S0o を公平な基準とする。扉は閉じている（v7.5 の R-4 の扉開放は見込まない）"),
    ("A7", "換気量の Q_legal_all の除外規則は v7.5 のまま（名前に「収納」を含む室を除外。合併室は含む）"),
    ("A8", "音は拡散音場の簡易式・側路伝搬なし・R と α は代表値（2 章の sound）。シアターの遮音はユーザー判断で度外視"),
    ("A9", "室内機のない居室の基準は冬 20℃ 以上・夏 28℃ 以下"),
    ("A10", "A の同時ピークは日射（建物最大時刻）と内部発熱（在室の時間帯の最大）を別々に最大化して足す。来客なし。廊下等の照明は 0.5 倍"),
    ("A11", "建具・間仕切りの増減の単価（木製扉 8・Ts-40 35・Ts-50 45・開口枠 2・LGS 1.0/m・ラック 5/m 万円）。空調費用とは別掲"),
    ("A12", "収納ラック: 棚 奥行 600・5 段、冬のランドリー 70%RH、表面熱伝達 9（物の陰 3）W/m²K"),
    ("A13", "費用・効率・運転時間・停電・機械室の仮定は v7.5（`hvac_v75`）のまま"),
]

UNCONFIRMED = [
    ("V1", "開口の空気の結合（cd・ΔT・家具の影響）は簡易式", "図書室・廊下の温度、S1 の成否、S2 の容量", "竣工後の実測・CFD"),
    ("V2", "シアターの遮音（側路伝搬・扉の実性能・合併室の吸音）", "参考値。ユーザー判断で度外視", "必要になれば音響設計者・実測"),
    ("V3", "再生音圧の上限（約 92dB）の運用", "ユーザー判断で度外視（対応不要）", "—"),
    ("V4", "図書室の開口上の垂れ壁を防煙壁として扱えるか（不燃・500 以上）", "防煙区画", "確認検査機関"),
    ("V5", "図書室＋廊下を採光・換気上 1 室とみなすか", "採光の倍率", "確認検査機関"),
    ("V6", "同時使用の扱い（全館空調の容量判定の基準）", "A の H3 と参考判定", "空調設計者・メーカー"),
    ("V7", "合併室を機材置場として使うときの発熱（AV ラック PD2-05）と通路幅", "合併室の温度・通行", "機材の選定"),
    ("V8", "収納ラックの棚の割付・物の量", "収納量", "施主確認"),
    ("V9", "本番化（9.3）の時期", "図面・LEGAL・3D", "施主確認後"),
    ("V10", "v7.5 の U1〜U14（デシカ・見積・換気量の根拠など）は未解決のまま", "全ケース", "v7.5 の 12 章"),
]


def _case_unit(r):
    return r["unit_mix"]


def _conclusion_lines(D):
    d, v = D["decision"], D["verdict"]
    L = [f"**推奨は {d['case'] or 'なし'}**（本判定: {'；'.join(d['reason'])}）。", f"簡略化の答え: {v['text']}。"]
    dr = D["decision_ref"]
    if dr["case"] != d["case"]:
        L.append(f"参考判定（A の容量判定を同時ピークで行う）の推奨は {dr['case'] or 'なし'}（{'；'.join(dr['reason'])}）。本判定と違う理由は A の容量判定の扱い（同時使用）であって、扉の廃止ではない。参考判定の答え: {D['verdict_ref']['text']}。")
    else:
        L.append(f"参考判定（同時ピーク）の推奨も {dr['case'] or 'なし'}で本判定と同じ。")
    L.append(f"シアターの遮音（廊下（東）の推定 {D['sound']['L_corr_now']:.0f}→{D['sound']['L_corr_v76']:.0f}dB）は {SOUND_NOTE}。")
    return L


DEVIATIONS = [
    "ユーザーの追加指示（本人の発言）により、シアターの遮音（廊下側の推定約 41〜45dB・目標 35dB）を合否条件・推奨判定・「要確認」の結論から外した。仕様 11.1 の「不合格なら結論に『要確認』と対策案を必ず書く」は適用せず、計算値は参考値として残し「ユーザー判断で度外視」と明記した（対策案は書かない。V2・V3 も同扱い）。`decide_v76` の必須条件は元々 H1〜H6 のみで音を含まない。",
    "建具・間仕切りの増減の合計: 仕様 6 章の目安「約 −41 万円」は式の和（−44.1 万円）と合わない（仕様の足し算の誤り）。式どおりの値を採用した。",
    "音の目標（廊下 35dB）は spec.yaml の `hvac_v76.sound` に無いため、コードの定数 `CORRIDOR_TARGET_DB` とした（spec.yaml は仕様の追記のまま変更していない）。",
    "室名を付け替えた照明 W（room_w）は、元の名前のキーを残したまま新しい名前のキーを足した（LifeLine 側の照明スケジュールが元の名前で引くため。二重計上にならない）。",
    "壁のない接触（仕様 3.3 の (b)：玄関土間↔式台↔玄関ホール・廊下（北）↔階段など 5 か所、各 H 520〜1,090W/K）は列挙して `v76_openings.csv` に出したが、**熱の結合には使っていない**（`USE_CONTACT=False`）。使うと v7.5 の補助暖房の算式（非空調室の不足熱量＝H_tot×(20−T)）が結合で膨らみ、S0o が 1,843.9 万円（目安 1,590〜1,610 を外れ、H4 不合格）・S1 が 2,260.9 万円（補助 8,161kWh）になる（S2 は 1,550.6 万円で目安内）。使わない場合は S0o 1,600.0・S1 の図書室 冬 17.6℃・S2 の図書室ゾーン 暖房 864W／冷房 791W で目安の幅に収まる。目安は接触を入れない試作と整合するため、接触なしを採った。",
    "壁・開口の結合の対象室は、重なり最大の 1 ノードを採る（仕様 3.3）。",
    "A の系統別の同時ピーク（参考）は、systems_kw[0]＝西系統（5.6kW）と仮定。その他の室の暖房は UA＋H_inf で按分。",
    "音の簡易モデルの『他の開口』の吸音は、廊下（東）の既存の常時開口（廊下（北）↔廊下（東））と、合併室の DC-5 開口、図書室の廊下（西）側の開口（v7.6 は DC-1・2 の 3.2m² を含む）を面積 1 の吸音として加えた。",
    "音の簡易式 `L2` が負になる場合（居室D・現行の図書室）は 0dB で打ち切った（仕様は上限 L1 のみを規定）。",
    "壁・開口の結合の対象室の列挙で、各開口の両側は 1 ノードずつ。S1・S2 の機器台数は室内機＋デシカで数え、A は系統 2＋デシカ 1＝3 台とした（仕様 3.5）。",
    "既存テストの基準（作業前に実測）と、作業後の failed・errors の node id の集合の比較は最終報告に記載。",
]

DRAWING_DIFF = [
    "ユーザーが提示した 2F・1F の平面図（「想定の 2 階、1 階」）と、本番の間取り（v6.9）・仕様書の前提を見比べた。",
    "**シアター**: 図ではシアター 22.5m²（13.9 畳）の北側（廊下・トイレの南）に、前室・機材収納の区画（仕様の前提: 前室 3.62m²＋機材収納 2.99m²、扉 2 枚）が部屋として描かれておらず、室名の記載もない。本番の間取りでは `シアター` 22.47m² と別に `前室（音響ロック）`・`機材収納（シアター）` がある。図は前室・機材収納を描いていないか、すでに合併・簡略化した状態を表している可能性がある。**どちらが想定かは確認できないため、仕様書（前室と機材収納の合併室＋扉 1 枚）のとおり実装し、本番の間取りは変更していない。**",
    "**図書室**: 図の位置（2F 南西・18.9m²（11.6 畳）・AW-2・AW-12）は本番（18.85m²）と一致。廊下（西）との間の扉は図では判別できない（DC-1・2 の扉の有無は図からは確認できない）。",
    "**機械室**: 図の位置（2F 西・図書室の北・10.8m²）は本番（10.79m²）と一致。",
    "**ランドリー・収納（脱衣）**: 図の 1F のランドリー 7.0m²・浴室 8.1m²・洗面・脱衣 6.4m² は本番と一致。ランドリーに面する収納（脱衣）3.30m²（DC-7 の対象）は図に室として描かれていない（図では収納の表示は PS 脇の 0.9m²・0.4m² のみ）。",
    "以上の差異は、図が簡略化された表現であるか、図が別の（扉・区画の簡略化後の）想定であるかのいずれかで、本書では確認できない。施主確認の事項として V9 とあわせて残す。",
]


def build_md() -> str:
    D = collect()
    p = D["p"]
    R = D["rows"]
    L = []
    A = L.append
    base = R["S0"]
    rec = D["decision"]["case"]
    A("# v7.6 扉の廃止と空調の簡略化の試算")
    A("")
    A("`python3 src/hvac_v76.py --write` で生成（手書きなし）。数値は `docs/hvac/v76_*.csv` と一致。【仮定】±30%・メーカー見積なし。**finance 未反映**。**本番の間取り（v6.9）・図面・3D は変更・再生成なし**（`dist/render/render_log.json` の `stale_note_v76`）。")
    A("")
    A("## 1. 依頼と解釈")
    A("")
    A("依頼（原文）: 「図書室は扉を排除して、常時開口しているものとします。シアターは前室と機材室を合併し、現行の前室とシアターをつなぐ扉を排除し、前室と廊下をつなぐ扉を排除します。これにより、老化から現機材室を経由してシアターに到達する構造になり、通過する扉は1枚です。ランドリーに面する収納の扉を排除し、扉のない収納ラックとして考えるものとします。これにより空調を簡略化できるか試算してください」。「老化」は「廊下」の誤変換として扱う。")
    A("")
    A("廊下（東）2F は x＞9,850 に届かないため、廊下から機材室へ直接の入口は作れない。廊下 →（Y3 の既存 RC 開口 W1,000）→ 合併室（旧前室の位置を通って旧機材室側へ）→ 旧機材室｜シアターの扉 → シアター、で通過する扉は 1 枚になる。")
    A("")
    A(_tbl(["ID", "階", "壁", "位置 u", "現行", "v7.6"], [[d["id"], d["floor"], f"{d['wall']}（{d['axis']}{d['c']}）", f"{d['u0']}〜{d['u1']}", d["before"], d["after"] if d["after"] in ("opening", "wall", "removed") else d["after"]] for d in p["door_changes"]]))
    A("")
    A("本版は試算であり、本番の間取り（`building.layout: v6.9`・`layout_v69.py`・`house.py`）は変えない。変更は `spec.yaml` の `hvac_v76.door_changes` のデータとして持つ。理由: (1) 本番化は LEGAL・照明・コンセント・内装・3D に大きく波及する、(2) `house_legal.stair_walk` 等が `前室（音響ロック）` の名前と `Ts-40` を前提にしており、差し替えると既存テストが落ちる。")
    A("")
    A("## 2. 扉・開口の変更と差分図")
    A("")
    A("![差分図](hvac_v76_plan.png)")
    A("")
    A("- 合併室 `前室・機材（シアター）`: 内法 6.61m²（撤去した LGS の帯を足すと 6.77m²）。DC-6 の遮音ドア Ts-50 が唯一の扉。")
    A(f"- 収納ラック（ランドリー）: 3.30m²。棚面積 {D['rack']['S1']['shelf_m2']:.1f}m²（前面 3.1m×奥行 {p['rack']['shelf_depth']}mm×{p['rack']['tiers']} 段）。")
    A("")
    A("## 3. 空調ゾーンへの影響の整理")
    A("")
    A("シアター・LDK・ジム・寝室は扉が残るので、**空調ゾーンどうしが空気的に一体になる組は無い**。一体になるのは 図書室＋廊下（西）・ホール・階段、合併室＋廊下（東）、ランドリー＋収納ラック。合併室・収納ラック・廊下は非空調のまま。")
    A("")
    A("## 4. 開口の空気の結合モデル")
    A("")
    om = p["open_model"]
    A(f"`Q＝3600·(cd/3)·W·√(g·H³·ΔT/T)`、`H_open＝0.34·Q·k_open`（cd {om['cd']}・ΔT {om['dT_ref']}K・T {om['T_ref']}K）。W0.8×H2.0 → {open_H(800, 2000, om):.1f}W/K、W1.0×H2.0 → {open_H(1000, 2000, om):.1f}W/K、W3.1×H2.0 → {open_H(3100, 2000, om):.1f}W/K。")
    A("")
    A("**扉の廃止の熱的な効果は『扉の板の断熱を失う』ことではなく『空気がほぼ自由に行き来する』ことで**、図書室は廊下・ホール・階段とほぼ一体になる。")
    A("")
    cols, rws = csv_tables()["v76_openings.csv"]
    A(_tbl(cols, [[r[c] for c in cols] for r in rws if r["id"].startswith("S1:")]))
    A("")
    A("## 5. ケースの定義")
    A("")
    A(_tbl(["ケース", "間取り", "開口の結合", "方式", "内容"], [[k, p["cases"][k]["layout"], "あり" if p["cases"][k]["open"] else "なし", p["cases"][k]["base"], p["cases"][k]["label"]] for k in p["cases"]]))
    A("")
    A("## 6. 室別負荷と室内機")
    A("")
    for k in ("S0o", "S1", "S2"):
        A(f"### {k}")
        A("")
        A(_tbl(["ゾーン", "面積 m²", "暖房 W", "冷房 W", "うち開口の夏の項 W", "要求 kW", "室内機"],
               [[z["zone"], _f(z["area"], 1), _f(z["heat_W"]), _f(z["cool_W"]), _f(z.get("cool_open_W", 0.0)), _f(z["req_kW"], 2), f"{z['unit_kw_cool']:g}kW×{z['n_units']}"] for z in R[k]["zl"] if z["is_zone"]]))
        A("")
    A("## 7. 非空調室・室内機のない居室の温度")
    A("")
    keys = ["2F 図書室", "2F 廊下（西）", "階段", "2F 廊下（東）", "2F 前室（音響ロック）", "2F 前室・機材（シアター）", "2F 機材収納（シアター）", "1F 収納（脱衣）", "1F 収納ラック（ランドリー）", "1F ランドリー", "1F トイレ（手洗い付）", "2F トイレ（手洗い付）"]
    bk = ["S0", "S0o", "S1", "S2"]
    tw = {k: V.unconditioned_temps(R[k]["ctx"], "B", "winter")["temps"] for k in bk}
    ts = {k: V.unconditioned_temps(R[k]["ctx"], "B", "summer")["temps"] for k in bk}
    rows = []
    for nid in keys:
        if any(nid in tw[k] for k in bk):
            rows.append([nid] + [f"{tw[k][nid]:.1f}／{ts[k][nid]:.1f}" if nid in tw[k] else "—" for k in bk])
    A(_tbl(["室（冬／夏 ℃）"] + bk, rows))
    A("")
    h6 = R["S1"]["hab"]["rooms"].get("図書室")
    if h6:
        A(f"S1（図書室の室内機なし）の図書室は冬 **{h6['winter']:.1f}℃**・夏 {h6['summer']:.1f}℃。基準は冬 {p['criteria']['t_hab_noac_min_w']:.0f}℃ 以上・夏 {p['criteria']['t_hab_noac_max_s']:.0f}℃ 以下で、H6 は {'合格' if R['S1']['gates']['H6'] else '不合格'}。")
    A("")
    A("![温度](hvac_v76_temps.png)")
    A("")
    A("補助暖房の対策（冬 18℃ 未満の非空調室）:")
    A("")
    A(_tbl(["ケース", "対策の件数", "費用 万円", "kWh/年"], [[k, len(R[k]["measures"]), _f(sum(m["cost_man"] for m in R[k]["measures"]), 1), _f(sum(m["kwh_year"] for m in R[k]["measures"]))] for k in bk]))
    A("")
    A("## 8. 年間電力・費用・30 年総費用")
    A("")
    ks = list(R)
    A(_tbl(["ケース", "室内機", "機器台数", "年間 kWh", "電気代 S66 比 円/年", "初期 万円", "初期 ±30%", "維持 万円/年", "30 年 万円", "Δ30 年（S0 比）"],
           [[k, f"{R[k]['n_units']}台（{R[k]['unit_mix']}）", R[k]["n_equip"], _f(R[k]["kwh"]["total"]), f"{R[k]['d_yen']:+,.0f}", _f(R[k]["initial"], 1), f"{_f(R[k]['init_lo'])}〜{_f(R[k]['init_hi'])}", _f(R[k]["maint"], 2), _f(R[k]["total30"], 1), f"{R[k]['d30']:+,.1f}"] for k in ks]))
    A("")
    A("![ケース](hvac_v76_cases.png)")
    A("")
    A("建具・間仕切りの増減（空調の費用とは別掲・各ケース共通・万円。単価は仮定 A11）:")
    A("")
    A(_tbl(["項目", "増減 万円"], [[n, f"{v:+.1f}"] for n, v in D["cost_door"]["items"]] + [["**合計**", f"**{D['cost_door']['total']:+.1f}**"]]))
    A("")
    A("## 9. 停電・機械室の発熱・MC-4/MC-5・配管と貫通")
    A("")
    A(_tbl(["ケース", "停電で運転できる台数（日射ゼロ／曇天／晴天平均）", "曇天で運転できる室", "MC-4／MC-5 回路", "盤の案", "機械室の発熱 W", "新設貫通 RC 壁／スラブ／RF", "配管長 m"],
           [[k, f"{R[k]['outage']['zero']}／{R[k]['outage']['cloudy']}／{R[k]['outage']['avg']}", "・".join(R[k]["outage_rooms_cloudy"]), f"{R[k]['mc4']}／{R[k]['mc5']}", R[k]["panel_opt"], _f(R[k]["mech_W"]),
             f"{R[k]['pen']['rc_wall']}／{R[k]['pen']['slab']}／{R[k]['pen']['roof']}", _f(R[k]["pipe_len"], 1)] for k in ks]))
    A("")
    A("## 10. 全館空調 A の再判定")
    A("")
    ca, cs = D["coin"]["A0"], D["coin"]["S3"]
    A(_tbl(["ケース", "Σ冷房（strict）kW", "同時ピーク cool_c kW", "Σ暖房 kW", "H3（strict）", "H3c（同時）", "系統 5.6kW の比", "系統 7.1kW の比"],
           [[k, _f(c["cool_sum"] / 1000, 2), _f(c["cool_c"] / 1000, 2), _f(c["heat"] / 1000, 2), _ok(R[k]["gates"]["H3"]), _ok(c["H3c"]), _f(c["systems"]["west"]["ratio"], 2), _f(c["systems"]["east"]["ratio"], 2)] for k, c in (("A0", ca), ("S3", cs))]))
    A("")
    pr = cs["parts"]
    A(f"S3 の同時ピークの内訳（W）: 貫流・すき間・換気の顕熱 {pr['transmission']:.0f}・日射 {pr['solar']:.0f}・内部発熱 {pr['internal']:.0f}・人の潜熱 {pr['latent_people']:.0f}・換気の潜熱 {pr['vent_latent']:.0f}（{cs['day_star']} {cs['t_star']:.1f} 時）。日射の時刻と内部発熱の時刻を別々に最大化しているので、なお安全側。")
    A(f"S3 と A0 の Σ冷房の差は {abs(cs['cool_sum'] - ca['cool_sum']) / ca['cool_sum'] * 100:.2f}%、cool_c の差は {abs(cs['cool_c'] - ca['cool_c']) / ca['cool_c'] * 100:.2f}%（扉の廃止は A にほとんど効かない）。")
    A("")
    A("## 11. 判定と推奨")
    A("")
    for ln in _conclusion_lines(D):
        A("- " + ln)
    A("")
    A(_tbl(["ケース", "30 年 万円", "機器台数", "H1", "H2", "H3", "H3c", "H4", "H5", "H6"],
           [[k, _f(R[k]["total30"], 1), R[k]["n_equip"]] + [(_ok(R[k]["gates"][g]) if g in R[k]["gates"] else "—") for g in ("H1", "H2", "H3", "H3c", "H4", "H5", "H6")] for k in p["candidates"]]))
    A("")
    A("## 12. 副作用")
    A("")
    A("### 12.1 音（簡易モデル・参考値）")
    A("")
    A(f"**シアターの遮音は {SOUND_NOTE}。** 以下は計算結果を残した参考値で、合否・推奨・結論には入れない。")
    A("")
    snd = D["sound"]
    A(_tbl(["状態", "受音室", "L dB", "目標", "判定", "扱い"], [[r["state"], r["room"], f"{r['L']:.1f}", "" if r["target"] is None else r["target"], r["verdict"], "参考（度外視）" if r["note"] else ""] for r in snd["rows"]]))
    A("")
    A(f"（参考）再生音圧の上限 {snd['L_src_max']:.0f}dB、扉を理想にしても廊下 {snd['ideal_door_corr']:.0f}dB、DC-6 を格上げしない場合 {snd['wood_door_corr']:.0f}dB。図書室は機械室 65dB から現行 {snd['rows'][8]['L']:.0f}dB → v7.6 {snd['rows'][9]['L']:.0f}dB（目標 30dB 以下）。居室D は {snd['rows'][6]['L']:.0f}→{snd['rows'][7]['L']:.0f}dB。")
    A("")
    A("![音](hvac_v76_sound.png)")
    A("")
    sd, sm = D["stair"], D["smoke"]
    A("### 12.2 防煙・避難・採光")
    A("")
    A(f"- シアターの歩行距離 {sd['walk']:.1f}→{sd['walk_v76']:.1f}m、避難窓まで {sd['escape']:.1f}→{sd['escape_v76']:.1f}m（差 {sd['delta']:.2f}m）。")
    A(f"- 新設開口の垂れ壁 {'・'.join(f'{k} {v:.0f}mm' for k, v in sm['hang'].items())}（≧{sm['hang_min']}）。不燃（LGS＋石膏ボード）で作れば防煙区画は維持（令 126 条の 2。確認検査機関に要確認）。")
    A(f"- 採光（図書室）単独 {sm['daylight_single']:.2f} 倍、廊下（西）と 1 室とみなした場合 {sm['daylight_combined']:.2f} 倍（いずれも ≧1）。")
    A("- 換気: 図書室の給気は開口から廊下へ抜け、扉のアンダーカット・ガラリは不要。シアターは Ts-50 1 枚で気密のまま。")
    A("")
    A("### 12.3 ランドリーの収納ラック")
    A("")
    A(_tbl(["ケース", "冬のランドリー ℃", "露点 ℃（70%RH）", "外壁の室内側表面 ℃", "物の陰 ℃", "余裕 K（陰）", "判定"],
           [[k, f"{v['T_laundry']:.1f}", f"{v['dew']:.1f}", f"{v['Ts']:.1f}", f"{v['Ts_stagnant']:.1f}", f"{v['margin_stagnant']:.1f}", v["verdict"]] for k, v in D["rack"].items()]))
    A("")
    A("棚面積・見た目・排湿: 洗濯乾燥機の排湿が直接当たる位置には布物を置かない。洗剤・タオル等は箱・かごで揃える。配管・PS・点検口・コンセントは収納の矩形内に無く影響なし。")
    A("")
    A("## 13. 図面・LEGAL への影響")
    A("")
    A(_tbl(["図面", "更新内容（採用・本番化したとき）"], [["A-04（2F 平面）", "DC-1・2 の扉記号を開口に、DC-3 を壁に、DC-4 の LGS 撤去と室名、DC-5 を開口、DC-6 を遮音ドア Ts-50"], ["A-03（1F 平面）", "DC-7 の扉を開口（W3,100）・室名 `収納ラック（ランドリー）`"],
                                       ["I-04・E-05・E-09", "合併室の家具・照明（前室 100lx）・コンセント PD2-05 の室名"], ["A-03M", "CH-5（前室の天井点検口「音響ロックのため気密」）の注記"], ["3D（GLB・OBJ・3D DXF・IFC）・CG", "再生成不可（環境の制約）→ stale 記録"]]))
    A("")
    A(_tbl(["区分", "項目", "現行", "v7.6", "判定の見込み"], [[r["区分"], r["項目"], r["現行"], r["v76"], r["判定の見込み"]] for r in D["legal"]]))
    A("")
    A("本番化の手順（本版では行わない）: `src/layout_v76.py`（`layout_v69` を継承し DC を適用）、`house.py` の layout 表に `v7.6` を追加、`spec.yaml` の `building.layout` を `v7.6` へ、`house_legal` の 前室 名・Ts-40 参照の更新、照明・コンセント・内装の室名、図面の再生成、3D の stale。")
    A("")
    A("## 14. 感度")
    A("")
    cols, rws = csv_tables()["v76_sensitivity.csv"]
    A(_tbl(cols, [[r[c] for c in cols] for r in rws]))
    A("")
    A("## 15. 未確認事項と【仮定】")
    A("")
    A(_tbl(["#", "事項", "影響", "確認方法"], [list(x) for x in UNCONFIRMED]))
    A("")
    A(_tbl(["#", "仮定"], [list(x) for x in ASSUMPTIONS]))
    A("")
    A("## 16. 仕様書との差異・実装上の判断")
    A("")
    for t in DEVIATIONS:
        A(f"- {t}")
    A("")
    A("### 16.1 ユーザー提示図との差異")
    A("")
    for t in DRAWING_DIFF:
        A(f"- {t}")
    A("")
    return "\n".join(L)


def _brief_cases_table(D):
    R = D["rows"]
    return _tbl(["ケース", "機器台数（室内機＋デシカ）", "30 年 万円", "初期 万円", "必須条件"],
                [[k, f"{R[k]['n_equip']}（{R[k]['n_units']}＋{R[k]['n_desica']}）", _f(R[k]["total30"], 1), _f(R[k]["initial"], 1),
                  "全合格" if all(v for g, v in R[k]["gates"].items()) else "不合格: " + "・".join(g for g, v in R[k]["gates"].items() if not v)] for k in R])


def brief_text() -> str:
    D = collect()
    p = D["p"]
    R = D["rows"]
    L = []
    A = L.append
    A("## 82. 扉の廃止（図書室・シアター前室・ランドリー収納）と空調の簡略化の試算（v7.6）")
    A("")
    A("### 82.1 指示")
    A("")
    A("施主の依頼: 図書室の扉を廃止（常時開口）、シアターの前室と機材収納を合併して扉 1 枚（廊下→合併室→シアター）、ランドリーに面する収納を扉なしの収納ラックにし、空調を簡略化できるか試算する（「老化」は「廊下」と読み替え）。"
      "ユーザー追加指示: 静寂が必要な時間帯にシアターを使用しないため、シアターの遮音は度外視。生成物は `docs/hvac_doors_v76.md`・`docs/hvac/v76_*.csv`・`docs/hvac_v76_*.png`（`python3 src/hvac_v76.py --write`）。**finance 未反映**。**3D・図面は再生成なし**（`dist/render/render_log.json` の `stale_note_v76`）。【仮定】±30%・メーカー見積なし。")
    A("")
    A("### 82.2 変更")
    A("")
    A(_tbl(["ID", "変更"], [[d["id"], f"{d['floor']} {d['wall']}: {d['before']} → {d['after']}"] for d in p["door_changes"]]))
    A("")
    A("本番の間取り（v6.9）は変更しない（`spec.yaml` の `hvac_v76.door_changes` のデータと差分図のみ）。")
    A("")
    A("### 82.3 ケース")
    A("")
    A(_tbl(["ケース", "内容"], [[k, p["cases"][k]["label"]] for k in p["cases"]]))
    A("")
    A("### 82.4 結果")
    A("")
    A(_brief_cases_table(D))
    A("")
    A(f"建具・間仕切りの増減（別掲）は {D['cost_door']['total']:+.1f} 万円。S1 の図書室は冬 {R['S1']['hab']['rooms']['図書室']['winter']:.1f}℃（室内機なし）。")
    A("")
    A("### 82.5 A の再判定")
    A("")
    ca, cs = D["coin"]["A0"], D["coin"]["S3"]
    A(f"A0 の Σ冷房 {ca['cool_sum'] / 1000:.1f}kW・S3 {cs['cool_sum'] / 1000:.1f}kW（差 {abs(cs['cool_sum'] - ca['cool_sum']) / ca['cool_sum'] * 100:.2f}%）。strict の H3 は {_ok(R['S3']['gates']['H3'])}、同時ピーク {cs['cool_c'] / 1000:.1f}kW の H3c は {_ok(cs['H3c'])}。A の判定が変わるのは同時使用の扱いであって扉の廃止ではない。")
    A("")
    A("### 82.6 副作用")
    A("")
    snd = D["sound"]
    A(f"- シアターの遮音（廊下（東）の推定 {snd['L_corr_now']:.0f}→{snd['L_corr_v76']:.0f}dB）: {SOUND_NOTE}。")
    A(f"- 防煙: 新設開口の垂れ壁 800（≧500・不燃で作る。要確認）。採光: 図書室 {D['smoke']['daylight_single']:.2f} 倍（廊下と 1 室とみなして {D['smoke']['daylight_combined']:.2f} 倍）。")
    rk = D["rack"]["S1"]
    A(f"- 収納ラック: 棚 {rk['shelf_m2']:.1f}m²、冬のランドリー {rk['T_laundry']:.1f}℃ で{rk['verdict']}（余裕 {rk['margin_stagnant']:.1f}K）。")
    A("")
    A("### 82.7 結論")
    A("")
    for ln in _conclusion_lines(D):
        A("- " + ln)
    A("")
    A("### 82.8 要確認")
    A("")
    A("V1 開口の空気の結合は簡易式／V4 垂れ壁の防煙壁扱い／V5 図書室＋廊下の採光・換気／V6 同時使用の扱い／V7 合併室の機材発熱・通路幅／V8 収納ラックの割付／V9 本番化の時期（ユーザー提示図との差異を含む）／V10 v7.5 の U1〜U14。詳細は `docs/hvac_doors_v76.md` の 15・16 章。")
    A("")
    return "\n".join(L)


def readme_text() -> str:
    D = collect()
    R = D["rows"]
    d = D["decision"]
    rec = d["case"]
    s0 = R["S0"]
    rr = R[rec] if rec else None
    snd = D["sound"]
    rec_txt = f"**推奨は {rec or 'なし'}**" + (f"（30 年 {round(rr['total30']):,} 万円・機器 {rr['n_equip']} 台。S0 は {round(s0['total30']):,} 万円・機器 {s0['n_equip']} 台）" if rr else "")
    return (f"**v7.6**（扉の廃止と空調の簡略化の試算）: 図書室の常時開口・シアター前室と機材収納の合併（扉 1 枚）・ランドリー収納の扉なしラックを試算した（`src/hvac_v76.py`・`docs/hvac_doors_v76.md`）。本番の間取り（v6.9）は変えていない。"
            f"{rec_txt}。簡略化の答え: {D['verdict']['text']}。参考判定（同時ピーク）の推奨は {D['decision_ref']['case'] or 'なし'}。"
            f"シアターの遮音（廊下（東）の推定 {snd['L_corr_now']:.0f}→{snd['L_corr_v76']:.0f}dB）は{SOUND_NOTE}。建具の増減は別掲 {D['cost_door']['total']:+.1f} 万円。"
            "**finance 未反映**・3D・図面は再生成なし（`stale_note_v76`）・【仮定】±30%・メーカー見積なし。試験: `python3 -m pytest tests/test_v76.py -q`。")


STALE_V76 = ("v7.6 扉の廃止（図書室の常時開口 2 か所・シアター前室と機材収納の合併と扉 1 枚化・ランドリー収納の扉なしラック）と空調の簡略化の試算。本番の間取り（v6.9）は変えていない"
             "（変更は spec.yaml の hvac_v76.door_changes と docs/hvac_v76_plan.png だけ）。図面（A-03・A-04 ほか）・3D・CG・IFC は再生成していない")


def update_render_log(path) -> None:
    path = Path(path)
    txt = path.read_text(encoding="utf-8")
    d = json.loads(txt)
    d["stale_note_v76"] = STALE_V76
    new = json.dumps(d, ensure_ascii=False, indent=1)
    path.write_text(new, encoding="utf-8", newline="\n")


def write(out_root=ROOT):
    out_root = Path(out_root)
    docs = out_root / "docs"
    (docs / "hvac").mkdir(parents=True, exist_ok=True)
    write_csvs(docs / "hvac")
    (docs / "hvac_doors_v76.md").write_text(build_md(), encoding="utf-8", newline="\n")
    write_graphs(docs)
    rl = out_root / "dist" / "render" / "render_log.json"
    if rl.exists():
        update_render_log(rl)
    return docs


def summary() -> str:
    D = collect()
    L = [f"推奨 {D['decision']['case']}（{'; '.join(D['decision']['reason'])}）", f"参考判定 {D['decision_ref']['case']}", D["verdict"]["text"]]
    for k, r in D["rows"].items():
        L.append(f"{k}: 機器 {r['n_equip']}（室内機 {r['n_units']}・デシカ {r['n_desica']}）・初期 {r['initial']:.0f} 万円・電気代差 {r['d_yen']:+,.0f} 円/年・年 {r['kwh']['total']:.0f}kWh・30 年 {r['total30']:.1f} 万円 "
                 + " ".join(f"{g}{_ok(v)}" for g, v in r["gates"].items()))
    L.append(f"建具の増減 {D['cost_door']['total']:+.1f} 万円")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--readme", action="store_true")
    a = ap.parse_args(argv)
    if a.brief:
        print(brief_text())
    elif a.readme:
        print(readme_text())
    elif a.write:
        write()
        print(summary())
    else:
        print(summary())


if __name__ == "__main__":
    main()
