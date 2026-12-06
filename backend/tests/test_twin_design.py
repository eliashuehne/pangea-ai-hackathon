"""Guardrails for the design rules of the twin screen (docs/twin-design.md).

Johannes decided the design of the twin screen on 2026-12-05. These tests fail
when the colour code of the twin and the palette table of the rules drift apart,
when a PR adds a screen component beside the one surface of the twin, or when
the rule files stop pointing to the design rules. To change a colour or add a
component on purpose, get Johannes' decision first; then change the rules, the
code and the lists below in the same PR and name the decision in the PR
description.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "docs" / "twin-design.md"
E1_CODE = ROOT / "web" / "src" / "twin" / "e1" / "code.ts"
LOOK = ROOT / "web" / "src" / "twin" / "look.ts"
VIEW_PREFERENCES = ROOT / "web" / "src" / "twin" / "viewPreferences.ts"

# Subject in the palette table of the rules -> key of `hue` in web/src/twin/e1/code.ts.
SUBJECTS = {
    "River flood": "river", "Coastal flood": "coast", "Wildfire": "fire", "Heat": "heat",
    "Landslide": "landslide", "Liquefaction": "liquefaction", "Plan": "plan", "Network": "network",
}

# React components directly in web/src/twin/. Twin.tsx is the scene. The others are
# panels of the app from before the surface (docs/twin-design.md, section 2): they
# open from the menu of the surface and get no siblings.
TWIN_TOP_COMPONENTS = {
    "Twin.tsx", "ProjectDataPanel.tsx", "SidePanel.tsx", "ViewOptions.tsx", "ViewerSettings.tsx",
}

# Copies of palette hues in other files of the twin: file -> {key in that file: key of `hue`}.
# A copy must equal the hue of the light set. New code reads web/src/twin/e1/code.ts instead
# of adding a copy; do not add files here to make a new copy pass.
COPIES = {
    "web/src/twin/look.ts": {
        "flood_river": "river", "flood_coast": "coast", "wildfire": "fire",
        "landslide": "landslide", "liquefaction": "liquefaction", "district": "plan", "outline": "plan",
    },
    "web/src/twin/scene/e1.ts": {"river": "river", "coast": "coast", "fire": "fire", "plan": "plan"},
    # "CONST.key" reads the key inside `const CONST = { ... }`.
    "web/src/twin/scene/Hazards.tsx": {"RIVER.edge": "river", "COAST.tint": "coast", "FIRE.tint": "fire", "HEAT.tint": "heat"},
}
# Copies that differ from the palette on 2026-12-05: the tones the second city proposed before
# the layers session set landslide and liquefaction. A fixed entry may stay until the list is
# cleaned up (so the order of merges cannot break main); never add one.
KNOWN_DRIFT = {("web/src/twin/look.ts", "landslide"), ("web/src/twin/look.ts", "liquefaction")}

# Rule files that must keep their pointer to the design rules.
POINTERS = {"AGENTS.md": "docs/twin-design.md", "web/AGENTS.md": "docs/twin-design.md",
            "docs/decisions.md": "twin-design.md"}

ROW = re.compile(r"^\|\s*([^|`]+?)\s*\|\s*`(#[0-9a-fA-F]{6})`\s*\|\s*`(#[0-9a-fA-F]{6})`\s*\|", re.M)
PAIR = re.compile(r"(\w+):\s*\"(#[0-9a-fA-F]{6})\"")


def _rules_palette() -> dict[str, tuple[str, str]]:
    """Subject -> (hue on a light ground, hue on a dark ground), from the table of the rules."""
    text = RULES.read_text(encoding="utf-8")
    return {subject: (light.lower(), dark.lower()) for subject, light, dark in ROW.findall(text)}


def _code_hues(name: str) -> dict[str, str]:
    """The `hue` block of the colour set `name` (LIGHT or DARK) in the E1 code."""
    text = E1_CODE.read_text(encoding="utf-8")
    found = re.search(rf"const {name}\b[^=]*=\s*\{{\s*hue:\s*\{{([^}}]*)\}}", text)
    assert found, f"{E1_CODE.relative_to(ROOT)} has no colour set {name} that starts with its hue block"
    return {key: value.lower() for key, value in PAIR.findall(found.group(1))}


def _components(folder: str) -> set[str]:
    """Names of the .tsx files directly in folder: tracked files, or the folder outside a git checkout."""
    prefix = f"{folder}/"
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--", folder], cwd=ROOT, capture_output=True,
                             text=True, timeout=60, check=True).stdout
        names = {p[len(prefix):] for p in out.splitlines() if p.startswith(prefix)}
        names = {n for n in names if "/" not in n}
    except (OSError, subprocess.SubprocessError):
        names = {p.name for p in (ROOT / folder).iterdir() if p.is_file()}
    return {n for n in names if n.endswith(".tsx")}


def test_rules_palette_has_one_row_per_subject():
    palette = _rules_palette()
    assert set(palette) == set(SUBJECTS), (
        f"the palette table in docs/twin-design.md names {sorted(palette)}, this test expects {sorted(SUBJECTS)}: "
        "a new subject needs Johannes' decision, a row in the table and an entry in SUBJECTS"
    )


def test_e1_hues_match_the_design_rules():
    palette = _rules_palette()
    light, dark = _code_hues("LIGHT"), _code_hues("DARK")
    wrong = [
        f"{subject}: rules {palette.get(subject)}, code {(light.get(key), dark.get(key))}"
        for subject, key in SUBJECTS.items()
        if palette.get(subject) != (light.get(key), dark.get(key))
    ]
    extra = sorted((set(light) | set(dark)) - set(SUBJECTS.values()))
    assert not wrong and not extra, (
        f"hues differ between docs/twin-design.md and web/src/twin/e1/code.ts: {wrong}; "
        f"hues in the code without a row in the rules: {extra}. A colour of the twin changes only "
        "with Johannes' decision: change the rules and the code in the same PR and name the decision"
    )


def test_copies_of_the_palette_do_not_drift():
    light = _code_hues("LIGHT")
    drift = set()
    for doc, keys in COPIES.items():
        text = (ROOT / doc).read_text(encoding="utf-8")
        pairs = dict(PAIR.findall(text))
        for key, hue in keys.items():
            found = pairs.get(key)
            if "." in key:  # a key inside one named constant
                const, inner = key.split(".")
                block = re.search(rf"const {const}\b[^=]*=\s*\{{([^}}]*)\}}", text)
                found = dict(PAIR.findall(block.group(1))).get(inner) if block else None
            if found and found.lower() != light[hue]:
                drift.add((doc, key))
    new_drift = sorted(drift - KNOWN_DRIFT)
    assert not new_drift, (
        f"copies of palette hues that differ from web/src/twin/e1/code.ts: {new_drift}. "
        "One subject has one hue (docs/twin-design.md, section 3): read the hue from e1/code.ts"
    )


def test_no_new_screen_component_beside_the_surface():
    extra = _components("web/src/twin") - TWIN_TOP_COMPONENTS
    assert not extra, (
        f"new components directly in web/src/twin/ {sorted(extra)}: the twin has one surface "
        "(docs/twin-design.md, section 2). A control is a `controls` entry of a layer and shows in the bar "
        "or the menu by itself; a part of the surface goes into web/src/twin/surface/, a part of the scene "
        "into scene/, world/ or layers/<id>/. To add a component here on purpose, get Johannes' decision "
        "and add it to TWIN_TOP_COMPONENTS"
    )


def test_rule_files_point_to_the_design_rules():
    missing = [doc for doc, target in POINTERS.items()
               if target not in (ROOT / doc).read_text(encoding="utf-8")]
    assert not missing, (
        f"{missing} no longer link docs/twin-design.md: the design rules of the twin screen are binding "
        "(Johannes, 2026-12-05); keep the pointer when you rewrite a rule file"
    )


def test_the_twin_starts_as_the_model_city_by_day():
    """Section 1 of the rules: without a parameter the twin shows the look `model`, by day, on the generated city."""
    look = LOOK.read_text(encoding="utf-8")
    found = re.search(r'export function lookFromUrl\([^)]*\)[^{]*\{\s*return [^;]*\?\s*"(\w+)"\s*:\s*"(\w+)";', look)
    assert found, "web/src/twin/look.ts has no lookFromUrl that returns one of two looks"
    assert found.group(2) == "model", (
        f"web/src/twin/look.ts: without ?look= the twin shows the look {found.group(2)!r}; "
        "docs/twin-design.md, section 1, sets the model city as the default look"
    )
    prefs = VIEW_PREFERENCES.read_text(encoding="utf-8")
    block = re.search(r"export function defaultViewPreferences\(\)[^{]*\{(.*?)\n\}", prefs, re.S)
    assert block, "web/src/twin/viewPreferences.ts has no defaultViewPreferences"
    assert re.search(r'\btime:\s*"day"', block.group(1)), (
        "web/src/twin/viewPreferences.ts: the twin does not start by day (docs/twin-design.md, section 1)"
    )
    assert re.search(r'\bmodel:\s*"generated"', block.group(1)), (
        "web/src/twin/viewPreferences.ts: the twin does not start on the generated city; "
        "the Google 3D tiles are a world behind a switch (docs/twin-design.md, section 1)"
    )

