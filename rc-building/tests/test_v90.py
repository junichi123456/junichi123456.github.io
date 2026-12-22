"""v9.0 家具・ジム機器・浴槽の配置案（furniture_v90）の試験。ネットワークなし。

    python3 -m pytest tests/test_v90.py -q
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "study"))
import furniture_v90 as F90  # noqa: E402


@pytest.fixture(scope="module")
def D():
    d = F90.collect()
    # v9.1 が spec.yaml の末尾に pv_full_v91 を追記: K19 の値の追記行数は v9.0 の追記分（pv_full_v91 の手前まで）にする
    cur = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    later = cur[cur.index("\npv_full_v91:") + 1:] if "\npv_full_v91:" in cur else ""
    for c in d["checks"]:
        if c["no"] == "K19":
            c["value"] = re.sub(r"追記 (\d+) 行", lambda m: f"追記 {int(m.group(1)) - len(later.splitlines())} 行", c["value"])
    return d


def _ck(D, *nos):
    m = {c["no"]: c for c in D["checks"]}
    return [m[n] for n in nos]


def _ok(D, *nos):
    bad = [c for c in _ck(D, *nos) if not c["ok"]]
    assert not bad, bad


def test_t01(D):
    _ok(D, "K01")
    sp = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    assert sp["furniture_v90"] == F90.DEFAULTS == F90.params()


def test_t02(D):
    _ok(D, "K02")


def test_t03(D):
    _ok(D, "K03")


def test_t04(D):
    _ok(D, "K04")


def test_t05(D):
    _ok(D, "K05")


def test_t06(D):
    _ok(D, "K06", "K07")


def test_t07(D):
    _ok(D, "K08")


def test_t08(D):
    _ok(D, "K09", "K10")


def test_t09(D):
    _ok(D, "K11")
    rows = D["geom_rows"]
    exp = D["p"]["expected"]
    for k, ids in exp.items():
        assert {r[0] for r in rows if r[7] == k} == set(ids)
    assert all(r[7] == "合格" for r in rows if r[0] not in sum(exp.values(), []))


def test_t10(D):
    _ok(D, "K12", "K13", "K14")
    assert set(D["png"]) == set(F90.PNG_NAMES) and all(v[:8] == b"\x89PNG\r\n\x1a\n" for v in D["png"].values())


def test_t11(D):
    _ok(D, "K15")
    out = ROOT / "study" / "furniture_v90"
    md = (out / "furniture_v90.md").read_bytes()
    assert md == F90.build_md(D).encode("utf-8") and b"\r" not in md
    assert md.decode("utf-8").split("\n")[0] == "# 家具・ジム機器・浴槽の配置案（v9.0）"
    for name, (head, rows) in F90.csv_tables(D).items():
        b = (out / f"v90_{name}.csv").read_bytes()
        assert b == F90.csv_text(head, rows).encode("utf-8") and b"\r" not in b and not b.startswith(b"\xef\xbb\xbf")


def test_t12(D):
    _ok(D, "K16")
    out = ROOT / "study" / "furniture_v90"
    names = {Path(t).name for t in F90.write_targets() if t.startswith("study/furniture_v90/")}
    assert {q.name for q in out.iterdir() if q.is_file()} == names and len(names) == 11
    for n in F90.PNG_NAMES:
        assert (out / f"v90_{n}.png").read_bytes() == D["png"][n], n


def test_t13(D):
    _ok(D, "K17", "K18", "K19", "K20")
    rl = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert [k for k in rl if k not in ("stale_note_v91", "stale_note_v92", "stale_note_v93", "stale_note_v94", "stale_note_v95")][-1] == "stale_note_v90" and rl["stale_note_v90"] == F90.STALE_V90  # v9.1 が末尾に足す
    with tempfile.TemporaryDirectory() as t:
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / "dist" / "render" / "render_log.json", r)
        F90.update_render_log(r)
        F90.update_render_log(r)
        import pv_full_v91 as V91  # v9.1 が末尾に stale_note_v91 を足す
        V91.update_render_log(r)
        import layout_v92 as V92  # v9.2 が末尾に stale_note_v92 を足す
        V92.update_render_log(r)
        import layout_v93 as V93  # v9.3 が末尾に stale_note_v93 を足す
        V93.update_render_log(r)
        import layout_v94 as V94  # v9.4 が末尾に stale_note_v94 を足す
        V94.update_render_log(r)
        import layout_v95 as V95  # v9.5 が末尾に stale_note_v95 を足す
        V95.update_render_log(r)
        assert r.read_bytes() == (ROOT / "dist" / "render" / "render_log.json").read_bytes()
        b = Path(t) / "brief.md"
        shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", b)
        F90.update_brief(b, D)
        F90.update_brief(b, D)
        assert b.read_bytes() == (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_bytes()
        assert "\n## 95. " + F90.BRIEF_TITLE in b.read_text(encoding="utf-8")
        rd = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", rd)
        F90.update_readme(rd, D)
        F90.update_readme(rd, D)
        assert rd.read_bytes() == (ROOT / "README.md").read_bytes()
        txt = rd.read_text(encoding="utf-8")
        assert txt.count("**v9.0**") == 1 and sum(1 for ln in txt.split("\n") if ln.startswith("python3 study/furniture_v90.py")) == 1 and sum(1 for ln in txt.split("\n") if ln.startswith("python3 -m pytest tests/test_v90.py")) == 1


def test_t14(D):
    assert len(D["checks"]) == 20 and all(c["ok"] for c in D["checks"]), [c["no"] for c in D["checks"] if not c["ok"]]
    b = (ROOT / "study" / "furniture_v90" / "v90_checks.csv").read_bytes().decode("utf-8")
    rows = list(csv.reader(io.StringIO(b)))
    assert rows[0] == F90.CHECKS_HEAD and len(rows) == 21 and all(r[4] == "合格" for r in rows[1:])
    assert [r[0] for r in rows[1:]] == [f"K{i:02d}" for i in range(1, 21)]
    assert b == F90.csv_text(*F90.csv_tables(D)["checks"])


def test_t15():
    out = ROOT / "study" / "furniture_v90"
    files = [out / n for n in os.listdir(out)] + [ROOT / "README.md", ROOT / "docs" / "kawazanyo_design_brief_v3.md", ROOT / "dist" / "render" / "render_log.json"]
    before = {f: f.stat().st_mtime_ns for f in files}
    assert F90.main([]) == 0
    assert {f: f.stat().st_mtime_ns for f in files} == before
