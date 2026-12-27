from __future__ import annotations

from types import MappingProxyType

from desktop_appearance import read_mode

# Galaxy Native Workbench v1.7.0
# High-contrast graphite surfaces + one blue operation accent. Semantic colors
# are reserved for status so the application remains calm and scannable.
DARK_PALETTE = MappingProxyType(
    {
        "bg": "#0E1116",
        "surface": "#141922",
        "surface_raised": "#1A2130",
        "surface_elevated": "#202A3A",
        "border": "#334052",
        "border_subtle": "#273241",
        "text_primary": "#F7F9FC",
        "text_secondary": "#C2CAD6",
        "text_subtle": "#8F9AAA",
        "accent": "#4F7DFF",
        "accent_hover": "#6C94FF",
        "info": "#7AB8E8",
        "success": "#65BE92",
        "warning": "#D9A85F",
        "danger": "#E27676",
        "danger_hover": "#EB8989",
        "focus": "#8EACFF",
        "danger_contrast": "#2A1013",
        "secondary_hover": "#273244",
        "on_accent": "#FFFFFF",
        # Accent fills for text controls differ from decorative/progress
        # accents. Both normal and hover meet 4.5:1 with text_primary.
        "button_primary": "#285BC1",
        "button_primary_hover": "#3468C9",
        "button_danger": "#49252C",
        "button_danger_hover": "#5B2B33",
        "button_danger_text": "#F2B1B7",
        "button_disabled": "#1A2130",
        "scroll_thumb": "#64758A",
        "scroll_thumb_hover": "#8699AF",
        "button_primary_text": "#F7F9FC",
        "checkmark": "#F7F9FC",
        "media_preview": "#111827",
        "media_preview_text": "#8F9AAA",
        "selection_fill": "#202A3A",
        "selection_text": "#F7F9FC",
    }
)

LIGHT_PALETTE = MappingProxyType({
    "bg": "#E8ECF1", "surface": "#F8FAFC", "surface_raised": "#F0F3F7",
    "surface_elevated": "#FFFFFF", "border": "#778598", "border_subtle": "#D1D9E4",
    "text_primary": "#172233", "text_secondary": "#38475A", "text_subtle": "#58687A",
    "accent": "#285BC1", "accent_hover": "#214DA8", "info": "#245D91",
    "success": "#1D7751", "warning": "#805710", "danger": "#AD3C46",
    "danger_hover": "#963039", "focus": "#2557C5", "danger_contrast": "#FFFFFF",
    "secondary_hover": "#E3EAF4", "on_accent": "#FFFFFF",
    "button_primary": "#285BC1", "button_primary_hover": "#214DA8",
    "button_danger": "#FDE9EC", "button_danger_hover": "#F7DDE1", "button_danger_text": "#992D3B",
    "button_disabled": "#E6EBF1", "scroll_thumb": "#708198", "scroll_thumb_hover": "#596A83",
    "button_primary_text": "#FFFFFF", "checkmark": "#FFFFFF",
    "selection_fill": "#285BC1", "selection_text": "#FFFFFF",
    # A neutral dark preview is content, not application chrome.
    "media_preview": "#111827", "media_preview_text": "#AFC1D6",
})
PALETTES = MappingProxyType({"dark": DARK_PALETTE, "light": LIGHT_PALETTE})
THEME_MODE = read_mode()
COLOR = PALETTES[THEME_MODE]

SPACE = MappingProxyType(
    {
        "0": 0,
        "1": 4,
        "2": 8,
        "3": 12,
        "4": 16,
        "5": 20,
        "6": 24,
        "8": 32,
        "10": 40,
    }
)

LAYOUT = MappingProxyType(
    {
        "none": SPACE["0"],
        "micro": SPACE["1"],
        "inline": SPACE["2"],
        "content": SPACE["3"],
        "section": SPACE["4"],
        "panel": SPACE["5"],
        "page": SPACE["6"],
    }
)

RADIUS = MappingProxyType({"none": 0, "sm": 4, "md": 6, "lg": 8, "pill": 999})

# The former 8/9/10pt hierarchy remained too small on Windows. V1.7 raises
# every functional label while keeping the same relative hierarchy.
TYPE = MappingProxyType(
    {
        "family": "Segoe UI",
        "caption": 9,
        "body_sm": 10,
        "body": 11,
        "title_sm": 13,
        "title": 18,
        "brand": 21,
        "display": 24,
    }
)

MOTION = MappingProxyType(
    {
        "fast_ms": 100,
        "normal_ms": 150,
        "slow_ms": 220,
        "entrance_easing": "ease-out",
        "reversible_easing": "ease-in-out",
    }
)

CONTROL = MappingProxyType(
    {
        "button_pad_x": 15,
        "button_pad_y": 8,
        "button_compact_pad_x": 11,
        "button_compact_pad_y": 6,
        "target_min": 44,
        "target_comfortable": 46,
        "focus_ring_width": 2,
    }
)

SHADOW = MappingProxyType({"none": "none", "low": "low", "dialog": "dialog"})

BG = COLOR["bg"]
PANEL = COLOR["surface"]
PANEL_2 = COLOR["surface_raised"]
PANEL_3 = COLOR["surface_elevated"]
BORDER = COLOR["border"]
BORDER_SOFT = COLOR["border_subtle"]
TEXT = COLOR["text_primary"]
MUTED = COLOR["text_secondary"]
SUBTLE = COLOR["text_subtle"]
ACCENT = COLOR["accent"]
ACCENT_HOVER = COLOR["accent_hover"]
CYAN = COLOR["info"]
SUCCESS = COLOR["success"]
WARNING = COLOR["warning"]
DANGER = COLOR["danger"]
DANGER_HOVER = COLOR["danger_hover"]
FOCUS = COLOR["focus"]


def font(size_token: str = "body", *, bold: bool = False) -> tuple[str, int] | tuple[str, int, str]:
    if size_token not in TYPE or size_token == "family":
        raise KeyError(f"unknown type token: {size_token}")
    family = str(TYPE["family"])
    size = int(TYPE[size_token])
    return (family, size, "bold") if bold else (family, size)


def target_padding(line_height: int, *, compact: bool = False) -> int:
    if line_height <= 0:
        raise ValueError("line_height must be positive")
    base = int(CONTROL["button_compact_pad_y"] if compact else CONTROL["button_pad_y"])
    required = max(0, int(CONTROL["target_min"]) - int(line_height))
    return max(base, (required + 1) // 2)


def run_self_test() -> None:
    assert COLOR["focus"] != COLOR["bg"]
    assert SPACE["1"] == 4 and SPACE["10"] == 40
    assert tuple(LAYOUT.values()) == (0, 4, 8, 12, 16, 20, 24)
    assert all(value in SPACE.values() for value in LAYOUT.values())
    assert RADIUS["pill"] == 999
    assert TYPE["caption"] < TYPE["body"] < TYPE["title"] < TYPE["brand"] < TYPE["display"]
    assert TYPE["body"] >= 11 and TYPE["caption"] >= 9
    assert MOTION["fast_ms"] < MOTION["normal_ms"] < MOTION["slow_ms"]
    assert CONTROL["target_min"] >= 44
    assert CONTROL["focus_ring_width"] >= 2
    assert DARK_PALETTE["bg"] == "#0E1116" and DARK_PALETTE["accent"] == "#4F7DFF" and DARK_PALETTE["danger"] == "#E27676"
    assert set(DARK_PALETTE) == set(LIGHT_PALETTE)
    assert COLOR is PALETTES[THEME_MODE]
    assert font("body") == ("Segoe UI", 11)
    assert font("body_sm", bold=True) == ("Segoe UI", 10, "bold")
    assert target_padding(16) >= CONTROL["button_pad_y"]
    assert target_padding(64) == CONTROL["button_pad_y"]
    try:
        target_padding(0)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid line height must fail closed")
    try:
        COLOR["bg"] = "#000000"  # type: ignore[index]
    except TypeError:
        pass
    else:
        raise AssertionError("design token mappings must be immutable")


if __name__ == "__main__":
    run_self_test()
    print("Desktop design token registry self-test passed")
