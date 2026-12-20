# v8.9 室内の簡易 3D 風図（本番の間取り v6.9 の室内の確認用。CG ではない）

## 1. 結論と見方

- 施主の依頼「内装をお願いします」への応答。成果物は**室内の簡易 3D 風図**（コーディネータ確認済み）。**簡易図（CG ではない）**: matplotlib の**平行投影**と面の明暗だけで描いた室内の確認用の図 11 枚。内装 CG（`dist/render/interior`）・3D・IFC は**旧状態**（v7.0）のまま再生成していない（`stale_note_v89`）。
- 方式の選定: **天井と手前の壁を省略するカッタウェイ**を主方式にした。平行投影で室の床・家具・奥の 2 面の壁（窓・扉・配色）が 1 枚に入る。水平断面（断面切り取り）だけでは壁の配色・窓が見えないため主方式にせず、複数室をまとめる水回りのビューの内部の壁と、階全体の 2 枚の全ての壁を **FL+1,200** で切る断面を併用した（切断面は黒）。
- 対象は 6 区画（LDK・ジム・シアター・主寝室・水回り・図書室）の 9 枚と、1F 全体・2F 全体の 2 枚。データは本番の間取り v6.9（`spec.yaml` building.layout＝v6.9、`src/layout_v69.py`）と、それを読む `house.py`・`interior_shell.py`・`furniture.py`。
- 機械検査（画像を目視せず画素で確認）は 18／18 件が合格（7 章）。finance は変更していない。配置は `study/`（v8.6・v8.8 の K16 を守るため）。

## 2. 前提と【仮定】

| ID | 内容 |
|---|---|
| V1 | 平行投影（透視なし）。光は v8.8 と同じ固定の平行光 [0.35,−0.55,0.76]・環境光 0.55。投影影・映り込みは描かない |
| V2 | 天井を描かない。手前の壁（室内向きの法線がカメラと逆）も描かず、床際（FL+5）の黒い断面で位置だけ示す |
| V3 | 複数室のビュー（水回り）の内部の壁と、階全体の全ての壁は FL+1,200 で切る（断面は黒） |
| V4 | 床は室の矩形（ROOMS）で描く。框・見切り・目地は省略 |
| V5 | 窓はガラス面を仮の空色 #8FB8D8 で塗る（サッシ・ZIP スクリーン・窓台の見切りは描かない） |
| V6 | 扉は閉じた状態を開口面に 1 枚の面で描く（door_oak）。ガラス引戸 GD-1・GD-2 は glass_door を不透明度 0.35。扉の無い「開口」は描かない。取っ手・枠は省略 |
| V7 | 照明器具・コンセント・スイッチ・ZIP スクリーン・空調の吹出し・点検口は描かない |
| V8 | 家具は `furniture.meshes` の形をそのまま描く（本番の家具も仮置き。色は interior_palette の仮定値） |
| V9 | ふかし壁 KB-W は壁として扱い、キッチン北の壁が手前のビュー（ldk_ne）では描かない |
| V10 | 断面の色 cut＝#2B2B2B は仮の色 |
| V11 | 階全体の図では家具を切らない（下端が FL+1,200 未満の家具を全高で描く。上の吊り物は描かない） |
| V12 | 1F 全体は上端 ≦ GL+2,700 の段、2F 全体は吹抜け越しに上端 > GL+2,700 の段と踊場を描く。2F の階段の床は描かない |
| F1 | 【仮定の家具】洗面の鏡: W1-C の品名「鏡は突っ張り枠で天井まで」を形にした。箱 x 5,270〜5,300・y 9,250〜11,050・z GL 2,500〜4,300（FL+1,000〜天井）、色 mirror。本番データに形が無い |
| F2 | 【仮定の家具】シアターのプロジェクター（天吊り）: 箱 x 10,225〜10,675・y 4,475〜4,925・z GL 7,250〜7,430（W450×D450×H180、下端 FL+2,350）、色 steel_black。本番データに投影機が無い |

描かない（追加しない）もの: LDK のソファ・ラグ（`furniture.chair_limit: 1`＝チェアは LDK の 1 脚だけの施主指示）、観葉植物（palette に leaf・pot はあるが家具が無い）、カーテン（ZIP 外付け）、v7.7〜v7.9 のランドリー試算の機器・配置（本番未反映）。

## 3. データの出典

| 項目 | 本番データ（出典） |
|---|---|
| 室の矩形（内法） | `src/layout_v69.py` ROOMS（`house.House(ROOT).rooms` と同じ） |
| 床の高さ | `spec.yaml` building.fl_1f・story_heights → `House.fl`（1FL GL+1,500・2FL GL+4,900） |
| 天井高 CH | `spec.yaml` building.ceiling（`House.ch`）＝1F・2F とも 2,800 |
| 壁の上端 | `interior_shell._wall_top`: FL+2,800。ジムだけ直天井で 2FL−スラブ 220＝GL+4,680（CH 3,180） |
| 床仕上げ | `interior_shell.floor_mat`（FLOOR_OF）→ `spec.interior_palette` |
| 壁の配色 | `interior_shell.wall_plan`（`spec.interior_color_plan`）→ `interior_palette` |
| 巾木 | `interior_shell.SKIRT_OF` |
| 扉・窓 | `house.walls[*].openings`・`layout_v69.WINDOWS` |
| 家具・設備 | `furniture.items`（61 件）・`furniture.meshes`・`kitchen_open.props`・`spec.gym_layout.equipment` |
| 家具の色 | 材質キー → `spec.interior_palette[key].color`。stainless だけ `spec.materials.stainless` → `colors.stainless` #B8B8B4 |
| 既存の内装 CG | `dist/render/interior/`・`spec.interior_cg.cuts`。カメラ座標が v5.0 以前の間取り。旧状態のまま（render_log stale_since v7.0） |

全要素の出典・座標・描画の有無・色キーは `v89_sources.csv`（204 行）。

## 4. 図の一覧

- `v89_ldk_ne.png`（1600×1000）: LDK（LD＋キッチン）を北東から（az 45°・el 40°）。

  ![](v89_ldk_ne.png)

- `v89_ldk_sw.png`（1600×1000）: LDK を南西から（az 225°・el 40°）。

  ![](v89_ldk_sw.png)

- `v89_gym_nw.png`（1600×1000）: ジムを北西から（az 315°・el 40°）。

  ![](v89_gym_nw.png)

- `v89_gym_sw.png`（1600×1000）: ジムを南西から（az 225°・el 40°）。

  ![](v89_gym_sw.png)

- `v89_theater_n.png`（1600×1000）: シアターを北から（az 20°・el 35°）。

  ![](v89_theater_n.png)

- `v89_master_sw.png`（1600×1000）: 主寝室を南西から（az 225°・el 40°）。

  ![](v89_master_sw.png)

- `v89_wet_se.png`（1600×1000）: 水回り（ランドリー・収納（脱衣）・浴室・洗面・脱衣）を南東から（az 135°・el 50°）。

  ![](v89_wet_se.png)

- `v89_wet_sw.png`（1600×1000）: 水回りを南西から（az 225°・el 50°）。

  ![](v89_wet_sw.png)

- `v89_library_nw.png`（1600×1000）: 図書室を北西から（az 315°・el 45°）。

  ![](v89_library_nw.png)

- `v89_floor1_se.png`（1600×1000）: 1F 全体（壁を FL+1,200 で切断）（az 135°・el 55°）。

  ![](v89_floor1_se.png)

- `v89_floor2_se.png`（1600×1000）: 2F 全体（壁を FL+1,200 で切断）（az 135°・el 55°）。

  ![](v89_floor2_se.png)

## 5. 部屋ごとの寸法・仕上げ・家具

| 室 | 階 | 矩形 (x0,y0,x1,y1) | 内法 W×D | 面積 m²（矩形） | 照合値 m² | 床（キー・色・コード） | 壁 light／dark・方式 | FL | 壁の上端 |
|---|---|---|---|---|---|---|---|---|---|
| リビング・ダイニング | 1F | (100, 100, 5300, 3150) | 5,200×3,050 | 15.86 | 15.86 | floor_oak #F7E4C4 F2 | IV1／W3・faces | GL+1,500 | GL+4,300（CH 2,800） |
| キッチン | 1F | (100, 3150, 5300, 7000) | 5,200×3,850 | 20.02 | 20.02 | floor_oak #F7E4C4 F2 | IV1／W4・faces | GL+1,500 | GL+4,300（CH 2,800） |
| ジム | 1F | (8300, 100, 12600, 6525) | 4,300×6,425 | 27.6275 | 27.63 | floor_rubber #9BA3A8 F5 | IV1／W5・wainscot | GL+1,500 | GL+4,680（CH 3,180（直天井）） |
| 主寝室 | 1F | (8300, 8850, 12600, 12200) | 4,300×3,350 | 14.405 | 14.405 | floor_oak #F7E4C4 F2 | IV2／W2・faces | GL+1,500 | GL+4,300（CH 2,800） |
| ランドリー | 1F | (100, 7200, 5300, 8550) | 5,200×1,350 | 7.02 | 7.02 | floor_sheet #CED9E2 F3 | IV1／W5・faces | GL+1,500 | GL+4,300（CH 2,800） |
| 収納（脱衣） | 1F | (100, 8650, 3400, 9650) | 3,300×1,000 | 3.3 | 3.3 | floor_oak #F7E4C4 F2 | IV1／W4・faces | GL+1,500 | GL+4,300（CH 2,800） |
| 浴室 | 1F | (100, 9750, 3400, 12200) | 3,300×2,450 | 8.085 | 8.09 | floor_sheet #CED9E2 F3 | IV1／W5・faces | GL+1,500 | GL+4,300（CH 2,800） |
| 洗面・脱衣 | 1F | (3500, 8650, 5300, 12200) | 1,800×3,550 | 6.39 | 6.39 | floor_sheet #CED9E2 F3 | IV1／W5・faces | GL+1,500 | GL+4,300（CH 2,800） |
| 図書室 | 2F | (100, 100, 5300, 3725) | 5,200×3,625 | 18.85 | 18.85 | floor_oak #F7E4C4 F2 | IV2／W3・faces | GL+4,900 | GL+7,700（CH 2,800） |
| シアター | 2F | (8300, 100, 12600, 5325) | 4,300×5,225 | 22.4675 | 22.47 | floor_carpet #917440 F1 | IV2／W1・faces | GL+4,900 | GL+7,700（CH 2,800） |

ジムは直天井（2FL−スラブ 220＝GL+4,680）で壁の上端が FL+3,180（CH 3,180）。他は CH 2,800。面積は矩形から計算し、照合先（rooms_v61・rooms_v69・rooms_v50 の注記・theater.range_m2）との差は 0.005m² 以内。

窓（対象 10 室。シアターは窓なし。計 11 か所・Σ 19.135m²）:

| ラベル | 室 | 面 | u0〜u1 | z0〜z1（GL） | 面積 m² |
|---|---|---|---|---|---|
| AW-LS | リビング・ダイニング | S | 900〜2,700 | 2,200〜4,200 | 3.600 |
| AW-LW | リビング・ダイニング | W | 900〜3,000 | 2,200〜4,200 | 4.200 |
| AW-7 | キッチン | W | 4,325〜5,825 | 2,600〜3,600 | 1.500 |
| AW-13 | ジム | S | 9,950〜11,450 | 3,500〜4,150 | 0.975 |
| AW-11 | ジム | E | 2,212〜4,412 | 3,500〜4,150 | 1.430 |
| AW-15 | ジム | E | 4,975〜6,375 | 3,500〜4,150 | 0.910 |
| AW-14 | ランドリー | W | 7,425〜8,325 | 3,000〜3,800 | 0.720 |
| AW-16 | 浴室 | N | 1,150〜2,350 | 3,000〜3,800 | 0.960 |
| AW-1 | 主寝室 | N | 10,550〜12,150 | 2,300〜3,400 | 1.760 |
| AW-2 | 図書室 | S | 500〜2,100 | 5,700〜6,800 | 1.760 |
| AW-12 | 図書室 | S | 3,350〜4,550 | 5,700〜6,800 | 1.320 |

| ビュー | 家具・設備の ID（品名） |
|---|---|
| ldk_ne | K-I1（アイランドキッチン W2,400）・KB-C（背面カウンター）・KB-F（冷蔵庫＋上部ふさぎ板）・KB-N（施錠式ナイフケース W450×H300×D80）・KB-P（トール収納）・KB-R（壁付けレール φ12）・KB-S（吊り棚 1 段）・KO-PROPS（台所小物）・L-A1（アートパネル）・L-C1（ペッパー スクールチェア チャコールブラウン）・L-K1（リビング収納）・L-S1（サイドボード）・L-T1（マテリア ダイニングテーブル OSB 170cm ロの字脚 ブラック(スチール)）・LDK-C1（窓辺の造作収納 南）・LDK-C2（窓辺の造作収納 西） |
| ldk_sw | K-I1（アイランドキッチン W2,400）・KB-C（背面カウンター）・KB-F（冷蔵庫＋上部ふさぎ板）・KB-N（施錠式ナイフケース W450×H300×D80）・KB-P（トール収納）・KB-R（壁付けレール φ12）・KB-S（吊り棚 1 段）・KB-W（背面のふかし壁）・KO-PROPS（台所小物）・L-A1（アートパネル）・L-C1（ペッパー スクールチェア チャコールブラウン）・L-K1（リビング収納）・L-S1（サイドボード）・L-T1（マテリア ダイニングテーブル OSB 170cm ロの字脚 ブラック(スチール)）・LDK-C1（窓辺の造作収納 南）・LDK-C2（窓辺の造作収納 西） |
| gym_nw | GYM01（パワーラック＋デッドリフト台）・GYM02（トレッドミル）・GYM03（ラットプル・ロー）・GYM04（ダンベルラック）・GYM05（ストレッチマット）・GYM06（ベンチ）・J-K1（測定コーナーのカウンター）・J-M1（鏡） |
| gym_sw | GYM01（パワーラック＋デッドリフト台）・GYM02（トレッドミル）・GYM03（ラットプル・ロー）・GYM04（ダンベルラック）・GYM05（ストレッチマット）・GYM06（ベンチ）・J-K1（測定コーナーのカウンター）・J-M1（鏡） |
| theater_n | F2（シアターのプロジェクター）・TH-A（AV ボード）・TH-F（箱型ソファ 4人掛け 前列）・TH-F2（箱型ソファ 4人掛け 後列）・TH-S（スクリーン 120型） |
| master_sw | 1MB-B1（ベッド セミダブル 1400×2000）・1MB-C1（チェスト）・1MB-N1（ナイトテーブル）・1MB-W1（ワードローブ） |
| wet_se | B1-U（ユニットバスの浴槽）・F1（洗面の鏡）・R-DK（掃除ロボットのドック）・R-HP（物干しパイプ）・R-SK（作業カウンター＋スロップシンク）・R-WD（ドラム式洗濯乾燥機 ×2）・W1-C（洗面カウンター W1,800） |
| wet_sw | B1-U（ユニットバスの浴槽）・F1（洗面の鏡）・R-DK（掃除ロボットのドック）・R-HP（物干しパイプ）・R-SK（作業カウンター＋スロップシンク）・R-WD（ドラム式洗濯乾燥機 ×2）・W1-C（洗面カウンター W1,800） |
| library_nw | LB-B1（窓下の造作ベンチ）・LB-S1（本棚）・LB-S3（本棚）・LB-T1（閲覧台） |
| floor1_se | 40 件（規則: 下端 < FL+1,200 の全 ID） |
| floor2_se | 25 件（規則: 下端 < FL+1,200 の全 ID） |

## 6. 色の対応（本番データ）

| 色キー | 16 進 | 出典 |
|---|---|---|
| appliance_white | #EDEDEA | spec.yaml: interior_palette.appliance_white |
| art | #B8892D | spec.yaml: interior_palette.art |
| art_bg | #E7E0D2 | spec.yaml: interior_palette.art_bg |
| art_olive | #4F5B2A | spec.yaml: interior_palette.art_olive |
| book_a | #E3D9C3 | spec.yaml: interior_palette.book_a |
| book_b | #4F5B2A | spec.yaml: interior_palette.book_b |
| book_c | #B8892D | spec.yaml: interior_palette.book_c |
| book_d | #8C3B2E | spec.yaml: interior_palette.book_d |
| book_e | #3E4A5A | spec.yaml: interior_palette.book_e |
| case_ash | #DCCFB9 | spec.yaml: interior_palette.case_ash |
| case_oak | #C2A07A | spec.yaml: interior_palette.case_oak |
| ceramic | #F5F4F0 | spec.yaml: interior_palette.ceramic |
| chair_frame | #2B2622 | spec.yaml: interior_palette.chair_frame |
| chair_wood | #4A3F38 | spec.yaml: interior_palette.chair_wood |
| countertop | #ECE7DD | spec.yaml: interior_palette.countertop |
| cushion | #C29A3E | spec.yaml: interior_palette.cushion |
| cut | #2B2B2B | spec.yaml: interior_v89.colors_assumed（仮定） |
| door_oak | #C8B394 | spec.yaml: interior_palette.door_oak |
| duvet | #E7E0D2 | spec.yaml: interior_palette.duvet |
| floor_carpet | #917440 | spec.yaml: interior_palette.floor_carpet |
| floor_machine | #C2C9CC | spec.yaml: interior_palette.floor_machine |
| floor_oak | #F7E4C4 | spec.yaml: interior_palette.floor_oak |
| floor_rubber | #9BA3A8 | spec.yaml: interior_palette.floor_rubber |
| floor_sheet | #CED9E2 | spec.yaml: interior_palette.floor_sheet |
| floor_tile_genkan | #9BA3A8 | spec.yaml: interior_palette.floor_tile_genkan |
| glass_clear | #F2F5F4 | spec.yaml: interior_palette.glass_clear |
| glass_dark | #1A1C1F | spec.yaml: interior_palette.glass_dark |
| glass_door | #EBF2F0 | spec.yaml: interior_palette.glass_door |
| glide | #2A2A2A | spec.yaml: interior_palette.glide |
| gym_frame | #7D828A | spec.yaml: interior_palette.gym_frame |
| gym_pad | #56603A | spec.yaml: interior_palette.gym_pad |
| ih_glass | #16171A | spec.yaml: interior_palette.ih_glass |
| joint | #8A7F70 | spec.yaml: interior_palette.joint |
| machine | #C9C8C2 | spec.yaml: interior_palette.machine |
| mattress | #F2EFE8 | spec.yaml: interior_palette.mattress |
| mirror | #E8ECEC | spec.yaml: interior_palette.mirror |
| olive_case | #5E6A3C | spec.yaml: interior_palette.olive_case |
| osb | #C9A878 | spec.yaml: interior_palette.osb |
| pillow | #F4F1EA | spec.yaml: interior_palette.pillow |
| plinth | #6E665A | spec.yaml: interior_palette.plinth |
| screen | #F4F4F2 | spec.yaml: interior_palette.screen |
| seat | #F1F0EC | spec.yaml: interior_palette.seat |
| sill_oak | #B89670 | spec.yaml: interior_palette.sill_oak |
| sill_panel | #383B3D | spec.yaml: interior_palette.sill_panel |
| skirt | #383B3D | spec.yaml: interior_palette.skirt |
| skirt_theater | #F3EEDD | spec.yaml: interior_palette.skirt_theater |
| sofa_olive | #56603A | spec.yaml: interior_palette.sofa_olive |
| solid_surface | #EEEAE2 | spec.yaml: interior_palette.solid_surface |
| stainless | #B8B8B4 | spec.yaml: materials.stainless→colors.stainless |
| stair_riser | #383B3D | spec.yaml: interior_palette.stair_riser |
| steel_black | #1F1E1C | spec.yaml: interior_palette.steel_black |
| theater_case | #4E4A44 | spec.yaml: interior_palette.theater_case |
| throw | #B8892D | spec.yaml: interior_palette.throw |
| tub | #F1EFEA | spec.yaml: interior_palette.tub |
| wall_iv2 | #F3EEDD | spec.yaml: interior_palette.wall_iv2 |
| wall_paint | #F5F1E6 | spec.yaml: interior_palette.wall_paint |
| wall_w1 | #080C0F | spec.yaml: interior_palette.wall_w1 |
| wall_w2 | #212A31 | spec.yaml: interior_palette.wall_w2 |
| wall_w3 | #3E4C58 | spec.yaml: interior_palette.wall_w3 |
| wall_w4 | #43433F | spec.yaml: interior_palette.wall_w4 |
| wall_w5 | #383B3D | spec.yaml: interior_palette.wall_w5 |
| wet_panel | #F5F1E6 | spec.yaml: interior_palette.wet_panel |
| window | #8FB8D8 | spec.yaml: interior_v89.colors_assumed（仮定） |

| グループ | メンバー | 凡例 |
|---|---|---|
| window | window | 窓（ガラス。外の空の仮の色） |
| door | door_oak | 木製扉 |
| carpet | floor_carpet | タイルカーペット F1（シアター） |
| olive | sofa_olive・olive_case・gym_pad | オリーブ（ソファ・アイランド・ジムのパッド） |
| wood | case_oak・osb・sill_oak | オーク家具・OSB 天板・窓台の天板 |
| pale_wood | floor_oak・case_ash | オーク床 F2・アッシュの収納 |
| gray_blue | floor_sheet・floor_rubber・gym_frame | 床 F3（水回り）・F5（ジム）・ジム機器の枠 |
| dark_blue | wall_w2・wall_w3 | 暗い壁 W2・W3 |
| dark | wall_w1・wall_w4・wall_w5・skirt・sill_panel・cut・steel_black・theater_case | 暗い壁 W1・W4・W5・巾木・断面 |
| light | wall_paint・wall_iv2・wet_panel・skirt_theater・appliance_white・tub・ceramic・solid_surface・screen・mirror・stainless・machine・duvet・mattress・pillow・seat・countertop・backpanel | 明るい壁 IV1・IV2・白物・衛生陶器・スクリーン・鏡 |

## 7. 機械検査の結果

画像は目視せず、画素の色グループの割合・既知の 3D 点の画素の色（プローブ）・投影した頂点の範囲・2 回の描画のバイト一致で確認した。詳細は `v89_pixels.csv`・`v89_checks.csv`。

| 図 | window | door | carpet | olive | wood | pale_wood | gray_blue | dark_blue | dark | light | 未分類 | 非白率 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ldk_ne | 0.0378 | 0.0000 | 0.0000 | 0.0172 | 0.0244 | 0.1346 | 0.0000 | 0.0380 | 0.0399 | 0.0760 | 0.0025 | 0.37 |
| ldk_sw | 0.0000 | 0.0073 | 0.0000 | 0.0109 | 0.0256 | 0.1424 | 0.0010 | 0.0022 | 0.0462 | 0.1387 | 0.0023 | 0.38 |
| gym_nw | 0.0165 | 0.0000 | 0.0000 | 0.0272 | 0.0000 | 0.0017 | 0.0970 | 0.0000 | 0.0855 | 0.1181 | 0.0000 | 0.35 |
| gym_sw | 0.0117 | 0.0000 | 0.0000 | 0.0376 | 0.0000 | 0.0037 | 0.1219 | 0.0000 | 0.0754 | 0.0981 | 0.0001 | 0.35 |
| theater_n | 0.0000 | 0.0000 | 0.0856 | 0.0634 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0954 | 0.1066 | 0.0032 | 0.35 |
| master_sw | 0.0127 | 0.0000 | 0.0000 | 0.0000 | 0.0062 | 0.1234 | 0.0000 | 0.0625 | 0.0239 | 0.0764 | 0.0068 | 0.31 |
| wet_se | 0.0066 | 0.0110 | 0.0000 | 0.0000 | 0.0000 | 0.0084 | 0.0650 | 0.0000 | 0.0538 | 0.1558 | 0.0002 | 0.30 |
| wet_sw | 0.0039 | 0.0184 | 0.0000 | 0.0000 | 0.0000 | 0.0137 | 0.0729 | 0.0000 | 0.0606 | 0.1442 | 0.0002 | 0.31 |
| library_nw | 0.0176 | 0.0000 | 0.0000 | 0.0000 | 0.0718 | 0.1144 | 0.0000 | 0.0081 | 0.0153 | 0.0554 | 0.0229 | 0.31 |
| floor1_se | 0.0017 | 0.0088 | 0.0000 | 0.0167 | 0.0084 | 0.1131 | 0.0606 | 0.0053 | 0.0656 | 0.0680 | 0.0024 | 0.35 |
| floor2_se | 0.0018 | 0.0113 | 0.0249 | 0.0167 | 0.0188 | 0.0973 | 0.0020 | 0.0111 | 0.0658 | 0.0798 | 0.0069 | 0.34 |

プローブ（既知の 3D 点の画素の色。7×7 画素の多数決）:

| ID | 図 | 点（mm） | 期待 | 結果 | 判定 |
|---|---|---|---|---|---|
| IP01 | ldk_ne | 1800.0, 100.0, 3200.0 | window | window | 合格 |
| IP02 | ldk_ne | 4300.0, 2700.0, 1500.0 | pale_wood | pale_wood | 合格 |
| IP03 | ldk_sw | 4750.0, 7000.0, 2500.0 | door | door | 合格 |
| IP04 | ldk_sw | 5300.0, 1000.0, 3800.0 | light | light | 合格 |
| IP05 | gym_nw | 10700.0, 100.0, 3825.0 | window | window | 合格 |
| IP06 | gym_nw | 12600.0, 1000.0, 2000.0 | dark | dark | 合格 |
| IP07 | gym_sw | 12000.0, 6525.0, 3500.0 | light | light | 合格 |
| IP08 | gym_sw | 11000.0, 4200.0, 1500.0 | gray_blue | gray_blue | 合格 |
| IP09 | theater_n | 10450.0, 100.0, 7500.0 | light | light | 合格 |
| IP10 | theater_n | 8300.0, 2700.0, 6500.0 | dark | dark | 合格 |
| IP11 | theater_n | 10450.0, 1500.0, 4900.0 | carpet | carpet | 合格 |
| IP12 | master_sw | 11350.0, 12200.0, 2850.0 | window | window | 合格 |
| IP13 | master_sw | 12600.0, 9500.0, 3500.0 | dark_blue | dark_blue | 合格 |
| IP14 | wet_se | 100.0, 7875.0, 3400.0 | window | window | 合格 |
| IP15 | wet_se | 1700.0, 10500.0, 1500.0 | gray_blue | gray_blue | 合格 |
| IP16 | wet_sw | 5300.0, 11500.0, 3500.0 | dark | dark | 合格 |
| IP17 | wet_sw | 3400.0, 10700.0, 2200.0 | door | door | 合格 |
| IP18 | wet_sw | 5270.0, 10150.0, 3500.0 | light | light | 合格 |
| IP19 | library_nw | 1300.0, 100.0, 6250.0 | window | window | 合格 |
| IP20 | library_nw | 2600.0, 2600.0, 4900.0 | pale_wood | pale_wood | 合格 |
| IP21 | floor1_se | 10450.0, 3300.0, 1500.0 | gray_blue | gray_blue | 合格 |
| IP22 | floor1_se | 4300.0, 1200.0, 1500.0 | pale_wood | pale_wood | 合格 |
| IP23 | floor1_se | 6800.0, 0.0, 2700.0 | dark | dark | 合格 |
| IP24 | floor2_se | 10450.0, 1500.0, 4900.0 | carpet | carpet | 合格 |
| IP25 | floor2_se | 8200.0, 2000.0, 6100.0 | dark | dark | 合格 |

決定性: 11 枚とも 2 回の描画で PNG がバイト一致（True）。

| 番号 | 項目 | 値 | 基準 | 判定 |
|---|---|---|---|---|
| K01 | DEFAULTS ＝ spec.yaml の interior_v89 | version v8.9 | 完全一致 | 合格 |
| K02 | データの読み取り | items 61・meshes の ID 68（GYM01〜06・None を含む）・ジム機器 6 件一致 True・対象 10 室が一意 True・矩形一致 True | items 61・GYM 6・None・機器一致・10 室一意・矩形一致 | 合格 |
| K03 | 室の内法と面積 | 10 室の W×D 一致・面積の照合値との差 最大 0.0050m²・シアター 22.4675（範囲 [22.19, 23.17]） | W×D 完全一致・差 ≤0.005（収納（脱衣）は 1e-9）・床の面の面積＝矩形 | 合格 |
| K04 | 床・天井高 | 床 1F 1,500・2F 4,900、壁の上端: ldk_ne 4,300・ldk_sw 4,300・gym_nw 4,680・gym_sw 4,680・theater_n 7,700・master_sw 4,300・wet_se 4,300・wet_sw 4,300・library_nw 7,700 | 1F 室 1,500・2F 室 4,900・上端 ジム 4,680・他の 1F 4,300・2F 7,700 | 合格 |
| K05 | 開口 | 窓 11 か所・Σ 19.135m²・各ビューの窓の面積＝奥の辺の窓 True・扉の違反 0・ガラス戸の違反 0 | 11 か所・Σ 19.135（±1e-6）・面積一致・扉の面は正しい開口の内側 | 合格 |
| K06 | 家具・設備 | ID 集合の不一致 []・足跡の最大はみ出し 75mm・足跡の違反 []・高さの違反 []・F1・F2 一致 True・KB-W (True, True) | 3.4 の集合一致・足跡 ±100mm・z は [FL, 壁の上端]・F1・F2 完全一致・KB-W は ldk_ne に無く ldk_sw に有る | 合格 |
| K07 | 色の出典 | 面の key 63 種すべて colors にある・palette 一致・stainless #B8B8B4・仮定色は window・cut だけ・床と壁の色が interior_color_plan と一致 | 出典どおり | 合格 |
| K08 | 配色の再現 | 対象 10 室 最大差 1.11e-16・全 39 室 最大差 0.0000 | ≤1e-06・≤0.002 | 合格 |
| K09 | 投影 | 11 視点の M は正規直交 True・ldk_ne 8.5560・gym_nw 7.5837・theater_n 5.8277 | 正規直交・det+1・床の投影幅 ±1e-9 | 合格 |
| K10 | PNG の形式 | 11 枚とも 1600×1000・最小 102KB・軸の非白率 0.30〜0.38 | 署名・1600×1000・>15,000 バイト・非白 0.15〜0.80・凡例 >0.02 | 合格 |
| K11 | 色グループの割合 | 下限の不足 0 件・未分類 最大 0.0229 | min_ratio 全部・absent <0.0005・未分類 ≤0.05 | 合格 |
| K12 | はみ出しなし | 11 枚で範囲外の頂点 0 | 0 | 合格 |
| K13 | プローブ IP01〜IP25 | IP01○window・IP02○pale_wood・IP03○door・IP04○light・IP05○window・IP06○dark・IP07○light・IP08○gray_blue・IP09○light・IP10○dark・IP11○carpet・IP12○window・IP13○dark_blue・IP14○window・IP15○gray_blue・IP16○dark・IP17○door・IP18○light・IP19○window・IP20○pale_wood・IP21○gray_blue・IP22○pale_wood・IP23○dark・IP24○carpet・IP25○dark | 25 点とも見えて期待どおり（置換は記録） | 合格 |
| K14 | 文字 | 全図に「簡易図（CG ではない）」「旧状態（v7.0）」・室名・m²・CH・仮定 True | 3.2・7 章の文字 | 合格 |
| K15 | 決定性 | 2 回の描画で 11 枚がバイト一致 True・CSV に CR なし True | 一致・LF のみ | 合格 |
| K16 | 書き出し先 | 18 件（study/interior_v89/ 15 件＋ブリーフ・README・render_log） | src/・docs/ 直下・dist/ に新規ファイルを作らない | 合格 |
| K17 | 既存の不変 | (a) 0 件・(b) 0 件・(c) 許可外 0 件 | (a)(b)(c) とも 0 件 | 合格 |
| K18 | finance | 1cde4a835d8d…（26 ファイル） | SHA 一致・26 ファイル | 合格 |

検査 K01〜K18 は 18／18 件が合格。

## 8. 限界・未確認

- 画家のアルゴリズム（面の重心の奥行き順）の近似で、近接する家具の三角形の前後が稀に入れ替わる。形の確認用で、寸法・納まりの根拠にしない。
- 家具は仮置き（`spec.furniture.provisional`）。色は interior_palette の仮定値。【仮定】V1〜V12・F1・F2（2 章）。
- 内装 CG（`dist/render/interior`）のカメラ座標は v5.0 以前の間取りのままで、旧状態（v7.0）。本図は本番の間取り v6.9 を直接読んで描いた。
- 未確認: U18 内装の実際の色・材の確定（interior_palette はいずれも仮定）、U19 内装 CG の再生成（bpy が無い環境。要判断）。F1（洗面の鏡の大きさ）・F2（プロジェクターの有無・位置・投写距離）は施主確認。

## 9. 生成物・実行方法・試験

- コード `study/interior_v89.py`、出力 `study/interior_v89/`（PNG 11 枚・CSV 3 本・この md）、`spec.yaml` の `interior_v89`（追記のみ）、ブリーフ 94 章、README、`dist/render/render_log.json` の `stale_note_v89`、試験 `tests/test_v89.py`。
- `python3 study/interior_v89.py --write`・`python3 -m pytest tests/test_v89.py -q`（v7.8〜v8.8 の `--write` は再実行しない）。
- finance は変更していない。配置が `study/` なのは v8.6・v8.8 の K16 を落とさないため。
