#!/usr/bin/env python3
"""Generate the bundled three-page demo PDF.

Run from the repository root:
    .venv/bin/python examples/make_example_pdf.py
"""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

OUT = Path(__file__).with_name("example_document.pdf")

PAGE_W, PAGE_H = 595, 842
MARGIN = 54

CREAM = (0.969, 0.953, 0.918)
NAVY = (0.055, 0.122, 0.196)
NAVY_2 = (0.086, 0.180, 0.271)
ORANGE = (0.831, 0.404, 0.157)
GOLD = (0.933, 0.706, 0.255)
TEAL = (0.173, 0.435, 0.443)
INK = (0.118, 0.137, 0.157)
MUTED = (0.365, 0.384, 0.408)
CARD = (0.992, 0.984, 0.961)
LINE = (0.827, 0.792, 0.722)


def _text(page, rect, text, size=11, color=INK, font="helv", align=0, lineheight=1.35):
    result = page.insert_textbox(
        fitz.Rect(*rect),
        text,
        fontsize=size,
        fontname=font,
        color=color,
        align=align,
        lineheight=lineheight,
    )
    if result < 0:
        raise RuntimeError(f"Text does not fit in {rect}: {text[:40]!r}")


def _footer(page, number):
    page.draw_line(
        fitz.Point(MARGIN, 793), fitz.Point(PAGE_W - MARGIN, 793), color=LINE, width=0.8
    )
    page.insert_text(
        fitz.Point(MARGIN, 810),
        "A short tour of the Solar System",
        fontsize=8,
        fontname="helv",
        color=MUTED,
    )
    page.insert_text(
        fitz.Point(PAGE_W - MARGIN - 22, 810),
        f"{number} / 3",
        fontsize=8,
        fontname="helv",
        color=MUTED,
    )


def _background(page):
    page.draw_rect(
        fitz.Rect(0, 0, PAGE_W, PAGE_H), color=None, fill=CREAM, width=0
    )


def page_one(doc):
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    page.draw_rect(fitz.Rect(0, 0, PAGE_W, 292), color=None, fill=NAVY, width=0)
    page.draw_rect(fitz.Rect(0, 283, PAGE_W, 292), color=None, fill=ORANGE, width=0)

    # Simple orbital illustration in the upper-right corner.
    center = fitz.Point(505, 72)
    page.draw_circle(center, 22, color=None, fill=GOLD, width=0)
    for radius in (35, 51):
        page.draw_circle(center, radius, color=(0.45, 0.58, 0.65), width=0.7)
    page.draw_circle(fitz.Point(456, 54), 5.5, color=None, fill=(0.73, 0.83, 0.86), width=0)
    page.draw_circle(fitz.Point(548, 112), 7, color=None, fill=(0.89, 0.48, 0.24), width=0)

    page.insert_text(
        fitz.Point(MARGIN, 58),
        "SOLAR SYSTEM FIELD GUIDE  /  01",
        fontsize=8.5,
        fontname="hebo",
        color=GOLD,
    )
    page.insert_text(
        fitz.Point(MARGIN, 128),
        "Exploring the Solar System",
        fontsize=29,
        fontname="hebo",
        color=(0.985, 0.972, 0.936),
    )
    _text(
        page,
        (MARGIN, 148, 465, 222),
        "A brief, narrated journey from the rocky worlds near the Sun to the "
        "cold giants at the edge of the planetary neighborhood.",
        size=12.5,
        color=(0.84, 0.86, 0.84),
        lineheight=1.4,
    )

    page.insert_text(
        fitz.Point(MARGIN, 340),
        "An ordinary star, an extraordinary family",
        fontsize=15,
        fontname="hebo",
        color=NAVY,
    )
    _text(
        page,
        (MARGIN, 356, 541, 432),
        "Our solar system is home to eight planets, bound to the Sun by gravity. "
        "Four are small, rocky worlds with solid surfaces. The other four are "
        "enormous planets made mostly of gas and ice. Between and beyond them lie "
        "moons, asteroids, comets, and a great deal of empty space.",
        size=11.5,
        color=INK,
        lineheight=1.5,
    )

    # Three stat cards.
    card_y = 462
    card_h = 112
    gap = 14
    card_w = (PAGE_W - 2 * MARGIN - 2 * gap) / 3
    stats = [
        ("8", "planets", "four rocky, four giant"),
        ("4.6 B", "years old", "the age of the system"),
        ("1", "star", "the Sun, our anchor"),
    ]
    for index, (value, label, detail) in enumerate(stats):
        x0 = MARGIN + index * (card_w + gap)
        page.draw_rect(
            fitz.Rect(x0, card_y, x0 + card_w, card_y + card_h),
            color=None,
            fill=CARD,
            width=0,
        )
        page.draw_rect(
            fitz.Rect(x0, card_y, x0 + card_w, card_y + 4),
            color=None,
            fill=ORANGE if index != 1 else TEAL if index == 2 else GOLD,
            width=0,
        )
        page.insert_text(
            fitz.Point(x0 + 16, card_y + 42),
            value,
            fontsize=24,
            fontname="hebo",
            color=NAVY,
        )
        page.insert_text(
            fitz.Point(x0 + 16, card_y + 61),
            label,
            fontsize=10.5,
            fontname="hebo",
            color=INK,
        )
        page.insert_text(
            fitz.Point(x0 + 16, card_y + 82),
            detail,
            fontsize=8.5,
            fontname="helv",
            color=MUTED,
        )

    page.draw_rect(
        fitz.Rect(MARGIN, 606, 541, 702), color=None, fill=(0.91, 0.94, 0.91), width=0
    )
    page.draw_rect(
        fitz.Rect(MARGIN, 606, MARGIN + 4, 702), color=None, fill=TEAL, width=0
    )
    page.insert_text(
        fitz.Point(MARGIN + 20, 634),
        "WHAT TO NOTICE",
        fontsize=8.5,
        fontname="hebo",
        color=TEAL,
    )
    _text(
        page,
        (MARGIN + 20, 643, 520, 690),
        "Planet size and distance are not drawn to scale anywhere in this guide. "
        "The point is the order of the family and the contrast between its rocky "
        "and giant members.",
        size=10,
        color=INK,
        lineheight=1.4,
    )

    _footer(page, 1)
    return page


def page_two(doc):
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _background(page)
    page.insert_text(
        fitz.Point(MARGIN, 62),
        "02  /  THE INNER WORLDS",
        fontsize=8.5,
        fontname="hebo",
        color=ORANGE,
    )
    page.insert_text(
        fitz.Point(MARGIN, 102),
        "The Inner Planets",
        fontsize=27,
        fontname="hebo",
        color=NAVY,
    )
    _text(
        page,
        (MARGIN, 118, 535, 158),
        "Close to the Sun, four small rocky planets share a crowded neighborhood.",
        size=11,
        color=MUTED,
    )

    planets = [
        ("Mercury", "The smallest planet. A day on Mercury lasts longer than its year.", "0.39 AU"),
        ("Venus", "A runaway greenhouse world wrapped in thick, reflective clouds.", "0.72 AU"),
        ("Earth", "Our home: the only known world with liquid surface oceans.", "1.00 AU"),
        ("Mars", "A cold desert planet with polar ice and the solar system's tallest volcano.", "1.52 AU"),
    ]
    grid_top = 178
    card_w = (PAGE_W - 2 * MARGIN - 14) / 2
    card_h = 130
    for index, (name, description, distance) in enumerate(planets):
        column = index % 2
        row = index // 2
        x0 = MARGIN + column * (card_w + 14)
        y0 = grid_top + row * (card_h + 14)
        page.draw_rect(
            fitz.Rect(x0, y0, x0 + card_w, y0 + card_h),
            color=None,
            fill=CARD,
            width=0,
        )
        colors = [(0.61, 0.63, 0.64), (0.85, 0.67, 0.38), (0.32, 0.56, 0.67), (0.77, 0.40, 0.27)]
        page.draw_circle(fitz.Point(x0 + 24, y0 + 31), 13, color=None, fill=colors[index], width=0)
        page.insert_text(
            fitz.Point(x0 + 47, y0 + 37),
            name,
            fontsize=14,
            fontname="hebo",
            color=NAVY,
        )
        page.insert_text(
            fitz.Point(x0 + card_w - 18, y0 + 33),
            distance,
            fontsize=8,
            fontname="helv",
            color=MUTED,
        )
        _text(
            page,
            (x0 + 18, y0 + 56, x0 + card_w - 18, y0 + 111),
            description,
            size=9.5,
            color=INK,
            lineheight=1.4,
        )

    # Chart panel.  The demo script highlights this panel as a rectangle.
    chart_top = 476
    page.draw_rect(
        fitz.Rect(MARGIN, chart_top, 541, 778), color=None, fill=NAVY, width=0
    )
    page.insert_text(
        fitz.Point(MARGIN + 22, chart_top + 29),
        "Average distance from the Sun",
        fontsize=14,
        fontname="hebo",
        color=(0.97, 0.95, 0.89),
    )
    page.insert_text(
        fitz.Point(MARGIN + 22, chart_top + 47),
        "in astronomical units (AU)  |  1 AU = Earth-Sun distance",
        fontsize=8,
        fontname="helv",
        color=(0.66, 0.72, 0.75),
    )

    chart_left = MARGIN + 106
    chart_bottom = chart_top + 255
    max_au = 1.65
    max_width = 276
    bar_h = 26
    for index, (name, _description, distance) in enumerate(planets):
        value = float(distance.split()[0])
        y = chart_top + 76 + index * 46
        page.insert_text(
            fitz.Point(MARGIN + 22, y + bar_h / 2 + 3),
            name,
            fontsize=9,
            fontname="hebo",
            color=(0.91, 0.89, 0.82),
        )
        width = max_width * value / max_au
        page.draw_rect(
            fitz.Rect(chart_left, y, chart_left + width, y + bar_h),
            color=None,
            fill=GOLD if index != 3 else ORANGE,
            width=0,
        )
        page.insert_text(
            fitz.Point(chart_left + width + 8, y + 17),
            f"{value:.2f}",
            fontsize=8.5,
            fontname="helv",
            color=(0.88, 0.86, 0.80),
        )

    page.draw_line(
        fitz.Point(chart_left, chart_top + 72),
        fitz.Point(chart_left, chart_bottom),
        color=(0.32, 0.40, 0.45),
        width=0.8,
    )
    page.draw_line(
        fitz.Point(chart_left, chart_bottom),
        fitz.Point(535, chart_bottom),
        color=(0.32, 0.40, 0.45),
        width=0.8,
    )

    _footer(page, 2)
    return page


def page_three(doc):
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _background(page)
    page.insert_text(
        fitz.Point(MARGIN, 62),
        "03  /  THE OUTER WORLDS",
        fontsize=8.5,
        fontname="hebo",
        color=ORANGE,
    )
    page.insert_text(
        fitz.Point(MARGIN, 102),
        "The Outer Planets",
        fontsize=27,
        fontname="hebo",
        color=NAVY,
    )
    _text(
        page,
        (MARGIN, 118, 535, 168),
        "Beyond the asteroid belt, the giants of the solar system keep their "
        "distance from the Sun, and from one another.",
        size=11,
        color=MUTED,
    )

    # Diagram panel: the demo highlights this whole image-like region.
    panel = fitz.Rect(MARGIN, 195, 541, 530)
    page.draw_rect(panel, color=None, fill=NAVY, width=0)
    page.insert_text(
        fitz.Point(MARGIN + 22, 225),
        "Not to scale  |  a look at the giant planets",
        fontsize=8,
        fontname="helv",
        color=(0.70, 0.76, 0.78),
    )
    # A small, deliberately illustrative family portrait.  Everything stays
    # inside the panel so the highlight region reads as one clean unit.
    accent_line = (0.30, 0.43, 0.50)
    for sx, sy, sr in [
        (80, 250, 1.4), (160, 238, 1.0), (360, 268, 1.2), (518, 238, 1.1),
        (474, 284, 0.8), (276, 230, 0.9), (536, 470, 1.0), (72, 480, 0.9),
        (202, 287, 0.8), (452, 252, 0.7),
    ]:
        page.draw_circle(fitz.Point(sx, sy), sr, color=None, fill=(0.55, 0.63, 0.66), width=0)

    sun_center = fitz.Point(100, 371)
    page.draw_circle(sun_center, 39, color=(0.43, 0.37, 0.20), width=0.6)
    page.draw_circle(sun_center, 26, color=None, fill=GOLD, width=0)
    page.insert_text(
        fitz.Point(86, 446),
        "Sun",
        fontsize=8.5,
        fontname="hebo",
        color=(0.89, 0.87, 0.81),
    )

    giant_positions = [
        ("Jupiter", 216, 333, 30, (0.79, 0.60, 0.42), "Gas giant  |  5.2 AU"),
        ("Saturn", 326, 307, 22, (0.87, 0.76, 0.52), "Gas giant  |  9.5 AU"),
        ("Uranus", 420, 365, 14, (0.53, 0.83, 0.85), "Ice giant  |  19.2 AU"),
        ("Neptune", 506, 333, 14, (0.34, 0.49, 0.82), "Ice giant  |  30.1 AU"),
    ]
    for name, x, y, radius, color, detail in giant_positions:
        if name == "Saturn":
            page.draw_oval(
                fitz.Rect(x - 37, y - 8, x + 37, y + 8),
                color=(0.90, 0.82, 0.60),
                width=1.4,
            )
        page.draw_circle(fitz.Point(x, y), radius, color=None, fill=color, width=0)
        if name == "Jupiter":
            for offset in (-9, 1, 10):
                page.draw_line(
                    fitz.Point(x - radius * 0.87, y + offset),
                    fitz.Point(x + radius * 0.87, y + offset),
                    color=(0.68, 0.48, 0.31),
                    width=1,
                )
        if name == "Saturn":
            page.draw_oval(
                fitz.Rect(x - 37, y - 8, x + 37, y + 8),
                color=(0.90, 0.82, 0.60),
                width=0,
            )
            page.draw_line(
                fitz.Point(x - 37, y),
                fitz.Point(x + 37, y),
                color=(0.98, 0.92, 0.72),
                width=1.2,
            )
        page.draw_line(
            fitz.Point(x, y + radius + 4),
            fitz.Point(x, 425),
            color=accent_line,
            width=0.6,
        )
        page.insert_text(
            fitz.Point(x - len(name) * 2.1, 439),
            name,
            fontsize=8.5,
            fontname="hebo",
            color=(0.93, 0.91, 0.85),
        )
        page.insert_text(
            fitz.Point(x - len(detail) * 2.0, 453),
            detail,
            fontsize=7,
            fontname="helv",
            color=(0.67, 0.73, 0.75),
        )
    page.insert_text(
        fitz.Point(MARGIN + 22, 509),
        "Distances increase sharply: Neptune is about 30 times farther from the Sun than Earth.",
        fontsize=8.5,
        fontname="helv",
        color=(0.75, 0.80, 0.81),
    )

    page.insert_text(
        fitz.Point(MARGIN, 572),
        "Gas giants, ice giants, and a lot of room",
        fontsize=14,
        fontname="hebo",
        color=NAVY,
    )
    _text(
        page,
        (MARGIN, 586, 541, 695),
        "Jupiter and Saturn are the gas giants: massive worlds of hydrogen and "
        "helium with deep atmospheres. Uranus and Neptune are called ice giants, "
        "rich in water, methane, and ammonia. Their orbits are so far apart that "
        "sunlight itself takes hours to reach them.",
        size=10.5,
        color=INK,
        lineheight=1.5,
    )
    page.draw_rect(
        fitz.Rect(MARGIN, 724, 541, 755), color=None, fill=(0.91, 0.94, 0.91), width=0
    )
    page.insert_text(
        fitz.Point(MARGIN + 16, 745),
        "One star | eight planets | an enormous amount of space between them",
        fontsize=10,
        fontname="hebo",
        color=TEAL,
    )

    _footer(page, 3)
    return page


def main():
    doc = fitz.open()
    page_one(doc)
    page_two(doc)
    page_three(doc)
    doc.set_metadata(
        {
            "title": "Exploring the Solar System",
            "author": "PDF Narrator demo",
            "subject": "A three-page example for the PDF Narrator app",
        }
    )
    doc.save(OUT, garbage=4, deflate=True)
    doc.close()
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
