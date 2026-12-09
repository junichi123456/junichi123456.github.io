"""日影（太陽光パネルの影損失）と視線（敷地外から玄関が見えるか）の検討。

障害物は鉛直プリズム（2D ポリゴン＋下端高さ・上端高さ）で表し、
光線・視線との交差を厳密に求める（2D の交差区間で高さの範囲が重なるか）。
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon, box
from shapely.strtree import STRtree

LAT = 35.667            # 仮定の緯度（東京近郊・地域区分 6 の代表）


class Prisms:
    def __init__(self, items):
        self.items = [(p, z0, z1, name) for p, z0, z1, name in items if p.is_valid and not p.is_empty]
        self.tree = STRtree([it[0] for it in self.items])

    def blocked(self, a, b, za, zb):
        """3D 線分 a(za)→b(zb) がいずれかの障害物を通るか。"""
        seg = LineString([a, b])
        L = seg.length
        if L == 0:
            return None
        for idx in self.tree.query(seg):
            poly, z0, z1, name = self.items[int(idx)]
            inter = seg.intersection(poly)
            if inter.is_empty:
                continue
            parts = getattr(inter, "geoms", [inter])
            for part in parts:
                coords = list(part.coords) if hasattr(part, "coords") else []
                if not coords:
                    continue
                ts = [seg.project(Point(c)) / L for c in coords]
                t0, t1 = min(ts), max(ts)
                if t1 - t0 < 1e-6 and part.geom_type != "Point":
                    continue
                zlo = za + (zb - za) * t0
                zhi = za + (zb - za) * t1
                lo, hi = min(zlo, zhi), max(zlo, zhi)
                if hi >= z0 and lo <= z1:
                    return name
        return None


# ---------------------------------------------------------------- 日射
def sun_positions(step_h=0.5):
    """各月21日の太陽位置（高度, 方位[南=0, 西=+]）と重み（快晴時の法線面直達日射）。"""
    phi = math.radians(LAT)
    out = []
    for m in range(12):
        n = 21 + int(30.4 * m)
        d = math.radians(23.45 * math.sin(math.radians(360 * (284 + n) / 365)))
        t = 4.0
        while t <= 20.0:
            H = math.radians(15 * (t - 12))
            sa = math.sin(phi) * math.sin(d) + math.cos(phi) * math.cos(d) * math.cos(H)
            if sa > 0.05:
                alt = math.asin(sa)
                az = math.atan2(math.sin(H), math.cos(H) * math.sin(phi) - math.tan(d) * math.cos(phi))
                am = 1 / sa
                dni = 1000 * 0.7 ** (am ** 0.678)
                out.append((alt, az, dni, m + 1))
            t += step_h
    return out


def shading_loss(h, rect, z_panel, tilt_deg, obstacles, nx=6, ny=4, diffuse=0.4):
    gam = math.radians(getattr(h, "facade_az", 0.0))       # 建物（パネル）の向き: 真南から西回り
    """パネル面（rect, 高さ z_panel）の年間影損失率（直達のみ影響、散乱 diffuse は損失なしと仮定）。"""
    x0, y0, x1, y1 = rect
    tilt = math.radians(tilt_deg)
    pts = [(x0 + (i + 0.5) * (x1 - x0) / nx, y0 + (j + 0.5) * (y1 - y0) / ny) for i in range(nx) for j in range(ny)]
    tot = lost = 0.0
    by_month = {}
    for alt, az, dni, m in sun_positions():
        azl = az - gam                                       # 建物座標系での太陽方位
        cos_inc = math.sin(alt) * math.cos(tilt) + math.cos(alt) * math.sin(tilt) * math.cos(azl)
        if cos_inc <= 0:
            continue
        w = dni * cos_inc
        dx, dy = -math.sin(azl) * math.cos(alt), -math.cos(azl) * math.cos(alt)
        horiz = math.cos(alt)
        reach = 60000.0
        n_sh = 0
        for (px, py) in pts:
            zp = z_panel + (py - y0) * math.tan(tilt)
            b = (px + dx / horiz * reach, py + dy / horiz * reach)
            zb = zp + reach * math.tan(alt)
            if obstacles.blocked((px, py), b, zp, zb):
                n_sh += 1
        frac = n_sh / len(pts)
        tot += w
        lost += w * frac
        bm = by_month.setdefault(m, [0.0, 0.0])
        bm[0] += w
        bm[1] += w * frac
    direct_loss = lost / tot if tot else 0
    return dict(direct_loss=direct_loss, loss=direct_loss * (1 - diffuse),
                by_month={m: (v[1] / v[0] if v[0] else 0) for m, v in sorted(by_month.items())})


def solar_obstacles(h):
    items = []
    o = h.outer_dims()
    items.append((box(o[0], o[1], o[2], o[3]), -1e4, h.parapet_top, "本館"))
    for pts in h.neighbors:
        p = Polygon(pts)
        c = p.representative_point()
        g = h.ground(c.x, c.y)
        items.append((p, g - 100, g + 6500, "隣接建物（高さ6.5m仮定）"))
    for (a0, b0, a1, b1) in h.screen:
        items.append((box(a0, b0, a1, b1), h.fgl - 400, h.screen_top, "目隠し壁"))
    items += fence_prisms(h)
    bt = h.spec["battery"]                      # v5.5: 屋外蓄電池 OB-1（2 台。架台で下端 FGL+base_z、天端 FGL+base_z+height）
    for u in bt["units"]:
        items.append((box(*u["rect"]), h.fgl, h.fgl + bt["base_z"] + bt["height"], "屋外蓄電池 OB-1"))
    return Prisms(items)


def fence_prisms(h, gates_open=True):
    items = []
    for ln in h.fence_lines:
        L = ln.length
        d = 0.0
        while d < L - 1:
            d2 = min(L, d + 2000)
            seg = LineString([ln.interpolate(d).coords[0], ln.interpolate(d2).coords[0]])
            c = seg.interpolate(0.5, normalized=True)
            off = seg.parallel_offset(h.fence_t / 2, "left")
            if not h.fence_poly.contains(off.interpolate(0.5, normalized=True)):
                off = seg.parallel_offset(h.fence_t / 2, "right")
            items.append((off.buffer(h.fence_t / 2 + 20, cap_style=2), -1e4, h.fence_top(c.x, c.y), "RC塀"))
            d = d2
    if not gates_open:                       # 門扉を閉じた状態（門扉は塀と同じ高さの目隠し扉）
        for name, a, b in h.gates:
            seg = LineString([a, b])
            c = seg.interpolate(0.5, normalized=True)
            items.append((seg.buffer(h.fence_t / 2 + 20, cap_style=2), -1e4, h.fence_top(c.x, c.y), name))
    return items


def pv_shading(h):
    obs = solar_obstacles(h)
    r_pg = None                                  # v5.6 ソーラーパーゴラは廃案（h.pergola is None）
    if h.pergola is not None:
        pg = h.spec["exterior"]["solar_pergola"]
        z_pg = max(h.fgl, h.ground((h.pergola[0] + h.pergola[2]) / 2, (h.pergola[1] + h.pergola[3]) / 2)) + pg["height"] + 100
        r_pg = shading_loss(h, h.pergola, z_pg, pg["tilt"], obs)
    cp = h.spec["exterior"]["carport"]
    r_cp = shading_loss(h, h.carport, h.fgl + cp["h"] + 100, 3, obs)
    return dict(pergola=r_pg, carport=r_cp)


# ---------------------------------------------------------------- 視線
def view_obstacles(h, with_screen=True, gates_open=True):
    items = []
    o = h.outer_dims()
    items.append((box(o[0], o[1], o[2], o[3]), -1e4, h.parapet_top, "本館"))
    items += fence_prisms(h, gates_open)
    if with_screen:
        for (a0, b0, a1, b1) in h.screen:
            items.append((box(a0, b0, a1, b1), h.fgl - 400, h.screen_top, "目隠し壁"))
    for r in getattr(h, "garbage_screens", []):
        items.append((box(*r), h.fgl - 400, h.garbage_screen_top, "ゴミ置き目隠し壁"))
    cp = h.carport
    items.append((box(*cp), h.fgl + 2400, h.fgl + 2650, "カーポート屋根"))
    for r in getattr(h, "canopies", []):
        items.append((box(*r), h.canopy_z, h.canopy_z + h.canopy_t, "庇"))
    return Prisms(items)


def edge_class_of(h, x, y):
    best = None
    for (a, b, k), c in zip(h.site_edges, h.edge_class):
        d = LineString([a, b]).distance(Point(x, y))
        if best is None or d < best[0]:
            best = (d, c)
    return best[1]


def entrance_visibility(h, eye=1500, with_screen=True, step=1000, only=None, gates_open=True):
    """敷地境界の外側 1.5m の線上（道路・隣地）から、玄関ドア面が見えるか。"""
    door = h.entrance
    y_face = -h.t / 2 - h.ins - 20
    targets = [(door.u0 + (door.u1 - door.u0) * fx, y_face, h.fl["1F"] + dz)
               for fx in (0.1, 0.5, 0.9) for dz in (300, 1100, 1900)]
    return visibility(h, targets, eye, with_screen, step, only, gates_open=gates_open)


def garbage_visibility(h, eye=1500, with_screen=True, step=500, only=("門の辺",)):
    """道路から、門の外のゴミ収集ボックス（前面・上面・側面）が見えるか。"""
    x0, y0, x1, y1 = h.garbage_box
    zt = h.fgl + h.spec["exterior"]["garbage_box"]["h"]
    targets = [(x0 + (x1 - x0) * fx, y0 - 5, h.fgl + dz) for fx in (0.02, 0.5, 0.98) for dz in (200, 700)]
    targets += [(x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy, zt + 5) for fx in (0.02, 0.5, 0.98) for fy in (0.05, 0.95)]
    targets += [(x - 5 * sgn, y0 + (y1 - y0) * fy, h.fgl + 600) for x, sgn in ((x0, 1), (x1, -1)) for fy in (0.1, 0.9)]
    return visibility(h, targets, eye, with_screen, step, only, gates_open=False)


def visibility(h, targets, eye=1500, with_screen=True, step=1000, only=None, gates_open=True):
    obs = view_obstacles(h, with_screen, gates_open)
    ring = h.site.exterior.parallel_offset(1500, "right") if False else h.site.buffer(1500, join_style=2).exterior
    L = ring.length
    vis = []
    n = int(L // step)
    for i in range(n):
        p = ring.interpolate(i * step)
        if only and edge_class_of(h, p.x, p.y) not in only:
            continue
        ze = h.ground(p.x, p.y) + eye
        seen = [t for t in targets if obs.blocked((p.x, p.y), (t[0], t[1]), ze, t[2]) is None]
        if seen:
            vis.append((p.x, p.y, len(seen)))
    nn = n if not only else sum(1 for i in range(n) if edge_class_of(h, *ring.interpolate(i * step).coords[0]) in only)
    return dict(n=nn, visible=vis, ratio=len(vis) / nn if nn else 0)


# ---------------------------------------------------------------- 方位と日射
DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
SUNSHINE = 0.45          # 日照率（東京近郊の年平均の目安・仮定）— 晴天日射に乗じて平均化


def _sky(alt, dni):
    dhi = 0.12 * dni + 40 * math.sin(alt)               # 快晴時の天空日射（簡易）
    ghi = dni * math.sin(alt) + dhi
    return dhi, ghi


def surface_irradiance(alt, az, dni, tilt_deg, az_surf_deg):
    """面（傾斜 tilt、方位 az_surf: 真南から西回り）の日射強度 W/m²。"""
    b = math.radians(tilt_deg)
    g = math.radians(az_surf_deg)
    cos_inc = math.sin(alt) * math.cos(b) + math.cos(alt) * math.sin(b) * math.cos(az - g)
    dhi, ghi = _sky(alt, dni)
    return max(0.0, dni * cos_inc) + dhi * (1 + math.cos(b)) / 2 + 0.2 * ghi * (1 - math.cos(b)) / 2


def annual_poa(tilt_deg, az_surf_deg, months=range(1, 13)):
    """年間（または指定月）の面日射量 kWh/m²（晴天×日照率＋曇天の散乱分）。"""
    tot = 0.0
    for alt, az, dni, m in sun_positions(0.5):
        if m not in months:
            continue
        clear = surface_irradiance(alt, az, dni, tilt_deg, az_surf_deg)
        dhi, _ = _sky(alt, dni)
        cloudy = dhi * 0.8 * (1 + math.cos(math.radians(tilt_deg))) / 2
        tot += (SUNSHINE * clear + (1 - SUNSHINE) * cloudy) * 0.5 * DAYS[m - 1] / 1000
    return tot


def day_irradiance(m, tilt_deg, az_surf_deg, step_h=0.5):
    """v4.39 月 m（1〜12）の21日の面日射 W/m² を step_h ごと（スロット中央の時刻）に返す。(晴天, 曇天) の各 24/step_h 個。"""
    phi = math.radians(LAT)
    n = 21 + int(30.4 * (m - 1))
    d = math.radians(23.45 * math.sin(math.radians(360 * (284 + n) / 365)))
    clear, cloudy = [], []
    for i in range(int(round(24 / step_h))):
        tc = i * step_h + step_h / 2
        H = math.radians(15 * (tc - 12))
        sa = math.sin(phi) * math.sin(d) + math.cos(phi) * math.cos(d) * math.cos(H)
        if sa <= 0.05:
            clear.append(0.0); cloudy.append(0.0); continue
        alt = math.asin(sa)
        az = math.atan2(math.sin(H), math.cos(H) * math.sin(phi) - math.tan(d) * math.cos(phi))
        dni = 1000 * 0.7 ** ((1 / sa) ** 0.678)
        clear.append(surface_irradiance(alt, az, dni, tilt_deg, az_surf_deg))
        dhi, _ = _sky(alt, dni)
        cloudy.append(dhi * 0.8 * (1 + math.cos(math.radians(tilt_deg))) / 2)
    return clear, cloudy


SIDE_AZ = {"S": 0.0, "W": 90.0, "N": 180.0, "E": -90.0}


def glazing_g(h, side):
    """方位ごとのガラスの日射熱取得率 g（Low-E の種類で変える）。"""
    gz = h.spec["glazing"]
    return gz["types"][gz["side_type"][side]]["g"]


def op_g(h, op):
    """窓ごとの g（spec.glazing.quad の labels はクアッドの値）。"""
    gz = h.spec["glazing"]
    q = gz.get("quad") or {}
    if op.label in q.get("labels", []):
        return q["types"][gz["side_type"][op.side]]["g"]
    return glazing_g(h, op.side)


def blind_factor(h, side, month, blinds=True):
    """外付けスクリーンを下ろす時期・方位なら遮蔽係数 fc、それ以外は 1。"""
    us = h.spec.get("uv_shading")
    if not blinds or not us or side not in us["sides"] or month not in us["months"]:
        return 1.0
    return us["fc"]


def overhang_geom(h, op):
    """窓の上の庇の幾何 (出 P［ガラス面から］, すき間 G, 窓の高さ Hw) mm。庇が無ければ None。ガラス面は RC の外面（外断熱の厚さぶん庇の出より引っ込む）。"""
    if op.floor != "1F" or op.side not in ("S", "W") or not getattr(h, "canopies", None):
        return None
    ins = h.ins
    for r in h.canopies:
        x0, y0, x1, y1 = r
        if op.side == "S" and y1 <= 0 and x0 <= op.u0 + 1 and op.u1 <= x1 + 1:
            P = -y0 - h.t / 2
        elif op.side == "W" and x1 <= 0 and y0 - 1 <= op.u0 and op.u1 <= y1 + 1 + 0:
            P = -x0 - h.t / 2
        else:
            continue
        G = h.canopy_z - op.z1
        if P > 0 and G >= 0:
            return (P, G, op.height)
    return None


def _ov_ratio(alt, az, dni, a_s_deg, P, G, Hw):
    """庇の下の窓の、鉛直面全日射に対する残存率（直達は影の高さ、天空は庇に遮られる分を引く。2 次元・無限長の簡易法）。"""
    I0 = surface_irradiance(alt, az, dni, 90, a_s_deg)
    if I0 <= 0:
        return 1.0
    dhi, _ = _sky(alt, dni)
    c = math.cos(az - math.radians(a_s_deg))
    ci = math.cos(alt) * c
    direct = max(0.0, dni * ci)
    diff = I0 - direct
    sh = 0.0
    if ci > 0:
        tphi = math.tan(alt) / max(1e-6, c)
        sh = min(max(P * tphi - G, 0), Hw) / Hw
    beta = math.atan((G + Hw / 2) / P)
    sky = dhi * 0.5
    I1 = direct * (1 - sh) + sky * math.sin(beta) + (diff - sky)
    return I1 / I0


def overhang_factor(h, op, months):
    """庇の影の係数 = 期間（months: 月の集合）の鉛直面全日射に対する残存率（庇なしは 1.0）。"""
    gm = overhang_geom(h, op)
    if gm is None:
        return 1.0
    side_az = SIDE_AZ[op.side] + h.facade_az
    t0 = t1 = 0.0
    for alt, az, dni, m in sun_positions(0.5):
        if m not in months:
            continue
        I0 = surface_irradiance(alt, az, dni, 90, side_az)
        t0 += I0
        t1 += I0 * _ov_ratio(alt, az, dni, side_az, *gm)
    return t1 / t0 if t0 else 1.0


def window_solar(h, gamma_deg=None, shgc=None, blinds=True, canopy=True):
    """窓の日射取得。gamma: 建物南面の方位（真南から西回り）。shgc を与えると全方位その値（比較用）。"""
    g = h.facade_az if gamma_deg is None else gamma_deg
    glass = {k: 0.0 for k in SIDE_AZ}
    real = {k: 0.0 for k in SIDE_AZ}                    # 実面積（v4.38 glass は g の違うクアッドを等価面積にするため別に集計）
    ov = {k: [] for k in SIDE_AZ}                       # 庇の下の窓 [(面積 m², (出, すき間, 高さ))]
    for op in h.openings(exterior=True):
        if op.kind == "window" and op.side in glass:
            real[op.side] += op.width * op.height / 1e6
            a_ = op.width * op.height / 1e6 * (op_g(h, op) / glazing_g(h, op.side) if shgc is None else 1.0)
            gm = overhang_geom(h, op) if canopy else None
            if gm:
                ov[op.side].append((a_, gm))
            else:
                glass[op.side] += a_
    gs = {k: (shgc if shgc is not None else glazing_g(h, k)) for k in SIDE_AZ}
    heat = {k: 0.0 for k in SIDE_AZ}     # 暖房期（11〜3月）の取得熱 kWh
    cool = {k: 0.0 for k in SIDE_AZ}     # 冷房期（6〜9月）の取得熱 kWh
    peak = 0.0
    for alt, az, dni, m in sun_positions(0.5):
        tot = 0.0
        dhi, _ = _sky(alt, dni)
        for k in glass:
            parts = [(glass[k], 1.0)]
            for a_, gm in ov[k]:
                parts.append((a_, _ov_ratio(alt, az, dni, SIDE_AZ[k] + g, *gm)))
            for a, r in parts:
                if a == 0:
                    continue
                I = surface_irradiance(alt, az, dni, 90, SIDE_AZ[k] + g) * r
                f = gs[k] * blind_factor(h, k, m, blinds)
                tot += I * a * f
                mean = (SUNSHINE * I + (1 - SUNSHINE) * dhi * 0.8 * 0.5) * a * f * 0.5 * DAYS[m - 1] / 1000
                if m in (11, 12, 1, 2, 3):
                    heat[k] += mean
                if m in (6, 7, 8, 9):
                    cool[k] += mean
        if m in (7, 8):
            peak = max(peak, tot)
    return dict(glass=real, heat=heat, cool=cool, peak=peak / 1000, gamma=g, g=gs)


# 紫外線透過率の比較対象（メーカー公表値の代表的な値）
UV_GLASS = [("透明単板ガラス（参考）", 0.65), ("透明複層ガラス（参考）", 0.45),
            ("Low-E トリプル（合わせなし）", 0.15)]


def uv_exposure(h):
    """窓に当たる紫外線と室内に入る紫外線（年間 kWh、日射 × UV 割合で概算）。"""
    frac = h.spec.get("uv_fraction", 0.05)
    tuv = h.spec["glazing"]["tuv"]
    g = h.facade_az
    glass = {k: 0.0 for k in SIDE_AZ}
    for op in h.openings(exterior=True):
        if op.kind == "window" and op.side in glass:
            glass[op.side] += op.width * op.height / 1e6
    inc = {k: 0.0 for k in SIDE_AZ}      # 窓面に当たる UV
    blind = {k: 0.0 for k in SIDE_AZ}    # スクリーン通過後（ガラスに当たる UV）
    peak = {k: 0.0 for k in SIDE_AZ}     # 夏の最大 UV 強度 W/m²（窓面）
    for alt, az, dni, m in sun_positions(0.5):
        dhi, _ = _sky(alt, dni)
        for k, a in glass.items():
            I = surface_irradiance(alt, az, dni, 90, SIDE_AZ[k] + g)
            mean = (SUNSHINE * I + (1 - SUNSHINE) * dhi * 0.8 * 0.5) * 0.5 * DAYS[m - 1] / 1000 * frac
            inc[k] += mean * a
            blind[k] += mean * a * blind_factor(h, k, m)
            peak[k] = max(peak[k], I * frac)
    tot_inc, tot_bl = sum(inc.values()), sum(blind.values())
    cases = [(n, t, tot_inc * t) for n, t in UV_GLASS]
    cases.append(("本計画: UVカット合わせ Low-E トリプル", tuv, tot_inc * tuv))
    cases.append(("本計画＋外付けスクリーン（5〜9月 S・E・W）", tuv * tot_bl / tot_inc if tot_inc else 0, tot_bl * tuv))
    return dict(glass=glass, inc=inc, blind=blind, peak=peak, tot_inc=tot_inc, tot_blind=tot_bl, tuv=tuv, frac=frac, cases=cases)
