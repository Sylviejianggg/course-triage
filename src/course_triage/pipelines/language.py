"""What the prompts say about the output language (ADR 0023).

The instructions stay in English for every language: they were tuned and checked in English,
and one set of rules cannot drift apart. Only the lines about the language of the output change.
For English those lines are kept exactly as they were, so the recorded requests still match.
"""

# For Chinese students taking a course taught in English: they read Chinese first, and the
# English term in brackets matches what their slides and exams say.
CHINESE = """\
Write in Simplified Chinese, for a Chinese student who takes this course in English. Write \
technical terms in Chinese; the first time a term appears in one item you write, follow it with \
the English term the slides and the exams use, in full-width brackets, for example \
"二叉搜索树（binary search tree）". A term with no usual Chinese name, such as a library or a \
function, stays in English. Keep code, identifiers, formulas, names of slides and documents, and \
quoted words exactly as given; the evidence quote is copied from the transcript, so it stays in \
English. Use Chinese punctuation in Chinese sentences."""

# Titles start in Chinese with the English term in brackets: the index sorts topics by that term,
# A to Z (renderers.obsidian.topic_sort_key), and a student can search either way.
CHINESE_TITLES = """\
Every title starts in Chinese, then gives the English term a student would search for in \
full-width brackets, for example "二叉搜索树（Binary search trees）"."""
