"""v7.9 物干しパイプ 2 本で通路を確保・スロップシンクを乾燥機の横へ（ランドリー L 字の試算の続き）。

    python3 -m pytest tests/test_v79.py -q
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml
from shapely.geometry import box

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import laundry_v78 as L78  # noqa: E402
import laundry_v79 as LV  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "1cde4a835d8d791dc0c21fdb1461bff91ab9eb65fef19dc4883d563f962625cb"
# 着手前（HEAD 799d8ae）の SHA256
SHA = {
    "src/furniture.py": "50cd4e61197ffe970b252d7f9ae88ad942874e50b05222a778a0d0a43397a4d9",
    "src/layout_v61.py": "13f32abfc95a9e60db19fcff9913a7e54e543bdfd572c44447f858bb75d9d9f4",
    "src/layout_v66.py": "8bdb3941a0ba0c639dc259a7e6ce8dab70bc8553592c0245063736988ef1fbda",
    "src/layout_v68.py": "049490bcb94a0a6cf40b6406397fb1fac1f98bbc3cd1dcf9d9fdf6f7ff4707ab",
    "src/layout_v69.py": "0f3493bc4b32936b3988b0c997446182163a19f51513d260273d6439b92d3bbd",
    "src/house.py": "1642c0e50240ccb951d2d97e7cd9110ba8d7c37914d310796c9541f90ea35d53",
    "src/hvac_v75.py": "38862b8da61565c98387e8928f0c97f95b3738d4df8f52cc22ca12f1424e13f7",
    "src/hvac_v76.py": "1f31a20744880ef95542cdf185c56022c6180eccb8a2483437a89c05303a960c",
    "src/hvac_v77.py": "a055bcc6f30b8095cbd571f42da6131db1ad99b001e9259a3c6239704e88e5fd",
    "src/receptacles.py": "8f2b4f29e62f550495484a5ea2ab83927ce57044c3dc65db7ddcf47384976c34",
    "src/lighting.py": "eca0dc8171d89682a79ea4cc5fbc1cbcd3aea3a0fd12e6cae4a5341e3c752e30",
    "docs/hvac_conditions_v77.md": "7729ebc801a1b71db21f426c2dfad3b04a2a81ec504bf450491ec02367cbea99",
    "docs/hvac/v77_cases.csv": "f98bedb08a749e375c0d6f9fa7f740a7ec111855db1cbbf2e8fcbb63cea3d380",
    "docs/hvac_doors_v76.md": "22166d8fc406340f8709d933eba9803b0053941eb21499b9ba5554d43fbc2262",
    "src/laundry_v78.py": "2129338631bd9b6a3ead561841a535684ba734f083d1b08e33a70bbe5a6303e4",
    "tests/test_v78.py": "3d144da1525f2bea1bf3a912c4445536750cebb3c819678b0abde2244495f986",
    "docs/laundry_v78.md": "bbd48453f86731f22bdbae405f9ec70852f3a85c80031f7bc2e81d9bf33b9c80",
    "docs/laundry_v78_plan.png": "41695a76bc02b0bb67957be135015fa4ea0913d27f5070e6843503b354b0303d",
    "docs/laundry_v78_hvac.png": "ca82091842809feceabb461c53de2e4c866ea12c27c1b4c1ebcd104587904668",
    "docs/laundry/v78_checks.csv": "d2f4c1459ba952219cccf20f3f858487d68053a2d37a3a215b56f1ed0dc813cc",
    "docs/laundry/v78_costs.csv": "e03113d4fa94e159cda1baeb7a9f1efbe13890b90b5614bdacd861083e4bad76",
    "docs/laundry/v78_flow.csv": "ca6b4c5a56fe6eb66e66889cd8f84d6b672798718d8d6dda47d1a536ea4ca86f",
    "docs/laundry/v78_geometry.csv": "2eea2daa8dfd9074acf04e01262619639e98026406349b7f7ee6c46d3c4c68df",
    "docs/laundry/v78_hvac.csv": "33526f109073c97566c10fdd6946364416d402c9f93caf7b1db052e77f80bc2e",
    "docs/laundry/v78_impact.csv": "488b361ae5f5d8ff0462dd1696f28155397535684b82ef2f839b8dcaebecdb56",
    "docs/laundry/v78_items.csv": "38e5763485af891bfe365c1eecb3f0fff8287dc74d8875b1dbd2005f96bdb2b3",
    "docs/laundry/v78_moisture.csv": "bbe5a25748f41c1ec0cb88a60ac0d582d982227b76577c29765ec06d150da84a",
    "docs/laundry/v78_sun.csv": "7658ae109fbf5a5c902981faaa42c3a73b283408d690909a1afa467eeb22cd8e",
}
CSV_NAMES = ["options", "items", "checks", "flow", "share", "utilities", "diff", "costs"]


@pytest.fixture(scope="module")
def D():
    return LV.collect()


@pytest.fixture(scope="module")
def Q():
    return LV.params()


def _sha(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def _chk(D, o, d=None):
    return {r["id"]: r for r in D["checks"][(o, d or D["dryer"])]}


def _spec_at_head():
    """着手前（799d8ae）の spec.yaml。git が使えなければ laundry_v79 より前の部分で代替する。"""
    try:
        out = subprocess.run(["git", "show", "799d8ae:rc-building/spec.yaml"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    except Exception:
        out = (ROOT / "spec.yaml").read_text(encoding="utf-8").split("\nlaundry_v79:")[0] + "\n"
    return yaml.safe_load(out)


def _spec():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def test_t01_params(Q):
    for k in ("version", "base", "pipes", "slop_sink", "storage", "cleaning_corner", "counter", "dock", "drain", "supply", "receptacles_move", "flow_points", "checks", "share_options", "costs"):
        assert k in Q
    assert Q["version"] == "v7.9"
    assert set(Q["pipes"]["options"]) == {"2A", "2C", "2N"}


def test_t02_sha_unchanged():
    for rel, sha in SHA.items():
        assert _sha(rel) == sha, rel


def test_t03_production_layout_unchanged():
    h = House(ROOT)
    names = [r.name for r in h.rooms if r.floor == "1F"]
    assert "収納（脱衣）" in names
    lau = [tuple(r.rect) for r in h.rooms if r.floor == "1F" and r.name == "ランドリー"]
    assert lau == [(100, 7200, 5300, 8550)]
    assert _spec()["building"]["layout"] == "v6.9"


def test_t04_items_inside_and_disjoint(D, Q):
    poly = L78.room_polygon(LV.p78view(Q))
    for (o, d), its in D["items"].items():
        rects = [i for i in its if i["id"] in ("L-WM", "L-TD", "L-SS", "L-ST", "L-CT")]
        assert {i["id"] for i in rects} == {"L-WM", "L-TD", "L-SS", "L-ST", "L-CT"}
        for i in rects:
            assert poly.buffer(0.01).contains(box(*i["rect"])), (o, d, i["id"])
        allr = rects + [i for i in its if i["id"] == "L-DK"]
        for a in range(len(allr)):
            for b in range(a + 1, len(allr)):
                ra, rb = allr[a], allr[b]
                if {ra["id"], rb["id"]} == {"L-CT", "L-DK"}:
                    continue
                assert box(*ra["rect"]).intersection(box(*rb["rect"])).area == 0, (ra["id"], rb["id"])
        ss = {i["id"]: i["rect"] for i in its}
        gap = ss["L-SS"][1] - ss["L-TD"][3]
        assert gap == (75 if d == "L2a" else 25)
    for o in LV.OPTIONS:
        for g in LV.garment_rects(Q, o):
            assert poly.buffer(0.01).contains(box(*g))


def test_t05_c8(D, Q):
    for o, exp in (("2A", 750), ("2C", 650), ("2N", 650)):
        assert abs(LV.pass_width(Q, o, "L2a", True) - exp) <= 5, o
    assert abs(LV.pass_width(Q, "2A", "L2a", False) - 1000) <= 5
    assert abs(LV.pass_width(Q, "2A", "L2b", False) - 1005) <= 5
    assert abs(LV.pass_width(Q, "2A", "L2b", True) - 750) <= 5
    assert D["decision"]["option"] == "2A"
    assert _chk(D, "2A")["C8"]["status"] == "ok"


def test_t06_checks_2a(D):
    for d in LV.DRYERS:
        c = _chk(D, "2A", d)
        assert [f"C{i}" for i in range(1, 17)] == list(c)
        for cid, r in c.items():
            assert r["status"] == "ok", (d, cid)
        a = d == "L2a"
        assert c["C2"]["value"] == 1000 and c["C4"]["value"] == (775 if a else 725)
        assert c["C5"]["value"] == 2400 and c["C6"]["value"] == 2400 and c["C7"]["value"] == 1150
        assert c["C10"]["value"] == 2 and c["C13"]["value"] == 2400 and c["C14"]["value"] == (75 if a else 25)
        assert c["C15"]["value"] == 350 and c["C16"]["value"] == pytest.approx(1035)


def test_t07_capacity(Q):
    h = LV.hang_capacity(Q, None)
    assert h["capacity"] == pytest.approx(9.6)
    assert LV.s_min(Q) == pytest.approx(0.52, abs=1e-9)
    assert LV.choose_share(Q) == pytest.approx(0.60)
    assert LV.hang_capacity(Q, 0.60)["kg_hang"] == pytest.approx(8.0)
    assert LV.hang_capacity(Q, 0.35)["kg_hang"] == pytest.approx(13.0) and 13.0 > h["capacity"]
    assert LV.hang_capacity(Q, 0.50)["kg_hang"] == pytest.approx(10.0) and 10.0 > h["capacity"]


def _ref78():
    d = {}
    for r in csv.DictReader(open(ROOT / "docs" / "laundry" / "v78_moisture.csv", encoding="utf-8")):
        if r["条件"] == "v77" and r["ケース"] == "S2" and r["乾燥機"] == "L2a" and r["合併"] == "あり":
            d[r["季節"]] = r
    return d


def test_t08_moisture(D):
    sh = {round(r["share"], 4): r for r in D["share"]}
    ref = _ref78()
    assert len(ref) == 3
    jp = {"winter": "冬", "mid": "中間", "summer": "夏"}
    r25 = sh[0.25]
    for x, j in jp.items():
        assert round(r25[f"T_L_{x}"], 2) == pytest.approx(float(ref[j]["T_L ℃"]), abs=1e-6)
        assert round(r25[f"T_run_{x}"], 2) == pytest.approx(float(ref[j]["T_run ℃"]), abs=1e-6)
        assert round(r25[f"L_{x}"], 2) == pytest.approx(float(ref[j]["除湿機 L/洗濯日"]), abs=1e-6)
        assert round(r25[f"kwh_{x}"], 1) == pytest.approx(float(ref[j]["除湿機 kWh/年"]), abs=1e-6)
    r60 = sh[0.6]
    assert r60["L_winter"] == pytest.approx(0.47, abs=0.01) and r60["L_mid"] == pytest.approx(1.36, abs=0.01) and r60["L_summer"] == pytest.approx(1.17, abs=0.01)
    assert r60["kwh_dh"] == pytest.approx(85.4, abs=0.1)
    assert r60["T_run_summer"] == pytest.approx(27.96, abs=0.01)


def test_t09_energy(D):
    sh = {round(r["share"], 4): r for r in D["share"]}
    r = sh[0.6]
    assert r["d_e"] == pytest.approx(191.6, abs=0.2) and r["d_dh"] == pytest.approx(-280.0, abs=0.2)
    assert r["d_kwh"] == pytest.approx(-88.4, abs=0.3)
    assert r["d_yen"] == pytest.approx(r["d_kwh"] * 35, abs=1)


def test_t10_hvac_same(D):
    h = D["hvac"]
    assert round(h["T_w"], 2) == pytest.approx(17.35, abs=0.01) and round(h["T_s"], 2) == pytest.approx(26.23, abs=0.01)
    assert h["T_w"] == pytest.approx(h["ref_w"], abs=0.005) and h["T_s"] == pytest.approx(h["ref_s"], abs=0.005)


def test_t11_flow(D):
    A = {(r["segment"], r["loaded"]): r["dist"] for r in D["flow"]["2A"]}
    N = {(r["segment"], r["loaded"]): r["dist"] for r in D["flow"]["2N"]}
    assert len([r for r in D["flow"]["2A"] if not r["loaded"]]) == 10
    assert all(v is not None for v in A.values())
    assert A[("R1→乾燥機", True)] == A[("R1→乾燥機", False)] == pytest.approx(3800, abs=50)
    assert A[("乾燥機→スロップシンク", True)] == pytest.approx(800, abs=50)
    assert N[("R1→乾燥機", True)] > A[("R1→乾燥機", True)]


def test_t12_sun(D):
    exp = {10: 659, 20: 349, 30: 0, 40: 0}
    for s in D["sun"]:
        assert s["overlap"] == pytest.approx(exp[s["alt"]], abs=1)


def test_t13_drain(Q):
    assert LV._poly_len(Q["drain"]["slop"]) == pytest.approx(1035)
    co = {c[0]: c for c in Q["drain"]["cleanouts_new"]}
    assert tuple(co["CO-8"][1:3]) == (460, 8800) and tuple(co["CO-9"][1:3]) == (3175, 8775)
    s, h = _spec(), _spec_at_head()
    assert [c[0] for c in s["long_life"]["cleanouts"]] == ["CO-2", "CO-3", "CO-4", "CO-5", "CO-6", "CO-7"]
    assert s["long_life"]["branches"] == h["long_life"]["branches"]


def test_t14_receptacles(Q):
    s, h = _spec(), _spec_at_head()
    assert s["receptacles"] == h["receptacles"]
    ids = {r[0] for r in Q["receptacles_move"]}
    t = (ROOT / "docs" / "laundry_v78.md").read_text(encoding="utf-8")
    a3 = [ln for ln in t.split("\n") if ln.startswith("- A.3 設備・電気・照明")][0]
    # v7.8 の A.3 は「PW1-LDY-04 → …、-05 → …」と略記している
    found = set(re.findall(r"(PW1-LDY-0\d|PD1-0\d)", a3))
    found |= {"PW1-LDY-" + m for m in re.findall(r"、-(\d\d) →", a3)}
    assert ids == found == {"PW1-LDY-04", "PW1-LDY-05", "PD1-07", "PD1-08"}


def test_t15_costs(D):
    c = D["costs"]
    assert c["total"] == pytest.approx(17.20, abs=0.05)
    assert c["v78"] == pytest.approx(12.95, abs=0.005)
    assert c["diff"] == pytest.approx(4.25, abs=0.05)


def test_t16_docs():
    d = ROOT / "docs"
    for n in CSV_NAMES:
        assert (d / "laundry" / f"v79_{n}.csv").exists(), n
    for n in ("plan", "options"):
        assert (d / f"laundry_v79_{n}.png").stat().st_size > 10000
    md = (d / "laundry_v79.md").read_text(encoding="utf-8")
    for s in ("推奨は 2A", "通り抜け 750", "スロップシンク", "試算版", "finance 未反映", "stale_note_v79", "±30%", "メーカー見積なし", "K4"):
        assert s in md, s
    br = (d / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    for n in (82, 83, 84, 85):
        assert br.count(f"\n## {n}. ") == 1, n
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v7.9**", "laundry_v79.md", "tests/test_v79.py"):
        assert s in rd, s


def test_t17_deterministic():
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        LV.write(Path(a))
        LV.write(Path(b))
        names = ["laundry_v79.md"] + [f"laundry/v79_{n}.csv" for n in CSV_NAMES]
        for n in names:
            ba, bb = (Path(a) / "docs" / n).read_bytes(), (Path(b) / "docs" / n).read_bytes()
            assert ba == bb, n
            assert ba == (ROOT / "docs" / n).read_bytes(), n
            assert b"\r" not in ba


def test_t18_spec():
    s = _spec()
    assert isinstance(s["laundry_v79"], dict) and s["laundry_v79"]["version"] == "v7.9"
    assert s["laundry_v78"] == _spec_at_head()["laundry_v78"]
    fh3 = next(f for f in s["long_life"]["floor_hatches"] if f[0] == "FH-3")
    assert isinstance(fh3[3], dict)
    assert _find_targets(s)["ランドリー"] == 7.02


def _find_targets(d):
    if isinstance(d, dict):
        if isinstance(d.get("targets_m2"), dict) and "ランドリー" in d["targets_m2"]:
            return d["targets_m2"]
        for v in d.values():
            r = _find_targets(v)
            if r is not None:
                return r
    return None


def test_t19_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v79"] == LV.STALE_V79
    assert d["stale_since"] == "v7.0"
    assert "stale_note_v78" in d


def test_t20_finance_unchanged():
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 26 and a.hexdigest() == FINANCE_SHA
