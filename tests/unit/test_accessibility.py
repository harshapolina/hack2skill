"""Static accessibility checks on the dashboard and driver pages (WCAG 2.1 AA), run without a browser.

The markup is parsed with the standard library, so the checks are fast and run in every CI job: every form control
and button has an accessible name, ARIA and label references resolve, tables are captioned, live regions exist,
and the colour tokens meet AA contrast. Elements the dashboard creates at runtime use the same helpers
(`web/js/core.js` builds all text with ``textContent``), and `tests/frontend/dashboard.test.mjs` covers their behaviour.
"""

import re
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "web"
PAGES = ["index.html", "driver.html"]
CONTROLS = {"input", "select", "textarea"}
NAMELESS_INPUT_TYPES = {"hidden", "submit", "button"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
AA_NORMAL_TEXT = 4.5
COLOUR = re.compile(r"--([\w-]+):(#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?)\b")


class Element:
    """One parsed element: its tag, attributes, the text inside it and whether a <label> wraps it."""

    def __init__(self, tag: str, attrs: dict[str, str], in_label: bool) -> None:
        self.tag, self.attrs, self.in_label = tag, attrs, in_label
        self.text = ""

    def has_name(self, labelled: set[str]) -> bool:
        """Has an accessible name from a wrapping or linked <label>, ARIA attributes, or its own visible text."""
        return bool(
            self.in_label
            or self.attrs.get("id") in labelled
            or self.attrs.get("aria-label", "").strip()
            or self.attrs.get("aria-labelledby", "").strip()
            or (self.tag == "button" and self.text.strip())
        )


class Page(HTMLParser):
    """Collect every element with the text it contains and the label it sits in."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.elements: list[Element] = []
        self.open: list[Element] = []
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = Element(tag, {key: value or "" for key, value in attrs}, any(e.tag == "label" for e in self.open))
        self.elements.append(element)
        if tag not in VOID:
            self.open.append(element)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.open) - 1, -1, -1):
            if self.open[index].tag == tag:
                del self.open[index:]
                return

    def handle_data(self, data: str) -> None:
        hidden = any(element.attrs.get("aria-hidden") == "true" for element in self.open)
        for element in self.open:
            if not hidden:
                element.text += data

    def tags(self, *names: str) -> list[Element]:
        """Every element with one of these tag names, in document order."""
        return [element for element in self.elements if element.tag in names]

    @property
    def ids(self) -> list[str]:
        """Every id in the page, duplicates included."""
        return [element.attrs["id"] for element in self.elements if "id" in element.attrs]


def page(name: str) -> Page:
    return Page((WEB / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", PAGES)
def test_pages_declare_language_title_and_a_zoomable_viewport(name):
    parsed = page(name)
    html = parsed.tags("html")[0]
    assert html.attrs.get("lang") == "en"
    assert parsed.tags("title")[0].text.strip()
    viewport = next(meta for meta in parsed.tags("meta") if meta.attrs.get("name") == "viewport")
    assert "user-scalable=no" not in viewport.attrs["content"]
    assert "maximum-scale=1" not in viewport.attrs["content"]


@pytest.mark.parametrize("name", PAGES)
def test_every_control_and_button_has_an_accessible_name(name):
    parsed = page(name)
    labelled = {label.attrs["for"] for label in parsed.tags("label") if "for" in label.attrs}
    unnamed = [
        f"<{element.tag} id={element.attrs.get('id')!r} name={element.attrs.get('name')!r}>"
        for element in parsed.tags(*CONTROLS, "button")
        if element.attrs.get("type") not in NAMELESS_INPUT_TYPES and not element.has_name(labelled)
    ]
    assert not unnamed, unnamed


@pytest.mark.parametrize("name", PAGES)
def test_ids_are_unique_and_every_reference_resolves(name):
    parsed = page(name)
    ids = parsed.ids
    assert len(ids) == len(set(ids)), sorted({identifier for identifier in ids if ids.count(identifier) > 1})
    references = [
        (element.tag, attribute, target)
        for element in parsed.elements
        for attribute in ("for", "aria-labelledby", "aria-describedby", "aria-controls")
        for target in element.attrs.get(attribute, "").split()
    ]
    broken = [reference for reference in references if reference[2] not in ids]
    assert not broken, broken


def test_dashboard_has_landmarks_a_working_skip_link_and_live_regions():
    parsed = page("index.html")
    skip = parsed.tags("a")[0]
    assert skip.attrs["href"] == "#main" and "skip" in skip.text.casefold()
    assert any(element.tag == "main" and element.attrs.get("id") == "main" for element in parsed.elements)
    assert parsed.tags("nav")
    live = {element.attrs.get("aria-live") for element in parsed.elements}
    assert {"polite", "assertive"} <= live
    assert any(element.attrs.get("role") == "alert" for element in parsed.elements)


def test_headings_never_skip_a_level():
    levels = [int(element.tag[1]) for element in page("index.html").elements if re.fullmatch(r"h[1-6]", element.tag)]
    jumps = [(before, after) for before, after in pairwise(levels) if after > before + 1]
    assert levels[0] <= 2 and not jumps, jumps


def test_data_tables_are_captioned_with_scoped_headers():
    parsed = page("index.html")
    tables, captions = parsed.tags("table"), parsed.tags("caption")
    assert tables and len(captions) == len(tables)
    assert all(caption.text.strip() for caption in captions)
    assert all(header.attrs.get("scope") in {"col", "row"} for header in parsed.tags("th"))


def test_check_box_groups_are_grouped_and_named():
    parsed = page("index.html")
    groups = [element for element in parsed.elements if element.attrs.get("role") == "group"]
    assert all(group.attrs.get("aria-label") or group.attrs.get("aria-labelledby") for group in groups)
    assert all(fieldset_legend.text.strip() for fieldset_legend in parsed.tags("legend"))


def test_styles_keep_focus_visible_and_respect_reduced_motion():
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert ":focus-visible{outline" in css.replace(" ", "")
    assert "prefers-reduced-motion:reduce" in css.replace(" ", "")


def _luminance(colour: str) -> float:
    if len(colour) == len("#fff"):
        colour = "#" + "".join(digit * 2 for digit in colour[1:])
    channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    """WCAG 2.1 contrast ratio between two #rgb or #rrggbb colours."""
    light, dark = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize(
    ("text", "background"),
    [
        ("ink", "bg"),
        ("ink", "surface"),
        ("ink-2", "surface"),
        ("muted", "surface"),
        ("muted", "bg"),
        ("muted", "surface-2"),
        ("brand-ink", "brand"),
        ("brand", "surface"),
        ("brand", "brand-soft"),
        ("warn", "warn-soft"),
        ("danger", "danger-soft"),
        ("good", "good-soft"),
        ("info", "info-soft"),
        ("side-ink", "side"),
        ("side-ink", "side-2"),
    ],
)
def test_colour_tokens_meet_wcag_aa_contrast(text, background):
    tokens = dict(COLOUR.findall((WEB / "styles.css").read_text(encoding="utf-8").split("}", 1)[0]))
    assert contrast(tokens[text], tokens[background]) >= AA_NORMAL_TEXT


def test_contrast_formula_matches_known_values():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
