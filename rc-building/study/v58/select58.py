#!/usr/bin/env python3
"""v5.8 スタディ: 選定案（本案 4・参考 2）と比較列（v5.6 本番・v5.7 Q1〜Q4・QA・QB）の実測を出す（spec_v58study §3）。
  python3 select58.py   # → select58_out.txt・patterns58.json
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model58 as G  # noqa: E402
import model53 as M  # noqa: E402
import families58 as FX  # noqa: E402

SEL = [
    ("U1", "T5", dict(W=5200, C=3700, E=5200, D=12300), "3 列 2 段・主寝室を中央列北へ・2F 居室C は階段ホールから（延床最小）"),
    ("U2", "T4", dict(W=5200, C=3700, E=5500, D=12350), "3 列 2 段・主寝室は v5.7 と同じ階段の横（中央列北は未割当）"),
    ("U3", "T6", dict(W=5100, C=3700, E=5700, D=12300), "シアター縦長・主寝室は階段の横"),
    ("U4", "T3", dict(W=5000, C=3800, E=5800, D=12750), "階段中央・主寝室は東列北の東端"),
    ("UA", "N5", dict(W=4800, C=3800, E=5200, D=12800, notch=900), "参考: 南面中央 900 欠き込み（凹形）"),
    ("UB", "T5", dict(W=5300, C=3800, E=5200, D=12000), "参考: 変更量 ±10% 超（南北 −12.1%・延床 −10.8%）"),
]
RELAXED = ("UB",)
V57_KEYS = ("bbox", "floor", "floor_each", "foot", "env", "ua", "win", "ecc", "wall", "sur", "circ", "circ_ratio", "walk", "cost")


def run(lab, fam, prm, name, relax=False):
    p = FX.FAMILIES[fam](**prm)
    assert not p.rej, (lab, p.rej)
    keep = dict(M.LIM)
    if relax:
        M.LIM["axis"] = 0.15
    try:
        R, m = G.check(p, floor_lim=not relax)
    finally:
        M.LIM.clear()
        M.LIM.update(keep)
    c = G.cost(p)
    return p, R, m, c


def summary(p, m, c):
    se = m["seismic"]
    sp = m["surplus"]
    return dict(
        bbox=(int(m["X"]), int(m["Y"])), floor=round(m["floor"], 2), floor_each=round(m["floor"] / 2, 2), foot=round(m["foot"], 2),
        env=round(m["env"]["area"], 1), ua=round(m["env"]["UA_tb"], 4), win=round(m["env"]["win"], 2),
        ecc=[round(se[(f, a)]["ecc"], 3) for f in ("1F", "2F") for a in ("X", "Y")],
        wall=[round(se[(f, a)]["wall_rate"], 2) for f in ("1F", "2F") for a in ("X", "Y")],
        sur={k: [round(v[0], 2), v[1], round(v[2], 2)] for k, v in sp.items()},
        spares=[(r["floor"], r["name"], round(p.area(r), 2)) for r in p.rooms if r["role"] == "spare"],
        circ=round(m["circ"], 2), circ_ratio=round(100 * m["circ_ratio"], 1), walk=m["walk2F"] / 1000, walk1=(m.get("walk1F") or 0) / 1000,
        path1f=m.get("path1f"), landing=m.get("landing"),
        cor={f"{k[0]} {k[1]}": v for k, v in getattr(p, "cw", {}).items()},
        cor_area={f: round(sum(p.area(r) for r in p.rooms if r["floor"] == f and r["role"] == "circ"), 2) for f in ("1F", "2F")},
        tog=round(m.get("theater_over_gym", 0), 2), ldk=round(m.get("ldk", 0), 2), kz=round(m.get("k_zone", 0), 2),
        ldex=round(m.get("ld_excl", 0), 2), oused=round(m.get("o_used", 0), 3), gym_hops=m.get("gym_hops"),
        cost={k: dict(site=round(v["site"], 2), X=v["X"], build=v["build"], land=v["land"], outer=v["outer"], fire=v["fire"],
                      total30=round(v["total30"])) for k, v in c.items()},
        notes=p.notes, grid=getattr(p, "grid", None), lines=p.lines, kzone=getattr(p, "kzone", None))


def main():
    out, js = [], {}
    p0 = G.gen_v56()
    _, m0 = G.G.check(p0)
    c0 = G.cost(p0)
    js["V56"] = summary(p0, m0, c0)
    v57 = json.load(open(os.path.join(G.REPO, "study", "v57", "patterns57.json"), encoding="utf-8"))
    for k in ("Q1", "Q2", "Q3", "Q4", "QA", "QB"):
        js["v57" + k] = {kk: v57[k][kk] for kk in V57_KEYS}
    for lab, fam, prm, name in SEL:
        p, R, m, c = run(lab, fam, prm, name, relax=(lab in RELAXED))
        s = summary(p, m, c)
        s.update(id=lab, fam=fam, params=prm, name=name, R=R,
                 rooms=[dict(floor=r["floor"], name=r["name"], rects=r["rects"], role=r["role"], area=round(p.area(r), 2)) for r in p.rooms],
                 doors=[list(d) for d in p.doors], windows=[dict(w) for w in p.windows] and [(w["floor"], w["room"], w["side"], round(w["u0"]), round(w["u1"]), w["h"], w["sill"], w["label"]) for w in p.windows])
        js[lab] = s
    for k, s in js.items():
        out.append(f"== {k} {s.get('name', '')} R={s.get('R', '')}")
        out.append(json.dumps({kk: s.get(kk) for kk in ("bbox", "floor", "floor_each", "foot", "env", "ua", "win", "ecc", "wall", "sur", "spares",
                                                        "circ", "circ_ratio", "cor_area", "walk", "walk1", "path1f", "landing", "tog", "ldk", "kz",
                                                        "ldex", "oused", "gym_hops", "cost", "notes", "grid")}, ensure_ascii=False))
    open(os.path.join(HERE, "select58_out.txt"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    json.dump(js, open(os.path.join(HERE, "patterns58.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n".join(out))


if __name__ == "__main__":
    main()
