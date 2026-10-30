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
  } catch (error) {
    say(`Could not read this tab: ${error.message}`);
    return;
  }
  if (result.error) {
    say(MESSAGES[result.error]);
    return;
  }

  await chrome.downloads.download({
    url: `data:application/json;charset=utf-8,${encodeURIComponent(result.text)}`,
    filename: `course-triage/${course}/${name}`,
    conflictAction: "overwrite",
    saveAs: false,
  });
  remember(course);
  say(`Saved ${course}/${name}: ${result.cues} captions.`);
}

const codes = remembered();
$("courses").append(...codes.map((code) => new Option(code)));
$("course").value = codes[0] || "";
$("form").addEventListener("submit", exportTranscript);
