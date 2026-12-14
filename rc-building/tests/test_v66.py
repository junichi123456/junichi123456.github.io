"""v6.6 図書室と未割当（2F 南西）の統合・AP の統合・ルール運用 AR を標準に（S66）の試験。

    python3 -m pytest tests/test_v66.py -q
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ap_plan as AP  # noqa: E402
import furniture as FN  # noqa: E402
import history_v65 as H65  # noqa: E402
import history_v66 as H66  # noqa: E402
import house_legal as HL  # noqa: E402
import layout_v61 as LV61  # noqa: E402
import lifeline_graphs as LG  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import lifeline_v66 as V66  # noqa: E402
import lighting as LT  # noqa: E402
import performance as PF  # noqa: E402
import wifi as WF  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"   # finance/ 配下（__pycache__ を除く 8 ファイル）の名前＋sha256 の集約（e47890d と同じ）


@pytest.fixture(scope="module")
def h():
    return H66.house()      # v6.8: v6.6 の凍結文脈（最新の間取りは v6.8）


@pytest.fixture(scope="module")
def h61():
    return House(ROOT, layout="v6.1")


@pytest.fixture(scope="module")
def ctx(h):
    return LS.context(house=h)


@pytest.fixture(scope="module")
def R(ctx):
    return {k: LS.simulate(k, ctx) for k in ("P66", "S66", "AL66", "AM66", "AH66")}


@pytest.fixture(scope="module")
def legal(h):
    return HL.checks(h)


def _room(h, floor, name):
    return next(r for r in h.rooms if r.floor == floor and r.name == name)


# 1 部屋
def test_01_rooms(h):
    assert h.layout_tag == "v6.6"
    assert not [r for r in h.rooms if r.floor == "2F" and r.name.startswith("未割当")]
    lib = _room(h, "2F", "図書室")
    assert tuple(lib.rect) == (100, 100, 5300, 3725) and abs(lib.area - 18.85) <= 0.01 and lib.habitable


# 2 LGS
def test_02_lgs(h):
    parts = h.LV.PARTS
    assert not [p for p in parts if p[0] == "2F" and p[1] == "y" and p[2] == 2550]
    q = [p for p in parts if p[0] == "2F" and p[1] == "x" and p[2] == 3775 and p[3] == 100][0]
    assert [(d[0], d[1]) for d in q[6]] == [(1200, 2000), (3400, 4200)]


# 3 版の切替
def test_03_layout_switch(h61):
    a = {r.name: r.area for r in h61.rooms if r.floor == "2F"}
    assert abs(a["図書室"] - 8.70) < 0.01 and abs(a["未割当（2F 南西）"] - 9.7875) < 0.001 and h61.layout_tag == "v6.1"
    ref = {r[0]: r[2] for r in LV61.ROOMS if r[1] == "2F"}
    assert tuple(_room(h61, "2F", "図書室").rect) == ref["図書室"] and tuple(_room(h61, "2F", "未割当（2F 南西）").rect) == ref["未割当（2F 南西）"]
    assert h61.LV.__name__ == "layout_v61"


# 4 延床・建蔽・容積
def test_04_areas_unchanged(h, h61):
    a, b = HL.summary(h), HL.summary(h61)
    assert abs(a["total"] - 312.42) <= 0.01 and abs(a["building_area"] - 170.57) <= 0.01
    assert abs(a["coverage"] * 100 - 37.04) <= 0.01 and abs(a["far"] * 100 - 67.84) <= 0.01
    assert all(abs(a[k] - b[k]) < 1e-9 for k in a)


# 5 余剰
def test_05_surplus(h):
    sp = h.surplus_report()
    assert sp["1F"]["area"] == 0 and sp["2F"]["area"] == 0 and sp["計"]["area"] == 0


# 6 構造は不変
def test_06_structure_unchanged(h, h61):
    s, s61 = PF.seismic(h), PF.seismic(h61)
    for k, v in s["stories"].items():
        v61 = s61["stories"][k]
        assert abs(v["ecc"] - v61["ecc"]) < 1e-12 and abs(v["wall_rate"] - v61["wall_rate"]) < 1e-12, k
    assert HL.wall_quantity(h) == HL.wall_quantity(h61)
    assert h.LV.RC_LINES is LV61.RC_LINES and h.LV.OPENINGS is LV61.OPENINGS or (h.LV.RC_LINES == LV61.RC_LINES and h.LV.OPENINGS == LV61.OPENINGS)


# 7 extra と図書室の床荷重
def test_07_library_load(h):
    assert PF.seismic(h, extra=None)["stories"] == PF.seismic(h)["stories"]
    ll = HL.library_load(h)
    assert ll["n"] == 2 and ll["levels"] == 9 and abs(ll["books_kg"] - 1737) <= 1 and ll["avg_n_m2"] < 1800
    assert abs(ll["t_req_2900"] - 171) <= 1 and ll["t_req_2900"] <= ll["slab_t"]
    assert ll["ecc_1fx"] <= 0.13 and ll["ecc_1fx"] > PF.seismic(h)["stories"][("1F", "X方向")]["ecc"] > 0.1


# 8 LEGAL
def test_08_legal(legal):
    rows = legal[0]
    assert len(rows) == 156 and not [r for r in rows if r["result"] == "不適合"] and sum(r["result"] == "要確認" for r in rows) == 44
    by = {r["item"]: r for r in rows}
    assert by["図書室の床の積載荷重（v6.6 統合）"]["result"] == "要確認"
    assert by["2F 図書室の避難用開閉窓（AW-12・参考）"]["result"] == "適合"
    assert [r for r in rows if r["item"].startswith("機械室（余剰のある階）")][0]["result"] == "適合"
    assert [r for r in rows if r["item"].startswith("寝室の広さ")][0]["result"] == "適合"
    for r in rows:
        t = r["required"] + r["planned"]
        assert "多目的（未割当（2F 南西" not in t, r["item"]       # T5 の「v6.5 は 多目的（未割当）9.79m²」は v6.5 の説明として残す
        assert "未割当（2F 南西）" not in t or "統合" in t, r["item"]


# 9 頁数
def test_09_legal_pages(h, legal):
    from sheetlib import legal_sheets
    assert len(legal_sheets(h, 11, legal[0])) == 6


# 10 採光
def test_10_daylight(legal):
    r = [x for x in legal[0] if x["item"] == "採光 2F 図書室"][0]
    assert "18.9m²" in r["planned"] or "9.24m²" in r["planned"]
    assert "9.24m²" in r["planned"]


# 11 照明
def test_11_lighting(h, h61):
    its = FN.items(h)
    lns = [l for l in LT.lines(h, its) if l["floor"] == "2F" and l["code"] == "LIB"]
    assert len(lns) == 2 and all(l["L"] == 3600 and l["lm_per_m"] == 2500 for l in lns)
    ill = [r for r in LT.illuminance_table(h, its) if r["floor"] == "2F" and r["room"] == "図書室"][0]
    assert ill["E"] >= 300 and abs(ill["E"] - 377) < 5
    l61 = [l for l in LT.lines(h61, FN.items(h61)) if l["floor"] == "2F" and l["code"] == "LIB"]
    assert len(l61) == 1 and l61[0]["L"] == 2550 and l61[0]["lm_per_m"] == 3500


# 12 家具
def test_12_furniture(h):
    its = FN.items(h)
    assert FN.check(h, its) == [] and len(its) == 59
    lb = [i for i in its if i.id == "LB-S1"][0]
    assert tuple(lb.rect) == (4950, 100, 5300, 3725)
    from shapely.geometry import box
    front = box(3350, 100, 4550, 1100)
    assert not [i for i in its if i.floor == "2F" and i.poly().intersects(front) and not i.poly().touches(front)]


# 13 AP
def test_13_aps(h):
    aps = h.spec["wifi"]["aps"]
    assert len(aps) == 14 and sum(a["floor"] == "1F" for a in aps) == 7 and sum(a["floor"] == "2F" for a in aps) == 7
    assert "AP2-2" not in [a["id"] for a in aps]
    a21 = next(a for a in aps if a["id"] == "AP2-1")
    assert a21["xy"] == [2700, 1900] and a21["eirp"] == 14 and a21["role"] == "図書室"
    assert len(H65.APS_V65) == 15 and "AP2-2" in [a["id"] for a in H65.APS_V65]


# 14 Wi-Fi
def test_14_wifi(h):
    st = WF.room_stats(h)
    sm = WF.summarize(st, h.spec["wifi"])
    assert sm["premium_min"] >= -55 and sm["general_cover_1F"] >= 0.90 and sm["general_cover_2F"] >= 0.90 and sm["general_min"] >= -75
    assert next(s for s in st if s["name"] == "図書室")["min"] >= -50
    st65 = WF.room_stats(H65.house())
    q = lambda S: sorted((s["floor"], s["name"], round(s["med"], 1), round(s["p90"], 1), round(s["min"], 1)) for s in S if s["cls"] == "quiet")
    assert q(st) == q(st65)


# 15 停止規則
def test_15_ap_rules():
    unit = 12 / 0.9 / 1000
    f = lambda lv, **k: LS.ai_ap_off_kw(lv, **k).sum() * LS.STEP / unit
    for lv, ex in ((1, 36), (2, 120), (3, 142)):
        assert abs(f(lv, rules=LS.AI_AP_RULES_V66) - ex) < 1e-6
    assert abs(f(2, rules=LS.AI_AP_RULES_V66) - f(2, guests=True, rules=LS.AI_AP_RULES_V66) - 48) < 1e-6
    for lv, ex in ((1, 42), (2, 126), (3, 166)):
        assert abs(f(lv) - ex) < 1e-6


# 16 Wi-Fi の状態
def test_16_wifi_states(h):
    st = AP.wifi_states(h)
    assert [len(s["stopped"]) for s in st] == [6, 11, 3, 5]
    assert all(s["premium_ok"] and s["quiet_ok"] for s in st)


# 17 S66
def test_17_s66(R, ctx):
    d0 = LS._existing_d0()
    a, s = R["S66"]["annual"], R["S66"]
    assert abs(a["demand"] - 19328) <= 60 and abs(a["grid"] - 11227) <= 35 and abs(a["curtail"] - 2442) <= 10
    assert abs(s["items"]["network"] - 2733.1) <= 1 and abs(s["costs"]["total"] - 566209) <= 600
    assert abs(LS.per13_yen(d0, s["costs"]["total"]) - 233369) <= 50
    assert R["S66"]["annual"]["grid"] < R["P66"]["annual"]["grid"] and R["S66"]["annual"]["demand"] < R["P66"]["annual"]["demand"]
    c = dict(R=R)
    assert all(V66.net_vs_s66(c, k) > 0 for k in ("AL66", "AM66", "AH66"))


# 18 フェイルセーフ
def test_18_failsafe(ctx, R):
    r = LS.simulate(LS.ai_failsafe_v66(LS.scenario_params("AM66")), ctx)
    assert r["annual"] == R["S66"]["annual"] and r["costs"]["total"] == R["S66"]["costs"]["total"]
    assert LS.simulate(LS.ai_failsafe(LS.scenario_params("AM66")), ctx)["annual"] == R["P66"]["annual"]


# 19 停電
def test_19_outage(ctx):
    o = LS.outage_v65(ctx)
    assert abs(o["hours_D"] - 48.44) <= 0.05 and o["ok"] and abs(o["shed_w"] - 261.7) <= 0.5 and abs(o["sec_w"] - 120.0) <= 0.5


# 20 凍結
def test_20_frozen_context():
    c = H65.context()
    S, S65, AR = (LS.simulate(k, c) for k in ("S", "S65", "AR"))
    assert abs(S["annual"]["demand"] - 20109) <= 1 and abs(S["costs"]["total"] - 602965) <= 1
    assert abs(S65["costs"]["total"] - 587707) <= 1 and abs(AR["costs"]["total"] - 568278) <= 1


# 21 v66 の生成物
def test_21_v66_outputs_deterministic(tmp_path):
    from PIL import Image
    o1 = V66.write_outputs(tmp_path / "a")
    o2 = V66.write_outputs(tmp_path / "b")
    for p, q in zip(o1, o2):
        assert p.read_bytes() == q.read_bytes(), p.name
        assert p.read_bytes() == (ROOT / p.relative_to(tmp_path / "a")).read_bytes(), p.name
    pngs = [p for p in o1 if p.suffix == ".png"]
    assert len(pngs) == 6
    for p in pngs:
        im = Image.open(p).convert("RGB")
        w, hh = im.size
        assert w >= 1600 and all(im.getpixel(xy) == (255, 255, 255) for xy in ((5, 5), (w - 6, 5), (5, hh - 6), (w - 6, hh - 6)))


# 22 AP 配置図 v66
def test_22_ap_plan_v66(tmp_path):
    o1 = AP.write_outputs(tmp_path / "a", tag="v66")
    o2 = AP.write_outputs(tmp_path / "b", tag="v66")
    assert len(o1) == 5
    for k, p in o1.items():
        assert p.read_bytes() == o2[k].read_bytes() == (ROOT / p.relative_to(tmp_path / "a")).read_bytes(), p.name
    assert len(o1["csv_ap"].read_text(encoding="utf-8").strip().splitlines()) == 15      # 見出し＋14 行


# 23 凍結の生成物の不変
def test_23_frozen_outputs(tmp_path):
    LS.write_outputs(tmp_path)
    for fn, _ in LS.CSV_FILES.values():
        assert (tmp_path / "docs" / "lifeline" / fn).read_bytes() == (ROOT / "docs" / "lifeline" / fn).read_bytes(), fn
    md = (tmp_path / "docs" / "lifeline_consumption_v61.md").read_text(encoding="utf-8")
    assert "v6.6 注記" in md and md == (ROOT / "docs" / "lifeline_consumption_v61.md").read_text(encoding="utf-8")
    o = LG.write_outputs(tmp_path)
    for p in o.values():
        assert p.read_bytes() == (ROOT / p.relative_to(tmp_path)).read_bytes(), p.name


# 24 finance 不変
def test_24_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA


# 25 文書
def test_25_docs():
    t = (ROOT / "docs" / "lifeline_v66_rule_standard.md").read_text(encoding="utf-8")
    assert all(w in t for w in ("S66", "ルール運用", "参考（将来オプション）", "(D−ライフライン)÷13", "48.4"))
    t = (ROOT / "docs" / "network_ap_plan_v66.md").read_text(encoding="utf-8")
    assert all(w in t for w in ("14 台", "AP2-2", "欠番"))
    assert "## 73." in (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "lifeline_v66.py" in rd and "layout_v66.py" in rd


# 26 render_log
def test_26_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    # v6.8 で最新の stale は v6.8。v6.6 の記録は stale_note_v66 に残る
    assert "stale_note_v66" in d and d["rooms"]["cuts"]["R2-10_library"]["stale_since"] == "v6.6"
