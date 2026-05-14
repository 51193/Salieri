"""Satori element serializer.

Converts a list of Element objects back into a Satori element string.
"""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from salieri.adapters.satori.elements import Element

from salieri.adapters.satori.elements import Text


def serialize(elements: list[Element]) -> str:
    """Serialize a list of elements into a Satori element string."""
    parts: list[str] = []
    for el in elements:
        parts.append(_serialize_element(el))
    return "".join(parts)


def _serialize_element(el: Element) -> str:
    """Serialize a single element to its string representation."""
    if isinstance(el, Text):
        return html.escape(el.text)

    tag: str = el.tag
    if tag == "_text":
        return html.escape(getattr(el, "text", ""))

    attrs: list[tuple[str, str]] = _collect_attrs(el)

    has_children: bool = _has_children(el)
    children: list[Element] = _get_children(el)

    attr_str: str = "".join(
        f' {k}="{html.escape(str(v))}"' for k, v in attrs
    )

    if not has_children:
        return f"<{tag}{attr_str}/>"

    if children:
        inner: str = "".join(_serialize_element(c) for c in children)
        return f"<{tag}{attr_str}>{inner}</{tag}>"

    return f"<{tag}{attr_str}></{tag}>"


# ── Attribute extraction ─────────────────────────────────────────────


_SKIP_ATTRS: set[str] = {"tag", "children"}


def _collect_attrs(el: Element) -> list[tuple[str, str]]:
    """Collect non-None, non-special attributes from an element.

    Returns sorted list of (name, value) pairs.
    """
    result: list[tuple[str, str]] = []
    for key in vars(el):
        if key in _SKIP_ATTRS:
            continue
        val: object = getattr(el, key)
        if val is not None:
            result.append((key, str(val)))
    result.sort(key=lambda x: x[0])
    return result


# ── Child access ──────────────────────────────────────────────────────


def _has_children(el: Element) -> bool:
    """Check if element is a container type (has a children list attribute)."""
    ch: object = getattr(el, "children", None)
    return isinstance(ch, list)


def _get_children(el: Element) -> list[Element]:
    """Get children list from an element, or empty list."""
    ch: object = getattr(el, "children", None)
    if isinstance(ch, list):
        return ch
    return []


# ── Plain text extraction ─────────────────────────────────────────────


def to_plain_text(elements: list[Element]) -> str:
    """Extract plain text from elements, discarding formatting and media."""
    parts: list[str] = []
    _extract_text(elements, parts)
    return "".join(parts)


def _extract_text(elements: list[Element], parts: list[str]) -> None:
    for el in elements:
        if isinstance(el, Text):
            parts.append(el.text)
        else:
            children: list[Element] = _get_children(el)
            if children:
                _extract_text(children, parts)


def from_plain_text(text: str) -> list[Element]:
    """Wrap plain text in a list of Element objects."""
    if not text:
        return []
    return [Text(text=text)]
