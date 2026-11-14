const statusEl = document.querySelector("#status");
const dj = document.querySelector("#dj");
const saber = document.querySelector("#saber");
const swell = document.querySelector("#swell");
const octave = document.querySelector("#octave");
const octaveRead = document.querySelector("#octave-read");
const octaveUp = document.querySelector("#octave-up");
const octaveDown = document.querySelector("#octave-down");

const STOPPED = "Start the amp first with bash scripts/start-amp-ui.sh. The phone does not make the guitar sound itself.";

let running = false;
let touchingOctave = false;

function paintOctave(value) {
  const n = Math.max(0, Math.min(4, Number(value) || 0));
  octave.value = String(n);
  octaveRead.textContent = n === 0 ? "0 · dry" : `${n} · up ${n} octave${n === 1 ? "" : "s"}`;
}

function paint(params) {
  const scratch = Number(params.crowd_scratch) > 0.4;
  dj.classList.toggle("on", scratch);
  dj.setAttribute("aria-pressed", scratch ? "true" : "false");
  const held = Number(params.crowd_sustain) >= 0.5;
  saber.classList.toggle("on", held);
  saber.setAttribute("aria-pressed", held ? "true" : "false");
  const swelling = Number(params.volume_swell) > 0.4;
  if (swell) {
    swell.classList.toggle("on", swelling);
    swell.setAttribute("aria-pressed", swelling ? "true" : "false");
  }
  if (!touchingOctave) paintOctave(params.crowd_octave);
}

async function postParams(body) {
  const response = await fetch("/api/params", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.error || `Params failed (${response.status})`);
  }
  return response.json();
}

async function send(body) {
  if (!running) {
    statusEl.textContent = STOPPED;
    statusEl.classList.add("warn");
    return;
  }
  try {
    const state = await postParams(body);
    running = Boolean(state.running);
    if (state.params) paint(state.params);
    statusEl.textContent = "Live in the headphones.";
    statusEl.classList.remove("warn");
  } catch (error) {
    statusEl.textContent = error.message;
    statusEl.classList.add("warn");
  }
}

dj.addEventListener("click", () => {
  const on = dj.getAttribute("aria-pressed") === "true";
  send({ crowd_scratch: on ? 0 : 0.85 });
});

saber.addEventListener("click", () => {
  const on = saber.getAttribute("aria-pressed") === "true";
  send({ crowd_sustain: on ? 0 : 1 });
});

if (swell) {
  swell.addEventListener("click", () => {
    const on = swell.getAttribute("aria-pressed") === "true";
    send({ volume_swell: on ? 0 : 0.55 });
  });
}

function sendOctave(value) {
  const n = Math.max(0, Math.min(4, Number(value) || 0));
  paintOctave(n);
  send({ crowd_octave: n });
}

octave.addEventListener("pointerdown", () => {
  touchingOctave = true;
});
octave.addEventListener("input", () => paintOctave(octave.value));
octave.addEventListener("change", () => {
  touchingOctave = false;
  sendOctave(octave.value);
});
octaveUp.addEventListener("click", () => sendOctave(Number(octave.value) + 1));
octaveDown.addEventListener("click", () => sendOctave(Number(octave.value) - 1));

async function poll() {
  try {
    const state = await fetch("/api/status").then((response) => response.json());
    running = Boolean(state.running);
    if (!running) {
      statusEl.textContent = STOPPED;
      statusEl.classList.add("warn");
      return;
    }
    if (state.params) paint(state.params);
    if (!statusEl.classList.contains("warn") || statusEl.textContent === STOPPED) {
      statusEl.textContent = "Live in the headphones.";
      statusEl.classList.remove("warn");
    }
  } catch (error) {
    statusEl.textContent = error.message;
    statusEl.classList.add("warn");
  }
}

const cueStatus = document.querySelector("#cue-status");
const cueLatest = document.querySelector("#cue-latest");
const cueEmoji = document.querySelector("#cue-emoji");
const cueEmotion = document.querySelector("#cue-emotion");
const cueCopy = document.querySelector("#cue-copy");
const cueMap = document.querySelector("#cue-map");
const cueIdle = "Start the guitar controller with python3 riff_control.py. Cues will show up here. The amp still plays in the headphones.";
let latestCueText = "";
let latestCueEmoji = "";
let lastCueKey = null;

function feelCategory(feel) {
  const f = String(feel || "").toLowerCase();
  if (f.indexOf("major") >= 0 || f.indexOf("bright") >= 0) return "major";
  if (f.indexOf("minor") >= 0 || f.indexOf("heavy") >= 0) return "minor";
  if (f.indexOf("calm") >= 0) return "calm";
  if (f.indexOf("plain") >= 0) return "plain";
  return "";
}

function vibrateForFeel(feel) {
  const patterns = { major: [60], minor: [180], calm: [40, 60, 40], plain: [30, 40, 30] };
  const pattern = patterns[feelCategory(feel)];
  if (!pattern) return;
  try {
    if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
      navigator.vibrate(pattern);
    }
  } catch (error) {}
}

function paintCueMap(rows) {
  if (!cueMap || !rows) return;
  cueMap.textContent = "";
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    tr.dataset.cue = row.cue || "";
    ["play", "cue", "tab"].forEach((key) => {
      const td = document.createElement("td");
      td.textContent = row[key] || "";
      tr.appendChild(td);
    });
    const emotionTd = document.createElement("td");
    emotionTd.textContent = ((row.emoji || "") + " " + (row.emotion || "")).trim();
    tr.appendChild(emotionTd);
    cueMap.appendChild(tr);
  });
}

function paintCues(data) {
  if (data && data.map) paintCueMap(data.map);
  const cues = (data && data.cues) || [];
  const latest = cues.length ? cues[cues.length - 1] : null;
  latestCueText = latest ? latest.text : "";
  latestCueEmoji = latest ? (latest.emoji || "") : "";
  if (cueLatest) cueLatest.textContent = latestCueText || "—";
  if (cueEmoji) cueEmoji.textContent = latest ? (latest.emoji || "🎸") : "";
  if (cueEmotion) {
    cueEmotion.textContent = latest
      ? ((latest.emoji || "") + " " + (latest.emotion || "")).trim()
      : "";
  }
  const cueKey = latest ? ((latest.time || "") + "\t" + latestCueText) : "";
  if (latest && lastCueKey !== null && cueKey !== lastCueKey) vibrateForFeel(latest.feel);
  if (latest) lastCueKey = cueKey;
  if (cueMap) {
    cueMap.querySelectorAll("tr").forEach((row) => {
      row.classList.toggle("is-current", Boolean(latestCueText) && row.dataset.cue === latestCueText);
    });
  }
  if (cueStatus) {
    cueStatus.textContent = data && data.listening ? "Listening on the Scarlett" : cueIdle;
  }
}

async function pollCues() {
  try {
    paintCues(await fetch("/api/gestures").then((response) => response.json()));
  } catch (error) {
    if (cueStatus) cueStatus.textContent = cueIdle;
  }
}

if (cueCopy) {
  cueCopy.addEventListener("click", async () => {
    if (!latestCueText) return;
    try {
      await navigator.clipboard.writeText(latestCueEmoji ? latestCueText + " " + latestCueEmoji : latestCueText);
      cueCopy.textContent = "Copied";
      setTimeout(() => { cueCopy.textContent = "Copy"; }, 1200);
    } catch (error) {
      cueCopy.textContent = "Copy";
    }
  });
}

paintOctave(0);
poll();
setInterval(poll, 1000);
pollCues();
setInterval(pollCues, 1000);
