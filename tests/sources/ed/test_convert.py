import pytest

from course_triage.sources.ed.convert import ed_to_markdown


@pytest.mark.parametrize(
    ("xml", "expected"),
    [
        ("", ""),
        (None, ""),
        ("plain text  ", "plain text"),
        ("<document><paragraph>a</paragraph><paragraph>b</paragraph></document>", "a\n\nb"),
        ('<heading level="2">Title</heading>', "## Title"),
        ("<bold>x</bold> and <italic>y</italic>", "**x** and *y*"),
        ("use <code>len(xs)</code>", "use `len(xs)`"),
        ('<pre language="python">x = 1 &lt; 2</pre>', "```python\nx = 1 < 2\n```"),
        ('<link href="https://e.test">docs</link>', "[docs](https://e.test)"),
        ("<list><list-item>a</list-item><list-item>b</list-item></list>", "- a\n- b"),
        (
            "<list><list-item><paragraph>a</paragraph></list-item>"
            "<list-item><paragraph>b</paragraph></list-item></list>",
            "- a\n\n- b",
        ),
        ("<unknown-tag>kept</unknown-tag>", "kept"),
        ("a &amp; b", "a & b"),
    ],
)
def test_ed_to_markdown(xml: str | None, expected: str) -> None:
    assert ed_to_markdown(xml) == expected


def test_code_inside_pre_is_not_turned_into_backticks() -> None:
    out = ed_to_markdown("<pre><code>print(1)</code></pre>")
    assert out == "```\nprint(1)\n```"
