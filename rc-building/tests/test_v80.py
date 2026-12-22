"""v8.0 ソーラーカーポートを人の通路まで延長したときの発電量（試算版）の試験。

    python3 -m pytest tests/test_v80.py -q
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest
import yaml
from shapely.geometry import box

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as H76  # noqa: E402
import hvac_v77 as H  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import pv_walkway_v80 as PW  # noqa: E402
import sightshade as SS  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
HEAD = "f02cb53"
CASES = PW.CASES
# 着手前（HEAD f02cb53）の既存 src/*.py の SHA256
SHA = {
    "src/ap_plan.py": "12f005aff5671ae76a753d1801d6aa55ffd7c05a59679fb7cad9db0e0d893629",
    "src/blend_master.py": "4ded8110a54e48b340e0a08246ea4fa85051b498c902d0359cc523ed42b08d4a",
    "src/build.py": "46d9251b75f404f3a27ddeaffff3720cf73ed15a052093b2957bd5b0b8604164",
    "src/cadlib.py": "745c511c58944bd1cff87857c76680a98015d43a2eb7b87bc837fb27e2d5a009",
    "src/cg_blender.py": "0fd2e6985f2c460a22807ecaccc8a36dbc1899cc27aa9d3964168e6029d6b058",
    "src/cg_interior.py": "c4b16eef772b81ea5e5107ea54c586081bb58d8829d12a4c83b7d08f1403e154",
    "src/export/__init__.py": "499645c36e53fd362a159635dd3db57084b0866214b121230e4cbf7dba6a7d43",
    "src/export/blender.py": "3c9300d99c82edbbc00677f5294e21a2536aecda1201526dfce335506b8bbb8a",
    "src/export/common.py": "78ff372e7a6f03776d847d13ba006147fb7cb17d682f38ebf5f6e87c2636dc7a",
    "src/export/dxf3d.py": "64031e7c7ad8ccc72a2d12fd7645f2608f052ee5c886e907096dd1e5cc0ee6ac",
    "src/export/geo.py": "ba7c4b91b78b99b4ae9e330d562c592283fc46a8b0c9a7c24240df94bb50b418",
    "src/export/ifc.py": "0d937ab1a90c30ebc1ba559dd722768dd62777008e987913378f8e6ddf0cd069",
    "src/export/manifest.py": "b9fe0f83839de7f3a715de98832871551ba4bb66919375641df28811df01e87f",
    "src/export/obj.py": "215d65941f3ee61acb0719b7872971053739296faf86b3753f093b919a1e5171",
    "src/export/tables.py": "faf679e52d96f8e771bd8ef5a86f5fcd0192ecfbcb1054b49701c619ceb5c4a8",
    "src/export_blender.py": "2e09bb2768184071a4935c25573390485d57dfa8a5ac5317bd4b3cf76607b829",
    "src/furniture.py": "50cd4e61197ffe970b252d7f9ae88ad942874e50b05222a778a0d0a43397a4d9",
    "src/furniture_shapes.py": "c0afaefa86a1fbca480f4f9ae2bf231ba20f95c4229790e3c855a2d9a776367f",
    "src/furniture_sheets.py": "b2c94c300c0e1a6a50a671a45305c3905b6ce0116055cd4829697283f5f02ef0",
    "src/geom.py": "0b71e140a49e65b3938f1c1a28077b2d91a737a209639b4a74cd9ccf4654d478",
    "src/history_v65.py": "809fd6858ff7e4fd5c7abdf73ada1dc3fb378301cff2700c2bde4099d97e9fc2",
    "src/history_v66.py": "1a1d1e3364e0455f45f81260240273f4f8c2b98bdc98db70cb6601187c18a2c3",
    "src/history_v68.py": "e3bb07ce3ad72d6da84b3743625bff7e2b32faabb4ec97d4db971b37c8aaf0c3",
    "src/history_v69.py": "30ffe1462ca48d7275844ec5f0fe37bd560c345ddbe3d63125f73e6ec5343c8a",
    "src/house.py": "1642c0e50240ccb951d2d97e7cd9110ba8d7c37914d310796c9541f90ea35d53",
    "src/house_legal.py": "3fe2568a534c476559e5933817ae1e3a1071edc7d8a290eacc0ef43bdc7fea85",
    "src/house_sheets.py": "410a6d01d56cc29eac6d12d50aaba98d367af91d82bb3cd92f6f5920799165a5",
    "src/hvac_v75.py": "38862b8da61565c98387e8928f0c97f95b3738d4df8f52cc22ca12f1424e13f7",
    "src/hvac_v76.py": "1f31a20744880ef95542cdf185c56022c6180eccb8a2483437a89c05303a960c",
    "src/hvac_v77.py": "a055bcc6f30b8095cbd571f42da6131db1ad99b001e9259a3c6239704e88e5fd",
    "src/interior.py": "aa15f438b679308da988a95615633ed52470824c79ea40ab220974e5e6c1943b",
    "src/interior_shell.py": "c6f59e2beae670abb0b642eeebc2d36aa35e14e4f8ce53be2d2a043ac3085078",
    "src/kitchen_open.py": "d99125ddfdd483f882ad7918cd2abfe574b4734460324d5c35984897e9b942c7",
    "src/laundry_v78.py": "2129338631bd9b6a3ead561841a535684ba734f083d1b08e33a70bbe5a6303e4",
    "src/laundry_v79.py": "ec90785995b7bdf546b3180be64acef7fd4d19f297637fa952b894f60a13f0f8",
    "src/layout_v61.py": "13f32abfc95a9e60db19fcff9913a7e54e543bdfd572c44447f858bb75d9d9f4",
    "src/layout_v66.py": "8bdb3941a0ba0c639dc259a7e6ce8dab70bc8553592c0245063736988ef1fbda",
    "src/layout_v68.py": "049490bcb94a0a6cf40b6406397fb1fac1f98bbc3cd1dcf9d9fdf6f7ff4707ab",
    "src/layout_v69.py": "0f3493bc4b32936b3988b0c997446182163a19f51513d260273d6439b92d3bbd",
    "src/lifeline_graphs.py": "fbaa5c37c80ccb76c1ca8e2d94399dcda87bff648dceb7bd134e39ab31db72de",
    "src/lifeline_sim.py": "7941d969cb41ec0027620e38572962d3f4f8f3b492327cf6fead433f9a398d98",
    "src/lifeline_v65.py": "202cbee063ff3fc2f0ec6d619c7473ff6797261d07e0244df68270320e57407e",
    "src/lifeline_v66.py": "4cd74422262ac7243deabfcaeaa91eb3a34b844b4f164f1ccf24ea198ce1e1dd",
    "src/lifestyle.py": "b1481b9f738abe95599ac8cf8880f604f6ece6d2b04b1fbb3b31e35aab001093",
    "src/lighting.py": "eca0dc8171d89682a79ea4cc5fbc1cbcd3aea3a0fd12e6cae4a5341e3c752e30",
    "src/lighting_sheets.py": "68b712e26c5501b115161895f6b1a7fabb871638fa1bd82cbdb8c95406fa19a4",
    "src/long_life_sheets.py": "ed5f7e499dc84da2b26006d182cce6a6c7c40218307884708c101298128b7d21",
    "src/maintenance.py": "ad532ce7c3565953c8d3d1b26287a5553e12808a9462947e4e8c1dfce3e63aa3",
    "src/master_build.py": "766082ff2af35d7164e7d12cc7e31df42bb6c915b70a5696332c709e499d3b6c",
    "src/model3d.py": "ef6caed67d2a1de6a15a81fa82e1b370b83579940a3fef64f0de120e078c57ca",
    "src/performance.py": "b4b3f72bb9812c3085cf90a6df8537529a6ebe589e9c819da88332fc48692a80",
    "src/receptacle_sheets.py": "ee313d84283ca4facc430e3d62c30104323ce9569687a6eeb44b02aae142dcb6",
    "src/receptacles.py": "8f2b4f29e62f550495484a5ea2ab83927ce57044c3dc65db7ddcf47384976c34",
    "src/render_cg.py": "67b14ee0adaf5a44a9b1cd465eb219102d4e1dbaa5a9e9f17a40622b4d5c56da",
    "src/render_interior.py": "db085bc820c8d735c27108cf4a9cc5e8ccfb78c90cbb61410bd4a1b5914adad2",
    "src/render_rooms.py": "a8702feffc8ab152a357b7834a49a764dc04f6d8865cbc0d155c04adcc668dfb",
    "src/render_zones.py": "bac186d17a7d0e5d93ca22aceea2efbd8425fa36152445c0dec193570f9792f7",
    "src/security.py": "a8e3500c0fe1afa0d224db46a1d61b0f90e04ddd20ecf93cf6db2ec5744f7659",
    "src/services.py": "1eb77e966881abf2c904cd19c766e06a7a16f035094c042c1355a6bd5ee8a386",
    "src/sheetlib.py": "a9dfe5905cc6db16b986a2715ef844fd05cde9a49908a1c213d51f33a201cd04",
    "src/shoot.py": "3cca77ef79cccc296ef992603d511bc4af73cbe434fa9f6e6aeabb3390bb075f",
    "src/shoot_blender.py": "3deb2885441b1d7bcd35853b0204c58b66b71b0187aea84904ba03ae9b489989",
    "src/shoot_compat.py": "edca7cfa31560146913609a403890823b37697d66e7c9c02f553e905f3bfa4ff",
    "src/sightshade.py": "7a3a1fccfad7de2e48f05770b1cfa391be47235292d7571c89b859f1100c1070",
    "src/views.py": "f57ad7edfa580270dc6216bf1480779e254c7bbc21d098eee3c56c68853e0666",
    "src/wifi.py": "0c3035c9804722360dc049509f8ae28dd463a36d67d522c1522184699632a66d",
    "src/wiring.py": "3bdac55c5363af43eb7e1acf2c5ce9155a2a739c44580d8b221a44fd06d37106",
    "src/wiring_sheets.py": "6d03d13cde9d44b94bd82d85f7c273681f411c76f065f0fd8a130c4380f1f224",
    "src/zone_sheets.py": "1f85e9e0f3fb44508123bbc72b835e462329e8570662a944666aec7f0fddfed1",
}


@pytest.fixture(scope="module")
def D():
    return PW.collect()


def _spec():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def test_t01_params():
    s = _spec()
    p = s["pv_walkway_v80"]
    assert isinstance(p, dict) and p["version"] == "v8.0"
    assert p == PW.DEFAULTS
    assert PW.params() == PW.DEFAULTS


def test_t02_existing_src_untouched():
    for rel, sha in SHA.items():
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel
    now = {p.relative_to(ROOT).as_posix() for p in (ROOT / "src").rglob("*.py")}
    extra = now - set(SHA)
    assert "src/pv_walkway_v80.py" in extra
    assert all(e in ("src/pv_walkway_v80.py", "src/best_plan_v84.py", "src/swr_discount_v85.py", "src/surplus_v86.py") or re.fullmatch(r"src/pv_[a-z]+_v8[1-9]\.py", e) for e in extra), extra


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    a, b = yaml.safe_load(old), _spec()
    b.pop("pv_walkway_v80")
    for k in [k for k in b if k not in a and re.search(r"_v(8[1-9]|9\d)$", k)]:
        b.pop(k)
    assert a == b
    fh3 = next(f for f in _spec()["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)


def test_t04_segments(D):
    segs = {s["id"]: s for s in D["segs"]}
    for sid, area, n, kwp in (("S1", 6.300, 2, 0.82), ("S2", 5.814, 2, 0.82), ("S3", 7.560, 3, 1.23)):
        s = segs[sid]
        assert s["area_m2"] == pytest.approx(area, abs=0.001) and s["n"] == n and s["kwp"] == pytest.approx(kwp, abs=1e-9)
        rb = box(*s["rect"])
        pb = [box(*r) for r in s["panels"]]
        assert len(pb) == n
        for i, g in enumerate(pb):
            assert rb.buffer(1e-6).contains(g)
            for g2 in pb[i + 1:]:
                assert g.intersection(g2).area < 1e-6
    h = D["h"]
    others = [box(*h.carport)] + [box(*r) for r in h.canopies]
    ids = list(segs)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            assert box(*segs[a]["rect"]).intersection(box(*segs[b]["rect"])).area == 0
        for o in others:
            assert box(*segs[a]["rect"]).intersection(o).area == 0
    s1 = segs["S1"]["panels"]
    assert s1[0] == (5356.0, -4156.0, 6490.0, -2434.0)
    assert segs["S2"]["panels"][0][0] == 845.5 and segs["S3"]["panels"][0] == (178.0, -10078.0, 1312.0, -8356.0)


def test_t05_generation(D):
    G, en = D["gens"], D["en"]
    assert G["C0"]["total_gen"] == pytest.approx(en["cp_gen"], abs=1e-6)
    assert G["C0"]["add_gen"] < G["C1"]["add_gen"] < G["C2"]["add_gen"] < G["C3"]["add_gen"]
    for c in CASES[1:]:
        for sid, gen in G[c]["gens"].items():
            s = next(x for x in D["segs"] if x["id"] == sid)
            loss = G[c]["shade"]["segs"][sid]["loss"]
            assert 0 <= loss <= 0.05
            assert gen == pytest.approx(s["kwp"] * 1050.0 * en["f_cp"] * (1 - loss), rel=1e-9)
            assert 1000 <= gen / s["kwp"] <= 1050
    for c, add, mult, peak in (("C1", 853, 1.0802, 9.96), ("C2", 1706, 1.1603, 10.70), ("C3", 2993, 1.2812, 11.81)):
        assert G[c]["add_gen"] == pytest.approx(add, rel=0.03)
        assert G[c]["mult"] == pytest.approx(mult, rel=0.03)
        assert D["peaks"][c] == pytest.approx(peak, rel=0.03)
    for c, kwp, n in (("C1", 0.82, 27), ("C2", 1.64, 29), ("C3", 2.87, 32)):
        assert G[c]["add_kwp"] == pytest.approx(kwp, abs=1e-9) and G[c]["n_total"] == n
    for sid, v in (("S1", 0.0085), ("S2", 0.0098), ("S3", 0.0026)):
        assert G["C3"]["shade"]["segs"][sid]["loss"] == pytest.approx(v, abs=0.0006)
        assert G["C3"]["shade"]["segs"][sid]["dec"] < 0.01


def test_t06_totals(D):
    G, en = D["gens"], D["en"]
    for c in CASES:
        assert G[c]["total_gen"] == pytest.approx(G[c]["cp_gen_adj"] + G[c]["add_gen"], abs=1e-9)
        assert G[c]["mult"] * en["cp_gen"] == pytest.approx(G[c]["total_gen"], abs=1e-6)
        mp = sum(m["pv"] for m in D["s2c"][c]["months"])
        assert mp == pytest.approx(D["s2c"][c]["pv"], abs=0.5)
    with open(ROOT / "docs" / "pv_walkway" / "v80_cases.csv", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    r = {x[0]: x for x in rows[1:]}
    for c in CASES:
        assert float(r[c][6]) == pytest.approx(D["gens"][c]["total_gen"], abs=0.06)
        assert float(r[c][15]) == pytest.approx(D["s2c"][c]["grid"], abs=0.06)


def test_t07_c0_unchanged(D):
    ctx = PW.life_ctx()
    orig = LS.pv_profile
    base = LS.simulate("S66", ctx)
    with PW.pv_patch(1.0, 9.5):
        assert LS.pv_profile is not orig
        res = LS.simulate("S66", ctx)
    assert LS.pv_profile is orig
    for k in ("demand", "pv", "direct", "batt", "charge", "curtail", "grid"):
        assert res["annual"][k] == base["annual"][k], k
    assert res["costs"]["total"] == base["costs"]["total"]
    assert base["annual"]["grid"] == pytest.approx(11208.1, abs=0.05)


def test_t08_s2_c0(D):
    b = D["base_s2"]
    assert b["grid"] == pytest.approx(12721.8, abs=0.1)
    assert b["demand"] == pytest.approx(21058.8, abs=0.1)
    assert b["total_yen"] == pytest.approx(618523.8, abs=0.1)
    assert b["hvac_kwh"] == pytest.approx(9791.6, abs=0.1)
    chk = D["s2_chk"]
    for k in ("grid", "demand", "total_yen", "curtail"):
        assert abs(chk["sim"][k] - chk["full"][k]) < 1e-6, k
    for c in CASES:
        assert D["s2c"][c]["hvac_kwh"] == pytest.approx(b["hvac_kwh"], abs=1e-9)
        assert D["s2c"][c]["demand"] == pytest.approx(b["demand"], abs=1e-6)
    # env を出たら元に戻っている
    assert V.annual is PW._ORIG["annual"] and V.simulate_case is PW._ORIG["simulate_case"] and H76.base_ctx is PW._ORIG["base_ctx"]


def test_t09_balance(D):
    for c in CASES[1:]:
        for a, b0 in ((D["s66"][c], D["s66"]["C0"]), (D["s2c"][c], D["s2c"]["C0"])):
            r = PW.balance(D, c, a, b0)
            assert abs(r["resid"]) < 0.5                         # Δ自家消費＋Δ抑制＋Δ蓄電池の損失＋クリップ＝増設発電
            assert abs(r["resid_spec"]) < 20.0                   # 仕様書の 3 項の式の残差は蓄電池の損失ぶん（差異として md に明記）
            assert r["d_self"] <= r["add"] + 1e-9 and r["clip"] >= -1e-9 and r["d_loss"] >= -1e-9
    for k in ("s66", "s2c"):
        for a, b in zip(CASES, CASES[1:]):
            assert D[k][a]["grid"] >= D[k][b]["grid"] - 1e-9
            assert D[k][a]["curtail"] <= D[k][b]["curtail"] + 1e-9


def test_t10_outage(D):
    r = D["out_ref"]
    assert (r["zero"]["n_units"], r["cloudy"]["n_units"], r["avg"]["n_units"]) == (0, 2, 6)
    for w in ("zero", "cloudy", "avg"):
        assert r["calc1"]["by"][w]["n_units"] == r[w]["n_units"] and r["calc1"]["by"][w]["rooms"] == r[w]["rooms"]
    assert r["cloudy"]["rooms"] == ["主寝室", "居室A"]
    for w in ("zero", "cloudy", "avg"):
        seq = [D["out"][c]["by"][w]["n_units"] for c in CASES]
        assert seq == sorted(seq)
    assert all(D["out"][c]["by"]["zero"]["n_units"] == 0 for c in CASES)
    assert [D["out"][c]["by"]["avg"]["n_units"] for c in CASES] == [6, 7, 7, 8]
    assert [D["out"][c]["by"]["cloudy"]["n_units"] for c in CASES] == [2, 2, 2, 2]
    assert r["calc1"]["cloudy_days"] == pytest.approx(r["design_cloudy_days"], rel=0.2)


def test_t11_pcs(D):
    assert D["peaks"]["C0"] < 9.5
    pc = D["pcs_tab"]
    for c in CASES:
        assert D["p"]["pcs_options"][D["pcs_pick"][c]] <= 9.9 + 1e-9
        assert D["p"]["pcs_options"][D["pcs_pick"][c]] + D["batt_pcs"] <= D["pcs_limit"]
    clip = [D["gens"][c]["mult"] * D["en"]["cp_gen"] - D["s2c"][c]["pv"] for c in CASES]
    assert clip[0] == pytest.approx(0, abs=1e-6) and 0 <= clip[1] <= clip[2] <= clip[3]
    assert pc["C3"]["P99"]["clip"] <= pc["C3"]["P95"]["clip"]


def test_t12_coverage(D):
    sm = D["leg"]["C0"]
    assert sm["coverage"] == pytest.approx((170.5655 + 53.68) / 460.52, abs=1e-4)
    for c in CASES:
        lg = D["leg"][c]
        assert lg["coverage"] == pytest.approx(sm["coverage"] + lg["add_area"] / sm["site_area"], abs=1e-12)
        assert lg["coverage"] <= 0.60 and lg["margin_m2"] > 0 and lg["overlap_m2"] < 1e-9
    assert D["leg"]["C3"]["coverage"] == pytest.approx(0.5297, abs=1e-4)


def test_t13_clearance(D):
    for c in CASES[1:]:
        k = D["clr"][c]
        assert k["ob1_min"] >= 1000 and k["head_min"] >= 2100 and k["posts_ok"]
    assert all(q["ok"] for q in D["posts"])
    assert D["clr"]["C3"]["ob1_min"] == pytest.approx(1545, abs=1)


def test_t14_cost_decide(D):
    p = D["p"]
    cm = p["cost_man"]
    for c in CASES[1:]:
        g, cr = D["gens"][c], D["cost"][c]
        incr = g["add_kwp"] * cm["pv_per_kwp"] - g["panel_area"] * cm["poly_per_m2"] + cr["pcs"]
        assert cr["pv_incr"] == pytest.approx(incr, abs=1e-9)
        assert cr["payback"] > 0
        assert cr["saving_yen"] == pytest.approx((D["s2c"]["C0"]["grid"] - D["s2c"][c]["grid"]) * LS.PRICES["kwh_yen"], abs=1e-6)
    assert D["cost"]["C1"]["pv_incr"] == pytest.approx(10.5, abs=0.1) and D["cost"]["C3"]["pv_incr"] == pytest.approx(36.9, abs=0.1)
    import copy
    rows = copy.deepcopy(D["rows"])
    snap = copy.deepcopy(rows)
    d1, d2 = PW.decide(rows, p), PW.decide(rows, p)
    assert d1 == d2 and rows == snap
    ok = {r["case"] for r in rows if r["case"] == "C0" or all(r["gates"].values())}
    assert d1["pv_pick"] in ok
    bad = copy.deepcopy(rows)
    for r in bad:
        if r["case"] != "C0":
            r["incr_man"] = 1e6
    assert PW.decide(bad, p)["pv_pick"] == "C0"
    bad2 = copy.deepcopy(rows)
    bad2[3]["gates"]["G1"] = False
    assert "C3" not in PW.decide(bad2, p)["candidates"] and PW.decide(bad2, p)["pv_pick"] != "C3"


def test_t15_docs():
    d = ROOT / "docs"
    for n in PW.CSV_NAMES:
        assert (d / "pv_walkway" / f"v80_{n}.csv").exists(), n
    assert len(PW.CSV_NAMES) == 8
    for n in ("plan", "monthly", "balance"):
        assert (d / f"pv_walkway_v80_{n}.png").stat().st_size > 10000
    md = (d / "pv_walkway_v80.md").read_text(encoding="utf-8")
    for s in ("試算版", "finance 未反映", "stale_note_v80", "±30%", "メーカー見積なし", "逆流なし", "出力抑制", "建蔽率", "C0", "C1", "C2", "C3", "S1", "S2", "S3", "所在不定"):
        assert s in md, s
    for i in range(1, 15):
        assert f"\n## {i}. " in md, i
    br = (d / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    for n in (82, 83, 84, 85, 86):
        assert br.count(f"\n## {n}. ") == 1, n
    import re
    heads = re.findall(r"\n## (\d+)\. ", br)
    assert int(heads[-1]) >= 86 and br.count("\n## 86. ") == 1
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.0**", "pv_walkway_v80.md", "tests/test_v80.py"):
        assert s in rd, s


def test_t16_deterministic(D):
    names = ["pv_walkway_v80.md"] + [f"pv_walkway/v80_{n}.csv" for n in PW.CSV_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            PW.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb, n
            assert ba == (ROOT / "docs" / n).read_bytes(), n
            assert b"\r" not in ba
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n


def test_t17_brief_append():
    src = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    i = src.index("\n## 86. ")
    pre = src[: i + 1]
    D = PW.collect()
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "brief.md"
        f.write_text(pre.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        base = f.read_bytes()
        PW.update_brief(f, D)
        PW.update_brief(f, D)
        got = f.read_text(encoding="utf-8")
        assert got.encode("utf-8").startswith(base.rstrip(b"\n"))
        assert got.count("\n## 86. ") == 1 and got.startswith(pre.rstrip("\n"))
        # 86 章が途中にある場合も、後ろの章を残して置き換える
        g = Path(t) / "b2.md"
        g.write_text(pre.rstrip("\n") + "\n\n## 86. OLD86\n\n本文\n\n## 87. 次\n\n続き\n", encoding="utf-8", newline="\n")
        PW.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count("\n## 86. ") == 1 and "OLD86" not in t2 and t2.endswith("## 87. 次\n\n続き\n")


def test_t18_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v80"] == PW.STALE_V80
    assert d["stale_since"] == "v7.0"
    assert "stale_note_v78" in d and "stale_note_v79" in d


def test_t19_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA


def test_t20_state_restored(D):
    assert SS.SUNSHINE == 0.45
    assert LS.pv_profile is PW._ORIG["pv_profile"]
    assert V.simulate_case is PW._ORIG["simulate_case"] and V.annual is PW._ORIG["annual"] and H76.base_ctx is PW._ORIG["base_ctx"]
    assert abs(V.context()["k"] - PW.life_ctx()["k"]) < 1e-12
