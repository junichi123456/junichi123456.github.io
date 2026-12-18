"""v8.4 最も経済的な総合プラン（既存の試算の横断・組合せの選択）。

    python3 src/best_plan_v84.py            # 要約を表示
    python3 src/best_plan_v84.py --write    # docs/best_plan/v84_*.csv・docs/best_plan_v84.md・PNG 3 枚・ブリーフ 89 章・README・render_log

横断の集計版。既存の成果物（v7.5〜v8.2 の docs と CSV・spec.yaml）を読み、空調・ランドリー・PV（売電・蓄電）・運用の選択肢の組合せから
「世帯の現金」（V1）と「増分」（V2）で経済的に最もよいものを数値規則で選ぶ。新しい物理計算（熱・発電・影・MC）はしない。
既存の値を再利用し、合計は各成分の和で作る。`src/` の既存 .py は import しない（日本語フォントの `lifeline_graphs.setup_font()` だけ例外）。
finance は変更していない（ハッシュで確認）。本版は提案で、本計画（v8.2）を変えるには施主の決定が要る。v8.3 は欠番。
注意: v7.8・v7.9・v8.0・v8.1 の `--write` は再実行しない（v7.8 / v7.9 は 84/85 章以降を置き換える）。v8.2 の `--write` も不要。
本モジュールは既存の CSV を読むだけで、既存の生成物を変えない。
数値は ±30%・メーカー見積なし・所在不定の日射モデル。税・売電契約・10kW の区分は一般論の【仮定】で、実際の判断は税理士・電力会社・自治体に確認する。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

VERSION = "v8.4"
HEAD = "f69aa50"
STALE_V84 = "v8.4: 最も経済的な総合プラン（best_plan_v84）は既存の試算の横断の集計。図面・3D・CG・IFC は再生成していない（本番の間取り v6.9 は不変）"
CSV_NAMES = ["sources", "options", "components", "combos", "best", "plans", "sensitivity", "trace", "checks"]
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
NS = (20, 30, 50)
TAXES = ("pre", "after")
TAX_JA = {"pre": "税引前", "after": "税引後"}

DEFAULTS = {
    "version": "v8.4",
    "status": "横断の集計（既存の試算の再利用。本番データ・図面・3D・finance は変えない。v8.3 は欠番）",
    "layout": {"main": "M0", "strict": "M1"},
    "views": ["V1", "V2"],
    "horizons": [20, 30, 50],
    "main_cell": {"view": "V1", "years": 30, "tax": "after", "judge": "J1", "layout": "M0"},
    "base_plan": {"hvac": "A0", "laundry_machine": "L1", "laundry_layout": "LD69", "pv": {"case": "C0", "mode": "A", "pcs": "P95", "dB": 0}, "ops": "S66"},
    "options": {
        "hvac": ["S0o", "S1", "S2", "S3", "A0"],
        "laundry_machine": ["L2a", "L2b"],
        "laundry_layout": ["LD69", "LD78B", "LD79A", "LD79C"],
        "pv_cases": ["C0", "C3", "C4a", "C4b", "C5a", "C5b"],
        "ops": ["S66", "AL66", "AM66", "AH66"],
    },
    "judges": {"J1": "H3", "J2": "H3c"},
    "layout_strict_allows": {"hvac": ["S0o", "A0"], "laundry_layout": ["LD69"]},
    "laundry_layout": {
        "LD69": {"cost_man": 0.0, "dryer_share": 0.25, "c8": None, "c9": None},
        "LD78B": {"cost_man": 12.95, "dryer_share": 0.25, "c8": 450, "c9": 14.4},
        "LD79A": {"cost_man": 17.20, "dryer_share": 0.60, "c8": 750, "c9": 9.6},
        "LD79C": {"cost_man": 17.20, "dryer_share": 0.60, "c8": 650, "c9": 9.6},
    },
    "laundry_gates": {"c8_min": 600},
    "base_params": {"export_price": 8.5, "battery_unit": 15.0, "tax_level": "中"},
    "kwh_yen": 35.0,
    "kwh_yen_sens": 8.5,
    "pv_extend": {"main": "mid", "variants": ["cons", "mid", "opt"], "reinvest_year": 31, "pv_per_kwp": 20.0, "pcs_man": {"P95": 0.0, "P99": 5.0, "PH": 10.0}, "dep_years": 17},
    "hvac_extend": {"repeat": True},
    "i1_self_share": 0.35,
    "decide": {"tie_man": 1.0, "resilience_zero_min": 1, "cloudy_min": 2, "h48_min": 48},
    "fallbacks": ["F1", "F2", "F3", "F4", "F5", "F6", "F7"],
}

# 入力ファイル（読むだけ）。ID は仕様書 2 章の SRC-xxx に対応する
FILES = {
    "H": "docs/hvac/v77_cases.csv", "H5": "docs/hvac/v75_cases.csv", "L": "docs/hvac/v77_laundry_cases.csv",
    "LDC": "docs/laundry/v79_costs.csv", "LDB": "docs/laundry/v78_costs.csv", "LC9": "docs/laundry/v79_checks.csv", "LC8": "docs/laundry/v78_checks.csv",
    "LE": "docs/laundry/v79_share.csv", "I2": "docs/laundry/v78_hvac.csv",
    "P": "docs/pv_carport/v81_surplus.csv", "PC": "docs/pv_carport/v81_costs.csv", "PG": "docs/pv_carport/v81_cases.csv",
    "PT": "docs/pv_carport/v81_tax.csv", "PB": "docs/pv_carport/v81_battery.csv",
    "Q": "docs/pv_plan/v82_finance_annual.csv", "QC": "docs/pv_plan/v82_finance_cost.csv", "QP": "docs/pv_plan/v82_pending.csv",
    "O": "docs/lifeline/v66_compare.csv",
}
SOURCE_TABLE = [
    ("SRC-H", "H", "初期・維持・電気代差・30年・台数・停電・H1〜H8・H3c"), ("SRC-H", "H5", "D 持続h（A0 の h48）"), ("SRC-HG", "docs/hvac_conditions_v77.md", "5 章の H1〜H8 の表"),
    ("SRC-HP", "spec.yaml", "hvac_v75.costs（desica_each・maint_year・replace・years）"), ("SRC-L", "L", "初期・更新・維持・電気代差・空調 kWh 差・30年・F1〜F3"),
    ("SRC-LS", "spec.yaml", "hvac_v77.laundry（更新周期 10 年）"), ("SRC-LD", "LDC", "合計（v7.9）"), ("SRC-LD", "LDB", "合計（v7.8）"),
    ("SRC-LC", "LC9", "C1〜C16（2A・2C）"), ("SRC-LC", "LC8", "C8・C9（v7.8 案 B）"), ("SRC-LE", "LE", "0.25 との正味差 kWh/年・円/年"), ("SRC-I2", "I2", "冬の対策（ランドリー・収納）kWh/年"),
    ("SRC-P", "P", "買電減・売電量・年の利得・追加費用・20年正味・20年の税・停電・h48"), ("SRC-PC", "PC", "ポリカ屋根・PV 屋根の費用"), ("SRC-PG", "PG", "G1〜G8・建蔽率・増設 kWp・停電"),
    ("SRC-PT", "PT", "年次の税（C0・C4b・C5b）"), ("SRC-PB", "PB", "蓄電池増設の寿命・停電"), ("SRC-Q", "Q", "v8.2 の累計の差（検算）"), ("SRC-QC", "QC", "予備費（検算）"), ("SRC-QC", "QP", "要確認（U 番号）"),
    ("SRC-O", "O", "運用 S66・AL66・AM66・AH66"), ("SRC-F", "finance/cash_v74_results.csv", "固定の前提の表示だけ"), ("SRC-F", "finance/land_option.py", "UTILITY 11.8（表示だけ）"),
    ("SRC-D", "docs/pv_plan_v82.md", "結論の行（出典欄）"), ("SRC-D", "docs/pv_carport_v81.md", "同上"), ("SRC-D", "docs/laundry_v79.md", "同上"),
    ("SRC-D", "docs/lifeline_v66_rule_standard.md", "同上"),
]


# ------------------------------------------------------------------ 基本
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    p = (spec or {}).get("best_plan_v84")
    return p if isinstance(p, dict) and p else DEFAULTS


def _f(s):
    """数値化（空は None。U+2212 とカンマに対応）。"""
    if s is None:
        return None
    t = str(s).strip().replace("−", "-").replace(",", "")
    return float(t) if t != "" else None


def _r(x, nd=1):
    if x is None:
        return ""
    if isinstance(x, bool):
        return "はい" if x else "いいえ"
    if isinstance(x, (int,)):
        return str(x)
    v = round(float(x), nd)
    if v == 0:
        v = 0.0
    return f"{v:.{nd}f}"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pid(case, mode, pcs, dB=0):
    return f"{case}・{mode}・{pcs}" + (f"・ΔB{int(dB)}" if dB else "")


class Src:
    """読んだ CSV（行は物理行番号つき。ヘッダーを 1 行目とする）。行はキーで探す（行番号のハードコード禁止）。"""

    def __init__(self):
        self.t = {}
        for sid, rel in FILES.items():
            self.t[sid] = self._load(ROOT / rel)
        self.spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
        self._pidx = None

    @staticmethod
    def _load(path):
        rows = []
        with open(path, encoding="utf-8", newline="") as fh:
            rd = csv.reader(fh)
            head = next(rd)
            prev = rd.line_num
            for r in rd:
                rows.append((prev + 1, dict(zip(head, r))))
                prev = rd.line_num
            n = rd.line_num
        return {"head": head, "rows": rows, "n": n}

    def rows(self, sid):
        return self.t[sid]["rows"]

    def row(self, sid, **kw):
        hit = [(ln, r) for ln, r in self.t[sid]["rows"] if all(r.get(k) == v for k, v in kw.items())]
        if len(hit) != 1:
            raise KeyError(f"{sid} {kw}: {len(hit)} 行")
        return hit[0]

    def row_where(self, sid, pred, what=""):
        hit = [(ln, r) for ln, r in self.t[sid]["rows"] if pred(r)]
        if len(hit) != 1:
            raise KeyError(f"{sid} {what}: {len(hit)} 行")
        return hit[0]

    # PV の行の索引: (ケース, 方式, PCS, ΔB, p, u) → (行, 辞書)
    def pidx(self):
        if self._pidx is None:
            ix = {}
            for ln, r in self.rows("P"):
                key = (r["ケース"], r["方式"][0], r["PCS"], int(r["ΔB kWh"]), _f(r["売電単価円/kWh"]), _f(r["蓄電池単価万円/kWh"]))
                ix[key] = (ln, r)
            self._pidx = ix
        return self._pidx

    def pv_row(self, case, mode, pcs, dB, p, u):
        key = (case, mode, pcs, int(dB), float(p) if mode in "BD" else None, float(u) if mode in "CD" else None)
        ln, r = self.pidx()[key]
        return {"case": case, "mode": mode, "pcs": pcs, "dB": int(dB), "p": key[4], "u": key[5], "line": ln, "row": r, "id": pid(case, mode, pcs, dB)}

    def pv_rows(self, cases, p, u):
        out = []
        for case in cases:
            for mode in "ABCD":
                for pcs in ("P95", "P99", "PH"):
                    for dB in (0, 42, 84, 126):
                        key = (case, mode, pcs, dB, float(p) if mode in "BD" else None, float(u) if mode in "CD" else None)
                        if key in self.pidx():
                            ln, r = self.pidx()[key]
                            out.append({"case": case, "mode": mode, "pcs": pcs, "dB": dB, "p": key[4], "u": key[5], "line": ln, "row": r, "id": pid(case, mode, pcs, dB)})
        return out

    def tax_rows(self, case, mp, p, level):
        return [(ln, r) for ln, r in self.rows("PT") if r["ケース"] == case and r["方式・PCS"] == mp and abs(_f(r["売電単価円/kWh"]) - p) < 1e-9 and r["限界税率"] == level]

    def tax20(self, case, pcs, p, level):
        rs = self.tax_rows(case, f"B・{pcs}", p, level)
        if len(rs) != 20:
            return None
        return sum(_f(r["税合計円"]) for _, r in rs) / 1e4

    def tau(self, level="中"):
        rs = [(ln, r) for ln, r in self.tax_rows("C5b", "B・PH", 8.5, level) if r["年"] == "18"]
        ln, r = rs[0]
        return _f(r["税合計円"]) / _f(r["売電収入円"]), ln, r


def _ref(S, sid, ln, col, raw, use):
    return {"id": sid, "file": FILES.get(sid, sid), "line": ln, "col": col, "raw": raw, "use": use}


def _rd(S, refs, sid, lr, col, use, num=True):
    ln, r = lr
    raw = r[col]
    if refs is not None:
        refs.append(_ref(S, sid, ln, col, raw, use))
    return _f(raw) if num else raw


# ------------------------------------------------------------------ 成分 4.1 空調
def hvac_params(S):
    c = S.spec["hvac_v75"]["costs"]
    return {"des": c["desica_each"], "mc1_man": c["replace"]["mc1_man"], "mc1_y": c["replace"]["mc1_year"], "des_y": c["replace"]["desica_year"],
            "ac_y": c["replace"]["ac_year"], "ac_ratio": c["replace"]["ac_ratio"], "years": c["years"]}


def hvac_cost(S, x, N, repeat=True, init_scale=1.0, refs=None):
    """4.1 K_H(x, N)（N 年の総費用 万円）。N 年目の更新は見込まない（更新年 < N）。戻り値に ac_cost の逆算・方式 A の残差を含む。"""
    hp = hvac_params(S)
    lr = S.row("H", ケース=x)
    ini = _rd(S, refs, "H", lr, "初期 万円", "初期")
    yr = _rd(S, refs, "H", lr, "電気代 S66'比 円/年", "電気代差") / 1e4 + _rd(S, refs, "H", lr, "維持 万円/年", "維持")
    des = _rd(S, refs, "H", lr, "デシカ台数", "デシカ台数") * hp["des"]
    k30 = _rd(S, refs, "H", lr, "30年 万円", "30年（再現の基準）")
    mode = lr[1]["方式"]
    Y = hp["years"]
    Ne = N if repeat else min(N, Y)
    res = None
    ac = None
    if mode == "A":
        upd = lambda n: sum(hp["mc1_man"] + des for t in range(hp["mc1_y"], n, hp["mc1_y"]))
        res = k30 - (ini + Y * yr + upd(Y))
        K = ini * init_scale + N * yr + upd(Ne)
    else:
        n_des30 = len(range(hp["des_y"], Y, hp["des_y"]))
        n_ac30 = len(range(hp["ac_y"], Y, hp["ac_y"]))
        ac = (k30 - ini - Y * yr - des * n_des30) / (n_ac30 * hp["ac_ratio"])
        K = (ini * init_scale + N * yr + des * len(range(hp["des_y"], Ne, hp["des_y"])) + ac * hp["ac_ratio"] * len(range(hp["ac_y"], Ne, hp["ac_y"])))
    return {"K": K, "ac_cost": ac, "resid": res, "mode": mode, "k30": k30, "ini": ini, "yr": yr, "des": des}


def hvac_delta(S, x, N, repeat=True, scale=None, refs=None):
    """ΔH(x, N) ＝ −(K_H(x) − K_H(A0))。scale は {空調: 初期の倍率}。"""
    scale = scale or {}
    a = hvac_cost(S, x, N, repeat, scale.get(x, 1.0), refs)
    b = hvac_cost(S, "A0", N, repeat, scale.get("A0", 1.0), refs if x != "A0" else None)
    return -(a["K"] - b["K"])


# ------------------------------------------------------------------ 4.2 ランドリー機器
def laundry_machine_cost(S, y, N, yen=35.0, refs=None):
    lr = S.row("L", 洗濯ケース=y)
    ini = _rd(S, refs, "L", lr, "初期 万円", "初期")
    upd = _rd(S, refs, "L", lr, "更新 万円（10・20 年）", "更新（2 回分）") / 2
    life = machine_life(S)
    mnt = _rd(S, refs, "L", lr, "維持 万円/年", "維持")
    de = _rd(S, refs, "L", lr, "電気代差（L1 比）万円/年", "電気代差")
    dk = _rd(S, refs, "L", lr, "空調 kWh 差（空調への影響）", "空調 kWh 差")
    n_upd = len(range(life, N, life))
    return ini + upd * n_upd + N * (mnt + de + dk * yen / 1e4)


def laundry_machine_delta(S, y, N, yen=35.0, refs=None):
    return -(laundry_machine_cost(S, y, N, yen, refs) - laundry_machine_cost(S, "L1", N, yen, refs))


def machine_life(S):
    """SRC-LS: spec.yaml hvac_v77.laundry.appliances の life_y（読めなければ 10）。"""
    try:
        ap = S.spec["hvac_v77"]["machines"]
        v = [a["life_y"] for a in (ap.values() if isinstance(ap, dict) else ap) if isinstance(a, dict) and "life_y" in a]
        return int(v[0]) if v else 10
    except Exception:
        return 10


# ------------------------------------------------------------------ 4.3 ランドリー構成
def _kwh_of(text):
    m = re.search(r"(\d+(?:\.\d+)?)kWh/年", text or "")
    return float(m.group(1)) if m else 0.0


def i2_aux(S, x, refs=None):
    """I2: 合併による補助暖房の変化 kWh/年（基準 − あり。減れば＋）。
    基準は B 系（S0o・S1・S2）では x の「なし」（K_H の補助 kWh に含まれる）。A 系（S3・A0）は K_H に補助 kWh が入っていないので B0 の A0 の「なし」（仮定 A14）。
    S2 ＝ 217 − 51 ＝ +166、A0 ＝ 44 − 62 ＝ −18、S3 ＝ 44 − 53 ＝ −9（仕様書 4.3 の S3 の +171 からの修正。S3 の扉廃止による補助暖房の増加を二重に得にしない）。"""
    ref_case = x if S.row("H", ケース=x)[1]["方式"] != "A" else "A0"
    a = S.row("I2", 条件="v77", ケース=ref_case, 合併="なし")
    b = S.row("I2", 条件="v77", ケース=x, 合併="あり")
    ka = _kwh_of(_rd(S, refs, "I2", a, "冬の対策（ランドリー・収納）", f"基準（{ref_case} の合併なし）", num=False))
    kb = _kwh_of(_rd(S, refs, "I2", b, "冬の対策（ランドリー・収納）", f"{x} の合併あり", num=False))
    return ka - kb


def e_share_of(S, z, P, refs=None):
    """乾燥機の割合 0.25→0.60 の電力差（減れば＋ kWh/年）。LD79 のみ。"""
    if P["laundry_layout"][z]["dryer_share"] <= 0.25:
        return 0.0
    lr = S.row("LE", 乾燥機の割合="0.60")
    return -_rd(S, refs, "LE", lr, "0.25 との正味差 kWh/年", "乾燥機の割合 0.60 の差（符号反転）")


def ld_cost_of(S, z, P, refs=None):
    if z == "LD69":
        return 0.0
    if z == "LD78B":
        lr = S.row("LDB", 項目="合計（v7.8）")
        return _rd(S, refs, "LDB", lr, "万円", "合計（v7.8）")
    lr = S.row("LDC", 項目="合計（v7.9）")
    return _rd(S, refs, "LDC", lr, "万円", "合計（v7.9）")


def laundry_layout_delta(S, P, z, x, N, yen=35.0, refs=None):
    """ΔLD(z, N | x) ＝ −初期(z) ＋ N ×（e_share ＋ e_aux）× 35 / 1e4。"""
    if z == "LD69":
        return 0.0
    cost = ld_cost_of(S, z, P, refs)
    es = e_share_of(S, z, P, refs)
    ea = i2_aux(S, x, refs)
    return -cost + N * (es + ea) * yen / 1e4


# ------------------------------------------------------------------ 4.4 PV
def pv_extension_params(P):
    e = P["pv_extend"]
    return e["reinvest_year"], e["pv_per_kwp"], e["pcs_man"], e["dep_years"]


def pv_annual_terms(S, P, rw, tax, ctx, refs=None):
    """1 行の年次の構造。戻り: (net20, a(t) の関数, 追加の情報)。net20 は 20 年正味（税引前／後）。None は『未計算』。"""
    r = rw["row"]
    mode = rw["mode"]
    scale = ctx["pv_scale"]
    level = ctx["tax_level"]
    ln = rw["line"]
    gain = _f(r["年の利得円"])
    extra20 = _f(r["追加費用(20年)万円"])
    pre20 = _f(r["20年正味(税引前)万円"])
    aft20 = _f(r["20年正味(税引後)万円"])
    T20 = _f(r["20年の税万円"])
    sale = _f(r["売電量kWh"]) if mode in "BD" else 0.0
    life = _f(r["電池寿命年"]) or 15.0
    if refs is not None:
        for col, use in (("20年正味(税引前)万円", "20 年正味（税引前）"), ("20年正味(税引後)万円", "20 年正味（税引後）"), ("年の利得円", "年の利得（一定）"),
                         ("20年の税万円", "20 年の税"), ("追加費用(20年)万円", "追加費用"), ("売電量kWh", "売電量"), ("電池寿命年", "電池寿命")):
            refs.append(_ref(S, "P", ln, col, r[col], use))
    net20 = (pre20 if tax == "pre" else aft20) + (1 - scale) * extra20
    p = rw["p"] or 0.0
    tau, tln, trow = S.tau(level)
    if refs is not None:
        refs.append(_ref(S, "PT", tln, "税合計円", trow["税合計円"], "τ の分子（C5b・B・PH・8.5・18 年目）"))
        refs.append(_ref(S, "PT", tln, "売電収入円", trow["売電収入円"], "τ の分母"))
    if tax == "after" and mode in "BD" and level != "中":
        if mode == "D":
            return None
        t20 = S.tax20(rw["case"], rw["pcs"], p, level)
        if t20 is None:
            return None
        net20 += T20 - t20
        T20 = t20
    tax18 = tau * sale * p if mode in "BD" else 0.0
    t_early = (T20 * 1e4 - 3 * tax18) / 17 if (mode in "BD" and sale > 0) else 0.0
    batt = (rw["u"] * rw["dB"] / life) if mode in "CD" else 0.0

    def a(t):
        tx = 0.0 if tax == "pre" else (t_early if t <= 17 else tax18)
        return gain / 1e4 - tx / 1e4 - batt

    info = {"tax18": tax18, "t_early": t_early, "batt": batt, "gain": gain, "extra20": extra20, "T20": T20, "tau": tau, "sale": sale}
    return net20, a, info


def pv_value(S, P, rw, N, view, tax, variant, ctx, refs=None):
    """4.4 ΔP(row, N, view, tax)。view V1＝追加屋根（ポリカ屋根）も費用に入れる。V2＝屋根は採用済み（引かない）。None＝未計算。"""
    res = pv_annual_terms(S, P, rw, tax, ctx, refs)
    if res is None:
        return None
    net20, a, info = res
    ry, ppk, pcs_man, _dep = pv_extension_params(P)
    if N == 20:
        net = net20
    elif N > 20:
        if variant == "cons":
            net = net20
        else:
            net = net20 + sum(a(t) for t in range(21, N + 1))
            if variant == "mid" and N >= ry:
                lg = S.row("PG", ケース=rw["case"])
                addk = _rd(S, refs, "PG", lg, "増設kWp", "増設 kWp（再投資の量）")
                net -= (ppk * addk + pcs_man[rw["pcs"]]) * ctx["pv_scale"]
    else:
        net = net20 - sum(a(t) for t in range(N + 1, 21))
    if view == "V1" and rw["case"] != "C0":
        lc = S.row("PC", ケース=rw["case"])
        net -= _rd(S, refs, "PC", lc, "計(ポリカ屋根)万円", "ポリカ屋根（V1 は費用に入れる）") * ctx["pv_scale"]
    return net


def pv_gate(S, P, rw):
    """3.3 PG1〜PG4。戻り: 不合格の理由（空なら合格）。"""
    bad = []
    lg = S.row("PG", ケース=rw["case"])[1]
    if lg["G1〜G8"] != "適合":
        bad.append("PG1")
    c0 = S.pv_row("C0", "A", "P95", 0, 8.5, 15.0)["row"]
    r = rw["row"]
    d = P["decide"]
    if not (int(r["停電 曇天"]) >= int(c0["停電 曇天"]) and _f(r["h48"]) >= d["h48_min"] and r["D判定48h"] == "はい"):
        bad.append("PG2")
    if _f(lg["建蔽率%"]) > 60.0:
        bad.append("PG3")
    if _f(r["20年の税万円"]) is None:
        bad.append("PG4")
    return bad


# ------------------------------------------------------------------ 4.5 運用
def ops_delta(S, o, N, refs=None):
    lr = S.row("O", scenario=o)
    v = _rd(S, refs, "O", lr, "net_vs_s66_yen", "運用の正味（S66 比・円/年）")
    return -(v or 0.0) * N / 1e4


# ------------------------------------------------------------------ 3 必須条件
H_COLS = ["H1", "H2", "H3", "H3c（同時ピーク）", "H4", "H5", "H6", "H7", "H8"]


def gates_hvac(S, P, x, judge, layout):
    """戻り: (合格か, 不合格の条件のリスト)。J1＝H3（strict）、J2＝H3 の代わりに H3c。M1 は DC-1〜7・LGS 撤去を許さない。"""
    r = S.row("H", ケース=x)[1]
    bad = []
    for h in ("H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8"):
        v = r[h]
        if h == "H3" and judge == "J2" and r["H3c（同時ピーク）"] != "":
            v = r["H3c（同時ピーク）"]
        if v != "○":
            bad.append("H3c" if (h == "H3" and judge == "J2" and r["H3c（同時ピーク）"] != "") else h)
    if layout == "M1" and x not in P["layout_strict_allows"]["hvac"]:
        bad.append("M1（建具の変更が要る）")
    return (not bad), bad


def ld_checks_ok(S, z):
    """v7.9 案 2A・2C の C1〜C16 がすべて ok か（LD79）。"""
    if z not in ("LD79A", "LD79C"):
        return None
    an = "2A" if z == "LD79A" else "2C"
    rows = [r for _, r in S.rows("LC9") if r["案"] == an and r["乾燥機"] == "L2a"]
    return len(rows) >= 16 and all(r["判定"] == "ok" for r in rows)


def ld_c8_c9(S, z):
    """C8・C9 を CSV から読む（LD69 は評価なし）。"""
    if z == "LD69":
        return None, None
    if z == "LD78B":
        rs = [r for _, r in S.rows("LC8") if r["案"] == "B" and r["乾燥機"] == "L2a" and r["ID"] in ("C8", "C9")]
    else:
        an = "2A" if z == "LD79A" else "2C"
        rs = [r for _, r in S.rows("LC9") if r["案"] == an and r["乾燥機"] == "L2a" and r["ID"] in ("C8", "C9")]
    d = {r["ID"]: _f(r["値"]) for r in rs}
    return d.get("C8"), d.get("C9")


def gates_laundry(S, P, z, layout):
    """戻り: (合格か, 判定不能か, 理由)。LC1 通り抜け C8 ≧ 600、LC2 容量 C9 ≧ 室内干し。LD69 は判定不能（M0 では候補外・M1 は要確認のまま採る）。"""
    ld = P["laundry_layout"][z]
    if layout == "M1":
        ok = z in P["layout_strict_allows"]["laundry_layout"]
        return ok, z == "LD69", ("" if ok else "M1（LGS 撤去が要る）")
    if z == "LD69":
        return False, True, "判定不能（v6.9 の C8・C9 は未評価。要確認 L-U1）"
    c8, c9 = ld["c8"], ld["c9"]
    if c8 is None or c8 < P["laundry_gates"]["c8_min"]:
        return False, False, f"LC1 不合格（C8 {c8} < {P['laundry_gates']['c8_min']}）"
    need = 8.0 if ld["dryer_share"] >= 0.6 else 15.0
    if c9 < need:
        return False, False, f"LC2 不合格（C9 {c9} < 室内干し {need}）"
    return True, False, ""


def gates_machine(S, y):
    r = S.row("L", 洗濯ケース=y)[1]
    bad = [k for k in ("F1 配置", "F2 回路", "F3 排気") if r[k] != "○"]
    return (not bad), bad


# ------------------------------------------------------------------ 3.5 要確認
def pending_of(c):
    s = set()
    H, z, case, mode, pcs, dB = c["H"], c["LD"], c["case"], c["mode"], c["pcs"], c["dB"]
    if H in ("S1", "S2", "S3"):
        s.add("V1-V9")
    if H in ("S0o", "S2"):
        s.add("U1-U14（v7.5）")
    if c.get("judge") == "J2" and H in ("S3", "A0"):
        s.add("V6")
    s.add("L-U1" if z == "LD69" else "L-U9")
    if mode in "BD":
        s |= {"U13", "U3"}
    if pcs == "PH":
        s.add("U11")
    if case in ("C4b", "C5b"):
        s |= {"U10", "U4", "U5", "U6", "U7", "U8", "U12"}
    elif case == "C3":
        s |= {"U4", "U5", "U6", "U7", "U8", "U12"}
    if mode in "CD" and dB > 0:
        s |= {"U10", "U14"}
    if mode in "BD":
        s.add("U15")
    return sorted(s)


# ------------------------------------------------------------------ 5 選択（純粋関数）
def decide84(rows, view, N, tax, tie=1.0):
    """5.2: セル (view, N, tax) の勝者。rows は {id, val{(view,N,tax):万円}, pend, chg, init, c8, [excluded]}。
    差 tie 万円未満は同点＝(1) 要確認の依存の数 (2) 変更の少なさ (3) 初期費用 (4) C8 の大きさ の順。"""
    key = (view, N, tax)
    cand = [r for r in rows if not r.get("excluded") and r["val"].get(key) is not None]
    if not cand:
        return None
    best = max(r["val"][key] for r in cand)
    group = [r for r in cand if best - r["val"][key] < tie]
    group.sort(key=lambda r: (r["pend"], r["chg"], r["init"], -(r.get("c8") or 0.0), r["id"]))
    w = group[0]
    gid = {id(g) for g in group}
    rest = [r for r in cand if id(r) not in gid]
    sec = max(rest, key=lambda r: r["val"][key]) if rest else None
    return {"winner": w, "value": w["val"][key], "tie": len(group) > 1, "n_tie": len(group), "second": sec,
            "margin": (w["val"][key] - sec["val"][key]) if sec else None}


# ------------------------------------------------------------------ 列挙（5.1）と選択
def ctx_default(P) -> dict:
    bp = P["base_params"]
    return {"p": bp["export_price"], "u": bp["battery_unit"], "tax_level": bp["tax_level"], "variant": P["pv_extend"]["main"], "pv_scale": 1.0,
            "hscale": {}, "yen": P["kwh_yen"], "repeat": P["hvac_extend"]["repeat"], "i1": 0}


def i1_width(S, P, x, N):
    """4.6 I1 の幅（A0・S3 のみ）。|I1| ≦ ΔkWh_HVAC × (35 − 8.5) × N / 1e4 × s。"""
    if x not in ("A0", "S3"):
        return 0.0
    dk = _f(S.row("H", ケース="S2")[1]["合計kWh"]) - _f(S.row("H", ケース=x)[1]["合計kWh"])
    return dk * (P["kwh_yen"] - P["kwh_yen_sens"]) * N / 1e4 * P["i1_self_share"]


def build_universe(S, P, ctx=None, ld_only=None, allow_ld69=False) -> dict:
    ctx = ctx or ctx_default(P)
    o = P["options"]
    J = {"J1": "J1", "J2": "J2"}
    xs, ms, zs, os_ = o["hvac"], o["laundry_machine"], o["laundry_layout"], o["ops"]
    dH = {x: {N: hvac_delta(S, x, N, ctx["repeat"], ctx["hscale"]) for N in NS} for x in xs}
    dM = {y: {N: laundry_machine_delta(S, y, N, ctx["yen"]) for N in NS} for y in ms}
    dL = {(z, x): {N: laundry_layout_delta(S, P, z, x, N, ctx["yen"]) for N in NS} for z in zs for x in xs}
    dO = {q: {N: ops_delta(S, q, N) for N in NS} for q in os_}
    rws = S.pv_rows(o["pv_cases"], ctx["p"], ctx["u"])
    dP = {}
    for rw in rws:
        d = {}
        for N in NS:
            for tax in TAXES:
                v1 = pv_value(S, P, rw, N, "V1", tax, ctx["variant"], ctx)
                d[("V1", N, tax)] = v1
                d[("V2", N, tax)] = pv_value(S, P, rw, N, "V2", tax, ctx["variant"], ctx) if rw["case"] == "C5b" else None
        dP[rw["id"]] = d
    pvbad = {rw["id"]: pv_gate(S, P, rw) for rw in rws}
    base = P["base_plan"]["pv"]
    hrow = {x: S.row("H", ケース=x)[1] for x in xs}
    h5 = S.row("H5", ケース="A")[1]
    cov = {c: _f(S.row("PG", ケース=c)[1]["建蔽率%"]) for c in o["pv_cases"]}
    stats = Counter()
    excl = {}
    rows = {}
    for jl in (("J1", "M0"), ("J2", "M0"), ("J2", "M1"), ("J1", "M1")):
        j, lay = jl
        hs = []
        for x in xs:
            ok, bad = gates_hvac(S, P, x, j, lay)
            excl[("H", x, j, lay)] = bad
            if ok:
                hs.append(x)
        ms_ok = [y for y in ms if gates_machine(S, y)[0]]
        zl = []
        for z in zs:
            if ld_only and z not in ld_only:
                continue
            ok, undet, why = gates_laundry(S, P, z, lay)
            excl[("LD", z, j, lay)] = why
            if ok or (allow_ld69 and z == "LD69"):
                zl.append(z)
        pv_ok = [rw for rw in rws if not pvbad[rw["id"]]]
        lst = []
        for x in hs:
            for y in ms_ok:
                for z in zl:
                    for rw in pv_ok:
                        if x in ("A0", "S3") and rw["mode"] in "CD":
                            stats[("I6", j, lay)] += len(os_)
                            continue
                        if x in ("A0", "S3"):
                            stop = (int(hrow[x]["停電運転台数 日射ゼロ"]), int(hrow[x]["停電運転台数 曇天"]), int(hrow[x]["停電運転台数 晴天平均"]))
                            h48 = _f(h5["D 持続h"])
                        else:
                            stop = (int(rw["row"]["停電 日射ゼロ"]), int(rw["row"]["停電 曇天"]), int(rw["row"]["停電 晴天平均"]))
                            h48 = _f(rw["row"]["h48"])
                        pvbase = (rw["case"] == base["case"] and rw["mode"] == base["mode"] and rw["pcs"] == base["pcs"] and rw["dB"] == base["dB"])
                        for q in os_:
                            comp, val = {}, {}
                            for N in NS:
                                for tax in TAXES:
                                    for view in P["views"]:
                                        pv = dP[rw["id"]][(view, N, tax)]
                                        key = (view, N, tax)
                                        if pv is None:
                                            val[key] = None
                                            continue
                                        adj = ctx["i1"] * i1_width(S, P, x, N)
                                        t = (dH[x][N] + adj, dM[y][N], dL[(z, x)][N], pv, dO[q][N])
                                        comp[key] = t
                                        val[key] = ((((t[0] + t[1]) + t[2]) + t[3]) + t[4])
                            c = {"judge": j, "layout": lay, "H": x, "LM": y, "LD": z, "O": q, "case": rw["case"], "mode": rw["mode"], "pcs": rw["pcs"], "dB": rw["dB"],
                                 "p": rw["p"], "u": rw["u"], "pv": rw["id"], "rw": rw}
                            c["id"] = f"{x}|{y}|{z}|{rw['id']}|{q}"
                            c["val"], c["comp"] = val, comp
                            c["pendlist"] = pending_of(c)
                            c["pend"] = len(c["pendlist"])
                            c["chg"] = int(x != P["base_plan"]["hvac"]) + int(y != P["base_plan"]["laundry_machine"]) + int(z != P["base_plan"]["laundry_layout"]) + int(not pvbase) + int(q != P["base_plan"]["ops"])
                            c["init"] = _f(hrow[x]["初期 万円"]) + _f(S.row("L", 洗濯ケース=y)[1]["初期 万円"]) + P["laundry_layout"][z]["cost_man"] + _f(rw["row"]["追加費用(20年)万円"])
                            c["c8"] = float(P["laundry_layout"][z]["c8"] or 0)
                            c["stop"], c["h48"], c["cov"] = stop, h48, cov[rw["case"]]
                            c["i1"] = {N: i1_width(S, P, x, N) for N in NS}
                            lst.append(c)
        rows[jl] = lst
    return {"ctx": ctx, "rows": rows, "dH": dH, "dM": dM, "dL": dL, "dO": dO, "dP": dP, "rws": rws, "pvbad": pvbad, "excl": excl, "stats": stats,
            "raw": len(xs) * len(ms) * len(zs) * len(rws) * len(os_)}


MAIN = ("V1", 30, "after")


def cell(U, view, N, tax, judge, layout, filt=None, tie=1.0):
    rows = U["rows"][(judge, layout)]
    if filt:
        rows = [r for r in rows if filt(r)]
    return decide84(rows, view, N, tax, tie)


def picks(P, U) -> dict:
    """推奨の勝者（5.3）。U は build_universe の戻り。"""
    tie = P["decide"]["tie_man"]
    zero = P["decide"]["resilience_zero_min"]
    out = {}
    v, N, t = MAIN
    out["E1"] = cell(U, v, N, t, "J1", "M0", tie=tie)
    out["E1p"] = cell(U, v, N, t, "J2", "M0", tie=tie)
    out["E2"] = cell(U, "V2", N, t, "J1", "M0", tie=tie)
    out["R"] = cell(U, v, N, t, "J1", "M0", filt=lambda r: r["stop"][0] >= zero, tie=tie)
    out["F1"] = cell(U, v, N, t, "J1", "M0", filt=lambda r: r["mode"] in "AC", tie=tie)
    out["F2"] = cell(U, v, N, t, "J1", "M0", filt=lambda r: r["pcs"] != "PH", tie=tie)
    out["F2E2"] = cell(U, "V2", N, t, "J1", "M0", filt=lambda r: r["pcs"] != "PH", tie=tie)
    out["F4"] = cell(U, v, N, t, "J1", "M0", filt=lambda r: r["case"] not in ("C4b", "C5b"), tie=tie)
    out["F4C3"] = cell(U, v, N, t, "J1", "M0", filt=lambda r: r["case"] == "C3" and r["mode"] == "B" and r["pcs"] == "PH", tie=tie)
    out["F6"] = cell(U, v, N, t, "J1", "M1", tie=tie)
    out["F6ref"] = cell(U, v, N, t, "J2", "M1", tie=tie)
    out["E1_50"] = cell(U, v, 50, t, "J1", "M0", tie=tie)
    return out


def plan_value(c, N, tax, view="V1"):
    return c["val"][(view, N, tax)]


def plan_comp(c, N, tax, view="V1"):
    return c["comp"][(view, N, tax)]


# ------------------------------------------------------------------ 推奨プラン（5.3）
def short(c):
    return f"{c['H']}・{c['LM']}・{c['LD']}・{c['pv']}・{c['O']}"


def f_val(c, N, tax, view="V1"):
    return c["val"].get((view, N, tax))


def alpha_star(U, c):
    """F3: 10kW の手続き費用 α* ＝ E1 の P の V1 − 方式 A（C0・A・P95）の V1（万円）。"""
    base = U["dP"][pid("C0", "A", "P95", 0)]
    return {N: U["dP"][c["pv"]][("V1", N, "after")] - base[("V1", N, "after")] for N in NS}


def build_plans(S, P, U, pk, U7) -> list:
    """E1・E1'・E2・R・F1〜F7 の 11 行。各行 {id,name,rule,c(組合せ or None),note}。"""
    tie = P["decide"]["tie_man"]
    w = lambda k: pk[k]["winner"] if pk.get(k) else None
    E1, E1p, E2 = w("E1"), w("E1p"), w("E2")
    a = alpha_star(U, E1)
    f7 = decide84(U7["rows"][("J1", "M0")], "V1", 30, "after", tie)
    f6 = w("F6ref")
    L = []
    L.append({"id": "E1", "name": "経済最良（主）", "rule": "V1・30 年・税引後・J1・M0 の勝者", "c": E1, "note": "屋根を延ばさず既存 25 枚の余剰を売る"})
    L.append({"id": "E1'", "name": "経済最良（参考判定 J2）", "rule": "V1・30 年・税引後・J2（H3c）・M0 の勝者", "c": E1p, "note": "30 年では全館空調 A0 が S2 より安い（20・50 年は S2 が有利）"})
    L.append({"id": "E2", "name": "本計画（v8.2・C5b の屋根）を前提にした最良", "rule": "V2・30 年・税引後・J1・M0 の勝者", "c": E2, "note": "屋根は雨よけ・日よけとして採用済み"})
    L.append({"id": "R", "name": "レジリエンス重視", "rule": "J1・M0 で停電 日射ゼロ ≧ 1 台の中で V1 30 年・税引後が最大", "c": w("R"), "note": "蓄電池増設（方式 C・D）。E1 との差がレジリエンスの費用"})
    L.append({"id": "F1", "name": "売電不可（U13 否）", "rule": "E1 から方式 B・D を除く", "c": w("F1"), "note": "PV の成分は 0（C0・A・P95）"})
    L.append({"id": "F2", "name": "PH 不可（U11 否）", "rule": "PCS PH を除く", "c": w("F2"),
              "note": "E1 は P95 なので不変。E2 は " + (f"{w('F2E2')['pv']}（V2 20 年 税引後 {f_val(w('F2E2'), 20, 'after', 'V2'):.1f} 万円）" if w("F2E2") else "成立せず")})
    L.append({"id": "F3", "name": "10kW の手続き費用（U3）", "rule": "方式 B に手続き費 α 万円を足したとき E1 の P が C0・A に負ける境目 α*", "c": E1,
              "note": "α* ＝ 20 年 " + _r(a[20]) + "・30 年 " + _r(a[30]) + "・50 年 " + _r(a[50]) + " 万円（税引後 V1）。これを超えれば方式 A"})
    f4c3 = w("F4C3")
    L.append({"id": "F4", "name": "OB-1 の規制（U10 否）", "rule": "C4b・C5b を除く", "c": w("F4"),
              "note": "E1 は不変。E2（C5b）は成立しない。参考: " + (f"{f4c3['pv']}（V1 30 年 税引後 {f_val(f4c3, 30, 'after'):.1f} 万円）" if f4c3 else "なし")})
    L.append({"id": "F5", "name": "H3c を認める（V6 が可）", "rule": "J2 の勝者（＝E1'）", "c": E1p, "note": "E1' と同じ"})
    L.append({"id": "F6", "name": "厳格な間取り（M1）", "rule": "DC-1〜DC-7・LGS 撤去も不可で再選択", "c": None,
              "note": "必須条件を満たす空調なし（S0o は H4、A0 は H3 strict で不合格）。最も近い案（参考）: " + (f"{short(f6)}（V1 30 年 税引後 {f_val(f6, 30, 'after'):.1f} 万円。H3 strict のみ不合格・H3c は ○・要確認 L-U1）" if f6 else "なし")})
    L.append({"id": "F7", "name": "ランドリー統合の本番化不可（L-U9）", "rule": "LD78B・LD79 を除く", "c": f7["winner"] if f7 else None, "note": "LD69（v6.9 のまま・C8・C9 は未評価＝要確認 L-U1）。ΔLD 0"})
    return L


def plan_table(D):
    S, P, U = D["S"], D["P"], D["U"]
    E1 = D["plans"][0]["c"]
    head = ["ID", "名前", "規則", "H", "LM", "LD", "P", "O", "V1 20年 税引前", "V1 20年 税引後", "V1 30年 税引前", "V1 30年 税引後", "V1 50年 税引前", "V1 50年 税引後",
            "ΔH 30年後", "ΔLM 30年後", "ΔLD 30年後", "ΔP 30年後", "ΔO 30年後", "V2 30年 税引後", "停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "h48", "建蔽率%", "要確認の依存", "E1 との差 30年後", "備考"]
    rows = []
    for pl in D["plans"]:
        c = pl["c"]
        if c is None:
            rows.append([pl["id"], pl["name"], pl["rule"]] + [""] * 24 + [pl["note"]])
            continue
        cm = c["comp"][("V1", 30, "after")]
        v2 = c["val"].get(("V2", 30, "after"))
        rows.append([pl["id"], pl["name"], pl["rule"], c["H"], c["LM"], c["LD"], c["pv"], c["O"]]
                    + [_r(c["val"][("V1", N, t)]) for N in NS for t in TAXES]
                    + [_r(x) for x in cm] + [_r(v2) if v2 is not None else "", c["stop"][0], c["stop"][1], c["stop"][2], _r(c["h48"]), _r(c["cov"], 2), "・".join(c["pendlist"]),
                                              _r(c["val"][("V1", 30, "after")] - E1["val"][("V1", 30, "after")]), pl["note"]])
    return head, rows


# ------------------------------------------------------------------ 感度（8 章）
SENS = [("X1", "売電単価 p", "15", {"p": 15.0}), ("X1", "売電単価 p", "20", {"p": 20.0}),
        ("X2", "限界税率", "低", {"tax_level": "低"}), ("X2", "限界税率", "高", {"tax_level": "高"}),
        ("X3", "蓄電池単価 u", "8", {"u": 8.0}), ("X3", "蓄電池単価 u", "10", {"u": 10.0}), ("X3", "蓄電池単価 u", "20", {"u": 20.0}),
        ("X4", "PV・屋根の費用", "−30%", {"pv_scale": 0.7}), ("X4", "PV・屋根の費用", "+30%", {"pv_scale": 1.3}),
        ("X5", "空調の初期（S2 低・A0 高）", "S2 −30%・A0 +30%", {"hscale": {"S0o": 0.7, "S1": 0.7, "S2": 0.7, "S3": 1.3, "A0": 1.3}}),
        ("X5", "空調の初期（S2 高・A0 低）", "S2 +30%・A0 −30%", {"hscale": {"S0o": 1.3, "S1": 1.3, "S2": 1.3, "S3": 0.7, "A0": 0.7}}),
        ("X6", "相互作用の kWh の単価", "8.5 円/kWh", {"yen": 8.5}),
        ("X7", "50 年の PV の変種", "保守（効果は 20 年で終わる）", {"variant": "cons"}), ("X7", "50 年の PV の変種", "楽観（50 年続き更新なし）", {"variant": "opt"}),
        ("X8", "I1 の幅（A0・S3 に不利）", "−幅", {"i1": -1}), ("X8", "I1 の幅（A0・S3 に有利）", "＋幅", {"i1": 1}),
        ("X9", "空調の更新を 50 年で繰り返さない", "30 年と同じ回数", {"repeat": False})]


def _p_of(c):
    return c["pv"] if c else "なし"


def sens_rows(S, P, base_pk) -> tuple:
    head = ["ID", "変更", "値", "主の判定セルの勝者（E1）", "E1 の P", "E1 の H", "E1 は変わるか", "E1' の H", "E2 の P", "R の P", "F1 の P", "50 年（V1・税引後・J1）の P", "逆転・変化の条件"]
    b = {k: (v["winner"] if v else None) for k, v in base_pk.items()}
    rows = []
    for sid, label, val, mod in SENS:
        ctx = dict(ctx_default(P))
        ctx.update(mod)
        U = build_universe(S, P, ctx)
        pk = picks(P, U)
        w = {k: (v["winner"] if v else None) for k, v in pk.items()}
        notes = []
        if _p_of(w["E1"]) != _p_of(b["E1"]):
            notes.append(f"E1 の P が {_p_of(b['E1'])} から {_p_of(w['E1'])} に変わる")
        if w["E1"] and w["E1"]["H"] != b["E1"]["H"]:
            notes.append(f"E1 の H が {b['E1']['H']} から {w['E1']['H']} に変わる")
        if w["E1"] and w["E1"]["id"] != b["E1"]["id"] and not notes:
            notes.append(f"E1 が {short(w['E1'])} に変わる（LD・LM・O の差）")
        if w["E1p"] and w["E1p"]["H"] != b["E1p"]["H"]:
            notes.append(f"J2 の勝者の H が {b['E1p']['H']} から {w['E1p']['H']} に変わる")
        if _p_of(w["E2"]) != _p_of(b["E2"]):
            notes.append(f"E2 の P が {_p_of(b['E2'])} から {_p_of(w['E2'])} に変わる")
        if _p_of(w["R"]) != _p_of(b["R"]):
            notes.append(f"R の P が {_p_of(b['R'])} から {_p_of(w['R'])} に変わる")
        if _p_of(w["E1_50"]) != _p_of(b["E1_50"]):
            notes.append(f"50 年の主のセルの P が {_p_of(b['E1_50'])} から {_p_of(w['E1_50'])} に変わる")
        if sid == "X2" and any("R の P" in n for n in notes):
            notes.append("（R の変化は方式 D の税引後が税率別に未計算で候補から外れたため。実質の逆転ではない）")
        chg = "はい" if (w["E1"] and w["E1"]["id"] != b["E1"]["id"]) else "いいえ"
        rows.append([sid, label, val, short(w["E1"]) if w["E1"] else "なし", _p_of(w["E1"]), w["E1"]["H"] if w["E1"] else "", chg, w["E1p"]["H"] if w["E1p"] else "なし",
                     _p_of(w["E2"]), _p_of(w["R"]), _p_of(w["F1"]), _p_of(w["E1_50"]), "・".join(notes) if notes else "変わらない（E1・E1'・E2・R・F1・50 年のセルとも同じ）"])
    if any(s[0] == "X2" for s in SENS):
        rows.append(["X2", "限界税率（注）", "未計算", "—", "—", "", "", "", "", "", "", "", "v8.1 の v81_tax は C0・C4b・C5b の B・P95 と C5b の B・PH だけ。他の売電行は税率別の 20 年の税がなく『未計算』なので候補から外して比較した"])
    return head, rows


# ------------------------------------------------------------------ trace（出典）
def trace_rows(D) -> tuple:
    S, P = D["S"], D["P"]
    ctx = ctx_default(P)
    head = ["プラン", "成分", "候補", "ID", "ファイル", "物理行", "列", "元の値", "使い方"]
    rows = []
    for pl in D["plans"]:
        if pl["id"] not in ("E1", "E1'", "E2", "F1") or pl["c"] is None:
            continue
        c = pl["c"]
        comps = []
        refs = []
        hvac_delta(S, c["H"], 30, ctx["repeat"], None, refs)
        comps.append(("ΔH", c["H"], refs))
        refs = []
        laundry_machine_delta(S, c["LM"], 30, ctx["yen"], refs)
        comps.append(("ΔLM", c["LM"], refs))
        refs = []
        laundry_layout_delta(S, P, c["LD"], c["H"], 30, ctx["yen"], refs)
        comps.append(("ΔLD", c["LD"], refs))
        refs = []
        view = "V2" if pl["id"] == "E2" else "V1"
        pv_value(S, P, c["rw"], 20, view, "after", "mid", ctx, refs)
        pv_value(S, P, c["rw"], 50, view, "after", "mid", ctx, refs)
        comps.append(("ΔP", c["pv"], refs))
        refs = []
        ops_delta(S, c["O"], 30, refs)
        comps.append(("ΔO", c["O"], refs))
        for comp, cand, rf in comps:
            seen = set()
            for r in rf:
                k = (r["id"], r["line"], r["col"], r["use"])
                if k in seen:
                    continue
                seen.add(k)
                rows.append([pl["id"], comp, cand, r["id"], r["file"], r["line"], r["col"], r["raw"], r["use"]])
    return head, rows


def trace_reread(rows):
    """trace の各行を読み直して元の値と一致するか（T13・K14）。"""
    bad = []
    cache = {}
    for r in rows:
        rel, ln, col, raw = r[4], int(r[5]), r[6], r[7]
        if rel not in cache:
            with open(ROOT / rel, encoding="utf-8", newline="") as fh:
                rd = csv.reader(fh)
                head = next(rd)
                d = {}
                prev = rd.line_num
                for x in rd:
                    d[prev + 1] = dict(zip(head, x))
                    prev = rd.line_num
            cache[rel] = d
        if cache[rel].get(ln, {}).get(col) != raw:
            bad.append(r)
    return bad


# ------------------------------------------------------------------ CSV の表
def _git(*args) -> bytes:
    return subprocess.check_output(["git", "-C", str(ROOT.parent), *args], stderr=subprocess.DEVNULL)


def _lines(path):
    return len(Path(path).read_text(encoding="utf-8").split("\n")) - (1 if Path(path).read_text(encoding="utf-8").endswith("\n") else 0)


def sources_rows(S) -> tuple:
    head = ["ID", "ファイル", "SHA256（先頭 12 桁）", "行数", "使う列・内容"]
    rows = []
    for sid, key, what in SOURCE_TABLE:
        rel = FILES.get(key, key)
        rows.append([sid, rel, _sha(ROOT / rel)[:12], _lines(ROOT / rel), what])
    return head, rows


H_PEND = {"S0o": "U1〜U14（v7.5）", "S1": "V1〜V9", "S2": "V1〜V9・U1〜U14（v7.5）", "S3": "V1〜V9・V6（J2）", "A0": "V6（J2）"}


def options_rows(D) -> tuple:
    S, P, U = D["S"], D["P"], D["U"]
    head = ["軸", "候補", "J1（H3 strict）", "J2（H3c）", "M1（厳格）", "不合格の条件", "要確認の依存", "除外の理由"]
    rows = []
    for x in P["options"]["hvac"]:
        j1, b1 = gates_hvac(S, P, x, "J1", "M0")
        j2, b2 = gates_hvac(S, P, x, "J2", "M0")
        m1a, b3 = gates_hvac(S, P, x, "J1", "M1")
        m1b, b4 = gates_hvac(S, P, x, "J2", "M1")
        ok = lambda b: "合格" if b else "不合格"
        why = "・".join(sorted(set(b1) | set(b2) | set(b3) | set(b4))) or ""
        rows.append(["H", x, ok(j1), ok(j2), f"J1:{ok(m1a)}／J2:{ok(m1b)}", why, H_PEND[x], "" if (j1 or j2) else "J1・J2 とも不合格"])
    for y in P["options"]["laundry_machine"]:
        ok, bad = gates_machine(S, y)
        rows.append(["LM", y, "合格" if ok else "不合格", "合格" if ok else "不合格", "合格" if ok else "不合格", "・".join(bad), "", "" if ok else "F1〜F3"])
    for z in P["options"]["laundry_layout"]:
        ok0, und0, why0 = gates_laundry(S, P, z, "M0")
        ok1, und1, why1 = gates_laundry(S, P, z, "M1")
        lab = "判定不能" if und0 else ("合格" if ok0 else "不合格")
        rows.append(["LD", z, lab, lab, ("合格（要確認のまま）" if (ok1 and und1) else ("合格" if ok1 else "不合格")), why0, "L-U1" if z == "LD69" else "L-U9", why0 or why1])
    for rw in S.pv_rows(P["options"]["pv_cases"], D["ctx"]["p"], D["ctx"]["u"]):
        bad = U["pvbad"][rw["id"]]
        rows.append(["P", rw["id"], "合格" if not bad else "不合格", "合格" if not bad else "不合格", "合格" if not bad else "不合格", "・".join(bad), "・".join(pending_of(
            {"H": "S2", "LD": "LD79A", "case": rw["case"], "mode": rw["mode"], "pcs": rw["pcs"], "dB": rw["dB"], "judge": "J1"})), {"PG1": "G1〜G8 不適合（OB-1 など）", "PG2": "停電の条件を悪化", "PG3": "建蔽率 > 60%"}.get(bad[0], "") if bad else ""])
    for q in P["options"]["ops"]:
        rows.append(["O", q, "合格", "合格", "合格", "", "", ""])
    return head, rows


def components_rows(D) -> tuple:
    S, P, U, ctx = D["S"], D["P"], D["U"], D["ctx"]
    head = ["軸", "候補", "N 年", "税", "変種", "値 万円", "内訳", "kWh の出どころ"]
    rows = []
    for x in P["options"]["hvac"]:
        for N in NS:
            a, b = hvac_cost(S, x, N)["K"], hvac_cost(S, "A0", N)["K"]
            rows.append(["H", x, N, "（課税なし）", "—", _r(U["dH"][x][N], 2), f"K_H({x}) {a:.1f} と K_H(A0) {b:.1f} の差の符号反転", KWH_SRC["H"]])
    for y in P["options"]["laundry_machine"]:
        for N in NS:
            rows.append(["LM", y, N, "（課税なし）", "—", _r(U["dM"][y][N], 2), f"K_L(L1) {laundry_machine_cost(S, 'L1', N):.1f} − K_L({y}) {laundry_machine_cost(S, y, N):.1f}", KWH_SRC["LM"]])
    for z in P["options"]["laundry_layout"]:
        for x in P["options"]["hvac"]:
            for N in NS:
                es, ea = e_share_of(S, z, P), (i2_aux(S, x) if z != "LD69" else 0.0)
                rows.append(["LD", f"{z}|{x}", N, "（課税なし）", "—", _r(U["dL"][(z, x)][N], 2), f"−初期 {ld_cost_of(S, z, P):.2f} ＋ N×(e_share {es:.1f} ＋ e_aux {ea:.0f})×35/1e4", KWH_SRC["LD"]])
    for q in P["options"]["ops"]:
        for N in NS:
            rows.append(["O", q, N, "（課税なし）", "—", _r(U["dO"][q][N], 2), "−net_vs_s66_yen × N / 1e4", KWH_SRC["O"]])
    for rw in U["rws"]:
        for N in NS:
            for tax in TAXES:
                for var in (P["pv_extend"]["variants"] if N == 50 else [P["pv_extend"]["main"]]):
                    for view in (("V1", "V2") if rw["case"] == "C5b" else ("V1",)):
                        v = pv_value(S, P, rw, N, view, tax, var, ctx)
                        v1 = pv_value(S, P, rw, N, "V1", tax, var, ctx)
                        v2 = pv_value(S, P, rw, N, "V2", tax, var, ctx)
                        roof = (v2 - v1) if (v1 is not None and v2 is not None) else None
                        rows.append(["P", rw["id"], N, TAX_JA[tax], {"cons": "保守", "mid": "中", "opt": "楽観"}[var], _r(v, 2) if v is not None else "未計算",
                                     (f"増分 {v2:.2f} − 屋根 {roof:.2f}" if v2 is not None else "未計算") + (f"（{view}）" if view == "V2" else ""), KWH_SRC["P"]])
    return head, rows


KWH_SRC = {"H": "v77_cases.csv:電気代 S66'比 円/年", "LM": "v77_laundry_cases.csv:空調 kWh 差（空調への影響）",
           "LD": "v79_share.csv:0.25 との正味差 kWh/年／v78_hvac.csv:冬の対策（ランドリー・収納）", "P": "v81_surplus.csv:年の利得円", "O": "v66_compare.csv:net_vs_s66_yen"}


def combos_rows(D) -> tuple:
    head = ["判定", "間取り", "組合せ ID", "H", "LM", "LD", "P ケース", "方式", "PCS", "ΔB", "O"] + [f"V1 {N}年 {TAX_JA[t]}" for N in NS for t in TAXES] + [f"V2 {N}年 {TAX_JA[t]}" for N in NS for t in TAXES] \
        + ["I1 の幅 20年", "I1 の幅 30年", "I1 の幅 50年", "停電 日射ゼロ", "停電 曇天", "停電 晴天平均", "h48", "建蔽率%", "要確認の依存"]
    rows = []
    for (j, lay), lst in D["U"]["rows"].items():
        for c in lst:
            rows.append([j, lay, c["id"], c["H"], c["LM"], c["LD"], c["case"], c["mode"], c["pcs"], c["dB"], c["O"]]
                        + [_r(c["val"][("V1", N, t)]) for N in NS for t in TAXES]
                        + [(_r(c["val"][("V2", N, t)]) if c["val"][("V2", N, t)] is not None else "") for N in NS for t in TAXES]
                        + [_r(c["i1"][N]) for N in NS] + [c["stop"][0], c["stop"][1], c["stop"][2], _r(c["h48"]), _r(c["cov"], 2), "・".join(c["pendlist"])])
    return head, rows


def cells(P):
    for view in P["views"]:
        for N in P["horizons"]:
            for tax in TAXES:
                for j in ("J1", "J2"):
                    for lay in ("M0", "M1"):
                        yield view, N, tax, j, lay


def best_table(D) -> tuple:
    P, U = D["P"], D["U"]
    head = ["セル", "view", "年数", "税", "判定", "間取り", "勝者の組合せ ID", "値 万円", "次点との差 万円", "同点規則の適用", "同点の数"]
    rows = []
    for view, N, tax, j, lay in cells(P):
        r = cell(U, view, N, tax, j, lay, tie=P["decide"]["tie_man"])
        name = f"{view}・{N}年・{TAX_JA[tax]}・{j}・{lay}"
        if r is None:
            rows.append([name, view, N, TAX_JA[tax], j, lay, "なし（必須条件を満たす組合せがない）", "", "", "", ""])
        else:
            rows.append([name, view, N, TAX_JA[tax], j, lay, r["winner"]["id"], _r(r["value"]), _r(r["margin"]) if r["margin"] is not None else "", "はい" if r["tie"] else "いいえ", r["n_tie"]])
    return head, rows


def make_tables(D) -> dict:
    return {"sources": sources_rows(D["S"]), "options": options_rows(D), "components": components_rows(D), "combos": combos_rows(D), "best": best_table(D),
            "plans": plan_table(D), "sensitivity": D["sens"], "trace": trace_rows(D)}


def csv_text(tbl) -> str:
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
        (d / f"v84_{name}.csv").write_text(csv_text(tbl), encoding="utf-8", newline="")


# ------------------------------------------------------------------ 検査（10 章）
def _ck(no, item, value, crit, ok):
    return {"no": no, "item": item, "value": value, "crit": crit, "ok": bool(ok)}


def finance_hash():
    fs = sorted(q for q in (ROOT / "finance").rglob("*") if q.is_file() and "__pycache__" not in q.parts and q.suffix != ".pyc")
    a = hashlib.sha256()
    for q in fs:
        a.update(q.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(q.read_bytes()).digest())
    return a.hexdigest(), a.hexdigest()[:12], len(fs)


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


EXPECT_LINES = {("H", "ケース", "S0o"): 3, ("H", "ケース", "S1"): 4, ("H", "ケース", "S2"): 5, ("H", "ケース", "S3"): 6, ("H", "ケース", "A0"): 7,
                ("L", "洗濯ケース", "L1"): 3, ("L", "洗濯ケース", "L2a"): 4, ("L", "洗濯ケース", "L2b"): 5,
                ("O", "scenario", "S66"): 5, ("O", "scenario", "AL66"): 6, ("O", "scenario", "AM66"): 7, ("O", "scenario", "AH66"): 8,
                ("PC", "ケース", "C3"): 2, ("PC", "ケース", "C5b"): 6, ("PG", "ケース", "C0"): 2, ("PG", "ケース", "C5b"): 7,
                ("LE", "乾燥機の割合", "0.25"): 2, ("LE", "乾燥機の割合", "0.60"): 5}


def checks84(D) -> list:
    S, P, U, pk = D["S"], D["P"], D["U"], D["pk"]
    ctx = D["ctx"]
    out = []
    ok = lambda b: bool(b)
    # K01
    spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    out.append(_ck("K01", "DEFAULTS ＝ spec.yaml の best_plan_v84", "一致" if spec.get("best_plan_v84") == DEFAULTS else "不一致", "完全一致", spec.get("best_plan_v84") == DEFAULTS))
    # K02
    bad = []
    for (sid, col, val), ln in EXPECT_LINES.items():
        if S.row(sid, **{col: val})[0] != ln:
            bad.append((sid, val))
    exp_p = {("C0", "A", "P95", 0, 8.5, 15.0): 2, ("C0", "B", "P95", 0, 8.5, 15.0): 5, ("C3", "B", "PH", 0, 8.5, 15.0): 107, ("C5b", "A", "P95", 0, 8.5, 15.0): 482, ("C5b", "B", "PH", 0, 8.5, 15.0): 491}
    for k, ln in exp_p.items():
        if S.pv_row(*k)["line"] != ln:
            bad.append(k)
    for yr, ln in (("20", 21), ("30", 31), ("50", 51)):
        if S.row("Q", 年目=yr)[0] != ln:
            bad.append(("Q", yr))
    for x, (a, b) in {"S2": (20, 21), "S3": (22, 23), "A0": (24, 25)}.items():
        if S.row("I2", 条件="v77", ケース=x, 合併="なし")[0] != a or S.row("I2", 条件="v77", ケース=x, 合併="あり")[0] != b:
            bad.append(("I2", x))
    if S.row("LDC", 項目="合計（v7.9）")[1]["万円"] != "+17.20" or S.row("LDB", 項目="合計（v7.8）")[1]["万円"] != "+12.95":
        bad.append("LD")
    hg = (ROOT / "docs" / "hvac_conditions_v77.md").read_text(encoding="utf-8")
    hg = hg[hg.index("| ケース | H1 | H2 | H3 | H3c |"):]
    hg = hg[: hg.index("\n\n")]
    for x in P["options"]["hvac"]:
        m = re.search(r"^\| " + x + r" \| (.*?) \|$", hg, re.M)
        cs = [c.strip() for c in m.group(1).split("|")] if m else []
        r = S.row("H", ケース=x)[1]
        vals = [r["H1"], r["H2"], r["H3"], r["H3c（同時ピーク）"] or "—", r["H4"], r["H5"], r["H6"], r["H7"], r["H8"]]
        if cs != vals:
            bad.append(("HG", x))
    out.append(_ck("K02", "出典の行の特定", f"不一致 {bad}" if bad else "全キー 1 行ずつ・行番号一致・H1〜H8 は md と一致", "2 章の全キー 1 行ずつ・行番号が表と一致", not bad))
    # K03
    bad = []
    names = list(FILES.values()) + ["docs/hvac_conditions_v77.md", "docs/pv_plan_v82.md", "docs/pv_carport_v81.md", "docs/laundry_v79.md", "docs/lifeline_v66_rule_standard.md", "finance/cash_v74_results.csv", "finance/land_option.py"]
    try:
        for rel in names:
            if hashlib.sha256(_git("show", f"{HEAD}:rc-building/{rel}")).hexdigest() != _sha(ROOT / rel):
                bad.append(rel)
        old = yaml.safe_load(_git("show", f"{HEAD}:rc-building/spec.yaml").decode("utf-8"))
        for k in ("hvac_v75", "hvac_v77", "pv_carport_v81"):
            if old[k] != S.spec[k]:
                bad.append("spec:" + k)
        gok = True
    except Exception as e:  # noqa: BLE001
        bad.append(f"git: {e}")
        gok = False
    out.append(_ck("K03", "入力の不変", f"{len(names)} ファイル＋spec.yaml の読んだ節が着手前 HEAD {HEAD} と一致" if not bad else f"不一致 {bad}", f"SHA256 が HEAD {HEAD} と一致（spec.yaml は読んだ節の内容が一致）", not bad and gok))
    # K04・K05
    d4 = max(abs(hvac_cost(S, x, 30)["K"] - _f(S.row("H", ケース=x)[1]["30年 万円"])) for x in P["options"]["hvac"])
    out.append(_ck("K04", "空調 30 年の再現", f"最大差 {d4:.3f} 万円", "5 案とも ±0.1", d4 <= 0.1))
    s2 = hvac_cost(S, "S2", 30)
    ra = max(abs(hvac_cost(S, x, 30)["resid"]) for x in ("A0", "S3"))
    kk = {"S2/20": (hvac_cost(S, "S2", 20)["K"], 1435.1), "S2/50": (hvac_cost(S, "S2", 50)["K"], 2680.7), "A0/20": (hvac_cost(S, "A0", 20)["K"], 1477.3), "A0/50": (hvac_cost(S, "A0", 50)["K"], 3001.3)}
    d5 = max(abs(a - b) for a, b in kk.values())
    out.append(_ck("K05", "空調の逆算", f"ac_cost(S2) {s2['ac_cost']:.2f}・|r_A| {ra:.3f}・K_H の最大差 {d5:.2f}", "ac_cost 240.0±0.1・|r_A| < 0.1・K_H（S2・A0 の 20/50 年）±0.2", abs(s2["ac_cost"] - 240.0) <= 0.1 and ra < 0.1 and d5 <= 0.2))
    # K06
    d6 = max(abs(laundry_machine_cost(S, y, 30) - _f(S.row("L", 洗濯ケース=y)[1]["30 年費用 万円"])) for y in ("L1", "L2a", "L2b"))
    dl = laundry_machine_delta(S, "L2a", 30)
    out.append(_ck("K06", "ランドリー機器", f"30 年費用の最大差 {d6:.3f}・ΔLM(L2a,30) {dl:.2f}", "±0.1・ΔLM(L2a,30) ＝ −(L1 との差) ＝ 60.0±0.1", d6 <= 0.1 and abs(dl - 60.0) <= 0.1 and abs(dl + _f(S.row("L", 洗濯ケース="L2a")[1]["L1 との差 万円"])) <= 0.1))
    # K07
    es = e_share_of(S, "LD79A", P)
    yen = es * 35.0
    ca, cb = i2_aux(S, "S2"), i2_aux(S, "A0")
    cy = -_f(S.row("LE", 乾燥機の割合="0.60")[1]["同 円/年"])
    out.append(_ck("K07", "ランドリー構成", f"e_share {es:.1f}kWh・{yen:,.0f} 円（CSV {cy:,.0f}）・I2 S2 {ca:+.0f}・A0 {cb:+.0f}", "88.4±0.1・3,093±1・S2 +166・A0 −18", abs(es - 88.4) <= 0.1 and abs(yen - cy) <= 1 and ca == 166 and cb == -18))
    # K08
    d8 = 0.0
    rw = S.pv_row("C5b", "B", "PH", 0, 8.5, 15.0)
    for tax in TAXES:
        v2 = pv_value(S, P, rw, 20, "V2", tax, "mid", ctx)
        v1 = pv_value(S, P, rw, 20, "V1", tax, "mid", ctx)
        csvv = _f(rw["row"]["20年正味(税引前)万円" if tax == "pre" else "20年正味(税引後)万円"])
        d8 = max(d8, abs(v2 - csvv), abs(v1 - (csvv - _f(S.row("PC", ケース="C5b")[1]["計(ポリカ屋根)万円"]))))
    out.append(_ck("K08", "PV 20 年の再利用", f"最大差 {d8:.2e}", "V2 ＝ 20年正味（差 < 1e−9）、V1 ＝ それ − ポリカ屋根", d8 < 1e-9))
    # K09
    v20 = pv_value(S, P, rw, 20, "V1", "after", "mid", ctx)
    q20 = _f(S.row("Q", 年目="20")[1]["累計の差 万円（plan。Δ初期を t=0 に含む）"]) + 14.8325
    v30 = pv_value(S, P, rw, 30, "V1", "after", "opt", ctx)
    q30 = _f(S.row("Q", 年目="30")[1]["累計の差 万円（plan_l50）"]) + 14.8325
    v50 = pv_value(S, P, rw, 50, "V1", "after", "opt", ctx)
    q50 = _f(S.row("Q", 年目="50")[1]["累計の差 万円（plan_l50）"]) + 14.8325
    out.append(_ck("K09", "v8.2 との一致", f"V1(C5b・B・PH) 20 年 {v20:.2f}（v8.2 {q20:.2f}）・30 年 {v30:.2f}（{q30:.2f}）・50 年楽観 {v50:.2f}（{q50:.2f}）", "20 年 −138.81±0.01・30 年 −58.27±0.05・50 年楽観 102.82±0.05（v8.2 の累計の差＋予備費 14.8325 と一致）",
                   abs(v20 + 138.81) <= 0.01 and abs(v20 - q20) <= 0.01 and abs(v30 + 58.27) <= 0.05 and abs(v30 - q30) <= 0.05 and abs(v50 - 102.82) <= 0.05 and abs(v50 - q50) <= 0.05))
    # K10
    tau, _, _ = S.tau("中")
    worst_t, worst_s = 0.0, 0.0
    for case, pcs in (("C0", "P95"), ("C4b", "P95"), ("C5b", "P95"), ("C5b", "PH")):
        r = S.pv_row(case, "B", pcs, 0, 8.5, 15.0)
        res = pv_annual_terms(S, P, r, "after", ctx)
        info = res[2]
        tr = S.tax_rows(case, f"B・{pcs}", 8.5, "中")
        for ln, x in tr:
            t = int(x["年"])
            mod = info["t_early"] if t <= 17 else info["tax18"]
            worst_t = max(worst_t, abs(mod - _f(x["税合計円"])))
        worst_s = max(worst_s, abs(sum(info["t_early"] if t <= 17 else info["tax18"] for t in range(1, 21)) / 1e4 - _f(r["row"]["20年の税万円"])))
    out.append(_ck("K10", "税の年次構造", f"τ {tau:.4f}・年次の最大差 {worst_t:.2f} 円・Σ税の最大差 {worst_s:.4f} 万円", "τ 0.3266±0.0005・年次 ±3 円（20年の税が 0.01 万円＝100 円の丸めなので 1..17 年の按分に ±3 円出る。仕様書は ±1 円）・Σ税_1..20 ＝ 20年の税 ±0.01 万円", abs(tau - 0.3266) <= 0.0005 and worst_t <= 3.0 and worst_s <= 0.01))
    # K11
    o1, o0 = ops_delta(S, "AL66", 1), ops_delta(S, "S66", 30)
    out.append(_ck("K11", "運用", f"ΔO(AL66,1) {o1:.4f}・S66 {o0:.1f}", "−4.754±0.001・S66 ＝ 0", abs(o1 + 4.754) <= 0.001 and o0 == 0))
    # K12
    axes = {k: {v} for k, v in KWH_SRC.items() if k != "LD"}
    axes["LD"] = set(KWH_SRC["LD"].split("／"))
    allv = [s for v in axes.values() for s in v]
    out.append(_ck("K12", "二重計上の禁止", f"{len(allv)} 件の（ファイル:列）は重複なし", "同じ（ファイル, 列）が 2 つの成分に入っていない", len(allv) == len(set(allv))))
    # K13
    worst = 0.0
    n = 0
    for lst in U["rows"].values():
        for c in lst:
            for k, v in c["val"].items():
                if v is None:
                    continue
                worst = max(worst, abs(v - math.fsum(c["comp"][k])))
                n += 1
    out.append(_ck("K13", "組合せの和", f"{n} 値の最大差 {worst:.1e}", "V1・V2 ＝ 成分の和（差 < 1e−9）", worst < 1e-9))
    # K14
    tr = D["tables"]["trace"] if "trace" in D["tables"] else trace_rows(D)
    badt = trace_reread(tr[1])
    wd = 0.0
    for pl in D["plans"]:
        c = pl["c"]
        if c is None or pl["id"] not in ("E1", "E1'", "E2", "F1"):
            continue
        for N in NS:
            t = c["comp"][("V2" if pl["id"] == "E2" else "V1", N, "after")]
            f = (hvac_delta(S, c["H"], N, ctx["repeat"], None), laundry_machine_delta(S, c["LM"], N), laundry_layout_delta(S, P, c["LD"], c["H"], N),
                 pv_value(S, P, c["rw"], N, "V2" if pl["id"] == "E2" else "V1", "after", "mid", ctx), ops_delta(S, c["O"], N))
            wd = max(wd, max(abs(a - b) for a, b in zip(t, f)))
    out.append(_ck("K14", "勝者の成分が元資料と一致", f"trace {len(tr[1])} 行を読み直して不一致 {len(badt)}・成分の再計算の最大差 {wd:.1e}", "trace の元の値と一致・成分を再計算して差 < 1e−9", not badt and wd < 1e-9 and len(tr[1]) > 0))
    # K15
    allc = [c for lst in U["rows"].values() for c in lst]
    j1m0 = U["rows"][("J1", "M0")]
    m1 = U["rows"][("J2", "M1")]
    k15 = (not any(c["case"] in ("C4a", "C5a") for c in allc), {c["H"] for c in j1m0} == {"S2"}, not any(c["LD"] in ("LD78B", "LD69") for lst in (j1m0, U["rows"][("J2", "M0")]) for c in lst),
           not any(c["H"] in ("A0", "S3") and c["mode"] in "CD" for c in allc), not any(c["cov"] > 60.0 for c in allc),
           {c["H"] for c in m1} <= {"S0o", "A0"} and {c["LD"] for c in m1} == {"LD69"})
    out.append(_ck("K15", "除外", f"C4a・C5a なし {k15[0]}・J1/M0 の H は S2 のみ {k15[1]}・LD78B/LD69 は M0 で なし {k15[2]}・A0/S3×方式 C・D なし {k15[3]}・建蔽率 ≦ 60% {k15[4]}・M1 {k15[5]}", "全部 True", all(k15)))
    # K16・K17
    e1, e1p, e2, r, f1 = (pk[k]["winner"] if pk.get(k) else None for k in ("E1", "E1p", "E2", "R", "F1"))
    k16 = (e1 and (e1["H"], e1["LM"], e1["LD"], e1["pv"], e1["O"]) == ("S2", "L2a", "LD79A", "C0・B・P95", "S66"), e1p and e1p["H"] == "A0", e2 and e2["pv"] == "C5b・B・PH", r and r["stop"][0] >= 1 and r["H"] == "S2", pk["F6"] is None)
    out.append(_ck("K16", "推奨（実データ）", f"E1 {short(e1)}・E1' の H {e1p['H']}・E2 の P {e2['pv']}・R {r['pv']}（日射ゼロ {r['stop'][0]}）・F6 {'なし' if pk['F6'] is None else 'あり'}", "E1 ＝ S2・L2a・LD79A・C0・B・P95・S66、E1' の H ＝ A0、E2 の P ＝ C5b・B・PH、R の日射ゼロ ≧ 1 かつ H ＝ S2、F6 は必須条件を満たす空調なし", all(k16)))
    g = lambda c, N, t="after": c["val"][("V1", N, t)]
    k17 = (abs(g(e1, 20) - 98.1) <= 1 and abs(g(e1, 30) + 158.2) <= 1 and abs(g(e1, 50) - 501.3) <= 1 and abs(g(e1p, 30) - 78.2) <= 1 and abs(g(f1, 30) + 186.2) <= 1)
    out.append(_ck("K17", "見込みの値", f"E1 20/30/50 年 {g(e1, 20):+.1f}／{g(e1, 30):+.1f}／{g(e1, 50):+.1f}・E1' 30 年 {g(e1p, 30):+.1f}・F1 30 年 {g(f1, 30):+.1f}", "E1 ＝ +98.1／−158.2／+501.3（各 ±1.0）・E1' 30 年 +78.2±1.0・F1 30 年 −186.2±1.0", k17))
    # K18
    sh, sr = D["sens"]
    ids = sorted({x[0] for x in sr})
    out.append(_ck("K18", "感度の表", f"{len(sr)} 行・{','.join(ids)}", "X1〜X9 が全行そろい、各行に勝者と逆転の有無", ids == [f"X{i}" for i in range(1, 10)] and all(x[3] and x[12] for x in sr)))
    # K19
    t1 = {n: csv_text(t) for n, t in D["tables"].items()}
    t2 = {n: csv_text(t) for n, t in make_tables(D).items()}
    lf = all("\r" not in v for v in t1.values())
    out.append(_ck("K19", "決定的", f"CSV 8 本を 2 回出力して一致・\\r なし {lf}", "2 回の write でバイト一致（試験 T17 で write を 2 回実行）・LF のみ", lf and t1 == t2))
    # K20
    fh = finance_hash()
    ok_src, extra = True, []
    try:
        lt = _git("ls-tree", "-r", HEAD, "rc-building/src").decode().split("\n")
        old = {}
        for ln in lt:
            if ln.strip() and ln.endswith(".py"):
                meta, path = ln.split("\t")
                old[path[len("rc-building/"):]] = meta.split()[2]
        for rel, sha in old.items():
            if git_blob_sha((ROOT / rel).read_bytes()) != sha:
                extra.append(rel)
        now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
        newf = sorted(now - set(old))
        oldspec = _git("show", f"{HEAD}:rc-building/spec.yaml").decode("utf-8")
        app = (ROOT / "spec.yaml").read_text(encoding="utf-8").startswith(oldspec)
    except Exception as e:  # noqa: BLE001
        ok_src, newf, app = False, [], False
        extra.append(str(e))
    out.append(_ck("K20", "既存の不変", f"finance {fh[1]}（{fh[2]} ファイル）・src 既存 {len(old) if ok_src else '?'} 本の変更 {len(extra)}・新規 {newf}・spec.yaml 追記のみ {app}", "finance のハッシュ ＝ FINANCE_SHA（26 ファイル）・src の既存 .py は HEAD と一致・spec.yaml は追記のみ",
                   fh[0] == FINANCE_SHA and fh[2] == 26 and ok_src and not extra and app))
    return out


# ------------------------------------------------------------------ 収集
_C: dict = {}


def collect() -> dict:
    if "D" in _C:
        return _C["D"]
    S = Src()
    P = params()
    U = build_universe(S, P)
    pk = picks(P, U)
    U7 = build_universe(S, P, ld_only=["LD69"], allow_ld69=True)
    D = {"S": S, "P": P, "ctx": ctx_default(P), "U": U, "pk": pk, "U7": U7}
    D["plans"] = build_plans(S, P, U, pk, U7)
    D["sens"] = sens_rows(S, P, pk)
    D["tables"] = make_tables(D)
    D["checks"] = checks84(D)
    _C["D"] = D
    return D


# ------------------------------------------------------------------ グラフ
COMP_NAMES = ["ΔH 空調", "ΔLM ランドリー機器", "ΔLD ランドリー構成", "ΔP PV・売電・蓄電", "ΔO 運用"]
COMP_COL = ["#257de0", "#e0a000", "#c060c0", "#00a37a", "#7a7a7a"]


def _plt():
    import lifeline_graphs as G
    G.setup_font()
    return G.plt, G


def _plan(D, pid_):
    return next(p for p in D["plans"] if p["id"] == pid_)


def graph_breakdown(D, path: Path):
    plt, G = _plt()
    four = [_plan(D, i) for i in ("E1", "E1'", "E2", "F1")]
    labels = [f"{p['id']}\n{short(p['c'])}" for p in four]
    fig = plt.figure(figsize=(14, 7), facecolor="white")
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 2.4, 1], wspace=0.12)
    for k, (N, big) in enumerate(((20, False), (30, True), (50, False))):
        ax = fig.add_subplot(gs[0, k])
        for i, p in enumerate(four):
            comps = p["c"]["comp"][("V1", N, "after")]
            pos = neg = 0.0
            for j, v in enumerate(comps):
                if v >= 0:
                    ax.barh(i, v, left=pos, color=COMP_COL[j], height=0.6, label=COMP_NAMES[j] if (i == 0) else None)
                    pos += v
                else:
                    ax.barh(i, v, left=neg, color=COMP_COL[j], height=0.6, label=COMP_NAMES[j] if (i == 0) else None)
                    neg += v
            ax.plot([sum(comps)], [i], "o", color="black", ms=8 if big else 5, zorder=5)
            if big:
                ax.annotate(f"{sum(comps):+.1f}", (sum(comps), i), textcoords="offset points", xytext=(8, 8), fontsize=10)
        ax.axvline(0, color="#555555", lw=0.8)
        ax.set_yticks(range(len(four)))
        ax.set_yticklabels(labels if k == 0 else [""] * 4, fontsize=9)
        lo = min(min(0.0, sum(v for v in p["c"]["comp"][("V1", N, "after")] if v < 0)) for p in four)
        hi = max(max(sum(v for v in p["c"]["comp"][("V1", N, "after")] if v > 0), sum(p["c"]["comp"][("V1", N, "after")])) for p in four)
        ax.set_xlim(lo - 0.08 * (hi - lo), hi + 0.18 * (hi - lo))
        ax.invert_yaxis()
        ax.set_title(f"{N} 年（税引後）" + ("　世帯の現金 V1 の成分（黒点＝合計）" if big else ""), fontsize=11 if big else 10, loc="left")
        ax.set_xlabel("基準計画 B0 との差 万円")
    h, l = fig.axes[1].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, frameon=False, fontsize=10)
    fig.suptitle("最も経済的な総合プラン（v8.4）: 世帯の現金 V1 の成分（±30%・メーカー見積なし・所在不定の日射モデル・finance は変更していない）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.subplots_adjust(left=0.2, right=0.98, top=0.88, bottom=0.14)
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def horizon_series(D, c, view="V1"):
    S, P, ctx = D["S"], D["P"], D["ctx"]
    ys = []
    for N in range(0, 51):
        v = (hvac_delta(S, c["H"], N, True, None) + laundry_machine_delta(S, c["LM"], N) + laundry_layout_delta(S, P, c["LD"], c["H"], N)
             + pv_value(S, P, c["rw"], N, view, "after", "mid", ctx) + ops_delta(S, c["O"], N))
        ys.append(v)
    return ys


def graph_horizon(D, path: Path):
    plt, G = _plt()
    fig, ax = plt.subplots(figsize=(12, 6), facecolor="white")
    cols = {"E1": "#257de0", "E1'": "#d03030", "E2": "#00a37a", "F1": "#7a7a7a"}
    for i in ("E1", "E1'", "E2", "F1"):
        p = _plan(D, i)
        ys = horizon_series(D, p["c"])
        ax.plot(range(0, 51), ys, color=cols[i], lw=2.2 if i == "E1" else 1.7, label=f"{i}  {short(p['c'])}")
    for t, lab in ((13, "エアコン更新 13"), (26, "26"), (39, "39")):
        ax.axvline(t, color="#e0a000", lw=0.9, ls=":")
    for t in (15, 30, 45):
        ax.axvline(t, color="#c060c0", lw=0.9, ls=":")
    ax.axvline(31, color="#00a37a", lw=0.9, ls=":")
    ymin, ymax = ax.get_ylim()
    ax.text(15.2, ymax - (ymax - ymin) * 0.04, "MC-1 更新 15・30・45 年", color="#c060c0", fontsize=9)
    ax.text(13.2, ymin + (ymax - ymin) * 0.04, "ルームエアコン更新 13・26・39 年", color="#b08000", fontsize=9)
    ax.text(31.2, ymin + (ymax - ymin) * 0.12, "増設 PV・PCS の再投資 31 年", color="#00a37a", fontsize=9)
    ax.axhline(0, color="#555555", lw=0.8)
    ax.set_xlabel("年")
    ax.set_ylabel("世帯の現金 V1（税引後・中）累計 万円（B0 との差）")
    ax.legend(loc="upper left", fontsize=9, frameon=False)
    fig.suptitle("年数による順位の入れ替わり（世帯の現金 V1・税引後・PV は中の変種）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def graph_resilience(D, path: Path):
    plt, G = _plt()
    rows = D["U"]["rows"][("J1", "M0")]
    fig, ax = plt.subplots(figsize=(10, 7), facecolor="white")
    xs = [c["val"][MAIN] for c in rows]
    ys = [c["stop"][1] for c in rows]
    zs = [c["stop"][0] for c in rows]
    sc = ax.scatter(xs, ys, c=zs, cmap="viridis", s=26, alpha=0.7)
    cb = fig.colorbar(sc, ax=ax)
    cb.set_label("停電 日射ゼロの台数")
    pts = sorted({(x, y) for x, y in zip(xs, ys)}, key=lambda t: (-t[0], -t[1]))
    front, ymax = [], -1
    for x, y in pts:
        if y > ymax:
            front.append((x, y))
            ymax = y
    ax.step([f[0] for f in front], [f[1] for f in front], where="post", color="#d03030", lw=1.2, label="パレート前線")
    for pid_, col in (("E1", "#257de0"), ("E2", "#00a37a"), ("R", "#d03030")):
        c = _plan(D, pid_)["c"]
        x = c["val"][MAIN] if pid_ != "E2" else c["val"][("V1", 30, "after")]
        ax.scatter([x], [c["stop"][1]], s=140, facecolor="none", edgecolor=col, lw=2.2)
        dy = {"E1": -20, "E2": 12, "R": 8}[pid_]
        ax.annotate(f"{pid_}  {c['pv']}", (x, c["stop"][1]), textcoords="offset points", xytext=(-12, dy), fontsize=10, color=col, ha="right")
    ax.set_xlabel("V1 30 年（世帯の現金・税引後）万円")
    ax.set_ylabel("停電時に運転できる室内機の台数（曇天）")
    ax.legend(loc="lower left", frameon=False)
    fig.suptitle("経済性とレジリエンス（J1・M0 の全組合せ）", x=0.01, ha="left", color=G.INK, fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


def write_graphs(D, docs: Path):
    docs = Path(docs)
    graph_breakdown(D, docs / "best_plan_v84_breakdown.png")
    graph_horizon(D, docs / "best_plan_v84_horizon.png")
    graph_resilience(D, docs / "best_plan_v84_resilience.png")


# ------------------------------------------------------------------ 文書
def _tab(head, rows) -> list:
    L = ["| " + " | ".join(str(h) for h in head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    for r in rows:
        L.append("| " + " | ".join(str(x).replace("|", "／").replace("\n", " ") for x in r) + " |")
    return L


def _sg(x, nd=1):
    return "—" if x is None else f"{x:+,.{nd}f}"


def conclusion_lines(D) -> list:
    pl = {p["id"]: p for p in D["plans"]}
    g = lambda i, N, t="after": pl[i]["c"]["val"][("V1", N, t)]
    e1, e1p, e2, r, f1 = (pl[i]["c"] for i in ("E1", "E1'", "E2", "R", "F1"))
    KP = "E1'"
    return [
        f"- **最も経済的**な総合プラン（世帯の現金 V1・30 年・税引後・必須条件を満たすもの）は **E1: 空調 {e1['H']}・ランドリー {e1['LM']}＋{e1['LD']}・PV は屋根を延ばさず既存 25 枚の余剰を売る（{e1['pv']}）・運用 {e1['O']}**。"
        f"基準計画 B0 との差は 20 年 {_sg(g('E1', 20))}・30 年 {_sg(g('E1', 30))}・50 年 {_sg(g('E1', 50))} 万円（税引後）。",
        "- **見方と年数で答えが変わる**。屋根の拡張（C5b）は現金では元が取れず（V1）、全館空調の MC-1 の更新時期で空調の順位が年数により入れ替わる。",
        f"- 参考判定（H3c＝同時ピーク）では **E1'**（{e1p['H']}・{e1p['pv']}）が 20 年 {_sg(g(KP, 20))}・30 年 {_sg(g(KP, 30))}・50 年 {_sg(g(KP, 50))} 万円で、30 年だけ E1 より {g(KP, 30) - g('E1', 30):.0f} 万円得（20・50 年は S2 が有利）。V6（同時使用）の確認が前提。",
        f"- 本計画（v8.2・C5b の屋根）を続けるなら **E2**（{e2['pv']}）。E1 より V1 30 年で {g('E1', 30) - g('E2', 30):.1f} 万円少ない（差）。これは屋根の雨よけ・日よけの価値として払う額と読む（増分 V2 では C5b・B・PH が全年数で最良）。",
        f"- **レジリエンス重視 R**: {r['pv']}（停電 日射ゼロ {r['stop'][0]} 台）。E1 より V1 30 年で {g('E1', 30) - g('R', 30):.0f} 万円少ない。この差がレジリエンスの費用。",
        "- フォールバック: 売電不可 F1（C0・A・P95）・PH 不可 F2（E1 は不変）・10kW の手続き費用 F3・OB-1 否 F4（E1 は不変・E2 は不成立）・H3c 可 F5＝E1'・厳格な間取り F6（必須条件を満たす空調なし）・統合の本番化不可 F7（LD69）。",
        "- 本版は**提案**で、本計画を E1 に変えるには施主の決定が要る。finance は変更していない。要確認（U13・U3・U11・U10・V6・L-U9・L-U1 ほか）は 10 章。",
    ]


def build_md(D) -> str:
    S, P, U = D["S"], D["P"], D["U"]
    pl = {p["id"]: p for p in D["plans"]}
    e1, e1p, e2, rr, f1 = (pl[i]["c"] for i in ("E1", "E1'", "E2", "R", "F1"))
    L = ["# 最も経済的な総合プラン（v8.4）— 既存の試算の横断・組合せの選択", "",
         "> 提案（本計画・finance は変更しない）。既存の v7.5〜v8.2 の CSV と spec.yaml を読んで、空調・ランドリー・PV（売電・蓄電）・運用の組合せから経済的に最もよいものを数値規則で選んだ集計。新しい物理計算はしない。"
         " 数値は ±30%・メーカー見積なし・所在不定の日射モデル。stale_note_v84 を render_log に追記（図面・3D・CG・IFC は再生成していない）。", ""]
    L += ["## 1. 結論", ""] + conclusion_lines(D) + [""]
    L += ["## 2. 依頼と解釈", "",
          "- 依頼: 「現在、最も経済的な評価が高い総合的なプランを示してください」。ユーザー決定: 「間取りは現行で維持します」。ジム・シアターの入替（v8.3 として準備した途中の試算）は破棄済みで、**v8.3 は欠番**とし本版は v8.4。",
          "- **間取り**の読み方: **M0（主）**＝室の配置・面積（v6.9）を変えない。v7.6 の建具の変更（DC-1〜DC-7）と v7.8/v7.9 のランドリー統合（LGS D-45 撤去）は建具・内装の変更として候補に残す。**M1（厳格・感度）**＝DC-1〜DC-7 と LGS 撤去も不可。",
          "- 評価の見方: **世帯の現金 V1**（B0 との差の現金収支。追加屋根の費用も入れる。主）と **増分 V2**（C5b の屋根は採用済みとして PV の増分だけを数える。v8.1 の評価）。",
          "- 年数は 20・30・50 年、税は税引前・**税引後**（売電の雑所得の税・住民税・国保の増加）。割引率 0・2026 年の実質円。",
          "- 基準計画 B0（会計の原点。候補ではない）＝ 空調 A0（現行の全館空調）・ランドリー L1・構成 LD69・PV C0・方式 A・P95・運用 S66。",
          "- **主の判定セル**: V1・30 年・税引後・限界税率 中・p 8.5・u 15・J1（H3 strict）・M0。", ""]
    L += ["## 3. 選択肢と固定の前提", ""]
    L += _tab(["軸", "候補", "元の版・推奨"], [["H 空調", "S0o・S1・S2・S3・A0", "v7.7（本判定 S2／参考判定 S3・A0）"], ["LM ランドリー機器", "L2a・L2b", "v7.7（L2a）"],
                                              ["LD ランドリー構成", "LD69・LD78B・LD79A・LD79C", "v7.8・v7.9（LD79A）"], ["P PV・余剰・蓄電", "C0・C3・C4a・C4b・C5a・C5b × 方式 A〜D × PCS × ΔB × p × u × 税率", "v8.0・v8.1（v8.2 で C5b・B・PH を採用）"],
                                              ["O 運用", "S66・AL66・AM66・AH66", "v6.6（S66）"]])
    L += ["", "**再評価しない固定の前提**（比べる組合せでは差が 0 なので打ち消し合う）: 敷地 S0（小敷地・南延長）、購入時期 P1（今すぐ）、資産配分 B65（65/35。期待値最大の 100/0 は足切りで除外済み）、固都税・修繕・保険・光熱 11.8 万円/年・生活費 D 360 万円/年（finance の既定値）、AP 14 台。", ""]
    L += ["## 4. 経済最良プラン E1", "",
          f"**E1 ＝ {short(e1)}**（V1・30 年・税引後で次点との差 {_r(D['pk']['E1']['margin'])} 万円。同点規則の適用: {'あり（LD79A と LD79C は同額で C8 の大きい LD79A）' if D['pk']['E1']['tie'] else 'なし'}）。", ""]
    hd = ["成分", "20 年 税引前", "20 年 税引後", "30 年 税引前", "30 年 税引後", "50 年 税引前", "50 年 税引後"]
    rows = []
    for k, nm in enumerate(COMP_NAMES):
        rows.append([nm] + [_r(e1["comp"][("V1", N, t)][k]) for N in NS for t in TAXES])
    rows.append(["**V1 合計（万円）**"] + [_r(e1["val"][("V1", N, t)]) for N in NS for t in TAXES])
    L += _tab(hd, rows)
    L += ["", f"停電: 日射ゼロ {e1['stop'][0]}・曇天 {e1['stop'][1]}・晴天平均 {e1['stop'][2]} 台、h48 {e1['h48']:.1f}h。建蔽率 {e1['cov']:.2f}%（60% 以下）。要確認の依存: {'・'.join(e1['pendlist'])}。", "",
          "**出典の表**（`docs/best_plan/v84_trace.csv` の E1。各値は「ファイル・物理行（ヘッダーを 1 行目）・列」から読んだ）:", ""]
    trh, trr = D["tables"]["trace"]
    L += _tab(["成分", "候補", "ファイル", "行", "列", "元の値", "使い方"], [[r[1], r[2], r[4], r[5], r[6], r[7], r[8]] for r in trr if r[0] == "E1"])
    L += [""]
    L += ["## 5. 成分の定義と年数の延長", "",
          "全成分は基準計画 B0 との差の現金（＋が得）。万円・累計・割引なし。", "",
          "- **ΔH**（4.1）＝ −(K_H(x,N) − K_H(A0,N))。K_H ＝ 初期 ＋ N ×（電気代差 ＋ 維持）＋ 更新（更新年 < N。N 年目は見込まない）。方式 A は MC-1 600 万円とデシカを 15 年ごと、方式 B はルームエアコン（初期の 80%・逆算した ac_cost）を 13 年ごと・デシカを 15 年ごと。50 年は同じ周期の繰返し【仮定 A6】。",
          "- **ΔLM**（4.2）＝ −(K_L(y,N) − K_L(L1,N))。K_L ＝ 初期 ＋ 更新（10 年ごと）＋ N ×（維持 ＋ 電気代差 ＋ 空調 kWh 差 × 35/1e4）。",
          "- **ΔLD**（4.3）＝ −初期 ＋ N ×（乾燥機の割合 0.25→0.60 の電力差 88.4 ＋ I2 の補助暖房の変化）× 35/1e4。",
          "- **ΔP**（4.4）: 20 年は v8.1 の 20年正味を再利用（V1 はそこからポリカ屋根の計を引く）。21 年目以降は年の利得（一定）− 売電の税（18 年目以降の税 τ×売電収入。τ は v81_tax の C5b・B・PH・8.5・中の 18 年目から取る）− 蓄電池の按分。50 年の変種: 保守（効果は 20 年で終わる）・**中（主）**（31 年目に増設モジュール 20 万円/kWp × 増設 kWp と PCS 案の費用を 1 回再投資）・楽観（50 年続き更新なし）。",
          "- **ΔO**（4.5）＝ −net_vs_s66_yen × N / 1e4。S66 が全年数で最良。", ""]
    chk = {k["no"]: k for k in D["checks"]}
    L += ["検算の結果: " + "・".join(f"{n} {chk[n]['value']}" for n in ("K04", "K05", "K06", "K09")) + "。", ""]
    L += ["## 6. 必須条件と除外", "",
          "必須条件 H1〜H8（`hvac_conditions_v77.md` 5 章）。**J1（本判定）は H3 strict、J2（参考判定）は H3 の代わりに H3c（同時ピーク）**。", ""]
    oh, orr = D["tables"]["options"]
    L += _tab(["空調", "J1", "J2", "M1", "不合格の条件"], [[r[1], r[2], r[3], r[4], r[5]] for r in orr if r[0] == "H"])
    L += ["", "ランドリー構成（LC1 通り抜け C8 ≧ 600、LC2 容量 C9 ≧ 室内干し）:", ""]
    L += _tab(["構成", "M0", "M1", "理由"], [[r[1], r[2], r[4], r[7]] for r in orr if r[0] == "LD"])
    bad = Counter(r[5] for r in orr if r[0] == "P" and r[5])
    pvb = Counter(r[1].split("・")[0] for r in orr if r[0] == "P" and r[5])
    L += ["", f"PV（PG1 G1〜G8 適合・PG2 停電を悪化させない・PG3 **建蔽率 ≦ 60%**・PG4 税の行あり）: 不合格 {sum(bad.values())} 行（{'・'.join(f'{k} {v}' for k, v in sorted(bad.items()))}）。ケース別: {'・'.join(f'{k} {v} 行' for k, v in sorted(pvb.items()))}（C4a・C5a は G2・G6 で OB-1 に当たる）。", "",
          "A0・S3 と方式 C・D（蓄電池増設）の組合せは停電の値が未計算なので候補から外す（R は S2 だけで選ぶ）。", ""]
    n = {k: len(v) for k, v in U["rows"].items()}
    L += [f"列挙の数: 直積 {U['raw']:,} 行（H 5 × LM 2 × LD 4 × P {len(U['rws'])} × O 4）から、必須条件で残った組合せ J1・M0 {n[('J1', 'M0')]:,}・J2・M0 {n[('J2', 'M0')]:,}・J2・M1 {n[('J2', 'M1')]:,}・J1・M1 {n[('J1', 'M1')]}（`v84_combos.csv`）。", ""]
    L += ["## 7. 相互作用", ""]
    w30 = i1_width(S, P, "A0", 30)
    L += _tab(["ID", "影響", "扱い"], [
        ["I1", "空調の電力量 ↔ PV の自家消費・売電", f"S2 は追加の補正なしで足し算が成り立つ。A0・S3 は 0 と置き、幅 ΔkWh×(35−8.5)×N/1e4×0.35 を別列に出す（30 年で {w30:.1f} 万円。E1' の勝者は幅で変わるか: 感度 X8）"],
        ["I2", "ランドリー統合 ↔ 空調の補助暖房", "ΔLD の e_aux（v78_hvac）。S3 は B0 の A0 の「なし」を基準にして、扉廃止による補助暖房の増加を二重に得にしない"],
        ["I3", "乾燥機の割合 ↔ 除湿機・買電", "ΔLD の e_share（0.60 で −88.4kWh/年）"], ["I4", "運用（AI）↔ PV の自家消費", "0 と置く（S66 の優位は変わらない）"],
        ["I5", "売電 ↔ 停電", "なし（停電時は自立運転で売電しない）"], ["I6", "空調の停電負荷 ↔ 蓄電池増設", "A0・S3 × 方式 C・D は除外"], ["I7", "買電の単価", "35 円/kWh（主）。感度 X6 で 8.5 円/kWh"]])
    L += ["", "**電力の二重計上はしない**: L2a の電力は S66'・S2 の電気代差・v8.1 の PV の計算にすべて入っている。LM は「L1 比」の差だけ、LD は割合 0.25→0.60 の差と I2 だけを足す（K12）。", ""]
    L += ["## 8. 全セルの勝者", "", "セル（view × 年数 × 税 × 判定 × 間取り）ごとの勝者（`v84_best.csv` は 48 行）。H・LM・LD・P・O を「・」でつなぐ（値は万円）。", ""]
    bh, br = D["tables"]["best"]
    cellmap = {(r[1], r[2], r[3], r[4], r[5]): r for r in br}
    rows = []
    for view in P["views"]:
        for N in P["horizons"]:
            for tax in TAXES:
                row = [f"{view}・{N} 年・{TAX_JA[tax]}"]
                for j, lay in (("J1", "M0"), ("J2", "M0"), ("J2", "M1")):
                    r = cellmap[(view, N, TAX_JA[tax], j, lay)]
                    row.append("なし" if not r[7] else f"{r[6].replace('|', '・')}（{r[7]}）")
                rows.append(row)
    L += _tab(["セル", "J1・M0", "J2・M0", "J2・M1（H3c ○ の A0 だけ）"], rows)
    main = cellmap[("V1", 30, "税引後", "J1", "M0")][6]
    diffs = [f"{k[0]}・{k[1]} 年・{k[2]}・{k[3]}・{k[4]}" for k, r in cellmap.items() if r[6] != main and k[3] == "J1" and k[4] == "M0" and k[0] == "V1"]
    L += ["", "J1・M0 の V1 のセルで主の判定セルと勝者が違うセル: " + ("、".join(diffs) if diffs else "なし") + "。V2 のセルは定義により PV が C5b の行に限られる。J1・M1 は必須条件を満たす空調がなく勝者なし。", ""]
    L += ["## 9. 本計画（v8.2）を前提にした最良 E2 とレジリエンス重視 R", "",
          f"**E2 ＝ {short(e2)}**（V2・30 年・税引後）。PV の成分（V2）は 20 年 {_sg(e2['comp'][('V2', 20, 'after')][3])}・30 年 {_sg(e2['comp'][('V2', 30, 'after')][3])}・50 年 {_sg(e2['comp'][('V2', 50, 'after')][3])} 万円（50 年は中。楽観は {_sg(pv_value(S, P, e2['rw'], 50, 'V2', 'after', 'opt', D['ctx']))}）。"
          f"V1 では 20 年 {_sg(e2['val'][('V1', 20, 'after')])}・30 年 {_sg(e2['val'][('V1', 30, 'after')])}・50 年 {_sg(e2['val'][('V1', 50, 'after')])} 万円（B0 との差なので負もありうる）。", "",
          f"**R ＝ {short(rr)}**（J1・M0 で停電 日射ゼロ ≧ 1 台の中で V1 30 年が最大）。日射ゼロ {rr['stop'][0]}・曇天 {rr['stop'][1]}・晴天平均 {rr['stop'][2]} 台・h48 {rr['h48']:.1f}h。V1 は 20 年 {_sg(rr['val'][('V1', 20, 'after')])}・30 年 {_sg(rr['val'][('V1', 30, 'after')])}・50 年 {_sg(rr['val'][('V1', 50, 'after')])} 万円で、E1 より 30 年で {e1['val'][('V1', 30, 'after')] - rr['val'][('V1', 30, 'after')]:.0f} 万円少ない。この差が**レジリエンス**の費用。蓄電池増設（U10・U14）が要確認。", ""]
    L += _tab(["プラン", "H", "LM", "LD", "P", "O", "V1 20 年 後", "V1 30 年 後", "V1 50 年 後", "停電 日射ゼロ／曇天／晴天平均", "h48"],
              [[p["id"], p["c"]["H"], p["c"]["LM"], p["c"]["LD"], p["c"]["pv"], p["c"]["O"]] + [_r(p["c"]["val"][("V1", N, "after")]) for N in NS] + [f"{p['c']['stop'][0]}／{p['c']['stop'][1]}／{p['c']['stop'][2]}", _r(p["c"]["h48"])]
               for p in D["plans"] if p["id"] in ("E1", "E1'", "E2", "R", "F1")])
    L += [""]
    L += ["## 10. 要確認とフォールバック", ""]
    L += _tab(["ID", "内容", "依存する候補", "出典"], [
        ["U13", "売電契約・逆潮流ありの系統連系", "方式 B・D", "v82_pending"], ["U3", "10kW の区分・**小規模事業用電気工作物**の届出", "方式 B・D（全ケース）", "同上"], ["U11", "ハイブリッド PCS の PV 入力", "PCS PH", "同上"],
        ["U10", "OB-1 の規制（屋根の縁から 1,000 ちょうど）", "C4b・C5b・増設蓄電池", "同上"], ["U4〜U8・U12", "架台の連結・積雪風・樋・確認申請・防犯・防火", "C3・C4b・C5b", "同上"], ["U14", "蓄電池の寿命と更新費", "方式 C・D", "v8.1"],
        ["U15", "売電の税", "方式 B・D の税引後", "v8.1"], ["V6", "同時使用の扱い（H3c）", "J2 で合格の S3・A0", "v7.6・v7.7"], ["V1〜V9", "扉・開口・垂れ壁・本番化", "S1・S2・S3", "v7.6"],
        ["L-U9", "ランドリー統合の本番化（LGS 撤去・既存テスト）", "LD78B・LD79", "v7.8・v7.9"], ["L-U1", "v6.9 のランドリーの C8・C9（未評価）", "LD69", "本書"]])
    L += ["", "フォールバック（`v84_plans.csv` の F1〜F7）:", ""]
    L += _tab(["ID", "名前", "構成", "V1 30 年 後", "E1 との差", "備考"], [[p["id"], p["name"], short(p["c"]) if p["c"] else "なし", _r(p["c"]["val"][("V1", 30, "after")]) if p["c"] else "", _r(p["c"]["val"][("V1", 30, "after")] - e1["val"][("V1", 30, "after")]) if p["c"] else "", p["note"]]
                                            for p in D["plans"] if p["id"].startswith("F")])
    L += [""]
    L += ["## 11. 感度と逆転の条件", ""]
    sh, sr = D["sens"]
    L += _tab(["ID", "変更", "値", "E1 の P", "E1 の H", "E1' の H", "E2 の P", "R の P", "F1 の P", "50 年の P", "逆転・変化の条件"], [[r[0], r[1], r[2], r[4], r[5], r[7], r[8], r[9], r[10], r[11], r[12]] for r in sr])
    ch = [r for r in sr if not r[12].startswith("変わらない") and r[0] != "X2" or (r[0] == "X2" and r[1] == "限界税率" and not r[12].startswith("変わらない"))]
    L += ["", "**逆転する条件**（上の表から）:", ""]
    if ch:
        L += [f"- {r[0]}（{r[1]} {r[2]}）: {r[12]}" for r in ch]
    else:
        L += ["- 感度の範囲では E1 の P・H は変わらない。"]
    L += ["- J2（H3c を認める）では 30 年だけ A0 が S2 に勝つ（20・50 年は S2）。MC-1 の更新 600 万円（15 年ごと）とルームエアコンの更新（13 年ごと）の時期の差による。", ""]
    L += ["## 12. 本番・finance との関係", "",
          "- **finance は変更していない**（`finance/` の 26 ファイルのハッシュが v8.2 と同じ。新規ファイルも足さない）。既存の `src/*.py`・図面・3D・CG・IFC・既存テスト・spec.yaml の既存行は書き換えない（spec.yaml は `best_plan_v84` の追記のみ）。",
          "- `dist/render/render_log.json` に **stale_note_v84** を追記（`stale_since` は v7.0 のまま）。v8.2 の置換表は変えない。",
          "- E1 は v8.2 の本計画（C5b の屋根）と違う（N1）。**E1 を本計画にするかは施主の決定**で、本版は提案。", ""]
    L += ["## 13. 【仮定】・未確認事項", ""]
    L += _tab(["ID", "内容"], [["A0", "v8.3（ジム・シアター入替）は欠番。本版は v8.4"], ["A1", "主の判定セル: V1・30 年・税引後・中・p 8.5・u 15・J1・M0"], ["A2", "割引率 0、2026 年の実質円"],
                              ["A3", "基準計画 B0＝A0・L1・LD69・C0・A・P95・S66。finance の建築工事費の空調は A0 相当"], ["A4", "「間取りは現行で維持」＝室の配置・面積の維持（M0）。M1 を併記"],
                              ["A5", "A0・S3 と PV の組合せの h48 は A0 の D 持続 h（48.4h）"], ["A6", "空調の 50 年は更新を同じ周期で繰り返す。N 年目の更新は数えない"], ["A7", "蓄電池の N 年の費用は u×ΔB×N/L"],
                              ["A8", "追加屋根・架台は 50 年もつ。増設 PV・PCS 案は 31 年目に 1 回再投資（中）"], ["A9", "I1 は 0 と置き幅を別列"], ["A10", "I4 は 0"], ["A11", "電力の単価 35 円/kWh（感度 8.5）"],
                              ["A12", "LD69 は C8・C9 が未評価で M0 では候補外（L-U1）。M1 では要確認のまま採る"], ["A13", "費用はすべて元資料の単価（±30%・メーカー見積なし・所在不定の日射）"],
                              ["A14", "B 系の K_H の補助 kWh は非合併の補助暖房を含む。A 系（S3・A0）は含まないので、I2 の基準を B0（A0 の非合併）に置く（仕様書の S3 の +171 を −9 に修正）"],
                              ["N1", "E1 は v8.2 の本計画と違う。施主の判断"], ["N2", "finance の建築工事費の空調の内訳（A0 相当か）。V1 の絶対値だけが動く"], ["N3", "全館空調 MC-1 の実際の更新年数・費用（30 年と 50 年の順位を左右する）"],
                              ["N4", "A0・S3 と PV の組合せの自家消費（I1）の正確な値"], ["N5", "増設 PV・PCS の寿命と再投資の要否（50 年の勝者を左右する）"], ["L-U1", "v6.9 のランドリーの C8・C9"]])
    L += [""]
    L += ["## 14. 生成物・実行方法・試験", "",
          "- 生成物: `src/best_plan_v84.py`・`docs/best_plan_v84.md`・`docs/best_plan/v84_{sources,options,components,combos,best,plans,sensitivity,trace,checks}.csv`・`docs/best_plan_v84_{breakdown,horizon,resilience}.png`・ブリーフ 89 章・README・`render_log.json` の stale_note_v84・spec.yaml の `best_plan_v84`・`tests/test_v84.py`。",
          "- 実行: `python3 src/best_plan_v84.py --write`（決定的）、`python3 -m pytest tests/test_v84.py -q`。v7.8・v7.9・v8.0・v8.1 の `--write` は再実行しない。", ""]
    L += _tab(["番号", "項目", "値", "基準", "判定"], [[k["no"], k["item"], k["value"], k["crit"], "合格" if k["ok"] else "不合格"] for k in D["checks"]])
    return "\n".join(L).replace("\r", "") + "\n"


def brief_text(D) -> str:
    pl = {p["id"]: p for p in D["plans"]}
    e1, e1p, e2, rr = (pl[i]["c"] for i in ("E1", "E1'", "E2", "R"))
    g = lambda c, N: c["val"][("V1", N, "after")]
    L = ["## 89. 最も経済的な総合プラン（v8.4）", "",
         "既存の試算（v7.5〜v8.2）を横断して、空調・ランドリー・PV（売電・蓄電）・運用の組合せから経済的に最もよいものを数値規則で選んだ集計（新しい物理計算なし・finance は変更していない）。"
         "詳細は `docs/best_plan_v84.md`・`docs/best_plan/v84_*.csv`・`src/best_plan_v84.py`。数値は ±30%・メーカー見積なし・所在不定の日射モデル。", "",
         "### 89.1 依頼と解釈", "",
         "依頼「現在、最も経済的な評価が高い総合的なプランを示してください」。ユーザー決定「間取りは現行で維持します」（v6.9 の室の配置・面積を変えない＝M0。建具・LGS 撤去は候補に残し、厳格な M1 を併記）。ジム・シアターの入替は見送り、v8.3 は欠番。"
         "評価は世帯の現金 V1（追加屋根の費用も含む・主）と増分 V2（C5b の屋根は採用済み）、20・30・50 年、税引前・税引後。基準計画 B0＝A0・L1・LD69・C0・A・P95・S66。主の判定セル＝V1・30 年・税引後・J1・M0。", "",
         "### 89.2 選択肢と必須条件", "",
         "空調 S0o・S1・S2・S3・A0（H1〜H8。本判定 J1 は H3 strict で S2 だけが合格、参考判定 J2 は H3c で S3・A0 も合格）・ランドリー L2a・L2b・構成 LD69・LD78B・LD79A・LD79C（C8 ≧ 600。LD69 は未評価で M0 では候補外）・PV の 6 ケース × 方式 A〜D × PCS × 蓄電池（G1〜G8・停電・建蔽率 ≦ 60% で C4a・C5a を除外）・運用 S66・AL66・AM66・AH66。", "",
         "### 89.3 経済最良プラン E1", "",
         f"**E1 ＝ 空調 {e1['H']}・ランドリー {e1['LM']}＋{e1['LD']}・PV {e1['pv']}（屋根を延ばさず既存 25 枚の余剰を売る）・運用 {e1['O']}**。", ""]
    L += _tab(["成分（万円）", "20 年", "30 年", "50 年"], [[nm] + [_r(e1["comp"][("V1", N, "after")][k]) for N in NS] for k, nm in enumerate(COMP_NAMES)] + [["**V1 合計（税引後）**"] + [_r(g(e1, N)) for N in NS]])
    L += ["", "### 89.4 年数・見方による違いと E1'・E2・R", "",
          f"- E1'（参考判定 J2）: {short(e1p)}。V1 税引後 20/30/50 年 ＝ {g(e1p, 20):+.1f}／{g(e1p, 30):+.1f}／{g(e1p, 50):+.1f} 万円。30 年は E1 より {g(e1p, 30) - g(e1, 30):.0f} 万円得だが 20・50 年は S2 が有利（MC-1 とエアコンの更新時期）。",
          f"- E2（本計画 v8.2 の C5b の屋根を前提・V2）: {short(e2)}。V1 税引後 20/30/50 年 ＝ {g(e2, 20):+.1f}／{g(e2, 30):+.1f}／{g(e2, 50):+.1f} 万円。E1 との差は屋根の雨よけ・日よけの価値として払う額。",
          f"- R（レジリエンス重視）: {short(rr)}。V1 30 年 {g(rr, 30):+.1f} 万円。", "",
          "### 89.5 要確認とフォールバック", "",
          "要確認: U13（売電契約）・U3（10kW・小規模事業用電気工作物）・U11（PH）・U10（OB-1）・U14・U15・V6（同時使用）・L-U9・L-U1。フォールバック F1〜F7（売電不可・PH 不可・手続き費用・OB-1 否・H3c 可・厳格な間取り・統合の本番化不可）は `docs/best_plan_v84.md` 10 章。E1 を本計画にするかは施主の決定（本版は提案）。", "",
          "### 89.6 生成物", "",
          "`src/best_plan_v84.py`・`docs/best_plan_v84.md`・`docs/best_plan/v84_*.csv`（9 本）・`docs/best_plan_v84_{breakdown,horizon,resilience}.png`・spec.yaml `best_plan_v84`（追記のみ）・`tests/test_v84.py`・`dist/render/render_log.json` の `stale_note_v84`。"
          "注意: v7.8〜v8.1 の `--write` は再実行しない（v7.8 / v7.9 は 84/85 章以降を置き換える）。v8.0 / v8.1 の `--write` を後から実行しても 89 章・README の v8.4 の行・`stale_note_v84` は残る。"]
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    pl = {p["id"]: p for p in D["plans"]}
    e1, e1p, e2 = (pl[i]["c"] for i in ("E1", "E1'", "E2"))
    g = lambda c, N: c["val"][("V1", N, "after")]
    return (f"**v8.4**（最も経済的な総合プラン）: 既存の試算を横断して組合せから選んだ集計。経済最良 E1＝{short(e1)}（世帯の現金 V1・税引後 20/30/50 年 {g(e1, 20):+.0f}／{g(e1, 30):+.0f}／{g(e1, 50):+.0f} 万円）。"
            f"参考判定 E1'（{e1p['H']}）は 30 年 {g(e1p, 30):+.0f} 万円、本計画（C5b）を続ける E2 は {e2['pv']}。レジリエンス重視 R・フォールバック F1〜F7・感度は md。"
            "finance は変更していない（読むだけ）。v8.3 は欠番。本版は提案で、E1 を本計画にするかは施主の決定。`dist/render/render_log.json` に `stale_note_v84`。"
            "`python3 src/best_plan_v84.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v84.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v84", None)
    d["stale_note_v84"] = STALE_V84
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    """89 章の append。既に 89 章があればその見出しから次の `\\n## ` の直前（無ければ末尾）までを置き換える。88 章以前は変えない。"""
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", t)]
    if "\n## 89. " not in t and heads and heads[-1] != 88:
        raise RuntimeError(f"ブリーフの最終章が 88 ではない（{heads[-1]}）。止めて報告する")
    new = brief_text(D)
    i = t.find("\n## 89. ")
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
    art = "- `docs/best_plan_v84.md`・`docs/best_plan/v84_*.csv`・`docs/best_plan_v84_{breakdown,horizon,resilience}.png`（v8.4：最も経済的な総合プラン。`src/best_plan_v84.py`）"
    cmds = ["python3 src/best_plan_v84.py --write             # v8.4 最も経済的な総合プラン（CSV 9 本・PNG 3 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v84.py -q           # v8.4 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v8.4**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `docs/best_plan_v84.md`") or ln.startswith("python3 src/best_plan_v84.py") or ln.startswith("python3 -m pytest tests/test_v84.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.2**"):
            res += ["", para]
        elif ln.startswith("- `docs/pv_plan_v82.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v82.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    docs = out_root / "docs"
    (docs / "best_plan").mkdir(parents=True, exist_ok=True)
    write_csvs(D, docs / "best_plan")
    (docs / "best_plan_v84.md").write_text(build_md(D), encoding="utf-8", newline="\n")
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
    L = []
    for p in D["plans"]:
        c = p["c"]
        if c is None:
            L.append(f"{p['id']}: なし／{p['note'][:80]}")
            continue
        L.append(f"{p['id']}: {short(c)}  V1 税引後 20/30/50年 {c['val'][('V1', 20, 'after')]:+.1f}／{c['val'][('V1', 30, 'after')]:+.1f}／{c['val'][('V1', 50, 'after')]:+.1f} 万円")
    L.append("検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"]))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    D = collect()
    if a.write:
        write(ROOT, D)
    print(summary(D))


if __name__ == "__main__":
    main()
