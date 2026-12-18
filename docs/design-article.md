# Making an LLM pipeline you can check

Course Triage reads a lecture's transcript and slides and writes a map: for each part of the
lecture, how likely it is to be assessed, why, and where to study it. Claude does the reading.

The hard part was not getting Claude to produce a map. It was that a wrong map looks exactly like
a right one. Both are tidy tables with confident sentences. A student who trusts a wrong ⚪ finds
out in the exam.

So the question for most of this project was: how do I find out when the model is wrong, without
reading every transcript myself? This is what I built to answer that, and what went wrong along
the way. Every decision has a longer record in [`docs/adr/`](adr/), in Chinese.

## Make the model show its work, in a form a program can check

Every row of a map carries evidence: a line number in the transcript and a short exact quote from
that line. Page references are checked too. The basis of each level comes from a fixed set: the
lecturer said so, the outline, a past exam, a practice task, a staff post, or inferred.

```python
class Evidence(BaseModel):
    line: int
    quote: str
```

The program then looks at line N and checks that the quote is there, allowing for small
differences: at least 90% of the quote's characters must appear on that line, in order. I first
planned a fuzzy search within two minutes of a timestamp. Checking one numbered line is stricter
and much simpler.

Asking a second model to judge the first would have been the obvious alternative. A string
comparison is cheaper, gives the same answer every time, and can be explained in one sentence.

It also separates two kinds of failure, which the pipeline treats differently:

- **A broken structure raises.** A section that does not exist or a range that runs backwards
  means the response cannot be trusted, so it is rejected.
- **An unverifiable reference is shown.** The row stays, with ⚠️ on it. One bad quote should not
  cost the student the whole map, but they should see it.

Evidence proves less than it seems to, and I come back to that below. A real quote shows the model
did not invent the source. It does not show the prediction is right.

## Let the program write whatever it can

Anything the program can derive, the model is not asked for.

For each section the model gives only its first line, kind and title; the ends and times are
computed from the transcript, so sections cannot overlap or leave gaps. A knowledge point's level in the notes is
not written by the model at all: it is the highest level on the map among the sections the point
covers. "The notes agree with the map" is therefore true by construction, and if a reader corrects
the map, the notes follow.

Every field the model does not write is a field that cannot be wrong in a way I have to detect.

## Where the red line is

The project has one rule that cannot be bent: it never does graded work for the student. At first
I drew the line wider. When a lecturer walked through a graded assignment, nothing about it could
reach the map or the notes: the section's lines were never sent, a test confirmed the request held
none of them, and database triggers accepted only a fixed row the program wrote.

That kept answers out, but it also threw away what the lecturer chose to say to the whole class:
the deadline, the requirements, the warning to read the part about duplicate trips. A student who
missed the lecture lost exactly what everyone was meant to hear. So the line moved to where it
belongs: write up what the lecturer said, and nothing they did not give.

That line is harder to hold, because a program cannot tell a paraphrase from a hint. The prompt
says to stop where the lecturer says they will not tell. The program does what it can: a graded
section is always red with the assessment as its basis, set by the program and backed by a
trigger; its row and notes carry a fixed "Graded" mark; every quote must be on that section's
lines. On the fake course, the answer key lists what the lecturer withheld, such as the pandas call
that does the task, and the demo fails if any of it appears.

Comparing models showed where this was still weak. On the fake course, running every step on
Haiku cost about a tenth as much, and Haiku labelled the assignment walkthrough as logistics. Its
content reached the map and the notes unmarked. Everything after that point worked as designed,
because the whole line rested on one model decision at the start.

Two things changed. Segmentation, the cheapest step, stays on the stronger model. And a check that
uses no LLM now looks for sections not marked graded whose captions say things like "assignment
one" or "due in", and flags them for a person. It never acts on its own, because ordinary logistics
say those words too.

## Checks can be wrong too

The first run on a real lecture with no course documents gave nine ⚠️. I expected nine bad
references. All nine were the same thing: the model had named the slides as the source of an
exercise, an exam question or assessment details, and my rule only allowed course documents. The
slides really did contain them. The model was right and the rule was wrong.

This matters more than it sounds. If most warnings are false, people stop reading them, and then
the true ones are lost too. I widened the rule, replayed the recorded response at no cost, and all
nine went away with no level or key point changing.

The keyword check above had its own false alarm. It flagged a lecture for saying "specification",
which in that course was the subject, not an assignment. That word came out.

Checks also need testing, so every new guard gets a reverse check: remove it and confirm a test
fails. It keeps finding problems. A test for matching inbox folders to course codes passed with the
guard removed, because on macOS `demo1000` and `DEMO1000` are the same folder and the test had
proved nothing. A green test only counts once it has been seen to go red.

## A prompt is a request; a check is a fact

Comparing notes with an earlier prototype showed that a programming lecture had lost much of its
code. The numbers were strange: the notes cited all 61 code cells of the lecturer's notebook, yet
only 30 of those cells had any code in the notes. The model had read the code and described it in
words instead.

The prompt alone could not fix this. 25 of the 109 lines in the existing code blocks were not on
the cited pages, and 23 of those had comments, mostly added or changed by the model. Telling it to
copy exactly was worth doing, but I wanted to know whether it did.

So the prompt changed and a check was added: every line in a code block must appear on the pages
that point cites. PDF is left out, since its extracted text does not keep code exact. On the same
lecture, with the same input and only the prompt changed:

| | Before | After |
|---|--:|--:|
| Code blocks | 20 | 46 |
| Lines not on the cited pages | 25 | 0 |
| Points citing code with no block | 3 | 0 |
| Cost | $0.249 | $0.247 |

I considered having the model name cells and the program paste them in, which would guarantee
exact code. But that can only copy a whole cell, and it means parsing placeholders the model
writes, which is the kind of format I had already decided not to parse.

## Full marks on a fake course prove less than they seem to

The repository cannot contain real course material, so it has DEMO1000: a fake course with a known
answer for every section. It runs offline from recorded responses. Each recording is keyed by a
hash of the request, so changing a prompt fails CI until it is re-recorded and the changed output
is reviewed as a diff.

DEMO1000 scores full marks. It scored full marks while real notes were missing half their code.
It was easy on purpose: it tests the pipeline, not the predictions. Real problems have kept coming
from real data, so evaluation has three layers:

1. **Deterministic checks**, with no answer key and no LLM: quotes and pages resolve, sections
   cover every caption, a graded section is red and marked as graded in the rendered files.
2. **Hit rate on real exams**, local only: of what was examined, how much the map missed, and how
   much was missed badly (marked ⚪). Lecture time pushed back is reported beside it, because
   marking everything 🔴 would otherwise score perfectly. Missing something costs far more than
   over-marking, so I do not use accuracy.
3. **The fake course**, end to end, in CI.

Answer keys need checking too. When the first live results disagreed with mine, I checked the
materials before blaming the model, and over two rounds five of the disagreements were errors in
my key.

Privacy worked the same way. Author names on discussion posts were stripped before storage and
every test passed. Then an audit on real data, which printed only counts, found a lecturer's name
left in a post: "Please refer to \<name\>'s course notes". That person had never posted in the
thread, so the scrubber did not know the name. Fake data would not have contained this case. The
fix uses a course-wide directory of names; the repeat audit found 0 hits across 41 names.

## Decide what counts before you run

Model choice is where motivated reasoning is easiest, because the cheaper option is always
tempting. So I write the criteria down first. Sonnet at medium effort, on one real lecture, against
five criteria set before the run:

| | High (default) | Medium |
|---|--:|--:|
| Cost | $0.49 | $0.35 |
| 🔴 sections | 18 | 14 |
| Evidence verified | 55/55 | 47/50 |

It saved 29%, and passed two of the five. Four 🔴 sections, 11.6 minutes of lecture, dropped a
level, and none moved the other way. Haiku failed in the same direction, with 43% of the lecture
marked 🔴 against Sonnet's 58%. Because a miss is the expensive error, a bias towards fewer 🔴 is
the worst kind, however good the savings look. Both were rejected.

The rule is awkward when it goes against you. In the code experiment above I had also required
that coverage and evidence not fall. Each fell by one: 23 to 22 sections with their own knowledge
point, and 48/48 to 46/47 verified quotes. The section was one minute long and its content went
into the logistics; the quote matched at 0.89 against a threshold of 0.90. I judged that to be
noise and adopted the change, and the decision record says so. But the criterion was missed, one
run does not prove noise, and writing that down matters more than the change itself.

## What I still do not know

The checks show the sources are real and the output is well formed. They do not show that the
predictions are good.

- **There is no published score against a real exam.** The hit-rate tooling exists, and the
  fake course runs through it. I compared one course's exam privately, to find bugs, but one
  course is too few to report a number.
- **Course documents may make the model too cautious.** On one real lecture, adding the outline
  took 🔴 from 85% of the lecture to 59%. That could be the model getting more precise, or sections
  that matter losing their level because the outline does not mention them. The prototype cannot
  settle this, because it had no outline either. Exam results will.
- **Runs vary.** Running the same input again changes some levels, on the fake course and more
  so on real lectures, and most of the experiments here were run once. I can trust large
  changes, not small ones.
- **One promise is not built yet.** The design says material marked as not to be copied gets page
  numbers only. Nothing enforces that yet; the docs now say so.

## What I would keep

Ask the model for claims a program can test, and have the program write everything else. Treat a
prompt as a request and measure what comes back. Test the checks, including whether their warnings
are true. Do not let a fake course tell you the system works. And set the bar before you see the
result, then record it when you step over it.
