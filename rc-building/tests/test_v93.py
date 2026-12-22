"""v9.3 ジム付室の撤回（study/layout_v93.py）の試験。仕様の K01〜K14 と書き出し物の一致。"""
import csv
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "study"))
import layout_v93 as W  # noqa: E402


@pytest.fixture(scope="module")
def D():
    return W.collect(check_disk=False)  # v9.4 が render_log の末尾に足す。ディスク一致は t04


def test_t01_accept(D):
    assert [r[0] for r in D["accept"]] == [f"K{i:02d}" for i in range(1, 15)]
    bad = [r for r in D["accept"] if r[2] != "合格"]
    assert not bad, bad


def test_t02_annex_withdrawn(D):
    H = D["H"]
    names = {r.name for r in H["L1r"].rooms}
    assert "ジム（付室）" not in names and "土間収納" in names
    assert W.x3_same(H) and not W.x3_new_openings(H)
    assert W.metrics(D["p"], H)["genkan_clear"] == 1300
    by = {r[0]: r for r in D["checks"]}
    for i in ("F-06", "F-08", "S-07", "E-10"):
        assert by[i][5] == "合格" and by[i][6] != "合格", i


def test_t03_outputs(D):
    for n, b in D["png"].items():
        assert (W.OUT / f"{n}.png").read_bytes() == b, n
    for n, (head, rows) in W.csv_tables(D).items():
        assert (W.OUT / f"{n}.csv").read_bytes() == W.csv_text(head, rows).encode("utf-8"), n
    assert (W.OUT / "layout_v93.md").read_bytes() == W.build_md(D).encode("utf-8")
    assert (W.DATA / "L1r.json").read_bytes() == W.case_json(D["p"]).encode("utf-8")
    for d, pre in ((W.OUT, "study/layout_v93/"), (W.DATA, "data/layout_v93/")):
        assert {q.name for q in d.iterdir()} == {Path(t).name for t in W.write_targets() if t.startswith(pre)}
    rows = list(csv.reader(io.StringIO((W.OUT / "v93_accept.csv").read_text(encoding="utf-8"))))
    assert rows[1:] == D["accept"]


def test_t04_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert [k for k in d if k not in ("stale_note_v94", "stale_note_v95")][-1] == "stale_note_v93" and d["stale_note_v93"] == W.STALE_V93  # v9.4 が末尾に足す


def test_t05_main_writes_nothing(monkeypatch):
    collect = W.collect
    monkeypatch.setattr(W, "collect", lambda check_disk=True: collect(check_disk=False))
    files = [ROOT / t for t in W.write_targets()]
    before = [f.stat().st_mtime_ns for f in files]
    assert W.main([]) == 0
    assert [f.stat().st_mtime_ns for f in files] == before
