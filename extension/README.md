# Transcript exporter

A small Chrome extension that saves the transcript of the Echo360 lecture you have open, named
the way course-triage's inbox expects: `Downloads/course-triage/<COURSE>/w<week>l<seq>.json`.
It replaces "find the download, rename the file, move it to the inbox" with one click
([ADR 0020](../docs/adr/0020-single-lecture-exporter.md)).

Not affiliated with Echo360 or any university.

## What it does, and what it does not

- **One click, one lecture.** It reads only the recording open in the current tab, when you
  click it. It never lists other lessons, runs in the background or on a schedule.
- **Only the transcript.** It finds the recording's media id among what the player has already
  loaded, then asks Echo360 for that recording's transcript, as the page itself would. It never
  downloads video.
- **Only this tab.** Its permissions are `activeTab`, `scripting` and `downloads`, and no
  website. Chrome lets it touch a tab only after you click it, and it cannot reach any other
  site.
- **Nothing leaves your Mac.** The file goes to your Downloads folder; there is no server.

Echo360's terms forbid automated access to the service. This extension does only what you could
do by hand, one lecture at a time, when you ask it to; whether that counts as automated access
is for you to judge. Use it only for recordings you are allowed to watch.

## Install

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose this `extension/` folder.
3. Pin it from the puzzle-piece menu so the button is always visible.

It is not on the Chrome Web Store.

## Use

1. Open the lecture's recording, from Moodle as usual. The tab's address must start with
   `echo360.net.au/lesson/`; if the recording plays inside a Moodle page instead, open it in its
   own tab. Play it for a moment.
2. Click the extension, enter the course code (as in your course-triage config) and which
   lecture this is (week, then the lecture's number in that week), and click **Export**.
3. In your course-triage config, point the inbox at the folder it saves to:

   ```toml
   inbox_dir = "~/Downloads/course-triage"
   ```

   Slides and course documents go in the same folders (see
   [Adding slides and course documents](../docs/adding-materials.md)).

Exporting the same lecture again replaces the file; course-triage notices when it changed.

If it says "not signed in", open the recording from Moodle again. If it says "no transcript
yet", Echo360 adds it about an hour after the lecture.

## Checking it after a change

There are no automated tests for the extension. After changing it, reload it in
`chrome://extensions` and check by hand:

- [ ] On a page that is not an Echo360 recording, it asks you to open one; nothing is saved.
- [ ] On a recording, it saves `course-triage/<COURSE>/w<week>l<seq>.json` and reports the
  number of captions (about 1,800 for a two-hour lecture).
- [ ] `uv run course-triage sync` imports that file for the right course and lecture.
- [ ] Exporting the same lecture again replaces the file; no `(1)` copy appears.
- [ ] Signed out of Echo360, it says so and saves nothing.
- [ ] With Chrome's download location (Settings → Downloads) set to a folder you cannot write
  to, it says it could not save the file: it neither stays on "Fetching the transcript…" nor
  says "Saved".
- [ ] Clicking back into the page once it says "Saving…" (which closes the popup) still saves
  the whole file. Closed earlier, while it says "Fetching the transcript…", it saves nothing,
  as before: export again.
- [ ] The popup's console (right-click the popup → Inspect) shows no errors.
