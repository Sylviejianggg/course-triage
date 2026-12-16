// Saves the transcript of the Echo360 lecture open in this tab, as course-triage's inbox
// expects it: Downloads/course-triage/<COURSE>/w<week>l<seq>.json (ADR 0020).
// One click, one lecture: no list of lessons, no background work, no other site, no video.

const LESSON = /^https:\/\/echo360\.net\.au\/lesson\/([^/?#]+)/;
const COURSES = "courses"; // the course codes used before, most recent first

const MESSAGES = {
  "no-media": "The page has not loaded the recording yet: play it for a moment, then export again.",
  "signed-out": "Echo360 is not signed in: open the recording from Moodle, then export again.",
  "no-transcript": "This recording has no transcript yet (it comes about an hour after the lecture).",
};
// Fixed text: an error's own message can hold the page's address or the file's name.
const NOT_READ = "Could not get the transcript from this tab: reload the recording, then export again.";
const NOT_SAVED = "Could not save the file: check Chrome's download folder (Settings → Downloads), "
  + "then export again.";

const $ = (id) => document.getElementById(id);
const say = (text) => {
  $("status").textContent = text;
};

function remembered() {
  try {
    return JSON.parse(localStorage.getItem(COURSES)) || [];
  } catch {
    return [];
  }
}

function remember(code) {
  const codes = [code, ...remembered().filter((c) => c !== code)].slice(0, 10);
  localStorage.setItem(COURSES, JSON.stringify(codes));
}

// Runs in the page, as the page: the transcript API only answers the page's own session.
// The media id comes from what the player has already loaded; nothing else is requested.
async function fetchTranscript(lessonId) {
  const uuid = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
  const patterns = [`/medias/(${uuid})/`, `[?&]x-mid=(${uuid})`, `captions-(${uuid})-`];
  const mediaIds = [];
  for (const entry of performance.getEntriesByType("resource")) {
    for (const pattern of patterns) {
      const id = entry.name.match(new RegExp(pattern, "i"))?.[1].toLowerCase();
      if (id && !mediaIds.includes(id)) mediaIds.push(id);
    }
  }
  if (!mediaIds.length) return { error: "no-media" };

  for (const mediaId of mediaIds) { // usually exactly one
    let response;
    try {
      response = await fetch(`/api/ui/echoplayer/lessons/${lessonId}/medias/${mediaId}/transcript`, {
        credentials: "include",
        headers: { accept: "application/json" },
      });
    } catch {
      return { error: "signed-out" }; // a redirect to the login page fails like this
    }
    if (response.status === 401 || response.status === 403) return { error: "signed-out" };
    if (response.redirected && new URL(response.url).hostname !== location.hostname) {
      return { error: "signed-out" };
    }
    if (!response.ok) continue;
    const text = await response.text();
    try {
      const cues = JSON.parse(text).data.contentJSON.cues;
      if (Array.isArray(cues) && cues.length) return { text, cues: cues.length };
    } catch {
      // not a transcript; try the next media, if any
    }
  }
  return { error: "no-transcript" };
}

async function exportTranscript(event) {
  event.preventDefault();
  const course = $("course").value.trim().toUpperCase();
  const name = `w${Number($("week").value)}l${Number($("seq").value)}.json`;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const lesson = tab?.url?.match(LESSON);
  if (!lesson) {
    say("This tab is not an Echo360 recording. Open the recording (from Moodle is fine) so that "
      + "this tab's address starts with echo360.net.au/lesson/, then export again.");
    return;
  }

  say("Fetching the transcript…");
  let result;
  try {
    [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      world: "MAIN",
      func: fetchTranscript,
      args: [lesson[1]],
    });
  } catch {
    say(NOT_READ);
    return;
  }
  if (!result) { // the script failed in the page: Chrome gives no result
    say(NOT_READ);
    return;
  }
  if (result.error) {
    say(MESSAGES[result.error]);
    return;
  }

  remember(course); // now: the popup may be closed before the download ends
  say("Saving…");
  try {
    await save(result.text, `course-triage/${course}/${name}`);
  } catch {
    say(NOT_SAVED);
    return;
  }
  say(`Saved ${course}/${name}: ${result.cues} captions.`);
}

// Chrome takes no longer URL.
const DATA_URL_MAX = 2_000_000;

// Saves text as a download and waits for the download to end: Chrome starts it even when the
// folder cannot be written to, and only then reports it interrupted. A data: URL holds the text
// itself, so the download goes on when the popup is closed. A transcript too long for one (a
// very long lecture) goes as a blob, whose URL dies with the popup: it is let go once the
// download is over.
async function save(text, filename) {
  const data = `data:application/json;charset=utf-8,${encodeURIComponent(text)}`;
  const blob = data.length > DATA_URL_MAX;
  const url = blob ? URL.createObjectURL(new Blob([text], { type: "application/json" })) : data;
  const ended = new Map(); // download id → "complete", "interrupted" or "erased"
  let heard = () => {};
  const listener = (delta) => {
    const state = delta.state?.current;
    if (state === "complete" || state === "interrupted") {
      ended.set(delta.id, state);
      heard();
    }
  };
  const erased = (id) => { // removed from chrome://downloads before it ended
    if (!ended.has(id)) ended.set(id, "erased");
    heard();
  };
  chrome.downloads.onChanged.addListener(listener);
  chrome.downloads.onErased.addListener(erased);
  try {
    const id = await chrome.downloads.download({ url, filename, conflictAction: "overwrite", saveAs: false });
    const state = await new Promise((resolve) => {
      heard = () => ended.has(id) && resolve(ended.get(id));
      heard(); // it may have ended before its id was known
    });
    if (state !== "complete") throw new Error("download interrupted");
  } finally {
    chrome.downloads.onChanged.removeListener(listener);
    chrome.downloads.onErased.removeListener(erased);
    if (blob) URL.revokeObjectURL(url);
  }
}

const codes = remembered();
$("courses").append(...codes.map((code) => new Option(code)));
$("course").value = codes[0] || "";
$("form").addEventListener("submit", exportTranscript);
