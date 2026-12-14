"""v7.0 各室のコンセントを「標準」の 2.5 倍に（たこ足配線の未然防止）。

標準＝内線規程 JEAC 8001 資料 3605-10（住宅のコンセント施設数・推奨・一般用）の個数。現行設計（v6.9）にはコンセントの定義がなかった。
座標・回路の割当は spec.yaml の `receptacles:`（固定値）。本モジュールは数量表・回路・配線量・配置規則の検査・工事費・負荷評価を導く。
間取りは v6.9 のまま（`building.layout` は変えない）。
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, box as sbox
from shapely.ops import nearest_points

import house_legal as HL


def cfg(h):
    return h.spec["receptacles"]


# ------------------------------------------------------------------ 標準と数量表
def _room_area(r):
    return (r.rect[2] - r.rect[0]) * (r.rect[3] - r.rect[1]) / 1e6


def std_class(h, r):
    """室 r の区分と標準個数（一般用）。表にない室は ("", 0)。"""
    c = cfg(h)
    A = _room_area(r)
    for cls, d in c["classes"].items():
        hit = (r.name in d.get("rooms", [])) or any(r.name.startswith(p) for p in d.get("prefix", []))
        if not hit:
            continue
        if A < d.get("min_area", 0) + 1e-9 and "min_area" in d:
            return "", 0
        if d["std"] == "band":
            for thr, n in c["bands_m2"]:
                if A <= thr + 1e-9:
                    return cls, n
            o = c["over20"]
            return cls, o["base"] + math.ceil((A - 20) / o["step_m2"] - 1e-9)
        return cls, d["std"]
    return "", 0


def std_table(h):
    out = []
    for r in h.rooms:
        cls, s = std_class(h, r)
        if s <= 0:
            continue
        out.append(dict(floor=r.floor, room=r.name, area=_room_area(r), cls=cls, std=s, n=math.ceil(2.5 * s - 1e-9)))
    return out


def items(h):
    c = cfg(h)
    return [dict(it, ports=c["ports_per_unit"]) for it in c["items"]]


def dedicated(h):
    return list(cfg(h)["dedicated"])


# ------------------------------------------------------------------ 回路
def circuits(h):
    c = cfg(h)
    its = sorted(items(h), key=lambda i: i["id"])
    wet_rooms = set(c["counter_rooms"])
    out, cnt = [], {"1F": 0, "2F": 0}
    for f in ("1F", "2F"):
        rows = [r for r in std_table(h) if r["floor"] == f]
        groups = c["circuit_groups"].get(f, [])
        done = set()
        for r in rows:
            if r["room"] in done:
                continue
            g = next((g for g in groups if r["room"] in g), None)
            if g:
                done.update(g)
                ids = [i["id"] for rn in g for i in its if i["floor"] == f and i["room"] == rn]      # 組の室の順（室内は ID 順）
                parts = [(g, ids)]
            else:
                done.add(r["room"])
                ids = [i["id"] for i in its if i["floor"] == f and i["room"] == r["room"]]
                k = math.ceil(len(ids) / c["circuit_max"])
                m = math.ceil(len(ids) / k)
                parts = [([r["room"]], ids[j * m:(j + 1) * m]) for j in range(k)]
            for rooms, ids_ in parts:
                cnt[f] += 1
                wet = any(x in wet_rooms for x in rooms)
                out.append(dict(id=f"C{f[0]}-{cnt[f]:02d}", floor=f, rooms=list(rooms), items=ids_,
                                breaker="ELB 20A 15mA" if wet else "MCB 20A", wet=wet))
    return out


def _l1(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def cable(h):
    """回路ごとの配線長（m）と電圧降下（V、15A 分布）。"""
    c = cfg(h)["cable"]
    by = {i["id"]: i for i in items(h)}
    slc2 = h.spec["wifi"]["riser"]["xy"]      # SL-C2（1F→2F スラブの通信スリーブ）
    out = []
    for ck in circuits(h):
        its = [by[i] for i in ck["items"]]
        first = its[0]["xy"]
        if ck["floor"] == "2F":
            d = _l1(c["panel_xy"], first)
        else:
            d = _l1(c["panel_xy"], slc2) + _l1(slc2, first)
        home = d / 1000 * c["detour"] + (c["ceiling_m"] - c["panel_z_m"]) + (c["story_m"] if ck["floor"] == "1F" else 0)
        chain = sum(_l1(a["xy"], b["xy"]) for a, b in zip(its, its[1:])) / 1000 * c["detour"] + (c["ceiling_m"] - its[0]["z"] / 1000) \
            + sum(abs(a["z"] - b["z"]) for a, b in zip(its, its[1:])) / 1000 + c["slack_m"] * len(its)
        vd = 2 * c["vd_current_a"] * (c["r_ohm_km"]["home"] * home + c["r_ohm_km"]["chain"] * chain / 2) / 1000
        out.append(dict(id=ck["id"], home_m=home, chain_m=chain, total_m=home + chain, vd_v=vd))
    return out


# ------------------------------------------------------------------ 配置規則の検査
def _geo(h, it):
    """item の辺・高さから (rect, 辺の座標, u の範囲, 外向き・内向きの単位ベクトル)。"""
    r = next(r for r in h.rooms if r.floor == it["floor"] and r.name == it["room"] and (r.rect[2] - r.rect[0]) * (r.rect[3] - r.rect[1]) > 1e6)
    x0, y0, x1, y1 = r.rect
    s = it["side"]
    if s == "S":
        return r.rect, y0, (x0, x1), (0, -1), "x"
    if s == "N":
        return r.rect, y1, (x0, x1), (0, 1), "x"
    if s == "W":
        return r.rect, x0, (y0, y1), (-1, 0), "y"
    return r.rect, x1, (y0, y1), (1, 0), "y"


def _perim(rect, it):
    x0, y0, x1, y1 = rect
    W, D = x1 - x0, y1 - y0
    x, y = it["xy"]
    s = it["side"]
    if s == "S":
        return x - x0
    if s == "E":
        return W + (y - y0)
    if s == "N":
        return W + D + (x1 - x)
    return 2 * W + D + (y1 - y)


def wet_points(h):
    out = []
    for w in cfg(h)["wet_points"]:
        for xy in w["xy"]:
            out.append((w["floor"], w["room"], tuple(xy)))
    return out


def _hatches(h):
    """[(階リスト, 矩形, ID, 室名)]: 床点検口（1F）・天井点検口（その矩形を含む同名の室の階）。"""
    ll = h.spec["long_life"]
    out = []
    for hh in ll["floor_hatches"]:
        out.append((["1F"], hh[2], hh[0], hh[1]))
    for hh in ll["ceiling_hatches"]:
        cx, cy = (hh[2][0] + hh[2][2]) / 2, (hh[2][1] + hh[2][3]) / 2
        fl = sorted({r.floor for r in h.rooms if r.name == hh[1] and r.rect[0] <= cx <= r.rect[2] and r.rect[1] <= cy <= r.rect[3]})
        out.append((fl, hh[2], hh[0], hh[1]))
    return out


def _sleeves(h):
    out = []
    for s in h.spec["wifi"]["sleeves"]:
        out.append((s["floor"], tuple(s["xy"])))
    for s in h.spec["mech_rooms"]["sleeves"]:
        out.append((s[6] if len(s) > 6 else "1F", tuple(s[2])))
    return out


def check(h):
    """B.1 の規則 1〜17。違反を「{ID}: 理由」の文字列で返す（空＝適合）。"""
    c = cfg(h)
    R = c["rules"]
    errs = []
    its = items(h)
    fur = []
    from furniture import items as fitems
    for f in fitems(h):
        fur.append(f)
    walls = {f: [(w, HL._wall_poly(w)) for w in h.walls if w.floor == f and w.cat in ("wall", "partition")] for f in h.floors}
    rc_walls = {f: [HL._wall_poly(w) for w in h.walls if w.floor == f and w.cat == "wall" and w.mat == "concrete"] for f in h.floors}
    swings = {f: [p for _, p, _, _ in HL.swing_polys(h, f)] for f in h.floors}
    hatches = _hatches(h)
    sleeves = _sleeves(h)
    mech = [e for e in h.spec["mech_rooms"]["equipment"] if e[5] < 2000]
    gym = [sbox(*e[1]) for e in h.equipment if e[2] >= 900]
    wets = wet_points(h)
    ps_rects = [p[2] for p in h.spec["long_life"]["ps"]]
    CW = c["casework"]
    seen_pos = {}
    for it in its:
        i, f, rm = it["id"], it["floor"], it["room"]
        x, y = it["xy"]
        z = it["z"]
        p = Point(x, y)
        mount = it.get("mount")

        def bad(msg):
            errs.append(f"{i}: {msg}")

        if z < 250:
            bad("床コンセント（z<250）")
        if mount:                                                     # 13 造作面
            m = CW.get(mount)
            if m is None or m["floor"] != f:
                bad("造作面の定義がない")
            else:
                if m["axis"] == "x":
                    ok = abs(y - m["y"]) < 1 and m["x"][0] <= x <= m["x"][1] and z == m["z"] and not (m.get("avoid_x") and m["avoid_x"][0] < x < m["avoid_x"][1])
                else:
                    ok = m["y"][0] <= y <= m["y"][1] and any(abs(x - xx) < 1 for xx in m["x"]) and z == m["z"]
                if not ok:
                    bad(f"造作面 {mount} の取付範囲の外")
            geo = None
        else:
            rect, face, (lo, hi), (nx, ny), ax = _geo(h, it)
            geo = rect
            u = x if ax == "x" else y
            fixed = y if ax == "x" else x
            if abs(fixed - face) > 1:
                bad("室の辺の上にない")
            out = (x + nx * 20, y + ny * 20)                          # 1 壁の上
            if not any(pl.contains(Point(out)) for w, pl in walls[f]):
                bad("壁がない（開放の境界）")
            if u < lo + R["corner"] or u > hi - R["corner"]:           # 2 隅
                bad(f"室の隅から {R['corner']} 未満")
            for w in h.walls:                                          # 3 開口
                if w.floor != f or w.axis != ax or w.cat not in ("wall", "partition"):
                    continue
                if abs(abs(w.c - face) - w.t / 2) >= 2:
                    continue
                for op in w.openings:
                    if op.floor != f:
                        continue
                    a0, a1 = op.u0 - R["opening"], op.u1 + R["opening"]
                    if op.kind == "door" and op.operation == "sliding":
                        W = op.u1 - op.u0
                        a0, a1 = op.u0 - W - R["opening"], op.u1 + W + R["opening"]
                    if a0 < u < a1:
                        if op.kind == "window" and z + R["window_below"] <= op.z0 - h.fl[f]:
                            continue
                        bad(f"開口 {op.label or op.name} の端から {R['opening']} 未満")
            pin = Point(x - nx * R["inset"], y - ny * R["inset"])      # 4 扉の軌跡
            if any(pin.buffer(R["swing_buffer"]).intersects(sp) for sp in swings[f]):
                bad("開き戸の軌跡に入る")
        for rt in ps_rects:                                           # 5 PS
            pr = sbox(*rt)
            d = pr.distance(p)
            if d < R["ps"] - 1e-9:
                q = nearest_points(pr, p)[0]
                seg = LineString([(x, y), (q.x, q.y)])
                if not any(seg.intersection(wp).length > 1 for wp in rc_walls[f]):
                    bad(f"PS から {R['ps']} 未満")
        for fl_, rt, hid, hroom in hatches:                           # 6 点検口（同じ室の点検口。壁を隔てた隣の室の点検口は対象外）
            if f in fl_ and hroom == rm and sbox(*rt).distance(p) < R["hatch"] - 1e-9:
                bad(f"点検口 {hid} から {R['hatch']} 未満")
        for sf, sxy in sleeves:                                       # 7 スリーブ
            if sf == f and math.hypot(sxy[0] - x, sxy[1] - y) < R["sleeve"] - 1e-9:
                bad(f"スリーブから {R['sleeve']} 未満")
        if not mount:
            for fu in fur:                                            # 8 家具
                if fu.floor != f or fu.base == "ceiling":
                    continue
                zb = fu.z0 - h.fl[f]
                if zb >= 2000 or fu.poly().distance(p) > R["furniture"]:
                    continue
                top = zb + fu.h
                if fu.h >= R["tall_h"] or fu.kind == "ps" or top >= 2000:
                    bad(f"背の高い家具 {fu.id} の裏")
                elif z == 250 and zb < R["low_bottom"] and fu.id not in c["anchor_ok"]:
                    bad(f"低い家具 {fu.id} の背（FL+250）")
                elif z == 1100 and top > R["top_max_1100"]:
                    bad(f"家具 {fu.id} の天板（>{R['top_max_1100']}）の裏（FL+1,100）")
            if f == "2F":
                for e in mech:                                        # 9 機械室の機器
                    if sbox(*e[3]).distance(p) <= R["furniture"]:
                        bad(f"機械室の機器 {e[0]} の裏")
            if f == "1F":
                for g in gym:                                         # 10 ジム機器
                    if g.distance(p) <= R["furniture"]:
                        bad("ジム機器の裏")
        for wf, wr, wxy in wets:                                      # 11 水栓
            if wf == f and wr == rm and math.hypot(wxy[0] - x, wxy[1] - y) < R["wet"] - 1e-9:
                bad(f"水栓から {R['wet']} 未満")
        if not mount and geo is not None:                             # 12 間隔
            pp = _perim(geo, it)
            P = 2 * ((geo[2] - geo[0]) + (geo[3] - geo[1]))
            for j in its:
                if j["id"] >= i or j["floor"] != f or j["room"] != rm or j.get("mount") or j["z"] != z:
                    continue
                qq = _perim(geo, j)
                d = abs(pp - qq)
                d = min(d, P - d)
                if d < R["spacing_same_z"] - 1e-9:
                    bad(f"{j['id']} と同じ高さで {R['spacing_same_z']} 未満")
            seen_pos.setdefault((f, rm, round(pp)), []).append(i)
    for k, v in seen_pos.items():
        if len(v) > 2:
            errs.append(f"{v[0]}: 同じ位置に {len(v)} 個")
    # 14 数量
    n = {}
    for it in its:
        n[(it["floor"], it["room"])] = n.get((it["floor"], it["room"]), 0) + 1
    for r in std_table(h):
        if n.get((r["floor"], r["room"]), 0) != r["n"]:
            errs.append(f"{r['floor']} {r['room']}: 個数 {n.get((r['floor'], r['room']), 0)} ≠ {r['n']}")
    for k in n:
        if not any(r["floor"] == k[0] and r["room"] == k[1] for r in std_table(h)):
            errs.append(f"{k[0]} {k[1]}: 表にない室にコンセント")
    # 15 家具の起点
    for a in c["anchors"]:
        ds = [math.hypot(i["xy"][0] - a["xy"][0], i["xy"][1] - a["xy"][1]) for i in its if i["floor"] == a["floor"] and i["room"] == a["room"]]
        if not ds or min(ds) > R["anchor_max"]:
            errs.append(f"{a['floor']} {a['room']}: 起点「{a['name']}」から {R['anchor_max']} 以内に 2 口以上がない")
    # 16 LAN 口の隣
    for o in lan_neighbors(h):
        if o["dist"] > R["lan_max"]:
            errs.append(f"{o['id']}: LAN 口 {o['lan']} の {R['lan_max']} 以内に電源がない")
    return errs


def anchor_dists(h):
    c = cfg(h)
    its = items(h)
    out = []
    for a in c["anchors"]:
        ds = [math.hypot(i["xy"][0] - a["xy"][0], i["xy"][1] - a["xy"][1]) for i in its if i["floor"] == a["floor"] and i["room"] == a["room"]]
        out.append(min(ds))
    return out


def lan_neighbors(h):
    """電源の隣接規則の対象の LAN 口（z≦1100・lan_exempt 以外）と同じ室の最も近い電源との距離。"""
    c = cfg(h)
    its = items(h)
    out = []
    for o in h.spec["wifi"]["lan_outlets"]:
        if o["id"] in c["lan_exempt"] or o["z"] > 1100:
            continue
        ds = [math.hypot(i["xy"][0] - o["xy"][0], i["xy"][1] - o["xy"][1]) for i in its if i["floor"] == o["floor"] and i["room"] == o["room"]]
        out.append(dict(id=o["id"], lan=o["id"], dist=min(ds) if ds else 1e9))
    return out


# ------------------------------------------------------------------ 集計・工事費・負荷
def _wall_kind(h, it):
    if it.get("mount"):
        return "casework"
    _, _, _, (nx, ny), _ = _geo(h, it)
    out = Point(it["xy"][0] + nx * 20, it["xy"][1] + ny * 20)
    mats = {w.mat for w in h.walls if w.floor == it["floor"] and w.cat in ("wall", "partition") and HL._wall_poly(w).contains(out)}
    return "rc" if "concrete" in mats else "lgs"


def totals(h):
    its = items(h)
    st = std_table(h)
    ded = dedicated(h)
    cb = cable(h)
    kinds = [_wall_kind(h, i) for i in its]
    return dict(std=sum(r["std"] for r in st), n=len(its), ports=sum(i["ports"] for i in its),
                n_1F=sum(1 for i in its if i["floor"] == "1F"), n_2F=sum(1 for i in its if i["floor"] == "2F"),
                ded=len(ded), ded_circuits=sum(d["circuits"] for d in ded),
                circuits=len(circuits(h)), wet_circuits=sum(1 for c in circuits(h) if c["wet"]),
                cable_m=sum(r["total_m"] for r in cb), home_m=sum(r["home_m"] for r in cb), chain_m=sum(r["chain_m"] for r in cb),
                vd_max=max(r["vd_v"] for r in cb), vd_max_id=max(cb, key=lambda r: r["vd_v"])["id"],
                rc=kinds.count("rc"), lgs=kinds.count("lgs"), casework=kinds.count("casework"))


def cost(h):
    c = cfg(h)["cost_unit_yen"]
    t = totals(h)
    inst = t["rc"] * c["rc"] + t["lgs"] * c["lgs"] + t["casework"] * c["casework"]
    std_inst = inst * t["std"] / t["n"]
    std_circuits = sum(_std_circuit_count(h, r) for r in std_table(h))
    d_inst = inst - std_inst
    d_circ = (t["circuits"] - std_circuits) * c["circuit"]
    return dict(general=inst, std=std_inst, d_fixture=d_inst, std_circuits=std_circuits, d_circuit=d_circ, panel=c["panel_up"],
                total=d_inst + d_circ + c["panel_up"], gross=inst + t["circuits"] * c["circuit"] + c["panel_up"])


def _std_circuit_count(h, r):
    """標準の個数に同じ規則を当てた回路数（室ごと。小さい室の組は 1 回路にまとめる）の室ごとの寄与。組の 2 室目以降は 0。"""
    c = cfg(h)
    g = next((g for g in c["circuit_groups"].get(r["floor"], []) if r["room"] in g), None)
    if g:
        return 1 if g[0] == r["room"] else 0
    return math.ceil(r["std"] / c["circuit_max"])


def load_eval(h):
    import lifeline_sim as LS
    t = totals(h)
    ci = LS.contract_info()
    return dict(installed_va=t["n"] * 150, std_va=t["std"] * 150, std=t["std"], n=t["n"], standby_w=0.0,
                simultaneous_kw=ci["simultaneous_kw"], kva=ci["kva"], amp_200v=ci["amp_200v"])
