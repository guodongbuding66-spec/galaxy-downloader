from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs" / "design"
DESKTOP_UI = ROOT / "local-engine" / "desktop_ui.py"
RUNTIME_TOKENS = ROOT / "local-engine" / "desktop_design_tokens.py"

REQUIRED_FILES = (
    "DESIGN.md",
    "TOKENS.md",
    "ICONOGRAPHY.md",
    "MOTION.md",
    "COMPONENTS.md",
    "ACCESSIBILITY.md",
    "SCREEN_MAP.md",
)

REQUIRED_COMPONENTS = (
    "Button",
    "IconButton",
    "Input",
    "Select",
    "Checkbox",
    "Switch",
    "Segmented Control",
    "Tabs",
    "Sidebar Item",
    "Table",
    "Progress",
    "Toast",
    "Dialog",
    "Drawer",
    "Tooltip",
    "Empty State",
    "Skeleton",
    "Error State",
)

# compatibility alias -> (semantic runtime token, approved value)
RUNTIME_COLORS = {
    "BG": ("bg", "#0E1116"),
    "PANEL": ("surface", "#141922"),
    "PANEL_2": ("surface_raised", "#1A2130"),
    "PANEL_3": ("surface_elevated", "#202A3A"),
    "BORDER": ("border", "#334052"),
    "BORDER_SOFT": ("border_subtle", "#273241"),
    "TEXT": ("text_primary", "#F7F9FC"),
    "MUTED": ("text_secondary", "#C2CAD6"),
    "SUBTLE": ("text_subtle", "#8F9AAA"),
    "ACCENT": ("accent", "#4F7DFF"),
    "ACCENT_HOVER": ("accent_hover", "#6C94FF"),
    "CYAN": ("info", "#7AB8E8"),
    "SUCCESS": ("success", "#65BE92"),
    "DANGER": ("danger", "#E27676"),
    "DANGER_HOVER": ("danger_hover", "#EB8989"),
    "WARNING": ("warning", "#D9A85F"),
}


def assert_design_files() -> None:
    missing = [name for name in REQUIRED_FILES if not (DESIGN / name).is_file()]
    assert not missing, f"missing design-system docs: {missing}"
    for name in REQUIRED_FILES:
        text = (DESIGN / name).read_text(encoding="utf-8")
        assert text.startswith("# "), f"{name} must start with an H1"
        assert len(text.strip()) >= 300, f"{name} is too small to be an actionable contract"


def assert_runtime_token_mapping() -> None:
    runtime_source = RUNTIME_TOKENS.read_text(encoding="utf-8")
    facade_source = DESKTOP_UI.read_text(encoding="utf-8")
    docs = (DESIGN / "TOKENS.md").read_text(encoding="utf-8")

    for alias, (semantic_name, value) in RUNTIME_COLORS.items():
        semantic_pattern = rf'^\s*"{re.escape(semantic_name)}"\s*:\s*"{re.escape(value)}",?$'
        assert re.search(semantic_pattern, runtime_source, flags=re.MULTILINE), (
            f"runtime semantic token changed without design update: {semantic_name}"
        )
        alias_pattern = rf'^{re.escape(alias)}\s*=\s*COLOR\["{re.escape(semantic_name)}"\]$'
        assert re.search(alias_pattern, runtime_source, flags=re.MULTILINE), (
            f"runtime compatibility alias is not token-backed: {alias}"
        )
        assert value in docs and f"`{alias}`" in docs, f"token mapping missing: {alias}"
        assert value not in facade_source, f"desktop_ui duplicated semantic color literal: {alias}"

    assert "from desktop_design_tokens import (" in facade_source
    assert "_RUNTIME_ALIASES" in facade_source


def _literal_assignment(path: Path, name: str):
    # Read literal data from source rather than importing the appearance
    # preference or a Tk runtime. This works on headless CI without a user HOME.
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            val = node.value
            if isinstance(val, ast.Call) and isinstance(val.func, ast.Name) and val.func.id == "MappingProxyType":
                assert len(val.args) == 1 and not val.keywords
                val = val.args[0]
            return ast.literal_eval(val)
    raise AssertionError(f"missing literal runtime assignment: {name}")


def assert_current_theme_motion_contract() -> None:
    tokens = (DESIGN / "TOKENS.md").read_text(encoding="utf-8")
    design = (DESIGN / "DESIGN.md").read_text(encoding="utf-8")
    motion_doc = (DESIGN / "MOTION.md").read_text(encoding="utf-8")
    dark = _literal_assignment(RUNTIME_TOKENS, "DARK_PALETTE")
    light = _literal_assignment(RUNTIME_TOKENS, "LIGHT_PALETTE")
    assert set(dark) == set(light), "theme token sets differ"
    rows = re.findall(
        r"^\| `([a-z_]+)` \| `(#[0-9A-F]{6})` \| `(#[0-9A-F]{6})` \| (?:`[A-Z_0-9]+`|—) \|$", tokens, re.MULTILINE
    )
    documented = {key: (d, l) for key, d, l in rows}
    assert len(rows) == len(documented), "duplicate documented palette token"
    expected = {key: (dark[key], light[key]) for key in dark}
    assert documented == expected, "document both runtime palette values for every semantic token"
    appearance = RUNTIME_TOKENS.with_name("desktop_appearance.py")
    default = _literal_assignment(appearance, "DEFAULT_MODE")
    assert f"Default mode: `{default}`." in tokens, "theme default drift"
    assert "restrained blue" in design and "light-gray" in design, "design direction drift"
    motion = _literal_assignment(RUNTIME_TOKENS, "MOTION")
    for label, key in (("Fast", "fast_ms"), ("Normal", "normal_ms"), ("Slow", "slow_ms")):
        duration = motion[key]
        assert f"- {label}: {duration} ms" in motion_doc, f"{label} motion duration drift"
        assert f"`motion.{label.lower()} = {duration}ms`" in tokens, f"{label} token duration drift"
    controls = _literal_assignment(RUNTIME_TOKENS, "CONTROL")
    for key in ("button_pad_y", "button_compact_pad_y", "target_min", "target_comfortable", "focus_ring_width"):
        assert f"`{key} = {controls[key]}`" in tokens, f"control documentation drift: {key}"


def assert_component_contract() -> None:
    text = (DESIGN / "COMPONENTS.md").read_text(encoding="utf-8")
    for component in REQUIRED_COMPONENTS:
        assert f"## {component}" in text, f"component contract missing: {component}"


def assert_accessibility_contract() -> None:
    text = (DESIGN / "ACCESSIBILITY.md").read_text(encoding="utf-8").lower()
    for phrase in ("keyboard", "focus", "visible label", "color", "reduced motion", "disabled"):
        assert phrase in text, f"accessibility contract missing: {phrase}"


def assert_screen_map() -> None:
    text = (DESIGN / "SCREEN_MAP.md").read_text(encoding="utf-8")
    for screen in (
        "Home / Download Workbench",
        "Downloads",
        "Media Library",
        "Transcript",
        "AI",
        "Courses",
        "Reader",
        "Music",
        "Subscriptions",
        "Transfer Center",
        "Plugins",
        "Settings",
    ):
        assert screen in text, f"screen map missing: {screen}"


def run_test() -> None:
    assert_design_files()
    assert_runtime_token_mapping()
    assert_current_theme_motion_contract()
    assert_component_contract()
    assert_accessibility_contract()
    assert_screen_map()


if __name__ == "__main__":
    run_test()
    print("Design system documentation contract passed")
