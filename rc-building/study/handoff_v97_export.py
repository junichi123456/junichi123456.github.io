"""v9.7 委託仕様書（study/handoff_v97/SPEC.md）に添える参考例 example/model.json・params.yaml を書き出す。
元: 改訂案 v9.5（study/layout_v95.py の案 A）＋ v9.0 の家具・ジム機器 ＋ v9.1 のカーポート C6。既存ファイルは読むだけ。
使い方: python3 study/handoff_v97_export.py   （約 80 秒）"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "study"), str(ROOT / "src")]
OUT = ROOT / "study" / "handoff_v97" / "example"
FL = {"1F": 1500, "2F": 4900}
N_SHIFT = 475                      # v9.4 でジム北の壁面が y6,525→7,000 に動いた分（北の壁に付く機器を追従させる）
KEEP = ["requirements", "structure", "glazing", "uv_shading", "interior", "wifi", "smart", "vehicle_security", "lifestyle", "security",
        "exterior_lighting", "exterior", "utilities", "finish", "colors", "facade_zones", "materials", "cg", "interior_palette",
        "interior_color_plan", "receptacles", "lighting", "glass_doors", "ldk_sill_counter", "condensation", "kitchen_open", "stairs",
        "lifeline", "theater_sound", "battery", "pv_self", "mech_rooms", "laundry", "long_life", "passage_check", "gym_sound"]


def n(v):
    return int(v) if float(v).is_integer() else round(float(v), 3)


ROLE = {"玄関土間": "entrance", "リビング・ダイニング": "ldk", "キッチン": "ldk", "ジム": "gym", "シアター": "theater", "図書室": "library", "主寝室": "bedroom_main",
        "ランドリー": "laundry", "浴室": "bath", "洗面・脱衣": "wash", "機械室": "mech", "階段": "stair", "PS・DS": "shaft"}


def role(name):
    """check.py が使う役割。室名が変わっても判定できるようにする"""
    if name in ROLE:
        return ROLE[name]
    for k, v in (("居室", "bedroom"), ("トイレ", "toilet"), ("廊下", "corridor"), ("収納", "storage"), ("前室", "buffer")):
        if name.startswith(k):
            return v
    return "other"


def r4(r):
    return [n(v) for v in r]


def main():
    import yaml
    import layout_v95 as L
    p = L.params()
    q = L.case_params(p)
    h = L._move(L.V._case_house(q, "L1"), p, p["a"]["header"])
    S = h.spec
    fv, pv = S["furniture_v90"], S["pv_full_v91"]

    rooms = {}
    for r in h.rooms:
        e = rooms.setdefault((r.floor, r.name), dict(floor=r.floor, name=r.name, role=role(r.name), habitable=bool(r.habitable), kind=getattr(r, "kind", ""), rects=[]))
        e["rects"].append(r4(r.rect))
    for e in rooms.values():
        e["area_m2"] = round(sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in e["rects"]) / 1e6, 4)

    walls = []
    for w in h.walls:
        if w.cat not in ("wall", "partition"):
            continue
        ops = []
        for o in w.openings:
            kind = "gap" if o.operation == "opening" else o.kind
            op = "tilt_in_escape" if o.label == "AW-12" else o.operation
            base = {"FDN": 0}.get(w.floor, FL.get(w.floor, 0))
            ops.append(dict(label=o.label, kind=kind, u0=n(o.u0), u1=n(o.u1), sill=n(o.z0 - base), head=n(o.z1 - base), operation=op,
                            swing=o.swing, hinge=o.hinge, name=o.name))
        walls.append(dict(floor=w.floor, id=w.side if w.cat == "wall" else "", type="RC" if w.cat == "wall" else "LGS", axis=w.axis, c=n(w.c),
                          u0=n(w.a), u1=n(w.b), t=n(w.t), z0=n(w.z0), z1=n(w.z1), openings=ops))
    note = {(a, b, n(c), n(d)): (s, t) for a, b, c, d, _e, _t, _o, s, t in map(lambda x: tuple(x)[:9], h.LV.PARTS)}
    for w in walls:
        if w["type"] == "LGS":
            w["sound"], w["between"] = note.get((w["floor"], w["axis"], w["c"], w["u0"]), ("", ""))

    # 家具: v9.5 の家具表に v9.0 の採用品を重ねる（主寝室は v9.2 の頭 東を優先）
    items = {}
    for i in L.V.items_case(h, q, "L1"):
        items[i.id] = dict(id=i.id, floor=i.floor, room=i.room, name=i.name.split("（v")[0], rect=r4(i.rect), bottom=n(i.z0 - FL[i.floor]), h=n(i.h),
                           front=i.front, source="v9.5")
    for k in ("PS-T", "PS-T-2F"):
        items[k]["name"] = "PS-T パイプスペース（トイレ系統の排水・通気）LGS＋耐水PB・点検扉"
    prods = fv["products"]
    for id_, _st, fl, room, key, rect, front, z, _old in fv["items"]:
        if id_.startswith("1MB-"):
            continue
        rect = list(rect)
        if id_ in ("G-RK", "G-PR", "G-BN", "J-K1"):
            rect[1] += N_SHIFT
            rect[3] += N_SHIFT
        pr = prods[key]
        items[id_] = dict(id=id_, floor=fl, room=room, name=f"{pr['name']}（{pr['model']}）", rect=rect, bottom=z, h=pr["H"], front=front, kg=pr.get("kg"),
                          source="v9.0" + ("・北へ475（追従、未承認）" if rect[1] != [x for x in fv["items"] if x[0] == id_][0][5][1] else ""))

    rec = S["receptacles"]
    recs = [dict(id=i["id"], floor=i["floor"], room=i["room"], xy=i["xy"], z=i["z"], side=i.get("side"), type="一般") for i in rec["items"]]
    ded = json.loads(json.dumps(rec["dedicated"], ensure_ascii=False))
    for d in ded:
        if d.get("id") == "PD1-11":
            d["xy"] = fv["gym"]["tm_outlet_new"][1:]

    # カーポート: C6（既定）と C5b（代替）
    R0 = S["exterior"]["carport_origin"]
    import preview3d_v88 as V88
    exist = [r4(x["rect"]) for x in V88.existing_panels(h, V88.params())]
    assert len(exist) == 25
    c5 = S["pv_plan_v82"]
    dy = 2250
    mv = lambda r: [r[0], r[1] + dy, r[2], r[3] + dy]  # noqa: E731
    b = S["battery"]
    carport = dict(
        default="C6",
        C6=dict(note="天面をほぼ全面 PV にした太い L 字（v9.1）。蓄電池を北へ 2,250 移設", roof_rects=[[4990, -10745, 13790, -4345], [145, -10745, 4990, -8045], [4990, -4345, 7990, -2245]],
                roof_m2=75.701, tilt_deg=3, panels_existing=exist, panels_new=[x[2:] for x in pv["panels_new"]], module_w=410, n_panels=31, kwp=12.71,
                posts_new=[x[1:] for x in pv["posts_new"]], eave_to_pv_min=600, eave_to_pv=1008, coverage_pct=53.48),
        C5b=dict(note="以前に採用した売電案（v8.2）。蓄電池は元の位置", roof_rects=[r4(R0 + [R0[0] + 8800, R0[1] + 6100])] + list(c5["area_rects"].values()),
                 hole=c5["hole"], n_panels=35, kwp=14.35, coverage_pct=55.47),
        battery_C6=dict(units=[mv(u["rect"]) for u in b["units"]], pad=mv(b["pad"]), step=mv(b["step"])))

    model = dict(
        schema="kawazanyo-handoff/2", version="v9.7", based_on="v9.5 案A", units="mm",
        coordinate="原点＝X1・Y1 の壁芯交点。+x 東、+y 北。z は GL±0 基準、sill・head・bottom・h は各階 FL 基準。u は壁の軸方向の絶対座標",
        grid=dict(x=dict(zip(h.gx_names, map(n, h.gx))), y=dict(zip(h.gy_names, map(n, h.gy)))),
        levels=dict(GL=0, FGL=h.fgl, FL1=1500, FL2=4900, RF=8300, parapet_top=8900, story_height=3400, ceiling_height=2800),
        shell=dict(rc_t=200, insulation=125, cladding=20, slab_t=220, base_slab_t=350, exterior_face=[-245, -245, 12945, 12545]),
        site=dict(note="標準仮定敷地 S0（実在しない）", rect=[-2245, -12245, 14945, 14545], area_m2=460.52, gate_line_y=-10745, fence_t=150, fence_h=2200,
                  gate_vehicle_x=[5190, 13590], gate_person_x=[145, 1345], coverage_max_pct=60, far_max_pct=200),
        floor_area_m2={"1F": 156.21, "2F": 156.21}, building_area_m2=246.267, daylight_k=3.0,
        rooms=list(rooms.values()), walls=walls,
        stair=dict(rect=[5500, 8300, 8000, 12200], risers=20, riser=170, tread=250, flight_width=1200, flight1_x=[5500, 6700], flight2_x=[6800, 8000],
                   landing=[5500, 10550, 8000, 12200], up="西の flight を北へ 10 段（蹴上）→踊場→東の flight を南へ 10 段"),
        furniture=list(items.values()), receptacles=recs, receptacles_dedicated=ded, carport=carport)
    text = json.dumps(model, ensure_ascii=False, indent=None, separators=(",", ":"))
    for key in ("rooms", "walls", "furniture", "receptacles", "receptacles_dedicated"):      # 1 要素 1 行（差分を読みやすく）
        body = ",\n".join("  " + json.dumps(x, ensure_ascii=False) for x in model[key])
        text = text.replace(json.dumps(key) + ":" + json.dumps(model[key], ensure_ascii=False, separators=(",", ":")), f'\n"{key}": [\n{body}\n]', 1)
    assert json.loads(text) == model
    (OUT / "model.json").write_text(text + "\n", encoding="utf-8")

    # params.yaml: spec.yaml から設備・仕上などを抜き、v9.x の変更を反映（費用・資金は入れない）
    P = {k: json.loads(json.dumps(S[k], ensure_ascii=False)) for k in KEEP}
    P["long_life"].pop("funding", None)
    for x in P["long_life"]["maintenance"]["items"]:
        x[4] = x[6] = None
    P["long_life"]["maintenance"].pop("reserve_per_year", None)
    for x in P["long_life"]["ceiling_hatches"]:
        if x[0] == "CH-1":
            x[2] = [3750, 4150, 4200, 4600]
        if x[0] == "CH-5":
            x[1] = "前室・機材（シアター）"
    P["pv_self"].update(export="surplus", grid="低圧・逆潮流あり（余剰売電）。系統連系の保護は電力会社との協議で決める", priority=c5["supersedes"][2]["new"])
    P["pv_self"].pop("price_yen_kwh", None)
    P["exterior"]["carport"] = "model.json の carport（既定 C6）を使う"
    P["exterior"]["approach"]["line"] = [[745, -10645], [745, -3745], [6500, -3745], [6500, -3145]]      # 玄関ドアの中心 6,500 に合わせる
    P["battery"].update(units=[dict(u, rect=mv(u["rect"])) for u in b["units"]], rect=mv(b["rect"]), pad=mv(b["pad"]), step=mv(b["step"]))
    P["receptacles"] = {k: v for k, v in P["receptacles"].items() if k not in ("items", "dedicated", "cost_unit_yen")}
    P["genkan"] = dict(doma_x0=5500, doma_x1=7150, step=S["genkan"]["step"], porch_x=[5900, 7100], bench=None, porch_rect=r4(h.porch))
    P["cg"].pop("site", None)
    (OUT / "params.yaml").write_text("# 設備・仕上・照明などの数値（現行案の参考値）。要求ではない。要求は SPEC.md\n"
                                     + yaml.safe_dump(P, allow_unicode=True, sort_keys=False, width=180), encoding="utf-8")
    print("rooms", len(rooms), "walls", len(walls), "furniture", len(items), "rec", len(recs), len(ded))


if __name__ == "__main__":
    main()
