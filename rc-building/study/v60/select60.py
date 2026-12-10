#!/usr/bin/env python3
"""v6.0 スタディ: 選定案（W1〜W4・参考 WA・WB）の実測（室・扉・窓・指標・費用）。 → select60_out.txt・patterns60.json
ジム機器の探索は gym60.py（1 案 数分〜十数分かかるのでここでは行わない）。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families60 as FX  # noqa: E402
import model59 as G  # noqa: E402
import model60 as M60  # noqa: E402

SEL = [
    ("W1", "H1", dict(W=5400, C=2800, E=4500, D=12300), "2.5 列・階段は半列北・トイレ＋主寝室は東列北（延床・費用最小）"),
    ("W2", "H1", dict(W=5200, C=2700, E=4600, D=12600), "2.5 列・W1 と同じ族で東西幅最小（12,500、−11.3%）"),
    ("W3", "H2", dict(W=5200, C=3400, E=4300, D=12600), "2.5 列・主寝室は中央列北・階段＋トイレは東列北"),
    ("W4", "E1", dict(W=5300, C=3700, E=4300, D=12300), "3 列維持・東列縮小（シアター全幅）・居室C を西列北"),
]
REF = [("WA", "HN", dict(W=5200, C=3300, E=4400, D=12500, notch=900), "参考: 凹形（W1 の族＋南面中央の欠き込み）"),
       ("WB", "H1", dict(W=5500, C=2800, E=4500, D=12100), "参考: 南北の下限 −15%（Y 緩和）")]


def run(lab, fam, prm, name=None):
    """案 lab を組み立てて判定・費用まで。戻り値 (p, R, m, c)。WB だけ南北の下限 −15%（参考）。"""
    p = FX.FAMILIES[fam](**prm)
    assert not p.rej, (lab, fam, prm, p.rej)
    R, m = M60.check60(p, y_lo=0.85 if lab == "WB" else 0.90)
    return p, R, m, G.cost(p)


def summary(p, m, c):
    se, sp = m["seismic"], m["surplus"]
    return dict(
        bbox=(int(m["X"]), int(m["Y"])), floor=round(m["floor"], 2), floor_each=round(m["floor"] / 2, 2), foot=round(m["foot"], 2),
        env=round(m["env"]["area"], 1), ua=round(m["env"]["UA_tb"], 4), win=round(m["env"]["win"], 2),
        ecc=[round(se[(f, a)]["ecc"], 3) for f in ("1F", "2F") for a in ("X", "Y")],
        wall=[round(se[(f, a)]["wall_rate"], 2) for f in ("1F", "2F") for a in ("X", "Y")],
        Lw=[round(se[(f, a)]["Lw"], 2) for f in ("1F", "2F") for a in ("X", "Y")],
        sur={k: [round(v[0], 2), v[1], round(v[2], 2)] for k, v in sp.items()},
        spares=[(r["floor"], r["name"], round(p.area(r), 2)) for r in p.rooms if r["role"] == "spare"],
        circ=round(m["circ"], 2), circ_ratio=round(100 * m["circ_ratio"], 1), walk=m["walk2F"] / 1000, walk1=(m.get("walk1F") or 0) / 1000,
        path1f=m.get("path1f"), landing=m.get("landing"), cor={f"{k[0]} {k[1]}": v for k, v in getattr(p, "cw", {}).items()},
        cor_area={f: round(sum(p.area(r) for r in p.rooms if r["floor"] == f and r["role"] == "circ"), 2) for f in ("1F", "2F")},
        tog=round(m.get("theater_over_gym", 0), 2), ldk=round(m.get("ldk", 0), 2), kz=round(m.get("k_zone", 0), 2),
        ldex=round(m.get("ld_excl", 0), 2), oused=round(m.get("o_used", 0), 3), gym_hops=m.get("gym_hops"),
        cost={k: dict(site=round(v["site"], 2), X=v["X"], build=v["build"], land=v["land"], outer=v["outer"], fire=v["fire"],
                      total30=round(v["total30"])) for k, v in c.items()},
        notes=p.notes, grid=getattr(p, "grid", None), lines=p.lines, kzone=getattr(p, "kzone", None),
        gym_shape=dict(zip(("W", "D", "door", "wins"), gym_shape(p))))


def gym_shape(p):
    g = next(r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym")["rects"][0]
    W, D = g[2] - g[0], g[3] - g[1]
    door = None
    for w in p.walls:
        if w["floor"] == "1F" and not w["ext"] and w["axis"] == "y" and abs(w["c"] - (g[0] - 100)) < 1:
            for o in w["openings"]:
                if "Ts-45" in o[5]:
                    door = (round(o[0] - g[1]), round(o[1] - g[1]))
    wins = [(w["side"], round((w["u0"] - g[0]) if w["side"] == "S" else (w["u0"] - g[1])), round((w["u1"] - g[0]) if w["side"] == "S" else (w["u1"] - g[1])))
            for w in p.windows if w["floor"] == "1F" and w["room"] == "ジム"]
    return W, D, door, wins


def main():
    out, js = [], {}
    for lab, fam, prm, name in SEL + REF:
        p, R, m, c = run(lab, fam, prm, name)
        s = summary(p, m, c)
        s.update(id=lab, fam=fam, params=prm, name=name, R=R,
                 rooms=[dict(floor=r["floor"], name=r["name"], rects=r["rects"], role=r["role"], area=round(p.area(r), 2)) for r in p.rooms],
                 doors=[list(d) for d in p.doors],
                 windows=[(w["floor"], w["room"], w["side"], round(w["u0"]), round(w["u1"]), w["h"], w["sill"], w["label"]) for w in p.windows])
        js[lab] = s
        out.append(f"== {lab} {fam} {prm} {name} R={R}")
        out.append(json.dumps({k: s.get(k) for k in ("bbox", "floor", "floor_each", "foot", "env", "ua", "win", "ecc", "wall", "Lw", "sur", "spares",
                                                      "circ", "circ_ratio", "cor_area", "walk", "walk1", "path1f", "landing", "tog", "ldk", "kz",
                                                      "ldex", "oused", "gym_hops", "cost", "notes", "grid", "gym_shape")}, ensure_ascii=False))
        for rr in s["rooms"]:
            out.append(f"   {rr['floor']} {rr['name']} {rr['role']} {rr['rects']} {rr['area']}")
        print(f"{lab} {R}", flush=True)
    open(os.path.join(HERE, "select60_out.txt"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    json.dump(js, open(os.path.join(HERE, "patterns60.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
