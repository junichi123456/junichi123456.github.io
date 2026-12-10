#!/usr/bin/env python3
"""v6.0 の検討資料: 東西幅の縮減（X 下限 v5.6 比 −15%＝11,985 mm）で間取りを再探索した矩形 4 案（W1〜W4）と参考 2 案（WA 凹形・WB Y 緩和）。
本番は v5.6（src/layout_v55.py）のまま。

study/v60/（model60・families60・search60・select60・gym60）で案を生成・判定・費用計算し、次を出力する。
  docs/study/v60_patterns.md                    解釈・新しい族・機器の収まり・件数・律速・比較表・余剰・廊下幅・v5.9/v5.6 との差・課題・推奨順・案ごとの室表・確認事項（手で編集しない）
  docs/study/v60_{W1,W2,W3,W4,WA,WB}_{1F,2F}.png  1F・2F の略平面図（寸法入り、計 12 枚。廊下には幅を赤字で添え、1F はジムの機器を描く）

  python3 study/v60.py            # 再生成（冪等。時刻は書かない）。探索の件数・機器の収まりは study/v60/ の保存結果を読む
  python3 study/v60.py --search   # 先に全探索（5 回、約 10 分）・select60・gym60（約 10 分）を走らせて study/v60/ に保存してから再生成（合計 約 30 分）
作図は study/v53.py の _font()・draw() を使う（study/v59.py と同じ方法）。
"""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent / "v60"
sys.path.insert(0, str(HERE))
import model60 as M60  # noqa: E402
import model59 as G59  # noqa: E402
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families53 as F53  # noqa: E402
import select60 as S  # noqa: E402
import gym59 as GY  # noqa: E402
import gym60 as GY60  # noqa: E402

_spec = importlib.util.spec_from_file_location("study_v53_entry", ROOT / "study" / "v53.py")
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)

OUT = ROOT / "docs" / "study"
TAT = V.TAT
IDS = [x[0] for x in S.SEL + S.REF]
REC = ["W1", "W2", "W3", "W4"]
REFS = ["WA", "WB"]
ORDER = ["W1", "W4", "W2", "W3"]       # 推奨順（偏心率 >0.13 の案は除く。rank() 参照）
ECC_LIM = 0.13


# ================================================================== 計算
def fence_xy(X, Y):
    """S0 の塀の延長（v59.py と同じ式。outer_dims = (壁芯 + 490)/1000 m）。"""
    e = 2 * (M.T / 2 + 125 + 20)
    return G.FENCE_V56 + 2 * ((X + e) / 1000 + 4.0 - G.LX_V56) + 2 * ((Y + e) / 1000 + 14.0 - G.LY_V56)


def evaluate(lab, fam, prm, name):
    p, R, m, c = S.run(lab, fam, prm, name)
    s = S.summary(p, m, c)
    raw = max(v["ecc"] for v in m["seismic"].values())
    s.update(id=lab, fam=fam, params=prm, name=name, R=R, fence=fence_xy(*s["bbox"]), ecc_max_raw=raw)
    return dict(id=lab, fam=fam, name=name, p=p, m=m, c=c, s=s, R=R)


def run_all():
    return {lab: evaluate(lab, fam, prm, name) for lab, fam, prm, name in S.SEL + S.REF}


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


def v59_rows():
    """v5.9 の V1〜V4（study/v59/patterns59.json。室・扉・窓まで入っている）。"""
    js = json.loads((ROOT / "study" / "v59" / "patterns59.json").read_text(encoding="utf-8"))
    return {k: js[k] for k in ("V1", "V2", "V3", "V4")}


def gym_fit():
    """gym60.py の保存結果（study/v60/gym60_out.json）。"""
    f = HERE / "gym60_out.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def gym_rect(p):
    return next(r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym")["rects"][0]


def gym_items(p, fit):
    """案 p のジム機器を建物座標へ戻す（局所 + (ジム x0, 100)）。戻り値: [(名称, 矩形, 付帯ゾーン or None)]。"""
    q = gym_rect(p)
    ox, oy = q[0], q[1]
    items = []
    for n, rr, z in fit.get("placed", []):
        items.append((n, (rr[0] + ox, rr[1] + oy, rr[2] + ox, rr[3] + oy), None if z is None else (z[0] + ox, z[1] + oy, z[2] + ox, z[3] + oy)))
    return items


def rank(rows):
    """推奨順: 仕様の順 ORDER から、偏心率の最大が 0.13 を超える案を除く。戻り値 (順位リスト, 却下 [(id, ecc)])。"""
    ok, ng = [], []
    for i in ORDER:
        e = rows[i]["s"]["ecc_max_raw"]
        if round(e, 4) <= ECC_LIM:
            ok.append(i)
        else:
            ng.append((i, e))
    return ok, ng


# ================================================================== 作図（v53.draw に廊下の幅・ジム機器を足す）
class _PltProxy:
    """V.draw が plt.subplots で作る Axes に、保存の直前で廊下の幅（赤字）と、1F ならジム機器を足す。"""

    def __init__(self, plt, p, floor, fit=None, door=None):
        self._plt, self._p, self._floor, self._fit, self._door = plt, p, floor, fit, door

    def __getattr__(self, k):
        return getattr(self._plt, k)

    def _gym(self, ax):
        from matplotlib.patches import Rectangle
        q = gym_rect(self._p)
        if self._door:
            y0 = q[1] + self._door[0]
            ax.add_patch(Rectangle((q[0], y0), 1200, 1200, fc="none", ec="#666", lw=.5, ls=":", zorder=6))
            ax.text(q[0] + 60, y0 + 60, "扉前\n1,200", fontsize=3.6, color="#444", va="bottom", ha="left", zorder=8)
        for n, r, z in gym_items(self._p, self._fit or {}):
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="none", ec="#666", lw=.4, zorder=6))
            ax.text((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, n.replace("＋", "\n＋"), ha="center", va="center", fontsize=4,
                    color="#000", rotation=90 if (r[3] - r[1]) > 1.6 * (r[2] - r[0]) else 0, zorder=8)
            if z:
                ax.add_patch(Rectangle((z[0], z[1]), z[2] - z[0], z[3] - z[1], fc="none", ec="#666", lw=.4, ls="--", zorder=6))

    def subplots(self, *a, **kw):
        fig, ax = self._plt.subplots(*a, **kw)
        orig = fig.savefig

        def save(*aa, **kk):
            for r in self._p.rooms:
                if r["floor"] != self._floor or r["role"] != "circ":
                    continue
                wd = self._p.cw.get((r["floor"], r["name"]))        # 廊下の宣言幅
                for q in r["rects"]:
                    w, h = q[2] - q[0], q[3] - q[1]
                    wid = wd if wd is not None else min(w, h)
                    if (r["floor"], r["name"], tuple(q)) in {(f, n, tuple(b)) for f, n, b in getattr(self._p, "bay", [])}:
                        wid = min(w, h)                                  # 溜まり（bay）は 1,100
                    if w >= h:
                        ax.text((q[0] + q[2]) / 2, q[1] + 90, f"幅 {wid:,}", ha="center", va="bottom", fontsize=4.6, color="#b00000", zorder=8)
                    else:
                        ax.text((q[0] + q[2]) / 2, q[3] - 90, f"幅 {wid:,}", ha="center", va="top", fontsize=4.6, color="#b00000", zorder=8)
            if self._floor == "1F" and self._fit is not None:
                self._gym(ax)
            return orig(*aa, **kk)
        fig.savefig = save
        return fig, ax


# ================================================================== 探索結果の読み込み
def _blocks(txt):
    return re.split(r"^## ", txt, flags=re.M)[1:]


def parse_search(fname):
    """search60 の出力から族ごとの件数・却下理由・合計行・範囲・上位 15 を取る。"""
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
        axis = re.search(r"^\s*外形の軸の範囲外: (\d+)", blk, re.M)
        mn = re.search(r"最小延床\）: ([\d.]+)m²", blk)
        r1 = re.search(r"組み立て不可の主な理由: (.+)", blk)
        r2 = re.search(r"要件不適合の主な理由（重複あり）: (.*)", blk)
        d["fams"].append(dict(fam=fam, total=g("総当たり"), axis=int(axis.group(1)) if axis else 0, gen=g("組み立て不可"), ok=g("組み立て可"),
                              chk=g("要件不適合"), done=g("成立"), minfloor=mn.group(1) if mn else "-",
                              r1=r1.group(1) if r1 else "", r2=r2.group(1) if r2 else ""))
    return d


def parse_totals(fname):
    d = parse_search(fname)
    if not d:
        return None
    mm = re.match(r"総当たり (\d+) → 組み立て可 (\d+) → 要件適合 (\d+) → 成立 (\d+)", d["total"])
    return tuple(int(v) for v in mm.groups()) if mm else None


def first_row(fname):
    f = HERE / fname
    if not f.exists():
        return None
    ls = f.read_text(encoding="utf-8").splitlines()
    return dict(zip(ls[0].split(","), ls[1].split(","))) if len(ls) > 1 else None


SEARCHES = (("search60_E1_E2_H1_H2_out.txt", "本案の族（E1・E2・H1・H2。東西 −15%・南北 −10%・延床 294.47〜423.42 m²）"),
            ("search60_HN_out.txt", "参考・凹形の族（HN。本案の枠）"),
            ("search60_relaxy_H1_E1_out.txt", "参考枠・南北も −15%（H1・E1。WB の根拠）"),
            ("search60_alt_H1_out.txt", "参考枠・別解釈（東西 −23.5%＝現行の −10% にさらに −15%、H1）"),
            ("search60_v59fam_T1_T2_T3_T4_T5_T6_out.txt", "参考・v5.9 の族 T1〜T6 を v6.0 の枠（東西 −15%・延床 294.47〜）で再探索"))


def search_section():
    L = []
    for fname, title in SEARCHES:
        d = parse_search(fname)
        L += [f"### {title}", ""]
        if d is None:
            L += [f"（study/v60/{fname} がありません。`python3 study/v60.py --search` で作成）", ""]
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
        if d["best"]:
            L += ["", "族ごとの最良: " + "／".join(d["best"])]
        L.append("")
    return L


# ================================================================== md の部品
def h1(v):
    """小数 1 位（四捨五入は 0.05 を切り上げ。float の 14.85 が 14.8 にならないように）。"""
    return f"{v + 1e-9:.1f}"


def _ecc(x):
    return "/".join(f"{v:.3f}" for v in x["ecc"])


def _wall(x):
    return "/".join(f"{v:.2f}" for v in x["wall"])


def _unit(sp):
    return f"{sp[0]:.2f}（{sp[1]}＋{sp[2]:.2f}）"


def _cor_groups(s, p):
    """廊下の幅の区分: 1F 経路（1,100）・1F 他（1,000）・2F（1,000）・溜まり bay（1,100）。"""
    cor = s["cor"]
    path = [k[3:] for k, v in cor.items() if k.startswith("1F ") and v == 1100]
    oth1 = [k[3:] for k, v in cor.items() if k.startswith("1F ") and v == 1000]
    f2 = [k[3:] for k, v in cor.items() if k.startswith("2F ")]
    bay = [(a[1], tuple(a[2])) for a in getattr(p, "bay", [])]
    return path, oth1, f2, bay


def _area(rooms, floor, name):
    return sum(sum((q[2] - q[0]) * (q[3] - q[1]) / 1e6 for q in r["rects"]) if r.get("rects") else r["area"]
               for r in rooms if r["floor"] == floor and r["name"] == name)


def _gym_area(p):
    return p.area(next(r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym"))


def _inner_spans(s):
    X = s["grid"]["X"]
    return X[1] - 200, X[2] - X[1] - 200, X[3] - X[2] - 200


K_ROWS = [
    ("L1", "「東西の幅」", "壁芯外形の **X 方向（東西）**。1F・2F 同一矩形の X。"),
    ("L2", "「さらに 15% まで」（既定）", "**v5.6 本番比 −15% まで**＝ X ≧ 14,100×0.85 = **11,985 mm**（従来 −10% = 12,690）。上限は従来どおり +10%（15,510）。「さらに」は「従来の −10% からさらに広げて −15% まで」と読む（改正の前後で同じ基準＝v5.6 比）。"),
    ("L3", "南北（Y）", "従来どおり **−10%〜+10%（12,285〜15,015）**。依頼は東西だけ。"),
    ("L4", "延床の下限", "**軸の下限の積に合わせて 294.47 m²（v5.6 比 −23.5%＝0.85×0.90）に引き下げる**。上限は従来どおり 423.42（+10%）。根拠: (a) 1F=2F の矩形では延床 = 2·X·Y なので、従来の延床 −10%（346.44）を残すと、X を縮めた分だけ Y を伸ばすことになり、東西を縮めて延床・費用を下げたいというユーザーの意図に反する。(b) v5.9 で延床が縮まなかった理由は延床の下限（346.44）であり、X の下限（12,690）は**一度も効いていない**（v5.9 の族は列幅の制約で X ≧13,100、最良 14,100）。(c) 「軸の下限の積」にすれば、矩形の案では延床の下限が軸の制約から自動的に決まり、独立の制約として効かない（凹形だけ効く）。"),
    ("L5", "別解釈（参考）", "「現行の許容 −10% にさらに −15% を重ねる」＝ X ≧ 14,100×0.90×0.85 = **10,787 mm（−23.5%）**、延床の下限 384.93×0.765×0.90 = 265.02。**参考扱い**。実測: 新しい族の X の最小は 12,500（§4.1）なので**結果は既定と同一**（§4 の別解釈の枠: 成立 707・最良 12,700×12,300・延床 312.42 で既定の H1 と同じ）。よって別枠の案は**立てない**（同一のため）。"),
    ("L6", "LDK の共有", "最大約 15%（o ≦ 2.655）のまま。"),
    ("L7", "維持する要件", "v5.9 と同じ（廊下 1,100（玄関→階段）／1,000（他。2F 階段前の溜まりは 1,100 可）、階段 1 か所 有効 1,200（2,500×3,450〜3,950）・階段下収納、シアター 14 畳＋前室、玄関ホール 4 畳・浴室 5 畳・主寝室 6.0 畳、ジム 17 畳（収納なし・必須 5 点）、LDK（島通路 1,100）、トイレ各階 1 か所 3.5〜3.8・上下同位置、機械室 10〜11（2F・K ゾーンか PS の直上）、2F 居室 4 室 5.5〜6.5 畳、図書室 5〜6.5 畳、浴室系 1F のみ、防音緩衝、偏心率 ≦0.13、UA_tb <0.26、壁量 ≧12、外断熱、RC t200、1F=2F 同一矩形）。判定は `model59.check`（＝model57＋v5.8/5.9 の判定）をそのまま使う。"),
    ("L8", "探索の主眼", "v5.9 の族（T1〜T6）は X を縮める余地がない（列幅が LDK 4,600・玄関 3,500・シアター/2F 居室C で決まる）ので、**X を縮める新しい族**を作る: 東列の縮小＋シアターの全幅化（縦長化）、2F 居室C の西列北への移設（＋ランドリーを水回りの南帯へ）、中央列の半列化（2.5 列）、階段位置の変更。v5.9 の族も v6.0 の枠で再探索し、効果がないことを記録する。"),
    ("L9", "案の名前", "**W1〜W4**（本案）、**WA**（凹形・参考）、**WB**（Y 下限緩和・参考）。W = v6.0。"),
    ("L10", "費用", "`finance/land_option.totals('中','中', key)` を v5.6 系統のまま（`model57.cost`）。S0（建物外装面から西・北・東 2 m、南 12 m）・A-W・A-S。内装単価の差（浮き床縮小・LGS 遮音二重壁の増）はモデル外（§12 Q9）。"),
    ("L11", "玄関収納（2.5 列）", "半列（内法 2,500〜2,700）では v5.9 の `玄関収納`（1,000×1,950 の室）が入らないので、**土間西壁の造作 下足入れ W1,700×D400×H2,100**（室にしない）とする。v5.9 の要件表に玄関収納の面積要件はない。§12 Q4。"),
    ("L12", "ランドリーの位置（新しい族）", "2F 居室C を西列北（居室B の東）へ移すため、1F 水回りを「ランドリー＝南帯（Y3 側・全幅）、浴室（北西）＋洗面・脱衣（北東）」に組み替える。ランドリーと 2F 居室B/C の上下の重なりは 2F 廊下（北西）1,000＋100 の北で各室 ≦1.0 m²（判定 VERT_BAD の閾値内、実測 0.45〜0.63 m²）。洗濯機・乾燥機はランドリーの**南半分（2F 廊下の下）**に置く（図の注記）。§12 Q5。"),
]

PARTS = [
    ("`wet_rot`", "1F 西列北の水回り: ランドリー＝南帯（全幅×dl、dl は 1,300〜2,200 の 25 刻みで 7.0〜10.0 m² の最小）、北に 浴室（西、8.10±0.162 m²）＋洗面・脱衣（東、幅 ≧1,300、4.5〜6.5 m²）。浴室の南の余り ≧600 は `収納（脱衣）`、1〜599 は不可。扉: LDK↔ランドリー（Y3 の RC）900、ランドリー↔洗面 800、洗面↔浴室 800、ランドリー↔収納（脱衣）800。窓: ランドリー W 面 AW-14、浴室 N 面 AW-16（偏心の補いを兼ねる）。"),
    ("`west_n_2f_two`", "2F 西列北: 廊下（北西）1,000（南）＋居室B（西）・居室C（東）同幅 w（≧2,400、9.06〜10.48）、間 200〜300 は LGS 遮音二重壁、≧800 は収納。窓は各室 N。"),
    ("`theater_full`", "2F 東列南: シアター＝東列の全幅 Ei×dt（短辺 ≧4,000・縦横比 ≦1.4・22.34〜23.12）。北の帯に 前室（X3 側）＋機材収納（東、≧600）。"),
    ("`bed_a60`", "2F 中央列南の居室A: 幅を内法 −100 以下にして X3 から LGS 100 離す（全幅シアターと >250）。"),
    ("`gym_cell60`", "1F 東列南: ジム Ei×G（南）。余り Dc−G−200 ≧600 は**ジムの北に 1F のみの RC 壁**＋`未割当（1F 東）`（扉は 廊下（東）から W800。ジムからは入らない）。<600 は LGS ふかし。ジム付随の収納は作らない。"),
    ("`genkan_half`・半列の中段", "半列の玄関: 土間 Ci×1,700・式台 Ci×350・玄関ホール Ci×h。中段 yC に東西 RC 線（両階）、1F: 廊下（中央）1,100、PS・DS 800×1,875（両階同位置）、東に `収納（PS 東）`。"),
    ("`stair_n_half`（H1）", "半列北: 廊下（北）（1F 1,100 経路／2F 溜まり 1,100）＋階段 2,500×sl（西）＋東の余り。"),
    ("`toilet_bed_n`（H1）", "東列北: 廊下（東）1,000＋トイレ 1,400×2,550（西＝X3 側、上下同位置）＋室（東端）。トイレ↔室の間 ≧300（200〜799 は LGS 遮音二重壁）。"),
    ("`stair_toilet_e`（H2）", "東列北: 2F 廊下（東）全幅 1,100（溜まりをトイレの前まで延長）＋階段（X3 側）＋トイレ（東、幅 1,300〜1,700）。"),
]

FAMS = [
    ("E1", "3 列維持・東列縮小（シアター全幅＝縦長化）・居室C を西列北", "西: LDK／wet_rot。中央: 玄関・コア・主寝室。東: ジム／廊下（東）・階段・未割当（1F 北東）", "西: west_2f／居室B・C。中央: 居室A・ホール・コア・居室D。東: theater_full／east_strip_n", "5,000–6,000／3,700–4,000／4,200–5,200／12,250–15,050"),
    ("E2", "E1 の階段を中央列中段（階段中央）", "中央: 玄関・階段＋廊下・center_north_m。東: ジム／east_bed_n（主寝室）", "中央: 居室A・ホール・階段。東: theater_full／east_bed_n（居室D）", "5,000–6,000／3,700–4,200／4,200–5,200／同"),
    ("H1", "**2.5 列**: 中央を半列（玄関・廊下・PS・階段だけ）、トイレ＋主寝室を東列北", "半列: genkan_half・中段・stair_n_half。東: ジム／toilet_bed_n（主寝室）", "半列: 居室A・ホール（2F）・中段・stair_n_half。東: theater_full／toilet_bed_n（居室D）", "5,000–6,000／2,600–3,300／4,200–5,400／同"),
    ("H2", "2.5 列・主寝室を半列北、階段＋トイレを東列北", "半列北: 主寝室＋西の収納。東北: stair_toilet_e", "半列北: 居室D。東北: stair_toilet_e", "5,000–6,000／2,600–3,600／4,200–5,400／同"),
    ("HN（参考）", "H1＋南面中央（半列）の欠き込み（凹形）", "—", "—", "H1 と同＋notch 900–1,500"),
]

LIMIT_ROWS = [
    ("LDK（島通路 1,100）", "西列 W <4,800", "K ゾーン 4,600×3,850（島 2,400＋通路 1,100×2）が西列の内法に入らない。K ゾーンを南北向きにすれば W 4,050 まで入るが、LDK の奥行 35.88/Wi が 8,750 になり Y3 が深く、ジム区画の余りが未割当になって延床が増える（試算 12,300×14,025・345.0 m²、V1 と同等）ので族にしない。"),
    ("2F 居室B・C（西列北に 2 室）", "W <5,200", "2,400×2＋200＝5,000＝内法。W 5,000 では各 2,300 < 最小幅 2,400（E1・H1・H2 の「西列北の居室 2 室が入らない」）。"),
    ("玄関（v5.9 形：収納＋土間）", "C <3,700", "中央列の内法 <3,500。2.5 列は玄関収納を造作にして半列 2,500 で成立（L11）。"),
    ("階段 1.2 m（2,500 幅）", "半列 C <2,700", "内法 <2,500（「半列の内法 < 2,500」8,151 件）。"),
    ("トイレ（各階 1 か所・上下同位置、幅 1,300〜1,700）", "中央列 <3,400（コア型）", "半列では中段に入らない（トイレ奥行 2,550 ＞ 中段 2,100〜2,375）→ 東列北へ（H1）。"),
    ("シアター 14 畳（全幅・短辺 ≧4,000・縦横比 ≦1.4）", "東列 E <4,300", "Ei=4,000 は 4,000×5,625（1.41）で縦横比超過。Ei ≧4,100 で成立。v5.9 の横長型（機材収納 400 を X3 側）は E ≧4,700。"),
    ("ジム 17 畳", "—", "Ei 4,100〜5,200 のどれでも 25 刻みで ±0.1 畳に入る。**ジム起因の却下は 0**。形は 4,100〜4,400 × 6,275〜6,725（v5.9 5,000×5,525 より細長い）。"),
    ("1F 主寝室 6.0 畳＋トイレ（H1 東列北）", "E <4,600（D により 4,500）", "主寝室 ≧2,400 幅＋トイレ 1,400＋間 ≧300。"),
    ("2F 居室C（v5.9 の階段の横）", "E <5,200", "東列内法 −2,600 <2,400。新しい族は居室C を西列北へ移して解消。"),
    ("浴室 5 畳・洗面", "W <5,200 で「水回りが入らない」が多発", "ランドリー南帯 7.0 m² の奥行が深くなり、浴室＋洗面の帯が足りない（D との組合せ）。"),
    ("偏心率 ≦0.13", "2.5 列で X <12,500", "1F の東西の壁（S・Y3・N・yC）のうち南面は開口が多く（LDK 2,100・ジム 2,000・玄関 1,100）、剛心が北へ寄る。H1 の要件不適合 60 件はすべて 1F X。"),
]

LEGAL_ROWS = [
    ("採光（居室の窓）", "適合（判定は窓の有無）", "ジムの窓 AW-11（E）・AW-13（S）・AW-15（E）は全案に残る（ジム東面が 6,275〜6,725 と長く AW-15 の重なりなし）。2F 居室A は南、B・C・D・主寝室は北。有効採光面積（1/7）は本番化のとき確認。"),
    ("排煙", "要確認", "ジムは機械排煙（v5.6 と同じ東系統）。全幅シアターの東面（外壁）は窓なし。本番化のとき確認。"),
    ("壁式の最小壁長", "要確認", "半列の yC 線は長さ 2,700〜3,400 に 1,100 の開口 → 残りの壁 1,600〜2,300。最小壁長（450＋開口端）を本番化で確認。"),
    ("ジム搬入", "適合", "玄関ホール→Ts-45 W1,200→扉前 1,200×1,200 の溜まり→幅 800 以上の通路（G3・G5）。"),
    ("防音", "適合／要確認", "全幅シアター↔2F 居室A は X3 の RC 200＋LGS 100（≧300、判定 >250 を満たす。余裕 50）。トイレ↔寝室・居室B↔C は LGS 遮音二重壁（§9）。"),
]

GYM_RULES = [
    ("G1", "機器は内法の内側、互いに重ならない。"),
    ("G2", "**機器どうしの離隔 ≧800**（矩形間の最短距離。壁には付けてよい。ストレッチマットも機器として扱う）。"),
    ("G3", "扉の前 1,200×1,200（Ts-45 の軌跡・搬入の溜まり）に機器・付帯ゾーンを置かない。"),
    ("G4", "パワーラックの前（長辺のどちらか）1,000 の空き、トレッドミルの後方（短辺のどちらか）500 の安全帯（ともに室内で機器なし）。"),
    ("G5", "通行・搬入: 機器を 399 膨らませた残り（＝幅 800 の通路の中心が通れる領域、付帯ゾーンは通れる）が扉の前と 1 つにつながり、各機器から 450 以内に届く。"),
    ("G6", "高さ >2,000 の機器（パワーラック・ラットプル）は高窓 AW-11・AW-13・AW-15（窓台 FL+2,000）の前（壁から 300 以内で窓の範囲）に置かない。"),
    ("G7", "収納・ロッカー・棚・測定カウンターは置かない。ダンベルラックは「使用中の置き台」として機器に数える（出しっぱなし）。"),
    ("G8", "ベンチとダンベルラックの距離 ≦1,500（フリーウェイトのまとまり）。"),
]

DIFF = {
    "W1": "H1（2.5 列）。v5.9 V1（T5）から: 中央列を半列 2,800 にして階段を半列北へ、トイレ・主寝室を東列北へ、2F 居室C を西列北へ、1F ランドリーを南帯へ、シアターを全幅へ。1F の未割当（東 7.75・北東 8.46）は 0、2F の未割当は南西 1 区画。玄関収納は室→造作。ジム 5,000×5,525 → 4,300×6,425。",
    "W2": "W1 と同じ族 H1 で東西幅が最小（12,500）。南北を 12,600 に伸ばし、1F 東に未割当 3.08（ジムの北に 1F のみの RC 壁）。",
    "W3": "H2。主寝室を半列北（西に収納を挟む）、階段を東列北（v5.9 と同じ位置）にトイレをその東隣に置く。2F 廊下（東）は全幅の溜まり 1,100。",
    "W4": "E1。3 列を維持（v5.9 の玄関・コア・主寝室の配置のまま）し、東列だけ 5,200→4,300 に縮めてシアターを全幅に。2F 居室C を西列北へ。トイレは中央コアのまま。",
    "WA": "参考。HN（H1＋南面中央 900 の欠き込み）。玄関ポーチを内側に。外皮が W1 より +22 m²。",
    "WB": "参考。H1 を南北 −11.4%（下限 −15%）に緩めた形。W1 比 −2.66 m²・−153 万円。",
}

NEW_ISSUES = [
    ("偏心率（X 方向・1F）", "2.5 列は 1F X が 0.129〜0.130（上限 0.13）。南面の開口（LDK AW-LS 2,100・ジム AW-13 2,000・玄関 1,100）に対し、Y3・北面・yC の壁が北に寄る。半列の yC 線（両階）と浴室北窓 AW-16（北面の剛性を下げる）で 0.147→0.129 に下げた。H1 の要件不適合 60 件はすべてこれ。", "本番化では (a) 南面の腰壁・袖壁を RC 耐力壁に算入、(b) Y3 の開口を絞る、(c) LDK の南窓幅を 1,800 に、のいずれかで 0.12 以下を目標（§12 Q2）。W3（0.119）・W4（0.076）は余裕あり。"),
    ("壁量", "全案 ≧17.75（最小 W2 2FX）で ≧12 を満たす。東西が縮むと Y 方向（南北の壁 4 本×奥行）の壁量率は上がる（1FY 21.2→22.8〜23.6、2FY 24.4→27.8〜29.6）。X 方向は v5.9 と同程度。", "—"),
    ("耐力壁の間隔・スパン", "最大スパンは西列（LDK）で不変、東列は 5,000→4,100〜4,400 に**短くなる**（スラブ・壁梁に有利）。半列 2,500〜2,600 は短い。RC 区画の最大は LDK 35.9 m²（≦60）、短辺 ≦6,000。", "—"),
    ("スラブ張り間", "2F 床・屋根の最大区画は LDK 上（5,200×6,900〜5,000×7,275）で v5.9 と同等。全幅シアターは東列の区画内で張り間 4,100〜4,400（短くなる）。", "—"),
    ("梁・壁梁", "W2 の「ジムの北の 1F のみの RC 壁」（y=6,475、X3〜X）は 2F に壁がない（2F はシアター／前室の境が y=5,325）。2F 床スラブを受ける壁として成立するが、上階の壁と連続しないので壁梁・スラブ配筋の確認が要る。", "本番化で確認（§12 Q3）"),
    ("開口", "半列の yC 線は長さ 2,700〜3,400 に 1,100 の開口（玄関ホール→廊下）→ 残りの壁 1,600〜2,300。X3 線はジムの扉 1,200・廊下の扉 1,000 で v5.9 と同等。", "壁式の最小壁長を本番化で確認"),
    ("防音", "全幅シアター↔2F 居室A は X3 の RC 200＋LGS 100（≧300、判定 >250 を満たす。余裕 50）。トイレ↔主寝室・居室D は LGS 遮音二重壁 300〜600。2F 居室B↔C は LGS 遮音二重壁 200〜300。", "§12 Q7"),
    ("ランドリーの上の 2F 居室", "1F ランドリー（南帯）と 2F 居室B・C の重なり 0.45〜0.63 m²/室（≦1.0）。", "洗濯機は南半分に（L12）"),
    ("未割当", "2F 南西の未割当（W1〜W3・WA・WB は 9.4〜10.2 m²）は LDK の真上なので寝室にはできない。W4 は 1F 北東 5.40・2F に 3 区画。", "§12 Q6"),
    ("ジム機器", "ジムが細長く（短辺 4,100〜4,400）なる。結果は §3.5。", "—"),
]

QS = [
    ("Q1", "「さらに 15% まで」= v5.6 比 −15%（11,985）。延床の下限は軸の下限の積（294.47）に引き下げ", "既定（L2・L4）。別解釈（−23.5%）は結果同一"),
    ("Q2", "2.5 列（W1・W2）の 1F X 偏心率 0.129（上限 0.13 ぎりぎり）", "報告。本番化で南面の袖壁算入・開口調整で 0.12 以下へ。0.13 を超える案は却下する扱い（今回は該当なし）"),
    ("Q3", "W2 のジム北の 1F のみ RC 壁（上階に壁なし）", "報告。壁梁・スラブの確認は本番化で"),
    ("Q4", "2.5 列で玄関収納を室にせず土間の造作下足入れ（W1,700×D400）に", "要確認"),
    ("Q5", "ランドリーを水回りの南帯へ（2F 居室B・C の下に 0.45〜0.63 m² 重なる。洗濯機は南半分）", "要確認"),
    ("Q6", "2F 南西の未割当 9.4〜9.8 m²（LDK の真上で寝室不可）の用途", "要確認（書斎・納戸・家事室）"),
    ("Q7", "全幅シアター↔居室A の離隔 300（判定 >250 の余裕 50）、LGS 遮音二重壁（トイレ↔寝室・居室B↔C）の仕様", "本番化で遮音等級を確認"),
    ("Q8", "W3 の 2F 廊下（東）全幅 1,100（階段前の溜まりをトイレ前まで延長）", "既定（溜まりの拡張）。1,000 にするにはトイレを 100 北へずらし上下同位置を崩す必要"),
    ("Q9", "内装費の差（浮き床 27.6 m² は不変、LGS 遮音二重壁の増、玄関収納の造作化）は費用モデル外", "要確認"),
    ("Q10", "東西 −15%（11,985）までは届かず X の最小は 12,500", "報告（§4.1 の律速）。さらに縮めるには 2F 居室を 3 室にする、LDK の K ゾーンを南北向きにする等、要件の変更が要る"),
    ("Q11", "推奨 1 位 W1 は X −9.9%（従来の X 下限内）。X −10% を超えるのは W2 だけ", "報告"),
    ("Q12", "2F 居室A は W1・W2・WA・WB で 9.06（5.6 畳、下限）", "既定（要件内）"),
    ("Q13", "本番化（layout_v55.py・spec.yaml・外構）はしない。LEGAL（採光の有効面積・排煙・斜線）・3D・CG は本番化のとき", "既定"),
    ("Q14", "ジム機器の任意 3 点（ラットプル・レッグプレス・クロストレーナー）の扱いは §3.5 の結果どおり（必須 5 点のみ重視）。「可変ダンベル」はダンベルラック（2,000×600）で代用して判定（可変式の寸法・置き台は未確認）", "既定"),
]


def md(rows, b, v59, fit):
    s = {i: rows[i]["s"] for i in IDS}
    P = {i: rows[i]["p"] for i in IDS}
    L = []
    w = L.append
    bx = b["cost"]
    X0, Y0 = b["bbox"]
    sb = b["sur"]
    v1 = v59["V1"]
    top, ng = rank(rows)
    gyms = lambda i: _gym_area(P[i])  # noqa: E731
    T1 = parse_search("search60_E1_E2_H1_H2_out.txt")
    tot = parse_totals("search60_E1_E2_H1_H2_out.txt")
    v59f = parse_search("search60_v59fam_T1_T2_T3_T4_T5_T6_out.txt")
    v59t5 = first_row("search60_v59fam_T1_T2_T3_T4_T5_T6_rows.csv")
    alt = parse_search("search60_alt_H1_out.txt")
    xs = [s[i]["bbox"][0] for i in REC]
    fl = [s[i]["floor"] for i in REC]
    sx = [s[i]["cost"]["S0"]["X"] for i in REC]
    w("# v6.0 東西幅の縮減（X −15%）による間取りの再探索（矩形 4 案 W1〜W4＋参考 2 案）")
    w("")
    w("> このファイルは `python3 study/v60.py` が生成する（手で編集しない）。スタディのみ。**本番は v5.6**（`src/layout_v55.py`、壁芯 14.10×13.65 m・延床 384.93 m²）のまま。")
    w("")
    w("## 1. 解釈")
    w("")
    w("依頼（原文）:「東西の幅をさらに15%まで縮減することを許容します」")
    w("基準: 本番 v5.6（壁芯 14.10×13.65 m、延床 384.93 m²）、直近の v5.9 スタディ（V1〜V4・VA・VB）。")
    w("")
    w("| # | 項目 | 決定・根拠 |")
    w("|---|---|---|")
    for k, a, t in K_ROWS:
        w(f"| {k} | {a} | {t} |")
    w("")
    w("### 1.1 結論の要旨")
    w("")
    best59 = f"{v59t5['fam']} {v59t5['X']}×{v59t5['Y']}・延床 {float(v59t5['floor']):.2f}・S0 X {int(v59t5['X0']):,} 万円" if v59t5 else "—"
    w(f"- 許容の拡大（X −15%）だけでは v5.9 の族は縮まない: v5.9 の族 T1〜T6 を v6.0 の枠（X −15%・延床 294.47〜）で総当たりし直しても最良は **{best59}**（V1 比 {float(v59t5['floor']) - v1['floor']:+.2f} m²・{int(v59t5['X0']) - v1['cost']['S0']['X']:+,} 万円）。v5.9 の族の X の最小は列幅（LDK 内法 ≧4,600、玄関の中央列 ≧3,500、2F 居室C を階段の横に置く東列 ≧5,000）で 13,100〜14,000 に止まる。")
    w(f"- 新しい族（東列縮小＋シアター全幅、2.5 列＝中央の半列化、居室C を西列北へ）で、**延床 {min(fl):.0f}〜{max(fl):.0f} m²（v5.9 V1 比 {min(fl) - v1['floor']:+.0f}〜{max(fl) - v1['floor']:+.0f} m²）、S0 の X {min(sx):,}〜{max(sx):,} 万円（V1 比 {min(sx) - v1['cost']['S0']['X']:+,}〜{max(sx) - v1['cost']['S0']['X']:+,} 万円、v5.6 比 {min(sx) - bx['S0']['X']:+,}〜{max(sx) - bx['S0']['X']:+,} 万円）**。")
    w(f"- 東西幅は **{min(xs):,}〜{max(xs):,}**（v5.6 比 {100 * (min(xs) / X0 - 1):+.1f}%〜{100 * (max(xs) / X0 - 1):+.1f}%）。**−15%（11,985）までは届かない**: X の最小は {min(xs):,}（W2）。律速は 西列 ≧5,200（LDK の K ゾーン 4,600＋2F 居室 B・C を並べる 2,400×2＋200）、中央の半列 ≧2,700（階段 2,500）、東列 ≧4,300〜4,600（シアター全幅 ≧4,100＝短辺 4,000・縦横比 ≦1.4、1F 主寝室＋トイレ ≧4,100、偏心率）。")
    w(f"- 延床・費用が最小の W1（{s['W1']['bbox'][0]:,}×{s['W1']['bbox'][1]:,}）は X {100 * (s['W1']['bbox'][0] / X0 - 1):+.1f}% で、**従来の X 下限（−10%）の内側**にある。効いているのは延床の下限の引き下げ（L4）と新しい族。X −10% を超えて縮めたのは W2（{s['W2']['bbox'][0]:,}、{100 * (s['W2']['bbox'][0] / X0 - 1):+.1f}%）だけで、W1 より延床 {s['W2']['floor'] - s['W1']['floor']:+.2f} m²・S0 {s['W2']['cost']['S0']['X'] - s['W1']['cost']['S0']['X']:+,} 万円。")
    w(f"- 1F の余剰は {min(s[i]['sur']['1F'][0] for i in REC):.2f}〜{max(s[i]['sur']['1F'][0] for i in REC):.2f} m²（v5.9 V1 {v1['sur']['1F'][0]:.2f}）、2F は {min(s[i]['sur']['2F'][0] for i in REC):.2f}〜{max(s[i]['sur']['2F'][0] for i in REC):.2f} m²（V1 {v1['sur']['2F'][0]:.2f}）に減り、余りの少ない詰まった間取りになる。")
    emax = {i: s[i]["ecc_max_raw"] for i in IDS}
    w(f"- 新しい課題: 2.5 列（W1・W2・WA・WB）は **1F の X 方向の偏心率が 0.12〜0.130**（W1 {s['W1']['ecc'][0]:.3f}・W2 {s['W2']['ecc'][0]:.3f}・WB {s['WB']['ecc'][0]:.3f}。実測の最大 {max(emax.values()):.4f}）で上限 0.13 ぎりぎり。**0.13 を超える案は却下**する扱いで、全 6 案を実測した結果 {'却下なし' if not ng else '却下 ' + '・'.join(i for i, _ in ng)}（推奨順は §10）。全幅シアターは 2F 居室A と RC 1 枚で接するので居室A を X3 から 100 離す（LGS）。W2 はジムの北に 1F のみの RC 壁（上階に壁なし）。")
    gok = [i for i in IDS if fit.get(i) and not fit[i].get("mandatory_fail")]
    w(f"- ジム機器: ユーザー指示の**必須 5 点（トレッドミル・パワーラック・ベンチ・可変ダンベル・ストレッチマット）は {len(gok)}/{len(IDS)} 案で配置できる**。" + "・".join(f"{i}: {len(fit[i]['placed'])} 点（外した機器 {'・'.join(fit[i]['dropped']) or 'なし'}）" for i in gok) + "（§3.5）。")
    w("")
    w("## 2. 方法")
    w("")
    w("### 2.1 モデルと枠（`study/v60/model60.py`）")
    w("")
    w(f"- 枠: 東西 X {M60.X_MIN:,.0f}〜{M60.X_MAX:,.0f}（v5.6 比 −15%〜+10%）・南北 Y {M60.Y_MIN:,.0f}〜{M60.Y_MAX:,.0f}（−10%〜+10%）・延床 {M60.FLOOR_LO:.2f}〜{M60.FLOOR_HI:.2f} m²・欠き込み ≦10%（HN のみ）。")
    w("- 判定: `model59.check(p, floor_lim=False)` を `model53.LIM[\"axis\"] = max(1−X_LO, 1−Y_LO)` の下で呼ぶ（model53 の軸判定は対称なので広い側に合わせる）。軸・延床は search 側で非対称に判定。`LIM` は **finally で必ず元に戻す**（contextmanager `lim_axis`）。")
    w("- 順位キー（v5.9 と同じ）: S0 の X → 延床 → A-W の X → 外皮 → UA → 偏心率の最大 → 余剰。刻み: W・C・E 100、D 50、notch 100。")
    w("- 費用・敷地・UA・偏心率・余剰は model57（S0・A-W・A-S、中×中、`finance/land_option.py`）をそのまま使う。")
    w("- 校正（`gen_v56` を入れた実測）: 延床 {:.2f}・建築面積 {:.2f}・外皮 {:.1f}・UA_tb {:.4f}・余剰 1F {:.2f}／2F {:.2f}・X S0 {:,}／A-W {:,}／A-S {:,}。".format(
        b["floor"], b["foot"], b["env"], b["ua"], sb["1F"][0], sb["2F"][0], bx["S0"]["X"], bx["A-W"]["X"], bx["A-S"]["X"]))
    w("")
    w("### 2.2 新しい族（`study/v60/families60.py`。部品は families59・families53 を使い、新しい部品だけ定義）")
    w("")
    w("共通: 3 本の南北 RC 線 X2=W・X3=W+C・X=W+C+E、東西 RC 線 Y3（全幅）、中央列の東西 RC 線 yC（X2〜X3）。内法は壁芯 ±100。Y3 = 100 + max(L, G, 中央列の必要奥行) + 100（L = LDK の奥行、G = ジムの奥行、dt = シアター全幅の奥行）。")
    w("")
    w("| 族 | 性格 | 1F | 2F | 範囲 W／C／E／D（mm） |")
    w("|---|---|---|---|---|")
    for f, a, b1, b2, rg in FAMS:
        w(f"| {f} | {a} | {b1} | {b2} | {rg} |")
    w("")
    w("新しい部品:")
    w("")
    w("| 部品 | 内容 |")
    w("|---|---|")
    for a, t in PARTS:
        w(f"| {a} | {t} |")
    w("")
    w("## 3. ジム機器（`study/v59/gym59.py`・`study/v60/gym60.py`）")
    w("")
    w("### 3.1 機器（v5.6 本番 `spec.yaml gym_layout.equipment` の 8 点、寸法は同じ）")
    w("")
    w("| 優先 | 区分 | 機器 | 寸法 W×D mm | 高さ | kg |")
    w("|---:|---|---|---|---:|---:|")
    for n, ww, dd, hh, kg, pr in sorted(GY.EQUIP, key=lambda e: e[5]):
        w(f"| {pr} | {'**必須**' if n in GY.MANDATORY else '任意'} | {n} | {ww:,}×{dd:,} | {hh:,} | {kg:,} |")
    w("")
    w("**必須 5 点（ユーザー指示）**: トレッドミル・パワーラック・ベンチ・可変ダンベル（本表ではダンベルラック 2,000×600 に当てた）・ストレッチマット。この 5 点は削減リストに入れず必ず置く。任意の機器は クロストレーナー→レッグプレス→ラットプル・ロー の順に外す（§12 Q14）。")
    w("")
    w("### 3.2 判定 G1〜G8（局所座標: ジム内法の西南隅＝(0,0)、x 東・y 北。扉は西面）")
    w("")
    for k, t in GYM_RULES:
        w(f"- {k} {t}")
    w("- 面積の必要条件: 離隔 800 の機器は 400 ずつ膨らませた矩形が重ならないので `halo_need ≦ (W+800)(D+800)`。満たさない組合せは探索せずに不可。")
    w(f"- 探索: 100 刻み（東・北の壁に付く位置は端数も）、壁付け（ベンチ・マットは自由）、2 向き。面積の大きい機器から置く深さ優先。任意の機器を優先度の低いものから 1 点ずつ外し、最初に収まる組合せを採る。1 組合せの上限: 節点 `NODE_MAX = {GY.NODE_MAX:,}`、葉 `LEAF_MAX = {GY60.LEAF_MAX:,}`（v5.9 は 200,000。W1・WB の 6 点目が 257,443 葉目で見つかるため gym60 で引き上げ。節点の上限は同じ）。超えたら「探索で不可」と記録。決定的（乱数なし）。")
    w("")
    w("### 3.3 形（案ごとのジム内法。局所 = 建物座標 −（ジムの x0, 100））")
    w("")
    w("| 案 | ジム 内法（建物座標） | W×D | m²（畳） | 西面の扉（局所 y） | 高窓（局所） |")
    w("|---|---|---|---|---|---|")
    for i in IDS:
        gs = s[i]["gym_shape"]
        q = gym_rect(P[i])
        ws_ = "・".join(f"{a} {x0:,}–{x1:,}" for a, x0, x1 in gs["wins"])
        w(f"| {i} | ({q[0]}, {q[1]}, {q[2]}, {q[3]}) | {gs['W']:,}×{gs['D']:,} | {gs['W'] * gs['D'] / 1e6:.2f}（{gs['W'] * gs['D'] / 1e6 / TAT:.2f}） | {gs['door'][0]:,}–{gs['door'][1]:,} | {ws_} |")
    w("")
    w("### 3.4 案ごとの配置（保存結果 `study/v60/gym60_out.json`）")
    w("")
    for i in IDS:
        r = fit.get(i)
        if not r:
            continue
        w(f"**{i}**（{r['W']:,}×{r['D']:,}、{len(r['placed'])} 点、外した機器: {'・'.join(r['dropped']) or 'なし'}）")
        w("")
        w("| 機器 | 局所 (x0,y0,x1,y1) | 付帯ゾーン（局所） |")
        w("|---|---|---|")
        for n, rr, z in r["placed"]:
            w(f"| {n} | {tuple(rr)} | {tuple(z) if z else '—'} |")
        w("")
    w("### 3.5 結果（全案。W1・W2・W3・WA はここで確定）")
    w("")
    w("| 案 | ジム W×D | 8 点 | 7 点（−クロストレーナー） | 6 点（−レッグプレスも） | 5 点（−ラットプルも） | 必須 5 点 | 外した機器 |")
    w("|---|---|---|---|---|---|---|---|")
    for i in IDS:
        r = fit.get(i)
        if not r:
            continue
        lg = {x[0]: x for x in r["log"]}

        def cell(n):
            x = lg.get(n)
            return "—" if not x else f"{x[3]}（{x[1]}/{x[2]}）"
        names = {n for n, _, _ in r["placed"]}
        okm = set(GY.MANDATORY) <= names and not r.get("mandatory_fail")
        w(f"| {i} | {r['W']:,}×{r['D']:,} | {cell(0)} | {cell(1)} | {cell(2)} | {cell(3)} | {'配置できる' if okm else '**入らない（却下理由）**'} | {'・'.join(r['dropped'])} |")
    w("")
    w("（括弧は 面積の下限 halo_need／(W+800)(D+800) m²。「探索で不可」は節点の上限まで配置が見つからなかった意味で、厳密な不可能の証明ではない。）")
    w("")
    nogo = [i for i in IDS if i not in gok]
    w("- 判定: " + ("**全 6 案で必須 5 点が配置できた。** " if not nogo else f"必須 5 点が入らない案: {'・'.join(nogo)}（却下）。") +
      "ジムは 4,100〜4,400 の細長い形になるが、v5.9 の 5,000×5,525 と同じ 6 点（必須 5＋ラットプル・ロー）が入る。**レッグプレスとクロストレーナーは削減**（v5.9 と同じ。v5.6 本番の 8 点配置は離隔 800 を全機器間で満たしていない）。")
    w("- 収納の扱いは v5.9 と同じ（収納・ロッカー・測定カウンターなし。小物は家の収納へ）。")
    w("")
    w("## 4. 探索の件数")
    w("")
    L += search_section()
    w("### 4.1 律速: 東西幅が 12,500 より縮まない理由")
    w("")
    w("| 室・要件 | 入らなくなる東西幅 | 内容 |")
    w("|---|---|---|")
    for a, b_, t in LIMIT_ROWS:
        w(f"| {a} | {b_} | {t} |")
    w("")
    w("選定案の列の内法（RC 線の間隔、mm）:")
    w("")
    w("| 案 | 西列 Wi | 中央（半列）Ci | 東列 Ei | X |")
    w("|---|---:|---:|---:|---:|")
    for i in IDS:
        a, c_, e_ = _inner_spans(s[i])
        w(f"| {i} | {a:,} | {c_:,} | {e_:,} | {s[i]['bbox'][0]:,} |")
    w("")
    w("### 4.2 試して採らなかったもの（却下の記録）")
    w("")
    w(f"- **E2**（階段中央）: 最良 {T1['fams'][1]['minfloor'] if T1 else '-'} m²・S0 33,048 万円で V1 比 −379 万円しかなく、東西 13,600 で縮小が小さい。W は立てない。")
    if v59f and v59t5:
        w(f"- **v5.9 の族 T1〜T6 の再探索**（v6.0 の枠）: 成立 {parse_totals('search60_v59fam_T1_T2_T3_T4_T5_T6_out.txt')[3]:,}、最良 {best59}。X の下限（11,985）は効かない。")
    if alt:
        w(f"- **別解釈（X −23.5%）**: 成立 {alt['fams'][0]['done']:,}・形の最小延床 {alt['fams'][0]['minfloor']} m² で既定の H1 と同一。別枠の案は立てない（L5）。")
    w("- **ジム起因の却下は 0**。ジムの 17 畳 ±0.1 畳は Ei 4,100〜5,200 で 25 刻みに入る。")
    w("- **偏心率 >0.13 の却下**: H1 の要件不適合 60 件は全部 1F X の偏心率（§4 の H1）。選定した案はすべて 0.13 以内。")
    w("- **K ゾーンを南北向き**にして W を 4,050 まで縮める形: LDK の奥行が 8,750 になり Y3 が深くなって延床が V1 と同等（試算 345.0 m²）。族にしない。")
    w("- **WA（凹形）**: 欠き込みで外皮が増え、W1 より高い（§10）。**WB（南北 −15% 枠）**: W1 比 −153 万円しか縮まず、Y の下限はほぼ効かない。いずれも参考。")
    w("")
    w("## 5. 比較表（実測）")
    w("")
    w("費用は万円（中×中・2026 年の実質・税込）。偏心率・壁量は 1F-X／1F-Y／2F-X／2F-Y の順。余剰は 25 m² 単位＋端数。v5.9 V1 は `study/v59/patterns59.json`。")
    w("")
    labs = {"WA": "（凹・参考）", "WB": "（Y 緩和・参考）"}
    w("| 指標 | v5.6 本番 | v5.9 V1 | " + " | ".join(i + labs.get(i, "") for i in IDS) + " |")
    w("|---|---:|---:|" + "---:|" * len(IDS))

    def row(label, bv, v1v, fn):
        w(f"| {label} | {bv} | {v1v} | " + " | ".join(fn(s[i]) for i in IDS) + " |")
    row("壁芯 X×Y（mm）", f"{X0:,}×{Y0:,}", f"{v1['bbox'][0]:,}×{v1['bbox'][1]:,}", lambda x: f"{x['bbox'][0]:,}×{x['bbox'][1]:,}")
    row("軸の変更量（東西／南北）", "—", f"{100 * (v1['bbox'][0] / X0 - 1):+.1f}%／{100 * (v1['bbox'][1] / Y0 - 1):+.1f}%",
        lambda x: f"{100 * (x['bbox'][0] / X0 - 1):+.1f}%／{100 * (x['bbox'][1] / Y0 - 1):+.1f}%")
    row("族・W/C/E・D（mm）", "—", "T5・5200/3700/5200・12300", lambda x: x["fam"] + "・" + "{W}/{C}/{E}・{D}".format(**x["params"]) + (f"（欠き込み {x['params']['notch']}）" if "notch" in x["params"] else ""))
    row("**延床 m²**（v5.6 比）", f"{b['floor']:.2f}", f"{v1['floor']:.2f}（{v1['floor'] - b['floor']:+.2f}）", lambda x: f"{x['floor']:.2f}（{x['floor'] - b['floor']:+.2f}）")
    row("延床 v5.6 比 %", "—", f"{100 * (v1['floor'] / b['floor'] - 1):+.1f}%", lambda x: f"{100 * (x['floor'] / b['floor'] - 1):+.1f}%")
    row("各階の床 m²（1F＝2F）", f"{b['floor_each']:.2f}", f"{v1['floor_each']:.2f}", lambda x: f"{x['floor_each']:.2f}")
    row("建築面積 m²", f"{b['foot']:.2f}", f"{v1['foot']:.2f}", lambda x: f"{x['foot']:.2f}")
    row("外皮 m²", f"{b['env']:.1f}", f"{v1['env']:.1f}", lambda x: f"{x['env']:.1f}")
    row("UA_tb（<0.26）", f"{b['ua']:.4f}", f"{v1['ua']:.4f}", lambda x: f"{x['ua']:.4f}")
    row("窓 m²", f"{b['win']:.2f}", f"{v1['win']:.2f}", lambda x: f"{x['win']:.2f}")
    row("偏心率（≦0.13）", _ecc(b), _ecc(v1), _ecc)
    row("偏心率の最大（実測、判定は >0.13 で却下）", f"{max(b['ecc']):.4f}", f"{max(v1['ecc']):.4f}", lambda x: f"{x['ecc_max_raw']:.4f}")
    row("壁量（≧12）", _wall(b), _wall(v1), _wall)
    row("壁長 m（1FX/1FY/2FX/2FY）", "—", "—", lambda x: "/".join(f"{v:.2f}" for v in x["Lw"]))
    w("| ジム 内法（m²） | 5,000×6,500（32.40） | 5,000×5,525（27.62） | " + " | ".join(f"{s[i]['gym_shape']['W']:,}×{s[i]['gym_shape']['D']:,}（{gyms(i):.2f}）" for i in IDS) + " |")
    row("シアター∩ジム m²", "—", f"{v1['tog']:.2f}", lambda x: f"{x['tog']:.2f}")
    row("動線面積 m²（比）", f"{b['circ']:.2f}（{b['circ_ratio']:.1f}%）", f"{v1['circ']:.2f}（{v1['circ_ratio']:.1f}%）", lambda x: f"{x['circ']:.2f}（{x['circ_ratio']:.1f}%）")
    row("廊下面積 1F／2F m²", f"{b['cor_area']['1F']:.2f}／{b['cor_area']['2F']:.2f}", f"{v1['cor_area']['1F']:.2f}／{v1['cor_area']['2F']:.2f}", lambda x: f"{x['cor_area']['1F']:.2f}／{x['cor_area']['2F']:.2f}")
    row("2F 最遠歩行 m／1F 玄関→階段 m", f"{h1(b['walk'])}／—", f"{h1(v1['walk'])}／{h1(v1['walk1'])}", lambda x: f"{h1(x['walk'])}／{h1(x['walk1'])}")
    row("階段 踊場", "—", f"{v1['landing']:,}", lambda x: f"{x['landing']:,}")
    row("LDK m²（K／LD 専有／o_used）", "LD 21.16＋K 17.71", f"{v1['ldk']:.2f}（{v1['kz']:.2f}／{v1['ldex']:.2f}／{v1['oused']:.3f}）", lambda x: f"{x['ldk']:.2f}（{x['kz']:.2f}／{x['ldex']:.2f}／{x['oused']:.3f}）")
    row("敷地 S0／A-W／A-S m²", f"{b['cost']['S0']['site']:.2f}／{b['cost']['A-W']['site']:.2f}／{b['cost']['A-S']['site']:.2f}",
        f"{v1['cost']['S0']['site']:.2f}／{v1['cost']['A-W']['site']:.2f}／{v1['cost']['A-S']['site']:.2f}",
        lambda x: f"{x['cost']['S0']['site']:.2f}／{x['cost']['A-W']['site']:.2f}／{x['cost']['A-S']['site']:.2f}")
    row("S0 外構（うち塀の延長）", f"{b['cost']['S0']['outer']:,}（{b['fence']:.2f}m）", f"{v1['cost']['S0']['outer']:,}（{fence_xy(*v1['bbox']):.2f}m）", lambda x: f"{x['cost']['S0']['outer']:,}（{x['fence']:.2f}m）")
    row("建物／土地（S0）", f"{b['cost']['S0']['build']:,}／{b['cost']['S0']['land']:,}", f"{v1['cost']['S0']['build']:,}／{v1['cost']['S0']['land']:,}", lambda x: f"{x['cost']['S0']['build']:,}／{x['cost']['S0']['land']:,}")
    row("**X S0**（v5.6 比／V1 比）", f"{bx['S0']['X']:,}", f"{v1['cost']['S0']['X']:,}（{v1['cost']['S0']['X'] - bx['S0']['X']:+,}）",
        lambda x: f"{x['cost']['S0']['X']:,}（{x['cost']['S0']['X'] - bx['S0']['X']:+,}／{x['cost']['S0']['X'] - v1['cost']['S0']['X']:+,}）")
    row("X A-W（v5.6 比）", f"{bx['A-W']['X']:,}", f"{v1['cost']['A-W']['X']:,}", lambda x: f"{x['cost']['A-W']['X']:,}（{x['cost']['A-W']['X'] - bx['A-W']['X']:+,}）")
    row("X A-S（v5.6 比）", f"{bx['A-S']['X']:,}", f"{v1['cost']['A-S']['X']:,}", lambda x: f"{x['cost']['A-S']['X']:,}（{x['cost']['A-S']['X'] - bx['A-S']['X']:+,}）")
    row("30 年総額 S0", f"{bx['S0']['total30']:,}", f"{v1['cost']['S0']['total30']:,}", lambda x: f"{x['cost']['S0']['total30']:,}")
    w("")
    w(f"v5.6 の列は `gen_v56()` の実測。偏心率は{b['ecc_note']}。")
    w("")
    w("## 6. 余剰面積（階別、25 m² 単位＋端数）と v5.9・v5.6 との差")
    w("")
    w("| 案 | 1F m²（単位＋端数） | 2F m²（単位＋端数） | 計（単位＋端数） | 対 v5.9 V1（1F／2F／計） | 対 v5.6（1F／2F／計） |")
    w("|---|---|---|---|---|---|")
    w(f"| v5.6 | {_unit(sb['1F'])} | {_unit(sb['2F'])} | {_unit(sb['計'])} | — | — |")
    w(f"| v5.9 V1 | {_unit(v1['sur']['1F'])} | {_unit(v1['sur']['2F'])} | {_unit(v1['sur']['計'])} | — | {v1['sur']['1F'][0] - sb['1F'][0]:+.2f}／{v1['sur']['2F'][0] - sb['2F'][0]:+.2f}／{v1['sur']['計'][0] - sb['計'][0]:+.2f} |")
    for i in IDS:
        x = s[i]["sur"]
        w(f"| {i} | {_unit(x['1F'])} | {_unit(x['2F'])} | {_unit(x['計'])} | {x['1F'][0] - v1['sur']['1F'][0]:+.2f}／{x['2F'][0] - v1['sur']['2F'][0]:+.2f}／{x['計'][0] - v1['sur']['計'][0]:+.2f} | "
          f"{x['1F'][0] - sb['1F'][0]:+.2f}／{x['2F'][0] - sb['2F'][0]:+.2f}／{x['計'][0] - sb['計'][0]:+.2f} |")
    w("")
    w("未割当（余剰）の内訳:")
    w("")
    for i in IDS:
        f1 = "・".join(f"{n.replace('未割当（1F ', '').rstrip('）')} {a:.2f}" for f, n, a in s[i]["spares"] if f == "1F") or "なし"
        f2 = "・".join(f"{n.replace('未割当（2F ', '').rstrip('）')} {a:.2f}" for f, n, a in s[i]["spares"] if f == "2F") or "なし"
        w(f"- {i}: 1F {f1}／2F {f2}")
    w("")
    w("2F 南西の未割当（W1〜W3・WA・WB は 9.4〜10.2 m²）は LDK の真上なので寝室にはできない（VERT_BAD）。用途は書斎・納戸・家事室など（§12 Q6）。1F と 2F は同一矩形なので、2F だけを削るには 2F を矩形から外す（セットバック）しかなく、「矩形を維持」を優先して行っていない。")
    w("")
    w("## 7. 廊下の幅（案ごと）")
    w("")
    w("| 案 | 1F 経路（1,100） | 1F 他（1,000） | 2F（1,000。溜まり bay のみ 1,100） |")
    w("|---|---|---|---|")
    for i in IDS:
        path, oth1, f2, bay = _cor_groups(s[i], P[i])
        bays = "；".join(f"{n} の bay {q[2] - q[0]:,}×{q[3] - q[1]:,}" for n, q in bay) or "なし"
        w(f"| {i} | {'・'.join(path)} | {'・'.join(oth1) or 'なし'} | {'・'.join(f2)}（{bays}） |")
    w("")
    w("2F 中央の廊下は 1F の経路廊下（1,100）の真上で 1,000。差 100 は両側 LGS ふかし 50。キッチン通路（アイランド両側）は 1,100 のまま。階段 1,200 のまま。図の赤字は各廊下の宣言幅 `p.cw`（溜まりは 1,100）。")
    w("")
    w("## 8. v5.9・v5.6 との差")
    w("")
    w("### 8.1 v5.9 V1〜V4 との差")
    w("")
    w("| 案 | 延床 | 対 V1 | 対 V2（" + f"{v59['V2']['floor']:.2f}" + "） | 対 V3（" + f"{v59['V3']['floor']:.2f}" + "） | 対 V4（" + f"{v59['V4']['floor']:.2f}" + "） | S0 X 対 V1／V2／V3／V4 | 東西幅 対 V1 |")
    w("|---|---:|---:|---:|---:|---:|---|---:|")
    for i in REC:
        x = s[i]
        w(f"| {i} | {x['floor']:.2f} | {x['floor'] - v59['V1']['floor']:+.2f} | {x['floor'] - v59['V2']['floor']:+.2f} | {x['floor'] - v59['V3']['floor']:+.2f} | {x['floor'] - v59['V4']['floor']:+.2f} | "
          + "／".join(f"{x['cost']['S0']['X'] - v59[k]['cost']['S0']['X']:+,}" for k in ("V1", "V2", "V3", "V4")) + f" | {x['bbox'][0] - v59['V1']['bbox'][0]:+,} |")
    w("")
    w("### 8.2 v5.6 本番との差")
    w("")
    w("| 案 | 延床 | 外形 | S0 X | A-W X | A-S X | 敷地 S0 m² | 1F 余剰 | 2F 余剰 |")
    w("|---|---:|---|---:|---:|---:|---:|---:|---:|")
    for i in IDS:
        x = s[i]
        w(f"| {i} | {x['floor'] - b['floor']:+.2f}（{100 * (x['floor'] / b['floor'] - 1):+.1f}%） | {x['bbox'][0] - X0:+,}×{x['bbox'][1] - Y0:+,} | {x['cost']['S0']['X'] - bx['S0']['X']:+,} | "
          f"{x['cost']['A-W']['X'] - bx['A-W']['X']:+,} | {x['cost']['A-S']['X'] - bx['A-S']['X']:+,} | {x['cost']['S0']['site'] - b['cost']['S0']['site']:+.2f} | "
          f"{x['sur']['1F'][0] - sb['1F'][0]:+.2f} | {x['sur']['2F'][0] - sb['2F'][0]:+.2f} |")
    w("")
    w("### 8.3 室構成の差（v5.9 V1 → v6.0）")
    w("")
    w("1F 未割当（1F 東 7.75・北東 8.46）はほぼ消え（W1 0、W2 1F 東 3.08、W4 北東 5.40）、2F 未割当（南西・西・北西・東）は 1〜3 区画に減る。2F 居室C は東列北（階段の横）→ 西列北（居室B の東）。1F ランドリーは西列北の東帯 → 南帯。トイレは中央コア → 東列北（W1・W2）／東列北の階段の東（W3）／中央コアのまま（W4）。玄関収納は室 → 造作（W1〜W3）。ジムは 5,000×5,525 → 4,100〜4,400×6,275〜6,725（細長）。シアターは横長＋機材収納 400 → 全幅（縦長、機材収納は前室の東）。")
    w("")
    w("## 9. 東西幅縮小で新たに生じる課題")
    w("")
    w("| 観点 | 内容 | 対応・既定 |")
    w("|---|---|---|")
    for a, t, d in NEW_ISSUES:
        w(f"| {a} | {t} | {d} |")
    w("")
    w("実測（本表は §5 と同じ）:")
    w("")
    w("| 案 | 偏心率 1FX／1FY／2FX／2FY | 最大（実測） | 余裕（0.13−最大） | 壁量 1FX／1FY／2FX／2FY（≧12） | RC 線の間隔（内法）西／中／東 |")
    w("|---|---|---:|---:|---|---|")
    for i in IDS:
        a, c_, e_ = _inner_spans(s[i])
        w(f"| {i} | {_ecc(s[i])} | {s[i]['ecc_max_raw']:.4f} | {ECC_LIM - s[i]['ecc_max_raw']:.4f} | {_wall(s[i])} | {a:,}／{c_:,}／{e_:,} |")
    w("")
    w("### 9.1 LEGAL・使い勝手の確認")
    w("")
    w("| 観点 | 判定 | 内容 |")
    w("|---|---|---|")
    for a, j, t in LEGAL_ROWS:
        w(f"| {a} | {j} | {t} |")
    w("")
    w("## 10. 推奨順")
    w("")
    n = s
    dS = lambda i: n[i]["cost"]["S0"]["X"] - n["W1"]["cost"]["S0"]["X"]  # noqa: E731
    why = {
        "W1": f"2.5 列・階段は半列北・トイレ＋主寝室は東列北。延床 {n['W1']['floor']:.2f}・S0 {n['W1']['cost']['S0']['X']:,}（V1 比 {n['W1']['cost']['S0']['X'] - v1['cost']['S0']['X']:+,}、v5.6 比 {n['W1']['cost']['S0']['X'] - bx['S0']['X']:+,}）。2F 最遠歩行 {h1(n['W1']['walk'])} m。弱点は 1F X の偏心率 {n['W1']['ecc'][0]:.3f}（余裕 {ECC_LIM - n['W1']['ecc_max_raw']:.4f}）と 2F 居室A が 9.06（下限）。",
        "W4": f"3 列を維持し v5.9 の動線・玄関・コアをそのまま残す。延床 {n['W4']['floor']:.2f}・S0 {n['W4']['cost']['S0']['X']:,}（V1 比 {n['W4']['cost']['S0']['X'] - v1['cost']['S0']['X']:+,}）。偏心率 {n['W4']['ecc_max_raw']:.3f}・UA {n['W4']['ua']:.4f} で構造・設計変更のリスクが最小。W1 との差 {dS('W4'):+,} 万円は「間取りの馴染み・構造の余裕」の対価。",
        "W2": f"東西を最も縮めた形（{n['W2']['bbox'][0]:,}）。W1 比 {dS('W2'):+,} 万円。東西幅そのものを最優先する場合。1F 東の未割当 {n['W2']['sur']['1F'][0]:.2f} と 1F のみの RC 壁（ジムの北）を含む。偏心率 {n['W2']['ecc_max_raw']:.4f}（余裕 {ECC_LIM - n['W2']['ecc_max_raw']:.4f}）。",
        "W3": f"階段を東列北に置き（v5.9 と同じ位置）、主寝室を玄関寄りの中央北に。延床 {n['W3']['floor']:.2f}・S0 {n['W3']['cost']['S0']['X']:,}。2F 最遠歩行 {h1(n['W3']['walk'])} m・偏心 {n['W3']['ecc'][0]:.3f}。",
    }
    for k, i in enumerate(top, 1):
        w(f"{k}. **{i}**: {why[i]}")
    if ng:
        w("")
        w("偏心率が 0.13 を超えたため却下: " + "・".join(f"{i}（{e:.4f}）" for i, e in ng))
    else:
        w("")
        w(f"偏心率の判定（>0.13 は却下）: W1〜W4・WA・WB の最大は {max(emax.values()):.4f}（{max(emax, key=emax.get)}）で、**却下なし**。推奨順は仕様どおり。")
    wa, wb = n["WA"], n["WB"]
    w(f"- 参考 WA（凹）: W1 より S0 {dS('WA'):+,} 万円（欠き込みで外皮 {wa['env'] - n['W1']['env']:+.1f} m²）・偏心率 1FX {wa['ecc'][0]:.3f}（余裕あり）。参考 WB（南北 −11.4%）: W1 より S0 {dS('WB'):+,} 万円、延床 {wb['floor'] - n['W1']['floor']:+.2f} m²、偏心率 {wb['ecc_max_raw']:.4f}（余裕 {ECC_LIM - wb['ecc_max_raw']:.4f}）。南北の下限はほとんど効いていない。")
    w("")
    w("## 11. 案ごとの詳細")
    for i in IDS:
        r = rows[i]
        p, x = r["p"], r["s"]
        w("")
        w(f"### {i} = {r['fam']}（{r['name']}）")
        w("")
        w(f"- 壁芯外形: {x['bbox'][0]:,}×{x['bbox'][1]:,} mm（1F・2F" + ("同一矩形" if i != "WA" else "とも南面中央に欠き込みのある凹形") + f"）、グリッド {x['grid']}、パラメータ {x['params']}")
        w("- RC 線: " + "、".join(f"{'V x' if l[0] == 'y' else 'H y'}={int(l[1]):,} [{int(l[2]):,}–{int(l[3]):,}]（{'・'.join(l[4])}）" for l in x["lines"]))
        if x["kzone"]:
            w(f"- K ゾーン {x['kzone']}")
        w(f"- v5.9 との差: {DIFF[i]}")
        gw = [wn for wn in p.windows if wn["floor"] == "1F" and wn["room"] == "ジム"]
        w("- ジムの窓: " + "・".join(f"{wn['label']}（{wn['side']} {round(wn['u0']):,}–{round(wn['u1']):,}）" for wn in gw))
        if fit.get(i):
            w(f"- ジムの機器（{len(fit[i]['placed'])} 点）: " + "・".join(f"{nm}" for nm, _, _ in fit[i]["placed"]) + "。削減: " + ("・".join(fit[i]["dropped"]) or "なし"))
        if x["notes"]:
            w("- 備考: " + "／".join(x["notes"]))
        path, oth1, f2, bay = _cor_groups(x, p)
        w(f"- 廊下: 1F 経路 1,100＝{'・'.join(path)}／1F 他 1,000＝{'・'.join(oth1) or 'なし'}／2F 1,000＝{'・'.join(f2)}（溜まり bay は 1,100）")
        w(f"- 偏心率 {_ecc(x)}（最大 {x['ecc_max_raw']:.4f}）・壁量 {_wall(x)}・UA_tb {x['ua']:.4f}")
        w(f"- 延床 {x['floor']:.2f} m²・X S0 {x['cost']['S0']['X']:,}／A-W {x['cost']['A-W']['X']:,}／A-S {x['cost']['A-S']['X']:,} 万円")
        w(f"- 図: ![{i} 1F](v60_{i}_1F.png) ![{i} 2F](v60_{i}_2F.png)（[1F](v60_{i}_1F.png)・[2F](v60_{i}_2F.png)）")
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
    w("共通（W1〜W4）:")
    for t in ["LDK は 1 つの RC 区画（西列南）。K ゾーン（北 3,850 の帯、図の破線）は島 2,400＋通路 1,100×2。",
              "機械室は 2F 西列中段で K ゾーンの直上。玄関は中央列（半列）南。ジムは玄関ホールから Ts-45（W1,200、搬入兼用）。",
              "旧蓄電室区画・1F 居室1・収納（ジム）・ジム倉庫はどの案にも存在しない。"]:
        w(f"- {t}")
    w("")
    w("## 12. 確認が要る項目（既定で進めた）")
    w("")
    w("| # | 項目 | 既定 |")
    w("|---|---|---|")
    for q, t, d in QS:
        w(f"| {q} | {t} | {d} |")
    w("")
    return "\n".join(L) + "\n"


# ================================================================== main
def main(argv):
    if "--search" in argv:
        py = sys.executable
        sd = HERE / "search60.py"
        for args in (["E1", "E2", "H1", "H2"], ["HN"], ["H1", "E1", "--relaxy"], ["H1", "--alt"], ["T1", "T2", "T3", "T4", "T5", "T6", "--v59"]):
            subprocess.run([py, str(sd)] + args, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        subprocess.run([py, str(HERE / "select60.py")], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        subprocess.run([py, str(HERE / "gym60.py")], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)      # 約 10 分
    plt = V._font()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = run_all()
    b = baseline()
    v59 = v59_rows()
    fit = gym_fit()
    for i in IDS:
        r = rows[i]
        if r["R"]:
            raise SystemExit(f"{i} が判定に落ちた: {r['R']}")
        spec = dict(id=i, fam=r["fam"], name=r["name"])
        door = r["s"]["gym_shape"]["door"]
        for f in ("1F", "2F"):
            V.draw(_PltProxy(plt, r["p"], f, fit.get(i) if fit else None, door), spec, r["p"], r["m"], r["c"], f, OUT / f"v60_{i}_{f}.png")
    (OUT / "v60_patterns.md").write_text(md(rows, b, v59, fit), encoding="utf-8")
    top, ng = rank(rows)
    for i in IDS:
        x = rows[i]["s"]
        c = x["cost"]
        print(f"{i} {x['bbox']} 延床 {x['floor']:.2f} X S0/A-W/A-S {c['S0']['X']}/{c['A-W']['X']}/{c['A-S']['X']} ecc {x['ecc_max_raw']:.4f} UA {x['ua']:.4f} "
              f"余剰 {x['sur']['1F'][0]}/{x['sur']['2F'][0]}")
    print("推奨順:", top, "却下:", ng)


if __name__ == "__main__":
    main(sys.argv[1:])
