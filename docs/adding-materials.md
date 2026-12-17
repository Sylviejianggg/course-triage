# Adding slides and course documents

Course Triage never downloads course materials. You download them from wherever your course
posts them and put them in a folder; it reads them from there. This works the same for every
course, whatever site it uses.

## What they are used for

| Material | Used for |
|---|---|
| Slides | "Where to study" points at slide pages (`w4l2 p.12`); the notes cite them too |
| Course outline | Evidence that a topic is assessed ("Assessment info" in the Basis column) |
| Past exams | Evidence that a topic has been examined before ("Past exam") |
| Practice and lab tasks | Evidence that a topic is practised ("Practice/lab") |

**Add as much as you can.** Without documents, most levels can only be "Inferred"; every
outline, past exam and practice or lab task gives the map evidence it can cite and you can
check. Two costs: every document is sent with every map of its course, so each one makes
every lecture a little more expensive; and graded work must stay out (see below).

## 1. Find them

Every course posts its materials somewhere different. At UNSW, look in:

- the course's **Moodle** page: most courses post slides, the outline and practice tasks there;
- **WebCMS3**, for many CSE courses (COMP…): lecture slides, tutorials and labs are on the
  course's WebCMS3 page instead of Moodle;
- a course website, Microsoft Teams, or a link in the lecturer's announcements, for some courses.

The **course outline** is usually linked from the course's Moodle page. **Past exams**, if the
course releases them, are usually on Moodle or WebCMS3.

Download only what you can access as an enrolled student.

## 2. Make sure it can be read

Course Triage reads **PDF**, **Markdown** (`.md`) and **Jupyter notebooks** (`.ipynb`).

| You have | Do this |
|---|---|
| A PDF | Nothing |
| PowerPoint or Keynote (`.pptx`, `.key`) | Export it as PDF (File → Export / Save as PDF) |
| A Word document (`.docx`) | Save it as PDF |
| A web page (an outline on a website) | Print it to PDF from the browser |
| A notebook used instead of slides | Use the `.ipynb` as it is; each cell is one page |
| A scanned PDF (pages are images) | It cannot be read; look for a text version |

A PDF is readable if you can select its text in Preview.

## 3. Put them in the inbox

The inbox has one folder per course, named with the course's `code` from your
`config.local.toml`. It is `data/inbox/` unless you set `inbox_dir` (the transcript exporter
saves to `~/Downloads/course-triage/`, so if you use it, set `inbox_dir` to that). Slides and
documents go in the course's folder, beside the transcripts, in `slides/` and `docs/`:

```text
inbox/
└── DEMO1000/
    ├── w4l1.json                         transcripts (from the exporter)
    ├── w4l2.json
    ├── slides/
    │   ├── w4-relations.pdf              every lecture of week 4
    │   └── w4l2-plpgsql.pdf              only lecture 2 of week 4
    └── docs/
        ├── outline/course-outline.pdf
        ├── past_exams/2024-T1-final.pdf
        └── practice/lab04.pdf
```

### Naming slides

A slide file's name starts with the week, and optionally the lecture, it belongs to. After that
comes `-`, `_`, a space or a dot, and the rest of the name is up to you (`w4-relations.pdf`, not
`w4relations.pdf`).

| Name starts with | Used by |
|---|---|
| `w4` (`w4-relations.pdf`) | every lecture of week 4 |
| `w4l2` (`w4l2-plpgsql.pdf`) | only lecture 2 of week 4, the one whose transcript is `w4l2` |

Weeks and lecture numbers are the same as in the transcript names: `w4l2` is the second lecture
of teaching week 4. For a deck shared by two lectures of a week, use the week name; for a lecture
with two decks, give both the lecture name (`w4l2-part1.pdf`, `w4l2-part2.pdf`). The map picks
the pages it needs.

### Course documents

Documents are not tied to a lecture: every map in the course uses all of them. File names are up
to you; the folder says what the document is.

| Folder | Put here |
|---|---|
| `docs/outline/` | The course outline, and other assessment information |
| `docs/past_exams/` | Previous exams and sample exams |
| `docs/practice/` | Ungraded practice: tutorial problems, practice sets, lab exercises |

**Never add graded work**: the specification of an assignment, project or quiz that counts
towards your mark. Course Triage writes up only what the lecturer said about graded work, and
never answers for it; a graded task in `practice/` would hand the model the task itself.

## 4. Check the import

```bash
uv run course-triage run --no-llm
```

This imports what is new and renders, without calling the API. For each course it prints how
many materials are new, and every file it skipped with the reason, such as a slide name that
does not start with a week, a `.pptx`, or a PDF with no text. Fix the file and run it again.

## Good to know

- **Add slides before the lecture is mapped.** A lecture is mapped once, the first time its
  transcript has been sectioned; slides added afterwards are not used for that map. Slides are
  often posted before the lecture, so adding them as soon as they appear is easiest.
- **Files stay where they are.** Nothing is moved or copied. A file replaced with a new version
  under the same name is imported again; an unchanged file is not.
- **Don't keep two copies of the same file** under different names: only the newest name counts.
- **What leaves your Mac.** The text of the slides and documents is sent to the LLM provider you
  configured (the Claude API unless you chose another, see
  [where your data goes](../README.md#where-your-data-goes)) as part of the requests that make the
  maps and notes, and nowhere else. The files themselves never leave the inbox.
