"""v7.1: 国保・年金を世帯（大人 2 名・子 1 名）の年次経路で再計算し、債券比率 40%→20% を比較する。

旧定数 130 万円/年（pm.DEFAULTS["kokuho"]）は既定のまま残し、世帯経路は opt-in の配列で
simulate() に渡す。既存の結果ファイル（results.csv・land_option_results.csv など）は変更しない。

実行例:
  python3 finance/household_v71.py --grid all --n 100000 \
      --csv finance/household_v71_results.csv --paths-csv finance/household_v71_paths.csv \
      --md finance/household_v71_tables.md --fig-dir docs
"""
import argparse
import csv
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402

# ---------------------------------------------------------------- 制度の仮定（2026 年度、万円/年、実質一定）
# (所得割率, 均等割/人, 平等割/世帯, 上限)。自治体が決まったらここだけ差し替える。
RATES = dict(
    med=(0.075, 3.6, 2.5, 66.0),
    sup=(0.025, 1.2, 0.8, 26.0),
    care=(0.022, 1.6, 0.0, 17.0),
    kid=(0.0025, 0.15, 0.10, 3.0),
)
NENKIN = 1.792 * 12      # 国民年金保険料 21.504 万円/年/人
KAIGO1 = 0.6225 * 12     # 介護保険 1 号 基準額 7.47 万円/年/人
KOUKI = (0.105, 5.2, 85.0)   # 後期高齢者医療 (所得割率, 均等割/人, 上限/人)
MODES = {
    "楽観": dict(I=0.0, k1=1.0, stud=True),
    "中": dict(I=400.0, k1=1.3, stud=True),
    "悲観": dict(I=None, k1=2.4, stud=False),   # I=None は各区分が上限
}
A0, C0, CHILD_OUT = 45, 9, 22
PENSION_PER = 83.0
OLD_KOKUHO = 130.0
SITE, BCASE, LCASE = "S0", "中", "中"
MUS = (0.03, 0.04, 0.05)
HH_MODES = ("旧130", "楽観", "中", "悲観")
PATH_COLS = ["t", "age_a", "age_c", "med", "sup", "care", "kid", "kokuho", "kouki", "kaigo1",
             "nenkin_a", "nenkin_c", "total"]


def household_path(mode, a0=A0, c0=C0, T=50, care=True, child_out=CHILD_OUT):
    """世帯の国保＋後期＋介護 1 号＋国民年金の年次経路（長さ T の配列の辞書）。"""
    m = MODES[mode]
    I, k1, stud = m["I"], m["k1"], m["stud"]
    out = {k: np.zeros(T) for k in PATH_COLS}
    for t in range(T):
        a, c = a0 + t, c0 + t
        child = c < child_out
        out["t"][t], out["age_a"][t], out["age_c"][t] = t, a, c
        if a < 75:
            mem = 2 + int(child)
            kk = 2 if (40 <= a <= 64 and care) else 0
            kidm = 2 + int(child and c >= 19)
            ns = dict(med=mem, sup=mem, care=kk, kid=kidm)
            for key, (r, e, h, cap) in RATES.items():
                if key == "care" and kk == 0:
                    v = 0.0
                else:
                    v = cap if I is None else min(cap, r * I + e * ns[key] + h)
                out[key][t] = v
            out["kokuho"][t] = sum(out[k][t] for k in RATES)
        else:
            assert c >= child_out, "75 歳以上では子が独立済みの前提"
            r, e, cap = KOUKI
            out["kouki"][t] = 2 * (cap if I is None else min(cap, e + r * I / 2))
        if a >= 65 and care:
            out["kaigo1"][t] = 2 * KAIGO1 * k1
        if a < 60:
            out["nenkin_a"][t] = 2 * NENKIN
        if child and 20 <= c <= 21 and not stud:
            out["nenkin_c"][t] = NENKIN
        out["total"][t] = (out["kokuho"][t] + out["kouki"][t] + out["kaigo1"][t]
                           + out["nenkin_a"][t] + out["nenkin_c"][t])
    return out


def kokuho_array(mode, **kw):
    return household_path(mode, **kw)["total"]


# ---------------------------------------------------------------- MC
def _t():
    return lo.totals(BCASE, LCASE, SITE)


def kokuho_for(mode, **kw):
    return OLD_KOKUHO if mode == "旧130" else kokuho_array(mode, **kw)


def kokuho_stats(kk):
    if np.ndim(kk) == 0:
        v = float(kk)
        return v, v, v, v * 50
    return float(kk[0]), float(kk[9]), float(kk[19]), float(np.sum(kk))


def run(t, mode, b, mu, n, seed=pm.SEED, rule="R3", k=0, kw=None, extra=None, site_t=None):
    """1 行分のシミュレーション。(行 dict, 元本経路の全 t パーセンタイル) を返す。"""
    kw = dict(kw or {})
    ext = dict(extra or {})
    sim_kw = {x: ext.pop(x) for x in ("pension", "age0", "pension_start") if x in ext}
    kk = kokuho_for(mode, **kw)
    p = lo.sim_params(t, mu, rule, k, b, kokuho=kk, record_path=True, **sim_kw)
    z = pm.get_shocks(n, seed, "normal")
    res = pm.simulate(p, z)
    path = res["path"]
    row = dict(ext)
    row.update(pm.metrics(res))
    k0, k10, k20, ksum = kokuho_stats(kk)
    peak = np.maximum.accumulate(path, axis=1)
    dd = np.where(peak > 0, 1 - path / np.where(peak > 0, peak, 1), 0.0).max(axis=1)
    row.update({"μ": mu * 100, "国保経路": mode, "債券比率": round(b * 100), "株比率": round((1 - b) * 100),
                "国保初年度": k0, "国保10年目": k10, "国保20年目": k20, "国保50年合計": ksum,
                "元本": round(res["w0"]), "終価90%点": float(np.percentile(res["final"], 90)),
                "W10年10%点": float(np.percentile(path[:, 10], 10)),
                "最大DD中央": float(np.median(dd) * 100), "最大DD90%点": float(np.percentile(dd, 90) * 100)})
    pct = np.percentile(path, [10, 50, 90], axis=0)   # 3×(T+1)
    for y in (0, 10, 20, 30, 40, 50):
        for j, nm in enumerate(("p10", "p50", "p90")):
            row["実質元本_y%d_%s" % (y, nm)] = float(pct[j, y])
    return row, pct


def grid_HH(n, seed=pm.SEED):
    t = _t()
    rows, pcts = [], {}
    for mode in HH_MODES:
        for b in (0.4, 0.2):
            for mu in MUS:
                ex = dict(グリッド="HH", 敷地=SITE, 規則="R3", バッファ=0)
                row, pct = run(t, mode, b, mu, n, seed, extra=ex)
                rows.append(row)
                pcts[(mode, round(b * 100), round(mu * 100))] = pct
    return rows, pcts


SENS = [  # (ラベル, household_path の kw, 追加の simulate 引数)
    ("基準 45歳・子9歳", {}, {}),
    ("大人40歳", dict(a0=40), dict(age0=40)),
    ("大人49歳", dict(a0=49), dict(age0=49)),
    ("子6歳", dict(c0=6), {}),
    ("子12歳", dict(c0=12), {}),
    ("公的年金65歳〜83/人×2", {}, dict(pension=2 * PENSION_PER, age0=45, pension_start=65)),
    ("介護分なし", dict(care=False), {}),
]


def grid_HHS(n, seed=pm.SEED):
    t = _t()
    rows = []
    for lab, kw, sx in SENS:
        for mode in ("楽観", "中", "悲観"):
            for mu in (0.03, 0.04):
                ex = dict(グリッド="HHS", 敷地=SITE, 規則="R3", バッファ=0, 感度ケース=lab)
                ex.update(sx)
                row, _ = run(t, mode, 0.4, mu, n, seed, kw=kw, extra=ex)
                row.pop("pension", None), row.pop("age0", None), row.pop("pension_start", None)
                if "pension" in sx:
                    row["国保50年合計"] -= sx["pension"] * 30   # 純（年金受給 t=20..49 の 30 年を差し引く）
                rows.append(row)
    return rows


def grid_HHREF(n, seed=pm.SEED):
    rows = []
    for key in ("A-W", "A-S", "G"):
        t = lo.totals(BCASE, LCASE, key)
        for mode in ("楽観", "中", "悲観"):
            for mu in MUS:
                ex = dict(グリッド="HHREF", 敷地=key, 規則="R3", バッファ=0)
                if t["W0"] <= 0:
                    ex.update({"国保経路": mode, "μ": mu * 100, "元本": round(t["W0"])})
                    rows.append(ex)
                    continue
                row, _ = run(t, mode, 0.4, mu, n, seed, extra=ex)
                rows.append(row)
    return rows


# ---------------------------------------------------------------- 出力
def paths_rows():
    rows = []
    for mode in ("楽観", "中", "悲観"):
        h = household_path(mode)
        for i in range(50):
            tot = float(h["total"][i])
            rows.append({"経路": mode, "t": i, "大人年齢": int(h["age_a"][i]), "子年齢": int(h["age_c"][i]),
                         "医療": round(float(h["med"][i]), 4), "支援": round(float(h["sup"][i]), 4),
                         "介護2号": round(float(h["care"][i]), 4), "子ども": round(float(h["kid"][i]), 4),
                         "国保計": round(float(h["kokuho"][i]), 4), "後期": round(float(h["kouki"][i]), 4),
                         "介護1号": round(float(h["kaigo1"][i]), 4),
                         "年金_大人": round(float(h["nenkin_a"][i]), 4), "年金_子": round(float(h["nenkin_c"][i]), 4),
                         "合計": round(tot, 4), "旧130": OLD_KOKUHO, "差": round(tot - OLD_KOKUHO, 4)})
    return rows


def _fmt(v):
    if isinstance(v, float):
        return repr(round(v, 4))
    return v


def write_csv(rows, path):
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: _fmt(r.get(k, "")) for k in cols})


def _pick(rows, **kw):
    for r in rows:
        if all(r.get(k) == v for k, v in kw.items()):
            return r
    raise KeyError(kw)


def to_markdown(paths, hh, hhs, hhref):
    L = ["# v7.1 国保・年金の世帯年次経路と債券比率の比較（自動生成）", "",
         "S0 中×中・W0 63,371・R3・バッファ 0・N=100,000・seed=%d。万円。再現: `python3 finance/household_v71.py --grid all`" % pm.SEED, ""]
    L += ["## 1. 年次経路の要約（万円/年）", "", "| 経路 | 初年度 | 10年目(t=9) | 20年目(t=19) | 50年合計 | 50年平均 |", "|---|---:|---:|---:|---:|---:|"]
    for m in ("楽観", "中", "悲観"):
        a = kokuho_array(m)
        L.append("| %s | %.3f | %.3f | %.3f | %.2f | %.2f |" % (m, a[0], a[9], a[19], a.sum(), a.mean()))
    L.append("| 旧130 | 130.000 | 130.000 | 130.000 | 6500.00 | 130.00 |")
    L += ["", "## 2. 国保経路 × 債券比率（S0 中×中）", "",
          "| 国保経路 | 債券 | μ% | 初年度取崩率% | 枯渇50年% | 枯渇30年% | 終価中央 | 終価10%点 | 終価90%点 | W10年10%点 | 最大DD中央% | 最大DD90%点% | 削減年割合% |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in hh:
        L.append("| %s | %d | %d | %.2f | %.1f | %.1f | %s | %s | %s | %s | %.0f | %.0f | %.1f |" % (
            r["国保経路"], r["債券比率"], r["μ"], r["初年度取崩率"], r["枯渇50年"], r["枯渇30年"],
            format(round(r["終価中央値"]), ","), format(round(r["終価10%点"]), ","), format(round(r["終価90%点"]), ","),
            format(round(r["W10年10%点"]), ","), r["最大DD中央"], r["最大DD90%点"], r["削減年割合"]))
    L += ["", "## 3. 60/40 と 80/20 の比較（国保 中経路）", "",
          "| 指標 | " + " | ".join("%s μ%d" % (lab, mu) for mu in (3, 4, 5) for lab in ("60/40", "80/20")) + " |",
          "|---|" + "---:|" * 6]
    sel = [_pick(hh, 国保経路="中", 債券比率=b, μ=float(mu)) for mu in (3, 4, 5) for b in (40, 20)]
    for lab, key, f in [("50年枯渇%", "枯渇50年", "%.1f"), ("初年度取崩率%", "初年度取崩率", "%.2f"),
                        ("50年後 元本 中央", "終価中央値", "{:,.0f}"), ("50年後 10%点", "終価10%点", "{:,.0f}"),
                        ("50年後 90%点", "終価90%点", "{:,.0f}"), ("t=10 元本 10%点", "W10年10%点", "{:,.0f}"),
                        ("最大DD中央%", "最大DD中央", "%.0f"), ("最大DD90%点%", "最大DD90%点", "%.0f")]:
        cells = [(f.format(r[key]) if "{" in f else f % r[key]) for r in sel]
        L.append("| %s | %s |" % (lab, " | ".join(cells)))
    L.append("| 削減年割合%%(μ4) | — | — | %.1f | %.1f | — | — |" % (sel[2]["削減年割合"], sel[3]["削減年割合"]))
    L += ["", "## 4. 感度（債券 40%）", "",
          "| ケース | 経路 | μ% | 初年度 | 10年目 | 20年目 | 50年合計 | 枯渇50年% |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for r in hhs:
        L.append("| %s | %s | %d | %.1f | %.1f | %.1f | %.0f | %.1f |" % (
            r["感度ケース"], r["国保経路"], r["μ"], r["国保初年度"], r["国保10年目"], r["国保20年目"], r["国保50年合計"], r["枯渇50年"]))
    L += ["", "## 5. 参考: 他の敷地（債券 40%・R3・中×中）", "",
          "| 敷地 | 国保経路 | μ% | W0 | 枯渇50年% | 終価10%点 |", "|---|---|---:|---:|---:|---:|"]
    for r in hhref:
        if "枯渇50年" in r:
            L.append("| %s | %s | %d | %s | %.1f | %s |" % (r["敷地"], r["国保経路"], r["μ"], format(r["元本"], ","), r["枯渇50年"], format(round(r["終価10%点"]), ",")))
        else:
            L.append("| %s | %s | %d | %s | 不成立(未計算) | — |" % (r["敷地"], r["国保経路"], r["μ"], format(r["元本"], ",")))
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- 図
OI = dict(blue="#0072B2", orange="#E69F00", green="#009E73", verm="#D55E00", pink="#CC79A7", sky="#56B4E9", yellow="#F0E442", gray="#7f7f7f")


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font_manager.fontManager.addfont("/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf")
    plt.rcParams["font.family"] = "IPAPGothic"
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def fig_paths(path):
    plt = _plt()
    hm, ho, hp = (household_path(m) for m in ("中", "楽観", "悲観"))
    age = hm["age_a"]
    fig, ax = plt.subplots(figsize=(11, 6), facecolor="white")
    parts = [("国保 医療", hm["med"], OI["blue"]), ("国保 支援金", hm["sup"], OI["sky"]),
             ("国保 介護2号", hm["care"], OI["green"]), ("国保 子ども", hm["kid"], OI["yellow"]),
             ("後期高齢者", hm["kouki"], OI["pink"]), ("介護1号", hm["kaigo1"], OI["orange"]),
             ("国民年金", hm["nenkin_a"] + hm["nenkin_c"], OI["verm"])]
    ax.stackplot(age, *[p[1] for p in parts], colors=[p[2] for p in parts], alpha=0.85)
    ax.plot(age, ho["total"], color="black", lw=1.6, ls="-")
    ax.plot(age, hp["total"], color="black", lw=1.6, ls="-")
    ax.axhline(OLD_KOKUHO, color=OI["gray"], ls="--", lw=1.5)
    ax.set_xlim(45, 94)
    ax.set_ylim(0, 215)
    ax.text(94.3, ho["total"][-1], "楽観 %.1f" % ho["total"][-1], va="center", fontsize=9)
    ax.text(94.3, hp["total"][-1], "悲観 %.1f" % hp["total"][-1], va="center", fontsize=9)
    ax.text(94.3, hm["total"][-1], "中 %.1f" % hm["total"][-1], va="center", fontsize=9)
    ax.text(94.3, OLD_KOKUHO + 4, "旧130", va="center", fontsize=9, color=OI["gray"])
    # 積み上げ面のラベルは帯の中央に直付け（面積の広い区間）
    base = np.zeros(50)
    for (lab, arr, col) in parts:
        mid = base + arr / 2
        idx = int(np.argmax(arr)) if arr.max() > 6 else None
        if idx is not None:
            ax.text(age[idx] + (0.5 if lab != "国保 医療" else 0.5), mid[idx], lab, fontsize=8, va="center", color="black")
        base = base + arr
    for x, s in [(55, "55歳 子が独立前に\n19歳（支援金均等割）"), (58, "子が独立(58歳)"), (60, "60歳 国民年金終了"), (65, "65歳 介護1号へ"), (75, "75歳 後期高齢者医療")]:
        ax.axvline(x, color=OI["gray"], lw=0.6)
    ax.text(58.2, 205, "子が独立", fontsize=8)
    ax.text(60.2, 190, "60歳 国民年金終了", fontsize=8)
    ax.text(65.2, 175, "65歳 介護1号", fontsize=8)
    ax.text(75.2, 192, "75歳 後期高齢者医療", fontsize=8)
    ax.text(55.2, 135, "55歳 子19歳", fontsize=8)
    ax.set_xlabel("大人の年齢（上: t 年目＝年齢−45、子の年齢＝t＋9）")
    ax.set_ylabel("万円/年（実質）")
    ax.set_title("国保・年金の世帯年次経路（中経路の積み上げ、楽観・悲観の合計、旧130）")
    sec = ax.secondary_xaxis("top", functions=(lambda x: x - 45, lambda x: x + 45))
    sec.set_xlabel("t")
    for s in ("top",):
        pass
    fig.subplots_adjust(right=0.9)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def fig_cum(path):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(10, 6), facecolor="white")
    x = np.arange(0, 51)
    series = [("楽観", kokuho_array("楽観"), OI["green"]), ("中", kokuho_array("中"), OI["blue"]),
              ("悲観", kokuho_array("悲観"), OI["verm"]), ("旧130×t", np.full(50, OLD_KOKUHO), OI["gray"])]
    ax.set_xlim(0, 62)
    for lab, a, col in series:
        c = np.concatenate([[0.0], np.cumsum(a)])
        ax.plot(x, c, color=col, lw=2.2, ls="--" if lab.startswith("旧") else "-")
        ax.text(50.8, c[-1], "%s %s" % (lab, format(round(c[-1]), ",")), color=col, va="center", fontsize=10)
    ax.set_xlabel("経過年 t")
    ax.set_ylabel("累計 万円（実質）")
    ax.set_title("国保・年金の 50 年累計（世帯）")
    ax.grid(alpha=0.25)
    fig.subplots_adjust(right=0.88)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def fig_bond(path, hh, pcts):
    plt = _plt()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 5.8), facecolor="white")
    w = 0.38
    for i, (b, col, lab) in enumerate([(40, OI["blue"], "株60／債券40"), (20, OI["orange"], "株80／債券20")]):
        vals = [_pick(hh, 国保経路="中", 債券比率=b, μ=float(mu))["枯渇50年"] for mu in (3, 4, 5)]
        xs = np.arange(3) + (i - 0.5) * w
        a1.bar(xs, vals, w, color=col)
        for xx, v in zip(xs, vals):
            a1.text(xx, v + 0.04, "%.1f" % v, ha="center", fontsize=10)
        a1.text(1.0, 2.45 - 0.2 * i, "■ " + lab, color=col, fontsize=10, ha="center")
    a1.set_xticks(range(3))
    a1.set_xticklabels(["μ3%", "μ4%", "μ5%"])
    a1.set_ylabel("50年枯渇確率 %")
    a1.set_title("50年枯渇確率（国保 中経路・S0 中×中・R3）")
    a1.set_ylim(0, 2.6)
    ty = np.arange(51)
    for b, col, lab in [(40, OI["blue"], "株60／債券40"), (20, OI["orange"], "株80／債券20")]:
        p = pcts[("中", b, 4)]
        a2.fill_between(ty, p[0], p[2], color=col, alpha=0.18)
        a2.plot(ty, p[1], color=col, lw=1.4)
        a2.plot(ty, p[0], color=col, lw=2.8)
        a2.text(50.6, p[0][-1] + (-14000 if b == 20 else 12000), "%s 10%%点 %s" % (lab, format(round(p[0][-1]), ",")), color=col, fontsize=8, va="center")
        a2.text(50.6, p[2][-1], "%s 90%%点 %s" % (lab, format(round(p[2][-1]), ",")), color=col, fontsize=8, va="center")
    a2.set_xlim(0, 50)
    a2.set_ylim(0, 450000)
    a2.set_xlabel("経過年 t")
    a2.set_ylabel("実質元本 万円（太線 10%点・細線 中央・帯 10〜90%）")
    a2.set_title("実質元本の推移（μ4%・国保 中経路）")
    a2.grid(alpha=0.25)
    fig.subplots_adjust(right=0.82, wspace=0.3)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default="all", choices=["paths", "HH", "HHS", "HHREF", "all"])
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--seed", type=int, default=pm.SEED)
    ap.add_argument("--csv")
    ap.add_argument("--paths-csv")
    ap.add_argument("--md")
    ap.add_argument("--fig-dir")
    a = ap.parse_args(argv)
    g = a.grid
    paths = paths_rows()
    hh, pcts, hhs, hhref = [], {}, [], []
    if g in ("HH", "all"):
        hh, pcts = grid_HH(a.n, a.seed)
    if g in ("HHS", "all"):
        hhs = grid_HHS(a.n, a.seed)
    if g in ("HHREF", "all"):
        hhref = grid_HHREF(a.n, a.seed)
    if a.paths_csv:
        write_csv(paths, a.paths_csv)
    if a.csv:
        write_csv(hh + hhs + hhref, a.csv)
    if a.md and g == "all":
        with open(a.md, "w", encoding="utf-8", newline="\n") as f:
            f.write(to_markdown(paths, hh, hhs, hhref))
    if a.fig_dir and g == "all":
        fig_paths(os.path.join(a.fig_dir, "finance_household_v71_paths.png"))
        fig_cum(os.path.join(a.fig_dir, "finance_household_v71_cum.png"))
        fig_bond(os.path.join(a.fig_dir, "finance_household_v71_bond.png"), hh, pcts)
    for r in hh:
        if r["国保経路"] in ("旧130", "中") and r["債券比率"] in (40, 20):
            print("%s b%d μ%d 枯渇50=%.1f 取崩率=%.2f 終価中央=%.0f p10=%.0f" % (
                r["国保経路"], r["債券比率"], r["μ"], r["枯渇50年"], r["初年度取崩率"], r["終価中央値"], r["終価10%点"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
