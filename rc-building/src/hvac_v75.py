#!/usr/bin/env python3
"""v7.5 個別空調＋ルール運転（B・C）と全館空調（A）の比較・室別ピーク負荷・機械室の見直し。

既存の src/*.py は変更しない。外皮・熱橋・窓・日射・換気・内部発熱の既存値を再利用し、室ごとに割り付けて合計を既存の建物全体値に一致させる。
仮定値はすべて spec.yaml の hvac_v75（欠けたキーは例外）。乱数なし・決定的。finance には反映しない。

  python3 src/hvac_v75.py            # 要約を標準出力
  python3 src/hvac_v75.py --write    # docs/hvac/v75_*.csv・docs/hvac_compare_v75.md・docs/hvac_v75_*.png を生成
  python3 src/hvac_v75.py --brief    # ブリーフ 81 章の本文（Markdown）を標準出力
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import math
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402
import sightshade as SS  # noqa: E402

CASES = ("A", "B", "C")
SIDES = ("S", "N", "E", "W")
SEASON_T = {"winter": None, "summer": None}


# ------------------------------------------------------------------ パラメータ・文脈
def params(spec=None) -> dict:
    """spec.yaml の hvac_v75 を読む。既定値はコードに持たない（欠けたキーは KeyError）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return copy.deepcopy(spec["hvac_v75"])


_CTX: dict = {}


def context() -> dict:
    """LS.context() に cfg・rooms を足したもの。1 回だけ作る。"""
    if "ctx" not in _CTX:
        ctx = LS.context()
        ctx["cfg"] = params(ctx["spec"])
        ctx["_cache"] = {}
        ctx["rooms"] = room_model(ctx)
        _CTX["ctx"] = ctx
    return _CTX["ctx"]


def derive(ctx: dict, updates: dict | None = None) -> dict:
    """cfg の一部（ドット区切りのパス）を差し替えた文脈（感度用）。室モデルは共有。"""
    c2 = dict(ctx)
    c2["cfg"] = copy.deepcopy(ctx["cfg"])
    c2["_cache"] = {k: v for k, v in ctx["_cache"].items() if k in ("solar", "adj")}
    for path, v in (updates or {}).items():
        d = c2["cfg"]
        ks = path.split(".")
        for k in ks[:-1]:
            d = d[k]
        d[ks[-1]] = v
    return c2


def case_params(case: str, over: dict | None = None) -> dict:
    """ケース定数 cfg['cases'][case] に上書きを合成（感度用）。"""
    cfg = params()
    d = dict(cfg["cases"][case])
    d.update(over or {})
    return d


def _cached(ctx, key, fn):
    c = ctx["_cache"]
    if key not in c:
        c[key] = fn()
    return c[key]


# ------------------------------------------------------------------ 4.1・4.2 室モデル
def _faces(h) -> dict:
    t2 = h.t / 2
    return dict(W=t2, E=h.W - t2, S=t2, N=h.D - t2)


def _edge_sides(rect, floor, faces, tol=10.0):
    """矩形が外気に接する辺 {side: (長さ mm, 辺に沿った範囲 [u0, u1])}。"""
    x0, y0, x1, y1 = rect
    out = {}
    if abs(x0 - faces["W"]) <= tol:
        out["W"] = (y1 - y0, (y0, y1))
    if abs(x1 - faces["E"]) <= tol:
        out["E"] = (y1 - y0, (y0, y1))
    if abs(y0 - faces["S"]) <= tol:
        out["S"] = (x1 - x0, (x0, x1))
    if abs(y1 - faces["N"]) <= tol:
        out["N"] = (x1 - x0, (x0, x1))
    return out


def _node_key(r):
    return "階段" if r.name == "階段" else f"{r.floor} {r.name}"


def room_model(ctx) -> list:
    """室ごとのモデル。同じ (階, 名前) は 1 室、階段は 1・2F を 1 ノードにまとめる。合計は envelope_tb・heat_load の建物全体値に一致させる。"""
    h, cfg = ctx["h"], ctx["cfg"]
    faces = _faces(h)
    env = PF.envelope(h)
    tb = PF.envelope_tb(h)
    ceil = h.spec["building"]["ceiling"]
    story = h.spec["building"]["story_heights"]["1F"] / 1000.0
    zone_of = {}
    for z, lst in cfg["zones"].items():
        for fl, nm in lst:
            zone_of[(fl, nm)] = z
    nodes: dict = {}
    for r in h.rooms:
        k = _node_key(r)
        nd = nodes.setdefault(k, dict(id=k, name=r.name, floors=[], rects=[], zone=None, kind=r.kind if hasattr(r, "kind") else ""))
        nd["rects"].append((r.floor, tuple(r.rect)))
        if r.floor not in nd["floors"]:
            nd["floors"].append(r.floor)
        z = zone_of.get((r.floor, r.name))
        if z:
            nd["zone"] = z
    out = []
    for k, nd in nodes.items():
        area = sum((x1 - x0) * (y1 - y0) for _, (x0, y0, x1, y1) in nd["rects"]) / 1e6
        vol = sum((x1 - x0) * (y1 - y0) / 1e6 * ceil[fl] / 1000.0 for fl, (x0, y0, x1, y1) in nd["rects"])
        ext = {s: 0.0 for s in SIDES}
        for fl, rc in nd["rects"]:
            for s, (ln, _) in _edge_sides(rc, fl, faces).items():
                ext[s] += ln / 1000.0
        out.append(dict(id=k, floor="+".join(nd["floors"]), name=nd["name"], zone=nd["zone"], area=area, vol=vol, rects=nd["rects"],
                        ext_len=ext, win={s: 0.0 for s in SIDES}, door_area=0.0, UA_win=0.0, UA_door=0.0,
                        conditioned=nd["zone"] is not None))
    by_id = {n["id"]: n for n in out}
    # 窓・ドア（開口の側面に接する同階の室へ、重なり長さの比で配る）
    qd = h.spec["glazing"].get("quad") or {}
    for op in h.openings(exterior=True):
        if op.kind == "window":
            u = qd["uw"] if op.label in qd.get("labels", []) else PF.U["window"]
        elif op.kind == "door" and op.floor in ("1F", "2F"):
            u = PF.U["door"]
        else:
            continue
        a_tot = op.width * op.height / 1e6
        hits = []
        for n in out:
            ov = 0.0
            for fl, rc in n["rects"]:
                if fl != op.floor:
                    continue
                es = _edge_sides(rc, fl, faces)
                if op.side in es:
                    lo, hi = es[op.side][1]
                    ov += max(0.0, min(hi, op.u1) - max(lo, op.u0))
            if ov > 0:
                hits.append((n, ov))
        tot = sum(o for _, o in hits)
        if tot <= 0:
            raise ValueError(f"開口 {op.label} が接する室がない")
        for n, ov in hits:
            a = a_tot * ov / tot
            if op.kind == "window":
                n["win"][op.side] += a
                n["UA_win"] += a * u
            else:
                n["door_area"] += a
                n["UA_door"] += a * u
    # 外壁（不透明）: 素値 → 建物合計の外壁 q に合わせる係数
    u_wall = h.spec["building"].get("u_wall", PF.U["wall"])
    q_wall = next(a * u * f for nm, a, u, f in env["parts"] if nm == "外壁")
    raw = {}
    for n in out:
        gross = sum(n["ext_len"].values()) * story
        raw[n["id"]] = max(0.0, gross - sum(n["win"].values()) - n["door_area"])
    k_wall = q_wall / (sum(raw.values()) * u_wall)
    q_roof = next(a * u * f for nm, a, u, f in env["parts"] if nm == "屋根")
    q_floor = next(a * u * f for nm, a, u, f in env["parts"] if nm.startswith("床"))
    a2 = sum((x1 - x0) * (y1 - y0) for n in out for fl, (x0, y0, x1, y1) in n["rects"] if fl == "2F") / 1e6
    a1 = sum((x1 - x0) * (y1 - y0) for n in out for fl, (x0, y0, x1, y1) in n["rects"] if fl == "1F") / 1e6
    ext_tot = sum(sum(n["ext_len"].values()) for n in out)
    extra_tb = tb["q_tb"] - env["q"]
    vol_tot = sum(n["vol"] for n in out)
    k_inf = (0.34 * ctx["hl"]["V"] * PF.ACH_INF) / (0.34 * vol_tot * PF.ACH_INF)
    for n in out:
        ar2 = sum((x1 - x0) * (y1 - y0) for fl, (x0, y0, x1, y1) in n["rects"] if fl == "2F") / 1e6
        ar1 = sum((x1 - x0) * (y1 - y0) for fl, (x0, y0, x1, y1) in n["rects"] if fl == "1F") / 1e6
        n["UA_wall"] = k_wall * u_wall * raw[n["id"]]
        n["UA_roof"] = q_roof * ar2 / a2
        n["UA_floor"] = q_floor * ar1 / a1
        n["UA_tb"] = extra_tb * sum(n["ext_len"].values()) / ext_tot
        n["UA"] = n["UA_wall"] + n["UA_win"] + n["UA_door"] + n["UA_roof"] + n["UA_floor"] + n["UA_tb"]
        n["H_inf"] = k_inf * 0.34 * n["vol"] * PF.ACH_INF
    for i, n in enumerate(out):
        n["idx"] = i
    return out


def zone_nodes(ctx, zone) -> list:
    return [n for n in ctx["rooms"] if n["zone"] == zone]


def zones(ctx) -> list:
    return list(ctx["cfg"]["zones"].keys())


# ------------------------------------------------------------------ 4.5 室間の伝熱
def adjacency(ctx) -> list:
    """室間の伝熱 (i, j, H_ij W/K, kind)。i<j のノード番号。kind は RC・LGS・slab。"""
    def build():
        cfg = ctx["cfg"]["partition"]
        rooms = ctx["rooms"]
        ceil = ctx["h"].spec["building"]["ceiling"]
        acc: dict = {}
        rl = [(n["idx"], fl, rc) for n in rooms for fl, rc in n["rects"]]
        for a in range(len(rl)):
            ia, fa, ra = rl[a]
            for b in range(a + 1, len(rl)):
                ib, fb, rb = rl[b]
                if ia == ib:
                    continue
                if fa == fb:
                    gx = max(rb[0] - ra[2], ra[0] - rb[2])
                    oy = min(ra[3], rb[3]) - max(ra[1], rb[1])
                    gy = max(rb[1] - ra[3], ra[1] - rb[3])
                    ox = min(ra[2], rb[2]) - max(ra[0], rb[0])
                    for gap, ov in ((gx, oy), (gy, ox)):
                        if 0 <= gap <= cfg["adj_gap_max"] and ov > 0:
                            kind = "RC" if gap >= cfg["rc_gap_min"] else "LGS"
                            u = cfg["U_rc"] if kind == "RC" else cfg["U_lgs"]
                            key = (min(ia, ib), max(ia, ib), kind)
                            acc[key] = acc.get(key, 0.0) + u * ov / 1000.0 * ceil[fa] / 1000.0
                else:
                    ox = min(ra[2], rb[2]) - max(ra[0], rb[0])
                    oy = min(ra[3], rb[3]) - max(ra[1], rb[1])
                    if ox > 0 and oy > 0:
                        key = (min(ia, ib), max(ia, ib), "slab")
                        acc[key] = acc.get(key, 0.0) + cfg["U_slab"] * ox * oy / 1e6
        return [(i, j, v, k) for (i, j, k), v in sorted(acc.items())]
    return _cached(ctx, "adj", build)


def _H_pair(ctx):
    """ノード対の合計 H（kind をまとめる）。{(i, j): H}"""
    d: dict = {}
    for i, j, v, _ in adjacency(ctx):
        d[(i, j)] = d.get((i, j), 0.0) + v
    return d


# ------------------------------------------------------------------ 4.3 室別の窓の夏ピーク日射
def room_solar_peak(ctx) -> dict:
    """sightshade.window_solar の時刻ループを室単位に集計。per_room（室ごとの最大）・coincident（建物最大時刻の値）・total_peak（W）。"""
    def build():
        h = ctx["h"]
        faces = _faces(h)
        g = h.facade_az
        rooms = ctx["rooms"]
        recs = []         # (op, side, a_, gm, gs_blind_g, [(node, 比)])
        for op in h.openings(exterior=True):
            if op.kind != "window" or op.side not in SS.SIDE_AZ:
                continue
            hits = []
            for n in rooms:
                ov = 0.0
                for fl, rc in n["rects"]:
                    if fl != op.floor:
                        continue
                    es = _edge_sides(rc, fl, faces)
                    if op.side in es:
                        lo, hi = es[op.side][1]
                        ov += max(0.0, min(hi, op.u1) - max(lo, op.u0))
                if ov > 0:
                    hits.append((n["id"], ov))
            tot = sum(o for _, o in hits)
            a_ = op.width * op.height / 1e6 * (SS.op_g(h, op) / SS.glazing_g(h, op.side))
            recs.append((op, a_, SS.overhang_geom(h, op), [(i, o / tot) for i, o in hits]))
        gs = {k: SS.glazing_g(h, k) for k in SS.SIDE_AZ}
        ids = [n["id"] for n in rooms]
        zs = zones(ctx)
        zid = {z: [n["id"] for n in zone_nodes(ctx, z)] for z in zs}
        best_tot, best_vec, per, perz = -1.0, None, {i: 0.0 for i in ids}, {z: 0.0 for z in zs}
        for alt, az, dni, m in SS.sun_positions(0.5):
            if m not in (7, 8):
                continue
            vec = {i: 0.0 for i in ids}
            for op, a_, gm, hits in recs:
                k = op.side
                r = SS._ov_ratio(alt, az, dni, SS.SIDE_AZ[k] + g, *gm) if gm else 1.0
                I = SS.surface_irradiance(alt, az, dni, 90, SS.SIDE_AZ[k] + g) * r
                w = I * a_ * gs[k] * SS.blind_factor(h, k, m, True)
                for i, ratio in hits:
                    vec[i] += w * ratio
            tot = sum(vec.values())
            for i in ids:
                per[i] = max(per[i], vec[i])
            for z in zs:
                perz[z] = max(perz[z], sum(vec[i] for i in zid[z]))
            if tot > best_tot:
                best_tot, best_vec = tot, vec
        keys = []
        for n in rooms:
            kz = n["zone"] or n["id"]
            if kz not in keys:
                keys.append(kz)
        per_k = {k: 0.0 for k in keys}
        for k, v in perz.items():
            per_k[k] = v
        for n in rooms:
            if not n["zone"]:
                per_k[n["id"]] = per[n["id"]]
        co_k = {k: 0.0 for k in keys}
        for n in rooms:
            co_k[n["zone"] or n["id"]] += best_vec[n["id"]]
        return dict(out=dict(per_room=per_k, coincident=co_k, node_per=per, node_coincident=best_vec, total_peak=best_tot))
    return _cached(ctx, "solar", build)["out"]


# ------------------------------------------------------------------ 5 換気量・デシカ台数
def _rh_from_x(t, x):
    """絶対湿度 x g/kg・温度 t ℃ → 相対湿度 %（abs_humidity の逆算・二分法）。"""
    lo, hi = 0.0, 100.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if PF.abs_humidity(t, mid) < x:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _ceil_to(x, unit):
    return math.ceil(x / unit - 1e-9) * unit


def supply_alloc(ctx, Q) -> dict:
    """給気の配分 {ゾーン: m³/h}（§5.3）。寝室は max(就寝 CO2 の量, 0.5 回/h)、他は 0.5 回/h、残りは容積比で上乗せ。"""
    ls = ctx["spec"]["lifestyle"]
    q_sleep = ls["co2_sleep_m3h"] / ((ls["co2_target"] - ls["co2_outdoor"]) * 1e-6)
    base = {}
    vols = {}
    for z in zones(ctx):
        v = sum(n["vol"] for n in zone_nodes(ctx, z))
        vols[z] = v
        base[z] = max(q_sleep, 0.5 * v) if z in ls["bedrooms"] else 0.5 * v
    rest = Q - sum(base.values())
    vt = sum(vols.values())
    return {z: base[z] + rest * vols[z] / vt for z in base}


def vent_check(ctx, case="B") -> dict:
    """必要換気量の検算とデシカ台数。case は A（全熱交換 MC-1 の量・デシカ 1 台）・B・C（デシカ n 台）。"""
    def build():
        cfg, hl, ls = ctx["cfg"], ctx["hl"], ctx["spec"]["lifestyle"]
        dc = cfg["desica"]
        ind = hl["indoor"]
        Q_model = hl["vent"]
        zvol = sum(n["vol"] for z in zones(ctx) for n in zone_nodes(ctx, z))
        excl = lambda n: n["name"] in ("機械室",) or n["name"].startswith("PS・DS") or "収納" in n["name"]
        Q_hab = 0.5 * zvol
        Q_all = 0.5 * sum(n["vol"] for n in ctx["rooms"] if not excl(n))
        q_sleep = ls["co2_sleep_m3h"] / ((ls["co2_target"] - ls["co2_outdoor"]) * 1e-6)
        vol_other = sum(n["vol"] for z in zones(ctx) if z not in ls["bedrooms"] for n in zone_nodes(ctx, z))
        Q_co2 = q_sleep * len(ls["bedrooms"]) + 0.5 * vol_other
        Q_person = 30.0 * (3 + 2)
        Q_design = _ceil_to(max(Q_all, Q_co2), 10.0)
        per_unit = dc["airflow"][1]
        pl = cfg["people_latent_w"]
        dd = cfg["desica_design"]
        lat_people = (dd["people_rest"] * pl["rest"] + dd["people_exercise"] * pl["exercise"]) / 1000.0 / 0.68     # kg/h
        G_int = cfg["moisture"]["internal_kg_h"]
        der = dc["derate"]
        out = dict(Q_model=Q_model, Q_legal_habitable=Q_hab, Q_legal_all=Q_all, Q_co2=Q_co2, Q_person=Q_person, Q_design=Q_design,
                   per_unit_m3h=per_unit, q_sleep=q_sleep, lat_people_kg_h=lat_people, G_int=G_int)
        for cs in ("A", "B"):
            if cs == "A":
                Q, eta_l = Q_model, PF.RECOVERY
                n_air = n_dehum = n_hum = 1
                x_need_dehum = hl["dehum"] / 24.0
                need_hum = max(0.0, hl["hum"] / 24.0 - G_int)
                n = ctx["cfg"]["cases"]["A"]["n_desica"]
                dehum_need = x_need_dehum
            else:
                Q, eta_l = Q_design, dc["lat_recovery"]
                n_air = math.ceil(Q / per_unit - 1e-9)
                dehum_need = 1.2 * Q * (PF.CLIMATE["x_sum"] - ind["x_sum"]) / 1000.0 + lat_people
                n_dehum = math.ceil(dehum_need / (dc["dehum_kg_h"] * der) - 1e-9)
                need_hum = max(0.0, 1.2 * Q * (ind["x_win"] - PF.CLIMATE["x_win"]) / 1000.0 * (1 - eta_l) - G_int)
                n_hum = math.ceil(need_hum / (dc["hum_kg_h"] * der) - 1e-9)
                n = max(n_air, n_dehum)
            cap_hum = n * dc["hum_kg_h"] * der
            sup = min(cap_hum, need_hum)
            x_in = PF.CLIMATE["x_win"] + (sup + G_int) * 1000.0 / (1.2 * Q * (1 - eta_l))
            out[cs] = dict(Q=Q, n_air=n_air, n_dehum=n_dehum, n_hum=n_hum, n_desica=n, dehum_need_kg_h=dehum_need, hum_need_kg_h=need_hum,
                           hum_cap_kg_h=cap_hum, dehum_cap_kg_h=n * dc["dehum_kg_h"] * der, hum_cap_ok=cap_hum >= need_hum - 1e-9,
                           dehum_cap_ok=n * dc["dehum_kg_h"] * der >= dehum_need - 1e-9, x_in=x_in, rh_winter_design=_rh_from_x(ind["t_win"], x_in),
                           always_strong=(cs != "A" and math.ceil(Q / dc["airflow"][0] - 1e-9) > n))
            out[cs]["supply"] = supply_alloc(ctx, Q)
        # 感度の参考: 人体潜熱を既存モデル（在室 6 人＋運動 2 人）で見た場合の除湿側の台数
        lat_old = (6 * pl["rest"] + 2 * pl["exercise"]) / 1000.0 / 0.68
        need_old = 1.2 * Q_design * (PF.CLIMATE["x_sum"] - ind["x_sum"]) / 1000.0 + lat_old
        out["n_dehum_old_basis"] = math.ceil(need_old / (dc["dehum_kg_h"] * der) - 1e-9)
        return out
    r = dict(_cached(ctx, "vent", build))
    c = "A" if case == "A" else "B"
    r.update({k: v for k, v in r[c].items()})
    r["case"] = case
    return r


# ------------------------------------------------------------------ 6.3 ルール運転の時間
def _union(wins):
    ws = sorted((a, b) for a, b in wins if b > a)
    out = []
    for a, b in ws:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def zone_hours(ctx) -> dict:
    """ゾーンごとの 1 日の運転時間（平日・休日の年加重）と係数 f（簡易モデル）。非空調室は h=0。"""
    def build():
        cfg, ls = ctx["cfg"], ctx["spec"]["lifestyle"]
        rl = cfg["rules"]
        n_h = LS.HOLIDAYS
        n_w = 365 - n_h
        res = {}
        for z in zones(ctx):
            names = [nm for _, nm in cfg["zones"][z]]
            hrs = {}
            for day in ("weekday", "holiday"):
                wins = []
                for key, d in LS.LIGHT_SCHED.items():
                    if any(nm in d["rooms"] for nm in names) and day in d:
                        wins += [tuple(w) for w in d[day]]
                if z in ("主寝室", "居室A", "居室D"):
                    a, b = ls["night"]
                    wins += [(a, 24.0), (0.0, b)]
                u = _union(wins)
                # 予冷・予暖: 各区間の 0.5h 前から（0 時をまたぐ分は前日の末尾へ）
                pre = rl["pre_h"]
                ext = []
                for a, b in u:
                    ext.append((max(0.0, a - pre), b))
                    if a - pre < 0:
                        ext.append((24.0 + (a - pre), 24.0))
                u = _union(ext)
                h_ = sum(b - a for a, b in u)
                if z in ("居室B", "居室C"):
                    h_ = rl["guest_h"]
                hrs[day] = min(24.0, h_)
            h_year = (n_w * hrs["weekday"] + n_h * hrs["holiday"]) / 365.0
            res[z] = dict(hours=h_year, f=1 - rl["alpha"] * (1 - h_year / 24.0))
        return res
    return _cached(ctx, "hours", build)


def f_node(ctx, n) -> float:
    if n["zone"]:
        return zone_hours(ctx)[n["zone"]]["f"]
    return 1 - ctx["cfg"]["rules"]["alpha"]


# ------------------------------------------------------------------ 4.4 ゾーンの負荷
def _internal_W(ctx, key, nodes) -> float:
    cfg = ctx["cfg"]
    lighting = 0.0
    for n in nodes:
        lighting += ctx["room_w"].get(n["name"], 2.0 * n["area"])
    if key in cfg["internal"]:
        p, ex, eq = cfg["internal"][key]
        return p * 75.0 + ex * 250.0 + eq + lighting
    return lighting


def _latent_people_W(ctx, key) -> float:
    cfg = ctx["cfg"]
    if key in cfg["internal"]:
        p, ex, _ = cfg["internal"][key]
        return p * cfg["people_latent_w"]["rest"] + ex * cfg["people_latent_w"]["exercise"]
    return 0.0


def _eta(ctx, case):
    if case == "A":
        return PF.RECOVERY, PF.RECOVERY
    dc = ctx["cfg"]["desica"]
    return dc["sens_recovery"], dc["lat_recovery"]


def case_Q(ctx, case) -> float:
    v = vent_check(ctx, "A" if case == "A" else "B")
    return v["A"]["Q"] if case == "A" else v["B"]["Q"]


def _tr_flow(ctx, Q) -> dict:
    """B・C の還気（移流）量 {ノード id: m³/h}。全換気量を還気室の容積比で配る。"""
    ids = [f"{fl} {nm}" for fl, nm in ctx["cfg"]["desica"]["ra_rooms"]]
    by = {n["id"]: n for n in ctx["rooms"]}
    vt = sum(by[i]["vol"] for i in ids)
    return {i: Q * by[i]["vol"] / vt for i in ids}


def unconditioned_temps(ctx, case, season="winter") -> dict:
    """非空調室の推定温度（定常の熱収支）。A は全室空調で設定温度。B・C は線形方程式を解く。"""
    def build():
        ind = ctx["hl"]["indoor"]
        rooms = ctx["rooms"]
        if season == "winter":
            T_set, T_out = ind["t_win"], PF.CLIMATE["t_win"]
        else:
            T_set, T_out = ind["t_sum"], PF.CLIMATE["t_sum"]
        if case == "A":
            return dict(temps={n["id"]: T_set for n in rooms if not n["conditioned"]}, min_zone=None, min_t=T_set, measures=[], H_tot={})
        Hp = _H_pair(ctx)
        Q = case_Q(ctx, case)
        tr = _tr_flow(ctx, Q)
        sol = room_solar_peak(ctx)["node_coincident"] if season == "summer" else {}
        unk = [n for n in rooms if not n["conditioned"]]
        pos = {n["idx"]: k for k, n in enumerate(unk)}
        m = len(unk)
        Amat = np.zeros((m, m))
        b = np.zeros(m)
        Htot = {}
        for n in unk:
            r = pos[n["idx"]]
            diag = n["UA"] + n["H_inf"] + 0.34 * tr.get(n["id"], 0.0)
            b[r] += (n["UA"] + n["H_inf"]) * T_out + 0.34 * tr.get(n["id"], 0.0) * T_set + sol.get(n["id"], 0.0)
            for (i, j), v in Hp.items():
                if n["idx"] not in (i, j):
                    continue
                o = j if i == n["idx"] else i
                diag += v
                if o in pos:
                    Amat[r, pos[o]] -= v
                else:
                    b[r] += v * T_set
            Amat[r, r] += diag
            Htot[n["id"]] = diag
        T = np.linalg.solve(Amat, b)
        temps = {n["id"]: float(T[pos[n["idx"]]]) for n in unk}
        mz = min(temps, key=temps.get)
        return dict(temps=temps, min_zone=mz, min_t=temps[mz], H_tot=Htot, T_set=T_set, T_out=T_out)
    r = _cached(ctx, ("temps", case, season), build)
    r = dict(r)
    r["measures"] = _aux_measures(ctx, case, r) if season == "winter" else []
    return r


def _aux_measures(ctx, case, r) -> list:
    """冬に t_min を下回る非空調室への対策（§4.6）。{id, T, need_kw, measure, n_units, cost_man, kwh_year, ok}"""
    cfg = ctx["cfg"]
    cr, ax = cfg["criteria"], cfg["aux"]
    out = []
    if case == "A":
        return out
    for nid, t in sorted(r["temps"].items(), key=lambda kv: kv[1]):
        if t >= cr["t_min_unconditioned"]:
            continue
        need = r["H_tot"][nid] * (20.0 - t) / 1000.0
        nm = next(n["name"] for n in ctx["rooms"] if n["id"] == nid)
        if "浴室" in nm:
            ok = need <= cfg["aux_extra"]["bath_dryer_kw"]
            out.append(dict(id=nid, T=t, need_kw=need, measure="浴室換気乾燥機（PD1-10）で予暖", n_units=0, cost_man=0.0,
                            kwh_year=ax["bath_preheat_kwh_year"], ok=ok))
        elif not ("洗面" in nm or "トイレ" in nm):
            # 廊下・階段・玄関・収納（常時の滞在なし）: 専用機器は付けず、隣接ゾーンの室内機の容量余裕で賄う（不足熱量が小さい場合）
            hrs = ctx["hl"]["hdd"] * 24.0 / (r["T_set"] - r["T_out"])
            sc = ctx["cfg"]["cases"]["B"]["scop"] * ctx["cfg"]["cases"]["B"]["part_load"]
            out.append(dict(id=nid, T=t, need_kw=need, measure="隣接ゾーンの室内機の容量余裕で賄う（専用機器なし）", n_units=0, cost_man=0.0,
                            kwh_year=need * hrs / sc, ok=need <= ax["panel_heater_kw"]))
        else:
            nu = math.ceil(need / ax["panel_heater_kw"] - 1e-9)
            out.append(dict(id=nid, T=t, need_kw=need, measure=f"パネルヒーター {ax['panel_heater_kw']}kW × {nu} 台", n_units=nu,
                            cost_man=nu * ax["panel_heater_man"], kwh_year=nu * ax["panel_heater_kwh_year"], ok=nu <= cfg["aux_extra"]["heater_max_units"]))
    return out


def _select_unit(ctx, cool_kw, heat_kw):
    """区分と台数: 冷房 ≧ 要求（×余裕）かつ 暖房定格×低温係数 ≧ 要求（×立上り）。7.1 超は台数を増やして各台で判定。"""
    cl, sz = ctx["cfg"]["ac_classes"], ctx["cfg"]["sizing"]
    for n in range(1, 6):
        for k, (c, hr, cost) in enumerate(cl):
            if c >= cool_kw / n - 1e-9 and hr * sz["low_temp_derate"] >= heat_kw / n - 1e-9:
                return k, n
    return len(cl) - 1, 6


def zone_loads(ctx, case) -> list:
    """ゾーンごとの負荷。A は全室空調（室間の項 0）で、ゾーンのほかに『その他の室』の行を足す。"""
    def build():
        cfg, hl = ctx["cfg"], ctx["hl"]
        ind = hl["indoor"]
        dTw = ind["t_win"] - PF.CLIMATE["t_win"]
        dTs = PF.CLIMATE["t_sum"] - ind["t_sum"]
        eta_s, eta_l = _eta(ctx, case)
        vc = vent_check(ctx, "A" if case == "A" else "B")
        sup = vc["A" if case == "A" else "B"]["supply"]
        Q = vc["A" if case == "A" else "B"]["Q"]
        sol = room_solar_peak(ctx)
        sz = cfg["sizing"]
        Hp = _H_pair(ctx)
        temps = unconditioned_temps(ctx, case, "winter")["temps"] if case != "A" else {}
        by_idx = {n["idx"]: n for n in ctx["rooms"]}
        rows = []
        groups = [(z, zone_nodes(ctx, z), True) for z in zones(ctx)]
        rest = [n for n in ctx["rooms"] if not n["conditioned"]]
        if case == "A":
            groups.append(("その他の室", rest, False))
        for key, nodes, is_zone in groups:
            ids = {n["idx"] for n in nodes}
            UA = sum(n["UA"] for n in nodes)
            Hinf = sum(n["H_inf"] for n in nodes)
            q_sa = sup.get(key, 0.0) if is_zone else 0.0
            Hv = 0.34 * q_sa * (1 - eta_s)
            heat = (UA + Hinf + Hv) * dTw
            if case != "A":
                for (i, j), v in Hp.items():
                    if (i in ids) == (j in ids):
                        continue
                    o = j if i in ids else i
                    To = temps.get(by_idx[o]["id"], ind["t_win"])
                    heat += v * (ind["t_win"] - To)
            solar = sol["per_room"].get(key, 0.0) if is_zone else sum(sol["node_per"][n["id"]] for n in nodes)
            internal = _internal_W(ctx, key, nodes)
            cool_s = (UA + Hinf + Hv) * dTs + solar + internal
            lat = _latent_people_W(ctx, key)
            if case == "A" and is_zone:
                lat += 0.68 * 1.2 * q_sa * (PF.CLIMATE["x_sum"] - ind["x_sum"]) / 1000.0 * (1 - eta_l) * 1000.0
            cool = cool_s + lat
            f_pull = 1.0 if case == "A" else sz["pull_up"]
            req = max(heat * f_pull, cool * sz["cool_margin"]) / 1000.0
            row = dict(zone=key, is_zone=is_zone, nodes=[n["id"] for n in nodes], area=sum(n["area"] for n in nodes), vol=sum(n["vol"] for n in nodes),
                       UA=UA, H_inf=Hinf, Hv=Hv, q_sa=q_sa, win_m2=sum(sum(n["win"].values()) for n in nodes), solar_W=solar, internal_W=internal,
                       heat_W=heat, cool_s_W=cool_s, cool_l_W=lat, cool_W=cool, req_kW=req, unit_class=None, unit_kw_cool=None, unit_kw_heat=None, n_units=0)
            if case != "A" and is_zone:
                k, nu = _select_unit(ctx, cool * sz["cool_margin"] / 1000.0, heat * f_pull / 1000.0)
                c, hr, cost = cfg["ac_classes"][min(k, len(cfg["ac_classes"]) - 1)]
                row.update(unit_class=min(k, len(cfg["ac_classes"]) - 1), unit_kw_cool=c, unit_kw_heat=hr, n_units=nu, unit_cost_man=cost)
            rows.append(row)
        return rows
    return _cached(ctx, ("zl", case), build)


# ------------------------------------------------------------------ 6 年間の熱量と電力量
def _cops(ctx):
    dc = ctx["cfg"]["desica"]
    hum = dc["hum_kg_h"] * 0.68 / (dc["hum_w"] / 1000.0) * dc["derate"]
    dehum = dc["dehum_kg_h"] * 0.68 / (dc["dehum_w"] / 1000.0) * dc["derate"]
    return hum, dehum


def _hva(ctx):
    return LS.hvac_annual(ctx, LS.scenario_params("S66"))


def annual_ref(ctx) -> dict:
    """A_ref: 既存モデル（S66）の再現。暖房 heat_th/3.5・冷房 cool_th/4.0・加湿 hum_kwh/HUM.cop・換気 VENT_KW×8760。"""
    hva, hl = _hva(ctx), ctx["hl"]
    it = dict(heat=hva["heat_th"] / 3.5, cool=hva["cool_th"] / 4.0, hum=hl["hum_kwh"] / LS.HUM["cop"], dehum=0.0, vent=LS.VENT_KW * 8760,
              fan=0.0, purifier=0.0, aux=0.0)
    return dict(items=it, total=sum(it.values()), gross_yen=sum(it.values()) * LS.PRICES["kwh_yen"])


def mech_ac_needed(ctx, case) -> bool:
    return case != "A" and mech_heat(ctx, case)["measure_key"] == "ac"


def annual(ctx, case) -> dict:
    """年間の電力量 kWh（項目別）。A は全館空調（既存モデル＋循環送風＋デシカの COP）、B はルールの係数、C は B＋空気清浄機。"""
    def build():
        cfg, hl = ctx["cfg"], ctx["hl"]
        cs = cfg["cases"]
        hva = _hva(ctx)
        heat_th, cool_th = hva["heat_th"], hva["cool_th"]
        cop_h, cop_d = _cops(ctx)
        P = LS.PRICES["kwh_yen"]
        if case == "A":
            a = cs["A"]
            it = dict(heat=heat_th / a["scop"], cool=cool_th / a["seer"], hum=hl["hum_kwh"] / cop_h, dehum=0.0, vent=a["vent_kw"] * 8760,
                      fan=a["fan_kw"] * 8760, purifier=0.0, aux=0.0)
            return dict(items=it, total=sum(it.values()), gross_yen=sum(it.values()) * P)
        b = cs["B"]
        vc = vent_check(ctx, "B")
        QB, Qm = vc["B"]["Q"], vc["Q_model"]
        eta_s, eta_l = _eta(ctx, "B")
        dHv = 0.34 * QB * (1 - eta_s) - 0.34 * Qm * (1 - PF.RECOVERY)
        heat_p = heat_th + dHv * hl["hdd"] * 24 / 1000.0
        cool_p = cool_th + dHv * hl["cdd"] * 24 / 1000.0
        ind = hl["indoor"]
        lat_s = 1.2 * Qm * (PF.CLIMATE["x_sum"] - ind["x_sum"]) / 1000.0 * (1 - PF.RECOVERY)
        L_A = lat_s * 0.68 * 10 * PF.CLIMATE["dehum_days"]
        L_B = L_A * (1 - eta_l) / (1 - PF.RECOVERY) * QB / Qm
        A_rows = zone_loads(ctx, "A")
        sh = sum(r["heat_W"] for r in A_rows)
        sc = sum(r["cool_W"] for r in A_rows)
        wf_h = sum(r["heat_W"] / sh * (zone_hours(ctx)[r["zone"]]["f"] if r["is_zone"] else 1 - cfg["rules"]["alpha"]) for r in A_rows)
        wf_c = sum(r["cool_W"] / sc * (zone_hours(ctx)[r["zone"]]["f"] if r["is_zone"] else 1 - cfg["rules"]["alpha"]) for r in A_rows)
        scop_b, seer_b = b["scop"] * b["part_load"], b["seer"] * b["part_load"]
        n = vc["B"]["n_desica"]
        aux = sum(m["kwh_year"] for m in unconditioned_temps(ctx, "B", "winter")["measures"])
        mh = mech_heat(ctx, "B")
        if mh["measure_key"] == "ac":
            aux += mh["Q_W"] * 8760 / 1000.0 / seer_b
        it = dict(heat=wf_h * heat_p / scop_b, cool=wf_c * (cool_p - L_A) / seer_b, hum=hl["hum_kwh"] * (1 - eta_l) / (1 - PF.RECOVERY) * (QB / Qm) / cop_h,
                  dehum=L_B / cop_d, vent=0.0, fan=n * cfg["desica"]["fan_w"] * 8760 / 1000.0, purifier=0.0, aux=aux)
        if case == "C":
            it["purifier"] = 2 * cfg["mc75"]["avg_w"] * 8760 / 1000.0
        d = dict(items=it, total=sum(it.values()), gross_yen=sum(it.values()) * P, dHv=dHv, heat_th_p=heat_p, cool_th_p=cool_p, L_A=L_A, L_B=L_B,
                 wf_heat=wf_h, wf_cool=wf_c, scop=scop_b, seer=seer_b)
        return d
    return _cached(ctx, ("annual", case), build)


@contextlib.contextmanager
def _patched(k_heat, k_cool, k_hum, vent_kw):
    orig = LS.load_profile

    def lp(ctx, m, day, sc=None):
        it = dict(orig(ctx, m, day, sc))
        it["heat"] = it["heat"] * k_heat
        it["cool"] = it["cool"] * k_cool
        it["hum"] = it["hum"] * k_hum
        it["vent"] = np.full(LS.N, vent_kw)
        return it
    LS.load_profile = lp
    try:
        yield
    finally:
        LS.load_profile = orig


_SIM_CACHE: dict = {}


def _s66(ctx):
    k = "S66"
    if k not in _SIM_CACHE:
        _SIM_CACHE[k] = LS.simulate("S66", ctx)
    return _SIM_CACHE[k]


def simulate_case(ctx, case) -> dict:
    """LS.simulate('S66') を、ケースの年 kWh に合わせて項目を拡大縮小して回す（load_profile を一時的に包む）。S66 の電気代からの差 d_yen を返す。"""
    an = annual(ctx, case)
    base = _s66(ctx)
    bi = base["items"]
    it = an["items"]
    kh = (it["heat"] + it["aux"]) / bi["heat"]
    kc = (it["cool"] + it["dehum"]) / bi["cool"]
    kq = it["hum"] / bi["hum"]
    vk = (it["vent"] + it["fan"] + it["purifier"]) / 8760.0
    key = (round(kh, 6), round(kc, 6), round(kq, 6), round(vk, 6))
    if key not in _SIM_CACHE:
        with _patched(kh, kc, kq, vk):
            res = LS.simulate("S66", ctx)
        _SIM_CACHE[key] = dict(grid=res["annual"]["grid"], demand=res["annual"]["demand"], total_yen=res["costs"]["total"], curtail=res["annual"]["curtail"])
    r = dict(_SIM_CACHE[key])
    r["d_yen"] = r["total_yen"] - base["costs"]["total"]
    r["d_grid"] = r["grid"] - base["annual"]["grid"]
    r["annual"] = an
    return r


# ------------------------------------------------------------------ 9.5 盤・9.4 発熱・9.2 機械室（先に定義: 費用が参照する）
def mech_heat(ctx, case) -> dict:
    """機械室の発熱と対策方式（夏）。H_mr＝機械室の外皮 UA＋隣接。T_passive＝T_house＋Q/H_mr。"""
    def build():
        cfg = ctx["cfg"]
        mh = cfg["mech_heat"]
        cr = cfg["criteria"]
        n_des = vent_check(ctx, "A" if case == "A" else "B")["A" if case == "A" else "B"]["n_desica"]
        dc = cfg["desica"]
        parts = dict(rack=mh["rack_w"], ups=mh["rack_w"] * mh["ups_loss"], panels=mh["panels_w"], water=mh["water_w"],
                     desica=n_des * dc["dehum_w"] * mh["desica_case_loss"], mc1=mh["mc1_w"] if case == "A" else 0.0)
        Q = sum(parts.values())
        mr = next(n for n in ctx["rooms"] if n["name"] == "機械室")
        Hp = _H_pair(ctx)
        H_adj = sum(v for (i, j), v in Hp.items() if mr["idx"] in (i, j))
        H_mr = mr["UA"] + H_adj
        T_house = cfg_t_house(ctx)
        T_pass = T_house + Q / H_mr
        dT = cr["t_mech_max"] - T_house
        q_need = max(0.0, (Q / dT - H_mr) / 0.34)
        if q_need <= cr["q_mech_max"]:
            key = "galley"
            meas = "還気で排熱（ガラリ 1 か所）"
            T_after = T_house + Q / (H_mr + 0.34 * q_need)
        else:
            key = "ac"
            meas = "機械室にルームエアコン 2.2kW（AC-M）" if case != "A" else "MC-1 の還気＋給気分岐"
            T_after = ctx["cfg"]["aux_extra"]["mech_ac_set"]
        return dict(parts=parts, Q_W=Q, H_mr=H_mr, H_adj=H_adj, UA=mr["UA"], T_house=T_house, T_passive=T_pass, q_needed_m3h=q_need, measure=meas,
                    measure_key=key, T_after=T_after, T_max=cr["t_mech_max"], n_desica=n_des)
    return _cached(ctx, ("mh", case), build)


def cfg_t_house(ctx) -> float:
    return ctx["cfg"]["aux_extra"]["mech_t_house"]


def mech_heat_at(ctx, case, q) -> float:
    """還気 q m³/h で抜いたときの夏の機械室温度（単調減少の確認用）。"""
    m = mech_heat(ctx, case)
    return m["T_house"] + m["Q_W"] / (m["H_mr"] + 0.34 * q)


# ------------------------------------------------------------------ 9.5 盤
def panel_check(ctx, case, panel=None) -> dict:
    """MC-4・MC-5 の回路数と、盤の寸法案（P0/P1/P2）。寸法案の提示まで（spec の MC-4 は変えない）。"""
    def build():
        cfg = ctx["cfg"]
        rc = ctx["spec"]["receptacles"]
        gen = len({i["circuit"] for i in rc["items"]})
        ded = rc["dedicated"]
        ded_non = sum(d["circuits"] for d in ded if not d.get("essential"))
        ded_ess = sum(d["circuits"] for d in ded if d.get("essential"))
        pn = cfg["panel"]
        other4 = sum(pn["other"].values())
        other5 = sum(pn["mc5_other"].values())
        mc1_circ = next(d["circuits"] for d in ded if d["id"] == "PD2-06")
        mc2_circ = next(d["circuits"] for d in ded if d["id"] == "PD2-07")
        mc4 = gen + ded_non + other4
        mc5 = ded_ess + other5
        notes = []
        if case != "A":
            n = vent_check(ctx, "B")["B"]["n_desica"]
            zl = zone_loads(ctx, case)
            n_ac = sum(r["n_units"] for r in zl if r["is_zone"])
            out_units = outage_units(ctx, case)
            n_out = out_units["n_units_max"]
            n_aux = sum(m["n_units"] for m in unconditioned_temps(ctx, case, "winter")["measures"])
            ac_m = 1 if mech_heat(ctx, case)["measure_key"] == "ac" else 0
            mc5 += -mc1_circ + 1 + n_out + ac_m
            mc4 += -mc2_circ + (n - 1) + (n_ac - n_out) + n_aux
            notes = [f"MC-1 {mc1_circ} 回路（MC-5）・MC-2 {mc2_circ} 回路（MC-4）を除く", f"デシカ {n} 台（1 台は停電時の換気用に MC-5）",
                     f"室内機 {n_ac} 台（停電時に使う {n_out} 台は MC-5）", f"補助暖房 {n_aux} 台（MC-4）", f"AC-M {ac_m} 台（MC-5）"]
        sp = cfg["panel"]["spare"]
        need4 = math.ceil(mc4 * (1 + sp) - 1e-9)
        need5 = math.ceil(mc5 * (1 + sp) - 1e-9)
        sizes = cfg["panel"]["sizes"]
        opt = "P0" if need4 <= sizes["P0"]["max_branches"] else "P1" if need4 <= sizes["P1"]["max_branches"] else "P2" if need4 <= sizes["P2"]["max_branches"] else None
        mc5_ok = need5 <= sizes["MC5"]["max_branches"]
        return dict(mc4_circuits=mc4, mc5_circuits=mc5, need_mc4=need4, need_mc5=need5, general=gen, dedicated_non_essential=ded_non, dedicated_essential=ded_ess,
                    other4=other4, other5=other5, option=opt, mc5_ok=mc5_ok, notes=notes, cost_man=cfg["costs"]["panel"].get(opt, 0.0) if opt else None)
    r = dict(_cached(ctx, ("panel", case), build))
    use = panel or r["option"]
    r["use"] = use
    if use:
        r["rects"] = [(i, list(rc), h_, z0) for i, rc, h_, z0 in ctx["cfg"]["mech_room"]["panels"][use]]
    else:
        r["rects"] = []
    r["ok"] = bool(use) and r["mc5_ok"] and _panel_geometry_ok(ctx, case, use)
    return r


def _panel_geometry_ok(ctx, case, use) -> bool:
    if not use:
        return False
    lay = mech_layout(ctx, case, panel=use)
    return lay["checks"]["panels_ok"]


# ------------------------------------------------------------------ 8 停電時
def outage_units(ctx, case) -> dict:
    """停電時（OB-1 42kWh・寿命末期・低温、判定 2 日）に運転できる室内機の台数と室。天気 3 状態。"""
    def build():
        cfg = ctx["cfg"]
        bt = ctx["spec"]["battery"]
        og = LS.outage(ctx)
        E = og["avail_kwh"]
        days = bt["design"]["days"]
        D0 = sum(v for _, v in bt["minimum_items"])
        pv = dict(zero=0.0, cloudy=og["pv_cloudy"], avg=og["pv_avg"])
        fan_kwh = cfg["desica"]["fan_w"] * 24 / 1000.0
        vent_item = next(v for n, v in bt["minimum_items"] if n.startswith("換気"))
        D = D0 if case == "A" else D0 - vent_item + fan_kwh
        h48 = E / D * 24
        S_w = {w: (E + p * days) / days - D for w, p in pv.items()}
        pcs = ctx["spec"]["pv_self"]["pcs_kw"]["battery"]
        cap_kw = pcs - cfg["outage"]["other_kw"]
        res = dict(E=E, days=days, D=D, h48=h48, h48_ok=h48 >= og["req_h"]["D"], S_w=S_w, pv=pv, cap_kw=cap_kw, case=case)
        if case == "A":
            dis = next(v for n, v in bt["disaster_items"] if n.startswith("HP空調"))
            west = [z for z in zones(ctx) if np.mean([sum(x for x in (r[0] + r[2],) ) / 2 for n in zone_nodes(ctx, z) for _, r in [n["rects"][0]]]) < 5400]
            res["system_kwh"] = dis
            res["system_rooms"] = west
            res["by_weather"] = {w: dict(n_units=(1 if S_w[w] >= dis else 0), rooms=(west if S_w[w] >= dis else []), margin=S_w[w] - dis) for w in pv}
            res["n_units_max"] = 0
            return res
        ind = ctx["hl"]["indoor"]
        t_out = ctx["spec"]["pv_self"]["t_month"][0]
        tset = cfg["outage"]["t_set"]
        cop = cfg["outage"]["cop"]
        eta_s, _ = _eta(ctx, case)
        sup = vent_check(ctx, "B")["B"]["supply"]
        e = {}
        for z in zones(ctx):
            nodes = zone_nodes(ctx, z)
            UA = sum(n["UA"] + n["H_inf"] for n in nodes)
            e[z] = (UA + 0.34 * sup[z] * (1 - eta_s)) * (tset - t_out) * 24 / cop / 1000.0
        res["e_kwh_day"] = e
        by = {}
        for w in pv:
            tot, kw, rooms = 0.0, 0.0, []
            for z in cfg["outage"]["priority"]:
                nu = next(r["n_units"] for r in zone_loads(ctx, case) if r["zone"] == z)
                add_e = e[z]
                add_kw = e[z] / 24 * 1.5
                if tot + add_e <= S_w[w] + 1e-9 and kw + add_kw <= cap_kw + 1e-9:
                    tot += add_e
                    kw += add_kw
                    rooms.append((z, nu))
            by[w] = dict(n_units=sum(nu for _, nu in rooms), n_zones=len(rooms), rooms=[z for z, _ in rooms], used_kwh=tot, margin=S_w[w] - tot, input_kw=kw)
        res["by_weather"] = by
        res["n_units_max"] = max(v["n_units"] for v in by.values())
        res["zones_max"] = max(v["n_zones"] for v in by.values())
        return res
    return _cached(ctx, ("outage", case), build)


# ------------------------------------------------------------------ 9.2〜9.4 機械室の配置・判定
def _plan_overlap(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def layout_items(ctx, case, n_desica=None) -> list:
    """機器一覧 [{id, name, rect, h, z0, kg}]。spec.mech_rooms.equipment に hvac_v75.mech_room の差分を適用（spec 本体は変えない）。"""
    cfg = ctx["cfg"]
    base = [dict(id=e[0], name=e[2], rect=list(e[3]), h=e[4], z0=e[5], kg=e[6]) for e in ctx["spec"]["mech_rooms"]["equipment"]]
    mrc = cfg["mech_room"]
    def mk(e):
        return dict(id=e[0], name=e[2], rect=list(e[3]), h=e[4], z0=e[5], kg=e[6])
    if case == "A":
        items = [i for i in base if i["id"] not in mrc["A"]["remove"]] + [mk(e) for e in mrc["A"]["add"]]
    else:
        n = n_desica if n_desica is not None else vent_check(ctx, "B")["B"]["n_desica"]
        add = {e[0]: mk(e) for e in mrc["B"]["add"]}
        if n <= 1:
            items = [i for i in base if i["id"] not in ("MC-1", "MC-2")] + [add["DH-1"]]
        elif n == 2:
            items = [i for i in base if i["id"] not in mrc["B"]["remove"]] + [add["DH-1"], add["DH-2"], add["MC-8"]]
        else:
            # 3 台以上: 2 号機の東にもう 1 台置く案（機械室の南壁側の空きに入らない）を試す
            items = [i for i in base if i["id"] not in mrc["B"]["remove"]] + [add["DH-1"], add["DH-2"], add["MC-8"]]
            x0 = add["MC-8"]["rect"][2] + 50
            for k in range(3, n + 1):
                items.append(dict(id=f"DH-{k}", name=f"デシカ HDHVP20A {k} 号機", rect=[x0, 6280, x0 + 700, 7000], h=1280, z0=0, kg=135))
                x0 += 750
        if mech_heat(ctx, case)["measure_key"] == "ac":
            items.append(mk(mrc["B"]["ac_mech"]))
    return items


def _swing_zone(ctx):
    h = ctx["h"]
    for (did, room, op) in h.mech_doors:
        ww = op.wall
        hs = 1 if op.hinge == 0 else -1
        hu = op.u0 if op.hinge == 0 else op.u1
        if ww.axis == "y":
            hp, sd = (ww.c + op.swing * ww.t / 2, hu), (op.swing, hs)
        else:
            hp, sd = (hu, ww.c + op.swing * ww.t / 2), (hs, op.swing)
        return h.swing_zone(op, hp, sd)
    raise ValueError("機械室の扉がない")


def _rect_box(r):
    from shapely.geometry import box as sbox
    return sbox(*r)


def mech_layout(ctx, case, n_desica=None, panel=None) -> dict:
    """機械室の配置案の判定（§9.3）と床荷重・搬入（§9.4）。"""
    mr = ctx["spec"]["mech_rooms"]
    cfg = ctx["cfg"]
    items = layout_items(ctx, case, n_desica)
    rect = mr["rect"]
    floor_items = [i for i in items if i["z0"] == 0]
    low = [i for i in items if i["z0"] < 2000]
    ck = {}
    ck["in_rect"] = [i["id"] for i in items if not (i["rect"][0] >= rect[0] and i["rect"][1] >= rect[1] and i["rect"][2] <= rect[2] and i["rect"][3] <= rect[3])]
    ov = []
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            A, B = items[a], items[b]
            if _plan_overlap(A["rect"], B["rect"]) > 1.0 and A["z0"] < B["z0"] + B["h"] and B["z0"] < A["z0"] + A["h"]:
                ov.append((A["id"], B["id"]))
    ck["overlap"] = ov
    ps = mr["ps_m"]
    so = [s[2] for s in mr["slab_openings"]]
    ck["ps_so"] = [i["id"] for i in floor_items if _plan_overlap(i["rect"], ps) > 1.0 or any(_plan_overlap(i["rect"], s) > 1.0 for s in so)]
    sw = _swing_zone(ctx)
    ck["swing"] = [i["id"] for i in low if _rect_box(i["rect"]).intersection(sw).area > 1.0]
    ck["aisle_mm"] = (min(i["rect"][1] for i in floor_items) - rect[1]) if floor_items else 9999
    ck["aisle_ok"] = ck["aisle_mm"] >= mr["aisle_min"]
    fc = cfg["desica"]["front_clear"]
    fr = []
    for i in items:
        if i["id"].startswith("DH-"):
            zone = [i["rect"][0], i["rect"][1] - fc, i["rect"][2], i["rect"][1]]
            for o in low:
                if o["id"] != i["id"] and _plan_overlap(zone, o["rect"]) > 1.0:
                    fr.append((i["id"], o["id"]))
            if _rect_box(zone).intersection(sw).area > 1.0:
                fr.append((i["id"], "MD-1 軌跡"))
            if zone[1] < rect[1]:
                fr.append((i["id"], "室外"))
    ck["front_clear"] = fr
    ceil_h = ctx["spec"]["building"]["story_heights"]["2F"] - ctx["spec"]["building"]["slab"]
    ck["ceiling"] = [i["id"] for i in items if i["z0"] >= 2000 and i["z0"] + i["h"] > ceil_h]
    # 盤（壁掛け）
    pr = panel or panel_pick(ctx, case)
    pan_ok = True
    pdet = []
    if pr:
        for pid, prect, ph, pz0 in cfg["mech_room"]["panels"][pr]:
            # 現行の MC-4・MC-5・MC-9 は spec の機器。ここでは提案する盤だけを確認する
            pz1 = pz0 + ph
            hits = [i["id"] for i in items if i["id"] != "MC-4" and _plan_overlap(prect, i["rect"]) > 1.0 and i["z0"] < pz1 and pz0 < i["z0"] + i["h"]]
            inroom = prect[0] >= rect[0] and prect[1] >= rect[1] and prect[2] <= rect[2] and prect[3] <= rect[3]
            swh = _rect_box(prect).intersection(sw).area > 1.0
            # 盤前の作業空間（壁から 800）に床置き機器がない
            wall_east = abs(prect[2] - rect[2]) <= 10
            fz = [prect[0] - cfg["panel"]["front_clear"], prect[1], prect[0], prect[3]] if wall_east else [prect[2], prect[1], prect[2] + cfg["panel"]["front_clear"], prect[3]]
            fhits = [i["id"] for i in floor_items if _plan_overlap(fz, i["rect"]) > 1.0]
            fsw = _rect_box(fz).intersection(sw).area > 1.0
            ok = inroom and not hits and not swh and not fhits and not fsw and ph + pz0 <= 2000
            pan_ok = pan_ok and ok
            pdet.append(dict(id=pid, rect=prect, z0=pz0, h=ph, in_room=inroom, hits=hits, swing=swh, front_hits=fhits, front_swing=fsw, ok=ok))
    ck["panels_ok"] = pan_ok if pr else False
    ck["panel_detail"] = pdet
    fl = cfg["floor_load"]
    area = (rect[2] - rect[0]) * (rect[3] - rect[1]) / 1e6
    avg = sum(i["kg"] for i in floor_items) * 9.81 / area
    loc = {i["id"]: i["kg"] * 9.81 / ((i["rect"][2] - i["rect"][0]) * (i["rect"][3] - i["rect"][1]) / 1e6) for i in floor_items}
    base_loc = max(e[6] * 9.81 / ((e[3][2] - e[3][0]) * (e[3][3] - e[3][1]) / 1e6) for e in mr["equipment"] if e[5] == 0)
    lim_loc = max(fl["local_max"], base_loc)
    ck["floor"] = dict(avg_N_m2=avg, max_local_N_m2=max(loc.values()) if loc else 0.0, local=loc, avg_ok=avg <= fl["avg_max"], local_ok=(max(loc.values()) if loc else 0.0) <= lim_loc + 1e-6,
                       local_limit=lim_loc, base_local=base_loc)
    dl = cfg["delivery"]
    corridor = next(n for n in ctx["rooms"] if n["id"] == "2F 廊下（西）")["rects"][0][1]
    cw = min(corridor[3] - corridor[1], corridor[2] - corridor[0])
    stair_w = ctx["spec"]["requirements"]["stair"]["min_width_req"]
    dv = {}
    for i in items:
        if i["id"].startswith("DH-") or i["id"] == "AC-M":
            dims = sorted([i["rect"][2] - i["rect"][0], i["rect"][3] - i["rect"][1], i["h"]])
            need = dims[1] + dl["margin"]
            dv[i["id"]] = dict(dims=dims, need=need, door=dl["door_clear"], corridor=cw, stair=stair_w, h_ok=i["h"] <= dl["door_h"],
                               ok=need <= min(dl["door_clear"], cw, stair_w) and i["h"] <= dl["door_h"])
    ck["delivery"] = dv
    tot_ok = (not ck["in_rect"] and not ck["overlap"] and not ck["ps_so"] and not ck["swing"] and ck["aisle_ok"] and not ck["front_clear"]
              and not ck["ceiling"] and ck["floor"]["avg_ok"] and ck["floor"]["local_ok"] and all(v["ok"] for v in dv.values()))
    nd = sum(1 for i in items if i["id"].startswith("DH-"))
    free = area - sum((i["rect"][2] - i["rect"][0]) * (i["rect"][3] - i["rect"][1]) / 1e6 for i in floor_items)
    mc1 = next((i for i in items if i["id"] == "MC-1"), None)
    roof_kg = (mc1["kg"] if mc1 else 0.0) + (cfg["roof_unit_kg"] * sum(r["n_units"] for r in zone_loads(ctx, case) if r["is_zone"]) if case != "A" else 0.0)
    return dict(items=items, checks=ck, ok=tot_ok and (pan_ok if pr else True), layout_ok=tot_ok, n_desica=nd, free_floor_m2=free,
                floor_load=dict(avg_N_m2=ck["floor"]["avg_N_m2"], max_local_N_m2=ck["floor"]["max_local_N_m2"]),
                delivery=dv, roof_kg=roof_kg, panel=pr)


def panel_pick(ctx, case):
    return panel_check(ctx, case)["option"]


# ------------------------------------------------------------------ 4.8 冷媒配管の経路と貫通
def _nearest_point(rects, xy, inset=50.0):
    """矩形群の中で xy に最も近い点（辺から inset 内側）。"""
    best = None
    for fl, (x0, y0, x1, y1) in rects:
        px = min(max(xy[0], x0 + inset), x1 - inset)
        py = min(max(xy[1], y0 + inset), y1 - inset)
        d = abs(px - xy[0]) + abs(py - xy[1])
        if best is None or d < best[0]:
            best = (d, (px, py), fl)
    return best[1], best[2]


def _rc_crossings(ctx, p, q):
    """x 方向 → y 方向の経路 p→q が RC 線を横切る点 [(x, y, 線名)]。"""
    bl = ctx["spec"]["building"]
    gx = np.cumsum(bl["grid_x"]).tolist()
    gy = np.cumsum(bl["grid_y"]).tolist()
    xl = {"X2": gx[0], "X3": gx[1]}
    out = []
    (x0, y0), (x1, y1) = p, q
    for nm, xv in xl.items():
        if min(x0, x1) < xv < max(x0, x1):
            out.append((xv, y0, nm))
    for nm, yv in (("Y3", gy[1]),):
        if min(y0, y1) < yv < max(y0, y1):
            out.append((x1, yv, nm))
    yv = gy[0]
    if min(y0, y1) < yv < max(y0, y1) and gx[0] <= x1 <= gx[1]:
        out.append((x1, yv, "Y2"))
    return out


def pipe_routes(ctx, case) -> list:
    """B・C の冷媒配管（概算）: ゾーンごとの立て管・長さ・新設 RC 貫通・超過フラグ。"""
    def build():
        cfg = ctx["cfg"]
        pp, rs = cfg["pipe"], cfg["risers"]
        sleeves = [(s[0], s[2]) for s in ctx["spec"]["mech_rooms"]["sleeves"] if s[0].startswith("SX-")]
        rows = []
        for z in zones(ctx):
            rects = [r for n in zone_nodes(ctx, z) for r in n["rects"]]
            fl0 = rects[0][0]
            best = None
            for rk, rv in rs.items():
                if fl0 == "1F":
                    p, fl = _nearest_point(rects, rv["xy_1f"])
                    xy_v = rv["xy_1f"]
                else:
                    p, fl = _nearest_point(rects, rv["xy_rf"])
                    xy_v = rv["xy_rf"]
                hz = abs(p[0] - xy_v[0]) + abs(p[1] - xy_v[1])
                vert = pp["v_1f"] if fl0 == "1F" else pp["v_2f"]
                extra = 0.0
                if fl0 == "1F" and rk == "W":
                    extra = (abs(rv["xy_1f"][0] - rv["xy_rf"][0]) + abs(rv["xy_1f"][1] - rv["xy_rf"][1])) / 1000.0
                L = hz / 1000.0 + vert + extra + pp["roof"]
                if best is None or L < best["L"]:
                    best = dict(zone=z, riser=rk, riser_id=rv["id_rf"], L=L, point=p, floor=fl0, xy_v=xy_v)
            cr = _rc_crossings(ctx, best["point"], best["xy_v"])
            new, reuse = [], []
            for x, y, nm in cr:
                near = [sid for sid, sxy in sleeves if abs(sxy[0] - x) + abs(sxy[1] - y) <= pp["reuse_sleeve_mm"] * 1.0 and fl0 == "2F"]
                (reuse if near else new).append((nm, near[0] if near else None))
            theater = 1 if z == "シアター" else 0
            best.update(over=best["L"] > pp["max_m"], rc_new=len(new), rc_reuse=len(reuse), crossings=[(nm, sid) for nm, sid in new + reuse],
                        theater_penetrations=theater, n_units=next(r["n_units"] for r in zone_loads(ctx, case) if r["zone"] == z))
            rows.append(best)
        return rows
    return _cached(ctx, ("pipes", case), build)


def pipe_summary(ctx, case) -> dict:
    """新設貫通の合計（RC 壁・2F スラブ・RF）。立て管ごとに 1 か所。シアターの遮音層の貫通は RC 壁に別に足す。"""
    rows = pipe_routes(ctx, case)
    used = sorted({r["riser"] for r in rows})
    rs = ctx["cfg"]["risers"]
    roof = len(used)
    slab = sum(1 for k in used if "id_slab" in rs[k])
    rc = sum(r["rc_new"] for r in rows) + sum(r["theater_penetrations"] for r in rows)
    return dict(rc_wall=rc, slab=slab, roof=roof, risers=used, roof_ids=[rs[k]["id_rf"] for k in used], over=[r["zone"] for r in rows if r["over"]])


# ------------------------------------------------------------------ 7 費用
def _units_total(ctx, case):
    zl = [r for r in zone_loads(ctx, case) if r["is_zone"]]
    n = sum(r["n_units"] for r in zl)
    cost = sum(r["n_units"] * r["unit_cost_man"] for r in zl)
    if mech_heat(ctx, case)["measure_key"] == "ac":
        n += 1
        cost += ctx["cfg"]["ac_classes"][0][2]
    return n, cost


def costs(ctx, case, res=None, init_factor=1.0) -> dict:
    """初期費用（万円・±30%）・維持・更新・累積（0〜30 年）・15/30 年総費用。電気代は S66 比（買電ベース）の差。"""
    cfg = ctx["cfg"]
    cc = cfg["costs"]
    res = res or simulate_case(ctx, case)
    vc = vent_check(ctx, "A" if case == "A" else "B")
    n_des = vc["A" if case == "A" else "B"]["n_desica"]
    circ = ctx["spec"]["receptacles"]["cost_unit_yen"]["circuit"] / 1e4
    init = {}
    if case == "A":
        a = cc["A"]
        init["全館空調 MC-1（2 系統・全熱交換・据付）"] = a["mc1"]
        init["ダクト・吹出口・還気口・ダンパー・保温"] = a["duct"]
        init["ゾーン制御・センサー"] = a["control"]
        init["換気ダクト（デシカ分）"] = a["vent_duct"]
    else:
        b = cc["B"]
        n_ac, ac_cost = _units_total(ctx, case)
        ps = pipe_summary(ctx, case)
        init["ルームエアコン（本体＋標準工事＋RC 隠蔽配管・ドレン・専用回路）"] = ac_cost
        init["室外機架台（屋上）・防振"] = b["roof_stand_each"] * n_ac
        init["換気ダクト一式（給気・還気）"] = b["vent_duct"]
        init["ルール運転の制御（連携・センサー）"] = b["control_each"] * n_ac + b["control_common"]
        init["新設貫通（RC 壁）"] = cc["penetration"]["rc_wall"] * ps["rc_wall"]
        init["新設貫通（2F スラブ）"] = cc["penetration"]["slab"] * ps["slab"]
        init["新設貫通（RF・防水納まり）"] = cc["penetration"]["roof"] * ps["roof"]
        aux = unconditioned_temps(ctx, case, "winter")["measures"]
        init["補助暖房"] = sum(m["cost_man"] for m in aux)
    init[f"デシカ HDHVP20A {n_des} 台（本体・据付）"] = cc["desica_each"] * n_des
    init["デシカの専用回路"] = circ * n_des
    pc = panel_check(ctx, case)
    init[f"盤（MC-4 案 {pc['option']}）"] = pc["cost_man"] if pc["cost_man"] is not None else 0.0
    if case == "C":
        init["空気清浄機 MC75 相当 2 台"] = cfg["mc75"]["cost_man"] * 2
    init = {k: v * init_factor for k, v in init.items()}
    total = sum(init.values())
    band = cc["band"]
    mt = cc["maint_year"]
    if case == "A":
        maint = mt["A"] + mt["desica_each"] * n_des
    else:
        n_ac, _ = _units_total(ctx, case)
        maint = mt["ac_each"] * n_ac + mt["desica_each"] * n_des
        if case == "C":
            maint += cfg["mc75"]["filter_man_year"] * 2
    rp = cc["replace"]
    Y = cc["years"]
    rep = []
    if case == "A":
        rep.append((rp["mc1_year"], rp["mc1_man"], "MC-1 更新（MP-13）"))
        rep.append((rp["desica_year"], cc["desica_each"] * n_des, "デシカ更新"))
    else:
        _, ac_cost = _units_total(ctx, case)
        k = 1
        while rp["ac_year"] * k < Y:
            rep.append((rp["ac_year"] * k, ac_cost * rp["ac_ratio"], "ルームエアコン更新（初期の 80%）"))
            k += 1
        k = 1
        while rp["desica_year"] * k < Y:
            rep.append((rp["desica_year"] * k, cc["desica_each"] * n_des, "デシカ更新"))
            k += 1
        if case == "C":
            k = 1
            while cfg["mc75"]["life_y"] * k < Y:
                rep.append((cfg["mc75"]["life_y"] * k, cfg["mc75"]["cost_man"] * 2, "空気清浄機更新"))
                k += 1
    elec = res["d_yen"] / 1e4
    cum = [total]
    for y in range(1, Y + 1):
        cum.append(cum[-1] + elec + maint + sum(c for yr, c, _ in rep if yr == y))
    return dict(initial=init, initial_total=total, initial_lo=total * (1 - band), initial_hi=total * (1 + band), elec_man_year=elec, maint_year=maint,
                annual_running=elec + maint, replacements=rep, cum=cum, total15=cum[15], total30=cum[Y], d_yen=res["d_yen"], grid=res["grid"])


# ------------------------------------------------------------------ 10 判定・感度
def gates(ctx, case) -> dict:
    """必須条件 H1〜H5（§10.1）。"""
    cfg = ctx["cfg"]
    vc = vent_check(ctx, "A" if case == "A" else "B")
    c = "A" if case == "A" else "B"
    lay = mech_layout(ctx, case)
    g = {"H1": bool(lay["ok"])}
    Qc = vc[c]["Q"]
    g["H2"] = (Qc >= vc["Q_design"] - 1e-9) if case == "A" else (vc[c]["n_desica"] * vc["per_unit_m3h"] >= vc["Q_design"] - 1e-9)
    zl = zone_loads(ctx, case)
    if case == "A":
        peak = max(sum(r["heat_W"] for r in zl), sum(r["cool_W"] for r in zl)) / 1000.0
        g["H3"] = sum(cfg["cases"]["A"]["systems_kw"]) >= peak
    else:
        sz = cfg["sizing"]
        g["H3"] = all(r["unit_kw_cool"] * r["n_units"] >= r["cool_W"] * sz["cool_margin"] / 1000.0 - 1e-9 and
                      r["unit_kw_heat"] * sz["low_temp_derate"] * r["n_units"] >= r["heat_W"] * sz["pull_up"] / 1000.0 - 1e-9 for r in zl if r["is_zone"])
    ut = unconditioned_temps(ctx, case, "winter")
    g["H4"] = ut["min_t"] >= cfg["criteria"]["t_min_unconditioned"] or all(m["ok"] for m in ut["measures"])
    g["H5"] = bool(outage_units(ctx, case)["h48_ok"])
    return g


def case_row(ctx, case, init_factor=1.0, price=None) -> dict:
    res = simulate_case(ctx, case)
    if price is not None:
        res = dict(res, d_yen=res["d_yen"] * price / LS.PRICES["kwh_yen"])
    k = costs(ctx, case, res, init_factor)
    og = outage_units(ctx, case)
    ml = mech_layout(ctx, case)
    return dict(case=case, total30=k["total30"], total15=k["total15"], initial=k["initial_total"], gates=gates(ctx, case),
                cloudy_units=og["by_weather"]["cloudy"]["n_units"], free_m2=ml["free_floor_m2"], d_yen=res["d_yen"])


def decide(rows, cfg) -> dict:
    """推奨案を決める純粋関数。入力は A・B・C の行（case・total30・gates・wins・cloudy_units・free_m2）と cfg だけ。
    H1〜H5 を満たす A・B のうち 30 年総費用が最小。差が次点の tie_pct 未満なら同等として、感度の勝ち数・曇天の運転台数・機械室の空きの順で決める。"""
    tie_pct = cfg["decision"]["tie_pct"]
    cand = [r for r in rows if r["case"] in ("A", "B") and all(r["gates"].values())]
    if not cand:
        return dict(case=None, reason=["H1〜H5 をすべて満たす案がない"], tie=False, margin_pct=None, ranking=[], rejected=[r["case"] for r in rows if r["case"] in ("A", "B")])
    cand.sort(key=lambda r: (r["total30"], r["case"]))
    best = cand[0]
    rej = [r["case"] for r in rows if r["case"] in ("A", "B") and r not in cand]
    reason = []
    if rej:
        reason.append("必須条件を満たさない案: " + "・".join(rej))
    if len(cand) == 1:
        reason.append(f"必須条件を満たす案は {best['case']} だけ")
        return dict(case=best["case"], reason=reason, tie=False, margin_pct=None, ranking=[best["case"]], rejected=rej)
    second = cand[1]
    margin = (second["total30"] - best["total30"]) / second["total30"] * 100.0
    ranking = [r["case"] for r in cand]
    if margin >= tie_pct:
        reason.append(f"30 年総費用が最小（次点との差 {margin:.1f}% ≧ {tie_pct}%）")
        return dict(case=best["case"], reason=reason, tie=False, margin_pct=margin, ranking=ranking, rejected=rej)
    reason.append(f"30 年総費用の差 {margin:.1f}% は {tie_pct}% 未満で、仮定の幅の内（同等）")
    keys = [("wins", "感度シナリオで最小になった回数"), ("cloudy_units", "停電の曇天で運転できる台数"), ("free_m2", "機械室の床の空き面積")]
    pick = None
    for k, lab in keys:
        a, b = best.get(k, 0), second.get(k, 0)
        if abs(a - b) > 1e-9:
            pick = best if a > b else second
            reason.append(f"{lab}: {best['case']}＝{a:g}・{second['case']}＝{b:g} → {pick['case']}")
            break
        reason.append(f"{lab}は同じ（{a:g}）")
    if pick is None:
        pick = best
        reason.append("すべて同じ → 30 年総費用が小さい方")
    return dict(case=pick["case"], reason=reason, tie=True, margin_pct=margin, ranking=ranking, rejected=rej)


SENS = [("S0", "中央", {}, {}, None),
        ("S1", "初期費用 A −30%・B（C）＋30%", {}, {"A": 0.7, "B": 1.3, "C": 1.3}, None),
        ("S2", "初期費用 A ＋30%・B（C）−30%", {}, {"A": 1.3, "B": 0.7, "C": 0.7}, None),
        ("S3", "デシカの顕熱回収 0.5", {"desica.sens_recovery": 0.5}, {}, None),
        ("S4", "デシカの潜熱回収 0.7", {"desica.lat_recovery": 0.7}, {}, None),
        ("S5", "ルール運転 α 0.3", {"rules.alpha": 0.3}, {}, None),
        ("S6", "ルール運転 α 0.7", {"rules.alpha": 0.7}, {}, None),
        ("S7", "B の SCOP・SEER −15%", {"@B_eff": 0.85}, {}, None),
        ("S8", "B の SCOP・SEER ＋15%", {"@B_eff": 1.15}, {}, None),
        ("S9", "A の循環送風 0kW", {"cases.A.fan_kw": 0.0}, {}, None),
        ("S10", "A の循環送風 0.20kW", {"cases.A.fan_kw": 0.20}, {}, None),
        ("S11", "電気 30 円/kWh", {}, {}, 30.0),
        ("S12", "電気 40 円/kWh", {}, {}, 40.0)]


def _scen_ctx(ctx, upd):
    u = dict(upd)
    f = u.pop("@B_eff", None)
    if f is not None:
        b = ctx["cfg"]["cases"]["B"]
        u["cases.B.scop"] = b["scop"] * f
        u["cases.B.seer"] = b["seer"] * f
    return derive(ctx, u)


def sensitivity(ctx) -> list:
    """S0〜S12 の A・B・C の 30 年総費用と順位。decide の同点処理に使う勝ち数も数える。"""
    def build():
        out = []
        for sid, label, upd, fac, price in SENS:
            c2 = _scen_ctx(ctx, upd)
            vals = {cs: case_row(c2, cs, fac.get(cs, 1.0), price) for cs in CASES}
            ab = sorted(("A", "B"), key=lambda k: (vals[k]["total30"], k))
            order = sorted(CASES, key=lambda k: (vals[k]["total30"], k))
            out.append(dict(id=sid, label=label, total30={k: vals[k]["total30"] for k in CASES}, rank=order, winner_ab=ab[0],
                            gates_ok={k: all(vals[k]["gates"].values()) for k in CASES}))
        base = out[0]["rank"]
        for r in out:
            r["flips"] = r["winner_ab"] != out[0]["winner_ab"]
        return out
    return _cached(ctx, "sens", build)


def wins(ctx, relax=False) -> dict:
    """感度シナリオで A・B のうち 30 年総費用が小さかった回数（必須条件を満たす案だけ数える。relax なら条件を無視）。"""
    s = sensitivity(ctx)
    return {k: sum(1 for r in s if r["winner_ab"] == k and (relax or r["gates_ok"][k])) for k in ("A", "B")}


def decision(ctx, relax_a_h3=False) -> dict:
    """推奨案。relax_a_h3 は A の H3（2 系統の容量）を警告扱いにした場合の参考判定。"""
    w = wins(ctx, relax_a_h3)
    rows = []
    for cs in CASES:
        r = case_row(ctx, cs)
        r["wins"] = w.get(cs, 0)
        if relax_a_h3 and cs == "A":
            r["gates"] = dict(r["gates"], H3=True)
        rows.append(r)
    d = decide(rows, ctx["cfg"])
    d["rows"] = rows
    d["wins"] = w
    d["flips"] = sum(1 for r in sensitivity(ctx) if r["flips"])
    return d


# ------------------------------------------------------------------ 11 成果物
def collect(ctx) -> dict:
    """文書・CSV・グラフに使う値をまとめる（すべて計算結果）。"""
    def build():
        D = {}
        D["vent"] = vent_check(ctx, "B")
        D["vent_A"] = vent_check(ctx, "A")
        D["zl"] = {cs: zone_loads(ctx, cs) for cs in CASES}
        D["res"] = {cs: simulate_case(ctx, cs) for cs in CASES}
        D["cost"] = {cs: costs(ctx, cs, D["res"][cs]) for cs in CASES}
        D["ann"] = {cs: annual(ctx, cs) for cs in CASES}
        D["ref"] = annual_ref(ctx)
        D["s66"] = _s66(ctx)
        D["gates"] = {cs: gates(ctx, cs) for cs in CASES}
        D["outage"] = {cs: outage_units(ctx, cs) for cs in CASES}
        D["layout"] = {cs: mech_layout(ctx, cs) for cs in CASES}
        D["mh"] = {cs: mech_heat(ctx, cs) for cs in CASES}
        D["panel"] = {cs: panel_check(ctx, cs) for cs in CASES}
        D["pipes"] = pipe_routes(ctx, "B")
        D["pipe_sum"] = pipe_summary(ctx, "B")
        D["sens"] = sensitivity(ctx)
        D["decision"] = decision(ctx)
        D["decision_relaxed"] = decision(ctx, True)
        D["temps_w"] = unconditioned_temps(ctx, "B", "winter")
        D["temps_s"] = unconditioned_temps(ctx, "B", "summer")
        D["solar"] = room_solar_peak(ctx)
        D["hours"] = zone_hours(ctx)
        D["units"] = {cs: _units_total(ctx, cs) for cs in ("B", "C")}
        return D
    return _cached(ctx, "collect", build)


def rec_name(ctx) -> str:
    d = collect(ctx)["decision"]
    return d["case"] or "なし"


def summary_numbers(ctx) -> dict:
    D = collect(ctx)
    return dict(Q_design=int(D["vent"]["Q_design"]), n_desica=D["vent"]["B"]["n_desica"], rec=rec_name(ctx), B30=round(D["cost"]["B"]["total30"]),
                A30=round(D["cost"]["A"]["total30"]), C30=round(D["cost"]["C"]["total30"]))


def _r(x, nd=1):
    return round(float(x), nd)


def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def csv_tables(ctx) -> dict:
    """CSV 6 本の (列, 行) を作る。数値は丸めて固定桁。"""
    D = collect(ctx)
    out = {}
    # rooms
    cols = ["区分", "ゾーン・室", "階", "面積m2", "容積m3", "UA W/K", "窓m2", "給気B m3/h", "日射 非同時最大 W", "A 暖房W", "A 冷房顕熱W", "A 冷房潜熱W",
            "B 暖房W", "B 冷房顕熱W", "B 冷房潜熱W", "B 要求kW", "B 区分 冷房kW", "B 台数", "運転 h/日", "係数 f", "冬の推定温度 ℃", "夏の推定温度 ℃"]
    rows = []
    zA = {r["zone"]: r for r in D["zl"]["A"]}
    zB = {r["zone"]: r for r in D["zl"]["B"]}
    for z in zones(ctx):
        a, b = zA[z], zB[z]
        fl = "+".join(sorted({n["floor"] for n in zone_nodes(ctx, z)}))
        rows.append({"区分": "空調ゾーン", "ゾーン・室": z, "階": fl, "面積m2": _r(a["area"], 2), "容積m3": _r(a["vol"], 1), "UA W/K": _r(a["UA"], 2),
                     "窓m2": _r(a["win_m2"], 2), "給気B m3/h": _r(b["q_sa"], 1), "日射 非同時最大 W": _r(a["solar_W"], 0), "A 暖房W": _r(a["heat_W"], 0),
                     "A 冷房顕熱W": _r(a["cool_s_W"], 0), "A 冷房潜熱W": _r(a["cool_l_W"], 0), "B 暖房W": _r(b["heat_W"], 0), "B 冷房顕熱W": _r(b["cool_s_W"], 0),
                     "B 冷房潜熱W": _r(b["cool_l_W"], 0), "B 要求kW": _r(b["req_kW"], 2), "B 区分 冷房kW": b["unit_kw_cool"], "B 台数": b["n_units"],
                     "運転 h/日": _r(D["hours"][z]["hours"], 2), "係数 f": _r(D["hours"][z]["f"], 3), "冬の推定温度 ℃": _r(ctx["hl"]["indoor"]["t_win"], 1),
                     "夏の推定温度 ℃": _r(ctx["hl"]["indoor"]["t_sum"], 1)})
    ra = zA["その他の室"]
    rows.append({"区分": "非空調室（A は全室空調）", "ゾーン・室": "その他の室（合計）", "階": "1F+2F", "面積m2": _r(ra["area"], 2), "容積m3": _r(ra["vol"], 1), "UA W/K": _r(ra["UA"], 2),
                 "窓m2": _r(ra["win_m2"], 2), "給気B m3/h": 0, "日射 非同時最大 W": _r(ra["solar_W"], 0), "A 暖房W": _r(ra["heat_W"], 0), "A 冷房顕熱W": _r(ra["cool_s_W"], 0),
                 "A 冷房潜熱W": _r(ra["cool_l_W"], 0)})
    for n in ctx["rooms"]:
        if n["conditioned"]:
            continue
        rows.append({"区分": "非空調室", "ゾーン・室": n["id"], "階": n["floor"], "面積m2": _r(n["area"], 2), "容積m3": _r(n["vol"], 1), "UA W/K": _r(n["UA"], 2),
                     "窓m2": _r(sum(n["win"].values()), 2), "冬の推定温度 ℃": _r(D["temps_w"]["temps"][n["id"]], 1), "夏の推定温度 ℃": _r(D["temps_s"]["temps"][n["id"]], 1)})
    out["v75_rooms.csv"] = (cols, rows)
    # vent
    v = D["vent"]
    vr = [("Q_model", "現行モデルの換気量（0.5 回/h×RC 外面の床×2.9m）", v["Q_model"], "m3/h"), ("Q_legal_habitable", "0.5 回/h×空調ゾーンの容積", v["Q_legal_habitable"], "m3/h"),
          ("Q_legal_all", "0.5 回/h×全室（機械室・PS・DS・収納を除く）", v["Q_legal_all"], "m3/h"), ("Q_co2", "寝室 5 室 36.8＋他の居室 0.5 回/h", v["Q_co2"], "m3/h"),
          ("Q_person", "30m3/h・人×5 人（参考）", v["Q_person"], "m3/h"), ("Q_design", "max(Q_legal_all, Q_co2) を 10 単位で切り上げ", v["Q_design"], "m3/h"),
          ("n_air", "風量から（最大 250m3/h/台）", v["B"]["n_air"], "台"), ("n_dehum", "除湿から（2.7kg/h×0.8）", v["B"]["n_dehum"], "台"),
          ("n_hum", "加湿から（1.5kg/h×0.8。台数の判定には使わない）", v["B"]["n_hum"], "台"), ("n_desica", "デシカ台数 max(n_air, n_dehum)", v["B"]["n_desica"], "台"),
          ("hum_cap_ok", "加湿能力が冬の必要量以上か（B）", int(v["B"]["hum_cap_ok"]), "0/1"), ("dehum_cap_ok", "除湿能力が夏の必要量以上か（B）", int(v["B"]["dehum_cap_ok"]), "0/1"),
          ("rh_winter_B", "冬の設計時の達成湿度（B・21℃）", v["B"]["rh_winter_design"], "%"), ("rh_winter_A", "冬の設計時の達成湿度（A・21℃）", v["A"]["rh_winter_design"], "%"),
          ("dehum_need_B", "夏の除湿の必要量（B）", v["B"]["dehum_need_kg_h"], "kg/h"), ("hum_need_B", "冬の加湿の必要量（B）", v["B"]["hum_need_kg_h"], "kg/h"),
          ("n_dehum_old_basis", "参考: 人体潜熱を既存モデル（6 人＋運動 2 人）で見た場合の除湿側の台数", v["n_dehum_old_basis"], "台")]
    for z, q in v["B"]["supply"].items():
        vr.append((f"supply_B_{z}", f"給気 B・{z}", q, "m3/h"))
    for z, q in v["A"]["supply"].items():
        vr.append((f"supply_A_{z}", f"給気 A・{z}", q, "m3/h"))
    out["v75_vent.csv"] = (["項目", "内容", "値", "単位"], [{"項目": k, "内容": lab, "値": _r(x, 2), "単位": u} for k, lab, x, u in vr])
    # cases
    cols = ["ケース", "名称", "暖房kWh", "冷房kWh", "加湿kWh", "除湿kWh", "換気kWh", "送風kWh", "清浄機kWh", "補助kWh", "合計kWh", "総量ベース円/年", "買電kWh", "S66比 電気代円/年",
            "初期万円", "初期下限万円", "初期上限万円", "維持万円/年", "電気代差万円/年", "15年万円", "30年万円", "停電 日射ゼロ 台", "停電 曇天 台", "停電 晴天平均 台",
            "D 1日kWh", "D 持続h", "冬の達成湿度%", "室内機 台", "デシカ 台", "MC-4 回路", "MC-4 案", "推奨"]
    rows = []
    rec = rec_name(ctx)
    for cs in CASES:
        a, k, o = D["ann"][cs], D["cost"][cs], D["outage"][cs]
        vc = D["vent_A"]["A"] if cs == "A" else D["vent"]["B"]
        it = a["items"]
        rows.append({"ケース": cs, "名称": ctx["cfg"]["cases"][cs]["label"], "暖房kWh": _r(it["heat"], 1), "冷房kWh": _r(it["cool"], 1), "加湿kWh": _r(it["hum"], 1),
                     "除湿kWh": _r(it["dehum"], 1), "換気kWh": _r(it["vent"], 1), "送風kWh": _r(it["fan"], 1), "清浄機kWh": _r(it["purifier"], 1), "補助kWh": _r(it["aux"], 1),
                     "合計kWh": _r(a["total"], 1), "総量ベース円/年": _r(a["gross_yen"], 0), "買電kWh": _r(k["grid"], 1), "S66比 電気代円/年": _r(k["d_yen"], 0),
                     "初期万円": _r(k["initial_total"], 1), "初期下限万円": _r(k["initial_lo"], 1), "初期上限万円": _r(k["initial_hi"], 1), "維持万円/年": _r(k["maint_year"], 2),
                     "電気代差万円/年": _r(k["elec_man_year"], 2), "15年万円": _r(k["total15"], 1), "30年万円": _r(k["total30"], 1),
                     "停電 日射ゼロ 台": o["by_weather"]["zero"]["n_units"], "停電 曇天 台": o["by_weather"]["cloudy"]["n_units"], "停電 晴天平均 台": o["by_weather"]["avg"]["n_units"],
                     "D 1日kWh": _r(o["D"], 2), "D 持続h": _r(o["h48"], 1), "冬の達成湿度%": _r(vc["rh_winter_design"], 1),
                     "室内機 台": 0 if cs == "A" else D["units"][cs][0], "デシカ 台": vc["n_desica"], "MC-4 回路": D["panel"][cs]["mc4_circuits"], "MC-4 案": D["panel"][cs]["option"],
                     "推奨": "1" if cs == rec else ""})
    ref = D["ref"]
    rows.append({"ケース": "A_ref", "名称": "既存モデル S66 の再現", "暖房kWh": _r(ref["items"]["heat"], 1), "冷房kWh": _r(ref["items"]["cool"], 1), "加湿kWh": _r(ref["items"]["hum"], 1),
                 "除湿kWh": 0, "換気kWh": _r(ref["items"]["vent"], 1), "送風kWh": 0, "清浄機kWh": 0, "補助kWh": 0, "合計kWh": _r(ref["total"], 1),
                 "総量ベース円/年": _r(ref["gross_yen"], 0), "S66比 電気代円/年": 0})
    out["v75_cases.csv"] = (cols, rows)
    # sensitivity
    cols = ["ID", "変更", "A 30年万円", "B 30年万円", "C 30年万円", "順位", "A・B の最小", "中央と入れ替わり"]
    rows = [{"ID": r["id"], "変更": r["label"], "A 30年万円": _r(r["total30"]["A"], 1), "B 30年万円": _r(r["total30"]["B"], 1), "C 30年万円": _r(r["total30"]["C"], 1),
             "順位": ">".join(r["rank"]), "A・B の最小": r["winner_ab"], "中央と入れ替わり": "1" if r["flips"] else "0"} for r in D["sens"]]
    out["v75_sensitivity.csv"] = (cols, rows)
    # mech
    cols = ["区分", "案", "ID", "名称・内容", "x0", "y0", "x1", "y1", "z0", "高さ", "kg", "状態・値"]
    rows = []
    base = {e[0]: e for e in ctx["spec"]["mech_rooms"]["equipment"]}
    for cs in ("A", "B"):
        lay = D["layout"][cs]
        ids = {i["id"] for i in lay["items"]}
        for i in lay["items"]:
            st = "追加" if i["id"] not in base else ("移動" if list(base[i["id"]][3]) != i["rect"] else "残す")
            rows.append({"区分": "機器", "案": cs, "ID": i["id"], "名称・内容": i["name"], "x0": i["rect"][0], "y0": i["rect"][1], "x1": i["rect"][2], "y1": i["rect"][3],
                         "z0": i["z0"], "高さ": i["h"], "kg": i["kg"], "状態・値": st})
        for bid, e in base.items():
            if bid not in ids:
                rows.append({"区分": "機器", "案": cs, "ID": bid, "名称・内容": e[2], "x0": e[3][0], "y0": e[3][1], "x1": e[3][2], "y1": e[3][3], "z0": e[5], "高さ": e[4], "kg": e[6],
                             "状態・値": "撤去"})
        ck = lay["checks"]
        for k, val in (("通路 mm", ck["aisle_mm"]), ("室外へはみ出し", len(ck["in_rect"])), ("干渉", len(ck["overlap"])), ("PS-M・SO-1 と重なり", len(ck["ps_so"])),
                       ("扉の軌跡", len(ck["swing"])), ("前面の点検空間", len(ck["front_clear"])), ("天井", len(ck["ceiling"])),
                       ("床荷重 平均 N/m2", _r(ck["floor"]["avg_N_m2"], 0)), ("床荷重 局部最大 N/m2", _r(ck["floor"]["max_local_N_m2"], 0)), ("局部の上限 N/m2", _r(ck["floor"]["local_limit"], 0)),
                       ("RF の荷重 kg（MC-1＋室外機）", _r(lay["roof_kg"], 0)), ("床の空き m2", _r(lay["free_floor_m2"], 2)), ("判定", "合格" if lay["ok"] else "不合格")):
            rows.append({"区分": "判定", "案": cs, "名称・内容": k, "状態・値": val})
        mh = D["mh"][cs]
        for k, val in (("発熱 W", _r(mh["Q_W"], 0)), ("H_mr W/K", _r(mh["H_mr"], 1)), ("T_passive ℃", _r(mh["T_passive"], 1)), ("必要な還気 m3/h", _r(mh["q_needed_m3h"], 1)),
                       ("方式", mh["measure"]), ("対策後の夏の温度 ℃", _r(mh["T_after"], 1))):
            rows.append({"区分": "発熱", "案": cs, "名称・内容": k, "状態・値": val})
        pc = D["panel"][cs]
        for k, val in (("MC-4 回路", pc["mc4_circuits"]), ("MC-5 回路", pc["mc5_circuits"]), ("MC-4 必要数（予備込み）", pc["need_mc4"]), ("MC-5 必要数（予備込み）", pc["need_mc5"]), ("案", pc["option"])):
            rows.append({"区分": "盤", "案": cs, "名称・内容": k, "状態・値": val})
        for pid, prect, ph, pz0 in ctx["cfg"]["mech_room"]["panels"][pc["option"]]:
            rows.append({"区分": "盤の位置", "案": cs, "ID": pid, "名称・内容": f"{pc['option']} {pid}", "x0": prect[0], "y0": prect[1], "x1": prect[2], "y1": prect[3], "z0": pz0, "高さ": ph})
    out["v75_mech.csv"] = (cols, rows)
    # pipes
    cols = ["ゾーン", "立て管", "RF 貫通", "配管長 m", "上限 m", "超過", "新設 RC 貫通", "既存スリーブ流用", "シアター遮音層の貫通", "室内機 台", "室内機の位置 x", "室内機の位置 y"]
    rows = [{"ゾーン": r["zone"], "立て管": r["riser"], "RF 貫通": r["riser_id"], "配管長 m": _r(r["L"], 1), "上限 m": ctx["cfg"]["pipe"]["max_m"], "超過": "1" if r["over"] else "0",
             "新設 RC 貫通": r["rc_new"], "既存スリーブ流用": r["rc_reuse"], "シアター遮音層の貫通": r["theater_penetrations"], "室内機 台": r["n_units"],
             "室内機の位置 x": int(r["point"][0]), "室内機の位置 y": int(r["point"][1])} for r in D["pipes"]]
    out["v75_pipes.csv"] = (cols, rows)
    return out


def write_csvs(ctx, d: Path):
    d.mkdir(parents=True, exist_ok=True)
    for fn, (cols, rows) in csv_tables(ctx).items():
        with open(d / fn, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", restval="")
            w.writeheader()
            w.writerows(rows)


# ------------------------------------------------------------------ グラフ（凡例なし・ラベル直付け）
C_HEAT, C_COOL = "#e0572f", "#257de0"
C_CASE = {"A": "#666666", "B": "#257de0", "C": "#00b894"}


def _plt():
    import lifeline_graphs as G
    G.setup_font()
    return G.plt, G


def graph_loads(ctx, path: Path):
    plt, G = _plt()
    D = collect(ctx)
    rows = [r for r in D["zl"]["B"] if r["is_zone"]]
    fig, ax = plt.subplots(figsize=(10, 6.2), facecolor="white")
    G._style(ax, grid="x")
    h = 0.36
    mx = max(max(r["heat_W"], r["cool_W"]) for r in rows)
    for i, r in enumerate(rows):
        y = len(rows) - 1 - i
        ax.barh(y + h / 2, r["heat_W"], height=h, color=C_HEAT)
        ax.barh(y - h / 2, r["cool_W"], height=h, color=C_COOL)
        ax.text(r["heat_W"] + mx * 0.01, y + h / 2, f"{r['heat_W']:,.0f}", va="center", fontsize=9, color=G.INK)
        ax.text(r["cool_W"] + mx * 0.01, y - h / 2, f"{r['cool_W']:,.0f}", va="center", fontsize=9, color=G.INK)
        ax.text(mx * 1.28, y, f"{r['unit_kw_cool']}kW" + (f"×{r['n_units']}" if r["n_units"] > 1 else ""), va="center", ha="right", fontsize=10, color=G.MUTED)
        if i == 0:
            ax.text(r["heat_W"] + mx * 0.1, y + h / 2, "暖房", va="center", fontsize=10, color=C_HEAT)
            ax.text(r["cool_W"] + mx * 0.1, y - h / 2, "冷房", va="center", fontsize=10, color=C_COOL)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r["zone"] for r in rows][::-1])
    ax.set_xlim(0, mx * 1.3)
    ax.set_xlabel("室別ピーク負荷 W（冬 外気 −4℃・夏 外気 34℃。B の条件。右の灰色は選んだ室内機の冷房容量）")
    ax.set_title("室別の冷暖房ピーク負荷（v7.5・仮定）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def graph_cost(ctx, path: Path):
    plt, G = _plt()
    D = collect(ctx)
    fig, ax = plt.subplots(figsize=(10, 6), facecolor="white")
    G._style(ax, grid="y")
    yrs = list(range(0, 31))
    ends = {}
    for cs in CASES:
        k = D["cost"][cs]
        ax.plot(yrs, k["cum"], color=C_CASE[cs], lw=2.2)
        for yr, c, _ in k["replacements"]:
            ax.plot([yr], [k["cum"][int(yr)]], "o", color=C_CASE[cs], ms=5, mfc="white")
        off = {"A": -0.25, "B": 0.0, "C": 0.25}[cs]
        ax.plot([off, off], [k["initial_lo"], k["initial_hi"]], color=C_CASE[cs], lw=3, alpha=0.5)
        ends[cs] = k["cum"][30]
    ys = sorted(ends.items(), key=lambda kv: kv[1])
    lo = min(ends.values())
    for j, (cs, v) in enumerate(ys):
        ax.text(30.4, v + (j - 1) * 55, f"{cs}  {v:,.0f} 万円", color=C_CASE[cs], va="center", fontsize=11)
    ax.text(0.6, D["cost"]["A"]["initial_hi"] + 25, "初期 ±30%（0 年の縦線）", color=G.MUTED, fontsize=9)
    ax.set_xlim(-0.6, 36)
    ax.set_xlabel("年")
    ax.set_ylabel("累積費用 万円（初期＋電気代の S66 比の差＋維持＋更新）")
    ax.set_title("0〜30 年の累積費用（【仮定】メーカー見積なし・白丸は更新の年）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def graph_energy(ctx, path: Path):
    plt, G = _plt()
    D = collect(ctx)
    names = [("heat", "暖房", "#e0572f"), ("cool", "冷房", "#257de0"), ("hum", "加湿", "#00b894"), ("dehum", "除湿", "#7f6fd0"), ("vent", "換気", "#999999"),
             ("fan", "送風", "#c2c2c2"), ("purifier", "清浄機", "#f2b134"), ("aux", "補助", "#8c6d4f")]
    series = [("A_ref（既存 S66）", D["ref"]["items"], D["ref"]["total"], None)]
    for cs in CASES:
        series.append((f"{cs}", D["ann"][cs]["items"], D["ann"][cs]["total"], D["res"][cs]["d_yen"]))
    fig, ax = plt.subplots(figsize=(11, 4.8), facecolor="white")
    G._style(ax, grid="x")
    mx = max(s[2] for s in series)
    for i, (lab, it, tot, d) in enumerate(series):
        y = len(series) - 1 - i
        left = 0.0
        for k, nm, col in names:
            v = it[k]
            if v <= 0:
                continue
            ax.barh(y, v, left=left, height=0.55, color=col)
            if v > mx * 0.07:
                ax.text(left + v / 2, y, f"{nm}\n{v:,.0f}", ha="center", va="center", fontsize=8.5, color="white")
            left += v
        txt = f"合計 {tot:,.0f} kWh" + (f"（S66 比 {d:+,.0f} 円/年）" if d is not None else "")
        ax.text(left + mx * 0.01, y, txt, va="center", fontsize=10, color=G.INK)
    ax.set_yticks(range(len(series)))
    ax.set_yticklabels([s[0] for s in series][::-1])
    ax.set_xlim(0, mx * 1.45)
    ax.set_xlabel("年間電力量 kWh（総量ベース。右は買電ベースの S66 比の電気代差）")
    ax.set_title("空調・換気・調湿の年間電力量（v7.5・仮定）", loc="left", color=G.INK)
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def _draw_room(ax, ctx, lay, case_label, base_ids, removed, G):
    from matplotlib.patches import Rectangle, Wedge
    mr = ctx["spec"]["mech_rooms"]
    rc = mr["rect"]
    ax.add_patch(Rectangle((rc[0], rc[1]), rc[2] - rc[0], rc[3] - rc[1], fill=False, ec=G.INK, lw=1.6))
    ck = lay["checks"]
    floor_y = min(i["rect"][1] for i in lay["items"] if i["z0"] == 0)
    ax.add_patch(Rectangle((rc[0], rc[1]), rc[2] - rc[0], floor_y - rc[1], fill=False, hatch="////", ec="#e3e3e3", lw=0))
    for nm, r, col in (("PS-M", mr["ps_m"], "#9a9a9a"), ("SO-1", mr["slab_openings"][0][2], "#9a9a9a")):
        ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fill=False, ec=col, lw=1, ls=":"))
    ax.text(mr["ps_m"][0] + 10, mr["ps_m"][1] - 70, "PS-M", fontsize=7, color=G.MUTED)
    # 扉 MD-1 と軌跡
    h = ctx["h"]
    (did, room, op) = h.mech_doors[0]
    ww = op.wall
    hs = 1 if op.hinge == 0 else -1
    hu = op.u0 if op.hinge == 0 else op.u1
    hp = (hu, ww.c + op.swing * ww.t / 2)
    r_ = op.width
    ang = (0, 90) if hs == 1 else (90, 180)
    ax.add_patch(Wedge(hp, r_, ang[0], ang[1], fill=False, ec="#444444", lw=1, ls="--"))
    ax.plot([op.u0, op.u1], [ww.c, ww.c], color="#444444", lw=3)
    ax.text((op.u0 + op.u1) / 2, ww.c - 190, "MD-1", ha="center", fontsize=8, color=G.INK)
    for i in lay["items"]:
        x0, y0, x1, y1 = i["rect"]
        added = i["id"] not in base_ids or list(base_ids[i["id"]]) != i["rect"]
        hung = i["z0"] >= 2000
        ls = "--" if hung else "-"
        col = "#257de0" if added else G.INK
        lw = 2.6 if added else 1.1
        if i["z0"] in (900, 1000) and i["id"].startswith("MC-4"):
            pass
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec=col, lw=lw, ls=ls))
        w, hh = x1 - x0, y1 - y0
        ax.text((x0 + x1) / 2, (y0 + y1) / 2, f"{i['id']}\n{int(w)}×{int(hh)}", ha="center", va="center", fontsize=6.5, color=col)
    for rid in removed:
        e = next(e for e in ctx["spec"]["mech_rooms"]["equipment"] if e[0] == rid)
        x0, y0, x1, y1 = e[3]
        ax.plot([x0, x1], [y0, y1], color="#d62728", lw=1.6)
        ax.plot([x0, x1], [y1, y0], color="#d62728", lw=1.6)
    pn = lay["panel"]
    for pid, prect, ph, pz0 in ctx["cfg"]["mech_room"]["panels"][pn]:
        x0, y0, x1, y1 = prect
        if pid == "MC-4b":
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec="#257de0", lw=2.6))
            ax.text((x0 + x1) / 2 + 380, (y0 + y1) / 2, f"{pid}（{pn}）\n250×600", fontsize=6.5, color="#257de0", va="center")
    ax.annotate("", xy=(rc[0] + 250, floor_y), xytext=(rc[0] + 250, rc[1]), arrowprops=dict(arrowstyle="<->", color="#444444", lw=1))
    ax.text(rc[0] + 330, (floor_y + rc[1]) / 2, f"通路 {int(ck['aisle_mm']):,}", fontsize=8, color="#444444", rotation=90, va="center")
    ax.set_xlim(rc[0] - 150, rc[2] + 150)
    ax.set_ylim(rc[1] - 250, rc[3] + 200)
    ax.set_aspect("equal")
    ax.set_title(case_label, loc="left", fontsize=11, color=G.INK)
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)


def graph_mech(ctx, path: Path):
    plt, G = _plt()
    D = collect(ctx)
    base = {e[0]: e[3] for e in ctx["spec"]["mech_rooms"]["equipment"]}
    fig, axs = plt.subplots(1, 2, figsize=(14, 4.6), facecolor="white")
    lay_cur = dict(items=[dict(id=e[0], name=e[2], rect=list(e[3]), h=e[4], z0=e[5], kg=e[6]) for e in ctx["spec"]["mech_rooms"]["equipment"]], panel="P0",
                   checks=dict(aisle_mm=ctx["h"].clearance_report()["mech_aisle"]))
    removed_b = [i for i in base if i not in {x["id"] for x in D["layout"]["B"]["items"]}]
    _draw_room(axs[0], ctx, lay_cur, "現行（spec の mech_rooms）・北が上", base, removed_b, G)
    _draw_room(axs[1], ctx, D["layout"]["B"], f"B 案（MC-1 撤去・デシカ {D['layout']['B']['n_desica']} 台・MC-4 は {D['layout']['B']['panel']}）", base, [], G)
    fig.text(0.5, 0.02, "赤×＝B で撤去・移動  実線＝床置き  破線＝天吊り・壁掛け  青の太線＝追加・移動  網掛け＝通路", fontsize=9, color=G.MUTED, ha="center")
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def write_graphs(ctx, docs: Path):
    graph_loads(ctx, docs / "hvac_v75_loads.png")
    graph_cost(ctx, docs / "hvac_v75_cost.png")
    graph_energy(ctx, docs / "hvac_v75_energy.png")
    graph_mech(ctx, docs / "hvac_v75_mech_room.png")


# ------------------------------------------------------------------ 文書
def _tbl(head, rows):
    return LS._table(head, rows)


def _conclusion(ctx) -> list:
    """結論の文（decide() の出力と数値から組み立てる）。"""
    D = collect(ctx)
    d, dr = D["decision"], D["decision_relaxed"]
    k = D["cost"]
    S = D["sens"]
    rec = d["case"]
    out = []
    if rec is None:
        out.append("必須条件 H1〜H5 をすべて満たす案がなかった。")
        return out
    oth = "A" if rec == "B" else "B"
    diff = abs(k["A"]["total30"] - k["B"]["total30"])
    out.append(f"推奨は {rec}（{ctx['cfg']['cases'][rec]['label']}）。30 年総費用は A＝{_f(k['A']['total30'])}・B＝{_f(k['B']['total30'])}・C＝{_f(k['C']['total30'])} 万円で、A と B の差は {_f(diff)} 万円"
               f"（{diff / max(k['A']['total30'], k['B']['total30']) * 100:.1f}%）。初期費用は ±30% の幅で A＝{_f(k['A']['initial_lo'])}〜{_f(k['A']['initial_hi'])}・B＝{_f(k['B']['initial_lo'])}〜{_f(k['B']['initial_hi'])} 万円（メーカー見積なし）。")
    out += ["判定の理由: " + "。".join(d["reason"]) + "。"]
    if d["rejected"]:
        bad = [f"{c} は {'・'.join(h for h, v in D['gates'][c].items() if not v)}" for c in d["rejected"]]
        out.append("不合格の必須条件: " + "、".join(bad) + "（§10.1。数値は 9 章の表）。")
        out.append(f"参考（A の H3 を警告扱いにした場合）: 推奨は {dr['case']}、{'同等（差 %.1f%%）として感度の勝ち数 B＝%d・A＝%d で決まる' % (dr['margin_pct'], dr['wins']['B'], dr['wins']['A']) if dr['tie'] else '30 年総費用の最小'}。")
    out.append(f"感度 S1〜S12 のうち、A と B の優劣が中央と入れ替わる行は {d['flips']} 行（10 章）。仮定の幅の内で結論が変わりうるので、メーカー見積（U5）と実測（U11）での確認が前提。")
    return out


def build_md(ctx) -> str:
    D = collect(ctx)
    cfg, hl, v = ctx["cfg"], ctx["hl"], D["vent"]
    sn = summary_numbers(ctx)
    k, an = D["cost"], D["ann"]
    L = []
    A = L.append
    A("# v7.5 空調方式の比較（全館 A／個別＋ルール B／B＋清浄機 C）・室別負荷・機械室の見直し")
    A("")
    A("`python3 src/hvac_v75.py --write` で生成（手書きなし）。数値は `docs/hvac/v75_*.csv` と一致。単価・効率・運転時間・費用は【仮定】±30%・メーカー見積なし。"
      "**finance 未反映**（空調方式の差額は資産計画に入れていない）。**3D・図面は再生成なし**（`dist/render/render_log.json` の `stale_note_v75`。`mech_rooms` は不変で、配置案は `spec.yaml` の `hvac_v75.mech_room` と本書の図だけ）。")
    A("")
    A("## 1. 依頼と解釈")
    A("")
    A("- 依頼: 全館空調（現行 A）に代えて、室ごとの個別空調（ルームエアコン）＋デシカ（換気・除湿・加湿）＋ルール運転（B）、B に空気清浄機を足す案（C）を、室別ピーク負荷・必要換気量・初期費用・30 年総費用・停電時の運転台数・機械室の機器配置で比べ、機械室を見直す。推奨は計算結果から規則（§10）で決める。")
    A(f"- 基準は v6.6 以降の標準 S66（暖房 {_f(D['ref']['items']['heat'])}・冷房除湿 {_f(D['ref']['items']['cool'])}・加湿 {_f(D['ref']['items']['hum'])}・換気 {_f(D['ref']['items']['vent'])} kWh/年）。"
      "依頼文の「暖房 2,907／冷房 1,576／加湿 1,002／換気 2,102」は v6.2 の値（`docs/lifeline_consumption_v61.md` の補正を切った再現）で、v7.5 では使わない。")
    A("- ケース: **A**＝全館空調 MC-1（西・東 2 系統・全熱交換）＋MC-2 をデシカ 1 台に置換／**B**＝室別ルームエアコン＋デシカ n 台・MC-1 撤去・ルール運転／**C**＝B＋空気清浄機 MC75 相当 2 台（LDK・図書室）。C は B への任意の追加で、判定には入れず差額を示す。")
    A("- 居住者の割当【仮定】: 主寝室＝大人 A、居室D＝大人 B、居室A＝子 C、居室B・C＝来客用。空調ゾーンは 9 室（LDK＝リビング・ダイニング＋キッチン）。")
    A("")
    A("## 2. 室別のピーク負荷")
    A("")
    A("設計条件は既存と同じ（冬 室 21℃・外 −4℃／夏 室 25℃・外 34℃、`PF.heat_load`）。外皮・熱橋・窓・すき間風は建物全体値に一致するよう室へ割り付けた。日射は `sightshade` の時刻ループを室単位に集計（非同時最大を機器容量、建物最大時刻の値を合計の検算に使う）。")
    A("")
    zB = {r["zone"]: r for r in D["zl"]["B"]}
    zA = {r["zone"]: r for r in D["zl"]["A"]}
    rows = []
    for z in zones(ctx):
        a, b = zA[z], zB[z]
        rows.append([z, _f(b["area"], 1), _f(b["UA"], 1), _f(b["win_m2"], 1), _f(b["q_sa"]), _f(a["heat_W"]), _f(a["cool_W"]), _f(b["heat_W"]), _f(b["cool_s_W"]), _f(b["cool_l_W"]),
                     _f(b["req_kW"], 2), f"{b['unit_kw_cool']}kW" + (f"×{b['n_units']}" if b["n_units"] > 1 else "")])
    ra = zA["その他の室"]
    rows.append(["その他の室（A のみ全室空調）", _f(ra["area"], 1), _f(ra["UA"], 1), _f(ra["win_m2"], 1), "0", _f(ra["heat_W"]), _f(ra["cool_W"]), "—", "—", "—", "—", "—"])
    A(_tbl(["ゾーン", "面積 m²", "UA W/K", "窓 m²", "B 給気 m³/h", "A 暖房 W", "A 冷房 W", "B 暖房 W", "B 冷房 顕熱 W", "B 冷房 潜熱 W", "B 要求 kW", "B 室内機"], rows))
    A("")
    q_exp = (ctx["bei"]["tb"]["q_tb"] if False else PF.envelope_tb(ctx["h"])["q_tb"])
    sumUA = sum(n["UA"] for n in ctx["rooms"])
    sumwin = sum(sum(n["win"].values()) for n in ctx["rooms"])
    hA = sum(r["heat_W"] for r in D["zl"]["A"])
    hA_exp = (q_exp + 0.34 * hl["vent"] * (1 - PF.RECOVERY) + 0.34 * hl["V"] * PF.ACH_INF) * (hl["indoor"]["t_win"] - PF.CLIMATE["t_win"])
    sol = D["solar"]
    A("検算（建物全体値との一致）:")
    A("")
    A(_tbl(["項目", "室の合計", "建物全体値", "差"], [
        ["UA（外壁・窓・ドア・屋根・床・熱橋）W/K", _f(sumUA, 3), _f(q_exp, 3), f"{(sumUA / q_exp - 1) * 100:+.3f}%"],
        ["窓面積 m²", _f(sumwin, 3), _f(PF.envelope(ctx['h'])['win'], 3), f"{sumwin - PF.envelope(ctx['h'])['win']:+.3f}"],
        ["窓の夏ピーク日射（建物最大時刻）W", _f(sum(sol["coincident"].values()), 1), _f(hl["solar"] * 1000, 1), f"{(sum(sol['coincident'].values()) / (hl['solar'] * 1000) - 1) * 100:+.2f}%"],
        ["A の暖房ピーク（全室）W", _f(hA, 0), _f(hA_exp, 0), f"{(hA / hA_exp - 1) * 100:+.2f}%"],
        ["室の内法面積 m²", _f(sum(n['area'] for n in ctx['rooms']), 2), "275.31", ""]]))
    A("")
    A("### 非空調室の推定温度（B・C。定常の熱収支・冬は設計外気 −4℃・日射 0・夏は外気 34℃・窓日射あり）")
    A("")
    tw, ts = D["temps_w"], D["temps_s"]
    rows = [[nid, _f(t, 1), _f(ts["temps"][nid], 1)] for nid, t in sorted(tw["temps"].items(), key=lambda kv: kv[1])]
    A(_tbl(["室", "冬 ℃", "夏 ℃"], rows))
    A("")
    A(f"最低は {tw['min_zone']} の {tw['min_t']:.1f}℃（基準 {cfg['criteria']['t_min_unconditioned']:.0f}℃）。基準を下回る室への自動の対策:")
    A("")
    A(_tbl(["室", "冬 ℃", "不足熱量 kW", "対策", "費用 万円", "電力 kWh/年", "20℃ にできるか"], [[m["id"], _f(m["T"], 1), _f(m["need_kw"], 2), m["measure"], _f(m["cost_man"], 1), _f(m["kwh_year"]), "可" if m["ok"] else "不足"] for m in tw["measures"]]))
    A("")
    A("## 3. 換気量の検算とデシカ台数")
    A("")
    A(_tbl(["記号", "内容", "m³/h"], [
        ["Q_model", "現行モデル（0.5 回/h×RC 外面の床×2.9m。過大側）", _f(v["Q_model"], 1)],
        ["Q_legal_habitable", "0.5 回/h×空調ゾーンの容積（居室のみ）", _f(v["Q_legal_habitable"], 1)],
        ["Q_legal_all", "0.5 回/h×全室（機械室・PS・DS・収納を除く。廊下・水回りを通気上一体とみなす）", _f(v["Q_legal_all"], 1)],
        ["Q_co2", "寝室 5 室 36.8＋他の居室 0.5 回/h（就寝中 CO2 800ppm）", _f(v["Q_co2"], 1)],
        ["Q_person", "30m³/h・人×5 人（参考）", _f(v["Q_person"], 1)],
        ["**Q_design**", "max(Q_legal_all, Q_co2) を 10 単位で切り上げ", f"**{_f(v['Q_design'])}**"]]))
    A("")
    A(f"依頼文の「約 400m³/h＝0.5 回/h」に近いのは Q_legal_all（{v['Q_legal_all']:.0f}）。現行モデル {v['Q_model']:.0f} は RC 外面の床面積で過大。令 20 条の 8 の条文・容積の範囲は要確認（U6）。")
    A("")
    b, a_ = v["B"], D["vent_A"]["A"]
    A(_tbl(["項目", "B・C（デシカ）", "A（MC-2 置換の 1 台）"], [
        ["換気量 m³/h", _f(b["Q"], 1), _f(a_["Q"], 1)], ["風量から n_air", b["n_air"], "—（換気は MC-1）"], ["除湿から n_dehum", b["n_dehum"], a_["n_dehum"]],
        ["加湿から n_hum（台数は決めない）", b["n_hum"], a_["n_hum"]], ["**デシカ台数**", f"**{b['n_desica']}**", a_["n_desica"]],
        ["夏の除湿の必要量 / 能力 kg/h", f"{b['dehum_need_kg_h']:.2f} / {b['dehum_cap_kg_h']:.2f}", f"{a_['dehum_need_kg_h']:.2f} / {a_['dehum_cap_kg_h']:.2f}"],
        ["冬の加湿の必要量 / 能力 kg/h", f"{b['hum_need_kg_h']:.2f} / {b['hum_cap_kg_h']:.2f}", f"{a_['hum_need_kg_h']:.2f} / {a_['hum_cap_kg_h']:.2f}"],
        ["加湿能力が足りるか", "足りない（達成湿度で報告）" if not b["hum_cap_ok"] else "足りる", "足りる" if a_["hum_cap_ok"] else "足りない"],
        ["冬の設計時の達成湿度（21℃・目標 55〜60%）", f"{b['rh_winter_design']:.1f}%", f"{a_['rh_winter_design']:.1f}%"]]))
    A("")
    A(f"人体潜熱を既存モデル（在室 6 人＋運動 2 人）で見ると除湿側は {v['n_dehum_old_basis']} 台になる（本書は居住 3＋来客 2 の安静時で 5 人。差異欄）。3 台は機械室に入らない（7.3）。")
    A("")
    A("給気の配分 m³/h（B）: " + "・".join(f"{z} {q:.0f}" for z, q in b["supply"].items()) + "。")
    A("")
    A("## 4. 年間電力量と電気代")
    A("")
    names = [("heat", "暖房"), ("cool", "冷房"), ("hum", "加湿"), ("dehum", "除湿"), ("vent", "換気"), ("fan", "送風"), ("purifier", "清浄機"), ("aux", "補助")]
    rows = []
    s66 = D["s66"]["items"]
    ref = D["ref"]
    rows.append(["A_ref（既存 S66 の再現）"] + [_f(ref["items"][k_]) for k_, _ in names] + [_f(ref["total"]), _f(ref["gross_yen"]), "—", "—"])
    for cs in CASES:
        rows.append([cs] + [_f(an[cs]["items"][k_]) for k_, _ in names] + [_f(an[cs]["total"]), _f(an[cs]["gross_yen"]), _f(D["res"][cs]["grid"]), f"{D['res'][cs]['d_yen']:+,.0f}"])
    A(_tbl(["ケース"] + [n for _, n in names] + ["合計 kWh", "総量ベース 円/年", "買電 kWh", "S66 比 電気代 円/年"], rows))
    A("")
    A(f"A_ref は `LS.simulate('S66')` の items（暖房 {_f(s66['heat'])}・冷房 {_f(s66['cool'])}・加湿 {_f(s66['hum'])}・換気 {_f(s66['vent'])}）と ±1kWh で一致。"
      f"電気代は S66 との差（買電ベース＝PV・OB-1 の収支込み。基本料金・水道・通信は共通）で比べる。契約容量（kVA）の差は扱わない。A のデシカの加湿 COP は {_cops(ctx)[0]:.2f}（カタログ値×derate）で、A_ref の 2.0 と異なる。")
    A("")
    ab = D["ann"]["B"]
    A(f"B の換気（顕熱回収 {cfg['desica']['sens_recovery']}・潜熱回収 {cfg['desica']['lat_recovery']}）による暖房の熱量の増分 ΔHv＝{ab['dHv']:.1f}W/K、暖房 {_f(ab['heat_th_p'])}・冷房 {_f(ab['cool_th_p'])} kWh_th（A は 11,097・6,200）。"
      f"ルール運転の係数の重み付き平均は暖房 {ab['wf_heat']:.3f}・冷房 {ab['wf_cool']:.3f}（簡易モデル。非空調室は f＝1−α）。")
    A("")
    A("## 5. 初期費用・維持・30 年総費用（万円・2026・税込・概算 ±30%・メーカー見積なし）")
    A("")
    allk = []
    for cs in CASES:
        for key in k[cs]["initial"]:
            if key not in allk:
                allk.append(key)
    A(_tbl(["項目", "A", "B", "C"], [[key] + [_f(k[cs]["initial"].get(key, 0), 1) if key in k[cs]["initial"] else "—" for cs in CASES] for key in allk] +
           [["**初期 合計**"] + [f"**{_f(k[cs]['initial_total'], 1)}**" for cs in CASES], ["初期 下限（−30%）"] + [_f(k[cs]["initial_lo"], 1) for cs in CASES],
            ["初期 上限（＋30%）"] + [_f(k[cs]["initial_hi"], 1) for cs in CASES], ["維持 万円/年"] + [_f(k[cs]["maint_year"], 2) for cs in CASES],
            ["電気代の S66 比 万円/年"] + [_f(k[cs]["elec_man_year"], 2) for cs in CASES], ["15 年 累積"] + [_f(k[cs]["total15"], 1) for cs in CASES],
            ["**30 年 累積（総費用）**"] + [f"**{_f(k[cs]['total30'], 1)}**" for cs in CASES]]))
    A("")
    A("更新: " + "；".join(f"{cs}＝" + "・".join(f"{yr}年 {_f(c, 0)}（{lab}）" for yr, c, lab in k[cs]["replacements"]) for cs in CASES) + "。30 年目の更新は見込まない。ルームエアコンは 13 年で初期の 80%（仮定）。")
    A("")
    A("![累積費用](hvac_v75_cost.png)")
    A("")
    A("![年間電力量](hvac_v75_energy.png)")
    A("")
    A("## 6. 停電時（OB-1 42kWh・寿命末期・低温・判定 2 日）")
    A("")
    rows = []
    for cs in ("A", "B"):
        o = D["outage"][cs]
        for w, nm in (("zero", "日射ゼロ"), ("cloudy", "曇天"), ("avg", "晴天平均")):
            bw = o["by_weather"][w]
            rows.append([cs, nm, _f(o["S_w"][w], 2), bw["n_units"] if cs == "B" else f"{bw['n_units']} 系統", "・".join(bw["rooms"]) or "なし", _f(bw["margin"], 2)])
    A(_tbl(["ケース", "天気", "空調に回せる kWh/日", "運転できる台数", "運転する室", "余裕 kWh/日"], rows))
    A("")
    A(f"D（空調なし・最低限）は A＝{D['outage']['A']['D']:.2f}kWh/日 → 持続 {D['outage']['A']['h48']:.1f}h、B・C＝{D['outage']['B']['D']:.2f}kWh/日（換気 1 系統 2.9 をデシカの送風 {cfg['desica']['fan_w']}W×24h に置換）→ {D['outage']['B']['h48']:.1f}h（要求 48h）。"
      f"A の 1 系統は {D['outage']['A']['system_kwh']}kWh/日（HP 空調 1 系統・弱 18℃）で、西系統＝{'・'.join(D['outage']['A']['system_rooms'])}と仮定。B・C の室内機は優先順位 {'→'.join(cfg['outage']['priority'])} で、特定負荷盤 MC-5 の回路にする。")
    A("")
    A("## 7. 機械室の見直し")
    A("")
    A("### 7.1 撤去・縮小")
    A("")
    A(_tbl(["機器", "A", "B・C", "理由"], [["MC-1 全館空調・全熱交換（天吊り 250kg）", "残す", "**撤去**", "空調は室内機、換気はデシカ"], ["MC-2 全館調湿", "デシカ 1 台に置換", f"デシカ {D['layout']['B']['n_desica']} 台に置換", ""],
                                    ["MC-3・MC-7 排煙機", "残す", "残す", "排煙は方式と無関係"], ["MC-8 浄水器", "残す", "東へ 50 寄せる（デシカ 2 台のとき）", "側面の空き"],
                                    ["MC-6・MC-5・MC-9", "残す", "残す", ""], ["MC-4", "案 " + str(D["panel"]["A"]["option"]), "案 " + str(D["panel"]["B"]["option"]), "7.5"],
                                    ["スリーブ SX-1〜7・屋上フード SR3・SR4", "空調ダクト", "デシカの給気・還気に流用（径は要確認）", "新設貫通を増やさない"]]))
    A("")
    A("### 7.2 配置案（建物座標 mm。`spec.yaml` の `hvac_v75.mech_room`。`mech_rooms.equipment` は不変）")
    A("")
    base = {e[0]: e for e in ctx["spec"]["mech_rooms"]["equipment"]}
    for cs in ("A", "B"):
        lay = D["layout"][cs]
        ids = {i["id"] for i in lay["items"]}
        rows = []
        for i in lay["items"]:
            st = "追加" if i["id"] not in base else ("移動" if list(base[i["id"]][3]) != i["rect"] else "残す")
            rows.append([i["id"], i["name"], str(i["rect"]), i["z0"], i["h"], i["kg"], st])
        for bid, e in base.items():
            if bid not in ids:
                rows.append([bid, e[2], str(list(e[3])), e[5], e[4], e[6], "撤去"])
        A(f"**{cs} 案**（C は B と同じ）")
        A("")
        A(_tbl(["ID", "名称", "矩形 [x0,y0,x1,y1]", "z0", "高さ", "kg", "状態"], rows))
        A("")
    A("### 7.3 判定（§9.3）")
    A("")
    rows = []
    for cs in ("A", "B"):
        ck = D["layout"][cs]["checks"]
        rows.append([cs, "合格" if not ck["in_rect"] else "不合格", len(ck["overlap"]), len(ck["ps_so"]), len(ck["swing"]), f"{ck['aisle_mm']:,}", len(ck["front_clear"]), len(ck["ceiling"]),
                     _f(ck["floor"]["avg_N_m2"]), _f(ck["floor"]["max_local_N_m2"]), "合格" if D["layout"][cs]["ok"] else "不合格"])
    A(_tbl(["案", "室内", "干渉", "PS-M・SO-1 と重なり", "扉の軌跡", "通路 mm（≧900）", "前面 600 の点検空間", "天吊りの天井", "床荷重 平均 N/m²（≦1,800）", "局部 最大 N/m²", "総合"], rows))
    A("")
    fl = D["layout"]["B"]["checks"]["floor"]
    A(f"局部荷重の上限は 5,400N/m² だが、現行のラック MC-6 が 200kg/0.36m²＝{fl['base_local']:,.0f}N/m² で既に超えるため、「既存より大きい局部荷重を作らない」（上限＝{fl['local_limit']:,.0f}）として判定した（差異欄）。デシカ 1 台は 135kg/0.504m²＝{135 * 9.81 / 0.504:,.0f}N/m²。"
      f"RF の荷重（MC-1＋室外機 35kg/台）: A＝{D['layout']['A']['roof_kg']:.0f}kg・B＝{D['layout']['B']['roof_kg']:.0f}kg（MC-1 250kg 撤去、室外機 {D['units']['B'][0]} 台）。壁量・偏心・地震用重量の既存値は変わらない（`mech_rooms.equipment` 不変）。確定時に構造設計者が再計算。")
    A("")
    A("搬入（MD-1 有効幅 900・廊下（西）1,000・階段 1,200）: " + "、".join(f"{k_} 最小断面 {v_['need']}（可）" if v_["ok"] else f"{k_} 不可" for k_, v_ in D["layout"]["B"]["delivery"].items()) + "。135kg の階段搬入は 4 名または階段昇降台車（仮定）。MC-1 は分割搬入型が前提。")
    A("")
    A("3 台のとき: 2 号機の東へ並べても MC-6 と干渉し、機械室に入らない（H1 不合格）。")
    A("")
    A("### 7.4 機械室の発熱と対策方式（夏・周囲 26℃）")
    A("")
    rows = []
    for cs in ("A", "B"):
        m = D["mh"][cs]
        rows.append([cs, _f(m["Q_W"]), "・".join(f"{kk} {vv:.0f}" for kk, vv in m["parts"].items() if vv), _f(m["H_mr"], 1), _f(m["T_passive"], 1), _f(m["q_needed_m3h"], 1), m["measure"], _f(m["T_after"], 1)])
    A(_tbl(["案", "発熱 W", "内訳 W", "H_mr W/K", "閉め切り時 ℃", "30℃ にする還気 m³/h", "方式", "対策後 ℃"], rows))
    A("")
    A("閉め切りでは UPS 電池の許容 30℃（仮定・U10）を超えるため、還気で排熱する（ガラリ 1 か所）。必要な還気は 100m³/h の閾値に近く、余裕は小さい。T_passive は仕様どおり外気との熱交換を含めない式（差異欄）。")
    A("")
    A("### 7.5 主分電盤 MC-4・特定負荷盤 MC-5（寸法案の提示まで）")
    A("")
    rows = []
    for cs in ("A", "B"):
        p_ = D["panel"][cs]
        rows.append([cs, p_["mc4_circuits"], p_["need_mc4"], p_["option"], p_["mc5_circuits"], p_["need_mc5"], "；".join(p_["notes"]) or "MC-2→デシカ 1（±0）"])
    A(_tbl(["案", "MC-4 回路", "予備 10% 込み", "盤の案", "MC-5 回路", "予備込み", "増減"], rows))
    A("")
    A("案: P0 現行 250×600×H900（分岐 40）・P1 250×800×H1,000（60）・P2 P0＋子盤 MC-4b 250×600×H900（計 80）。いずれも要メーカー確認（U9）。"
      f"選ばれた案 {D['panel']['B']['option']} の位置: " + "、".join(f"{i} {r_} z{z0}〜{z0 + h_}" for i, r_, h_, z0 in D["panel"]["B"]["rects"]) +
      "。MC-4 の位置は現行のまま（`receptacles.panel`・`cable.panel_xy` は不変）。確定時に A-04・E-08〜E-10・配線長を更新する。")
    A("")
    A("![機械室の差分図](hvac_v75_mech_room.png)")
    A("")
    A("## 8. 冷媒配管と貫通（B・C。概算）")
    A("")
    A(_tbl(["ゾーン", "立て管", "RF 貫通", "配管長 m", "超過（>15m）", "新設 RC 貫通", "既存スリーブ流用", "室内機"], [[r["zone"], r["riser"], r["riser_id"], _f(r["L"], 1), "超過" if r["over"] else "—", r["rc_new"], r["rc_reuse"], r["n_units"]] for r in D["pipes"]]))
    A("")
    ps = D["pipe_sum"]
    A(f"新設貫通の合計（B・C）: RC 壁 {ps['rc_wall']} か所（シアターの遮音層 1 を含む）・2F スラブ {ps['slab']} か所（SF-4）・RF {ps['roof']} か所（{'・'.join(ps['roof_ids'])}）。A は新設 0（既存の SX・SR を使用）。構造・防水・パラペット 600 で室外機が隠れるかは要確認（U8）。")
    A("")
    A("## 9. 判定と推奨")
    A("")
    A(_tbl(["条件", "A", "B", "C"], [[h_, *["合格" if D["gates"][cs][h_] else "**不合格**" for cs in CASES]] for h_ in ("H1", "H2", "H3", "H4", "H5")]))
    A("")
    A("H1＝機械室の配置が成立、H2＝換気量 ≧ Q_design、H3＝容量（A は 2 系統の合計 ≧ Σゾーンのピーク、B は各ゾーンの機器 ≧ 要求）、H4＝非空調室 ≧18℃ または対策で 20℃、H5＝停電 D の 48h。")
    zl_a = D["zl"]["A"]
    A(f"A の H3: 2 系統の合計 {sum(cfg['cases']['A']['systems_kw']):.1f}kW に対し、Σゾーンの冷房ピーク {sum(r['cool_W'] for r in zl_a) / 1000:.1f}kW（暖房 {sum(r['heat_W'] for r in zl_a) / 1000:.1f}kW）。"
      "Σゾーンは非同時のピークの和（人・機器の発熱を全室が同時に持つ）で、既存モデルの建物ピーク 9.1kW より大きい。仕様どおり案は変えず警告とし、判定では不合格として扱った（参考の判定は下）。")
    A("")
    for line in _conclusion(ctx):
        A("- " + line)
    A("")
    c_d = k["C"]
    A(f"**C（B に清浄機を足す場合）の差額**: 初期 {c_d['initial_total'] - k['B']['initial_total']:+.1f} 万円・電気代 {(D['res']['C']['d_yen'] - D['res']['B']['d_yen']):+,.0f} 円/年・30 年 {c_d['total30'] - k['B']['total30']:+.1f} 万円。"
      + ("B が推奨のときの任意の追加。" if D["decision"]["case"] == "B" else "A が推奨のときも A に清浄機を足す場合は同額。"))
    A("")
    A("## 10. 感度")
    A("")
    A(_tbl(["ID", "変更", "A 30 年", "B 30 年", "C 30 年", "順位", "A・B の最小", "中央と入れ替わり"], [[r["id"], r["label"], _f(r["total30"]["A"]), _f(r["total30"]["B"]), _f(r["total30"]["C"]), ">".join(r["rank"]), r["winner_ab"], "入れ替わり" if r["flips"] else "—"] for r in D["sens"]]))
    A("")
    A(f"中央の A・B の優劣から入れ替わる行: {D['decision']['flips']} 行。")
    A("")
    A("![室別負荷](hvac_v75_loads.png)")
    A("")
    A("## 11. ルール運転の規則（B・C）")
    A("")
    A(_tbl(["規則", "内容"], [["R-1", "在室予定の室は予定の 30 分前から設定温度（冬 20〜21・夏 25〜26℃）"], ["R-2", "不在の室は止める（冬 15℃・夏 30℃ を下回る／上回る予報なら最低運転）【仮定】"],
                              ["R-3", "デシカは 24 時間（換気は止めない）。外気の露点で除湿・加湿を自動切替"], ["R-4", "非空調室（水回り・廊下）は扉の開放と還気で保つ。推定が 18℃ 未満の室は補助暖房を入浴・起床前に運転"],
                              ["R-5", "停電時は 6 章の優先順位の室だけ（特定負荷 MC-5）"], ["R-6", "来客日は居室B・C を R-1 で運転"]]))
    A("")
    A("運転時間（年加重 h/日）・係数 f（α＝" + str(cfg["rules"]["alpha"]) + "）: " + "・".join(f"{z} {D['hours'][z]['hours']:.1f}h・f {D['hours'][z]['f']:.2f}" for z in zones(ctx)) + "。簡易モデル（RC の蓄熱と外断熱で、間欠運転の削減は時間比の半分と仮定）。")
    A("")
    A("## 12. 未確認事項と【仮定】")
    A("")
    A(_tbl(["#", "事項", "影響", "確認方法"], [
        ["U1", "デシカホームエアの「空調との組合せ」ページ（推奨構成・連動制御）を未読", "B の構成・制御・ダクト", "メーカー資料・技術相談"],
        ["U2", "デシカの顕熱回収・潜熱回収の有無と効率（0 と仮定）", "B の暖冷房 kWh・達成湿度（S3・S4）", "技術資料"],
        ["U3", "加湿 1.5kg/h の定格条件と、冬の設計時（外気 −4℃・2.0g/kg）の能力", "冬の達成湿度（目標 55〜60%）", "技術資料"],
        ["U4", "換気のみ運転の消費電力・強運転の騒音、点検空間・ダクト径・ドレン要否", "送風 kWh・配置（前面 600）・PS-M の要否", "据付説明書"],
        ["U5", "メーカー見積なし（全費用は【仮定】±30%）", "30 年総費用・推奨（S1・S2）", "見積（A・B 各 1 社以上）"],
        ["U6", "必要換気量の根拠（令 20 条の 8 の居室の範囲・0.5 回/h を何の容積に掛けるか）", "Q_design・デシカ台数", "確認検査機関・設計者"],
        ["U7", "ルームエアコンの区分・効率・低温能力・配管長の上限（15m と仮定）、マルチエアコンとの比較（本版は対象外）", "B の機器・配管・貫通", "機種選定"],
        ["U8", "新設の貫通 SR5〜SR7・SF-4・RC 壁スリーブと屋上の室外機の荷重・防水・意匠", "B の成立性・費用", "構造設計者・防水"],
        ["U9", "盤の分岐数と外形（P0〜P2 の仮定）、MC-5 の容量", "MC-4 の案", "盤メーカー"],
        ["U10", "機械室の許容温度（UPS 電池 30℃）とラックの実発熱", "機械室の対策方式", "機器仕様"],
        ["U11", "ルール運転の削減率 α（0.5 と仮定）", "B の kWh（S5・S6）", "竣工後の実測・動的熱負荷計算"],
        ["U12", "全館空調 MC-1 の循環送風の電力（0.10kW と仮定）", "A の kWh（S9・S10）", "機種選定"],
        ["U13", "サラビア（SVHJ125Z。外気処理換気 120m³/h・冷却 800W・加温 1,000W・天井裏）の寸法・能力。室温の調整は別途エアコンが要り、B と同じ室内機の構成になる。天井懐（2F 約 380mm）に入るかと除加湿能力が未読のため比較対象外", "B の変形案（機械室外へ）", "技術資料"],
        ["U14", "室間の U 値（RC 3.0・LGS 1.0・スラブ 2.5 の仮定）と扉の開閉", "非空調室の推定温度", "設計の詳細化"]]))
    A("")
    A("`spec.yaml` の `hvac_v75` の値はすべて【仮定】（メーカー見積・選定なし）。主な値:")
    A("")
    A(_tbl(["キー", "値"], [["sizing", str(cfg["sizing"])], ["partition", str(cfg["partition"])], ["rules", str(cfg["rules"])], ["desica", str({k_: v_ for k_, v_ in cfg["desica"].items() if k_ != "ra_rooms"})],
                          ["cases", str(cfg["cases"])], ["costs", str(cfg["costs"])], ["panel", str(cfg["panel"]["sizes"])], ["criteria", str(cfg["criteria"])], ["pipe", str(cfg["pipe"])]]))
    A("")
    A("## 13. 仕様書との差異・実装上の判断")
    A("")
    for t in DEVIATIONS:
        A(f"- {t}")
    A("")
    return "\n".join(L)


DEVIATIONS = [
    "既存テストの基準: 作業前の実測は 13 failed＋**7 errors**（仕様書は 9 errors 以下）。失敗・エラーの node id（環境起因の IFC・GLB・CG 系）は作業後も同一であることを確認する。",
    "`spec.yaml` の追加キー（仕様書 11.6 に無い。`hvac_v75` 内・末尾に追記）: `desica_design`（除湿に見込む人体潜熱の人数。居住 3＋来客 2 の安静時 5 人）、`aux_extra`（浴室換気乾燥機の予暖能力 1.2kW・パネルヒーター台数の上限 2・機械室の夏の周囲温度 26℃・AC-M の設定温度 28℃）、`floor_load`（平均 1,800・局部 5,400N/m²）。",
    "デシカの除湿の人体潜熱: 仕様は人数を指定していない。5 人（安静時）で n_dehum＝2。既存モデルの 6 人＋運動 2 人だと 3 台（配置不可）になる（3 章に併記）。",
    "非空調室のルール運転の係数: 仕様どおり f＝1−α（h＝0）を非空調室にも掛けた（その熱損失は隣室の空調と還気で賄われる分として）。",
    "非空調室の対策: 仕様は浴室・洗面・トイレだけを定義。廊下・階段・玄関・収納で 18℃ 未満の室は、専用機器を付けず隣接ゾーンの室内機の容量余裕で賄う（不足熱量 ≦0.5kW のとき可・電力は不足熱量×等価全負荷時間÷SCOP を補助に計上）。",
    "A の H3（2 系統の合計 ≧ Σゾーンのピーク）は、仕様の 4.7 では「警告・案は変えない」、10.1 では必須条件で、文面が食い違う。必須条件として判定し（A は不合格）、警告扱いにした参考判定を併記した。",
    "A の停電時の 1 系統の室: 西系統＝重心が X2（x＝5,400）より西のゾーンと仮定。",
    "床の局部荷重: 現行のラック MC-6（5,450N/m²）が仕様の上限 5,400 を超えるため、上限を max(5,400, 現行の最大局部) とした。",
    "T_passive は仕様の式（T_house＋Q/H_mr）のまま外気との熱交換を含めない。H_mr＝機械室の外皮 UA（壁・屋根・熱橋）＋隣接。",
    "冷媒配管: 1F のゾーンが W 系統（PS-M→SR5）を通るときは 2F 機械室内の横引きを加算。SX スリーブ流用は 2F の経路のみ、交点との距離はマンハッタン距離。立て管ごとの RF 貫通は 1 か所、シアターの遮音層の貫通を RC 壁に 1 加算。",
    "費用: 盤の拡大費は A・B・C とも選ばれた案の費用を計上（差は出ない）。デシカの専用回路は 3 万円/台を A・B とも計上。ルームエアコンの区分費用に専用回路を含むので別計上しない。更新は 30 年目を含めない。",
    "B の vent（MC-1 相当の換気電力）は 0、送風はデシカの fan_w×台数に置換。補助（§4.6 の対策）に、機械室の AC-M を付ける場合は Q×8760÷SEER を足す（今回は不要）。",
    "感度 S3・S4・S5〜S8・S9・S10 は設定を差し替えて室モデル以降を再計算。S1・S2 は初期費用全体に係数、S11・S12 は電気代差に比例。勝ち数は必須条件を満たす案だけを数える。",
]


def brief_text(ctx) -> str:
    D = collect(ctx)
    k, v, sn, cfg = D["cost"], D["vent"], summary_numbers(ctx), ctx["cfg"]
    L = []
    A = L.append
    A("## 81. 個別空調＋ルール運転と全館空調の比較・機械室の見直し（v7.5）")
    A("")
    A("### 81.1 指示")
    A("")
    A("施主の依頼: 全館空調（現行）に代えて、室ごとの個別空調（ルームエアコン）＋デシカ（換気・除湿・加湿）＋ルール運転を比べ、室別のピーク負荷・必要換気量とデシカ台数・初期費用と 30 年総費用・停電時に運転できる台数・機械室（MC-1 撤去・MC-4 主分電盤）の見直しを出す。「進めて」。生成物は `docs/hvac_compare_v75.md`・`docs/hvac/v75_*.csv`・`docs/hvac_v75_*.png`（`python3 src/hvac_v75.py --write`）。"
      "**finance 未反映**。**3D・図面は再生成なし**（`dist/render/render_log.json` の `stale_note_v75`）。【仮定】±30%・メーカー見積なし。")
    A("")
    A("### 81.2 ケースの定義")
    A("")
    A("**A**＝全館空調 MC-1（2 系統・全熱交換）＋MC-2 をデシカ 1 台に置換／**B**＝室別ルームエアコン＋デシカ n 台・MC-1 撤去・ルール運転／**C**＝B＋空気清浄機 MC75 相当 2 台（任意の追加）。基準は標準 S66。")
    A("")
    A("### 81.3 室別負荷（B の条件・W）")
    A("")
    rows = [[r["zone"], _f(r["area"], 1), _f(r["heat_W"]), _f(r["cool_W"]), _f(r["req_kW"], 2), f"{r['unit_kw_cool']}kW" + (f"×{r['n_units']}" if r["n_units"] > 1 else "")] for r in D["zl"]["B"] if r["is_zone"]]
    A(_tbl(["ゾーン", "面積 m²", "暖房 W", "冷房 W", "要求 kW", "室内機"], rows))
    A("")
    A("合計は既存の建物全体値に一致（UA ±0.5%・日射 ±1%）。非空調室の冬の最低は " + f"{D['temps_w']['min_zone']} {D['temps_w']['min_t']:.1f}℃。")
    A("")
    A("### 81.4 換気量とデシカ台数")
    A("")
    A(f"Q_design＝**{int(v['Q_design'])}m³/h**（Q_legal_all {v['Q_legal_all']:.0f}・Q_co2 {v['Q_co2']:.0f}・現行モデル {v['Q_model']:.0f}）。デシカ HDHVP20A は風量 {v['B']['n_air']}・除湿 {v['B']['n_dehum']} 台から **{v['B']['n_desica']} 台**。"
      f"冬の加湿能力は不足（必要 {v['B']['hum_need_kg_h']:.1f}・能力 {v['B']['hum_cap_kg_h']:.1f}kg/h）で、達成湿度は {v['B']['rh_winter_design']:.0f}%（目標 55〜60%）。")
    A("")
    A("### 81.5 費用と電力")
    A("")
    rows = [[cs, _f(k[cs]["initial_total"]), f"{_f(k[cs]['initial_lo'])}〜{_f(k[cs]['initial_hi'])}", f"{D['res'][cs]['d_yen']:+,.0f}", _f(D["ann"][cs]["total"]), _f(k[cs]["total15"]), _f(k[cs]["total30"])] for cs in CASES]
    A(_tbl(["ケース", "初期 万円", "初期 ±30%", "電気代 S66 比 円/年", "年間 kWh", "15 年 万円", "30 年 万円"], rows))
    A("")
    A("### 81.6 停電")
    A("")
    ob, oa = D["outage"]["B"], D["outage"]["A"]
    A(f"B の運転可能台数（日射ゼロ／曇天／晴天平均）＝{ob['by_weather']['zero']['n_units']}／{ob['by_weather']['cloudy']['n_units']}／{ob['by_weather']['avg']['n_units']} 台、A は 1 系統（{oa['system_kwh']}kWh/日）が "
      f"{oa['by_weather']['zero']['n_units']}／{oa['by_weather']['cloudy']['n_units']}／{oa['by_weather']['avg']['n_units']}。D の 48h は B で {ob['h48']:.1f}h（A {oa['h48']:.1f}h）。")
    A("")
    A("### 81.7 機械室")
    A("")
    lb = D["layout"]["B"]
    A(f"B は MC-1 撤去・MC-2 をデシカ {lb['n_desica']} 台（DH-1・DH-2、700×720×H1,280）に置換・MC-8 を東へ 50。通路 {lb['checks']['aisle_mm']:,}mm（現行 1,125）・干渉 0・扉の軌跡 0・床荷重 平均 {lb['floor_load']['avg_N_m2']:.0f}N/m²。"
      f"発熱 {D['mh']['B']['Q_W']:.0f}W は {D['mh']['B']['measure']}（必要な還気 {D['mh']['B']['q_needed_m3h']:.0f}m³/h）。MC-4 は {D['panel']['B']['mc4_circuits']} 回路（予備込み {D['panel']['B']['need_mc4']}）で案 {D['panel']['B']['option']}（A も {D['panel']['A']['option']}）。"
      "`mech_rooms` は不変（提案のみ）。確定時に A-04・E-08〜E-10・配線長を更新。")
    A("")
    A("### 81.8 結論")
    A("")
    for line in _conclusion(ctx):
        A("- " + line)
    A("")
    A("### 81.9 感度")
    A("")
    A(_tbl(["ID", "変更", "A", "B", "C", "A・B の最小"], [[r["id"], r["label"], _f(r["total30"]["A"]), _f(r["total30"]["B"]), _f(r["total30"]["C"]), r["winner_ab"]] for r in D["sens"]]))
    A("")
    A("### 81.10 要確認")
    A("")
    A("U1 デシカの組合せ資料／U2 顕熱・潜熱回収／U3 加湿の定格条件／U4 据付条件／U5 メーカー見積／U6 必要換気量の根拠／U7 ルームエアコンの区分・配管長／U8 新設貫通・屋上の室外機／U9 盤の外形／U10 機械室の許容温度／U11 ルール運転の削減率／U12 循環送風の電力／U13 サラビア／U14 室間の U 値。詳細は `docs/hvac_compare_v75.md` の 12 章。")
    A("")
    return "\n".join(L)


def readme_text(ctx) -> str:
    D = collect(ctx)
    k, v, sn = D["cost"], D["vent"], summary_numbers(ctx)
    ob = D["outage"]["B"]
    zl = [r for r in D["zl"]["B"] if r["is_zone"]]
    cl = {}
    for r in zl:
        cl[f"{r['unit_kw_cool']}kW"] = cl.get(f"{r['unit_kw_cool']}kW", 0) + r["n_units"]
    return (f"**v7.5**（個別空調＋ルール運転と全館空調の比較・室別負荷・機械室の見直し）: 全館空調（A）、個別空調＋デシカ＋ルール運転（B）、B＋空気清浄機（C）を比べた（`src/hvac_v75.py`・`docs/hvac_compare_v75.md`）。"
            f"空調ゾーン {len(zl)}、B の室内機は {sum(cl.values())} 台（{'・'.join(f'{a} {b} 台' for a, b in cl.items())}）。必要換気量 Q_design＝{sn['Q_design']}m³/h、デシカ HDHVP20A は {sn['n_desica']} 台。"
            f"初期費用は A＝{_f(k['A']['initial_total'])}・B＝{_f(k['B']['initial_total'])}・C＝{_f(k['C']['initial_total'])} 万円、電気代の S66 比は A＝{D['res']['A']['d_yen']:+,.0f}・B＝{D['res']['B']['d_yen']:+,.0f} 円/年、"
            f"30 年総費用は A＝{_f(k['A']['total30'])}・B＝{sn['B30']:,}・C＝{_f(k['C']['total30'])} 万円。停電時（日射ゼロ／曇天／晴天平均）に B が運転できる室内機は {ob['by_weather']['zero']['n_units']}／{ob['by_weather']['cloudy']['n_units']}／{ob['by_weather']['avg']['n_units']} 台。"
            f"機械室は B で MC-1 撤去・デシカ {D['layout']['B']['n_desica']} 台、通路 {D['layout']['B']['checks']['aisle_mm']:,}mm、MC-4 は {D['panel']['B']['mc4_circuits']} 回路で案 {D['panel']['B']['option']}（提案のみ）。"
            f"**推奨は {sn['rec']}**（`decide()` の出力: {'；'.join(D['decision']['reason'])}。A の H3 を警告扱いにした参考判定は {D['decision_relaxed']['case']}）。"
            "**finance 未反映**・3D・図面は再生成なし（`stale_note_v75`）・【仮定】±30%・メーカー見積なし。試験: `python3 -m pytest tests/test_v75.py -q`。")


def write(ctx, out_root=ROOT):
    out_root = Path(out_root)
    docs = out_root / "docs"
    (docs / "hvac").mkdir(parents=True, exist_ok=True)
    write_csvs(ctx, docs / "hvac")
    (docs / "hvac_compare_v75.md").write_text(build_md(ctx), encoding="utf-8", newline="\n")
    write_graphs(ctx, docs)
    return docs


def summary(ctx) -> str:
    D = collect(ctx)
    d = D["decision"]
    L = [f"推奨 {d['case']}（{'; '.join(d['reason'])}）"]
    for cs in CASES:
        k = D["cost"][cs]
        L.append(f"{cs}: 初期 {k['initial_total']:.0f} 万円・電気代差 {D['res'][cs]['d_yen']:+,.0f} 円/年・30 年 {k['total30']:.0f} 万円・年 {D['ann'][cs]['total']:.0f}kWh")
    L.append(f"Q_design {D['vent']['Q_design']:.0f}・デシカ {D['vent']['B']['n_desica']} 台")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--readme", action="store_true")
    a = ap.parse_args(argv)
    ctx = context()
    if a.brief:
        print(brief_text(ctx))
    elif a.readme:
        print(readme_text(ctx))
    elif a.write:
        write(ctx)
        print(summary(ctx))
    else:
        print(summary(ctx))


if __name__ == "__main__":
    main()
