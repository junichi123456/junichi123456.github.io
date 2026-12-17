"""v8.2 C5b の売電案（C5b・方式 B・PH）の本計画への反映（前提付き。オーバーレイ版）。

    python3 src/pv_plan_v82.py            # 要約を表示
    python3 src/pv_plan_v82.py --write    # docs/pv_plan/v82_*.csv・docs/pv_plan_v82.md・PNG 2 枚・ブリーフ 88 章・README・render_log

本番の生成コード（src の既存 .py）・図面（dist）・finance は凍結されているので書き換えない。採用案は spec.yaml の新キー `pv_plan_v82`
（追記のみ）と本モジュールで定義し、本番の値に重ねる（オーバーレイ）。置き換わる箇所は supersedes（置換表）で宣言する。
finance は読むだけ（初期費用と光熱の年次経路を一時的に差し替えて再計算し、必ず元に戻す）。finance は変更していない。
注意: v7.8 / v7.9 の `--write` は 84/85 章以降を置き換えるので再実行しない（v7.8〜v8.1 の `--write` は v8.2 では再実行しない）。
v8.2 は v8.1 の `collect()` を呼ぶだけで v8.1 の生成物を書かない。v8.0 / v8.1 の `--write` を後から実行しても、88 章・README の v8.2 の行・
`stale_note_v82` は残る。
数値は ±30%・メーカー見積なし・所在不定（S0）の日射モデル。税・売電契約・10kW の区分は一般論の【仮定】で、実際の判断は税理士・電力会社・自治体に確認する。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import yaml
from shapely.geometry import box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "finance") not in sys.path:
    sys.path.append(str(ROOT / "finance"))

import house_legal as HL  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import pv_carport_v81 as P  # noqa: E402
import pv_walkway_v80 as W  # noqa: E402,F401
import portfolio_mc as PM  # noqa: E402
import land_option as LO  # noqa: E402
import cash_v74 as CV  # noqa: E402

VERSION = "v8.2"
STALE_V82 = ("v8.2: C5b の売電案（増設 10 枚・追加屋根 31.192m²・余剰売電・PH）を本計画に採用（前提付き）。dist の図面・3D・CG・IFC は再生成していない"
             "（凍結コードは追加屋根を描けない。補足図 docs/pv_plan_v82_site.png・求積 docs/pv_plan/v82_area.csv で代替）")
CSV_NAMES = ["elements", "spec_sheet", "area", "sheets", "legal", "finance_cost", "finance_annual", "finance_mc", "pending", "checks"]
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
CASE = "C5b"
SCN = ("B", "PH")

DEFAULTS = {'version': 'v8.2',
 'status': '本計画に採用（前提付き。11 章の要確認は未確定。既存の本番データ・図面・3D・finance は書き換えず、この節を重ねて読む）',
 'adopted': {'source': 'pv_carport_v81', 'case': 'C5b', 'mode': 'B', 'pcs': 'PH', 'battery_add_kwh': 0, 'export_price': 8.5, 'tax_level': 'mid'},
 'expect': {'roof_add_m2': 31.192, 'modules_add': 10, 'kwp_add': 4.1, 'modules_total': 35, 'coverage_pct': 55.47, 'net20_pre_man': 111.1, 'net20_after_man': 95.1},
 'area_rects': {'BN': [145, -5595, 4990, -4345],
                'BW': [145, -10745, 1890, -5595],
                'BS': [1890, -10745, 4990, -10295],
                'SS': [4990, -10745, 13790, -10445],
                'S1': [4990, -4345, 7990, -2245],
                'S2': [145, -4345, 4990, -3145]},
 'hole': [1890, -10295, 4990, -5595],
 'supersedes': [{'key': 'pv_self.export', 'old': 'none', 'new': 'surplus'},
                {'key': 'pv_self.grid', 'new': '低圧・逆潮流あり（余剰売電）。受電点の RPR による逆潮流の阻止は外し、系統連系の保護は電力会社との協議で決める（要確認 U13）'},
                {'key': 'pv_self.priority', 'new': ['家の負荷', '給湯の昼沸き上げ', '暖房期の躯体蓄熱', '蓄電池（停電予約 21kWh より上）', '将来の EV', '売電（余剰）']},
                {'key': 'exterior.carport.modules.n', 'old': 25, 'new': 35},
                {'key': 'exterior.carport.roof_add', 'new': '31.192m²（C5b。pv_plan_v82.area_rects）'},
                {'key': 'lifeline.pcs', 'new': '既存 25 枚は柱の PCS 9.5kW のまま。増設 10 枚の直流は OB-1a のハイブリッド PCS（9.9kVA）の PV 入力へ（PH。要確認 U11）'}],
 'cost_man': {'frame': 187.15, 'roof_material': 17.5, 'pv': 82.0, 'ph_wiring': 10.0, 'grid_connect': 15.0, 'tol': 0.3},
 'finance': {'site': 'S0',
             'bcase': '中',
             'lcase': '中',
             'map': {'frame': '外構', 'roof_material': '外構', 'pv': '太陽光', 'ph_wiring': '太陽光', 'grid_connect': '調査・申請・登記'},
             'contingency_on': ['外構', '太陽光'],
             'benefit_years': 20,
             'benefit_years_sens': 50,
             'configs': ['B65', 'B60', 'B100', 'C3'],
             'mus': [0.03, 0.04, 0.05],
             'kokuho_mode': '中',
             'n': 100000,
             'variants': ['base', 'plan', 'plan_high', 'plan_l50']},
 'pending': ['U1', 'U2', 'U3', 'U4', 'U5', 'U6', 'U7', 'U8', 'U9', 'U10', 'U11', 'U12', 'U13', 'U15']}

LEGAL_ITEMS = [
    "太陽光発電（本館と分離した屋根付き設備）",
    "建ぺい率（カーポート含む）",
    "太陽光の全量自家消費（逆潮流なし）",
    "電気工作物の区分・系統連系（逆潮流なし）",
    "蓄電池の届出・位置構造",
    "屋外蓄電池の離隔・保有距離",
    "外構の構成（v5.6・4 系統）",
]
NUMERIC_JUDGED = ("建ぺい率（カーポート含む）", "民法 234 条（境界との離れ）", "有効高さ（歩行面）", "門扉との離れ")

_IMPACT_A11_17 = ("法規チェックリスト（7 章の置換行。建ぺい率 55.47%・逆潮流あり・屋根と OB-1 の離れ 1,000）", "docs/pv_plan/v82_legal.csv")
SHEET_IMPACT = {
    "A-00": ("計画概要の建ぺい率（カーポート含む 48.69→55.47%）・PV 10.2→14.35kWp・売電の方針", "v82_spec_sheet.csv・md 1・3 章"),
    "A-01": ("配置図に追加屋根・穴・柱、求積表に追加屋根 31.192m²・建ぺい率 55.47%", "docs/pv_plan_v82_site.png・v82_area.csv"),
    "A-02": ("外構に追加屋根・柱 15 本・樋と縦樋（雨水の行き先、U6）", "site.png・v82_elements.csv"),
    "A-02D": ("門扉・門柱の上を屋根（SS 帯）が通る（門扉の天端との差 284mm）、宅配ボックスが屋根の下", "site.png"),
    "A-02X": ("総合配置（OB-1 と屋根の離れ 1,100→1,000、点検ステップ・ガードとの関係）", "site.png"),
    "A-02Z": ("増設 10 枚の直流配線 → OB-1a（PH）、売電メーター", "md 8 章"),
    "A-02Z2": ("系統図（逆潮流なし→あり、RPR の扱い、PV 入力）", "md 8 章"),
    **{f"A-{i}": _IMPACT_A11_17 for i in range(11, 18)},
    "S-02": ("RC 塀・門の詳細（屋根は門柱に載せない。B4）", "md 一行"),
    "S-04": ("防犯（門の近くの屋根が足場にならないか。U8）", "md 一行"),
    "M-01": ("必要発電量（PV 14.35kWp・年 14,923kWh）", "v82_spec_sheet.csv"),
    "M-07": ("資金計画（9 章）", "v82_finance_*.csv"),
    "E-03": ("外構照明（屋根の下の照明・虫）", "md 一行（照明の位置は未検討）"),
}


def params(spec=None) -> dict:
    """spec.yaml の pv_plan_v82 を読む。キーが無ければ DEFAULTS（同じ値。T01 で一致を確認）。"""
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = spec.get("pv_plan_v82")
    return copy.deepcopy(p if isinstance(p, dict) else DEFAULTS)


_r = P._r
_tbl = P._tbl
_f = P._f
_sg = P._sg


# ------------------------------------------------------------------ 採用案（v8.1 の値をそのまま使う）
def adopted(D, p) -> dict:
    ad = p["adopted"]
    c = ad["case"]
    base = P.scn_default(D["p"])
    scn = dict(base, p=ad["export_price"], level=ad["tax_level"])
    pcs, mode, dB = ad["pcs"], ad["mode"], ad["battery_add_kwh"]
    S = D["sims"][0.45]
    return dict(
        case=c, mode=mode, pcs=pcs, scn=scn,
        ev=P.evaluate(D, c, mode, pcs, dB, scn, sched=True),
        ev_A=P.evaluate(D, c, "A", "P95", 0, scn),
        ev_B95=P.evaluate(D, c, "B", "P95", 0, scn),
        ev_hi=P.evaluate(D, c, mode, pcs, dB, dict(scn, level="high")),
        ev_lo=P.evaluate(D, c, mode, pcs, dB, dict(scn, level="low")),
        ev_C4b=P.evaluate(D, "C4b", "B", "P95", 0, scn),
        gen=D["gens"][c], gen0=D["gens"]["C0"], sim=S[(c, pcs, 0)], sim_p95=S[(c, "P95", 0)], sim0=S[("C0", "P95", 0)],
        roof=D["roofs"][c], blocks=D["blocks"][c], posts=D["posts"][c], clr=D["clr"][c], leg=D["leg"][c], gates=D["gates"][c],
        out=D["outage"][(c, 0)], out0=D["outage"][("C0", 0)], costs=D["costs"][c], dec=D["dec"],
    )


# ------------------------------------------------------------------ 求積
def area_table(h, p, D) -> dict:
    rects = {k: box(*v) for k, v in p["area_rects"].items()}
    ids = list(rects)
    areas = {k: rects[k].area / 1e6 for k in ids}
    r0 = box(*h.carport)
    cans = [box(*c) for c in h.canopies]
    mx = 0.0
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            mx = max(mx, rects[ids[i]].intersection(rects[ids[j]]).area / 1e6)
    mx_r0 = max(rects[k].intersection(r0).area / 1e6 for k in ids)
    mx_can = max(rects[k].intersection(cn).area / 1e6 for k in ids for cn in cans)
    union = unary_union(list(rects.values()))
    add = D["roofs"][p["adopted"]["case"]]["add"]
    sym = union.symmetric_difference(add).area / 1e6
    sm = HL.summary(h)
    building, r0a = sm["building_area"], r0.area / 1e6
    add_sum = sum(areas.values())
    total = building + r0a + add_sum
    site = sm["site_area"]
    lim = h.spec["site"]["coverage_limit"]
    porch = box(*h.porch)
    s1_porch = rects["S1"].intersection(porch).area / 1e6
    return dict(rects=p["area_rects"], areas=areas, add_sum=add_sum, building=building, r0=r0a, total=total, site=site, coverage=total / site, limit=lim,
                margin=lim * site - total, max_int_pair=mx, max_int_r0=mx_r0, max_int_canopy=mx_can, symdiff=sym, s1_porch=s1_porch, far=sm["far"])


def area_rows(ar) -> tuple:
    head = ["区画", "矩形 x0", "y0", "x1", "y1", "幅 m", "奥行 m", "面積 m²", "備考"]
    rows = [["建物（壁芯＋庇の先端から 1m 後退。HL.summary）", "", "", "", "", "", "", _r(ar["building"], 4), "建築面積"]]
    rows.append(["R0 既存カーポート", "4990", "-10445", "13790", "-4345", "8.800", "6.100", _r(ar["r0"], 3), "建築物として算入"])
    nm = dict(BN="BN 北の帯", BW="BW 西の帯", BS="BS 南の帯（ポリカ）", SS="SS 門扉の上の帯（ポリカ）", S1="S1 車→玄関", S2="S2 横通路")
    for k, rc in ar["rects"].items():
        w, d = (rc[2] - rc[0]) / 1000.0, (rc[3] - rc[1]) / 1000.0
        rows.append([nm[k], *[_r(v, 0) for v in rc], f"{w:.3f}", f"{d:.3f}", _r(ar["areas"][k], 5), f"{w:.3f}×{d:.3f}"])
    rows.append(["追加の計", "", "", "", "", "", "", _r(ar["add_sum"], 3), "6 矩形の和"])
    rows.append(["合計（建築面積）", "", "", "", "", "", "", _r(ar["total"], 4), "建物＋R0＋追加"])
    rows.append(["敷地面積", "", "", "", "", "", "", _r(ar["site"], 4), "S0（所在不定）"])
    rows.append(["建蔽率 %", "", "", "", "", "", "", _r(ar["coverage"] * 100, 2), f"上限 {ar['limit'] * 100:.0f}%"])
    rows.append(["余裕 m²", "", "", "", "", "", "", _r(ar["margin"], 2), "上限×敷地−合計"])
    return head, rows


def elements_rows(D, p, ar) -> tuple:
    h = D["h"]
    c = p["adopted"]["case"]
    cp = h.spec["exterior"]["carport"]
    cy0 = h.carport[1]
    tan = P.TAN3
    z_of = lambda y: h.fgl + cp["h"] + 100 + (y - cy0) * tan   # noqa: E731  パネル面南端
    head = ["区分", "ID", "x0", "y0", "x1", "y1", "面積 m²", "z mm（パネル面南端／屋根は下端）", "出どころ"]
    rows = []
    for k, rc in p["area_rects"].items():
        rows.append(["屋根矩形", k, *[_r(v, 0) for v in rc], _r(ar["areas"][k], 5), _r(z_of(rc[1]) - 100, 1), "pv_carport_v81.roofs / spec area_rects"])
    for b in D["blocks"][c]:
        for i, q in enumerate(b["panels"], 1):
            rows.append(["パネル", f"{b['id']}-{i}", *[_r(v, 1) for v in q], _r((q[2] - q[0]) * (q[3] - q[1]) / 1e6, 4), _r(z_of(q[1]), 1), "pv_carport_v81.case_blocks / pv_walkway_v80.segments"])
    for q in D["posts"][c]["posts"]:
        rows.append(["柱", f"{q['seg']}-{q['no']}", _r(q["x"], 0), _r(q["y"], 0), _r(q["x"], 0), _r(q["y"], 0), "", "", "pv_carport_v81.posts81（移動 0）"])
    hl = p["hole"]
    rows.append(["穴", "HOLE", *[_r(v, 0) for v in hl], _r(box(*hl).area / 1e6, 3), "", "OB-1 パッドの周り 1,000（屋根を架けない）"])
    return head, rows


def spec_sheet_rows(D, p, a) -> tuple:
    g, g0, e = a["gen"], a["gen0"], a["ev"]
    s, s0 = a["sim"], a["sim0"]
    grid0, grid1 = D["s2c"]["C0"]["grid"], D["s2c"][p["adopted"]["case"]]["grid"]
    sale = e["sale"]
    selfc0 = (s0["pv"] - s0["curtail"]) / s0["pv"] * 100
    selfc1 = (s["pv"] - sale) / s["pv"] * 100
    o0, o1 = a["out0"]["by"], a["out"]["by"]
    tri = lambda o: f"{o['zero']['n_units']}／{o['cloudy']['n_units']}／{o['avg']['n_units']}"   # noqa: E731
    pcs_c, pcs_b, lim = D["pcs_now"], D["batt_pcs"], D["pcs_limit"]
    head = ["項目", "既存（v6.9 本番）", "本計画（v8.2）", "差", "単位", "出どころ"]
    R = []

    def num(item, a0, a1, unit, src, nd=1):
        R.append([item, _r(a0, nd), _r(a1, nd), _r(a1 - a0, nd), unit, src])

    def txt(item, a0, a1, unit, src):
        R.append([item, a0, a1, "", unit, src])
    num("モジュール枚数", 25, g["n_total"], "枚", "pv_carport_v81.gens", 0)
    num("公称出力", g0["kwp_nameplate"], g["kwp_nameplate"], "kWp", "pv_carport_v81.gens（410W×枚数）", 2)
    num("追加屋根", 0.0, D["roofs"][p["adopted"]["case"]]["area"], "m²", "pv_carport_v81.roofs", 3)
    num("年間発電", g0["total_gen"], g["total_gen"], "kWh/年", "pv_carport_v81.gens（影損失込み）")
    num("買電（方式 A・P95 の S2 同条件）", grid0, grid1, "kWh/年", "pv_carport_v81.collect s2c")
    num("売電（余剰）", 0.0, sale, "kWh/年", "pv_carport_v81.evaluate（B・PH）")
    num("出力抑制（売れない分）", s0["curtail"], max(s["curtail"] - sale, 0.0), "kWh/年", "既存は余剰を抑制、本計画は売電に回り 0（PH で頭打ちも 0）")
    num("自家消費率（(発電−余剰)÷発電）", selfc0, selfc1, "%", "pv_carport_v81.sims")
    txt("PCS", f"柱 {pcs_c:g}kW・蓄電 {pcs_b:g}kW の 2 台", f"同じ 2 台（増設 10 枚の直流は OB-1a の PV 入力へ）", "", "spec pv_self.pcs_kw・PH")
    txt("PV の AC 上限", f"{pcs_c:g}", f"{pcs_c:g}＋{pcs_b:g}（PH）", "kW", "pv_carport_v81 pcs_options")
    txt("PCS 合計（低圧 49.5kW 未満）", f"{pcs_c + pcs_b:.1f} ≦ {lim:g}", f"{pcs_c + pcs_b:.1f} ≦ {lim:g}", "kW", "spec pv_self.pcs_limit_kw")
    txt("逆潮流", "なし", "あり（余剰売電）", "", "supersedes pv_self.export")
    txt("売電単価", "—", f"{p['adopted']['export_price']:g}", "円/kWh", "pv_carport_v81 export.price")
    txt("停電時の台数（日射ゼロ／曇天／晴天平均）", tri(o0), tri(o1), "台", "pv_carport_v81.outage81")
    num("48 時間後の蓄え h48", a["out0"]["h48"], a["out"]["h48"], "h", "pv_carport_v81.outage81（売電は停電時の運転に影響しない）")
    txt("20 年正味 税引前（PV の増分）", "—（基準）", f"{e['net_pre']:.1f}", "万円", "pv_carport_v81.evaluate")
    txt("20 年正味 税引後（PV の増分）", "—（基準）", f"{e['net_after']:.1f}", "万円", "pv_carport_v81.evaluate（限界税率 中）")
    txt("回収年（税引前／税引後）", "—", f"{e['payback_pre']:.1f}／{e['payback_after']:.1f}", "年", "pv_carport_v81.evaluate")
    num("建蔽率（カーポート含む）", a["leg"]["coverage_c0"] * 100, a["leg"]["coverage"] * 100, "%", "pv_carport_v81.legal81", 2)
    return head, R


# ------------------------------------------------------------------ 図面・法規
def sheet_rows(p) -> tuple:
    idx = json.loads((ROOT / "dist" / "index.json").read_text(encoding="utf-8"))
    head = ["番号", "名称", "影響", "内容", "代替（補足図・表）"]
    rows, seen = [], set()
    for s in idx["sheets"]:
        n = s["number"]
        assert n not in seen
        seen.add(n)
        if n in SHEET_IMPACT:
            c, alt = SHEET_IMPACT[n]
            rows.append([n, s["title"], "あり", c, alt])
        else:
            rows.append([n, s["title"], "なし", "建物の平面・立面・断面・建具・内装・設備は変わらない", "—"])
    missing = set(SHEET_IMPACT) - seen
    if missing:
        raise RuntimeError(f"index.json に無い番号: {sorted(missing)}")
    return head, rows


def parse_legal() -> list:
    rows = []
    for ln in (ROOT / "dist" / "LEGAL_CHECK.md").read_text(encoding="utf-8").split("\n"):
        if not ln.startswith("| ") or ln.startswith("| ---") or ln.startswith("|---"):
            continue
        c = ln[2:-2].split(" | ")
        if len(c) == 6 and c[0] != "区分":
            rows.append(c)
    return rows


def legal_new(D, a, ar) -> dict:
    g, k, lg = a["gen"], a["clr"], a["leg"]
    return {
        LEGAL_ITEMS[0]: (f"カーポート {g['n_total']} 枚 {g['kwp_nameplate']:.2f}kWp（既存 25＋増設 {g['n_add']}）、年 約{g['total_gen']:,.0f}kWh、余剰は売電", "要確認", "U13"),
        LEGAL_ITEMS[1]: (f"({lg['building_area']:.2f}＋{lg['cp_area']:.2f}＋{lg['add_area']:.2f})/{lg['site_area']:.2f} ＝ {lg['coverage'] * 100:.2f}% ≦ {lg['limit'] * 100:.0f}%（屋根は全面算入）",
                         "適合" if lg["coverage"] <= lg["limit"] else "不適合", ""),
        LEGAL_ITEMS[2]: ("施主指示（v8.2）で余剰売電に変更。自家消費の優先は同じ、余剰の行き先が出力抑制から売電へ", "要確認", "U13"),
        LEGAL_ITEMS[3]: (f"逆潮流あり・低圧（PCS {D['pcs_now'] + D['batt_pcs']:.1f}kW ≦ {D['pcs_limit']:g}）。モジュール合計 {g['kwp_nameplate']:.2f}kWp ≧ 10kW → 小規模事業用電気工作物の見込み"
                         "（基礎情報の届出・使用前自己確認）。区分の判定（モジュール合計／PCS 合計）は要確認", "要確認", "U3・U11・U13"),
        LEGAL_ITEMS[4]: ("OB-1 は不変。屋根（穴の縁）から 1.0m（規則 1,000 ちょうど）", "要確認", "U10"),
        LEGAL_ITEMS[5]: (f"カーポート（追加屋根を含む）から {k['g2'] / 1000:.2f}m（旧 1.10m）。上は屋根を架けない（穴）", "要確認", "U10"),
        LEGAL_ITEMS[6]: (f"カーポートに通路屋根（S1・S2）と西区画・門の上の帯を足す（追加 {ar['add_sum']:.3f}m²・柱 {a['posts']['n']} 本）", "要確認", "U4・U5"),
    }


def legal_rows(D, p, a, ar) -> tuple:
    old = parse_legal()
    new = legal_new(D, a, ar)
    k = a["clr"]
    head = ["区分", "項目", "根拠", "規定", "旧の計画", "旧の判定", "新の計画", "新の判定", "要確認番号"]
    rows = []
    for it in LEGAL_ITEMS:
        hit = [r for r in old if r[1] == it]
        if len(hit) != 1:
            raise RuntimeError(f"LEGAL_CHECK.md に項目が 1 行ではない: {it} ({len(hit)})")
        r = hit[0]
        pl, vd, un = new[it]
        rows.append([r[0], r[1], r[2], r[3], r[4], r[5], pl, vd, un])
    gt = D["D81"]["p"]["gates"]
    gd = lambda ok: "適合" if ok else "不適合"   # noqa: E731
    rows += [
        ["集団規定", "確認申請（追加屋根）", "建築基準法 6 条", "建築物（屋根と柱をもつ架台）の一部として申請", "", "", f"追加屋根 {ar['add_sum']:.3f}m² は建築物の一部として本体の申請に含める【仮定 R9】", "要確認", "U7"],
        ["集団規定", "防火・準防火地域（屋根の飛び火性能）", "建築基準法 62 条", "指定があれば屋根材に飛び火性能", "", "", "指定は所在不定のため未確認。認定品の屋根材・モジュールを選ぶ", "要確認", "U12"],
        ["民法", "民法 234 条（境界との離れ）", "民法 234 条", "建物は境界線から 50cm 以上離す", "", "", f"追加屋根と境界 {k['g8']:.0f}mm ≧ {gt['boundary_min']}", gd(k["g8_ok"]), ""],
        ["外構", "有効高さ（歩行面）", "v8.1 G3", f"歩行面の有効高さ {gt['headroom_min']}mm 以上", "", "", f"{k['g3']:,.1f}mm ≧ {gt['headroom_min']}", gd(k["g3_ok"]), ""],
        ["外構", "門扉との離れ", "v8.1 G7", f"屋根下端と門扉の天端の差 {gt['gate_clear']}mm 以上", "", "", f"{k['g7']:.1f}mm ≧ {gt['gate_clear']}", gd(k["g7_ok"]), ""],
        ["構造", "構造（独立上屋の積雪・風・吹上げ・柱脚）", "建築基準法施行令 82 条ほか", "垂直積雪量・基準風速に対する構造計算", "", "", f"柱 {a['posts']['n']} 本・最大スパン {a['posts']['span_max']:,.0f}mm・最大片持ち {a['posts']['cantilever_max']:,.0f}mm（積雪・風は未確認）", "要確認", "U4・U5"],
        ["税", "売電収入の課税（雑所得・申告）", "所得税法（一般論）", "売電収入は雑所得（申告不要の特例の可否は別）", "", "", f"20 年の税 {a['ev']['tax_total']:.2f} 万円（限界税率 中の仮定）。申告・国保の算定は税理士に確認", "要確認", "U15"],
        ["税", "償却資産税", "地方税法（一般論）", "家庭用は対象外の取扱いが一般的（自治体確認）", "", "", "0 の前提（v8.1 T3）", "要確認", "U15"],
    ]
    return head, rows


def pending_rows(D, p, a) -> tuple:
    r3 = a["ev_A"]
    c4b = a["ev_C4b"]
    ev = a["ev"]
    head = ["ID", "内容", "確認先", "否だった場合の代替（フォールバック）", "その場合の正味（税引後）万円", "判定"]
    rows = [
        ["U13", "売電契約（買取制度の区分・単価 8.5 円の可否・期間・地域活用要件）、逆潮流ありの系統連系の協議・工事費負担金", "電力会社・小売", "売電しない R3＝C5b・方式 A・P95（屋根と 10 枚はそのまま）", _r(r3["net_after"], 1), "要確認"],
        ["U3", "10kW の区分（モジュール 14.35kWp／PCS 合計のどちらで判定）、小規模事業用電気工作物の基礎情報の届出・使用前自己確認", "産業保安監督部・施工者", "手続きを行う（費用は未計上。連系費 15 万円の ±30% の範囲を超えるなら別途）", f"{ev['net_after']:.1f}（費用増で減）", "要確認"],
        ["U11", "ハイブリッド PCS（OB-1a）の PV 入力の有無・容量・MPPT、充放電との共用", "メーカー", "P95（増設分も柱の PCS 9.5kW、頭打ちは売れない）", _r(a["ev_B95"]["net_after"], 1), "要確認"],
        ["U10", "屋外蓄電池 OB-1 の規制（火災予防条例の届出・離隔、メーカーの上方・前面の離隔、屋根の縁から 1.0m で足りるか）", "所轄消防・メーカー", "穴を広げる（離隔 1,500 なら BN・BW のパネルが減る。v8.1 の layouts で再割付。最悪 C3/C4b 相当）", f"参考値 v8.1 C4b・B・P95 {c4b['net_after']:.1f}", "要確認"],
        ["U4", "既存カーポートの柱・梁の位置、メーカーの延長・連結の可否（SS 帯の片持ち 300、S1 の接続）", "カーポートのメーカー", "新設部分を全部独立架台にする（B12 の拡張。柱が増える）", "費用増（未計上）", "要確認"],
        ["U5", "垂直積雪量・基準風速・粗度区分、独立上屋の構造計算（吹上げ・柱脚・基礎の引抜き）", "構造設計者", "部材・基礎の増強（費用 ±30% の範囲外なら再評価）", "—", "要確認"],
        ["U15", "税法（雑所得・申告不要の可否・国保の算定・償却資産税）", "税理士・自治体", "限界税率 高なら税引後 約 −数万円（v8.1 の感度）。順位は変わらない見込み", f"{ev['net_after']:.1f}±数万（高 {a['ev_hi']['net_after']:.1f}・低 {a['ev_lo']['net_after']:.1f}）", "要確認"],
        ["U7", "確認申請の扱い（本体の申請に含めるか）・1m 後退の緩和", "特定行政庁・確認検査機関", "屋根を全面算入（55.47%）のまま", "—", "要確認"],
        ["U12", "防火・準防火地域の指定（屋根の飛び火性能）", "特定行政庁", "屋根材・モジュールの認定品を選ぶ", "—", "要確認"],
        ["U6", "穴の縁・追加屋根の樋と雨水の行き先", "設計者", "縦樋・桝を追加", "—", "要確認"],
        ["U8", "門の近くの屋根が防犯上の足場にならないか", "設計者・警備会社", "忍び返し・センサー", "—", "要確認"],
        ["U1・U2・U9", "所在不定の日射モデル、実敷地の寸法・隣地、モジュール等のメーカー仕様", "—", "実敷地で再計算", "—", "要確認"],
    ]
    return head, rows


# ------------------------------------------------------------------ 資金計画（finance は読むだけのオーバーレイ）
def finance_hash():
    return P.finance_hash()


def finance_inputs(p, a) -> dict:
    """10.2: 初期費用の増分（Δ建物）と光熱の年次経路（base・plan・plan_l50）。finance は変更しない。"""
    f, cm = p["finance"], p["cost_man"]
    t0 = LO.totals(f["bcase"], f["lcase"], f["site"])
    add = {"外構": 0.0, "太陽光": 0.0, "調査・申請・登記": 0.0}
    for key, grp in f["map"].items():
        add[grp] += float(cm[key])
    work = sum(add[g] for g in f["contingency_on"])
    cont = PM.CONTINGENCY[f["bcase"]]
    add["予備費"] = work * cont
    delta = sum(add.values())
    util0 = float(t0["ap"]["utility"])
    e = a["ev"]
    buy = e["buy_cut"] * LS.PRICES["kwh_yen"] / 1e4
    sale = e["sale"] * e["p"] / 1e4
    tax = [x["tax"] / 1e4 for x in e["sched"]]
    T = len(t0["ap"]["tax"])
    ny, ny50 = f["benefit_years"], f["benefit_years_sens"]
    if len(tax) != ny:
        raise RuntimeError("税の年次と benefit_years が合わない")
    u_plan = np.full(T, util0)
    u_l50 = np.full(T, util0)
    for t in range(T):
        if t < ny:
            u_plan[t] = util0 - buy - sale + tax[t]
        if t < ny50:
            u_l50[t] = util0 - buy - sale + tax[min(t, ny - 1)]
    tax_plan = np.array([tax[t] if t < ny else 0.0 for t in range(T)])
    return dict(t0=t0, add=add, delta=delta, work=work, cont=cont, util0=util0, buy=buy, sale=sale, tax=tax, T=T,
                u_base=np.full(T, util0), u_plan=u_plan, u_l50=u_l50, tax_plan=tax_plan, ny=ny, ny50=ny50)


def make_totals(fi, scale=1.0, util=None) -> dict:
    """t0 の複製に Δ初期（×scale）と光熱の経路を足す。t0 自体は変えない。"""
    t1 = copy.deepcopy(fi["t0"])
    d = fi["delta"] * scale
    for k, v in fi["add"].items():
        t1["建物内訳"][k] = t1["建物内訳"].get(k, 0) + v * scale
    t1["建物"] = t1["建物"] + d
    t1["X"] = t1["X"] + d
    t1["総所要額"] = t1["総所要額"] + d
    t1["W0"] = t1["W0"] - d
    if util is not None:
        t1["ap"]["utility"] = np.asarray(util, dtype=float)
        t1["年額0"] = fi["t0"]["年額0"] - fi["util0"] + float(util[0])
    return t1


@contextlib.contextmanager
def finance_patch(t1):
    """CV._T["t"] を t1 に差し替え、必ず元に戻す（元に "t" が無ければ削除する）。"""
    had = "t" in CV._T
    orig = CV._T.get("t")
    CV._T["t"] = t1
    try:
        yield t1
    finally:
        if had:
            CV._T["t"] = orig
        else:
            CV._T.pop("t", None)


def finance_det(p, a, fi) -> dict:
    """10.3: 決定的な集計（MC なし）。"""
    e = a["ev"]
    yrs = fi["ny"]
    gain = e["gain_yen"] * yrs / 1e4
    tax = e["tax_total"]
    cm = p["cost_man"]
    init = cm["frame"] + cm["roof_material"] + cm["pv"] + cm["ph_wiring"] + cm["grid_connect"]
    cash_ex = gain - tax - init
    cash_in = gain - tax - fi["delta"]
    yearly = fi["u_base"] - fi["u_plan"]
    yearly50 = fi["u_base"] - fi["u_l50"]
    cum = np.cumsum(yearly) - fi["delta"]
    cum50 = np.cumsum(yearly50) - fi["delta"]
    cash50_ex = cash_ex + float(np.sum(yearly50[yrs:]))
    poly = a["costs"]["total_poly"]
    return dict(gain20=gain, tax20=tax, init=init, delta=fi["delta"], cash20_ex=cash_ex, cash20_in=cash_in, net_after=e["net_after"], net_pre=e["net_pre"], poly=poly,
                diff_poly=e["net_after"] - cash_ex, cash50_ex=cash50_ex, cash50_in=cash50_ex - (fi["delta"] - init), cum=cum, cum50=cum50,
                util_cut_20=float(np.sum(yearly[:yrs])))


def finance_annual_rows(fi, det) -> tuple:
    head = ["t", "年目", "基準の光熱 万円/年", "買電減 万円/年（plan）", "売電収入 万円/年（plan）", "売電の税 万円/年（plan）", "光熱 万円/年（plan）", "光熱 万円/年（plan_l50）",
            "累計の差 万円（plan。Δ初期を t=0 に含む）", "累計の差 万円（plan_l50）"]
    rows = []
    for t in range(fi["T"]):
        on = t < fi["ny"]
        rows.append([t, t + 1, _r(fi["u_base"][t], 4), _r(fi["buy"] if on else 0.0, 4), _r(fi["sale"] if on else 0.0, 4), _r(fi["tax_plan"][t], 4), _r(fi["u_plan"][t], 4),
                     _r(fi["u_l50"][t], 4), _r(det["cum"][t], 3), _r(det["cum50"][t], 3)])
    return head, rows


def finance_cost_rows(fi) -> tuple:
    t0 = fi["t0"]
    t1, tl, th = make_totals(fi, 1.0), make_totals(fi, 0.7), make_totals(fi, 1.3)
    head = ["項目", "基準 万円", "本計画 万円", "差", "×0.7（低・参考）", "×1.3（高）"]
    rows = []
    for k in t0["建物内訳"]:
        rows.append([k, _r(t0["建物内訳"][k], 4), _r(t1["建物内訳"][k], 4), _r(t1["建物内訳"][k] - t0["建物内訳"][k], 4), _r(tl["建物内訳"][k], 4), _r(th["建物内訳"][k], 4)])
    for k in ("建物", "X", "総所要額", "W0"):
        rows.append([k, _r(t0[k], 4), _r(t1[k], 4), _r(t1[k] - t0[k], 4), _r(tl[k], 4), _r(th[k], 4)])
    u1 = fi["u_plan"][0]
    rows.append(["年額0（1 年目の維持費。光熱は plan の 1 年目）", _r(t0["年額0"], 4), _r(t0["年額0"] - fi["util0"] + u1, 4), _r(u1 - fi["util0"], 4), "", ""])
    for k, v in fi["add"].items():
        rows.append([f"内訳: 追加 {k}", "", _r(v, 4), "", _r(v * 0.7, 4), _r(v * 1.3, 4)])
    return head, rows


_MC: dict = {}
MC_HEAD = ["構成ID", "構成", "μ(%)", "変種", "元本", "枯渇50年 %", "枯渇30年 %", "終価中央値 万円", "終価10%点 万円", "初期10年10%点 万円", "最大DD中央 %", "削減年割合 %",
           "Δ枯渇50年 pt（対 base）", "Δ終価中央値 万円", "Δ終価10%点 万円"]


def finance_mc(p, fi) -> list:
    """10.4: B65・B60・B100・C3 × μ 3/4/5% × 国保 中 × 変種 4。N=100,000・seed=PM.SEED。"""
    f = p["finance"]
    key = (tuple(f["configs"]), tuple(f["mus"]), f["n"], tuple(f["variants"]), round(fi["delta"], 6))
    if key in _MC:
        return _MC[key]
    tot = {"base": fi["t0"], "plan": make_totals(fi, 1.0, fi["u_plan"]), "plan_high": make_totals(fi, 1.3, fi["u_plan"]), "plan_l50": make_totals(fi, 1.0, fi["u_l50"])}
    rows = []
    for cfg in f["configs"]:
        for mu in f["mus"]:
            base_row = None
            for v in f["variants"]:
                with finance_patch(copy.deepcopy(tot[v]) if v == "base" else tot[v]):
                    r = CV.run_row(cfg, mu, f["kokuho_mode"], n=f["n"], seed=PM.SEED)
                if v == "base":
                    base_row = r
                rows.append(dict(cfg=cfg, mu=mu, variant=v, row=r, base=base_row))
    _MC[key] = rows
    return rows


def mc_csv_rows(mc) -> tuple:
    rows = []
    for m in mc:
        r, b = m["row"], m["base"]
        rows.append([m["cfg"], r["構成"], r["μ(%)"], m["variant"], r["元本"], _r(r["枯渇50年"], 4), _r(r["枯渇30年"], 4), _r(r["終価中央値"], 4), _r(r["終価10%点"], 4), _r(r["初期10年10%点"], 4),
                     _r(r["最大DD中央"], 3), _r(r["削減年割合"], 3), _r(r["枯渇50年"] - b["枯渇50年"], 4), _r(r["終価中央値"] - b["終価中央値"], 4), _r(r["終価10%点"] - b["終価10%点"], 4)])
    return MC_HEAD, rows


def mc_pick(mc, cfg, mu, variant):
    return next(m for m in mc if m["cfg"] == cfg and abs(m["mu"] - mu) < 1e-9 and m["variant"] == variant)


# ------------------------------------------------------------------ 検査（K01〜K18）
def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


def _csv_rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.reader(f))


def checks82(D) -> list:
    p, a, ar, fi, det, mc, D81 = D["p"], D["a"], D["ar"], D["fi"], D["det"], D["mc"], D["D81"]
    e, g, k = a["ev"], a["gen"], a["clr"]
    ex = p["expect"]
    out = []
    spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    out.append(_ck("K01", "DEFAULTS = spec.yaml の pv_plan_v82", "一致" if spec["pv_plan_v82"] == DEFAULTS and params() == DEFAULTS else "不一致", "完全一致", spec["pv_plan_v82"] == DEFAULTS and params() == DEFAULTS))
    dr = a["dec"]["r1"]
    ok = (g["n_add"] == ex["modules_add"] and abs(g["add_kwp"] - ex["kwp_add"]) < 1e-6 and g["n_total"] == ex["modules_total"] and abs(a["roof"]["area"] - ex["roof_add_m2"]) <= 1e-3
          and abs(e["net_pre"] - ex["net20_pre_man"]) <= 0.05 and abs(e["net_after"] - ex["net20_after_man"]) <= 0.05 and abs(a["leg"]["coverage"] * 100 - ex["coverage_pct"]) <= 0.01
          and (dr["case"], dr["mode"], dr["pcs"]) == (a["case"], a["mode"], a["pcs"]))
    out.append(_ck("K02", "採用案の値が v8.1 と一致", f"{g['n_add']}枚/{g['add_kwp']:.2f}kWp/合計{g['n_total']}枚/屋根{a['roof']['area']:.3f}/税引前{e['net_pre']:.2f}/税引後{e['net_after']:.2f}", "expect と一致・r1＝C5b・B・PH", ok))
    cs = _csv_rows(ROOT / "docs" / "pv_carport" / "v81_cases.csv")
    ch = cs[0]
    rc = next(r for r in cs[1:] if r[0] == a["case"])
    sp = _csv_rows(ROOT / "docs" / "pv_carport" / "v81_surplus.csv")
    sh = sp[0]
    rs = next(r for r in sp[1:] if r[0] == a["case"] and r[1].startswith("B") and r[2] == a["pcs"] and r[3] == "0" and float(r[4]) == p["adopted"]["export_price"])
    c_buy, c_cov = float(rc[ch.index("S2買電kWh(A・P95)")]), float(rc[ch.index("建蔽率%")])
    c_sale, c_gain, c_tax = float(rs[sh.index("売電量kWh")]), float(rs[sh.index("年の利得円")]), float(rs[sh.index("20年の税万円")])
    d3 = [abs(D81["s2c"][a["case"]]["grid"] - c_buy), abs(a["leg"]["coverage"] * 100 - c_cov), abs(e["sale"] - c_sale), abs(e["gain_yen"] - c_gain), abs(e["tax_total"] - c_tax)]
    out.append(_ck("K03", "v8.1 の CSV と一致", f"買電 {c_buy}・建蔽率 {c_cov}・売電量 {c_sale}・利得 {c_gain:.0f}・税 {c_tax}", "±0.1（利得は CSV が整数丸めのため ±0.5）", all(x <= 0.1 for x in (d3[0], d3[1], d3[2], d3[4])) and d3[3] <= 0.5))
    exp_a = [6.05625, 8.98675, 1.395, 2.640, 6.300, 5.814]
    ok = all(abs(ar["areas"][kk] - v) < 1e-6 for kk, v in zip(("BN", "BW", "BS", "SS", "S1", "S2"), exp_a)) and abs(ar["add_sum"] - 31.192) < 1e-6
    out.append(_ck("K04", "求積（6 矩形）", " ・".join(f"{ar['areas'][kk]:.5f}" for kk in ("BN", "BW", "BS", "SS", "S1", "S2")) + f"＝{ar['add_sum']:.6f}", "各面積・和 31.192（±1e-6）", ok))
    ok = ar["max_int_pair"] < 1e-6 and ar["max_int_r0"] < 1e-6 and ar["max_int_canopy"] < 1e-6 and ar["symdiff"] < 1e-6
    out.append(_ck("K05", "重なり", f"矩形間 {ar['max_int_pair']:.1e}・R0 {ar['max_int_r0']:.1e}・庇 {ar['max_int_canopy']:.1e}・対称差 {ar['symdiff']:.1e}", "< 1e-6 m²", ok))
    ok = abs(ar["total"] - 255.4375) <= 1e-3 and abs(ar["coverage"] * 100 - 55.47) <= 0.01 and abs(ar["margin"] - 20.87) <= 0.01 and ar["coverage"] <= ar["limit"]
    out.append(_ck("K06", "建蔽率", f"{ar['total']:.4f}m²・{ar['coverage'] * 100:.2f}%・余裕 {ar['margin']:.2f}m²", "255.4375・55.47%・20.87・≦60%", ok))
    gt = P.DEFAULTS["gates"]
    ok = all(a["gates"].values()) and k["g2"] >= gt["ob1_carport"] - 1e-6 and abs(k["g3"] - 2412.6) <= 1 and abs(k["g7"] - 284.3) <= 1 and abs(k["g8"] - 1155) <= 1
    out.append(_ck("K07", "判定 G1〜G8", f"G2 {k['g2']:.1f}・G3 {k['g3']:.1f}・G7 {k['g7']:.1f}・G8 {k['g8']:.1f}", "全適合・G2≧1,000・G3 2,412.6±1・G7 284.3±1・G8 1,155±1", ok))
    ts = D["tables"]["sheets"][1]
    nums = [r[0] for r in ts]
    idx_n = [s["number"] for s in json.loads((ROOT / "dist" / "index.json").read_text(encoding="utf-8"))["sheets"]]
    yes = {r[0] for r in ts if r[2] == "あり"}
    want = set(SHEET_IMPACT)
    ok = len(nums) == len(set(nums)) == len(idx_n) == 53 and set(nums) == set(idx_n) and yes == want and len(yes) == 19 and sum(1 for r in ts if r[2] == "なし") == 34
    out.append(_ck("K08", "図面の影響表", f"{len(nums)} 枚・あり {len(yes)}・なし {len(nums) - len(yes)}", "53 枚が 1 回ずつ・あり 19・なし 34", ok))
    lr = D["tables"]["legal"][1]
    old = parse_legal()
    found = all(sum(1 for r in old if r[1] == it) == 1 for it in LEGAL_ITEMS)
    appl = [r[1] for r in lr if r[7].startswith("適合")]
    ok = found and all(x in NUMERIC_JUDGED for x in appl) and all(r[7] in ("適合", "不適合", "要確認") for r in lr) and len(lr) == len(LEGAL_ITEMS) + 8
    out.append(_ck("K09", "LEGAL の置換", f"7 項目 各 1 行・適合は {len(appl)} 行（{'・'.join(appl)}）", "7 項目が見つかる・適合は数値の行だけ", ok))
    t1 = make_totals(fi, 1.0)
    comp = fi["add"]
    ok = (abs(fi["delta"] - 326.4825) <= 1e-6 and abs(comp["外構"] - 204.65) < 1e-9 and abs(comp["太陽光"] - 92.0) < 1e-9 and abs(comp["調査・申請・登記"] - 15.0) < 1e-9
          and abs(comp["予備費"] - 14.8325) < 1e-9 and abs(t1["W0"] - 63044.5175) <= 1e-6 and abs(t1["建物"] - fi["t0"]["建物"] - fi["delta"]) < 1e-9)
    cs_ = a["costs"]
    ok = ok and abs(cs_["frame"] - p["cost_man"]["frame"]) <= 0.01 and abs(cs_["poly_pv"] - p["cost_man"]["roof_material"]) <= 0.01 and abs(cs_["pv"] - p["cost_man"]["pv"]) < 1e-9
    out.append(_ck("K10", "初期費用", f"Δ建物 {fi['delta']:.4f}（外構 {comp['外構']:.2f}・太陽光 {comp['太陽光']:.2f}・調査申請 {comp['調査・申請・登記']:.2f}・予備費 {comp['予備費']:.4f}）・W0 {t1['W0']:.4f}", "326.4825・W0 63,044.5175", ok))
    up, u5 = fi["u_plan"], fi["u_l50"]
    ok = (len(up) == 50 and all(abs(up[t] - 3.0543) <= 1e-3 for t in range(17)) and all(abs(up[t] - 3.7456) <= 1e-3 for t in range(17, 20))
          and all(abs(up[t] - 11.8) <= 1e-3 for t in range(20, 50)) and all(abs(u5[t] - 3.7456) <= 1e-3 for t in range(20, 50)))
    out.append(_ck("K11", "光熱の経路", f"plan {up[0]:.4f}／{up[17]:.4f}／{up[20]:.1f}・l50 {u5[20]:.4f}", "3.0543／3.7456／11.8・l50 3.7456（±1e-3）", ok))
    ok = abs(det["cash20_ex"] - (-138.81)) <= 0.1 and abs(det["diff_poly"] - 233.94) <= 0.05 and abs(det["poly"] - 233.94) <= 0.01
    out.append(_ck("K12", "現金収支", f"20 年 {det['cash20_ex']:.2f}（予備費込み {det['cash20_in']:.2f}）・v8.1 との差 {det['diff_poly']:.2f}", "−138.81±0.1・差 233.94±0.05", ok))
    fin = all(math.isfinite(m["row"][c]) for m in mc for c in ("枯渇50年", "枯渇30年", "終価中央値", "終価10%点"))
    out.append(_ck("K13", "MC の行数", f"{len(mc)} 行", "48 行・全て有限", len(mc) == 48 and fin))
    fr = _csv_rows(ROOT / "finance" / "cash_v74_results.csv")
    fh = fr[0]
    bad, nb = [], 0
    for m in mc:
        if m["variant"] != "base":
            continue
        nb += 1
        c = next(r for r in fr[1:] if r[fh.index("グリッド")] == "MAIN" and r[fh.index("構成ID")] == m["cfg"] and r[fh.index("国保経路")] == "中" and int(r[fh.index("μ(%)")]) == round(m["mu"] * 100))
        for key, tol in (("枯渇50年", 0.001), ("終価中央値", 0.01), ("終価10%点", 0.01)):
            if abs(m["row"][key] - float(c[fh.index(key)])) > tol:
                bad.append((m["cfg"], m["mu"], key))
    out.append(_ck("K14", "MC の基準の再現", f"base {nb} 行・不一致 {len(bad)}", "12 行が cash_v74_results.csv と一致（枯渇±0.001・終価±0.01）", nb == 12 and not bad))
    st0 = D["cv_state0"]
    same = set(CV._T) == set(st0) and all(CV._T[kk] is v for kk, v in st0.items())
    w0 = LO.totals("中", "中", "S0")["W0"]
    fh_ = finance_hash()
    ok = same and LO.UTILITY == 11.8 and abs(w0 - 63371) < 1e-9 and fh_[0] == FINANCE_SHA and fh_[2] == 26
    out.append(_ck("K15", "状態の復元・finance 不変", f"_T 復元 {same}・UTILITY {LO.UTILITY}・W0 {w0:.0f}・finance {fh_[1]}（{fh_[2]} ファイル）", "元のまま・SHA 一致・26 ファイル", ok))
    sm = HL.checks(D["h"])[0]
    nfail = sum(1 for r in sm if r["result"] == HL.NG)
    ok = (abs(D81["en"]["cp_gen"] - 10644.125) < 1e-3 and abs(D81["s2c"]["C0"]["grid"] - 12721.8) < 0.1 and abs(a["leg"]["coverage_c0"] * 100 - 48.69) <= 0.01 and len(sm) == 162 and nfail == 0)
    out.append(_ck("K16", "既存値の不変", f"cp_gen {D81['en']['cp_gen']:.3f}・買電 {D81['s2c']['C0']['grid']:.1f}・C0 建蔽率 {a['leg']['coverage_c0'] * 100:.2f}%・LEGAL {len(sm)} 行・不適合 {nfail}", "10,644.125・12,721.8・48.69%・162 行・不適合 0", ok))
    pr = D["tables"]["pending"][1]
    r3 = a["ev_A"]
    u13 = next(r for r in pr if r[0] == "U13")
    ok = all(r[5] == "要確認" for r in pr) and "C5b・方式 A・P95" in u13[3] and abs(float(u13[4]) - 51.2) <= 0.05 and abs(r3["net_after"] - 51.2) <= 0.05
    out.append(_ck("K17", "要確認", f"{len(pr)} 行・U13 のフォールバック R3 の正味 {r3['net_after']:.2f}", "全行「要確認」・R3 51.2±0.05", ok))
    txt = [csv_text(D["tables"][n]) for n in CSV_NAMES if n != "checks"]
    txt2 = [csv_text(D["tables"][n]) for n in CSV_NAMES if n != "checks"]
    ok = txt == txt2 and all("\r" not in t_ for t_ in txt)
    out.append(_ck("K18", "決定的", "同じ表を 2 回出力して一致・LF のみ", "2 回の write でバイト一致（試験 T14 で write を 2 回実行）", ok))
    return out


def csv_text(tbl) -> str:
    import io
    head, rows = tbl
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    return buf.getvalue()


def checks_rows(D) -> tuple:
    return ["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D["checks"]]


def csv_tables(D) -> dict:
    T = dict(D["tables"])
    if "checks" in D:
        T["checks"] = checks_rows(D)
    return {n: T[n] for n in CSV_NAMES if n in T}


def write_csvs(D, d: Path):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for name, tbl in csv_tables(D).items():
        (d / f"v82_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


# ------------------------------------------------------------------ 収集
_C: dict = {}


def collect() -> dict:
    if "D" in _C:
        return _C["D"]
    D81 = P.collect()
    p = params()
    h = D81["h"]
    a = adopted(D81, p)
    ar = area_table(h, p, D81)
    state0 = dict(CV._T)
    fi = finance_inputs(p, a)
    det = finance_det(p, a, fi)
    mc = finance_mc(p, fi)
    D = dict(D81=D81, h=h, p=p, a=a, ar=ar, fi=fi, det=det, mc=mc, cv_state0=state0, pcs_now=D81["pcs_now"], batt_pcs=D81["batt_pcs"], pcs_limit=D81["pcs_limit"])
    D["tables"] = dict(
        elements=elements_rows(D81, p, ar), spec_sheet=spec_sheet_rows(D81, p, a), area=area_rows(ar), sheets=sheet_rows(p), legal=legal_rows(D, p, a, ar),
        finance_cost=finance_cost_rows(fi), finance_annual=finance_annual_rows(fi, det), finance_mc=mc_csv_rows(mc), pending=pending_rows(D81, p, a))
    D["checks"] = checks82(D)
    _C["D"] = D
    return D


# ------------------------------------------------------------------ グラフ
def graph_site(D, path: Path):
    """配置図の補足・求積図（dist の A-01 は再生成していない）。"""
    plt, G = P._plt()
    from matplotlib.patches import Rectangle
    D81, p, a, ar = D["D81"], D["p"], D["a"], D["ar"]
    fig = plt.figure(figsize=(16, 10), facecolor="white")
    gs = fig.add_gridspec(1, 2, width_ratios=[2.35, 1.0])
    ax, ax2 = fig.add_subplot(gs[0]), fig.add_subplot(gs[1])
    ax2.axis("off")
    P._draw_site(ax, D81, a["case"], G)
    if ax.patches and ax.patches[-1].get_zorder() == 10:       # v8.1 の赤枠は本計画の図では描かない
        ax.patches[-1].remove()
    ax.set_title("本計画（v8.2）C5b の配置・求積（北を上。前提付き。dist の A-01 は再生成していない補足図）", loc="left", color=G.INK, fontsize=13)
    BB = dict(fc="white", ec="none", alpha=0.8, pad=1.0)
    for kk, rc in ar["rects"].items():
        ax.add_patch(Rectangle((rc[0], rc[1]), rc[2] - rc[0], rc[3] - rc[1], fc="#9ecbf0", ec="#1d5f9c", lw=1.4, alpha=0.35, zorder=3))
        w, d = (rc[2] - rc[0]) / 1000.0, (rc[3] - rc[1]) / 1000.0
        cx, cy = (rc[0] + rc[2]) / 2, (rc[1] + rc[3]) / 2
        lab = f"{kk} {w:.3f}×{d:.3f}＝{ar['areas'][kk]:.3f}m²"
        if kk == "BW":
            ax.text(cx, cy + 1000, lab, ha="center", va="center", fontsize=7.5, color="#0b2f57", rotation=90, zorder=12, bbox=BB)
        elif kk == "SS":
            ax.text(cx, rc[1] - 120, lab, ha="center", va="top", fontsize=7.5, color="#0b2f57", zorder=12)
        elif kk == "BS":
            ax.text(cx, rc[1] - 120, lab, ha="center", va="top", fontsize=7.5, color="#0b2f57", zorder=12)
        elif kk == "BN":
            ax.text(cx, rc[1] - 130, lab, ha="center", va="top", fontsize=7.5, color="#0b2f57", zorder=12, bbox=BB)
        else:
            ax.text(cx, rc[3] + 80, lab, ha="center", va="bottom", fontsize=7.5, color="#0b2f57", zorder=12, bbox=BB)
    hl = p["hole"]
    ax.text((hl[0] + hl[2]) / 2 - 450, hl[1] + 1700, "屋根なし（OB-1 の周り 1,000）", ha="center", va="bottom", fontsize=8, color="#444444", zorder=12, bbox=BB)
    ln = [("求積表（m²）", ""), ("建物（壁芯＋庇の先端）", f"{ar['building']:.4f}"), ("R0 既存カーポート 8.800×6.100", f"{ar['r0']:.3f}")]
    for kk, rc in ar["rects"].items():
        ln.append((f"{kk} {(rc[2] - rc[0]) / 1000:.3f}×{(rc[3] - rc[1]) / 1000:.3f}", f"{ar['areas'][kk]:.5f}"))
    ln += [("追加の計", f"{ar['add_sum']:.3f}"), ("建築面積の合計", f"{ar['total']:.4f}"), ("敷地面積（S0・所在不定）", f"{ar['site']:.2f}"),
           ("建蔽率（上限 60%）", f"{ar['coverage'] * 100:.2f}%"), ("余裕", f"{ar['margin']:.2f}m²")]
    y = 0.97
    for i, (l, v) in enumerate(ln):
        ax2.text(0.0, y, l, transform=ax2.transAxes, fontsize=10.5 if i else 12, color=G.INK, va="top", fontweight="bold" if i in (0, len(ln) - 3, len(ln) - 2) else "normal")
        ax2.text(1.0, y, v, transform=ax2.transAxes, fontsize=10.5, color=G.INK, va="top", ha="right")
        y -= 0.052
    y -= 0.03
    for t_ in (f"建築面積 {ar['total']:.2f}m²／建蔽率 {ar['coverage'] * 100:.2f}%（≦60%）", f"増設 {a['gen']['n_add']} 枚・{a['gen']['add_kwp']:.2f}kWp（合計 {a['gen']['n_total']} 枚・{a['gen']['kwp_nameplate']:.2f}kWp）",
               f"柱 {a['posts']['n']} 本（黒丸）・移動 0", "屋根は全面算入（保守側）。1m 後退の緩和は判定に使わない（U7）"):
        ax2.text(0.0, y, t_, transform=ax2.transAxes, fontsize=9.5, color=G.MUTED, va="top")
        y -= 0.045
    fig.text(0.012, 0.012, "v8.2 本計画（前提付き）。dist の図面は再生成していない補足図。所在不定（S0）・費用は ±30%・メーカー見積なし・仮定は docs/pv_plan_v82.md。", fontsize=9, color=G.MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def graph_finance(D, path: Path):
    plt, G = P._plt()
    fi, det, mc = D["fi"], D["det"], D["mc"]
    fig, axs = plt.subplots(1, 2, figsize=(16, 6.5), facecolor="white")
    ax = axs[0]
    t = np.arange(fi["T"])
    ax.plot(t, fi["u_base"], color="#7a7a7a", lw=2, label="基準 11.8")
    ax.plot(t, fi["u_plan"], color="#257de0", lw=2.2, label="plan（効果は 20 年）")
    ax.plot(t, fi["u_l50"], color="#d03030", lw=1.6, ls="--", label="plan_l50（50 年続く・楽観）")
    ax.set_xlabel("入居後の年 t（0＝1 年目）")
    ax.set_ylabel("光熱 万円/年")
    ax.set_ylim(0, 13.5)
    ax2 = ax.twinx()
    ax2.bar(t, det["cum"], color="#9ecbf0", alpha=0.55, width=0.8, label="累計の差（plan。Δ初期込み）")
    ax2.axhline(0, color="#555555", lw=0.8)
    ax2.set_ylabel("累計の差 万円（初期費用 326 を含む）")
    ax.set_title(f"光熱の年次経路と累計の差（20 年で約 {det['cash20_ex']:.0f}〜{det['cash20_in']:.0f} 万円、50 年続けば約 {det['cash50_ex']:+.0f} 万円）", loc="left", color=G.INK, fontsize=11.5)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="center right", bbox_to_anchor=(0.99, 0.40), fontsize=8.5)
    ax = axs[1]
    vs = D["p"]["finance"]["variants"]
    cols = {"base": "#7a7a7a", "plan": "#257de0", "plan_high": "#e0a000", "plan_l50": "#d03030"}
    mus = D["p"]["finance"]["mus"]
    w = 0.2
    for i, v in enumerate(vs):
        ys = [mc_pick(mc, "B65", mu, v)["row"]["枯渇50年"] for mu in mus]
        xs = np.arange(len(mus)) + (i - 1.5) * w
        ax.bar(xs, ys, width=w, color=cols[v], label=v)
        for x_, y_ in zip(xs, ys):
            ax.text(x_, y_, f"{y_:.2f}", ha="center", va="bottom", fontsize=7.5, color=G.INK)
    for j, mu in enumerate(mus):
        b, pl = mc_pick(mc, "B65", mu, "base")["row"], mc_pick(mc, "B65", mu, "plan")["row"]
        dm = (pl["終価中央値"] / b["終価中央値"] - 1) * 100
        ax.text(j, -0.12 * max(r["row"]["枯渇50年"] for r in mc if r["cfg"] == "B65"), f"終価中央値 plan−base {dm:+.2f}%", ha="center", va="top", fontsize=8.5, color=G.MUTED)
    ax.set_xticks(np.arange(len(mus)))
    ax.set_xticklabels([f"μ {int(round(m * 100))}%" for m in mus])
    ax.set_ylabel("枯渇確率 50 年 %")
    ax.set_title("B65（65/35）の枯渇確率（N=100,000・国保 中・R3）", loc="left", color=G.INK, fontsize=11.5)
    ax.legend(fontsize=8.5, loc="upper right")
    fig.suptitle("本計画（v8.2）の資金計画への影響（finance は変更していないオーバーレイ・前提付き・±30%・メーカー見積なし）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_site(D, docs / "pv_plan_v82_site.png")
    graph_finance(D, docs / "pv_plan_v82_finance.png")


# ------------------------------------------------------------------ 文書
def _mc(D, cfg, mu, v):
    return mc_pick(D["mc"], cfg, mu, v)["row"]


def _b65(D):
    b, pl = _mc(D, "B65", 0.04, "base"), _mc(D, "B65", 0.04, "plan")
    return b, pl, pl["枯渇50年"] - b["枯渇50年"], pl["終価中央値"] - b["終価中央値"], (pl["終価中央値"] / b["終価中央値"] - 1) * 100, pl["終価10%点"] - b["終価10%点"]


def conclusion_lines(D) -> list:
    a, ar, det, fi = D["a"], D["ar"], D["det"], D["fi"]
    g, e = a["gen"], a["ev"]
    b, pl, dd, dm, dmp, d10 = _b65(D)
    return [
        f"1. **本計画に C5b の売電案（方式 B・PH）を採用する（前提付き）**。増設 {g['n_add']} 枚・{g['add_kwp']:.2f}kWp（合計 {g['n_total']} 枚・{g['kwp_nameplate']:.2f}kWp）、追加屋根 {ar['add_sum']:.3f}m²・柱 {a['posts']['n']} 本（移動 0）、余剰は売電（8.5 円/kWh）。",
        f"2. 年間発電 {g['total_gen']:,.0f}kWh（既存 {a['gen0']['total_gen']:,.0f}）、買電減 {e['buy_cut']:,.0f}kWh/年、売電 {e['sale']:,.0f}kWh/年、年の利得 {e['gain_yen']:,.0f} 円。停電時の台数は日射ゼロ／曇天／晴天平均で 0／2／6 → 0／2／9、h48 {a['out']['h48']:.1f} は不変。",
        f"3. **建蔽率 {ar['coverage'] * 100:.2f}%**（上限 60%、余裕 {ar['margin']:.2f}m²。建築面積 {ar['total']:.4f}m²。屋根は全面算入）。OB-1 との離れは 1,000（規則ちょうど。旧 1,100）。",
        f"4. **PV の増分としての評価（v8.1、ポリカ屋根を架けることは前提）**: 20 年正味 税引前 {e['net_pre']:.1f}／**税引後 {e['net_after']:.1f} 万円**、回収 {e['payback_pre']:.1f}／{e['payback_after']:.1f} 年。",
        f"5. **屋根も含めた世帯の現金（v8.2）**: 20 年で **約 {det['cash20_ex']:.0f} 万円**（予備費込み {det['cash20_in']:.0f}。屋根そのもの {det['poly']:.1f} 万円を雨よけ・日よけとして払う）。50 年続けば **約 {det['cash50_ex']:+.0f} 万円**（感度）。",
        f"6. 資産全体（W0 {fi['t0']['W0']:,.0f}→{fi['t0']['W0'] - fi['delta']:,.1f} 万円、{-fi['delta'] / fi['t0']['W0'] * 100:.2f}%）への影響は小さい。B65・μ4% の枯渇 50 年 {b['枯渇50年']:.3f}→{pl['枯渇50年']:.3f}%（{dd:+.3f}pt）、終価中央値 {dmp:+.2f}%。",
        "7. 本番の定義（spec.yaml の既存行・図面・3D・finance）は凍結のため書き換えない。spec.yaml の新キー `pv_plan_v82` と本モジュールで重ね（オーバーレイ）、置換は 11 章の置換表で宣言する。finance は変更していない。",
        "8. この採用は前提付き。**U13（売電契約）が否なら R3（C5b・方式 A・P95、売電なし）に戻る**（税引後 51.2 万円。屋根と 10 枚はそのまま）。10kW の区分・OB-1 の規制・梁の連結・積雪風・税は要確認（10 章）。",
        "9. 数値はすべて ±30%・メーカー見積なし・所在不定（S0）の日射モデル。税は 2026 年時点の一般論の仮定で、実際の判断は税理士・電力会社・自治体に確認する。",
    ]


def build_md(D) -> str:
    p, a, ar, det, fi, D81 = D["p"], D["a"], D["ar"], D["det"], D["fi"], D["D81"]
    g, e, k, lg = a["gen"], a["ev"], a["clr"], a["leg"]
    T = csv_tables(D)
    b, pl, dd, dm, dmp, d10 = _b65(D)
    L = []
    w = L.append
    w("# v8.2 C5b の売電案（C5b・方式 B・PH）の本計画への反映（前提付き）\n")
    w("> この採用は前提付き。U13（売電契約）が否なら R3 に戻る。数値はすべて ±30%・メーカー見積なし・所在不定（S0）。本番の既存データ・図面・3D・finance は書き換えず、オーバーレイで重ねる。\n")
    w("## 1. 結論\n")
    L.extend(conclusion_lines(D))
    w("\n## 2. 依頼と反映の範囲\n")
    w("施主の依頼: 「C5b の売電案を本計画に反映して」。「本計画」＝本番（v6.9 の間取り・v7.0 のコンセント・S0 敷地・外構 4 系統・カーポート 25 枚・逆潮流なし）に、v8.1 の推奨 R1（C5b・方式 B・PH）を**採用案として**加えること。\n")
    w(_tbl(["範囲", "反映のしかた", "本書の章"], [
        ["本番の定義（spec.yaml）", "新キー `pv_plan_v82` を末尾に追記。既存キーは変えず、`supersedes` で「v8.2 以降はこちらを正とする」を宣言", "11"],
        ["外構の形（屋根・パネル・柱）", "v8.1 の C5b の幾何をそのまま採用。座標表を CSV に出す", "4"],
        ["発電・自家消費・売電・停電", "v8.1 の C5b・B・PH の値を採用（再計算しない）", "3"],
        ["建築面積・建蔽率・求積", "55.47% を本計画の値とし、求積表と補足図を作る", "5"],
        ["図面・LEGAL_CHECK", "凍結のため再生成しない。53 枚の影響表と置換行の表を作る", "6・7"],
        ["3D・CG・IFC", "再生成しない。`stale_note_v82` を追記", "12"],
        ["電気（系統・PCS）", "逆潮流なし → 余剰売電、増設 10 枚の直流は OB-1a のハイブリッド PCS へ（PH）。変更点を表で", "8"],
        ["資金計画（finance）", "finance は変更していない。読むだけで入力を一時的に差し替えて再計算するオーバーレイ", "9"],
        ["前提・要確認", "確認が済んでいない事項ごとにフォールバックを決める", "10"],
        ["ブリーフ・README", "ブリーフ 88 章を append、README に v8.2 の 3 種の行", "14"],
    ]))
    w("\n**凍結の範囲と理由**（本番の生成コードを書き換えて反映することはできない）:\n")
    w("- `src/` の既存 `.py` は全ファイルが `tests/test_v80.py::test_t02`・`tests/test_v81.py::test_t02`（着手前 HEAD と SHA256 一致）で固定され、`dist/`（図面 53 枚・DXF・PNG・`LEGAL_CHECK.md`・`index.json`）は凍結コードからの再生成ハッシュで固定されている。`house_legal` の行数も 162 行に固定。spec.yaml は追記専用（test_v80/v81 の t03）。")
    w("- finance/ を 1 バイトでも変える（新規ファイルの追加も同じ）と、`tests/test_v75.py`〜`test_v81.py` の finance 不変の試験など少なくとも 8 本が落ちる（仕様書執筆時の調査）。そのため **finance は変更していない**。初期費用と光熱の年次経路を一時的に差し替えて再計算するオーバーレイで反映し、結果は docs に出す。")
    w("- test_v80.py・test_v81.py の正規表現（`pv_[a-z]+_v8[2-9]`・`_v8[2-9]$`・ブリーフ 87 章以上）は v8.2 の追加をそのまま許す。既存テストは編集していない。\n")
    w("## 3. 採用案の諸元（v8.1 の C5b・方式 B・PH。再計算しない）\n")
    w(_tbl(["項目", "値", "出どころ"], [
        ["追加屋根", f"{ar['add_sum']:.3f}m²（西区画の穴あき＋南の帯 SS＋S1＋S2）", "v81_roofs.csv"],
        ["増設", f"{g['n_add']} 枚・{g['add_kwp']:.2f}kWp（BN 2・BW 4・S1 2・S2 2）。合計 {g['n_total']} 枚・{g['kwp_nameplate']:.2f}kWp（モデル {g['kwp_total']:.4f}）", "v81_blocks.csv・v81_cases.csv"],
        ["発電", f"増設 {g['add_gen']:,.1f}kWh/年、合計 {g['total_gen']:,.1f}", "v81_cases.csv"],
        ["買電減", f"{e['buy_cut']:,.1f}kWh/年（{e['buy_cut'] * 35:,.0f} 円/年。PH でも P95 と同じ）", "v81_surplus.csv"],
        ["売電量（PH）", f"{e['sale']:,.1f}kWh/年 × 8.5 円 ＝ {e['sale'] * 8.5:,.0f} 円/年", "同上"],
        ["年の利得", f"{e['gain_yen']:,.0f} 円/年", "同上"],
        ["費用（v8.1 の判定用）", f"PV 増分 {e['incr']:.2f}＋PH {e['pcs_cost']:.1f}＋連系 {e['conn']:.1f}＝{e['cost_init']:.2f} 万円", "同上"],
        ["費用（全額）", f"架台 {p['cost_man']['frame']}＋屋根材 {p['cost_man']['roof_material']}＋PV {p['cost_man']['pv']}＝{p['cost_man']['frame'] + p['cost_man']['roof_material'] + p['cost_man']['pv']:.2f}（PV 屋根）、＋PH 10＋連系 15 ＝ **{det['init']:.2f} 万円**", "v81_costs.csv"],
        ["20 年正味", f"税引前 {e['net_pre']:.1f}／税 {e['tax_total']:.2f}／税引後 {e['net_after']:.2f} 万円、回収 {e['payback_pre']:.1f}／{e['payback_after']:.1f} 年", "v81_surplus.csv"],
        ["税（年次、限界税率 中）", f"1〜17 年 {e['sched'][0]['tax']:,.0f} 円、18〜20 年 {e['sched'][17]['tax']:,.0f} 円", "v81_tax.csv"],
        ["建蔽率", f"{lg['coverage'] * 100:.2f}%（余裕 {lg['margin_m2']:.2f}m²、1m 後退の参考 {lg['coverage_relaxed'] * 100:.2f}%）", "v81_cases.csv"],
        ["判定", f"G1〜G8 適合（G2 OB-1 との距離 {k['g2']:.1f}、G3 有効高さ {k['g3']:.1f}、G7 {k['g7']:.1f}、G8 {k['g8']:,.0f}）", "v81_cases.csv"],
        ["柱", f"{a['posts']['n']} 本（西 10＋S1 2＋S2 3）、移動 {a['posts']['moved']}、最大スパン {a['posts']['span_max']:,.0f}mm", "v81_posts.csv"],
        ["停電", f"日射ゼロ／曇天／晴天平均 {a['out']['by']['zero']['n_units']}／{a['out']['by']['cloudy']['n_units']}／{a['out']['by']['avg']['n_units']} 台、曇天続き {a['out']['cloudy_days']:.2f} 日、h48 {a['out']['h48']:.1f}（売電は停電時の運転に影響しない）", "v81_cases.csv"],
    ]))
    w("\n諸元表（既存 v6.9 本番との対比）は `docs/pv_plan/v82_spec_sheet.csv`:\n")
    w(_tbl(T["spec_sheet"][0][:5], [r[:5] for r in T["spec_sheet"][1]]))
    w("\n## 4. 採用案の形（屋根・パネル・柱・穴）\n")
    w("v8.1 の C5b の幾何をそのまま採用する。屋根は既存と同じ面（3°・北が高い・方位 12.28°・パネル面南端 z＝FGL＋2,600＋(y−cy0)·tan3°、屋根下端はそれ −100）。既存の 25 枚は動かさない。西の架台は独立し x＝4,990 で既存とエキスパンション（v8.1 B12）。")
    w(f"穴 [1,890, −10,295, 4,990, −5,595] は OB-1 の周り 1,000 を空ける（屋根を架けない。縁に樋・鼻隠し。U6）。柱は {a['posts']['n']} 本（移動 0、最大片持ち {a['posts']['cantilever_max']:,.0f}mm）。")
    w("座標表は `docs/pv_plan/v82_elements.csv`（屋根矩形 6・パネル 10・柱 15・穴 1）、図は `docs/pv_plan_v82_site.png`。\n")
    w(_tbl(["矩形", "x0", "y0", "x1", "y1", "面積 m²"], [[kk, *rc, f"{ar['areas'][kk]:.5f}"] for kk, rc in ar["rects"].items()]))
    w("\n## 5. 建築面積・建蔽率・求積\n")
    w(f"建築面積 ＝ 建物 {ar['building']:.4f}（`HL.summary`）＋ R0 {ar['r0']:.2f} ＋ 追加 {ar['add_sum']:.3f} ＝ **{ar['total']:.4f}m²**。÷ 敷地 {ar['site']:.2f} ＝ **建蔽率 {ar['coverage'] * 100:.2f}%**（≦ 60%、余裕 {ar['margin']:.2f}m²）。"
      f"屋根は全面算入（保守側）。1m 後退の緩和（参考 {lg['coverage_relaxed'] * 100:.2f}%）は判定に使わない（U7）。容積率 {ar['far'] * 100:.2f}% は不変（壁のない屋根は床面積に入らない【仮定】）。\n")
    w("**求積表**（矩形の寸法×寸法＝面積。`docs/pv_plan/v82_area.csv`）:\n")
    w(_tbl(["区画", "矩形", "幅 m", "奥行 m", "面積 m²", "備考"], [[r[0], (f"[{r[1]}, {r[2]}, {r[3]}, {r[4]}]" if r[1] else "—"), r[5] or "—", r[6] or "—", r[7], r[8]] for r in T["area"][1]]))
    w(f"\n検算: 6 矩形どうし・R0・庇との交差面積は最大 {max(ar['max_int_pair'], ar['max_int_r0'], ar['max_int_canopy']):.1e}m²（辺で接するだけ）、6 矩形の和集合と v8.1 の追加ポリゴンの対称差は {ar['symdiff']:.1e}m²。"
      f"S1 は玄関ポーチの南端の上（{ar['s1_porch']:.3f}m²）に架かるが、ポーチは建築面積に入っていないので二重計上しない。敷地の座標求積（A-01 の表）は変わらない。\n")
    w("## 6. 図面への影響（再生成しない。影響表と補足で持つ）\n")
    w("`dist/index.json` の 53 枚を全部読み、影響のある 19 枚を表にした（残り 34 枚は影響なし。建物の平面・立面・断面・建具・内装・設備は変わらない）。全 53 枚は `docs/pv_plan/v82_sheets.csv`。\n")
    w(_tbl(["番号", "名称", "内容", "代替"], [[r[0], r[1], r[3], r[4]] for r in T["sheets"][1] if r[2] == "あり"]))
    w("\n## 7. 法規チェックの置換と追加\n")
    w("`dist/LEGAL_CHECK.md` の行は書き換えない。次の 7 項目を旧（計画・判定）と新（計画・判定）で並べ、新しい行を 8 つ足す（`docs/pv_plan/v82_legal.csv`）。**判定の規則**: 新の判定が「適合」でよいのは数値で決まる行（建蔽率・民法 234 条・有効高さ・門扉）だけ。制度・契約・届出・構造・税の行はすべて要確認とし、適合にしない。\n")
    w(_tbl(["項目", "旧の判定", "新の計画", "新の判定", "要確認番号"], [[r[1], r[5], r[6], r[7], r[8] or "—"] for r in T["legal"][1]]))
    w("\n## 8. 電気（系統・PCS）の変更点\n")
    pc, pb, lim = D["pcs_now"], D["batt_pcs"], D["pcs_limit"]
    w(_tbl(["項目", "既存（v5.6〜v8.1 本番）", "本計画（v8.2）", "要確認"], [
        ["連系", "低圧・逆潮流なし（受電点 CT で負荷追従・RPR）", "低圧・逆潮流あり（余剰売電）。受電点の出力抑制制御は「売電の上限（契約・系統の条件）」のためだけに残す【仮定】", "U13"],
        ["PCS", f"柱の PCS {pc:g}kW（25 枚）＋蓄電 PCS {pb:g}kW（OB-1a）", f"同じ 2 台。増設 10 枚の直流は OB-1a のハイブリッド PCS の PV 入力へ（PH）。PV の AC 上限 {pc:g}＋{pb:g}。蓄電 PCS {pb:g} ≧ 柱 PCS {pc:g}（停電時の AC 結合充電の条件）は不変。PCS 合計 {pc + pb:.1f}kW ≦ {lim:g}kW", "U11"],
        ["計量", "—", "売電メーター（電力会社の取引用）を追加【仮定】", "U13"],
        ["区分", "10kW 未満の扱い（逆潮流なし）", f"モジュール合計 {g['kwp_nameplate']:.2f}kWp（銘板）。10kW 以上の扱い（小規模事業用電気工作物、FIT/非 FIT の区分・地域活用要件）", "U3・U13"],
        ["停電時", "自立運転", f"自立運転で売電しない。運転台数・h48 は v8.1 C5b の値（売電の有無で変わらない）", "—"],
    ]))
    w("\nハイブリッド PCS の PV 入力の有無・容量・MPPT・充放電との共用は U11。図（A-02Z・A-02Z2）は描き直さず、この表で持つ。\n")
    w("## 9. 資金計画（finance）への反映\n")
    w("### 9.1 方法（オーバーレイ）\n")
    w("finance は変更していない。`src/pv_plan_v82.py` が `land_option`・`cash_v74`・`portfolio_mc` を import して**読むだけ**で、(1) `LO.totals(\"中\",\"中\",\"S0\")` の複製に初期費用の増分と光熱の年次経路を足し、"
      "(2) `finance_patch`（contextmanager）で `CV._T[\"t\"]` を一時的に差し替えて `CV.run_row` を呼び、(3) finally で必ず元に戻す。共通乱数（seed 20261125）で差を見る。")
    w("### 9.2 初期費用（中。v8.1 の単価・±30%・メーカー見積なし）\n")
    w(_tbl(["finance の項目", "追加 万円", "内訳"], [
        ["外構", f"{fi['add']['外構']:.2f}", f"架台 {p['cost_man']['frame']}＋屋根材 {p['cost_man']['roof_material']}"],
        ["太陽光", f"{fi['add']['太陽光']:.2f}", f"PV {p['cost_man']['pv']}＋PH {p['cost_man']['ph_wiring']}"],
        ["調査・申請・登記", f"{fi['add']['調査・申請・登記']:.2f}", "系統連系（工事費負担金を除く）"],
        ["予備費", f"{fi['add']['予備費']:.4f}", f"（外構＋太陽光）× {fi['cont']}（中 5%）"],
        ["**計（Δ建物）**", f"**{fi['delta']:.4f}**", f"W0 {fi['t0']['W0']:,.0f} → {fi['t0']['W0'] - fi['delta']:,.4f}"],
    ]))
    w("\n設計・監理・取得税・家屋の固定資産税は足さない（壁のない屋根は家屋に当たらない【仮定】、償却資産税は 0 の前提。U15）。finance の既存単価（カーポート架構 11 万円/m²・太陽光 約 37 万円/kWp）で数えると高くなる（v8.1 の単価に合わせた）。"
      f"変種 plan_high は ×1.3（Δ {fi['delta'] * 1.3:.2f}）、参考に ×0.7（Δ {fi['delta'] * 0.7:.2f}、MC は回さない）。\n")
    w("### 9.3 光熱の年次経路\n")
    w(f"utility[t] ＝ {fi['util0']:g} − 買電減 {fi['buy']:.4f} − 売電収入 {fi['sale']:.4f} ＋ 売電の税[t]（万円/年。t＝0 が入居 1 年目）。売電収入は finance に収入の行がないので光熱の減額として入れる【仮定】。国保の配列は変えない（売電所得による国保の増加は税に含めた）。\n")
    w(_tbl(["t（年目）", "売電の税 万円", "utility 万円/年"], [
        ["0〜16（1〜17 年目）", f"{fi['tax_plan'][0]:.4f}", f"**{fi['u_plan'][0]:.4f}**"],
        ["17〜19（18〜20 年目）", f"{fi['tax_plan'][17]:.4f}", f"**{fi['u_plan'][17]:.4f}**"],
        ["20〜49（plan。効果は 20 年で終わる＝保守側）", "—", f"{fi['u_plan'][20]:.1f}"],
        ["20〜49（plan_l50。50 年続く・PCS 交換や撤去費なし＝楽観）", f"{fi['tax'][-1]:.4f}", f"{fi['u_l50'][20]:.4f}"],
    ]))
    w("\n### 9.4 現金収支（MC なし）\n")
    w(f"- PV の増分としての評価（v8.1、ポリカ屋根を架けることは前提）: 20 年正味 税引後 **{det['net_after']:+.1f} 万円**")
    w(f"- 屋根も含めた世帯の現金（v8.2）: 20 年 **約 {det['cash20_ex']:.0f} 万円**（利得 {det['gain20']:.2f}、税 −{det['tax20']:.2f}、初期 −{det['init']:.2f}。予備費込み {det['cash20_in']:.2f}。屋根 {det['poly']:.2f} 万円を雨よけ・日よけとして払う）")
    w(f"- 50 年続いた場合（感度）: 約 **{det['cash50_ex']:+.0f} 万円**（{det['cash20_ex']:.0f} ＋ 年 {fi['u_base'][0] - fi['u_l50'][20]:.4f} 万円 × 30 年。PCS 交換・撤去費なしの楽観）")
    w(f"\n差 {det['diff_poly']:.2f} 万円は屋根そのもの（{det['poly']:.2f}）で、v8.1 の評価は屋根を架けることを前提にした PV の増分である。年ごとは `docs/pv_plan/v82_finance_annual.csv`、費用は `v82_finance_cost.csv`。\n")
    w("### 9.5 モンテカルロ（N=100,000・seed 20261125・規則 R3・国保 中）\n")
    w(f"構成 B65（主。v7.4 の推奨 65/35）・B60・B100・C3（参考）× μ 3/4/5% × 変種 4 ＝ 48 行（`docs/pv_plan/v82_finance_mc.csv`）。base は `finance/cash_v74_results.csv` の MAIN 行と一致（K14）。B65 の結果:\n")
    rows = []
    for mu in p["finance"]["mus"]:
        for v in p["finance"]["variants"]:
            r, bb = _mc(D, "B65", mu, v), _mc(D, "B65", mu, "base")
            rows.append([f"{int(round(mu * 100))}%", v, f"{r['元本']:,}", f"{r['枯渇50年']:.3f}", f"{r['枯渇50年'] - bb['枯渇50年']:+.3f}", f"{r['終価中央値']:,.1f}", f"{r['終価中央値'] - bb['終価中央値']:+,.1f}", f"{r['終価10%点'] - bb['終価10%点']:+,.1f}"])
    w(_tbl(["μ", "変種", "元本 万円", "枯渇50年 %", "Δpt", "終価中央値 万円", "Δ", "Δ10%点"], rows))
    w(f"\nB65・μ4%: 枯渇 50 年 {b['枯渇50年']:.3f}→{pl['枯渇50年']:.3f}%（{dd:+.3f}pt）、終価中央値 {b['終価中央値']:,.1f}→{pl['終価中央値']:,.1f}（{dm:+,.1f} 万円・{dmp:+.2f}%）、10% 点 {d10:+,.1f} 万円。"
      f"元本が {fi['delta']:.0f} 万円減り、20 年の光熱が約 {det['util_cut_20']:.0f} 万円減る差し引きで、資金計画への影響は小さい。数値は CSV を見る（符号は断定しない）。\n")
    w("## 10. 前提・要確認とフォールバック\n")
    w("この採用は前提付き。次の事項は確認が済んでいない（`docs/pv_plan/v82_pending.csv`）。判定はすべて要確認で、否だった場合の代替を決めてある。\n")
    w(_tbl(["ID", "内容", "確認先", "否だった場合の代替（フォールバック）", "その場合の正味（税引後）万円", "判定"], T["pending"][1]))
    w("\n## 11. 本番の置換表（supersedes）\n")
    w("spec.yaml の既存行は 1 文字も変えない。v8.2 以降は次の new を正とする（`pv_plan_v82.supersedes`）。\n")
    w(_tbl(["キー", "旧", "新"], [[s["key"], s.get("old", "—"), s["new"] if not isinstance(s["new"], list) else "［" + "→".join(s["new"]) + "］"] for s in p["supersedes"]]))
    w("\n## 12. 3D・CG・IFC・dist\n")
    w("3D・CG・IFC・dist の 2D 図面は再生成しない（凍結コードは追加屋根を描けない。Blender・CG の環境も無い）。`dist/` は `render_log.json` への `stale_note_v82` の追記だけで、他は 1 バイトも変えない。")
    w(f"\n`stale_note_v82`: {STALE_V82}\n")
    w("`stale_since` は \"v7.0\" のまま。補足図は `docs/pv_plan_v82_site.png`（配置・求積）と `docs/pv_plan_v82_finance.png`（資金計画）。\n")
    w("## 13. 既存値の不変\n")
    ck = {c["no"]: c for c in D["checks"]}
    w(_tbl(["項目", "値", "判定"], [
        ["cp_gen・S2 C0 の買電・C0 建蔽率・LEGAL 162 行・不適合 0", ck["K16"]["value"], "合格" if ck["K16"]["ok"] else "不合格"],
        ["finance のハッシュ・状態の復元・W0 63,371", ck["K15"]["value"], "合格" if ck["K15"]["ok"] else "不合格"],
        ["v8.1 の C5b の値", ck["K02"]["value"], "合格" if ck["K02"]["ok"] else "不合格"],
    ]))
    w("\n## 14. 生成物・実行方法・試験\n")
    w("- `src/pv_plan_v82.py`・`docs/pv_plan_v82.md`・`docs/pv_plan/v82_{" + ",".join(CSV_NAMES) + "}.csv`（10 本）・`docs/pv_plan_v82_{site,finance}.png`・`spec.yaml` の `pv_plan_v82`（追記のみ）・`tests/test_v82.py`")
    w("- `docs/kawazanyo_design_brief_v3.md` に 88 章を append、README に v8.2 の行、`dist/render/render_log.json` に `stale_note_v82`。")
    w("- 実行: `python3 src/pv_plan_v82.py --write`（v7.8〜v8.1 の `--write` は再実行しない。v7.8 / v7.9 は 84/85 章以降を置き換える）。試験: `python3 -m pytest tests/test_v82.py -q`。")
    w("- 検査 K01〜K18（`docs/pv_plan/v82_checks.csv`）:\n")
    w(_tbl(["番号", "項目", "値", "基準", "判定"], T["checks"][1]))
    return "\n".join(L) + "\n"


def brief_text(D) -> str:
    p, a, ar, det, fi = D["p"], D["a"], D["ar"], D["det"], D["fi"]
    g, e, k = a["gen"], a["ev"], a["clr"]
    b, pl, dd, dm, dmp, d10 = _b65(D)
    L = []
    w = L.append
    w("## 88. C5b の売電案の本計画への反映（v8.2）\n")
    w("### 88.1 依頼と反映の範囲\n")
    w("施主の依頼: 「C5b の売電案を本計画に反映して」。本番の生成コード（src の既存 .py）・図面（dist）・finance・spec.yaml の既存行は試験で凍結されており書き換えられない。"
      "そのため採用案を spec.yaml の新キー `pv_plan_v82`（追記のみ）と `src/pv_plan_v82.py` で定義し、本番の値に重ねる（オーバーレイ）。置き換わる箇所は置換表で宣言する。**この採用は前提付き**（U13 売電契約が否なら R3＝売電なしに戻る）。\n")
    w("### 88.2 採用案（C5b・方式 B・PH）の諸元\n")
    w(f"増設 {g['n_add']} 枚・{g['add_kwp']:.2f}kWp（合計 {g['n_total']} 枚・{g['kwp_nameplate']:.2f}kWp）、追加屋根 {ar['add_sum']:.3f}m²・柱 {a['posts']['n']} 本（移動 0）。年間発電 {g['total_gen']:,.0f}kWh、買電減 {e['buy_cut']:,.0f}kWh/年、売電 {e['sale']:,.0f}kWh/年（8.5 円）、"
      f"年の利得 {e['gain_yen']:,.0f} 円。PV の増分としての 20 年正味は税引前 {e['net_pre']:.1f}／税引後 {e['net_after']:.1f} 万円（v8.1。ポリカ屋根を架ける前提）。停電時の台数 0／2／6 → 0／2／9、h48 {a['out']['h48']:.1f} は不変。"
      f"PCS は柱 9.5kW と蓄電 9.9kW の 2 台のままで、増設 10 枚の直流は OB-1a のハイブリッド PCS へ（PH。逆潮流あり・低圧・合計 19.4kW ≦ 49.5kW）。\n")
    w("### 88.3 建築面積・建蔽率・図面と法規への影響\n")
    w(f"建築面積 {ar['total']:.4f}m²（建物 {ar['building']:.2f}＋R0 {ar['r0']:.2f}＋追加 {ar['add_sum']:.3f}）、**建蔽率 {ar['coverage'] * 100:.2f}%**（上限 60%、余裕 {ar['margin']:.2f}m²。屋根は全面算入）。"
      f"求積表は矩形 6 つ（BN・BW・BS・SS・S1・S2。重なりなし）。OB-1 と屋根の離れ {k['g2']:,.0f}mm（規則ちょうど。旧 1,100）、有効高さ {k['g3']:,.1f}mm、門扉との差 {k['g7']:.1f}mm、境界 {k['g8']:,.0f}mm。"
      "図面 53 枚のうち影響があるのは 19 枚（A-00・A-01・A-02・A-02D・A-02X・A-02Z・A-02Z2・A-11〜A-17・S-02・S-04・M-01・M-07・E-03）で、dist は再生成せず補足図 `docs/pv_plan_v82_site.png`・"
      "求積 `v82_area.csv`・置換行 `v82_legal.csv` で代替する。法規は 7 項目を置換し 8 行を追加。数値の行（建蔽率・民法 234 条・有効高さ・門扉）だけ適合、制度・契約・届出・構造・税は要確認。"
      "3D・CG・IFC は再生成せず `render_log.json` に `stale_note_v82` を追記した。\n")
    w("### 88.4 資金計画への反映\n")
    w(f"**finance は変更していない**。finance の関数を読むだけで、初期費用（Δ建物 {fi['delta']:.2f} 万円＝外構 {fi['add']['外構']:.2f}＋太陽光 {fi['add']['太陽光']:.2f}＋調査申請 {fi['add']['調査・申請・登記']:.2f}＋予備費 {fi['add']['予備費']:.2f}。W0 {fi['t0']['W0']:,.0f}→{fi['t0']['W0'] - fi['delta']:,.1f}）と"
      f"光熱の年次経路（{fi['u_plan'][0]:.4f}→{fi['u_plan'][17]:.4f}→{fi['u_plan'][20]:.1f} 万円/年）を一時的に差し替えて再計算し、必ず元に戻す（オーバーレイ）。現金収支は次の 3 行を並べて読む。\n")
    w(f"- PV の増分としての評価（v8.1、ポリカ屋根を架けることは前提）: 20 年正味 税引後 **{det['net_after']:+.1f} 万円**")
    w(f"- 屋根も含めた世帯の現金（v8.2）: 20 年 **約 {det['cash20_ex']:.0f} 万円**（屋根 {det['poly']:.1f} 万円を雨よけ・日よけとして払う）")
    w(f"- 50 年続いた場合（感度）: 約 **{det['cash50_ex']:+.0f} 万円**\n")
    w(f"MC（N=100,000・B65・μ4%）: 枯渇 50 年 {b['枯渇50年']:.3f}→{pl['枯渇50年']:.3f}%（{dd:+.3f}pt）、終価中央値 {dmp:+.2f}%、10% 点 {d10:+,.1f} 万円。資金計画への影響は小さい。\n")
    w("### 88.5 前提・要確認とフォールバック\n")
    w("次はいずれも要確認で、前提付きの採用である。" + "／".join(f"{r[0]}（{r[1].split('（')[0].split('、')[0]}）" for r in D["tables"]["pending"][1][:7]) + "。"
      "主なフォールバック: U13 が否なら R3（C5b・方式 A・P95、税引後 51.2 万円）、U11 が否なら P95（93.4 万円）、U10 が否なら穴を広げる。数値は ±30%・メーカー見積なし・所在不定。税は税理士に確認。\n")
    w("### 88.6 生成物\n")
    w("`src/pv_plan_v82.py`・`docs/pv_plan_v82.md`・`docs/pv_plan/v82_*.csv`（10 本）・`docs/pv_plan_v82_{site,finance}.png`・`spec.yaml` の `pv_plan_v82`（追記のみ）・`tests/test_v82.py`。"
      "注意: v7.8〜v8.1 の `--write` は v8.2 では再実行しない（v7.8 / v7.9 は 84/85 章以降を置き換える）。v8.0 / v8.1 の `--write` を後から実行しても 88 章・README の v8.2 の行・`stale_note_v82` は残る。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    a, ar, det = D["a"], D["ar"], D["det"]
    g, e = a["gen"], a["ev"]
    return (f"**v8.2**（C5b の売電案の本計画への反映）: v8.1 の推奨 R1（C5b・方式 B・PH）を本計画に採用（前提付き）。増設 {g['n_add']} 枚・{g['add_kwp']:.2f}kWp（合計 {g['n_total']} 枚・{g['kwp_nameplate']:.2f}kWp）・追加屋根 {ar['add_sum']:.3f}m²・"
            f"建蔽率 {ar['coverage'] * 100:.2f}%・売電 {e['sale']:,.0f}kWh/年。PV の増分は 20 年正味 税引後 {e['net_after']:.1f} 万円、屋根も含めた世帯の現金は約 {det['cash20_ex']:.0f} 万円。"
            "既存の本番データ・図面・3D・finance は凍結のため書き換えず、spec.yaml の新キー `pv_plan_v82` でオーバーレイ（置換表つき）。finance は変更していない（読むだけで再計算）。"
            "売電契約（U13）・10kW の区分・OB-1 の規制ほかは要確認で、否ならフォールバック（売電なし R3）。`dist/render/render_log.json` に `stale_note_v82`。"
            "`python3 src/pv_plan_v82.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v82.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d["stale_note_v82"] = STALE_V82
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    """88 章の append。既に 88 章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。87 章以前は変えない。"""
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    new = brief_text(D)
    i = t.find("\n## 88. ")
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
    art = "- `docs/pv_plan_v82.md`・`docs/pv_plan/v82_*.csv`・`docs/pv_plan_v82_{site,finance}.png`（v8.2：C5b の売電案の本計画への反映。`src/pv_plan_v82.py`）"
    cmds = ["python3 src/pv_plan_v82.py --write               # v8.2 C5b の売電案の本計画への反映（CSV 10 本・PNG 2 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v82.py -q           # v8.2 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.2**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `docs/pv_plan_v82.md`") or ln.startswith("python3 src/pv_plan_v82.py") or ln.startswith("python3 -m pytest tests/test_v82.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.1**"):
            res += ["", para]
        elif ln.startswith("- `docs/pv_carport_v81.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v81.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "pv_plan").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "pv_plan")
    (docs / "pv_plan_v82.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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
    a, ar, det = D["a"], D["ar"], D["det"]
    g, e = a["gen"], a["ev"]
    b, pl, dd, dm, dmp, d10 = _b65(D)
    L = [f"{a['case']}・方式 {a['mode']}・{a['pcs']}: 増設 {g['n_add']}枚・{g['add_kwp']:.2f}kWp（合計 {g['n_total']}枚・{g['kwp_nameplate']:.2f}kWp）・追加屋根 {ar['add_sum']:.3f}m²・建蔽率 {ar['coverage'] * 100:.2f}%",
         f"20年正味（PV の増分）: 税引前 {e['net_pre']:.1f}・税引後 {e['net_after']:.1f}万円／世帯の現金 20年 {det['cash20_ex']:.1f}（予備費込み {det['cash20_in']:.1f}）・50年 {det['cash50_ex']:+.1f}万円",
         f"MC B65・μ4%: 枯渇50年 {b['枯渇50年']:.3f}→{pl['枯渇50年']:.3f}%（{dd:+.3f}pt）・終価中央値 {dmp:+.2f}%・10%点 {d10:+,.1f}万円",
         "検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"])]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if a.write:
        D = collect()
        write(ROOT, D)
        print(summary(D))
    else:
        print(summary())


if __name__ == "__main__":
    main()
