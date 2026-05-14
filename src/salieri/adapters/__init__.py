"""Adapters — Satori protocol and MemoryBridge clients."""

from salieri.adapters.bridge.client import BridgeClient
from salieri.adapters.bridge.session import SessionManager
from salieri.adapters.satori.client import SatoriClient
from salieri.adapters.satori.domain import build_domain_message
from salieri.adapters.satori.elements import (
    At,
    Audio,
    Author,
    Bold,
    Button,
    Code,
    Element,
    Emoji,
    File,
    Image,
    Italic,
    LineBreak,
    Link,
    Message,
    Paragraph,
    Quote,
    Sharp,
    Spoiler,
    Strikethrough,
    Subscript,
    Superscript,
    Text,
    Underline,
    Video,
    is_void,
    resolve_tag,
)
from salieri.adapters.satori.parser import parse
from salieri.adapters.satori.serializer import serialize, to_plain_text
from salieri.adapters.satori.ws_client import SatoriWsClient

__all__ = [
    "At",
    "Audio",
    "Author",
    "Bold",
    "BridgeClient",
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
    "SatoriClient",
    "SatoriWsClient",
    "SessionManager",
    "Sharp",
    "Spoiler",
    "Strikethrough",
    "Subscript",
    "Superscript",
    "Text",
    "Underline",
    "Video",
    "build_domain_message",
    "is_void",
    "parse",
    "resolve_tag",
    "serialize",
    "to_plain_text",
]
