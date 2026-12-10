#!/usr/bin/env python3
"""v6.0 スタディの探索（spec_v60study §2）。族ごとにスパンを総当たりし、生成（families59）→ 判定（model59.check）→ 費用（model59.cost）。

  python3 search60.py [族 ...] [--v59] [--relaxy] [--alt]   # → search60{tag}_{族}_out.txt・_rows.csv
    （--v59: v5.9 の族 T1〜T6 を v6.0 の枠で再探索／--relaxy: 南北も −15%／--alt: 東西 −23.5%（別解釈））
順位キー（§1.4）: ① S0 の X（中×中）② 延床 ③ A-W の X ④ 外皮 ⑤ UA ⑥ 偏心率の最大 ⑦ 余剰。
"""
import collections
import csv
import itertools
import json
import os
import re
import sys
import time
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families60 as F60  # noqa: E402  （sys.path に study/v59・v57・v53 を足す）
import model59 as G  # noqa: E402
import model60 as M60  # noqa: E402
import families59 as F59  # noqa: E402

V59FAM = "--v59" in sys.argv            # v5.9 の族 T1〜T6・N5 を v6.0 の枠で再探索
RELAXY = "--relaxy" in sys.argv         # 参考: 南北の下限も −15%
ALT = "--alt" in sys.argv               # 別解釈: 東西 −23.5%（−10% にさらに −15%）
FX = F59 if V59FAM else F60
X_LO = 0.765 if ALT else 0.85           # 東西の下限（v5.6 比）
Y_LO = 0.85 if RELAXY else 0.90         # 南北の下限
AX_HI = 0.10                            # 上限は両軸 +10%
FLOOR_LO = G.V56["floor"] * X_LO * Y_LO  # 延床の下限 = 軸の下限の積（既定 294.47）
FLOOR_HI = G.V56["floor"] * 1.10
AXIS = 1 - X_LO
RELAX = False


def norm(reason):
    r = re.sub(r"-?\d[\d,\.]*", "#", reason)
    return re.sub(r"\(.*?\)|（.*?）", "", r).strip()


def key(r):
    return (r["X0"], r["floor"], r["XW"], r["env"], r["ua"], r["ecc"], r["sur"])


def evaluate(args):
    fam, prm = args
    p = FX.FAMILIES[fam](**prm)
    if p.rej:
        return ("gen", norm(p.rej[0]), None)
    X, Y = p.bbox()
    if not (X_LO - 1e-9 <= X / G.V56["X"] <= 1 + AX_HI + 1e-9) or not (Y_LO - 1e-9 <= Y / G.V56["Y"] <= 1 + AX_HI + 1e-9):
        return ("axis", "", None)
    R, m = M60.check60(p, X_LO, Y_LO)
    if R:
        return ("chk", sorted(set(norm(x) for x in R)), None)
    if not (FLOOR_LO - 1e-9 <= m["floor"] <= FLOOR_HI + 1e-9):
        return ("floor", "", round(m["floor"], 2))
    c = G.cost(p)
    se = m["seismic"]
    sp = m["surplus"]
    row = dict(fam=fam, **{k: prm.get(k, 0) for k in FX.PARAMS}, X=int(X), Y=int(Y), floor=round(m["floor"], 2), foot=round(m["foot"], 2),
               env=round(m["env"]["area"], 1), ua=round(m["env"]["UA_tb"], 4), ecc=round(max(v["ecc"] for v in se.values()), 3),
               wall=round(min(v["wall_rate"] for v in se.values()), 2), sur1=round(sp["1F"][0], 2), sur2=round(sp["2F"][0], 2),
               sur=round(sp["計"][0], 2), spare_max=round(max([p.area(r) for r in p.rooms if r["role"] == "spare"] or [0]), 2),
               circ=round(100 * m["circ_ratio"], 1), walk=round(m["walk2F"] / 1000, 1), walk1=round(m["walk1F"] / 1000, 1), ldk=round(m["ldk"], 2),
               X0=c["S0"]["X"], XW=c["A-W"]["X"], XS=c["A-S"]["X"], site0=round(c["S0"]["site"], 2), siteW=round(c["A-W"]["site"], 2),
               siteS=round(c["A-S"]["site"], 2), t30=round(c["S0"]["total30"]))
    return ("ok", "", row)


def grid(fam):
    rng = FX.RANGES[fam]
    names = list(rng)
    for vals in itertools.product(*[rng[k] for k in names]):
        yield (fam, dict(zip(names, vals)))


def run_family(fam, out, rows, pool):
    stat = collections.Counter()
    gen_rej, chk_rej = collections.Counter(), collections.Counter()
    best_free = None
    for kind, why, row in pool.imap_unordered(evaluate, grid(fam), chunksize=64):
        stat["総当たり"] += 1
        if kind == "gen":
            stat["組み立て不可"] += 1
            gen_rej[why] += 1
        elif kind == "axis":
            stat["外形の軸の範囲外"] += 1
        elif kind == "chk":
            stat["組み立て可"] += 1
            stat["要件不適合"] += 1
            for r in why:
                chk_rej[r] += 1
        elif kind == "floor":
            stat["組み立て可"] += 1
            stat["要件適合（延床制約なし）"] += 1
            stat["延床の範囲外（変更量の外）"] += 1
            best_free = min(best_free, row) if best_free else row
        else:
            stat["組み立て可"] += 1
            stat["要件適合（延床制約なし）"] += 1
            stat["成立"] += 1
            rows.append(row)
            best_free = min(best_free, row["floor"]) if best_free else row["floor"]
    doc = (FX.FAMILIES[fam].__doc__ or "").strip().splitlines()[0]
    out.append(f"\n## {fam}  {doc}")
    for k in ("総当たり", "外形の軸の範囲外", "組み立て不可", "組み立て可", "要件不適合", "要件適合（延床制約なし）",
              "延床の範囲外（変更量の外）", "成立"):
        out.append(f"  {k}: {stat[k]}")
    if best_free:
        out.append(f"  形の下限（延床の下限を外したときの最小延床）: {best_free:.2f}m²")
    out.append("  組み立て不可の主な理由: " + "；".join(f"{k} {v}" for k, v in gen_rej.most_common(6)))
    out.append("  要件不適合の主な理由（重複あり）: " + "；".join(f"{k} {v}" for k, v in chk_rej.most_common(8)))
    return stat


def main():
    fams = [a for a in sys.argv[1:] if not a.startswith("--")] or list(FX.FAMILIES)
    tag = ("_v59fam" if V59FAM else "") + ("_relaxy" if RELAXY else "") + ("_alt" if ALT else "")
    t0 = time.time()
    out, rows = [f"# v6.0 スタディ 探索結果（search60.py {' '.join(a for a in sys.argv[1:] if a.startswith('--'))}）",
                 f"変更量: 東西 {round((X_LO - 1) * 100, 1)}%〜+10%・南北 {round((Y_LO - 1) * 100)}%〜+10%・延床 {FLOOR_LO:.2f}〜{FLOOR_HI:.2f}・欠き込み ≦10%"], []
    for fam in fams:
        out.append(f"範囲 {fam}: " + "、".join(f"{k} {min(v)}〜{max(v)}" for k, v in FX.RANGES[fam].items()))
    tot = collections.Counter()
    with Pool(4) as pool:
        for fam in fams:
            tot.update(run_family(fam, out, rows, pool))
    out.insert(2, f"\n合計: 総当たり {tot['総当たり']} → 組み立て可 {tot['組み立て可']} → 要件適合 {tot['要件適合（延床制約なし）']} → 成立 {tot['成立']}")
    rows.sort(key=key)
    if rows:
        with open(os.path.join(HERE, f"search60{tag}_{'_'.join(fams)}_rows.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    out.append("\n## 上位 15（順位キー: S0 の X → 延床 → A-W の X → 外皮 → UA → 偏心率 → 余剰）")
    out.append("fam params | X×Y | 延床 建築面積 | 外皮 UA | 偏心 壁量 | 余剰1F/2F(最大区画) | 廊下率 歩行 | LDK | X S0/A-W/A-S | 敷地 S0")
    for r in rows[:15]:
        prm = ",".join(str(r[k]) for k in FX.PARAMS if r.get(k))
        out.append(f"{r['fam']} {prm} | {r['X']}×{r['Y']} | {r['floor']} {r['foot']} | {r['env']} {r['ua']} | {r['ecc']} {r['wall']} | "
                   f"{r['sur1']}/{r['sur2']}({r['spare_max']}) | {r['circ']}% {r['walk']} | {r['ldk']} | {r['X0']}/{r['XW']}/{r['XS']} | {r['site0']}")
    best = {}
    for r in rows:
        best.setdefault(r["fam"], r)
    out.append("\n## 族ごとの最良")
    for fam in fams:
        r = best.get(fam)
        out.append(f"  {fam}: " + (json.dumps({k: r[k] for k in FX.PARAMS if k in r and r[k]}, ensure_ascii=False) +
                                    f" 延床 {r['floor']} X(S0) {r['X0']}" if r else "成立なし"))
    out.append(f"\n所要 {time.time() - t0:.0f} 秒")
    txt = "\n".join(out)
    open(os.path.join(HERE, f"search60{tag}_{'_'.join(fams)}_out.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
