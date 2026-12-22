"""v9.5 PS 点検扉を収納から独立させる（study/layout_v95.py）の試験。仕様の K01〜K12 と書き出し物の一致。"""
import csv
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "study"))
import layout_v95 as M  # noqa: E402


@pytest.fixture(scope="module")
def D():
    return M.collect()


def test_t01_accept(D):
    assert [r[0] for r in D["accept"]] == [f"K{i:02d}" for i in range(1, 13)]
    bad = [r for r in D["accept"] if r[2] != "合格"]
    assert not bad, bad


def test_t02_ps_door_opens_when_storage_full(D):
    p, H = D["p"], D["H"]
    for fl in M.FLOORS:
        for key in ("A", "B"):
            g = M.ps_geom(H[key], p, fl, M._case_items(p, H, key), p[key.lower()]["header"])
            assert g["arcs"].area > 0 and g["arcs"].intersection(g["goods"]).area < 1, (key, fl)
            assert g["front"].intersection(g["goods"]).area < 1 and g["front"].bounds[2] - g["front"].bounds[0] >= 600, (key, fl)
        old = M.ps_geom(H["v94"], p, fl, M._case_items(p, H, "v94"), None)
        assert old["arcs"].intersection(old["goods"]).area > 1e5, fl      # 現状は収納が満杯だと開かない


def test_t03_outputs(D):
    for n, b in D["png"].items():
        assert (M.OUT / f"{n}.png").read_bytes() == b, n
    for n, (head, rows) in M.csv_tables(D).items():
        assert (M.OUT / f"{n}.csv").read_bytes() == M.csv_text(head, rows).encode("utf-8"), n
    assert (M.OUT / "layout_v95.md").read_bytes() == M.build_md(D).encode("utf-8")
    assert (M.DATA / "L1h.json").read_bytes() == M.case_json(D["p"]).encode("utf-8")
    for d, pre in ((M.OUT, "study/layout_v95/"), (M.DATA, "data/layout_v95/")):
        assert {q.name for q in d.iterdir()} == {Path(t).name for t in M.write_targets() if t.startswith(pre)}
    rows = list(csv.reader(io.StringIO((M.OUT / "v95_accept.csv").read_text(encoding="utf-8"))))
    assert rows[1:] == D["accept"]


def test_t04_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert list(d)[-1] == "stale_note_v95" and d["stale_note_v95"] == M.STALE_V95


def test_t05_main_writes_nothing():
    files = [ROOT / t for t in M.write_targets()]
    before = [f.stat().st_mtime_ns for f in files]
    assert M.main([]) == 0
    assert [f.stat().st_mtime_ns for f in files] == before
