"""v7.7 室内条件（冬19℃・最低18℃・RH45%以上／夏25.5℃・最高27℃・RH40〜55%）・暮らし方・ランドリー機器（洗濯機 1＋衣類乾燥機 1）での空調の再計算。

    python3 src/hvac_v77.py            # 要約
    python3 src/hvac_v77.py --write    # docs/hvac/v77_*.csv・docs/hvac_conditions_v77.md・docs/hvac_v77_*.png・render_log の stale_note_v77
    python3 src/hvac_v77.py --brief    # ブリーフ 83 章の本文
    python3 src/hvac_v77.py --readme   # README の v7.7 段落

hvac_v75（V）・hvac_v76（H76）を書き換えずに再利用し、v7.7 の値は一時差し替えの文脈マネージャ env() の中だけで計算する（出るときに必ず元に戻す）。
乱数なし・決定的。仮定値は spec.yaml の hvac_v77（欠けたキーは KeyError。同一性モード IDENTITY と感度 SENS77 の上書きはコード定数）。
本番の間取り（v6.9）・家具・requirements.indoor・finance は変更しない。3D・図面は再生成しない（render_log の stale_note_v77）。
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as H76  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import performance as PF  # noqa: E402

# 元の関数・オブジェクト（モジュール読込時に保持）
_ORIG_ANNUAL = V.annual
_ORIG_AUX = V._aux_measures
_ORIG_SIM = V.simulate_case
_ORIG_LP = LS.light_profile

SOUND_NOTE = H76.SOUND_NOTE
AW14 = dict(u0=7425.0, u1=8325.0, z0=1500.0, z1=2300.0)   # 西壁の FIX 高窓 AW-14（layout_v61.py の窓表。y 範囲・FL からの下端/上端 mm）
LAUNDRY_ROOM = (100.0, 7200.0, 5300.0, 8550.0)             # 1F ランドリー（本番の間取り v6.9）
DRAIN_XY = (460.0, 7900.0)                                 # 床排水 CO-7（洗濯機パン）
DUCT_STRAIGHT_M = 0.5                                      # L2b の直管長（乾燥機背面〜西壁）の仮定。spec.yaml には無いのでコード定数（差異欄に記載）
CASE_KEYS = ("S0", "S0o", "S1", "S2", "S3", "A0")
LAUNDRY_CAND = ("L1", "L2a", "L2b")
SEASONS = ("winter", "mid", "summer")

# 同一性モード（4.6）: v7.7 の仕組みのまま v7.6 を再現する hvac_v77 の params 上書き
IDENTITY = {"conditions.mode": "v76", "schedules.enabled": False, "aux.target_w": 20.0, "scope.exclude": [], "aux.summer_enabled": False,
            "criteria_v76": {}, "laundry_sel": "L0"}

# 感度（13 章）
SENS77 = [("K0", "中央", {}),
          ("K1", "mech_t_house_offset＝0.5（機械室 26.0℃＝v7.6 と同じ）", {"mech_t_house_offset": 0.5}),
          ("K2", "室内干しの水分の居住域への混入（冬）0.0", {"laundry.mix.winter": 0.0}),
          ("K3", "室内干しの水分の居住域への混入（冬）0.6", {"laundry.mix.winter": 0.6}),
          ("K4", "乾燥機の割合 0.35（2 回/洗濯日）", {"laundry.dryer_share": 0.35}),
          ("K5", "夏の除湿の設計 RH 50%", {"conditions.design_rh.summer": 50}),
          ("K6", "判定対象を全非空調室に（v7.5 の範囲）", {"scope.exclude": []}),
          ("K7", "ランドリーの結合 0.0", {"laundry.couple": 0.0}),
          ("K8", "ランドリーの結合 0.6", {"laundry.couple": 0.6})]


# ------------------------------------------------------------------ パラメータ
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return copy.deepcopy(spec["hvac_v77"])


def _apply_over(p, over):
    for path, v in (over or {}).items():
        d = p
        ks = path.split(".")
        for k in ks[:-1]:
            d = d[k]
        d[ks[-1]] = copy.deepcopy(v)
    return p


def make_params(over=None) -> dict:
    p = params()
    p["laundry_sel"] = None
    _apply_over(p, over)
    return p


def _okey(over) -> tuple:
    return tuple(sorted((k, json.dumps(v, sort_keys=True, ensure_ascii=False)) for k, v in (over or {}).items()))


def ind77(p, h) -> dict:
    """室内条件 IND（3.1）。mode v76 は performance.indoor(h)（同一性モード）。"""
    c = p["conditions"]
    if c["mode"] == "v76":
        return PF.indoor(h)
    w, s, dr = c["winter"], c["summer"], c["design_rh"]
    return dict(t_win=w["t_set"], t_sum=s["t_set"], x_win=PF.abs_humidity(w["t_set"], dr["winter"]), x_sum=PF.abs_humidity(s["t_set"], dr["summer"]),
                label="v7.7（冬19℃・最低18℃・RH45%以上／夏25.5℃・最高27℃・RH40〜55%）")


def t_lo_hi(p, ind):
    if p["conditions"]["mode"] == "v76":
        return p["criteria_v76"].get("t_hab_noac_min_w", 20.0), p["criteria_v76"].get("t_hab_noac_max_s", 28.0)
    return p["conditions"]["winter"]["t_min"], p["conditions"]["summer"]["t_max"]


def over76_of(p) -> dict:
    return dict((f"criteria.{k}", v) for k, v in p["criteria_v76"].items())


# ------------------------------------------------------------------ 室内条件・文脈（4.2）
def base77(p) -> dict:
    b0 = V.context()
    b = dict(b0)
    b["cfg"] = copy.deepcopy(b0["cfg"])
    b["_cache"] = {}
    IND = ind77(p, b0["h"])
    b["hl"] = PF.heat_load(b0["h"], ind=IND)
    b["en"] = PF.energy(b0["h"], b["hl"])
    b["bei"] = PF.bei_estimate(b0["h"], b["hl"], b["en"])
    b["cfg"]["aux_extra"]["mech_t_house"] = IND["t_sum"] + p["mech_t_house_offset"]
    b["v77"] = p
    b["_b0"] = b0
    b["_IND"] = IND
    return b


# ------------------------------------------------------------------ スケジュール（6 章）
def _tup(ws):
    return [tuple(w) for w in ws]


def schedules_77(p):
    """差し替え後の (LIGHT_SCHED, APPLIANCES, GUEST_THEATER)。新しいオブジェクトを返す（元は変更しない）。"""
    ls = copy.deepcopy(LS.LIGHT_SCHED)
    ap = copy.deepcopy(LS.APPLIANCES)
    guest = LS.GUEST_THEATER
    sc = p["schedules"]
    if sc["enabled"]:
        for room, d in sc["light"].items():
            for day, ws in d.items():
                ls[room][day] = _tup(ws)
        for pref, d in sc["appliances"].items():
            hit = [a for a in ap if a["name"].startswith(pref)]
            if not hit:
                raise KeyError(f"家電 {pref} が LS.APPLIANCES に無い")
            for a in hit:
                for day, evs in d.items():
                    a[day] = _tup(evs)
        guest = tuple(sc["guest_theater"])
    return ls, ap, guest


def make_light_profile(guest_win):
    """LS.light_profile の写し。来客時のシアター照明の窓だけ引数化（元は window(22, 24) 固定）。"""
    def _light_profile77(ctx, day: str, sc=None):
        p = sc or {}
        total = np.zeros(LS.N)
        pres = LS.presence(day)
        for gname, g in LS.LIGHT_SCHED.items():
            W = sum(ctx["room_w"].get(r, 0.0) for r in g["rooms"]) * g.get("factor", 1.0)
            if W <= 0:
                continue
            use = np.clip(pres, 0, 1) if g.get("presence") else LS.mask(g.get(day, []))
            if gname == "シアター" and p.get("guests_now"):
                use = np.clip(use + LS.window(*guest_win), 0, 1)
            if g.get("full"):
                dim = np.ones(LS.N)
            else:
                room = g["rooms"][0]
                dim = np.array([LS._light_dim(ctx, room if not g.get("presence") else "廊下", j) for j in range(LS.N)])
                if g.get("day"):
                    dim = np.where(LS.window(*LS.LIGHT_DAY) >= 1, LS.LIGHT_DAY_DIM, dim)
                if "minimum" in g:
                    dim = np.maximum(dim, g["minimum"])
            total += W * use * dim / 1000.0
        if p.get("guests_now"):
            for r in LS.GUEST_ROOMS:
                W = ctx["room_w"].get(r, 0.0)
                use = LS.window(19, 23)
                dim = np.array([LS._light_dim(ctx, r, j) for j in range(LS.N)])
                total += W * use * np.maximum(dim, 0.2) / 1000.0
        foot = ctx["foot_w"] * LS.FOOT_DIM / 1000.0 * np.clip(LS.window(22, 24) + LS.window(0, 6), 0, 1)
        return (total + foot) * p.get("light_mult", 1.0)
    return _light_profile77


# ------------------------------------------------------------------ env（4.1）
_STATE = [(H76, "base_ctx"), (H76, "_CC"), (H76, "_CR"), (H76, "_COL"), (V, "_SIM_CACHE"), (V, "_aux_measures"), (V, "annual"), (V, "simulate_case"),
          (LS, "LIGHT_SCHED"), (LS, "APPLIANCES"), (LS, "GUEST_THEATER"), (LS, "light_profile")]
_LIFE: dict = {}      # (okey, laundry_key) → S66' の結果（env の外に持つ素の値）


@contextlib.contextmanager
def env(over=None, laundry=None):
    """v7.7 の計算文脈。入るとき元のオブジェクトを保存し、出るとき（例外でも）必ず戻す。入れ子でも安全（各段が自分の保存分を戻す）。
    over: hvac_v77 の params への上書き（ドット区切り）。laundry: 洗濯ケース（省略は over の laundry_sel、それも無ければ L1）。"""
    saved = [(o, a, getattr(o, a)) for o, a in _STATE]
    try:
        p = make_params(over)
        if laundry is not None:
            p["laundry_sel"] = laundry
        if p["laundry_sel"] is None:
            p["laundry_sel"] = "L1"
        b = base77(p)
        H76.base_ctx = lambda: b
        H76._CC, H76._CR, H76._COL = {}, {}, {}
        V._SIM_CACHE = {}
        V._aux_measures = aux_winter77
        V.annual = annual77
        V.simulate_case = simulate_case77
        ls, ap, guest = schedules_77(p)
        LS.LIGHT_SCHED, LS.GUEST_THEATER = ls, guest
        if p["schedules"]["enabled"]:
            LS.light_profile = make_light_profile(guest[1:])
        LS.APPLIANCES = ap
        b["_over"] = dict(over or {})
        b["_okey"] = _okey(over)
        # ランドリーの機器・除湿機の電力を APPLIANCES に反映（S2 の文脈で除湿機の kWh を決める）
        S2 = H76.case_ctx("S2", over76_of(p))
        lc = laundry_calc(p, p["laundry_sel"], S2, "B")
        b["_lc_s2"] = lc
        LS.APPLIANCES = laundry_appliances(p, ap, p["laundry_sel"], lc)
        yield p, b
    finally:
        for o, a, v in reversed(saved):
            setattr(o, a, v)


# ------------------------------------------------------------------ 5.1〜5.4 判定・負荷の差し替え
def in_scope(name, p) -> bool:
    return not any(e in name for e in p["scope"]["exclude"])


def _p_of(ctx):
    return ctx.get("v77")


def aux_winter77(ctx, case, r) -> list:
    """V._aux_measures の置換（5.2）。対象を判定対象の室に絞り、不足熱量の目標温度を p.aux.target_w にする。"""
    p = _p_of(ctx)
    if p is None:
        return _ORIG_AUX(ctx, case, r)
    cfg = ctx["cfg"]
    cr, ax = cfg["criteria"], cfg["aux"]
    t_target = p["aux"]["target_w"]
    out = []
    if case == "A":
        return out
    for nid, t in sorted(r["temps"].items(), key=lambda kv: kv[1]):
        if t >= cr["t_min_unconditioned"]:
            continue
        nm = next(n["name"] for n in ctx["rooms"] if n["id"] == nid)
        if not in_scope(nm, p):
            continue
        need = r["H_tot"][nid] * (t_target - t) / 1000.0
        if "浴室" in nm:
            ok = need <= cfg["aux_extra"]["bath_dryer_kw"]
            out.append(dict(id=nid, T=t, need_kw=need, measure="浴室換気乾燥機（PD1-10）で予暖", n_units=0, cost_man=0.0, kwh_year=ax["bath_preheat_kwh_year"], ok=ok))
        elif not ("洗面" in nm or "トイレ" in nm):
            hrs = ctx["hl"]["hdd"] * 24.0 / (r["T_set"] - r["T_out"])
            sc = ctx["cfg"]["cases"]["B"]["scop"] * ctx["cfg"]["cases"]["B"]["part_load"]
            out.append(dict(id=nid, T=t, need_kw=need, measure="隣接ゾーンの室内機の容量余裕で賄う（専用機器なし）", n_units=0, cost_man=0.0,
                            kwh_year=need * hrs / sc, ok=need <= ax["panel_heater_kw"]))
        else:
            nu = math.ceil(need / ax["panel_heater_kw"] - 1e-9)
            out.append(dict(id=nid, T=t, need_kw=need, measure=f"パネルヒーター {ax['panel_heater_kw']}kW × {nu} 台", n_units=nu,
                            cost_man=nu * ax["panel_heater_man"], kwh_year=nu * ax["panel_heater_kwh_year"], ok=nu <= cfg["aux_extra"]["heater_max_units"]))
    return out


def out_scope_cold(ctx, p) -> list:
    """範囲外の 18℃ 未満の室（参考）。"""
    r = V.unconditioned_temps(ctx, "B", "winter")
    t_min = ctx["cfg"]["criteria"]["t_min_unconditioned"]
    out = []
    for nid, t in sorted(r["temps"].items(), key=lambda kv: kv[1]):
        nm = next(n["name"] for n in ctx["rooms"] if n["id"] == nid)
        if t < t_min and not in_scope(nm, p):
            out.append(dict(id=nid, T=t))
    return out


def summer_measures77(ctx, base) -> list:
    """H7 の対策（5.3）。B のみ。判定対象で T＞T_hi の室。"""
    p = _p_of(ctx)
    if p is None or not p["aux"]["summer_enabled"] or base == "A":
        return []
    t_lo, t_hi = t_lo_hi(p, ctx["hl"]["indoor"])
    r = V.unconditioned_temps(ctx, "B", "summer")
    cb = ctx["cfg"]["cases"]["B"]
    out = []
    hrs = ctx["hl"]["cdd"] * 24.0 / (r["T_out"] - r["T_set"])
    for nid, t in sorted(r["temps"].items(), key=lambda kv: -kv[1]):
        nm = next(n["name"] for n in ctx["rooms"] if n["id"] == nid)
        if not in_scope(nm, p) or t <= t_hi + 1e-9:
            continue
        need = r["H_tot"][nid] * (t - t_hi) / 1000.0
        kwh = need * hrs / (cb["seer"] * cb["part_load"])
        out.append(dict(id=nid, T=t, need_kw=need, measure="隣接ゾーンの室内機（冷房）の容量余裕と還気で賄う（専用機器なし）", n_units=0, cost_man=0.0, kwh_year=kwh,
                        kwh=kwh, ok=need <= p["aux"]["summer_adj_max_kw"]))
    return out


def rh_of(t, x) -> float:
    return V._rh_from_x(t, x)


def humidity_gate(ctx, base, p) -> tuple:
    """H8（5.4）。(ok, 内訳)"""
    vc = V.vent_check(ctx, base)
    x = vc["A" if base == "A" else "B"]
    ind = ctx["hl"]["indoor"]
    rh_min = p["conditions"]["winter"]["rh_min"]
    rh27 = rh_of(27.0, ind["x_sum"])
    ok = bool(x["hum_cap_ok"] and x["rh_winter_design"] >= rh_min - 0.05 and x["dehum_cap_ok"] and rh27 >= p["conditions"]["summer"]["rh_range"][0])
    return ok, dict(rh27=rh27, rh_winter=x["rh_winter_design"])


# ------------------------------------------------------------------ 7 章 ランドリー
def laundry_amounts(p, key) -> dict:
    """7.3 の量。key は L0・L1・L2a・L2b。"""
    L, lcs, M = p["laundry"], p["laundry_cases"], p["machines"]
    lc = lcs[key]
    if lc.get("feasible") is False:
        raise ValueError(f"{key} は不可")
    n_int = lc.get("interval_days", L["interval_days"])
    share = lc.get("dryer_share", L["dryer_share"])
    m = M[lc["machines"]]
    wash = M["washer"] if lc["machines"] != "rwd" else m
    kg_day = float(p_spec_load())
    kg_wash = n_int * kg_day
    kg_dry = share * kg_wash
    cap = m["cap_kg"] * (m["qty"] if lc["machines"] == "rwd" else 1)
    n_load = math.ceil(kg_dry / cap - 1e-9)
    t_run = n_load * m["t_cycle"]
    e_wash = wash["e_wash"]
    E_day = (kg_wash * e_wash + kg_dry * m["e_dry"]) / n_int
    kg_hang = 0.0 if lc.get("hang") is False else kg_wash - kg_dry
    W_hang = kg_hang * L["w_ret"]
    t_h = L["t_hang"][1] - L["t_hang"][0]
    g_hang = W_hang / t_h if t_h > 0 else 0.0
    P_run = kg_dry * m["e_dry"] / t_run if t_run > 0 else 0.0
    Q_room = P_run * m["heat_to_room"]
    backup_kg = _backup_kg()
    return dict(key=key, label=lc["label"], machines=lc["machines"], n_int=n_int, share=share, kg_wash=kg_wash, kg_dry=kg_dry, n_load=n_load, t_run=t_run, E_day=E_day,
                kg_hang=kg_hang, W_hang=W_hang, t_hang=t_h, g_hang=g_hang, P_run=P_run, Q_room=Q_room, Q_ex=m["exhaust_m3h"], backup_kg=backup_kg,
                hang_check=("物干しパイプ R-HP 2 本の容量の確認が要る" if kg_hang > backup_kg else "物干しの容量内"), kw=m["kw"] + (p["machines"]["washer"]["kw"] if lc["machines"] != "rwd" else 0.0))


_SPEC: dict = {}


def _spec():
    if "s" not in _SPEC:
        _SPEC["s"] = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return _SPEC["s"]


def p_spec_load() -> float:
    return _spec()["laundry"]["load_kg_per_day"]


def _backup_kg() -> float:
    return float(_spec()["laundry"]["backup"]["kg"])


def season_info(p, ctx) -> dict:
    """季節の日数と外気温（pv_self.t_month の季節平均）。"""
    tm = ctx["spec"]["pv_self"]["t_month"]
    sm = p["laundry"]["season_months"]
    cl = PF.CLIMATE
    days = dict(winter=cl["hum_days"], summer=cl["dehum_days"])
    days["mid"] = 365 - days["winter"] - days["summer"]
    tout = {s: float(np.mean([tm[m - 1] for m in sm[s]])) for s in SEASONS}
    return dict(days=days, t_out=tout)


def laundry_rooms(p, am, ctx, base) -> dict:
    """7.4 室温・7.5 湿度と除湿機。季節 3 つ。"""
    L = p["laundry"]
    ind = ctx["hl"]["indoor"]
    t_lo, t_hi = t_lo_hi(p, ind)
    si = season_info(p, ctx)
    nid = "1F ランドリー"
    uw = V.unconditioned_temps(ctx, "B", "winter")
    us = V.unconditioned_temps(ctx, "B", "summer")
    H_w, H_s = uw["H_tot"][nid], us["H_tot"][nid]
    Q = V.case_Q(ctx, "A" if base == "A" else "B")
    q_L = V._tr_flow(ctx, Q)[nid]
    mid_t = L["mid"]["t"]
    x_mid = PF.abs_humidity(mid_t, L["mid"]["rh"])
    if base == "A":
        TL = dict(winter=ind["t_win"], mid=mid_t, summer=ind["t_sum"])
    else:
        TL = dict(winter=max(uw["temps"][nid], t_lo), mid=mid_t, summer=us["temps"][nid])
    HL = dict(winter=H_w, mid=H_w, summer=H_s if base != "A" else H_w)
    xh = dict(winter=ind["x_win"], mid=x_mid, summer=ind["x_sum"])
    out = {}
    tot_L = 0.0
    kwh_dh = 0.0
    n_int = am["n_int"]
    for s in SEASONS:
        T_L, H = TL[s], HL[s]
        Q_ex, Q_room = am["Q_ex"], am["Q_room"]
        if Q_ex > 0:
            T_run = (H * T_L + 0.34 * Q_ex * si["t_out"][s] + Q_room * 1000.0) / (H + 0.34 * Q_ex)
        else:
            T_run = T_L + Q_room * 1000.0 / H
        mix = L["mix"][s]
        g_L = am["g_hang"] * (1 - mix)
        x_cap = PF.abs_humidity(T_L, L["rh_max"])
        e_ex = max(0.0, 1.2 * q_L * (x_cap - xh[s]) / 1000.0)
        d = max(0.0, g_L - e_ex)
        L_day = d * am["t_hang"]
        days_s = si["days"][s] / n_int
        kwh_s = L_day * days_s * L["dehum_kwh_per_l"]
        kwh_dh += kwh_s
        rh_no = min(100.0, rh_of(T_L, xh[s] + g_L * 1000.0 / (1.2 * q_L))) if q_L > 0 and g_L > 0 else rh_of(T_L, xh[s])
        flag = ""
        if s == "winter" and T_run < t_lo - 1e-9:
            flag = "運転中に冬の下限未満"
        if s == "summer" and T_run > t_hi + 1e-9:
            flag = "運転中に夏の上限超"
        out[s] = dict(T_L=T_L, T_run=T_run, H_L=H, x_house=xh[s], x_cap=x_cap, q_L=q_L, g_hang=am["g_hang"], mix=mix, g_L=g_L, e_ex=e_ex, d=d, L_day=L_day,
                      ok=bool(L_day <= _spec()["laundry"]["backup"]["dehumidifier_l_per_day"] + 1e-9), rh_noDH=rh_no, days=days_s, kwh_dh=kwh_s,
                      dT_dh=d * L["dehum_kwh_per_l"] * 1000.0 / H, flag=flag, t_out=si["t_out"][s])
    return dict(seasons=out, kwh_dh=kwh_dh, q_L=q_L)


def laundry_calc(p, key, ctx, base) -> dict:
    am = laundry_amounts(p, key)
    rm = laundry_rooms(p, am, ctx, base)
    am = dict(am)
    am["rooms"] = rm["seasons"]
    am["kwh_dh"] = rm["kwh_dh"]
    am["q_L"] = rm["q_L"]
    return am


def laundry_hvac(ctx, base, p, key, am=None) -> dict:
    """7.6 空調への影響。L0 は 0（同一性・v7.6 の再現）。"""
    zero = dict(d_heat_kwh=0.0, d_cool_kwh=0.0, d_hum_kwh=0.0, d_dehum_kwh=0.0, total_kwh=0.0, parts={})
    if key == "L0":
        return dict(zero, n_w=0.0, n_s=0.0, Q_room=0.0, P_run=0.0, t_run=0.0)
    L = p["laundry"]
    am = am or laundry_amounts(p, key)
    ind = ctx["hl"]["indoor"]
    si = season_info(p, ctx)
    cb, ca = ctx["cfg"]["cases"]["B"], ctx["cfg"]["cases"]["A"]
    if base == "A":
        scop, seer = ca["scop"], ca["seer"]
    else:
        scop, seer = cb["scop"] * cb["part_load"], cb["seer"] * cb["part_load"]
    cop_h, cop_d = V._cops(ctx)
    n_w = si["days"]["winter"] / am["n_int"]
    n_s = si["days"]["summer"] / am["n_int"]
    cp = L["couple"]
    Qk = am["Q_room"] * am["t_run"]
    d_heat = -cp * Qk * n_w / scop
    d_cool = cp * Qk * n_s / seer
    d_hum = 0.0
    d_dehum = 0.0
    parts = dict(heat_machine=d_heat, cool_machine=d_cool)
    Qx = am["Q_ex"]
    if Qx > 0:
        t_run = am["t_run"]
        dh = cp * 0.34 * Qx * (ind["t_win"] - si["t_out"]["winter"]) * t_run * n_w / 1000.0 / scop
        dc = cp * 0.34 * Qx * max(0.0, si["t_out"]["summer"] - ind["t_sum"]) * t_run * n_s / 1000.0 / seer
        d_heat += dh
        d_cool += dc
        d_hum += cp * 1.2 * Qx * (ind["x_win"] - L["x_out"]["winter"]) / 1000.0 * t_run * n_w * 0.68 / cop_h
        d_dehum += cp * 1.2 * Qx * max(0.0, L["x_out"]["summer"] - ind["x_sum"]) / 1000.0 * t_run * n_s * 0.68 / cop_d
        parts.update(heat_makeup=dh, cool_makeup=dc)
    d_hum_hang = -L["mix"]["winter"] * am["W_hang"] * n_w * 0.68 / cop_h
    d_hum += d_hum_hang
    parts["hum_hang"] = d_hum_hang
    tot = d_heat + d_cool + d_hum + d_dehum
    return dict(d_heat_kwh=d_heat, d_cool_kwh=d_cool, d_hum_kwh=d_hum, d_dehum_kwh=d_dehum, total_kwh=tot, n_w=n_w, n_s=n_s, Q_room=am["Q_room"], P_run=am["P_run"],
                t_run=am["t_run"], parts=parts)


def laundry_appliances(p, ap, key, am) -> list:
    """LS.APPLIANCES の洗濯乾燥（HP）を既存値×(E_case/E_L0) に置換し、室内干しがあれば除湿機を足す（7.2・7.5）。"""
    ap = copy.deepcopy(ap)
    am0 = laundry_amounts(p, "L0")
    r = am["E_day"] / am0["E_day"]
    for a in ap:
        if a["name"] == "洗濯乾燥（HP）":
            for day in ("weekday", "holiday"):
                a[day] = [(k * r, s, e) for k, s, e in a[day]]
    if am["g_hang"] > 0:
        t0, t1 = p["laundry"]["t_hang"]
        k = am["kwh_dh"] / 365.0
        ap.append(dict(name="ランドリー除湿機（室内干し）", group="appliance", weekday=[(k, t0, t1)], holiday=[(k, t0, t1)]))
    return ap


# ------------------------------------------------------------------ 5.5 年間電力量・4.4 電気代の差
def _cached(ctx, key, fn):
    return V._cached(ctx, key, fn)


def annual77(ctx, case) -> dict:
    p = _p_of(ctx)
    if p is None:
        return _ORIG_ANNUAL(ctx, case)

    def build():
        a = copy.deepcopy(_ORIG_ANNUAL(ctx, case))
        it = a["items"]
        base = "A" if case == "A" else "B"
        extra = {}
        extra["aux_summer"] = sum(m["kwh"] for m in summer_measures77(ctx, base))
        it["cool"] += extra["aux_summer"]
        Lh = laundry_hvac(ctx, base, p, p["laundry_sel"])
        extra["laundry"] = Lh
        it["heat"] = max(0.0, it["heat"] + Lh["d_heat_kwh"])
        it["cool"] = it["cool"] + Lh["d_cool_kwh"]
        it["hum"] = max(0.0, it["hum"] + Lh["d_hum_kwh"])
        it["dehum"] = it["dehum"] + Lh["d_dehum_kwh"]
        a["total"] = sum(it.values())
        a["gross_yen"] = a["total"] * LS.PRICES["kwh_yen"]
        a["extra"] = extra
        return a
    return _cached(ctx, ("annual77", case), build)


def _life_sig(ctx) -> str:
    return repr((LS.APPLIANCES, LS.LIGHT_SCHED, LS.GUEST_THEATER, LS.light_profile is _ORIG_LP))


def _s66_life(ctx) -> dict:
    """新スケジュール・選択した洗濯ケースでの S66（S66'）。b0（v7.6 の hl）で回す。env の外にも（スケジュールの署名で）キャッシュ。"""
    k = _life_sig(ctx)
    if k not in _LIFE:
        res = LS.simulate("S66", ctx["_b0"])
        _LIFE[k] = dict(items=dict(res["items"]), costs=dict(res["costs"]), annual=dict(res["annual"]))
    return _LIFE[k]


def simulate_case77(ctx, case) -> dict:
    if _p_of(ctx) is None:
        return _ORIG_SIM(ctx, case)
    an = V.annual(ctx, case)
    base = _s66_life(ctx)
    bi, it = base["items"], an["items"]
    kh = (it["heat"] + it["aux"]) / bi["heat"]
    kc = (it["cool"] + it["dehum"]) / bi["cool"]
    kq = it["hum"] / bi["hum"]
    vk = (it["vent"] + it["fan"] + it["purifier"]) / 8760.0
    key = (round(kh, 6), round(kc, 6), round(kq, 6), round(vk, 6))
    if key not in V._SIM_CACHE:
        with V._patched(kh, kc, kq, vk):
            res = LS.simulate("S66", ctx["_b0"])
        V._SIM_CACHE[key] = dict(grid=res["annual"]["grid"], demand=res["annual"]["demand"], total_yen=res["costs"]["total"], curtail=res["annual"]["curtail"],
                                 items=dict(res["items"]))
    r = dict(V._SIM_CACHE[key])
    r["d_yen"] = r["total_yen"] - base["costs"]["total"]
    r["d_grid"] = r["grid"] - base["annual"]["grid"]
    r["annual"] = an
    return r


# ------------------------------------------------------------------ 4.5 v7.7 の行
def gates77(ctx, key, r) -> dict:
    p = ctx["v77"]
    base = ctx["_base"]
    g = dict(r["gates"])
    g["H7"] = True if base == "A" else all(m["ok"] for m in summer_measures77(ctx, base))
    g["H8"], _ = humidity_gate(ctx, base, p)
    return g


def _scope_extreme(ctx, p, season) -> tuple:
    """判定対象の室の最低（冬）/最高（夏）。(温度, 室名)。A は設定温度。"""
    ind = ctx["hl"]["indoor"]
    if ctx["_base"] == "A":
        return (ind["t_win"] if season == "winter" else ind["t_sum"]), "（全室空調）"
    ut = V.unconditioned_temps(ctx, "B", season)
    c = {nid: t for nid, t in ut["temps"].items() if in_scope(nid.split(" ", 1)[-1], p)}
    if not c:
        return None, ""
    k = min(c, key=c.get) if season == "winter" else max(c, key=c.get)
    return c[k], k




def _zl_plain(zl) -> list:
    keys = ("zone", "is_zone", "area", "heat_W", "cool_W", "cool_open_W", "req_kW", "unit_kw_cool", "unit_kw_heat", "n_units")
    return [{k: r.get(k) for k in keys} for r in zl]


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items() if k != "ctx"}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, (np.floating,)):
        return float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


def vent_fields(vc, base) -> dict:
    x = vc["A" if base == "A" else "B"]
    return dict(Q=x["Q"], n_air=x["n_air"], n_dehum=x["n_dehum"], n_hum=x["n_hum"], n_desica=x["n_desica"], hum_need=x["hum_need_kg_h"], hum_cap=x["hum_cap_kg_h"],
                hum_cap_ok=bool(x["hum_cap_ok"]), dehum_need=x["dehum_need_kg_h"], dehum_cap=x["dehum_cap_kg_h"], dehum_cap_ok=bool(x["dehum_cap_ok"]),
                rh_winter_design=x["rh_winter_design"], n_dehum_old_basis=vc["n_dehum_old_basis"])


def case_row77(key) -> dict:
    """env の中で 1 ケースの行（素の値）。"""
    b = H76.base_ctx()
    p = b["v77"]
    r = H76.case_result(key, over76_of(p))
    ctx = r["ctx"]
    base = r["base"]
    row = {k: r[k] for k in ("case", "label", "layout", "open", "base", "n_zones", "n_units", "n_desica", "n_equip", "pen", "pipe_len", "unit_mix", "Q_design", "kwh", "d_yen", "initial",
                             "init_lo", "init_hi", "maint", "elec_man", "total30", "total15", "outage", "outage_rooms_cloudy", "cloudy_units", "mc4", "mc5", "panel_opt", "mech_W",
                             "free_m2", "min_temp", "min_room")}
    row = _plain(row)
    row["gates"] = gates77(ctx, key, r)
    row["zl"] = _plain(_zl_plain(r["zl"]))
    vc = V.vent_check(ctx, base)
    row["vent"] = _plain(vent_fields(vc, base))
    _, hg = humidity_gate(ctx, base, p)
    row["vent"]["rh27"] = hg["rh27"]
    mh = V.mech_heat(ctx, base)
    row["mech"] = _plain(dict(measure_key=mh["measure_key"], measure=mh["measure"], q_needed=mh["q_needed_m3h"], T_passive=mh["T_passive"], Q_W=mh["Q_W"], T_house=mh["T_house"],
                              T_after=mh["T_after"]))
    ind = ctx["hl"]["indoor"]
    t_lo, t_hi = t_lo_hi(p, ind)
    row["t_lo"], row["t_hi"] = t_lo, t_hi
    row["t_min_scope"], row["t_min_scope_room"] = _scope_extreme(ctx, p, "winter")
    row["t_max_scope"], row["t_max_scope_room"] = _scope_extreme(ctx, p, "summer")
    if base == "B":
        uw = V.unconditioned_temps(ctx, "B", "winter")
        us = V.unconditioned_temps(ctx, "B", "summer")
        row["winter_measures"] = _plain(uw["measures"])
        row["summer_measures"] = _plain(summer_measures77(ctx, base))
        row["temps_w"], row["temps_s"] = _plain(uw["temps"]), _plain(us["temps"])
        row["out_scope_cold"] = _plain(out_scope_cold(ctx, p))
        row["scope"] = {nid: in_scope(nid.split(" ", 1)[-1], p) for nid in uw["temps"]}
        row["hab"] = _plain(r["hab"])
        after = []
        okm = {m["id"]: m for m in uw["measures"]}
        for nid, t in uw["temps"].items():
            if in_scope(nid.split(" ", 1)[-1], p):
                after.append(max(t, t_lo) if (nid in okm and okm[nid]["ok"]) or t >= t_lo else t)
        row["t_min_after"] = min(after) if after else None
    else:
        row.update(winter_measures=[], summer_measures=[], temps_w={}, temps_s={}, out_scope_cold=[], scope={}, hab=dict(rooms={}, ok=True), t_min_after=ind["t_win"])
        row["coin"] = _plain(H76.coincident_peak(ctx))
        zl = V.zone_loads(ctx, "A")
        row["A_sum"] = dict(heat_kW=sum(z["heat_W"] for z in zl) / 1000.0, cool_kW=sum(z["cool_W"] for z in zl) / 1000.0,
                            sys_kW=sum(ctx["cfg"]["cases"]["A"]["systems_kw"]))
    row["extra"] = _plain(V.annual(ctx, base).get("extra", {}))
    hh = V.zone_hours(ctx)
    row["zone_hours"] = _plain({z: v["hours"] for z, v in hh.items()})
    row["life_total_yen"] = V.simulate_case(ctx, base)["total_yen"]
    return row


# ------------------------------------------------------------------ 7.7 洗濯機器の採否
def layout_check(p, key) -> dict:
    """F1 配置・F2 回路・F3 排気貫通。"""
    LL = p["laundry_layout"]
    lc = p["laundry_cases"][key]
    M = p["machines"]
    out = dict(key=key)
    if lc["machines"] == "rwd":
        return dict(key=key, F1=True, F2=True, F3=True, note="既存の配置（R-WD×2）")
    wash, dr = M["washer"], M[lc["machines"]]
    ww, wd, wh = wash["size"]
    dw, dd, dh = dr["size"]
    y0 = LAUNDRY_ROOM[1] + LL["gap"]
    y_dr0, y_dr1 = y0, y0 + dw
    y_w0 = y_dr1 + LL["gap"]
    y_w1 = y_w0 + ww
    span = ww + dw + 3 * LL["gap"]
    aisle = LL["aisle_to_x"] - (LAUNDRY_ROOM[0] + max(wd, dd))
    h_lim = LL["window_sill_fl"] - 50
    h_ok = (wh + wash["base_h"]) <= h_lim if False else max(wh, wash.get("base_h", 0) + wh if False else wh + wash["base_h"], dh) <= h_lim
    drain_ok = y_w0 - 1e-9 <= DRAIN_XY[1] <= y_w1 + 1e-9 and DRAIN_XY[0] <= LAUNDRY_ROOM[0] + wd
    end_gap = LAUNDRY_ROOM[3] - y_w1
    F1 = bool(span <= (LAUNDRY_ROOM[3] - LAUNDRY_ROOM[1]) + 1e-9 and aisle >= LL["aisle_min"] and h_ok and drain_ok and end_gap >= LL["gap"] - 1e-9)
    out.update(F1=F1, span=span, aisle=aisle, h_ok=h_ok, drain_ok=drain_ok, y_dryer=(y_dr0, y_dr1), y_washer=(y_w0, y_w1), end_gap=end_gap, h_max=max(wh + wash["base_h"], dh), h_lim=h_lim)
    out["F2"] = True
    out["circuit"] = dr["circuit"]
    F3 = True
    sl = []
    if dr["pen"] > 0:
        od = LL["sleeve_od"]
        zc = LL["sleeve_z_fl"]
        e = LL["edge_min"]
        ys = [LAUNDRY_ROOM[1] + e, LAUNDRY_ROOM[3] - e]
        for y in ys[: dr["pen"]]:
            dz = AW14["z0"] - (zc + od / 2.0)
            dy = max(AW14["u0"] - (y + od / 2.0), (y - od / 2.0) - AW14["u1"], 0.0)
            clear = max(dz, dy)
            ok = bool(clear >= LL["edge_min"] - 1e-9 and (y - LAUNDRY_ROOM[1]) >= e - 1e-9 and (LAUNDRY_ROOM[3] - y) >= e - 1e-9)
            sl.append(dict(y=y, z=zc, clear=clear, ok=ok))
            F3 = F3 and ok
        F3 = F3 and DUCT_STRAIGHT_M <= 1.0
    out.update(F3=bool(F3), sleeves=sl, duct_m=DUCT_STRAIGHT_M if dr["pen"] else 0.0)
    return out


def laundry_costs(p, key, ev, ev_l1) -> dict:
    """30 年費用（万円）。ev＝その洗濯ケースの評価、ev_l1＝L1 の評価。"""
    M, lc = p["machines"], p["laundry_cases"][key]
    pen_man = ctx_pen_cost()
    if lc["machines"] == "rwd":
        equip, extra, life, maint, pen = M["rwd"]["cost_man"], 0.0, M["rwd"]["life_y"], M["rwd"]["maint_man"], 0
    else:
        d = M[lc["machines"]]
        equip, extra, life, maint, pen = M["washer"]["cost_man"] + d["cost_man"], d["extra_man"], d["life_y"], d["maint_man"], d["pen"]
    pen_c = pen * pen_man
    n_repl = max(0, int(math.floor(30 / life - 1e-9)))
    repl = equip * n_repl
    d_life = (ev["life_yen"] - ev_l1["life_yen"]) / 1e4
    hv = ev["hv"]["total_kwh"] * LS.PRICES["kwh_yen"] / 1e4
    elec_year = d_life + hv
    total30 = equip + extra + pen_c + repl + maint * 30 + elec_year * 30
    return dict(equip=equip, extra=extra, pen_cost=pen_c, repl=repl, maint_year=maint, d_life_man=d_life, hv_man=hv, elec_year=elec_year, total30=total30, initial=equip + extra + pen_c,
                n_repl=n_repl)


def ctx_pen_cost() -> float:
    return float(_spec()["hvac_v75"]["costs"]["penetration"]["rc_wall"])


def laundry_eval(over, key, case_key="S2") -> dict:
    """洗濯ケース key を case_key の文脈で評価（素の値）。"""
    with env(over, key) as (p, b):
        ctx = H76.case_ctx(case_key, over76_of(p))
        base = ctx["_base"]
        am = laundry_calc(p, key, ctx, base)
        hv = laundry_hvac(ctx, base, p, key, am)
        life = _s66_life(b)
        lay = layout_check(p, key)
        return _plain(dict(key=key, case_key=case_key, am=am, hv=hv, life_yen=life["costs"]["total"], life_grid=life["annual"]["grid"], layout=lay,
                           kw=am["kw"], pen=(p["machines"][p["laundry_cases"][key]["machines"]].get("pen", 0))))


def decide_laundry(p, evs, cands=LAUNDRY_CAND[1:]) -> dict:
    """7.7 の規則（純関数）。evs＝{key: laundry_eval の結果（L1 を含む）}。"""
    tie = p["decision"]["tie_pct"]
    l1 = evs["L1"]
    rows = {}
    for k in ("L0", "L1") + tuple(cands):
        if k in evs:
            rows[k] = dict(laundry_costs(p, k, evs[k], l1), F1=evs[k]["layout"]["F1"], F2=evs[k]["layout"]["F2"], F3=evs[k]["layout"]["F3"])
    ok = [k for k in cands if k in rows and rows[k]["F1"] and rows[k]["F2"] and rows[k]["F3"]]
    reason = []
    rej = [k for k in cands if k in rows and k not in ok]
    if rej:
        reason.append("実現条件（F1〜F3）を満たさない案: " + "・".join(rej))
    if not ok:
        return dict(case=None, rows=rows, reason=reason + ["実現できる案がない"], tie=False, margin_pct=None)
    if len(ok) == 1:
        return dict(case=ok[0], rows=rows, reason=reason + [f"実現できる案は {ok[0]} だけ"], tie=False, margin_pct=None)
    ok.sort(key=lambda k: (rows[k]["total30"], k))
    a, b2 = ok[0], ok[1]
    hi = max(rows[a]["total30"], rows[b2]["total30"])
    margin = (rows[b2]["total30"] - rows[a]["total30"]) / hi * 100.0
    if margin >= tie:
        return dict(case=a, rows=rows, reason=reason + [f"30 年費用が小さい（{a}＝{rows[a]['total30']:.1f}・{b2}＝{rows[b2]['total30']:.1f} 万円、差 {margin:.1f}% ≧ {tie}%）"], tie=False, margin_pct=margin)
    reason.append(f"30 年費用の差 {margin:.1f}% は {tie}% 未満で同等")
    pen = {k: evs[k]["pen"] for k in (a, b2)}
    kw = {k: evs[k]["kw"] for k in (a, b2)}
    if pen[a] != pen[b2]:
        pick = a if pen[a] < pen[b2] else b2
        reason.append(f"新設貫通 {a}＝{pen[a]}・{b2}＝{pen[b2]} → {pick}")
    elif abs(kw[a] - kw[b2]) > 1e-9:
        pick = a if kw[a] < kw[b2] else b2
        reason.append(f"定格 kW {a}＝{kw[a]:g}・{b2}＝{kw[b2]:g} → {pick}")
    else:
        pick = a
        reason.append("貫通・定格が同じ → 30 年費用が小さい方")
    return dict(case=pick, rows=rows, reason=reason, tie=True, margin_pct=margin)


def laundry_compare(over=None, case_key="S2") -> dict:
    """L0・L1・L2a・L2b の評価と採否（case_key の文脈）。"""
    over = dict(over or {})
    evs = {k: laundry_eval(over, k, case_key) for k in ("L0",) + ("L1",) + LAUNDRY_CAND[1:]}
    p = make_params(over)
    return dict(evs=evs, decision=decide_laundry(p, evs), case_key=case_key)


# ------------------------------------------------------------------ 行の共通部（v7.6・v7.7 共通）と v7.6 の行
def _row_core(key, r, scope_p) -> dict:
    """H76.case_result の行 r から素の値の行を作る（env の内外どちらでも可）。scope_p＝{"scope": {"exclude": [...]}}。"""
    ctx = r["ctx"]
    base = r["base"]
    row = {k: r[k] for k in ("case", "label", "layout", "open", "base", "n_zones", "n_units", "n_desica", "n_equip", "pen", "pipe_len", "unit_mix", "Q_design", "kwh", "d_yen", "initial",
                             "init_lo", "init_hi", "maint", "elec_man", "total30", "total15", "outage", "outage_rooms_cloudy", "cloudy_units", "mc4", "mc5", "panel_opt", "mech_W",
                             "free_m2", "min_temp", "min_room")}
    row = _plain(row)
    row["zl"] = _plain(_zl_plain(r["zl"]))
    vc = V.vent_check(ctx, base)
    row["vent"] = _plain(vent_fields(vc, base))
    ind = ctx["hl"]["indoor"]
    row["vent"]["rh27"] = rh_of(27.0, ind["x_sum"])
    mh = V.mech_heat(ctx, base)
    row["mech"] = _plain(dict(measure_key=mh["measure_key"], measure=mh["measure"], q_needed=mh["q_needed_m3h"], T_passive=mh["T_passive"], Q_W=mh["Q_W"], T_house=mh["T_house"],
                              T_after=mh["T_after"]))
    row["t_min_scope"], row["t_min_scope_room"] = _scope_extreme(ctx, scope_p, "winter")
    row["t_max_scope"], row["t_max_scope_room"] = _scope_extreme(ctx, scope_p, "summer")
    if base == "B":
        uw = V.unconditioned_temps(ctx, "B", "winter")
        us = V.unconditioned_temps(ctx, "B", "summer")
        row["temps_w"], row["temps_s"] = _plain(uw["temps"]), _plain(us["temps"])
        row["winter_measures"] = _plain(uw["measures"])
        row["hab"] = _plain(r["hab"])
        row["scope"] = {nid: in_scope(nid.split(" ", 1)[-1], scope_p) for nid in uw["temps"]}
    else:
        row.update(temps_w={}, temps_s={}, winter_measures=[], hab=dict(rooms={}, ok=True), scope={})
        row["coin"] = _plain(H76.coincident_peak(ctx))
        zl = V.zone_loads(ctx, "A")
        row["A_sum"] = dict(heat_kW=sum(z["heat_W"] for z in zl) / 1000.0, cool_kW=sum(z["cool_W"] for z in zl) / 1000.0, sys_kW=sum(ctx["cfg"]["cases"]["A"]["systems_kw"]))
    hh = V.zone_hours(ctx)
    row["zone_hours"] = _plain({z: v["hours"] for z, v in hh.items()})
    row["extra"] = _plain(V.annual(ctx, base).get("extra", {}))
    return row


def case_row77(key) -> dict:
    """env の中で 1 ケースの行（素の値）。"""
    b = H76.base_ctx()
    p = b["v77"]
    r = H76.case_result(key, over76_of(p))
    ctx = r["ctx"]
    base = r["base"]
    row = _row_core(key, r, p)
    row["gates"] = gates77(ctx, key, r)
    _, hg = humidity_gate(ctx, base, p)
    ind = ctx["hl"]["indoor"]
    row["t_lo"], row["t_hi"] = t_lo_hi(p, ind)
    row["summer_measures"] = _plain(summer_measures77(ctx, base))
    if base == "B":
        uw = V.unconditioned_temps(ctx, "B", "winter")
        row["out_scope_cold"] = _plain(out_scope_cold(ctx, p))
        okm = {m["id"]: m for m in uw["measures"]}
        t_lo = row["t_lo"]
        after = []
        for nid, t in uw["temps"].items():
            if in_scope(nid.split(" ", 1)[-1], p):
                after.append(max(t, t_lo) if (nid in okm and okm[nid]["ok"]) else t)
        row["t_min_after"] = min(after) if after else None
    else:
        row["out_scope_cold"] = []
        row["t_min_after"] = ind["t_win"]
    row["life_total_yen"] = V.simulate_case(ctx, base)["total_yen"]
    return row


def v76_rows(scope_exclude) -> dict:
    """v7.6 の 6 ケース（env の外・H76.case_result）。"""
    sp = {"scope": {"exclude": list(scope_exclude)}}
    out = {}
    for k in CASE_KEYS:
        r = H76.case_result(k)
        row = _row_core(k, r, sp)
        row["gates"] = dict(r["gates"])
        row["life_total_yen"] = V.simulate_case(r["ctx"], r["base"])["total_yen"]
        out[k] = row
    return out


# ------------------------------------------------------------------ シナリオ（1 つの over で全ケース・判定）
def sched_table(p) -> dict:
    """スケジュールの窓と日 kWh（v7.6 と v7.7）。env の外（元の LS）で呼ぶ。"""
    def pack(ls, ap, guest):
        def kwh(prefix, day):
            return sum(k for a in ap if a["name"].startswith(prefix) for k, _, _ in a.get(day, []))
        return dict(gym_light=dict(weekday=[list(w) for w in ls["ジム"]["weekday"]], holiday=[list(w) for w in ls["ジム"]["holiday"]]),
                    theater_light=dict(weekday=[list(w) for w in ls["シアター"]["weekday"]], holiday=[list(w) for w in ls["シアター"]["holiday"]]),
                    gym_kwh=dict(weekday=kwh("ジム", "weekday"), holiday=kwh("ジム", "holiday")),
                    theater_kwh=dict(weekday=kwh("シアター", "weekday"), holiday=kwh("シアター", "holiday"), guest=guest[0]),
                    theater_events=dict(weekday=[list(e) for a in ap if a["name"].startswith("シアター") for e in a["weekday"]],
                                        holiday=[list(e) for a in ap if a["name"].startswith("シアター") for e in a["holiday"]]),
                    gym_events=dict(weekday=[list(e) for a in ap if a["name"].startswith("ジム") for e in a["weekday"]], holiday=[list(e) for a in ap if a["name"].startswith("ジム") for e in a["holiday"]]),
                    guest=list(guest))
    ls0, ap0, g0 = copy.deepcopy(LS.LIGHT_SCHED), copy.deepcopy(LS.APPLIANCES), LS.GUEST_THEATER
    ls1, ap1, g1 = schedules_77(p)
    return dict(v76=pack(ls0, ap0, g0), v77=pack(ls1, ap1, g1))


def sched_windows_ok(p) -> dict:
    """R5: 窓が範囲内か。"""
    ls1, ap1, g1 = schedules_77(p)
    lim = p["schedules"]["limits"]
    gym = [w for d in ("weekday", "holiday") for w in ls1["ジム"].get(d, [])]
    gym += [(s, e) for a in ap1 if a.get("group") == "gym" for d in ("weekday", "holiday") for _, s, e in a.get(d, [])]
    th = [w for d in ("weekday", "holiday") for w in ls1["シアター"].get(d, [])]
    th += [(s, e) for a in ap1 if a.get("theater") for d in ("weekday", "holiday") for _, s, e in a.get(d, [])]
    th += [(g1[1], g1[2])]
    return dict(gym=all(lim["gym"][0] <= s and e <= lim["gym"][1] for s, e in gym), theater=all(lim["theater"][0] <= s and e <= lim["theater"][1] for s, e in th))


def vent_ref(over, sel, summer_rh) -> dict:
    """夏の除湿の設計 RH を変えた参考行（B・S2 の文脈）。"""
    o = dict(over or {})
    o["conditions.design_rh.summer"] = summer_rh
    with env(o, sel) as (p, b):
        ctx = H76.case_ctx("S2", over76_of(p))
        vc = V.vent_check(ctx, "B")
        lay = V.mech_layout(ctx, "B")
        return _plain(dict(rh=summer_rh, **vent_fields(vc, "B"), H1=bool(lay["ok"]), x_sum=ctx["hl"]["indoor"]["x_sum"], rh27=rh_of(27.0, ctx["hl"]["indoor"]["x_sum"])))


def scenario(over=None, ref40=False) -> dict:
    over = dict(over or {})
    p0 = make_params(over)
    lcmp = None
    if p0["laundry_sel"] is not None:
        sel = p0["laundry_sel"]
    else:
        lcmp = laundry_compare(over, "S2")
        sel = lcmp["decision"]["case"]
    out = dict(over=over, sel=sel, lcmp=lcmp)
    with env(over, sel) as (p, b):
        out["p"] = copy.deepcopy(p)
        IND = b["_IND"]
        out["ind"] = dict(t_win=IND["t_win"], t_sum=IND["t_sum"], x_win=IND["x_win"], x_sum=IND["x_sum"], label=IND["label"])
        hl, bei = b["hl"], b["bei"]
        out["hl"] = dict(hum_kwh=hl["hum_kwh"], heat_kwh_tb=bei["heat_kwh_tb"], cool_kwh_tb=bei["cool_kwh_tb"], hdd=hl["hdd"], cdd=hl["cdd"], heat_W=hl["heat"] * 1000.0, cool_W=hl["cool"] * 1000.0)
        out["mech_t_house"] = b["cfg"]["aux_extra"]["mech_t_house"]
        rows = {k: case_row77(k) for k in CASE_KEYS}
        out["rows"] = rows
        h76p = H76.params()
        cand = [rows[k] for k in h76p["candidates"]]
        out["dec"] = _plain(H76.decide_v76(cand, h76p, "strict"))
        out["dec_ref"] = _plain(H76.decide_v76(cand, h76p, "coincident"))
        allr = list(rows.values())
        out["verdict"] = H76.simplify_verdict(allr, out["dec"], h76p["baseline"])
        out["verdict_ref"] = H76.simplify_verdict(allr, out["dec_ref"], h76p["baseline"])
        rec = out["dec"]["case"]
        # S2 の文脈の洗濯の詳細（採用ケース）
        S2 = H76.case_ctx("S2", over76_of(p))
        out["laundry_sel_detail"] = _plain(laundry_calc(p, sel, S2, "B"))
        out["laundry_hvac_S2"] = _plain(laundry_hvac(S2, "B", p, sel))
        life = _s66_life(b)
        out["life"] = dict(sp=dict(items=dict(life["items"]), yen=life["costs"]["total"], demand=life["annual"]["demand"], grid=life["annual"]["grid"], curtail=life["annual"]["curtail"]))
        if rec:
            rc = H76.case_ctx(rec, over76_of(p))
            res = V.simulate_case(rc, rc["_base"])
            out["life"]["sp_rec"] = dict(items=dict(res["items"]), yen=res["total_yen"], demand=res["demand"], grid=res["grid"], curtail=res["curtail"], case=rec)
    out["life"] = _plain(out["life"])
    out["sched"] = sched_table(out["p"])
    out["sched_ok"] = sched_windows_ok(out["p"])
    out["lcmp_rec"] = None
    if rec and rec != "S2" and p0["laundry_sel"] is None:
        out["lcmp_rec"] = laundry_compare(over, rec)
    if ref40:
        out["ref40"] = vent_ref(over, sel, 40)
    return out


def identity_rows() -> dict:
    """R1: 同一性モード（4.6）の 6 ケースの行（素の値）。"""
    sc = scenario(dict(IDENTITY))
    return sc


def v76_life() -> dict:
    b0 = V.context()
    res = LS.simulate("S66", b0)
    return dict(items=dict(res["items"]), yen=res["costs"]["total"], demand=res["annual"]["demand"], grid=res["annual"]["grid"], curtail=res["annual"]["curtail"])


# ------------------------------------------------------------------ 集計
_COL: dict = {}


def _fails(g, row_case=None) -> str:
    bad = [k for k, v in g.items() if not v and k != "H3c"]
    if "H3c" in g and not g["H3c"]:
        bad.append("H3c")
    return "・".join(bad)


def identity_maxdiff() -> dict:
    """R1: 同一性モードと H76.case_result の最大差（total30・initial・d_yen・kwh 各項・台数・停電・MC）。"""
    sc = identity_rows()
    mx = 0.0
    exact = True
    for k in CASE_KEYS:
        r = H76.case_result(k)
        n = sc["rows"][k]
        for f in ("total30", "initial", "d_yen"):
            mx = max(mx, abs(r[f] - n[f]))
        for f in r["kwh"]:
            mx = max(mx, abs(r["kwh"][f] - n["kwh"][f]))
        for f in ("n_units", "n_desica", "mc4", "mc5"):
            exact = exact and (r[f] == n[f])
        for w in r["outage"]:
            exact = exact and (r["outage"][w] == n["outage"][w])
    return dict(max_abs=mx, counts_exact=exact)


def sens_summary(sid, label, over, sc) -> dict:
    R = sc["rows"]
    s2 = R["S2"]
    zl = next(z for z in s2["zl"] if z["zone"] == "図書室")
    d = sc["lcmp"]["decision"] if sc.get("lcmp") else None
    return dict(id=sid, label=label, sel=sc["sel"], dec=sc["dec"]["case"], dec_ref=sc["dec_ref"]["case"], over=over,
                t30={k: R[k]["total30"] for k in ("S1", "S2", "S3")}, gates={k: _fails(R[k]["gates"]) for k in ("S1", "S2", "S3")},
                s2_mech=s2["mech"]["measure_key"], s2_mech_q=s2["mech"]["q_needed"], s2_aux=s2["kwh"]["aux"], s2_hum=s2["kwh"]["hum"], s2_total_kwh=s2["kwh"]["total"],
                s2_unit=f"{zl['unit_kw_cool']:g}kW×{zl['n_units']}", n_desica=s2["n_desica"], s2_h1=s2["gates"]["H1"], s2_tmin=s2["t_min_scope"],
                laundry_rows={k: v["total30"] for k, v in (d["rows"].items() if d else [])}, laundry_reason=(d["reason"] if d else []), laundry_tie=(d["tie"] if d else None))


def collect() -> dict:
    if "d" in _COL:
        return _COL["d"]
    D = {}
    p0 = params()
    D["p"] = p0
    D["ident"] = identity_maxdiff()
    sc = scenario(None, ref40=True)
    D["c"] = sc
    D["v76"] = v76_rows(sc["p"]["scope"]["exclude"])
    h76p = H76.params()
    cand = [D["v76"][k] for k in h76p["candidates"]]
    D["v76_dec"] = _plain(H76.decide_v76(cand, h76p, "strict"))
    D["v76_dec_ref"] = _plain(H76.decide_v76(cand, h76p, "coincident"))
    D["v76_life"] = v76_life()
    rec76 = D["v76_dec"]["case"]
    rc = H76.case_ctx(rec76)
    res = V.simulate_case(rc, rc["_base"])
    D["v76_life_rec"] = dict(yen=res["total_yen"], demand=res["demand"], grid=res["grid"], curtail=res["curtail"], case=rec76)
    b0 = V.context()
    h0 = b0["hl"]
    D["v76_ind"] = dict(t_win=h0["indoor"]["t_win"], t_sum=h0["indoor"]["t_sum"], x_win=h0["indoor"]["x_win"], x_sum=h0["indoor"]["x_sum"])
    D["v76_hl"] = dict(hum_kwh=h0["hum_kwh"], heat_kwh_tb=b0["bei"]["heat_kwh_tb"], cool_kwh_tb=b0["bei"]["cool_kwh_tb"])
    D["v76_mech_t_house"] = b0["cfg"]["aux_extra"]["mech_t_house"]
    D["d0"] = LS._existing_d0()
    sens = []
    for sid, label, over in SENS77:
        s = sc if sid == "K0" else scenario(over)
        sens.append(sens_summary(sid, label, over, s))
    D["sens"] = sens
    D["sens_rows"] = {}
    _COL["d"] = D
    return D


# ------------------------------------------------------------------ CSV
def _r(x, nd=1):
    return round(float(x), nd)


def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def _ok(b):
    return "○" if b else "×"


def _sgn(x, nd=1):
    return f"{x:+,.{nd}f}"


def metrics(row) -> list:
    """差分表の指標 [(名前, 値)]。値が数値ならば差を出す。"""
    zl = [z for z in row["zl"] if z["is_zone"]]
    gf = _fails(row["gates"])
    return [("室内機台数", row["n_units"]), ("機種の内訳", row["unit_mix"]), ("デシカ台数", row["n_desica"]), ("n_hum（加湿に要る台数）", row["vent"]["n_hum"]),
            ("設計RH 冬 %", _r(row["vent"]["rh_winter_design"], 1)), ("除湿必要 kg/h", _r(row["vent"]["dehum_need"], 2)),
            ("Σ暖房 W（ゾーン）", _r(sum(z["heat_W"] for z in zl), 0)), ("Σ冷房 W（ゾーン）", _r(sum(z["cool_W"] for z in zl), 0)),
            ("暖房 kWh", _r(row["kwh"]["heat"], 0)), ("冷房 kWh", _r(row["kwh"]["cool"], 0)), ("加湿 kWh", _r(row["kwh"]["hum"], 0)), ("除湿 kWh", _r(row["kwh"]["dehum"], 0)),
            ("送風 kWh", _r(row["kwh"]["fan"], 0)), ("補助 kWh", _r(row["kwh"]["aux"], 0)), ("合計 kWh", _r(row["kwh"]["total"], 0)),
            ("電気代差 円/年（S66' 比）", _r(row["d_yen"], 0)), ("初期 万円", _r(row["initial"], 1)), ("維持 万円/年", _r(row["maint"], 2)), ("30 年 万円", _r(row["total30"], 1)),
            ("停電 曇天 運転台数", row["outage"]["cloudy"]), ("MC-4 回路", row["mc4"]), ("MC-5 回路", row["mc5"]), ("機械室の発熱 W", _r(row["mech_W"], 0)),
            ("機械室の対策", "AC-M（ルームエアコン 2.2kW）" if row["mech"]["measure_key"] == "ac" else "ガラリ（還気で排熱）"),
            ("冬の最低（範囲内）℃", _r(row["t_min_scope"], 1) if row["t_min_scope"] is not None else ""), ("冬の最低の室", row["t_min_scope_room"]),
            ("夏の最高（範囲内）℃", _r(row["t_max_scope"], 1) if row["t_max_scope"] is not None else ""), ("夏の最高の室", row["t_max_scope_room"]),
            ("不合格の必須条件", gf or "なし")]


def csv_tables() -> dict:
    D = collect()
    sc = D["c"]
    p = sc["p"]
    R, R6 = sc["rows"], D["v76"]
    out = {}
    ind6, ind7 = D["v76_ind"], sc["ind"]
    sch = sc["sched"]
    cond = [("冬の設計室温 ℃（負荷計算）", ind6["t_win"], ind7["t_win"], "ユーザー指示（冬の基本 19℃）。v7.6 は requirements.indoor の上限側 21℃"),
            ("冬の設計 絶対湿度 g/kg", _r(ind6["x_win"], 2), _r(ind7["x_win"], 2), "冬 RH 45% 以上の下限（v7.6 は 60%）"),
            ("冬の最低（非空調室の下限）℃", 18.0, p["conditions"]["winter"]["t_min"], "WHO Housing and health guidelines（2018）の寒い季節 18℃ を『人が使う室』の下限と読む【解釈】"),
            ("夏の設計室温 ℃", ind6["t_sum"], ind7["t_sum"], "ユーザー指示（夏の基本 25.5℃）。v7.6 は下限側 25℃"),
            ("夏の設計 絶対湿度 g/kg", _r(ind6["x_sum"], 2), _r(ind7["x_sum"], 2), "夏 RH 40〜55% の上限 55% を除湿の設計点（v7.6 も 55%）"),
            ("夏の最高 ℃（非空調室の上限）", 28.0, p["conditions"]["summer"]["t_max"], "ユーザー指示（最も暑い場所 27℃）。v7.6 は H6（室内機のない居室）の 28℃"),
            ("夏の RH 下限 %", "", p["conditions"]["summer"]["rh_range"][0], "過除湿の下限。RH(27℃, x_sum) ≧ 40% を確認するだけ（H8）"),
            ("H6 の閾値 冬/夏 ℃", "20/28", f"{p['criteria_v76']['t_hab_noac_min_w']:g}/{p['criteria_v76']['t_hab_noac_max_s']:g}", "室内機のない居室の判定を読み替え"),
            ("ジム（平日）", "7:00〜7:45・17:00〜17:45", "7:00〜7:45・9:00〜9:45", "ジムは午前（6〜12 時）のみ【仮定】大人 B を 9 時台に移す"),
            ("シアター（平日）", "14〜15 時・20〜21 時", "14〜16 時", "10〜18 時に絞る。使用時間は同じ 2h"),
            ("シアター（休日）", "10〜11 時・19:30〜22 時", "10〜11 時・13:30〜16 時", "使用時間は同じ 3.5h"),
            ("シアター（来客 +2h）", "22〜24 時", "16〜18 時", ""),
            ("洗濯の頻度", "毎日（10kg/日）", f"{p['laundry']['interval_days']} 日に 1 回（20kg/回）", "ユーザー指示"),
            ("乾燥機にかける割合", "1.0（全量）", p["laundry"]["dryer_share"], "バスタオル・デニム等（乾燥機 5kg×1 回/洗濯日）【仮定】。残りは室内干し"),
            ("ランドリー機器", "ドラム式洗濯乾燥機×2（HP）", p["laundry_cases"][sc["sel"]]["label"], "ユーザー追加指示（洗濯機 1＋乾燥機 1）。採否は 7.7 の規則"),
            ("機械室の夏の周囲温度 ℃", D["v76_mech_t_house"], sc["mech_t_house"], "夏の基本＋1.0（v7.5 の 25→26 と同じ差）。感度 K1 で 26.0"),
            ("冬の補助暖房の目標 ℃（不足熱量）", 20.0, p["aux"]["target_w"], "対象は判定対象の室だけ（収納・PS・DS・機械室を除く）")]
    out["v77_conditions.csv"] = (["項目", "v7.6", "v7.7", "出典・読み方"], [dict(zip(["項目", "v7.6", "v7.7", "出典・読み方"], c)) for c in cond])
    # cases
    cols = ["ケース", "ラベル", "間取り", "開口の結合", "方式", "ゾーン数", "室内機台数", "機種の内訳", "デシカ台数", "n_hum", "設計RH冬", "除湿必要kg/h", "機器台数", "Q_design m3/h", "暖房kWh", "冷房kWh", "加湿kWh", "除湿kWh", "送風kWh", "補助kWh",
            "合計kWh", "電気代 S66'比 円/年", "初期 万円", "初期 -30%", "初期 +30%", "維持 万円/年", "30年 万円", "Δ30年（S0比）万円", "新設貫通 RC壁", "新設貫通 2Fスラブ", "新設貫通 RF", "配管長合計 m", "停電運転台数 日射ゼロ",
            "停電運転台数 曇天", "停電運転台数 晴天平均", "停電曇天で運転できる室", "MC-4 回路", "MC-5 回路", "盤の案", "機械室の発熱 W", "非空調室の冬の最低（範囲内）℃", "最低の室", "夏の最高（範囲内）℃", "夏の最高の室",
            "H1", "H2", "H3", "H3c（同時ピーク）", "H4", "H5", "H6", "H7", "H8", "洗濯ケース", "推奨（本判定）", "参考推奨（同時ピーク）"]
    rows = []
    for k in CASE_KEYS:
        r = R[k]
        g = r["gates"]
        rows.append({"ケース": k, "ラベル": r["label"], "間取り": r["layout"], "開口の結合": "あり" if r["open"] else "なし", "方式": r["base"], "ゾーン数": r["n_zones"], "室内機台数": r["n_units"], "機種の内訳": r["unit_mix"],
                     "デシカ台数": r["n_desica"], "n_hum": r["vent"]["n_hum"], "設計RH冬": _r(r["vent"]["rh_winter_design"], 1), "除湿必要kg/h": _r(r["vent"]["dehum_need"], 2), "機器台数": r["n_equip"],
                     "Q_design m3/h": _r(r["Q_design"], 0), "暖房kWh": _r(r["kwh"]["heat"], 0), "冷房kWh": _r(r["kwh"]["cool"], 0), "加湿kWh": _r(r["kwh"]["hum"], 0), "除湿kWh": _r(r["kwh"]["dehum"], 0),
                     "送風kWh": _r(r["kwh"]["fan"], 0), "補助kWh": _r(r["kwh"]["aux"], 0), "合計kWh": _r(r["kwh"]["total"], 0), "電気代 S66'比 円/年": _r(r["d_yen"], 0), "初期 万円": _r(r["initial"], 1),
                     "初期 -30%": _r(r["init_lo"], 1), "初期 +30%": _r(r["init_hi"], 1), "維持 万円/年": _r(r["maint"], 2), "30年 万円": _r(r["total30"], 1), "Δ30年（S0比）万円": _r(r["total30"] - R["S0"]["total30"], 1),
                     "新設貫通 RC壁": r["pen"]["rc_wall"], "新設貫通 2Fスラブ": r["pen"]["slab"], "新設貫通 RF": r["pen"]["roof"], "配管長合計 m": _r(r["pipe_len"], 1),
                     "停電運転台数 日射ゼロ": r["outage"]["zero"], "停電運転台数 曇天": r["outage"]["cloudy"], "停電運転台数 晴天平均": r["outage"]["avg"], "停電曇天で運転できる室": "・".join(r["outage_rooms_cloudy"]),
                     "MC-4 回路": r["mc4"], "MC-5 回路": r["mc5"], "盤の案": r["panel_opt"] or "", "機械室の発熱 W": _r(r["mech_W"], 0),
                     "非空調室の冬の最低（範囲内）℃": "" if r["t_min_scope"] is None else _r(r["t_min_scope"], 1), "最低の室": r["t_min_scope_room"],
                     "夏の最高（範囲内）℃": "" if r["t_max_scope"] is None else _r(r["t_max_scope"], 1), "夏の最高の室": r["t_max_scope_room"],
                     "H1": _ok(g["H1"]), "H2": _ok(g["H2"]), "H3": _ok(g["H3"]), "H3c（同時ピーク）": _ok(g["H3c"]) if "H3c" in g else "", "H4": _ok(g["H4"]), "H5": _ok(g["H5"]), "H6": _ok(g["H6"]),
                     "H7": _ok(g["H7"]), "H8": _ok(g["H8"]), "洗濯ケース": sc["sel"],
                     "推奨（本判定）": 1 if sc["dec"]["case"] == k else "", "参考推奨（同時ピーク）": 1 if sc["dec_ref"]["case"] == k else ""})
    out["v77_cases.csv"] = (cols, rows)
    # diff
    cols = ["ケース", "指標", "v7.6", "v7.7", "差"]
    rows = []
    for k in CASE_KEYS:
        m6, m7 = metrics(R6[k]), metrics(R[k])
        for (n, a), (_, b) in zip(m6, m7):
            num = isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool)
            rows.append({"ケース": k, "指標": n, "v7.6": a, "v7.7": b, "差": _r(b - a, 2) if num else ""})
    out["v77_diff.csv"] = (cols, rows)
    # zones
    cols = ["ケース", "ゾーン", "暖房W v7.6", "暖房W v7.7", "冷房W v7.6", "冷房W v7.7", "室内機 v7.6", "室内機 v7.7", "要求kW v7.6", "要求kW v7.7", "運転 h/日 v7.6", "運転 h/日 v7.7"]
    rows = []
    for k in CASE_KEYS:
        if R[k]["base"] != "B":
            continue
        z6 = {z["zone"]: z for z in R6[k]["zl"]}
        for z in R[k]["zl"]:
            if not z["is_zone"]:
                continue
            a = z6[z["zone"]]
            u = lambda x: "" if x["unit_kw_cool"] is None else f"{x['unit_kw_cool']:g}kW×{x['n_units']}"
            rows.append({"ケース": k, "ゾーン": z["zone"], "暖房W v7.6": _r(a["heat_W"], 0), "暖房W v7.7": _r(z["heat_W"], 0), "冷房W v7.6": _r(a["cool_W"], 0), "冷房W v7.7": _r(z["cool_W"], 0),
                         "室内機 v7.6": u(a), "室内機 v7.7": u(z), "要求kW v7.6": _r(a["req_kW"], 2), "要求kW v7.7": _r(z["req_kW"], 2),
                         "運転 h/日 v7.6": _r(R6[k]["zone_hours"].get(z["zone"], 0.0), 2), "運転 h/日 v7.7": _r(R[k]["zone_hours"].get(z["zone"], 0.0), 2)})
    out["v77_zones.csv"] = (cols, rows)
    # temps
    cols = ["ケース", "室", "判定対象", "冬 v7.6 ℃", "冬 v7.7 ℃", "冬の対策（v7.7）", "冬の不足 kW", "夏 v7.6 ℃", "夏 v7.7 ℃", "夏の対策（v7.7）", "夏の不足 kW"]
    rows = []
    for k in CASE_KEYS:
        r = R[k]
        if r["base"] != "B":
            continue
        wm = {m["id"]: m for m in r["winter_measures"]}
        sm = {m["id"]: m for m in r["summer_measures"]}
        for nid in r["temps_w"]:
            a = wm.get(nid)
            b = sm.get(nid)
            rows.append({"ケース": k, "室": nid, "判定対象": "対象" if r["scope"][nid] else "対象外", "冬 v7.6 ℃": _r(R6[k]["temps_w"][nid], 1), "冬 v7.7 ℃": _r(r["temps_w"][nid], 1),
                         "冬の対策（v7.7）": a["measure"] if a else "", "冬の不足 kW": _r(a["need_kw"], 3) if a else "", "夏 v7.6 ℃": _r(R6[k]["temps_s"][nid], 1), "夏 v7.7 ℃": _r(r["temps_s"][nid], 1),
                         "夏の対策（v7.7）": b["measure"] if b else "", "夏の不足 kW": _r(b["need_kw"], 3) if b else ""})
    out["v77_temps.csv"] = (cols, rows)
    # laundry (季節別)
    lc = sc["lcmp"]
    cols = ["洗濯ケース", "季節", "日数/年（洗濯日）", "外気 ℃", "T_L ℃", "T_run ℃", "運転中の判定", "x_house g/kg", "q_L m3/h", "g_hang kg/h", "混入率", "e_ex kg/h", "除湿機 kg/h", "除湿機 L/洗濯日", "18L/日以下", "除湿機なしの RH %",
            "除湿機 kWh/年", "ΔT_dh K", "d_heat kWh", "d_cool kWh", "d_hum kWh", "d_dehum kWh"]
    rows = []
    for k, e in lc["evs"].items():
        for s in SEASONS:
            x = e["am"]["rooms"][s]
            rows.append({"洗濯ケース": k, "季節": {"winter": "冬", "mid": "中間", "summer": "夏"}[s], "日数/年（洗濯日）": _r(x["days"], 1), "外気 ℃": _r(x["t_out"], 1), "T_L ℃": _r(x["T_L"], 2), "T_run ℃": _r(x["T_run"], 2),
                         "運転中の判定": x["flag"], "x_house g/kg": _r(x["x_house"], 2), "q_L m3/h": _r(x["q_L"], 1), "g_hang kg/h": _r(x["g_hang"], 3), "混入率": x["mix"], "e_ex kg/h": _r(x["e_ex"], 3),
                         "除湿機 kg/h": _r(x["d"], 3), "除湿機 L/洗濯日": _r(x["L_day"], 2), "18L/日以下": _ok(x["ok"]), "除湿機なしの RH %": _r(x["rh_noDH"], 1), "除湿機 kWh/年": _r(x["kwh_dh"], 1),
                         "ΔT_dh K": _r(x["dT_dh"], 2),
                         "d_heat kWh": _r(e["hv"]["d_heat_kwh"], 1) if s == "winter" else "", "d_cool kWh": _r(e["hv"]["d_cool_kwh"], 1) if s == "summer" else "",
                         "d_hum kWh": _r(e["hv"]["d_hum_kwh"], 1) if s == "winter" else "", "d_dehum kWh": _r(e["hv"]["d_dehum_kwh"], 1) if s == "summer" else ""})
    out["v77_laundry.csv"] = (cols, rows)
    # laundry cases
    cols = ["洗濯ケース", "機器", "台数", "E_day kWh/日", "乾燥機 kg/洗濯日", "乾燥機の回数", "乾燥機の運転 h", "室内干し kg/洗濯日", "物干しの確認", "定格 kW", "回路", "新設貫通", "F1 配置", "F2 回路", "F3 排気", "初期 万円",
            "更新 万円（10・20 年）", "維持 万円/年", "電気代差（L1 比）万円/年", "空調 kWh 差（空調への影響）", "30 年費用 万円", "L1 との差 万円", "採否"]
    rows = []
    dec = lc["decision"]
    for k in ("L0", "L1", "L2a", "L2b"):
        e = lc["evs"][k]
        c = dec["rows"][k]
        am = e["am"]
        mm = p["machines"]
        lcase = p["laundry_cases"][k]
        qty = "洗濯乾燥機 2" if lcase["machines"] == "rwd" else "洗濯機 1＋乾燥機 1"
        circ = mm["rwd"]["circuit"] if lcase["machines"] == "rwd" else mm[lcase["machines"]]["circuit"]
        pen = e["pen"]
        sel = "採用" if k == dec["case"] else ("比較のみ" if k in ("L0", "L1") else "不採用")
        rows.append({"洗濯ケース": k, "機器": lcase["label"], "台数": qty, "E_day kWh/日": _r(am["E_day"], 3), "乾燥機 kg/洗濯日": _r(am["kg_dry"], 1), "乾燥機の回数": am["n_load"], "乾燥機の運転 h": _r(am["t_run"], 1),
                     "室内干し kg/洗濯日": _r(am["kg_hang"], 1), "物干しの確認": am["hang_check"] if am["kg_hang"] > 0 else "室内干しなし", "定格 kW": am["kw"], "回路": circ, "新設貫通": pen,
                     "F1 配置": _ok(c["F1"]), "F2 回路": _ok(c["F2"]), "F3 排気": _ok(c["F3"]), "初期 万円": _r(c["initial"], 1), "更新 万円（10・20 年）": _r(c["repl"], 1), "維持 万円/年": _r(c["maint_year"], 2),
                     "電気代差（L1 比）万円/年": _r(c["d_life_man"], 3), "空調 kWh 差（空調への影響）": _r(e["hv"]["total_kwh"], 1), "30 年費用 万円": _r(c["total30"], 1),
                     "L1 との差 万円": _r(c["total30"] - dec["rows"]["L1"]["total30"], 1), "採否": sel})
    rows.append({"洗濯ケース": "gas", "機器": p["laundry_cases"]["gas"]["label"], "採否": "不可（ガスなし）", "物干しの確認": p["laundry_cases"]["gas"]["reason"]})
    out["v77_laundry_cases.csv"] = (cols, rows)
    # life
    out["v77_life.csv"] = (*_life_table(D),)
    # sensitivity
    cols = ["ID", "ラベル", "S1 30年", "S2 30年", "S3 30年", "S1 不合格", "S2 不合格", "S3 不合格", "推奨（本判定）", "参考推奨", "洗濯の採否", "L2a 30年 万円", "L2b 30年 万円", "S2 機械室の対策", "S2 必要還気 m3/h", "S2 補助 kWh", "S2 加湿 kWh", "S2 デシカ台数"]
    rows = []
    for s in D["sens"]:
        rows.append({"ID": s["id"], "ラベル": s["label"], "S1 30年": _r(s["t30"]["S1"], 1), "S2 30年": _r(s["t30"]["S2"], 1), "S3 30年": _r(s["t30"]["S3"], 1), "S1 不合格": s["gates"]["S1"] or "なし",
                     "S2 不合格": s["gates"]["S2"] or "なし", "S3 不合格": s["gates"]["S3"] or "なし", "推奨（本判定）": s["dec"] or "なし", "参考推奨": s["dec_ref"] or "なし", "洗濯の採否": s["sel"],
                     "L2a 30年 万円": _r(s["laundry_rows"].get("L2a", 0), 1), "L2b 30年 万円": _r(s["laundry_rows"].get("L2b", 0), 1), "S2 機械室の対策": "AC-M" if s["s2_mech"] == "ac" else "ガラリ",
                     "S2 必要還気 m3/h": _r(s["s2_mech_q"], 1), "S2 補助 kWh": _r(s["s2_aux"], 0), "S2 加湿 kWh": _r(s["s2_hum"], 0), "S2 デシカ台数": s["n_desica"]})
    out["v77_sensitivity.csv"] = (cols, rows)
    return out


def _life_table(D) -> tuple:
    sc = D["c"]
    cols = ["行", "年間需要 kWh", "買電 kWh", "抑制 kWh", "暖房", "冷房", "加湿", "換気", "照明", "家電", "ジム", "シアター", "給湯", "ネット", "待機", "年額 円", "(D−ライフライン)÷13 円/月"]
    d0 = D["d0"]

    def row(name, x, items=True):
        it = x.get("items") or {}
        r = {"行": name, "年間需要 kWh": _r(x["demand"], 0), "買電 kWh": _r(x["grid"], 0), "抑制 kWh": _r(x["curtail"], 0), "年額 円": _r(x["yen"], 0), "(D−ライフライン)÷13 円/月": _r(LS.per13_yen(d0, x["yen"]), 0)}
        if it:
            for c, k in (("暖房", "heat"), ("冷房", "cool"), ("加湿", "hum"), ("換気", "vent"), ("照明", "light"), ("家電", "appliance"), ("ジム", "gym"), ("シアター", "theater"), ("給湯", "hot_water"),
                         ("ネット", "network"), ("待機", "standby")):
                r[c] = _r(it[k], 0)
        return r
    rec = sc["dec"]["case"]
    rows = [row("S66（v7.6 条件・v7.6 スケジュール）", D["v76_life"]), row("S66'（新スケジュール・洗濯 " + sc["sel"] + "・除湿機・空調は S66 のまま）", sc["life"]["sp"]),
            row(f"S66'＋推奨 {rec}（v7.7 の空調）", sc["life"]["sp_rec"]) if rec else {"行": "S66'＋推奨（推奨なし）"},
            row(f"S66＋v7.6 推奨 {D['v76_dec']['case']}（参考）", D["v76_life_rec"])]
    return cols, rows


def write_csvs(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    for fn, (cols, rows) in csv_tables().items():
        with open(d / fn, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", restval="")
            w.writeheader()
            w.writerows(rows)


# ------------------------------------------------------------------ グラフ（凡例なし・ラベル直付け）
def _plt():
    return V._plt()


def _finish(fig, ax_list, path: Path):
    for ax in ax_list:
        assert ax.get_legend() is None
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    import matplotlib.pyplot as plt
    plt.close(fig)


def graph_compare(path: Path):
    plt, G = _plt()
    D = collect()
    sc = D["c"]
    R, R6 = sc["rows"], D["v76"]
    ks = list(CASE_KEYS)
    fig, ax = plt.subplots(figsize=(12, 7.2), facecolor="white")
    G._style(ax, grid="x")
    mx = max(max(R[k]["total30"], R6[k]["total30"]) for k in ks)
    rec, rec6 = sc["dec"]["case"], D["v76_dec"]["case"]
    ylab = []
    for i, k in enumerate(ks):
        y0 = (len(ks) - 1 - i) * 1.0
        for off, rows, tag, col, recc in ((0.19, R6, "v7.6", "#b5b5b5", rec6), (-0.19, R, "v7.7", "#257de0", rec)):
            r = rows[k]
            bad = [g for g, v in r["gates"].items() if not v and g != "H3c"] if k in ("S0", "S0o", "S1", "S2", "S3", "A0") else []
            if k in ("S0", "S0o", "A0"):
                bad = [g for g in bad if g not in ("H3",)] if k == "A0" and False else bad
            ax.barh(y0 + off, r["total30"], height=0.34, color=col, hatch="///" if bad else None, edgecolor="white" if bad else col, lw=0.0)
            t = f"{r['total30']:,.0f} 万円"
            if bad:
                t += "  " + "・".join("×" + b for b in bad)
            if recc == k:
                t += "  推奨"
            ax.text(r["total30"] + mx * 0.01, y0 + off, t, va="center", fontsize=9.5, color=G.INK)
            ax.text(-mx * 0.012, y0 + off, tag, va="center", ha="right", fontsize=9, color=G.MUTED)
        ylab.append(f"{k}  {R[k]['label'][:14]}")
    ax.set_yticks([(len(ks) - 1 - i) * 1.0 for i in range(len(ks))])
    ax.set_yticklabels(ylab)
    ax.tick_params(axis="y", pad=34)
    ax.set_xlim(0, mx * 1.42)
    ax.set_xlabel("30 年総費用 万円（空調のみ・ランドリー機器は別。finance 未反映・仮定 ±30%・メーカー見積なし）")
    ax.set_title("v7.6 から v7.7（冬19℃・夏25.5℃・暮らし方の変更）へ: ケース別 30 年総費用", loc="left", color=G.INK)
    ax.text(0.99, 0.02, "斜線の棒＝必須条件の不合格（×の後ろは条件名）", transform=ax.transAxes, ha="right", fontsize=8.5, color=G.MUTED)
    _finish(fig, [ax], path)


def graph_energy(path: Path):
    plt, G = _plt()
    D = collect()
    sc = D["c"]
    rec = sc["dec"]["case"] or "S2"
    a, b = D["v76"][rec]["kwh"], sc["rows"][rec]["kwh"]
    items = [("heat", "暖房"), ("cool", "冷房"), ("hum", "加湿"), ("dehum", "除湿"), ("fan", "送風"), ("aux", "補助（非空調室の暖冷房・機械室）")]
    fig, ax = plt.subplots(figsize=(12, 6), facecolor="white")
    G._style(ax, grid="x")
    mx = max(max(a[k], b[k]) for k, _ in items)
    for i, (k, lab) in enumerate(items):
        y = len(items) - 1 - i
        ax.barh(y + 0.19, a[k], height=0.34, color="#b5b5b5")
        ax.barh(y - 0.19, b[k], height=0.34, color="#257de0")
        ax.text(a[k] + mx * 0.01, y + 0.19, f"{a[k]:,.0f}", va="center", fontsize=9, color=G.MUTED)
        ax.text(b[k] + mx * 0.01, y - 0.19, f"{b[k]:,.0f}", va="center", fontsize=9, color=G.INK)
        ax.text(mx * 1.28, y, f"{b[k] - a[k]:+,.0f} kWh", va="center", ha="right", fontsize=10, color="#d73027" if b[k] > a[k] else "#2a8a4a")
        ax.text(-mx * 0.01, y + 0.19, "v7.6", va="center", ha="right", fontsize=8.5, color=G.MUTED)
        ax.text(-mx * 0.01, y - 0.19, "v7.7", va="center", ha="right", fontsize=8.5, color=G.MUTED)
    ax.set_yticks(range(len(items)))
    ax.set_yticklabels([lab for _, lab in items][::-1])
    ax.tick_params(axis="y", pad=26)
    ax.set_xlim(0, mx * 1.3)
    ax.set_xlabel(f"年間電力量 kWh（{rec}・空調のみ）。右端は v7.7−v7.6")
    ax.set_title(f"推奨 {rec} の年間電力量: v7.6 と v7.7（合計 {a['total']:,.0f}→{b['total']:,.0f} kWh）", loc="left", color=G.INK)
    _finish(fig, [ax], path)


def graph_temps(path: Path):
    plt, G = _plt()
    D = collect()
    sc = D["c"]
    rec = sc["dec"]["case"] or "S2"
    r7, r6 = sc["rows"][rec], D["v76"][rec]
    rooms = [nid for nid, ok in r7["scope"].items() if ok]
    rooms.sort(key=lambda n: r7["temps_w"][n])
    p = sc["p"]
    fig, axs = plt.subplots(1, 2, figsize=(12.5, 7), facecolor="white", sharey=True)
    for ax, key, lo, hi, ttl in ((axs[0], "temps_w", 18.0, None, "冬（外気 −4℃・定常）"), (axs[1], "temps_s", None, 27.0, "夏（外気 34℃・設計ピーク）")):
        G._style(ax, grid="x")
        for i, rm in enumerate(rooms):
            y = len(rooms) - 1 - i
            a, b = r6[key][rm], r7[key][rm]
            ax.plot([a], [y], "o", mfc="white", mec="#777777", ms=6.5)
            ax.plot([b], [y], "o", color="#257de0", ms=6.5)
            ax.plot([a, b], [y, y], "-", color="#cccccc", lw=0.8, zorder=0)
        ref = lo if lo is not None else hi
        ax.axvline(ref, color=G.INK, ls="--", lw=1)
        ax.text(ref, len(rooms) - 0.2, f"{'下限' if lo is not None else '上限'} {ref:g}℃", fontsize=9, color=G.INK, ha="left" if lo is not None else "right")
        ax.set_title(ttl, loc="left", color=G.INK, fontsize=11)
        ax.set_xlabel("推定温度 ℃（白抜き＝v7.6、塗り＝v7.7。補助の対策前）")
    axs[0].set_yticks(range(len(rooms)))
    axs[0].set_yticklabels(rooms[::-1], fontsize=9)
    axs[0].set_ylim(-0.8, len(rooms) - 0.2 + 0.8)
    fig.suptitle(f"{rec}（B 系）の非空調室（判定対象）の温度: 冬は 18℃、夏は 27℃ が基準", x=0.01, ha="left", color=G.INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    for ax in axs:
        assert ax.get_legend() is None
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def _bands(ev):
    return [(float(s), float(e)) for _, s, e in ev] if ev and len(ev[0]) == 3 else [(float(s), float(e)) for s, e in ev]


def graph_schedule(path: Path):
    plt, G = _plt()
    D = collect()
    sc = D["c"]
    S6, S7 = sc["sched"]["v76"], sc["sched"]["v77"]
    am = sc["laundry_sel_detail"]
    L = sc["p"]["laundry"]
    ws, we = L["t_wash"]
    ds = L["dryer_start"]
    rows = [("ジム 平日", _bands(S6["gym_events"]["weekday"]), _bands(S7["gym_events"]["weekday"])),
            ("ジム 休日", _bands(S6["gym_events"]["holiday"]), _bands(S7["gym_events"]["holiday"])),
            ("シアター 平日", _bands(S6["theater_events"]["weekday"]), _bands(S7["theater_events"]["weekday"])),
            ("シアター 休日", _bands(S6["theater_events"]["holiday"]), _bands(S7["theater_events"]["holiday"])),
            ("シアター 来客", [(S6["guest"][1], S6["guest"][2])], [(S7["guest"][1], S7["guest"][2])]),
            ("洗濯（洗い）", [(10.0, 13.0)], [(ws, we)]),
            ("乾燥機", [], [(ds, ds + am["t_run"])]),
            ("室内干し", [], [tuple(L["t_hang"])]),
            ("除湿機（室内干し）", [], [tuple(L["t_hang"])])]
    fig, ax = plt.subplots(figsize=(12.5, 6.4), facecolor="white")
    G._style(ax, grid="x")
    for lo, hi, col, a in ((10, 18, "#dde9f7", 1.0),):
        ax.axvspan(lo, hi, color=col, zorder=0)
    ax.text(14, len(rows) - 0.35, "シアター 10〜18 時の枠", ha="center", fontsize=9, color="#257de0")
    ax.axvspan(6, 12, ymin=0.0, ymax=0.0)
    for i, (nm, b6, b7) in enumerate(rows):
        y = len(rows) - 1 - i
        for off, bands, col in ((0.2, b6, "#b5b5b5"), (-0.2, b7, "#257de0")):
            for s, e in bands:
                ax.barh(y + off, e - s, left=s, height=0.34, color=col)
                ax.text((s + e) / 2, y + off, f"{int(s)}:{int(round((s % 1) * 60)):02d}-{int(e)}:{int(round((e % 1) * 60)):02d}", ha="center", va="center", fontsize=7.5,
                        color="white" if (e - s) >= 1.2 else G.INK)
        if not b6:
            ax.text(0.2, y + 0.2, "（v7.6 は無し）", fontsize=7.5, color=G.MUTED, va="center")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows][::-1])
    ax.set_xlim(0, 24)
    ax.set_xticks(range(0, 25, 2))
    ax.set_ylim(-0.7, len(rows) - 0.1)
    ax.set_xlabel("時刻（h）。各行の上段（灰）＝v7.6、下段（青）＝v7.7。ジム午前は 6〜12 時")
    ax.set_title("運転・使用の時間帯（v7.6 → v7.7）", loc="left", color=G.INK)
    _finish(fig, [ax], path)


def graph_laundry(path: Path):
    plt, G = _plt()
    D = collect()
    sc = D["c"]
    lc = sc["lcmp"]
    ks = ["L1", "L2a", "L2b"]
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(13, 6.2), facecolor="white", gridspec_kw=dict(width_ratios=[1.15, 1]))
    G._style(ax, grid="x")
    G._style(ax2, grid="x")
    groups = [("洗濯・乾燥の電力", lambda e: e["am"]["E_day"] * 365.0, "#6f9fd8"), ("除湿機（室内干し）", lambda e: e["am"]["kwh_dh"], "#e0a030"), ("空調への影響（負＝削減）", lambda e: e["hv"]["total_kwh"], "#2a8a4a")]
    allv = [g[1](lc["evs"][k]) for g in groups for k in ks]
    mx = max(abs(v) for v in allv)
    ys = []
    yy = 1.6
    for gi, (gn, fn, col) in enumerate(groups):
        ax.text(-mx * 0.34, yy - 0.95, gn, ha="left", va="center", fontsize=9.5, color=col)
        for ki, k in enumerate(ks):
            v = fn(lc["evs"][k])
            ax.barh(yy, v, height=0.7, color=col)
            ax.text(v + (mx * 0.012 if v >= 0 else -mx * 0.012), yy, f"{v:,.0f} kWh", va="center", ha="left" if v >= 0 else "right", fontsize=9, color=G.INK)
            ys.append((yy, f"{k}"))
            yy += 1.0
        yy += 1.0
    ax.set_yticks([y for y, _ in ys])
    ax.set_yticklabels([n for _, n in ys], fontsize=9)
    ax.set_ylim(yy - 0.4, 0.0)
    ax.set_xlim(-mx * 0.35, mx * 1.35)
    ax.axvline(0, color=G.INK, lw=0.8)
    ax.set_xlabel("年 kWh（L1＝洗濯乾燥機×2・L2a＝洗濯機＋HP 乾燥機・L2b＝洗濯機＋ヒーター乾燥機）")
    ax.set_title("洗濯機器の年間電力量", loc="left", color=G.INK, fontsize=11)
    t = sc["p"]["conditions"]["winter"]["t_min"], sc["p"]["conditions"]["summer"]["t_max"]
    for ki, k in enumerate(ks):
        x = lc["evs"][k]["am"]["rooms"]
        for si, (s, lab) in enumerate((("winter", "冬"), ("summer", "夏"))):
            y = ki * 2.4 + si * 1.0
            ax2.plot([x[s]["T_L"]], [y], "o", mfc="white", mec="#666666", ms=7)
            ax2.plot([x[s]["T_run"]], [y], "o", color="#d73027", ms=7)
            ax2.plot([x[s]["T_L"], x[s]["T_run"]], [y, y], "-", color="#cccccc", lw=0.8, zorder=0)
            ax2.text(max(x[s]["T_L"], x[s]["T_run"]) + 0.25, y, f"{lab} {x[s]['T_L']:.1f}→{x[s]['T_run']:.1f}℃", va="center", fontsize=8.5, color=G.INK)
    ax2.set_yticks([ki * 2.4 + 0.5 for ki in range(3)])
    ax2.set_yticklabels(ks)
    ax2.invert_yaxis()
    ax2.axvline(t[0], color=G.INK, ls="--", lw=1)
    ax2.axvline(t[1], color=G.INK, ls="--", lw=1)
    ax2.text(t[0], -0.9, f"冬の下限 {t[0]:g}℃", fontsize=8.5, ha="center", color=G.INK)
    ax2.text(t[1], -0.9, f"夏の上限 {t[1]:g}℃", fontsize=8.5, ha="center", color=G.INK)
    ax2.set_xlim(15, 31)
    ax2.set_ylim(7.0, -1.4)
    ax2.set_xlabel("ランドリーの室温 ℃（白抜き＝基準、赤＝乾燥機の運転中の上限）")
    ax2.set_title("ランドリーの室温", loc="left", color=G.INK, fontsize=11)
    _finish(fig, [ax, ax2], path)


def write_graphs(docs: Path):
    graph_compare(docs / "hvac_v77_compare.png")
    graph_energy(docs / "hvac_v77_energy.png")
    graph_temps(docs / "hvac_v77_temps.png")
    graph_schedule(docs / "hvac_v77_schedule.png")
    graph_laundry(docs / "hvac_v77_laundry.png")


# ------------------------------------------------------------------ 文書
def _tbl(head, rows):
    L = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    for r in rows:
        L.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(L)


ASSUMPTIONS = [
    ("A1", "冬の「基本 19℃」＝ゾーン設定温度・設計室温。「最も寒い場所 18℃」＝人が使う非空調室の最低（WHO 2018 の寒い季節 18℃ の読み方）"),
    ("A2", "夏の「基本 25.5℃」＝設定温度。「最も暑い場所 27℃」＝人が使う非空調室の最高（設計ピーク・定常）"),
    ("A3", "ルール運転で止めているゾーンは在室しないので判定外"),
    ("A4", "湿度の設計点: 冬は下限 45%、夏は上限 55%。夏の 40% は過除湿の下限で、RH(27℃, x_sum) ≧ 40% だけ確認"),
    ("A5", "判定対象から 収納・PS・DS・機械室 を外す（収納ラックも外れる）"),
    ("A6", "H7 の対策は隣接ゾーンの冷房余裕（≦0.5kW）・専用機器なし"),
    ("A7", "機械室の夏の周囲温度＝夏の基本＋1.0＝26.5℃"),
    ("A8", "ジム午前＝6〜12 時。大人 B の平日を 17:00 → 9:00〜9:45 に移す"),
    ("A9", "シアターの 1 日の使用時間は v7.6 と同じ（平日 2h・休日 3.5h・来客 +2h）で時間帯だけ 10〜18 時へ"),
    ("A10", "洗濯量 10kg/日のまま、2 日に 1 回 20kg。代表日は 2 日平均"),
    ("A11", "乾燥機の割合 0.25（5kg×1 回/洗濯日）。残り 15kg は室内干し、含水 0.5kg/kg、8h"),
    ("A12", "室内干しの水分の居住域への混入: 冬 0.3（扉を開ける）、中間・夏 0（扉を閉めて除湿機）。除湿機 0.5kWh/L、RH 65% を上限"),
    ("A13", "ランドリーの熱・補給外気の空調ゾーンへの結合 0.3"),
    ("A14", "乾燥機は電気式（ガス不可）。HP: 5kg・2.5h・0.15kWh/kg・熱は全量室内・排気なし。ヒーター: 5kg・1.0h・0.55kWh/kg・3.0kW・200V 30A・排気 150m³/h（外気の連動給気）・筐体損失 10%"),
    ("A15", "機器費（据付込み）: R-WD 30/台・洗濯機 15・HP 乾燥機 25・ヒーター乾燥機 15＋付帯 8＋RC 貫通 4×2。寿命 10 年・同額更新。ダクト清掃 0.5/年"),
    ("A16", "LS の洗濯乾燥の電力は既存値に「ケースの絶対値 ÷ L0 の絶対値」の比を掛ける"),
    ("A17", "季節: 冬 150 日（12〜3 月平均 5.4℃）、夏 110 日（6〜9 月 24.0℃）、中間 105 日（22℃・50%）"),
    ("A18", "費用・効率・換気・停電（t_set 18℃）・盤の仮定は v7.5/v7.6 のまま。±30%・メーカー見積なし"),
]

UNCONFIRMED = [
    ("U1", "本番の要件 `requirements.indoor`（冬 20〜21℃・RH55〜60%）を v7.7 の条件に置き換えるか", "他章（ライフライン・性能・BEI）の再計算", "施主確認後に別版"),
    ("U2", "WHO 基準の解釈（18℃ を「人が使う室の最低」とするか、「在室時間の居室」だけか）", "H4・補助暖房・30 年", "施主"),
    ("U3", "室内干し 15kg/回 を物干しパイプ R-HP 2 本（予備の想定 5kg）で干せるか", "物干しの追加・浴室乾燥の併用", "施主・現物"),
    ("U4", "乾燥機の割合（0.25）・保水性の高い衣類の量", "電力・湿気", "施主の実測"),
    ("U5", "乾燥の電力（LS の既存値 0.8kWh/日は実機より低い）・機種の電力量", "暮らしの差・採否", "メーカー"),
    ("U6", "電気式の「乾太くん級」（5kg・約 1h）の機種の有無・200V の仕様・排気量", "L2b", "メーカー"),
    ("U7", "西壁 RC の貫通 2 か所（AW-14 の下・端部）の可否・補強", "L2b", "構造"),
    ("U8", "洗濯機の給水・コンセント PD1-06 の位置の移設", "配置", "設備"),
    ("U9", "ジム午前の具体の時刻（大人 B 9:00〜9:45）・AP 停止規則 R4 の見直し", "小", "施主"),
    ("U10", "シアターの時間帯の割付（平日 14〜16 時、休日 10〜11・13:30〜16 時、来客 16〜18 時）", "小", "施主"),
    ("U11", "室内干しの湿気の行き先（混入率・扉の開閉の運用）", "加湿・除湿機", "実測"),
    ("U12", "機械室の周囲温度（26.0 か 26.5）と AC-M の要否", "B 系の 30 年", "実測・空調設計"),
    ("U13", "v7.5/v7.6 の未確認（U1〜U14・V1〜V10）は未解決のまま", "全体", "各章"),
]


def _rows_n(R, ks=CASE_KEYS):
    return [R[k] for k in ks]


def _case_tbl(R, dec, with_h=True):
    head = ["ケース", "室内機", "デシカ", "機器", "初期 万円", "維持 万円/年", "年 kWh", "電気代差 円/年", "30 年 万円", "必須条件の不合格", "停電 曇天 台"]
    rows = []
    for k in CASE_KEYS:
        r = R[k]
        rows.append([k + ("（推奨）" if dec["case"] == k else ""), r["n_units"], r["n_desica"], r["n_equip"], _f(r["initial"], 1), _f(r["maint"], 2), _f(r["kwh"]["total"]), _f(r["d_yen"]),
                     _f(r["total30"], 1), _fails(r["gates"]) or "なし", r["outage"]["cloudy"]])
    return _tbl(head, rows)


def _sel_rec(D):
    sc = D["c"]
    rec = sc["dec"]["case"]
    return rec, (sc["rows"][rec] if rec else None)


def _conclusion_lines(D) -> list:
    sc = D["c"]
    R, R6 = sc["rows"], D["v76"]
    rec, rr = _sel_rec(D)
    rec6 = D["v76_dec"]["case"]
    L = []
    if rec:
        r6 = R6[rec]
        L.append(f"**推奨は {rec}**（{sc['dec']['reason'][-1]}）: 室内機 {rr['n_units']} 台＋デシカ {rr['n_desica']} 台、初期 {rr['initial']:,.0f} 万円、年間電力 {rr['kwh']['total']:,.0f}kWh、"
                 f"30 年総費用 {rr['total30']:,.0f} 万円。v7.6 の推奨は {rec6}（初期 {R6[rec6]['initial']:,.0f} 万円・{R6[rec6]['kwh']['total']:,.0f}kWh・30 年 {R6[rec6]['total30']:,.0f} 万円）で、"
                 f"推奨ケース{'は変わらない' if rec == rec6 else '（' + rec6 + '→' + rec + '）が変わった'}。{rec} の v7.6→v7.7 の差は 初期 {rr['initial'] - r6['initial']:+,.0f} 万円・年 {rr['kwh']['total'] - r6['kwh']['total']:+,.0f}kWh・30 年 {rr['total30'] - r6['total30']:+,.0f} 万円。")
    else:
        L.append("**推奨は なし**（必須条件をすべて満たす案がない）。")
    L.append(f"参考判定（A の容量判定を同時ピークで行う）の推奨は {sc['dec_ref']['case'] or 'なし'}（S3: 30 年 {R['S3']['total30']:,.0f} 万円・機器 {R['S3']['n_equip']} 台）。シアターの遮音は{SOUND_NOTE}。")
    v = sc["ref40"]
    L.append(f"加湿は n_hum {R['S2']['vent']['n_hum']} 台 ≦ デシカ {R['S2']['n_desica']} 台で設計 RH {R['S2']['vent']['rh_winter_design']:.1f}% を満たす（v7.6 は n_hum {D['v76']['S2']['vent']['n_hum']}・{D['v76']['S2']['vent']['rh_winter_design']:.1f}%）。"
             f"除湿は設計 RH 55% で必要 {R['S2']['vent']['dehum_need']:.2f}kg/h ≦ 能力 {R['S2']['vent']['dehum_cap']:.2f}（デシカ {R['S2']['n_desica']} 台）。夏 40% 設計の参考ではデシカ {v['n_desica']} 台・機械室配置 H1 {_ok(v['H1'])}。")
    tw, ts = rr["t_min_scope"], rr["t_max_scope"]
    L.append(f"非空調室（判定対象）の最低は {tw:.1f}℃（{rr['t_min_scope_room']}、対策前）、最高は {ts:.1f}℃（{rr['t_max_scope_room']}、対策前）。対策後は冬 {rr['t_min_after']:.1f}℃ 以上・夏 27℃ 以下（補助 {rr['kwh']['aux']:,.0f}kWh/年）。")
    d = sc["lcmp"]["decision"]
    L.append(f"ランドリー機器は **{d['case']}（{sc['p']['laundry_cases'][d['case']]['label']}）を採用**（{d['reason'][-1]}）。")
    return L


def _lau_tbl(sc):
    lc = sc["lcmp"]
    dec = lc["decision"]
    rows = []
    for k in ("L0", "L1", "L2a", "L2b"):
        e, c = lc["evs"][k], dec["rows"][k]
        rows.append([k, sc["p"]["laundry_cases"][k]["label"], f"{e['am']['E_day']:.3f}", f"{e['am']['n_load']}回×{e['am']['t_run'] / max(e['am']['n_load'], 1):.1f}h", e["am"]["kw"],
                     f"{_ok(c['F1'])}{_ok(c['F2'])}{_ok(c['F3'])}", _f(c["initial"], 1), _f(c["repl"], 1), _f(c["maint_year"] * 30, 1), _sgn(c["elec_year"] * 30, 1), _f(c["total30"], 1),
                     _sgn(c["total30"] - dec["rows"]["L1"]["total30"], 1), "採用" if k == dec["case"] else ("比較のみ" if k in ("L0", "L1") else "不採用")])
    rows.append(["gas", sc["p"]["laundry_cases"]["gas"]["label"], "", "", "", "", "", "", "", "", "", "", "不可（ガスなし）: " + sc["p"]["laundry_cases"]["gas"]["reason"]])
    return _tbl(["キー", "機器", "E_day kWh/日", "乾燥の回数×時間", "定格 kW", "F1F2F3", "初期 万円", "更新 万円", "維持 30 年 万円", "電気代 30 年 万円（L1 比＋空調影響）", "30 年費用 万円", "L1 との差 万円", "採否"], rows)


def build_md() -> str:
    D = collect()
    sc = D["c"]
    p = sc["p"]
    R, R6 = sc["rows"], D["v76"]
    rec, rr = _sel_rec(D)
    lc, dec = sc["lcmp"], sc["lcmp"]["decision"]
    sel = sc["sel"]
    L = []
    A = L.append
    A("# v7.7 室内条件・暮らし方・ランドリー機器（洗濯機 1＋衣類乾燥機 1）での空調の再計算")
    A("")
    A("`python3 src/hvac_v77.py --write` で再生成（決定的）。**finance 未反映**（光熱・生活費 D・BEI への連動は報告のみ）。本番の間取り（v6.9）・家具・`requirements.indoor` は変えていない。"
      "3D・図面・CG・IFC は再生成していない（`dist/render/render_log.json` の `stale_note_v77`）。【仮定】±30%・メーカー見積なし。")
    A("")
    A("## 1. 指示と結論")
    A("")
    A("ユーザー依頼（原文）: 「冬の室温は19度を基本とし、最も寒い場所で18度を下限とする(WHO基準)、湿度は45%以上。夏の室温は25.5度を基本とし、最も暑い場所で27度を上限とする、湿度は40~55%の範囲内。"
      "洗濯の頻度は二日に1回で、バスタオルやデニムなどの保水性が高そうなものに限り乾燥機を使用します。ジムは午前中のみ利用します。シアターの利用可能時間は10時から18時までに絞ります。これで再計算をおこなってください」")
    A("")
    A("ユーザー追加指示（原文）: 「洗濯機は1台にして、あと乾太くんみたいな乾燥機を置くことにしましょう」")
    A("")
    for ln in _conclusion_lines(D):
        A("- " + ln)
    A("")
    A("## 2. 条件の読み方")
    A("")
    cols, rows = csv_tables()["v77_conditions.csv"]
    A(_tbl(cols, [[r[c] for c in cols] for r in rows]))
    A("")
    A(f"- 設計点: 冬は 19.0℃・RH45%（x＝{sc['ind']['x_win']:.2f}g/kg）、夏は 25.5℃・RH55%（x＝{sc['ind']['x_sum']:.2f}g/kg）。`PF.heat_load(h, ind=IND77)` で熱負荷・BEI を作り直す"
      f"（hum_kwh {D['v76_hl']['hum_kwh']:,.0f}→{sc['hl']['hum_kwh']:,.0f}、bei.heat_kwh_tb {D['v76_hl']['heat_kwh_tb']:,.0f}→{sc['hl']['heat_kwh_tb']:,.0f}、cool_kwh_tb {D['v76_hl']['cool_kwh_tb']:,.0f}→{sc['hl']['cool_kwh_tb']:,.0f}）。")
    A(f"- WHO の読み方: {p['conditions']['who_note']}【解釈】。判定対象は非空調室のうち 名前に {'・'.join(p['scope']['exclude'])} を含む室を除いた「人が使う室」（廊下・ホール・階段・玄関・式台・洗面・浴室・トイレ・ランドリー・前室）。全非空調室（v7.5 の範囲）は感度 K6。")
    A("- 夏の湿度 40〜55%: 除湿の設計点は上限 55%（必要最小の除湿量）。40% は過除湿の下限で、設計点にせず RH(27℃, x_sum) ≧ 40% を確認する（H8）。40% 設計の参考は 7 章。")
    A("- 設定温度で運転中のゾーンは 19℃/25.5℃。ルール運転で止めている時間の室は在室しないので最低・最高の判定外。")
    A(f"- 同一性モード（v7.6 条件・v7.6 スケジュール・L0）で 6 ケースが `H76.case_result` と一致（最大差 {D['ident']['max_abs']:.1e}、台数・停電・MC 回路は完全一致: {D['ident']['counts_exact']}）。")
    A("")
    A("## 3. スケジュールの変更")
    A("")
    S6, S7 = sc["sched"]["v76"], sc["sched"]["v77"]

    def wtxt(ws):
        return "・".join(f"{a:g}〜{b:g}" for a, b in ws)
    A(_tbl(["対象", "v7.6", "v7.7", "日 kWh（v7.6→v7.7）"],
           [["ジム 平日（照明窓）", wtxt(S6["gym_light"]["weekday"]), wtxt(S7["gym_light"]["weekday"]), f"{S6['gym_kwh']['weekday']:.2f}→{S7['gym_kwh']['weekday']:.2f}"],
            ["ジム 休日", wtxt(S6["gym_light"]["holiday"]), wtxt(S7["gym_light"]["holiday"]), f"{S6['gym_kwh']['holiday']:.2f}→{S7['gym_kwh']['holiday']:.2f}"],
            ["シアター 平日", wtxt(S6["theater_light"]["weekday"]), wtxt(S7["theater_light"]["weekday"]), f"{S6['theater_kwh']['weekday']:.2f}→{S7['theater_kwh']['weekday']:.2f}"],
            ["シアター 休日", wtxt(S6["theater_light"]["holiday"]), wtxt(S7["theater_light"]["holiday"]), f"{S6['theater_kwh']['holiday']:.2f}→{S7['theater_kwh']['holiday']:.2f}"],
            ["シアター 来客（+2h）", f"{S6['guest'][1]:g}〜{S6['guest'][2]:g}", f"{S7['guest'][1]:g}〜{S7['guest'][2]:g}", f"{S6['guest'][0]:.2f}→{S7['guest'][0]:.2f}"],
            ["洗濯", "毎日・10:00〜13:00（洗濯乾燥）", f"{p['laundry']['interval_days']} 日に 1 回（洗い {p['laundry']['t_wash'][0]:g}〜{p['laundry']['t_wash'][1]:g}・乾燥機 {p['laundry']['dryer_start']:g}〜・室内干し {p['laundry']['t_hang'][0]:g}〜{p['laundry']['t_hang'][1]:g}）", "別表（4 章）"]]))
    A("")
    A(f"- 窓の確認: ジムの全窓が 6〜12 時、シアターの全窓（照明・家電・来客）が 10〜18 時に入る（ジム {_ok(sc['sched_ok']['gym'])}・シアター {_ok(sc['sched_ok']['theater'])}）。日 kWh は不変。")
    zh6, zh7 = R6["S2"]["zone_hours"], R["S2"]["zone_hours"]
    A(f"- ゾーン運転時間（予冷 0.5h 込み、年加重 h/日、S2）: シアター {zh6['シアター']:.2f}→{zh7['シアター']:.2f}、ジム {zh6['ジム']:.2f}→{zh7['ジム']:.2f}。")
    A("- 来客時のシアター照明の窓は `LS.light_profile` に 22〜24 時が固定で入っているため、写しの関数（`_light_profile77`）で窓を引数化して差し替える（env の中だけ）。")
    A("- ジム後シャワー（回数不変）・AP の停止規則 R4 は変えていない（U9）。")
    A("")
    A("![運転・使用の時間帯](hvac_v77_schedule.png)")
    A("")
    A("## 4. ランドリー機器（洗濯機 1＋衣類乾燥機 1）")
    A("")
    A("### 4.1 ケース")
    A("")
    A(_tbl(["キー", "機器", "運用"],
           [["L0", p["laundry_cases"]["L0"]["label"], "v7.6 の再現・同一性モード"], ["L1", "洗濯乾燥機（R-WD, HP）×2（従来）", "v7.7 の運用（2 日に 1 回・乾燥機 0.25・残り室内干し）"],
            ["L2a", p["laundry_cases"]["L2a"]["label"] + "【仮定: 電気式】", "v7.7"], ["L2b", p["laundry_cases"]["L2b"]["label"] + "【仮定: 電気式】", "v7.7"],
            ["（参考）", "ガス式（乾太くん）", "**不可**（オール電化・ガス引込なし）。数値は出さない"]]))
    A("")
    A("「乾太くん」はガス式で、この家（オール電化）には置けない。電気式の (a) ヒートポンプ式（排気ダクトなし・低消費電力・室内に排熱とドレン）と (b) 電気ヒーター式（200V・高出力・排気ダクト要）を比べ、数値の規則（4.6）で選ぶ。")
    A("")
    A("### 4.2 機器の値（すべて【仮定】・メーカー未選定）")
    A("")
    M = p["machines"]
    A(_tbl(["値", "R-WD（L0/L1）", "洗濯機（L2a/L2b）", "L2a HP 乾燥機", "L2b ヒーター乾燥機"],
           [["台数", 2, 1, 1, 1], ["寸法 W×D×H mm", "×".join(str(x) for x in M["rwd"]["size"]), "×".join(str(x) for x in M["washer"]["size"]) + f"（防振架台込み H{M['washer']['size'][2] + M['washer']['base_h']}）",
                                  "×".join(str(x) for x in M["hp"]["size"]), "×".join(str(x) for x in M["heater"]["size"])],
            ["乾燥容量 kg/回", M["rwd"]["cap_kg"], "—", M["hp"]["cap_kg"], M["heater"]["cap_kg"]], ["乾燥 1 回の時間 h", M["rwd"]["t_cycle"], "—", M["hp"]["t_cycle"], M["heater"]["t_cycle"]],
            ["洗い kWh/kg", M["rwd"]["e_wash"], M["washer"]["e_wash"], "—", "—"], ["乾燥 kWh/kg", M["rwd"]["e_dry"], "—", M["hp"]["e_dry"], M["heater"]["e_dry"]],
            ["定格 kW", M["rwd"]["kw"], M["washer"]["kw"], M["hp"]["kw"], M["heater"]["kw"]], ["室内に出る熱（入力比）", M["rwd"]["heat_to_room"], 0, M["hp"]["heat_to_room"], M["heater"]["heat_to_room"]],
            ["排気 m³/h（運転中）", 0, 0, 0, M["heater"]["exhaust_m3h"]], ["電源・専用回路", M["rwd"]["circuit"], M["washer"]["circuit"], M["hp"]["circuit"], M["heater"]["circuit"]],
            ["新設 RC 貫通（西壁）", 0, 0, 0, M["heater"]["pen"]], ["機器費 万円（据付込み）", M["rwd"]["cost_man"], M["washer"]["cost_man"], M["hp"]["cost_man"], M["heater"]["cost_man"]],
            ["付帯 万円", 0, 0, 0, f"{M['heater']['extra_man']}＋RC 貫通 {ctx_pen_cost():g}×{M['heater']['pen']}"], ["寿命 年（更新は機器費と同額）", 10, 10, 10, 10], ["維持 万円/年", 0, 0, 0, M["heater"]["maint_man"]]]))
    A("")
    A("### 4.3 配置案（本番の間取り・家具は変えない。表と文のみ）")
    A("")
    for k in ("L2a", "L2b"):
        y = lc["evs"][k]["layout"]
        A(f"- **{k}**: 西壁（x100）に沿って南から 乾燥機 y{y['y_dryer'][0]:.0f}〜{y['y_dryer'][1]:.0f}・洗濯機 y{y['y_washer'][0]:.0f}〜{y['y_washer'][1]:.0f}（隙間 25mm・北端の余り {y['end_gap']:.0f}mm）。"
          f"W の和＋隙間 3×25＝{y['span']:.0f}mm ≦ 1,350（F1 {_ok(y['F1'])}）、前の通路 x{100 + max(M['washer']['size'][1], M[p['laundry_cases'][k]['machines']]['size'][1]):.0f}〜2,300＝{y['aisle']:.0f}mm ≧ 900、"
          f"高さ最大 {y['h_max']:.0f}mm ≦ AW-14 下端 FL+1,500−50＝{y['h_lim']:.0f}mm。洗濯機は洗濯機パン（CO-7: x460・y7900）にかかる位置（{_ok(y['drain_ok'])}）。")
    y = lc["evs"]["L2b"]["layout"]
    A("- L2b の排気・給気: 西壁 RC 貫通 φ100×2（スリーブ外径 150・中心 FL+900・y" + "・y".join(f"{s['y']:.0f}" for s in y["sleeves"]) + f"。AW-14（y7425〜8325・FL+1,500〜2,300）との離れ {y['sleeves'][0]['clear']:.0f}mm ≧ 100、端から 100mm、F3 {_ok(y['F3'])}）、"
      f"直管 ≦ 1m（仮定 {DUCT_STRAIGHT_M:g}m）、外部フード（防虫網・逆風止め）、連動給気口。")
    A("- 洗濯機は防振架台（H100）。乾燥機は床置き（専用台なし）。L2a の乾燥機を洗濯機の上に積む案は採らない（AW-14 の下端 FL+1,500 にかかる）。")
    A("- 電源: 洗濯機 PD1-06（xy [300, 7200] → 洗濯機の位置に合わせて移設要。座標は案）、乾燥機 PD1-07（L2b は 200V 30A・2 極）。給水は洗濯機の上の既存位置（未確認）。L2a のドレンは洗濯機パンへ。")
    A("")
    A("### 4.4 1 日あたりの量・室温・湿度・除湿機")
    A("")
    amd = [lc["evs"][k]["am"] for k in ("L0", "L1", "L2a", "L2b")]
    A(_tbl(["キー", "洗濯 kg/回", "乾燥機 kg", "回数", "運転 h/洗濯日", "E_day kWh/日", "室内干し kg", "水 kg", "g_hang kg/h", "P_run kW", "室内への熱 kW", "物干し"],
           [[a["key"], a["kg_wash"], a["kg_dry"], a["n_load"], a["t_run"], f"{a['E_day']:.3f}", a["kg_hang"], f"{a['W_hang']:.1f}", f"{a['g_hang']:.2f}", f"{a['P_run']:.2f}", f"{a['Q_room']:.3f}",
             a["hang_check"] if a["kg_hang"] > 0 else "室内干しなし"] for a in amd]))
    A("")
    A(f"物干しの容量: 室内干しは {amd[1]['kg_hang']:g}kg/回で、予備の想定（物干し 2 本・{amd[1]['backup_kg']:g}kg）を超える。不合格ではなく要確認（U3: 物干しの追加・浴室乾燥の併用）。")
    A("")
    rows = []
    for k in ("L1", "L2a", "L2b"):
        for s, lab in (("winter", "冬"), ("mid", "中間"), ("summer", "夏")):
            x = lc["evs"][k]["am"]["rooms"][s]
            rows.append([k, lab, f"{x['T_L']:.1f}", f"{x['T_run']:.1f}", x["flag"] or "—", f"{x['x_house']:.2f}", f"{x['q_L']:.0f}", f"{x['g_L']:.2f}", f"{x['e_ex']:.2f}", f"{x['d']:.2f}", f"{x['L_day']:.1f}", _ok(x["ok"]),
                         f"{x['rh_noDH']:.0f}", f"{x['kwh_dh']:.0f}", f"{x['dT_dh']:.2f}"])
    A(_tbl(["ケース", "季節", "T_L ℃", "T_run ℃", "運転中の判定", "x_house g/kg", "q_L m³/h", "g_L kg/h", "e_ex kg/h", "除湿機 kg/h", "L/洗濯日", "≦18", "RH（除湿機なし）%", "除湿機 kWh/年", "排熱 ΔT K"], rows))
    A("")
    A("- T_L は B 系の非空調室モデル（冬は補助暖房後 max(T,18)、夏は設計ピーク、中間は 22℃【仮定】）。T_run は乾燥機の運転中の定常の上限（実際は運転時間が短く届かない）。冬の T_run＜18 または夏の T_run＞27 は「運転中に目標外」の印（合否に入れない比較の材料）。")
    A("- 室内干しの湿気は、冬は居住域へ 30% 混入（扉を開けて加湿に使う）、中間・夏は扉を閉めて除湿機。除湿機は RH65% 超の分を取る。L2b は乾燥機の運転中（1h）の排気 150m³/h を室内干しの湿気の計算に入れない（保守側。差異欄）。")
    A("- 除湿機の kWh は「暮らしの差」（LS の APPLIANCES に追加）に入れ、空調ケースには入れない（全空調案に共通）。")
    A("")
    A("### 4.5 空調への影響（結合係数 0.3【仮定】）")
    A("")
    rows = []
    for k in ("L1", "L2a", "L2b"):
        h = lc["evs"][k]["hv"]
        rows.append([k, f"{h['n_w']:.1f}", f"{h['n_s']:.1f}", f"{h['d_heat_kwh']:+.1f}", f"{h['d_cool_kwh']:+.1f}", f"{h['d_hum_kwh']:+.1f}", f"{h['d_dehum_kwh']:+.1f}", f"{h['total_kwh']:+.1f}"])
    A(_tbl(["ケース", "冬の運転日数", "夏の運転日数", "暖房 kWh", "冷房 kWh", "加湿 kWh", "除湿 kWh", "合計 kWh"], rows))
    A("")
    A("暖房の削減は乾燥機の熱の利用（負）、L2b は補給外気の顕熱・潜熱で正に寄る。室内干しの水分の還元（冬、加湿の削減）は全ケース共通。外気は季節平均（冬 5.4℃・x3.5、夏 24.0℃・x15.0）。")
    A("")
    A("### 4.6 採否の規則と結果（S2 の文脈）")
    A("")
    A("1. 実現条件 F1 配置・F2 回路・F3 排気貫通（L2b のみ）をすべて満たす案だけを候補にする。2. 30 年費用＝機器費＋付帯＋更新（10・20 年。機器費のみ）＋維持×30＋電気代差×30（電気代差＝S66' の L1 との差＋空調影響 kWh×単価）。"
      f"3. 差が {p['decision']['tie_pct']}% 未満なら同等として、(i) 新設貫通の少ない方、(ii) 定格 kW の小さい方。")
    A("")
    A(_lau_tbl(sc))
    A("")
    A(f"- 結果: **{dec['case']}**。" + "；".join(dec["reason"]) + "。")
    if sc["lcmp_rec"]:
        A(f"- 推奨ケース {rec} の文脈でも判定: {sc['lcmp_rec']['decision']['case']}（採否が{'変わらない' if sc['lcmp_rec']['decision']['case'] == dec['case'] else '変わる。両方を併記し要確認'}）。")
    else:
        A(f"- 推奨ケースは S2（採否の文脈と同じ）なので、別の文脈での再判定は不要。")
    l1, ch = dec["rows"]["L1"], dec["rows"][dec["case"]]
    A(f"- L1（従来）との差（{dec['case']}）: 年電力（洗濯・乾燥）{(ch['d_life_man'] - l1['d_life_man']) * 1e4 / LS.PRICES['kwh_yen']:+,.0f}kWh 相当、空調への影響 {lc['evs'][dec['case']]['hv']['total_kwh'] - lc['evs']['L1']['hv']['total_kwh']:+.1f}kWh、"
      f"ランドリー冬 T_run {lc['evs']['L1']['am']['rooms']['winter']['T_run']:.1f}→{lc['evs'][dec['case']]['am']['rooms']['winter']['T_run']:.1f}℃、30 年費用 {ch['total30'] - l1['total30']:+,.1f} 万円。")
    A("")
    A("![洗濯機器の比較](hvac_v77_laundry.png)")
    A("")
    A("## 5. 結果（全ケース）")
    A("")
    A(f"洗濯ケース: {sel}（全空調案に同じ洗濯ケースを適用）。")
    A("")
    A(_case_tbl(R, sc["dec"]))
    A("")
    A("必須条件: H1 機械室の配置・H2 換気量・H3 A の容量（Σ）または B のゾーン別容量・H3c A の同時ピーク・H4 非空調室の冬（18℃ 以上、または補助が ok）・H5 停電 48h・H6 室内機のない居室（冬 18℃/夏 27℃）・"
      "H7 夏の最も暑い場所 27℃（範囲内の非空調室。対策 ok なら合格）・H8 湿度（加湿の充足・設計 RH≧45%・除湿の充足・RH(27℃)≧40%）。")
    A("")
    A(_tbl(["ケース"] + ["H1", "H2", "H3", "H3c", "H4", "H5", "H6", "H7", "H8"], [[k] + [(_ok(R[k]["gates"][g]) if g in R[k]["gates"] else "—") for g in ("H1", "H2", "H3", "H3c", "H4", "H5", "H6", "H7", "H8")] for k in CASE_KEYS]))
    A("")
    A("推奨（本判定）: " + f"**推奨は {rec or 'なし'}**。" + "；".join(sc["dec"]["reason"]) + "。参考（同時ピーク）: " + f"{sc['dec_ref']['case'] or 'なし'}（" + "；".join(sc["dec_ref"]["reason"]) + "）。")
    A("")
    A(sc["verdict"]["text"] + "。")
    A("")
    A(f"シアターの遮音: {SOUND_NOTE}。")
    A("")
    A("## 6. v7.6 との差分")
    A("")
    sel_m = ["室内機台数", "デシカ台数", "n_hum（加湿に要る台数）", "設計RH 冬 %", "除湿必要 kg/h", "Σ暖房 W（ゾーン）", "Σ冷房 W（ゾーン）", "合計 kWh", "電気代差 円/年（S66' 比）", "初期 万円", "30 年 万円", "停電 曇天 運転台数", "MC-4 回路", "MC-5 回路", "機械室の対策", "不合格の必須条件"]
    for k in CASE_KEYS:
        m6, m7 = dict(metrics(R6[k])), dict(metrics(R[k]))
        A(f"**{k}**")
        A("")
        rows = []
        for n in sel_m:
            a, b = m6[n], m7[n]
            rows.append([n, a, b, (_sgn(b - a, 1) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else "")])
        A(_tbl(["指標", "v7.6", "v7.7", "差"], rows))
        A("")
    A("全指標は `docs/hvac/v77_diff.csv`、ゾーン別は `v77_zones.csv`。")
    A("")
    rec6 = D["v76_dec"]["case"]
    A(f"**推奨は {rec or 'なし'}（v7.6 は {rec6}）**: " + ("推奨は v7.6 と同じ " + rec + "。" if rec == rec6 else "推奨が変わった。") + f" 30 年総費用は {R6[rec6]['total30']:,.0f}→{rr['total30']:,.0f} 万円（{rr['total30'] - R6[rec6]['total30']:+,.0f}）。")
    A("")
    A("![30 年総費用](hvac_v77_compare.png)")
    A("")
    A("![年間電力量](hvac_v77_energy.png)")
    A("")
    v = sc["ref40"]
    A("## 7. 加湿・除湿")
    A("")
    rows = []
    for lab, r, rr6 in (("S2（B）", R["S2"], R6["S2"]), ("S0（B）", R["S0"], R6["S0"]), ("S3（A）", R["S3"], R6["S3"])):
        rows.append([lab, f"{rr6['vent']['n_hum']}→{r['vent']['n_hum']}", r["n_desica"], f"{rr6['vent']['rh_winter_design']:.1f}→{r['vent']['rh_winter_design']:.1f}", f"{rr6['vent']['hum_need']:.2f}→{r['vent']['hum_need']:.2f}",
                     f"{r['vent']['hum_cap']:.2f}", f"{rr6['vent']['dehum_need']:.2f}→{r['vent']['dehum_need']:.2f}", f"{r['vent']['dehum_cap']:.2f}", _ok(r["gates"]["H8"])])
    A(_tbl(["ケース", "n_hum（v7.6→v7.7）", "デシカ台数", "設計 RH 冬 %（v7.6→v7.7）", "加湿必要 kg/h", "加湿能力 kg/h", "除湿必要 kg/h", "除湿能力 kg/h", "H8"], rows))
    A("")
    A(f"- 冬は目標 45% で、加湿は必要 {R['S2']['vent']['hum_need']:.2f}kg/h ≦ 能力 {R['S2']['vent']['hum_cap']:.2f}（n_hum {R['S2']['vent']['n_hum']} 台 ≦ デシカ {R['S2']['n_desica']} 台）で設計 RH {R['S2']['vent']['rh_winter_design']:.1f}% を満たす。v7.6 は n_hum {R6['S2']['vent']['n_hum']} 台＞デシカ {R6['S2']['n_desica']} 台で目標 60% に不足（{R6['S2']['vent']['rh_winter_design']:.1f}%）だった。台数の自動増加はしない。")
    A(f"- 夏は設計 RH 55%（x＝{sc['ind']['x_sum']:.2f}g/kg）、27℃ での RH は {R['S2']['vent']['rh27']:.0f}%（≧40% を確認）。")
    A(f"- 夏 40% 設計の参考（過除湿の側。設計点にしない）: x＝{v['x_sum']:.2f}g/kg・除湿必要 {v['dehum_need']:.2f}kg/h → n_dehum {v['n_dehum']} 台・デシカ {v['n_desica']} 台、機械室配置 H1 {_ok(v['H1'])}（27℃ の RH {v['rh27']:.0f}%）。")
    A("")
    A("## 8. 非空調室の温度と補助")
    A("")
    A("![非空調室の温度](hvac_v77_temps.png)")
    A("")
    r = R[rec or "S2"]
    A(f"- 範囲内（{'・'.join(p['scope']['exclude'])} を除く）の最低は {r['t_min_scope']:.1f}℃（{r['t_min_scope_room']}）、最高は {r['t_max_scope']:.1f}℃（{r['t_max_scope_room']}）（{rec or 'S2'}、対策前）。S0 は 冬 {R['S0']['t_min_scope']:.1f}℃（{R['S0']['t_min_scope_room']}）・夏 {R['S0']['t_max_scope']:.1f}℃（{R['S0']['t_max_scope_room']}）。")
    A(f"- 冬の補助（目標 {p['aux']['target_w']:g}℃、不足熱量＝H_tot×(18−T)）は範囲内の室だけ。対策後の最低は {r['t_min_after']:.1f}℃。年 {r['kwh']['aux']:,.0f}kWh（v7.6 {R6[rec or 'S2']['kwh']['aux']:,.0f}kWh）。設定が 19℃ に下がったので 18℃ 未満の室が増え、補助が大きくなる点に注意。")
    rows = [[m["id"], f"{m['T']:.1f}", f"{m['need_kw']:.2f}", m["measure"], f"{m['kwh_year']:.0f}", _ok(m["ok"])] for m in r["winter_measures"]]
    A("")
    A(_tbl(["室（冬）", "T ℃", "不足 kW", "対策", "kWh/年", "ok"], rows))
    A("")
    rows = [[m["id"], f"{m['T']:.1f}", f"{m['need_kw']:.3f}", m["measure"], f"{m['kwh_year']:.0f}", _ok(m["ok"])] for m in r["summer_measures"]]
    A(_tbl(["室（夏 H7）", "T ℃", "超過 kW", "対策", "kWh/年", "ok"], rows) if rows else "夏の H7: 範囲内に 27℃ 超の室なし。")
    A("")
    if r["out_scope_cold"]:
        A("範囲外（収納・PS・DS・機械室）で 18℃ 未満の室（参考・対策なし）: " + "、".join(f"{x['id']} {x['T']:.1f}℃" for x in r["out_scope_cold"]) + "。")
        A("")
    A("## 9. A の容量判定")
    A("")
    ca7, ca6 = R["A0"], R6["A0"]
    A(_tbl(["項目", "v7.6", "v7.7"],
           [["Σ暖房 kW", f"{ca6['A_sum']['heat_kW']:.2f}", f"{ca7['A_sum']['heat_kW']:.2f}"], ["Σ冷房 kW（H3）", f"{ca6['A_sum']['cool_kW']:.2f}", f"{ca7['A_sum']['cool_kW']:.2f}"], ["系統容量 kW（5.6＋7.1）", f"{ca6['A_sum']['sys_kW']:.1f}", f"{ca7['A_sum']['sys_kW']:.1f}"],
            ["H3", _ok(ca6["gates"]["H3"]), _ok(ca7["gates"]["H3"])], ["同時ピーク kW（H3c）", f"{ca6['coin']['cool_c'] / 1000:.2f}", f"{ca7['coin']['cool_c'] / 1000:.2f}"], ["H3c", _ok(ca6["gates"]["H3c"]), _ok(ca7["gates"]["H3c"])],
            ["t_star（ピーク時刻 h）", f"{ca6['coin']['t_star']:g}", f"{ca7['coin']['t_star']:g}"], ["day_star", ca6["coin"]["day_star"], ca7["coin"]["day_star"]]]))
    A("")
    A("シアター・ジムの時間帯が動いたので同時ピークの時刻（t_star）が変わりうる。H3（Σ）は strict、H3c は同時使用を見る参考。")
    A("")
    A("## 10. 機械室・盤・停電")
    A("")
    k1 = next(s for s in D["sens"] if s["id"] == "K1")
    A(f"- 機械室の夏の周囲温度は夏設定＋1.0＝{sc['mech_t_house']:.1f}℃（v7.6 は {D['v76_mech_t_house']:.1f}℃）。必要還気 {R['S2']['mech']['q_needed']:.0f}m³/h（ガラリの上限 100m³/h）で対策は **{'AC-M（ルームエアコン 2.2kW）' if R['S2']['mech']['measure_key'] == 'ac' else 'ガラリ'}**。"
      f"感度 K1（26.0℃）では必要還気 {k1['s2_mech_q']:.0f}m³/h・{'AC-M' if k1['s2_mech'] == 'ac' else 'ガラリ'}、S2 の 30 年 {k1['t30']['S2']:,.0f} 万円（K0 は {R['S2']['total30']:,.0f}）。**この仮定で B 系の費用が大きく変わる**（U12）。")
    rows = [[k, R[k]["mc4"], R[k]["mc5"], R[k]["panel_opt"] or "—", f"{R[k]['mech_W']:.0f}", "AC-M" if R[k]["mech"]["measure_key"] == "ac" else "ガラリ", f"{R[k]['mech']['q_needed']:.0f}"] for k in CASE_KEYS]
    A("")
    A(_tbl(["ケース", "MC-4 回路", "MC-5 回路", "盤の案", "機械室の発熱 W", "対策", "必要還気 m³/h"], rows))
    A("")
    A(_tbl(["ケース", "日射ゼロ", "曇天", "晴天平均", "曇天で運転できる室"], [[k, R[k]["outage"]["zero"], R[k]["outage"]["cloudy"], R[k]["outage"]["avg"], "・".join(R[k]["outage_rooms_cloudy"])] for k in CASE_KEYS]))
    A("")
    A("- 停電時の暖房設定は 18℃（v7.5 のまま。新しい下限と同じ）。停電時は日あたりのエネルギー収支なので時間帯の移動は効かない。シアター・ジムが日中に移ったので、停電時は PV のある時間（10〜15 時）に使えば蓄電池を使わない。")
    A("")
    A("## 11. ライフライン（S66）との連動（finance 未反映・報告のみ）")
    A("")
    cols, rows = csv_tables()["v77_life.csv"]
    A(_tbl(cols, [[r.get(c, "") for c in cols] for r in rows]))
    A("")
    a, b = D["v76_life"], sc["life"]["sp"]
    A(f"- 暮らし方の変更による差（S66'−S66）: 年 {b['yen'] - a['yen']:+,.0f} 円（需要 {b['demand'] - a['demand']:+,.0f}kWh、買電 {b['grid'] - a['grid']:+,.0f}kWh）。内訳（kWh）: " +
      "・".join(f"{n} {b['items'][k] - a['items'][k]:+,.0f}" for n, k in (("照明", "light"), ("家電（洗濯・除湿機ほか）", "appliance"), ("ジム", "gym"), ("シアター", "theater"))) + "。")
    if rec and "sp_rec" in sc["life"]:
        A(f"- 空調の差（v7.7 推奨 {rec} と v7.6 推奨 {rec6}）: 年額 {sc['life']['sp_rec']['yen'] - D['v76_life_rec']['yen']:+,.0f} 円。")
    A(f"- D＝{D['d0']:g} 万円/年に含む前提で報告のみ（(D−ライフライン)÷13 は参考）。finance には反映しない。")
    A("")
    A("## 12. 感度")
    A("")
    cols, rows = csv_tables()["v77_sensitivity.csv"]
    A(_tbl(["ID", "ラベル", "S1", "S2", "S3", "推奨", "参考推奨", "洗濯", "S2 機械室", "S2 還気 m³/h"],
           [[r["ID"], r["ラベル"], _f(r["S1 30年"]), _f(r["S2 30年"]), _f(r["S3 30年"]), r["推奨（本判定）"], r["参考推奨"], r["洗濯の採否"], r["S2 機械室の対策"], r["S2 必要還気 m3/h"]] for r in rows]))
    A("")
    A("S1〜S3 は 30 年総費用（万円）。全列は `docs/hvac/v77_sensitivity.csv`。K1（機械室の周囲温度）が最も効く。")
    A("")
    A("## 13. 【仮定】一覧")
    A("")
    A(_tbl(["ID", "仮定"], [[a, b] for a, b in ASSUMPTIONS]))
    A("")
    A("## 14. 未確認事項")
    A("")
    A(_tbl(["ID", "事項", "影響", "確認先"], [list(u) for u in UNCONFIRMED]))
    A("")
    A("## 15. 差異（仕様との違い・実装上の判断）")
    A("")
    for dv in DEVIATIONS:
        A("- " + dv)
    A("")
    return "\n".join(L)


DEVIATIONS = [
    "LS の洗濯乾燥の電力は既存値 ×（ケースの E_day ÷ L0 の E_day）で置換し、ランドリーの熱は絶対値で計算した（仕様 7.2。LS の既存値 0.8kWh/日は実機より低いため、較正を保つ比の扱い。U5）。",
    "L2b の乾燥機の運転中（1h）の排気 150m³/h を室内干しの湿気の計算には入れない（仕様 7.5。保守側）。空調への影響（7.6）では補給外気として入れている。",
    "代表日は洗濯日と非洗濯日の 2 日平均（kWh/日は平均、湿気の放出速度は洗濯日の値で日数を半分）（仕様 6.3）。",
    "更新費（10・20 年）は機器費だけに掛け、付帯（200V 回路・ダクト/フード・連動給気口・RC 貫通）は更新しない（仕様の「更新は同額」を機器費の同額更新と読んだ）。",
    "7.6 の外気温・外気 x は設計外気（−4℃・34℃）ではなく季節平均（冬 5.4℃・x3.5、夏 24.0℃・x15.0）を使った（年間の電力量の計算のため）。夏の補給外気の顕熱は 24.0℃ ＜ 設定 25.5℃ のため 0。",
    "L2b の直管長は spec.yaml に値がないため 0.5m（≦1m）をコード定数 `DUCT_STRAIGHT_M` にした。AW-14 の寸法（y7425〜8325・FL+1,500〜2,300）は layout_v61.py の窓表の値をコード定数に持つ。",
    "A 系の室温（4.4）は設定温度（冬 19℃・夏 25.5℃）、中間 22℃。ランドリーの熱コンダクタンス H_L は B 冬の値を A・中間・夏の A に使い、B の夏は夏の値（同じ値になる）。",
    "ランドリーの除湿機の電力（LS の APPLIANCES）は S2 の文脈の値を全ケースに使う（暮らしの差は全空調案に共通）。S2 以外の文脈での除湿機の kWh は 4 章の表（その文脈の値）。",
    "「冬の最低（範囲内）」は判定対象の全室（S1 の図書室のような室内機のない居室を含む）の最低とした。H76 の `min_temp`（室内機のない居室を除く）とは別列。",
    "採否の 30 年費用の差の割合は (大−小)÷大（tie_pct 10%）とした（仕様に式の指定なし）。",
    "同一性モードでは `criteria_v76` を空にして H6 を v7.6 の 20/28 に戻す（`IDENTITY` に `criteria_v76: {}`）。env は入れ子でも各段が自分の保存分を戻す（仕様の「外側だけ」より安全側）。",
    "S66' と H76 のキャッシュは env ごとに新規（`_LIFE` だけ env の外にスケジュールの署名で保持して再計算を省く）。`H76.collect()` は使っていない。",
    "既存テストの着手前の基準は、HEAD の clean な worktree（untracked/ignored の必要ファイルを補ったもの）で実測した node id 集合と比べた。git diff を使う `test_v57〜v60_study::test_prior_outputs_untouched` は spec.yaml・src の未コミット変更で落ちるため、ステージ後（git diff が空）に回して比べた。",
]


def brief_text() -> str:
    D = collect()
    sc = D["c"]
    p = sc["p"]
    R = sc["rows"]
    rec, rr = _sel_rec(D)
    rec6 = D["v76_dec"]["case"]
    dec = sc["lcmp"]["decision"]
    L = []
    A = L.append
    A("## 83. 室内条件（冬19℃・夏25.5℃）・暮らし方・ランドリー機器での空調の再計算（v7.7）")
    A("")
    A("### 83.1 指示")
    A("")
    A("施主の依頼: 冬の室温は 19℃ を基本とし最も寒い場所で 18℃ を下限（WHO 基準）・湿度 45% 以上、夏は 25.5℃ を基本とし最も暑い場所で 27℃ を上限・湿度 40〜55%、洗濯は 2 日に 1 回で保水性の高いものだけ乾燥機、ジムは午前のみ、シアターは 10〜18 時。"
      "追加指示: 洗濯機は 1 台にして乾太くんのような乾燥機を置く。生成物は `docs/hvac_conditions_v77.md`・`docs/hvac/v77_*.csv`・`docs/hvac_v77_*.png`（`python3 src/hvac_v77.py --write`）。"
      "**finance 未反映**。**3D・図面は再生成なし**（`dist/render/render_log.json` の `stale_note_v77`）。本番の間取り（v6.9）・家具・`requirements.indoor` は変えていない。【仮定】±30%・メーカー見積なし。")
    A("")
    A("### 83.2 条件とスケジュール")
    A("")
    cols, rows = csv_tables()["v77_conditions.csv"]
    A(_tbl(["項目", "v7.6", "v7.7"], [[r["項目"], r["v7.6"], r["v7.7"]] for r in rows]))
    A("")
    A("### 83.3 ランドリー機器")
    A("")
    A(_lau_tbl(sc))
    A("")
    y = sc["lcmp"]["evs"][dec["case"]]["layout"]
    A(f"ガス式（乾太くん）はオール電化のため不可。採否は {dec['case']}（{dec['reason'][-1]}）。配置: 西壁（x100）沿いに南から 乾燥機 y{y['y_dryer'][0]:.0f}〜{y['y_dryer'][1]:.0f}・洗濯機 y{y['y_washer'][0]:.0f}〜{y['y_washer'][1]:.0f}"
      f"（前の通路 {y['aisle']:.0f}mm ≧ 900、洗濯機は洗濯機パンの位置）。室内干し {sc['laundry_sel_detail']['kg_hang']:g}kg/回は物干しの容量の確認が要る（U3）。")
    A("")
    A("### 83.4 結果")
    A("")
    A(_case_tbl(R, sc["dec"]))
    A("")
    A("v7.6 との差（30 年・万円）: " + "・".join(f"{k} {D['v76'][k]['total30']:,.0f}→{R[k]['total30']:,.0f}（{R[k]['total30'] - D['v76'][k]['total30']:+,.0f}）" for k in CASE_KEYS) + "。")
    A("")
    A("### 83.5 A の再判定")
    A("")
    ca = R["A0"]
    A(f"A0/S3 の Σ冷房 {ca['A_sum']['cool_kW']:.1f}kW（系統 {ca['A_sum']['sys_kW']:.1f}kW）で H3 は {_ok(ca['gates']['H3'])}、同時ピーク {ca['coin']['cool_c'] / 1000:.1f}kW の H3c は {_ok(ca['gates']['H3c'])}（t_star {ca['coin']['t_star']:g}h）。")
    A("")
    A("### 83.6 ライフラインとの差")
    A("")
    a, b = D["v76_life"], sc["life"]["sp"]
    A(f"暮らし方の変更（S66'−S66）は年 {b['yen'] - a['yen']:+,.0f} 円・買電 {b['grid'] - a['grid']:+,.0f}kWh。D＝{D['d0']:g} 万円に含む前提で報告のみ（finance 未反映）。")
    A("")
    A("### 83.7 結論")
    A("")
    for ln in _conclusion_lines(D):
        A("- " + ln)
    A("")
    A("### 83.8 要確認")
    A("")
    A("U1 本番の要件への置換／U2 WHO 18℃ の解釈／U3 室内干しの容量／U4 乾燥機の割合／U5 乾燥の電力／U6 電気式乾燥機の機種／U7 西壁の貫通／U8 洗濯機の給水・コンセントの移設／U9 ジム午前の時刻／U10 シアターの時間帯／U11 室内干しの湿気の行き先／"
      "U12 機械室の周囲温度（26.0 か 26.5）／U13 v7.5/v7.6 の未確認。詳細は `docs/hvac_conditions_v77.md` の 14 章。")
    A("")
    return "\n".join(L)


def readme_text() -> str:
    D = collect()
    sc = D["c"]
    R = sc["rows"]
    rec, rr = _sel_rec(D)
    rec6 = D["v76_dec"]["case"]
    dec = sc["lcmp"]["decision"]
    rec_txt = f"**推奨は {rec or 'なし'}**" + (f"（30 年 {round(rr['total30']):,} 万円・機器 {rr['n_equip']} 台。v7.6 の {rec6} は {round(D['v76'][rec6]['total30']):,} 万円。差 {rr['total30'] - D['v76'][rec6]['total30']:+,.0f} 万円）" if rr else "")
    return (f"**v7.7**（室内条件・暮らし方・ランドリー機器での再計算）: 冬 19℃（最低 18℃・RH45% 以上）・夏 25.5℃（最高 27℃・RH40〜55%）・洗濯 2 日に 1 回・ジム午前のみ・シアター 10〜18 時・洗濯機 1＋衣類乾燥機 1 で v7.6 の 6 ケースを再計算した"
            f"（`src/hvac_v77.py`・`docs/hvac_conditions_v77.md`）。本番の間取り（v6.9）・家具・requirements.indoor は変えていない。{rec_txt}。"
            f"ランドリー機器は {dec['case']}（{sc['p']['laundry_cases'][dec['case']]['label']}。ガス式は不可）を採用。"
            "**finance 未反映**・3D・図面は再生成なし（`stale_note_v77`）・【仮定】±30%・メーカー見積なし。試験: `python3 -m pytest tests/test_v77.py -q`。")


STALE_V77 = ("v7.7 室内条件・暮らし方・ランドリー機器（洗濯機 1＋乾燥機 1）での空調の再計算。本番の間取り（v6.9）・家具・requirements.indoor は変えていない。"
             "図面・3D・CG・IFC は再生成していない")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d["stale_note_v77"] = STALE_V77
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path) -> None:
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    new = brief_text()
    i = t.find("\n## 83. ")
    if i >= 0:
        t = t[: i + 1] + new
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    out = []
    para, art, cmd = readme_text(), "- `docs/hvac_conditions_v77.md`・`docs/hvac/v77_*.csv`・`docs/hvac_v77_{compare,energy,temps,schedule,laundry}.png`（v7.7：室内条件・暮らし方・ランドリー機器での再計算。`src/hvac_v77.py`）", None
    cmds = ["python3 src/hvac_v77.py --write                  # v7.7 室内条件・暮らし方・ランドリー機器での再計算（CSV 9 本・PNG 5 枚・md。決定的）", "python3 -m pytest tests/test_v77.py -q           # v7.7 の試験"]
    skip = False
    for ln in lines:
        if ln.startswith("**v7.7**") or ln.startswith("- `docs/hvac_conditions_v77.md`") or ln.startswith("python3 src/hvac_v77.py") or ln.startswith("python3 -m pytest tests/test_v77.py"):
            continue
        out.append(ln)
    res = []
    for i, ln in enumerate(out):
        res.append(ln)
        if ln.startswith("**v7.6**"):
            res += ["", para]
        elif ln.startswith("- `docs/hvac_doors_v76.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v76.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT):
    out_root = Path(out_root)
    docs = out_root / "docs"
    (docs / "hvac").mkdir(parents=True, exist_ok=True)
    write_csvs(docs / "hvac")
    (docs / "hvac_conditions_v77.md").write_text(build_md(), encoding="utf-8", newline="\n")
    write_graphs(docs)
    rl = out_root / "dist" / "render" / "render_log.json"
    if rl.exists():
        update_render_log(rl)
    br = docs / "kawazanyo_design_brief_v3.md"
    if br.exists():
        update_brief(br)
    rd = out_root / "README.md"
    if rd.exists():
        update_readme(rd)
    return docs


def summary() -> str:
    D = collect()
    sc = D["c"]
    L = [f"推奨 {sc['dec']['case']}（{'; '.join(sc['dec']['reason'])}）", f"参考判定 {sc['dec_ref']['case']}", sc["verdict"]["text"], f"洗濯 {sc['sel']}（{'; '.join(sc['lcmp']['decision']['reason'])}）"]
    for k in CASE_KEYS:
        r, r6 = sc["rows"][k], D["v76"][k]
        L.append(f"{k}: 室内機 {r['n_units']}・デシカ {r['n_desica']}・初期 {r['initial']:.0f} 万円（v7.6 {r6['initial']:.0f}）・{r['kwh']['total']:.0f}kWh（{r6['kwh']['total']:.0f}）・30 年 {r['total30']:.1f} 万円（{r6['total30']:.1f}） "
                 + " ".join(f"{g}{_ok(v)}" for g, v in r["gates"].items()))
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
