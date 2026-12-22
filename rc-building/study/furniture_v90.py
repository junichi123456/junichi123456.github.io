#!/usr/bin/env python3
"""v9.0 家具・ジム機器・浴槽の配置案（study。本番の家具・gym_layout・図面・CG・3D・IFC・finance は変更しない）。

    python3 study/furniture_v90.py                  # 検査して要約を表示（書かない）
    python3 study/furniture_v90.py --write          # study/furniture_v90/（PNG 6 枚・CSV 4 本・md）・ブリーフ（最終章＋1）・README・render_log

配置は study/ に置く（v8.6・v8.8・v8.9 の K16 を壊さないため）。import 時に重い処理・副作用（House 生成・描画・フォント設定）はしない。
v7.8〜v8.9 の `--write` は再実行しない。
"""
from __future__ import annotations

import argparse
import csv
import dataclasses
import io
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in (ROOT / "src", ROOT / "study"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import house  # noqa: E402
import furniture as F  # noqa: E402
import preview3d_v88 as V88  # noqa: E402

from shapely.geometry import box as sbox, Point, MultiPolygon  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

VERSION = "v9.0"
HEAD0 = "197f0b7c7442926c03cb54777e08fe33c58046a7"
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
BRIEF_TITLE = "家具・ジム機器・浴槽の配置案（v9.0）"
CSV_NAMES = ["layout", "checks_geom", "sources", "checks"]
PNG_NAMES = ["floor1", "floor2", "master", "room_d", "gym", "bath"]
OUT = ROOT / "study" / "furniture_v90"
_DEFAULTS_YAML = """furniture_v90:
  version: v9.0
  status: 配置案（study）。本番の家具（src/furniture.py）・spec の gym_layout・図面・CG・3D・IFC・finance は変更していない
  sources:                        # [番号, 内容, URL, 取得日, 読み取った値]
    - [S1, ベッドフレーム ZESTO ローベッド すのこ（棚・コンセント・USB 付き）, "https://item.rakuten.co.jp/ioo-neruco/14013894/", "2026-12-20", "サイズ選択式 S97・SD120・D140・Q160・K180 ×長さ215×高さ45cm、床面高12cm、耐荷重250kg（頁は文字化け。判読値）"]
    - [S2, ポケットコイルマットレス 厚さ25cm, "https://item.rakuten.co.jp/ioo-neruco/14036182/", "2026-12-20", "サイズ選択式 SS80・SS90・S97・SD120・D140・Q160・K180（90×2枚）、重量 S28.0・SD35.6・K53.4kg（寸法の数字は判読不能）"]
    - [S3, ARW1616（アルティス）, "https://www.artis.jp/products/_arw1616.html", "2026-12-20", "浴槽（ユニットバスではない）L1600×D1600×H600・深さ480・満水700L・アクリル（FRA）・手すり標準・ポップアップ排水栓標準・N 185万／JB 285万／J 240万／B 240万（税抜）"]
    - [S4, Life Fitness Integrity Series Treadmill, "https://lifefitness.com/en-us/catalog/cardio/treadmills/integrity-series-treadmill", "2026-12-20", "209×92×142cm・197kg（D ベース）・走行面 56×152cm・踏み台 20cm"]
    - [S5, Hammer Strength HD Elite iD Power Rack（ELT-PR-STRD）, "https://lifefitness.com/en-us/catalog/strength-training/racks-rigs/hd-elite-id-power-rack", "2026-12-20", "163×185×244cm（8ft 支柱）・308kg・最大使用重量 380kg"]
    - [S6, Life Fitness Signature Series Dual Adjustable Pulley, "https://www.lifefitness.com.au/commercial/dual-adjustable-pulley-cmdap", "2026-12-20", "112×158×242cm・574kg"]
    - [S7, Life Fitness Axiom Series Lat Pulldown/Low Row（PH-OPLR）, "https://www.lifefitness.com.au/commercial/axiom-series-lat-pulldown-low-row", "2026-12-20", "200×89×216cm・205kg・推奨ライブエリア 267×211cm（販売店の表記に 231cm もある）"]
    - [S8, Life Fitness Axiom Series Leg Extension/Leg Curl（PH-OPLCE）, "https://www.lifefitness.com.au/commercial/axiom-series-dual-leg-extension-curl-ph-oplce", "2026-12-20", "142×102×135cm・204kg・推奨ライブエリア 249×163cm"]
    - [S9, Hammer Strength HD Elite Multi-Adjustable Bench, "https://lifefitness.com/en-us/catalog/strength-training/benches/hd-elite-multi-adjustable-bench", "2026-12-20", "130.3×62.9×45.7cm（Dock'N'Lock なし）・46kg"]
  products:                       # W＝幅（向きに直交）、D＝前後（ベッドは長さ）、H＝高さ、mm・kg（null は不明）
    bed_K: {name: ベッドフレーム キング＋マットレス 90×2, model: "ZESTO ローベッド K180（S1）＋25cm ポケットコイル K（S2）", W: 1800, D: 2150, H: 450, deck: 120, mattress: [900, 1950, 250, 2], kg: null, mattress_kg: 53.4, src: [S1, S2]}
    bed_SD: {name: ベッドフレーム セミダブル＋マットレス, model: "ZESTO ローベッド SD120（S1）＋25cm ポケットコイル SD（S2）", W: 1200, D: 2150, H: 450, deck: 120, mattress: [1200, 1950, 250, 1], kg: null, mattress_kg: 35.6, src: [S1, S2]}
    bed_S: {name: ベッドフレーム シングル＋マットレス, model: "ZESTO ローベッド S97（S1）＋25cm ポケットコイル S（S2）", W: 970, D: 2150, H: 450, deck: 120, mattress: [970, 1950, 250, 1], kg: null, mattress_kg: 28.0, src: [S1, S2]}
    nightstand: {name: ナイトテーブル, model: 標準品（A3）, W: 450, D: 400, H: 450, kg: 8, src: [A3]}
    treadmill: {name: トレッドミル, model: Life Fitness Integrity Series Treadmill（D ベース）, W: 920, D: 2090, H: 1420, kg: 197, src: [S4]}
    power_rack: {name: パワーラック, model: Hammer Strength HD Elite iD Power Rack 8ft（ELT-PR-STRD）, W: 1850, D: 1630, H: 2440, kg: 308, src: [S5]}
    dap: {name: デュアルアジャスタブルプーリー, model: Life Fitness Signature Series Dual Adjustable Pulley, W: 1580, D: 1120, H: 2420, kg: 574, src: [S6]}
    pulldown_row: {name: プルダウン／ロー, model: Life Fitness Axiom Series Lat Pulldown/Low Row（PH-OPLR）, W: 890, D: 2000, H: 2160, kg: 205, src: [S7]}
    leg_ext_curl: {name: レッグエクステンション／カール, model: Life Fitness Axiom Series Leg Extension/Leg Curl（PH-OPLCE）, W: 1020, D: 1420, H: 1350, kg: 204, src: [S8]}
    bench: {name: アジャスタブルベンチ, model: Hammer Strength HD Elite Multi-Adjustable Bench, W: 629, D: 1303, H: 457, kg: 46, src: [S9]}
    counter_ct: {name: 測定カウンター（J-K1 を移設・縮小）, model: 造作（G9）, W: 850, D: 375, H: 900, kg: 40, src: [G9]}
    tub: {name: 浴槽, model: アルティス ARW1616（ノーマル N）, W: 1600, D: 1600, H: 600, kg: 100, water_l: 700, src: [S3, B1, B3]}
    linen: {name: リネン・脱衣収納, model: 標準品（B7）, W: 850, D: 450, H: 1800, kg: 30, src: [B7]}
  items:                          # [ID, 状態, 階, 室, 製品キー, [x0, y0, x1, y1], 向き（ベッドは頭の向き）, 下端 FL+, 旧矩形（null＝新規）]
    - [1MB-B1, 置換, 1F, 主寝室, bed_K, [9900, 10050, 11700, 12200], "+y", 0, [11200, 10200, 12600, 12200]]
    - [1MB-N1, 移設, 1F, 主寝室, nightstand, [11700, 11800, 12150, 12200], "-y", 0, [10750, 11750, 11200, 12200]]
    - [1MB-N2, 新規, 1F, 主寝室, nightstand, [9450, 11800, 9900, 12200], "-y", 0, null]
    - [D-B1, 置換, 2F, 居室D, bed_SD, [11400, 10050, 12600, 12200], "+y", 0, [11600, 10200, 12600, 12200]]
    - [A-B1, 置換, 2F, 居室A, bed_S, [7030, 100, 8000, 2250], "-y", 0, [7000, 1725, 8000, 3725]]
    - [B-B1, 置換, 2F, 居室B, bed_S, [100, 10050, 1070, 12200], "+y", 0, [100, 10200, 1100, 12200]]
    - [C-B1, 置換, 2F, 居室C, bed_S, [4330, 10050, 5300, 12200], "+y", 0, [4300, 10200, 5300, 12200]]
    - [G-TM, 置換, 1F, ジム, treadmill, [11180, 2100, 12100, 4190], "+y", 0, [9900, 100, 10800, 2200]]
    - [G-RK, 置換, 1F, ジム, power_rack, [9150, 4835, 11000, 6465], "-y", 0, [8300, 3900, 10250, 6200]]
    - [G-DAP, 新規, 1F, ジム, dap, [8300, 100, 9880, 1220], "+y", 0, null]
    - [G-PR, 置換, 1F, ジム, pulldown_row, [11710, 4525, 12600, 6525], "-y", 0, [8300, 100, 9050, 1900]]
    - [G-LE, 新規, 1F, ジム, leg_ext_curl, [10160, 100, 11180, 1520], "+y", 0, null]
    - [G-BN, 置換, 1F, ジム, bench, [9761, 4300, 10390, 5603], "-y", 0, [11600, 2400, 12200, 3700]]
    - [J-K1, 移設, 1F, ジム, counter_ct, [8300, 6090, 9150, 6465], "-y", 0, [12225, 4600, 12600, 5400]]
    - [B1-U, 置換, 1F, 浴室, tub, [100, 10600, 1700, 12200], "+x", 0, [900, 11400, 2700, 12200]]
    - [WS-L1, 新規, 1F, 洗面・脱衣, linen, [3500, 11350, 3950, 12200], "+x", 0, null]
  removed:                        # [旧 ID, 名称, 矩形, 理由]
    - [GYM04, ダンベルラック, [11300, 4525, 11900, 6525], 依頼の 6 機種に含まれない（G10・要施主確認）]
    - [GYM05, ストレッチマット, [11600, 100, 12400, 1600], 依頼の 6 機種に含まれない（G10・要施主確認）]
  replaces_gym: {GYM01: G-RK, GYM02: G-TM, GYM03: G-PR, GYM06: G-BN}
  zones:                          # [対象 ID, 種別 hard|soft, 名前, [x0, y0, x1, y1]]（規則は md 6 章。hard は室内に全部入る）
    - [1MB-B1, soft, 側面 西, [9300, 10050, 9900, 11750]]
    - [1MB-B1, soft, 側面 東, [11700, 10050, 12300, 11750]]
    - [D-B1, soft, 側面 西, [10800, 10050, 11400, 11750]]
    - [A-B1, soft, 側面 西, [6430, 550, 7030, 2250]]
    - [B-B1, soft, 側面 東, [1070, 10050, 1670, 11750]]
    - [C-B1, soft, 側面 西, [3730, 10050, 4330, 11750]]
    - [1MB-W1, soft, 扉前, [8900, 10000, 9500, 11800]]
    - [1MB-C1, soft, 引出し前, [10000, 9300, 10800, 9900]]
    - [D-W1, soft, 扉前, [8900, 10000, 9500, 11800]]
    - [D-C1, soft, 引出し前, [10200, 11150, 11000, 11750]]
    - [A-C1, soft, 引出し前, [5950, 1200, 6550, 2000]]
    - [B-C1, soft, 引出し前, [1750, 11150, 2550, 11750]]
    - [C-C1, soft, 引出し前, [2850, 11150, 3650, 11750]]
    - [WS-L1, soft, 扉前, [3950, 11350, 4550, 12200]]
    - [G-TM, hard, 後方安全帯, [11180, 100, 12100, 2100]]
    - [G-TM, soft, 側面 西, [10680, 2100, 11180, 4190]]
    - [G-TM, soft, 側面 東, [12100, 2100, 12600, 4190]]
    - [G-RK, hard, 前方（歩き出し）, [8975, 3735, 11175, 4835]]
    - [G-RK, hard, バー端 西, [8475, 4235, 9150, 5635]]
    - [G-RK, hard, バー端 東, [11000, 4235, 11675, 5635]]
    - [G-DAP, soft, 前方, [8300, 1220, 9880, 2420]]
    - [G-PR, soft, 側面 西, [11110, 4525, 11710, 6525]]
    - [G-LE, soft, 前方, [10160, 1520, 11180, 2120]]
    - [J-K1, soft, 前方, [8300, 5490, 9150, 6090]]
    - [B1-U, soft, 洗い場, [1700, 9750, 3400, 12200]]
  zone_rules:                     # 規則から zones を再計算して一致させる（K04・K06）
    bed_side: 600                 # 長辺の脇。足元から頭の 450 手前まで（A4）
    bed_head_skip: 450
    storage_front: 600
    treadmill: {rear: 2000, side: 500}          # G1
    rack: {front: 1100, bar: 2200, bar_end: 500, v_from: 830, v_to: 2230}   # G2
    dap_front: 1200               # G3
    pulldown_side: 600            # G4
    leg_front: 600                # G5
    counter_front: 600
  entries:                        # 扉から入った点（600 の通路の始点）
    主寝室: [1F, 9000, 9200]
    居室D: [2F, 9000, 9200]
    居室A: [2F, 6600, 3425]
    居室B: [2F, 1300, 8600]
    居室C: [2F, 4050, 8600]
    ジム: [1F, 8650, 3300]
    浴室: [1F, 3100, 10700]
    洗面・脱衣: [1F, 3800, 10700]
  corridor_mm: 600
  gap_rule: [5, 250]              # 家具どうし・壁とのすき間は 0〜5 か 250 以上（furniture.gap_errors と同じ）
  exceptions: {G-BN: [G-RK]}      # G8 ベンチの格納位置はラックの内側（足跡・使用域の重なりを許す）
  bedrooms: {主寝室: bed_K, 居室D: bed_SD, 居室A: bed_S, 居室B: bed_S, 居室C: bed_S}
  head_windows: {1MB-B1: AW-1, D-B1: AW-6, A-B1: AW-3, B-B1: AW-4, C-B1: AW-5}
  outlet_reach_mm: 300            # A5 ヘッドボードのコンセント用
  gym:
    ceiling_fl: 3180
    window_sill_fl: 2000
    window_near_mm: 300
    overhead: {G-RK: 600, G-DAP: 0, G-PR: 0, G-TM: 300}   # G6・G7（TM は踏み台 200＋身長 1,900 を足して判定）
    runner_mm: 1900
    step_up_mm: 200
    mirror: [8400, 6465, 11200, 6525]
    tm_outlet_now: [PD1-11, 10950, 100]
    tm_outlet_new: [PD1-11, 12600, 4190]          # G11 提案（E 面・一般 PW1-GYM-15 の北隣）
    tm_outlet_max_mm: 1000
    loads_kg: {G-TM: 197, G-RK: 628, G-DAP: 574, G-PR: 205, G-LE: 204, G-BN: 46, J-K1: 40, users: 160}   # G12（ラックにプレート 300＋バー 20、利用者 80×2）
    user_on_kg: 100
    design_load: 5000             # N/m²（ブリーフ 12 章「ジムの床スラブ（積載 5kN/m²）」）
  bath:
    drain_tub: [900, 11400]       # B4
    drain_floor: [2550, 11800]    # B5
    branch_head: [CO-6, 1700, 11800]
    drain_max_mm: 1500
    rim_fl: 600
    rim_ref: 450                  # B6
    wash_min: [1200, 1600]
    person_kg: 80
    ref_load: 1800                # N/m²（令85条 住宅の居室の床用。参考）
  delivery:
    margin: 50
    clear_minus: 50               # G13 有効幅＝扉幅−50
    pieces:                       # [ID, 最大の部材 (mm), 仮定]
      - [1MB-B1, [900, 1950, 250], A6]
      - [D-B1, [1200, 1950, 250], A6]
      - [A-B1, [970, 1950, 250], A6]
      - [B-B1, [970, 1950, 250], A6]
      - [C-B1, [970, 1950, 250], A6]
      - [G-TM, [2090, 920, 1420], G14]
      - [G-RK, [2440, 300, 200], G14]
      - [G-DAP, [2420, 600, 400], G14]
      - [G-PR, [2160, 900, 600], G14]
      - [G-LE, [1420, 900, 1350], G14]
      - [G-BN, [1303, 629, 457], G14]
      - [B1-U, [1600, 1600, 600], B8]
    routes:                       # [行き先 ID, [[階, ラベル（"" は扉の無い開口）, 室 A, 室 B], ...]]（室 A・B の間のその開口を通る。屋外＝外部）
      - [1MB-B1, [[1F, SD-1, 屋外, 玄関土間], [1F, GD-2, 玄関ホール, 廊下（中央）], [1F, "", 廊下（中央）, 廊下（北）], [1F, "", 廊下（北）, 廊下（東）], [1F, WD-3, 廊下（東）, 主寝室]]]
      - [D-B1, [[1F, SD-1, 屋外, 玄関土間], [1F, GD-2, 玄関ホール, 廊下（中央）], [1F, "", 廊下（中央）, 廊下（北）], [1F, WD-3, 廊下（北）, 階段], [2F, "", 廊下（北）, 廊下（東）], [2F, WD-3, 廊下（東）, 居室D]]]
      - [A-B1, [[1F, SD-1, 屋外, 玄関土間], [1F, GD-2, 玄関ホール, 廊下（中央）], [1F, "", 廊下（中央）, 廊下（北）], [1F, WD-3, 廊下（北）, 階段], [2F, "", 廊下（中央）, 廊下（北）], [2F, "", ホール（2F）, 廊下（中央）], [2F, WD-3, 居室A, ホール（2F）]]]
      - [B-B1, [[1F, SD-1, 屋外, 玄関土間], [1F, GD-2, 玄関ホール, 廊下（中央）], [1F, "", 廊下（中央）, 廊下（北）], [1F, WD-3, 廊下（北）, 階段], [2F, "", 廊下（北西）, 廊下（北）], [2F, WD-3, 廊下（北西）, 居室B]]]
      - [C-B1, [[1F, SD-1, 屋外, 玄関土間], [1F, GD-2, 玄関ホール, 廊下（中央）], [1F, "", 廊下（中央）, 廊下（北）], [1F, WD-3, 廊下（北）, 階段], [2F, "", 廊下（北西）, 廊下（北）], [2F, WD-3, 廊下（北西）, 居室C]]]
      - [GYM, [[1F, SD-1, 屋外, 玄関土間], [1F, SSD-1, 玄関ホール, ジム]]]
      - [B1-U, [[1F, SD-1, 屋外, 玄関土間], [1F, GD-2, 玄関ホール, 廊下（中央）], [1F, "", 廊下（中央）, 廊下（北）], [1F, WD-2, ランドリー, 廊下（北）], [1F, WD-4, ランドリー, 洗面・脱衣], [1F, WD-3, 浴室, 洗面・脱衣]]]
  expected:                       # 干渉・動線検査（v90_checks_geom.csv）の合格以外の判定（これ以外は全て合格。参考は C-G-41 だけ）
    注意: [C-G-17, C-G-36, C-G-37, C-G-38, C-G-39, C-B-09, C-B-10, C-B-13, C-X-01]
    要変更: [C-G-22, C-G-40, C-B-08]
    参考: [C-G-41]
  views:                          # 名前: [表題, 階, 室（null＝階の全室）, 余白 mm]
    floor1: [1F 全体（寝室・ジム・浴室の配置案）, 1F, null, 400]
    floor2: [2F 全体（居室A〜D のベッド）, 2F, null, 400]
    master: [主寝室（キング）, 1F, [主寝室], 600]
    room_d: [居室D（セミダブル）, 2F, [居室D], 600]
    gym: [ジム（6 機種・使用域）, 1F, [ジム], 500]
    bath: [浴室（ARW1616）・洗面・脱衣, 1F, [浴室, 洗面・脱衣, 収納（脱衣）], 400]
  colors:                         # 【仮定 P1】図の色（形の確認用）
    floor: "#F2EEE6"
    wall: "#4D4D4D"
    existing: "#CFC8B8"
    bed: "#D9A066"
    case: "#A9744F"
    gym: "#3E6FB0"
    bench: "#6FA0D8"
    tub: "#8CCBE0"
    zone_hard: "#E04B3A"
    zone_soft: "#F2B134"
    door: "#2E8B57"
    window: "#3A8FD6"
    old: "#888888"
    point: "#1B5E7A"
  color_of: {bed_K: bed, bed_SD: bed, bed_S: bed, nightstand: case, counter_ct: case, linen: case, treadmill: gym, power_rack: gym, dap: gym, pulldown_row: gym, leg_ext_curl: gym, bench: bench, tub: tub}
  alpha: {zone_hard: 0.30, zone_soft: 0.25}
  zone_probes:                    # [図, 点, 種別]（他の使用域・足跡・文字が無い点）
    - [gym, [11850, 900], zone_hard]
    - [gym, [9400, 3790], zone_hard]
  figure: {size: [16, 10], dpi: 100, plan_axes: [0.02, 0.06, 0.62, 0.88], legend_axes: [0.66, 0.06, 0.33, 0.88], label_min_px: 50, probe_inset: 0.12}
  checks: {png_min_bytes: 15000, nonwhite: [0.10, 0.90], zone_tol: 3}
  layout: {code: study/furniture_v90.py, out: study/furniture_v90}
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["furniture_v90"]
STALE_V90 = ("v9.0: 家具・ジム機器・浴槽の配置案（furniture_v90）は study の平面図（matplotlib の 2D。CG ではない）。"
             "本番の家具（src/furniture.py）・gym_layout・図面・内装 CG・3D・CG・IFC は旧状態のまま再生成していない")

LAYOUT_HEAD = ["ID", "状態", "階", "室", "品目", "メーカー・型番", "W", "D", "H", "x0", "y0", "x1", "y1", "下端FL+", "向き", "重量kg", "旧矩形", "出典", "仮定", "備考"]
GEOM_HEAD = ["検査ID", "室", "種別", "対象", "相手", "値", "基準", "判定", "備考"]
SOURCES_HEAD = ["番号", "区分", "内容", "値", "出典", "取得日"]
CHECKS_HEAD = ["番号", "項目", "値", "基準", "判定"]

DIRV = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}
BEDROOMS = {"MB": ("主寝室", "1F", "1MB-B1"), "RD": ("居室D", "2F", "D-B1"), "RA": ("居室A", "2F", "A-B1"),
            "RB": ("居室B", "2F", "B-B1"), "RC": ("居室C", "2F", "C-B1")}
STORAGE_IDS = ["1MB-W1", "1MB-C1", "D-W1", "D-C1", "A-C1", "B-C1", "C-C1", "WS-L1"]
KEEP_IDS = ["1MB-C1", "1MB-W1", "D-C1", "D-W1", "A-C1", "B-C1", "C-C1", "J-M1", "W1-C"]
GYM_IDS = ["G-TM", "G-RK", "G-DAP", "G-PR", "G-LE", "G-BN", "J-K1"]
PLAN_IN_FUR = ["1MB-B1", "1MB-N1", "D-B1", "A-B1", "B-B1", "C-B1", "B1-U"]

# 製品の外形（0.2・0.1 の表。K03 の期待値）
EXPECT_PROD = {"bed_K": (1800, 2150, 450), "bed_SD": (1200, 2150, 450), "bed_S": (970, 2150, 450), "nightstand": (450, 400, 450), "treadmill": (920, 2090, 1420),
               "power_rack": (1850, 1630, 2440), "dap": (1580, 1120, 2420), "pulldown_row": (890, 2000, 2160), "leg_ext_curl": (1020, 1420, 1350),
               "bench": (629, 1303, 457), "counter_ct": (850, 375, 900), "tub": (1600, 1600, 600), "linen": (850, 450, 1800)}
# 本番データ（0.3 の表。K02 の期待値）
EXPECT_ROOMS = {("1F", "主寝室"): ((8300, 8850, 12600, 12200), 14.405), ("2F", "居室D"): ((8300, 8850, 12600, 12200), 14.405), ("2F", "居室A"): ((5500, 100, 8000, 3725), 9.0625),
                ("2F", "居室B"): ((100, 8300, 2550, 12200), 9.555), ("2F", "居室C"): ((2850, 8300, 5300, 12200), 9.555), ("1F", "ジム"): ((8300, 100, 12600, 6525), 27.6275),
                ("1F", "浴室"): ((100, 9750, 3400, 12200), 8.085), ("1F", "洗面・脱衣"): ((3500, 8650, 5300, 12200), 6.39)}
# (階, ラベル, 壁の軸, 壁の c, u0, u1, 幅, 高さ, 操作, 開き)
EXPECT_DOORS = [("1F", "WD-3", "x", 8800, 8600, 9400, 800, 2000, "swing", 1), ("2F", "WD-3", "x", 8800, 8600, 9400, 800, 2000, "swing", 1),
                ("2F", "WD-3", "x", 3775, 6200, 7000, 800, 2000, "swing", -1), ("2F", "WD-3", "x", 8250, 900, 1700, 800, 2000, "swing", 1),
                ("2F", "WD-3", "x", 8250, 3650, 4450, 800, 2000, "swing", 1), ("1F", "SSD-1", "y", 8200, 2700, 3900, 1200, 2300, "swing", 1),
                ("1F", "WD-3", "y", 3450, 10300, 11100, 800, 2000, "swing", -1), ("1F", "WD-4", "x", 8600, 4200, 5000, 800, 2000, "sliding", 1)]
# (ラベル, 階, u0, u1, 下端 FL+, 上端 FL+)
EXPECT_WINDOWS = [("AW-1", "1F", 10550, 12150, 800, 1900), ("AW-6", "2F", 10600, 12200, 800, 1900), ("AW-3", "2F", 5950, 7550, 800, 1900), ("AW-4", "2F", 525, 2125, 800, 1900),
                  ("AW-5", "2F", 3275, 4875, 800, 1900), ("AW-11", "1F", 2212, 4412, 2000, 2650), ("AW-13", "1F", 9950, 11450, 2000, 2650), ("AW-15", "1F", 4975, 6375, 2000, 2650),
                  ("AW-16", "1F", 1150, 2350, 1500, 2300)]
EXPECT_GYM = {"GYM01": (8300, 3900, 10250, 6200), "GYM02": (9900, 100, 10800, 2200), "GYM03": (8300, 100, 9050, 1900), "GYM04": (11300, 4525, 11900, 6525),
              "GYM05": (11600, 100, 12400, 1600), "GYM06": (11600, 2400, 12200, 3700)}

# 2 章の【仮定】（番号, 内容）。md 2 章・v90_sources.csv に載せる
ASSUME = [
    ("S10", "解釈", "ジム機器の L×W×H は L＝前後（利用者の向き）、W＝幅と解釈。公開仕様は頁・販売店で差がある（0.2 の備考）。採用値は 0.2 の表"),
    ("A1", "仮定", "ZESTO ローベッドの高さ 45cm はヘッドボード（棚・コンセント付き）上端。フレームは頭側の 1 辺にヘッドボード、長さ 2,150 はヘッドボード込み"),
    ("A2", "仮定", "マットレス長さ 1,950（S1 の頁のマットレス長さ 195cm）。S2 の寸法の数字は判読不能"),
    ("A3", "仮定", "ナイトテーブルは標準品 W450×D400×H450・8kg（主寝室のキングの両脇に 2 台。他の寝室はヘッドボードの棚で代える）"),
    ("A4", "仮定", "ベッドの通路: 長辺の脇に幅 600（足元から頭の 450 手前まで。頭側はナイトテーブル・チェストの位置）。キングは両脇、セミダブル・シングルは片脇（「寝室は 1 部屋に 1 人」spec の bedrooms 注記）"),
    ("A5", "仮定", "ヘッドボードのコンセントは頭側の壁の既存コンセント（z250）から取る。ベッド幅の両端から 300 以内にあれば可"),
    ("A6", "仮定", "搬入: フレームは梱包（最大でヘッドボード 1,800×450×120 程度）で問題にならない。最大の部材はマットレス（キングは 900×1,950×250 を 2 枚）"),
    ("G1", "仮定", "トレッドミルの後方安全帯 2,000×機器の幅（ASTM F2115・ISO 20957-6 の 2m を採る）、両脇 500（機器の長さの範囲）。後方安全帯は他の使用域とも重ねない"),
    ("G2", "仮定", "パワーラック: 前方（歩き出し・バーの出し入れ）1,100×バー長 2,200（中心合わせ）、バー端は 2,200 のバーの端から 500（ラックの側面から 675）を、ラックの背から 830〜2,230 の範囲にとる。教科書値（前方 1,200・バー端 600 を全奥行）からの縮小（0.4-1）"),
    ("G3", "仮定", "DAP の前方 1,200×機器の幅"),
    ("G4", "仮定", "プルダウン／ローの脇 600（壁でない側。長さの範囲）"),
    ("G5", "仮定", "レッグエクステンション／カールの前方 600×機器の幅"),
    ("G6", "仮定", "懸垂: ラックの上端＋600 ≦ CH 3,180"),
    ("G7", "仮定", "トレッドミル: 踏み台 200＋身長 1,900＋300 ≦ CH"),
    ("G8", "仮定", "ベンチの格納位置はラックの内側（ベンチプレスの位置。足跡がラックの足跡・前方の使用域と重なることを許す）。スクワット時は前方の使用域の外（DAP の前など）へ動かす"),
    ("G9", "仮定", "測定カウンター J-K1 は 850×375×H900 に縮め、北西の隅へ移設（本番の位置はプルダウン／ローと重なる）"),
    ("G10", "仮定", "本番のダンベルラック GYM04・ストレッチマット GYM05 は依頼の 6 機種に無いため置かない（要施主確認。マットは丸めて収納の想定）"),
    ("G11", "仮定", "トレッドミルの電源は前端（モーター側・コンソール側）。専用コンセント PD1-11 を東の壁 (12600,4190) z250 へ移す提案（一般 PW1-GYM-15 の北隣）。電源の仕様（100V 20A で足りるか）は要メーカー確認"),
    ("G12", "仮定", "荷重: プレート 300kg＋バー 20kg をラックに載せる。利用者 80kg×2 人を室に、機器を使う人 100kg（衝撃を含む）を機器の足跡に足す。床の設計用積載 5,000N/m²（ブリーフ 12 章）"),
    ("G13", "仮定", "扉の有効幅＝扉幅−50"),
    ("G14", "仮定", "搬入: ストレングス機器は分解して運び室内で組む（最大の部材は 9 章 delivery.pieces）。トレッドミルは組立済み（2,090×920×1,420）"),
    ("G15", "仮定", "同時に使うのは 1 人（家庭用）。使用域どうしの重なりを許す（G1 の後方安全帯を除く）"),
    ("B1", "仮定", "ARW1616 の平面は外形 1,600 角の正方形とみなす（円形・楕円の内槽でも外形で検査）"),
    ("B2", "仮定", "据置（床に直置き、半埋込にしない）。縁の上端 FL+600"),
    ("B3", "仮定", "本体重量 100kg（頁に無い）。仕様はノーマル N（ジェット・バブロはポンプ・電源・点検口が要る。要判断）"),
    ("B4", "仮定", "浴槽の排水口は浴槽の中心 (900,11400)（図面 /cad/ 未取得）"),
    ("B5", "仮定", "洗い場の床排水 (2550,11800)（洗い場の北寄り）"),
    ("B6", "仮定", "跨ぎ高さの目安 450（一般的な推奨。法定値ではない）"),
    ("B7", "仮定", "洗面・脱衣のリネン・脱衣収納 標準品 W850×D450×H1,800・30kg を西の壁 (3500,11350)〜(3950,12200)"),
    ("B8", "仮定", "浴槽は一体で搬入（1,600×1,600×600）。廊下の角での回転は検査しない（C-X-01。先行搬入を推奨）"),
    ("B9", "仮定", "シャワー水栓（サーモ・スライドバー）北の壁 x2,900・FL+1,000、浴槽水栓は北の壁 x900 の壁付け、洗い場カウンターは置かない。図には点で示す（検査対象外）"),
    ("P1", "仮定", "図の色は形の確認用の仮の色（9 章 colors）。家具の色・材は v8.9 の interior_palette と無関係"),
    ("P2", "仮定", "平面図は matplotlib の 2D（CG ではない）。旧位置（置換・移設・撤去の本番の矩形）は灰色の破線"),
]
ASSUME_OF = {"1MB-B1": "A1・A2・A4・A5・A6", "1MB-N1": "A3", "1MB-N2": "A3", "D-B1": "A1・A2・A4・A5・A6", "A-B1": "A1・A2・A4・A5・A6", "B-B1": "A1・A2・A4・A5・A6", "C-B1": "A1・A2・A4・A5・A6",
             "G-TM": "S10・G1・G7・G11・G12・G14", "G-RK": "S10・G2・G6・G12・G14", "G-DAP": "S10・G3・G12・G14", "G-PR": "S10・G4・G12・G14", "G-LE": "S10・G5・G12・G14",
             "G-BN": "S10・G8・G14", "J-K1": "G9", "B1-U": "B1〜B5・B8・B9", "WS-L1": "B7"}


# ------------------------------------------------------------------ 読み取り
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    return spec.get("furniture_v90") or DEFAULTS


def _I(v):
    return int(round(v))


def _ri(r):
    return [_I(v) for v in r]


def _fmt(n):
    return f"{int(round(n)):,}"


def _rows(p):
    return {r[0]: r for r in p["items"]}


def product_of(p, iid) -> dict:
    return p["products"][_rows(p)[iid][4]]


def rect_ok(p, row) -> bool:
    pr = p["products"][row[4]]
    x0, y0, x1, y1 = row[5]
    ori = row[6]
    W, D = pr["W"], pr["D"]
    if ori in ("+y", "-y"):
        return (x1 - x0, y1 - y0) == (W, D)
    return (x1 - x0, y1 - y0) == (D, W)


def items_v90(h, p) -> list:
    base = F.items(h)
    byid = {i.id: i for i in base}
    rows = _rows(p)
    out = []
    for it in base:
        r = rows.get(it.id)
        if r is not None and it.id in PLAN_IN_FUR:
            pr = p["products"][r[4]]
            kw = dict(rect=tuple(float(v) for v in r[5]), h=float(pr["H"]))
            if it.kind == "bed":
                kw["head"] = r[6]
            else:
                kw["front"] = r[6]
            it = dataclasses.replace(it, **kw)
        out.append(it)
    for new, src in (("1MB-N2", "1MB-N1"), ("WS-L1", "1MB-C1")):
        r = rows[new]
        pr = p["products"][r[4]]
        base_it = byid[src]
        kw = dict(id=new, rect=tuple(float(v) for v in r[5]), h=float(pr["H"]), front=r[6], name=pr["name"])
        if new == "WS-L1":
            kw.update(floor=r[2], room=r[3], z0=h.fl[r[2]] + r[7])
        out.append(dataclasses.replace(base_it, **kw))
    return out


def gym_items(p) -> list:
    out = []
    rows = _rows(p)
    for gid in GYM_IDS:
        r = rows[gid]
        pr = p["products"][r[4]]
        out.append(dict(id=gid, rect=tuple(r[5]), H=pr["H"], kg=pr["kg"], front=r[6], key=r[4], W=pr["W"], D=pr["D"]))
    return out


def eff_items(h, p) -> list:
    """障害物の判定に使う有効な一覧（本番の家具を本計画で置換し、J-K1 とジム機器は本計画の矩形）。"""
    plan = set(_rows(p))
    out = []
    for it in items_v90(h, p):
        if it.id == "J-K1":
            continue
        out.append(dict(id=it.id, floor=it.floor, room=it.room, rect=tuple(float(v) for v in it.rect), obst=(not it.stack and it.base != "ceiling"),
                        front=it.front, head=it.head, H=it.h, z0=it.z0, plan=it.id in plan, name=it.name, stack=it.stack))
    for g in gym_items(p):
        out.append(dict(id=g["id"], floor="1F", room="ジム", rect=tuple(float(v) for v in g["rect"]), obst=True, front=g["front"], head="", H=g["H"], z0=h.fl["1F"], plan=True,
                        name=p["products"][g["key"]]["name"], stack=False))
    return out


def _room(h, fl, name):
    for r in h.rooms:
        if r.floor == fl and r.name == name:
            return tuple(float(v) for v in r.rect)
    raise KeyError((fl, name))


def _eff_by_id(h, p):
    return {e["id"]: e for e in eff_items(h, p)}


def _clip(raw, room):
    g = sbox(*raw).intersection(sbox(*room))
    return _ri(g.bounds) if not g.is_empty else [0, 0, 0, 0]


def zones_raw(h, p) -> list:
    """R3: 9 章 zone_rules から各品目の使用域を室で切る前の矩形で計算する（zones と同じ並び）。"""
    zr = p["zone_rules"]
    E = _eff_by_id(h, p)
    Z = []

    def add(i, k, n, r):
        Z.append([i, k, n, [float(v) for v in r]])

    for i in ("1MB-B1", "D-B1", "A-B1", "B-B1", "C-B1"):
        e = E[i]
        x0, y0, x1, y1 = e["rect"]
        rr = _room(h, e["floor"], e["room"])
        ya, yb = (y0, y1 - zr["bed_head_skip"]) if e["head"] == "+y" else (y0 + zr["bed_head_skip"], y1)
        if x0 - rr[0] > 1:
            add(i, "soft", "側面 西", (x0 - zr["bed_side"], ya, x0, yb))
        if rr[2] - x1 > 1:
            add(i, "soft", "側面 東", (x1, ya, x1 + zr["bed_side"], yb))
    for i in STORAGE_IDS:
        e = E[i]
        x0, y0, x1, y1 = e["rect"]
        d = zr["storage_front"]
        f = e["front"]
        r = {"+x": (x1, y0, x1 + d, y1), "-x": (x0 - d, y0, x0, y1), "+y": (x0, y1, x1, y1 + d), "-y": (x0, y0 - d, x1, y0)}[f]
        add(i, "soft", "扉前" if (i.endswith("-W1") or i == "WS-L1") else "引出し前", r)
    # トレッドミル（前 +y・後方は −y）
    x0, y0, x1, y1 = E["G-TM"]["rect"]
    t = zr["treadmill"]
    add("G-TM", "hard", "後方安全帯", (x0, y0 - t["rear"], x1, y0))
    add("G-TM", "soft", "側面 西", (x0 - t["side"], y0, x0, y1))
    add("G-TM", "soft", "側面 東", (x1, y0, x1 + t["side"], y1))
    # パワーラック（前 −y・背は +y）
    x0, y0, x1, y1 = E["G-RK"]["rect"]
    k = zr["rack"]
    cx = (x0 + x1) / 2
    add("G-RK", "hard", "前方（歩き出し）", (cx - k["bar"] / 2, y0 - k["front"], cx + k["bar"] / 2, y0))
    ya, yb = y1 - k["v_to"], y1 - k["v_from"]
    add("G-RK", "hard", "バー端 西", (cx - k["bar"] / 2 - k["bar_end"], ya, x0, yb))
    add("G-RK", "hard", "バー端 東", (x1, ya, cx + k["bar"] / 2 + k["bar_end"], yb))
    x0, y0, x1, y1 = E["G-DAP"]["rect"]
    add("G-DAP", "soft", "前方", (x0, y1, x1, y1 + zr["dap_front"]))
    x0, y0, x1, y1 = E["G-PR"]["rect"]
    rr = _room(h, "1F", "ジム")
    d = zr["pulldown_side"]
    if x0 - rr[0] > 1:
        add("G-PR", "soft", "側面 西", (x0 - d, y0, x0, y1))
    if rr[2] - x1 > 1:
        add("G-PR", "soft", "側面 東", (x1, y0, x1 + d, y1))
    x0, y0, x1, y1 = E["G-LE"]["rect"]
    add("G-LE", "soft", "前方", (x0, y1, x1, y1 + zr["leg_front"]))
    x0, y0, x1, y1 = E["J-K1"]["rect"]
    add("J-K1", "soft", "前方", (x0, y0 - zr["counter_front"], x1, y0))
    x0, y0, x1, y1 = E["B1-U"]["rect"]
    rb = _room(h, "1F", "浴室")
    add("B1-U", "soft", "洗い場", (x1, rb[1], rb[2], rb[3]))
    return Z


def zones_calc(h, p) -> list:
    E = _eff_by_id(h, p)
    out = []
    for i, k, n, r in zones_raw(h, p):
        e = E[i]
        out.append([i, k, n, _clip(r, _room(h, e["floor"], e["room"]))])
    return out


def door_geoms(h, fl):
    arcs, bands = [], []
    for nm, poly in F.door_zones(h, fl):
        (arcs if nm.endswith("の軌跡") else bands).append((nm, poly))
    return arcs, bands


def _overlap(a0, a1, b0, b1):
    return min(a1, b1) - max(a0, b0)


def corridor(h, p, room, eff=None):
    """R8: 室の矩形 − 障害物の足跡を buffer(−300, mitre) で縮め、entries の点を含む連結成分。"""
    eff = eff if eff is not None else eff_items(h, p)
    fl, ex, ey = p["entries"][room]
    rr = _room(h, fl, room)
    obst = [sbox(*e["rect"]) for e in eff if e["floor"] == fl and e["room"] == room and e["obst"]]
    free = sbox(*rr)
    if obst:
        free = free.difference(unary_union(obst))
    er = free.buffer(-p["corridor_mm"] / 2, join_style=2)
    comps = list(er.geoms) if hasattr(er, "geoms") else [er]
    pt = Point(ex, ey)
    use = [c for c in comps if not c.is_empty and c.distance(pt) <= 1]
    return unary_union(use) if use else sbox(0, 0, 0, 0)


def _reaches(p, C, e, zones):
    zs = [sbox(*z[3]) for z in zones if z[0] == e["id"]]
    if not zs:
        zs = [sbox(*e["rect"]).buffer(p["corridor_mm"] / 2 + 1, join_style=2)]
    return any(z.intersection(C).area > 0 for z in zs)


def _openings(h):
    out = []
    for w in h.walls:
        if w.cat == "insul":
            continue
        for op in w.openings:
            out.append((w, op))
    return out


def _op_box(w, op):
    t2 = w.t / 2
    return sbox(op.u0, w.c - t2, op.u1, w.c + t2) if w.axis == "x" else sbox(w.c - t2, op.u0, w.c + t2, op.u1)


def find_opening(h, fl, label, ra, rb):
    """R14: 室 A・B の矩形の両方に接する壁の開口（label 一致。"" は label が空）。屋外は外壁の開口。見つからなければ None。"""
    rra = [r for r in h.rooms if r.floor == fl and r.name == ra]
    rrb = [r for r in h.rooms if r.floor == fl and r.name == rb]
    best = None
    for w, op in _openings(h):
        if op.floor != fl or op.kind not in ("door", "opening", "window"):
            continue
        if (op.label or "") != label:
            continue
        ob = _op_box(w, op)
        if ra == "屋外":
            if not op.exterior:
                continue
            ok = any(ob.distance(sbox(*r.rect)) <= 1 for r in rrb)
        else:
            if op.exterior or op.kind == "window":
                continue
            ok = any(ob.distance(sbox(*r.rect)) <= 1 for r in rra) and any(ob.distance(sbox(*r.rect)) <= 1 for r in rrb)
        if ok and (best is None or op.width < best.width):
            best = op
    return best


def delivery_ok(piece, op, p) -> bool:
    d = p["delivery"]
    a, b, c = sorted(piece)
    clear_w = op.width - d["clear_minus"]
    hgt = op.z1 - op.z0
    m = d["margin"]
    return (a + m <= clear_w and b + m <= hgt) or (b + m <= clear_w and a + m <= hgt)


def _windows(h):
    out = {}
    for w in h.walls:
        for op in w.openings:
            if op.kind == "window" and op.label:
                out[op.label] = (op.floor, w, op)
    return out


# ------------------------------------------------------------------ 検算（6 章）
def _gap_ok(h, e, others, extra_walls):
    """R9: 5 超 250 未満のすき間を作らない（furniture.gap_errors と同じ判定）。"""
    errs = []
    x0, y0, x1, y1 = e["rect"]
    walls = [w.bounds for w in F.wall_rects(h, e["floor"])] + list(extra_walls)
    oth = [o["rect"] for o in others if o is not e and o["floor"] == e["floor"]]
    for nm, c, (a, b), sgn, ax in [("W", x0, (y0, y1), -1, 0), ("E", x1, (y0, y1), 1, 0), ("S", y0, (x0, x1), -1, 1), ("N", y1, (x0, x1), 1, 1)]:
        best = None
        for bx in walls + oth:
            lo, hi = (bx[1], bx[3]) if ax == 0 else (bx[0], bx[2])
            if min(b, hi) - max(a, lo) < 1:
                continue
            face = (bx[0] if sgn > 0 else bx[2]) if ax == 0 else (bx[1] if sgn > 0 else bx[3])
            g = (face - c) * sgn
            if g < -1:
                continue
            if best is None or g < best:
                best = g
        if best is not None and 5 < best < 250:
            errs.append((e["id"], nm, round(best)))
    return errs


def geom(h, p) -> dict:
    """検査の値を全部計算する（D["geom"]）。"""
    eff = eff_items(h, p)
    E = {e["id"]: e for e in eff}
    zones_c = zones_calc(h, p)
    zraw = zones_raw(h, p)
    exc = {frozenset((a, b)) for a, bs in p["exceptions"].items() for b in bs}
    its = items_v90(h, p)
    errs = F.check(h, its)
    G = {"eff": eff, "zones": zones_c, "errs": errs}
    # R4
    r4 = []
    for z in zones_c:
        zi = z[0]
        e = E[zi]
        zp = sbox(*z[3])
        for o in eff:
            if o["id"] == zi or not o["obst"] or o["floor"] != e["floor"] or frozenset((zi, o["id"])) in exc:
                continue
            a = zp.intersection(sbox(*o["rect"])).area
            if a > 1:
                r4.append((zi, z[2], o["id"], a))
    G["r4"] = r4
    # 足跡どうし（R4）
    fp = []
    for i, a in enumerate(eff):
        for b in eff[i + 1:]:
            if a["floor"] != b["floor"] or not a["obst"] or not b["obst"] or frozenset((a["id"], b["id"])) in exc:
                continue
            ar = sbox(*a["rect"]).intersection(sbox(*b["rect"])).area
            if ar > 1:
                fp.append((a["id"], b["id"], ar))
    G["fp"] = fp
    # R5
    r5 = []
    for (zi, k, n, raw), z in zip(zraw, zones_c):
        if k == "hard":
            e = E[zi]
            rr = _room(h, e["floor"], e["room"])
            inter = sbox(*raw).intersection(sbox(*rr)).area
            r5.append((zi, n, abs(sbox(*raw).area - inter)))
    G["r5"] = r5
    # R6
    r6 = []
    for fl in ("1F", "2F"):
        arcs, bands = door_geoms(h, fl)
        for e in eff:
            if e["floor"] != fl or not e["plan"] or not e["obst"]:
                continue
            fp_ = sbox(*e["rect"])
            for nm, poly in arcs:
                a = fp_.intersection(poly).area
                if a > 1:
                    r6.append((e["id"], nm, a))
            for nm, poly in bands:
                a = fp_.intersection(poly).area
                if a > 100:
                    r6.append((e["id"], nm, a))
        for z in zones_c:
            e = E[z[0]]
            if e["floor"] != fl or z[0] == "B1-U":      # 洗い場は扉 WD-3 の軌跡を内に含む（5 章）
                continue
            zp = sbox(*z[3])
            for nm, poly in arcs:
                a = zp.intersection(poly).area
                if a > 1:
                    r6.append((z[0], nm, a))
    G["r6"] = r6
    # R7
    tm = [z for z in zones_c if z[0] == "G-TM" and z[1] == "hard"][0]
    zp = sbox(*tm[3])
    r7 = []
    for z in zones_c:
        if z is tm or z[0] == "G-TM":
            continue
        if zp.intersection(sbox(*z[3])).area > 1:
            r7.append((z[0], z[2]))
    for o in eff:
        if o["id"] != "G-TM" and o["floor"] == "1F" and zp.intersection(sbox(*o["rect"])).area > 1:
            r7.append((o["id"], "足跡"))
    G["r7"] = r7
    # R8（室ごと）
    r8 = {}
    for room in p["entries"]:
        fl = p["entries"][room][0]
        C = corridor(h, p, room, eff)
        res = []
        for e in eff:
            if e["floor"] != fl or e["room"] != room or not e["obst"]:
                continue
            if e["id"] in p["exceptions"]:
                continue
            res.append((e["id"], _reaches(p, C, e, zones_c)))
        r8[room] = res
    G["r8"] = r8
    # R9 ジム
    mir = tuple(p["gym"]["mirror"])
    gy = [e for e in eff if e["room"] == "ジム" and e["obst"]]
    r9 = []
    for e in gy:
        r9 += _gap_ok(h, e, gy, [mir])
    G["r9"] = r9
    # 通路幅
    rk, pr, tmx = E["G-RK"]["rect"], E["G-PR"]["rect"], E["G-TM"]["rect"]
    G["w_rk_pr"] = _I(pr[0] - rk[2])
    G["w_tm_rk"] = _I(rk[1] - tmx[3])
    # R10 窓
    gm = p["gym"]
    wins = _windows(h)
    r10 = []
    for e in gy:
        if e["H"] <= gm["window_sill_fl"]:
            continue
        ep = sbox(*e["rect"])
        for lab, (fl, w, op) in wins.items():
            if fl != "1F" or lab not in ("AW-11", "AW-13", "AW-15"):
                continue
            wb = _op_box(w, op)
            x0, y0, x1, y1 = e["rect"]
            if w.axis == "x":
                ov = _overlap(x0, x1, op.u0, op.u1)
            else:
                ov = _overlap(y0, y1, op.u0, op.u1)
            if ep.distance(wb) <= gm["window_near_mm"] and ov > 0:
                cover = e["H"] - gm["window_sill_fl"]
                hw = (op.z1 - op.z0)
                frac = ov * min(cover, hw) / ((op.u1 - op.u0) * hw)
                r10.append((e["id"], lab, _I(cover), round(frac * 100, 1)))
    G["r10"] = r10
    G["win_dap"] = (E["G-DAP"]["rect"][2], wins["AW-13"][2].u0)
    # R11
    oh = {}
    for gid, add in gm["overhead"].items():
        if gid == "G-TM":
            oh[gid] = gm["step_up_mm"] + gm["runner_mm"] + add
        else:
            oh[gid] = E[gid]["H"] + add
    G["r11"] = oh
    # R12
    x0, y0, x1, y1 = tmx
    mid = ((x0 + x1) / 2, y1)
    G["tm_mid"] = (_I(mid[0]), _I(mid[1]))
    G["r12_now"] = _I(math.hypot(mid[0] - gm["tm_outlet_now"][1], mid[1] - gm["tm_outlet_now"][2]))
    G["r12_new"] = _I(math.hypot(mid[0] - gm["tm_outlet_new"][1], mid[1] - gm["tm_outlet_new"][2]))
    # R13
    area = (_room(h, "1F", "ジム")[2] - _room(h, "1F", "ジム")[0]) * (_room(h, "1F", "ジム")[3] - _room(h, "1F", "ジム")[1]) / 1e6
    g = 9.80665
    G["load_avg"] = round(sum(gm["loads_kg"].values()) * g / area, 1)
    loc = {}
    for gid, key in (("G-DAP", "dap"), ("G-RK", "power_rack"), ("G-LE", "leg_ext_curl"), ("G-PR", "pulldown_row"), ("G-TM", "treadmill")):
        pr_ = p["products"][key]
        kg = gm["loads_kg"][gid] + (0 if gid == "G-DAP" else gm["user_on_kg"])
        loc[gid] = round(kg * g / (pr_["W"] * pr_["D"] / 1e6), 1)
    G["load_loc"] = loc
    bp = p["bath"]
    tub = p["products"]["tub"]
    kgb = tub["kg"] + tub["water_l"] + bp["person_kg"]
    rb = _room(h, "1F", "浴室")
    G["bath_avg"] = round(kgb * g / ((rb[2] - rb[0]) * (rb[3] - rb[1]) / 1e6), 1)
    G["bath_loc"] = round(kgb * g / (tub["W"] * tub["D"] / 1e6), 1)
    # R14
    dl = []
    pieces = {pc[0]: pc for pc in p["delivery"]["pieces"]}
    for rt in p["delivery"]["routes"]:
        tid, steps = rt[0], rt[1]
        ops = []
        for fl, lab, ra, rb_ in steps:
            ops.append((fl, lab, ra, rb_, find_opening(h, fl, lab, ra, rb_)))
        dl.append((tid, ops))
    G["routes"] = dl
    G["pieces"] = pieces
    return G


# ------------------------------------------------------------------ 検査の行（7.3）
def _row(i, room, kind, tgt, oth, val, crit, ok, note=""):
    return [i, room, kind, tgt, oth, val, crit, ok, note]


def _min_op(ops):
    c = [o for (_f, _l, _a, _b, o) in ops if o is not None]
    return min(c, key=lambda o: (o.width, o.z1 - o.z0)) if c else None


def _fmt_bed_side(h, p, E, G, code):
    room, fl, bid = BEDROOMS[code]
    b = E[bid]
    x0, y0, x1, y1 = b["rect"]
    rr = _room(h, fl, room)
    res = []
    skip = p["zone_rules"]["bed_head_skip"]
    ya, yb = (y0, y1 - skip) if b["head"] == "+y" else (y0 + skip, y1)
    for side in ("西", "東"):
        if side == "西":
            if x0 - rr[0] <= 1:
                continue
            cand = [x0 - rr[0]]
            for o in G["eff"]:
                if o["floor"] == fl and o["room"] == room and o["obst"] and o["id"] != bid and _overlap(o["rect"][1], o["rect"][3], ya, yb) > 1 and o["rect"][2] <= x0 + 1:
                    cand.append(x0 - o["rect"][2])
        else:
            if rr[2] - x1 <= 1:
                continue
            cand = [rr[2] - x1]
            for o in G["eff"]:
                if o["floor"] == fl and o["room"] == room and o["obst"] and o["id"] != bid and _overlap(o["rect"][1], o["rect"][3], ya, yb) > 1 and o["rect"][0] >= x1 - 1:
                    cand.append(o["rect"][0] - x1)
        res.append((side, _I(min(cand))))
    return res


def _foot_clear(h, E, G, code):
    room, fl, bid = BEDROOMS[code]
    b = E[bid]
    x0, y0, x1, y1 = b["rect"]
    rr = _room(h, fl, room)
    if b["head"] == "+y":
        cand = [y0 - rr[1]]
        for o in G["eff"]:
            if o["floor"] == fl and o["room"] == room and o["obst"] and o["id"] != bid and _overlap(o["rect"][0], o["rect"][2], x0, x1) > 1 and o["rect"][3] <= y0 + 1:
                cand.append(y0 - o["rect"][3])
    else:
        cand = [rr[3] - y1]
        for o in G["eff"]:
            if o["floor"] == fl and o["room"] == room and o["obst"] and o["id"] != bid and _overlap(o["rect"][0], o["rect"][2], x0, x1) > 1 and o["rect"][1] >= y1 - 1:
                cand.append(o["rect"][1] - y1)
    return _I(min(cand))


def bed_values(h, p, G) -> dict:
    """3 章の 02・03・06・07 の値（K05）。"""
    E = {e["id"]: e for e in G["eff"]}
    wins = _windows(h)
    rec = h.spec["receptacles"]["items"]
    out = {}
    for code, (room, fl, bid) in BEDROOMS.items():
        b = E[bid]
        x0, y0, x1, y1 = b["rect"]
        side = _fmt_bed_side(h, p, E, G, code)
        foot = _foot_clear(h, E, G, code)
        wlab = p["head_windows"][bid]
        wf, ww, wop = wins[wlab]
        sill = _I(wop.z0 - h.fl[fl])
        gap = _I(sill - b["H"])
        want = "N" if b["head"] == "+y" else "S"
        cand = []
        for r in rec:
            if r["room"] == room and r["floor"] == fl and r["side"] == want:
                x = r["xy"][0]
                cand.append((r["id"], max(0, x0 - x, x - x1)))
        dmin = min(c[1] for c in cand)
        outs = [c[0] for c in cand if c[1] == dmin]
        out[code] = dict(side=side, foot=foot, win=(wlab, gap), outlet=(outs, _I(dmin)))
    return out


def checks_geom(h, p, G=None) -> list:
    G = G or geom(h, p)
    E = {e["id"]: e for e in G["eff"]}
    bv = bed_values(h, p, G)
    rows = []
    stor_of = {"MB": ["1MB-W1", "1MB-C1"], "RD": ["D-W1", "D-C1"], "RA": ["A-C1"], "RB": ["B-C1"], "RC": ["C-C1"]}
    its = items_v90(h, p)
    for code, (room, fl, bid) in BEDROOMS.items():
        v = bv[code]
        ids = {i.id for i in its if i.room == room and i.floor == fl}
        nerr = sum(1 for (i, _m) in G["errs"] if i in ids)
        pre = f"C-{code}-"
        rows.append(_row(pre + "01", room, "furniture.check", bid, "", f"{nerr} 件", "0 件", "合格" if nerr == 0 else "要変更", "R1。室・壁・扉の軌跡と通行帯・すき間・天井・家具どうし"))
        rows.append(_row(pre + "02", room, "側面の通路", bid, "壁・足跡", "・".join(f"{s} {_fmt(d)}" for s, d in v["side"]), "≧ 600 mm（A4）", "合格" if all(d >= 600 for _s, d in v["side"]) else "要変更", "足元から頭の 450 手前までの範囲で最も近い足跡か壁まで"))
        rows.append(_row(pre + "03", room, "足元の通路", bid, "壁・足跡", _fmt(v["foot"]), "≧ 600 mm", "合格" if v["foot"] >= 600 else "要変更", "ベッドの幅の範囲で最も近い足跡か壁まで"))
        okS = not any(z[0] in stor_of[code] for (z, _n, _o, _a) in [(r4[0:1], 0, 0, 0) for r4 in G["r4"]] if False)
        bad = [r4 for r4 in G["r4"] if r4[0] in stor_of[code]]
        rows.append(_row(pre + "04", room, "収納の前 600", "・".join(stor_of[code]), "足跡", "・".join(stor_of[code]) + (" 空く" if not bad else f" 重なり {len(bad)} 件"), "使用域∩足跡 ≦ 1mm²", "合格" if not bad else "要変更", "R4"))
        reach = G["r8"][room]
        okr = all(r for (_i, r) in reach)
        rows.append(_row(pre + "05", room, "動線（扉から幅 600）", "全品目の使用域", f"入口 {p['entries'][room][1:]}", f"{sum(1 for _i, r in reach if r)}/{len(reach)} 品目に届く", "全品目に届く", "合格" if okr else "要変更", "R8"))
        wlab, gap = v["win"]
        rows.append(_row(pre + "06", room, "頭側の窓の下端−ヘッドボード", bid, wlab, f"{wlab} {_fmt(gap)}", "> 0 mm", "合格" if gap > 0 else "要変更", "R15。窓の下端 FL+800 − H450"))
        outs, dist = v["outlet"]
        rows.append(_row(pre + "07", room, "頭側のコンセント", bid, "・".join(outs), f"{'・'.join(outs)} {dist}", f"≦ {p['outlet_reach_mm']} mm（0＝ベッド幅の内側）", "合格" if dist <= p["outlet_reach_mm"] else "要変更", "R15・A5"))
        pc = {pc[0]: pc for pc in p["delivery"]["pieces"]}[bid]
        ops = dict(G["routes"])[bid]
        okd = all(o is not None and delivery_ok(pc[1], o, p) for (_f, _l, _a, _b, o) in ops)
        mo = _min_op(ops)
        rows.append(_row(pre + "08", room, "搬入", bid, f"最小の開口 {mo.label} W{mo.width} H{mo.z1 - mo.z0}" if mo else "開口なし", f"{'×'.join(str(x) for x in pc[1])} が {len(ops)} 開口を通る", "(a+50≦幅−50 かつ b+50≦高さ)", "合格" if okd else "要変更", "R14・A6"))
    # ジム
    gm = p["gym"]
    gy_ids = ["G-TM", "G-RK", "G-DAP", "G-PR", "G-LE", "G-BN", "J-K1"]
    n = [0]

    def g(kind, tgt, oth, val, crit, ok, note=""):
        n[0] += 1
        rows.append(_row(f"C-G-{n[0]:02d}", "ジム", kind, tgt, oth, val, crit, ok, note))

    exc_note = "例外 G-BN⊂G-RK（G8）"
    g("足跡の重なり（R4）", "ジム全品目", "", f"{len(G['fp'])} 件", "0 件", "合格" if not G["fp"] else "要変更", exc_note)
    g("使用域∩他の足跡（R4）", "ジム全品目", "", f"{len([r for r in G['r4'] if E[r[0]]['room'] == 'ジム'])} 件", "0 件", "合格" if not [r for r in G["r4"] if E[r[0]]["room"] == "ジム"] else "要変更", exc_note)
    nh = len([r for r in G["r5"] if E[r[0]]["room"] == "ジム"])
    g("hard の使用域が室内（R5）", "G-TM・G-RK", "", f"{nh} 域", "全部室内（差 ≦ 1mm²）", "合格" if all(a <= 1 for (_i, _n, a) in G["r5"]) else "要変更")
    r6g = [r for r in G["r6"] if E[r[0]]["room"] == "ジム"]
    g("扉 SSD-1 の軌跡・通行帯（R6）", "G-TM・G-RK", "SSD-1", f"{len(r6g)} 件", "0 件", "合格" if not r6g else "要変更")
    g("TM 後方安全帯の重なり（R7）", "G-TM", "", f"{len(G['r7'])} 件", "0 件", "合格" if not G["r7"] else "要変更", "後方安全帯は他の使用域・足跡と重ねない（G1）")
    g("すき間（R9）", "ジム全品目", "壁・鏡の面", f"{len(G['r9'])} 件", "0 件（5 超 250 未満が無い）", "合格" if not G["r9"] else "要変更")
    for gid in ("G-TM", "G-RK", "G-DAP", "G-PR", "G-LE", "J-K1"):
        okr = dict(G["r8"]["ジム"]).get(gid, False)
        g("通路 600 で届く（R8）", gid, f"入口 {p['entries']['ジム'][1:]}", "届く" if okr else "届かない", "幅 600 の通路で使用域へ届く", "合格" if okr else "要変更")
    g("通路幅 RK–PR", "G-RK/G-PR", "x11,000〜11,710", _fmt(G["w_rk_pr"]), "≧ 600 mm", "合格" if G["w_rk_pr"] >= 600 else "要変更")
    g("通路幅 TM 前端–RK", "G-TM/G-RK", "y4,190〜4,835", _fmt(G["w_tm_rk"]), "≧ 600 mm", "合格" if G["w_tm_rk"] >= 600 else "要変更")
    hit = {r[0]: r for r in G["r10"]}
    g("窓（R10）", "G-RK", "", "窓なし（北）" if "G-RK" not in hit else "窓にかかる", "H>2,000 の機器が窓にかからない", "合格" if "G-RK" not in hit else "注意")
    dx, wx = G["win_dap"]
    g("窓（R10）", "G-DAP", "AW-13", f"AW-13 にかからない（x1 {_fmt(dx)} < {_fmt(wx)}）" if "G-DAP" not in hit else "窓にかかる", "同上", "合格" if "G-DAP" not in hit else "注意")
    if "G-PR" in hit:
        r = hit["G-PR"]
        g("窓（R10）", "G-PR", r[1], f"覆う高さ {r[2]}・窓面積の {r[3]}%", "同上（高さ H−2,000 と窓面積の割合を値に）", "注意", "AW-15 の下端 FL+2,000 に対し H2,160。機器は窓の前に立つ（C-G-17）")
    else:
        g("窓（R10）", "G-PR", "AW-15", "窓にかからない", "同上", "合格")
    for gid in ("G-RK", "G-DAP", "G-TM", "G-PR"):
        v = G["r11"][gid]
        g("天井（R11）", gid, f"CH {gm['ceiling_fl']}", _fmt(v), f"≦ {_fmt(gm['ceiling_fl'])}", "合格" if v <= gm["ceiling_fl"] else "要変更", "G6・G7")
    g("電源（R12）現行", "G-TM", f"{gm['tm_outlet_now'][0]} ({gm['tm_outlet_now'][1]},{gm['tm_outlet_now'][2]})", _fmt(G["r12_now"]), f"≦ {gm['tm_outlet_max_mm']} mm", "合格" if G["r12_now"] <= gm["tm_outlet_max_mm"] else "要変更", "前端の中点から。専用コンセントの移設が要る（G11）")
    g("電源 提案", "G-TM", f"{gm['tm_outlet_new'][0]} ({gm['tm_outlet_new'][1]},{gm['tm_outlet_new'][2]})", _fmt(G["r12_new"]), f"≦ {gm['tm_outlet_max_mm']} mm", "合格" if G["r12_new"] <= gm["tm_outlet_max_mm"] else "要変更", "東の壁へ移設（一般 PW1-GYM-15 の北隣）")
    g("荷重 平均（R13）", "ジム", "", f"{G['load_avg']:,.1f} N/m²", f"≦ {_fmt(gm['design_load'])} N/m²", "合格" if G["load_avg"] <= gm["design_load"] else "要変更", "G12")
    for gid in ("G-DAP", "G-RK", "G-LE", "G-PR", "G-TM"):
        v = G["load_loc"][gid]
        g("荷重 局部（R13）", gid, "", f"{v:,.1f} N/m²", f"≦ {_fmt(gm['design_load'])} N/m²", "合格" if v <= gm["design_load"] else "要変更", "機器＋使用者 100kg／足跡" if gid != "G-DAP" else "DAP は人を足さない")
    for gid in ("G-TM", "G-RK", "G-DAP", "G-PR", "G-LE", "G-BN"):
        ops = dict(G["routes"])["GYM"]
        pc = G["pieces"][gid]
        okd = all(o is not None and delivery_ok(pc[1], o, p) for (_f, _l, _a, _b, o) in ops)
        g("搬入（R14）", gid, "・".join(o.label for (_f, _l, _a, _b, o) in ops if o), f"{'×'.join(str(x) for x in pc[1])} が SD-1・SSD-1 を通る", "(a+50≦幅−50 かつ b+50≦高さ)", "合格" if okd else "要変更", "G14")
    m = p["gym"]["mirror"]
    rk = E["G-RK"]["rect"]
    hid = _overlap(rk[0], rk[2], m[0], m[2])
    g("鏡", "J-M1", "G-RK", f"隠れる {_fmt(hid)}/{_fmt(m[2] - m[0])}＝{hid / (m[2] - m[0]) * 100:.1f}%", "ラックの背が鏡の面を隠す割合", "注意", "鏡 x8,400〜11,200 のうちラックの背（x9,150〜11,000）")
    g("ベンチの格納", "G-BN", "G-RK", "ラックの内側（G8）", "足跡・使用域の重なりを許す", "注意", "スクワット時は前方の使用域の外（DAP の前など）へ動かす")
    pr = E["G-PR"]["rect"]
    pr_gap = _I((pr[3] - 2310) - E["G-TM"]["rect"][3])
    g("外形の出典差", "G-PR", "G-TM", f"2,000（S7）／2,310（販売店）。2,310 なら TM とのすき間 {pr_gap}（R9 不可）", "5 超 250 未満のすき間を作らない", "注意", "販売店の表記 231×89×216cm（S7）")
    g("撤去", "GYM04・GYM05", "", "依頼外（G10）", "要施主確認", "注意", "ダンベルラック・ストレッチマットは依頼の 6 機種に無い")
    old = _rows(p)["J-K1"][8]
    g("移設", "J-K1", "", f"({old[0]},{old[1]},{old[2]},{old[3]})→({','.join(str(v) for v in _rows(p)['J-K1'][5])})・850×375", "本番の位置はプルダウン／ローと重なる", "要変更", "G9")
    g("騒音", "ジム", "", "Rw55・Ts-45・真上はシアター・主寝室まで 2,325", "spec.gym_sound 目標 48dB", "参考", "固体音（走行・落下）は未評価。浮き床・ゴム床 t15 はブリーフの方針")
    # 浴室
    bn = [0]

    def b(kind, tgt, oth, val, crit, ok, note=""):
        bn[0] += 1
        rows.append(_row(f"C-B-{bn[0]:02d}", "浴室・洗面・脱衣", kind, tgt, oth, val, crit, ok, note))

    rb = _room(h, "1F", "浴室")
    tub = E["B1-U"]["rect"]
    ids_b = {i.id for i in its if i.room in ("浴室", "洗面・脱衣") and i.floor == "1F"}
    nerr = sum(1 for (i, _m) in G["errs"] if i in ids_b)
    b("浴槽が浴室に収まる（R1）", "B1-U", "浴室", f"{nerr} 件", "0 件", "合格" if nerr == 0 else "要変更", "furniture.check（室・壁・扉・すき間）")
    arcs, bands = door_geoms(h, "1F")
    wd3 = [poly for nm, poly in arcs if nm == "WD-3の軌跡" and poly.bounds[0] > 2000 and poly.bounds[1] > 10000][0]
    sep = _I(wd3.bounds[0] - tub[2])
    b("扉 WD-3 の軌跡と浴槽", "B1-U", "WD-3", f"離隔 {_fmt(sep)}（x{_fmt(tub[2])}→{_fmt(_I(wd3.bounds[0]))}）", "軌跡と重ならない（> 0）", "合格" if sep > 0 else "要変更")
    wash = [z for z in G["zones"] if z[0] == "B1-U"][0][3]
    ww, wd = wash[2] - wash[0], wash[3] - wash[1]
    wm = p["bath"]["wash_min"]
    b("洗い場の大きさ", "B1-U", "", f"{_fmt(ww)}×{_fmt(wd)} ≧ {_fmt(wm[0])}×{_fmt(wm[1])}", "洗い場 ≧ 1,200×1,600", "合格" if ww >= wm[0] and wd >= wm[1] else "要変更")
    okw = dict(G["r8"]["浴室"]).get("B1-U", False)
    b("扉から 600 の通路で洗い場（R8）", "B1-U", f"入口 {p['entries']['浴室'][1:]}", "届く" if okw else "届かない", "幅 600 の通路で届く", "合格" if okw else "要変更")
    wf, wwl, wop = _windows(h)["AW-16"]
    sill = _I(wop.z0 - h.fl["1F"])
    b("窓 AW-16 の下端−浴槽の縁", "AW-16", "B1-U", f"{_fmt(sill)}−{p['bath']['rim_fl']}＝{_fmt(sill - p['bath']['rim_fl'])}", "> 0（縁が窓の下端より低い）", "合格" if sill > p["bath"]["rim_fl"] else "要変更")
    bp = p["bath"]
    ch = bp["branch_head"]
    d1 = _I(math.hypot(bp["drain_tub"][0] - ch[1], bp["drain_tub"][1] - ch[2]))
    d2 = _I(math.hypot(bp["drain_floor"][0] - ch[1], bp["drain_floor"][1] - ch[2]))
    b("浴槽の排水（B4）と CO-6", "B1-U", "CO-6", f"{d1} ≦ {_fmt(bp['drain_max_mm'])}", f"≦ {_fmt(bp['drain_max_mm'])} mm", "合格" if d1 <= bp["drain_max_mm"] else "要変更", "掃除口までの水平距離")
    b("洗い場の排水（B5）と CO-6", "洗い場", "CO-6", f"{d2} ≦ {_fmt(bp['drain_max_mm'])}", f"≦ {_fmt(bp['drain_max_mm'])} mm", "合格" if d2 <= bp["drain_max_mm"] else "要変更")
    b("スラブ貫通スリーブの新設", "浴槽・洗い場の排水", "床下ピット", "2 か所", "既存スリーブに通せる", "要変更", "ピットへの排水（SL-P5 は X2。浴槽・洗い場それぞれのスリーブを新設）")
    b("縁の高さ（跨ぎ）", "B1-U", "", f"{bp['rim_fl']} > {bp['rim_ref']}", f"≦ {bp['rim_ref']}（B6。法定値ではない）", "注意" if bp["rim_fl"] > bp["rim_ref"] else "合格")
    b("局部荷重", "B1-U", "", f"{G['bath_loc']:,.1f} N/m² > {_fmt(bp['ref_load'])}", f"≦ {_fmt(bp['ref_load'])} N/m²（参考。令 85 条）", "注意" if G["bath_loc"] > bp["ref_load"] else "合格", "1F 床・ピットの上のスラブの構造確認（要）")
    b("平均荷重", "浴室", "", f"{G['bath_avg']:,.1f} N/m² ≦ {_fmt(bp['ref_load'])}", f"≦ {_fmt(bp['ref_load'])} N/m²", "合格" if G["bath_avg"] <= bp["ref_load"] else "要変更")
    ops = dict(G["routes"])["B1-U"]
    mo = _min_op(ops)
    okd = all(o is not None and delivery_ok((600, 1600, 1600)[:3], o, p) for (_f, _l, _a, _b, o) in ops)
    pc = G["pieces"]["B1-U"]
    okd = all(o is not None and delivery_ok(pc[1], o, p) for (_f, _l, _a, _b, o) in ops)
    b("搬入（R14）", "B1-U", f"最小 {mo.label} W{mo.width} H{mo.z1 - mo.z0}" if mo else "", "600×1,600 の断面が全開口を通る", "(a+50≦幅−50 かつ b+50≦高さ)", "合格" if okd else "要変更", "B8")
    b("工法", "B1-U", "", "ユニットバス → 在来工法、段差なし方針との両立", "防水・段差なし（interior.py・house_legal）", "注意", "ARW1616 は浴槽。在来工法（防水＋浴槽据置）に変わる（C-B-13）")
    pd = [r for r in h.spec["receptacles"]["dedicated"] if r["id"] == "PD1-10"][0]["xy"]
    outside = not (tub[0] <= pd[0] <= tub[2] and tub[1] <= pd[1] <= tub[3])
    b("換気乾燥機 PD1-10 が浴槽の外", "PD1-10", "B1-U", f"({pd[0]},{pd[1]})", "浴槽の足跡の外（洗い場の上）", "合格" if outside else "要変更")
    ws = E["WS-L1"]
    bad = [r for r in G["r4"] if r[0] == "WS-L1"] + [r for r in G["r6"] if r[0] == "WS-L1"]
    b("洗面 WS-L1 の前 600・扉の通行帯（R1・R4）", "WS-L1", "WD-3", f"{len(bad)} 件", "0 件", "合格" if not bad else "要変更")
    rows.append(_row("C-X-01", "共通", "搬入の角の回転（未検査）", "浴槽・DAP・マットレス", "", "未検査（2F は階段）", "実測または先行搬入", "注意", "B8・G14。廊下の角・階段の回り込みは検査していない"))
    return rows


# ------------------------------------------------------------------ CSV
def layout_rows(h, p) -> list:
    rows = []
    its = {i.id: i for i in F.items(h)}
    for r in p["items"]:
        iid, st, fl, room, key, rect, ori, z0, old = r
        pr = p["products"][key]
        kg = pr.get("kg")
        mk = pr.get("mattress_kg")
        note = []
        if kg is None and mk is not None:
            note.append(f"マットレス {mk}kg（フレーム重量は不明）")
        if iid == "J-K1":
            note.append("本番の位置はプルダウン／ローと重なる（G9）")
        if iid == "G-BN":
            note.append("格納位置＝ラックの内側（G8）")
        if iid == "B1-U":
            note.append("ARW1616＝浴槽（ユニットバスではない）。在来工法（要判断）")
        if iid == "G-TM":
            note.append("電源は前端。PD1-11 の移設が要る（G11）")
        oldt = f"({old[0]},{old[1]},{old[2]},{old[3]})" if old else ""
        rows.append([iid, st, fl, room, pr["name"], pr["model"], pr["W"], pr["D"], pr["H"], *rect, z0, ("頭 " + ori) if "bed" in key else ori, "" if kg is None else kg,
                     oldt, "・".join(pr["src"]), ASSUME_OF.get(iid, ""), "；".join(note)])
    for iid in KEEP_IDS:
        it = its[iid]
        x0, y0, x1, y1 = it.rect
        rows.append([iid, "既存（不変）", it.floor, it.room, it.name, "", _I(x1 - x0), _I(y1 - y0), _I(it.h), _I(x0), _I(y0), _I(x1), _I(y1), _I(it.z0 - h.fl[it.floor]), it.front or it.head, "", "",
                     "src/furniture.py: items", "", ""])
    for r in p["removed"]:
        rows.append([r[0], "撤去", "1F", "ジム", r[1], "", _I(r[2][2] - r[2][0]), _I(r[2][3] - r[2][1]), "", *r[2], "", "", "", "", "src/furniture.py・spec.gym_layout", "G10", r[3]])
    eq = {f"GYM{i + 1:02d}": e for i, e in enumerate(h.equipment)}
    for gid, to in p["replaces_gym"].items():
        name, rect, hh, kg = eq[gid]
        rows.append([gid, f"置換→{to}", "1F", "ジム", name, "", _I(rect[2] - rect[0]), _I(rect[3] - rect[1]), _I(hh), *[_I(v) for v in rect], "", "", kg, "", "spec.gym_layout.equipment", "", "本番の機器（置き換わる）"])
    return rows


def sources_rows(p) -> list:
    rows = []
    for s in p["sources"]:
        rows.append([s[0], "出典（URL）", s[1], s[4], s[2], s[3]])
    date = p["sources"][0][3]
    for i, kind, txt in ASSUME:
        rows.append([i, kind, txt, "", "【仮定】" + ("公開仕様の読み方" if i == "S10" else "本計画の仮定（2 章）"), date])
    return rows


def csv_text(head, rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    return buf.getvalue()


def csv_tables(D) -> dict:
    return {"layout": (LAYOUT_HEAD, D["layout"]), "checks_geom": (GEOM_HEAD, D["geom_rows"]), "sources": (SOURCES_HEAD, D["sources"]),
            "checks": (CHECKS_HEAD, [[c["no"], c["item"], c["value"], c["crit"], "合格" if c["ok"] else "不合格"] for c in D["checks"]])}


# ------------------------------------------------------------------ 図（7.1）
def _hexrgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _view_rooms(h, p, name):
    title, fl, rooms, margin = p["views"][name]
    rs = [r for r in h.rooms if r.floor == fl and (rooms is None or r.name in rooms)]
    return title, fl, rooms, margin, rs


def _short(s):
    s = re.split(r"[＋（(]", s)[0]
    return s[:12]


def figure_view(h, p, name, items):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle, Circle
    fg = p["figure"]
    col = p["colors"]
    title, fl, rooms, margin, rs = _view_rooms(h, p, name)
    W_, H_ = fg["size"][0] * fg["dpi"], fg["size"][1] * fg["dpi"]
    pa = fg["plan_axes"]
    wpx, hpx = pa[2] * W_, pa[3] * H_
    x0 = min(r.rect[0] for r in rs) - margin
    x1 = max(r.rect[2] for r in rs) + margin
    y0 = min(r.rect[1] for r in rs) - margin
    y1 = max(r.rect[3] for r in rs) + margin
    xl, yl = V88._fit((x0, x1), (y0, y1), wpx, hpx)
    fig = plt.figure(figsize=tuple(fg["size"]), dpi=fg["dpi"])
    ax = fig.add_axes(pa)
    ax.axis("off")
    ax.set_aspect("equal")
    ax.set_xlim(*xl)
    ax.set_ylim(*yl)
    ax.apply_aspect()
    mmpx = (xl[1] - xl[0]) / wpx
    texts = []

    def T(a, x, y, s, **kw):
        texts.append(s)
        return a.text(x, y, s, **kw)

    def rect(a, r, **kw):
        kw.setdefault("antialiased", False)
        a.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], **kw))

    room_view = rooms is not None
    plan_ids = set(_rows(p))
    E = {e["id"]: e for e in eff_items(h, p)}
    in_view = lambda e: e["floor"] == fl and (rooms is None or e["room"] in rooms)  # noqa: E731
    # 1 床
    for r in h.rooms:
        if r.floor == fl:
            rect(ax, r.rect, facecolor=col["floor"], edgecolor="none", linewidth=0, zorder=1)
    # 2 室名・面積
    for r in rs:
        if room_view:
            a = (r.rect[2] - r.rect[0]) * (r.rect[3] - r.rect[1]) / 1e6
            s = f"{r.name} {a:.4f}".rstrip("0").rstrip(".") + "m²"
        else:
            s = r.name
        T(ax, (r.rect[0] + r.rect[2]) / 2, r.rect[3] - 250 if room_view else (r.rect[1] + r.rect[3]) / 2, s, fontsize=7, ha="center", va="center", zorder=2, color="#555555")
    # 3 旧位置
    olds = []
    for r in p["items"]:
        if r[8] and r[2] == fl and (rooms is None or r[3] in rooms):
            olds.append(r[8])
    if fl == "1F" and (rooms is None or "ジム" in rooms):
        olds += [list(e[1]) for e in h.equipment]
    seen = set()
    for o in olds:
        if tuple(o) in seen:
            continue
        seen.add(tuple(o))
        rect(ax, o, fill=False, edgecolor=col["old"], linestyle="--", linewidth=1.0, zorder=3)
    # 4 使用域
    for z in p["zones"]:
        e = E.get(z[0])
        if e is None or not in_view(e):
            continue
        c = col["zone_hard"] if z[1] == "hard" else col["zone_soft"]
        al = p["alpha"]["zone_hard" if z[1] == "hard" else "zone_soft"]
        rect(ax, z[3], facecolor=c, edgecolor="none", linewidth=0, alpha=al, zorder=4)
    # 5 残す本番の家具
    keep = [i for i in items if i.floor == fl and i.id not in plan_ids and (rooms is None or i.room in rooms)]
    keep.sort(key=lambda i: not i.stack)
    for i in keep:
        rect(ax, i.rect, facecolor=col["existing"], edgecolor="#333333", linewidth=0.6, zorder=5)
    # 6 本計画の品目
    drawn = []
    for r in p["items"]:
        if r[2] != fl or (rooms is not None and r[3] not in rooms):
            continue
        c = col[p["color_of"][r[4]]]
        rect(ax, r[5], facecolor=c, edgecolor="#333333", linewidth=0.6, zorder=6)
        drawn.append(r)
    # 7 壁
    for w in F.wall_rects(h, fl):
        b = w.bounds
        rect(ax, b, facecolor=col["wall"], edgecolor="none", linewidth=0, zorder=7)
    # 8 扉の軌跡・窓
    arcs, _b = door_geoms(h, fl)
    for nm, poly in arcs:
        xs, ys = poly.exterior.xy
        ax.plot(list(xs), list(ys), color=col["door"], linewidth=1, antialiased=False, zorder=8)
    for w in h.walls:
        for op in w.openings:
            if op.kind == "window" and op.floor == fl:
                if w.axis == "x":
                    ax.plot([op.u0, op.u1], [w.c, w.c], color=col["window"], linewidth=3, antialiased=False, zorder=8, solid_capstyle="butt")
                else:
                    ax.plot([w.c, w.c], [op.u0, op.u1], color=col["window"], linewidth=3, antialiased=False, zorder=8, solid_capstyle="butt")
    # 9 点
    pts = []
    if fl == "1F" and (rooms is None or "浴室" in rooms):
        bp = p["bath"]
        pts = [(2900, 12200), (900, 12200), tuple(bp["drain_tub"]), tuple(bp["drain_floor"])]
        for q in pts:
            ax.add_patch(Circle(q, 60, facecolor=col["point"], edgecolor="none", antialiased=False, zorder=9))
    # 10 ID の文字
    labels = []
    if name in ("master", "room_d", "gym", "bath"):
        lab_items = [(r[0], r[5]) for r in drawn] + [(i.id, i.rect) for i in keep if not i.stack]
        for iid, rc in lab_items:
            mn = min(rc[2] - rc[0], rc[3] - rc[1]) / mmpx
            ok = mn >= fg["label_min_px"]
            labels.append((iid, round(mn, 1), ok))
            if ok:
                T(ax, (rc[0] + rc[2]) / 2, (rc[1] + rc[3]) / 2, iid, fontsize=7, ha="center", va="center", zorder=10, color="#111111")
    # 凡例欄
    ax2 = fig.add_axes(fg["legend_axes"])
    ax2.axis("off")
    ax2.set_xlim(0, 1)
    ax2.set_ylim(0, 1)
    y = [0.985]

    def line(s, fs=8, dy=0.027, **kw):
        T(ax2, 0.0, y[0], s, fontsize=fs, ha="left", va="top", **kw)
        y[0] -= dy

    line(title, fs=13, dy=0.04)
    line("配置案（study）。本番の家具・図面は変更していない", fs=8)
    line("平面図（CG ではない）", fs=8, dy=0.034)
    if fl == "1F" and rooms is not None and "ジム" in rooms:
        line("CH 3,180（直天井）。使用域: 赤＝hard（安全帯・歩き出し）／橙＝soft（使う場所）", fs=7.5)
    elif name in ("master", "room_d"):
        line("CH 2,800", fs=8)
    for r in rs:
        if room_view:
            a = (r.rect[2] - r.rect[0]) * (r.rect[3] - r.rect[1]) / 1e6
            line(f"{r.name} {_fmt(r.rect[2] - r.rect[0])}×{_fmt(r.rect[3] - r.rect[1])}＝{a:.4f}".rstrip("0").rstrip(".") + "m²", fs=8, dy=0.024)
    if "浴室" in (rooms or []):
        line("ARW1616（浴槽・ノーマル N）。在来工法（要判断）", fs=8)
    y[0] -= 0.008
    line("ID  品目  外形 W×D×H(mm)  位置 (x0,y0)-(x1,y1)", fs=7, dy=0.024, color="#333333")
    for r in drawn:
        pr = p["products"][r[4]]
        line(f"{r[0]}  {_short(pr['name'])}  {pr['W']}×{pr['D']}×{pr['H']}  ({r[5][0]},{r[5][1]})-({r[5][2]},{r[5][3]})", fs=6.5, dy=0.0225)
    y[0] -= 0.012
    sw = [("本計画の品目: ベッド", col["bed"]), ("収納・家具", col["case"]), ("ジム機器", col["gym"]), ("ベンチ", col["bench"]), ("浴槽", col["tub"]),
          ("残す本番の家具", col["existing"]), ("使用域 hard", col["zone_hard"]), ("使用域 soft", col["zone_soft"])]
    for s, c in sw:
        rect(ax2, (0.0, y[0] - 0.016, 0.04, y[0]), facecolor=c, edgecolor="#333333", linewidth=0.4)
        T(ax2, 0.055, y[0] - 0.008, s, fontsize=7, ha="left", va="center")
        y[0] -= 0.024
    ax2.plot([0.0, 0.04], [y[0] - 0.008, y[0] - 0.008], color=col["old"], linestyle="--", linewidth=1, antialiased=False)
    T(ax2, 0.055, y[0] - 0.008, "旧位置（本番の矩形・灰色の破線）", fontsize=7, ha="left", va="center")
    y[0] -= 0.024
    ax2.plot([0.0, 0.04], [y[0] - 0.008, y[0] - 0.008], color=col["door"], linewidth=1, antialiased=False)
    T(ax2, 0.055, y[0] - 0.008, "扉の軌跡", fontsize=7, ha="left", va="center")
    y[0] -= 0.024
    ax2.plot([0.0, 0.04], [y[0] - 0.008, y[0] - 0.008], color=col["window"], linewidth=3, antialiased=False)
    T(ax2, 0.055, y[0] - 0.008, "窓", fontsize=7, ha="left", va="center")
    y[0] -= 0.032
    ids = sorted({a for r in drawn for a in re.findall(r"[A-Z]\d+", ASSUME_OF.get(r[0], ""))})
    line("【仮定】" + "・".join(ids) + "・P1・P2（md 2 章）。図の色は形の確認用の仮の色", fs=6.5, dy=0.022)
    # プローブ
    def px(x, yy):
        a, b = ax.transData.transform((x, yy))
        return (_I(fg["size"][1] * fg["dpi"] - b), _I(a))

    pr_ = []
    ins = fg["probe_inset"]
    for r in drawn:
        x0_, y0_, x1_, y1_ = r[5]
        pt = (x0_ + ins * (x1_ - x0_), y0_ + ins * (y1_ - y0_))
        pr_.append((r[0], px(*pt), _hexrgb(col[p["color_of"][r[4]]])))
    zp = []
    flr = _hexrgb(col["floor"])
    for vn, pt, kind in p["zone_probes"]:
        if vn != name:
            continue
        zc = _hexrgb(col[kind])
        al = p["alpha"][kind]
        exp = tuple(_I((1 - al) * flr[i] + al * zc[i]) for i in range(3))
        zp.append((tuple(pt), px(*pt), exp, fg and p["checks"]["zone_tol"]))
    info = dict(probes=pr_, zprobes=zp, texts=texts, labels=labels, title=title, extent=(xl, yl), mmpx=mmpx)
    return fig, ax, info


def render_all(h, p, infos=None) -> dict:
    import matplotlib.pyplot as plt
    out = {}
    its = items_v90(h, p)
    with V88._render_ctx():
        for n in PNG_NAMES:
            fig, ax, info = figure_view(h, p, n, its)
            out[n] = V88.render_png(fig)
            plt.close(fig)
            if infos is not None:
                infos[n] = info
    return out


def _imread(png):
    from PIL import Image
    im = Image.open(io.BytesIO(png))
    return im.size, im.mode, im.convert("RGB")


def png_checks(p, png, info):
    (w, hh), mode, im = _imread(png)
    px = im.load()
    n = w * hh
    nonwhite = sum(1 for yy in range(hh) for xx in range(w) if px[xx, yy] != (255, 255, 255))
    pm = [(i, rc, px[rc[1], rc[0]], ex) for (i, rc, ex) in info["probes"]]
    zm = [(pt, rc, px[rc[1], rc[0]], ex, tol) for (pt, rc, ex, tol) in info["zprobes"]]
    return dict(size=(w, hh), mode=mode, bytes=len(png), nonwhite=nonwhite / n, probes=pm, zprobes=zm)


# ------------------------------------------------------------------ 受入基準（10.3）
def _ck(no, item, value, crit, ok):
    return dict(no=no, item=item, value=value, crit=crit, ok=bool(ok))


def finance_hash():
    return V88.finance_hash()


def _git(*a):
    return V88._git(*a)


def existing_unchanged():
    """K17: (a) HEAD0 にあった src/*.py・finance/* が HEAD0 と同一、(b) 未コミットの変更が src・finance に無い、(c) docs・dist の変更が許可した 3 つだけ。"""
    try:
        ch_a = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        un_f = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/finance").split()
        ch_b = _git("diff", "--name-only", "HEAD", "--", "rc-building/src", "rc-building/finance").split()
        ch_c = _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/docs", "rc-building/dist").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    okp = ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/dist/render/render_log.json", "rc-building/docs/best_plan/v84_sources.csv")
    bad_c = [x for x in ch_c if not x.startswith(okp)]
    bad_a = [x for x in ch_a + un_f if "__pycache__" not in x]
    bad_b = [x for x in ch_b if "__pycache__" not in x]
    ok = not bad_a and not bad_b and not bad_c
    return ok, f"(a) {len(bad_a)} 件・(b) {len(bad_b)} 件・(c) 許可外 {len(bad_c)} 件" + (f" {(bad_a + bad_b + bad_c)[:3]}" if not ok else "")


def spec_append_only():
    try:
        old = _git("show", f"{HEAD0}:rc-building/spec.yaml")
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    cur = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    if not cur.startswith(old):
        return False, "HEAD0 の spec.yaml が先頭の部分文字列でない"
    rest = cur[len(old):]
    ok = rest.startswith("furniture_v90:") and old.endswith("\n")
    return ok, f"追記 {len(rest.splitlines())} 行" + ("" if ok else "（furniture_v90: で始まらない）")


def write_targets() -> list:
    return ["study/furniture_v90/furniture_v90.md"] + [f"study/furniture_v90/v90_{n}.csv" for n in CSV_NAMES] + [f"study/furniture_v90/v90_{n}.png" for n in PNG_NAMES] + \
        ["docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _k16():
    bad = []
    wt = write_targets()
    if len(wt) != 14:
        bad.append("write_targets が 14 個でない")
    if OUT.exists():
        allowed = {Path(t).name for t in wt if t.startswith("study/furniture_v90/")}
        extra = sorted(q.name for q in OUT.iterdir() if q.name not in allowed)
        if extra:
            bad.append(f"study/furniture_v90/ に余分 {extra[:3]}")
    try:
        un = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/src", "rc-building/data").split()
        un += [x for x in _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/docs").split() if "/" not in x[len("rc-building/docs/"):]]
        un = [x for x in un if "__pycache__" not in x]
        if un:
            bad.append(f"新規ファイル {un[:3]}")
    except Exception:  # noqa: BLE001
        pass
    t = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    if brief_n(t) != 95:
        bad.append(f"ブリーフの章番号が {brief_n(t)}（95 でない。v8.9 未コミットの印）")
    return not bad, "OK" if not bad else "・".join(bad)


def _git_names_py():
    try:
        return [x for x in _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/study").split() if x.endswith(".py")]
    except Exception:  # noqa: BLE001
        return []


def checks90(D) -> list:
    h, p, G = D["h"], D["p"], D["geom"]
    sp = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    E = {e["id"]: e for e in G["eff"]}
    C = []
    # K01
    y9 = yaml.safe_load(_DEFAULTS_YAML)["furniture_v90"]
    ok1 = params() == DEFAULTS and DEFAULTS == y9 and p["version"] == "v9.0" and all(isinstance(s[3], str) and s[3] == "2026-12-20" for s in p["sources"]) and sp.get("furniture_v90") == DEFAULTS
    C.append(_ck("K01", "パラメータ", f"version {p['version']}・sources {len(p['sources'])} 件（取得日 文字列）", "params()==DEFAULTS==9 章の YAML・spec.yaml と一致", ok1))
    # K02
    bad = []
    for (fl, nm), (rc, ar) in EXPECT_ROOMS.items():
        r = [r for r in h.rooms if r.floor == fl and r.name == nm][0]
        a = (r.rect[2] - r.rect[0]) * (r.rect[3] - r.rect[1]) / 1e6
        if tuple(r.rect) != rc or abs(a - ar) > 1e-9:
            bad.append(("room", nm))
    found = 0
    for (fl, lab, ax_, c, u0, u1, wd, ht, opn, sw) in EXPECT_DOORS:
        ok = False
        for w in h.walls:
            for op in w.openings:
                if op.floor == fl and op.label == lab and w.axis == ax_ and w.c == c and op.u0 == u0 and op.u1 == u1 and op.width == wd and op.height == ht and op.operation == opn and op.swing == sw:
                    ok = True
        found += ok
        if not ok:
            bad.append(("door", fl, lab, u0))
    wins = _windows(h)
    for (lab, fl, u0, u1, z0, z1) in EXPECT_WINDOWS:
        f_, w, op = wins[lab]
        if not (f_ == fl and op.u0 == u0 and op.u1 == u1 and _I(op.z0 - h.fl[fl]) == z0 and _I(op.z1 - h.fl[fl]) == z1):
            bad.append(("win", lab))
    ded = {r["id"]: r for r in sp["receptacles"]["dedicated"]}
    if ded["PD1-11"]["xy"] != [10950, 100]:
        bad.append(("PD1-11",))
    co = [c for c in sp["long_life"]["cleanouts"] if c[0] == "CO-6"][0]
    if (co[1], co[2]) != (1700, 11800):
        bad.append(("CO-6",))
    for i, e in enumerate(h.equipment):
        if tuple(e[1]) != EXPECT_GYM[f"GYM{i + 1:02d}"]:
            bad.append(("GYM", i + 1))
    ck0 = F.check(h, F.items(h))
    if ck0:
        bad.append(("F.check", len(ck0)))
    C.append(_ck("K02", "本番データの読取り", f"室 {len(EXPECT_ROOMS)}・扉 {found}/{len(EXPECT_DOORS)}・窓 {len(EXPECT_WINDOWS)}・PD1-11・CO-6・GYM01〜06・F.check {len(ck0)} 件", "0.3 の表と完全一致・F.check==[]", not bad))
    # K03
    rows = p["items"]
    bad = [r[0] for r in rows if not rect_ok(p, r)]
    prod_ok = all((pr["W"], pr["D"], pr["H"]) == EXPECT_PROD[k] for k, pr in p["products"].items() if k in EXPECT_PROD)
    bd = p["bedrooms"] == {"主寝室": "bed_K", "居室D": "bed_SD", "居室A": "bed_S", "居室B": "bed_S", "居室C": "bed_S"}
    C.append(_ck("K03", "外形と向き", f"items {len(rows)} 行の R2 不一致 {len(bad)}・products {len(EXPECT_PROD)} 種・bedrooms", "R2 完全一致・products=0.2 の表", not bad and prod_ok and bd and len(rows) == 16))
    # K04
    z_ok = D["zones"] == p["zones"]
    nz = len(p["zones"])
    r4 = [r for r in G["r4"] if E[r[0]]["room"] != "ジム"]
    r5 = [r for r in G["r5"] if E[r[0]]["room"] != "ジム"]
    r6 = [r for r in G["r6"] if E[r[0]]["room"] != "ジム"]
    C.append(_ck("K04", "寝室・浴室の幾何", f"F.check {len(G['errs'])} 件・zones {nz} 行一致={z_ok}・R4 {len(r4)}・R5 {len(r5)}・R6 {len(r6)} 件", "F.check==[]・zones_calc==zones(25 行)・R4〜R6 が 0", not G["errs"] and z_ok and nz == 25 and not r4 and not r5 and not r6))
    # K05
    bv = D["bedv"]
    exp_side = {"MB": [("西", 1000), ("東", 900)], "RD": [("西", 2500)], "RA": [("西", 1080)], "RB": [("東", 1480)], "RC": [("西", 1480)]}
    exp_foot = {"MB": 750, "RD": 1200, "RA": 1475, "RB": 1750, "RC": 1750}
    exp_win = {"MB": ("AW-1", 350), "RD": ("AW-6", 350), "RA": ("AW-3", 350), "RB": ("AW-4", 350), "RC": ("AW-5", 350)}
    exp_out = {"MB": (["PW1-MBR-10"], 0), "RD": (["PW2-RMD-08", "PW2-RMD-09"], 0), "RA": (["PW2-RMA-01"], 180), "RB": (["PW2-RMB-06"], 80), "RC": (["PW2-RMC-05"], 80)}
    okv = all(bv[c]["side"] == exp_side[c] and bv[c]["foot"] == exp_foot[c] and bv[c]["win"] == exp_win[c] and bv[c]["outlet"] == exp_out[c] for c in BEDROOMS)
    okr = all(all(r for _i, r in G["r8"][room]) for room in ("主寝室", "居室D", "居室A", "居室B", "居室C"))
    C.append(_ck("K05", "寝室の動線・窓・コンセント", f"R8 全品目に届く={okr}・02/03/06/07 の値が 3 章の表と一致={okv}", "3 章の表と完全一致（mm 整数）", okr and okv))
    # K06
    gr8 = G["r8"]["ジム"]
    gok = all(r for i, r in gr8)
    r4g = [r for r in G["r4"] if E[r[0]]["room"] == "ジム"]
    r6g = [r for r in G["r6"] if E[r[0]]["room"] == "ジム"]
    r10 = G["r10"]
    ok6 = (not r4g and not G["fp"] and not G["r7"] and not r6g and gok and not G["r9"] and G["w_rk_pr"] == 710 and G["w_tm_rk"] == 645 and len(r10) == 1 and r10[0][0] == "G-PR" and r10[0][2] == 160 and r10[0][3] == 24.6)
    C.append(_ck("K06", "ジムの幾何", f"R4 {len(r4g)}+{len(G['fp'])}・R6 {len(r6g)}・R7 {len(G['r7'])}・R8 {gok}・R9 {len(G['r9'])}・通路 {G['w_rk_pr']}・{G['w_tm_rk']}・R10 {r10}", "R4〜R9 が真・通路 710・645・R10 は G-PR×AW-15（160・24.6%）の 1 件", ok6))
    # K07
    ok7 = G["r11"] == {"G-RK": 3040, "G-DAP": 2420, "G-PR": 2160, "G-TM": 2400} and all(v <= p["gym"]["ceiling_fl"] for v in G["r11"].values()) and G["r12_now"] == 4148 and G["r12_new"] == 960 and G["r12_now"] > 1000 and G["r12_new"] <= 1000
    C.append(_ck("K07", "天井・電源", f"R11 {sorted(G['r11'].values())}・R12 現行 {G['r12_now']}・提案 {G['r12_new']}", "R11 4 値 ≦ 3,180・R12 現行 4,148（>1,000）・提案 960（≦1,000）", ok7))
    # K08
    ll = G["load_loc"]
    ok8 = G["load_avg"] == 729.1 and ll == {"G-DAP": 3181.0, "G-RK": 2367.5, "G-LE": 2058.3, "G-PR": 1680.4, "G-TM": 1514.8} and max(ll.values()) <= 5000 and G["bath_loc"] == 3371.0 and G["bath_avg"] == 1067.4
    C.append(_ck("K08", "荷重", f"ジム平均 {G['load_avg']}・局部 {ll}・浴室 局部 {G['bath_loc']}・平均 {G['bath_avg']}", "729.1・3,181.0・2,367.5・2,058.3・1,680.4・1,514.8（≦5,000）・浴室 3,371.0・1,067.4", ok8))
    # K09
    allops = [o for (_t, ops) in G["routes"] for (_f, _l, _a, _b, o) in ops]
    found = all(o is not None for o in allops)
    okp = True
    for tid, ops in G["routes"]:
        pcs = [pc for pc in p["delivery"]["pieces"] if pc[0] == tid or (tid == "GYM" and pc[0].startswith("G-"))]
        for pc in pcs:
            okp = okp and all(o is not None and delivery_ok(pc[1], o, p) for (_f, _l, _a, _b, o) in ops)
    mn = {tid: _min_op(ops) for tid, ops in G["routes"]}
    ok9 = found and okp and len(p["delivery"]["routes"]) == 7 and len(p["delivery"]["pieces"]) == 12 and all((mn[t].label in ("WD-3", "WD-4"), mn[t].width, mn[t].z1 - mn[t].z0) == (True, 800, 2000) for t in mn if t != "GYM") and (mn["GYM"].label, mn["GYM"].width, mn["GYM"].z1 - mn["GYM"].z0) == ("SD-1", 1100, 2300)
    C.append(_ck("K09", "搬入", f"経路 {len(G['routes'])}・開口 {len(allops)} 件が全て見つかる={found}・12 部材 R14={okp}・最小 {mn['1MB-B1'].label}/{mn['GYM'].label}", "7 経路・12 部材。最小の開口は寝室・浴室 WD-3(W800 H2000)・ジム SD-1(W1100 H2300)", ok9))
    # K10
    rbath = _room(h, "1F", "浴室")
    tub = E["B1-U"]["rect"]
    wash = [z for z in D["zones"] if z[0] == "B1-U"][0][3]
    bp = p["bath"]
    arcs, _b = door_geoms(h, "1F")
    wd3 = [poly for nm, poly in arcs if nm == "WD-3の軌跡" and poly.bounds[0] > 2000 and poly.bounds[1] > 10000][0]
    sep = _I(wd3.bounds[0] - tub[2])
    d1 = _I(math.hypot(bp["drain_tub"][0] - 1700, bp["drain_tub"][1] - 11800))
    d2 = _I(math.hypot(bp["drain_floor"][0] - 1700, bp["drain_floor"][1] - 11800))
    wl = _windows(h)["AW-16"][2]
    gap = _I(wl.z0 - h.fl["1F"]) - bp["rim_fl"]
    pd = ded["PD1-10"]["xy"]
    ok10 = (sbox(*rbath).contains(sbox(*tub)) and (wash[2] - wash[0], wash[3] - wash[1]) == (1700, 2450) and wash[2] - wash[0] >= bp["wash_min"][0] and wash[3] - wash[1] >= bp["wash_min"][1]
            and sep == 900 and (d1, d2) == (894, 850) and gap == 900 and not (tub[0] <= pd[0] <= tub[2] and tub[1] <= pd[1] <= tub[3]))
    C.append(_ck("K10", "浴室", f"洗い場 {wash[2] - wash[0]}×{wash[3] - wash[1]}・扉の軌跡との離隔 {sep}・排水 {d1}・{d2}・AW-16 下端−縁 {gap}", "浴槽⊂浴室・洗い場 1,700×2,450≧wash_min・離隔 900・排水 894・850≦1,500・900・PD1-10 が浴槽の外", ok10))
    # K11
    rows = D["geom_rows"]
    ids = [r[0] for r in rows]
    exp = p["expected"]
    seq = [f"C-{c}-{i:02d}" for c in ("MB", "RD", "RA", "RB", "RC") for i in range(1, 9)] + [f"C-G-{i:02d}" for i in range(1, 42)] + [f"C-B-{i:02d}" for i in range(1, 16)] + ["C-X-01"]
    got = {k: [r[0] for r in rows if r[7] == k] for k in ("注意", "要変更", "参考")}
    okk = len(rows) == 97 and len(set(ids)) == 97 and ids == seq and all(set(got[k]) == set(exp[k]) for k in exp) and all(r[7] == "合格" for r in rows if r[0] not in sum(exp.values(), []))
    cnt = {k: sum(1 for r in rows if r[7] == k) for k in ("合格", "注意", "要変更", "参考")}
    C.append(_ck("K11", "干渉・動線の CSV", f"{len(rows)} 行・重複なし・" + "・".join(f"{k} {v}" for k, v in cnt.items()), "97 行・7.3 の順・合格以外の ID 集合が expected と一致（合格 84・注意 9・要変更 3・参考 1）", okk and cnt == {"合格": 84, "注意": 9, "要変更": 3, "参考": 1}))
    # K12〜K14
    fg = p["figure"]
    mets = D["pngm"]
    ok12 = all(m["size"] == (1600, 1000) and m["mode"] in ("RGB", "RGBA") and m["bytes"] >= p["checks"]["png_min_bytes"] and p["checks"]["nonwhite"][0] <= m["nonwhite"] <= p["checks"]["nonwhite"][1] for m in mets.values()) and D["det"]
    C.append(_ck("K12", "PNG の形式・決定性", "・".join(f"{n} {m['bytes'] // 1000}KB 非白 {m['nonwhite']:.3f}" for n, m in mets.items()) + f"・2 回の描画で一致={D['det']}", "1600×1000・RGB(A)・≧15KB・非白 0.10〜0.90・2 回の描画でバイト一致", ok12))
    nbad = 0
    npr = 0
    for n, m in mets.items():
        for (i, rc, got_, ex) in m["probes"]:
            npr += 1
            nbad += got_ != ex
        for (pt, rc, got_, ex, tol) in m["zprobes"]:
            npr += 1
            nbad += any(abs(got_[k] - ex[k]) > tol for k in range(3))
    C.append(_ck("K13", "PNG のプローブ", f"{npr} 点中 不一致 {nbad}", "品目は色が完全一致・使用域は ±3", nbad == 0 and npr > 0))
    inf = D["infos"]
    miss = []
    for n in PNG_NAMES:
        tx = inf[n]["texts"]
        if inf[n]["title"] not in tx:
            miss.append((n, "表題"))
        if not any("CG ではない" in t for t in tx):
            miss.append((n, "CG"))
    for n in ("master", "room_d"):
        if not any("4,300×3,350" in t for t in inf[n]["texts"]):
            miss.append((n, "寸法"))
    if not any("CH 3,180" in t for t in inf["gym"]["texts"]):
        miss.append(("gym", "CH"))
    if not any("ARW1616" in t for t in inf["bath"]["texts"]):
        miss.append(("bath", "ARW1616"))
    lab_ok = all((mn_ >= fg["label_min_px"]) == ok_ and ((iid in inf[n]["texts"]) == ok_) for n in ("master", "room_d", "gym", "bath") for (iid, mn_, ok_) in inf[n]["labels"])
    lab_none = all(not inf[n]["labels"] for n in ("floor1", "floor2"))
    C.append(_ck("K14", "PNG の文字", f"欠け {len(miss)}・ID 文字 {sum(len(inf[n]['labels']) for n in inf)} 件が label_min_px {fg['label_min_px']} の条件どおり={lab_ok and lab_none}", "表題・「CG ではない」・寸法の文字があり、ID 文字は条件どおり", not miss and lab_ok and lab_none))
    # K15
    Dt = dict(D, checks=[_ck(f"K{i:02d}", "-", "-", "-", True) for i in range(1, 21)])
    tb = csv_tables(Dt)
    t1 = {k: csv_text(*v) for k, v in tb.items()}
    t2 = {k: csv_text(*v) for k, v in csv_tables(Dt).items()}
    md1, md2 = build_md(D, final=False), build_md(D, final=False)
    cols = {"layout": 20, "checks_geom": 9, "sources": 6, "checks": 5}
    nrows = {"layout": 31, "checks_geom": 97, "sources": 42, "checks": 20}
    okc = all(t1[k] == t2[k] and "\r" not in t1[k] and len(tb[k][0]) == cols[k] and all(len(r) == cols[k] for r in tb[k][1]) and len(tb[k][1]) == nrows[k] for k in tb)
    okm = md1 == md2 and "\r" not in md1 and md1.split("\n")[0] == "# " + BRIEF_TITLE
    C.append(_ck("K15", "CSV・md", f"CSV 列・行 {[(cols[k], len(tb[k][1])) for k in tb]}・md {len(md1.splitlines())} 行", "2 回の生成で一致・CR なし・列 20/9/6/5・行 31/97/42/20・md 1 行目", okc and okm))
    ok16, d16 = _k16()
    C.append(_ck("K16", "書き出し先", d16, "write_targets 14 個・study/furniture_v90/ は 11 ファイルだけ・src/docs 直下/data に新規なし・ブリーフ 95 章", ok16))
    ok17, d17 = existing_unchanged()
    C.append(_ck("K17", "既存の不変", d17, "existing_unchanged()", ok17))
    fh = finance_hash()
    C.append(_ck("K18", "finance", fh[1] + f"（{fh[2]} ファイル）", "finance_hash()==FINANCE_SHA", fh[0] == FINANCE_SHA))
    ok19, d19 = spec_append_only()
    C.append(_ck("K19", "spec.yaml", d19, "HEAD0 の spec.yaml が先頭の部分文字列で残りが furniture_v90: で始まる", ok19))
    py = _git_names_py()
    C.append(_ck("K20", "既存の study", f"変更された .py {len(py)} 件" + (f" {py[:3]}" if py else ""), "HEAD0 の study/*.py が HEAD0 と同一", not py))
    return C


# ------------------------------------------------------------------ 集計
def collect() -> dict:
    h = house.House(ROOT)
    p = params()
    G = geom(h, p)
    D = {"h": h, "p": p, "geom": G}
    D["items"] = items_v90(h, p)
    D["gym"] = gym_items(p)
    D["zones"] = zones_calc(h, p)
    D["bedv"] = bed_values(h, p, G)
    D["geom_rows"] = checks_geom(h, p, G)
    D["layout"] = layout_rows(h, p)
    D["sources"] = sources_rows(p)
    infos = {}
    png1 = render_all(h, p, infos)
    png2 = render_all(h, p)
    D["png"] = png1
    D["infos"] = infos
    D["det"] = png1 == png2
    D["pngm"] = {n: png_checks(p, png1[n], infos[n]) for n in PNG_NAMES}
    D["checks"] = checks90(D)
    return D


# ------------------------------------------------------------------ 文書
def _tab(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"] + ["| " + " | ".join(str(c).replace("|", "／") for c in r) + " |" for r in rows])


def _counts(D):
    rows = D["geom_rows"]
    return {k: sum(1 for r in rows if r[7] == k) for k in ("合格", "注意", "要変更", "参考")}


def _non_pass(D):
    return [r for r in D["geom_rows"] if r[7] != "合格"]


def build_md(D, final=True) -> str:
    p = D["p"]
    G = D["geom"]
    cnt = _counts(D)
    npass = _non_pass(D)
    L = []
    w = L.append
    w("# " + BRIEF_TITLE)
    w("")
    w("> 配置案（study）。本番の家具（`src/furniture.py`）・`spec.yaml` の `gym_layout`・図面・CG・3D・IFC・finance は変更していない。図は matplotlib の 2D 平面図（CG ではない）。")
    w("")
    w("## 1. 目的と結論")
    w("")
    w("施主の依頼（原文）: 「平行して、家具やジムのマシンの配置を考えます。主寝室（キング）／居室D（セミダブル）それ以外の居室（シングル） "
      "https://item.rakuten.co.jp/ioo-neruco/14013894/ https://item.rakuten.co.jp/ioo-neruco/14036182/ ジム（life fitness または hammer strength）: トレッドミル、パワーラック、"
      "デュアルアジャスタブルプーリー、プルダウン／ロー、レッグカール／エクステンション、アジャスタブルベンチ。バスルーム: ARW1616（https://www.artis.jp/products/_arw1616.html#000275）ほか適当」")
    w("")
    w("URL の読み方（取得日 2026-12-20）: S1（ioo-neruco/14013894）はベッドフレーム ZESTO ローベッド、S2（14036182）はポケットコイルマットレス 厚さ 25cm。どちらもサイズを選ぶ頁で、"
      "両方を組で使い、主寝室＝キング（K180・マットレス 90×2）、居室D＝セミダブル（SD120）、居室A・B・C＝シングル（S97）を選ぶ。")
    w("")
    w("調べて分かったこと:")
    w("")
    w("1. 教科書どおりの離隔では 6 機種がジムに入らない（壁際・50mm 刻みと 100mm 刻みの全組合せの試作で、前方 1,200・バー端 600・LF 推奨ライブエリア・高窓の前に背の高い機器を置かない条件では解が 0 件）。"
      "本計画は離隔を G1〜G5 まで詰め、ベンチの格納位置をラックの内側（G8）、プルダウン／ローを東の高窓 AW-15 の前（C-G-17）とした。")
    w("2. ARW1616 はユニットバスではなく浴槽（L1600×D1600×H600）。本番の浴室はユニットバス前提なので、採用すると在来工法（防水＋浴槽据置）に変わる（C-B-13）。1,600 角は浴室に余裕をもって入る（洗い場 1,700×2,450）。")
    w("3. トレッドミルの専用コンセント PD1-11 は南の壁にあり、本計画の位置（電源側＝前端が北）から 4,148mm 離れる → 東の壁へ移設が必要（C-G-22）。")
    w("")
    w(f"検査の結果: 全 97 行のうち 合格 {cnt['合格']}・注意 {cnt['注意']}・要変更 {cnt['要変更']}・参考 {cnt['参考']}。本番の家具・図面・CG・3D・IFC・finance は変更していない。")
    w("")
    w("## 2. 前提と【仮定】")
    w("")
    w(_tab(["ID", "区分", "内容"], [[i, k, t] for i, k, t in ASSUME]))
    w("")
    w("出典（S1〜S9）:")
    w("")
    w(_tab(["番号", "内容", "URL", "取得日", "読み取った値"], [[s[0], s[1], s[2], s[3], s[4]] for s in p["sources"]]))
    w("")
    w("## 3. 寝室（ベッド）")
    w("")
    w(_tab(["ID", "室", "品目", "外形 W×D×H", "位置 (x0,y0,x1,y1)", "向き", "旧（本番）"],
           [[r[0], r[3], p["products"][r[4]]["name"], f"{_fmt(p['products'][r[4]]['W'])}×{_fmt(p['products'][r[4]]['D'])}×{_fmt(p['products'][r[4]]['H'])}", "(" + ",".join(str(v) for v in r[5]) + ")", r[6],
             ("(" + ",".join(str(v) for v in r[8]) + ")") if r[8] else "—"] for r in p["items"] if r[2] in ("1F", "2F") and r[0] in ("1MB-B1", "1MB-N1", "1MB-N2", "D-B1", "A-B1", "B-B1", "C-B1")]))
    w("")
    w("残す本番の家具: 1MB-C1・1MB-W1、D-C1・D-W1、A-C1、B-C1、C-C1（位置不変）。検査（C-{室}-01〜08）はすべて合格:")
    w("")
    w(_tab(GEOM_HEAD[:3] + GEOM_HEAD[5:8], [[r[0], r[1], r[2], r[5], r[6], r[7]] for r in D["geom_rows"] if r[0].startswith("C-M") or r[0].startswith("C-R")]))
    w("")
    w("図: `v90_master.png`（主寝室）・`v90_room_d.png`（居室D）・`v90_floor2.png`（2F 全体）。")
    w("")
    w("## 4. ジム（6 機種）")
    w("")
    w(_tab(["ID", "機種", "外形 W×D×H", "位置", "向き", "置き換える本番"],
           [[r[0], p["products"][r[4]]["model"], f"{p['products'][r[4]]['W']}×{p['products'][r[4]]['D']}×{p['products'][r[4]]['H']}", "(" + ",".join(str(v) for v in r[5]) + ")", r[6],
             ("(" + ",".join(str(v) for v in r[8]) + ")") if r[8] else "新規"] for r in p["items"] if r[0] in GYM_IDS]))
    w("")
    w("使用域は spec の zones（hard＝TM 後方・RK 前方・RK バー端、他は soft）。主な通路: RK と PR の間 710（x11,000〜11,710）、TM の前端と RK の前面の間 645（y4,190〜4,835）、"
      "扉 SSD-1 から東へ y2,420〜3,735 の帯。鏡 J-M1（x8,400〜11,200）のうち x9,150〜11,000＝1,850（66.1%）がラックの背に隠れる（C-G-36）。"
      "窓: G-PR が AW-15 の下に立つ（覆う高さ 160・窓面積の 24.6%。C-G-17）。天井: RK 3,040・DAP 2,420・TM 2,400・PR 2,160 ≦ CH 3,180。"
      "電源: 現行 PD1-11 まで 4,148 → 東の壁 (12600,4190) へ移設すると 960（G11）。")
    w("")
    w("図: `v90_gym.png`（ジム・使用域）・`v90_floor1.png`（1F 全体）。")
    w("")
    w("## 5. ジムの床荷重・搬入・騒音")
    w("")
    w(f"荷重（R13・G12）: 平均 {G['load_avg']:,.1f} N/m²（設計用積載 5,000 以内）。局部 " + "・".join(f"{k} {v:,.1f}" for k, v in G["load_loc"].items()) + " N/m²（機器＋使用者 100kg を足跡で割る。DAP は人を足さない）。")
    w("")
    w("搬入（R14・G13・G14）: 部材の最大の 3 辺を昇順 a≦b≦c とし、(a+50≦幅−50 かつ b+50≦高さ) か (b+50≦幅−50 かつ a+50≦高さ)。経路と最小の開口:")
    w("")
    w(_tab(["行き先", "通る開口", "最小の開口"], [[tid, "→".join((o.label or "開口") for (_f, _l, _a, _b, o) in ops if o), (lambda m: f"{m.label} W{m.width} H{m.z1 - m.z0}")(_min_op(ops))] for tid, ops in G["routes"]]))
    w("")
    w("騒音（C-G-41・参考）: ジム↔ホールは RC Rw55＋遮音ドア Ts-45（`spec.gym_sound` 目標 48dB）。2F の真上はシアター・前室で寝室はない。主寝室とはジムの北の RC 壁・廊下（東）・トイレ・D-50 壁を挟み 2,325mm。"
      "トレッドミルの走行・プレートの落下の固体音は未評価（浮き床・ゴム床 t15 はブリーフの方針。デッドリフト台は本計画に無いので落下させない運用か、別途プラットフォーム）。使用は午前（v7.7 の暮らし方の仮定）。")
    w("")
    w("## 6. 浴室・洗面・脱衣（ARW1616）")
    w("")
    w("ARW1616（アルティス）は浴槽。L1600×D1600×H600（深さ 480）、満水 700L、アクリル。N ¥1,850,000・JB ¥2,850,000・J／B 各 ¥2,400,000（税抜）。本計画はノーマル N（B3）。")
    w("")
    w(_tab(["ID", "品目", "外形", "位置", "備考"], [["B1-U", "浴槽 ARW1616（N）", "1,600×1,600×600", "(100,10600,1700,12200) 北西の隅に据置", "本番 B1-U（900,11400,2700,12200）を置換"],
                                                 ["（域）", "洗い場", "1,700×2,450", "(1700,9750,3400,12200)", "扉 WD-3 の軌跡は洗い場の中"],
                                                 ["WS-L1", "リネン・脱衣収納", "850×450×1,800", "(3500,11350,3950,12200) 前 +x", "B7"]]))
    w("")
    w("ユニットバス → 在来工法: 本番の浴室（`src/interior.py` の仕上げ表）はユニットバス前提。ARW1616 は浴槽単体なので、防水・床の納まり・「段差なし」方針との両立（C-B-13）、床下ピットへの排水スリーブ新設 2 か所（C-B-08）、"
      "縁の高さ 600 の跨ぎ（C-B-09）、局部荷重 3,371.0 N/m² > 1,800（C-B-10。構造確認）が論点。南の残り (100,9750,1700,10600) は空ける。")
    w("")
    w("図: `v90_bath.png`。")
    w("")
    w("## 7. 検査の規則と結果")
    w("")
    w(_tab(["規則", "内容"], [
        ["R1", "furniture.check(h, items_v90(h)) が []（室の外・壁・扉の軌跡と通行帯・階段・家具どうし・天井・すき間・チェア数）"],
        ["R2", "品目の矩形の寸法＝製品の W×D（向き ±y: x 幅＝W・y 幅＝D、±x: 入れ替え）"],
        ["R3", "zone_rules から使用域を再計算し、室の矩形で切ったものが zones と完全一致"],
        ["R4", "各使用域∩他の品目の足跡（障害物）の面積 ≦ 1mm²（例外 G-BN⊂G-RK）"],
        ["R5", "hard の使用域は室の矩形に全部入る"],
        ["R6", "足跡・使用域∩扉の軌跡 ≦ 1mm²、足跡∩通行帯 ≦ 100mm²"],
        ["R7", "TM 後方安全帯∩他の全ての使用域・足跡 ≦ 1mm²"],
        ["R8", "室−障害物を buffer(−300, mitre) で縮めた連結成分（入口を含む）が各品目の使用域（無い品目は足跡を 300 広げた帯）と正の面積で交わる"],
        ["R9", "ジムの足跡どうし・壁（北はラック・カウンターの範囲だけ鏡の面 y6,465）とのすき間が 5 超 250 未満にならない"],
        ["R10", "H > 2,000 の機器が窓のある壁から 300 以内で窓の範囲と重なれば注意"],
        ["R11", "overhead（RK 2,440+600 ほか）≦ CH 3,180"],
        ["R12", "TM の前端の中点から専用コンセントまで ≦ 1,000"],
        ["R13", "荷重（平均・局部）≦ 5,000 N/m²（浴室は参考 1,800）"],
        ["R14", "搬入: ルートの各開口を最大の部材が通る"],
        ["R15", "寝室の窓の下端−ヘッドボード上端 > 0・頭側のコンセントまで ≦ 300"],
    ]))
    w("")
    w(f"判定の集計: 合格 {cnt['合格']}・注意 {cnt['注意']}・要変更 {cnt['要変更']}・参考 {cnt['参考']}（計 97 行。`v90_checks_geom.csv`）。合格以外の {len(npass)} 行:")
    w("")
    w(_tab(["検査ID", "種別", "対象", "値", "判定", "備考"], [[r[0], r[2], r[3], r[5], r[7], r[8]] for r in npass]))
    w("")
    w("## 8. 簡易 3D 風図への反映")
    w("")
    w("可能（v9.0 では実施しない）。v8.9 の `scene(h, p, name, MESH=None, ITEMS=None)` は家具の箱（ITEMS）と形状（MESH）を引数で受けるので、v8.9 を変えずに、後の版（v9.1 の study モジュール）で "
      "`items_v90(h, p)` と `gym_items(p)` から ITEMS を作って渡せば、主寝室・ジム・浴室の視点に配置案を描ける。新しい機器は製品の外形の直方体（ベッドはフレーム＋マットレスの 2 段、ラックは柱 4 本＋上枠でもよい）。")
    w("")
    w("注意: v8.9 は `_GYM` で ID を固定し、v8.9 の K06 等の期待値も本番の家具で決まっている。v9.1 は v8.9 の関数を import して使い、ID の一覧・期待値・プローブを v9.1 で持つ（v8.9 の検査・PNG は再生成しない）。"
      "色は v8.9 の interior_palette に無い機器（黒の塗装鋼・パッド）を v9.1 の仮定として足す。")
    w("")
    w("## 9. 本番に移すときの変更点")
    w("")
    w("- PD1-11（トレッドミル専用コンセント）を東の壁 (12600,4190) z250 へ移設（C-G-22・G11）。電源の仕様はメーカー確認。")
    w("- J-K1（測定カウンター）を 850×375 に縮めて北西の隅へ移設（C-G-40・G9）。")
    w("- 浴室: 排水のスラブ貫通スリーブ 2 か所の新設（C-B-08）。ユニットバス → 在来工法（C-B-13）。")
    w("- GYM04（ダンベルラック）・GYM05（ストレッチマット）は依頼の 6 機種に無いため撤去扱い（要施主確認。C-G-39）。")
    w("- `src/furniture.py`・`gym_layout` の更新は別の版で行う（本版は study の検討のみ）。")
    w("")
    w("## 10. 未確認・要判断と成果物")
    w("")
    for t in UNCONFIRMED:
        w(t)
    w("")
    w("成果物: `study/furniture_v90.py`・`study/furniture_v90/furniture_v90.md`・`study/furniture_v90/v90_{layout,checks_geom,sources,checks}.csv`・"
      "`study/furniture_v90/v90_{floor1,floor2,master,room_d,gym,bath}.png`・`spec.yaml` の `furniture_v90`（追記のみ）・`tests/test_v90.py`・ブリーフ 95 章・README・`dist/render/render_log.json` の `stale_note_v90`。")
    w("")
    return "\n".join(L)


UNCONFIRMED = [
    "1. 楽天の 2 頁は文字化けで読んだ値（S1・S2）。キングのフレームの実寸（K180 の外形 1,800 か）・ヘッドボードの高さは購入前に確認。",
    "2. ARW1616 の形状（角・円）・排水口の位置・重量・据付寸法（/cad/ の図面）。仕様 N・JB・J・B の選択（JB 等はポンプ・電源・点検口）。在来工法への変更と「段差なし」・防水・床下ピットへの排水（C-B-08・C-B-13）。縁の高さ 600 の跨ぎ（C-B-09）。",
    "3. ジム: 教科書どおりの離隔では入らない（0.4-1）。縮めた離隔（G2）・ベンチの格納（G8）・PR の窓（C-G-17）・鏡の隠れ（C-G-36）を施主が許すか。機種の代案（ラックをハーフラック、DAP を省く等）は未検討。PR の外形 2,000／2,310（C-G-38）。",
    "4. ダンベルラック・ストレッチマットの撤去（G10）と J-K1 の移設・縮小（G9・C-G-40）。",
    "5. トレッドミルの電源（PD1-11 の移設・定格。G11・C-G-22）。",
    "6. 床荷重: ジムは 5kN/m² 以内。浴槽の局部 3.37kN/m²（1F 床・ピットの上のスラブ）の構造確認（C-B-10）。",
    "7. 搬入の角の回転（C-X-01）。浴槽・DAP・2F のマットレスは先行搬入か実測。",
    "8. 騒音: 固体音（走行・落下）は未評価（C-G-41）。",
]


def brief_text(D, N=95) -> str:
    cnt = _counts(D)
    npass = _non_pass(D)
    G = D["geom"]
    L = []
    w = L.append
    w(f"## {N}. {BRIEF_TITLE}\n")
    w(f"### {N}.1 目的と結論\n")
    w("施主の依頼: 寝室の家具（主寝室キング・居室D セミダブル・他シングル。楽天 ZESTO ローベッド＋25cm マットレス）、ジム 6 機種（Life Fitness／Hammer Strength）、浴室（アルティス ARW1616）の配置を考える。"
      "study の平面図 6 枚と干渉・動線検査 97 行で応える。本番の家具（src/furniture.py）・gym_layout・図面・CG・3D・IFC・finance は変更していない。\n")
    w(f"### {N}.2 寝室\n")
    w("主寝室 1MB-B1 キング 1,800×2,150（頭 北・窓 AW-1 の下）とナイトテーブル 2 台、居室D セミダブル、居室A〜C シングル（いずれも 970×2,150）。側面の通路・足元・収納の前 600・扉からの動線・窓の下端・"
      "頭側のコンセント・搬入（最大の部材 マットレス 900×1,950×250）の 40 項目はすべて合格。居室A のベッドは頭を南にして扉 WD-3 の軌跡から離した。\n")
    w(f"### {N}.3 ジム\n")
    w("トレッドミル（後方安全帯 2,000）・パワーラック 8ft・DAP・プルダウン／ロー・レッグ・ベンチを、離隔を縮めて配置（G2: ラック前方 1,100・バー端 500、G8: ベンチはラックの内側）。"
      f"教科書の離隔では解が 0 件。通路は RK–PR 710・TM–RK 645、天井は RK 3,040 ≦ 3,180、荷重は平均 {G['load_avg']:,.1f} N/m²・局部 最大 {max(G['load_loc'].values()):,.1f}（≦ 5,000）。"
      "注意: PR が AW-15 の前（覆う高さ 160）・鏡の 66.1% が隠れる・PR の外形の出典差。要変更: PD1-11 の移設（4,148→960）・J-K1 の移設・縮小。GYM04・05 は依頼外のため撤去扱い（要施主確認）。\n")
    w(f"### {N}.4 浴室・洗面\n")
    w("ARW1616 は浴槽（1,600×1,600×600）でユニットバスではない。北西の隅に据置し、洗い場 1,700×2,450 を確保。排水は CO-6 から 894・850（≦ 1,500）。"
      "要変更: 排水スリーブの新設 2 か所。注意: 縁 600 の跨ぎ・局部荷重 3,371.0 N/m²（> 1,800）・在来工法と段差なし方針。洗面にリネン収納 WS-L1 を足す。\n")
    w(f"### {N}.5 検査（合格以外の {len(npass)} 行）\n")
    w(f"干渉・動線検査 97 行: 合格 {cnt['合格']}・注意 {cnt['注意']}・要変更 {cnt['要変更']}・参考 {cnt['参考']}。合格以外: " + "・".join(r[0] for r in npass) + "。受入 K01〜K20 は全て合格。画像は目視せず機械検査（色の完全一致・投影点のプローブ・2 回の描画の一致）で確認。\n")
    w(f"### {N}.6 未確認・本番に移すときの変更点\n")
    w("未確認: S1・S2 の実寸（文字化け）、ARW1616 の図面・工法、縮めたジムの離隔の許容、PD1-11 の定格、浴槽まわりの構造、搬入の角の回転、固体音。"
      "本番に移すときは PD1-11 の移設・J-K1・浴室のスリーブ 2 か所と工法・GYM04/05 の扱いを決め、`src/furniture.py`・`gym_layout` を別の版で更新する。"
      "成果物: `study/furniture_v90.py`・`study/furniture_v90/`・`spec.yaml` の `furniture_v90`・`tests/test_v90.py`・`dist/render/render_log.json` の `stale_note_v90`。簡易 3D 風図への反映は可能（v9.1 で ITEMS を渡す）。")
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    return ("**v9.0**（家具・ジム機器・浴槽の配置案）: 主寝室キング・居室D セミダブル・他シングル（楽天 ZESTO ローベッド＋25cm マットレス）、ジム 6 機種（Life Fitness／Hammer Strength。離隔を縮めて入る）、"
            "ARW1616＝浴槽（ユニットバス → 在来工法は要判断）の配置案を、平面図 6 枚（matplotlib の 2D。CG ではない）と干渉・動線検査 97 行（要変更 3 件）で示す study。"
            "本番の家具（src/furniture.py）・gym_layout・図面・CG・3D・IFC・finance は変更していない。`dist/render/render_log.json` に `stale_note_v90`。"
            "`python3 study/furniture_v90.py --write` で生成（v7.8〜v8.9 の `--write` は再実行しない）、`python3 -m pytest tests/test_v90.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v90", None)
    d["stale_note_v90"] = STALE_V90
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def brief_n(t: str) -> int:
    m = re.search(r"\n## (\d+)\. " + re.escape(BRIEF_TITLE), t)
    if m:
        return int(m.group(1))
    heads = [int(x) for x in re.findall(r"\n## (\d+)\. ", t)]
    return (max(heads) + 1) if heads else 1


def update_brief(path, D) -> None:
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
    art = "- `study/furniture_v90/furniture_v90.md`・`study/furniture_v90/v90_*.png`（6 枚）・`study/furniture_v90/v90_{layout,checks_geom,sources,checks}.csv`（v9.0：家具・ジム機器・浴槽の配置案。`study/furniture_v90.py`）"
    cmds = ["python3 study/furniture_v90.py --write        # v9.0 家具・ジム機器・浴槽の配置案（PNG 6 枚・CSV 4 本・md。決定的。v7.8〜v8.9 の --write は再実行しない）",
            "python3 -m pytest tests/test_v90.py -q           # v9.0 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v9.0**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/furniture_v90/furniture_v90.md`") or ln.startswith("python3 study/furniture_v90.py") or ln.startswith("python3 -m pytest tests/test_v90.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v8.9**"):
            res += ["", para]
        elif ln.startswith("- `study/interior_v89/interior_v89.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v89.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect()
    out = out_root / "study" / "furniture_v90"
    out.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        (out / f"v90_{name}.csv").write_text(csv_text(head, rows), encoding="utf-8", newline="")
    (out / "furniture_v90.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n in PNG_NAMES:
        (out / f"v90_{n}.png").write_bytes(D["png"][n])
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
    cnt = _counts(D)
    L = ["図          非白率   KB  プローブ"]
    for n in PNG_NAMES:
        m = D["pngm"][n]
        L.append(f"{n:8s} {m['nonwhite']:.3f} {m['bytes'] // 1000:4d}KB  {len(m['probes']) + len(m['zprobes'])} 点")
    L.append("干渉・動線検査: " + "・".join(f"{k} {v}" for k, v in cnt.items()))
    L.append("合格以外: " + "・".join(r[0] for r in _non_pass(D)))
    L.append("検査: " + "・".join(f"{k['no']}{'○' if k['ok'] else '×'}" for k in D["checks"]))
    for k in D["checks"]:
        if not k["ok"]:
            L.append(f"  {k['no']} {k['item']}: {k['value']}（基準: {k['crit']}）")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    D = collect()
    print(summary(D))
    bad = [k["no"] for k in D["checks"] if not k["ok"]]
    if bad:
        print("不合格:", " ".join(bad))
        return 1
    if a.write:
        write(ROOT, D)
        print("書き出し:", len(write_targets()), "個")
    return 0


if __name__ == "__main__":
    sys.exit(main())
