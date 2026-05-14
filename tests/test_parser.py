"""Tests for Satori element parser."""

from __future__ import annotations

from salieri.adapters.satori.elements import (
    At,
    Bold,
    Code,
    Image,
    Italic,
    LineBreak,
    Link,
    Paragraph,
    Quote,
    Spoiler,
    Text,
    Underline,
)
from salieri.adapters.satori.parser import parse


class TestParseBasic:
    def test_empty_string(self) -> None:
        assert parse("") == []

    def test_plain_text(self) -> None:
        result = parse("hello world")
        assert len(result) == 1
        assert isinstance(result[0], Text)
        assert result[0].text == "hello world"

    def test_entity_decoding(self) -> None:
        result = parse("a &amp; b &lt; c &gt; d &quot; e")
        assert len(result) == 1
        assert isinstance(result[0], Text)
        assert result[0].text == 'a & b < c > d " e'


class TestParseVoidElements:
    def test_at_element(self) -> None:
        result = parse('<at id="123" name="Alice"/>')
        assert len(result) == 1
        assert isinstance(result[0], At)
        assert result[0].id == "123"
        assert result[0].name == "Alice"

    def test_at_with_type(self) -> None:
        result = parse('<at type="all"/>')
        assert len(result) == 1
        assert isinstance(result[0], At)
        assert result[0].type == "all"
        assert result[0].id is None

    def test_img_element(self) -> None:
        result = parse('<img src="https://example.com/pic.png" width="800"/>')
        assert len(result) == 1
        assert isinstance(result[0], Image)
        assert result[0].src == "https://example.com/pic.png"
        assert result[0].width == "800"

    def test_br_element(self) -> None:
        result = parse("<br/>")
        assert len(result) == 1
        assert isinstance(result[0], LineBreak)

    def test_mixed_text_and_void(self) -> None:
        result = parse('hello <at id="1"/> world <br/>')
        assert len(result) == 4
        assert isinstance(result[0], Text)
        assert result[0].text == "hello "
        assert isinstance(result[1], At)
        assert isinstance(result[2], Text)
        assert result[2].text == " world "
        assert isinstance(result[3], LineBreak)


class TestParseContainerElements:
    def test_bold(self) -> None:
        result = parse("<b>important</b>")
        assert len(result) == 1
        assert isinstance(result[0], Bold)
        assert len(result[0].children) == 1
        assert isinstance(result[0].children[0], Text)
        assert result[0].children[0].text == "important"

    def test_nested(self) -> None:
        result = parse("<b><i>text</i></b>")
        assert len(result) == 1
        assert isinstance(result[0], Bold)
        assert len(result[0].children) == 1
        assert isinstance(result[0].children[0], Italic)

    def test_quote_with_at(self) -> None:
        result = parse('<quote>hello <at id="1"/></quote>')
        assert len(result) == 1
        assert isinstance(result[0], Quote)
        assert len(result[0].children) == 2
        assert isinstance(result[0].children[0], Text)
        assert result[0].children[0].text == "hello "
        assert isinstance(result[0].children[1], At)

    def test_paragraph(self) -> None:
        result = parse("<p>some text</p>")
        assert len(result) == 1
        assert isinstance(result[0], Paragraph)
        child = result[0].children[0]
        assert isinstance(child, Text)
        assert child.text == "some text"


class TestParseAliases:
    def test_strong_alias(self) -> None:
        result = parse("<strong>bold</strong>")
        assert isinstance(result[0], Bold)

    def test_em_alias(self) -> None:
        result = parse("<em>italic</em>")
        from salieri.adapters.satori.elements import Italic

        assert isinstance(result[0], Italic)

    def test_ins_alias(self) -> None:
        result = parse("<ins>underline</ins>")
        assert isinstance(result[0], Underline)

    def test_del_alias(self) -> None:
        result = parse("<del>strike</del>")
        from salieri.adapters.satori.elements import Strikethrough

        assert isinstance(result[0], Strikethrough)


class TestParseEdgeCases:
    def test_unknown_tag_treated_as_text(self) -> None:
        result = parse("<unknown attr='val'>content</unknown>")
        # Unknown tags become text
        texts = [el for el in result if isinstance(el, Text)]
        assert len(texts) > 0

    def test_comment_ignored(self) -> None:
        result = parse("hello <!-- comment --> world")
        assert len(result) == 2
        assert isinstance(result[0], Text)
        assert result[0].text == "hello "
        assert isinstance(result[1], Text)
        assert result[1].text == " world"

    def test_whitespace_stripping(self) -> None:
        result = parse("  hello   world  ")
        assert len(result) == 1
        assert isinstance(result[0], Text)
        assert result[0].text == "  hello   world  "

    def test_complex_satori_message(self) -> None:
        msg = '<at id="user123"/> hello <img src="url"/> <b>bold text</b>'
        result = parse(msg)
        assert len(result) == 4
        assert isinstance(result[0], At)
        assert isinstance(result[1], Text)
        assert isinstance(result[2], Image)
        assert isinstance(result[3], Bold)


class TestParseHtmlEntitiesInAttributes:
    def test_encoded_attribute_value(self) -> None:
        result = parse('<img src="https://x.com?a=1&amp;b=2"/>')
        assert isinstance(result[0], Image)
        assert result[0].src == "https://x.com?a=1&b=2"


class TestParseCodeAndSpoiler:
    def test_code(self) -> None:
        result = parse("<code>print(1)</code>")
        assert isinstance(result[0], Code)
        child = result[0].children[0]
        assert isinstance(child, Text)
        assert child.text == "print(1)"

    def test_spoiler(self) -> None:
        result = parse("<spl>secret</spl>")
        assert isinstance(result[0], Spoiler)
        child = result[0].children[0]
        assert isinstance(child, Text)
        assert child.text == "secret"


class TestParseLink:
    def test_link(self) -> None:
        result = parse('<a href="https://example.com">click</a>')
        assert isinstance(result[0], Link)
        assert result[0].href == "https://example.com"
        child = result[0].children[0]
        assert isinstance(child, Text)
        assert child.text == "click"
