"""Ed's document XML → markdown. Good enough for reading and for LLM input, not lossless."""

import html
import re

_HEADING = {n: re.compile(rf"<heading[^>]*level=\"{n}\"[^>]*>") for n in range(1, 7)}


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


def _pre(match: re.Match[str]) -> str:
    lang = re.search(r'language="([^"]*)"', match.group(1) or "")
    body = html.unescape(_strip_tags(match.group(2))).strip()
    return f"\n```{lang.group(1) if lang else ''}\n{body}\n```\n\n"


def _pre_snippet(match: re.Match[str]) -> str:
    return f"\n```\n{html.unescape(_strip_tags(match.group(1))).strip()}\n```\n"


def _inline_code(match: re.Match[str]) -> str:
    return f"`{html.unescape(match.group(1))}`"


def ed_to_markdown(doc: str | None) -> str:
    if not doc:
        return ""
    if "<" not in doc:  # some endpoints return plain text
        return html.unescape(doc).strip()

    s = re.sub(r"</?document[^>]*>", "", doc)
    s = re.sub(r"<paragraph[^>]*>", "", s).replace("</paragraph>", "\n\n")
    s = re.sub(r"<break[^>]*/?>", "\n", s)

    for level, pattern in _HEADING.items():
        s = pattern.sub("\n" + "#" * level + " ", s)
    s = re.sub(r"<heading[^>]*>", "\n### ", s).replace("</heading>", "\n\n")

    s = re.sub(r"</?bold>", "**", s)
    s = re.sub(r"</?italic>", "*", s)
    s = re.sub(r"</?underline>", "", s)
    s = re.sub(r"</?strike>", "~~", s)

    # Code blocks before inline code, so <code> inside <pre> is not turned into backticks.
    s = re.sub(r"<pre([^>]*)>(.*?)</pre>", _pre, s, flags=re.S)
    s = re.sub(r"<snippet[^>]*>(.*?)</snippet>", _pre_snippet, s, flags=re.S)
    s = re.sub(r"<code[^>]*>(.*?)</code>", _inline_code, s, flags=re.S)

    # <list-item> before <list>: the <list> pattern must not swallow <list-item> tags.
    s = re.sub(r"<list-item[^>]*>", "- ", s).replace("</list-item>", "\n")
    s = re.sub(r"<list(?:\s[^>]*)?>", "\n", s).replace("</list>", "\n")

    s = re.sub(r'<link[^>]*href="([^"]*)"[^>]*>(.*?)</link>', r"[\2](\1)", s, flags=re.S)
    s = re.sub(r'<image[^>]*src="([^"]*)"[^>]*/?>', r"\n![image](\1)\n", s)
    s = re.sub(r'<file[^>]*url="([^"]*)"[^>]*>(.*?)</file>', r"[\2](\1)", s, flags=re.S)
    s = re.sub(r"</?(callout|figure|caption|par)[^>]*>", "\n", s)

    s = re.sub(r"<[^>]+>", "", s)  # anything left: drop the tag, keep the text
    s = html.unescape(s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()
