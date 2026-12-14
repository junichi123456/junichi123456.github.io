"""v7.4: 株式 100% ＋ 生活防衛資金（現金 1・2・3・5 年分）と 60/40・65/35・80/20・100/0 の比較。

基準は v7.1〜v7.3 のモデル（portfolio_mc.simulate、R3、国保 世帯経路、S0 中×中、W0=63,371）。
現金は W0 の内側から取り分け、主規則 A は「株価が名目の高値から 20% 以上下がっている年だけ現金から取り崩し、
10% 以内に戻ったら課税口座の株を売って目標額（n × 生活費）まで補充」。既存の結果ファイルは変更しない。

実行例:
  OMP_NUM_THREADS=1 python3 finance/cash_v74.py --grid all --n 100000 --jobs 4 \\
      --csv finance/cash_v74_results.csv --md finance/cash_v74_tables.md --fig-dir docs
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402
import household_v71 as hv  # noqa: E402
import allocation_v72 as av  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SITE, BCASE, LCASE = "S0", "中", "中"
MUS = (0.03, 0.04, 0.05)
PATHS = ("楽観", "中", "悲観")
NS = (1, 2, 3, 5)
X_MAIN = 0.20
R_CASH = 0.0
PI_BAR = 0.02
TAU = pm.TAU
T_YEARS = pm.T_YEARS

CONFIGS = {
    "B60": dict(label="60/40", b=0.40, n=0, cash_rule=None, rule="—"),
    "B65": dict(label="65/35", b=0.35, n=0, cash_rule=None, rule="—"),
    "B80": dict(label="80/20", b=0.20, n=0, cash_rule=None, rule="—"),
    "B100": dict(label="100/0", b=0.00, n=0, cash_rule=None, rule="—"),
    "C1": dict(label="100/0＋現金1年", b=0.00, n=1, cash_rule="dd", rule="A"),
    "C2": dict(label="100/0＋現金2年", b=0.00, n=2, cash_rule="dd", rule="A"),
    "C3": dict(label="100/0＋現金3年", b=0.00, n=3, cash_rule="dd", rule="A"),
    "C5": dict(label="100/0＋現金5年", b=0.00, n=5, cash_rule="dd", rule="A"),
}
IDS = tuple(CONFIGS)
CASH_IDS = ("C1", "C2", "C3", "C5")
SHORT = {"B60": "60/40", "B65": "65/35", "B80": "80/20", "B100": "100/0", "C1": "100/0\n＋現金1年",
         "C2": "＋2年", "C3": "＋3年", "C5": "＋5年"}

# 感度の変種（run_row に渡す追加引数）。名前 → dict
VARIANTS = {
    "A-X10": dict(cash_dd=0.10),
    "A-peak": dict(cash_dd=0.20, cash_refill_dd=0.0),
    "B": dict(cash_rule=None, cash_real=0.0),
    "A-hold": dict(r3_cash_hold=True),
    "A-r0.75": dict(cash_real=0.0075),
    "A-nom1.5": dict(cash_real=None),
}
R0_IDS = ("B60", "B65", "B100", "C3", "C5")

_T = {}


def _totals():
    if "t" not in _T:
        _T["t"] = lo.totals(BCASE, LCASE, SITE)
    return _T["t"]


def w0():
    return float(_totals()["W0"])


# ---------------------------------------------------------------- 生活費と現金の額
def base_path(mode="中"):
    """年 t の生活費（R3 の削減前、実質、万円）。D＋国保[t]＋固都税[t]＋修繕＋保険＋光熱。長さ 50。"""
    ap = _totals()["ap"]
    return (pm.DEFAULTS["d0"] + np.asarray(hv.kokuho_array(mode), dtype=float) + np.asarray(ap["tax"], dtype=float)
            + ap["repair"] + ap["insurance"] + ap["utility"])


def base0(mode="中"):
    return float(base_path(mode)[0])


def cash_target(n, mode="中"):
    return n * base0(mode)


def base_breakdown(mode="中"):
    ap = _totals()["ap"]
    return [("基礎生活費 D", float(pm.DEFAULTS["d0"])), ("国保・年金（世帯、t=0）", float(hv.kokuho_array(mode)[0])),
            ("固定資産税・都市計画税（t=0）", float(ap["tax"][0])), ("修繕（蓄電池交換の積立を含む）", float(ap["repair"])),
            ("火災・地震保険", float(ap["insurance"])), ("光熱（買電の増分）", float(ap["utility"]))]


# ---------------------------------------------------------------- 1 行の計算
def sim_kw(cfg_id, mu, mode, rule="R3", **over):
    cfg = CONFIGS[cfg_id]
    kw = dict(record_cash=True)
    if cfg["cash_rule"] == "dd":
        kw.update(cash_rule="dd", cash_dd=X_MAIN, cash_real=R_CASH)
    kw.update(over)
    return lo.sim_params(_totals(), mu, rule, cfg["n"], cfg["b"], kokuho=hv.kokuho_array(mode), record_path=True, **kw)


_Z = {}


def shocks(n, seed):
    k = (n, seed)
    if k not in _Z:
        _Z.clear()
        _Z[k] = pm.get_shocks(n, seed, "normal")
    return _Z[k]


def refill_stats(res):
    """補充所要年数平均（目標に戻った区間の長さ）・未完了割合（期間末・枯渇で終わった区間 / 全区間）。"""
    cb = res["cash_below"]
    depl = res["depl_year"]
    N, T = cb.shape
    run = np.zeros(N, int)
    tot_len = 0
    n_ok = 0
    n_inc = 0
    for t in range(T):
        c = cb[:, t]
        ended = (run > 0) & ~c
        if ended.any():
            ok = ended & (depl > t + 1)
            tot_len += int(run[ok].sum())
            n_ok += int(ok.sum())
            n_inc += int((ended & ~ok).sum())
        run = np.where(c, run + 1, 0)
    n_inc += int((run > 0).sum())
    mean_len = tot_len / n_ok if n_ok else 0.0
    n_all = n_ok + n_inc
    return float(mean_len), float(n_inc / n_all * 100) if n_all else 0.0


def rc_after_tax(rc):
    """現金の実質リターン（税引前 rc）の税引後の近似（π̄=0.02）。"""
    return rc - TAU * (rc + PI_BAR + rc * PI_BAR) / (1 + PI_BAR)


def run_row(cfg_id, mu, mode, n=100000, seed=pm.SEED, grid="MAIN", variant=None, rule="R3", years=None, **over):
    cfg = dict(CONFIGS[cfg_id])
    if years is not None:
        cfg["n"] = years
    if variant is None:
        variant = "A" if cfg["cash_rule"] == "dd" else "-"
    kk = hv.kokuho_array(mode)
    p = sim_kw(cfg_id, mu, mode, rule, **over)
    p["buffer_years"] = cfg["n"]
    res = pm.simulate(p, shocks(n, seed))
    W0 = w0()
    ncash = cfg["n"]
    b0 = base0(mode)
    C0 = min(ncash * b0, W0)
    path = res["path"]
    f = res["final"]
    dep = res["depl_year"]
    dd = av.dd_array(path)
    ddS = av.dd_array(res["path_stock"])
    alive_years = np.where(dep <= T_YEARS, dep, T_YEARS)
    pw = lambda a, q: float(np.percentile(a, q))   # noqa: E731
    cash_on = ncash > 0
    if cash_on:
        mask = dep[:, None] > np.arange(T_YEARS)[None, :]
        avg_cash = float(res["path_cash"][:, :T_YEARS][mask].mean())
        rl, inc = refill_stats(res)
        use_share = float(res["cash_draw"].sum() / alive_years.sum() * 100)
        em10 = float(np.mean(res["cash_empty"][:, :10].any(axis=1)) * 100)
        em50 = float(np.mean(res["cash_empty"][:, :T_YEARS].any(axis=1)) * 100)
        rc = over.get("cash_real", R_CASH if cfg["cash_rule"] == "dd" or "cash_real" in over else None)
        if "cash_real" not in over:
            rc = R_CASH if cfg["cash_rule"] == "dd" else None
        if rc is None:
            rc = (1 + pm.DEFAULTS["cash_rate"]) / (1 + PI_BAR) - 1
        loss_rate = C0 * (mu - pm.DEFAULTS["cost"] - rc_after_tax(rc))
    else:
        avg_cash = rl = inc = use_share = em10 = em50 = 0.0
        loss_rate = ""
    row = {
        "グリッド": grid, "構成ID": cfg_id, "構成": cfg["label"], "株比率": round((1 - cfg["b"]) * 100),
        "債券比率": round(cfg["b"] * 100), "現金年数n": ncash, "現金額C0": float(C0),
        "規則": rule, "変種": variant, "国保経路": mode, "μ(%)": round(mu * 100), "元本": round(W0),
        "枯渇50年": float(np.mean(dep <= 50) * 100), "枯渇30年": float(np.mean(dep <= 30) * 100),
        "終価中央値": float(np.median(f)), "終価10%点": pw(f, 10), "終価90%点": pw(f, 90),
        "初期10年10%点": pw(path[:, 10], 10), "初期10年中央": float(np.median(path[:, 10])),
        "最大DD中央": float(np.median(dd) * 100), "最大DD90%点": pw(dd, 90) * 100,
        "株式DD中央": float(np.median(ddS) * 100), "株式DD90%点": pw(ddS, 90) * 100,
        "削減年割合": float(np.mean(res["cut_frac"]) * 100),
        "最低支出比中央": float(np.median(res["min_ratio"])), "最低支出比10%点": pw(res["min_ratio"], 10),
        "初年度取崩率": b0 / W0 * 100, "初年度取崩率_株式": b0 / (W0 - C0) * 100,
        "現金枯渇10年": em10, "現金枯渇50年": em50, "現金使用年割合": use_share,
        "補充所要年数平均": rl, "補充未完了割合": inc, "平均現金残高": avg_cash,
        "機会損失_中央値": "", "機会損失_年率近似": loss_rate,
        "税合計中央": float(np.median(res["tax"])),
    }
    return row


def _work(args):
    cid, mu, mode, n, seed, grid, variant, rule, years, over = args
    return run_row(cid, mu, mode, n, seed, grid, variant, rule, years, **over)


def _run(tasks, jobs):
    t0 = time.time()
    if jobs <= 1:
        rows = []
        for i, a in enumerate(tasks):
            rows.append(_work(a))
            if (i + 1) % 9 == 0:
                print("  %d/%d %.0fs" % (i + 1, len(tasks), time.time() - t0), file=sys.stderr)
        return rows
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        rows = list(ex.map(_work, tasks, chunksize=3))
    print("  %d rows %.0fs" % (len(rows), time.time() - t0), file=sys.stderr)
    return rows


def tasks_MAIN(n, seed):
    return [(cid, mu, mode, n, seed, "MAIN", None, "R3", None, {}) for mode in PATHS for mu in MUS for cid in IDS]


def tasks_SENS(n, seed):
    out = []
    for var, over in VARIANTS.items():
        for cid in CASH_IDS:
            for mu in MUS:
                out.append((cid, mu, "中", n, seed, "SENS", var, "R3", None, dict(over)))
    for cid in R0_IDS:
        for mu in MUS:
            out.append((cid, mu, "中", n, seed, "SENS", "R0参考", "R0", None, {}))
    return out


def _rnd(row):
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}


def add_opportunity(rows):
    """機会損失_中央値 = 終価中央値 − 同じ規則・経路・μ の B100 の終価中央値（現金付きのみ。B100 自身は 0）。"""
    ref = {(r["規則"], r["国保経路"], r["μ(%)"]): r["終価中央値"] for r in rows if r["構成ID"] == "B100"}
    for r in rows:
        if r["現金年数n"] > 0:
            r["機会損失_中央値"] = round(r["終価中央値"] - ref[(r["規則"], r["国保経路"], r["μ(%)"])], 4)
        elif r["構成ID"] == "B100":
            r["機会損失_中央値"] = 0.0
    return rows


def grid_MAIN(n, seed, jobs=1):
    return _run(tasks_MAIN(n, seed), jobs)


def grid_SENS(n, seed, jobs=1):
    return _run(tasks_SENS(n, seed), jobs)


# ---------------------------------------------------------------- 最大後悔・足切り・選定（行のリストだけを入力にする純関数）
def _mrows(rows):
    return [r for r in rows if r["グリッド"] == "MAIN"]


def _ix(rows):
    return {(r["構成ID"], r["国保経路"], int(round(float(r["μ(%)"])))): r for r in _mrows(rows)}


def _ids(ix):
    return [c for c in IDS if any(k[0] == c for k in ix)]


def _scen(ix):
    paths = [p for p in PATHS if any(k[1] == p for k in ix)]
    mus = sorted({k[2] for k in ix})
    return [(p, m) for p in paths for m in mus]


def best_by_scenario(main_rows, v72_rows):
    """best(s) = max(v7.2 の 21 比率, 本表の構成) の 50 年後 10%点。{(経路, μ%): 値}"""
    ix = _ix(main_rows)
    v = av._index(v72_rows, av.MAIN_V, PATHS)
    out = {}
    for s in _scen(ix):
        cands = [ix[(c, s[0], s[1])]["終価10%点"] for c in _ids(ix)]
        cands += [r["終価10%点"] for (pth, mu, b), r in v.items() if (pth, mu) == s]
        out[s] = max(cands)
    return out


def regret_table(main_rows, v72_rows):
    """{構成ID: (R(0〜1), 最大後悔のシナリオ(経路, μ%))}。allocation_v72.max_regret と同じ式。"""
    ix = _ix(main_rows)
    best = best_by_scenario(main_rows, v72_rows)
    out = {}
    for c in _ids(ix):
        worst, arg = -1.0, None
        for s in _scen(ix):
            r = 1.0 - ix[(c, s[0], s[1])]["終価10%点"] / best[s] if best[s] > 0 else 0.0
            if r > worst + 1e-12:
                worst, arg = r, s
        out[c] = (worst, arg)
    return out


def regret_ref(v72_rows, main_rows, b_pct):
    """v7.2 の債券 b% の構成に、本表の best(s) を使った最大後悔（参考行用）。"""
    best = best_by_scenario(main_rows, v72_rows)
    v = av._index(v72_rows, av.MAIN_V, PATHS)
    worst, arg = -1.0, None
    for s in sorted(best):
        r = 1.0 - v[(s[0], s[1], b_pct)]["終価10%点"] / best[s]
        if r > worst + 1e-12:
            worst, arg = r, s
    return worst, arg


def screen_fail(rows):
    """{構成ID: 満たさない足切りのリスト}。国保 中。C1 枯渇 μ3 / C2 初期10年10%点 μ3 / C3 最大DD90%点 μ4 / C4 削減年 μ4。"""
    ix = _ix(rows)
    S = av.SCREEN
    out = {}
    for c in _ids(ix):
        a, b = ix[(c, "中", 3)], ix[(c, "中", 4)]
        f = []
        if a["枯渇50年"] > S["dep"] + av.EPS:
            f.append("C1")
        if a["初期10年10%点"] < S["w10"] * a["元本"] - av.EPS:
            f.append("C2")
        if b["最大DD90%点"] > S["dd90"] + av.EPS:
            f.append("C3")
        if b["削減年割合"] > S["cut"] + av.EPS:
            f.append("C4")
        out[c] = f
    return out


def choose(rows, v72_rows):
    """足切りを満たす構成のうち最大後悔が最小のもの（同点は μ4 中の中央値が大きい方）。
    dict(opt, feasible, regret, opt_noscreen)。足切りを満たす構成がなければ opt=None。"""
    ix = _ix(rows)
    rg = regret_table(rows, v72_rows)
    fail = screen_fail(rows)
    feas = [c for c in rg if not fail[c]]

    def key(c):
        return (round(rg[c][0], 9), -ix[(c, "中", 4)]["終価中央値"], IDS.index(c))

    return dict(opt=min(feas, key=key) if feas else None, feasible=feas, regret=rg,
                opt_noscreen=min(rg, key=key) if rg else None)


# ---------------------------------------------------------------- CSV・表
def attach_choice(rows, v72_rows):
    ch = choose(rows, v72_rows)
    fail = screen_fail(rows)
    for r in rows:
        if r["グリッド"] == "MAIN" and r["構成ID"] in ch["regret"]:
            R, s = ch["regret"][r["構成ID"]]
            r["足切り"] = "○" if not fail[r["構成ID"]] else "×(%s)" % ",".join(fail[r["構成ID"]])
            r["最大後悔%"] = round(R * 100, 4)
            r["後悔の最大シナリオ"] = "%sμ%d" % s
    return ch


def f0(v):
    return format(round(v), ",")


def _pick(rows, **kw):
    for r in rows:
        if all(r.get(k) == v for k, v in kw.items()):
            return r
    raise KeyError(kw)


def _v72_ref(v72_rows, path, mu, b):
    return av._index(v72_rows, av.MAIN_V, PATHS)[(path, mu, b)]


def _name(c):
    return CONFIGS[c]["label"]


def to_markdown(rows, v72_rows, n, seed, ch):
    main = _mrows(rows)
    sens = [r for r in rows if r["グリッド"] == "SENS"]
    L = ["# v7.4 株式 100% ＋ 生活防衛資金（現金）と 60/40・65/35・80/20・100/0 の比較（自動生成）", "",
         "S0 中×中・W0=%s・R3・国保 世帯経路・N=%s・seed=%d。万円（2026 年の円の実質）。主規則 A: 名目の基準価額が高値から 20%% 以上下がっている年だけ現金から取り崩し、10%% 以内で補充。"
         "再現: `OMP_NUM_THREADS=1 python3 finance/cash_v74.py --grid all --n %d --jobs 4 --csv finance/cash_v74_results.csv --md finance/cash_v74_tables.md --fig-dir docs`"
         % (f0(w0()), format(n, ","), seed, n), ""]
    L += ["## 1. 現金の額", "", "| 項目 | 万円/年 |", "|---|---:|"]
    for k, v in base_breakdown():
        L.append("| %s | %.3f |" % (k, v))
    L += ["| **合計 base0** | **%.3f** |" % base0(), "", "| n | C0（万円） | W0 比 | 株式（W0−C0） | 実質の構成 |", "|---:|---:|---:|---:|---|"]
    for k in NS:
        c0 = cash_target(k)
        L.append("| %d | %s | %.2f%% | %s | 株 %.1f／現金 %.1f |" % (k, format(c0, ",.3f"), c0 / w0() * 100, format(w0() - c0, ",.1f"),
                                                          (1 - c0 / w0()) * 100, c0 / w0() * 100))
    L += ["", "参考: 60/40 の債券 %s は生活費の約 %.0f 年分、65/35 の債券 %s は約 %.0f 年分。" % (
        f0(w0() * 0.4), w0() * 0.4 / base0(), f0(w0() * 0.35), w0() * 0.35 / base0()), ""]

    L += ["## 2. 主表（国保 中）", "",
          "| 構成 | μ% | 50年枯渇% | 終価 中央 | 終価 10%点 | 終価 90%点 | 初期10年 10%点 | 最大DD中央% 総/株 | 最大DD90%点% 総/株 | 削減年% | 最低支出比 10%点 | 初年度取崩率% 総/株 | 現金枯渇% 10年/50年 | 補充所要年数 | 機会損失（中央値差） |",
          "|---|---:|---:|---:|---:|---:|---:|---|---|---:|---:|---|---|---:|---:|"]
    for mu in (3, 4, 5):
        for c in IDS:
            r = _pick(main, 構成ID=c, 国保経路="中", **{"μ(%)": mu})
            cash = r["現金年数n"] > 0
            L.append("| %s | %d | %.2f | %s | %s | %s | %s | %.1f / %.1f | %.1f / %.1f | %.1f | %.3f | %.4f / %.4f | %s | %s | %s |" % (
                r["構成"], mu, r["枯渇50年"], f0(r["終価中央値"]), f0(r["終価10%点"]), f0(r["終価90%点"]), f0(r["初期10年10%点"]),
                r["最大DD中央"], r["株式DD中央"], r["最大DD90%点"], r["株式DD90%点"], r["削減年割合"], r["最低支出比10%点"],
                r["初年度取崩率"], r["初年度取崩率_株式"],
                "%.0f / %.0f" % (r["現金枯渇10年"], r["現金枯渇50年"]) if cash else "—",
                "%.1f" % r["補充所要年数平均"] if cash else "—",
                "%s（%.1f%%）" % (f0(r["機会損失_中央値"]), r["機会損失_中央値"] / (r["終価中央値"] - r["機会損失_中央値"]) * 100)
                if cash else "—"))
    L.append("")

    best = best_by_scenario(main, v72_rows)
    scs = sorted(best, key=lambda s: (PATHS.index(s[0]), s[1]))
    L += ["## 3. 最大後悔と足切り（50 年後 10%点、9 シナリオ）", "",
          "best(s) = max(v7.2 の 21 比率、本表の 8 構成)。R = max_s (1 − M5/best(s))。足切りは v7.2 と同じ（C1 枯渇 μ3 中 ≤1%、C2 初期 10 年 10%点 μ3 中 ≥ W0×60%、C3 最大 DD90%点 μ4 中 ≤75%、C4 削減年 μ4 中 ≤35%）。", "",
          "| 構成 | " + " | ".join("%sμ%d" % s for s in scs) + " | 最大後悔% | 最大シナリオ | 足切り | 選定 |",
          "|---|" + "---:|" * len(scs) + "---:|---|---|---|"]
    fail = screen_fail(main)
    ix = _ix(main)
    for c in IDS:
        R, s = ch["regret"][c]
        L.append("| %s | %s | %.2f | %s | %s | %s |" % (_name(c), " | ".join(f0(ix[(c, s_[0], s_[1])]["終価10%点"]) for s_ in scs), R * 100,
                                                    "%sμ%d" % s, "○" if not fail[c] else "×(%s)" % ",".join(fail[c]),
                                                    "★" if ch["opt"] == c else ""))
    L.append("| best(s) | " + " | ".join(f0(best[s]) for s in scs) + " | | | | |")
    vref = av._index(v72_rows, av.MAIN_V, PATHS)
    Rr, sr = regret_ref(v72_rows, main, 5)
    L.append("| 参考 95/5（v7.2） | " + " | ".join(f0(vref[(s[0], s[1], 5)]["終価10%点"]) for s in scs) +
             " | %.2f | %sμ%d | （v7.2 参照） | |" % (Rr * 100, sr[0], sr[1]))
    L += ["", "足切りを満たす構成: %s。選定（最大後悔が最小）: **%s**。足切りを外した場合の最小: %s。" % (
        "、".join(_name(c) for c in ch["feasible"]) or "なし", _name(ch["opt"]) if ch["opt"] else "なし", _name(ch["opt_noscreen"])), ""]

    L += ["## 4. 感度（国保 中・規則 R3。R0 参考は R0）", "",
          "| 変種 | 構成 | μ% | 50年枯渇% | 終価 中央 | 終価 10%点 | 最大DD中央% | 削減年% | 現金枯渇50年% | 機会損失（中央値差） |",
          "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in sens:
        cash = r["現金年数n"] > 0
        L.append("| %s | %s | %d | %.2f | %s | %s | %.1f | %.1f | %s | %s |" % (
            r["変種"], r["構成"], r["μ(%)"], r["枯渇50年"], f0(r["終価中央値"]), f0(r["終価10%点"]), r["最大DD中央"], r["削減年割合"],
            "%.0f" % r["現金枯渇50年"] if cash else "—", f0(r["機会損失_中央値"]) if cash else "—"))
    L.append("")
    L += ["## 5. 国保 楽観・悲観の参考", "",
          "| 国保経路 | 構成 | 50年枯渇% μ3 | 50年枯渇% μ4 | 終価10%点 μ3 | 終価10%点 μ4 |", "|---|---|---:|---:|---:|---:|"]
    for pth in ("楽観", "悲観"):
        for c in IDS:
            a = _pick(main, 構成ID=c, 国保経路=pth, **{"μ(%)": 3})
            b = _pick(main, 構成ID=c, 国保経路=pth, **{"μ(%)": 4})
            L.append("| %s | %s | %.2f | %.2f | %s | %s |" % (pth, a["構成"], a["枯渇50年"], b["枯渇50年"], f0(a["終価10%点"]), f0(b["終価10%点"])))
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- 図
OI = hv.OI
HATCH = {"B": "", "B100": "..", "C": "//"}


def _style(c):
    if c in ("B60", "B65", "B80"):
        return OI["blue"], ""
    if c == "B100":
        return OI["verm"], ".."
    return OI["orange"], "//"


def _xl(ax, fs=8.5):
    ax.set_xticks(range(len(IDS)))
    ax.set_xticklabels([SHORT[c] for c in IDS], fontsize=fs)


def _groups(ax, top):
    for x0, x1, t in ((-0.4, 2.4, "債券あり"), (2.6, 3.4, "株式100%"), (3.6, 7.4, "株式100%＋現金（主規則 A）")):
        ax.text((x0 + x1) / 2, top, t, ha="center", va="bottom", fontsize=8, color="#444444")


def _g(main, c, mu, key):
    return _pick(main, 構成ID=c, 国保経路="中", **{"μ(%)": mu})[key]


def fig_risk(path, rows):
    plt = hv._plt()
    main = _mrows(rows)
    fig, axs = plt.subplots(1, 3, figsize=(14, 5.5), facecolor="white")
    xs = np.arange(len(IDS))
    # (a) 枯渇
    ax = axs[0]
    v3 = [_g(main, c, 3, "枯渇50年") for c in IDS]
    v4 = [_g(main, c, 4, "枯渇50年") for c in IDS]
    top = max(v3)
    for x, c, v in zip(xs, IDS, v3):
        col, h = _style(c)
        ax.bar(x, v, 0.7, color=col, hatch=h, edgecolor="white")
        ax.text(x, v + top * 0.015, "%.2f" % v, ha="center", va="bottom", fontsize=7.5)
    ax.plot(xs, v4, "D", color="black", ms=6, zorder=3)
    for x, v in zip(xs, v4):
        ax.text(x + 0.12, v, "%.2f" % v, ha="left", va="center", fontsize=7, color="black")
    ax.axhline(v3[1], color="#555555", ls="--", lw=1)
    ax.text(7.45, v3[1] + top * 0.012, "65/35 の μ3", ha="right", va="bottom", fontsize=8, color="#555555")
    ax.set_ylim(0, top * 1.22)
    ax.set_title("50年枯渇確率 %（棒 μ3%、◆ μ4%、国保 中）", fontsize=10.5)
    _groups(ax, top * 1.12)
    # (b) 10%点
    ax = axs[1]
    m4 = [_g(main, c, 4, "終価10%点") for c in IDS]
    m3 = [_g(main, c, 3, "終価10%点") for c in IDS]
    top = max(m4)
    for x, c, v in zip(xs, IDS, m4):
        col, h = _style(c)
        ax.bar(x, v, 0.7, color=col, hatch=h, edgecolor="white")
        ax.text(x, v + top * 0.015, f0(v), ha="center", va="bottom", fontsize=7.5, rotation=90)
    ax.plot(xs, m3, "D", color="black", ms=6, zorder=3)
    for x, v in zip(xs, m3):
        ax.text(x, v - top * 0.02, f0(v), ha="center", va="top", fontsize=6.5, color="white", rotation=90)
    ax.set_ylim(0, top * 1.3)
    ax.set_title("50年後の10%点 万円（棒 μ4%、◆ μ3%）", fontsize=10.5)
    _groups(ax, top * 1.22)
    # (c) DD
    ax = axs[2]
    d_t = [_g(main, c, 4, "最大DD中央") for c in IDS]
    d_s = [_g(main, c, 4, "株式DD中央") for c in IDS]
    top = max(d_t + d_s)
    for x, c, v in zip(xs, IDS, d_t):
        col, h = _style(c)
        ax.bar(x, v, 0.7, color=col, hatch=h, edgecolor="white")
        ax.text(x, 1, "%.1f" % v, ha="center", va="bottom", fontsize=7.5, color="black",
                bbox=dict(facecolor="white", edgecolor="none", pad=0.8, alpha=0.85))
    ax.plot(xs, d_s, "o", mfc="white", mec="black", mew=1.4, ms=7, zorder=3)
    for x, v in zip(xs, d_s):
        ax.text(x + 0.14, v + top * 0.02, "%.1f" % v, ha="left", va="bottom", fontsize=7)
    ax.set_ylim(0, top * 1.22)
    ax.set_title("最大ドローダウン中央 %（μ4%、棒＝総資産、○＝株式部分）", fontsize=10.5)
    _groups(ax, top * 1.12)
    for ax in axs:
        _xl(ax)
        ax.set_xlim(-0.6, 7.6)
        ax.grid(axis="y", alpha=0.25)
        ax.set_axisbelow(True)
    fig.subplots_adjust(wspace=0.2, left=0.04, right=0.99, bottom=0.14, top=0.9)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def fig_balance(path, rows, v72_rows):
    plt = hv._plt()
    main = _mrows(rows)
    ch = choose(rows, v72_rows)
    fail = screen_fail(main)
    fig, axs = plt.subplots(1, 2, figsize=(14, 6), facecolor="white")
    xs = np.arange(len(IDS))
    ax = axs[0]
    R = [ch["regret"][c][0] * 100 for c in IDS]
    top = max(R)
    for x, c, v in zip(xs, IDS, R):
        col, h = _style(c)
        ax.bar(x, v, 0.7, color=col, hatch=h, edgecolor="white")
        ax.text(x, v + top * 0.015, "%.1f" % v, ha="center", va="bottom", fontsize=8.5)
        if not fail[c]:
            ax.text(x, -top * 0.045, "足切り○", ha="center", va="center", fontsize=8.5, color="#222222")
        if ch["opt"] == c:
            ax.text(x, v + top * 0.07, "★", ha="center", va="bottom", fontsize=15, color="#222222")
    ax.set_ylim(-top * 0.09, top * 1.2)
    ax.axhline(0, color="black", lw=0.8)
    _groups(ax, top * 1.1)
    ax.set_title("最大後悔 %（9 シナリオ、50年後の10%点。小さいほど良い）", fontsize=10.5)
    ax = axs[1]
    med = [_g(main, c, 4, "終価中央値") / 10000 for c in IDS]
    top = max(med)
    for x, c, v in zip(xs, IDS, med):
        col, h = _style(c)
        ax.bar(x, v, 0.7, color=col, hatch=h, edgecolor="white")
        ax.text(x, v + top * 0.015, "%.2f" % v, ha="center", va="bottom", fontsize=8.5)
        r = _g(main, c, 4, "機会損失_中央値")
        if CONFIGS[c]["n"] > 0:
            ax.text(x, v + top * 0.075, "%s万円" % format(round(r), ","), ha="center", va="bottom", fontsize=8, color="#7a3e00")
    ax.set_ylim(0, top * 1.25)
    _groups(ax, top * 1.17)
    ax.set_title("50年後の中央値 億円（μ4%）。現金付きの上の数値は 100/0 との差", fontsize=10.5)
    for ax in axs:
        _xl(ax)
        ax.set_xlim(-0.6, 7.6)
        ax.grid(axis="y", alpha=0.25)
        ax.set_axisbelow(True)
    fig.subplots_adjust(wspace=0.12, left=0.05, right=0.99, bottom=0.12, top=0.9)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def load_v72():
    return av.read_csv(os.path.join(HERE, "allocation_v72_results.csv"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default="all", choices=["MAIN", "SENS", "all"])
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--seed", type=int, default=pm.SEED)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--csv")
    ap.add_argument("--md")
    ap.add_argument("--fig-dir")
    a = ap.parse_args(argv)
    rows = []
    if a.grid in ("MAIN", "all"):
        rows += grid_MAIN(a.n, a.seed, a.jobs)
    if a.grid in ("SENS", "all"):
        rows += grid_SENS(a.n, a.seed, a.jobs)
    rows = [_rnd(r) for r in rows]
    add_opportunity(rows)
    v72 = load_v72()
    ch = attach_choice(rows, v72) if a.grid in ("MAIN", "all") else None
    if a.csv:
        hv.write_csv(rows, a.csv)
    if a.grid == "all":
        if a.md:
            with open(a.md, "w", encoding="utf-8", newline="\n") as f:
                f.write(to_markdown(rows, v72, a.n, a.seed, ch))
        if a.fig_dir:
            fig_risk(os.path.join(a.fig_dir, "finance_cash_v74_risk.png"), rows)
            fig_balance(os.path.join(a.fig_dir, "finance_cash_v74_balance.png"), rows, v72)
    for r in rows:
        if r["グリッド"] == "MAIN":
            print("%s %s μ%d 枯渇50=%.2f 中央=%.0f 10%%点=%.0f" % (r["構成ID"], r["国保経路"], r["μ(%)"], r["枯渇50年"], r["終価中央値"], r["終価10%点"]))
    if ch:
        print("選定:", ch["opt"], "足切りなし最小:", ch["opt_noscreen"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
