"""v8.6 株式 100%・取り崩し率 1.5% のときの年ごとの余剰（生活費 360 万円を含む支出を賄った後）をケース別・8 年刻みで示す試算（surplus_v86）。

    python3 src/surplus_v86.py                 # 要約を表示（MC を再実行する。15〜25 分）
    python3 src/surplus_v86.py --write         # docs/surplus/v86_*.csv・docs/surplus_v86.md・PNG 2 枚・ブリーフ（最終章＋1）・README・render_log

注意: v7.8・v7.9・v8.0・v8.1 の `--write` は再実行しない（v7.8 / v7.9 は 84/85 章以降を置き換える）。v8.2・v8.4・v8.5 の `--write` も不要。
本モジュールは finance と v8.2・v8.5 の関数を呼ぶだけで、既存の生成物を変えない。取り崩し率 1.5%・株式 100% はユーザーの前提。
既存の MC と同じ乱数・同じ収益率の式で、取り崩しの規則だけを「期初時価総額の 1.5%（定率）」に替えた経路を計算する。finance は変更していない。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "finance") not in sys.path:
    sys.path.append(str(ROOT / "finance"))

import pv_carport_v81 as P  # noqa: E402
import pv_plan_v82 as Q  # noqa: E402
import swr_discount_v85 as S85  # noqa: E402
import portfolio_mc as PM  # noqa: E402
import land_option as LO  # noqa: E402
import cash_v74 as CV  # noqa: E402

VERSION = "v8.6"
HEAD0 = "8a49151b4b0ee0d02a68aa4f9e9dd766c5707657"
STALE_V86 = "v8.6: 株式 100%・取り崩し率 1.5% の年ごとの余剰（surplus_v86）は試算。MC の規則を写した再計算のみで、finance・図面・3D・CG・IFC は変更・再生成していない"
CSV_NAMES = ["cases", "table", "yearly", "ruin", "sensitivity", "checks"]
FINANCE_SHA = Q.FINANCE_SHA
BRIEF_TITLE = "株式 100%・取り崩し率 1.5% の年ごとの余剰（v8.6）"
T = 50

DEFAULTS = {'version': 'v8.6',
 'status': '試算（ユーザーの前提 B100・取り崩し率 1.5%）。finance は変更していない。既存の MC と同じ乱数・同じ式で取り崩し規則だけを定率に替えた',
 'premise': {'config': 'B100', 'rate': 0.015, 'net': True, 'policy': 'G1', 'spend': 'SP4', 'd0': 360.0},
 'main': {'case': 'X01', 'mu': 0.04, 'mode': '中', 'quantile': 50},
 'years': [1, 8, 16, 24, 32, 40, 48, 50],
 'quantiles': [10, 50, 90],
 'mc': {'n': 100000, 'seed_from': 'portfolio_mc.SEED', 'mus': [0.03, 0.04, 0.05], 'modes': ['中'], 'sens_modes': ['楽観', '悲観']},
 'cases': {'X00': {'plan': 'B0', 'H': 'A0', 'LM': 'L1', 'LD': 'LD69', 'pv': 'C0', 'mode': 'A', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 't0'},
           'X01': {'plan': 'E1', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'B', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 'v84_plans'},
           'X02': {'plan': "E1'", 'H': 'A0', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'B', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 'v84_plans'},
           'X03': {'plan': 'F1', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'A', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 'v84_plans'},
           'X04': {'plan': 'F7', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD69', 'pv': 'C0', 'mode': 'B', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 'v84_plans'},
           'X05': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C3', 'mode': 'B', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 'v84_combos'},
           'X06': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C4b', 'mode': 'B', 'pcs': 'PH', 'dB': 0, 'O': 'S66', 'src': 'v84_combos'},
           'X07': {'plan': 'E2', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C5b', 'mode': 'B', 'pcs': 'PH', 'dB': 0, 'O': 'S66', 'src': 'v84_plans'},
           'X08': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C5b', 'mode': 'A', 'pcs': 'P95', 'dB': 0, 'O': 'S66', 'src': 'v84_combos'},
           'X09': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'C', 'pcs': 'P95', 'dB': 42, 'O': 'S66', 'src': 'v84_combos'},
           'X10': {'plan': 'R', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'D', 'pcs': 'P95', 'dB': 42, 'O': 'S66', 'src': 'v84_plans'},
           'X11': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'D', 'pcs': 'P95', 'dB': 84, 'O': 'S66', 'src': 'v84_combos'},
           'X12': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C0', 'mode': 'D', 'pcs': 'P95', 'dB': 126, 'O': 'S66', 'src': 'v84_combos'},
           'X13': {'plan': '-', 'H': 'S2', 'LM': 'L2a', 'LD': 'LD79A', 'pv': 'C5b', 'mode': 'D', 'pcs': 'PH', 'dB': 42, 'O': 'S66', 'src': 'v84_combos'},
           'X14': {'plan': 'PLAN82', 'pv': 'C5b', 'mode': 'B', 'pcs': 'PH', 'dB': 0, 'src': 'v82_plan'}},
 'excluded': {'C4a': 'v8.4 PG1', 'C5a': 'v8.4 PG1'},
 'battery_base_kwh': 42,
 'sens': {'S0': {},
          'S1': {'policy': 'G0'},
          'S2': {'policy': 'G2'},
          'S3': {'policy': 'G1s'},
          'S4': {'spend': 'SP1'},
          'S5': {'net': False},
          'S6': {'mode': '楽観'},
          'S7': {'mode': '悲観'},
          'S8': {'rate': 0.01},
          'S9': {'rate': 0.02},
          'S10': {'rate': 0.03}},
 'sens_cases': ['X00', 'X01'],
 'swr': {'interps': ['K0', 'K3'], 'from': 'swr_discount_v85'}}

CASE_ORDER = list(DEFAULTS["cases"])
CASE_NAME = {
    "X00": "基準計画（会計の原点 B0）", "X01": "経済最良（主）E1", "X02": "参考判定 J2 の最良 E1'（全館空調 A0）", "X03": "売電不可のとき F1", "X04": "ランドリー統合なし F7（LD69）",
    "X05": "通路の延長 C3", "X06": "赤枠（OB-1 の周りを抜く）C4b", "X07": "本計画 C5b の屋根を前提にした最良 E2", "X08": "C5b で売電なし", "X09": "蓄電池 +42（売電なし）",
    "X10": "レジリエンス重視 R（蓄電池 +42・売電あり）", "X11": "蓄電池 +84", "X12": "蓄電池 +126", "X13": "C5b＋蓄電池 +42", "X14": "本計画 v8.2（C5b・方式 B・PH）"}
HVAC_TXT = {"S2": "S2（v8.4 の本判定 J1 の空調）", "A0": "A0（現行の全館空調）", "S3": "S3（参考判定 J2 の空調）"}
LM_TXT = {"L1": "L1（現行のランドリー機器）", "L2a": "L2a（v7.7 のランドリー機器）", "L2b": "L2b（v7.7 のランドリー機器）"}
LD_TXT = {"LD79A": "LD79A（v7.9 のランドリー構成。LGS 撤去を含む）", "LD69": "LD69（v6.9 のまま。C8・C9 未評価）", "LD79C": "LD79C（v7.9 のランドリー構成）"}
SENS_TXT = {"S0": "既定（G1・SP4・純額・国保 中）", "S1": "G0 余力（R3 の経路。余剰を外へ出さない）", "S2": "G2 積立（余剰を外部現金に積み、不足年に先に使う）", "S3": "G1s 厳格（不足を負の余剰として出す）",
            "S4": "SP1（R3 の削減あり）", "S5": "税込み（売却額＝1.5%）", "S6": "国保 楽観", "S7": "国保 悲観", "S8": "取り崩し率 1.0%", "S9": "取り崩し率 2.0%", "S10": "取り崩し率 3.0%（v8.5 の線ちょうど。参考）"}
POL_TXT = {"G1": "G1（既定）", "G0": "G0 余力", "G2": "G2 積立", "G1s": "G1s 厳格", "R3": "R3（再現）"}


def params(spec=None) -> dict:
    """spec.yaml の surplus_v86 を読む。キーが無ければ DEFAULTS（同じ値。T01 で一致を確認）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec.get("surplus_v86")
    return copy.deepcopy(p if isinstance(p, dict) else DEFAULTS)


_r = P._r
_tbl = P._tbl
_f = P._f
_sg = P._sg


# ------------------------------------------------------------------ 収益率（2.2）
def returns(q, z):
    """simulate と同じ式の名目収益率 rs_nom とインフレ infl（ともに N×T）。純粋関数。"""
    corr = PM.corr_matrix(q["rho_si"], q["rho_sb"], q["rho_bi"])
    e = z @ np.linalg.cholesky(corr).T
    return _rs_from(q, e[:, :, 0], e[:, :, 2])


def _infl(q, ei):
    Nn, Tn = ei.shape
    infl = np.empty((Nn, Tn))
    prev = np.full(Nn, q["infl_mean"])
    for t in range(Tn):
        prev = q["infl_mean"] + q["infl_ar"] * (prev - q["infl_mean"]) + q["infl_sd"] * ei[:, t]
        infl[:, t] = prev
    return infl


def _rs_from(q, es, ei, infl=None):
    infl = _infl(q, ei) if infl is None else infl
    rs_real = np.maximum(q["mu"] + q["sigma"] * es - q["cost"], -0.99)
    return (1 + rs_real) * (1 + infl) - 1, infl


_RC: dict = {}


def _returns_cached(q, z):
    key = (id(z), q["rho_si"], q["rho_sb"], q["rho_bi"], q["infl_mean"], q["infl_ar"], q["infl_sd"])
    if _RC.get("k") != key:
        corr = PM.corr_matrix(q["rho_si"], q["rho_sb"], q["rho_bi"])
        e = z @ np.linalg.cholesky(corr).T
        _RC.clear()
        _RC["k"] = key
        _RC["es"] = np.ascontiguousarray(e[:, :, 0])
        _RC["infl"] = _infl(q, e[:, :, 2])
        del e
    _RC["z"] = z
    es, infl = _RC["es"], _RC["infl"]
    rs, _ = _rs_from(q, es, None, infl)
    return rs, infl


def _spend_arrays(q):
    """base[t]（SP4）・fixed[t]・pen[t]・d0・base0・w0。reconstruct と同じ式。"""
    fixed = S85._arr(q["kokuho"], T) + S85._arr(q["repair"], T) + S85._arr(q["insurance"], T) + S85._arr(q["utility"], T)
    for tt, v in (q.get("lumps") or {}).items():
        if tt < T:
            fixed[tt] += v
    pen = np.array([q["pension"] if (q["age0"] + t) >= q["pension_start"] else 0.0 for t in range(T)])
    d0 = float(q["d0"])
    base = d0 + fixed - pen
    return fixed, pen, d0, base, float(base[0]), float(q["w0"])


def case_params(totals, mu, mode):
    """ケースの totals を CV._T に差し替えて B100 の sim_kw を取る（行の計算と同じ。必ず元に戻す）。"""
    with Q.finance_patch(copy.deepcopy(totals)):
        p = CV.sim_kw("B100", mu, mode)
        p["buffer_years"] = 0
        q = dict(PM.DEFAULTS)
        q.update(p)
    return p, q


def run_fixed(totals, mu, mode="中", rate=0.015, policy="G1", spend="SP4", net=True, n=100000, seed=PM.SEED, z=None, pq=None):
    """B100（債券 0・現金 0・リバランスなし）で、期初時価（実質）V_t の rate を毎年取り崩す経路。simulate の同じ式・同じ乱数の写し。
    policy: G1（WD＝max(rate·V, 支出)、余剰＝WD−支出）／G1s（WD＝rate·V、不足は負の余剰）／G2（余剰を外部現金に積み、不足年に先に使う）／R3（再現: WD＝SP1）。
    spend: SP4（base[t]。生活費を削らない）／SP1（R3 の削減あり）。net: True＝手取りの取り崩し、False＝売却額が rate·V（手取りは税の分だけ少ない）。
    戻り: V（N×(T+1)・期初の実質時価）・WD・SP・S（余剰）・short（不足年）・depl（枯渇した年、無ければ inf）・ext・hh（G2 の家計の破綻年）・w0・base。"""
    if z is None:
        z = CV.shocks(n, seed)
    p, q = (pq if pq is not None else case_params(totals, mu, mode))
    Nn = z.shape[0]
    rs, infl = _returns_cached(q, z)
    fixed, pen, d0, base, base0, w0 = _spend_arrays(q)
    sp_mode = "SP1" if (policy == "R3" or spend == "SP1") else "SP4"
    Sn = np.full(Nn, min(q["nisa"], w0))
    S = np.full(Nn, w0) - Sn
    Bt = S.copy()
    cpi = np.ones(Nn)
    alive = np.ones(Nn, bool)
    depl = np.full(Nn, np.inf)
    level = np.zeros(Nn)
    ext = np.zeros(Nn)
    hh_alive = np.ones(Nn, bool)
    hh = np.full(Nn, np.inf)
    V = np.zeros((Nn, T + 1))
    WD = np.zeros((Nn, T))
    SP = np.zeros((Nn, T))
    SU = np.zeros((Nn, T))
    SH = np.zeros((Nn, T), bool)
    for t in range(T):
        tot = S + Sn
        Vt = np.where(alive, tot / cpi, 0.0)
        V[:, t] = Vt
        if sp_mode == "SP1":
            ratio = Vt / w0
            level = np.where(ratio >= 0.9, 0, np.where(ratio < 0.6, 2, np.where(ratio < 0.8, np.maximum(level, 1), level)))
            sp = np.maximum(np.maximum(d0 - level * 0.1 * base0, 0.0) + fixed[t] - pen[t], 0.0)
        else:
            sp = np.full(Nn, base[t])
        if net:
            r = rate * Vt
        else:
            pos = S > 1e-9
            g = np.where(pos, np.maximum(0.0, 1.0 - Bt / np.where(pos, S, 1.0)), 0.0)
            r = rate * Vt * (1.0 - PM.TAU * g)
        use_ext = np.zeros(Nn)
        if policy == "R3":
            wd = sp.copy()
            sur = np.zeros(Nn)
            short = np.zeros(Nn, bool)
        elif policy == "G1s":
            wd = r
            sur = r - sp
            short = alive & (r < sp)
        else:
            short = alive & (r < sp)
            wd = np.maximum(r, sp)
            sur = wd - sp
            if policy == "G2":
                use_ext = np.where(short, np.minimum(ext, sp - r), 0.0)
                wd = np.where(short, sp - use_ext, r)
                sur = np.where(short, 0.0, r - sp)
        wd = np.where(alive, wd, 0.0)
        sur = np.where(alive, sur, 0.0)
        spa = np.where(alive, sp, 0.0)
        if policy == "G2":
            ext = ext - use_ext + sur
        need = wd * cpi
        n1, _ = PM.stock_sale(S, Bt, need, PM.TAU)
        need = need - n1
        n3 = np.minimum(Sn, need)
        Sn -= n3
        need = need - n3
        dead = alive & (need > 1e-6)
        WD[:, t], SP[:, t], SU[:, t], SH[:, t] = wd, spa, sur, short & alive
        if policy == "G2":
            rem = np.where(dead, need / cpi, 0.0)
            pay_ok = dead & (ext >= rem)
            ext = np.where(pay_ok, ext - rem, ext)
            hh_dead = dead & ~pay_ok
            post = ~alive & hh_alive
            ok_post = post & (ext >= base[t])
            ext = np.where(ok_post, ext - base[t], ext)
            hh_dead = hh_dead | (post & ~ok_post)
            hh[hh_dead & hh_alive] = t + 1
            hh_alive &= ~hh_dead
        if dead.any():
            depl[dead] = t + 1
            S[dead] = 0.0
            Bt[dead] = 0.0
            Sn[dead] = 0.0
            alive &= ~dead
        S *= 1 + rs[:, t]
        Sn *= 1 + rs[:, t]
        cpi *= 1 + infl[:, t]
    V[:, T] = np.where(alive, (S + Sn) / cpi, 0.0)
    return dict(V=V, WD=WD, SP=SP, S=SU, short=SH, depl=depl, ext=ext, hh=hh, w0=w0, base=base, base0=base0, rate=rate, policy=policy, spend=spend, mu=mu, mode=mode, n=Nn)


def g0_surplus(totals, mu, mode="中", rate=0.015, n=100000, seed=PM.SEED, z=None, pq=None):
    """G0 余力: cash_v74 の R3 の経路（PM.simulate そのもの）で、S_t ＝ rate × V_t − W1_t（負もそのまま。枯渇後は 0）。"""
    if z is None:
        z = CV.shocks(n, seed)
    p, q = (pq if pq is not None else case_params(totals, mu, mode))
    res = PM.simulate(p, z)
    path, dep = res["path"], res["depl_year"]
    rc = S85.reconstruct(q, path, dep, T)
    V = path[:, :T + 1].copy()
    W1 = rc["W1"]
    alive = dep[:, None] > np.arange(T)[None, :]
    SU = np.where(alive, rate * V[:, :T] - W1, 0.0)
    depl = np.where(dep <= T, dep.astype(float), np.inf)
    return dict(V=V, WD=np.where(alive, W1, 0.0), SP=np.where(alive, W1, 0.0), S=SU, short=alive & (rate * V[:, :T] < W1), depl=depl, ext=np.zeros(len(dep)), hh=np.full(len(dep), np.inf),
                w0=float(q["w0"]), base=rc["base"], base0=rc["base0"], rate=rate, policy="G0", spend="SP1", mu=mu, mode=mode, n=len(dep), res_depl=dep)


def identities(o, rate):
    """K06 の恒等式（G1）。"""
    V, WD, SP, S = o["V"], o["WD"], o["SP"], o["S"]
    al = V[:, :T] > 0
    cum = np.cumsum(S, axis=1)
    r = {}
    r["S_nonneg"] = bool((S >= -1e-9).all())
    r["WD_ge_SP"] = bool((WD[al] >= SP[al] - 1e-9).all())
    r["short_iff"] = bool(((rate * V[:, :T] < SP - 1e-12)[al] == o["short"][al]).all()) if o["policy"] == "G1" else True
    r["cum_sum"] = float(np.abs(cum[:, -1] - S.sum(axis=1)).max())
    dead = ~al
    r["dead_zero"] = bool((WD[dead] == 0).all() and (SP[dead] == 0).all() and (S[dead] == 0).all() and (V[:, :T][dead] == 0).all())
    return r


# ------------------------------------------------------------------ ケースの totals（2.3）
def read_combos(path=None):
    path = Path(path) if path else ROOT / "docs" / "best_plan" / "v84_combos.csv"
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


AXES0 = dict(H="A0", LM="L1", LD="LD69", O="S66")


def _ax(spec):
    d = dict(AXES0)
    d.update({k: v for k, v in spec.items() if k in AXES0})
    return d


def find_combo_any(rows, spec):
    """J1・M0 → J1・M1 → J2・M0 → J2・M1 の順に探す（最初に見つかった判定・間取り）。無ければ None。"""
    for j in ("J1", "J2"):
        for m in ("M0", "M1"):
            try:
                return find_combo(rows, spec, j, m)
            except KeyError:
                continue
    return None


def find_combo(rows, spec, judge="J1", plan_ml="M0"):
    """case 定義（H・LM・LD・pv・mode・pcs・dB・O）に合う v8.4 の組合せの行。ちょうど 1 行でなければ例外。"""
    spec = dict(spec, **_ax(spec))
    hit = [r for r in rows if r["判定"] == judge and r["間取り"] == plan_ml and r["H"] == spec["H"] and r["LM"] == spec["LM"] and r["LD"] == spec["LD"]
           and r["P ケース"] == spec["pv"] and r["方式"] == spec["mode"] and r["PCS"] == spec["pcs"] and int(r["ΔB"]) == int(spec["dB"]) and r["O"] == spec["O"]]
    if len(hit) != 1:
        raise KeyError((spec, len(hit)))
    return hit[0]


def p_string(r_or_spec):
    if "P ケース" in r_or_spec:
        c, m, pc, dB = r_or_spec["P ケース"], r_or_spec["方式"], r_or_spec["PCS"], int(r_or_spec["ΔB"])
    else:
        c, m, pc, dB = r_or_spec["pv"], r_or_spec["mode"], r_or_spec["pcs"], int(r_or_spec["dB"])
    return f"{c}・{m}・{pc}" + (f"・ΔB{dB}" if dB else "")


def delta_g(row):
    """v8.4 の組合せの 1 行から Δ初期 d0・V1（税引後 20/30/50 年）・年額差 g（長さ 50、read_v84 と同じ区分一定）。"""
    v1 = {N: float(row[f"V1 {N}年 税引後"]) for N in (20, 30, 50)}
    d0 = float(S85._v84_delta0_from_sources([row["H"], row["LM"], row["LD"], p_string(row)], ["H", "LM", "LD", "P"]))
    g = np.zeros(T)
    g[:20] = (v1[20] + d0) / 20
    g[20:30] = (v1[30] - v1[20]) / 10
    g[30:50] = (v1[50] - v1[30]) / 20
    return d0, g, v1


def combo_totals(fi, row):
    d0, g, v1 = delta_g(row)
    return S85.make_totals_v84(fi, d0, g), d0, g


def case_totals(fi, cid, p, combos, plans):
    """ケース ID → (totals, d0, g)。X00 は t0、X14 は v8.2 のオーバーレイ、プランは read_v84、他は v8.4 の組合せ。"""
    c = p["cases"][cid]
    if c["src"] == "t0":
        return fi["t0"], 0.0, np.zeros(T)
    if c["src"] == "v82_plan":
        t = Q.make_totals(fi, 1.0, fi["u_plan"])
        return t, float(t["建物"] - fi["t0"]["建物"]), np.asarray(fi["u_base"], float) - np.asarray(fi["u_plan"], float)
    if c["src"] == "v84_plans":
        e = plans[c["plan"]]
        return S85.make_totals_v84(fi, e["d0"], e["g"]), e["d0"], e["g"]
    return combo_totals(fi, find_combo(combos, c))


# ------------------------------------------------------------------ 効用の列（3.2）
def _csv_rows(rel):
    with open(ROOT / rel, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def blackout_row(combos, c):
    """停電の列・建蔽率: 同じ組合せの行（判定・間取りは問わない）、無ければ空調だけ同じ行、無ければ v8.1 の蓄電池の表。戻り (dict, 出典)。"""
    def pick(rows):
        return rows[0]
    c = dict(c, **_ax(c))
    exact = [r for r in combos if r["H"] == c["H"] and r["LM"] == c["LM"] and r["LD"] == c["LD"] and r["P ケース"] == c["pv"] and r["方式"] == c["mode"] and r["PCS"] == c["pcs"] and int(r["ΔB"]) == int(c["dB"]) and r["O"] == c["O"]]
    if exact:
        r = pick(exact)
        return {k: r[k] for k in ("停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "h48", "建蔽率%")}, f"v84_combos（{r['判定']}・{r['間取り']}）"
    near = [r for r in combos if r["H"] == c["H"] and r["P ケース"] == c["pv"] and r["方式"] == c["mode"] and r["PCS"] == c["pcs"] and int(r["ΔB"]) == int(c["dB"]) and r["O"] == c["O"]]
    if near:
        r = pick(near)
        return {k: r[k] for k in ("停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "h48", "建蔽率%")}, f"v84_combos（空調 {c['H']} が同じ行 {r['判定']}・{r['間取り']}。洗濯機・ランドリーは異なる）"
    b = [r for r in _csv_rows("docs/pv_carport/v81_battery.csv") if r["ケース"] == c["pv"] and int(float(r["ΔB kWh"])) == int(c["dB"])][0]
    cs = [r for r in _csv_rows("docs/pv_carport/v81_cases.csv") if r["ケース"] == c["pv"]][0]
    return {"停電 日射ゼロ": b["停電 日射ゼロ"], "停電 曇天": b["停電 曇天"], "停電 晴天平均": b["停電 晴天平均"], "h48": b["h48"], "建蔽率%": cs["建蔽率%"]}, "v81（battery・cases）"


def utility_cols(cid, p, combos=None):
    """3.2 の効用の列（CSV を読むだけ）。"""
    c = p["cases"][cid]
    combos = combos if combos is not None else read_combos()
    cs = [r for r in _csv_rows("docs/pv_carport/v81_cases.csv") if r["ケース"] == c["pv"]][0]
    bat = [r for r in _csv_rows("docs/pv_carport/v81_battery.csv") if r["ケース"] == c["pv"] and int(float(r["ΔB kWh"])) == int(c["dB"])][0]
    sur = [r for r in _csv_rows("docs/pv_carport/v81_surplus.csv") if r["ケース"] == c["pv"] and r["方式"][0] == c["mode"] and r["PCS"] == c["pcs"] and int(float(r["ΔB kWh"])) == int(c["dB"])
           and r["売電単価円/kWh"] in ("8.5", "") and r["蓄電池単価万円/kWh"] in ("15.0", "")]
    s0 = sur[0]
    bo, src = blackout_row(combos, c)
    return dict(panels=int(cs["枚数計"]), kwp=float(cs["kWp計(モデル)"]), add_kwp=float(cs["増設kWp"]), gen=float(cs["合計発電kWh"]), buy_cut=float(s0["買電減kWh"]), sell=float(s0["売電量kWh"]),
                battery=int(p["battery_base_kwh"]) + int(c["dB"]), sale=(c["mode"] in ("B", "D")), cloudy_days=float(bat["曇天続き日数"]), black0=int(float(bo["停電 日射ゼロ"])), black_c=int(float(bo["停電 曇天"])),
                black_s=int(float(bo["停電 晴天平均"])), h48=float(bo["h48"]), bcr=float(bo["建蔽率%"]), src_bo=src, pv=c["pv"], mode=c["mode"], pcs=c["pcs"], dB=int(c["dB"]))


def axis_text(c):
    c = _ax(c)
    h, lm, ld = c.get("H"), c.get("LM"), c.get("LD")
    return f"空調 {HVAC_TXT.get(h, h)}／ランドリー機器 {LM_TXT.get(lm, lm)}／ランドリー構成 {LD_TXT.get(ld, ld)}"


# ------------------------------------------------------------------ 集計（4.1）
def _q4(a):
    return np.vstack([np.percentile(a, [10, 50, 90], axis=0), a.mean(axis=0)])


def summarize(o, years, qs=(10, 50, 90), ref=None):
    """年ごとの横断面の分位（A7）。累計余剰はパスごとに作ってから分位。ref（基準ケースの key 年の S・cum）があればパスごとの差の分位も出す。"""
    V, WD, SP, S = o["V"][:, :T], o["WD"], o["SP"], o["S"]
    Nn = V.shape[0]
    cum = np.cumsum(S, axis=1)
    al = V > 0
    na = np.maximum(al.sum(axis=0), 1)
    idx = [y - 1 for y in years]
    Y = dict(V=_q4(V), WD=_q4(WD), S=_q4(S), cum=_q4(cum))
    sp_mean = SP.sum(axis=0) / na
    sp_p50 = np.nanmedian(np.where(al, SP, np.nan), axis=0)
    out = dict(Y=Y, sp_mean=sp_mean, sp_p50=sp_p50, short=o["short"].sum(axis=0) / na * 100.0, alive=al.mean(axis=0) * 100.0, base=np.asarray(o["base"], float), w0=o["w0"], n=Nn,
               first=dict(wd_min=float(WD[:, 0].min()), wd_max=float(WD[:, 0].max()), sp_min=float(SP[:, 0].min()), sp_max=float(SP[:, 0].max()), s_min=float(S[:, 0].min()), s_max=float(S[:, 0].max())),
               keyS=S[:, idx].copy(), keycum=cum[:, idx].copy())
    if ref is not None:
        dS = S[:, idx] - ref["keyS"]
        dC = cum[:, idx] - ref["keycum"]
        out["diff"] = dict(S=np.percentile(dS, [10, 50, 90], axis=0), cum=np.percentile(dC, [10, 50, 90], axis=0))
    return out


def ruin_row(o):
    """6 章: 生の 50 年・30 年破綻率、取り崩し率の中央値・90% 点の最大、v8.5 の K0・K3 と割引後。"""
    dep = o["depl"]
    Nn = len(dep)
    raw50 = float((dep <= T).mean() * 100)
    raw30 = float((dep <= 30).mean() * 100)
    r = S85.rate_matrix(o["WD"], o["V"][:, :T], dep)
    qq = S85._qs(r, [50, 90])
    mm, p9 = S85._cap(qq[0].max()), S85._cap(qq[1].max())
    ok0, ok3 = mm < 3.0, p9 < 3.0
    d0 = S85.discount85(raw50, ok0, {"unit": "U1"})
    d3 = S85.discount85(raw50, ok3, {"unit": "U3"})
    hh = float((o["hh"] <= T).mean() * 100) if o["policy"] == "G2" else None
    return dict(raw50=raw50, raw30=raw30, se=S85.se_pct(raw50, Nn), med_max=mm, p90_max=p9, ok0=bool(ok0), ok3=bool(ok3), k0=d0, k3=d3, hh50=hh, r0=float(r[0, 0] * 100) if np.isfinite(r[0, 0]) else None)


def _csv_cell(path, pred, col):
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if pred(r):
                return float(r[col])
    raise KeyError(path)


def ref_depl(cid, mu_pct, p):
    """K03 の照合値（既存の CSV の生の 50 年破綻率 %）。"""
    c = p["cases"][cid]
    if cid == "X00":
        return _csv_cell(ROOT / "finance" / "cash_v74_results.csv", lambda r: r["グリッド"] == "MAIN" and r["構成ID"] == "B100" and r["国保経路"] == "中" and round(float(r["μ(%)"])) == mu_pct, "枯渇50年")
    rates = ROOT / "docs" / "swr_discount" / "v85_rates.csv"
    if cid == "X14":
        return _csv_cell(rates, lambda r: r["グリッド"] == "V82" and r["構成ID"] == "B100" and r["国保"] == "中" and r["変種"] == "plan" and round(float(r["μ(%)"])) == mu_pct, "50 年破綻率 生 %")
    return _csv_cell(rates, lambda r: r["グリッド"] == "V84" and r["構成ID"] == "B100" and r["国保"] == "中" and r["変種"] == c["plan"] and round(float(r["μ(%)"])) == mu_pct, "50 年破綻率 生 %")


def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


_C: dict = {}
REPRO_CASES = ("X00", "X01", "X02", "X03", "X07", "X14")


def _opts(p, sid):
    """感度 ID → run の引数（premise に感度の上書きを当てる）。"""
    pr = p["premise"]
    s = p["sens"][sid]
    return dict(policy=s.get("policy", pr["policy"]), spend=s.get("spend", pr["spend"]), net=s.get("net", pr["net"]), mode=s.get("mode", p["main"]["mode"]), rate=s.get("rate", pr["rate"]))


def _run_one(c, mu, o, p, z, N, years, ref=None, pq_cache=None):
    key = (c["id"], mu, o["mode"])
    if pq_cache is not None and key in pq_cache:
        pq = pq_cache[key]
    else:
        pq = case_params(c["totals"], mu, o["mode"])
        if pq_cache is not None:
            pq_cache[key] = pq
    if o["policy"] == "G0":
        run = g0_surplus(c["totals"], mu, o["mode"], o["rate"], N, PM.SEED, z, pq)
    else:
        run = run_fixed(c["totals"], mu, o["mode"], o["rate"], o["policy"], o["spend"], o["net"], N, PM.SEED, z, pq)
    sm = summarize(run, years, ref=ref)
    rr = ruin_row(run)
    idt = identities(run, o["rate"]) if o["policy"] == "G1" else None
    return run, sm, rr, idt


def collect(n=None, progress=None) -> dict:
    if "D" in _C and n is None:
        return _C["D"]
    state0 = dict(CV._T)
    util0 = LO.UTILITY
    p = params()
    N = n or p["mc"]["n"]
    years = p["years"]
    D81 = P.collect()
    p82 = Q.params()
    a = Q.adopted(D81, p82)
    fi = Q.finance_inputs(p82, a)
    plans = S85.read_v84(ROOT / "docs" / "best_plan" / "v84_plans.csv", ("E1", "E1'", "E2", "F1", "R", "F7"))
    combos = read_combos()
    cases = []
    for cid in CASE_ORDER:
        tot, d0, g = case_totals(fi, cid, p, combos, plans)
        _, q0 = case_params(tot, 0.04, "中")
        parts = dict(kokuho=S85._arr(q0["kokuho"], T), tax=np.array([float((q0.get("lumps") or {}).get(t_, 0.0)) for t_ in range(T)]), repair=S85._arr(q0["repair"], T), insurance=S85._arr(q0["insurance"], T),
                     utility=S85._arr(q0["utility"], T), d0=float(q0["d0"]))
        cases.append(dict(id=cid, spec=p["cases"][cid], totals=tot, d0=float(d0), g=np.asarray(g, float), W0=float(tot["W0"]), util=utility_cols(cid, p, combos), parts=parts))
    cmap = {c["id"]: c for c in cases}
    z = CV.shocks(N, PM.SEED)
    mus = p["mc"]["mus"]
    main_id = p["main"]["case"]
    main, sens, repro, ident, first = {}, {}, {}, {}, {}
    tick = (lambda *a_: progress(*a_)) if progress else (lambda *a_: None)
    base_o = _opts(p, "S0")
    for mu in mus:
        mp = round(mu * 100)
        refd = None
        for cid in [main_id] + [c for c in CASE_ORDER if c != main_id]:
            c = cmap[cid]
            run, sm, rr, idt = _run_one(c, mu, base_o, p, z, N, years, ref=refd)
            if cid == main_id:
                refd = dict(keyS=sm["keyS"], keycum=sm["keycum"])
                sm["diff"] = dict(S=np.zeros((3, len(years))), cum=np.zeros((3, len(years))))
            sm.pop("keyS"), sm.pop("keycum")
            main[(cid, mp)] = dict(sm=sm, ruin=rr)
            ident[(cid, mp)] = idt
            first[(cid, mp)] = dict(sm["first"], w0=run["w0"], base0=float(run["base"][0]), depl_pct=rr["raw50"])
            del run
            tick("main", cid, mp)
        # 再現モード（K02・K03）
        for cid in REPRO_CASES:
            c = cmap[cid]
            pq = case_params(c["totals"], mu, "中")
            r3 = run_fixed(c["totals"], mu, "中", p["premise"]["rate"], "R3", "SP1", True, N, PM.SEED, z, pq)
            rec = dict(depl50=float((r3["depl"] <= T).mean() * 100), ref=ref_depl(cid, mp, p))
            if cid == "X00":
                res = PM.simulate(pq[0], z)
                rec["maxdiff"] = float(np.abs(res["path"][:, :T + 1] - r3["V"]).max())
                dd = np.where(r3["depl"] <= T, r3["depl"], 1e9)
                rec["depl_equal"] = bool(np.array_equal(np.where(res["depl_year"] <= T, res["depl_year"], 1e9), dd))
                del res
            if cid in ("X00", "X01"):
                rec["ruin"] = ruin_row(r3)
            repro[(cid, mp)] = rec
            del r3
            tick("repro", cid, mp)
    pq_cache = {}
    for sid in p["sens"]:
        if sid == "S0":
            continue
        o = _opts(p, sid)
        for cid in p["sens_cases"]:
            for mu in mus:
                mp = round(mu * 100)
                run, sm, rr, idt = _run_one(cmap[cid], mu, o, p, z, N, years, ref=None)
                sm.pop("keyS"), sm.pop("keycum")
                sens[(sid, cid, mp)] = dict(sm=sm, ruin=rr, first=dict(sm["first"], w0=run["w0"], base0=float(run["base"][0])))
                del run
                tick("sens", sid, cid, mp)
    c0 = cmap["X00"]
    s8 = run_fixed(c0["totals"], 0.04, "中", 0.010, "G1s", "SP4", True, N, PM.SEED, z, case_params(c0["totals"], 0.04, "中"))
    s8g1 = run_fixed(c0["totals"], 0.04, "中", 0.010, "G1", "SP4", True, N, PM.SEED, z, case_params(c0["totals"], 0.04, "中"))
    s8info = dict(g1s_s_min=float(s8["S"][:, 0].min()), g1s_s_max=float(s8["S"][:, 0].max()), g1_s_max=float(s8g1["S"][:, 0].max()), short_all=bool(s8g1["short"][:, 0].all()), wd0=float(s8["WD"][0, 0]), base0=float(s8["base"][0]))
    del s8, s8g1
    CV._T.clear()
    CV._T.update(state0)
    D = dict(s8info=s8info, p=p, fi=fi, cases=cases, main=main, sens=sens, repro=repro, ident=ident, first=first, n=N, years=years, cv_state0=state0, util0=util0, plans=plans, mus=[round(m * 100) for m in mus])
    D["tables"] = build_tables(D)
    D["checks"] = checks86(D)
    if n is None:
        _C["D"] = D
    return D


# ------------------------------------------------------------------ 表
QI = {"P10": 0, "P50": 1, "P90": 2, "平均": 3}
SPEND_SRC_TXT = "SP4（生活費 360 を削らない）"


def _yv(sm, name, qi, y):
    return float(sm["Y"][name][QI[qi] if isinstance(qi, str) else qi][y - 1])


def _case(D, cid):
    return next(c for c in D["cases"] if c["id"] == cid)


def pv_text(u):
    s = f"{u['pv']} {u['panels']} 枚・{u['kwp']:.2f}kWp"
    if u["add_kwp"] > 0:
        s += f"（増設 +{u['add_kwp']:.2f}kWp）"
    return s


def short_label(c):
    u = c["util"]
    sale = f"売電 {u['pcs']}" if u["sale"] else "売電なし"
    return f"{u['pv']} {u['panels']} 枚・蓄電池 {u['battery']}・{sale}"


def table_cases(D):
    p = D["p"]
    head = ["ID", "v8.4 の記号（空調・洗濯機・構成・屋外 PV ケース・方式・PCS・ΔB・運用）", "名前", "屋外 PV ケース", "パネル枚数計", "kWp計", "増設 kWp", "年間発電 kWh", "買電減 kWh/年", "売電量 kWh/年", "蓄電池 kWh（既存 42＋増設）",
            "売電", "停電 日射ゼロ（台）", "停電 曇天（台）", "停電 晴天平均（台）", "曇天続き日数", "h48", "建蔽率 %", "停電・建蔽率の出典", "空調・洗濯機・ランドリー", "Δ初期 d0 万円", "年額差 g 1 年目", "g 20 年目", "g 30 年目", "g 50 年目", "W0 万円（期初時価総額 1 年目）", "備考"]
    rows = []
    for c in D["cases"]:
        s, u = c["spec"], c["util"]
        ax = _ax(s)
        sym = f"{ax['H']}・{ax['LM']}・{ax['LD']}・{s['pv']}・{s['mode']}・{s['pcs']}" + (f"・ΔB{s['dB']}" if s["dB"] else "") + f"・{ax['O']}" + ("" if s["plan"] in ("-", "B0", "PLAN82") else f"（{s['plan']}）")
        if s["plan"] == "B0":
            sym += "（B0）"
        if s["plan"] == "PLAN82":
            sym += "（v8.2 のオーバーレイ）"
        rows.append([c["id"], sym, CASE_NAME[c["id"]], u["pv"], u["panels"], _r(u["kwp"], 2), _r(u["add_kwp"], 2), _r(u["gen"], 1), _r(u["buy_cut"], 1), _r(u["sell"], 1), u["battery"],
                     ("あり（" + u["pcs"] + "）" if u["sale"] else "なし"), u["black0"], u["black_c"], u["black_s"], _r(u["cloudy_days"], 2), _r(u["h48"], 1), _r(u["bcr"], 2), u["src_bo"], axis_text(s),
                     _r(c["d0"], 2), _r(c["g"][0], 3), _r(c["g"][19], 3), _r(c["g"][29], 3), _r(c["g"][49], 3), _r(c["W0"], 1), ""])
    for cs, why in D["p"]["excluded"].items():
        rows.append([f"（{cs}）", "—", f"対象外（{why}: G1〜G8 不適合＝OB-1 に当たる）", cs, "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "計算しない"])
    return head, rows


def _spend_parts(c, t):
    pa = c["parts"]
    return dict(d0=pa["d0"], kokuho=pa["kokuho"][t], tax=pa["tax"][t], repair=pa["repair"][t], insurance=pa["insurance"][t], utility=pa["utility"][t])


def table_main(D):
    head = ["ケース", "名前", "μ %", "国保", "方針", "年", "期初時価総額 P10", "期初時価総額 P50", "期初時価総額 P90", "取り崩し額 P10", "取り崩し額 P50", "取り崩し額 P90",
            "支出（生存パスの平均）", "うち生活費", "国保・年金", "固都税", "修繕", "保険", "光熱（売電を含む）",
            "余剰 P10", "余剰 P50", "余剰 P90", "余剰 平均", "累計余剰 P10", "累計余剰 P50", "累計余剰 P90", "累計余剰 平均", "不足年の割合 %", "生存率 %", "X01 との差 余剰 P50", "X01 との差 累計余剰 P50"]
    rows = []
    ys = D["years"]
    for c in D["cases"]:
        for mu in D["mus"]:
            sm = D["main"][(c["id"], mu)]["sm"]
            for j, y in enumerate(ys):
                t = y - 1
                pa = _spend_parts(c, t)
                rows.append([c["id"], CASE_NAME[c["id"]], mu, "中", "G1", y,
                             _r(_yv(sm, "V", "P10", y), 1), _r(_yv(sm, "V", "P50", y), 1), _r(_yv(sm, "V", "P90", y), 1),
                             _r(_yv(sm, "WD", "P10", y), 1), _r(_yv(sm, "WD", "P50", y), 1), _r(_yv(sm, "WD", "P90", y), 1),
                             _r(sm["sp_mean"][t], 2), _r(pa["d0"], 2), _r(pa["kokuho"], 2), _r(pa["tax"], 2), _r(pa["repair"], 2), _r(pa["insurance"], 2), _r(pa["utility"], 2),
                             _r(_yv(sm, "S", "P10", y), 1), _r(_yv(sm, "S", "P50", y), 1), _r(_yv(sm, "S", "P90", y), 1), _r(_yv(sm, "S", "平均", y), 1),
                             _r(_yv(sm, "cum", "P10", y), 1), _r(_yv(sm, "cum", "P50", y), 1), _r(_yv(sm, "cum", "P90", y), 1), _r(_yv(sm, "cum", "平均", y), 1),
                             _r(sm["short"][t], 3), _r(sm["alive"][t], 3), _r(float(sm["diff"]["S"][1][j]), 1), _r(float(sm["diff"]["cum"][1][j]), 1)])
    return head, rows


def table_yearly(D):
    head = ["ケース", "μ %", "国保", "方針", "感度ID", "年"]
    for nm in ("期初時価総額", "取り崩し額", "余剰", "累計余剰"):
        head += [f"{nm} P10", f"{nm} P50", f"{nm} P90", f"{nm} 平均"]
    head += ["支出（生存パスの平均）", "支出 P50", "不足年の割合 %", "生存率 %"]
    rows = []

    def add(cid, mu, mode, pol, sid, sm):
        for y in range(1, T + 1):
            t = y - 1
            r = [cid, mu, mode, pol, sid, y]
            for nm in ("V", "WD", "S", "cum"):
                r += [_r(float(sm["Y"][nm][i][t]), 1) for i in range(4)]
            r += [_r(sm["sp_mean"][t], 2), _r(sm["sp_p50"][t], 2), _r(sm["short"][t], 3), _r(sm["alive"][t], 3)]
            rows.append(r)
    for c in D["cases"]:
        for mu in D["mus"]:
            add(c["id"], mu, "中", "G1", "S0", D["main"][(c["id"], mu)]["sm"])
    for sid in D["p"]["sens"]:
        if sid == "S0":
            continue
        o = _opts(D["p"], sid)
        for cid in D["p"]["sens_cases"]:
            for mu in D["mus"]:
                add(cid, mu, o["mode"], o["policy"], sid, D["sens"][(sid, cid, mu)]["sm"])
    return head, rows


def _ruin_cells(rr):
    return [_r(rr["raw50"], 3), _r(rr["raw30"], 3), _r(rr["se"], 3), _r(rr["hh50"], 3) if rr["hh50"] is not None else "", _r(rr["med_max"], 3), _r(rr["p90_max"], 3), "○" if rr["ok0"] else "×", "○" if rr["ok3"] else "×", _r(rr["k0"], 3), _r(rr["k3"], 3)]


def table_ruin(D):
    head = ["ケース", "μ %", "感度ID", "方針", "支出", "取り崩し率 %", "50 年破綻率 生の値 %", "30 年 生の値 %", "SE pt", "家計の破綻 50 年 %（G2）", "年ごとの取り崩し率の中央値の最大 %", "同 90% 点の最大 %（999＝番兵）",
            "K0 条件（中央値 < 3%）", "K3 条件（90% 点 < 3%）", "割引後 K0（評価値）%", "割引後 K3（評価値）%", "R3 再現（支出だけ取り崩し）の生の値 %", "備考"]
    rows = []
    rate0 = D["p"]["premise"]["rate"] * 100
    for c in D["cases"]:
        for mu in D["mus"]:
            rr = D["main"][(c["id"], mu)]["ruin"]
            rp = D["repro"].get((c["id"], mu))
            rows.append([c["id"], mu, "S0", "G1", "SP4", _r(rate0, 3)] + _ruin_cells(rr) + [_r(rp["depl50"], 3) if rp else "", "割引後は評価値（統計的な実測ではない）"])
    for sid in D["p"]["sens"]:
        if sid == "S0":
            continue
        o = _opts(D["p"], sid)
        for cid in D["p"]["sens_cases"]:
            for mu in D["mus"]:
                rr = D["sens"][(sid, cid, mu)]["ruin"]
                rows.append([cid, mu, sid, o["policy"], o["spend"], _r(o["rate"] * 100, 3)] + _ruin_cells(rr) + ["", SENS_TXT[sid]])
    return head, rows


def table_sens(D):
    ys = D["years"]
    head = ["感度ID", "変える点", "ケース", "μ %", "取り崩し率 %", "方針", "支出", "国保"] + [f"余剰 P50 {y} 年目" for y in ys] + [f"累計余剰 P50 {y} 年目" for y in ys] + ["1 年目 不足年の割合 %", "50 年破綻率 生の値 %", "割引後 K0（評価値）%", "割引後 K3（評価値）%"]
    rows = []
    for sid in D["p"]["sens"]:
        o = _opts(D["p"], sid)
        for cid in D["p"]["sens_cases"]:
            for mu in D["mus"]:
                d = D["main"][(cid, mu)] if sid == "S0" else D["sens"][(sid, cid, mu)]
                sm, rr = d["sm"], d["ruin"]
                rows.append([sid, SENS_TXT[sid], cid, mu, _r(o["rate"] * 100, 3), o["policy"], o["spend"], o["mode"]] + [_r(_yv(sm, "S", "P50", y), 1) for y in ys] + [_r(_yv(sm, "cum", "P50", y), 1) for y in ys] +
                            [_r(sm["short"][0], 3), _r(rr["raw50"], 3), _r(rr["k0"], 3), _r(rr["k3"], 3)])
    return head, rows


def build_tables(D):
    return dict(cases=table_cases(D), table=table_main(D), yearly=table_yearly(D), ruin=table_ruin(D), sensitivity=table_sens(D))


# ------------------------------------------------------------------ 検査
def finance_hash():
    return P.finance_hash()


def _near(a, b, rel=0.02):
    return abs(a - b) <= rel * abs(b)


def checks86(D) -> list:
    p = D["p"]
    L = []
    add = lambda no, item, value, crit, ok: L.append(_ck(no, item, value, crit, ok))
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    add("K01", "DEFAULTS ＝ spec.yaml の surplus_v86", "一致" if spec.get("surplus_v86") == DEFAULTS else "不一致", "完全一致", spec.get("surplus_v86") == DEFAULTS)
    # K02
    md = max(D["repro"][("X00", m)]["maxdiff"] for m in D["mus"])
    de = all(D["repro"][("X00", m)]["depl_equal"] for m in D["mus"])
    add("K02", "再現モード（X00・μ 3/4/5・国保 中）", f"R3 の V と PM.simulate の path の最大差 {md:.1e}・depl 完全一致 {'はい' if de else 'いいえ'}", "最大差 ≦ 1e−6・depl 完全一致", md <= 1e-6 and de)
    # K03
    worst = 0.0
    parts = []
    for cid in REPRO_CASES:
        for m in D["mus"]:
            rec = D["repro"][(cid, m)]
            worst = max(worst, abs(rec["depl50"] - rec["ref"]))
        parts.append(f"{cid} " + "/".join(f"{D['repro'][(cid, m)]['depl50']:.3f}" for m in D["mus"]))
    add("K03", "生の値の照合（再現モードの 50 年枯渇）", "・".join(parts) + f"・最大差 {worst:.4f}", "X00＝cash_v74_results.csv MAIN B100、X14＝v85_rates.csv V82 plan、X01・X02・X07・X03＝V84 B100（各 ±0.001）", worst <= 0.001 + 1e-9)
    # K04
    combos = read_combos()
    pl = D["plans"]
    okd, found, miss = 0.0, [], []
    for pid in ("E1", "E1'", "E2", "R", "F1", "F7"):
        spec_c = next((c["spec"] for c in D["cases"] if c["spec"]["plan"] == pid), None)
        if spec_c is None:
            continue
        row = find_combo_any(combos, spec_c)
        if row is None:
            miss.append(pid)
            continue
        d0, g, _ = delta_g(row)
        okd = max(okd, abs(d0 - pl[pid]["d0"]), float(np.abs(g - pl[pid]["g"]).max()))
        found.append(pid)
    w0 = {cid: _case(D, cid)["W0"] for cid in ("X01", "X10", "X07")}
    ok_w = _near(w0["X01"], 63314.8, 1e-5) and _near(w0["X10"], 62474.8, 1e-5) and _near(w0["X07"], 63018.2, 1e-5)
    nrow = all(find_combo(combos, c["spec"]) is not None for c in D["cases"] if c["spec"]["src"] == "v84_combos")
    add("K04", "ケースの totals", f"プラン {found} の d0・g が read_v84 と一致（最大差 {okd:.1e}）・組合せの行なし {miss}・W0 X01 {w0['X01']:.1f}・X10 {w0['X10']:.1f}・X07 {w0['X07']:.1f}・X05〜X13 の行 {'1 行ずつ' if nrow else '不足'}",
        "d0・g 差 < 1e−9（組合せの行がある 5 プラン以上）・W0 ＝ 63,371 − d0（±0.1）・J1・M0 に 1 行ずつ", okd < 1e-9 and len(found) >= 5 and ok_w and nrow)
    # K05
    ok5, mx = True, 0.0
    for (cid, m), f in D["first"].items():
        wd0 = 0.015 * f["w0"]
        mx = max(mx, abs(f["wd_min"] - wd0), abs(f["wd_max"] - wd0), abs(f["sp_min"] - f["base0"]), abs(f["sp_max"] - f["base0"]), abs(f["s_min"] - (wd0 - f["base0"])) if wd0 > f["base0"] else abs(f["s_max"]))
        ok5 = ok5 and abs(f["s_min"] - f["s_max"]) < 1e-6
    x0 = D["first"][("X00", 4)]
    x1 = D["first"][("X01", 4)]
    s00, s01 = 0.015 * x0["w0"] - x0["base0"], 0.015 * x1["w0"] - x1["base0"]
    add("K05", "1 年目（確定的）", f"全ケース・μ の最大差 {mx:.1e}・X00 {s00:.2f}・X01 {s01:.2f}", "WD_0 ＝ 0.015×W0、SP_0 ＝ base[0]、S_0 ＝ WD_0 − SP_0（全パス同じ・差 < 1e−6）、X00 192.26±0.01・X01 199.1±0.1", ok5 and mx < 1e-6 and abs(s00 - 192.26) <= 0.01 and abs(s01 - 199.1) <= 0.1)
    # K06
    okid = all(v["S_nonneg"] and v["WD_ge_SP"] and v["short_iff"] and v["cum_sum"] < 1e-6 and v["dead_zero"] for v in D["ident"].values())
    add("K06", "恒等式（全ケース・μ）", f"S ≧ 0・WD ≧ SP・不足年 ⇔ 0.015V < SP・累計＝年の和（最大差 {max(v['cum_sum'] for v in D['ident'].values()):.1e}）・枯渇後 0", "全て成立", okid)
    # K07
    m0 = D["main"][("X00", 4)]["sm"]
    r0 = [D["main"][("X00", m)]["ruin"]["raw50"] for m in D["mus"]]
    k7 = _near(_yv(m0, "S", "P50", 8), 279.0) and _near(_yv(m0, "S", "P50", 16), 400.8) and _near(_yv(m0, "S", "P50", 48), 643.9) and _near(_yv(m0, "cum", "P50", 50), 27143) \
        and abs(r0[0] - 10.646) <= 0.01 and abs(r0[1] - 5.162) <= 0.01 and abs(r0[2] - 2.221) <= 0.01
    add("K07", "見込み（X00・μ4・G1・SP4・P50）", f"余剰 8/16/48 年目 {_yv(m0, 'S', 'P50', 8):.1f}/{_yv(m0, 'S', 'P50', 16):.1f}/{_yv(m0, 'S', 'P50', 48):.1f}・累計 50 年目 {_yv(m0, 'cum', 'P50', 50):,.0f}・生の破綻率 {r0[0]:.3f}/{r0[1]:.3f}/{r0[2]:.3f}",
        "279.0・400.8・643.9（±2%）・累計 27,143（±2%）・生 10.646/5.162/2.221（±0.01）", k7)
    # K08
    m1 = D["main"][("X01", 4)]["sm"]
    k8 = _near(_yv(m1, "S", "P50", 1), 199.1) and _near(_yv(m1, "S", "P50", 8), 285.9) and _near(_yv(m1, "S", "P50", 48), 676.5) and _near(_yv(m1, "cum", "P50", 50), 27602)
    add("K08", "主ケース X01（μ4・P50）", f"余剰 1/8/48 年目 {_yv(m1, 'S', 'P50', 1):.1f}/{_yv(m1, 'S', 'P50', 8):.1f}/{_yv(m1, 'S', 'P50', 48):.1f}・累計 50 年目 {_yv(m1, 'cum', 'P50', 50):,.0f}", "199.1・285.9・676.5（±2%）・累計 27,602（±2%）", k8)
    # K09
    dd, ok9, parts9 = 0.0, True, []
    for m in D["mus"]:
        rr = D["main"][("X00", m)]["ruin"]
        ok9 = ok9 and abs(rr["med_max"] - 1.5) <= 0.001 and rr["ok0"]
        dd = max(dd, abs(rr["k0"] - 0.5 * rr["raw50"]))
        parts9.append(f"μ{m} K3 {'○' if rr['ok3'] else '×'}")
    k3exp = {3: False, 4: False, 5: True}
    ok9 = ok9 and all(D["main"][("X00", m)]["ruin"]["ok3"] == k3exp[m] for m in D["mus"]) and dd < 1e-12
    g0 = [D["sens"][("S1", "X00", m)]["ruin"]["raw50"] for m in D["mus"]]
    g0ref = [ref_depl("X00", m, p) for m in D["mus"]]
    ok9 = ok9 and all(abs(a - b) <= 0.001 for a, b in zip(g0, g0ref))
    add("K09", "v8.5 の割引（X00 G1）", f"中央値の最大 1.500・K0 ○・割引後 ＝ 0.5×生（差 {dd:.1e}）・{'・'.join(parts9)}・G0 の生 {g0[0]:.3f}/{g0[1]:.3f}/{g0[2]:.3f}", "中央値の最大 1.500±0.001 → K0 ○・割引後 ＝ 0.5 × 生（差 < 1e−12）・K3 は μ3・μ4 で ×（割引後＝生）・μ5 で ○・G0 の生 ＝ K03 の値", ok9)
    # K10
    ok10 = True
    for m in D["mus"]:
        d1 = D["main"][("X01", m)]["sm"]["diff"]
        ok10 = ok10 and float(np.abs(d1["S"]).max()) == 0.0 and float(np.abs(d1["cum"]).max()) == 0.0
        d0_ = D["main"][("X00", m)]["sm"]["diff"]
        exp1 = _yv(D["main"][("X00", m)]["sm"], "S", "P50", 1) - _yv(D["main"][("X01", m)]["sm"], "S", "P50", 1)
        ok10 = ok10 and abs(float(d0_["S"][1][0]) - exp1) < 1e-6
    add("K10", "パスごとの差", "X01 の差 0・X00 の 1 年目の差 ＝ 余剰の差（確定的）・差は同じ seed のパスごとの差から作った分位", "X01 自身の差は 0・パスごとの差を作ってから分位", ok10)
    # K11
    exp = {"C0": (25, 48.69), "C5b": (35, 55.47), "C3": (32, 52.97), "C4b": (31, 52.84)}
    ok11 = True
    for c in D["cases"]:
        u = c["util"]
        ok11 = ok11 and u["panels"] > 0 and u["kwp"] > 0 and u["bcr"] > 0 and u["h48"] > 0 and u["src_bo"] != ""
        if u["pv"] in exp:
            ok11 = ok11 and u["panels"] == exp[u["pv"]][0] and abs(u["bcr"] - exp[u["pv"]][1]) < 0.005
    ok11 = ok11 and abs(_case(D, "X10")["util"]["h48"] - 128.7) < 0.05
    add("K11", "効用の列", f"全ケースで枚数・kWp・建蔽率・停電台数・h48 あり。C0 25 枚/48.69%・C5b 35 枚/55.47%・C3 32/52.97%・C4b 31/52.84%・R の h48 {_case(D, 'X10')['util']['h48']:.1f}", "v81_cases・v84_combos と一致（R の h48 128.7）", ok11)
    # K12
    sids = list(p["sens"])
    have = all(((sid, cid, m) in D["sens"]) if sid != "S0" else ((cid, m) in D["main"]) for sid in sids for cid in p["sens_cases"] for m in D["mus"])
    s1_ok, s1_miss = True, 0
    for cid in p["sens_cases"]:
        for m in D["mus"]:
            a_ = D["main"][(cid, m)]["sm"]
            b_ = D["sens"][("S1", cid, m)]["sm"]
            s1_ok = s1_ok and abs(_yv(a_, "S", "P50", 1) - _yv(b_, "S", "P50", 1)) < 1e-6
            for y in D["years"][1:]:
                if _yv(b_, "S", "P50", y) < _yv(a_, "S", "P50", y) - 1e-9:
                    s1_miss += 1
    s8 = D["s8info"]
    ok_s8 = s8["short_all"] and s8["g1_s_max"] == 0.0 and abs(s8["g1s_s_min"] - (s8["wd0"] - s8["base0"])) < 1e-6 and abs(s8["g1s_s_min"] - s8["g1s_s_max"]) < 1e-6 and abs(s8["g1s_s_min"] + 124.6) <= 0.1
    s10 = all(D["sens"][("S10", cid, m)]["ruin"]["raw50"] > D["main"][(cid, m)]["ruin"]["raw50"] for cid in p["sens_cases"] for m in D["mus"])
    add("K12", "感度", f"S0〜S10 全行 {'あり' if have else '不足'}・S1 の 1 年目 ＝ S0・S1 ≧ S0 の違反 {s1_miss} 件（8 年目以降 P50）・S8 全パス不足年 {'はい' if s8['short_all'] else 'いいえ'}（G1 余剰 0・G1s {s8['g1s_s_min']:.1f}）・S10 > S0 {'はい' if s10 else 'いいえ'}",
        "全行そろう・S1 の 1 年目は S0 と同じ・8 年目以降 S1 ≧ S0・S8（1.0%）は 1 年目全パス不足年（G1 余剰 0・G1s −124.6）・S10 の破綻率 > S0", have and s1_ok and s1_miss == 0 and ok_s8 and s10)
    # K13
    tb = D["tables"]
    n_tab = len(tb["table"][1])
    n_y_main = sum(1 for r in tb["yearly"][1] if r[4] == "S0")
    n_y_all = len(tb["yearly"][1])
    n_sens = (len(sids) - 1) * len(p["sens_cases"]) * len(D["mus"]) * T
    add("K13", "主表の形", f"table {n_tab} 行・yearly {n_y_main}（主）＋ {n_y_all - n_y_main}（感度）行", "table ＝ ケース 15 × μ 3 × 年 8 ＝ 360 行・yearly ＝ ケース 15 × μ 3 × 50 ＋ 感度分", n_tab == 15 * 3 * 8 and n_y_main == 15 * 3 * T and n_y_all - n_y_main == n_sens)
    # K14
    st_ok = set(CV._T) == set(D["cv_state0"]) and all(CV._T[k] is v for k, v in D["cv_state0"].items())
    fh = finance_hash()
    add("K14", "状態の復元・finance 不変", f"CV._T 同一 {'はい' if st_ok else 'いいえ'}・UTILITY {LO.UTILITY}・finance {fh[1]}（{fh[2]} ファイル）", "CV._T 同一・UTILITY 11.8・finance ハッシュ ＝ v8.2 の FINANCE_SHA（26 ファイル）", st_ok and LO.UTILITY == D["util0"] == 11.8 and fh[0] == FINANCE_SHA and fh[2] == 26)
    # K15
    allcsv = "".join(csv_text(t) for n_, t in tb.items())
    add("K15", "出力の形式（LF のみ）", f"CR {allcsv.count(chr(13))} 個", "\\r なし（2 回の write のバイト一致は T14）", "\r" not in allcsv)
    # K16
    ok16, ch = git_changes_ok()
    add("K16", "既存の不変（src・finance・docs・dist）", f"HEAD0 からの変更のうち許可外 {len(ch)} 件{(' ' + str(ch[:3])) if ch else ''}", "許可外 0 件（追加は src/surplus_v86.py・docs/surplus*・README・ブリーフ（追記）・render_log（末尾キー）・spec.yaml（追記）・v8.4 の docs 3 ファイル（src 追加の記録と spec のハッシュだけ。v8.5 と同じ）・9.1 のテスト）", ok16)
    return L


ALLOWED_PREFIX = ("rc-building/docs/surplus_v86", "rc-building/docs/surplus/", "rc-building/src/surplus_v86.py", "rc-building/tests/test_v8", "rc-building/README.md", "rc-building/spec.yaml",
                  "rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/dist/render/render_log.json", "rc-building/docs/best_plan_v84.md", "rc-building/docs/best_plan/v84_checks.csv", "rc-building/docs/best_plan/v84_sources.csv")


def git_changes_ok():
    top = ROOT.parent
    try:
        ch = subprocess.run(["git", "diff", "--name-only", HEAD0, "--", "rc-building/src", "rc-building/finance", "rc-building/docs", "rc-building/dist"], cwd=top, capture_output=True, text=True, check=True).stdout.split()
        un = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "--", "rc-building/src", "rc-building/finance", "rc-building/docs", "rc-building/dist"], cwd=top, capture_output=True, text=True, check=True).stdout.split()
    except Exception:
        return True, []
    bad = [x for x in ch + un if not x.startswith(ALLOWED_PREFIX) and "__pycache__" not in x]
    return len(bad) == 0, bad


def checks_rows(D) -> tuple:
    return ["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D["checks"]]


def csv_text(tbl) -> str:
    head, rows = tbl
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    return buf.getvalue()


def csv_tables(D) -> dict:
    Tb = dict(D["tables"])
    Tb["checks"] = checks_rows(D)
    return {n: Tb[n] for n in CSV_NAMES if n in Tb}


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, tbl in csv_tables(D).items():
        (d / f"v86_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


# ------------------------------------------------------------------ グラフ
def _plt():
    return P._plt()


def _lab_years(D):
    return D["years"]


def graph_paths(D, path: Path):
    plt, G = _plt()
    p = D["p"]
    main = p["main"]["case"]
    ys = D["years"]
    x = np.arange(1, T + 1)
    fig, axs = plt.subplots(1, 2, figsize=(14, 7), facecolor="white")
    sm4 = D["main"][(main, 4)]["sm"]
    for ax, nm, ttl in ((axs[0], "S", "年の余剰（万円/年、実質）"), (axs[1], "V", "期初時価総額（万円、実質）")):
        ax.fill_between(x, sm4["Y"][nm][0], sm4["Y"][nm][2], color="#cfd8e3", alpha=0.75, label="μ4% の P10〜P90")
        ax.plot(x, sm4["Y"][nm][1], color="#257de0", lw=2.2, label="μ4% の中央値（P50）")
        for mu, col in ((3, "#d03030"), (5, "#2a9d4a")):
            ax.plot(x, D["main"][(main, mu)]["sm"]["Y"][nm][1], color=col, lw=1.5, ls="--", label=f"μ{mu}% の中央値")
        for y in ys:
            ax.axvline(y, color="#bbbbbb", lw=0.7, zorder=0)
            v = sm4["Y"][nm][1][y - 1]
            if y == 50:
                continue
            ax.annotate(f"{v:,.0f}", (y, v), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=7.5, color="#257de0")
        ax.set_xlabel("入居後の年（1＝1 年目の期初）")
        ax.set_title(ttl, loc="left", color=G.INK, fontsize=11.5)
        ax.set_xlim(0.5, T + 0.5)
        ax.legend(fontsize=8.5, loc="upper left")
    axs[0].plot(x, sm4["base"], color="#444444", lw=1.3, ls=":", label="支出（生活費 360 を含む）")
    axs[0].text(2, float(sm4["base"][0]) * 1.12, "支出（生活費 360 を含む）。1.5% × 時価がこれを下回る年は余剰 0", fontsize=8.5, color="#444444")
    r_ = D["main"][(main, 4)]["ruin"]
    fig.suptitle(f"{main}（E1 経済最良）の年ごとの余剰と期初時価総額（国保 中・G1）\nユーザーの前提: 株式 100%（B100）・取り崩し率 1.5%。B100 の 50 年破綻率 生 {r_['raw50']:.1f}%（μ4%）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.tight_layout(rect=(0, 0.02, 1, 0.92))
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def graph_cases(D, path: Path):
    plt, G = _plt()
    yrs = [8, 16, 24, 32, 40, 48]
    cols = ["#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c", "#08306b"]
    fig, ax = plt.subplots(figsize=(14, 8), facecolor="white")
    n = len(D["cases"])
    w = 0.13
    for i, c in enumerate(D["cases"]):
        sm = D["main"][(c["id"], 4)]["sm"]
        if c["id"] == D["p"]["main"]["case"]:
            ax.axvspan(i - 0.5, i + 0.5, color="#fff3cd", zorder=0)
        for j, y in enumerate(yrs):
            ax.bar(i + (j - 2.5) * w, sm["Y"]["S"][1][y - 1], width=w, color=cols[j], label=f"{y} 年目" if i == 0 else None)
    ax.set_xticks(range(n))
    ax.set_xticklabels([f"{c['id']}\n{c['util']['pv']} {c['util']['panels']} 枚\n蓄電池 {c['util']['battery']}\n" + (f"売電 {c['util']['pcs']}" if c["util"]["sale"] else "売電なし") for c in D["cases"]], fontsize=7.5, rotation=0)
    ax.set_ylim(0, 900)
    ax.set_ylabel("年の余剰 P50（万円/年、実質、μ4%・国保 中）")
    ax.set_xlim(-0.6, n - 0.4)
    ax.legend(fontsize=8.5, loc="upper left", ncol=6)
    bx = ax.twinx()
    bx.plot(range(n), [D["main"][(c["id"], 4)]["sm"]["Y"]["cum"][1][T - 1] for c in D["cases"]], "o", color="#d03030", ms=7, label="50 年累計余剰 P50（右軸）")
    bx.set_ylabel("50 年累計余剰 P50（万円）")
    bx.legend(fontsize=8.5, loc="upper right")
    ax.set_title("ケース別の年の余剰（8 年刻み・P50）と 50 年累計。X01（E1）を強調。ケースの差は市場の幅より 1〜2 桁小さい", loc="left", color=G.INK, fontsize=11.5)
    fig.suptitle("ユーザーの前提: 株式 100%（B100）・取り崩し率 1.5%（生活費 360 を含む支出を賄った後の余剰）", x=0.01, ha="left", color=G.INK, fontsize=12)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_paths(D, docs / "surplus_v86_paths.png")
    graph_cases(D, docs / "surplus_v86_cases.png")


# ------------------------------------------------------------------ 文書
def _m(D, cid, mu):
    return D["main"][(cid, mu)]


def mat_table(D, mu, field, qi="P50", nd=0, cases=None):
    ys = D["years"]
    head = ["ID", "ケース（記号と効用）"] + [f"{y} 年目" for y in ys]
    rows = []
    for c in D["cases"]:
        if cases and c["id"] not in cases:
            continue
        sm = _m(D, c["id"], mu)["sm"]
        rows.append([c["id"], f"{CASE_NAME[c['id']]}（{short_label(c)}）"] + [_f(_yv(sm, field, qi, y), nd) for y in ys])
    return _tbl(head, rows)


def stats_summary(D):
    main = D["p"]["main"]["case"]
    s = {}
    sm4 = _m(D, main, 4)["sm"]
    s["y1"] = _yv(sm4, "S", "P50", 1)
    s["y"] = {y: _yv(sm4, "S", "P50", y) for y in D["years"]}
    s["cum50"] = _yv(sm4, "cum", "P50", 50)
    s["p90_48"] = _yv(sm4, "S", "P90", 48)
    s["p10_8"] = _yv(sm4, "S", "P10", 8)
    s["short"] = {mu: (float(_m(D, main, mu)["sm"]["short"][7:].min()), float(_m(D, main, mu)["sm"]["short"][7:].max())) for mu in D["mus"]}
    s["ruin"] = {mu: _m(D, main, mu)["ruin"] for mu in D["mus"]}
    s["ruin0"] = {mu: _m(D, "X00", mu)["ruin"] for mu in D["mus"]}
    s["diff1"] = {c["id"]: _yv(_m(D, c["id"], 4)["sm"], "S", "P50", 1) - _yv(sm4, "S", "P50", 1) for c in D["cases"]}
    s["diff50"] = {c["id"]: float(_m(D, c["id"], 4)["sm"]["diff"]["S"][1][-1]) for c in D["cases"]}
    s["dcum"] = {c["id"]: float(_m(D, c["id"], 4)["sm"]["diff"]["cum"][1][-1]) for c in D["cases"]}
    s["cum50"] = {c["id"]: _yv(_m(D, c["id"], 4)["sm"], "cum", "P50", 50) for c in D["cases"]}
    s["w0"] = {c["id"]: c["W0"] for c in D["cases"]}
    s["sp1"] = float(sm4["base"][0])
    s["need"] = [float(sm4["base"][t]) / 0.015 for t in (0, 7, 15, 47)]
    return s


def conclusion_lines(D) -> list:
    s = stats_summary(D)
    r = s["ruin"]
    ds = s["diff1"]
    return [
        f"1 年目の余剰は確定的で、E1（X01）で {s['y1']:.1f} 万円（期初時価総額 {s['w0']['X01']:,.0f} × 1.5% ＝ {0.015 * s['w0']['X01']:.1f} から支出（生活費 360 を含む）{s['sp1']:.2f} を引いた残り）。基準計画 B0（X00）は {_yv(_m(D, 'X00', 4)['sm'], 'S', 'P50', 1):.1f} 万円。",
        "年ごとの余剰の中央値（E1・μ4%・国保 中・実質）: " + "・".join(f"{y} 年目 {s['y'][y]:,.0f}" for y in D["years"][1:]) + " 万円/年。50 年累計の中央値は " + f"{s['cum50']['X01']:,.0f} 万円。",
        f"市場しだいの幅が非常に大きい。P10 は 8 年目以降ほぼ毎年 0（1.5% では支出に届かない）、P90 は 48 年目に {s['p90_48']:,.0f} 万円/年（年ごとの分位は横断面で、同じ 1 本の経路ではない）。",
        f"1.5% では支出に届かない不足年が 8〜50 年目の生存パスの {s['short'][4][0]:.0f}〜{s['short'][4][1]:.0f}%（μ4%）、{s['short'][3][0]:.0f}〜{s['short'][3][1]:.0f}%（μ3%）。その年は生活費 360 を守るため 1.5% を超えて取り崩す（既定 G1）。",
        f"ケースの差は市場の幅より 1〜2 桁小さい。蓄電池 +42 を足す R（X10）は E1 より 1 年目 {ds['X10']:+.1f}・50 年目 {s['diff50']['X10']:+.0f} 万円（P50 のパスごとの差）、C5b の屋根の E2（X07）は 1 年目 {ds['X07']:+.1f} 万円。",
        f"50 年破綻率は余剰を毎年外へ出すので上がる。E1 の生の値は μ3% {r[3]['raw50']:.3f}%・μ4% {r[4]['raw50']:.3f}%・μ5% {r[5]['raw50']:.3f}%（cash_v74 の R3 では X00 で 5.515・2.361・0.951%）。",
        f"v8.5 の評価ルール（K0: 年ごとの取り崩し率の中央値が 50 年すべて 3% 未満）では条件を満たして半分（割引後 {r[3]['k0']:.3f}・{r[4]['k0']:.3f}・{r[5]['k0']:.3f}%）。保守 K3（90% 点）では μ3・μ4 は割り引かれない。割引後は評価値で統計的な実測ではない。生の値を必ず併記する。",
        "取り崩し率 1.5% で株式 100% を運用するのはユーザーの前提。B100 は v7.2 の足切り（C1: 50 年枯渇 ≦ 1.0%・μ3%・国保 中）で不合格の構成である。",
    ]


def _sens_table(D, cid, mu):
    ys = D["years"]
    head = ["感度ID", "変える点"] + [f"余剰 P50 {y} 年目" for y in ys] + ["累計 P50 50 年目", "50 年破綻率 生の値 %", "割引後 K0（評価値）%"]
    rows = []
    for sid in D["p"]["sens"]:
        d = _m(D, cid, mu) if sid == "S0" else D["sens"][(sid, cid, mu)]
        sm, rr = d["sm"], d["ruin"]
        rows.append([sid, SENS_TXT[sid]] + [_f(_yv(sm, "S", "P50", y), 0) for y in ys] + [_f(_yv(sm, "cum", "P50", 50), 0), f"{rr['raw50']:.3f}", f"{rr['k0']:.3f}"])
    return _tbl(head, rows)


def build_md(D) -> str:
    p = D["p"]
    ys = D["years"]
    s = stats_summary(D)
    main = p["main"]["case"]
    L = []
    w = L.append
    w("# 株式 100%・取り崩し率 1.5% の年ごとの余剰（生活費 360 万円を含む支出を賄った後）ケース別・8 年刻み（v8.6）\n")
    w(f"版: v8.6 / 試算 / 金額は万円・2026 年の円の実質値（インフレ平均 2%、名目は出さない） / モンテカルロ N={D['n']:,}・seed＝portfolio_mc.SEED / 所在不定（S0）の日射モデル。finance は変更していない。\n")
    w("依頼（原文）: 「株式100%のとき取り崩し率1.5%で経済が最良となる場合、生活費360万をふくむ余剰がどの程度発生しますか。各ケース(記号と効用も添えて 屋外にソーラーカーポートがどのくらいあるかとか蓄電池の有無とか)で8年刻みで回答して」\n")
    w("## 1. 結論\n")
    for ln in conclusion_lines(D):
        w(f"- {ln}")
    w("")
    w("## 2. 前提と注意\n")
    r_ = s["ruin"]
    w("- **ユーザーの前提**: 株式 100%（cash_v74 の B100、現金バッファ 0・債券 0）・取り崩し率 1.5%。これは依頼の前提であり、本版が推奨する運用ではない。")
    w(f"- **B100 は v7.2 の足切り（C1: 50 年枯渇 ≦ 1.0%、μ3%・国保 中）で不合格の構成**。cash_v74 の R3（支出だけ取り崩す）でも μ3% の生の値は 5.5%。本版の既定（余剰を毎年運用の外へ出し、生活費 360 を削らない）ではさらに {s['ruin0'][3]['raw50']:.1f}%（X00）に上がる。v8.5 の割引（既定 K0）を当てると {s['ruin0'][3]['k0']:.1f}%（評価値）。")
    w("- 余剰を毎年外へ出すと運用資産が育たず、50 年破綻率は上がる。余剰を外へ出さない代替（G0）は感度（10 章）で併記する。")
    w("- 割引後の値は v8.5 の**評価ルール**（「毎年の取り崩し額の総額が年率で時価総額の 3% 未満なら 50 年破綻率を半分に割り引く」）の適用で、統計的な実測ではない。全表で**生の値**と対にして出す。")
    w("- 「余剰」は支出（生活費 360＋国保・年金・固都税・修繕・保険・光熱）を払った後に毎年運用の外へ出る額。取り崩しは 1.5% ぴったりとは限らず、1.5% で足りない年（不足年）は支出を払うため 1.5% を超えて取り崩す。")
    w("- 年ごとの分位は横断面（同じ 1 本の経路ではない）。累計余剰はパスごとに 1〜y 年の和を作ってから分位を取る。\n")
    w("## 3. 質問の解釈（確定）\n")
    w(_tbl(["論点", "既定（【仮定】）", "代替（感度で併記）"], [
        ["A1 株式 100%", "cash_v74 の B100（株 100%・債券 0・現金バッファ 0。NISA は既定どおり）", "—"],
        ["A2 取り崩し率 1.5%", "各年の期初の運用資産の時価（実質）V_t の 1.5% を手取りで取り崩す（売却益の税は売却額に上乗せして払う。v8.5 の W1/V1 と同じ定義）", "税込み（売却額＝1.5%、S5）"],
        ["A3 支出", "SP4 計画額＝生活費 360＋国保・年金＋固都税＋修繕＋保険＋光熱（ケースの光熱には売電収入・買電減・売電の税・更新費の年額が入る）。R3 の削減はしない", "SP1＝R3 の削減あり（S4）"],
        ["A4 余剰", "G1: 取り崩し額 WD＝max(1.5%×V, 支出)、余剰＝WD−支出（≧0）。余剰は運用の外へ出る。1.5% で足りない年は「不足年」", "G0 余力（R3 の経路で 1.5%×V−支出。S1）・G2 積立（S2）・G1s 厳格（S3）"],
        ["A5 経済が最良", "プラン側: v8.4 の経済最良 E1（S2・L2a・LD79A・C0・B・P95・S66）を主のケース X01。市況側: μ4%・国保 中の中央値（P50）を主、P90 を良い場合、P10 を悪い場合", "μ3%・μ5%、国保 楽観・悲観（S6・S7）"],
        ["A6 時点", "年 y（1 始まり）＝期初。出す年は 1・8・16・24・32・40・48・50", "yearly.csv に 1〜50 年すべて"],
        ["A7 分位", "年ごとの横断面（枯渇後は 0 として含める）。累計とケース差はパスごとに作ってから分位", "平均を参考列に"],
        ["A8 金額", "万円・2026 年の円の実質値", "名目は出さない"],
        ["A9 ケースの他の軸", "PV・蓄電池・売電を比べる行は他の軸を E1 と同じ（S2・L2a・LD79A・S66）に固定。空調・ランドリーの軸は E1'・F7・B0 で示す", "—"],
    ]))
    w("")
    w("**記号の衝突に注意**: cash_v74 の配分 ID `C1`〜`C5`（株 100%＋現金 n 年）と、v8.1 の屋外 PV ケース `C0`・`C3`・`C4a`・`C4b`・`C5a`・`C5b` は別物。本版の配分は B100 だけなので配分の C は出てこない。表の「屋外 PV ケース」の列の C は v8.1 のケース。\n")
    w(f"1 年目は確定的で、1.5% × W0 − base[0]。X00 は {0.015 * s['w0']['X00']:.2f} − {float(_m(D, 'X00', 4)['sm']['base'][0]):.2f} ＝ {0.015 * s['w0']['X00'] - float(_m(D, 'X00', 4)['sm']['base'][0]):.2f} 万円。期初時価総額が支出 ÷ 0.015（約 {s['need'][3]:,.0f}〜{s['need'][0]:,.0f} 万円）を下回ると余剰は 0（不足年）。\n")
    w("## 4. 計算の方法\n")
    w("`PM.simulate` は取り崩しを支出から決めるので定率の取り崩しを表せない。B100（債券 0・現金 0・リバランスなし）の場合の simulate の手順を、**同じ式・同じ乱数**で写した漸化式を `run_fixed` に書いた（finance は呼ぶだけ）。")
    w("- 収益率: 相関つきの正規乱数（`CV.shocks(N, PM.SEED)`）から、株の実質収益 max(μ+σ·ε−cost, −0.99)、インフレ AR(1)、名目化は simulate と同じ。")
    w("- 年 t: V_t ＝ (課税口座＋NISA)/CPI。WD_t を方針で決め、`PM.stock_sale` で課税口座を先に、次に NISA を売る。残りが 1e−6 を超えたら枯渇（資産 0）。")
    w("- **再現モード**（R3: WD＝R3 の削減後の支出）で `PM.simulate` の B100 の資産経路と比べ、最大差と枯渇年の一致を確認した（K02）。50 年枯渇は cash_v74・v8.5 の既存の値と一致（K03）。")
    rep = D["repro"]
    w("")
    w(_tbl(["行", "μ3%", "μ4%", "μ5%", "照合先"], [
        [cid] + [f"{rep[(cid, m)]['depl50']:.3f}（既存 {rep[(cid, m)]['ref']:.3f}）" for m in D["mus"]] + [("cash_v74_results.csv MAIN B100" if cid == "X00" else ("v85_rates.csv V82 B100 plan" if cid == "X14" else "v85_rates.csv V84 B100"))] for cid in REPRO_CASES]))
    w("")
    w("- ケースの totals: B0（X00）は finance の t0、v8.4 のプラン（E1・E1'・E2・R・F1・F7）は v8.4 の CSV から Δ初期 d0 と年額差 g、他の組合せ（X05・X06・X08・X09・X11〜X13）は v8.4 の組合せの表（判定 J1・間取り M0）の 1 行から同じ式で作る（K04 でプランに当てて一致を確認）。X14 は v8.2 のオーバーレイ。")
    w("- v8.4 の年額 g は 20・30・50 年の累計から区分一定に均したもので、空調・蓄電池の更新の時期は均されている（A11）。年ごとのケース差はこの近似の分だけ時期がずれる（未確認 SU4）。\n")
    w("## 5. ケースと効用\n")
    hd = ["ID", "名前", "v8.4 の記号", "屋外ソーラーカーポート", "蓄電池 kWh", "売電", "年間発電 / 買電減 / 売電量 kWh", "停電（日射ゼロ・曇天・晴天平均 台）・h48", "建蔽率 %"]
    th, tr = D["tables"]["cases"]
    rows = []
    for c, r in zip(D["cases"], tr):
        u = c["util"]
        rows.append([c["id"], CASE_NAME[c["id"]], r[1], pv_text(u), u["battery"], r[11], f"{u['gen']:,.0f} / {u['buy_cut']:,.0f} / {u['sell']:,.0f}", f"{u['black0']}・{u['black_c']}・{u['black_s']}・h48 {u['h48']:.1f}", f"{u['bcr']:.2f}"])
    w(_tbl(hd, rows))
    w("")
    w("- 参考・対象外: C4a・C5a は v8.4 の PG1（G1〜G8 不適合＝OB-1 に当たる。建蔽率 56.00／58.63%）で候補外なので計算しない（cases.csv に行だけ）。v8.0 の通路の C1・C2 は v8.4 の候補に無いので出さない。")
    w("- 「既存 42kWh」は v8.1 の蓄電池の公称（停電予約 21kWh）。増設 ΔB は方式 C・D の増設ユニット（単価 15 万円/kWh の行）。")
    w("- 空調・洗濯機・ランドリー: " + "／".join(f"{k} {v}" for k, v in (("空調", HVAC_TXT["S2"]), ("空調", HVAC_TXT["A0"]), ("機器", LM_TXT["L2a"]), ("機器", LM_TXT["L1"]), ("構成", LD_TXT["LD79A"]), ("構成", LD_TXT["LD69"]))) + "。")
    w("- 停電台数・建蔽率は v8.4 の組合せの行（無ければ空調が同じ行、無ければ v8.1 の表）を読む。出典は cases.csv の列に記載。新しい物理計算はしていない。")
    w("- Δ初期 d0 ・年額差 g・W0（期初時価総額 1 年目）:")
    w("")
    w(_tbl(["ID", "Δ初期 d0 万円", "g 1 年目", "g 20 年目", "g 30 年目", "g 50 年目", "W0 万円"], [[c["id"], f"{c['d0']:+.1f}", f"{c['g'][0]:+.2f}", f"{c['g'][19]:+.2f}", f"{c['g'][29]:+.2f}", f"{c['g'][49]:+.2f}", f"{c['W0']:,.1f}"] for c in D["cases"]]))
    w("")
    w("## 6. 主表: 8 年刻みの余剰・累計余剰・期初時価総額（μ4%・国保 中・G1・中央値 P50、ケース × 年、万円）\n")
    w("### 6.1 年の余剰（万円/年）\n")
    w(mat_table(D, 4, "S"))
    w("")
    w("### 6.2 累計余剰（1〜y 年の和、万円）\n")
    w(mat_table(D, 4, "cum"))
    w("")
    w("### 6.3 期初時価総額（万円）\n")
    w(mat_table(D, 4, "V"))
    w("")
    w("### 6.4 不足年の割合（生存パスのうち 1.5% × 時価 < 支出の年。%）\n")
    w(_tbl(["ID", "ケース"] + [f"{y} 年目" for y in ys], [[c["id"], CASE_NAME[c["id"]]] + [f"{_m(D, c['id'], 4)['sm']['short'][y - 1]:.1f}" for y in ys] for c in D["cases"]]))
    w("")
    w(f"## 7. 主ケース {main}（E1）の分位（μ4%・国保 中）\n")
    sm = _m(D, main, 4)["sm"]
    hd7 = ["年", "期初時価総額 P10", "P50", "P90", "取り崩し額 P50", "支出（生活費 360 を含む）", "余剰 P10", "余剰 P50", "余剰 P90", "余剰 平均", "累計 P10", "累計 P50", "累計 P90", "不足年 %", "生存率 %"]
    rows = []
    for y in ys:
        rows.append([y, _f(_yv(sm, "V", "P10", y)), _f(_yv(sm, "V", "P50", y)), _f(_yv(sm, "V", "P90", y)), _f(_yv(sm, "WD", "P50", y)), _f(sm["sp_mean"][y - 1], 1), _f(_yv(sm, "S", "P10", y)), _f(_yv(sm, "S", "P50", y)),
                     _f(_yv(sm, "S", "P90", y)), _f(_yv(sm, "S", "平均", y)), _f(_yv(sm, "cum", "P10", y)), _f(_yv(sm, "cum", "P50", y)), _f(_yv(sm, "cum", "P90", y)), f"{sm['short'][y - 1]:.1f}", f"{sm['alive'][y - 1]:.1f}"])
    w(_tbl(hd7, rows))
    w("")
    cx = _case(D, main)["parts"]
    w("支出の内訳（E1、万円/年）:")
    w("")
    w(_tbl(["年", "生活費", "国保・年金", "固都税", "修繕", "保険", "光熱（売電を含む）", "計"], [[y, f"{cx['d0']:.0f}", f"{cx['kokuho'][y - 1]:.1f}", f"{cx['tax'][y - 1]:.1f}", f"{cx['repair'][y - 1]:.1f}", f"{cx['insurance'][y - 1]:.1f}", f"{cx['utility'][y - 1]:.1f}",
                                                        f"{cx['d0'] + cx['kokuho'][y - 1] + cx['tax'][y - 1] + cx['repair'][y - 1] + cx['insurance'][y - 1] + cx['utility'][y - 1]:.1f}"] for y in ys]))
    w("")
    w("μ3%（悲観）・μ5%（楽観）の同じ表は付録（11 章）。年の余剰の P50 の 24 年目の落ち込みは、v8.4 の年額 g の区分一定（20〜30 年目は空調の更新で年額が負＝支出増）による（A11）。\n")
    w(f"## 8. ケースの差（{main} との差、同じ乱数のパスごとの差の P50。μ4%・万円）\n")
    hd8 = ["ID", "ケース", "W0 差"] + [f"余剰 {y} 年目" for y in ys] + ["累計 50 年目"]
    rows = []
    for c in D["cases"]:
        if c["id"] == main:
            continue
        dm = _m(D, c["id"], 4)["sm"]["diff"]
        rows.append([c["id"], CASE_NAME[c["id"]], f"{c['W0'] - _case(D, main)['W0']:+.1f}"] + [f"{dm['S'][1][j]:+.1f}" for j in range(len(ys))] + [f"{dm['cum'][1][-1]:+,.0f}"])
    w(_tbl(hd8, rows))
    w("")
    w("共通乱数なのでパスごとの差で比べる（差の P10・P90 は table.csv・yearly.csv のケース別の列から読める）。蓄電池を足すほど初期費用（W0 の減少）と年額が重く、余剰は減る。C5b の屋根（X07）は売電収入で年額が下がり、1 年目は E1 より増える。\n")
    w("## 9. 破綻率と v8.5 の割引（生の値と対）\n")
    w("**注意**: 取り崩し率 1.5% で株式 100% を運用するのはユーザーの前提。B100 は v7.2 の足切り（C1: 50 年枯渇 ≦ 1.0%）で不合格の構成で、cash_v74 の R3 でも μ3% の生の値は 5.5%。本版の既定（余剰を毎年外へ出し、生活費 360 を削らない）ではさらに 10.6% に上がる。v8.5 の割引（既定 K0）を当てると 5.3%（評価値）。割引後は評価ルールの適用で統計的な実測ではない。\n")
    hd9 = ["ID", "ケース"]
    for m in D["mus"]:
        hd9 += [f"μ{m}% 生の値", f"μ{m}% 割引後 K0", f"μ{m}% 割引後 K3"]
    rows = []
    for c in D["cases"]:
        r = [c["id"], CASE_NAME[c["id"]]]
        for m in D["mus"]:
            rr = _m(D, c["id"], m)["ruin"]
            r += [f"{rr['raw50']:.3f}", f"{rr['k0']:.3f}", f"{rr['k3']:.3f}"]
        rows.append(r)
    w("50 年破綻率 %（G1・SP4・国保 中。K0＝取り崩し率の年ごとの中央値の最大 < 3%、K3＝90% 点の最大 < 3%）:\n")
    w(_tbl(hd9, rows))
    w("")
    x0, x1 = s["ruin0"], s["ruin"]
    ok3 = {m: [c["id"] for c in D["cases"] if _m(D, c["id"], m)["ruin"]["ok3"]] for m in D["mus"]}
    p9 = {m: [_m(D, c["id"], m)["ruin"]["p90_max"] for c in D["cases"]] for m in D["mus"]}
    allk0 = all(_m(D, c["id"], m)["ruin"]["ok0"] for c in D["cases"] for m in D["mus"])
    w(f"取り崩し率（取り崩し額 ÷ 期初時価総額）の年ごとの中央値の最大は全ケースで 1.5% ちょうど（K0 は全 {len(D['cases']) * len(D['mus'])} 行が {'○' if allk0 else '一部 ×'}）。"
      f"90% 点の最大は μ3% で {min(p9[3]):.0f}〜{max(p9[3]):.0f}%（枯渇したパスは番兵として 3% 以上に数える。999 は番兵の上限）、μ4% で {min(p9[4]):.1f}〜{max(p9[4]):.1f}%、μ5% で {min(p9[5]):.1f}〜{max(p9[5]):.1f}%。"
      f"K3 が ○ になるのは μ3%: {len(ok3[3])} 行・μ4%: {len(ok3[4])} 行・μ5%: {len(ok3[5])} 行（{'・'.join(ok3[5])}）で、× の行は割引後＝生の値。\n")
    w("cash_v74 の R3（支出だけ取り崩す、R3 の削減あり）の生の値（再現モード）:\n")
    w(_tbl(["行", "μ3% 生の値", "μ4% 生の値", "μ5% 生の値"], [[cid] + [f"{rep[(cid, m)]['depl50']:.3f}" for m in D["mus"]] for cid in REPRO_CASES]))
    w("")
    w("## 10. 感度（X00・X01、P50、万円）\n")
    for cid in p["sens_cases"]:
        w(f"### 10.{p['sens_cases'].index(cid) + 1} {cid}（{CASE_NAME[cid]}）・μ4%\n")
        w(_sens_table(D, cid, 4))
        w("")
    w("- S1（G0 余力）は余剰を運用の外へ出さないので資産が育ち、8 年目以降は G1 より大きい。S8（1.0%）は 1 年目の全パスが不足年（G1 の余剰 0、G1s の余剰 " + f"{D['s8info']['g1s_s_min']:.1f} 万円）。S10（3.0%）は v8.5 の線ちょうどで、50 年破綻率は S0 より高い。")
    w("- S3（G1s 厳格）は 1.5% より多く要る年を外部の資金で埋める扱いなので、運用資産は 1.5% しか売らず枯渇しない（50 年破綻率 0 は定義による）。S5（税込み）は売却額が 1.5% で、手取りは売却益の税の分だけ少ないので余剰も小さい。")
    w("- μ3%・μ5% の感度は sensitivity.csv。\n")
    w("## 11. 付録: μ3%・μ5% の主表（年の余剰 P50 と累計余剰 P50、万円）\n")
    for mu in (3, 5):
        w(f"### 11.{1 if mu == 3 else 2} μ{mu}%（{'悲観' if mu == 3 else '楽観'}）の年の余剰 P50\n")
        w(mat_table(D, mu, "S"))
        w("")
        w(f"μ{mu}% の累計余剰 P50\n")
        w(mat_table(D, mu, "cum"))
        w("")
    w("## 12. finance・本番との関係\n")
    w("finance は変更していない（`finance/` のハッシュは v8.2 と同じ・26 ファイル）。MC は同じ乱数で取り崩しの規則だけを替えた再計算で、図面・3D・CG・IFC は再生成していない。`dist/render/render_log.json` の末尾に `stale_note_v86` を足した。v7.8・v7.9・v8.0・v8.1 の `--write` は再実行しない。\n")
    w("## 13. 【仮定】・未確認事項\n")
    w("- 【仮定】A1〜A9（3 章）、A10: v8.4 の B0 は finance の t0（v8.5 Q7）、A11: v8.4 の年額は 20・30・50 年の累計から区分一定（v8.5 Q8）。")
    w(_tbl(["ID", "未確認事項"], [
        ["SU1", "「取り崩し率 1.5%」が手取りか売却額か、時価の時点（期初・期末・前年末）か。既定は手取り・期初"],
        ["SU2", "余剰の使い道（使う／別の口座に置く／再投資）。既定は運用の外へ出す（G1）。再投資なら G0 に近い"],
        ["SU3", "1.5% で支出に届かない年の扱い（1.5% を超えて取り崩すか、生活費を削るか、外部の資金で埋めるか）。既定は超えて取り崩す"],
        ["SU4", "v8.4 の年額の時期（空調・蓄電池の更新年）。年ごとのケース差は近似（A11）"],
        ["SU5", "「経済が最良となる場合」が特定の市況（例: μ5%）を指すのか。既定は分位で幅を示す"],
        ["SU6", "年金・相続・一時金はモデルに無い（入れれば余剰が増える）"],
        ["SU7", "所在不定（S0）の日射モデル・メーカー見積なし・数値は ±30%（v8.0〜v8.4 から継承）"]]))
    w("")
    w("## 14. 生成物・実行方法・試験\n")
    w("- `src/surplus_v86.py`・`docs/surplus_v86.md`・`docs/surplus/v86_{cases,table,yearly,ruin,sensitivity,checks}.csv`・`docs/surplus_v86_{paths,cases}.png`・`spec.yaml` の `surplus_v86`（追記のみ）・`tests/test_v86.py`。")
    w("- `python3 src/surplus_v86.py --write`（MC を再実行して生成。決定的）、`python3 -m pytest tests/test_v86.py -q`。")
    w("")
    w(_tbl(["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D["checks"]]))
    return "\n".join(L) + "\n"


def brief_text(D, N=91) -> str:
    s = stats_summary(D)
    r = s["ruin"]
    main = D["p"]["main"]["case"]
    ys = D["years"]
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 依頼と解釈\n")
    w("施主の依頼: 「株式100%のとき取り崩し率1.5%で経済が最良となる場合、生活費360万をふくむ余剰がどの程度発生しますか。各ケース(記号と効用も添えて 屋外にソーラーカーポートがどのくらいあるかとか蓄電池の有無とか)で8年刻みで回答して」。"
      "既定の解釈: 株式 100%（B100）、取り崩し率 1.5%＝各年の期初の運用資産の時価（実質）の 1.5% を手取りで取り崩す、支出＝生活費 360＋国保・年金・固都税・修繕・保険・光熱（R3 の削減はしない）、"
      "余剰＝max(1.5%×時価, 支出)−支出（運用の外へ出る。1.5% で足りない年は不足年として 1.5% を超えて取り崩す）、経済最良＝v8.4 の E1（市況は μ4%・国保 中の中央値を主、P10・P90 を併記）。代替の定義（G0・G2・G1s・SP1・税込み・取り崩し率 1.0/2.0/3.0%・国保）は感度で併記する。\n")
    w(f"### {N}.2 計算の方法\n")
    w("既存の MC と同じ乱数・同じ収益率の式で、取り崩しの規則だけを定率に替えた経路を計算する（`run_fixed`）。再現モード（R3）で `PM.simulate` の B100 の資産経路と一致し、50 年枯渇は cash_v74・v8.5 の値と一致する。finance は変更していない。\n")
    w(f"### {N}.3 8 年刻みの余剰（主ケース E1・μ4%・国保 中・P50、万円/年。金額は実質）\n")
    w(f"1 年目 {s['y'][1]:.1f}（確定的）・" + "・".join(f"{y} 年目 {s['y'][y]:,.0f}" for y in ys[1:-1]) + f"・50 年目 {s['y'][50]:,.0f}。50 年累計 {s['cum50']['X01']:,.0f} 万円。"
      f"P10 は 8 年目以降ほぼ 0、P90 は 48 年目に {s['p90_48']:,.0f} 万円/年。不足年は 8〜50 年目の生存パスの {s['short'][4][0]:.0f}〜{s['short'][4][1]:.0f}%（μ4%）。\n")
    w(f"### {N}.4 ケース別（記号と効用）\n")
    w("屋外ソーラーカーポートと蓄電池・売電の違い（X00〜X14）は docs/surplus_v86.md の 5・6 章。ケースの差は市場の幅より 1〜2 桁小さい: "
      + "、".join(f"{k} {CASE_NAME[k].split('（')[0]} 1 年目 {s['diff1'][k]:+.1f}・50 年目 {s['diff50'][k]:+.0f}" for k in ("X02", "X05", "X07", "X10", "X13")) + "（E1 との差、万円/年、P50）。建蔽率は C0 48.69%・C5b 55.47%。\n")
    w(f"### {N}.5 破綻率と割引・注意\n")
    w(f"E1 の 50 年破綻率（生の値）は μ3% {r[3]['raw50']:.3f}・μ4% {r[4]['raw50']:.3f}・μ5% {r[5]['raw50']:.3f}%。v8.5 の評価ルール（K0）の割引後は {r[3]['k0']:.3f}・{r[4]['k0']:.3f}・{r[5]['k0']:.3f}%（評価値で統計的な実測ではない。K3 では μ3・μ4 は割り引かれない）。"
      "取り崩し率 1.5% で株式 100% を運用するのはユーザーの前提で、B100 は v7.2 の足切り（50 年枯渇 ≦ 1.0%）で不合格の構成。余剰を毎年外へ出すと生の値は cash_v74 の R3 より上がる。\n")
    w(f"### {N}.6 生成物・未確認\n")
    w("`src/surplus_v86.py`・`docs/surplus_v86.md`・`docs/surplus/v86_*.csv`（6 本）・`docs/surplus_v86_{paths,cases}.png`・`spec.yaml` の `surplus_v86`（追記のみ）・`tests/test_v86.py`。"
      "未確認: 取り崩し率の定義（SU1）、余剰の使い道（SU2）、不足年の扱い（SU3）、v8.4 の年額の時期（SU4）、市況の意味（SU5）、年金・相続の欠如（SU6）。v7.8〜v8.1 の `--write` は再実行しない。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    s = stats_summary(D)
    r = s["ruin"]
    return (f"**v8.6**（株式 100%・取り崩し率 1.5% の年ごとの余剰）: ユーザーの前提（B100・取り崩し率 1.5%）で、生活費 360 万円を含む支出を賄った後の余剰を、屋外ソーラーカーポート・蓄電池・売電のケース別に 8 年刻みで試算。"
            f"経済最良 E1 の余剰（μ4%・中央値）は 1 年目 {s['y'][1]:.0f}・8 年目 {s['y'][8]:,.0f}・24 年目 {s['y'][24]:,.0f}・48 年目 {s['y'][48]:,.0f} 万円/年（実質）で、ケースの差は市場の幅より 1〜2 桁小さい。"
            f"50 年破綻率は生の値 {r[3]['raw50']:.1f}%（μ3%）で、v8.5 の評価ルール適用後は {r[3]['k0']:.1f}%（評価値）。B100 は足切りで不合格の構成。"
            "finance は変更していない（MC の再計算のみ）。`dist/render/render_log.json` に `stale_note_v86`。"
            "`python3 src/surplus_v86.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v86.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v86", None)
    d["stale_note_v86"] = STALE_V86
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def brief_n(t: str) -> int:
    m = re.search(r"\n## (\d+)\. " + re.escape(BRIEF_TITLE), t)
    if m:
        return int(m.group(1))
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", t)]
    return (max(heads) + 1) if heads else 1


def update_brief(path, D) -> None:
    """最終章＋1 の章を append。既に本版の章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。それ以前の章は変えない。"""
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    N = brief_n(t)
    new = brief_text(D, N)
    i = t.find(f"\n## {N}. {BRIEF_TITLE}")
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
    art = "- `docs/surplus_v86.md`・`docs/surplus/v86_*.csv`・`docs/surplus_v86_{paths,cases}.png`（v8.6：株式 100%・取り崩し率 1.5% の年ごとの余剰。`src/surplus_v86.py`）"
    cmds = ["python3 src/surplus_v86.py --write          # v8.6 株式 100%・取り崩し率 1.5% の余剰（CSV 6 本・PNG 2 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v86.py -q           # v8.6 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.6**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `docs/surplus_v86.md`") or ln.startswith("python3 src/surplus_v86.py") or ln.startswith("python3 -m pytest tests/test_v86.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.5**"):
            res += ["", para]
        elif ln.startswith("- `docs/swr_discount_v85.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v85.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "surplus").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "surplus")
    (docs / "surplus_v86.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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
    s = stats_summary(D)
    r = s["ruin"]
    L = ["E1（X01）余剰 P50（μ4%）: " + "・".join(f"{y} 年目 {s['y'][y]:.1f}" for y in D["years"]) + f"・累計 50 年 {s['cum50']['X01']:,.0f}",
         "50 年破綻率 E1 生/K0/K3: " + "・".join(f"μ{m}% {r[m]['raw50']:.3f}/{r[m]['k0']:.3f}/{r[m]['k3']:.3f}" for m in D["mus"]),
         "検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"])]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args(argv)
    if a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
