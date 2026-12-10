#!/usr/bin/env python3
"""【v6.0 スタディ（本番は v5.6）】枠の定数と判定の薄い包み（spec_v60study §2.1・§4.1）。

東西 X は v5.6 比 −15%〜+10%（11,985〜15,510）、南北 Y は −10%〜+10%（12,285〜15,015）、
延床は軸の下限の積 384.93×0.85×0.90 = 294.47 〜 423.42（+10%）。判定は model59.check をそのまま使う。
model53.LIM は一時的にしか変えない（finally で必ず戻す）。
"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("RC_REPO", str(Path(__file__).resolve().parents[2]))
os.environ["RC_REPO"] = REPO
for _p in (os.path.join(REPO, "study", "v59"), os.path.join(REPO, "study", "v57"), os.path.join(REPO, "study", "v53")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import model59 as G59  # noqa: E402
import model53 as M  # noqa: E402

V56 = G59.V56
X_LO, Y_LO, AX_HI = 0.85, 0.90, 0.10
FLOOR_LO = V56["floor"] * X_LO * Y_LO            # 294.47
FLOOR_HI = V56["floor"] * (1 + AX_HI)            # 423.42
X_MIN, X_MAX = V56["X"] * X_LO, V56["X"] * (1 + AX_HI)     # 11,985〜15,510
Y_MIN, Y_MAX = V56["Y"] * Y_LO, V56["Y"] * (1 + AX_HI)     # 12,285〜15,015


@contextmanager
def lim_axis(x_lo=X_LO, y_lo=Y_LO):
    """model53 の軸判定は対称なので、広い側の下限に合わせる（軸・延床は呼び出し側で非対称に判定する）。"""
    keep = dict(M.LIM)
    M.LIM["axis"] = max(1 - x_lo, 1 - y_lo)
    try:
        yield
    finally:
        M.LIM.clear()
        M.LIM.update(keep)


def check60(p, x_lo=X_LO, y_lo=Y_LO):
    """model59.check（延床の下限は外す）。戻り値は (R, m)。"""
    with lim_axis(x_lo, y_lo):
        return G59.check(p, floor_lim=False)


def in_frame(X, Y, floor, x_lo=X_LO, y_lo=Y_LO, floor_lo=None):
    fl = FLOOR_LO if floor_lo is None else floor_lo
    return (V56["X"] * x_lo - 1e-9 <= X <= V56["X"] * (1 + AX_HI) + 1e-9
            and V56["Y"] * y_lo - 1e-9 <= Y <= V56["Y"] * (1 + AX_HI) + 1e-9
            and fl - 1e-9 <= floor <= FLOOR_HI + 1e-9)
