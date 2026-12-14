"""v5.6 標準仮定敷地 S0・外構 4 系統の受け入れ試験（House を 1 回だけ構築する）。

    python3 tests/test_site_generic.py
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import house_legal  # noqa: E402
import performance as PF  # noqa: E402
from house import House  # noqa: E402
from shapely.geometry import LineString, Point, box as sbox  # noqa: E402

_C = {}


def _get():
    if not _C:
        h = House(ROOT)
        rows, sm, wq = house_legal.checks(h)
        _C.update(h=h, rows=rows, sm=sm)
    return _C


def test_site_s0_dims():
    """S0: 外装面から 西・北・東 2.0m、南（門の辺）12.0m。v6.1 の建物（外装面 13.19×12.79m）で 17.19×26.79m = 460.52m²（平坦・整形・所在不定）。v5.6 は 18.59×28.14m = 523.12m²。"""
    c = _get()
    h = c["h"]
    x0, y0, x1, y1 = h.site.bounds
    assert abs((x1 - x0) / 1000 - 17.19) < 1e-6 and abs((y1 - y0) / 1000 - 26.79) < 1e-6
    assert abs(h.site.area / 1e6 - 460.5201) < 1e-3 and abs(c["sm"]["site_area"] - 460.52) < 0.01
    assert (round(x0), round(y0), round(x1), round(y1)) == (-2245, -12245, 14945, 14545)
    assert len(h.site_pts) == 4 and h.donation_poly.is_empty and h.gsi["meta"]["origin_latlon"] is None
    assert [c_ for c_ in h.edge_class].count("門の辺") == 1 and h.edge_class[0] == "門の辺"
    assert abs(h.facade_az - 12.2788) < 1e-3
    d = h.spec["site"]["generic"]["bands"]
    assert (d["W"], d["N"], d["E"], d["S"]) == (2000, 2000, 2000, 12000)


def test_generator_reproduces_committed_data():
    """tools/make_site_generic.py の出力が data/site_generic.json と一致する（決定的）。"""
    import yaml
    import make_site_generic as G
    spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    out = G.build(spec)
    cur = json.loads((ROOT / spec["site"]["data"]).read_text(encoding="utf-8"))
    assert json.loads(json.dumps(out, ensure_ascii=False)) == cur
    assert cur["dem"]["z"][0][0] == 0.45 and not cur["road_edges"] and not cur["water"] and len(cur["buildings"]) == 4


def test_four_outer_systems():
    """外構は 4 系統だけ: 2.2m RC 塀・3 台用ソーラーカーポート・門（人用 W1.2／車用 W8.4）・塀の外のゴミ収集庫。"""
    h = _get()["h"]
    ex = h.spec["exterior"]
    fence_m = sum(g.length for g in h.fence_lines) / 1000
    assert abs(fence_m - 78.33) < 0.05 and h.fence_h == 2200 and h.fence_t == 150
    cp = h.carport
    assert (cp[2] - cp[0], cp[3] - cp[1]) == (8800, 6100) and list(cp[:2]) == [4990, -10445] and ex["carport_origin"] == [4990, -10445]
    assert len(h.stalls) == 3 and sbox(*cp).within(h.fence_poly.buffer(-h.fence_t))
    assert ex["gate_person"] == 1200 and ex["gate_vehicle"] == 8400 and ex["gate_setback"] == 1500
    names = {g[0] for g in h.gates}
    assert len(h.gates) == 2 and any("人" in n for n in names) and any("車" in n for n in names)
    gb = sbox(*h.garbage_box)                                 # 塀の外（門の辺と門の線の間）
    assert tuple(h.garbage_box) == (-1855, -11945, -255, -11145) and h.site.buffer(1).contains(gb)
    assert abs(h.y_gate - (-10745)) < 1 and gb.bounds[3] < h.y_gate      # 門の線（y=-10,745）より門の辺側


def test_abolished_elements_are_empty():
    """廃案にした要素は House に空（None）で残る（参照側はスキップする）。旧定義は docs/history/site_v55.json。"""
    h = _get()["h"]
    assert h.pergola is None and h.tank is None and h.farm is None and h.pv_reserve.is_empty
    assert h.plants == [] and h.donation_poly.is_empty and h.road_edges == []
    assert not h.garden_beds and not h.planters
    hist = json.loads((ROOT / "docs" / "history" / "site_v55.json").read_text(encoding="utf-8"))
    assert hist["version"] == "v5.5" and hist["numbers"]["fence_total_m"] > 200
    assert (ROOT / "docs" / "history" / "site_v56.json").exists() and (ROOT / "docs" / "history" / "site_gsi_v55.json").exists() and not (ROOT / "data" / "site_gsi.json").exists()


def test_building_v61_vs_v56_snapshot():
    """v6.1 の建物は v5.6（docs/history/site_v56.json の building_snapshot）から外形・室が変わる。外形 12.70×12.30m・延床 312.42・建築面積 170.57。偏心率・UA は v6.1 の実測。"""
    h = _get()["h"]
    snap = json.loads((ROOT / "docs" / "history" / "site_v56.json").read_text(encoding="utf-8"))["building_snapshot"]
    assert snap["outer_dims"] == [-245.0, -245.0, 14345.0, 13895.0]               # v5.6 の外形（壁芯 14.10×13.65m）
    assert list(h.outer_dims()) == [-245.0, -245.0, 12945.0, 12545.0]             # v6.1（壁芯 12.70×12.30m）
    assert [[r.floor, r.name, list(r.rect)] for r in h.rooms] != snap["rooms"]
    assert list(h.porch) == [5950, -3145.0, 7700, -245.0] and [list(c) for c in h.canopies] == [[-1245, -2245.0, 10400, -245.0], [-1245.0, -245, -245.0, 4500]]
    assert abs(h.building_area() - 170.57) < 0.01 and abs(sum(h.floor_area(f) for f in h.floors) - 312.42) < 0.01
    se = PF.seismic(h)["stories"]
    assert max(v["ecc"] for v in se.values()) <= 0.13 and abs(se[("1F", "X方向")]["ecc"] - 0.1002) < 0.003
    assert PF.envelope_tb(h)["UA_tb"] < 0.26 and abs(PF.envelope_tb(h)["UA_tb"] - 0.2483) <= 0.0005


def test_legal_rows():
    """LEGAL は 156 行・不適合 0・要確認 44（v6.6: N1 を追加。v6.1 は 155 行・要確認 43。v5.6 は 155 行・要確認 42。v6.1 は廊下 1,000 の行が要確認に。v5.5 は 167 行・要確認 44）。"""
    rows = _get()["rows"]
    assert len(rows) == 162   # v7.0: 158→162（コンセントの 4 行）。v6.9: 新 2 行を追加し v6.8 の行を外す（157→158）。v6.8: トイレの位置・隣接居室の収納の行を追加（156→157）
    assert sum(r["result"] == house_legal.NG for r in rows) == 0
    assert sum(r["result"] == house_legal.CHK for r in rows) == 45      # v7.0: 要確認 44→45（分電盤・回路・電力契約）
    items = {r["item"]: r for r in rows}
    assert "標準仮定敷地 S0" in items["敷地面積"]["basis"]
    assert not any("寄付" in r["item"] for r in rows)


def test_no_place_names_outside_history():
    """具体的な所在地名は docs/history/ と過去章の引用以外に残さない。"""
    bad = []
    for sub in ("src", "tools", "finance"):
        for p in (ROOT / sub).rglob("*.py"):
            t = p.read_text(encoding="utf-8")
            if "八王子" in t or "大和田" in t:
                bad.append(str(p.relative_to(ROOT)))
    assert not bad, bad


def test_outdoor_battery_stays_separate():
    """OB-1（屋外蓄電池）は外構 4 系統とは別の屋外設備。門の帯の西・カーポートの西 1.1m・塀の内側 1.3m。"""
    h = _get()["h"]
    ck = h.outdoor_battery_check()
    assert ck["carport_dist"] >= 1000 and ck["fence_dist"] >= 1300 - 1 and ck["building_dist"] >= 3000
    assert ck["cross"] == [] and ck["cross_ok"] and ck["base_ok"]
    assert abs(ck["feed_len"] - 945) < 1


def test_a02y_abolished():
    idx = json.loads((ROOT / "dist" / "index.json").read_text(encoding="utf-8"))
    nums = [s["number"] for s in idx["sheets"]]
    assert "A-02Y" not in nums and "A-02D" in nums and "A-02X" in nums
    assert not (ROOT / "dist" / "dxf" / "A-02Y.dxf").exists() and not (ROOT / "dist" / "png" / "A-02Y.png").exists()
    import house_sheets as hs
    assert not hasattr(hs, "donation_sheet")


XAW, XAS = 27758, 27878       # v6.1 の建物（延床 312.42m²・建築面積 170.57m²）で A-W・A-S の X（中×中）


def test_finance_s0():
    sys.path.insert(0, str(ROOT / "finance"))
    import land_option as lo
    s = lo.site_dims("S0")
    assert abs(s["area"] - 460.5201) < 1e-3 and s["bands"] == {"W": 2.0, "E": 2.0, "S": 12.0, "N": 2.0}
    it, tot, q = lo.outer_s0("中")
    assert abs(q["fence_m"] - 78.33) < 0.05 and tot == sum(it.values())
    assert lo.building_cost("中", "S0")[0]["外構"] == tot
    for k, x in (("A-W", XAW), ("A-S", XAS)):        # v6.1 の建物での実測（v5.6 は A-W 32,441・A-S 32,579）
        assert abs(lo.totals("中", "中", k)["X"] - x) <= 1, k


if __name__ == "__main__":
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith("test_") and callable(v):
            v()
            n += 1
            print("ok", k)
    print(f"{n} tests passed")
