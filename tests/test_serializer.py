"""Tests for Satori element serializer."""

from __future__ import annotations

from salieri.adapters.satori.elements import (
    At,
    Bold,
    Image,
    Italic,
    LineBreak,
    Quote,
    Text,
)
from salieri.adapters.satori.serializer import (
    from_plain_text,
    serialize,
    to_plain_text,
)


class TestSerializeBasic:
    def test_text(self) -> None:
        result = serialize([Text(text="hello")])
        assert result == "hello"

    def test_text_escape(self) -> None:
        result = serialize([Text(text='a < b & "c"')])
        assert result == "a &lt; b &amp; &quot;c&quot;"

    def test_empty_list(self) -> None:
        assert serialize([]) == ""


class TestSerializeVoidElements:
    def test_at(self) -> None:
        el = At(id="123", name="Alice")
        result = serialize([el])
        assert 'id="123"' in result
        assert 'name="Alice"' in result
        assert result.startswith("<at")
        assert result.endswith("/>")

    def test_at_minimal(self) -> None:
        el = At(id="123")
        result = serialize([el])
        # name is None → should be omitted
        assert "name" not in result

    def test_img(self) -> None:
        el = Image(src="https://x.com/pic.png", width="800")
        result = serialize([el])
        assert 'src="https://x.com/pic.png"' in result
        assert 'width="800"' in result

    def test_br(self) -> None:
        result = serialize([LineBreak()])
        assert result == "<br/>"


class TestSerializeContainerElements:
    def test_bold_with_text(self) -> None:
        el = Bold(children=[Text(text="hello")])
        result = serialize([el])
        assert result == "<b>hello</b>"

    def test_nested(self) -> None:
        el = Bold(children=[Italic(children=[Text(text="nested")])])
        result = serialize([el])
        assert result == "<b><i>nested</i></b>"

    def test_empty_container(self) -> None:
        el = Bold(children=[])
        result = serialize([el])
        assert result == "<b></b>"

    def test_quote_with_at(self) -> None:
        el = Quote(children=[Text(text="hi "), At(id="1")])
        result = serialize([el])
        assert result.startswith("<quote>")
        assert "hi " in result
        assert 'id="1"' in result
        assert result.endswith("</quote>")


class TestPlainTextExtraction:
    def test_simple_text(self) -> None:
        result = to_plain_text([Text(text="hello")])
        assert result == "hello"

    def test_bold_text(self) -> None:
        el = Bold(children=[Text(text="important")])
        result = to_plain_text([el])
        assert result == "important"

    def test_nested_text(self) -> None:
        el = Quote(children=[Bold(children=[Text(text="deep")])])
        result = to_plain_text([el])
        assert result == "deep"

    def test_mixed(self) -> None:
        elements = [
            Text(text="hello "),
            Bold(children=[Text(text="world")]),
            Text(text="!"),
        ]
        result = to_plain_text(elements)
        assert result == "hello world!"

    def test_void_elements_yield_no_text(self) -> None:
        elements = [Text(text="a"), At(id="1"), Text(text="b")]
        result = to_plain_text(elements)
        assert result == "ab"


class TestRoundTrip:
    def test_plain_text_roundtrip(self) -> None:
        from salieri.adapters.satori.parser import parse

        original = "hello world"
        elements = parse(original)
        assert serialize(elements) == original

    def test_at_roundtrip(self) -> None:
        from salieri.adapters.satori.parser import parse

        original = '<at id="123" name="Alice"/>'
        elements = parse(original)
        regenerated = serialize(elements)
        # Attributes may be reordered
        assert '<at' in regenerated
        assert 'id="123"' in regenerated
        assert 'name="Alice"' in regenerated

    def test_complex_roundtrip(self) -> None:
        from salieri.adapters.satori.parser import parse

        original = '<at id="u1"/> hello <b>world</b> <img src="x.png"/>'
        elements = parse(original)
        regenerated = serialize(elements)
        # Verify structure preserved
        re_elements = parse(regenerated)
        assert len(re_elements) == 4
        assert isinstance(re_elements[0], At)
        assert isinstance(re_elements[2], Bold)
        images = [el for el in re_elements if isinstance(el, Image)]
        assert len(images) == 1

    def test_nested_roundtrip(self) -> None:
        from salieri.adapters.satori.parser import parse

        original = "<b><i>text</i></b>"
        elements = parse(original)
        regenerated = serialize(elements)
        assert regenerated == original


class TestFromPlainText:
    def test_basic(self) -> None:
        result = from_plain_text("hello")
        assert len(result) == 1
        assert isinstance(result[0], Text)
        assert result[0].text == "hello"

    def test_empty(self) -> None:
        assert from_plain_text("") == []
