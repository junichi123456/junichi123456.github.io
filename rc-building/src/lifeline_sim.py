#!/usr/bin/env python3
"""v6.2 ライフラインの標準消費シミュレーション（住人 3 名・v6.1 本番・オール電化・上水公共下水）。

30 分 × 代表日 48 日（12 か月 × {平日, 休日} × {晴天, 曇天}）。電力・上水・下水・給湯熱量・通信量・費用・消耗品、
PV 10.2kWp と OB-1 42kWh の収支（performance.self_consumption と同じ規則を dispatch() に再実装）、停電時の自立への影響、感度 7 シナリオ。
乱数なし（決定的）。新しい依存なし（numpy・yaml・既存の House／performance／sightshade／lighting／furniture のみ）。

  python3 src/lifeline_sim.py            # 標準の要約を表示
  python3 src/lifeline_sim.py --write    # docs/lifeline/*.csv と docs/lifeline_consumption_v61.md を生成

単価・生活パターン・機器の消費電力などの定数は【仮定】（所在不定の標準仮定値。実敷地・製品選定で置換）。
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import furniture as FN  # noqa: E402
import lighting as LT  # noqa: E402
import performance as PF  # noqa: E402
import sightshade as SS  # noqa: E402
from house import House  # noqa: E402

# ------------------------------------------------------------------ 定数（【仮定】は推定値）
STEP = 0.5                          # 時間刻み h
N = 48                              # 1 日のコマ数
HOLIDAYS = 165                      # 【仮定・ユーザー指示で再解釈】「休日」＝子 C が在宅の日（土日 104＋祝日 16＋長期休暇 約 45）。平日＝学期中の登校日 年 200 日。月ごとは日数 × 165/365
DAYTYPES = ("weekday", "holiday")
MONTH_DAYS = SS.DAYS
T_SUPPLY = [7.0, 6.5, 8.0, 12.0, 16.0, 19.5, 23.0, 25.0, 24.0, 20.0, 15.0, 10.0]     # 【仮定】給水温度 ℃（東京近郊の目安）
BATH_RATE = [1, 1, 1, 1, 1, 0.6, 0.6, 0.6, 0.6, 1, 1, 1]                              # 【仮定】浴槽の湯はり率
SHOWER_MIN = [6, 6, 6, 6, 7, 7, 8, 8, 7, 6, 6, 6]                                      # 【仮定】シャワー 分/人
WH = 1.163                          # 水の比熱 Wh/(L·K)
HW_LOSS = 1.10                      # 追い焚き・配管損失
HW_KEEP = 1.0                       # 保温 kWh_th/日
HW_COP = 3.3                        # long_life.energy.ref.hw_cop_design
HW_WINDOW = (10.0, 15.0)            # 沸き上げ（pv_self.hot_water_day）

# 生活者（在宅・起床中の人数に使う）。away は不在の時間帯。【仮定】1.2 の表
PERSONS = {
    "A": dict(label="大人 A（仕事なし・日中在宅）", weekday=dict(wake=6.5, sleep=23.0, away=[]),
              holiday=dict(wake=7.0, sleep=23.0, away=[(13.0, 17.0)])),
    "B": dict(label="大人 B（仕事なし・日中在宅）", weekday=dict(wake=6.5, sleep=23.0, away=[]),
              holiday=dict(wake=7.0, sleep=23.0, away=[(13.0, 17.0)])),
    "C": dict(label="子 C（学齢・平日は登校）", weekday=dict(wake=6.5, sleep=21.0, away=[(8.0, 16.0)]),
              holiday=dict(wake=7.0, sleep=21.0, away=[(13.0, 17.0)])),
}

# 照明: 室グループ → 室名（lighting の room）・使用時間窓・昼光置換（9〜16 時 30%）・最低調光・W への係数。【仮定】5.1
LIGHT_SCHED = {
    "LD": dict(rooms=["リビング・ダイニング"], weekday=[(6.5, 9), (11, 13), (15, 22.5)], holiday=[(7, 13), (17, 22.5)], day=True),
    "キッチン": dict(rooms=["キッチン"], weekday=[(6.5, 8.5), (11.5, 13), (17, 20)], holiday=[(7, 9), (11.5, 13), (17.5, 20)], day=True),
    "洗面・脱衣": dict(rooms=["洗面・脱衣"], weekday=[(6, 8), (21, 23)], holiday=[(6, 8), (21, 23)], minimum=0.3),
    "浴室": dict(rooms=["浴室"], weekday=[(20, 22.5)], holiday=[(20, 22.5)], minimum=0.3),
    "トイレ": dict(rooms=["トイレ（手洗い付）"], weekday=[(6, 8), (12, 12.5), (19, 23)], holiday=[(6, 8), (12, 12.5), (19, 23)], minimum=0.3, factor=0.5),
    "玄関ホール": dict(rooms=["玄関ホール", "玄関土間"], weekday=[(7.5, 8), (16, 16.5), (19, 19.5)], holiday=[(12.5, 13), (17, 17.5), (19.5, 20)], day=True),
    "主寝室": dict(rooms=["主寝室"], weekday=[(6, 6.5), (22, 23)], holiday=[(6, 6.5), (22, 23)]),
    "居室A": dict(rooms=["居室A"], weekday=[(16, 21)], holiday=[(9, 12), (19, 21)], day=True),
    "図書室": dict(rooms=["図書室"], weekday=[(9, 11)], holiday=[(9, 11)], day=True),
    "ジム": dict(rooms=["ジム"], weekday=[(7, 7.75), (17, 17.75)], holiday=[(8, 9.5)], full=True),
    "シアター": dict(rooms=["シアター"], weekday=[(14, 15), (20, 21)], holiday=[(10, 11), (19.5, 22)]),
    "ランドリー": dict(rooms=["ランドリー"], weekday=[(10, 10.5), (12.5, 13)], holiday=[(10, 10.5), (12.5, 13)]),
    "廊下・ホール": dict(rooms=["廊下（中央）", "廊下（北）", "廊下（東）", "廊下（西）", "廊下（北西）", "ホール（2F）", "前室（音響ロック）"], presence=True, factor=0.5),
}
LIGHT_DAY = (9.0, 16.0)             # 昼光で 30% に置換する時間帯
LIGHT_DAY_DIM = 0.3
FOOT_LM = 1100.0                    # 足元灯 lm（22〜6 時 30%）
FOOT_DIM = 0.3
GUEST_ROOMS = ["居室B", "居室C"]    # 来客時に 19〜23 時点灯

# 家電・調理・ジム・シアター。events＝[(kWh, 開始h, 終了h)]、const_kw＝常時 kW。【仮定】5.2
APPLIANCES = [
    dict(name="冷蔵庫", group="appliance", const_kw=0.05),
    dict(name="温水洗浄便座 2 台", group="appliance", const_kw=0.03),
    dict(name="待機電力（家電・DALI/KNX 電源・スクリーン）", group="appliance", const_kw=0.06, standby=True),
    dict(name="IH 調理", group="appliance", guest=1.5,
         weekday=[(0.4, 7, 8.5), (0.5, 11.5, 12.5), (1.1, 17.5, 19.5)], holiday=[(0.4, 7, 8.5), (0.5, 11.5, 12.5), (1.1, 17.5, 19.5)]),
    dict(name="炊飯・レンジ・ケトル", group="appliance", guest=1.5,
         weekday=[(0.24, 7, 8.5), (0.36, 17.5, 19.5)], holiday=[(0.24, 7, 8.5), (0.36, 17.5, 19.5)]),
    dict(name="食洗機", group="appliance", guest=1.5, weekday=[(0.8, 20.5, 22)], holiday=[(1.0, 20.5, 22)]),
    dict(name="洗濯乾燥（HP）", group="appliance", guest=1.5, weekday=[(0.8, 10, 13)], holiday=[(1.0, 10, 13)]),
    dict(name="ドライヤー", group="appliance", weekday=[(0.15, 21, 22.5)], holiday=[(0.15, 21, 22.5)]),
    dict(name="大人の私用 PC・タブレット（日中）", group="appliance", weekday=[(0.50, 10, 16)], holiday=[(0.30, 19, 22)]),
    dict(name="子の学習端末", group="appliance", weekday=[(0.10, 17, 20)], holiday=[(0.10, 17, 20)]),
    dict(name="TV・LD の AV", group="appliance", weekday=[(0.30, 12.5, 15), (0.36, 19, 22)], holiday=[(0.30, 7, 9), (0.30, 19, 22)]),
    dict(name="端末の充電", group="appliance", weekday=[(0.15, 0, 6)], holiday=[(0.15, 0, 6)]),
    dict(name="掃除ロボ 2 台（充電）", group="appliance", weekday=[(0.10, 10, 12)], holiday=[(0.10, 13, 17)]),
    dict(name="RO 浄水器ポンプ", group="appliance", const_kw=0.05 / 24),
    dict(name="ジム: トレッドミル（走行）", group="gym", weekday=[(0.5, 7, 7.75), (0.5, 17, 17.75)], holiday=[(1.0, 8, 9.5)]),
    dict(name="ジム: 送風・音響", group="gym", weekday=[(0.06, 7, 7.75), (0.06, 17, 17.75)], holiday=[(0.12, 8, 9.5)], const_kw=0.01),
    dict(name="シアター（0.70kW）", group="theater", theater=True, weekday=[(0.7, 14, 15), (0.7, 20, 21)], holiday=[(0.7, 10, 11), (1.75, 19.5, 22)], const_kw=0.015),
]
GUEST_THEATER = (1.4, 22.0, 24.0)   # 来客: シアター +2h（0.70kW）
STANDBY_KW = 0.04                   # 防犯・待機・排水ポンプ（センサー・警備端末・門扉／インターホン待機・外構照明・排水ポンプ待機）
VENT_KW = 0.24                      # 全熱交換換気 2 系統（120W×2・常時）

# ネットワーク（W、常時）【仮定】5.3。ap_n・cam_n は spec から数える
NETWORK = {
    "standard": dict(ap_w=12, ap_off=0, cam_w=5, cam_off=0, intercom=5, poe_sw=35, wired_sw=40, misc=[20, 7, 8, 20, 8, 15]),
    "eco": dict(ap_w=8, ap_off=4, cam_w=5, cam_off=0, intercom=5, poe_sw=30, wired_sw=15, misc=[15, 7, 8, 15, 8, 10]),
    "degraded": dict(ap_w=10, ap_n=4, cam_w=5, cam_n=4, intercom=5, poe_sw=25, wired_sw=0, misc=[15, 7, 8, 15, 8, 10]),
}
POE_EFF = 0.90

# 通信量 GB/月（標準）【仮定】5.3
DATA_GB = dict(stream_gb_h=10.0, stream_share=0.6, hd_gb_h=3.0, hd_h_day=3.5, conf_gb_h=1.5, conf_h_weekday=0.0,
               browse_gb_person_day=0.7, persons=3, update_gb=40.0, backup_up_gb=30.0, iot_gb=5.0,
               conf_up=0.25, browse_up=0.1, iot_up=0.6, peak_mbps=[25, 10, 4, 20, 30])

# 水（L/日）【仮定】4.1
WATER = dict(toilet_l_person=20.2, toilet_presence_weekday=dict(A=1.0, B=1.0, C=0.5), toilet_presence_holiday=0.85,
             bath_l=180.0, bath_c=42.0, shower_lpm=8.5, shower_c=40.0, gym_shower_min=4.0, gym_shower_times=dict(weekday=2.0, holiday=2.0),
             wash=dict(l=36.0, hot=21.0, c=38.0), kitchen=dict(weekday=(50.0, 38.0), holiday=(50.0, 38.0), c=38.0),
             dish=dict(weekday=14.0, holiday=14.0), ro=18.0, laundry=dict(weekday=48.0, holiday=60.0), robot=4.0, other=10.0,
             hum_kwh_per_l=0.68)
GUEST_WATER = 5.0 / 3.0

# 単価（2026 年実質・税込・【標準仮定値】）
PRICES = dict(kwh_yen=35.0, base_kva_yen=312.0, optical_yen=5720.0, sim_yen=1100.0, optical_10g_yen=6930.0,
              two_contract=dict(power_kw=6.0, power_yen_kw=1100.0, lighting_kva=6.0))
WATER_TARIFF = dict(base=1606.0, tiers=[(5, 0.0), (10, 24.0), (20, 141.0), (30, 179.0), (None, 222.0)])
SEWER_TARIFF = dict(base=616.0, tiers=[(8, 0.0), (20, 121.0), (30, 150.0), (None, 180.0)])

# 契約（瞬時の同時使用、冬の夕方 18:30）【仮定】5.4 — (名称, 設備容量 kW, 同時使用 kW)
CONTRACT = dict(rows=[("IH（3 口）", 5.8, 4.0), ("全館空調 2 系統（暖房・起動時）", 2.5, 2.5), ("全館調湿（加湿）", 0.6, 0.6),
                      ("電子レンジ・ケトル", 1.3, 1.3), ("照明", 1.8, 1.0), ("ネットワーク・待機・冷蔵庫・換気", 0.8, 0.8),
                      ("HP 給湯（昼沸き上げ・夕方は EMS で停止）", 1.5, 0.0), ("洗濯乾燥", 1.3, 0.0), ("食洗機（20:30 以降）", 1.3, 0.4),
                      ("トレッドミル", 2.0, 0.0), ("シアター", 0.7, 0.0), ("ドライヤー", 1.2, 0.0)], margin=1.10)

# 消耗品 円/年【仮定】5.5
CONSUMABLES = dict(
    facility=[("全熱交換 給気フィルタ ePM1 70%（2 系統）", "年 1", 24000), ("全熱交換 排気・プレフィルタ（2 系統）", "年 1", 6000),
              ("全館調湿ユニット MC-2 のフィルタ", "年 1", 8000), ("全館浄水 MC-8 のカートリッジ", "年 2", 16000),
              ("RO 浄水器 前処理フィルタ（年 1、8,000）＋RO 膜（3 年、18,000）", "", 14000),
              ("掃除ロボ 2 台（紙パック・モップ・ブラシ・フィルタ）", "", 24000), ("レンジフード・浴室・ランドリーの換気フィルタ", "", 5000),
              ("足元灯の内蔵電池・センサーの電池", "", 3000)],
    life=[("トイレットペーパー 144 ロール（4 ロール/人・月）", "", 7200), ("ティッシュ", "", 6000), ("洗濯洗剤・柔軟剤", "", 12000),
          ("食洗洗剤", "", 6000), ("台所・浴室・トイレ洗剤", "", 8000), ("ゴミ袋", "", 4000)])

# 蓄電池（既存 spec battery の値は ctx から読む。ここは停電の D′ の置換値）
OUTAGE = dict(sec_ratio=0.3, ev_kwh_day=5.0)

# 感度シナリオ（標準パラメータの上書き）【仮定】7 章
SCENARIOS = {
    "S": dict(label="標準"),
    "E": dict(label="省エネ", network="eco", shower_add=-1, bath_mult=0.8, theater_mult=0.5, light_mult=0.8, hvac_mult=0.9, standby_mult=0.7),
    "G": dict(label="来客（月 4 日の休日に 2 名追加）", guests=True),
    "H": dict(label="猛暑（6〜9 月 +2.0℃）", t_add={6: 2.0, 7: 2.0, 8: 2.0, 9: 2.0}, shower_add=1, pv_mult=0.98),
    "W": dict(label="厳冬（12〜2 月 −2.5℃）", t_add={12: -2.5, 1: -2.5, 2: -2.5}, supply_add={12: -1.5, 1: -1.5, 2: -1.5},
              sunshine={12: 0.35, 1: 0.35, 2: 0.35}),
    "X": dict(label="高負荷の重ね合わせ（G＋H＋W）", merge=["G", "H", "W"]),
    "V": dict(label="参考: 将来 EV 5kWh/日（10〜15 時）", ev=True),
    "B": dict(label="参考: 蓄電池 寿命末期（band 9.24kWh）", eol=True),
}

# 世帯の上書き前（仕様書 v6.2 の世帯・休日 120 日）の初回実測。比較表用の固定値（再現は不要）
OLD_HOUSEHOLD = dict(demand=18662, grid=10670, self=7992, curtail=2547, water=221.8, hw_heat=5427, hot_water=1804, light=1158, appliance=3222,
                     gym=412, theater=597, data_gb=728, total_yen=557904)
OLD_NAMES = [("demand", "電力需要 kWh"), ("grid", "買電 kWh"), ("self", "自家消費 kWh"), ("curtail", "出力抑制 kWh"), ("water", "上水 m³"), ("hw_heat", "給湯熱量 kWh_th"),
             ("hot_water", "給湯の電力 kWh"), ("light", "照明 kWh"), ("appliance", "家電・調理 kWh"), ("gym", "ジム kWh"), ("theater", "シアター kWh"),
             ("data_gb", "通信 GB/月"), ("total_yen", "ライフライン計 円/年")]

# 予測（仕様書 3.1）: key → (予測, 下限, 上限)。受入の目安。実測を正とし、差は 69.8 に記録。
# 世帯をユーザー指示（大人 2 名は仕事なし＝平日も日中在宅）に上書きしたため、仕様の幅（在宅勤務 1・通勤 1 の世帯）から外れた項目は、
# 仕様 10.1-7 の許可により幅を実測±10% に更新する（下の BAND_UPDATED。原因は 69.8）。試験は更新後の幅で判定し、仕様の幅との関係も表に出す。
BAND_UPDATED = {"demand": (17400, 21300), "grid": (10100, 12300), "light": (1150, 1440), "appliance": (3050, 3750), "gym": (440, 550),
                "theater": (730, 900), "data_gb": (850, 1050)}
PREDICT = {
    "demand": ("電力需要 kWh/年", 17700, 16800, 18800), "heat": ("暖房 kWh/年", 2907, 2907 * 0.995, 2907 * 1.005),
    "cool": ("冷房・除湿 kWh/年", 1576, 1576 * 0.995, 1576 * 1.005), "hum": ("加湿 kWh/年", 1002, 1002 * 0.995, 1002 * 1.005),
    "vent": ("換気 kWh/年", 2102, 2102 * 0.995, 2102 * 1.005), "hot_water": ("給湯（電力） kWh/年", 1700, 1450, 1950),
    "light": ("照明 kWh/年", 900, 700, 1150), "appliance": ("家電・調理 kWh/年", 2800, 2300, 3300),
    "gym": ("ジム kWh/年", 320, 200, 450), "theater": ("シアター kWh/年", 600, 450, 750),
    "network": ("ネットワーク kWh/年", 3530, 3000, 4000), "standby": ("防犯・待機 kWh/年", 350, 300, 450),
    "pv": ("PV 発電 kWh/年", 10644, 10644 * 0.995, 10644 * 1.005), "self": ("自家消費 kWh/年", 7750, 7200, 8300),
    "curtail": ("出力抑制 kWh/年", 2800, 2300, 3300), "grid": ("買電 kWh/年", 9900, 9100, 10800),
    "sc_rate": ("自家消費率 %", 73, 68, 78), "ss_rate": ("自給率 %", 44, 39, 49),
    "peak_kw": ("30 分平均の最大負荷 kW", 5.7, 4.5, 7.0), "water": ("上水 m³/年", 215, 195, 235),
    "hw_heat": ("給湯熱量 kWh_th/年", 5300, 4700, 5900), "data_gb": ("通信量 GB/月", 650, 450, 850),
    "total_yen": ("ライフライン計 円/年", 528000, 480000, 580000),
}


# ------------------------------------------------------------------ 配列の道具
def window(a: float, b: float) -> np.ndarray:
    """[a, b) 時が各コマ（30 分）に占める割合（0〜1）。"""
    lo = np.arange(N) * STEP
    return np.clip(np.minimum(lo + STEP, b) - np.maximum(lo, a), 0.0, None) / STEP


def mask(windows) -> np.ndarray:
    m = np.zeros(N)
    for a, b in windows:
        m += window(a, b)
    return np.clip(m, 0.0, 1.0)


def events_kw(events) -> np.ndarray:
    """[(kWh, 開始h, 終了h)] → kW の配列（窓の中で一様）。"""
    p = np.zeros(N)
    for e, a, b in events:
        p += e / (b - a) * window(a, b)
    return p


def shape(fn) -> np.ndarray:
    """形 s（Σ s×STEP = 1）。fn(t) は 1 コマの中央の時刻 t の重み。"""
    w = np.array([fn(j * STEP + STEP / 2) for j in range(N)], dtype=float)
    return w / (w.sum() * STEP)


def _shapes() -> dict:
    lo, hi = HW_WINDOW
    return dict(
        flat=shape(lambda t: 1.0), midday=shape(lambda t: 1.0 if lo <= t < hi else 0.0),
        heat=shape(lambda t: 1.0 + 0.25 * math.cos(2 * math.pi * (t - 5) / 24)),
        cool=shape(lambda t: 0.4 + 0.6 * max(0.0, math.sin(math.pi * (t - 8) / 12)) if 8 <= t < 20 else 0.4))


SHAPES = _shapes()


# ------------------------------------------------------------------ 文脈（1 回だけ計算）
def context(root=None) -> dict:
    root = Path(root) if root else ROOT
    h = House(root)
    hl = PF.heat_load(h)
    en = PF.energy(h, hl)
    bei = PF.bei_estimate(h, hl, en)
    bs = PF.battery_sizing(h, en)
    its = FN.items(h)
    lns = LT.lines(h, its)
    dls = LT.downlights(h, its, lns)
    eff = h.spec["lighting"]["efficacy_lm_per_w"]
    room_w: dict[str, float] = {}
    for l in lns:
        room_w[l["room"]] = room_w.get(l["room"], 0.0) + l["L"] / 1000 * l["lm_per_m"] / eff
    for d in dls:
        room_w[d["room"]] = room_w.get(d["room"], 0.0) + h.spec["lighting"]["downlight"]["max_lm"] / eff
    # PV: 月の代表日の面日射（晴・曇）と、年合計を energy()["cp_gen"] に合わせる係数 k（self_consumption と同じ式）
    irr, tot = {}, 0.0
    for m in range(1, 13):
        c, cl = SS.day_irradiance(m, 3, h.facade_az, STEP)
        irr[m] = (np.array(c), np.array(cl))
        tot += (SS.SUNSHINE * sum(c) + (1 - SS.SUNSHINE) * sum(cl)) * STEP * MONTH_DAYS[m - 1]
    k = en["cp_gen"] / en["cp_kwp"] / tot
    return dict(h=h, hl=hl, en=en, bei=bei, bs=bs, spec=h.spec, room_w=room_w, foot_w=FOOT_LM / eff, irr=irr, k=k,
                cp_kwp=en["cp_kwp"], cp_gen=en["cp_gen"], _sc_existing=None)


def existing_self_consumption(ctx) -> dict:
    if ctx["_sc_existing"] is None:
        ctx["_sc_existing"] = PF.self_consumption(ctx["h"], ctx["en"], ctx["bs"])
    return ctx["_sc_existing"]


# ------------------------------------------------------------------ PV と蓄電池
def pv_profile(ctx, m: int):
    """(晴天, 曇天) の PV kW（30 分ごと、48 コマ）。カーポートのみ。"""
    c, cl = ctx["irr"][m]
    f = ctx["k"] * ctx["cp_kwp"]
    return c * f, cl * f


def dispatch(P, L, band, eff, pcs_kw, margin, step=STEP, passes=3) -> dict:
    """performance.self_consumption の内側ループと同一の規則（逆潮流なし・受電点マージン・蓄電は band まで・PCS 上限・SOC は日ごとの定常）。
    余剰コマ: 受電点で margin kW（≦負荷）を買い、残りを蓄電、さらに残りを出力抑制。不足コマ: 蓄電池から放電（効率 eff）、残りを買電。"""
    P = np.asarray(P, dtype=float)
    L = np.asarray(L, dtype=float)
    n = len(L)
    soc = 0.0
    for _ in range(passes):
        soc0 = soc
        direct_kw, batt_kw, charge_kw, grid_kw, curt_kw, soc_t = (np.zeros(n) for _ in range(6))
        for j in range(n):
            net = (P[j] - L[j]) * step
            if net >= 0:
                mg = min(margin, L[j]) * step
                grid_kw[j] = mg / step
                net += mg
                direct_kw[j] = L[j] - mg / step
                ch = min(net, band - soc, pcs_kw * step)
                soc += ch
                charge_kw[j] = ch / step
                curt_kw[j] = (net - ch) / step
            else:
                direct_kw[j] = P[j]
                need = -net
                dis = min(need, soc * eff, pcs_kw * step)
                soc -= dis / eff
                batt_kw[j] = dis / step
                grid_kw[j] = (need - dis) / step
            soc_t[j] = soc
    out = dict(direct_kw=direct_kw, batt_kw=batt_kw, charge_kw=charge_kw, grid_kw=grid_kw, curtail_kw=curt_kw, soc_t=soc_t, soc0=soc0, soc=soc)
    for key in ("direct", "batt", "charge", "grid", "curtail"):
        out[key] = float(out[key + "_kw"].sum() * step)
    return out


def _legacy_load_day(en, ps, m, shapes_l):
    """performance.self_consumption の既存の負荷（energy() の項目と既存の形）。replicate_existing の検算用。"""
    D = MONTH_DAYS
    tm = ps["t_month"]
    hdd = [max(0, 19 - t) * d for t, d in zip(tm, D)]
    cdd = [max(0, t - 20) * d for t, d in zip(tm, D)]
    it = dict(en["items"])
    i = m - 1
    s = shapes_l
    eH = it["暖房（ヒートポンプ SCOP 3.5）"] * hdd[i] / sum(hdd) / D[i]
    eHum = it["加湿（ヒートポンプ式 COP 3.0）"] * hdd[i] / sum(hdd) / D[i]
    eC = it["冷房・除湿（SEER 4.0）"] * cdd[i] / sum(cdd) / D[i]
    shift = ps["heat_shift"]
    comp = [(eH * (1 - shift), s["heat"]), (eH * shift, s["midday"]), (eHum, s["heat"]), (eC, s["cool"]),
            (it["全熱交換換気 2系統（120W×2・常時）"] / 365, s["flat"]), (it["排水ポンプ待機・防犯設備（常時100W）"] / 365, s["flat"]),
            (it["給湯（ヒートポンプ給湯機・4人）"] / 365, s["midday"]), (it["照明（LED 2W/m²・1日4時間）"] / 365, s["light"]),
            (it["家電・調理（IH）"] / 365, s["appl"]), (it["ジム機器（トレッドミル2台ほか）"] / 365, s["gym"]), (it["シアター"] / 365, s["theater"])]
    return sum(e * sh for e, sh in comp)


def replicate_existing(ctx) -> dict:
    """既存の負荷と形で dispatch() を回した年合計（self_consumption の grid・self・curtail の再現。2.3 の検算用）。"""
    h, en = ctx["h"], ctx["en"]
    ps, b = h.spec["pv_self"], h.spec["battery"]
    lo, hi = ps["day_window"]
    s = dict(SHAPES)
    s["midday"] = shape(lambda t: 1.0 if lo <= t < hi else 0.0)
    s["light"] = shape(lambda t: 1.0 if (17 <= t < 23 or 6 <= t < 8) else 0.0)
    s["appl"] = shape(lambda t: 0.2 / 2 if 7 <= t < 9 else 0.2 / 2 if 11 <= t < 13 else 0.45 / 4 if 17 <= t < 21 else 0.15 / 16)
    s["gym"] = shape(lambda t: 1.0 if (7 <= t < 8 or 18 <= t < 19) else 0.0)
    s["theater"] = shape(lambda t: 1.0 if 19 <= t < 23 else 0.0)
    band = max(0.0, b["nominal_kwh"] * b["dod"] - b["reserve_kwh"])
    tot = dict(gen=0.0, load=0.0, direct=0.0, batt=0.0, curtail=0.0, grid=0.0)
    for m in range(1, 13):
        L = _legacy_load_day(en, ps, m, s)
        for w, P in zip((SS.SUNSHINE, 1 - SS.SUNSHINE), pv_profile(ctx, m)):
            r = dispatch(P, L, band, b["eff"], ps["pcs_kw"]["battery"], ps["grid_margin_kw"])
            n = MONTH_DAYS[m - 1] * w
            for kk in ("direct", "batt", "curtail", "grid"):
                tot[kk] += r[kk] * n
            tot["gen"] += float(P.sum() * STEP) * n
            tot["load"] += float(L.sum() * STEP) * n
    tot["self"] = tot["direct"] + tot["batt"]
    return tot


# ------------------------------------------------------------------ 生活・設備
def presence(day: str) -> np.ndarray:
    """在宅・起床中の人数（48 コマ）。"""
    cnt = np.zeros(N)
    for p in PERSONS.values():
        d = p[day]
        v = window(d["wake"], d["sleep"])
        for a, b in d["away"]:
            v = v - window(a, b)
        cnt += np.clip(v, 0.0, 1.0)
    return cnt


def scenario_params(sc="S") -> dict:
    """シナリオ ID（または上書き dict）→ 合成した上書き。merge は順に重ねる。"""
    if isinstance(sc, dict):
        base = dict(sc)
    else:
        base = dict(SCENARIOS[sc])
    merged: dict = {}
    for k in base.get("merge", []):
        sub = scenario_params(k)
        for kk, vv in sub.items():
            if kk in ("t_add", "supply_add", "sunshine"):
                merged.setdefault(kk, {}).update(vv)
            elif kk in ("label", "merge"):
                continue
            elif kk == "shower_add":
                merged[kk] = merged.get(kk, 0) + vv
            else:
                merged[kk] = vv
    for kk, vv in base.items():
        if kk == "merge":
            continue
        merged[kk] = vv
    return merged


def network_kw(mode="standard", ctx=None, spec=None) -> float:
    """ネットワーク機器の電力 kW（常時）。AP・カメラの台数は spec から数える。"""
    spec = spec or (ctx["spec"] if ctx else House(ROOT).spec)
    n_ap = len(spec["wifi"]["aps"])
    n_cam = len(spec["security"]["cameras"])
    c = NETWORK[mode]
    ap = c.get("ap_n", n_ap - c.get("ap_off", 0))
    cam = c.get("cam_n", n_cam - c.get("cam_off", 0))
    w = (ap * c["ap_w"] + cam * c["cam_w"] + c["intercom"]) / POE_EFF + c["poe_sw"] + c["wired_sw"] + sum(c["misc"])
    return w / 1000.0


def network_breakdown(ctx) -> list:
    """5.3 の機器表（標準・省エネ・縮退の W）。"""
    spec = ctx["spec"]
    n_ap, n_cam = len(spec["wifi"]["aps"]), len(spec["security"]["cameras"])
    rows = []
    for key, name in (("standard", "標準"), ("eco", "省エネ"), ("degraded", "停電時の縮退（D′）")):
        c = NETWORK[key]
        ap = c.get("ap_n", n_ap - c.get("ap_off", 0))
        cam = c.get("cam_n", n_cam - c.get("cam_off", 0))
        rows.append(dict(mode=key, name=name, ap_n=ap, ap_w=ap * c["ap_w"], cam_n=cam, cam_w=cam * c["cam_w"], intercom=c["intercom"],
                         poe_loss=(ap * c["ap_w"] + cam * c["cam_w"] + c["intercom"]) * (1 / POE_EFF - 1), poe_sw=c["poe_sw"],
                         wired_sw=c["wired_sw"], misc=sum(c["misc"]), total_w=network_kw(key, ctx) * 1000))
    return rows


def _light_dim(ctx, room, j):
    return LT.channels(ctx["spec"], j * STEP + STEP / 2, room)["L"][1] / 100.0


def light_profile(ctx, day: str, sc=None) -> np.ndarray:
    """照明 kW（48 コマ）。室ごとの設置 W × 使用時間窓 × 調光率（昼光置換・最低調光）＋足元灯。"""
    p = sc or {}
    total = np.zeros(N)
    pres = presence(day)
    for gname, g in LIGHT_SCHED.items():
        W = sum(ctx["room_w"].get(r, 0.0) for r in g["rooms"]) * g.get("factor", 1.0)
        if W <= 0:
            continue
        use = np.clip(pres, 0, 1) if g.get("presence") else mask(g.get(day, []))
        if gname == "シアター" and p.get("guests_now"):
            use = np.clip(use + window(22, 24), 0, 1)
        if g.get("full"):
            dim = np.ones(N)
        else:
            room = g["rooms"][0]
            dim = np.array([_light_dim(ctx, room if not g.get("presence") else "廊下", j) for j in range(N)])
            if g.get("day"):
                dim = np.where(window(*LIGHT_DAY) >= 1, LIGHT_DAY_DIM, dim)
            if "minimum" in g:
                dim = np.maximum(dim, g["minimum"])
        total += W * use * dim / 1000.0
    if p.get("guests_now"):
        for r in GUEST_ROOMS:
            W = ctx["room_w"].get(r, 0.0)
            use = window(19, 23)
            dim = np.array([_light_dim(ctx, r, j) for j in range(N)])
            total += W * use * np.maximum(dim, 0.2) / 1000.0
    foot = ctx["foot_w"] * FOOT_DIM / 1000.0 * np.clip(window(22, 24) + window(0, 6), 0, 1)
    return (total + foot) * p.get("light_mult", 1.0)


def _appliance_kw(ctx, day: str, sc: dict, group: str) -> np.ndarray:
    p = np.zeros(N)
    guests = bool(sc.get("guests_now"))
    for a in APPLIANCES:
        if a["group"] != group:
            continue
        ev = list(a.get(day, []))
        mult = 1.0
        if a.get("guest") and guests:
            mult *= a["guest"]
        if a.get("theater"):
            mult *= sc.get("theater_mult", 1.0)
            if guests:
                ev = ev + [GUEST_THEATER]
        p += events_kw(ev) * mult
        if a.get("const_kw"):
            p += a["const_kw"] * (sc.get("standby_mult", 1.0) if a.get("standby") else 1.0)
    return p


# ------------------------------------------------------------------ 水・給湯
def water_day(m: int, day: str, sc=None) -> list:
    """1 日の水の用途別 [dict(use, L, hot, c)]（上水 L/日、温水分 L、使用温度 ℃）。加湿は別（humidifier_l）。"""
    sc = sc or {}
    i = m - 1
    W = WATER
    guest = GUEST_WATER if sc.get("guests_now") else 1.0
    g15 = 1.5 if sc.get("guests_now") else 1.0
    if day == "weekday":
        toilet = W["toilet_l_person"] * sum(W["toilet_presence_weekday"].values())
    else:
        toilet = W["toilet_l_person"] * 3 * W["toilet_presence_holiday"]
    smin = max(0.0, SHOWER_MIN[i] + sc.get("shower_add", 0))
    bath = W["bath_l"] * BATH_RATE[i] * sc.get("bath_mult", 1.0)
    shower = 3 * W["shower_lpm"] * smin * guest
    gym = W["gym_shower_times"][day] * W["gym_shower_min"] * W["shower_lpm"]
    k = W["kitchen"][day]
    rows = [
        dict(use="トイレ", L=toilet * guest, hot=0.0, c=0.0),
        dict(use="浴槽 湯はり", L=bath, hot=bath, c=W["bath_c"]),
        dict(use="シャワー", L=shower, hot=shower, c=W["shower_c"]),
        dict(use="ジム後シャワー", L=gym, hot=gym, c=W["shower_c"]),
        dict(use="洗面", L=W["wash"]["l"] * guest, hot=W["wash"]["hot"] * guest, c=W["wash"]["c"]),
        dict(use="キッチン（手洗い）", L=k[0] * guest, hot=k[1] * guest, c=W["kitchen"]["c"]),
        dict(use="食洗機", L=W["dish"][day] * g15, hot=0.0, c=0.0),
        dict(use="RO 浄水器（飲用・調理・濃縮排水）", L=W["ro"], hot=0.0, c=0.0),
        dict(use="洗濯乾燥", L=W["laundry"][day] * g15, hot=0.0, c=0.0),
        dict(use="掃除ロボ（水拭き）", L=W["robot"], hot=0.0, c=0.0),
        dict(use="掃除・その他", L=W["other"], hot=0.0, c=0.0),
    ]
    return rows


def hot_water_heat(m: int, day: str, sc=None, t_supply=None) -> float:
    """給湯熱量 kWh_th/日 ＝ Σ 湯量×1.163×(使用温度−給水温度)/1000 ×1.10 ＋ 保温 1.0。"""
    ts = T_SUPPLY[m - 1] if t_supply is None else t_supply
    q = sum(r["hot"] * WH * (r["c"] - ts) / 1000.0 for r in water_day(m, day, sc))
    return q * HW_LOSS + HW_KEEP


def hw_cop(t_out: float) -> float:
    return min(4.5, max(2.5, HW_COP * (1 + 0.02 * (t_out - 16))))


def tier_cost(v: float, tariff: dict) -> float:
    """基本料金＋段階料金（各段の増分に単価。第 1 段までは基本料金に含む）。"""
    cost, lo = tariff["base"], 0.0
    for hi, rate in tariff["tiers"]:
        top = v if hi is None else min(v, hi)
        if top > lo:
            cost += (top - lo) * rate
        if hi is None or v <= hi:
            break
        lo = hi
    return cost


def data_gb(spec_days=None) -> dict:
    """通信量 GB/月（標準、年平均）と同時帯域 Mbps。"""
    d = DATA_GB
    nw = 365 - HOLIDAYS
    th = {k: sum(x[0] for a in APPLIANCES if a.get("theater") for x in a.get(k, [])) / 0.7 for k in DAYTYPES}     # 使用時間 h/日（0.70kW）
    stream = (nw * th["weekday"] + HOLIDAYS * th["holiday"]) * d["stream_gb_h"] * d["stream_share"] / 12
    hd = d["hd_gb_h"] * d["hd_h_day"] * 365 / 12
    conf = d["conf_gb_h"] * d["conf_h_weekday"] * nw / 12
    browse = d["persons"] * d["browse_gb_person_day"] * 365 / 12
    parts = [("シアター 4K ストリーミング", stream, 0.0), ("ほかの動画（HD）", hd, 0.0), ("オンライン会議（在宅勤務なし・標準は 0）", conf, d["conf_up"]),
             ("ブラウジング・SNS・音楽", browse, d["browse_up"]), ("OS・ゲーム・アプリの更新", d["update_gb"], 0.0),
             ("クラウドバックアップ（上り）", d["backup_up_gb"], 1.0), ("IoT・HEMS・カメラ通知", d["iot_gb"], d["iot_up"])]
    rows = [dict(use=n, gb=g, up=g * u, down=g * (1 - u)) for n, g, u in parts]
    total = sum(r["gb"] for r in rows)
    return dict(rows=rows, total=total, up=sum(r["up"] for r in rows), down=sum(r["down"] for r in rows), peak_mbps=sum(d["peak_mbps"]))


# ------------------------------------------------------------------ 負荷
def humidifier_l(ctx, m: int, p: dict) -> float:
    """加湿の給水 L/日（hum_kwh ÷ 0.68 を HDD で月に配る）。"""
    t = _t_month(ctx, p)
    hdd0 = sum(max(0, 19 - x) * d for x, d in zip(ctx["spec"]["pv_self"]["t_month"], MONTH_DAYS))
    hdd = max(0, 19 - t[m - 1]) * MONTH_DAYS[m - 1]
    return ctx["hl"]["hum_kwh"] / WATER["hum_kwh_per_l"] * p.get("hvac_mult", 1.0) * hdd / hdd0 / MONTH_DAYS[m - 1]


def _t_month(ctx, p) -> list:
    tm = list(ctx["spec"]["pv_self"]["t_month"])
    for mo, dt in p.get("t_add", {}).items():
        tm[mo - 1] += dt
    return tm


def _supply(p) -> list:
    ts = list(T_SUPPLY)
    for mo, dt in p.get("supply_add", {}).items():
        ts[mo - 1] += dt
    return ts


def load_profile(ctx, m: int, day: str, sc=None) -> dict:
    """項目名 → np.ndarray(48) kW。day は weekday|holiday|guest（guest は休日＋来客）。"""
    p = scenario_params(sc) if isinstance(sc, str) else dict(sc or {})
    if day == "guest":
        base_day, p = "holiday", dict(p, guests_now=True)
    else:
        base_day = day
    i = m - 1
    D = MONTH_DAYS
    base_t = ctx["spec"]["pv_self"]["t_month"]
    t_new = _t_month(ctx, p)
    hdd0 = sum(max(0, 19 - t) * d for t, d in zip(base_t, D))
    cdd0 = sum(max(0, t - 20) * d for t, d in zip(base_t, D))
    hdd = max(0, 19 - t_new[i]) * D[i]
    cdd = max(0, t_new[i] - 20) * D[i]
    hv = p.get("hvac_mult", 1.0)
    bei = ctx["bei"]
    e_heat = bei["heat_kwh_tb"] / 3.5 * hv * hdd / hdd0 / D[i]
    e_cool = bei["cool_kwh_tb"] / 4.0 * hv * cdd / cdd0 / D[i]
    e_hum = ctx["hl"]["hum_kwh"] / 3.0 * hv * hdd / hdd0 / D[i]
    shift = ctx["spec"]["pv_self"]["heat_shift"]
    S = SHAPES
    q = hot_water_heat(m, base_day, p, _supply(p)[i])
    cop = hw_cop(t_new[i])
    items = {
        "heat": e_heat * (1 - shift) * S["heat"] + e_heat * shift * S["midday"],
        "cool": e_cool * S["cool"],
        "hum": e_hum * S["heat"],
        "vent": np.full(N, VENT_KW),
        "hot_water": q / cop * S["midday"],
        "light": light_profile(ctx, base_day, p),
        "appliance": _appliance_kw(ctx, base_day, p, "appliance"),
        "gym": _appliance_kw(ctx, base_day, p, "gym"),
        "theater": _appliance_kw(ctx, base_day, p, "theater"),
        "network": np.full(N, network_kw(p.get("network", "standard"), ctx)),
        "standby": np.full(N, STANDBY_KW * p.get("standby_mult", 1.0)),
    }
    if p.get("ev"):
        items["ev"] = OUTAGE["ev_kwh_day"] * S["midday"]
    return items


# ------------------------------------------------------------------ 年間シミュレーション
def day_counts(m: int, p: dict) -> dict:
    D = MONTH_DAYS[m - 1]
    nh = D * HOLIDAYS / 365
    ng = min(4.0, nh) if p.get("guests") else 0.0
    return dict(weekday=D - nh, holiday=nh - ng, guest=ng)


def simulate(sc="S", ctx=None, eol=False) -> dict:
    ctx = ctx or context()
    p = scenario_params(sc)
    eol = eol or bool(p.get("eol"))
    spec = ctx["spec"]
    b = spec["battery"]
    ps = spec["pv_self"]
    band = max(0.0, b["nominal_kwh"] * b["dod"] * (b["soh_eol"] if eol else 1.0) - b["reserve_kwh"])
    sunshine = {m: p.get("sunshine", {}).get(m, SS.SUNSHINE) for m in range(1, 13)}
    price = PRICES["kwh_yen"]
    items_year: dict[str, float] = {}
    months, hourly = [], []
    water_uses: dict[str, float] = {}
    water_l_day = {d: {} for d in DAYTYPES}
    hw_year = 0.0
    peak = dict(load=dict(kw=0.0), grid=dict(kw=0.0), water_day=dict(l=0.0), hw_day=dict(kwh_th=0.0))
    ann = dict(demand=0.0, pv=0.0, direct=0.0, batt=0.0, charge=0.0, curtail=0.0, grid=0.0)
    day_w = {d: 0.0 for d in DAYTYPES}
    for m in range(1, 13):
        cnt = day_counts(m, p)
        mm = dict(month=m, days=MONTH_DAYS[m - 1], demand=0.0, pv=0.0, direct=0.0, batt=0.0, charge=0.0, curtail=0.0, grid=0.0,
                  water_m3=0.0, hw_heat=0.0)
        mitems: dict[str, float] = {}
        hum_l = humidifier_l(ctx, m, p)
        hourly_m = {d: dict(demand=np.zeros(N), pv=np.zeros(N), grid=np.zeros(N), curtail=np.zeros(N), batt=np.zeros(N), n=0.0) for d in DAYTYPES}
        for day, n in cnt.items():
            if n <= 0:
                continue
            items = load_profile(ctx, m, day, p)
            L = sum(items.values())
            hd = "weekday" if day == "weekday" else "holiday"
            hm = hourly_m[hd]
            hm["n"] += n
            for k, v in items.items():
                e = float(v.sum() * STEP)
                mitems[k] = mitems.get(k, 0.0) + e * n
            mm["demand"] += float(L.sum() * STEP) * n
            hm["demand"] += L * n
            if L.max() > peak["load"]["kw"]:
                peak["load"] = dict(kw=float(L.max()), month=m, daytype=day, hour=float(L.argmax() * STEP))
            # 水・給湯
            wd = water_day(m, hd if day != "guest" else "holiday", dict(p, guests_now=(day == "guest")))
            tot_l = sum(r["L"] for r in wd) + hum_l
            mm["water_m3"] += tot_l / 1000.0 * n
            for r in wd:
                water_uses[r["use"]] = water_uses.get(r["use"], 0.0) + r["L"] / 1000.0 * n
            water_uses["全館調湿の加湿（給水式と仮定）"] = water_uses.get("全館調湿の加湿（給水式と仮定）", 0.0) + hum_l / 1000.0 * n
            if tot_l > peak["water_day"]["l"]:
                peak["water_day"] = dict(l=tot_l, month=m, daytype=day)
            qd = hot_water_heat(m, hd, dict(p, guests_now=(day == "guest")), _supply(p)[m - 1])
            mm["hw_heat"] += qd * n
            if qd > peak["hw_day"]["kwh_th"]:
                peak["hw_day"] = dict(kwh_th=qd, month=m, daytype=day)
            # PV と蓄電池
            for w_clear, P0, wk in ((sunshine[m], pv_profile(ctx, m)[0], "clear"), (1 - sunshine[m], pv_profile(ctx, m)[1], "cloudy")):
                P = P0 * p.get("pv_mult", 1.0)
                r = dispatch(P, L, band, b["eff"], ps["pcs_kw"]["battery"], ps["grid_margin_kw"])
                nn = n * w_clear
                for kk in ("direct", "batt", "charge", "curtail", "grid"):
                    mm[kk] += r[kk] * nn
                mm["pv"] += float(P.sum() * STEP) * nn
                hm["pv"] += P * nn
                hm["grid"] += r["grid_kw"] * nn
                hm["curtail"] += r["curtail_kw"] * nn
                hm["batt"] += (r["batt_kw"] - r["charge_kw"]) * nn
                if r["grid_kw"].max() > peak["grid"]["kw"]:
                    peak["grid"] = dict(kw=float(r["grid_kw"].max()), month=m, daytype=day, hour=float(r["grid_kw"].argmax() * STEP), weather=wk)
        for k, v in mitems.items():
            items_year[k] = items_year.get(k, 0.0) + v
        mm["items"] = mitems
        mm["self"] = mm["direct"] + mm["batt"]
        mm["hw_elec"] = mitems["hot_water"]
        hum_m3 = sum(cnt.values()) * hum_l / 1000.0
        mm["hum_m3"] = hum_m3
        months.append(mm)
        hh = {}
        for d in DAYTYPES:
            hm = hourly_m[d]
            nd = max(hm["n"], 1e-12)
            hh[d] = dict(n=hm["n"], **{k: (hm[k] / nd).reshape(24, 2).mean(axis=1) for k in ("demand", "pv", "grid", "curtail", "batt")})
        hourly.append(hh)
    for k in ("demand", "pv", "direct", "batt", "charge", "curtail", "grid"):
        ann[k] = sum(x[k] for x in months)
    ann["self"] = ann["direct"] + ann["batt"]
    ann["sc_rate"] = ann["self"] / ann["pv"] if ann["pv"] else 0.0
    ann["ss_rate"] = ann["self"] / ann["demand"]
    ann["water_m3"] = sum(x["water_m3"] for x in months)
    ann["hw_heat"] = sum(x["hw_heat"] for x in months)
    ann["hw_elec"] = items_year["hot_water"]
    gb = data_gb()
    ann["data_gb"] = gb["total"]
    # 水の用途別（標準の l/日 は 平日・休日 の年平均）
    water_tbl = _water_table(ctx, p)
    contract = contract_info()
    res = dict(sc=sc, params=p, eol=eol, band=band, annual=ann, items=items_year, months=months, hourly=hourly, water_uses=water_uses,
               water_months=[x["water_m3"] for x in months], water_table=water_tbl,
               hot_water=dict(annual_th=ann["hw_heat"], months_th=[x["hw_heat"] for x in months], elec=ann["hw_elec"],
                              l_day=_hot_l_day(p), peak=peak["hw_day"]),
               peak=peak, contract=contract, network=network_breakdown(ctx), data=gb)
    res["costs"] = costs(res)
    res["outage"] = outage(ctx, res)
    return res


def _hot_l_day(p) -> float:
    tot = 0.0
    for m in range(1, 13):
        cnt = day_counts(m, p)
        for day, n in cnt.items():
            if n > 0:
                hd = "weekday" if day == "weekday" else "holiday"
                tot += sum(r["hot"] for r in water_day(m, hd, dict(p, guests_now=(day == "guest")))) * n
    return tot / 365


def _water_table(ctx, p) -> list:
    """用途別（標準）: l_day_weekday・l_day_holiday（月の年平均）・m3_year・hot_share。"""
    rows = {}
    for m in range(1, 13):
        cnt = day_counts(m, p)
        hum = humidifier_l(ctx, m, p)
        for day, n in cnt.items():
            if n <= 0:
                continue
            hd = "weekday" if day == "weekday" else "holiday"
            for r in water_day(m, hd, dict(p, guests_now=(day == "guest"))):
                x = rows.setdefault(r["use"], dict(use=r["use"], wd=0.0, nwd=0.0, hd=0.0, nhd=0.0, m3=0.0, hot=0.0))
                x["wd" if hd == "weekday" else "hd"] += r["L"] * n
                x["nwd" if hd == "weekday" else "nhd"] += n
                x["m3"] += r["L"] * n / 1000.0
                x["hot"] += r["hot"] * n / 1000.0
            x = rows.setdefault("全館調湿の加湿（給水式と仮定）", dict(use="全館調湿の加湿（給水式と仮定）", wd=0.0, nwd=0.0, hd=0.0, nhd=0.0, m3=0.0, hot=0.0))
            for hd, nn in (("weekday", cnt["weekday"]), ("holiday", cnt["holiday"] + cnt["guest"])):
                x["wd" if hd == "weekday" else "hd"] += hum * nn
                x["nwd" if hd == "weekday" else "nhd"] += nn
            x["m3"] += hum * sum(cnt.values()) / 1000.0
    out = []
    for x in rows.values():
        out.append(dict(use=x["use"], l_day_weekday=x["wd"] / max(x["nwd"], 1e-12), l_day_holiday=x["hd"] / max(x["nhd"], 1e-12),
                        m3_year=x["m3"], hot_share=(x["hot"] / x["m3"] if x["m3"] else 0.0)))
    return out


def contract_info() -> dict:
    cap = sum(r[1] for r in CONTRACT["rows"])
    sim = sum(r[2] for r in CONTRACT["rows"])
    kva = math.ceil(sim * CONTRACT["margin"] - 1e-9)
    return dict(rows=CONTRACT["rows"], capacity_kw=cap, simultaneous_kw=sim, margin=CONTRACT["margin"], kva=kva, amp_200v=kva * 1000 / 200)


# ------------------------------------------------------------------ 費用・停電・比較
def costs(res) -> dict:
    pr = PRICES
    base_month = res["contract"]["kva"] * pr["base_kva_yen"]
    comm_month = pr["optical_yen"] + pr["sim_yen"]
    months = []
    for x in res["months"]:
        v = x["water_m3"]
        months.append(dict(month=x["month"], elec_yen=x["grid"] * pr["kwh_yen"] + base_month, water_yen=tier_cost(v, WATER_TARIFF),
                           sewer_yen=tier_cost(v, SEWER_TARIFF), comm_yen=comm_month))
    ann = {k: sum(x[k] for x in months) for k in ("elec_yen", "water_yen", "sewer_yen", "comm_yen")}
    total = sum(ann.values())
    demand, grid = res["annual"]["demand"], res["annual"]["grid"]
    tc = pr["two_contract"]
    two_base = (tc["power_kw"] * tc["power_yen_kw"] + tc["lighting_kva"] * pr["base_kva_yen"]) * 12
    return dict(months=months, annual=ann, total=total, base_year=base_month * 12, energy_yen=grid * pr["kwh_yen"],
                no_pv_elec=demand * pr["kwh_yen"] + base_month * 12, two_contract_base=two_base, two_contract_diff=two_base - base_month * 12,
                elec_30=grid * 30 + base_month * 12, elec_40=grid * 40 + base_month * 12,
                consumables_facility=sum(c[2] for c in CONSUMABLES["facility"]), consumables_life=sum(c[2] for c in CONSUMABLES["life"]))


def outage(ctx, res=None) -> dict:
    """6 章: 停電時の自立時間（日射ゼロ・寿命末期・低温、初日固定控除後）。D・C は battery_sizing の値を再掲。"""
    bs, b = ctx["bs"], ctx["spec"]["battery"]
    avail = b["nominal_kwh"] * bs["factor_cold"] - b["emergency_fixed_kwh"]
    d_items = dict(b["minimum_items"])
    rest = sum(v for n, v in b["minimum_items"] if not n.startswith("通信"))
    deg = network_kw("degraded", ctx)
    std = network_kw("standard", ctx)
    sec = STANDBY_KW * OUTAGE["sec_ratio"]
    l_d = bs["rows"]["D"]["kwh"]
    l_dp = rest + (deg + sec) * 24
    l_dpp = rest + (std + sec) * 24
    l_c = bs["rows"]["C"]["kwh"]
    pv_cloudy = bs["pv"]["carport"]["cloudy"]
    pv_avg = bs["pv"]["carport"]["avg"]
    ann_day = res["annual"]["demand"] / 365 if res else None
    cases = {"D": l_d, "Dp": l_dp, "Dpp": l_dpp, "C": l_c}
    if ann_day:
        cases["life"] = ann_day
    hours = {k: avail / v * 24 for k, v in cases.items()}
    return dict(avail_kwh=avail, kwh_day=cases, hours=hours, hours_bs=dict(D=bs["hours_no_sun"][("D", "eol_cold")], C=bs["hours_no_sun"][("C", "eol_cold")]),
                net_kw=dict(standard=std, degraded=deg), pv_avg=pv_avg, pv_cloudy=pv_cloudy,
                sunny_balance=pv_avg - l_dp, cloudy_days=(avail / (l_dp - pv_cloudy) if l_dp > pv_cloudy else None), d_items=d_items, rest=rest, sec_kwh=sec * 24)


def _existing_utility() -> float:
    txt = (ROOT / "finance" / "land_option.py").read_text(encoding="utf-8")
    return float(re.search(r"^UTILITY\s*=\s*([0-9.]+)", txt, re.M).group(1))


def compare_existing(ctx, res) -> dict:
    """8 章: 既存モデルとの比較表と、finance の光熱との差（報告のみ。finance は変更しない）。"""
    en, bs = ctx["en"], ctx["bs"]
    sc0 = existing_self_consumption(ctx)
    a = res["annual"]
    cs = res["costs"]
    ut = _existing_utility()
    elec_man = cs["annual"]["elec_yen"] / 1e4
    life_man = cs["total"] / 1e4
    rows = [
        ("年間電力需要 kWh", en["total"], a["demand"], "ネットワーク常時 +3,530（既存は防犯 100W のみ）、日中在宅の家電・照明・給湯・空調（熱橋込み）の増、ジム（既存はトレッドミル 2 台×毎日）の減"),
        ("買電 kWh（新品）", sc0["grid"], a["grid"], "需要増と夜間のネットワーク"),
        ("自家消費 kWh", sc0["self"], a["self"], ""),
        ("出力抑制 kWh", sc0["curtail"], a["curtail"], ""),
        ("停電時 A（年平均）kWh/日", bs["rows"]["A"]["kwh"], a["demand"] / 365, "既存は年平均＋ネットワーク 0.13kW、本書はネットワーク込みの実測"),
        ("停電時 D kWh/日", bs["rows"]["D"]["kwh"], res["outage"]["kwh_day"]["Dp"], "D′（通信を実機構成の縮退に置換）"),
        ("給湯（電力）kWh", 1300.0, res["items"]["hot_water"], "既存は「4 人」で 1,300 固定。本書は 3 名の湯量の積み上げ"),
        ("洗濯 kg/日", float(ctx["spec"]["laundry"]["load_kg_per_day"]), 5.0, "世帯人数（5〜6 人分 → 3 名）"),
        ("光熱 UTILITY 万円/年（電力のみ）", ut, elec_man, "UTILITY の 10.0 は根拠のない仮定値"),
        ("光熱 UTILITY 万円/年（ライフライン計）", ut, life_man, "上下水・通信を含む"),
        ("asset_plan「光熱 10【仮定】」万円/年", 10.0, elec_man, "同上"),
    ]
    fin = dict(utility=ut, elec_man=elec_man, life_man=life_man, diff_elec=elec_man - ut, diff_life=life_man - ut,
               diff_elec_30=(elec_man - ut) * 30, diff_life_30=(life_man - ut) * 30)
    ex = {  # items.csv の existing_kwh_year
        "heat": dict(en["items"])["暖房（ヒートポンプ SCOP 3.5）"], "cool": dict(en["items"])["冷房・除湿（SEER 4.0）"],
        "hum": dict(en["items"])["加湿（ヒートポンプ式 COP 3.0）"], "vent": dict(en["items"])["全熱交換換気 2系統（120W×2・常時）"],
        "hot_water": 1300.0, "light": dict(en["items"])["照明（LED 2W/m²・1日4時間）"], "appliance": 3000.0,
        "gym": dict(en["items"])["ジム機器（トレッドミル2台ほか）"], "theater": dict(en["items"])["シアター"], "standby": 876.0}
    return dict(rows=rows, finance=fin, existing_items=ex, sc_existing=sc0)


# ------------------------------------------------------------------ 出力
ITEM_NAMES = dict(heat="暖房", cool="冷房・除湿", hum="加湿", vent="換気", hot_water="給湯（HP）", light="照明", appliance="家電・調理",
                  gym="ジム", theater="シアター", network="ネットワーク", standby="防犯・待機・排水ポンプ")


def _r(x, nd=2):
    return round(float(x), nd)


def monthly_rows(res) -> list:
    rows = []
    for x, c in zip(res["months"], res["costs"]["months"]):
        it = x["items"]
        rows.append(dict(month=x["month"], days=x["days"], demand_kwh=_r(x["demand"], 1), heat=_r(it["heat"], 1), cool=_r(it["cool"], 1),
                         hum=_r(it["hum"], 1), vent=_r(it["vent"], 1), hot_water=_r(it["hot_water"], 1), light=_r(it["light"], 1),
                         appliance=_r(it["appliance"], 1), gym=_r(it["gym"], 1), theater=_r(it["theater"], 1), network=_r(it["network"], 1),
                         standby=_r(it["standby"], 1), pv_kwh=_r(x["pv"], 1), self_kwh=_r(x["self"], 1), batt_kwh=_r(x["batt"], 1),
                         curtail_kwh=_r(x["curtail"], 1), grid_kwh=_r(x["grid"], 1), water_m3=_r(x["water_m3"], 2), sewer_m3=_r(x["water_m3"], 2),
                         hw_heat_kwh=_r(x["hw_heat"], 1), elec_yen=_r(c["elec_yen"], 0), water_yen=_r(c["water_yen"], 0),
                         sewer_yen=_r(c["sewer_yen"], 0), comm_yen=_r(c["comm_yen"], 0)))
    return rows


def hourly_rows(res) -> list:
    rows = []
    for m, hh in enumerate(res["hourly"], 1):
        for d in DAYTYPES:
            x = hh[d]
            for hr in range(24):
                rows.append(dict(month=m, daytype=d, hour=hr, demand_kw=_r(x["demand"][hr], 3), pv_kw=_r(x["pv"][hr], 3), grid_kw=_r(x["grid"][hr], 3),
                                 curtail_kw=_r(x["curtail"][hr], 3), batt_kw=_r(x["batt"][hr], 3)))
    return rows


def item_rows(ctx, res, cmp=None) -> list:
    cmp = cmp or compare_existing(ctx, res)
    ex = cmp["existing_items"]
    return [dict(item=k, kwh_year=_r(res["items"][k], 1), existing_kwh_year=(_r(ex[k], 1) if k in ex else "")) for k in ITEM_NAMES]


def water_rows(res) -> list:
    return [dict(use=r["use"], l_day_weekday=_r(r["l_day_weekday"], 1), l_day_holiday=_r(r["l_day_holiday"], 1), m3_year=_r(r["m3_year"], 2),
                 hot_share=_r(r["hot_share"], 3)) for r in res["water_table"]]


def scenario_rows(ctx, results=None) -> list:
    results = results or {k: simulate(k, ctx) for k in SCENARIOS}
    base = results["S"]["costs"]["total"]
    rows = []
    for k in SCENARIOS:
        r = results[k]
        c = r["costs"]
        rows.append(dict(scenario=k, demand_kwh=_r(r["annual"]["demand"], 1), grid_kwh=_r(r["annual"]["grid"], 1), curtail_kwh=_r(r["annual"]["curtail"], 1),
                         water_m3=_r(r["annual"]["water_m3"], 2), elec_yen=_r(c["annual"]["elec_yen"], 0),
                         water_sewer_yen=_r(c["annual"]["water_yen"] + c["annual"]["sewer_yen"], 0), comm_yen=_r(c["annual"]["comm_yen"], 0),
                         total_yen=_r(c["total"], 0), delta_total_yen=_r(c["total"] - base, 0)))
    return rows


CSV_FILES = dict(
    monthly=("v61_monthly.csv", ["month", "days", "demand_kwh", "heat", "cool", "hum", "vent", "hot_water", "light", "appliance", "gym", "theater", "network",
                                 "standby", "pv_kwh", "self_kwh", "batt_kwh", "curtail_kwh", "grid_kwh", "water_m3", "sewer_m3", "hw_heat_kwh",
                                 "elec_yen", "water_yen", "sewer_yen", "comm_yen"]),
    hourly=("v61_hourly.csv", ["month", "daytype", "hour", "demand_kw", "pv_kw", "grid_kw", "curtail_kw", "batt_kw"]),
    items=("v61_items.csv", ["item", "kwh_year", "existing_kwh_year"]),
    water=("v61_water.csv", ["use", "l_day_weekday", "l_day_holiday", "m3_year", "hot_share"]),
    scenarios=("v61_scenarios.csv", ["scenario", "demand_kwh", "grid_kwh", "curtail_kwh", "water_m3", "elec_yen", "water_sewer_yen", "comm_yen",
                                     "total_yen", "delta_total_yen"]))


def write_csv(path: Path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _fmt(x, nd=0):
    return f"{x:,.{nd}f}"


def _table(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def prediction_table(res, ctx) -> list:
    """3.1 の予測と実測の差（key, 名称, 予測, 下限, 上限, 実測, 差%, 帯内か）。"""
    a, c = res["annual"], res["costs"]
    it = res["items"]
    meas = dict(demand=a["demand"], pv=a["pv"], self=a["self"], curtail=a["curtail"], grid=a["grid"], sc_rate=a["sc_rate"] * 100, ss_rate=a["ss_rate"] * 100,
                peak_kw=res["peak"]["load"]["kw"], water=a["water_m3"], hw_heat=a["hw_heat"], data_gb=res["data"]["total"], total_yen=c["total"])
    meas.update({k: it[k] for k in ITEM_NAMES})
    out = []
    for key, (name, pred, lo, hi) in PREDICT.items():
        v = meas[key]
        ulo, uhi = BAND_UPDATED.get(key, (lo, hi))
        out.append(dict(key=key, name=name, pred=pred, lo=ulo, hi=uhi, spec_lo=lo, spec_hi=hi, in_spec=lo <= v <= hi, updated=key in BAND_UPDATED,
                        meas=v, diff=(v / pred - 1) * 100, ok=ulo <= v <= uhi))
    return out


def build_md(ctx, res, results, cmp) -> str:
    a, c = res["annual"], res["costs"]
    L = []
    w = L.append
    w("# ライフラインの標準消費シミュレーション（住人 3 名・v6.1 本番・オール電化）\n")
    w("> `python3 src/lifeline_sim.py --write` で生成（手書きなし）。数字は `docs/lifeline/*.csv` と一致。単価・生活パターン・機器の消費電力は【仮定】（所在不定の標準仮定値。要確認 Q1〜Q12）。\n")
    w("## 1 前提\n")
    w("3 名の標準世帯（**大人 A・B はともに仕事なし＝平日も日中在宅（通勤・在宅勤務なし）**、子 C＝学齢）。ユーザー指示「大人二人は仕事してない想定」で仕様書 v6.2 の世帯（A 在宅勤務・B 通勤）を上書きした。"
      "ガスなし（オール電化）、上水（公共）・公共下水、EV なし、売電なし（逆潮流なし）。"
      f"時間分解能は 30 分 × 代表日 48 日（12 か月 × 平日／休日 × 晴天／曇天）。平日／休日の区分は子 C の在不在: 平日＝学期中の登校日（年 {365-HOLIDAYS} 日、C は 8〜16 時不在）、"
      f"休日＝C が在宅の日（土日 104＋祝日 16＋長期休暇 約 45＝年 {HOLIDAYS} 日【仮定】、月ごとは日数×{HOLIDAYS}/365）。大人は平日も日中在宅で、昼食・洗濯・清掃ロボ・PC・TV・動画・ジム（A 朝・B 夕、毎日）・シアター（平日 14〜15 時と夜）を使う。"
      "在宅勤務の機器・オンライン会議は持たない。晴天率 0.45（`sightshade.SUNSHINE`）、"
      "気象は地域区分 6（`performance.CLIMATE`・`spec.yaml pv_self.t_month`）。\n")
    w(_table(["人", "平日 起床-就寝", "平日 不在", "休日 起床-就寝", "休日 不在"],
             [[p["label"], f"{p['weekday']['wake']:g}-{p['weekday']['sleep']:g} 時", "、".join(f"{x:g}-{y:g}" for x, y in p["weekday"]["away"]) or "なし",
               f"{p['holiday']['wake']:g}-{p['holiday']['sleep']:g} 時", "、".join(f"{x:g}-{y:g}" for x, y in p["holiday"]["away"]) or "なし"] for p in PERSONS.values()]))
    w("\n出典の関数: 空調 `performance.bei_estimate`（熱橋込み `heat_kwh_tb`・`cool_kwh_tb`）・`heat_load`（`hum_kwh`）、PV `performance.energy`（`cp_gen`）・"
      "`sightshade.day_irradiance`、蓄電 `performance.self_consumption`（同じ規則を `dispatch()` に再実装）・`battery_sizing`、照明 `lighting.lines`・`downlights`・`channels`、"
      "ネットワーク `spec.yaml wifi.aps`（15 台）・`security.cameras`（8 台）。\n")
    w("単価【仮定】（2026 年実質・税込）: 電力 35 円/kWh（`pv_self.price_yen_kwh`）、基本 12kVA×312 円、上水（口径 25mm）基本 1,606 円/月＋段階、下水 基本 616 円/月＋段階、"
      "光回線 5,720 円/月、予備 SIM 1,100 円/月。\n")
    w("## 2 年間の結果（標準）と仕様書の予測との差\n")
    rows = []
    for r in prediction_table(res, ctx):
        nd = 1 if r["key"] in ("peak_kw", "sc_rate", "ss_rate") else 0
        rows.append([r["name"], _fmt(r["pred"], nd), f"{_fmt(r['spec_lo'], nd)}〜{_fmt(r['spec_hi'], nd)}", _fmt(r["meas"], nd), f"{r['diff']:+.1f}%",
                     "仕様の幅内" if r["in_spec"] else f"仕様の幅外（幅を {_fmt(r['lo'], nd)}〜{_fmt(r['hi'], nd)} に更新）"])
    w(_table(["項目", "仕様書の予測（在宅勤務 1・通勤 1 の世帯）", "仕様の幅", "実測（大人 2 名とも日中在宅）", "差", "判定"], rows))
    o0 = OLD_HOUSEHOLD
    w("\n参考: 仕様書の世帯（A 在宅勤務・B 通勤）を同じモデルで回した初回の実測（世帯の上書き前）と、大人 2 名が日中在宅になったことによる差:\n")
    now = dict(demand=a["demand"], grid=a["grid"], self=a["self"], curtail=a["curtail"], water=a["water_m3"], hw_heat=a["hw_heat"], hot_water=res["items"]["hot_water"],
               light=res["items"]["light"], appliance=res["items"]["appliance"], gym=res["items"]["gym"], theater=res["items"]["theater"],
               data_gb=res["data"]["total"], total_yen=c["total"])
    w(_table(["項目", "上書き前（仕様の世帯）", "現在の標準", "差"], [[nm, _fmt(o0[k]), _fmt(now[k]), f"{now[k]-o0[k]:+,.0f}（{(now[k]/o0[k]-1)*100:+.1f}%）"] for k, nm in OLD_NAMES]))
    w(f"\n電力: 需要 {_fmt(a['demand'])}kWh、PV {_fmt(a['pv'])}kWh、自家消費 {_fmt(a['self'])}kWh（直接 {_fmt(a['direct'])}＋蓄電経由 {_fmt(a['batt'])}）、"
      f"出力抑制 {_fmt(a['curtail'])}kWh、買電 {_fmt(a['grid'])}kWh。\n")
    w("## 3 月別（標準）\n")
    mr = []
    for x, cm in zip(res["months"], c["months"]):
        mr.append([x["month"], _fmt(x["demand"]), _fmt(x["pv"]), _fmt(x["self"]), _fmt(x["curtail"]), _fmt(x["grid"]), _fmt(x["water_m3"], 1), _fmt(x["hw_heat"]),
                   _fmt(cm["elec_yen"] + cm["water_yen"] + cm["sewer_yen"] + cm["comm_yen"])])
    mr.append(["計", _fmt(a["demand"]), _fmt(a["pv"]), _fmt(a["self"]), _fmt(a["curtail"]), _fmt(a["grid"]), _fmt(a["water_m3"], 1), _fmt(a["hw_heat"]), _fmt(c["total"])])
    w(_table(["月", "需要 kWh", "発電 kWh", "自家消費 kWh", "抑制 kWh", "買電 kWh", "上水 m³", "給湯熱 kWh_th", "ライフライン費 円"], mr))
    w("\n項目別の年 kWh（需要の内訳）: " + "、".join(f"{ITEM_NAMES[k]} {_fmt(res['items'][k])}" for k in ITEM_NAMES) + "。\n")
    w("## 4 時間帯別（1 月・4 月・8 月の平日・休日、時間平均 kW）\n")
    for mo in (1, 4, 8):
        for d, dn in (("weekday", "平日"), ("holiday", "休日")):
            x = res["hourly"][mo - 1][d]
            w(f"\n**{mo} 月 {dn}**\n")
            w(_table(["時"] + [str(h) for h in range(24)],
                     [["需要"] + [f"{v:.2f}" for v in x["demand"]], ["PV"] + [f"{v:.2f}" for v in x["pv"]], ["買電"] + [f"{v:.2f}" for v in x["grid"]]]))
    w("\n## 5 水・給湯\n")
    wr = [[r["use"], _fmt(r["l_day_weekday"], 1), _fmt(r["l_day_holiday"], 1), _fmt(r["m3_year"], 1), f"{r['hot_share']*100:.0f}%"] for r in res["water_table"]]
    wr.append(["計", _fmt(sum(r["l_day_weekday"] for r in res["water_table"]), 0), _fmt(sum(r["l_day_holiday"] for r in res["water_table"]), 0), _fmt(a["water_m3"], 1), ""])
    w(_table(["用途", "L/日（平日）", "L/日（休日）", "m³/年", "温水割合"], wr))
    pk = res["peak"]
    w(f"\n上水＝下水の料金水量 {_fmt(a['water_m3'], 1)}m³/年（{a['water_m3']/12:.1f}m³/月、{a['water_m3']*1000/365:.0f}L/日）。ピーク日 {pk['water_day']['l']:.0f}L"
      f"（{pk['water_day']['month']} 月）。給湯熱量 {_fmt(a['hw_heat'])}kWh_th/年、湯量 {res['hot_water']['l_day']:.0f}L/日、"
      f"ピーク日 {pk['hw_day']['kwh_th']:.1f}kWh_th（{pk['hw_day']['month']} 月）。給湯の電力 {_fmt(a['hw_elec'])}kWh（COP は月平均気温で補正、10〜15 時沸き上げ）。\n")
    w("給湯熱量の月別 kWh_th: " + "、".join(f"{i+1}月 {v:.0f}" for i, v in enumerate(res["hot_water"]["months_th"])) + "。\n")
    w("## 6 通信・ネットワーク機器\n")
    nr = [[x["name"], x["ap_n"], _fmt(x["ap_w"]), x["cam_n"], _fmt(x["cam_w"]), x["intercom"], _fmt(x["poe_loss"], 1), x["poe_sw"], x["wired_sw"], x["misc"], _fmt(x["total_w"])] for x in res["network"]]
    w(_table(["構成", "AP 台", "AP W", "カメラ台", "カメラ W", "インターホン W", "PoE 損失 W", "PoE SW W", "有線 SW W", "ルーター等 W", "合計 W"], nr))
    g = res["data"]
    w("\n通信量（GB/月、標準）:\n")
    w(_table(["用途", "GB/月", "うち下り", "うち上り"], [[r["use"], _fmt(r["gb"], 0), _fmt(r["down"], 0), _fmt(r["up"], 0)] for r in g["rows"]] +
             [["合計", _fmt(g["total"], 0), _fmt(g["down"], 0), _fmt(g["up"], 0)]]))
    w(f"\nピークの同時帯域 約 {g['peak_mbps']:.0f}Mbps → 1Gbps 契約で十分（10Gbps は不要、参考 6,930 円/月）。予備回線（5G/LTE）は停電・光断時の通信と警備通知の維持用。"
      "シアターの 4K ストリーミングはシアター使用時間の 60%【仮定】（残りはディスク・ローカル再生）。\n")
    w("## 7 ピーク・契約\n")
    w(f"30 分平均の最大負荷 {pk['load']['kw']:.2f}kW（{pk['load']['month']} 月・{pk['load']['daytype']}・{pk['load']['hour']:g} 時台）。"
      f"30 分平均の最大買電 {pk['grid']['kw']:.2f}kW（{pk['grid']['month']} 月・{pk['grid']['daytype']}・{pk['grid']['hour']:g} 時台）。\n")
    ct = res["contract"]
    w(_table(["機器", "設備容量 kW", "冬の夕方 18:30 の同時使用 kW"], [[n, f"{cp:.1f}", f"{s:.1f}"] for n, cp, s in ct["rows"]] + [["合計", f"{ct['capacity_kw']:.1f}", f"{ct['simultaneous_kw']:.1f}"]]))
    w(f"\n契約: 同時使用 {ct['simultaneous_kw']:.1f}kVA に {int(round((ct['margin']-1)*100))}% の余裕【仮定】を見て 1kVA 単位に切り上げ → 従量電灯 C **{ct['kva']}kVA**（200V {ct['amp_200v']:.0f}A）。"
      f"基本料金 {ct['kva']}kVA×312 円×12 = {_fmt(c['base_year'])} 円/年。蓄電 PCS のピークカットは数えない（安全側）。"
      f"`pv_self.grid` の「電灯＋動力の 2 契約」にした場合の基本料金は {_fmt(c['two_contract_base'])} 円/年（差 {c['two_contract_diff']:+,.0f} 円/年、参考。要確認 Q1）。\n")
    w("## 8 PV・蓄電の収支\n")
    w(_table(["項目", "kWh/年", "備考"], [
        ["PV 発電（カーポート 10.2kWp）", _fmt(a["pv"]), "`energy()['cp_gen']` に一致"],
        ["自家消費（直接）", _fmt(a["direct"]), ""], ["自家消費（蓄電経由の放電）", _fmt(a["batt"]), f"充電 {_fmt(a['charge'])}kWh、効率 0.95"],
        ["出力抑制", _fmt(a["curtail"]), "逆潮流なし"], ["買電", _fmt(a["grid"]), "受電点マージン 0.1kW を含む"],
        ["自家消費率（自家消費÷発電）", f"{a['sc_rate']*100:.1f}%", ""], ["自給率（自家消費÷需要）", f"{a['ss_rate']*100:.1f}%", ""]]))
    w(f"\n蓄電の日常使用帯は 42×0.9−21 = {res['band']:.1f}kWh（停電予約 21kWh より上だけ）。既存の `self_consumption`（新品）は買電 {_fmt(cmp['sc_existing']['grid'])}kWh・自家消費 {_fmt(cmp['sc_existing']['self'])}kWh。\n")
    w("## 9 停電時の自立への影響\n")
    o = res["outage"]
    w(_table(["ケース", "kWh/日", "自立 h（日射ゼロ・寿命末期・低温、初日固定 6.1 控除）"], [
        ["D（spec の現行・`battery_sizing`）", f"{o['kwh_day']['D']:.1f}", f"{o['hours']['D']:.1f}（`battery_sizing` {o['hours_bs']['D']:.1f}）"],
        ["D′（通信を縮退構成 0.161kW＋防犯 0.012kW に置換）", f"{o['kwh_day']['Dp']:.1f}", f"{o['hours']['Dp']:.1f}"],
        ["D″（通信を標準構成 約 0.40kW のまま）", f"{o['kwh_day']['Dpp']:.1f}", f"{o['hours']['Dpp']:.1f}"],
        ["C（防災モード・`battery_sizing`）", f"{o['kwh_day']['C']:.1f}", f"{o['hours']['C']:.1f}（`battery_sizing` {o['hours_bs']['C']:.1f}）"],
        ["標準生活の日平均（参考）", f"{o['kwh_day']['life']:.1f}", f"{o['hours']['life']:.1f}"]]))
    cd = f"{o['cloudy_days']:.1f} 日" if o["cloudy_days"] else "無期限"
    w(f"\nD モードの「通信・警備・サーバー 3.0kWh/日（0.125kW）」は AP 15 台・カメラ 8 台の実機構成では足りず、縮退運転でも {o['net_kw']['degraded']:.3f}kW 必要。"
      f"末期・低温の自立は約 {o['hours']['Dp']:.0f}h（48h に {48-o['hours']['Dp']:.0f}h 不足）。晴れの日（12 月平均 PV {o['pv_avg']:.1f}kWh/日）は D′ でも収支 {o['sunny_balance']:+.1f}kWh/日で継続、"
      f"12 月の曇天続きは約 {cd}。対策の候補: (a) 停電時は AP を各階 1 台・カメラ 4 台・NVR 停止で 0.12kW 以下、(b) 停電予約を引き上げ、(c) 現状のまま受け入れる。spec は変えない（要確認 Q2）。\n")
    w("## 10 感度（標準との比較）\n")
    base = results["S"]
    sr = []
    for k in SCENARIOS:
        r = results[k]
        d_dem = (r["annual"]["demand"] / base["annual"]["demand"] - 1) * 100
        d_gr = (r["annual"]["grid"] / base["annual"]["grid"] - 1) * 100
        sr.append([k, SCENARIOS[k]["label"], _fmt(r["annual"]["demand"]), f"{d_dem:+.1f}%", _fmt(r["annual"]["grid"]), f"{d_gr:+.1f}%", _fmt(r["annual"]["water_m3"], 1),
                   _fmt(r["costs"]["total"]), f"{(r['costs']['total']-base['costs']['total'])/1e4:+.2f}"])
    w(_table(["ID", "シナリオ", "需要 kWh", "差", "買電 kWh", "差", "上水 m³", "ライフライン計 円/年", "差 万円/年"], sr))
    w(f"\n電力単価の感度: 30 円なら電力費 {_fmt(c['elec_30'])} 円/年、40 円なら {_fmt(c['elec_40'])} 円/年（標準 35 円 {_fmt(c['annual']['elec_yen'])} 円/年）。\n")
    w("## 11 既存モデルと finance（報告のみ）\n")
    w(_table(["比較", "既存", "本シミュレーション", "差の主因"], [[n, _fmt(e, 1), _fmt(s, 1), why] for n, e, s, why in cmp["rows"]]))
    f = cmp["finance"]
    w(f"\n**finance への反映はしない**（`finance/land_option.py`・結果ファイルは変更しない）。反映した場合: 電力のみなら UTILITY {f['utility']:.1f}→{f['elec_man']:.1f}（{f['diff_elec']:+.1f} 万円/年、30 年の単純差 {f['diff_elec_30']:+,.0f} 万円）、"
      f"ライフライン計なら {f['life_man']:.1f}（{f['diff_life']:+.1f} 万円/年、{f['diff_life_30']:+,.0f} 万円）。上水・下水・通信が `D0`（生活費 360）に含まれているかは不明（要確認 Q3）。\n")
    w("**資産計画との整合**: `docs/asset_plan_review.md` は施主の無職（収入なし・取り崩し型）を前提とし、生活費は手持ち D＝360 万円（削れる）＋国保・年金 130 万円、住宅の光熱は「10【仮定】」（削れない項目）としている。"
      "標準世帯を「大人 2 名とも仕事なし」に置き直したことで、本シミュレーションの世帯モデルは資産計画の無職前提と一致した（日中在宅の電力・水・給湯・空調・通信が計上される）。"
      f"その電力費 {f['elec_man']:.1f} 万円/年（ライフライン計 {f['life_man']:.1f} 万円/年）は、`UTILITY` 11.8・asset_plan の光熱 10 のいずれよりも大きい。"
      "光熱が資産の取り崩しに与える影響（30 年の単純差は上記）は、土地オプションのモンテカルロには入れていない（報告のみ。反映は別途の指示で）。"
      "また D0＝360 万円（生活費）が上下水・通信を含むかは未確認（Q3）。年金・国保は収入なし前提と別項目。\n")
    w("既存 `energy()` の項目との対応: 既存の「排水ポンプ待機・防犯設備（常時 100W）」はネットワーク（約 0.40kW）と防犯・待機（0.04kW）に分解し直した。"
      "`v61_items.csv` の existing は、ネットワーク行を空、防犯・待機行に 876kWh（既存の合算）を置いた。\n")
    w("## 12 消耗品\n")
    w("設備起因（費用の参考行。finance には入れない）:\n")
    w(_table(["品目", "周期", "円/年"], [[n, p, _fmt(y)] for n, p, y in CONSUMABLES["facility"]] + [["計", "", _fmt(c["consumables_facility"])]]))
    w("\n生活消耗品（参考のみ・合計に入れない）:\n")
    w(_table(["品目", "円/年"], [[n, _fmt(y)] for n, _, y in CONSUMABLES["life"]] + [["計", _fmt(c["consumables_life"])]]))
    w("\n`long_life.maintenance` MP-13（全館空調・全熱交換 点検 5 万円/年）にフィルタが含まれているかは不明（二重計上の可能性、要確認 Q9）。\n")
    w("費用（標準、円/年）:\n")
    ca = c["annual"]
    w(_table(["区分", "月平均", "年"], [["電力（買電×35＋基本）", _fmt(ca["elec_yen"] / 12), _fmt(ca["elec_yen"])], ["上水", _fmt(ca["water_yen"] / 12), _fmt(ca["water_yen"])],
                                     ["下水", _fmt(ca["sewer_yen"] / 12), _fmt(ca["sewer_yen"])], ["通信（光 1G＋予備 SIM）", _fmt(ca["comm_yen"] / 12), _fmt(ca["comm_yen"])],
                                     ["**ライフライン計**", _fmt(c["total"] / 12), _fmt(c["total"])], ["参考: 設備の消耗品", _fmt(c["consumables_facility"] / 12), _fmt(c["consumables_facility"])],
                                     ["参考: PV・蓄電なしの電力費", _fmt(c["no_pv_elec"] / 12), _fmt(c["no_pv_elec"])],
                                     ["参考: 生活消耗品（合計に入れない）", _fmt(c["consumables_life"] / 12), _fmt(c["consumables_life"])]]))
    w("\n## 13 要確認\n")
    qs = [("Q1", "電力契約（従量電灯 C 12kVA 単一か、電灯＋動力の 2 契約か、時間帯別料金か）", "従量電灯 C 12kVA・35 円均一"),
          ("Q2", "停電時の通信負荷（D モード 3.0kWh/日は実機構成で不足）と 48h の再確認", "spec は不変。D′ を報告"),
          ("Q3", "finance の光熱 UTILITY（電力のみか、上下水・通信を含むか、D0 360 との区分）", "反映しない（報告のみ）"),
          ("Q4", "空調負荷の内部発熱は既存モデル（6 人・ジム運動時）のまま", "補正しない"), ("Q5", "全館調湿の加湿が給水式か無給水式か", "給水式"),
          ("Q6", "外部水栓・散水・洗車の有無", "なし"), ("Q7", "`wifi.rack.poe_loads`・`services.CONTROL` の旧表記（AP 18・カメラ 4）", "実数（AP 15・カメラ 8）で計算"),
          ("Q8", "光回線の停電時の継続、5G/LTE の基地局電源", "予備 SIM で切替"), ("Q9", "消耗品と MP-13 点検費の重複", "別掲・finance に入れない"),
          ("Q10", "世帯構成と生活パターン・ジム／シアターの頻度", "1 章の表"),
          ("Q11", "単価（電力 35 円・基本 312 円/kVA・上下水の段階料金・光 5,720 円）は標準仮定値", "実敷地で置換"),
          ("Q12", "給水温度・湯はり率・シャワー時間・機器の消費電力は推定", "推定のまま")]
    w(_table(["#", "内容", "既定"], [list(q) for q in qs]))
    return "\n".join(L) + "\n"


def write_outputs(root=None, ctx=None, results=None):
    root = Path(root) if root else ROOT
    ctx = ctx or context(root)
    results = results or {k: simulate(k, ctx) for k in SCENARIOS}
    res = results["S"]
    cmp = compare_existing(ctx, res)
    d = root / "docs" / "lifeline"
    d.mkdir(parents=True, exist_ok=True)
    data = dict(monthly=monthly_rows(res), hourly=hourly_rows(res), items=item_rows(ctx, res, cmp), water=water_rows(res), scenarios=scenario_rows(ctx, results))
    for key, (fn, cols) in CSV_FILES.items():
        write_csv(d / fn, cols, data[key])
    md = root / "docs" / "lifeline_consumption_v61.md"
    md.write_text(build_md(ctx, res, results, cmp), encoding="utf-8", newline="\n")
    return [d / fn for fn, _ in CSV_FILES.values()] + [md]


def summary(res, ctx) -> str:
    a, c = res["annual"], res["costs"]
    pk = res["peak"]
    lines = [f"需要 {a['demand']:.0f}kWh  PV {a['pv']:.0f}  自家消費 {a['self']:.0f}（直接 {a['direct']:.0f}＋蓄電 {a['batt']:.0f}）  抑制 {a['curtail']:.0f}  買電 {a['grid']:.0f}",
             f"自家消費率 {a['sc_rate']*100:.1f}%  自給率 {a['ss_rate']*100:.1f}%  最大負荷 {pk['load']['kw']:.2f}kW  最大買電 {pk['grid']['kw']:.2f}kW",
             "項目別: " + "  ".join(f"{ITEM_NAMES[k]} {res['items'][k]:.0f}" for k in ITEM_NAMES),
             f"上水 {a['water_m3']:.1f}m³  給湯熱 {a['hw_heat']:.0f}kWh_th  通信 {res['data']['total']:.0f}GB/月",
             f"費用 電力 {c['annual']['elec_yen']:.0f}  上水 {c['annual']['water_yen']:.0f}  下水 {c['annual']['sewer_yen']:.0f}  通信 {c['annual']['comm_yen']:.0f}  計 {c['total']:.0f} 円/年",
             f"停電 D {res['outage']['hours']['D']:.1f}h  D′ {res['outage']['hours']['Dp']:.1f}h  D″ {res['outage']['hours']['Dpp']:.1f}h  C {res['outage']['hours']['C']:.1f}h"]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="docs/lifeline/*.csv と docs/lifeline_consumption_v61.md を生成")
    args = ap.parse_args(argv)
    ctx = context()
    if args.write:
        for p in write_outputs(ROOT, ctx):
            print("wrote", p.relative_to(ROOT))
    else:
        print(summary(simulate("S", ctx), ctx))


if __name__ == "__main__":
    main()
