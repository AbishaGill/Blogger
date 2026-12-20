"""Visual library for the blog bot: featured images and chart-pattern diagrams, drawn in code.

Only matplotlib, numpy and Pillow (installed with matplotlib). Everything is synthetic: no photos, no AI images, no real prices.
Colours come from the Okabe-Ito colour-blind-safe palette and every diagram sits on a white background.
Output is WebP bytes plus pixel size: render_visual(type) and render_featured(title, cluster, blog_name).
"""
import html as htmlmod
import io
import os
import re
import subprocess
import textwrap
import time

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, FancyBboxPatch, Polygon

BULL, BEAR = "#0072B2", "#D55E00"        # blue / vermillion: distinguishable with every common type of colour blindness
INK, MUTED, TREND, KEY = "#1f2933", "#5b6770", "#7b3f98", "#009E73"
NAVY = "#0b2545"
LABEL = "Illustration, not real market data"
MAX_BYTES = 150_000

# type -> (file name without extension, title drawn inside the image, default alt text)
LIBRARY = {
    "head-and-shoulders": ("head-and-shoulders-pattern-example", "Head and shoulders (bearish reversal)", "Head and shoulders pattern with left shoulder, head, right shoulder and neckline"),
    "inverse-head-and-shoulders": ("inverse-head-and-shoulders-pattern-example", "Inverse head and shoulders (bullish reversal)", "Inverse head and shoulders pattern with neckline breakout"),
    "double-top": ("double-top-pattern-example", "Double top (bearish reversal)", "Double top pattern with two equal highs and a neckline break"),
    "double-bottom": ("double-bottom-pattern-example", "Double bottom (bullish reversal)", "Double bottom pattern with two equal lows and a neckline breakout"),
    "ascending-triangle": ("ascending-triangle-pattern-example", "Ascending triangle", "Ascending triangle with flat resistance and rising support"),
    "descending-triangle": ("descending-triangle-pattern-example", "Descending triangle", "Descending triangle with flat support and falling resistance"),
    "symmetrical-triangle": ("symmetrical-triangle-pattern-example", "Symmetrical triangle", "Symmetrical triangle with converging trendlines"),
    "bull-flag": ("bull-flag-pattern-example", "Bull flag (continuation)", "Bull flag pattern with flagpole and downward sloping flag"),
    "bear-flag": ("bear-flag-pattern-example", "Bear flag (continuation)", "Bear flag pattern with flagpole and upward sloping flag"),
    "rising-wedge": ("rising-wedge-pattern-example", "Rising wedge (bearish)", "Rising wedge with converging upward trendlines"),
    "falling-wedge": ("falling-wedge-pattern-example", "Falling wedge (bullish)", "Falling wedge with converging downward trendlines"),
    "cup-and-handle": ("cup-and-handle-pattern-example", "Cup and handle (bullish continuation)", "Cup and handle pattern with rounded base, handle and breakout"),
    "support-and-resistance": ("support-and-resistance-example", "Support and resistance", "Support and resistance levels with repeated price reactions"),
    "trend-channel": ("trend-channel-example", "Trend channel", "Rising trend channel with parallel upper and lower trendlines"),
    "breakout-and-retest": ("breakout-and-retest-example", "Breakout and retest", "Breakout above resistance followed by a retest of the old level"),
    "candlestick-anatomy": ("candlestick-anatomy-diagram", "Candlestick anatomy", "Candlestick anatomy showing open, high, low, close, body and wicks"),
    "doji": ("doji-candlestick-example", "Doji candlestick", "Doji candlestick after a downtrend showing indecision"),
    "hammer": ("hammer-candlestick-example", "Hammer candlestick", "Hammer candlestick with long lower wick and confirmation candle"),
    "engulfing": ("engulfing-candlestick-example", "Bullish and bearish engulfing", "Bullish and bearish engulfing candlestick patterns"),
    "risk-reward-box": ("risk-reward-box-example", "Risk-reward box: entry, stop and target", "Risk reward box showing entry, stop loss and profit target"),
    "position-size-diagram": ("position-size-diagram", "Position size from risk and stop distance", "Position size diagram linking account risk and stop distance"),
}

# Heading words that mean a post explains this pattern (used by the quality gate and the backfill tool).
PATTERN_KEYWORDS = [
    (r"inverse head (?:and|&) shoulders|inverted head (?:and|&) shoulders", "inverse-head-and-shoulders"),
    (r"head (?:and|&) shoulders", "head-and-shoulders"),
    (r"double top", "double-top"), (r"double bottom", "double-bottom"),
    (r"ascending triangle", "ascending-triangle"), (r"descending triangle", "descending-triangle"),
    (r"symmetrical triangle|symmetric triangle", "symmetrical-triangle"),
    (r"bull(?:ish)? flag", "bull-flag"), (r"bear(?:ish)? flag", "bear-flag"),
    (r"rising wedge", "rising-wedge"), (r"falling wedge", "falling-wedge"),
    (r"cup (?:and|&) handle", "cup-and-handle"),
    (r"support (?:and|&) resistance", "support-and-resistance"),
    (r"trend channel|price channel|channel", "trend-channel"),
    (r"breakout (?:and|&) retest|retest", "breakout-and-retest"),
    (r"candlestick anatomy|anatomy of a candle", "candlestick-anatomy"),
    (r"\bdoji\b", "doji"), (r"\bhammer\b", "hammer"), (r"engulfing", "engulfing"),
]


def patterns_in(text):
    """Library types a piece of text (a heading) is about, in order, without duplicates."""
    out = []
    low = text.lower()
    for rx, t in PATTERN_KEYWORDS:
        if re.search(rx, low) and t not in out:
            if t == "head-and-shoulders" and "inverse-head-and-shoulders" in out:
                continue
            out.append(t)
    return out


# ---------- drawing helpers ---------------------------------------------------
def new_fig(title):
    fig = plt.figure(figsize=(8, 4.5), dpi=150, facecolor="white")
    fig.text(0.03, 0.935, title, fontsize=15, fontweight="bold", color=INK, va="center")
    fig.text(0.97, 0.03, LABEL, fontsize=8.5, color=MUTED, ha="right", va="center", style="italic")
    ax = fig.add_axes([0.03, 0.08, 0.94, 0.79])
    ax.axis("off")
    return fig, ax


def candles(ax, rows, x0=0, width=0.62):
    """rows: (open, high, low, close). Blue fill = close above open, orange fill = close below open."""
    for i, (o, h, l, c) in enumerate(rows):
        x, col = x0 + i, (BULL if c >= o else BEAR)
        ax.plot([x, x], [l, h], color=INK, lw=1.0, zorder=3, solid_capstyle="butt")
        lo, hi = min(o, c), max(o, c)
        ax.add_patch(Rectangle((x - width / 2, lo), width, max(hi - lo, 0.45), facecolor=col, edgecolor=INK, lw=0.8, zorder=4))


def path_candles(pts, seed, noise=0.9, wick=1.1):
    """Synthetic candles that follow waypoints (bar index, price on a 0-100 scale). Waypoints stay exact; noise rides between them."""
    rng = np.random.RandomState(seed)
    xs, ys = zip(*pts)
    n = int(xs[-1]) + 1
    base = np.interp(np.arange(n), xs, ys)
    nz = np.convolve(rng.normal(0, noise, n + 2), [0.25, 0.5, 0.25], mode="same")[1:n + 1]
    nz[[int(x) for x in xs]] = 0
    c = base + nz
    o = np.concatenate([[c[0] - 1.0], c[:-1]]) + rng.normal(0, 0.25, n)
    h = np.maximum(o, c) + np.abs(rng.normal(wick, 0.45, n))
    l = np.minimum(o, c) - np.abs(rng.normal(wick, 0.45, n))
    return list(zip(o, h, l, c)), n


def style_line(kind):
    return {"key": dict(color=KEY, lw=2.0, ls="-"), "trend": dict(color=TREND, lw=1.8, ls="--"),
            "level": dict(color=MUTED, lw=1.6, ls=(0, (5, 3)))}[kind]


def note(ax, text, at, point=None, color=INK, ha="center", size=10.5, bold=False):
    kw = dict(fontsize=size, color=color, ha=ha, va="center", fontweight="bold" if bold else "normal",
              bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.85), zorder=8)
    if point is None:
        ax.text(at[0], at[1], text, **kw)
    else:
        ax.annotate(text, xy=point, xytext=at, arrowprops=dict(arrowstyle="-|>", color=color, lw=1.1, shrinkA=2, shrinkB=2), **kw)


def flip(spec):
    """Mirror a pattern vertically (head and shoulders -> inverse head and shoulders)."""
    f = lambda p: (p[0], 100 - p[1])
    s = dict(spec)
    s["pts"] = [f(p) for p in spec["pts"]]
    s["lines"] = [(f(a), f(b), k) for a, b, k in spec["lines"]]
    s["notes"] = [(t, f(a), f(p) if p else None) for t, a, p in spec["notes"]]
    s["zones"] = [(x0, x1, 100 - y1, 100 - y0, c) for x0, x1, y0, y1, c in spec.get("zones", [])]
    return s


def draw_spec(spec, title, seed):
    fig, ax = new_fig(title)
    rows, n = path_candles(spec["pts"], seed, spec.get("noise", 0.9))
    for x0, x1, y0, y1, c in spec.get("zones", []):
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc=c, alpha=0.13, ec="none", zorder=1))
    for a, b, k in spec["lines"]:
        ax.plot([a[0], b[0]], [a[1], b[1]], zorder=2, **style_line(k))
    candles(ax, rows)
    for t, a, p in spec["notes"]:
        note(ax, t, a, p, bold=True)
    ax.set_xlim(-2, max(n + 3, spec.get("xmax", 0)))
    ax.set_ylim(3, 97)
    return fig


# ---------- pattern specs (bar index, price on a made-up 0-100 scale) -----------
HS = dict(pts=[(0, 26), (10, 58), (16, 44), (24, 76), (32, 45), (40, 59), (46, 36), (53, 27)],
          lines=[((6, 43.4), (52, 45.8), "key")],
          notes=[("Left shoulder", (10, 69), (10, 61)), ("Head", (24, 88), (24, 79)), ("Right shoulder", (40, 70), (40, 62)),
                 ("Neckline", (14, 33), (16, 43.6)), ("Breakdown below the neckline", (44, 17), (46, 33))])
DT = dict(pts=[(0, 22), (12, 70), (20, 44), (32, 70), (40, 38), (48, 26)],
          lines=[((8, 44), (50, 44), "key"), ((10, 70), (36, 70), "level")],
          notes=[("First top", (12, 82), (12, 73)), ("Second top, about the same level", (32, 84), (32, 73)),
                 ("Neckline", (22, 31), (22, 43)), ("Breakdown", (42, 23), (40, 36))])
ASC = dict(pts=[(0, 34), (6, 70), (11, 45), (17, 70), (21, 52.5), (27, 70), (30, 59.3), (33, 70), (38, 79), (46, 90)],
           lines=[((4, 70), (46, 70), "level"), ((9, 43.5), (40, 66.8), "trend")],
           notes=[("Flat resistance", (14, 84), (17, 72)), ("Rising support", (24, 36), (23, 54)), ("Breakout above\nresistance", (44, 52), (38, 77))])
SYM = dict(pts=[(0, 52), (5, 80), (10, 35), (15, 72), (19, 42), (23, 65.6), (26, 47.5), (29, 60.8), (34, 69), (42, 82)],
           lines=[((3, 82), (32, 59.6), "trend"), ((8, 33.4), (32, 52.2), "trend")],
           notes=[("Lower highs", (17, 88), (15, 74)), ("Higher lows", (18, 22), (19, 40)), ("Breakout\n(it can go either way)", (38, 45), (34, 68))])
BULLFLAG = dict(pts=[(0, 20), (12, 75), (17, 62.5), (21, 68.5), (24, 57.5), (28, 63.5), (31, 52.5), (38, 72), (46, 90)],
                lines=[((12, 75), (33, 59.9), "trend"), ((12, 66.2), (33, 51.1), "trend")],
                notes=[("Flagpole:\nsharp move", (3, 66), (6, 46)), ("Flag: a small pullback", (26, 85), (24, 66)), ("Breakout", (40, 56), (38, 71))])
RWEDGE = dict(pts=[(0, 20), (4, 40.4), (8, 28), (13, 45.8), (18, 38), (22, 51.2), (27, 47), (31, 56.6), (34, 54), (37, 57.5), (41, 44), (48, 30)],
              lines=[((0, 38), (40, 62), "trend"), ((0, 20), (40, 60), "trend")],
              notes=[("Both lines slope up and close in", (16, 78), (24, 56)), ("Breakdown", (44, 20), (41, 42))])
CUPS = None  # drawn from a formula, see cup()


def cup():
    xs = np.arange(0, 33)
    ys = 40 + 30 * ((xs - 16) / 16.0) ** 2
    pts = [(int(x), float(y)) for x, y in zip(xs, ys)] + [(37, 60), (41, 66), (44, 72), (52, 88)]
    return dict(pts=pts, noise=0.35, lines=[((0, 70), (44, 70), "level")],
                notes=[("Rim (resistance)", (8, 83), (4, 72)), ("Cup: rounded base", (16, 24), (16, 40)),
                       ("Handle: shallow pullback", (38, 44), (37, 59)), ("Breakout", (48, 62), (45, 73))])


SUP = dict(pts=[(0, 50), (6, 70), (12, 32), (18, 69), (24, 31), (30, 70), (36, 31), (42, 48), (46, 72)], noise=0.6,
           lines=[((0, 70), (50, 70), "level"), ((0, 31), (50, 31), "level")],
           zones=[(0, 50, 28, 33, BULL), (0, 50, 68, 73, BEAR)],
           notes=[("Resistance: price turned down here", (20, 86), (18, 71)), ("Support: price turned up here", (14, 16), (12, 30)), ("Break above resistance", (41, 84), (46, 73))])
CHAN = dict(pts=[(0, 20), (5, 36), (9, 25), (15, 47), (19, 35), (25, 57), (29, 45), (35, 67), (39, 55), (45, 77)], noise=0.7,
            lines=[((0, 32), (46, 78), "trend"), ((0, 14), (46, 60), "trend")],
            notes=[("Upper channel line", (10, 68), (15, 47.6)), ("Lower channel line", (31, 29), (29, 43))] )
BRT = dict(pts=[(0, 40), (5, 59), (10, 46), (15, 60), (20, 48), (25, 60), (30, 52), (34, 70), (38, 64), (41, 61), (44, 70), (50, 86)], noise=0.7,
           lines=[((0, 60), (52, 60), "level")],
           notes=[("Resistance", (8, 74), (5, 61)), ("Breakout", (31, 82), (34, 72)), ("Retest: old resistance\nholds as support", (32, 38), (41, 59.5)), ("Continuation", (42, 88), (49, 86))])

SPECS = {
    "head-and-shoulders": (HS, 11), "inverse-head-and-shoulders": (flip(HS), 12), "double-top": (DT, 13), "double-bottom": (flip(DT), 14),
    "ascending-triangle": (ASC, 15), "descending-triangle": (flip(ASC), 16), "symmetrical-triangle": (SYM, 17),
    "bull-flag": (BULLFLAG, 18), "bear-flag": (flip(BULLFLAG), 19), "rising-wedge": (RWEDGE, 20), "falling-wedge": (flip(RWEDGE), 21),
    "support-and-resistance": (SUP, 23), "trend-channel": (CHAN, 24), "breakout-and-retest": (BRT, 25),
}
# labels that read wrongly when mirrored are reworded here
FLIP_TEXT = {
    "inverse-head-and-shoulders": {"Breakdown below the neckline": "Breakout above the neckline"},
    "double-bottom": {"First top": "First bottom", "Second top, about the same level": "Second bottom, about the same level", "Breakdown": "Breakout"},
    "descending-triangle": {"Flat resistance": "Flat support", "Rising support": "Falling resistance", "Breakout above\nresistance": "Breakdown below\nsupport"},
    "bear-flag": {"Breakout": "Breakdown", "Flagpole:\nsharp move": "Flagpole:\nsharp drop"},
    "falling-wedge": {"Both lines slope up and close in": "Both lines slope down and close in", "Breakdown": "Breakout"},
}


def reword(t, key):
    return FLIP_TEXT.get(key, {}).get(t, t)


def render_pattern(key, title):
    spec, seed = SPECS[key]
    if key in FLIP_TEXT:
        spec = dict(spec)
        spec["notes"] = [(reword(t, key), a, p) for t, a, p in spec["notes"]]
    return draw_spec(spec, title, seed)


def render_cup(key, title):
    return draw_spec(cup(), title, 22)


# ---------- candlestick and risk diagrams --------------------------------------
def render_anatomy(key, title):
    fig, ax = new_fig(title)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    candles(ax, [(3, 8.5, 1.5, 7)], x0=2.6, width=1.3)      # bullish: opens low, closes high
    candles(ax, [(7, 8.5, 1.5, 3)], x0=7.4, width=1.3)      # bearish: opens high, closes low
    for t, y, x in [("High", 8.5, 3.5), ("Close", 7, 3.5), ("Open", 3, 3.5), ("Low", 1.5, 3.5)]:
        ax.annotate(t, xy=(3.3 if t in ("Close", "Open") else 2.65, y), xytext=(0.3, y), fontsize=11, fontweight="bold", va="center",
                    arrowprops=dict(arrowstyle="-", color=MUTED, lw=1))
    for t, y in [("High", 8.5), ("Open", 7), ("Close", 3), ("Low", 1.5)]:
        ax.annotate(t, xy=(7.4 + (0.7 if t in ("Open", "Close") else 0.0), y), xytext=(9.2, y), fontsize=11, fontweight="bold", va="center",
                    arrowprops=dict(arrowstyle="-", color=MUTED, lw=1))
    ax.text(5.0, 8.1, "Upper wick", fontsize=10, ha="center", color=INK)
    ax.text(5.0, 5.0, "Body", fontsize=10, ha="center", color=INK)
    ax.text(5.0, 2.0, "Lower wick", fontsize=10, ha="center", color=INK)
    ax.text(2.6, 0.45, "Bullish candle\nclose above open", fontsize=10, ha="center", color=BULL, fontweight="bold")
    ax.text(7.4, 0.45, "Bearish candle\nclose below open", fontsize=10, ha="center", color=BEAR, fontweight="bold")
    return fig


def _down(start, n, step):
    rows, p = [], start
    for _ in range(n):
        rows.append((p, p + 2.0, p - step - 2.2, p - step))
        p -= step
    return rows, p


def render_doji(key, title):
    fig, ax = new_fig(title)
    rows, p = _down(72, 4, 6)
    rows += [(p + 0.1, p + 8, p - 8, p - 0.2), (p - 0.5, p + 11, p - 2, p + 9), (p + 9, p + 20, p + 7, p + 18)]
    candles(ax, rows)
    ax.set_xlim(-1.5, 8.5)
    ax.set_ylim(20, 100)
    d = p - 0.2
    note(ax, "Doji: open and close almost equal", (3.6, 92), (4, p + 8.5), bold=True)
    note(ax, "Small body", (6.3, 35), (4.15, d - 0.6), ha="center")
    note(ax, "Wicks show both sides tried to move price", (1.2, 27), (3.95, p - 6), ha="center")
    note(ax, "Indecision, not a signal on its own", (1.6, 85), None, color=MUTED, size=10)
    return fig


def render_hammer(key, title):
    fig, ax = new_fig(title)
    rows, p = _down(76, 4, 6)
    rows += [(p + 0.4, p + 1.4, p - 15, p + 1.0), (p + 1.0, p + 14, p, p + 12)]
    candles(ax, rows)
    ax.set_xlim(-1.5, 7.5)
    ax.set_ylim(20, 100)
    note(ax, "Hammer: small body near the high", (2.2, 88), (4, p + 1.6), bold=True)
    note(ax, "Long lower wick", (1.4, 32), (3.95, p - 10), bold=True)
    note(ax, "Confirmation: the next candle\ncloses higher", (6.0, 40), (5.05, p + 6), bold=False)
    return fig


def render_engulfing(key, title):
    fig = plt.figure(figsize=(8, 4.5), dpi=150, facecolor="white")
    fig.text(0.03, 0.935, title, fontsize=15, fontweight="bold", color=INK, va="center")
    fig.text(0.97, 0.03, LABEL, fontsize=8.5, color=MUTED, ha="right", va="center", style="italic")
    for i, (bull, ttl) in enumerate([(True, "Bullish engulfing"), (False, "Bearish engulfing")]):
        ax = fig.add_axes([0.03 + i * 0.49, 0.08, 0.45, 0.79])
        ax.axis("off")
        if bull:
            rows = [(80, 82, 70, 72), (72, 74, 62, 64), (64, 66, 54, 56), (55, 56.5, 47, 49), (47.5, 66, 45.5, 64)]
            t1, t2 = "Small bearish candle", "Large bullish candle\nengulfs the body"
            c = BULL
        else:
            rows = [(30, 40, 28, 38), (38, 48, 36, 46), (46, 56, 44, 54), (53, 62, 51.5, 60.5), (62, 63.5, 40, 42)]
            t1, t2 = "Small bullish candle", "Large bearish candle\nengulfs the body"
            c = BEAR
        candles(ax, rows)
        ax.set_xlim(-1, 5)
        ax.set_ylim(25, 95)
        ax.text(2.0, 90, ttl, ha="center", fontsize=12, fontweight="bold", color=c)
        if bull:
            note(ax, t1, (1.2, 38), (3, 50.5), size=9.5)
            note(ax, t2, (3.1, 83), (4, 65), size=9.5)
        else:
            note(ax, t1, (1.2, 74), (3, 61), size=9.5)
            note(ax, t2, (3.1, 32), (4, 43), size=9.5)
    return fig


def render_rrbox(key, title):
    fig, ax = new_fig(title)
    pts = [(0, 30), (6, 40), (10, 35), (16, 46), (20, 41), (26, 52), (30, 50)]
    rows, n = path_candles(pts, 31, 0.6)
    ax.add_patch(Rectangle((30, 50), 17, 20, fc=BULL, alpha=0.18, ec=BULL, lw=1.2, zorder=1))
    ax.add_patch(Rectangle((30, 40), 17, 10, fc=BEAR, alpha=0.18, ec=BEAR, lw=1.2, hatch="//", zorder=1))
    candles(ax, rows)
    ax.plot([0, 47], [50, 50], color=INK, lw=1.6, zorder=2)
    for t, y, col in [("Target", 70, BULL), ("Entry", 50, INK), ("Stop", 40, BEAR)]:
        ax.text(48, y, t, fontsize=11, fontweight="bold", color=col, va="center")
    ax.text(38.5, 60, "Reward", fontsize=12, fontweight="bold", color=BULL, ha="center", va="center")
    ax.text(38.5, 45, "Risk", fontsize=12, fontweight="bold", color=BEAR, ha="center", va="center")
    note(ax, "Example: the reward is twice the risk (2 : 1)", (16, 78), None, color=INK, bold=True)
    note(ax, "Stop sits where the trade idea is wrong", (14, 22), (30, 40), size=9.5)
    ax.set_xlim(-2, 56)
    ax.set_ylim(15, 92)
    return fig


def render_possize(key, title):
    fig, ax = new_fig(title)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.add_patch(FancyBboxPatch((0.4, 2.6), 2.4, 5.6, boxstyle="round,pad=0.05", fc="#eef3f8", ec=INK, lw=1.4))
    ax.add_patch(Rectangle((0.4, 6.9), 2.4, 1.3, fc=BEAR, alpha=0.35, ec=BEAR, hatch="//", lw=1.2))
    ax.text(1.6, 4.9, "Account", ha="center", fontsize=13, fontweight="bold", color=INK)
    ax.text(1.6, 7.55, "Amount risked", ha="center", fontsize=10, fontweight="bold", color=INK, va="center")
    ax.text(1.6, 2.1, "Risk a small, fixed share\nof the account per trade", ha="center", fontsize=9.5, color=MUTED, va="center")
    ax.annotate("", xy=(4.4, 5.0), xytext=(3.2, 5.0), arrowprops=dict(arrowstyle="-|>", color=INK, lw=2))
    ax.text(3.8, 5.6, "÷", fontsize=22, ha="center", va="center", color=INK)
    # mini price diagram: entry and stop with the distance between them
    ax.plot([5.0, 9.4], [6.8, 6.8], color=INK, lw=2)
    ax.plot([5.0, 9.4], [3.4, 3.4], color=BEAR, lw=2, ls=(0, (5, 3)))
    ax.text(9.5, 6.8, "Entry", fontsize=11, fontweight="bold", va="center")
    ax.text(9.5, 3.4, "Stop", fontsize=11, fontweight="bold", va="center", color=BEAR)
    ax.annotate("", xy=(5.6, 3.5), xytext=(5.6, 6.7), arrowprops=dict(arrowstyle="<|-|>", color=KEY, lw=2))
    ax.text(5.9, 5.1, "Stop distance", fontsize=10.5, fontweight="bold", color=KEY, va="center")
    ax.add_patch(FancyBboxPatch((0.4, 0.15), 9.2, 1.1, boxstyle="round,pad=0.05", fc="white", ec=INK, lw=1.2))
    ax.text(5.0, 0.7, "Position size  =  amount risked  ÷  (stop distance × value per point)", ha="center", va="center", fontsize=10.5, fontweight="bold", color=INK)
    ax.set_ylim(-0.2, 9.4)
    return fig


RENDERERS = {k: (lambda key, title: render_pattern(key, title)) for k in SPECS}
RENDERERS.update({"cup-and-handle": render_cup, "candlestick-anatomy": render_anatomy, "doji": render_doji, "hammer": render_hammer,
                  "engulfing": render_engulfing, "risk-reward-box": render_rrbox, "position-size-diagram": render_possize})
assert set(RENDERERS) == set(LIBRARY), set(LIBRARY) ^ set(RENDERERS)


# ---------- output -------------------------------------------------------------
def to_webp(fig, size_px):
    """Figure -> (WebP bytes, width, height), re-encoded at lower quality until it is under MAX_BYTES."""
    from PIL import Image
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=fig.dpi, facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    im = Image.open(buf).convert("RGB")
    if im.size != size_px:
        im = im.resize(size_px, Image.LANCZOS)
    for q in (82, 74, 66, 58, 50):
        out = io.BytesIO()
        im.save(out, format="WEBP", quality=q, method=6)
        if out.tell() <= MAX_BYTES:
            break
    return out.getvalue(), im.size[0], im.size[1]


def render_visual(vtype):
    """Diagram for a library type -> (webp bytes, width, height). Always 1200 x 675."""
    if vtype not in LIBRARY:
        raise KeyError(vtype)
    return to_webp(RENDERERS[vtype](vtype, LIBRARY[vtype][1]), (1200, 675))


def render_featured(title, cluster, blog_name):
    """Branded 1200 x 630 featured image: post title, cluster name and blog name, drawn with text and shapes."""
    fig = plt.figure(figsize=(12, 6.3), dpi=100, facecolor=NAVY)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1200)
    ax.set_ylim(0, 630)
    ax.axis("off")
    ax.add_patch(Rectangle((0, 0), 18, 630, fc="#2ec4b6", ec="none"))
    rng = np.random.RandomState(sum(map(ord, title)) % 1000)          # faint candle motif, different for every post
    x, y = 760, 150 + rng.randint(0, 120)
    for _ in range(16):
        step = rng.normal(8, 26)
        o, c = y, y + step
        h, l = max(o, c) + rng.uniform(8, 26), min(o, c) - rng.uniform(8, 26)
        col = "#5aa9e6" if c >= o else "#f4a261"
        ax.plot([x + 10, x + 10], [l, h], color=col, lw=2, alpha=0.28)
        ax.add_patch(Rectangle((x, min(o, c)), 20, max(abs(step), 4), fc=col, ec="none", alpha=0.28))
        x, y = x + 27, max(90, min(520, c))
    ax.text(70, 540, cluster.upper(), fontsize=19, color="#7fe0d4", fontweight="bold", va="center")
    ax.plot([70, 210], [506, 506], color="#2ec4b6", lw=3)
    size = 54
    lines = textwrap.wrap(title, width=22)
    while (len(lines) > 4 or max(len(l) for l in lines) * size * 0.56 > 880) and size > 34:
        size -= 4
        lines = textwrap.wrap(title, width=int(1000 / (size * 0.55)))
    top = 440 if len(lines) < 4 else 450
    for i, ln in enumerate(lines[:4]):
        ax.text(70, top - i * size * 1.22, ln, fontsize=size * 0.72, color="white", fontweight="bold", va="center")
    ax.text(70, 62, blog_name, fontsize=20, color="#c8d6e5", va="center")
    ax.text(1150, 62, "Educational content, not financial advice", fontsize=13, color="#8fa3b8", va="center", ha="right")
    return to_webp(fig, (1200, 630))


# ---------- HTML and hosting ----------------------------------------------------
LABEL_WORDS = re.compile(r"\bneeds-review\b", re.I)


def clean_alt(text, limit=125):
    """Alt text for an image: HTML entities unescaped (figure_html escapes once), no labels, no stray punctuation, at most `limit` characters."""
    t = htmlmod.unescape(htmlmod.unescape(str(text or "")))      # twice: titles that came back from the API may be escaped already
    t = LABEL_WORDS.sub("", t)
    t = " ".join(t.split()).strip(" :-|,;")
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0].rstrip(" :-|,;")
    return t


def featured_alt(title):
    """The featured image is a branded cover card that shows the article title, so the alt text says exactly that (no cluster name, no labels)."""
    return clean_alt("Cover image with the article title: " + clean_alt(title, 90))


def attr_escape(s):
    """Escape for a double-quoted HTML attribute: & < > and the double quote only. An apostrophe stays a plain apostrophe (no &#x27;)."""
    return htmlmod.escape(s, quote=False).replace('"', "&quot;")


def figure_html(url, alt, w, h, caption, featured=False):
    """figure + figcaption with width/height (reserves space, so no layout shift). Everything below the featured image is lazy."""
    load = 'fetchpriority="high"' if featured else 'loading="lazy" decoding="async"'
    cap = ('<figcaption style="font-size:13px;line-height:1.4;color:#555;margin-top:6px">%s</figcaption>' % htmlmod.escape(caption)) if caption else ""
    return ('<figure style="margin:22px 0;text-align:center"><img src="%s" alt="%s" width="%d" height="%d" %s '
            'style="max-width:100%%;height:auto"/>%s</figure>' % (url, attr_escape(alt), w, h, load, cap))


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, timeout=180)


def cdn_url(repo, sha, folder, name):
    return "https://cdn.jsdelivr.net/gh/%s@%s/%s/%s" % (repo, sha, folder, name)


def host_images(files, repo, folder="assets", wait=True):
    """Commit images under assets/, push, and build jsDelivr URLs pinned to the commit SHA (so caching never serves an old file).
    files: [(name, bytes, w, h)]. Returns ({name: url}, None) on success or ({}, reason) on any failure. Never raises."""
    try:
        import requests
        os.makedirs(folder, exist_ok=True)
        changed = False
        for name, data, _, _ in files:
            p = os.path.join(folder, name)
            if not (os.path.exists(p) and open(p, "rb").read() == data):
                open(p, "wb").write(data)
                changed = True
        if changed:
            _git("add", folder)
            r = _git("-c", "user.name=bot", "-c", "user.email=bot@users.noreply.github.com", "commit", "-m", "Add post images")
            if r.returncode != 0:
                return {}, "git commit failed: " + r.stderr.strip()[:120]
        for attempt in range(3):
            pr = _git("push")
            if pr.returncode == 0:
                break
            _git("pull", "--rebase")
        else:
            return {}, "git push failed: " + pr.stderr.strip()[:120]
        sha = _git("rev-parse", "HEAD").stdout.strip()
        urls = {name: cdn_url(repo, sha, folder, name) for name, _, _, _ in files}
        if wait:
            for name, u in urls.items():
                ok = False
                deadline = time.time() + 120            # a brand-new commit can take a while to reach the CDN: retry for up to 2 minutes
                while True:
                    try:
                        r = requests.get(u, timeout=20)
                        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                            ok = True
                            break
                    except Exception:
                        pass
                    if time.time() >= deadline:
                        break
                    time.sleep(6)
                if not ok:
                    return {}, "image URL did not return HTTP 200 within 2 minutes: " + u
        return urls, None
    except Exception as e:
        return {}, "hosting error: " + str(e)[:120]
