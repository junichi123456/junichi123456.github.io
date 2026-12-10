#!/usr/bin/env python3
"""v5.4 の検討資料: v5.3 の 4 案（P1〜P4）を「蓄電室なし」で再計算する。本番は v5.5（src/layout_v55.py、室は v5.4 と同じ。蓄電池は 42kWh・ブリーフ 62 章）。

study/v53/families53.py の切替 BATTERY=False で蓄電室のない東列を生成し、次を出力する。
  docs/study/v54_nobattery.md                 比較表（同じスパン／族ごとの再最適）・探索の件数・評価（手で編集しない）
  docs/study/v54_P{1,2,3}_{1F,2F}.png         P1′・P2′・P3′ の略平面図（P4 は組み立て不可で図なし）

  python3 study/v54.py            # 再生成（冪等。時刻は書かない）。探索の件数は study/v54/ の保存結果を読む
  python3 study/v54.py --search   # 先に全探索（約 300 秒）を BATTERY=False で走らせて study/v54/ に保存してから再生成
費用は 2 列: X① 蓄電系統 v5.2 のまま（延床の効果だけ）、X② v5.4 既定 B（屋外 16kWh＋MC-9）。
作図・指標は study/v53.py の関数を使う。
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent / "v54"
V53 = ROOT / "study" / "v53"
sys.path.insert(0, str(V53))
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402

_spec = importlib.util.spec_from_file_location("study_v53_entry", ROOT / "study" / "v53.py")
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)

OUT = ROOT / "docs" / "study"
TAT = V.TAT
# (id, 族, 引数, kw, 名前)。同じスパン = v5.3 の P と同じ W/C/E/D。再最適 = 蓄電室なしの全探索の最良
SAME = [("P1", "F4", (5000, 3700, 5500, 12500), dict(notch=900), "P1 同スパン"),
        ("P2", "F1", (5200, 3700, 5400, 12300), {}, "P2 同スパン"),
        ("P3", "F3", (5100, 3700, 5700, 12300), {}, "P3 同スパン"),
        ("P4", "F2", (5100, 4000, 5300, 12700), {}, "P4 同スパン")]
BEST = [("P1′", "F4", (5100, 3800, 5500, 12300), dict(notch=900), "P1′ 再最適"),
        ("P2′", "F1", (5300, 3700, 5300, 12300), {}, "P2′ 再最適"),
        ("P3′", "F3", (5100, 3700, 5700, 12300), {}, "P3′（＝P3）")]
FIG = {"P1′": "P1", "P2′": "P2", "P3′": "P3"}   # 図のファイル名
COLS = ["P1", "P1′", "P2", "P2′", "P3′", "P4"]


def evaluate(lab, fam, args, kw, battery=False):
    """生成 → 判定 → 指標。組み立て不可は dict(id, rej)。"""
    prev, F.BATTERY = F.BATTERY, battery
    try:
        p = F.FAMILIES[fam](*args, **kw)
        if p.rej:
            return dict(id=lab, fam=fam, args=args, kw=kw, rej=list(p.rej))
        R, m = M.check(p)
        c1 = M.cost(p, system="v52")
        c2 = M.cost(p, system="B")
    finally:
        F.BATTERY = prev
    mt = V.metrics(p, m, c2)
    mt["X1"] = (c1["A-W"]["X"], c1["A-S"]["X"])
    mt["R"] = R
    gym = [r for r in p.rooms if r["role"] == "gym" and r["floor"] == "1F"][0]
    mt["gym"] = (p.area(gym), tuple(gym["rects"][0]))
    free = [(r["name"], p.area(r)) for r in p.rooms if r["floor"] == "1F" and (r["name"].startswith("未割当") or r["name"].startswith("収納（ジム") or "蓄電室" in r["name"])]
    mt["free"] = free
    return dict(id=lab, fam=fam, args=args, kw=kw, p=p, m=m, c=c2, mt=mt)


def run_all():
    rows = {}
    for lab, fam, args, kw, _ in SAME + BEST:
        rows[lab] = evaluate(lab, fam, args, kw)
    # P4 は蓄電室なしでは組み立て不可。参考: 蓄電室を収納（ジム北東 4.30 m²）と読み替える v5.3 の形（BATTERY=True）
    rows["P4ref"] = evaluate("P4ref", "F2", (5100, 4000, 5300, 12700), {}, battery=True)
    prev, F.BATTERY = F.BATTERY, True
    try:
        p0 = F.gen_F0()
    finally:
        F.BATTERY = prev
    R0, m0 = M.check(p0)
    c01, c02 = M.cost(p0, system="v52"), M.cost(p0, system="B")
    base = V.metrics(p0, m0, c02)
    base["X1"] = (c01["A-W"]["X"], c01["A-S"]["X"])
    # 「v5.4 本番」の列は v5.6 本番の実測で上書き（F0 は v5.2 の形＝蓄電室あり）。v6.1 で本番は W1 になったため docs/history/layout_v56.json から読む
    import json
    hist = json.load(open(ROOT / "docs" / "history" / "layout_v56.json", encoding="utf-8"))
    se = hist["seismic"]
    base["ecc"] = [se[f"{f}|{a}"]["ecc"] for f in ("1F", "2F") for a in ("X方向", "Y方向")]
    base["ua"] = hist["ua_tb"]
    sp = hist["surplus"]
    base.update(sur1=sp["1F"]["area"], sur2=sp["2F"]["area"], sur_units=sp["計"]["units"], sur_rem=sp["計"]["rem"])
    return rows, base


def search_section():
    f = HERE / "search54nb_out.txt"
    if not f.exists():
        return ["（study/v54/search54nb_out.txt がありません。`python3 study/v54.py --search` で作成）"]

    class _H:
        def __truediv__(self, _):
            return f
    keep = V.HERE
    V.HERE = _H()
    try:
        return V.search_section()
    finally:
        V.HERE = keep


def _ecc(x):
    return "/".join(f"{v:.3f}" for v in x["ecc"])


def md(rows, base):
    b = base
    w = []
    a = w.append
    a("# v5.4 蓄電室なしの外形スタディ（v5.3 の 4 案を再計算）")
    a("")
    a("> このファイルは `python3 study/v54.py` が生成する（手で編集しない）。本番は v5.5（`src/layout_v55.py`、室は v5.4 と同じ。蓄電池は 42kWh・ブリーフ 62 章）。v5.3 の比較表（`v53_patterns.md`）は変えていない。")
    a("")
    a("## 1. 方法")
    a("")
    a("- `study/v53/families53.py` の切替 `BATTERY=False`: ジムは矩形（奥行 `gym_depth`）、余り（奥行 ≧600）は 未割当（1F 東）、300〜599 は 収納（ジム）、300 未満は LGS ふかし。蓄電室・特定防火設備の扉・外周の蓄電室用の寸法は作らない。")
    a("- 4 案を (a) v5.3 と同じスパン、(b) 蓄電室なしの全探索（v5.3 と同じ範囲）で族ごとに再最適したスパン（P1′・P2′・P3′）で再計算した。案の再選定はしていない。")
    a("- 費用（万円、中×中）は 2 列。**X①** は蓄電系統を v5.2 のまま（蓄電池費 3,000・光熱 10.0。延床の効果だけ）、**X②** は v5.4 既定 B（屋外蓄電池 16kWh＋排煙用予備電源 MC-9 で蓄電池費 410・光熱 14.7）。")
    a("- P4 の列は、蓄電室なしでは組み立て不可のため、蓄電室を「収納（ジム北東）」と読み替える v5.3 の形（`BATTERY=True`）の実測値。")
    a("")
    a("## 2. 結果（実測）")
    a("")
    a("偏心率は 1F-X／1F-Y／2F-X／2F-Y の順（≦0.13）。余剰は 25 m² 単位＋端数。")
    a("")
    cols = [(k, rows[k]) for k in COLS[:-1]] + [("P4", rows["P4ref"])]
    for k, r in cols:
        assert "mt" in r, k
    hdr = "| 指標 | v5.4 本番 | " + " | ".join(k for k, _ in cols) + " |"
    a(hdr)
    a("|---|---:|" + "---:|" * len(cols))

    def row(label, bv, fn):
        a(f"| {label} | {bv} | " + " | ".join(fn(r["mt"], r) for _, r in cols) + " |")
    row("W/C/E・D（mm）", "4800/3700/5600・13650", lambda x, r: "{}/{}/{}・{}".format(*r["args"]) + (f"（欠き込み {r['kw']['notch']}）" if r["kw"] else ""))
    row("壁芯 X×Y", f"{b['bbox'][0]:,}×{b['bbox'][1]:,}", lambda x, r: f"{x['bbox'][0]:,}×{x['bbox'][1]:,}")
    row("**延床 m²**", f"{b['floor']:.2f}", lambda x, r: f"{x['floor']:.2f}")
    row("建築面積 m²", f"{b['foot']:.2f}", lambda x, r: f"{x['foot']:.2f}")
    row("UA_tb（<0.26）", f"{b['ua']:.4f}", lambda x, r: f"{x['ua']:.4f}")
    row("偏心率", _ecc(b), lambda x, r: _ecc(x))
    row("ジム（1F）m²", "32.40", lambda x, r: f"{x['gym'][0]:.2f}（{','.join(str(v) for v in x['gym'][1])}）")
    row("空いた所（1F）", "未割当 13.23", lambda x, r: "、".join(f"{n} {a_:.2f}" for n, a_ in x["free"]) or "—")
    row("余剰 1F／2F／計", f"{b['sur1']:.2f}／{b['sur2']:.2f}／{b['sur1'] + b['sur2']:.2f}（{b['sur_units']}＋{b['sur_rem']:.2f}）",
        lambda x, r: f"{x['sur1']:.2f}／{x['sur2']:.2f}／{x['sur1'] + x['sur2']:.2f}（{x['sur_units']}＋{x['sur_rem']:.2f}）")
    row("X① A-W／A-S（蓄電系統 v5.2）", f"{b['X1'][0]:,}／{b['X1'][1]:,}", lambda x, r: f"{x['X1'][0]:,}／{x['X1'][1]:,}")
    row("**X② A-W／A-S（既定 B）**", f"**{b['XW']:,}／{b['XS']:,}**", lambda x, r: f"{x['XW']:,}／{x['XS']:,}")
    row("v5.4 本番比（X② A-W）", "—", lambda x, r: f"{x['XW'] - b['XW']:+,}")
    row("30 年総額 A-W（B）", f"{b['total30']:,.0f}", lambda x, r: f"{x['total30']:,.0f}")
    a("")
    a("「v5.4 本番」の列は外形 14.10×13.65 m のままの v5.2 の形に既定 B の費用系統を当てたもの（`docs/land_option_v50.md` と同じ値）。")
    a("")
    a("**P4（F2・東列の南北反転）は蓄電室なしで組み立て不可**（同じスパン）。")
    if "rej" in rows["P4"]:
        a(f"理由: {rows['P4']['rej'][0]}")
    a("東列の RC 線 yE が北へ寄り、中央列北の居室1 の区画が入らなくなる（生成器が yC2 を yE に連動させる制約）。P4 を残すなら蓄電室の位置を収納に読み替える（上表 P4 列）。")
    a("")
    a("## 3. 探索の件数（`BATTERY=False`、範囲は v5.3 と同じ）")
    a("")
    w += search_section()
    a("")
    a("## 4. 評価")
    a("")
    p1, p1b, p2, p2b, p3 = (rows[k]["mt"] for k in ("P1", "P1′", "P2", "P2′", "P3′"))
    a(f"1. 外形をさらに縮められるか: P1 だけ縮む（{p1['floor']:.2f} → {p1b['floor']:.2f} m²、{p1b['floor'] - p1['floor']:+.2f}、X② {p1b['XW'] - p1['XW']:+,} 万円）。P2・P3 は縮まない。東西の RC 線（Y3）の律速が、蓄電室込みのジムから LDK の奥行（共有 15% の下限 35.87 m²）に移るだけで、D は 12,300（−10% の下限 12,285 の 15 mm 上）に張り付く。")
    a(f"2. 順位: 費用順は P1(′) ＜ P2 ＜ P3 ＜ P4 のまま変わらない。推奨順（P2→P1→P3→P4）も変えない（P1′ と P2 の差は {p2['XW'] - p1b['XW']} 万円で誤差の範囲）。P4 は条件付き（蓄電室の位置を収納にする）。")
    a("3. 蓄電系統の変更（X① と X② の差）は 4 案に同じだけ効き、形の差よりはるかに大きい。")
    a(f"4. 延床の −10% 下限は 346.44 m²。P1′ の {p1b['floor']:.2f} m² は下限まで {p1b['floor'] - 346.44:.2f} m²。")
    a("")
    a("## 5. 略平面図")
    a("")
    for k in ("P1′", "P2′", "P3′"):
        n = FIG[k]
        a(f"- {k}: ![{k} 1F](v54_{n}_1F.png) ![{k} 2F](v54_{n}_2F.png)")
    a("")
    a("v5.5 の蓄電系統（42kWh＋交換積立）では各案の X は +462 万円（同額）、順位は変わらない（本資料の数値は v5.4 の検討として固定）。")
    a("")
    return "\n".join(w) + "\n"


def main(argv):
    if "--search" in argv:
        import search53
        F.BATTERY = False
        search53.OUT_DIR = str(HERE)
        search53.OUT_NAME, search53.ROWS_NAME, search53.PAT_NAME = "search54nb_out.txt", "search54nb_rows.csv", "patterns54nb.json"
        search53.main()
    plt = V._font()
    OUT.mkdir(parents=True, exist_ok=True)
    rows, base = run_all()
    for k, n in FIG.items():
        r = rows[k]
        if r["mt"]["R"]:
            raise SystemExit(f"{k} が判定に落ちた: {r['mt']['R']}")
        spec = dict(id=n, fam=r["fam"], args=r["args"], kw=r["kw"], name=k)
        for f in ("1F", "2F"):
            V.draw(plt, spec, r["p"], r["m"], r["c"], f, OUT / f"v54_{n}_{f}.png")
    (OUT / "v54_nobattery.md").write_text(md(rows, base), encoding="utf-8")
    for k in COLS:
        r = rows[k] if k != "P4" else rows["P4"]
        if "mt" not in r:
            print(k, "組み立て不可:", r["rej"][0])
            continue
        mt = r["mt"]
        print(f"{k} {mt['bbox']} 延床 {mt['floor']:.2f} X① {mt['X1']} X② {mt['XW']}/{mt['XS']} ecc {max(mt['ecc']):.3f} UA {mt['ua']:.4f} 余剰 {mt['sur_units']}+{mt['sur_rem']:.2f}")


if __name__ == "__main__":
    main(sys.argv[1:])
