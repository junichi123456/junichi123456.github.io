"""v9.2 間取りの改訂案（study/layout_v92.py）の試験。仕様の K01〜K20 と書き出し物の一致。"""
import csv
import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "study"))
import layout_v92 as V  # noqa: E402

OUT = ROOT / "study" / "layout_v92"
DATA = ROOT / "data" / "layout_v92"


@pytest.fixture(scope="module")
def D():
    return V.collect(check_disk=False)  # v9.3 が render_log の末尾に足す。ディスク一致は t13


def _ok(D, *ks):
    m = {r[0]: r for r in D["accept"]}
    bad = [m[k] for k in ks if m[k][2] != "合格"]
    assert not bad, bad


def test_t01_params(D):
    _ok(D, "K01")
    assert V.params() == V.DEFAULTS and V.params()["version"] == V.VERSION == "v9.2"


def test_t02_production_data(D):
    _ok(D, "K02")


def test_t03_cases(D):
    _ok(D, "K03")
    V.houses(D["p"])
    h = V.house.House(ROOT)
    assert V.room_area(h) == V.room_area(D["H"]["L0"]) and h.LV is V.L69


def test_t04_areas(D):
    _ok(D, "K04", "K11")


def test_t05_structure_gates(D):
    _ok(D, "K05", "K06")


def test_t06_legal_equipment(D):
    _ok(D, "K07", "K08")
    row = {r[0]: r for r in D["checks"]}["E-08"]
    # 仕様 10.3 への追加規則（z が家具より低いものだけ）。追加しない場合の 4 件は note に残す
    assert row[6] == "PW1-MBR-11（1MB-C1 の背）" and "4 件" in row[8] and "3 件は家具より上" in row[8]


def test_t07_furniture(D):
    _ok(D, "K09")


def test_t08_checks_csv(D):
    _ok(D, "K10")


def test_t09_png(D):
    _ok(D, "K12", "K13", "K14")


def test_t10_text(D):
    _ok(D, "K15")
    b = (OUT / "layout_v92.md").read_bytes()
    assert b == V.build_md(D).encode("utf-8") and b"\r" not in b
    assert V.ADOPTED in b.decode("utf-8")
    assert V.ADOPTED in (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")


def test_t11_outputs(D):
    _ok(D, "K16")
    wt = V.write_targets()
    for d, pre, n in ((OUT, "study/layout_v92/", 12), (DATA, "data/layout_v92/", 2)):
        names = {Path(t).name for t in wt if t.startswith(pre)}
        assert {q.name for q in d.iterdir() if q.is_file()} == names and len(names) == n
    for name, b in D["png"].items():
        assert (OUT / f"{name}.png").read_bytes() == b, name
    for name, (head, rows) in V.csv_tables(D).items():
        assert (OUT / f"{name}.csv").read_bytes() == V.csv_text(head, rows).encode("utf-8"), name
    for c in D["p"]["files"]["json"]:
        assert (DATA / f"{c}.json").read_bytes() == V.case_json(D["p"], c).encode("utf-8"), c


def test_t12_unchanged(D):
    _ok(D, "K17", "K18", "K19")


def test_t13_docs(D, tmp_path):
    _ok(D, "K20")
    import layout_v93 as V93  # v9.3 が末尾に stale_note_v93 を足す
    import layout_v94 as V94  # v9.4 が末尾に stale_note_v94 を足す
    import layout_v95 as V95  # v9.5 が末尾に stale_note_v95 を足す
    for rel, fns in (("docs/kawazanyo_design_brief_v3.md", [lambda f: V.update_brief(f, D)]), ("README.md", [lambda f: V.update_readme(f, D)]),
                     ("dist/render/render_log.json", [V.update_render_log, V93.update_render_log, V94.update_render_log, V95.update_render_log])):
        f = tmp_path / Path(rel).name
        f.write_bytes((ROOT / rel).read_bytes())
        for fn in fns:
            fn(f)
        assert f.read_bytes() == (ROOT / rel).read_bytes(), rel


def test_t14_accept(D):
    assert [r[0] for r in D["accept"]] == [f"K{i:02d}" for i in range(1, 21)]
    _ok(D, *[r[0] for r in D["accept"]])
    rows = list(csv.reader(io.StringIO((OUT / "v92_accept.csv").read_text(encoding="utf-8"))))
    assert rows[0] == V.HEADS["v92_accept"] and rows[1:] == D["accept"]


def test_t15_main_writes_nothing(monkeypatch):
    collect = V.collect
    monkeypatch.setattr(V, "collect", lambda check_disk=True: collect(check_disk=False))
    files = [ROOT / t for t in V.write_targets()]
    before = [f.stat().st_mtime_ns for f in files]
    assert V.main([]) == 0
    assert [f.stat().st_mtime_ns for f in files] == before
