#!/usr/bin/env python3
"""v6.6 ルール運用（AR）を標準とした新しい標準 S66・図書室と未割当（2F 南西）の統合・AP 14 台の集計・文書・グラフ。

lifeline_sim の追加シナリオ（P66・S66・AL66・AM66・AH66）・outage_v65・ap_plan.wifi_states を読んで表にまとめる。乱数なし・決定的。
v6.3 の標準 S と v6.5 の S65 は凍結文脈（src/history_v65.py＝間取り v6.1・AP 15 台）の値で、履歴として並べるだけ。

  python3 src/lifeline_v66.py            # 要約を表示
  python3 src/lifeline_v66.py --write    # docs/lifeline/v66_*.csv・docs/lifeline/graphs/v66_*.png・docs/lifeline_v66_rule_standard.md を生成
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ap_plan as AP  # noqa: E402
import history_v65 as H65  # noqa: E402
import history_v66 as H66  # noqa: E402
import lifeline_sim as LS  # noqa: E402

KEYS = ("P66", "S66", "AL66", "AM66", "AH66")
AI_KEYS = ("AL66", "AM66", "AH66")
COMPARE_COLS = ["scenario", "label", "house", "demand_kwh", "grid_kwh", "curtail_kwh", "light_kwh", "network_kwh", "total_yen", "ai_license_yen", "ai_hw_yen_year",
                "net_vs_s66_yen", "per13_yen"]
HOUSE_V65 = "v6.1 間取り・AP 15 台（凍結）"
HOUSE_V66 = "v6.6 統合・AP 14 台"


def compute() -> dict:
    ctx = H66.context()                     # v6.6（凍結。v6.8 以降の間取り変更の影響を受けない）
    ctx65 = H65.context()                   # v6.5（凍結）
    R = {k: LS.simulate(k, ctx) for k in KEYS}
    R65 = {k: LS.simulate(k, ctx65) for k in ("S", "S65")}
    return dict(ctx=ctx, ctx65=ctx65, R=R, R65=R65, outage=LS.outage_v65(ctx), states=AP.wifi_states(ctx["h"]), d0=LS._existing_d0())


def net_vs_s66(c, k) -> float:
    R = c["R"]
    cs = R[k]["costs"]
    return (R[k]["annual"]["grid"] - R["S66"]["annual"]["grid"]) * LS.PRICES["kwh_yen"] + cs["ai_license_yen"] + cs["ai_hw_yen_year"]


def _r(x, nd=1):
    return round(float(x), nd)


def scenario_rows(c) -> list:
    R, d0 = c["R"], c["d0"]
    base = R["S66"]["costs"]["total"]
    out = []
    for k in ("S66", "P66", "AL66", "AM66", "AH66"):         # 先頭が標準（lifeline_graphs が標準の行を引く）
        r = R[k]
        cs, a = r["costs"], r["annual"]
        out.append(dict(scenario=k, demand_kwh=_r(a["demand"], 1), grid_kwh=_r(a["grid"], 1), curtail_kwh=_r(a["curtail"], 1), water_m3=_r(a["water_m3"], 2),
                        elec_yen=_r(cs["annual"]["elec_yen"], 0), water_sewer_yen=_r(cs["annual"]["water_yen"] + cs["annual"]["sewer_yen"], 0),
                        comm_yen=_r(cs["annual"]["comm_yen"], 0), total_yen=_r(cs["total"], 0), delta_total_yen=_r(cs["total"] - base, 0),
                        per13_yen=_r(LS.per13_yen(d0, cs["total"]), 0)))
    return out


def compare_rows(c) -> list:
    R, R65, d0 = c["R"], c["R65"], c["d0"]
    out = []
    for k, r, house, label in [("S", R65["S"], HOUSE_V65, LS.SCENARIOS["S"]["label"] + "（v6.3）"), ("S65", R65["S65"], HOUSE_V65, LS.V65_SCENARIOS["S65"]["label"])] + \
                              [(k, R[k], HOUSE_V66, LS.V66_SCENARIOS[k]["label"]) for k in KEYS]:
        a, cs = r["annual"], r["costs"]
        out.append(dict(scenario=k, label=label, house=house, demand_kwh=_r(a["demand"]), grid_kwh=_r(a["grid"]), curtail_kwh=_r(a["curtail"]), light_kwh=_r(r["items"]["light"]),
                        network_kwh=_r(r["items"]["network"]), total_yen=_r(cs["total"], 1), ai_license_yen=int(round(cs["ai_license_yen"])),
                        ai_hw_yen_year=int(round(cs["ai_hw_yen_year"])), net_vs_s66_yen=(int(round(net_vs_s66(c, k))) if k in R else ""),
                        per13_yen=int(round(LS.per13_yen(d0, cs["total"])))))
    return out


def _write_csv(path: Path, cols, rows):
    LS.write_csv(path, cols, rows)


def _f(x, nd=0):
    return f"{x:,.{nd}f}"


def _table(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    return "\n".join(out)


def _room_facts(c) -> dict:
    """部屋統合の要点（House から算出）。"""
    import furniture as FN
    import house_legal as HL
    import lighting as LT
    import performance as PF
    from house import House
    h = c["ctx"]["h"]
    h61 = House(ROOT, layout="v6.1")
    lib = next(r for r in h.rooms if r.floor == "2F" and r.name == "図書室")
    l61 = next(r for r in h61.rooms if r.floor == "2F" and r.name == "図書室")
    sp61 = next(r for r in h61.rooms if r.floor == "2F" and r.name.startswith("未割当"))
    se, se61 = PF.seismic(h), PF.seismic(h61)
    ecc = {f"{f[0]}{n[0]}": v["ecc"] for (f, n), v in se["stories"].items()}
    ecc61 = {f"{f[0]}{n[0]}": v["ecc"] for (f, n), v in se61["stories"].items()}
    its = FN.items(h)
    ill = next(r for r in LT.illuminance_table(h, its) if r["floor"] == "2F" and r["room"] == "図書室")
    return dict(lib=lib, l61=l61, sp61=sp61, ecc=ecc, ecc61=ecc61, load=HL.library_load(h), ill=ill, sp=h.surplus_report(), summary=HL.summary(h), aw12=h.spec["wifi"]["aps"])


def build_md(c) -> str:
    R, R65, d0, ov = c["R"], c["R65"], c["d0"], c["outage"]
    S66, P66, S65, S = R["S66"], R["P66"], R65["S65"], R65["S"]
    f = _room_facts(c)
    h = c["ctx"]["h"]
    aps = h.spec["wifi"]["aps"]
    n_ap, n1 = len(aps), sum(1 for a in aps if a["floor"] == "1F")
    n2 = n_ap - n1
    ap21 = next(a for a in aps if a["id"] == "AP2-1")
    lib, load = f["lib"], f["load"]
    TM = h.spec["rooms_v50"]["tatami_m2"]
    per = lambda r: LS.per13_yen(d0, r["costs"]["total"])
    figs = LG_figs()
    L = []
    a = L.append
    a("# 図書室の統合・AP の統合・ルール運用（AR）を標準に（v6.6）\n")
    a("> `python3 src/lifeline_v66.py --write` で生成（手書きなし）。数字は `docs/lifeline/v66_*.csv` と一致。単価・効果率・書架の荷重は【仮定】。"
      "v6.3 の標準 S・v6.5 の S65／AR／AL／AM／AH は履歴（v6.5 の間取り・AP 15 台）として値を変えていない。\n")
    a("## 1 依頼と解釈\n")
    a(_table(["#", "原文", "解釈"], [
        [1, "図書室と隣接している未割り当ての部屋を、図書室として統合", f"2F 図書室（{f['l61'].area:.2f}m²）と東に接する唯一の未割当室「未割当（2F 南西）」（{f['sp61'].area:.2f}m²。多目的予備室・避難窓 AW-12 付き）を 1 室の図書室（x100〜5,300・y100〜3,725＝**{lib.area:.2f}m²・{lib.area / TM:.2f} 畳**）にする。間の壁は LGS 間仕切り D-50（x2,550、扉なし）＝非耐力なので撤去のみ。RC は触らない"],
        [2, "アクセスポイントも同様に統合", f"2F の AP2-1（図書室）と AP2-2（未割当）を 1 台（AP2-1）に統合。AP2-2 は欠番。AP 15 台 → **{n_ap} 台**（1F {n1}・2F {n2}）"],
        [3, "ルール運用を前提とします", "標準運用を AR（ルール運用。AI なし・PoE スケジュール R1〜R3・NVR イベント録画）に切替え、新しい標準 **S66** を追加する。AI 管理（低・中・高）は「参考（将来オプション）」"]]))
    a("\n## 2 部屋統合の要点\n")
    sp = f["sp"]
    a(_table(["項目", "v6.5", "v6.6"], [
        ["図書室の面積", f"{f['l61'].area:.2f}m²（{f['l61'].area / TM:.2f} 畳）", f"**{lib.area:.2f}m²（{lib.area / TM:.2f} 畳）**"],
        ["未割当（2F 南西）", f"{f['sp61'].area:.2f}m²", "なし（統合）"],
        ["余剰面積（1F・2F・計）", "0・9.79・9.79m²", f"{sp['1F']['area']:.2f}・{sp['2F']['area']:.2f}・{sp['計']['area']:.2f}m²"],
        ["延床・建築面積・建蔽率・容積率", "312.42m²・170.57m²・37.04%・67.84%",
         f"{f['summary']['total']:.2f}m²・{f['summary']['building_area']:.2f}m²・{f['summary']['coverage'] * 100:.2f}%・{f['summary']['far'] * 100:.2f}%（不変）"]]))
    a("\n- 構造: 撤去するのは LGS D-50（`RC_LINES` に含まれない非耐力壁）だけ。壁量・剛心・重心は変わらない。偏心率 "
      + "・".join(f"{k} {v:.4f}" for k, v in f["ecc"].items()) + "（v6.5 と差 "
      + f"{max(abs(f['ecc'][k] - f['ecc61'][k]) for k in f['ecc']):.1e}）。")
    a(f"- 床荷重: 図書室は住宅の居室（床 1,800・架構 1,300・地震 600N/m²）として扱う。書架 {load['n']} 台（計 {load['total_m']:.2f}m）・{load['levels']} 段・本 {LS_lib('book')}kg/m·段【仮定】で "
      f"本 {_f(load['books_kg'])}kg・書架 {_f(load['case_kg'])}kg → 室平均 {_f(load['avg_n_m2'])}N/m²（≦1,800）、最大の線荷重 {load['line_kn_m']:.1f}kN/m（RC 壁沿い）。"
      f"WS 区画の必要厚 設計用 2,900N/m² で {load['t_req_2900']:.0f}mm（≦t{load['slab_t']}）。本の荷重を 1F 層の重心に足した 1F X 偏心率 {load['ecc_1fx']:.4f}（≦0.13）。")
    a(f"- 避難窓: AW-12（u3,350〜4,550、有効 W1,000×H1,100、内開き内倒し）を図書室の避難用開閉窓として維持（避難はしご格納・補助錠。窓前 W1,200×奥行 1,000 に家具なし）。y3,775 の LGS の扉 2 か所は両方残す。")
    a(f"- 照明: 東西 2 列のライン照明（各 3,600・2,500lm/m）で E ≈ {f['ill']['E']:.0f}lx（目標 {f['ill']['target']:.0f}lx 以上。ダウンライト {f['ill']['dl']} 台）。書架 LB-S1 は X2 の RC 面へ移設（居室A 側の遮音を補う）。")
    a(f"- 空調・換気: 全館空調・全熱交換。ダクト・給気口は統合前の 2 室分を残す。熱負荷は外皮で決まり、暖房・冷房・加湿は不変。\n")
    a("## 3 AP の統合\n")
    a(f"AP2-1 は図書室の中心 ({ap21['xy'][0]:,}, {ap21['xy'][1]:,})・EIRP {ap21['eirp']}dBm（旧 (1,250, 1,750)・18dBm）。AP2-2（旧 (3,250, 2,250)・20dBm）は欠番（番号は詰めない）。"
      f"AP {n_ap} 台（1F {n1}・2F {n2}）。配置図は `docs/network_ap_plan_v66.md`。\n")
    a("### 3.1 AP 停止規則（v6.6）\n")
    a(_table(["規則", "対象 AP", "停止", "最小水準", "説明"], [[n, "・".join(i[2:] for i in ids), AP._fmt_hours(w), {1: "低", 2: "中", 3: "高"}[lm], d] for n, ids, w, lm, d in LS.AI_AP_RULES_V66]))
    unit = 12 / LS.POE_EFF / 1000
    ap_h = {lv: LS.ai_ap_off_kw(lv, rules=LS.AI_AP_RULES_V66).sum() * LS.STEP / unit for lv in (1, 2, 3)}
    ap_h65 = {lv: LS.ai_ap_off_kw(lv).sum() * LS.STEP / unit for lv in (1, 2, 3)}
    guest = LS.ai_ap_off_kw(2, guests=True, rules=LS.AI_AP_RULES_V66).sum() * LS.STEP / unit
    a(f"\n停止 AP·h/日: 低 **{ap_h[1]:.0f}**・中（ルール運用）**{ap_h[2]:.0f}**・高 **{ap_h[3]:.0f}**（来客日の中は {guest:.0f}）。v6.5 は {ap_h65[1]:.0f}／{ap_h65[2]:.0f}／{ap_h65[3]:.0f}。\n")
    a("### 3.2 Wi-Fi の状態（AP を止めた状態）\n")
    srows = []
    for s in c["states"]:
        srows.append([s["label"], len(s["stopped"]), len(s["active"]), "、".join(f"{k.split(' ', 1)[1]} {v:.1f}" for k, v in s["premium"]),
                      f"{min(v for _, v in s['quiet_used']):.1f}" + ("" if len(s["quiet_used"]) == len(s["quiet"]) else "（トイレ 2 室）"),
                      f"{s['cover']['1F']:.3f}／{s['cover']['2F']:.3f}", "適合" if s["premium_ok"] and s["quiet_ok"] else "要確認"])
    a(_table(["状態", "停止", "稼働", "使用中の上質室の最小 dBm", "使用中の水回りの最小 dBm", "一般部の被覆（1F／2F）", "判定"], srows))
    a("")
    a("## 4 新しい標準 S66（ルール運用）\n")
    rows = [["S65（v6.5・凍結）", _f(S65["annual"]["demand"], 1), _f(S65["annual"]["grid"], 1), "—", _f(S65["annual"]["curtail"], 1), _f(S65["items"]["light"], 1),
             _f(S65["items"]["network"], 1), "—", _f(S65["costs"]["annual"]["comm_yen"]), _f(S65["costs"]["total"], 1), _f(per(S65))]]
    for k in KEYS:
        r = R[k]
        nm = {"S66": "**S66（新標準）**"}.get(k, k + ("（参考）" if k != "P66" else "（v6.6・常時稼働）"))
        rows.append([nm, _f(r["annual"]["demand"], 1), _f(r["annual"]["grid"], 1), _f(r["annual"]["self"], 1), _f(r["annual"]["curtail"], 1), _f(r["items"]["light"], 1),
                     _f(r["items"]["network"], 1), _f(r["costs"]["annual"]["elec_yen"], 1), _f(r["costs"]["annual"]["comm_yen"]), _f(r["costs"]["total"], 1), _f(per(r))])
    a(_table(["ID", "需要 kWh", "買電 kWh", "自家消費 kWh", "出力抑制 kWh", "照明 kWh", "ネットワーク kWh", "電力 円", "通信 円", "ライフライン計 円/年", "(D−計)÷13 円/月"], rows))
    a(f"\n(D−ライフライン)÷13＝(D {d0:g} 万円/年 − ライフライン年額)÷13（12 か月＋1 か月のバッファ）。S66 は **{_f(S66['costs']['total'], 1)} 円/年・{_f(per(S66))} 円/月**。"
      f"v6.3 の標準 S（凍結）は {_f(S['costs']['total'], 1)} 円/年・{_f(per(S))} 円/月。\n")
    dl_p = P66["costs"]["total"] - S65["costs"]["total"]
    dl_s = S66["costs"]["total"] - P66["costs"]["total"]
    n_s65, n_p66, n_s66 = S65["items"]["network"], P66["items"]["network"], S66["items"]["network"]
    rule_kwh = ap_h[2] * 12 / LS.POE_EFF * 365 / 1000
    nvr_kwh = LS.AI_LEVELS["rule"]["nvr_save_w"] * 8.76
    a("### 4.1 分解（S65@v6.5 → S66）\n")
    a(_table(["段", "変化 円/年", "kWh の内訳"], [
        ["S65@v6.5 → P66（間取り統合・AP 1 台減）", f"{dl_p:+,.0f}", f"ネットワーク {n_p66 - n_s65:+,.1f}kWh（AP 1 台 {LS.NETWORK['standard']['ap_w'] / LS.POE_EFF * 8.76:.1f}kWh）・照明 {P66['items']['light'] - S65['items']['light']:+,.1f}kWh（図書室）・需要計 {P66['annual']['demand'] - S65['annual']['demand']:+,.1f}kWh"],
        ["P66 → S66（ルール運用 AR）", f"{dl_s:+,.0f}", f"AP の PoE スケジュール {-rule_kwh:,.1f}kWh・NVR イベント録画 {-nvr_kwh:,.1f}kWh（ネットワーク {n_s66 - n_p66:+,.1f}kWh）"],
        ["計（S65 → S66）", f"{S66['costs']['total'] - S65['costs']['total']:+,.0f}", f"(D−計)÷13 {per(S65):,.0f} → {per(S66):,.0f}（{per(S66) - per(S65):+,.0f} 円/月）"]]))
    a("\n### 4.2 ネットワーク kWh の検算\n")
    w_std = LS.network_kw("standard_nolte", c["ctx"]) * 1000
    a(f"- 標準（SIM なし・AP {n_ap} 台）{w_std:.2f}W × 8,760h ＝ {w_std * 8.76:,.1f}kWh（P66 {n_p66:,.1f}）。")
    a(f"- S66 ＝ {w_std * 8.76:,.1f} − {ap_h[2]:.0f}（AP·h/日）×12/0.9×365/1000（{rule_kwh:,.1f}）− {LS.AI_LEVELS['rule']['nvr_save_w']:g}W×8.76（{nvr_kwh:,.1f}）＝ {w_std * 8.76 - rule_kwh - nvr_kwh:,.1f}（S66 {n_s66:,.1f}）。\n")
    a("## 5 AI 管理は参考（将来オプション）\n")
    a("標準はルール運用 AR（AI なし）。AI 管理（低・中・高）は将来オプション（AI を契約する場合）。正味＝(買電の差×35)＋ライセンス＋ハード年割（S66 比。負が得）:\n")
    cst = LS.AI_COST
    arows = []
    for k in AI_KEYS:
        r = R[k]
        arows.append([k, _f(r["annual"]["grid"], 1), f"{r['annual']['grid'] - S66['annual']['grid']:+,.1f}", _f(r["costs"]["ai_license_yen"]), _f(r["costs"]["ai_hw_yen_year"]),
                      f"**{net_vs_s66(c, k):+,.0f}**", _f(per(r)), "得にならない" if net_vs_s66(c, k) > 0 else "得"])
    a(_table(["ID", "買電 kWh", "S66 比 kWh", "ライセンス 円/年", "ハード年割 円/年", "正味（S66 比）円/年", "(D−計)÷13 円/月", "判定"], arows))
    a(f"\nルール運用を標準にすると、AI はどの水準も得にならない（効果率・費用の仮定どおりなら。ライセンス {cst['license_yen_month']:,.0f} 円/月・ハード {cst['hw_yen']:,.0f} 円÷{cst['hw_life_y']} 年は【仮定】）。"
      "**Q17 の書き換え**: AI オプションの効果の実測（標準は AR。1 年の HEMS 実測で効果が仮定を上回るときに再検討）。")
    a("AI 停止（フェイルセーフ）時の戻り先は S66（ルール運用）＝`lifeline_sim.ai_failsafe_v66`。\n")
    a("## 6 停電\n")
    a(f"判定 D（spec 48h）は **{ov['hours_D']:.2f}h**（要求 {ov['req_h']['D']:g}h、余裕 {ov['margin_h']:+.2f}h。`battery.minimum_items` の値で決まるため v6.5 と同じ）。"
      f"停電時に切る機器は AP {n_ap} 台を含め計 **{ov['shed_w']:.1f}W**（v6.5: AP 15 台で 275W）。防犯構成 {ov['sec_w']:.1f}W・参考 {ov['hours_sec_ref']:.1f}h は不変。"
      f"予告なし停電の D 自立（release 0／2.1／4.2kWh）{ov['reserve_h'][0.0]:.1f}／{ov['reserve_h'][2.1]:.1f}／{ov['reserve_h'][4.2]:.1f}h は AI オプションを契約した場合だけの話（S66 は release 0）。\n")
    a(_table(["機器", "W（標準）"], [[n, f"{wv:.1f}"] for n, wv in ov["shed"]] + [["**合計**", f"**{ov['shed_w']:.1f}**"]]))
    a("\n## 7 グラフ（v66）\n")
    for i, (fn, t) in enumerate(zip(figs, ["使用用途別の年間費用", "月別の電力需要", "月別のライフライン費用", "用途別の上水量", "生活費 D0 の内訳と (D−ライフライン)÷13", "資産計画への位置づけ（30〜50 年）"]), 1):
        a(f"![図{i} {t}](lifeline/graphs/{fn})\n")
    a("## 8 前提と限界・要確認\n")
    a("- 単価 35 円/kWh・効果率・AI 費用・書架の荷重（本 40kg/m·段×9 段・書架 40kg/m）はすべて【仮定】。時間別料金なし・売電なし。")
    a("- 3D・CG・IFC は環境の制約で再生成していない（`dist/render/render_log.json` に stale_since v6.6 を記録。ブリーフ 73 章）。")
    a("- 要確認: Q17（AI オプションの実測）・Q18（AP 停止の運用）・Q21（図書室の書架の量と AW-12 の補助錠）。\n")
    a("### 検算\n")
    a(f"- 面積: 5.20×3.625＝{5.2 * 3.625:.2f}m²。{f['l61'].area:.2f}＋{f['sp61'].area:.4f}＋0.1×3.625（撤去 LGS）＝{f['l61'].area + f['sp61'].area + 0.3625:.2f}。{lib.area:.2f}/1.62＝{lib.area / TM:.2f} 畳。")
    a(f"- 床荷重: 本 {load['total_m']:.3f}m×{load['levels']}段×40＝{load['books_kg']:,.0f}kg、書架 {load['total_m']:.3f}×40＝{load['case_kg']:,.0f}kg、({load['books_kg'] + load['case_kg']:,.0f}×9.8)/{lib.area:.2f}＝{load['avg_n_m2']:,.0f}N/m²。")
    a(f"- AP: 標準 {n_ap} 台の AP·h は上記。S66 (D−計)÷13＝({d0 * 1e4:,.0f}−{S66['costs']['total']:,.0f})/13＝{(d0 * 1e4 - S66['costs']['total']) / 13:,.1f} → {per(S66):,.0f}。")
    a("- 正味（S66 比）: " + "・".join(f"{k} ({R[k]['annual']['grid']:,.1f}−{S66['annual']['grid']:,.1f})×35＋{R[k]['costs']['ai_license_yen'] + R[k]['costs']['ai_hw_yen_year']:,.0f}＝{net_vs_s66(c, k):+,.0f}" for k in AI_KEYS) + "。")
    sh = ov["shed"]
    a("- 停電で切る機器: " + "＋".join(f"{wv:.1f}" for _, wv in sh) + f"＝{ov['shed_w']:.1f}W。")
    return "\n".join(L) + "\n"


def LG_figs() -> list:
    import lifeline_graphs as LG
    return list(LG.TAGS["v66"]["figs"])


def LS_lib(key) -> str:
    import house_legal as HL
    return f"{HL.LIB_BOOK_KG_M:g}" if key == "book" else f"{HL.LIB_CASE_KG_M:g}"


def write_outputs(root=None, c=None) -> list:
    """入力は常にリポジトリの spec（v6.6）と凍結文脈。root は出力先だけ。"""
    root = Path(root) if root else ROOT
    c = c or compute()
    d = root / "docs" / "lifeline"
    d.mkdir(parents=True, exist_ok=True)
    res = c["R"]["S66"]
    out = []
    for key, fn in (("monthly", "v66_monthly.csv"), ("water", "v66_water.csv")):
        _write_csv(d / fn, LS.CSV_FILES[key][1], LS.monthly_rows(res) if key == "monthly" else LS.water_rows(res))
        out.append(d / fn)
    _write_csv(d / "v66_scenarios.csv", LS.CSV_FILES["scenarios"][1], scenario_rows(c))
    out.append(d / "v66_scenarios.csv")
    _write_csv(d / "v66_compare.csv", COMPARE_COLS, compare_rows(c))
    out.append(d / "v66_compare.csv")
    import lifeline_graphs as LG
    out += list(LG.write_outputs(root, tag="v66").values())
    md = root / "docs" / "lifeline_v66_rule_standard.md"
    md.write_text(build_md(c), encoding="utf-8", newline="\n")
    out.append(md)
    return out


def summary(c) -> str:
    lines = []
    for k in KEYS:
        a_, cs = c["R"][k]["annual"], c["R"][k]["costs"]
        lines.append(f"{k:<5} 需要 {a_['demand']:,.1f}  買電 {a_['grid']:,.1f}  抑制 {a_['curtail']:,.1f}  計 {cs['total']:,.1f}  (D−計)÷13 {LS.per13_yen(c['d0'], cs['total']):,.0f}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="docs/lifeline/v66_*.csv・graphs/v66_*.png・docs/lifeline_v66_rule_standard.md を生成")
    args = ap.parse_args(argv)
    c = compute()
    if args.write:
        for p in write_outputs(ROOT, c):
            print("wrote", p.relative_to(ROOT))
    else:
        print(summary(c))


if __name__ == "__main__":
    main()
