#!/usr/bin/env python3
"""
Builds every image in assets/ for the github.com/TheParthi profile README.

THE LOOK: a blocky game HUD. The profile reads as a player card in a voxel
world - a sky-and-grass title screen, chunky stone panels with a visible block
thickness underneath, quest cards for projects, a loot inventory for the
stack, and a stats screen for the live GitHub data. All of it is original
drawing; no game's name, logo, font or characters are used.

  static   hero, work, store buttons, stack, quests, section headers, buttons
  live     activity, languages, footer - from the GitHub GraphQL API

Run nightly by .github/workflows/profile.yml. Locally:  python3 scripts/build.py

Auth: GITHUB_TOKEN when set (the Action); otherwise the `gh` CLI, so a local run
never handles a token. If the API is unreachable the live cards are LEFT AS
THEY ARE rather than overwritten with zeros.

Standard library only - the Action needs no pip install.

THE PAGE GRID
-------------
GitHub lays a profile README out in a ~846px column and puts whitespace between
inline images. Every SVG is drawn on one grid: PAGE units wide, the same
transparent PAD left and right, row items exact fractions of PAGE. Placed at
100% / 50% / 33.33% / 25% with no whitespace between the tags, every outer
edge lines up and every gutter is 2 * PAD.

TYPE
----
An SVG shown through <img> cannot load web fonts. The blocky display type is
therefore drawn: a 5x7 bitmap font rendered as one <path> per string
(horizontal runs merged), so headings look the same on every machine. Body copy
uses the system UI font.

MOTION
------
Only CSS @keyframes inside each SVG (GitHub strips scripts). Motion is kept to
a handful of small animated groups per card - bobbing blocks, a spinning coin,
a blinking PRESS START, a filling XP bar, one shine sweep - never hundreds of
animated nodes. No SVG filters anywhere: depth comes from drawn block faces.
Every card carries prefers-reduced-motion: reduce, which stops all animation
and leaves each element in its finished, readable state.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

LOGIN = "TheParthi"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
SRC = OUT / "src"

# Repos that are someone else's code committed in bulk (Hugging Face's
# transformers, a BNB Chain toolkit). Left in, they were 92% of every byte
# counted and the language bar described other people's work.
VENDORED = {"transformers", "chain_tool_kit"}

# ── Grid ─────────────────────────────────────────────────────────────────────
PAGE, PAD = 1224, 12                # divisible by 2, 3 and 4
FULL = PAGE - 2 * PAD               # 1200
HALF = PAGE // 2 - 2 * PAD          # 588
THIRD = PAGE // 3 - 2 * PAD         # 384
QUARTER = PAGE // 4 - 2 * PAD       # 282
DEPTH = 8                           # visible block thickness under every panel

# ── Tokens ───────────────────────────────────────────────────────────────────
# Stone panels are neutral grey (no hue tint); colour comes from game pickups.
STONE, STONE_EDGE, SLOT = "#2E3138", "#17181C", "#24262C"
TEXT, MUTED, DIM = "#F4F5F7", "#B9BDC7", "#8A8F9C"
GOLD, GOLD_LO = "#FFC83D", "#C98A12"
RED, BLUE, GREEN, ORANGE, PINK, TEAL = "#FF5A5F", "#3B9CFF", "#46D369", "#FF8A3D", "#FF6FB5", "#2DD4BF"
GRASS, GRASS_LO, DIRT, DIRT_LO = "#5CCB5F", "#3E9E46", "#8A5A33", "#6B4426"
SKY0, SKY1 = "#3FA9FF", "#A8DEFF"

SANS = "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"

# Coin-gold heat scale for the contribution grid: an empty slot, then copper to gold.
HEAT = [SLOT, "#5A4520", "#9A6E1A", GOLD, "#FFE9A6"]


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def text_width(s: str, size: float, bold=False) -> float:
    """SVG cannot measure text, so estimate generously."""
    return len(s) * size * (0.6 if bold else 0.56)


def wrap(s: str, limit: int) -> list[str]:
    lines, cur = [], ""
    for word in s.split():
        if cur and len(cur) + 1 + len(word) > limit:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return lines


def data_uri(name: str) -> str:
    # An SVG shown through <img> fetches nothing external; images must be inlined.
    return "data:image/png;base64," + base64.b64encode((SRC / name).read_bytes()).decode()


def write(name: str, svg: str):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(svg, encoding="utf-8")
    print(f"  wrote assets/{name}  ({len(svg.encode()) / 1024:.1f} KB)")


def shade(hexc: str, k: float) -> str:
    """k > 0 lightens toward white, k < 0 darkens toward black."""
    r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
    if k >= 0:
        r, g, b = (round(c + (255 - c) * k) for c in (r, g, b))
    else:
        r, g, b = (round(c * (1 + k)) for c in (r, g, b))
    return f"#{r:02X}{g:02X}{b:02X}"


# ── Pixel font (5x7) ─────────────────────────────────────────────────────────
GLYPHS = {
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 10001 11001 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111", "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    "/": "00001 00010 00010 00100 01000 01000 10000", ".": "00000 00000 00000 00000 00000 01100 01100",
    ",": "00000 00000 00000 00000 01100 01100 01000", "-": "00000 00000 00000 11111 00000 00000 00000",
    "+": "00000 00100 00100 11111 00100 00100 00000", ":": "00000 01100 01100 00000 01100 01100 00000",
    ">": "01000 00100 00010 00001 00010 00100 01000", "!": "00100 00100 00100 00100 00100 00000 00100",
    "?": "01110 10001 00001 00010 00100 00000 00100", " ": "00000 00000 00000 00000 00000 00000 00000",
}


def pix_width(s: str, k: float) -> float:
    return max(len(s) * 6 * k - k, 0)


def pix_d(s: str, x: float, y: float, k: float) -> str:
    """Path data for `s` in the pixel font, top-left at (x, y), k units per dot."""
    out = []
    for ci, ch in enumerate(s.upper()):
        rows = GLYPHS.get(ch, GLYPHS["?"]).split()
        ox = x + ci * 6 * k
        for ry, row in enumerate(rows):
            cx = 0
            while cx < 5:
                if row[cx] == "1":
                    run = 1
                    while cx + run < 5 and row[cx + run] == "1":
                        run += 1
                    out.append(f"M{ox + cx * k:g} {y + ry * k:g}h{run * k:g}v{k:g}h{-run * k:g}z")
                    cx += run
                else:
                    cx += 1
    return "".join(out)


def pix(s, x, y, k, fill, shadow=None, anchor="start", cls=""):
    """Pixel text, optionally with a drop shadow for the blocky extrusion."""
    if anchor == "end":
        x -= pix_width(s, k)
    elif anchor == "middle":
        x -= pix_width(s, k) / 2
    c = f' class="{cls}"' if cls else ""
    sh = f'<path d="{pix_d(s, x + k * 0.75, y + k * 0.75, k)}" fill="{shadow}"/>' if shadow else ""
    return f'<g{c}>{sh}<path d="{pix_d(s, x, y, k)}" fill="{fill}"/></g>'


# ── Shared motion ────────────────────────────────────────────────────────────
MOTION = (
    ".a{transform-box:fill-box;transform-origin:center}"
    ".bob{animation:bob 3.2s ease-in-out infinite}"
    ".bob2{animation:bob 3.2s ease-in-out -1.1s infinite}"
    ".bob3{animation:bob 3.2s ease-in-out -2.2s infinite}"
    ".blink{animation:blink 1.1s steps(1) infinite}"
    ".spin{animation:spin 1.6s linear infinite}"
    ".pop{animation:pop .5s cubic-bezier(.3,1.6,.5,1) backwards}"
    ".fill{transform-box:fill-box;transform-origin:left center;animation:fill 1.6s cubic-bezier(.2,.8,.2,1) .3s backwards}"
    "@keyframes bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-9px)}}"
    "@keyframes blink{0%{opacity:1}50%{opacity:0}}"
    "@keyframes spin{0%,100%{transform:scaleX(1)}25%{transform:scaleX(.12)}50%{transform:scaleX(-1)}75%{transform:scaleX(.12)}}"
    "@keyframes pop{0%{transform:scale(0)}100%{transform:scale(1)}}"
    "@keyframes fill{0%{transform:scaleX(0)}100%{transform:scaleX(1)}}"
    # floating-block shadows shrink as the block rises, in step with bob/bob2/bob3
    ".bs{animation:bs 3.2s ease-in-out infinite}.bs2{animation:bs 3.2s ease-in-out -1.1s infinite}"
    ".bs3{animation:bs 3.2s ease-in-out -2.2s infinite}"
    "@keyframes bs{0%,100%{transform:scale(1);opacity:1}50%{transform:scale(.72);opacity:.6}}"
    # a block that gets bumped from below every few seconds
    ".bump{animation:bump 3s ease-out infinite}"
    "@keyframes bump{0%,78%,92%,100%{transform:translateY(0)}84%{transform:translateY(-9px)}}"
    "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
)

# Shared by every card: a soft top gloss for panels and a soft contact shadow.
SHARED_DEFS = (
    '<linearGradient id="gl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".1"/>'
    '<stop offset=".5" stop-color="#fff" stop-opacity="0"/></linearGradient>'
    '<radialGradient id="sd"><stop offset="0" stop-color="#000" stop-opacity=".38"/>'
    '<stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>'
)


def shine_css(w: float, period=5.0, delay=0.0) -> str:
    """One light sweep across a surface w wide, then a long rest."""
    return (f".sh{{animation:sh {period}s ease-in-out {delay}s infinite}}"
            f"@keyframes sh{{0%{{transform:translateX(-120px) skewX(-20deg)}}"
            f"28%,100%{{transform:translateX({w + 120:g}px) skewX(-20deg)}}}}")


def svg_root(W, H, label, body, css="", defs=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'role="img" aria-label="{esc(label)}"><title>{esc(label)}</title>'
            f'<style>{MOTION}{css}</style><defs>{SHARED_DEFS}{defs}</defs>{body}</svg>')


# ── Frame: a stone block with visible thickness ──────────────────────────────
def panel(cw, h, inner, *, label, color=STONE, css="", defs="", tab=None, tab_color=GOLD, face_cls=""):
    """A chunky block panel cw x h, with DEPTH units of block side beneath it.

    `inner` is drawn in panel coordinates (0..cw, 0..h). `tab` is pixel text
    for the HUD tab on the top-left corner. `face_cls` animates the top face
    on its own (a button press) while the block side stays put."""
    W, H = cw + 2 * PAD, h + DEPTH
    hi, lo = shade(color, 0.12), shade(color, -0.32)
    base = f'<rect y="{DEPTH}" width="{cw}" height="{h}" rx="6" fill="{STONE_EDGE}"/>'
    body = [
        f'<rect width="{cw}" height="{h}" rx="6" fill="{color}"/>',
        f'<rect width="{cw}" height="{min(h, 220)}" rx="6" fill="url(#gl)"/>',
        f'<rect x="3" y="3" width="{cw - 6}" height="5" rx="2" fill="{hi}"/>',
        f'<rect x="3" y="{h - 7}" width="{cw - 6}" height="4" rx="2" fill="{lo}"/>',
        f'<rect x="1" y="1" width="{cw - 2}" height="{h - 2}" rx="5" fill="none" stroke="#000" stroke-opacity=".35" stroke-width="2"/>',
    ]
    if tab:
        tw = pix_width(tab, 3) + 28
        body += [f'<rect x="20" y="20" width="{tw:g}" height="34" rx="3" fill="{shade(tab_color, -0.35)}"/>',
                 f'<rect x="20" y="18" width="{tw:g}" height="32" rx="3" fill="{tab_color}"/>',
                 pix(tab, 34, 23.5, 3, "#1A1B1F")]
    body.append(inner)
    face = "".join(body)
    if face_cls:
        face = f'<g class="{face_cls}">{face}</g>'
    return svg_root(W, H, label, f'<g transform="translate({PAD},0)">{base}{face}</g>', css, defs)


def cube(x, y, s, top, cls=""):
    """A glossy isometric voxel. (x, y) is the centre of the top face; s is half-width."""
    left, right = shade(top, -0.28), shade(top, -0.45)
    c = f' class="{cls}"' if cls else ""
    return (f'<g{c}>'
            f'<path d="M{x} {y - s / 2:g}L{x + s} {y}L{x} {y + s / 2:g}L{x - s} {y}Z" fill="{top}"/>'
            f'<path d="M{x - s} {y}L{x} {y + s / 2:g}V{y + s * 1.5:g}L{x - s} {y + s}Z" fill="{left}"/>'
            f'<path d="M{x + s} {y}L{x} {y + s / 2:g}V{y + s * 1.5:g}L{x + s} {y + s}Z" fill="{right}"/>'
            f'<path d="M{x} {y - s / 2:g}L{x + s / 2:g} {y - s / 4:g}L{x} {y:g}L{x - s / 2:g} {y - s / 4:g}Z" '
            f'fill="#fff" fill-opacity=".28"/>'
            f'<path d="M{x - s} {y}L{x - s * 0.82:g} {y + s * 0.09:g}V{y + s * 0.95:g}L{x - s} {y + s * 0.86:g}Z" '
            f'fill="#fff" fill-opacity=".18"/>'
            f'</g>')


def float_cube(x, y, s, top, n, ground):
    """A voxel hovering above `ground`, with a contact shadow that breathes with it."""
    sfx = ["", "2", "3"][n % 3]
    return (f'<ellipse class="a bs{sfx}" cx="{x}" cy="{ground}" rx="{s * 1.1:g}" ry="{s * 0.28:g}" fill="url(#sd)"/>'
            f'<g class="a bob{sfx}">{cube(x, y, s, top)}</g>')


def qblock(x, y, s=48, cls=""):
    """A floating "?" block: gold face, corner rivets, a drawn question mark."""
    k = s / 16
    c = f' class="{cls}"' if cls else ""
    riv = "".join(f'<rect x="{x + dx:g}" y="{y + dy:g}" width="{k:g}" height="{k:g}" fill="#8A5A00"/>'
                  for dx in (2 * k, s - 3 * k) for dy in (2 * k, s - 3 * k))
    q = s / 12
    return (f'<g{c}><rect x="{x}" y="{y + k:g}" width="{s}" height="{s}" rx="{k:g}" fill="#7A4C00"/>'
            f'<rect x="{x}" y="{y}" width="{s}" height="{s}" rx="{k:g}" fill="{GOLD}"/>'
            f'<rect x="{x + k:g}" y="{y + k:g}" width="{s - 2 * k:g}" height="{1.5 * k:g}" fill="#fff" fill-opacity=".45"/>'
            f'<rect x="{x}" y="{y + s - 2 * k:g}" width="{s}" height="{2 * k:g}" fill="#000" fill-opacity=".18"/>'
            f'{riv}{pix("?", x + s / 2 - 2.5 * q, y + s / 2 - 3.5 * q, q, "#8A5A00", shadow="#FFE9A6")}</g>')


def brick(x, y, s=48):
    """A terracotta brick block with mortar lines."""
    m = "#7E3A16"
    return (f'<rect x="{x}" y="{y}" width="{s}" height="{s}" fill="#C8642E"/>'
            f'<path d="M{x} {y + s / 2 - 1.5:g}h{s}v3h-{s}zM{x + s / 2 - 1.5:g} {y}h3v{s / 2:g}h-3z'
            f'M{x + s / 4 - 1.5:g} {y + s / 2:g}h3v{s / 2:g}h-3zM{x + 3 * s / 4 - 1.5:g} {y + s / 2:g}h3v{s / 2:g}h-3z" fill="{m}"/>'
            f'<rect x="{x}" y="{y}" width="{s}" height="3" fill="#fff" fill-opacity=".3"/>'
            f'<rect x="{x}" y="{y + s - 3}" width="{s}" height="3" fill="{m}"/>')


def pipe(x, top, bottom, w=64):
    """A plain green tube standing on the ground."""
    rim = 26
    bh = bottom - top - rim
    return (f'<rect x="{x + 6}" y="{top + rim}" width="{w - 12}" height="{bh}" fill="#2E9E3E"/>'
            f'<rect x="{x + 12}" y="{top + rim}" width="9" height="{bh}" fill="#86E591"/>'
            f'<rect x="{x + w - 22}" y="{top + rim}" width="10" height="{bh}" fill="#1E6B2A"/>'
            f'<rect x="{x}" y="{top}" width="{w}" height="{rim}" rx="3" fill="#3DBB4C"/>'
            f'<rect x="{x + 6}" y="{top + 4}" width="9" height="{rim - 8}" fill="#9BEDA5"/>'
            f'<rect x="{x + w - 15}" y="{top + 4}" width="9" height="{rim - 8}" fill="#25803A"/>'
            f'<rect x="{x + 1}" y="{top + 1}" width="{w - 2}" height="{rim - 2}" rx="3" fill="none" stroke="#0F3D1C" stroke-width="2"/>'
            f'<rect x="{x + 7}" y="{top + rim}" width="{w - 14}" height="{bh}" fill="none" stroke="#0F3D1C" stroke-width="2"/>')


def coin(cx, cy, r=13, cls="a spin"):
    return (f'<g class="{cls}"><circle cx="{cx}" cy="{cy}" r="{r}" fill="{GOLD_LO}"/>'
            f'<circle cx="{cx}" cy="{cy - 1.5}" r="{r - 1.5}" fill="{GOLD}"/>'
            f'<rect x="{cx - 2.5}" y="{cy - r * 0.55 - 1.5:g}" width="5" height="{r * 1.1:g}" fill="{GOLD_LO}"/></g>')


def loot(x, y, label, color, size=17, h=38):
    """A loot chip: a bevelled inventory slot with a coloured rarity gem."""
    w = text_width(label, size, bold=True) + 50
    svg = (f'<g transform="translate({x:g},{y:g})">'
           f'<rect y="3" width="{w:g}" height="{h}" rx="4" fill="#000" fill-opacity=".45"/>'
           f'<rect width="{w:g}" height="{h}" rx="4" fill="{SLOT}"/>'
           f'<rect x="1" y="1" width="{w - 2:g}" height="{h - 2}" rx="3" fill="none" stroke="{color}" stroke-opacity=".55" stroke-width="2"/>'
           f'<path d="M20 {h / 2 - 7:g}L27 {h / 2:g}L20 {h / 2 + 7:g}L13 {h / 2:g}Z" fill="{color}"/>'
           f'<path d="M20 {h / 2 - 7:g}L27 {h / 2:g}H13Z" fill="#fff" fill-opacity=".35"/>'
           f'<text x="36" y="{h / 2 + size * 0.36:g}" font-family="{SANS}" font-size="{size}" font-weight="650" '
           f'fill="{TEXT}">{esc(label)}</text></g>')
    return svg, w


def loot_flow(items, x0, y0, max_w, *, size=17, gap=10, row=48):
    out, x, y = [], x0, y0
    for label, color in items:
        w = text_width(label, size, bold=True) + 50
        if x > x0 and x + w > x0 + max_w:
            x, y = x0, y + row
        s, w = loot(x, y, label, color, size=size)
        out.append(s)
        x += w + gap
    return "".join(out), y + 41


# ── Icons (24-unit grid, stroked) ────────────────────────────────────────────
ICONS = {
    "shield": '<path d="M12 3l7 3v6c0 4.6-3 8-7 9-4-1-7-4.4-7-9V6l7-3z"/><path d="M9 12l2.2 2.2L15.5 10"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M3.5 7.5l8.5 6 8.5-6"/>',
    "link": '<path d="M10 14a4.2 4.2 0 0 0 6 0l3-3a4.2 4.2 0 0 0-6-6l-1.2 1.2"/><path d="M14 10a4.2 4.2 0 0 0-6 0l-3 3a4.2 4.2 0 0 0 6 6l1.2-1.2"/>',
    "cloud": '<path d="M7 18.5h10.2a4.2 4.2 0 0 0 .6-8.4A6.2 6.2 0 0 0 6 9.6a4.5 4.5 0 0 0 1 8.9z"/><path d="M12 15.5v-5M9.8 12.6L12 10.4l2.2 2.2"/>',
    "trend": '<path d="M3 17.5l6-6 4 4 8-8"/><path d="M14.5 7.5H21v6.5"/>',
    "brief": '<rect x="3" y="7.5" width="18" height="12.5" rx="2.5"/><path d="M8.5 7.5V5.8A1.8 1.8 0 0 1 10.3 4h3.4a1.8 1.8 0 0 1 1.8 1.8v1.7"/><path d="M3 13h18"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c2.6 2.7 3.9 5.7 3.9 9s-1.3 6.3-3.9 9c-2.6-2.7-3.9-5.7-3.9-9s1.3-6.3 3.9-9z"/>',
    "repo": '<path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z"/><path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19v-3"/><path d="M9 7h6"/>',
    "doc": '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h4"/>',
    "db": '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
    "screen": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "card": '<rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 15h4"/>',
    "grid": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/>'
            '<rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
    "code": '<path d="M9 8l-4 4 4 4M15 8l4 4-4 4"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "play": '<path d="M7 4.5v15l12-7.5z"/>',
}


def icon(name, cx, cy, color, scale=1.15, sw=2.2):
    if name == "in":
        return (f'<text x="{cx}" y="{cy + 8.5}" text-anchor="middle" font-family="{SANS}" font-size="25" '
                f'font-weight="800" fill="{color}">in</text>')
    return (f'<g transform="translate({cx - 12 * scale:g},{cy - 12 * scale:g}) scale({scale})" fill="none" '
            f'stroke="{color}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</g>')


def tile(x, y, s, color, inner=""):
    """A raised square block, s wide, with its own little thickness."""
    return (f'<rect x="{x}" y="{y + 5}" width="{s}" height="{s}" rx="5" fill="{shade(color, -0.45)}"/>'
            f'<rect x="{x}" y="{y}" width="{s}" height="{s}" rx="5" fill="{color}"/>'
            f'<rect x="{x + 3}" y="{y + 3}" width="{s - 6}" height="4" rx="2" fill="#fff" fill-opacity=".28"/>'
            f'{inner}')


# ════════════════════════════════════════════════════════════════════════════
#  HERO - the title screen
# ════════════════════════════════════════════════════════════════════════════
def cloud(x, y, k, cls):
    return (f'<g class="{cls}" fill="#fff">'
            f'<rect x="{x}" y="{y + 12 * k:g}" width="{120 * k:g}" height="{22 * k:g}"/>'
            f'<rect x="{x + 22 * k:g}" y="{y}" width="{60 * k:g}" height="{14 * k:g}"/>'
            f'<rect x="{x}" y="{y + 34 * k:g}" width="{120 * k:g}" height="{6 * k:g}" fill="#D8EEFF"/></g>')


def hills(base, period, steps, color, cap):
    """Stepped voxel hills, three periods wide so a one-period slide loops seamlessly."""
    d = []
    for rep in range(3):
        ox = rep * period
        for hx, n, sw, sh in steps:
            x0 = ox + hx
            pts = [f"M{x0} {base}"]
            for i in range(n):
                pts.append(f"V{base - (i + 1) * sh}H{x0 + (i + 1) * sw}")
            for i in range(n - 1, -1, -1):
                pts.append(f"H{x0 + (2 * n - 1 - i) * sw}V{base - i * sh}")
            d.append("".join(pts) + "Z")
    return f'<path d="{"".join(d)}" fill="{color}"/><path d="{"".join(d)}" fill="none" stroke="{cap}" stroke-width="3"/>'


def hero_char():
    """The player: an original blocky dev in a teal hoodie with headphones, facing right.

    36 x 64 units, top-left at (0, 0). Two leg poses swap to make the run cycle."""
    skin, skin_lo, hair, pants, shoe = "#F2C38F", "#D9A673", "#3B2A20", "#2B3A55", "#F4F5F7"
    hood, hood_lo = TEAL, shade(TEAL, -0.3)
    body = (f'<rect x="6" y="0" width="26" height="9" fill="{hair}"/>'
            f'<rect x="6" y="8" width="26" height="19" fill="{skin}"/>'
            f'<rect x="6" y="8" width="7" height="19" fill="{skin_lo}"/>'
            f'<rect x="26" y="13" width="4" height="6" fill="#1A1B1F"/>'
            f'<rect x="4" y="4" width="6" height="4" fill="#1A1B1F"/>'
            f'<rect x="7" y="11" width="8" height="11" rx="2" fill="{RED}"/>'
            f'<rect x="3" y="26" width="30" height="21" rx="2" fill="{hood}"/>'
            f'<rect x="3" y="26" width="8" height="21" fill="{hood_lo}"/>'
            f'<rect x="14" y="40" width="14" height="4" fill="{hood_lo}"/>')
    arm = f'<rect x="17" y="29" width="9" height="15" rx="2" fill="{shade(TEAL, -0.18)}"/>'
    leg_a = (f'<g class="la"><rect x="6" y="46" width="9" height="12" fill="{pants}"/>'
             f'<rect x="22" y="46" width="9" height="13" fill="{pants}"/>'
             f'<rect x="3" y="57" width="13" height="6" fill="{shoe}"/><rect x="22" y="58" width="14" height="6" fill="{shoe}"/></g>')
    leg_b = (f'<g class="lb"><rect x="13" y="46" width="11" height="13" fill="{pants}"/>'
             f'<rect x="12" y="58" width="16" height="6" fill="{shoe}"/></g>')
    return body + leg_a + leg_b + arm


def build_hero():
    cw, h = FULL, 500
    ground = 420
    defs = (
        f'<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{SKY0}"/>'
        f'<stop offset="1" stop-color="{SKY1}"/></linearGradient>'
        f'<pattern id="turf" width="48" height="{h - ground}" patternUnits="userSpaceOnUse" y="{ground}">'
        f'<rect width="48" height="{h}" fill="{DIRT}"/>'
        f'<rect width="48" height="16" fill="{GRASS}"/><rect y="16" width="48" height="5" fill="{GRASS_LO}"/>'
        f'<rect x="8" y="16" width="8" height="9" fill="{GRASS_LO}"/><rect x="32" y="16" width="6" height="12" fill="{GRASS_LO}"/>'
        f'<rect y="0" width="48" height="4" fill="#fff" fill-opacity=".25"/>'
        f'<rect x="20" y="44" width="7" height="7" fill="{DIRT_LO}"/><rect x="38" y="62" width="7" height="7" fill="{DIRT_LO}"/>'
        f'<rect x="6" y="66" width="6" height="6" fill="{DIRT_LO}"/>'
        f'<rect x="47" width="1" height="{h}" fill="#000" fill-opacity=".12"/></pattern>'
        f'<clipPath id="hc"><rect width="{cw}" height="{h}" rx="6"/></clipPath>'
    )

    # The level: the player runs in from the left, jumps, bumps the "?" block
    # (which pops a coin and a +1), runs on and ducks behind the tube. 6s loop.
    run_from, run_to, T = 640, 1022, 6
    k = 1.3                                    # player scale: 47 x 83 units
    bx = 835                                   # the "?" block the player hits, under the jump's peak
    css = (".d1{animation:drift 46s linear -20s infinite}.d2{animation:drift 70s linear -52s infinite}"
           ".d3{animation:drift 58s linear -8s infinite}"
           f"@keyframes drift{{from{{transform:translateX(-260px)}}to{{transform:translateX({cw + 40}px)}}}}"
           ".hf{animation:slide 90s linear infinite}.hn{animation:slide 55s linear infinite}"
           "@keyframes slide{from{transform:translateX(0)}to{transform:translateX(-600px)}}"
           f".run{{animation:run {T}s linear infinite}}"
           f"@keyframes run{{0%{{transform:translateX(0);opacity:0}}4%{{opacity:1}}"
           f"78%{{transform:translateX({run_to - run_from}px);opacity:1}}80%,100%{{transform:translateX({run_to - run_from}px);opacity:0}}}}"
           f".jmp{{animation:jmp {T}s infinite}}"
           "@keyframes jmp{0%,31%{transform:translateY(0);animation-timing-function:cubic-bezier(.2,.8,.4,1)}"
           "40%{transform:translateY(-73px);animation-timing-function:cubic-bezier(.6,0,.8,.4)}49%,100%{transform:translateY(0)}}"
           f".shd{{animation:shd {T}s infinite}}"
           "@keyframes shd{0%,31%,49%,100%{transform:scale(1)}40%{transform:scale(.45)}}"
           f".qb{{animation:qb {T}s infinite}}"
           "@keyframes qb{0%,39.5%,47%,100%{transform:translateY(0)}43%{transform:translateY(-12px)}}"
           f".cp{{opacity:0;animation:cp {T}s infinite}}"
           "@keyframes cp{0%,39.5%{opacity:0;transform:translateY(0)}41%{opacity:1;transform:translateY(-14px);animation-timing-function:cubic-bezier(.2,.8,.4,1)}"
           "50%{opacity:1;transform:translateY(-84px)}57%{opacity:0;transform:translateY(-62px)}100%{opacity:0;transform:translateY(-62px)}}"
           f".p1{{opacity:0;animation:p1 {T}s infinite}}"
           "@keyframes p1{0%,49%{opacity:0;transform:translateY(0)}52%{opacity:1}66%{opacity:1;transform:translateY(-22px)}72%,100%{opacity:0;transform:translateY(-22px)}}"
           ".la{animation:blink .34s steps(1) infinite}.lb{opacity:0;animation:nb .34s steps(1) infinite}"
           "@keyframes nb{0%{opacity:0}50%{opacity:1}}"
           ".xp{transform-box:fill-box;transform-origin:left center;animation:xp 7s cubic-bezier(.3,.7,.3,1) infinite}"
           "@keyframes xp{0%{transform:scaleX(.04)}70%,88%{transform:scaleX(.82)}100%{transform:scaleX(.04)}}"
           ".drop{animation:drop .7s cubic-bezier(.3,1.5,.5,1) backwards}"
           "@keyframes drop{0%{transform:translateY(-140px);opacity:0}100%{transform:translateY(0);opacity:1}}"
           "@media (prefers-reduced-motion:reduce){.xp{transform:scaleX(.82)}.d1{transform:translateX(560px)}"
           ".d2{transform:translateX(700px)}.d3{transform:translateX(200px)}.run{transform:translateX(70px)}}")

    p = [f'<rect width="{cw}" height="{h}" fill="url(#sky)"/>',
         cloud(0, 96, 1.1, "d1"), cloud(0, 176, 0.7, "d2"), cloud(0, 120, 0.85, "d3"),
         # two layers of stepped voxel hills; the far one is paler and slides slower
         f'<g class="hf">{hills(ground, 600, [(30, 5, 44, 26), (380, 3, 52, 30)], "#A9E2A4", "#C6EEC2")}</g>',
         f'<g class="hn">{hills(ground, 600, [(200, 3, 40, 22), (470, 2, 46, 24)], "#73CF74", "#97DE97")}</g>',
         f'<rect y="{ground}" width="{cw}" height="{h - ground}" fill="url(#turf)"/>']

    # HUD, top right: real counts only.
    quests = len(PROJECTS) + 1
    hud = [("QUESTS", f"X{quests:02d}", True), ("LEVEL", "1-1", False)]
    for i, (lab, val, with_coin) in enumerate(hud):
        x = 820 + i * 190
        p.append(pix(lab, x, 34, 3, "#FFFFFF", shadow="#1B3A66"))
        vx = x
        if with_coin:
            p.append(coin(x + 11, 74, 11))
            vx = x + 30
        p.append(pix(val, vx, 63, 3.6, "#FFFFFF", shadow="#1B3A66"))

    # The platform: bricks and "?" blocks floating above the run.
    py = 216
    p += [brick(bx - 48, py), brick(bx + 48, py), qblock(bx + 96, py)]
    p.append(f'<g class="cp"><g class="a spin">{coin(bx + 24, py - 4, 15, "")}</g></g>')
    p.append(f'<g class="p1">{pix("+1", bx + 54, py - 74, 3, "#FFFFFF", shadow="#1B3A66")}</g>')
    p.append(qblock(bx, py, cls="qb"))
    p.append(float_cube(1150, 196, 18, PINK, 1, ground - 4))

    # The player, its contact shadow, then the tube drawn over it so it can duck behind.
    p.append(f'<g class="run"><ellipse class="a shd" cx="{run_from + 18 * k:g}" cy="{ground - 1}" rx="28" ry="6" fill="url(#sd)"/>'
             f'<g class="jmp"><g transform="translate({run_from},{ground - 64 * k:g}) scale({k})">{hero_char()}</g></g></g>')
    p.append(pipe(1014, 330, ground))

    # Left: the player card.
    p.append(f'<rect x="40" y="38" width="{pix_width("PLAYER 1", 3) + 28:g}" height="32" rx="3" fill="#14161A" fill-opacity=".78"/>')
    p.append(pix("PLAYER 1", 54, 43.5, 3, GOLD))
    p.append(f'<g class="drop">{pix("PARTHIBAN", 40, 92, 8, "#FFFFFF", shadow="#1B3A66")}</g>')
    p.append(f'<g class="drop" style="animation-delay:.15s">{pix("GUNASEKARAN", 40, 166, 8, "#FFFFFF", shadow="#1B3A66")}</g>')

    hx, hy, hw, hh = 40, 252, 560, 112
    p += [f'<rect x="{hx}" y="{hy + 6}" width="{hw}" height="{hh}" rx="6" fill="#000" fill-opacity=".3"/>',
          f'<rect x="{hx}" y="{hy}" width="{hw}" height="{hh}" rx="6" fill="#14161A" fill-opacity=".9"/>',
          f'<rect x="{hx}" y="{hy}" width="{hw}" height="{hh}" rx="6" fill="url(#gl)"/>',
          f'<text x="{hx + 22}" y="{hy + 40}" font-family="{SANS}" font-size="27" font-weight="750" fill="{TEXT}">'
          f'Full Stack Developer</text>',
          f'<rect x="{hx + 330}" y="{hy + 18}" width="{hw - 352}" height="30" rx="3" fill="{GREEN}"/>',
          f'<rect class="blink" x="{hx + 344}" y="{hy + 29}" width="8" height="8" fill="#0F3D1C"/>',
          f'<text x="{hx + 362}" y="{hy + 39}" font-family="{SANS}" font-size="17" font-weight="750" fill="#0F3D1C">'
          f'Open to SDE roles</text>',
          f'<text x="{hx + 22}" y="{hy + 74}" font-family="{SANS}" font-size="16" font-weight="600" fill="{MUTED}">'
          f'Next quest: a software engineering role</text>',
          f'<rect x="{hx + 22}" y="{hy + 84}" width="{hw - 44}" height="14" rx="2" fill="#2A2D33"/>',
          f'<rect class="xp" x="{hx + 22}" y="{hy + 84}" width="{hw - 44}" height="14" rx="2" fill="{GOLD}"/>',
          f'<rect x="{hx + 22}" y="{hy + 84}" width="{hw - 44}" height="4" fill="#fff" fill-opacity=".25"/>']
    for i in range(1, 10):  # segment ticks make it read as a game bar, not a progress bar
        p.append(f'<rect x="{hx + 22 + i * (hw - 44) / 10:g}" y="{hy + 84}" width="3" height="14" fill="#14161A"/>')

    p.append(pix("PRESS START", 40, 450, 4, "#FFFFFF", shadow="#3A2414", cls="blink"))

    body = (f'<g transform="translate({PAD},0)"><g clip-path="url(#hc)">{"".join(p)}</g>'
            f'<rect x="1" y="1" width="{cw - 2}" height="{h - 2}" rx="5" fill="none" stroke="#000" '
            f'stroke-opacity=".3" stroke-width="2"/></g>')
    write("hero.svg", svg_root(cw + 2 * PAD, h, "Parthiban Gunasekaran, Full Stack Developer. Open to SDE roles.",
                               body, css, defs))


# ════════════════════════════════════════════════════════════════════════════
#  CONTACT BUTTONS - big game buttons
# ════════════════════════════════════════════════════════════════════════════
BUTTONS = [("linkedin", "in", "LINKEDIN", "#0A66C2"), ("portfolio", "globe", "PORTFOLIO", "#D9601A"),
           ("email", "mail", "EMAIL", "#D93A40"), ("github", "repo", "ALL REPOS", "#2F8A3C")]


def build_buttons():
    cw, h = QUARTER, 80
    for i, (slug, ic, label, color) in enumerate(BUTTONS):
        dark = shade(color, -0.5)
        k = min(3.6, (cw - 78 - 52) / (len(label) * 6 - 1))  # keep clear of the arrow
        inner = [
            f'<clipPath id="bc"><rect width="{cw}" height="{h}" rx="6"/></clipPath>',
            f'<rect x="3" y="3" width="{cw - 6}" height="10" rx="3" fill="#fff" fill-opacity=".2"/>',
            f'<rect x="18" y="18" width="44" height="44" rx="4" fill="{dark}" fill-opacity=".6"/>',
            icon(ic, 40, 40, "#FFFFFF", scale=1.0, sw=2.4),
            pix(label, 78, round(40 - 3.5 * k, 1), k, "#FFFFFF", shadow=dark),
            f'<path d="M{cw - 34} 30l10 10-10 10" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="square"/>',
            f'<g clip-path="url(#bc)"><rect class="sh" x="0" y="-10" width="34" height="{h + 20}" fill="#fff" fill-opacity=".2"/></g>',
        ]
        # attract mode: the four buttons press down one after another, each with a light sweep
        press = (f".pr{{animation:pr 6s ease-in-out {i * 0.35}s infinite}}"
                 f"@keyframes pr{{0%,5%,100%{{transform:translateY(0)}}2.5%{{transform:translateY({DEPTH - 3}px)}}}}")
        write(f"btn-{slug}.svg", panel(cw, h, "".join(inner), label=label.title(), color=color,
                                       css=shine_css(cw, 6, i * 0.35) + press, face_cls="pr"))


# ════════════════════════════════════════════════════════════════════════════
#  SECTION HEADERS - light and dark, swapped by <picture>
# ════════════════════════════════════════════════════════════════════════════
SECTIONS = [("main-quest", "1-1", "MAIN QUEST", "What I ship in production", GOLD),
            ("skills", "1-2", "SKILL TREE", "The stack I build with", TEAL),
            ("quests", "1-3", "QUEST LOG", "Projects, newest first", PINK),
            ("stats", "1-4", "PLAYER STATS", "Live from GitHub, refreshed nightly", BLUE)]


def build_headers():
    """Each section is a level: a "?" block that gets bumped, the level number, the title, a coin trail."""
    cw, h = FULL, 104
    for i, (slug, lvl, title, note, color) in enumerate(SECTIONS):
        for theme in ("dark", "light"):
            fg = "#F0F2F5" if theme == "dark" else "#1F2328"
            sub = "#9198A1" if theme == "dark" else "#59636E"
            lc = color if theme == "dark" else shade(color, -0.45)
            tw = pix_width(title, 5)
            css = f".bump{{animation-delay:{-i * 0.7:.1f}s}}"
            p = [qblock(4, 34, 46, cls="bump"),
                 pix(f"LEVEL {lvl}", 70, 24, 2.5, lc),
                 pix(title, 70, 48, 5, fg, shadow="#000000" if theme == "dark" else None),
                 f'<text x="{70 + tw + 22:g}" y="80" font-family="{SANS}" font-size="18" fill="{sub}">{esc(note)}</text>']
            x = 70 + tw + 22 + text_width(note, 18) + 26  # a trail of coins to the right edge
            while x < cw - 12:
                p.append(f'<circle cx="{x:g}" cy="74" r="5" fill="{GOLD_LO}"/><circle cx="{x:g}" cy="73" r="4" fill="{GOLD}"/>')
                x += 24
            body = f'<g transform="translate({PAD},0)">{"".join(p)}</g>'
            write(f"h-{slug}-{theme}.svg", svg_root(cw + 2 * PAD, h, f"Level {lvl}, {title.title()}: {note}", body, css))


# ════════════════════════════════════════════════════════════════════════════
#  WORK - NXA Ride and Dendo
# ════════════════════════════════════════════════════════════════════════════
def badge(x, y, label, color=GREEN, ink="#0F3D1C"):
    w = text_width(label, 15, bold=True) + 44
    return (f'<g transform="translate({x:g},{y:g})"><rect y="4" width="{w:g}" height="32" rx="3" fill="{shade(color, -0.45)}"/>'
            f'<rect width="{w:g}" height="32" rx="3" fill="{color}"/>'
            f'<rect class="blink" x="13" y="12" width="8" height="8" fill="{ink}"/>'
            f'<text x="30" y="21.5" font-family="{SANS}" font-size="15" font-weight="800" fill="{ink}">{esc(label)}</text></g>'), w


def build_work_nxaride():
    cw, h = FULL, 470
    p = ['<clipPath id="lg"><rect x="40" y="78" width="96" height="96" rx="6"/></clipPath>',
         '<rect x="40" y="84" width="96" height="96" rx="6" fill="#000" fill-opacity=".5"/>',
         f'<image href="{data_uri("nxa_logo.png")}" x="40" y="78" width="96" height="96" clip-path="url(#lg)" '
         f'preserveAspectRatio="xMidYMid slice"/>',
         f'<text x="160" y="122" font-family="{SANS}" font-size="46" font-weight="800" fill="{TEXT}">NXA Ride</text>',
         f'<text x="162" y="158" font-family="{SANS}" font-size="19" font-weight="600" fill="{GOLD}">Built at Dendo</text>']
    b, _ = badge(162 + text_width("NXA Ride", 46, bold=True) + 10, 94, "Live on Google Play")
    p.append(b)
    desc = "Ride-hailing and parcel delivery: live booking, real-time tracking over WebSockets and UPI payments."
    for i, line in enumerate(wrap(desc, 62)):
        p.append(f'<text x="40" y="{222 + i * 30}" font-family="{SANS}" font-size="20" fill="{MUTED}">{esc(line)}</text>')
    chips, _ = loot_flow([("React Native", BLUE), ("NestJS", RED), ("PostGIS", GREEN), ("Redis", ORANGE),
                          ("Socket.IO", TEAL), ("Google Maps", GOLD), ("AWS", ORANGE), ("Azure", BLUE)],
                         40, 300, 680)
    p.append(chips)

    # Right: what the product is made of, ticked in one after another.
    ox, oy, ow = 760, 40, cw - 760 - 40
    p += [f'<rect x="{ox}" y="{oy}" width="{ow}" height="{h - 80}" rx="5" fill="{SLOT}"/>',
          pix("OBJECTIVES", ox + 24, oy + 26, 3, GOLD)]
    for i, o in enumerate(["Rider app", "Driver app", "Admin console", "Backend"]):
        y = oy + 66 + i * 78
        p += [f'<rect x="{ox + 24}" y="{y}" width="{ow - 48}" height="62" rx="4" fill="{STONE}"/>',
              f'<rect x="{ox + 38}" y="{y + 15}" width="32" height="32" rx="3" fill="#15161A"/>',
              f'<g class="a pop" style="animation-delay:{0.5 + i * 0.35:.2f}s">'
              f'<rect x="{ox + 38}" y="{y + 15}" width="32" height="32" rx="3" fill="{GREEN}"/>'
              f'{icon("check", ox + 54, y + 31, "#0F3D1C", 0.95, 3.2)}</g>',
              f'<text x="{ox + 88}" y="{y + 38}" font-family="{SANS}" font-size="20" font-weight="700" fill="{TEXT}">{o}</text>']
    write("work-nxaride.svg", panel(cw, h, "".join(p), label="NXA Ride - ride-hailing and parcel delivery, built at Dendo",
                                    tab="MAIN QUEST", tab_color=GOLD))


def build_work_dendo():
    cw, h = FULL, 200
    p = ['<rect x="40" y="76" width="96" height="96" rx="6" fill="#0A1A4A"/>',
         '<rect x="40" y="70" width="96" height="96" rx="6" fill="#132E7C"/>',
         f'<image href="{data_uri("dendo_mark.png")}" x="50" y="80" width="76" height="76"/>',
         f'<text x="160" y="112" font-family="{SANS}" font-size="40" font-weight="800" fill="{TEXT}">Dendo</text>',
         f'<text x="162" y="150" font-family="{SANS}" font-size="20" fill="{MUTED}">'
         f'Food, groceries and parcels, delivered daily. NXA Ride is a Dendo product.</text>']
    b, bw = badge(0, 0, "Live on Google Play")
    p.append(f'<g transform="translate({cw - 40 - bw:g},84)">{b}</g>')
    write("work-dendo.svg", panel(cw, h, "".join(p), label="Dendo - food, groceries and parcels, delivered daily",
                                  tab="GUILD", tab_color="#7C9CF0"))


STORES = [("nxaride", "nxa_logo.png", None, "NXA Ride", "rider app"),
          ("nxadriver", "nxa_logo.png", None, "NXA Ride Partner", "driver app"),
          ("dendo", "dendo_mark.png", "#132E7C", "Dendo", "delivery app")]


def build_store_buttons():
    cw, h = THIRD, 92
    for i, (slug, logo, bg, name, sub) in enumerate(STORES):
        if bg:
            p = [f'<rect x="18" y="16" width="60" height="60" rx="5" fill="{bg}"/>',
                 f'<image href="{data_uri(logo)}" x="24" y="22" width="48" height="48"/>']
        else:
            p = ['<clipPath id="lc"><rect x="18" y="16" width="60" height="60" rx="5"/></clipPath>',
                 f'<image href="{data_uri(logo)}" x="18" y="16" width="60" height="60" clip-path="url(#lc)" '
                 f'preserveAspectRatio="xMidYMid slice"/>']
        size = 22 if text_width(name, 22, bold=True) < cw - 96 - 70 else 19
        p += [f'<text x="94" y="40" font-family="{SANS}" font-size="15" font-weight="600" fill="{DIM}">Google Play, {esc(sub)}</text>',
              f'<text x="94" y="68" font-family="{SANS}" font-size="{size}" font-weight="800" fill="{TEXT}">{esc(name)}</text>',
              f'<g class="a bob" style="animation-delay:{-i * 0.8:.1f}s">'
              f'{tile(cw - 62, 24, 38, GREEN, icon("play", cw - 43, 43, "#0F3D1C", 0.8, 2.6))}</g>']
        write(f"store-{slug}.svg", panel(cw, h, "".join(p), label=f"{name} on Google Play"))


# ════════════════════════════════════════════════════════════════════════════
#  STACK - the inventory
# ════════════════════════════════════════════════════════════════════════════
STACK = [
    ("LANGUAGES", BLUE, ["Java", "TypeScript", "Python", "SQL"]),
    ("BACKEND", RED, ["Spring Boot", "NestJS", "Prisma", "Socket.IO", "REST", "JWT"]),
    ("MOBILE/WEB", TEAL, ["React Native", "React", "Next.js", "Tailwind CSS"]),
    ("AI/LLM", PINK, ["GenAI", "LangChain", "LangGraph", "RAG", "Genkit", "ChromaDB"]),
    ("DATA", GREEN, ["PostgreSQL", "PostGIS", "Redis", "MySQL", "Supabase"]),
    ("CLOUD/DEVOPS", ORANGE, ["AWS", "Azure", "Docker", "GitHub Actions", "nginx"]),
]


def build_stack():
    cw, pad, cols, gap = FULL, 40, 3, 28
    cell = (cw - 2 * pad - (cols - 1) * gap) / cols
    blocks = []
    for title, color, items in STACK:
        svg, bottom = loot_flow([(it, color) for it in items], 0, 0, cell - 32, size=16)
        blocks.append((title, color, svg, bottom))
    p, y = [], 80
    anim = ["bob", "bob2", "bob3"]
    for ri, r in enumerate([blocks[i:i + cols] for i in range(0, len(blocks), cols)]):
        hrow = 64 + max(b[3] for b in r) + 18
        for j, (title, color, svg, _) in enumerate(r):
            x = pad + j * (cell + gap)
            p += [f'<rect x="{x:g}" y="{y}" width="{cell:g}" height="{hrow}" rx="5" fill="{SLOT}"/>',
                  f'<rect x="{x:g}" y="{y}" width="{cell:g}" height="5" rx="2" fill="{color}"/>',
                  cube(x + 30, y + 28, 13, color, cls=f"a {anim[(j + ri) % 3]}"),
                  pix(title, x + 54, y + 22, 3, TEXT),
                  f'<g transform="translate({x + 16:g},{y + 60})">{svg}</g>']
        y += hrow + 22
    h = y + 10
    write("stack.svg", panel(cw, h, "".join(p), label="Tech stack. " + " ".join(
        f"{t.title()}: {', '.join(i)}." for t, _, i in STACK), tab="INVENTORY", tab_color=TEAL))


# ════════════════════════════════════════════════════════════════════════════
#  PROJECTS - quest cards
# ════════════════════════════════════════════════════════════════════════════
PROJECTS = [
    dict(slug="odyssey", repo="odyssey-tech.pages.dev", title="Odyssey", new=True,
         icon="db", color=TEAL, lang=("Free", GREEN),
         desc="Free SWE learning: SQL Studio runs real PostgreSQL in the browser (PGlite/WASM), "
              "plus DSA, system design and LLD practice.",
         chips=["TypeScript", "React", "Cloudflare Pages"]),
    dict(slug="landed", repo="landedai.duckdns.org", title="Landed AI", new=True,
         icon="doc", color=GOLD, lang=("Private beta", GOLD),
         desc="AI resume and job search: OCR resume parsing, evidence-based ATS score, JD match, "
              "resume builder with PDF/DOCX export.",
         chips=["React", "FastAPI", "Gemini / Groq"]),
    dict(slug="malware", repo="Malware-Detection-GenAI", title="Malware Detection with GenAI",
         icon="shield", color=RED, lang=("Python", "#3572A5"),
         desc="Static analysis of uploaded files, Malware/Benign classification with GenAI, "
              "and automated incident response.",
         chips=["Python", "GenAI", "Static analysis"]),
    dict(slug="email-rag", repo="Email_rag", title="AI Support Email Agents",
         icon="mail", color=PINK, lang=("Python", "#3572A5"),
         desc="LangGraph agents that categorise support email and answer it with RAG over the Gmail API.",
         chips=["LangGraph", "ChromaDB", "Gemini"]),
    dict(slug="loanify", repo="Loanify", title="Loanify",
         icon="trend", color=GOLD, lang=("TypeScript", "#3178C6"),
         desc="AI-driven NBFC loan automation with customer and admin interfaces and instant eligibility checks.",
         chips=["Next.js", "Genkit", "Firebase"]),
    dict(slug="security-monitor", repo="Security_monitor", title="Blockchain Security Monitor",
         icon="link", color=TEAL, lang=("Python", "#3572A5"),
         desc="Flags high-risk ERC-20 allowances and explains the risk with LLMs (DeepSeek, Gemini, OpenAI).",
         chips=["Python", "ERC-20", "LLMs"]),
    dict(slug="trustlance", repo="Freelancer_Marketplace_TrustLance", title="TrustLance",
         icon="brief", color=GREEN, lang=("TypeScript", "#3178C6"),
         desc="Freelance marketplace with role-based access and authenticated APIs, on Next.js with "
              "Supabase and Firebase.",
         chips=["Next.js", "Supabase", "Tailwind"]),
    dict(slug="cloud-backup", repo="secure-cloud-storage-backup-system", title="Secure Cloud Backup",
         icon="cloud", color=ORANGE, lang=("AWS", ORANGE),
         desc="Data-protection-first storage and backup on AWS, built around S3 and EC2 for availability "
              "and recovery.",
         chips=["AWS", "S3", "EC2"]),
]


# The newest project gets the whole row. Stack verified from the Party repo's
# package.json files, apps/desktop/src-tauri, apps/backend/requirements.lock and
# app/ai/adapters + registry (providers) + router (fallback).
FEATURED = dict(
    slug="party", title="Party AI", color=PINK, url="partyai.pages.dev", repo="TheParthi/party_ai",
    tagline="An AI assistant that works across your screen",
    desc="A Chrome extension and a Windows desktop app that answer selected text, code and screenshots, "
         "with live speech-to-text from calls and resume-aware answers.",
    ships=[("globe", "Chrome extension"), ("screen", "Windows desktop app"),
           ("card", "Website with plans"), ("grid", "Admin panel")],
    providers=[("Groq", RED), ("Gemini", BLUE), ("Claude", ORANGE), ("OpenAI", TEAL), ("OpenRouter", PINK)],
    chips=["React", "TypeScript", "Tauri", "FastAPI", "PostgreSQL", "sherpa-onnx"],
)


def party_logo(x, y, s):
    """The Party app icon, inlined from assets/src (an <img> SVG can't fetch it)."""
    raw = (SRC / "party_logo.svg").read_text(encoding="utf-8")
    inner = raw[raw.index(">") + 1: raw.rindex("</svg>")]
    return f'<svg x="{x}" y="{y}" width="{s}" height="{s}" viewBox="219 175 872 872">{inner}</svg>'


def build_featured():
    f = FEATURED
    cw, h, c = FULL, 548, f["color"]
    p = [f'<g class="a pop" style="animation-delay:.4s"><g class="blink">{pix("!", 238, 23.5, 3, c)}</g></g>',
         f'<rect x="40" y="82" width="96" height="96" rx="8" fill="#000" fill-opacity=".45"/>',
         f'<rect x="40" y="76" width="96" height="96" rx="8" fill="#F4F5F7"/>',
         party_logo(46, 82, 84),
         f'<text x="160" y="122" font-family="{SANS}" font-size="46" font-weight="800" fill="{TEXT}">{esc(f["title"])}</text>',
         f'<text x="162" y="158" font-family="{SANS}" font-size="19" font-weight="600" fill="{GOLD}">{esc(f["tagline"])}</text>']
    b, _ = badge(162 + text_width(f["title"], 46, bold=True) + 10, 94, "Live")
    p.append(b)
    for i, line in enumerate(wrap(f["desc"], 64)):
        p.append(f'<text x="40" y="{216 + i * 30}" font-family="{SANS}" font-size="20" fill="{MUTED}">{esc(line)}</text>')
    p.append(pix("SHIPS AS", 40, 310, 2.5, DIM))
    tw_, th = (680 - 14) / 2, 58
    for i, (ic, label) in enumerate(f["ships"]):
        x = 40 + (i % 2) * (tw_ + 14)
        y = 334 + (i // 2) * (th + 12)
        p += [f'<rect x="{x:g}" y="{y}" width="{tw_:g}" height="{th}" rx="5" fill="{SLOT}"/>',
              f'<g class="a pop" style="animation-delay:{0.5 + i * 0.3:.1f}s">'
              f'{tile(x + 12, y + 10, 36, c, icon(ic, x + 30, y + 28, "#1A1B1F", 0.85, 2.4))}</g>',
              f'<text x="{x + 64:g}" y="{y + 36}" font-family="{SANS}" font-size="19" font-weight="700" fill="{TEXT}">{esc(label)}</text>']

    # Right: the providers, with a selector hopping down the list - the fallback, shown.
    ox, oy, ow = 760, 40, cw - 760 - 40
    n = len(f["providers"])
    rh, gap = 48, 10
    p += [f'<rect x="{ox}" y="{oy}" width="{ow}" height="{h - 128}" rx="5" fill="{SLOT}"/>',
          pix("AI PROVIDERS", ox + 24, oy + 24, 3, GOLD)]
    for i, (name, col) in enumerate(f["providers"]):
        y = oy + 62 + i * (rh + gap)
        p += [f'<rect x="{ox + 20}" y="{y}" width="{ow - 40}" height="{rh}" rx="4" fill="{STONE}"/>',
              cube(ox + 46, y + 16, 11, col),
              f'<text x="{ox + 72}" y="{y + 31}" font-family="{SANS}" font-size="19" font-weight="700" fill="{TEXT}">{esc(name)}</text>']
    step = rh + gap
    hop = "".join(f"{k * 100 / n:.1f}%,{(k + 1) * 100 / n - 2:.1f}%{{transform:translateY({k * step}px)}}" for k in range(n))
    css = f".hop{{animation:hop {n * 1.4:.1f}s ease-in-out infinite}}@keyframes hop{{{hop}100%{{transform:translateY(0)}}}}"
    p.append(f'<rect class="hop" x="{ox + 18}" y="{oy + 60}" width="{ow - 36}" height="{rh + 4}" rx="5" fill="none" '
             f'stroke="{GOLD}" stroke-width="3"/>')
    cap_y = oy + 62 + n * step + 22
    for i, line in enumerate(wrap("If one provider fails, the request falls back to the next one automatically.", 40)):
        p.append(f'<text x="{ox + 24}" y="{cap_y + i * 22}" font-family="{SANS}" font-size="16" fill="{MUTED}">{esc(line)}</text>')

    chips, _ = loot_flow([(it, c) for it in f["chips"]], 40, h - 70, cw - 80, size=16)
    p.append(chips)
    write("project-party.svg", panel(cw, h, "".join(p), label=f"{f['title']}, {f['tagline']}. {f['desc']}",
                                     tab="LATEST QUEST", tab_color=c, css=css))


def build_party_links():
    f = FEATURED
    cw, h = HALF, 76
    for i, (slug, ic, label, sub, color) in enumerate([
            ("party-live", "play", "PLAY LIVE", f["url"], "#C2307A"),
            ("party-code", "code", "VIEW CODE", f["repo"], "#3A3F4A")]):
        dark = shade(color, -0.5)
        inner = [f'<rect x="3" y="3" width="{cw - 6}" height="9" rx="3" fill="#fff" fill-opacity=".18"/>',
                 f'<rect x="18" y="16" width="44" height="44" rx="4" fill="{dark}" fill-opacity=".6"/>',
                 icon(ic, 40, 38, "#FFFFFF", scale=0.95, sw=2.4),
                 pix(label, 80, 26, 3.4, "#FFFFFF", shadow=dark),
                 f'<text x="{80 + pix_width(label, 3.4) + 18:g}" y="45" font-family="{SANS}" font-size="18" '
                 f'font-weight="600" fill="#FFFFFF" fill-opacity=".9">{esc(sub)}</text>',
                 f'<path d="M{cw - 34} 28l10 10-10 10" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="square"/>']
        write(f"btn-{slug}.svg", panel(cw, h, "".join(inner), label=f"{f['title']}: {label.title()}, {sub}", color=color))


def build_project(pr, idx):
    cw, h, pad = HALF, 380, 32
    c = pr["color"]
    title = pr["title"]
    tsize = min(28, (cw - 2 * pad) / (len(title) * 0.6))
    anim = ["bob", "bob2", "bob3"][idx % 3]
    flair = (f'<g class="a pop" style="animation-delay:.4s"><g class="blink">{pix("!", 222, 23.5, 3, c)}</g></g>'
             if pr.get("new") else "")
    p = [flair, f'<g class="a {anim}">{tile(cw - pad - 60, 20, 60, c, icon(pr["icon"], cw - pad - 30, 50, "#1A1B1F", 1.2, 2.4))}</g>',
         f'<text x="{pad}" y="114" font-family="{SANS}" font-size="{tsize:.1f}" font-weight="800" fill="{TEXT}">{esc(title)}</text>']
    for i, line in enumerate(wrap(pr["desc"], 52)[:3]):
        p.append(f'<text x="{pad}" y="{152 + i * 28}" font-family="{SANS}" font-size="18.5" fill="{MUTED}">{esc(line)}</text>')
    chips, _ = loot_flow([(it, c) for it in pr["chips"]], pad, 248, cw - 2 * pad, size=16)
    p.append(chips)
    repo = pr["repo"]
    lname, lcolor = pr["lang"]
    room = int((cw - 2 * pad - 150) / (15 * 0.56))
    if len(repo) > room:
        repo = repo[:room - 1] + "…"
    p += [f'<rect x="{pad}" y="{h - 70}" width="{cw - 2 * pad}" height="3" fill="#000" fill-opacity=".3"/>',
          f'<text x="{pad}" y="{h - 34}" font-family="{SANS}" font-size="15" font-weight="600" fill="{DIM}">{esc(repo)}</text>',
          f'<rect x="{cw - pad - text_width(lname, 15, True) - 22:g}" y="{h - 46}" width="12" height="12" fill="{lcolor}"/>',
          f'<text x="{cw - pad}" y="{h - 34}" text-anchor="end" font-family="{SANS}" font-size="15" font-weight="700" '
          f'fill="{MUTED}">{esc(lname)}</text>']
    write(f"project-{pr['slug']}.svg", panel(cw, h, "".join(p), label=f"{title} - {pr['desc']}",
                                             tab="NEW QUEST" if pr.get("new") else "SIDE QUEST", tab_color=c))


# ════════════════════════════════════════════════════════════════════════════
#  LIVE CARDS
# ════════════════════════════════════════════════════════════════════════════
QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100) {
      totalCount
      nodes {
        name
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount weekday } }
      }
    }
  }
}"""


def fetch():
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode(),
            headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                     "User-Agent": f"{LOGIN}-profile-builder"})
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = json.load(r)
    else:
        raw = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}", "-F", f"login={LOGIN}"],
                             check=True, capture_output=True, text=True).stdout
        payload = json.loads(raw)
    if payload.get("errors"):
        raise RuntimeError(payload["errors"])
    return payload["data"]["user"]


def longest_streak(days):
    best = run = 0
    for d in sorted(days, key=lambda d: d["date"]):
        run = run + 1 if d["contributionCount"] > 0 else 0
        best = max(best, run)
    return best


def build_activity(u):
    cal = u["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"]
    days = [d for wk in weeks for d in wk["contributionDays"]]
    active = sum(1 for d in days if d["contributionCount"] > 0)
    longest = longest_streak(days)
    by_month = {}
    for d in days:
        by_month[d["date"][:7]] = by_month.get(d["date"][:7], 0) + d["contributionCount"]
    best_key = max(by_month, key=by_month.get) if by_month else None
    best_n = by_month.get(best_key, 0)
    best_name = dt.date.fromisoformat(best_key + "-01").strftime("%B") if best_key else "-"
    nonzero = sorted(d["contributionCount"] for d in days if d["contributionCount"] > 0)

    def level(n):
        if n == 0 or not nonzero:
            return 0
        q = [nonzero[int(len(nonzero) * f)] for f in (0.25, 0.5, 0.75)]
        return 1 if n <= q[0] else 2 if n <= q[1] else 3 if n <= q[2] else 4

    def plural(n, w):
        return w if n == 1 else w + "s"

    cw, pad = FULL, 40
    p = [f'<text x="{cw - pad}" y="42" text-anchor="end" font-family="{SANS}" font-size="16" fill="{DIM}">'
         f'Last 12 months on GitHub</text>']
    metrics = [(f"{cal['totalContributions']:,}", "Contributions", GOLD),
               (f"{active}", f"Active {plural(active, 'day')}", GREEN),
               (f"{best_n}", f"Best month, {best_name}", BLUE),
               (f"{longest}", f"Longest streak, {plural(longest, 'day')}", RED)]
    tw_ = (cw - 2 * pad - 3 * 20) / 4
    for i, (val, lab, col) in enumerate(metrics):
        x = pad + i * (tw_ + 20)
        p += [f'<rect x="{x:g}" y="76" width="{tw_:g}" height="118" rx="5" fill="{SLOT}"/>',
              f'<rect x="{x:g}" y="76" width="{tw_:g}" height="5" rx="2" fill="{col}"/>',
              f'<g class="a pop" style="animation-delay:{0.2 + i * 0.15:.2f}s">'
              f'{pix(val, x + 24, 104, 5, TEXT, shadow="#000")}</g>',
              f'<text x="{x + 24:g}" y="174" font-family="{SANS}" font-size="17" font-weight="600" fill="{col}">{esc(lab)}</text>']

    n = len(weeks)
    gx, gy = pad + 46, 260
    step = (cw - pad - gx) / n
    cell = step - 4
    starts, last_m = [], None
    for wi, wk in enumerate(weeks):
        first = wk["contributionDays"][0]["date"]
        if first[5:7] != last_m:
            last_m = first[5:7]
            starts.append((wi, first))
    for j, (wi, first) in enumerate(starts):
        nxt = starts[j + 1][0] if j + 1 < len(starts) else n
        if nxt - wi >= 3:  # a partial month at either edge would collide with its neighbour's label
            p.append(f'<text x="{gx + wi * step:.1f}" y="{gy - 12}" font-family="{SANS}" font-size="15" '
                     f'fill="{DIM}">{dt.date.fromisoformat(first).strftime("%b")}</text>')
    for row, lab in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        p.append(f'<text x="{gx - 12}" y="{gy + row * step + cell * 0.8:.1f}" text-anchor="end" '
                 f'font-family="{SANS}" font-size="15" fill="{DIM}">{lab}</text>')
    for wi, wk in enumerate(weeks):
        for d in wk["contributionDays"]:
            p.append(f'<rect x="{gx + wi * step:.1f}" y="{gy + d["weekday"] * step:.1f}" width="{cell:.1f}" '
                     f'height="{cell:.1f}" rx="1.5" fill="{HEAT[level(d["contributionCount"])]}"/>')
    # One selection box walks the grid week by week, like a cursor in an inventory.
    css = (f".scan{{animation:scan 12s steps({n}) infinite}}"
           f"@keyframes scan{{from{{transform:translateX(0)}}to{{transform:translateX({n * step:.1f}px)}}}}"
           ".scan{opacity:1}@media (prefers-reduced-motion:reduce){.scan{opacity:0}}")
    p.append(f'<rect class="scan" x="{gx - 2:.1f}" y="{gy - 2}" width="{cell + 4:.1f}" height="{7 * step:.1f}" rx="2" '
             f'fill="none" stroke="#FFFFFF" stroke-opacity=".75" stroke-width="2"/>')
    ly = gy + 7 * step + 26
    p.append(f'<text x="{gx}" y="{ly + 14:.1f}" font-family="{SANS}" font-size="15" fill="{DIM}">'
             f'{cal["totalContributions"]:,} contributions. On GitHub since {u["createdAt"][:4]}.</text>')
    lx = cw - pad - 5 * 22 - 50
    p.append(f'<text x="{lx - 12}" y="{ly + 14:.1f}" text-anchor="end" font-family="{SANS}" font-size="15" fill="{DIM}">Less</text>')
    for i, c in enumerate(HEAT):
        p.append(f'<rect x="{lx + i * 22}" y="{ly:.1f}" width="18" height="18" rx="1.5" fill="{c}"/>')
    p.append(f'<text x="{lx + 5 * 22 + 6}" y="{ly + 14:.1f}" font-family="{SANS}" font-size="15" fill="{DIM}">More</text>')
    h = int(ly + 52)
    write("activity.svg", panel(cw, h, "".join(p), label=f"{cal['totalContributions']} contributions in the last year",
                                tab="STATS", tab_color=BLUE, css=css))


def build_languages(u):
    totals, colors = {}, {}
    counted = [r for r in u["repositories"]["nodes"] if r["name"] not in VENDORED]
    for repo in counted:
        for e in repo["languages"]["edges"]:
            name = e["node"]["name"]
            if name == "Jupyter Notebook":
                continue  # notebooks store outputs as bytes and drown everything else
            totals[name] = totals.get(name, 0) + e["size"]
            colors[name] = e["node"]["color"] or DIM
    total = sum(totals.values()) or 1
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])
    top, rest = ranked[:7], sum(v for _, v in ranked[7:])
    if rest:
        top.append(("Other", rest))
        colors["Other"] = "#6B7080"
    cw, pad = FULL, 40
    p = [f'<text x="{cw - pad}" y="42" text-anchor="end" font-family="{SANS}" font-size="16" fill="{DIM}">'
         f'By bytes, across {len(counted)} repositories I wrote</text>']
    bw, by, bh = cw - 2 * pad, 80, 28
    segs, x = [], pad
    for name, v in top:
        sw = bw * v / total
        segs.append(f'<rect x="{x:.2f}" y="{by}" width="{sw + 0.6:.2f}" height="{bh}" fill="{colors[name]}"/>')
        x += sw
    ticks = "".join(f'<rect x="{pad + i * bw / 24:.1f}" y="{by}" width="3" height="{bh}" fill="#000" fill-opacity=".35"/>'
                    for i in range(1, 24))
    p += [f'<rect x="{pad - 4}" y="{by - 4}" width="{bw + 8}" height="{bh + 8}" rx="4" fill="#15161A"/>',
          f'<g class="fill">{"".join(segs)}{ticks}'
          f'<rect x="{pad}" y="{by}" width="{bw}" height="7" fill="#fff" fill-opacity=".25"/></g>']
    cols, colw = 4, bw / 4
    for i, (name, v) in enumerate(top):
        x = pad + (i % cols) * colw
        y = 158 + (i // cols) * 42
        p += [f'<rect x="{x:.1f}" y="{y - 15}" width="16" height="16" rx="2" fill="{colors[name]}"/>',
              f'<text x="{x + 26:.1f}" y="{y}" font-family="{SANS}" font-size="19" font-weight="650" fill="{TEXT}">{esc(name)}</text>',
              f'<text x="{x + colw - 28:.1f}" y="{y}" text-anchor="end" font-family="{SANS}" font-size="16" '
              f'fill="{DIM}">{v * 100 / total:.1f}%</text>']
    h = 158 + ((len(top) - 1) // cols) * 42 + 40
    write("languages.svg", panel(cw, h, "".join(p), label="Languages by bytes", tab="LANGUAGES", tab_color=GREEN))


def build_footer():
    cw, h = FULL, 84
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    css = (".flag{transform-box:fill-box;transform-origin:left center;animation:flag 1.4s ease-in-out infinite}"
           "@keyframes flag{0%,100%{transform:skewY(0) scaleX(1)}50%{transform:skewY(-8deg) scaleX(.86)}}")
    p = (f'<rect x="26" y="64" width="22" height="8" rx="2" fill="#6B7080"/>'
         f'<rect x="35" y="14" width="4" height="52" fill="#C9CDD6"/><circle cx="37" cy="13" r="5" fill="{GOLD}"/>'
         f'<path class="flag" d="M39 18h30l-8 9 8 9H39z" fill="{GREEN}"/>'
         f'<text x="88" y="48" font-family="{SANS}" font-size="16" fill="{MUTED}">Checkpoint reached. Every card is drawn by '
         f'<tspan fill="{TEXT}" font-weight="700">scripts/build.py</tspan> and refreshed nightly.</text>'
         f'<text x="{cw - 36}" y="48" text-anchor="end" font-family="{SANS}" font-size="15" fill="{DIM}">Saved {esc(stamp)}</text>')
    write("footer.svg", panel(cw, h, p, label="Footer", css=css))


def main():
    print("static cards")
    build_hero()
    build_buttons()
    build_headers()
    build_work_nxaride()
    build_work_dendo()
    build_store_buttons()
    build_stack()
    build_featured()
    build_party_links()
    for i, pr in enumerate(PROJECTS):
        build_project(pr, i)

    print("live cards")
    try:
        u = fetch()
    except Exception as e:  # noqa: BLE001 - any failure here means "keep yesterday's"
        print(f"  ! GitHub API unavailable ({e}); keeping the existing live cards", file=sys.stderr)
        return
    build_activity(u)
    build_languages(u)
    build_footer()


if __name__ == "__main__":
    main()
