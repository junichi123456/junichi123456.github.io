"""v8.7 実データ（ヒストリカル・ブロックブートストラップ）でモンテカルロを作り直した比較（hist_mc_v87）の試験。ネットワークは使わない。

    python3 -m pytest tests/test_v87.py -q
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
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
sys.path.insert(0, str(ROOT / "finance"))

_spec = importlib.util.spec_from_file_location("hist_mc_v87_mod", ROOT / "study" / "hist_mc_v87.py")
H = importlib.util.module_from_spec(_spec)
sys.modules["hist_mc_v87_mod"] = H
_spec.loader.exec_module(H)

HEAD = H.HEAD0
FUTURE_SRC = re.compile(r"_v(8[8-9]|9\d)\.py$")
FUTURE_KEY = re.compile(r"_v(8[8-9]|9\d)$")


@pytest.fixture(scope="module")
def D():
    return H.collect()


def _spec_yaml():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def _ck(D):
    return {c["no"]: c for c in D["checks"]}


def test_t01_params(D):
    p = _spec_yaml()["hist_mc_v87"]
    assert isinstance(p, dict) and p["version"] == "v8.7"
    assert p == H.DEFAULTS and H.params() == H.DEFAULTS
    assert _ck(D)["K01"]["ok"]


def test_t02_existing_src_finance_untouched():
    names = subprocess.check_output(["git", "-C", str(ROOT.parent), "ls-tree", "-r", "--name-only", HEAD, "rc-building/src", "rc-building/finance"]).decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n and "__pycache__" not in n]
    assert len([n for n in old if n.startswith("src/") and n.endswith(".py")]) > 50 and len([n for n in old if n.startswith("finance/")]) >= 26
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    extra = now - {n for n in old if n.startswith("src/")}
    assert all(FUTURE_SRC.search(x) for x in extra), extra
    fh = H.finance_hash()
    assert fh[0] == H.FINANCE_SHA and fh[2] == 26
    assert _ck(H.collect())["K07"]["ok"]


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    tail = new[len(old):]
    keys = re.findall(r"^([A-Za-z0-9_]+):", tail, flags=re.M)
    assert "hist_mc_v87" in keys
    assert all(k == "hist_mc_v87" or FUTURE_KEY.search(k) for k in keys), keys
    old_d = yaml.safe_load(old)
    new_d = _spec_yaml()
    assert {k: v for k, v in new_d.items() if k in old_d} == old_d


def test_t04_data():
    n = H.verify_data()
    assert n >= 14
    d = ROOT / "data" / "hist_v87"
    for ln in (d / "SHA256SUMS").read_text(encoding="utf-8").strip().split("\n"):
        h, rel = ln.split("  ", 1)
        assert hashlib.sha256((d / rel).read_bytes()).hexdigest() == h
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    for rel, v in meta["files"].items():
        assert hashlib.sha256((d / rel).read_bytes()).hexdigest() == v["sha256"], rel
    assert sorted(k for k in meta["files"] if k.startswith("raw/")) == ["raw/fred_CPIAUCNS.csv", "raw/fred_EXJPUS.csv", "raw/oecd_JPN_CPI.csv", "raw/spx_data.csv", "raw/spx_datapackage.json"]
    lic = " ".join(v.get("license", "") for v in meta["files"].values())
    for w in ("PDDL", "Public domain", "CC BY 4.0"):
        assert w in lic
    for q in d.rglob("*"):
        if q.is_file():
            assert q.suffix.lower() not in (".zip", ".xlsx", ".xls") and not q.name.lower().startswith("msci"), q
    assert list(meta)[:3] == ["version", "note", "files"] and "not_stored" in meta and meta["window"]["monthly_last"] == "2026-09"
    assert set(meta["not_stored"]) >= {"D-FF", "D-MSCI", "D-DAM"}


def test_t05_pure_functions(D):
    # 月次の TR: 価格一定・配当（年率）12 なら 1 か月 1/P の配当 → TR_i ＝ (1＋1/P)^i
    rows = [(f"1871-{i + 1:02d}", 100.0, 12.0, 10.0, 0.05) for i in range(12)]
    m = H.monthly_index(rows)
    assert np.allclose(m["tr"], 1.01 ** np.arange(12), atol=1e-12)
    # パー債: y0 ＝ y1 なら名目リターン ＝ y0
    for y in (0.01, 0.05, 0.1):
        assert abs(H.bond_ret(y, y) - y) < 1e-12
    assert H.bond_ret(0.05, 0.04) > 0.05 > H.bond_ret(0.05, 0.06)
    # 停滞の手計算
    b, mdd = H.stagnation(np.array([[-0.1, 0.05, 0.05, 0.2]]))
    assert b[0] == 3 and abs(mdd[0] - 0.1) < 1e-12
    b, mdd = H.stagnation(np.array([[-0.1, 0.05]]))
    assert b[0] == 2 and abs(mdd[0] - 0.1) < 1e-12
    b, _ = H.stagnation(np.array([[0.1, 0.1, 0.1]]))
    assert b[0] == 0
    # 月次の underwater
    u = H.underwater(np.array([1, 0.9, 0.95, 1.0, 0.8, 0.9]))
    assert (u["longest"], u["start"], u["end"], u["open"]) == (3, 0, 3, 2) and abs(u["mdd"] - 0.2) < 1e-12
    # 年次系列・見出しの事実（K03・K04）
    assert _ck(D)["K03"]["ok"] and _ck(D)["K04"]["ok"]
    A = H.read_annual_csv(ROOT / "data" / "hist_v87" / "annual_us.csv")
    assert len(A["year"]) == 155 and A["year"][0] == 1871 and A["year"][-1] == 2025
    assert H.ym_add("1999-12", 1) == "2000-01" and H.ym_add("2000-01", -1) == "1999-12"


def test_t06_injection_and_reproduction(D):
    assert _ck(D)["K05"]["ok"] and _ck(D)["K06"]["ok"]
    R = D["res"]
    assert abs(R["M0-4"]["ruin"][("X01", "R3-B100")]["raw50"] - 2.234) <= 0.001
    assert abs(R["M0-4"]["ruin"][("X00", "G1-1.5")]["raw50"] - 5.162) <= 0.001


def test_t07_windows_bootstrap_adjust(D):
    for k in ("K08", "K09", "K10"):
        assert _ck(D)[k]["ok"], k
    z1 = H.z_boot(10, 50)
    z2 = H.z_boot(10, 50)
    assert np.array_equal(z1, z2) and z1.shape == (50, 50, 3)
    _, _, X = H.hist_data()
    # B10 の 1 ブロック（10 年）は元の系列の連続 10 年（循環）
    idx = H.boot_idx(10, 50)
    for r in range(5):
        for b in range(5):
            s = idx[r, b * 10]
            assert np.array_equal(z1[r, b * 10:(b + 1) * 10], X[(s + np.arange(10)) % 155])
    za = H.z_adj(z1, 0.04)
    assert np.allclose(za[:, :, 0] - z1[:, :, 0], 0.04 - X[:, 0].mean()) and np.array_equal(za[:, :, 1:], z1[:, :, 1:])


def test_t08_expected_values(D):
    assert _ck(D)["K11"]["ok"] and _ck(D)["K12"]["ok"]


def test_t09_judge(D):
    J = H.judge
    # J1: 0.10 pt・比 0.80・1.25 ちょうどは同程度、わずかに超えると楽観／悲観
    assert J(0.10, 0.0, "J1") == "同程度" and J(0.1001, 0.0, "J1") == "悲観" and J(0.0, 0.1001, "J1") == "楽観"
    assert J(0.8, 1.0, "J1") == "同程度" and J(0.7999, 1.0, "J1") == "楽観" and J(1.25, 1.0, "J1") == "同程度" and J(1.2501, 1.0, "J1") == "悲観"
    assert J(2.234, 0.003, "J1") == "悲観" and J(2.234, 3.453, "J1") == "楽観"
    # J2: 10 pt、J3: 2 年、J4: 0.05
    assert J(50, 40, "J2") == "同程度" and J(50.01, 40, "J2") == "悲観" and J(29.99, 40, "J2") == "楽観"
    assert J(10, 8, "J3") == "同程度" and J(10.01, 8, "J3") == "悲観" and J(5.99, 8, "J3") == "楽観"
    assert J(0.80, 0.75, "J4") == "同程度" and J(0.8001, 0.75, "J4") == "悲観" and J(0.6999, 0.75, "J4") == "楽観"
    # J5: 現行 > 参照 → 楽観
    assert J(80, 100, "J5") == "同程度" and J(79.99, 100, "J5") == "悲観" and J(125, 100, "J5") == "同程度" and J(125.01, 100, "J5") == "楽観"
    rows = H.judge_rows(D)
    with open(ROOT / "study" / "hist_mc_v87" / "v87_judge.csv", encoding="utf-8", newline="") as fh:
        got = list(csv.DictReader(fh))
    assert len(got) == len(rows) > 50
    for g, r in zip(got, rows):
        assert g["指標"] == r[0] and g["判定"] == r[7] == H.judge(r[2], r[4], r[0][:2], D["p"])
    assert _ck(D)["K13"]["ok"]


def test_t10_surplus_tables(D):
    assert _ck(D)["K14"]["ok"] and _ck(D)["K15"]["ok"]
    for name, n in (("ruin", 128), ("surplus", 512), ("stagnation", 16), ("data", 155), ("checks", 18)):
        with open(ROOT / "study" / "hist_mc_v87" / f"v87_{name}.csv", encoding="utf-8", newline="") as fh:
            assert len(list(csv.reader(fh))) - 1 == n, name


def test_t11_docs(D):
    d = ROOT / "study" / "hist_mc_v87"
    for n in H.CSV_NAMES:
        assert (d / f"v87_{n}.csv").stat().st_size > 100
    for n in H.PNG_NAMES:
        assert (d / f"v87_{n}.png").stat().st_size > 10000
    md = (d / "hist_mc_v87.md").read_text(encoding="utf-8")
    for w in ("実データ", "ヒストリカル", "ブロックブートストラップ", "S&P500", "世界株は米国で代理", "オルカン", "停滞", "高値未更新", "最大ドローダウン", "50 年破綻率", "生の値", "割引後", "B65", "B100", "R3", "G1", "E1",
              "取り崩し率 1.5%", "3%", "楽観", "悲観", "同程度", "為替", "打ち切り", "PDDL", "SHA256", "finance は変更していない", "stale_note_v87", "所在不定", "実質"):
        assert w in md, w
    for i in range(1, 15):
        assert f"\n## {i}. " in md, i
    assert "\n## 15. " not in md and "\r" not in md
    s1 = md.index("\n## 1. ")
    s2 = md.index("\n## 2. ")
    assert "世界株は米国で代理" in md[s1:s2]
    lines = md.split("\n")
    for i, ln in enumerate(lines[:-1]):
        if ln.startswith("|") and "割引後" in ln and lines[i + 1].startswith("|---"):
            assert "生" in ln, ln
    for ln in lines:
        assert not re.search(r"(東京|大阪|京都|横浜|名古屋)", ln)
    assert md == H.build_md(D)


def test_t12_brief(D):
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    new = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", old)]
    N = max(heads) + 1
    title = H.BRIEF_TITLE
    assert new.count(f"\n## {N}. {title}") == 1 and new.startswith(old.rstrip("\n"))
    assert len(re.findall(r"\n## \d+\. " + re.escape(title), new)) == 1
    assert H.brief_n(old) == N
    for k in range(1, 7):
        assert f"### {N}.{k} " in new
    j = new.find(f"\n## {N + 1}. ")
    real = new if j < 0 else new[:j].rstrip("\n") + "\n"
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(old.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        H.update_brief(f, D)
        a = f.read_bytes()
        H.update_brief(f, D)
        assert f.read_bytes() == a and a == real.encode("utf-8")
        g = Path(t) / "b2.md"
        g.write_text(old.rstrip("\n") + f"\n\n## {N}. {title}\n\nOLD\n\n## {N + 1}. 次\n\n続き\n", encoding="utf-8", newline="\n")
        H.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count(f"\n## {N}. ") == 1 and "OLD" not in t2 and t2.endswith(f"## {N + 1}. 次\n\n続き\n")


def test_t13_readme_render_log(D, monkeypatch):
    import best_plan_v84 as B84
    import pv_carport_v81 as P
    import pv_plan_v82 as Q
    import pv_walkway_v80 as W
    import surplus_v86 as S86
    import swr_discount_v85 as S85
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.7**", "- `study/hist_mc_v87/hist_mc_v87.md`", "python3 study/hist_mc_v87.py --write", "python3 -m pytest tests/test_v87.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.6**") < rd.index("**v8.7**")
    paras = {mod: next(ln for ln in rd.split("\n") if ln.startswith(tag)) for mod, tag in ((W, "**v8.0**"), (P, "**v8.1**"), (Q, "**v8.2**"), (B84, "**v8.4**"), (S85, "**v8.5**"), (S86, "**v8.6**"))}
    for mod, para in paras.items():       # 重い collect を避け、各版の README の段落をそのまま使って配置の規則だけを確かめる
        monkeypatch.setattr(mod, "readme_text", (lambda para_: (lambda D_: para_))(para))
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        for mod in (W, P, Q, B84, S85, S86):
            mod.update_readme(f, None)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        H.update_readme(f, D)
        H.update_readme(f, D)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / "dist" / "render" / "render_log.json", r)
        for mod in (W, P, Q, B84, S85, S86):
            mod.update_render_log(r)
        H.update_render_log(r)
        sys.path.insert(0, str(ROOT / "study"))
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
    assert d["stale_note_v87"] == H.STALE_V87 and d["stale_since"] == "v7.0"
    d = {k: v for k, v in d.items() if not re.fullmatch(r"stale_note_v(8[8-9]|9\d)", k)}
    assert list(d)[-1] == "stale_note_v87"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k != "stale_note_v87"} == o
    assert list(d)[:-1] == list(o)


def test_t14_deterministic(D):
    names = ["hist_mc_v87.md"] + [f"v87_{n}.csv" for n in H.CSV_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            H.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "study" / "hist_mc_v87" / n).read_bytes(), (Path(b) / "study" / "hist_mc_v87" / n).read_bytes()
            assert ba == bb == (ROOT / "study" / "hist_mc_v87" / n).read_bytes() and b"\r" not in ba, n
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        rl = "dist/render/render_log.json"  # v8.8 の stale_note_v88 が末尾にあるため、キーの順は問わず内容で比べる
        assert (Path(a) / rl).read_bytes() == (Path(b) / rl).read_bytes()
        assert json.loads((Path(a) / rl).read_text(encoding="utf-8")) == json.loads((ROOT / rl).read_text(encoding="utf-8"))
        for n in H.PNG_NAMES:
            assert (Path(a) / "study" / "hist_mc_v87" / f"v87_{n}.png").stat().st_size > 10000
        made = sorted(q.relative_to(a).as_posix() for q in Path(a).rglob("*") if q.is_file())
        assert sorted(H.write_targets()) == made


def test_t15_state_restored_existing_unchanged(D):
    st = D["cv_state0"]
    assert set(H.CV._T) == set(st) and all(H.CV._T[k] is v for k, v in st.items())
    assert H.LO.UTILITY == 11.8 and H.LO.totals("中", "中", "S0")["W0"] == pytest.approx(63371)
    for k in ("K07", "K16", "K17", "K18"):
        assert _ck(D)[k]["ok"], k
    assert all(c["ok"] for c in D["checks"])
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", HEAD, "--", "rc-building/finance"]).decode().split()
    assert not ch
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", "--diff-filter=MDRT", HEAD, "--", "rc-building/src"]).decode().split()
    assert not ch
