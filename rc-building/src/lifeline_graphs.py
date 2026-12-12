#!/usr/bin/env python3
"""v6.4 ライフラインの使用用途別グラフと資産計画への位置づけ（v6.3 の生成物を読むだけ。再計算・乱数なし）。

  python3 src/lifeline_graphs.py            # 要約を表示
  python3 src/lifeline_graphs.py --write    # docs/lifeline/graphs/v64_*.png・docs/lifeline/v64_*.csv・docs/lifeline_graphs_v64.md を生成
  python3 src/lifeline_graphs.py --write --tag v66   # v6.6: docs/lifeline/v66_*.csv（src/lifeline_v66.py が生成）を読み graphs/v66_*.png・v66_use_cost.csv・v66_asset_path.csv を生成
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "finance"))
sys.path.insert(0, str(ROOT / "src"))

# ---- 定数 ------------------------------------------------------------------------------------------------------
INK, MUTED, GRID, AXIS, WHITE = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"
C_ELEC, C_WATER, C_COMM = "#257de0", "#00b894", "#f47230"
UTILITY_COLOR = {"電力": C_ELEC, "上下水": C_WATER, "通信": C_COMM}
SOURCE_NOTE = "出典: docs/lifeline/v61_*.csv（src/lifeline_sim.py v6.3、標準 S）。【仮定】単価 35 円/kWh ほか"

# lifeline_sim.ITEM_NAMES と同じ文字列（lifeline_sim は import しない）
ITEM_NAMES = dict(heat="暖房", cool="冷房・除湿", hum="加湿", vent="換気", hot_water="給湯（HP）", light="照明", appliance="家電・調理",
                  gym="ジム", theater="シアター", network="ネットワーク", standby="防犯・待機・排水ポンプ")
ITEM_KEYS = list(ITEM_NAMES)
USE_ROWS = ITEM_KEYS + ["water", "sewer", "comm"]
OTHER_NAMES = dict(water="上水", sewer="下水", comm="通信（光回線＋SIM）")
OTHER_UTILITY = dict(water="上下水", sewer="上下水", comm="通信")

# lifeline_sim.SCENARIOS の label
SCENARIO_LABELS = {
    "S": "標準", "E": "省エネ", "G": "来客（月 4 日の休日に 2 名追加）", "H": "猛暑（6〜9 月 +2.0℃）", "W": "厳冬（12〜2 月 −2.5℃）",
    "X": "高負荷の重ね合わせ（G＋H＋W）", "V": "参考: 将来 EV 5kWh/日（10〜15 時）", "B": "参考: 蓄電池 寿命末期（band 9.24kWh）",
    "N": "内部発熱 常時 2 名のみ（Q4 の文字どおりの解釈）", "O": "任意: 外部水栓・散水栓を使う（洗車 月 2 回・散水 5〜9 月・外構清掃 年 4 回）",
}

GROUPS = [  # 図 2 の 7 グループ（固定順・下から）
    ("暖房・加湿", ("heat", "hum"), "#257de0"),
    ("冷房・除湿", ("cool",), "#f47230"),
    ("換気", ("vent",), "#00b894"),
    ("給湯（HP）", ("hot_water",), "#f2a600"),
    ("照明・家電・調理", ("light", "appliance"), "#ee7fac"),
    ("ジム・シアター", ("gym", "theater"), "#008a17"),
    ("ネットワーク・防犯待機", ("network", "standby"), "#6a4ce2"),
]
SPEND_COLS = [  # 図 6 の 7 区分
    ("lifeline", "ライフライン（D0 内）", "#257de0"),
    ("d0_rest", "D0 の残り", "#f47230"),
    ("kokuho", "国保・年金", "#00b894"),
    ("tax", "固都税", "#f2a600"),
    ("repair", "修繕・蓄電池交換積立", "#ee7fac"),
    ("insurance", "保険", "#008a17"),
    ("utility", "光熱 UTILITY（finance 計上・電力の一部重複の可能性）", "#6a4ce2"),
]

FIG_FILES = ["v64_1_use_annual_cost.png", "v64_2_monthly_kwh_by_use.png", "v64_3_monthly_lifeline_cost.png",
             "v64_4_water_by_use.png", "v64_5_living_cost_D0.png", "v64_6_asset_30_50y.png"]


# v6.6: 版の設定（v64 の出力はバイト不変。v66 は src/lifeline_v66.py の生成物を読み、標準は S66）
V66_LABELS = {"S66": "標準（v6.6 ルール運用）", "P66": "参考: 常時稼働", "AL66": "参考: AI 低", "AM66": "参考: AI 中", "AH66": "参考: AI 高"}
TAGS = {
    "v64": dict(src="v61", std="S", figs=FIG_FILES, use_cost="v64_use_cost.csv", asset_path="v64_asset_path.csv", md="lifeline_graphs_v64.md",
                labels=SCENARIO_LABELS, source_note=SOURCE_NOTE, comm_name=OTHER_NAMES["comm"]),
    "v66": dict(src="v66", std="S66", figs=[n.replace("v64_", "v66_") for n in FIG_FILES], use_cost="v66_use_cost.csv", asset_path="v66_asset_path.csv", md=None,
                labels=V66_LABELS,
                source_note="出典: docs/lifeline/v66_*.csv（src/lifeline_v66.py v6.6、標準 S66＝ルール運用 AR・AP 14 台）。【仮定】単価 35 円/kWh ほか",
                comm_name="通信（光回線）"),
}
_CONF = dict(TAGS["v64"])        # 現在の版の設定（compute・write_outputs が切り替える）


def set_tag(tag: str) -> dict:
    _CONF.clear()
    _CONF.update(TAGS[tag])
    return _CONF


# ---- フォント・スタイル ----------------------------------------------------------------------------------------------
def setup_font() -> str:
    cands = ["/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf", "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
             "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"]
    path = next((p for p in cands if Path(p).exists()), None)
    if path is None:
        import re
        pat = re.compile("Noto Sans CJK|IPA|Gothic", re.I)
        path = next((p for p in font_manager.findSystemFonts() if pat.search(Path(p).name)), None)
    if path is None:
        raise RuntimeError("日本語フォントが見つかりません")
    font_manager.fontManager.addfont(path)
    name = font_manager.FontProperties(fname=path).get_name()
    plt.rcParams.update({
        "font.family": [name], "axes.unicode_minus": False, "figure.dpi": 100, "savefig.dpi": 200, "font.size": 11,
        "axes.titlesize": 14, "axes.labelsize": 11, "xtick.labelsize": 10, "ytick.labelsize": 10, "legend.fontsize": 10,
        "legend.frameon": False, "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
        "axes.edgecolor": AXIS, "axes.facecolor": WHITE, "figure.facecolor": WHITE,
    })
    return name


def _style(ax, grid="y"):
    ax.set_facecolor(WHITE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.set_axisbelow(True)
    if grid:
        ax.grid(axis=grid, color=GRID, linewidth=0.6)
    ax.tick_params(length=0)


def _wrap(s: str, n: int) -> str:
    out, cur = [], ""
    for ch in s:
        cur += ch
        if len(cur) >= n and ch in "。、）／ ":
            out.append(cur.strip())
            cur = ""
    if cur.strip():
        out.append(cur.strip())
    return "\n".join(out)


def _frame(fig: Figure, title: str, sub: str, legend_in: float = 0.0, note: str | None = None, wrap: int = 62, bottom_in: float = 0.95):
    """タイトル（左揃え 14pt）＋副題（10pt 灰）＋出典注記。axes の top/bottom を調整する。"""
    h = fig.get_figheight()
    sub = _wrap(sub, wrap)
    nlines = sub.count("\n") + 1
    fig.text(0.015, 1 - 0.12 / h, title, fontsize=14, color=INK, ha="left", va="top")
    fig.text(0.015, 1 - 0.50 / h, sub, fontsize=10, color=MUTED, ha="left", va="top", linespacing=1.4)
    top_in = 0.50 + 0.22 * nlines + 0.15 + legend_in
    foot = _wrap(note, 74) if note else ""
    nf = foot.count("\n") + 1 if foot else 0
    fig.text(0.015, 0.12 / h, _CONF["source_note"] if not foot else _CONF["source_note"] + "\n" + foot, fontsize=9, color=MUTED, ha="left", va="bottom", linespacing=1.4)
    bot = bottom_in + 0.18 * nf
    return 1 - top_in / h, bot / h


def _yen_man(v):
    return f"{v / 1e4:.1f} 万円"


# ---- 入力 ------------------------------------------------------------------------------------------------------
def _read(path: Path) -> list:
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        d = {}
        for k, v in r.items():
            try:
                d[k] = float(v)
            except (TypeError, ValueError):
                d[k] = v
        out.append(d)
    return out


def load_inputs(root=None, tag="v64") -> dict:
    root = Path(root) if root else ROOT
    src = TAGS[tag]["src"]
    base = root / "docs" / "lifeline"
    monthly = _read(base / f"{src}_monthly.csv")
    scen = {r["scenario"]: r for r in _read(base / f"{src}_scenarios.csv")}
    water = _read(base / f"{src}_water.csv")
    return dict(monthly=monthly, scenarios=scen, water=water, root=root)


def use_costs(inp) -> list:
    mon = inp["monthly"]
    kwh = {k: sum(m[k] for m in mon) for k in ITEM_KEYS}
    yen = {k: 0.0 for k in ITEM_KEYS}
    for m in mon:
        tot = sum(m[k] for k in ITEM_KEYS)
        for k in ITEM_KEYS:
            yen[k] += m["elec_yen"] * m[k] / tot
    std = _CONF["std"]
    m3 = inp["scenarios"][std]["water_m3"]
    yen["water"] = sum(m["water_yen"] for m in mon)
    yen["sewer"] = sum(m["sewer_yen"] for m in mon)
    yen["comm"] = sum(m["comm_yen"] for m in mon)
    total = inp["scenarios"][std]["total_yen"]
    d0 = _d0_yen()
    rows = []
    for k in USE_ROWS:
        rows.append(dict(key=k, name=ITEM_NAMES.get(k) or (_CONF["comm_name"] if k == "comm" else OTHER_NAMES[k]), utility="電力" if k in ITEM_NAMES else OTHER_UTILITY[k],
                         kwh_year=kwh.get(k, ""), m3_year=m3 if k in ("water", "sewer") else "", yen_year=yen[k],
                         man_year=yen[k] / 1e4, share_of_lifeline=yen[k] / total, share_of_d0=yen[k] / d0))
    return rows


def monthly_groups(inp) -> dict:
    mon = inp["monthly"]
    g = {name: [sum(m[k] for k in keys) for m in mon] for name, keys, _ in GROUPS}
    S = inp["scenarios"][_CONF["std"]]
    return dict(groups=g, annual=S["demand_kwh"], annual_grid=S["grid_kwh"], demand=[m["demand_kwh"] for m in mon], grid=[m["grid_kwh"] for m in mon],
                pv_self=[m["self_kwh"] for m in mon])


def _d0_yen() -> float:
    import land_option as L
    return L.D0 * 1e4


def living_cost(inp) -> dict:
    mon, S = inp["monthly"], inp["scenarios"][_CONF["std"]]
    elec = sum(m["elec_yen"] for m in mon)
    ws = sum(m["water_yen"] + m["sewer_yen"] for m in mon)
    comm = sum(m["comm_yen"] for m in mon)
    d0 = _d0_yen()
    total = S["total_yen"]
    rest = d0 - total
    scen = []
    for k, r in inp["scenarios"].items():
        scen.append(dict(id=k, label=_CONF["labels"][k], total_yen=r["total_yen"], per13_yen=r["per13_yen"],
                         per13_calc=(d0 - r["total_yen"]) / 13))
    return dict(d0_yen=d0, elec_yen=elec, water_sewer_yen=ws, comm_yen=comm, total_yen=total, rest_yen=rest, per13_yen=S["per13_yen"],
                per13_calc=rest / 13, scenarios=scen, share=total / d0)


def finance_inputs(tag="v64") -> dict:
    import land_option as L
    t = L.totals("中", "中", "S0")
    ap = t["ap"]
    mc = {}
    with open(ROOT / "finance" / "land_option_results.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if (r["グリッド"], r["敷地"], r["建物ケース"], r["地価ケース"], r["構成"]) == ("LAND", "S0", "中", "中", "推奨・R3"):
                mc[float(r["μ"])] = dict(median=float(r["終価中央値"]), p10=float(r["終価10%点"]), dep50=float(r["枯渇50年"]),
                                        dep30=float(r["枯渇30年"]))
    conf = TAGS[tag]
    S = next(r for r in _read(ROOT / "docs" / "lifeline" / f"{conf['src']}_scenarios.csv") if r["scenario"] == conf["std"])
    return dict(D0=float(L.D0), KOKUHO=float(L.KOKUHO), W0=float(t["W0"]), total_need=float(t["総所要額"]),
                ap=dict(tax=[float(x) for x in ap["tax"]], repair=float(ap["repair"]), insurance=float(ap["insurance"]),
                        utility=float(ap["utility"])), mc=mc, lifeline_man=S["total_yen"] / 1e4)


def _spend_rows(fin, years=50) -> list:
    life = fin["lifeline_man"]
    rows = []
    for t in range(years):
        d = dict(lifeline=life, d0_rest=fin["D0"] - life, kokuho=fin["KOKUHO"], tax=fin["ap"]["tax"][t], repair=fin["ap"]["repair"],
                 insurance=fin["ap"]["insurance"], utility=fin["ap"]["utility"])
        d["spend"] = sum(d.values())
        rows.append(d)
    return rows


def _balance(fin, r, years=50) -> list:
    sp = _spend_rows(fin, years)
    w = [fin["W0"]]
    for t in range(years):
        w.append(max(0.0, (w[-1] - sp[t]["spend"]) * (1 + r)))
    return w


def solve_rate(fin, target_w50) -> float:
    lo, hi = -0.05, 0.10
    for _ in range(60):
        mid = (lo + hi) / 2
        if _balance(fin, mid)[-1] < target_w50:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def asset_path(fin, years=50) -> list:
    if "r_med" not in fin:
        fin = dict(fin, r_med=solve_rate(fin, fin["mc"][4.0]["median"]), r_p10=solve_rate(fin, fin["mc"][4.0]["p10"]))
    sp = _spend_rows(fin, years)
    w0, wm, wp = _balance(fin, 0.0, years), _balance(fin, fin["r_med"], years), _balance(fin, fin["r_p10"], years)
    rows, cum = [], 0.0
    for t in range(years + 1):
        row = dict(year=t)
        if t < years:
            row.update({k: sp[t][k] for k in ("lifeline", "d0_rest", "kokuho", "tax", "repair", "insurance", "utility", "spend")})
        else:
            row.update({k: "" for k in ("lifeline", "d0_rest", "kokuho", "tax", "repair", "insurance", "utility", "spend")})
        row.update(cum_spend=cum, w_r0=w0[t], w_rmed=wm[t], w_rp10=wp[t])
        rows.append(row)
        if t < years:
            cum += sp[t]["spend"]
    return rows


# ---- 図 ------------------------------------------------------------------------------------------------------------
def _fig(w, h):
    fig = Figure(figsize=(w, h), facecolor=WHITE)
    return fig


def _legend_top(ax, handles, labels, ncol):
    ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(0, 1.02), ncol=ncol, columnspacing=1.6, handlelength=1.2, handletextpad=0.5,
              labelcolor=INK)


def _patches(colors):
    from matplotlib.patches import Patch
    return [Patch(facecolor=c, edgecolor=WHITE) for c in colors]


def fig_use_annual_cost(rows, living) -> Figure:
    fig = _fig(10, 7.5)
    rs = sorted(rows, key=lambda r: -r["yen_year"])
    top, bot = _frame(fig, "使用用途別の年間費用", f"標準 {_CONF['std']}・年計 {living['total_yen'] / 1e4:.1f} 万円（電力 {living['elec_yen'] / 1e4:.1f}／上水 "
                      f"{next(r for r in rows if r['key'] == 'water')['man_year']:.1f}／下水 {next(r for r in rows if r['key'] == 'sewer')['man_year']:.1f}"
                      f"／通信 {living['comm_yen'] / 1e4:.1f}）。電力は月ごとに電気代を用途の kWh 比で按分（基本料金込み・PV 自家消費の効果も比例配分）",
                      legend_in=0.3)
    ax = fig.add_axes([0.2, bot, 0.62, top - bot])
    _style(ax, "x")
    ys = np.arange(len(rs))
    ax.barh(ys, [r["man_year"] for r in rs], color=[UTILITY_COLOR[r["utility"]] for r in rs], edgecolor=WHITE, linewidth=1.2, height=0.78)
    ax.set_yticks(ys, [r["name"] for r in rs])
    ax.invert_yaxis()
    ax.set_xlim(0, max(r["man_year"] for r in rs) * 1.42)
    for y, r in zip(ys, rs):
        q = f"{r['kwh_year']:,.0f} kWh" if r["utility"] == "電力" else (f"{r['m3_year']:,.1f} m³" if r["key"] != "comm" else "固定")
        ax.text(r["man_year"] + 0.1, y, f"{r['man_year']:.1f} 万円（{q}）", va="center", ha="left", fontsize=10, color=INK)
    ax.set_xlabel("年間費用（万円）")
    _legend_top(ax, _patches([C_ELEC, C_WATER, C_COMM]), ["電力", "上下水", "通信"], 3)
    fig.subplots_adjust()
    return fig


def fig_monthly_kwh(mg) -> Figure:
    fig = _fig(10, 6)
    dem, grid = mg["demand"], mg["grid"]
    ann, ag = mg["annual"], mg["annual_grid"]
    ap_ = ann - ag
    top, bot = _frame(fig, "月別の電力需要（用途 7 グループ）",
                      f"年 {ann:,.0f} kWh（買電 {ag:,.0f}・PV 自家消費 {ap_:,.0f}）。冬は暖房・加湿、通年でネットワークが大きい", legend_in=0.55)
    ax = fig.add_axes([0.09, bot, 0.88, top - bot])
    _style(ax)
    x = np.arange(1, 13)
    base = np.zeros(12)
    for name, _, c in GROUPS:
        v = np.array(mg["groups"][name])
        ax.bar(x, v, bottom=base, color=c, edgecolor=WHITE, linewidth=1.2, width=0.72)
        base += v
    ax.plot(x, grid, color=INK, linewidth=2.0, marker="o", markersize=7, markerfacecolor=INK, markeredgecolor=WHITE, markeredgewidth=1.0, zorder=5)
    for xi, d in zip(x, base):
        ax.text(xi, d + 25, f"{d:,.0f}", ha="center", va="bottom", fontsize=9.5, color=INK)
    ax.set_xticks(x, [f"{m}月" for m in x])
    ax.set_ylim(0, max(base) * 1.1)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.set_ylabel("kWh/月")
    from matplotlib.lines import Line2D
    hs = _patches([c for *_, c in GROUPS]) + [Line2D([0], [0], color=INK, linewidth=2.0, marker="o", markersize=7)]
    _legend_top(ax, hs, [g[0] for g in GROUPS] + ["買電 grid_kwh"], 4)
    return fig


def fig_monthly_cost(inp, living) -> Figure:
    fig = _fig(10, 5.5)
    mon = inp["monthly"]
    e = np.array([m["elec_yen"] for m in mon])
    w = np.array([m["water_yen"] + m["sewer_yen"] for m in mon])
    c = np.array([m["comm_yen"] for m in mon])
    tot = e + w + c
    avg = living["total_yen"] / 12
    top, bot = _frame(fig, "月別のライフライン費用", f"年計 {living['total_yen']:,.0f} 円＝D0 {living['d0_yen'] / 1e4:.0f} 万円の {living['share'] * 100:.1f}%。"
                      f"冬（1・12 月）は電力が 6 万円超", legend_in=0.3)
    ax = fig.add_axes([0.08, bot, 0.78, top - bot])
    _style(ax)
    x = np.arange(1, 13)
    b = np.zeros(12)
    for v, col in ((e, C_ELEC), (w, C_WATER), (c, C_COMM)):
        ax.bar(x, v, bottom=b, color=col, edgecolor=WHITE, linewidth=1.2, width=0.72)
        b += v
    for xi, t in zip(x, tot):
        ax.text(xi, t + 1200, f"{t / 1e4:.1f} 万円", ha="center", va="bottom", fontsize=9.5, color=INK,
                bbox=dict(facecolor=WHITE, edgecolor="none", pad=1.0), zorder=4)
    ax.axhline(avg, color=MUTED, linewidth=1.0, linestyle="--", zorder=1)
    ax.text(1.01, avg, f"月平均 {avg / 1e4:.1f} 万円", transform=ax.get_yaxis_transform(), ha="left", va="center", fontsize=10, color=INK)
    ax.set_xticks(x, [f"{m}月" for m in x])
    ax.set_ylim(0, max(tot) * 1.13)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1e4:.0f}"))
    ax.set_ylabel("万円/月")
    _legend_top(ax, _patches([C_ELEC, C_WATER, C_COMM]), ["電力", "上下水", "通信"], 3)
    return fig


def water_split(inp) -> list:
    rows = []
    for r in inp["water"]:
        hot = r["m3_year"] * r["hot_share"]
        rows.append(dict(use=r["use"], total=r["m3_year"], hot=hot, cold=r["m3_year"] - hot))
    return sorted(rows, key=lambda r: -r["total"])


def fig_water(inp) -> Figure:
    fig = _fig(10, 6)
    rs = water_split(inp)
    tot = sum(r["total"] for r in rs)
    top, bot = _frame(fig, "用途別の上水量", f"年 {tot:.1f} m³（下水も同量で課金）。湯はヒートポンプ給湯（電力側は図 1 の給湯）", legend_in=0.3, wrap=58)
    ax = fig.add_axes([0.36, bot, 0.5, top - bot])
    _style(ax, "x")
    ys = np.arange(len(rs))
    ax.barh(ys, [r["cold"] for r in rs], color=C_WATER, edgecolor=WHITE, linewidth=1.2, height=0.75)
    ax.barh(ys, [r["hot"] for r in rs], left=[r["cold"] for r in rs], color=C_COMM, edgecolor=WHITE, linewidth=1.2, height=0.75)
    ax.set_yticks(ys, [r["use"].replace("（無給水デシカント・上水 0）", "") for r in rs])
    ax.invert_yaxis()
    mx = max(r["total"] for r in rs)
    ax.set_xlim(0, mx * 1.3)
    for y, r in zip(ys, rs):
        lab = "0（無給水デシカント）" if r["total"] == 0 else f"{r['total']:.1f}"
        ax.text(r["total"] + mx * 0.01, y, lab, va="center", ha="left", fontsize=10, color=INK)
    ax.set_xlabel("年間上水量（m³）")
    _legend_top(ax, _patches([C_WATER, C_COMM]), ["水", "湯"], 2)
    return fig


def fig_living_cost(living) -> Figure:
    fig = _fig(10, 7.5)
    top, bot = _frame(fig, "生活費 D0 の内訳と (D0−ライフライン)÷13", "ライフライン（電力・上下水・通信）は D0 に包含。消耗品は別扱い", legend_in=0.3)
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 1.6], left=0.2, right=0.97, top=top, bottom=bot, hspace=0.28)
    d0 = living["d0_yen"] / 1e4
    parts = [("電力", living["elec_yen"] / 1e4, C_ELEC), ("上下水", living["water_sewer_yen"] / 1e4, C_WATER),
             ("通信", living["comm_yen"] / 1e4, C_COMM), ("D0 の残り", living["rest_yen"] / 1e4, AXIS)]
    ax = fig.add_subplot(gs[0])
    _style(ax, None)
    ax.spines["left"].set_visible(False)
    left = 0.0
    for name, v, col in parts:
        ax.barh([0], [v], left=left, color=col, edgecolor=WHITE, linewidth=1.2, height=0.8)
        left += v
    sh = lambda v: f"{v:.2f} 万円（{v / d0 * 100:.1f}%）"
    el, ws, cm, rs = (p[1] for p in parts)
    ax.text(el / 2, 0, f"電力 {el:.2f}\n{el / d0 * 100:.1f}%", ha="center", va="center", fontsize=8.5, color=INK, linespacing=1.3)
    ax.annotate(f"上下水 {sh(ws)}", xy=(el + ws / 2, -0.4), xytext=(el + ws / 2 - 4, -1.0), ha="left", va="center", fontsize=9.5, color=INK,
                arrowprops=dict(arrowstyle="-", color=MUTED, linewidth=0.8))
    ax.annotate(f"通信 {sh(cm)}", xy=(el + ws + cm / 2, 0.4), xytext=(el + ws + cm / 2 + 2, 0.95), ha="left", va="center", fontsize=9.5, color=INK,
                arrowprops=dict(arrowstyle="-", color=MUTED, linewidth=0.8))
    ax.text(el + ws + cm + rs / 2, 0.08, f"D0 の残り {sh(rs)}", ha="center", va="center", fontsize=10, color=INK)
    ax.text(0, -1.85, f"({d0:.0f} 万円 − {living['total_yen'] / 1e4:.2f} 万円) ÷ 13 ＝ {living['per13_yen']:,.0f} 円/月相当\n（12 か月＋1 か月のバッファ）",
            ha="left", va="center", fontsize=10, color=INK, linespacing=1.4)
    ax.set_xlim(0, d0)
    ax.set_ylim(-2.4, 1.35)
    ax.set_yticks([])
    ax.set_xlabel("D0＝360 万円/年（万円）")
    ax.set_title("D0 に占めるライフライン", loc="left", fontsize=11, color=INK)
    ax2 = fig.add_subplot(gs[1])
    _style(ax2, "x")
    sc = living["scenarios"]
    ys = np.arange(len(sc))
    xs = [s["total_yen"] / 1e4 for s in sc]
    ax2.plot(xs, ys, linestyle="none", marker="o", markersize=8, markerfacecolor=C_ELEC, markeredgecolor=WHITE, markeredgewidth=1.2)
    ax2.axvline(xs[0], color=MUTED, linestyle="--", linewidth=1.0, zorder=1)
    ax2.set_yticks(ys, [f"{s['id']} " + s["label"].split("（")[0] for s in sc])
    ax2.invert_yaxis()
    ax2.set_xlim(40, max(xs) + 34)
    for x, y, s in zip(xs, ys, sc):
        ax2.text(x + 0.9, y, f"{x:.1f} 万円 → {s['per13_yen']:,.0f} 円/月", va="center", ha="left", fontsize=9.5, color=INK,
                 bbox=dict(facecolor=WHITE, edgecolor="none", pad=0.8), zorder=4)
    ax2.set_xlabel(f"ライフライン年額（万円）　破線は標準 {_CONF['std']}")
    ax2.set_title("シナリオ別のライフライン年額と (D0−年額)÷13", loc="left", fontsize=11, color=INK)
    return fig


def fig_asset(fin, path, r_med, r_p10) -> Figure:
    fig = _fig(10, 9)
    note = ("線は決定論（毎年初に支出 S_t を引き、残りに一定の実質利回り）。r は既存 MC（finance/land_option_results.csv、N=100,000、推奨・R3）の"
            "50 年終価に一致するよう逆算した参考値で、MC の経路そのものではない。枯渇確率（μ4% 推奨・R3）: 30 年 "
            f"{fin['mc'][4.0]['dep30']:.1f}%・50 年 {fin['mc'][4.0]['dep50']:.2f}%。支出は finance の前提（D0 360＋国保・年金 130＋固都税＋修繕・蓄電池交換＋保険"
            "＋UTILITY 11.8）")
    top, bot = _frame(fig, "資産計画への位置づけ（30 年の累積支出と 50 年の元本）", "S0・建物 中×土地 中・実質値。支出は finance の前提どおり（ライフラインは D0 に包含）",
                      legend_in=0.3, note=note, wrap=60, bottom_in=1.35)
    gs = fig.add_gridspec(2, 1, left=0.09, right=0.67, top=top, bottom=bot, hspace=0.32)
    ax = fig.add_subplot(gs[0])
    _style(ax)
    yrs = np.arange(0, 31)
    cum_cols = []
    for key, _, _ in SPEND_COLS:
        arr = np.array([0.0] + [path[t][key] for t in range(30)])
        cum_cols.append(np.cumsum(arr) / 1.0)
    ax.stackplot(yrs, *cum_cols, colors=[c for *_, c in SPEND_COLS], edgecolor=WHITE, linewidth=1.0)
    total30 = sum(c[-1] for c in cum_cols)
    ax.set_xlim(0, 30)
    ax.set_ylim(0, total30 * 1.08)
    ax.set_title("30 年の累積支出（実質・万円、決定論）", loc="left", fontsize=11, color=INK)
    ax.text(30.4, total30, f"30 年計 {total30:,.0f} 万円", ha="left", va="center", fontsize=10, color=INK, clip_on=False)
    life30 = cum_cols[0][-1]
    ax.text(30.4, life30 / 2, f"ライフライン 30 年 {life30:,.0f} 万円", ha="left", va="center", fontsize=10, color=INK, clip_on=False)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.set_xlabel("経過年")
    ax.set_ylabel("万円")
    from matplotlib.patches import Patch
    ax.legend([Patch(facecolor=c, edgecolor=WHITE) for *_, c in SPEND_COLS][::-1], [n for _, n, _ in SPEND_COLS][::-1], loc="upper left",
              bbox_to_anchor=(1.28, 1.0), fontsize=9, labelcolor=INK)
    # 下段
    ax2 = fig.add_subplot(gs[1])
    _style(ax2)
    yr = np.arange(0, 51)
    w0 = np.array([r["w_r0"] for r in path]) / 1e4
    wm = np.array([r["w_rmed"] for r in path]) / 1e4
    wp = np.array([r["w_rp10"] for r in path]) / 1e4
    ax2.fill_between(yr, wp, wm, color=C_ELEC, alpha=0.12, linewidth=0)
    ax2.plot(yr, w0, color=INK, linewidth=2.0)
    ax2.plot(yr, wm, color=C_ELEC, linewidth=2.0)
    ax2.plot(yr, wp, color=C_ELEC, linewidth=2.0, linestyle="--")
    ax2.axvline(30, color=AXIS, linestyle="--", linewidth=1.0, zorder=1)
    ymax = max(wm.max(), fin["mc"][5.0]["median"] / 1e4) * 1.08
    ax2.text(30.3, ymax * 0.97, "30 年", fontsize=9.5, color=MUTED, ha="left", va="top")
    ax2.set_xlim(0, 50)
    ax2.set_ylim(0, ymax)
    mc = fin["mc"]
    ax2.plot([50], [mc[4.0]["median"] / 1e4], marker="o", markersize=8, color=C_ELEC, markeredgecolor=WHITE, markeredgewidth=1.5, zorder=6, clip_on=False)
    ax2.plot([50], [mc[4.0]["p10"] / 1e4], marker="o", markersize=8, color=C_ELEC, markeredgecolor=WHITE, markeredgewidth=1.5, zorder=6, clip_on=False)
    for mu in (3.0, 5.0):
        ax2.plot([50], [mc[mu]["median"] / 1e4], marker="o", markersize=5, color=MUTED, markeredgecolor=WHITE, markeredgewidth=1.0, zorder=6, clip_on=False)
        ax2.annotate(f"MC μ{mu:.0f}% 中央値 {mc[mu]['median'] / 1e4:.2f} 億", xy=(50, mc[mu]["median"] / 1e4), xytext=(8, 0), textcoords="offset points",
                     ha="left", va="center", fontsize=9, color=INK, annotation_clip=False)
    ann = lambda txt, y, dx, dy, ha, fs=9.5: ax2.annotate(txt, xy=(50, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                                                          fontsize=fs, color=INK, annotation_clip=False)
    ann(f"r={r_med * 100:.2f}% 一定（MC 中央値に一致）", wm[-1], 8, 0, "left")
    ann(f"r={r_p10 * 100:.2f}% 一定（MC 10%点に一致）", wp[-1], 8, -9, "left")
    ann(f"運用なし {w0[-1] / 1:.2f} 億", w0[-1], 8, 9, "left")
    ann(f"MC 中央値 {mc[4.0]['median'] / 1e4:.2f} 億", mc[4.0]["median"] / 1e4, -8, 12, "right")
    ann(f"MC 10%点 {mc[4.0]['p10'] / 1e4:.2f} 億", mc[4.0]["p10"] / 1e4, -8, -14, "right")
    ax2.set_title(f"元本の推移（10 億 − 総所要額 {fin['total_need']:,.0f} − 手元 3,000 ＝ W0 {fin['W0']:,.0f} 万円）", loc="left", fontsize=11, color=INK)
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}"))
    ax2.set_yticks([0, 5, 10, 15][: int(ymax // 5) + 1])
    ax2.set_ylabel("億円")
    ax2.set_xlabel("経過年")
    return fig


# ---- md ------------------------------------------------------------------------------------------------------------
def _num(x, nd=0):
    return f"{x:,.{nd}f}"


def build_md(inp, rows, living, fin, path, r_med, r_p10) -> str:
    L = []
    a = L.append
    a("# ライフラインの使用用途別グラフと資産計画への位置づけ（v6.4）\n")
    a("`python3 src/lifeline_graphs.py --write` で生成（手書きなし）。数値は docs/lifeline/v61_*.csv・v64_*.csv と finance の既存結果から。\n")
    a("## 1. 使用用途別の年間費用\n")
    a("![図1 使用用途別の年間費用](lifeline/graphs/v64_1_use_annual_cost.png)\n")
    a("| 用途 | kWh/年 | m³/年 | 円/年 | ライフライン比 | D0 比 |\n|---|---:|---:|---:|---:|---:|")
    for r in rows:
        a(f"| {r['name']} | {_num(r['kwh_year'], 1) if r['kwh_year'] != '' else ''} | {_num(r['m3_year'], 2) if r['m3_year'] != '' else ''} | "
          f"{_num(r['yen_year'])} | {r['share_of_lifeline'] * 100:.1f}% | {r['share_of_d0'] * 100:.2f}% |")
    a(f"| 合計 | | | {_num(sum(r['yen_year'] for r in rows))} | 100.0% | {sum(r['share_of_d0'] for r in rows) * 100:.2f}% |\n")
    a(f"標準 S の年額は {_num(living['total_yen'])} 円（v61_scenarios.csv。用途別の按分は丸めで ±2 円）。\n")
    a("## 2. 月別の電力需要\n")
    a("![図2 月別の電力需要](lifeline/graphs/v64_2_monthly_kwh_by_use.png)\n")
    a("## 3. 月別のライフライン費用\n")
    a("![図3 月別のライフライン費用](lifeline/graphs/v64_3_monthly_lifeline_cost.png)\n")
    a("| 月 | 電力 円 | 上下水 円 | 通信 円 | 計 円 |\n|---|---:|---:|---:|---:|")
    for m in inp["monthly"]:
        e, w, c = m["elec_yen"], m["water_yen"] + m["sewer_yen"], m["comm_yen"]
        a(f"| {int(m['month'])} | {_num(e)} | {_num(w)} | {_num(c)} | {_num(e + w + c)} |")
    a("")
    a("## 4. 用途別の上水量\n")
    a("![図4 用途別の上水量](lifeline/graphs/v64_4_water_by_use.png)\n")
    a("## 5. 生活費 D0 の内訳と (D0−ライフライン)÷13\n")
    a("![図5 生活費 D0 の内訳](lifeline/graphs/v64_5_living_cost_D0.png)\n")
    a(f"標準 S: ({_num(living['d0_yen'])} − {_num(living['total_yen'])}) ÷ 13 ＝ {_num(living['per13_yen'])} 円/月相当（12 か月＋1 か月のバッファ）。\n")
    a("| ID | シナリオ | ライフライン 円/年 | (D−計)÷13 円/月 |\n|---|---|---:|---:|")
    for s in living["scenarios"]:
        a(f"| {s['id']} | {s['label']} | {_num(s['total_yen'])} | {_num(s['per13_yen'])} |")
    a("")
    a("## 6. 資産計画への位置づけ\n")
    a("![図6 資産計画への位置づけ](lifeline/graphs/v64_6_asset_30_50y.png)\n")
    a(f"- 前提: S0・建物 中×土地 中、W0 ＝ {_num(fin['W0'])} 万円（10 億 − 総所要額 {_num(fin['total_need'])} − 手元 3,000）。")
    a(f"- 年支出: D0 {fin['D0']:.0f}（うちライフライン {fin['lifeline_man']:.2f}）＋国保・年金 {fin['KOKUHO']:.0f}＋固都税（0 年目 {fin['ap']['tax'][0]:.2f}、"
      f"9 年目以降 {fin['ap']['tax'][9]:.2f}）＋修繕・蓄電池交換 {fin['ap']['repair']:.2f}＋保険 {fin['ap']['insurance']:.2f}＋UTILITY {fin['ap']['utility']:.1f}（万円/年）。")
    a(f"- 一定実質利回りの逆算: r_med ＝ {r_med * 100:.2f}%（MC μ4% 中央値に一致）、r_p10 ＝ {r_p10 * 100:.2f}%（MC μ4% 10%点に一致）。\n")
    a("| 年 | 累積支出 万円 | 運用なし 万円 | r_med 万円 | r_p10 万円 |\n|---:|---:|---:|---:|---:|")
    for t in (5, 10, 20, 30, 40, 50):
        r = path[t]
        a(f"| {t} | {_num(r['cum_spend'], 1)} | {_num(r['w_r0'], 1)} | {_num(r['w_rmed'], 1)} | {_num(r['w_rp10'], 1)} |")
    a("")
    a("既存 MC（推奨・R3、S0 中×中）:\n")
    a("| μ | 50 年終価 中央値 万円 | 10%点 万円 | 枯渇 30 年 | 枯渇 50 年 |\n|---:|---:|---:|---:|---:|")
    for mu in (3.0, 4.0, 5.0):
        m = fin["mc"][mu]
        a(f"| {mu:.0f}% | {_num(m['median'], 1)} | {_num(m['p10'], 1)} | {m['dep30']:.1f}% | {m['dep50']:.3f}% |")
    a("")
    a("## 7. 前提と限界\n")
    a("- 電力の用途別費用は、月ごとに電気代（基本料金込み・PV 自家消費の効果込み）を用途の kWh 比で按分した値で、用途ごとの限界費用ではない。")
    a("- 図 6 の線は決定論（一定の実質利回り）で、MC（100,000 経路）の経路そのものではない。r は MC の 50 年終価に合わせた参考値。")
    a("- finance は電力を UTILITY 11.8 万円/年として D0 と別に計上している（電力の一部重複の可能性）。図 6 は finance の前提どおりに積み上げた。")
    a("- finance・モンテカルロ・src/lifeline_sim.py・spec.yaml・v61 CSV は変更していない（読むだけ）。")
    a("- 明度差の小さい色（オレンジ・アクア・黄・ピンク）があるため、全図に数値ラベルを付け、本書の表を表ビューとする。\n")
    return "\n".join(L)


# ---- 出力 ----------------------------------------------------------------------------------------------------------
def _write_csv(path: Path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _rd(x, nd):
    return x if x == "" else round(float(x), nd)


def compute(root=None, tag="v64") -> dict:
    set_tag(tag)
    inp = load_inputs(root, tag)
    fin = finance_inputs(tag)
    r_med = solve_rate(fin, fin["mc"][4.0]["median"])
    r_p10 = solve_rate(fin, fin["mc"][4.0]["p10"])
    fin2 = dict(fin, r_med=r_med, r_p10=r_p10)
    return dict(inp=inp, fin=fin, rows=use_costs(inp), mg=monthly_groups(inp), living=living_cost(inp), path=asset_path(fin2), r_med=r_med, r_p10=r_p10)


def write_outputs(root=None, tag="v64") -> dict:
    """root 配下の docs/ に出力。入力は常にリポジトリの CSV・finance（v66 は root に v66 の CSV があればそれ。lifeline_v66 が同じ root に先に書く）。"""
    root = Path(root) if root else ROOT
    conf = set_tag(tag)
    setup_font()
    src_root = root if (root / "docs" / "lifeline" / f"{conf['src']}_monthly.csv").exists() and tag != "v64" else ROOT
    d = compute(src_root, tag)
    gdir = root / "docs" / "lifeline" / "graphs"
    gdir.mkdir(parents=True, exist_ok=True)
    figs = [fig_use_annual_cost(d["rows"], d["living"]), fig_monthly_kwh(d["mg"]), fig_monthly_cost(d["inp"], d["living"]), fig_water(d["inp"]),
            fig_living_cost(d["living"]), fig_asset(d["fin"], d["path"], d["r_med"], d["r_p10"])]
    out = {}
    for name, fig in zip(conf["figs"], figs):
        p = gdir / name
        fig.savefig(p, dpi=200, facecolor=WHITE, bbox_inches="tight", pad_inches=0.15, metadata={"Software": None})
        out[name] = p
    uc = [dict(key=r["key"], name=r["name"], utility=r["utility"], kwh_year=_rd(r["kwh_year"], 1), m3_year=_rd(r["m3_year"], 2),
               yen_year=int(round(r["yen_year"])), man_year=round(r["man_year"], 2), share_of_lifeline=round(r["share_of_lifeline"], 4),
               share_of_d0=round(r["share_of_d0"], 4)) for r in d["rows"]]
    p = root / "docs" / "lifeline" / conf["use_cost"]
    _write_csv(p, ["key", "name", "utility", "kwh_year", "m3_year", "yen_year", "man_year", "share_of_lifeline", "share_of_d0"], uc)
    out["use_cost"] = p
    cols = ["year", "lifeline", "d0_rest", "kokuho", "tax", "repair", "insurance", "utility", "spend", "cum_spend", "w_r0", "w_rmed", "w_rp10"]
    ap = [{k: (r[k] if k == "year" else _rd(r[k], 2)) for k in cols} for r in d["path"]]
    p = root / "docs" / "lifeline" / conf["asset_path"]
    _write_csv(p, cols, ap)
    out["asset_path"] = p
    if conf["md"]:
        p = root / "docs" / conf["md"]
        p.write_text(build_md(d["inp"], d["rows"], d["living"], d["fin"], d["path"], d["r_med"], d["r_p10"]), encoding="utf-8")
        out["md"] = p
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    tag = argv[argv.index("--tag") + 1] if "--tag" in argv else "v64"
    d = compute(None, tag)
    lv = d["living"]
    print(f"ライフライン年額 {lv['total_yen']:,.0f} 円（D0 の {lv['share'] * 100:.1f}%）、(D0−年額)÷13 = {lv['per13_yen']:,.0f} 円/月")
    for r in sorted(d["rows"], key=lambda r: -r["yen_year"])[:3]:
        print(f"  上位: {r['name']} {r['yen_year']:,.0f} 円")
    print(f"r_med = {d['r_med'] * 100:.2f}%、r_p10 = {d['r_p10'] * 100:.2f}%、30 年累計 {d['path'][30]['cum_spend']:,.1f} 万円")
    if "--write" in argv:
        for k, p in write_outputs(None, tag).items():
            print("wrote", p.relative_to(ROOT))


if __name__ == "__main__":
    main()
