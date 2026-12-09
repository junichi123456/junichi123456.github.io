#!/usr/bin/env python3
"""v5.3 外形スタディの探索（spec_v53study §2）。族 F1〜F4（＋参考 F1n）ごとに、壁芯スパン W・C・E（100 刻み）と
南北 D（50 刻み）を総当たりし、族の組み立て（families53）→ 全要件の判定（model53.check）→ 費用（land_option）を出す。

  python3 search53.py              # → search53_out.txt・search53_rows.csv・patterns53.json
"""
import collections
import csv
import itertools
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402

OUT_DIR = HERE
OUT_NAME = "search53_out.txt"
ROWS_NAME = "search53_rows.csv"
PAT_NAME = "patterns53.json"

RANGE = dict(W=range(4800, 6001, 100), C=range(3700, 4001, 100), E=range(4800, 6401, 100), D=range(12250, 15051, 50))
NOTCH = range(900, 1501, 100)
FLOOR_MIN = M.V52["floor"] * (1 - M.LIM["floor"])


def norm(reason):
    """理由を集計用に丸める（数値を消す）。"""
    r = re.sub(r"-?\d[\d,\.]*", "#", reason)
    return re.sub(r"\(.*?\)|（.*?）", "", r).strip()


def run_family(fam, out, rows, keep):
    gen = F.FAMILIES[fam]
    stat = collections.Counter()
    gen_rej, chk_rej = collections.Counter(), collections.Counter()
    best_free = None
    grid = itertools.product(RANGE["W"], RANGE["C"], RANGE["E"], RANGE["D"], NOTCH if fam == "F4" else [None])
    for W, C, E, D, n in grid:
        stat["総当たり"] += 1
        X = W + C + E
        if abs(X / M.V52["X"] - 1) > M.LIM["axis"] or abs(D / M.V52["Y"] - 1) > M.LIM["axis"]:
            stat["外形 ±10% の外（軸）"] += 1
            continue
        p = gen(W, C, E, D, n) if n else gen(W, C, E, D)
        if p.rej:
            stat["組み立て不可"] += 1
            gen_rej[norm(p.rej[0])] += 1
            continue
        stat["組み立て可"] += 1
        keep_lim = M.LIM["floor"]
        M.LIM["floor"] = 1.0                      # まず延床の ±10% を外して判定（形の下限を記録するため）
        R, m = M.check(p)
        M.LIM["floor"] = keep_lim
        if R:
            stat["要件不適合"] += 1
            for r in set(norm(x) for x in R):
                chk_rej[r] += 1
            continue
        stat["要件適合（延床制約なし）"] += 1
        if best_free is None or m["floor"] < best_free[0]:
            best_free = (m["floor"], (W, C, E, D, n))
        if m["floor"] < FLOOR_MIN - 1e-9:
            stat["延床 −10% 未満（変更量の外）"] += 1
            continue
        stat["成立"] += 1
        c = M.cost(p)
        se = m["seismic"]
        row = dict(fam=fam, W=W, C=C, E=E, D=D, notch=n or 0, X=X, floor=round(m["floor"], 2), foot=round(m["foot"], 2),
                   env=round(m["env"]["area"], 1), ua=round(m["env"]["UA_tb"], 4), ecc=round(max(v["ecc"] for v in se.values()), 3),
                   wall=round(min(v["wall_rate"] for v in se.values()), 2), sur1=round(m["surplus"]["1F"][0], 2),
                   sur2=round(m["surplus"]["2F"][0], 2), sur=round(m["surplus"]["計"][0], 2), circ=round(100 * m["circ_ratio"], 1),
                   walk=round(m["walk2F"] / 1000, 1), ldk=round(m["ldk"], 2), XW=c["A-W"]["X"], XS=c["A-S"]["X"],
                   siteW=round(c["A-W"]["site"], 2), siteS=round(c["A-S"]["site"], 2), work=c["A-W"]["work"])
        rows.append(row)
        keep.append((row, p))
    out.append(f"\n## {fam}  {F.FAMILIES[fam].__doc__.strip().splitlines()[0] if F.FAMILIES[fam].__doc__ else ''}")
    for k in ("総当たり", "外形 ±10% の外（軸）", "組み立て不可", "組み立て可", "要件不適合", "要件適合（延床制約なし）", "延床 −10% 未満（変更量の外）", "成立"):
        out.append(f"  {k}: {stat[k]}")
    if best_free:
        out.append(f"  形の下限（延床 ±10% を外したときの最小）: {best_free[0]:.2f}m²  W,C,E,D,notch={best_free[1]}")
    out.append("  組み立て不可の主な理由: " + "；".join(f"{k} {v}" for k, v in gen_rej.most_common(6)))
    out.append("  要件不適合の主な理由（重複あり）: " + "；".join(f"{k} {v}" for k, v in chk_rej.most_common(8)))
    return stat


def key(r):
    """効率の順位: ①A-W の X（土地＋建物、中×中）②延床 ③外皮面積 ④UA ⑤偏心率の最大 ⑥余剰（小さいほど詰まっている）。"""
    return (r["XW"], r["floor"], r["env"], r["ua"], r["ecc"], r["sur"])


def dump(p, m, c):
    """実装担当に渡すパターンの全データ（室・RC 線・開口・窓・指標）。"""
    rooms = [dict(name=r["name"], floor=r["floor"], rects=r["rects"], role=r["role"], hab=r["hab"], area=round(p.area(r), 3)) for r in p.rooms]
    walls = [dict(floor=w["floor"], axis=w["axis"], c=w["c"], a=w["a"], b=w["b"], side=w["side"], ext=w["ext"],
                  openings=[dict(u0=o[0], u1=o[1], h=o[2], z0=o[3], kind=o[4], label=o[5]) for o in w["openings"]]) for w in p.walls]
    se = {f"{k[0]}-{k[1]}": {kk: round(vv, 4) for kk, vv in v.items()} for k, v in m["seismic"].items()}
    return dict(family=p.family, params=p.params, outline=p.outline, lines=p.lines, rooms=rooms, walls=walls,
                lgs_doors=p.lgs_doors, kzone=getattr(p, "kzone", None), notes=p.notes, grid=getattr(p, "grid", None),
                stair_entry=getattr(p, "stair_entry", None), battery_outer=getattr(p, "battery_outer", None),
                metrics=dict(X=m["X"], Y=m["Y"], floor=round(m["floor"], 2), foot=round(m["foot"], 2), env=round(m["env"]["area"], 1),
                             perim=m["env"]["perim"], UA_tb=round(m["env"]["UA_tb"], 4), win=round(m["env"]["win"], 2), seismic=se,
                             surplus={k: [round(v[0], 2), v[1], round(v[2], 2)] for k, v in m["surplus"].items()},
                             circ=round(m["circ"], 2), circ_ratio=round(m["circ_ratio"], 4), walk2F=m["walk2F"], ldk=round(m.get("ldk", 0), 2),
                             k_zone=round(m.get("k_zone", 0), 2), ld_excl=round(m.get("ld_excl", 0), 2), o_used=round(m.get("o_used", 0), 3),
                             landing=m.get("landing"), theater_over_gym=round(m.get("theater_over_gym", 0), 2),
                             notch=m.get("notch_1F")), cost=c)


def main():
    t0 = time.time()
    out, rows, keep = ["# v5.3 外形スタディ 探索結果（search53.py）",
                       f"範囲: W {RANGE['W'].start}〜{RANGE['W'].stop - 1}・C {RANGE['C'].start}〜{RANGE['C'].stop - 1}・E {RANGE['E'].start}〜{RANGE['E'].stop - 1}（100 刻み）、"
                       f"D {RANGE['D'].start}〜{RANGE['D'].stop - 1}（50 刻み）、F4 の欠き込み {NOTCH.start}〜{NOTCH.stop - 1}（100 刻み）",
                       f"変更量: 東西 {M.V52['X'] * 0.9:.0f}〜{M.V52['X'] * 1.1:.0f}・南北 {M.V52['Y'] * 0.9:.0f}〜{M.V52['Y'] * 1.1:.0f}・延床 {FLOOR_MIN:.2f}〜{M.V52['floor'] * 1.1:.2f}・欠き込み ≦10%"], [], []
    tot = collections.Counter()
    for fam in ("F1", "F2", "F3", "F4", "F1n"):
        tot.update(run_family(fam, out, rows, keep))
    out.insert(3, f"\n合計: 総当たり {tot['総当たり']} 通り → 組み立て可 {tot['組み立て可']} → 要件適合 {tot['要件適合（延床制約なし）']} → 成立（延床 −10% 以内）{tot['成立']}")
    rows.sort(key=key)
    with open(os.path.join(OUT_DIR, ROWS_NAME), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    out.append("\n## 全族の上位 15（順位キー: A-W の X → 延床 → 外皮 → UA → 偏心率 → 余剰）")
    hdr = "fam W C E D notch | X×D | 延床 建築面積 | 外皮 UA | 偏心 壁量 | 余剰1F/2F | 廊下率 歩行 | LDK | X(A-W/A-S) 敷地W"
    out.append(hdr)
    for r in rows[:15]:
        out.append(f"{r['fam']} {r['W']} {r['C']} {r['E']} {r['D']} {r['notch']} | {r['X']}×{r['D']} | {r['floor']} {r['foot']} | {r['env']} {r['ua']} | "
                   f"{r['ecc']} {r['wall']} | {r['sur1']}/{r['sur2']} | {r['circ']}% {r['walk']} | {r['ldk']} | {r['XW']}/{r['XS']} {r['siteW']}")
    # 族ごとの最良（性格の違う 4 案 = F1〜F4 の各最良。F1n は参考）
    sel = {}
    for r, p in sorted(keep, key=lambda t: key(t[0])):
        sel.setdefault(r["fam"], (r, p))
    out.append("\n## 族ごとの最良（同順位は先に出たもの）")
    pats = {}
    f0 = F.gen_F0()
    R0, m0 = M.check(f0)
    c0 = M.cost(f0)
    pats["F0"] = dump(f0, m0, c0)
    for fam in ("F1", "F2", "F3", "F4", "F1n"):
        if fam not in sel:
            out.append(f"  {fam}: 成立なし")
            continue
        r, p = sel[fam]
        n_same = sum(1 for x in rows if x["fam"] == fam and x["XW"] == r["XW"] and x["floor"] == r["floor"])
        out.append(f"  {fam}: W,C,E,D={r['W']},{r['C']},{r['E']},{r['D']} notch {r['notch']} 延床 {r['floor']} X(A-W) {r['XW']}（同点 {n_same}）")
        p2 = F.FAMILIES[fam](r["W"], r["C"], r["E"], r["D"], r["notch"]) if fam == "F4" else F.FAMILIES[fam](r["W"], r["C"], r["E"], r["D"])
        R, m = M.check(p2)
        assert not R, R
        pats[fam] = dump(p2, m, M.cost(p2))
    with open(os.path.join(OUT_DIR, PAT_NAME), "w", encoding="utf-8") as fh:
        json.dump(pats, fh, ensure_ascii=False, indent=1)
    out.append(f"\n所要 {time.time() - t0:.0f} 秒")
    txt = "\n".join(out)
    open(os.path.join(OUT_DIR, OUT_NAME), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
