"""v8.2 C5b の売電案（C5b・方式 B・PH）の本計画への反映（前提付き。オーバーレイ版）の試験。

    python3 -m pytest tests/test_v82.py -q
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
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

import house_legal as HL  # noqa: E402
import pv_carport_v81 as P  # noqa: E402
import pv_plan_v82 as Q  # noqa: E402
import pv_walkway_v80 as W  # noqa: E402
import best_plan_v84 as B84  # noqa: E402

HEAD = "fb3daef"


@pytest.fixture(scope="module")
def D():
    return Q.collect()


def _spec():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def _ck(D):
    return {c["no"]: c for c in D["checks"]}


def _csv(name):
    with open(ROOT / "docs" / "pv_plan" / f"v82_{name}.csv", encoding="utf-8") as f:
        return list(csv.reader(f))


def test_t01_params():
    p = _spec()["pv_plan_v82"]
    assert isinstance(p, dict) and p["version"] == "v8.2"
    assert p == Q.DEFAULTS and Q.params() == Q.DEFAULTS


def test_t02_existing_src_untouched():
    names = subprocess.check_output(["git", "-C", str(ROOT.parent), "ls-tree", "-r", "--name-only", HEAD, "rc-building/src"]).decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n.endswith(".py")]
    assert len(old) > 50
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    extra = now - set(old)
    assert "src/pv_plan_v82.py" in extra
    assert all(e in ("src/pv_plan_v82.py", "src/best_plan_v84.py", "src/swr_discount_v85.py", "src/surplus_v86.py") or re.fullmatch(r"src/pv_[a-z]+_v8[3-9]\.py", e) for e in extra), extra


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    a, b = yaml.safe_load(old), _spec()
    for k in [k for k in b if k not in a and (k == "pv_plan_v82" or re.search(r"_v(8[3-9]|9\d)$", k))]:
        b.pop(k)
    assert a == b
    fh3 = next(f for f in _spec()["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)


def test_t04_adopted_matches_v81(D):
    a, g, e = D["a"], D["a"]["gen"], D["a"]["ev"]
    ex = D["p"]["expect"]
    assert (g["n_add"], g["n_total"]) == (10, 35) and g["add_kwp"] == pytest.approx(4.10) and g["kwp_nameplate"] == pytest.approx(14.35)
    assert a["roof"]["area"] == pytest.approx(31.192, abs=1e-3)
    assert e["net_pre"] == pytest.approx(ex["net20_pre_man"], abs=0.05) and e["net_after"] == pytest.approx(ex["net20_after_man"], abs=0.05)
    r1 = a["dec"]["r1"]
    assert (r1["case"], r1["mode"], r1["pcs"]) == ("C5b", "B", "PH")
    assert e["sale"] == pytest.approx(4993.6, abs=0.1) and e["gain_yen"] == pytest.approx(94406, abs=0.5) and e["tax_total"] == pytest.approx(15.97, abs=0.01)
    assert D["D81"]["s2c"]["C5b"]["grid"] == pytest.approx(11237.2, abs=0.1) and g["total_gen"] == pytest.approx(14923.3, abs=0.1)
    ck = _ck(D)
    assert ck["K01"]["ok"] and ck["K02"]["ok"] and ck["K03"]["ok"]


def test_t05_area(D):
    ar = D["ar"]
    for k, v in zip(("BN", "BW", "BS", "SS", "S1", "S2"), (6.05625, 8.98675, 1.395, 2.640, 6.300, 5.814)):
        assert ar["areas"][k] == pytest.approx(v, abs=1e-6)
    assert ar["add_sum"] == pytest.approx(31.192, abs=1e-6)
    assert ar["max_int_pair"] < 1e-6 and ar["max_int_r0"] < 1e-6 and ar["max_int_canopy"] < 1e-6 and ar["symdiff"] < 1e-6
    assert ar["total"] == pytest.approx(255.4375, abs=1e-3) and ar["coverage"] * 100 == pytest.approx(55.47, abs=0.01)
    assert ar["margin"] == pytest.approx(20.87, abs=0.01) and ar["coverage"] <= 0.6
    assert ar["s1_porch"] == pytest.approx(1.575, abs=1e-6)
    # 矩形は 6 つとも重ならず、和が v8.1 の追加ポリゴンに一致
    rs = [box(*v) for v in D["p"]["area_rects"].values()]
    assert sum(r.area for r in rs) / 1e6 == pytest.approx(D["D81"]["roofs"]["C5b"]["area"], abs=1e-6)
    ck = _ck(D)
    assert ck["K04"]["ok"] and ck["K05"]["ok"] and ck["K06"]["ok"]


def test_t06_gates_posts(D):
    a, k = D["a"], D["a"]["clr"]
    assert all(a["gates"].values()) and len(a["gates"]) == 8
    assert k["g2"] >= 1000 - 1e-6 and k["g3"] == pytest.approx(2412.6, abs=1) and k["g7"] == pytest.approx(284.3, abs=1) and k["g8"] == pytest.approx(1155, abs=1)
    assert a["posts"]["n"] == 15 and a["posts"]["moved"] == 0
    assert _ck(D)["K07"]["ok"]
    el = _csv("elements")[1:]
    assert sum(1 for r in el if r[0] == "屋根矩形") == 6 and sum(1 for r in el if r[0] == "パネル") == 10 and sum(1 for r in el if r[0] == "柱") == 15 and sum(1 for r in el if r[0] == "穴") == 1


def test_t07_sheets(D):
    idx = json.loads((ROOT / "dist" / "index.json").read_text(encoding="utf-8"))["sheets"]
    rows = _csv("sheets")[1:]
    assert len(idx) == 53 and [r[0] for r in rows] == [s["number"] for s in idx]
    yes = [r[0] for r in rows if r[2] == "あり"]
    want = ["A-00", "A-01", "A-02", "A-02D", "A-02X", "A-02Z", "A-02Z2"] + [f"A-{i}" for i in range(11, 18)] + ["S-02", "S-04", "M-01", "M-07", "E-03"]
    assert sorted(yes) == sorted(want) and len(yes) == 19 and sum(1 for r in rows if r[2] == "なし") == 34
    assert _ck(D)["K08"]["ok"]


def test_t08_legal(D):
    now = (ROOT / "dist" / "LEGAL_CHECK.md").read_bytes()
    assert now == _git_show("dist/LEGAL_CHECK.md") and (ROOT / "dist" / "index.json").read_bytes() == _git_show("dist/index.json")
    rows = _csv("legal")[1:]
    assert len(rows) == 15
    for it in Q.LEGAL_ITEMS:
        assert sum(1 for r in rows if r[1] == it and r[5]) == 1, it
    for r in rows:
        if r[7].startswith("適合"):
            assert r[1] in Q.NUMERIC_JUDGED, r[1]
        else:
            assert r[7] in ("要確認", "不適合")
    assert {r[1] for r in rows if r[7] == "適合"} == set(Q.NUMERIC_JUDGED)
    assert next(r for r in rows if r[1].startswith("電気工作物"))[7] == "要確認" and next(r for r in rows if r[1].startswith("売電収入"))[7] == "要確認"
    assert len(HL.checks(D["h"])[0]) == 162
    assert _ck(D)["K09"]["ok"]


def test_t09_finance_inputs(D):
    fi, det = D["fi"], D["det"]
    c = fi["add"]
    assert fi["delta"] == pytest.approx(326.4825, abs=1e-6)
    assert (c["外構"], c["太陽光"], c["調査・申請・登記"]) == (pytest.approx(204.65), pytest.approx(92.0), pytest.approx(15.0)) and c["予備費"] == pytest.approx(14.8325, abs=1e-9)
    t1 = Q.make_totals(fi, 1.0)
    assert t1["W0"] == pytest.approx(63044.5175, abs=1e-6) and fi["t0"]["W0"] == pytest.approx(63371)
    assert t1["建物"] - fi["t0"]["建物"] == pytest.approx(fi["delta"]) and t1["総所要額"] - fi["t0"]["総所要額"] == pytest.approx(fi["delta"])
    up, u5 = fi["u_plan"], fi["u_l50"]
    assert len(up) == 50 and up[0] == pytest.approx(3.0543, abs=1e-3) and up[16] == pytest.approx(3.0543, abs=1e-3) and up[17] == pytest.approx(3.7456, abs=1e-3)
    assert up[19] == pytest.approx(3.7456, abs=1e-3) and up[20] == pytest.approx(11.8) and up[49] == pytest.approx(11.8) and u5[20] == pytest.approx(3.7456, abs=1e-3) and u5[49] == pytest.approx(3.7456, abs=1e-3)
    assert det["cash20_ex"] == pytest.approx(-138.81, abs=0.1) and det["diff_poly"] == pytest.approx(233.94, abs=0.05)
    assert det["cash50_ex"] == pytest.approx(103, abs=1.0) and det["cash20_in"] == pytest.approx(-153.64, abs=0.1)
    ck = _ck(D)
    assert ck["K10"]["ok"] and ck["K11"]["ok"] and ck["K12"]["ok"]
    # finance_patch は例外でも CV._T を戻す（元に "t" が無い場合も）
    st = dict(Q.CV._T)
    with pytest.raises(RuntimeError):
        with Q.finance_patch({"x": 1}):
            assert Q.CV._T["t"] == {"x": 1}
            raise RuntimeError("x")
    assert set(Q.CV._T) == set(st) and all(Q.CV._T[k] is v for k, v in st.items())
    Q.CV._T.pop("t", None)
    try:
        with pytest.raises(RuntimeError):
            with Q.finance_patch({"x": 1}):
                raise RuntimeError("x")
        assert "t" not in Q.CV._T
    finally:
        if "t" in st:
            Q.CV._T["t"] = st["t"]


def test_t10_mc(D):
    mc = D["mc"]
    assert len(mc) == 48 and all(math.isfinite(m["row"][c]) for m in mc for c in ("枯渇50年", "枯渇30年", "終価中央値", "終価10%点"))
    assert {m["variant"] for m in mc} == {"base", "plan", "plan_high", "plan_l50"} and {m["cfg"] for m in mc} == {"B65", "B60", "B100", "C3"}
    assert D["fi"]["u_l50"].sum() <= D["fi"]["u_plan"].sum()
    b = Q.mc_pick(mc, "B65", 0.04, "base")["row"]
    assert b["枯渇50年"] == pytest.approx(0.199, abs=0.001) and b["終価中央値"] == pytest.approx(84676.1261, abs=0.01) and b["終価10%点"] == pytest.approx(24696.1656, abs=0.01)
    assert _ck(D)["K13"]["ok"] and _ck(D)["K14"]["ok"]
    rows = _csv("finance_mc")
    assert len(rows) == 49
    # plan の差は CSV に出すだけ（符号は断定しない）。差の列は base 自身で 0
    for r in rows[1:]:
        if r[3] == "base":
            assert float(r[12]) == 0.0 and float(r[13]) == 0.0


def test_t11_pending():
    rows = _csv("pending")[1:]
    assert len(rows) == 12 and all(r[5] == "要確認" for r in rows)
    u13 = next(r for r in rows if r[0] == "U13")
    assert "C5b・方式 A・P95" in u13[3] and float(u13[4]) == pytest.approx(51.2, abs=0.05)
    md = (ROOT / "docs" / "pv_plan_v82.md").read_text(encoding="utf-8")
    br = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    ch = br[br.index("\n## 88. "):]
    for text in (md, ch, "\n".join(",".join(r) for r in rows)):
        for ln in text.split("\n"):
            if re.search(r"U\d+", ln):
                assert "確定" not in ln, ln


def test_t12_docs(D):
    d = ROOT / "docs"
    assert len(Q.CSV_NAMES) == 10
    for n in Q.CSV_NAMES:
        assert (d / "pv_plan" / f"v82_{n}.csv").exists(), n
    for n in ("site", "finance"):
        assert (d / f"pv_plan_v82_{n}.png").stat().st_size > 10000
    md = (d / "pv_plan_v82.md").read_text(encoding="utf-8")
    for s in ("本計画", "前提付き", "要確認", "C5b", "方式 B", "PH", "売電", "建蔽率", "55.47%", "求積", "stale_note_v82", "finance は変更していない", "オーバーレイ", "±30%", "メーカー見積なし",
              "税理士", "所在不定", "フォールバック", "OB-1", "10kW"):
        assert s in md, s
    for i in range(1, 15):
        assert f"\n## {i}. " in md, i
    assert "\n## 15. " not in md
    rows = _csv("checks")[1:]
    assert len(rows) == 18 and all(r[4] == "合格" for r in rows) and [r[0] for r in rows] == [f"K{i:02d}" for i in range(1, 19)]
    assert all(c["ok"] for c in D["checks"])


def test_t13_brief_readme_render_log():
    src = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    assert src.count("\n## 88. ") == 1
    heads = re.findall(r"\n## (\d+)\. ", src)
    assert int(heads[-1]) in (88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100)  # v8.4・v8.5・v8.6・v8.7・v8.8・v8.9・v9.0・v9.1・v9.2 が 89〜97 章を足す
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    i = src.index("\n## 88. ")
    assert src[:i].rstrip("\n") == old.rstrip("\n")
    for s in ("### 88.1 ", "### 88.2 ", "### 88.3 ", "### 88.4 ", "### 88.5 ", "### 88.6 "):
        assert s in src[i:], s
    D = Q.collect()
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(old.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        Q.update_brief(f, D)
        B84.update_brief(f, B84.collect())  # v8.4 の 89 章
        a = f.read_bytes()
        Q.update_brief(f, D)
        assert f.read_bytes() == a and (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_bytes().startswith(a)  # 90 章（v8.5）は後ろに続く
        g = Path(t) / "b2.md"
        g.write_text(old.rstrip("\n") + "\n\n## 88. OLD88\n\n本文\n\n## 89. 次\n\n続き\n", encoding="utf-8", newline="\n")
        Q.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count("\n## 88. ") == 1 and "OLD88" not in t2 and t2.endswith("## 89. 次\n\n続き\n")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.2**", "- `docs/pv_plan_v82.md`", "python3 src/pv_plan_v82.py --write", "python3 -m pytest tests/test_v82.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.1**") < rd.index("**v8.2**")
    # v8.0 / v8.1 の更新関数を後から実行しても v8.2 の追加が消えない（バイト一致のまま）
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        W.update_readme(f, W.collect())
        P.update_readme(f, P.collect())
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        Q.update_readme(f, D)
        Q.update_readme(f, D)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        b = Path(t) / "b.md"
        shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", b)
        W.update_brief(b, W.collect())
        P.update_brief(b, P.collect())
        assert b.read_bytes() == (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_bytes()
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / "dist" / "render" / "render_log.json", r)
        W.update_render_log(r)
        P.update_render_log(r)
        assert r.read_bytes() == (ROOT / "dist" / "render" / "render_log.json").read_bytes()
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v82"] == Q.STALE_V82 and d["stale_since"] == "v7.0" and d["stale_note_v81"] == P.STALE_V81 and "stale_note_v80" in d and "prev_stale_since" in d
    keys = list(d)
    keys = [k for k in keys if k not in ("stale_note_v85", "stale_note_v86", "stale_note_v87", "stale_note_v88", "stale_note_v89", "stale_note_v90", "stale_note_v91", "stale_note_v92", "stale_note_v93", "stale_note_v94", "stale_note_v95")]  # v8.5・v8.6・v8.7・v8.8・v8.9 が末尾に足す
    assert keys[-1] == "stale_note_v84" and keys[-2] == "stale_note_v82" and keys[-3] == "stale_note_v81"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k not in ("stale_note_v82", "stale_note_v84", "stale_note_v85", "stale_note_v86", "stale_note_v87", "stale_note_v88", "stale_note_v89", "stale_note_v90", "stale_note_v91", "stale_note_v92", "stale_note_v93", "stale_note_v94", "stale_note_v95")} == o


def test_t14_deterministic(D):
    names = ["pv_plan_v82.md"] + [f"pv_plan/v82_{n}.csv" for n in Q.CSV_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            Q.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb == (ROOT / "docs" / n).read_bytes() and b"\r" not in ba, n
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        for n in ("site", "finance"):
            assert (Path(a) / "docs" / f"pv_plan_v82_{n}.png").stat().st_size > 10000


def test_t15_finance_unchanged_state_restored(D):
    fh = Q.finance_hash()
    assert fh[0] == Q.FINANCE_SHA == P.FINANCE_SHA and fh[2] == 26
    st = D["cv_state0"]
    assert set(Q.CV._T) == set(st) and all(Q.CV._T[k] is v for k, v in st.items())
    assert Q.LO.UTILITY == 11.8 and Q.LO.totals("中", "中", "S0")["W0"] == pytest.approx(63371)
    assert D["D81"]["en"]["cp_gen"] == pytest.approx(10644.125, abs=1e-3) and D["D81"]["s2c"]["C0"]["grid"] == pytest.approx(12721.8, abs=0.1)
    assert D["a"]["leg"]["coverage_c0"] * 100 == pytest.approx(48.69, abs=0.01)
    sm = HL.checks(D["h"])[0]
    assert len(sm) == 162 and sum(1 for r in sm if r["result"] == HL.NG) == 0
    assert _ck(D)["K15"]["ok"] and _ck(D)["K16"]["ok"] and _ck(D)["K17"]["ok"] and _ck(D)["K18"]["ok"]
    assert np.all(np.asarray(D["fi"]["t0"]["ap"]["utility"]) == 11.8)
