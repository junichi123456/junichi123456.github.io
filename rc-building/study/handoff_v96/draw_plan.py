"""model.json だけを読んで 1F・2F の平面図と配置図（SVG・PNG）を描く参照実装。必要: Python 3.10+・matplotlib・日本語フォント。
使い方: python3 draw_plan.py [model.json] [出力フォルダ]"""
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Arc, Rectangle

HERE = Path(__file__).resolve().parent
FONTS = ["IPAPGothic", "IPAexGothic", "Noto Sans CJK JP", "Noto Sans JP", "Yu Gothic", "Hiragino Sans", "MS Gothic"]
have = {f.name for f in font_manager.fontManager.ttflist}
plt.rcParams.update({"font.family": next((f for f in FONTS if f in have), "sans-serif"), "svg.fonttype": "none", "svg.hashsalt": "handoff"})
RC, LINE, WIN, DOOR, FUR, GRID = "#BDBDBD", "#000000", "#5DA5DA", "#3355CC", "#9A9A9A", "#E06C8C"


def rect(ax, r, **k):
    ax.add_patch(Rectangle((r[0], r[1]), r[2] - r[0], r[3] - r[1], **k))


def wall_rect(w, a, b):
    h = w["t"] / 2
    return [a, w["c"] - h, b, w["c"] + h] if w["axis"] == "x" else [w["c"] - h, a, w["c"] + h, b]


def draw_door(ax, w, o):
    """swing=+1 は壁の法線の + 側（axis x なら +y、axis y なら +x）へ開く。hinge=0 は u0 側が吊元。"""
    u0, u1, c, s = o["u0"], o["u1"], w["c"], o["swing"]
    L = u1 - u0
    if o["operation"] == "swing":
        hu, du = (u0, 1) if o["hinge"] == 0 else (u1, -1)
        face = c + s * w["t"] / 2
        pt = (lambda u, v: (u, v)) if w["axis"] == "x" else (lambda u, v: (v, u))
        ax.plot(*zip(pt(hu, face), pt(hu, face + s * L)), color=DOOR, lw=.8)
        arc = [pt(hu + du * L * math.cos(t), face + s * L * math.sin(t)) for t in [math.pi / 2 * i / 24 for i in range(25)]]
        ax.plot(*zip(*arc), color=DOOR, lw=.6)
    else:                                       # 引戸: 2 本線
        m = (u0 + u1) / 2
        for a, b, d in ((u0, m + 40, -25), (m - 40, u1, 25)):
            ax.plot(*(([a, b], [c + d] * 2) if w["axis"] == "x" else ([c + d] * 2, [a, b])), color=DOOR, lw=.8)


def plan(M, fl, out):
    fig, ax = plt.subplots(figsize=(13, 12.6))
    e = M["shell"]["exterior_face"]
    rect(ax, e, fc="white", ec=LINE, lw=.6)
    for f in M["furniture"]:
        if f["floor"] == fl:
            rect(ax, f["rect"], fc="none", ec=FUR, lw=.6)
    st = M["stair"]
    if True:
        x0, y0, x1, y1 = st["rect"]
        ly = st["landing"][1]
        for k in range(10):
            y = y0 + k * st["tread"]
            for fx in (st["flight1_x"], st["flight2_x"]):
                ax.plot(fx, [y, y], color=FUR, lw=.5)
        ax.plot([x0, x1], [ly, ly], color=FUR, lw=.5)
        mx = sum(st["flight1_x"]) / 2
        ax.annotate("", (mx, ly - 200), (mx, y0 + 100), arrowprops=dict(arrowstyle="->", color=FUR, lw=.7))
    for w in [w for w in M["walls"] if w["floor"] == fl and w["type"] == "LGS"] + [w for w in M["walls"] if w["floor"] == fl and w["type"] == "RC"]:
        u = w["u0"]
        for o in sorted(w["openings"], key=lambda o: o["u0"]) + [None]:
            end = o["u0"] if o else w["u1"]
            if end > u:
                rect(ax, wall_rect(w, u, end), fc=RC if w["type"] == "RC" else "white", ec=LINE, lw=.7)
            if not o:
                break
            u = o["u1"]
            if o["kind"] == "window":
                r = wall_rect(w, o["u0"], o["u1"])
                rect(ax, r, fc="white", ec=WIN, lw=.7)
                ax.plot(*(([o["u0"], o["u1"]], [w["c"]] * 2) if w["axis"] == "x" else ([w["c"]] * 2, [o["u0"], o["u1"]])), color=WIN, lw=.7)
            elif o["kind"] == "door":
                draw_door(ax, w, o)
    for r in M["rooms"]:
        if r["floor"] != fl:
            continue
        x0, y0, x1, y1 = max(r["rects"], key=lambda q: (q[2] - q[0]) * (q[3] - q[1]))
        big = r["area_m2"] >= 2
        name = r["name"].split("（")[0] if not big else r["name"].replace("（2F）", "")
        t = name + (f"\n{r['area_m2']:.2f}㎡" if big else "") + (f"（{r['area_m2'] / 1.62:.1f}畳）" if r["habitable"] else "")
        ax.text((x0 + x1) / 2, (y0 + y1) / 2, t, ha="center", va="center", fontsize=7 if big else 5, linespacing=1.3)
    gx, gy = M["grid"]["x"], M["grid"]["y"]
    for n, x in gx.items():
        ax.plot([x, x], [-2100, 14400], color=GRID, lw=.4, ls=(0, (8, 3, 2, 3)), zorder=0)
        for y in (-2400, 14700):
            ax.text(x, y, n, ha="center", va="center", fontsize=8, bbox=dict(boxstyle="circle", fc="white", ec=GRID, lw=.7))
    for n, y in gy.items():
        ax.plot([-2100, 14800], [y, y], color=GRID, lw=.4, ls=(0, (8, 3, 2, 3)), zorder=0)
        for x in (-2400, 15100):
            ax.text(x, y, n, ha="center", va="center", fontsize=8, bbox=dict(boxstyle="circle", fc="white", ec=GRID, lw=.7))

    def dim(a, b, at, ax_):
        P = ([a, b], [at, at]) if ax_ == "x" else ([at, at], [a, b])
        ax.plot(*P, color=LINE, lw=.5, marker="|" if ax_ == "x" else "_", ms=6)
        mid = (a + b) / 2
        ax.text(*((mid, at + 120) if ax_ == "x" else (at - 120, mid)), f"{b - a:,.0f}", ha="center", va="center", fontsize=7, rotation=0 if ax_ == "x" else 90)
    X, Y = list(gx.values()), list(gy.values())
    for a, b in zip(X, X[1:]):
        dim(a, b, -1250, "x")
    for a, b in zip(Y, Y[1:]):
        dim(a, b, -1150, "y")
    dim(e[0], e[2], -1700, "x")
    dim(e[1], e[3], -1650, "y")
    ax.set_title(f"{fl} 平面図（{M['version']}・{M['based_on']}）  単位 mm", fontsize=11)
    ax.set_xlim(-2900, 15600), ax.set_ylim(-2900, 15200), ax.set_aspect("equal"), ax.axis("off")
    save(fig, out / f"plan_{fl}")


def site(M, out):
    fig, ax = plt.subplots(figsize=(10, 14))
    s, c = M["site"], M["carport"]
    x0, y0, x1, y1 = s["rect"]
    rect(ax, s["rect"], fc="white", ec=LINE, lw=1.2)
    t, g = s["fence_t"], s["gate_line_y"]
    for r in ([x0, g, x0 + t, y1], [x1 - t, g, x1, y1], [x0, y1 - t, x1, y1]):
        rect(ax, r, fc=RC, ec=LINE, lw=.5)
    a, b, d, e = s["gate_person_x"] + s["gate_vehicle_x"]
    for p, q in ((x0, a), (b, d), (e, x1)):
        rect(ax, [p, g, q, g + t], fc=RC, ec=LINE, lw=.5)
    for p, q, n in ((a, b, "人用門扉"), (d, e, "車両門扉（電動シャッター）")):
        ax.plot([p, q], [g + t / 2] * 2, color=DOOR, lw=1)
        ax.text((p + q) / 2, g - 350, n, ha="center", fontsize=7, color=DOOR)
    k = c[c["default"]]
    for r in k["roof_rects"]:
        rect(ax, r, fc="#EFEFEF", ec=FUR, lw=.6)
    for r in k["panels_existing"] + k["panels_new"]:
        rect(ax, r, fc="#C9D6E8", ec="#5B6F8C", lw=.4)
    for r in c["battery_C6"]["units"]:
        rect(ax, r, fc="#BFE3C0", ec=LINE, lw=.6)
    u = c["battery_C6"]["pad"]
    ax.text((u[0] + u[2]) / 2 - 900, (u[1] + u[3]) / 2, "蓄電池", ha="center", fontsize=7)
    ax.text(9400, -7300, f"カーポート {c['default']}\nPV {k['n_panels']}枚 {k['kwp']}kWp", ha="center", va="center", fontsize=9)
    f = M["shell"]["exterior_face"]
    rect(ax, f, fc="#F5EFE3", ec=LINE, lw=1)
    ax.text((f[0] + f[2]) / 2, (f[1] + f[3]) / 2, "建物\n13.19×12.79m", ha="center", va="center", fontsize=11)
    ax.set_title(f"配置図（{s['note']}・{s['area_m2']}㎡）  上が +y（建物の北）", fontsize=11)
    ax.set_xlim(x0 - 600, x1 + 600), ax.set_ylim(y0 - 600, y1 + 600), ax.set_aspect("equal"), ax.axis("off")
    save(fig, out / "site")


def save(fig, base):
    fig.savefig(f"{base}.svg", bbox_inches="tight", metadata={"Date": None})
    fig.savefig(f"{base}.png", bbox_inches="tight", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    M = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "model.json").read_text(encoding="utf-8"))
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "reference"
    out.mkdir(parents=True, exist_ok=True)
    plan(M, "1F", out), plan(M, "2F", out), site(M, out)
    print("出力:", out)
