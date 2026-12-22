"""v8.4 最も経済的な総合プラン（既存の試算の横断・組合せの選択）の試験。

    python3 -m pytest tests/test_v84.py -q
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
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import best_plan_v84 as B  # noqa: E402

HEAD = "f69aa50"


@pytest.fixture(scope="module")
def D():
    return B.collect()


def _spec():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def _ck(D):
    return {c["no"]: c for c in D["checks"]}


def _csv(name):
    with open(ROOT / "docs" / "best_plan" / f"v84_{name}.csv", encoding="utf-8") as f:
        return list(csv.reader(f))


class _Fake:
    """hvac_cost の純粋関数の試験用（人工の入力）。"""

    spec = {"hvac_v75": {"costs": {"desica_each": 110, "years": 30, "replace": {"mc1_year": 15, "mc1_man": 600, "desica_year": 15, "ac_year": 13, "ac_ratio": 0.8}}}}

    def __init__(self, row):
        self.r = row

    def row(self, sid, **kw):
        return (5, self.r)


def test_t01_params():
    p = _spec()["best_plan_v84"]
    assert isinstance(p, dict) and p["version"] == "v8.4"
    assert p == B.DEFAULTS and B.params() == B.DEFAULTS


def test_t02_existing_src_untouched():
    names = subprocess.check_output(["git", "-C", str(ROOT.parent), "ls-tree", "-r", "--name-only", HEAD, "rc-building/src"]).decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n.endswith(".py")]
    assert len(old) > 50
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    extra = now - set(old)
    assert "src/best_plan_v84.py" in extra
    assert all(e == "src/best_plan_v84.py" or re.fullmatch(r"src/[a-z_]+_v8[5-9]\.py", e) or re.fullmatch(r"src/[a-z_]+_v9\d\.py", e) or re.fullmatch(r"src/pv_[a-z]+_v8[0-3]\.py", e) for e in extra), extra


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    a, b = yaml.safe_load(old), _spec()
    for k in [k for k in b if k not in a and (k == "best_plan_v84" or re.search(r"_v(8[5-9]|9\d)$", k))]:
        b.pop(k)
    assert a == b


def test_t04_sources(D):
    assert _ck(D)["K02"]["ok"], _ck(D)["K02"]
    assert _ck(D)["K03"]["ok"], _ck(D)["K03"]
    S = D["S"]
    assert S.row("H", ケース="S2")[0] == 5 and S.row("H", ケース="A0")[0] == 7 and S.row("L", 洗濯ケース="L2a")[0] == 4
    assert S.pv_row("C5b", "B", "PH", 0, 8.5, 15.0)["line"] == 491
    with pytest.raises(KeyError):
        S.row("H", ケース="なし")


def test_t05_hvac_cost(D):
    # 人工の入力: 方式 B。初期 100・年 2.0（電気 1.0＋維持 1.0）・デシカ 1 台・ac_cost 100（0.8 倍＝80 を 13 年ごと）
    row = {"方式": "B", "初期 万円": "100", "電気代 S66'比 円/年": "10000", "維持 万円/年": "1.0", "デシカ台数": "1", "30年 万円": "430"}
    F = _Fake(row)
    k = lambda N, rep=True: B.hvac_cost(F, "X", N, rep)["K"]
    assert B.hvac_cost(F, "X", 30)["ac_cost"] == pytest.approx(100.0)
    assert k(13) == pytest.approx(126.0)          # 13 年目の更新は数えない（更新年 < N）
    assert k(14) == pytest.approx(208.0)          # 13 年の更新を 1 回
    assert k(15) == pytest.approx(210.0)          # 15 年目のデシカは数えない
    assert k(16) == pytest.approx(322.0)          # デシカ 110 を 1 回
    assert k(30) == pytest.approx(430.0)
    assert k(50) == pytest.approx(770.0)          # 周期の繰返し（デシカ 15・30・45・エアコン 13・26・39）
    assert k(50, False) == pytest.approx(470.0)   # 繰り返さない＝30 年と同じ回数
    # 方式 A: MC-1 600 とデシカ 110 を 15 年ごと。残差 0
    rowa = {"方式": "A", "初期 万円": "700", "電気代 S66'比 円/年": "-20000", "維持 万円/年": "5.0", "デシカ台数": "1", "30年 万円": str(700 + 30 * 3.0 + 710)}
    Fa = _Fake(rowa)
    r = B.hvac_cost(Fa, "X", 30)
    assert r["resid"] == pytest.approx(0.0) and r["K"] == pytest.approx(1500.0)
    assert B.hvac_cost(Fa, "X", 46)["K"] == pytest.approx(700 + 46 * 3.0 + 710 * 3)
    # 実データ（K04・K05）
    assert _ck(D)["K04"]["ok"] and _ck(D)["K05"]["ok"]
    S = D["S"]
    assert B.hvac_delta(S, "S2", 30) == pytest.approx(-255.65, abs=0.1) and B.hvac_delta(S, "S2", 20) == pytest.approx(42.2, abs=0.2) and B.hvac_delta(S, "S2", 50) == pytest.approx(320.6, abs=0.2)
    assert B.hvac_delta(S, "A0", 30) == 0


def test_t06_laundry(D):
    assert _ck(D)["K06"]["ok"] and _ck(D)["K07"]["ok"]
    S, P = D["S"], D["P"]
    assert B.gates_laundry(S, P, "LD78B", "M0")[0] is False and "C8" in B.gates_laundry(S, P, "LD78B", "M0")[2]   # C8 450 < 600
    ok, und, _ = B.gates_laundry(S, P, "LD69", "M0")
    assert not ok and und                                                                                       # 判定不能
    assert B.gates_laundry(S, P, "LD79A", "M0")[0] and B.gates_laundry(S, P, "LD79C", "M0")[0]
    assert B.gates_laundry(S, P, "LD69", "M1")[0] and not B.gates_laundry(S, P, "LD79A", "M1")[0]
    assert B.ld_c8_c9(S, "LD78B")[0] == 450 and B.ld_c8_c9(S, "LD79A")[0] == 750 and B.ld_c8_c9(S, "LD79C")[0] == 650
    assert B.ld_checks_ok(S, "LD79A") and B.ld_checks_ok(S, "LD79C")
    assert B.laundry_layout_delta(S, P, "LD69", "S2", 30) == 0
    assert B.laundry_layout_delta(S, P, "LD79A", "S2", 30) == pytest.approx(9.5, abs=0.1)
    assert B.laundry_layout_delta(S, P, "LD79A", "A0", 30) == pytest.approx(-9.8, abs=0.1)


def test_t07_pv(D):
    for k in ("K08", "K09", "K10"):
        assert _ck(D)[k]["ok"], _ck(D)[k]
    S, P, ctx = D["S"], D["P"], D["ctx"]
    for key in (("C0", "B", "P95", 0), ("C5b", "B", "PH", 0), ("C3", "B", "PH", 0), ("C5b", "A", "P95", 0)):
        rw = S.pv_row(*key, 8.5, 15.0)
        v = {var: B.pv_value(S, P, rw, 50, "V1", "after", var, ctx) for var in ("cons", "mid", "opt")}
        assert v["cons"] <= v["mid"] <= v["opt"], (key, v)
        assert B.pv_value(S, P, rw, 30, "V1", "after", "mid", ctx) == pytest.approx(B.pv_value(S, P, rw, 30, "V1", "after", "opt", ctx))
    c0 = S.pv_row("C0", "B", "P95", 0, 8.5, 15.0)
    assert B.pv_value(S, P, c0, 30, "V1", "after", "mid", ctx) == pytest.approx(28.0, abs=0.05)
    assert B.pv_value(S, P, S.pv_row("C0", "A", "P95", 0, 8.5, 15.0), 50, "V1", "after", "mid", ctx) == 0.0


def test_t08_ops_interactions(D):
    assert _ck(D)["K11"]["ok"]
    S, P = D["S"], D["P"]
    assert B.ops_delta(S, "S66", 30) == 0 and B.ops_delta(S, "AL66", 1) == pytest.approx(-4.754)
    assert all(B.i1_width(S, P, x, N) >= 0 for x in P["options"]["hvac"] for N in B.NS)
    assert B.i1_width(S, P, "S2", 30) == 0 and B.i1_width(S, P, "A0", 30) > 0
    assert B.i2_aux(S, "S2") > 0 > B.i2_aux(S, "A0")


def test_t09_no_double_count_and_sum(D):
    assert _ck(D)["K12"]["ok"] and _ck(D)["K13"]["ok"]
    srcs = [s for k, v in B.KWH_SRC.items() for s in v.split("／")]
    assert len(srcs) == len(set(srcs))


def test_t10_exclusions(D):
    assert _ck(D)["K15"]["ok"], _ck(D)["K15"]
    U = D["U"]
    assert {c["H"] for c in U["rows"][("J1", "M0")]} == {"S2"}
    assert {c["H"] for c in U["rows"][("J2", "M0")]} == {"S2", "S3", "A0"}
    m1 = U["rows"][("J2", "M1")]
    assert m1 and {c["H"] for c in m1} == {"A0"} and {c["LD"] for c in m1} == {"LD69"}
    assert U["rows"][("J1", "M1")] == []
    assert not any(c["case"] in ("C4a", "C5a") for lst in U["rows"].values() for c in lst)
    S, P = D["S"], D["P"]
    assert B.gates_hvac(S, P, "S0o", "J2", "M0")[0] is False and B.gates_hvac(S, P, "A0", "J1", "M0")[0] is False and B.gates_hvac(S, P, "A0", "J2", "M0")[0]
    assert B.gates_hvac(S, P, "S2", "J1", "M1")[0] is False


def _row(i, v, pend=0, chg=0, init=0.0, c8=0.0, **kw):
    r = {"id": i, "val": {("V1", 30, "after"): v}, "pend": pend, "chg": chg, "init": init, "c8": c8}
    r.update(kw)
    return r


def test_t11_decide84():
    key = ("V1", 30, "after")
    rows = [_row("a", 10.0), _row("b", 12.0), _row("c", 5.0)]
    assert B.decide84(rows, "V1", 30, "after")["winner"]["id"] == "b"
    # 同点（差 1.0 未満）: 要確認の少ない方 → 変更の少ない方 → 初期の小さい方 → C8 の大きい方
    assert B.decide84([_row("x", 10.0, pend=3), _row("y", 9.5, pend=1)], "V1", 30, "after")["winner"]["id"] == "y"
    assert B.decide84([_row("x", 10.0, pend=1, chg=3), _row("y", 9.5, pend=1, chg=2)], "V1", 30, "after")["winner"]["id"] == "y"
    assert B.decide84([_row("x", 10.0, init=9.0), _row("y", 9.5, init=1.0)], "V1", 30, "after")["winner"]["id"] == "y"
    assert B.decide84([_row("x", 10.0, c8=650), _row("y", 9.5, c8=750)], "V1", 30, "after")["winner"]["id"] == "y"
    # 差が 1.0 以上なら同点にならない
    r = B.decide84([_row("x", 10.0, pend=9), _row("y", 8.9, pend=0)], "V1", 30, "after")
    assert r["winner"]["id"] == "x" and not r["tie"] and r["margin"] == pytest.approx(1.1)
    # 除外した行・値のない行は選ばない
    assert B.decide84([_row("x", 99.0, excluded=True), _row("y", 1.0), _row("z", None)], "V1", 30, "after")["winner"]["id"] == "y"
    assert B.decide84([_row("x", 99.0, excluded=True)], "V1", 30, "after") is None
    assert B.decide84([], "V1", 30, "after") is None
    assert key in rows[0]["val"]


def test_t12_recommendations(D):
    assert _ck(D)["K16"]["ok"] and _ck(D)["K17"]["ok"]
    pl = {p["id"]: p for p in D["plans"]}
    assert list(pl) == ["E1", "E1'", "E2", "R", "F1", "F2", "F3", "F4", "F5", "F6", "F7"]
    e1 = pl["E1"]["c"]
    assert (e1["H"], e1["LM"], e1["LD"], e1["pv"], e1["O"]) == ("S2", "L2a", "LD79A", "C0・B・P95", "S66")
    assert pl["E1'"]["c"]["H"] == "A0" and pl["E2"]["c"]["pv"] == "C5b・B・PH" and pl["F1"]["c"]["pv"] == "C0・A・P95"
    assert pl["R"]["c"]["stop"][0] >= 1 and pl["R"]["c"]["H"] == "S2" and pl["R"]["c"]["mode"] in "CD"
    assert pl["F6"]["c"] is None and "必須条件を満たす空調なし" in pl["F6"]["note"]
    assert pl["F7"]["c"]["LD"] == "LD69" and pl["F5"]["c"]["id"] == pl["E1'"]["c"]["id"]
    assert len(_csv("best")) == 49 and len(_csv("plans")) == 12
    # E2 の V2（PV 成分）の検算: 20 年 95.13・30 年 175.7・50 年（中）約 245
    c = pl["E2"]["c"]
    assert c["comp"][("V2", 20, "after")][3] == pytest.approx(95.13, abs=0.01) and c["comp"][("V2", 30, "after")][3] == pytest.approx(175.7, abs=0.1) and c["comp"][("V2", 50, "after")][3] == pytest.approx(244.8, abs=0.5)
    # 主の判定セルの勝者は E1
    cw = [r for r in _csv("best")[1:] if r[0] == "V1・30年・税引後・J1・M0"][0]
    assert cw[6] == e1["id"]
    assert all(k["ok"] for k in D["checks"]), [k for k in D["checks"] if not k["ok"]]


def test_t13_trace(D):
    head, rows = _csv("trace")[0], _csv("trace")[1:]
    e1 = [r for r in rows if r[0] == "E1"]
    assert {r[1] for r in e1} == {"ΔH", "ΔLM", "ΔLD", "ΔP", "ΔO"}
    assert all(r[4] and r[5] and r[6] and r[7] for r in e1)
    assert B.trace_reread(rows) == []
    for r in e1[:6]:
        with open(ROOT / r[4], encoding="utf-8", newline="") as f:
            rd = csv.reader(f)
            h = next(rd)
            found = None
            prev = rd.line_num
            for x in rd:
                if prev + 1 == int(r[5]):
                    found = dict(zip(h, x))
                prev = rd.line_num
        assert found and found[r[6]] == r[7]
    assert {r[0] for r in rows} == {"E1", "E1'", "E2", "F1"}


def test_t14_sensitivity(D):
    assert _ck(D)["K18"]["ok"]
    rows = _csv("sensitivity")[1:]
    assert {r[0] for r in rows} == {f"X{i}" for i in range(1, 10)}
    assert all(r[3] and r[12] for r in rows)
    # 逆転しない行・する行がそろっている（主の判定セルの勝者を再計算して表と一致）
    S, P = D["S"], D["P"]
    ctx = dict(B.ctx_default(P))
    ctx.update({"variant": "cons"})
    pk = B.picks(P, B.build_universe(S, P, ctx))
    x7 = [r for r in rows if r[0] == "X7" and "保守" in r[2]][0]
    assert x7[3] == B.short(pk["E1"]["winner"])


def test_t15_docs(D):
    for n in B.CSV_NAMES:
        assert (ROOT / "docs" / "best_plan" / f"v84_{n}.csv").exists(), n
    for n in ("breakdown", "horizon", "resilience"):
        assert (ROOT / "docs" / f"best_plan_v84_{n}.png").stat().st_size > 10000
    md = (ROOT / "docs" / "best_plan_v84.md").read_text(encoding="utf-8")
    for s in ("最も経済的", "世帯の現金", "増分", "税引後", "20 年", "30 年", "50 年", "必須条件", "H1", "H8", "建蔽率", "60%", "小規模事業用電気工作物", "要確認", "フォールバック", "レジリエンス", "出典",
              "finance は変更していない", "間取り", "v8.3 は欠番", "±30%", "メーカー見積なし", "所在不定", "stale_note_v84", "E1", "E2", "C0", "C5b", "S2", "A0", "L2a", "S66"):
        assert s in md, s
    for i in range(1, 15):
        assert md.count(f"\n## {i}. ") == 1, i
    assert md == B.build_md(D)
    # ブリーフ
    src = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    assert src.count("\n## 89. ") == 1
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", src)]
    assert heads[-1] >= 89 and heads.count(89) == 1
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    assert [int(h) for h in re.findall(r"\n## (\d+)\. ", old)][-1] == 88
    i = src.index("\n## 89. ")
    assert src[:i].rstrip("\n") == old.rstrip("\n")
    for s in ("### 89.1 ", "### 89.2 ", "### 89.3 ", "### 89.4 ", "### 89.5 ", "### 89.6 "):
        assert s in src[i:], s
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(old.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        B.update_brief(f, D)
        a = f.read_bytes()
        B.update_brief(f, D)
        assert f.read_bytes() == a
        g = Path(t) / "b2.md"
        g.write_text(old.rstrip("\n") + "\n\n## 89. OLD89\n\n本文\n\n## 90. 次\n\n続き\n", encoding="utf-8", newline="\n")
        B.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count("\n## 89. ") == 1 and "OLD89" not in t2 and t2.endswith("## 90. 次\n\n続き\n")
        h = Path(t) / "b3.md"
        h.write_text(old.rstrip("\n") + "\n\n## 89. OLD89\n\n本文\n", encoding="utf-8", newline="\n")
        B.update_brief(h, D)
        assert h.read_bytes() == a
        k = Path(t) / "b4.md"
        k.write_text(old.rstrip("\n").replace("\n## 88. ", "\n## 87. ", 1) + "\n", encoding="utf-8", newline="\n")
        with pytest.raises(RuntimeError):
            B.update_brief(k, D)
    # README
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.4**", "- `docs/best_plan_v84.md`", "python3 src/best_plan_v84.py --write", "python3 -m pytest tests/test_v84.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.2**") < rd.index("**v8.4**")
    assert rd.index("- `docs/pv_plan_v82.md`") < rd.index("- `docs/best_plan_v84.md`") and rd.index("python3 -m pytest tests/test_v82.py") < rd.index("python3 src/best_plan_v84.py")
    import pv_carport_v81 as PC
    import pv_walkway_v80 as PW
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        PW.update_readme(f, PW.collect())
        PC.update_readme(f, PC.collect())
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        B.update_readme(f, D)
        B.update_readme(f, D)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        b = Path(t) / "b.md"
        shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", b)
        PW.update_brief(b, PW.collect())
        PC.update_brief(b, PC.collect())
        assert b.read_bytes() == (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_bytes()
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / "dist" / "render" / "render_log.json", r)
        PW.update_render_log(r)
        PC.update_render_log(r)
        assert r.read_bytes() == (ROOT / "dist" / "render" / "render_log.json").read_bytes()
    assert "- `docs/pv_plan_v82.md`" in rd and "**v8.2**" in rd


def test_t16_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v84"] == B.STALE_V84 and d["stale_since"] == "v7.0"
    d = {k: v for k, v in d.items() if k not in ("stale_note_v85", "stale_note_v86", "stale_note_v87", "stale_note_v88", "stale_note_v89", "stale_note_v90", "stale_note_v91", "stale_note_v92", "stale_note_v93", "stale_note_v94", "stale_note_v95")}  # v8.5・v8.6・v8.7・v8.8・v8.9 が末尾に足す
    keys = list(d)
    assert keys[-1] == "stale_note_v84"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k not in ("stale_note_v82", "stale_note_v84")} == {k: v for k, v in o.items() if k != "stale_note_v82"}
    assert list(d)[:-2] == [k for k in o if k != "stale_note_v82"] and d["stale_note_v82"] == o["stale_note_v82"]


def test_t17_deterministic(D):
    names = ["best_plan_v84.md"] + [f"best_plan/v84_{n}.csv" for n in B.CSV_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            B.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb == (ROOT / "docs" / n).read_bytes() and b"\r" not in ba, n
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        rl = "dist/render/render_log.json"  # v8.5 の stale_note_v85 が末尾にあるため、キーの順は問わず内容で比べる
        assert (Path(a) / rl).read_bytes() == (Path(b) / rl).read_bytes()
        assert json.loads((Path(a) / rl).read_text(encoding="utf-8")) == json.loads((ROOT / rl).read_text(encoding="utf-8"))
        for n in ("breakdown", "horizon", "resilience"):
            assert (Path(a) / "docs" / f"best_plan_v84_{n}.png").stat().st_size > 10000


def test_t18_existing_unchanged_and_time(D):
    assert _ck(D)["K20"]["ok"], _ck(D)["K20"]
    fh = B.finance_hash()
    assert fh[0] == B.FINANCE_SHA and fh[2] == 26
    assert D["S"].spec["hvac_v75"]["costs"]["desica_each"] == 110
    keep = dict(B._C)
    B._C.clear()
    t0 = time.perf_counter()
    D2 = B.collect()
    dt = time.perf_counter() - t0
    assert dt < 60, dt
    assert [c["value"] for c in D2["checks"]] == [c["value"] for c in D["checks"]]
    B._C.clear()
    B._C.update(keep)
