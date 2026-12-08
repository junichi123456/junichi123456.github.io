"""v5.3 外形スタディ（study/v53、4 案 P1〜P4）の受け入れ検査。本番の v5.2 配置は変更しない。

全探索（約 250 秒）は呼ばない。各案の生成と判定は合わせて 1 秒程度。
"""
import subprocess
import sys
from pathlib import Path

import pytest
from shapely.geometry import box as sbox

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study" / "v53"))
import model53 as M  # noqa: E402
import families53 as F  # noqa: E402

TAT = 1.62
GEN = {
    "P1": lambda: F.FAMILIES["F4"](5000, 3700, 5500, 12500, notch=900),
    "P2": lambda: F.FAMILIES["F1"](5200, 3700, 5400, 12300),
    "P3": lambda: F.FAMILIES["F3"](5100, 3700, 5700, 12300),
    "P4": lambda: F.FAMILIES["F2"](5100, 4000, 5300, 12700),
}
# spec §4.1 の予測値
EXPECT = {
    "P1": dict(bbox=(14200, 12500), floor=348.34, foot=188.53, env=740.3, ua=0.2508, ecc=(.091, .001, .013, .029),
               wall=(19.09, 21.49, 18.32, 25.26), sur2=27.17, units=(1, 2.17), site=(436.47, 448.37), X=(32385, 32686),
               ldk=36.12, kz=18.48, ldex=17.64, oused=2.407, landing=1225, tog=22.56, walk=18.8),
    "P2": dict(bbox=(14300, 12300), floor=351.78, foot=190.25, env=729.7, ua=0.2507, ecc=(.070, .007, .018, .038),
               wall=(19.16, 21.02, 18.08, 24.79), sur2=26.48, units=(1, 1.48), site=(433.01, 447.01), X=(32487, 32829),
               ldk=35.88, kz=19.25, ldex=16.62, oused=2.651, landing=1375, tog=22.56, walk=18.6),
    "P3": dict(bbox=(14500, 12300), floor=356.70, foot=192.71, env=737.4, ua=0.2502, ecc=(.075, .000, .011, .027),
               wall=(19.23, 20.84, 18.17, 24.45), sur2=24.74, units=(0, 24.74), site=(436.37, 451.77), X=(32792, 33159),
               ldk=35.89, kz=18.86, ldex=17.03, oused=2.634, landing=1225, tog=20.64, walk=18.7),
    "P4": dict(bbox=(14400, 12700), floor=365.76, foot=197.24, env=750.7, ua=0.2461, ecc=(.008, .049, .039, .003),
               wall=(18.10, 22.42, 17.44, 25.54), sur2=26.00, units=(1, 1.00), site=(445.05, 456.95), X=(33400, 33702),
               ldk=35.89, kz=18.86, ldex=17.03, oused=2.634, landing=1650, tog=22.54, walk=18.95),
}
IDS = list(GEN)


@pytest.fixture(scope="module")
def built():
    out = {}
    for k, g in GEN.items():
        p = g()
        R, m = M.check(p)
        out[k] = (p, R, m, M.cost(p))
    return out


# (1) 検算: v5.2（F0）が model53 で既存の値と一致する
def test_f0_calibration():
    p = F.gen_F0()
    R, m = M.check(p)
    c = M.cost(p)
    assert m["floor"] == pytest.approx(384.93, abs=0.01)
    assert m["foot"] == pytest.approx(206.82, abs=0.01)
    assert m["env"]["area"] == pytest.approx(779.0, abs=0.1)
    assert m["env"]["UA_tb"] == pytest.approx(0.2474, abs=0.0001)
    assert c["A-W"]["X"] == 34699
    assert c["A-S"]["X"] == 34837
    got = [m["seismic"][(f, a)]["wall_rate"] for f in ("1F", "2F") for a in ("X", "Y")]
    assert got == pytest.approx([19.64, 21.82, 20.42, 24.94], abs=0.01)


# (2) 4 案とも生成でき、判定に違反がない
@pytest.mark.parametrize("k", IDS)
def test_pattern_valid(built, k):
    p, R, m, c = built[k]
    assert p.rej == []
    assert R == []


# (3) 4 案の値が仕様書 4.1 の表と一致
@pytest.mark.parametrize("k", IDS)
def test_pattern_values(built, k):
    p, R, m, c = built[k]
    e = EXPECT[k]
    assert (int(m["X"]), int(m["Y"])) == e["bbox"]
    assert m["floor"] == pytest.approx(e["floor"], abs=0.01)
    assert m["foot"] == pytest.approx(e["foot"], abs=0.01)
    assert m["env"]["area"] == pytest.approx(e["env"], abs=0.1)
    assert m["env"]["UA_tb"] == pytest.approx(e["ua"], abs=0.0001)
    ecc = [m["seismic"][(f, a)]["ecc"] for f in ("1F", "2F") for a in ("X", "Y")]
    assert ecc == pytest.approx(list(e["ecc"]), abs=0.001)
    wall = [m["seismic"][(f, a)]["wall_rate"] for f in ("1F", "2F") for a in ("X", "Y")]
    assert wall == pytest.approx(list(e["wall"]), abs=0.01)
    assert (c["A-W"]["X"], c["A-S"]["X"]) == e["X"]
    assert c["A-W"]["site"] == pytest.approx(e["site"][0], abs=0.01)
    assert c["A-S"]["site"] == pytest.approx(e["site"][1], abs=0.01)


# (4) 変更量 ±10%
@pytest.mark.parametrize("k", IDS)
def test_change_limits(built, k):
    p, R, m, c = built[k]
    assert 12690 <= m["X"] <= 15510
    assert 12285 <= m["Y"] <= 15015
    assert 346.44 <= m["floor"] <= 423.42
    for f in ("1F", "2F"):
        pg = p.poly(f)
        bb = sbox(*pg.bounds)
        assert (bb.area - pg.area) / bb.area <= 0.10 + 1e-9


def test_notch_p1_only(built):
    p = built["P1"][0]
    pg = p.poly("1F")
    bb = sbox(*pg.bounds)
    assert (bb.area - pg.area) / 1e6 == pytest.approx(3.33, abs=0.01)
    for k in ("P2", "P3", "P4"):
        assert built[k][2]["notch_1F"] == pytest.approx(0, abs=1e-9)


# (5) LDK の相互共有
def test_ldk_lp():
    lp = M.LDK
    assert lp["shared"] == pytest.approx(2.9085, abs=0.001)
    assert lp["phys_min"] == pytest.approx(35.8715, abs=0.001)
    assert lp["excl"]["L"] == pytest.approx(11.492, abs=0.001)
    assert lp["excl"]["D"] == pytest.approx(6.426, abs=0.001)
    assert lp["excl"]["K"] == pytest.approx(15.045, abs=0.001)


@pytest.mark.parametrize("k", IDS)
def test_ldk_share(built, k):
    p, R, m, c = built[k]
    e = EXPECT[k]
    assert 35.87 <= m["ldk"] <= 36.68
    assert m["ldk"] == pytest.approx(e["ldk"], abs=0.01)
    assert m["k_zone"] == pytest.approx(e["kz"], abs=0.01)
    assert m["ld_excl"] == pytest.approx(e["ldex"], abs=0.01)
    assert m["o_used"] <= 2.655 + 1e-6
    assert m["o_used"] == pytest.approx(e["oused"], abs=0.001)
    kx0, ky0, kx1, ky1 = p.kzone
    assert kx1 - kx0 >= 4600 and ky1 - ky0 >= 3850
    ldk = [r for r in p.rooms if r["floor"] == "1F" and r["role"] == "ldk"]
    assert len(ldk) == 1
    q = sbox(*ldk[0]["rects"][0])
    for (axis, cc, a0, b0, fls) in p.lines:
        if "1F" in fls:
            assert sbox(*M.wall_rect(axis, cc, a0, b0)).intersection(q).area < 1, f"LDK 内に RC 線 {axis} {cc}"
    for w in p.walls:
        if w["floor"] == "1F":
            assert sbox(*M.wall_rect(w["axis"], w["c"], w["a"], w["b"])).intersection(q).area < 1


# (6) 室の要件（REQ の範囲）
@pytest.mark.parametrize("k", IDS)
def test_room_requirements(built, k):
    p = built[k][0]
    by = {}
    for r in p.rooms:
        by.setdefault((r["floor"], r["role"]), []).append(p.area(r))

    def chk(f, role, key, n=1):
        lst = by.get((f, role), [])
        assert len(lst) == n, (f, role, lst)
        lo, hi = M.REQ[key]
        for v in lst:
            assert lo - 1e-6 <= v <= hi + 1e-6, (f, role, v, lo, hi)
    chk("1F", "hall", "hall")
    chk("1F", "bath", "bath")
    chk("1F", "wash", "wash")
    chk("1F", "laundry", "laundry")
    chk("1F", "gym", "gym")
    chk("1F", "battery", "battery")
    chk("1F", "toilet", "toilet")
    chk("2F", "toilet", "toilet")
    chk("2F", "lib", "lib")
    chk("2F", "theater", "theater")
    chk("2F", "ante", "ante")
    chk("2F", "mech", "mech")
    # 寝室: 1F 2 室、2F 4 室
    lo, hi = M.REQ["bed1F"]
    b1 = by[("1F", "bed")]
    assert len(b1) == 2 and all(lo - 1e-6 <= v <= hi + 1e-6 for v in b1), b1
    lo, hi = M.REQ["bed2F"]
    b2 = by[("2F", "bed")]
    assert len(b2) == 4 and all(lo - 1e-6 <= v <= hi + 1e-6 for v in b2), b2
    # 浴室・洗面・ランドリーは 1F だけ
    for role in ("bath", "wash", "laundry"):
        assert ("2F", role) not in by
    # 蓄電室は外壁に接する（外形の外周 ±200 以内）
    bat = [r for r in p.rooms if r["role"] == "battery"][0]
    assert not p.poly("1F").buffer(-300, join_style=2).contains(sbox(*bat["rects"][0]))


# (7) 構造と性能
@pytest.mark.parametrize("k", IDS)
def test_structure_performance(built, k):
    p, R, m, c = built[k]
    for key, v in m["seismic"].items():
        assert v["ecc"] <= 0.13, key
        assert v["wall_rate"] >= 12, key
    assert m["env"]["UA_tb"] < 0.26
    assert m["walk2F"] <= 30000
    for r in p.rooms:
        if r["role"] == "circ":
            for q in r["rects"]:
                assert min(q[2] - q[0], q[3] - q[1]) >= 1100 - 1, (r["name"], q)
    assert m["landing"] >= 1200
    st = [r for r in p.rooms if r["role"] == "stair"]
    assert {r["floor"] for r in st} == {"1F", "2F"}
    q = st[0]["rects"][0]
    assert min(q[2] - q[0], q[3] - q[1]) >= 2500 - 1


# (8) 余剰
@pytest.mark.parametrize("k", IDS)
def test_surplus(built, k):
    m = built[k][2]
    e = EXPECT[k]
    assert m["surplus"]["1F"][0] == pytest.approx(0, abs=1e-6)
    tot = m["surplus"]["2F"][0]
    assert tot == pytest.approx(e["sur2"], abs=0.01)
    units = int(tot // 25)
    assert units == e["units"][0]
    assert tot - 25 * units == pytest.approx(e["units"][1], abs=0.01)


# (9) 生成物（入口スクリプトの実行と冪等）
def test_generated_outputs():
    md = ROOT / "docs" / "study" / "v53_patterns.md"
    cmd = [sys.executable, str(ROOT / "study" / "v53.py")]
    subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, timeout=300)
    first = md.read_bytes()
    subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, timeout=300)
    assert md.read_bytes() == first
    for k in IDS:
        for f in ("1F", "2F"):
            png = ROOT / "docs" / "study" / f"v53_{k}_{f}.png"
            assert png.exists() and png.stat().st_size >= 10_000, png
    txt = first.decode("utf-8")
    for k in IDS:
        assert f"### {k} " in txt
