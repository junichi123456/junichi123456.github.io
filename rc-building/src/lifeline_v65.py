#!/usr/bin/env python3
"""v6.5 AI による電力管理（追加シナリオ）と停電時の通信継続の撤廃の集計・文書・グラフ。

lifeline_sim の追加シナリオ（S65・AR・AL・AM・AH）・outage_v65・ap_plan.wifi_states を読んで表にまとめる。乱数なし。

  python3 src/lifeline_v65.py            # 要約を表示
  python3 src/lifeline_v65.py --write    # docs/lifeline/v65_*.csv・docs/lifeline/graphs/v65_ai_compare.png・docs/lifeline_v65_ai_power.md を生成
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import lifeline_sim as LS  # noqa: E402
import ap_plan as AP  # noqa: E402
import history_v65 as H65  # noqa: E402

KEYS = ("S", "S65", "AR", "AL", "AM", "AH")
LABELS = {"S": "標準 S（v6.3）", "S65": "S65（予備回線なし）", "AR": "ルール運用 AR", "AL": "AI 管理 低 AL", "AM": "AI 管理 中 AM", "AH": "AI 管理 高 AH"}
SHORT = {"S": "S", "S65": "S65", "AR": "AR", "AL": "AL", "AM": "AM", "AH": "AH"}
LEVER_ROWS = [  # (名称, 動かすパラメータ)
    ("負荷シフト（食洗機・端末の充電）", ["shift"]), ("予熱・予冷", ["heat_add", "cool_shift"]), ("空調・加湿の最適制御", ["hvac_save", "hum_save"]),
    ("未使用エリアの AP オフ・NVR イベント録画", ["ap_level", "nvr_save_w"]), ("天気予報に基づく蓄電池の運用", ["release_kwh"]), ("AI の待機電力", ["standby_w"])]
ZERO = dict(label="なし", ap_level=0, shift=0.0, heat_add=0.0, cool_shift=0.0, hvac_save=0.0, hum_save=0.0, nvr_save_w=0.0, release_kwh=0.0, standby_w=0.0, paid=False)


def lever_level(params) -> dict:
    mid = LS.AI_LEVELS["mid"]
    lv = dict(ZERO)
    for p in params:
        lv[p] = mid[p]
    return lv


def compute() -> dict:
    ctx = H65.context()      # v6.6: v6.5 の記録は凍結文脈（間取り v6.1・AP 15 台）
    R = {k: LS.simulate(k, ctx) for k in KEYS}
    base = R["S65"]
    lev = []
    for name, params in LEVER_ROWS:
        r = LS.simulate(dict(merge=["S65"], ai=lever_level(params)), ctx)
        lev.append(dict(lever=name, params=params, d_grid=r["annual"]["grid"] - base["annual"]["grid"], d_curtail=r["annual"]["curtail"] - base["annual"]["curtail"],
                        d_demand=r["annual"]["demand"] - base["annual"]["demand"]))
    return dict(ctx=ctx, R=R, levers=lev, outage_v65=LS.outage_v65(ctx), outage_v63=LS.outage(ctx, R["S"]), states=AP.wifi_states(ctx["h"]), d0=LS._existing_d0())


def net_vs_s65(c, k) -> float:
    R = c["R"]
    cs = R[k]["costs"]
    return (R[k]["annual"]["grid"] - R["S65"]["annual"]["grid"]) * LS.PRICES["kwh_yen"] + cs["ai_license_yen"] + cs["ai_hw_yen_year"]


def per13_with_ai(c, k) -> float:
    cs = c["R"][k]["costs"]
    return (c["d0"] * 1e4 - cs["total"] - cs["ai_license_yen"]) / LS.BUFFER_MONTHS


def scenario_rows(c) -> list:
    R, out = c["R"], []
    s = R["S"]
    for k in KEYS:
        r = R[k]
        a, cs, it = r["annual"], r["costs"], r["items"]
        out.append(dict(scenario=k, label=LS.SCENARIOS[k]["label"] if k in LS.SCENARIOS else LS.V65_SCENARIOS[k]["label"], demand_kwh=round(a["demand"], 1), pv_kwh=round(a["pv"], 1),
                        self_kwh=round(a["self"], 1), curtail_kwh=round(a["curtail"], 1), curtail_vs_s_kwh=round(a["curtail"] - s["annual"]["curtail"], 1), grid_kwh=round(a["grid"], 1),
                        network_kwh=round(it["network"], 1), heat_kwh=round(it["heat"], 1), cool_kwh=round(it["cool"], 1), hum_kwh=round(it["hum"], 1),
                        elec_yen=int(round(cs["annual"]["elec_yen"])), comm_yen=int(round(cs["annual"]["comm_yen"])), lifeline_yen=int(round(cs["total"])),
                        ai_license_yen=int(round(cs["ai_license_yen"])), ai_hw_yen_year=int(round(cs["ai_hw_yen_year"])),
                        net_vs_s65_yen=("" if k == "S" else int(round(net_vs_s65(c, k)))), per13_yen=int(round(LS.per13_yen(c["d0"], cs["total"]))),
                        per13_with_ai_yen=int(round(per13_with_ai(c, k)))))
    return out


SCEN_COLS = ["scenario", "label", "demand_kwh", "pv_kwh", "self_kwh", "curtail_kwh", "curtail_vs_s_kwh", "grid_kwh", "network_kwh", "heat_kwh", "cool_kwh", "hum_kwh",
             "elec_yen", "comm_yen", "lifeline_yen", "ai_license_yen", "ai_hw_yen_year", "net_vs_s65_yen", "per13_yen", "per13_with_ai_yen"]
LEVER_COLS = ["lever", "param", "low", "mid", "high", "d_grid_kwh_mid", "d_curtail_kwh_mid", "d_demand_kwh_mid"]


def lever_rows(c) -> list:
    out = []
    for lv in c["levers"]:
        def vals(key):
            return "／".join(f"{LS.AI_LEVELS[x][key]:g}" for x in ("low", "mid", "high"))
        out.append(dict(lever=lv["lever"], param="・".join(lv["params"]), low="|".join(f"{LS.AI_LEVELS['low'][p]:g}" for p in lv["params"]),
                        mid="|".join(f"{LS.AI_LEVELS['mid'][p]:g}" for p in lv["params"]), high="|".join(f"{LS.AI_LEVELS['high'][p]:g}" for p in lv["params"]),
                        d_grid_kwh_mid=round(lv["d_grid"], 1), d_curtail_kwh_mid=round(lv["d_curtail"], 1), d_demand_kwh_mid=round(lv["d_demand"], 1)))
    return out


def _write_csv(path: Path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


# ------------------------------------------------------------------ グラフ
def make_figure(c):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import lifeline_graphs as LG
    LG.setup_font()
    R = c["R"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.6), gridspec_kw=dict(width_ratios=[1.0, 1.0]))
    x = np.arange(len(KEYS))
    wd = 0.38
    grid = [R[k]["annual"]["grid"] for k in KEYS]
    cur = [R[k]["annual"]["curtail"] for k in KEYS]
    b1 = ax1.bar(x - wd / 2, grid, wd, color=LG.C_ELEC, label="買電")
    b2 = ax1.bar(x + wd / 2, cur, wd, color=LG.C_COMM, label="出力抑制")
    for b, v in list(zip(b1, grid)) + list(zip(b2, cur)):
        ax1.text(b.get_x() + b.get_width() / 2, v + 120, f"{v:,.0f}", ha="center", va="bottom", fontsize=8.5, color=LG.INK)
    ax1.axhline(R["S"]["annual"]["curtail"], color=LG.MUTED, lw=1.0, ls="--", label=f"S の出力抑制 {R['S']['annual']['curtail']:,.0f}")
    ax1.set_xticks(x, [SHORT[k] for k in KEYS])
    ax1.set_ylabel("kWh/年")
    ax1.set_ylim(0, max(grid) * 1.22)
    ax1.set_title("買電と出力抑制", loc="left")
    ax1.legend(loc="upper right", bbox_to_anchor=(1.0, 1.0), ncol=3, fontsize=9)
    LG._style(ax1)
    life = [R[k]["costs"]["total"] / 1e4 for k in KEYS]
    lic = [R[k]["costs"]["ai_license_yen"] / 1e4 for k in KEYS]
    hw = [R[k]["costs"]["ai_hw_yen_year"] / 1e4 for k in KEYS]
    ax2.bar(x, life, 0.6, color=LG.C_ELEC, label="ライフライン（電力・上下水・通信）")
    ax2.bar(x, lic, 0.6, bottom=life, color=LG.C_COMM, label="AI ライセンス")
    ax2.bar(x, hw, 0.6, bottom=[a + b for a, b in zip(life, lic)], color="#6a4ce2", label="AI ハード年割")
    for i, k in enumerate(KEYS):
        top = life[i] + lic[i] + hw[i]
        ax2.text(i, top + 1.0, f"{top:.1f}", ha="center", va="bottom", fontsize=9, color=LG.INK)
        ax2.text(i, top + 5.2, f"(D−計)÷13\n{LS.per13_yen(c['d0'], R[k]['costs']['total']):,.0f} 円/月", ha="center", va="bottom", fontsize=8, color=LG.MUTED)
    ax2.set_xticks(x, [SHORT[k] for k in KEYS])
    ax2.set_ylabel("万円/年")
    ax2.set_ylim(0, max(l + a + b for l, a, b in zip(life, lic, hw)) * 1.42)
    ax2.set_title("年額（ライフライン＋AI 費用）", loc="left")
    ax2.legend(loc="upper left", bbox_to_anchor=(0.0, 1.0), ncol=3, fontsize=8)
    LG._style(ax2)
    fig.suptitle("v6.5 AI 管理モードの比較（買電・出力抑制・年額）", x=0.01, ha="left", fontsize=15)
    fig.text(0.01, -0.02, "【仮定】効果率・AI 費用は仮定（低・中・高の保守的な 3 水準。製品・サービスは未選定）。(D−計)÷13 は AI 費用を含まないライフラインのみ。出典: src/lifeline_sim.py（S・S65・AR・AL・AM・AH）",
             fontsize=8.5, color=LG.MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return fig


# ------------------------------------------------------------------ 文書
def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def _table(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def build_md(c) -> str:
    R, ov, o63, d0 = c["R"], c["outage_v65"], c["outage_v63"], c["d0"]
    S, S65 = R["S"], R["S65"]
    L = []
    a = L.append
    a("# AI による電力管理・停電時の通信継続の撤廃（v6.5）\n")
    a("> `python3 src/lifeline_v65.py --write` で生成（手書きなし）。数字は `docs/lifeline/v65_scenarios.csv`・`v65_levers.csv` と一致。効果率・AI 費用・各単価は【仮定】。"
      "標準 S（v6.3）の値・CSV は変えていない（追加シナリオのみ）。\n")
    a("## 1 依頼と解釈\n")
    a(_table(["#", "原文", "解釈"], [
        [1, "アクセスポイントの配置図をください", "AP 15 台の配置図 2 枚（PNG）。`docs/network_ap_plan_v65.md`・`docs/network/ap_plan_v65_{1F,2F}.png`（図面セット外の案）"],
        [2, "電力の管理をAIに委託することで効率化を考えます", "`lifeline_sim.py` に追加シナリオ「AI 管理モード」（低・中・高の 3 水準とルール運用 AR）を足す。v6.3 標準 S は変えない"],
        [3, "停電時の通信継続をとりやめます", "D′（通信込み 36h）・通信 UPS 2h を**取り下げ**、判定を D（spec 48h）に戻す。停電時はネットワークを切り、防犯構成だけを残す。予備回線（5G/LTE SIM）は標準から外す"]]))
    a("\n## 2 停電時の通信継続の撤廃\n")
    a("### 2.1 判定の表\n")
    a(_table(["ケース", "v6.3", "v6.5"], [
        ["D（spec・最低、通信・警備・サーバー 3.0 を含む）", f"{o63['hours']['D']:.1f}h／要求 48h 適合", f"{ov['hours_D']:.1f}h／要求 {ov['req_h']['D']:g}h 適合（余裕 {ov['margin_h']:+.2f}h）**判定の基準**"],
        ["D′（通信込み、縮退 0.161kW）", f"{o63['hours']['Dp']:.1f}h／要求 36h 適合", f"**取り下げ**（参考表示: {o63['hours']['Dp']:.1f}h）"],
        ["D″（通信を標準のまま）", f"{o63['hours']['Dpp']:.1f}h（未達）", "取り下げ（停電時は切る）"],
        ["防犯構成（3.0 の枠に 2.88）", "—", f"参考 {ov['hours_sec_ref']:.1f}h（{ov['sec_w']:.0f}W ≦ {ov['budget_w']:.0f}W）"],
        ["通信 UPS 2h", f"必要 {ov['ups']['v63_required_wh']:.0f}Wh・推奨 {ov['ups']['v63_recommended_wh']}Wh 級", f"**取り下げ**（{ov['ups']['existing']}）"]]))
    a(f"\n取り下げ項目: {'、'.join(ov['withdrawn'])}。`ups_sizing()` と v6.3 の試験は履歴として残す（参考: v6.3 の値）。\n")
    a("### 2.2 停電時に残す防犯構成\n")
    a(_table(["機器", "W"], [[n, f"{wv:.1f}"] for n, wv in ov["sec_parts"]] + [["**合計**", f"**{ov['sec_w']:.1f}**（{ov['sec_kwh_day']:.2f}kWh/日）"]]))
    a(f"\n`battery.minimum_items` の「通信・警備・サーバー」{ov['budget_kwh']:.1f}kWh/日＝{ov['budget_w']:.0f}W の枠に収まる（{ov['sec_w']:.1f}W ≦ {ov['budget_w']:.0f}W）。判定は spec の D のまま {ov['hours_D']:.2f}h。"
      f"参考: D の 3.0 を防犯構成 {ov['sec_kwh_day']:.2f} に置き換えると {avail_ref(ov):.2f}／(7.5＋{ov['sec_kwh_day']:.2f})×24＝{ov['hours_sec_ref']:.1f}h。\n")
    a("### 2.3 停電時に切る機器\n")
    a(_table(["機器", "W（標準）"], [[n, f"{wv:.1f}"] for n, wv in ov["shed"]] + [["**合計**", f"**{ov['shed_w']:.0f}**"]]))
    a("\n運用: 平常時は特定負荷分電盤 MC-5 の「ネットワーク・警備」回路から給電。停電を検知したら（PCS の自立切替信号）PoE スイッチのポート制御とラックの電源タップ（リレー）で上の機器を切り、"
      "防犯構成だけ OB-1 から給電する。復電で自動復帰。警備会社への通報は警備会社の端末・自前の LTE（`spec wifi.rack` 注記「警備の LTE とは別」）で、宅内の通信継続には依存しない。住人の通信は各自のスマートフォンの回線。\n")
    a("### 2.4 通信 UPS の取り下げ\n")
    a("v6.3 の「必要 307Wh・推奨 500Wh 級（外部バッテリー／LiFePO4 UPS）」は要件撤廃につき**取り下げ**。既存 UPS 1.5kVA（切替時の瞬断用 15 分、spec のまま）は残す。\n")
    a("### 2.5 予備回線（5G/LTE SIM）の判断\n")
    a(f"通信費 {_f(S['costs']['annual']['comm_yen'])} 円/年＝光 1G {LS.PRICES['optical_yen']:,.0f}×12（{_f(LS.PRICES['optical_yen'] * 12)}）＋予備 SIM {LS.PRICES['sim_yen']:,.0f}×12（**{_f(LS.PRICES['sim_yen'] * 12)}**）。"
      "電力側は「5G/LTE ルーター」8W（年 70kWh）。WAN2 の目的は (a) 停電時の通信継続（今回撤廃）、(b) 光回線の断。(b) は警備通報が警備会社の LTE で独立しており、住人はスマートフォンの回線で代替できる。"
      "→ **v6.5 では標準から外す**（ルーターの WAN2 ポートは残し、SIM は後から挿せるオプション）【仮定】。\n")
    a(_table(["", "S（v6.3・SIM あり）", "S65（SIM なし・オプションなし）", "差"], [
        ["通信 円/年", _f(S["costs"]["annual"]["comm_yen"]), _f(S65["costs"]["annual"]["comm_yen"]), f"{S65['costs']['annual']['comm_yen'] - S['costs']['annual']['comm_yen']:+,.0f}"],
        ["需要 kWh/年", _f(S["annual"]["demand"]), _f(S65["annual"]["demand"]), f"{S65['annual']['demand'] - S['annual']['demand']:+,.0f}"],
        ["買電 kWh/年", _f(S["annual"]["grid"]), _f(S65["annual"]["grid"]), f"{S65['annual']['grid'] - S['annual']['grid']:+,.0f}"],
        ["出力抑制 kWh/年", _f(S["annual"]["curtail"]), _f(S65["annual"]["curtail"]), f"{S65['annual']['curtail'] - S['annual']['curtail']:+,.0f}"],
        ["ライフライン計 円/年", _f(S["costs"]["total"]), _f(S65["costs"]["total"]), f"{S65['costs']['total'] - S['costs']['total']:+,.0f}"],
        ["(D−ライフライン)÷13 円/月", _f(LS.per13_yen(d0, S["costs"]["total"])), _f(LS.per13_yen(d0, S65["costs"]["total"])),
         f"{LS.per13_yen(d0, S65['costs']['total']) - LS.per13_yen(d0, S['costs']['total']):+,.0f}"]]))
    a("\nオプション（SIM あり）は v6.3 の S（ライフライン計・(D−ライフライン)÷13 は左列）と同じ。\n")
    a("## 3 AI 管理モード（追加シナリオ）\n")
    a("### 3.1 レバー（すべて【仮定】）\n")
    lv = LS.AI_LEVELS
    a(_table(["レバー", "パラメータ", "低", "中", "高", "モデル化"], [
        ["太陽光余剰への負荷シフト（食洗機・端末の充電）", "shift", lv["low"]["shift"], lv["mid"]["shift"], lv["high"]["shift"], "晴天の代表日だけ、対象家電の kWh の割合を元の時刻から 10〜15 時へ移す（エネルギー保存）。曇天は予報で移さない。給湯わき上げ・洗濯乾燥・清掃ロボは v6.3 で既に昼（追加効果なし）"],
        ["予熱（暖房）の追加シフト", "heat_add", lv["low"]["heat_add"], lv["mid"]["heat_add"], lv["high"]["heat_add"], "晴天日のみ、暖房 kWh の割合を昼へ（既存 `heat_shift` 0.3 に上乗せ）"],
        ["予冷（冷房）", "cool_shift", lv["low"]["cool_shift"], lv["mid"]["cool_shift"], lv["high"]["cool_shift"], "晴天日のみ、冷房 kWh の割合を昼へ"],
        ["空調・加湿の最適制御", "hvac_save・hum_save", f"{lv['low']['hvac_save']:.0%}/{lv['low']['hum_save']:.0%}", f"{lv['mid']['hvac_save']:.0%}/{lv['mid']['hum_save']:.0%}", f"{lv['high']['hvac_save']:.0%}/{lv['high']['hum_save']:.0%}", "暖冷房 kWh×(1−hvac_save)、加湿 kWh×(1−hum_save)（全日）"],
        ["未使用エリアの AP オフ", "ap_level", "R1", "R1〜R3", "R1〜R4", "AP 1 台 12W/0.9 を停止時間帯だけ差し引く。停止 AP·h/日 42／126／166"],
        ["カメラ録画（常時→イベント録画）", "nvr_save_w", f"{lv['low']['nvr_save_w']:g}W", f"{lv['mid']['nvr_save_w']:g}W", f"{lv['high']['nvr_save_w']:g}W", "NVR の W を差し引く。カメラ 8 台は常時稼働（防犯、AI の制御対象外）"],
        ["天気予報に基づく蓄電池の運用", "release_kwh", f"{lv['low']['release_kwh']:g}kWh", f"{lv['mid']['release_kwh']:g}kWh", f"{lv['high']['release_kwh']:g}kWh", "晴天予報の日だけ日常帯に release を足す（停電予約 21kWh の一部を夜間に使い、翌日の PV で戻す）。警報時は従来どおり満充電"],
        ["AI の待機電力", "standby_w", f"{lv['low']['standby_w']:g}W", f"{lv['mid']['standby_w']:g}W", f"{lv['high']['standby_w']:g}W", "常時加算（ルール運用 AR は 0）"]]))
    a("\nルール運用 AR は AI なし（AP の PoE スケジュール R1〜R3・NVR のイベント録画 3W だけ）。\n")
    a("AP 停止規則:\n")
    a(_table(["規則", "対象 AP", "停止する時間帯", "最小水準", "説明"], [[n, "・".join(i[2:] for i in ids), AP._fmt_hours(w), {1: "低", 2: "中", 3: "高"}[lm], d] for n, ids, w, lm, d in LS.AI_AP_RULES]))
    a(f"\n来客日は R2 から {'・'.join(i[2:] for i in LS.AI_GUEST_KEEP)}（居室 B・C）を外す。主寝室 AP1-6・居室A AP2-3・シアター AP2-5 は停止しない。\n")
    cst = LS.AI_COST
    a(f"AI の費用【仮定】: ライセンス（天気予報 API・最適化サービス）{cst['license_yen_month']:,.0f} 円/月＝{cst['license_yen_month'] * 12:,.0f} 円/年、ハード（エッジ AI コントローラ・追加 CT・センサー・スマートリレー）"
      f"{cst['hw_yen']:,.0f} 円÷{cst['hw_life_y']} 年＝{cst['hw_yen'] / cst['hw_life_y']:,.0f} 円/年。\n")
    a("### 3.2 結果\n")
    rows = []
    for k in KEYS:
        r = R[k]
        cs = r["costs"]
        cv = r["annual"]["curtail"]
        rows.append([f"{k}（{LS.SCENARIOS[k]['label'] if k in LS.SCENARIOS else LS.V65_SCENARIOS[k]['label']}）", _f(r["annual"]["demand"]), _f(r["annual"]["grid"]),
                     f"{_f(cv)}（{cv - S['annual']['curtail']:+,.0f}）", _f(r["items"]["network"]), _f(cs["total"]), _f(cs["ai_license_yen"]), _f(cs["ai_hw_yen_year"]),
                     "—" if k == "S" else f"{net_vs_s65(c, k):+,.0f}", _f(LS.per13_yen(d0, cs["total"])), _f(per13_with_ai(c, k))])
    a(_table(["ID", "需要 kWh", "買電 kWh", "出力抑制 kWh（S 比）", "ネットワーク kWh", "ライフライン計 円", "AI ライセンス 円/年", "ハード年割 円/年", "正味（S65 比）円/年", "(D−計)÷13 円/月", "(D−計−ライセンス)÷13 円/月"], rows))
    a("\n正味＝(買電の差×35)＋ライセンス＋ハード年割（負が得）。(D−計)÷13＝(D 360 万円/年 − ライフライン年額)÷13。ハード年割は初期費用のため ÷13 に入れず、正味に入れる。\n")
    a("### 3.3 レバー分解（中水準、S65 に 1 レバーずつ）\n")
    a(_table(["レバー", "パラメータ", "買電 kWh/年", "出力抑制 kWh/年", "需要 kWh/年"], [[lv_["lever"], "・".join(lv_["params"]), f"{lv_['d_grid']:+,.0f}", f"{lv_['d_curtail']:+,.0f}", f"{lv_['d_demand']:+,.0f}"] for lv_ in c["levers"]]))
    a(f"\n出力抑制は S の {_f(S['annual']['curtail'])}kWh に対し、AR {R['AR']['annual']['curtail'] - S['annual']['curtail']:+,.0f}・AL {R['AL']['annual']['curtail'] - S['annual']['curtail']:+,.0f}・"
      f"AM {R['AM']['annual']['curtail'] - S['annual']['curtail']:+,.0f}・AH {R['AH']['annual']['curtail'] - S['annual']['curtail']:+,.0f}kWh。\n")
    a("### 3.4 図\n")
    a("![AI 管理モードの比較](lifeline/graphs/v65_ai_compare.png)\n")
    a("## 4 Wi-Fi の確認（AP を止めた状態）\n")
    a("AP 停止規則どおりに AP を止めた状態で、稼働中の AP だけで受信強度を計算した（`ap_plan.wifi_states`）。使用中の上質室は最小 −55dBm 以上、使用中の水回りは最小 −90dBm 以上で判定。一般部の −67dBm 被覆率は表示のみ。\n")
    srows = []
    for s in c["states"]:
        srows.append([s["label"], f"{len(s['stopped'])} 台", len(s["active"]), "、".join(f"{k.split(' ', 1)[1]} {v:.1f}" for k, v in s["premium"]),
                      f"{min(v for _, v in s['quiet_used']):.1f}" + ("" if len(s["quiet_used"]) == len(s["quiet"]) else "（トイレ 2 室）"), f"{s['cover']['1F']:.3f}／{s['cover']['2F']:.3f}",
                      "適合" if s["premium_ok"] and s["quiet_ok"] else "要確認"])
    a(_table(["状態", "停止", "稼働", "使用中の上質室の最小 dBm", "使用中の水回りの最小 dBm", "一般部の被覆（1F／2F）", "判定"], srows))
    a("\n夜・中／高は 1F の浴室・洗面・ランドリーの近くに稼働 AP がなく電波が届かない（0〜6 時は使わない時間帯）ため、水回りの判定は使用中のトイレ 2 室に限る。昼・高の 2F 一般部の被覆は 2F が無人の時間帯の割り切り。詳細は `docs/network_ap_plan_v65.md` の 8 章。\n")
    a("## 5 蓄電池の予報運用と予告なし停電\n")
    a("晴天予報の日だけ、停電予約 21kWh の一部（release）を夜間の負荷に使い、翌日の PV で戻す。気象警報・停電予報では AI の判断によらず満充電（既存 `forecast_full_charge`）。予告なしの停電で予約が下がっていた場合の D の自立時間:\n")
    rh = ov["reserve_h"]
    a(_table(["release", "予告なし停電の D 自立時間（日射ゼロ・低温・初日固定控除後）", "判定"], [[f"{k:g}kWh（{'なし' if k == 0 else '中' if k == 2.1 else '高'}）", f"{v:.1f}h", "—" if k == 0 else "D の設計 48h（満充電・寿命末期・低温）には影響しない"] for k, v in rh.items()]))
    a("\n要確認 Q20: 予告なしの停電で自立が中 25.0h・高 20.7h になることを許容するか。\n")
    a("## 6 信頼性とフェイルセーフ\n")
    a("- 役割の分離: AI は設定値の**提案**だけをゲートウェイのローカル API に送る。上下限は KNX/HEMS 側で固定（室温は `lifestyle.bedroom_setpoint` の ±2℃、湿度 40〜60%RH、蓄電池の下限 SOC＝停電予約 21kWh − release の最大 4.2kWh＝16.8kWh、PCS の逆潮流防止 RPR・受電点マージンは AI の対象外）。")
    a("- 優先順位は `spec smart.safety` のまま（強風・凍結・火災・停電時の自動制御と手元スイッチ ＞ bot・AI）。防犯（VLAN 30、カメラ・NVR・門のインターホン）・管理 VLAN 99・ラック機器は AI の制御対象外。主寝室 AP1-6・居室A AP2-3 は停止しない。")
    a("- ウォッチドッグ（フェイルセーフ）: AI の心拍が 15 分途絶、予報 API の失敗、ゲートウェイの再起動、手元スイッチの操作 → その系統は**標準運転（S65＝v6.3 の時刻表どおり）に戻る**（`lifeline_sim.ai_failsafe`）。停止した AP は在室センサー・手元操作・端末の接続要求で PoE を戻す（起動 約 2〜3 分。その間は近くの AP／携帯回線）。")
    a(f"- 蓄電池: 気象警報・停電予報では AI の判断によらず満充電。予告なしの停電で予約が下がっていた場合の D 自立時間は {rh[2.1]:.1f}h（中）・{rh[4.2]:.1f}h（高）。D の設計 48h には影響しない。")
    a("- 誤制御の例と影響: 予報外れ（晴→曇）で食洗機を昼に回す → 買電が少し増えるだけ。予冷・予熱の過剰 → 設定の上下限で止まる。AP の誤停止 → 在室検知で復帰。\n")
    a("## 7 結論と推奨\n")
    am, ar, al, ah = R["AM"], R["AR"], R["AL"], R["AH"]
    a(f"- v6.3 で給湯・洗濯・清掃ロボが既に昼に寄せてあるため、負荷シフトの余地は小さい（中で買電 {c['levers'][0]['d_grid']:+,.0f}kWh）。出力抑制の減少は主に蓄電池の予報運用（中で {c['levers'][4]['d_curtail']:+,.0f}kWh）。")
    a(f"- 買電の削減の過半は AP の PoE スケジュールと NVR で、AI なしのルール運用（AR）でも得られる（AR の正味 {net_vs_s65(c, 'AR'):+,.0f} 円/年）。")
    a(f"- AI の追加分（空調の最適制御・予報運用）は、低水準では費用に届かず（AL の正味 {net_vs_s65(c, 'AL'):+,.0f} 円/年）、中で S65 比 {net_vs_s65(c, 'AM'):+,.0f} 円/年（AR 比では {net_vs_s65(c, 'AM') - net_vs_s65(c, 'AR'):+,.0f}）、"
      f"高で {net_vs_s65(c, 'AH'):+,.0f} 円/年（AR 比 {net_vs_s65(c, 'AH') - net_vs_s65(c, 'AR'):+,.0f}）。")
    a(f"- (D−ライフライン)÷13 は S {_f(LS.per13_yen(d0, S['costs']['total']))}→S65 {_f(LS.per13_yen(d0, S65['costs']['total']))}→AR {_f(LS.per13_yen(d0, ar['costs']['total']))}→AM {_f(LS.per13_yen(d0, am['costs']['total']))}→AH {_f(LS.per13_yen(d0, ah['costs']['total']))} 円/月（AI のライセンスを引くと AM {_f(per13_with_ai(c, 'AM'))}・AH {_f(per13_with_ai(c, 'AH'))}）。")
    a("- **推奨: AR（ルール運用）を v6.5 の標準運用とし、AI は中水準以上の効果を実測（1 年、HEMS の計測）で確認してから契約する。** この推奨は効果率・費用の仮定に依存する。\n")
    a("## 8 `spec.yaml`・図面への反映候補（未反映）\n")
    a("反映は別途の指示で行う。一覧はブリーフ 72.7（`battery.minimum_items` の名称・`lifeline.power.essential_loads`・`wifi.rack`・`lifeline.comm.onu`・`wifi.rack.poe_loads` の旧表記・`smart.ai`・図面セットへの E-08/E-09 の追加）。\n")
    a("## 9 前提と限界\n")
    a("- AI の効果率（shift・heat_add・cool_shift・hvac_save・hum_save・nvr_save・release）と費用（ライセンス 1,100 円/月、ハード 25 万円・10 年、待機 10W）はすべて仮定。保守側の 3 水準で感度を示すだけで、製品・サービスは未選定。")
    a("- 天気予報は晴天日・曇天日を正しく当てると仮定（代表日モデル。予報外れの損失は含まない＝高水準ほど楽観側）。")
    a("- 時間別料金なし（単価 35 円一律）のため、夜間充電による裁定は効果ゼロ。売電なし（逆潮流なし）のため、効果は買電の減少と出力抑制の減少だけ。")
    a("- 蓄電池の予報運用は代表日の定常 SOC モデルで近似（前夜の放電を当日の帯に含めて扱う）。")
    a("- AP の停止は 12W/台（PoE 損失込み 13.3W）を全減と仮定（PoE スイッチ本体の待機は変えない）。来客日は B・C を戻す。")
    a("- カバー半径は自由空間の目安（家具・人体・ガラスの損失なし）。RC 25dB は ±5dB の誤差（竣工時実測）。")
    a("- 予備回線を外す判断は、警備通報が警備会社の独立回線であること、光断時の在宅業務がない世帯（大人 2 名は仕事なし）を前提とする。\n")
    a("### 検算\n")
    avail = ov["avail_kwh"]
    a(f"- D: 42×0.9×0.8×0.95×0.95＝{42 * 0.9 * 0.8 * 0.95 * 0.95:.2f}、−6.1＝{avail:.2f}kWh、÷10.5×24＝{avail / 10.5 * 24:.2f}h（要求 48h、{avail / 10.5 * 24 - 48:+.2f}h）。")
    a(f"- 防犯構成: " + "＋".join(f"{wv:.1f}" for _, wv in ov["sec_parts"]) + f"＝{ov['sec_w']:.1f}W → {ov['sec_kwh_day']:.2f}kWh/日 ≦ 3.0。")
    a(f"- SIM: 1,100×12＝13,200、通信 {_f(S['costs']['annual']['comm_yen'])}→{_f(S65['costs']['annual']['comm_yen'])}。S65 の (D−計)÷13＝(3,600,000−{_f(S65['costs']['total'])})/13≈{_f(LS.per13_yen(d0, S65['costs']['total']))}。")
    a(f"- AI 費用: 1,100×12＝13,200、250,000÷10＝25,000。AM の正味≈({R['AM']['annual']['grid'] - S65['annual']['grid']:+,.0f}×35)＋38,200＝{net_vs_s65(c, 'AM'):+,.0f} 円/年。")
    a("- AP 停止: R1 7×6＝42、R2 3×24＝72、R3 2×6＝12、R4 10＋12＋18＝40 → 42／126／166 AP·h/日。中で 126×12/0.9×365/1000＝613kWh/年。")
    a("- r55: EIRP 6 で d＝10^((6＋55＋27.55−74.81)/20)＝4.87m、r＝√(4.87²−1.6²)＝4.60m。")
    return "\n".join(L) + "\n"


def avail_ref(ov) -> float:
    return ov["avail_kwh"]


def write_outputs(root=None, c=None) -> list:
    """入力は常にリポジトリの spec。root は出力先だけ。"""
    root = Path(root) if root else ROOT
    c = c or compute()
    d = root / "docs" / "lifeline"
    g = d / "graphs"
    g.mkdir(parents=True, exist_ok=True)
    _write_csv(d / "v65_scenarios.csv", SCEN_COLS, scenario_rows(c))
    _write_csv(d / "v65_levers.csv", LEVER_COLS, lever_rows(c))
    fig = make_figure(c)
    png = g / "v65_ai_compare.png"
    fig.savefig(png, dpi=200, facecolor="white", bbox_inches="tight", pad_inches=0.15, metadata={"Software": None})
    import matplotlib.pyplot as plt
    plt.close(fig)
    md = root / "docs" / "lifeline_v65_ai_power.md"
    md.write_text(build_md(c), encoding="utf-8", newline="\n")
    return [d / "v65_scenarios.csv", d / "v65_levers.csv", png, md]


def summary(c) -> str:
    R = c["R"]
    lines = []
    for k in KEYS:
        a_, cs = R[k]["annual"], R[k]["costs"]
        lines.append(f"{k:<4} 需要 {a_['demand']:,.0f}  買電 {a_['grid']:,.0f}  抑制 {a_['curtail']:,.0f}  計 {cs['total']:,.0f}  (D−計)÷13 {LS.per13_yen(c['d0'], cs['total']):,.0f}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="docs/lifeline/v65_*.csv・graphs/v65_ai_compare.png・docs/lifeline_v65_ai_power.md を生成")
    args = ap.parse_args(argv)
    c = compute()
    if args.write:
        for p in write_outputs(ROOT, c):
            print("wrote", p.relative_to(ROOT))
    else:
        print(summary(c))


if __name__ == "__main__":
    main()
