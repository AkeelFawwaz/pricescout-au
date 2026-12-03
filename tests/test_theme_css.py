"""Static checks on the light and dark palettes in styles.css."""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parent.parent / "pricescout" / "static" / "styles.css").read_text(encoding="utf-8")
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")


def _block(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{(.*?)\}", CSS, re.S)
    assert match, f"{selector} block missing"
    return match.group(1)


def _palette(selector: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", _block(selector)))


LIGHT = _palette(":root")
DARK = _palette(':root[data-theme="dark"]')


def test_no_colours_outside_the_palettes():
    rest = CSS.replace(_block(":root"), "").replace(_block(':root[data-theme="dark"]'), "")
    rest = re.sub(r"/\*.*?\*/", "", rest, flags=re.S)
    assert COLOUR.findall(rest) == [], "use a palette variable instead of a literal colour"


def test_dark_palette_defines_every_colour():
    colour_vars = {k for k, v in LIGHT.items() if COLOUR.search(v)}
    assert colour_vars <= DARK.keys(), f"missing in dark: {sorted(colour_vars - DARK.keys())}"


def _luminance(hex_colour: str) -> float:
    h = hex_colour.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    channels = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# (foreground, background, minimum ratio): 4.5 for body text (WCAG AA), 3 for borders and large text.
PAIRS = [
    ("--text", "--bg", 4.5),
    ("--text", "--surface", 4.5),
    ("--text", "--subtle", 4.5),
    ("--muted", "--surface", 4.5),
    ("--muted", "--bg", 4.5),
    ("--accent", "--surface", 4.5),
    ("--accent", "--accent-soft", 4.5),
    ("--on-accent", "--accent-fill", 4.5),
    ("--on-accent", "--good-fill", 4.5),
    ("--good", "--surface", 3),
    ("--special", "--special-soft", 4.5),
    ("--warn", "--warn-soft", 4.5),
    ("--bad", "--bad-soft", 4.5),
    ("--good", "--good-soft", 4.5),
]


@pytest.mark.parametrize("name, palette", [("light", LIGHT), ("dark", DARK)])
@pytest.mark.parametrize("fg, bg, minimum", PAIRS)
def test_contrast(name, palette, fg, bg, minimum):
    ratio = contrast(palette[fg], palette[bg])
    assert ratio >= minimum, f"{name}: {fg} on {bg} is {ratio:.2f}:1, needs {minimum}:1"
