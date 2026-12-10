#!/usr/bin/env python3
"""v6.0 スタディ: 各案のジム機器の収まり（spec_v60study §3.8）。ジム形（内法 W×D・西面の扉・高窓）は select60 の実測（gym_shape）から作り、
study/v59/gym59.fit（G1〜G8・必須 5 点・任意はクロストレーナー→レッグプレス→ラットプルの順に外す）をそのまま使う。案ごとに 4 並列。

  python3 study/v60/gym60.py   # → gym60_out.json・gym60_out.txt（1 案 数分〜十数分、全体 約 10 分）
"""
import json
import os
import sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import select60 as S  # noqa: E402
import gym59  # noqa: E402

IDS = [x[0] for x in S.SEL + S.REF]
LEAF_MAX = 1_000_000        # v5.9 は 200,000。W1・WB（4,300×6,425）は 6 点目（ラットプル）の配置が 257,443 葉目で見つかるので引き上げ（節点の上限 300,000 は同じ）


def shape(lab):
    """案 lab のジム形 (W, D, 扉 (y0, y1)、高窓 [(面, u0, u1)])。"""
    fam, prm = next((x[1], x[2]) for x in S.SEL + S.REF if x[0] == lab)
    p, R, m, c = S.run(lab, fam, prm)
    return S.gym_shape(p)


def one(lab):
    gym59.LEAF_MAX = LEAF_MAX            # このワーカー（案ごとの子プロセス）の中だけ。gym59 の既定は変えない
    W, D, door, wins = shape(lab)
    return lab, gym59.fit(W, D, door, [tuple(w) for w in wins])


def main():
    with Pool(4) as pool:
        res = dict(pool.map(one, IDS, chunksize=1))
    res = {k: res[k] for k in IDS}
    out = []
    for k, r in res.items():
        out.append(f"{k} {r['W']}×{r['D']}（{r['W'] * r['D'] / 1e6:.2f} m²） 外した機器 {r['dropped']} 経過 {r['log']}")
        for n, rr, z in r["placed"]:
            out.append(f"    {n} {tuple(rr)} 付帯 {tuple(z) if z else None}")
    open(os.path.join(HERE, "gym60_out.txt"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    json.dump(res, open(os.path.join(HERE, "gym60_out.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n".join(out))


if __name__ == "__main__":
    main()
