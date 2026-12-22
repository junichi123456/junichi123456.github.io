"""v8.5 取り崩し率 3% 未満なら 50 年破綻率を半分に割り引く評価ルール（swr_discount_v85）の試験。

    python3 -m pytest tests/test_v85.py -q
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

import swr_discount_v85 as S  # noqa: E402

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


def _row(D, grid, cfg, mu, mode="中", variant="-"):
    return S._find(D, grid, cfg, mu, mode, variant)


def test_t01_params(D):
    p = _spec()["swr_discount_v85"]
    assert isinstance(p, dict) and p["version"] == "v8.5"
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
    assert "src/swr_discount_v85.py" in extra
    assert all(e == "src/swr_discount_v85.py" or re.fullmatch(r"src/[a-z0-9_]+_v(8[6-9]|9\d)\.py", e) for e in extra), extra


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    a, b = yaml.safe_load(old), _spec()
    for k in [k for k in b if k not in a and (k == "swr_discount_v85" or re.search(r"_v(8[6-9]|9\d)$", k))]:
        b.pop(k)
    assert a == b


def test_t04_reconstruct_pure():
    q = dict(d0=100.0, kokuho=np.full(5, 10.0), repair=5.0, insurance=5.0, utility=np.ones(5), lumps={2: 10.0}, pension=0.0, pension_start=65, age0=60, w0=1000.0, rule="R3", r3_cash_hold=False, spend_total=None, prop_tax=False)
    ratio = [0.95, 0.75, 0.55, 0.85, 0.92]
    path = np.zeros((3, 6))
    path[0, :5] = np.array(ratio) * 1000
    path[1, :5] = 1000.0
    path[2, :5] = 500.0
    path[2, 3:] = 0.0
    dep = np.array([np.inf, np.inf, 3.0])
    rc = S.reconstruct(q, path, dep, 5)
    assert rc["base0"] == pytest.approx(121.0)
    assert list(rc["level"][0]) == [0, 1, 2, 2, 0]
    D0 = np.array([100.0, 87.9, 75.8, 75.8, 100.0])
    fx = np.array([21.0, 21.0, 31.0, 21.0, 21.0])
    assert rc["W3"][0] == pytest.approx(D0)
    assert rc["W1"][0] == pytest.approx(D0 + fx)
    assert rc["W4"][0] == pytest.approx([121.0, 121.0, 131.0, 121.0, 121.0])
    assert rc["W2"][0] == pytest.approx((D0 + fx) / (1 - S.PM.TAU))
    assert list(rc["level"][1]) == [0] * 5
    assert list(rc["level"][2][:3]) == [2, 2, 2]
    r = S.rate_matrix(rc["W1"], path[:, :5], dep)
    assert r[0, 0] == pytest.approx(121.0 / 950.0)
    assert np.all(r[2, 3:] == S.SENT) and r[2, 2] == pytest.approx(rc["W1"][2, 2] / 500.0)
    with pytest.raises(ValueError):
        S.reconstruct(dict(q, rule="R0"), path, dep, 5)


def _st(**kw):
    s = dict(med_max=2.9, r0=2.0, p90_max=3.5, u4=1.0, u5=0.0, f=0.5)
    s.update(kw)
    return {"W1V1": s, "W2V1": dict(s, med_max=3.0), "W3V1": s, "W4V1": s, "W1V2": s}


def test_t05_condition_discount_flips():
    k0 = S.DEFAULTS["interps"]["K0"]
    k1 = S.DEFAULTS["interps"]["K1"]
    assert S.condition(_st(med_max=3.0), k0)[0] is False and S.condition(_st(med_max=3.0), k1)[0] is True
    ok, v, m = S.condition(_st(med_max=2.95), k0)
    assert ok and v == 2.95 and m == pytest.approx(-0.05)
    k3 = S.DEFAULTS["interps"]["K3"]
    assert S.condition(_st(p90_max=3.5), k3)[0] is False and S.condition(_st(p90_max=2.0), k3)[0] is True
    assert S.condition(_st(med_max=2.9), S.DEFAULTS["interps"]["K7"])[0] is False          # W2 の最大は 3.0（境界は含まない）
    assert S.condition(_st(r0=2.5), S.DEFAULTS["interps"]["K2"])[0] is True
    f, val, _ = S.condition(_st(f=0.4), S.DEFAULTS["interps"]["K6"])
    assert f == 0.4 and val == pytest.approx(40.0)
    assert S.discount85(2.0, True, k0) == pytest.approx(1.0) and S.discount85(2.0, False, k0) == 2.0
    assert S.discount85(2.0, 0.4, S.DEFAULTS["interps"]["K6"]) == pytest.approx(2.0 * 0.8)
    assert S.discount85(2.0, False, S.DEFAULTS["interps"]["K5"], 0.0) == 2.0
    assert S.discount85(2.0, True, S.DEFAULTS["interps"]["K5"], 0.4) == pytest.approx(1.8)
    items = [dict(raw=2.034, disc=1.017, n=100000), dict(raw=5.5, disc=2.75, n=100000), dict(raw=0.5, disc=0.25, n=100000), dict(raw=1.0, disc=1.0, n=100000)]
    fl = S.flips(items, 1.0)
    assert [f["flip"] for f in fl] == [False, False, False, False]
    assert [f["near"] for f in fl] == [True, False, False, True]          # 1.017 は線との差 0.017 ≦ 2×SE_割引後、生の値が線ちょうども近傍
    fl = S.flips(items, 2.0)
    assert [f["flip"] for f in fl] == [True, False, False, False]
    assert S.flips([dict(raw=5.515, disc=2.7575, n=100000)], 5.0)[0]["flip"] is True
    assert abs(S.se_pct(1.0, 100000) - 0.03146) < 1e-4


def test_t06_reproduction(D):
    for k in ("K02", "K03", "K04", "K05"):
        assert _ck(D)[k]["ok"], _ck(D)[k]
    assert len([r for r in D["rows"] if r["grid"] == "MAIN"]) == 72 and len([r for r in D["rows"] if r["grid"] == "V82"]) == 48


def test_t07_default_and_conservative(D):
    for k in ("K06", "K07", "K08"):
        assert _ck(D)[k]["ok"], _ck(D)[k]
    # 保守（K3）: μ3%・国保 中は全構成が条件を満たさない
    for r in D["rows"]:
        if r["grid"] in ("MAIN", "V82") and r["mu"] == 3 and r["mode"] == "中":
            assert S.eval_row(r, "K3", D["p"])["ok"] is False
    assert all(S.eval_row(r, "K0", D["p"])["ok"] for r in D["rows"])


def test_t08_flips_and_screen(D):
    for k in ("K09", "K10", "K11"):
        assert _ck(D)[k]["ok"], _ck(D)[k]


def test_t09_plans_and_v84(D):
    assert _ck(D)["K12"]["ok"], _ck(D)["K12"]
    assert _ck(D)["K13"]["ok"], _ck(D)["K13"]
    # 人工の v84 CSV（初期の列あり）で reeval_v84 が有限の値を返し、CV._T が戻る
    st = dict(S.CV._T)
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "v84_plans.csv"
        f.write_text("ID,名前,V1 20年 税引後,V1 30年 税引後,V1 50年 税引後,初期 万円\nE1,テスト,100.0,-150.0,500.0,50.0\n", encoding="utf-8")
        rows, info = S.reeval_v84(f, D["p"], D["fi"], n=2000)
        assert info["E1"]["status"] == "評価済み" and len(rows) == 12 and all(np.isfinite(r["raw50"]) for r in rows)
        assert info["E1"]["g"][0] == pytest.approx(7.5) and info["E1"]["g"][25] == pytest.approx(-25.0) and info["E1"]["g"][40] == pytest.approx(32.5) and info["E1"]["g"][5] == pytest.approx(7.5)
        # 列が見つからない CSV では例外（reeval_v84 は状態文字列にして続行）
        g = Path(t) / "bad.csv"
        g.write_text("ID,名前,V1 20年\nE1,x,1\n", encoding="utf-8")
        with pytest.raises(KeyError):
            S.read_v84(g)
        rows2, info2 = S.reeval_v84(g, D["p"], D["fi"], n=2000)
        assert rows2 == [] and info2["E1"]["status"].startswith("状態＝列が見つからない")
    assert set(S.CV._T) == set(st) and all(S.CV._T[k] is v for k, v in st.items())


def test_t10_sensitivity(D):
    head, rows = D["tables"]["sensitivity"]
    ks = {r[0] for r in rows}
    assert ks == set(S.KORDER)
    n = len(D["rows"])
    assert all(sum(1 for r in rows if r[0] == k) == n for k in S.KORDER)
    for r in D["rows"]:
        assert S.eval_row(r, "K5", D["p"])["disc"] == pytest.approx(r["raw50"]) and S.eval_row(r, "K12", D["p"])["disc"] == r["raw50"]
        e6 = S.eval_row(r, "K6", D["p"])
        assert r["raw50"] * 0.5 - 1e-12 <= e6["disc"] <= r["raw50"] + 1e-12


def test_t11_docs():
    for n in S.CSV_NAMES:
        assert (ROOT / "docs" / "swr_discount" / f"v85_{n}.csv").exists(), n
    for n in ("rates", "ruin"):
        assert (ROOT / "docs" / f"swr_discount_v85_{n}.png").stat().st_size > 10000
    md = (ROOT / "docs" / "swr_discount_v85.md").read_text(encoding="utf-8")
    for w in ("評価ルール", "統計的な実測ではない", "生の値", "割引後", "3% 未満", "50 年破綻率", "取り崩し率", "時価総額", "中央値", "90% 点", "保守", "反転", "境界近傍", "足切り", "B65", "C0", "C5b", "E1",
              "finance は変更していない", "stale_note_v85", "所在不定"):
        assert w in md, w
    for i in range(1, 15):
        assert md.count(f"\n## {i}. ") == 1, i
    for ln in md.split("\n"):
        if ln.startswith("|") and "割引後" in ln and not set(ln) <= set("|-"):
            if re.match(r"^\|\s*(構成|プラン|解釈|番号|ID|論点)", ln):
                assert "生" in ln, ln
    sch = list(csv.reader(open(ROOT / "docs" / "swr_discount" / "v85_screen.csv", encoding="utf-8")))
    assert len(sch) == 9


def test_t12_brief():
    src = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    title = S.BRIEF_TITLE
    assert len(re.findall(r"\n## \d+\. " + re.escape(title), src)) == 1
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    N = S.brief_n(src)
    assert N == int(re.findall(r"\n## (\d+)\. ", old)[-1]) + 1
    i = src.index(f"\n## {N}. {title}")
    assert src[:i].rstrip("\n") == old.rstrip("\n")
    for s in range(1, 7):
        assert f"### {N}.{s} " in src[i:], s
    D = S.collect()
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(old.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        S.update_brief(f, D)
        a = f.read_bytes()
        S.update_brief(f, D)
        j = src.find(f"\n## {N + 1}. ")  # v8.6 以降の章はこの章の後ろに足される
        real = src if j < 0 else src[:j].rstrip("\n") + "\n"
        assert f.read_bytes() == a and a == real.encode("utf-8")
        g = Path(t) / "b2.md"
        g.write_text(old.rstrip("\n") + f"\n\n## {N}. {title}\n\nOLD\n\n## {N + 1}. 次\n\n続き\n", encoding="utf-8", newline="\n")
        S.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count(f"\n## {N}. ") == 1 and "OLD" not in t2 and t2.endswith(f"## {N + 1}. 次\n\n続き\n")


def test_t13_readme_render_log():
    import best_plan_v84 as B84
    import pv_carport_v81 as P
    import pv_plan_v82 as Q
    import pv_walkway_v80 as W
    D = S.collect()
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.5**", "- `docs/swr_discount_v85.md`", "python3 src/swr_discount_v85.py --write", "python3 -m pytest tests/test_v85.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.4**") < rd.index("**v8.5**")
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        W.update_readme(f, W.collect())
        P.update_readme(f, P.collect())
        Q.update_readme(f, Q.collect())
        B84.update_readme(f, B84.collect())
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
        S.update_render_log(r)
        import surplus_v86 as S86  # v8.6 が末尾に stale_note_v86 を足す
        S86.update_render_log(r)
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
    assert d["stale_note_v85"] == S.STALE_V85 and d["stale_since"] == "v7.0"
    d = {k: v for k, v in d.items() if k not in ("stale_note_v86", "stale_note_v87", "stale_note_v88", "stale_note_v89", "stale_note_v90", "stale_note_v91", "stale_note_v92", "stale_note_v93", "stale_note_v94", "stale_note_v95")}  # v8.6・v8.7・v8.8・v8.9 が末尾に足す
    keys = list(d)
    assert keys[-1] == "stale_note_v85"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k != "stale_note_v85"} == o
    assert list(d)[:-1] == list(o)


def test_t14_deterministic(D):
    names = ["swr_discount_v85.md"] + [f"swr_discount/v85_{n}.csv" for n in S.CSV_NAMES]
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
        rl = "dist/render/render_log.json"  # v8.6 の stale_note_v86 が末尾にあるため、キーの順は問わず内容で比べる
        assert (Path(a) / rl).read_bytes() == (Path(b) / rl).read_bytes()
        assert json.loads((Path(a) / rl).read_text(encoding="utf-8")) == json.loads((ROOT / rl).read_text(encoding="utf-8"))
        for n in ("rates", "ruin"):
            assert (Path(a) / "docs" / f"swr_discount_v85_{n}.png").stat().st_size > 10000


def test_t15_finance_unchanged_state_restored(D):
    fh = S.finance_hash()
    assert fh[0] == S.FINANCE_SHA and fh[2] == 26
    st = D["cv_state0"]
    assert set(S.CV._T) == set(st) and all(S.CV._T[k] is v for k, v in st.items())
    assert S.LO.UTILITY == 11.8 and S.LO.totals("中", "中", "S0")["W0"] == pytest.approx(63371)
    assert _ck(D)["K14"]["ok"] and _ck(D)["K15"]["ok"] and _ck(D)["K16"]["ok"]
    assert all(c["ok"] for c in D["checks"])
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", "HEAD", "--", "rc-building/finance", "rc-building/src"]).decode().split()
    assert not [c for c in ch if "swr_discount_v85" not in c]
