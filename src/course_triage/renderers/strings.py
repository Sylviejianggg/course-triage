"""The fixed text of the rendered files, one set per output language (ADR 0023).

Everything the program itself writes into a map, notes, index or HTML page is here. What the
model wrote is not, nor what stays as given in every language: quotes, code, names of slides
and documents, § numbers, emoji, file names. The checks that compare rendered text (layer 1)
read it from here too, so the two cannot drift apart.

Templates are filled with ``str.format``; the names in braces are the only parameters.
"""

from dataclasses import dataclass

from course_triage.models import DEFAULT_LANGUAGE, GRADED_TITLE


@dataclass(frozen=True)
class Strings:
    html_lang: str
    html_fonts: str  # put before the default fonts of the page; may be empty
    lecture_heading: str  # {course} {week} {seq}
    titled_heading: str  # {name} {title}
    map_title: str  # {heading}
    notes_title: str  # {heading}
    map_note: str
    notes_note: str
    index_note: str
    basis_name: dict[str, str]
    basis_with_source: str  # {name} {source}: brackets as the language types them
    cite: str  # {x}: where a line came from, after it ("(§4)"), brackets as the language types them
    key_point_heading: dict[str, str]  # in the order they are rendered
    study_in_notes: str  # {href}
    map_header: str
    where_this_row: str
    where_recording: str  # {n}
    notes_link: str
    key_points: str  # a heading; links to it use its slug
    graded_title: str  # shown for a graded §, whatever is stored
    notes_logistics: str
    triage_link: str  # {href}
    no_logistics: str
    graded_note: str  # {title} {time} {n}
    slides_meta: str  # {pages}
    related_meta: str  # {names}
    review_key_points: str  # {href}
    # {sections}: the § that should have notes and have none (coverage_gaps), at the end
    uncovered: str
    uncovered_red: str  # {sections}: the red ones among them, after the list
    list_separator: str  # between § in a list, as the language writes it
    index_title: str  # {course}
    index_link: str
    index_header: str
    index_lecture: str  # {week} {seq}
    index_lecture_number: str  # {week} {seq} {n}: which lecture of the course, from the timetable
    graded_mark: str  # after a knowledge point taught in a graded § (ADR 0030 decision 4)
    # The notes in the order taught (ADR 0030 decisions 11-12)
    notes_logistics_block: str  # the heading of logistics lines where they were said
    logistics_at: str  # {time} {sections} {link}: a line of §0 saying where
    topic_continued: str  # {n}: after a topic's heading where the lecture comes back to it
    continued_from: str  # {link}
    continued_in: str  # {link}; after continued_from, its first letter is not raised
    unverified_heading: str
    unverified_text: str
    unverified_logistics: str  # {n} {problem}
    cheatsheet_title: str  # {course} {first} {last}
    cheatsheet_title_week: str  # {course} {week}: a sheet of one week
    cheatsheet_note: str  # the fixed line at the top of a cheat sheet (ADR 0022)


EN = Strings(
    html_lang="en",
    html_fonts="",
    lecture_heading="{course} · Week {week}, lecture {seq}",
    titled_heading="{name}: {title}",
    map_title="{heading}: map",
    notes_title="{heading}: notes",
    map_note="""\
> [!NOTE]
> **This map is a prediction**, made from the lecture and the course materials. It helps you \
decide what to study first; it does not replace studying the course, and exams can change.
> 🔴 **Key**: likely to be examined, study first (when unsure, the map says red) · \
🟡 **Know**: know the idea, go deeper if there is time · ⚪ **Low priority**: may still be \
examined, study last. ⚪ never means "skip".
> ⚠️ marks a reference the program could not verify; see the end of the page.
> **Your marks are kept.** To correct a level, change it in the Level column: another symbol, \
or just the word red, yellow or white. Once a § was examined, add 📝 or the word exam, then the \
assessment's name (`red exam Quiz 1`). The next run reads them, writes the symbols back and adds \
✏️ to the rows you corrected.""",
    notes_note="""\
> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the \
slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides""",
    index_note="""\
> [!NOTE]
> Every knowledge point of the lectures that have notes, by topic A to Z, and within a topic \
in the order taught. Search with your editor's search; each name links to its notes. The level \
comes from the lecture map.""",
    basis_name={
        "lecturer_quote": "Lecturer",
        "assessment_info": "Assessment info",
        "past_exam": "Past exam",
        "practice_lab": "Practice/lab",
        "ed_staff": "Ed (staff)",
        "inferred": "Inferred",
    },
    basis_with_source="{name} ({source})",
    cite=" ({x})",
    key_point_heading={
        "formula": "Formulas and rules",
        "mistake": "⚠️ Common mistakes",
        "forget": "🫥 Easy to forget",
    },
    study_in_notes="Study it in the [lecture notes]({href}).",
    map_header="| § | Time | Topic | Level | Basis | Summary | Where to study |",
    where_this_row="This row",
    where_recording="Recording §{n}",
    notes_link="notes",
    key_points="📌 Key points",
    graded_title=GRADED_TITLE,
    notes_logistics="0. Course logistics & assessment",
    triage_link="Triage it with the [lecture map]({href}).",
    no_logistics="Nothing about the course itself was said in this lecture.",
    graded_note="- {title} at {time} (§{n}): not summarised; watch the recording.",
    slides_meta="slides {pages}",
    related_meta="related: {names}",
    review_key_points="Before an exam, review the [📌 key points]({href}).",
    uncovered="No notes for these sections: {sections}. Watch the recording for them.",
    uncovered_red=" (🔴 {sections})",
    list_separator=", ",
    index_title="{course} · Knowledge index",
    index_link="Knowledge index",
    index_header="| Topic | Knowledge point | Lecture | § | Level | Slides | Related |",
    index_lecture="W{week}L{seq}",
    index_lecture_number="W{week}L{seq} (Lecture {n})",
    graded_mark=" (Graded)",
    notes_logistics_block="Course logistics",
    logistics_at="- {time} · {sections}: {link}",
    topic_continued=" (continued from {n})",
    continued_from="Continued from {link}",
    continued_in="continued in {link}",
    unverified_heading="Unverified references",
    unverified_text="The program could not check these; read them with care.",
    unverified_logistics="§{n} logistics: {problem}",
    cheatsheet_title="{course} · Cheat sheet, weeks {first}-{last}",
    cheatsheet_title_week="{course} · Cheat sheet, week {week}",
    cheatsheet_note="A prediction made from the lecture maps. Only for exams that allow a "
    "cheat sheet.",
)

# Simplified Chinese. Brackets are full-width, as a Chinese input method types them; the layer-1
# checks read citations in either kind of bracket.
ZH = Strings(
    html_lang="zh-Hans",
    html_fonts='"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC"',
    lecture_heading="{course} · 第 {week} 周第 {seq} 讲",
    titled_heading="{name}：{title}",
    map_title="{heading} · 讲次地图",
    notes_title="{heading} · 课堂笔记",
    map_note="""\
> [!NOTE]
> **这张地图是预测**，根据这节课和课程材料生成，帮你决定先学什么；\
它不能代替系统学习，考试也可能有变化。
> 🔴 **重点**：很可能考，先学（拿不准时地图标 🔴）· 🟡 **了解**：知道是什么，有时间再深入 · \
⚪ **低优先**：仍然可能考，最后学。⚪ 从来不是"可以跳过"。
> ⚠️ 表示程序没能核对的引用，见页面末尾。
> **你的标记会保留。** 觉得级别不对，就改级别列：换成别的符号，\
或者直接写 红、黄、白（也可以写 重点、了解、低优先）。\
某一节考到了，就加 📝 或者写"考"，后面跟考试名，用空格隔开（`红 考 Quiz 1`）。\
下次运行时程序会读出来、换回符号，纠正过的行自动加上 ✏️。""",
    notes_note="""\
> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有""",
    index_note="""\
> [!NOTE]
> 已有笔记的讲次里的全部知识点，按主题 A–Z 排列，同一主题内按讲课顺序。用编辑器的搜索查找；\
点名字跳到笔记。级别来自讲次地图。""",
    basis_name={
        "lecturer_quote": "讲师原话",
        "assessment_info": "考核说明",
        "past_exam": "往年考题",
        "practice_lab": "练习/实验",
        "ed_staff": "Ed（教师）",
        "inferred": "推断",
    },
    basis_with_source="{name}（{source}）",
    cite="（{x}）",
    key_point_heading={
        "formula": "公式和规则",
        "mistake": "⚠️ 易错",
        "forget": "🫥 易忘",
    },
    study_in_notes="详细内容见[课堂笔记]({href})。",
    map_header="| § | 时间 | 主题 | 级别 | 依据 | 摘要 | 去哪学 |",
    where_this_row="本行",
    where_recording="录播 §{n}",
    notes_link="笔记",
    key_points="📌 本节要点",
    graded_title="计分作业讲解",
    notes_logistics="0. 课程安排和考核",
    triage_link="先看[讲次地图]({href})，决定先学什么。",
    no_logistics="这节课没有讲课程安排。",
    graded_note="- {title}，{time}（§{n}）：不做摘要，请看录播。",
    slides_meta="讲义 {pages}",
    related_meta="相关：{names}",
    review_key_points="考前复习[📌 本节要点]({href})。",
    uncovered="这几节没有笔记：{sections}。请看录播。",
    uncovered_red="（🔴 {sections}）",
    list_separator="、",
    index_title="{course} · 知识点索引",
    index_link="知识点索引",
    index_header="| 主题 | 知识点 | 讲次 | § | 级别 | 讲义 | 相关 |",
    index_lecture="W{week}L{seq}",
    index_lecture_number="W{week}L{seq}（Lecture {n}）",
    graded_mark="（计分）",
    notes_logistics_block="课程安排",
    logistics_at="- {time} · {sections}：{link}",
    topic_continued="（接 {n}）",
    continued_from="接 {link}",
    continued_in="后面接着讲：{link}",
    unverified_heading="未核对的引用",
    unverified_text="程序没能核对下面这些（原因保持英文），阅读时请留意。",
    unverified_logistics="§{n} 课程安排：{problem}",
    cheatsheet_title="{course} · Cheat sheet，第 {first}-{last} 周",
    cheatsheet_title_week="{course} · Cheat sheet，第 {week} 周",
    cheatsheet_note="根据讲次地图做的预测，只用于允许带 cheat sheet 的考试。",
)

STRINGS: dict[str, Strings] = {"en": EN, "zh": ZH}


def strings_for(language: str = DEFAULT_LANGUAGE) -> Strings:
    return STRINGS[language]
