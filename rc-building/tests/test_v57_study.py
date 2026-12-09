"""v5.7 スタディ（study/v57.py・study/v57/）の受け入れ検査。全探索は呼ばない（保存済みの出力を読む）。"""
import hashlib
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study" / "v57"))
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402
import families57 as FX  # noqa: E402
import select57 as S  # noqa: E402

# study/v57/ はパッケージなので、入口 study/v57.py は importlib で読む
_spec = importlib.util.spec_from_file_location("study_v57_entry", ROOT / "study" / "v57.py")
V57 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V57)

# spec_v57study §5.2: id -> (X, Y, 延床, 建築面積, 外皮, UA, 偏心率 1FX/1FY/2FX/2FY, 余剰 1F, 2F, X S0/A-W/A-S, 敷地 S0)
EXPECT = {
    "Q1": (14300, 12300, 351.78, 190.25, 729.7, 0.2507, (.065, .008, .023, .044), (0, 25.99), (33769, 30230, 30572), 503.38),
    "Q2": (14100, 12550, 353.91, 191.31, 732.5, 0.2505, (.064, .008, .026, .043), (0, 26.39), (33867, 30395, 30676), 502.67),
    "Q3": (14500, 12300, 356.70, 192.71, 737.4, 0.2502, (.076, .020, .011, .026), (7.29, 24.74), (34110, 30535, 30901), 508.74),
    "Q4": (14600, 12850, 375.22, 201.97, 765.0, 0.2471, (.061, .020, .022, .020), (8.82, 30.82), (35269, 31734, 32043), 521.92),
    "QA": (14400, 12300, 347.40, 188.06, 739.3, 0.2508, (.089, .017, .015, .033), (5.83, 26.64), (33602, 30047, 30403), 506.06),
    "QB": (14800, 11650, 344.84, 186.78, 720.7, 0.2514, (.065, .002, .019, .050), (0, 24.88), (33434, 29728, 30220), 504.24),
}
MAIN = ["Q1", "Q2", "Q3", "Q4"]
ALL = MAIN + ["QA", "QB"]


@pytest.fixture(scope="module")
def rows():
    return V57.run_all()


def test_v56_calibration():
    p0 = G.gen_v56()
    _, m = G.check(p0)
    c = G.cost(p0)
    assert abs(m["floor"] - 384.93) <= 0.01 and abs(m["foot"] - 206.82) <= 0.01
    assert abs(m["env"]["area"] - 779.0) <= 0.1 and abs(m["env"]["UA_tb"] - 0.2474) <= 0.0001
    assert abs(m["surplus"]["1F"][0] - 13.23) <= 0.01 and abs(m["surplus"]["2F"][0] - 35.42) <= 0.01
    assert abs(c["S0"]["X"] - 35792) <= 1 and abs(c["A-W"]["X"] - 32441) <= 1 and abs(c["A-S"]["X"] - 32579) <= 1


def test_patterns_valid(rows):
    for i in MAIN + ["QA"]:
        r = rows[i]
        assert not r["p"].rej, i
        R, _ = G.check(r["p"])
        assert R == [], (i, R)
    # QB は軸 ±15%・延床の下限なし
    keep = M.LIM["axis"]
    M.LIM["axis"] = 0.15
    try:
        R, _ = G.check(rows["QB"]["p"], floor_lim=False)
    finally:
        M.LIM["axis"] = keep
    assert R == []
    assert M.LIM["axis"] == keep


def test_pattern_values(rows):
    for i, (X, Y, fl, ft, env, ua, ecc, sur, xs, site) in EXPECT.items():
        x = rows[i]["s"]
        assert x["bbox"] == (X, Y), i
        assert abs(x["floor"] - fl) <= 0.01 and abs(x["foot"] - ft) <= 0.01, i
        assert abs(x["env"] - env) <= 0.1 and abs(x["ua"] - ua) <= 0.0001, i
        assert all(abs(a - b) <= 0.001 for a, b in zip(x["ecc"], ecc)), (i, x["ecc"])
        assert abs(x["sur"]["1F"][0] - sur[0]) <= 0.01 and abs(x["sur"]["2F"][0] - sur[1]) <= 0.01, i
        c = x["cost"]
        assert all(abs(c[k]["X"] - v) <= 1 for k, v in zip(("S0", "A-W", "A-S"), xs)), (i, c)
        assert abs(c["S0"]["site"] - site) <= 0.01, i


def test_rectangle(rows):
    for i in MAIN + ["QB"]:
        p, x = rows[i]["p"], rows[i]["s"]
        want = [(0, 0, x["bbox"][0], x["bbox"][1])]
        assert [tuple(q) for q in p.outline["1F"]] == want, i
        assert [tuple(q) for q in p.outline["2F"]] == want, i
    p = rows["QA"]["p"]
    bx, by = rows["QA"]["s"]["bbox"]
    area = p.poly("1F").area
    assert len(p.outline["1F"]) > 1 or abs(area - bx * by) > 1
    assert (bx * by - area) / (bx * by) <= 0.10


def test_change_limits(rows):
    for i in MAIN + ["QA"]:
        x = rows[i]["s"]
        assert abs(x["bbox"][0] / 14100 - 1) <= 0.10 + 1e-9 and abs(x["bbox"][1] / 13650 - 1) <= 0.10 + 1e-9, i
        assert 346.44 - 1e-9 <= x["floor"] <= 423.42 + 1e-9, i
    assert rows["QB"]["s"]["bbox"][1] / 13650 - 1 < -0.10        # 参考枠（±10% 超）


def _rooms(p, floor, name):
    return [r for r in p.rooms if r["floor"] == floor and r["name"] == name]


def test_requirements(rows):
    for i in MAIN:
        p, m, x = rows[i]["p"], rows[i]["m"], rows[i]["s"]
        assert not any("蓄電" in r["name"] for r in p.rooms), i
        ar = lambda f, n: p.area(_rooms(p, f, n)[0])  # noqa: E731
        assert 6.3 <= ar("1F", "玄関ホール") <= 7.0, i
        for n in ("浴室", "洗面・脱衣", "ランドリー"):
            assert len(_rooms(p, "1F", n)) == 1, (i, n)
            assert not _rooms(p, "2F", n), (i, n)
        assert abs(ar("1F", "ジム") - 32.40) <= 0.162, i
        assert len([r for r in p.rooms if r["floor"] == "1F" and r["role"] == "bed"]) == 2, i
        beds2 = [r for r in p.rooms if r["floor"] == "2F" and r["role"] == "bed"]
        assert len(beds2) == 4 and all(9.06 - 0.005 <= p.area(r) <= 10.48 for r in beds2), i
        assert len(_rooms(p, "2F", "図書室")) == 1 and len(_rooms(p, "2F", "シアター")) == 1, i
        assert len([r for r in p.rooms if r["floor"] == "2F" and r["role"] == "ante"]) == 1, i
        assert 10.0 <= ar("2F", "機械室") <= 11.0, i
        for f in ("1F", "2F"):
            t = [r for r in p.rooms if r["floor"] == f and r["role"] == "toilet"]
            assert len(t) == 1 and 3.5 <= p.area(t[0]) <= 3.8, (i, f)
        s1, s2 = _rooms(p, "1F", "階段"), _rooms(p, "2F", "階段")
        assert len(s1) == 1 and len(s2) == 1 and s1[0]["rects"] == s2[0]["rects"], i
        q = s1[0]["rects"][0]
        assert min(q[2] - q[0], q[3] - q[1]) == 2500, i
        assert max(x["ecc"]) <= 0.13 and min(x["wall"]) >= 12 and x["ua"] < 0.26, i
        assert 35.87 - 0.005 <= x["ldk"] <= 36.68 and x["oused"] <= 2.655 + 1e-9, i
        assert m["gym_hops"] in (0, 1), i


def test_global_state(rows):
    # 生成・判定の後も、蓄電室ありで動く test_v53_study を壊さない
    assert F.BATTERY is True
    assert "battery" in M.REQ
    with G.nobattery():
        assert F.BATTERY is False
    assert F.BATTERY is True
    assert FX.FAMILIES["R1"] is not None


def test_search_outputs():
    d = ROOT / "study" / "v57"
    assert "総当たり 159315" in (d / "search57_R1_R2_R3_out.txt").read_text(encoding="utf-8")
    assert "成立 2793" in (d / "search57_R1_R2_R3_out.txt").read_text(encoding="utf-8")
    assert "成立 4324" in (d / "search57_N4_out.txt").read_text(encoding="utf-8")
    assert "344.84" in (d / "search57_relax_R1_R2_R3_out.txt").read_text(encoding="utf-8")
    lines = (d / "search57_R1_R2_R3_rows.csv").read_text(encoding="utf-8").splitlines()
    head, first = lines[0].split(","), lines[1].split(",")
    rec = dict(zip(head, first))
    assert int(rec["X0"]) == 33768 and abs(float(rec["floor"]) - 351.78) < 1e-9


def test_md_and_pngs_idempotent():
    def sig():
        fs = [ROOT / "docs/study/v57_patterns.md"] + sorted((ROOT / "docs/study").glob("v57_Q?_?F.png"))
        return [hashlib.sha256(f.read_bytes()).hexdigest() for f in fs]
    subprocess.run([sys.executable, str(ROOT / "study/v57.py")], check=True, capture_output=True, cwd=ROOT)
    a = sig()
    subprocess.run([sys.executable, str(ROOT / "study/v57.py")], check=True, capture_output=True, cwd=ROOT)
    assert a == sig()
    pngs = sorted((ROOT / "docs/study").glob("v57_Q?_?F.png"))
    assert len(pngs) == 12 and all(p.stat().st_size >= 10_000 for p in pngs)
    md = (ROOT / "docs/study/v57_patterns.md").read_text(encoding="utf-8")
    for key in ("Q1", "Q4", "余剰", "35,792"):
        assert key in md, key


def test_prior_outputs_untouched():
    paths = ["src", "spec.yaml", "finance", "study/v53", "study/v53.py", "study/v54", "study/v54.py",
             "docs/study/v53_patterns.md", "docs/study/v54_nobattery.md", "tests/baseline_*"]
    paths += [f"docs/study/v53_P{i}_{f}.png" for i in range(1, 5) for f in ("1F", "2F")]
    paths += [f"docs/study/v54_P{i}_{f}.png" for i in range(1, 4) for f in ("1F", "2F")]
    r = subprocess.run(["git", "diff", "--stat", "--"] + paths, capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == ""
