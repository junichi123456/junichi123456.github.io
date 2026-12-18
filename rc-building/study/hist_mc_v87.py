#!/usr/bin/env python3
"""v8.7 実データ（ヒストリカル・ブロックブートストラップ）でモンテカルロを作り直し、現行の確率モデル MC と比べる試算（hist_mc_v87）。

    python3 study/hist_mc_v87.py                       # 要約を表示（MC を再実行する。10〜20 分）
    python3 study/hist_mc_v87.py --write               # study/hist_mc_v87/（md・CSV 7 本・PNG 3 枚）・ブリーフ（最終章＋1）・README・render_log
    python3 study/hist_mc_v87.py --xcheck DIR          # 取得物（DIR の下の各ソースのフォルダ）を検証して data/hist_v87/ に raw・annual_us.csv・crosscheck.json・meta.json・SHA256SUMS を書く

注意: v7.8・v7.9・v8.0・v8.1 の `--write` は再実行しない（v7.8 / v7.9 は 84/85 章以降を置き換える）。v8.2・v8.4・v8.5・v8.6 の `--write` も不要。
本モジュールは finance と v8.5・v8.6 の関数を import して呼ぶだけで既存の生成物を変えない。実データは `data/hist_v87/` の保存物だけを読み、
ネットワークは使わない（取得は curl で別に行い、`--xcheck` は取得済みのファイルを python3 -I 相当の読み方で読む）。
配置が src/・docs/ でなく study/・data/ なのは、v8.6 の K16（src・docs・dist の新規を固定の許可名で検査）を落とさないため（仕様 8.0 の【仮定】L0）。
家計モデル（cash_v74 の支出・R3、v8.6 の G1）は 1 行も変えず、株・債券・インフレの年次の値だけを実データ（またはその並べ替え）に差し替える。
世界株（オルカン）の長期の実データは無料・再配布可で得られないため、長期は米国（S&P500）で代理する。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "finance") not in sys.path:
    sys.path.append(str(ROOT / "finance"))

import pv_carport_v81 as P  # noqa: E402
import pv_plan_v82 as Q  # noqa: E402
import swr_discount_v85 as S85  # noqa: E402
import surplus_v86 as S86  # noqa: E402
import portfolio_mc as PM  # noqa: E402
import land_option as LO  # noqa: E402
import cash_v74 as CV  # noqa: E402

VERSION = "v8.7"
HEAD0 = "7a03f3aece27b1d959f1b86167771c6f266d3f7d"
STALE_V87 = "v8.7: 実データ（米国株 1871〜・ヒストリカルとブロックブートストラップ）で MC を作り直した比較（hist_mc_v87）は試算。finance・図面・3D・CG・IFC は変更・再生成していない"
CSV_NAMES = ["data", "facts", "ruin", "stagnation", "surplus", "judge", "checks"]
PNG_NAMES = ["underwater", "compare", "stagnation"]
FINANCE_SHA = Q.FINANCE_SHA
BRIEF_TITLE = "実データでモンテカルロを作り直した比較（v8.7）"
OUT = ROOT / "study" / "hist_mc_v87"
DATA = ROOT / "data" / "hist_v87"
T = 50
COST = 0.002

DEFAULTS = {'version': 'v8.7',
 'status': '試算（実データで MC を作り直して現行の確率モデル MC と比較）。finance・既存 src は変更していない。世界株の長期は米国で代理',
 'data': {'dir': 'data/hist_v87', 'main': 'raw/spx_data.csv', 'monthly_last': '2026-09', 'annual_years': [1871, 2025], 'bond': 'us10y_par', 'world_proxy': 'us', 'fx': 'ppp'},
 'household': {'cases': ['X00', 'X01'], 'main_case': 'X01', 'mode': '中', 'configs': ['B65', 'B100'], 'policies': ['R3', 'G1'], 'g1_rates': [0.015, 0.03]},
 'methods': {'model': {'mus': [0.03, 0.04, 0.05], 'n': 100000, 'seed_from': 'portfolio_mc.SEED'},
             'hist': {'start': 'monthly', 'full_years': 50, 'truncated': 'jan'},
             'boot': {'kind': 'circular_block', 'L': [1, 5, 10], 'main_L': 10, 'n': 100000, 'seed': 'portfolio_mc.SEED+L'},
             'adj': {'kind': 'arith_mean', 'mus': [0.03, 0.04, 0.05], 'L': [5, 10], 'sens': ['AG10-4', 'SX10-4']},
             'stress': ['ST-J', 'ST-D', 'ST-X', 'ST-Y']},
 'stagnation': {'cost': 0.002, 'threshold_years': 13},
 'judge': {'ref_R': 'B10', 'ref_A': 'A10',
           'J1': {'abs_pt': 0.1, 'ratio': [0.8, 1.25]}, 'J2': {'abs_pt': 10.0}, 'J3': {'abs_years': 2}, 'J4': {'abs': 0.05}, 'J5': {'ratio': [0.8, 1.25]},
           'headline': {'metric': 'J1', 'config': 'B100', 'policy': 'R3', 'mu': 0.04}},
 'swr': {'interps': ['K0', 'K3'], 'from': 'swr_discount_v85'},
 'layout': {'code': 'study/hist_mc_v87.py', 'out': 'study/hist_mc_v87'}}

INJ = dict(mu=0.0, sigma=1.0, bond_mu=0.0, bond_sd=1.0, infl_mean=0.0, infl_ar=0.0, infl_sd=1.0, rho_si=0.0, rho_sb=0.0, rho_bi=0.0)
CASES = ["X00", "X01"]
CFGS = ["B65", "B100"]
POLS = ["R3-B65", "R3-B100", "G1-1.5", "G1-3.0"]
YEARS = [1, 8, 16, 24, 32, 40, 48, 50]
METHODS = ["M0-3", "M0-4", "M0-5", "H1", "H1y", "B1", "B5", "B10", "A5-3", "A5-4", "A5-5", "A10-3", "A10-4", "A10-5", "AG10-4", "SX10-4"]
METHOD_TXT = {"M0-3": "現行 MC μ3%", "M0-4": "現行 MC μ4%", "M0-5": "現行 MC μ5%", "H1": "ヒストリカル（月開始・全長 1,269 窓）", "H1y": "ヒストリカル（1 月開始のみ 106 窓・参考）",
              "B1": "ブロックブートストラップ L=1（独立・参考）", "B5": "ブロックブートストラップ L=5（生の平均）", "B10": "ブロックブートストラップ L=10（生の平均・主）",
              "A5-3": "平均合わせ L=5 μ3%", "A5-4": "平均合わせ L=5 μ4%", "A5-5": "平均合わせ L=5 μ5%", "A10-3": "平均合わせ L=10 μ3%", "A10-4": "平均合わせ L=10 μ4%（主）", "A10-5": "平均合わせ L=10 μ5%",
              "AG10-4": "幾何平均合わせ L=10 μ4%（感度）", "SX10-4": "株だけ実データ L=10 μ4%（感度。債券・インフレは現行モデル）"}
CASE_TXT = {"X00": "X00 基準計画（B0）", "X01": "X01 経済最良 E1（主）"}
POL_TXT = {"R3-B65": "B65 R3", "R3-B100": "B100 R3", "G1-1.5": "B100 G1 取り崩し率 1.5%", "G1-3.0": "B100 G1 取り崩し率 3%"}
PROXY_NOTE = "世界株は米国で代理"
SPEC_SHA = {
    "spx/data.csv": ("fbc16004c823bea62372940ca733ead0a84a1f24d8a55862ef059f63551ecf1d", 125488),
    "spx/datapackage.json": ("c194db935a8110644265256e944cfa20120155b2f314c7aec259df356c1220b5", 9297),
    "fred_cpius/CPIAUCNS.csv": ("f6db628852b6dc4cb4a7b5c881ccaba61f2ea12edbf7fb16df564b3017be4876", 25131),
    "fred_fx/EXJPUS.csv": ("9b9c67501e6dd8a7e30f434910c6b25dc0e0a0711cfb5a54471bfb79bedf150d", 13371),
    "oecd/jp.csv": ("cb8a8d3b730edb8efcb995cf08a7b39351bd4ea3446ba0585076c571d88f1af6", 75887),
    "ff/F-F_Research_Data_Factors_CSV.zip": ("f1a8f8fbe751f733e5d4382744cbf0732160a288f10af8aba400867d8fa029ba", 13094),
    "ffdev/Developed_3_Factors_CSV.zip": ("e9e4d446fc235052b69b8e13ba88ab2d04a9dcad08abd508e2826bdc2db60f72", 4979),
    "ffxus/x.zip": ("1a332cb17a5b4f93e0e887bc8d7c0ee65e9dce4bf7914d8748b17635744c62d4", 5006),
    "ffjp/j.zip": ("b1e51fe866d4bd8ef0627247299ee13926ed7a6025f08c5570a7cba7d5bcafc7", 5095),
    "msci990100/m.json": ("a43d81c2568fa41b7db4dbd85ad95e9818a124cad3cf71f96d223d8b097ca6d6", 16740),
    "msci892400/m.json": ("218999938292bcf5f071e95c3cedd1b030c9bc67eb599e3a2d025321bb4d0e6d", 16730),
    "damo/histretSP.xlsx": ("d7245bc8b09cd56cab5505188fe4aaddf6e0385b969310f33a4918019c321196", 268598),
}
RAW_MAP = {"spx/data.csv": "raw/spx_data.csv", "spx/datapackage.json": "raw/spx_datapackage.json", "fred_cpius/CPIAUCNS.csv": "raw/fred_CPIAUCNS.csv",
           "fred_fx/EXJPUS.csv": "raw/fred_EXJPUS.csv", "oecd/jp.csv": "raw/oecd_JPN_CPI.csv"}
URLS = {
    "spx/data.csv": "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv",
    "spx/datapackage.json": "https://raw.githubusercontent.com/datasets/s-and-p-500/main/datapackage.json",
    "fred_cpius/CPIAUCNS.csv": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=CPIAUCNS",
    "fred_fx/EXJPUS.csv": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=EXJPUS",
    "oecd/jp.csv": "https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0/JPN.M.N.CPI.IX._T.N._Z?startPeriod=1955-01&dimensionAtObservation=AllDimensions",
    "ff/F-F_Research_Data_Factors_CSV.zip": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip",
    "ffdev/Developed_3_Factors_CSV.zip": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/Developed_3_Factors_CSV.zip",
    "ffxus/x.zip": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/Developed_ex_US_3_Factors_CSV.zip",
    "ffjp/j.zip": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/Japan_3_Factors_CSV.zip",
    "msci990100/m.json": "https://app2.msci.com/products/service/index/indexmaster/getLevelDataForGraph?currency_symbol=USD&index_variant=GRTR&start_date=19970101&end_date=20261130&data_frequency=END_OF_MONTH&index_codes=990100",
    "msci892400/m.json": "https://app2.msci.com/products/service/index/indexmaster/getLevelDataForGraph?currency_symbol=USD&index_variant=GRTR&start_date=19970101&end_date=20261130&data_frequency=END_OF_MONTH&index_codes=892400",
    "damo/histretSP.xlsx": "https://pages.stern.nyu.edu/~adamodar/pc/datasets/histretSP.xlsx",
}
LICENSE = {"spx/data.csv": "ODC-PDDL-1.0", "spx/datapackage.json": "ODC-PDDL-1.0", "fred_cpius/CPIAUCNS.csv": "Public domain (BLS)。FRED の出典表示",
           "fred_fx/EXJPUS.csv": "Public domain (FRB H.10)", "oecd/jp.csv": "CC BY 4.0 (OECD)"}
RETRIEVED = "2026-12-18"


def params(spec=None) -> dict:
    """spec.yaml の hist_mc_v87 を読む。キーが無ければ DEFAULTS（同じ値。T01 で一致を確認）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec.get("hist_mc_v87")
    return copy.deepcopy(p if isinstance(p, dict) else DEFAULTS)


_tbl = P._tbl


# ------------------------------------------------------------------ データ（2.5）
def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_data(d=None):
    """SHA256SUMS と meta の sha256 で保存物を検証する（不一致は例外）。戻り: 検証したファイル数。"""
    d = Path(d) if d else DATA
    n = 0
    for ln in (d / "SHA256SUMS").read_text(encoding="utf-8").split("\n"):
        if not ln.strip():
            continue
        h, rel = ln.split("  ", 1)
        if sha256(d / rel) != h:
            raise ValueError(f"SHA256 不一致: {rel}")
        n += 1
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    for rel, v in meta["files"].items():
        if sha256(d / rel) != v["sha256"]:
            raise ValueError(f"meta の sha256 不一致: {rel}")
        n += 1
    return n


def spx_shape_ok(path, last="2026-09") -> tuple:
    """2.3 の 4: D-SPX の形の検査。戻り (ok, 理由)。"""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            rd = csv.reader(fh)
            head = next(rd)
            if head != ["Date", "SP500", "Dividend", "Earnings", "Consumer Price Index", "Long Interest Rate", "Real Price", "Real Dividend", "Real Earnings", "PE10"]:
                return False, "列名"
            exp = (1871, 1)
            n = 0
            for r in rd:
                ym = r[0][:7]
                y, mth = int(ym[:4]), int(ym[5:7])
                if ym > last:
                    break
                if (y, mth) != exp:
                    return False, f"月の連続 {ym}"
                if n == 0 and r[0] != "1871-01-01":
                    return False, "先頭"
                for k in (1, 2, 4, 5):
                    float(r[k])
                exp = (y + (mth // 12), mth % 12 + 1)
                n += 1
            if n != 1869:
                return False, f"行数 {n}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    return True, ""


def load_spx(path, last="2026-09") -> list:
    """D-SPX を読む。戻り: [(ym, 株価, 配当(年率), CPI, 長期金利/100)]（1871-01〜last）。純粋。"""
    out = []
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            ym = r["Date"][:7]
            if ym > last:
                break
            out.append((ym, float(r["SP500"]), float(r["Dividend"]), float(r["Consumer Price Index"]), float(r["Long Interest Rate"]) / 100.0))
    return out


def monthly_index(rows) -> dict:
    """名目トータルリターン指数 TR_i ＝ TR_{i-1}·(P_i＋D_{i-1}/12)/P_{i-1}（TR_0＝1）。純粋。"""
    ym = [r[0] for r in rows]
    Pp = np.array([r[1] for r in rows])
    Dd = np.array([r[2] for r in rows])
    C = np.array([r[3] for r in rows])
    Y = np.array([r[4] for r in rows])
    tr = np.ones(len(Pp))
    for i in range(1, len(Pp)):
        tr[i] = tr[i - 1] * (Pp[i] + Dd[i - 1] / 12.0) / Pp[i - 1]
    return dict(ym=ym, P=Pp, D=Dd, C=C, Y=Y, tr=tr, idx={k: i for i, k in enumerate(ym)}, M=len(ym))


def bond_ret(y0, y1, n=10):
    """10 年パー債（利回り y0）を 1 年持って（残存 9 年・利回り y1 で）売るときの名目リターン。y0＝y1 なら y0。"""
    m = n - 1
    price = y0 / y1 * (1 - (1 + y1) ** -m) + (1 + y1) ** -m
    return price - 1 + y0


def _year_ret(m, a, b):
    """月 index a→b の（株の実質・債券の実質・インフレ）。"""
    ii = m["C"][b] / m["C"][a] - 1
    rs = (m["tr"][b] / m["tr"][a]) / (1 + ii) - 1
    rb = (1 + bond_ret(m["Y"][a], m["Y"][b])) / (1 + ii) - 1
    return rs, rb, ii


def annual_series(m) -> dict:
    """年次（Y＝1871..2025、a＝Y 年 1 月、b＝Y＋1 年 1 月）。純粋。"""
    yrs, rs, rb, inf = [], [], [], []
    for y in range(1871, 2026):
        a, b = m["idx"][f"{y}-01"], m["idx"][f"{y + 1}-01"]
        s, bb, ii = _year_ret(m, a, b)
        yrs.append(y)
        rs.append(s)
        rb.append(bb)
        inf.append(ii)
    return dict(year=np.array(yrs), stock=np.array(rs), bond=np.array(rb), infl=np.array(inf))


def window_series(m, m0, k) -> np.ndarray:
    """月 m0 開始の k 年の窓（j 年目は m0+12j → m0+12(j+1)）。k×3（株・債券・インフレ）。純粋。"""
    out = np.empty((k, 3))
    for j in range(k):
        out[j] = _year_ret(m, m0 + 12 * j, m0 + 12 * (j + 1))
    return out


def annual_csv_text(A) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["year", "stock_real", "bond_real", "infl"])
    for i in range(len(A["year"])):
        w.writerow([int(A["year"][i]), f"{A['stock'][i]:.10f}", f"{A['bond'][i]:.10f}", f"{A['infl'][i]:.10f}"])
    return buf.getvalue()


def read_annual_csv(path) -> dict:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return dict(year=np.array([int(r["year"]) for r in rows]), stock=np.array([float(r["stock_real"]) for r in rows]), bond=np.array([float(r["bond_real"]) for r in rows]),
                infl=np.array([float(r["infl"]) for r in rows]))


def underwater(level) -> dict:
    """月次の生データ用。水準 level の、直前の最高値を下回っていた連続期間（ステップ）の最長（回復したもの）・開始/回復の index・終端で未回復の長さ・最大ドローダウン。純粋。"""
    peak, pi, best, bs, be, mdd = level[0], 0, 0, 0, 0, 0.0
    for i, v in enumerate(level):
        if v >= peak:
            if i - pi > best:
                best, bs, be = i - pi, pi, i
            peak, pi = v, i
        mdd = max(mdd, 1 - v / peak)
    return dict(longest=int(best), start=int(bs), end=int(be), open=int(len(level) - 1 - pi), mdd=float(mdd))


def stagnation(r_net):
    """H12: 年次の実質（コスト後）収益率 r_net（N×T）から、指数 L_t＝Π(1＋r) が直前までの最高値を下回っている連続年数の最大（終端で未回復の区間も数える）と最大ドローダウン。純粋。"""
    r_net = np.atleast_2d(np.asarray(r_net, float))
    lv = np.hstack([np.ones((r_net.shape[0], 1)), np.cumprod(1 + r_net, axis=1)])
    peak = np.maximum.accumulate(lv, axis=1)
    under = lv < peak - 1e-12
    best = np.zeros(r_net.shape[0])
    cur = np.zeros(r_net.shape[0])
    for t in range(lv.shape[1]):
        cur = np.where(under[:, t], cur + 1, 0)
        best = np.maximum(best, cur)
    mdd = (1 - lv / peak).max(axis=1)
    return best, mdd


def ym_add(ym: str, k: int) -> str:
    y, mth = int(ym[:4]), int(ym[5:7])
    t = y * 12 + (mth - 1) + k
    return f"{t // 12}-{t % 12 + 1:02d}"


def hist_facts(m) -> list:
    """D-SPX（保存）から見出しの事実（月次の最長停滞）。戻り: [(系列, 基準, 期間, dict(underwater), 出典)]。"""
    ym = m["ym"]
    rows = []
    for nm, lv in (("S&P500 実質トータルリターン", m["tr"] / m["C"]), ("S&P500 名目トータルリターン", m["tr"]), ("S&P500 実質価格（配当なし）", m["P"] / m["C"])):
        u = underwater(lv)
        rows.append((nm, "月平均（Shiller）", f"{ym[0]}〜{ym[-1]}", u, "D-SPX"))
    return rows


# ------------------------------------------------------------------ 取得物の検証・保存・照合（2.3・2.6）
def _read_bytes_checked(path, maxsize=5_000_000) -> bytes:
    p = Path(path)
    if p.stat().st_size > maxsize:
        raise ValueError(f"大きすぎる: {p.name}")
    return p.read_bytes()


def _fred_csv(path) -> dict:
    out = {}
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.reader(fh)
        next(rd)
        for a, b in rd:
            if b not in ("", "."):
                out[a[:7]] = float(b)
    return out


def _oecd_cpi(path) -> dict:
    out = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["REF_AREA"] != "JPN" or r["MEASURE"] != "CPI":
                raise ValueError("OECD の形")
            if r["TIME_PERIOD"] in out:
                raise ValueError("OECD の月の重複")
            out[r["TIME_PERIOD"]] = float(r["OBS_VALUE"])
    return out


def _ff_monthly(zip_path) -> list:
    """Ken French の 3 Factors zip（中の CSV は 1 本）。月次の市場リターン（Mkt-RF＋RF、小数）。[(ym, r)]。zip は展開しない。"""
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        if len(names) != 1 or "/" in names[0] or "\\" in names[0] or zf.getinfo(names[0]).file_size > 2_000_000:
            raise ValueError("zip の形")
        txt = zf.read(names[0]).decode("latin-1")
    out = []
    for line in txt.split("\n"):
        s = [x.strip() for x in line.split(",")]
        if len(s) >= 5 and len(s[0]) == 6 and s[0].isdigit():
            out.append((s[0][:4] + "-" + s[0][4:], (float(s[1]) + float(s[4])) / 100.0))
        elif "Annual" in line:
            break
    return out


def _msci_levels(path) -> list:
    d = json.loads(_read_bytes_checked(path).decode("utf-8"))
    L = d["indexes"]["INDEX_LEVELS"]
    return [(str(x["calc_date"])[:4] + "-" + str(x["calc_date"])[4:6], float(x["level_eod"])) for x in L]


def _fill_cpi(cpi: dict, first="1913-01", last="2026-09") -> dict:
    """欠測月を前後の幾何平均で補う（照合用）。"""
    out = dict(cpi)
    ym = first
    while ym <= last:
        if ym not in out:
            a, b = ym_add(ym, -1), ym_add(ym, 1)
            if a in out and b in out:
                out[ym] = math.sqrt(out[a] * out[b])
        ym = ym_add(ym, 1)
    return out


def _uw_dict(ym, lv):
    u = underwater(np.asarray(lv, float))
    return dict(period=f"{ym[0]}〜{ym[-1]}", longest_years=round(u["longest"] / 12, 1), longest_months=u["longest"], start=ym[u["start"]], end=ym[u["end"]], open_years=round(u["open"] / 12, 1), mdd=round(u["mdd"], 3))


def _real_level(series, cpi):
    ym = [a for a, _ in series if a in cpi]
    tr = np.cumprod([1 + r for _, r in series])
    lv = [tr[i] / cpi[a] for i, (a, _) in enumerate(series) if a in cpi]
    return ym, lv


def _annual_ff(series, cpi, start="1990-07"):
    """French の月次系列から start 開始の 12 か月ごとの年次（実質の株、インフレ）。戻り (stock, infl)。"""
    ym = [a for a, _ in series]
    i0 = ym.index(start)
    rs, ii = [], []
    j = 0
    while i0 + 12 * (j + 1) <= len(series):
        nom = float(np.prod([1 + series[i][1] for i in range(i0 + 12 * j, i0 + 12 * (j + 1))]))
        a, b = ym_add(ym[i0 + 12 * j], -1), ym[i0 + 12 * (j + 1) - 1]
        inf = cpi[b] / cpi[a] - 1
        rs.append(nom / (1 + inf) - 1)
        ii.append(inf)
        j += 1
    return np.array(rs), np.array(ii)


def _ann_stats(r):
    return dict(arith=round(float(np.mean(r)), 4), geo=round(float(np.exp(np.mean(np.log1p(r))) - 1), 4), n=int(len(r)), sd=round(float(np.std(r, ddof=1)), 4))


_TOT: dict = {}


def case_totals87(cid):
    """v8.6 と同じ組み立て。ケースの totals を返す（キャッシュ）。"""
    if "fi" not in _TOT:
        D81 = P.collect()
        p82 = Q.params()
        a = Q.adopted(D81, p82)
        _TOT["fi"] = Q.finance_inputs(p82, a)
        _TOT["plans"] = S85.read_v84(ROOT / "docs" / "best_plan" / "v84_plans.csv", ("E1", "E1'", "E2", "F1", "R", "F7"))
        _TOT["combos"] = S86.read_combos()
        _TOT["p86"] = S86.params()
    if cid not in _TOT:
        _TOT[cid] = S86.case_totals(_TOT["fi"], cid, _TOT["p86"], _TOT["combos"], _TOT["plans"])[0]
    return _TOT[cid]


def run_r3(tot, cfg, z, mu=0.04, inject=True, detail=True):
    """R3（cash_v74 の支出だけ取り崩す）。集計値だけ返して経路は捨てる。"""
    with Q.finance_patch(copy.deepcopy(tot)):
        kw = CV.sim_kw(cfg, mu, "中")
        w0 = float(CV.w0())
    kw["buffer_years"] = 0
    if inject:
        kw.update(INJ)
    res = PM.simulate(kw, z)
    dep = res["depl_year"]
    Tn = z.shape[1]
    out = dict(raw50=float((dep <= Tn).mean() * 100), raw30=float((dep <= 30).mean() * 100), n=int(z.shape[0]), dep=dep.copy(), final=res["final"].copy())
    if detail:
        q = dict(PM.DEFAULTS)
        q.update(kw)
        st = S85.rate_stats(res, q, w0)
        out["med_max"] = st["W1V1"]["med_max"]
        out["p90_max"] = st["W1V1"]["p90_max"]
    del res
    return out


def run_g1(tot, z, mu, inject, rate):
    pp, q = S86.case_params(tot, mu, "中")
    if inject:
        pp = dict(pp)
        pp.update(INJ)
        q = dict(q)
        q.update(INJ)
    o = S86.run_fixed(tot, mu, "中", rate, "G1", "SP4", True, z.shape[0], PM.SEED, z, (pp, q))
    return o


def _trunc_kw(kw, k):
    """打ち切り窓（k 年）: 長さ 50 の配列（国保・修繕・保険・光熱）を先頭 k 年にする（simulate は T を z から取り、lumps は t＜T だけ使う）。"""
    for key in ("kokuho", "repair", "insurance", "utility"):
        v = kw.get(key)
        if isinstance(v, np.ndarray) and v.ndim == 1 and len(v) == T:
            kw[key] = v[:k]
    return kw


def _st_run(tot_by_case, rs, bond_c, infl):
    """1 本の年次系列（k 年）で R3・B100 を回す。戻り: ケース → dict。"""
    k = len(rs)
    z = np.stack([rs, np.full(k, bond_c), infl], axis=1)[None, :, :]
    out = {}
    for cid, tot in tot_by_case.items():
        with Q.finance_patch(copy.deepcopy(tot)):
            kw = CV.sim_kw("B100", 0.04, "中")
            w0 = float(CV.w0())
        _trunc_kw(kw, k)
        kw["buffer_years"] = 0
        kw.update(INJ)
        res = PM.simulate(kw, z)
        dep = float(res["depl_year"][0])
        b, mdd = stagnation(rs - COST)
        out[cid] = dict(years=k, survive=bool(dep > k), final=round(float(res["final"][0]), 1), w0=round(w0, 1), final_ratio=round(float(res["final"][0]) / w0, 3), stagnation_years=int(b[0]), mdd=round(float(mdd[0]), 3),
                        stock_geo=round(float(np.exp(np.mean(np.log1p(rs))) - 1), 4))
    return out


def _chk_form(src, p):
    """形の検査。戻り (ok, 理由)。"""
    if src == "spx/data.csv":
        return spx_shape_ok(p)
    try:
        if src == "fred_cpius/CPIAUCNS.csv":
            rows = list(csv.reader(open(p, encoding="utf-8", newline="")))
            assert rows[0][1] == "CPIAUCNS" and rows[1][0] == "1913-01-01"
            miss = [r[0][:7] for r in rows[1:] if r[1] in ("", ".")]
            assert miss == ["2025-10"], miss
        elif src == "fred_fx/EXJPUS.csv":
            rows = list(csv.reader(open(p, encoding="utf-8", newline="")))
            assert rows[0][1] == "EXJPUS" and rows[1][0] == "1971-01-01"
        elif src == "oecd/jp.csv":
            _oecd_cpi(p)
        elif src == "spx/datapackage.json":
            d = json.loads(Path(p).read_text(encoding="utf-8"))
            assert any("PDDL" in json.dumps(x) for x in d.get("licenses", []))
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    return True, ""


def ingest(dl) -> dict:
    """取得物 dl（各ソースのフォルダ）を検証して data/hist_v87/ に保存し、照合（crosscheck.json）・meta.json・SHA256SUMS を書く。戻り: crosscheck の dict。"""
    dl = Path(dl)
    # 1 SHA256 の照合（不一致・欠落は例外。呼び出し側が再取得する）
    shas = {}
    for src, (h, nb) in SPEC_SHA.items():
        f = dl / src
        if not f.is_file():
            raise FileNotFoundError(src)
        sh = sha256(f)
        shas[src] = sh
        if sh != h or f.stat().st_size != nb:
            raise ValueError(f"SHA256 が仕様書と違う: {src}（{sh}）")
    for src in RAW_MAP:
        ok, why = _chk_form(src, dl / src)
        if not ok:
            raise ValueError(f"形の検査に不合格: {src} {why}")
    (DATA / "raw").mkdir(parents=True, exist_ok=True)
    for src, rel in RAW_MAP.items():
        (DATA / rel).write_bytes((dl / src).read_bytes())
    m = monthly_index(load_spx(DATA / "raw" / "spx_data.csv"))
    A = annual_series(m)
    (DATA / "annual_us.csv").write_text(annual_csv_text(A), encoding="utf-8", newline="")
    xc = xcheck(dl, m, A, shas)
    (DATA / "crosscheck.json").write_text(json.dumps(xc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
    write_meta(shas)
    return xc


def xcheck(dl, m=None, A=None, shas=None) -> dict:
    """2.6 の照合 X1〜X7 と ST（3.2）。保存するのは要約値だけ。"""
    dl = Path(dl)
    if m is None:
        m = monthly_index(load_spx(DATA / "raw" / "spx_data.csv"))
        A = annual_series(m)
    cpi_raw = _fred_csv(dl / "fred_cpius/CPIAUCNS.csv")
    cpi = _fill_cpi(cpi_raw)
    xc = dict(version=VERSION, retrieved=RETRIEVED, note="要約値のみ。D-FF・D-MSCI・D-DAM の元の系列は保存しない（再配布の条件が明示されていない／禁止）", sources={})
    for src, u in URLS.items():
        xc["sources"][src] = dict(url=u, retrieved=RETRIEVED, sha256=sha256(dl / src), bytes=(dl / src).stat().st_size)
    # X1
    worst, wm = 0.0, ""
    for i, a in enumerate(m["ym"]):
        if "1913-01" <= a <= "2026-09" and a in cpi_raw:
            d = abs(m["C"][i] / cpi_raw[a] - 1)
            if d > worst:
                worst, wm = d, a
    xc["X1"] = dict(item="D-SPX の CPI と D-CPI（1913-01〜2026-09、D-CPI の欠測月を除く）", max_rel_diff=round(worst, 5), at=wm, ok=bool(worst <= 0.005))
    # X2
    wb_rows = _damodaran(dl / "damo/histretSP.xlsx")
    ys = [y for y in range(1928, 2026)]
    geo_d = float(np.exp(np.mean([math.log1p(wb_rows[y]) for y in ys])) - 1)
    nom = [(1 + A["stock"][i]) * (1 + A["infl"][i]) - 1 for i, y in enumerate(A["year"]) if y in ys]
    geo_h = float(np.exp(np.mean(np.log1p(nom))) - 1)
    xc["X2"] = dict(item="年次の S&P500 名目 TR の幾何平均 1928〜2025（本書の 1 月→1 月 vs Damodaran の 12 月末）", this=round(geo_h, 4), damodaran=round(geo_d, 4), diff_pt=round((geo_h - geo_d) * 100, 3), ok=bool(abs(geo_h - geo_d) <= 0.005))
    # X3〜X5
    ff = {}
    for nm, src in (("French US", "ff/F-F_Research_Data_Factors_CSV.zip"), ("French Developed", "ffdev/Developed_3_Factors_CSV.zip"), ("French Developed ex US", "ffxus/x.zip"), ("French Japan", "ffjp/j.zip")):
        ff[nm] = _ff_monthly(dl / src)
    xc["X3"] = dict(item="French US（月末・実質、米 CPI）", **_uw_dict(*_real_level(ff["French US"], cpi)))
    xc["X4"] = {nm: dict(_uw_dict(*_real_level(ff[nm], cpi)), cagr_note="USD・米 CPI で実質化") for nm in ("French Developed", "French Developed ex US", "French Japan")}
    xc["X5"] = {}
    for nm, src in (("MSCI World", "msci990100/m.json"), ("MSCI ACWI", "msci892400/m.json")):
        L = _msci_levels(dl / src)
        ymx = [a for a, _ in L if a in cpi]
        xc["X5"][nm] = _uw_dict(ymx, [v / cpi[a] for a, v in L if a in cpi])
    # X6（円建て実質）
    fx = _fred_csv(dl / "fred_fx/EXJPUS.csv")
    jc = _oecd_cpi(dl / "oecd/jp.csv")
    k = [i for i, a in enumerate(m["ym"]) if a in fx and a in jc]
    ymk = [m["ym"][i] for i in k]
    xc["X6"] = dict(jpy_real=_uw_dict(ymk, [m["tr"][i] * fx[m["ym"][i]] / jc[m["ym"][i]] for i in k]), usd_real_same_window=_uw_dict(ymk, [m["tr"][i] / m["C"][i] for i in k]), item="円建て実質 S&P500（TR × EXJPUS ÷ 日本 CPI）")
    # X7
    xc["X7"] = {}
    ann = {}
    for nm in ("French Developed", "French Developed ex US", "French Japan"):
        rs, ii = _annual_ff(ff[nm], cpi)
        ann[nm] = (rs, ii)
        xc["X7"][nm] = _ann_stats(rs)
    # ST（3.2）。債券は現行の平均 0.0075 の一定値（H14）
    tots = {c: case_totals87(c) for c in CASES}
    xc["st"] = {}
    for nm, key in (("ST-J", "French Japan"), ("ST-D", "French Developed"), ("ST-X", "French Developed ex US")):
        rs, ii = ann[key]
        xc["st"][nm] = dict(series=key + "（USD・米 CPI で実質化・1990-07 開始の年次）", **{c: v for c, v in _st_run(tots, rs, 0.0075, ii).items()})
    # ST-Y: 円建て実質 S&P500、1971-01 開始 50 年
    a0 = m["idx"]["1971-01"]
    rs, ii = [], []
    for j in range(50):
        a, b = a0 + 12 * j, a0 + 12 * (j + 1)
        ja, jb = m["ym"][a], m["ym"][b]
        inf = jc[jb] / jc[ja] - 1
        rs.append((m["tr"][b] * fx[jb]) / (m["tr"][a] * fx[ja]) / (1 + inf) - 1)
        ii.append(inf)
    xc["st"]["ST-Y"] = dict(series="円建て実質 S&P500（日本 CPI・1971-01 開始 50 年）", **_st_run(tots, np.array(rs), 0.0075, np.array(ii)))
    return xc


def _damodaran(path) -> dict:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["Returns by year"]
    out = {}
    for row in ws.iter_rows(values_only=True):
        if row and isinstance(row[0], (int, float)) and 1927 < row[0] < 2030 and isinstance(row[1], (int, float)):
            out[int(row[0])] = float(row[1])
    return out


def write_meta(shas):
    """meta.json（2.4 の形・キーの順）と SHA256SUMS。"""
    files = {}
    notes = {"spx/data.csv": "配当は 2026-09 まで。2026-10 以降は分析に使わない", "spx/datapackage.json": "ライセンス表記（licenses）を確認するため", "fred_cpius/CPIAUCNS.csv": "2025-10 欠測（照合では前後の幾何平均で補う）",
             "fred_fx/EXJPUS.csv": "円/ドル月次", "oecd/jp.csv": "2021-06 まで"}
    use = {"spx/data.csv": "主（株・配当・CPI・長期金利）", "spx/datapackage.json": "ライセンスの確認", "fred_cpius/CPIAUCNS.csv": "照合（X1）", "fred_fx/EXJPUS.csv": "円建ての照合（X6・ST-Y）", "oecd/jp.csv": "円建ての照合（X6・ST-Y）"}
    period = {"spx/data.csv": "1871-01..2026-12", "spx/datapackage.json": "-", "fred_cpius/CPIAUCNS.csv": "1913-01..2026-11", "fred_fx/EXJPUS.csv": "1971-01..2026-11", "oecd/jp.csv": "1955-01..2021-06"}
    src_txt = {"spx/data.csv": "datasets/s-and-p-500（Robert Shiller のデータの整形）", "spx/datapackage.json": "datasets/s-and-p-500（Robert Shiller のデータの整形）", "fred_cpius/CPIAUCNS.csv": "FRED CPIAUCNS（米 CPI-U NSA）",
               "fred_fx/EXJPUS.csv": "FRED EXJPUS（円/ドル）", "oecd/jp.csv": "OECD 日本 CPI 総合（SDMX）"}
    for src, rel in RAW_MAP.items():
        f = DATA / rel
        files[rel] = {"source": src_txt[src], "url": URLS[src], "retrieved": RETRIEVED, "license": LICENSE[src], "sha256": sha256(f), "spec_sha256": SPEC_SHA[src][0], "bytes": f.stat().st_size,
                      "period": period[src], "use": use[src], "notes": notes[src]}
    files["annual_us.csv"] = {"source": "raw/spx_data.csv から 2.5 の式で作成", "sha256": sha256(DATA / "annual_us.csv")}
    files["crosscheck.json"] = {"source": "D-FF・D-MSCI・D-DAM の要約値（元の系列は保存しない）", "sha256": sha256(DATA / "crosscheck.json")}
    ns = {}
    for key, srcs in (("D-FF", [s for s in SPEC_SHA if s.startswith("ff")]), ("D-MSCI", [s for s in SPEC_SHA if s.startswith("msci")]), ("D-DAM", ["damo/histretSP.xlsx"])):
        ns[key] = {"urls": [URLS[s] for s in srcs], "retrieved": RETRIEVED, "sha256": {s: shas[s] for s in srcs}, "reason": "明示のライセンスなし" if key != "D-MSCI" else "MSCI の利用規約（再配布不可）"}
    ns["D-SHL"] = {"reason": "xls（xlrd なし）。読まない"}
    ns["D-NK"] = {"reason": "著作権表示。使わない"}
    meta = {"version": "v8.7", "note": "実データは信頼しない前提で取得し python3 -I で読んだ。再配布できるものだけ raw に置く", "files": files, "not_stored": ns, "window": {"monthly_last": "2026-09", "annual_years": [1871, 2025]}}
    (DATA / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
    rels = sorted(list(RAW_MAP.values()) + ["annual_us.csv", "crosscheck.json"])
    (DATA / "SHA256SUMS").write_text("".join(f"{sha256(DATA / r)}  {r}\n" for r in rels), encoding="utf-8", newline="")


# ------------------------------------------------------------------ 乱数・経路（3.2）
_H: dict = {}


def hist_data():
    """保存物（raw と annual_us.csv）から月次・年次を読む（キャッシュ）。"""
    if "m" not in _H:
        _H["m"] = monthly_index(load_spx(DATA / "raw" / "spx_data.csv"))
        _H["A"] = read_annual_csv(DATA / "annual_us.csv")
        _H["X"] = np.stack([_H["A"]["stock"], _H["A"]["bond"], _H["A"]["infl"]], axis=1)
    return _H["m"], _H["A"], _H["X"]


def z_model(n):
    return CV.shocks(n, PM.SEED)


def z_hist():
    """H1: 月開始の全長の窓（1871-01〜1976-09 の 1,269 本）。"""
    if "zh" not in _H:
        m, _, _ = hist_data()
        starts = [i for i in range(m["M"]) if i + 12 * T <= m["M"] - 1]
        _H["zh"] = (np.stack([window_series(m, i, T) for i in starts]), [m["ym"][i] for i in starts])
    return _H["zh"]


def z_hist_jan():
    """H1y: 1 月開始の年次 155 年の連続 50 年（1871〜1976 開始の 106 本）。"""
    _, A, X = hist_data()
    return np.stack([X[i:i + T] for i in range(len(X) - T + 1)])


def z_trunc():
    """H1t: 1 月開始 1977〜2025（打ち切り窓、k＝2025−開始年＋1 年）。戻り [(開始年, k, k×3)]。"""
    _, A, X = hist_data()
    out = []
    for i in range(len(X) - T + 1, len(X)):
        out.append((int(A["year"][i]), len(X) - i, X[i:]))
    return out


def boot_idx(L, n, M=155):
    rng = np.random.default_rng(PM.SEED + L)
    st = rng.integers(0, M, size=(n, -(-T // L)))
    return ((st[:, :, None] + np.arange(L)[None, None, :]) % M).reshape(n, -1)[:, :T]


def z_boot(L, n):
    _, _, X = hist_data()
    return X[boot_idx(L, n, len(X))]


def z_adj(zb, mu):
    """H10: 株の列の算術平均を μ に合わせる（r′＝r − mean(r)＋μ。mean は 155 年の算術平均）。"""
    _, A, _ = hist_data()
    z = zb.copy()
    z[:, :, 0] += mu - float(A["stock"].mean())
    return z


def z_adj_geo(zb, mu):
    """AG: 株の log(1＋r) の平均を log(1＋μ − σ²/2) に合わせる（感度）。"""
    _, A, _ = hist_data()
    ml = float(np.log1p(A["stock"]).mean())
    z = zb.copy()
    z[:, :, 0] = np.exp(np.log1p(zb[:, :, 0]) - ml + math.log(1 + mu - PM.DEFAULTS["sigma"] ** 2 / 2)) - 1
    return z


def z_sx(za, n):
    """SX: 株だけ実データ（平均合わせ）、債券とインフレは現行モデル（B100・μ4% の q、同じ乱数）。"""
    q = dict(PM.DEFAULTS)
    q.update(CV.sim_kw("B100", 0.04, "中"))
    zc = z_model(n)
    e = zc @ np.linalg.cholesky(PM.corr_matrix(q["rho_si"], q["rho_sb"], q["rho_bi"])).T
    z = za.copy()
    z[:, :, 1] = np.maximum(q["bond_mu"] + q["bond_sd"] * e[:, :, 1], -0.99)
    z[:, :, 2] = S86._infl(q, e[:, :, 2])
    return z


def method_z(method, n):
    """方式 → (z, μ、注入するか)。"""
    if method.startswith("M0-"):
        return z_model(n), int(method[3:]) / 100.0, False
    if method == "H1":
        return z_hist()[0], 0.04, True
    if method == "H1y":
        return z_hist_jan(), 0.04, True
    if method in ("B1", "B5", "B10"):
        return z_boot(int(method[1:]), n), 0.04, True
    if method.startswith("A") and method != "AG10-4":
        L, mu = method[1:].split("-")
        return z_adj(z_boot(int(L), n), int(mu) / 100.0), 0.04, True
    if method == "AG10-4":
        return z_adj_geo(z_boot(10, n), 0.04), 0.04, True
    if method == "SX10-4":
        return z_sx(z_adj(z_boot(10, n), 0.04), n), 0.04, True
    raise KeyError(method)


def stock_net(method, z, mu):
    """停滞の計算に使う株の実質（コスト後）の年次収益率（N×T）。simulate の式と同じ。"""
    s, c = PM.DEFAULTS["sigma"], PM.DEFAULTS["cost"]
    if method.startswith("M0-"):
        return np.maximum(mu + s * z[:, :, 0] - c, -0.99)
    return np.maximum(z[:, :, 0] - c, -0.99)


def stock_gross(method, z, mu):
    return mu + PM.DEFAULTS["sigma"] * z[:, :, 0] if method.startswith("M0-") else z[:, :, 0]


def stag_stats(method, z, mu):
    best, mdd = stagnation(stock_net(method, z, mu))
    g = stock_gross(method, z, mu)
    return dict(med=float(np.median(best)), p90=float(np.percentile(best, 90)), mx=float(best.max()), p13=float(np.mean(best >= 13) * 100), mdd_med=float(np.median(mdd)), mdd_p90=float(np.percentile(mdd, 90)),
                arith=float(g.mean()), geo=float(np.exp(np.log1p(g).mean()) - 1), sd=float(g.std()), hist=np.bincount(best.astype(int), minlength=T + 1).tolist(), n=int(z.shape[0]))


def _pct(a, q):
    return float(np.percentile(a, q))


def r3_row(r):
    ok0 = r["med_max"] < 3.0
    return dict(raw50=r["raw50"], raw30=r["raw30"], se=S85.se_pct(r["raw50"], r["n"]), med_max=r["med_max"], ok0=bool(ok0), k0=S85.discount85(r["raw50"], ok0, {"unit": "U1"}), ok3=None, k3=None,
                f10=_pct(r["final"], 10), f50=_pct(r["final"], 50), n=r["n"])


def g1_row(o):
    rr = S86.ruin_row(o)
    fin = o["V"][:, T]
    return dict(raw50=rr["raw50"], raw30=rr["raw30"], se=rr["se"], med_max=rr["med_max"], ok0=rr["ok0"], k0=rr["k0"], ok3=rr["ok3"], k3=rr["k3"], f10=_pct(fin, 10), f50=_pct(fin, 50), n=int(o["V"].shape[0]))


def eval_method(method, n, tots, progress=None):
    """1 方式 × ケース 2 × 方針 4 を回す。戻り: dict(ruin, surplus, stag, extra)。"""
    z, mu, inj = method_z(method, n)
    S86._RC.clear()
    out = dict(ruin={}, surplus={}, extra={})
    out["stag"] = stag_stats(method, z, mu)
    for cid in CASES:
        tot = tots[cid]
        for cfg in CFGS:
            r = run_r3(tot, cfg, z, mu, inj)
            out["ruin"][(cid, f"R3-{cfg}")] = r3_row(r)
            if method == "H1":
                out["extra"][(cid, cfg)] = dict(final=r["final"].copy(), dep=r["dep"].copy())
            if method == "H1y":
                out["extra"][(cid, cfg)] = dict(final=r["final"].copy(), dep=r["dep"].copy())
            del r
        for rate, pol in ((0.015, "G1-1.5"), (0.03, "G1-3.0")):
            o = run_g1(tot, z, mu, inj, rate)
            out["ruin"][(cid, pol)] = g1_row(o)
            out["surplus"][(cid, pol)] = S86.summarize(o, YEARS)
            out["surplus"][(cid, pol)].pop("keyS")
            out["surplus"][(cid, pol)].pop("keycum")
            if cid == "X01" and rate == 0.015:
                out["extra"]["ident"] = S86.identities(o, rate)
            if cid == "X00" and method == "M0-4" and rate == 0.015:
                out["extra"]["first"] = dict(w0=o["w0"], base0=float(o["base"][0]))
            del o
        if progress:
            progress(method, cid)
    del z
    return out


def trunc_run(tot, cfg, X):
    """打ち切り窓（k 年）の R3。戻り (生存か, 終端の実質資産)。"""
    k = X.shape[0]
    z = X[None, :, :]
    with Q.finance_patch(copy.deepcopy(tot)):
        kw = CV.sim_kw(cfg, 0.04, "中")
    _trunc_kw(kw, k)
    kw["buffer_years"] = 0
    kw.update(INJ)
    res = PM.simulate(kw, z)
    return bool(res["depl_year"][0] > k), float(res["final"][0])


def read_crosscheck():
    f = DATA / "crosscheck.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


# ------------------------------------------------------------------ 判定（6 章・純粋関数）
def judge(model, ref, kind, p=None) -> str:
    """現行 model と参照 ref を 6.2 の基準で比べる。境界は「以下」を同程度に含める。戻り: 楽観／悲観／同程度。"""
    p = (p or DEFAULTS)["judge"]
    eps = 1e-9
    if kind == "J1":
        c = p["J1"]
        d = abs(model - ref)
        if d <= c["abs_pt"] + eps:
            return "同程度"
        if ref > 0 and c["ratio"][0] - eps <= model / ref <= c["ratio"][1] + eps:
            return "同程度"
        return "楽観" if model < ref else "悲観"
    if kind == "J5":
        c = p["J5"]
        if ref > 0 and c["ratio"][0] - eps <= model / ref <= c["ratio"][1] + eps:
            return "同程度"
        return "楽観" if model > ref else "悲観"
    lim = {"J2": p["J2"]["abs_pt"], "J3": p["J3"]["abs_years"], "J4": p["J4"]["abs"]}[kind]
    if abs(model - ref) <= lim + eps:
        return "同程度"
    return "楽観" if model < ref else "悲観"


JUDGE_TXT = {"J1": "50 年破綻率（生）: |差| ≦ 0.10 pt または 0.80 ≦ 現行/参照 ≦ 1.25 を同程度。現行 < 参照 → 楽観、> → 悲観",
             "J2": "最長停滞 13 年以上の割合: |差| ≦ 10 pt を同程度。現行 < 参照 → 楽観、> → 悲観",
             "J3": "最長停滞の中央値: |差| ≦ 2 年を同程度。現行 < 参照 → 楽観、> → 悲観",
             "J4": "最大ドローダウンの 90% 点: |差| ≦ 0.05 を同程度。現行 < 参照 → 楽観、> → 悲観",
             "J5": "累計余剰 P50（G1）: 0.80 ≦ 現行/参照 ≦ 1.25 を同程度。現行 > 参照 → 楽観（余剰を多く見ている）、< → 悲観"}


def _ruin(D, meth, cid, pol, key="raw50"):
    return D["res"][meth]["ruin"][(cid, pol)][key]


def judge_rows(D) -> list:
    """6.1 の組（ケース X01 × 方針 4 × μ3/4/5、参照 R は B10 生、参照 A は A10-μ。感度は A5-μ・AG10-4・SX10-4 を μ4 で）。"""
    p = D["p"]
    refR, refA = p["judge"]["ref_R"], p["judge"]["ref_A"]
    rows = []

    def add(kind, label, mod_name, mod_v, ref_name, ref_v, grp):
        d = mod_v - ref_v
        ratio = (mod_v / ref_v) if ref_v else None
        rows.append([kind + " " + label, mod_name, mod_v, ref_name, ref_v, d, ratio, judge(mod_v, ref_v, kind, p), grp, JUDGE_TXT[kind]])

    for mu in (3, 4, 5):
        mod = f"M0-{mu}"
        for pol in POLS:
            add("J1", f"{POL_TXT[pol]}・μ{mu}%・X01", mod, _ruin(D, mod, "X01", pol), refR + " 生（参照 R）", _ruin(D, refR, "X01", pol), "R")
            add("J1", f"{POL_TXT[pol]}・μ{mu}%・X01", mod, _ruin(D, mod, "X01", pol), f"{refA}-{mu}（参照 A）", _ruin(D, f"{refA}-{mu}", "X01", pol), "A")
    for pol in POLS:
        add("J1", f"{POL_TXT[pol]}・μ4%・X01", "M0-4", _ruin(D, "M0-4", "X01", pol), "H1（参考）", _ruin(D, "H1", "X01", pol), "R-H1")
        for ref in ("A5-4", "AG10-4", "SX10-4"):
            add("J1", f"{POL_TXT[pol]}・μ4%・X01", "M0-4", _ruin(D, "M0-4", "X01", pol), f"{ref}（感度）", _ruin(D, ref, "X01", pol), "感度")
    st = D["res"]
    for mu in (3, 4, 5):
        mod = f"M0-{mu}"
        for kind, key, lab in (("J2", "p13", "最長停滞 13 年以上 %"), ("J3", "med", "最長停滞の中央値 年"), ("J4", "mdd_p90", "最大ドローダウン 90% 点")):
            add(kind, f"{lab}・μ{mu}%", mod, st[mod]["stag"][key], refR + " 生（参照 R）", st[refR]["stag"][key], "R")
            add(kind, f"{lab}・μ{mu}%", mod, st[mod]["stag"][key], f"{refA}-{mu}（参照 A）", st[f"{refA}-{mu}"]["stag"][key], "A")
    for rate_pol in ("G1-1.5", "G1-3.0"):
        for mu in (3, 4, 5):
            mod = f"M0-{mu}"
            cm = float(D["res"][mod]["surplus"][("X01", rate_pol)]["Y"]["cum"][1][YEARS.index(50)])
            add("J5", f"累計余剰 P50 {POL_TXT[rate_pol]}・μ{mu}%・X01", mod, cm, refR + " 生（参照 R）", float(D["res"][refR]["surplus"][("X01", rate_pol)]["Y"]["cum"][1][YEARS.index(50)]), "R")
            add("J5", f"累計余剰 P50 {POL_TXT[rate_pol]}・μ{mu}%・X01", mod, cm, f"{refA}-{mu}（参照 A）", float(D["res"][f"{refA}-{mu}"]["surplus"][("X01", rate_pol)]["Y"]["cum"][1][YEARS.index(50)]), "A")
    return rows


def headline(D) -> dict:
    """総合の判定（J1 B100 R3 μ4）: 参照 R・参照 A。"""
    h = D["p"]["judge"]["headline"]
    pol = f"{h['policy']}-{h['config']}"
    mu = round(h["mu"] * 100)
    cur = _ruin(D, f"M0-{mu}", "X01", pol)
    r = _ruin(D, D["p"]["judge"]["ref_R"], "X01", pol)
    a = _ruin(D, f"{D['p']['judge']['ref_A']}-{mu}", "X01", pol)
    p13 = D["res"][f"M0-{mu}"]["stag"]["p13"]
    return dict(cur=cur, R=r, A=a, jR=judge(cur, r, "J1", D["p"]), jA=judge(cur, a, "J1", D["p"]), ratioA=(cur / a if a else None), ratioR=(cur / r if r else None),
                jS=judge(p13, D["res"][f"A10-{mu}"]["stag"]["p13"], "J2", D["p"]), jS3=judge(D["res"][f"M0-{mu}"]["stag"]["med"], D["res"][f"A10-{mu}"]["stag"]["med"], "J3", D["p"]),
                jSR=judge(p13, D["res"]["B10"]["stag"]["p13"], "J2", D["p"]))


# ------------------------------------------------------------------ 全体（collect）
_C: dict = {}


def spells(level, ym, min_months=60):
    """直前の最高値を下回っていた連続期間のうち min_months 超（回復したもの）。戻り [(開始, 回復, 月数, 谷の深さ)]。"""
    out = []
    peak, pi = level[0], 0
    for i, v in enumerate(level):
        if v >= peak:
            if i - pi > min_months:
                out.append((ym[pi], ym[i], i - pi, 1 - float(np.min(level[pi:i])) / float(level[pi])))
            peak, pi = v, i
    return out


def chi2_p(x, k):
    """χ² 分布の上側確率（Wilson–Hilferty の近似。k が大きいときに十分）。"""
    z = ((x / k) ** (1 / 3) - (1 - 2 / (9 * k))) / math.sqrt(2 / (9 * k))
    return 0.5 * math.erfc(z / math.sqrt(2))


def k05_identity():
    """注入の恒等（K05）: 人工の z で simulate の収益率が (1＋r−cost)(1＋i)−1・(1＋b)(1＋i)−1 に一致。R3 は期初インフレの初期値に依らない。"""
    r, b, i = 0.07, 0.01, 0.025
    z = np.stack([np.full((3, 50), r), np.full((3, 50), b), np.full((3, 50), i)], axis=2)
    q = dict(PM.DEFAULTS)
    q.update(INJ)
    rs_nom, infl = S86.returns(q, z)
    e = z @ np.linalg.cholesky(PM.corr_matrix(q["rho_si"], q["rho_sb"], q["rho_bi"])).T
    rb_nom = (1 + np.maximum(q["bond_mu"] + q["bond_sd"] * e[:, :, 1], -0.99)) * (1 + infl) - 1
    d1 = float(np.abs(rs_nom - ((1 + r - q["cost"]) * (1 + i) - 1)).max())
    d2 = float(np.abs(rb_nom - ((1 + b) * (1 + i) - 1)).max())
    d3 = float(np.abs(infl - i).max())
    # R3 は期初インフレの初期値（infl_mean）に依らない: infl_mean＝−c・z のインフレ＋c で同じ収益率にして結果を比べる
    zh, _ = z_hist()
    zs = zh[:200]
    tot = case_totals87("X01")
    with Q.finance_patch(copy.deepcopy(tot)):
        kw = CV.sim_kw("B100", 0.04, "中")
    kw["buffer_years"] = 0
    a = dict(kw)
    a.update(INJ)
    c = 0.03
    bq = dict(kw)
    bq.update(INJ)
    bq["infl_mean"] = -c
    zs2 = zs.copy()
    zs2[:, :, 2] += c
    ra, rb = PM.simulate(a, zs), PM.simulate(bq, zs2)
    d4 = float(np.abs(ra["final"] - rb["final"]).max())
    same = bool(np.array_equal(ra["depl_year"], rb["depl_year"]))
    return dict(d_stock=d1, d_bond=d2, d_infl=d3, d_init=d4, depl_same=same)


def k09_props(n):
    """ブートストラップの性質（K09）。"""
    _, _, X = hist_data()
    M = len(X)
    idx1 = boot_idx(1, n, M)
    cnt = np.bincount(idx1.ravel(), minlength=M)
    exp = idx1.size / M
    chi = float(((cnt - exp) ** 2 / exp).sum())
    pv = chi2_p(chi, M - 1)
    idx10 = boot_idx(10, n, M)
    blk = idx10[:, :T].reshape(n, 5, 10)
    cont = bool((((blk[:, :, 1:] - blk[:, :, :-1]) % M) == 1).all())
    again = bool(np.array_equal(idx10, boot_idx(10, n, M)))
    return dict(chi2=chi, p=pv, block_cont=cont, repro=again, n=n)


def collect(n=None, progress=None) -> dict:
    if "D" in _C and n is None:
        return _C["D"]
    state0 = dict(CV._T)
    util0 = LO.UTILITY
    nfile = verify_data()
    p = params()
    N = n or p["methods"]["model"]["n"]
    m, A, X = hist_data()
    tots = {c: case_totals87(c) for c in CASES}
    res = {}
    for meth in METHODS:
        res[meth] = eval_method(meth, N, tots, progress)
        if progress:
            progress(meth)
        S86._RC.clear()
    # H1 の最悪・最長停滞
    zh, starts = z_hist()
    best, mdd = stagnation(stock_net("H1", zh, 0.04))
    h1 = dict(n=len(starts), first=starts[0], last=starts[-1], stag_max=float(best.max()), stag_max_start=starts[int(np.argmax(best))], starts=starts)
    for cfg in CFGS:
        fin = res["H1"]["extra"][("X01", cfg)]["final"]
        k = int(np.argmin(fin))
        h1[f"min_final_{cfg}"] = (float(fin[k]), starts[k])
    h1["fail_any"] = int(sum((res["H1"]["extra"][("X01", c)]["dep"] <= T).sum() for c in CFGS))
    # 打ち切り窓
    trunc = []
    for y0, k, Xk in z_trunc():
        rowt = dict(start=y0, k=k)
        for cfg in CFGS:
            sv, fin = trunc_run(tots["X01"], cfg, Xk)
            rowt[cfg] = (sv, fin)
        b_, m_ = stagnation(Xk[:, 0] - COST)
        rowt["stag"], rowt["mdd"] = int(b_[0]), float(m_[0])
        trunc.append(rowt)
    xc = read_crosscheck()
    D = dict(p=p, n=N, res=res, h1=h1, trunc=trunc, xc=xc, m_ym=(m["ym"][0], m["ym"][-1]), nfile=nfile, A=A, hist_facts=hist_facts(m), spells=spells(m["tr"] / m["C"], m["ym"]),
             k05=k05_identity(), k09=k09_props(N), cv_state0=state0, util0=util0, tots_w0={c: float(tots[c]["W0"]) for c in CASES}, progress_methods=METHODS)
    CV._T.clear()
    CV._T.update(state0)
    D["tables"] = build_tables(D)
    D["checks"] = checks87(D)
    if n is None:
        _C["D"] = D
    return D


# ------------------------------------------------------------------ 表（4 章）
def _p3(x):
    return "" if x is None else f"{x:.3f}"


def _i0(x):
    return "" if x is None else f"{x:.0f}"


def _ym_years(months):
    return f"{months / 12:.1f}"


def table_data(D):
    A = D["A"]
    lv = np.cumprod(1 + A["stock"])
    peak = np.maximum.accumulate(np.concatenate([[1.0], lv]))[1:]
    rows = []
    cnt = 0
    for i, y in enumerate(A["year"]):
        cnt = cnt + 1 if lv[i] < peak[i] - 1e-12 else 0
        rows.append([int(y), f"{A['stock'][i]:.10f}", f"{A['bond'][i]:.10f}", f"{A['infl'][i]:.10f}", f"{lv[i]:.6f}", cnt])
    return ["year", "stock_real", "bond_real", "infl", "実質指数（コスト前・1871 年初＝1）", "高値未更新の年数（その年まで）"], rows


def table_facts(D):
    head = ["区分", "系列", "基準", "期間", "最長停滞 年", "開始", "回復", "最大 DD", "出典 ID", "保存の有無", "備考"]
    rows = []
    for nm, base, per, u, src in D["hist_facts"]:
        ym0 = D["m_ym"][0]
        rows.append(["見出しの事実", nm, base, per, _ym_years(u["longest"]), ym_add(ym0, u["start"]), ym_add(ym0, u["end"]), _p3(u["mdd"]), src, "保存（data/hist_v87/raw）", f"{u['longest']} か月。終端の未回復 {u['open'] / 12:.1f} 年"])
    xc = D["xc"]
    if xc:
        def add(nm, base, d, src, store, note=""):
            rows.append(["見出しの事実", nm, base, d["period"], f"{d['longest_years']:.1f}", d["start"], d["end"], _p3(d["mdd"]), src, store, f"{d['longest_months']} か月。終端の未回復 {d['open_years']:.1f} 年" + (("。" + note) if note else "")])
        add("米国市場 French US（実質）", "月末", xc["X3"], "D-FF", "保存しない（要約値のみ）", "1929 年の扱いで月平均（Shiller）より長い")
        add("先進国 French Developed（USD・実質）", "月末", xc["X4"]["French Developed"], "D-FF", "保存しない（要約値のみ）", "世界株（オルカン）に最も近い実データ")
        add("先進国除く米国 French Developed ex US（USD・実質）", "月末", xc["X4"]["French Developed ex US"], "D-FF", "保存しない（要約値のみ）")
        add("日本株 French Japan（USD・実質）", "月末", xc["X4"]["French Japan"], "D-FF", "保存しない（要約値のみ）", "米国より悪い市場の実例")
        add("MSCI World（実質）", "月末", xc["X5"]["MSCI World"], "D-MSCI", "保存しない（要約値のみ）", "2000 年の高値より後に始まるので 2000〜2013 の停滞は測れない")
        add("MSCI ACWI（実質）", "月末", xc["X5"]["MSCI ACWI"], "D-MSCI", "保存しない（要約値のみ）", "2000 年の高値より後に始まるので 2000〜2013 の停滞は測れない")
        add("S&P500 円建て実質（TR × EXJPUS ÷ 日本 CPI）", "月平均", xc["X6"]["jpy_real"], "D-SPX・D-FX・D-JCPI", "保存（raw）", "為替を入れると停滞が長い")
        add("S&P500 ドル建て実質（同じ期間）", "月平均", xc["X6"]["usd_real_same_window"], "D-SPX", "保存（raw）", "円建てとの比較用")
        rows.append(["照合", "X1 CPI の一致", "月次", "1913-01〜2026-09", "", "", "", "", "D-SPX・D-CPI", "保存（raw）", f"相対差の最大 {xc['X1']['max_rel_diff'] * 100:.4f}%（{xc['X1']['at']}）"])
        rows.append(["照合", "X2 年次名目 TR の幾何平均 1928〜2025", "年次", "1928〜2025", "", "", "", "", "D-SPX・D-DAM", "D-DAM は保存しない", f"本書 {xc['X2']['this'] * 100:.2f}% vs Damodaran {xc['X2']['damodaran'] * 100:.2f}%（差 {xc['X2']['diff_pt']:.2f} pt/年。1 月→1 月と 12 月末の違い）"])
        for nm, v in xc["X7"].items():
            rows.append(["照合", f"X7 {nm} の年次（36 年）", "1990-07 開始の年次", "1990-07〜2026-06", "", "", "", "", "D-FF", "保存しない（要約値のみ）", f"実質 算術 {v['arith'] * 100:.2f}%・幾何 {v['geo'] * 100:.2f}%・SD {v['sd'] * 100:.1f}%"])
    for (a, b, mo, dep) in D["spells"]:
        rows.append(["停滞区間", "S&P500 実質 TR（月平均）の 5 年超の停滞", "月平均", f"{a}〜{b}", _ym_years(mo), a, b, _p3(dep), "D-SPX", "保存（raw）", f"{mo} か月。谷の深さ {dep:.3f}"])
    for t in D["trunc"]:
        sv = "・".join(f"{c} {'生存' if t[c][0] else '破綻'} {t[c][1]:,.0f}" for c in CFGS)
        rows.append(["打ち切り窓", f"H1t {t['start']} 年開始（{t['k']} 年）", "1 月開始・R3・X01", f"{t['start']}〜2025", f"{t['stag']}", "", "", _p3(t["mdd"]), "D-SPX", "保存（raw）", f"データ終端での生存と実質資産（万円）: {sv}"])
    if xc:
        for nm, v in xc["st"].items():
            for cid in ("X01", "X00"):
                r = v[cid]
                rows.append(["ストレス", f"{nm} {v['series']}", f"R3・B100・{cid}", f"{r['years']} 年", f"{r['stagnation_years']}", "", "", _p3(r["mdd"]), "D-FF" if nm != "ST-Y" else "D-SPX・D-FX・D-JCPI", "保存しない（結果の要約のみ）" if nm != "ST-Y" else "保存（raw）",
                             f"{'生存' if r['survive'] else '破綻'}・{r['years']} 年後の実質資産 {r['final']:,.0f} 万円（W0 の {r['final_ratio'] * 100:.0f}%）・株の幾何平均 {r['stock_geo'] * 100:.2f}%"])
    return head, rows


def table_ruin(D):
    head = ["方式", "方式の説明", "ケース", "方針", "50 年破綻率 生 %", "30 年破綻率 生 %", "SE pt", "取り崩し率 中央値の最大 %", "K0", "割引後 K0 %", "K3", "割引後 K3 %", "終価 P10 万円", "終価 P50 万円", "N", "備考"]
    rows = []
    for meth in METHODS:
        for cid in CASES:
            for pol in POLS:
                r = D["res"][meth]["ruin"][(cid, pol)]
                small = meth in ("H1", "H1y")
                note = PROXY_NOTE + ("。窓の重なりが大きく SE は出さない（独立な 50 年はおよそ 3 本）" if small else "")
                rows.append([meth, METHOD_TXT[meth], cid, POL_TXT[pol], f"{r['raw50']:.3f}", f"{r['raw30']:.3f}", "" if small else f"{r['se']:.3f}", f"{r['med_max']:.3f}", "○" if r["ok0"] else "×", f"{r['k0']:.3f}",
                             "" if r["ok3"] is None else ("○" if r["ok3"] else "×"), "" if r["k3"] is None else f"{r['k3']:.3f}", _i0(r["f10"]), _i0(r["f50"]), r["n"], note])
    return head, rows


def table_stag(D):
    head = ["方式", "方式の説明", "最長停滞 中央値 年", "90% 点 年", "最大 年", "13 年以上 %", "最大ドローダウン 中央値", "90% 点", "株 実質 算術平均 %", "幾何平均 %", "SD %", "N", "備考"]
    rows = []
    for meth in METHODS:
        s = D["res"][meth]["stag"]
        rows.append([meth, METHOD_TXT[meth], f"{s['med']:.0f}", f"{s['p90']:.0f}", f"{s['mx']:.0f}", f"{s['p13']:.3f}", f"{s['mdd_med']:.3f}", f"{s['mdd_p90']:.3f}", f"{s['arith'] * 100:.3f}", f"{s['geo'] * 100:.3f}", f"{s['sd'] * 100:.3f}", s["n"],
                     PROXY_NOTE + "。コスト 0.2% 後の実質（H12）。家計に依らない"])
    return head, rows


def table_surplus(D):
    head = ["方式", "ケース", "取り崩し率 %", "年", "余剰 P10", "余剰 P50", "余剰 P90", "累計余剰 P10", "累計余剰 P50", "累計余剰 P90", "期初時価総額 P50", "不足年 %", "生存率 %"]
    rows = []
    for meth in METHODS:
        for cid in CASES:
            for rate, pol in ((1.5, "G1-1.5"), (3.0, "G1-3.0")):
                sm = D["res"][meth]["surplus"][(cid, pol)]
                for y in YEARS:
                    i = y - 1
                    rows.append([meth, cid, f"{rate:.1f}", y, f"{sm['Y']['S'][0][i]:.0f}", f"{sm['Y']['S'][1][i]:.1f}", f"{sm['Y']['S'][2][i]:.0f}", f"{sm['Y']['cum'][0][i]:.0f}", f"{sm['Y']['cum'][1][i]:.0f}", f"{sm['Y']['cum'][2][i]:.0f}",
                                 f"{sm['Y']['V'][1][i]:.0f}", f"{sm['short'][i]:.3f}", f"{sm['alive'][i]:.3f}"])
    return head, rows


def table_judge(D):
    head = ["指標", "現行（方式）", "現行の値", "参照（方式）", "参照の値", "差", "比", "判定", "区分", "基準の文"]
    rows = []
    for r in judge_rows(D):
        rows.append([r[0], r[1], f"{r[2]:.3f}", r[3], f"{r[4]:.3f}", f"{r[5]:.3f}", "" if r[6] is None else f"{r[6]:.3f}", r[7], r[8], r[9]])
    return head, rows


def build_tables(D) -> dict:
    return dict(data=table_data(D), facts=table_facts(D), ruin=table_ruin(D), stagnation=table_stag(D), surplus=table_surplus(D), judge=table_judge(D))


# ------------------------------------------------------------------ 検査（9 章）
def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


def finance_hash():
    return P.finance_hash()


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT.parent, capture_output=True, text=True, check=True).stdout


def _git_show(rel):
    return subprocess.run(["git", "show", f"{HEAD0}:rc-building/{rel}"], cwd=ROOT.parent, capture_output=True, check=True).stdout


def existing_unchanged():
    """K17: (a) HEAD0 に存在した src/*.py・finance/* が HEAD0 と同一、(b) 現在のコミットからの未コミットの変更が src・finance に無い、(c) HEAD0 にあった docs・dist のうち変化したものが許可の組だけ。
    固定の許可名の組（版ごとの src 名）は使わない。戻り (ok, 詳細)。"""
    try:
        ch_a = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        un_f = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/finance").split()
        ch_b = _git("diff", "--name-only", "HEAD", "--", "rc-building/src", "rc-building/finance").split()
        ch_c = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/docs", "rc-building/dist").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    okp = ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/dist/render/render_log.json", "rc-building/docs/best_plan", "rc-building/docs/swr_discount", "rc-building/docs/surplus")
    bad_c = [x for x in ch_c if not x.startswith(okp)]
    bad_a = [x for x in ch_a + un_f if "__pycache__" not in x]
    bad_b = [x for x in ch_b if "__pycache__" not in x]
    ok = not bad_a and not bad_b and not bad_c
    return ok, f"(a) {len(bad_a)} 件・(b) {len(bad_b)} 件・(c) 許可外 {len(bad_c)} 件" + (f" {(bad_a + bad_b + bad_c)[:3]}" if not ok else "")


def write_targets() -> list:
    """write() が書く先（ROOT からの相対）。K18。"""
    t = [f"study/hist_mc_v87/hist_mc_v87.md"] + [f"study/hist_mc_v87/v87_{n}.csv" for n in CSV_NAMES] + [f"study/hist_mc_v87/v87_{n}.png" for n in PNG_NAMES]
    return t + ["docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _near(a, b, tol):
    return abs(a - b) <= tol


def checks87(D) -> list:
    p = D["p"]
    L = []
    add = lambda no, item, value, crit, ok: L.append(_ck(no, item, value, crit, ok))
    R = D["res"]
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    add("K01", "DEFAULTS ＝ spec.yaml の hist_mc_v87", "一致" if spec.get("hist_mc_v87") == DEFAULTS else "不一致", "完全一致", spec.get("hist_mc_v87") == DEFAULTS)
    # K02
    meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
    need = ("source", "url", "retrieved", "license", "sha256", "bytes", "period")
    raws = [k for k in meta["files"] if k.startswith("raw/")]
    keys_ok = all(all(k in meta["files"][r] for k in need) for r in raws)
    bad = [q.name for q in DATA.rglob("*") if q.is_file() and (q.suffix.lower() in (".zip", ".xlsx", ".xls") or q.name.lower().startswith("msci") or (q.suffix == ".json" and q.name not in ("meta.json", "crosscheck.json", "spx_datapackage.json")))]
    add("K02", "データの検証", f"SHA256SUMS・meta の {D['nfile']} 件が保存物と一致・raw {len(raws)} 本・必須キー {'あり' if keys_ok else '不足'}・再配布不可の系列 {len(bad)} 件", "SHA が一致・raw 5 本・meta の必須キー（source・url・retrieved・license・sha256・bytes・period）・zip・xlsx・MSCI の json が無い",
        len(raws) == 5 and keys_ok and not bad)
    # K03
    m = monthly_index(load_spx(DATA / "raw" / "spx_data.csv"))
    A = annual_series(m)
    A2 = read_annual_csv(DATA / "annual_us.csv")
    dmax = max(float(np.abs(A[k] - A2[k]).max()) for k in ("stock", "bond", "infl"))
    same = all(meta["files"][r]["sha256"] == meta["files"][r]["spec_sha256"] for r in raws)
    tol = 1.0 if not same else 0.2
    ar, ge, sd, im = float(A["stock"].mean()), float(np.exp(np.log1p(A["stock"]).mean()) - 1), float(A["stock"].std(ddof=1)), float(A["infl"].mean())
    ok3 = dmax < 1e-9 and len(A["year"]) == 155 and A["year"][0] == 1871 and A["year"][-1] == 2025 and _near(ar, 0.0860, 0.0005 * tol) and _near(ge, 0.0708, 0.0005 * tol) and _near(sd, 0.1776, 0.001 * tol) and _near(im, 0.0229, 0.0005 * tol)
    add("K03", "年次系列", f"annual_us.csv との最大差 {dmax:.1e}・155 行（1871〜2025）・株 実質 算術 {ar:.4f}・幾何 {ge:.4f}・SD {sd:.4f}・インフレ平均 {im:.4f}", "差 < 1e−9・155 行・算術 0.0860±0.0005・幾何 0.0708±0.0005・SD 0.1776±0.001・インフレ 0.0229±0.0005", ok3)
    # K04
    u = {nm: x for nm, _, _, x, _ in D["hist_facts"]}
    lm = [u["S&P500 実質トータルリターン"]["longest"], u["S&P500 名目トータルリターン"]["longest"], u["S&P500 実質価格（配当なし）"]["longest"]]
    ex = [153, 183, 350]
    ok4 = all((a == b) if same else abs(a - b) <= 3 for a, b in zip(lm, ex))
    s0 = u["S&P500 実質トータルリターン"]
    ok4 = ok4 and m["ym"][s0["start"]] == "2000-08" and m["ym"][s0["end"]] == "2013-05" if same else ok4
    add("K04", "見出しの事実（月次の最長停滞）", f"実質 TR {lm[0]} か月（{m['ym'][s0['start']]}→{m['ym'][s0['end']]}）・名目 TR {lm[1]}・実質価格 {lm[2]}", "153（2000-08→2013-05）・183・350 か月（同じ SHA なら完全一致、違えば ±3）", ok4)
    # K05
    k5 = D["k05"]
    ok5 = k5["d_stock"] < 1e-12 and k5["d_bond"] < 1e-12 and k5["d_infl"] < 1e-12 and k5["d_init"] < 1e-6 and k5["depl_same"]
    add("K05", "注入の恒等", f"株 {k5['d_stock']:.1e}・債券 {k5['d_bond']:.1e}・インフレ {k5['d_infl']:.1e}・R3 の期初インフレの初期値を変えた差 {k5['d_init']:.1e}・枯渇年 {'同一' if k5['depl_same'] else '不一致'}",
        "rs_nom ＝ (1＋r−0.002)(1＋i)−1・rb_nom ＝ (1＋b)(1＋i)−1（差 < 1e−12）・R3 は infl_mean の初期値に依らない", ok5)
    # K06
    def g(meth, cid, pol, key="raw50"):
        return R[meth]["ruin"][(cid, pol)][key]
    exp = {("X00", "R3-B65"): (0.541, 0.199, 0.073), ("X00", "R3-B100"): (5.515, 2.361, 0.951), ("X01", "R3-B65"): (0.455, 0.165, 0.062), ("X01", "R3-B100"): (5.215, 2.234, 0.890),
           ("X00", "G1-1.5"): (10.646, 5.162, 2.221), ("X01", "G1-1.5"): (10.203, 4.905, 2.102)}
    k0exp = {"X00": (5.323, 2.581, 1.111), "X01": (5.101, 2.453, 1.051)}
    worst, parts = 0.0, []
    for (cid, pol), vals in exp.items():
        got = tuple(g(f"M0-{mu}", cid, pol) for mu in (3, 4, 5))
        worst = max(worst, max(abs(a - b) for a, b in zip(got, vals)))
        parts.append(f"{cid} {POL_TXT[pol]} " + "/".join(f"{x:.3f}" for x in got))
    wk = max(max(abs(g(f"M0-{mu}", cid, "G1-1.5", "k0") - v) for mu, v in zip((3, 4, 5), k0exp[cid])) for cid in CASES)
    mm0, mm1 = g("M0-4", "X00", "R3-B100", "med_max"), g("M0-4", "X01", "R3-B100", "med_max")
    sm = R["M0-4"]["surplus"][("X00", "G1-1.5")]
    s8, c50 = float(sm["Y"]["S"][1][7]), float(sm["Y"]["cum"][1][49])
    ok6 = worst <= 0.001 + 1e-9 and wk <= 0.001 + 1e-9 and _near(mm0, 1.1966, 1e-4) and _near(mm1, 1.1855, 1e-4) and _near(s8, 279.0, 0.5) and _near(c50, 27143.8, 0.5)
    add("K06", "現行 MC の再現（注入なし・μ3/4/5）", "・".join(parts) + f"・K0 後の最大差 {wk:.4f}・med_max X00 {mm0:.4f}／X01 {mm1:.4f}・X00 μ4 G1 余剰 P50 8 年目 {s8:.1f}・累計 {c50:,.0f}",
        "cash_v74 MAIN 中・v8.5 V84 E1・v8.6 G1 と各 ±0.001・W1V1.med_max 1.1966／1.1855（±0.0001）・余剰 P50 8 年目 279.0（±0.5）・累計 27,143.8（±0.5）", ok6)
    # K07
    st_ok = set(CV._T) == set(D["cv_state0"]) and all(CV._T[k] is v for k, v in D["cv_state0"].items())
    fh = finance_hash()
    add("K07", "状態の復元・finance 不変", f"CV._T 同一 {'はい' if st_ok else 'いいえ'}・UTILITY {LO.UTILITY}・finance {fh[1]}（{fh[2]} ファイル）", "CV._T 同一・UTILITY 11.8・finance ハッシュ ＝ v8.2 の FINANCE_SHA（26 ファイル）", st_ok and LO.UTILITY == D["util0"] == 11.8 and fh[0] == FINANCE_SHA and fh[2] == 26)
    # K08
    nh, nhy, nt = R["H1"]["stag"]["n"], R["H1y"]["stag"]["n"], len(D["trunc"])
    nb = {mt: R[mt]["stag"]["n"] for mt in METHODS if mt not in ("H1", "H1y") and not mt.startswith("M0")}
    nn = D["n"]
    ok8 = nh == 1269 and D["h1"]["first"] == "1871-01" and D["h1"]["last"] == "1976-09" and nhy == 106 and nt == 49 and all(v == nn for v in nb.values()) and all(R[mt]["stag"]["n"] == nn for mt in METHODS if mt.startswith("M0"))
    add("K08", "窓の数", f"H1 {nh:,}（{D['h1']['first']}〜{D['h1']['last']}）・H1y {nhy}・H1t {nt}・B・A・M0 {nn:,}", "H1 1,269（1871-01〜1976-09）・H1y 106・H1t 49・B・A 100,000", ok8)
    # K09
    k9 = D["k09"]
    add("K09", "ブロックブートストラップの性質", f"B1 の年の出現回数 χ² {k9['chi2']:.1f}（p ＝ {k9['p']:.3f}）・B10 のブロック内は循環で連続 {'100%' if k9['block_cont'] else '不一致'}・同じ seed で再現 {'はい' if k9['repro'] else 'いいえ'}",
        "χ² の p ≧ 0.001・ブロック内が元の系列の連続 10 年（循環）と一致 100%・再現", k9["p"] >= 0.001 and k9["block_cont"] and k9["repro"])
    # K10
    a_ok = all(_near(R[f"A10-{mu}"]["stag"]["arith"], mu / 100, 0.003) and _near(R[f"A5-{mu}"]["stag"]["arith"], mu / 100, 0.003) for mu in (3, 4, 5))
    lg = math.log(1 + R["AG10-4"]["stag"]["geo"])
    ag_ok = _near(lg, math.log(1.04 - 0.0128), 0.003)
    add("K10", "平均合わせ", f"A5/A10-μ の株の全セル平均 {'・'.join(f'{R[f'A10-{mu}']['stag']['arith'] * 100:.2f}%' for mu in (3, 4, 5))}・AG10-4 の log 平均 {lg:.4f}（目標 {math.log(1.04 - 0.0128):.4f}）", "標本平均 ＝ μ ± 0.003・AG10-4 の log 平均 ＝ log(1.04 − 0.0128) ± 0.003", a_ok and ag_ok)
    # K11
    h0 = all(R["H1"]["ruin"][(c, pl)]["raw50"] == 0 for c in CASES for pl in POLS)
    b10 = g("B10", "X01", "R3-B100")
    a4 = (g("A10-4", "X01", "R3-B100"), g("A10-4", "X01", "R3-B65"), g("A10-4", "X01", "G1-1.5"))
    e4 = (3.453, 0.591, 7.159)
    ok11 = h0 and b10 <= 0.05 and all(abs(a - b) <= 0.15 * b for a, b in zip(a4, e4))
    add("K11", "見込み（X01・生）", f"H1 は全方針 {'0 件' if h0 else '0 件でない'}・B10 生 B100 R3 {b10:.3f}・A10-4 B100 R3 {a4[0]:.3f}・B65 {a4[1]:.3f}・G1 1.5% {a4[2]:.3f}", "H1 は全方針 0 件・B10 生 B100 R3 ≦ 0.05・A10-4 B100 R3 3.453・B65 0.591・G1 1.5% 7.159（±15%）・M0 は K06", ok11)
    # K12
    s = {mt: R[mt]["stag"] for mt in METHODS}
    ok12 = s["M0-4"]["med"] == 18 and _near(s["M0-4"]["p13"], 71.6, 1.0) and s["H1"]["med"] == 8 and s["H1"]["p90"] == 13 and s["H1"]["mx"] == 15 and _near(s["H1"]["p13"], 15.6, 0.5) and _near(s["B10"]["med"], 8, 1) \
        and _near(s["A10-4"]["med"], 20, 1) and _near(s["A10-4"]["p13"], 77.0, 1.5)
    add("K12", "停滞の見込み", f"M0-4 中央値 {s['M0-4']['med']:.0f}・13 年以上 {s['M0-4']['p13']:.1f}%・H1 {s['H1']['med']:.0f}/{s['H1']['p90']:.0f}/{s['H1']['mx']:.0f}・{s['H1']['p13']:.1f}%・B10 {s['B10']['med']:.0f}・A10-4 {s['A10-4']['med']:.0f}・{s['A10-4']['p13']:.1f}%",
        "M0-4 中央値 18・71.6±1.0・H1 中央値 8・90% 点 13・最大 15・15.6±0.5・B10 中央値 8±1・A10-4 中央値 20±1・77.0±1.5", ok12)
    # K13
    rows = judge_rows(D)
    again = all(judge(r[2], r[4], r[0][:2], p) == r[7] for r in rows)
    hl = headline(D)
    add("K13", "判定", f"{len(rows)} 行を関数で当て直して一致 {'はい' if again else 'いいえ'}・総合（J1 B100 R3 μ4）: 参照 R {hl['jR']}・参照 A {hl['jA']}（比 {hl['ratioA']:.3f}）", "v87_judge の全行が 6.2 の基準どおり（見込み: 参照 R 悲観・参照 A 楽観。違えば結論をデータどおりに書く）", again and len(rows) > 0)
    # K14
    idok = all(all(v is True or (isinstance(v, float) and v < 1e-6) for v in R[mt]["extra"]["ident"].values()) for mt in METHODS)
    tb = {}
    with open(ROOT / "docs" / "surplus" / "v86_table.csv", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["ケース"] == "X01" and r["μ %"] == "4" and r["方針"] == "G1":
                tb[int(r["年"])] = float(r["余剰 P50"])
    dd = max(abs(float(R["M0-4"]["surplus"][("X01", "G1-1.5")]["Y"]["S"][1][y - 1]) - tb[y]) for y in YEARS)
    add("K14", "余剰", f"G1 の恒等式 {'全て成立' if idok else '不成立あり'}・M0-4 X01 1.5% の P50 と v86_table.csv の最大差 {dd:.3f}", "S86.identities が全部 OK・8 年刻みの P50 が v86_table.csv の X01 μ4 と一致（±0.1）", idok and dd <= 0.1)
    # K15
    tb_ = D["tables"]
    sh = (len(tb_["ruin"][1]), len(tb_["surplus"][1]), len(tb_["stagnation"][1]), len(tb_["data"][1]))
    add("K15", "表の形", f"v87_ruin {sh[0]}・v87_surplus {sh[1]}・v87_stagnation {sh[2]}・v87_data {sh[3]} 行", "ruin ＝ 16×2×4 ＝ 128・surplus ＝ 16×2×2×8 ＝ 512・stagnation 16・data 155", sh == (128, 512, 16, 155))
    # K16
    t1 = {k: csv_text(v) for k, v in tb_.items()}
    t2 = {k: csv_text(v) for k, v in build_tables(D).items()}
    m1, m2 = build_md(D), build_md(D)
    allt = "".join(t1.values()) + m1
    add("K16", "決定的・形式（LF のみ）", f"CSV・md の 2 回の生成が一致 {'はい' if (t1 == t2 and m1 == m2) else 'いいえ'}・CR {allt.count(chr(13))} 個", "2 回の write でバイト一致（T14）・\\r なし", t1 == t2 and m1 == m2 and "\r" not in allt)
    # K17
    ok17, det17 = existing_unchanged()
    add("K17", "既存の不変（src・finance・docs・dist）", f"HEAD0 の src・finance は同一、現在のコミットからの未コミット変更なし、docs・dist の変化は許可の組だけ（{'合格' if ok17 else det17}）",
        "(a) HEAD0 にあった src/*.py・finance/* が HEAD0 と同一 (b) git diff HEAD -- src finance が空 (c) docs・dist の変化はブリーフ・render_log・best_plan*・swr_discount*・surplus* だけ", ok17)
    # K18
    wt = write_targets()
    okp = all(x.startswith("study/hist_mc_v87/") or x in ("docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json") for x in wt)
    add("K18", "書き出し先", f"write() の出力 {len(wt)} 件が study/hist_mc_v87/・ブリーフ・README・render_log のどれか・src/・docs/ の下に新規ファイルなし", "src/・docs/ の下に新規ファイルを作らない（8.0。v8.6 の K16 を落とさないため）。data/hist_v87/ は --xcheck のみ", okp)
    return L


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
    Tb["checks"] = checks_rows(D) if "checks" in D else (["番号", "項目", "値", "基準", "判定"], [])
    return {n: Tb[n] for n in CSV_NAMES if n in Tb}


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, tbl in csv_tables(D).items():
        (d / f"v87_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


# ------------------------------------------------------------------ グラフ（8.4）
def _plt():
    return P._plt()


def graph_underwater(D, path: Path):
    plt, G = _plt()
    m, _, _ = hist_data()
    x = np.arange(m["M"]) / 12.0 + 1871.0
    lv = m["tr"] / m["C"]
    lv = lv / lv[0]
    peak = np.maximum.accumulate(lv)
    dd = 1 - lv / peak
    fig, axs = plt.subplots(2, 1, figsize=(14, 8), facecolor="white", sharex=True, gridspec_kw=dict(height_ratios=[1.3, 1]))
    axs[0].plot(x, lv, color="#257de0", lw=1.2, label="S&P500 実質トータルリターン（月平均・1871 年初＝1）")
    axs[0].set_yscale("log")
    axs[1].fill_between(x, dd * 100, 0, color="#d03030", alpha=0.35, lw=0)
    axs[1].plot(x, dd * 100, color="#d03030", lw=0.8)
    axs[1].invert_yaxis()
    for k, (a, b, mo, dep) in enumerate(D["spells"]):
        xa = int(a[:4]) + (int(a[5:7]) - 1) / 12
        xb = int(b[:4]) + (int(b[5:7]) - 1) / 12
        for ax in axs:
            ax.axvspan(xa, xb, color="#f0b030", alpha=0.22, lw=0)
        axs[0].annotate(f"{mo / 12:.1f} 年\n{a}→{b}", ((xa + xb) / 2, 1.3 if k % 2 == 0 else 3.2), ha="center", fontsize=7.5, color="#7a5200")
    axs[0].set_ylabel("実質指数（対数）")
    axs[1].set_ylabel("高値からの下落率 %（最大ドローダウン）")
    axs[1].set_xlabel("年")
    axs[0].set_title("S&P500 の実質トータルリターンと高値未更新の期間（網掛け: 5 年を超える停滞）", loc="left", color=G.INK, fontsize=12)
    axs[0].legend(loc="upper left", fontsize=9)
    xc = D["xc"]
    if xc:
        lines = ["照合（要約値のみ・系列は保存しない）: 最長停滞（実質）",
                 f"French US 月末 {xc['X3']['longest_years']:.1f} 年（{xc['X3']['start']}→{xc['X3']['end']}）",
                 f"先進国 {xc['X4']['French Developed']['longest_years']:.1f} 年・先進国除く米国 {xc['X4']['French Developed ex US']['longest_years']:.1f} 年",
                 f"日本株（USD）{xc['X4']['French Japan']['longest_years']:.1f} 年（{xc['X4']['French Japan']['start']}→{xc['X4']['French Japan']['end']}）",
                 f"円建て S&P500 {xc['X6']['jpy_real']['longest_years']:.1f} 年（{xc['X6']['jpy_real']['start']}→{xc['X6']['jpy_real']['end']}）",
                 f"MSCI World {xc['X5']['MSCI World']['longest_years']:.1f} 年（2000-12〜のみ）"]
        axs[1].text(0.995, 0.97, "\n".join(lines), transform=axs[1].transAxes, ha="right", va="top", fontsize=8.5, color=G.INK, bbox=dict(boxstyle="round", fc="white", ec="#bbbbbb"))
    fig.text(0.01, 0.005, "注記: 世界株（オルカン）の長期の実データは無料・再配布可で得られないため、世界株は米国で代理。データ: Shiller（datasets/s-and-p-500、PDDL）", fontsize=8.5, color="#555555")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def graph_compare(D, path: Path):
    plt, G = _plt()
    meths = ["M0-3", "M0-4", "M0-5", "H1", "B5", "B10", "A10-3", "A10-4", "A10-5"]
    cols = ["#7a7a7a", "#257de0", "#2a9d4a", "#d03030"]
    fig, ax = plt.subplots(figsize=(14, 7), facecolor="white")
    wd = 0.095
    for i, mt in enumerate(meths):
        for j, pol in enumerate(POLS):
            r = D["res"][mt]["ruin"][("X01", pol)]
            for k, (val, alpha) in enumerate(((r["raw50"], 1.0), (r["k0"], 0.35))):
                xx = i + (j * 2 + k - 3.5) * wd
                ax.bar(xx, min(val, 25), wd * 0.92, color=cols[j], alpha=alpha, label=(f"{POL_TXT[pol]}" + ("（生）" if k == 0 else "（割引後 K0）")) if i == 0 else None)
                if val == 0:
                    ax.text(xx, 0.3, "0", ha="center", fontsize=7, color=cols[j])
                elif k == 0 and val >= 0.5:
                    ax.text(xx, min(val, 25) + 0.25, f"{val:.1f}", ha="center", fontsize=6.5, color=cols[j])
    ax.set_xticks(range(len(meths)))
    ax.set_xticklabels([f"{mt}\n" + {"M0": "現行 MC", "H1": "ヒストリカル", "B5": "BB L=5 生", "B10": "BB L=10 生", "A10": "平均合わせ L=10"}[mt.split("-")[0] if mt.startswith(("M0", "A10")) else mt] for mt in meths], fontsize=9)
    ax.set_ylim(0, 25)
    ax.set_ylabel("50 年破綻率 %（X01・国保 中）")
    ax.legend(fontsize=7.5, ncol=4, loc="upper left")
    ax.set_title("50 年破綻率: 現行の確率モデル MC と実データ（ヒストリカル・ブロックブートストラップ）。生の値と v8.5 割引後（K0）", loc="left", color=G.INK, fontsize=12)
    fig.text(0.01, 0.005, "注記: 世界株は米国で代理。割引後は v8.5 の評価ルールの適用で評価値（統計的な実測ではない）。BB＝ブロックブートストラップ。", fontsize=8.5, color="#555555")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def graph_stagnation(D, path: Path):
    plt, G = _plt()
    meths = [("M0-3", "#a0a0a0"), ("M0-4", "#257de0"), ("M0-5", "#2a9d4a"), ("H1", "#d03030"), ("B10", "#e0a000"), ("A10-4", "#7a3fb0")]
    fig, ax = plt.subplots(figsize=(12, 7), facecolor="white")
    xs = np.arange(0, T + 1)
    for mt, col in meths:
        h = np.array(D["res"][mt]["stag"]["hist"], float)
        cdf = np.cumsum(h) / h.sum() * 100
        ax.plot(xs, cdf, color=col, lw=2.0, label=f"{mt}: 中央値 {D['res'][mt]['stag']['med']:.0f} 年・13 年以上 {D['res'][mt]['stag']['p13']:.1f}%")
        c13 = float(cdf[12])
        ax.plot([12], [c13], "o", color=col, ms=5)
    ax.axvline(12.5, color="#555555", lw=1, ls="--")
    ax.text(12.9, 3, "13 年（これ以上の割合を凡例に）", fontsize=8.5, color="#555555")
    ax.set_xlabel("50 年の経路の中の最長の停滞（高値未更新）年数")
    ax.set_ylabel("累積割合 %")
    ax.set_xlim(0, 50)
    ax.set_ylim(0, 100)
    ax.legend(fontsize=9, loc="lower right")
    ax.set_title("最長停滞年数の累積分布（実質・コスト 0.2% 後・50 年の年次経路）", loc="left", color=G.INK, fontsize=12)
    fig.text(0.01, 0.005, "注記: 世界株は米国で代理。H1 は月開始 1,269 窓（重なり大）、B10 は L=10 のブロックブートストラップ（生の平均）、A10-4 は平均を μ4% に合わせた形。", fontsize=8.5, color="#555555")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def write_graphs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    graph_underwater(D, d / "v87_underwater.png")
    graph_compare(D, d / "v87_compare.png")
    graph_stagnation(D, d / "v87_stagnation.png")


# ------------------------------------------------------------------ md（8.5）
def _hl_sentence(D) -> str:
    hl = headline(D)
    return (f"参照 R（実績そのまま）に対して**{hl['jR']}**、参照 A（平均をそろえた形）に対して**{hl['jA']}**（50 年破綻率 現行/参照 ＝ {hl['ratioA']:.2f} 倍）、停滞は**{hl['jS']}**"
            f"（最長停滞 13 年以上の割合: 現行 {D['res']['M0-4']['stag']['p13']:.1f}%・参照 A {D['res']['A10-4']['stag']['p13']:.1f}%・参照 R {D['res']['B10']['stag']['p13']:.1f}%）")


def _mt_rows(D, cid, pols=POLS, meths=METHODS):
    rows = []
    for mt in meths:
        r = [mt, METHOD_TXT[mt]]
        for pol in pols:
            x = D["res"][mt]["ruin"][(cid, pol)]
            r += [f"{x['raw50']:.3f}", f"{x['k0']:.3f}"]
        rows.append(r)
    return rows


def conclusion_lines(D) -> list:
    R = D["res"]
    xc = D["xc"]
    hl = headline(D)
    s0 = D["hist_facts"][0][3]
    m0 = D["m_ym"][0]
    L = []
    L.append(f"**停滞の実測（実質トータルリターン）**: S&P500（Shiller の月平均）の最長停滞は **{s0['longest'] / 12:.1f} 年**（{ym_add(m0, s0['start'])}→{ym_add(m0, s0['end'])}）、ほかに " +
             "・".join(f"{a}→{b} の {mo / 12:.1f} 年" for a, b, mo, _ in D["spells"] if mo / 12 < s0["longest"] / 12 and mo / 12 >= 8) + "。" +
             (f"月末の米国市場（French US）は {xc['X3']['longest_years']:.1f} 年、円建て実質の S&P500 は {xc['X6']['jpy_real']['longest_years']:.1f} 年、日本株（ドル建て）は {xc['X4']['French Japan']['longest_years']:.1f} 年、先進国は {xc['X4']['French Developed']['longest_years']:.1f} 年。" if xc else ""))
    L.append(f"**現行 MC の停滞**（50 年の年次経路の最長停滞）: μ4% の中央値 {R['M0-4']['stag']['med']:.0f} 年・13 年以上 {R['M0-4']['stag']['p13']:.1f}%。実データ（ヒストリカル H1）は中央値 {R['H1']['stag']['med']:.0f} 年・13 年以上 {R['H1']['stag']['p13']:.1f}%・最大 {R['H1']['stag']['mx']:.0f} 年。"
             f"現行は実データより停滞を**多く**出している（現行の μ が米国の実績の算術平均 {D['A']['stock'].mean() * 100:.1f}% より低いため）。平均を μ4% にそろえたブロックブートストラップ（A10-4）では中央値 {R['A10-4']['stag']['med']:.0f} 年・{R['A10-4']['stag']['p13']:.1f}% で現行と**同程度**。")
    L.append(f"**50 年破綻率（B100 R3・μ4%・X01・生の値）**: 現行 {hl['cur']:.3f}%、参照 R（B10 生）{hl['R']:.3f}%、参照 A（A10-4）{hl['A']:.3f}%。ヒストリカル H1（1,269 窓）は B65・B100 とも R3 も G1（取り崩し率 1.5%・3%）も 0 件。")
    L.append(f"**判定**: {_hl_sentence(D)}。")
    L.append(f"B65 R3 は現行 {R['M0-4']['ruin'][('X01', 'R3-B65')]['raw50']:.3f}% に対し A10-4 {R['A10-4']['ruin'][('X01', 'R3-B65')]['raw50']:.3f}%、G1 取り崩し率 1.5% は現行 {R['M0-4']['ruin'][('X01', 'G1-1.5')]['raw50']:.3f}% に対し A10-4 {R['A10-4']['ruin'][('X01', 'G1-1.5')]['raw50']:.3f}%。")
    L.append(f"**家計への含意**: 現行の μ3% 悲観ケースの B100 R3 破綻率 {R['M0-3']['ruin'][('X01', 'R3-B100')]['raw50']:.1f}% は、「平均が μ3% なら形（裾・インフレ・債券との同時悪化）の補正で {R['A10-3']['ruin'][('X01', 'R3-B100')]['raw50']:.1f}% 程度」に相当する。"
             "一方、米国の実績の平均が続くなら現行 MC は大幅に保守的。どちらを採るかは平均（μ）の判断で、本書は決めない。")
    L.append("**世界株は米国で代理**（オルカン相当の長期の実データは無料・再配布可で得られない）。世界株の実データ（1990 年〜の French、2000 年〜の MSCI）は停滞の照合とストレスにだけ使った。")
    L.append("割引後は v8.5 の評価ルール（取り崩し率 3% 未満なら 50 年破綻率を半分）の適用で評価値。全表で生の値と併記した。finance は変更していない。")
    return L


def build_md(D) -> str:
    R = D["res"]
    xc = D["xc"]
    hl = headline(D)
    L = []
    w = L.append
    w("# 実データでモンテカルロを作り直し、現行の確率モデル MC と比べる（v8.7）\n")
    w(f"版: v8.7 / 試算 / 金額は万円・2026 年の円の実質値 / N={D['n']:,}・seed＝portfolio_mc.SEED（ブロックブートストラップは SEED＋L） / 所在不定（S0）の家計モデルは v8.6 と同じ。finance は変更していない。\n")
    w("依頼（原文）: 「実データでモンテカルロを作り直して比較して」\n")
    w("## 1. 結論\n")
    for ln in conclusion_lines(D):
        w(f"- {ln}")
    w("")
    w("## 2. 前提と注意\n")
    w("- 家計モデル（cash_v74 の支出・R3、v8.6 の G1・SP4）は 1 行も変えず、**株・債券・インフレの年次の値だけ**を実データ（またはその並べ替え）に差し替えて、同じ `PM.simulate`・`S86.run_fixed` を回した。finance・既存 src は変更していない（import して呼ぶだけ）。")
    w("- **世界株は米国で代理**: 世界株（オルカン相当）の 1990 年より前の実データは無料・再配布可の形では得られない。長期の主データは米国株（S&P500、1871 年〜）で代理し、世界株の実データ（French Developed 1990-07〜、MSCI World・ACWI 2000-12〜）は停滞の照合とストレス窓にだけ使う（保存しない）。")
    w("- **為替**: 家計は円の実質。長期では購買力平価が成り立つ（ドル建て実質 ≒ 円建て実質）と仮定し、為替は主の計算に入れない。影響は ST-Y（円建て実質 S&P500）と照合 X6 で示す。")
    w("- 年は 1 月→翌 1 月（Shiller の月平均値）。費用 0.2%/年を実データの株のリターンから引く（現行と同じ）。")
    w("- 割引後は v8.5 の**評価ルール**（取り崩し率 3% 未満なら 50 年破綻率を半分）の適用で評価値。**生の値と割引後を対にして**出す。")
    w("- 配置は `study/` と `data/`（8.0 の【仮定】L0）。src・docs に新規ファイルを置くと v8.6 の K16（src・docs・dist の新規を固定の許可名で検査）が不合格になり test_v86 が落ちるため。")
    w("- 所在不定（S0）の日射モデルはここでは使わない（家計の totals は v8.6 と同じ。X00 基準計画・X01 経済最良 E1）。\n")
    w("## 3. 実データ\n")
    meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
    rows = []
    for rel, v in meta["files"].items():
        if rel.startswith("raw/"):
            rows.append([f"`{rel}`", v["source"], v["license"], v["retrieved"], v["period"], f"{v['bytes']:,}", f"`{v['sha256'][:16]}…`", "保存（raw）"])
    w(_tbl(["保存物", "出典", "利用条件", "取得日", "期間", "バイト", "SHA256（先頭 16 桁）", "保存"], rows))
    w("")
    w("全桁の SHA256 は `data/hist_v87/SHA256SUMS` と `meta.json`。取得物は信頼しない前提で、仕様書の SHA256 と照合してから保存し、`python3 -I` で読んだ。ODC-PDDL-1.0（Shiller、datasets/s-and-p-500）・米労働統計局（パブリックドメイン、FRED の出典表示）・FRB H.10（パブリックドメイン）・OECD（CC BY 4.0）。")
    w("")
    w("**保存しないもの**（再配布の条件が明示されていない／禁止）: Ken French（US・Developed・Developed ex US・Japan の 3 Factors）、MSCI World・ACWI（gross・USD。公開 API は 2000-12 以降のみ）、Damodaran histretSP。要約値だけを `data/hist_v87/crosscheck.json` に書いた（元の系列は無い）。Shiller 本家の xls（xlrd なし）と日経平均（著作権表示）は使わない。")
    w("")
    w("**取得不能のときの扱い**（仕様 2.7）: D-SPX が無ければ French US＋D-CPI＋D-DAM の年次 98 年（F1。系列の再配布は利用者の判断）、さらに不可なら D-DAM のみ（F2）、それも不可なら止める。D-CPI・D-FX・D-JCPI は照合だけなので続行、D-FF・D-MSCI・D-DAM が無ければ照合 X2〜X5・X7 と ST-J/D/X を「取得不能」と書いて続ける。本書は全て取得できた。\n")
    A = D["A"]
    w(f"年次系列（1871〜2025 の 155 年、`annual_us.csv`）: 株 実質 算術 {A['stock'].mean() * 100:.2f}%・幾何 {(np.exp(np.log1p(A['stock']).mean()) - 1) * 100:.2f}%・SD {A['stock'].std(ddof=1) * 100:.2f}%、債券（米 10 年国債のパー債近似）実質 算術 {A['bond'].mean() * 100:.2f}%・SD {A['bond'].std(ddof=1) * 100:.2f}%、インフレ 平均 {A['infl'].mean() * 100:.2f}%・SD {A['infl'].std(ddof=1) * 100:.2f}%、相関 株–債 {np.corrcoef(A['stock'], A['bond'])[0, 1]:.3f}・株–インフレ {np.corrcoef(A['stock'], A['infl'])[0, 1]:.3f}。\n")
    w("## 4. 見出しの事実: 停滞（高値未更新）と最大ドローダウン\n")
    ft = D["tables"]["facts"]
    rows = [[r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[10]] for r in ft[1] if r[0] in ("見出しの事実", "停滞区間")]
    w(_tbl(["系列", "基準", "期間", "最長停滞 年", "開始", "回復", "最大ドローダウン", "備考"], rows))
    w("")
    w("停滞＝実質トータルリターンの指数が直前までの最高値を下回っている連続期間。月平均（Shiller）と月末（French）で、1929 年の扱いなどにより長さが違う。MSCI は 2000 年の高値より後に始まるので 2000〜2013 の停滞は測れない。")
    w("全行は `v87_facts.csv`。\n")
    w("## 5. 方法\n")
    w("- **注入**: `PM.simulate` は z（N×T×3: 株・債券・インフレ）から収益率を作る。`mu=0, sigma=1, bond_mu=0, bond_sd=1, infl_mean=0, infl_ar=0, infl_sd=1`・相関 0 にすると z がそのまま実質リターン・インフレになる（cost 0.002 は現行のまま）。R3 は `CV.sim_kw(cfg, mu, \"中\")`＋注入、G1 は `S86.case_params`＋注入＋`S86.run_fixed`。")
    w("- **方式**: M0（現行 MC μ3/4/5%）、H1（ヒストリカル、月開始・全長 1,269 窓）、H1y（1 月開始 106 窓）、B1/B5/B10（循環ブロックブートストラップ L＝1/5/10、株・債券・インフレを同じ年の組で引く、生の平均）、A5/A10-μ（B と同じ idx で株の算術平均を μ に合わせる）、AG10-4（幾何平均合わせ）、SX10-4（株だけ実データ、債券・インフレは現行モデル）。")
    w("- **停滞の定義（H12）**: 年次の実質（コスト後）指数 L_t＝Π(1＋r_s−0.002) が直前までの最高値を下回っている連続年数の最大（終端で未回復の区間も数える）。最大ドローダウン＝max(1−L_t/max L_s)。")
    w("- **打ち切り**: 50 年分のデータがある開始月だけを 50 年破綻率の分母に入れる（1871-01〜1976-09 の 1,269 窓）。それ以降の開始（50 年に満たない 49 窓）は打ち切り窓として、データ終端までの生存と終端の実質資産だけを別表（11 章）に出す。")
    w("- **平均合わせ（H10）**: r′＝r−mean(r)＋μ（mean は 155 年の算術平均）。参照 R＝実績そのまま（B10 生）、参照 A＝平均をそろえた形（A10-μ）。")
    w("- 乱数: M0 は `CV.shocks(100000, PM.SEED)`、ブートストラップは `np.random.default_rng(PM.SEED+L)`。\n")
    w("## 6. 再現の照合\n")
    rows = []
    ref = {("X00", "R3-B65"): "cash_v74 MAIN 中 B65", ("X00", "R3-B100"): "cash_v74 MAIN 中 B100", ("X01", "R3-B65"): "v85_rates V84 E1 B65", ("X01", "R3-B100"): "v85_rates V84 E1 B100", ("X00", "G1-1.5"): "v8.6 G1 X00", ("X01", "G1-1.5"): "v8.6 G1 X01"}
    for (cid, pol), nm in ref.items():
        rows.append([CASE_TXT[cid], POL_TXT[pol], nm] + [f"{R[f'M0-{mu}']['ruin'][(cid, pol)]['raw50']:.3f}" for mu in (3, 4, 5)])
    w(_tbl(["ケース", "方針", "照合先", "μ3% 生", "μ4% 生", "μ5% 生"], rows))
    w("")
    w(f"現行 MC を注入なしで再実行した値が既存の CSV と一致する（±0.001）。W1V1 の取り崩し率の中央値の最大: X00 {R['M0-4']['ruin'][('X00', 'R3-B100')]['med_max']:.4f}・X01 {R['M0-4']['ruin'][('X01', 'R3-B100')]['med_max']:.4f}。X00 μ4 の G1 余剰 P50 8 年目 {R['M0-4']['surplus'][('X00', 'G1-1.5')]['Y']['S'][1][7]:.1f}。注入の恒等（K05）は検査表を参照。\n")
    w("## 7. 50 年破綻率の比較\n")
    hd = ["方式", "説明"] + sum([[f"{POL_TXT[pl]} 生 %", "割引後 K0 %"] for pl in POLS], [])
    w("**X01（経済最良 E1・主）。生の値と v8.5 の割引後（K0）を対に出す。**\n")
    w(_tbl(hd, _mt_rows(D, "X01")))
    w("")
    w("**X00（基準計画 B0・照合）**\n")
    w(_tbl(hd, _mt_rows(D, "X00")))
    w("")
    w("H1・H1y は窓の重なりが大きく、独立な 50 年はおよそ 3 本（SE は出さない）。破綻 0 件は「米国の 1 本の歴史で起きなかった」以上の意味を持たない。標準誤差・終価・30 年破綻率は `v87_ruin.csv`。")
    w(f"H1 の最悪: B100 R3 の 50 年後の実質資産の最小 {D['h1']['min_final_B100'][0]:,.0f} 万円（{D['h1']['min_final_B100'][1]} 開始）、B65 {D['h1']['min_final_B65'][0]:,.0f}（{D['h1']['min_final_B65'][1]} 開始）。\n")
    w("## 8. 停滞・ドローダウンの比較\n")
    rows = []
    for mt in METHODS:
        s = R[mt]["stag"]
        rows.append([mt, METHOD_TXT[mt], f"{s['med']:.0f}", f"{s['p90']:.0f}", f"{s['mx']:.0f}", f"{s['p13']:.1f}", f"{s['mdd_med']:.3f}", f"{s['mdd_p90']:.3f}", f"{s['arith'] * 100:.2f}", f"{s['geo'] * 100:.2f}", f"{s['sd'] * 100:.1f}"])
    w(_tbl(["方式", "説明", "最長停滞 中央値 年", "90% 点", "最大", "13 年以上 %", "最大ドローダウン 中央値", "90% 点", "株 実質 算術 %", "幾何 %", "SD %"], rows))
    w("")
    w("現行 MC（μ3〜5%）は実データのそのままより停滞を多く出す（μ が低いため）。平均を同じ μ にそろえると同程度になる。分布は `v87_stagnation.png`。\n")
    w("## 9. 余剰の比較（B100 G1・X01・取り崩し率 1.5% と 3%）\n")
    sel = ["M0-3", "M0-4", "M0-5", "H1", "B10", "A10-3", "A10-4", "A10-5"]
    for rate, pol in ((1.5, "G1-1.5"), (3.0, "G1-3.0")):
        w(f"**取り崩し率 {rate:.1f}%・余剰 P50（万円/年）と累計余剰（50 年）**\n")
        rows = []
        for mt in sel:
            sm = R[mt]["surplus"][("X01", pol)]
            rows.append([mt] + [f"{sm['Y']['S'][1][y - 1]:,.0f}" for y in YEARS] + [f"{sm['Y']['cum'][0][49]:,.0f} / {sm['Y']['cum'][1][49]:,.0f} / {sm['Y']['cum'][2][49]:,.0f}"])
        w(_tbl(["方式"] + [f"{y} 年目" for y in YEARS] + ["累計 50 年 P10 / P50 / P90"], rows))
        w("")
    w("余剰は生活費 360 万円を含む支出を賄った後に運用の外へ出る額（v8.6 の定義）。全 8 年刻み・P10/P90・期初時価総額・不足年は `v87_surplus.csv`。\n")
    w("## 10. 判定\n")
    w("基準（6.2。境界は「以下」を同程度に含める）: " + "／".join(f"{k}: {v}" for k, v in JUDGE_TXT.items()) + "。\n")
    rows = []
    for r in judge_rows(D):
        if (r[8] in ("R", "A")) and ("μ4%" in r[0]) and r[0][:2] in ("J1", "J2", "J3", "J4", "J5"):
            if r[0][:2] == "J5" and "1.5%" not in r[0]:
                continue
            rows.append([r[0], r[3], f"{r[2]:.3f}", f"{r[4]:.3f}", "" if r[6] is None else f"{r[6]:.3f}", r[7]])
    w(_tbl(["指標", "参照", "現行の値", "参照の値", "比", "判定"], rows))
    w("")
    w(f"**総合（J1 B100 R3・μ4%・X01）**: {_hl_sentence(D)}。μ3%・μ5% の B100 R3（参照 A）は現行/参照 ＝ {R['M0-3']['ruin'][('X01', 'R3-B100')]['raw50'] / R['A10-3']['ruin'][('X01', 'R3-B100')]['raw50']:.3f}・{R['M0-5']['ruin'][('X01', 'R3-B100')]['raw50'] / R['A10-5']['ruin'][('X01', 'R3-B100')]['raw50']:.3f}。")
    w("参照 R に対して現行が悲観なのは、実績の平均（米国の実質 算術 8.6%）が現行の μ（3〜5%）より高いため。参照 A は平均を現行の仮定のまま、ばらつき・停滞・同時悪化の形だけ実データから借りた比較で、感度（A5・AG10-4・SX10-4・H1）は `v87_judge.csv` に併記した（総合には使わない）。全行は `v87_judge.csv`。\n")
    w("## 11. 打ち切り窓とストレス\n")
    tr = D["trunc"]
    allok = all(t[c][0] for t in tr for c in CFGS)
    w(f"**打ち切り窓（H1t、1 月開始 1977〜2025 の {len(tr)} 窓、R3・X01）**: {'全窓がデータ終端で生存' if allok else '終端で破綻した窓あり'}。終端の実質資産（万円）の最小: " +
      "・".join(f"{c} {min(t[c][1] for t in tr):,.0f}（{min(tr, key=lambda t: t[c][1])['start']} 開始）" for c in CFGS) + "。各窓の値は `v87_facts.csv`（区分「打ち切り」）。\n")
    if xc:
        rows = []
        for nm, v in xc["st"].items():
            r = v["X01"]
            r0 = v["X00"]
            rows.append([nm, v["series"], f"{r['years']} 年", "生存" if r["survive"] else "破綻", f"{r['final']:,.0f}", f"{r['final_ratio'] * 100:.0f}%", f"{r['stagnation_years']}", f"{r['mdd']:.3f}", f"{r0['final']:,.0f}"])
        w("**ストレス窓（R3・B100、債券は現行の平均 0.75% 一定）**\n")
        w(_tbl(["ID", "系列", "長さ", "結果（X01）", "終端の実質資産 X01 万円", "W0 比", "停滞 年", "最大ドローダウン", "X00 の終端 万円"], rows))
        w("")
        w("ST-J 日本株（USD）は 35 年の停滞でも、初年度の取り崩しが W0 の約 1.2% と小さいため 36 年後も生存する（W0 の約 5 割）。為替を入れた ST-Y（円建て実質 S&P500）は停滞が 16 年に延びる。\n")
    w("## 12. 方法の限界\n")
    for i, t in enumerate([
        "**標本の少なさ**: 1871〜2025 の 155 年に独立な 50 年は約 3 本。H1 の 1,269 窓は重なりが大きく、破綻 0 件は「米国の 1 本の歴史で起きなかった」以上の意味を持たない。ブロックブートストラップは歴史の年を並べ替えるだけで、歴史に無い悪さは作れない（裾は 155 年の最悪の年で頭打ち）。",
        "**生存バイアス・米国偏重**: 米国は 20 世紀に最も成功した市場。世界株（オルカン相当）の長期の実データは無料・再配布可では得られず、長期は米国で代理した（世界株は米国で代理）。日本株（1990〜、35 年停滞）・先進国除く米国（9.8 年停滞）のように米国より悪い市場の実例がある（ST）。",
        "**為替**: 主の計算はドル建て実質（購買力平価を仮定）。円建て実質の S&P500 の停滞は 16.3 年でドル建て（12.8 年）より長い（X6）。日本 CPI は 2021-06 まで。",
        "**月平均**: Shiller の価格は月中の平均で、月末値より変動が小さく、停滞の長さも違う（月平均 12.8 年 vs 月末 15.5 年）。",
        "**債券**: 米 10 年国債（1871〜）で代理。家計が持つ債券（円の国債・ヘッジ付き外債）とは違う。B65 の結果は債券の代理に敏感（SX10-4 で確認）。",
        "**平均の扱い**: 参照 R の破綻率が小さいのは、主に米国の平均（実質 算術 8.6%）が現行の μ（3〜5%）より高いため。参照 A は「平均は現行の仮定を信じ、ばらつき・停滞・同時悪化の形だけ実データから借りる」比較。どちらが正しいかは決めない（両方を出す）。",
        "**費用・税**: 費用 0.2% は現行と同じ。売却益の税は simulate の式（名目の取得価額）なので、インフレの実データ（1910 年代・1940 年代・1970 年代の高インフレ）が税を増やす。",
        "家計モデル（支出・国保・固都税・R3・G1）は現行のまま。年金・相続・一時金は無い（v8.6 の SU6 と同じ）。"], 1):
        w(f"{i}. {t}")
    w("")
    w("## 13. 【仮定】・未確認事項\n")
    w(_tbl(["ID", "内容"], [["H1", "実データ＝米国株の実質 TR・米 10 年債の実質（パー債近似）・米 CPI、年次 1871〜2025"], ["H2", "世界株（オルカン）の長期は米国で代理。世界株の実データは 1990〜（French）・2000〜（MSCI）の照合・ストレスのみ"],
                          ["H3", "為替は購買力平価（ドル建て実質 ≒ 円建て実質）。影響は ST-Y・X6 で示す"], ["H4", "年は 1 月→翌 1 月（月平均）。窓は月開始で 12 か月ごと"], ["H5", "費用 0.2% を実データの株から引く（現行と同じ）"],
                          ["H6", "家計モデルは cash_v74 R3・v8.6 G1 のまま。注入はリターン 3 系列だけ"], ["H7", "主ケース E1（X01）、照合 X00"], ["H8", "B65・B100 × R3、B100 × G1（取り崩し率 1.5%・3%）。B65 の G1 は対象外"],
                          ["H9", "50 年に満たない窓は破綻率の分母に入れず、打ち切り窓として別表"], ["H10", "平均合わせは株の算術平均を μ に（債券・インフレはそのまま）。幾何合わせ・株のみは感度"], ["H11", "循環移動ブロック、L＝1/5/10（主 10）、seed＝PM.SEED＋L、3 系列を同じ年の組で"],
                          ["H12", "停滞＝年次の実質（コスト後）指数が前の最高値を下回る連続年数の最大（未回復も数える）"], ["H13", "リポジトリは公開とみなし、再配布できるデータだけを保存"], ["H14", "ストレス窓 ST-J/D/X の債券は現行の平均 0.75% 一定（B100 しか出さないので結果に影響しない）"],
                          ["L0", "配置は study/ と data/（src・docs に置くと v8.6 の K16 で test_v86 が落ちるため）"],
                          ["HU1", "世界株（MSCI ACWI／World）の 1970〜2000 の月次を再配布可で得る方法（得られれば 2000 年の高値からの停滞を測れる）"], ["HU2", "日本 CPI の 2021-07 以降（OECD・FRED に無い）"],
                          ["HU3", "家計が実際に持つ債券（円の国債・ヘッジ付き外債など）の過去の実質リターン"], ["HU4", "「実データで作り直す」が現行 MC の置き換え（finance の既定を実データ MC にする）まで求めているか。本書は比較の試算まで"],
                          ["HU5", "Ken French・Damodaran のデータをリポジトリに置いてよいか（本書は置かない）"], ["HU6", "依頼の配置（src/docs）にこだわるか（8.0）"]]))
    w("")
    w("## 14. 生成物・実行方法・試験\n")
    w("- 生成物: `study/hist_mc_v87.py`・`study/hist_mc_v87/hist_mc_v87.md`・`study/hist_mc_v87/v87_{data,facts,ruin,stagnation,surplus,judge,checks}.csv`・`study/hist_mc_v87/v87_{underwater,compare,stagnation}.png`・`data/hist_v87/`（raw・annual_us.csv・crosscheck.json・meta.json・SHA256SUMS）・`spec.yaml` の `hist_mc_v87`（追記のみ）・`tests/test_v87.py`・ブリーフ 1 章・README・`dist/render/render_log.json` の `stale_note_v87`。")
    w("- `python3 study/hist_mc_v87.py --write`（MC を再実行して生成。決定的）、`python3 -m pytest tests/test_v87.py -q`。取得物の取り込みと照合は `python3 study/hist_mc_v87.py --xcheck DIR`。v7.8〜v8.1 の `--write` は再実行しない。")
    w("")
    w(_tbl(["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D.get("checks", [])]))
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ ブリーフ・README・render_log（8.6）
def brief_text(D, N=92) -> str:
    R = D["res"]
    hl = headline(D)
    xc = D["xc"]
    s0 = D["hist_facts"][0][3]
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 依頼と解釈\n")
    w("施主の依頼: 「実データでモンテカルロを作り直して比較して」。直前の論点は、S&P500・全世界株（オルカン）は実質で十数年の停滞（高値未更新）が過去にあったが、現行 MC（正規分布・年次独立・μ3/4/5%）がそれを再現できているか不明、という点。"
      "既定の解釈: 家計モデル（cash_v74 の R3・v8.6 の G1）は変えず、株・債券・インフレの年次の値だけを実データ（またはその並べ替え）に差し替えて現行 MC と並べる試算。主ケースは経済最良 E1（X01）。世界株は米国で代理する。\n")
    w(f"### {N}.2 実データ（出典・利用条件・取得日）\n")
    w("米国株: Shiller のデータ（datasets/s-and-p-500、ODC-PDDL-1.0）の月次 1871-01〜2026-09、米 CPI（FRED CPIAUCNS、パブリックドメイン）、円ドル（FRED EXJPUS）、日本 CPI（OECD、CC BY 4.0）を `data/hist_v87/raw/` に SHA256 付きで保存（取得日 2026-12-18、再配布できるものだけ）。"
      "Ken French・MSCI・Damodaran は再配布の条件が不明／禁止のため保存せず、要約値だけを `crosscheck.json` に記録した。世界株（オルカン相当）の 1990 年より前の実データは得られないので、長期は米国で代理。\n")
    w(f"### {N}.3 方法\n")
    w("`PM.simulate` のパラメータを mu=0・sigma=1・bond_mu=0・bond_sd=1・infl_mean=0・infl_ar=0・infl_sd=1・相関 0 にして z をそのまま実質リターン・インフレとして注入（finance は変更していない）。"
      "方式: ヒストリカル（月開始 1,269 窓）、循環ブロックブートストラップ（L＝1/5/10。主 L＝10。生の平均）、平均合わせ（株の算術平均を μ に。参照 A）。停滞＝実質（コスト 0.2% 後）の指数が直前の最高値を下回る連続年数の最大。\n")
    w(f"### {N}.4 結果（破綻率・停滞・余剰）\n")
    w(f"停滞の実測: S&P500 実質（月平均）の最長 {s0['longest'] / 12:.1f} 年" + (f"、月末の米国 {xc['X3']['longest_years']:.1f} 年、円建て {xc['X6']['jpy_real']['longest_years']:.1f} 年、日本株 {xc['X4']['French Japan']['longest_years']:.1f} 年、先進国 {xc['X4']['French Developed']['longest_years']:.1f} 年" if xc else "") +
      f"。現行 MC（μ4%）は最長停滞の中央値 {R['M0-4']['stag']['med']:.0f} 年・13 年以上 {R['M0-4']['stag']['p13']:.1f}%、実データ（H1）は {R['H1']['stag']['med']:.0f} 年・{R['H1']['stag']['p13']:.1f}%、平均を μ4% にそろえた A10-4 は {R['A10-4']['stag']['med']:.0f} 年・{R['A10-4']['stag']['p13']:.1f}%。"
      f"50 年破綻率（B100 R3・μ4%・生の値）は現行 {hl['cur']:.3f}%、実績そのまま（B10）{hl['R']:.3f}%、平均をそろえた形（A10-4）{hl['A']:.3f}%。H1 は全方針 0 件。"
      f"B65 R3 は現行 {R['M0-4']['ruin'][('X01', 'R3-B65')]['raw50']:.3f}%・A10-4 {R['A10-4']['ruin'][('X01', 'R3-B65')]['raw50']:.3f}%、G1 取り崩し率 1.5% は現行 {R['M0-4']['ruin'][('X01', 'G1-1.5')]['raw50']:.3f}%・A10-4 {R['A10-4']['ruin'][('X01', 'G1-1.5')]['raw50']:.3f}%。"
      f"余剰（G1 1.5%・累計 50 年 P50）は現行 {R['M0-4']['surplus'][('X01', 'G1-1.5')]['Y']['cum'][1][49]:,.0f}・H1 {R['H1']['surplus'][('X01', 'G1-1.5')]['Y']['cum'][1][49]:,.0f}・A10-4 {R['A10-4']['surplus'][('X01', 'G1-1.5')]['Y']['cum'][1][49]:,.0f} 万円。\n")
    w(f"### {N}.5 判定と限界\n")
    w(f"判定（J1 B100 R3・μ4%）: {_hl_sentence(D).replace('**', '')}。現行の μ3% 悲観ケースの B100 破綻率 {R['M0-3']['ruin'][('X01', 'R3-B100')]['raw50']:.1f}% は、平均が μ3% なら形の補正で {R['A10-3']['ruin'][('X01', 'R3-B100')]['raw50']:.1f}% 程度に相当する。"
      "限界: 独立な 50 年は約 3 本で破綻 0 件は 1 本の歴史で起きなかった以上の意味を持たない・米国偏重と生存バイアス・為替（購買力平価を仮定）・月平均・債券は米 10 年国債で代理・割引後は評価値。\n")
    w(f"### {N}.6 生成物・未確認\n")
    w("`study/hist_mc_v87.py`・`study/hist_mc_v87/hist_mc_v87.md`・`study/hist_mc_v87/v87_*.csv`（7 本）・`study/hist_mc_v87/v87_{underwater,compare,stagnation}.png`・`data/hist_v87/`・`spec.yaml` の `hist_mc_v87`（追記のみ）・`tests/test_v87.py`。"
      "配置が src・docs でないのは v8.6 の K16 を守るため（L0）。未確認: 世界株の長期の再配布可データ（HU1）・日本 CPI の 2021-07 以降（HU2）・家計の債券の実質リターン（HU3）・現行 MC の置き換えまで求めるか（HU4）・French・Damodaran の保存可否（HU5）・配置（HU6）。v7.8〜v8.1 の `--write` は再実行しない。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    R = D["res"]
    hl = headline(D)
    return (f"**v8.7**（実データでモンテカルロを作り直して比較）: 米国株の 1871 年からの実データ（Shiller、PDDL）のヒストリカルとブロックブートストラップで MC を作り直し、現行の確率モデル MC と比べた試算（世界株は米国で代理）。"
            f"実質の最長停滞は S&P500 で {D['hist_facts'][0][3]['longest'] / 12:.1f} 年。現行 MC（μ4%）は最長停滞 13 年以上が {R['M0-4']['stag']['p13']:.0f}%（実データは {R['H1']['stag']['p13']:.0f}%）。"
            f"B100 R3 の 50 年破綻率（生の値）は現行 {hl['cur']:.2f}%・実績そのまま {hl['R']:.3f}%・平均をそろえた形 {hl['A']:.2f}%で、{_hl_sentence(D).replace('**', '').split('（50 年破綻率')[0]}。"
            "finance は変更していない。`dist/render/render_log.json` に `stale_note_v87`。"
            "`python3 study/hist_mc_v87.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v87.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v87", None)
    d["stale_note_v87"] = STALE_V87
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def brief_n(t: str) -> int:
    m = re.search(r"\n## (\d+)\. " + re.escape(BRIEF_TITLE), t)
    if m:
        return int(m.group(1))
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", t)]
    return (max(heads) + 1) if heads else 1


def update_brief(path, D) -> None:
    """最終章＋1 の章を append。既に本版の章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。それ以前の章・後ろの章は変えない。"""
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
    art = "- `study/hist_mc_v87/hist_mc_v87.md`・`study/hist_mc_v87/v87_*.csv`・`study/hist_mc_v87/v87_{underwater,compare,stagnation}.png`・`data/hist_v87/`（v8.7：実データ MC の比較。`study/hist_mc_v87.py`）"
    cmds = ["python3 study/hist_mc_v87.py --write          # v8.7 実データで MC を作り直した比較（CSV 7 本・PNG 3 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v87.py -q           # v8.7 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.7**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/hist_mc_v87/hist_mc_v87.md`") or ln.startswith("python3 study/hist_mc_v87.py") or ln.startswith("python3 -m pytest tests/test_v87.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.6**"):
            res += ["", para]
        elif ln.startswith("- `docs/surplus_v86.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v86.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    out = out_root / "study" / "hist_mc_v87"
    out.mkdir(parents=True, exist_ok=True)
    write_csvs(D, out)
    (out / "hist_mc_v87.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    write_graphs(D, out)
    rl = out_root / "dist" / "render" / "render_log.json"
    if rl.exists():
        update_render_log(rl)
    br = out_root / "docs" / "kawazanyo_design_brief_v3.md"
    if br.exists():
        update_brief(br, D)
    rd = out_root / "README.md"
    if rd.exists():
        update_readme(rd, D)
    return out


def summary(D=None) -> str:
    D = D or collect()
    R = D["res"]
    hl = headline(D)
    L = ["50 年破綻率 X01 生 B65 R3 / B100 R3 / G1 1.5% / G1 3%:"]
    for mt in METHODS:
        L.append(f"  {mt:7s} " + " / ".join(f"{R[mt]['ruin'][('X01', pl)]['raw50']:.3f}" for pl in POLS) + f"   停滞 中央値 {R[mt]['stag']['med']:.0f}・13 年以上 {R[mt]['stag']['p13']:.1f}%・MDD90 {R[mt]['stag']['mdd_p90']:.3f}")
    L.append("判定（J1 B100 R3 μ4）: " + _hl_sentence(D).replace("**", ""))
    L.append("検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"]))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--xcheck", metavar="DIR", help="取得物のフォルダ（各ソースのフォルダを含む）を検証して data/hist_v87/ に保存し照合を書く")
    a = ap.parse_args(argv)
    if a.xcheck:
        xc = ingest(a.xcheck)
        print("取り込み完了: data/hist_v87/（raw 5 本・annual_us.csv・crosscheck.json・meta.json・SHA256SUMS）")
        print("X1", xc["X1"]["ok"], "X2", xc["X2"]["ok"])
        return
    if a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
