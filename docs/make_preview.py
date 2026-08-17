#!/usr/bin/env python3
"""Render `statusline.py --demo` to docs/preview.svg.

Runs the real status line, parses the ANSI it emits, and draws it as a terminal
window so the README preview can never drift from the actual output.

    python3 docs/make_preview.py
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

CHAR_W = 8.4       # advance width of the 14px monospace font used below
LINE_H = 24
PAD_X = 18
PAD_Y = 44         # room for the title bar
BG = "#14161a"
BAR = "#1d2026"
DEFAULT_FG = "#c8ccd4"

WIDE = set("📁🌿🧠⚡🔀📊🐍🦀🐹⬢💰")
ANSI = re.compile(r"\033\[([0-9;]*)m")


def xterm256(n):
    """Standard xterm 256-colour palette -> #rrggbb."""
    if n < 16:
        base = [
            "#000000", "#cd0000", "#00cd00", "#cdcd00", "#0000ee", "#cd00cd",
            "#00cdcd", "#e5e5e5", "#7f7f7f", "#ff0000", "#00ff00", "#ffff00",
            "#5c5cff", "#ff00ff", "#00ffff", "#ffffff",
        ]
        return base[n]
    if n < 232:
        n -= 16
        levels = [0, 95, 135, 175, 215, 255]
        r, g, b = levels[n // 36], levels[(n // 6) % 6], levels[n % 6]
        return "#%02x%02x%02x" % (r, g, b)
    v = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (v, v, v)


def parse(line):
    """ANSI string -> [(text, colour, bold)] runs."""
    runs = []
    color, bold = DEFAULT_FG, False
    pos = 0
    for m in ANSI.finditer(line):
        if m.start() > pos:
            runs.append((line[pos:m.start()], color, bold))
        codes = [c for c in m.group(1).split(";") if c != ""] or ["0"]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == "0":
                color, bold = DEFAULT_FG, False
            elif c == "1":
                bold = True
            elif c == "38" and i + 2 < len(codes) and codes[i + 1] == "5":
                color = xterm256(int(codes[i + 2]))
                i += 2
            i += 1
        pos = m.end()
    if pos < len(line):
        runs.append((line[pos:], color, bold))
    return runs


def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def width(text):
    return sum(2 if ch in WIDE else 1 for ch in text)


def main():
    env = dict(os.environ, COLUMNS="150")
    out = subprocess.run(
        [sys.executable, os.path.join(ROOT, "statusline.py"), "--demo"],
        stdout=subprocess.PIPE, env=env, check=True,
    ).stdout.decode("utf-8")
    lines = [l for l in out.split("\n") if l.strip()]

    parsed = [parse(l) for l in lines]
    cols = max(sum(width(t) for t, _, _ in runs) for runs in parsed)
    # Extra slack: viewers that substitute a wider fallback font for the emoji
    # can overshoot the grid slightly, and clipped text looks broken.
    w = int(cols * CHAR_W + PAD_X * 2 + CHAR_W * 4)
    h = int(PAD_Y + (len(lines) - 1) * LINE_H + 20)

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" font-family="ui-monospace,SFMono-Regular,'
        'Menlo,Consolas,monospace" font-size="14">' % (w, h, w, h),
        '<rect width="%d" height="%d" rx="10" fill="%s"/>' % (w, h, BG),
        '<rect width="%d" height="28" rx="10" fill="%s"/>' % (w, BAR),
        '<rect y="18" width="%d" height="10" fill="%s"/>' % (w, BAR),
    ]
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        svg.append('<circle cx="%d" cy="14" r="5" fill="%s"/>' % (18 + i * 18, c))
    svg.append('<text x="%d" y="18" fill="#6b7280" font-size="11">claude code</text>'
               % (w // 2 - 34))

    for row, runs in enumerate(parsed):
        y = PAD_Y + row * LINE_H
        col = 0
        for text, color, bold in runs:
            w_cells = width(text)
            if text.strip() or (text and w_cells):
                # textLength pins each run to the cell grid, so alignment does
                # not depend on which monospace font the viewer falls back to.
                svg.append(
                    '<text x="%.1f" y="%d" fill="%s"%s textLength="%.1f" '
                    'lengthAdjust="spacingAndGlyphs" xml:space="preserve">%s</text>'
                    % (PAD_X + col * CHAR_W, y, color,
                       ' font-weight="bold"' if bold else "",
                       max(w_cells * CHAR_W, 0.1), esc(text))
                )
            col += w_cells
    svg.append("</svg>")

    dest = os.path.join(HERE, "preview.svg")
    with open(dest, "w") as fh:
        fh.write("\n".join(svg) + "\n")
    print("wrote %s (%dx%d)" % (dest, w, h))


if __name__ == "__main__":
    main()
