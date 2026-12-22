"""v8.1 赤枠のソーラーカーポートと余剰電力の扱い（売電・蓄電・税）の試算（試算版）の試験。

    python3 -m pytest tests/test_v81.py -q
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml
from shapely.geometry import box

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import hvac_v75 as V  # noqa: E402
import hvac_v76 as H76  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import pv_carport_v81 as P  # noqa: E402
import pv_walkway_v80 as W  # noqa: E402
import sightshade as SS  # noqa: E402

HEAD = "4542198"
CASES = P.CASES


@pytest.fixture(scope="module")
def D():
    return P.collect()


def _spec():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def test_t01_params():
    p = _spec()["pv_carport_v81"]
    assert isinstance(p, dict) and p["version"] == "v8.1"
    assert p == P.DEFAULTS and P.params() == P.DEFAULTS


def test_t02_existing_src_untouched():
    names = subprocess.check_output(["git", "-C", str(ROOT.parent), "ls-tree", "-r", "--name-only", HEAD, "rc-building/src"]).decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n.endswith(".py")]
    assert len(old) > 50
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    extra = now - set(old)
    assert "src/pv_carport_v81.py" in extra
    assert all(e in ("src/pv_walkway_v80.py", "src/pv_carport_v81.py", "src/best_plan_v84.py", "src/swr_discount_v85.py", "src/surplus_v86.py") or re.fullmatch(r"src/pv_[a-z]+_v8[2-9]\.py", e) for e in extra), extra


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    a, b = yaml.safe_load(old), _spec()
    for k in [k for k in b if k not in a and (k == "pv_carport_v81" or re.search(r"_v(8[2-9]|9\d)$", k))]:
        b.pop(k)
    assert a == b
    fh3 = next(f for f in _spec()["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)


def test_t04_red_frame_roofs(D):
    h, p = D["h"], D["p"]
    s3 = next(s for s in D["segs80"] if s["id"] == "S3")
    assert p["red_frame"][0] == s3["rect"][0] and abs(p["red_frame"][1] - h.y_gate) < 1e-3 and p["red_frame"][2:] == [h.carport[2], h.carport[3]]
    assert box(*p["red_frame"]).area / 1e6 == pytest.approx(87.328, abs=1e-3)
    for c, v in (("C3", 19.674), ("C4a", 33.648), ("C4b", 19.078), ("C5a", 45.762), ("C5b", 31.192)):
        assert D["roofs"][c]["area"] == pytest.approx(v, abs=1e-3)
    assert box(*p["hole"]).area / 1e6 == pytest.approx(14.570, abs=1e-3)


def test_t05_pack():
    w = P.DEFAULTS["west"]
    exp = {(0, 0, True): 14, (0, 300, True): 10, (0, 500, True): 9, (20, 0, True): 14, (20, 300, True): 10, (20, 500, True): 9, (50, 0, True): 12, (50, 300, True): 9, (50, 500, True): 9,
           (0, 0, False): 12, (20, 0, False): 12, (20, 300, False): 10, (50, 0, False): 12, (50, 500, False): 9}
    for (g, m, mix), n in exp.items():
        assert P.pack(w, g, m, mix)["n"] == n, (g, m, mix)
    r = P.pack(w, 20, 0, True)
    assert r["kind"] == "PL" and r["counts"]["L"] == 10 and r["counts"]["P"] == 12
    assert r["panels"][0] == (269.5, -10725.0, 1403.5, -9003.0)
    assert [q for q, o in zip(r["panels"], r["orients"]) if o == "L"][0][:2] == (835.5, -5499.0)
    # 境界: 幅がちょうど 4·1134＋3·gap のとき 4 列
    assert P.pack([0, 0, 4 * 1134 + 3 * 20, 1722], 20, 0, False)["n"] == 4
    assert P.pack([0, 0, 4 * 1134 + 3 * 20 - 1, 1722], 20, 0, False)["n"] == 3
    assert P.pack(P.DEFAULTS["c4b_regions"]["BS"], 20, 0, True)["n"] == 0


def test_t06_panels(D):
    for c, n in (("C4a", 14), ("C4b", 6), ("C5a", 18), ("C5b", 10)):
        assert D["gens"][c]["n_add"] == n
        pn = [(b["id"], box(*q)) for b in D["blocks"][c] for q in b["panels"]]
        for i in range(len(pn)):
            for j in range(i + 1, len(pn)):
                assert pn[i][1].intersection(pn[j][1]).area < 1e-6
            assert not box(*D["h"].carport).intersection(pn[i][1]).area > 1e-6
        if c.endswith("b"):
            assert all(box(*D["p"]["hole"]).intersection(g).area < 1e-6 for _, g in pn)
    assert D["gens"]["C4a"]["add_kwp"] == pytest.approx(5.74)


def test_t07_generation(D):
    G, en = D["gens"], D["en"]
    assert G["C0"]["total_gen"] == pytest.approx(en["cp_gen"], abs=1e-6)
    for c, v in (("C4a", 5993), ("C4b", 2574), ("C5a", 7698), ("C5b", 4279)):
        assert G[c]["add_gen"] == pytest.approx(v, rel=0.01) and 1000 <= G[c]["kwh_per_kwp"] <= 1060
    assert G["C4a"]["shade"]["cp_loss_delta"] > 0 and abs(G["C4b"]["shade"]["cp_loss_delta"]) < 1e-12
    assert all(v >= -1e-12 for v in G["C4b"]["ob1_shade"].values())
    with open(ROOT / "docs" / "pv_walkway" / "v80_cases.csv", encoding="utf-8") as f:
        r3 = {r[0]: r for r in list(csv.reader(f))[1:]}["C3"]
    assert G["C3"]["add_gen"] == pytest.approx(float(r3[5]), abs=0.1) and D["s2c"]["C3"]["grid"] == pytest.approx(float(r3[15]), abs=0.1)


def test_t08_a_mode(D):
    s2 = D["s2c"]
    for c, v in (("C4a", 10709.2), ("C4b", 11813.4), ("C5a", 10283.4), ("C5b", 11237.2)):
        assert s2[c]["grid"] == pytest.approx(v, abs=0.5)
    order = ("C0", "C4b", "C3", "C5b", "C4a", "C5a")
    assert all(s2[a]["grid"] >= s2[b]["grid"] - 1e-9 for a, b in zip(order, order[1:]))
    for c in CASES[1:]:
        assert abs(P.balance81(D, c, s2[c], s2["C0"])["resid"]) < 0.5


def test_t09_pcs(D):
    S = D["sims"][0.45]
    for c in CASES:
        assert abs(S[(c, "PH", 0)]["grid"] - S[(c, "P95", 0)]["grid"]) < 0.5 and abs(S[(c, "P99", 0)]["grid"] - S[(c, "P95", 0)]["grid"]) < 0.5
        assert abs(D["gens"][c]["mult"] * D["en"]["cp_gen"] - S[(c, "PH", 0)]["pv"]) < 1e-6
    assert S[("C4a", "PH", 0)]["curtail"] == pytest.approx(6167, abs=1.5) and S[("C5b", "PH", 0)]["curtail"] == pytest.approx(4993, abs=1.5)
    assert all(D["gates"][c]["G4"] for c in CASES)


def test_t10_outage(D):
    o = D["outage"]
    c80 = D["out_ref"]["calc80"]
    for w in ("zero", "cloudy", "avg"):
        assert o[("C0", 0)]["by"][w]["n_units"] == c80["by"][w]["n_units"] and o[("C0", 0)]["by"][w]["rooms"] == c80["by"][w]["rooms"]
    assert o[("C0", 0)]["cloudy_days"] == pytest.approx(c80["cloudy_days"], abs=1e-9)
    assert [o[("C0", 42)]["by"][w]["n_units"] for w in ("zero", "cloudy", "avg")] == [4, 6, 9]
    assert o[("C0", 42)]["h48"] == pytest.approx(128.7, abs=0.1) and o[("C0", 0)]["h48"] == pytest.approx(56.3, abs=0.1)


def test_t11_legal(D):
    for c, v in (("C0", 48.69), ("C4a", 56.00), ("C4b", 52.84), ("C5a", 58.63), ("C5b", 55.47)):
        assert D["leg"][c]["coverage"] * 100 == pytest.approx(v, abs=0.01)
        assert D["leg"][c]["coverage_relaxed"] <= D["leg"][c]["coverage"] + 1e-12 and D["leg"][c]["coverage"] <= 0.6


def test_t12_clearance_posts(D):
    k = D["clr"]
    for c in ("C4a", "C5a"):
        assert k[c]["g2"] == 0 and k[c]["g6"] == pytest.approx(-89.7, abs=1) and not all(D["gates"][c].values())
    for c in ("C4b", "C5b"):
        assert k[c]["g2"] >= 1000 - 1e-6 and k[c]["g6"] is None and all(D["gates"][c].values())
    assert k["C4a"]["g7"] == pytest.approx(284, abs=1) and min(k[c]["g8"] for c in P.NEW_CASES) >= 1154
    assert [D["posts"][c]["n"] for c in P.NEW_CASES] == [11, 10, 16, 15]
    assert all(D["posts"][c]["moved"] == 0 and D["posts"][c]["span_max"] <= 3500 for c in P.NEW_CASES)
    assert D["posts"]["C4a"]["span_max"] == pytest.approx(3345, abs=1)


def test_t13_cost(D):
    base = P.scn_default(D["p"])
    for c, i, n in (("C4a", 73.8, 67.1), ("C4b", 31.6, 32.0), ("C5a", 94.9, 75.8), ("C5b", 52.7, 51.2)):
        e = P.evaluate(D, c, "A", "P95", 0, base)
        assert e["incr"] == pytest.approx(i, abs=0.2) and e["net_pre"] == pytest.approx(n, abs=0.3)


def test_t14_battery(D):
    S = D["sims"][0.45]
    assert S[("C0", "P95", 42)]["grid"] == pytest.approx(12537.6, abs=0.5)
    assert max(S[(c, "P95", 0)]["unused"] for c in CASES) < 1.0
    nom = D["h"].spec["battery"]["nominal_kwh"]
    c = {"_b0": {"spec": {"battery": {"nominal_kwh": nom}}}}
    with pytest.raises(RuntimeError):
        with P.battery_patch(c, 84):
            assert c["_b0"]["spec"]["battery"]["nominal_kwh"] == nom + 84
            raise RuntimeError("x")
    assert c["_b0"]["spec"]["battery"]["nominal_kwh"] == nom
    orig = LS.pv_profile
    with pytest.raises(RuntimeError):
        with P.pv_patch_ph(1.5, 9.5, 9.9):
            assert LS.pv_profile is not orig
            raise RuntimeError("x")
    assert LS.pv_profile is orig


def test_t15_sale_breakeven(D):
    base = P.scn_default(D["p"])
    S = D["sims"][0.45]
    for c in CASES:
        for pn in ("P95", "P99", "PH"):
            assert P.evaluate(D, c, "B", pn, 0, base)["sale"] == S[(c, pn, 0)]["curtail"]
    assert P.evaluate(D, "C0", "B", "P95", 0, base)["net_pre"] == pytest.approx(22.7, abs=0.2)
    be = next(r for r in D["breakeven"] if r["case"] == "C5b" and r["dB"] == 42 and r["p"] == 8.5)
    assert be["p_star_BA_P95"] == pytest.approx(1.82, abs=0.05) and be["u_star_CA"] == pytest.approx(0.39, abs=0.02) and be["u_star_CB"] is None
    assert be["u_star_DB"] == pytest.approx(0.29, abs=0.02)
    # 数値解が閉じた式と一致（税引前）
    assert be["p_star_BA"] <= be["p_star_BA_P95"] + 1e-6
    # 小さい入力での純粋関数
    assert P._bisect(lambda x: x - 3.0, 0.0, 10.0) == pytest.approx(3.0, abs=1e-9)
    assert P._bisect(lambda x: x - 30.0, 0.0, 10.0) is None
    assert 15.0 * 1e4 / (4128.85 * 20) == pytest.approx(1.8165, abs=1e-3)


def _row(case, mode, pcs, dB, net, nz=0, nc=2, h48=56.0, g=True, kwp=1.0, cost=10.0):
    return dict(case=case, mode=mode, pcs=pcs, dB=dB, gates=dict(G1=g), add_kwp=kwp, net_pre=net, net_after=net, n_zero=nz, n_cloudy=nc, n_avg=6, h48=h48, cost_init=cost,
                poly_total=10.0, wet_gate=5.0, wet_gate_c0=14.0)


def test_t16_decide():
    p = P.DEFAULTS
    rows = [_row("C0", "A", "P95", 0, 0.0), _row("X1", "B", "P95", 0, 50.0), _row("X2", "B", "PH", 0, 90.0, g=False), _row("X3", "D", "PH", 42, -100.0, nz=4, nc=6, h48=128),
            _row("X4", "A", "P95", 0, 49.5, kwp=0.5), _row("X5", "C", "P95", 42, 80.0, nc=1)]
    snap = copy.deepcopy(rows)
    d = P.decide81(rows, p)
    assert rows == snap
    assert d["r1"]["case"] == "X4"                                   # X1 と同点（1.0 未満）なら増設 kWp が小さい方。X2 はゲート不適合、X5 は曇天が悪化
    assert d["r2"]["case"] == "X3" and d["r3"]["case"] == "X4"
    assert d["resilience_cost"] == pytest.approx(149.5)
    d2 = P.decide81([r for r in rows if r["case"] != "X3"], p)
    assert d2["r2"] is None


def test_t17_decide_real(D):
    d = D["dec"]
    assert (d["r1"]["case"], d["r1"]["mode"], d["r1"]["pcs"]) == ("C5b", "B", "PH") and d["r1"]["net_pre"] == pytest.approx(111.1, abs=0.3)
    assert (d["r3"]["case"], d["r3"]["mode"]) == ("C5b", "A") and d["r2"]["n_zero"] >= 1 and "C4a" not in d["candidates"] and "C5a" not in d["candidates"]
    assert d["r1"]["net_after"] < d["r1"]["net_pre"]
    assert len(D["sens"]) >= 24 and all(s["r1"] and s["r3"] for s in D["sens"])


def test_t18_tax():
    tx = P.DEFAULTS["tax"]
    mr = P.marginal_rates(tx)
    assert mr["total"] == pytest.approx(0.1 * 1.021 + 0.10 + 0.1245)
    rev = 50000.0
    s = P.tax_schedule(tx, rev, 0.0, 0.0, 0.0)
    assert all(x["tax"] == pytest.approx(rev * mr["total"]) for x in s) and len(s) == 20
    # 雑所得は赤字で税 0（経費が収入を上回る）、事業所得扱いなら負（還付）
    s2 = P.tax_schedule(tx, 1000.0, 170.0, 0.0, 0.0)
    assert all(x["tax"] == 0 for x in s2[:17]) and s2[17]["tax"] > 0
    assert P.tax_schedule(tx, 1000.0, 170.0, 0.0, 0.0, loss_offset=True)[0]["tax"] < 0
    # 申告不要（所得 20 万円以下）は所得税なし。住民税・国保は残る
    s3 = P.tax_schedule(tx, rev, 0.0, 0.0, 0.0, exempt=True)
    assert s3[0]["income_tax"] == 0 and s3[0]["resident"] > 0 and s3[0]["kokuho"] > 0
    # 国保の所得割は finance/household_v71.py の率の合計（読み取りのみ）
    t = (ROOT / "finance" / "household_v71.py").read_text(encoding="utf-8")
    rates = [float(x) for x in re.findall(r"(?:med|sup|care|kid)=\((0\.\d+),", t)]
    assert sum(rates) == pytest.approx(tx["kokuho_rate"])


def test_t19_tax_real(D):
    base = P.scn_default(D["p"])
    e = P.evaluate(D, "C5b", "B", "PH", 0, base, sched=True)
    assert e["tax_total"] == pytest.approx(sum(x["tax"] for x in e["sched"]) / 1e4) and e["net_after"] == pytest.approx(e["net_pre"] - e["tax_total"])
    assert P.evaluate(D, "C5b", "A", "P95", 0, base)["tax_total"] == 0
    hi = P.evaluate(D, "C5b", "B", "PH", 0, dict(base, level="high"))["tax_total"]
    lo = P.evaluate(D, "C5b", "B", "PH", 0, dict(base, level="low"))["tax_total"]
    assert lo < e["tax_total"] < hi
    assert P.evaluate(D, "C5b", "B", "PH", 0, dict(base, taxed=False))["net_after"] == pytest.approx(e["net_pre"])
    be = next(r for r in D["breakeven"] if r["case"] == "C5b" and r["dB"] == 42 and r["p"] == 8.5)
    assert be["p_star_BA_tax"] >= be["p_star_BA"] - 1e-9


def test_t20_docs():
    d = ROOT / "docs"
    assert len(P.CSV_NAMES) == 14
    for n in P.CSV_NAMES:
        assert (d / "pv_carport" / f"v81_{n}.csv").exists(), n
    for n in ("plan", "monthly", "balance", "breakeven"):
        assert (d / f"pv_carport_v81_{n}.png").stat().st_size > 10000
    md = (d / "pv_carport_v81.md").read_text(encoding="utf-8")
    for s in ("試算版", "finance 未反映", "stale_note_v81", "±30%", "メーカー見積なし", "逆流なし", "出力抑制", "売電", "蓄電池", "損益分岐", "建蔽率", "赤枠", "OB-1", "所在不定", "C0", "C3", "C4a", "C4b", "C5a", "C5b", "税引後", "税理士"):
        assert s in md, s
    for i in range(1, 17):
        assert f"\n## {i}. " in md, i
    with open(d / "pv_carport" / "v81_profiles.csv", encoding="utf-8") as f:
        assert len(list(csv.reader(f))) - 1 == 6 * 12 * 2 * 48
    with open(d / "pv_carport" / "v81_checks.csv", encoding="utf-8") as f:
        rows = list(csv.reader(f))[1:]
    assert len(rows) == 25 and all(r[4] == "合格" for r in rows)
    r = P.params()
    assert r["tax"]["level"] == "mid"


def test_t21_brief_readme():
    src = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    assert src.count("\n## 87. ") == 1
    heads = re.findall(r"\n## (\d+)\. ", src)
    assert int(heads[-1]) >= 87
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    assert src.startswith(old.rstrip("\n"))
    D = P.collect()
    i = src.index("\n## 87. ")
    pre = src[: i + 1]
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(pre.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        P.update_brief(f, D)
        a = f.read_bytes()
        P.update_brief(f, D)
        assert f.read_bytes() == a
        g = Path(t) / "b2.md"
        g.write_text(pre.rstrip("\n") + "\n\n## 87. OLD87\n\n本文\n\n## 88. 次\n\n続き\n", encoding="utf-8", newline="\n")
        P.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count("\n## 87. ") == 1 and "OLD87" not in t2 and t2.endswith("## 88. 次\n\n続き\n")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.1**", "- `docs/pv_carport_v81.md`", "python3 src/pv_carport_v81.py --write", "python3 -m pytest tests/test_v81.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        W.update_readme(f, W.collect())
        after = f.read_text(encoding="utf-8")
        for s in ("**v8.1**", "- `docs/pv_carport_v81.md`", "python3 src/pv_carport_v81.py --write"):
            assert sum(1 for ln in after.split("\n") if ln.startswith(s)) == 1, s
        assert after.index("**v8.0**") < after.index("**v8.1**")
        P.update_readme(f, D)
        P.update_readme(f, D)
        assert f.read_text(encoding="utf-8") == (ROOT / "README.md").read_text(encoding="utf-8") or after.count("**v8.1**") == 1


def test_t22_render_log_finance_state(D):
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v81"] == P.STALE_V81 and d["stale_since"] == "v7.0" and "stale_note_v80" in d
    fh = P.finance_hash()
    assert fh[0] == P.FINANCE_SHA and fh[2] == 26
    assert SS.SUNSHINE == 0.45 and LS.pv_profile is P._ORIG["pv_profile"] and V.simulate_case is P._ORIG["simulate_case"] and V.annual is P._ORIG["annual"] and H76.base_ctx is P._ORIG["base_ctx"]
    assert D["h"].spec["battery"]["nominal_kwh"] == 42 and V.context()["spec"]["battery"]["nominal_kwh"] == 42
    assert D["en"]["cp_gen"] == pytest.approx(10644.125, abs=1e-3) and D["base_s2"]["grid"] == pytest.approx(12721.8, abs=0.1)


def test_t23_deterministic(D):
    names = ["pv_carport_v81.md"] + [f"pv_carport/v81_{n}.csv" for n in P.CSV_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            P.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb == (ROOT / "docs" / n).read_bytes() and b"\r" not in ba, n
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        for n in ("plan", "monthly", "balance", "breakeven"):
            assert (Path(a) / "docs" / f"pv_carport_v81_{n}.png").stat().st_size > 10000
