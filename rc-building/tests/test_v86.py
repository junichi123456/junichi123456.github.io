"""v8.6 株式 100%・取り崩し率 1.5% の年ごとの余剰（surplus_v86）の試験。

    python3 -m pytest tests/test_v86.py -q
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import surplus_v86 as S  # noqa: E402

HEAD = S.HEAD0


@pytest.fixture(scope="module")
def D():
    return S.collect()


def _spec():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def _ck(D):
    return {c["no"]: c for c in D["checks"]}


def test_t01_params(D):
    p = _spec()["surplus_v86"]
    assert isinstance(p, dict) and p["version"] == "v8.6"
    assert p == S.DEFAULTS and S.params() == S.DEFAULTS
    assert _ck(D)["K01"]["ok"]


def test_t02_existing_src_untouched():
    names = subprocess.check_output(["git", "-C", str(ROOT.parent), "ls-tree", "-r", "--name-only", HEAD, "rc-building/src"]).decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n.endswith(".py")]
    assert len(old) > 50
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    extra = now - set(old)
    assert "src/surplus_v86.py" in extra
    assert all(e == "src/surplus_v86.py" or re.fullmatch(r"src/[a-z0-9_]+_v(8[7-9]|9\d)\.py", e) for e in extra), extra


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    a, b = yaml.safe_load(old), _spec()
    for k in [k for k in b if k not in a and (k == "surplus_v86" or re.search(r"_v(8[7-9]|9\d)$", k))]:
        b.pop(k)
    assert a == b
    md = (ROOT / "docs" / "best_plan_v84.md").read_text(encoding="utf-8")
    for w in ("全館空調", "LGS", "C8・C9", "未評価", "ランドリー機器", "本判定", "参考判定", "LD79A", "LD69", "L2a", "S2", "A0"):
        assert w in md, w
    for txt in list(S.HVAC_TXT.values()) + list(S.LM_TXT.values()) + list(S.LD_TXT.values()):
        key = txt.split("（")[0]
        assert key in md, key


def test_t04_run_fixed_pure(D):
    c = D["cases"][0]
    p, q = S.case_params(c["totals"], 0.04, "中")
    q = dict(q)
    q["nisa"] = 1e12                       # 全額 NISA（課税なし）で手計算できる形にする
    q["w0"] = 100000.0
    z = np.zeros((4, S.T, 3))
    g = (1 + (q["mu"] - q["cost"])) * 1.0  # 実質の年利（σ=0・インフレ一定）
    o = S.run_fixed(c["totals"], 0.04, "中", 0.015, "G1", "SP4", True, z=z, pq=(p, q))
    base = o["base"]
    V = 100000.0
    for t in range(6):
        wd = max(0.015 * V, base[t])
        assert o["V"][0, t] == pytest.approx(V, rel=1e-9)
        assert o["WD"][0, t] == pytest.approx(wd, rel=1e-9) and o["SP"][0, t] == pytest.approx(base[t])
        assert o["S"][0, t] == pytest.approx(wd - base[t], abs=1e-9)
        assert not o["short"][0, t]
        V = (V - wd) * g
    assert np.all(o["V"][:, :6] == o["V"][0, :6]) and np.all(np.isinf(o["depl"]))
    # G1s: 1.0% の不足は負の余剰、資産からは 1.0% だけ
    o1 = S.run_fixed(c["totals"], 0.04, "中", 0.010, "G1s", "SP4", True, z=z, pq=(p, dict(q, w0=60000.0)))
    assert o1["S"][0, 0] == pytest.approx(0.010 * 60000.0 - base[0]) and o1["S"][0, 0] < 0 and o1["short"][0, 0]
    assert o1["WD"][0, 1] == pytest.approx(0.010 * o1["V"][0, 1])
    g1 = S.run_fixed(c["totals"], 0.04, "中", 0.010, "G1", "SP4", True, z=z, pq=(p, dict(q, w0=60000.0)))
    assert g1["S"][0, 0] == 0.0 and g1["short"][0, 0] and g1["WD"][0, 0] == pytest.approx(base[0])
    # G2: 不足年が無ければ G1 と同じ取り崩しで、外部現金＝累計余剰
    g2 = S.run_fixed(c["totals"], 0.04, "中", 0.015, "G2", "SP4", True, z=z, pq=(p, q))
    assert np.allclose(g2["WD"][0, :6], o["WD"][0, :6]) and g2["ext"][0] == pytest.approx(o["S"][0].sum(), rel=1e-9)
    # 枯渇: 資産が小さければ 2 年目に尽き、以後 V=WD=SP=S=0
    d = S.run_fixed(c["totals"], 0.04, "中", 0.015, "G1", "SP4", True, z=z, pq=(p, dict(q, w0=1000.0)))
    assert d["depl"][0] == 2
    assert np.all(d["V"][0, 2:] == 0) and np.all(d["WD"][0, 2:] == 0) and np.all(d["SP"][0, 2:] == 0) and np.all(d["S"][0, 2:] == 0)
    assert d["S"][0, 0] == 0.0 and d["short"][0, 0]


def test_t05_repro(D):
    ck = _ck(D)
    assert ck["K02"]["ok"] and ck["K03"]["ok"]
    for m in D["mus"]:
        rec = D["repro"][("X00", m)]
        assert rec["maxdiff"] <= 1e-6 and rec["depl_equal"]
    for (cid, m), rec in D["repro"].items():
        assert abs(rec["depl50"] - rec["ref"]) <= 0.001, (cid, m)


def test_t06_totals_and_utility(D):
    assert _ck(D)["K04"]["ok"] and _ck(D)["K11"]["ok"]
    w0 = {c["id"]: c["W0"] for c in D["cases"]}
    assert w0["X00"] == pytest.approx(63371.0) and w0["X01"] == pytest.approx(63314.8, abs=0.1)
    assert w0["X10"] == pytest.approx(62474.8, abs=0.1) and w0["X07"] == pytest.approx(63018.2, abs=0.1)
    u = {c["id"]: c["util"] for c in D["cases"]}
    assert (u["X01"]["black0"], u["X01"]["black_c"], u["X01"]["black_s"]) == (0, 2, 6) and u["X01"]["h48"] == pytest.approx(56.3)
    assert (u["X10"]["black0"], u["X10"]["black_c"], u["X10"]["black_s"]) == (4, 6, 9) and u["X10"]["h48"] == pytest.approx(128.7)
    assert u["X07"]["panels"] == 35 and u["X07"]["bcr"] == pytest.approx(55.47) and u["X07"]["battery"] == 42 and u["X13"]["battery"] == 84 and u["X12"]["battery"] == 168
    assert not u["X03"]["sale"] and u["X01"]["sale"] and not u["X09"]["sale"] and u["X10"]["sale"]


def test_t07_first_year_identities(D):
    assert _ck(D)["K05"]["ok"] and _ck(D)["K06"]["ok"]
    for (cid, m), f in D["first"].items():
        assert f["wd_min"] == pytest.approx(0.015 * f["w0"]) and f["wd_max"] == pytest.approx(0.015 * f["w0"])
        assert f["sp_min"] == pytest.approx(f["base0"]) and f["sp_max"] == pytest.approx(f["base0"])
    assert 0.015 * D["first"][("X00", 4)]["w0"] - D["first"][("X00", 4)]["base0"] == pytest.approx(192.26, abs=0.01)


def test_t08_expected(D):
    assert _ck(D)["K07"]["ok"] and _ck(D)["K08"]["ok"]
    sm = D["main"][("X01", 4)]["sm"]
    assert sm["Y"]["S"][1][0] == pytest.approx(199.1, abs=0.1)
    # 年ごとの分位は P10 ≦ P50 ≦ P90
    for key in D["main"]:
        Y = D["main"][key]["sm"]["Y"]
        for nm in ("V", "WD", "S", "cum"):
            assert np.all(Y[nm][0] <= Y[nm][1] + 1e-9) and np.all(Y[nm][1] <= Y[nm][2] + 1e-9)


def test_t09_discount(D):
    assert _ck(D)["K09"]["ok"]
    for (cid, m), d in D["main"].items():
        rr = d["ruin"]
        assert rr["k0"] == (0.5 * rr["raw50"] if rr["ok0"] else rr["raw50"])
        assert rr["k3"] == (0.5 * rr["raw50"] if rr["ok3"] else rr["raw50"])
        assert rr["raw50"] <= 100 and rr["med_max"] >= 1.5 - 1e-9
    rows = D["tables"]["ruin"][1]
    assert all(r[6] != "" and r[14] != "" for r in rows)       # 生の値と割引後が対で出る


def test_t10_diff_sens_shape(D):
    assert _ck(D)["K10"]["ok"] and _ck(D)["K12"]["ok"] and _ck(D)["K13"]["ok"]
    assert len(D["tables"]["table"][1]) == 360
    assert len(D["tables"]["sensitivity"][1]) == 11 * 2 * 3
    assert {r[0] for r in D["tables"]["sensitivity"][1]} == {f"S{i}" for i in range(11)}


def _csvs():
    out = {}
    for n in S.CSV_NAMES:
        with open(ROOT / "docs" / "surplus" / f"v86_{n}.csv", encoding="utf-8", newline="") as fh:
            out[n] = list(csv.reader(fh))
    return out


def test_t11_docs():
    c = _csvs()
    assert len(c["table"]) == 361 and len(c["cases"]) == 1 + 15 + 2 and len(c["checks"]) == 17
    assert all(r[-1] == "合格" for r in c["checks"][1:])
    for n in ("paths", "cases"):
        assert (ROOT / "docs" / f"surplus_v86_{n}.png").stat().st_size > 10000
    md = (ROOT / "docs" / "surplus_v86.md").read_text(encoding="utf-8")
    for w in ("株式 100%", "B100", "取り崩し率 1.5%", "余剰", "生活費 360", "期初時価総額", "累計", "中央値", "P10", "P90", "不足年", "ユーザーの前提", "足切り", "50 年破綻率", "割引後", "生の値",
              "評価ルール", "E1", "C0", "C5b", "蓄電池", "売電", "建蔽率", "finance は変更していない", "stale_note_v86", "所在不定", "実質"):
        assert w in md, w
    for i in range(1, 15):
        assert f"\n## {i}. " in md, i
    assert "\n## 15. " not in md and "\r" not in md
    lines = md.split("\n")
    for i, ln in enumerate(lines[:-1]):
        if ln.startswith("|") and "割引後" in ln and lines[i + 1].startswith("|---"):
            assert "生" in ln, ln
    for ln in lines:
        assert not re.search(r"(東京|大阪|京都|横浜|名古屋)", ln)


def test_t12_brief(D):
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    new = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", old)]
    N = max(heads) + 1
    title = S.BRIEF_TITLE
    assert new.count(f"\n## {N}. {title}") == 1 and new.startswith(old.rstrip("\n"))
    assert len(re.findall(r"\n## \d+\. " + re.escape(title), new)) == 1
    assert S.brief_n(old) == N
    for k in range(1, 7):
        assert f"### {N}.{k} " in new
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(old.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        S.update_brief(f, D)
        a = f.read_bytes()
        S.update_brief(f, D)
        j = new.find(f"\n## {N + 1}. ")  # v8.7 以降の章はこの章の後ろに足される
        real = new if j < 0 else new[:j].rstrip("\n") + "\n"
        assert f.read_bytes() == a and a == real.encode("utf-8")
        g = Path(t) / "b2.md"
        g.write_text(old.rstrip("\n") + f"\n\n## {N}. {title}\n\nOLD\n\n## {N + 1}. 次\n\n続き\n", encoding="utf-8", newline="\n")
        S.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count(f"\n## {N}. ") == 1 and "OLD" not in t2 and t2.endswith(f"## {N + 1}. 次\n\n続き\n")


def test_t13_readme_render_log(D):
    import best_plan_v84 as B84
    import pv_carport_v81 as P
    import pv_plan_v82 as Q
    import pv_walkway_v80 as W
    import swr_discount_v85 as S85
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.6**", "- `docs/surplus_v86.md`", "python3 src/surplus_v86.py --write", "python3 -m pytest tests/test_v86.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.5**") < rd.index("**v8.6**")
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        W.update_readme(f, W.collect())
        P.update_readme(f, P.collect())
        Q.update_readme(f, Q.collect())
        B84.update_readme(f, B84.collect())
        S85.update_readme(f, S85.collect())
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        S.update_readme(f, D)
        S.update_readme(f, D)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / "dist" / "render" / "render_log.json", r)
        W.update_render_log(r)
        P.update_render_log(r)
        Q.update_render_log(r)
        B84.update_render_log(r)
        S85.update_render_log(r)
        S.update_render_log(r)
        sys.path.insert(0, str(ROOT / "study"))
        import hist_mc_v87 as H87  # v8.7 が末尾に stale_note_v87 を足す
        H87.update_render_log(r)
        import preview3d_v88 as V88  # v8.8 が末尾に stale_note_v88 を足す
        V88.update_render_log(r)
        import interior_v89 as V89  # v8.9 が末尾に stale_note_v89 を足す
        V89.update_render_log(r)
        import furniture_v90 as F90  # v9.0 が末尾に stale_note_v90 を足す
        F90.update_render_log(r)
        import pv_full_v91 as V91  # v9.1 が末尾に stale_note_v91 を足す
        V91.update_render_log(r)
        import layout_v92 as V92  # v9.2 が末尾に stale_note_v92 を足す
        V92.update_render_log(r)
        import layout_v93 as V93  # v9.3 が末尾に stale_note_v93 を足す
        V93.update_render_log(r)
        import layout_v94 as V94  # v9.4 が末尾に stale_note_v94 を足す
        V94.update_render_log(r)
        import layout_v95 as V95  # v9.5 が末尾に stale_note_v95 を足す
        V95.update_render_log(r)
        assert r.read_bytes() == (ROOT / "dist" / "render" / "render_log.json").read_bytes()
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v86"] == S.STALE_V86 and d["stale_since"] == "v7.0"
    d = {k: v for k, v in d.items() if not re.fullmatch(r"stale_note_v(8[7-9]|9\d)", k)}
    assert list(d)[-1] == "stale_note_v86"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k != "stale_note_v86"} == o
    assert list(d)[:-1] == list(o)


def test_t14_deterministic(D):
    names = ["surplus_v86.md"] + [f"surplus/v86_{n}.csv" for n in S.CSV_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            S.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb == (ROOT / "docs" / n).read_bytes() and b"\r" not in ba, n
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        rl = "dist/render/render_log.json"  # v8.7 の stale_note_v87 が末尾にあるため、キーの順は問わず内容で比べる
        assert (Path(a) / rl).read_bytes() == (Path(b) / rl).read_bytes()
        assert json.loads((Path(a) / rl).read_text(encoding="utf-8")) == json.loads((ROOT / rl).read_text(encoding="utf-8"))
        for n in ("paths", "cases"):
            assert (Path(a) / "docs" / f"surplus_v86_{n}.png").stat().st_size > 10000


def test_t15_finance_unchanged_state_restored(D):
    fh = S.finance_hash()
    assert fh[0] == S.FINANCE_SHA and fh[2] == 26
    st = D["cv_state0"]
    assert set(S.CV._T) == set(st) and all(S.CV._T[k] is v for k, v in st.items())
    assert S.LO.UTILITY == 11.8 and S.LO.totals("中", "中", "S0")["W0"] == pytest.approx(63371)
    assert _ck(D)["K14"]["ok"] and _ck(D)["K15"]["ok"] and _ck(D)["K16"]["ok"]
    assert all(c["ok"] for c in D["checks"])
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", HEAD, "--", "rc-building/finance"]).decode().split()
    assert not ch
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", HEAD, "--", "rc-building/src"]).decode().split()
    assert not [c for c in ch if "surplus_v86" not in c]
