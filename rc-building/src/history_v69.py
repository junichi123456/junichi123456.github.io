"""v6.9 の状態（v7.0 の設備＝コンセント `receptacles` を除いたもの。間取りは v6.9 のまま）を再現する。
v7.0 で LEGAL が 158→162 行に変わるため、v6.9 の LEGAL（158 行）を試験で再現するための凍結文脈（history_v68 と同じ方針）。"""
import copy, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from house import House  # noqa: E402


def house(root=None):
    h = House(Path(root) if root else ROOT)
    h.spec = copy.deepcopy(h.spec)
    h.spec.pop("receptacles", None)
    h.hist = "v6.9"
    return h


def context(root=None):
    import lifeline_sim as LS
    return LS.context(root, house=house(root))
