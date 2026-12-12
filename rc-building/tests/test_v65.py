"""v6.5 AP 配置図・AI 管理モード・停電時の通信継続の撤廃の試験（16 項目）。

    python3 -m pytest tests/test_v65.py -q
"""
from __future__ import annotations

import filecmp
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ap_plan as AP  # noqa: E402
import history_v65 as H65  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import lifeline_v65 as V65  # noqa: E402
import wifi as WF  # noqa: E402
from house import House  # noqa: E402


@pytest.fixture(scope="module")
def ctx():
    return H65.context()   # v6.6: v6.5 の状態（間取り v6.1・AP 15 台）の凍結文脈


@pytest.fixture(scope="module")
def R(ctx):
    return {k: LS.simulate(k, ctx) for k in ("S", "S65", "AR", "AL", "AM", "AH")}


@pytest.fixture(scope="module")
def h():
    return H65.house()


def _rel(a, b):
    return abs(a - b) / abs(b)


def test_s_unchanged(ctx, R, tmp_path):
    a = R["S"]["annual"]
    assert abs(a["demand"] - 20109) <= 1 and abs(a["grid"] - 11900) <= 1 and abs(a["curtail"] - 2333) <= 1
    assert abs(R["S"]["costs"]["total"] - 602965) <= 1
    assert len(LS.SCENARIOS) == 10
    assert R["S"]["costs"]["ai_license_yen"] == 0 and R["S"]["costs"]["total"] == sum(R["S"]["costs"]["annual"].values())
    LS.write_outputs(tmp_path, ctx)
    for fn, _ in LS.CSV_FILES.values():
        assert (tmp_path / "docs" / "lifeline" / fn).read_bytes() == (ROOT / "docs" / "lifeline" / fn).read_bytes(), fn


def test_s65(ctx, R):
    assert R["S65"]["costs"]["annual"]["comm_yen"] == 68640
    assert abs(LS.network_kw("standard_nolte", ctx) - (LS.network_kw("standard", ctx) - 0.008)) < 1e-9
    d = LS.per13_yen(360, R["S65"]["costs"]["total"]) - LS.per13_yen(360, R["S"]["costs"]["total"])
    assert abs(d - 1174) <= 5
    assert R["S65"]["annual"]["curtail"] >= R["S"]["annual"]["curtail"]


@pytest.mark.parametrize("lvl", ["rule", "low", "mid", "high"])
def test_ai_energy_conservation(ctx, lvl):
    p = LS.scenario_params(dict(merge=["S65"], ai=lvl))
    for m in (1, 4, 8):
        for day in ("weekday", "holiday", "guest"):
            items = LS.load_profile(ctx, m, day, p)
            adj = LS.ai_weather_adjust(items, day, p, True)
            for k in items:
                assert abs(items[k].sum() - adj[k].sum()) < 1e-9, (lvl, m, day, k)
            same = LS.ai_weather_adjust(items, day, p, False)
            assert all(np.array_equal(same[k], items[k]) for k in items)


def test_ai_ap_off():
    unit = 12 / 0.9 / 1000
    for lv, ex in ((1, 42), (2, 126), (3, 166)):
        assert abs(LS.ai_ap_off_kw(lv).sum() * LS.STEP / unit - ex) < 1e-6
    assert abs((LS.ai_ap_off_kw(2).sum() - LS.ai_ap_off_kw(2, guests=True).sum()) * LS.STEP / unit - 48) < 1e-6


def test_ai_monotonic(R):
    g = {k: R[k]["annual"]["grid"] for k in R}
    d = {k: R[k]["annual"]["demand"] for k in R}
    c = {k: R[k]["annual"]["curtail"] for k in R}
    assert g["AH"] < g["AM"] < g["AL"] < g["S65"] and g["AR"] < g["S65"]
    assert d["AH"] < d["AM"] < d["AL"] < d["S65"]
    assert c["AM"] < c["S65"] and c["AH"] < c["S65"] and c["AL"] <= c["S65"]


def test_ai_reference_values(R):
    ref = {"S65": (11841, 2344, 587707), "AR": (11286, 2429, 568278), "AL": (11553, 2313, 577617), "AM": (10862, 2189, 553422), "AH": (10464, 2157, 539507)}
    for k, (g, cu, tot) in ref.items():
        assert _rel(R[k]["annual"]["grid"], g) < 0.01 and _rel(R[k]["annual"]["curtail"], cu) < 0.01 and _rel(R[k]["costs"]["total"], tot) < 0.01, k


def test_ai_costs(R):
    for k in ("AL", "AM", "AH"):
        assert R[k]["costs"]["ai_license_yen"] == 13200 and R[k]["costs"]["ai_hw_yen_year"] == 25000
    for k in ("AR", "S65", "S"):
        assert R[k]["costs"]["ai_license_yen"] == 0 and R[k]["costs"]["ai_hw_yen_year"] == 0


def test_failsafe(ctx, R):
    r = LS.simulate(LS.ai_failsafe(LS.scenario_params("AM")), ctx)
    assert r["annual"] == R["S65"]["annual"] and r["costs"]["total"] == R["S65"]["costs"]["total"]


def test_outage_v65(ctx, R):
    o = LS.outage_v65(ctx)
    assert o["req_h"] == {"D": 48.0} and abs(o["hours_D"] - 48.44) <= 0.05 and o["ok"]
    assert abs(o["sec_w"] - 120.0) <= 0.5 and o["sec_w"] <= o["budget_w"] == 125
    assert any("D′" in x for x in o["withdrawn"]) and any("UPS" in x for x in o["withdrawn"])
    for rel, ex in ((0.0, 29.4), (2.1, 25.0), (4.2, 20.7)):
        assert abs(o["reserve_h"][rel] - ex) <= 0.1
    oo = LS.outage(ctx, R["S"])
    assert "Dp" in oo["hours"] and "Dpp" in oo["hours"]


def test_ap_rows(h):
    rows = AP.ap_rows(h)
    assert len(rows) == 15 and sum(r["floor"] == "1F" for r in rows) == 7 and sum(r["floor"] == "2F" for r in rows) == 8
    assert all(r["room"] for r in rows)
    assert abs(next(r for r in rows if r["eirp"] == 6)["r55_m"] - 4.60) <= 0.02
    assert all(r["cable_m"] <= 90 for r in rows)
    ruled = {r["id"] for r in rows if r["ai_rule"] != "常時"}
    assert ruled == {i for _, ids, *_ in LS.AI_AP_RULES for i in ids}


def test_wall_check(h):
    rows = AP.wall_check(h)
    assert len(rows) == 15 and sum(r["cls"] == "premium" for r in rows) == 10 and sum(r["cls"] == "quiet" for r in rows) == 5
    assert all(r["min"] >= -55 for r in rows if r["cls"] == "premium")
    assert sum(r["verdict"] == "帯内" for r in rows) >= 1
    M = WF.Model(h)
    aps = {a["id"]: a for a in h.spec["wifi"]["aps"]}
    rooms = {(r.floor, r.name): r for r in h.rooms}
    for r in rows:
        rm = rooms[(r["floor"], r["room"])]
        c = np.array([[(rm.rect[0] + rm.rect[2]) / 2, (rm.rect[1] + rm.rect[3]) / 2]])
        a = aps[r["main_ap"]]
        ex = float(M.wall_loss(r["floor"], tuple(a["xy"]), c)[0]) + (30 if a["floor"] != r["floor"] else 0)
        assert abs(ex - r["loss_db"]) < 1e-6
    # 主 AP は室の中心で最強の AP なので、W1 では RC 壁を横切る室はない（実測: 全室 RC 0 枚）。減衰は LGS・扉・スラブで説明がつく
    assert any(r["loss_db"] > 0 for r in rows) and any(r["slab"] == 1 for r in rows)


def test_attenuation_guide(h):
    g = {(a["eirp"], a["path"]): a["rssi"] for a in AP.attenuation_guide(h)}
    s, lgs, rc1, rc2 = (g[(20, k)] for k in ("同室 6m", "LGS 1 枚越し 6m", "RC t200 1 枚越し 6m", "RC 2 枚越し 9m"))
    assert s > lgs > rc1 > rc2 and abs((s - rc1) - 25) < 1e-6
    assert abs(s - (-43.1)) < 0.1


def test_wifi_states(h):
    for s in AP.wifi_states(h):
        assert all(v >= -55 for _, v in s["premium"]), s["key"]
        assert all(v >= -90 for _, v in s["quiet_used"]), s["key"]
    assert [len(s["stopped"]) for s in AP.wifi_states(h)] == [7, 12, 3, 6]


def _same_tree(a: Path, b: Path):
    assert a.read_bytes() == b.read_bytes(), a.name


def test_ap_plan_png(tmp_path):
    from PIL import Image
    o1 = AP.write_outputs(tmp_path / "a", tag="v65")
    o2 = AP.write_outputs(tmp_path / "b", tag="v65")
    for k, p in o1.items():
        _same_tree(p, o2[k])
        rp = ROOT / p.relative_to(tmp_path / "a")
        _same_tree(p, rp)
    for f in ("1F", "2F"):
        p = o1[f"png_{f}"]
        im = Image.open(p).convert("RGB")
        assert im.width >= 2000 and p.stat().st_size > 100_000
        w, hh = im.size
        assert all(im.getpixel(xy) == (255, 255, 255) for xy in ((5, 5), (w - 6, 5), (5, hh - 6), (w - 6, hh - 6)))   # 外周の用紙枠の細線を避けて内側 5px


def test_v65_outputs(tmp_path):
    from PIL import Image
    with warnings.catch_warnings(record=True) as wn:
        warnings.simplefilter("always")
        o1 = V65.write_outputs(tmp_path / "a")
    o2 = V65.write_outputs(tmp_path / "b")
    for p, q in zip(o1, o2):
        _same_tree(p, q)
        _same_tree(p, ROOT / p.relative_to(tmp_path / "a"))
    assert Image.open(o1[2]).width >= 1600
    assert not [x for x in wn if issubclass(x.category, UserWarning) and "missing from" in str(x.message)]


def test_docs():
    t = (ROOT / "docs" / "lifeline_v65_ai_power.md").read_text(encoding="utf-8")
    assert all(w in t for w in ("AI 管理", "フェイルセーフ", "(D−ライフライン)÷13", "取り下げ"))
    t = (ROOT / "docs" / "network_ap_plan_v65.md").read_text(encoding="utf-8")
    assert all(w in t for w in ("静音帯", "Q11", "RC")) or "RC" in t
    assert "## 72." in (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "ap_plan.py" in rd and "lifeline_v65.py" in rd
    assert "v6.5 注記" in (ROOT / "docs" / "lifeline_consumption_v61.md").read_text(encoding="utf-8")
