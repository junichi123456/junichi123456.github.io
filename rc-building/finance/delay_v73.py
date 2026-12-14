"""v7.3: 購入（土地・建物 S0 中×中）を 1 年遅らせるか／購入資金の置き方（P1〜P4）× 配分（60/40・80/20・100/0）の試算。

基準は v7.1・v7.2 のモデル（portfolio_mc.simulate、R3、国保 世帯経路 中）。待機年は wait_year()、
購入後は simulate(init=...) で続ける。既存の結果ファイルは変更しない。

実行例:
  python3 finance/delay_v73.py --grid all --n 100000 \\
      --csv finance/delay_v73_results.csv --md finance/delay_v73_tables.md --fig-dir docs
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402
import household_v71 as hv  # noqa: E402

SITE, BCASE, LCASE = "S0", "中", "中"
MUS = (0.03, 0.04, 0.05)
A_INV = float(pm.TOTAL_ASSET - pm.CASH_ON_HAND)          # 97,000
RENT_WAIT = pm.RENT_M["中"] * 12.0                        # 360【仮定: 現住居は賃貸】
R_SAFE = 0.0                                              # 安全資産の実質利回り（主）。None は名目 pm.DEFAULTS["cash_rate"]
ESC = 0.0                                                 # 1 年遅れによる建物費の実質上昇率（主は 0）
NISA = lo.NISA                                            # 1,800
TAU = pm.TAU

# 4 パターン。safe_frac = 購入資金 K のうち安全資産で持つ割合（None は待たずに今すぐ購入）。
# 意図が違う場合はこの表だけを差し替える（wait は 0 か 1 のみ対応）。
PATTERNS = {
    "P1": dict(label="今すぐ購入", short="今すぐ", wait=0, safe_frac=None),
    "P2": dict(label="全額を運用して1年後に購入", short="全額運用", wait=1, safe_frac=0.0),
    "P3": dict(label="購入資金を安全資産・残りを運用して1年後に購入", short="購入資金を安全資産", wait=1, safe_frac=1.0),
    "P4": dict(label="購入資金の半分を安全資産・残りを運用して1年後に購入", short="半分を安全資産", wait=1, safe_frac=0.5),
}
ALLOCS = {"60/40": 0.4, "80/20": 0.2, "100/0": 0.0}   # 値＝債券比率 bond_w（株式＝1−値）

T0 = lo.totals(BCASE, LCASE, SITE)
K = float(T0["総所要額"])
W0_PLAN = float(T0["W0"])
BUILD = float(T0["建物"])


# ---------------------------------------------------------------- 待機年
def wait_year(z0, mu, b, safe_frac, L1, r_safe=R_SAFE, esc=ESC, nisa=NISA, prm=None):
    """待機年（暦 0 年目）の運用と、年末の購入。z0 は z[:, 0, :]（N×3）。名目（cpi=1 から）で計算し、実質で返す。"""
    p = dict(pm.DEFAULTS, mu=mu)
    p.update(prm or {})
    N = z0.shape[0]
    e = z0 @ np.linalg.cholesky(pm.corr_matrix(p["rho_si"], p["rho_sb"], p["rho_bi"])).T
    i0 = p["infl_mean"] + p["infl_sd"] * e[:, 2]
    rs = (1 + np.maximum(p["mu"] + p["sigma"] * e[:, 0] - p["cost"], -0.99)) * (1 + i0) - 1
    rb = (1 + np.maximum(p["bond_mu"] + p["bond_sd"] * e[:, 1], -0.99)) * (1 + i0) - 1
    rc = np.full(N, p["cash_rate"]) if r_safe is None else (1 + r_safe) * (1 + i0) - 1

    C0 = safe_frac * K
    R0 = A_INV - C0 - L1
    st = R0 * (1 - b)
    Sn = np.full(N, min(nisa, st))
    S = np.full(N, st) - Sn
    Bt = S.copy()
    Bd = np.full(N, R0 * b)
    C = np.full(N, C0)
    pre0 = S + Sn + Bd + C

    S = S * (1 + rs)
    Sn = Sn * (1 + rs)
    ib = np.maximum(Bd * rb, 0.0) * TAU
    Bd = Bd * (1 + rb) - ib
    ic = np.maximum(C * rc, 0.0) * TAU
    C = C * (1 + rc) - ic

    d = 1 + i0
    liq = (S + Sn + Bd - TAU * np.maximum(S - Bt, 0.0)) / d
    r_rn = liq / R0 - 1
    r_sn = C / d / C0 - 1 if C0 > 0 else np.zeros(N)
    F = safe_frac * K * (1 + r_sn) + (1 - safe_frac) * K * (1 + r_rn)

    need = (K + esc * BUILD) * d
    pre = S + Sn + Bd + C
    got = np.minimum(C, need)
    C = C - got
    need = need - got
    pos = S > 1e-9
    g = np.where(pos, np.maximum(0.0, 1.0 - Bt / np.where(pos, S, 1.0)), 0.0)
    den = S * (1 - TAU * g) + Bd
    f = np.where(den > 1e-9, np.clip(need / np.where(den > 1e-9, den, 1.0), 0.0, 1.0), 0.0)
    tx = TAU * g * f * S
    need = need - f * den
    S = S * (1 - f)
    Bt = Bt * (1 - f)
    Bd = Bd * (1 - f)
    n3 = np.minimum(Sn, need)
    Sn = Sn - n3
    need = need - n3
    short = need > 1e-6
    for a in (S, Bt, Sn, Bd, C):
        a[short] = 0.0

    W = (S + Sn + Bd + C) / d
    init = dict(S=S / d, Bt=Bt / d, Sn=Sn / d, Bd=Bd / d, C=C / d, prev_stock_ret=rs, infl_prev=i0)
    return dict(W=W, init=init, F=F, short=short, tax=(ib + ic + tx) / d, i0=i0, pre=pre, pre0=pre0, tx=tx,
                C0=C0, R0=R0, L1=L1, post=S + Sn + Bd + C, rb=rb, rc=rc)


# ---------------------------------------------------------------- 1 ケース
def _simulate_case(pat, alloc, mu, n, seed=pm.SEED, mode="中", r_safe=R_SAFE, rent=RENT_WAIT, esc=ESC,
                   nisa=NISA, prm=None):
    """(res, path, W, depl_cal, F, short, wtax, base0, L1) を返す。path は N×51（暦。列 0＝今買えば持てた元本）。"""
    P = PATTERNS[pat]
    b = ALLOCS[alloc]
    prm = dict(prm or {})
    dist = prm.get("dist", "normal")
    z = pm.get_shocks(n, seed, dist)
    kk = hv.kokuho_array(mode)
    ap = T0["ap"]
    if P["wait"] == 0:
        p = lo.sim_params(T0, mu, "R3", 0, b, kokuho=kk, record_path=True, nisa=nisa, **prm)
        res = pm.simulate(p, z)
        path = res["path"]
        W = np.full(n, W0_PLAN)
        depl_cal = res["depl_year"]
        F = np.full(n, K)
        short = np.zeros(n, bool)
        wtax = np.zeros(n)
        c1, L1, wy = 0, 0.0, None
    else:
        L1 = pm.DEFAULTS["d0"] + kk[0] + rent
        wy = wait_year(z[:, 0, :], mu, b, P["safe_frac"], L1, r_safe, esc, nisa, prm)
        p = lo.sim_params(T0, mu, "R3", 0, b, kokuho=kk[1:], record_path=True, init=wy["init"], **prm)
        res = pm.simulate(p, z[:, 1:, :])
        path = np.concatenate([np.full((n, 1), W0_PLAN), res["path"]], axis=1)
        W, F, short, wtax = wy["W"], wy["F"], wy["short"], wy["tax"]
        depl_cal = res["depl_year"] + 1
        c1 = 1
    base0 = pm.DEFAULTS["d0"] + kk[c1] + ap["tax"][0] + ap["repair"] + ap["insurance"] + ap["utility"]
    return dict(res=res, path=path, W=W, depl_cal=depl_cal, F=F, short=short, wtax=wtax, base0=float(base0),
                L1=float(L1), wy=wy, mode=mode)


def run_case(pat, alloc, mu, n, seed=pm.SEED, mode="中", r_safe=R_SAFE, rent=RENT_WAIT, esc=ESC,
             nisa=NISA, prm=None, extra=None):
    """1 行分。(行 dict, 暦1年後の 10/50/90% 点) を返す。"""
    P = PATTERNS[pat]
    b = ALLOCS[alloc]
    c = _simulate_case(pat, alloc, mu, n, seed, mode, r_safe, rent, esc, nisa, prm)
    res, path, W, F, short = c["res"], c["path"], c["W"], c["F"], c["short"]
    final = res["final"]
    dep = c["depl_cal"]
    peak = np.maximum.accumulate(path, axis=1)
    dd = np.where(peak > 0, 1 - path / np.where(peak > 0, peak, 1), 0.0).max(axis=1)
    wr = np.where(W > 0, c["base0"] / np.where(W > 0, W, 1.0), np.inf) * 100
    wr_fin = wr[np.isfinite(wr)]
    pw = lambda a, q: float(np.percentile(a, q))   # noqa: E731
    row = dict(extra or {})
    row.update({
        "配分": alloc, "株比率": round((1 - b) * 100), "債券比率": round(b * 100), "パターン": pat, "パターン名": P["short"],
        "μ": mu * 100, "国保経路": mode,
        "安全資産額": float((P["safe_frac"] or 0.0) * K) if P["wait"] else 0.0,
        "待機年支出L1": c["L1"], "購入資金K": K,
        "W0平均": float(W.mean()), "W0_10%点": pw(W, 10), "W0_90%点": pw(W, 90), "W0標準偏差": float(W.std()),
        "暦1年後平均": float(path[:, 1].mean()), "暦1年後10%点": pw(path[:, 1], 10), "暦1年後90%点": pw(path[:, 1], 90),
        "購入資金不足確率": float(np.mean(F < K) * 100), "購入資金5%超不足確率": float(np.mean(F < 0.95 * K) * 100),
        "不足額平均": float(np.maximum(K - F, 0.0).mean()), "購入資金5%点": pw(F, 5),
        "購入不能確率": float(np.mean(short) * 100),
        "待機年購入時の税平均": float(c["wtax"].mean()),
        "初年度取崩率中央": float(np.median(wr_fin)), "初年度取崩率90%点": pw(wr_fin, 90),
        "枯渇50年": float(np.mean(dep <= 50) * 100), "枯渇30年": float(np.mean(dep <= 30) * 100),
        "終価中央値": float(np.median(final)), "終価10%点": pw(final, 10), "終価90%点": pw(final, 90),
        "W10年10%点": pw(path[:, 10], 10),
        "最大DD中央": float(np.median(dd) * 100), "最大DD90%点": pw(dd, 90) * 100,
        "削減年割合": float(np.mean(res["cut_frac"]) * 100),
        "税合計中央": float(np.median(res["tax"] + c["wtax"])),
    })
    pct = np.percentile(path, [10, 50, 90], axis=0)
    for y in (0, 1, 10, 20, 30, 40, 50):
        for j, nm in enumerate(("p10", "p50", "p90")):
            row["実質元本_y%d_%s" % (y, nm)] = float(pct[j, y])
    return row, pct


# ---------------------------------------------------------------- グリッド
def grid_DL(n, seed=pm.SEED):
    rows = []
    for alloc in ALLOCS:
        for mu in MUS:
            for pat in PATTERNS:
                row, _ = run_case(pat, alloc, mu, n, seed, extra=dict(グリッド="DL"))
                rows.append(row)
    return rows


SENS_DLS = [  # (ラベル, [パターン], [配分], run_case への追加引数)
    ("安全資産 実質+0.75%", ["P3", "P4"], list(ALLOCS), dict(r_safe=0.0075)),
    ("安全資産 名目1.5%（既存 cash_rate）", ["P3", "P4"], ["60/40"], dict(r_safe=None)),
    ("現住居が持家（待機年の家賃 0）", ["P2", "P3", "P4"], ["60/40"], dict(rent=0.0)),
    ("建物費の実質上昇 +3%（1年遅れ）", ["P2", "P3", "P4"], ["60/40"], dict(esc=0.03)),
    ("NISA なし", ["P1", "P2"], ["60/40", "100/0"], dict(nisa=0.0)),
    ("NISA 世帯 3,600", ["P1", "P2"], ["60/40", "100/0"], dict(nisa=3600.0)),
    ("実質コスト 0.1%（cost）", ["P1", "P2"], ["60/40", "100/0"], dict(prm=dict(cost=0.001))),
    ("σ18%（為替・S&P500 単独の代理）", ["P1", "P2"], list(ALLOCS), dict(prm=dict(sigma=0.18))),
    ("ファットテール t(df5)", ["P1", "P2"], ["60/40", "100/0"], dict(prm=dict(dist="t"))),
    ("国保 楽観", ["P1", "P2"], ["60/40"], dict(mode="楽観")),
    ("国保 悲観", ["P1", "P2"], ["60/40"], dict(mode="悲観")),
]


def grid_DLS(n, seed=pm.SEED):
    rows = []
    for lab, pats, allocs, kw in SENS_DLS:
        for alloc in allocs:
            for pat in pats:
                row, _ = run_case(pat, alloc, 0.04, n, seed, extra=dict(グリッド="DLS", 感度ケース=lab), **kw)
                rows.append(row)
    return rows


# ---------------------------------------------------------------- 出力
def _pick(rows, **kw):
    for r in rows:
        if all(r.get(k) == v for k, v in kw.items()):
            return r
    raise KeyError(kw)


def _c(v):
    return format(round(v), ",")


def to_markdown(dl, dls, n, seed):
    L = ["# v7.3 購入を 1 年遅らせる 4 パターン × 配分 60/40・80/20・100/0（自動生成）", "",
         "S0 中×中・総所要額 K=%s・運用可能額 A=%s・待機年の生活費 L1=%.3f・R3・国保 世帯経路 中・N=%s・seed=%d。万円（2026 年の円の実質）。"
         "再現: `python3 finance/delay_v73.py --grid all --n %d`" % (_c(K), _c(A_INV), pm.DEFAULTS["d0"] + hv.kokuho_array("中")[0] + RENT_WAIT,
                                                                format(n, ","), seed, n), ""]
    L += ["## 1. パターンの定義", "", "| パターン | 購入時期 | 今の資金の置き方（97,000 万円） | 1 年間の相場への露出 |", "|---|---|---|---|",
          "| P1 今すぐ購入（基準） | 今（t=0） | K=33,629 を今払い、W0=63,371 を配分どおり運用（現行 S0 中×中） | W0 のみ |",
          "| P2 全額運用 | 1 年後 | 97,000 − L1 を全額、配分どおりの運用資産で保有。1 年後に K を売って購入 | 全額（K も相場に乗る） |",
          "| P3 購入資金を安全資産 | 1 年後 | K を安全資産（短期国債・預金）、残り 97,000 − K − L1 を配分どおり運用 | 残りのみ |",
          "| P4 半分を安全資産 | 1 年後 | K/2=16,814.5 を安全資産、残りを運用 | 残り＋K/2 |", "",
          "配分: 60/40（債券 40%）・80/20（債券 20%）・100/0（債券 0%）。", ""]
    L += ["## 2. 主表（36 行）", "",
          "| 配分 | パターン | μ% | W0 平均 | 暦1年後 10%点 | 暦1年後 90%点 | 購入資金 5%超不足% | 不足額平均 | 待機年・購入時の税 | 初年度取崩率% 中央/90%点 | 50年枯渇% | 30年枯渇% | 終価中央 | 終価10%点 | 最大DD中央% |",
          "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|"]
    for r in dl:
        L.append("| %s | %s %s | %d | %s | %s | %s | %.2f | %s | %s | %.2f / %.2f | %.2f | %.2f | %s | %s | %.1f |" % (
            r["配分"], r["パターン"], r["パターン名"], r["μ"], _c(r["W0平均"]), _c(r["暦1年後10%点"]), _c(r["暦1年後90%点"]),
            r["購入資金5%超不足確率"], _c(r["不足額平均"]), _c(r["待機年購入時の税平均"]), r["初年度取崩率中央"], r["初年度取崩率90%点"],
            r["枯渇50年"], r["枯渇30年"], _c(r["終価中央値"]), _c(r["終価10%点"]), r["最大DD中央"]))
    L += ["", "## 3. μ4% の 12 ケースの比較", ""]
    cols = [(a, p) for a in ALLOCS for p in PATTERNS]
    sel = [_pick(dl, 配分=a, パターン=p, μ=4.0) for a, p in cols]
    L.append("| 指標 | " + " | ".join("%s %s" % (a, p) for a, p in cols) + " |")
    L.append("|---|" + "---:|" * len(cols))
    for lab, key, f in [("購入時点の W0 平均", "W0平均", "{:,.0f}"), ("購入時点の W0 標準偏差", "W0標準偏差", "{:,.0f}"),
                        ("暦1年後 平均", "暦1年後平均", "{:,.0f}"), ("暦1年後 10%点", "暦1年後10%点", "{:,.0f}"),
                        ("購入資金不足確率%", "購入資金不足確率", "{:.1f}"), ("購入資金 5%超不足確率%", "購入資金5%超不足確率", "{:.1f}"),
                        ("不足額平均", "不足額平均", "{:,.0f}"), ("購入資金 5%点", "購入資金5%点", "{:,.0f}"),
                        ("待機年・購入時の税", "待機年購入時の税平均", "{:,.0f}"), ("初年度取崩率% 中央", "初年度取崩率中央", "{:.2f}"),
                        ("50年枯渇%", "枯渇50年", "{:.2f}"), ("30年枯渇%", "枯渇30年", "{:.2f}"),
                        ("50年後 中央値", "終価中央値", "{:,.0f}"), ("50年後 10%点", "終価10%点", "{:,.0f}"),
                        ("50年後 90%点", "終価90%点", "{:,.0f}"), ("t=10 10%点", "W10年10%点", "{:,.0f}"),
                        ("最大DD中央%", "最大DD中央", "{:.1f}"), ("最大DD90%点%", "最大DD90%点", "{:.1f}"),
                        ("税合計 中央", "税合計中央", "{:,.0f}")]:
        L.append("| %s | %s |" % (lab, " | ".join(f.format(r[key]) for r in sel)))
    L += ["", "## 4. 感度（μ4%%・%d 行）" % len(dls), "",
          "| ケース | 配分 | パターン | W0 平均 | 暦1年後 10%点 | 5%超不足% | 50年枯渇% | 終価中央 | 終価10%点 | 最大DD中央% |",
          "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in dls:
        L.append("| %s | %s | %s %s | %s | %s | %.2f | %.2f | %s | %s | %.1f |" % (
            r["感度ケース"], r["配分"], r["パターン"], r["パターン名"], _c(r["W0平均"]), _c(r["暦1年後10%点"]),
            r["購入資金5%超不足確率"], r["枯渇50年"], _c(r["終価中央値"]), _c(r["終価10%点"]), r["最大DD中央"]))
    return "\n".join(L) + "\n"


OI = hv.OI
ALLOC_COL = {"60/40": OI["blue"], "80/20": OI["orange"], "100/0": OI["verm"]}
ALLOC_LS = {"60/40": "-", "80/20": "--", "100/0": ":"}


def fig_w0(path, dl):
    plt = hv._plt()
    fig, ax = plt.subplots(figsize=(11, 7), facecolor="white")
    y, ys, labs = 0.0, [], []
    for a in ALLOCS:
        for p in PATTERNS:
            r = _pick(dl, 配分=a, パターン=p, μ=4.0)
            col = ALLOC_COL[a]
            ax.plot([r["暦1年後10%点"], r["暦1年後90%点"]], [y, y], color=col, lw=6, solid_capstyle="butt", ls="-")
            ax.plot([r["暦1年後平均"]], [y], "o", color="white", mec=col, mew=2, ms=8, zorder=3)
            ax.text(r["暦1年後90%点"] + 700, y, "平均 %s（10%% %s〜90%% %s）" % (_c(r["暦1年後平均"]), _c(r["暦1年後10%点"]), _c(r["暦1年後90%点"])),
                    va="center", fontsize=9, color="black")
            ys.append(y)
            labs.append("%s %s %s" % (a, p, PATTERNS[p]["short"]))
            y += 1
        y += 0.7
    ax.axvline(W0_PLAN, color=OI["gray"], ls="--", lw=1.2)
    ax.text(W0_PLAN - 300, 4.3, "今すぐ購入の元本 %s" % _c(W0_PLAN), fontsize=9, color=OI["gray"], va="center", ha="right")
    ax.set_yticks(ys)
    ax.set_yticklabels(labs, fontsize=10)
    ax.invert_yaxis()
    ax.set_xlim(40000, 112000)
    ax.set_xlabel("暦 1 年後の運用資産（実質・万円。P1 は購入後 1 年、P2〜P4 は購入時点）")
    ax.set_title("1 年後（暦 1 年）の運用資産の分布 — μ4%")
    ax.grid(axis="x", alpha=0.25)
    fig.subplots_adjust(left=0.2, right=0.97)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def fig_risk(path, dl):
    plt = hv._plt()
    fig, axs = plt.subplots(1, 3, figsize=(14, 5.5), facecolor="white")
    specs = [(axs[0], 3.0, "枯渇50年", "50年枯渇確率 %（μ3%）", "%.1f"),
             (axs[1], 4.0, "終価10%点", "50年後の実質元本 10%点（μ4%、万円）", "{:,.0f}"),
             (axs[2], 4.0, "最大DD中央", "最大ドローダウン 中央 %（μ4%）", "%.0f")]
    w = 0.26
    for k, (ax, mu, key, title, fmt) in enumerate(specs):
        top = max(_pick(dl, 配分=a, パターン=p, μ=mu)[key] for a in ALLOCS for p in PATTERNS)
        for i, a in enumerate(ALLOCS):
            vals = [_pick(dl, 配分=a, パターン=p, μ=mu)[key] for p in PATTERNS]
            xs = np.arange(4) + (i - 1) * w
            ax.bar(xs, vals, w * 0.92, color=ALLOC_COL[a], hatch={"60/40": "", "80/20": "//", "100/0": ".."}[a], edgecolor="white")
            for xx, v in zip(xs, vals):
                ax.text(xx, v + top * 0.012, (fmt.format(v) if "{" in fmt else fmt % v), ha="center", fontsize=7, rotation=90 if k == 1 else 0,
                        va="bottom")
            if k == 0:
                ax.text(xs[0], vals[0] + top * 0.075, a, ha="center", fontsize=9, color=ALLOC_COL[a], rotation=90, va="bottom")
        ax.set_xticks(range(4))
        ax.set_xticklabels(["P1\n今すぐ", "P2\n全額運用", "P3\n購入資金を\n安全資産", "P4\n半分を\n安全資産"], fontsize=9)
        ax.set_title(title, fontsize=11)
        ax.set_ylim(0, top * 1.28)
        ax.grid(axis="y", alpha=0.25)
    fig.subplots_adjust(wspace=0.22, left=0.05, right=0.99, bottom=0.14)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default="all", choices=["DL", "DLS", "all"])
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--seed", type=int, default=pm.SEED)
    ap.add_argument("--csv")
    ap.add_argument("--md")
    ap.add_argument("--fig-dir")
    a = ap.parse_args(argv)
    dl = grid_DL(a.n, a.seed) if a.grid in ("DL", "all") else []
    dls = grid_DLS(a.n, a.seed) if a.grid in ("DLS", "all") else []
    if a.csv:
        hv.write_csv(dl + dls, a.csv)
    if a.md and a.grid == "all":
        with open(a.md, "w", encoding="utf-8", newline="\n") as f:
            f.write(to_markdown(dl, dls, a.n, a.seed))
    if a.fig_dir and a.grid == "all":
        fig_w0(os.path.join(a.fig_dir, "finance_delay_v73_w0.png"), dl)
        fig_risk(os.path.join(a.fig_dir, "finance_delay_v73_risk.png"), dl)
    for r in dl:
        print("%s %s μ%d W0平均=%.0f 枯渇50=%.2f" % (r["配分"], r["パターン"], r["μ"], r["W0平均"], r["枯渇50年"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
