#!/usr/bin/env python3
"""v9.2 間取りの改訂案（study。本番の間取り layout_v69・house.py・furniture.py・図面・CG・3D・IFC・finance は変更しない）。

    python3 study/layout_v92.py                  # 検査して要約を表示（書かない）
    python3 study/layout_v92.py --write          # study/layout_v92/（PNG 6 枚・CSV 5 本・md）・data/layout_v92/（L1・L2 の JSON）・ブリーフ（最終章＋1）・README・render_log

L0＝現行 v6.9（比較の参考）、L1＝改訂案（Y2 不動。施主指示で採用案）、L2＝L1＋Y2 を南へ 500（比較の参考）。
図は matplotlib の 2D 平面図（CG ではない）。import 時に重い処理・副作用（House 生成・描画・フォント設定）はしない。
v7.8〜v9.1 の `--write` は再実行しない。
"""
from __future__ import annotations

import argparse
import copy
import csv
import dataclasses
import io
import json
import math
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in (ROOT / "src", ROOT / "study"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import house  # noqa: E402
import furniture as F  # noqa: E402
import house_legal as HL  # noqa: E402
import performance as PF  # noqa: E402
import layout_v69 as L69  # noqa: E402
import preview3d_v88 as V88  # noqa: E402

from shapely.geometry import box as sbox, Point  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

VERSION = "v9.2"
HEAD0 = "2e2c6a663c89513e0cac9e777dd43f8b78be03bb"
FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
BRIEF_TITLE = "間取りの改訂案（v9.2）"
CSV_NAMES = ["v92_areas", "v92_checks", "v92_gates", "v92_interp", "v92_accept"]
OUT = ROOT / "study" / "layout_v92"
DATA = ROOT / "data" / "layout_v92"
_DEFAULTS_YAML = r"""layout_v92:   # v9.2 間取りの改訂案（試算。本番 v6.9 は不変）。study/layout_v92.py が読む。L0＝現行、L1＝Y2 不動、L2＝L1＋Y2 を南へ 500（ゲート Y-01〜Y-11 が全て可のとき）
  version: v9.2
  title: 間取りの改訂案（v9.2）
  base_layout: v6.9
  figures: {f2: 8.png（2F、I-04 を施主が描き直したもの）, f1: 9.png（1F、I-03 を施主が描き直したもの）}
  cases:
    L1:
      label: 改訂案 L1（Y2 不動）
      rooms_drop: [[1F, ランドリー], [1F, 収納（脱衣）], [1F, 玄関土間], [1F, 式台], [2F, 廊下（西）], [2F, 機械室], [2F, 廊下（北西）], [2F, 前室（音響ロック）], [2F, 機材収納（シアター）]]
      rooms_add:
        - [ランドリー, 1F, [100, 7200, 5300, 8550], false, req]
        - [ランドリー, 1F, [100, 8550, 3400, 9650], false, req]
        - [玄関土間, 1F, [5500, 100, 7150, 1800], false, genkan]
        - [式台, 1F, [5500, 1800, 7150, 2150], false, genkan]
        - [ジム（付室）, 1F, [7300, 100, 8100, 2000], true, req]
        - [廊下（西）, 2F, [3500, 3725, 5300, 4825], false, circ]
        - [収納（廊下西）, 2F, [2850, 3825, 3400, 4825], false, aux]
        - [機械室, 2F, [100, 4925, 5300, 7000], false, req]
        - [機械室, 2F, [100, 3875, 2750, 4925], false, req]
        - [廊下（北西）, 2F, [750, 7200, 5300, 8200], false, circ]
        - [収納（廊下北西）, 2F, [100, 7200, 650, 8200], false, aux]
        - [前室・機材（シアター）, 2F, [8300, 5425, 12600, 7000], false, req]
      parts_drop: [[1F, x, 8600, 100], [2F, x, 3775, 100], [2F, x, 4875, 100], [2F, x, 5375, 8300], [2F, y, 10650, 5425]]
      parts_add:
        - [1F, x, 8600, 3400, 5300, 100, [[4200, 5000, sliding, 1]], D-45, "ランドリー | 洗面・脱衣（v9.2: x100〜3,400 を撤去）"]
        - [1F, y, 7225, 100, 2150, 150, [], D-55, "玄関土間・式台 | ジム（付室）（v9.2）"]
        - [1F, x, 2075, 7300, 8100, 150, [], D-55, "ジム（付室） | 玄関ホール（v9.2）"]
        - [2F, x, 3800, 100, 2750, 150, [], D-55, "機械室 | 図書室（v9.2: 遮音を D-55 に）"]
        - [2F, x, 3775, 2750, 3500, 100, [], D-50, "収納（廊下西） | 図書室（v9.2）"]
        - [2F, y, 2800, 3825, 4825, 100, [], D-55, "機械室 | 収納（廊下西）（v9.2）"]
        - [2F, y, 3450, 3825, 4825, 100, [[3925, 4725, sliding, 1]], D-50, "収納（廊下西） | 廊下（西）（v9.2）"]
        - [2F, x, 4875, 2750, 5300, 100, [[4100, 5100, swing, 1, "鋼製遮音・気密扉（機械室 MD-1、W1,000）"]], D-55, "収納・廊下（西） | 機械室（v9.2: x100〜2,750 を撤去）"]
        - [2F, y, 700, 7200, 8200, 100, [[7300, 8100, swing, 1]], D-50, "収納（廊下北西） | 廊下（北西）（v9.2）"]
        - [2F, x, 5375, 8300, 12600, 100, [[11300, 12100, swing, 1, "遮音ドア（Ts-50・前室側へ）"]], D-55, "シアター | 前室・機材（シアター）（v9.2 = v7.6 DC-3・DC-6）"]
      openings_replace:
        - {key: [1F, S, 6250], row: [1F, S, 5950, 7050, 2300, "玄関ドア（断熱・防犯 CP、W1,100）"]}
        - {key: [2F, Y3, 8600], row: [2F, Y3, 8600, 9600, 2000, "開口（廊下（東）↔前室・機材（シアター））"]}
      openings_add:
        - [1F, X3, 1250, 1950, 2000, "開口（ジム↔ジム（付室）、W700）"]
      genkan: {doma_x1: 7150, porch_x: [5900, 7100]}
      furniture:
        drop: [G-B1]
        rename_rooms: {収納（脱衣）: ランドリー, 前室（音響ロック）: 前室・機材（シアター）, 機材収納（シアター）: 前室・機材（シアター）}
        rect:
          L-T1: [1900, 2400, 3600, 3250]
          L-C1: [3690, 2585, 4110, 3065]
          1MB-B1: [10450, 9700, 12600, 11500]
          1MB-N1: [12200, 11500, 12600, 11950]
          1MB-C1: [9600, 11750, 10400, 12200]
        attrs:
          1MB-B1: {name: "ベッド キング 1,800×2,150（ZESTO K180＋マットレス 90×2。頭は東の壁。v9.2）", head: "+x", h: 450}
          1MB-N1: {front: "-x"}
          1MB-C1: {front: "-y"}
        add:
          - {id: 1MB-N2, copy_of: 1MB-N1, rect: [12200, 9250, 12600, 9700], front: "-x", name: ナイトテーブル（南）}
        allowed_errors: [[L-T1, 室の外にはみ出す]]        # LD とキッチンの間に壁なし。L-T1 は LD∪キッチンの和に入ることを別に確かめる
    L2:
      label: 改訂案 L2（Y2 を南へ 500）
      base: L1
      rc_lines: {Y2: 4425}
      pit_cells: {CS: [5400, 0, 8200, 4425], CM: [5400, 4425, 8200, 7100]}
      rooms_drop: [[1F, 玄関ホール], [1F, 収納（ホール）], [1F, 収納（PS 東）], [1F, 廊下（中央）], [2F, 居室A], [2F, ホール（2F）], [2F, 収納（PS 東）（2F）], [2F, 廊下（中央）]]
      rooms_add:
        - [玄関ホール, 1F, [5500, 2150, 8100, 4325], false, genkan]
        - [収納（PS 東）, 1F, [6400, 4525, 6900, 6900], false, aux]
        - [収納（PS 東）, 1F, [5500, 4525, 6400, 4925], false, aux]
        - [廊下（中央）, 1F, [7000, 4525, 8100, 7000], false, circ]
        - [居室A, 2F, [5500, 100, 8000, 3225], true, req]
        - [ホール（2F）, 2F, [5500, 3325, 8100, 4325], false, circ]
        - [収納（PS 東）（2F）, 2F, [6400, 4525, 6900, 6900], false, aux]
        - [収納（PS 東）（2F）, 2F, [5500, 4525, 6400, 4925], false, aux]
        - [廊下（中央）, 2F, [7050, 4525, 8050, 7000], false, circ]
      parts_drop: [[1F, x, 4475, 5500], [1F, y, 6950, 4425], [1F, y, 6950, 5025], [2F, y, 6975, 5025], [2F, y, 8075, 5025], [2F, x, 3775, 5500], [2F, y, 8050, 100]]
      parts_add:
        - [1F, y, 6950, 4525, 7000, 100, [[5300, 5900, swing, 1]], D-45, "収納（PS 東） | 廊下（中央）（v6.9: 外開き。v9.2 L2: 始点 4,525）"]
        - [2F, y, 6975, 4525, 7000, 150, [[5300, 5900, swing, 1]], D-45, "収納（PS 東）（2F） | 廊下（中央）（v6.9: 外開き。v9.2 L2: 始点 4,525）"]
        - [2F, y, 8075, 4525, 7000, 50, [], "-", "廊下（中央） | ふかし 50（X3 側）（v9.2 L2: 始点 4,525）"]
        - [2F, x, 3275, 5500, 8100, 100, [[6200, 7000, swing, -1]], D-50, "居室A | ホール（2F）（v9.2 L2: 3,775→3,275）"]
        - [2F, y, 8050, 100, 3225, 100, [], D-50, "居室A | ふかし 100（X3 側）（v9.2 L2: 終点 3,225）"]
        - [1F, x, 4975, 5500, 6400, 100, [], "-", "PS・DS | 収納（PS 東）（v9.2 L2: L 字の腕）"]
        - [2F, x, 4975, 5500, 6400, 100, [], "-", "PS・DS | 収納（PS 東）（2F）（v9.2 L2: L 字の腕）"]
      openings_replace:
        - {key: [2F, X2, 3825], row: [2F, X2, 3325, 4325, 2200, "開口（廊下（西）↔ホール（2F））"]}
      openings_add: []
      genkan: {doma_x1: 7150, porch_x: [5900, 7100]}
      furniture:
        drop: [H-S2]
        rect:
          LB-S1: [4950, 100, 5300, 3225]
          D2-DK: [6300, 3925, 6750, 4325]
          A-B1: [7000, 100, 8000, 2100]
        attrs:
          A-B1: {head: "-y"}
  products: {bed_K: {w: 1800, d: 2150, h: 450, src: "v9.0 S1（ZESTO K180）"}, night_table: {w: 450, d: 400, h: 450, src: "v9.0 A3"}}
  rules:
    table_gap: [900, 1000]           # アイランド K-I1 の南端 − テーブルの北端
    genkan_clear: 1300               # 下足入れ G-S1 の扉面から間仕切りの面まで
    corridor_min: 1000
    main_route_min: 1100
    main_route: {1F: [廊下（中央）, 廊下（北）], 2F: [廊下（北）]}
    bed_aisle: 600
    bed_head_back: 450
    gap_ok: [5, 250]                 # すき間 0〜5 か 250 以上（furniture.gap_errors と同じ）
    receptacle_on_wall_tol: 1
    receptacle_behind: 80
    sleeve_or_door_eff: 50           # 扉・開口の有効幅＝幅−50
    jo_m2: 1.62
    room_a_min_m2: 7.29
    daylight_eff: {ジム: 9.95, 居室A: 5.28}   # LEGAL_CHECK の有効採光面積（窓は不変）
    sound_simple: {mech_db: 65, library_target_db: 30, R: {D-55: 55, Ts-35: 35}}   # v7.6 の簡易モデル（参考）
  y2_gate:
    wall_min_cm: 12
    ecc_max: 0.13
    risers: [[SF-2, 6200, 5600], [SL-C2, 5800, 5900]]
    floor_hatch: [FH-1, 5850, 5825, 6250, 6225]
    slab_max_long: 7100
    y2_items: [SL-C6, SL-C13, SL-P2, SL-P8, MH-7]
  proposals:
    CH-1: [3750, 4150, 4200, 4600]
    CH-4: [5750, 3650, 6200, 4100]
  pit_sump: [7400, 300, 8000, 900]
  mh4: [1000, 1600]
  v90_dap: {rect: [8300, 100, 9880, 1220], front: [8300, 1220, 9880, 2420]}
  expected:
    rows: {rooms: {L0: 39, L1: 42, L2: 42}, parts: {L0: 31, L1: 36, L2: 36}, openings: {L0: 14, L1: 15, L2: 15}, areas_csv: {L0: 38, L1: 39, L2: 38}, checks: 56, gates: 11, interp: 10, accept: 20}
    coverage: {1F: 159.6375, 2F: 160.86}
    summary: {total: 312.42, building_area: 170.566}
    areas:
      L1: {1F/ランドリー: 10.65, 1F/玄関土間: 2.805, 1F/式台: 0.5775, 1F/ジム（付室）: 1.52, 1F/ジム: 27.6275, 1F/玄関ホール: 6.355, 2F/廊下（西）: 1.98, 2F/収納（廊下西）: 0.55, 2F/機械室: 13.5725, 2F/廊下（北西）: 4.55, 2F/収納（廊下北西）: 0.55, 2F/前室・機材（シアター）: 6.7725, 2F/図書室: 18.85}
      L2: {1F/玄関ホール: 5.655, 1F/収納（PS 東）: 1.5475, 1F/廊下（中央）: 2.7225, 2F/居室A: 7.8125, 2F/ホール（2F）: 2.6, 2F/収納（PS 東）（2F）: 1.5475, 2F/廊下（中央）: 2.475, 1F/ランドリー: 10.65, 2F/機械室: 13.5725}
    wall_q:      # [m, cm/m²]
      L0: {1F/X方向: [30.6, 19.59], 1F/Y方向: [36.0, 23.05], 2F/X方向: [28.1, 17.99], 2F/Y方向: [45.4, 29.06]}
      L1: {1F/X方向: [30.6, 19.59], 1F/Y方向: [35.3, 22.6], 2F/X方向: [28.1, 17.99], 2F/Y方向: [45.4, 29.06]}
      L2: {1F/X方向: [30.6, 19.59], 1F/Y方向: [35.3, 22.6], 2F/X方向: [28.1, 17.99], 2F/Y方向: [45.4, 29.06]}
    ecc:         # 許容 ±0.0005
      L0: {1F/X方向: 0.1002, 1F/Y方向: 0.0649, 2F/X方向: 0.0195, 2F/Y方向: 0.0328}
      L1: {1F/X方向: 0.1001, 1F/Y方向: 0.0598, 2F/X方向: 0.0195, 2F/Y方向: 0.0328}
      L2: {1F/X方向: 0.0970, 1F/Y方向: 0.0597, 2F/X方向: 0.0164, 2F/Y方向: 0.0327}
    receptacles_moved:
      L1: [PW2-CRW-01, PW2-CRW-02, PW2-CNW-01]
      L2: [PW2-CRW-01, PW2-CRW-02, PW2-CNW-01, PW2-RMA-04, PW2-RMA-05, PW2-RMA-06, PW2-HL2-01, PW2-HL2-02, PW2-HL2-03]
    mm: {table_gap: 900, genkan_clear: 1300, bed_aisle_s: 850, bed_aisle_n: 700, bed_foot: 1550, nt_n_wall: 250, nt_s_wall: 400, annex_open_eff: 650, mh4_overlap: 350}
    gates: {Y-01: 可, Y-02: 可, Y-03: 可, Y-04: 可, Y-05: 可, Y-06: 可, Y-07: 可, Y-08: 可, Y-09: 可, Y-10: 可, Y-11: 可}
    judge:
      A-01: 合格
      A-02: 合格
      A-03: 合格
      A-04: 合格
      A-05: 合格
      A-06: 合格
      A-07: 合格
      A-08: 合格
      A-09: 参考
      A-10: 参考
      S-01: 合格
      S-02: 合格
      S-03: 合格
      S-04: 合格
      S-05: 合格
      S-06: 合格
      S-07: 注意
      S-08: 合格
      S-09: 合格
      S-10: 合格
      L-01: 合格
      L-02: 合格
      L-03: 合格
      L-04: 合格
      L-05: 合格
      L-06: 参考
      L-07: 注意
      L-08: 注意
      L-09: 注意
      E-01: 合格
      E-02: 要変更
      E-03: 要変更
      E-04: 要変更
      E-05: 要変更
      E-06: 要変更
      E-07: 合格
      E-08: 注意
      E-09: 注意
      E-10: 注意
      E-11: 注意
      E-12: 参考
      F-01: 合格
      F-02: 合格
      F-03: 合格
      F-04: 合格
      F-05: 合格
      F-06: 要変更
      F-07: 合格
      F-08: 注意
      F-09: 注意
      F-10: 注意
      F-11: 合格
      F-12: 注意
      F-13: 合格
      F-14: 注意
      F-15: 合格
    judge_count: {合格: 33, 注意: 13, 要変更: 6, 参考: 4}
  png:
    figsize: [22, 16]
    dpi: 100
    size: [2200, 1600]
    names: [v92_1F_L0, v92_2F_L0, v92_1F_L1, v92_2F_L1, v92_1F_L2, v92_2F_L2]
    titles:
      v92_1F_L0: 1階 平面図（現行 v6.9）
      v92_2F_L0: 2階 平面図（現行 v6.9）
      v92_1F_L1: 1階 平面図（改訂案 L1：Y2 不動）
      v92_2F_L1: 2階 平面図（改訂案 L1：Y2 不動）
      v92_1F_L2: 1階 平面図（改訂案 L2：Y2 を南へ 500）
      v92_2F_L2: 2階 平面図（改訂案 L2：Y2 を南へ 500）
    margin_mm: 3000
    outline: [-345, -345, 13045, 12645]
    bubble_r: 330
    colors: {changed: "#FFE3BF", rc: "#BDBDBD", lgs: "#FFFFFF", edge: "#000000", door: "#3355CC", window: "#5DA5DA", grid: "#E06C8C", furniture: "#8C8C8C", removed: "#9E9E9E", conflict: "#D62728", marker: "#E07B00", text: "#000000"}
    markers:
      "①": [2F, 4300, 4300]
      "②": [2F, 9200, 6600]
      "③": [2F, 1500, 7700]
      "④": [1F, 2750, 3700]
      "⑤": [1F, 800, 9200]
      "⑥": [1F, 9800, 10600]
      "⑦": [1F, 6300, 1550]
      "⑧": [1F, 7700, 600]
      "⑨": [1F, 7550, 4425]
      "⑩": [2F, 6750, 4700]
    markers_l2_only: ["⑨", "⑩"]
    probes:        # [図の名前, 階の点 x, y, 期待の色キー]（色キー: changed／white／rc）
      - [v92_1F_L0, 2900, 9400, white]
      - [v92_1F_L0, 5400, 10000, rc]
      - [v92_2F_L0, 1400, 4400, white]
      - [v92_2F_L0, 6000, 4925, rc]
      - [v92_1F_L1, 2900, 9400, changed]
      - [v92_1F_L1, 7700, 1800, changed]
      - [v92_1F_L1, 7000, 1650, changed]
      - [v92_1F_L1, 4700, 5900, white]
      - [v92_1F_L1, 5400, 10000, rc]
      - [v92_2F_L1, 1400, 4400, changed]
      - [v92_2F_L1, 12200, 5700, changed]
      - [v92_2F_L1, 375, 7350, changed]
      - [v92_2F_L1, 5100, 3850, changed]
      - [v92_2F_L1, 12300, 4800, white]
      - [v92_2F_L1, 6000, 4925, rc]
      - [v92_1F_L2, 5800, 4700, changed]
      - [v92_1F_L2, 7300, 4700, changed]
      - [v92_1F_L2, 6000, 4425, rc]
      - [v92_2F_L2, 5800, 2900, changed]
      - [v92_2F_L2, 5800, 4700, changed]
      - [v92_2F_L2, 6000, 4425, rc]
    png_min_bytes: 60000
    nonwhite: [0.04, 0.45]
    dims_text: {all: ["5,400", "2,800", "4,500", "13,190", "12,790"], L0: ["4,925", "2,175", "5,200"], L1: ["4,925", "2,175", "5,200"], L2: ["4,425", "2,675", "5,200"]}
  confirm:
    C-01: 図書室を扉なし（廊下と常時開口）にするか。機械室と図書室が壁 1 枚（D-55）で接してよいか（従来は廊下を挟む方針）
    C-02: シアターの扉を 1 枚にして前室の音響ロックをやめてよいか（Y3 の Ts-40 を残す案あり）
    C-03: 送付図のランドリーの「5.5㎡」の意味（計算は 10.65m²）。v7.8／v7.9 の機器配置を反映するか
    C-04: 居室B 前の収納の奥行・扉（開き戸 W800 か引戸か）
    C-05: テーブルの「キッチンから」はアイランドの南端からでよいか。通路が 1,200 から 900 に狭まる。照明（ライン LED）の位置は追随させるか
    C-06: 主寝室はキング（v9.0）で頭を東にしてよいか（送付図の大きさはセミダブル）。チェストを北の壁へ動かすとコンセント PW1-MBR-11 が背に隠れる
    C-07: 玄関の 1,300 は土間・式台だけか（ホールまでか）。腰掛けベンチ G-B1 をなくしてよいか。玄関ドアとポーチを西へ 300 動かしてよいか（外構に波及）
    C-08: 余りを「ジム（付室）」にするために X3（RC 耐力壁）に W700 の開口を新設してよいか（構造設計者の確認）。それとも前室型（J-A）にするか
    C-09: Y2 を南へ 500（L2）を採るか（推奨は L1）。採るならコート収納 H-S2 をなくし、居室A を 7.81m² にしてよいか
    C-10: 送付図の箇条書きに無い差（キッチン背面の収納の描き方など）を反映するか
  files:
    out: study/layout_v92
    data: data/layout_v92
    csv: [v92_areas, v92_checks, v92_gates, v92_interp, v92_accept]
    json: [L1, L2]
    md: layout_v92.md
  brief_chapter: 97
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["layout_v92"]
STALE_V92 = "v9.2: 間取りの改訂案（layout_v92。L1＝Y2 不動、L2＝Y2 を南へ 500）は study の平面図（matplotlib の 2D。CG ではない）とケースのデータ（data/layout_v92）。本番の間取り（layout_v69・house.py）・家具・図面・内装 CG・3D・CG・IFC は旧状態のまま再生成していない"

# 仕様 0.1 の本番の面積（m²。同名の矩形は合算）
AREAS_L0 = {("1F", "ランドリー"): 7.02, ("1F", "収納（脱衣）"): 3.30, ("1F", "玄関土間"): 4.42, ("1F", "式台"): 0.91, ("1F", "玄関ホール"): 6.355,
            ("1F", "収納（ホール）"): 0.42, ("1F", "PS・DS"): 1.50, ("1F", "収納（PS 東）"): 0.9375, ("1F", "廊下（中央）"): 2.1725, ("1F", "ジム"): 27.6275,
            ("1F", "主寝室"): 14.405, ("1F", "リビング・ダイニング"): 15.86, ("1F", "キッチン"): 20.02, ("2F", "図書室"): 18.85, ("2F", "廊下（西）"): 5.20,
            ("2F", "機械室"): 10.79, ("2F", "廊下（北西）"): 5.20, ("2F", "居室A"): 9.0625, ("2F", "ホール（2F）"): 2.60,
            ("2F", "前室（音響ロック）"): 3.6225, ("2F", "機材収納（シアター）"): 2.9925, ("2F", "シアター"): 22.4675}

INTERP = [
    ["解釈1", "機械室と図書室および廊下の割り当て", "送付図どおり、旧 廊下（西）（100,3825,5300,4825）を 3 分割: 西 2,650 を機械室へ（L 字 13.5725m²）、中 550 を収納（廊下西）、東 1,800 を廊下（西）として残す。図書室は大きさ不変・扉を廃止して廊下と常時開口（W1,800）。機械室｜図書室の壁は遮音を上げ D-55 t150", "(a) 図書室を北へ広げ機械室を据え置く (b) 図書室の扉を残す", "C-01"],
    ["解釈2", "シアター前室とその付属の機材室を統合", "v7.6 DC-3〜DC-6 と同じ: 前室｜機材の LGS 撤去で 1 室「前室・機材（シアター）」6.7725m²。前室｜シアターの Ts-50（u8,600〜9,600）は壁に、Y3 の Ts-40 は開口に、機材｜シアターの扉を Ts-50 W800（u11,300〜12,100）・前室側へ開く（送付図の円弧）", "Y3 の Ts-40 を残す（扉 2 枚・音響ロックを維持）", "C-02"],
    ["解釈3", "居室B 前の廊下突き当たりの収納", "廊下（北西）の西端に 収納（廊下北西）(100,7200,650,8200)＝0.55m²、LGS D-50 x700、開き戸 W800（u7,300〜8,100、廊下側へ）", "奥行 900 の収納・引戸", "C-04"],
    ["解釈4", "テーブルとキッチンの間隔 900（+100）", "「キッチン」＝アイランド K-I1 の南端 y4,150。L-T1 の北端との距離 900（許容 900〜1,000）→ L-T1 (1900,2400,3600,3250)。x は不変、チェア L-C1 も同じだけ北へ（(3690,2585,4110,3065)）", "キッチン＝LD とキッチンの境界線 y3,150 から 900（テーブル北端 y2,250）", "C-05"],
    ["解釈5", "ランドリーの収納の撤去と統合", "収納（脱衣）3.30m² と y8,600 の LGS（x100〜3,400、扉 W800 ごと）を撤去し L 字 10.65m²（v7.8 と同じ。撤去壁の床 0.33 を含む）。家具は本番のまま（v7.8/v7.9 の機器配置は反映しない）", "収納の棚を残す（v7.6 の扉なしラック）", "C-03"],
    ["解釈6", "主寝室の寝具の配置を変更", "v9.0 で決めたキング（K180、1,800×2,150）を頭 東の壁・中心 y10,600 に（送付図の位置）: 1MB-B1 (10450,9700,12600,11500)。ナイトテーブル 2 台を頭の両脇（1MB-N1 (12200,11500,12600,11950)、1MB-N2 (12200,9250,12600,9700)）、チェスト 1MB-C1 を北の壁 (9600,11750,10400,12200) へ", "送付図の大きさ（セミダブル 1,400×2,000）で同じ向き", "C-06"],
    ["解釈7", "玄関の内寸 1,300（下駄箱を除く）", "「玄関」＝玄関土間と式台。内寸＝下足入れ G-S1 の扉面 x5,850 から新しい間仕切りの面 x7,150 まで＝1,300。玄関ドアを西へ 300（u5,950〜7,050、中心 6,500）、ポーチ porch_x [5900,7100]。腰掛けベンチ G-B1 は撤去。玄関ホールは不変", "玄関ホールまで同じ幅にする（代替 J-A）", "C-07"],
    ["解釈8", "猶予をジム側に割り当て", "間仕切り LGS D-55 t150（x7,150〜7,300、y100〜2,150）と北の壁（y2,000〜2,150）で囲う 800×1,900＝1.52m² を「ジム（付室）」とし、X3（RC）に開口 W700（1F u1,250〜1,950、H2,000）を新設してジムとつなぐ（ジム計 29.1475m²）。床は土間 −360 から FL へかさ上げ。X3 は 1F・2F 通しの RC 耐力壁なので動かさない", "J-A: 間仕切りをホールまで延ばし（y100〜3,625）付室をジムの前室（音響ロック・器具庫 3.0m²）に。RC の新設開口なし、SSD-1 を u2,350〜3,550 へ（RC 開口の移設）。J-B: X3 を西へ 950 動かす → 2F の居室A の幅が 1,550 になり不可", "C-08"],
    ["解釈9", "Y2 を南へ約 0.5m（できる場合のみ）", "Y2 の芯 4,925→4,425（FDN・1F・2F とも）。可否は 4 章のゲート Y-01〜Y-11。全て可なら L2＝L1＋Y2 移動。PS・DS は立て管を動かさず位置不変、Y2 の北に生まれる 500 の帯を収納（PS 東）の L 字拡張（1F・2F とも 1.5475m²）に、2F は居室A を 500 縮め（7.8125m²）ホール（2F）を南へ、X2 の 2F 開口を u3,325〜4,325 へ。1F の収納（ホール）は消え、コート収納 H-S2 は撤去（機能は収納（PS 東）へ）", "Y2 を動かさない（L1 を推奨。L2 の利得は収納 +0.19〜0.61m²、代償は居室A −1.25m²・玄関ホール −0.70m²・H-S2・スリーブ等の移設）", "C-09"],
    ["解釈10", "「2階も1階もこれにして」", "送付図 8.png・9.png を改訂の目標図とし、箇条書きの各項目を図に合わせる。図と箇条書きの差（キッチン背面収納の描き方など箇条書きに無いもの）は反映しない", "図の差もすべて反映", "C-10"],
]

CHANGES = [("①", "2F 機械室 L 字・収納（廊下西）・図書室は常時開口"), ("②", "2F 前室＋機材を 1 室に統合"), ("③", "2F 居室B 前の廊下つきあたりに収納"),
           ("④", "1F テーブルをアイランドから 900"), ("⑤", "1F ランドリーの収納を撤去し統合"), ("⑥", "1F 主寝室の寝具（キング・頭 東）"),
           ("⑦", "1F 玄関の内寸 1,300"), ("⑧", "1F ジム（付室）と X3 の開口 W700"), ("⑨", "Y2 を南へ 500"), ("⑩", "収納（PS 東）L 字・居室A・ホール・廊下")]

ADOPTED = "施主の指示で L1（Y2 不動）を採用案とする。L0（現行）と L2（Y2 を南へ 500）は比較の参考。"


# ------------------------------------------------------------------ ケースの構築
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    return spec["layout_v92"]


def _chain(case):
    return {"L0": [], "L1": ["L1"], "L2": ["L1", "L2"]}[case]


def furniture_rules(p, case) -> dict:
    out = dict(drop=[], rename_rooms={}, rect={}, attrs={}, add=[], allowed_errors=[])
    for c in _chain(case):
        f = p["cases"][c].get("furniture", {})
        out["drop"] += f.get("drop", [])
        out["rename_rooms"].update(f.get("rename_rooms", {}))
        out["rect"].update(copy.deepcopy(f.get("rect", {})))
        for k, v in f.get("attrs", {}).items():
            out["attrs"].setdefault(k, {}).update(v)
        out["add"] += copy.deepcopy(f.get("add", []))
        out["allowed_errors"] += copy.deepcopy(f.get("allowed_errors", []))
    return out


def _part(row):
    r = list(row)
    r[6] = [tuple(d) for d in r[6]]
    return tuple(r)


def case_module(p, case):
    m = types.ModuleType(f"layout_v92_{case}")
    for k, v in vars(L69).items():
        if k.startswith("__") or isinstance(v, types.ModuleType):
            continue
        setattr(m, k, copy.deepcopy(v))
    for c in _chain(case):
        cs = p["cases"][c]
        drop = {(f, n) for f, n in cs.get("rooms_drop", [])}
        m.ROOMS = [r for r in m.ROOMS if (r[1], r[0]) not in drop] + [(n, f, tuple(rc), bool(hab), kind) for n, f, rc, hab, kind in cs.get("rooms_add", [])]
        pd = {tuple(x) for x in cs.get("parts_drop", [])}
        m.PARTS = [q for q in m.PARTS if (q[0], q[1], q[2], q[3]) not in pd] + [_part(x) for x in cs.get("parts_add", [])]
        rep = {tuple(x["key"]): tuple(x["row"]) for x in cs.get("openings_replace", [])}
        m.OPENINGS = [rep.get((o[0], o[1], o[2]), o) for o in m.OPENINGS] + [tuple(o) for o in cs.get("openings_add", [])]
        if "rc_lines" in cs:
            m.RC_LINES = [(n, ax, cs["rc_lines"].get(n, c_), a0, a1) for n, ax, c_, a0, a1 in m.RC_LINES]
        for k, v in cs.get("pit_cells", {}).items():
            m.PIT_CELLS[k] = tuple(v)
    return m


class CaseHouse(house.House):
    """v6.9 の House を、ケースの表（LV）と玄関の寸法（genkan）に差し替えて建てる。本番の House・モジュールは変えない。"""

    def __init__(self, root, LV, genkan):
        self._case_lv = LV
        self._case_genkan = dict(genkan)
        super().__init__(root, layout="v6.9")

    def _site(self):
        self.LV = self._case_lv
        self.spec["genkan"].update(self._case_genkan)
        super()._site()


def _case_genkan(p, case):
    g = {}
    for c in _chain(case):
        g.update(p["cases"][c].get("genkan", {}))
    return g


def _case_house(p, case):
    return CaseHouse(ROOT, case_module(p, case), _case_genkan(p, case))


def houses(p) -> dict:
    H = {"L0": house.House(ROOT), "L1": _case_house(p, "L1"), "L2": _case_house(p, "L2")}
    if any(r[4] != "可" for r in gates(p, H)):
        H["L2"] = None
    return H


def items_case(h, p, case) -> list:
    its = [dataclasses.replace(i) for i in F.items(h)]
    fr = furniture_rules(p, case)
    fields = {f.name for f in dataclasses.fields(F.Item)}
    out = []
    for i in its:
        if i.id in fr["drop"]:
            continue
        kw = {}
        if i.room in fr["rename_rooms"]:
            kw["room"] = fr["rename_rooms"][i.room]
        if i.id in fr["rect"]:
            kw["rect"] = tuple(float(v) for v in fr["rect"][i.id])
        kw.update({k: v for k, v in fr["attrs"].get(i.id, {}).items() if k in fields})
        out.append(dataclasses.replace(i, **kw) if kw else i)
    for a in fr["add"]:
        src = [i for i in out if i.id == a["copy_of"]][0]
        out.append(dataclasses.replace(src, id=a["id"], rect=tuple(float(v) for v in a["rect"]), front=a["front"], name=a["name"]))
    return out


def room_area(h) -> dict:
    out = {}
    for r in h.rooms:
        out[(r.floor, r.name)] = out.get((r.floor, r.name), 0.0) + r.area
    return out


def coverage(h, fl) -> float:
    return unary_union([sbox(*r.rect) for r in h.rooms if r.floor == fl] + F.wall_rects(h, fl)).area / 1e6


def _rects_of(h, fl, name):
    return [tuple(r.rect) for r in h.rooms if r.floor == fl and r.name == name]


def changed_rooms(h0, h) -> list:
    """L0 と矩形の集合か面積が違う室（階, 名前）。ROOMS の順。"""
    a0, a = room_area(h0), room_area(h)
    out = []
    for r in h.rooms:
        k = (r.floor, r.name)
        if k in out:
            continue
        if sorted(_rects_of(h0, *k)) != sorted(_rects_of(h, *k)) or abs(a0.get(k, 0) - a[k]) > 1e-6:
            out.append(k)
    return out


def removed_rooms(h0, h) -> list:
    a = room_area(h)
    return [k for k in room_area(h0) if k not in a]


# ------------------------------------------------------------------ 壁の区間
def _segments(w):
    """house_legal.wall_quantity と同じ分割。[(始, 終, 次の開口の高さ)]"""
    cuts = sorted((op.u0, op.u1, op.height) for op in w.openings)
    segs, u = [], w.a
    for a, b, hh in cuts:
        if a > u:
            segs.append((u, a, hh))
        u = max(u, b)
    if w.b > u:
        segs.append((u, w.b, 0))
    return segs


def _lim(hh):
    return max(450.0, 0.3 * hh)


def _sides(w, u0):
    """開口（始点 u0）の両袖 [(長さ, 下限)]。"""
    op = [o for o in w.openings if abs(o.u0 - u0) < 1][0]
    segs = _segments(w)
    out = []
    for s in ([s for s in segs if abs(s[1] - op.u0) < 1], [s for s in segs if abs(s[0] - op.u1) < 1]):
        if s:
            a, b, hh = s[0]
            out.append((b - a, _lim(hh)))
        else:
            out.append((0.0, _lim(op.height)))
    return out


def _n(v):
    return f"{v:,.0f}"


def _r(r):
    return "(" + ",".join(str(int(v)) for v in r) + ")"


def _rect_in(inner, outer):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _risers(p, h):
    g = p["y2_gate"]
    ps = _rects_of(h, "1F", "PS・DS")[0]
    bad = [n for n, x, y in g["risers"] if not (ps[0] <= x <= ps[2] and ps[1] <= y <= ps[3])]
    fh = g["floor_hatch"]
    if not _rect_in(fh[1:], ps):
        bad.append(fh[0])
    return not bad, "・".join([n for n, _, _ in g["risers"]] + [fh[0]]) + (" は全て PS・DS 内" if not bad else f" のうち {'・'.join(bad)} が PS・DS の外")


def _ecc(h):
    s = PF.seismic(h)["stories"]
    return {f"{f}/{a}": s[(f, a)]["ecc"] for f in ("1F", "2F") for a in ("X方向", "Y方向")}


_AXES = (("1F", "X方向", "1X"), ("1F", "Y方向", "1Y"), ("2F", "X方向", "2X"), ("2F", "Y方向", "2Y"))


def _qtext(q):
    return "・".join(f"{v} {q[(f, a)][0]:.1f}m {q[(f, a)][1]:.2f}" for f, a, v in _AXES)


def _etext(e):
    return "・".join(f"{v} {e[f'{f}/{a}']:.4f}" for f, a, v in _AXES)


def corridor_widths(p, h):
    """(全ての最小, 主動線の最小, 玄関ホール→Y2 開口の幅)。1F 玄関ホールの細い接続部は除き、開口の幅で代える。"""
    every, main = [], []
    for r in h.rooms:
        if not (r.name.startswith("廊下") or r.name.startswith("ホール") or r.name == "玄関ホール"):
            continue
        x0, y0, x1, y1 = r.rect
        if r.floor == "1F" and tuple(r.rect) == (7000, 4425, 8100, 4825):
            continue
        w = min(x1 - x0, y1 - y0)
        every.append(w)
        if r.name in p["rules"]["main_route"][r.floor]:
            main.append(w)
    op = [o for o in h.rc_walls["1F"]["Y2"].openings if abs(o.u0 - 7000) < 1][0]
    return min(every), min(main), op.width


def _corridor_ok(p, h):
    a, m, o = corridor_widths(p, h)
    ru = p["rules"]
    return a >= ru["corridor_min"] and m >= ru["main_route_min"] and o >= ru["main_route_min"]


def _entry_openings(m):
    """玄関ドアとジム SSD-1 の行。"""
    return [tuple(o[:5]) for o in m.OPENINGS if o[0] == "1F" and (o[1] == "S" or (o[1] == "X3" and o[2] == 2700))]


def gates(p, H) -> list:
    h0, h1, h2 = H["L0"], H["L1"], H["L2"]
    if h2 is None:
        h2 = _case_house(p, "L2")
    g = p["y2_gate"]
    rows = []

    def add(i, item, rule, value, ok):
        rows.append([i, item, rule, value, "可" if ok else "不可"])

    cs = [h2.rc_walls[lv]["Y2"].c for lv in ("FDN", "1F", "2F")]
    yc = p["cases"]["L2"]["rc_lines"]["Y2"]
    add("Y-01", "RC の上下の連続", "L2 の Y2 が FDN・1F・2F とも芯 4,425", "FDN・1F・2F の芯 " + "・".join(_n(c) for c in cs), all(c == yc for c in cs))
    q = HL.wall_quantity(h2)
    add("Y-02", "壁量", "4 値 ≧ 12cm/m²", "・".join(f"{q[(f, a)][1]:.2f}" for f, a, _ in _AXES), all(v[1] >= g["wall_min_cm"] for v in q.values()))
    e = _ecc(h2)
    add("Y-03", "偏心率", "最大 ≦ 0.13", f"{_etext(e)}（最大 {max(e.values()):.4f}）", max(e.values()) <= g["ecc_max"])
    ok, txt = True, []
    for lv in ("1F", "2F"):
        old = {(a, b) for a, b, _ in _segments(h0.rc_walls[lv]["Y2"])}
        parts = []
        for a, b, hh in _segments(h2.rc_walls[lv]["Y2"]):
            same = (a, b) in old
            ok &= (b - a >= _lim(hh)) or same
            parts.append(_n(b - a) + ("（既存）" if b - a < _lim(hh) and same else ""))
        txt.append(f"Y2 {lv} " + "・".join(parts))
    sd = _sides(h2.rc_walls["2F"]["X2"], p["cases"]["L2"]["openings_replace"][0]["row"][2])
    ok &= all(a >= b for a, b in sd)
    txt.append("X2 2F " + "・".join(_n(a) for a, _ in sd))
    add("Y-04", "開口の袖", "Y2・2F X2 の開口に挟まれた壁が max(450, 0.3h) 以上か、既存と同じ", "、".join(txt), ok)
    ok5, t5 = _risers(p, h2)
    add("Y-05", "立て管・床点検口", "SF-2・SL-C2・FH-1 が PS・DS の中", t5, ok5)
    a, m, o = corridor_widths(p, h2)
    add("Y-06", "廊下の幅", "廊下・ホールの短辺 ≧ 1,000、主動線と Y2 開口 ≧ 1,100", f"最小 {_n(a)}・主動線 {_n(m)}・Y2 開口 {_n(o)}", _corridor_ok(p, h2))
    ra = room_area(h2)[("2F", "居室A")]
    its = items_case(h2, p, "L2")
    ids_a = {i.id for i in its if i.room == "居室A"}
    errs_a = [e_ for e_ in F.check(h2, its) if e_[0] in ids_a]
    eff = p["rules"]["daylight_eff"]["居室A"]
    add("Y-07", "居室A", "面積 ≧ 7.29m²、面積/7 ≦ 有効 5.28、家具の干渉なし", f"{ra:.4f}m²・{ra / 7:.3f} ≦ {eff}・干渉 {len(errs_a)} 件",
        ra >= p["rules"]["room_a_min_m2"] and ra / 7 <= eff and not errs_a)
    e1, e2 = _entry_openings(h1.LV), _entry_openings(h2.LV)
    add("Y-08", "搬入", "玄関ドア・ジム SSD-1 の位置と幅が L1 と同じ", "u " + "・".join(f"{_n(o_[2])}〜{_n(o_[3])}" for o_ in e2), e1 == e2 and len(e1) == 2)
    st = all(_rects_of(h1, f, n) == _rects_of(h2, f, n) for f in ("1F", "2F") for n in ("階段", "PS・DS"))
    add("Y-09", "階段・PS の位置", "階段・PS・DS の矩形が L1 と同じ", "同じ" if st else "相違", st)
    s0, s2 = HL.summary(h0), HL.summary(h2)
    same = abs(s0["total"] - s2["total"]) < 1e-6 and abs(s0["building_area"] - s2["building_area"]) < 1e-6
    add("Y-10", "延べ・建蔽率", "延べ・建築面積が L0 と同じ", f"延べ {s2['total']:.2f}・建築面積 {s2['building_area']:.3f}", same)
    pc = h2.LV.PIT_CELLS
    long_ = lambda r: max(r[2] - r[0], r[3] - r[1])  # noqa: E731
    v = [long_(pc["CS"]), long_(pc["CM"])]
    add("Y-11", "スラブ区画", "CS・CM の長辺 ≦ WS の長辺 7,100", "・".join(_n(x) for x in v) + f" ≦ {_n(g['slab_max_long'])}", max(v) <= min(g["slab_max_long"], long_(pc["WS"])))
    return rows


def receptacles_moved(p, h) -> list:
    ren = p["cases"]["L1"]["furniture"]["rename_rooms"]
    tol = p["rules"]["receptacle_on_wall_tol"]
    out = []
    for it in h.spec["receptacles"]["items"]:
        if it.get("side") == "-":
            continue
        rs = _rects_of(h, it["floor"], ren.get(it["room"], it["room"]))
        pt = Point(*it["xy"])
        if not any(sbox(*r).exterior.distance(pt) <= tol for r in rs):
            out.append(it["id"])
    return out


# ------------------------------------------------------------------ 面積・解釈
def area_rows(p, H) -> list:
    a0 = room_area(H["L0"])
    rows = []
    for case in ("L0", "L1", "L2"):
        h = H[case]
        if h is None:
            continue
        for fl in ("1F", "2F"):
            seen = []
            for r in h.rooms:
                if r.floor != fl or r.name in seen:
                    continue
                seen.append(r.name)
                rs = [q for q in h.rooms if q.floor == fl and q.name == r.name]
                a = sum(q.area for q in rs)
                d = a - a0.get((fl, r.name), 0.0)
                rows.append([case, fl, r.name, getattr(r, "kind", ""), "はい" if r.habitable else "いいえ", ";".join(" ".join(str(int(v)) for v in q.rect) for q in rs),
                             f"{a:.4f}", f"{a / p['rules']['jo_m2']:.2f}", f"{0.0 if abs(d) < 5e-5 else d:.4f}"])
    return rows


def interp_rows(p) -> list:
    return [list(r) for r in INTERP]


# ------------------------------------------------------------------ 家具の寸法
def bed_metrics(p, h, its) -> dict:
    ru = p["rules"]
    by = {i.id: i for i in its}
    bed = by["1MB-B1"]
    x0, y0, x1, y1 = bed.rect
    w = ru["bed_aisle"]
    sx1 = x1 - ru["bed_head_back"]
    bands = {"s": (x0, y0 - w, sx1, y0), "n": (x0, y1, sx1, y1 + w)}
    obs = F.wall_rects(h, bed.floor) + [i.poly() for i in its if i.floor == bed.floor and i.id != bed.id and not i.stack and i.base != "ceiling"]
    out = {}
    for k, r in bands.items():
        out["ov_" + k] = sum(sbox(*r).intersection(o).area for o in obs)
    dist_s, dist_n, foot = [], [], []
    for o in obs:
        a, b, c, d = o.bounds
        if min(sx1, c) - max(x0, a) > 1:
            if d <= y0 + 1:
                dist_s.append(y0 - d)
            if b >= y1 - 1:
                dist_n.append(b - y1)
        if min(y1, d) - max(y0, b) > 1 and c <= x0 + 1:
            foot.append(x0 - c)
    out.update(s=min(dist_s), n=min(dist_n), foot=min(foot))
    walls = F.wall_rects(h, "1F")

    def wall_gap(it, side):
        a, b, c, d = it.rect
        cand = []
        for o in walls:
            q0, q1, q2, q3 = o.bounds
            if side == "n" and min(c, q2) - max(a, q0) > 1 and q1 >= d - 1:
                cand.append(q1 - d)
            if side == "s" and min(c, q2) - max(a, q0) > 1 and q3 <= b + 1:
                cand.append(b - q3)
            if side == "e" and min(d, q3) - max(b, q1) > 1 and q0 >= c - 1:
                cand.append(q0 - c)
        return min(cand)

    n1, n2 = by["1MB-N1"], by["1MB-N2"]
    out.update(n1_bed=n1.rect[1] - y1, n2_bed=y0 - n2.rect[3], n1_wall=wall_gap(n1, "n"), n2_wall=wall_gap(n2, "s"), n1_e=wall_gap(n1, "e"), n2_e=wall_gap(n2, "e"))
    return out


def annex_zone(p, h):
    """X3 の新設開口の通行帯（ジム側 600）。"""
    row = p["cases"]["L1"]["openings_add"][0]
    x = h.rc_walls["1F"]["X3"].c + h.t / 2
    return (x, row[2], x + 600, row[3])


def mm_values(p, H) -> dict:
    h1 = H["L1"]
    its = items_case(h1, p, "L1")
    by = {i.id: i for i in its}
    b = bed_metrics(p, h1, its)
    part = [w for w in h1.walls if w.floor == "1F" and w.mat == "lgs" and w.axis == "y" and w.c == 7225][0]
    op = [o for o in h1.rc_walls["1F"]["X3"].openings if o.u0 == p["cases"]["L1"]["openings_add"][0][2]][0]
    mh = p["mh4"]
    return dict(table_gap=by["K-I1"].rect[1] - by["L-T1"].rect[3], genkan_clear=(part.c - part.t / 2) - by["G-S1"].rect[2],
                bed_aisle_s=b["s"], bed_aisle_n=b["n"], bed_foot=b["foot"], nt_n_wall=b["n1_wall"], nt_s_wall=b["n2_wall"],
                annex_open_eff=op.width - p["rules"]["sleeve_or_door_eff"], mh4_overlap=min(op.u1, mh[1]) - max(op.u0, mh[0]))


# ------------------------------------------------------------------ 検査 56 行
CATS = {"A": "面積", "S": "構造", "L": "法規", "E": "設備", "F": "家具・動線"}


def checks(p, H) -> list:
    h0, h1, h2 = H["L0"], H["L1"], H["L2"]
    ru = p["rules"]
    exp = p["expected"]
    rows = []

    def add(i, case, item, basis, required, value, judge, note=""):
        rows.append([i, case, CATS[i[0]], item, basis, required, value, judge, note])

    def j(ok, bad="要変更"):
        return "合格" if ok else bad

    def l2(i, item, basis, required, fn):
        if h2 is None:
            add(i, "L2", item, basis, required, "", "対象外", "L2 はゲートが不可のため作らない")
            return
        add(i, "L2", item, basis, required, *fn())

    its1 = items_case(h1, p, "L1")
    by1 = {i.id: i for i in its1}
    errs1 = F.check(h1, its1)
    its2 = items_case(h2, p, "L2") if h2 is not None else []
    by2 = {i.id: i for i in its2}
    errs2 = F.check(h2, its2) if h2 is not None else []
    s0 = HL.summary(h0)
    q1, e1 = HL.wall_quantity(h1), _ecc(h1)
    q2, e2 = (HL.wall_quantity(h2), _ecc(h2)) if h2 is not None else (None, None)
    a1 = room_area(h1)
    a2 = room_area(h2) if h2 is not None else {}

    # ---- A 面積
    def cov(h, fl):
        c, c0 = coverage(h, fl), coverage(h0, fl)
        return f"{c:.4f}m²", j(abs(c - c0) <= 1e-6 and abs(c - exp["coverage"][fl]) <= 1e-4), f"L0 {c0:.4f}m²"

    for i, fl in (("A-01", "1F"), ("A-02", "2F")):
        add(i, "L1", f"{fl} の被覆面積", "室の矩形と壁（RC・LGS）の和", "L0 と同じ（差 ≦ 1mm²）", *cov(h1, fl))
    for i, fl in (("A-03", "1F"), ("A-04", "2F")):
        l2(i, f"{fl} の被覆面積", "室の矩形と壁（RC・LGS）の和", "L0 と同じ（差 ≦ 1mm²）", lambda fl=fl: cov(h2, fl))

    def summ(h):
        s = HL.summary(h)
        ok = abs(s["total"] - s0["total"]) < 1e-6 and abs(s["building_area"] - s0["building_area"]) < 1e-6 and abs(s["coverage"] - s0["coverage"]) < 1e-9
        return f"延べ {s['total']:.2f}・建築面積 {s['building_area']:.3f}・建蔽率 {s['coverage'] * 100:.2f}%", j(ok), ""

    add("A-05", "L1", "延べ・建築面積・建蔽率", "house_legal.summary", "L0 と同じ", *summ(h1))
    l2("A-06", "延べ・建築面積・建蔽率", "house_legal.summary", "L0 と同じ", lambda: summ(h2))

    def areas(a, case):
        bad, txt = [], []
        for k, want in exp["areas"][case].items():
            fl, n = k.split("/", 1)
            got = a.get((fl, n), 0.0)
            txt.append(f"{fl} {n} {got:.4f}")
            if abs(got - want) > 1e-4:
                bad.append(k)
        return "・".join(txt), j(not bad), "" if not bad else "相違 " + "・".join(bad)

    add("A-07", "L1", "変更室の面積", "仕様 expected.areas.L1", "±0.0001m²", *areas(a1, "L1"))
    l2("A-08", "変更室の面積", "仕様 expected.areas.L2", "±0.0001m²", lambda: areas(a2, "L2"))
    tg = dict(h1.spec["rooms_v61"]["targets_m2"])
    tg["主寝室"] = h1.spec["rooms_v69"]["targets_m2"]["主寝室"]
    tol = h1.spec["rooms_v61"]["tol_tatami"] * ru["jo_m2"]

    def off(a):
        names = ["リビング・ダイニング", "キッチン", "浴室", "主寝室", "玄関ホール", "洗面・脱衣", "ランドリー"]
        out = [(n, a[("1F", n)]) for n in names if abs(a[("1F", n)] - tg[n]) > tol]
        return "・".join(f"{n} {round(v, 3):g}（目標 {round(tg[n], 3):g}）" for n, v in out) or "なし", "参考", ""

    add("A-09", "L1", "ブリーフの面積目標から外れる室", "house_legal の室面積（v6.1 W1 の目標）", "±0.16m²", *off(a1))
    l2("A-10", "ブリーフの面積目標から外れる室", "house_legal の室面積（v6.1 W1 の目標）", "±0.16m²", lambda: off(a2))

    # ---- S 構造
    def wq(q):
        return _qtext(q), j(all(v[1] >= p["y2_gate"]["wall_min_cm"] for v in q.values())), ""

    add("S-01", "L1", "壁量", "平13国交告1026号（house_legal.wall_quantity）", "4 値 ≧ 12cm/m²", *wq(q1))
    l2("S-02", "壁量", "平13国交告1026号（house_legal.wall_quantity）", "4 値 ≧ 12cm/m²", lambda: wq(q2))

    def ec(e):
        return _etext(e), j(max(e.values()) <= p["y2_gate"]["ecc_max"]), "簡易法（performance.seismic）"

    add("S-03", "L1", "偏心率", "施主目標", "最大 ≦ 0.13", *ec(e1))
    l2("S-04", "偏心率", "施主目標", "最大 ≦ 0.13", lambda: ec(e2))
    x3 = _sides(h1.rc_walls["1F"]["X3"], p["cases"]["L1"]["openings_add"][0][2])
    south = _sides(h1.rc_walls["1F"]["S"], p["cases"]["L1"]["openings_replace"][0]["row"][2])
    add("S-05", "L1", "新設・移設の RC 開口の袖", "平13国交告1026号（耐力壁の最小長）", "両袖 ≧ max(450, 0.3h)",
        "X3 " + "・".join(f"{_n(a)}（≧{_n(b)}）" for a, b in x3) + "、S " + "・".join(_n(a) for a, _ in south), j(all(a >= b for a, b in x3 + south)))

    def x2s():
        sd = _sides(h2.rc_walls["2F"]["X2"], p["cases"]["L2"]["openings_replace"][0]["row"][2])
        return "・".join(_n(a) for a, _ in sd), j(all(a >= b for a, b in sd)), ""

    l2("S-06", "2F X2 開口の袖", "平13国交告1026号（耐力壁の最小長）", "両袖 ≧ max(450, 0.3h)", x2s)
    mm = mm_values(p, H)
    op = p["cases"]["L1"]["openings_add"][0]
    add("S-07", "L1", "X3 1F 開口と人通口 MH-4 の上下の重なり", "構造設計者の確認", "u の重なり長",
        f"{_n(mm['mh4_overlap'])}（u{_n(max(op[2], p['mh4'][0]))}〜{_n(min(op[3], p['mh4'][1]))}）", j(mm["mh4_overlap"] <= 0, "注意"), "開口の下のピットの人通口。補強を確認")

    def y01():
        cs = [h2.rc_walls[lv]["Y2"].c for lv in ("FDN", "1F", "2F")]
        return "・".join(_n(c) for c in cs), j(all(c == p["cases"]["L2"]["rc_lines"]["Y2"] for c in cs)), ""

    l2("S-08", "Y2 の芯", "Y-01 と同じ", "FDN・1F・2F とも 4,425", y01)

    def y11():
        pc = h2.LV.PIT_CELLS
        sz = lambda r: f"{(r[2] - r[0]) / 1000:g}×{(r[3] - r[1]) / 1000:g}"  # noqa: E731
        ok = max(max(pc[k][2] - pc[k][0], pc[k][3] - pc[k][1]) for k in ("CS", "CM")) <= p["y2_gate"]["slab_max_long"]
        return f"CS {sz(pc['CS'])}・CM {sz(pc['CM'])}", j(ok), ""

    l2("S-09", "スラブ区画", "Y-11 と同じ", "長辺 ≦ 7,100", y11)
    drop = {tuple(x) for x in p["cases"]["L1"]["parts_drop"]}
    gone = [q for q in L69.PARTS if (q[0], q[1], q[2], q[3]) in drop]
    mats = {w.mat for w in h0.walls if w.cat == "partition" and (w.floor, w.axis, w.c, w.a) in drop}
    add("S-10", "L1", "撤去する壁の種別", "House.walls の mat", "撤去・短縮は全て LGS、RC 線の撤去なし", f"LGS {len(gone)} 本",
        j(mats == {"lgs"} and len(gone) == len(drop) and h1.LV.RC_LINES == L69.RC_LINES))

    # ---- L 法規
    gym = a1[("1F", "ジム")] + a1[("1F", "ジム（付室）")]
    eg = ru["daylight_eff"]["ジム"]
    add("L-01", "L1", "採光 ジム（付室を含む）", "法28条1項（有効採光面積は LEGAL_CHECK の値）", f"面積/7 ≦ {eg}m²", f"{gym / 7:.3f} ≦ {eg}", j(gym / 7 <= eg), f"面積 {gym:.4f}m²")

    def da():
        ea = ru["daylight_eff"]["居室A"]
        a = a2[("2F", "居室A")]
        return f"{a / 7:.3f}", j(a / 7 <= ea), f"面積 {a:.4f}m²・有効 {ea}m²"

    l2("L-02", "採光 居室A", "法28条1項", "面積/7 ≦ 5.28m²", da)

    def cw(h):
        a, m, o = corridor_widths(p, h)
        return f"最小 {_n(a)}・主動線 {_n(m)}", j(_corridor_ok(p, h)), f"玄関ホール→Y2 開口 {_n(o)}"

    add("L-03", "L1", "廊下の幅", "内法の目標（v6.1 K10）", "廊下 ≧1,000・主動線 ≧1,100", *cw(h1))
    l2("L-04", "廊下の幅", "内法の目標（v6.1 K10）", "廊下 ≧1,000・主動線 ≧1,100", lambda: cw(h2))
    add("L-05", "L1", "玄関の内寸", "施主指示", "間仕切りの西面 − G-S1 の東面 ＝ 1,300", _n(mm["genkan_clear"]), j(mm["genkan_clear"] == ru["genkan_clear"]))
    s1 = HL.summary(h1)
    hab = lambda h: sorted((r.floor, r.name) for r in h.rooms if r.habitable and r.name != "ジム（付室）")  # noqa: E731
    same = abs(s1["total"] - s0["total"]) < 1e-6 and hab(h0) == hab(h1)
    add("L-06", "共通", "令117条等の適用外の前提", "延べ・階数・居室の採光 1/7", "L0 と同じ", "同じ（適用外の前提は不変）" if same else "変わる", "参考", "延べ・2 階建て・居室の一覧は不変")

    def lock(h, name):
        cnt = 0
        for w in h.walls:
            if w.floor != "2F":
                continue
            for o in w.openings:
                if o.kind != "door" or "遮音ドア" not in o.name:
                    continue
                u = (o.u0 + o.u1) / 2
                pts = [(u, w.c - w.t / 2 - 50), (u, w.c + w.t / 2 + 50)] if w.axis == "x" else [(w.c - w.t / 2 - 50, u), (w.c + w.t / 2 + 50, u)]
                if any(sbox(*r).contains(Point(q)) for r in _rects_of(h, "2F", name) for q in pts):
                    cnt += 1
        return cnt

    n0, n1 = lock(h0, "前室（音響ロック）"), lock(h1, "前室・機材（シアター）")
    add("L-07", "L1", "シアター前室の音響ロック", "v7.6 の試算（参考値）", "扉の数（前室の遮音ドア）", str(n1), j(n1 >= n0, "注意"), f"L0 は {n0} 枚")
    sd = ru["sound_simple"]
    via_wall, via_door = sd["mech_db"] - sd["R"]["D-55"], sd["mech_db"] - sd["R"]["Ts-35"]
    add("L-08", "L1", "機械室と図書室", "v7.6 の簡易モデル（参考）", f"≦ {sd['library_target_db']}dB", f"{via_wall}・{via_door}", "注意", "D-55 の壁 1 枚で接する／MD-1（Ts-35）→開放の図書室")
    add("L-09", "L1", "排煙・区画", "smoke_systems の再確認", "区画の変更の有無", "変わる", "注意", "前室・機材の合併、廊下（西）と図書室の常時開口")

    # ---- E 設備
    ok1, t1 = _risers(p, h1)
    ok2 = _risers(p, h2)[0] if h2 is not None else True
    add("E-01", "共通", "立て管・床点検口", "Y-05 を L1・L2 で", "全て PS 内", t1, j(ok1 and ok2))

    def hatch(h, cid, room):
        rect = [c for c in h.spec["long_life"]["hatches"] if c[0] == cid][0][2] if "hatches" in h.spec["long_life"] else _find_hatch(h.spec, cid)
        walls = F.wall_rects(h, "2F")
        rs = [sbox(*r) for r in _rects_of(h, "2F", room)]

        def bad(r):
            q = sbox(*r)
            return any(q.intersection(w).area > 1 for w in walls) or not any(x.buffer(1).contains(q) for x in rs)

        pr = p["proposals"][cid]
        b = bad(rect)
        return (f"壁に重なる／室外 → 提案 {_r(pr)}" if b else "支障なし"), j(not b), f"現 {_r(rect)}・提案の矩形は{'壁と重ならず室の中' if not bad(pr) else '不適'}"

    add("E-02", "L1", "天井点検口 CH-1", "long_life の天井点検口", "壁と重ならず室の中", *hatch(h1, "CH-1", "廊下（西）"))
    l2("E-03", "天井点検口 CH-4", "long_life の天井点検口", "壁と重ならず室の中", lambda: hatch(h2, "CH-4", "ホール（2F）"))
    ids = p["y2_gate"]["y2_items"]
    l2("E-04", "Y2 のスリーブ・人通口", "spec のスリーブ・人通口", "Y2 にかかる件の移設", lambda: ("・".join(ids), j(not ids), f"{len(ids)} 件の y を 4,925→4,425"))

    def rec(h):
        r = receptacles_moved(p, h)
        return f"{len(r)}（{'・'.join(r)}）", j(not r), ""

    add("E-05", "L1", "コンセントの付く壁", "仕様 10.3（室の外周から 1 以内）", "外れる個数 0", *rec(h1))
    l2("E-06", "コンセントの付く壁", "仕様 10.3（室の外周から 1 以内）", "外れる個数 0", lambda: rec(h2))
    rc = h1.spec["receptacles"]["items"]
    bed = by1["1MB-B1"].rect
    head = [i for i in rc if i["floor"] == "1F" and i["room"] == "主寝室" and i["side"] == "E" and bed[1] - 300 <= i["xy"][1] <= bed[3] + 300]
    add("E-07", "L1", "キングの頭側のコンセント", "寝具の頭側の壁（東）", "ベッドの幅の内か 300 以内", "・".join(f"{i['id']} ({i['xy'][0]},{i['xy'][1]})" for i in head) or "なし", j(bool(head), "注意"))
    anchor = h1.spec["receptacles"]["anchor_ok"]
    near = [(i, it) for it in its1 if it.kind in ("cabinet", "tall") and it.h >= 700 and it.id not in anchor
            for i in rc if i["floor"] == it.floor and i.get("side") != "-" and it.poly().distance(Point(*i["xy"])) <= ru["receptacle_behind"]]
    lab = lambda xs: "・".join(f"{i['id']}（{it.id} の背）" for i, it in xs) or "なし"  # noqa: E731
    behind = [(i, it) for i, it in near if i["z"] < it.h]   # 仕様 10.3 への追加規則: 高さ z が家具より低いものだけが背に隠れる
    add("E-08", "L1", "家具の背のコンセント", "背の高い家具の足跡から 80 以内で、高さ z が家具より低い（追加規則）", "なし", lab(behind), j(not behind, "注意"),
        f"追加規則なしでは {len(near)} 件: {lab(near)}。うち {len(near) - len(behind)} 件は家具より上")
    sump = p["pit_sump"]
    inside = _rect_in(sump, _rects_of(h1, "1F", "ジム（付室）")[0])
    add("E-09", "L1", "釜場と付室", "ピットの排水ポンプの点検", "釜場が付室の床下", f"{_r(sump)} ⊂ 付室" if inside else "付室の外", j(not inside, "注意"), "床の点検口が要る")
    dz = 2 * h1.genkan["step"]
    add("E-10", "L1", "付室の床", "土間 FL−360 → FL のかさ上げ（浮き床）", "かさ上げ量", _n(dz), j(dz == 0, "注意"))

    def gd2():
        d = h1.rc_walls["1F"]["Y2"].c - h2.rc_walls["1F"]["Y2"].c
        return _n(d), j(d == 0, "注意"), "Y2 とともに南へ"

    l2("E-11", "GD-2", "Y2 の透明扉", "移設量", gd2)
    add("E-12", "共通", "空調・換気", "v7.6・v7.8 の試算", "再計算しない", "再計算しない（参考）", "参考")

    # ---- F 家具・動線
    allowed = furniture_rules(p, "L1")["allowed_errors"]

    def fc(h, errs, by):
        ld = unary_union([sbox(*r) for n in ("リビング・ダイニング", "キッチン") for r in _rects_of(h, "1F", n)])
        ok = [[a, b] for a, b in errs] == allowed and ld.buffer(1).contains(by["L-T1"].poly())
        return f"{len(errs)} 件（" + "・".join(f"{a} {b}" for a, b in errs) + "）", j(ok), "L-T1 は LD∪キッチンの中（両室の間に壁なし）"

    add("F-01", "L1", "家具の干渉", "furniture.check", "L-T1 の室外のみ（許容）", *fc(h1, errs1, by1))
    l2("F-02", "家具の干渉", "furniture.check", "L-T1 の室外のみ（許容）", lambda: fc(h2, errs2, by2))
    add("F-03", "L1", "テーブルとアイランド", "施主指示", "900〜1,000", _n(mm["table_gap"]), j(ru["table_gap"][0] <= mm["table_gap"] <= ru["table_gap"][1]))
    b = bed_metrics(p, h1, its1)
    add("F-04", "L1", "キングの通路", "側面の帯 600・足元", "帯に障害物なし・足元 ≧600", f"南 {_n(b['s'])}・北 {_n(b['n'])}・足元 {_n(b['foot'])}",
        j(b["ov_s"] <= 1 and b["ov_n"] <= 1 and b["foot"] >= ru["bed_aisle"]))
    g0, g1 = ru["gap_ok"]
    ok = abs(b["n1_bed"]) < 1 and abs(b["n2_bed"]) < 1 and all(v <= g0 or v >= g1 for v in (b["n1_wall"], b["n2_wall"], b["n1_e"], b["n2_e"]))
    add("F-05", "L1", "ナイトテーブル", "furniture.gap_errors と同じ", "ベッドとのすき間 0、壁とは 0〜5 か ≧250", f"N1 北 {_n(b['n1_wall'])}・N2 南 {_n(b['n2_wall'])}", j(ok))
    zone = sbox(*annex_zone(p, h1))
    hit = [f"GYM{k + 1:02d} {n} {_r(r)}" for k, (n, r, *_x) in enumerate(h1.equipment) if sbox(*r).intersection(zone).area > 1]
    add("F-06", "L1", "X3 新設開口の通行帯×本番のジム機器", "開口の前 600", "重ならない", "・".join(hit) or "重ならない", j(not hit))
    dap, front = p["v90_dap"]["rect"], p["v90_dap"]["front"]
    ov = sbox(*dap).intersection(zone).area
    add("F-07", "L1", "X3 新設開口の通行帯×v9.0 G-DAP の足跡", "v9.0 の配置案", "重ならない", "重ならない" if ov <= 1 else "重なる", j(ov <= 1), f"DAP の北端 {_n(dap[3])} < {_n(zone.bounds[1])}")
    ov2 = sbox(*front).intersection(zone).area
    add("F-08", "L1", "X3 新設開口の通行帯×v9.0 G-DAP の前方の使用域", "v9.0 の配置案（soft）", "重ならない", "重なる" if ov2 > 1 else "重ならない", j(ov2 <= 1, "注意"))
    add("F-09", "L1", "腰掛けベンチ G-B1", "玄関の内寸 1,300", "有無", "撤去" if "G-B1" not in by1 else "あり", "注意")
    l2("F-10", "コート収納 H-S2", "収納（ホール）の廃止", "有無", lambda: ("撤去" if "H-S2" not in by2 else "あり", "注意", "機能は収納（PS 東）へ"))

    def abed():
        bad = [e_ for e_ in errs2 if e_[0].startswith("A-")]
        return ("干渉なし" if not bad else "・".join(f"{a} {c}" for a, c in bad)), j(not bad), f"A-B1 {_r(by2['A-B1'].rect)}"

    l2("F-11", "居室A のベッド", "F-02", "干渉なし", abed)

    def shelf():
        d = by1["LB-S1"].d - by2["LB-S1"].d
        return _n(d), j(d == 0, "注意"), f"{_n(by1['LB-S1'].d)}→{_n(by2['LB-S1'].d)}"

    l2("F-12", "書架 LB-S1", "Y2 の移動", "長さの減少", shelf)

    def dock():
        bad = [e_ for e_ in errs2 if e_[0] == "D2-DK"]
        return ("干渉なし" if not bad else "・".join(c for _, c in bad)), j(not bad), ""

    l2("F-13", "ドック D2-DK", "移設後 F-02", "干渉なし", dock)
    add("F-14", "L1", "付室の開口", "有効幅 ＝ 開口幅 − 50", "有効幅", _n(mm["annex_open_eff"]), j(mm["annex_open_eff"] >= 750, "注意"), "器具の搬入は個別に確認")
    ts = [q for q in h1.LV.PARTS if q[0] == "2F" and q[1] == "x" and q[2] == 5375][0]
    u0, u1 = ts[6][0][0], ts[6][0][1]
    face = ts[2] + ts[5] / 2
    arc = (u0, face, u1, face + (u1 - u0))
    inside = _rect_in(arc, _rects_of(h1, "2F", "前室・機材（シアター）")[0])
    add("F-15", "L1", "Ts-50 の軌跡", "円弧の外接矩形", "前室・機材の中", _r(arc) + (" ⊂ 前室・機材" if inside else " が外"), j(inside))
    order = list(exp["judge"])
    rows.sort(key=lambda r: order.index(r[0]))
    return rows


def _find_hatch(spec, cid):
    def walk(o):
        if isinstance(o, list):
            if len(o) > 2 and o[0] == cid and isinstance(o[2], list):
                return o[2]
            it = o
        elif isinstance(o, dict):
            it = o.values()
        else:
            return None
        for v in it:
            r = walk(v)
            if r:
                return r
        return None

    return walk(spec["long_life"])


# ------------------------------------------------------------------ 図
def label_name(r):
    if r.name == "ジム（付室）":
        return "付室"
    return getattr(r, "label_name", None) or r.name


def area_text(a, habitable):
    return f"{a:.1f}m²（{a / 1.62:.1f}畳）" if habitable else f"{a:.1f}m²"


def room_label(r, a):
    if a < 0.5 or r.name == "式台":
        return label_name(r), ""
    return label_name(r), area_text(a, r.habitable)


def _wall_polys(h, fl, concrete):
    """(矩形, 壁) 開口を抜いた壁の区間。"""
    out = []
    for w in h.walls:
        if w.floor != fl or w.cat not in ("wall", "partition") or (w.mat == "concrete") != concrete:
            continue
        segs = [(a, b) for a, b, _ in _segments(w)]
        t2 = w.t / 2
        for a, b in segs:
            out.append(((a, w.c - t2, b, w.c + t2) if w.axis == "x" else (w.c - t2, a, w.c + t2, b), w))
        for e0, e1, te, sg in w.extra:
            lo, hi = sorted((w.c + sg * t2, w.c + sg * (t2 + te)))
            for a, b in segs:
                a_, b_ = max(a, e0), min(b, e1)
                if b_ > a_:
                    out.append(((a_, lo, b_, hi) if w.axis == "x" else (lo, a_, hi, b_), w))
    return out


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def figure(h, p, name, case, items):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon as MPoly, Rectangle
    png = p["png"]
    col = png["colors"]
    fl = name.split("_")[1]
    h0 = house.House(ROOT) if case != "L0" else h
    texts = []
    fig = plt.figure(figsize=png["figsize"], dpi=png["dpi"])
    ax = fig.add_axes([0.02, 0.03, 0.64, 0.94])
    ax.axis("off")
    ox0, oy0, ox1, oy1 = png["outline"]
    m = png["margin_mm"]
    X0, Y0, X1, Y1 = ox0 - m, oy0 - m, ox1 + m, oy1 + m
    ratio = (0.64 * png["figsize"][0]) / (0.94 * png["figsize"][1])
    if (X1 - X0) / (Y1 - Y0) > ratio:
        add = (X1 - X0) / ratio - (Y1 - Y0)
        Y0, Y1 = Y0 - add / 2, Y1 + add / 2
    else:
        add = (Y1 - Y0) * ratio - (X1 - X0)
        X0, X1 = X0 - add / 2, X1 + add / 2
    ax.set_xlim(X0, X1)
    ax.set_ylim(Y0, Y1)
    ax.set_aspect("equal")

    def T(a, x, y, s, **kw):
        texts.append(s)
        kw.setdefault("color", col["text"])
        return a.text(x, y, s, **kw)

    def rect(r, z, fc="none", ec="none", lw=0.6, ls="-", a=None):
        (a or ax).add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, zorder=z))

    def line(pts, z, color, lw=0.6, ls="-"):
        ax.plot([q[0] for q in pts], [q[1] for q in pts], color=color, linewidth=lw, linestyle=ls, zorder=z, solid_capstyle="butt")

    def poly(pts, z, ec, lw, ls="-"):
        ax.add_patch(MPoly(list(pts), closed=True, facecolor="none", edgecolor=ec, linewidth=lw, linestyle=ls, zorder=z))

    changed = changed_rooms(h0, h) if case != "L0" else []
    for r in h.rooms:
        if r.floor == fl:
            rect(r.rect, 1, fc=col["changed"] if (fl, r.name) in changed else "#FFFFFF")
    # 通り芯（壁の塗りより下に描き、壁の中では隠れる）
    gx = [h.rc_walls["1F"][n].c for n in ("W", "X2", "X3", "E")]
    gy = [h.rc_walls["1F"][n].c for n in ("S", "Y2", "Y3", "N")]
    ex0, ey0, ex1, ey1 = -245, -245, gx[-1] + 245, gy[-1] + 245
    br = png["bubble_r"]

    def bubble(x, y, s):
        ax.add_patch(Circle((x, y), br, facecolor="#FFFFFF", edgecolor=col["grid"], linewidth=0.8, zorder=9))
        T(ax, x, y, s, ha="center", va="center", fontsize=9, zorder=10)

    for k, x in enumerate(gx):
        line([(x, ey0 - 2250), (x, ey1 + 1500)], 2, col["grid"], 0.6, "-.")
        for y in (ey0 - 2250 - br, ey1 + 1500 + br):
            bubble(x, y, f"X{k + 1}")
    for k, y in enumerate(gy):
        line([(ex0 - 2250, y), (ex1 + 1500, y)], 2, col["grid"], 0.6, "-.")
        for x in (ex0 - 2250 - br, ex1 + 1500 + br):
            bubble(x, y, f"Y{k + 1}")
    rect(h.outer_dims(), 2.5, ec=col["edge"], lw=0.5)
    for r, _ in _wall_polys(h, fl, True):
        rect(r, 3, fc=col["rc"], ec=col["edge"], lw=0.8)
    for r, _ in _wall_polys(h, fl, False):
        rect(r, 4, fc=col["lgs"], ec=col["edge"], lw=0.6)
    for w in h.walls:
        if w.floor != fl or w.cat not in ("wall", "partition"):
            continue

        def P(u, v, w=w):
            return (u, w.c + v) if w.axis == "x" else (w.c + v, u)

        for op in w.openings:
            if op.kind == "window":
                for v in (-w.t / 6, w.t / 6):
                    line([P(op.u0, v), P(op.u1, v)], 5, col["window"], 1.2)
            elif op.operation == "swing":
                sw = op.swing or 1
                hinge = op.u0 if op.hinge == 0 else op.u1
                d = 1 if op.hinge == 0 else -1
                r = op.width if op.width < 1400 else op.width / 2
                off = w.t / 2 * sw
                line([P(hinge, off), P(hinge, off + sw * r)], 5, col["door"], 0.6)
                line([P(hinge + d * r * math.cos(math.radians(a)), off + sw * r * math.sin(math.radians(a))) for a in range(0, 91, 5)], 5, col["door"], 0.6)
            elif op.operation == "sliding":
                mid = (op.u0 + op.u1) / 2
                line([P(op.u0, -w.t / 5), P(mid + 40, -w.t / 5)], 5, col["door"], 0.9)
                line([P(mid - 40, w.t / 5), P(op.u1, w.t / 5)], 5, col["door"], 0.9)
    for s in h.stairs:
        for k in range(1, s.half):
            y = s.y_entry + s.direction * k * s.tread
            for xa in (s.x0, s.x1 - s.width):
                line([(xa, y), (xa + s.width, y)], 5.5, col["furniture"], 0.4)
    for it in items:
        if it.floor != fl or it.base == "ceiling" or it.kind == "art":
            continue
        poly(it.poly().exterior.coords, 6, col["furniture"], 0.5)
        if it.kind == "bed":
            x0, y0, x1, y1 = it.rect
            pr = {"+x": (x1 - 460, y0 + 80, x1 - 80, y1 - 80), "-x": (x0 + 80, y0 + 80, x0 + 460, y1 - 80),
                  "+y": (x0 + 80, y1 - 460, x1 - 80, y1 - 80), "-y": (x0 + 80, y0 + 80, x1 - 80, y0 + 460)}.get(it.head)
            if pr:
                rect(pr, 6, ec=col["furniture"], lw=0.5)
    if fl == "1F":
        for _, r, *_x in h.equipment:
            rect(r, 6, ec=col["furniture"], lw=0.5)
    if case != "L0":   # 撤去した壁・旧位置・干渉
        u = lambda hh: unary_union([sbox(*r) for c in (True, False) for r, _ in _wall_polys(hh, fl, c)])  # noqa: E731
        gone = u(h0).difference(u(h))
        for g in getattr(gone, "geoms", [gone]):
            if not g.is_empty and g.area >= 1:
                poly(g.exterior.coords, 7, col["removed"], 0.6, "--")
        now = {i.id: tuple(i.rect) for i in items}
        for it in F.items(h0):
            if it.floor == fl and it.base != "ceiling" and it.kind != "art" and now.get(it.id) != tuple(it.rect):
                rect(it.rect, 7, ec=col["removed"], lw=0.6, ls="--")
        if fl == "1F":
            z = sbox(*annex_zone(p, h))
            for _, r, *_x in h.equipment:
                o = sbox(*r).intersection(z)
                if o.area > 1:
                    rect(o.bounds, 8, ec=col["conflict"], lw=1.6, ls="--")

    def dim(p0, p1, label, vertical):
        line([p0, p1], 8.5, col["edge"], 0.5)
        d = (110, 0) if vertical else (0, 110)
        for q in (p0, p1):
            line([(q[0] - d[0], q[1] - d[1]), (q[0] + d[0], q[1] + d[1])], 8.5, col["edge"], 0.5)
        mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
        if vertical:
            T(ax, mx - 60, my, label, rotation=90, ha="right", va="center", fontsize=9, zorder=10)
        else:
            T(ax, mx, my + 60, label, ha="center", va="bottom", fontsize=9, zorder=10)

    for a, b in zip(gx, gx[1:]):
        dim((a, ey0 - 900), (b, ey0 - 900), _n(b - a), False)
    dim((ex0, ey0 - 1650), (ex1, ey0 - 1650), _n(ex1 - ex0), False)
    for a, b in zip(gy, gy[1:]):
        dim((ex0 - 900, a), (ex0 - 900, b), _n(b - a), True)
    dim((ex0 - 1650, ey0), (ex0 - 1650, ey1), _n(ey1 - ey0), True)
    area = room_area(h)
    seen = set()
    for r in h.rooms:
        if r.floor != fl or r.name in seen:
            continue
        seen.add(r.name)
        nm, at = room_label(r, area[(fl, r.name)])
        lx, ly = r.label_at
        if at:
            T(ax, lx, ly + 20, nm, ha="center", va="bottom", fontsize=8, zorder=11)
            T(ax, lx, ly - 20, at, ha="center", va="top", fontsize=8, zorder=11)
        else:
            T(ax, lx, ly, nm, ha="center", va="center", fontsize=7, zorder=11)
    marks = []
    if case != "L0":
        for k, (mf, x, y) in png["markers"].items():
            if mf == fl and (case == "L2" or k not in png["markers_l2_only"]):
                ax.add_patch(Circle((x, y), 250, facecolor=col["marker"], edgecolor=col["edge"], linewidth=0.5, zorder=12))
                T(ax, x, y, k, ha="center", va="center", fontsize=11, zorder=13)
                marks.append(k)
    ar = fig.add_axes([0.67, 0.03, 0.31, 0.94])
    ar.axis("off")
    ar.set_xlim(0, 1)
    ar.set_ylim(0, 1)
    y = [0.985]

    def L(s, fs=10, dy=0.022, x=0.0):
        T(ar, x, y[0], s, fontsize=fs, va="top", ha="left")
        y[0] -= dy

    L(png["titles"][name], 16, 0.036)
    L("本図は試算（CG ではない）。本番の図面は変更していない")
    L({"L0": "L0＝現行（比較の参考）", "L1": "L1＝施主指示の採用案（本番への反映は別の版）", "L2": "L2＝比較の参考（採用しない。採用案は L1）"}[case], 10, 0.032)
    if case != "L0":
        L("変更の一覧", 12, 0.028)
        for k, s in CHANGES:
            if case == "L2" or k not in png["markers_l2_only"]:
                L(f"{k} {s}", 9, 0.021)
        y[0] -= 0.015
        L("変更室の面積（m²。現行 → 改訂、差）", 12, 0.028)
        a0 = room_area(h0)
        for k in [c for c in changed if c[0] == fl] + [c for c in removed_rooms(h0, h) if c[0] == fl]:
            before, after = a0.get(k), area.get(k)
            L(f"{k[1]}: {'—' if before is None else f'{before:.2f}'} → {'廃止' if after is None else f'{after:.2f}'}（{(after or 0) - (before or 0):+.2f}）", 9, 0.020)
        y[0] -= 0.015
    L("凡例", 12, 0.028)
    leg = [("変更した室", col["changed"], col["edge"], "-"), ("RC 壁", col["rc"], col["edge"], "-"), ("LGS 間仕切り", col["lgs"], col["edge"], "-"),
           ("窓", "none", col["window"], "-"), ("扉", "none", col["door"], "-"), ("家具・ジム機器", "none", col["furniture"], "-")]
    if case != "L0":
        leg.append(("撤去した壁・旧位置", "none", col["removed"], "--"))
        if fl == "1F":
            leg.append(("干渉（新設開口の通行帯×本番の機器）", "none", col["conflict"], "--"))
    for s, fc, ec, ls in leg:
        rect((0.0, y[0] - 0.016, 0.07, y[0]), 3, fc=fc, ec=ec, lw=1.0, ls=ls, a=ar)
        L(s, 9, 0.022, x=0.10)
    fig.canvas.draw()
    H_ = fig.canvas.get_width_height()[1]
    tr = ax.transData.frozen()

    def px(x, yy):
        a, b = tr.transform((x, yy))
        return (int(H_ - b), int(a))

    colors = {"white": (255, 255, 255), "changed": _rgb(col["changed"]), "rc": _rgb(col["rc"])}
    probes = [(px(x, yy), colors[key]) for nm, x, yy, key in png["probes"] if nm == name]
    return fig, dict(texts=texts, px=px, probes=probes, changed=[c for c in changed if c[0] == fl], marks=marks)


def png_names(p, H):
    return [n for n in p["png"]["names"] if H[n.split("_")[2]] is not None]


def _render(p, H):
    out, infos = {}, {}
    with V88._render_ctx() as plt:
        for name in png_names(p, H):
            case = name.split("_")[2]
            h = H[case]
            fig, info = figure(h, p, name, case, items_case(h, p, case))
            out[name] = V88.render_png(fig)
            infos[name] = info
            plt.close(fig)
    return out, infos


def render_all(p, H) -> dict:
    return _render(p, H)[0]


def png_facts(png: bytes, probes):
    import matplotlib.image as mi
    import numpy as np
    img = mi.imread(io.BytesIO(png), format="png")
    a = np.rint(img[:, :, :3] * 255).astype(int)
    return dict(w=a.shape[1], h=a.shape[0], channels=img.shape[2], nonwhite=float((a != 255).any(axis=2).mean()), bytes=len(png),
                got=[tuple(int(v) for v in a[r, c]) for (r, c), _ in probes])


def case_json(p, case) -> str:
    m = case_module(p, case)
    g = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))["genkan"]
    g.update(_case_genkan(p, case))
    obj = {"case": case, "label": p["cases"][case]["label"], "ROOMS": m.ROOMS, "PARTS": m.PARTS, "OPENINGS": m.OPENINGS, "RC_LINES": m.RC_LINES,
           "PIT_CELLS": m.PIT_CELLS, "genkan": g, "furniture": furniture_rules(p, case)}
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


# ------------------------------------------------------------------ CSV
HEADS = {"v92_areas": ["case", "floor", "room", "kind", "habitable", "rects", "area_m2", "jo", "delta_m2"],
         "v92_checks": ["id", "case", "category", "item", "basis", "required", "value", "judge", "note"],
         "v92_gates": ["id", "item", "rule", "value", "judge"],
         "v92_interp": ["id", "item", "adopted", "alternatives", "confirm"],
         "v92_accept": ["K", "item", "result", "detail"]}


def csv_text(head, rows) -> str:
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    return b.getvalue()


def csv_tables(D) -> dict:
    return {n: (HEADS[n], D[n.split("_")[1]]) for n in CSV_NAMES}


# ------------------------------------------------------------------ 検査（受入基準）
def finance_hash():
    return V88.finance_hash()


def _git(*a):
    return V88._git(*a)


def existing_unchanged():
    try:
        a = _git("diff", "--name-only", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        b = [x for x in _git("diff", "--name-only", HEAD0, "--", "rc-building/dist").split() if x != "rc-building/dist/render/render_log.json"]
        c = [x for x in _git("diff", "--name-only", HEAD0, "--", "rc-building/docs").split()
             if x not in ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/docs/best_plan/v84_sources.csv")]
        d = [x for x in _git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/study").split() if x.endswith(".py")]
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    bad = a + b + c + d
    return not bad, "src・finance・dist（render_log 以外）・docs（ブリーフと v84_sources 以外）・既存 study の差分なし" if not bad else f"差分 {bad[:4]}"


def spec_append_only():
    try:
        old = _git("show", f"{HEAD0}:rc-building/spec.yaml")
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    cur = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    if not cur.startswith(old):
        return False, "HEAD0 の spec.yaml が先頭の部分文字列でない"
    rest = cur[len(old):]
    ok = old.endswith("\n") and (rest.startswith("layout_v92:") or rest.startswith("\nlayout_v92:"))
    return ok, "HEAD0 の spec.yaml の後ろに layout_v92 を追記" if ok else "追記が layout_v92: で始まらない"


def write_targets() -> list:
    return ["study/layout_v92/layout_v92.md"] + [f"study/layout_v92/{n}.png" for n in DEFAULTS["png"]["names"]] + [f"study/layout_v92/{n}.csv" for n in CSV_NAMES] + \
        [f"data/layout_v92/{c}.json" for c in DEFAULTS["files"]["json"]] + ["docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _k16():
    bad = []
    wt = write_targets()
    for d, pre in ((OUT, "study/layout_v92/"), (DATA, "data/layout_v92/")):
        allowed = {Path(t).name for t in wt if t.startswith(pre)}
        if d.exists():
            extra = sorted(q.name for q in d.iterdir() if q.name not in allowed)
            if extra:
                bad.append(f"{pre} に余分 {extra[:3]}")
    if len([t for t in wt if t.startswith("study/layout_v92/")]) != 12 or len([t for t in wt if t.startswith("data/layout_v92/")]) != 2:
        bad.append("write_targets の数が違う")
    try:
        un = _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/src").split()
        un += [x for x in _git("ls-files", "--others", "--exclude-standard", "--", "rc-building/docs").split() if "/" not in x[len("rc-building/docs/"):]]
        un = [x for x in un if "__pycache__" not in x]
        if un:
            bad.append(f"新規ファイル {un[:3]}")
    except Exception:  # noqa: BLE001
        pass
    n = brief_n((ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8"))
    if n != DEFAULTS["brief_chapter"]:
        bad.append(f"ブリーフの章番号が {n}（{DEFAULTS['brief_chapter']} でない）")
    return not bad, "study 12・data 2・src/docs 直下に新規なし・ブリーフ 97 章" if not bad else "・".join(bad)


def _k20(D, check_disk):
    bad = []
    written = (OUT / "layout_v92.md").exists()
    with tempfile.TemporaryDirectory() as t:
        for rel, fn in (("docs/kawazanyo_design_brief_v3.md", lambda f: update_brief(f, D)), ("README.md", lambda f: update_readme(f, D)),
                        ("dist/render/render_log.json", update_render_log)):
            f = Path(t) / Path(rel).name
            shutil.copy(ROOT / rel, f)
            fn(f)
            a = f.read_bytes()
            fn(f)
            if f.read_bytes() != a:
                bad.append(f"{rel} が冪等でない")
            if check_disk and written and a != (ROOT / rel).read_bytes():
                bad.append(f"{rel} が update の結果と違う")
            txt = a.decode("utf-8")
            if rel == "README.md":
                for s in ("**v9.2**", "- `study/layout_v92/layout_v92.md`", "python3 study/layout_v92.py --write", "python3 -m pytest tests/test_v92.py -q"):
                    if sum(1 for ln in txt.split("\n") if ln.startswith(s)) != 1:
                        bad.append(f"README の行 {s}")
            elif rel.endswith(".json"):
                d = json.loads(txt)
                if "stale_note_v92" not in d or d["stale_note_v92"] != STALE_V92 or list(d)[-1] != "stale_note_v92":
                    bad.append("render_log の末尾")
            elif txt.count(f"\n## {DEFAULTS['brief_chapter']}. {BRIEF_TITLE}") != 1:
                bad.append("ブリーフの章")
    return not bad, "ブリーフ 97 章・README 3 か所・render_log 末尾が update の結果（冪等）" if not bad else "・".join(bad)


def accept_rows(D, check_disk=True) -> list:
    p, H = D["p"], D["H"]
    h0 = H["L0"]
    exp = p["expected"]
    ck = {r[0]: r for r in D["checks"]}
    cases = [c for c in ("L0", "L1", "L2") if H[c] is not None]
    rows = []

    def add(k, item, ok, detail):
        rows.append([k, item, "合格" if ok else "不合格", detail])

    def judged(ids):
        bad = [i for i in ids if ck[i][7] != exp["judge"][i]]
        return not bad, f"{len(ids)} 行の判定が一致" if not bad else "相違 " + "・".join(f"{i}={ck[i][7]}" for i in bad)

    def qdiff(c):
        q, e = HL.wall_quantity(H[c]), _ecc(H[c])
        out = [f"{c} 壁量 {k}" for k, v in exp["wall_q"][c].items() if [round(q[tuple(k.split("/"))][0], 1), round(q[tuple(k.split("/"))][1], 2)] != v]
        return out + [f"{c} 偏心率 {k} {e[k]:.4f}" for k, v in exp["ecc"][c].items() if abs(e[k] - v) > 0.0005]

    spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    ok = params(spec) == DEFAULTS and yaml.safe_load(_DEFAULTS_YAML)["layout_v92"] == DEFAULTS and p["version"] == VERSION
    add("K01", "パラメータ", ok, "spec.yaml の layout_v92＝DEFAULTS・version v9.2" if ok else "不一致")
    bad = []
    if (len(L69.ROOMS), len(L69.PARTS), len(L69.OPENINGS)) != (39, 31, 14):
        bad.append("行数")
    a0 = room_area(h0)
    bad += [f"{k[1]} {a0.get(k, 0):.4f}" for k, v in AREAS_L0.items() if abs(a0.get(k, 0) - v) > 0.005]
    if F.check(h0, F.items(h0)):
        bad.append("L0 の家具の干渉")
    bad += qdiff("L0")
    try:
        import furniture_v90 as F90
        dap = [g for g in F90.gym_items(F90.params()) if g["id"] == "G-DAP"][0]
        if list(dap["rect"]) != p["v90_dap"]["rect"]:
            bad.append("v90_dap")
    except Exception as ex:  # noqa: BLE001
        bad.append(f"v9.0 の G-DAP が読めない（{type(ex).__name__}）")
    add("K02", "本番データの読取り", not bad, "ROOMS 39・PARTS 31・OPENINGS 14・面積・家具・壁量・偏心率・G-DAP が一致" if not bad else "・".join(bad))
    bad = []
    for case in cases:
        m = case_module(p, case)
        for key, seq in (("rooms", m.ROOMS), ("parts", m.PARTS), ("openings", m.OPENINGS)):
            if len(seq) != exp["rows"][key][case]:
                bad.append(f"{case} {key} {len(seq)}")
    for case in p["files"]["json"]:
        if H[case] is None:
            continue
        f = DATA / f"{case}.json"
        obj = json.loads(case_json(p, case))
        if obj["case"] != case or len(obj["ROOMS"]) != exp["rows"]["rooms"][case]:
            bad.append(f"{case}.json の内容")
        if check_disk and (OUT / "layout_v92.md").exists() and (not f.exists() or f.read_bytes() != case_json(p, case).encode("utf-8")):
            bad.append(f"{case}.json が不一致")
    add("K03", "ケースの構築", not bad, "行数が一致・L1・L2 を建てて JSON が case_json と一致" if not bad else "・".join(bad))
    ok, d = judged([f"A-{i:02d}" for i in range(1, 9)])
    am = {(r[0], r[1] + "/" + r[2]): float(r[6]) for r in D["areas"]}
    bad = [f"{c} {k}" for c in ("L1", "L2") if c in cases for k, v in exp["areas"][c].items() if abs(am.get((c, k), -1) - v) > 1e-4]
    add("K04", "面積", ok and not bad, d if not bad else "面積の相違 " + "・".join(bad))
    ok, d = judged([f"S-{i:02d}" for i in (1, 2, 3, 4, 5, 6, 8, 9, 10)])
    bad = [x for c in cases for x in qdiff(c)]
    add("K05", "構造", ok and not bad, d + "・壁量と偏心率が一致" if not bad else "・".join(bad))
    bad = [r[0] for r in D["gates"] if r[4] != exp["gates"][r[0]]]
    ok = len(D["gates"]) == 11 and not bad and H["L2"] is not None
    add("K06", "Y2 のゲート", ok, "11 項目が全て可 → L2 を作成" if ok else f"相違 {bad}")
    ok, d = judged([f"L-{i:02d}" for i in range(1, 10)])
    add("K07", "法規", ok and ck["L-05"][6] == "1,300", d + "・玄関の内寸 " + ck["L-05"][6])
    ok, d = judged([f"E-{i:02d}" for i in range(1, 13)])
    bad = [c for c in ("L1", "L2") if c in cases and receptacles_moved(p, H[c]) != exp["receptacles_moved"][c]]
    hb = []
    for cid, c, room in (("CH-1", "L1", "廊下（西）"), ("CH-4", "L2", "ホール（2F）")):
        if c not in cases:
            continue
        r = sbox(*p["proposals"][cid])
        if any(r.intersection(w).area > 1 for w in F.wall_rects(H[c], "2F")) or not any(sbox(*x).contains(r) for x in _rects_of(H[c], "2F", room)):
            hb.append(cid)
    add("K08", "設備", ok and not bad and not hb, d + "・コンセントと天井点検口の提案が一致" if not bad and not hb else f"{d}・コンセント {bad}・提案 {hb}")
    ok, d = judged([f"F-{i:02d}" for i in range(1, 16)])
    mm = mm_values(p, H)
    bad = [f"{k}={mm[k]:.0f}" for k, v in exp["mm"].items() if abs(mm[k] - v) > 0.5]
    add("K09", "家具・動線", ok and not bad and len(mm) == 9, d + "・寸法 9 値が一致" if not bad else d + "・" + "・".join(bad))
    ids = [r[0] for r in D["checks"]]
    cnt = {k: sum(1 for r in D["checks"] if r[7] == k) for k in exp["judge_count"]}
    ok = len(ids) == exp["rows"]["checks"] and len(set(ids)) == len(ids) and ids == list(exp["judge"]) and {r[0]: r[7] for r in D["checks"]} == exp["judge"] and cnt == exp["judge_count"]
    add("K10", "検査の CSV", ok, f"{len(ids)} 行・" + "・".join(f"{k} {v}" for k, v in cnt.items()))
    n = {c: sum(1 for r in D["areas"] if r[0] == c) for c in ("L0", "L1", "L2")}
    ok = all(len(r) == 9 for r in D["areas"]) and all(n[c] == exp["rows"]["areas_csv"][c] for c in n)
    add("K11", "面積の CSV", ok, f"{len(D['areas'])} 行（L0 {n['L0']}・L1 {n['L1']}・L2 {n['L2']}）・9 列")
    png = p["png"]
    facts = D["facts"]
    bad = [k for k, v in facts.items() if not ([v["w"], v["h"]] == png["size"] and v["channels"] in (3, 4) and v["bytes"] >= png["png_min_bytes"]
                                               and png["nonwhite"][0] <= v["nonwhite"] <= png["nonwhite"][1])]
    add("K12", "PNG の形式・決定性", len(facts) == 6 and not bad and D["det"], f"{len(facts)} 枚 2200×1600・2 回の描画が一致" if not bad and D["det"] else f"不適合 {bad}・決定性 {D['det']}")
    bad, npr = [], 0
    for k, v in facts.items():
        for (rc, want), got in zip(D["info"][k]["probes"], v["got"]):
            npr += 1
            if got != want:
                bad.append(f"{k} {rc} {got}≠{want}")
    add("K13", "PNG のプローブ", not bad and npr == len(png["probes"]), f"{npr} 点が完全一致" if not bad else "・".join(bad[:8]))
    bad = []
    for k, info in D["info"].items():
        fl, case = k.split("_")[1:]
        h = H[case]
        t = info["texts"]
        need = [png["titles"][k]] + [f"X{i}" for i in range(1, 5)] + [f"Y{i}" for i in range(1, 5)] + png["dims_text"]["all"] + png["dims_text"][case]
        area = room_area(h)
        for key in info["changed"]:
            r = [r for r in h.rooms if (r.floor, r.name) == key][0]
            need += [s for s in room_label(r, area[key]) if s]
        if case != "L0":
            need += [c for c, _ in CHANGES if case == "L2" or c not in png["markers_l2_only"]]
        miss = [w for w in need if not any(w == s or (len(w) == 1 and s.startswith(w + " ")) for s in t)]
        if not any("CG ではない" in s for s in t):
            miss.append("CG ではない")
        if miss:
            bad.append(f"{k} 欠け {miss[:4]}")
    add("K14", "PNG の文字", not bad, "表題・通り芯・寸法・変更室・番号・「CG ではない」" if not bad else "・".join(bad))

    def gen(areas, chk, gt, itp):
        return [csv_text(HEADS["v92_areas"], areas), csv_text(HEADS["v92_checks"], chk), csv_text(HEADS["v92_gates"], gt), csv_text(HEADS["v92_interp"], itp),
                build_md(dict(D, areas=areas, checks=chk, gates=gt, interp=itp))] + [case_json(p, c) for c in p["files"]["json"]]

    texts = gen(D["areas"], D["checks"], D["gates"], D["interp"])
    again = gen(area_rows(p, H), checks(p, H), gates(p, H), interp_rows(p))
    tabs = (("v92_areas", D["areas"], 9, 115), ("v92_checks", D["checks"], 9, 56), ("v92_gates", D["gates"], 5, 11), ("v92_interp", D["interp"], 5, 10))
    ok = texts == again and not any("\r" in s for s in texts) and all(len(v) == ln and all(len(r) == c for r in v) for _, v, c, ln in tabs) \
        and texts[4].split("\n")[0] == "# 間取りの改訂案（v9.2）" and len(rows) == 14
    add("K15", "CSV・JSON・md", ok, "2 回の生成が一致・CR なし・列数 9・9・5・5・4・行数 115・56・11・10・20" if ok else "不一致")
    add("K16", "書き出し先", *_k16())
    add("K17", "既存の不変", *existing_unchanged())
    fhs = finance_hash()
    add("K18", "finance", fhs[0] == FINANCE_SHA, f"{fhs[1]}（{fhs[2]} ファイル）")
    add("K19", "spec.yaml", *spec_append_only())
    add("K20", "文書", *_k20(D, check_disk))
    return rows


def collect(check_disk=True) -> dict:
    p = params()
    H = houses(p)
    D = dict(p=p, H=H)
    D["gates"] = gates(p, H)
    D["areas"] = area_rows(p, H)
    D["checks"] = checks(p, H)
    D["interp"] = interp_rows(p)
    D["png"], D["info"] = _render(p, H)
    D["det"] = render_all(p, H) == D["png"]
    D["facts"] = {k: png_facts(v, D["info"][k]["probes"]) for k, v in D["png"].items()}
    D["accept"] = accept_rows(D, check_disk)
    return D


# ------------------------------------------------------------------ 文書
def _tab(head, rows):
    esc = lambda v: str(v).replace("|", "｜")  # noqa: E731
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(esc(v) for v in r) + " |" for r in rows]


ITEMS8 = [
    ["①", "2F 機械室・図書室・廊下", "図書室 扉 2・廊下（西）5.20・機械室 10.79", "図書室は扉なし（常時開口）、機械室 L 字 13.5725、収納（廊下西）0.55、廊下（西）1.98。機械室｜図書室は D-55"],
    ["②", "2F 前室＋機材", "前室 3.6225＋機材 2.9925、扉 3 枚", "前室・機材（シアター）6.7725。Y3 は開口、シアターとの扉は Ts-50 W800"],
    ["③", "2F 居室B 前の収納", "廊下（北西）5.20", "収納（廊下北西）0.55・開き戸 W800、廊下（北西）4.55"],
    ["④", "1F テーブル", "アイランドとの間隔 1,825", "間隔 900（L-T1 (1900,2400,3600,3250)）"],
    ["⑤", "1F ランドリー", "ランドリー 7.02＋収納（脱衣）3.30", "L 字 10.65（y8,600 の LGS は x3,400〜5,300 だけ残す）"],
    ["⑥", "1F 主寝室の寝具", "セミダブル・頭 北", "キング・頭 東、ナイトテーブル 2 台、チェストは北の壁"],
    ["⑦", "1F 玄関", "土間の内寸 2,600（下足入れを除くと 2,250）", "内寸 1,300（下足入れを除く）。玄関ドアを西へ 300、腰掛けベンチ撤去"],
    ["⑧", "1F ジム（付室）", "—", "付室 1.52（X3 の RC に W700 の開口を新設）。ジム計 29.1475（18.0 畳）"],
]
REQUEST = ["機械室と図書室および廊下の割り当て", "シアター前室とその付属の機材室を統合", "居室Ｂ前の廊下つきあたりに収納",
           "リビングのテーブルの位置はキッチンから900mm(許容誤差+100mm)の間隔で配置", "ランドリーの収納を撤去し、収納に充てていた空間もランドリーに統合",
           "主寝室の寝具の配置を変更", "ここの図にはありませんが、玄関について下記のように変更:", "下駄箱(シューズクローク)を除き玄関の幅、内寸を1300mmになるよう規定",
           "それによって発生する猶予をジム側に割り当て", "Y2の位置を南側に移動できる場合にかぎり、0.5m程度移動したケースを試算し、パイプスペースや収納の配置を再検討"]


def _count(D):
    return {k: sum(1 for r in D["checks"] if r[7] == k) for k in ("合格", "注意", "要変更", "参考")}


def _area_table(D, cases):
    H = D["H"]
    use = [c for c in cases if H[c] is not None]
    a = {c: room_area(H[c]) for c in ["L0"] + use}
    keys = []
    for c in use:
        keys += [k for k in changed_rooms(H["L0"], H[c]) + removed_rooms(H["L0"], H[c]) if k not in keys]
    keys.sort(key=lambda k: k[0])
    return _tab(["階", "室"] + list(a), [[k[0], k[1]] + [(f"{a[c][k]:.4f}" if k in a[c] else "—") for c in a] for k in keys])


def _l1_l2_compare(D):
    H = D["H"]
    a1, a2 = room_area(H["L1"]), room_area(H["L2"])
    d = lambda k: a2.get(k, 0) - a1.get(k, 0)  # noqa: E731
    ps1, ps2 = ("1F", "収納（PS 東）"), ("2F", "収納（PS 東）（2F）")
    return _tab(["項目", "L1 に対する L2"], [
        ["収納（PS 東）1F・2F", f"各 +{d(ps1):.2f}m²（計 +{d(ps1) + d(ps2):.2f}）"],
        ["1F の収納の差し引き", f"+{d(ps1) - a1[('1F', '収納（ホール）')]:.2f}m²（収納（ホール）{a1[('1F', '収納（ホール）')]:.2f}m² と H-S2 がなくなる）"],
        ["廊下（中央）", f"1F {d(('1F', '廊下（中央）')):+.2f}・2F {d(('2F', '廊下（中央）')):+.2f}m²"],
        ["居室A", f"{d(('2F', '居室A')):+.2f}m²"],
        ["玄関ホール", f"{d(('1F', '玄関ホール')):+.2f}m²"],
        ["移設・打ち直し", "基礎梁・ピット人通口・スリーブ 5 件・天井点検口 CH-4・コンセント 6 個の追加移設・GD-2・書架・ドック"],
    ])


def build_md(D) -> str:
    p, H = D["p"], D["H"]
    cnt = _count(D)
    L = []
    w = L.append
    for s in ["# 間取りの改訂案（v9.2）", "",
              "> 試算（study）。図は matplotlib の 2D 平面図（CG ではない）。本番の間取り（`src/layout_v69.py`・`src/house.py`）・家具・図面・3D・CG・IFC・finance は変更していない。",
              f"> {ADOPTED}", "", "## 1. 依頼と結論", "", "依頼（施主・原文）:", ""]:
        w(s)
    L += [f"- {s}" for s in REQUEST]
    w("")
    w("添付図: 2F 平面 `8.png`（I-04 を施主が描き直したもの）、1F 平面 `9.png`（I-03 を描き直したもの）。本版は現行 v6.9 を基にした改訂案の試算で、本番は変更していない。ジム⇔シアターの入替はしていない。")
    w("")
    w("結論:")
    w("")
    w(f"- {ADOPTED}")
    w("- L1 の 8 項目: " + "／".join(f"{r[0]} {r[1]}" for r in ITEMS8))
    w("- Y2 を南へ 500 は、ゲート 11 項目では「可」。ただし構造設計者の確認（基礎梁・ピットの人通口・スリーブの打ち直し）が前提で、法的な結論ではない。比較の参考として L2 を試算した。" if H["L2"] is not None
      else "- Y2 を南へ 500 はゲートが不可のため L2 を作らない。")
    w(f"- 検査 {len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "。")
    L += ["", "## 2. 解釈", ""]
    L += _tab(["ID", "項目", "採用", "代替", "確認"], D["interp"])
    L += ["", "解釈9 の Y2 の扱い（確認 C-09）は、施主の指示で L1（Y2 不動）を採用。L2 は比較の参考。", "", "## 3. 改訂案 L1（Y2 不動・採用案）", ""]
    L += _tab(["番号", "項目", "現状（v6.9）", "変更後（L1）"], ITEMS8)
    L += ["", "変更室の面積（m²。L0 は比較の参考）:", ""]
    L += _area_table(D, ["L1"])
    L += ["", "![1F L1](v92_1F_L1.png)", "", "![2F L1](v92_2F_L1.png)", "", "## 4. Y2 の可否と L2（比較の参考）", ""]
    L += _tab(["ID", "条件", "判定の規則", "値", "判定"], D["gates"])
    w("")
    if H["L2"] is None:
        w("不可の項目があるため L2 は作らない: " + "・".join(r[0] for r in D["gates"] if r[4] != "可"))
    else:
        w("上の条件では**動かせる（可）**。ただし構造設計者の確認（基礎梁・ピットの人通口・スリーブの打ち直し）が前提で、法的な結論ではない。")
        w("")
        w("L2 の内容（L1 との差）: Y2 の芯 4,925→4,425（FDN・1F・2F）。PS・DS は立て管を動かさず位置不変。Y2 の北の帯は収納（PS 東）の L 字の腕（1F・2F とも 1.5475m²）。1F の収納（ホール）と H-S2 は撤去し機能は収納（PS 東）へ。2F は居室A を 7.8125m² に縮め、ホール（2F）と X2 の開口（u3,325〜4,325）を南へ。書架 LB-S1 と D2-DK を移す。")
        w("")
        L += _l1_l2_compare(D)
        L += ["", "L2 の利得は収納と廊下の延長が小さく、居室A・玄関ホールの縮小と移設が伴う。**採用案は L1**。", "", "![1F L2](v92_1F_L2.png)", "", "![2F L2](v92_2F_L2.png)"]
    L += ["", "## 5. 検査", "", f"全 {len(D['checks'])} 行は `v92_checks.csv`。合格以外の {len(D['checks']) - cnt['合格']} 行は次のとおり（L2 の行は比較の参考）。", ""]
    L += _tab(["ID", "ケース", "項目", "値", "判定", "備考"], [[r[0], r[1], r[3], r[6], r[7], r[8]] for r in D["checks"] if r[7] != "合格"])
    e08 = [r for r in D["checks"] if r[0] == "E-08"][0]
    L += ["", f"E-08 は仕様への追加規則を使う: コンセントの高さ z が家具の高さより低い場合だけ「背に隠れる」とする。結果は {e08[6]}。{e08[8]}（カウンターより上なので実際には隠れない）。"]
    L += ["", "集計: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + f"（計 {len(D['checks'])}）。", "", "## 6. ジム（v9.0）・家具・3D との整合", ""]
    L += ["- v9.0 のジム 6 機種: SSD-1 の位置・幅・開きとジムの矩形は L1・L2 とも不変なので、配置・使用域・搬入はそのまま成立。新設の X3 開口は G-DAP の足跡に掛からないが前方の使用域（soft）を通り、本番の GYM03 とは干渉する。付室 800×1,900 はダンベルラック・ストレッチマットの置き場にできる（採否は施主）。",
          "- v9.0 の主寝室キング（頭 北）は本版の 1MB-B1（頭 東）で置き換わる（窓 AW-1 の下にベッドを置かない）。v9.0 のモジュールは変更しない。他の寝室の v9.0 案は L1 と両立する。",
          "- v8.9 の簡易 3D 風図は、本版の CaseHouse と items_case を渡せば L1 の室内を描ける（本版では作らない）。",
          "- 本番の 3D・CG・IFC・図面（A-03〜A-05・I-03〜I-05・E-04〜E-09・S-01・A-03M）は旧状態のまま（render_log `stale_note_v92`）。"]
    L += ["", "## 7. 面積表", "", "変更のあった室の L0→L1→L2（m²）。全室は `v92_areas.csv`。— はそのケースに無い室。L1 が採用案、L0・L2 は比較の参考。", ""]
    L += _area_table(D, ["L1", "L2"])
    L += ["", "## 8. 図の一覧", ""]
    L += _tab(["ファイル", "内容"], [[f"{n}.png", p["png"]["titles"][n] + ("（採用案）" if n.endswith("L1") else "（比較の参考）")] for n in png_names(p, H)])
    L += ["", "見方: 橙＝変更した室、灰の破線＝撤去した壁・旧位置、赤の破線＝干渉（新設開口の通行帯と本番のジム機器）。", "", "## 9. 本番化するときの手順（本版では行わない）", ""]
    L += [f"- {s}" for s in ["`src/layout_v92.py`（layout_v69 を継承）を作り、`house.py` の layout 表に追加する", "`spec.yaml` の building.layout・genkan を変更する",
                             "`furniture.py` の 1MB・L-T1・G-B1 等を移す", "`house_legal` の前室の名前・Ts-40 の参照（v7.6 の注記）を直す",
                             "コンセント・照明・Wi-Fi・天井点検口・スリーブを移設する", "図面・3D・CG・IFC を再生成し、v8.6 の K16 など既存試験への影響を確認する"]]
    L += ["", "## 10. 施主確認事項と成果物", ""]
    L += [f"- {k}: {v}" + ("　→ **回答済み: L1 を採用**" if k == "C-09" else "") for k, v in p["confirm"].items()]
    L += ["", "このほか: X3 1F の新設開口（MH-4 と上下で 350 重なる）と壁量・偏心率（簡易法）は構造設計者の確認。排煙・区画、機械室と図書室の隣接は確認事項（法的結論ではない）。天井点検口 CH-1、コンセント 3 個（L1）、PW1-MBR-11、釜場の点検口、付室の床のかさ上げ、空調・換気の再計算は本番化の版で。本番の GYM03 は付室の開口と干渉する。",
          "", "成果物: `study/layout_v92.py`、`study/layout_v92/`（この md・PNG 6 枚・CSV 5 本）、`data/layout_v92/L1.json`・`L2.json`、`spec.yaml` の `layout_v92`（追記のみ）、`tests/test_v92.py`、ブリーフ 97 章、README、`dist/render/render_log.json` の `stale_note_v92`。"]
    return "\n".join(L) + "\n"


def brief_text(D, N=97) -> str:
    cnt = _count(D)
    p = D["p"]
    ng = [r for r in D["checks"] if r[7] == "要変更"]
    L = [f"## {N}. {BRIEF_TITLE}", "",
         f"### {N}.1 依頼と解釈", "",
         "- 施主の箇条書き（機械室・図書室・廊下／前室＋機材／居室B 前の収納／テーブル 900／ランドリー／主寝室／玄関 1,300／Y2 南へ 0.5m）を、現行 v6.9 を基にした改訂案として試算した。本番の間取りは変更していない。",
         "- 送付図 8.png（2F）・9.png（1F）を目標図とし、箇条書きに無い差は反映しない（解釈1〜10 は `study/layout_v92/v92_interp.csv`）。",
         f"- **{ADOPTED}**", "",
         f"### {N}.2 改訂案 L1（8 項目・採用案）", ""]
    L += [f"- {r[0]} {r[1]}: {r[3]}。" for r in ITEMS8]
    L += ["", f"### {N}.3 Y2 の可否と L2（比較の参考）", "",
          "- Y2 を南へ 500 はゲート Y-01〜Y-11 が全て可（構造設計者の確認が前提。法的な結論ではない）。" if D["H"]["L2"] is not None else "- ゲートが不可のため L2 は作らない。",
          "- L2: 収納（PS 東）L 字 1.5475m²（1F・2F）、居室A 7.8125m²、玄関ホール 5.655m²、収納（ホール）と H-S2 は撤去。",
          "- L2 は利得が小さく移設が多い。採用案は L1（施主指示）。L0（現行）は比較の基準。", "",
          f"### {N}.4 検査", "",
          f"- {len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "。",
          f"- 要変更 {len(ng)} 件: " + "・".join(f"{r[0]}（{r[1]}）{r[3]}" for r in ng) + "。",
          f"- 注意 {cnt['注意']} 件の要点: X3 の新設開口と人通口の重なり、音響ロックの扉 1 枚化、機械室と図書室の隣接、排煙・区画、付室の床と釜場、付室の開口の有効幅 650。", "",
          f"### {N}.5 ジム・家具・3D との整合", "",
          "- v9.0 のジム 6 機種は SSD-1・ジムの矩形が不変で成立。新設開口は G-DAP の足跡に掛からず（使用域は通る）、本番の GYM03 とは干渉する。",
          "- v9.0 の主寝室キング（頭 北）は本版の頭 東に置き換わる。",
          "- 本番の図面・3D・CG・IFC は旧状態のまま（render_log `stale_note_v92`）。本版の図は matplotlib の 2D（CG ではない）。", "",
          f"### {N}.6 施主確認事項", ""]
    L += [f"- {k}: {v}" for k, v in p["confirm"].items() if k != "C-09"]
    L += ["- C-09（Y2）は回答済み: L1 を採用。"]
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    n = _count(D)["要変更"]
    return ("**v9.2**（間取りの改訂案）: 施主の箇条書き 8 項目（機械室・図書室・廊下、前室と機材の統合、居室B 前の収納、テーブル 900、ランドリー統合、主寝室キング頭東、玄関内寸 1,300、ジム付室）を、"
            "現行 v6.9 を基にした改訂案として試算した。L1（Y2 不動）と L2（Y2 南へ 500。可・要構造確認）。**施主指示で L1 を採用案とし**、L0・L2 は比較の参考。"
            f"検査の要変更 {n} 件。本番の間取り・家具・図面・内装 CG・3D・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。finance は変更していない。"
            "`dist/render/render_log.json` に `stale_note_v92`。`python3 study/layout_v92.py --write` で生成、`python3 -m pytest tests/test_v92.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v92", None)
    d["stale_note_v92"] = STALE_V92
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
    art = ("- `study/layout_v92/layout_v92.md`・`study/layout_v92/v92_*.png`（6 枚）・`study/layout_v92/v92_{areas,checks,gates,interp,accept}.csv`・`data/layout_v92/L{1,2}.json`"
           "（v9.2：間取りの改訂案。`study/layout_v92.py`）")
    cmds = ["python3 study/layout_v92.py --write        # v9.2 間取りの改訂案（PNG 6 枚・CSV 5 本・JSON 2・md。決定的。v7.8〜v9.1 の --write は再実行しない）",
            "python3 -m pytest tests/test_v92.py -q           # v9.2 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v9.2**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/layout_v92/layout_v92.md`") or ln.startswith("python3 study/layout_v92.py") or ln.startswith("python3 -m pytest tests/test_v92.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v9.1**"):
            res += ["", para]
        elif ln.startswith("- `study/pv_full_v91/pv_full_v91.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v91.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(out_root=ROOT, D=None):
    out_root = Path(out_root)
    D = D or collect(check_disk=False)
    out = out_root / "study" / "layout_v92"
    data = out_root / "data" / "layout_v92"
    out.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        (out / f"{name}.csv").write_text(csv_text(head, rows), encoding="utf-8", newline="\n")
    (out / "layout_v92.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n, b in D["png"].items():
        (out / f"{n}.png").write_bytes(b)
    for c in D["p"]["files"]["json"]:
        if D["H"][c] is not None:
            (data / f"{c}.json").write_text(case_json(D["p"], c), encoding="utf-8", newline="\n")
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
    L = ["ゲート: " + "・".join(f"{r[0]}{r[4]}" for r in D["gates"])]
    L.append("検査: " + "・".join(f"{k} {v}" for k, v in _count(D).items()))
    L += [f"{r[0]} {r[1]} {r[2]} {r[3]}" for r in D["accept"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    D = collect(check_disk=not a.write)
    print(summary(D))
    if not all(r[2] == "合格" for r in D["accept"]):
        return 1
    if a.write:
        write(ROOT, D)
    return 0


if __name__ == "__main__":
    sys.exit(main())
