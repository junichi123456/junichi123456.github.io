"""受託成果の model.json を検査する（標準ライブラリだけで動く）。終了コード 0＝合格、1＝不合格。
使い方: python3 verify.py 受託成果の model.json [基準の model.json]
A 群＝単独で成り立つか（法規の数値・重なり・はみ出し）。B 群＝基準と同じ計画か（許容差つき）。"""
import json
import sys
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOL = 10            # 座標の許容差 mm
TOL_M2 = 0.05       # 面積の許容差 m²
WALL_REF = {("1F", "x"): 30.6, ("1F", "y"): 36.0, ("2F", "x"): 28.1, ("2F", "y"): 45.4}      # 耐力壁の長さ m
TARGET = {("1F", "リビング・ダイニング"): 15.86, ("1F", "キッチン"): 20.02, ("1F", "ジム"): 29.67, ("1F", "主寝室"): 14.405, ("2F", "シアター"): 22.4675,
          ("2F", "図書室"): 18.85, ("2F", "居室A"): 9.0625, ("2F", "居室B"): 9.555, ("2F", "居室C"): 9.555, ("2F", "居室D"): 14.405}
STACK_OK = {"L-T1", "KB-R", "KB-N", "KB-S", "L-A1", "TH-S", "TH-A", "G-RK", "G-BN", "R-HP", "PS-T", "PS-T-2F"}    # 重なって置くもの・別の家具の上のもの


def area(r):
    return max(0, r[2] - r[0]) * max(0, r[3] - r[1]) / 1e6


def inter(a, b):
    return [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]


def wall_rects(w):
    u, out, h = w["u0"], [], w["t"] / 2
    for o in sorted(w["openings"], key=lambda o: o["u0"]) + [dict(u0=w["u1"], u1=w["u1"])]:
        if o["u0"] > u:
            out.append([u, w["c"] - h, o["u0"], w["c"] + h] if w["axis"] == "x" else [w["c"] - h, u, w["c"] + h, o["u0"]])
        u = max(u, o["u1"])
    return out


def wall_length(M, fl, axis):
    """平13国交告1026号の数え方（簡易）: 開口で切った残りの長さが max(450, 0.3×次の開口の高さ) 以上の区間だけを足す。"""
    total = 0
    for w in M["walls"]:
        if w["type"] != "RC" or w["floor"] != fl or w["axis"] != axis:
            continue
        u = w["u0"]
        for o in sorted(w["openings"], key=lambda o: o["u0"]):
            if o["u0"] - u >= max(450, .3 * (o["head"] - o["sill"])):
                total += o["u0"] - u
            u = max(u, o["u1"])
        if w["u1"] - u >= 450:
            total += w["u1"] - u
    return total / 1000


def main():
    M = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    R = json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else HERE / "model.json").read_text(encoding="utf-8"))
    res = []

    def ck(i, name, bad, info=""):
        res.append((i, name, not bad, info if not bad else "; ".join(map(str, bad[:6])) + (f" ほか {len(bad) - 6} 件" if len(bad) > 6 else "")))
    rooms = {(r["floor"], r["name"]): r for r in M["rooms"]}
    # ---- A
    ck("A01", "室の面積＝矩形の和", [k for k, r in rooms.items() if abs(sum(map(area, r["rects"])) - r["area_m2"]) > .001])
    bad = []
    for fl in ("1F", "2F"):
        rs = [(r["name"], q) for r in M["rooms"] if r["floor"] == fl for q in r["rects"]]
        bad += [(fl, a[0], b[0]) for a, b in combinations(rs, 2) if area(inter(a[1], b[1])) > 1e-4]
        for w in [w for w in M["walls"] if w["floor"] == fl]:
            bad += [(fl, n, "壁", w["axis"], w["c"]) for n, q in rs for v in wall_rects(w) if area(inter(q, v)) > 1e-4 and n != "階段"]
    ck("A02", "室どうし・室と壁が重ならない", bad)
    ck("A03", "室が RC 外壁の内側にある", [k for k, r in rooms.items() for q in r["rects"] if q[0] < 100 or q[1] < 100 or q[2] > 12600 or q[3] > 12200])
    ck("A04", "開口が壁の範囲の中にあり、互いに重ならない",
       [(w["floor"], w["id"], w["c"], o["u0"]) for w in M["walls"] for o in w["openings"] if o["u0"] < w["u0"] or o["u1"] > w["u1"]]
       + [(w["floor"], w["id"], a["u0"], b["u0"]) for w in M["walls"] for a, b in combinations(w["openings"], 2) if min(a["u1"], b["u1"]) - max(a["u0"], b["u0"]) > 0])
    q = {k: wall_length(M, *k) * 100 / (12.7 * 12.3) for k in WALL_REF}
    ck("A05", "壁量 各階各方向 12cm/m² 以上（目標 15）", [(k, round(v, 2)) for k, v in q.items() if v < 15], " / ".join(f"{f}{a} {v:.2f}" for (f, a), v in q.items()))
    ck("A06", "RC の壁厚 200 以上", [(w["floor"], w["id"]) for w in M["walls"] if w["type"] == "RC" and w["t"] < 200])
    s = M["stair"]
    ck("A07", "階段（段数×蹴上＝階高・550≦2R+T≦650・幅 1,200）",
       [x for x, ok in (("高さ", s["risers"] * s["riser"] == M["levels"]["story_height"]), ("2R+T", 550 <= 2 * s["riser"] + s["tread"] <= 650), ("幅", s["flight_width"] >= 1200)) if not ok])
    adj = {("1F", "リビング・ダイニング"): ("1F", "キッチン")}      # LDK は一体で採光を見る
    bad = []
    for k in [k for k, r in rooms.items() if r["habitable"]]:
        grp = [k] + ([adj[k]] if k in adj else [])
        need = sum(rooms[g]["area_m2"] for g in grp) / 7
        have = 0
        for w in [w for w in M["walls"] if w["floor"] == k[0] and w["id"] in ("S", "N", "W", "E")]:
            for o in [o for o in w["openings"] if o["kind"] == "window"]:
                mid = (o["u0"] + o["u1"]) / 2
                pt = {"S": (mid, 150), "N": (mid, 12150), "W": (150, mid), "E": (12550, mid)}[w["id"]]
                if any(r[0] <= pt[0] <= r[2] and r[1] <= pt[1] <= r[3] for g in grp for r in rooms[g]["rects"]):
                    have += (o["u1"] - o["u0"]) * (o["head"] - o["sill"]) / 1e6 * 3
        if have < need:
            bad.append((k, f"{have:.2f}<{need:.2f}"))
    ck("A08", "採光（窓の面積×K3.0 ≧ 床面積/7。K は仮定）", bad)
    fur = [f for f in M["furniture"] if not f["id"].startswith(("DS-", "PS-", "U-S", "H-S", "KB-W"))]
    ck("A09", "家具どうしが重ならない（同じ高さの範囲）",
       [(a["id"], b["id"]) for a, b in combinations(fur, 2) if a["floor"] == b["floor"] and not {a["id"], b["id"]} & STACK_OK
        and area(inter(a["rect"], b["rect"])) > 1e-4 and min(a["bottom"] + a["h"], b["bottom"] + b["h"]) - max(a["bottom"], b["bottom"]) > 0])
    c = M["carport"][M["carport"]["default"]]
    cov = (170.566 + (sum(map(area, c["roof_rects"])))) / M["site"]["area_m2"] * 100
    ck("A10", "建蔽率 60% 以下（カーポート込み）", [round(cov, 2)] if cov > 60 else [], f"{cov:.2f}%")
    # ---- B
    ck("B01", "通り芯・レベル・敷地が基準と同じ", [k for k in ("grid", "levels", "shell") if M[k] != R[k]])
    rr = {(r["floor"], r["name"]): r for r in R["rooms"]}
    ck("B02", "室の一覧が同じ", sorted(set(rr) ^ set(rooms)))
    ck("B03", f"室の面積 ±{TOL_M2}m²", [(k, rooms[k]["area_m2"], rr[k]["area_m2"]) for k in rr.keys() & rooms.keys() if abs(rooms[k]["area_m2"] - rr[k]["area_m2"]) > TOL_M2])
    ck("B04", "主要室の絶対値（SPEC 3.2）", [(k, v) for k, v in TARGET.items() if abs(rooms.get(k, {"area_m2": 0})["area_m2"] - v) > TOL_M2])
    ck("B05", "耐力壁の長さ ±0.1m", [(k, round(wall_length(M, *k), 2), v) for k, v in WALL_REF.items() if abs(wall_length(M, *k) - v) > .1])

    def ops(m):
        return [(w["floor"], w["type"], w["axis"], w["c"], o["kind"], o["u0"], o["u1"], o["sill"], o["head"], o["operation"], o["swing"], o["hinge"]) for w in m["walls"] for o in w["openings"]]

    def near(a, b):
        return all(x == y if isinstance(x, str) else abs(x - y) <= TOL for x, y in zip(a, b)) and a[10:] == b[10:]
    A, B = ops(M), ops(R)
    ck("B06", f"開口・扉・窓が同じ（±{TOL}mm・開き勝手も）", [f"不足 {b[:7]}" for b in B if not any(near(a, b) for a in A)] + [f"余分 {a[:7]}" for a in A if not any(near(a, b) for b in B)], f"{len(B)} か所")

    def ws(m):
        return [(w["floor"], w["type"], w["axis"], w["c"], w["u0"], w["u1"], w["t"]) for w in m["walls"]]
    A, B = ws(M), ws(R)
    n = lambda a, b: all(x == y if isinstance(x, str) else abs(x - y) <= TOL for x, y in zip(a, b))  # noqa: E731
    ck("B07", f"壁が同じ（±{TOL}mm）", [f"不足 {b}" for b in B if not any(n(a, b) for a in A)] + [f"余分 {a}" for a in A if not any(n(a, b) for b in B)], f"{len(B)} 枚")
    fa, fb = ({f["id"]: f for f in m["furniture"]} for m in (M, R))
    ck("B08", "家具・機器（±50mm）", sorted(set(fa) ^ set(fb)) + [k for k in fa.keys() & fb.keys() if any(abs(x - y) > 50 for x, y in zip(fa[k]["rect"], fb[k]["rect"]))], f"{len(fb)} 点")
    cnt = lambda m: {f: sum(r["floor"] == f for r in m["receptacles"]) for f in ("1F", "2F")}  # noqa: E731
    ck("B09", "一般コンセントの数", [cnt(M)] if cnt(M) != cnt(R) else [], str(cnt(R)))
    ck("B10", "カーポート・PV（枚数・屋根面積）", [k for k in ("n_panels", "kwp") if c[k] != R["carport"][M["carport"]["default"]][k]], f"{c['n_panels']} 枚 {c['kwp']}kWp")
    for i, name, ok, info in res:
        print(f"{'合格  ' if ok else '不合格'} {i} {name}  {info}")
    ng = sum(not r[2] for r in res)
    print(f"--- {len(res) - ng}/{len(res)} 合格")
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(main())
