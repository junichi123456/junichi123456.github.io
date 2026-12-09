#!/usr/bin/env python3
"""v5.7 スタディ: 選定案（本案 4・参考 2）と比較列（v5.6 本番・v5.4 P1′/P2′）の実測を出す（spec_v57study §3）。
  python3 select57.py   # → select57_out.txt・patterns57.json
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families57 as FX  # noqa: E402
import families53 as F  # noqa: E402

SEL = [
    ("Q1", "R1", dict(W=5300, C=3700, E=5300, D=12300), "3 列 2 段・横長（1F 余剰 0）"),
    ("Q2", "R1", dict(W=5200, C=3700, E=5200, D=12550), "3 列 2 段・間口 14.10 維持（南北だけ縮小）"),
    ("Q3", "R2", dict(W=5100, C=3700, E=5700, D=12300), "シアター縦長"),
    ("Q4", "R3", dict(W=5000, C=3800, E=5800, D=12850), "階段中央・寝室 2 室並び"),
    ("QA", "N4", dict(W=5100, C=3800, E=5500, D=12300, notch=900), "参考: 南面中央 900 欠き込み（凹形）"),
    ("QB", "R1", dict(W=5600, C=3700, E=5500, D=11650), "参考: 変更量 ±10% 超（南北 −14.7%）"),
]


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
        circ=round(m["circ"], 2), circ_ratio=round(100 * m["circ_ratio"], 1), walk=m["walk2F"] / 1000, landing=m.get("landing"),
        tog=round(m.get("theater_over_gym", 0), 2), ldk=round(m.get("ldk", 0), 2), kz=round(m.get("k_zone", 0), 2),
        ldex=round(m.get("ld_excl", 0), 2), oused=round(m.get("o_used", 0), 3), gym_hops=m.get("gym_hops"),
        cost={k: dict(site=round(v["site"], 2), X=v["X"], build=v["build"], land=v["land"], outer=v["outer"], fire=v["fire"],
                      total30=round(v["total30"])) for k, v in c.items()},
        notes=p.notes, grid=getattr(p, "grid", None), lines=p.lines, kzone=getattr(p, "kzone", None))


def main():
    out, js = [], {}
    p0 = G.gen_v56()
    _, m0 = G.check(p0)
    c0 = G.cost(p0)
    js["V56"] = summary(p0, m0, c0)
    for lab, fam, args in (("v54P1'", "N4", dict(W=5100, C=3800, E=5500, D=12300, notch=900)), ("v54P2'", "R1", dict(W=5300, C=3700, E=5300, D=12300))):
        p, R, m, c = run(lab, fam, args, "")
        js[lab] = summary(p, m, c)
    for lab, fam, prm, name in SEL:
        p, R, m, c = run(lab, fam, prm, name, relax=(lab == "QB"))
        s = summary(p, m, c)
        s.update(id=lab, fam=fam, params=prm, name=name, R=R,
                 rooms=[dict(floor=r["floor"], name=r["name"], rects=r["rects"], role=r["role"], area=round(p.area(r), 2)) for r in p.rooms],
                 walls_open=[dict(floor=w["floor"], axis=w["axis"], c=w["c"], a=w["a"], b=w["b"], ext=w["ext"], side=w["side"],
                                  openings=[(round(o[0]), round(o[1]), o[2], o[4], o[5]) for o in w["openings"]]) for w in p.walls],
                 lgs_doors=p.lgs_doors)
        js[lab] = s
    for k, s in js.items():
        out.append(f"== {k} {s.get('name', '')} R={s.get('R', '')}")
        out.append(json.dumps({kk: s[kk] for kk in ("bbox", "floor", "floor_each", "foot", "env", "ua", "win", "ecc", "wall", "sur", "spares",
                                                    "circ", "circ_ratio", "walk", "landing", "tog", "ldk", "kz", "ldex", "oused", "gym_hops",
                                                    "cost", "notes", "grid")}, ensure_ascii=False))
    open(os.path.join(HERE, "select57_out.txt"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    json.dump(js, open(os.path.join(HERE, "patterns57.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n".join(out))


if __name__ == "__main__":
    main()
