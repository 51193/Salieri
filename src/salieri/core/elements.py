"""Satori standard message elements as Python dataclasses.

Each element maps to a Satori protocol standard element tag.
The system operates on element objects internally; parser.py/serializer.py
handle the string <-> object conversion at boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = [
    "At",
    "Audio",
    "Author",
    "Bold",
    "Button",
    "Code",
    "Element",
    "Emoji",
    "File",
    "Image",
    "Italic",
    "LineBreak",
    "Link",
    "Message",
    "Paragraph",
    "Quote",
    "Sharp",
    "Spoiler",
    "Strikethrough",
    "Subscript",
    "Superscript",
    "Text",
    "Underline",
    "Video",
    "is_void",
    "resolve_tag",
]


class Element:
    """Base for all message elements."""
    tag: str = ""


@dataclass
class Text(Element):
    tag: str = "_text"
    text: str = ""


# ── Void (self-closing) elements ──────────────────────────────────────


@dataclass
class At(Element):
    tag: str = "at"
    id: str | None = None
    name: str | None = None
    role: str | None = None
    type: str | None = None


@dataclass
class Sharp(Element):
    tag: str = "sharp"
    id: str = ""
    name: str | None = None


@dataclass
class Emoji(Element):
    tag: str = "emoji"
    id: str | None = None
    name: str | None = None


@dataclass
class Image(Element):
    tag: str = "img"
    src: str = ""
    title: str | None = None
    width: str | None = None
    height: str | None = None


@dataclass
class Audio(Element):
    tag: str = "audio"
    src: str = ""
    title: str | None = None
    duration: str | None = None
    poster: str | None = None


@dataclass
class Video(Element):
    tag: str = "video"
    src: str = ""
    title: str | None = None
    width: str | None = None
    height: str | None = None
    duration: str | None = None
    poster: str | None = None


@dataclass
class File(Element):
    tag: str = "file"
    src: str = ""
    title: str | None = None
    poster: str | None = None


@dataclass
class LineBreak(Element):
    tag: str = "br"


# ── Container elements ─────────────────────────────────────────────────


@dataclass
class Link(Element):
    tag: str = "a"
    href: str = ""
    children: list[Element] = field(default_factory=list)


@dataclass
class Bold(Element):
    tag: str = "b"
    children: list[Element] = field(default_factory=list)


@dataclass
class Italic(Element):
    tag: str = "i"
    children: list[Element] = field(default_factory=list)


@dataclass
class Underline(Element):
    tag: str = "u"
    children: list[Element] = field(default_factory=list)


@dataclass
class Strikethrough(Element):
    tag: str = "s"
    children: list[Element] = field(default_factory=list)


@dataclass
class Spoiler(Element):
    tag: str = "spl"
    children: list[Element] = field(default_factory=list)


@dataclass
class Code(Element):
    tag: str = "code"
    children: list[Element] = field(default_factory=list)


@dataclass
class Superscript(Element):
    tag: str = "sup"
    children: list[Element] = field(default_factory=list)


@dataclass
class Subscript(Element):
    tag: str = "sub"
    children: list[Element] = field(default_factory=list)


@dataclass
class Paragraph(Element):
    tag: str = "p"
    children: list[Element] = field(default_factory=list)


@dataclass
class Quote(Element):
    tag: str = "quote"
    children: list[Element] = field(default_factory=list)


@dataclass
class Author(Element):
    tag: str = "author"
    id: str | None = None
    name: str | None = None
    avatar: str | None = None
    children: list[Element] = field(default_factory=list)


@dataclass
class Message(Element):
    tag: str = "message"
    id: str | None = None
    forward: str | None = None
    children: list[Element] = field(default_factory=list)


@dataclass
class Button(Element):
    tag: str = "button"
    id: str | None = None
    type: str | None = None
    href: str | None = None
    text: str | None = None
    theme: str | None = None
    children: list[Element] = field(default_factory=list)


# ── Element registry for tag → class lookup ───────────────────────────

_VOID_TAG_MAP: dict[str, type[Element]] = {
    "at": At,
    "sharp": Sharp,
    "emoji": Emoji,
    "img": Image,
    "audio": Audio,
    "video": Video,
    "file": File,
    "br": LineBreak,
}

_CONTAINER_TAG_MAP: dict[str, type[Element]] = {
    "a": Link,
    "b": Bold,
    "strong": Bold,
    "i": Italic,
    "em": Italic,
    "u": Underline,
    "ins": Underline,
    "s": Strikethrough,
    "del": Strikethrough,
    "spl": Spoiler,
    "code": Code,
    "sup": Superscript,
    "sub": Subscript,
    "p": Paragraph,
    "quote": Quote,
    "author": Author,
    "message": Message,
    "button": Button,
}


def resolve_tag(tag: str) -> type[Element] | None:
    """Resolve a tag name to its element dataclass type.

    Handles aliases like strong->Bold, em->Italic, ins->Underline, del->Strikethrough.
    """
    return _VOID_TAG_MAP.get(tag) or _CONTAINER_TAG_MAP.get(tag)


def is_void(tag: str) -> bool:
    """Check if a tag represents a void (self-closing) element."""
    return tag in _VOID_TAG_MAP
