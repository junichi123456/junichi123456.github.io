"""v9.4 ジム北のふかし壁の撤去（study/layout_v94.py）の試験。仕様の K01〜K13 と書き出し物の一致。"""
import csv
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "study"))
import layout_v94 as N  # noqa: E402


@pytest.fixture(scope="module")
def D():
    return N.collect(check_disk=False)  # v9.5 が render_log の末尾に足す。ディスク一致は t04


def test_t01_accept(D):
    assert [r[0] for r in D["accept"]] == [f"K{i:02d}" for i in range(1, 14)]
    bad = [r for r in D["accept"] if r[2] != "合格"]
    assert not bad, bad


def test_t02_gym_furring_removed(D):
    h, h93 = D["H"]["new"], D["H"]["L1r"]
    assert h.gym.rect == (8300, 100, 12600, 7000) and h93.gym.rect == (8300, 100, 12600, 6525)
    assert not [w for w in h.walls if w.floor == "1F" and w.axis == "x" and w.c == 6575 and w.b > 8300]
    assert not N.band_hits(D["p"], D["H"])


def test_t03_outputs(D):
    for n, b in D["png"].items():
        assert (N.OUT / f"{n}.png").read_bytes() == b, n
    for n, (head, rows) in N.csv_tables(D).items():
        assert (N.OUT / f"{n}.csv").read_bytes() == N.csv_text(head, rows).encode("utf-8"), n
    assert (N.OUT / "layout_v94.md").read_bytes() == N.build_md(D).encode("utf-8")
    assert (N.DATA / "L1g.json").read_bytes() == N.case_json(D["p"]).encode("utf-8")
    for d, pre in ((N.OUT, "study/layout_v94/"), (N.DATA, "data/layout_v94/")):
        assert {q.name for q in d.iterdir()} == {Path(t).name for t in N.write_targets() if t.startswith(pre)}
    rows = list(csv.reader(io.StringIO((N.OUT / "v94_accept.csv").read_text(encoding="utf-8"))))
    assert rows[1:] == D["accept"]


def test_t04_render_log():
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert [k for k in d if k != "stale_note_v95"][-1] == "stale_note_v94" and d["stale_note_v94"] == N.STALE_V94  # v9.5 が末尾に足す


def test_t05_main_writes_nothing(monkeypatch):
    collect = N.collect
    monkeypatch.setattr(N, "collect", lambda check_disk=True: collect(check_disk=False))
    files = [ROOT / t for t in N.write_targets()]
    before = [f.stat().st_mtime_ns for f in files]
    assert N.main([]) == 0
    assert [f.stat().st_mtime_ns for f in files] == before
