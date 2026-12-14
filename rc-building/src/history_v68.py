"""v6.8 の状態（間取り layout_v68・PS-T/CO-2/枝管/SF-3/FH-3/CH-3・AP・SL-C7/C10・LAN-D は 95e3131 の値）を再現する。
v6.9 以降に v6.8 の状態を再現して試験する・v6.5/v6.6 の生成物を同じバイト列で再生成するための凍結文脈。"""
import copy, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from house import House  # noqa: E402

V68 = {   # 95e3131 の spec.yaml の該当行をそのまま写す
  "FH-3": ["FH-3", "トイレ（手洗い付）", [9100, 10550, 9700, 11150], "600角・同（v6.8: トイレの床。耐水の床材を落とし込む）"],
  "CH-3": ["CH-3", "廊下（東）", [10200, 7400, 10650, 7850], "450角・額縁なし・目地3・マグネット"],
  "PS-T": ["PS-T", "トイレ（手洗い付）", [8300, 11800, 8700, 12200], "-y", "2F トイレ・1F トイレの排水・通気（v6.8: トイレの北西隅＝X3 と北の外壁 RC の入隅へ移設。通気は PS 内 2F 天井下の通気弁。v6.8 再確認 §74.4）"],
  "CO-2": ["CO-2", 8500, 12000, "EN", "PS-T の下端"],
  "branch0": [[8500, 12000], [8500, 11700], [5600, 11700]],
  "SF-3": ["SF-3", "2F スラブ", [8500, 12000], 125, 0, "汚水 立管 φ100（PS-T。2F トイレ→1F PS-T→ピット CO-2。耐火・遮音の充填）", "2F"],
  "AP1-6": [12250, 11750], "AP1-7": [12250, 7750], "AP2-8": [12250, 11750],
  "SL-C7": {"id": "SL-C7", "floor": "1F", "wall": "Y3", "xy": [11500, 7100], "to": "廊下（東）→ジム側・主寝室"},
  "SL-C10": {"id": "SL-C10", "floor": "2F", "wall": "X3", "xy": [8200, 9000], "to": "階段（吹抜）側→通路（トイレ前）・収納（居室D）の天井内→居室D"},
  "LAN-D": ([10300, 11000], "西の RC（X3 側の LGS。机の位置）"),
}

def restore_v68(spec):
    """spec（deepcopy 済み）の v6.9 で変えた値を v6.8 に戻す。"""
    ll = spec["long_life"]
    ll["floor_hatches"] = [list(V68["FH-3"]) if x[0] == "FH-3" else x for x in ll["floor_hatches"]]
    ll["ceiling_hatches"] = [list(V68["CH-3"]) if x[0] == "CH-3" else x for x in ll["ceiling_hatches"]]
    ll["ps"] = [list(V68["PS-T"]) if x[0] == "PS-T" else x for x in ll["ps"]]
    ll["cleanouts"] = [list(V68["CO-2"]) if x[0] == "CO-2" else x for x in ll["cleanouts"]]
    ll["branches"][0] = copy.deepcopy(V68["branch0"])
    spec["mech_rooms"]["sleeves"] = [list(V68["SF-3"]) if x[0] == "SF-3" else x for x in spec["mech_rooms"]["sleeves"]]
    for a in spec["wifi"]["aps"]:
        if a["id"] in ("AP1-6", "AP1-7", "AP2-8"):
            a["xy"] = list(V68[a["id"]])
    spec["wifi"]["sleeves"] = [copy.deepcopy(V68[s["id"]]) if s["id"] in ("SL-C7", "SL-C10") else s for s in spec["wifi"]["sleeves"]]
    for l in spec["wifi"]["lan_outlets"]:
        if l["id"] == "LAN-D":
            l["xy"], l["where"] = list(V68["LAN-D"][0]), V68["LAN-D"][1]
    spec.pop("rooms_v69", None)
    spec.pop("receptacles", None)            # v7.0（コンセント）は v6.8 以前にはない
    return spec

def house(root=None):
    h = House(Path(root) if root else ROOT, layout="v6.8")
    h.spec = restore_v68(copy.deepcopy(h.spec))
    h.hist = "v6.8"
    return h

def context(root=None):
    import lifeline_sim as LS
    return LS.context(root, house=house(root))
