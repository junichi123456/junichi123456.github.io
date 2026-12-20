# 河沿要（仮称）— 壁式RC造 2階建て専用住宅：基本計画図・法規チェック・3Dモデル

**標準仮定敷地 S0（所在不定・平坦・整形の長方形。18.59×28.14m＝523.12m²）** に計画する住宅の基本計画です（v5.6 で実際の敷地から置き換え。旧敷地の定義は `docs/history/` に保存）。
設計条件は [`docs/kawazanyo_design_brief_v3.md`](docs/kawazanyo_design_brief_v3.md)（v2 から敷地・高低差・外構を更新）と、その数値版の [`spec.yaml`](spec.yaml) にまとめています。

住宅会社向けの設計要求仕様書（絶対条件・自由領域・提出物）は [`docs/design_requirements_for_builder.md`](docs/design_requirements_for_builder.md) を参照してください。

固定資産税・都市計画税の概算評価（家屋の評価額・新築減額の適否・土地の住宅用地特例・10年の税額見込み）は [`docs/property_tax_assessment.md`](docs/property_tax_assessment.md)、検算スクリプトは [`docs/tax_calc.py`](docs/tax_calc.py) です。

建物の外周+2m に西または南へ 7m を足した小敷地（v5.2 の建物で約 464〜467m²）を買う場合の総費用は [`docs/land_option_v50.md`](docs/land_option_v50.md)、計算は [`finance/land_option.py`](finance/land_option.py) です。土地＋建物は 中×中で 3.20 億（西延長）／3.21 億（南延長）（v5.2 は 3.47／3.48 億、v5.1 は 3.58／3.59 億、v5.0 は 3.84／3.87 億）、推奨構成（R3・μ4%）の 50 年枯渇は 0.5% で、法規上は南延長を推奨します（西延長は玄関ポーチ・南の庇が 2m 帯に収まりません）。

長期優良住宅の認定に向けた適合評価書は [`docs/long_life_housing.md`](docs/long_life_housing.md) を参照してください。

![外観CG（南東上空）](docs/cg_C02_aerial.jpg)

![3Dモデル](docs/preview_3d.png)

## 間取り（v6.9: 主寝室・居室D の拡大・トイレの配置変更・v6.8: トイレを奥へ・クローゼット・v6.6: 図書室の統合・v6.1: v6.0 スタディ W1 の本番化・壁芯 12.70×12.30m）
**v7.5**（個別空調＋ルール運転と全館空調の比較・室別負荷・機械室の見直し）: 全館空調（A）、個別空調＋デシカ＋ルール運転（B）、B＋空気清浄機（C）を比べた（`src/hvac_v75.py`・`docs/hvac_compare_v75.md`）。空調ゾーン 9、B の室内機は 9 台（3.6kW 1 台・4.0kW 1 台・2.2kW 7 台）。必要換気量 Q_design＝360m³/h、デシカ HDHVP20A は 2 台。初期費用は A＝698・B＝710・C＝722 万円、電気代の S66 比は A＝+9,799・B＝+26,343 円/年、30 年総費用は A＝1,611・B＝1,608・C＝1,685 万円。停電時（日射ゼロ／曇天／晴天平均）に B が運転できる室内機は 0／2／6 台。機械室は B で MC-1 撤去・デシカ 2 台、通路 1,355mm、MC-4 は 63 回路で案 P2（提案のみ）。**推奨は B**（`decide()` の出力: 必須条件を満たさない案: A；必須条件を満たす案は B だけ。A の H3 を警告扱いにした参考判定は B）。**finance 未反映**・3D・図面は再生成なし（`stale_note_v75`）・【仮定】±30%・メーカー見積なし。試験: `python3 -m pytest tests/test_v75.py -q`。

**v7.6**（扉の廃止と空調の簡略化の試算）: 図書室の常時開口・シアター前室と機材収納の合併（扉 1 枚）・ランドリー収納の扉なしラックを試算した（`src/hvac_v76.py`・`docs/hvac_doors_v76.md`）。本番の間取り（v6.9）は変えていない。**推奨は S2**（30 年 1,574 万円・機器 11 台。S0 は 1,608 万円・機器 11 台）。簡略化の答え: 機器の台数・構成は変わらず、空調の簡略化はできない（差は 30 年 -34 万円＝S0 比 -2.1%。tie_pct 10% 未満なら仮定の幅の内: 仮定の幅の内）。参考判定（同時ピーク）の推奨は S3。シアターの遮音（廊下（東）の推定 2→42dB）はユーザー判断で度外視（静寂が必要な時間帯にシアターを使用しないため）。合否・推奨・結論に入れない参考値。建具の増減は別掲 -44.1 万円。**finance 未反映**・3D・図面は再生成なし（`stale_note_v76`）・【仮定】±30%・メーカー見積なし。試験: `python3 -m pytest tests/test_v76.py -q`。

**v7.7**（室内条件・暮らし方・ランドリー機器での再計算）: 冬 19℃（最低 18℃・RH45% 以上）・夏 25.5℃（最高 27℃・RH40〜55%）・洗濯 2 日に 1 回・ジム午前のみ・シアター 10〜18 時・洗濯機 1＋衣類乾燥機 1 で v7.6 の 6 ケースを再計算した（`src/hvac_v77.py`・`docs/hvac_conditions_v77.md`）。本番の間取り（v6.9）・家具・requirements.indoor は変えていない。**推奨は S2**（30 年 1,768 万円・機器 12 台。v7.6 の S2 は 1,574 万円。差 +194 万円）。ランドリー機器は L2a（洗濯機 1＋ヒートポンプ式乾燥機 1。ガス式は不可）を採用。**finance 未反映**・3D・図面は再生成なし（`stale_note_v77`）・【仮定】±30%・メーカー見積なし。試験: `python3 -m pytest tests/test_v77.py -q`。

**v7.8**（ランドリーと収納の統合の試算）: ランドリーと収納（脱衣）を統合した L 字 10.65m²（LGS D-45 u100〜3,400 を撤去。壁量・偏心率は不変）に、洗濯機・乾燥機・収納・作業カウンター・物干しパイプ ×3 を施主スケッチの位置関係で配置。推奨は案 B（物干し間隔 300、干している間の通り抜け幅 450mm＝横向き。スケッチ通りの案 A は 125mm で通れない）。ランドリーは冬 18℃ 以上・夏 27℃ 以下を保ち室内機の追加なし。試算版（本番の間取り・家具・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v78`（図面・3D・CG・IFC は再生成していない）。`python3 src/laundry_v78.py --write` で生成、`python3 -m pytest tests/test_v78.py -q` で試験。

**v7.9**（物干し 2 本で通路を確保・スロップシンクを乾燥機の横へ）: ランドリー L 字の物干しパイプを 3→2 本（2A: y7,350・7,650、間隔 300）にして干している間の通り抜け幅を 750mm（v7.8 は 450）に確保し、スロップシンクを乾燥機の北隣（(100,8550,550,9050)）へ移設（作業カウンターはシンクなし、ドックは給排水の分岐を残す、CO-8・CO-9 は提案）。容量 9.6kg に収めるため乾燥機の割合を 0.25→0.60（3 回/洗濯日。K4 の 0.35 では補えない）、電力は正味 −88.4kWh/年。試算版（本番の間取り・家具・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v79`。`python3 src/laundry_v79.py --write` で生成（v7.8 の `--write` は 85 章を消すので v7.9 の後に実行しない）、`python3 -m pytest tests/test_v79.py -q` で試験。

**v8.0**（ソーラーカーポートを人の通路まで延長したときの発電量）: カーポートと同じ面の屋根を通路（S1 車→玄関・S2 横通路・S3 縦通路）に延ばして既存と同じモジュールを載せる案 C1〜C3 を試算。増設 +0.82／+1.64／+2.87kWp（7 枚）、年間発電 +853／+1,705／+2,993kWh。逆流なし・売電なしのため家で使えるのは増設分の約 35%（残りは出力抑制・PCS 頭打ち）、買電 −321／−613／−1,051kWh/年。停電の曇天は 2 台のまま、建蔽率 48.69→52.97%。推奨: 発電 C3・雨よけの費用対効果 C3。試算版（本番の間取り・外構・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v80`。`python3 src/pv_walkway_v80.py --write` で生成（v7.9 の `--write` を後から実行すると 86 章が消えるので v7.9 → v8.0 の順に実行する）、`python3 -m pytest tests/test_v80.py -q` で試験。

**v8.1**（赤枠のソーラーカーポートと売電・蓄電の比較）: 人用門扉から車両門扉まで一枚屋根にする赤枠案を試算。C4a（赤枠の全面）は OB-1 の天端が屋根下端を 89.7mm 突き抜けて不成立、C4b（OB-1 の周り 1,000 を抜く）は +6 枚・+2.46kWp・+2,574kWh/年、C5b（＋S1・S2）は +10 枚・+4.10kWp・+4,279kWh/年・20 年正味 51.2 万円。PV PCS 9.5kW の律速で売電なしでは増設分の約 1/3 しか使えない。売電（税引後 95.1 万円）> 現状 > 蓄電池増設（経済では元が取れないが停電に強くなる）。売電の税を加味した損益分岐も出した。推奨: 経済重視 C5b・方式 B・PH・停電重視 C5b・方式 D・PH・+42kWh・売電なし C5b・方式 A・P95。建蔽率 C5b 55.47%。試算版（本番の間取り・外構・図面は変えない）。finance 未反映。`dist/render/render_log.json` に `stale_note_v81`。`python3 src/pv_carport_v81.py --write` で生成（v7.9 → v8.0 → v8.1 の順に実行）、`python3 -m pytest tests/test_v81.py -q` で試験。

**v8.2**（C5b の売電案の本計画への反映）: v8.1 の推奨 R1（C5b・方式 B・PH）を本計画に採用（前提付き）。増設 10 枚・4.10kWp（合計 35 枚・14.35kWp）・追加屋根 31.192m²・建蔽率 55.47%・売電 4,994kWh/年。PV の増分は 20 年正味 税引後 95.1 万円、屋根も含めた世帯の現金は約 -139 万円。既存の本番データ・図面・3D・finance は凍結のため書き換えず、spec.yaml の新キー `pv_plan_v82` でオーバーレイ（置換表つき）。finance は変更していない（読むだけで再計算）。売電契約（U13）・10kW の区分・OB-1 の規制ほかは要確認で、否ならフォールバック（売電なし R3）。`dist/render/render_log.json` に `stale_note_v82`。`python3 src/pv_plan_v82.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v82.py -q` で試験。

**v8.4**（最も経済的な総合プラン）: 既存の試算を横断して組合せから選んだ集計。経済最良 E1＝S2・L2a・LD79A・C0・B・P95・S66（世帯の現金 V1・税引後 20/30/50 年 +98／-158／+501 万円）。参考判定 E1'（A0）は 30 年 +78 万円、本計画（C5b）を続ける E2 は C5b・B・PH。レジリエンス重視 R・フォールバック F1〜F7・感度は md。finance は変更していない（読むだけ）。v8.3 は欠番。本版は提案で、E1 を本計画にするかは施主の決定。`dist/render/render_log.json` に `stale_note_v84`。`python3 src/best_plan_v84.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v84.py -q` で試験。

**v8.5**（取り崩し率 3% 未満の 50 年破綻率の割引）: ユーザー指定の評価ルール「毎年の取り崩し額が年率で時価総額の 3% 未満なら 50 年破綻率を半分に割り引く」を既存の MC の再実行に当てはめた評価（統計的な実測ではない。生の値と併記）。この家計の取り崩し率は初年度 1.12〜1.26% で、既定の解釈（年ごとの中央値）では全 168 行中 168 行が条件を満たして半分になる。保守（90% 点）では 109 行。公式の足切り（枯渇 ≦ 1.0%）で割引だけで反転する行は無く（K0 0・K3 0 件）、配分の選択（B65）は不変。C0・C5b・E1 の順位も変わらない。finance は変更していない（MC の再実行のみ）。`dist/render/render_log.json` に `stale_note_v85`。`python3 src/swr_discount_v85.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v85.py -q` で試験。

**v8.6**（株式 100%・取り崩し率 1.5% の年ごとの余剰）: ユーザーの前提（B100・取り崩し率 1.5%）で、生活費 360 万円を含む支出を賄った後の余剰を、屋外ソーラーカーポート・蓄電池・売電のケース別に 8 年刻みで試算。経済最良 E1 の余剰（μ4%・中央値）は 1 年目 199・8 年目 286・24 年目 432・48 年目 676 万円/年（実質）で、ケースの差は市場の幅より 1〜2 桁小さい。50 年破綻率は生の値 10.2%（μ3%）で、v8.5 の評価ルール適用後は 5.1%（評価値）。B100 は足切りで不合格の構成。finance は変更していない（MC の再計算のみ）。`dist/render/render_log.json` に `stale_note_v86`。`python3 src/surplus_v86.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v86.py -q` で試験。

**v8.7**（実データでモンテカルロを作り直して比較）: 米国株の 1871 年からの実データ（Shiller、PDDL）のヒストリカルとブロックブートストラップで MC を作り直し、現行の確率モデル MC と比べた試算（世界株は米国で代理）。実質の最長停滞は S&P500 で 12.8 年。現行 MC（μ4%）は最長停滞 13 年以上が 72%（実データは 16%）。B100 R3 の 50 年破綻率（生の値）は現行 2.23%・実績そのまま 0.003%・平均をそろえた形 3.45%で、参照 R（実績そのまま）に対して悲観、参照 A（平均をそろえた形）に対して楽観。finance は変更していない。`dist/render/render_log.json` に `stale_note_v87`。`python3 study/hist_mc_v87.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v87.py -q` で試験。

**v8.8**（簡易な 3D 風の図）: 現在の建物（本番 v6.9）と本計画 C5b の外構を、matplotlib の平行投影で描いた確認用の簡易図（CG ではない）6 枚（南東・北西・南面・配置全体の 4 ビューと、現状 C0 と本計画 C5b の比較 2 枚）。最高高さ GL+8,900、建蔽率は C0 48.69% → C5b 55.47%、PV 25 → 35 枚、柱 15 本（新設）。3D・CG・IFC は旧状態（v7.0）のまま再生成していない。finance は変更していない。`dist/render/render_log.json` に `stale_note_v88`。`python3 study/preview3d_v88.py --write` で生成（v7.8〜v8.1 の `--write` は再実行しない）、`python3 -m pytest tests/test_v88.py -q` で試験。

**v8.9**（室内の簡易 3D 風図）: 本番の間取り v6.9 の LDK・ジム・シアター・主寝室・水回り・図書室の室内と 1F・2F 全体の 11 枚を、matplotlib の平行投影で描いた確認用の簡易図（CG ではない）。天井と手前の壁を省略（カッタウェイ。水回りの内部の壁と階全体は FL+1,200 で切る断面を併用）。色は interior_palette、家具は furniture の仮置き、仮定の家具 F1（洗面の鏡）・F2（プロジェクター）。内装 CG・3D・IFC は旧状態（v7.0）のまま再生成していない。finance は変更していない。`dist/render/render_log.json` に `stale_note_v89`。`python3 study/interior_v89.py --write` で生成（v7.8〜v8.8 の `--write` は再実行しない）、`python3 -m pytest tests/test_v89.py -q` で試験。





**v7.4**（施主の問い「株式100%と生活防衛資金の現金を比較して」）: W0 の内側から現金を生活費 1・2・3・5 年分（758〜3,792 万円）取り分けた 100/0 を、60/40・65/35・80/20・100/0 と比較。現金は「株価が高値から 20% 以上下がっている年だけ使い、10% 以内で補充」（主規則 A、実質 0%）。現金 3 年分で枯渇 μ4 2.36 → 2.17%・50 年後中央値 −2.6%、5 年分で 2.00%・−4.9% と改善も費用も小さく、65/35（枯渇 0.20%、最大後悔 13.8% 対 77%）には遠い。最もバランスが良い構成は引き続き 65/35。詳細は `docs/finance_cash_v74.md`・ブリーフ 80 章。

**v7.3**（施主の問い「購入を1年遅らせると…」「60/40と80/20（追加で100/0）の各4パターン」）: 今すぐ購入（P1）・全額運用して1年後に購入（P2）・購入資金を安全資産で持つ（P3）・半分（P4）を 3 配分で試算。安全さの順は P1 ≧ P3 ＞ P4 ＞ P2。1年待つと平均は +342 万円（60/40・μ4）しか増えず、暦1年後の10%点は −3,664、50年枯渇は 0.13→0.24%（P2）で、「バッファ」にはならない。待つなら購入資金は短期国債・預金（P3、P1 とほぼ同等）。配分は 60/40 が全パターンで最安全（100/0 は μ3 で枯渇 5.5〜6.5%）。詳細は `docs/finance_delay_v73.md`・ブリーフ 79 章。

**v7.2**（施主指示「最もバランスが良くなる比率を考えてください」）: 取り崩し期の株・債券比率を債券 0〜100%（5% 刻み 21 点）× 国保 3 経路 × μ3/4/5% で全探索。バランス＝足切り（50 年枯渇 μ3 ≤1%・初期 10 年 10%点 ≥W0 の 60%・最大 DD90%点 ≤75%・削減年 ≤35%）を満たす比率のうち、50 年後の元本 10%点の最大後悔（9 シナリオ）が最小のもの。結果は **株 65%／債券 35%**（最適帯 株 60〜65%／債券 35〜40%）。現行の 60/40 は帯の内（最大後悔 15.9% 対 13.8%）、80/20 は帯の外（38.6%）。決め方を変えても債券 30〜45%、リバランスを両方向にすると 45%。`REC` と既存の結果ファイルは不変（`portfolio_mc.simulate` に後方互換の `rebal_mode` を 1 つ追加）。新ファイル: `finance/allocation_v72.py`・`allocation_v72_{results,summary}.csv`・`allocation_v72_tables.md`・`docs/finance_allocation_v72.md`・PNG 2 枚。試験は `python3 -m pytest finance/test_allocation_v72.py -q`。

**v7.1**（施主指示「大人2人は40代、子は小学生で再計算して」「債券比率を半分にして比較」）: 国保・年金を世帯（大人 45 歳×2・子 9 歳）の年次経路で再計算。初年度 楽観 64.3／中 114.1／悲観 155.0 万円（旧 130）、S0 推奨・R3 の 50 年枯渇 μ3/4/5% は 中 0.3／0.1／0.0%（旧 0.7／0.3／0.1）。債券 20%（株 80%）は 50 年枯渇が 2.0／0.8／0.3% と 6〜8 倍で、枯渇・下振れでは 60/40 が有利。旧 130 の既定と既存の結果ファイルは不変。新ファイル: `finance/household_v71.py`・`household_v71_{paths,results}.csv`・`household_v71_tables.md`・`docs/finance_household_v71.md`・PNG 3 枚。試験は `python3 -m pytest finance/test_household_v71.py -q`。

**v7.0**（施主指示「各室のコンセントを標準の 2.5 倍に。たこ足配線を未然に防ぐ」）: 標準＝内線規程 JEAC 8001 資料 3605-10 の推奨個数（一般用。現行設計には定義がなかった）。24 室で標準 68 個 → **180 個（360 口、1F 89・2F 91）**、室ごとに ×2.5 を切り上げ。専用（IH・冷蔵庫・食洗機・洗濯機・便座ほか）22 か所・24 回路は別計上。全数 接地極付・シャッター付き・床コンセントなし、家具の起点 33 か所・LAN 口の隣に電源。一般 28 回路（ELB 6）・配線 702.8m・最大電圧降下 3.11V、契約 12kVA・S66 は不変。E-08〜E-10・`dist/export/csv/receptacles.csv` を追加。LEGAL 162 行（適合 113・要確認 45・対象外 4・不適合 0）。工事費の増加は約 183 万円（finance は不変）。間取りは v6.9 のまま（`building.layout` は v6.9。v7.0 は設備の版で `spec.yaml` の `receptacles.version`）。**3D・CG・IFC は stale（v7.0）。** 実装は `src/receptacles.py`・`src/receptacle_sheets.py`（v6.9 の凍結文脈は `src/history_v69.py`）。ブリーフ 76 章。試験は `python3 -m pytest tests/test_v70.py -q`。

**v6.9**（施主の微調整案）は主寝室（1F）・居室D（2F）を 4,300×3,350＝**14.405m²（8.89 畳）**に広げ、トイレ（手洗い付）を Y3 の RC と東の外壁の入隅（南東）の 2,650×1,350＝**3.5775m²**（1F・2F 同じ矩形。便器は東の外壁に背、扉は内開き・非常解錠）へ移しました。トイレ↔寝室は遮音二重壁 D-60（t300・中空なし）で 300mm、PS-T は南東の RC 入隅（寝室まで 1,250mm）。v6.8 の通路（トイレ前）・収納（主寝室）・収納（居室D）は廃止し、置き家具のワードローブ 2 台（各 0.6×1.8m）で代替。あわせて PS（DS-1）の点検扉と収納（PS 東）の扉が幅 500 の収納の中で向かい合って開き **0.199m²／階 重なっていた**ため、収納の扉を廊下側への外開き・点検扉を 300＋300 の両開きに是正し（重なり 0・壁当たり 0）、LEGAL に開き戸の軌跡の行を追加しました。LEGAL は 158 行（適合 110・要確認 44・対象外 4・不適合 0）。余剰スペース（9m² 単位）は 0 単位＋0.00m²。RC・延床・偏心率・壁量・finance は不変（非耐力 LGS のみの変更）。**3D・CG・IFC は再生成できず stale。** 実装は `src/layout_v69.py`（v6.8 は `src/layout_v68.py`、凍結文脈は `src/history_v68.py`）。

**v6.8** はトイレ（手洗い付）を東列の北端（奥）へ移し（1F・2F とも 1,500×2,350＝**3.525m²**・便器は北の外壁 RC に背）、手前に通路（トイレ前）900×1,450 と、主寝室・居室D の入口脇のクローゼット（収納（主寝室）**1.02m²**・収納（居室D）**1.16m²**）を置きました。収納（トイレ北）は 1F・2F とも撤去し、遮音二重壁の中空は GW 充填の D-60（t300／t400）にして抹消、PS-T は北西の RC 入隅へ移設（SL-P15・SF-3 新設）、FH-3 はトイレの床へ。余剰スペースは 9m² 単位で集計し 1F・2F・計とも **0 単位＋0.00m²**。居室・RC・延床・偏心率・壁量・ライフライン S66・finance は不変。**3D・CG・IFC は再生成できず stale。** v6.7 案は却下のため欠番。実装は `src/layout_v68.py`（v6.6 は `layout_v66.py`、凍結文脈は `src/history_v66.py`）。

**v6.6** は 2F の図書室と東に接する未割当（2F 南西）を 1 室の図書室に統合しました（**18.85m²（11.64 畳）**。撤去したのは非耐力の LGS D-50 だけで RC は触らず、延床・建蔽・容積・偏心率・壁量は不変）。AP は AP2-1・AP2-2 を AP2-1 に統合して **14 台**（1F 7・2F 7）。標準運用は AR（ルール運用）に切替え、新しい標準 **S66** のライフライン計は **566,209 円/年**・(D−計)÷13 は **233,369 円/月**（AI 管理は参考の将来オプション）。LEGAL 156 行・不適合 0・要確認 44。3D・CG は環境の制約で再生成できず stale（ブリーフ 73 章。v6.1〜v6.5 の間取りは `src/layout_v61.py`・`House(root, layout="v6.1")`）。

**v6.1** は v6.0 スタディの W1 を本番にしました（壁芯 **12.70×12.30m**・延床 **312.42m²**（v5.6 比 −72.51）・建築面積 170.57m²・建ぺい率 37.04%・容積率 67.84%）。LD 15.86／キッチン 20.02／ジム 27.63（17 畳）／シアター 22.47／機械室 10.79。偏心率 最大 0.1002（1F X。偏心対策で LDK 南窓 2,100→1,800・ジム南高窓 2,000→1,500 に縮小）、壁率 17.99〜29.06、UA 0.2483（熱橋込み）、ηAC 0.842、BEI 0.3670。S0 は **17.19×26.79m＝460.52m²**。S0 の X は 30,986 万円（v5.6 35,792）、30 年総額 41,909 万円。LEGAL 155 行・不適合 0・要確認 43。実装は [`src/layout_v61.py`](src/layout_v61.py)（RC_LINES・PIT_CELLS）、v5.6 の定義は `docs/history/layout_v56.json`。詳細はブリーフ 68 章。
**3D（GLB・OBJ・3D DXF・IFC）・マスター .blend・CG は本環境で再生成できず、v5.6 のまま（stale）です。** trimesh（三角分割）・ifcopenshell・bpy のある環境で `python3 src/build.py` を実行してください。2D 図面（PDF・DXF・PNG）は再生成済みです。

## 敷地（v5.6: 標準仮定敷地 S0）
| 項目 | 値 |
|---|---|
| 敷地 | **17.19×26.79m＝460.52m²**（v6.1。v5.6 は 18.59×28.14m＝523.12m²。平坦・整形・所在不定。建物の外装面から 西・北・東 2.0m、南（門の辺）12.0m） |
| データ | [`data/site_generic.json`](data/site_generic.json)（[`tools/make_site_generic.py`](tools/make_site_generic.py) が `spec.yaml` の `site.generic` から生成。道路・水路・等高線なし、仮想隣家 4 棟） |
| 外構（4 系統のみ） | ① 2.2m RC 壁（塀、延長 78.33m） ② 3 台用ソーラーカーポート（W8.8×D6.1m、PV 10.2kWp） ③ 門（人用 W1.2／車用 W8.4、門の辺から 1.5m 後退）と塀 ④ 塀の外のゴミ収集庫（W1.6×D0.8×H1.2）。屋外蓄電池 OB-1 は別の屋外設備 |
| 廃案（旧定義: [`docs/history/site_v55.json`](docs/history/site_v55.json)） | パーゴラ・菜園・貯留槽・透水舗装・目隠し壁・道路・水路・がけ・寄付地 |

**v5.6** は建物（外形・室・構造・偏心率 0.070・UA 0.2474）を変えず、敷地と外構だけを置き換えました。LEGAL 155 行・不適合 0・要確認 42。2D 図面は再生成済み（A-02Y 歩行者専用道路は廃止）、**3D（GLB・IFC など）と CG は環境の制約で再生成しておらず stale**。詳細はブリーフ 63 章。

## 間取り（v5.5・屋外蓄電池 42kWh・停電 2 日・外形 14.10×13.65m）
**v5.5** は室・外形・延床を変えず（壁芯 14.10×13.65m・延床 **384.93m²**・建築面積 206.82m²、偏心率 最大 0.070・UA 0.2474）、屋外蓄電池 **OB-1 を 16kWh→42kWh**（21kWh 級×2・カーポート東脇・架台で下端 FGL+1,200・ハイブリッド PCS 9.9kW・停電予約 21kWh・気象警報連動）に変えました。日照（西の庭のパーゴラ）に頼れない前提で、設計根拠をカーポート PV（10.2kWp）だけにし、日射ゼロの D モード（最低限の生活 10.5kWh/日）で**寿命末期・低温でも 48.4h（2 日）**（新品 72.5h／末期 51.7h、予告なしの停電は予約分だけで 29.4h）、12 月の曇天続きで約 3.1 日です。**注意: 依頼の「縮減」は v5.2 の 200kWh・停電 7 日に対するもので、v5.4 の 16kWh からは容量・費用とも増えます**（+26kWh、X（中×中）A-W 31,979→**32,441 万円**・A-S 32,117→32,579 = **+462**、蓄電池の交換費を 18 年ごとの積立（年 36.7 万円）として資産計画に追加、30 年総額 A-W 44,670、推奨・R3 の 50 年枯渇 μ3／4／5% 1.2／0.5／0.2%）。v5.4 の欠陥（浸水対策なし・蓄電 PCS 5.9kW＜カーポート PCS 9.5kW・予告なし停電で使える量が初日固定分未満）も直しました。LEGAL 167 行・不適合 0。部屋定義は [`src/layout_v55.py`](src/layout_v55.py)、旧定義は [`docs/history/layout_v54.json`](docs/history/layout_v54.json)（v5.2 は [`layout_v52.json`](docs/history/layout_v52.json)）。2D 図面は再生成済み、**3D と CG は環境の制約で再生成しておらず stale**（OB-1 は 3D に含めないので形の差はなし）。詳細・3 案比較（42／16／28kWh）はブリーフ 62 章。

### 以前の間取り（v5.4）
**v5.4** は v5.2 から蓄電室を撤去し、未割当（1F 東）と 1 室（**13.23m²**）に統合しました。外形（壁芯 14.10×13.65m）・延床 **384.93m²**・建築面積 206.82m² は v5.2 と同じです（100mm 刻みの総当たりで蓄電室は律速でないことを確認）。蓄電は屋外の **OB-1（LFP 16kWh 級）** と、排煙の予備電源 **MC-9**（2F 機械室の壁掛け）に替えました。土地＋建物 X（中×中）は A-W 34,699→**31,979 万円**・A-S 34,837→32,117（−2,720）、推奨・R3 の 50 年枯渇 0.8／0.3／0.1%。偏心率は各階各方向 最大 0.070（≦0.13）、熱橋込み UA 0.2474（＜0.26）、LEGAL 165 行・不適合 0。余剰面積（25m² 刻み）は 1F 0 単位＋13.23m²・2F 1 単位＋10.42m²・計 1 単位＋23.65m²。部屋定義は v5.5 で `src/layout_v55.py` に改名（v5.4 の定義は [`docs/history/layout_v54.json`](docs/history/layout_v54.json)）。**3D（GLB・IFC など）と CG は環境の制約で再生成しておらず stale**（`dist/render/` の render_log に記録）。詳細はブリーフ 61 章。

**v5.4 スタディ**: v5.3 の 4 案を蓄電室なしで再計算（P1′ だけ 347.40 m² に縮む。P4 は組み立て不可）→ [`docs/study/v54_nobattery.md`](docs/study/v54_nobattery.md)（`python3 study/v54.py`）。

**v5.7 スタディ**: 蓄電室なしで間取りを組み直した矩形 4 案（最小 Q1 延床 351.78 m²・S0 の X 3.38 億（v5.6 比 −2,023 万円）、間口維持 Q2・シアター縦長 Q3・階段中央 Q4、参考に凹 QA・±10% 超 QB）→ [`docs/study/v57_patterns.md`](docs/study/v57_patterns.md)（`python3 study/v57.py`）。本番は v5.6 のまま。

**v5.8 スタディ**: 玄関→階段の廊下だけ 1.1m・他は 1.0m、1F 居室1 撤去・主寝室 6.0 畳で組み直した矩形 4 案（最小 U1 延床 346.86 m²・S0 の X 3.34 億（v5.7 Q1 比 −342 万円・v5.6 比 −2,365 万円）、主寝室位置維持 U2・シアター縦長 U3・階段中央 U4、参考に凹 UA・±10% 超 UB）→ [`docs/study/v58_patterns.md`](docs/study/v58_patterns.md)（`python3 study/v58.py`）。本番は v5.6 のまま。

**v5.9 スタディ**: ジムを 17 畳（27.54 m²±0.1 畳、収納なし）に縮めて v5.8 の族を総当たりし直した矩形 4 案（V1〜V4、参考に凹 VA・±10% 超 VB）。外形・延床・費用は v5.8 と同じ（南の行の奥行は LDK が決め、最小案は延床 −10% の下限に既に近い）。浮いた床は 1F の未割当（1F 東、廊下から入る）に。機器は 8 点中 6 点（レッグプレス・クロストレーナーを削減）→ [`docs/study/v59_patterns.md`](docs/study/v59_patterns.md)（`python3 study/v59.py`）。本番は v5.6 のまま。

**v6.0 スタディ**: 東西幅を v5.6 比 −15%（11,985 mm）まで許し（南北は −10%、延床の下限は軸の下限の積 294.47 m²）、東列縮小＋シアター全幅・2.5 列（中央の半列化）・2F 居室C の西列北移設の新しい族で再探索した矩形 4 案（W1〜W4、参考に凹 WA・南北 −15% の WB）。延床 312〜327 m²（v5.9 V1 比 −20〜−34 m²）、東西幅は 12,500 が下限（−15% には届かない。律速は西列 ≧5,200 など）。新しい課題は 2.5 列の 1F X 偏心率 0.129〜0.130（上限 0.13 ぎりぎり）。ジム 17 畳は全 6 案で必須 5 点＋ラットプル・ロー（レッグプレス・クロストレーナーは削減）→ [`docs/study/v60_patterns.md`](docs/study/v60_patterns.md)（`python3 study/v60.py`）。本番は v5.6 のまま。

### 以前の間取り（v5.2）
**v5.2** は壁芯 **14.10×13.65m**（外寸 14.59×14.14m）・延床 **384.93m²**（v5.1 401.76m² 比 −16.83m²）・建築面積 206.82m²（v5.1 215.85m²）です。LD 21.16・キッチン 17.71・浴室 8.05・主寝室 8.16・居室1 8.16・ジム 32.40・玄関ホール 6.465m²（玄関比 7.77%）に縮小しました。偏心率は各階各方向 最大 0.070（≦0.13）、熱橋込み UA 0.2474（＜0.26）、LEGAL 165 行・不適合 0。余剰面積（25m² 刻み）は 1F 0 単位＋8.51m²・2F 1 単位＋10.42m²・計 1 単位＋18.93m²。部屋定義は [`docs/history/layout_v52.json`](docs/history/layout_v52.json)（v5.4 で `src/layout_v54.py` に置換）、旧定義は [`docs/history/layout_v51.json`](docs/history/layout_v51.json)、詳細はブリーフ 59 章。GLB・IFC・OBJ・.blend などの 3D 出力と CG 画像は v5.2 では再生成していません（stale）。

**v5.3 スタディ**: 外形 ±10% で再構成した 4 案（最安 P1 延床 348.34 m²・X 3.24 億、推奨 P2 351.78 m²・3.25 億）を [`docs/study/v53_patterns.md`](docs/study/v53_patterns.md) に。本番の配置は v5.2 のまま。

### 以前の間取り（v5.1）

**v5.1** は壁芯 **14.40×13.95m**（外寸 14.89×14.44m）の長方形・延床 **401.76m²**（v5.0 444.31m² 比 −42.55m²＝−9.6%）です。シアターは 20.5 畳から **14 畳（22.56m²・13.93 畳）**、階段は 2 か所から **1 か所（E-N、各 flight 有効 1,200・踊場 1,350）**、階段下は **階段下収納（天井高 1.0〜1.6m の部分 4.28m²・6.20m³）** に。外形は 100mm 刻みの総当たり（222,264 通り）で全要件を満たす最小を採りました。偏心率は各階各方向 最大 0.073（≦0.13）、熱橋込み UA 0.2475（＜0.26）、LEGAL 164 行・不適合 0。余剰面積（25m² 刻み）は 1F 0 単位＋0.00m²・2F 1 単位＋19.31m²・計 1 単位＋19.31m²。旧定義は [`docs/history/layout_v51.json`](docs/history/layout_v51.json)、さらに前は [`docs/history/layout_v50.json`](docs/history/layout_v50.json)（v5.0）・[`docs/history/layout_v447.json`](docs/history/layout_v447.json)（v4.47）、詳細はブリーフ 58 章。下の CG 画像・`docs/cg_*.jpg`・`preview_3d.png` は **v5.0 以前の画像**（v5.1 では撮り直していない＝stale）です。

## 間取り（v3.1・旧）
回遊動線（1階2ルート・2階2ルート、階段2か所）、家事動線（キッチン→パントリー→ランドリー→ファミリークローゼット、同じ階（1階）の隣のファミリークローゼットへ。v4.28 で2階のファミクロは廃止し居室E に）、防音ゾーニング（ジム1階・シアター2階を南東に上下で集約し、機械室・前室・WIC を緩衝帯にする）を優先して計画。ジムは 45.7m²（従前の1.32倍）。詳細はブリーフ v3 第9章。

v3.2: 2階も全窓 FIX ＋機械排煙（開口部・排煙計画は A-10）。ジムは外部扉を廃止して FIX 高窓（防犯合わせガラス）に変更し、搬入は玄関から（二重框を上がってホールで右折し、遮音ドアからジムへ。段差解消機・SIC なし）。ジムの機器は商業ジム相当を想定。太陽光は駐車場のカーポートのみで、屋根には設置しない。

v4（B案）: 内寸18.0m角（壁芯 6.125／6.0／6.125）。冷暖房負荷・耐震性・必要発電量の概算（M-01・S-03）を追加し、全室 通年の室内環境目標（湿度55〜60%、夏25〜26℃、冬20〜21℃）で負荷を算定。太陽光は本館と分離した日よけ付き菜園（ソーラーパーゴラ 180m²、約27kWp）に設置し、3台用ソーラーカーポートを併設し、パーゴラの被覆率と影による損失を補う（合計 約37kWp）。玄関は本館から独立した自立壁1枚（L4.4m・H2.7m）で南側道路から隠し（視線判定 0/17 地点）、出2.0mの庇を設ける。東西は開放。

v4.4: 建物・外構を南側道路に平行・直交させた（真東西から12.3°回転）。日射取得・発電量を方位別に再計算した（M-02）。
v4.5: 全窓を樹脂サッシ＋Low-E トリプルガラスに統一し、紫外線対策（UVカット合わせガラス・南東西の外付け電動ブラインド）を追加した（M-03）。
v4.6: インテリアを「安全」「清掃・メンテナンスが簡易」で統一（I-01 内装設計方針・I-02 内装仕上表）。階段まわりをすき間のない手すり壁とし、外付けの日よけを羽根のない ZIP スクリーンに変更した。
v4.7: 家具は突っ張り式（RC 壁に固定しない）、床清掃は掃除ロボット、タンク式便器。スクリーン・照明・空調・ロボットを bot から操作できる制御（E-02）、調光・調色 LED、Wi-Fi 電波計画（E-01）、外構の防虫計画（E-03）を追加した。
v4.8: 南側の門を4m 後退し、門の外・両門扉の中間に道路から見えないゴミ収集ボックス（L形の目隠し壁）を設けた（A-02D）。カーポートを8m 北へ移した。
v4.9: 菜園まわりの透水設備（旧 浸透トレンチ・通路）を全て Dotcon+ にした（約324m²、合計 約496m²）。
v4.10: ゴミ収集ボックスを門の外の西の角へ移し、人用門扉を東へ。勝手口を廃止。車両盗難対策（電動門扉・昇降ボラード・前向き駐車・電波遮断キーボックス・赤外線カメラ）を追加した。
v4.11: ゴミ収集ボックスを南へ寄せ、袖壁を 1.5m→0.6m に短縮（南東の角から一部がわずかに見えるのは了承）。
v4.12: 強盗（闇バイト型）対策を強化（S-04）: 門のインターホン・貫通型宅配ボックス、忍び返し、全窓 CP、玄関 CP 防犯扉、非常ボタン・機械警備・LTE、2階 WIC を避難室に。
v4.13: Blueprint 型の暮らしに対応（M-04）: 寝室1部屋1人・CO2 800ppm 以下の需要制御換気、完全遮光・室ごとの温度設定、浄水、日なたのプランター菜園（脚付きで床を傷めない）。
v4.14: 施主の再配置図で敷地境界・塀を北と東で内側へ寄せ、北東の角を除外（約2,630m²）。Dotcon+ を再配置図の位置に（約838m²）。
v4.15: 外装色（ベース `#F5EFE3`・アソート `#4F5B2A`・アクセント `#B8892D`、いずれも仮定）、塀（`#FFF8F0`〜`#ECE7D1` の範囲で5段階）・Dotcon+ `#D8C9A8` の色、指定のない面はコンクリート（地面は透水性コンクリート・要施主確認）。外観CG 7カット（`dist/render/`）と、仕上表 I-02・立面図 A-06 への反映。ブリーフ25章。
v4.20: 総合配置・外構統合図 A-02X を追加（A3横1枚。建物1階切断と外構・雨水・外構照明・がけ2H範囲・敷地境界からの離れを1枚に統合し、小物は番号引出し＋番号表。A-01・A-02・A-02D は変更なし）。用紙・縮尺は仕様の 1:250 では敷地南東（門・ボラード）が表題欄にかかるため 1:300 とした。表紙の図面リストは2段組に変更。植栽は未計画、給水・汚水の引込位置は協議後に追記。
v4.21: 塀の北辺・東辺を施主の赤線（概算・要確認 ±0.7m）に修正し、道路・歩道を #333333 で描画、Dotcon+ を内側へ（約828m²）、植栽・給排水（仮置き）を A-02X・A-02 に追加。CG は未反映（ブリーフ29章）。
v4.22: 塀の外面を新しい敷地境界（2,426.42m²）とし、塀外の帯 約203m² を市へ割譲し歩行者専用道路とする提案を反映（寄付・道路認定は要確認）。A-02Y「歩行者専用道路 舗装要件（提案）」を追加（ブリーフ30章）。
v4.23: ライフライン別紙 A-02Z（配置・経路図）・A-02Z2（基準表・系統図）を追加。1階ジム北東角に蓄電室（200kWh 級・理論上1週間、防災モード）、ソーラーパーゴラ南に塀から1.3m の拡張予約ゾーン（272.5m²、拡張後 約78kWp）、雨水貯留槽をがけ2H範囲の外（パーゴラの下）へ移設し密閉・防虫網を明記。条項は確信のあるものだけ、他は要確認・推定（ブリーフ31章）。CG・3D は不変。
v4.24: ジムを玄関ホール側へ拡張。ホール東側 1.4m を LGS 遮音二重壁で仕切りジム拡張部（5.5m²）に。ジム合計 51.7m²（本体46.3＋拡張部）、ホール 4.25m 幅・15.3m²、RC 耐力壁・壁量・偏心率は不変（ブリーフ32章）。
v4.27: 施主の書き込み（images/7.png）に対応。ジムの南・東の外壁を室内側へ t300（+50。LDK 並み、外形不変、偏心 0.108/0.040、有効面積 46.44m²）、ホール側の扉を u4,550〜5,750 W1,200 Ts-45（蝶番北）へ、室内窓 IW-1 は玄関入口側 u1,000〜2,415 へ再配置（遮音 50.9dB）。要確認: 外壁の太さ・扉の幅と蝶番・IW-1・X3 南の壁（ブリーフ35章）。
v4.35: LDK のテーブルを北へ 1,900（配膳 5.63→3.73m）、Y2 西端の袖壁を 1,675→875 に短縮して開口を W4,800 に（壁量 15.8cm/㎡・偏心 0.113 で適合、玄関ホール側は変更なし）。1F の CG 11 カットを撮り直し。要確認はブリーフ 43 章
v4.36: キッチンを L 字に（東カウンター KB-C2 新設・冷蔵庫を北西へ・アイランド W2,400）、テーブルをキッチンの南へ（配膳 3.73→1.20m）、鉢→収納 L-K2、窓台→収納、L 字窓を撤回し南西角を RC に（南窓 W2,100、採光 1.22 倍・偏心 X0.061/Y0.107）、LDK・キッチンの通路 ≧1.2m の検査（KO.passages）。1F の CG 16 カットを撮り直し（撮っていない C06・R1-04・Z1-21a/b・Z1-22b は render_log に stale_since: v4.36）。要確認 Q1〜Q9 はブリーフ 44 章
v4.37: LDK の西窓 AW-LW を追加（X1 u1,225〜3,325・W2,100、採光 1.22→2.44 倍・偏心 1階Y 0.107→0.071、角の RC 壁は西 1,100 を残す）、1 階の収納を追加（L-K2 を D825 に、L-K3＝GD-1 の戸袋付き、ホール・階段1 東の H-S3、階段下の H-S4・R-S1、+8.7m³・+28%）、窓辺の収納 C2 の吹出しを西窓の前に復活。1F の CG 15 カットを撮り直し（撮っていない I03・Z1-11b・Z1-12a・Z1-13a・Z1-21a・R1-02・R1-12・C02 は render_log に stale_since: v4.37）。要確認 Q1〜Q10 はブリーフ 45 章
v4.38: 45 章の要確認 Q1〜Q10 に施主回答。西窓 AW-LW を構造優先で u1,900〜4,000 へ（角の西の RC 壁 1,100→1,775、壁量・偏心は不変）、LDK の 2 窓を Low-E クアッド（Uw0.65）にして窓辺の収納 C1・C2 の吹出しを廃止（結露は ZIP なしでも 15.0℃）、新設収納の扉・棚・人感 LED・階段下の不燃内装を決定、H-S3 の台輪 H350 に足元灯を回して X3 沿いの切れ目を解消（1 階 25.1m）。CG 7 カットを撮り直し（I01・I02・I14・Z1-12b・R1-01_ld・R1-04・T1_plan_1F）。詳細はブリーフ 46 章
v4.39: 施主指示で太陽光を全量自家消費に（売電しない・逆潮流なしの低圧連系。受電点 CT と RPR で PCS を負荷追従制御）。余剰は給湯の昼沸き上げ・暖房期の躯体蓄熱・蓄電池（停電 7 日の予約より上）へ回し、残りは出力抑制。年間 自家消費 約 15,000kWh（38.6%）・出力抑制 約 23,300kWh・買電 約 6,100kWh（M-01）。PV の PCS を 29.5kW に絞り蓄電 PCS 20kW と合計 49.5kW。パネル・外観・CG は不変。固定資産税の評価書を償却資産の対象外見込みに更新。詳細はブリーフ 47 章
v4.40: 長期優良住宅の不足 4 点を設計に反映。(1) 構造特記に W/C 50% 以下・最小かぶり（ロ）欄・設計かぶり＋10（S-05）、(2) 給水を Dotcon+ の下から外す（量水器を門の塀の外面 x11,600 へ、アプローチと駐車場の間に管路帯・横断 1 か所はさや管。駐車場の西端 12,800・菜園を東へ 700）、(3) 汚水を基礎立上り（GL+100）から出す（延長 約32m・最終桝 約GL−320）、(4) 床下ピットに人通口 12・床点検口 3（外の防水扉は廃止）、天井点検口 3・PS 3・掃除口 8（S-06・A-03M・M-05）。熱橋込み UA 0.238・ηAC 0.53・BEI 概算 0.31（M-06）、維持保全計画 30 年 約4,920万円（M-07・`docs/maintenance_plan.md`）。LEGAL 149 行。内観 CG は点検口が見える室のうち変化した 4 カット（R1-07・R1-13・T1_plan_1F・I10）だけ撮り直し（外観は v4.39 以前の外構のまま）。詳細はブリーフ 48 章
v4.44: 通り芯を両方向とも 3 等分（5.425／5.40／5.425。壁芯 16.25m 角・外寸 16.74m・延べ 528.13m² は不変）。LDK 26.01＋キッチン 27.95＝53.96m²（33.3 畳）、居室A〜D・主寝室は v4.43 +1 畳（11.21／10.97／10.59／10.39／11.32m²、6.4〜7.0 畳）。2F の書庫・シャワー・脱衣所・リネン庫・WIC（主寝室）と 1F の収納（洗面）を撤去、廊下はすべて内法 1,100、ランドリーと洗面・脱衣は X2 の扉で隣接。2F に多目的室・多目的ホール・収納（約 39m²）。シアター・図書室・ジム・キッチンは Y2・Y3 の大開口（壁梁）を跨ぐ。LEGAL 148 行・不適合 0・要確認 38。壁量 1F X 19.19・Y 18.33／2F X 16.67・Y 21.43、偏心率 最大 0.107、UA（熱橋込み）0.2448・ηAC 0.615・BEI 0.3247。図面・IFC・GLB・docs・マスター .blend を再生成、CG は撮り直さず全カットを stale_since v4.44 で記録。ブリーフ 52 章に差異と要確認 Q1〜Q10。
v4.47: 機械室を 2F 東（旧 未割当（2F 東）10.04m²）へ移し、1F の旧機械室を未割当（1F 北東 5.85m²）に。蓄電室は 1F のまま。余剰面積（25m² 単位）は 1F 12.01m²＝0 単位＋12.01、2F 45.16m²＝1 単位＋20.16、計 57.17m²＝2 単位＋7.17。偏心率は重心を荷重の図心に直し、1F 主寝室の窓を東→北、2F Y3 の開口を RC で閉じ扉 W1,000 にして 1F X 0.0094・Y 0.0865、2F X 0.0493・Y 0.0324（全 ≦0.10）。LEGAL 152 行・不適合 0。CG は撮り直さず stale（v4.47）。詳細はブリーフ 55 章。
v4.46: 施主の書き込み（A-03・A-04）に寄せる。1F 北東に主寝室＋居室A（各 6.2 畳）、機械室（1 室 5.85m²）と蓄電室（4.30m²）をジム北端へ、ランドリーの南に廊下。2F は図書室を南西へ（26.78m²）、北東に居室C・E、トイレを中央の 1 か所へ、北西は居室B。居室・主寝室は 6〜8畳（9.72〜12.96m²）で寝室 6 室（過去の 5 室と 1 室違う）。余剰面積（未割当）は 1F 6.16m²＝0 単位＋6.16、2F 55.20m²＝2 単位＋5.20、計 61.36m²＝2 単位＋11.36（25m² 単位）。外形・延べ 528.13m² は不変。CG は撮り直さず stale（v4.46）: C01〜C06・I09・I11・T1・Z2 全カット・Z1-13/23/31/32/33（撤去室のカット R1-09・R2-18・R2-19 は削除）。詳細はブリーフ 54 章。

v4.45: 1F トイレを 1 か所に（機械室側 6.05m² を撤去）、LDK＋キッチン 45.42m²（28.03 畳）、LDK↔キッチンの接続開口 1,600→4,300（2.69 倍）、2F 多目的室・多目的ホールを撤去して未割当 5 室（計 29.24m²）。外形 16.25m 角・延べ 528.13m² は不変。CG は撮り直さず stale（v4.45）: I01・I02・I03・I14、R1-01_ld、T1、Z1-11a/b・Z1-12a/b・Z1-22a・Z1-33a・Z2-13a/b・Z2-23a。詳細はブリーフ 53 章。

v4.43: 外形をさらに X・Y 各 −1m（壁芯 17.25→16.25m 角、外寸 16.74m、延べ 595.13→528.13m²、−11.3%）。通り芯 X 5.90／4.45／5.90・Y 6.125／6.0／4.125。固定の部屋（ジム・シアター・LDK・キッチン・図書室・前室・WIC（主寝室）・機械室・水廻り・ランドリー）は面積 −3.9% 以内、玄関・ホール 81.5%。1F の寝室「居室A」を 2F へ移し 2F に寝室 5 室（居室A 9.59・B 9.35・C 8.77・D 8.77・主寝室 9.70m²、5.4〜6.0 畳）、書庫は南西の 7.36m²（4.55 畳）。1F に寝室はなくなる（要確認 Q1）。階段1 の幅 1,150→950。LEGAL 不適合 0・要確認 42。熱橋込み UA 0.2412・ηAC 0.542・BEI 0.324。CG は撮り直さず、全カット（外観・内装 I・R・T・Z）を render_log に status stale・stale_since v4.43 で記録（docs/cg_*.jpg・preview_3d.png は v4.42 以前の外形のまま。要再撮影）。マスター .blend は src/build.py --blend-only で再生成。詳細はブリーフ 51 章。

v4.42: 寝室を主寝室を含め 5 室に（2F 北西の居室E と収納を一体化して書庫 18.40m²・非居室、西窓 AW-9 廃止）。外形・延床 595.13m² は不変、玄関の 80% 許容は使わず。LEGAL 不適合 0・要確認 40。UA 0.2392・ηAC 0.531・BEI 0.3165。bpy 環境がなく CG は未撮影（R2-13_archive・Z2-13a/b は render_log に stale_since v4.42、docs/cg_T2.jpg・cg_rooms_2F.jpg・cg_zones_2F.jpg と西面外観は旧のまま）。詳細はブリーフ 50 章。

v4.41: 寝室（居室A〜E・主寝室）を 4.5〜6畳（7.29〜9.72m²。実測 5.92〜5.99畳）にし、建物を X・Y 各 −1m（壁芯 18.25→17.25m 角、外寸 17.74m、延べ 666.12→595.13m²）。ジム・シアター・LDK・キッチン・図書室・前室・機械室は寸法不変。グリッド 6.125/5.0/6.125（東西）・6.125/6.0/5.125（南北）。敷地との対応は旧外形（frame_mm 18,250）で固定し敷地・外構・配管の座標は不変。LEGAL 不適合 0・要確認 39、壁量 1F 17.0/17.3・2F 19.9/19.2、偏心 ≦0.089、熱橋込み UA 0.240・ηAC 0.55・BEI 0.317。建築費は延床比例で約 −2,000〜−3,850 万円（【推定】）だが 3.5 億には届かない（ブリーフ 49 章）。CG: 撮り直し＝T1・T2、室 R 29 カット（R1-12・R1-18 は視点が取れず除外）、Z2-23a/b（新規）、I09・I11、外観 C02・C05（docs の cg_T1/T2/rooms/C02 を差し替え）。撮らず render_log に stale_since: v4.41 を記したのは C01・C01b・C03・C04・C06・I06・I07 と、位置を動かした Z カット（Z1-13/22/31/32/33・Z2-11/13/21/22/31/32/33）。docs/preview_3d.png は未更新。要確認 Q1〜Q11 はブリーフ 49 章
v4.28: 施主の書き込み（images/8.webp）に対応。2階のファミクロをなくして居室E（19.63m²・北窓 AW-9）＋収納に、脱衣所（奥行1.8m・7.02m²）・シャワー・トイレ（幅1.75m・6.04m²、戸の面を脱衣所と揃える）・北廊下（幅1.45m）を再配置、主寝室↔WIC の扉を撤去し WIC の扉を X3 へ移設。赤線は増し打ちではなく標準厚 t250 の RC 壁の位置・範囲（壁量 2F 18.34/18.83、偏心 0.015/0.028）。洗濯・乾燥は1階で完結し1階ファミクロへ収納。1・2階のすべての廊下・ホールの壁 床上300 に足元灯の連続ライン（遠藤照明 Linear 第一候補・仮定値・要確認。109区間 68m、死角43か所）。要確認 Q1〜Q7 はブリーフ36章・LEGAL_CHECK・A-04 注記。
v4.29: 内装の配色。施主の壁5色（W1〜W5）・床5色（F1〜F5）を室ごとに割り当て、明るい壁 IV1 #F5F1E6・IV2 #F3EEDD と天井 C2 #F6F5F1 を補完した。施主の命令により壁の 50〜70% はアイボリー・オフホワイト系（開口を引いた正味で全体 62.1%、各室 52〜67%）。暗い壁はアクセント壁・腰。動線室は角・戸口・階段口の 600 を明るくし、不足分は H1,400 以下の腰。蹴込み板 W5。照度は反射率で補正し全室が目標以上（光束は不変）。新図面 I-02B、ブリーフ37章。**内装CGは I01・I02・I03・I14 の4カットだけ新配色、I04〜I13 は旧配色のまま**。
v4.26: 施主の書き込み（images/6.webp）に対応。機械室（西・東）と蓄電室（4.7m²）はすべてジムに開口（扉1か所ずつ）、X3 の開口は W4,035（815〜4,850）でホール→機械室の扉は廃止（壁量 16.27・偏心 0.046）、機械室・蓄電室とジム機器の離隔 ≧800（最小 804mm、有効面積 47.0m²）。A-03 の拡大詳細は 1:75。要確認: X3 北端 4,850・機械室の扉の開き・蓄電室の扉位置（ブリーフ34章）。
v4.25: 施主の書き込み（images/5.webp）に対応。北東の居室（居室A）20.1m²・WIC 10.6m²、ジム 53.9m²（間仕切り x10,600 t200・室内窓・X3 開口 W4,835）、浴室壁 t200。壁量 15.8・偏心率 0.056。docs の CG 画像は旧計画のまま（ブリーフ33章）。
v4.19: 内装CGの見え方の改善（I01・I02・I03・I14 の 4 カットだけを 3/21 14:00 で描き直し。I04〜I13・外観は v4.17/v4.18 のまま）。窓ガラスを内装CG用の透過のみの材質に差し替え（外観は変えない）、窓外に遠景の木の帯とプランターを添景として追加、窓辺の台はオーク天板 t40＋巾木色の艶消し前面（床まで面一）。ブリーフ 28.9。
v4.18: 階高 3,400・天井高 2,800（階段 20 段）、キッチン（棚 FL+1,550 以下、パントリー撤去と目隠し収納 KS-W、通路 1.3m、施錠式ナイフケース）、LDK 南西の L 字コーナー大開口（窓 FL+700〜2,700・角の鋼柱・壁の増し打ち・結露判定・窓辺の台）、玄関から LDK 窓まで続く連続庇。ブリーフ28章。**CG は I01・I02・I03 と新設 I14（LDK の角窓）だけ描き直した。I04〜I13 と外観 C01〜C06 は v4.17 時点（階高 3,200・旧仕様）の画像のまま**（`dist/render/render_log.json`・`dist/render/interior/render_log.json` にも明記）。
v4.17: キッチン・パントリーの全露出（I-06）、玄関ホールの透明扉 GD-1・GD-2、主照明を直付ライン LED・埋込を弱い補助灯に再構成（E-04〜E-06、`src/lighting.py`）、階段の足元灯（踏面+300）。六角形照明は実在確認・試験のうえ不採用（`docs/cg_lighting_hex_vs_line.jpg`）。内装CG は13カット。
v4.16: 内装の仮置きと内装CG。リビングのチェアは「ペッパー スクールチェア チャコールブラウン」1脚だけ、テーブルは「マテリア ダイニングテーブル OSB 177.5cm ロの字脚」を仮置き（寸法・色は仮定、要施主確認）。ほかの家具・照明・仕上げの色は仕様者が決めた。家具配置図 I-03（1階）・I-04（2階）、家具表・内装色彩計画 I-05、内装CG 13カット（`dist/render/interior/`、代表: `docs/cg_I01_ldk_south.jpg`・`docs/cg_I02_ldk_kitchen_side.jpg`）。ブリーフ26章。家具は仮置き（後日差し替え）。

![内装CG（LDK）](docs/cg_I01_ldk_south.jpg)

## 生成物（`dist/`）
- `drawings.pdf`：A3 49 枚（v5.6）、`dxf/*.dxf`：CAD 用、`png/`：画像
  - A-00 表紙／A-01 配置図・求積図（座標求積）／A-02 外構・雨水排水計画図／A-02D 門まわり詳細図／A-02X 総合配置・外構統合図／A-03・04 平面図／A-05 屋根伏図／A-06 立面図／A-07 断面図（建物）／A-08 敷地断面図（地形・浸水）／A-09 建具表／A-10・11 法規チェックリスト／S-01 基礎伏図・耐力壁配置図（壁量）／S-02 RC塀・止水・透水舗装 詳細図／（v4.40）S-05 構造特記仕様書（W/C・かぶり）／S-06 床下ピット伏図（人通口・配管・掃除口）／A-03M 維持管理（点検口）計画図／M-05 給排水衛生 系統図／M-06 省エネ（長期優良: 熱橋込み外皮・ηAC・BEI 概算）／M-07 維持保全計画（30年）・資金計画（法規チェックの頁が 1 枚増え A-16）
- `model.glb`：3Dモデル。建物、RC塀、Dotcon+ 舗装、カーポート、周辺建物、地形を含む
- `render/*.png`：外観CG 7カット（v4.17 時点の画像。v4.18 では描き直していない）（C01 門まわり／C01b 南東角／C02 南東上空／C03 玄関／C04 パーゴラ／C05 東側道路／C06 夕景）。1920×1080（C01b は 1600×900）
- `model_interior.glb`：内装CG 用の3Dモデル（家具・天井・床仕上げ・内壁仕上げ・扉・照明器具を加えたもの。ビューアは従来どおり `model.glb`）
- `render/interior/zones/*.jpg`（v4.30）：内装CG 18区画×2方向の36カット（3/21 15:30・視点 FL+1,600・1280×720・注記帯つき JPEG）、`render_log_zones.json`、`sheets/`（区画ごとの2枚並べ18枚）。階ごとの3×3コンタクトシートは `render/interior/contact_zones_1F.jpg`・`contact_zones_2F.jpg`（`docs/cg_zones_1F.jpg`・`docs/cg_zones_2F.jpg` に同じもの）。定義は `data/interior_zones.yaml`、ブリーフ38章。
- `render/interior/T1_plan_1F.jpg`・`T2_plan_2F.jpg`（v4.34）：各階を天井面から真下に見下ろす 2 枚（正投影・北が上・FL+2,400 の水平断面・1600×1600＋注記帯。室名つきは `*_labels.jpg`）。`R1-01_ld.jpg` … `R2-19_master.jpg`：各室を壁に対し 25〜65° の斜めから撮った 37 枚（視点 FL+1,600・夏至 6/21 8:00・昼光 5,500K・1280×720）、`contact_rooms_1F.jpg`・`contact_rooms_2F.jpg`（4×5。`docs/cg_rooms_1F.jpg`・`docs/cg_rooms_2F.jpg`・`docs/cg_T1.jpg`・`docs/cg_T2.jpg` に縮小版）。定義は `data/interior_rooms.yaml`、記録は `render/render_log.json` の `rooms`、ブリーフ42章。
- `render/interior/*.png`：**I04〜I13 は参考（旧・v4.17）。** 内装CG 14カット（v4.19 で描き直したのは I01・I02（I02_ldk_kitchen_side に改名）・I03・I14 の 4 カット・3/21 14:00 のみ。ほかは v4.17 時点の画像のまま。I01 LDK／I02 LDK キッチン側／I03 キッチン／I04 玄関／I05 階段／I06 ジム／I07 シアター／I08 図書室／I09 主寝室／I10 洗面・浴室／I11 ランドリー）。1600×900＋注記の帯
- `LEGAL_CHECK.md`：法規チェック 103項目。不適合0、要確認15（用途地域・防火指定・採光補正係数・2階の排煙・構造計算など）
- v4.32: 館内 Wi-Fi の再計画（AP 16 台・上質な室は −55dBm 以上、水回りは −67dBm 程度に抑制。簡易モデルで RC の減衰誤差 ±5dB のため竣工時に実測調整）、有線 LAN 21 口・RC スリーブ SL-C・ラック配線、E-01 更新・E-07 新設、export に network 表・IFC の AP/LAN 口（ブリーフ40章。携帯電話の電波は抑えない）。
- `dist/dxf/E-08.dxf`〜`E-10.dxf`・`dist/export/csv/receptacles.csv`（v7.0）：コンセント配置図（1・2 階）・数量表・回路表・負荷の評価と、一般 180＋専用 22 行の一覧（`src/receptacles.py` が生成、ブリーフ 76 章）。なお `src/ap_plan.py` の「E-08・E-09」は図面セット外の AP 配置図の案
- `export/`（v4.31〜）：既製ソフトで操作できるデータ形式。IFC4（`kawazanyo_IFC4.ifc`）、OBJ+MTL（zip）、Blender のマスター（`kawazanyo_master.blend`。CG の撮影用）、FBX、USDZ、`schedules.xlsx`＋`csv/`、`site.geojson`＋`site.kml`、3D DXF（`model_3d.dxf`）、`manifest.json`。開き方・座標・制限は [`docs/export_howto.md`](docs/export_howto.md)、ブリーフ39章。図面ではないため表紙の図面リスト・`index.json` には載せない。再生成: `python3 src/build.py --export-only`（`--no-blend` で .blend・FBX・USDZ を省く。マスターだけなら `--blend-only`。bpy が必要）
- `finance/allocation_v72_{results,summary}.csv`・`finance/allocation_v72_tables.md`・`docs/finance_allocation_v72.md`・`docs/finance_allocation_v72_{metrics,balance}.png`（v7.2：債券比率の全探索と最適比率。`OMP_NUM_THREADS=1 python3 finance/allocation_v72.py --grid all --jobs 4`）
- `finance/household_v71_{paths,results}.csv`・`finance/household_v71_tables.md`・`docs/finance_household_v71.md`・`docs/finance_household_v71_{paths,cum,bond}.png`（v7.1：国保・年金の世帯年次経路と債券 40/20 の比較。`python3 finance/household_v71.py --grid all`）
- `finance/delay_v73_results.csv`・`finance/delay_v73_tables.md`・`docs/finance_delay_v73.md`・`docs/finance_delay_v73_{w0,risk}.png`（v7.3：購入を1年遅らせる4パターン×配分 60/40・80/20・100/0 の試算）
- `finance/cash_v74.py`・`finance/cash_v74_results.csv`・`finance/cash_v74_tables.md`・`docs/finance_cash_v74.md`・`docs/finance_cash_v74_{risk,balance}.png`（v7.4：株式100%＋生活防衛資金（現金）と 60/40・65/35・80/20・100/0 の比較）
- `docs/hvac_compare_v75.md`・`docs/hvac/v75_*.csv`・`docs/hvac_v75_{loads,cost,energy,mech_room}.png`（v7.5：個別空調＋ルール運転と全館空調の比較・室別負荷・機械室の見直し。`src/hvac_v75.py`）
- `docs/hvac_doors_v76.md`・`docs/hvac/v76_*.csv`・`docs/hvac_v76_{plan,cases,temps,sound}.png`（v7.6：扉の廃止と空調の簡略化の試算。`src/hvac_v76.py`）
- `docs/hvac_conditions_v77.md`・`docs/hvac/v77_*.csv`・`docs/hvac_v77_{compare,energy,temps,schedule,laundry}.png`（v7.7：室内条件・暮らし方・ランドリー機器での再計算。`src/hvac_v77.py`）
- `docs/laundry_v78.md`・`docs/laundry/v78_*.csv`・`docs/laundry_v78_{plan,hvac}.png`（v7.8：ランドリーと収納（脱衣）の統合の試算。`src/laundry_v78.py`）
- `docs/laundry_v79.md`・`docs/laundry/v79_*.csv`・`docs/laundry_v79_{plan,options}.png`（v7.9：物干し 2 本で通路を確保・スロップシンクを乾燥機の横へ。`src/laundry_v79.py`）
- `docs/pv_walkway_v80.md`・`docs/pv_walkway/v80_*.csv`・`docs/pv_walkway_v80_{plan,monthly,balance}.png`（v8.0：ソーラーカーポートを人の通路まで延長したときの発電量。`src/pv_walkway_v80.py`）
- `docs/pv_carport_v81.md`・`docs/pv_carport/v81_*.csv`・`docs/pv_carport_v81_{plan,monthly,balance,breakeven}.png`（v8.1：赤枠のソーラーカーポートと売電・蓄電の比較。`src/pv_carport_v81.py`）
- `docs/pv_plan_v82.md`・`docs/pv_plan/v82_*.csv`・`docs/pv_plan_v82_{site,finance}.png`（v8.2：C5b の売電案の本計画への反映。`src/pv_plan_v82.py`）
- `docs/best_plan_v84.md`・`docs/best_plan/v84_*.csv`・`docs/best_plan_v84_{breakdown,horizon,resilience}.png`（v8.4：最も経済的な総合プラン。`src/best_plan_v84.py`）
- `docs/swr_discount_v85.md`・`docs/swr_discount/v85_*.csv`・`docs/swr_discount_v85_{rates,ruin}.png`（v8.5：取り崩し率 3% 未満の 50 年破綻率の割引。`src/swr_discount_v85.py`）
- `docs/surplus_v86.md`・`docs/surplus/v86_*.csv`・`docs/surplus_v86_{paths,cases}.png`（v8.6：株式 100%・取り崩し率 1.5% の年ごとの余剰。`src/surplus_v86.py`）
- `study/hist_mc_v87/hist_mc_v87.md`・`study/hist_mc_v87/v87_*.csv`・`study/hist_mc_v87/v87_{underwater,compare,stagnation}.png`・`data/hist_v87/`（v8.7：実データ MC の比較。`study/hist_mc_v87.py`）
- `study/preview3d_v88/preview3d_v88.md`・`study/preview3d_v88/v88_*.png`（6 枚）・`study/preview3d_v88/v88_{sources,pixels,checks}.csv`（v8.8：簡易な 3D 風の図。`study/preview3d_v88.py`）
- `study/interior_v89/interior_v89.md`・`study/interior_v89/v89_*.png`（11 枚）・`study/interior_v89/v89_{sources,pixels,checks}.csv`（v8.9：室内の簡易 3D 風図。`study/interior_v89.py`）
- `docs/lifeline_consumption_v61.md`・`docs/lifeline/`（CSV 5 本）：ライフラインの標準消費シミュレーションの結果（v6.2、**v6.3 で Q1〜Q6・Q8 の回答を反映**。`src/lifeline_sim.py` が生成。ブリーフ 69・70 章。ライフラインは生活費 D に含むとして (D−ライフライン年額)÷13 を併記）
- `docs/network_ap_plan_v65.md`・`docs/network/`（AP 配置図 PNG 2 枚・CSV 2 本、`src/ap_plan.py` が生成、ブリーフ 72 章）
- `docs/lifeline_v65_ai_power.md`・`docs/lifeline/v65_*.csv`・`docs/lifeline/graphs/v65_ai_compare.png`（AI 管理モード・停電時の通信継続の撤廃、`src/lifeline_v65.py` が生成）
- `docs/lifeline_v66_rule_standard.md`・`docs/lifeline/v66_*`・`docs/lifeline/graphs/v66_*`（v6.6 の新しい標準 S66＝ルール運用 AR・図書室の統合・AP 14 台。`src/lifeline_v66.py` が生成、ブリーフ 73 章）、`docs/network_ap_plan_v66.md`・`docs/network/*_v66.*`（AP 配置図 v6.6。`src/ap_plan.py --tag v66`）。v6.5 以前の生成物（`*_v65.*`・`v61_*`・`v64_*`）は履歴として値を変えない
- docs/lifeline_graphs_v64.md・docs/lifeline/graphs/（PNG 6 枚）・docs/lifeline/v64_*.csv：使用用途別の年間・月別の消費と費用、生活費 D0 の内訳と (D−ライフライン)÷13、30〜50 年の資産計画への位置づけ（v6.4、src/lifeline_graphs.py が生成。ブリーフ 71 章）
- ビューア: [`index.html`](index.html)。3D表示、断面表示、図面一覧、法規チェック表を見られます

## 再生成
```
pip install ezdxf matplotlib shapely trimesh pyyaml mapbox_earcut ifcopenshell==0.9.0 openpyxl   # requirements.txt も参照
python3 src/build.py               # 図面・GLB のあとに dist/export/ も書く（失敗しても図面・GLB は壊れない）
python3 src/build.py --blend-only                 # GLB とマスター .blend（・FBX・USDZ）だけ再生成（.venv-bpy が必要）
python3 src/build.py --export-only                # データ形式だけ再生成（--no-blend で .blend・FBX・USDZ を省く）
python3 -m pytest tests/test_export.py -q          # 書き出しの読み戻し試験
python3 src/lifeline_sim.py --write             # ライフラインの標準消費シミュレーション（docs/lifeline_consumption_v61.md と docs/lifeline/*.csv を再生成。決定的）
python3 src/ap_plan.py --write --tag v65        # v6.5 AP 配置図（PNG 2 枚・CSV 2 本・md。決定的。凍結の記録）
python3 src/lifeline_v65.py --write             # v6.5 AI 管理モード・停電時の通信継続の撤廃（CSV 2 本・PNG・md。決定的）
python3 -m pytest tests/test_v65.py -q          # v6.5 の試験
python3 src/ap_plan.py --write [--tag v66]       # v6.6 AP 配置図（14 台。PNG 2 枚・CSV 2 本・md。既定は v66）
python3 src/lifeline_v66.py --write             # v6.6 新しい標準 S66（CSV 4 本・グラフ 6 枚・md。決定的）
python3 src/lifeline_graphs.py --write --tag v66   # v6.6 のグラフ（lifeline_v66.py が内部で呼ぶ）
python3 -m pytest tests/test_v66.py -q          # v6.6 の試験
python3 -m pytest tests/test_v68.py -q          # v6.8 の試験
python3 -m pytest tests/test_v69.py -q          # v6.9 の試験
python3 -m pytest finance/test_household_v71.py -q  # v7.1 の試験
python3 -m pytest finance/test_allocation_v72.py -q  # v7.2 の試験
python3 -m pytest finance/test_delay_v73.py -q  # v7.3 の試験
python3 -m pytest finance/test_cash_v74.py -q  # v7.4 の試験
python3 src/hvac_v75.py --write                  # v7.5 空調方式の比較・機械室の見直し（CSV 6 本・PNG 4 枚・md。決定的）
python3 -m pytest tests/test_v75.py -q           # v7.5 の試験
python3 src/hvac_v76.py --write                  # v7.6 扉の廃止と空調の簡略化の試算（CSV 7 本・PNG 4 枚・md。決定的）
python3 -m pytest tests/test_v76.py -q           # v7.6 の試験
python3 src/hvac_v77.py --write                  # v7.7 室内条件・暮らし方・ランドリー機器での再計算（CSV 9 本・PNG 5 枚・md。決定的）
python3 -m pytest tests/test_v77.py -q           # v7.7 の試験
python3 src/laundry_v78.py --write                  # v7.8 ランドリーと収納（脱衣）の統合の試算（CSV 9 本・PNG 2 枚・md。決定的）
python3 -m pytest tests/test_v78.py -q           # v7.8 の試験
python3 src/laundry_v79.py --write                  # v7.9 物干し 2 本・スロップシンクの試算（CSV 8 本・PNG 2 枚・md。決定的。v7.8 の --write の後に実行する）
python3 -m pytest tests/test_v79.py -q           # v7.9 の試験
python3 src/pv_walkway_v80.py --write               # v8.0 カーポートの通路延長の試算（CSV 8 本・PNG 3 枚・md。決定的。v7.9 の --write の後に実行する）
python3 -m pytest tests/test_v80.py -q           # v8.0 の試験
python3 src/pv_carport_v81.py --write               # v8.1 赤枠のソーラーカーポートと売電・蓄電の試算（CSV 14 本・PNG 4 枚・md。決定的。v7.9→v8.0 の --write の後に実行する）
python3 -m pytest tests/test_v81.py -q           # v8.1 の試験
python3 src/pv_plan_v82.py --write               # v8.2 C5b の売電案の本計画への反映（CSV 10 本・PNG 2 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）
python3 -m pytest tests/test_v82.py -q           # v8.2 の試験
python3 src/best_plan_v84.py --write             # v8.4 最も経済的な総合プラン（CSV 9 本・PNG 3 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）
python3 -m pytest tests/test_v84.py -q           # v8.4 の試験
python3 src/swr_discount_v85.py --write          # v8.5 取り崩し率 3% 未満の割引（CSV 8 本・PNG 2 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）
python3 -m pytest tests/test_v85.py -q           # v8.5 の試験
python3 src/surplus_v86.py --write          # v8.6 株式 100%・取り崩し率 1.5% の余剰（CSV 6 本・PNG 2 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）
python3 -m pytest tests/test_v86.py -q           # v8.6 の試験
python3 study/hist_mc_v87.py --write          # v8.7 実データで MC を作り直した比較（CSV 7 本・PNG 3 枚・md。決定的。v7.8〜v8.1 の --write は再実行しない）
python3 -m pytest tests/test_v87.py -q           # v8.7 の試験
python3 study/preview3d_v88.py --write        # v8.8 簡易な 3D 風の図（PNG 6 枚・CSV 3 本・md。決定的。v7.8〜v8.1 の --write は再実行しない）
python3 -m pytest tests/test_v88.py -q           # v8.8 の試験
python3 study/interior_v89.py --write        # v8.9 室内の簡易 3D 風図（PNG 11 枚・CSV 3 本・md。決定的。v7.8〜v8.8 の --write は再実行しない）
python3 -m pytest tests/test_v89.py -q           # v8.9 の試験
python3 src/lifeline_graphs.py --write           # ライフラインのグラフ（PNG 6 枚・CSV 2 本・md。決定的、v61 CSV と finance の既存結果を読むだけ）
```
CG はマスター .blend（`dist/export/kawazanyo_master.blend`。build が自動生成。手で編集しない）から撮ります（v4.33。Blender の Python モジュール bpy と Cycles、CPU）。Blender で手を入れるのはオーバーレイ（`data/blend/kawazanyo_overlay.blend`）だけ。使い方は [`docs/export_howto.md`](docs/export_howto.md)、ブリーフ41章:
```
python3 -m venv .venv-bpy && .venv-bpy/bin/pip install bpy==5.2.3   # 初回のみ
python3 src/shoot.py --camera Z1-11a --time 15:30 --date 03-21 --eye 1600 --out dist/render/interior/zones/
python3 src/shoot.py --camera I01,I03 --preview          # 480×270・16spp を .cache/cg/shoot/preview/ へ
python3 src/shoot.py --all [--kind int|ext] [--floor 1F]   # 全カメラ（撮影済みで同条件のカットは飛ばす。--force で撮り直し、--background で nohup 実行）
python3 src/render_rooms.py --plan                 # 各室の視点・向きを決めて data/interior_rooms.yaml に固定（v4.34。--check は Blender なしの検査）
python3 src/render_rooms.py --shoot --background   # T1・T2 と各室 37 枚（約 1 時間 50 分。6 カットずつ・既存はスキップ。--floor 1F|2F|T、--preview、--sheet、--white-plate）
python3 -m pytest tests/test_blend_master.py -q      # マスターの読み戻し・GLB/IFC/CSV との一致・スモーク撮影・古いマスターの拒否
python3 tools/repro_blend.py                         # 再現性試験（旧経路 --legacy とマスター経路の撮り比べ）
```
旧コマンドは引数互換のラッパーです（内部で `shoot.py` を呼ぶ。`--legacy` で旧経路。v4.33 の 1 版だけ残す）:
```
python3 src/render_cg.py            # 外観 7 カット（--preview・--only C03 など）
python3 tests/test_colors.py        # 色・材質・外壁比率の試験
python3 src/render_cg.py --interior # 内装CG 14カット（--preview・--only I01,I02）
python3 src/render_zones.py --check            # 区画CG 36カットの定義・離隔の検査（Blender 不要）
python3 src/render_zones.py --floor 1F         # 区画CG 1階18カット（約46分。6カットずつ・既存はスキップ。2F も同様。--preview で 480×270、--only Z1-23a --force で撮り直し）
python3 src/zone_sheets.py                     # 区画CGのコンタクトシート（モンタージュ2枚・区画シート18枚）
python3 tests/test_furniture.py     # 家具の干渉・チェアの総数・すき間・GLB の試験
python3 tests/test_kitchen.py       # キッチン（棚 ≦1,550・通路 ≧1,300・パントリー撤去）
python3 tests/test_ldk_window.py    # LDK 角窓・構造・結露
python3 tests/test_canopy.py        # 連続庇・建築面積・庇の日射
python3 tests/test_site_integrated.py  # A-02X 総合配置図（枠内・表題欄との干渉、番号表と番号丸、外構照明の数、既存図の不変）
python3 tests/test_long_life.py  # v4.40 長期優良（W/C・かぶり、給水・汚水が Dotcon+ の下を通らない、汚水の出口と縦断、人通口・点検口の到達と離隔、熱橋込み UA・BEI、維持保全、LEGAL 13 行）
python3 tests/test_site_generic.py  # v5.6 標準仮定敷地 S0・外構 4 系統・建物の不変・LEGAL 155 行・A-02Y 廃止（旧 test_donation は docs/history/tests_v55/）
```

## ソース構成
- `src/house.py`：住宅モデル（壁式RC・諸室・開口・階段・敷地・外構）
- `src/house_sheets.py`・`src/sheetlib.py`・`src/cadlib.py`：図面（JIS A 0150 の線の使い分け、モデル空間 1:1・mm、A-/S-/G- レイヤ）
- `src/views.py`：3D の部材を切断・投影して、隠れる線を消しながら平面・立面・断面を作図
- `src/house_legal.py`：法規チェック（建築基準法・施行令・平13国交告1026号・東京都建築安全条例ほか）
- `src/maintenance.py`・`src/long_life_sheets.py`：v4.40 長期優良住宅の維持管理（点検経路の到達・配管と舗装の交差・汚水の縦断・維持保全計画 30 年・資金計画）と新図 S-05・S-06・A-03M・M-05・M-06・M-07
- `src/model3d.py`：glTF 出力（材質キーごとの色・外壁の割り付け・CG用の要素）
- `src/furniture.py`（家具の定義・配置・干渉検査）・`src/furniture_shapes.py`（家具の形）・`src/interior_shell.py`（床・天井・内壁・扉・階段まわり）・`src/furniture_sheets.py`（I-03〜I-05）・`src/render_interior.py`・`src/cg_interior.py`：家具の仮置きと内装CG
- `src/shoot.py`（撮影。bpy 側は `src/shoot_blender.py`）・`src/master_build.py`・`src/blend_master.py`（マスター .blend の生成・版管理）・`src/shoot_compat.py`：マスターから CG を撮る（v4.33）
- `src/render_cg.py`・`src/render_interior.py`・`src/render_zones.py`・`src/cg_blender.py`・`src/cg_interior.py`：CG の定義・材質・照明（旧スクリプトは引数互換のラッパー。`--legacy` が旧経路）
- `src/render_rooms.py`：各階の天井視点（T1・T2）と各室の斜めカット 37 枚の計画・撮影・検査・シート（v4.34。定義は `data/interior_rooms.yaml`、試験は `tests/test_interior_rooms.py`）
- `src/lifeline_sim.py`：v6.2〜v6.3 ライフラインの標準消費シミュレーション（v6.3: 内部発熱の補正・無給水デシカント加湿・停電 36h 基準・通信 UPS 2h・外部水栓の任意シナリオ。v6.5: AI 管理モードの追加シナリオ・停電時の通信継続の撤廃・S65。住人 3 名・30 分×代表日 48 日。電力・上下水・給湯・通信・費用・PV／蓄電の収支・停電への影響・感度。試験は `tests/test_lifeline_sim.py`）
- `src/layout_v66.py`：v6.6 の部屋表（図書室と未割当（2F 南西）を統合。他は `src/layout_v61.py` と同じ）／`src/history_v65.py`：v6.5 の状態（間取り v6.1・AP 15 台）の凍結文脈／`src/lifeline_v66.py`：v6.6 の標準 S66 の集計・文書・グラフ
- `src/ap_plan.py`：v6.5 AP 配置図（E-08・E-09 の案。図面セット外）・壁越しの減衰チェック
- `src/lifeline_v65.py`：v6.5 AI 管理モードの比較・停電時の通信継続の撤廃の文書とグラフ
- `src/lifeline_graphs.py`：v6.4 ライフラインの使用用途別グラフ（matplotlib・日本語フォント IPA P ゴシック。試験は `tests/test_lifeline_graphs.py`）

## 注意
敷地面積・高低差は公開データからの推定です。用途地域は準工業地域と推定しており、確認が必要です。測量・地盤調査・構造計算・行政協議（水路の占用、がけ条例、雨水浸透）による確定が必要です。
