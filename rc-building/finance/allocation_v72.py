"""v7.2: 取り崩し期の株・債券比率（債券 0〜100% の 5% 刻み 21 点）の全探索と「最もバランスが良い」比率の選定。

バランスの定義（docs/finance_allocation_v72.md）:
  足切り（安全の最低線）を満たす比率のうち、シナリオ 9 通り（国保経路 3 × μ 3）での
  「50 年後の元本 10%点」の最大後悔 R(b) = max_s (1 - M5(b,s)/best(s)) が最小の比率。

実行例:
  OMP_NUM_THREADS=1 python3 finance/allocation_v72.py --grid all --n 100000 --jobs 4 \
      --csv finance/allocation_v72_results.csv --summary-csv finance/allocation_v72_summary.csv \
      --md finance/allocation_v72_tables.md --fig-dir docs
"""
import argparse
import csv
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import portfolio_mc as pm  # noqa: E402
import land_option as lo  # noqa: E402
import household_v71 as hv  # noqa: E402

BONDS = [round(0.05 * i, 2) for i in range(21)]
MUS = (0.03, 0.04, 0.05)
PATHS = ("楽観", "中", "悲観")
OLD_PATH = "旧130"
SITE, BCASE, LCASE = "S0", "中", "中"
SCREEN = dict(dep=1.0, w10=0.60, dd90=75.0, cut=35.0)
BAND_TOL = 0.03
ALT_A = dict(dep=1.0, w10=0.65, cut=30.0)
# 変種 = (規則, リバランス, 帯)
VARIANTS = [("R3", "sell", 0.05), ("R0", "sell", 0.05), ("R1", "sell", 0.05), ("R2", "sell", 0.05),
            ("R3", "none", 0.05), ("R3", "both", 0.05), ("R3", "both", 0.0)]
MAIN_V = VARIANTS[0]
GRIDS = ("MAIN", "RULE", "REB", "OLD")
REB_NAME = {"sell": "片方向", "none": "なし", "both": "両方向"}
EPS = 1e-9


def vlabel(v):
    rule, reb, band = v
    s = "%s・%s" % (rule, REB_NAME[reb])
    if reb == "both":
        s += "・帯%dpt" % round(band * 100)
    return s


# ---------------------------------------------------------------- 1 行の計算
_T = {}


def _totals():
    if "t" not in _T:
        _T["t"] = lo.totals(BCASE, LCASE, SITE)
    return _T["t"]


def kokuho_for(path):
    return hv.OLD_KOKUHO if path == OLD_PATH else hv.kokuho_array(path)


def dd_array(path):
    """試行ごとの最大ドローダウン（0〜1）。peak=累積最大、dd=1-path/peak（peak>0）、枯渇は 1.0。"""
    peak = np.maximum.accumulate(path, axis=1)
    dd = np.where(peak > 0, 1 - path / np.where(peak > 0, peak, 1), 0.0)
    return dd.max(axis=1)


def path_metrics(res):
    path = res["path"]
    m = dict(pm.metrics(res))
    f = res["final"]
    dd = dd_array(path)
    m.update({"初期10年10%点": float(np.percentile(path[:, 10], 10)),
              "初期10年中央": float(np.median(path[:, 10])),
              "20年10%点": float(np.percentile(path[:, 20], 10)),
              "終価25%点": float(np.percentile(f, 25)),
              "終価90%点": float(np.percentile(f, 90)),
              "最大DD中央": float(np.median(dd) * 100),
              "最大DD90%点": float(np.percentile(dd, 90) * 100)})
    return m


def run_row(cfg, n, seed):
    t = _totals()
    p = lo.sim_params(t, cfg["mu"], cfg["rule"], 0, cfg["b"], kokuho=kokuho_for(cfg["path"]),
                      record_path=True, rebal_mode=cfg["reb"], rebal_band=cfg["band"])
    res = pm.simulate(p, pm.get_shocks(n, seed, "normal"))
    row = {"グリッド": cfg["grid"], "規則": cfg["rule"], "リバランス": cfg["reb"], "帯": cfg["band"],
           "国保経路": cfg["path"], "μ(%)": round(cfg["mu"] * 100), "債券比率(%)": round(cfg["b"] * 100),
           "株比率(%)": round((1 - cfg["b"]) * 100), "元本": round(res["w0"])}
    row.update(path_metrics(res))
    return row


def configs(grid):
    out = []
    if grid == "all":
        for g in GRIDS:
            out += configs(g)
        return out
    if grid == "MAIN":
        vs, paths = [MAIN_V], PATHS
    elif grid == "RULE":
        vs, paths = VARIANTS[1:4], PATHS
    elif grid == "REB":
        vs, paths = VARIANTS[4:7], PATHS
    elif grid == "OLD":
        vs, paths = [MAIN_V], (OLD_PATH,)
    else:
        raise ValueError(grid)
    for rule, reb, band in vs:
        for path in paths:
            for mu in MUS:
                for b in BONDS:
                    out.append(dict(grid=grid, rule=rule, reb=reb, band=band, path=path, mu=mu, b=b))
    return out


def _work(args):
    return run_row(*args)


def run_grid(name, n, seed, jobs=1):
    cfgs = configs(name)
    t0 = time.time()
    if jobs <= 1:
        rows = []
        for i, c in enumerate(cfgs):
            rows.append(run_row(c, n, seed))
            if (i + 1) % 21 == 0:
                print("  %s %d/%d %.0fs" % (name, i + 1, len(cfgs), time.time() - t0), file=sys.stderr)
        return rows
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        rows = list(ex.map(_work, [(c, n, seed) for c in cfgs], chunksize=7))   # 設定の列挙順
    print("  %s %d rows %.0fs" % (name, len(rows), time.time() - t0), file=sys.stderr)
    return rows


# ---------------------------------------------------------------- 選択（行のリストだけを入力にする純関数）
def _vrows(rows, variant):
    rule, reb, band = variant
    return [r for r in rows if r["規則"] == rule and r["リバランス"] == reb and abs(float(r["帯"]) - band) < 1e-9]


def _index(rows, variant, paths):
    """{(path, μ%, 債券%): row}。paths 以外（旧130 など）は除く。"""
    return {(r["国保経路"], int(round(float(r["μ(%)"]))), int(round(float(r["債券比率(%)"])))): r
            for r in _vrows(rows, variant) if r["国保経路"] in paths}


def _bs(ix):
    return sorted({k[2] for k in ix})


def _sp(paths):
    return "中" if "中" in paths else paths[0]


def _spaths(paths):
    """足切り・同値処理に使う経路の集合。旧130 のときはそれだけ、それ以外は常に 3 経路（中で判定）。"""
    return tuple(paths) if OLD_PATH in paths else PATHS


def _frac(pct):
    return round(pct / 100.0, 2)


def _pmu(mu):
    return int(round(mu * 100))


def scenarios(paths, ix=None):
    mus = sorted({k[1] for k in ix}) if ix else [_pmu(m) for m in MUS]
    return [(p, m) for p in paths for m in mus]


def best_m5(ix, paths):
    bs = _bs(ix)
    return {s: max(ix[(s[0], s[1], b)]["終価10%点"] for b in bs) for s in scenarios(paths, ix)}


def max_regret(rows, variant, paths=PATHS):
    """{b: (R, 最大後悔のシナリオ(path, μ%))}。R は 0〜1。"""
    ix = _index(rows, variant, paths)
    best = best_m5(ix, paths)
    out = {}
    for b in _bs(ix):
        worst, arg = -1.0, None
        for s in scenarios(paths, ix):
            bs_ = best[s]
            r = 1.0 - ix[(s[0], s[1], b)]["終価10%点"] / bs_ if bs_ > 0 else 0.0
            if r > worst + 1e-12:
                worst, arg = r, s
        out[_frac(b)] = (worst, arg)
    return out


def screen_fail(rows, variant, paths=PATHS):
    """{b: 満たさない条件名のリスト}。C3・C4 は R3 の変種にだけ適用。判定は 中（なければ先頭）経路。"""
    paths = _spaths(paths)
    ix = _index(rows, variant, paths)
    sp = _sp(paths)
    r3 = variant[0] == "R3"
    out = {}
    for b in _bs(ix):
        f = []
        r3m = ix[(sp, 3, b)]
        r4m = ix[(sp, 4, b)]
        if r3m["枯渇50年"] > SCREEN["dep"] + EPS:
            f.append("C1")
        if r3m["初期10年10%点"] < SCREEN["w10"] * r3m["元本"] - EPS:
            f.append("C2")
        if r3 and r4m["最大DD90%点"] > SCREEN["dd90"] + EPS:
            f.append("C3")
        if r3 and r4m["削減年割合"] > SCREEN["cut"] + EPS:
            f.append("C4")
        out[_frac(b)] = f
    return out


def screen(rows, variant, paths=PATHS):
    return [b for b, f in screen_fail(rows, variant, paths).items() if not f]


def choose(rows, variant, paths=PATHS, use_screen=True):
    """A.2 の主ルール。dict(opt, band, feasible, regret)。F が空なら opt=None。"""
    regret = max_regret(rows, variant, paths)
    feas = screen(rows, variant, paths) if use_screen else sorted(regret)
    if not feas:
        return dict(opt=None, band=[], feasible=[], regret=regret)
    ix = _index(rows, variant, _spaths(paths))
    sp = _sp(_spaths(paths))

    def key(b):
        m4 = ix[(sp, 4, int(round(b * 100)))]["終価中央値"]
        return (round(regret[b][0], 9), -m4, b)

    opt = min(feas, key=key)
    band = [b for b in feas if regret[b][0] <= regret[opt][0] + BAND_TOL + 1e-12]
    return dict(opt=opt, band=band, feasible=feas, regret=regret)


def choose_alt_a(rows, variant, paths=PATHS):
    """代替 A: 枯渇 μ3 ≤1%（全経路）・初期 10 年 10%点 μ3 ≥ 65%（中）・削減年 μ4 ≤ 30%（R3 のみ）の下で M4 最大。"""
    ix = _index(rows, variant, _spaths(paths))
    sp = _sp(_spaths(paths))
    best = None
    for b in _bs(ix):
        if any(ix[(p, 3, b)]["枯渇50年"] > ALT_A["dep"] + EPS for p in paths):
            continue
        r3m = ix[(sp, 3, b)]
        if r3m["初期10年10%点"] < ALT_A["w10"] * r3m["元本"] - EPS:
            continue
        if variant[0] == "R3" and ix[(sp, 4, b)]["削減年割合"] > ALT_A["cut"] + EPS:
            continue
        m4 = ix[(sp, 4, b)]["終価中央値"]
        if best is None or m4 > best[0] + 1e-9:
            best = (m4, b)
    return None if best is None else _frac(best[1])


ALT_C_METRICS = (("枯渇50年", False), ("初期10年10%点", True), ("最大DD90%点", False),
                 ("終価中央値", True), ("終価10%点", True), ("削減年割合", False))


def alt_c_regret(rows, variant, paths=PATHS):
    """代替 C: 6 指標 × シナリオの 0（最良）〜1（最悪）正規化後悔の最大値。{b: 値}。"""
    ix = _index(rows, variant, paths)
    bs = _bs(ix)
    out = {b: 0.0 for b in bs}
    for s in scenarios(paths, ix):
        for name, large in ALT_C_METRICS:
            vals = {b: ix[(s[0], s[1], b)][name] for b in bs}
            lo_, hi_ = min(vals.values()), max(vals.values())
            if hi_ - lo_ <= 0:
                continue
            for b in bs:
                g = (hi_ - vals[b]) / (hi_ - lo_) if large else (vals[b] - lo_) / (hi_ - lo_)
                out[b] = max(out[b], g)
    return {_frac(b): v for b, v in out.items()}


def choose_alt_c(rows, variant, paths=PATHS):
    rg = alt_c_regret(rows, variant, paths)
    return min(rg, key=lambda b: (round(rg[b], 9), b)), rg


def m5_argmax(rows, variant, path, mu_pct):
    ix = _index(rows, variant, (path,))
    return _frac(max(_bs(ix), key=lambda b: (ix[(path, mu_pct, b)]["終価10%点"], -b)))


def scen_name(s):
    return "%sμ%d" % s


def summary_rows(rows):
    out = []
    todo = [(v, PATHS, vlabel(v)) for v in VARIANTS if any(r["グリッド"] != "OLD" for r in _vrows(rows, v))]
    if any(r["グリッド"] == "OLD" for r in rows):
        todo.append((MAIN_V, (OLD_PATH,), "旧130・" + vlabel(MAIN_V)))
    for v, paths, lab in todo:
        ch = choose(rows, v, paths)
        fail = screen_fail(rows, v, paths)
        aa = choose_alt_a(rows, v, paths)
        cr = alt_c_regret(rows, v, paths)
        for b in sorted(ch["regret"]):
            R, arg = ch["regret"][b]
            f = fail[b]
            out.append({"変種": lab, "債券比率": round(b * 100),
                        "足切り": "○" if not f else "×(%s)" % ",".join(f),
                        "最大後悔%": round(R * 100, 4), "後悔の最大シナリオ": scen_name(arg),
                        "主ルール最適": "★" if ch["opt"] == b else "",
                        "最適帯": "●" if b in ch["band"] else "",
                        "代替A最適": "A" if aa == b else "",
                        "代替C後悔": round(cr[b], 4)})
    return out


# ---------------------------------------------------------------- 出力
def _fmt(v):
    return repr(round(v, 4)) if isinstance(v, float) else v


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


def read_csv(path):
    """CSV を読み直して run_row と同じ型（数値は float/int）の行にする。"""
    num = None
    out = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            row = {}
            for k, v in r.items():
                try:
                    row[k] = int(v)
                except ValueError:
                    try:
                        row[k] = float(v)
                    except ValueError:
                        row[k] = v
            out.append(row)
    return out


def f0(v):
    return format(round(v), ",")


def _row(ix, path, mu, b):
    return ix[(path, mu, round(b * 100))]


def _fl(rs):
    return "／".join("%.2f" % x for x in rs)


def to_markdown(rows, summ):
    L = ["# v7.2 取り崩し期の株・債券比率の全探索（自動生成）", "",
         "S0 中×中・W0 63,371・バッファ 0・N=100,000・seed=%d。万円・実質。再現: `OMP_NUM_THREADS=1 python3 finance/allocation_v72.py --grid all --jobs 4`" % pm.SEED, ""]
    mix = _index(rows, MAIN_V, PATHS)
    ch = choose(rows, MAIN_V)
    opt, band = ch["opt"], ch["band"]
    fail = screen_fail(rows, MAIN_V)
    mark = lambda b: " ★" if b == opt else (" ●" if b in band else "")  # noqa: E731
    L += ["## C.1 主表（R3・片方向・国保 中経路。M1 のみ楽観/悲観も）", "",
          "| 債券% | 株% | 枯渇50 中 μ3/4/5 % | 枯渇50 μ3 楽観/悲観 % | 初期10年 10%点 μ3（W0比） | 50年 中央 μ4 | 50年 10%点 μ3/4/5 | 最大DD 中央/90%点 μ4 % | 削減年 μ4 % | 足切り | 最大後悔 % |",
          "|---:|---:|---|---|---|---:|---|---|---:|:--:|---:|"]
    for b in BONDS:
        a3, a4, a5 = (_row(mix, "中", m, b) for m in (3, 4, 5))
        w10 = a3["初期10年10%点"]
        f = fail[b]
        L.append("| %d | %d | %s | %.2f／%.2f | %s（%.1f%%） | %s | %s | %.0f／%.0f | %.1f | %s | %.1f%s |" % (
            round(b * 100), round((1 - b) * 100),
            "／".join("%.2f" % x["枯渇50年"] for x in (a3, a4, a5)),
            _row(mix, "楽観", 3, b)["枯渇50年"], _row(mix, "悲観", 3, b)["枯渇50年"],
            f0(w10), w10 / a3["元本"] * 100, f0(a4["終価中央値"]),
            "／".join(f0(x["終価10%点"]) for x in (a3, a4, a5)),
            a4["最大DD中央"], a4["最大DD90%点"], a4["削減年割合"],
            "○" if not f else "×", ch["regret"][b][0] * 100, mark(b)))
    L += ["", "★ 主ルールの最適、● 最適帯（後悔 3pt 以内）。足切り F = %s。" % ("、".join("%d%%" % round(x * 100) for x in ch["feasible"]) or "なし"), ""]
    best = best_m5(_index(rows, MAIN_V, PATHS), PATHS)
    ixm = _index(rows, MAIN_V, PATHS)
    L.append("後悔の基準 best(s)（M5=50年後10%点の最大、括弧は最大になる債券比率）: " + "／".join(
        "%s μ%d %s（%d%%）" % (p, m, f0(best[(p, m)]), round(m5_argmax(rows, MAIN_V, p, m) * 100))
        for p in PATHS for m in (3, 4, 5)))
    L += ["", "後悔の内訳（%、中経路の μ3/μ4/μ5。括弧は最大後悔のシナリオ）:", ""]
    for b in (0.2, 0.3, 0.35, 0.4, 0.45):
        rg = [(1 - _row(ixm, "中", m, b)["終価10%点"] / best[("中", m)]) * 100 for m in (3, 4, 5)]
        L.append("- 債券 %d%%: %s（最大 %.1f%%・%s）" % (round(b * 100), "・".join("μ%d %.1f" % (m, x) for m, x in zip((3, 4, 5), rg)),
                                                    ch["regret"][b][0] * 100, scen_name(ch["regret"][b][1])))
    # C.2
    L += ["", "## C.2 決め方の頑健性", "", "| 決め方 | 最適（債券%） | 帯・備考 |", "|---|---:|---|"]
    pct = lambda b: "—" if b is None else "%d" % round(b * 100)  # noqa: E731
    L.append("| 主ルール（足切り＋M5 最大後悔の最小化） | %s | 帯 %s。足切りを外すと %s |" % (
        pct(opt), "〜".join(dict.fromkeys([pct(band[0]), pct(band[-1])])) if band else "—",
        pct(choose(rows, MAIN_V, use_screen=False)["opt"])))
    for p in PATHS:
        c = choose(rows, MAIN_V, (p,))
        L.append("| 主ルール、シナリオを %sのみ | %s | 帯 %s |" % (p, pct(c["opt"]), "・".join(pct(x) for x in c["band"])))
    if any(r["グリッド"] == "OLD" for r in rows):
        c = choose(rows, MAIN_V, (OLD_PATH,))
        L.append("| 主ルール、旧130（参考、3μ のみ） | %s | 帯 %s、後悔 %s |" % (
            pct(c["opt"]), "・".join(pct(x) for x in c["band"]),
            " ".join("%d%% %.1f" % (x, c["regret"][x / 100.0][0] * 100) for x in (30, 35, 40))))
    L.append("| 代替 A（制約付き M4 最大化） | %s | 枯渇 μ3 ≤1%%（3 経路すべて）・初期10年 ≥W0 の 65%%・削減年 ≤30%% |" % pct(choose_alt_a(rows, MAIN_V)))
    cb, cr = choose_alt_c(rows, MAIN_V)
    L.append("| 代替 C（6 指標×9 シナリオの正規化後悔の最小最大） | %s | 後悔 %s |" % (
        pct(cb), " ".join("%d%% %.3f" % (x, cr[x / 100.0]) for x in (25, 30, 35, 40))))
    L.append("| 参考: M5 単独の最大（中）μ3/μ4/μ5 | %s | μ が分かっていれば答えは動く |" % "／".join(
        pct(m5_argmax(rows, MAIN_V, "中", m)) for m in (3, 4, 5)))
    # C.3
    L += ["", "## C.3 感度: 取り崩しルール（片方向リバランス、3 経路×3μ）", "",
          "| 規則 | 足切りなしの後悔最小（帯） | 主ルール（足切りあり） | 枯渇50 中 μ3 20/35/40% | 50年中央 μ4 20/35/40% |", "|---|---|---|---|---|"]
    for v in VARIANTS[:4]:
        if not _vrows(rows, v):
            continue
        ix = _index(rows, v, PATHS)
        c0 = choose(rows, v, use_screen=False)
        c1 = choose(rows, v)
        L.append("| %s | %s（%s）、後悔 %.1f | %s | %s | %s |" % (
            v[0], pct(c0["opt"]), "〜".join(dict.fromkeys([pct(c0["band"][0]), pct(c0["band"][-1])])), c0["regret"][c0["opt"]][0] * 100,
            "なし（足切りを満たす比率なし）" if c1["opt"] is None else "%s（後悔 %.1f）" % (pct(c1["opt"]), c1["regret"][c1["opt"]][0] * 100),
            "／".join("%.2f" % _row(ix, "中", 3, b)["枯渇50年"] for b in (0.2, 0.35, 0.4)),
            "／".join(f0(_row(ix, "中", 4, b)["終価中央値"]) for b in (0.2, 0.35, 0.4))))
    # C.4
    L += ["", "## C.4 感度: リバランスの前提（R3、3 経路×3μ）", "",
          "| リバランス | 主ルール最適（帯） | 最大後悔（最適／35%／40%） | 枯渇50 中 μ3 20/35/40% | 50年中央 μ4 20/35/40% | 50年10%点 μ3 20/35/40% |", "|---|---|---|---|---|---|"]
    for v in [MAIN_V] + VARIANTS[4:]:
        if not _vrows(rows, v):
            continue
        ix = _index(rows, v, PATHS)
        c = choose(rows, v)
        lab = {"sell": "片方向（現行）", "none": "なし（放置）"}.get(v[1], "両方向（帯 %d pt）" % round(v[2] * 100))
        if c["opt"] is None:
            L.append("| %s | なし | | | | |" % lab)
            continue
        L.append("| %s | %s（%s） | %.1f／%.1f／%.1f | %s | %s | %s |" % (
            lab, pct(c["opt"]), "〜".join(dict.fromkeys([pct(c["band"][0]), pct(c["band"][-1])])),
            c["regret"][c["opt"]][0] * 100, c["regret"][0.35][0] * 100, c["regret"][0.4][0] * 100,
            "／".join("%.2f" % _row(ix, "中", 3, b)["枯渇50年"] for b in (0.2, 0.35, 0.4)),
            "／".join(f0(_row(ix, "中", 4, b)["終価中央値"]) for b in (0.2, 0.35, 0.4)),
            "／".join(f0(_row(ix, "中", 3, b)["終価10%点"]) for b in (0.2, 0.35, 0.4))))
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- 図
OI = dict(blue="#0072B2", orange="#E69F00", green="#009E73", verm="#D55E00", pink="#CC79A7", sky="#56B4E9", yellow="#F0E442", gray="#999999")
MUC = {3: OI["verm"], 4: OI["blue"], 5: OI["green"]}


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font_manager.fontManager.addfont("/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf")
    plt.rcParams["font.family"] = "IPAPGothic"
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def _end_labels(ax, items, fs=7.5, gap=0.075, x=1.01):
    """系列の右端に色付きラベルを直付け。items=[(y データ値, 文字, 色)]。縦に重ならないよう軸座標で間隔を確保。"""
    ax.figure.canvas.draw()
    inv = ax.transData
    pos = []
    for y, s, c in items:
        yy = ax.transAxes.inverted().transform(inv.transform((0, y)))[1]
        pos.append([yy, s, c])
    pos.sort(key=lambda a: a[0])
    for _ in range(200):
        moved = False
        for i in range(1, len(pos)):
            d = pos[i][0] - pos[i - 1][0]
            if d < gap - 1e-9:
                pos[i][0] += (gap - d) / 2
                pos[i - 1][0] -= (gap - d) / 2
                moved = True
        if not moved:
            break
    for yy, s, c in pos:
        ax.text(x, yy, s, transform=ax.transAxes, color=c, fontsize=fs, va="center", ha="left", clip_on=False)


def _decor(ax, band, opt, top_labels=True):
    if band:
        ax.axvspan(band[0] * 100 - 1.5, band[-1] * 100 + 1.5, color="#e4e4e4", alpha=0.8, zorder=0)
    if opt is not None:
        ax.axvline(opt * 100, color="#444444", lw=1.3, zorder=1)
    for x, lab in ((40, "60/40"), (20, "80/20")):
        ax.axvline(x, color="#777777", lw=0.8, ls=":", zorder=1)
        if top_labels:
            ax.text(x, 1.015, lab, transform=ax.get_xaxis_transform(), ha="center", va="bottom", fontsize=7, color="#555555")
    ax.set_xlim(0, 100)
    ax.set_xticks(range(0, 101, 20))
    ax.set_xticklabels(["%d\n(株%d)" % (x, 100 - x) for x in range(0, 101, 20)], fontsize=7)
    ax.tick_params(axis="y", labelsize=8)
    ax.grid(alpha=0.25)


def fig_metrics(rows, path):
    plt = _plt()
    ix = _index(rows, MAIN_V, PATHS)
    ch = choose(rows, MAIN_V)
    opt, band = ch["opt"], ch["band"]
    xs = [b * 100 for b in BONDS]
    g = lambda p, m, k, scale=1.0: [ix[(p, m, round(b * 100))][k] * scale for b in BONDS]  # noqa: E731
    fig, axs = plt.subplots(2, 3, figsize=(14, 8), facecolor="white")
    fig.subplots_adjust(left=0.06, right=0.93, top=0.89, bottom=0.09, wspace=0.42, hspace=0.45)
    w0 = ix[("中", 3, 0)]["元本"]
    specs = [
        ("(a) 50年枯渇確率 %（実線 中、破線 悲観 μ3）", "枯渇50年", 1.0, "中", 1.0),
        ("(b) 初期10年の10%点（W0比 %）", "初期10年10%点", 100.0 / w0, "中", 60.0),
        ("(c) 50年後の中央値（億円）", "終価中央値", 1e-4, "中", None),
        ("(d) 50年後の10%点（億円。●=各μの最大）", "終価10%点", 1e-4, "中", None),
        ("(e) 最大DD 90%点 %（μ4。実線 中、細線 楽観・悲観）", "最大DD90%点", 1.0, "中", 75.0),
        ("(f) 生活費の削減年割合 %（μ4）", "削減年割合", 1.0, "中", 35.0),
    ]
    for ax, (title, key, sc, _, ref) in zip(axs.ravel(), specs):
        ax.set_title(title, fontsize=9, loc="left", pad=16)
        items = []
        if key in ("枯渇50年", "最大DD90%点", "削減年割合") and key != "枯渇50年":
            mus = (4,)
        else:
            mus = (3, 4, 5)
        for m in mus:
            y = g("中", m, key, sc)
            ax.plot(xs, y, color=MUC[m], lw=1.8, zorder=3)
            items.append((y[-1], "μ%d%%" % m, MUC[m]))
            if key == "終価10%点":
                k = int(np.argmax(y))
                ax.plot([xs[k]], [y[k]], "o", color=MUC[m], ms=6, zorder=4)
        if key == "枯渇50年":
            y = g("悲観", 3, key)
            ax.plot(xs, y, color=MUC[3], lw=1.3, ls="--", zorder=3)
            items.append((y[-1], "悲観μ3", MUC[3]))
        if key == "最大DD90%点":
            for p, ls_ in (("楽観", "-"), ("悲観", "-")):
                y = g(p, 4, key)
                ax.plot(xs, y, color=MUC[4], lw=0.9, alpha=0.6, ls=ls_, zorder=2)
                items.append((y[-1], p, MUC[4]))
        if ref is not None:
            ax.axhline(ref, color="#444444", lw=0.9, ls="--", zorder=2)
        _decor(ax, band, opt)
        _end_labels(ax, items)
    fig.suptitle("債券比率と指標（R3・片方向・国保 中経路・S0 中×中。灰帯＝最適帯、太線＝最適、点線＝60/40・80/20、破線＝足切りの閾値）", fontsize=10, x=0.06, ha="left", y=0.975)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def fig_balance(rows, path):
    plt = _plt()
    ch = choose(rows, MAIN_V)
    opt, band = ch["opt"], ch["band"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(14, 6), facecolor="white")
    fig.subplots_adjust(left=0.06, right=0.93, top=0.88, bottom=0.1, wspace=0.28)
    cols = [OI["blue"], OI["orange"], OI["green"], OI["pink"], OI["sky"], OI["verm"]]
    items = []
    for v, c in zip(VARIANTS, ["#000000"] + cols):
        if not _vrows(rows, v):
            continue
        rg = max_regret(rows, v)
        xs = sorted(rg)
        y = [rg[b][0] * 100 for b in xs]
        main = v == MAIN_V
        a1.plot([b * 100 for b in xs], y, color=c, lw=3.0 if main else 1.3, zorder=4 if main else 3)
        k = int(np.argmin(y))
        a1.plot([xs[k] * 100], [y[k]], "o", color=c, ms=8 if main else 5, zorder=5)
        items.append((y[-1], vlabel(v), c))
    _decor(a1, band, opt)
    a1.set_ylim(0, 100)
    a1.set_ylabel("最大後悔 %（50年後10%点、9シナリオ中の最悪）")
    a1.set_title("(左) 債券比率ごとの最大後悔（最小が最も釣り合う比率）", fontsize=10, loc="left", pad=16)
    feas = ch["feasible"]
    if feas:
        a1.plot([feas[0] * 100, feas[-1] * 100], [2.5, 2.5], color="#222222", lw=5, solid_capstyle="butt", zorder=6)
        a1.text((feas[0] + feas[-1]) * 50, 5.5, "足切り F（主）", ha="center", fontsize=8)
    _end_labels(a1, items, fs=7)
    # 右: トレードオフ
    ix = _index(rows, MAIN_V, PATHS)
    x = [ix[("悲観", 3, round(b * 100))]["枯渇50年"] for b in BONDS]
    y = [ix[("中", 4, round(b * 100))]["終価中央値"] / 1e4 for b in BONDS]
    a2.plot(x, y, color="#888888", lw=1.2, zorder=2)
    a2.plot(x, y, "o", color="#888888", ms=3, zorder=3)
    a2.axvline(1.0, color="#444444", ls="--", lw=0.9)
    a2.text(1.03, 0.02, "1%", transform=a2.get_xaxis_transform(), fontsize=8)
    off = {0.0: (0, 7), 0.05: (4, -9)}
    for b, xx, yy in zip(BONDS, x, y):
        k = round(b * 100)
        if b == opt:
            continue
        if k in (40, 20, 85, 95):
            continue
        a2.text(xx, yy, " %d" % k, fontsize=5.5, color="#444444", va="center", ha="left")
    for kk, c in ((40, OI["blue"]), (20, OI["orange"])):
        i = BONDS.index(round(kk / 100, 2))
        a2.plot([x[i]], [y[i]], "o", color=c, ms=10, zorder=5)
        a2.annotate("%d/%d" % (100 - kk, kk), (x[i], y[i]), xytext=(26, -22) if kk == 40 else (22, 16), textcoords="offset points", fontsize=9, color=c,
                    arrowprops=dict(arrowstyle="-", color=c, lw=0.8))
    if opt is not None:
        i = BONDS.index(opt)
        a2.plot([x[i]], [y[i]], "*", color=OI["verm"], ms=20, zorder=6)
        a2.annotate("最適 %d/%d" % (round((1 - opt) * 100), round(opt * 100)), (x[i], y[i]), xytext=(-80, 24), textcoords="offset points",
                    fontsize=9, color=OI["verm"], arrowprops=dict(arrowstyle="-", color=OI["verm"], lw=0.8))
    a2.set_xlabel("50年枯渇確率 %（μ3%・悲観経路）→ 悪い")
    a2.set_ylabel("50年後の中央値 億円（μ4%・中経路）→ 良い")
    a2.set_title("(右) 安全と余裕のトレードオフ（各点の数字は債券%）", fontsize=10, loc="left", pad=16)
    a2.grid(alpha=0.25)
    a2.set_xlim(-0.2, max(x) * 1.08)
    fig.suptitle("最もバランスが良い債券比率（R3・片方向・S0 中×中。灰帯＝最適帯、太線＝最適、点線＝60/40・80/20）", fontsize=10, x=0.06, ha="left", y=0.975)
    fig.savefig(path, dpi=200, facecolor="white", metadata={"Software": None})
    plt.close(fig)


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default="all", choices=list(GRIDS) + ["all"])
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--seed", type=int, default=pm.SEED)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--csv")
    ap.add_argument("--summary-csv")
    ap.add_argument("--md")
    ap.add_argument("--fig-dir")
    a = ap.parse_args(argv)
    t0 = time.time()
    names = GRIDS if a.grid == "all" else (a.grid,)
    rows = []
    for g in names:
        rows += run_grid(g, a.n, a.seed, a.jobs)
    rows = [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in rows]   # CSV と同じ丸めで表・図を作る
    summ = summary_rows(rows)
    if a.csv:
        write_csv(rows, a.csv)
    if a.summary_csv:
        write_csv(summ, a.summary_csv)
    if a.grid == "all":
        if a.md:
            with open(a.md, "w", encoding="utf-8", newline="\n") as f:
                f.write(to_markdown(rows, summ))
        if a.fig_dir:
            fig_metrics(rows, os.path.join(a.fig_dir, "finance_allocation_v72_metrics.png"))
            fig_balance(rows, os.path.join(a.fig_dir, "finance_allocation_v72_balance.png"))
    if _vrows([r for r in rows if r["グリッド"] != "OLD"], MAIN_V):
        ch = choose(rows, MAIN_V)
        print("最適 b*=%s 帯=%s F=%s" % (ch["opt"], ch["band"], ch["feasible"]))
    print("elapsed %.1fs, %d rows" % (time.time() - t0, len(rows)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
