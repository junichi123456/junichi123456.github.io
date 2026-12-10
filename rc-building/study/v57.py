#!/usr/bin/env python3
"""v5.7 の検討資料: 蓄電室なしで間取りを組み直した矩形 4 案（Q1〜Q4）と参考 2 案（QA 凹形・QB ±10% 超）。本番は v5.6（src/layout_v55.py）のまま。

study/v57/（model57・families57・search57・select57）で案を生成・判定・費用計算し、次を出力する。
  docs/study/v57_patterns.md                    比較表・探索の件数・余剰面積・案ごとの室表・推奨順・確認事項（手で編集しない）
  docs/study/v57_{Q1,Q2,Q3,Q4,QA,QB}_{1F,2F}.png  1F・2F の略平面図（寸法入り、計 12 枚）

  python3 study/v57.py            # 再生成（冪等。時刻は書かない）。探索の件数は study/v57/ の保存結果を読む
  python3 study/v57.py --search   # 先に全探索（約 2 分）を走らせて study/v57/ に保存してから再生成
作図は study/v53.py の _font()・draw() を使う（study/v54.py と同じ方法）。
"""
import csv
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent / "v57"
sys.path.insert(0, str(HERE))
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import select57 as S  # noqa: E402

_spec = importlib.util.spec_from_file_location("study_v53_entry", ROOT / "study" / "v53.py")
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)

OUT = ROOT / "docs" / "study"
TAT = V.TAT
IDS = [s[0] for s in S.SEL]
REC = ["Q1", "Q2", "Q3", "Q4"]
V56 = G.V56


# ================================================================== 計算
def fence_m(p):
    d = M.outer_dims(p)
    return G.FENCE_V56 + 2 * (d[0] + 4.0 - G.LX_V56) + 2 * (d[1] + 14.0 - G.LY_V56)


def evaluate(lab, fam, prm, name):
    p, R, m, c = S.run(lab, fam, prm, name, relax=(lab == "QB"))
    s = S.summary(p, m, c)
    s.update(id=lab, fam=fam, params=prm, name=name, R=R, fence=fence_m(p))
    return dict(id=lab, fam=fam, name=name, p=p, m=m, c=c, s=s, R=R)


def run_all():
    return {lab: evaluate(lab, fam, prm, name) for lab, fam, prm, name in S.SEL}


def baseline():
    """v5.6 本番: gen_v56 の実測。偏心率は本番 House の performance.seismic（開口の扱いの差 0.001）。取れなければ gen_v56 の値。"""
    p0 = G.gen_v56()
    _, m0 = G.check(p0)
    c0 = G.cost(p0)
    s = S.summary(p0, m0, c0)
    s["fence"] = G.FENCE_V56
    s["ecc_note"] = "gen_v56 の値（House を読み込めなかった）"
    try:
        import json     # v6.1: 本番は W1 になったので、v5.6 本番の実測は docs/history/layout_v56.json から読む
        se = json.load(open(ROOT / "docs" / "history" / "layout_v56.json", encoding="utf-8"))["seismic"]
        s["ecc"] = [round(se[f"{f}|{a}"]["ecc"], 3) for f in ("1F", "2F") for a in ("X方向", "Y方向")]
        s["ecc_note"] = "本番 House の performance.seismic"
    except Exception:  # noqa: BLE001
        pass
    return s


# ================================================================== 探索結果の読み込み
def _blocks(txt):
    return re.split(r"^## ", txt, flags=re.M)[1:]


def parse_search(fname):
    """search57 の出力から族ごとの件数・却下理由・合計行・範囲・上位 15 を取る。"""
    f = HERE / fname
    if not f.exists():
        return None
    txt = f.read_text(encoding="utf-8")
    d = dict(total=(re.search(r"^合計: (.+)$", txt, re.M) or [None, ""])[1], ranges=re.findall(r"^範囲 (.+)$", txt, re.M),
             limit=(re.search(r"^変更量: (.+)$", txt, re.M) or [None, ""])[1], fams=[], top=[], best=[])
    for blk in _blocks(txt):
        if blk.startswith("上位 15"):
            lines = blk.splitlines()[1:]
            d["top"] = [x for x in lines if x.strip()]
            continue
        if blk.startswith("族ごとの最良"):
            d["best"] = [x.strip() for x in blk.splitlines()[1:] if x.strip()]
            continue
        fam = blk.split()[0]

        def g(k):
            mm = re.search(rf"^\s*{re.escape(k)}: (\d+)", blk, re.M)
            return int(mm.group(1)) if mm else 0
        axis = re.search(r"^\s*(外形 ±\d+% の外（軸）): (\d+)", blk, re.M)
        mn = re.search(r"最小延床）: ([\d.]+)m²", blk)
        r1 = re.search(r"組み立て不可の主な理由: (.+)", blk)
        r2 = re.search(r"要件不適合の主な理由（重複あり）: (.*)", blk)
        d["fams"].append(dict(fam=fam, total=g("総当たり"), axis=int(axis.group(2)) if axis else 0, gen=g("組み立て不可"), ok=g("組み立て可"),
                              chk=g("要件不適合"), done=g("成立"), minfloor=mn.group(1) if mn else "-",
                              r1=r1.group(1) if r1 else "", r2=r2.group(1) if r2 else ""))
    return d


def search_section():
    L = []
    for fname, title in (("search57_R1_R2_R3_out.txt", "本案の族（R1・R2・R3、軸 ±10%・延床 346.44〜423.42 m²）"),
                         ("search57_N4_out.txt", "参考・凹形の族（N4）"),
                         ("search57_relax_R1_R2_R3_out.txt", "参考枠（R1・R2・R3、軸 ±15%・延床の下限なし）")):
        d = parse_search(fname)
        L += [f"### {title}", ""]
        if d is None:
            L += [f"（study/v57/{fname} がありません。`python3 study/v57.py --search` で作成）", ""]
            continue
        L += [f"- 変更量: {d['limit']}", "- 範囲（壁芯 mm）: " + "；".join(d["ranges"]), f"- 合計: {d['total']}", "",
              "| 族 | 総当たり | 軸の外 | 組み立て不可 | 組み立て可 | 要件不適合 | 成立 | 形の最小延床 m² |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for x in d["fams"]:
            L.append(f"| {x['fam']} | {x['total']:,} | {x['axis']:,} | {x['gen']:,} | {x['ok']:,} | {x['chk']:,} | {x['done']:,} | {x['minfloor']} |")
        L += ["", "落ちた理由（件数の多いもの。`#` は数値の正規化）:", ""]
        for x in d["fams"]:
            L.append(f"- {x['fam']} 組み立て不可: {x['r1']}")
            if x["r2"]:
                L.append(f"- {x['fam']} 要件不適合: {x['r2']}")
        if d["top"]:
            L += ["", "上位 15（順位キー: S0 の X → 延床 → A-W の X → 外皮 → UA → 偏心率 → 余剰）:", "", "```"] + d["top"] + ["```"]
        L.append("")
    return L


def best_by_span():
    """族×間口（X）ごとの最良（search57_R1_R2_R3_rows.csv は順位キー順）。"""
    f = HERE / "search57_R1_R2_R3_rows.csv"
    if not f.exists():
        return []
    seen = {}
    with open(f, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            seen.setdefault((r["fam"], int(r["X"])), r)
    L = ["| 族 | X×Y | W/C/E | 延床 m² | X S0 万円 | 余剰 1F/2F m² |", "|---|---|---|---:|---:|---|"]
    for (fam, x), r in sorted(seen.items()):
        L.append(f"| {fam} | {x:,}×{int(r['Y']):,} | {r['W']}/{r['C']}/{r['E']} | {float(r['floor']):.2f} | {int(r['X0']):,} | {r['sur1']}/{r['sur2']} |")
    return L


# ================================================================== md
def _f(v, n=2):
    return f"{v:.{n}f}"


def _ecc(x):
    return "/".join(f"{v:.3f}" for v in x["ecc"])


def _wall(x):
    return "/".join(f"{v:.2f}" for v in x["wall"])


def _unit(sp):
    return f"{sp[0]:.2f}（{sp[1]}＋{sp[2]:.2f}）"


def md(rows, b):
    s = {i: rows[i]["s"] for i in IDS}
    P = {i: rows[i]["p"] for i in IDS}
    L = []
    w = L.append
    q1 = s["Q1"]
    w("# v5.7 蓄電室なしの間取り再最適化（矩形 4 案 Q1〜Q4＋参考 2 案）")
    w("")
    w("> このファイルは `python3 study/v57.py` が生成する（手で編集しない）。スタディのみ。本番は v5.6（`src/layout_v55.py`、壁芯 14.10×13.65 m・延床 384.93 m²）のまま。")
    w("")
    w("## 1. 解釈")
    w("")
    w("依頼:")
    w("1. 「では、蓄電室を撤去したプランに基き、間取りの最適化をおこなってください。4つ程度の効率的に縮小されたパターンを考えてください。」")
    w("2. 追加指示: 「1階2階ともに短縮できる面積は削って可能な限り外形は長方形を維持してください。」")
    w("")
    w("| # | 項目 | 確定内容 |")
    w("|---|---|---|")
    K = [
        ("K1", "前提", "蓄電室は存在しない（屋外 OB-1 42kWh のまま）。v5.3／v5.4 の「蓄電室の位置・形・中段区画」を引き継がず、族（室の並べ方）を組み直して総当たりする。"),
        ("K2", "外形", "**1F・2F とも同一の矩形**（欠き込み・L/T 字・セットバックなし）。凹形は「矩形より明確に有利な場合に限り参考 1 案」（→ QA）。"),
        ("K3", "変更量", "v5.2〜v5.6 の 14,100×13,650・384.93 m² に対し、各軸の壁芯寸法 ±10%（東西 12,690〜15,510、南北 12,285〜15,015）かつ延床 ±10%（346.44〜423.42 m²）。**本案は必須**。±10% を超える案は参考 1 案まで（→ QB、各軸 ±15%・延床の下限なしで探索）。"),
        ("K4", "LDK 共有", "v5.3 と同じ「各室の共有の合計 ≦ その室の機能面積の 15%」（L 13.52・D 7.56・K 17.70）。LDK 物理面積 35.87〜36.68 m²、K ゾーン 4,600×3,850 以上、o_used ≦ 2.655。"),
        ("K5", "維持要件", "v5.2〜v5.6 の全要件（廊下 1.1・階段 1 か所 2,500×(3,450〜3,950) 上下同位置・シアター 14 畳＋前室・1F 室群・2F 居室 4＋図書室・機械室 10〜11（2F、直下に K ゾーンか PS）・トイレ各階 3.5〜3.8 上下同位置・浴室系 1F のみ・防音緩衝・偏心率 ≦0.13・UA_tb＜0.26・壁量 ≧12）。model53.check の判定をそのまま使い、蓄電室の項目だけ外す。v5.7 で **ジムの搬入**（玄関ホールから W1,200 の扉、または廊下 1 本を介する）を判定に追加。"),
        ("K6", "削る面積", "両階の未割当（余剰）・中段の余り区画・旧蓄電室統合室 13.23 m²・2F 余剰 35.42 m² を削る対象とし、「延床最小（= 1F の必要面積で決まる矩形）」を第一目標にする。廊下は 1,100 ちょうど（広げない）。"),
        ("K7", "効率の指標・順位キー", "① **S0 の X（土地＋建物、中×中）** ② 延床 ③ A-W の X ④ 外皮面積 ⑤ UA_tb ⑥ 偏心率の最大 ⑦ 余剰。比較表には A-S・30 年総額・敷地面積・余剰（階別 25 m² 単位＋端数）・廊下率・2F 最遠歩行・ジム搬入を併記。v5.3／v5.4 の第 1 キーは A-W だったが、v5.6 の標準仮定敷地が S0 なので S0 を第 1 キーにした。"),
        ("K8", "費用", "`finance/land_option.totals('中','中', key)` を v5.6 の系統（OB-1 42kWh 850・光熱 11.8・交換積立 660/18 年）のまま、延床・建築面積・外寸・窓（防火設備）・S0 の外構（塀の延長 83.83＋2ΔLx＋2ΔLy、アプローチ = 玄関ドアの位置で再計算、他 4 系統は v5.6 と同じ）を差し替えて計算。v5.6 本番を入れて S0 {:,}／A-W {:,}／A-S {:,} 万円と一致を確認（§5）。".format(b["cost"]["S0"]["X"], b["cost"]["A-W"]["X"], b["cost"]["A-S"]["X"])),
        ("K9", "案の選定", "本案 4 案は矩形・±10% 以内から、順位キーの上位で「性格（縦横比・間口・シアター・階段の位置・室の並べ方）」の違うものを族・縦横比ごとに 1 つずつ。同族の微差（同じ X×Y で W/E を 100 振っただけ）は選ばない。参考は凹 1 案（QA）・±10% 超 1 案（QB）。"),
    ]
    for k, a, t in K:
        w(f"| {k} | {a} | {t} |")
    w("")
    w("### 結論の要旨")
    w("")
    w(f"- 矩形・±10% 以内で延床が最小になるのは **{q1['floor']:.2f} m²（{q1['bbox'][0] / 1000:.2f}×{q1['bbox'][1] / 1000:.2f}m、各階 {q1['floor_each']:.2f} m²、v5.6 比 {q1['floor'] - b['floor']:.2f} m²＝{100 * (q1['floor'] / b['floor'] - 1):.1f}%）**（Q1）。1F は余剰 0 まで詰まり、2F に {q1['sur']['2F'][0]:.2f} m² が残る。")
    w("- **2F の余剰（約 25 m²）は「1F・2F 同一矩形」の下では消せない**。外形は 1F の必須室（LDK 35.9・ジム 32.4・水回り約 24・玄関約 13・寝室 2 室・階段・廊下）で決まり、2F の必須室はそれより約 25 m² 少ない。2F を削るには 2F をセットバック（矩形の維持をやめる）しかない（§9）。")
    w("- 南北 12,300 は −10% の下限 12,285 に張り付き（50 mm 刻みで最初の値）、東西は「2F 居室C（≧9.06 m²）を階段の横に置く東列の幅」と「LDK の奥行」で決まる。延床 −10% の下限（346.44）には届かない（矩形の形の下限が 351.78）。")
    w("- Q1 のスパンは v5.4 の P2′ と同じになった（蓄電室なしでのこの族の最適は v5.4 で既に出ていた）。v5.7 では、族を組み直した総当たり（新族 R3・東列 4,600 からの拡張・S0 順位）でも、これより小さい矩形は見つからないことを確かめ、性格の違う 4 案に整理した。")
    w("")
    w("## 2. 方法")
    w("")
    w("### 2.1 モデル（`study/v57/model57.py`）")
    w("")
    w("- `study/v53/model53.py` の幾何・壁量・偏心率・外皮・UA の式を使う。違い:")
    w("  - 蓄電室の判定をしない（`families53.BATTERY` を **コンテキストマネージャ `nobattery()` で一時的に False** にして生成・判定し、終わったら戻す。モジュールの大域状態を書き換えたままにしない。同じ pytest 実行の `test_v53_study.py` が蓄電室ありで動くため）。")
    w("  - `check(p, floor_lim=True)`: model53.check ＋ `gym_access`（ジム搬入）。`floor_lim=False` で延床 ±10% を外す（形の下限の記録用）。")
    w("  - `cost(p)`: K8 の差し替え（A-W・A-S・S0）。`land_option` の大域定数は try/finally で必ず戻す。")
    w("  - `gen_v56()`: 本番 `layout_v55` の ROOMS・OPENINGS・WINDOWS・MECH_EQUIP から Pat を作る（校正用。LDK が 2 室・ジムの重なり等で check の R は空にならないが、延床・外皮・UA・費用の校正には使える）。")
    w("- 校正（`gen_v56` を入れた実測、§4 の v5.6 列）: 延床 {:.2f}・建築面積 {:.2f}・外皮 {:.1f}・UA_tb {:.4f}・余剰 1F {:.2f}／2F {:.2f}・X S0 {:,}／A-W {:,}／A-S {:,}。".format(
        b["floor"], b["foot"], b["env"], b["ua"], b["sur"]["1F"][0], b["sur"]["2F"][0], b["cost"]["S0"]["X"], b["cost"]["A-W"]["X"], b["cost"]["A-S"]["X"]))
    w("")
    w("### 2.2 族（`study/v57/families57.py`、すべて 1F・2F 同一矩形。部品は families53 の関数）")
    w("")
    w("| 族 | 構成 | 由来 |")
    w("|---|---|---|")
    w("| R1 | 3 列 2 段。西列 LDK 一体（南）＋水回り（北）／中央列 玄関（南）・コア（トイレ・PS）・居室1（北）／東列 ジム（矩形、南）＋廊下（東）・階段・主寝室（北）。2F 西列 図書室・機械室（K ゾーン直上）・居室B、中央列 居室A・コア・居室D、東列 シアター（横長）＋前室・階段・居室C。Y3 は全列共通、yC1 は中央列だけ。 | v5.3 F1 の蓄電室なし |")
    w("| R2 | R1 のシアターを縦長に（X3 側の帯 1,300 に前室・機材収納） | v5.3 F3 の蓄電室なし |")
    w("| R3 | **階段中央（新規）**。中央列: 玄関（南）・階段（西 2,500）＋廊下（中央）（東、X3 側）・廊下（北）＋トイレ・PS・収納（北）。東列: ジム（南）・廊下（東）＋寝室 2 室（1F 居室1・主寝室、2F 居室D・居室C）を収納で挟んで並べる（北）。2F 東列南はシアター（前室の帯が 3,125 を超えるときは南の外壁側に 未割当（2F 南東））。 | 新規（蓄電室がないので東列北を寝室 2 室にできる） |")
    w("| N4 | 参考: R1 ＋南面中央（中央列）の欠き込み 900〜1,500 | v5.3 F4 の蓄電室なし（凹形） |")
    w("")
    w("- 部品の修正 1 点（**AW-15 の位置**）: families53 の F1 生成器は AW-15（ジム東面の窓）を蓄電室の下の位置に置く前提で、蓄電室なしでは AW-11 と重なる。families57 の `_fix_aw15` で中心をジムの北端 −850 に移す（窓面積は同じ。偏心率が 0.001〜0.003 動くだけ）。このため Q1 は v5.4 P2′ と同じスパンだが偏心率が少し違う。")
    w("")
    w("### 2.3 検討して族にしなかったもの（却下理由）")
    w("")
    w("- **東列の南北反転（v5.3 F2・P4）**: 蓄電室なしでは組み立て不可（v5.4 で 0 件）。中央列北の区画の奥行が「ジムの奥行 G − 2,750」に固定され（玄関の北端＝東列の線 yE、コア 2,550 が続くため）、Ei 5,100 で 3,625 → 廊下 1,200 を除く 2,425 では居室1（8.1 m²・両側に緩衝の収納）が入らない。蓄電室があった v5.3 ではジムが 0.9 m 深く成立していた。")
    w("- **2 列（中央列なし）・縦長（間口 12.7m）**: 間口 12,690 付近では 3 列のどれかが要件の最小幅を割る（西列 ≧4,800＝K ゾーン 4,600、中央列 ≧3,700＝玄関 3,500、東列 ≧5,200＝階段 2,500＋2F 居室 2,400＋LGS）。2 列にすると水回りの部品（wet_block）と玄関・廊下の経路を新規に作る必要があり、今回は族にしていない（§9）。")
    w("- **中央列の北段に階段（R3 の別形）**: 東列北に 2F 居室 2 室（≧2×2,500＋収納 600＋LGS）が要り E ≧6,000、X ≧15.0m で延床 ≧369 m² と R1 より大きい。")
    w("")
    w("## 3. 探索の件数")
    w("")
    L += search_section()
    w("矩形維持で詰め込むときに落ちる要件の内訳: 2F 居室（9.06 m² 未満）・1F 寝室（8.10±0.16 外）・LDK の上限超過（列が深すぎて共有後の LDK が 36.68 を超える）・北の行の奥行（廊下 1,100＋階段 3,450 が入らない）・前室 3.5〜5.0 の外・シアターの縦横比・RC 区画の短辺 6,000 超・扉が付かない（廊下↔ランドリー、前室↔シアター）。防音緩衝・廊下 1.1・階段 1.2 は生成器が必ず確保するので、それを割る案は「入らない」として組み立て不可に数えている。")
    w("")
    w("### 族×間口ごとの最良（縦横比の効き、`search57_R1_R2_R3_rows.csv` から）")
    w("")
    L += best_by_span()
    w("")
    w("間口を v5.6 より狭める（縦長）と南北が深くなり延床が増える。S0 の敷地は縦長ほど小さいが（南帯 12m）、延床の増加の方が費用に効く。")
    w("")
    w("### 参考枠の読み方")
    w("")
    d = parse_search("search57_relax_R1_R2_R3_out.txt")
    if d:
        mf = {x["fam"]: x["minfloor"] for x in d["fams"]}
        w(f"±10% を超える枠（各軸 ±15%・延床下限なし）での形の下限は R1 **{mf.get('R1', '-')}**・R2 {mf.get('R2', '-')}・R3 {mf.get('R3', '-')} m²。±10% 内の最良（{q1['floor']:.2f}）との差は {float(mf.get('R1', 0)) - q1['floor']:+.2f} m² にとどまる（南北の律速が「北の行 = 廊下 1,100＋階段 3,450」と 2F 居室C に移るため）。")
    w("")
    w("## 4. 比較表（実測）")
    w("")
    w("費用は万円（中×中・2026 年の実質・税込）。偏心率・壁量は 1F-X／1F-Y／2F-X／2F-Y の順。余剰は 25 m² 単位＋端数。")
    w("")
    w("| 指標 | v5.6 本番 | " + " | ".join(("Q1" if i == "Q1" else i) + ("（凹・参考）" if i == "QA" else "（±10% 超・参考）" if i == "QB" else "") for i in IDS) + " |")
    w("|---|---:|" + "---:|" * len(IDS))

    def row(label, bv, fn):
        w(f"| {label} | {bv} | " + " | ".join(fn(s[i]) for i in IDS) + " |")
    X0, Y0 = b["bbox"]
    row("壁芯 X×Y（mm）", f"{X0:,}×{Y0:,}", lambda x: f"{x['bbox'][0]:,}×{x['bbox'][1]:,}")
    row("軸の変更量（東西／南北）", "—", lambda x: f"{100 * (x['bbox'][0] / X0 - 1):+.1f}%／{100 * (x['bbox'][1] / Y0 - 1):+.1f}%")
    row("W/C/E・D（mm）", "4800/3700/5600・13650", lambda x: "{W}/{C}/{E}・{D}".format(**x["params"]) + (f"（欠き込み {x['params']['notch']}）" if "notch" in x["params"] else ""))
    row("**延床 m²**（v5.6 比）", f"{b['floor']:.2f}", lambda x: f"{x['floor']:.2f}（{x['floor'] - b['floor']:+.2f}）")
    row("各階の床 m²（1F＝2F）", f"{b['floor_each']:.2f}", lambda x: f"{x['floor_each']:.2f}")
    row("建築面積 m²", f"{b['foot']:.2f}", lambda x: f"{x['foot']:.2f}")
    row("外皮 m²", f"{b['env']:.1f}", lambda x: f"{x['env']:.1f}")
    row("UA_tb（<0.26）", f"{b['ua']:.4f}", lambda x: f"{x['ua']:.4f}")
    row("窓 m²", f"{b['win']:.2f}", lambda x: f"{x['win']:.2f}")
    row("偏心率（≦0.13）", _ecc(b), _ecc)
    row("壁量（≧12）", _wall(b), _wall)
    row("廊下等 m²（廊下率）", f"{b['circ']:.2f}（{b['circ_ratio']:.1f}%）", lambda x: f"{x['circ']:.2f}（{x['circ_ratio']:.1f}%）")
    row("2F 最遠歩行 m", f"{b['walk']:.1f}", lambda x: f"{x['walk']:.1f}")
    row("階段の踊り場 mm", f"{b['landing']:,}", lambda x: f"{x['landing']:,}" if x["landing"] else "-")
    row("シアター∩ジム m²", f"{b['tog']:.2f}", lambda x: f"{x['tog']:.2f}")
    row("LDK m²（K ゾーン／LD 専有／o_used）", "LD 21.16＋K 17.71", lambda x: f"{x['ldk']:.2f}（{x['kz']:.2f}／{x['ldex']:.2f}／{x['oused']:.3f}）")
    row("ジム搬入", "ホールから", lambda x: {0: "ホールから扉 1 枚", 1: "廊下 1 本を介す"}.get(x["gym_hops"], "-"))
    row("敷地 S0／A-W／A-S m²", f"{b['cost']['S0']['site']:.2f}／{b['cost']['A-W']['site']:.2f}／{b['cost']['A-S']['site']:.2f}",
        lambda x: f"{x['cost']['S0']['site']:.2f}／{x['cost']['A-W']['site']:.2f}／{x['cost']['A-S']['site']:.2f}")
    row("S0 外構（うち塀の延長）", f"{b['cost']['S0']['outer']:,}（{b['fence']:.2f}m）", lambda x: f"{x['cost']['S0']['outer']:,}（{x['fence']:.2f}m）")
    row("建物／土地（S0）", f"{b['cost']['S0']['build']:,}／{b['cost']['S0']['land']:,}", lambda x: f"{x['cost']['S0']['build']:,}／{x['cost']['S0']['land']:,}")
    bx = b["cost"]
    row("**X S0**（v5.6 比）", f"{bx['S0']['X']:,}", lambda x: f"{x['cost']['S0']['X']:,}（{x['cost']['S0']['X'] - bx['S0']['X']:+,}）")
    row("X A-W（v5.6 比）", f"{bx['A-W']['X']:,}", lambda x: f"{x['cost']['A-W']['X']:,}（{x['cost']['A-W']['X'] - bx['A-W']['X']:+,}）")
    row("X A-S（v5.6 比）", f"{bx['A-S']['X']:,}", lambda x: f"{x['cost']['A-S']['X']:,}（{x['cost']['A-S']['X'] - bx['A-S']['X']:+,}）")
    row("30 年総額 S0", f"{bx['S0']['total30']:,}", lambda x: f"{x['cost']['S0']['total30']:,}")
    w("")
    w(f"v5.6 の列は `gen_v56()` の実測。偏心率は{b['ecc_note']}（model57 の校正値は 1F-X 0.069）。")
    w("")
    w("## 5. 余剰面積（階別、25 m² 単位＋端数）と v5.6 からの削減")
    w("")
    w("| 案 | 1F m²（単位＋端数） | 2F m²（単位＋端数） | 計（単位＋端数） | 削減 1F／2F／計 | 2F の区画（m²） |")
    w("|---|---|---|---|---|---|")

    def spares2(x):
        return "・".join(f"{n.replace('未割当（2F ', '').rstrip('）')} {a:.2f}" for f, n, a in x["spares"] if f == "2F")
    sb = b["sur"]
    w(f"| v5.6 | {_unit(sb['1F'])} | {_unit(sb['2F'])} | {_unit(sb['計'])} | — | 南西 6.97・西 6.54・北西 6.12・東 15.79 |")
    for i in IDS:
        x = s[i]["sur"]
        w(f"| {i} | {_unit(x['1F'])} | {_unit(x['2F'])} | {_unit(x['計'])} | {x['1F'][0] - sb['1F'][0]:+.2f}／{x['2F'][0] - sb['2F'][0]:+.2f}／{x['計'][0] - sb['計'][0]:+.2f} | {spares2(s[i])} |")
    w("")
    w("### 2F の余剰が 25 m² 前後で残る理由")
    w("")
    w("1F と 2F は同一矩形なので 2F の床は 1F の床と同じ。1F は Q1・Q2 で余剰 0 まで詰まっており、2F の必須室（居室 4・図書室・シアター＋前室・機械室・トイレ・階段・廊下）は 1F の必須室より約 25 m² 少ない。廊下は全て 1,100 ちょうど。2F だけを削るには 2F を矩形から外す（セットバック）しかなく、追加指示の「可能な限り長方形」を優先して行っていない（§9）。2F の余剰は複数の区画に分かれ、1 室で 25 m² のまとまりにはならない（最大 9〜12 m² 程度）。")
    w("")
    w("## 6. v5.3／v5.4 案との違い（蓄電室なしで何が解けたか）")
    w("")
    w("| 項目 | v5.3（蓄電室あり） | v5.4（再計算のみ） | v5.7 |")
    w("|---|---|---|---|")
    w("| 東列 1F の南段 | ジム L 形＋蓄電室（37.1 m² 相当）で Y3 を律速 | ジム矩形、余りは 未割当（1F 東）・収納（ジム） | 同左。Y3 の律速は LDK の奥行（共有後 35.87 m²）と北の行（階段＋廊下）に移った。Q1・Q2 は 1F 余剰 0 |")
    w("| 旧蓄電室＋未割当 13.23 m²（v5.6 の 1F 東・中段） | — | 本番に残る | 4 案とも撤去（中段そのものがない。Q3・Q4 はジムの北の残り 7.29／8.82 m² を 未割当（1F 東）として残す） |")
    w("| 東列の段数 | 3→2 段 | 2 段 | 2 段（R1・R2）／北段を寝室 2 室にする新族 R3 |")
    w("| 東列の南北反転（P4） | 成立（蓄電室を含むジムの奥行で） | 組み立て不可 | 組み立て不可の理由を特定（§2.3）。族から外した |")
    w("| 階段・トイレ・機械室の上下位置 | 東列北・中央列中段・西列中段（K ゾーン直上） | 同じ | R3 で階段とトイレを中央列へ（新規）。機械室は全案 K ゾーン直上（PS-M の要件） |")
    w("| 外形 | 凹（P1）を含む | 同じ | 本案は矩形のみ。凹は参考 QA |")
    w("| 順位キー | A-W の X | A-W の X | S0 の X（v5.6 の標準） |")
    w("")
    w("Q1 は v5.3 のスパンでは P2′（v5.4）、Q3 は v5.3 P3／v5.4 P3′、QA は v5.4 P1′ と同じスパン（AW-15 の位置だけ違う）。新しいのは Q2（間口 14.10 を維持して南北だけ縮める形）と Q4（階段中央の新族）。")
    w("")
    w("## 7. 案ごとの詳細")
    common = ["LDK は 1 つの RC 区画（西列南、Y2 の RC 壁なし）。K ゾーン（北 3,850 の帯、図の破線）は島 2,400＋通路 1,100×2。LD の窓 AW-LS（南）・AW-LW（西）、キッチン AW-10（西）。",
              "機械室は 2F 西列中段で K ゾーンの直上（PS-M が通る）。玄関は中央列南（ドア SD-1 W1,100、南面）。ジムは玄関ホールから Ts-45（W1,200、搬入兼用）。",
              "旧蓄電室区画はどの案にも室として存在しない（v5.6 の東列中段 y 6,300〜8,750 の 13.23 m² は、Y2 の撤去と東列の 2 段化で消える）。"]
    diff = {
        "Q1": "v5.6 → Q1: 間口 +200（X2 4,800→5,300、X3 8,500→9,000）、南北 −1,350（Y3 8,850→7,250、Y2 撤去・中央列だけ yC1=4,075）。東列 3 段→2 段（中段＝未割当 13.23・2F 前室＋未割当 15.79 を撤去）、LD＋K 2 室→LDK 1 室。主寝室・居室C・階段は東列北のまま。1F の主寝室と階段の間に LGS ふかし 400。",
        "Q2": "Q1 と同じ並びで、間口 14,100 は v5.6 と同じ（X2 5,200、X3 8,900 へ各 +400）、南北 −1,100（Y3 7,375）。LGS ふかし 350。",
        "Q3": "間口 +400、南北 −1,350（Y3 7,525）。2F シアター縦長（東端 x 10,300〜14,400 × y 100〜5,600）、前室＋機材収納を X3 側の帯 1,300 に。ジムの北の残り 7.29 m² を 未割当（1F 東）として残す。LGS ふかしは 2F 居室C 側に 250。",
        "Q4": "間口 +500、南北 −800（Y3 7,675、yC1 4,025）。階段を東列北から中央列中段（x 5,100〜7,600、y 4,125〜7,575）へ、トイレ・PS を中央列北へ、居室1 を中央列北から東列北へ（主寝室と収納 1,100 を挟んで並ぶ）。2F は居室D・居室C が東列北に並ぶ。ジムの北の残り 8.82 m² を 未割当（1F 東）として残す。",
        "QA": "参考。Q1 系の R1 に南面中央（中央列）3,800×900 の欠き込みを入れ、玄関ポーチを外形の内側に取り込む。入隅 4 か所。",
        "QB": "参考。R1 のまま南北を 11,650（−14.7%）まで縮める。軸 ±15%・延床下限なしの枠で成立。",
    }
    for i in IDS:
        r = rows[i]
        p, m, x = r["p"], r["m"], r["s"]
        w("")
        w(f"### {i} = {r['fam']}（{r['name']}）")
        w("")
        w(f"- 壁芯外形: {x['bbox'][0]:,}×{x['bbox'][1]:,} mm（1F・2F" + ("同一矩形" if i != "QA" else "とも南面中央に欠き込みのある凹形") + f"）、グリッド {x['grid']}、パラメータ {x['params']}")
        w("- RC 線: " + "、".join(f"{'V x' if l[0] == 'y' else 'H y'}={int(l[1]):,} [{int(l[2]):,}–{int(l[3]):,}]" for l in x["lines"]))
        if x["kzone"]:
            w(f"- K ゾーン: {x['kzone']}")
        w(f"- 変更点: {diff[i]}")
        if x["notes"]:
            w("- 備考: " + "／".join(x["notes"]))
        w(f"- 延床 {x['floor']:.2f} m²・X S0 {x['cost']['S0']['X']:,}／A-W {x['cost']['A-W']['X']:,}／A-S {x['cost']['A-S']['X']:,} 万円")
        w(f"- 図: ![{i} 1F](v57_{i}_1F.png) ![{i} 2F](v57_{i}_2F.png)（[1F](v57_{i}_1F.png)・[2F](v57_{i}_2F.png)）")
        w("")
        w("| 階 | 室 | 内法矩形 (x0,y0,x1,y1) mm | m² | 畳 |")
        w("|---|---|---|---:|---:|")
        for f in ("1F", "2F"):
            for rm in p.rooms:
                if rm["floor"] != f:
                    continue
                a_ = p.area(rm)
                w(f"| {f} | {rm['name']} | {' + '.join(str(tuple(q)) for q in rm['rects'])} | {a_:.2f} | {a_ / TAT:.1f} |")
    w("")
    w("共通（Q1〜Q4）:")
    for t in common:
        w(f"- {t}")
    w("")
    w("## 8. 推奨順")
    w("")
    n = {i: s[i] for i in IDS}
    dS = lambda i: n[i]["cost"]["S0"]["X"] - n["Q1"]["cost"]["S0"]["X"]  # noqa: E731
    why = {
        "Q1": f"矩形で延床・費用が最小（S0 {n['Q1']['cost']['S0']['X'] - bx['S0']['X']:+,} 万円、A-W {n['Q1']['cost']['A-W']['X'] - bx['A-W']['X']:+,}）。1F 余剰 0、偏心率 最大 {max(n['Q1']['ecc']):.3f}、外皮も 4 案で最小。南北 12,300 は −10% の下限まで 15 mm（§9）。",
        "Q2": f"Q1 より {dS('Q2'):+,} 万円（S0）だが、間口 14.10m を v5.6 から変えないので S0 の敷地幅・カーポート・門・塀の東西方向の取り合いが v5.6 のまま使え、S0 の敷地面積は 4 案で最小（{n['Q2']['cost']['S0']['site']:.2f} m²）。南北の余裕（下限まで 265 mm）もある。",
        "Q3": f"シアターを縦長（スクリーン軸 5.5m）にしたい場合。{dS('Q3'):+,} 万円（S0、対 Q1）、2F の余剰が 25 m² の 1 単位に届かない（{n['Q3']['sur']['2F'][0]:.2f}）。",
        "Q4": f"階段を家の中央に置き、2F 最遠歩行 {n['Q4']['walk']:.1f}m（他 {n['Q1']['walk']:.1f}m）・寝室を東列北にまとめる動線優先の案。延床が {n['Q4']['floor'] - n['Q1']['floor']:.1f} m² 大きく {dS('Q4'):+,} 万円（S0、対 Q1）で、効率では最下位。新族として性格の違いを示すために残す。",
    }
    for k, i in enumerate(REC, 1):
        w(f"{k}. **{i}**: {why[i]}")
    qa, qb = n["QA"], n["QB"]
    w(f"- 参考 QA（凹）: Q1 より延床 {qa['floor'] - n['Q1']['floor']:+.2f} m²・S0 {qa['cost']['S0']['X'] - n['Q1']['cost']['S0']['X']:+,} 万円（約 0.5%）。差は誤差の範囲で、入隅 4 か所・外皮 {qa['env'] - n['Q1']['env']:+.1f} m²・偏心率 最大 {max(qa['ecc']):.3f} の不利があり「矩形より明確に有利」とは言えない → 参考に留める。")
    w(f"- 参考 QB（±10% 超）: 南北 {qb['bbox'][1] / 1000:.2f}m（{100 * (qb['bbox'][1] / Y0 - 1):.1f}%）。Q1 より延床 {qb['floor'] - n['Q1']['floor']:+.2f} m²・S0 {qb['cost']['S0']['X'] - n['Q1']['cost']['S0']['X']:+,} 万円。変更量の制約を緩めても延床の削減は小さい。")
    w("")
    w("## 9. 確認が要る項目")
    w("")
    for t in [
        "**2F の余剰 約 25 m²**: 同一矩形では消せない（§5）。消すなら 2F の一部をセットバック（屋上テラス化）する凹凸のある形になり、追加指示と相反する。施主に「2F 25 m² の用途（納戸・将来室）を決めるか、2F セットバックを許すか」を確認する。2F の余剰は 4 区画に分かれ、1 室で 25 m² のまとまりにはならない。",
        "**南北の下限**: Q1・Q3・QA は南北 12,300 で −10% の下限 12,285 まで 15 mm。施工誤差・仕上げの扱い次第で Q2（12,550）を推す理由になる。",
        "**順位キー**: S0 の X を第 1 キーにした（v5.6 の標準）。A-W を第 1 キーにすると QA が最安（30,047）で、矩形の順位（Q1→Q2→Q3→Q4）は変わらない。",
        "**延床 −10% の下限**: どの矩形族も形の下限が 346.44 より上（R1 351.78）。「変更量 ±10%」は延床側では効いておらず、南北の軸側（12,285）が効いている。",
        "**1F の余剰**: Q1・Q2 は 0。Q3・Q4 はジムの北の残り（7.29・8.82）を未割当で残した（ジム倉庫として使える）。",
        "**2 列（中央列なし）・間口 12.7m 級の縦長**: 部品（水回り・玄関の経路）を新しく作る必要があり今回は族にしていない。S0 では敷地が小さくなる方向だが、R1 の間口別の結果から、延床の増加が上回る見込み。",
        "**LEGAL**: v5.3 と同様、スタディの案には `house_legal` を流せない。確かめたのは採光窓の有無・廊下 1,100・階段・RC 区画・防音・上下の配置まで。斜線・採光の有効面積・換気・建蔽率・容積率は本番化のとき（LEGAL で不適合 0 を確認）。",
        "**階段下収納（1.0〜1.6m）**: スタディのモデルは階段を 2,500×長さの矩形で扱い、階段下収納は数えていない（本番化で UNDER_STAIR を起こす）。",
        "**Wi-Fi・排水・外断熱**: PS の上下同位置・機械室直下の PS/K ゾーンは判定済み。Wi-Fi の再配置・排水勾配・外断熱の納まりは本番化のとき。",
        "**S0 の外構**: 塀は外形の差で補正、アプローチは玄関ドアの位置で再計算、カーポート（W8,800、x 5,545〜14,345）・門・ゴミ庫・土間・設備・管は v5.6 と同じとした。外形が変わるとカーポートと門の位置の見直しが要る（本番化のとき）。",
        "**機械室の直下**: 全案で機械室は K ゾーンの直上。床の防振・遮音（v5.3 と同じ要確認）。",
        "**Q4 の扱い**: 効率は最下位だが「蓄電室がないので東列北を寝室 2 室にできる」新しい族として残した。効率だけで 4 案を選ぶなら、Q4 の代わりに R1 の 13.9m×12.85m（357.23 m²・S0 34,035）を入れる案もある。",
        "**3D・CG・DXF**: スタディのため作らない。",
        "「4 つ程度」の解釈（矩形の本案 4＋参考 2）、「長方形を維持」の解釈（1F・2F とも同一の矩形、2F のセットバックもしない）は仕様担当の判断で、依頼者に未確認。",
    ]:
        w(f"- {t}")
    w("")
    return "\n".join(L) + "\n"


# ================================================================== main
def main(argv):
    if "--search" in argv:
        py = sys.executable
        for args in (["R1", "R2", "R3"], ["N4"], ["R1", "R2", "R3", "--relax"]):
            subprocess.run([py, str(HERE / "search57.py")] + args, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
    plt = V._font()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = run_all()
    b = baseline()
    for i in IDS:
        r = rows[i]
        if r["R"]:
            raise SystemExit(f"{i} が判定に落ちた: {r['R']}")
        spec = dict(id=i, fam=r["fam"], name=r["name"])
        for f in ("1F", "2F"):
            V.draw(plt, spec, r["p"], r["m"], r["c"], f, OUT / f"v57_{i}_{f}.png")
    (OUT / "v57_patterns.md").write_text(md(rows, b), encoding="utf-8")
    for i in IDS:
        x = rows[i]["s"]
        c = x["cost"]
        print(f"{i} {x['bbox']} 延床 {x['floor']:.2f} X S0/A-W/A-S {c['S0']['X']}/{c['A-W']['X']}/{c['A-S']['X']} ecc {max(x['ecc']):.3f} UA {x['ua']:.4f} "
              f"余剰 {x['sur']['1F'][0]}/{x['sur']['2F'][0]}")


if __name__ == "__main__":
    main(sys.argv[1:])
