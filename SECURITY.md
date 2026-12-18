# Security policy

## Reporting a vulnerability

Please report it privately: on GitHub, open the repository's **Security** tab and choose
**Report a vulnerability**. Do not open a public issue, because a public report shows everyone
how to use the problem before it is fixed.

Say what you found, how to reproduce it, and what it lets someone do. You will get a reply
within 14 days. Once a fix is out, the release notes in [`CHANGELOG.md`](CHANGELOG.md) say what
was fixed, and credit you if you want.

Only the latest version on `main` gets fixes.

## What counts

Course Triage reads API keys, course materials and discussion posts on your own machine. Reports
are most useful when they show one of these:

- An API key or token ends up somewhere other than `.env` and the request that needs it: a
  log, the database, the output files, an error message.
- Transcripts, slides or posts are sent anywhere other than the model provider's API.
- A request to Ed or another source is not read-only, or reaches a site or path its source does
  not declare.
- A file is read or written outside the inbox, the data folder or `output_dir`, for example
  through a crafted file name in `~/Downloads` or in a course's materials.
- A name or other personal detail from Ed is stored without being anonymised.
- The Chrome extension in [`extension/`](extension/) reads more than the open lecture's
  transcript, or saves it anywhere other than `Downloads/course-triage/`.

## What does not

- A map or a set of notes that is wrong. That is a quality problem: please open an ordinary
  issue.
- A vulnerability in a dependency that Course Triage does not reach. Please report it to that
  project.
- How the model provider stores what it receives. That is covered by the provider's own
  policy.
