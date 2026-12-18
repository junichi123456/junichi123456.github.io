"""v8.5 取り崩し率 3% 未満なら 50 年破綻率を半分に割り引く評価ルールの適用（生の値と併記）。

    python3 src/swr_discount_v85.py                 # 要約を表示（MC を再実行する。6〜15 分）
    python3 src/swr_discount_v85.py --write         # docs/swr_discount/v85_*.csv・docs/swr_discount_v85.md・PNG 2 枚・ブリーフ（最終章＋1）・README・render_log
    python3 src/swr_discount_v85.py --reeval-v84 [--v84-csv PATH]   # v8.4 の経済最良プラン（E1 ほか）の行だけを再評価して plans.csv と md を更新する

注意: v7.8・v7.9・v8.0・v8.1 の `--write` は再実行しない（v7.8 / v7.9 は 84/85 章以降を置き換える）。v8.2・v8.4 の `--write` も不要。
本モジュールは finance と v8.2 の関数を呼ぶだけで、既存の生成物を変えない。MC（モンテカルロ）の計算そのものは変えず、既存の MC を再実行して
取り崩し率の経路を取り出し、条件を満たす行の「50 年破綻率」を 0.5 倍した割引後の値を、生の値と並べて報告する。
割引はユーザー指定の評価ルールで、統計的な実測ではない。finance は変更していない。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import io
import json
import math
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
import portfolio_mc as PM  # noqa: E402
import land_option as LO  # noqa: E402
import cash_v74 as CV  # noqa: E402
import allocation_v72 as AV  # noqa: E402

VERSION = "v8.5"
HEAD0 = "982fc5a572921095230d2969ecdb39acd5f63cc8"
STALE_V85 = "v8.5: 取り崩し率 3% 未満の 50 年破綻率の割引（swr_discount_v85）は評価ルールの適用。MC・finance・図面・3D・CG・IFC は変更・再生成していない"
CSV_NAMES = ["rates", "yearly", "discount", "flips", "plans", "screen", "sensitivity", "checks"]
FINANCE_SHA = Q.FINANCE_SHA
BRIEF_TITLE = "取り崩し率 3% 未満の 50 年破綻率の割引（v8.5）"
SENT = 1e9
CAP = 999.0

DEFAULTS = {'version': 'v8.5',
 'status': '評価ルールの適用（ユーザー指定）。MC・finance は変更していない。割引後の値は生の値と必ず併記',
 'rule': {'threshold_pct': 3.0, 'boundary': 'lt', 'factor': 0.5, 'target': 'depl50', 'unit': 'U1', 'withdrawal': 'W1', 'value': 'V1'},
 'interps': {'K0': {'unit': 'U1', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V1'},
             'K1': {'unit': 'U1', 'boundary': 'le', 'withdrawal': 'W1', 'value': 'V1'},
             'K2': {'unit': 'U2', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V1'},
             'K3': {'unit': 'U3', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V1'},
             'K4': {'unit': 'U4', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V1'},
             'K5': {'unit': 'U5', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V1'},
             'K6': {'unit': 'U6', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V1'},
             'K7': {'unit': 'U1', 'boundary': 'lt', 'withdrawal': 'W2', 'value': 'V1'},
             'K8': {'unit': 'U3', 'boundary': 'lt', 'withdrawal': 'W2', 'value': 'V1'},
             'K9': {'unit': 'U1', 'boundary': 'lt', 'withdrawal': 'W3', 'value': 'V1'},
             'K10': {'unit': 'U1', 'boundary': 'lt', 'withdrawal': 'W4', 'value': 'V1'},
             'K11': {'unit': 'U1', 'boundary': 'lt', 'withdrawal': 'W1', 'value': 'V2'}},
 'quantiles': [10, 50, 90, 95],
 'u3_quantile': 90,
 'sentinel': 1000000000.0,
 'near_se': 2.0,
 'near_pt': 0.1,
 'lines_pct': {'J1': 1.0, 'J2': 2.0, 'J5': 5.0},
 'official': {'line': 'J1', 'mu': 0.03, 'mode': '中'},
 'mc': {'n': 100000, 'seed_from': 'portfolio_mc.SEED', 'modes': ['楽観', '中', '悲観'], 'mus': [0.03, 0.04, 0.05]},
 'grids': {'MAIN': {'source': 'finance/cash_v74_results.csv', 'configs': ['B60', 'B65', 'B80', 'B100', 'C1', 'C2', 'C3', 'C5']},
           'V82': {'source': 'docs/pv_plan/v82_finance_mc.csv', 'configs': ['B65', 'B60', 'B100', 'C3'], 'variants': ['base', 'plan', 'plan_high', 'plan_l50'], 'mode': '中'},
           'V84': {'source': 'docs/best_plan/v84_plans.csv', 'configs': ['B65', 'B60', 'B100', 'C3'], 'mode': '中', 'plans': ['E1', "E1'", 'E2', 'F1'], 'interp': 'piecewise'}},
 'compare': {'config': 'B65', 'mus': [0.03, 0.04, 0.05], 'mode': '中', 'plans': ['C0', 'C5b', 'E1']}}

COMBOS = ("W1V1", "W2V1", "W3V1", "W4V1", "W1V2")
KORDER = ["K0", "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "K9", "K10", "K11", "K12"]
KNAME = {"K0": "既定", "K1": "境界 ≦", "K2": "初年度", "K3": "保守（90% 点）", "K4": "期間平均", "K5": "パス単位（効果 0）", "K6": "比例", "K7": "税込み上限",
         "K8": "保守＋税込み上限", "K9": "生活費のみ", "K10": "計画額（削減前）", "K11": "現金を除く時価", "K12": "割引なし（生の値）"}


def params(spec=None) -> dict:
    """spec.yaml の swr_discount_v85 を読む。キーが無ければ DEFAULTS（同じ値。T01 で一致を確認）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec.get("swr_discount_v85")
    return copy.deepcopy(p if isinstance(p, dict) else DEFAULTS)


_r = P._r
_tbl = P._tbl
_f = P._f
_sg = P._sg


# ------------------------------------------------------------------ 取り崩し額の再構成（2.1）
def _arr(x, T):
    a = np.asarray(x, dtype=float)
    if a.ndim == 0:
        return np.full(T, float(a))
    return a[:T].astype(float).copy()


def reconstruct(q, path, dep, T=50):
    """simulate の R3 の式を写して W1〜W4（実質、N×T）・V1・level を返す。純粋関数。
    path は res["path"]（N×(T+1)、各年の取り崩し前の実質総資産）、dep は depl_year。q は PM.DEFAULTS を土台にした 1 行分のパラメータ。"""
    if q.get("rule") != "R3" or q.get("r3_cash_hold") or q.get("spend_total") is not None:
        raise ValueError("R3（r3_cash_hold なし・spend_total なし）の行だけ再構成できる")
    N = path.shape[0]
    fixed = _arr(q["kokuho"], T) + _arr(q["repair"], T) + _arr(q["insurance"], T) + _arr(q["utility"], T)
    if q.get("prop_tax"):
        raise ValueError("prop_tax=True は対象外（sim_params は固都税を lumps に入れる）")
    for tt, v in (q.get("lumps") or {}).items():
        if tt < T:
            fixed[tt] += v
    pen = np.array([q["pension"] if (q["age0"] + t) >= q["pension_start"] else 0.0 for t in range(T)])
    d0 = float(q["d0"])
    base = d0 + fixed - pen
    base0 = float(base[0])
    w0 = float(q["w0"])
    level = np.zeros(N)
    W1 = np.zeros((N, T))
    W3 = np.zeros((N, T))
    lv = np.zeros((N, T))
    for t in range(T):
        ratio = path[:, t] / w0
        level = np.where(ratio >= 0.9, 0, np.where(ratio < 0.6, 2, np.where(ratio < 0.8, np.maximum(level, 1), level)))
        D = np.maximum(d0 - level * 0.1 * base0, 0.0)
        W3[:, t] = D
        W1[:, t] = np.maximum(D + fixed[t] - pen[t], 0.0)
        lv[:, t] = level
    W4 = np.broadcast_to(base[None, :], (N, T)).copy()
    W2 = W1 / (1 - PM.TAU)
    return dict(W1=W1, W2=W2, W3=W3, W4=W4, level=lv, base0=base0, base=base)


def rate_matrix(W, V, dep):
    """取り崩し率 r ＝ W/V（比率）。生存（dep > t）かつ V > 0 でなければ番兵 1e9（3% 以上の扱い）。"""
    T = W.shape[1]
    alive = dep[:, None] > np.arange(T)[None, :]
    ok = alive & (V > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(ok, W / np.where(V > 0, V, 1.0), SENT)
    return r


def _qs(r, qs):
    return np.quantile(r, [x / 100 for x in qs], axis=0, method="lower")


def _cap(x):
    return float(min(x * 100.0, CAP))


def rate_stats(res, q, w0, thr=0.03, full=True):
    """2.2 の集計。res は simulate の戻り（record_path・record_cash）。"""
    path, dep = res["path"], res["depl_year"]
    T = 50
    rc = reconstruct(q, path, dep, T)
    V1 = path[:, :T]
    V2 = V1 - res["path_cash"][:, :T]
    Ws = {"W1": rc["W1"], "W2": rc["W2"], "W3": rc["W3"], "W4": rc["W4"]}
    Vs = {"V1": V1, "V2": V2}
    out = {"base0": rc["base0"], "base": rc["base"]}
    yearly = None
    for cb in COMBOS:
        W, V = Ws[cb[:2]], Vs[cb[2:]]
        r = rate_matrix(W, V, dep)
        qm = _qs(r, [50, 90]) if cb != "W1V1" else _qs(r, [10, 50, 90, 95])
        if cb == "W1V1":
            q10, q50, q90, q95 = qm
        else:
            q50, q90 = qm
        s = {"r0": _cap(q50[0]), "med_max": _cap(q50.max()), "p90_max": _cap(q90.max())}
        if cb == "W1V1":
            below = r < thr
            allp = below.all(axis=1)
            s.update(med_arg=int(np.argmax(q50)), med_mean=_cap(q50.mean()), p10_max=_cap(q10.max()), p10_mean=_cap(q10.mean()),
                     p90_mean=_cap(q90.mean()), p95_max=_cap(q95.max()), p95_mean=_cap(q95.mean()),
                     u4=_cap(float(np.median(r.mean(axis=1)))), f=float(below.mean()), f_all_paths=float(allp.mean() * 100),
                     u5=float(((dep <= T) & allp).mean() * 100))
            cnt = (r < SENT).sum(axis=0)
            mean_alive = np.where(cnt > 0, np.where(r < SENT, r, 0.0).sum(axis=0) / np.maximum(cnt, 1), np.nan)
            yearly = dict(q10=q10 * 100, q50=q50 * 100, q90=q90 * 100, q95=q95 * 100, mean_alive=mean_alive * 100, surv=(dep[:, None] > np.arange(T)[None, :]).mean(axis=0))
            end = np.arange(1, T + 1)[None, :]
            v_surv = int(((dep[:, None] > end) & (r > 1 + 1e-9)).sum())
            v_dead = int(((dep[:, None] == end) & (r < 1 - PM.TAU - 1e-9)).sum())
            s["viol"] = v_surv + v_dead
            s["viol_surv"], s["viol_dead"] = v_surv, v_dead
            out["r_first"] = float(np.median(r[:, 0]) * 100)
        out[cb] = s
        del r
    out["yearly"] = yearly
    return out


def se_pct(p_pct, n):
    p = p_pct / 100.0
    return 100.0 * math.sqrt(max(p * (1 - p), 0.0) / n)


def run_rates(cfg, mu, mode, t1=None, n=100000, seed=PM.SEED):
    """1 行の MC を再実行して取り崩し率の経路を取り出す（CV.run_row と同じ手順で simulate を直接呼ぶ）。"""
    with (Q.finance_patch(t1) if t1 is not None else contextlib.nullcontext()):
        p = CV.sim_kw(cfg, mu, mode)
        p["buffer_years"] = CV.CONFIGS[cfg]["n"]
        res = PM.simulate(p, CV.shocks(n, seed))
        q = dict(PM.DEFAULTS)
        q.update(p)
        w0 = float(CV.w0())
        base0 = float(CV.base0(mode))
    dep = res["depl_year"]
    st = rate_stats(res, q, w0)
    d50, d30 = float(np.mean(dep <= 50) * 100), float(np.mean(dep <= 30) * 100)
    row = dict(cfg=cfg, mu=round(mu * 100), mode=mode, n=n, w0=w0, raw50=d50, raw30=d30, se50=se_pct(d50, n), stats=st, cv_base0=base0)
    return row


# ------------------------------------------------------------------ 判定（純粋関数）
def condition(stats, interp, thr=3.0):
    """stats は 1 行の集計（rate_stats の戻りを行に載せたもの）、interp は {unit, boundary, withdrawal, value}。戻り (ok, value, margin)。
    U6 は ok の代わりに f（比率）を返す。U5 は ok＝（効果のあるパスが 1 つでもある）。value は判定に使った率 %。"""
    u, bd = interp["unit"], interp["boundary"]
    s = stats[interp["withdrawal"] + interp["value"]]
    if u == "U1":
        v = s["med_max"]
    elif u == "U2":
        v = s["r0"]
    elif u == "U3":
        v = s["p90_max"]
    elif u == "U4":
        v = stats["W1V1"]["u4"]
    elif u == "U5":
        v = stats["W1V1"]["u5"]
        return (v > 0), float(v), 0.0
    elif u == "U6":
        f = stats["W1V1"]["f"]
        return float(f), float(f * 100), float(f * 100) - 100.0
    else:
        raise ValueError(u)
    ok = (v < thr) if bd == "lt" else (v <= thr)
    return bool(ok), float(v), float(v - thr)


def discount85(raw, ok_or_f, interp, u5=0.0, factor=0.5):
    """割引後の 50 年破綻率（評価値）。U1〜U4 は raw×0.5（条件 ○）。U5 は raw − 0.5×u5。U6 は raw×(1−0.5×f)。"""
    u = interp["unit"]
    if u == "U6":
        return raw * (1 - factor * ok_or_f)
    if u == "U5":
        return raw - factor * u5
    return raw * factor if ok_or_f else raw


def eval_row(row, k, p):
    """行 × 解釈 K の評価。K12 は割引なし。"""
    raw = row["raw50"]
    if k == "K12":
        return dict(k=k, ok=None, value=None, margin=None, disc=raw, near=False)
    interp = p["interps"][k]
    ok, v, m = condition(row["stats"], interp, p["rule"]["threshold_pct"])
    d = discount85(raw, ok, interp, row["stats"]["W1V1"]["u5"], p["rule"]["factor"])
    near = (abs(m) <= p["near_pt"]) if interp["unit"] not in ("U5", "U6") else False
    return dict(k=k, ok=ok, value=v, margin=m, disc=d, near=near)


def flips(items, line, near_se=2.0):
    """items は {raw, disc, n, key...} の列。反転＝生 > 線 ≧ 割引後。境界近傍＝割引後（または生）と線の差が SE の 2 倍以内。"""
    out = []
    for it in items:
        se = se_pct(it["raw"], it["n"])
        sd = 0.5 * se
        flip = it["raw"] > line + 1e-12 and it["disc"] <= line + 1e-12
        near = abs(it["disc"] - line) <= near_se * sd + 1e-12 or abs(it["raw"] - line) <= near_se * se + 1e-12
        out.append(dict(it, line=line, flip=bool(flip), near=bool(near)))
    return out


# ------------------------------------------------------------------ グリッド
def _state_snapshot():
    return dict(CV._T)


def grid_main(p, n=None, progress=None):
    g = p["grids"]["MAIN"]
    rows = []
    for cfg in g["configs"]:
        for mu in p["mc"]["mus"]:
            for mode in p["mc"]["modes"]:
                r = run_rates(cfg, mu, mode, None, n or p["mc"]["n"])
                r.update(grid="MAIN", variant="-", plan="")
                rows.append(r)
                if progress:
                    progress(r)
    return rows


def grid_v82(p, tot, n=None, progress=None):
    g = p["grids"]["V82"]
    rows = []
    for cfg in g["configs"]:
        for mu in p["mc"]["mus"]:
            for v in g["variants"]:
                t1 = copy.deepcopy(tot[v]) if v == "base" else tot[v]
                r = run_rates(cfg, mu, g["mode"], t1, n or p["mc"]["n"])
                r.update(grid="V82", variant=v, plan="")
                rows.append(r)
                if progress:
                    progress(r)
    return rows


# ------------------------------------------------------------------ v8.4 の経済最良プランの再評価（6 章）
def _col(head, *words, all_of=True):
    hit = [h for h in head if all(w in h for w in words)]
    return hit


def v84_state():
    """状態 A: v8.4 のコミット（メッセージが `v8.4:` で始まる）があり、docs/best_plan/v84_plans.csv が追跡されている。"""
    try:
        log = subprocess.run(["git", "log", "--format=%s"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
        ls = subprocess.run(["git", "ls-files", "docs/best_plan/"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    except Exception:
        return "B"
    return "A" if any(s.startswith("v8.4:") for s in log) and "docs/best_plan/v84_plans.csv" in ls else "B"


def _fnum(s):
    try:
        return float(str(s).replace(",", ""))
    except Exception:
        return None


def _v84_delta0_from_sources(prow, head):
    """v8.4 の CSV に初期費用の列が無いときの補助（【仮定】Q9）。v8.4 の初期費用の式（best_plan_v84.build_universe の c["init"]）で、
    プランの初期（空調＋ランドリー機器＋ランドリー構成＋PV の追加費用＋V1 のポリカ屋根）と基準計画 B0（A0・L1・LD69・C0・A・P95）との差を返す。"""
    import best_plan_v84 as B84
    S = B84.Src()
    P84 = B84.params()
    ctx = B84.ctx_default(P84)

    def init_of(h, lm, ld, pvid):
        hr = S.row("H", ケース=h)[1]
        ini = B84._f(hr["初期 万円"]) + B84._f(S.row("L", 洗濯ケース=lm)[1]["初期 万円"]) + P84["laundry_layout"][ld]["cost_man"]
        case, mode, pcs = pvid[0], pvid[1], pvid[2]
        dB = pvid[3] if len(pvid) > 3 else 0
        rw = S.pv_row(case, mode, pcs, dB, ctx["p"], ctx["u"])
        ini += B84._f(rw["row"]["追加費用(20年)万円"])
        if case != "C0":
            ini += B84._f(S.row("PC", ケース=case)[1]["計(ポリカ屋根)万円"]) * ctx["pv_scale"]
        return ini

    def pv_parts(txt):
        parts = txt.split("・")
        dB = 0
        m = re.search(r"ΔB(\d+)", txt)
        if m:
            dB = int(m.group(1))
        return parts[0], parts[1], parts[2], dB

    ix = {h: i for i, h in enumerate(head)}
    g = lambda name: prow[ix[name]]
    base = P84["base_plan"]
    b = base["pv"]
    d_base = init_of(base["hvac"], base["laundry_machine"], base["laundry_layout"], (b["case"], b["mode"], b["pcs"], b["dB"]))
    d_plan = init_of(g("H"), g("LM"), g("LD"), pv_parts(g("P")))
    return d_plan - d_base


def read_v84(path, ids=("E1", "E1'", "E2", "F1")):
    """v84_plans.csv を名前で探して読む。戻り {プランID: dict(status, d0, g(50), v1, src)}。列が見つからなければ推測せず例外を出す。"""
    path = Path(path)
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.reader(fh)
        head = next(rd)
        rows = list(rd)
    idc = [h for h in head if h == "ID" or "プラン" in h]
    if not idc:
        raise KeyError(f"プランの列が見つからない（v8.4 の CSV の列名: {head}）")
    v1c = {}
    for N in (20, 30, 50):
        hit = [h for h in head if "V1" in h and f"{N}" in h and "税引後" in h]
        if len(hit) != 1:
            raise KeyError(f"V1 {N} 年 税引後の列が見つからない（v8.4 の CSV の列名: {head}）")
        v1c[N] = hit[0]
    ini = [h for h in head if "初期" in h]
    ix = {h: i for i, h in enumerate(head)}
    out = {}
    for r in rows:
        pid_ = r[ix[idc[0]]]
        if pid_ not in ids:
            continue
        v1 = {N: _fnum(r[ix[v1c[N]]]) for N in (20, 30, 50)}
        if any(x is None for x in v1.values()):
            out[pid_] = dict(status="V1 が空", d0=None, g=None, v1=v1)
            continue
        if ini:
            d0, src = _fnum(r[ix[ini[0]]]), f"列 {ini[0]}"
        else:
            if not all(c in ix for c in ("H", "LM", "LD", "P")):
                raise KeyError(f"初期の列も H・LM・LD・P の列も見つからない（v8.4 の CSV の列名: {head}）")
            d0, src = _v84_delta0_from_sources(r, head), "v8.4 の初期費用の式（best_plan_v84）で補完"
        gt = np.zeros(50)
        gt[:20] = (v1[20] + d0) / 20
        gt[20:30] = (v1[30] - v1[20]) / 10
        gt[30:50] = (v1[50] - v1[30]) / 20
        out[pid_] = dict(status="評価済み", d0=float(d0), g=gt, v1=v1, src=src)
    return out


def make_totals_v84(fi, d0, g):
    """Q.make_totals と同じ手順（t0 の複製に Δ初期と光熱の年次経路を足す）。内訳は「v84 の初期」1 項目。"""
    t1 = copy.deepcopy(fi["t0"])
    t1["建物内訳"]["v84 の初期"] = t1["建物内訳"].get("v84 の初期", 0) + d0
    t1["建物"] = t1["建物"] + d0
    t1["X"] = t1["X"] + d0
    t1["総所要額"] = t1["総所要額"] + d0
    t1["W0"] = t1["W0"] - d0
    util = np.asarray(fi["u_base"], dtype=float) - np.asarray(g, dtype=float)
    t1["ap"]["utility"] = util
    t1["年額0"] = fi["t0"]["年額0"] - fi["util0"] + float(util[0])
    return t1


def reeval_v84(path, p, fi, n=None, progress=None):
    """6 章。状態 A（path が読める）なら E1 ほかの MC を再実行して行を返す。戻り (rows, info)。列が見つからなければ info[プラン]＝「列が見つからない…」。"""
    g = p["grids"]["V84"]
    info = {}
    rows = []
    try:
        pl = read_v84(path, tuple(g["plans"]))
    except KeyError as e:
        for pid_ in g["plans"]:
            info[pid_] = dict(status=f"状態＝列が見つからない（{e}）", d0=None, v1=None, src="")
        return rows, info
    for pid_ in g["plans"]:
        if pid_ not in pl:
            info[pid_] = dict(status="状態＝未評価（v8.4 の CSV にプランの行が無い）", d0=None, v1=None, src="")
            continue
        e = pl[pid_]
        info[pid_] = dict(status=e["status"], d0=e["d0"], v1=e["v1"], src=e.get("src", ""), g=e["g"])
        if e["g"] is None:
            continue
        t1 = make_totals_v84(fi, e["d0"], e["g"])
        for cfg in g["configs"]:
            for mu in p["mc"]["mus"]:
                r = run_rates(cfg, mu, g["mode"], copy.deepcopy(t1), n or p["mc"]["n"])
                r.update(grid="V84", variant=pid_, plan=pid_)
                rows.append(r)
                if progress:
                    progress(r)
    return rows, info


# ------------------------------------------------------------------ 資産配分の足切りの再判定（7 章）
def _csv_main_rows():
    rows = list(csv.DictReader(open(ROOT / "finance" / "cash_v74_results.csv", encoding="utf-8")))
    return [r for r in rows if r["グリッド"] == "MAIN"]


def screen85(D, k):
    """C1 だけ割引後の枯渇で置き換えて再判定。C2〜C4 は CSV の値のまま。戻り {構成ID: dict(...)}。"""
    S = AV.SCREEN
    csvm = _csv_main_rows()
    out = {}
    byk = {(r["grid"], r["cfg"], r["mu"], r["mode"], r["variant"]): r for r in D["rows"]}
    for cfg in D["p"]["grids"]["MAIN"]["configs"]:
        a = next(r for r in csvm if r["構成ID"] == cfg and r["国保経路"] == "中" and r["μ(%)"] == "3")
        b = next(r for r in csvm if r["構成ID"] == cfg and r["国保経路"] == "中" and r["μ(%)"] == "4")
        row = byk[("MAIN", cfg, 3, "中", "-")]
        ev = eval_row(row, k, D["p"])
        f = []
        if ev["disc"] > S["dep"] + AV.EPS:
            f.append("C1")
        if float(a["初期10年10%点"]) < S["w10"] * float(a["元本"]) - AV.EPS:
            f.append("C2")
        if float(b["最大DD90%点"]) > S["dd90"] + AV.EPS:
            f.append("C3")
        if float(b["削減年割合"]) > S["cut"] + AV.EPS:
            f.append("C4")
        out[cfg] = dict(raw=row["raw50"], disc=ev["disc"], fail=f, orig=a["足切り"], c2=float(a["初期10年10%点"]) / float(a["元本"]), c3=float(b["最大DD90%点"]), c4=float(b["削減年割合"]))
    return out


# ------------------------------------------------------------------ プランの比較（5 章）
PLAN_LABEL = {"C0": "C0（屋根なし）", "C5b": "C5b（v8.2 本計画）", "C5b_high": "C5b 費用×1.3", "C5b_l50": "C5b 便益 50 年", "E1": "E1（v8.4 経済最良）",
              "E1'": "E1'（v8.4 参考判定 J2）", "E2": "E2（v8.4 C5b 前提）", "F1": "F1（v8.4 売電不可）"}


def plan_id(row):
    if row["grid"] == "MAIN":
        return None
    if row["grid"] == "V82":
        return {"base": "C0", "plan": "C5b", "plan_high": "C5b_high", "plan_l50": "C5b_l50"}[row["variant"]]
    return row["variant"]


def plans85(D):
    """B65（主）・B60・B100・C3（参考）× μ × 国保 中で、C0・C5b・E1 ほかの 生・割引後（K0・K3）・C0 との差・順位。"""
    p = D["p"]
    ix = {}
    for r in D["rows"]:
        pid_ = plan_id(r)
        if pid_:
            ix[(pid_, r["cfg"], r["mu"])] = r
    out = []
    main3 = [x for x in p["compare"]["plans"]]
    for cfg in p["grids"]["V82"]["configs"]:
        for mu in p["compare"]["mus"]:
            mu_pct = round(mu * 100)
            cell = {}
            for pid_ in ("C0", "C5b", "C5b_high", "C5b_l50", "E1", "E1'", "E2", "F1"):
                r = ix.get((pid_, cfg, mu_pct))
                if r is None:
                    continue
                e0, e3 = eval_row(r, "K0", p), eval_row(r, "K3", p)
                cell[pid_] = dict(raw=r["raw50"], k0=e0["disc"], k3=e3["disc"], ok0=e0["ok"], ok3=e3["ok"], max_med=r["stats"]["W1V1"]["med_max"], r0=r["stats"]["W1V1"]["r0"])
            c0 = cell["C0"]
            rank = {}
            present = [x for x in main3 if x in cell]
            for key in ("raw", "k0", "k3"):
                order = sorted(present, key=lambda x: (round(cell[x][key], 9), main3.index(x)))
                for i, x in enumerate(order):
                    rank[(x, key)] = i + 1
            for pid_, c in cell.items():
                dr, d0_, d3_ = c["raw"] - c0["raw"], c["k0"] - c0["k0"], c["k3"] - c0["k3"]
                chg_rank = (pid_ in present) and not (rank[(pid_, "raw")] == rank[(pid_, "k0")] == rank[(pid_, "k3")])
                sgn = lambda x: 0 if abs(x) < 1e-12 else (1 if x > 0 else -1)
                chg_sign = not (sgn(dr) == sgn(d0_) == sgn(d3_)) if pid_ != "C0" else False
                out.append(dict(plan=pid_, cfg=cfg, mu=mu_pct, main=(cfg == p["compare"]["config"]), raw=c["raw"], k0=c["k0"], k3=c["k3"], ok0=c["ok0"], ok3=c["ok3"], d_raw=dr, d_k0=d0_, d_k3=d3_,
                                rank_raw=rank.get((pid_, "raw")), rank_k0=rank.get((pid_, "k0")), rank_k3=rank.get((pid_, "k3")), chg_rank=bool(chg_rank), chg_sign=bool(chg_sign),
                                one_sided=bool(pid_ != "C0" and ((c["ok0"] != c0["ok0"]) or (c["ok3"] != c0["ok3"])))))
    return out


# ------------------------------------------------------------------ 検査 K01〜K16 は collect の後ろで定義
def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


_C: dict = {}


def finance_hash():
    return P.finance_hash()


def v82_tot(fi):
    return {"base": fi["t0"], "plan": Q.make_totals(fi, 1.0, fi["u_plan"]), "plan_high": Q.make_totals(fi, 1.3, fi["u_plan"]), "plan_l50": Q.make_totals(fi, 1.0, fi["u_l50"])}


def collect(n=None, v84_csv=None, progress=None) -> dict:
    if "D" in _C and n is None and v84_csv is None:
        return _C["D"]
    state0 = _state_snapshot()
    util0 = LO.UTILITY
    p = params()
    D81 = P.collect()
    p82 = Q.params()
    a = Q.adopted(D81, p82)
    fi = Q.finance_inputs(p82, a)
    tot = v82_tot(fi)
    rows = grid_main(p, n, progress)
    n_main = len(rows)
    rows += grid_v82(p, tot, n, progress)
    n_v82 = len(rows) - n_main
    state = v84_state()
    v84p = Path(v84_csv) if v84_csv else ROOT / "docs" / "best_plan" / "v84_plans.csv"
    info84 = {pid_: dict(status="状態＝未評価（v8.4 未完成）", d0=None, v1=None, src="") for pid_ in p["grids"]["V84"]["plans"]}
    if state == "A" or v84_csv:
        r84, info84 = reeval_v84(v84p, p, fi, n, progress)
        rows += r84
    # 状態を戻す
    CV._T.clear()
    CV._T.update(state0)
    D = dict(p=p, rows=rows, fi=fi, p82=p82, a=a, info84=info84, state84=("A" if (state == "A" or v84_csv) else "B"), n_main=n_main, n_v82=n_v82, cv_state0=state0, util0=util0,
             n=n or p["mc"]["n"], v84_path=str(v84p))
    D["tables"] = build_tables(D)
    D["checks"] = checks85(D)
    if n is None and v84_csv is None:
        _C["D"] = D
    return D


# ------------------------------------------------------------------ 表
def _key(r):
    return (r["grid"], r["cfg"], r["mu"], r["mode"], r["variant"])


def _src_label(r):
    return {"MAIN": "MAIN（cash_v74）", "V82": "V82（v8.2）", "V84": "V84（v8.4）"}[r["grid"]]


def _flag(r, p):
    e = eval_row(r, "K0", p)
    return e


def flip_items(D, k, which):
    """which: J1（公式。μ3%・国保 中・MAIN と V82）／J1r／J2／J5。items は {row, raw, disc, n}。"""
    p = D["p"]
    items = []
    for r in D["rows"]:
        if which == "J1" and not (r["mu"] == round(p["official"]["mu"] * 100) and r["mode"] == p["official"]["mode"] and r["grid"] in ("MAIN", "V82")):
            continue
        e = eval_row(r, k, p)
        items.append(dict(row=r, raw=r["raw50"], disc=e["disc"], n=r["n"]))
    return items


def all_flips(D, ks=("K0", "K3")):
    p = D["p"]
    res = {}
    for k in ks:
        for line_id, line in p["lines_pct"].items():
            for which in ([line_id, "J1r"] if line_id == "J1" else [line_id]):
                res[(k, which)] = flips(flip_items(D, k, which), line, p["near_se"])
    return res


def build_tables(D):
    p = D["p"]
    T = {}
    # rates
    head = ["グリッド", "構成ID", "μ(%)", "国保", "変種", "50 年破綻率 生 %", "30 年 生 %", "SE pt", "初年度 r0 %", "中央値の最大 %", "最大の年 t", "中央値の平均 %", "10% 点の最大 %",
            "90% 点の最大 %", "90% 点の平均 %", "95% 点の最大 %", "95% 点の平均 %", "期間平均の中央値 %（U4）", "r<3% の割合 %（U6 の f）", "50 年すべて r<3% のパス %", "P(破綻∧全年 r<3%) %（U5）",
            "W2 中央値の最大 %", "W2 90% 点の最大 %", "W3 中央値の最大 %", "W4 中央値の最大 %", "V2 中央値の最大 %", "再構成の違反数"]
    rows = []
    for r in D["rows"]:
        s = r["stats"]
        w = s["W1V1"]
        rows.append([r["grid"], r["cfg"], r["mu"], r["mode"], r["plan"] or r["variant"], _r(r["raw50"], 4), _r(r["raw30"], 4), _r(r["se50"], 4), _r(w["r0"], 4), _r(w["med_max"], 4), w["med_arg"],
                     _r(w["med_mean"], 4), _r(w["p10_max"], 4), _r(w["p90_max"], 4), _r(w["p90_mean"], 4), _r(w["p95_max"], 4), _r(w["p95_mean"], 4), _r(w["u4"], 4), _r(w["f"] * 100, 4),
                     _r(w["f_all_paths"], 4), _r(w["u5"], 4), _r(s["W2V1"]["med_max"], 4), _r(s["W2V1"]["p90_max"], 4), _r(s["W3V1"]["med_max"], 4), _r(s["W4V1"]["med_max"], 4),
                     _r(s["W1V2"]["med_max"], 4), w["viol"]])
    T["rates"] = (head, rows)
    # yearly
    head = ["グリッド", "構成ID", "μ(%)", "国保", "変種", "年 t", "10% 点 %", "中央値 %", "90% 点 %", "95% 点 %", "生存パスの平均 %", "生存率 %"]
    rows = []
    for r in D["rows"]:
        y = r["stats"]["yearly"]
        for t in range(50):
            rows.append([r["grid"], r["cfg"], r["mu"], r["mode"], r["plan"] or r["variant"], t, _r(min(y["q10"][t], CAP), 4), _r(min(y["q50"][t], CAP), 4), _r(min(y["q90"][t], CAP), 4),
                         _r(min(y["q95"][t], CAP), 4), _r(y["mean_alive"][t], 4) if not np.isnan(y["mean_alive"][t]) else "", _r(y["surv"][t] * 100, 4)])
    T["yearly"] = (head, rows)
    # discount（K0・K3）
    head = ["グリッド", "構成ID", "μ(%)", "国保", "変種", "50 年破綻率 生 %", "SE pt", "K0 条件（中央値の最大 < 3%）", "K0 判定値 %", "K0 3% との差 pt", "K0 割引後 %", "K0 境界近傍",
            "K3 条件（90% 点の最大 < 3%）", "K3 判定値 %", "K3 3% との差 pt", "K3 割引後 %", "K3 境界近傍", "30 年 生 %", "30 年 割引後 %（参考。判定に使わない）"]
    rows = []
    for r in D["rows"]:
        e0, e3 = eval_row(r, "K0", p), eval_row(r, "K3", p)
        rows.append([r["grid"], r["cfg"], r["mu"], r["mode"], r["plan"] or r["variant"], _r(r["raw50"], 4), _r(r["se50"], 4), "○" if e0["ok"] else "×", _r(e0["value"], 4), _r(e0["margin"], 4), _r(e0["disc"], 4),
                     "境界近傍" if e0["near"] else "", "○" if e3["ok"] else "×", _r(e3["value"], 4), _r(e3["margin"], 4), _r(e3["disc"], 4), "境界近傍" if e3["near"] else "", _r(r["raw30"], 4),
                     _r(r["raw30"] * (0.5 if e0["ok"] else 1.0), 4)])
    T["discount"] = (head, rows)
    # flips
    head = ["解釈", "線", "線の値 %", "グリッド", "構成ID", "μ(%)", "国保", "変種", "50 年破綻率 生 %", "割引後 %", "反転（生 > 線 ≧ 割引後）", "境界近傍"]
    rows = []
    fl = all_flips(D)
    for (k, which), lst in fl.items():
        for f in lst:
            if f["flip"] or f["near"]:
                r = f["row"]
                rows.append([k, which, f["line"], r["grid"], r["cfg"], r["mu"], r["mode"], r["plan"] or r["variant"], _r(f["raw"], 4), _r(f["disc"], 4), "反転" if f["flip"] else "", "境界近傍" if f["near"] else ""])
    T["flips"] = (head, rows)
    # plans
    head = ["プラン", "構成ID", "μ(%)", "主の比較", "50 年破綻率 生 %", "K0 割引後 %", "K3 割引後 %", "K0 条件", "K3 条件", "C0 との差 生 pt", "C0 との差 K0 pt", "C0 との差 K3 pt",
            "順位 生", "順位 K0", "順位 K3", "割引で順位が変わる", "割引で差の符号が変わる", "C0 と片方だけ ○", "状態"]
    rows = []
    pl = plans85(D)
    for x in pl:
        rows.append([PLAN_LABEL[x["plan"]], x["cfg"], x["mu"], "主" if x["main"] else "参考", _r(x["raw"], 4), _r(x["k0"], 4), _r(x["k3"], 4), "○" if x["ok0"] else "×", "○" if x["ok3"] else "×",
                     _r(x["d_raw"], 4), _r(x["d_k0"], 4), _r(x["d_k3"], 4), x["rank_raw"] if x["rank_raw"] else "", x["rank_k0"] if x["rank_k0"] else "", x["rank_k3"] if x["rank_k3"] else "",
                     "はい" if x["chg_rank"] else "いいえ", "はい" if x["chg_sign"] else "いいえ", "はい" if x["one_sided"] else "いいえ", "評価済み"])
    for pid_, e in D["info84"].items():
        if not e["status"].startswith("評価済み"):
            rows.append([PLAN_LABEL[pid_], "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", e["status"]])
    T["plans"] = (head, rows)
    # screen
    head = ["構成ID", "元の足切り（cash_v74）", "C1 生 枯渇50年 %", "K0 割引後 %", "K3 割引後 %", "C2 初期10年10%点/元本", "C3 最大DD90%点 %", "C4 削減年 %", "再判定 生（K12）", "再判定 K0", "再判定 K3", "K0 で元と同じ", "K3 で元と同じ"]
    sc = {k: screen85(D, k) for k in ("K12", "K0", "K3")}
    rows = []
    fmt = lambda f: "○" if not f else "×(" + ",".join(f) + ")"
    for cfg in p["grids"]["MAIN"]["configs"]:
        a0, a3, a12 = sc["K0"][cfg], sc["K3"][cfg], sc["K12"][cfg]
        rows.append([cfg, a12["orig"], _r(a12["raw"], 4), _r(a0["disc"], 4), _r(a3["disc"], 4), _r(a12["c2"], 4), _r(a12["c3"], 3), _r(a12["c4"], 3), fmt(a12["fail"]), fmt(a0["fail"]), fmt(a3["fail"]),
                     "はい" if (not a0["fail"]) == (a12["orig"] == "○") else "いいえ", "はい" if (not a3["fail"]) == (a12["orig"] == "○") else "いいえ"])
    T["screen"] = (head, rows)
    D["_screen"] = sc
    # sensitivity
    head = ["解釈", "名前", "グリッド", "構成ID", "μ(%)", "国保", "変種", "50 年破綻率 生 %", "条件", "判定値 %", "3% との差 pt", "割引後 %", "J1 反転", "J1r 反転", "J2 反転", "J5 反転"]
    rows = []
    for k in KORDER:
        for r in D["rows"]:
            e = eval_row(r, k, p)
            fl_ = {}
            for which, line in (("J1", 1.0), ("J1r", 1.0), ("J2", 2.0), ("J5", 5.0)):
                if which == "J1" and not (r["mu"] == 3 and r["mode"] == "中" and r["grid"] in ("MAIN", "V82")):
                    fl_[which] = ""
                    continue
                f = flips([dict(raw=r["raw50"], disc=e["disc"], n=r["n"])], line, p["near_se"])[0]
                fl_[which] = "反転" if f["flip"] else ("境界近傍" if f["near"] else "")
            okc = "" if e["ok"] is None else (f"{e['ok']:.4f}" if isinstance(e["ok"], float) else ("○" if e["ok"] else "×"))
            rows.append([k, KNAME[k], r["grid"], r["cfg"], r["mu"], r["mode"], r["plan"] or r["variant"], _r(r["raw50"], 4), okc, _r(e["value"], 4) if e["value"] is not None else "",
                         _r(e["margin"], 4) if e["margin"] is not None else "", _r(e["disc"], 4), fl_["J1"], fl_["J1r"], fl_["J2"], fl_["J5"]])
    T["sensitivity"] = (head, rows)
    return T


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
    T = dict(D["tables"])
    T["checks"] = checks_rows(D)
    return {n: T[n] for n in CSV_NAMES if n in T}


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, tbl in csv_tables(D).items():
        (d / f"v85_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


# ------------------------------------------------------------------ 検査
def _csv_float(s):
    return float(s)


def _find(D, grid, cfg, mu, mode="中", variant="-", plan=""):
    for r in D["rows"]:
        if r["grid"] == grid and r["cfg"] == cfg and r["mu"] == mu and r["mode"] == mode and r["variant"] == variant:
            return r
    raise KeyError((grid, cfg, mu, mode, variant))


def checks85(D) -> list:
    p = D["p"]
    L = []
    add = lambda no, item, value, crit, ok: L.append(_ck(no, item, value, crit, ok))
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    add("K01", "DEFAULTS ＝ spec.yaml の swr_discount_v85", "一致" if spec.get("swr_discount_v85") == DEFAULTS else "不一致", "完全一致", spec.get("swr_discount_v85") == DEFAULTS)
    main = [r for r in D["rows"] if r["grid"] == "MAIN"]
    v82 = [r for r in D["rows"] if r["grid"] == "V82"]
    v84 = [r for r in D["rows"] if r["grid"] == "V84"]
    per = len(p["grids"]["V84"]["configs"]) * len(p["mc"]["mus"])
    exp84 = (per * len(p["grids"]["V84"]["plans"])) if D["state84"] == "A" else 0
    nyear = len(D["tables"]["yearly"][1])
    ok = len(main) == 72 and len(v82) == 48 and len(v84) == exp84 and nyear == len(D["rows"]) * 50
    add("K02", "行数", f"MAIN {len(main)}・V82 {len(v82)}・V84 {len(v84)}（状態 {D['state84']}）・yearly {nyear}", f"MAIN 72・V82 48・V84 {exp84}・yearly＝行数×50", ok)
    # K03 再現
    cm = _csv_main_rows()
    dmax = 0.0
    for r in main:
        c = next(x for x in cm if x["構成ID"] == r["cfg"] and x["国保経路"] == r["mode"] and x["μ(%)"] == str(r["mu"]))
        dmax = max(dmax, abs(r["raw50"] - float(c["枯渇50年"])), abs(r["raw30"] - float(c["枯渇30年"])))
    v82csv = list(csv.DictReader(open(ROOT / "docs" / "pv_plan" / "v82_finance_mc.csv", encoding="utf-8")))
    for r in v82:
        c = next(x for x in v82csv if x["構成ID"] == r["cfg"] and x["μ(%)"] == str(r["mu"]) and x["変種"] == r["variant"])
        dmax = max(dmax, abs(r["raw50"] - float(c["枯渇50年 %"])), abs(r["raw30"] - float(c["枯渇30年 %"])))
    add("K03", "生の値の再現（MAIN 72＋V82 48）", f"最大差 {dmax:.4f}pt", "±0.001", dmax <= 0.001 + 1e-9)
    # K04
    d4 = 0.0
    d4b = 0.0
    for r in main:
        c = next(x for x in cm if x["構成ID"] == r["cfg"] and x["国保経路"] == r["mode"] and x["μ(%)"] == str(r["mu"]))
        d4 = max(d4, abs(r["stats"]["r_first"] - float(c["初年度取崩率"])))
        d4b = max(d4b, abs(r["stats"]["base0"] - r["cv_base0"]))
    mid = _find(D, "MAIN", "B65", 3)
    add("K04", "初年度の取り崩し率", f"r0 の最大差 {d4:.4f}・W1(t=0)−base0 の最大差 {d4b:.2e}・中 {mid['stats']['base0']:.2f} 万円", "r0 ＝ CSV ±0.001、W1(0) ＝ CV.base0 ±1e−6（中 758.3）", d4 <= 0.001 and d4b <= 1e-6 and abs(mid["stats"]["base0"] - 758.3) < 0.1)
    # K05
    viol = sum(r["stats"]["W1V1"]["viol"] for r in D["rows"])
    add("K05", "再構成の整合（生存 r≦1・枯渇の年 r>1−τ）", f"違反 {viol}（全 {len(D['rows'])} 行）", "違反 0", viol == 0)
    # K06
    mm = [r["stats"]["W1V1"]["med_max"] for r in main]
    b65 = _find(D, "MAIN", "B65", 3)["stats"]["W1V1"]["p90_max"]
    b100 = _find(D, "MAIN", "B100", 3)["stats"]["W1V1"]["p90_max"]
    b100_4 = _find(D, "MAIN", "B100", 4)["stats"]["W1V1"]["p90_max"]
    ok6 = max(mm) < 3.0 and 1.118 - 0.01 <= min(mm) and max(mm) <= 1.540 + 0.01 and abs(b65 - 3.401) <= 0.02 and abs(b100 - 8.369) <= 0.05 and abs(b100_4 - 2.925) <= 0.02
    add("K06", "既定 K0 の見込み", f"中央値の最大 {min(mm):.3f}〜{max(mm):.3f}%・B65 μ3 90% 点 {b65:.3f}・B100 μ3 {b100:.3f}・B100 μ4 {b100_4:.3f}", "全 72 行 < 3%（1.118〜1.540 ±0.01）、3.401±0.02、8.369±0.05、2.925±0.02", ok6)
    # K07
    dd7 = 0.0
    for r in D["rows"]:
        e = eval_row(r, "K0", p)
        dd7 = max(dd7, abs(e["disc"] - (0.5 * r["raw50"] if e["ok"] else r["raw50"])))
    a65, a80 = eval_row(_find(D, "MAIN", "B65", 3), "K0", p)["disc"], eval_row(_find(D, "MAIN", "B80", 3), "K0", p)["disc"]
    add("K07", "割引後（K0）", f"差 {dd7:.1e}・B65 μ3 中 {a65:.4f}・B80 μ3 中 {a80:.4f}", "○ の行は 0.5×生（差 <1e−12）、× は生。B65 0.2705・B80 1.017（±0.001）", dd7 < 1e-12 and abs(a65 - 0.2705) <= 0.001 and abs(a80 - 1.017) <= 0.001)
    # K08
    u5 = max(r["stats"]["W1V1"]["u5"] for r in D["rows"])
    add("K08", "U5（パス単位）の効果 0", f"P(破綻∧全年 r<3%) の最大 {u5:.4f}%", "全行で 0", u5 == 0.0)
    # K09
    fl = all_flips(D)
    j1 = {k: [f for f in fl[(k, "J1")] if f["flip"]] for k in ("K0", "K3")}
    b80 = next(f for f in fl[("K0", "J1")] if f["row"]["grid"] == "MAIN" and f["row"]["cfg"] == "B80" and f["row"]["mu"] == 3)
    add("K09", "反転（J1 公式）", f"K0 {len(j1['K0'])} 件・K3 {len(j1['K3'])} 件・B80 μ3 中 {b80['raw']:.3f}→{b80['disc']:.4f}（境界近傍 {'はい' if b80['near'] else 'いいえ'}）", "0 件・B80 は境界近傍", len(j1["K0"]) == 0 and len(j1["K3"]) == 0 and b80["near"])
    # K10
    def fset(k, w, grid="MAIN", mu=None, mode=None):
        return {(f["row"]["cfg"], f["row"]["mu"], f["row"]["mode"]) for f in fl[(k, w)] if f["flip"] and f["row"]["grid"] == grid and (mu is None or f["row"]["mu"] == mu) and (mode is None or f["row"]["mode"] == mode)}
    s5k0 = fset("K0", "J5", mu=3, mode="中")
    need5 = {("B100", 3, "中"), ("C1", 3, "中"), ("C2", 3, "中"), ("C3", 3, "中")}
    s5k3 = fset("K3", "J5", mu=3, mode="中")
    s2k0, s2k3 = fset("K0", "J2", mu=4, mode="中"), fset("K3", "J2", mu=4, mode="中")
    need2 = {("B100", 4, "中"), ("C1", 4, "中"), ("C2", 4, "中"), ("C3", 4, "中")}
    b80_2 = ("B80", 3, "中") in fset("K0", "J2") and ("B80", 3, "中") not in fset("K3", "J2")
    s1r = fset("K0", "J1r")
    need1r = {("B60", 3, "悲観"), ("B65", 3, "悲観"), ("B80", 3, "楽観")}
    ok10 = need5 <= s5k0 and not s5k3 and need2 <= s2k0 and need2 <= s2k3 and b80_2 and need1r <= s1r
    add("K10", "反転（参考線）", f"J5 K0 {sorted(c for c, m, md in s5k0 if m == 3 and md == '中')}・J5 K3 μ3 中 {len(s5k3)} 件・J2 μ4 中 K0/K3 {len(s2k0 & need2)}/{len(s2k3 & need2)}/4・B80 μ3 J2 K0 のみ {'はい' if b80_2 else 'いいえ'}・J1r {sorted(s1r & need1r)}",
        "J5 K0: B100・C1・C2・C3（μ3 中）、K3 は 0。J2: B100・C1・C2・C3（μ4 中）が K0・K3 の両方、B80（μ3 中）は K0 のみ。J1r K0: 悲観 μ3 B60・B65、楽観 μ3 B80", ok10)
    # K11
    sc = D["_screen"] if "_screen" in D else {k: screen85(D, k) for k in ("K12", "K0", "K3")}
    sets = {k: sorted(c for c, v in sc[k].items() if not v["fail"]) for k in sc}
    orig = sorted(r["構成ID"] for r in cm if r["国保経路"] == "中" and r["μ(%)"] == "3" and r["足切り"] == "○")
    ok11 = sets["K12"] == orig == sets["K0"] == sets["K3"] and orig == ["B60", "B65"]
    add("K11", "足切りの再判定", f"元 {orig}・生 {sets['K12']}・K0 {sets['K0']}・K3 {sets['K3']}", "{B60, B65} で一致", ok11)
    # K12
    pl = plans85(D)
    main_b65 = [x for x in pl if x["cfg"] == "B65" and x["plan"] in ("C0", "C5b", "E1")]
    rank_ok = all(not x["chg_rank"] for x in main_b65)
    ratio_ok = True
    for x in pl:
        if x["plan"] == "C5b" and x["ok0"] and next(y for y in pl if y["plan"] == "C0" and y["cfg"] == x["cfg"] and y["mu"] == x["mu"])["ok0"]:
            ratio_ok = ratio_ok and abs(x["d_k0"] - 0.5 * x["d_raw"]) < 1e-12
    one = sum(1 for x in pl if x["one_sided"] and x["plan"] in ("C5b", "E1"))
    add("K12", "プラン比較（B65 × μ3/4/5）", f"順位変化なし {'はい' if rank_ok else 'いいえ'}・K0 の差 ＝ 0.5×生の差 {'はい' if ratio_ok else 'いいえ'}・片方だけ ○ の行 {one} 件", "順位が生と割引後（K0・K3）で同じ・差が 0.5 倍・片方だけ ○ の件数を出す", rank_ok and ratio_ok)
    # K13
    if D["state84"] == "A":
        fin = all(np.isfinite(r["raw50"]) for r in v84) and all(D["info84"][i]["status"] == "評価済み" for i in p["grids"]["V84"]["plans"])
        add("K13", "v8.4（状態 A）", f"E1 ほか {len(v84)} 行すべて有限・状態 {D['info84']['E1']['status']}・初期差 E1 {D['info84']['E1']['d0']:.2f} 万円（{D['info84']['E1']['src']}）", "E1 の行が全セルで有限", fin and len(v84) == exp84)
    else:
        add("K13", "v8.4（状態 B）", "未評価（v8.4 未完成）", "値が空・人工 CSV で reeval_v84 が動く（T09）", all(e["status"].startswith("状態＝未評価") for e in D["info84"].values()))
    # K14
    st_ok = set(CV._T) == set(D["cv_state0"]) and all(CV._T[k] is v for k, v in D["cv_state0"].items())
    fh = finance_hash()
    add("K14", "状態の復元・finance 不変", f"CV._T 同一 {'はい' if st_ok else 'いいえ'}・UTILITY {LO.UTILITY}・finance {fh[1]}（{fh[2]} ファイル）", "CV._T 同一・UTILITY 11.8・finance ハッシュ ＝ v8.2 の FINANCE_SHA", st_ok and LO.UTILITY == D["util0"] == 11.8 and fh[0] == FINANCE_SHA and fh[2] == 26)
    # K15 は T14 で試験（2 回の write のバイト一致）。ここでは決定性の前提（LF のみ）を確認
    allcsv = "".join(csv_text(t) for n, t in D["tables"].items())
    add("K15", "出力の形式（LF のみ）", f"CR {allcsv.count(chr(13))} 個", "\\r なし（2 回の write のバイト一致は T14）", "\r" not in allcsv)
    # K16
    ch = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", "src", "finance"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    tracked_mod = [x for x in ch if not x.startswith("src/swr_discount_v85")]
    add("K16", "既存の不変（src・finance）", f"HEAD からの変更 {len(tracked_mod)} 件", "0 件（追加は src/swr_discount_v85.py のみ。brief・README・render_log・spec は追記のみを T15 で確認）", len(tracked_mod) == 0)
    return L


# ------------------------------------------------------------------ グラフ
def _plt():
    return P._plt()


def graph_rates(D, path: Path):
    plt, G = _plt()
    p = D["p"]
    fig, axs = plt.subplots(1, 2, figsize=(14, 6), facecolor="white", sharey=True)
    t = np.arange(50)
    top = 10.0
    for ax, mu in zip(axs, (3, 4)):
        c0 = _find(D, "V82", "B65", mu, "中", "base")["stats"]["yearly"]
        c5 = _find(D, "V82", "B65", mu, "中", "plan")["stats"]["yearly"]
        cl = lambda a: np.minimum(a, top)
        ax.fill_between(t, cl(c0["q10"]), cl(c0["q90"]), color="#cfd8e3", alpha=0.7, label="C0 の 10〜90% 点")
        ax.plot(t, cl(c0["q50"]), color="#444444", lw=2.0, label="C0 の中央値")
        ax.plot(t, cl(c0["q95"]), color="#444444", lw=1.2, ls=":", label="C0 の 95% 点")
        ax.plot(t, cl(c5["q50"]), color="#257de0", lw=1.6, ls="--", label="C5b の中央値")
        ax.plot(t, cl(c5["q90"]), color="#d08000", lw=1.6, ls="--", label="C5b の 90% 点")
        for arr in (c0["q95"], c5["q90"]):
            idx = np.where(arr > top)[0]
            if len(idx):
                ax.plot(idx, [top - 0.15] * len(idx), "^", color="#d03030", ms=4)
        ax.axhline(p["rule"]["threshold_pct"], color="#d03030", lw=1.6)
        ax.text(0.5, p["rule"]["threshold_pct"] + 0.12, "3% 未満なら 50 年破綻率を半分に（ユーザー指定の評価ルール）", color="#d03030", fontsize=9)
        ax.set_ylim(0, top)
        ax.set_xlabel("入居後の年 t（0＝1 年目）")
        ax.set_title(f"B65・国保 中・μ {mu}%（取り崩し額 ÷ 期初の運用資産、実質）", loc="left", color=G.INK, fontsize=11.5)
        ax.legend(fontsize=8.5, loc="upper left", bbox_to_anchor=(0.0, 0.88))
    axs[0].set_ylabel("取り崩し率 %（上限 10 で頭打ち。▲＝超え）")
    fig.suptitle("取り崩し率の経路（v8.5。破綻したパスは 3% 以上として数える。割引は評価ルールで統計的な実測ではない）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def graph_ruin(D, path: Path):
    plt, G = _plt()
    p = D["p"]
    cfgs = p["grids"]["MAIN"]["configs"]
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(14, 7), facecolor="white", gridspec_kw={"width_ratios": [4.2, 1.0]})
    floor = 0.01
    fl = all_flips(D)
    flipped = {(f["line"], f["row"]["cfg"], f["row"]["mu"], f["row"]["mode"], k) for (k, w), lst in fl.items() for f in lst if f["flip"] and f["row"]["grid"] == "MAIN" and f["row"]["mode"] == "中" and w != "J1r"}
    for i, cfg in enumerate(cfgs):
        for j, mu in enumerate((3, 4, 5)):
            r = _find(D, "MAIN", cfg, mu)
            x = i + (j - 1) * 0.26
            raw = max(r["raw50"], floor)
            e0, e3 = eval_row(r, "K0", p), eval_row(r, "K3", p)
            ax.plot([x - 0.06], [raw], "o", mfc="none", mec="#333333", ms=7, label="生の値" if (i, j) == (0, 0) else None)
            ax.plot([x], [max(e0["disc"], floor)], "o", color="#257de0", ms=6, label="割引後 K0（既定）" if (i, j) == (0, 0) else None)
            ax.plot([x + 0.06], [max(e3["disc"], floor)], "D", color="#e09000", ms=5.5, label="割引後 K3（保守）" if (i, j) == (0, 0) else None)
            ax.plot([x, x], [raw, max(e0["disc"], floor)], color="#bbbbbb", lw=0.8, zorder=0)
            if any(((ln, cfg, mu, "中", k) in flipped) for ln in (1.0, 2.0, 5.0) for k in ("K0", "K3")):
                ax.plot([x], [max(e0["disc"], floor)], "o", mfc="none", mec="#d03030", ms=14, mew=1.6)
            if e0["near"] or abs(e0["disc"] - 1.0) <= 2 * 0.5 * r["se50"]:
                ax.text(x + 0.1, max(e0["disc"], floor), "≈", color="#d03030", fontsize=11, va="center")
        ax.text(i, 0.0115, cfg, ha="center", va="bottom", fontsize=9, color=G.MUTED)
    for yv, ls, nm in ((1.0, "-", "1.0%（J1・公式の足切り）"), (2.0, ":", "2.0%（J2）"), (5.0, ":", "5.0%（J5）")):
        ax.axhline(yv, color="#555555", lw=1.2 if ls == "-" else 0.9, ls=ls)
        ax.text(len(cfgs) - 0.45, yv * 1.05, nm, ha="right", fontsize=8.5, color="#555555")
    ax.set_yscale("log")
    ax.set_ylim(0.01, 10)
    ax.set_xlim(-0.6, len(cfgs) - 0.4)
    ax.set_xticks(range(len(cfgs)))
    ax.set_xticklabels([f"{c}\nμ3・4・5%" for c in cfgs], fontsize=8.5)
    ax.set_ylabel("50 年破綻率 %（対数。国保 中・N=100,000）")
    ax.set_title("生の値（○）と割引後（●＝K0 既定、◆＝K3 保守）。赤丸＝割引だけで線の合否が反転、≈＝境界近傍", loc="left", color=G.INK, fontsize=11)
    ax.legend(fontsize=8.5, loc="upper left")
    for j, mu in enumerate((3, 4, 5)):
        for k, (pid_, col) in enumerate((("base", "#777777"), ("plan", "#257de0"))):
            r = _find(D, "V82", "B65", mu, "中", pid_)
            e0 = eval_row(r, "K0", p)
            x = j + (k - 0.5) * 0.3
            bx.plot([x], [max(r["raw50"], floor)], "o", mfc="none", mec=col, ms=7)
            bx.plot([x], [max(e0["disc"], floor)], "o", color=col, ms=6)
    bx.axhline(1.0, color="#555555", lw=1.0)
    bx.set_yscale("log")
    bx.set_ylim(0.01, 10)
    bx.set_xticks(range(3))
    bx.set_xticklabels(["μ3%", "μ4%", "μ5%"], fontsize=8.5)
    bx.set_title("B65: C0（灰）・C5b（青）\n生（○）／割引後（●）", loc="left", color=G.INK, fontsize=9.5)
    fig.suptitle("50 年破綻率の割引後の値（v8.5。割引はユーザー指定の評価ルールで統計的な実測ではない。生の値を必ず併記）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_rates(D, docs / "swr_discount_v85_rates.png")
    graph_ruin(D, docs / "swr_discount_v85_ruin.png")


# ------------------------------------------------------------------ 文書
def _p3(x):
    return f"{x:.3f}"


def _p4(x):
    return f"{x:.4f}"


def _ok(e):
    return "○" if e["ok"] else "×"


def _main_mid(D):
    return [r for r in D["rows"] if r["grid"] == "MAIN" and r["mode"] == "中"]


def stats_summary(D):
    """結論・ブリーフ・README で使う要約値。"""
    p = D["p"]
    main = [r for r in D["rows"] if r["grid"] == "MAIN"]
    mm = [r["stats"]["W1V1"]["med_max"] for r in D["rows"]]
    r0 = {m: next(r for r in main if r["cfg"] == "B65" and r["mu"] == 3 and r["mode"] == m)["stats"]["W1V1"]["r0"] for m in ("楽観", "中", "悲観")}
    n_ok0 = sum(1 for r in D["rows"] if eval_row(r, "K0", p)["ok"])
    n_ok3 = sum(1 for r in D["rows"] if eval_row(r, "K3", p)["ok"])
    fl = all_flips(D)
    nflip = {(k, w): sum(1 for f in lst if f["flip"]) for (k, w), lst in fl.items()}
    return dict(mm_min=min(mm), mm_max=max(mm), r0=r0, n_rows=len(D["rows"]), n_ok0=n_ok0, n_ok3=n_ok3, nflip=nflip, fl=fl)


def _cell(D, plan, cfg, mu):
    for r in D["rows"]:
        if plan_id(r) == plan and r["cfg"] == cfg and r["mu"] == mu:
            return r
    return None


def conclusion_lines(D) -> list:
    p = D["p"]
    s = stats_summary(D)
    sc = D["_screen"]
    pl = plans85(D)
    b65 = {mu: {x["plan"]: x for x in pl if x["cfg"] == "B65" and x["mu"] == mu} for mu in (3, 4, 5)}
    nf = s["nflip"]
    L = []
    L.append(f"1. **評価ルール**（ユーザー指定）: 毎年の取り崩し額の総額が年率で時価総額の 3% 未満までなら 50 年破綻率を半分に割り引く。既定の解釈は「行（計画）ごとに、年ごとの取り崩し率の中央値が 50 年のすべてで 3% 未満」（K0）。")
    L.append(f"2. この家計の取り崩し率は初年度 {s['r0']['楽観']:.2f}〜{s['r0']['悲観']:.2f}%（国保 楽観〜悲観、中 {s['r0']['中']:.2f}%）で 3% よりかなり低い。年次中央値の最大は全 {s['n_rows']} 行で {s['mm_min']:.3f}〜{s['mm_max']:.3f}%。")
    L.append(f"3. 既定（K0）では {s['n_ok0']}／{s['n_rows']} 行が条件を満たし、割引後の 50 年破綻率は生の値の半分になる。保守（K3: 年ごとの 90% 点が 50 年すべて 3% 未満）では {s['n_ok3']}／{s['n_rows']} 行で、μ3%・国保 中は全構成が条件を満たさない。")
    L.append(f"4. 割引だけで合否が反転する行: 公式の足切り（J1: 50 年枯渇 ≦ 1.0%・μ3%・国保 中）では K0 {nf[('K0', 'J1')]} 件・K3 {nf[('K3', 'J1')]} 件（B80 は 2.034→1.017% で 1.0% を僅かに上回る境界近傍）。参考線では K0 の J2 で {nf[('K0', 'J2')]} 件・J5 で {nf[('K0', 'J5')]} 件が反転、K3 は J2 で {nf[('K3', 'J2')]} 件・J5 で {nf[('K3', 'J5')]} 件。")
    c = b65[4]
    one = [x for x in pl if x["one_sided"]]
    chg = any(x["chg_rank"] or x["chg_sign"] for x in pl if x["cfg"] == "B65")
    t5 = (f"5. 比較（B65・μ4%）: C0 {c['C0']['raw']:.3f}→{c['C0']['k0']:.4f}%、C5b {c['C5b']['raw']:.3f}→{c['C5b']['k0']:.4f}%" + (f"、E1 {c['E1']['raw']:.3f}→{c['E1']['k0']:.4f}%" if "E1" in c else "") + "（生→K0 割引後）。"
          + ("割引で順位または差の符号が変わる行がある（8 章）。" if chg else "B65 では全 μ で C0・C5b・E1 の順位と差の符号は割引で変わらない。")
          + (f"参考行では C0 と片方だけ条件を満たす行が {len(one)} 件あり（" + "、".join(f"{x['plan']}・{x['cfg']}・μ{x['mu']}%" for x in one[:6]) + "。保守 K3 の判定による）、割引だけで比較が変わる（8 章）。" if one else ""))
    L.append(t5)
    L.append(f"6. 資産配分の足切りの再判定は K0・K3 とも合格 {sorted(k for k, v in sc['K0'].items() if not v['fail'])}（元と同じ）。v7.4 の配分の選択（B65）は変わらない。")
    L.append("7. 割引は評価ルールの適用で、MC・finance・図面・3D は変更していない。全表で生の値と割引後を併記する。")
    return L


def _kk(D, k):
    p = D["p"]
    return {_key(r): eval_row(r, k, p) for r in D["rows"]}


def build_md(D) -> str:
    p = D["p"]
    s = stats_summary(D)
    sc = D["_screen"]
    fl = s["fl"]
    L = []
    w = L.append
    w("# v8.5 取り崩し率 3% 未満なら 50 年破綻率を半分に割り引く評価ルール（swr_discount_v85）\n")
    w("依頼（原文）: 「資産運用は毎年の取り崩し額の総額が年率で時価総額の3%未満までなら50年破綻率を半分に割引きます。」\n")
    w("## 1. 結論\n")
    L.extend(conclusion_lines(D))
    w("")
    w("## 2. 注意: 割引はユーザー指定の評価ルールで、統計的な実測ではない\n")
    w("生の値は MC（モンテカルロ、N=100,000）の推定値（標準誤差つき）、割引後は評価ルールを当てはめた評価値であり、統計的な実測ではない。全表で生の値と割引後を併記する。"
      "割引後の値を「破綻確率」とは呼ばず「割引後の 50 年破綻率（評価値）」と呼ぶ。割引の根拠（3% ルールの出典・経験則）は本版では評価しない（未確認 SW3）。\n")
    w("## 3. ルールの解釈\n")
    w(_tbl(["論点", "既定", "代替（感度 10 章）"], [
        ["Q1 取り崩し額", "W1 純取り崩し＝R3 の削減後の生活費 D ＋ 国保・固都税・修繕・保険・光熱（売電収入・買電減は光熱の中で反映済み）", "W2 税込み上限 ＝ W1÷(1−0.20315)、W3 生活費のみ、W4 計画額（削減前）"],
        ["Q1' 年金・その他の収入", "モデルに年金収入は無い（0）。売電収入は v8.2 の光熱の中で差し引き済み", "—"],
        ["Q2 時価総額", "V1 期初の運用資産の合計（株・債券・現金、実質、その年の取り崩しの前）", "V2 現金のバケツを除く"],
        ["Q3 判定の単位", "U1 行（計画）単位。年ごとの取り崩し率の中央値が 50 年すべて 3% 未満", "U2 初年度のみ、U3 保守（90% 点）、U4 期間平均、U5 パス単位、U6 比例"],
        ["Q4 境界", "3% ちょうどは含まない（3% 未満）", "≦ 3%（K1）"],
        ["Q5 割引の対象", "50 年破綻率の報告値・判定値だけ。MC・パス・終価・30 年枯渇は変えない", "参考列: 30 年枯渇にも同じ割引（判定には使わない）"],
        ["Q6 割引の強さ", "0.5 倍（固定）", "—"]]))
    w("")
    w("破綻した年以降のパスは取り崩し率を +∞（番兵 1e9。3% 以上）として数える。分位数は `np.quantile(..., method=\"lower\")`。\n")
    w("**U5（パス単位）が意味を持たない理由**: 「パスごとに 50 年すべて 3% 未満だったパスの破綻だけを半分に数える」と読むと、破綻するパスは破綻の年に取り崩しが運用資産の（1−τ）を上回る（r > 約 80%）ので、必ず 3% 以上の年を持つ。"
      f"よって P(破綻 ∧ 全年 3% 未満) ＝ 0 で、割引の効果は常に 0 になる（実測: 全 {s['n_rows']} 行で最大 {max(r['stats']['W1V1']['u5'] for r in D['rows']):.4f}%）。ルールとして無意味なので既定にしない。\n")
    w("## 4. 取り崩し率の求め方\n")
    w("finance は変更していない。`CV.run_row` は集計値しか返さないので、同じ手順で `PM.simulate` を直接呼んでパスを受け取り、`simulate` の R3 の式を写して各年の取り崩し額を再構成する。")
    w("- fixed[t] ＝ 国保[t] ＋ 修繕 ＋ 保険 ＋ 光熱[t] ＋ 固都税[t]（lumps）、pen[t] ＝ 年金（0）、base0 ＝ d0 ＋ fixed[0] − pen[0]")
    w("- level の漸化式（ratio ＝ 期初の運用資産 ÷ W0）: ratio ≧ 0.9 → 0、< 0.6 → 2、< 0.8 → max(level, 1)、それ以外は前年のまま")
    w("- D ＝ max(d0 − level×0.1×base0, 0)、**W1 ＝ max(D ＋ fixed − pen, 0)**、W3 ＝ D、W4 ＝ base[t]、W2 ＝ W1÷(1−τ)。取り崩し率 ＝ W ÷ V（V1 は運用資産の合計、V2 は現金を除く）\n")
    ck = {k["no"]: k for k in D["checks"]}
    w(f"再現の照合: {ck['K03']['value']}（cash_v74_results.csv の MAIN 72 行・v82_finance_mc.csv の 48 行と ±0.001）。初年度: {ck['K04']['value']}。整合: {ck['K05']['value']}。\n")
    w("## 5. 取り崩し率の経路\n")
    w("![取り崩し率の経路](swr_discount_v85_rates.png)\n")
    head = ["構成", "μ%", "国保", "50 年破綻率 生 %", "初年度 r0 %", "中央値の最大 %", "90% 点の最大 %", "95% 点の最大 %", "期間平均の中央値 %"]
    rows = []
    for r in D["rows"]:
        if r["grid"] == "MAIN" and r["mode"] == "中":
            x = r["stats"]["W1V1"]
            rows.append([r["cfg"], r["mu"], r["mode"], _p3(r["raw50"]), _p3(x["r0"]), _p3(x["med_max"]), _p3(x["p90_max"]), _p3(x["p95_max"]), _p3(x["u4"])])
    w("MAIN（cash_v74）・国保 中の 24 行。楽観・悲観を含む全行は `v85_rates.csv`、年次の分位点は `v85_yearly.csv`。\n")
    w(_tbl(head, rows))
    w("")
    w("## 6. 割引の判定と割引後の値\n")
    w("K0＝既定（年ごとの中央値の最大 < 3%）、K3＝保守（年ごとの 90% 点の最大 < 3%）。割引後は 50 年破綻率（評価値）。\n")
    head = ["構成", "μ%", "国保", "50 年破綻率 生 %", "K0 条件", "K0 割引後 %", "K3 条件", "K3 割引後 %"]
    rows = []
    for r in D["rows"]:
        if r["grid"] == "MAIN" and r["mode"] == "中":
            e0, e3 = eval_row(r, "K0", p), eval_row(r, "K3", p)
            rows.append([r["cfg"], r["mu"], r["mode"], _p3(r["raw50"]), _ok(e0), _p4(e0["disc"]), _ok(e3), _p4(e3["disc"])])
    w("### 6.1 MAIN（国保 中）\n")
    w(_tbl(head, rows))
    w("")
    n_mode = {m: (sum(1 for r in D["rows"] if r["grid"] == "MAIN" and r["mode"] == m and eval_row(r, "K0", p)["ok"]), sum(1 for r in D["rows"] if r["grid"] == "MAIN" and r["mode"] == m and eval_row(r, "K3", p)["ok"])) for m in ("楽観", "中", "悲観")}
    w("国保の経路ごとの条件を満たす行数（MAIN 24 行中、K0／K3）: " + "・".join(f"{m} {a}／{b}" for m, (a, b) in n_mode.items()) + "。\n")
    w("### 6.2 v8.2（B65・B60・B100・C3 × μ × 変種、国保 中）\n")
    head = ["構成", "μ%", "変種", "50 年破綻率 生 %", "K0 条件", "K0 割引後 %", "K3 条件", "K3 割引後 %"]
    rows = []
    for r in D["rows"]:
        if r["grid"] == "V82":
            e0, e3 = eval_row(r, "K0", p), eval_row(r, "K3", p)
            rows.append([r["cfg"], r["mu"], r["variant"], _p3(r["raw50"]), _ok(e0), _p4(e0["disc"]), _ok(e3), _p4(e3["disc"])])
    w(_tbl(head, rows))
    w("")
    w("## 7. 割引だけで合否が反転する行\n")
    w("反転＝生の値は線を超える（不合格）が、割引後は線以下（合格）。線: J1＝公式の足切り 1.0%（μ3%・国保 中、MAIN と v8.2）、J1r＝同じ 1.0% を全行に当てた参考、J2＝2.0%、J5＝5.0%。"
      "境界近傍＝線との差が MC の標準誤差の 2 倍以内。逆向き（割引で不合格になる）は起きない。\n")
    head = ["解釈", "線", "グリッド", "構成", "μ%", "国保", "変種", "50 年破綻率 生 %", "割引後 %", "判定"]
    rows = []
    for (k, wh), lst in fl.items():
        for f in lst:
            r = f["row"]
            if (f["flip"] or f["near"]) and (r["grid"] in ("MAIN", "V82") or k == "K0") and (wh != "J1r" or f["flip"]):
                if wh == "J1r" and r["mode"] == "中":
                    continue
                rows.append([k, wh, r["grid"], r["cfg"], r["mu"], r["mode"], r["plan"] or r["variant"], _p3(f["raw"]), _p4(f["disc"]), ("反転" if f["flip"] else "") + ("・境界近傍" if f["near"] and f["flip"] else ("境界近傍" if f["near"] else ""))])
    w(_tbl(head, rows))
    w("")
    w(f"件数（反転）: J1 K0 {s['nflip'][('K0', 'J1')]}・K3 {s['nflip'][('K3', 'J1')]}／J1r K0 {s['nflip'][('K0', 'J1r')]}・K3 {s['nflip'][('K3', 'J1r')]}／J2 K0 {s['nflip'][('K0', 'J2')]}・K3 {s['nflip'][('K3', 'J2')]}／J5 K0 {s['nflip'][('K0', 'J5')]}・K3 {s['nflip'][('K3', 'J5')]}。"
      "公式の足切りでは反転は無く、資産配分の選択は変わらない。保守（K3）では μ3% の行は割り引かれないので J5 は反転しない。\n")
    w("## 8. プランの比較（C0・C5b・E1）\n")
    w("C0＝屋根なし（v8.2 の base）、C5b＝v8.2 の本計画（plan）、E1＝v8.4 の経済最良。主の比較は B65 × μ 3/4/5% × 国保 中。順位は C0・C5b・E1 の 50 年破綻率の小さい順。\n")
    head = ["プラン", "μ%", "50 年破綻率 生 %", "K0 割引後 %", "K3 割引後 %", "C0 との差 生 pt", "C0 との差 K0 pt", "C0 との差 K3 pt", "順位 生/K0/K3", "割引で順位が変わる", "割引で差の符号が変わる"]
    rows = []
    for x in plans85(D):
        if x["cfg"] == "B65":
            rows.append([PLAN_LABEL[x["plan"]], x["mu"], _p3(x["raw"]), _p4(x["k0"]), _p4(x["k3"]), f"{x['d_raw']:+.4f}", f"{x['d_k0']:+.4f}", f"{x['d_k3']:+.4f}",
                         f"{x['rank_raw']}/{x['rank_k0']}/{x['rank_k3']}" if x["rank_raw"] else "—", "はい" if x["chg_rank"] else "いいえ", "はい" if x["chg_sign"] else "いいえ"])
    w(_tbl(head, rows))
    w("")
    one = [x for x in plans85(D) if x["one_sided"]]
    w(f"C0 と片方だけ条件を満たす行（割引だけで比較が変わる唯一の経路）: {len(one)} 件" + ("。" if not one else "（" + "、".join(f"{PLAN_LABEL[x['plan']]}・{x['cfg']}・μ{x['mu']}%" for x in one[:12]) + "）。") + " B60・B100・C3 の参考行は `v85_plans.csv`。\n")
    w("## 9. 資産配分の足切りの再判定\n")
    w("v7.2 の足切り 4 条件のうち C1（枯渇 50 年・μ3%・国保 中 ≦ 1.0%）だけを割引後の値で置き換え、C2〜C4 は cash_v74_results.csv の値のまま再判定した。\n")
    head = ["構成", "元の足切り", "C1 生 %", "K0 割引後 %", "K3 割引後 %", "再判定 生", "再判定 K0", "再判定 K3"]
    fmt = lambda f: "○" if not f else "×(" + ",".join(f) + ")"
    rows = [[c, sc["K12"][c]["orig"], _p3(sc["K12"][c]["raw"]), _p4(sc["K0"][c]["disc"]), _p4(sc["K3"][c]["disc"]), fmt(sc["K12"][c]["fail"]), fmt(sc["K0"][c]["fail"]), fmt(sc["K3"][c]["fail"])] for c in p["grids"]["MAIN"]["configs"]]
    w(_tbl(head, rows))
    w("")
    w(f"合格の集合は元 {sorted(c for c, v in sc['K12'].items() if not v['fail'])}・K0 {sorted(c for c, v in sc['K0'].items() if not v['fail'])}・K3 {sorted(c for c, v in sc['K3'].items() if not v['fail'])}。"
      "B80 は割引後 1.017% で C1（1.0%）を僅かに上回り、C2・C3 でも不合格。合格の集合が変わらないので v7.4 の配分の選択（B65）は変わらない。\n")
    w("## 10. 感度（K1〜K11）\n")
    w("既定 K0 と割引後の値が異なる行の数と例を示す（K5・K6 の「○の行数」は効果のある行の数。全行は `v85_sensitivity.csv`）。\n")
    base0 = _kk(D, "K0")
    head = ["解釈", "名前", "○の行数/全行", "K0 と割引後が異なる行の数", "例（構成・μ%・国保 → 50 年破綻率 生 / K0 割引後 / 当該解釈 割引後）"]
    rows = []
    for k in KORDER[1:12]:
        ek = _kk(D, k)
        okn = sum(1 for e in ek.values() if (e["ok"] if isinstance(e["ok"], bool) else (e["ok"] or 0) > 0))
        diff = [r for r in D["rows"] if abs(ek[_key(r)]["disc"] - base0[_key(r)]["disc"]) > 1e-12]
        ex = "；".join(f"{r['cfg']}・μ{r['mu']}・{r['mode']}・{r['plan'] or r['variant']} → {r['raw50']:.3f} / {base0[_key(r)]['disc']:.4f} / {ek[_key(r)]['disc']:.4f}" for r in diff[:3])
        rows.append([k, KNAME[k], f"{okn}/{len(D['rows'])}", len(diff), ex or "（差なし）"])
    w(_tbl(head, rows))
    w("")
    w("K5（パス単位）は割引後 ＝ 生の値（効果 0）。K6（比例）は f（全パス・全年のうち 3% 未満の割合）に比例して割り引く。K12 は割引なし（生の値）。\n")
    w("## 11. v8.4 との関係\n")
    st = D["state84"]
    w(f"v8.4（経済最良プラン）は状態 {st}（" + ("コミット済みで docs/best_plan/v84_plans.csv を読んだ" if st == "A" else "未完成のため読んでいない。E1 の行は『未評価（v8.4 未完成）』で値は空") + "）。")
    if st == "A":
        w("v8.4 の E1 は基準計画 B0（finance の既定＝t0）との差の現金収支で評価されている【仮定 Q7】。オーバーレイは v8.2 の `make_totals` と同じ手順で、初期費用の差 Δ0 を t=0 に一度、年ごとの差の現金収支 g_t を光熱の経路（util0 − g_t）として足す。"
          "g_t は V1（税引後）の 20・30・50 年の累計から区分一定で作る【仮定 Q8】（t<20: (V1(20)+Δ0)/20、20≦t<30: (V1(30)−V1(20))/10、30≦t<50: (V1(50)−V1(30))/20）。更新費の時期は均される。")
        head = ["プラン", "状態", "Δ0 万円", "V1 税引後 20/30/50 年 万円", "g_t（t<20／20〜29／30〜49）万円/年", "Δ0 の出どころ"]
        rows = []
        for pid_, e in D["info84"].items():
            if e.get("g") is not None:
                g = e["g"]
                rows.append([PLAN_LABEL[pid_], e["status"], f"{e['d0']:.2f}", "／".join(f"{e['v1'][N]:.1f}" for N in (20, 30, 50)), f"{g[0]:.3f}／{g[20]:.3f}／{g[30]:.3f}", e["src"]])
            else:
                rows.append([PLAN_LABEL[pid_], e["status"], "", "", "", ""])
        w("")
        w(_tbl(head, rows))
        w("")
        w("v84_plans.csv に初期費用の列が無いため、Δ0 は best_plan_v84 の初期費用の式（空調＋ランドリー機器＋ランドリー構成＋PV の追加費用＋V1 のポリカ屋根）で基準計画との差を補った【仮定 Q9】。PV の追加費用が t=0 の費用か更新費かは区別できないので、Δ0 は近似である。\n")
    w("後で v8.4 を更新したときの再評価: `python3 src/swr_discount_v85.py --reeval-v84 [--v84-csv PATH]`（E1 ほかの行だけを計算して plans.csv と本書の該当節を置き換える）。\n")
    w("## 12. finance・本番との関係\n")
    w("- finance は変更していない（ハッシュは v8.2 の FINANCE_SHA と一致）。MC は再実行のみで、seed ＝ `PM.SEED`・N=100,000。生の値は cash_v74_results.csv・v82_finance_mc.csv と ±0.001 で一致する。")
    w("- `dist` の図面・3D・CG・IFC は再生成していない。`dist/render/render_log.json` に `stale_note_v85` を追記しただけ（`stale_since` は v7.0 のまま）。")
    w("- 既存の src・既存の生成物は書き換えていない。新規は swr_discount_v85.py・本書・CSV 8 本・PNG 2 枚・試験・spec.yaml の追記・ブリーフ 1 章・README・render_log のみ。\n")
    w("## 13. 【仮定】・未確認事項\n")
    w(_tbl(["ID", "内容"], [["Q1", "取り崩し額＝W1 純取り崩し。売却益課税は含めない（上限 W2 を感度）"], ["Q1'", "年金収入はモデルに無い（0）。売電収入は v8.2 の光熱の中で差し引き済み"], ["Q2", "時価総額＝期初の運用資産の合計（取り崩しの前）"],
                   ["Q3", "判定は行（計画）単位。年ごとの中央値が 50 年すべて 3% 未満（破綻後の年は 3% 以上）"], ["Q4", "3% ちょうどは含まない"], ["Q5", "割引は 50 年破綻率の報告値・判定値だけ"], ["Q6", "割引は 0.5 倍"],
                   ["Q7", "v8.4 の B0 は finance の t0 に当たる"], ["Q8", "v8.4 の年次の値が無ければ 20・30・50 年の累計から区分一定の年額を作る"], ["Q9", "v8.4 の CSV に初期費用の列が無いとき、v8.4 の初期費用の式で補う（近似）"],
                   ["SW1", "ルールの意図（代表的な経路か保守的か）。K0 と K3 で結論が変わる行（μ3%）がある。施主の意図が分かれば既定を見直す"], ["SW2", "「取り崩し額」に住宅費・税を含めるか（W1〜W4）"],
                   ["SW3", "割引の根拠（3% ルールの出典・経験則）。本版はユーザー指定として扱い、統計的な裏付けは評価しない"], ["SW4", "年金・相続・一時金をモデルに入れた場合は取り崩し率が下がる（再評価が要る）"],
                   ["SW5", "v8.4 の年次の現金収支（更新費の時期）が CSV に無い場合の近似（Q8・Q9）の誤差"]]))
    w("")
    w("数値は ±30%・メーカー見積なし・所在不定（S0）の日射モデルと finance の家計モデルによる。\n")
    w("## 14. 生成物・実行方法・試験\n")
    w("`src/swr_discount_v85.py`・`docs/swr_discount_v85.md`・`docs/swr_discount/v85_{rates,yearly,discount,flips,plans,screen,sensitivity,checks}.csv`・`docs/swr_discount_v85_{rates,ruin}.png`・`spec.yaml` の `swr_discount_v85`（追記のみ）・`tests/test_v85.py`。"
      "`python3 src/swr_discount_v85.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）。\n")
    w(_tbl(["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D["checks"]]))
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ ブリーフ・README・render_log
def brief_text(D, N=90) -> str:
    p = D["p"]
    s = stats_summary(D)
    sc = D["_screen"]
    pl = plans85(D)
    nf = s["nflip"]
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 依頼と解釈\n")
    w("施主の依頼: 「資産運用は毎年の取り崩し額の総額が年率で時価総額の3%未満までなら50年破綻率を半分に割引きます。」これは**ユーザー指定の評価ルール**で、統計的な実測ではない。"
      "既定の解釈（K0）: 取り崩し額＝R3 の削減後の生活費＋国保・固都税・修繕・保険・光熱（売電は光熱の中で反映済み）、時価総額＝期初の運用資産の合計、判定は行（計画）ごとに年ごとの取り崩し率の中央値が 50 年すべて 3% 未満、3% ちょうどは含まない、割引は 50 年破綻率の報告値だけ（0.5 倍）。"
      "代替の解釈（初年度のみ・90% 点の保守・期間平均・パス単位・比例・税込み・生活費のみ・現金を除く時価）は感度（K1〜K11）で併記する。MC・finance は変更していない。\n")
    w(f"### {N}.2 取り崩し率の水準\n")
    w(f"初年度の取り崩し率は {s['r0']['楽観']:.2f}〜{s['r0']['悲観']:.2f}%（国保 楽観〜悲観、中 {s['r0']['中']:.2f}%）で 3% よりかなり低い。年次中央値の最大は全 {s['n_rows']} 行で {s['mm_min']:.3f}〜{s['mm_max']:.3f}%。"
      "年ごとの 90% 点（保守）は μ3% の B65 で最大 3.4%、B100 で 8.4% まで上がり、3% 未満にならない。\n")
    w(f"### {N}.3 割引後の値と反転\n")
    w(f"K0 で条件を満たすのは {s['n_ok0']}／{s['n_rows']} 行（すべて半分）、K3 では {s['n_ok3']}／{s['n_rows']} 行。公式の足切り（J1: 50 年枯渇 ≦ 1.0%・μ3%・国保 中）で割引だけで合否が反転する行は K0 {nf[('K0', 'J1')]} 件・K3 {nf[('K3', 'J1')]} 件（B80 は 2.034→1.017% で境界近傍）。"
      f"参考線では K0 の J2（2.0%）で {nf[('K0', 'J2')]} 件・J5（5.0%）で {nf[('K0', 'J5')]} 件が反転する。足切りの再判定の合格は {sorted(k for k, v in sc['K0'].items() if not v['fail'])} のままで、v7.4 の配分（B65）は変わらない。\n")
    w(f"### {N}.4 プランの比較（C0・C5b・E1）\n")
    b = {x["plan"]: x for x in pl if x["cfg"] == "B65" and x["mu"] == 4}
    w(f"B65・μ4%・国保 中（生→K0 割引後）: C0 {b['C0']['raw']:.3f}→{b['C0']['k0']:.4f}%、C5b {b['C5b']['raw']:.3f}→{b['C5b']['k0']:.4f}%" + (f"、E1 {b['E1']['raw']:.3f}→{b['E1']['k0']:.4f}%" if "E1" in b else "（E1 は未評価）") +
      "。順位と差の符号は " + ("割引で変わらない。" if not any(x["chg_rank"] or x["chg_sign"] for x in pl if x["cfg"] == "B65") else "割引で変わる行がある（md 8 章）。") + "\n")
    w(f"### {N}.5 注意\n")
    w("割引後の値は評価ルールを当てはめた評価値で、統計的な実測ではない。「破綻確率」とは呼ばず、全表で生の値を併記する。割引の根拠（3% ルールの出典）は未評価。数値は ±30%・メーカー見積なし・所在不定。\n")
    w(f"### {N}.6 生成物・未確認\n")
    w("`src/swr_discount_v85.py`・`docs/swr_discount_v85.md`・`docs/swr_discount/v85_*.csv`（8 本）・`docs/swr_discount_v85_{rates,ruin}.png`・`spec.yaml` の `swr_discount_v85`（追記のみ）・`tests/test_v85.py`。"
      "未確認: ルールの意図（SW1）、取り崩し額に住宅費・税を含めるか（SW2）、割引の根拠（SW3）、v8.4 の年次の現金収支の近似（SW5）。v7.8〜v8.1 の `--write` は再実行しない。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    s = stats_summary(D)
    sc = D["_screen"]
    nf = s["nflip"]
    return (f"**v8.5**（取り崩し率 3% 未満の 50 年破綻率の割引）: ユーザー指定の評価ルール「毎年の取り崩し額が年率で時価総額の 3% 未満なら 50 年破綻率を半分に割り引く」を既存の MC の再実行に当てはめた評価（統計的な実測ではない。生の値と併記）。"
            f"この家計の取り崩し率は初年度 {s['r0']['楽観']:.2f}〜{s['r0']['悲観']:.2f}% で、既定の解釈（年ごとの中央値）では全 {s['n_rows']} 行中 {s['n_ok0']} 行が条件を満たして半分になる。保守（90% 点）では {s['n_ok3']} 行。"
            f"公式の足切り（枯渇 ≦ 1.0%）で割引だけで反転する行は無く（K0 {nf[('K0', 'J1')]}・K3 {nf[('K3', 'J1')]} 件）、配分の選択（B65）は不変。C0・C5b・E1 の順位も変わらない。"
            "finance は変更していない（MC の再実行のみ）。`dist/render/render_log.json` に `stale_note_v85`。"
            "`python3 src/swr_discount_v85.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v85.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v85", None)
    d["stale_note_v85"] = STALE_V85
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
    art = "- `docs/swr_discount_v85.md`・`docs/swr_discount/v85_*.csv`・`docs/swr_discount_v85_{rates,ruin}.png`（v8.5：取り崩し率 3% 未満の 50 年破綻率の割引。`src/swr_discount_v85.py`）"
    cmds = ["python3 src/swr_discount_v85.py --write          # v8.5 取り崩し率 3% 未満の割引（CSV 8 本・PNG 2 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v85.py -q           # v8.5 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.5**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `docs/swr_discount_v85.md`") or ln.startswith("python3 src/swr_discount_v85.py") or ln.startswith("python3 -m pytest tests/test_v85.py"):
            continue
        out.append(ln)
    after = "**v8.4**" if any(x.startswith("**v8.4**") for x in out) else "**v8.2**"
    art_after = "- `docs/best_plan_v84.md`" if any(x.startswith("- `docs/best_plan_v84.md`") for x in out) else "- `docs/pv_plan_v82.md`"
    cmd_after = "python3 -m pytest tests/test_v84.py" if any(x.startswith("python3 -m pytest tests/test_v84.py") for x in out) else "python3 -m pytest tests/test_v82.py"
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith(after):
            res += ["", para]
        elif ln.startswith(art_after):
            res.append(art)
        elif ln.startswith(cmd_after):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "swr_discount").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "swr_discount")
    (docs / "swr_discount_v85.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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


def replace_v84_sections(out_root=ROOT, D=None):
    """--reeval-v84: plans.csv と md を（全体の再実行なしに）置き換える。D は collect(v84_csv=...) の結果。"""
    out_root = Path(out_root)
    docs = out_root / "docs"
    (docs / "swr_discount").mkdir(parents=True, exist_ok=True)
    (docs / "swr_discount" / "v85_plans.csv").write_text(csv_text(D["tables"]["plans"]), encoding="utf-8", newline="")
    (docs / "swr_discount_v85.md").write_text(build_md(D), encoding="utf-8", newline="\n")


def summary(D=None) -> str:
    D = D or collect()
    s = stats_summary(D)
    sc = D["_screen"]
    nf = s["nflip"]
    pl = plans85(D)
    b = {x["plan"]: x for x in pl if x["cfg"] == "B65" and x["mu"] == 4}
    L = [f"取り崩し率: 初年度 {s['r0']['楽観']:.3f}/{s['r0']['中']:.3f}/{s['r0']['悲観']:.3f}%（国保 楽観/中/悲観）・年次中央値の最大 {s['mm_min']:.3f}〜{s['mm_max']:.3f}%",
         f"割引（K0）: {s['n_ok0']}/{s['n_rows']} 行が条件を満たす／保守 K3: {s['n_ok3']}/{s['n_rows']} 行",
         f"反転 J1 K0/K3 {nf[('K0', 'J1')]}/{nf[('K3', 'J1')]}・J2 {nf[('K0', 'J2')]}/{nf[('K3', 'J2')]}・J5 {nf[('K0', 'J5')]}/{nf[('K3', 'J5')]}・足切りの合格 {sorted(k for k, v in sc['K0'].items() if not v['fail'])}",
         "B65 μ4%: " + "・".join(f"{PLAN_LABEL[k].split('（')[0]} {v['raw']:.3f}→{v['k0']:.4f}" for k, v in b.items() if k in ("C0", "C5b", "E1")),
         "検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"])]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--reeval-v84", action="store_true")
    ap.add_argument("--v84-csv", default=None)
    a = ap.parse_args(argv)
    if a.reeval_v84:
        D = collect(v84_csv=a.v84_csv or str(ROOT / "docs" / "best_plan" / "v84_plans.csv"))
        replace_v84_sections(ROOT, D)
        print(summary(D))
    elif a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
