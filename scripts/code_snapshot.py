#!/usr/bin/env python3
"""Render JSON or JSON-like notes as a sharp, syntax-colored PNG.

Install: python3 -m pip install Pillow
Run:     python3 code_snapshot.py
         python3 code_snapshot.py task.txt -o task.png
         python3 code_snapshot.py task.txt --theme dark --line-numbers
         python3 code_snapshot.py task.txt --keep-layout --scale 4

Edit EXAMPLE below or supply a UTF-8 input file. Use '-' to read stdin.
The renderer never executes input or requires it to be valid JSON.
One-line objects/arrays are indented automatically; {...} stays compact.
Multiline input retains its layout. --keep-layout disables indentation.
The formatter is for display, not syntax validation or data conversion.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys
import textwrap
from typing import Iterator

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    raise SystemExit("Install the dependency: python3 -m pip install Pillow")


# Paste your own snippet here. Ellipses and comments are allowed.
EXAMPLE = '''{
"sources": {
  "navigation_stack": {
    "kind": "NAVIGATION",
    "components": [
      "navigation_sensing",
      "localization"
    ],
    "enabled": true
  },

  "carrier_vlm": {
    "kind": "VLM",
    "components": [
      "carrier_camera",
      "vlm_service"
    ],
    "enabled": true
  },

  "human": {
    "kind": "HUMAN",
    "components": [],
    "enabled": true
  }
}
}'''

THEMES = {
    "light": {
        "background": "#FFFFFF", "header": "#F1F5F9", "border": "#D9E2EC",
        "text": "#25364A", "key": "#0758A5", "string": "#17704E",
        "number": "#8A3DB8", "literal": "#8A3DB8", "comment": "#6A7788",
        "ellipsis": "#778499", "line_number": "#8390A1", "title": "#43566D",
    },
    "dark": {
        "background": "#17212F", "header": "#202D3F", "border": "#33435A",
        "text": "#E2E8F0", "key": "#8BC7FF", "string": "#A8DFB2",
        "number": "#D1AEFF", "literal": "#D1AEFF", "comment": "#94A3B8",
        "ellipsis": "#A4B3C7", "line_number": "#889BB4", "title": "#CCD8E8",
    },
}

# Tokenize permissively: unmatched text is still rendered, never evaluated.
TOKEN = re.compile(
    r'''(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')'''
    r'|(?P<comment>//[^\n]*|\#[^\n]*|/\*[\s\S]*?\*/)'
    r'|(?P<ellipsis>\.\.\.|…)'
    r'|(?P<number>(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.]))'
    r'|(?P<literal>\b(?:true|false|null|True|False|None)\b)'
    r'|(?P<space>\s+)'
    r'|(?P<punct>[{}\[\]:,])'
    r'|(?P<other>.)'
)


def prepare_text(source: str, keep_layout: bool = False) -> str:
    """Normalize outer whitespace and indent compact object/array snippets."""
    source = textwrap.dedent(source).strip().expandtabs(4)
    if not source:
        raise ValueError("The input is empty.")
    if keep_layout or "\n" in source or source[0] not in "{[":
        return source
    matches = list(TOKEN.finditer(source))
    # Preserve comments as supplied: moving line comments could change meaning.
    if any(m.lastgroup == "comment" for m in matches):
        return source
    tokens = [m.group() for m in matches if m.lastgroup != "space"]
    lines: list[str] = []
    line = ""
    depth = 0
    index = 0

    def flush() -> None:
        nonlocal line
        if line.strip():
            lines.append("  " * depth + line.strip())
            line = ""

    while index < len(tokens):
        token = tokens[index]
        if token in ("{", "["):
            closing = "}" if token == "{" else "]"
            tail = tokens[index + 1:index + 3]
            if tail and tail[0] == closing:
                line += token + closing
                index += 2
                continue
            if len(tail) == 2 and tail[0] in ("...", "…") and tail[1] == closing:
                line += token + tail[0] + closing
                index += 3
                continue
            line += token
            flush()
            depth += 1
        elif token in ("}", "]"):
            flush()
            depth = max(0, depth - 1)
            line = token
        elif token == ",":
            line += token
            flush()
        elif token == ":":
            line += ": "
        else:
            if line and line[-1] not in " :[{" and token[:1].isalnum():
                line += " "
            line += token
        index += 1
    flush()
    return "\n".join(lines)


def spans(line: str) -> Iterator[tuple[str, str]]:
    """Yield original text fragments and their display color categories."""
    for match in TOKEN.finditer(line):
        category = match.lastgroup or "text"
        if category == "string" and line[match.end():].lstrip().startswith(":"):
            category = "key"
        if category in ("space", "punct", "other"):
            category = "text"
        yield match.group(), category


def load_font(size: int, custom: str | None) -> ImageFont.FreeTypeFont:
    """Use a real monospace font so exported text stays sharp at any scale."""
    candidates = [custom] if custom else [
        "DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "C:/Windows/Fonts/consola.ttf",
    ]
    for candidate in candidates:
        if candidate:
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    raise ValueError("No monospace font found. Supply --font /path/to/font.ttf.")


def render_png(source: str, output: Path, *, title: str, theme: str,
               scale: int, font_size: int, font_path: str | None,
               line_numbers: bool) -> tuple[int, int]:
    """Measure text first and render directly at the requested pixel scale."""
    colors = THEMES[theme]
    font = load_font(font_size * scale, font_path)
    label_font = load_font(max(14, round(font_size * 0.62)) * scale, font_path)
    lines = source.split("\n")
    padding = 40 * scale
    gap = 20 * scale
    header_height = 64 * scale if title else 0
    ascent, descent = font.getmetrics()
    line_height = max(round(font_size * 1.55 * scale), ascent + descent)
    gutter = round(label_font.getlength(str(len(lines)))) + gap if line_numbers else 0
    code_width = max(sum(font.getlength(t) for t, _ in spans(line)) for line in lines)
    title_width = label_font.getlength(title)
    width = round(max(code_width + gutter, title_width) + padding * 2)
    height = header_height + padding * 2 + len(lines) * line_height
    if width * height > 80_000_000:
        raise ValueError("Image would exceed 80 megapixels; reduce --scale or input length.")
    canvas = Image.new("RGB", (width, height), colors["background"])
    draw = ImageDraw.Draw(canvas)
    if title:
        draw.rectangle((0, 0, width, header_height), fill=colors["header"])
        draw.line((0, header_height, width, header_height), fill=colors["border"], width=scale)
        draw.text((padding, header_height / 2), title, font=label_font,
                  fill=colors["title"], anchor="lm")
    for index, line in enumerate(lines):
        y = header_height + padding + index * line_height
        if line_numbers:
            draw.text((padding + gutter - gap, y + ascent), str(index + 1),
                      font=label_font, fill=colors["line_number"], anchor="rs")
        x = float(padding + gutter)
        for fragment, category in spans(line):
            draw.text((round(x), y + ascent), fragment, font=font,
                      fill=colors[category], anchor="ls")
            x += font.getlength(fragment)
    draw.rectangle((0, 0, width - 1, height - 1), outline=colors["border"], width=scale)
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, format="PNG", dpi=(500, 500))
    return width, height


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", nargs="?", help="UTF-8 snippet file; '-' reads stdin; omitted uses EXAMPLE")
    parser.add_argument("-o", "--output", type=Path, default=Path("transport_task_snapshot.png"))
    parser.add_argument("--title", default="verification_rules.json", help="Header text; pass an empty string to hide it")
    parser.add_argument("--theme", choices=THEMES, default="dark")
    parser.add_argument("--scale", type=int, default=1, help="Render scale, 1–6; default: 3")
    parser.add_argument("--font-size", type=int, default=28, help="Base code size, 12–72; default: 28")
    parser.add_argument("--font", help="Optional monospace TTF/OTF font path")
    parser.add_argument("--line-numbers", action="store_true")
    parser.add_argument("--keep-layout", action="store_true", help="Do not indent single-line input")
    args = parser.parse_args()
    if not 1 <= args.scale <= 6 or not 12 <= args.font_size <= 72:
        parser.error("--scale must be 1–6 and --font-size must be 12–72")
    if "\n" in args.title or "\r" in args.title:
        parser.error("--title must be a single line")
    try:
        raw = EXAMPLE if args.input is None else (sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8-sig"))
        source = prepare_text(raw, keep_layout=args.keep_layout)
        width, height = render_png(source, args.output, title=args.title, theme=args.theme,
                                   scale=args.scale, font_size=args.font_size,
                                   font_path=args.font, line_numbers=args.line_numbers)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"Saved {args.output.resolve()} ({width} × {height} px)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
