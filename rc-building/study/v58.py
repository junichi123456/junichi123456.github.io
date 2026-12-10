#!/usr/bin/env python3
"""v5.8 の検討資料: 廊下幅 2 区分（玄関→階段 1.1m・他 1.0m）・1F 居室1 撤去・主寝室 6.0 畳で組み直した矩形 4 案（U1〜U4）と参考 2 案（UA 凹形・UB ±10% 超）。
本番は v5.6（src/layout_v55.py）のまま。

study/v58/（model58・families58・search58・select58）で案を生成・判定・費用計算し、次を出力する。
  docs/study/v58_patterns.md                    解釈・件数・比較表・余剰・廊下幅・案ごとの室表・推奨順・確認事項（手で編集しない）
  docs/study/v58_{U1,U2,U3,U4,UA,UB}_{1F,2F}.png  1F・2F の略平面図（寸法入り、計 12 枚。廊下には幅を赤字で添える）

  python3 study/v58.py            # 再生成（冪等。時刻は書かない）。探索の件数は study/v58/ の保存結果を読む
  python3 study/v58.py --search   # 先に全探索（約 4 分）と select58 を走らせて study/v58/ に保存してから再生成
作図は study/v53.py の _font()・draw() を使う（study/v57.py と同じ方法）。
"""
import csv
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent / "v58"
sys.path.insert(0, str(HERE))
import model58 as G58  # noqa: E402
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import select58 as S  # noqa: E402

_spec = importlib.util.spec_from_file_location("study_v53_entry", ROOT / "study" / "v53.py")
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)

OUT = ROOT / "docs" / "study"
TAT = V.TAT
IDS = [s[0] for s in S.SEL]
REC = ["U1", "U2", "U3", "U4"]
V57MAP = {"U1": "Q1", "U2": "Q1", "U3": "Q3", "U4": "Q4"}


# ================================================================== 計算
def fence_m(p):
    d = M.outer_dims(p)
    return G.FENCE_V56 + 2 * (d[0] + 4.0 - G.LX_V56) + 2 * (d[1] + 14.0 - G.LY_V56)


def evaluate(lab, fam, prm, name):
    p, R, m, c = S.run(lab, fam, prm, name, relax=(lab in S.RELAXED))
    s = S.summary(p, m, c)
    s.update(id=lab, fam=fam, params=prm, name=name, R=R, fence=fence_m(p))
    return dict(id=lab, fam=fam, name=name, p=p, m=m, c=c, s=s, R=R)


def run_all():
    return {lab: evaluate(lab, fam, prm, name) for lab, fam, prm, name in S.SEL}


def baseline():
    """v5.6 本番: gen_v56 の実測。偏心率は本番 House の performance.seismic。取れなければ gen_v56 の値。"""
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


def v57_rows():
    """v5.7 の 6 案（数値のみ。study/v57/patterns57.json）。"""
    js = json.loads((ROOT / "study" / "v57" / "patterns57.json").read_text(encoding="utf-8"))
    return {k: js[k] for k in ("Q1", "Q2", "Q3", "Q4", "QA", "QB")}


# ================================================================== 作図（v53.draw に廊下の幅を足す）
class _PltProxy:
    """V.draw が plt.subplots で作る Axes に、保存の直前で廊下の幅（赤字）を足す。"""

    def __init__(self, plt, p, floor):
        self._plt, self._p, self._floor = plt, p, floor

    def __getattr__(self, k):
        return getattr(self._plt, k)

    def subplots(self, *a, **kw):
        fig, ax = self._plt.subplots(*a, **kw)
        orig = fig.savefig

        def save(*aa, **kk):
            for r in self._p.rooms:
                if r["floor"] != self._floor or r["role"] != "circ":
                    continue
                for q in r["rects"]:
                    w, h = q[2] - q[0], q[3] - q[1]
                    wid = min(w, h)
                    if w >= h:
                        ax.text((q[0] + q[2]) / 2, q[1] + 90, f"幅 {wid:,}", ha="center", va="bottom", fontsize=4.6, color="#b00000", zorder=8)
                    else:
                        ax.text((q[0] + q[2]) / 2, q[3] - 90, f"幅 {wid:,}", ha="center", va="top", fontsize=4.6, color="#b00000", zorder=8)
            return orig(*aa, **kk)
        fig.savefig = save
        return fig, ax


# ================================================================== 探索結果の読み込み
def _blocks(txt):
    return re.split(r"^## ", txt, flags=re.M)[1:]


def parse_search(fname):
    """search58 の出力から族ごとの件数・却下理由・合計行・範囲・上位 15 を取る。"""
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


SEARCHES = (("search58_T1_T2_T3_T4_T5_T6_out.txt", "本案の族（T1〜T6、軸 ±10%・延床 346.44〜423.42 m²）"),
            ("search58_N5_out.txt", "参考・凹形の族（N5）"),
            ("search58_relax_T1_T2_T3_T4_T5_T6_out.txt", "参考枠（T1〜T6、軸 ±15%・延床の下限なし）"))


def search_section():
    L = []
    for fname, title in SEARCHES:
        d = parse_search(fname)
        L += [f"### {title}", ""]
        if d is None:
            L += [f"（study/v58/{fname} がありません。`python3 study/v58.py --search` で作成）", ""]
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


def t5_by_span():
    """T5 の X ごとの最良（search58_T1_T2_T3_T4_T5_T6_rows.csv は順位キー順）。"""
    f = HERE / "search58_T1_T2_T3_T4_T5_T6_rows.csv"
    if not f.exists():
        return []
    seen = {}
    with open(f, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["fam"] == "T5":
                seen.setdefault(int(r["X"]), r)
    pick = (13700, 13800, 13900, 14000, 14100, 14200, 14500)
    L = ["| X×Y | W/C/E | 延床 m² | S0 X 万円 | 余剰 1F/2F m² |", "|---|---|---:|---:|---|"]
    for x in pick:
        r = seen.get(x)
        if r:
            L.append(f"| {x:,}×{int(r['Y']):,} | {r['W']}/{r['C']}/{r['E']} | {float(r['floor']):.2f} | {int(r['X0']):,} | {r['sur1']}/{r['sur2']} |")
    return L


def fam_best(fname):
    """族ごとの最小延床（成立）と件数: 本探索の out から。"""
    d = parse_search(fname)
    return {x["fam"]: x for x in d["fams"]} if d else {}


# ================================================================== md
def _ecc(x):
    return "/".join(f"{v:.3f}" for v in x["ecc"])


def _wall(x):
    return "/".join(f"{v:.2f}" for v in x["wall"])


def _unit(sp):
    return f"{sp[0]:.2f}（{sp[1]}＋{sp[2]:.2f}）"


def _cor_groups(s, p):
    """廊下の幅の区分: 1F 経路（1,100）・1F 他（1,000）・2F（1,000）・bay。"""
    cor = s["cor"]
    path = [k[3:] for k, v in cor.items() if k.startswith("1F ") and v == 1100]
    oth1 = [k[3:] for k, v in cor.items() if k.startswith("1F ") and v == 1000]
    f2 = [k[3:] for k, v in cor.items() if k.startswith("2F ")]
    bay = [(a[1], tuple(a[2])) for a in getattr(p, "bay", [])]
    return path, oth1, f2, bay


K_ROWS = [
    ("K1", "「玄関から階段にかけて接続している廊下」", "1F で **玄関ホールから階段（1F 階段室の入口）までの経路上にある、role=circ の部屋（廊下）**。玄関ホール自体はホール（4 畳）で、廊下ではないので対象外（幅は従来どおり）。経路は 1F の扉・開口（open_links）を circ だけ通って BFS で求め、`p.path1f` と一致することを検査する。2F には玄関がないので 2F の廊下はすべて「そうでない廊下」。"),
    ("K2", "経路の廊下の幅", "**有効 1,100**（すべての矩形の短辺 ≧1,100。宣言幅 1,100）。指示どおり。v5.7 と同じ。"),
    ("K3", "それ以外の廊下の幅", "**有効 1,000 ちょうど**（すべての矩形の短辺 =1,000）。ただし 2F 階段ホール前の「溜まり（bay）」2,500×1,100 は階段の降り口の踊り場相当として 1,100 のまま残す（廊下の「幅」ではなく階段前の待避・回転スペース）。縮めた分を外形・延床の削減に使うのが目的。"),
    ("K4", "2F 中央の廊下（1F の経路廊下の真上）", "1,000。1F 1,100 との差 100 は **両側 LGS ふかし 50 ずつ**（トイレ・PS は上下同位置のまま）。RC 壁は上下で通し、仕上げ側で吸収。"),
    ("K5", "階段の有効幅", "**1,200 のまま**（変更しない）。指示の対象は「廊下」。階段は要件（有効 1.2m・階段下収納 1.0〜1.6m）どおり。"),
    ("K6", "キッチン通路（アイランド両側 1,100）", "**1,100 のまま**（K ゾーン 4,600×3,850＝アイランド 2,400＋通路 1,100×2 は変えない）。作業通路で「廊下」ではない（2 人作業・食洗機扉の開放）。仮に 1,000 にしても ±10% の延床下限（346.44）が効いており、U1 では延床が ≦0.4 m² しか減らない（下限に当たる）。"),
    ("K7", "0.8m 級の設備通路", "**変更しない**（洗面・ランドリー脇、収納前など。廊下ではなく室内の通路・機器前スペース）。"),
    ("K8", "1F 居室1 の撤去・主寝室 6.0 畳", "1F の寝室は **主寝室 1 室のみ**、内法 **9.72 m²（6.0 畳）±0.162 m²（±0.1 畳）＝9.558〜9.882 m²**。居室1 の跡は (a) 主寝室をそこへ移す（U1）か、(b) 主寝室は v5.7 の位置で 5→6 畳に広げ、跡を **未割当（1F …）** として残す（U2〜U4）。未割当の第 1 候補用途は **ファミリークローゼット／納戸**、窓は残して将来の居室化（介護・来客）に備える。用途の確定はユーザー確認（§9）。"),
    ("K9", "寝室数", "主寝室 1（1F）＋2F 居室 A〜D 4＝**計 5**（v5.7 の 6 から 1 減）。主寝室は **1F 唯一の寝室**（高齢期・バリアフリーの拠点。浴室・トイレ・LDK と同一階）。"),
]

LEGAL_ROWS = [
    ("法令の廊下幅（令 119 条）", "適合（適用外）", "令 119 条（廊下幅）は特殊建築物等が対象。2 階建て専用住宅（延床 <1,000 m²、非特殊建築物）は適用外。1.0m は問題なし。"),
    ("直通階段（令 120・121 条）", "適合（適用外）", "2 階建て住宅で 2F 居室の床面積は基準未満。直通階段 1 か所で可。階段は 1 か所・有効 1,200 のまま。"),
    ("2F の避難歩行距離", "適合", "2F 最遠の居室扉→階段降り口 U1 18.6 m・U2 18.6・U3 18.7・U4 15.4（v5.6 19.7）。法の歩行距離（50m 級）を十分下回る。"),
    ("住宅性能表示 高齢者等配慮（等級 5 の通路 ≧850）", "適合", "1.0m 廊下に手すり（出 100 程度）を付けても有効 ≧850（≈900）。1F の玄関→主寝室は U1〜U3 で全区間 1,100（U4 は 1,000 区間を通る）。"),
    ("車いす", "適合（1F）", "1F の主動線（玄関ホール→廊下→主寝室・トイレ・LDK）は U1〜U3 で 1,100。車いすの 90° 曲がりは 1,100 で可、1,000 は介助前提。2F は階段のため車いす想定外。"),
    ("ジムの搬入", "適合（不変）", "玄関ホールから直接（扉 Ts-45 W1200）。廊下幅の変更の影響なし（model57 の gym_access 検査）。"),
    ("洗濯機の搬入", "適合", "廊下（北）（1F・経路 1,100）または LDK 経由でランドリーへ。"),
    ("2F の家具搬入", "適合／要確認", "階段 1,200 → 2F 廊下 1,000 → 室扉 800。ベッド・大型収納は分割または吊り込み不要の寸法で可。U1 は居室C が階段ホールの溜まり（1,100）から直接入るので搬入が易しい。"),
    ("機械室（2F）の機器搬入", "要確認", "MD-1（W1000 級）は 1,000 廊下を長く通る。**分割搬入（据付時に組立）を前提**として設備業者に確認。"),
    ("防音・緩衝", "適合／要確認", "シアター・ジム・寝室の間の緩衝（収納・RC 壁）は v5.7 の考え方を維持。U1 の 2F 居室C は階段ホールに直接面する（音の通り道）→ 扉を防音仕様にする旨を注記。"),
    ("2F 未割当（2F 東）への扉（U1）", "要確認", "Y3 の RC 壁を抜く扉の有効が 650（収納・未割当の扉は ≧500 で可とする既存ルールには適合）。居室化するなら 800 に広げる。"),
]

DIFF = {
    "U1": "v5.7 Q1 → U1: 主寝室を中央列北（旧 居室1 の場所）へ移し、旧 主寝室の場所（東列北）は 未割当（1F 北東）8.46 m²。2F 居室C は階段ホール前の溜まり（bay 2,500×1,100）から直接入れ、L 字の東廊下を省く。2F 廊下は 1,000（中央は両側 LGS ふかし 50）。X2 5,300→5,200、X3 9,000→8,900、東列 E 5,400→5,200、南北 12,300 のまま、Y3 7,250→7,375。",
    "U2": "v5.7 の位置（階段の横）のまま主寝室を 5→6 畳にすると東列 E が 5,300→5,500 に広がる。中央列北は 未割当（1F 北中央）12.51 m²、ジムの北の残りは 未割当（1F 東）5.04。2F 東廊下は L 字（bay＋1,000）、居室C と階段の間に LGS ふかし 250。",
    "U3": "外形は v5.7 Q3 と同じ。シアター縦長（東端 x 10,300〜14,400）、前室＋機材収納を X3 側の帯に。居室1 撤去分は 1F 北中央の未割当 11.81 に変わり、廊下 1,000 化分は 2F の未割当に吸収（Q3 の X 寸法は主寝室ではなく縦長シアターで決まる）。LGS ふかし 300。",
    "U4": "階段中央（中央列中段、x 5,000〜7,500）・主寝室は東列北の東端（収納を挟んで居室D・居室C と同じ東列）。1F の廊下は経路の 廊下（中央）だけ 1,100、廊下（北）・廊下（東）は 1,000。2F 歩行 15.4m で最短。1F 東列北は 主寝室 9.72＋未割当（1F 北東）11.04。",
    "UA": "参考。U1 系の T5 に南面中央（中央列）3,800×900 の欠き込みを入れ、玄関ポーチを外形の内側に取り込む（N5）。入隅 4 か所。",
    "UB": "参考。U1 系の T5 のまま南北を 12,000（−12.1%）、延床 343.20（−10.8%）まで縮める。軸 ±15%・延床の下限なしの枠で成立。",
}


def md(rows, b, v57):
    s = {i: rows[i]["s"] for i in IDS}
    P = {i: rows[i]["p"] for i in IDS}
    L = []
    w = L.append
    u1 = s["U1"]
    bx = b["cost"]
    X0, Y0 = b["bbox"]
    w("# v5.8 廊下幅 2 区分・1F 居室1 撤去・主寝室 6.0 畳の間取り最適化（矩形 4 案 U1〜U4＋参考 2 案）")
    w("")
    w("> このファイルは `python3 study/v58.py` が生成する（手で編集しない）。スタディのみ。**本番は v5.6**（`src/layout_v55.py`、壁芯 14.10×13.65 m・延床 384.93 m²）のまま。")
    w("")
    w("## 1. 解釈")
    w("")
    w("依頼（原文）: 「玄関から階段にかけて接続している廊下に限り1.1mとし、そうでない廊下の幅は1.0mに縮減します。また、1階の居室1は撤去します。それに伴い、主寝室を6.0畳に拡張します。」")
    w("基準: 本番 v5.6（壁芯 14.10×13.65 m、延床 384.93 m²）、v5.7 スタディ（Q1〜Q4・QA・QB）。")
    w("")
    w("| # | 項目 | 決定・根拠 |")
    w("|---|---|---|")
    for k, a, t in K_ROWS:
        w(f"| {k} | {a} | {t} |")
    w("")
    w("### 1.1 LEGAL・使い勝手の確認")
    w("")
    w("| 観点 | 判定 | 内容 |")
    w("|---|---|---|")
    for a, j, t in LEGAL_ROWS:
        w(f"| {a} | {j} | {t} |")
    w("")
    w("### 結論の要旨")
    w("")
    w(f"- 矩形・±10% 以内で延床が最小になるのは **{u1['floor']:.2f} m²（{u1['bbox'][0] / 1000:.2f}×{u1['bbox'][1] / 1000:.2f}m、各階 {u1['floor_each']:.2f} m²、v5.6 比 {u1['floor'] - b['floor']:.2f} m²＝{100 * (u1['floor'] / b['floor'] - 1):.1f}%）**（U1）。S0 の X は {u1['cost']['S0']['X']:,} 万円（v5.7 Q1 比 {u1['cost']['S0']['X'] - v57['Q1']['cost']['S0']['X']:+,}・v5.6 比 {u1['cost']['S0']['X'] - bx['S0']['X']:+,}）。")
    w(f"- 廊下を 1.0m にした効果は、主寝室を中央列北へ移した上で 2F 居室C を階段ホールの溜まりから入れて L 字の東廊下を省く形（T5）で現れる。T1（L 字廊下のまま）は 349.32 m²、T5 は 346.86 m²（−2.46 m²）。")
    w(f"- 延床の下限 346.44 m² に張り付く（U1 は {u1['floor'] - 346.44:+.2f} m²）。南北 12,300 は −10% の下限 12,285 の 15 mm 上。参考の UB（−12.1%）は {s['UB']['cost']['S0']['X'] - u1['cost']['S0']['X']:+,} 万円だが条件外。")
    w("")
    w("## 2. 方法")
    w("")
    w("### 2.1 モデル（`study/v58/model58.py`）")
    w("")
    w("- `G.check`（= model53.check ＋ ジム搬入）を呼び、次の 2 種のメッセージだけを外す（`_drop`）: `1F 1F 寝室 の数 1≠2`（居室1 撤去で 1 室になるため）、`… の幅 … < 1,100`（廊下の一律 1,100 判定。代わりに `corridor_check` で判定）。")
    w("- 追加の判定: `master_check`（1F の bed は「主寝室」1 室のみ、面積 9.558〜9.882）／`corridor_check`（経路の廊下 = `p.path1f` は宣言 1,100・全矩形の短辺 ≧1,100。他の廊下は宣言 1,000・全矩形の短辺 =1,000。`p.bay` に登録した 2F 階段前の溜まり 1,100 だけ例外）／経路検査（玄関ホール→階段の BFS（circ のみ通過）で得た廊下の集合 = `p.path1f`）／寝室数 = 5。")
    w("- 追加の指標: `walk1F`（玄関扉中心→階段入口のマンハッタン距離 m）、`path1f`、`cor`（廊下ごとの宣言幅）、`cor_area`（階ごとの廊下面積）。")
    w("- 費用・敷地・UA・偏心率・余剰は model57（S0・A-W・A-S、中×中、`finance/land_option.py`）をそのまま使う。")
    w("- 校正（`gen_v56` を入れた実測）: 延床 {:.2f}・建築面積 {:.2f}・外皮 {:.1f}・UA_tb {:.4f}・余剰 1F {:.2f}／2F {:.2f}・X S0 {:,}／A-W {:,}／A-S {:,}。".format(
        b["floor"], b["foot"], b["env"], b["ua"], b["sur"]["1F"][0], b["sur"]["2F"][0], bx["S0"]["X"], bx["A-W"]["X"], bx["A-S"]["X"]))
    w("")
    w("### 2.2 族（`study/v58/families58.py`、v5.7 の R1/R2/R3/N4 を下敷きに組み直し。1F=2F 同一矩形、N5 のみ南面中央の欠き込み）")
    w("")
    w("X は 3 列（西 W・中央 C・東 E）、Y は 2 段（南の行・北の行、境界 Y3）。")
    w("")
    w("| 族 | 元 | 1F 主寝室の位置 | 2F 居室C | シアター |")
    w("|---|---|---|---|---|")
    w("| T1 | R1 | 中央列北（旧 居室1 の場所。旧 主寝室の場所は 未割当（1F 北東）） | L 字廊下（bay＋1,000）から | 横長 |")
    w("| T5 | R1 | 同上 | **階段前の溜まり（bay）から直接**（廊下を省く） | 横長 |")
    w("| T4 | R1 | 東列北・階段の横（v5.7 と同じ。中央列北は 未割当（1F 北中央）） | L 字廊下から | 横長 |")
    w("| T2 | R2 | 中央列北 | L 字廊下から | 縦長 |")
    w("| T6 | R2 | 東列北・階段の横 | L 字廊下から | 縦長 |")
    w("| T3 | R3 | 東列北の東端（階段中央） | 中央北 | 横長（R3 型） |")
    w("| N5 | N4 | T5 と同じ＋南面中央 欠き込み 900–1500 | bay から | 横長 |")
    w("")
    w("- D（南北）は 12,250–15,050 の 50 刻み（`--relax` では 11,600 から、軸 ±15%・延床下限なし）。")
    w("- 部品: `core_block`（1F 中央廊下 1,100、2F 1,000・ふかし 50×2）、`north_c_block`（北の行の中央：廊下を南、室を東、収納を西 ≧600）、`stair_east_block`（2F は entry=\"cor\" で L 字 [bay 2,500×1,100＋1,000]、entry=\"bay\" で bay のみ・居室C を bay から）、`two_bed_block`・`center_stair_block`・`center_north_block`・`theater_r3`（T3）、`west_2f`/`west_n_2f`（2F 西の廊下 1,000）。")
    w("- 主寝室の幅は 25 刻み、2F 居室は 50 刻みで目標（9.72／9.30）に最も近い値を選ぶ。")
    w("")
    w("### 2.3 評価順（search57 と同じ `key`）")
    w("")
    w("S0 の X（土地＋建物）→ 延床 → A-W の X → 外皮 → UA → 偏心率 → 余剰。延床は ±10%（346.44〜423.42）、軸は ±10%（X 12,690–15,510、Y 12,285–15,015）。")
    w("")
    w("## 3. 探索の件数")
    w("")
    L += search_section()
    w("### 主な却下理由と、試して族にしなかった案")
    w("")
    w("- 組み立て不可（多い順）: `#F 主寝室が入らない`（最多。6.0 畳を幅×奥行の刻みで作れない）、`LDK # が上限を超える`（LDK 占有 ≦15%）、`北の行の奥行 # < #`、`階段区画の余り`、`#F 居室Cが入らない`、`シアター#×# が不適`、`前室`。")
    w("- 要件不適合: `#F 廊下↔ランドリー の接する長さ # < 扉`、`#F 前室↔シアター`、`#F RC 区画の短辺 # > #`、`#F 廊下↔未割当 の接する長さ`／`が接していない`（T5）。")
    w("- Y3 を段違いにして北の行を浅くする → 廊下↔ランドリー・廊下↔未割当の扉接触が成立しない。")
    w("- 2F 居室C を 2F 西列北へ移す → 西列 W ≧5,900 が必要で外形が増える。")
    w("- 2 列構成 → シアター 14 畳＋前室とジム 20 畳が同じ行に入らず、LDK 上限・偏心率で不可。")
    w("")
    w("### 縮小の分解（v5.7 Q1 → U1）と T5 の X 別最良")
    w("")
    w("Q1 351.78 →（主寝室を中央列北へ＋2F 廊下 1,000）T1 349.32（−2.46）→（2F 居室C を階段前の溜まりから入れて L 字廊下を省く）T5 346.86（−2.46）。T5 の X 別最良（`search58_T1_T2_T3_T4_T5_T6_rows.csv` から）:")
    w("")
    L += t5_by_span()
    w("")
    w("D=12,300 は −10% 境界（12,285）の 15 mm 上。境界ぎりぎりが気になる場合の次点は 14,000×12,400（+2 万円）・13,900×12,500（+4 万円）（§9）。")
    w("")
    w("## 4. 比較表（実測）")
    w("")
    w("費用は万円（中×中・2026 年の実質・税込）。偏心率・壁量は 1F-X／1F-Y／2F-X／2F-Y の順。余剰は 25 m² 単位＋端数。")
    w("")
    w("| 指標 | v5.6 本番 | " + " | ".join(i + ("（凹・参考）" if i == "UA" else "（±10% 超・参考）" if i == "UB" else "") for i in IDS) + " |")
    w("|---|---:|" + "---:|" * len(IDS))

    def row(label, bv, fn):
        w(f"| {label} | {bv} | " + " | ".join(fn(s[i]) for i in IDS) + " |")
    row("壁芯 X×Y（mm）", f"{X0:,}×{Y0:,}", lambda x: f"{x['bbox'][0]:,}×{x['bbox'][1]:,}")
    row("軸の変更量（東西／南北）", "—", lambda x: f"{100 * (x['bbox'][0] / X0 - 1):+.1f}%／{100 * (x['bbox'][1] / Y0 - 1):+.1f}%")
    row("族・W/C/E・D（mm）", "—", lambda x: x["fam"] + "・" + "{W}/{C}/{E}・{D}".format(**x["params"]) + (f"（欠き込み {x['params']['notch']}）" if "notch" in x["params"] else ""))
    row("**延床 m²**（v5.6 比）", f"{b['floor']:.2f}", lambda x: f"{x['floor']:.2f}（{x['floor'] - b['floor']:+.2f}）")
    row("各階の床 m²（1F＝2F）", f"{b['floor_each']:.2f}", lambda x: f"{x['floor_each']:.2f}")
    row("建築面積 m²", f"{b['foot']:.2f}", lambda x: f"{x['foot']:.2f}")
    row("外皮 m²", f"{b['env']:.1f}", lambda x: f"{x['env']:.1f}")
    row("UA_tb（<0.26）", f"{b['ua']:.4f}", lambda x: f"{x['ua']:.4f}")
    row("窓 m²", f"{b['win']:.2f}", lambda x: f"{x['win']:.2f}")
    row("偏心率（≦0.13）", _ecc(b), _ecc)
    row("壁量（≧12）", _wall(b), _wall)
    row("動線面積 m²（比）", f"{b['circ']:.2f}（{b['circ_ratio']:.1f}%）", lambda x: f"{x['circ']:.2f}（{x['circ_ratio']:.1f}%）")
    row("廊下面積 1F／2F m²", f"{b['cor_area']['1F']:.2f}／{b['cor_area']['2F']:.2f}", lambda x: f"{x['cor_area']['1F']:.2f}／{x['cor_area']['2F']:.2f}")
    row("2F 最遠歩行 m／1F 玄関→階段 m", f"{b['walk']:.1f}／—", lambda x: f"{x['walk']:.1f}／{x['walk1']:.1f}")
    row("階段の踊り場 mm", f"{b['landing']:,}", lambda x: f"{x['landing']:,}" if x["landing"] else "-")
    row("LDK m²（K ゾーン／LD 専有／o_used）", "LD 21.16＋K 17.71", lambda x: f"{x['ldk']:.2f}（{x['kz']:.2f}／{x['ldex']:.2f}／{x['oused']:.3f}）")
    row("ジム搬入", "ホールから", lambda x: {0: "ホールから扉 1 枚", 1: "廊下 1 本を介す"}.get(x["gym_hops"], "-"))

    def mbed(i):
        p = P[i]
        return "／".join(f"{p.area(r):.2f}" for r in p.rooms if r["floor"] == "1F" and r["role"] == "bed")
    w("| 1F 主寝室 m²（6.0 畳 9.558〜9.882） | 居室 8.16×2 室 | " + " | ".join(mbed(i) for i in IDS) + " |")
    row("敷地 S0／A-W／A-S m²", f"{b['cost']['S0']['site']:.2f}／{b['cost']['A-W']['site']:.2f}／{b['cost']['A-S']['site']:.2f}",
        lambda x: f"{x['cost']['S0']['site']:.2f}／{x['cost']['A-W']['site']:.2f}／{x['cost']['A-S']['site']:.2f}")
    row("S0 外構（うち塀の延長）", f"{b['cost']['S0']['outer']:,}（{b['fence']:.2f}m）", lambda x: f"{x['cost']['S0']['outer']:,}（{x['fence']:.2f}m）")
    row("建物／土地（S0）", f"{b['cost']['S0']['build']:,}／{b['cost']['S0']['land']:,}", lambda x: f"{x['cost']['S0']['build']:,}／{x['cost']['S0']['land']:,}")
    row("**X S0**（v5.6 比）", f"{bx['S0']['X']:,}", lambda x: f"{x['cost']['S0']['X']:,}（{x['cost']['S0']['X'] - bx['S0']['X']:+,}）")
    row("X A-W（v5.6 比）", f"{bx['A-W']['X']:,}", lambda x: f"{x['cost']['A-W']['X']:,}（{x['cost']['A-W']['X'] - bx['A-W']['X']:+,}）")
    row("X A-S（v5.6 比）", f"{bx['A-S']['X']:,}", lambda x: f"{x['cost']['A-S']['X']:,}（{x['cost']['A-S']['X'] - bx['A-S']['X']:+,}）")
    row("30 年総額 S0", f"{bx['S0']['total30']:,}", lambda x: f"{x['cost']['S0']['total30']:,}")
    w("")
    w(f"v5.6 の列は `gen_v56()` の実測。偏心率は{b['ecc_note']}。")
    w("")
    w("### 4.1 v5.7 の 6 案（数値は `study/v57/patterns57.json`）")
    w("")
    w("| 項目 | " + " | ".join(v57) + " |")
    w("|---|" + "---:|" * len(v57))
    w("| 壁芯 X×Y | " + " | ".join(f"{v['bbox'][0]:,}×{v['bbox'][1]:,}" for v in v57.values()) + " |")
    w("| 延床 m² | " + " | ".join(f"{v['floor']:.2f}" for v in v57.values()) + " |")
    w("| 敷地 S0 m² | " + " | ".join(f"{v['cost']['S0']['site']:.2f}" for v in v57.values()) + " |")
    w("| X S0／A-W／A-S 万円 | " + " | ".join(f"{v['cost']['S0']['X']:,}／{v['cost']['A-W']['X']:,}／{v['cost']['A-S']['X']:,}" for v in v57.values()) + " |")
    w("| 余剰 1F／2F m² | " + " | ".join(f"{v['sur']['1F'][0]:.2f}／{v['sur']['2F'][0]:.2f}" for v in v57.values()) + " |")
    w("")
    w("## 5. 余剰面積（階別、25 m² 単位＋端数）と v5.6 からの削減")
    w("")
    w("| 案 | 1F m²（単位＋端数） | 2F m²（単位＋端数） | 計（単位＋端数） | 削減（対 v5.6）1F／2F／計 | 2F の区画（m²） |")
    w("|---|---|---|---|---|---|")

    def spares2(x):
        return "・".join(f"{n.replace('未割当（2F ', '').rstrip('）')} {a:.2f}" for f, n, a in x["spares"] if f == "2F")
    sb = b["sur"]
    w(f"| v5.6 | {_unit(sb['1F'])} | {_unit(sb['2F'])} | {_unit(sb['計'])} | — | 南西 6.97・西 6.54・北西 6.12・東 15.79 |")
    for i in IDS:
        x = s[i]["sur"]
        w(f"| {i} | {_unit(x['1F'])} | {_unit(x['2F'])} | {_unit(x['計'])} | {x['1F'][0] - sb['1F'][0]:+.2f}／{x['2F'][0] - sb['2F'][0]:+.2f}／{x['計'][0] - sb['計'][0]:+.2f} | {spares2(s[i])} |")
    w("")
    w("対 v5.7（余剰 1F／2F、m²）: " + "；".join(
        f"{i} は {V57MAP[i]} 比 {s[i]['sur']['1F'][0] - v57[V57MAP[i]]['sur']['1F'][0]:+.2f}／{s[i]['sur']['2F'][0] - v57[V57MAP[i]]['sur']['2F'][0]:+.2f}" for i in REC) + "。")
    w("")
    w("未割当（余剰）の内訳:")
    w("")
    for i in IDS:
        f1 = "・".join(f"{n.replace('未割当（1F ', '').rstrip('）')} {a:.2f}" for f, n, a in s[i]["spares"] if f == "1F")
        f2 = "・".join(f"{n.replace('未割当（2F ', '').rstrip('）')} {a:.2f}" for f, n, a in s[i]["spares"] if f == "2F")
        w(f"- {i}: 1F {f1}／2F {f2}")
    w("")
    w("1F と 2F は同一矩形なので 2F の床は 1F と同じ。2F の余剰は 1 室で 25 m² のまとまりにはならない（最大 11.5 m² 程度）。2F だけを削るには 2F を矩形から外す（セットバック）しかなく、「矩形を維持」を優先して行っていない。")
    w("")
    w("## 6. 廊下の幅（案ごと）")
    w("")
    w("| 案 | 1F 経路（1,100） | 1F 他（1,000） | 2F（1,000。bay のみ 1,100） |")
    w("|---|---|---|---|")
    for i in IDS:
        path, oth1, f2, bay = _cor_groups(s[i], P[i])
        bays = "；".join(f"{n} の bay {q[2] - q[0]:,}×{q[3] - q[1]:,}" for n, q in bay) or "なし"
        w(f"| {i} | {'・'.join(path)} | {'・'.join(oth1) or 'なし'} | {'・'.join(f2)}（{bays}） |")
    w("")
    w("2F 中央の廊下は 1F の経路廊下（1,100）の真上で 1,000。差 100 は両側 LGS ふかし 50（U4 は X3 側のふかし 100）。キッチン通路（アイランド両側）は 1,100 のまま。階段 1,200 のまま。")
    w("")
    w("## 7. v5.7・v5.6 との差")
    w("")
    w("| 案 | 対応する v5.7 | 延床 | S0 X | A-W X | A-S X | 敷地 S0 | 対 v5.6: 延床／S0／A-W／A-S |")
    w("|---|---|---:|---:|---:|---:|---:|---|")
    for i in REC:
        x = s[i]
        refs = [V57MAP[i]] + (["Q2"] if i == "U2" else [])
        for q in refs:
            v = v57[q]
            w(f"| {i} | {q} | {x['floor'] - v['floor']:+.2f} | {x['cost']['S0']['X'] - v['cost']['S0']['X']:+,} | {x['cost']['A-W']['X'] - v['cost']['A-W']['X']:+,} | "
              f"{x['cost']['A-S']['X'] - v['cost']['A-S']['X']:+,} | {x['cost']['S0']['site'] - v['cost']['S0']['site']:+.2f} | "
              + (f"{x['floor'] - b['floor']:+.2f}／{x['cost']['S0']['X'] - bx['S0']['X']:+,}／{x['cost']['A-W']['X'] - bx['A-W']['X']:+,}／{x['cost']['A-S']['X'] - bx['A-S']['X']:+,}" if q == refs[0] else "同上") + " |")
    w("")
    w("- U2: 主寝室を v5.7 の位置（階段の横）に置いたまま 6 畳にすると東列 E が 5,300→5,500 に広がり、Q1 より延床が増える。")
    w("- U3: 外形は Q3 と同一。居室1 撤去分は 1F 北中央の未割当に変わり、廊下 1,000 化分は 2F の未割当に吸収（Q3 の X 寸法は縦長シアターで決まる）。")
    w(f"- 余剰は U1 で v5.7 Q1（0／25.99）より 1F {u1['sur']['1F'][0] - v57['Q1']['sur']['1F'][0]:+.2f}・2F {u1['sur']['2F'][0] - v57['Q1']['sur']['2F'][0]:+.2f}。")
    w("")
    w("## 8. 推奨順")
    w("")
    n = s
    dS = lambda i: n[i]["cost"]["S0"]["X"] - n["U1"]["cost"]["S0"]["X"]  # noqa: E731
    why = {
        "U1": f"延床・S0 X とも最小（S0 {n['U1']['cost']['S0']['X'] - bx['S0']['X']:+,} 万円、A-W {n['U1']['cost']['A-W']['X'] - bx['A-W']['X']:+,}）。1F は主寝室までの全動線 1,100。旧 主寝室の場所はファミリークローゼット候補の未割当 {n['U1']['sur']['1F'][0]:.2f}。南北 12,300 は −10% の下限まで 15 mm（§9）。",
        "U2": f"主寝室の位置を v5.7 から変えたくない場合。U1 より {dS('U2'):+,} 万円（S0）。1F 北中央に未割当 12.51。",
        "U3": f"シアター縦長を好む場合。外形は v5.7 Q3 と同じ。U1 より {dS('U3'):+,} 万円（S0）、1F 未割当が大きい（{n['U3']['sur']['1F'][0]:.2f}）。",
        "U4": f"階段を家の中央に置き、2F 最遠歩行 {n['U4']['walk']:.1f}m（他 {n['U1']['walk']:.1f}m）。延床 {n['U4']['floor']:.2f} m² で最大、U1 より {dS('U4'):+,} 万円（S0）。1F の廊下は経路 1 本だけ 1,100。",
    }
    for k, i in enumerate(REC, 1):
        w(f"{k}. **{i}**: {why[i]}")
    ua, ub = n["UA"], n["UB"]
    w(f"- 参考 UA（凹）: U1 より延床 {ua['floor'] - u1['floor']:+.2f} m²・S0 {dS('UA'):+,} 万円。入隅 4 か所・外皮 {ua['env'] - u1['env']:+.1f} m²・偏心率 最大 {max(ua['ecc']):.3f}（1FX）の不利があり、明確な利点なし → 参考に留める。")
    w(f"- 参考 UB（±10% 超）: 南北 {ub['bbox'][1] / 1000:.2f}m（{100 * (ub['bbox'][1] / Y0 - 1):.1f}%）・延床 {100 * (ub['floor'] / b['floor'] - 1):.1f}%。U1 より延床 {ub['floor'] - u1['floor']:+.2f} m²・S0 {dS('UB'):+,} 万円。条件（±10%）外。")
    w("")
    w("## 9. 案ごとの詳細")
    common = ["LDK は 1 つの RC 区画（西列南）。K ゾーン（北 3,850 の帯、図の破線）は島 2,400＋通路 1,100×2（通路は廊下ではないので 1,100 のまま）。",
              "機械室は 2F 西列中段で K ゾーンの直上。玄関は中央列南。ジムは玄関ホールから Ts-45（W1,200、搬入兼用）。",
              "旧蓄電室区画はどの案にも存在しない（v5.7 から）。1F 居室1 は存在しない。"]
    for i in IDS:
        r = rows[i]
        p, x = r["p"], r["s"]
        w("")
        w(f"### {i} = {r['fam']}（{r['name']}）")
        w("")
        w(f"- 壁芯外形: {x['bbox'][0]:,}×{x['bbox'][1]:,} mm（1F・2F" + ("同一矩形" if i != "UA" else "とも南面中央に欠き込みのある凹形") + f"）、グリッド {x['grid']}、パラメータ {x['params']}")
        w("- RC 線: " + "、".join(f"{'V x' if l[0] == 'y' else 'H y'}={int(l[1]):,} [{int(l[2]):,}–{int(l[3]):,}]" for l in x["lines"]))
        if x["kzone"]:
            w(f"- K ゾーン {x['kzone']}")
        w(f"- 変更点: {DIFF[i]}")
        if x["notes"]:
            w("- 備考: " + "／".join(x["notes"]))
        path, oth1, f2, bay = _cor_groups(x, p)
        w(f"- 廊下: 1F 経路 1,100＝{'・'.join(path)}／1F 他 1,000＝{'・'.join(oth1) or 'なし'}／2F 1,000＝{'・'.join(f2)}")
        w(f"- 延床 {x['floor']:.2f} m²・X S0 {x['cost']['S0']['X']:,}／A-W {x['cost']['A-W']['X']:,}／A-S {x['cost']['A-S']['X']:,} 万円")
        w(f"- 図: ![{i} 1F](v58_{i}_1F.png) ![{i} 2F](v58_{i}_2F.png)（[1F](v58_{i}_1F.png)・[2F](v58_{i}_2F.png)）")
        w("")
        w("| 階 | 室 | role | 内法矩形 (x0,y0,x1,y1) mm | m² | 畳 |")
        w("|---|---|---|---|---:|---:|")
        for f in ("1F", "2F"):
            for rm in p.rooms:
                if rm["floor"] != f:
                    continue
                a_ = p.area(rm)
                w(f"| {f} | {rm['name']} | {rm['role']} | {' + '.join(str(tuple(q)) for q in rm['rects'])} | {a_:.2f} | {a_ / TAT:.1f} |")
    w("")
    w("共通（U1〜U4）:")
    for t in common:
        w(f"- {t}")
    w("")
    w("## 10. 確認が要る項目")
    w("")
    for t in [
        "「廊下」に玄関ホール・2F ホール・階段前の溜まり（bay 1,100）を含めない解釈でよいか（K1・K3）。",
        "キッチン通路 1,100 は廊下ではないとして据え置いた（K6）。1,000 にしても延床の下限に当たり効果はほぼ無い。",
        "居室1 の跡（U1 は旧 主寝室の場所 8.46 m²、U2〜U4 は北中央 11.8〜12.5 m²）の用途。第 1 候補 ファミリークローゼット／納戸、窓を残して将来の居室化に備える。",
        "主寝室の位置: 中央列北へ移す（U1、最安）か、v5.7 と同じ階段の横に保つ（U2、+603 万円）か。",
        "U1 の D=12,300 は −10% 境界の 15 mm 上。余裕を取るなら 14,000×12,400（+2 万円）または 13,900×12,500（+4 万円）。",
        "U1 の 2F 居室C は階段ホールに直接面する（音）。扉を防音仕様にするか。",
        "2F 機械室の機器（MD-1 W1000 級）の搬入は 1.0m 廊下経由 → 分割搬入の可否を設備業者に確認。",
        "U1 の 2F 未割当（2F 東）への扉は有効 650。居室化するなら 800 に広げる（Y3 RC 開口の拡幅）。",
        "主寝室 6.0 畳の許容を ±0.1 畳（9.558〜9.882 m²）とした。",
        "3D・CG は本スタディでは作らない（本番 v5.6 のまま）。",
        "LEGAL（斜線・採光の有効面積・換気・建蔽率・容積率）・階段下収納・Wi-Fi・排水・外断熱・機械室直下の防振は本番化のときに確認。S0 の外構（カーポート・門・ゴミ庫など）は v5.6 の位置のままで、外形が変わると見直しが要る。",
        "順位キーを S0 の X にした点（v5.7 と同じ）。「4 つ程度」（矩形 4＋参考 2）・「長方形を維持」の解釈は仕様担当の判断で、依頼者に未確認。",
    ]:
        w(f"- {t}")
    w("")
    return "\n".join(L) + "\n"


# ================================================================== main
def main(argv):
    if "--search" in argv:
        py = sys.executable
        for args in (["T1", "T2", "T3", "T4", "T5", "T6"], ["N5"], ["T1", "T2", "T3", "T4", "T5", "T6", "--relax"]):
            subprocess.run([py, str(HERE / "search58.py")] + args, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        subprocess.run([py, str(HERE / "select58.py")], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
    plt = V._font()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = run_all()
    b = baseline()
    v57 = v57_rows()
    for i in IDS:
        r = rows[i]
        if r["R"]:
            raise SystemExit(f"{i} が判定に落ちた: {r['R']}")
        spec = dict(id=i, fam=r["fam"], name=r["name"])
        for f in ("1F", "2F"):
            V.draw(_PltProxy(plt, r["p"], f), spec, r["p"], r["m"], r["c"], f, OUT / f"v58_{i}_{f}.png")
    (OUT / "v58_patterns.md").write_text(md(rows, b, v57), encoding="utf-8")
    for i in IDS:
        x = rows[i]["s"]
        c = x["cost"]
        print(f"{i} {x['bbox']} 延床 {x['floor']:.2f} X S0/A-W/A-S {c['S0']['X']}/{c['A-W']['X']}/{c['A-S']['X']} ecc {max(x['ecc']):.3f} UA {x['ua']:.4f} "
              f"余剰 {x['sur']['1F'][0]}/{x['sur']['2F'][0]}")


if __name__ == "__main__":
    main(sys.argv[1:])
