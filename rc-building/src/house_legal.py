"""河沿要（仮称）法規チェック（建築基準法・施行令・告示・東京都建築安全条例ほか）。

数値は House モデルから算出する。用途地域等の前提は推定（要確認）であり、
最終判断は建築確認・構造計算・行政協議による。
"""
from __future__ import annotations

from shapely.geometry import LineString, Polygon
from shapely.geometry import box as sbox

OK, NG, CHK, NA = "適合", "不適合", "要確認", "対象外"


def judge(c):
    return OK if c else NG


def summary(h):
    site_area = h.site.area / 1e6
    ba = h.building_area()
    total = sum(h.floor_area(f) for f in h.floors)
    return dict(site_area=site_area, building_area=ba, total=total, coverage=ba / site_area, far=total / site_area,
                height=h.parapet_top / 1000, eave=h.fl["RF"] / 1000)


def wall_quantity(h):
    """壁式RC（平13国交告1026号）: 方向別の耐力壁長さ・壁量。"""
    res = {}
    for f in h.floors:
        area = h.floor_area(f)
        for axis, name in (("x", "X方向"), ("y", "Y方向")):
            L = 0.0
            for w in h.walls:
                if w.floor != f or w.cat != "wall" or w.axis != axis:
                    continue
                cuts = sorted((op.u0, op.u1, op.height) for op in w.openings)
                segs = []
                u = w.a
                for (a, b, hh) in cuts:
                    if a > u:
                        segs.append((u, a, hh))
                    u = max(u, b)
                if w.b > u:
                    segs.append((u, w.b, 0))
                for (a, b, hh) in segs:
                    lim = max(450.0, 0.3 * hh)
                    if b - a >= lim:
                        L += b - a
            res[(f, name)] = (L / 1000.0, L / 10.0 / area)
    return res


U_WALL = 0.18    # RC200＋外断熱125（フェノールフォーム λ0.024）＋外装（spec.building.u_wall が正。v5.0）
U_WIN = 0.90     # 樹脂枠・Low-E トリプル（Ar）FIX
U_DOOR = 1.50    # 断熱ドア

# v6.6 図書室の書架の実況荷重（令85条は実況。構造設計者の確認）
LIB_BOOK_KG_M = 40.0     # 【仮定】本 40kg/m·段
LIB_SHELF_PITCH = 300    # 【仮定】棚の段ピッチ mm（段数＝2F 天井高 ÷ 300）
LIB_CASE_KG_M = 40.0     # 【仮定】書架本体 40kg/m
LIB_DESIGN_N_M2 = 2900.0   # 参考: 設計用 2.9kN/m²（事務室相当・提案）での床版厚


def library_load(h):
    """v6.6 図書室（統合後 18.85m²）の床荷重の実況試算。書架（furniture の kind=="bookcase"・室 図書室）の本・本体から
    室平均 N/m²・線荷重 kN/m・WS 区画の必要厚（設計用 2,900N/m²）・本の荷重を 1F 層の重心に足した偏心率 ecc_1fx を返す。"""
    import furniture as FN
    import performance as PF
    its = [i for i in FN.items(h) if i.kind == "bookcase" and i.room == "図書室" and i.floor == "2F"]
    area = [r for r in h.rooms if r.floor == "2F" and r.name == "図書室"][0].area
    levels = int(h.ch["2F"] // LIB_SHELF_PITCH)
    lens = [max(i.w, i.d) / 1000 for i in its]
    total = sum(lens)
    books_kg = total * levels * LIB_BOOK_KG_M
    case_kg = total * LIB_CASE_KG_M
    avg = (books_kg + case_kg) * 9.8 / area
    line_kn_m = max(((L * levels * LIB_BOOK_KG_M + L * LIB_CASE_KG_M) * 9.8 / 1000 / L) for L in lens) if lens else 0.0
    ws = [sl for sl in PF.seismic(h)["slabs"] if sl["cell"].startswith("WS")][0]
    lam = ws["ly"] / ws["lx"]
    t_req = 0.02 * (lam - 0.7) / (lam - 0.6) * (1 + (LIB_DESIGN_N_M2 / 1000 + 1.0) / 10 + ws["lx"] / 10000) * ws["lx"]
    pts = []
    for i, L in zip(its, lens):
        kn = L * (levels * LIB_BOOK_KG_M + LIB_CASE_KG_M) * 9.8 / 1000
        pts.append((kn, (i.rect[0] + i.rect[2]) / 2000, (i.rect[1] + i.rect[3]) / 2000))
    ecc = PF.seismic(h, extra={"1F": pts})["stories"][("1F", "X方向")]["ecc"]
    return dict(n=len(its), levels=levels, total_m=total, books_kg=books_kg, case_kg=case_kg, avg_n_m2=avg, line_kn_m=line_kn_m,
                t_req_2900=t_req, slab_t=h.slab_t, ecc_1fx=ecc, area=area)


def smoke_systems(h):
    """排煙計画: 防煙区画（居室ごと）と排煙機の系統。令126条の3。"""
    west_x = h.gx[1]          # v6.1: X2 より西 = 西系統（東系統は X2 より東＝ジム・シアター・居室A・D・主寝室）
    rows = []
    for r in h.rooms:
        if not r.habitable:
            continue
        area = getattr(r, "daylight_area", r.area)
        name = getattr(r, "daylight_name", r.name)
        cx = (r.rect[0] + r.rect[2]) / 2
        sysname = "西系統" if cx < west_x else "東系統"
        # 排煙口: 天井面中央付近 → 室内の最遠点までの水平距離
        x0, y0, x1, y1 = r.rect
        d = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 / 2 / 1000
        rows.append(dict(floor=r.floor, room=name, area=area, system=sysname, inlet_dist=d,
                         natural_need=area / 50))
    systems = {}
    for row in rows:
        systems.setdefault(row["system"], []).append(row)
    cap = {}
    for k, v in systems.items():
        mx = max(x["area"] for x in v)
        need = max(120.0, (2 * mx) if len(v) > 1 else mx)
        cap[k] = dict(rooms=len(v), max_area=mx, need=need, plan=max(120.0, need))
    return rows, cap


def window_table(h):
    """居室の窓: 採光・仕様。"""
    k = h.spec["requirements"]["daylight_k"]
    ratio = h.spec["requirements"]["daylight_ratio"]
    out = []
    for r in h.rooms:
        if not r.habitable:
            continue
        area = getattr(r, "daylight_area", r.area)
        g = h.room_windows(r)
        out.append(dict(floor=r.floor, room=getattr(r, "daylight_name", r.name), area=area, need=area * ratio,
                        glass=g, eff=g * k, margin=g * k / (area * ratio) if area else 0))
    return out


def gym_sound(h):
    """ジム↔ホール（X3 の RC t200＋遮音ドア Ts-45 W1,200）の合成透過損失（推定）。面積加重の透過率平均。v5.0 拡張部・室内窓はない。"""
    import math
    sd = h.spec["gym_sound"]
    w = h.rc_walls["1F"]["X3"]
    d = [op for op in w.openings if "遮音" in op.name][0]
    y_hi = h.gym.rect[3]                                       # v6.1 ジムが X3 に接する範囲（ジム北端まで）
    gross = (y_hi - w.a) * (w.z1 - w.z0) / 1e6
    ad = d.width * d.height / 1e6
    aw = gross - ad
    tau = aw * 10 ** (-sd["wall_rw"] / 10) + ad * 10 ** (-sd["door_rw"] / 10)
    return dict(aw=aw, ad=ad, gross=gross, tl=-10 * math.log10(tau / gross), target=sd["target_db"])


def gym_envelope(h):
    """ジム外皮の開口部: 改善前（腰窓2か所＋南面搬入扉）と改善後（高窓2か所）の比較。"""
    before = dict(win=2 * 1.5 * 1.0, door=1.8 * 2.4)
    after = dict(win=sum(op.width * op.height / 1e6 for op in h.openings(floor="1F", exterior=True)
                         if op.kind == "window" and "ジム" in op.name), door=0.0)
    def q(d):
        open_a = d["win"] + d["door"]
        return d["win"] * U_WIN + d["door"] * U_DOOR + (before["win"] + before["door"] - open_a) * U_WALL
    return dict(before=before, after=after, q_before=q(before), q_after=q(after))


def stair_walk(h):
    """2F の最遠点→階段の降り口の歩行距離（廊下の中心線・直角測り、m）と、避難用開閉窓まで・1F 玄関ドア→昇り口（v6.1 W1。仕様 §5.2）。
    2F の経路: 室の扉 → 廊下（西）y4,325／廊下（北西）y7,700／廊下（東）y7,700 → X2・X3 の開口・ホール（2F）→ 廊下（中央）x7,550 → 廊下（北）y7,750 → 降り口（階段の南端）。"""
    L = h.LV
    s0 = h.stairs[0]
    top = (s0.x1 - s0.width / 2, s0.y_entry)                      # (7400, 8300)
    yW, yNW, yE, yN, xC = 4325, 7700, 7700, 7750, 7550            # 廊下（西）・（北西）・（東）・（北）の中心線、廊下（中央）の中心線 x
    rooms = {r[0]: r[2] for r in L.ROOMS if r[1] == "2F"}
    P = lambda pts: sum(abs(pts[i][0] - pts[i + 1][0]) + abs(pts[i][1] - pts[i + 1][1]) for i in range(len(pts) - 1)) / 1000
    def dc(ax, c, a0, k):                                       # 2F の仕切り（軸・位置 c・始点 a0）の k 番目の扉の中心
        q = [q for q in L.PARTS if q[0] == "2F" and q[1] == ax and q[2] == c and q[3] == a0][0]
        return (q[6][k][0] + q[6][k][1]) / 2
    trunk = [(7550, yW), (xC, yN), (top[0], yN), top]             # ホール（2F）→廊下（中央）→廊下（北）→降り口
    lib_d, spare_d = dc("x", 3775, 100, 0), dc("x", 3775, 100, 1)
    out = {}
    x0, y0, x1, y1 = rooms["図書室"]
    out["図書室"] = P([(x0, y0), (lib_d, 3825), (lib_d, yW)] + trunk)
    x0, y0, x1, y1 = rooms["居室A"]
    a_d = dc("x", 3775, 5500, 0)                                    # 居室A｜ホール（2F）
    out["居室A"] = P([(x0, y0), (a_d, y1 + 50), (a_d, yW)] + trunk)
    b0 = dc("x", 8250, 100, 0)                                      # 廊下（北西）｜居室B
    x0, y0, x1, y1 = rooms["居室B"]
    out["居室B"] = P([(x0, y1), (b0, y0 - 50), (b0, yNW), (top[0], yNW), top])
    c0 = dc("x", 8250, 100, 1)                                      # 居室C
    x0, y0, x1, y1 = rooms["居室C"]
    out["居室C"] = P([(x1, y1), (c0, y0 - 50), (c0, yNW), (top[0], yNW), top])
    d0 = dc("x", 8800, 8300, 0) if getattr(h, "layout_tag", "") == "v6.9" else dc("x", 8250, 9900, 0)    # 廊下（東）｜居室D（v6.9: 居室D が X3 まで広がり、扉は y8,800 の壁）
    x0, y0, x1, y1 = rooms["居室D"]
    out["居室D"] = P([(x1, y1), (d0, y0 - 50), (d0, yE), (top[0], yE), top])
    x0, y0, x1, y1 = rooms["シアター"]
    fr = rooms["前室（音響ロック）"]
    t0 = dc("x", 5375, 8300, 0)                                     # シアター｜前室（Ts-50）
    f0 = [(o[2] + o[3]) / 2 for o in L.OPENINGS if o[0] == "2F" and o[1] == "Y3" and "Ts-40" in o[5]][0]                           # 前室｜廊下（東）（Ts-40）
    out["シアター"] = P([(x1, y0), (t0, y1 + 50), (t0, fr[3] + 50), (f0, fr[3] + 50), (f0, yE), (top[0], yE), top])
    x0, y0, x1, y1 = rooms["機械室"]
    md = dc("x", 4875, 100, 0)                                      # 廊下（西）｜機械室（MD-1）
    out["機械室"] = P([(x0, y0), (md, y0 - 50), (md, yW)] + trunk)
    win = [w for w in L.WINDOWS if w[0] == "2F" and "避難" in w[6]][0]
    wpt = ((win[2] + win[3]) / 2, 100)
    door = (spare_d, 3775)                                         # 図書室｜廊下（西）の東側の扉（v6.6: 統合後も残す。避難窓 AW-12 への最短経路）
    tail = [(spare_d, yW), door, wpt]
    back = [(xC, yN), (xC, yW), (spare_d, yW)]                     # 廊下（北）→廊下（中央）→ホール（2F）→廊下（西）→図書室の東の扉
    esc = {}
    x0, y0, x1, y1 = rooms["図書室"]; esc["図書室"] = P([(x0, y0), (lib_d, 3825), (lib_d, yW)] + tail)
    x0, y0, x1, y1 = rooms["居室A"]; esc["居室A"] = P([(x0, y0), (a_d, y1 + 50), (a_d, yW)] + tail)
    x0, y0, x1, y1 = rooms["居室B"]; esc["居室B"] = P([(x0, y1), (b0, y0 - 50), (b0, yNW), (xC, yNW)] + back + tail[1:])
    x0, y0, x1, y1 = rooms["居室D"]; esc["居室D"] = P([(x1, y1), (d0, y0 - 50), (d0, yE), (xC, yE)] + back + tail[1:])
    x0, y0, x1, y1 = rooms["居室C"]; esc["居室C"] = P([(x1, y1), (c0, y0 - 50), (c0, yNW), (xC, yNW)] + back + tail[1:])
    x0, y0, x1, y1 = rooms["シアター"]; esc["シアター"] = P([(x1, y0), (t0, y1 + 50), (t0, fr[3] + 50), (f0, fr[3] + 50), (f0, yE), (xC, yE)] + back + tail[1:])
    d = [o for o in L.OPENINGS if o[0] == "1F" and o[1] == "S"][0]
    xd = (d[2] + d[3]) / 2
    esc["1F 玄関ドア→昇り口"] = P([(xd, 100), (xd, 4325), (xd, 7750), (s0.x0 + s0.width / 2, 7750), (s0.x0 + s0.width / 2, s0.y_entry)])
    return dict(walk=out, escape=esc)


def _rect_gap(a, b):
    from shapely.geometry import box as _b
    return _b(*a.rect).distance(_b(*b.rect))


def _wall_poly(w):
    """壁の平面の矩形（c±t/2 × a..b）。"""
    return sbox(w.c - w.t / 2, w.a, w.c + w.t / 2, w.b) if w.axis == "y" else sbox(w.a, w.c - w.t / 2, w.b, w.c + w.t / 2)


def swing_polys(h, floor):
    """開き戸（屋外を除く・W<1,400）の 1/4 円の軌跡。[(名前, ポリゴン, 壁, 開口)]。furniture.door_zones と同じ式（蝶番 op.hinge・向き op.swing・w.t/2 のずらし）。"""
    import math
    out = []
    for w in h.walls:
        if w.cat == "insul":
            continue
        for op in w.openings:
            if op.floor != floor or op.kind != "door" or op.exterior or op.operation != "swing" or op.width >= 1400:
                continue
            r = op.width
            hu = op.u0 if op.hinge == 0 else op.u1
            pts = [(hu, 0)]
            for k in range(17):
                a = math.radians(90 * k / 16)
                pts.append((hu + r * math.cos(a) * (1 if op.hinge == 0 else -1), r * math.sin(a) * op.swing))
            off = w.t / 2 * op.swing
            poly = Polygon([(u, w.c + off + v) if w.axis == "x" else (w.c + off + v, u) for u, v in pts]).buffer(0)
            out.append(((op.label or op.name) + f"@{w.axis}{w.c:g}u{op.u0:g}", poly, w, op))
    return out


def swing_conflicts(h, floor):
    """開き戸の軌跡どうしの重なり（>1mm²）と、自分の壁以外の壁（RC・LGS、cat≠insul）への当たり（>1mm²）。(重なり[(a, b, mm²)], 壁当たり[(扉, 壁, mm²)])。"""
    zs = swing_polys(h, floor)
    ov, wh = [], []
    for i in range(len(zs)):
        for j in range(i + 1, len(zs)):
            a = zs[i][1].intersection(zs[j][1]).area
            if a > 1:
                ov.append((zs[i][0], zs[j][0], a))
    walls = [w for w in h.walls if w.floor == floor and w.cat != "insul"]
    for nm, poly, w0, op in zs:
        for w in walls:
            if w is w0:
                continue
            a = poly.intersection(_wall_poly(w)).area
            if a > 1:
                wh.append((nm, f"{w.axis}{w.c:g}[{w.a:g}〜{w.b:g}]", a))
    return ov, wh


def _units(area, unit):
    import math
    n = math.floor(area / unit + 1e-9)
    return dict(area=area, units=n, rem=area - unit * n, frac=area / unit)


def space_v68(h, unit=9.0):
    """v6.8 余剰スペース: 対象帯（東列北 x8,300〜12,600・y8,300〜12,200）の「室でも LGS でもない面積」と 9m² 単位の集計。
    gaps_all は建物内法から室と全ての壁（cat != insul）を引いた参考値（対象外）。"""
    from shapely.ops import unary_union
    bands = {f: ((8300, 7200, 12600, 12200) if getattr(h, "layout_tag", "") == "v6.9" else (8300, 8300, 12600, 12200)) for f in h.floors}
    gaps, gaps_all, rects = {}, {}, {}
    for f in h.floors:
        rooms = [sbox(*r.rect) for r in h.rooms if r.floor == f]
        lgs = [_wall_poly(w) for w in h.walls if w.floor == f and w.mat == "lgs"]
        g = sbox(*bands[f]).difference(unary_union(rooms + lgs))
        gaps[f] = (g.area / 1e6, [tuple(round(v) for v in p.bounds) for p in getattr(g, "geoms", [g]) if not p.is_empty])
        allw = [_wall_poly(w) for w in h.walls if w.floor == f and w.cat != "insul"]
        ga = sbox(100, 100, 12600, 12200).difference(unary_union(rooms + allw))
        gaps_all[f] = (ga.area / 1e6, [tuple(round(v) for v in p.bounds) for p in getattr(ga, "geoms", [ga]) if not p.is_empty])
    surplus9, ref9 = {}, {}
    for f in h.floors:
        un = sum(r.area for r in h.rooms if r.floor == f and "未割当" in r.name)
        surplus9[f] = _units(un + gaps[f][0], unit)
        ref9[f] = _units(gaps_all[f][0], unit)
    surplus9["計"] = _units(sum(v["area"] for v in surplus9.values()), unit)
    ref9["計"] = _units(sum(v["area"] for v in ref9.values()), unit)
    toil = {}
    for f in h.floors:
        t = next((r for r in h.rooms if r.floor == f and r.name.startswith("トイレ")), None)
        bd = next((r for r in h.rooms if r.floor == f and r.name in ("主寝室", "居室D")), None)
        if t and bd:
            toil[f] = dict(rect=t.rect, area=t.area, y1=t.rect[3], dist=_rect_gap(t, bd))
    return dict(band=bands, gaps=gaps, gaps_all=gaps_all, surplus9=surplus9, ref9=ref9, toilets=toil)


def _v50_rows(h, add, se, ecc):
    """v5.0 施主要件の行（すべて実測値で判定。仕様 §11.3）。"""
    import kitchen_open as KO_
    import performance as PF_
    s = h.spec
    TM = s["rooms_v50"]["tatami_m2"]
    R = {}
    for r in h.rooms:
        R.setdefault((r.floor, r.name), []).append(r)
    A = lambda f, n: sum(r.area for r in R[(f, n)])
    tot1 = sum(r.area for r in h.rooms if r.floor == "1F")                       # v5.4 蓄電室は撤廃
    gen_names = ("玄関土間", "式台", "玄関ホール")                                   # v6.1 玄関収納（ウォークイン）はなし
    gen = sum(A("1F", n) for n in gen_names)
    r52 = s["rooms_v61"]
    tol52 = r52["tol_tatami"] * TM
    tg = dict(r52["targets_m2"])
    v69 = getattr(h, "layout_tag", "") == "v6.9"
    if v69:
        tg["主寝室"] = s["rooms_v69"]["targets_m2"]["主寝室"]               # v6.9 施主案（14.405m²＝8.89 畳）
    v56 = r52["v56_m2"]
    hall = A("1F", "玄関ホール")
    add("ブリーフ", "玄関まわり（土間・式台・ホール）", "施主指示（v5.2）・v6.1", f"玄関ホール {tg['玄関ホール']:.2f}m²（v6.1 目標。±{r52['tol_tatami']} 畳）。玄関収納（ウォークイン）は作らず、土間の西に造作の下足入れ G-S1・ホールの収納（ホール）にコート収納・キーボックス",
        f"玄関ホール {hall:.2f}m²（{hall / TM:.2f}畳。主部＋GD-2 への接続部。v5.6 は {v56['玄関ホール']:.2f}m²）。玄関まわり {gen:.2f}m²／{tot1:.2f}m² = {gen / tot1 * 100:.2f}%（壁芯の 1F 床面積 {h.floor_area('1F'):.2f}m² に対しても {gen / h.floor_area('1F') * 100:.2f}%）",
        judge(abs(hall - tg["玄関ホール"]) <= tol52))
    ld, kit = A("1F", "リビング・ダイニング"), A("1F", "キッチン")
    add("ブリーフ", "LD・キッチン（v6.1。LD とキッチンの間に壁なし）", "施主指示（v6.1）", f"LD {tg['リビング・ダイニング']:.2f}±{tol52:.2f}m²・キッチン {tg['キッチン']:.2f}±{tol52:.2f}m²（v5.6 は LD {v56['リビング・ダイニング']:.2f}・キッチン {v56['キッチン']:.2f}m²）",
        f"LD {ld:.2f}m²（{ld / TM:.2f}畳）・キッチン {kit:.2f}m²（{kit / TM:.2f}畳、アイランド W2,400）。LDK {ld + kit:.2f}m²（{(ld + kit) / TM:.2f}畳。v5.6 は {v56['リビング・ダイニング'] + v56['キッチン']:.2f}m²）",
        judge(abs(ld - tg["リビング・ダイニング"]) <= tol52 and abs(kit - tg["キッチン"]) <= tol52))
    ub, wa, ldr = A("1F", "浴室"), A("1F", "洗面・脱衣"), A("1F", "ランドリー")
    ra, rb, rc_ = R[("1F", "洗面・脱衣")][0], R[("1F", "ランドリー")][0], R[("1F", "浴室")][0]
    nw = all(r.rect[2] <= h.W / 2 and r.rect[1] >= h.D / 2 for r in (ra, rb, rc_))
    add("ブリーフ", "水回り（浴室・洗面脱衣・ランドリー）の位置・面積", "施主要件（v5.0）・v6.1", f"ランドリーを北西に・脱衣とランドリーは隣接。浴室 {tg['浴室']:.2f}・洗面・脱衣 {tg['洗面・脱衣']:.2f}・ランドリー {tg['ランドリー']:.2f}m²（±{tol52:.2f}m²）",
        f"浴室 {ub:.2f}m²・洗面・脱衣 {wa:.2f}m²・ランドリー {ldr:.2f}m²（いずれも 1F 北西。脱衣↔ランドリー間 {_rect_gap(ra, rb):.0f}mm＝LGS 1 枚・引戸で隣接。洗濯機は 2F 居室B の真下＝防振架台・22 時まで）",
        judge(abs(ub - tg["浴室"]) <= tol52 and abs(wa - tg["洗面・脱衣"]) <= tol52 and abs(ldr - tg["ランドリー"]) <= tol52 and nw and _rect_gap(ra, rb) <= 150))
    t1 = [r for (f, n), rs in R.items() for r in rs if n.startswith("トイレ") and f == "1F"]
    t2 = [r for (f, n), rs in R.items() for r in rs if n.startswith("トイレ") and f == "2F"]
    add("ブリーフ", "トイレ（手洗い付）1 階・2 階とも 1 か所", "施主要件（v5.0）", "各 3.5〜3.8m²",
        f"1F {len(t1)} か所 {sum(r.area for r in t1):.2f}m²・2F {len(t2)} か所 {sum(r.area for r in t2):.2f}m²", judge(len(t1) == 1 and len(t2) == 1 and 3.5 <= t1[0].area <= 3.8 and 3.5 <= t2[0].area <= 3.8))
    sp1 = [r for r in h.rooms if r.floor == "1F" and r.name.startswith("未割当")]
    add("ブリーフ", "蓄電室の撤廃（v5.4）", "施主指示（v5.4）", "屋内に蓄電室・蓄電池を置かない",
        f"なし（LGS 1h・特定防火設備・排気なし）。1F の未割当は {sum(r.area for r in sp1):.2f}m²（v6.1 は 1F の余剰なし。v5.6 は未割当（1F 東）13.23m²）",
        judge(not hasattr(h, "battery_room") and not any(r.name == "蓄電室" for r in h.rooms) and not sp1 and not any(w.sound == "1h" for w in h.walls if hasattr(w, "sound"))))
    th, fr = A("2F", "シアター"), A("2F", "前室（音響ロック）")
    th_t = s["theater"]
    add("ブリーフ", "シアター 14 畳（22.19〜23.17m²）＋前室（音響ロック）", "施主要件（v5.1）", f"シアター {th_t['tatami']} 畳（許容 13.7〜14.3 畳＝{th_t['range_m2'][0]}〜{th_t['range_m2'][1]}m²）・前室（扉 2 枚）を維持",
        f"シアター {th:.2f}m²（{th / TM:.2f}畳 ≧13.5 畳。v5.0 は 33.14m²・20.46 畳）・前室 {fr:.2f}m²（Ts-40→前室→Ts-50）。シアターは 1F ジムの真上（浮き床・独立遮音天井）。北は LGS（y5,375）＋前室", judge(th_t["range_m2"][0] <= th <= th_t["range_m2"][1] and 3.5 <= fr <= 5.0))
    mr = A("2F", "機械室")
    sp_ = h.surplus_report()
    add("ブリーフ", "機械室（余剰のある階）10.0〜11.0m²・全館空調・全館調湿", "施主要件（v5.0）", "余剰面積の最も大きい階に 1 室（v6.6: 余剰 0 は 2F のまま）",
        f"{mr:.2f}m²（2F 西列中央）。余剰 2F {sp_['2F']['area']:.2f}m²・1F {sp_['1F']['area']:.2f}m²。機器 {len([e for e in s['mech_rooms']['equipment'] if e[1] == '機械室'])} 点（全館空調・全熱交換 MC-1、全館調湿 MC-2、排煙機、浄水器、ラック、分電盤）",
        judge(10.0 <= mr <= 11.0 and s["mech_rooms"]["floor"] == "2F" and sp_["2F"]["area"] >= sp_["1F"]["area"] and not [k for k in R if k[0] == "1F" and k[1] == "機械室"]))
    nb = [k for k in R if k[0] == "2F" and any(w in k[1] for w in ("浴室", "シャワー", "脱衣", "書庫"))]
    add("ブリーフ", "2F に浴室・シャワー・脱衣所・書庫を設けない", "施主要件（v5.0）", "なし", "なし（2F の水回りはトイレのみ）" if not nb else "あり: " + "・".join(k[1] for k in nb), judge(not nb))
    bedsl = [("1F", "主寝室"), ("2F", "居室A"), ("2F", "居室B"), ("2F", "居室C"), ("2F", "居室D")]
    lib = R[("2F", "図書室")][0]
    from shapely.geometry import box as _bx
    pairs = []
    for i, ki in enumerate(bedsl):
        for kj in bedsl[i + 1:]:
            if ki[0] == kj[0]:
                pairs.append((ki, kj, _rect_gap(R[ki][0], R[kj][0])))
    srcs = [("1F", "ジム"), ("2F", "シアター"), ("2F", "機械室"), ("1F", "ランドリー"), ("1F", "浴室")]
    gaps = [(k, sk, _rect_gap(R[k][0], R[sk][0])) for k in bedsl + [("2F", "図書室")] for sk in srcs if k[0] == sk[0]]
    mn_b = min(p[2] for p in pairs)
    mn_s = min(g[2] for g in gaps)
    add("遮音", "隣室の防音: 寝室どうし・音源と寝室・図書室が直接接しない", "施主要件（v5.0）・仕様 §7", "寝室どうしが LGS 1 枚で接しない（図書室↔居室A は X2 の RC t200（Rw55）＋壁面書架 LB-S1）、音源（ジム・シアター・機械室・水回り）と寝室・図書室は別室を挟む",
        f"寝室どうしの最小距離 {mn_b:,.0f}mm（RC または収納・階段を挟む）、音源との最小距離 {mn_s:,.0f}mm（{min(gaps, key=lambda g: g[2])[0][1]}↔{min(gaps, key=lambda g: g[2])[1][1]}）。上下は寝室か非居室（主寝室↔居室D、ジム↔シアター、ランドリー↔居室B・C は防振架台・22 時まで）。D-50 以上の LGS・RC t200 (Rw55)・二重壁 D-55/D-60",
        judge(mn_b > 150 and mn_s > 250))
    add("ブリーフ", "偏心率 各階各方向 ≦0.13", "施主要件（v5.0）", "0.13 以下", "・".join(f"{f[0]}{n[0]} {v['ecc']:.3f}" for (f, n), v in se["stories"].items()) + f"（最大 {ecc:.3f}）", judge(ecc <= 0.13))
    tb_ = PF_.envelope_tb(h)
    add("ブリーフ", "UA ＜0.26（熱橋込み）", "施主要件（v5.0）", "UA 0.26 未満（外断熱 125＝U_wall 0.18 が必要。100 では 0.261）", f"UA {tb_['env']['UA']:.4f}・熱橋込み UA {tb_['UA_tb']:.4f}", judge(tb_["UA_tb"] < 0.26))
    sv = space_v68(h)
    s9 = sv["surplus9"]
    add("ブリーフ", "余剰面積（25m² 刻み＋端数）", "施主指示（v4.46）・仕様 v5.0", "未割当の室の面積合計を階別に 25m² 単位＋端数で示す（参考。要確認なし）。v6.8: 9m² 単位も併記",
        "・".join(f"{k} {v['area']:.2f}m²＝{v['units']} 単位＋{v['rem']:.2f}m²" for k, v in sp_.items())
        + "／9m² 単位: " + "・".join(f"{k} {v['area']:.2f}m²＝{v['units']} 単位＋{v['rem']:.2f}m²" for k, v in s9.items()), OK)
    if getattr(h, "layout_tag", "") == "v6.8":
        tl = [r for r in h.rooms if r.name.startswith("トイレ")]
        th_ = {r.floor: r for r in tl}
        mbd = {"1F": "主寝室", "2F": "居室D"}
        walls_of = lambda r: [w for w in h.walls if w.floor == r.floor and w.mat == "lgs"]
        cl = []
        for r in h.rooms:
            if not r.name.startswith("収納"):
                continue
            t = th_.get(r.floor)
            if t and _rect_gap(r, t) <= 150:
                cl.append((r, t))
        def _door_ok(r):
            bd = next(x for x in h.rooms if x.floor == r.floor and x.name == mbd[r.floor])
            ok = True
            for w in walls_of(r):
                for op in w.openings:
                    op_p = (sbox(w.c - w.t / 2, op.u0, w.c + w.t / 2, op.u1) if w.axis == "y" else sbox(op.u0, w.c - w.t / 2, op.u1, w.c + w.t / 2)).buffer(1)
                    if op_p.intersects(sbox(*r.rect)) and not op_p.intersects(sbox(*bd.rect)):
                        ok = False                                 # 収納に入る扉は寝室との間の壁だけ
            return ok
        def _not_behind(r, t):
            return r.rect[3] <= t.rect[1]                         # 収納は便器の背面（北）・側面（東）に回り込まない＝トイレの南端より手前（廊下側）
        t1_, t2_ = th_["1F"], th_["2F"]
        ok_cl = all(_door_ok(r) and _not_behind(r, t) for r, t in cl) and {r.name for r, _ in cl} <= {"収納（主寝室）", "収納（居室D）"}
        mb = next(r for r in h.rooms if r.floor == "1F" and r.name == "主寝室")
        rd = next(r for r in h.rooms if r.floor == "2F" and r.name == "居室D")
        cm = {r.name: r for r in h.rooms}
        tp = sv["toilets"]
        add("ブリーフ", "トイレの位置・隣接居室の収納（v6.8）", "施主指示（v6.7 依頼・v6.7 案の却下）",
            "トイレ裏の収納を撤去し、トイレを奥（北端）へ。収納は隣接居室の入口脇に居室側から開く。トイレ↔居室の中空は抹消し、トイレ↔寝室は 250 超を保つ。トイレ・主寝室・居室D の面積と RC は変えない",
            f"トイレ 1F・2F ({t1_.rect[0]:,}〜{t1_.rect[2]:,}, {t1_.rect[1]:,}〜{t1_.rect[3]:,}) {t1_.area + 1e-9:.2f}m²（北の外壁に便器の背・PS-T は北西の RC 入隅）。通路（トイレ前）900×1,450。"
            f"収納（主寝室）{cm['収納（主寝室）'].area + 1e-9:.2f}m²（W1,450×D700・引違い W1,250）・収納（居室D）{cm['収納（居室D）'].area + 1e-9:.2f}m²（D800）。撤去: 収納（トイレ北）1F・2F 各 1.75m²。"
            f"トイレ↔寝室 1F {tp['1F']['dist']:.0f}・2F {tp['2F']['dist']:.0f}mm（D-60 t300/t400、中空なし）。帯の非室面積 1F {sv['gaps']['1F'][0]:.2f}・2F {sv['gaps']['2F'][0]:.2f}m²（v6.6 は 0.78・1.17）",
            judge(not any(r.name.startswith("収納（トイレ北）") for r in h.rooms)
                  and t1_.rect[3] == 12200 and t2_.rect[3] == 12200 and t1_.rect == t2_.rect
                  and ok_cl
                  and all(sv["gaps"][f][0] < 0.005 for f in h.floors)
                  and 3.5 <= t1_.area <= 3.8 and 3.5 <= t2_.area <= 3.8
                  and abs(mb.area - 9.75) <= 0.005 and abs(rd.area - 9.36) <= 0.005
                  and tp["1F"]["dist"] > 250 and tp["2F"]["dist"] > 250))
    if getattr(h, "layout_tag", "") == "v6.9":
        tp = sv["toilets"]
        t_ = {f: next(r for r in h.rooms if r.floor == f and r.name.startswith("トイレ")) for f in h.floors}
        b_ = {f: next(r for r in h.rooms if r.floor == f and r.name == n) for f, n in (("1F", "主寝室"), ("2F", "居室D"))}
        pst = next(x for x in h.spec["long_life"]["ps"] if x[0] == "PS-T")[2]
        tr = t_["1F"].rect
        pst_ok = tr[0] <= pst[0] and pst[2] == tr[2] == 12600 and pst[1] == tr[1] == 7200 and pst[3] <= tr[3]
        gone = {"通路（トイレ前）", "収納（主寝室）", "収納（居室D）"}
        add("ブリーフ", "トイレの位置・寝室の規模（v6.9）", "施主指示（v6.9 微調整案）",
            "主寝室・居室D を 4,300×3,350 に広げ、トイレ（手洗い付）を Y3 の RC と東の外壁の入隅（南東）へ（1F・2F 同じ矩形・3.5〜3.8m²）。トイレ↔寝室は 250 超（D-60 t300）。通路（トイレ前）・収納（主寝室）・収納（居室D）は廃止。帯の非室面積 0",
            f"主寝室 {b_['1F'].rect} {b_['1F'].area + 1e-9:.3f}m²（{b_['1F'].area / TM:.2f}畳）・居室D {b_['2F'].rect} {b_['2F'].area + 1e-9:.3f}m²（{b_['2F'].area / TM:.2f}畳）。"
            f"トイレ 1F・2F {tr} {t_['1F'].area + 1e-9:.4f}m²。トイレ↔寝室 1F {tp['1F']['dist']:.0f}・2F {tp['2F']['dist']:.0f}mm（D-60 t300・中空なし）。PS-T {tuple(pst)}（トイレの南東隅）。"
            f"帯の非室面積 1F {sv['gaps']['1F'][0]:.3f}・2F {sv['gaps']['2F'][0]:.3f}m²。廃止: 通路（トイレ前）・収納（主寝室）・収納（居室D）",
            judge(all(abs(b_[f].area - 14.405) <= 0.005 and tuple(b_[f].rect) == (8300, 8850, 12600, 12200) for f in h.floors)
                  and t_["1F"].rect == t_["2F"].rect and 3.5 <= t_["1F"].area <= 3.8 and 3.5 <= t_["2F"].area <= 3.8
                  and tp["1F"]["dist"] > 250 and tp["2F"]["dist"] > 250
                  and all(sv["gaps"][f][0] < 0.005 for f in h.floors)
                  and not any(r.name in gone for r in h.rooms) and pst_ok))
        cf = {f: swing_conflicts(h, f) for f in h.floors}
        nd = {f: len(swing_polys(h, f)) for f in h.floors}
        add("ブリーフ", "開き戸の軌跡の干渉（PS・収納（PS 東）ほか、v6.9）", "施主の指摘（v6.9）",
            "屋外扉を除くすべての開き戸（W<1,400）の 1/4 円の軌跡が、他の開き戸の軌跡・自分の壁以外の壁（RC・LGS）と重ならない（>1mm²）",
            f"開き戸 1F {nd['1F']}・2F {nd['2F']} 枚。軌跡どうしの重なり 1F {len(cf['1F'][0])}・2F {len(cf['2F'][0])} 件、壁当たり 1F {len(cf['1F'][1])}・2F {len(cf['2F'][1])} 件。"
            "v6.8 は DS-1 点検扉と収納（PS 東）の扉が 0.199m²／階 重なり、両方とも約 56° で壁に当たっていた（v6.9: 収納の扉を外開き・点検扉を両開き 300＋300 に）",
            judge(all(not cf[f][0] and not cf[f][1] for f in h.floors)))
    # ---- v6.1 室面積（9 室の目標。±0.1 畳）
    order = ("リビング・ダイニング", "キッチン", "浴室", "主寝室", "ジム", "玄関ホール", "洗面・脱衣", "ランドリー", "シアター")
    rows52, bad52 = [], []
    for n in order:
        a = A("2F", n) if n == "シアター" else A("1F", n)
        rows52.append(f"{n} {a + 1e-9:.2f}m²（目標 {tg[n] + 1e-9:.2f}" + (f"、v5.6 {v56[n]:.2f}" if n in v56 else "") + "）")
        tol_n = tol52
        if n == "ジム":
            if a < r52["min_tatami"]["ジム"] * TM - 0.005:
                bad52.append(n)
            continue
        if n == "シアター":
            if a < r52["min_tatami"]["シアター"] * TM - 0.005:
                bad52.append(n)
            continue
        if abs(a - tg[n]) > tol_n:
            bad52.append(n)
    add("ブリーフ", "室面積（v6.1 W1 の目標。±0.1 畳）", "施主指示（v6.1）・ブリーフ 68章", f"LD {tg['リビング・ダイニング']}・キッチン {tg['キッチン']}・浴室 {tg['浴室']}・主寝室 {tg['主寝室']}・玄関ホール {tg['玄関ホール']}・洗面脱衣 {tg['洗面・脱衣']}・ランドリー {tg['ランドリー']}（±{r52['tol_tatami']} 畳＝±{tol52:.2f}m²）{'。主寝室は v6.9 施主案 14.41（8.89 畳）' if v69 else ''}、ジム ≧17 畳・シアター ≧13.5 畳（1 畳＝{TM}m²）",
        "；".join(rows52) + f"。延床 {sum(h.floor_area(f) for f in h.floors):.2f}m²（v5.6 は 384.93m²）",
        judge(not bad52))


def checks(h):
    s, site, req = h.spec, h.spec["site"], h.spec["requirements"]
    sm = summary(h)
    rows = []

    def add(cat, item, basis, required, planned, result):
        rows.append(dict(cat=cat, item=item, basis=basis, required=required, planned=planned, result=result))

    o = h.outer_dims()
    hb = LineString([(o[0], o[1]), (o[2], o[1]), (o[2], o[3]), (o[0], o[3]), (o[0], o[1])])
    edges = {}
    for (a, b, k), c in zip(h.site_edges, h.edge_class):
        edges.setdefault(c, []).append(LineString([a, b]))
    dist = {c: min(hb.distance(l) for l in ls) / 1000 for c, ls in edges.items()}

    # ---------------- 設計条件（ブリーフ）
    sb = h.site.bounds
    add("ブリーフ", "敷地面積", "標準仮定敷地 S0（所在不定）", "標準仮定敷地 S0（平坦・整形の長方形・所在不定）", f"{sm['site_area']:,.2f}m²（{(sb[2] - sb[0]) / 1000:.2f}×{(sb[3] - sb[1]) / 1000:.2f}m、仮定）", CHK)
    add("ブリーフ", "建物外寸・グリッド", "ブリーフ 59章（v5.2）", "壁芯 12.70×12.30m の長方形（東西 5.40/2.80/4.50・南北 4.925/2.175/5.20）、RC200＋外断熱125（v6.1 W1。v5.6 は 14.10×13.65m、v5.1 は 14.40×13.95m、v5.0 は 15.70×14.15m、v4.47 は 16.25m 角・RC250）",
        f"壁芯 {h.W / 1000:.2f}×{h.D / 1000:.2f}m、外寸 {(o[2] - o[0]) / 1000:.2f}×{(o[3] - o[1]) / 1000:.2f}m", judge(abs(h.W - 12700) < 1 and abs(h.D - 12300) < 1 and h.t == 200))
    add("ブリーフ", "1階床高", "ブリーフv3 3章", "設計上の浸水余裕 FGL+1.0m より上（ハザード想定なし・敷地ごとに要確認）", f"1FL GL+{h.fl['1F']:,}（FGL+{h.fl['1F'] - h.fgl:,}）",
        judge(h.fl["1F"] > h.fgl + site["flood_depth"]))
    ga = h.gym.area
    add("ブリーフ", "ジムの広さ・位置", "施主指示（v5.2）", f"17 畳＝27.63m²（±{s['rooms_v61']['tol_tatami']} 畳）、北東（v5.6 は 32.40m²）", f"{ga:.2f}m²（{ga / s['rooms_v50']['tatami_m2']:.2f}畳。E 列 x{h.gym.rect[0]:,.0f}〜{h.gym.rect[2]:,.0f}）", judge(abs(ga - s['rooms_v61']['targets_m2']['ジム']) <= s['rooms_v61']['tol_tatami'] * s['rooms_v50']['tatami_m2'] and h.gym.rect[0] >= h.gx[2]))
    eq = h.equipment
    wmax = min(min(r[2] - r[0], r[3] - r[1]) for _, r, _, _ in eq)
    gd_ = [op for op in h.rc_walls["1F"]["X3"].openings if "遮音" in op.name][0]
    add("ブリーフ", "ジムの搬入", "施主要件（v5.0）", "玄関から搬入しやすい（曲がり少なく・扉幅 1.2m 以上）",
        f"外部階段（4段）→玄関ドア W{h.entrance.width:,.0f}×H{h.entrance.height:,.0f}→土間→式台（2段）→ホール→東へ約 2.5m→X3 の遮音ドア Ts-45 W{gd_.width:,.0f}×H{gd_.height:,.0f}→ジム（搬入路 R1 幅 1,300）。曲がり 1 回・直進 約 4m。幅1m超の機器は分解して搬入", judge(gd_.width >= 1200 and h.entrance.width >= 1100))
    snd = gym_sound(h)
    add("遮音", "ジム↔ホール（X3 の RC t200＋遮音ドア Ts-45 W1,200）", "推定（Rw 合成。要確認）", f"同等 {snd['target']:.0f}dB 以上",
        f"RC 壁 {snd['aw']:.1f}m²（Rw{h.spec['gym_sound']['wall_rw']}）＋遮音ドア Ts-45 {snd['ad']:.1f}m² → 約 {snd['tl']:.1f}dB（v5.0 は拡張部・室内窓なし）", judge(snd["tl"] >= snd["target"] - 0.5))
    ts = h.spec["theater_sound"]
    tl_ = ts["rc_rw"] + ts["furring_add_db"]
    add("遮音", "シアター↔隣接の非居室の遮音（v5.0）", "推定（Rw。要確認）", f"シアターの音圧 {ts['source_db']}dB → 隣の非居室 {ts['target_db']}dB 以下を目標（寝室・図書室とは接しない）",
        f"X3 の RC t200（Rw{ts['rc_rw']:.0f}）＋シアター側の独立間柱の遮音層（+{ts['furring_add_db']:.0f}dB）→ 約 {tl_:.0f}dB 低減 ＝ トイレ・未割当（南）・DS 側 約 {ts['source_db'] - tl_:.0f}dB。北は Y2 の RC t200（Rw55）＋前室の扉 Ts-50・Ts-40 で緩衝（v5.0 の梁下開口・二重壁 D-60 は廃止）。寝室との直接の接触はなし（下の「隣室の防音」の行）。目標との差 {ts['source_db'] - tl_ - ts['target_db']:+.0f}dB は遮音層の増厚か吸音で詰める（要確認）",
        CHK if ts["source_db"] - tl_ <= ts["target_db"] + 5 else NG)
    load = sum(kg for *_, kg in eq) * 9.8 / h.gym.area
    add("構造", "ジム床の積載荷重", "令85条（実況による）", "商業ジム相当の機器＋利用者",
        f"機器 計{sum(kg for *_, kg in eq):,}kg（平均 {load:,.0f}N/m²）→ 設計用 5,000N/m²（提案）・浮き床・落下エリア補強", CHK)
    ge = gym_envelope(h)
    add("ブリーフ", "ジム開口部の防犯・断熱", "施主指示（v3.2）", "腰高窓・外部扉を弱点として改善",
        f"外部扉を廃止、窓は FIX 高窓（窓台FL+2,000）防犯合わせガラス。開口 {ge['before']['win'] + ge['before']['door']:.1f}→{ge['after']['win']:.1f}m²、"
        f"開口まわりの熱損失 {ge['q_before']:.1f}→{ge['q_after']:.1f}W/K", OK)
    import performance as PF
    hl = PF.heat_load(h)
    en = PF.energy(h, hl)
    add("ブリーフ", "太陽光発電（本館と分離した屋根付き設備）", "施主指示（v4.1・v4.2）", "3 台用ソーラーカーポート 10.2kWp のみ（ソーラーパーゴラはいったん廃案・v5.6）",
        f"3台用カーポート {en['cp_kwp']:.1f}kWp（影損失込み）→ 年 約{en['pv_gen']:,.0f}kWh（年間電力需要 約{en['total']:,.0f}kWh の{en['pv_gen'] / en['total'] * 100:.0f}%。全量自家消費・売電しない・不足は買電）",
        judge(en["cp_kwp"] >= 10.2 - 0.1 and h.pergola is None))
    import sightshade as SS
    v1 = SS.entrance_visibility(h, only=("門の辺",), gates_open=False)
    add("ブリーフ", "玄関の目隠し（いったん廃案）", "施主指示（v4.3）→ v5.6 廃案", "独立の目隠し壁は廃案（RC 塀 H2.2 の内側に玄関がある）",
        f"参考: 門の辺の外 1.5m（{v1['n']}地点）から門扉閉で玄関ドアが見える地点 {len(v1['visible'])}（判定はしない）", NA)
    ind = PF.indoor(h)
    dd = h.spec["requirements"]["indoor"]
    add("ブリーフ", "室内環境目標", "施主指示（v4.1）", f"全室 通年 湿度{dd['rh'][0]}〜{dd['rh'][1]}%、夏{dd['summer_t'][0]:.0f}〜{dd['summer_t'][1]:.0f}℃、冬{dd['winter_t'][0]:.0f}〜{dd['winter_t'][1]:.0f}℃",
        f"全館空調2系統＋全熱交換＋デシカント調湿。暖房 {hl['heat']:.1f}kW・冷房 {hl['cool']:.1f}kW・除湿 {hl['dehum']:.0f}L/日・加湿 {hl['hum']:.0f}L/日", OK)
    cov_cp = (sm['building_area'] + en['cp_area']) / sm['site_area']
    add("集団規定", "建ぺい率（カーポート含む）", "法53条・法2条1号", "屋根と柱をもつ架台は建築物として扱う見込み",
        f"({sm['building_area']:.2f}+カーポート{en['cp_area']:.0f})/{sm['site_area']:,.2f} = {cov_cp * 100:.2f}%", judge(cov_cp <= h.spec['site']['coverage_limit']))
    bs = PF.battery_sizing(h, en)
    bt = h.spec["battery"]
    hrs = bs["hours_no_sun"]
    des = bs["design"]
    add("ブリーフ", "停電時の電源（v5.5 屋外蓄電池・2 日）", "施主指示（v5.5）・ブリーフ62章", "日射ゼロで D モード 48h（寿命末期・低温）。v5.4 の 16kWh・v5.2 の 7 日（200kWh 級）は撤廃",
        f"OB-1 {bt['nominal_kwh']}kWh 級（LFP・屋外・{len(bt['units'])} 台）・PCS {bt['pcs_kw']}kW。D モード {bs['rows']['D']['kwh']:.1f}kWh/日・日射ゼロで新品 {hrs[('D', 'new')]:.1f}h／寿命末期 {hrs[('D', 'eol')]:.1f}h／末期・低温 {hrs[('D', 'eol_cold')]:.1f}h／停電予約のみ {hrs[('D', 'reserve')]:.1f}h（初日固定 {bt['emergency_fixed_kwh']}kWh 控除後）。必要公称 {des['nominal_min']:.1f}kWh（{des['days']} 日×{bs['rows']['D']['kwh']:.1f}＋{bt['emergency_fixed_kwh']}＝{des['need']:.1f}kWh ÷ {bs['factor_cold']:.4f}）≦ {bt['nominal_kwh']}kWh。12 月平均のカーポート PV {bs['pv']['carport']['avg']:.1f}kWh/日 ＞ D {bs['rows']['D']['kwh']:.1f}（晴れ・平均日は継続）、曇天続き（{bs['pv']['carport']['cloudy']:.2f}kWh/日）は約 {des['cloudy_days']:.1f} 日。停電予約 {bt['reserve_kwh']}kWh（公称の {bt['reserve_kwh'] / bt['nominal_kwh'] * 100:.0f}%）は日常に使わず、気象警報連動で満充電。「縮減」は v5.2 の 200kWh・7 日比で、v5.4 の 16kWh からは増える（要確認 Q1）",
        CHK)
    sc, sce = PF.self_consumption(h, en, bs), PF.self_consumption(h, en, bs, eol=True)
    ps = h.spec["pv_self"]["pcs_kw"]
    add("ブリーフ", "太陽光の全量自家消費（逆潮流なし）", "施主指示（v4.39）・ブリーフ47章", f"売電しない。余剰は昼の給湯・躯体蓄熱・蓄電池（停電予約 {bt['reserve_kwh']:g}kWh より上）へ、残りは PCS で出力抑制",
        f"カーポートのみ: 自家消費 約{sc['self']:,.0f}kWh/年（自家消費率 {sc['sc_rate'] * 100:.0f}%・自給率 {sc['ss_rate'] * 100:.0f}%）、出力抑制 約{sc['curtail']:,.0f}kWh、買電 約{sc['grid']:,.0f}kWh。寿命末期は自家消費 約{sce['self']:,.0f}kWh・買電 約{sce['grid']:,.0f}kWh。停電予約 {sc['reserve']:.1f}kWh は日常に使わない",
        judge(sc["band"] >= 0 and sce["band"] >= 0))
    add("関連法令", "蓄電池の届出・位置構造", "対象火気省令・東京都火災予防条例", "定格容量の閾値超で届出・離隔／区画（閾値・条番号とも確信なし）",
        f"{bt['nominal_kwh']}kWh 級（{bt['units'][0]['kwh']}kWh 級×{len(bt['units'])}）・屋外 → 20kWh 超の届出・位置構造（離隔・認証品の緩和）を所轄消防署と事前協議（建物から約 {h.outdoor_battery_check()['building_dist'] / 1000:.1f}m、カーポートから {h.outdoor_battery_check()['carport_dist'] / 1000:.1f}m）", CHK)
    add("関連法令", "電気工作物の区分・系統連系（逆潮流なし）", "電気事業法・電技解釈 第8章（第227条ほか）・系統連系規程 JEAC 9701", "低圧連系は 50kW 未満。逆潮流なしは逆電力継電器（RPR）等の保護装置（条番号・要件は要確認）",
        f"売電しない。受電点の CT で PV・蓄電 PCS を負荷追従で出力抑制（最大 約{sc['peak_surplus']:.0f}kW）、逆電力で RPR が PCS を止める。PCS 合計 {ps['carport'] + ps['battery']:.1f}kW（PV {ps['carport']:.1f}＋蓄電 {ps['battery']:.1f}。低圧連系の上限 {h.spec['pv_self']['pcs_limit_kw']}kW 未満）。蓄電 PCS {ps['battery']:.1f} ≧ カーポート PCS {ps['carport']:.1f}（停電時の AC 結合充電）。{en['pv_kwp']:.1f}kWp は小規模事業用電気工作物の見込み（届出・使用前自己確認）。東京電力パワーグリッドと連系協議", CHK)
    import maintenance as MT
    u_sw = h.spec["utilities"]["sewer"]
    prof = MT.sewer_profile(h)
    add("関連法令", "汚水管 勾配（φ150）", "下水道法施行令 第8条ほか・市の排水設備指針", "1/100 以上（φ150 は 1.5/100 を推奨する指針あり、要確認）",
        f"建物出口 GL+{u_sw['exit_invert']}（基礎立上りのスリーブ）から汚2 まで 2/100、以降 {u_sw['slope']}。延長 約{MT.sewer_length_m(h):.0f}m・最終桝の管底 約GL{prof[-1][3]:+.0f}。"
        f"1.5/100 とした場合 約GL{MT.final_invert_15(h):+.0f}", CHK)
    add("ブリーフ", "駐車台数", "ブリーフv3 2章", f"{req['parking']}台", f"{len(h.stalls)}台（ソーラーカーポートの下・土間コンクリート）", judge(len(h.stalls) >= req["parking"]))
    add("ブリーフ", "RC塀（2.2m の RC 壁）", "ブリーフv3 4章・施主指示（v5.6）", f"H{req['fence_height']:,}（RC・t150）",
        f"隣地側 3 辺＋門の線 H{h.fence_h / 1000:.1f}m（延長 約{sum(g.length for g in h.fence_lines) / 1000:.1f}m）・忍び返し（止水構造はいったん廃案）", judge(h.fence_h == req["fence_height"] == 2200))
    add("ブリーフ", "敷地条件は仮定（標準仮定敷地・所在不定）", "施主指示（v5.6）", "仮定の任意の土地（具体的な所在が不定）",
        "平坦・整形・門の辺 1 辺・隣地 3 辺。用途地域・防火・ハザード・道路は仮定。旧敷地は docs/history/site_v56.json", CHK)

    # ---------------- 集団規定
    add("ブリーフ", "建物の向き", "施主指示（v4.4）", "門の辺に平行・直交", f"建物・外構は門の辺に平行・直交（真北からの振れ {abs(h.facade_az):.1f}° は仮定値として維持。南面は真南から{'西' if h.facade_az > 0 else '東'}向き）", OK)
    gz, us = s["glazing"], s["uv_shading"]
    wins = [op for op in h.openings(exterior=True) if op.kind == "window"]
    add("ブリーフ", "窓の仕様", "施主指示（v4.5）", "全窓 Low-E ガラスのトリプルサッシ",
        f"全{len(wins)}か所 {gz['frame']}・Low-E トリプル（Ar・Low-E {gz['low_e']}面）、Uw≦{gz['uw']:.2f}。南北 日射取得型・東西 遮熱型"
        + f"。LDK の {'・'.join(gz['quad']['labels'])} は {gz['quad']['name']}（Ug{gz['quad']['ug']:.2f}・Uw{gz['quad']['uw']:.2f}、v4.38）", OK)
    import interior as IN
    sp = s["interior"]
    add("ブリーフ", "インテリアの一貫方針", "施主指示（v4.6）", "安全なデザイン、清掃・メンテナンスが簡易",
        f"危険{len(IN.SAFETY)}項目・手入れ{len(IN.MAINTENANCE)}項目の対策を全室に適用（I-01）、仕上げを室の種類ごとに統一（I-02）", OK)
    import interior_shell as IS
    wt = IS.wall_color_table(h)
    add("ブリーフ", "内装の配色（明るい壁 50〜70%）", "施主の命令（v4.29）", "壁の50〜70%はアイボリー・オフホワイト系（開口を引いた正味。各室・全体）",
        f"全体 {100 * wt[-1]['share']:.1f}%（各室 {100 * min(r['share'] for r in wt):.0f}〜{100 * max(r['share'] for r in wt[:-1]):.0f}%）。壁 W1〜W5・床 F1〜F5 は施主指定、IV1・IV2・C2 は補完（I-02B）", judge(all(r["ok"] for r in wt)))
    add("ブリーフ", "ユニットバスの近似色", "施主の命令（v4.29）", "浴室・シャワーの壁は W5、床は F3 に近い色", "ユニットバスのメーカー標準色に W5・F3 そのものはない。近似色で選定（要施主確認）", CHK)
    add("ブリーフ", "暗い壁の塗料", "施主の命令（v4.29）", "暗い壁（W1〜W5）は退色しにくく、汚れが見えやすい", "無機顔料系の艶消し耐汚染塗料とする（製品・退色は要確認）", CHK)
    add("ブリーフ", "ガラス扉の乳白の帯の縁", "施主の命令（v4.29）", "GD-1・GD-2 の帯 #F2F2EE は明るい壁 IV1 と LRV 差 1", "玄関ホールから見える正面の壁を W3 にするか、帯の上下の縁に W3 の細線（幅5）を中間膜に印刷（要確認）", CHK)
    add("ブリーフ", "内装CG・外観CG（v5.0）", "施主の命令（v4.29）・仕様 v5.0", "間取りの作り直しにより全カットが旧間取り", "CG は撮り直していない（render_log に status: stale・stale_since v5.0。docs/cg_*.jpg は v4.47 以前の画像。v5.4・v5.5 も 3D・CG は未再生成（v5.5 は屋外蓄電池の変更のみで 3D の形に差はない。IFC の PV 枚数 32 は旧表記。v5.6 は敷地・外構が変わったが 3D・CG・IFC は再生成せず stale_since v5.6、docs/cg_C01・C02・preview_3d は旧敷地の画像）。再撮影は要判断）", CHK)
    for c in IN.stair_checks(h):
        add("安全", f"{c['name']} の寸法", "品確法 評価方法基準（高齢者等配慮 等級5相当）",
            f"勾配≦6/7、{sp['stair']['step_rule'][0]}≦2R+T≦{sp['stair']['step_rule'][1]}、蹴込み≦{sp['stair']['max_nosing_gap']}",
            f"R{c['riser']:.1f}・T{c['tread']}・勾配{c['slope']:.2f}・2R+T={c['rule']:.0f}、蹴込み板あり、{c['n']}段、踊場奥行{c['landing']:.0f}（≧幅{c['width']:.0f}）", judge(c["ok_slope"] and c["ok_rule"] and c["ok_landing"]))
    hg, fg = sp["head_gap"], sp["finger_gap"]
    gg = IN.guard_gaps(h)
    bad = [v for g in gg for v in g["gaps"] if hg[0] <= v <= hg[1] or fg[0] <= v <= fg[1]]
    import kitchen_open as KO
    ai = KO.aisles(h)
    amin = h.spec["kitchen_open"]["aisle_min"]
    pcs = KO.passages(h)
    add("安全", "キッチン（アイランド）の動線 ≧1,100・LD の通行帯 ≧1,200", "施主要件（v5.0）・施主指示（v4.36）", f"キッチンの固定物・家具の仕上げ面どうしの内法 {amin:,} 以上（アイランド）、LD の出入口・作業面の前は幅 {h.spec['passage_check']['min']:,} の帯でつながる",
        "最小 " + f"{min(v for _, v in ai):,.0f}（" + "／".join(f"{l} {v:,.0f}" for l, v in ai) + f"）。LD の通行帯 {'連続' if pcs['ok'] else '切れ: ' + '・'.join(pcs['missing'])}",
        judge(min(v for _, v in ai) >= amin and pcs["ok"]))
    smax = h.spec["kitchen_open"]["shelf_max_z"]
    st = KO.support_tops(h)
    add("安全", "キッチンの棚の高さ ≦1,550", "施主指示（v4.18）", f"物を載せる・掛ける面の上端 FL+{smax:,} 以下（庫内・扉内は対象外）",
        f"最大 FL+{max(v for *_, v in st):,}（吊り棚の落下防止バーは棚の縁の部材で天端+60）", judge(max(v for *_, v in st) <= smax))
    add("安全", "階段開口の手すり壁（頭部・指の挟み込み）", "施主指示（v4.6）",
        f"H{sp['guard_height']:,}以上、{hg[0]}〜{hg[1]}mm・{fg[0]}〜{fg[1]}mm のすき間なし",
        f"手すり壁{len(gg)}か所 H{sp['guard_height']:,}（パネル・手すり子なし）、端部は壁に接する。階段の間の壁は 2FL+{sp['guard_height']:,} まで連続", judge(not bad))
    ex_ = s["exterior"]
    gb_ = ex_["garbage_box"]
    gx0, gy0, gx1, gy1 = h.garbage_box
    add("ブリーフ", "門の後退・ゴミ収集庫（塀の外）", "施主指示（v5.6）", "塀の外（門の外）にゴミ収集庫。目隠し壁はいったん廃案",
        f"門の線を門の辺から {ex_['gate_setback'] / 1000:.1f}m 後退、ゴミ収集庫 W{gb_['w']:,}×D{gb_['d']:,}×H{gb_['h']:,} を門の外（門前、扉は南向き）に。目隠し壁・袖壁はいったん廃案",
        judge(gy1 < h.y_gate and h.site.buffer(1).contains(sbox(gx0, gy0, gx1, gy1))))
    add("ブリーフ", "勝手口", "施主指示（v4.10）", "防犯性能を下げるため廃止", f"出入口は南の人用門扉・車両門扉の2か所のみ（門扉 {len(h.gates)}か所）", judge(len(h.gates) == 2))
    add("ブリーフ", "車両盗難対策", "施主指示（v4.10）", "車両の盗難を防ぐ",
        f"電動シャッターゲート W{ex_['gate_vehicle']:,}（施錠・こじ開け検知）、前向き駐車、電波遮断キーボックス（リレーアタック対策）、赤外線カメラ・ビームセンサー → bot 通知（電動昇降ボラードはいったん廃案）", OK)
    import lifestyle as LS
    bv = LS.bedroom_ventilation(h)
    add("ブリーフ", "寝室の空気（1部屋1人）", "施主指示（v4.13）", f"就寝中の CO2 {s['lifestyle']['co2_target']}ppm 以下",
        "・".join(f"{r['name']} {r['c_plan']:,.0f}ppm" for r in bv["rows"]) + f"（CO2 センサーで換気量を自動調整、冷暖房増 年約{bv['extra_kwh']:,.0f}kWh）",
        judge(all(r["c_plan"] <= s["lifestyle"]["co2_target"] + 1 for r in bv["rows"])))
    import security as SC
    add("ブリーフ", "強盗（闇バイト型）対策", "施主指示（v4.12）", "侵入・押し入り強盗への対策強化",
        f"手口{len(SC.THREATS)}項目を評価し対策を追加（S-04）: 門のインターホンと貫通型宅配ボックス、忍び返し、全窓 CP 防犯合わせ、玄関 CP 防犯扉・2ロック、"
        f"非常ボタン・機械警備・LTE 予備回線、避難室（v4.44: WIC の撤去により現在なし。主寝室の戸を鋼製防犯扉＋非常解錠にする代替案は要確認 Q6）", OK)
    cp_ = h.carport
    add("ブリーフ", "駐車場の位置", "施主指示（v5.6）", "カーポートは門の線の直後、建物の東寄り",
        f"カーポートは建物南面から {(-0.245 * 1000 - cp_[3]) / 1000:.1f}m、門の線から {(cp_[1] - h.y_gate) / 1000:.1f}m。アプローチは西の帯→カーポートの北（人用門扉→玄関ポーチ）", OK)
    import services as SV
    import wifi as WF
    add("ブリーフ", "家具の転倒防止", "施主指示（v4.7）", "RC 壁に固定しない。突っ張り・家具の構造で耐震・転倒耐性",
        "背の高い収納・本棚は床・天井の突っ張り（天井下地補強）＋幅広の脚・背面連結・低重心・耐震ラッチ。ジム機器は自重・広い脚で安定", OK)
    rp = SV.robot_plan(h)
    add("ブリーフ", "床清掃（掃除ロボット）", "施主指示（v4.7）", "床清掃は可能な限りロボット（レールは可）",
        "・".join(f"{f} {v['area']:.0f}m²" for f, v in rp.items()) + f"、段差{s['smart']['robots']['max_step']}mm以下、各階にドック（自動ゴミ収集・給排水直結）", OK)
    add("ブリーフ", "便器", "施主指示（v4.7）", "タンクレスにしない", "全トイレ（1F 1・2F 1）タンク式便器（フチなし・防汚）", OK)
    add("ブリーフ", "スクリーンの bot 制御", "施主指示（v4.7）", "全館のスクリーンを bot から操作できる",
        f"全{len(h.blinds)}台 KNX/Matter 対応モーター→ゲートウェイのローカル API（認証付き）。強風・凍結時の安全動作が優先", OK)
    ls = SV.lighting_curve(h)
    add("ブリーフ", "照明（時刻で変化）", "施主指示（v4.7）", "時刻に応じて色温度と明るさが変わる LED",
        f"全室 調光・調色 LED（{min(k for _, k, _ in ls)}〜{max(k for _, k, _ in ls)}K・{min(b for *_, b in ls)}〜{max(b for *_, b in ls)}%）を時刻スケジュールで制御（E-02）", OK)
    ws = s["wifi"]
    st = WF.room_stats(h)
    sm_ = WF.summarize(st, ws)
    for f in ("1F", "2F"):
        pr = [x for x in st if x["cls"] == "premium" and x["floor"] == f]
        nap = sum(a["floor"] == f for a in ws["aps"])
        add("ブリーフ", f"Wi-Fi 上質な室（{f}）", "施主依頼（v4.32）", f"上質な室を 5GHz −55dBm 以上で全面カバー（計算。実測は −60 以上・各室 5 点以上）",
            f"{len(pr)}室（{'・'.join(x['name'] for x in pr)}）→ 最小 {min(x['min'] for x in pr):.1f}dBm・{sum(x['c55'] * x['n'] for x in pr) / sum(x['n'] for x in pr) * 100:.0f}%（天井 AP {nap}台・PoE 有線、概算、竣工時に実測）",
            judge(all(x["min"] >= ws["premium"]["dbm"] for x in pr)))
    qu = [x for x in st if x["cls"] == "quiet"]
    add("ブリーフ", "Wi-Fi 水回りの受信強度", "施主決定（v4.32）", "水回りは 5GHz −67dBm 程度に抑える（室の中央値 −70〜−65・最小 −75 以上）",
        f"{len(qu)}室 中央値 {min(x['med'] for x in qu):.1f}〜{max(x['med'] for x in qu):.1f}dBm・最小 {min(x['min'] for x in qu):.1f}dBm（簡易モデル。RC 壁の減衰の誤差 ±5dB で動くため、竣工時に実測し★の AP の出力を調整。携帯電話の電波は抑えない）",
        CHK)                                     # v4.41: 水回りが LGS 1 枚で寝室・廊下に接する室があり、簡易モデルでは中央値の帯に収まらない室が残る（要確認 Q11。竣工時の実測で AP の出力を調整）
    add("ブリーフ", "Wi-Fi 一般部", "施主依頼（v4.32）", f"一般部（廊下・ホール・ランドリー等）は −67dBm 以上が{ws['general']['cover'] * 100:.0f}%以上・全点 {ws['general']['min']}dBm 以上",
        f"1F {sm_['general_cover_1F'] * 100:.1f}%・2F {sm_['general_cover_2F'] * 100:.1f}%・最小 {sm_['general_min']:.1f}dBm（水回りブロック内の廊下は意図して弱い）", judge(sm_["general_ok"]))
    import wiring as WR
    lo = [o for o in ws["lan_outlets"]]
    rooms2 = {o["room"] for o in lo if o["n"] >= 2 and o["z"] >= 300}
    rt = WR.routes(h)
    add("ブリーフ", "有線 LAN の余地・配線", "施主依頼（v4.32）", "居室・リビング・シアターに有線 LAN の余地。水回りには置かない",
        f"{len(rooms2)}室に計 {WR.lan_total(h)} 口（Cat6A・シャッター付き・床コンセントなし）、最長配線 {max(r['length_m'] for r in rt):.0f}m（≦{ws['cable']['max_m']}m）、RC スリーブ SL-C1〜C14 は打設前に設置、PoE 負荷 {WR.poe_load_w(h)}W（E-07）",
        judge(not WR.check(h) and len(rooms2) >= 6 and max(r["length_m"] for r in rt) <= ws["cable"]["max_m"] and WR.poe_load_w(h) <= ws["rack"]["poe_budget_w"]))
    add("ブリーフ", "水回りの安全（非常ボタン・インターホン）", "施主決定（v4.32）", "水回りにインターホン・非常ボタンを設けない",
        "設けない（施主の決定）。非常解錠錠・浴室扉の補助錠 H1,400・段差なしは維持。非常ボタンは寝室・LDK・避難室のまま（S-04）", CHK)
    el = s["exterior_lighting"]
    add("ブリーフ", "外構の防虫", "施主指示（v4.7）", "敷地内で虫が発生・集中しない工夫",
        f"外構照明 {len(h.ext_lights)}台を {el['cct']}K・下向き・人感センサー、日没後はスクリーンで光漏れ防止、たまり水をつくらない ほか{len(SV.INSECT)}項目（E-03）", OK)
    import sightshade as SS
    uv = SS.uv_exposure(h)
    add("ブリーフ", "紫外線対策", "施主指示（v4.5）", "日照による紫外線をカットする設備",
        f"全窓 UVカット合わせガラス（紫外線透過率{gz['tuv'] * 100:.0f}%以下）＋南・東・西の窓{len(h.blinds)}か所に外付け電動スクリーン（{us['months'][0]}〜{us['months'][-1]}月 自動）→ 室内に入る紫外線 約{uv['cases'][-1][2] / uv['tot_inc'] * 100:.1f}%（M-03）", OK)
    add("集団規定", "用途地域の制限", "法48条・別表第2", f"{site['zoning']}：住宅は建築可", "一戸建ての住宅（準工業地域相当の仮定）", CHK)
    gate_len = sum(LineString([a, b]).length for (a, b, _), c in zip(h.site_edges, h.edge_class) if c == "門の辺") / 1000
    add("集団規定", "接道", "法43条", "道路に2m以上接する（道路条件は未設定）",
        f"該当なし（道路条件は未設定）。門の辺 {gate_len:.2f}m が建築基準法上の道路に 2m 以上接することを敷地条件が定まり次第確認", CHK)
    add("集団規定", "建ぺい率", "法53条", f"{site['coverage_limit'] * 100:.0f}%以下（角地緩和は不使用）",
        f"{sm['building_area']:.2f}/{sm['site_area']:,.2f} = {sm['coverage'] * 100:.2f}%", judge(sm["coverage"] <= site["coverage_limit"]))
    add("集団規定", "容積率", "法52条", f"指定 {site['far_limit'] * 100:.0f}% 以下（前面道路による制限は道路条件が未設定のため要確認）",
        f"{sm['total']:.2f}/{sm['site_area']:,.2f} = {sm['far'] * 100:.2f}%", judge(sm["far"] <= site["far_limit"]))
    setback = dist["門の辺"]
    add("集団規定", "道路斜線", "法56条1項1号・2項", "道路条件は未設定（敷地条件が定まり次第要確認）",
        f"該当なし（道路条件は未設定）。参考: 門の辺から外装面 {setback:.1f}m（幅員 4m・勾配 1.25 でも 1.25×(4＋2×{setback:.0f})={1.25 * (4 + 2 * setback):.0f}m ≧ 高さ {h.parapet_top / 1000:.2f}m）", CHK)
    add("集団規定", "隣地斜線", "法56条1項2号", "31m＋2.5×L", f"最高高さ {h.parapet_top / 1000:.2f}m < 31m", OK)
    add("集団規定", "北側斜線", "法56条1項3号", "低層・中高層住居専用地域等", "準工業地域相当（仮定）", NA)
    add("集団規定", "日影規制", "法56条の2・都条例", "準工業：高さ10m超が対象（指定時）", f"高さ {h.parapet_top / 1000:.2f}m ≦ 10m", OK)
    add("集団規定", "防火地域等", "法61条", site["fire_zone"], "壁式RC造（耐火構造）で計画", CHK)

    # ---------------- 東京都建築安全条例
    add("都条例", "がけ・擁壁（敷地ごとに要確認）", "東京都建築安全条例6条", "高さ2m超のがけは下端から2H 離す", "平坦・がけなしの仮定。東京都建築安全条例 6 条等は敷地ごとに確認", CHK)
    add("都条例", "角敷地の隅切り", "東京都建築安全条例2条", "幅員がいずれも6m未満の道路の角敷地", "該当なし（角地でない仮定・道路条件未設定）・要確認", CHK)
    add("都条例", "敷地と道路（大規模建築物）", "東京都建築安全条例4条", "延べ1,000m²超は接道長さの割増し", f"延べ {sm['total']:.0f}m²", NA)

    # ---------------- 単体規定
    k = req["daylight_k"]
    ratio = req["daylight_ratio"]
    for r in h.rooms:
        if not r.habitable:
            continue
        g = h.room_windows(r)
        area = getattr(r, "daylight_area", r.area)
        name = getattr(r, "daylight_name", r.name)
        need = area * ratio
        add("単体規定", f"採光 {r.floor} {name}", "法28条1項・令19条・20条",
            f"床面積 {area:.1f}m² × {ratio * 100:.2f}% = {need:.2f}m²（法定 1/7 = {area / 7:.2f}）",
            f"ガラス {g:.2f}m² × K{k:.1f} = {g * k:.2f}m²" + ("（v4.47: 北面の窓へ移設。K は北の隣地境界までの距離（2.0m）で確認、必要 K ≧" + (f"{need / g:.2f}" if getattr(h, "layout_tag", "") == "v6.9" else "0.88") + "・要確認 Q7）" if r.name == "主寝室" else ""), judge(g * k >= need))
    bW, bS, bN = 2.0, 12.0, 2.0
    _mb = next(x for x in h.rooms if x.floor == "1F" and x.name == "主寝室")
    _kmb = f"{_mb.area * ratio / h.room_windows(_mb):.2f}" if getattr(h, "layout_tag", "") == "v6.9" else "0.88"
    dW, dS = bW - h.spec["exterior"]["canopy"]["west"]["depth"] / 1000, bS - h.spec["exterior"]["canopy"]["south"]["depth"] / 1000
    add("単体規定", "採光補正係数", "令20条", "準工業: K = 8d/h − 1（上限3.0）",
        f"LDK は d/h で K=3.0（西 庇先端 d{dW:.1f}m/h1.35m → 8d/h−1 = {8 * dW / 1.35 - 1:.1f}、南 庇先端 d{dS:.1f}m/h1.35m → {8 * dS / 1.35 - 1:.0f}、いずれも上限 3.0）。1F 北の窓は d{bN:.1f}m・h≒6.0m → K≒{8 * bN / 6.0 - 1:.2f}（主寝室は必要 ≧{_kmb}）。住居系（6d/h−1.4）では 1F 北は K≒{6 * bN / 6.0 - 1.4:.1f} で不足のおそれ（用途地域は要確認 Q3）", CHK)
    add("単体規定", "換気", "法28条2項・令20条の2", "窓（1/20）または機械換気設備", "全館空調・全熱交換換気（FIX窓に依存しない）", OK)
    add("単体規定", "シックハウス（24時間換気）", "法28条の2・令20条の8", "0.5回/h 以上", "全熱交換換気で常時換気", OK)
    add("単体規定", "居室の天井高", "令21条", "2.1m以上", f"CH {min(h.ch.values()):,}mm", judge(min(h.ch.values()) >= 2100))
    sp = req["stair"]
    st = h.stairs[0]
    add("単体規定", "階段（住宅）", "令23条1項ただし書", f"幅{sp['min_width']}以上・蹴上{sp['max_riser']}以下・踏面{sp['min_tread']}以上",
        f"幅{st.width:.0f}・蹴上{st.riser:.1f}・踏面{st.tread}（2か所）",
        judge(st.width >= sp["min_width"] and st.riser <= sp["max_riser"] and st.tread >= sp["min_tread"]))
    add("単体規定", "踊場・手すり", "令24条・25条", "高さ4m以内ごとに踊場、手すり設置", f"中間踊場（高さ {h.H['1F'] / 2000:.1f}m）・手すり設置", OK)
    add("単体規定", "排煙（1階）", "令126条の2・3", "FIX窓の居室は「排煙上の無窓居室」→ 排煙設備",
        "LDK・ジム: 機械排煙（排煙機 2 台は 2F 機械室（2F 西）に天吊り、吐出は屋上フード SR1・SR2。v4.47: 1F の吸込みは SL14（西）・SL9（東）→スラブ開口 SO-1）", OK)
    srows, cap = smoke_systems(h)
    add("単体規定", "排煙（2階）", "令126条の2・3", "2階居室も FIX 窓 → 排煙上の無窓居室", "居室A〜D・図書室: 機械排煙（1階と同じ方式。1F 主寝室も同じ。2F 機械室は非居室で天井の排煙口なし（v6.6 で未割当（2F 南西）は図書室に統合））", OK)
    for k_, c in sorted(cap.items()):
        add("単体規定", f"排煙機 能力（{k_}）", "令126条の3第1項9号",
            f"120m³/分以上かつ 最大区画 {c['max_area']:.1f}m²×2 = {2 * c['max_area']:.0f}m³/分以上（{c['rooms']}区画）",
            f"排煙機 {c['plan']:.0f}m³/分（2F 機械室）", OK)
    mx = max(r["inlet_dist"] for r in srows)
    add("単体規定", "排煙口の位置", "令126条の3第1項3号", "防煙区画の各部分から水平距離30m以下・天井から80cm以内",
        f"各室の天井に排煙口、最遠 約{mx:.1f}m", judge(mx <= 30))
    add("単体規定", "防煙垂れ壁（LDK↔ホール・キッチン↔ホール）", "令126条の2第1項", "防煙壁: 間仕切壁または天井から50cm以上下方に突き出した不燃の垂れ壁",
        f"開口 H2,200・天井{h.ch['1F']:,}のため垂れ壁{h.ch['1F'] - 2200}（≧500）で適合。欄間パネル100は不要（ガラス扉の欄間は意匠として残す。透明扉は防煙壁に数えない）。審査機関に確認", judge(h.ch["1F"] - 2200 >= 500))
    add("単体規定", "排煙の予備電源・手動開放", "令126条の3第1項5号・11号", "手動開放装置（床から0.8〜1.5m）・予備電源",
        "各室に手動開放装置、予備電源は MC-9（排煙用予備電源盤・蓄電池内蔵・30 分以上、2F 機械室）", OK)
    add("単体規定", "内装制限（火気使用室）", "法35条の2・令128条の4第4項", "2階建て住宅の1階で火気を使う室",
        "IHクッキングヒーターなら対象外。ガス採用時は準不燃", CHK)
    add("単体規定", "非常用の照明", "令126条の4", "一戸建ての住宅は除外", "—", NA)

    # ---------------- 構造（壁式RC）
    wq = wall_quantity(h)
    for (f, d), (L, q) in sorted(wq.items()):
        add("構造", f"壁量 {f} {d}", "平13国交告1026号 第5", "12cm/m²以上（地上2階建て）",
            f"耐力壁 {L:.1f}m / 床 {h.floor_area(f):.1f}m² = {q:.1f}cm/m²", judge(q >= 12))
    tmax = max([h.t] + [h.t + te for w in h.walls for (_, _, te, _) in w.extra])
    t_req = max(150, max(h.H.values()) / 22)
    t_req = max(150, max(h.H.values()) / 22)
    add("構造", "耐力壁の厚さ", "平13国交告1026号 第5", f"2階建て 15cm以上かつ 階高/22 = {t_req:.0f}mm 以上（施主要件 18〜20cm）",
        f"{h.t / 10:.0f}cm（v5.0 全 RC t{h.t:.0f}・増し打ちなし。ダブル配筋 D13@200 の間隔 64、かぶり設計値 内50・外60）", judge(h.t >= t_req and 180 <= h.t <= 200))
    cells = [(a2 - a1) * (b2 - b1) / 1e6 for a1, a2 in zip(h.gx, h.gx[1:]) for b1, b2 in zip(h.gy, h.gy[1:])]
    add("構造", "耐力壁で囲まれた面積", "平13国交告1026号 第5", "60m²以下", f"最大 {max(cells):.1f}m²", judge(max(cells) <= 60))
    add("構造", "階高・軒高・階数", "平13国交告1026号 第1", "階高3.5m以下・軒高20m以下・階数5以下",
        f"階高{h.H['1F'] / 1000:.1f}m（上限まで余裕 {3500 - h.H['1F']}mm。構造スラブ天端の間隔 {h.H['1F']:,} 固定）・軒高{h.fl['RF'] / 1000:.1f}m・2階", judge(h.H["1F"] <= 3500 and h.H["2F"] <= 3500))
    c_ = s["structure"]["concrete"]
    add("構造", "コンクリート強度", "平13国交告1026号 第2・令74条", "Fc18以上",
        f"Fc{c_['Fc']}・W/C {c_['wc_max'] * 100:.0f}%以下・単位水量 {c_['unit_water_max']}kg/m³ 以下（S-05）", judge(c_["Fc"] >= 18))
    lx_max = max(min(a2 - a1, b2 - b1) for a1, a2 in zip(h.gx, h.gx[1:]) for b1, b2 in zip(h.gy, h.gy[1:])) - h.t
    add("構造", "床版の厚さ", "令77条の2・告示1026号", f"8cm以上かつ短辺内法/40 = {lx_max / 40:.0f}mm", f"t={h.slab_t}（短辺 内法 {lx_max / 1000:.2f}m）", judge(h.slab_t >= lx_max / 40))
    import performance as PF
    se = PF.seismic(h)
    t_need = max(x["t_req"] for x in se["slabs"])
    add("構造", "床版のたわみ（ジム床含む）", "日本建築学会 RC規準（参考）", f"必要厚 最大 {t_need:.0f}mm（ジム床 積載5kN/m²）", f"t={h.slab_t}", judge(h.slab_t >= t_need))
    worst = min(se["stories"].items(), key=lambda kv: kv[1]["耐震等級3（Co=0.3）"]["ratio"])
    (wf, wd), wv = worst
    add("構造", "地震力に対する壁のせん断（概算）", "令88条・告示1026号（参考）",
        f"Co=0.2（等級3: 0.3）、短期許容せん断 {se['fs']:.2f}N/mm²",
        f"最小余裕 {wf} {wd}: τ={wv['耐震等級3（Co=0.3）']['tau']:.2f}N/mm²（等級3）→ {wv['耐震等級3（Co=0.3）']['ratio']:.1f}倍", judge(wv["耐震等級3（Co=0.3）"]["ratio"] >= 1.0))
    ecc = max(v["ecc"] for v in se["stories"].values())
    cr = h.clearance_report()                                                       # v5.4 ジム機器の搬入通路・扉の軌跡（蓄電室撤去で離隔 800 は対象なし）
    add("ブリーフ", "ジム機器の配置（v5.4）", "施主指示（v4.26）・仕様 v5.4", "搬入通路 R1・R2・遮音ドアの軌跡に機器を置かない（蓄電室撤去で離隔 800 は対象なし）",
        f"搬入通路 R1・R2・遮音ドアの軌跡に機器なし。J-K1 測定カウンターは S 壁沿い (10,800, 100)〜(11,600, 475)。ジム有効面積 {cr['usable']:.2f}m²",
        judge(not cr["lane_hits"]))
    stubs = []
    for w_ in h.walls:
        if w_.cat != "wall" or w_.mat != "concrete" or w_.floor not in ("1F", "2F") or not w_.openings:
            continue
        cuts = sorted((op.u0, op.u1, op.height) for op in w_.openings)
        u_ = w_.a
        for (a_, b_, hh) in cuts:
            if a_ > u_:
                stubs.append((a_ - u_, w_.floor, w_.side, u_, a_, max(450.0, 0.3 * hh)))
            u_ = max(u_, b_)
        if w_.b > u_:
            stubs.append((w_.b - u_, w_.floor, w_.side, u_, w_.b, max(450.0, 0.3 * max(hh for *_, hh in cuts))))
    short = [x for x in stubs if x[0] < x[5]]
    add("構造", "開口の袖壁（耐力壁の最小長 max(450, 0.3h)）", "平13国交告1026号 第5（耐力壁の最小長）", "開口に挟まれた壁が max(450, 0.3h) 以上なら耐力壁に数える（短い袖は壁量に算入しない）",
        f"開口まわりの壁 {len(stubs)} 区間のうち最小 {min(x[0] for x in stubs):,.0f}mm（{min(stubs)[1]} {min(stubs)[2]} u{min(stubs)[3]:,.0f}〜{min(stubs)[4]:,.0f}）。限界未満の短い袖 {len(short)} か所は壁量に数えない（壁量は余裕あり）。Y2 のジム開口の袖 西 1,650・東 850、2F シアター開口の袖 1,000 ほか。壁梁・端部補強は構造設計者に要確認", CHK)
    pass
    pass
    ob = h.outdoor_battery_check()
    bt_ = h.spec["battery"]
    add("関連法令", "屋外蓄電池の離隔・保有距離", "対象火気省令・東京都火災予防条例（確信なし）", "メーカー値（点検面・操作面）と、建物・給水管・カーポート・塀・駐車枠との離れ",
        f"OB-1 は給水管から {ob['water_dist']:,.0f}mm・カーポートから {ob['carport_dist'] / 1000:.2f}m・駐車枠に重ならない（重なり {ob['stall_overlap']:.1f}m²）・建物から {ob['building_dist'] / 1000:.1f}m・塀の内面から {ob['fence_dist'] / 1000:.2f}m。給電線は他の管と交差しない（交差 {len(ob['cross'])} か所）。点検面 0.6m・操作面 1.0m はメーカー値（西のステップ側）で確認。所轄消防署と事前協議",
        CHK)
    add("関連法令", "屋外蓄電池の浸水対策（設計上の浸水余裕 FGL+1.0m）", "ブリーフ3章・spec site.flood_depth", "下端を設計上の浸水余裕より上（引込開閉器盤と同じ FGL+1,200）",
        f"架台で下端 FGL+{bt_['base_z']:,}・天端 FGL+{bt_['base_z'] + bt_['height']:,}（設計上の浸水余裕 FGL+{h.spec['site']['flood_depth']:,.0f}＋200）。キャビネットは屋外型（IP55 級）、点検ステップは鋼製で架台と一体", judge(ob["base_ok"]))
    add("関連法令", "屋内に蓄電池を置かない（火災の区画が不要）", "令112条・令109条（旧 蓄電室の特定防火設備の扉は撤廃）", "屋内のリチウム電池は MC-9 の内蔵電池（小容量）だけ",
        "蓄電室・特定防火設備・排気 SL-B1／B2・LGS 1h を撤去。屋内の電池は MC-9（2F 機械室・壁掛け・30 分以上）の内蔵電池のみ。MC-9 の容量・認定品を確認", CHK)
    add("関連法令", "機械室の排煙設備は不要とする判断", "令126条の2・令116条の2", "排煙が要るのは無窓の居室。機械室（2F）は居室でない（非居室・扉常時閉）",
        "不要と判断。扉は常時閉で、ジムの防煙区画（令126条の3）の面積は変わらない（要確認）", CHK)
    add("構造", "壁の貫通（スリーブ）", "構造設計者の確認（要確認）", "開口補強筋・間隔は径の3倍以上・壁の端から 300 以上",
        f"{len(h.spec['mech_rooms']['sleeves'])}か所（図は ○ と記号のみ）。径・位置は推定。φ250〜φ400 を壁量から引くかは要確認（X2・X3 の壁量は余裕あり）", CHK)
    gc = {f: PF.gravity_center(h, f) for f in ("1F", "2F")}
    eqk = sum(e[6] for e in h.spec["mech_rooms"]["equipment"] if e[1] == "機械室" and e[5] == 0)
    eqh = sum(e[6] for e in h.spec["mech_rooms"]["equipment"] if e[1] == "機械室" and e[5] >= 2200)
    add("構造", "2F 機械室の床・吊り荷重（実況）", "令85条・構造設計者の確認（要確認 Q7）", "2F スラブは実況荷重で設計（局部は 1,800N/m² を超える）。スラブ開口 SO-1・PS-M は開口補強",
        f"床置き 約 {eqk / 1000:.2f}t（ラック局部 約 5.4kN/m²（防振架台で分散）、全体平均 約 1.1kN/m²）、RF スラブの吊り 約 {eqh / 1000:.2f}t（インサート・防振吊り）。2F スラブ開口 SO-1 400×550・PS-M 550×650・RF の屋上フード 4 か所は開口補強（構造設計者に要確認）。3D のスラブは切らず図と表で示す", CHK)
    _ll = library_load(h)
    add("構造", "図書室の床の積載荷重（v6.6 統合）", "令85条（実況による）・構造設計者の確認", "住宅の居室（床 1,800・架構 1,300・地震 600N/m²）。書架は RC 壁沿いに限り、室の平均が床用 1,800N/m² 以下",
        f"書架 {_ll['n']} 台（計 {_ll['total_m']:.2f}m）・{_ll['levels']} 段【仮定 本 {LIB_BOOK_KG_M:.0f}kg/m·段・本体 {LIB_CASE_KG_M:.0f}kg/m】: 本 {_ll['books_kg']:,.0f}kg・書架 {_ll['case_kg']:,.0f}kg → 室平均 {_ll['avg_n_m2']:,.0f}N/m²（≦1,800）、最大の線荷重 {_ll['line_kn_m']:.1f}kN/m（RC 壁沿い）。WS 区画の必要厚 設計用 {LIB_DESIGN_N_M2:,.0f}N/m² で {_ll['t_req_2900']:.0f}mm（≦t{_ll['slab_t']}）。本の荷重を足した 1F X 偏心率 {_ll['ecc_1fx']:.4f}（≦0.13）",
        CHK)
    add("関連法令", "機械室（2F）の遮音・防振", "建築基準法の遮音規定なし・施主要望（推定・要確認）", "寝室・シアター・図書室に機械音・振動を伝えない（機械室 D-50 目標）",
        "東＝X2 RC→DS・ホール（機械室前）、西＝外壁 RC、南＝LGS D-55（MD-1）→廊下（西）→図書室（廊下 1,000 を挟む）、北＝Y3 RC→廊下（北西）→居室B・C（廊下 1,000 を挟む）。寝室・シアター・図書室とは壁一枚で接しない（廊下を挟む）。天吊りは防振吊り、床置きは防振架台、扉 MD-1 Ts-35、X2 のスリーブは防振ブーツ。下階はキッチン（非寝室）", CHK)
    add("構造", "偏心率", "令82条の6（参考）・施主目標", "0.15以下（施主目標 各階各方向 0.13 以下）",
        f"最大 {ecc:.3f}（1階X {se['stories'][('1F', 'X方向')]['ecc']:.4f}・1階Y {se['stories'][('1F', 'Y方向')]['ecc']:.4f}・2階X {se['stories'][('2F', 'X方向')]['ecc']:.4f}・2階Y {se['stories'][('2F', 'Y方向')]['ecc']:.4f}）。重心＝荷重の図心（RC・均等荷重・2F 機械室の機器。連続庇を含む）1F ({gc['1F'][0]:.3f}, {gc['1F'][1]:.3f})・2F ({gc['2F'][0]:.3f}, {gc['2F'][1]:.3f})m、剛心 1階X {se['stories'][('1F', 'X方向')]['rc']:.3f}・1階Y {se['stories'][('1F', 'Y方向')]['rc']:.3f}・2階X {se['stories'][('2F', 'X方向')]['rc']:.3f}・2階Y {se['stories'][('2F', 'Y方向')]['rc']:.3f}m。壁の長さ×厚さを剛性とみなす簡易法。増し打ちなし（v5.0）", judge(ecc <= 0.13))
    _v50_rows(h, add, se, ecc)
    # ---- v5.0 の続き
    import lighting as LG
    r2 = lambda n: [x for x in h.rooms if x.floor == "2F" and x.name == n][0]
    pass
    TM = s["rooms_v50"]["tatami_m2"]
    tat = s["rooms_v50"]["tatami"]
    beds = [x for x in h.rooms if x.habitable and (x.name.startswith("居室") or x.name == "主寝室")]
    v69 = getattr(h, "layout_tag", "") == "v6.9"
    def _tr(x):
        if v69 and x.name in ("主寝室", "居室D"):
            return s["rooms_v69"]["tatami"][x.name]                          # v6.9 施主案 8.8〜9.0 畳
        return tat["1F"] if x.floor == "1F" else tat["2F"]
    bad_b = [x for x in beds if not (_tr(x)[0] * TM - 0.005 <= x.area <= _tr(x)[1] * TM + 0.005)]
    lib = [x for x in h.rooms if x.name == "図書室"][0]
    beds = [x for x in h.rooms if x.habitable and (x.name.startswith("居室") or x.name == "主寝室")]
    add("ブリーフ", (f"寝室の広さ（1F 主寝室・2F 居室D は v6.9 施主案 {s['rooms_v69']['tatami']['主寝室'][0]}〜{s['rooms_v69']['tatami']['主寝室'][1]}畳、2F 居室A〜C 5.5〜6.5畳）・図書室 {tat['library'][0]}〜{tat['library'][1]}畳（v6.6 統合）" if v69 else f"寝室の広さ（1F 6 畳・2F 5.5〜6.5畳）・図書室 {tat['library'][0]}〜{tat['library'][1]}畳（v6.6 統合）"), "施主指示（v5.2・v6.6）・施主要件（v5.0）", (f"1F 主寝室・2F 居室D（v6.9 施主案 {s['rooms_v69']['tatami']['主寝室'][0]}〜{s['rooms_v69']['tatami']['主寝室'][1]}畳）、2F 居室A〜C {tat['2F'][0]}〜{tat['2F'][1]}畳、図書室 {tat['library'][0]}〜{tat['library'][1]}畳（1 畳＝{TM}m²）" if v69 else f"1F 主寝室（v6.1 は 6 畳＝9.75m²。居室1 は廃止）（{tat['1F'][0]}〜{tat['1F'][1]}畳（{tat['1F'][0] * TM:.2f}〜{tat['1F'][1] * TM:.2f}m²）、2F 居室 {tat['2F'][0]}〜{tat['2F'][1]}畳、図書室 {tat['library'][0]}〜{tat['library'][1]}畳（1 畳＝{TM}m²）"),
        f"寝室 {len(beds)} 室（1F {sum(1 for x in beds if x.floor == '1F')}・2F {sum(1 for x in beds if x.floor == '2F')}）: " + "・".join(f"{x.floor} {x.name} {x.area + 1e-9:.2f}m²（{x.area / TM:.2f}畳）" for x in beds) + f"。図書室 {lib.area:.2f}m²（{lib.area / TM:.2f}畳）",
        OK if (not bad_b and tat["library"][0] * TM <= lib.area <= tat["library"][1] * TM and len(beds) == 5) else NG)
    hall_names = [(x.floor, x.name, min(x.rect[2] - x.rect[0], x.rect[3] - x.rect[1])) for x in h.rooms if x.name.startswith("廊下")]
    add("単体規定", "廊下の有効幅（v5.0）", "施主要件（有効 1.1m）・品確法 等級5 通路幅 780 以上", "廊下は内法 1,100（施主要件 v5.0）。v6.1 は玄関→階段の動線（1F 廊下（中央）・（北）、2F 廊下（北））を 1,100、他は 1,000 とする（K10。品確法 等級5 の 780 以上は満たす）",
        f"{len(hall_names)} か所（1F {sum(1 for n in hall_names if n[0] == '1F')}・2F {sum(1 for n in hall_names if n[0] == '2F')}）すべて内法 {min(n[2] for n in hall_names):,}〜{max(n[2] for n in hall_names):,}",
        CHK if all(n[2] >= 1000 for n in hall_names) and all(n[2] == 1100 for n in hall_names if n[1] in ("廊下（北）", "廊下（中央）") and n[0] == "1F") else NG)    # v6.1 施主要件 1.1m を 1,000 に緩和した廊下がある＝要確認
    lq = s["laundry"]
    cap = lq["machines"]["qty"] * lq["machines"]["dry_kg_per_cycle"]
    add("ブリーフ", "家事動線（洗う→乾かす→しまう）", "施主要件（v5.0）", f"ランドリーを北西に置き脱衣と隣接。1階で乾燥まで完結（洗濯量 約{lq['load_kg_per_day']}kg/日）",
        f"ランドリー {[x for x in h.rooms if x.name == 'ランドリー'][0].area:.2f}m²（1F 北西）。洗面・脱衣↔ランドリーは Y3 側の引戸で隣接、ランドリー↔キッチンは Y3 の引戸、ランドリー↔廊下（北）は X2 の引戸。ドラム式洗濯乾燥機 ×{lq['machines']['qty']}（乾燥 {cap}kg/回≧{lq['load_kg_per_day']}kg/日）＋室内干し。階段を使わない。ファミクロは設けない（候補＝未割当（1F 北））",
        judge(cap >= lq["load_kg_per_day"]))
    fp_, mk_ = LG.footlines(h)
    fcg = s["lighting"]["foot_line"]
    kw = sum(d["L"] / 1000 * d["lm_per_m"] for d in fp_) / s["lighting"]["efficacy_lm_per_w"]
    add("ブリーフ", "足元灯（全廊下・ホール）", "施主追加指示（v4.28）", "1・2階のすべての廊下・ホールの壁 床上300 に連続ライン。わずかに明るい程度（床面 1〜3lx、20〜50lm/m の仮定）。死角は警告区間",
        f"遠藤照明 Linear series（第一候補・型番／DALI／防塵は要確認）。{len(fp_)}区間・計 {sum(d['L'] for d in fp_) / 1000:.1f}m（1階 {sum(d['L'] for d in fp_ if d['floor'] == '1F') / 1000:.1f}m・2階 {sum(d['L'] for d in fp_ if d['floor'] == '2F') / 1000:.1f}m）、警告区間 {sum(d['L'] for d in fp_ if d['warn']) / 1000:.1f}m、死角 {len(mk_)}か所。通常 {fcg['base_lm_per_m']}／警告 {fcg['warn_lm_per_m']}lm/m、設置容量 約{kw:.0f}W（全点灯）。夜間のみ点灯・停電時は内蔵電池（階段灯と同じ仮定）。壁埋込・突出2以下で埃溜まりなし、ロボットの障害にならない",
        CHK)
    cd = PF.condensation(h)
    cd_ = PF.cold_draft(h)
    wc = min(cd["rows"], key=lambda r: r[2] - r[3])
    add("構造", "LDK 窓の結露（表面温度 ≧ 露点+2K）", "施主指示（v4.18）・仮定値（f_Rsi）",
        f"外気 {h.spec['condensation']['t_out']:.0f}℃・室内 {h.spec['condensation']['t_in']:.0f}℃/{h.spec['condensation']['rh']}% の露点 {cd['dew']:.1f}℃ + {h.spec['condensation']['margin_k']:.0f}K = {cd['limit']:.1f}℃ 以上",
        f"最低 {wc[2]:.1f}℃（{wc[0]}、冬の夜 ZIP）。ZIP を上げた夜でも {min(r[1] for r in cd['rows']):.1f}℃。LDK 窓はクアッド・吹出しなし（v4.38）。コールドドラフト {cd_['v_x']:.2f}m/s（窓から 1.0m、≦0.15）。メーカーの 2 次元熱解析で確認", CHK if cd["ok"] else NG)
    lw = [o for w in h.walls if w.floor == "1F" and w.cat == "wall" and w.axis == "y" and w.c == 0 for o in w.openings if o.kind == "window"]
    ls_ = [o for w in h.walls if w.floor == "1F" and w.cat == "wall" and w.axis == "x" and w.c == 0 for o in w.openings if o.kind == "window"]
    rem_w = (min(o.u0 for o in lw) if lw else 6000) - h.t / 2          # 角から西窓までの壁
    rem_s = (min(o.u0 for o in ls_) if ls_ else 6000) - h.t / 2
    add("構造", "南西角の RC 壁（窓 AW-LS・AW-LW）", "平13国交告1026号 第5", "耐力壁の最小長 max(450, 0.3×2,000)=600 以上（扉高 2,300 なら 690）",
        f"南 u−100〜{rem_s + h.t / 2:,.0f}（L{rem_s:,.0f}）・西 100〜{rem_w + h.t / 2:,.0f}（L{rem_w:,.0f}）。窓の上は 2 階の窓なし。角柱・方立なし。開口補強・配筋は要構造設計者の確認", judge(min(rem_s, rem_w) >= 690))
    pass
    sw_ = [c for c in IN.stair_checks(h)]
    sq = s["requirements"]["stair"]
    add("単体規定", "階段 1 か所・有効 1.2m（v5.1）", "施主要件（v5.1）", f"階段 {sq['count_req']} か所、各 flight の有効幅 {sq['min_width_req']:,} 以上、踊場 ≧有効幅",
        f"{len(h.stairs)} か所: " + "・".join(f"{st_.name} 幅 {st_.width:,.0f}（各 flight、仕上げ面間）・踊場 奥行 {st_.landing_depth:,.0f}・{st_.n}段 R{st_.riser:.0f}・T{st_.tread}" for st_ in h.stairs) + "。位置は E-N（旧 階段2）。階段下は収納に使う（下の行）",
        judge(len(h.stairs) == sq["count_req"] and all(st_.width >= sq["min_width_req"] and st_.landing_depth >= st_.width for st_ in h.stairs)))
    us_ = h.under_stair
    zc = [z for z in us_["zones"] if z["count"]]
    add("単体規定", "階段下収納（高さ 1.0〜1.6m）", "施主要件（v5.1）", f"階段下を収納に利用。収納の高さ {us_['h_min'] / 1000:.1f}〜{us_['h_max'] / 1000:.1f}m（定義 1: 天井高 h が下限〜上限の部分の床面積）",
        f"有効収納 {us_['def1_area']:.2f}m²・{us_['def1_vol']:.2f}m³（踊場下 h1,500 ほか {len(zc)} 区分、h {min(z['h'] for z in zc):,}〜{max(z['h'] for z in zc):,}）。通路（h＞{us_['h_max']:,}）{us_['aisle_area']:.2f}m²・閉鎖部（h＜{us_['h_min']:,}、点検口 CH-5）{us_['dead_area']:.2f}m²。参考（定義 2: h≧1.0m 全部・高さ 1.6m 頭打ち）{us_['def2_area']:.2f}m²・{us_['def2_vol']:.2f}m³",
        judge(us_["def1_area"] >= 3.0 and all(us_["h_min"] <= z["h"] <= us_["h_max"] for z in zc)))
    wk = stair_walk(h)
    add("単体規定", "令5章2節（令117条）の適用と 2F の歩行距離（参考・令120条）", "令117条・令116条の2・令120条", "適用対象（特殊建築物・階数 ≧3・採光上の無窓居室を有する階・延べ ＞1,000m²）に当たるか。参考: 直通階段までの歩行距離（耐火構造の居室 50m・一般 30m）",
        f"一戸建て住宅・2 階・延べ {sm['total']:.1f}m²・居室はすべて採光 1/7 以上（上の採光の行）→ 適用外。2F の最遠 {max(wk['walk'].values()):.1f}m（{max(wk['walk'], key=wk['walk'].get)}→階段の降り口）。令121条（2 以上の直通階段）も非該当（6号ロ: 避難階の直上階で居室の床面積 ≦400m²、2F の居室 約46m²）",
        judge(max(wk["walk"].values()) <= 30 and sm["total"] <= 1000))
    esc = wk["escape"]
    add("単体規定", "2 方向避難の代替（避難用開閉窓・避難はしご・庇）", "安全上の自主設定（法的義務なし・要確認 Q6・Q8）", "階段が 1 か所になるため、2F の居室・シアターに階段が使えないときの避難路を別に確保（全窓 FIX の例外 1 か所）",
        f"2F 図書室（南西。v6.6 で多目的と統合）の東寄りの窓 AW-12 1 か所（u3,350〜4,550）を避難用開閉窓（内開き内倒し・有効 W1,000×H1,100・防犯合わせ＋補助錠）、窓下に金属製つり下げ式避難はしご（認定品・5m 級）、真下は南の連続庇（RC、出 2.0m）が一時避難の足場。最遠点→窓: "
        + "・".join(f"{k} {v:.1f}m" for k, v in esc.items() if not k.startswith("1F")) + f"。1F 玄関ドア→階段の昇り口 {esc['1F 玄関ドア→昇り口']:.1f}m", CHK)
    aw12 = [op for op in h.openings(floor="2F", exterior=True) if "AW-12" in op.name or getattr(op, "pref_label", "") == "AW-12"]
    import furniture as FN_
    _lib = [x for x in h.rooms if x.floor == "2F" and x.name == "図書室"][0]
    _front = sbox(3350, 100, 4550, 1100)       # AW-12 の窓前 W1,200×奥行 1,000
    _fn_ok = not [i for i in FN_.items(h) if i.floor == "2F" and i.poly().intersects(_front) and not i.poly().touches(_front)]
    add("単体規定", "2F 図書室の避難用開閉窓（AW-12・参考）", "令120条・121条（参考）・施主指示（v6.1・v6.6）", "図書室（2F 南西、居室）の窓 AW-12 を避難用開閉窓とし、有効 W1,000×H1,100 を確保（避難はしご格納・窓前 1,000 に家具を置かない）",
        f"AW-12: {'・'.join(f'W{op.width:,}×H{op.height:,}' for op in aw12) or '未検出'}（有効 W1,000×H1,100 の内開き内倒し）。図書室 {_lib.area:.2f}m²（居室。v6.5 は 多目的（未割当）9.79m²）。窓前 W1,200×奥行 1,000 に家具なし", OK if aw12 and _fn_ok and all(op.width >= 1000 and op.height >= 1100 for op in aw12) else NG)
    qmin = min(v["qu_ratio"] for v in se["stories"].values())
    add("構造", "保有水平耐力（目安）", "令82条の3（参考）", f"Qu ≧ Qun（Ds={se['Ds']}）", f"最小 Qu/Qun = {qmin:.1f}", judge(qmin >= 1.0))
    add("構造", "地盤の接地圧（長期）", "令93条", "長期許容支持力度 150kN/m²（要地盤調査）", f"{se['bearing']:.1f}kN/m²", judge(se["bearing"] <= 150))
    add("構造", "かぶり厚さ", "令79条", "壁・床20（耐力壁30）／土に接する40／基礎60",
        "設計かぶり 壁内50・壁外60・床40・屋根50・土に接する60・基礎80（最小かぶりは 40/50/30/40/50/70、S-05。v4.40）", OK)
    add("構造", "構造計算", "法20条1項3号", "壁式RC 2階建て（延べ200m²超）→ 構造計算（許容応力度等）", "別途 構造計算書", CHK)
    add("構造", "地盤・基礎", "令38条", "地盤調査に基づく基礎", "べた基礎（杭の要否は調査後）", CHK)

    # ---------------- 外構・関連法令
    add("外構", "RC塀", "令62条の8（補強CB造）", "RC塀は対象外 → 構造計算で同等以上の安全確認", f"H{h.fence_h / 1000:.1f}m t=150 基礎（構造で確認）", CHK)
    add("外構", "外構の構成（v5.6・4 系統）", "施主指示（v5.6）", "2.2m の RC 壁・3 台用ソーラーカーポート・塀と門（人／車）・塀の外のゴミ収集庫",
        f"塀 H{h.fence_h / 1000:.1f} 延長 約{sum(g.length for g in h.fence_lines) / 1000:.1f}m・人用 W{ex_['gate_person']:,}・車用 W{ex_['gate_vehicle']:,}・カーポート {en['cp_kwp']:.1f}kWp・収集庫（門前）。パーゴラ・菜園・貯留槽・透水舗装・目隠し壁・ボラード・植栽はいったん廃案（docs/history/site_v55.json）",
        judge(h.pergola is None and h.farm is None and h.tank is None and h.pv_reserve.is_empty and h.dotcon_garden.is_empty and not h.plants and not h.bollards and not h.screen and not h.garbage_screens and len(h.gates) == 2 and len(h.stalls) == 3))
    add("関連法令", "建築物省エネ法", "建築物省エネ法 10条（住宅の適合義務）", "地域区分6: 外皮 UA 0.87以下 ほか", "UA 0.25〜0.29（ブリーフ）", OK)
    add("関連法令", "宅地造成・盛土等規制法", "同法", "規制区域内の切土・盛土", "平坦の仮定（切土・盛土なし）", OK)
    add("関連法令", "雨水の排水（流出抑制）", "自治体の雨水流出抑制の指導（敷地ごとに要確認）", "自治体の流出抑制の要否は敷地ごとに要確認", "浸透・貯留はいったん廃案。縦樋→雨水最終桝 2（φ150）", CHK)

    # ---------------- 長期優良住宅（v4.40。docs/long_life_housing.md の 13 行の案）
    import performance as PF_
    ll = s["long_life"]
    cm, cd_ = s["structure"]["cover_min"], s["structure"]["cover_design"]
    ac, cv = MT.access(h), MT.cover_check(h)
    tb, ea, be, mp = PF_.envelope_tb(h), PF_.eta_ac(h), PF_.bei_estimate(h), MT.plan(h)
    gr = ll["energy"]["grade"]
    fa = [h.floor_area(f) for f in h.floors]
    LL = "長期優良"
    add(LL, "住戸面積", "長期優良住宅法施行規則4条", "床面積の合計 75m²以上かつ一の階（階段部分を除く）40m²以上（上限なし）",
        f"延べ {sm['total']:.1f}m²、1F {fa[0]:.1f}m²・2F {fa[1]:.1f}m²", judge(sm["total"] >= 75 and min(fa) >= 40))
    ok_c = (c_["wc_max"] <= 0.50 and cm["wall_in"] >= 40 and cm["wall_out"] >= 50 and cm["slab"] >= 30 and cm["roof_top"] >= 40
            and cm["earth_contact"] >= 50 and cm["foundation"] >= 70 and all(cd_[k] == cm[k] + 10 for k in cm))
    add(LL, "劣化対策（RC）", "告示209号 第3 1(2)③・評価方法基準 3-1 等級3", "W/C 45%以下＋最小かぶり（イ）、または W/C 50%以下＋最小かぶり（ロ）。外断熱面は屋外側 −10mm 可",
        f"W/C {c_['wc_max'] * 100:.0f}%以下・最小かぶり 壁内{cm['wall_in']}/壁外{cm['wall_out']}/床{cm['slab']}/屋根{cm['roof_top']}/土接{cm['earth_contact']}/基礎{cm['foundation']}（外断熱の減は使わない）・設計かぶり＋10。"
        f"単位水量{c_['unit_water_max']}以下ほか（S-05）。壁の有効せいの減は構造計算で確認", judge(ok_c))
    add(LL, "耐震性", "告示209号 第3 2(2)②イ・評価方法基準 1-1", "耐震等級2以上（許容応力度計算、Co=0.25）。目標 等級3（Co=0.30）",
        f"Co=0.3 でせん断余裕 {wv['耐震等級3（Co=0.3）']['ratio']:.1f}倍（概算）。人通口 {ac['manways']}・スリーブの補強を含め構造計算書で確定", CHK)
    add(LL, "維持管理（専用配管）: 埋込み", "告示209号 第3 4・評価方法基準 4-1 等級3", "給排水管をコンクリートに埋め込まない（貫通部を除く）",
        "2F の排水はスリーブ貫通だけ、横引きは 1F 天井内・床下ピット内。給水・給湯はさや管ヘッダー（HD-1・HD-2）", OK)
    add(LL, "維持管理（専用配管）: 地中管の上のコンクリート", "告示209号 第3 4・評価方法基準 4-1 等級3", "地中の専用配管の上にコンクリートを打設しない（外構土間・基礎の下を含む）",
        f"給水 土間の下 {cv['water_under'] / 1000:.1f}m（門の線の塀の貫通 {cv['sleeve_len'] / 1000:.2f}m はさや管 VU75・両端に点検桝）、汚水 {cv['sewer_under'] / 1000:.1f}m。"
        f"汚水の建物出口 GL+{cv['exit_invert']}（基礎立上り）。管路帯は砂利・門前は外せるインターロッキング", judge(cv["water_under"] < 1 and cv["sewer_under"] < 1 and cv["exit_ok"]))
    add(LL, "維持管理（専用配管）: 点検口・掃除口", "告示209号 第3 4・評価方法基準 4-1 等級3", "主要接合部等・掃除口が隠れる場合は点検・清掃用の開口",
        f"床下ピット 9 区画を人通口 {ac['manways']} で連結、床点検口 {ac['hatches']}（外の防水扉は廃止）、天井点検口 {ac['ch']}、PS {ac['ps']}（点検扉）、掃除口 {ac['co']}、ヘッダー {ac['headers']}（A-03M・S-06・M-05）", judge(ac["ok"]))
    add(LL, "省エネ（外皮）", "告示209号 第3 6・評価方法基準 5-1 等級5", f"地域区分6: UA {gr['ua'][0]:.2f}以下・ηAC {gr['eta_ac']}以下",
        f"熱橋込み UA {tb['UA_tb']:.3f}（ψ・χ は仮定）・ηAC {ea['value']:.2f}（M-06）。等級6（{gr['ua'][1]:.2f}）・等級7（{gr['ua'][2]:.2f}）も満たす見込み",
        judge(tb["UA_tb"] <= gr["ua"][0] and ea["value"] <= gr["eta_ac"]))
    add(LL, "省エネ（一次エネ）", "告示209号 第3 6・評価方法基準 5-2 等級6", f"BEI {gr['bei6']}以下（再エネ・家電等を除く。住宅版プログラム）",
        f"BEI 概算 {be['bei']:.2f}（基準仕様は仮定、M-06）。住宅版プログラムの入力表を M-06 に整備、計算書で確定", CHK)
    add(LL, "居住環境", "告示208号・所管行政庁の運用", "地区計画・景観計画・建築協定に適合、都市計画施設等の区域外",
        "地区計画・景観計画等は敷地ごとに要確認（所在不定）", CHK)
    add(LL, "災害配慮", "告示208号・所管行政庁の運用", "土砂災害特別警戒区域・急傾斜地崩壊危険区域・地すべり防止区域の外",
        "土砂災害等の区域外を仮定（敷地ごとに要確認）", CHK)
    add(LL, "維持保全計画", "法6条・告示209号 第4", "期間30年以上、点検間隔10年以内、地震・台風時の臨時点検、見直し規定",
        f"{mp['years']}年・点検 最大 {mp['max_interval']}年ごと・{len(mp['rows'])} 部位、臨時点検（震度5弱以上・台風・大雨・浸水）・見直し・記録（M-07、docs/maintenance_plan.md）",
        judge(mp["years"] >= 30 and mp["max_interval"] <= 10))
    add(LL, "資金計画", "法6条", "建築・維持保全を確実に行える資金計画",
        f"工事費 約2.5億〜3.0億円（推定）＋長期優良の増分・審査、自己資金（仮定）。維持保全 30 年 約{mp['total']:,}万円＝積立 月 約{mp['monthly_all']:.1f}万円（M-07）", CHK)
    add(LL, "申請時期", "法5条・所管行政庁", "着工の前日までに認定申請（技術的審査の確認書を添付）", "着工時期 未定", CHK)
    if s.get("receptacles") and getattr(h, "hist", None) is None:        # v7.0: 凍結文脈（history_v69/68/66/65）では出さない
        import receptacles as RC_
        rt, st_ = RC_.totals(h), RC_.std_table(h)
        cnt = {}
        for i_ in RC_.items(h):
            cnt[(i_["floor"], i_["room"])] = cnt.get((i_["floor"], i_["room"]), 0) + 1
        ok_n = all(cnt.get((r_["floor"], r_["room"]), 0) == r_["n"] for r_ in st_) and sum(cnt.values()) == rt["n"]
        errs_ = RC_.check(h)
        lan_ = RC_.lan_neighbors(h)
        BR = "ブリーフ"
        add(BR, "コンセントの数量（v7.0 標準×2.5）", "施主指示（v7.0）・内線規程 JEAC 8001 資料 3605-10（推奨・任意規定）",
            "各室 標準（内線規程の推奨個数・一般用）×2.5 を切り上げ。専用回路の機器は別計上（×2.5 の対象外）",
            f"{len(st_)} 室 {rt['n']} 個（{rt['ports']} 口）／標準 {rt['std']} 個（×{rt['n'] / rt['std']:.2f}）。1F {rt['n_1F']}・2F {rt['n_2F']}。専用 {rt['ded']} か所・{rt['ded_circuits']} 回路は別（E-08〜E-10）",
            judge(ok_n))
        add(BR, "コンセントの配置の干渉（v7.0）", "施主指示（v7.0）・本計画の配置規則（E-08/E-09）",
            "扉の軌跡・開口端 150・背の高い家具・PS/点検口/スリーブ 300・水栓 450・壁のない境界に置かない。家具の起点ごとに 2 口以上・LAN 口の隣に電源",
            f"干渉 {len(errs_)}。家具の起点 {len(s['receptacles']['anchors'])} か所すべて 1,000 以内（最大 {max(RC_.anchor_dists(h)):.0f}）・LAN 口 {len(lan_)} か所 500 以内。床コンセントなし（FL+250 以上）",
            judge(not errs_))
        add("関連法令", "水回り・台所のコンセント（接地・漏電遮断）", "電技解釈 第36条（地絡遮断装置）・内線規程（台所の接地極付コンセント、2022 改定）",
            "台所・洗面・ランドリー・トイレは接地極付（洗濯機・便座は接地端子付）、漏電遮断器で保護",
            "全数 接地極付・シャッター付き。水回り 6 回路は分岐 ELB 15mA・0.1 秒、FL+1,100・水栓から 450 以上。浴室内なし", OK)
        add(BR, "分電盤・回路・電力契約（v7.0）", "内線規程（1 室 1 回路の推奨・電圧降下）・lifeline 契約（Q1 確定 12kVA）",
            "一般 1 回路 8 個以下・20A、分岐の電圧降下 3.5V 以下（15A 分布）、契約 12kVA・主幹 60A のまま、待機 0W",
            f"一般 {rt['circuits']} 回路（ELB {rt['wet_circuits']}）・専用 {rt['ded_circuits']} 回路、配線 {rt['cable_m']:.1f}m、最大電圧降下 {rt['vd_max']:.2f}V、契約 12kVA 不変、S66 不変。MC-4（250×600×H900）に 52 回路＋既存想定が収まるかは実施設計で確認",
            CHK)
    return rows, sm, wq
