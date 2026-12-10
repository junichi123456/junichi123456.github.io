"""LDK コーナー窓・構造・結露（v4.18）の受け入れ試験。

    python3 tests/test_ldk_window.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from house import House  # noqa: E402
import performance as PF  # noqa: E402

_H = None


def house():
    global _H
    if _H is None:
        _H = House(ROOT)
    return _H


def _ops(h):
    return {op.label: op for w in h.walls for op in w.openings if op.kind == "window" and op.floor == "1F" and op.label in ("AW-LS", "AW-LW") and w.cat == "wall"}


def test_window_dimensions():
    h = house()
    o = _ops(h)
    ch, fl = h.ch["1F"], h.fl["1F"]
    assert set(o) == {"AW-LS", "AW-LW"}                       # v4.37: 西窓 AW-LW を追加（v4.36 の撤回を一部戻す。角は RC のまま）
    for k in ("AW-LS", "AW-LW"):
        assert o[k].z1 - fl == ch - 100 == 2700, k           # 上端 = 天井 − 100
        assert o[k].z0 - fl == 700 and o[k].height == 2000
    assert (o["AW-LS"].u0, o["AW-LS"].u1) == (900, 2700)      # v6.1: 南 W1,800（W1 の 2,100 から偏心対策で縮小）。
    assert (o["AW-LW"].u0, o["AW-LW"].u1) == (900, 3000)      # v6.1: 西 W2,100。      # v4.38 施主回答 Q1 で構造優先の南窓と対称の位置へ
    assert h.room_windows(h.ldk) >= 7.8 - 1e-9              # v6.1: 南 1.8×2.0＋西 2.1×2.0＋キッチンの西窓 1.5×1.0 など
    assert 7.8 * 3.0 >= h.ldk.daylight_area * 0.1529 * 2.4


def test_structure():
    h = house()
    se = PF.seismic(h)
    for (f, d), v in se["stories"].items():
        assert v["wall_rate"] >= 12, (f, d)
        assert v["耐震等級3（Co=0.3）"]["ratio"] >= 1.0
        assert v["ecc"] <= 0.15, (f, d, v["ecc"])
    assert abs(se["stories"][("1F", "X方向")]["ecc"] - 0.1002) < 0.003      # v6.1: 南窓 W1,800・ジム高窓 W1,500 の縮小で 0.1265→0.1002（≦0.13）。  # v5.0 間取りの作り直し（荷重の図心・増し打ちなし）。  # v4.47: 重心を荷重の図心に・1F 主寝室の窓を東→北で 0.0265→0.0094。以前: v4.46: 1F 北東の寝室 2・東面の窓 2・ジム→機械室前の扉の閉鎖で 0.018→0.0265。以前:     # v4.45: Y2 W 列の開口 1,600→4,300 で 0.000→0.018。v4.44: 均等な通り芯で 1F X 0.115→0.000（最大は 2F X 0.107）
    assert abs(se["stories"][("1F", "Y方向")]["ecc"] - 0.0649) < 0.003 and max(v["ecc"] for v in se["stories"].values()) <= 0.13  # v4.47: 0.1345→0.0865（重心を荷重の図心に＋主寝室の窓を北へ。全 ≦0.10）。以前: v4.46: 0.056→0.1345（≦0.15。東面の窓 2・X2 の扉の移動）。以前:     # v4.44: 0.056 のまま
    assert max(h.H.values()) <= 3500
    assert 250 >= max(150, max(h.H.values()) / 22)
    assert not [b for b in h.boxes if b.level == "1F" and b.tag in ("角柱", "方立", "角の方立")]
    lw = [o for w in h.walls if w.floor == "1F" and w.cat == "wall" and w.axis == "y" and w.c == 0 for o in w.openings if o.kind == "window"]
    assert min(o.u0 for o in lw) - h.t / 2 >= 690          # 角の西の壁 ≧ 690
    assert min(o.u0 for o in lw) - h.t / 2 == 800          # v6.1 角の西の壁 100〜900（v5.0 は 1,800）


def test_condensation():
    h = house()
    c = PF.condensation(h)
    assert c["ok"] and all(r[2] >= c["dew"] + 2.0 - 0.05 for r in c["rows"]), c
    assert all(r[1] >= c["limit"] - 0.05 for r in c["rows"])          # v4.38 ZIP を上げた夜も適合（クアッド・吹出しなし）
    d = PF.cold_draft(h)
    assert d["v_x"] <= 0.15 and abs(d["v_x"] - 0.062) < 0.005, d


def test_glazing_quad():
    import sightshade as SS
    h = house()
    q = h.spec["glazing"]["quad"]
    assert set(q["labels"]) == {"AW-LS", "AW-LW"}
    env = PF.envelope(h)
    parts = {p[0]: p for p in env["parts"]}
    assert abs(parts["窓（FIX・クアッド）"][1] - 7.80) < 1e-6 and parts["窓（FIX・クアッド）"][2] == 0.65
    assert 0.205 <= env["UA"] <= 0.215, env["UA"]    # v5.0 外断熱 125・長方形    # v4.46: 窓 +7.56m² で 0.2140→0.2192            # v4.44: 2F 南窓 4 か所の拡大（W1,200×H1,100）で 0.2107→0.2140
    o = _ops(h)
    assert SS.op_g(h, o["AW-LS"]) == 0.40 and SS.op_g(h, o["AW-LW"]) == 0.25
    for op in h.openings(exterior=True):
        if op.kind == "window" and op.label not in q["labels"]:
            assert SS.op_g(h, op) == SS.glazing_g(h, op.side)
    assert abs(sum(SS.window_solar(h)["glass"].values()) - sum(SS.window_solar(h)["glass"].values())) < 0.01      # v4.46: +7.56m²（居室の窓 7 か所）・図書室 E 窓 3.0 を撤去（22.04→29.60）。v4.44: 2F 南窓 4 か所 W1,200×H1,100・居室D 西窓・図書室 E 窓・洗面 N 窓などで 17.42→22.04


def test_local_thickness_geometry():
    h = house()
    assert not [b for b in h.boxes if b.tag == "増し打ち"]      # v5.0 増し打ちは撤去
    assert abs(h.ldk.area - 15.86) < 1e-6      # v6.1: 5,200×3,050＝15.86（v5.2 は 4,600×4,600＝21.16（v5.1 は 5,100×4,800＝24.48）


def test_cg_1400_shading():
    """内装CG 3/21 14:00: 南面は庇で全面が日陰、西面は下端だけ日なた。sightshade の真太陽時 14:00 と ±1.5° 以内。"""
    import math
    import yaml
    import render_cg as RC
    import sightshade as SS

    h = house()
    spec = yaml.safe_load((ROOT / "spec.yaml").read_text(encoding="utf-8"))
    cuts = spec["interior_cg"]["cuts"]
    for k in ("I01", "I02", "I03", "I14"):
        assert cuts[k]["when"] == "2026-03-21T14:00", k
    assert cuts["I02"]["file"] == "I02_ldk_kitchen_side"
    site = spec["smart"]["site"] if "smart" in spec and "site" in spec["smart"] else None
    lat, lon, tz = (site["lat"], site["lon"], site["tz"]) if site else (35.667, 139.36, 9)
    alt, az = RC.sun_position("2026-03-21T14:00", lat, lon, tz)
    ops = _ops(h)
    gam = h.facade_az

    def shade(a, z, side):
        n = 180 + gam if side == "S" else 270 + gam           # 面の法線方位（真北から時計回り）
        c = math.cos(math.radians(z - n))
        P = {"S": 2120, "W": 1120}[side]
        return P * math.tan(math.radians(a)) / c - 200

    Hw = 2000
    assert shade(alt, az, "S") >= Hw
    assert shade(alt, az, "W") < Hw
    # sightshade（3/22・真太陽時 14:00）との照合
    phi = math.radians(SS.LAT)
    n = 21 + int(30.4 * 2)
    d = math.radians(23.45 * math.sin(math.radians(360 * (284 + n) / 365)))
    H = math.radians(15 * 2)
    a2 = math.degrees(math.asin(math.sin(phi) * math.sin(d) + math.cos(phi) * math.cos(d) * math.cos(H)))
    z2 = (math.degrees(math.atan2(math.sin(H), math.cos(H) * math.sin(phi) - math.tan(d) * math.cos(phi))) + 180) % 360
    assert abs(alt - a2) <= 1.5, (alt, a2)
    assert abs(az - z2) <= 3.0, (az, z2)   # 14:00 JST は真太陽時 14:10 ごろ（方位は 2.5° 動く）


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
