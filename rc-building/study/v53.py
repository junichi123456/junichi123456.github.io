#!/usr/bin/env python3
"""v5.3 外形スタディ（4 案 P1〜P4）の入口。本番の間取りは v5.2（src/layout_v52.py）のまま。

study/v53/families53.py の生成器で 4 案を再生成し、model53.check で判定し、次を出力する。
  docs/study/v53_patterns.md                    比較表・案ごとの室表・推奨順・確認事項（手で編集しない）
  docs/study/v53_P{1..4}_{1F,2F}.png            1F・2F の略平面図（寸法入り、計 8 枚）

  python3 study/v53.py            # 再生成（冪等。時刻は書かない）
  python3 study/v53.py --search   # 先に全探索（約 250 秒）を走らせてから再生成
"""
import json
import math
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent / "v53"
sys.path.insert(0, str(HERE))
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402

OUT = ROOT / "docs" / "study"
TAT = 1.62

# 4 案（費用順に番号。推奨順は REC）。引数は families53 の gen 関数に合わせる
PATTERNS = [
    dict(id="P1", fam="F4", args=(5000, 3700, 5500, 12500), kw=dict(notch=900), name="南面中央 900 欠き込み"),
    dict(id="P2", fam="F1", args=(5200, 3700, 5400, 12300), kw={}, name="2 段・矩形"),
    dict(id="P3", fam="F3", args=(5100, 3700, 5700, 12300), kw={}, name="シアター縦長"),
    dict(id="P4", fam="F2", args=(5100, 4000, 5300, 12700), kw={}, name="東列の南北反転"),
]
REC = ["P2", "P1", "P3", "P4"]

COL = dict(ldk="#f6d9a8", bath="#a8d8f6", wash="#a8d8f6", laundry="#a8d8f6", toilet="#a8d8f6", ps="#cccccc",
           bed="#c8f0c0", lib="#c8f0c0", gym="#f0c0c0", theater="#e0c0f0", ante="#e0c0f0", av="#e0c0f0",
           mech="#dddddd", battery="#dddddd", circ="#fff8d0", stair="#f0f0a0", hall="#fff8d0", genkan="#fff8d0",
           spare="#eeeeee", aux="#f4f4f4")

# 東列・西列の変更点（案ごとの要点。数値は spec §3・§4）
EAST = {
    "P1": "東列は 2 段。南段は 1F ジム（L 形）＋蓄電室、2F シアター（横長）＋前室＋未割当。北段は廊下（東）・階段・主寝室／居室C。v5.2 の中段（蓄電室＋未割当 8.51 m²、2F 前室＋未割当 15.79 m²）と Y2（y=4,800）を撤去。",
    "P2": "P1 と同じ 2 段の東列（矩形外形）。南段 1F ジム（L 形）＋蓄電室、2F シアター（横長、機材収納 400 を X3 側）＋前室＋未割当。北段は廊下（東）・階段・主寝室／居室C。",
    "P3": "2 段の東列。2F のシアターを縦長（4,100×5,500）にし、X3 側の帯 1,300 に機材収納と前室を並べた（居室A との緩衝）。",
    "P4": "東列の南北を反転。南段 = 階段（入口は北の廊下（東）から）＋主寝室／居室C（南面）、北段 = ジム（L 形）＋蓄電室／2F シアター＋前室。東西方向の RC 線が列ごとにずれる（W・C 列と C・E 列）。",
}
WEST = {
    "P1": "西列は LD と K を 1 つの RC 区画（LDK）にまとめ、Y2 の RC 壁を撤去。K ゾーン（北側 3,850 の帯）で島 2,400＋通路 1,100×2 を確保し、LDK 物理面積 36.12 m²（v5.2 は LD 21.16＋K 17.71＝38.87）。北に水回り（浴室・洗面・ランドリー）。2F は図書室・機械室（K ゾーンの直上）・居室B。",
    "P2": "P1 と同じ LDK 一体の西列。LDK 35.88 m²（共有の下限 35.87 にほぼ一致）、K ゾーン 19.25 m²。",
    "P3": "P1 と同じ LDK 一体の西列。LDK 35.89 m²。",
    "P4": "P1 と同じ LDK 一体の西列。LDK 35.89 m²。",
}
ROOM_LABEL = {"theater": "シアター"}


# ================================================================== 計算
def build(spec):
    p = F.FAMILIES[spec["fam"]](*spec["args"], **spec["kw"])
    R, m = M.check(p)
    c = M.cost(p)
    return p, R, m, c


def surplus_split(m):
    area = m["surplus"]["計"][0]
    unit = int(area // 25)
    return unit, area - 25 * unit


def metrics(p, m, c):
    se = m["seismic"]
    ecc = [se[(f, a)]["ecc"] for f in ("1F", "2F") for a in ("X", "Y")]
    wl = [se[(f, a)]["wall_rate"] for f in ("1F", "2F") for a in ("X", "Y")]
    su = surplus_split(m)
    return dict(
        bbox=(int(m["X"]), int(m["Y"])), floor=m["floor"], foot=m["foot"], env=m["env"]["area"], ua=m["env"]["UA_tb"],
        win=m["env"]["win"], ecc=ecc, wall=wl, sur1=m["surplus"]["1F"][0], sur2=m["surplus"]["2F"][0], sur_units=su[0], sur_rem=su[1],
        circ=m["circ"], circ_ratio=m["circ_ratio"], walk=m["walk2F"] / 1000.0, landing=m.get("landing"), tog=m.get("theater_over_gym", 0.0),
        ldk=m.get("ldk", 0.0), k_zone=m.get("k_zone", 0.0), ld_excl=m.get("ld_excl", 0.0), o_used=m.get("o_used", 0.0),
        XW=c["A-W"]["X"], XS=c["A-S"]["X"], siteW=c["A-W"]["site"], siteS=c["A-S"]["site"], buildW=c["A-W"]["build"],
        landW=c["A-W"]["land"], total30=c["A-W"]["total30"], notch=m.get("notch_1F", 0.0))


def baseline():
    p0 = F.gen_F0()
    R0, m0 = M.check(p0)
    c0 = M.cost(p0)
    return p0, m0, c0


# ================================================================== 作図
def _font():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    ipa = "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"
    if os.path.exists(ipa):
        fm.fontManager.addfont(ipa)
        plt.rcParams["font.family"] = "IPAGothic"
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def _band(poly, t=100):
    """壁芯多角形の外周 RC 帯（壁芯 ±t）。"""
    return poly.buffer(t, join_style=2).difference(poly.buffer(-t, join_style=2))


def _fill_geom(ax, geom, color):
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    geoms = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    for g in geoms:
        if g.is_empty:
            continue
        verts, codes = [], []
        for ring in [g.exterior] + list(g.interiors):
            cs = list(ring.coords)
            verts += cs
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(cs) - 2) + [MPath.CLOSEPOLY]
        ax.add_patch(PathPatch(MPath(verts, codes), fc=color, ec="none", zorder=3))


def _dim_h(ax, xs, y, off, label_fmt="{:,}", fs=7):
    """水平の寸法鎖。xs は昇順の位置。y は寸法線の y 位置。"""
    for a, b in zip(xs[:-1], xs[1:]):
        ax.annotate("", xy=(a, y), xytext=(b, y), arrowprops=dict(arrowstyle="<->", lw=.6, color="#333", shrinkA=0, shrinkB=0), zorder=6)
        ax.text((a + b) / 2, y - off * 0.15, label_fmt.format(int(b - a)), ha="center", va="top", fontsize=fs, zorder=6)
    for x in xs:
        ax.plot([x, x], [y - off * .1, y + off * .5], color="#333", lw=.5, zorder=6)


def _dim_v(ax, ys, x, off, label_fmt="{:,}", fs=7, side=1):
    for a, b in zip(ys[:-1], ys[1:]):
        ax.annotate("", xy=(x, a), xytext=(x, b), arrowprops=dict(arrowstyle="<->", lw=.6, color="#333", shrinkA=0, shrinkB=0), zorder=6)
        ax.text(x + side * off * .15, (a + b) / 2, label_fmt.format(int(b - a)), ha="right" if side < 0 else "left", va="center",
                rotation=90, fontsize=fs, zorder=6)
    for y in ys:
        ax.plot([x - off * .5, x + off * .1], [y, y], color="#333", lw=.5, zorder=6)


def draw(plt, spec, p, m, c, floor, path):
    from matplotlib.patches import Rectangle, Circle, FancyArrow
    X, Y = m["X"], m["Y"]
    fig, ax = plt.subplots(figsize=(10.5, 10.5))
    ax.set_aspect("equal")
    # 外周 RC 帯
    _fill_geom(ax, _band(p.poly(floor)), "#111")
    # 内部 RC 帯（線）
    for (axis, cc, a0, b0, fls) in p.lines:
        if floor in fls:
            r = M.wall_rect(axis, cc, a0, b0)
            ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], fc="#111", ec="none", zorder=3))
    # 室
    for r in p.rooms:
        if r["floor"] != floor:
            continue
        for q in r["rects"]:
            ax.add_patch(Rectangle((q[0], q[1]), q[2] - q[0], q[3] - q[1], fc=COL.get(r["role"], "#fff"), ec="#555", lw=.5, zorder=2))
        q = max(r["rects"], key=lambda q: (q[2] - q[0]) * (q[3] - q[1]))
        w, h = q[2] - q[0], q[3] - q[1]
        ar = p.area(r)
        nm = r["name"].replace("（2F）", "")
        if w < 2300 and "（" in nm and not nm.startswith("未割当"):
            nm = nm.split("（")[0]
        cy = (q[1] + q[3]) / 2 if r["role"] != "ldk" else q[1] + 0.3 * h
        small = min(w, h) < 1300 or w < 1700
        fs = 4.8 if small else (6.5 if min(w, h) < 2500 else 7.5)
        if small and h > w * 1.6:
            ax.text((q[0] + q[2]) / 2, (q[1] + q[3]) / 2, f"{nm} {ar:.2f}㎡", ha="center", va="center", fontsize=4.5, rotation=90, zorder=5)
        else:
            ax.text((q[0] + q[2]) / 2, cy, f"{nm}\n{ar:.2f}㎡ ({ar / TAT:.1f}畳)" if not small else f"{nm}\n{ar:.2f}㎡",
                    ha="center", va="center", fontsize=fs, zorder=5, linespacing=1.15)
    # 開口（RC 壁）
    for w in p.walls:
        if w["floor"] != floor:
            continue
        for o in w["openings"]:
            col = "#1f6fd6" if o[4] == "window" else "#d62020"
            if w["axis"] == "x":
                ax.add_patch(Rectangle((o[0], w["c"] - 100), o[1] - o[0], 200, fc=col, ec="none", zorder=4))
            else:
                ax.add_patch(Rectangle((w["c"] - 100, o[0]), 200, o[1] - o[0], fc=col, ec="none", zorder=4))
    # LGS 扉
    for (f, A, B, axis, pos, u0, u1, lab) in p.lgs_doors:
        if f != floor:
            continue
        if axis == "x":
            ax.plot([u0, u1], [pos, pos], color="#d62020", lw=2.2, zorder=4)
        else:
            ax.plot([pos, pos], [u0, u1], color="#d62020", lw=2.2, zorder=4)
    # K ゾーン（共有）
    if floor == "1F" and getattr(p, "kzone", None):
        k = p.kzone
        ax.add_patch(Rectangle((k[0], k[1]), k[2] - k[0], k[3] - k[1], fc="none", ec="#c05000", lw=1.3, ls="--", zorder=5))
        ax.text(k[0] + 80, k[3] - 80, f"Kゾーン {(k[2] - k[0]) / 1000:.1f}×{(k[3] - k[1]) / 1000:.2f}m\n（LDK 一体・L/D/K 相互共有 15%）",
                fontsize=5.8, color="#c05000", va="top", ha="left", zorder=7)
    # 欠き込みの注記
    if spec["id"] == "P1":
        ax.text(6850, 450, "欠き込み 3,700×900\n（玄関ポーチを内側に）", ha="center", va="center", fontsize=6, color="#555", zorder=7)
    # 寸法・通り芯
    xs = sorted(set(p.grid["X"]))
    ys = sorted(set([0, int(Y)] + [int(l[1]) for l in p.lines if l[0] == "x"]))
    off = 600
    _dim_h(ax, xs, -1100, off)
    _dim_h(ax, [0, int(X)], -1900, off)
    _dim_v(ax, ys, -1100, off, side=-1)
    _dim_v(ax, [0, int(Y)], -1900, off, side=-1)
    for i, x in enumerate(xs):
        ax.add_patch(Circle((x, Y + 900), 280, fc="#fff", ec="#333", lw=.7, zorder=6))
        ax.text(x, Y + 900, f"X{i + 1}", ha="center", va="center", fontsize=6, zorder=7)
        ax.plot([x, x], [Y + 150, Y + 620], color="#999", lw=.5, ls="-.", zorder=1)
    for i, y in enumerate(ys):
        ax.add_patch(Circle((X + 900, y), 280, fc="#fff", ec="#333", lw=.7, zorder=6))
        ax.text(X + 900, y, f"Y{i + 1}", ha="center", va="center", fontsize=6, zorder=7)
    # 方位
    nx, ny = X + 1500, Y - 800
    ax.add_patch(FancyArrow(nx, ny - 700, 0, 1300, width=120, head_width=420, head_length=420, fc="#222", ec="#222", zorder=7))
    ax.text(nx, ny + 1000, "N", ha="center", va="bottom", fontsize=10, zorder=7)
    # 凡例
    ax.add_patch(Rectangle((0, -2900), 280, 200, fc="#111")); ax.text(380, -2800, "RC t200", fontsize=6, va="center")
    ax.add_patch(Rectangle((2000, -2900), 280, 200, fc="#1f6fd6")); ax.text(2380, -2800, "窓", fontsize=6, va="center")
    ax.add_patch(Rectangle((3200, -2900), 280, 200, fc="#d62020")); ax.text(3580, -2800, "扉・開口", fontsize=6, va="center")
    ax.plot([5000, 5400], [-2800, -2800], color="#c05000", ls="--", lw=1.3); ax.text(5500, -2800, "K ゾーン", fontsize=6, va="center")
    ax.set_xlim(-2700, X + 2400)
    ax.set_ylim(-3200, Y + 1500)
    ax.axis("off")
    mt = metrics(p, m, c)
    ax.set_title(f"{spec['id']}（{spec['fam']}）{spec['name']}  {floor} 略平面図  壁芯外形 {int(X):,}×{int(Y):,}mm  延床 {m['floor']:.2f}㎡  "
                 f"(原点 X1/Y1 壁芯・単位 mm)", fontsize=9)
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ================================================================== md
def search_section():
    f = HERE / "search53_out.txt"
    if not f.exists():
        return ["（search53_out.txt がありません。`python3 study/v53.py --search` で作成）"]
    txt = f.read_text(encoding="utf-8")
    L = []
    mt = re.search(r"^合計: (.+)$", txt, re.M)
    rg = re.search(r"^範囲: (.+)$", txt, re.M)
    if rg:
        L.append(f"- 範囲: {rg.group(1)}")
    if mt:
        L.append(f"- {mt.group(0)}")
    L += ["", "| 族 | 総当たり | 軸 ±10% の外 | 組み立て不可 | 組み立て可 | 要件不適合 | 成立 | 形の最小延床 m² |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    reasons = []
    for blk in re.split(r"^## ", txt, flags=re.M)[1:]:
        fam = blk.split()[0]
        if fam.startswith("全族") or fam.startswith("族ごと"):
            continue

        def g(k):
            mm = re.search(rf"^\s*{re.escape(k)}: (\d+)", blk, re.M)
            return int(mm.group(1)) if mm else 0
        mn = re.search(r"最小）: ([\d.]+)m²", blk)
        L.append(f"| {fam} | {g('総当たり'):,} | {g('外形 ±10% の外（軸）'):,} | {g('組み立て不可'):,} | {g('組み立て可'):,} | "
                 f"{g('要件不適合'):,} | {g('成立'):,} | {mn.group(1) if mn else '-'} |")
        r1 = re.search(r"組み立て不可の主な理由: (.+)", blk)
        r2 = re.search(r"要件不適合の主な理由（重複あり）: (.*)", blk)
        reasons.append((fam, r1.group(1) if r1 else "", r2.group(1) if r2 else ""))
    L += ["", "落ちた理由（件数の多いもの。`#` は数値の正規化）:", ""]
    for fam, a1, a2 in reasons:
        L.append(f"- {fam} 組み立て不可: {a1}")
        if a2:
            L.append(f"- {fam} 要件不適合: {a2}")
    top = re.search(r"## 全族の上位 15.*?\n(.*?)\n\n", txt, re.S)
    if top:
        L += ["", "全族の上位 15（順位キー: A-W の X → 延床 → 外皮 → UA → 偏心率 → 余剰）:", "", "```"] + top.group(1).splitlines() + ["```"]
    return L


def md(res, base):
    p0, m0, c0 = base
    b = dict(floor=m0["floor"], foot=m0["foot"], env=m0["env"]["area"], ua=m0["env"]["UA_tb"], XW=c0["A-W"]["X"], XS=c0["A-S"]["X"],
             siteW=c0["A-W"]["site"], siteS=c0["A-S"]["site"], buildW=c0["A-W"]["build"], landW=c0["A-W"]["land"], total30=c0["A-W"]["total30"],
             ecc=[m0["seismic"][(f, a)]["ecc"] for f in ("1F", "2F") for a in ("X", "Y")],
             wall=[m0["seismic"][(f, a)]["wall_rate"] for f in ("1F", "2F") for a in ("X", "Y")],
             circ=m0["circ"], circ_ratio=m0["circ_ratio"], walk=m0["walk2F"] / 1000, win=m0["env"]["win"],
             su=surplus_split(m0), sur2=m0["surplus"]["計"][0])
    ids = [r["spec"]["id"] for r in res]
    mt = {r["spec"]["id"]: r["mt"] for r in res}
    S = {r["spec"]["id"]: r["spec"] for r in res}
    L = []
    w = L.append
    w("# v5.3 外形スタディ（4 案 P1〜P4）")
    w("")
    w("> このファイルは `python3 study/v53.py` が生成する（手で編集しない）。本番の間取りは v5.2（`src/layout_v52.py`）のまま。")
    w("")
    w("依頼: 「外形を変更量10%以内で再構成し、最も効率化された形を4パターンまで厳選してください。とくに今回ボトルネックとなった2階シアターの東列とキッチン通路とリビング・ダイニングによる西列の形状を変更すること、リビング、ダイニング、キッチンの面積は相互に15%程度まで共有できることを前提とし、柔軟な空間設計に対応させます」")
    w("")
    w("## 1. 解釈")
    w("")
    w("- **変更量 10%**: 各軸の壁芯寸法が v5.2（14,100×13,650）の ±10% 以内（東西 12,690〜15,510、南北 12,285〜15,015 mm）かつ延床が v5.2（384.93 m²）の ±10% 以内（346.44〜423.42 m²）。欠き込み・セットバックは外接矩形の面積の 10% 以下。")
    w("- **LDK の相互共有 15%**: 各室について「他の室と共有する面積の合計 ≦ その室の機能面積の 15%」。機能面積は L 13.52・D 7.56（v5.2 の LD 21.08 を比で分けた値）・K 17.70 m²。線形計画の最適解で共有の合計は 2.909 m²、**物理面積の下限は LDK = 35.87 m²**（v5.2 の独立した下限は LD 21.16＋K 17.71＝38.87）。LDK は 1 つの RC 区画とし、西列の Y2 RC 壁を撤去する。K ゾーン（北側 3,850 の帯）は 4,600×3,850 以上。35.87 ≦ LDK ≦ 36.68、共有の使用量 o_used ≦ 0.15·K = 2.655 m²。")
    lp = M.LDK
    w(f"  - 実測（LP）: shared = {lp['shared']:.4f}、phys_min = {lp['phys_min']:.4f}、専有の下限 L {lp['excl']['L']:.3f}／D {lp['excl']['D']:.3f}／K {lp['excl']['K']:.3f}、2 室モデルの下限 {lp['two_room_min']:.3f}")
    w("  - 「2 室の間ごとに小さい方の 15%」と読むと下限は 34.48 m² まで下がる。安全側（各室の合計 ≦ 15%）を採った。")
    w("- **効率の指標**: 第 1 キーは費用 X（中×中、敷地 A-W＝西延長）。同点は A-W の X → 延床 → 外皮 → UA → 偏心率 → 余剰。費用は `finance/land_option.totals('中','中', key)` の定数を延床・建築面積・外寸で差し替えて計算（v5.2 を入れて 34,699／34,837 万円と一致を確認）。")
    w("- **東列・西列**: シアターの縦横比と位置、東列の南北反転、欠き込み、LDK 一体化、西列の幅と奥行を検討した。")
    w("")
    w("## 2. 探索の件数")
    w("")
    L += search_section()
    w("")
    w("## 3. 4 案の比較（実測）")
    w("")
    w("費用は万円（2026 年の実質・税込）。偏心率・壁量は 1F-X／1F-Y／2F-X／2F-Y の順。余剰は 25 m² 単位＋端数。")
    w("")
    hdr = "| 指標 | v5.2 | " + " | ".join(f"{i}（{S[i]['fam']}）" for i in ids) + " |"
    w(hdr)
    w("|---|---:|" + "---:|" * len(ids))

    def row(label, bv, fn):
        w(f"| {label} | {bv} | " + " | ".join(fn(mt[i]) for i in ids) + " |")
    row("W/C/E（mm）", "4800/3700/5600", lambda x: "")
    # 上の空行を置き換え（W/C/E は案から）
    L[-1] = "| W/C/E（mm） | 4800/3700/5600 | " + " | ".join("{}/{}/{}".format(*S[i]["args"][:3]) for i in ids) + " |"
    row("壁芯 X×Y（mm）", "14,100×13,650", lambda x: f"{x['bbox'][0]:,}×{x['bbox'][1]:,}")
    row("欠き込み", "—", lambda x: f"{100 * x['notch']:.1f}%（外接矩形比）" if x["notch"] > 1e-9 else "—")
    row("**延床 m²**（v5.2 比）", f"{b['floor']:.2f}", lambda x: f"{x['floor']:.2f}（{100 * (x['floor'] / b['floor'] - 1):+.1f}%）")
    row("建築面積 m²", f"{b['foot']:.2f}", lambda x: f"{x['foot']:.2f}")
    row("外皮 m²", f"{b['env']:.1f}", lambda x: f"{x['env']:.1f}")
    row("UA_tb（<0.26）", f"{b['ua']:.4f}", lambda x: f"{x['ua']:.4f}")
    row("窓面積 m²", f"{b['win']:.2f}", lambda x: f"{x['win']:.2f}")
    row("偏心率（≦0.13）", "/".join(f"{v:.3f}" for v in b["ecc"]), lambda x: "/".join(f"{v:.3f}" for v in x["ecc"]))
    row("壁量（≧12）", "/".join(f"{v:.2f}" for v in b["wall"]), lambda x: "/".join(f"{v:.2f}" for v in x["wall"]))
    row("**余剰 m²**（1F＋2F）", f"{b['sur2']:.2f}", lambda x: f"{x['sur1'] + x['sur2']:.2f}")
    row("余剰（25 m² 単位＋端数）", f"{b['su'][0]}＋{b['su'][1]:.2f}", lambda x: f"{x['sur_units']}＋{x['sur_rem']:.2f}")
    row("廊下等 m²（廊下率）", f"{b['circ']:.2f}（{100 * b['circ_ratio']:.1f}%）", lambda x: f"{x['circ']:.2f}（{100 * x['circ_ratio']:.1f}%）")
    row("2F 最遠歩行 m", f"{b['walk']:.1f}", lambda x: f"{x['walk']:.1f}")
    row("階段の踊り場 mm", "1,250", lambda x: f"{x['landing']:,}" if x["landing"] else "-")
    row("シアター∩ジム m²", "22.54", lambda x: f"{x['tog']:.2f}")
    row("LDK m²（K ゾーン／LD 専有／o_used）", "21.16＋17.71", lambda x: f"{x['ldk']:.2f}（{x['k_zone']:.2f}／{x['ld_excl']:.2f}／{x['o_used']:.3f}）")
    row("敷地 A-W／A-S m²", f"{b['siteW']:.2f}／{b['siteS']:.2f}", lambda x: f"{x['siteW']:.2f}／{x['siteS']:.2f}")
    row("建物／土地（A-W）", f"{b['buildW']:,}／{b['landW']:,}", lambda x: f"{x['buildW']:,}／{x['landW']:,}")
    row("**X A-W（v5.2 比）**", f"{b['XW']:,}", lambda x: f"{x['XW']:,}（{x['XW'] - b['XW']:+,}）")
    row("**X A-S（v5.2 比）**", f"{b['XS']:,}", lambda x: f"{x['XS']:,}（{x['XS'] - b['XS']:+,}）")
    row("30 年総額 A-W", f"{b['total30']:,.0f}", lambda x: f"{x['total30']:,.0f}")
    w("")
    w("余剰はすべて 2F にあり、複数の区画に分かれている（1 室で 25 m² のまとまりにはならない）。数え方は v5.2 と同じ（未割当の合計を 25 m² で割る）。")
    w("")
    w("## 4. 東列・西列の変わり方（v5.2 との差）")
    w("")
    w("- v5.2 の東列は 3 段（Y 線 4,800・8,850）。中段（1F 蓄電室＋未割当 8.51、2F 前室＋未割当 15.79）が余りの区画だった。西列は LD 21.16（南）、Y2 の RC 壁、K 17.71（中段）、水回り（北）。")
    w("- 4 案とも東列は 2 段、西列は LDK 一体（Y2 撤去）にした。LDK の相互共有の効果は、P2 から共有を外した参考族 F1n（最良 363.09 m²・33,191 万円）との差で、延床 −11.31 m²・費用 −704 万円（spec の参考値。`study/v53/search53.py` の F1n で再現できる）。")
    w("")
    w("| 案 | 東列 | 西列 |")
    w("|---|---|---|")
    for i in ids:
        w(f"| {i} | {EAST[i]} | {WEST[i]} |")
    w("")
    w("## 5. 案ごとの詳細")
    for r in res:
        sp, p, m, c, mm = r["spec"], r["p"], r["m"], r["c"], r["mt"]
        w("")
        w(f"### {sp['id']} = {sp['fam']}（{sp['name']}）")
        w("")
        w(f"- 壁芯外形: {mm['bbox'][0]:,}×{mm['bbox'][1]:,} mm、グリッド X = {p.grid['X']}、パラメータ {p.params}")
        for f in ("1F",):
            if sp["id"] == "P1":
                w(f"- 外形（1F・2F 共通、壁芯）: {p.outline['1F']}")
        w("- RC 線: " + "、".join(f"{'V x' if l[0] == 'y' else 'H y'}={int(l[1]):,} [{int(l[2]):,}–{int(l[3]):,}]" for l in p.lines))
        if p.notes:
            w("- 備考: " + "／".join(p.notes))
        w(f"- 延床 {mm['floor']:.2f} m²・X A-W {mm['XW']:,}／A-S {mm['XS']:,} 万円・v5.2 比 {mm['XW'] - b['XW']:+,}／{mm['XS'] - b['XS']:+,}")
        w(f"- 図: ![{sp['id']} 1F](v53_{sp['id']}_1F.png) ![{sp['id']} 2F](v53_{sp['id']}_2F.png)（[1F](v53_{sp['id']}_1F.png)・[2F](v53_{sp['id']}_2F.png)）")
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
    w("## 6. 推奨順")
    w("")
    why = {
        "P2": "費用は 2 位で 1 位との差は約 0.3%（モデルの誤差の範囲）。外皮・敷地・2F 歩行距離が最良で、矩形のため入隅がなく施工が単純。偏心率は最大 0.070 で v5.2 と同等。",
        "P1": "費用最小・延床最小。玄関ポーチを外形の内側に取り込める。入隅 4 か所の増加、外皮 +10.6 m²、1F-X の偏心率 0.091（≦0.13）が短所。",
        "P3": "シアターを縦長（スクリーン軸が長い）にしたい場合。延床は P2 より約 5 m² 多く、余剰が 25 m² の 1 単位に届かない。",
        "P4": "主寝室・居室C の南面化と構造バランス（偏心率の最大が最小）を優先する場合。延床が最大で、費用の削減は v5.2 比 −1,299 万円にとどまる。",
    }
    for n, i in enumerate(REC, 1):
        w(f"{n}. **{i}**: {why[i]}")
    w("")
    w("## 7. 確認が要る項目")
    w("")
    for t in [
        "LEGAL の全項目は未確認。本番の `house_legal` は House（v5.2）が前提で、v5.3 の案には流せない。確かめたのは居室の採光窓、2F の避難用開閉窓、廊下 1,100、階段 1,200、RC 区画、蓄電室の特定防火設備だけ。斜線・採光の有効面積・換気・建蔽率・容積率の再計算は未確認。本番化では `layout_v53.py` を起こして LEGAL 165 行で不適合 0 を確認する。",
        "P2・P3 は南北 12,300 で、−10% の下限（12,285）まで 15 mm しかない。施工の誤差の扱いは本番化のときに決める。",
        "P1 の欠き込みで、西延長（A-W）の 2 m 帯の問題（ポーチ・南庇）が解消するかは敷地図で確認する。",
        "機械室（室外機・給湯の熱源）が LDK の K ゾーンの直上にくる。床の防振と遮音の仕様を確認する。",
        "2F の未割当は 2.4〜9.8 m² の区画に分かれる。用途（納戸・将来の書斎など）を決めておく。",
        "P3 の余剰は 25 m² の 1 単位に届かない。単位の数を評価に使うなら不利。",
        "費用は延床と外形の比例による差し替えで、型枠の入隅・欠き込み部の防水などは入っていない。P1 と P2 の差（約 100 万円）は誤差の範囲とみなす。",
        "1F の主寝室と階段の間の LGS ふかし（P1・P2 は 400、P3 は 2F の居室C 側に 250、P4 は 450）の使い方（遮音の層か収納か）。",
        "3D・CG・DXF の各出力は作っていない（スタディのため）。本番化のときに再生成する。",
        "共有 15% の解釈（各室の合計 ≦ 15%）と、変更量 10% の解釈（軸と延床の同時）は仕様担当の判断で、依頼者に未確認。",
    ]:
        w(f"- {t}")
    w("")
    return "\n".join(L) + "\n"


# ================================================================== main
def main(argv):
    if "--search" in argv:
        import search53
        search53.main()
    plt = _font()
    OUT.mkdir(parents=True, exist_ok=True)
    res = []
    for spec in PATTERNS:
        p, R, m, c = build(spec)
        if R or p.rej:
            raise SystemExit(f"{spec['id']} が判定に落ちた: {R} {p.rej}")
        res.append(dict(spec=spec, p=p, m=m, c=c, mt=metrics(p, m, c)))
        for f in ("1F", "2F"):
            draw(plt, spec, p, m, c, f, OUT / f"v53_{spec['id']}_{f}.png")
    base = baseline()
    (OUT / "v53_patterns.md").write_text(md(res, base), encoding="utf-8")
    for r in res:
        mt = r["mt"]
        print(f"{r['spec']['id']} {mt['bbox']} 延床 {mt['floor']:.2f} X {mt['XW']}/{mt['XS']} ecc {max(mt['ecc']):.3f} UA {mt['ua']:.4f} 余剰 {mt['sur_units']}+{mt['sur_rem']:.2f}")


if __name__ == "__main__":
    main(sys.argv[1:])
