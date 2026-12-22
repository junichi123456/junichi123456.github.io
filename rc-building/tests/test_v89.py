"""v8.9 室内の簡易 3D 風図（interior_v89）の試験。ネットワークなし。

    python3 -m pytest tests/test_v89.py -q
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
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "finance"))
sys.path.insert(0, str(ROOT / "study"))

_spec = importlib.util.spec_from_file_location("interior_v89_mod", ROOT / "study" / "interior_v89.py")
V = importlib.util.module_from_spec(_spec)
sys.modules["interior_v89_mod"] = V
_spec.loader.exec_module(V)

HEAD = V.HEAD0
FUTURE_SRC = re.compile(r"_v(9\d)\.py$")
FUTURE_KEY = re.compile(r"_v(9\d)$")


@pytest.fixture(scope="module")
def D():
    return V.collect()


def _spec_yaml():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def _ck(D):
    return {c["no"]: c for c in D["checks"]}


def _scn(D, n):
    return D["scn"][n]


def test_t01_params(D):
    p = _spec_yaml()["interior_v89"]
    assert isinstance(p, dict) and p["version"] == "v8.9"
    assert p == V.DEFAULTS and V.params() == V.DEFAULTS
    assert _ck(D)["K01"]["ok"]


def test_t02_existing_src_finance_untouched(D):
    names = subprocess.check_output(["git", "-C", str(ROOT.parent), "ls-tree", "-r", "--name-only", HEAD, "rc-building/src", "rc-building/finance"]).decode().split("\n")
    old = [n[len("rc-building/"):] for n in names if n and "__pycache__" not in n]
    assert len([n for n in old if n.startswith("src/") and n.endswith(".py")]) > 50 and len([n for n in old if n.startswith("finance/")]) >= 26
    for rel in old:
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == hashlib.sha256(_git_show(rel)).hexdigest(), rel
    now = {q.relative_to(ROOT).as_posix() for q in (ROOT / "src").rglob("*.py")}
    extra = now - {n for n in old if n.startswith("src/")}
    assert all(FUTURE_SRC.search(x) for x in extra), extra
    fh = V.finance_hash()
    assert fh[0] == V.FINANCE_SHA and fh[2] == 26
    assert _ck(D)["K17"]["ok"] and _ck(D)["K18"]["ok"]


def test_t03_spec_append_only():
    old = _git_show("spec.yaml").decode("utf-8")
    new = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    assert new.startswith(old)
    tail = new[len(old):]
    keys = re.findall(r"^([A-Za-z0-9_]+):", tail, flags=re.M)
    assert "interior_v89" in keys
    assert all(k == "interior_v89" or FUTURE_KEY.search(k) for k in keys), keys
    old_d = yaml.safe_load(old)
    new_d = _spec_yaml()
    assert {k: v for k, v in new_d.items() if k in old_d} == old_d


def test_t04_pure_functions(D):
    import interior_shell as IS
    h = D["h_ref"]
    p = V.DEFAULTS
    # is_far
    n = (0.0, 1.0, 0.0)
    assert V.is_far(n, V.V88.view_matrix(45, 40)[2]) is True
    assert V.is_far(n, V.V88.view_matrix(225, 40)[2]) is False
    # is_internal: wet のセルでランドリーの 収納（脱衣）側の辺は真、キッチン側の辺は偽。LD の南の辺は偽
    wet = V.cells_of(h, p, "wet_se")
    rects = [e["cell"].rect for e in wet]
    lau = [e for e in wet if e["cell"].name == "ランドリー"][0]
    edges = {(g["ax"], g["k"]): g for g in lau["edges"]}
    g_n, g_s = edges[("x", 8550)], edges[("x", 7200)]
    assert V.is_internal(g_n, V._wall_normal(g_n), rects) is True
    assert V.is_internal(g_s, V._wall_normal(g_s), rects) is False
    ldk = V.cells_of(h, p, "ldk_ne")
    ld = [e for e in ldk if e["cell"].name == "リビング・ダイニング"][0]
    g_ld = [g for g in ld["edges"] if g["ax"] == "x" and g["k"] == 100][0]
    assert V.is_internal(g_ld, V._wall_normal(g_ld), [e["cell"].rect for e in ldk]) is False
    # is_internal_wall
    from shapely.geometry import box
    assert V.is_internal_wall(box(5300, 100, 5500, 7000), [e["cell"].rect for e in ldk]) is False
    assert V.is_internal_wall(box(100, 9650, 3400, 9750), rects) is True
    import furniture
    real = [r for r in furniture.wall_rects(h, "1F") if r.bounds[0] <= 100 and r.bounds[2] >= 3400 and r.bounds[1] >= 9600 and r.bounds[3] <= 9800]
    assert real and all(V.is_internal_wall(r, rects) for r in real)
    # wall_cell_key
    gym = V.cells_of(h, p, "gym_nw")[0]
    ge = [g for g in gym["edges"] if g["ax"] == "y" and g["k"] == 12600][0]
    assert V.wall_cell_key(gym, ge, 700, 2000) == "wall_w5"
    assert V.wall_cell_key(gym, ge, 700, 3200) == "wall_paint"
    assert V.wall_cell_key(gym, ge, 700, 1550) == "floor_rubber"
    mb = V.cells_of(h, p, "master_sw")[0]
    me = [g for g in mb["edges"] if g["ax"] == "y" and g["k"] == 12600][0]
    dk = [(a, b) for (a, b, kd) in me["spans"] if kd == "dark"]
    assert dk and V.wall_cell_key(mb, me, (dk[0][0] + dk[0][1]) / 2, 3500) == "wall_w2"
    ge2 = [g for g in ld["edges"] if g["ax"] == "x" and g["k"] == 100][0]
    assert V.wall_cell_key(ld, ge2, 1800, 3200) == "window"
    gd = [(e, g, o) for e in V.cells_of(h, p, "ldk_sw") for g in e["edges"] for o in g["ops"] if o[4].glass is True and o[4].label == "GD-1"]
    assert gd
    e0, g0, o0 = gd[0]
    assert V.wall_cell_key(e0, g0, (o0[0] + o0[2]) / 2, (o0[1] + o0[3]) / 2) == "glass_door"
    opn = [(e, g, o) for e in IS.wall_plan(h) for g in e["edges"] for o in g["ops"] if getattr(o[4], "operation", "") == "opening"]
    assert opn
    e1, g1, o1 = opn[0]
    assert V.wall_cell_key(e1, g1, (o1[0] + o1[2]) / 2, (o1[1] + o1[3]) / 2) is None
    # 合成の ent: dark の span 0〜3000 に扉 (u 1,000〜1,800、z FL〜FL+2,000)
    op = SimpleNamespace(kind="door", operation="swing", glass=False, label="X")
    ent = dict(cell=SimpleNamespace(fmat="floor_oak"), rp=dict(light="IV1", dark="W3", mode="faces"), z0=1500.0, z1=4300.0)
    g = dict(ax="x", k=0, u0=0, u1=3000, s=1, ops=[(1000, 1500, 1800, 3500, op)], spans=[(0, 3000, "dark")])
    assert V.wall_cell_key(ent, g, 1400, 1500 + 2400) == "wall_paint"
    assert V.wall_cell_key(ent, g, 2400, 3000) == "wall_w3"
    assert V.wall_cell_key(ent, g, 1400, 2500) == "door_oak"
    # colors_of
    c = V.colors_of(h, p)
    assert c["stainless"] == "#B8B8B4" and c["window"] == "#8FB8D8" and c["cut"] == "#2B2B2B"


def test_t05_dims(D):
    ck = _ck(D)
    for k in ("K02", "K03", "K04", "K05", "K06", "K09"):
        assert ck[k]["ok"], (k, ck[k]["value"])
    d = D["dims"]
    assert d["zcheck"]["gym_nw"][1] == 4680 and d["zcheck"]["gym_sw"][1] == 4680
    assert len(d["windows"]) == 11 and abs(d["windows_area"] - 19.135) < 1e-6
    th = [r for r in d["rooms"] if r["room"] == "シアター"][0]
    assert abs(th["area"] - 22.4675) < 1e-9
    assert abs(d["widths"]["ldk_ne"][0] - 8.5560) < 5e-5 and abs(d["widths"]["gym_nw"][0] - 7.5837) < 5e-5 and abs(d["widths"]["theater_n"][0] - 5.8277) < 5e-5


def test_t06_colors_share(D):
    ck = _ck(D)
    assert ck["K07"]["ok"] and ck["K08"]["ok"], (ck["K07"]["value"], ck["K08"]["value"])
    import interior_shell as IS
    h = D["h_ref"]
    wp = IS.wall_plan(h)
    wt = IS.wall_color_table(h)
    for k, (e, r) in enumerate(zip(wp, wt)):
        assert abs(V.wall_share(h, e) - r["share"]) <= 0.002, (e["cell"].name, k)
    for v in V.target_ents(h).values():
        for e in v:
            r = wt[wp.index(e)]
            assert abs(V.wall_share(h, e) - r["share"]) <= 1e-6, e["cell"].name


def test_t07_groups():
    p = V.DEFAULTS
    cols = V._all_colors(p)
    members = [(g, k) for g in p["group_order"] for k in p["groups"][g]]
    for g, k in members:
        b = V.V88._hex(cols[k])
        for s in (0.55, 0.8, 1.0):
            px = (b * s)[None, None, :]
            lab, names = V.classify_groups(px, p)
            got = names[int(lab[0, 0])] if lab[0, 0] >= 0 else None
            if min(b * s) >= 0.97:                 # 白（グループにしない）
                assert got is None, (k, s)
                continue
            assert got == g, (k, s, got)
            # 自分のグループだけに当たる（group_order の後ろのグループにも当たらない）
            hits = []
            for gi, gg in enumerate(names):
                for kk in p["groups"][gg]:
                    bb = V.V88._hex(cols[kk])
                    sc = float((b * s) @ bb) / float(bb @ bb)
                    if np.linalg.norm(b * s - sc * bb) < p["checks"]["resid"] and p["checks"]["s_range"][0] <= sc <= p["checks"]["s_range"][1]:
                        hits.append(gg)
            assert set(hits) == {g}, (k, s, sorted(set(hits)))
    # 白 (1,1,1) はグループにしない。どのメンバーの方向にも近くない色（青）はどのグループでもない。
    # なお仕様 10 章の「(0.5,0.5,0.5) はどのグループでもない」は、4 章の規則（残差 <0.02・s ∈ [0.50,1.06]）では screen・ceramic（ほぼ無彩色・明るい色）の s≈0.52 に当たるため成り立たない（light になる）。規則を優先した。
    lab, names = V.classify_groups(np.array([[[1.0, 1.0, 1.0], [0.2, 0.5, 0.8], [0.5, 0.5, 0.5]]]), p)
    assert lab[0, 0] == -1 and lab[0, 1] == -1
    assert names[int(lab[0, 2])] == "light"


def test_t08_scene_rules(D):
    sw, ne = _scn(D, "ldk_sw")[0], _scn(D, "ldk_ne")[0]
    assert not any(f["key"] == "window" for f in sw) and any(f["key"] == "window" for f in ne)
    assert not any(f["tag"] == "KB-W" for f in ne) and any(f["tag"] == "KB-W" for f in sw)
    wet = _scn(D, "wet_se")[0]
    internal = [f for f in wet if f["group"] == "wall" and f["internal"]]
    outer = [f for f in wet if f["group"] == "wall" and not f["internal"]]
    assert internal and abs(max(float(f["v"][:, 2].max()) for f in internal) - 2700) < 1e-9
    assert abs(max(float(f["v"][:, 2].max()) for f in outer) - 4300) < 1e-9
    f1 = [f for f in _scn(D, "floor1_se")[0] if f["group"] == "wall"]
    assert abs(max(float(f["v"][:, 2].max()) for f in f1) - 2700) < 1e-9
    f2 = _scn(D, "floor2_se")[0]
    assert not any(f["group"] == "floor" and f["tag"] == "床 階段" for f in f2)
    assert any(f["group"] == "stair" for f in f2) and any(f["group"] == "stair" for f in _scn(D, "floor1_se")[0])


def test_t09_png_format(D):
    ck = _ck(D)
    assert ck["K10"]["ok"], ck["K10"]["value"]
    for n in V.PNG_NAMES:
        b = (ROOT / "study" / "interior_v89" / f"v89_{n}.png").read_bytes()
        assert b == D["png"][n], n
        assert b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) > 15000
        assert (int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")) == (1600, 1000)


def test_t10_ratios_bounds_probes(D):
    ck = _ck(D)
    assert ck["K11"]["ok"] and ck["K12"]["ok"] and ck["K13"]["ok"], (ck["K11"]["value"], ck["K13"]["value"])
    assert len(D["probe_res"]) == 25 and all(r["ok"] and r["visible"] for r in D["probe_res"])


def test_t11_docs(D):
    d = ROOT / "study" / "interior_v89"
    for n in V.CSV_NAMES:
        assert (d / f"v89_{n}.csv").stat().st_size > 100
    for n in V.PNG_NAMES:
        assert (d / f"v89_{n}.png").stat().st_size > 15000
    md = (d / "interior_v89.md").read_text(encoding="utf-8")
    for w in ("簡易図", "CG ではない", "平行投影", "旧状態", "stale_note_v89", "天井と手前の壁", "FL+1,200", "【仮定】", "F1", "F2", "CH 2,800", "CH 3,180", "15.86", "27.63", "22.47", "14.405", "18.85", "19.135",
              "finance は変更していない", "study/"):
        assert w in md, w
    for i in range(1, 10):
        assert f"\n## {i}. " in md, i
    assert "\n## 10. " not in md and "\r" not in md
    for ln in md.split("\n"):
        assert not re.search(r"(東京|大阪|京都|横浜|名古屋)", ln)
    assert md == V.build_md(D)
    with open(d / "v89_sources.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == V.SOURCES_HEAD and all(len(r) == 17 for r in rows)
    assert sum(1 for r in rows[1:] if r[0] == "室") == 10 and sum(1 for r in rows[1:] if r[0] == "窓") == 11
    assert {r[1] for r in rows[1:] if r[0] == "仮定"} >= {"F1", "F2"}
    assert any(r[0] == "該当なし" and "ベランダ" in r[2] for r in rows[1:])
    assert any(r[0] == "扉" and r[15].startswith("いいえ（扉なし）") for r in rows[1:])
    with open(d / "v89_checks.csv", encoding="utf-8", newline="") as fh:
        ch = list(csv.reader(fh))
    assert [r[0] for r in ch[1:]] == [f"K{i:02d}" for i in range(1, 19)] and all(r[4] == "合格" for r in ch[1:])
    for n in V.CSV_NAMES:
        assert b"\r" not in (d / f"v89_{n}.csv").read_bytes()
    assert _ck(D)["K14"]["ok"]


def test_t12_brief(D):
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    new = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", old)]
    N = max(heads) + 1
    assert N == 94
    title = V.BRIEF_TITLE
    assert new.count(f"\n## {N}. {title}") == 1 and new.startswith(old.rstrip("\n"))
    assert len(re.findall(r"\n## \d+\. " + re.escape(title), new)) == 1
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


def _load_mod(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


def test_t13_readme_render_log(D, monkeypatch):
    import best_plan_v84 as B84
    import pv_carport_v81 as P
    import pv_plan_v82 as Q
    import pv_walkway_v80 as W
    import surplus_v86 as S86
    import swr_discount_v85 as S85
    H87 = _load_mod("hist_mc_v87_mod_for89", "study/hist_mc_v87.py")
    P88 = _load_mod("preview3d_v88_mod_for89", "study/preview3d_v88.py")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.9**", "- `study/interior_v89/interior_v89.md`", "python3 study/interior_v89.py --write", "python3 -m pytest tests/test_v89.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.8**") < rd.index("**v8.9**")
    mods = ((W, "**v8.0**"), (P, "**v8.1**"), (Q, "**v8.2**"), (B84, "**v8.4**"), (S85, "**v8.5**"), (S86, "**v8.6**"), (H87, "**v8.7**"), (P88, "**v8.8**"))
    paras = {mod: next(ln for ln in rd.split("\n") if ln.startswith(tag)) for mod, tag in mods}
    for mod, para in paras.items():       # 重い collect を避け、各版の README の段落をそのまま使って配置の規則だけを確かめる
        monkeypatch.setattr(mod, "readme_text", (lambda para_: (lambda D_: para_))(para))
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "README.md"
        shutil.copy(ROOT / "README.md", f)
        for mod, _ in mods:
            mod.update_readme(f, None)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        V.update_readme(f, D)
        V.update_readme(f, D)
        assert f.read_bytes() == (ROOT / "README.md").read_bytes()
        r = Path(t) / "render_log.json"
        shutil.copy(ROOT / "dist" / "render" / "render_log.json", r)
        for mod, _ in mods:
            mod.update_render_log(r)
        V.update_render_log(r)
        import furniture_v90 as F90  # v9.0 が末尾に stale_note_v90 を足す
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
    d = json.loads((ROOT / "dist" / "render" / "render_log.json").read_text(encoding="utf-8"))
    assert d["stale_note_v89"] == V.STALE_V89 and d["stale_since"] == "v7.0"
    d = {k: v for k, v in d.items() if not re.fullmatch(r"stale_note_v9\d", k)}
    assert list(d)[-1] == "stale_note_v89"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k != "stale_note_v89"} == o
    assert list(d)[:-1] == list(o)


def test_t14_deterministic(D):
    names = ["interior_v89.md"] + [f"v89_{n}.csv" for n in V.CSV_NAMES] + [f"v89_{n}.png" for n in V.PNG_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            V.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "study" / "interior_v89" / n).read_bytes(), (Path(b) / "study" / "interior_v89" / n).read_bytes()
            assert ba == bb == (ROOT / "study" / "interior_v89" / n).read_bytes(), n
            if not n.endswith(".png"):
                assert b"\r" not in ba, n
        for n in ("docs/kawazanyo_design_brief_v3.md", "README.md"):
            assert (Path(a) / n).read_bytes() == (Path(b) / n).read_bytes() == (ROOT / n).read_bytes(), n
        rl = "dist/render/render_log.json"     # 後続の版の stale_note が末尾に来ても通るよう、キーの順は問わず内容で比べる
        assert (Path(a) / rl).read_bytes() == (Path(b) / rl).read_bytes()
        assert json.loads((Path(a) / rl).read_text(encoding="utf-8")) == json.loads((ROOT / rl).read_text(encoding="utf-8"))
        made = sorted(q.relative_to(a).as_posix() for q in Path(a).rglob("*") if q.is_file())
        assert sorted(V.write_targets()) == made
    assert all(D["same"].values()) and _ck(D)["K15"]["ok"] and _ck(D)["K16"]["ok"]


def test_t15_all_checks_existing_unchanged(D):
    assert len(D["checks"]) == 18 and all(c["ok"] for c in D["checks"]), [c["no"] for c in D["checks"] if not c["ok"]]
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", "HEAD", "--", "rc-building/finance"]).decode().split()
    assert not ch
    ch = subprocess.check_output(["git", "-C", str(ROOT.parent), "diff", "--name-only", "--diff-filter=MDRT", HEAD, "--", "rc-building/src"]).decode().split()
    assert not ch
