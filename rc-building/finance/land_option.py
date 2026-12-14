#!/usr/bin/env python3
"""小敷地（建物外周+2m＋西／南 7m）を買う場合の総費用と資産取り崩しモンテカルロ（v5.0・v5.1・v5.2 で外形縮小、v5.4 で蓄電室の撤廃＝屋外蓄電池 OB-1 を反映、v5.5 で OB-1 を 42kWh（停電 2 日）に変更し、蓄電池の交換費を資産計画に積立で入れる）。

仕様: 費用の式・定数は docs/land_option_v50.md の 3 章。金額は 2026 年の円の実質値・税込・万円。
portfolio_mc.py は変更せず、import して使う（pm.land_cost・pm.pre_occupancy_cost・pm.land_tax_resid・pm.simulate ほか）。
法規・採光・防火は src/house.py の House と src/layout_v61.py の窓表から数値で判定する。

  python3 finance/land_option.py --grid cost                 # 費用表だけ（MC なし）
  python3 finance/land_option.py --grid all --n 100000 --csv finance/land_option_results.csv --md finance/land_option_tables.md
"""
import argparse
import csv
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import portfolio_mc as pm  # noqa: E402

# ---------------------------------------------------------------- 定数（出典はコメント）
CASES = pm.CASES                       # 低 0・中 1・高 2
FLOOR_V61 = 312.42                     # v6.1 延床 m²（壁芯 12.70×12.30×2 階。House.floor_area の合計、dist/LEGAL_CHECK.md）
FLOOR_V52 = 384.93                     # v5.2〜v5.6 延床 m²（参考。壁芯 14.10×13.65×2 階）
FLOOR_V51 = 401.76                     # v5.1 延床 m²（参考。docs/history/layout_v51.json）
FLOOR_V50 = 444.31                     # v5.0 延床 m²（参考。docs/history/layout_v50.json）
FLOOR_OLD = 666.12                     # 旧主表（v4.40）の延床 m²（asset_plan_review.md）
FOOT_V61 = 170.57                      # v6.1 建築面積 m²（House.building_area() の実測 170.5655、庇の算入込み）
FOOT_V52 = 206.82                      # v5.2〜v5.6 建築面積 m²（参考。庇の算入込み）
FOOT_V51 = 215.85                      # v5.1 建築面積 m²（参考）
FOOT_V50 = 237.13                      # v5.0 建築面積 m²（参考）
FOOT_OLD = 348.04                      # 旧主表の建築面積 m²（property_tax_assessment.md 1 章）
S_FLOOR = FLOOR_V61 / FLOOR_OLD        # v6.1
S_FOOT = FOOT_V61 / FOOT_OLD           # v6.1
BAND = 2.0                             # 外構帯 m（四方）
EXT = 7.0                              # 西／南の延長 m
PV_SMALL = 10.2 / 37.3                 # 小敷地の太陽光 = カーポート 10.2kWp ÷ 全体 37.3kWp（評価書 1 章）
FIRE_RATE = (0, 10, 15)                # 防火設備の単価 万円/m²【仮定】（低 = 防火・準防火の指定なし）
HOUSE_EVAL = (5400, 6500, 7700)        # 家屋評価額 万円（v6.1: v5.6 の (6700, 8000, 9500) × 312.42/384.93 を 100 万円で丸め。スタディ model57.cost と同じ規則。v5.0 は 7700/9300/11000）
BUILD_ITEMS = dict(                    # 低・中・高（万円）。asset_plan 1.2・brief 56.10・long_life_housing.md
    work_base=(25000, 27500, 30000),   # 建築工事費（旧延床 666.12m² 相当）→ × S_FLOOR
    insul_add=(120, 155, 190),         # 外断熱 125 の増分
    pv=(1000, 1400, 2000),
    battery=(585, 850, 1200),          # v5.5 屋外 OB-1 42kWh（電池 10/15/20 万円/kWh＋PCS・工事 90/110/180＋PCS 9.9 増強 15/20/30＋架台・基礎・ガード 20/30/50）＋MC-9 40/60/100【仮定】。v5.4 は 290/410/600（16kWh）、v5.2 は 2,000/3,000/4,000（室内 200kWh）
    outer=(2500, 4000, 6000),          # 外構（約 2,100m² 相当）→ 面積比例
    design_pct=(0.08, 0.10, 0.12),
    ll_review=(70, 135, 200),
    ll_work=(250, 465, 700),           # → × S_FLOOR
    survey=(300, 500, 800),
    furniture=(800, 1500, 3000),
)
OUTER_AREA_REF = 2100.0
# 小敷地の土地側 override（万円。低・中・高）。中は案1+2 の値、低・高は既定比 0.5・2.0 倍【仮定】
SMALL_LAND = {
    "境界確定・官民査定・分筆・寄付手続": (75, 150, 300),
    "解体・基礎杭撤去・土壌調査": (100, 500, 1500),
}
GROUND_IMPROVE = (0, 800, 2500)        # 地盤改良・杭（建物に依存。× S_FOOT で全案共通）
REPAIR = 164.4 * S_FLOOR               # 修繕積立 109.66（maintenance_plan.md 30 年 4,920 万の延床比例）
INSURANCE = 25 + 10 * (FLOOR_V61 - 300) / (FLOOR_OLD - 300)   # 28.94（asset_plan の 300m²=25・666m²=35 の線形補間【仮定】）
UTILITY = 11.8                         # 10.0＋1.8: v5.5 小敷地の買電増 503kWh×35 円（v5.2 の 200kWh 比。42kWh・停電予約 21kWh・PCS 9.9kW、performance.self_consumption kwp_pg=0）。v5.4 は 14.7
BATTERY_REPLACE = (450, 660, 870)      # v5.5 OB-1 の交換費（電池 10/15/20 万円/kWh×42＋工事 30）【仮定】。v5.4 は資産計画に入れていなかった（約 250）
BATTERY_LIFE = 18                      # 交換周期（15〜20 年の中間）
KOKUHO = 130.0
D0 = 360.0
NISA = 1800.0
WH_FACE = {"S": "S", "N": "N", "E": "E", "W": "W"}

SITE_KEYS = ("A-W", "A-S", "A-0", "G", "H", "S0")
SITE_NAMES = {"A-W": "西延長", "A-S": "南延長", "A-0": "2m帯のみ（参考）", "G": "現行敷地", "H": "縮小 500m²", "S0": "標準仮定敷地（v5.6 定義・v6.1 建物）"}
# v5.6: spec.yaml から道路・がけ条件を外したため、従来の敷地（A-W・A-S・A-0・G・H）の判定に使う v5.5 の値をここに固定する（数値は不変）
LEGACY_SITE = dict(south_road_width=7400, road_far_factor=0.6, road_slope=1.5, cliff=dict(north_h=3200, east_h=3300))
# v5.6 標準仮定敷地 S0 の外構 4 系統（測定値は House から、単価は【仮定】低・中・高）。単価: RC 塀 万円/m・カーポート架構 万円/m²（PV 別）・土間 万円/m²・アプローチ 万円/m²
OUTER_UNIT = dict(
    fence_per_m=(10.0, 14.0, 20.0),      # 2.2m 打放し RC 壁 t150（基礎・笠木込み）
    carport_per_m2=(8.0, 11.0, 15.0),    # 3 台用カーポート鉄骨架構（太陽光パネルは「太陽光」に含む）
    gate_person=(30, 50, 80),            # 人用門扉 W1.2（電気錠・インターホン）
    gate_vehicle=(180, 300, 450),        # 車用 W8.4 電動スライド（柱・基礎・レール込み）
    garbage=(40, 60, 90),                # 塀の外のゴミ収集庫（RC・扉）
    dotcon_per_m2=(1.0, 1.3, 1.8),
    approach_per_m2=(2.0, 2.8, 4.0),     # 外せるインターロッキング
    equipment=(80, 120, 200),            # 照明 7・カメラ 8・宅配ボックス・OB-1 の基礎ほか
    pipes=(150, 250, 400),               # 敷地内の給水・汚水・雨水管・桝（約 100m）
)
PAIRS = [("中", "低"), ("中", "中"), ("中", "高"), ("低", "低"), ("高", "高")]


# ---------------------------------------------------------------- House（遅延読み込み）
_HOUSE = []


def house():
    if not _HOUSE:
        from house import House
        _HOUSE.append(House(ROOT))
    return _HOUSE[0]


def spec():
    return house().spec


# ---------------------------------------------------------------- 1. 敷地
def building_dims():
    """外装面の外形 (Bx, By) m。壁芯 + 2e、e = RC 半厚 + 外断熱 + 外装（House.outer_dims と同じ）。"""
    b = spec()["building"]
    e = (b["wall_rc"] / 2 + b["insulation"] + b["cladding"]) / 1000.0
    return sum(b["grid_x"]) / 1000.0 + 2 * e, sum(b["grid_y"]) / 1000.0 + 2 * e


def site_dims(key):
    """敷地の寸法・面積・各面の帯（建物外装面 → 境界、m）。G・H は面積だけ（形は未定）。"""
    bx, by = building_dims()
    if key in ("A-W", "A-S", "A-0"):
        bw = BAND + (EXT if key == "A-W" else 0.0)
        bs = BAND + (EXT if key == "A-S" else 0.0)
        bands = {"W": bw, "E": BAND, "S": bs, "N": BAND}
        lx, ly = bx + bands["W"] + bands["E"], by + bands["S"] + bands["N"]
        return dict(key=key, name=SITE_NAMES[key], Lx=lx, Ly=ly, area=lx * ly, bands=bands,
                    buy=lx * ly, res=lx * ly, small=True)
    if key == "S0":
        g = spec()["site"]["generic"]["bands"]
        bands = {k: g[k] / 1000.0 for k in ("W", "E", "S", "N")}
        lx, ly = bx + bands["W"] + bands["E"], by + bands["S"] + bands["N"]
        return dict(key=key, name=SITE_NAMES[key], Lx=lx, Ly=ly, area=lx * ly, bands=bands,
                    buy=lx * ly, res=lx * ly, small=True)
    if key == "G":
        return dict(key=key, name=SITE_NAMES[key], Lx=None, Ly=None, area=pm.LAND_BUY_AREA, bands=None,
                    buy=pm.LAND_BUY_AREA, res=pm.LAND_RES_AREA, small=False)
    if key == "H":
        return dict(key=key, name=SITE_NAMES[key], Lx=None, Ly=None, area=500.0, bands=None,
                    buy=500.0, res=500.0, small=True)
    raise KeyError(key)


# ---------------------------------------------------------------- 防火（延焼のおそれのある部分）
def face_glass():
    """layout_v61.WINDOWS の (階, 面) ごとのガラス面積 m²。"""
    import layout_v61 as LV
    out = {}
    for f, side, u0, u1, sill, hh, name in LV.WINDOWS:
        out[(f, side)] = out.get((f, side), 0.0) + (u1 - u0) * hh / 1e6
    return out


def fire_glass(key):
    """延焼のおそれのある部分（隣地境界から 1F 3m・2F 5m 以内。道路は中心線）にあるガラス面積 m²。G・H は 0。"""
    s = site_dims(key)
    if s["bands"] is None:
        return 0.0
    road = 0.0 if key == "S0" else LEGACY_SITE["south_road_width"] / 1000.0      # S0 は門の辺（道路条件なし）
    lim = {"1F": 3.0, "2F": 5.0}
    tot = 0.0
    for (f, side), g in face_glass().items():
        d = s["bands"][side] + (road / 2 if side == "S" else 0.0)
        if d <= lim[f] + 1e-9:
            tot += g
    return tot


# ---------------------------------------------------------------- 2. 費用
def _i(lcase):
    return CASES[lcase]


def outer_s0(bcase):
    """S0 の外構 4 系統の費用（万円）。数量は House の測定値（塀の延長・土間・アプローチ・カーポート面積）。"""
    h, i, U = house(), _i(bcase), OUTER_UNIT
    ex = h.spec["exterior"]
    fence_m = sum(l.length for l in h.fence_lines) / 1000.0
    cp = h.carport
    cp_area = (cp[2] - cp[0]) * (cp[3] - cp[1]) / 1e6
    q = dict(fence_m=fence_m, carport_m2=cp_area, dotcon_m2=h.dotcon.area / 1e6, approach_m2=h.approach.area / 1e6)
    it = {
        "RC 塀 H2.2（%.1fm）" % fence_m: round(U["fence_per_m"][i] * fence_m),
        "3 台用ソーラーカーポート架構（%.1fm²）" % cp_area: round(U["carport_per_m2"][i] * cp_area),
        "門（人用 W%.1fm＋車用 W%.1fm）" % (ex["gate_person"] / 1000, ex["gate_vehicle"] / 1000): U["gate_person"][i] + U["gate_vehicle"][i],
        "ゴミ収集庫（塀の外）": U["garbage"][i],
        "土間コンクリート（%.1fm²）" % q["dotcon_m2"]: round(U["dotcon_per_m2"][i] * q["dotcon_m2"]),
        "アプローチ（%.1fm²）" % q["approach_m2"]: round(U["approach_per_m2"][i] * q["approach_m2"]),
        "外構設備（照明・カメラ・宅配ボックス・OB-1 基礎）": U["equipment"][i],
        "敷地内の給排水管・桝": U["pipes"][i],
    }
    return it, sum(it.values()), q


def building_cost(bcase, key):
    """建物側の費用（万円、項目ごとに round）。「解体・土壌調査」は土地側へ移すので含めない。"""
    i, s, B = _i(bcase), site_dims(key), BUILD_ITEMS
    it = {}
    it["建築工事費"] = round(B["work_base"][i] * S_FLOOR + B["insul_add"][i])
    it["太陽光"] = round(B["pv"][i] * (PV_SMALL if s["small"] else 1.0))
    it["蓄電池"] = B["battery"][i]
    it["外構"] = outer_s0(bcase)[1] if key == "S0" else round(B["outer"][i] / OUTER_AREA_REF * (s["res"] - FOOT_V61))
    it["防火設備"] = round(FIRE_RATE[i] * fire_glass(key))
    it["設計・監理"] = round(it["建築工事費"] * B["design_pct"][i])
    it["長期優良の増分・審査"] = round(B["ll_review"][i] + B["ll_work"][i] * S_FLOOR)
    it["調査・申請・登記"] = B["survey"][i]
    it["不動産取得税(家屋)"] = round(HOUSE_EVAL[i] * 0.03)
    it["登録免許税(保存)"] = round(HOUSE_EVAL[i] * 0.001)
    it["家具・AV・ジム・家電"] = B["furniture"][i]
    work = it["建築工事費"] + it["太陽光"] + it["蓄電池"] + it["外構"] + it["防火設備"]
    it["予備費"] = round(work * pm.CONTINGENCY[bcase])
    return it, sum(it.values())


def land_side(lcase, key):
    """土地側の費用（pm.land_cost を使う）。"""
    s, i = site_dims(key), _i(lcase)
    over = {"地盤改良・杭": round(GROUND_IMPROVE[i] * S_FOOT)}
    if s["small"]:
        for k, v in SMALL_LAND.items():
            over[k] = v[i]
    return pm.land_cost(lcase, area=s["buy"], overrides=over)


def pre_cost(lcase, key):
    return pm.pre_occupancy_cost(lcase, area=site_dims(key)["buy"])


def annual_path(bcase, lcase, key, T=50):
    """入居後の住宅維持費。固都税の経路 tax[t]（家屋＋土地）と定額（修繕・保険・光熱）。v5.5: 蓄電池の交換費を 18 年ごとの積立として修繕に含める（REPAIR 定数は 95.00 のまま）。"""
    s = site_dims(key)
    a, b = (v * S_FLOOR for v in pm.HOUSE_TAX[bcase])
    house_tax = np.array([a + (b - a) * min(t, 9) / 9 for t in range(T)])
    land = pm.land_tax_resid(s["res"], pm.LAND_EVAL_UNIT[lcase])
    return dict(house_tax=house_tax, land_tax=land, tax=house_tax + land, repair=REPAIR + BATTERY_REPLACE[_i(bcase)] / BATTERY_LIFE, insurance=INSURANCE, utility=UTILITY)


def totals(bcase, lcase, key):
    s = site_dims(key)
    bi, b = building_cost(bcase, key)
    li, l_ = land_side(lcase, key)
    pi, p_ = pre_cost(lcase, key)
    ap = annual_path(bcase, lcase, key)
    fixed = ap["repair"] + ap["insurance"] + ap["utility"]
    year0 = float(ap["tax"][0]) + fixed
    maint30 = float(np.sum(ap["tax"][:30])) + 30 * fixed
    x = b + l_
    c = x + p_
    w0 = pm.TOTAL_ASSET - pm.CASH_ON_HAND - c
    base0 = D0 + KOKUHO + year0
    verdict = "不成立" if w0 <= 0 else ("実質不成立" if w0 < 10 * base0 else "成立")
    return dict(site=key, 敷地=SITE_NAMES[key], 建物ケース=bcase, 地価ケース=lcase, 敷地面積=s["area"],
                建物=b, 土地=l_, X=x, P=p_, 総所要額=c, W0=w0, 判定=verdict, 年額0=year0,
                固都税0=float(ap["tax"][0]), 家屋税0=float(ap["house_tax"][0]), 土地税=ap["land_tax"],
                維持費30=maint30, 総額30=c + maint30, 建物内訳=bi, 土地内訳=li, P内訳=pi, ap=ap)


# ---------------------------------------------------------------- 法規
def legal_checks(key):
    """数値で判定できる項目の表。各行 dict(項目, 規定, 値, 判定)。判定: 適合／不適合／要確認／対象外。"""
    s = site_dims(key)
    h = house()
    sp = h.spec
    area = s["area"]
    bands = s["bands"]
    s0 = key == "S0"
    road = LEGACY_SITE["south_road_width"] / 1000.0
    height = h.parapet_top / 1000.0
    rows = []

    def add(item, rule, value, verdict):
        rows.append(dict(項目=item, 規定=rule, 値=value, 判定=verdict))

    bcr = FOOT_V61 / area
    add("建ぺい率", "%.2f/敷地 ≦ %d%%" % (FOOT_V61, sp["site"]["coverage_limit"] * 100), "%.1f%%" % (bcr * 100),
        "適合" if bcr <= sp["site"]["coverage_limit"] else "不適合（角地 +10% なら要確認）")
    far = FLOOR_V61 / area
    if s0:
        add("容積率", "%.2f/敷地 ≦ %d%%（前面道路幅員による制限は未設定）" % (FLOOR_V61, sp["site"]["far_limit"] * 100),
            "%.1f%%" % (far * 100), "適合" if far <= sp["site"]["far_limit"] else "不適合")
        add("道路斜線", "門の辺は道路条件が未設定", "—", "要確認（実敷地で確認）")
    else:
        far_lim = min(sp["site"]["far_limit"], road * LEGACY_SITE["road_far_factor"])
        add("容積率", "%.2f/敷地 ≦ min(%d%%, 前面道路 %.1fm×0.6=%d%%)" % (FLOOR_V61, sp["site"]["far_limit"] * 100, road, road * 60),
            "%.1f%%" % (far * 100), "適合" if far <= far_lim else "不適合")
        slope = LEGACY_SITE["road_slope"] * (road + 2 * bands["S"])
        add("道路斜線（南）", "1.5×(道路幅+後退×2) ≧ 建物高さ %.1fm" % height, "%.1fm" % slope, "適合" if slope >= height else "不適合")
    add("隣地斜線", "31m＋2.5×距離", "高さ %.1fm" % height, "適合")
    add("日影規制", "準工業: 高さ 10m 超が対象", "高さ %.1fm" % height, "対象外" if height <= 10 else "要確認")
    dn = bands["N"]
    k1, k2, k3 = 5 + 0.6 * dn, 5 + 1.25 * min(dn, 8), 10 + 1.25 * dn
    add("高度地区（北側）", "第1種 5m+0.6d・第2種 5m+1.25d・第3種 10m+1.25d（d=北の帯 %.1fm）" % dn,
        "第1種 %.1fm・第2種 %.1fm・第3種 %.1fm" % (k1, k2, k3),
        "第3種は適合、第1・2種は不適合のおそれ（要確認）" if k3 >= height > min(k1, k2) else ("適合" if min(k1, k2) >= height else "不適合"))
    mn = min(bands.values())
    add("民法 234 条（外壁を境界から 50cm 以上）", "≧ 0.5m", "%.1fm" % mn, "適合" if mn >= 0.5 else "不適合")
    add("民法 235 条（境界から 1m 未満の窓に目隠し）", "≧ 1.0m", "%.1fm" % mn, "適合" if mn >= 1.0 else "要確認")
    if s0:
        add("がけ条例（がけ 2m 超は 2H 離す）", "S0 は平坦（がけなしの仮定）", "—", "要確認（実敷地で確認）")
    else:
        cl = LEGACY_SITE["cliff"]
        add("東京都建築安全条例 6 条（がけ 2m 超は 2H 離す）", "北 %.1fm・東 %.1fm の高低差（現行敷地）" % (cl["north_h"] / 1000, cl["east_h"] / 1000),
            "2H = %.1f／%.1fm" % (2 * cl["north_h"] / 1000, 2 * cl["east_h"] / 1000), "要確認（小敷地の位置次第）")
    # 玄関ポーチ・外部階段（建物から南へ 玄関の踊場 2.0m + 段 3×0.3m、House._entrance）
    porch = 2.0 + 3 * 0.3
    add("玄関ポーチ・外部階段", "建物から南へ %.1fm が南の帯に収まる" % porch, "南の帯 %.1fm" % bands["S"],
        "適合" if bands["S"] >= porch else "不適合（東向きの階段などに再設計）")
    cs = sp["exterior"]["canopy"]
    d_s, d_w = cs["south"]["depth"] / 1000.0, cs["west"]["depth"] / 1000.0
    add("南の連続庇", "出 %.1fm が境界内（先端が境界線上なら縮小）" % d_s, "南の帯 %.1fm" % bands["S"],
        "適合" if bands["S"] > d_s else ("不適合（先端が境界線上。出 1.0m 程度に縮小）" if bands["S"] == d_s else "不適合"))
    add("西の庇", "出 %.1fm が境界内" % d_w, "西の帯 %.1fm" % bands["W"], "適合" if bands["W"] > d_w else "不適合")
    if s0:
        pk = "門の線を後退 1.5m・南 %.1fm 帯の内側に 3 台（カーポート 54m²）。門の後退は 1.5m（ゴミ収集庫は塀の外）" % bands["S"]
    elif bands["S"] >= 9.0:
        pk = "南 %.1fm 帯（%.2f×%.1fm）に並列 3 台・門の後退 4m も可" % (bands["S"], s["Lx"], bands["S"])
    elif bands["W"] >= 7.0:
        pk = "西 %.1fm 帯（%.1f×%.2fm）に縦列 2＋1 台で可（要確認）" % (bands["W"] - BAND, bands["W"] - BAND, s["Ly"])
    else:
        pk = "帯 2m では不可"
    add("門の後退・駐車 3 台・ソーラーカーポート 54m²", "帯に収まるか", pk, "不可" if "不可" in pk else "適合（要確認）" if "要確認" in pk else "適合")
    add("ソーラーパーゴラ 180m²・菜園・拡張予約ゾーン", "置けるか", "PV はカーポートのみ" + ("（S0: いったん廃案）" if s0 else ""), "不可")
    return rows


def _habitable_windows(h):
    """居室ごとの外壁窓（(階, 面, 窓, ガラス m²)）。House.room_windows と同じ拾い方。"""
    out = []
    for r in h.rooms:
        if not r.habitable:
            continue
        lst = []
        for rr in [r] + list(getattr(r, "daylight_with", [])):
            x0, y0, x1, y1 = rr.rect
            m = 300.0
            for w in h.walls:
                if w.cat != "wall" or w.floor != rr.floor:
                    continue
                for op in w.openings:
                    if op.kind != "window":
                        continue
                    if w.axis == "x":
                        near = abs(w.c - (y0 if w.c < y0 else y1)) < 300
                        lo, hi = max(op.u0, x0 - m), min(op.u1, x1 + m)
                    else:
                        near = abs(w.c - (x0 if w.c < x0 else x1)) < 300
                        lo, hi = max(op.u0, y0 - m), min(op.u1, y1 + m)
                    g = getattr(op, "glass", 0) or 0
                    if near and hi > lo and g > 0:
                        lst.append((rr.floor, op.side, op, g * (hi - lo) / op.width))
        out.append((r, lst))
    return out


def daylight_check(key, zoning="準工業"):
    """採光（令 20 条）。窓ごとに K（準工業 8d/h−1、住居系 6d/h−1.4、上限 3、道路側は d に道路幅を足し K≧1）を出し、
    Σ(ガラス×K) ≧ 床面積×daylight_ratio を居室ごとに判定する。庇がかかる窓は庇の先端を基準にする。"""
    s = site_dims(key)
    h = house()
    sp = h.spec
    ratio = sp["requirements"]["daylight_ratio"]
    road = 0.0 if key == "S0" else LEGACY_SITE["south_road_width"] / 1000.0
    cn = sp["exterior"]["canopy"]
    top = h.parapet_top / 1000.0
    zc = h.canopy_z / 1000.0
    out = []
    for r, lst in _habitable_windows(h):
        eff = 0.0
        glass = 0.0
        for f, side, op, g in lst:
            zmid = (op.z0 + op.z1) / 2000.0
            d, hh = s["bands"][side], top - zmid
            if f == "1F" and side in ("S", "W"):                 # 庇の先端（下端 zc）を基準にする
                rng = cn["south"]["x"] if side == "S" else cn["west"]["y"]
                dep = cn[("south" if side == "S" else "west")]["depth"] / 1000.0
                if op.u0 >= rng[0] and op.u1 <= rng[1]:
                    d, hh = d - dep, zc - zmid
            if side == "S":
                d += road
            if zoning == "準工業":
                k = 8 * d / hh - 1
            else:
                k = 6 * d / hh - 1.4
            k = min(k, 3.0)
            k = max(k, 1.0 if (side == "S" and key != "S0") else 0.0)
            eff += g * k
            glass += g
        area = getattr(r, "daylight_area", r.area)
        need = area * ratio
        out.append(dict(floor=r.floor, room=getattr(r, "daylight_name", r.name), area=area, need=need, glass=glass, eff=eff,
                        margin=eff / need if need else 0.0, ok=eff + 1e-9 >= need))
    return out


# ---------------------------------------------------------------- 3. モンテカルロ
CONFIGS = pm.CONFIGS
MUS = (0.03, 0.04, 0.05)
LAND_SITES = ("A-W", "A-S", "G", "H", "S0")
LAND_CASES = ("低", "中", "高")


def sim_params(t, mu, rule, k, b, kokuho=None, **extra):
    ap = t["ap"]
    p = dict(w0=float(t["W0"]), nisa=NISA, mu=mu, rule=rule, buffer_years=k, bond_w=b, prop_tax=False,
                lumps={i: float(v) for i, v in enumerate(ap["tax"])}, repair=ap["repair"], insurance=ap["insurance"], utility=ap["utility"])
    if kokuho is not None:
        p["kokuho"] = kokuho
    p.update(extra)
    return p


def grid_cost():
    """費用表（MC なし）。敷地 5 × (建物, 地価) 5 組。"""
    rows = []
    for key in SITE_KEYS:
        for bc, lc in PAIRS:
            t = totals(bc, lc, key)
            rows.append(dict(グリッド="COST", 敷地=key, 建物ケース=bc, 地価ケース=lc, 敷地面積=round(t["敷地面積"], 4),
                             建物=t["建物"], 土地=t["土地"], X=t["X"], P=t["P"], 総所要額=t["総所要額"], W0=t["W0"],
                             判定=t["判定"], 年額0=round(t["年額0"], 2), 固都税0=round(t["固都税0"], 2),
                             維持費30=round(t["維持費30"]), 総額30=round(t["総額30"]), _t=t))
    return rows


def grid_LAND(n, seed):
    rows = []
    for key in LAND_SITES:
        for lc in LAND_CASES:
            t = totals("中", lc, key)
            for mu in MUS:
                for lab, (k, b), rule in CONFIGS:
                    ex = dict(グリッド="LAND", 敷地=key, 建物ケース="中", 地価ケース=lc, 敷地面積=round(t["敷地面積"], 4),
                              建物=t["建物"], 土地=t["土地"], X=t["X"], P=t["P"], 総所要額=t["総所要額"], W0=t["W0"],
                              判定=t["判定"], 年額0=round(t["年額0"], 2), 固都税0=round(t["固都税0"], 2),
                              維持費30=round(t["維持費30"]), 総額30=round(t["総額30"]), μ=mu * 100, 構成=lab, 規則=rule,
                              株比率=round((1 - b) * 100), バッファ=k)
                    if t["W0"] <= 0:                      # 不成立はシミュレーションしない
                        ex["ケース"] = "%s 中×%s μ%d%% %s" % (key, lc, round(mu * 100), lab)
                        rows.append(ex)
                        continue
                    p = sim_params(t, mu, rule, k, b)
                    rows.append(pm.run_case("%s 中×%s μ%d%% %s" % (key, lc, round(mu * 100), lab), p, n, seed, ex))
    return rows


def grid_LBIS(n, seed, key="A-W", bcase="中", lcase="中"):
    """小敷地の支出で取り直した予算上限（asset_plan 4.3 と同じ 2 分探索。50 年枯渇 ≦ 10%）。"""
    t = totals(bcase, lcase, key)
    P = t["P"]
    z = pm.get_shocks(n, seed, "normal")
    rows = []
    for mu in MUS:
        for lab, (k, b), rule in (CONFIGS[0], CONFIGS[2]):
            def dep(c):
                p = sim_params(dict(t, W0=pm.TOTAL_ASSET - pm.CASH_ON_HAND - c), mu, rule, k, b)
                return float(np.mean(pm.simulate(p, z)["depl_year"] <= 50) * 100)
            lo, hi = 0.0, float(pm.TOTAL_ASSET - pm.CASH_ON_HAND)
            for _ in range(14):
                mid = (lo + hi) / 2
                if dep(mid) <= 10.0:
                    lo = mid
                else:
                    hi = mid
            x = max(lo - P, 0.0)
            rows.append({"グリッド": "LBIS", "ケース": "μ%d%% %s" % (round(mu * 100), lab), "敷地": key, "μ": mu * 100, "構成": lab,
                         "P": P, "土地建物上限": round(x), "元本": round(pm.TOTAL_ASSET - pm.CASH_ON_HAND - P - x)})
    return rows


def run_grid(name, n, seed):
    if name == "cost":
        return grid_cost()
    if name == "LAND":
        return grid_LAND(n, seed)
    if name == "LBIS":
        return grid_LBIS(n, seed)
    if name == "all":
        return grid_cost() + grid_LAND(n, seed) + grid_LBIS(n, seed)
    raise ValueError(name)


# ---------------------------------------------------------------- 出力
def f0(v):
    return format(round(v), ",")


def to_markdown(rows):
    out = []
    groups = {}
    for r in rows:
        groups.setdefault(r["グリッド"], []).append(r)
    if "COST" in groups:
        keys = SITE_KEYS
        tt = {k: totals("中", "中", k) for k in keys}
        out.append("### 表 1 建物側の内訳（建物 中、万円）\n")
        out.append("| 項目 | " + " | ".join(k + " " + SITE_NAMES[k] for k in keys) + " |\n|---|" + "---:|" * len(keys))
        for item in tt["A-W"]["建物内訳"]:
            out.append("| %s | %s |" % (item, " | ".join(f0(tt[k]["建物内訳"][item]) for k in keys)))
        out.append("| **建物側 計** | %s |\n" % " | ".join("**%s**" % f0(tt[k]["建物"]) for k in keys))
        keys2 = ("A-W", "A-S", "G", "H", "S0")
        tl = {k: totals("中", "中", k) for k in keys2}
        out.append("### 表 2 土地側の内訳（地価 中、万円）\n")
        out.append("| 項目 | " + " | ".join(k + " " + SITE_NAMES[k] for k in keys2) + " |\n|---|" + "---:|" * len(keys2))
        for item in tl["A-W"]["土地内訳"]:
            out.append("| %s | %s |" % (item, " | ".join(f0(tl[k]["土地内訳"][item]) for k in keys2)))
        out.append("| **土地側 計** | %s |\n" % " | ".join("**%s**" % f0(tl[k]["土地"]) for k in keys2))
        out.append("### 表 3 総額（万円）\n")
        out.append("| 敷地 | 建物×地価 | 面積m² | 建物 | 土地 | X 土地＋建物 | P | 総所要額 | W0 | 判定 | 年額(初年度) | うち固都税 | 30年維持費 | 30年総額 |\n"
                   "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|")
        for r in groups["COST"]:
            pair = (r["建物ケース"], r["地価ケース"])
            if r["敷地"] == "A-0" and pair != ("中", "中"):
                continue
            if r["敷地"] in ("G", "H", "S0") and pair not in (("中", "低"), ("中", "中"), ("中", "高")):
                continue
            out.append("| %s %s | %s×%s | %.2f | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r["敷地"], SITE_NAMES[r["敷地"]], pair[0], pair[1], r["敷地面積"], f0(r["建物"]), f0(r["土地"]), f0(r["X"]),
                f0(r["P"]), f0(r["総所要額"]), f0(r["W0"]), r["判定"], f0(r["年額0"]), f0(r["固都税0"]), f0(r["維持費30"]), f0(r["総額30"])))
        out.append("")
        out.append("### 表 3b S0 の外構 4 系統の費用（測定値×【仮定】単価、万円。低／中／高）\n")
        out.append("| 項目 | 低 | 中 | 高 |\n|---|---:|---:|---:|")
        o3 = [outer_s0(c_) for c_ in ("低", "中", "高")]
        for k_ in o3[1][0]:
            lab = k_
            out.append("| %s | %s |" % (lab, " | ".join(f0(next(v for kk, v in o[0].items() if kk.split("（")[0] == k_.split("（")[0])) for o in o3)))
        out.append("| **外構 計** | %s |\n" % " | ".join("**%s**" % f0(o[1]) for o in o3))
    if "LAND" in groups:
        out.append("### 表 4 50年枯渇%（建物 中。N・乱数は --n・--seed。列は μ3／4／5%）\n")
        out.append("| 敷地 | 地価 | W0 | 取崩率% | 株100%・R0 | 株100%・R3 | 推奨・R3 |\n|---|---|---:|---:|---|---|---|")
        by = {}
        for r in groups["LAND"]:
            by.setdefault((r["敷地"], r["地価ケース"]), []).append(r)
        for (key, lc), rs in by.items():
            if rs[0]["W0"] <= 0:
                out.append("| %s %s | %s | %s 不成立 | — | — | — | — |" % (key, SITE_NAMES[key], lc, f0(rs[0]["W0"])))
                continue
            cells = []
            for lab, _, _ in CONFIGS:
                cells.append("／".join("%.1f" % r["枯渇50年"] for r in rs if r["構成"] == lab))
            out.append("| %s %s | %s | %s | %.2f | %s |" % (key, SITE_NAMES[key], lc, f0(rs[0]["W0"]), rs[0]["初年度取崩率"], " | ".join(cells)))
        out.append("")
        out.append("参考（推奨・R3 の 30 年枯渇%、μ3／4／5%）: " + "、".join(
            "%s×%s %s" % (k[0], k[1], "／".join("%.1f" % r["枯渇30年"] for r in rs if r["構成"] == "推奨・R3"))
            for k, rs in by.items() if rs[0]["W0"] > 0))
        out.append("")
    if "LBIS" in groups:
        out.append("### 表 5 小敷地の支出で取り直した予算上限（50年枯渇 10% 以下）\n")
        out.append("| μ | 構成 | 土地＋建物の上限(万円) | 運用元本(万円) |\n|---:|---|---:|---:|")
        for r in groups["LBIS"]:
            out.append("| %d%% | %s | %s | %s |" % (r["μ"], r["構成"], f0(r["土地建物上限"]), f0(r["元本"])))
        out.append("")
    return "\n".join(out)


COLS = ["グリッド", "敷地", "建物ケース", "地価ケース", "敷地面積", "建物", "土地", "X", "P", "総所要額", "W0", "判定", "年額0", "固都税0",
        "維持費30", "総額30", "μ", "構成", "規則", "株比率", "バッファ", "ケース", "元本", "枯渇50年", "枯渇30年", "枯渇20年",
        "終価中央値", "終価10%点", "削減年割合", "最低支出比中央", "最低支出比10%点", "初年度取崩率", "土地建物上限", "秒"]


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, restval="", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default="cost", choices=["cost", "LAND", "LBIS", "all"])
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--seed", type=int, default=pm.SEED)
    ap.add_argument("--csv")
    ap.add_argument("--md")
    a = ap.parse_args(argv)
    t0 = time.time()
    rows = run_grid(a.grid, a.n, a.seed)
    md = to_markdown(rows)
    print(md)
    print("elapsed %.1fs, %d rows" % (time.time() - t0, len(rows)), file=sys.stderr)
    if a.csv:
        write_csv(rows, a.csv)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(md + "\n")


if __name__ == "__main__":
    main()
