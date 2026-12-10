#!/usr/bin/env python3
"""v5.9 スタディ: ジム 17 畳の機器の収まり（ジムに収納は置かない・機器は出しっぱなし）。
ジム内法の局所座標（西南隅 = 0,0、x=東・y=北）。扉は西面（X3 の RC、玄関ホールから W1,200・Ts-45）。

判定（G1〜G7）:
  G1 機器は内法の内側・互いに重ならない
  G2 機器どうしの離隔 ≧800（矩形間の最短距離。壁には付けてよい）。ストレッチマットも機器として扱う
  G3 扉の前 1,200×1,200（扉の軌跡・搬入の溜まり）に機器・付帯ゾーンを置かない
  G4 パワーラックの前（長辺のどちらか）1,000 の空き、トレッドミルの後方（短辺のどちらか）500 の安全帯（どちらも室内・機器なし）
  G5 通行: 機器を 399 膨らませた残り（付帯ゾーンは通れる）（＝幅 800 の通路の中心が通れる領域）が扉の前から 1 つにつながり、各機器から 450 以内に届く
  G6 高さ >2,000 の機器（パワーラック・ラットプル）は高窓 AW-11・AW-13・AW-15（窓台 FL+2,000）の前（壁から 300 以内）に置かない
  G7 収納・ロッカー・棚・測定カウンターは置かない（ダンベルラックは機器＝使用中の置き台）
  G8 ベンチとダンベルラックの距離 ≦1,500（フリーウェイトのまとまり）
面積の下限（必要条件）: 離隔 800 の機器を 400 ずつ膨らませた矩形は互いに重ならず (W+800)×(D+800) に入る → halo_need ≦ cap。
  python3 gym59.py   # → gym59_out.txt・gym59_out.json
"""
import json
import os

from shapely.geometry import box
from shapely.ops import unary_union

HERE = os.path.dirname(os.path.abspath(__file__))

# (名称, 幅, 奥行, 高さ, kg, 優先度: 小さいほど残す)
EQUIP = [
    ("パワーラック＋デッドリフト台", 1950, 2300, 2300, 350, 1),
    ("ダンベルラック", 2000, 600, 1000, 450, 2),
    ("ベンチ", 1300, 600, 500, 40, 3),
    ("トレッドミル", 2100, 900, 1500, 200, 4),
    ("ストレッチマット", 1500, 800, 20, 5, 5),
    ("ラットプル・ロー", 1800, 750, 2200, 300, 6),
    ("レッグプレス", 1100, 1800, 1500, 400, 7),
    ("クロストレーナー", 800, 1800, 1700, 150, 8),
]
# 必須 5 点（ユーザー指示）: トレッドミル・パワーラック・ベンチ・可変ダンベル（ダンベルラック）・ストレッチマット。削減リストに入れず必ず置く。
# 他の機器（ラットプル・ロー・レッグプレス・クロストレーナー）は任意で、優先度の低い順（クロストレーナー→レッグプレス→ラットプル）に外す。
MANDATORY = ("パワーラック＋デッドリフト台", "ダンベルラック", "ベンチ", "トレッドミル", "ストレッチマット")
SEP, DOOR_Z, RACK_FRONT, TM_REAR, STEP = 800, 1200, 1000, 500, 100
NODE_MAX = 300_000           # 1 組合せあたりの探索節点の上限（超えたら「探索で不可」）
LEAF_MAX = 200_000          # 1 組合せあたりの葉（全機器を置けた配置）の上限


def dist(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return (dx * dx + dy * dy) ** 0.5


def over(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def aux_zones(name, r, W, D):
    x0, y0, x1, y1 = r
    if name.startswith("パワーラック"):
        f = RACK_FRONT
        zs = [(x1, y0, x1 + f, y1), (x0 - f, y0, x0, y1)] if x1 - x0 < y1 - y0 else [(x0, y1, x1, y1 + f), (x0, y0 - f, x1, y0)]
    elif name == "トレッドミル":
        f = TM_REAR
        zs = [(x1, y0, x1 + f, y1), (x0 - f, y0, x0, y1)] if x1 - x0 > y1 - y0 else [(x0, y1, x1, y1 + f), (x0, y0 - f, x1, y0)]
    else:
        return [None]
    return [z for z in zs if z[0] >= 0 and z[1] >= 0 and z[2] <= W and z[3] <= D]


def blocks_window(r, W, D, wins):
    """高さ >2,000 の機器が高窓（窓台 FL+2,000）の前（壁から 300 以内で窓の範囲に重なる）にあるか。wins=[(面 'S'|'E', u0, u1)]（局所）。"""
    for side, u0, u1 in wins or []:
        if side == "S" and r[1] < 300 and r[0] < u1 and r[2] > u0:
            return True
        if side == "E" and r[2] > W - 300 and r[1] < u1 and r[3] > u0:
            return True
    return False


def cands(e, W, D, dz, win_s):
    name, w, d, h = e[0], e[1], e[2], e[3]
    wall_only = name not in ("ベンチ", "ストレッチマット")
    out = []
    for ww, dd in sorted({(w, d), (d, w)}):
        for x in sorted(set(range(0, W - ww + 1, STEP)) | {W - ww}):          # 東・北の壁に付ける位置（内法が 100 の倍数でないとき）も入れる
            for y in sorted(set(range(0, D - dd + 1, STEP)) | {D - dd}):
                if wall_only and not (x == 0 or y == 0 or x + ww == W or y + dd == D):
                    continue
                r = (x, y, x + ww, y + dd)
                if over(r, dz):
                    continue
                if h > 2000 and blocks_window(r, W, D, win_s):
                    continue
                for z in aux_zones(name, r, W, D):
                    if z and over(z, dz):
                        continue
                    out.append((r, z))
    return out


def bench_ok(placed):
    """G8 フリーウェイトのまとまり: ベンチとダンベルラックの距離 ≦1,500（どちらかがなければ可）。"""
    d = {n: r for n, r, _ in placed}
    if "ベンチ" in d and "ダンベルラック" in d:
        return dist(d["ベンチ"], d["ダンベルラック"]) <= 1500
    return True


def connected_ok(W, D, dz, placed):
    room = box(0, 0, W, D)
    obst = unary_union([box(*r).buffer(399, join_style=2) for _, r, _ in placed])      # 付帯ゾーン（ラック前・トレッドミル後方）は通れる
    free = room.buffer(-399, join_style=2).difference(obst)
    comps = list(free.geoms) if hasattr(free, "geoms") else [free]
    comp = next((c for c in comps if not c.is_empty and c.intersects(box(*dz))), None)
    if comp is None:
        return False
    return all(comp.distance(box(*r)) <= 450 + 1e-6 for _, r, _ in placed)


def solve(W, D, door, names, win_s=None):
    dz = (0, door[0], DOOR_Z, door[0] + DOOR_Z)
    eq = sorted([e for e in EQUIP if e[0] in names], key=lambda e: -e[1] * e[2])
    pre = {e[0]: cands(e, W, D, dz, win_s) for e in eq}
    best, cnt = [None], [0, 0]

    def rec(i, placed):
        cnt[0] += 1
        if best[0] or cnt[0] > NODE_MAX or cnt[1] > LEAF_MAX:
            return
        if i == len(eq):
            cnt[1] += 1
            if bench_ok(placed) and connected_ok(W, D, dz, placed):
                best[0] = list(placed)
            return
        n = eq[i][0]
        for r, z in pre[n]:
            ok = True
            for _, r2, z2 in placed:
                if dist(r, r2) < SEP or (z2 and over(r, z2)) or (z and (over(z, r2) or (z2 and over(z, z2)))):
                    ok = False
                    break
            if ok:
                placed.append((n, r, z))
                rec(i + 1, placed)
                placed.pop()
                if best[0]:
                    return
    rec(0, [])
    return best[0], cnt


def halo_need(names):
    a = 0.0
    for e in EQUIP:
        if e[0] in names:
            a += (e[1] + 800) * (e[2] + 800) / 1e6
            if e[0].startswith("パワーラック"):
                a += (RACK_FRONT - 400) * e[2] / 1e6
            if e[0] == "トレッドミル":
                a += (TM_REAR - 400) * e[2] / 1e6
    return a + DOOR_Z * DOOR_Z / 1e6


def fit(W, D, door, win_s=None):
    """優先度の低い機器から 1 点ずつ外し（クロストレーナー→レッグプレス→ラットプル→…）、収まる最初の組合せを返す。"""
    order = [e[0] for e in sorted(EQUIP, key=lambda e: -e[5]) if e[0] not in MANDATORY]       # 任意の機器だけを外す候補にする
    log = []
    for k in range(len(order) + 1):
        keep = [e[0] for e in EQUIP if e[0] not in order[:k]]
        need, cap = halo_need(keep), (W + 800) * (D + 800) / 1e6
        if need > cap:
            log.append([k, round(need, 2), round(cap, 2), "面積の下限で不可"])
            continue
        s, cnt = solve(W, D, door, keep, win_s)
        log.append([k, round(need, 2), round(cap, 2), "可" if s else f"探索で不可（節点 {cnt[0]}・葉 {cnt[1]}）"])
        if s:
            return dict(W=W, D=D, door=door, placed=s, dropped=order[:k], log=log)
    return dict(W=W, D=D, door=door, placed=[], dropped=order, log=log, mandatory_fail=True)       # 必須 5 点が収まらない案


SHAPES = {   # 案: (内法 W, D, 西面の扉 y0〜y1（局所）, 高窓 [(面, u0, u1)]（局所）)。局所 = 建物座標 −（ジムの x0, 100）
    "V1": (5000, 5525, (2362, 3562), [("S", 1500, 3500), ("E", 1662, 3862), ("E", 3975, 5375)]),
    "V2": (5300, 5200, (2362, 3562), [("S", 1650, 3650), ("E", 1500, 3700)]),
    "V3": (5500, 5025, (2362, 3562), [("S", 1750, 3750), ("E", 1412, 3612)]),
    "V4": (5600, 4925, (2337, 3537), [("S", 1800, 3800), ("E", 1362, 3562)]),
    "VA": (5000, 5525, (3237, 4437), [("S", 1500, 3500), ("E", 1662, 3862), ("E", 3975, 5375)]),
    "VB": (5000, 5525, (2337, 3537), [("S", 1500, 3500), ("E", 1662, 3862), ("E", 3975, 5375)]),
    "v58U1": (5000, 6500, (2362, 3562), [("S", 1500, 3500), ("E", 2137, 4337), ("E", 4950, 6350)]),
}

if __name__ == "__main__":
    res, out = {}, []
    for k, (W, D, door, ws) in SHAPES.items():
        r = fit(W, D, door, ws)
        res[k] = r
        out.append(f"{k} {W}×{D}（{W * D / 1e6:.2f} m²） 外した機器 {r['dropped']} 経過 {r['log']}")
        for n, rr, z in r["placed"]:
            out.append(f"    {n} {rr} 付帯 {z}")
        print(out[-1 - len(r['placed'])], flush=True)
    open(os.path.join(HERE, "gym59_out.txt"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    json.dump(res, open(os.path.join(HERE, "gym59_out.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n".join(out))
