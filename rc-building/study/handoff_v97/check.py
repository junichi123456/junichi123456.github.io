"""提案の間取りが SPEC.md の要求を満たすかを調べる（標準ライブラリだけで動く）。
現行案との一致は調べない。外形・室の位置・室名・通り芯・室数の増減は自由。
使い方: python3 check.py 提案.json      書式は SPEC.md の付録 A。見本は example/model.json
判定: 合格／不合格（A の条件に反する）／注意（B の目安を外れる。理由を添えれば可）／対象外（データがない）。不合格があれば終了コード 1"""
import json
import sys
from collections import deque
from itertools import combinations
from pathlib import Path

# 役割ごとの広さの目安 m²（SPEC 4 章。下限、上限）。役割は model の rooms[].role
AREA = {"ldk": (32, 42), "gym": (27.5, 34), "theater": (21.9, 26), "library": (15, 22), "bedroom_main": (13, 17), "bedroom": (9, 15), "laundry": (8, 12),
        "bath": (6, 9), "wash": (4.5, 7), "toilet": (2.5, 4.5), "mech": (9, 15)}
NEED = {"entrance": 1, "ldk": 1, "gym": 1, "theater": 1, "library": 1, "bedroom_main": 1, "bedroom": 4, "laundry": 1, "bath": 1, "wash": 1, "mech": 1, "stair": 1}
BED, NOISE, HAB = {"bedroom_main", "bedroom"}, {"gym", "theater"}, {"ldk", "gym", "library", "bedroom_main", "bedroom"}


def area(r):
    return max(0, r[2] - r[0]) * max(0, r[3] - r[1]) / 1e6


def inter(a, b):
    return [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]


def solids(w):
    """壁から開口を除いた残りの区間 (u0, u1)"""
    u, out = w["u0"], []
    for o in sorted(w["openings"], key=lambda o: o["u0"]):
        if o["u0"] > u:
            out.append((u, o["u0"], .3 * (o["head"] - o["sill"])))
        u = max(u, o["u1"])
    return out + ([(u, w["u1"], 0)] if w["u1"] > u else [])


def wall_rects(w):
    h = w["t"] / 2
    return [[a, w["c"] - h, b, w["c"] + h] if w["axis"] == "x" else [w["c"] - h, a, w["c"] + h, b] for a, b, _ in solids(w)]


def beside(rooms, w, o, side, reach=450):
    """開口の片側にある室（二重壁を見込んで reach まで探す）"""
    m = (o["u0"] + o["u1"]) / 2
    for d in range(10, reach, 20):
        v = w["c"] + side * (w["t"] / 2 + d)
        x, y = (m, v) if w["axis"] == "x" else (v, m)
        for i, r in enumerate(rooms):
            if r["floor"] == w["floor"] and any(q[0] <= x <= q[2] and q[1] <= y <= q[3] for q in r["rects"]):
                return i
    return None


def gap(a, b):
    """2 つの矩形が向き合う距離・向き合う長さ・方向。向き合わなければ None"""
    ox, oy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if oy > 0 and ox <= 0:
        return -ox, oy, "y"
    if ox > 0 and oy <= 0:
        return -oy, ox, "x"
    return None


def main(path):
    M = json.loads(Path(path).read_text(encoding="utf-8"))
    R, W, out = M["rooms"], M["walls"], []
    fls = sorted({r["floor"] for r in R})
    nm = lambda i: f"{R[i]['floor']} {R[i]['name']}"  # noqa: E731
    by = lambda role: [i for i, r in enumerate(R) if r.get("role") == role]  # noqa: E731
    ar = [sum(map(area, r["rects"])) for r in R]

    def ck(i, name, bad, info="", level="不合格"):
        out.append((i, name, level if bad else "合格", "; ".join(map(str, bad[:6])) if bad else info))

    # ---- 図として成り立つか
    bad = []
    for f in fls:
        qs = [(i, q) for i, r in enumerate(R) if r["floor"] == f for q in r["rects"]]
        bad += [f"{nm(i)}×{nm(j)}" for (i, a), (j, b) in combinations(qs, 2) if area(inter(a, b)) > 1e-4]
        bad += [f"{nm(i)}×壁 {w['axis']}{w['c']}" for w in W if w["floor"] == f for v in wall_rects(w) for i, q in qs if R[i].get("role") != "stair" and area(inter(q, v)) > 1e-4]
    ck("C01", "室どうし・室と壁が重ならない", bad)
    ck("C02", "開口が壁の中に収まる", [f"{w['floor']} {w['axis']}{w['c']} u{o['u0']}" for w in W for o in w["openings"] if o["u0"] < w["u0"] or o["u1"] > w["u1"]])
    # ---- 室
    ck("C03", "必要な室がそろう", [f"{k} {len(by(k))}/{n}" for k, n in NEED.items() if len(by(k)) < n], f"寝室 {len(by('bedroom')) + len(by('bedroom_main'))} 室")
    ck("C04", "トイレが各階にある", [f for f in fls if not any(R[i]["floor"] == f for i in by("toilet"))])
    bad = []
    for k, (lo, hi) in AREA.items():
        ids = by(k)
        vals = [("LDK 合計", sum(ar[i] for i in ids))] if k == "ldk" else [(nm(i), ar[i]) for i in ids]
        bad += [f"{n} {v:.1f}（目安 {lo}〜{hi}）" for n, v in vals if not lo <= v <= hi]
    ck("C05", "広さの目安（SPEC 4.1）", bad, level="注意")
    # ---- つながり
    E = {i: set() for i in range(len(R))}
    for i, j in combinations(range(len(R)), 2):
        if R[i]["floor"] == R[j]["floor"] and any(g and g[0] <= 1 and g[1] >= 600 for a in R[i]["rects"] for b in R[j]["rects"] for g in [gap(a, b)]):
            E[i].add(j), E[j].add(i)
    for w in W:
        for o in w["openings"]:
            if o["kind"] in ("door", "gap"):
                a, b = beside(R, w, o, -1), beside(R, w, o, 1)
                if a is not None and b is not None and a != b:
                    E[a].add(b), E[b].add(a)
    for i, j in combinations(by("stair"), 2):
        E[i].add(j), E[j].add(i)

    def dist(src, block=()):
        d, q = {i: 0 for i in src}, deque(src)
        while q:
            i = q.popleft()
            if i in block and i not in src:
                continue
            for j in E[i] - d.keys():
                d[j] = d[i] + 1
                q.append(j)
        return d
    beds = by("bedroom") + by("bedroom_main")
    closed = set(beds) | {i for k in ("toilet", "bath", "gym", "theater", "mech") for i in by(k)}
    d = dist(by("entrance"), closed)
    ck("C06", "玄関から全室へ、寝室・トイレ・浴室・ジムなどを通り抜けずに行ける", [nm(i) for i in range(len(R)) if i not in d])
    d = dist(by("laundry"))
    far = [nm(i) for k in ("wash", "bath") for i in by(k) if d.get(i, 9) > 2 or R[i]["floor"] != R[by("laundry")[0]]["floor"]] if by("laundry") else ["ランドリーなし"]
    ck("C07", "ランドリー・洗面・浴室が同じ階で近い（2 室先まで）", far)
    d = dist([i for i in by("ldk")])
    ck("C08", "LDK からランドリーへ近い（3 室先まで）", [nm(i) for i in by("laundry") if d.get(i, 9) > 3], level="注意")
    # ---- 音
    bad, warn = [], []
    for i in beds:
        for j in [j for k in NOISE for j in by(k)]:
            for a in R[i]["rects"]:
                for b in R[j]["rects"]:
                    if R[i]["floor"] != R[j]["floor"]:
                        if area(inter(a, b)) > .5:
                            bad.append(f"{nm(i)} と {nm(j)} が上下に重なる")
                        continue
                    g = gap(a, b)
                    if not g or g[0] > 600 or g[1] < 300:
                        continue
                    s0, s1 = (max(a[1], b[1]), min(a[3], b[3])) if g[2] == "y" else (max(a[0], b[0]), min(a[2], b[2]))
                    k = 0 if g[2] == "y" else 1
                    lo, hi = min(a[k + 2], b[k + 2]), max(a[k], b[k])
                    rc = sum(max(0, min(v, s1) - max(u, s0)) for w in W if w["type"] == "RC" and w["floor"] == R[i]["floor"] and w["axis"] == g[2]
                             and lo - 1 <= w["c"] <= hi + 1 for u, v, _ in solids(w))
                    (warn if rc >= s1 - s0 - 1 and g[0] >= 300 else bad).append(f"{nm(i)} と {nm(j)} が隣り合う")
    ck("C09", "寝室がジム・シアターと緩衝なしで接しない（上下も）", sorted(set(bad)))
    ck("C10", "RC＋独立の遮音層だけで隔てた寝室（遮音の計算を添える）", sorted(set(warn)), level="注意")
    # ---- 構造
    bad, low, info = [], [], []
    for f in fls:
        fa = M["floor_area_m2"][f]
        for ax in "xy":
            L = sum(b - a for w in W if w["type"] == "RC" and w["floor"] == f and w["axis"] == ax for a, b, m in solids(w) if b - a >= max(450, m))
            q = L / 10 / fa
            info.append(f"{f}{ax} {q:.1f}")
            (bad if q < 12 else low if q < 15 else []).append(f"{f}{ax} {q:.1f}")
    ck("C11", "壁量 12cm/m² 以上", bad, " / ".join(info))
    ck("C12", "壁量の目標 15cm/m² 以上", low, level="注意")
    lv, st = M["levels"], M["stair"]
    ck("C13", "階高 3,500 以下・最高高さ 10m 以下・天井高 2,800 程度",
       [t for t, ok in (("階高", lv["story_height"] <= 3500), ("高さ", lv["parapet_top"] <= 10000), ("天井高", lv["ceiling_height"] >= 2700)) if not ok])
    r, t = st["riser"], st["tread"]
    ck("C14", "階段（幅 1,200・550≦2R+T≦650・勾配 6/7 以下）",
       [n for n, ok in (("幅", st["flight_width"] >= 1200), ("2R+T", 550 <= 2 * r + t <= 650), ("勾配", r / t <= 6 / 7), ("高さ", abs(r * st["risers"] - lv["story_height"]) < 5)) if not ok])
    ck("C15", "廊下の幅 1,000 以上（主な経路は 1,100）", [f"{nm(i)} {min(min(q[2] - q[0], q[3] - q[1]) for q in R[i]['rects'])}" for i in by("corridor") if min(min(q[2] - q[0], q[3] - q[1]) for q in R[i]["rects"]) < 1000])
    # ---- 光
    win = {i: 0 for i in range(len(R))}
    for w in W:
        for o in w["openings"]:
            if o["kind"] == "window":
                for s in (-1, 1):
                    i = beside(R, w, o, s, 100)
                    if i is not None:
                        win[i] += (o["u1"] - o["u0"]) * (o["head"] - o["sill"]) / 1e6
    k = M.get("daylight_k", 3.0)
    grp = [by("ldk")] + [[i] for i in range(len(R)) if R[i].get("role") in HAB - {"ldk"}]
    v = [(nm(g[0]), sum(win[i] for i in g) * k / sum(ar[i] for i in g)) for g in grp if g]
    ck("C16", f"採光 1/7 以上（補正係数 {k}【仮定】。窓は枠寸法）", [f"{n} {x:.3f}" for n, x in v if x < 1 / 7], f"最小 {min(x for _, x in v):.3f}")
    # ---- 敷地
    if M.get("site") and M.get("building_area_m2"):
        s = M["site"]
        cov, far_ = M["building_area_m2"] / s["area_m2"] * 100, sum(M["floor_area_m2"].values()) / s["area_m2"] * 100
        ck("C17", "建蔽率・容積率（カーポート込み）", [t for t, x, m in (("建蔽率", cov, s["coverage_max_pct"]), ("容積率", far_, s["far_max_pct"])) if x > m], f"{cov:.1f}%・{far_:.1f}%")
    else:
        out.append(("C17", "建蔽率・容積率", "対象外", "site と building_area_m2 がない"))
    for i, name, lv_, info in out:
        print(f"[{lv_}] {i} {name}  {info}")
    ng = sum(x[2] == "不合格" for x in out)
    print(f"--- 不合格 {ng}・注意 {sum(x[2] == '注意' for x in out)}・合格 {sum(x[2] == '合格' for x in out)}")
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
