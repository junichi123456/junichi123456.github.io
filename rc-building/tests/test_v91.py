"""v9.1 カーポート屋根の天面をほぼ全面 PV に（pv_full_v91）の試験。ネットワークなし。

    python3 -m pytest tests/test_v91.py -q
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "finance"))
sys.path.insert(0, str(ROOT / "study"))


def _load_mod(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


V = _load_mod("pv_full_v91_mod", "study/pv_full_v91.py")
HEAD = V.HEAD0
OUT = ROOT / "study" / "pv_full_v91"
BRIEF = "docs/kawazanyo_design_brief_v3.md"
RLOG = "dist/render/render_log.json"


@pytest.fixture(scope="module")
def D():
    return V.collect()


def _git(*a):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), *a])


def _git_show(path):
    return _git("show", f"{HEAD}:rc-building/{path}")


def _ok(D, *nos):
    m = {c["no"]: c for c in D["checks"]}
    bad = [m[n] for n in nos if not m[n]["ok"]]
    assert not bad, bad


def test_t01_params(D):
    sp = yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))
    p = sp["pv_full_v91"]
    assert isinstance(p, dict) and p["version"] == "v9.1" and p == V.DEFAULTS == V.params()
    _ok(D, "K01", "K02")


def test_t02_existing_src_finance_untouched(D):
    names = _git("ls-tree", "-r", "--name-only", HEAD, "rc-building/src", "rc-building/finance").decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n and "__pycache__" not in n]
    assert len([n for n in old if n.startswith("finance/")]) >= 26
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    assert not now - set(old)
    fh = V.finance_hash()
    assert fh[0] == V.FINANCE_SHA and fh[2] == 26
    _ok(D, "K19", "K20")


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    cur = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert cur.startswith(old)
    later = cur.index("\nlayout_v92:") + 1 if "\nlayout_v92:" in cur else len(cur)  # v9.2 が末尾に足す分は数えない
    keys = re.findall(r"^([A-Za-z0-9_]+):", cur[len(old):later], flags=re.M)
    assert keys == ["pv_full_v91"]


def test_t04_interference(D):
    h, p = D["h"], D["p"]
    far = [20000, -9295, 21000, -6595]
    assert V.interferes(h, p, far)["interferes"] is False and V.roof_c6(h, p, far)["notch"] is None
    assert V.interferes(h, p, h.spec["battery"]["pad"])["interferes"] is True
    _ok(D, "K03")


def test_t05_move_and_L(D):
    assert D["ob1"]["dy"] == 2250 and D["clr"]["g2"] == pytest.approx(1000.0, abs=1e-6)
    _ok(D, "K04", "K05")


def test_t06_panels(D):
    assert D["maxn"][0] == 6 and not D["maxn"][1]
    _ok(D, "K06")


def test_t07_compare_posts(D):
    _ok(D, "K07")


def test_t08_econ(D):
    assert D["econ"]["selfcheck"] and D["econ"]["d81_unchanged"]
    _ok(D, "K08", "K09", "K10")


def test_t09_png(D):
    _ok(D, "K11", "K15", "K17")
    for n in V.PNG_NAMES:
        assert (OUT / f"v91_{n}.png").read_bytes() == D["png"][n], n


def test_t10_pixels(D):
    _ok(D, "K12", "K13", "K14")


def test_t11_docs(D):
    md = (OUT / "pv_full_v91.md").read_text(encoding="utf-8")
    assert md == V.build_md(D) and "\r" not in md
    for w in ("簡易図", "CG ではない", "旧状態", "stale_note_v91", "太い L 字", "干渉", "2,250", "600", "1,008", "75.70", "53.48", "31 枚", "12.71", "−35.14", "未計算",
              "finance は変更していない", "study/", "【仮定】"):
        assert w in md, w
    assert [int(x) for x in re.findall(r"^## (\d+)\. ", md, flags=re.M)] == list(range(1, 11))
    assert not re.search(r"(東京|大阪|京都|横浜|名古屋)", md)
    for name, (head, rows) in V.csv_tables(D).items():
        b = (OUT / f"v91_{name}.csv").read_bytes()
        assert b == V.csv_text(head, rows).encode("utf-8") and b"\r" not in b, name
    with open(OUT / "v91_checks.csv", encoding="utf-8", newline="") as fh:
        ch = list(csv.reader(fh))
    assert [r[0] for r in ch[1:]] == [f"K{i:02d}" for i in range(1, 21)] and all(r[4] == "合格" for r in ch[1:])
    _ok(D, "K16")


def test_t12_brief(D):
    old = _git_show(BRIEF).decode("utf-8")
    new = (ROOT / BRIEF).read_text(encoding="utf-8")
    N = max(int(h) for h in re.findall(r"\n## (\d+)\. ", old)) + 1
    assert N == 96
    title = V.BRIEF_TITLE
    assert new.count(f"\n## {N}. {title}") == 1 and new.startswith(old.rstrip("\n"))
    assert V.brief_n(old) == N
    for k in range(1, 7):
        assert f"### {N}.{k} " in new
    j = new.find(f"\n## {N + 1}. ")
    real = new if j < 0 else new[:j].rstrip("\n") + "\n"
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.md"
        f.write_text(old.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
        V.update_brief(f, D)
        a = f.read_bytes()
        V.update_brief(f, D)
        assert f.read_bytes() == a and a == real.encode("utf-8")
        g = Path(t) / "b2.md"
        g.write_text(old.rstrip("\n") + f"\n\n## {N}. {title}\n\nOLD\n\n## {N + 1}. 次\n\n続き\n", encoding="utf-8", newline="\n")
        V.update_brief(g, D)
        t2 = g.read_text(encoding="utf-8")
        assert t2.count(f"\n## {N}. ") == 1 and "OLD" not in t2 and t2.endswith(f"## {N + 1}. 次\n\n続き\n")


def test_t13_readme_render_log(D, monkeypatch):
    import best_plan_v84 as B84
    import pv_carport_v81 as P
    import pv_plan_v82 as Q
    import pv_walkway_v80 as W
    import surplus_v86 as S86
    import swr_discount_v85 as S85
    H87 = _load_mod("hist_mc_v87_mod_for91", "study/hist_mc_v87.py")
    P88 = _load_mod("preview3d_v88_mod_for91", "study/preview3d_v88.py")
    I89 = _load_mod("interior_v89_mod_for91", "study/interior_v89.py")
    F90 = _load_mod("furniture_v90_mod_for91", "study/furniture_v90.py")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v9.1**", "- `study/pv_full_v91/pv_full_v91.md`", "python3 study/pv_full_v91.py --write", "python3 -m pytest tests/test_v91.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v9.0**") < rd.index("**v9.1**")
    mods = ((W, "**v8.0**"), (P, "**v8.1**"), (Q, "**v8.2**"), (B84, "**v8.4**"), (S85, "**v8.5**"), (S86, "**v8.6**"), (H87, "**v8.7**"), (P88, "**v8.8**"), (I89, "**v8.9**"), (F90, "**v9.0**"))
    paras = {mod: next(ln for ln in rd.split("\n") if ln.startswith(tag)) for mod, tag in mods}
    for mod, para in paras.items():       # 重い collect を避け、各版の README の段落をそのまま使って配置の規則だけを確かめる
        monkeypatch.setattr(mod, "readme_text", (lambda para_: (lambda D_: para_))(para))
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        for mod, _ in mods:
            mod.update_readme(f, None)
        V.update_readme(f, D)
        V.update_readme(f, D)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / RLOG, r)
        for mod, _ in mods:
            mod.update_render_log(r)
        V.update_render_log(r)
        import layout_v92 as V92  # v9.2 が末尾に stale_note_v92 を足す
        V92.update_render_log(r)
        import layout_v93 as V93  # v9.3 が末尾に stale_note_v93 を足す
        V93.update_render_log(r)
        import layout_v94 as V94  # v9.4 が末尾に stale_note_v94 を足す
        V94.update_render_log(r)
        import layout_v95 as V95  # v9.5 が末尾に stale_note_v95 を足す
        V95.update_render_log(r)
        assert r.read_bytes() == (ROOT / RLOG).read_bytes()
    d = json.loads((ROOT / RLOG).read_text(encoding="utf-8"))
    assert d["stale_note_v91"] == V.STALE_V91 and d["stale_since"] == "v7.0"
    later = lambda k: (m := re.fullmatch(r"stale_note_v(\d\d)", k)) is not None and int(m.group(1)) > 91  # noqa: E731
    assert [k for k in d if not later(k)][-1] == "stale_note_v91"
    o = json.loads(_git_show(RLOG).decode("utf-8"))
    assert {k: v for k, v in d.items() if k != "stale_note_v91" and not later(k)} == o


def test_t14_deterministic(D):
    names = [t for t in V.write_targets() if t.startswith("study/pv_full_v91/")]
    assert len(names) == 13
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / BRIEF, Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / RLOG, Path(t) / "dist" / "render")
            V.write(Path(t), D)
        for n in names + [BRIEF, "README.md"]:
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        assert (Path(a) / RLOG).read_bytes() == (Path(b) / RLOG).read_bytes()
        assert json.loads((Path(a) / RLOG).read_text(encoding="utf-8")) == json.loads((ROOT / RLOG).read_text(encoding="utf-8"))
        made = sorted(q.relative_to(a).as_posix() for q in Path(a).rglob("*") if q.is_file())
        assert sorted(V.write_targets()) == made


def test_t15_all_checks(D):
    assert len(D["checks"]) == 20 and all(c["ok"] for c in D["checks"]), [c["no"] for c in D["checks"] if not c["ok"]]
    assert not _git("diff", "--name-only", "HEAD", "--", "rc-building/finance").split()
    assert not _git("diff", "--name-only", "--diff-filter=MDRT", HEAD, "--", "rc-building/src").split()
