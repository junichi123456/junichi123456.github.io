"""v7.0 各室のコンセントを標準（内線規程 JEAC 8001 資料 3605-10 の推奨個数）の 2.5 倍に。

    python3 -m pytest tests/test_v70.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path

import pytest
from shapely.geometry import Point, box as sb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import furniture as FN  # noqa: E402
import history_v65 as H65  # noqa: E402
import history_v66 as H66  # noqa: E402
import history_v68 as H68  # noqa: E402
import history_v69 as H69  # noqa: E402
import house_legal as HL  # noqa: E402
import lifeline_sim as LS  # noqa: E402
import lighting as LT  # noqa: E402
import receptacle_sheets as RS  # noqa: E402
import receptacles as RC  # noqa: E402
import wiring as WR  # noqa: E402
from export import tables  # noqa: E402
from house import House  # noqa: E402

FINANCE_SHA = "513f3d1a01bd38a19865c7958906559be7efb4b8cb963b0cfe8f98495444ae5b"

# A.3 の数量表（階, 室, 区分, 標準, 個数）
A3 = [("1F", "リビング・ダイニング", "居室（広さ別）", 5, 13), ("1F", "キッチン", "台所", 6, 15), ("1F", "ランドリー", "洗面・脱衣所", 2, 5),
      ("1F", "洗面・脱衣", "洗面・脱衣所", 2, 5), ("1F", "玄関ホール", "玄関", 1, 3), ("1F", "廊下（中央）", "廊下", 1, 3), ("1F", "廊下（北）", "廊下", 1, 3),
      ("1F", "ジム", "居室（広さ別）", 9, 23), ("1F", "廊下（東）", "廊下", 1, 3), ("1F", "トイレ（手洗い付）", "トイレ（便座は専用に分離）", 1, 3),
      ("1F", "主寝室", "居室（広さ別）", 5, 13),
      ("2F", "図書室", "居室（広さ別）", 6, 15), ("2F", "廊下（西）", "廊下", 1, 3), ("2F", "機械室", "廊下に準ずる（保守用）", 1, 3), ("2F", "廊下（北西）", "廊下", 1, 3),
      ("2F", "居室B", "居室（広さ別）", 3, 8), ("2F", "居室C", "居室（広さ別）", 3, 8), ("2F", "居室A", "居室（広さ別）", 3, 8), ("2F", "ホール（2F）", "廊下", 1, 3),
      ("2F", "廊下（北）", "廊下", 1, 3), ("2F", "廊下（東）", "廊下", 1, 3), ("2F", "トイレ（手洗い付）", "トイレ（便座は専用に分離）", 1, 3),
      ("2F", "居室D", "居室（広さ別）", 5, 13), ("2F", "シアター", "居室（広さ別）", 7, 18)]


@pytest.fixture(scope="module")
def h():
    return House(ROOT)


@pytest.fixture(scope="module")
def legal(h):
    return HL.checks(h)


def mutated(mod):
    """spec を deepcopy した House に mod(items_dict) を適用して返す。"""
    h2 = House(ROOT)
    h2.spec = copy.deepcopy(h2.spec)
    mod({i["id"]: i for i in h2.spec["receptacles"]["items"]})
    return h2


def test_01_std_table(h):
    st = RC.std_table(h)
    assert [(r["floor"], r["room"], r["cls"], r["std"], r["n"]) for r in st] == A3
    assert sum(r["std"] for r in st) == 68 and sum(r["n"] for r in st) == 180
    assert sum(r["n"] for r in st if r["floor"] == "1F") == 89 and sum(r["n"] for r in st if r["floor"] == "2F") == 91
    assert sum(2 * r["n"] for r in st) == 360
    assert all(r["n"] == math.ceil(2.5 * r["std"]) for r in st)
    names = {(r["floor"], r["room"]) for r in st}
    for f, n in (("1F", "浴室"), ("1F", "収納（脱衣）"), ("1F", "PS・DS"), ("1F", "階段"), ("2F", "階段"), ("1F", "式台"), ("1F", "玄関土間"),
                 ("2F", "前室（音響ロック）"), ("2F", "機材収納（シアター）"), ("2F", "廊下（中央）"), ("1F", "収納（PS 東）")):
        assert (f, n) not in names, (f, n)
    assert next(r for r in st if r["room"] == "ジム")["std"] == 9 and next(r for r in st if r["room"] == "シアター")["std"] == 7
    assert len([r for r in st if r["room"] == "玄関ホール"]) == 1


def test_02_items(h):
    its = RC.items(h)
    ids = [i["id"] for i in its]
    assert len(its) == 180 and len(set(ids)) == 180
    codes = h.spec["receptacles"]["codes"]
    import re
    cnt = Counter()
    for i in its:
        assert re.fullmatch(rf"PW{i['floor'][0]}-{codes[i['room']]}-\d\d", i["id"]), i["id"]
        assert any(r.floor == i["floor"] and r.name == i["room"] for r in h.rooms)
        assert i["z"] in (250, 1100, 650) and i["ports"] == 2
        cnt[(i["floor"], i["room"])] += 1
    assert all(cnt[(r["floor"], r["room"])] == r["n"] for r in RC.std_table(h))
    low = [i for i in its if i["z"] == 650 or i.get("mount")]
    assert len(low) == 10 and all(i["room"] == "キッチン" for i in low)
    t = RC.totals(h)
    assert (t["rc"], t["lgs"], t["casework"]) == (118, 52, 10)


def test_03_check(h):
    assert RC.check(h) == []
    def a(d): d["PW1-MBR-01"]["xy"] = [8650, 8850]
    e = RC.check(mutated(a))
    assert any(x.startswith("PW1-MBR-01:") and "軌跡" in x for x in e), e
    def b(d): d["PW1-TLH-03"]["xy"] = [11300, 8550]      # FH-3 [11000,7900,11600,8500] の 50 以内（トイレの床点検口）
    e = RC.check(mutated(b))
    assert any(x.startswith("PW1-TLH-03:") and "点検口" in x for x in e), e
    def c(d): d["PW1-KIT-14"]["xy"] = [100, 4500]
    e = RC.check(mutated(c))
    assert any(x.startswith("PW1-KIT-14:") and "開口" in x for x in e), e
    def d_(d): d["PW1-LDK-13"].update(xy=[2750, 3150], side="N")
    e = RC.check(mutated(d_))
    assert any(x.startswith("PW1-LDK-13:") and "壁" in x for x in e), e


def test_04_anchors_lan(h):
    ad = RC.anchor_dists(h)
    assert len(ad) == 33 and max(ad) <= 150 and all(x <= 1000 for x in ad)
    got = {o["id"]: o["dist"] for o in RC.lan_neighbors(h)}
    exp = {"LAN-A": 50, "LAN-B": 100, "LAN-C": 100, "LAN-D": 0, "LAN-L1": 141, "LAN-T1": 180}
    assert set(got) == set(exp)
    for k, v in exp.items():
        assert abs(got[k] - v) <= 1, (k, got[k])


def test_05_dedicated(h):
    ded = RC.dedicated(h)
    assert len(ded) == 22 and sum(d["circuits"] for d in ded) == 24
    assert sum(1 for d in ded if d["floor"] == "1F") == 12 and sum(1 for d in ded if d["floor"] == "2F") == 10
    gids = {i["id"] for i in RC.items(h)}
    assert not gids & {d["id"] for d in ded}
    for d in ded:
        x, y = d["xy"]
        rs = [r for r in h.rooms if r.floor == d["floor"] and r.name == d["room"] and sb(*r.rect).buffer(1).contains(Point(x, y))]
        assert rs, d["id"]
        for _, poly, _, _ in HL.swing_polys(h, d["floor"]):
            assert not Point(x, y).buffer(50).intersects(poly), d["id"]
    assert sorted(d["id"] for d in ded if d["essential"]) == ["PD1-01", "PD1-04", "PD2-06", "PD2-09"]
    p = h.spec["lifeline"]["power"]
    assert p["essential_loads"] == ["排煙機", "排水ポンプ", "冷蔵庫", "ネットワーク・警備", "各階照明1回路", "HP空調1系統", "HP給湯", "IH 1口"]
    assert p["panels"] == {"main": [5175, 6300], "essential": [4550, 6825]}


def test_06_circuits_cable(h):
    cir = RC.circuits(h)
    assert len(cir) == 28 and sum(1 for c in cir if c["floor"] == "1F") == 14 and sum(1 for c in cir if c["floor"] == "2F") == 14
    assert all(len(c["items"]) <= 8 for c in cir) and sum(len(c["items"]) for c in cir) == 180
    assert [c["id"] for c in cir if c["wet"]] == ["C1-03", "C1-04", "C1-05", "C1-06", "C1-12", "C2-09"]
    assert all((c["breaker"] == "ELB 20A 15mA") == c["wet"] for c in cir)
    by = {i["id"]: i["circuit"] for i in RC.items(h)}
    for c in cir:
        assert all(by[i] == c["id"] for i in c["items"]), c["id"]
    t = RC.totals(h)
    assert t["home_m"] == pytest.approx(330.2, abs=0.5) and t["chain_m"] == pytest.approx(372.5, abs=0.5) and t["cable_m"] == pytest.approx(702.8, abs=0.5)
    cb = RC.cable(h)
    assert t["vd_max_id"] == "C1-14" and t["vd_max"] == pytest.approx(3.11, abs=0.02) and all(c["vd_v"] <= 3.5 for c in cb)
    assert max(cb, key=lambda c: c["total_m"])["id"] == "C1-14" and max(c["total_m"] for c in cb) == pytest.approx(32.6, abs=0.1)
    assert RC.cost(h)["total"] == pytest.approx(1_827_200) and RC.cost(h)["std_circuits"] == 20


def test_07_load_standby(h):
    assert LS.contract_info()["kva"] == 12
    a = LS.simulate("S66", LS.context(house=h))
    assert abs(a["costs"]["total"] - 565545.77) < 0.01 and abs(a["annual"]["demand"] - 19302.5) < 0.1
    ev = RC.load_eval(h)
    assert ev["installed_va"] == 27000 and ev["std_va"] == 10200 and ev["standby_w"] == 0 and ev["kva"] == 12


def test_08_legal(h, legal):
    rows = legal[0]
    c = Counter(r["result"] for r in rows)
    assert len(rows) == 162 and c["不適合"] == 0 and c["適合"] == 113 and c["要確認"] == 45 and c["対象外"] == 4
    last = rows[-4:]
    assert [r["item"] for r in last] == ["コンセントの数量（v7.0 標準×2.5）", "コンセントの配置の干渉（v7.0）", "水回り・台所のコンセント（接地・漏電遮断）", "分電盤・回路・電力契約（v7.0）"]
    assert [r["result"] for r in last] == ["適合", "適合", "適合", "要確認"]
    r9 = HL.checks(H69.house())[0]
    assert len(r9) == 158 and Counter(x["result"] for x in r9)["適合"] == 110 and Counter(x["result"] for x in r9)["要確認"] == 44
    assert not any("（v7.0）" in x["item"] for x in r9)
    assert len(HL.checks(H68.house())[0]) == 157


def sheet_stats(sh):
    S = sh.S
    circ = [e for e in sh.msp if e.dxftype() == "CIRCLE" and e.dxf.layer == "E-RCPT" and abs(e.dxf.radius - 0.8 * S) < 0.01]
    sq = [e for e in sh.msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "E-RCPT-D" and e.closed]
    return len(circ), len(sq)


def test_09_sheets(h):
    from test_wifi import _sheet_layout_ok
    from test_site_integrated import paper_boxes, INNER, TITLE
    s8, s9, s10 = RS.plan_sheet(h, "1F", "E-08"), RS.plan_sheet(h, "2F", "E-09"), RS.schedule_sheet(h, "E-10")
    _sheet_layout_ok(s10)
    for s in (s8, s9):       # 平面図の下地（A-03 と同じ建具・階段）には枠外の線がある（E-04 も同じ）ので、文字だけを検査する
        tx = [(e.dxf.text, b) for e, ly, b in paper_boxes(s) if e.dxftype() == "TEXT"]
        for t, b in tx:
            assert b[0] >= INNER[0] - 0.01 and b[1] >= INNER[1] - 0.01 and b[2] <= INNER[2] + 0.01 and b[3] <= INNER[3] + 0.01, t
            assert not (b[2] > TITLE[0] and b[0] < TITLE[2] and b[3] > TITLE[1] and b[1] < TITLE[3]), t
        mine = [(t, b) for t, b in tx if b[0] >= 280 or b[3] < 25]     # 側板・脚注（下地の室名・建具記号どうしの重なりは A-03 と同じなので除く）
        for i in range(len(mine)):
            for j in range(i + 1, len(mine)):
                a, b = mine[i][1], mine[j][1]
                assert not (min(a[2], b[2]) - max(a[0], b[0]) > 0.3 and min(a[3], b[3]) - max(a[1], b[1]) > 0.3), (mine[i][0], mine[j][0])
    idx = json.loads((ROOT / "dist" / "index.json").read_text(encoding="utf-8"))
    nums = [s["number"] for s in idx["sheets"]]
    assert nums[-3:] == ["E-08", "E-09", "E-10"]
    for n in ("E-08", "E-09", "E-10"):
        assert (ROOT / "dist" / "dxf" / f"{n}.dxf").exists() and (ROOT / "dist" / "png" / f"{n}.png").exists()


def test_10_csv(h):
    tabs, _ = tables.build_tables(h)
    head, rows = tabs["コンセント"]
    assert head == ["区分", "ID", "階", "室", "面", "x_mm", "y_mm", "高さmm", "口数", "定格", "回路", "取付", "備考"]
    assert len(rows) == 202 and sum(1 for r in rows if r[0] == "一般") == 180 and sum(1 for r in rows if r[0] == "専用") == 22
    assert (ROOT / "dist" / "export" / "csv" / "receptacles.csv").exists()


def test_11_deterministic(h, tmp_path):
    from test_export import _norm_dxf
    for f in (RC.std_table, RC.circuits, RC.cable, RC.check):
        assert f(h) == f(h)
    shas = []
    for k in range(2):
        sh = RS.plan_sheet(h, "1F", "E-08")
        sh.save(tmp_path / f"E-08_{k}.dxf")
        shas.append(hashlib.sha256(_norm_dxf((tmp_path / f"E-08_{k}.dxf").read_text(encoding="utf-8", errors="replace")).encode()).hexdigest())
    assert shas[0] == shas[1]


def test_12_unchanged(h, tmp_path):
    fs = sorted(p for p in (ROOT / "finance").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    a = hashlib.sha256()
    for p in fs:
        a.update(p.relative_to(ROOT).as_posix().encode())
        a.update(hashlib.sha256(p.read_bytes()).digest())
    assert len(fs) == 18 and a.hexdigest() == FINANCE_SHA
    assert h.layout_tag == "v6.9" and h.spec["building"]["layout"] == "v6.9" and h.spec["receptacles"]["version"] == "v7.0"
    assert WR.lan_total(h) == 19
    its = FN.items(h)
    assert len(its) == 61 and FN.check(h, its) == []
    lns = LT.lines(h, its)
    assert len(lns) == 37 and len(LT.downlights(h, its, lns)) == 19
    import house_sheets as hs
    from test_export import _norm_dxf
    base = json.loads((ROOT / "tests" / "baseline_dxf_normalized.json").read_text())
    sh = hs.floor_plan(h, "1F", "A-03")
    sh.save(tmp_path / "A-03.dxf")
    assert hashlib.sha256(_norm_dxf((tmp_path / "A-03.dxf").read_text(encoding="utf-8", errors="replace")).encode()).hexdigest() == base["dist/dxf/A-03.dxf"]
    for hh in (H65.house(), H66.house(), H68.house(), H69.house()):       # 凍結文脈には v7.0 のコンセントがない
        assert "receptacles" not in hh.spec


def test_13_docs():
    assert "## 76." in (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "v7.0" in rd and "コンセント" in rd and "receptacles.py" in rd
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_since"] == "v7.0" and d["prev_stale_since"] == "v6.9" and "stale_note_v70" in d
