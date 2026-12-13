"""河沿要（仮称）— 壁式RC造 2階建て専用住宅のモデル。

spec.yaml（設計条件）と敷地データ（spec site.data。v5.6 は標準仮定敷地 S0 の data/site_generic.json）から、
敷地・外構・建物の要素を生成する。図面・法規チェック・3D はすべてこのモデルから導出する。

座標: mm。原点 = 建物の X1・Y1 壁芯交点。X=東, Y=北, Z=上（Z=0 は設計GL＝門の辺の外の地盤面）。

v5.0: 間取りは src/layout_v50.py の表から生成する（壁芯 15.70×14.15m の長方形）。v4.47 以前は docs/history/layout_v447.json（コードは git 履歴 392cdeb）。
v5.1: シアター 14 畳・階段 1 か所（有効 1.2m）・階段下収納・外形 14.40×13.95m（docs/history/layout_v51.json、コードは git 履歴 5148ecd）。
v5.2: 室面積の縮小と外形 14.10×13.65m（docs/history/layout_v52.json、コードは git 履歴 68501ec）。
v5.4: 蓄電室の撤廃（未割当（1F 東）を 1 室 13.23m² に統合）。蓄電池は屋外 OB-1（spec battery）。
v5.5: 屋外蓄電池 OB-1 を 42kWh（2 台・カーポート東脇・架台 FGL+1,200）に。室は v5.4 と同じ（src/layout_v55.py。v5.4 は docs/history/layout_v54.json）。
v6.1: 間取りを v6.0 スタディ W1（族 H1・壁芯 12.70×12.30m・延床 312.42m²）に本番化（src/layout_v61.py。v5.6 は docs/history/layout_v56.json）。
v6.6: 図書室と未割当（2F 南西）を統合（src/layout_v66.py。v6.1〜v6.5 は layout_v61、House(root, layout="v6.1")）。
v6.8: トイレを北端へ・通路（トイレ前）・居室のクローゼット（src/layout_v68.py）。
v6.9: 主寝室・居室D の拡大・トイレを南東の RC 入隅へ・PS と収納の扉の是正（src/layout_v69.py）。
v5.6: 敷地を標準仮定敷地 S0（所在不定・523.12m²）に置換し、外構を 4 系統（RC 壁 H2.2・3 台用ソーラーカーポート・門と塀・塀の外のゴミ収集庫）に簡素化。
      廃案要素（パーゴラ・菜園・貯留槽・透水舗装・目隠し壁・ボラード・植栽・道路・水路・がけ）は空の属性として残す（旧定義は docs/history/site_v55.json）。建物は v5.5 と同一。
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
    def __init__(self, root: Path, layout=None):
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
        import importlib
        self.layout_tag = layout or self.spec["building"].get("layout", "v6.6")
        LV = importlib.import_module({"v6.1": "layout_v61", "v6.6": "layout_v66", "v6.8": "layout_v68", "v6.9": "layout_v69"}[self.layout_tag])   # 室・RC 線・開口・窓・LGS・機器の表（壁の生成より前に読む）
        self.LV = LV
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
                if c in ("南側道路", self.spec["site"].get("gate_edge_class", "南側道路")):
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
        dpts = self.gsi["donation"]["pts"]
        self.donation_poly = Polygon([self.m2mm(*p) for p in dpts]) if dpts else Polygon()  # 寄付地（v5.6 なし）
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
        self.roads = self.spec.get("roads", {})        # v5.6 なし（空）
        self.road_edges = [dict(ft=r["ft"], pts=[self.m2mm(*p) for p in r["pts"]]) for r in self.gsi["road_edges"]]
        self.water = [[self.m2mm(*p) for p in w] for w in self.gsi["water"]]
        blds = [[self.m2mm(*p) for p in bd["pts"]] for bd in self.gsi["buildings"]]
        inside = lambda pts: self.site.contains(Polygon(pts).representative_point())
        self.neighbors = [b for b in blds if not inside(b)]
        self.existing = [b for b in blds if inside(b)]       # 既存建物（解体予定。S0 は仮想隣家のみ）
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
            # 内部の RC 線（v6.1: layout_v61.RC_LINES。X2・X3・Y3 は全長、Y2 は X2〜X3 の間だけの半列）。端は交わる RC の内面まで
            for n, ax, c, a0, a1 in self.LV.RC_LINES:
                ws.append(Wall(ax, c, a0 + e, a1 - e, t, z0, z1, "wall", floor=lv, side=n))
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
        """部屋割り（v6.1）: src/layout_v61.py の ROOMS・PARTS の表を読むだけ（室・LGS・扉をここに直書きしない）。

        壁芯 X1–X4 = 0 / 5,400 / 8,200 / 12,700、Y1–Y4 = 0 / 4,925 / 7,100 / 12,300（Y2 は X2〜X3 の半列だけ）。
        列 W x100–5,300 ／ C x5,500–8,100 ／ E x8,300–12,600、行は列ごと（西列 S y100–7,000 ほか。区画内法）。
        v5.4: 蓄電室は撤廃（h.battery_room は作らない。蓄電池は屋外 OB-1＝outdoor_battery()）。"""
        LV = self.LV
        R, L = self._room, self._lgs
        short = {"トイレ（手洗い付）": "トイレ手洗", "PS・DS": "PS"}
        for name, f, rect, hab, kind in LV.ROOMS:
            r = R(name, f, rect, hab)
            r.kind = kind
            if name.startswith("廊下"):
                r.label_name = "廊下"
            elif name.startswith("未割当"):
                r.label_name = "未割当"
            elif name.startswith("収納"):
                r.label_name = "収納"
            elif name.startswith("通路"):
                r.label_name = "通路"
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
        self.ldk.label_at = (2700, 1600)
        self.ldk.daylight_with = [kit]                         # 採光は LDK 全体（キッチンの窓を含む）
        self.ldk.daylight_area = self.ldk.area + kit.area
        self.ldk.daylight_name = "LDK（キッチン含む）"
        g = self.spec["genkan"]
        self.genkan = dict(doma=(g["doma_x0"], 100, g["doma_x1"], 1800), shikidai=(g["doma_x0"], 1800, g["doma_x1"], 2150), step=g["step"])
        self.shoe = None                                       # v5.0 下足入れは玄関収納（ウォークイン）に統合
        self.bench = tuple(g["bench"])
        self.gym = byname("1F", "ジム")
        self.theater = byname("2F", "シアター")
        self.mech_doors = []
        self.gym.label_at = (10450, 3300)
        for f, ax, c, a, b, t, doors, snd, note in LV.PARTS:
            ds = []
            dn = {}
            for d in doors:
                u0, u1, kind, sw = d[:4]
                ds.append((u0, u1, kind, sw if sw else 1, d[5] if len(d) > 5 else 0))     # 6 番目＝蝶番（0＝u0、1＝u1。v6.9 の両開き）
                if len(d) > 4 and d[4]:
                    dn[u0] = d[4]                      # 扉の名前（UB 折戸・点検扉・鋼製遮音・気密扉など）
            w = L(f, ax, c, a, b, ds, t=t)
            w.sound = snd
            w.note = note
            for op in w.openings:
                op.name = dn.get(op.u0) or ("開口" if op.operation == "opening" else op.name)
                if op.name.startswith("鋼製遮音・気密扉"):
                    md = self.spec["mech_rooms"]["doors"][0]
                    self.mech_doors.append((md["id"], md["room"], op))

    def _net_areas(self):
        """室の面積 ＝ 矩形 − 矩形にかかる RC の実部（開口を除く）− 内包する別室の外形（v5.4: なし）。仕様 §2「面積の数え方」。"""
        inc = {}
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
        """ジム機器（spec の gym_layout。搬入路 R1・R2・遮音ドアの軌跡に置かない。v5.4 蓄電室撤去で離隔 800 は対象なし）。(名称, 矩形, 高さ, 重量kg の目安)。"""
        self.equipment = [(n, tuple(r), hh, kg) for n, r, hh, kg in self.spec["gym_layout"]["equipment"]]
        self.equipment_cg = list(self.equipment)
        gl = self.spec["gym_layout"]
        self.treadmill_zone = tuple(gl["treadmill_zone"])          # トレッドミル後方の安全帯（v6.1: spec gym_layout）
        self.rack_zone = tuple(gl["rack_zone"])                    # パワーラックの安全帯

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
        """RC の扉・開口・窓（layout_v61.OPENINGS・WINDOWS の表から）。"""
        LV = self.LV
        gd = {(g["wall"], g["u"][0]): (k, g) for k, g in self.spec["glass_doors"].items() if k.startswith("GD-")}
        swings = {"2F": {("Y3", 8600): (-1, 0)}, "1F": {("X3", 2700): (1, 0)}}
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
        import re
        for f, side, u0, u1, sill, hh, name in LV.WINDOWS:
            m = re.search(r"AW-\d+", name)                       # v6.1: 名前の「AW-11」などは窓記号（表の名前から外して op.pref_label に持つ）
            nm = re.sub(r"AW-\d+、?", "", name.replace("AW-LS", "").replace("AW-LW", "")).strip()
            op = self._window(f, side, u0, u1, sill, hh, nm)
            if m:
                op.pref_label = m.group(0)
        self._pit()

    def _pit(self):
        """v4.40 床下ピットの人通口（W600×H700）と区画。operation "opening" は穴だけ（扉の板・ラベルなし）。"""
        ll = self.spec["long_life"]
        z0, z1 = ll["pit"]["manway"]["z"]
        for mid, wall, u0, u1, a, b in ll["manways"]:
            self.rc_walls["FDN"][wall].add(Opening("door", u0, u1, z0, z1, "FDN", "I", f"人通口 {mid}", "opening"))
        self.pit_cells = dict(self.LV.PIT_CELLS)         # v6.1: 7 区画（WS・WN・CS・CM・CN・ES・EN）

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
        x0, x1 = self.spec["genkan"]["porch_x"]     # v6.1: 玄関ドア u6,250〜7,350 の中心 6,800 ±600（階段幅 1.2m）
        y_land = -self.t / 2 - self.ins
        land_d = 2000
        self.boxes.append(Box(x0 - 250, y_land - land_d, self.fgl, x1 + 250, y_land, porch_z, "stair", level="EXT", tag="玄関ポーチ"))      # v5.1 袖 300→250（汚水管 x7,000 から 300 を確保）
        for i in range(1, n):
            z = self.fgl + i * r
            y1 = y_land - land_d - (n - 1 - i) * T
            self.boxes.append(Box(x0, y1 - T, self.fgl, x1, y1, z, "stair", level="EXT", tag="外部階段"))
        self.porch = (x0 - 250, y_land - land_d - (n - 1) * T, x1 + 300, y_land)
        self.ext_stair = dict(n=n, riser=r, tread=T)
        # 目隠し壁は v5.6 で廃案（spec に screen_wall があれば従来どおり作る。docs/history/site_v55.json）
        sw = self.spec["exterior"].get("screen_wall")
        self.screen = []
        self.louver = None
        self.screen_top = self.fgl
        if sw:
            tt, top = sw["t"], self.fgl + sw["height"]
            xa, xb = sw["x"]
            yc = sw["y"]
            self.screen = [(xa, yc - tt, xb, yc)]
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
        """外構 4 系統（v5.6）: ① RC 壁（塀）② 3 台用ソーラーカーポート ③ 門（人・車）と門の線の塀 ④ 塀の外のゴミ収集庫。廃案要素は空の属性。"""
        ex = self.spec["exterior"]
        req = self.spec["requirements"]
        site = self.site
        gate_cls = self.spec["site"].get("gate_edge_class", "南側道路")
        s_edge = [e for e, c in zip(self.site_edges, self.edge_class) if c in (gate_cls, "南側道路")][0]
        y_road = (s_edge[0][1] + s_edge[1][1]) / 2
        self.y_gate = y_g = y_road + ex["gate_setback"]
        self.fence_line_pts = []
        self.fence_poly = Polygon(self.site_pts)     # 塀の外面＝敷地境界
        cross = LineString([(-1e6, y_g), (1e6, y_g)]).intersection(self.fence_poly)
        xs = sorted(c for g in getattr(cross, "geoms", [cross]) for c in (g.coords[0][0], g.coords[-1][0]))
        gate_line = LineString([(xs[0], y_g), (xs[-1], y_g)])
        gates = [("車両門扉", (ex["gate_vehicle_x"][0], y_g), (ex["gate_vehicle_x"][1], y_g)),
                 ("門扉（人）", (ex["gate_person_x"][0], y_g), (ex["gate_person_x"][1], y_g))]
        self.gates = gates
        self.fence_t = 150
        self.fence_h = req["fence_height"]
        self.gate_leaves = [(n, p0[0], p1[0], y_g, self.fence_h) for n, p0, p1 in gates]
        self.gate_piers = [(x0, y_g + 75 - 150, x1, y_g + 75 + 150) for n, p0, p1 in gates
                           for x0, x1 in ((p0[0] - 300, p0[0]), (p1[0], p1[0] + 300))]
        self.forecourt = Polygon([p for p in site.exterior.coords]).intersection(
            Polygon([(-1e6, -1e6), (1e6, -1e6), (1e6, y_g), (-1e6, y_g)]))
        # 塀（敷地境界の内側に厚さ 150）: 門の辺には塀を設けず、門の線に塀と門扉を設ける
        boundary = LineString(list(self.fence_poly.exterior.coords))
        cut_ = boundary.difference(LineString(s_edge[:2]).buffer(5)).union(gate_line)
        for g in gates:
            cut_ = cut_.difference(LineString([g[1], g[2]]).buffer(5))
        from shapely.ops import linemerge
        merged = linemerge(cut_) if cut_.geom_type == "MultiLineString" else cut_
        self.fence_lines = [g for g in getattr(merged, "geoms", [merged])]
        self.fence_top = lambda x, y: max(self.fgl + self.fence_h, self.ground_outside(x, y) + 1200)
        # 廃案要素の空の属性（参照側は None・空を見てスキップする）
        self.pergola = None
        self.pergola_h = 0
        self.garden_beds, self.planters, self.farm = [], [], None
        self.dotcon_garden = Polygon()
        self.dotcon_farm = Polygon()
        self.tank = None
        self.pv_reserve = self.pv_reserve_a = self.pv_reserve_b = Polygon()
        self.pv_reserve_foundations = []
        self.plants, self.shrub, self.groundcover = [], None, []
        self.cliff_zone = Polygon()
        self.trench, self.infil_pits, self.flap = [], [], []
        self.garbage_screens, self.garbage_screen, self.garbage_screen_top = [], None, self.fgl
        # 3 台用ソーラーカーポート（駐車場の床は土間コンクリート）
        cp = ex["carport"]
        cx0, cy0 = ex["carport_origin"]
        self.carport = (cx0, cy0, cx0 + cp["w"], cy0 + cp["d"])
        self.stalls = [(cx0 + 300 + i * 2800, cy0 + 300, cx0 + 300 + i * 2800 + 2600, cy0 + 300 + 5500) for i in range(3)]
        pp = ex["parking_pave"]
        inner = self.fence_poly.buffer(-self.fence_t)
        pave = sbox(cx0 - pp["west_margin"], y_g + self.fence_t, cx0 + cp["w"] + pp["east_margin"], cy0 + cp["d"] + pp["top_margin"]).intersection(inner)
        self.dotcon = pave                    # 駐車場の土間コンクリート（v5.6: Dotcon+ は廃案。属性名は互換のため維持）
        # ゴミ収集庫（門の外・門前、扉は南向き。目隠し壁なし）
        gb = ex["garbage_box"]
        self.garbage_box = tuple(gb["rect"])
        self.boxes.append(Box(*self.garbage_box[:2], self.fgl, *self.garbage_box[2:], self.fgl + gb["h"],
                              "door", "door", level="EXT", tag="ゴミ収集ボックス"))
        # 強盗対策: 門の線の塀に貫通型宅配ボックス（外から入れて内から取る）
        db = self.spec["security"]["delivery_box"]
        self.delivery_box = (db["x"][0], y_g - db["d"] / 2 + self.fence_t / 2, db["x"][1], y_g + db["d"] / 2 + self.fence_t / 2)
        self.boxes.append(Box(*self.delivery_box[:2], self.fgl + 400, *self.delivery_box[2:], self.fgl + 1300, "door", "door",
                              level="EXT", tag="宅配ボックス"))
        # 車両盗難対策: 電動昇降ボラードは v5.6 で廃案（n=0）
        vs = self.spec["vehicle_security"]["bollards"]
        gv0, gv1 = ex["gate_vehicle_x"]
        self.bollards = [(gv0 + (gv1 - gv0) * (k + 1) / (vs["n"] + 1), y_g + vs["setback"]) for k in range(vs["n"])]
        # アプローチ（人用門扉 → 玄関ポーチ）
        ap = ex["approach"]
        self.approach_line = LineString(ap["line"])
        self.approach = self.approach_line.buffer(ap["width"] / 2, cap_style=2, join_style=2)
        self._exterior_lights(gates)
        self._utilities()
        self.dotcon_approach = self.approach.intersection(inner).difference(self.dotcon)
        area = (self.dotcon.area + self.dotcon_approach.area) / 1e6
        self.ext_storage = dict(dotcon_area=area, dotcon_area_parking=area, dotcon_area_garden=0.0, dotcon_l=0.0, tank_m3=0)

    def tank_poly(self):
        return Polygon()

    def _utilities(self):
        """給排水（v5.6 S0、spec.yaml の utilities）。すべて仮置き。管の ±1.0m を pipe_zone とする。"""
        u = self.spec["utilities"]
        st = u["storm"]
        L = LineString
        self.pipes = {
            "water": [L(u["water"]["line"])],
            "sewer": [L(u["sewer"]["line"])],
            "storm_w": [L(st["lines"]["west"])],
            "storm_e": [L(st["lines"]["east"])],
        }
        self.water_meter = tuple(u["water"]["meter"])
        self.sewer_manholes = [tuple(p) for p in u["sewer"]["manholes"]]
        self.sewer_final = tuple(u["sewer"]["final"])
        self.storm_manholes = [tuple(p) for p in st["manholes"]]
        self.storm_finals = [tuple(p) for p in st["finals"]]
        self.storm_final = self.storm_finals[0]
        self.storm_pits = []
        self.pipe_zone = unary_union([g.buffer(1000) for gs in self.pipes.values() for g in gs])
        # 管路帯（給水・汚水の線の両側 300。土間コンクリートを除く）。門前は外せるインターロッキング、他は防草シート＋砂利
        sw_ = u["strip"]["w"] / 2
        inner = self.fence_poly.buffer(-self.fence_t)
        dot = unary_union([self.dotcon, self.approach.intersection(inner)]).buffer(100)
        ws_ = u["water"]["sleeve"]
        self.water_sleeve = L(ws_["pits"]) if ws_.get("pits") else L(u["water"]["line"][ws_["from"]:ws_["to"] + 1])     # 門の線の塀の貫通（さや管）
        wl = L(u["water"]["line"]).difference(self.water_sleeve.buffer(1))
        strip = unary_union([g.buffer(sw_, cap_style=2) for g in list(getattr(wl, "geoms", [wl])) + [self.pipes["sewer"][0]]]).difference(dot).intersection(inner)
        self.pipe_strip_fc = strip.intersection(self.forecourt)
        self.pipe_strip = strip.difference(self.forecourt)

    def _exterior_lights(self, gates):
        """防虫の外構照明（低色温度・下向き・人感センサー）。玄関ドアの真上には付けず、足元を照らす。"""
        el = self.spec["exterior_lighting"]
        L = self.approach_line
        lights = []
        sw_line = LineString(self.spec["utilities"]["sewer"]["line"])
        n = int(L.length // el["spacing"])
        for i in range(n + 1 if el.get("approach_lights", True) else 0):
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
            pref = {getattr(o, "pref_label", None) for o in groups[key]}
            if len(pref) == 1 and None not in pref:                 # 表で記号を指定した窓（AW-11 など）
                label = pref.pop()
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
    def swing_zone(self, op, c_hinge, side):
        """開き戸の 1/4 円の軌跡。c_hinge=(x, y) 蝶番、side=(sx, sy) 開く向き。"""
        r = op.width
        cx, cy = c_hinge
        q = sbox(min(cx, cx + side[0] * r), min(cy, cy + side[1] * r), max(cx, cx + side[0] * r), max(cy, cy + side[1] * r))
        return Point(cx, cy).buffer(r, 64).intersection(q)

    def clearance_report(self):
        """ジム機器・家具の搬入通路 R1・R2・遮音ドアの軌跡との干渉、機械室の扉の軌跡・通路を判定する（v5.4: 蓄電室撤去で蓄電室との離隔 800 は対象なし）。"""
        gl = self.spec["gym_layout"]
        items = [(n, sbox(*r)) for n, r, *_ in self.equipment if n != "ストレッチマット"]
        items.append(("J-K1 測定カウンター", sbox(*gl["counter"])))
        items.append(("J-M1 鏡", sbox(*gl["mirror"])))
        lane_hits = [(k, n) for k, r in gl["lanes"].items() for n, g in items if g.intersection(sbox(*r)).area > 1]
        ds = sbox(*gl["door_swing"])
        lane_hits += [("遮音ドア軌跡", n) for n, g in items if g.intersection(ds).area > 1]
        usable = self.gym.area
        # 機械室の扉 MD-1（v6.1: LGS y4,875、機械室＝北側へ内開き）の軌跡と機器
        mr = self.spec["mech_rooms"]
        mech_sw = {}
        for (did, room, op) in self.mech_doors:
            ww = op.wall
            hs = 1 if op.hinge == 0 else -1
            hu = op.u0 if op.hinge == 0 else op.u1
            if ww.axis == "y":                                          # 縦の壁（X2・X3 など）
                hp, sd = (ww.c + op.swing * ww.t / 2, hu), (op.swing, hs)
            else:                                                       # 横の壁（v6.1 MD-1 は LGS y4,875。swing +1＝北＝機械室側）
                hp, sd = (hu, ww.c + op.swing * ww.t / 2), (hs, op.swing)
            sw = self.swing_zone(op, hp, sd)
            mech_sw[did] = [e[2] for e in mr["equipment"] if sbox(*e[3]).intersects(sw) and e[1] == room and (len(e) < 6 or e[5] < 2000)]
        fl_ = [e[3] for e in mr["equipment"] if e[1] == "機械室" and (len(e) < 6 or e[5] == 0)]
        mech_aisle = (min(a[1] for a in fl_) - mr["rect"][1]) if fl_ else 9999       # 床置き機器の南端と機械室の南壁面の間（機器の前の通路）
        return dict(lane_hits=lane_hits, usable=usable, mech_swing_hits=mech_sw, mech_aisle=mech_aisle)

    def outdoor_battery(self):
        """屋外蓄電池 OB-1（v5.5: 21kWh 級×2 台・カーポート東脇・架台で下端 FGL+base_z）。spec battery の units・rect・pad・step・guard・高さ・容量。配置図（A-02X・A-02Z）用。"""
        b = self.spec["battery"]
        return dict(id=b["id"], rect=tuple(b["rect"]), pad=tuple(b["pad"]), height=b["height"], nominal_kwh=b["nominal_kwh"],
                    units=[dict(u) for u in b["units"]], base_z=b["base_z"], step=tuple(b["step"]), guard=[tuple(p) for p in b["guard"]])

    def outdoor_battery_check(self):
        """OB-1 の配置判定（v5.5）: 給水管から 200 以上・カーポートから 1,000 以上（駐車枠・カーポートに重ならない）・建物の外装面から 3,000 以上・
        塀の内面から 300 以上・下端が引込開閉器盤と同じ FGL+1,200 以上（浸水対策）・通信管との交差は許容リスト（feed_cross_allowed）の 1 か所だけ。
        舗装との重なりは参考値（判定しない）。がけ 2H 範囲との重なりは要確認（cliff_overlap）。"""
        from shapely.geometry import LineString
        sp, lf = self.spec, self.spec["lifeline"]
        bt = sp["battery"]
        b = sbox(*bt["rect"])
        pad = sbox(*bt["pad"])
        pave = self.dotcon
        carport = sbox(*self.carport)
        water = LineString(sp["utilities"]["water"]["line"])
        pw = lf["power"]
        feed = LineString(pw["battery_feed"])
        others = [LineString(pw["trunk"]), LineString(lf["comm"]["line"]), water]
        trunk_end = Point(*pw["battery_feed"][-1])
        cross = [i for i, o in enumerate(others) if feed.intersects(o) and not (i == 0 and feed.intersection(o).distance(trunk_end) < 1)]
        names = {0: "trunk", 1: "comm", 2: "water"}
        allowed = {k for k, v in names.items() if v in bt["feed_cross_allowed"]}
        bld = sbox(*self.outer_dims())
        inner = self.fence_poly.buffer(-self.fence_t)
        return dict(water_dist=b.distance(water), pave_overlap=pad.intersection(pave).area / 1e6,
                    stall_overlap=sum(pad.intersection(sbox(*s)).area for s in self.stalls) / 1e6,
                    carport_overlap=pad.intersection(carport).area / 1e6, carport_dist=pad.distance(carport),
                    building_dist=b.distance(bld), fence_dist=min(pad.distance(ln) for ln in self.fence_lines) - self.fence_t,
                    base_ok=bt["base_z"] >= lf["power"]["switchboard_min_h"], cliff_overlap=pad.intersection(self.cliff_zone).area / 1e6,
                    cross=cross, cross_ok=all(c in allowed for c in cross), feed_len=feed.length)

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
