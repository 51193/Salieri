"""Satori element string parser.

Converts a Satori element string (e.g. '<at id="123"/>hello<img src="url"/>')
into a list of Element objects.

Key rules from Satori protocol:
- Elements are tag-based: <tag/>, <tag>content</tag>
- Attributes: key, key="value", key='value'
- Entities: &quot; &amp; &lt; &gt;
- Comments: <!-- ... --> are ignored
- Unclosed elements become text content
"""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING

from salieri.adapters.satori.elements import (
    Text,
    is_void,
    resolve_tag,
)

if TYPE_CHECKING:
    from salieri.adapters.satori.elements import Element

__all__ = ["parse"]

# Match complete tags including attributes: <tag...> or </tag> or <tag.../>
_TAG_RE: re.Pattern[str] = re.compile(
    r"(<!--[\s\S]*?-->) | (<\/?[a-zA-Z][\w-]*(?:[^>]*?)\/?>)", re.VERBOSE
)


def parse(content: str) -> list[Element]:
    """Parse a Satori element string into a flat list of top-level elements.

    Nesting is expressed via .children fields on container elements.
    """
    if not content:
        return []

    tokens: list[tuple[str, str]] = _tokenize(content)
    root: list[Element] = []

    _build_tree(tokens, 0, root)
    return root


def _tokenize(content: str) -> list[tuple[str, str]]:
    """Tokenize content into a list of (type, value) tuples.

    Types: 'text', 'open', 'close', 'self_close'
    Comments are skipped.
    """
    tokens: list[tuple[str, str]] = []
    pos: int = 0

    for m in _TAG_RE.finditer(content):
        if m.start() > pos:
            text: str = content[pos : m.start()]
            if text.strip():
                tokens.append(("text", html.unescape(text)))

        matched: str = m.group(0)
        if matched.startswith("<!--"):
            pos = m.end()
            continue

        tag_content: str = matched[1:-1]  # strip < and >

        if matched.startswith("</"):
            # Closing tag
            name: str = tag_content[1:].strip().split()[0] if tag_content[1:].strip() else ""
            tokens.append(("close", name))
        elif matched.endswith("/>"):
            # Self-closing tag
            tokens.append(("self_close", tag_content[:-1].strip()))
        else:
            # Opening tag
            tokens.append(("open", tag_content.strip()))

        pos = m.end()

    if pos < len(content):
        remaining: str = content[pos:]
        if remaining.strip():
            tokens.append(("text", html.unescape(remaining)))

    return tokens


def _build_tree(
    tokens: list[tuple[str, str]], start: int, parent_children: list[Element]
) -> int:
    """Recursively build an element tree from tokens.

    Returns the index of the next token to process.
    """
    i: int = start
    while i < len(tokens):
        token_type, token_value = tokens[i]

        if token_type == "text":
            parent_children.append(Text(text=token_value))
            i += 1
            continue

        if token_type == "close":
            return i + 1

        if token_type in ("open", "self_close"):
            tag_name, attrs = _parse_tag_head(token_value)
            element_cls: type[Element] | None = resolve_tag(tag_name)

            if element_cls is None:
                # Unknown tag: treat as text
                parent_children.append(Text(text=_rebuild_tag(token_type, tag_name, attrs)))
                i += 1
                continue

            if is_void(tag_name) or token_type == "self_close":
                element: Element = _make_element(element_cls, attrs)
                parent_children.append(element)
                i += 1
                continue

            # Container element: parse children
            container: Element = _make_element(element_cls, attrs)
            children: list[Element] = []
            next_i: int = _build_tree(tokens, i + 1, children)
            _set_children(container, children)
            parent_children.append(container)
            i = next_i
            continue

        i += 1

    return i


# ── Tag head parsing ──────────────────────────────────────────────────


def _parse_tag_head(tag_head: str) -> tuple[str, dict[str, str]]:
    """Parse <tag attr="val" attr2='val2' bool_attr>.

    Returns (tag_name, {attr: value}).
    Boolean attributes get value ''.
    """
    parts: list[str] = _split_attrs(tag_head)
    tag_name: str = parts[0] if parts else ""
    attrs: dict[str, str] = {}

    for part in parts[1:]:
        if "=" in part:
            eq_idx: int = part.index("=")
            key: str = part[:eq_idx].strip()
            val: str = part[eq_idx + 1 :].strip()
            if val.startswith('"') and val.endswith('"') and len(val) >= 2:
                val = html.unescape(val[1:-1])
            elif val.startswith("'") and val.endswith("'") and len(val) >= 2:
                val = html.unescape(val[1:-1])
            attrs[key] = val
        elif part.strip():
            attrs[part.strip()] = ""

    return tag_name, attrs


def _split_attrs(tag_head: str) -> list[str]:
    """Split a tag head string into [tag_name, attr1, attr2, ...].

    Respects quoted attribute values.
    """
    parts: list[str] = []
    current: list[str] = []
    quote: str = ""
    in_quote: bool = False

    for ch in tag_head:
        if in_quote:
            current.append(ch)
            if ch == quote:
                in_quote = False
            continue

        if ch in ('"', "'"):
            quote = ch
            in_quote = True
            current.append(ch)
            continue

        if ch.isspace():
            if current:
                parts.append("".join(current))
                current = []
        else:
            current.append(ch)

    if current:
        parts.append("".join(current))

    return parts


# ── Element construction ──────────────────────────────────────────────


def _make_element(element_cls: type[Element], attrs: dict[str, str]) -> Element:
    """Instantiate an element from its class and parsed attributes.

    Filters unknown attributes to avoid errors from platform-specific
    extensions (e.g. QQ adding extra attributes to standard elements).
    """
    from dataclasses import fields as dc_fields

    valid_fields: set[str] = {f.name for f in dc_fields(element_cls)}  # type: ignore[arg-type]
    filtered: dict[str, str] = {k: v for k, v in attrs.items() if k in valid_fields}
    return element_cls(**filtered)


def _set_children(container: Element, children: list[Element]) -> None:
    attr: object = getattr(container, "children", None)
    if isinstance(attr, list):
        typed_attr: list[Element] = attr
        typed_attr.clear()
        typed_attr.extend(children)


def _rebuild_tag(token_type: str, tag_name: str, attrs: dict[str, str]) -> str:
    """Rebuild a tag string from parsed components (for unknown elements)."""
    attr_str: str = ""
    for k, v in attrs.items():
        if v:
            attr_str += f' {k}="{html.escape(v)}"'
        else:
            attr_str += f" {k}"

    if token_type == "self_close":
        return f"<{tag_name}{attr_str}/>"
    else:
        return f"<{tag_name}{attr_str}>"
