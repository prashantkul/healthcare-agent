"""Color themes for the demo CLI (Rich styles).

`clinical` mirrors the results report (cool neutrals, teal accent). Semantic colors
(good / warn / danger) are shared by every theme so urgency and safety status always
read the same way; only the accent and neutrals change between themes.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.theme import Theme


@dataclass(frozen=True)
class Palette:
    name: str
    accent: str
    accent_soft: str
    ink: str
    muted: str
    line: str
    good: str = "#1E8E5A"
    warn: str = "#C98A0F"
    danger: str = "#C0392B"


PALETTES: dict[str, Palette] = {
    # teal on cool grey - matches the report artifact
    "clinical": Palette("clinical", accent="#0E9E9B", accent_soft="#7ED9CE", ink="default", muted="#8A9AA8", line="#3A4752"),
    # deep violet accent - for dark terminals
    "midnight": Palette("midnight", accent="#8B7BFF", accent_soft="#C7BFFF", ink="default", muted="#8E93A6", line="#3B3F55"),
    # amber on charcoal - high contrast projector-friendly
    "ember": Palette("ember", accent="#F0A028", accent_soft="#FFD08A", ink="default", muted="#9A9388", line="#4A453C"),
    # no color at all - for logs / accessibility
    "mono": Palette("mono", accent="bold", accent_soft="bold", ink="default", muted="dim", line="dim", good="bold", warn="bold", danger="bold reverse"),
}


def rich_theme(p: Palette) -> Theme:
    return Theme(
        {
            "accent": p.accent,
            "accent.soft": p.accent_soft,
            "muted": p.muted,
            "line": p.line,
            "good": p.good,
            "warn": p.warn,
            "danger": p.danger,
            "title": f"bold {p.accent}",
            "eyebrow": f"bold {p.accent} ",
            "code": f"{p.accent_soft}",
            "icd": f"bold {p.accent_soft}",
            "urgency.routine": f"bold {p.good}",
            "urgency.urgent": f"bold {p.warn}",
            "urgency.emergent": f"bold white on {p.danger}" if p.name != "mono" else "bold reverse",
            "safety.ok": p.good,
            "safety.caution": p.warn,
            "safety.avoid": f"bold {p.danger}",
            "safety.unknown": p.muted,
            "tool": p.accent,
            "tool.args": p.muted,
            "bar.filled": p.accent,
            "bar.empty": p.line,
        }
    )
