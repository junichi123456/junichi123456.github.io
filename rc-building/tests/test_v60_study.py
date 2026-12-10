"""v6.0 スタディ（study/v60.py・study/v60/）の受け入れ検査。全探索・gym60 は呼ばない（保存済みの出力を読む）。"""
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study" / "v60"))
import model60 as M60  # noqa: E402
import model59 as G59  # noqa: E402
import model57 as G  # noqa: E402
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402
import families60 as FX  # noqa: E402
import gym59 as GY  # noqa: E402
import select60 as S  # noqa: E402

# study/v60/ はパッケージなので、入口 study/v60.py は importlib で読む
_spec = importlib.util.spec_from_file_location("study_v60_entry", ROOT / "study" / "v60.py")
V60 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V60)

HERE = ROOT / "study" / "v60"
# spec_v60study §5-1: id -> (X, Y, 延床, 建築面積, 外皮, UA, 偏心率 1FX/1FY/2FX/2FY, 余剰 1F, 2F, X S0/A-W/A-S, 敷地 S0)
EXPECT = {
    "W1": (12700, 12300, 312.42, 170.57, 667.9, 0.2492, (.129, .065, .022, .033), (0.00, 9.79), (30984, 27758, 27878), 460.52),
    "W2": (12500, 12600, 315.00, 171.86, 671.9, 0.2490, (.129, .048, .027, .024), (3.08, 9.44), (31106, 27956, 28010), 460.26),
    "W3": (12900, 12600, 325.08, 176.90, 687.6, 0.2500, (.119, .061, .017, .067), (0.00, 10.88), (31829, 28583, 28708), 471.10),
    "W4": (13300, 12300, 327.18, 177.95, 691.1, 0.2538, (.076, .066, .019, .035), (5.40, 18.38), (32061, 28704, 28921), 476.59),
    "WA": (12900, 12500, 316.56, 172.64, 690.3, 0.2485, (.120, .060, .016, .030), (0.00, 9.81), (31355, 28116, 28240), 469.36),
    "WB": (12800, 12100, 309.76, 169.24, 663.9, 0.2495, (.130, .069, .024, .036), (0.00, 10.15), (30831, 27565, 27727), 459.74),
}
MAIN = ["W1", "W2", "W3", "W4"]
ALL = MAIN + ["WA", "WB"]
PATH = {"W1": {"廊下（中央）", "廊下（北）"}, "W2": {"廊下（中央）", "廊下（北）"}, "W3": {"廊下（中央）", "廊下（北）", "廊下（東）"},
        "W4": {"廊下（中央）", "廊下（北）", "廊下（東）"}, "WA": {"廊下（中央）", "廊下（北）"}, "WB": {"廊下（中央）", "廊下（北）"}}
GYM_LO, GYM_HI = 17 * 1.62 - 0.162, 17 * 1.62 + 0.162       # 27.378〜27.702


@pytest.fixture(scope="module")
def rows():
    return V60.run_all()


def _rooms(p, floor, name):
    return [r for r in p.rooms if r["floor"] == floor and r["name"] == name]


def _lim_state():
    return dict(M.LIM), M.REQ["gym"], F.gym_depth, F._gym_cell_nb, F.BATTERY


def test_v56_calibration():
    p0 = G.gen_v56()
    _, m = G.check(p0)
    c = G.cost(p0)
    assert abs(m["floor"] - 384.93) <= 0.01 and abs(m["foot"] - 206.82) <= 0.01
    assert abs(m["env"]["area"] - 779.0) <= 0.1 and abs(m["env"]["UA_tb"] - 0.2474) <= 0.0001
    assert abs(c["S0"]["X"] - 35792) <= 1 and abs(c["A-W"]["X"] - 32441) <= 1 and abs(c["A-S"]["X"] - 32579) <= 1


def test_frame_constants():
    assert abs(M60.X_MIN - 11985) < 1e-6 and abs(M60.Y_MIN - 12285) < 1e-6
    assert abs(M60.X_MAX - 15510) < 1e-6 and abs(M60.Y_MAX - 15015) < 1e-6
    assert abs(M60.FLOOR_LO - 294.47) <= 0.01 and abs(M60.FLOOR_HI - 423.42) <= 0.01
    assert M60.in_frame(12500, 12600, 315.0) and not M60.in_frame(11900, 13000, 310.0)
    assert not M60.in_frame(14000, 12000, 336.0)


def test_patterns_valid(rows):
    keep = _lim_state()
    for i in ALL:
        r = rows[i]
        assert not r["p"].rej, i
        assert r["R"] == [], (i, r["R"])
    assert _lim_state() == keep
    assert M.LIM["axis"] == 0.10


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


def test_eccentricity_rule(rows):
    """偏心率 >0.13 の案は却下。全案の実測の最大は 0.13 以下。2.5 列の 1F X は 0.129〜0.130。"""
    for i in ALL:
        assert rows[i]["s"]["ecc_max_raw"] <= 0.13, (i, rows[i]["s"]["ecc_max_raw"])
    for i in ("W1", "W2", "WB"):
        assert 0.128 <= rows[i]["s"]["ecc"][0] <= 0.130, i
    top, ng = V60.rank(rows)
    assert ng == [] and top == ["W1", "W4", "W2", "W3"]
    # 却下ロジック: 偏心率を 0.14 にした案は推奨順から外れる
    fake = {k: dict(s=dict(ecc_max_raw=v["s"]["ecc_max_raw"])) for k, v in rows.items()}
    fake["W1"]["s"]["ecc_max_raw"] = 0.14
    top2, ng2 = V60.rank(fake)
    assert top2 == ["W4", "W2", "W3"] and ng2[0][0] == "W1"


def test_frame_and_rectangles(rows):
    for i in MAIN:
        x = rows[i]["s"]
        assert M60.in_frame(x["bbox"][0], x["bbox"][1], x["floor"]), i
        p = rows[i]["p"]
        want = [(0, 0, x["bbox"][0], x["bbox"][1])]
        assert [tuple(q) for q in p.outline["1F"]] == want, i
        assert [tuple(q) for q in p.outline["2F"]] == want, i
    assert rows["W2"]["s"]["bbox"][0] < 14100 * 0.90          # X <12,690（従来の下限の外）
    p = rows["WA"]["p"]
    bx, by = rows["WA"]["s"]["bbox"]
    area = p.poly("1F").area
    assert len(p.outline["1F"]) > 1 or abs(area - bx * by) > 1
    assert (bx * by - area) / (bx * by) <= 0.10
    wb = rows["WB"]["s"]
    assert wb["bbox"][1] < M60.Y_MIN                            # 参考: 南北 −10% の外


def test_requirements(rows):
    for i in ALL:
        p, m, x = rows[i]["p"], rows[i]["m"], rows[i]["s"]
        ar = lambda f, n: p.area(_rooms(p, f, n)[0])  # noqa: E731
        gyms = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "gym"]
        assert len(gyms) == 1 and GYM_LO - 1e-6 <= p.area(gyms[0]) <= GYM_HI + 1e-6, i
        assert not [r for r in p.rooms if r["floor"] == "1F" and "ジム" in r["name"] and r["role"] != "gym"], i
        assert not [d for d in p.doors if d[0] == "1F" and "ジム" in (d[1], d[2]) and "未割当" in (d[1] + d[2])], i
        assert 20 < m["theater_over_gym"] and 22.34 - 1e-6 <= ar("2F", "シアター") <= 23.12 + 1e-6, i
        assert 9.558 - 1e-6 <= ar("1F", "主寝室") <= 9.882 + 1e-6, i
        beds2 = [r for r in p.rooms if r["floor"] == "2F" and r["role"] == "bed"]
        assert len(beds2) == 4 and all(9.06 - 0.005 <= p.area(r) <= 10.48 for r in beds2), i
        assert 8.25 - 0.005 <= ar("2F", "図書室") <= 10.48, i
        assert 6.32 - 0.005 <= ar("1F", "玄関ホール") <= 6.64 + 0.005, i
        assert 7.94 - 0.005 <= ar("1F", "浴室") <= 8.26 + 0.005, i
        for f in ("1F", "2F"):
            t = [r for r in p.rooms if r["floor"] == f and r["role"] == "toilet"]
            assert len(t) == 1 and 3.5 <= p.area(t[0]) <= 3.8, (i, f)
        t1 = [r["rects"] for r in p.rooms if r["floor"] == "1F" and r["role"] == "toilet"]
        t2 = [r["rects"] for r in p.rooms if r["floor"] == "2F" and r["role"] == "toilet"]
        assert t1 == t2, i
        mech = [r for r in p.rooms if r["floor"] == "2F" and r["role"] == "mech"]
        assert len(mech) == 1 and 10.0 <= p.area(mech[0]) <= 11.0, i
        s1, s2 = _rooms(p, "1F", "階段"), _rooms(p, "2F", "階段")
        assert len(s1) == 1 and len(s2) == 1 and s1[0]["rects"] == s2[0]["rects"], i
        q = s1[0]["rects"][0]
        assert min(q[2] - q[0], q[3] - q[1]) == 2500 and 3450 <= max(q[2] - q[0], q[3] - q[1]) <= 3950 + 100, i
        assert 35.87 - 0.005 <= x["ldk"] <= 36.68 and x["oused"] <= 2.655 + 1e-9, i
        k = x["kzone"]
        assert k[3] - k[1] == 3850 and k[2] - k[0] >= 4600, i
        assert max(x["ecc"]) <= 0.13 and min(x["wall"]) >= 12 and x["ua"] < 0.26, i
        for n in ("浴室", "洗面・脱衣", "ランドリー"):
            assert len(_rooms(p, "1F", n)) == 1 and not _rooms(p, "2F", n), (i, n)
        assert not any("蓄電" in r["name"] for r in p.rooms), i
        assert [r["name"] for r in p.rooms if r["floor"] == "1F" and r["role"] == "bed"] == ["主寝室"], i
        assert len([r for r in p.rooms if r["floor"] == "2F" and r["role"] == "ante"]) == 1, i


def test_new_parts(rows):
    """新しい部品の性質（spec §5-4）。"""
    for i in ALL:
        p, x = rows[i]["p"], rows[i]["s"]
        X = x["bbox"][0]
        g = x["grid"]["X"]
        X2, X3 = g[1], g[2]
        # 2F 居室C は西列北
        c = _rooms(p, "2F", "居室C")[0]["rects"][0]
        assert c[2] <= X2 - 100, i
        # 1F ランドリーは Y3+100 から始まる南帯
        y3 = x["grid"]["Y3"]
        lau = _rooms(p, "1F", "ランドリー")[0]["rects"][0]
        assert lau[1] == y3 + 100 and lau[0] == 100 and lau[2] == X2 - 100, i
        # ランドリーと 2F 居室B・C の重なり 各 ≦1.0 m²
        for nm in ("居室B", "居室C"):
            q = _rooms(p, "2F", nm)[0]["rects"][0]
            ov = max(0, min(q[2], lau[2]) - max(q[0], lau[0])) * max(0, min(q[3], lau[3]) - max(q[1], lau[1])) / 1e6
            assert ov <= 1.0, (i, nm, ov)
        # 全幅シアター
        th = _rooms(p, "2F", "シアター")[0]["rects"][0]
        assert th[0] == X3 + 100 and th[2] == X - 100, i
        # 居室A は X3 から離す（W1〜W3・WA・WB）
        if i != "W4":
            a = _rooms(p, "2F", "居室A")[0]["rects"][0]
            assert a[2] <= X3 - 200, i
        # 3 列の W4 は居室A も X3 から離れる
    a = _rooms(rows["W4"]["p"], "2F", "居室A")[0]["rects"][0]
    assert a[2] <= rows["W4"]["s"]["grid"]["X"][2] - 200
    # W2 だけ 1F のみの RC 壁（ジムの北）
    lines1 = [l for l in rows["W2"]["s"]["lines"] if tuple(l[4]) == ("1F",)]
    assert len(lines1) == 1 and lines1[0][0] == "x" and lines1[0][1] == 6475
    for i in ("W1", "W3", "W4", "WA", "WB"):
        assert not [l for l in rows[i]["s"]["lines"] if tuple(l[4]) == ("1F",)], i


def test_corridor_widths(rows):
    for i in ALL:
        p, x = rows[i]["p"], rows[i]["s"]
        assert G59.corridor_check(p) == [], i
        path = set(x["path1f"])
        assert path == PATH[i], (i, path)
        assert set(G59.path_rooms(p)) == path, i
        bay = {(f, n, tuple(q)) for f, n, q in getattr(p, "bay", [])}
        assert bay, i
        for f, n, q in p.bay:
            assert f == "2F", i
        n_circ = 0
        for r in p.rooms:
            if r["role"] != "circ":
                continue
            n_circ += 1
            on = r["floor"] == "1F" and r["name"] in path
            for q in r["rects"]:
                wmin = min(q[2] - q[0], q[3] - q[1])
                if on:
                    assert wmin >= 1100, (i, r["name"], q)
                elif (r["floor"], r["name"], tuple(q)) in bay:
                    assert wmin == 1100, (i, r["name"], q)
                elif r["floor"] == "2F" and wmin == 1100:
                    assert i == "W3" and r["name"].startswith("廊下（東）"), (i, r["name"], q)     # 全幅の溜まり（Q8）
                else:
                    assert wmin == 1000, (i, r["name"], q, wmin)
            assert p.cw[(r["floor"], r["name"])] in (1100, 1000), (i, r["name"])
        assert n_circ >= 6, i


def test_search_outputs():
    def totals(fname):
        t = (HERE / fname).read_text(encoding="utf-8")
        m = re.search(r"^合計: 総当たり (\d+) → 組み立て可 (\d+) → 要件適合 (\d+) → 成立 (\d+)", t, re.M)
        return tuple(int(v) for v in m.groups()), t
    main, t = totals("search60_E1_E2_H1_H2_out.txt")
    assert main == (223839, 1694, 1634, 1634)
    exp = {"E1": (27588, 76, 26848, 664, 0, 664, "327.18"), "E2": (41382, 0, 41242, 140, 0, 140, "342.72"),
           "H1": (65208, 134, 64307, 767, 60, 707, "312.42"), "H2": (89661, 9, 89529, 123, 0, 123, "324.72")}
    d = V60.parse_search("search60_E1_E2_H1_H2_out.txt")
    got = {x["fam"]: (x["total"], x["axis"], x["gen"], x["ok"], x["chk"], x["done"], x["minfloor"]) for x in d["fams"]}
    assert got == exp
    assert "偏心率" in d["fams"][2]["r2"] and "60" in d["fams"][2]["r2"]
    assert totals("search60_HN_out.txt")[0][0] == 456456 and totals("search60_HN_out.txt")[0][3] == 106
    assert "316.32" in totals("search60_HN_out.txt")[1]
    ry, tr = totals("search60_relaxy_H1_E1_out.txt")
    assert ry[0] == 113960 and ry[3] == 3920 and "308.88" in tr and "326.06" in tr
    alt, ta = totals("search60_alt_H1_out.txt")
    assert alt[3] == 707 and alt[0] == 65208 and "312.42" in ta
    v59, t59 = totals("search60_v59fam_T1_T2_T3_T4_T5_T6_out.txt")
    assert v59[0] == 310479 and v59[3] == 8286
    for x in ("345.80", "349.32", "358.15", "372.30", "355.68", "356.70"):
        assert f"{x}m²" in t59, x
    # 別解釈の H1 は本案の H1 と同じ成立数・最良
    assert V60.parse_search("search60_alt_H1_out.txt")["fams"][0]["done"] == 707
    r1 = V60.first_row("search60_E1_E2_H1_H2_rows.csv")
    assert r1["fam"] == "H1" and (int(r1["X"]), int(r1["Y"])) == (12700, 12300) and abs(float(r1["floor"]) - 312.42) < 1e-9 and int(r1["X0"]) == 30984
    ralt = V60.first_row("search60_alt_H1_rows.csv")
    assert (ralt["W"], ralt["C"], ralt["E"], ralt["D"]) == (r1["W"], r1["C"], r1["E"], r1["D"])
    r59 = V60.first_row("search60_v59fam_T1_T2_T3_T4_T5_T6_rows.csv")
    assert r59["fam"] == "T5" and (int(r59["X"]), int(r59["Y"])) == (14000, 12350) and abs(float(r59["floor"]) - 345.80) < 1e-9 and int(r59["X0"]) == 33342
    # 行数 = 成立
    def nrows(f):
        return len((HERE / f).read_text(encoding="utf-8").splitlines()) - 1
    assert nrows("search60_E1_E2_H1_H2_rows.csv") == 1634 and nrows("search60_HN_rows.csv") == 106
    assert nrows("search60_relaxy_H1_E1_rows.csv") == 3920 and nrows("search60_alt_H1_rows.csv") == 707
    assert nrows("search60_v59fam_T1_T2_T3_T4_T5_T6_rows.csv") == 8286
    # 選定案（W1〜W4）の行が rows.csv に存在し値が一致
    import csv
    recs = list(csv.DictReader((HERE / "search60_E1_E2_H1_H2_rows.csv").open(encoding="utf-8")))
    sel = {"W1": ("H1", 5400, 2800, 4500, 12300), "W2": ("H1", 5200, 2700, 4600, 12600), "W3": ("H2", 5200, 3400, 4300, 12600), "W4": ("E1", 5300, 3700, 4300, 12300)}
    for i, (fam, w, c, e, dd) in sel.items():
        hit = [r for r in recs if r["fam"] == fam and (int(r["W"]), int(r["C"]), int(r["E"]), int(r["D"])) == (w, c, e, dd)]
        assert len(hit) == 1, i
        r = hit[0]
        X, Y, fl, ft, env, ua, ecc, sur, xs, site = EXPECT[i]
        assert (int(r["X"]), int(r["Y"])) == (X, Y) and abs(float(r["floor"]) - fl) <= 0.01, i
        assert [int(r["X0"]), int(r["XW"]), int(r["XS"])] == list(xs), i
        assert abs(float(r["ua"]) - ua) <= 0.0001 and abs(float(r["site0"]) - site) <= 0.01, i


def test_gym_fit(rows):
    res = json.loads((HERE / "gym60_out.json").read_text(encoding="utf-8"))
    assert list(res) == ALL
    full = {e[0] for e in GY.EQUIP}
    for k in ALL:
        W, D, door, wins = rows[k]["s"]["gym_shape"]["W"], rows[k]["s"]["gym_shape"]["D"], rows[k]["s"]["gym_shape"]["door"], rows[k]["s"]["gym_shape"]["wins"]
        r = res[k]
        assert (r["W"], r["D"]) == (W, D), k
        placed = [(n, tuple(rr), tuple(z) if z else None) for n, rr, z in r["placed"]]
        names = {n for n, _, _ in placed}
        assert names | set(r["dropped"]) == full and not names & set(r["dropped"]), k
        assert set(GY.MANDATORY) <= names and not set(GY.MANDATORY) & set(r["dropped"]), k       # 必須 5 点
        assert len(GY.MANDATORY) == 5 and not r.get("mandatory_fail"), k
        assert set(r["dropped"]) <= {"クロストレーナー", "レッグプレス", "ラットプル・ロー"}, k
        dz = (0, door[0], GY.DOOR_Z, door[0] + GY.DOOR_Z)
        wins = [tuple(w) for w in wins]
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


def test_patterns_json(rows):
    js = json.loads((HERE / "patterns60.json").read_text(encoding="utf-8"))
    for i, (X, Y, fl, ft, env, ua, ecc, sur, xs, site) in EXPECT.items():
        x = js[i]
        assert tuple(x["bbox"]) == (X, Y), i
        assert abs(x["floor"] - fl) <= 0.01 and abs(x["foot"] - ft) <= 0.01 and abs(x["env"] - env) <= 0.1, i
        assert all(abs(a - b) <= 0.001 for a, b in zip(x["ecc"], ecc)), i
        assert abs(x["sur"]["1F"][0] - sur[0]) <= 0.01 and abs(x["sur"]["2F"][0] - sur[1]) <= 0.01, i
        assert [x["cost"][k]["X"] for k in ("S0", "A-W", "A-S")] == list(xs), i
        assert abs(x["cost"]["S0"]["site"] - site) <= 0.01, i
        assert x["floor"] == rows[i]["s"]["floor"], i
        assert x["R"] == [], i


def test_global_state(rows):
    # 生成・判定の後も、ジム 20 畳・蓄電室ありで動く test_v53/v57/v58/v59 を壊さない
    assert F.BATTERY is True
    assert M.REQ["gym"] == (32.40 - M.TOL, 32.40 + M.TOL)
    assert F.gym_depth.__name__ == "gym_depth"
    assert F._gym_cell_nb.__name__ == "_gym_cell_nb"
    assert M.LIM["axis"] == 0.10 and M.LIM["floor"] == 0.10 and M.LIM["notch"] == 0.10
    with M60.lim_axis():
        assert abs(M.LIM["axis"] - 0.15) < 1e-12
    assert M.LIM["axis"] == 0.10
    with pytest.raises(RuntimeError):
        with M60.lim_axis():
            raise RuntimeError("x")
    assert M.LIM["axis"] == 0.10
    with G59.gym17():
        assert F.gym_depth.__name__ == "gym_depth59"
    assert F.gym_depth.__name__ == "gym_depth" and F._gym_cell_nb.__name__ == "_gym_cell_nb"
    for k in ("E1", "E2", "H1", "H2", "HN"):
        assert FX.FAMILIES[k] is not None
    assert F.BATTERY is True and M.REQ["gym"] == (32.40 - M.TOL, 32.40 + M.TOL)


def test_md_and_pngs_idempotent():
    def sig():
        fs = [ROOT / "docs/study/v60_patterns.md"] + sorted((ROOT / "docs/study").glob("v60_W?_?F.png")) + sorted((ROOT / "docs/study").glob("v60_W[AB]_?F.png"))
        return [hashlib.sha256(f.read_bytes()).hexdigest() for f in fs]
    subprocess.run([sys.executable, str(ROOT / "study/v60.py")], check=True, capture_output=True, cwd=ROOT)
    a = sig()
    subprocess.run([sys.executable, str(ROOT / "study/v60.py")], check=True, capture_output=True, cwd=ROOT)
    assert a == sig()
    pngs = sorted((ROOT / "docs/study").glob("v60_W*_?F.png"))
    assert len(pngs) == 12 and all(p.stat().st_size >= 10_000 for p in pngs)
    md = (ROOT / "docs/study/v60_patterns.md").read_text(encoding="utf-8")
    for key in ("本番は v5.6", "W1", "W4", "−15%", "11,985", "294.47", "12,500", "312.42", "30,984", "35,792", "33,427", "余剰", "必須 5 点", "偏心率"):
        assert key in md, key
    for f in ("1F", "2F"):
        for i in ALL:
            assert f"v60_{i}_{f}.png" in md, (i, f)


def test_prior_outputs_untouched():
    paths = ["src", "spec.yaml", "finance", "study/v53", "study/v53.py", "study/v54", "study/v54.py", "study/v57", "study/v57.py",
             "study/v58", "study/v58.py", "study/v59", "study/v59.py",
             "docs/study/v53_patterns.md", "docs/study/v54_nobattery.md", "docs/study/v57_patterns.md", "docs/study/v58_patterns.md", "docs/study/v59_patterns.md",
             "docs/study/v58_*.png", "docs/study/v59_*.png", "tests/baseline_*"]
    paths += [f"docs/study/v53_P{i}_{f}.png" for i in range(1, 5) for f in ("1F", "2F")]
    paths += [f"docs/study/v54_P{i}_{f}.png" for i in range(1, 4) for f in ("1F", "2F")]
    paths += [f"docs/study/v57_{q}_{f}.png" for q in ("Q1", "Q2", "Q3", "Q4", "QA", "QB") for f in ("1F", "2F")]
    paths += ["tests/test_v57_study.py", "tests/test_v53_study.py", "tests/test_v58_study.py", "tests/test_v59_study.py"]
    r = subprocess.run(["git", "diff", "--stat", "--"] + paths, capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == ""


def test_brief_and_readme():
    brief = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    assert len(re.findall(r"^## 67\.", brief, re.M)) == 1
    assert len(re.findall(r"^## 66\.", brief, re.M)) == 1 and len(re.findall(r"^## 68\.", brief, re.M)) == 1   # v6.1 で 68 章を追加
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "v60_patterns.md" in readme and "study/v60.py" in readme
