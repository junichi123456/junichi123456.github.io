"""v5.8 スタディ（study/v58.py・study/v58/）の受け入れ検査。全探索は呼ばない（保存済みの出力を読む）。"""
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study" / "v58"))
import model58 as G58  # noqa: E402
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402
import families58 as FX  # noqa: E402
import select58 as S  # noqa: E402

# study/v58/ はパッケージなので、入口 study/v58.py は importlib で読む
_spec = importlib.util.spec_from_file_location("study_v58_entry", ROOT / "study" / "v58.py")
V58 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V58)

# spec_v58study §4.3: id -> (X, Y, 延床, 建築面積, 外皮, UA, 偏心率 1FX/1FY/2FX/2FY, 余剰 1F, 2F, X S0/A-W/A-S, 敷地 S0)
EXPECT = {
    "U1": (14100, 12300, 346.86, 187.79, 722.0, 0.2512, (.070, .008, .018, .004), (8.46, 26.11), (33427, 29927, 30243), 498.03),
    "U2": (14400, 12350, 355.68, 192.20, 735.7, 0.2503, (.069, .013, .019, .034), (17.55, 28.24), (34030, 30479, 30826), 507.01),
    "U3": (14500, 12300, 356.70, 192.71, 737.4, 0.2502, (.076, .020, .011, .026), (19.10, 25.57), (34110, 30535, 30901), 508.74),
    "U4": (14600, 12750, 372.30, 200.51, 760.7, 0.2474, (.064, .020, .020, .019), (19.86, 31.25), (35086, 31542, 31863), 520.01),
    "UA": (13800, 12800, 346.44, 187.58, 737.0, 0.2510, (.096, .005, .024, .008), (14.16, 26.45), (33433, 30049, 30259), 499.13),
    "UB": (14300, 12000, 343.20, 185.96, 716.9, 0.2516, (.071, .011, .021, .007), (8.04, 24.99), (33236, 29664, 30047), 497.75),
}
MAIN = ["U1", "U2", "U3", "U4"]
ALL = MAIN + ["UA", "UB"]
PATH = {"U1": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "U2": {"廊下（中央）", "廊下（北）", "廊下（東）"},
        "U3": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "U4": {"廊下（中央）"},
        "UA": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "UB": {"廊下（中央）", "廊下（北）", "廊下（東）"}}


@pytest.fixture(scope="module")
def rows():
    return V58.run_all()


def test_v56_calibration():
    p0 = G.gen_v56()
    _, m = G.check(p0)
    c = G.cost(p0)
    assert abs(m["floor"] - 384.93) <= 0.01 and abs(m["foot"] - 206.82) <= 0.01
    assert abs(m["env"]["area"] - 779.0) <= 0.1 and abs(m["env"]["UA_tb"] - 0.2474) <= 0.0001
    assert abs(m["surplus"]["1F"][0] - 13.23) <= 0.01 and abs(m["surplus"]["2F"][0] - 35.42) <= 0.01
    assert abs(c["S0"]["X"] - 35792) <= 1 and abs(c["A-W"]["X"] - 32441) <= 1 and abs(c["A-S"]["X"] - 32579) <= 1


def test_patterns_valid(rows):
    for i in MAIN + ["UA"]:
        r = rows[i]
        assert not r["p"].rej, i
        R, _ = G58.check(r["p"])
        assert R == [], (i, R)
    assert rows["UB"]["R"] == []
    keep = dict(M.LIM)
    M.LIM["axis"] = 0.15
    try:
        R, _ = G58.check(rows["UB"]["p"], floor_lim=False)
    finally:
        M.LIM.clear()
        M.LIM.update(keep)
    assert R == []
    assert M.LIM == keep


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
    for i in MAIN + ["UB"]:
        p, x = rows[i]["p"], rows[i]["s"]
        want = [(0, 0, x["bbox"][0], x["bbox"][1])]
        assert [tuple(q) for q in p.outline["1F"]] == want, i
        assert [tuple(q) for q in p.outline["2F"]] == want, i
    p = rows["UA"]["p"]
    bx, by = rows["UA"]["s"]["bbox"]
    area = p.poly("1F").area
    assert len(p.outline["1F"]) > 1 or abs(area - bx * by) > 1
    assert abs((bx * by - area) - 900 * 3800) <= 1          # 欠き込み 900 × 中央列 3,800
    assert (bx * by - area) / (bx * by) <= 0.10


def test_change_limits(rows):
    for i in MAIN + ["UA"]:
        x = rows[i]["s"]
        assert abs(x["bbox"][0] / 14100 - 1) <= 0.10 + 1e-9 and abs(x["bbox"][1] / 13650 - 1) <= 0.10 + 1e-9, i
        assert 346.44 - 1e-9 <= x["floor"] <= 423.42 + 1e-9, i
    ub = rows["UB"]["s"]
    assert ub["bbox"][1] / 13650 - 1 < -0.10 and ub["floor"] < 346.44          # 参考枠（±10% 超）


def _rooms(p, floor, name):
    return [r for r in p.rooms if r["floor"] == floor and r["name"] == name]


def test_requirements(rows):
    for i in MAIN:
        p, m, x = rows[i]["p"], rows[i]["m"], rows[i]["s"]
        assert not any("蓄電" in r["name"] for r in p.rooms), i
        ar = lambda f, n: p.area(_rooms(p, f, n)[0])  # noqa: E731
        assert abs(ar("1F", "玄関ホール") - 6.39) <= 0.01 and 6.3 <= ar("1F", "玄関ホール") <= 7.0, i
        for n in ("浴室", "洗面・脱衣", "ランドリー"):
            assert len(_rooms(p, "1F", n)) == 1, (i, n)
            assert not _rooms(p, "2F", n), (i, n)
        assert abs(ar("1F", "ジム") - 32.40) <= 0.162, i
        # 1F 居室1 の撤去・主寝室 6.0 畳
        beds1 = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "bed"]
        assert [r["name"] for r in beds1] == ["主寝室"], i
        assert 9.558 - 1e-6 <= p.area(beds1[0]) <= 9.882 + 1e-6, i
        assert not _rooms(p, "1F", "居室1"), i
        beds2 = [r for r in p.rooms if r["floor"] == "2F" and r["role"] == "bed"]
        assert len(beds2) == 4 and all(9.06 - 0.005 <= p.area(r) <= 10.48 for r in beds2), i
        assert m["beds"] == 5 and len([r for r in p.rooms if r["role"] == "bed"]) == 5, i
        assert len(_rooms(p, "2F", "図書室")) == 1 and len(_rooms(p, "2F", "シアター")) == 1, i
        assert 13.5 <= ar("2F", "シアター") / V58.TAT <= 14.5, i                 # 14 畳
        assert len([r for r in p.rooms if r["floor"] == "2F" and r["role"] == "ante"]) == 1, i
        assert 10.0 <= ar("2F", "機械室") <= 11.0, i
        for f in ("1F", "2F"):
            t = [r for r in p.rooms if r["floor"] == f and r["role"] == "toilet"]
            assert len(t) == 1 and 3.5 <= p.area(t[0]) <= 3.8, (i, f)
        s1, s2 = _rooms(p, "1F", "階段"), _rooms(p, "2F", "階段")
        assert len(s1) == 1 and len(s2) == 1 and s1[0]["rects"] == s2[0]["rects"], i
        q = s1[0]["rects"][0]
        assert min(q[2] - q[0], q[3] - q[1]) == 2500, i                        # 階段の有効 1,200（壁・手すり込みの矩形 2,500）
        assert max(x["ecc"]) <= 0.13 and min(x["wall"]) >= 12 and x["ua"] < 0.26, i
        assert 35.87 - 0.005 <= x["ldk"] <= 36.68 and x["oused"] <= 2.655 + 1e-9, i
        assert m["gym_hops"] == 0, i                                           # 玄関ホールから直接
        # キッチン通路は 1,100 のまま（K ゾーン 3,850 は 2,400＋1,100×2 の側）
        k = x["kzone"]
        assert k[3] - k[1] == 3850 and k[2] - k[0] >= 4600, i


def test_corridor_widths(rows):
    for i in ALL:
        p, x = rows[i]["p"], rows[i]["s"]
        path = set(x["path1f"])
        assert path == PATH[i], (i, path)
        assert set(G58.path_rooms(p)) == path, i                               # BFS の経路と一致
        assert set(p.path1f) == path, i
        bay = {(f, n, tuple(q)) for f, n, q in getattr(p, "bay", [])}
        n_circ = 0
        for r in p.rooms:
            if r["role"] != "circ":
                continue
            n_circ += 1
            on = r["floor"] == "1F" and r["name"].replace("（2F）", "") in path and r["name"] in path
            for q in r["rects"]:
                wmin = min(q[2] - q[0], q[3] - q[1])
                if on:
                    assert wmin >= 1100, (i, r["name"], q)
                elif (r["floor"], r["name"], tuple(q)) in bay:
                    assert wmin == 1100, (i, r["name"], q)
                else:
                    assert wmin == 1000, (i, r["name"], q, wmin)
            assert p.cw[(r["floor"], r["name"])] == (1100 if on else 1000), (i, r["name"])
        assert n_circ >= 6, i
        # 経路の廊下は 1F のみ・玄関ホール自体は廊下でない
        assert all(not r["name"].startswith("玄関ホール") for r in p.rooms if r["role"] == "circ"), i
    # bay（2F 階段前の溜まり 2,500×1,100）は U1〜U3・UA・UB にある（U4 は無い）
    for i in ("U1", "U2", "U3", "UA", "UB"):
        assert len(getattr(rows[i]["p"], "bay", [])) == 1, i
    assert not getattr(rows["U4"]["p"], "bay", [])
    q = next(iter(rows["U1"]["p"].bay))[2]
    assert (q[2] - q[0], q[3] - q[1]) == (2500, 1100)


def test_walk_and_stairs(rows):
    for i, (w2, w1) in {"U1": (18.6, 10.8), "U2": (18.6, 10.8), "U3": (18.7, 11.0), "U4": (15.4, 4.8)}.items():
        x = rows[i]["s"]
        assert abs(x["walk"] - w2) <= 0.05 and abs(x["walk1"] - w1) <= 0.05, (i, x["walk"], x["walk1"])
    for i, lan in {"U1": 1375, "U2": 1425, "U3": 1225, "U4": 1200}.items():
        assert rows[i]["s"]["landing"] == lan, i


def test_global_state(rows):
    # 生成・判定の後も、蓄電室ありで動く test_v53_study・LIM を壊さない
    assert F.BATTERY is True
    assert "battery" in M.REQ
    assert M.LIM["axis"] == 0.10
    with G.nobattery():
        assert F.BATTERY is False
    assert F.BATTERY is True
    for k in ("T1", "T2", "T3", "T4", "T5", "T6", "N5"):
        assert FX.FAMILIES[k] is not None


def _totals(fname):
    t = (ROOT / "study" / "v58" / fname).read_text(encoding="utf-8")
    m = re.search(r"^合計: 総当たり (\d+) → 組み立て可 (\d+) → 要件適合 (\d+) → 成立 (\d+)", t, re.M)
    return tuple(int(v) for v in m.groups()), t


def test_search_outputs():
    d = ROOT / "study" / "v58"
    main, t = _totals("search58_T1_T2_T3_T4_T5_T6_out.txt")
    assert main == (310479, 11720, 8286, 8285)
    assert _totals("search58_N5_out.txt")[0] == (394212, 6235, 5853, 5659)
    rel, trel = _totals("search58_relax_T1_T2_T3_T4_T5_T6_out.txt")
    assert rel == (381290, 21914, 15478, 15478)
    # 族ごと: T5 の最小延床 346.86（形の下限 345.80）、T1 349.32、T3 372.30
    t5 = re.search(r"^## T5.*?(?=^## )", t, re.M | re.S).group(0)
    assert "成立: 2132" in t5 and "345.80m²" in t5
    assert "349.32m²" in t and "372.30m²" in t
    assert all(x in trel for x in ("343.98m²", "343.20m²", "351.00m²", "348.66m²", "349.50m²"))
    lines = (d / "search58_T1_T2_T3_T4_T5_T6_rows.csv").read_text(encoding="utf-8").splitlines()
    rec = dict(zip(lines[0].split(","), lines[1].split(",")))
    assert rec["fam"] == "T5" and (int(rec["X"]), int(rec["Y"])) == (14100, 12300)
    assert abs(float(rec["floor"]) - 346.86) < 1e-9 and int(rec["X0"]) == 33427
    # 件数と行数の整合（rows.csv は成立の行）
    assert len(lines) - 1 == 8285
    assert len((d / "search58_N5_rows.csv").read_text(encoding="utf-8").splitlines()) - 1 == 5659
    assert len((d / "search58_relax_T1_T2_T3_T4_T5_T6_rows.csv").read_text(encoding="utf-8").splitlines()) - 1 == 15478


def test_patterns_json(rows):
    js = json.loads((ROOT / "study" / "v58" / "patterns58.json").read_text(encoding="utf-8"))
    for i, (X, Y, fl, ft, env, ua, ecc, sur, xs, site) in EXPECT.items():
        x = js[i]
        assert tuple(x["bbox"]) == (X, Y), i
        assert abs(x["floor"] - fl) <= 0.01 and abs(x["foot"] - ft) <= 0.01 and abs(x["env"] - env) <= 0.1, i
        assert all(abs(a - b) <= 0.001 for a, b in zip(x["ecc"], ecc)), i
        assert abs(x["sur"]["1F"][0] - sur[0]) <= 0.01 and abs(x["sur"]["2F"][0] - sur[1]) <= 0.01, i
        assert [x["cost"][k]["X"] for k in ("S0", "A-W", "A-S")] == list(xs), i
        assert abs(x["cost"]["S0"]["site"] - site) <= 0.01, i
        assert x["floor"] == rows[i]["s"]["floor"], i
    assert js["V56"]["cost"]["S0"]["X"] == 35792


def test_md_and_pngs_idempotent():
    def sig():
        fs = [ROOT / "docs/study/v58_patterns.md"] + sorted((ROOT / "docs/study").glob("v58_U?_?F.png")) + sorted((ROOT / "docs/study").glob("v58_U[AB]_?F.png"))
        return [hashlib.sha256(f.read_bytes()).hexdigest() for f in fs]
    subprocess.run([sys.executable, str(ROOT / "study/v58.py")], check=True, capture_output=True, cwd=ROOT)
    a = sig()
    subprocess.run([sys.executable, str(ROOT / "study/v58.py")], check=True, capture_output=True, cwd=ROOT)
    assert a == sig()
    pngs = sorted((ROOT / "docs/study").glob("v58_U*_?F.png"))
    assert len(pngs) == 12 and all(p.stat().st_size >= 10_000 for p in pngs)
    md = (ROOT / "docs/study/v58_patterns.md").read_text(encoding="utf-8")
    for key in ("U1", "U4", "余剰", "35,792", "33,427", "本番は v5.6"):
        assert key in md, key


def test_prior_outputs_untouched():
    paths = ["src", "spec.yaml", "finance", "study/v53", "study/v53.py", "study/v54", "study/v54.py", "study/v57", "study/v57.py",
             "docs/study/v53_patterns.md", "docs/study/v54_nobattery.md", "docs/study/v57_patterns.md", "tests/baseline_*"]
    paths += [f"docs/study/v53_P{i}_{f}.png" for i in range(1, 5) for f in ("1F", "2F")]
    paths += [f"docs/study/v54_P{i}_{f}.png" for i in range(1, 4) for f in ("1F", "2F")]
    paths += [f"docs/study/v57_{q}_{f}.png" for q in ("Q1", "Q2", "Q3", "Q4", "QA", "QB") for f in ("1F", "2F")]
    paths += ["tests/test_v57_study.py", "tests/test_v53_study.py"]
    r = subprocess.run(["git", "diff", "--stat", "--"] + paths, capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == ""
