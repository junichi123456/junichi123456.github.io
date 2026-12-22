"""v8.8 簡易な 3D 風の図（preview3d_v88）の試験。ネットワークなし。

    python3 -m pytest tests/test_v88.py -q
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "finance"))

_spec = importlib.util.spec_from_file_location("preview3d_v88_mod", ROOT / "study" / "preview3d_v88.py")
V = importlib.util.module_from_spec(_spec)
sys.modules["preview3d_v88_mod"] = V
_spec.loader.exec_module(V)

HEAD = V.HEAD0
FUTURE_SRC = re.compile(r"_v(89|9\d)\.py$")
FUTURE_KEY = re.compile(r"_v(89|9\d)$")


@pytest.fixture(scope="module")
def D():
    return V.collect()


def _spec_yaml():
    return yaml.safe_load(open(ROOT / "spec.yaml", encoding="utf-8"))


def _git_show(path):
    return subprocess.check_output(["git", "-C", str(ROOT.parent), "show", f"{HEAD}:rc-building/{path}"])


def _ck(D):
    return {c["no"]: c for c in D["checks"]}


def test_t01_params(D):
    p = _spec_yaml()["preview3d_v88"]
    assert isinstance(p, dict) and p["version"] == "v8.8"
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
    assert "preview3d_v88" in keys
    assert all(k == "preview3d_v88" or FUTURE_KEY.search(k) for k in keys), keys
    old_d = yaml.safe_load(old)
    new_d = _spec_yaml()
    assert {k: v for k, v in new_d.items() if k in old_d} == old_d


def test_t04_pure_functions():
    M = V.view_matrix(180, 5)
    assert np.allclose(M @ M.T, np.eye(3), atol=1e-12) and abs(np.linalg.det(M) - 1) < 1e-12
    assert np.allclose(M[0], [1, 0, 0], atol=1e-12) and np.allclose(M[1], [0, 0.0872, 0.9962], atol=1e-4)
    assert np.allclose(V.view_matrix(135, 30)[0], [0.7071, 0.7071, 0], atol=1e-4)
    for az, el in ((0, 0), (135, 30), (315, 30), (160, 55), (90, 90 - 1e-6)):
        m = V.view_matrix(az, el)
        assert np.allclose(m @ m.T, np.eye(3), atol=1e-9) and abs(np.linalg.det(m) - 1) < 1e-9
    # 単位立方体（mm では 1000）の 8 隅。az 180・el 0 は x→画面 x、z→画面 y、y→奥行き（−y が手前）
    cube = np.array([[x, y, z] for x in (0, 1000) for y in (0, 1000) for z in (0, 1000)], float)
    pr = V.project(cube, V.view_matrix(180, 0))
    assert np.allclose(pr[:, 0], cube[:, 0] / 1000) and np.allclose(pr[:, 1], cube[:, 2] / 1000) and np.allclose(pr[:, 2], -cube[:, 1] / 1000)
    # az 135・el 0: 右 r＝(0.7071, 0.7071, 0)。隅 (1000,1000,0) の画面 x は √2、(1000,0,0) は 0.7071
    p2 = V.project([(1000, 1000, 0), (1000, 0, 0)], V.view_matrix(135, 0))
    assert abs(p2[0, 0] - math.sqrt(2)) < 1e-9 and abs(p2[1, 0] - math.sqrt(2) / 2) < 1e-9
    p = V.DEFAULTS
    L = V.sun_vec(p)
    assert abs(np.linalg.norm(L) - 1) < 1e-12
    assert abs(V.shade(L, L, p) - 1.0) < 1e-12
    perp = np.cross(L, [0, 0, 1])
    assert abs(V.shade(perp, L, p) - 0.55) < 1e-12 and abs(V.shade(-L, L, p) - 0.55) < 1e-12
    import house
    h = house.House(ROOT)
    assert abs(V.z_under(h, p, -10445) - 2950) < 1e-9 and abs(V.z_under(h, p, -4345) - 3269.7) < 0.05
    # split_face: 開口 1 つの壁（幅 3000・高さ 2400、開口 [900,2100]×[800,1700]）
    cells = V.split_face(0, 3000, 0, 2400, [900, 2100], [800, 1700], 700)
    assert abs(sum((c[1] - c[0]) * (c[3] - c[2]) for c in cells) - 3000 * 2400) < 1e-6
    op = [c for c in cells if 900 <= (c[0] + c[1]) / 2 <= 2100 and 800 <= (c[2] + c[3]) / 2 <= 1700]
    assert abs(sum((c[1] - c[0]) * (c[3] - c[2]) for c in op) - 1200 * 900) < 1e-6
    assert all(c[1] - c[0] <= 700 + 1e-9 and c[3] - c[2] <= 700 + 1e-9 for c in cells)
    # 境界が必ずセルの辺になる（開口のセルが開口をはみ出さない）
    assert all(not (c[0] < 900 < c[1] or c[0] < 2100 < c[1] or c[2] < 800 < c[3] or c[2] < 1700 < c[3]) for c in cells)


def test_t05_dims(D):
    ck = _ck(D)
    for k in ("K02", "K03", "K04", "K05", "K06", "K07"):
        assert ck[k]["ok"], (k, ck[k]["value"])
    d0, d5 = D["dims"]["C0"], D["dims"]["C5b"]
    assert abs(d0["roof_area_m2"] - 53.68) < 1e-6 and abs(d5["roof_area_m2"] - 84.872) < 1e-6
    assert abs(d0["coverage_pct"] - 48.69) < 0.005 and abs(d5["coverage_pct"] - 55.47) < 0.005
    assert (d0["n_panels"], d5["n_panels"], d5["n_add"]) == (25, 35, 10) and (d0["posts_exist"], d5["posts_exist"], d5["posts_new"]) == (4, 4, 15)
    assert d0["openings_n"] == 16 and abs(d0["open_area_cells_m2"] - d0["open_area_table_m2"]) < 1e-6


def test_t06_painter_and_culling():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    p = V.DEFAULTS
    M = V.view_matrix(180, 0)          # c＝(0,−1,0)。y が小さいほど手前
    sq = lambda x0, x1, z0, z1, y: [(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)]  # noqa: E731
    front = V._face(sq(1000, 3000, 1000, 3000, 0), (0, -1, 0), "gate", solid=False)
    back = V._face(sq(0, 2000, 0, 2000, 1000), (0, -1, 0), "rc", solid=False)
    for order in ([front, back], [back, front]):             # 生成順によらず手前が勝つ
        fig = plt.figure(figsize=(4, 4), dpi=50)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.axis("off")
        ax.set_xlim(0, 4)
        ax.set_ylim(0, 4)
        V.draw(ax, order, M, p)
        fig.canvas.draw()
        img = np.asarray(fig.canvas.buffer_rgba())[..., :3] / 255.0
        plt.close(fig)
        H = img.shape[0]
        px = img[H - 1 - int(1.5 * 50), int(1.5 * 50)]           # (1.5, 1.5) m ＝ 重なりの中央
        cl = V.classify(px[None, None, :], p)
        assert cl["gate"][0, 0] and not cl["neutral"][0, 0]
        px2 = img[H - 1 - int(0.5 * 50), int(0.5 * 50)]           # 奥だけの部分
        assert V.classify(px2[None, None, :], p)["neutral"][0, 0]
    # 背面カリング: 閉じた箱を真上から見ると上面だけ（下面・側面は描かれない）。斜めからは上面＋2 側面
    b = (0, 0, 0, 1000, 1000, 1000)
    for az, el, n in ((0, 90, 1), (135, 45, 3)):
        fig = plt.figure(figsize=(2, 2), dpi=50)
        ax = fig.add_axes([0, 0, 1, 1])
        V.draw(ax, V.box_faces(b, "rc", tile=1e9), V.view_matrix(az, el), p)
        assert len(ax.collections[0].get_paths()) == n
        plt.close(fig)


def test_t07_classify():
    p = V.DEFAULTS
    col = {k: V._hex(v) for k, v in p["colors"].items()}
    for k in ("pv", "pv_add", "glass", "roof", "gate", "ob1", "canopy", "door", "approach"):
        for s in (0.55, 0.8, 1.0):
            px = (col[k] * s)[None, None, :]
            cl = V.classify(px, p)
            hits = [n for n, m in cl.items() if m[0, 0]]
            assert hits == [k], (k, s, hits)
    for k in ("rc", "rc_low", "ground", "pave", "box", "fence", "post"):
        for s in (0.55, 1.0):
            cl = V.classify((col[k] * s)[None, None, :], p)
            assert [n for n, m in cl.items() if m[0, 0]] == ["neutral"], (k, s)
    cl = V.classify(np.array([[[1.0, 1.0, 1.0], [0.5, 0.5, 0.5]]]), p)
    assert cl["white"][0, 0] and not cl["white"][0, 1]
    assert not any(cl[k][0, 1] for k in V.CHROMA_KEYS)


def test_t08_png_format(D):
    ck = _ck(D)
    assert ck["K09"]["ok"], ck["K09"]["value"]
    for n in V.PNG_NAMES:
        b = (ROOT / "study" / "preview3d_v88" / f"v88_{n}.png").read_bytes()
        assert b == D["png"][n], n
        assert b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) > 30000
        w, h = int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
        assert (w, h) == ((1800, 900) if n.startswith("compare") else (1600, 1000))


def test_t09_color_classes_and_diff(D):
    ck = _ck(D)
    assert ck["K10"]["ok"], ck["K10"]["value"]
    assert ck["K11"]["ok"], ck["K11"]["value"]
    for n in ("compare_se", "compare_site"):
        L, R = D["metrics"][n]["boxes"]["L"], D["metrics"][n]["boxes"]["R"]
        assert L["pv_add"] < 1e-4 and R["pv_add"] >= 0.002
        assert 1.25 <= (R["pv"] + R["pv_add"]) / (L["pv"] + L["pv_add"]) <= 1.60
        assert 0.85 <= R["pv"] / L["pv"] <= 1.05


def test_t10_bounds_probes(D):
    ck = _ck(D)
    assert ck["K08"]["ok"] and ck["K12"]["ok"] and ck["K13"]["ok"], (ck["K12"]["value"], ck["K13"]["value"])
    assert len(D["probe_res"]) == 8 and all(r["ok"] and r["visible"] for r in D["probe_res"])
    box = V.box_faces((0, 0, 0, 1000, 1000, 1000), "rc", tile=1e9)
    view = (180, 0)                                              # c＝(0,−1,0): カメラは −y 側
    assert V.visible((500, 2000, 500), view, box) is False        # 箱の向こう側（視線が箱の内側を通る）
    assert V.visible((500, -2000, 500), view, box) is True
    assert V.visible((5000, 2000, 500), view, box) is True       # 箱の横
    assert V.visible((500, 2000, 1500), view, box) is True       # 箱の上


def test_t11_docs(D):
    d = ROOT / "study" / "preview3d_v88"
    for n in V.CSV_NAMES:
        assert (d / f"v88_{n}.csv").stat().st_size > 100
    for n in V.PNG_NAMES:
        assert (d / f"v88_{n}.png").stat().st_size > 30000
    md = (d / "preview3d_v88.md").read_text(encoding="utf-8")
    for w in ("簡易図", "CG ではない", "平行投影", "旧状態", "stale_note_v88", "C0", "C5b", "建蔽率", "55.47%", "GL+8,900", "OB-1", "柱 15 本", "所在不定", "finance は変更していない", "study/"):
        assert w in md, w
    for i in range(1, 10):
        assert f"\n## {i}. " in md, i
    assert "\n## 10. " not in md and "\r" not in md
    for ln in md.split("\n"):
        assert not re.search(r"(東京|大阪|京都|横浜|名古屋)", ln)
    assert md == V.build_md(D)
    with open(d / "v88_sources.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == V.SOURCES_HEAD and all(len(r) == 14 for r in rows)
    assert any("ベランダ" in r[2] and "該当なし" in r[9] and r[11] == "いいえ" for r in rows[1:])
    assert any("ピット" in r[2] and r[11] == "いいえ" for r in rows[1:])
    assert sum(1 for r in rows[1:] if r[0] == "開口") == 16 and sum(1 for r in rows[1:] if r[0] == "C5b" and r[2].startswith("新設の柱")) == 15
    with open(d / "v88_checks.csv", encoding="utf-8", newline="") as fh:
        ch = list(csv.reader(fh))
    assert [r[0] for r in ch[1:]] == [f"K{i:02d}" for i in range(1, 19)] and all(r[4] == "合格" for r in ch[1:])
    for n in V.CSV_NAMES:
        assert b"\r" not in (d / f"v88_{n}.csv").read_bytes()
    # 図の文字（K14）
    assert _ck(D)["K14"]["ok"]
    for n in V.PNG_NAMES:
        t = "\n".join(D["res"][n]["info"]["texts"])
        assert "簡易図（CG ではない）" in t and "旧状態（v7.0）" in t, n
    for n in ("se", "nw", "south", "site"):
        t = "\n".join(D["res"][n]["info"]["texts"])
        assert "GL+8,900" in t and "55.47%" in t, n
    for n in ("compare_se", "compare_site"):
        t = "\n".join(D["res"][n]["info"]["texts"])
        assert "C0" in t and "C5b" in t, n


def test_t12_brief(D):
    old = _git_show("docs/kawazanyo_design_brief_v3.md").decode("utf-8")
    new = (ROOT / "docs" / "kawazanyo_design_brief_v3.md").read_text(encoding="utf-8")
    heads = [int(h) for h in re.findall(r"\n## (\d+)\. ", old)]
    N = max(heads) + 1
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
    H87 = _load_mod("hist_mc_v87_mod_for88", "study/hist_mc_v87.py")
    rd = (ROOT / "README.md").read_text(encoding="utf-8")
    for s in ("**v8.8**", "- `study/preview3d_v88/preview3d_v88.md`", "python3 study/preview3d_v88.py --write", "python3 -m pytest tests/test_v88.py -q"):
        assert sum(1 for ln in rd.split("\n") if ln.startswith(s)) == 1, s
    assert rd.index("**v8.7**") < rd.index("**v8.8**")
    mods = ((W, "**v8.0**"), (P, "**v8.1**"), (Q, "**v8.2**"), (B84, "**v8.4**"), (S85, "**v8.5**"), (S86, "**v8.6**"), (H87, "**v8.7**"))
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
        sys.path.insert(0, str(ROOT / "study"))
        import interior_v89 as V89  # v8.9 が末尾に stale_note_v89 を足す
        V89.update_render_log(r)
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
    assert d["stale_note_v88"] == V.STALE_V88 and d["stale_since"] == "v7.0"
    d = {k: v for k, v in d.items() if not re.fullmatch(r"stale_note_v(89|9\d)", k)}
    assert list(d)[-1] == "stale_note_v88"
    o = json.loads(_git_show("dist/render/render_log.json").decode("utf-8"))
    assert {k: v for k, v in d.items() if k != "stale_note_v88"} == o
    assert list(d)[:-1] == list(o)


def test_t14_deterministic(D):
    names = ["preview3d_v88.md"] + [f"v88_{n}.csv" for n in V.CSV_NAMES] + [f"v88_{n}.png" for n in V.PNG_NAMES]
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for t in (a, b):
            (Path(t) / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "kawazanyo_design_brief_v3.md", Path(t) / "docs")
            shutil.copy(ROOT / "README.md", t)
            (Path(t) / "dist" / "render").mkdir(parents=True)
            shutil.copy(ROOT / "dist" / "render" / "render_log.json", Path(t) / "dist" / "render")
            V.write(Path(t), D)
        for n in names:
            ba, bb = (Path(a) / "study" / "preview3d_v88" / n).read_bytes(), (Path(b) / "study" / "preview3d_v88" / n).read_bytes()
            assert ba == bb == (ROOT / "study" / "preview3d_v88" / n).read_bytes(), n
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
