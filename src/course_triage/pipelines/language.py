"""What the prompts say about the output language (ADR 0023).

The instructions stay in English for every language: they were tuned and checked in English,
and one set of rules cannot drift apart. Only the lines about the language of the output change.
For English those lines are kept exactly as they were, so the recorded requests still match.
"""

# For Chinese students taking a course taught in English: their slides and exams use the English
# terms, so the terms stay and the Chinese explains them.
CHINESE = """\
Write in Simplified Chinese, for a Chinese student who takes this course in English. Keep \
technical terms in English, as the slides and the exams use them; the first time a term appears \
in one item you write, follow it with its Chinese in full-width brackets, for example \
"binary search tree（二叉搜索树）". Keep code, identifiers, formulas, names of slides and \
documents, and quoted words exactly as given; the evidence quote is copied from the transcript, \
so it stays in English. Use Chinese punctuation in Chinese sentences."""

# Titles start in English: the index sorts topics A to Z, and a student can search either way.
CHINESE_TITLES = """\
Every title starts with the English term a student would search for, then gives the Chinese in \
full-width brackets, for example "Binary search trees（二叉搜索树）"."""
