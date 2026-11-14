const statusEl = document.querySelector("#status");
const dj = document.querySelector("#dj");
const saber = document.querySelector("#saber");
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

paintOctave(0);
poll();
setInterval(poll, 1000);
