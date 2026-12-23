import pytest

from manuskript.importer.markdownImporter import markdownImporter
from manuskript.models import outlineItem


@pytest.mark.parametrize("opening, closing", [
    ("```python", "```"),
    ("   ~~~text", "  ~~~~"),
    ("````", "````"),
])
def test_import_preserves_headings_inside_code(opening, closing):
    code = opening + "\n# comment\nTitle\n=====\n" + closing
    source = "# Chapter\n\n" + code + "\n\n# Next\nMore"
    items = markdownImporter().startImport(None, outlineItem(), None, fromString=source)

    assert [item.title() for item in items] == ["Chapter", "Next"]
    assert items[0].text().strip("\n") == code


def test_shorter_fence_does_not_end_unclosed_block():
    code = "````\n```\n# still code\n~~~\n# also code"
    source = "# Chapter\n" + code
    items = markdownImporter().startImport(None, outlineItem(), None, fromString=source)

    assert [item.title() for item in items] == ["Chapter"]
    assert items[0].text().strip("\n") == code
