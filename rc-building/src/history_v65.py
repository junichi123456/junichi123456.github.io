"""v6.5 の状態（間取り layout_v61・AP 15 台）を再現する。v6.8: long_life・SL-C10 等も v6.6（＝v6.5）の値に戻す。v6.6 以降に v6.2〜v6.5 の生成物を同じバイト列で再生成し、その版の値を試験するため。"""
import copy, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from house import House  # noqa: E402

APS_V65 = [  # spec.yaml wifi.aps（v6.5・e47890d）の 15 行をそのまま写す（順序・値・via とも）
    {"id": "AP1-1", "floor": "1F", "xy": [4750, 2750], "eirp": 6, "role": "リビング・ダイニング", "via": ["C3"]},
    {"id": "AP1-2", "floor": "1F", "xy": [3750, 6750], "eirp": 19, "role": "キッチン", "via": ["C3"]},
    {"id": "AP1-3", "floor": "1F", "xy": [7250, 7750], "eirp": 6, "role": "廊下（北）", "via": ["C3", "C5"]},
    {"id": "AP1-4", "floor": "1F", "xy": [7750, 3750], "eirp": 20, "role": "玄関ホール", "via": ["C3", "C6"]},
    {"id": "AP1-5", "floor": "1F", "xy": [8750, 1750], "eirp": 20, "role": "ジム", "via": ["C3", "C4"]},
    {"id": "AP1-6", "floor": "1F", "xy": [12250, 11750], "eirp": 6, "role": "主寝室", "via": ["C3", "C4", "C7"]},
    {"id": "AP1-7", "floor": "1F", "xy": [12250, 7750], "eirp": 6, "role": "廊下（東）", "via": ["C3", "C4", "C7"]},
    {"id": "AP2-1", "floor": "2F", "xy": [1250, 1750], "eirp": 18, "role": "図書室", "via": []},
    {"id": "AP2-2", "floor": "2F", "xy": [3250, 2250], "eirp": 20, "role": "未割当（2F 南西）", "via": []},
    {"id": "AP2-3", "floor": "2F", "xy": [7750, 3250], "eirp": 14, "role": "居室A", "via": ["C8", "C13"]},
    {"id": "AP2-4", "floor": "2F", "xy": [6250, 4250], "eirp": 19, "role": "ホール（2F）", "via": ["C8", "C13"]},
    {"id": "AP2-5", "floor": "2F", "xy": [10250, 3250], "eirp": 9, "role": "シアター", "via": ["C8", "C9"]},
    {"id": "AP2-6", "floor": "2F", "xy": [1250, 10750], "eirp": 20, "role": "居室B", "via": ["C12"]},
    {"id": "AP2-7", "floor": "2F", "xy": [3250, 10750], "eirp": 20, "role": "居室C", "via": ["C12"]},
    {"id": "AP2-8", "floor": "2F", "xy": [12250, 11750], "eirp": 6, "role": "居室D", "via": ["C8", "C10"]},
]


def house(root=None):
    h = House(Path(root) if root else ROOT, layout="v6.1")
    h.spec = copy.deepcopy(h.spec)
    from history_v66 import restore_v66
    h.spec = restore_v66(h.spec)
    h.spec["wifi"]["aps"] = copy.deepcopy(APS_V65)
    h.hist = "v6.5"
    return h


def context(root=None):
    import lifeline_sim as LS
    return LS.context(root, house=house(root))
