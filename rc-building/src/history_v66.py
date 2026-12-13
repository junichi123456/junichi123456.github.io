"""v6.6 の状態（間取り layout_v66・PS-T/FH-3/CO-2/枝管/スリーブ・SL-C10 は d4a1ba5 の値）を再現する。
v6.8 以降に v6.6 の生成物（lifeline_v66・ap_plan v66）を同じバイト列で再生成し、v6.6 の値を試験するため。"""
import copy, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from house import House  # noqa: E402

LL_V66 = {   # d4a1ba5 の spec.yaml long_life の該当行をそのまま写す（v6.5 e47890d とも同じ）
  "FH-3": ["FH-3", "収納（トイレ北）", [8500, 11600, 9100, 12200], "600角・同"],
  "PS-T": ["PS-T", "トイレ（手洗い付）", [9400, 9950, 9700, 10250], "-x", "2F トイレ・1F トイレ（手洗いカウンター内）の排水・通気"],
  "CO-2": ["CO-2", 9550, 10100, "EN", "PS-T の下端"],
  "branch0": [[9550, 10100], [9550, 9000], [5600, 9000]],
}
SL_C10_V66 = {"id": "SL-C10", "floor": "2F", "wall": "X3", "xy": [8200, 11500], "to": "階段（吹抜）側→居室D"}

def restore_v66(spec):
    """spec（deepcopy 済み）の v6.8 で変えた値を v6.6 に戻す。history_v65 も使う。"""
    from history_v68 import restore_v68
    spec = restore_v68(spec)                     # v6.9 の変更（AP・SL-C7・LAN-D・CH-3 ほか）を v6.8＝v6.6 の値へ
    ll = spec["long_life"]
    ll["floor_hatches"] = [list(LL_V66["FH-3"]) if x[0] == "FH-3" else x for x in ll["floor_hatches"]]
    ll["ps"] = [list(LL_V66["PS-T"]) if x[0] == "PS-T" else x for x in ll["ps"]]
    ll["cleanouts"] = [list(LL_V66["CO-2"]) if x[0] == "CO-2" else x for x in ll["cleanouts"]]
    ll["branches"][0] = copy.deepcopy(LL_V66["branch0"])
    ll["sleeves"] = [x for x in ll["sleeves"] if x[0] != "SL-P15"]
    spec["mech_rooms"]["sleeves"] = [x for x in spec["mech_rooms"]["sleeves"] if x[0] != "SF-3"]
    spec["wifi"]["sleeves"] = [dict(SL_C10_V66) if s["id"] == "SL-C10" else s for s in spec["wifi"]["sleeves"]]
    spec["lighting"]["targets_lx"].pop("通路（トイレ前）", None)
    spec["interior_color_plan"]["rooms"] = [r for r in spec["interior_color_plan"]["rooms"] if r["key"] != "通路"]
    return spec

def house(root=None):
    h = House(Path(root) if root else ROOT, layout="v6.6")
    h.spec = restore_v66(copy.deepcopy(h.spec))
    h.hist = "v6.6"          # ap_plan.rules_for は "v6.5" 以外を v6.6 の規則として扱う（挙動は不変）
    return h

def context(root=None):
    import lifeline_sim as LS
    return LS.context(root, house=house(root))
