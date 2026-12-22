#!/usr/bin/env python3
"""v9.4 ジム北のふかし壁の撤去（study。本番の間取り・図面・CG・3D・IFC・finance は変更しない）。

    python3 study/layout_v94.py            # 検査して要約を表示（書かない）
    python3 study/layout_v94.py --write    # study/layout_v94/（PNG 2 枚・CSV 3 本・md）・data/layout_v94/L1g.json・ブリーフ 99 章・README・render_log

v9.3 の L1' から 1F ジム北の LGS ふかし（y6,525〜7,000）をやめてジムに含める案。検査・作図は study/layout_v93.py を import して差分だけを持つ。
図は matplotlib の 2D 平面図（CG ではない）。import 時に重い処理・副作用はしない。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _d in (ROOT / "src", ROOT / "study"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import layout_v93 as W  # noqa: E402

from shapely.geometry import box as sbox  # noqa: E402

V, F, HL, L69, V88 = W.V, W.F, W.HL, W.L69, W.V88
_CASE93 = W.case_params

VERSION = "v9.4"
HEAD0 = "4916dee325f20de4f221f353871ef9791a3592d4"
BRIEF_TITLE = "ジム北のふかし壁の撤去（v9.4）"
OUT = ROOT / "study" / "layout_v94"
DATA = ROOT / "data" / "layout_v94"
CSV_NAMES = ["v94_areas", "v94_checks", "v94_accept"]
PNG_NAMES = ["v94_1F", "v94_2F"]

_DEFAULTS_YAML = r"""layout_v94:   # v9.4 ジム北のふかし壁の撤去（試算。本番 v6.9 は不変）。study/layout_v94.py が読む。元は layout_v93 の L1'
  version: v9.4
  title: ジム北のふかし壁の撤去（v9.4）
  base: layout_v93 の L1'
  removed_part: [1F, x, 6575, 8300]                    # LGS t100「ジム | ふかし（Y3 側 375。設備）」
  gym_rect: [8300, 100, 12600, 7000]                   # v9.3 は y6,525 まで
  band: [8300, 6525, 12600, 7000]                      # 撤去する帯（LGS 100＋空隙 375）
  mirror: [8400, 6940, 11200, 7000]                    # 鏡 J-M1 を新しい北の壁面へ
  receptacles: {PW1-GYM-20: [12450, 7000], PW1-GYM-21: [12000, 7000]}
  expected:
    gym_m2: 29.67
    coverage_add_1F: 1.6125
    judge_count: {合格: 27, 注意: 8, 要変更: 2, 参考: 4}
  png:
    titles: {v94_1F: 1階 平面図（改訂案 v9.4：ジム北のふかし壁を撤去）, v94_2F: 2階 平面図（改訂案 v9.4：2F は v9.3 と同じ）}
    marker: [1F, 11900, 6750]
    probes:      # [図の名前, 階の点 x, y, 期待の色キー]
      - [v94_1F, 11500, 6750, changed]
      - [v94_1F, 10000, 7100, rc]
      - [v94_1F, 7400, 1800, changed]
      - [v94_2F, 6000, 4925, rc]
  brief_chapter: 99
"""
DEFAULTS = yaml.safe_load(_DEFAULTS_YAML)["layout_v94"]
STALE_V94 = ("v9.4: 1F ジム北のふかし壁を撤去した改訂案（layout_v94）は study の平面図（matplotlib の 2D。CG ではない）とケースのデータ（data/layout_v94）。"
             "本番の間取り（layout_v69・house.py）・家具・図面・内装 CG・3D・CG・IFC は旧状態のまま再生成していない")
CHANGE = ("⑪", "1F ジム北のふかし壁を撤去しジムに含める")


# ------------------------------------------------------------------ ケース
def params(spec=None) -> dict:
    if spec is None:
        spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    return spec["layout_v94"]


def case_params(p) -> dict:
    """v9.3 の case_params の L1 から、ふかしの LGS を除きジムを広げた写し。p は v9.4 の params。"""
    q = copy.deepcopy(_CASE93(W.params()))
    c = q["cases"]["L1"]
    kind = [r for r in L69.ROOMS if (r[1], r[0]) == ("1F", "ジム")][0]
    c["rooms_drop"] = list(c.get("rooms_drop", [])) + [["1F", "ジム"]]
    c["rooms_add"] = c["rooms_add"] + [["ジム", "1F", list(p["gym_rect"]), kind[3], kind[4]]]
    c["parts_drop"] = c["parts_drop"] + [list(p["removed_part"])]
    c.setdefault("furniture", {}).setdefault("rect", {})["J-M1"] = list(p["mirror"])
    q["expected"] = copy.deepcopy(q["expected"])
    return q


def _house(p):
    q = case_params(p)
    h = V._case_house(q, "L1")
    for it in h.spec["receptacles"]["items"]:      # このケースの House の写しだけを書き換える
        if it["id"] in p["receptacles"]:
            it["xy"] = list(p["receptacles"][it["id"]])
    return h


def houses(p) -> dict:
    H = W.houses(W.params())                        # L0・L1（v9.2）・L1r（v9.3）
    H["new"] = _house(p)
    return H


@contextlib.contextmanager
def _patched(p):
    """layout_v93 の検査・作図を v9.4 のケースで動かす。抜けると元に戻す。"""
    old_case, old_changes = W.case_params, list(V.CHANGES)
    W.case_params = lambda _p93: case_params(p)
    V.CHANGES.append(CHANGE)
    try:
        yield
    finally:
        W.case_params = old_case
        V.CHANGES[:] = old_changes


def _p93(p) -> dict:
    """v9.3 の関数に渡す params（期待面積のジムと図の題・点検点だけ差し替え）。"""
    q = copy.deepcopy(W.params())
    q["expected"]["areas"]["1F/ジム"] = p["expected"]["gym_m2"]
    q["png"] = dict(titles={k.replace("v94", "v93"): v for k, v in p["png"]["titles"].items()},
                    probes=[[n.replace("v94", "v93"), x, y, c] for n, x, y, c in p["png"]["probes"]])
    return q


def _hs(H):
    return {"L0": H["L0"], "L1": H["L1"], "L1r": H["new"]}


def band_hits(p, H) -> list:
    """撤去する帯にある RC 壁・機器・スリーブ・立て管の登録。"""
    h = H["new"]
    band = sbox(*p["band"])
    inner = sbox(p["band"][0] + 1, p["band"][1] + 1, p["band"][2] - 1, p["band"][3] - 1)
    hit = [f"RC {r}" for r, _ in V._wall_polys(h, "1F", True) if sbox(*r).intersection(inner).area > 1]
    hit += [f"機器 {n}" for n, r, *_x in h.equipment if sbox(*r).intersection(inner).area > 1]
    mr = h.spec["mech_rooms"]
    for x in mr["sleeves"]:                        # 壁・2F スラブの貫通（位置は [x, y]。ピットの long_life.sleeves は床下なので対象外）
        if band.buffer(1).contains(sbox(x[2][0] - 1, x[2][1] - 1, x[2][0] + 1, x[2][1] + 1)):
            hit.append(x[0])
    for x in h.spec["long_life"]["ps"] + mr["slab_openings"] + mr["equipment"]:
        r = x[3] if x[0].startswith("MC-") else x[2]
        if sbox(*r).intersection(inner).area > 1:
            hit.append(x[0])
    return hit


def v93_rows() -> dict:
    rows = list(csv.reader((W.OUT / "v93_checks.csv").open(encoding="utf-8")))[1:]
    return {r[0]: (r[4], r[5]) for r in rows}


def checks(p, H) -> list:
    with _patched(p):
        rows = W.checks(_p93(p), _hs(H))
    prev = v93_rows()
    h93, h = H["L1r"], H["new"]
    for r in rows:
        r[6] = prev.get(r[0], ("", "—"))[1]
        if r[0] == "A-01":
            c, c93 = V.coverage(h, "1F"), V.coverage(h93, "1F")
            r[3], r[4] = f"v9.3 + 空隙 {p['expected']['coverage_add_1F']}m²", f"{c:.4f}m²"
            r[5] = "合格" if abs(c - c93 - p["expected"]["coverage_add_1F"]) <= 1e-6 else "要変更"
    hit = band_hits(p, H)
    gym = V.room_area(h)[("1F", "ジム")]

    def add(i, item, required, value, judge, note=""):
        rows.append([i, "ジム北", item, required, value, judge, "—", note])

    add("G-01", "撤去する帯の RC・機器・スリーブ", "登録なし", "・".join(hit) or "なし", "合格" if not hit else "要変更")
    add("G-02", "鏡と北面コンセント 2 個", "新しい壁面 y7,000 へ", "J-M1・PW1-GYM-20/21 を移設", "注意", "RC の室内面に付くため打込み配管か露出配線の確認が要る")
    add("G-03", "Y3 側の遮音層", "参考", "LGS（D-50）＋空気層 375 がなくなり RC t200 のみ", "注意", "隣は廊下（東）とトイレ。性能は未計算")
    add("G-04", "ジムの面積目標（17 畳＝27.63m²）", "参考", f"{gym:.4f}m²（{gym / 1.62:.1f}畳）", "参考", "本番化のとき目標値の更新が要る")
    return rows


def area_rows(p, H) -> list:
    base = W.area_rows(W.params(), {k: H[k] for k in ("L0", "L1", "L1r")})
    new = V.area_rows(case_params(p), {"L0": H["L0"], "L1": H["new"], "L2": None})
    return base + [["v9.4", *r[1:]] for r in new if r[0] == "L1"]


def render(p, H):
    out, infos = {}, {}
    with _patched(p):
        p93 = _p93(p)
        old_fig = W.fig_params

        def fig(_p):
            q = old_fig(_p)
            q["png"]["markers"][CHANGE[0]] = list(p["png"]["marker"])
            return q

        W.fig_params = fig
        try:
            with V88._render_ctx() as plt, W._changes():
                for name in PNG_NAMES:
                    fg, info = W._figure(p93, _hs(H), name.replace("v94", "v93"))
                    for t in fg.axes[1].texts:
                        if t.get_text().startswith("L1'＝"):
                            new = "v9.4＝v9.3 からジム北のふかし壁を撤去（本番への反映は別の版）"
                            info["texts"][info["texts"].index(t.get_text())] = new
                            t.set_text(new)
                    out[name] = V88.render_png(fg)
                    infos[name] = info
                    plt.close(fg)
        finally:
            W.fig_params = old_fig
    return out, infos


def case_json(p) -> str:
    obj = json.loads(V.case_json(case_params(p), "L1"))
    obj["case"] = "v9.4"
    obj["label"] = "改訂案 v9.4（ジム北のふかし壁の撤去）"
    obj["receptacles_moved_to"] = p["receptacles"]
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


# ------------------------------------------------------------------ 受入
HEADS = {"v94_areas": V.HEADS["v92_areas"],
         "v94_checks": ["id", "category", "item", "required", "value", "judge", "v93_judge", "note"],
         "v94_accept": V.HEADS["v92_accept"]}


def csv_tables(D) -> dict:
    return {n: (HEADS[n], D[n.split("_")[1]]) for n in CSV_NAMES}


def csv_text(head, rows):
    return V.csv_text(head, rows)


def existing_unchanged():
    try:
        a = V._git("diff", "--name-only", HEAD0, "--", "rc-building/src", "rc-building/finance").split()
        b = [x for x in V._git("diff", "--name-only", HEAD0, "--", "rc-building/dist").split() if x != "rc-building/dist/render/render_log.json"]
        c = [x for x in V._git("diff", "--name-only", HEAD0, "--", "rc-building/docs").split()
             if x not in ("rc-building/docs/kawazanyo_design_brief_v3.md", "rc-building/docs/best_plan/v84_sources.csv")]
        d = V._git("diff", "--name-only", "--diff-filter=MDRT", HEAD0, "--", "rc-building/study", "rc-building/data").split()
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    bad = a + b + c + d
    return not bad, "src・finance・dist（render_log 以外）・study・data・docs（ブリーフと v84_sources 以外）の差分なし" if not bad else f"差分 {bad[:4]}"


def spec_append_only():
    try:
        old = V._git("show", f"{HEAD0}:rc-building/spec.yaml")
    except Exception:  # noqa: BLE001
        return True, "git なし（検査を省略）"
    cur = (ROOT / "spec.yaml").read_text(encoding="utf-8")
    rest = cur[len(old):]
    ok = cur.startswith(old) and (rest.startswith("layout_v94:") or rest.startswith("\nlayout_v94:"))
    return ok, "HEAD0 の spec.yaml の後ろに layout_v94 を追記" if ok else "追記が layout_v94 でない"


def write_targets() -> list:
    return ["study/layout_v94/layout_v94.md"] + [f"study/layout_v94/{n}.png" for n in PNG_NAMES] + [f"study/layout_v94/{n}.csv" for n in CSV_NAMES] + \
        ["data/layout_v94/L1g.json", "docs/kawazanyo_design_brief_v3.md", "README.md", "dist/render/render_log.json"]


def _docs_ok(D, check_disk):
    bad = []
    written = (OUT / "layout_v94.md").exists()
    with tempfile.TemporaryDirectory() as t:
        for rel, fn in (("docs/kawazanyo_design_brief_v3.md", lambda f: update_brief(f, D)), ("README.md", lambda f: update_readme(f, D)),
                        ("dist/render/render_log.json", update_render_log)):
            f = Path(t) / Path(rel).name
            shutil.copy(ROOT / rel, f)
            fn(f)
            a = f.read_bytes()
            fn(f)
            if f.read_bytes() != a:
                bad.append(f"{rel} が冪等でない")
            if check_disk and written and a != (ROOT / rel).read_bytes():
                bad.append(f"{rel} が update の結果と違う")
            txt = a.decode("utf-8")
            if rel.endswith(".json"):
                d = json.loads(txt)
                if d.get("stale_note_v94") != STALE_V94 or list(d)[-1] != "stale_note_v94":
                    bad.append("render_log の末尾")
            elif rel == "README.md":
                if sum(1 for ln in txt.split("\n") if ln.startswith("**v9.4**")) != 1:
                    bad.append("README")
            elif txt.count(f"\n## {DEFAULTS['brief_chapter']}. {BRIEF_TITLE}") != 1:
                bad.append("ブリーフの章")
    return not bad, "ブリーフ 99 章・README・render_log 末尾が冪等" if not bad else "・".join(bad)


def _count(D):
    out = {k: 0 for k in ("合格", "注意", "要変更", "参考")}
    for r in D["checks"]:
        out[r[5]] += 1
    return out


def accept_rows(D, check_disk=True) -> list:
    p, H = D["p"], D["H"]
    h0, h93, h = H["L0"], H["L1r"], H["new"]
    q93, q = _CASE93(W.params()), case_params(p)
    rows = []

    def add(k, item, ok, detail):
        rows.append([k, item, "合格" if ok else "不合格", detail])

    add("K01", "パラメータ", params() == DEFAULTS and p["version"] == VERSION, "spec.yaml の layout_v94＝DEFAULTS・version v9.4")
    m93, m = V.case_module(q93, "L1"), V.case_module(q, "L1")
    gone = sorted(repr(x[:4]) for x in m93.PARTS if x not in m.PARTS)
    rooms = {r for r in set(m93.ROOMS) ^ set(m.ROOMS)}
    add("K02", "v9.3 との差分", gone == [repr(tuple(p["removed_part"]))] and len(m.PARTS) == len(m93.PARTS) - 1 and {(r[1], r[0]) for r in rooms} == {("1F", "ジム")}
        and m.OPENINGS == m93.OPENINGS and m.RC_LINES == m93.RC_LINES, "LGS 1 本の撤去とジムの矩形")
    hit = band_hits(p, H)
    add("K03", "撤去する帯の登録", not hit, "・".join(hit) or "RC 壁・機器・スリーブ・立て管なし")
    a, a93 = V.room_area(h), V.room_area(h93)
    band_w = p["gym_rect"][2] - p["gym_rect"][0]
    add("K04", "面積", abs(a[("1F", "ジム")] - p["expected"]["gym_m2"]) < 1e-6 and set(a) == set(a93)
        and all(abs(a[k] - a93[k]) < 1e-6 for k in a if k != ("1F", "ジム")),
        f"ジム {a93[('1F', 'ジム')]:.4f} → {a[('1F', 'ジム')]:.4f}（幅 {band_w}）")
    s0, s1 = HL.summary(h0), HL.summary(h)
    add("K05", "被覆面積・延べ・建築面積", abs(V.coverage(h, "1F") - V.coverage(h93, "1F") - p["expected"]["coverage_add_1F"]) <= 1e-6
        and abs(V.coverage(h, "2F") - V.coverage(h93, "2F")) <= 1e-6 and abs(s0["total"] - s1["total"]) < 1e-6 and abs(s0["building_area"] - s1["building_area"]) < 1e-6,
        f"1F +{p['expected']['coverage_add_1F']}・延べ {s1['total']:.2f}")
    wq, e = HL.wall_quantity(h), V._ecc(h)
    add("K06", "壁量・偏心率", wq == HL.wall_quantity(h93) and e == V._ecc(h93), f"{V._qtext(wq)}／{V._etext(e)}")
    it = lambda hh, pp: {i.id: (i.room, tuple(float(v) for v in i.rect)) for i in V.items_case(hh, pp, "L1")}  # noqa: E731
    i93, i94 = it(h93, q93), it(h, q)
    moved = sorted(k for k in set(i93) | set(i94) if i93.get(k) != i94.get(k))
    errs = [F.check(x, V.items_case(x, y, "L1")) for x, y in ((h93, q93), (h, q))]
    add("K07", "家具", moved == ["J-M1"] and errs[0] == errs[1], f"移動 {'・'.join(moved)}・干渉 {len(errs[1])} 件（v9.3 と同じ）")
    by = {r[0]: r for r in D["checks"]}
    rec, rec93 = V.receptacles_moved(q, h), V.receptacles_moved(q93, h93)
    add("K08", "コンセント", rec == rec93, f"壁から外れる {len(rec)} 個（v9.3 と同じ）・E-05 {by['E-05'][5]}")
    cnt = _count(D)
    add("K09", "検査の判定", cnt == p["expected"]["judge_count"], f"{len(D['checks'])} 行・" + "・".join(f"{k} {v}" for k, v in cnt.items()))
    png2, _ = render(p, H)
    facts = {n: V.png_facts(D["png"][n], D["info"][n]["probes"]) for n in PNG_NAMES}
    probe_ok = all(f["got"] == [c for _, c in D["info"][n]["probes"]] for n, f in facts.items())
    add("K10", "PNG の形式・決定性・プローブ", png2 == D["png"] and all((f["w"], f["h"]) == (2200, 1600) for f in facts.values()) and probe_ok,
        f"2 枚 2200×1600・2 回の描画が一致・プローブ {sum(len(D['info'][n]['probes']) for n in PNG_NAMES)} 点")
    gen = lambda: [csv_text(HEADS["v94_areas"], area_rows(p, H)), csv_text(HEADS["v94_checks"], checks(p, H)), case_json(p), build_md(D)]  # noqa: E731
    g1 = gen()
    add("K11", "CSV・JSON・md", g1 == gen() and not any("\r" in s for s in g1), "2 回の生成が一致・CR なし")
    o1, d1 = existing_unchanged()
    o2, d2 = spec_append_only()
    add("K12", "既存の不変・spec.yaml 追記のみ", o1 and o2, f"{d1}／{d2}")
    add("K13", "文書", *_docs_ok(D, check_disk))
    return rows


def collect(check_disk=True) -> dict:
    p = params()
    H = houses(p)
    D = dict(p=p, H=H)
    D["areas"] = area_rows(p, H)
    D["checks"] = checks(p, H)
    D["png"], D["info"] = render(p, H)
    D["accept"] = accept_rows(D, check_disk)
    return D


# ------------------------------------------------------------------ 文書
WHAT = ("正体は 1F ジム北の「設備ふかし」: LGS t100（y6,525〜6,625）と Y3 の RC 南面までの空隙 375（y6,625〜7,000）、長さ 4,300。"
        "ジムを 17 畳に合わせて余った分を LGS ふかしにしたもの。RC 耐力壁・PS・DS・配管・ダクトの登録はない。")


def build_md(D) -> str:
    cnt = _count(D)
    L = [f"# {BRIEF_TITLE}", "",
         "> 試算（study）。図は matplotlib の 2D 平面図（CG ではない）。本番の間取り・家具・図面・3D・CG・IFC・finance は変更していない。", "",
         "## 1. 依頼と回答", "",
         "依頼（施主・原文）: 「ジムのY3付近にある隙間のような壁はなんでしょうか？不要なら撤去してください」", "",
         WHAT, "", "非構造の余白なので撤去し、ジムに含めた。", ""]
    L += W._tab(["項目", "v9.3", "v9.4"], [
        ["ジムの内法", "4,300×6,425＝27.63m²", "4,300×6,900＝29.67m²（＋2.04）"],
        ["Y3 側", "LGS＋空隙 375＋RC t200", "RC t200（仕上げ）"],
        ["鏡 J-M1・北面コンセント 2 個", "ふかしの面 y6,525", "壁面 y7,000"],
        ["ジム機器・他の室・開口・RC", "—", "不変"],
    ])
    L += ["", "## 2. 確認事項", "",
          "- 鏡とコンセントが RC の室内面に付く。打込みのボックス・配管にするか、露出配線にするかの確認。",
          "- Y3 側の LGS（D-50）と空気層がなくなる。隣は廊下（東）とトイレ。遮音の性能は未計算。",
          "- 北壁際のダンベルラックは動かしていない（背後に 375 が空く）。北へ寄せられる。",
          "- 本番化のとき、ジムの面積目標（27.63m²±0.1 畳）の更新が要る。", "",
          "## 3. 検査", "",
          f"{len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "（全行は `v94_checks.csv`）。", ""]
    L += W._tab(["ID", "項目", "値", "判定", "備考"], [[r[0], r[2], r[4], r[5], r[7]] for r in D["checks"] if r[5] != "合格"])
    L += ["", "## 4. 図", "", "![1F](v94_1F.png)", "", "![2F](v94_2F.png)", "",
          "成果物: `study/layout_v94.py`、`study/layout_v94/`、`data/layout_v94/L1g.json`、`spec.yaml` の `layout_v94`、`tests/test_v94.py`、ブリーフ 99 章、README。"]
    return "\n".join(L) + "\n"


def brief_text(D, N=99) -> str:
    cnt = _count(D)
    L = [f"## {N}. {BRIEF_TITLE}", "",
         "- 施主「ジムのY3付近にある隙間のような壁はなんでしょうか？不要なら撤去してください」。",
         f"- {WHAT}",
         "- v9.3 の L1' から撤去してジムに含める: ジム 27.63 → 29.67m²（4,300×6,900）。壁量・偏心率・RC・開口・他の室は不変。鏡と北面コンセント 2 個は新しい壁面へ。",
         "- 要確認: RC 面への配線の納まり、Y3 側の遮音層がなくなること（未計算）。",
         f"- 検査 {len(D['checks'])} 行: " + "・".join(f"{k} {v}" for k, v in cnt.items()) + "。要変更は v9.3 と同じ E-02・E-05。",
         "- 詳細は `study/layout_v94/layout_v94.md`。本番の間取り・図面・3D・CG・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。"]
    return "\n".join(L) + "\n"


def readme_text(D) -> str:
    return ("**v9.4**（ジム北のふかし壁の撤去）: 1F ジム北の非構造の余白（LGS＋空隙 375）を撤去し、ジムを 29.67m² にした改訂案（v9.3 の他の内容は維持）。"
            "本番の間取り・図面・3D・CG・IFC は旧状態のまま（図は matplotlib の 2D で CG ではない）。finance は変更していない。"
            "`dist/render/render_log.json` に `stale_note_v94`。`python3 study/layout_v94.py --write` で生成、`python3 -m pytest tests/test_v94.py -q` で試験。")


def update_render_log(path) -> None:
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("stale_note_v94", None)
    d["stale_note_v94"] = STALE_V94
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def update_brief(path, D) -> None:
    path = Path(path)
    t = path.read_text(encoding="utf-8")
    N = DEFAULTS["brief_chapter"]
    new = brief_text(D, N)
    i = t.find(f"\n## {N}. {BRIEF_TITLE}")
    if i >= 0:
        j = t.find("\n## ", i + 1)
        t = t[: i + 1] + new + (("\n" + t[j + 1:]) if j >= 0 else "")
    else:
        t = t.rstrip("\n") + "\n\n" + new
    path.write_text(t, encoding="utf-8", newline="\n")


def update_readme(path, D) -> None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").split("\n")
    art = ("- `study/layout_v94/layout_v94.md`・`study/layout_v94/v94_{1F,2F}.png`・`study/layout_v94/v94_{areas,checks,accept}.csv`・`data/layout_v94/L1g.json`"
           "（v9.4：ジム北のふかし壁の撤去。`study/layout_v94.py`）")
    cmds = ["python3 study/layout_v94.py --write        # v9.4 ジム北のふかし壁の撤去（PNG 2 枚・CSV 3 本・JSON 1・md。決定的。v7.8〜v9.3 の --write は再実行しない）",
            "python3 -m pytest tests/test_v94.py -q           # v9.4 の試験"]
    out = []
    for ln in lines:
        if ln.startswith("**v9.4**"):
            if out and out[-1] == "":
                out.pop()
            continue
        if ln.startswith("- `study/layout_v94/layout_v94.md`") or ln.startswith("python3 study/layout_v94.py") or ln.startswith("python3 -m pytest tests/test_v94.py"):
            continue
        out.append(ln)
    res = []
    for ln in out:
        res.append(ln)
        if ln.startswith("**v9.3**"):
            res += ["", readme_text(D)]
        elif ln.startswith("- `study/layout_v93/layout_v93.md`"):
            res.append(art)
        elif ln.startswith("python3 -m pytest tests/test_v93.py"):
            res += cmds
    path.write_text("\n".join(res), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ 書き出し
def write(D):
    OUT.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    for name, (head, rows) in csv_tables(D).items():
        (OUT / f"{name}.csv").write_text(csv_text(head, rows), encoding="utf-8", newline="\n")
    (OUT / "layout_v94.md").write_text(build_md(D), encoding="utf-8", newline="\n")
    for n, b in D["png"].items():
        (OUT / f"{n}.png").write_bytes(b)
    (DATA / "L1g.json").write_text(case_json(D["p"]), encoding="utf-8", newline="\n")
    update_render_log(ROOT / "dist" / "render" / "render_log.json")
    update_brief(ROOT / "docs" / "kawazanyo_design_brief_v3.md", D)
    update_readme(ROOT / "README.md", D)


def summary(D) -> str:
    L = ["検査: " + "・".join(f"{k} {v}" for k, v in _count(D).items())]
    L += [" ".join(r) for r in D["accept"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    D = collect(check_disk=not a.write)
    print(summary(D))
    if not all(r[2] == "合格" for r in D["accept"]):
        return 1
    if a.write:
        write(D)
    return 0


if __name__ == "__main__":
    sys.exit(main())
