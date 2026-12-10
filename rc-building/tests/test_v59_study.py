"""v5.9 スタディ（study/v59.py・study/v59/）の受け入れ検査。全探索・gym59 は呼ばない（保存済みの出力を読む）。"""
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study" / "v59"))
import model59 as G59  # noqa: E402
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402
import families59 as FX  # noqa: E402
import gym59 as GY  # noqa: E402
import select59 as S  # noqa: E402

# study/v59/ はパッケージなので、入口 study/v59.py は importlib で読む
_spec = importlib.util.spec_from_file_location("study_v59_entry", ROOT / "study" / "v59.py")
V59 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V59)

# spec_v59study §6-3: id -> (X, Y, 延床, 建築面積, 外皮, UA, 偏心率 1FX/1FY/2FX/2FY, 余剰 1F, 2F, X S0/A-W/A-S, 敷地 S0)
EXPECT = {
    "V1": (14100, 12300, 346.86, 187.79, 722.0, 0.2512, (.066, .005, .018, .004), (16.21, 26.11), (33427, 29927, 30243), 498.03),
    "V2": (14400, 12350, 355.68, 192.20, 735.7, 0.2491, (.064, .037, .019, .034), (22.45, 28.24), (34021, 30469, 30816), 507.01),
    "V3": (14500, 12300, 356.70, 192.71, 737.4, 0.2490, (.070, .028, .011, .026), (23.91, 25.57), (34101, 30525, 30892), 508.74),
    "V4": (14600, 12750, 372.30, 200.51, 760.7, 0.2474, (.061, .021, .020, .019), (24.76, 31.25), (35086, 31542, 31863), 520.01),
    "VA": (13800, 12800, 346.44, 187.58, 737.0, 0.2510, (.091, .008, .024, .008), (19.04, 26.45), (33433, 30049, 30259), 499.13),
    "VB": (14300, 12000, 343.20, 185.96, 716.9, 0.2516, (.067, .008, .021, .007), (15.16, 24.99), (33236, 29664, 30047), 497.75),
}
MAIN = ["V1", "V2", "V3", "V4"]
ALL = MAIN + ["VA", "VB"]
V58 = {"V1": "U1", "V2": "U2", "V3": "U3", "V4": "U4", "VA": "UA", "VB": "UB"}
PATH = {"V1": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "V2": {"廊下（中央）", "廊下（北）", "廊下（東）"},
        "V3": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "V4": {"廊下（中央）"},
        "VA": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "VB": {"廊下（中央）", "廊下（北）", "廊下（東）"}}
GYM_LO, GYM_HI = 17 * 1.62 - 0.162, 17 * 1.62 + 0.162       # 27.378〜27.702


@pytest.fixture(scope="module")
def rows():
    return V59.run_all()


@pytest.fixture(scope="module")
def v58():
    return json.loads((ROOT / "study" / "v58" / "patterns58.json").read_text(encoding="utf-8"))


def _rooms(p, floor, name):
    return [r for r in p.rooms if r["floor"] == floor and r["name"] == name]


def test_v56_calibration():
    p0 = G.gen_v56()
    _, m = G.check(p0)
    c = G.cost(p0)
    assert abs(m["floor"] - 384.93) <= 0.01 and abs(m["foot"] - 206.82) <= 0.01
    assert abs(m["env"]["area"] - 779.0) <= 0.1 and abs(m["env"]["UA_tb"] - 0.2474) <= 0.0001
    assert abs(m["surplus"]["1F"][0] - 13.23) <= 0.01 and abs(m["surplus"]["2F"][0] - 35.42) <= 0.01
    assert abs(c["S0"]["X"] - 35792) <= 1 and abs(c["A-W"]["X"] - 32441) <= 1 and abs(c["A-S"]["X"] - 32579) <= 1


def test_patterns_valid(rows):
    for i in MAIN + ["VA"]:
        r = rows[i]
        assert not r["p"].rej, i
        R, _ = G59.check(r["p"])
        assert R == [], (i, R)
    assert rows["VB"]["R"] == []
    keep = dict(M.LIM)
    M.LIM["axis"] = 0.15
    try:
        R, _ = G59.check(rows["VB"]["p"], floor_lim=False)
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
        assert [c[k]["X"] for k in ("S0", "A-W", "A-S")] == list(xs), (i, c)
        assert abs(c["S0"]["site"] - site) <= 0.01, i


def test_gym(rows):
    for i in ALL:
        p, m = rows[i]["p"], rows[i]["m"]
        gyms = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym"]
        assert len(gyms) == 1, i
        a = p.area(gyms[0])
        assert GYM_LO - 1e-6 <= a <= GYM_HI + 1e-6, (i, a)
        assert not _rooms(p, "1F", "収納（ジム）"), i
        assert not [r for r in p.rooms if r["floor"] == "1F" and "ジム" in r["name"] and r["role"] != "gym"], i
        assert not [d for d in p.doors if d[0] == "1F" and "ジム" in (d[1], d[2]) and "未割当" in (d[1] + d[2])], i
        assert not any("ジム倉庫" in str(d[5]) for d in p.doors), i
        # ジムの扉: 玄関ホールから W≧1,200（搬入）
        gd = [d for d in p.doors if d[0] == "1F" and d[1] == "玄関ホール" and d[2] == "ジム"]
        assert len(gd) == 1 and gd[0][3] >= 1200, i
        assert m["gym_hops"] == 0, i
        # シアター∩ジム >20
        assert m["theater_over_gym"] > 20, i
        # 未割当（1F 東）は廊下（東）から（ジムからは入らない）
        sp = _rooms(p, "1F", "未割当（1F 東）")
        assert len(sp) == 1, i
        for d in p.doors:
            if d[0] == "1F" and "未割当（1F 東）" in (d[1], d[2]):
                assert {d[1], d[2]} == {"廊下（東）", "未割当（1F 東）"}, (i, d)
    assert abs(rows["V3"]["m"]["theater_over_gym"] - 20.60) <= 0.01
    # AW-15 は V2・V3・V4 になく、V1・VA・VB にある。どの案も同じ面の窓の間 ≧100
    for i in ("V2", "V3", "V4"):
        assert not [w for w in rows[i]["p"].windows if w["label"].startswith("AW-15")], i
    for i in ("V1", "VA", "VB"):
        assert [w for w in rows[i]["p"].windows if w["label"].startswith("AW-15")], i
    for i in ALL:
        ws = rows[i]["p"].windows
        for k, w1 in enumerate(ws):
            for w2 in ws[k + 1:]:
                if w1["floor"] == w2["floor"] and w1["room"] == w2["room"] and w1["side"] == w2["side"]:
                    assert max(w1["u0"], w2["u0"]) - min(w1["u1"], w2["u1"]) >= 100 - 1e-6, (i, w1["label"], w2["label"])


def _norm(x):
    return json.loads(json.dumps(x, ensure_ascii=False))


def _gym_door(d):
    return "ジム倉庫" in str(d[5]) or (d[0] == "1F" and "未割当（1F 東）" in (d[1], d[2]) and "廊下（東）" in (d[1], d[2]))


def test_same_as_v58(rows, v58):
    for i in ALL:
        p, u = rows[i]["p"], v58[V58[i]]
        x = rows[i]["s"]
        assert tuple(x["bbox"]) == tuple(u["bbox"]) and x["floor"] == u["floor"], i
        assert _norm(x["grid"]) == _norm(u["grid"]), i
        skip = ("ジム", "未割当（1F 東）", "収納（ジム）")
        a = sorted(json.dumps(_norm([r["floor"], r["name"], r["rects"], r["role"]]), ensure_ascii=False) for r in p.rooms if r["name"] not in skip)
        b = sorted(json.dumps(_norm([r["floor"], r["name"], r["rects"], r["role"]]), ensure_ascii=False) for r in u["rooms"] if r["name"] not in skip)
        assert a == b, i
        da = sorted(json.dumps(_norm(list(d)), ensure_ascii=False) for d in p.doors if not _gym_door(d))
        db = sorted(json.dumps(_norm(list(d)), ensure_ascii=False) for d in u["doors"] if not _gym_door(d))
        assert da == db, i
        wa = sorted(json.dumps(_norm([w["floor"], w["room"], w["side"], round(w["u0"]), round(w["u1"]), w["h"], w["sill"], w["label"]]), ensure_ascii=False)
                    for w in p.windows if not (w["floor"] == "1F" and w["room"] == "ジム"))
        wb = sorted(json.dumps(_norm(list(w)), ensure_ascii=False) for w in u["windows"] if not (w[0] == "1F" and w[1] == "ジム"))
        assert wa == wb, i
        # 費用: V2・V3 だけ −9 万円（AW-15 省略）
        dx = x["cost"]["S0"]["X"] - u["cost"]["S0"]["X"]
        assert dx == (-9 if i in ("V2", "V3") else 0), (i, dx)


def test_rectangle(rows):
    for i in MAIN + ["VB"]:
        p, x = rows[i]["p"], rows[i]["s"]
        want = [(0, 0, x["bbox"][0], x["bbox"][1])]
        assert [tuple(q) for q in p.outline["1F"]] == want, i
        assert [tuple(q) for q in p.outline["2F"]] == want, i
    p = rows["VA"]["p"]
    bx, by = rows["VA"]["s"]["bbox"]
    area = p.poly("1F").area
    assert len(p.outline["1F"]) > 1 or abs(area - bx * by) > 1
    assert abs((bx * by - area) - 900 * 3800) <= 1
    assert (bx * by - area) / (bx * by) <= 0.10


def test_change_limits(rows):
    for i in MAIN + ["VA"]:
        x = rows[i]["s"]
        assert abs(x["bbox"][0] / 14100 - 1) <= 0.10 + 1e-9 and abs(x["bbox"][1] / 13650 - 1) <= 0.10 + 1e-9, i
        assert 346.44 - 1e-9 <= x["floor"] <= 423.42 + 1e-9, i
    vb = rows["VB"]["s"]
    assert vb["bbox"][1] / 13650 - 1 < -0.10 and vb["floor"] < 346.44


def test_requirements(rows):
    for i in MAIN:
        p, m, x = rows[i]["p"], rows[i]["m"], rows[i]["s"]
        assert not any("蓄電" in r["name"] for r in p.rooms), i
        ar = lambda f, n: p.area(_rooms(p, f, n)[0])  # noqa: E731
        assert abs(ar("1F", "玄関ホール") - 6.39) <= 0.01 and 6.3 <= ar("1F", "玄関ホール") <= 7.0, i
        for n in ("浴室", "洗面・脱衣", "ランドリー"):
            assert len(_rooms(p, "1F", n)) == 1, (i, n)
            assert not _rooms(p, "2F", n), (i, n)
        assert GYM_LO - 1e-6 <= ar("1F", "ジム") <= GYM_HI + 1e-6, i
        beds1 = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "bed"]
        assert [r["name"] for r in beds1] == ["主寝室"], i
        assert 9.558 - 1e-6 <= p.area(beds1[0]) <= 9.882 + 1e-6, i
        assert not _rooms(p, "1F", "居室1"), i
        beds2 = [r for r in p.rooms if r["floor"] == "2F" and r["role"] == "bed"]
        assert len(beds2) == 4 and all(9.06 - 0.005 <= p.area(r) <= 10.48 for r in beds2), i
        assert m["beds"] == 5 and len([r for r in p.rooms if r["role"] == "bed"]) == 5, i
        assert len(_rooms(p, "2F", "図書室")) == 1 and len(_rooms(p, "2F", "シアター")) == 1, i
        assert 13.5 <= ar("2F", "シアター") / V59.TAT <= 14.5, i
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
        k = x["kzone"]
        assert k[3] - k[1] == 3850 and k[2] - k[0] >= 4600, i


def test_corridor_widths(rows):
    for i in ALL:
        p, x = rows[i]["p"], rows[i]["s"]
        path = set(x["path1f"])
        assert path == PATH[i], (i, path)
        assert set(G59.path_rooms(p)) == path, i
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
        assert all(not r["name"].startswith("玄関ホール") for r in p.rooms if r["role"] == "circ"), i
    for i in ("V1", "V2", "V3", "VA", "VB"):
        assert len(getattr(rows[i]["p"], "bay", [])) == 1, i
    assert not getattr(rows["V4"]["p"], "bay", [])
    q = next(iter(rows["V1"]["p"].bay))[2]
    assert (q[2] - q[0], q[3] - q[1]) == (2500, 1100)


def test_walk_and_stairs(rows):
    for i, (w2, w1) in {"V1": (18.6, 10.8), "V2": (18.6, 10.8), "V3": (18.7, 11.0), "V4": (15.4, 4.8)}.items():
        x = rows[i]["s"]
        assert abs(x["walk"] - w2) <= 0.05 and abs(x["walk1"] - w1) <= 0.05, (i, x["walk"], x["walk1"])
    for i, lan in {"V1": 1375, "V2": 1425, "V3": 1225, "V4": 1200}.items():
        assert rows[i]["s"]["landing"] == lan, i


def test_global_state(rows):
    # 生成・判定の後も、ジム 20 畳・蓄電室ありで動く test_v53/v57/v58 を壊さない
    assert F.BATTERY is True
    assert M.REQ["gym"] == (32.40 - M.TOL, 32.40 + M.TOL)
    assert F.gym_depth.__name__ == "gym_depth"
    assert F._gym_cell_nb.__name__ == "_gym_cell_nb"
    assert M.LIM["axis"] == 0.10
    with G59.gym17():
        assert abs(M.REQ["gym"][0] - (27.54 - M.TOL)) < 1e-9 and abs(M.REQ["gym"][1] - (27.54 + M.TOL)) < 1e-9
        assert F.gym_depth.__name__ == "gym_depth59"
    assert M.REQ["gym"] == (32.40 - M.TOL, 32.40 + M.TOL)
    assert F.gym_depth.__name__ == "gym_depth" and F._gym_cell_nb.__name__ == "_gym_cell_nb"
    with G.nobattery():
        assert F.BATTERY is False
    assert F.BATTERY is True
    for k in ("T1", "T2", "T3", "T4", "T5", "T6", "N5"):
        assert FX.FAMILIES[k] is not None


def _totals(fname):
    t = (ROOT / "study" / "v59" / fname).read_text(encoding="utf-8")
    m = re.search(r"^合計: 総当たり (\d+) → 組み立て可 (\d+) → 要件適合 (\d+) → 成立 (\d+)", t, re.M)
    return tuple(int(v) for v in m.groups()), t


def test_search_outputs():
    d = ROOT / "study" / "v59"
    main, t = _totals("search59_T1_T2_T3_T4_T5_T6_out.txt")
    assert main == (310479, 11720, 8286, 8285)
    assert _totals("search59_N5_out.txt")[0] == (394212, 6235, 5853, 5659)
    rel, trel = _totals("search59_relax_T1_T2_T3_T4_T5_T6_out.txt")
    assert rel == (381290, 21914, 15478, 15478)
    t5 = re.search(r"^## T5.*?(?=^## )", t, re.M | re.S).group(0)
    assert "成立: 2132" in t5 and "345.80m²" in t5
    assert "349.32m²" in t and "372.30m²" in t
    assert all(x in trel for x in ("343.98m²", "343.20m²", "351.00m²", "348.66m²", "349.50m²"))
    lines = (d / "search59_T1_T2_T3_T4_T5_T6_rows.csv").read_text(encoding="utf-8").splitlines()
    rec = dict(zip(lines[0].split(","), lines[1].split(",")))
    assert rec["fam"] == "T5" and (int(rec["X"]), int(rec["Y"])) == (14100, 12300)
    assert abs(float(rec["floor"]) - 346.86) < 1e-9 and int(rec["X0"]) == 33427
    assert len(lines) - 1 == 8285
    assert len((d / "search59_N5_rows.csv").read_text(encoding="utf-8").splitlines()) - 1 == 5659
    assert len((d / "search59_relax_T1_T2_T3_T4_T5_T6_rows.csv").read_text(encoding="utf-8").splitlines()) - 1 == 15478


def test_gym_fit():
    res = json.loads((ROOT / "study" / "v59" / "gym59_out.json").read_text(encoding="utf-8"))
    assert "v58U1" in res
    full = {e[0] for e in GY.EQUIP}
    for k, (W, D, door, wins) in GY.SHAPES.items():
        r = res[k]
        assert (r["W"], r["D"]) == (W, D), k
        placed = [(n, tuple(rr), tuple(z) if z else None) for n, rr, z in r["placed"]]
        names = {n for n, _, _ in placed}
        assert names | set(r["dropped"]) == full and not names & set(r["dropped"]), k
        if k == "v58U1":
            assert r["dropped"] == ["クロストレーナー"], k
        else:
            assert sorted(r["dropped"]) == sorted(["クロストレーナー", "レッグプレス"]), k
        dz = (0, door[0], GY.DOOR_Z, door[0] + GY.DOOR_Z)
        eq = {e[0]: e for e in GY.EQUIP}
        for n, rr, z in placed:
            assert rr[0] >= 0 and rr[1] >= 0 and rr[2] <= W and rr[3] <= D, (k, n)                    # G1
            assert not GY.over(rr, dz), (k, n)                                                           # G3
            assert sorted((rr[2] - rr[0], rr[3] - rr[1])) == sorted(eq[n][1:3]), (k, n)
            if eq[n][3] > 2000:
                assert not GY.blocks_window(rr, W, D, wins), (k, n)                                      # G6
            if n.startswith("パワーラック") or n == "トレッドミル":                                       # G4
                assert z is not None and z in GY.aux_zones(n, rr, W, D), (k, n)
                assert not GY.over(z, dz), (k, n)
            else:
                assert z is None, (k, n)
        for a in range(len(placed)):
            for b in range(a + 1, len(placed)):
                assert GY.dist(placed[a][1], placed[b][1]) >= GY.SEP - 1e-9, (k, placed[a][0], placed[b][0])   # G1・G2
        for n, rr, z in placed:
            if z:
                for n2, r2, z2 in placed:
                    if n2 != n:
                        assert not GY.over(z, r2) and not (z2 and GY.over(z, z2)), (k, n, n2)
        assert GY.bench_ok(placed), k                                                                    # G8
        assert GY.connected_ok(W, D, dz, placed), k                                                      # G5
        assert set(GY.MANDATORY) <= names and not set(GY.MANDATORY) & set(r["dropped"]), k           # 必須 5 点（ユーザー指示）は必ず置く
        assert len(GY.MANDATORY) == 5 and not r.get("mandatory_fail"), k


def test_patterns_json(rows):
    js = json.loads((ROOT / "study" / "v59" / "patterns59.json").read_text(encoding="utf-8"))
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
    assert js["v58U1"]["floor"] == 346.86


def test_md_and_pngs_idempotent():
    def sig():
        fs = [ROOT / "docs/study/v59_patterns.md"] + sorted((ROOT / "docs/study").glob("v59_V?_?F.png"))
        return [hashlib.sha256(f.read_bytes()).hexdigest() for f in fs]
    subprocess.run([sys.executable, str(ROOT / "study/v59.py")], check=True, capture_output=True, cwd=ROOT)
    a = sig()
    subprocess.run([sys.executable, str(ROOT / "study/v59.py")], check=True, capture_output=True, cwd=ROOT)
    assert a == sig()
    pngs = sorted((ROOT / "docs/study").glob("v59_V*_?F.png"))
    assert len(pngs) == 12 and all(p.stat().st_size >= 10_000 for p in pngs)
    md = (ROOT / "docs/study/v59_patterns.md").read_text(encoding="utf-8")
    for key in ("V1", "V4", "17 畳", "27.54", "余剰", "35,792", "33,427", "本番は v5.6", "収納", "必須 5 点"):
        assert key in md, key


def test_prior_outputs_untouched():
    paths = ["src", "spec.yaml", "finance", "study/v53", "study/v53.py", "study/v54", "study/v54.py", "study/v57", "study/v57.py",
             "study/v58", "study/v58.py",
             "docs/study/v53_patterns.md", "docs/study/v54_nobattery.md", "docs/study/v57_patterns.md", "docs/study/v58_patterns.md",
             "docs/study/v58_*.png", "tests/baseline_*"]
    paths += [f"docs/study/v53_P{i}_{f}.png" for i in range(1, 5) for f in ("1F", "2F")]
    paths += [f"docs/study/v54_P{i}_{f}.png" for i in range(1, 4) for f in ("1F", "2F")]
    paths += [f"docs/study/v57_{q}_{f}.png" for q in ("Q1", "Q2", "Q3", "Q4", "QA", "QB") for f in ("1F", "2F")]
    paths += ["tests/test_v57_study.py", "tests/test_v53_study.py", "tests/test_v58_study.py"]
    r = subprocess.run(["git", "diff", "--stat", "--"] + paths, capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == ""
