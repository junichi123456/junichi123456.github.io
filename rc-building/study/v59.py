#!/usr/bin/env python3
"""v5.9 の検討資料: ジム 17 畳（27.54 m²±0.1 畳）・ジムに収納なしで v5.8 の族を総当たりし直した矩形 4 案（V1〜V4）と参考 2 案（VA 凹形・VB ±10% 超）。
本番は v5.6（src/layout_v55.py）のまま。

study/v59/（model59・families59・search59・select59・gym59）で案を生成・判定・費用計算し、次を出力する。
  docs/study/v59_patterns.md                    解釈・機器の収まり・件数・比較表・余剰・廊下幅・案ごとの室表・推奨順・確認事項（手で編集しない）
  docs/study/v59_{V1,V2,V3,V4,VA,VB}_{1F,2F}.png  1F・2F の略平面図（寸法入り、計 12 枚。廊下には幅を赤字で添え、1F はジムの機器を描く）

  python3 study/v59.py            # 再生成（冪等。時刻は書かない）。探索の件数・機器の収まりは study/v59/ の保存結果を読む
  python3 study/v59.py --search   # 先に全探索（約 4 分）・select59・gym59（約 30 分）を走らせて study/v59/ に保存してから再生成（合計 約 35 分）
作図は study/v53.py の _font()・draw() を使う（study/v58.py と同じ方法）。
"""
import csv
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent / "v59"
sys.path.insert(0, str(HERE))
import model59 as G59  # noqa: E402
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families53 as F53  # noqa: E402
import select59 as S  # noqa: E402
import gym59 as GY  # noqa: E402

_spec = importlib.util.spec_from_file_location("study_v53_entry", ROOT / "study" / "v53.py")
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)

OUT = ROOT / "docs" / "study"
TAT = V.TAT
IDS = [s[0] for s in S.SEL]
REC = ["V1", "V2", "V3", "V4"]
V58MAP = {"V1": "U1", "V2": "U2", "V3": "U3", "V4": "U4", "VA": "UA", "VB": "UB"}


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


def v58_rows():
    """v5.8 の 6 案（study/v58/patterns58.json。室・扉・窓まで入っている）。"""
    js = json.loads((ROOT / "study" / "v58" / "patterns58.json").read_text(encoding="utf-8"))
    return {k: js[k] for k in ("U1", "U2", "U3", "U4", "UA", "UB")}


def gym_fit():
    """gym59.py の保存結果（study/v59/gym59_out.json）。"""
    f = HERE / "gym59_out.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def gym_rect(p):
    return next(r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym")["rects"][0]


def gym_items(p, fit):
    """案 p のジム機器を建物座標へ戻す（局所 + (ジム x0, 100)）。戻り値: [(名称, 矩形, 付帯ゾーン or None)]、扉前の 1,200×1,200。"""
    q = gym_rect(p)
    ox, oy = q[0], q[1]
    items = []
    for n, rr, z in fit.get("placed", []):
        items.append((n, (rr[0] + ox, rr[1] + oy, rr[2] + ox, rr[3] + oy), None if z is None else (z[0] + ox, z[1] + oy, z[2] + ox, z[3] + oy)))
    return items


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
            ax.text((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, n.replace("＋", "\n＋"), ha="center", va="center", fontsize=4, color="#000", zorder=8)
            if z:
                ax.add_patch(Rectangle((z[0], z[1]), z[2] - z[0], z[3] - z[1], fc="none", ec="#666", lw=.4, ls="--", zorder=6))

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
            if self._floor == "1F" and self._fit is not None:
                self._gym(ax)
            return orig(*aa, **kk)
        fig.savefig = save
        return fig, ax


# ================================================================== 探索結果の読み込み
def _blocks(txt):
    return re.split(r"^## ", txt, flags=re.M)[1:]


def parse_search(fname):
    """search59 の出力から族ごとの件数・却下理由・合計行・範囲・上位 15 を取る。"""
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


SEARCHES = (("search59_T1_T2_T3_T4_T5_T6_out.txt", "本案の族（T1〜T6、軸 ±10%・延床 346.44〜423.42 m²）"),
            ("search59_N5_out.txt", "参考・凹形の族（N5）"),
            ("search59_relax_T1_T2_T3_T4_T5_T6_out.txt", "参考枠（T1〜T6、軸 ±15%・延床の下限なし）"))


def search_section():
    L = []
    for fname, title in SEARCHES:
        d = parse_search(fname)
        L += [f"### {title}", ""]
        if d is None:
            L += [f"（study/v59/{fname} がありません。`python3 study/v59.py --search` で作成）", ""]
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


def limiting_table(rows, v58):
    """律速の分解: Y3 = 100 + max(L, G, 中央列) + 100 の L（LDK の奥行）と G（ジムの奥行）。"""
    L = ["| 案 | Wi（西列の内法） | L（LDK 奥行） | G v5.8（20 畳） | G v5.9（17 畳） | 律速 |", "|---|---:|---:|---:|---:|---|"]
    for i in IDS:
        p = rows[i]["p"]
        Wi = rows[i]["s"]["params"]["W"] - 200
        Ld = F53.ldk_depth(Wi, True)
        q = gym_rect(p)
        g9 = q[3] - q[1]
        g8r = next(r for r in v58[V58MAP[i]]["rooms"] if r["floor"] == "1F" and r["name"] == "ジム")["rects"][0]
        g8 = g8r[3] - g8r[1]
        L.append(f"| {i}/{V58MAP[i]} | {Wi:,} | {Ld:,} | {g8:,} | {g9:,} | {'LDK' if Ld >= max(g8, g9) else 'ジム'} |")
    return L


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


def _area(rooms, floor, name):
    return sum(sum((q[2] - q[0]) * (q[3] - q[1]) / 1e6 for q in r["rects"]) if r.get("rects") else r["area"]
               for r in rooms if r["floor"] == floor and r["name"] == name)


K_ROWS = [
    ("K1", "「3 畳減らす」の基準", "現行の要件 ジム 20 畳（32.40 m²）から 3 畳（4.86 m²）減らし **17 畳 = 27.54 m²**（1 畳 = 1.62 m²、`model53.TAT`）。許容は他の指示室と同じ **±0.1 畳 = ±0.162 m² → 27.378〜27.702 m²**（下限・上限とも含む）。"),
    ("K2", "17 畳の中身", "**ジム本体の運動スペースのみ**（内法矩形 1 つ）。収納・付帯の倉庫・拡張部は含めない。"),
    ("K3", "「ジムに収納は不要」", "ジム内・ジムに付随する収納を全廃: (i) 室 `収納（ジム）`（v5.8 U1 2.88 m²・UB 2.25 m²）、(ii) ジムからだけ入る `未割当（1F 東）`（扉ラベル「ジム倉庫」。v5.8 U2 5.04・U3 7.29・U4 8.82・UA 6.00 m²）、(iii) 室内の棚・ロッカー・器具収納・測定カウンター J-K1（v5.6 本番の `gym_layout.counter`）。"),
    ("K4", "3 畳減と収納撤廃の関係", "**別々に数える**。17 畳は収納を含まない本体の面積。収納撤廃分は 17 畳の外で**追加の削減**（ジム関係の床は U1 形で 32.50＋2.88＝35.38 → 27.62 m²、−7.75 m²＝約 4.8 畳）。"),
    ("K5", "ジム区画の余り", "東列南の区画（奥行 Y3−200）からジムの奥行を引いた余り `rest_d = Dc − gd − 100`: **≧600 は `未割当（1F 東）`（role spare、扉は 1F `廊下（東）` から Y3 の RC 壁を抜いて W800。ジムとの間は LGS 遮音壁で扉なし）**、<600 は LGS ふかし（室を作らない）。`収納（ジム）`（aux）は作らない。用途の第 1 候補は**家全体の納戸**（ジム専用にはしない。用途確定は §11）。"),
    ("K6", "基準の枠組み", "v5.8 のまま: 廊下 玄関→階段 1,100／他 1,000（2F 階段前の溜まり 2,500×1,100 は 1,100）、階段 1 か所 有効 1,200・階段下収納、シアター 14 畳＋前室、玄関ホール 4 畳・浴室 5 畳・主寝室 6.0 畳、LDK（共有 ≦15%・島通路 1,100）、トイレ各階 3.5〜3.8・上下同位置、機械室 10〜11（2F）、2F 居室 4 室、図書室、浴室系 1F のみ、防音緩衝、偏心率 ≦0.13、UA_tb＜0.26、壁量 ≧12、外断熱、RC t200、1F=2F 同一矩形、外形変更 ±10%（各軸と延床 346.44〜423.42）、ジム搬入（玄関ホールから W1,200 の扉）。**変えるのはジムの面積（と収納なし）だけ**。"),
    ("K7", "探索", "v5.8 のコード（族 T1〜T6・N5、刻み、範囲、順位キー）をそのまま流用し、ジムの面積パラメータ（32.40→27.54）とジム区画の余りの扱い（K5）だけ差し替えて総当たりし直す。新しい族は作らない（依頼が「ジムの面積だけ」のため。作るなら §11 の Q7）。"),
    ("K8", "窓", "ジムの東面が短い案で AW-15（W1,400）が AW-11（W2,200、東面中央）と重なる（間 <100）ときは AW-15 を設けない（`_fix_aw15` の修正）。同じ室・同じ面の窓の重なりを `model59.check` で検出する（v5.8 には無い判定）。"),
    ("K9", "シアターとジムの上下", "**維持**（シアター 14 畳はジムの真上。判定「シアター∩ジム >20 m²」は model53 のまま）。ジムが縮んでもシアターは全案でジムの上に収まる（§5 の表）。前室（音響ロック）は 1F 未割当（1F 東）の上。シアターを外す案はジムが律速でないため外形の得がなく、検討して採らない（§4）。"),
    ("K10", "浮き床・遮音ドア", "ジムの床は浮き床（固有振動数 8〜10 Hz 目標、落下エリアはゴム＋合板）を 27.6 m² に縮小。未割当（1F 東）は普通床。ジムの扉は v5.8 と同じ **Ts-45（搬入兼用）W1,200×H2,300**（ブリーフの最低 Ts-35 を満たす）。ジム↔未割当（1F 東）の間仕切りは LGS 遮音二重壁（扉なし）。"),
    ("K11", "案の名前", "v5.8 の U1〜U4・UA・UB と同じ族・同じ寸法になるので **V1〜V4・VA・VB**（V = v5.9）。"),
    ("K12", "費用", "`finance/land_option.totals('中','中', key)` を v5.6 系統のまま（model57.cost）。浮き床・ゴム床・遮音壁の内装単価はモデルにないため、ジム縮小による内装費の差は**数えない**（費用差 0、要確認 §11）。"),
]

LEGAL_ROWS = [
    ("採光（居室の窓）", "適合（判定は窓の有無）", "ジムは AW-11・AW-13（＋V1/VA/VB は AW-15）。V2・V3 は AW-15 を省く（V4 は v5.8 から AW-15 なし）。ジムを居室扱いする場合の有効採光面積（1/7）は本番化のとき確認。"),
    ("排煙", "要確認", "ジムは機械排煙（v5.6 と同じ東系統）。面積縮小で風量は減る方向。"),
    ("ジム床荷重", "適合（不変）", "設計用 5,000 N/m²（提案）・浮き床。機器 2 点減で 550 kg 減（レッグプレス 400・クロストレーナー 150）。"),
    ("ジム搬入", "適合", "玄関ホール→Ts-45 W1,200→扉前 1,200×1,200 の溜まり→幅 800 以上の通路（G3・G5）。"),
    ("防音", "適合／要確認", "シアターはジムの真上（∩ ≧20.60）。ジム↔未割当（1F 東）は LGS 遮音二重壁。未割当（1F 東）を寝室にしない（ジムと 100 の LGS で接し、音源↔寝室 >250 を満たさない）。"),
    ("収納なし", "適合", "収納（ジム）・ジム倉庫・棚・ロッカー・測定カウンターなし（check で検出）。"),
]

GYM_RULES = [
    ("G1", "機器は内法の内側、互いに重ならない。"),
    ("G2", "**機器どうしの離隔 ≧800**（矩形間の最短距離。壁には付けてよい。ストレッチマットも機器として扱う）。"),
    ("G3", "扉の前 1,200×1,200（Ts-45 の軌跡・搬入の溜まり）に機器・付帯ゾーンを置かない。"),
    ("G4", "パワーラックの前（長辺のどちらか）1,000 の空き、トレッドミルの後方（短辺のどちらか）500 の安全帯（ともに室内で機器なし。値は v5.6 本番の `house.py treadmill_zone` 500・ブリーフ 34 章「ラックの前の空き 1,000」）。"),
    ("G5", "通行・搬入: 機器を 399 膨らませた残り（＝幅 800 の通路の中心が通れる領域、付帯ゾーンは通れる）が扉の前と 1 つにつながり、各機器から 450 以内に届く。"),
    ("G6", "高さ >2,000 の機器（パワーラック・ラットプル）は高窓 AW-11・AW-13・AW-15（窓台 FL+2,000）の前（壁から 300 以内で窓の範囲）に置かない。"),
    ("G7", "収納・ロッカー・棚・測定カウンターは置かない。ダンベルラックは「使用中の置き台」として機器に数える（出しっぱなし）。"),
    ("G8", "ベンチとダンベルラックの距離 ≦1,500（フリーウェイトのまとまり）。"),
]

DIFF = {
    "V1": "v5.8 U1 と同じ族 T5・同じ寸法・同じ室配置。ジムの奥行 6,500→5,525、`収納（ジム）` 2.88 m² を撤去し、跡は 未割当（1F 東）7.75 m²（廊下（東）から W800 の扉。ジムとは LGS 遮音壁で扉なし）。他の室・扉・窓は座標まで同一。",
    "V2": "v5.8 U2 と同じ寸法・同じ室配置。ジムの奥行 6,125→5,200。ジムから入っていた 未割当（1F 東）（ジム倉庫扉）は廊下（東）から入る未割当（1F 東）9.94 m²（5.04→9.94）に。ジムの東面が短くなり AW-15 を省く。",
    "V3": "v5.8 U3 と同じ寸法・同じ室配置。ジムの奥行 5,900→5,025。未割当（1F 東）は廊下（東）から入る 12.10 m²（7.29→12.10）。AW-15 を省く。シアター∩ジム 20.60（余裕 0.60）。",
    "V4": "v5.8 U4 と同じ寸法・同じ室配置。ジムの奥行 5,800→4,925。未割当（1F 東）は廊下（東）から入る 13.72 m²（8.82→13.72）。AW-15 は v5.8 でも省いていた。",
    "VA": "参考。v5.8 UA と同じ凹形（N5）。ジムの奥行 6,500→5,525。未割当（1F 東）10.88 m²（廊下（東）から）。",
    "VB": "参考。v5.8 UB と同じ（T5・南北 −12.1%・延床 −10.8%）。`収納（ジム）` 2.25 m² を撤去、未割当（1F 東）7.12 m²。軸 ±15%・延床の下限なしの枠で成立。",
}

QS = [
    ("Q1", "「3 畳減らす」の基準を要件 20 畳（32.40）とし、17 畳 ±0.1 畳（27.378〜27.702）としたこと", "既定"),
    ("Q2", "収納撤廃分は 17 畳の外で別に削る（17 畳はジム本体のみ）", "既定。U1 形でジム関係 −7.75 m²"),
    ("Q3", "機器の優先度（フリーウェイト＞トレッドミル＞マット＞ラットプル＞レッグプレス＞クロストレーナー）と、削減 2 点（レッグプレス・クロストレーナー）", "ユーザー指示で必須 5 点（トレッドミル・パワーラック・ベンチ・可変ダンベル・ストレッチマット）を確定。「可変ダンベル」はダンベルラック（2,000×600）で代用して判定（可変式の寸法・置き台は未確認）。任意の機器はラットプル・ロー＞レッグプレス＞クロストレーナーの順"),
    ("Q4", "測定カウンター J-K1 を置かない（体組成計は床置き）、小物はジムの外の家の収納へ", "既定"),
    ("Q5", "浮いた床（未割当（1F 東）7.12〜13.72 m²）の用途。第 1 候補 家の納戸（廊下（東）から）。寝室には不可（ジムに接する）", "要確認"),
    ("Q6", "外形・費用が縮まないこと（ジムは律速でない、延床 −10% 下限）。縮めるなら (a) 延床の下限を外す（VB、−191 万円）、(b) 新しい族", "報告"),
    ("Q7", "新しい族の案: 浮いた東列南の区画へ 1F トイレ（2F トイレも上下同位置で前室の横へ）や主寝室の収納を移し、中央列を縮める。±10% 内では延床の下限に当たり最大 −0.42 m²", "未実施"),
    ("Q8", "V2・V3 で AW-15 を省いた（ジム東面の高窓 1 つ減、採光・眺望は AW-11・AW-13 で確保）", "既定"),
    ("Q9", "V3 のシアター∩ジム 20.60（判定 >20 の余裕 0.60）", "注意"),
    ("Q10", "浮き床・ゴム床・遮音壁の内装費の減（約 4.9〜7.8 m² 分）はモデル外で費用に入れていない", "要確認"),
    ("Q11", "トレッドミル後方の安全帯は本番の 500 を採った（図面の注記「2.0m」と食い違い。2.0m なら 6 点が入らない可能性）", "要確認"),
    ("Q12", "本番化（`layout_v55.py` の `ジム`・`未割当（1F 東）`・`gym_layout`・spec.yaml）は今回しない。本番 v5.6 のジム（32.40・未割当（1F 東）13.23 はジムから入る）はそのまま", "既定"),
    ("Q13", "LEGAL（採光の有効面積・排煙・斜線など）・3D・CG は本番化のとき", "既定"),
]


def md(rows, b, v58, fit):
    s = {i: rows[i]["s"] for i in IDS}
    P = {i: rows[i]["p"] for i in IDS}
    L = []
    w = L.append
    v1 = s["V1"]
    bx = b["cost"]
    X0, Y0 = b["bbox"]
    sb = b["sur"]
    nd = lambda i: v58[V58MAP[i]]  # noqa: E731
    w("# v5.9 ジム 17 畳・ジムに収納なしの間取り最適化（矩形 4 案 V1〜V4＋参考 2 案）")
    w("")
    w("> このファイルは `python3 study/v59.py` が生成する（手で編集しない）。スタディのみ。**本番は v5.6**（`src/layout_v55.py`、壁芯 14.10×13.65 m・延床 384.93 m²）のまま。")
    w("")
    w("## 1. 解釈")
    w("")
    w("依頼（原文）: (1)「ジムの面積を3畳減らしてください」(2) 追加指示「ジムに収納は不要です」")
    w("基準: 本番 v5.6（壁芯 14.10×13.65 m、延床 384.93 m²）、v5.8 スタディ（U1〜U4・UA・UB）。")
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
    gk = lambda i: nd(i)  # noqa: E731
    g58 = _area(nd("V1")["rooms"], "1F", "ジム") + _area(nd("V1")["rooms"], "1F", "収納（ジム）")
    g59 = _area(rows["V1"]["p"] and [dict(floor=r["floor"], name=r["name"], area=rows["V1"]["p"].area(r)) for r in rows["V1"]["p"].rooms], "1F", "ジム")
    w(f"- ジムは **17 畳＝27.54 m²（許容 27.378〜27.702 m²）**、ジム本体の運動スペースのみ。ジム付随の収納（`収納（ジム）`・ジムからだけ入る `未割当（1F 東）`＝「ジム倉庫」扉）は**すべて撤去**。V1 のジム関係の床は {g58:.2f}（ジム 32.50＋収納 2.88）→ {g59:.2f} m²（**{g59 - g58:+.2f} m²**）。")
    w(f"- **外形・延床・費用は v5.8 の各案から縮まない**（V1 {v1['floor']:.2f} m²・S0 の X {v1['cost']['S0']['X']:,} 万円＝v5.8 U1 と同じ）。全族・全寸法の総当たりで件数・最小延床・上位の並びが v5.8 と同一。南の行の奥行 Y3 を決めるのは LDK の奥行で、ジムの奥行ではない（§4 の律速表）。最小案 V1 は延床の下限 346.44 m² の {v1['floor'] - 346.44:+.2f} m² 上に既にある。")
    w("- 減ったジムの床は **1F の未割当（1F 東）** に移る（扉は 1F 廊下（東）から。ジムからは入らない）。1F の余剰が +4.81〜+7.75 m² 増える（§6）。")
    w("- V2・V3 はジムの東面が短くなり AW-15 が AW-11 に重なるため AW-15 を省く（窓 −0.91 m²）。UA_tb が下がり S0 の X が −9 万円。それ以外の案の費用は v5.8 と同じ。")
    w("- 機器: ユーザー指示の**必須 5 点（トレッドミル・パワーラック・ベンチ・可変ダンベル・ストレッチマット）は全案で配置できる**。17 畳には v5.6 の 8 点のうち **6 点（必須 5＋ラットプル・ロー）が入る**。**レッグプレスとクロストレーナーは削減**（全 6 案で同じ。§3.5）。")
    w("")
    w("## 2. 方法")
    w("")
    w("### 2.1 モデル（`study/v59/model59.py`・`families59.py`。v5.8 のコードとの差分だけ）")
    w("")
    w("- `GYM = 17 * TAT`（27.54）、`GYM_RANGE = (GYM − TOL, GYM + TOL)`。`gym_depth59(Ei)` は `d = C25(GYM·1e6/Ei)`、`|Ei·d/1e6 − GYM| ≦ TOL` なら d。")
    w("- `gym_cell_nb59`: 東列南の区画の余り `rest_d = Dc − gd − 100` が ≧600 なら `未割当（1F 東）`（扉は 廊下（東）から W800）、<600 は LGS ふかし。`収納（ジム）` は作らない。")
    w("- `gym17()` コンテキストマネージャ: `families53.gym_depth`・`_gym_cell_nb`・`model53.REQ[\"gym\"]` を一時的に差し替え、**終了時に必ず元へ戻す**（同じ pytest 実行の test_v53/v57/v58 を壊さない）。`nobattery()` も同様。")
    w("- `check()`: `G.check` を `with gym17():` の中で呼ぶ。追加の判定: (a) 同じ階・室・面の窓の u 範囲の間が <100 → 「窓 … が重なる」、(b) 1F に名前に「ジム」を含む role≠gym の室がある、またはジム↔未割当の扉がある → 「ジム付随の収納がある」。")
    w("- `families59._fix_aw15`: ジム東面で `(y1−850−700) − AW-11 の u1 < 100` なら AW-15 を設けない。")
    w("- 費用・敷地・UA・偏心率・余剰は model57（S0・A-W・A-S、中×中、`finance/land_option.py`）をそのまま使う。")
    w("- 校正（`gen_v56` を入れた実測）: 延床 {:.2f}・建築面積 {:.2f}・外皮 {:.1f}・UA_tb {:.4f}・余剰 1F {:.2f}／2F {:.2f}・X S0 {:,}／A-W {:,}／A-S {:,}。".format(
        b["floor"], b["foot"], b["env"], b["ua"], sb["1F"][0], sb["2F"][0], bx["S0"]["X"], bx["A-W"]["X"], bx["A-S"]["X"]))
    w("")
    w("### 2.2 族（v5.8 と同じ。`study/v59/families59.py`）")
    w("")
    w("T1・T5・T4（横長シアター、主寝室の位置と 2F 居室C の入り方が違う）、T2・T6（縦長シアター）、T3（階段中央）、N5（T5＋南面中央の欠き込み、参考）。X は 3 列（西 W・中央 C・東 E）、Y は 2 段（南の行・北の行、境界 Y3）。D（南北）は 12,250–15,050 の 50 刻み（参考枠は 11,600 から）。")
    w("")
    w("### 2.3 評価順（v5.8 と同じ `key`）")
    w("")
    w("S0 の X（土地＋建物）→ 延床 → A-W の X → 外皮 → UA → 偏心率 → 余剰。延床は ±10%（346.44〜423.42）、軸は ±10%（X 12,690–15,510、Y 12,285–15,015）。")
    w("")
    w("## 3. ジム 17 畳の機器の収まり（`study/v59/gym59.py`）")
    w("")
    w("### 3.1 機器（v5.6 本番 `spec.yaml gym_layout.equipment` の 8 点、寸法は同じ）")
    w("")
    w("| 優先 | 区分 | 機器 | 寸法 W×D mm | 高さ | kg |")
    w("|---:|---|---|---|---:|---:|")
    for n, ww, dd, hh, kg, pr in sorted(GY.EQUIP, key=lambda e: e[5]):
        w(f"| {pr} | {'**必須**' if n in GY.MANDATORY else '任意'} | {n} | {ww:,}×{dd:,} | {hh:,} | {kg:,} |")
    w("")
    w("**必須 5 点（ユーザー指示）**: トレッドミル・パワーラック・ベンチ・可変ダンベル（本表ではダンベルラック 2,000×600 に当てた）・ストレッチマット。この 5 点は削減リストに入れず必ず置き、他の機器（ラットプル・ロー・レッグプレス・クロストレーナー）は任意として優先度を 5 点の下に置く（クロストレーナー→レッグプレス→ラットプルの順に外す）。§11 Q3。")
    w("")
    w("### 3.2 判定 G1〜G8（局所座標: ジム内法の西南隅＝(0,0)、x 東・y 北。扉は西面）")
    w("")
    for k, t in GYM_RULES:
        w(f"- {k} {t}")
    w(f"- 面積の必要条件: 離隔 800 の機器は 400 ずつ膨らませた矩形が重ならないので `halo_need ≦ (W+800)(D+800)`。満たさない組合せは探索せずに不可。")
    w(f"- 探索: 100 刻み（東・北の壁に付く位置は端数も）、壁付け（ベンチ・マットは自由）、2 向き。面積の大きい機器から置く深さ優先。優先度の低い機器から 1 点ずつ外し、最初に収まる組合せを採る。1 組合せの上限: 節点 `NODE_MAX = {GY.NODE_MAX:,}`、葉 `LEAF_MAX = {GY.LEAF_MAX:,}`。超えたら「探索で不可」と記録。決定的（乱数なし）。")
    w("")
    w("### 3.3 形（案ごとのジム内法。局所 = 建物座標 −（ジムの x0, 100））")
    w("")
    w("| 案 | ジム 内法（建物座標） | W×D | m²（畳） | 西面の扉（局所 y） | 高窓（局所） |")
    w("|---|---|---|---|---|---|")
    for k, (W_, D_, door, ws) in GY.SHAPES.items():
        if k in rows:
            q = gym_rect(P[k])
            qs = f"({q[0]}, {q[1]}, {q[2]}, {q[3]})"
        else:
            u = nd("V1")
            q = next(r for r in u["rooms"] if r["floor"] == "1F" and r["name"] == "ジム")["rects"][0]
            qs = f"({q[0]}, {q[1]}, {q[2]}, {q[3]})"
        ws_ = "・".join(f"{a} {x0:,}–{x1:,}" for a, x0, x1 in ws)
        lab = k if k in rows else "参考 v5.8 U1"
        w(f"| {lab} | {qs} | {W_:,}×{D_:,} | {W_ * D_ / 1e6:.2f}（{W_ * D_ / 1e6 / TAT:.2f}） | {door[0]:,}–{door[1]:,} | {ws_} |")
    w("")
    w("### 3.4 案ごとの配置（保存結果 `study/v59/gym59_out.json`）")
    w("")
    for k in list(IDS) + ["v58U1"]:
        r = fit.get(k)
        if not r:
            continue
        lab = k if k in rows else "参考 v5.8 U1（20 畳）"
        w(f"**{lab}**（{r['W']:,}×{r['D']:,}、{len(r['placed'])} 点、外した機器: {'・'.join(r['dropped']) or 'なし'}）")
        w("")
        w("| 機器 | 局所 (x0,y0,x1,y1) | 付帯ゾーン（局所） |")
        w("|---|---|---|")
        for n, rr, z in r["placed"]:
            w(f"| {n} | {tuple(rr)} | {tuple(z) if z else '—'} |")
        w("")
    w("### 3.5 結果（全案）")
    w("")
    w("| 案 | ジム W×D | 8 点 | 7 点（−クロストレーナー） | 6 点（−レッグプレスも） | 外した機器 |")
    w("|---|---|---|---|---|---|")
    for k in list(IDS) + ["v58U1"]:
        r = fit.get(k)
        if not r:
            continue
        lg = {x[0]: x for x in r["log"]}

        def cell(n):
            x = lg.get(n)
            return "—" if not x else f"{x[3]}（{x[1]}/{x[2]}）"
        w(f"| {k} | {r['W']:,}×{r['D']:,} | {cell(0)} | {cell(1)} | {cell(2)} | {'・'.join(r['dropped'])} |")
    w("")
    w("（括弧は 面積の下限 halo_need／(W+800)(D+800) m²。「探索で不可」は節点の上限まで配置が見つからなかった意味で、厳密な不可能の証明ではない。）")
    w("")
    w("参考 v5.8 U1（20 畳 5,000×6,500）でも同じ判定では 7 点（クロストレーナーを外す）までしか入らない。つまり **v5.6 本番の 8 点配置は離隔 800 を全機器間で満たしていない**（本番は「離隔 800 は対象なし」）。ジム −3 畳で新たに失うのは **レッグプレス 1 点**。")
    w("")
    w("### 3.6 削減リスト（収まらない・置かない物）")
    w("")
    w("| 機器 | 扱い | 理由 |")
    w("|---|---|---|")
    w("| クロストレーナー（800×1,800・150 kg） | **削減** | 17 畳では 7 点でも配置なし（20 畳でも離隔 800 では入らない）。有酸素はトレッドミル 1 台に集約 |")
    w("| レッグプレス（1,100×1,800・400 kg） | **削減** | 17 畳で 7 点の配置なし。脚はパワーラックのスクワット・デッドリフトで代替 |")
    w("| 測定カウンター J-K1 | 置かない | 収納・棚に当たる（K3） |")
    w("| ロッカー・器具棚・収納（ジム） | 置かない | 依頼「ジムに収納は不要」 |")
    w("| **必須 5 点**: パワーラック＋デッドリフト台・ダンベルラック（可変ダンベル）・ベンチ・トレッドミル・ストレッチマット | **残す（必須。全 6 案で配置できた）** | 5 点だけでも 6 点でも G1〜G8 を満たす |")
    w("| ラットプル・ロー（任意） | 残す（出しっぱなし） | 必須 5 点を置いた上で 6 点目として入る |")
    w("")
    w("機器の重量: 8 点 1,895 kg → 6 点 1,345 kg（−550 kg）。")
    w("")
    w("- 収納の撤廃に伴い置き場がなくなる小物（ベルト・グリップ・ローラー・予備マット・体組成計・血圧計）は、**ジムに置かず**家全体の収納（未割当（1F 東）を納戸にする場合はそこ、または玄関収納）へ。プレートはパワーラック付属のプレートホルダー（機器の一部）に掛ける。ダンベルはダンベルラックに出しっぱなし。")
    w("- 測定カウンター J-K1（v5.6 本番 800×375）は置かない。体組成計は床置き（ストレッチマットの脇、離隔帯の外）とする案を既定にし、要確認（§11 Q4）。")
    w("")
    w("### 3.7 撤去したジム付随の収納（v5.8 → v5.9）")
    w("")
    w("| 案 | v5.8 のジム付随 | v5.8 m² | v5.9 |")
    w("|---|---|---:|---|")
    for i in IDS:
        u = nd(i)
        st = _area(u["rooms"], "1F", "収納（ジム）")
        sp = _area(u["rooms"], "1F", "未割当（1F 東）")
        fromgym = any(d[0] == "1F" and d[1] == "ジム" and "ジム倉庫" in str(d[5]) for d in u["doors"])
        old = "収納（ジム）" if st else ("未割当（1F 東）（ジムから入る「ジム倉庫」扉）" if fromgym else "なし")
        a = st or (sp if fromgym else 0)
        new = _area([dict(floor=r["floor"], name=r["name"], area=P[i].area(r)) for r in P[i].rooms], "1F", "未割当（1F 東）")
        w(f"| {i}（{V58MAP[i]}） | {old} | {a:.2f} | 収納（ジム）・ジム倉庫扉なし。未割当（1F 東）{new:.2f} m²（廊下（東）から） |")
    w("")
    w("## 4. 探索の件数")
    w("")
    L += search_section()
    w("### 4.1 ジム起因の却下と律速")
    w("")
    w("- **ジム起因の却下は 0 件**（`ジム 27.54 が東列 … に入らない` は出ない。Ei 4,400〜6,600 のどれでも 25 刻みで 17 畳 ±0.1 に入る）。窓の重なり（K8）で落ちる組合せは 0（AW-15 を省く処理が先に効く）。")
    w("- v5.8 との違い: 件数・最小延床・最良の寸法は全て同じ。S0 の X が T4/T6/T1/T2 の一部で −9 万円（AW-15 を省いた寸法）。組み立て不可の理由の内訳が変わる（「#F 主寝室が入らない」が増える。ジムが入らない理由で先に落ちていた組合せが主寝室の判定まで進むため）。")
    w("")
    w("Y3 = 100 + max(L, G, 中央列の必要奥行) + 100（families58.gen_T・gen_T3）。L = `families53.ldk_depth(Wi, True)`（LDK 35.88 m² を西列の内法 Wi で割った奥行）、G = ジムの奥行（本表は保存した案の実測）。")
    w("")
    L += limiting_table(rows, v58)
    w("")
    w("- 東列の幅 E は 2F のシアター（幅 Ei−500、14 畳）と北の行（階段 2,500＋主寝室／居室C／未割当）で決まり、ジムでは決まらない（17 畳なら Ei ≧3,838 で入る）。")
    w("- 南北 D は ±10%（≧12,285）と延床の下限 346.44 で決まり（V1 は D=12,300、延床 346.86）、ジムでは決まらない。")
    w("- よって東列の幅・奥行（区画）は不変、区画の中でジムの奥行だけが 875〜975 mm 浅くなる。")
    w("")
    w("### 4.2 試して採らなかったもの")
    w("")
    w("- シアターをジムの真上から外す（例: 2F 東列南を前室＋未割当にしてシアターを別列へ）→ ジムが律速でないので外形は縮まず、防音の集約（ジム・シアターの上下）を失う。不採用。")
    w("- ジムを東列南の区画の北寄せ（at=\"N\"）→ シアター∩ジムが 20 m² を割る（シアターは南寄せ）。不採用。")
    w("- 浮いた区画（V1 で 5,000×1,550）に他室（1F トイレ・主寝室の収納など）を移して中央列を縮める新族 → 「ジムの面積だけ」の指示の範囲外で、しかも延床の下限 346.44 に当たるので ±10% 内では最大 −0.42 m²。作らず §11 Q7 に回す。")
    w("")
    w("## 5. 比較表（実測）")
    w("")
    w("費用は万円（中×中・2026 年の実質・税込）。偏心率・壁量は 1F-X／1F-Y／2F-X／2F-Y の順。余剰は 25 m² 単位＋端数。")
    w("")
    w("| 指標 | v5.6 本番 | " + " | ".join(i + ("（凹・参考）" if i == "VA" else "（±10% 超・参考）" if i == "VB" else "") for i in IDS) + " |")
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

    def gymrow(i):
        p = P[i]
        a = p.area(next(r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym"))
        return f"{a:.2f}（{a / TAT:.2f}）"
    w("| ジム m²（畳） | 32.40（20） | " + " | ".join(gymrow(i) for i in IDS) + " |")
    row("シアター∩ジム m²", "—", lambda x: f"{x['tog']:.2f}")
    row("ジム搬入", "ホールから", lambda x: {0: "扉 1 枚 W1,200", 1: "廊下 1 本を介す"}.get(x["gym_hops"], "-"))
    row("動線面積 m²（比）", f"{b['circ']:.2f}（{b['circ_ratio']:.1f}%）", lambda x: f"{x['circ']:.2f}（{x['circ_ratio']:.1f}%）")
    row("廊下面積 1F／2F m²", f"{b['cor_area']['1F']:.2f}／{b['cor_area']['2F']:.2f}", lambda x: f"{x['cor_area']['1F']:.2f}／{x['cor_area']['2F']:.2f}")
    row("2F 最遠歩行 m／1F 玄関→階段 m", f"{b['walk']:.1f}／—", lambda x: f"{x['walk']:.1f}／{x['walk1']:.1f}")
    row("LDK m²（K ゾーン／LD 専有／o_used）", "LD 21.16＋K 17.71", lambda x: f"{x['ldk']:.2f}（{x['kz']:.2f}／{x['ldex']:.2f}／{x['oused']:.3f}）")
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
    w("### 5.1 v5.8 の 6 案（数値は `study/v58/patterns58.json`）")
    w("")
    w("| 項目 | " + " | ".join(v58) + " |")
    w("|---|" + "---:|" * len(v58))
    w("| 壁芯 X×Y | " + " | ".join(f"{v['bbox'][0]:,}×{v['bbox'][1]:,}" for v in v58.values()) + " |")
    w("| 延床 m² | " + " | ".join(f"{v['floor']:.2f}" for v in v58.values()) + " |")
    w("| 敷地 S0 m² | " + " | ".join(f"{v['cost']['S0']['site']:.2f}" for v in v58.values()) + " |")
    w("| X S0／A-W／A-S 万円 | " + " | ".join(f"{v['cost']['S0']['X']:,}／{v['cost']['A-W']['X']:,}／{v['cost']['A-S']['X']:,}" for v in v58.values()) + " |")
    w("| ジム m²（＋収納（ジム）） | " + " | ".join(f"{_area(v['rooms'], '1F', 'ジム'):.2f}" + (f"＋{_area(v['rooms'], '1F', '収納（ジム）'):.2f}" if _area(v['rooms'], '1F', '収納（ジム）') else "") for v in v58.values()) + " |")
    w("| 余剰 1F／2F m² | " + " | ".join(f"{v['sur']['1F'][0]:.2f}／{v['sur']['2F'][0]:.2f}" for v in v58.values()) + " |")
    w("")
    w("## 6. 余剰面積（階別、25 m² 単位＋端数）と v5.6・v5.8 との差")
    w("")
    w("| 案 | 1F m²（単位＋端数） | 2F m²（単位＋端数） | 計（単位＋端数） | 対 v5.6（1F／2F／計） | 対 v5.8（1F／計） |")
    w("|---|---|---|---|---|---|")
    w(f"| v5.6 | {_unit(sb['1F'])} | {_unit(sb['2F'])} | {_unit(sb['計'])} | — | — |")
    for i in IDS:
        x = s[i]["sur"]
        o = nd(i)["sur"]
        w(f"| {i} | {_unit(x['1F'])} | {_unit(x['2F'])} | {_unit(x['計'])} | {x['1F'][0] - sb['1F'][0]:+.2f}／{x['2F'][0] - sb['2F'][0]:+.2f}／{x['計'][0] - sb['計'][0]:+.2f} | {x['1F'][0] - o['1F'][0]:+.2f}／{x['計'][0] - o['計'][0]:+.2f} |")
    w("")
    w("未割当（余剰）の内訳:")
    w("")
    for i in IDS:
        f1 = "・".join(f"{n.replace('未割当（1F ', '').rstrip('）')} {a:.2f}" for f, n, a in s[i]["spares"] if f == "1F")
        f2 = "・".join(f"{n.replace('未割当（2F ', '').rstrip('）')} {a:.2f}" for f, n, a in s[i]["spares"] if f == "2F")
        w(f"- {i}: 1F {f1}／2F {f2}")
    w("")
    w("2F の未割当は v5.8 と同一。1F と 2F は同一矩形なので、2F だけを削るには 2F を矩形から外す（セットバック）しかなく、「矩形を維持」を優先して行っていない。")
    w("")
    w("## 7. 廊下の幅（案ごと。v5.8 と同じ）")
    w("")
    w("| 案 | 1F 経路（1,100） | 1F 他（1,000） | 2F（1,000。bay のみ 1,100） |")
    w("|---|---|---|---|")
    for i in IDS:
        path, oth1, f2, bay = _cor_groups(s[i], P[i])
        bays = "；".join(f"{n} の bay {q[2] - q[0]:,}×{q[3] - q[1]:,}" for n, q in bay) or "なし"
        w(f"| {i} | {'・'.join(path)} | {'・'.join(oth1) or 'なし'} | {'・'.join(f2)}（{bays}） |")
    w("")
    w("2F 中央の廊下は 1F の経路廊下（1,100）の真上で 1,000。差 100 は両側 LGS ふかし 50。キッチン通路（アイランド両側）は 1,100 のまま。階段 1,200 のまま。未割当（1F 東）への入口の廊下（東）は 1F 他の廊下（幅 1,000）。")
    w("")
    w("## 8. v5.8・v5.6 との差")
    w("")
    w("| 案 | 対 v5.8 | 延床 | 外形 | S0 X | A-W X | A-S X | 敷地 S0 | 1F 余剰 | ジム関係の床（本体＋収納（ジム）） | 対 v5.6: 延床／S0 X |")
    w("|---|---|---:|---|---:|---:|---:|---:|---:|---|---|")
    for i in IDS:
        x, o = s[i], nd(i)
        g8 = _area(o["rooms"], "1F", "ジム") + _area(o["rooms"], "1F", "収納（ジム）")
        g9 = P[i].area(next(r for r in P[i].rooms if r["floor"] == "1F" and r["role"] == "gym"))
        same = "同じ" if tuple(o["bbox"]) == tuple(x["bbox"]) else "違う"
        w(f"| {i} | {V58MAP[i]} | {x['floor'] - o['floor']:+.2f} | {same} | {x['cost']['S0']['X'] - o['cost']['S0']['X']:+,} | {x['cost']['A-W']['X'] - o['cost']['A-W']['X']:+,} | "
          f"{x['cost']['A-S']['X'] - o['cost']['A-S']['X']:+,} | {x['cost']['S0']['site'] - o['cost']['S0']['site']:+.2f} | {x['sur']['1F'][0] - o['sur']['1F'][0]:+.2f} | "
          f"{g8:.2f}→{g9:.2f}（{g9 - g8:+.2f}） | {x['floor'] - b['floor']:+.2f}／{x['cost']['S0']['X'] - bx['S0']['X']:+,} |")
    w("")
    w("東列: 幅 E・区画奥行は不変。ジムの奥行は " + "・".join(
        f"{i} {next(r for r in nd(i)['rooms'] if r['floor'] == '1F' and r['name'] == 'ジム')['rects'][0][3] - next(r for r in nd(i)['rooms'] if r['floor'] == '1F' and r['name'] == 'ジム')['rects'][0][1]:,}→{gym_rect(P[i])[3] - gym_rect(P[i])[1]:,}" for i in IDS) + "。")
    w("")
    w("v5.8 U2〜UA の未割当（1F 東）はジムから入る「ジム倉庫」なので、「ジム関係の床」に含めない（v5.8 の室名どおり未割当）。V2・V3 の S0 の X が −9 万円なのは AW-15 の省略（窓 −0.91 m² → UA_tb 低下）による。")
    w("")
    w("## 9. 推奨順")
    w("")
    n = s
    dS = lambda i: n[i]["cost"]["S0"]["X"] - n["V1"]["cost"]["S0"]["X"]  # noqa: E731
    why = {
        "V1": f"延床・S0 X とも最小（S0 {n['V1']['cost']['S0']['X'] - bx['S0']['X']:+,} 万円、v5.6 比）。ジム {gymrow('V1')} m²、機器 6 点。浮いた {_area([dict(floor=r['floor'], name=r['name'], area=P['V1'].area(r)) for r in P['V1'].rooms], '1F', '未割当（1F 東）'):.2f} m² は未割当（1F 東、廊下（東）から）＝家の納戸候補で、旧 主寝室の跡と合わせ 1F の未割当 {n['V1']['sur']['1F'][0]:.2f} m²。",
        "V2": f"主寝室を階段の横に保つ場合。V1 より {dS('V2'):+,} 万円（S0）。AW-15 を省く。",
        "V3": f"シアター縦長。V1 より {dS('V3'):+,} 万円。シアター∩ジムの余裕が {n['V3']['tog'] - 20:.2f} m² と小さい（ジムをこれ以上縮めると判定に落ちる）。",
        "V4": f"階段中央・2F 歩行 {n['V4']['walk']:.1f} m。延床 {n['V4']['floor']:.2f} で最大、V1 より {dS('V4'):+,} 万円。",
    }
    for k, i in enumerate(REC, 1):
        w(f"{k}. **{i}**: {why[i]}")
    va, vb = n["VA"], n["VB"]
    w(f"- 参考 VA（凹）: V1 より S0 {dS('VA'):+,} 万円・偏心率 1FX {va['ecc'][0]:.3f}。参考 VB（±10% 超）: V1 より S0 {dS('VB'):+,} 万円、条件（±10%）外。")
    w("- ジム −3 畳＋収納撤去は、**どの案でも外形・費用をほぼ変えない**（V2・V3 の −9 万円は窓 1 つ分）。外形を縮めたいなら延床 −10% の下限を外す（VB）か、新しい族（§11 Q7）が要る。")
    w("")
    w("## 10. 案ごとの詳細")
    for i in IDS:
        r = rows[i]
        p, x = r["p"], r["s"]
        w("")
        w(f"### {i} = {r['fam']}（{r['name']}）")
        w("")
        w(f"- 壁芯外形: {x['bbox'][0]:,}×{x['bbox'][1]:,} mm（1F・2F" + ("同一矩形" if i != "VA" else "とも南面中央に欠き込みのある凹形") + f"）、グリッド {x['grid']}、パラメータ {x['params']}")
        w("- RC 線: " + "、".join(f"{'V x' if l[0] == 'y' else 'H y'}={int(l[1]):,} [{int(l[2]):,}–{int(l[3]):,}]" for l in x["lines"]))
        if x["kzone"]:
            w(f"- K ゾーン {x['kzone']}")
        w(f"- v5.8 との差: {DIFF[i]}")
        gw = [wn for wn in p.windows if wn["floor"] == "1F" and wn["room"] == "ジム"]
        w("- ジムの窓: " + "・".join(f"{wn['label']}（{wn['side']} {round(wn['u0']):,}–{round(wn['u1']):,}）" for wn in gw))
        if fit.get(i):
            w("- ジムの機器（6 点）: " + "・".join(f"{nm}" for nm, _, _ in fit[i]["placed"]) + "。削減: " + "・".join(fit[i]["dropped"]))
        if x["notes"]:
            w("- 備考: " + "／".join(x["notes"]))
        path, oth1, f2, bay = _cor_groups(x, p)
        w(f"- 廊下: 1F 経路 1,100＝{'・'.join(path)}／1F 他 1,000＝{'・'.join(oth1) or 'なし'}／2F 1,000＝{'・'.join(f2)}")
        w(f"- 延床 {x['floor']:.2f} m²・X S0 {x['cost']['S0']['X']:,}／A-W {x['cost']['A-W']['X']:,}／A-S {x['cost']['A-S']['X']:,} 万円")
        w(f"- 図: ![{i} 1F](v59_{i}_1F.png) ![{i} 2F](v59_{i}_2F.png)（[1F](v59_{i}_1F.png)・[2F](v59_{i}_2F.png)）")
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
    w("共通（V1〜V4）:")
    for t in ["LDK は 1 つの RC 区画（西列南）。K ゾーン（北 3,850 の帯、図の破線）は島 2,400＋通路 1,100×2。",
              "機械室は 2F 西列中段で K ゾーンの直上。玄関は中央列南。ジムは玄関ホールから Ts-45（W1,200、搬入兼用）。",
              "旧蓄電室区画・1F 居室1・収納（ジム）・ジム倉庫はどの案にも存在しない。"]:
        w(f"- {t}")
    w("")
    w("## 11. 確認が要る項目（既定で進めた）")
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
        for args in (["T1", "T2", "T3", "T4", "T5", "T6"], ["N5"], ["T1", "T2", "T3", "T4", "T5", "T6", "--relax"]):
            subprocess.run([py, str(HERE / "search59.py")] + args, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        subprocess.run([py, str(HERE / "select59.py")], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        subprocess.run([py, str(HERE / "gym59.py")], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)   # 約 30 分
    plt = V._font()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = run_all()
    b = baseline()
    v58 = v58_rows()
    fit = gym_fit()
    for i in IDS:
        r = rows[i]
        if r["R"]:
            raise SystemExit(f"{i} が判定に落ちた: {r['R']}")
        spec = dict(id=i, fam=r["fam"], name=r["name"])
        for f in ("1F", "2F"):
            V.draw(_PltProxy(plt, r["p"], f, fit.get(i) if fit else None, GY.SHAPES[i][2]), spec, r["p"], r["m"], r["c"], f, OUT / f"v59_{i}_{f}.png")
    (OUT / "v59_patterns.md").write_text(md(rows, b, v58, fit), encoding="utf-8")
    for i in IDS:
        x = rows[i]["s"]
        c = x["cost"]
        print(f"{i} {x['bbox']} 延床 {x['floor']:.2f} X S0/A-W/A-S {c['S0']['X']}/{c['A-W']['X']}/{c['A-S']['X']} ecc {max(x['ecc']):.3f} UA {x['ua']:.4f} "
              f"余剰 {x['sur']['1F'][0]}/{x['sur']['2F'][0]}")


if __name__ == "__main__":
    main(sys.argv[1:])
