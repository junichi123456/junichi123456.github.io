"""河沿要（仮称）— 壁式RC造 2階建て専用住宅のモデル。

spec.yaml（設計条件）と data/site_gsi.json（国土地理院の地図・標高）から、
敷地・外構・建物の要素を生成する。図面・法規チェック・3D はすべてこのモデルから導出する。

座標: mm。原点 = 建物の X1・Y1 壁芯交点。X=東, Y=北, Z=上（Z=0 は設計GL＝南側道路面）。

v5.0: 間取りは src/layout_v50.py の表から生成する（壁芯 15.70×14.15m の長方形）。v4.47 以前は docs/history/layout_v447.json（コードは git 履歴 392cdeb）。
v5.1: シアター 14 畳・階段 1 か所（有効 1.2m）・階段下収納・外形 14.40×13.95m（docs/history/layout_v51.json、コードは git 履歴 5148ecd）。
v5.2: 室面積の縮小と外形 14.10×13.65m。表は src/layout_v52.py（v5.0 は docs/history/layout_v50.json、コードは git 履歴 27ca505）。。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import yaml
from shapely.geometry import LineString, Point, Polygon, box as sbox
from shapely.ops import unary_union

from geom import Box, Opening, Room, Wall, decompose


class Stair:
    def __init__(self, name, x0, x1, y_entry, direction, floor_from, z0, height, riser_n, tread, gap=100):
        self.name = name
        self.x0, self.x1 = x0, x1
        self.y_entry = y_entry          # 昇り口（踏み出し）の Y
        self.direction = direction      # +1: 北へ昇る, -1: 南へ昇る
        self.floor = floor_from
        self.z0 = z0
        self.height = height
        self.n = riser_n
        self.riser = height / riser_n
        self.tread = tread
        self.gap = gap
        half = riser_n // 2
        self.half = half
        self.run = (half - 1) * tread
        w = (x1 - x0 - gap) / 2
        self.width = w
        self.y_turn = y_entry + direction * self.run           # 踊場の手前
        self.landing_depth = None

    def boxes(self, y_end_wall):
        """y_end_wall: 踊場の奥の壁面 Y。"""
        out = []
        d = self.direction
        r, T = self.riser, self.tread
        xa0, xa1 = (self.x0, self.x0 + self.width) if d > 0 else (self.x1 - self.width, self.x1)
        xb0, xb1 = (self.x1 - self.width, self.x1) if d > 0 else (self.x0, self.x0 + self.width)
        for i in range(1, self.half):
            zt = self.z0 + i * r
            ya, yb = sorted([self.y_entry + d * (i - 1) * T, self.y_entry + d * i * T])
            out.append(Box(xa0, ya, zt - r - 150, xa1, yb, zt, "stair", level=self.floor, tag=self.name))
        zl = self.z0 + self.half * r
        y0, y1 = sorted([self.y_turn, y_end_wall])
        self.landing_depth = abs(y_end_wall - self.y_turn)
        out.append(Box(self.x0, y0, zl - 200, self.x1, y1, zl, "stair", level=self.floor, tag=self.name + "踊場"))
        for j in range(1, self.n - self.half):
            zt = zl + j * r
            ya, yb = sorted([self.y_turn - d * (j - 1) * T, self.y_turn - d * j * T])
            out.append(Box(xb0, ya, zt - r - 150, xb1, yb, zt, "stair", level=self.floor, tag=self.name))
        return out

    def footprint(self, y_end_wall):
        y0, y1 = sorted([self.y_entry, y_end_wall])
        return (self.x0, y0, self.x1, y1)


class House:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.spec = yaml.safe_load((self.root / "spec.yaml").read_text(encoding="utf-8"))
        self.gsi = json.loads((self.root / self.spec["site"]["data"]).read_text(encoding="utf-8"))
        s, b = self.spec, self.spec["building"]
        self.ox, self.oy = s["site"]["building_origin_m"]
        self.gl_tp = s["site"]["gl_tp"]
        self.fgl = s["site"]["fgl"]
        self.gx = [0.0]
        for d in b["grid_x"]:
            self.gx.append(self.gx[-1] + d)
        self.gy = [0.0]
        for d in b["grid_y"]:
            self.gy.append(self.gy[-1] + d)
        self.gx_names = [f"X{i + 1}" for i in range(4)]
        self.gy_names = [f"Y{i + 1}" for i in range(4)]
        self.W, self.D = self.gx[-1], self.gy[-1]
        # v4.41: 敷地との対応を決める基準の外形（建物を縮小しても敷地・外構・配管の建物座標を動かさない）
        self.FW, self.FD = b.get("frame_mm", [self.W, self.D])
        self.t = b["wall_rc"]
        self.ins = b["insulation"] + b["cladding"]
        self.slab_t = b["slab"]
        self.pt = b["partition"]
        self.floors = ["1F", "2F"]
        self.H = dict(b["story_heights"])
        self.fl = {"1F": b["fl_1f"]}
        self.fl["2F"] = self.fl["1F"] + self.H["1F"]
        self.fl["RF"] = self.fl["2F"] + self.H["2F"]
        self.parapet_top = self.fl["RF"] + b["parapet"]
        self.ch = dict(b["ceiling"])
        self.base_t = b["base_slab"]

        self.walls: list[Wall] = []
        self.boxes: list[Box] = []
        self.rooms: list[Room] = []
        self.stairs: list[Stair] = []
        self.ext = {}            # 外構要素（ポリゴン類）
        self._site()
        self._structure()
        self._local_thick()
        self._rooms_and_partitions()
        self._openings_rc()
        self._net_areas()
        self._stairs()
        self._entrance()
        self._gym_equipment()
        self._battery_room()
        self._exterior()
        self._label_openings()
        for w in self.walls:
            self.boxes.extend(self._wall_boxes(w))
        self._blind_boxes()
        self._stair_guards()

    # ------------------------------------------------------------ site
    def _orientation(self):
        """建物の向き: south_road のとき南側道路の道路境界線に X 軸を合わせる（回転角 alpha、反時計回り正）。"""
        mode = self.spec["building"].get("orientation", "north")
        self.alpha = 0.0
        if mode == "south_road":
            P, C = self.gsi["site"]["pts"], self.gsi["site"]["cls"]
            for i, c in enumerate(C):
                if c == "南側道路":
                    p, q = P[i], P[(i + 1) % len(P)]
                    ang = math.atan2(q[1] - p[1], q[0] - p[0])
                    if ang > math.pi / 2:
                        ang -= math.pi
                    elif ang < -math.pi / 2:
                        ang += math.pi
                    self.alpha = ang
        # 建物中心（世界座標 m）を回転の中心とする
        self.pivot = (self.ox + self.FW / 2000.0, self.oy + self.FD / 2000.0)
        # 南面の方位角（真南から西回り正、度）
        self.facade_az = -math.degrees(self.alpha)

    def m2mm(self, x, y):
        """世界座標（国土地理院ローカル m）→ 建物座標 mm（建物の軸に合わせて回転）。"""
        dx, dy = x - self.pivot[0], y - self.pivot[1]
        c, s = math.cos(-self.alpha), math.sin(-self.alpha)
        return ((dx * c - dy * s) * 1000.0 + self.FW / 2, (dx * s + dy * c) * 1000.0 + self.FD / 2)

    def mm2m(self, x, y):
        dx, dy = (x - self.FW / 2) / 1000.0, (y - self.FD / 2) / 1000.0
        c, s = math.cos(self.alpha), math.sin(self.alpha)
        return (dx * c - dy * s + self.pivot[0], dx * s + dy * c + self.pivot[1])

    def _site(self):
        self._orientation()
        pts = [self.m2mm(*p) for p in self.gsi["site"]["pts"]]
        self.site_pts = pts
        self.site_kind = self.gsi["site"]["kind"]
        self.site = Polygon(pts)                 # v4.22: 新しい敷地＝塀の外面（帯は寄付地として除く）
        self.site_gross = Polygon([self.m2mm(*p) for p in self.gsi["site_gross"]["pts"]])   # 寄付地境界（旧敷地境界）
        self.donation_poly = Polygon([self.m2mm(*p) for p in self.gsi["donation"]["pts"]])  # 寄付地（塀外の帯、約203m²）
        self.fence_band = self.donation_poly     # 別名（v4.21 互換）
        gp = [self.m2mm(*p) for p in self.gsi["site_gross"]["pts"]]
        self.gross_edges = [(gp[i], gp[(i + 1) % len(gp)], k) for i, k in enumerate(self.gsi["site_gross"]["kind"])]
        self.gross_edges_pts = gp
        self.gross_class = list(self.gsi["site_gross"]["cls"])     # 3D・CG は旧境界で見た目を保つ
        n = len(pts)
        self.site_edges = [(pts[i], pts[(i + 1) % n], self.site_kind[i]) for i in range(n)]
        # 辺の分類（水路／東側道路／南側道路／隣地）
        cls = list(self.gsi["site"]["cls"])
        self.edge_class = cls
        self.roads = self.spec.get("roads", {})
        self.road_edges = [dict(ft=r["ft"], pts=[self.m2mm(*p) for p in r["pts"]]) for r in self.gsi["road_edges"]]
        self.water = [[self.m2mm(*p) for p in w] for w in self.gsi["water"]]
        blds = [[self.m2mm(*p) for p in bd["pts"]] for bd in self.gsi["buildings"]]
        inside = lambda pts: self.site.contains(Polygon(pts).representative_point())
        self.neighbors = [b for b in blds if not inside(b)]
        self.existing = [b for b in blds if inside(b)]       # 既存建物（解体予定）
        self.contours = [dict(alti=c["alti"], pts=[self.m2mm(*p) for p in c["pts"]]) for c in self.gsi["contours"]]
        d = self.gsi["dem"]
        self._dem = d

    def ground(self, x, y):
        """DEM による地盤高（設計GL基準 mm）。x, y はモデル座標 mm。"""
        d = self._dem
        xm, ym = self.mm2m(x, y)
        fx, fy = (xm - d["x0"]) / d["step"], (ym - d["y0"]) / d["step"]
        i0, j0 = int(math.floor(fx)), int(math.floor(fy))
        i0 = max(0, min(d["nx"] - 2, i0))
        j0 = max(0, min(d["ny"] - 2, j0))
        tx, ty = fx - i0, fy - j0
        z = d["z"]
        v = (z[j0][i0] * (1 - tx) * (1 - ty) + z[j0][i0 + 1] * tx * (1 - ty)
             + z[j0 + 1][i0] * (1 - tx) * ty + z[j0 + 1][i0 + 1] * tx * ty)
        return (v - self.gl_tp) * 1000.0

    # -------------------------------------------------------- structure
    def _local_thick(self):
        """spec.structure.local_thick: 壁の一部を室内側へ増し打ち（外断熱面・壁芯は変えない）。Wall.extra に (u0, u1, 増し厚, 向き) を持たせる。"""
        for lt in self.spec["structure"].get("local_thick", []):
            w = self.rc_walls[lt["floor"]][lt["side"]]
            sg = lt.get("sg", 1 if lt["side"] in ("S", "W") else -1)          # 室内側の向き（S・W は +、N・E は −。内壁 X3・Y3 は sg で明示。v4.28）
            u0, u1 = max(lt["u"][0], w.a), min(lt["u"][1], w.b)
            w.extra.append((u0, u1, lt["t"] - w.t, sg))

    def _structure(self):
        t, W, D = self.t, self.W, self.D
        e = t / 2
        levels = [("FDN", 0.0, self.fl["1F"]), ("1F", self.fl["1F"], self.fl["2F"]), ("2F", self.fl["2F"], self.fl["RF"])]
        self.rc_walls = {}
        for lv, z0, z1 in levels:
            ws = []
            # 外周
            ws.append(Wall("x", 0.0, -e, W + e, t, z0, z1, "wall", floor=lv, side="S"))
            ws.append(Wall("x", D, -e, W + e, t, z0, z1, "wall", floor=lv, side="N"))
            ws.append(Wall("y", 0.0, e, D - e, t, z0, z1, "wall", floor=lv, side="W"))
            ws.append(Wall("y", W, e, D - e, t, z0, z1, "wall", floor=lv, side="E"))
            # 中央十字（X2・X3・Y2・Y3）
            for x, n in [(self.gx[1], "X2"), (self.gx[2], "X3")]:
                ws.append(Wall("y", x, e, D - e, t, z0, z1, "wall", floor=lv, side=n))
            for y, n in [(self.gy[1], "Y2"), (self.gy[2], "Y3")]:
                ws.append(Wall("x", y, e, W - e, t, z0, z1, "wall", floor=lv, side=n))
            self.rc_walls[lv] = {w.side: w for w in ws}
            self.walls += ws
            # 外断熱＋外装（RC 外側）
            o = e + self.ins / 2
            ins = [Wall("x", -o, -e - self.ins, W + e + self.ins, self.ins, max(z0, self.fgl), z1, "insul", "insul", floor=lv, side="S"),
                   Wall("x", D + o, -e - self.ins, W + e + self.ins, self.ins, max(z0, self.fgl), z1, "insul", "insul", floor=lv, side="N"),
                   Wall("y", -o, -e, D + e, self.ins, max(z0, self.fgl), z1, "insul", "insul", floor=lv, side="W"),
                   Wall("y", W + o, -e, D + e, self.ins, max(z0, self.fgl), z1, "insul", "insul", floor=lv, side="E")]
            for w in ins:
                self.rc_walls[lv]["ins_" + w.side] = w
            self.walls += ins
        # パラペット
        z0, z1 = self.fl["RF"], self.parapet_top
        for w in [Wall("x", 0.0, -e, W + e, t, z0, z1, "parapet", floor="RF", side="S"),
                  Wall("x", D, -e, W + e, t, z0, z1, "parapet", floor="RF", side="N"),
                  Wall("y", 0.0, e, D - e, t, z0, z1, "parapet", floor="RF", side="W"),
                  Wall("y", W, e, D - e, t, z0, z1, "parapet", floor="RF", side="E")]:
            self.walls.append(w)
        o = e + self.ins / 2
        for w in [Wall("x", -o, -e - self.ins, W + e + self.ins, self.ins, z0, z1 + 50, "insul", "insul", floor="RF"),
                  Wall("x", D + o, -e - self.ins, W + e + self.ins, self.ins, z0, z1 + 50, "insul", "insul", floor="RF"),
                  Wall("y", -o, -e, D + e, self.ins, z0, z1 + 50, "insul", "insul", floor="RF"),
                  Wall("y", W + o, -e, D + e, self.ins, z0, z1 + 50, "insul", "insul", floor="RF")]:
            self.walls.append(w)
        # 基礎スラブ（べた基礎）
        self.boxes.append(Box(-e - 500, -e - 500, -self.base_t, W + e + 500, D + e + 500, 0.0, "footing", level="FDN", tag="基礎スラブ"))

    def slab_holes(self, lv):
        if lv == "2F":
            return [s.hole for s in self.stairs]
        return []

    # ------------------------------------------------------------ rooms
    def _room(self, name, floor, rect, habitable=False, label=None, ch=None):
        r = Room(name, floor, rect, habitable, label or ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2),
                 ch or (self.ch.get(floor, 0) if habitable else 0))
        self.rooms.append(r)
        return r

    def _lgs(self, floor, axis, c, a, b_, doors=(), cat="partition", t=None):
        z0 = self.fl[floor]
        z1 = self.fl["2F" if floor == "1F" else "RF"] - self.slab_t
        w = Wall(axis, c, a, b_, self.pt if t is None else t, z0, z1, cat, "lgs", floor=floor, side="I")
        for d in doors:
            u0, u1 = d[0], d[1]
            op = d[2] if len(d) > 2 else "swing"
            sw = d[3] if len(d) > 3 else 1
            hg = d[4] if len(d) > 4 else 0
            name = {"swing": "木製片開き戸", "sliding": "木製引戸", "double": "遮音ドア（両開き）", "opening": "開口"}[op]
            w.add(Opening("door", u0, u1, z0, z0 + 2000, floor, "I", name, op if op in ("sliding", "opening") else "swing",
                          swing=sw, hinge=hg))
        self.walls.append(w)
        return w

    def _rooms_and_partitions(self):
        """部屋割り（v5.2）: src/layout_v52.py の ROOMS・PARTS の表を読むだけ（室・LGS・扉をここに直書きしない）。

        壁芯 X1–X4 = 0 / 4,800 / 8,500 / 14,100、Y1–Y4 = 0 / 4,800 / 8,850 / 13,650。
        列 W x100–4,700 ／ C x4,900–8,400 ／ E x8,600–14,000、行 S y100–4,700 ／ M y4,900–8,750 ／ N y8,950–13,550（区画内法）。
        蓄電室は h.rooms に入れず h.battery_room（_battery_room）。"""
        import layout_v52 as LV
        self.LV = LV
        R, L = self._room, self._lgs
        short = {"トイレ（手洗い付）": "トイレ手洗", "PS・DS": "PS"}
        for name, f, rect, hab, kind in LV.ROOMS:
            if name == "蓄電室":
                continue
            r = R(name, f, rect, hab)
            r.kind = kind
            if name.startswith("廊下"):
                r.label_name = "廊下"
            elif name.startswith("未割当"):
                r.label_name = "未割当"
            elif name.startswith("収納"):
                r.label_name = "収納"
            elif name in short:
                r.label_name = short[name]
            elif name.startswith("前室"):
                r.label_name = "前室"
            elif name.startswith("機材収納"):
                r.label_name = "機材"
            elif name == "ホール（機械室前）":
                r.label_name = "ホール"
        byname = lambda f, n: [r for r in self.rooms if r.floor == f and r.name == n][0]
        self.ldk = byname("1F", "リビング・ダイニング")
        kit = byname("1F", "キッチン")
        self.ldk.label_at = (2400, 2400)
        self.ldk.daylight_with = [kit]                         # 採光は LDK 全体（キッチンの窓を含む）
        self.ldk.daylight_area = self.ldk.area + kit.area
        self.ldk.daylight_name = "LDK（キッチン含む）"
        g = self.spec["genkan"]
        self.genkan = dict(doma=(g["doma_x0"], 100, g["doma_x1"], 1800), shikidai=(g["doma_x0"], 1800, g["doma_x1"], 2150), step=g["step"])
        self.shoe = None                                       # v5.0 下足入れは玄関収納（ウォークイン）に統合
        self.bench = tuple(g["bench"])
        self.gym = byname("1F", "ジム")
        self.theater = byname("2F", "シアター")
        names = {("1F", "x", 10625, 1100): "UB 折戸（浴室）", ("1F", "y", 5750, 5100): "点検扉（DS）", ("2F", "y", 5750, 5100): "点検扉（DS）"}
        self.mech_doors = []
        self.battery_walls = []
        for f, ax, c, a, b, t, doors, snd, note in LV.PARTS:
            if snd == "1h":
                continue                                       # 蓄電室の LGS 1h は _battery_room
            ds = []
            for (u0, u1, kind, sw) in doors:
                ds.append((u0, u1, kind, sw if sw else 1, 0))
            w = L(f, ax, c, a, b, ds, t=t)
            w.sound = snd
            w.note = note
            for op in w.openings:
                op.name = names.get((f, ax, c, op.u0), "開口" if op.operation == "opening" else op.name)

    def _net_areas(self):
        """室の面積 ＝ 矩形 − 矩形にかかる RC の実部（開口を除く）− 内包する別室の外形（蓄電室・トイレ）。仕様 §2「面積の数え方」。"""
        inc = {("1F", "ジム"): [self.spec["battery"]["outer"]]}
        for r in self.rooms:
            rp = sbox(*r.rect)
            solids = []
            for w in self.walls:
                if w.floor != r.floor or w.cat != "wall" or w.mat != "concrete":
                    continue
                u = w.a
                for a_, b_ in sorted((op.u0, op.u1) for op in w.openings) + [(w.b, w.b)]:
                    if a_ > u:
                        solids.append(sbox(u, w.c - w.t / 2, a_, w.c + w.t / 2) if w.axis == "x" else sbox(w.c - w.t / 2, u, w.c + w.t / 2, a_))
                    u = max(u, b_)
            for rc in inc.get((r.floor, r.name), []):
                solids.append(sbox(*rc))
            net = rp.difference(unary_union(solids)) if solids else rp
            if abs(net.area - rp.area) > 1:
                r.area_override = net.area / 1e6



    def _gym_equipment(self):
        """ジム機器（spec の gym_layout。蓄電室の外形との離隔 800・搬入路 R1・R2 に置かない）。(名称, 矩形, 高さ, 重量kg の目安)。"""
        self.equipment = [(n, tuple(r), hh, kg) for n, r, hh, kg in self.spec["gym_layout"]["equipment"]]
        self.equipment_cg = list(self.equipment)
        self.treadmill_zone = (10850, 5050, 11350, 5950)           # トレッドミル後方の安全帯（v5.1）

    def _battery_room(self):
        """蓄電室（v5.0: 1F E-M 北東、ジムの北端）。h.rooms には入れず h.battery_room・h.battery_walls（LGS＋強化PB 1時間耐火、扉は特定防火設備）として別に持つ。
        南の壁 y7,000（x13,350〜15,600）・西の壁 x13,400（y6,950〜9,050）は h.walls にも入れる（3D・図面の壁と同じ描画）。ジムの面積は _net_areas で外形を差し引く。"""
        b = self.spec["battery"]
        x0, y0, x1, y1 = b["rect"]
        f = "1F"
        iw, idp = b["inner"]
        self.battery_room = Room("蓄電室", f, (x0, y0, x1, y1), False, ((x0 + x1) / 2, (y0 + y1) / 2), 0, area_override=iw * idp / 1e6)
        self.gym.label_at = (11300, 3000)
        fd = b["fire_door"]
        for ff, ax, c, a, b_, t, doors, snd, note in self.LV.PARTS:
            if snd != "1h":
                continue
            w = self._lgs(ff, ax, c, a, b_, [], t=t)
            w.sound = snd
            w.note = note
            for (u0, u1, kind, sw) in doors:
                z0 = self.fl[f]
                self.battery_door = w.add(Opening("door", u0, u1, z0, z0 + 2000, f, "I", self.spec["mech_rooms"]["battery_door_name"], "swing", swing=sw, hinge=0, fire=True))
            self.battery_walls.append(w)

    def _door(self, lv, wname, u0, u1, name="木製片開き戸", op="swing", swing=1, hinge=0, h=2000, fire=False):
        w = self.rc_walls[lv][wname]
        z0 = self.fl[lv]
        return w.add(Opening("door", u0, u1, z0, z0 + h, lv, "I", name, op, swing=swing, hinge=hinge, fire=fire))

    def _gap(self, lv, wname, u0, u1, h=2200, name="開口"):
        w = self.rc_walls[lv][wname]
        z0 = self.fl[lv]
        return w.add(Opening("door", u0, u1, z0, z0 + h, lv, "I", name, "opening"))

    def _glass_door(self, key, lv, wname, u0, u1, name, mount):
        """玄関ホールの透明扉（v4.17）。RC の開口寸法は変えず、扉だけを新設する。"""
        g = self.spec["glass_doors"]
        w = self.rc_walls[lv][wname]
        z0 = self.fl[lv]
        op = w.add(Opening("door", u0, u1, z0, z0 + 2200, lv, "I", name, "sliding"))
        op.glass = True
        op.head = g["head"]
        op.fix_u = tuple(g[key]["fixed"]) if g[key].get("fixed") else None
        op.dir = g[key]["dir"]
        op.mount = mount
        return op

    def _window(self, lv, side, u0, u1, sill, h, name="FIX窓", glass=None):
        z0 = self.fl[lv] + sill
        op = Opening("window", u0, u1, z0, z0 + h, lv, side, name, "fixed", exterior=True)
        op.glass = glass if glass is not None else (u1 - u0) * h / 1e6
        self.rc_walls[lv][side].add(op)
        o2 = Opening("window", u0, u1, z0, z0 + h, lv, side, name, "fixed", exterior=True)
        o2.glass = 0
        self.rc_walls[lv]["ins_" + side].add(o2)
        return op

    def _ext_door(self, lv, side, u0, u1, h, name, swing=-1):
        z0 = self.fl[lv]
        op = self.rc_walls[lv][side].add(Opening("door", u0, u1, z0, z0 + h, lv, side, name, "swing", exterior=True, swing=swing, hinge=0))
        self.rc_walls[lv]["ins_" + side].add(Opening("door", u0, u1, z0, z0 + h, lv, side, "", "swing"))
        return op

    def _openings_rc(self):
        """RC の扉・開口・窓（layout_v52.OPENINGS・WINDOWS の表から）。"""
        LV = self.LV
        gd = {(g["wall"], g["u"][0]): (k, g) for k, g in self.spec["glass_doors"].items() if k.startswith("GD-")}
        swings = {"2F": {("Y3", 8700): (-1, 0), ("Y2", 8700): (-1, 0), ("X2", 6925): (-1, 0)}, "1F": {("X3", 2250): (1, 0)}}
        for f, wall, u0, u1, hh, name in LV.OPENINGS:
            key = (wall, u0)
            if f == "1F" and key in gd:
                k, g = gd[key]
                self.gd_ops = getattr(self, "gd_ops", {})
                self.gd_ops[k] = self._glass_door(k, f, wall, u0, u1, "ガラス上吊り引戸（合わせ強化）", g["side_n"] if "side_n" in g else (-1 if g["side"] in ("W", "S") else 1))
                self.gd_ops[k].gd_key = k
                continue
            if name.startswith("玄関ドア"):
                self.entrance = self._ext_door(f, wall, u0, u1, hh, "玄関ドア（断熱・防犯CP）")
            elif name.startswith("開口"):
                self._gap(f, wall, u0, u1, h=hh, name=name)
            elif name.startswith("木製引戸"):
                self._door(f, wall, u0, u1, "木製引戸", op="sliding", h=hh)
            elif name.startswith("鋼製遮音・気密扉"):
                md = self.spec["mech_rooms"]["doors"][0]
                sw, hg = swings[f].get((wall, u0), (1, 0))
                op = self._door(f, wall, u0, u1, md["name"], swing=md["swing"], hinge=0, h=hh)
                self.mech_doors.append((md["id"], md["room"], op))
            elif name.startswith("遮音ドア"):
                sw, hg = swings[f].get((wall, u0), (1, 0))
                nm = ("遮音ドア（Ts-45・搬入兼用）" if "Ts-45" in name else "遮音ドア（Ts-50・シアター側へ）" if "Ts-50" in name
                      else "遮音ドア（Ts-40・前室側へ）")
                self._door(f, wall, u0, u1, nm, swing=sw, hinge=hg, h=hh)
            else:
                self._door(f, wall, u0, u1, "木製片開き戸", swing=1, hinge=0, h=hh)
        for f, side, u0, u1, sill, hh, name in LV.WINDOWS:
            self._window(f, side, u0, u1, sill, hh, name.replace("AW-LS", "").replace("AW-LW", "").strip())
        self._pit()

    def _pit(self):
        """v4.40 床下ピットの人通口（W600×H700）と区画。operation "opening" は穴だけ（扉の板・ラベルなし）。"""
        ll = self.spec["long_life"]
        z0, z1 = ll["pit"]["manway"]["z"]
        for mid, wall, u0, u1, a, b in ll["manways"]:
            self.rc_walls["FDN"][wall].add(Opening("door", u0, u1, z0, z1, "FDN", "I", f"人通口 {mid}", "opening"))
        gx, gy = self.gx, self.gy
        cols, rows = {"W": (gx[0], gx[1]), "C": (gx[1], gx[2]), "E": (gx[2], gx[3])}, {"S": (gy[0], gy[1]), "M": (gy[1], gy[2]), "N": (gy[2], gy[3])}
        self.pit_cells = {c + r: (cols[c][0], rows[r][0], cols[c][1], rows[r][1]) for r in "SMN" for c in "WCE"}

    def stair_end(self, s):
        """階段 s の昇り終わりの壁面（y）。北へ昇る（direction>0）なら北壁の内面 D−t/2（v5.1: 13,850）、南へ昇るなら Y2 の北面。名前では分岐しない。"""
        return self.D - self.t / 2 if s.direction > 0 else self.gy[1] + self.t / 2

    def _stairs(self):
        """階段（v5.1: 1 か所。LV.STAIRS の全基を折返しで生成。階段下収納は under_stair）。"""
        H = self.H["1F"]
        sp = self.spec["stairs"]
        e = self.t / 2
        self.stairs = []
        for sc in self.LV.STAIRS:
            st = Stair(sc[0], sc[1], sc[2], sc[3], sc[4], "1F", self.fl["1F"], H, sp["s1"]["risers"], sp["s1"]["tread"])
            self.boxes += st.boxes(self.stair_end(st))
            ye = self.stair_end(st)
            st.hole = (st.x0, min(st.y_entry, ye), st.x1, max(st.y_entry, ye))
            self.stairs.append(st)
        assert [tuple(s_.hole) for s_ in self.stairs] == [tuple(hh) for hh in self.LV.HOLES], ([s_.hole for s_ in self.stairs], self.LV.HOLES)
        for s in self.stairs:
            xm = (s.x0 + s.x1) / 2
            y0, y1 = sorted([s.y_entry, s.y_turn])
            # 上下の階段の間は 2FL+1,100 まで立ち上げた手すり壁（すき間なし・2階で吹抜け側への転落を防ぐ）
            self.boxes.append(Box(xm - 50, y0, self.fl["1F"], xm + 50, y1, self.fl["2F"] + 1100, "partition", "lgs",
                                  level="1F", tag="手すり壁"))
        outer = (-e, -e, self.W + e, self.D + e)
        g = self.genkan
        for key, dz in (("doma", 2 * g["step"]), ("shikidai", g["step"])):
            x0, y0, x1, y1 = g[key]
            self.boxes.append(Box(x0, y0, self.fl["1F"] - dz - self.slab_t, x1, y1, self.fl["1F"] - dz, "slab", level="1F", tag=key))
        for lv in ("1F", "2F", "RF"):
            holes = self.slab_holes(lv) + ([g["doma"], g["shikidai"]] if lv == "1F" else [])
            for r in decompose(outer, holes):
                self.boxes.append(Box(r[0], r[1], self.fl[lv] - self.slab_t, r[2], r[3], self.fl[lv], "slab", level=lv, tag="S1"))

    @property
    def under_stair(self):
        """階段下収納（v5.1・1F）。Stair.boxes の段の箱で天井高 h を測り、h_min≦h≦h_max の部分だけを有効収納とする（定義 1）。
        h＞h_max は出入りの通路（算入しない）、h＜h_min は閉鎖部。定義 2＝h≧h_min の全部で高さは h_max 頭打ち（参考）。"""
        us = self.spec["under_stair"]
        lo, hi = us["h_min"], us["h_max"]
        s = self.stairs[0]
        assert s.direction > 0
        R, T, w = s.riser, s.tread, s.width
        xa0, xa1 = s.x0, s.x0 + w
        xb0, xb1 = s.x1 - w, s.x1
        zones = []
        for i in range(1, s.half):
            h = (i - 1) * R - 150
            zones.append(dict(kind=f"flight1-{i}", rect=(xa0, s.y_entry + (i - 1) * T, xa1, s.y_entry + i * T), h=int(round(h))))
        yend = self.stair_end(s)
        zones.append(dict(kind="landing", rect=(s.x0, s.y_turn, s.x1, yend), h=int(round(s.half * R - 200))))
        for j in range(1, s.n - s.half):
            h = s.half * R + (j - 1) * R - 150
            zones.append(dict(kind=f"flight2-{j}", rect=(xb0, s.y_turn - j * T, xb1, s.y_turn - (j - 1) * T), h=int(round(h))))
        area = lambda r: (r[2] - r[0]) * (r[3] - r[1]) / 1e6
        for z in zones:
            z["rect"] = tuple(int(round(v)) for v in z["rect"])
            z["count"] = lo <= z["h"] <= hi
            z["aisle"] = z["h"] > hi
            z["dead"] = z["h"] < lo
        d1 = [z for z in zones if z["count"]]
        a1 = sum(area(z["rect"]) for z in d1)
        v1 = sum(area(z["rect"]) * z["h"] / 1000 for z in d1)
        aisle = [z for z in zones if z["aisle"]]
        a_ai = sum(area(z["rect"]) for z in aisle)
        a_dead = sum(area(z["rect"]) for z in zones if z["dead"])
        return dict(zones=zones, h_min=lo, h_max=hi, def1_area=a1, def1_vol=v1, aisle_area=a_ai, dead_area=a_dead,
                    def2_area=a1 + a_ai, def2_vol=v1 + sum(area(z["rect"]) * hi / 1000 for z in aisle),
                    aisle_rect=(int(xb0), int(s.y_entry), int(xb1), int(s.y_turn - T)))

    def _entrance(self):
        """玄関前の外部階段（FGL → 1FL）。"""
        porch_z = self.fl["1F"] - 2 * 180 - 20          # 土間 FL-360 よりポーチ 20 下げ
        rise = porch_z - self.fgl
        n = 4
        r = rise / n
        T = 300
        x0, x1 = 7050, 8250                 # v5.1 玄関ドア u7,600〜8,700 の中心に（階段幅 1.2m）。汚水の建物出口（x7,000）の管から 550 離れ（≧300）
        y_land = -self.t / 2 - self.ins
        land_d = 2000
        self.boxes.append(Box(x0 - 250, y_land - land_d, self.fgl, x1 + 250, y_land, porch_z, "stair", level="EXT", tag="玄関ポーチ"))      # v5.1 袖 300→250（汚水管 x7,000 から 300 を確保）
        for i in range(1, n):
            z = self.fgl + i * r
            y1 = y_land - land_d - (n - 1 - i) * T
            self.boxes.append(Box(x0, y1 - T, self.fgl, x1, y1, z, "stair", level="EXT", tag="外部階段"))
        self.porch = (x0 - 250, y_land - land_d - (n - 1) * T, x1 + 300, y_land)
        self.ext_stair = dict(n=n, riser=r, tread=T)
        # 目隠し壁（RC・本館から独立した自立壁、単体で補修・更新可能）: 南側道路からの視線だけを遮る1枚壁
        sw = self.spec["exterior"]["screen_wall"]
        tt, top = sw["t"], self.fgl + sw["height"]
        xa, xb = sw["x"]
        yc = sw["y"]
        self.screen = [(xa, yc - tt, xb, yc)]
        self.louver = None
        for (a0, b0, a1, b1) in self.screen:
            self.boxes.append(Box(a0, b0, self.fgl - 400, a1, b1, top, "wall", level="EXT", tag="目隠し壁"))
        self.screen_top = top
        # 連続庇（玄関 → LDK 窓。鋼製の片持ちブラケット＋鋼板屋根。v4.18）
        cn = self.spec["exterior"]["canopy"]
        y_face = -self.t / 2 - self.ins
        x_face = -self.t / 2 - self.ins
        sx0, sx1 = cn["south"]["x"]
        wy0, wy1 = cn["west"]["y"]
        ax0, ax1 = cn["accent_x"]
        south = (sx0, y_face - cn["south"]["depth"], sx1, y_face)
        west = (x_face - cn["west"]["depth"], wy0, x_face, wy1)
        self.canopies = [south, west]
        self.canopy = self.canopies
        zc = self.fl["1F"] + cn["z"]
        self.canopy_z = zc
        self.canopy_t = cn["t"]
        for (a0, a1, tag) in ((sx0, ax0, "庇B"), (ax0, ax1, "庇")):
            self.boxes.append(Box(a0, south[1], zc, a1, south[3], zc + cn["t"], "slab", level="EXT", tag=tag))
        self.boxes.append(Box(*west[:2], zc, *west[2:], zc + cn["t"], "slab", level="EXT", tag="庇B"))
        for (px, py) in cn["downpipes"]:                      # 縦樋 □80（庇の端から地面まで）
            self.boxes.append(Box(px - 40, py - 40, self.fgl, px + 40, py + 40, zc, "blind", "sash", level="EXT", tag="縦樋"))
        # 軒天のダウンライト（2,200K・約 3W・@3,000）
        lt = cn["lights"]
        pts = [(x, south[1] + cn["south"]["depth"] / 2) for x in range(500, int(sx1), lt["pitch"]) if x > sx0] + \
              [(west[0] + cn["west"]["depth"] / 2, y) for y in range(2000, int(wy1), lt["pitch"])]
        self.canopy_lights = [(x, y, zc) for x, y in pts]

    # -------------------------------------------------------- exterior
    def _exterior(self):
        ex = self.spec["exterior"]
        req = self.spec["requirements"]
        site = self.site
        # 門扉: 南側道路の境界から gate_setback 後退した「門の線」に設ける（門前は車1台分の待避・ゴミ出しスペース）
        s_edge = [e for e, c in zip(self.site_edges, self.edge_class) if c == "南側道路"][0]
        y_road = (s_edge[0][1] + s_edge[1][1]) / 2
        self.y_gate = y_g = y_road + ex["gate_setback"]
        # 塀の閉じた多角形（v4.21）: 北辺と東辺を施主の赤線（exterior.fence_line）に置き換え、西・南は敷地境界のまま
        fl = [tuple(p) for p in ex["fence_line"]]
        self.fence_line_pts = fl
        self.fence_poly = Polygon(self.site_pts)     # v4.22: 塀の外面＝新しい敷地境界（fence_line＋旧境界の点6〜11）
        cross = LineString([(-1e6, y_g), (1e6, y_g)]).intersection(self.fence_poly)
        xs = sorted(c for g in getattr(cross, "geoms", [cross]) for c in (g.coords[0][0], g.coords[-1][0]))
        gate_line = LineString([(xs[0], y_g), (xs[-1], y_g)])
        gates = [("車両門扉", (ex["gate_vehicle_x"][0], y_g), (ex["gate_vehicle_x"][1], y_g)),
                 ("門扉（人）", (ex["gate_person_x"][0], y_g), (ex["gate_person_x"][1], y_g))]
        # 勝手口は設けない（v4.10、防犯性能を下げるため廃止）
        self.gates = gates
        # 門扉の葉と門柱（3D・CG 用の属性。Box には入れない＝図面・視線判定は変わらない）
        self.gate_leaves = [(n, p0[0], p1[0], y_g, 2000) for n, p0, p1 in gates]
        self.gate_piers = [(x0, y_g + 75 - 150, x1, y_g + 75 + 150) for n, p0, p1 in gates
                           for x0, x1 in ((p0[0] - 300, p0[0]), (p1[0], p1[0] + 300))]
        self.forecourt = Polygon([p for p in site.exterior.coords]).intersection(
            Polygon([(-1e6, -1e6), (1e6, -1e6), (1e6, y_g), (-1e6, y_g)]))
        # 塀（敷地境界の内側に厚さ 150）: 南側道路沿いは塀を設けず、門の線に塀と門扉を設ける
        self.fence_t = 150
        self.fence_h = req["fence_height"]
        boundary = LineString(list(self.fence_poly.exterior.coords))
        cut = boundary.difference(LineString(s_edge[:2]).buffer(5))
        cut = cut.union(gate_line) if True else cut
        for g in gates:
            cut = cut.difference(LineString([g[1], g[2]]).buffer(5))
        from shapely.ops import linemerge
        merged = linemerge(cut) if cut.geom_type == "MultiLineString" else cut
        self.fence_lines = [g for g in getattr(merged, "geoms", [merged])]
        # 塀の高さ: FGL+2.0m と 外側地盤+1.2m の高い方（東側の坂道沿いは道路面から 1.2m 以上）
        self.fence_top = lambda x, y: max(self.fgl + self.fence_h, self.ground_outside(x, y) + 1200)
        # 日よけ付き菜園（ソーラーパーゴラ）— 本館と構造的に分離した独立架台
        pg = ex["solar_pergola"]
        self.pergola = tuple(pg["rect"])
        self.pergola_h = pg["height"]
        # 駐車場（南側の帯状部分）＋3台用ソーラーカーポート
        cp = ex["carport"]
        cx0, cy0 = ex["carport_origin"]
        self.carport = (cx0, cy0, cx0 + cp["w"], cy0 + cp["d"])
        self.stalls = [(cx0 + 300 + i * 2800, cy0 + 300, cx0 + 300 + i * 2800 + 2600, cy0 + 300 + 5500) for i in range(3)]
        pp = ex.get("parking_pave", {"west_margin": 1200, "nw_chamfer": 0})      # v4.40 給水の管路帯のため西端を 11,800→12,800、北西を面取り
        X0, top, ch = cx0 - pp["west_margin"], cy0 + cp["d"] + 900, pp["nw_chamfer"]
        pave = Polygon([(X0, y_g + self.fence_t), (cx0 + cp["w"] + 1500, y_g + self.fence_t), (cx0 + cp["w"] + 1500, top),
                        (X0 + ch, top), (X0, top - ch)]).intersection(self.fence_poly.buffer(-self.fence_t))
        self.dotcon = pave                    # 駐車場（v4.14: 門前の広場は Dotcon+ に含めない＝施主の再配置図）
        # ゴミ収集ボックス（門の外・西の角、v4.10）: 西の塀と門の塀に沿わせ、扉は東向き。南に目隠し壁＋東端の袖壁
        gb, gs = ex["garbage_box"], ex["garbage_screen"]
        west = LineString([(-1e6, y_g - gb["d"] / 2), (1e6, y_g - gb["d"] / 2)]).intersection(site)
        x_w = min(c[0] for g in getattr(west, "geoms", [west]) for c in g.coords) + self.fence_t + gb["gap"]
        ys = gs["y"]
        if "south_gap" in gb:                 # 目隠し壁の北面から south_gap 離して置く（南寄せ）
            by0 = ys + gs["t"] + gb["south_gap"]
            self.garbage_box = (x_w, by0, x_w + gb["w"], by0 + gb["d"])
        else:
            by1 = y_g - gb["gap"]
            self.garbage_box = (x_w, by1 - gb["d"], x_w + gb["w"], by1)
        wall_w = LineString([(-1e6, ys), (1e6, ys)]).intersection(site)
        xw0 = min(c[0] for g in getattr(wall_w, "geoms", [wall_w]) for c in g.coords) + self.fence_t / 2
        self.garbage_screen = (xw0, ys, gs["x_end"], ys + gs["t"])
        self.garbage_screens = [self.garbage_screen]
        if gs.get("wing"):
            self.garbage_screens.append((gs["x_end"] - gs["t"], ys + gs["t"], gs["x_end"], ys + gs["t"] + gs["wing"]))
        self.garbage_screen_top = self.fgl + gs["h"]
        for r in self.garbage_screens:
            self.boxes.append(Box(*r[:2], self.fgl - 400, *r[2:], self.garbage_screen_top, "wall", level="EXT", tag="ゴミ置き目隠し壁"))
        self.boxes.append(Box(*self.garbage_box[:2], self.fgl, *self.garbage_box[2:], self.fgl + gb["h"],
                              "door", "door", level="EXT", tag="ゴミ収集ボックス"))
        # 強盗対策: 門の塀に貫通型宅配ボックス（外から入れて内から取る）
        db = self.spec["security"]["delivery_box"]
        self.delivery_box = (db["x"][0], y_g - db["d"] / 2 + self.fence_t / 2, db["x"][1], y_g + db["d"] / 2 + self.fence_t / 2)
        self.boxes.append(Box(*self.delivery_box[:2], self.fgl + 400, *self.delivery_box[2:], self.fgl + 1300, "door", "door",
                              level="EXT", tag="宅配ボックス"))
        # 車両盗難対策: 車両門扉の内側に電動昇降ボラード
        vs = self.spec["vehicle_security"]["bollards"]
        gv0, gv1 = ex["gate_vehicle_x"]
        self.bollards = [(gv0 + (gv1 - gv0) * (k + 1) / (vs["n"] + 1), y_g + vs["setback"]) for k in range(vs["n"])]
        # アプローチ（人用門扉 → 玄関ポーチ）
        gp0 = gates[1][1]
        gp1 = gates[1][2]
        gm = ((gp0[0] + gp1[0]) / 2, (gp0[1] + gp1[1]) / 2)
        # アプローチ: 人用門扉 → カーポートの西 → 玄関の目隠し壁の東から回り込み、壁の内側で玄関階段に至る
        # 人用門扉から少し北で西へ寄せ、西の塀沿いを北へ（カーポートの西）
        self.approach_line = LineString([(gm[0], gm[1] + 200), (gm[0], y_g + 1600), (10850, y_g + 3600), (10850, -13000), (12800, -9000),
                                         (12800, -4300), (8600, -4300), (8600, self.porch[1])])
        self.approach = self.approach_line.buffer(750, cap_style=2, join_style=2)
        self._exterior_lights(gates)
        # 雨水貯留槽（西側の庭、地下・菜園の散水に利用）
        self.tank = tuple(ex["retention_tank_rect"])          # v4.23: パーゴラの下（がけ2H範囲の外）へ移設
        # Dotcon+ の配置（v4.14 施主の再配置図）: パーゴラの下全体と北・西の帯、北東〜東の帯。パーゴラの下もプランター（脚付き）
        px0, py0, px1, py1 = self.pergola
        self.garden_beds = [(px0 + 1000, py0 + 800 + k * (py1 - py0 - 1600) / 3.6, px1 - 1000, py0 + 800 + k * (py1 - py0 - 1600) / 3.6 + 900)
                            for k in range(4)]
        inner = self.fence_poly.buffer(-self.fence_t)
        zones = [Polygon(z).intersection(inner) for z in ex["dotcon_zones"].values()]
        self.dotcon_garden = zones[0]
        for z in zones[1:]:
            self.dotcon_garden = self.dotcon_garden.union(z)
        self.trench = []
        # 日なたのプランター菜園（v4.13）: 脚付きプランターを Dotcon+ の上に
        fm = self.spec["farm"]
        fx0, fy0, fx1, fy1 = self.farm = tuple(fm["rect"])
        aisle = ((fy1 - fy0) - fm["rows"] * fm["row_w"]) / (fm["rows"] + 1)
        self.planters = [(fx0 + 500, fy0 + aisle + k * (fm["row_w"] + aisle), fx1 - 500, fy0 + aisle + k * (fm["row_w"] + aisle) + fm["row_w"])
                         for k in range(fm["rows"])]
        self.dotcon_farm = Polygon([(fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1)])
        self.infil_pits = [(11000, -16000)]
        self._pv_reserve(inner)
        self._planting()
        self._utilities()
        # 塀の排水口（フラップ弁）＝ 低い位置
        self.flap = [(-33200, -600), (23150, y_g)]      # v4.21: 東の塀が内側へ寄ったので東端のフラップ弁も内側へ
        self.dotcon_approach = self.approach.intersection(inner).difference(self.dotcon)
        area = (self.dotcon.area + self.dotcon_approach.area + self.dotcon_garden.area + self.dotcon_farm.area) / 1e6
        self.ext_storage = dict(
            dotcon_area=area, dotcon_area_parking=(self.dotcon.area + self.dotcon_approach.area) / 1e6,
            dotcon_area_garden=(self.dotcon_garden.area + self.dotcon_farm.area) / 1e6,
            dotcon_l=area * ex["dotcon_storage_l_per_m2"],
            tank_m3=ex["retention_tank_m3"])

    def tank_poly(self):
        tk = self.tank
        return Polygon([(tk[0], tk[1]), (tk[2], tk[1]), (tk[2], tk[3]), (tk[0], tk[3])])

    def _pv_reserve(self, inner):
        """ソーラーパーゴラ南の拡張予約ゾーン RZ（v4.23、spec.yaml の pv_reserve）。塀内面から offset 以上離し、x ≦ x_max・y ≦ y_max に限る。
        RZ-a＝パーゴラの幅（x −27,000〜−9,000）、RZ-b＝その西。"""
        pr = self.spec["pv_reserve"]
        from shapely.geometry import box as _box
        rz = inner.buffer(-pr["offset"], join_style=2).intersection(_box(-1e6, -1e6, pr["x_max"], pr["y_max"]))
        self.pv_reserve = rz
        px0, _, px1, _ = self.pergola
        self.pv_reserve_a = rz.intersection(_box(px0, -1e6, px1, 1e6))
        self.pv_reserve_b = rz.difference(self.pv_reserve_a)

    def _planting(self):
        """植栽（v4.21、spec.yaml の planting）。位置は仮置き。がけ2H 範囲は水路から 2×北のがけ高、東側道路から 2×東のがけ高。"""
        pl = self.spec["planting"]
        self.plants = [dict(p, xy=tuple(p["xy"])) for p in pl["plants"]]
        self.shrub = dict(pl["shrub"], line=LineString(pl["shrub"]["line"]))
        gc = pl["groundcover"]
        byid = {p["id"]: p for p in self.plants}
        self.groundcover = [(byid[i]["xy"], gc["dia"] / 2) for i in gc["around"]]
        cl = self.spec["site"]["cliff"]
        zone = None
        for cls, hh in (("水路", cl["north_h"]), ("東側道路", cl["east_h"])):
            for (a, b, _), c in zip(self.site_edges, self.edge_class):
                if c == cls:
                    g = LineString([a, b]).buffer(2 * hh, cap_style=2)
                    zone = g if zone is None else zone.union(g)
        self.cliff_zone = zone.intersection(self.site)

    def _utilities(self):
        """給排水（v4.21、spec.yaml の utilities）。すべて仮置き。管の ±1.0m を pipe_zone とし、植栽はここに置かない。"""
        u = self.spec["utilities"]
        st = u["storm"]
        L = LineString
        self.pipes = {
            "water": [L(u["water"]["line"])],
            "sewer": [L(u["sewer"]["line"])],
            "storm_w": [L(st["west_in"]), L(st["west_over"])] + [L(b) for b in st["west_branch"]],
            "storm_e": [L(st["east_in"]), L(st["east_over"])],
        }
        self.water_meter = tuple(u["water"]["meter"])
        self.sewer_manholes = [tuple(p) for p in u["sewer"]["manholes"]]
        self.sewer_final = tuple(u["sewer"]["final"])
        self.storm_manholes = [tuple(p) for p in st["manholes"]]
        self.storm_final = tuple(st["final"])
        self.storm_pits = [tuple(p) for p in st["west_pits"]]
        from shapely.ops import unary_union
        self.pipe_zone = unary_union([g.buffer(1000) for gs in self.pipes.values() for g in gs])
        # v4.23 予約ゾーンの基礎候補点: グリッド間隔ごとの点のうち、配管・予備管路から pipe_clear 以上離れ、RZ の縁から 300 以上内側のもの
        pr = self.spec["pv_reserve"]
        spare = LineString(self.spec["lifeline"]["power"]["pv_reserve_spare"])
        avoid = unary_union([self.pipe_zone, spare.buffer(pr["pipe_clear"]), self.tank_poly().buffer(pr["pipe_clear"])])
        core = self.pv_reserve.buffer(-300)
        gx0, gy0, gx1, gy1 = core.bounds
        g = pr["foundation_grid"]
        self.pv_reserve_foundations = []
        for i in range(int((gx1 - gx0) // g) + 1):
            for j in range(int((gy1 - gy0) // g) + 1):
                p = Point(gx1 - 500 - i * g, gy1 - 500 - j * g)
                if core.contains(p) and not avoid.contains(p):
                    self.pv_reserve_foundations.append((p.x, p.y))
        # v4.40 管路帯（給水・汚水の線の両側 300。Dotcon+ と見切りを除く）。門前は外せるインターロッキング、他は防草シート＋砂利
        sw_ = u["strip"]["w"] / 2
        inner = self.fence_poly.buffer(-self.fence_t)
        dot = unary_union([self.dotcon, self.approach.intersection(inner), self.dotcon_farm, self.dotcon_garden]).buffer(100)
        ws_ = u["water"]["sleeve"]
        wl = list(u["water"]["line"])
        open_w = [L(wl[:ws_["from"] + 1]), L(wl[ws_["to"]:])]                                # さや管の区間を除く
        strip = unary_union([g.buffer(sw_, cap_style=2) for g in open_w + [self.pipes["sewer"][0]]]).difference(dot).intersection(inner)
        self.pipe_strip_fc = strip.intersection(self.forecourt)
        self.pipe_strip = strip.difference(self.forecourt)
        self.water_sleeve = L(wl[ws_["from"]:ws_["to"] + 1])

    def _exterior_lights(self, gates):
        """防虫の外構照明（低色温度・下向き・人感センサー）。玄関ドアの真上には付けず、足元を照らす。"""
        el = self.spec["exterior_lighting"]
        L = self.approach_line
        lights = []
        sw_line = LineString(self.spec["utilities"]["sewer"]["line"])
        n = int(L.length // el["spacing"])
        for i in range(n + 1):
            d = min(L.length - 1500, 1500 + i * el["spacing"])
            p = L.interpolate(d)
            q = L.interpolate(min(L.length, d + 10))
            ang = math.atan2(q.y - p.y, q.x - p.x)
            off = 950                                                   # 通路の脇（幅1.5m の外側）
            pt_ = (p.x - math.sin(ang) * off, p.y + math.cos(ang) * off)
            if sw_line.distance(Point(pt_)) < 600:                      # v4.40 汚水管の真上は避け、通路の反対側へ
                pt_ = (p.x + math.sin(ang) * off, p.y - math.cos(ang) * off)
            lights.append(("ボラード", pt_))
        x0, y0, x1, y1 = self.porch
        lights.append(("足元灯（外部階段）", (x0 + 200, (y0 + y1) / 2)))
        lights.append(("足元灯（外部階段）", (x1 - 200, (y0 + y1) / 2)))
        cx0, cy0, cx1, cy1 = self.carport
        lights += [("カーポート下 ダウンライト", ((cx0 + cx1) / 2 + dx, (cy0 + cy1) / 2)) for dx in (-2800, 0, 2800)]
        for name, a, b in gates[:2]:
            lights.append((f"門灯（{name}・低位置）", ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + 600)))
        self.ext_lights = lights

    def ground_outside(self, x, y):
        """境界点 (x, y) の外側 2.5m の地盤高。"""
        p = Point(x, y)
        best = None
        for ang in range(0, 360, 30):
            q = (x + 2500 * math.cos(math.radians(ang)), y + 2500 * math.sin(math.radians(ang)))
            if not self.fence_poly.contains(Point(q)):
                z = self.ground(*q)
                best = z if best is None else max(best, z)
        return best if best is not None else self.fgl

    # --------------------------------------------------------- openings
    def _label_openings(self):
        groups = {}
        for w in self.walls:
            if w.cat == "insul":
                continue
            for op in w.openings:
                if op.operation == "opening":
                    op.label = ""
                    continue
                if op.kind == "window":
                    prefix = "AW" if op.exterior else "IW"      # IW＝室内窓（v4.25 ホール↔ジム）
                elif "ガラス" in op.name and op.glass is True:
                    prefix = "GD"
                    if getattr(op, "gd_key", None):                  # v5.0 GD-1・GD-2 は spec の glass_doors のキー
                        groups.setdefault((prefix, op.gd_key, round(op.width), round(op.height), op.exterior), []).append(op)
                        continue
                elif "玄関" in op.name or "点検" in op.name:
                    prefix = "SD"
                elif "遮音" in op.name:
                    prefix = "SSD"
                else:
                    prefix = "WD"
                key = (prefix, op.name, round(op.width), round(op.height), op.exterior)
                groups.setdefault(key, []).append(op)
        counters = {}
        self.fittings = []
        for key in sorted(groups, key=lambda k: (k[0], (1 if k[0] == "GD" else -1) * k[2] * k[3])):      # GD は狭い方（左・LDK）が GD-1
            prefix = key[0]
            counters[prefix] = counters.get(prefix, 0) + 1
            label = {"FIX窓（LDK・南）": "AW-LS", "FIX窓（LDK・西）": "AW-LW"}.get(key[1])
            if prefix == "GD" and key[1].startswith("GD-"):
                label = key[1]
            if label is None:
                label = f"{prefix}-{counters[prefix]}"
            else:
                counters[prefix] -= 1
            for op in groups[key]:
                op.label = label
            self.fittings.append(dict(label=label, name=key[1], w=key[2], h=key[3], fire=False, smoke=False,
                                      exterior=key[4], count=len(groups[key]),
                                      floors=sorted({o.floor for o in groups[key]}), alt_entry=False))

    def _stair_guards(self):
        """2階の階段開口のうち、壁のない縁に手すり壁（腰壁 H1,100・すき間なし）を設ける。降り口は除く。"""
        from shapely.geometry import Point, box as sbox
        z = self.fl["2F"] + 500
        solid = [sbox(b.x0, b.y0, b.x1, b.y1) for b in self.boxes
                 if b.cat in ("wall", "partition") and b.z0 < z < b.z1 and b.tag != "手すり壁"]
        self.guards = []
        gh = self.spec.get("interior", {}).get("guard_height", 1100)
        z0, z1 = self.fl["2F"], self.fl["2F"] + gh
        for s in self.stairs:
            x0, y0, x1, y1 = s.hole
            xb0, xb1 = (s.x1 - s.width, s.x1) if s.direction > 0 else (s.x0, s.x0 + s.width)   # 2階の降り口
            # (固定座標, 範囲, 縁の向き, 内側へのずれ, 降り口の範囲)
            edges = [("x", y0, (x0, x1), +1, (xb0, xb1) if s.y_entry == y0 else None),
                     ("x", y1, (x0, x1), -1, (xb0, xb1) if s.y_entry == y1 else None),
                     ("y", x0, (y0, y1), +1, None), ("y", x1, (y0, y1), -1, None)]
            for ax, c, (a, b), inward, gap in edges:
                n, step = 40, (b - a) / 40
                us = [a + k * step for k in range(n + 1)]

                def pt(u):
                    return Point(u, c) if ax == "x" else Point(c, u)
                state = []
                for u in us:
                    if gap and gap[0] - 1 <= u <= gap[1] + 1:
                        state.append("gap")
                    elif any(p.distance(pt(u)) < 160 for p in solid):
                        state.append("wall")
                    else:
                        state.append("open")
                k = 0
                while k <= n:
                    if state[k] != "open":
                        k += 1
                        continue
                    m = k
                    while m + 1 <= n and state[m + 1] == "open":
                        m += 1
                    # 端は隣の壁へ 160 重ねる。降り口側は中央の手すり壁（降り口の縁）で止める。すき間を残さない
                    lo = a if k == 0 else (gap[1] if state[k - 1] == "gap" else us[k - 1] - 160)
                    hi = b if m == n else (gap[0] if state[m + 1] == "gap" else us[m + 1] + 160)
                    lo, hi = max(a, lo), min(b, hi)
                    cc = c + inward * 50
                    bx = (Box(lo, cc - 50, z0, hi, cc + 50, z1, "partition", "lgs", level="2F", tag="腰壁（転落防止）") if ax == "x"
                          else Box(cc - 50, lo, z0, cc + 50, hi, z1, "partition", "lgs", level="2F", tag="腰壁（転落防止）"))
                    if hi - lo > 300:
                        self.boxes.append(bx)
                        self.guards.append((s.name, bx))
                    k = m + 1

    def _blind_boxes(self):
        """外付け電動スクリーンのボックス（窓上、外断熱層に埋め込み、外装面から30mm出す）。"""
        us = self.spec.get("uv_shading")
        self.blinds = []
        if not us:
            return
        bh, bd = us["box"]["h"], us["box"]["d"]
        e = self.t / 2 + self.ins
        for op in self.openings(exterior=True):
            extra = any(k in op.name for k in us.get("extra_windows", []))
            if op.kind != "window" or (op.side not in us["sides"] and not extra):
                continue
            a, b, z0, z1 = op.u0 - 50, op.u1 + 50, op.z1, op.z1 + bh
            if op.side == "S":
                bx = Box(a, -e - 30, z0, b, -e - 30 + bd, z1, "blind", "sash", level=op.floor, tag="外付けスクリーン")
            elif op.side == "N":
                bx = Box(a, self.D + e + 30 - bd, z0, b, self.D + e + 30, z1, "blind", "sash", level=op.floor, tag="外付けスクリーン")
            elif op.side == "W":
                bx = Box(-e - 30, a, z0, -e - 30 + bd, b, z1, "blind", "sash", level=op.floor, tag="外付けスクリーン")
            else:
                bx = Box(self.W + e + 30 - bd, a, z0, self.W + e + 30, b, z1, "blind", "sash", level=op.floor, tag="外付けスクリーン")
            self.boxes.append(bx)
            self.blinds.append((op, bx))

    def _wall_boxes(self, w: Wall):
        holes = [(op.u0, op.z0, op.u1, op.z1) for op in w.openings]
        out = []
        for u0, v0, u1, v1 in decompose((w.a, w.z0, w.b, w.z1), holes):
            x0, y0, z0, x1, y1, z1 = w.rect(u0, u1, v0, v1)
            out.append(Box(x0, y0, z0, x1, y1, z1, w.cat, w.mat, level=w.floor))
        if w.cat == "insul":
            return out
        for (e0, e1, te, sg) in w.extra:                  # 局所の増し打ち（開口は同じ位置で抜く）
            for u0, v0, u1, v1 in decompose((max(w.a, e0), w.z0, min(w.b, e1), w.z1), [h_ for h_ in holes if h_[0] < e1 and h_[2] > e0]):
                lo, hi = w.t / 2, w.t / 2 + te
                if w.axis == "x":
                    q = (u0, w.c + sg * lo, v0, u1, w.c + sg * hi, v1)
                else:
                    q = (w.c + sg * lo, u0, v0, w.c + sg * hi, u1, v1)
                x0, x1 = sorted((q[0], q[3]))
                y0, y1 = sorted((q[1], q[4]))
                out.append(Box(x0, y0, q[2], x1, y1, q[5], "wall", "concrete", level=w.floor, tag="増し打ち"))
        for op in w.openings:
            if op.operation == "opening":
                continue
            th, cat, mat = (30, "glass", "glass") if op.kind == "window" else (50, "door", "door")
            if op.glass is True:
                th, mat = 11, "glass"          # 透明扉（合わせ強化 10.8）
            h = th / 2
            if w.axis == "x":
                out.append(Box(op.u0, w.c - h, op.z0, op.u1, w.c + h, op.z1, cat, mat, level=w.floor, tag=op.label))
            else:
                out.append(Box(w.c - h, op.u0, op.z0, w.c + h, op.u1, op.z1, cat, mat, level=w.floor, tag=op.label))
        return out

    # ------------------------------------------------------------ areas
    def openings(self, floor=None, exterior=None):
        for w in self.walls:
            if w.cat == "insul":
                continue
            for op in w.openings:
                if floor and op.floor != floor:
                    continue
                if exterior is not None and op.exterior != exterior:
                    continue
                yield op

    # ------------------------------------------------------------------ v4.26 離隔・軌跡の判定
    def mech_zones(self):
        """蓄電室（LGS の面＝外形）の矩形。v5.0 の機械室は 2F（1F にはない）。離隔 800 はこの外形に対して適用する。"""
        bo = self.spec["battery"]["outer"]
        return dict(battery=sbox(*bo))

    def swing_zone(self, op, c_hinge, side):
        """開き戸の 1/4 円の軌跡。c_hinge=(x, y) 蝶番、side=(sx, sy) 開く向き。"""
        r = op.width
        cx, cy = c_hinge
        q = sbox(min(cx, cx + side[0] * r), min(cy, cy + side[1] * r), max(cx, cx + side[0] * r), max(cy, cy + side[1] * r))
        return Point(cx, cy).buffer(r, 64).intersection(q)

    def clearance_report(self):
        """蓄電室の外形とジム機器・家具の離隔（施主指示 ≧800）、扉の軌跡・搬入通路・機械室の通路・ラック前の空きを判定する。"""
        gl = self.spec["gym_layout"]
        need = gl["clearance"]
        z = self.mech_zones()
        solid = z["battery"]
        items = [(n, sbox(*r)) for n, r, *_ in self.equipment if n != "ストレッチマット"]
        items.append(("J-K1 測定カウンター", sbox(*gl["counter"])))
        items.append(("J-M1 鏡", sbox(*gl["mirror"])))
        dist = [(n, g.distance(solid)) for n, g in items]
        mn = min(dist, key=lambda t: t[1])
        d = self.battery_door
        w = d.wall                                                            # 蓄電室の扉: 西の LGS（x13,400）からジム側（西）へ外開き。蝶番は u0
        bsw = self.swing_zone(d, (w.c + d.swing * self.pt / 2, d.u0), (d.swing, 1))
        bsw_hits = [n for n, g in items if g.intersection(bsw).area > 1]
        lane_hits = [(k, n) for k, r in gl["lanes"].items() for n, g in items if g.intersection(sbox(*r)).area > 1]
        ds = sbox(*gl["door_swing"])
        lane_hits += [("遮音ドア軌跡", n) for n, g in items if g.intersection(ds).area > 1]
        zone = solid.buffer(need, join_style=2).intersection(sbox(*self.gym.rect)).difference(solid)
        usable = self.gym.area - zone.area / 1e6
        # 機械室の扉 MD-1（X2、機械室＝西側へ内開き）の軌跡と機器
        mr = self.spec["mech_rooms"]
        mech_sw = {}
        for (did, room, op) in self.mech_doors:
            ww = op.wall
            hp = (ww.c + op.swing * ww.t / 2, op.u0 if op.hinge == 0 else op.u1)
            sw = self.swing_zone(op, hp, (op.swing, 1 if op.hinge == 0 else -1))
            mech_sw[did] = [e[2] for e in mr["equipment"] if sbox(*e[3]).intersects(sw) and e[1] == room and (len(e) < 6 or e[5] < 2000)]
        fl_ = [e[3] for e in mr["equipment"] if e[1] == "機械室" and (len(e) < 6 or e[5] == 0)]
        mrr = sbox(*mr["rect"])
        # 床置き機器の前の通路: 機械室の壁（内法の矩形）と他の床置き機器の最小距離の最小値（機器どうし・壁との離れ）
        mech_aisle = (min(a[1] for a in fl_) - mr["rect"][1]) if fl_ else 9999       # 床置き機器の南端と機械室の南壁面の間（機器の前の通路）
        racks = [e for e in mr["equipment"] if e[0].startswith("MB-") and "ラック" in e[2]]
        pcs = [e for e in mr["equipment"] if e[0].startswith("MB-") and "PCS" in e[2]]
        rack_front = min(e[3][1] for e in racks) - max(e[3][3] for e in pcs)       # PCS（南の壁沿い）の北面からラックの前面まで
        return dict(min=mn, items=dist, need=need, battery_swing_hits=bsw_hits, lane_hits=lane_hits, zone_area=zone.area / 1e6,
                    usable=usable, mech_swing_hits=mech_sw, mech_aisle=mech_aisle, rack_front=rack_front, zone=zone, battery_swing=bsw)

    def surplus_report(self, unit=25.0):
        """余剰面積（v4.46）: 階ごとの「未割当」室の面積合計を 25m² 単位（単位数＝floor(m²/25)・端数）で。収納（用途のある物入れ）は含めない。"""
        out = {}
        for f in self.floors:
            a = sum(r.area for r in self.rooms if r.floor == f and "未割当" in r.name)
            n = math.floor(a / unit + 1e-9)
            out[f] = dict(area=a, units=n, rem=a - unit * n, frac=a / unit, tatami=a / 1.62)
        a = sum(v["area"] for v in out.values())
        n = math.floor(a / unit + 1e-9)
        out["計"] = dict(area=a, units=n, rem=a - unit * n, frac=a / unit, tatami=a / 1.62)
        return out

    def building_area(self):
        """建築面積（壁芯）。庇は先端から 1m 後退した線までを算入（令2条1項2号）。v4.18: 玄関の庇も算入する。"""
        from shapely.geometry import box as sbox
        from shapely.ops import unary_union
        parts = [Polygon([(0, 0), (self.W, 0), (self.W, self.D), (0, self.D)])]
        for (x0, y0, x1, y1) in getattr(self, "canopies", []):
            if y1 <= 0:                                  # 南の庇: 北側（建物側）が 0（壁芯）まで、先端側は 1m 後退
                parts.append(sbox(x0 + 1000, y0 + 1000, x1, 0))     # 西端は西の庇の先端から 1m 後退
            else:                                         # 西の庇
                parts.append(sbox(x0 + 1000, y0, 0, y1))
        return unary_union(parts).area / 1e6

    def floor_area(self, f):
        return self.W * self.D / 1e6

    def outer_dims(self):
        e = self.t / 2 + self.ins
        return (-e, -e, self.W + e, self.D + e)

    def room_windows(self, room):
        """室に面する外壁窓（ガラス面積の合計）。窓の範囲が室の範囲（壁厚ぶんの余裕 300 を含む）にかかる部分だけ数える（v4.18: 角の窓が室の外へ出ていても落とさない）。"""
        x0, y0, x1, y1 = room.rect
        m = 300.0
        tot = 0.0
        for w in self.walls:
            if w.cat != "wall" or w.floor != room.floor:
                continue
            for op in w.openings:
                if op.kind != "window":
                    continue
                if w.axis == "x":
                    near = abs(w.c - (y0 if w.c < y0 else y1)) < 300
                    lo, hi = max(op.u0, x0 - m), min(op.u1, x1 + m)
                else:
                    near = abs(w.c - (x0 if w.c < x0 else x1)) < 300
                    lo, hi = max(op.u0, y0 - m), min(op.u1, y1 + m)
                if near and hi > lo:
                    tot += getattr(op, "glass", op.width * op.height / 1e6) * (hi - lo) / op.width
        for r2 in getattr(room, "daylight_with", []):                  # v5.0 採光を合算する室（LDK のキッチン）
            tot += self.room_windows(r2)
        return tot
