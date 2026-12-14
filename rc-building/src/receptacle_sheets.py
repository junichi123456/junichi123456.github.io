"""コンセントの図面 E-08（コンセント配置図 1階）・E-09（同 2階）・E-10（数量表・回路表・負荷の評価）（v7.0）。

各室のコンセントを標準（内線規程 JEAC 8001 資料 3605-10 の推奨個数）の 2.5 倍に。座標は spec.yaml の receptacles（固定値）。
記号に文字は置かない（回路・数量は側板と E-10 の表で示す）。
"""
from __future__ import annotations

import furniture as FU
import receptacles as RC
from furniture_sheets import _plan_base
from house_sheets import frame, room_labels, tp
from sheetlib import T, side_panel


def _sq(sh, c, r, layer="E-RCPT-D"):
    sh.pline([(c[0] - r, c[1] - r), (c[0] + r, c[1] - r), (c[0] + r, c[1] + r), (c[0] - r, c[1] + r)], layer, closed=True)


def _legend_sym(sh, x, y, kind):
    """凡例の記号（用紙座標 x, y）。プランの記号と同じ形。個数の検査に数えられないよう、円は半径 1.0×S、四角は LINE 4 本で描く。"""
    S = sh.S
    c = sh.P(x + 3, y)
    if kind in ("g250", "g1100", "cw"):
        sh.circle(c, 1.0 * S, "E-RCPT")
        if kind == "g1100":
            sh.line((c[0] - 1.0 * S, c[1]), (c[0] + 1.0 * S, c[1]), "E-RCPT")
        if kind == "cw":
            sh.circle(c, 0.4 * S, "E-RCPT")
    else:
        r = 1.0 * S
        a, b, d, e = (c[0] - r, c[1] - r), (c[0] + r, c[1] - r), (c[0] + r, c[1] + r), (c[0] - r, c[1] + r)
        for p, q in ((a, b), (b, d), (d, e), (e, a)):
            sh.line(p, q, "E-RCPT-D")
        if kind == "d200":
            sh.line(a, d, "E-RCPT-D")
        if kind == "dfix":
            sh.line(a, d, "E-RCPT-D")
            sh.line(b, e, "E-RCPT-D")


def plan_sheet(h, floor, number):
    names = {"1F": "コンセント配置図（1階）", "2F": "コンセント配置図（2階）"}
    sh = frame(h, number, names[floor], 100)
    S = sh.S
    t = T(sh, (0, 0), (52, 73))
    _plan_base(h, floor, sh, t)
    room_labels(h, sh, t, floor, hgt=2.0)
    for it in FU.items(h):                                          # 家具の外形（細線）
        if it.floor == floor and it.base != "ceiling":
            sh.pline([t(*p) for p in it.poly().exterior.coords], "A-FURN")
    its = [i for i in RC.items(h) if i["floor"] == floor]
    for i in its:
        x, y = i["xy"]
        if not i.get("mount"):
            _, _, _, (nx, ny), _ = RC._geo(h, i)
            x, y = x - nx * 1.0 * S, y - ny * 1.0 * S              # 辺から室内へ 1.0×S
        c = t(x, y)
        sh.circle(c, 0.8 * S, "E-RCPT")
        if i["z"] == 1100 and not i.get("mount"):
            v = i["side"] in ("W", "E")                              # 壁に平行な直径
            a, b = ((c[0], c[1] - 0.8 * S), (c[0], c[1] + 0.8 * S)) if v else ((c[0] - 0.8 * S, c[1]), (c[0] + 0.8 * S, c[1]))
            sh.line(a, b, "E-RCPT")
        if i.get("mount"):
            sh.circle(c, 0.3 * S, "E-RCPT")
    ded = [d for d in RC.dedicated(h) if d["floor"] == floor]
    for d in ded:
        c = t(*d["xy"])
        _sq(sh, c, 0.8 * S)
        r = 0.8 * S
        if "直結" in d["form"]:
            sh.line((c[0] - r, c[1] - r), (c[0] + r, c[1] + r), "E-RCPT-D")
            sh.line((c[0] - r, c[1] + r), (c[0] + r, c[1] - r), "E-RCPT-D")
        elif "200V" in d["rating"]:
            sh.line((c[0] - r, c[1] - r), (c[0] + r, c[1] + r), "E-RCPT-D")
    sh.north_arrow(sh.P(100, 272), 7, rot=h.facade_az)
    sh.view_title(names[floor], "1:100", (24, 22))
    tt = RC.totals(h)
    n_f = tt["n_1F"] if floor == "1F" else tt["n_2F"]
    sh.text(f"{floor[:-1]}FL = 設計GL+{h.fl[floor]:,}（TP+{tp(h, h.fl[floor]):.2f}）／一般 {len(its)} 個（{2 * len(its)} 口）・専用 {len(ded)} か所／製品未確定・仮定値", (24, 15), 2.4, "A-TEXT", paper=True)
    assert n_f == len(its)
    cy = side_panel(sh, 284, 282, [("h", "凡例")])
    for kind, lab in (("g250", "一般 ダブル（2口）FL+250（器具中心）"), ("g1100", "一般 ダブル（2口）FL+1,100（作業面・カウンター・机上）"),
                      ("cw", "一般 造作面（キッチン背面カウンター FL+1,100・アイランド側板 FL+650）"), ("d100", "専用 100V（1 回路 1 台。□）"),
                      ("d200", "専用 200V（□に斜線）"), ("dfix", "専用 直結（□に×。IH・換気・空調・調湿・浴室換気乾燥機）")):
        _legend_sym(sh, 285, cy - 1, kind)
        sh.text(lab, (293, cy - 1.9), 2.0, "A-TEXT", paper=True)
        cy -= 4.6
    notes = [("h", "計画の考え方"),
             ("t", "標準＝内線規程 JEAC 8001 資料 3605-10（住宅のコンセント施設数・推奨・一般用）の個数。現行設計にはコンセントの定義がなかった。各室の個数＝標準×2.5 の切上げ（20m² 超は表を外挿）。1 個＝埋込ダブル 15A125V（2 口）"),
             ("t", "配置: 家具の起点（ベッドの頭・机・TV・AV ボード・ソファ・ベンチ・カウンター）ごとに 1,000 以内に 2 口以上、有線 LAN 口の隣に電源。扉の軌跡・開口端 150・PS/点検口/スリーブ 300・水栓 450・背の高い家具の裏を避ける"),
             ("t", "水回り・台所は FL+1,100・接地極付・分岐 ELB 15mA。浴室内には置かない。専用（冷蔵庫・IH・食洗機・洗濯機・便座ほか）は別回路で E-10 に一覧"),
             ("t", "RC 壁は打設前に埋込ボックスと CD φ22 を位置決め（後から斫らない）。USB 内蔵・パイロットランプ・スマートコンセントは待機電力のため使わない")]
    yy = side_panel(sh, 284, cy - 2, notes, width=118)
    rows = [["室", "標準", "×2.5", "個数", "回路"]]
    cir = RC.circuits(h)
    for r in RC.std_table(h):
        if r["floor"] != floor:
            continue
        cs = [c["id"][3:] for c in cir if r["room"] in c["rooms"] and c["floor"] == floor]
        rows.append([r["room"], str(r["std"]), f"{2.5 * r['std']:g}", str(r["n"]), "・".join(f"C{floor[0]}-{c}" for c in cs)])
    rows.append(["計", str(sum(r["std"] for r in RC.std_table(h) if r["floor"] == floor)), "", str(n_f), f"{sum(1 for c in cir if c['floor'] == floor)} 回路"])
    sh.table(284, yy - 3, [34, 11, 12, 11, 44], rows, row_h=3.4, h=1.5)
    return sh


def schedule_sheet(h, number):
    c = h.spec["receptacles"]
    sh = frame(h, number, "コンセント数量表・回路表・負荷の評価", 1, label="—")
    sh.text("コンセント数量表・回路表・負荷の評価（v7.0 各室のコンセントを標準の 2.5 倍に — 製品未確定・仮定値）", (12, 280), 3.4, "A-TEXT", paper=True)
    tt = RC.totals(h)
    st = RC.std_table(h)
    cir = RC.circuits(h)
    cab = {r["id"]: r for r in RC.cable(h)}
    its = RC.items(h)
    cost = RC.cost(h)
    ld = RC.load_eval(h)
    sh.text("(1) 数量表（標準＝内線規程 JEAC 8001 資料 3605-10 の一般用。×2.5 は室ごとに切上げ）", (12, 272), 2.4, "A-TEXT", paper=True)
    rows = [["階", "室", "m²", "区分", "標準", "×2.5", "個数", "口数", "FL+250", "FL+1,100", "造作", "回路"]]
    for r in st:
        sel = [i for i in its if i["floor"] == r["floor"] and i["room"] == r["room"]]
        rows.append([r["floor"], r["room"], f"{r['area']:.2f}", r["cls"], str(r["std"]), f"{2.5 * r['std']:g}", str(r["n"]), str(2 * r["n"]),
                     str(sum(1 for i in sel if i["z"] == 250)), str(sum(1 for i in sel if i["z"] == 1100 and not i.get("mount"))), str(sum(1 for i in sel if i.get("mount"))),
                     "・".join(sorted({i["circuit"] for i in sel}))])
    rows.append(["計", f"{len(st)} 室", "", "", str(tt["std"]), "170", str(tt["n"]), str(tt["ports"]),
                 str(sum(1 for i in its if i["z"] == 250)), str(sum(1 for i in its if i["z"] == 1100 and not i.get("mount"))), str(tt["casework"]), f"{tt['circuits']} 回路"])
    y = sh.table(12, 270, [8, 30, 10, 28, 9, 10, 9, 9, 12, 13, 9, 30], rows, row_h=3.1, h=1.4)
    sh.text("(3) 回路表（一般 28 回路。1 回路 8 個以下・20A。幹＝盤→室の天井、室内＝天井→器具→渡り）", (12, y - 4), 2.4, "A-TEXT", paper=True)
    rows = [["回路", "対象室", "個数", "ブレーカ", "幹 m", "室内 m", "計 m", "Vd V"]]
    for k in cir:
        a = cab[k["id"]]
        rows.append([k["id"], "・".join(k["rooms"]), str(len(k["items"])), k["breaker"], f"{a['home_m']:.1f}", f"{a['chain_m']:.1f}", f"{a['total_m']:.1f}", f"{a['vd_v']:.2f}"])
    rows.append(["計", f"{len(cir)} 回路（ELB {tt['wet_circuits']}）", str(tt["n"]), "", f"{tt['home_m']:.1f}", f"{tt['chain_m']:.1f}", f"{tt['cable_m']:.1f}", f"最大 {tt['vd_max']:.2f}"])
    sh.table(12, y - 7, [12, 56, 9, 24, 12, 13, 12, 18], rows, row_h=3.1, h=1.4)
    X = 222
    sh.text("(2) 専用（×2.5 の対象外。1 回路 1 台。FL+ は器具中心）", (X, 272), 2.4, "A-TEXT", paper=True)
    rows = [["ID", "階", "室", "機器", "定格", "形", "FL+", "MC-5"]]
    for d in RC.dedicated(h):
        rows.append([d["id"], d["floor"], d["room"], d["load"], d["rating"], d["form"], f"{d['z']:,}", "○" if d["essential"] else ""])
    y2 = sh.table(X, 270, [12, 6, 20, 56, 14, 28, 9, 8], rows, row_h=3.1, h=1.3)
    notes = [("h", "(4) 分電盤・契約・待機"),
             ("t", f"主分電盤 MC-4（2F 機械室・X2 の RC 面）に一般 {tt['circuits']}＋専用 {tt['ded_circuits']}＝{tt['circuits'] + tt['ded_circuits']} 回路を収める。照明・屋外・排煙は既存想定で数えない。60 回路級＋予備 10% は現行の矩形 250×600×H900 に収まらない可能性（要確認）。MC-4 の寸法・位置は v7.0 で変えない。主幹 ELB 3P 60A（12kVA/200V）。水回り 6 回路は分岐に 15mA ELB。"),
             ("t", f"特定負荷 MC-5 は冷蔵庫・IH・空調 1 系統・ネットワークラックの 4 か所（essential_loads は不変）。一般コンセントは特定負荷にしない。内線規程の負荷想定 150VA/個: 標準 {ld['std']} 個 {ld['std_va'] / 1000:.1f}kVA → v7.0 {ld['n']} 個 {ld['installed_va'] / 1000:.1f}kVA は設備の想定容量で同時使用ではない。"),
             ("t", f"契約: 同時使用 {ld['simultaneous_kw']}kW（冬 18:30）×1.1 → 従量電灯 C {ld['kva']}kVA（200V {ld['amp_200v']:.0f}A）で不変。待機電力 {ld['standby_w']:.0f}W（受動部品。USB 内蔵 0.1〜0.3W/個・180 個で 18〜54W・約 5,500〜16,600 円/年を避ける）で S66（年額 565,545.77 円・19,302.5kWh/年）不変。ドライヤー 1.2kW が重なると 13kVA → HEMS の需要警報 11.5kVA（運用）。"),
             ("h", "(5) 安全・品質"),
             ("t", "全数 接地極付・シャッター付き（ホコリ防止・子どもの指）・トラッキング防止（差込口の絶縁キャップ・難燃樹脂）。JIS C 8303 適合・PSE 表示品。床コンセントなし（FL+250 以上）。水回りは FL+1,100・水栓から 450 以上・浴室内なし。冷蔵庫・洗濯機・食洗機・便座・トレッドミルは専用回路（延長コード・タップを使わない）。有線 LAN 口 19 口は不変。"),
             ("h", "(6) 工事費の増加（概算。finance は変えない）"),
             ("t", f"RC 打込み {tt['rc']}×{c['cost_unit_yen']['rc']:,}＋LGS {tt['lgs']}×{c['cost_unit_yen']['lgs']:,}＋造作 {tt['casework']}×{c['cost_unit_yen']['casework']:,}＝{cost['general']:,.0f} 円。標準 {tt['std']} か所（同じ構成比）{cost['std']:,.0f} 円との差 {cost['d_fixture']:,.0f}＋回路 ({tt['circuits']}−{cost['std_circuits']})×{c['cost_unit_yen']['circuit']:,}＝{cost['d_circuit']:,.0f}＋盤の大形化 {cost['panel']:,.0f}＝増加 計 {cost['total']:,.0f} 円（約 {cost['total'] / 10000:.0f} 万円、±30%）。単価は 2026 税込の仮定。"),
             ("h", "屋外・照明・排煙（参考・既存想定。数えない）"),
             ("t", "屋外（HP 給湯・EV 予備・外構・ゲート・ZIP スクリーン）・照明（DALI 各階）・排煙（MC-9 経由）の回路は v7.0 の対象外。")]
    side_panel(sh, X, y2 - 3, notes, width=176)
    return sh
