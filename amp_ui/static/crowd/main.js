const NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const OPEN = [82.41, 110, 146.83, 196, 246.94, 329.63];

const power = document.querySelector("#power");
const statusEl = document.querySelector("#status");
const meter = document.querySelector("#meter");
const dj = document.querySelector("#dj");
const djReadout = document.querySelector("#dj-readout");
const octave = document.querySelector("#octave");
const octReadout = document.querySelector("#oct-readout");
const octUp = document.querySelector("#oct-up");
const octDown = document.querySelector("#oct-down");
const saber = document.querySelector("#saber");
const saberReadout = document.querySelector("#saber-readout");
const drive = document.querySelector("#drive");
const tone = document.querySelector("#tone");
const volume = document.querySelector("#volume");
const noteName = document.querySelector("#note-name");
const fretboard = document.querySelector("#fretboard");

const state = {
  ctx: null,
  node: null,
  master: null,
  running: false,
  scratchOn: false,
  scratchAmt: 0.72,
  sustain: false,
  micStream: null,
};

function noteLabel(hz) {
  if (!hz || hz < 40) return "Listening";
  const midi = Math.round(69 + 12 * Math.log2(hz / 440));
  const name = NOTES[(midi % 12 + 12) % 12];
  const oct = Math.floor(midi / 12) - 1;
  return `${name}${oct}`;
}

function setStatus(text) {
  statusEl.textContent = text;
}

function send(data) {
  state.node?.port.postMessage(data);
}

function pushParams() {
  send({
    type: "params",
    drive: Number(drive.value),
    tone: Number(tone.value),
    octave: Number(octave.value),
    scratchOn: state.scratchOn,
    scratchAmt: state.scratchAmt,
    sustain: state.sustain,
  });
  const step = Number(octave.value);
  octReadout.textContent = step === 0 ? "Off · guitar pitch" : `Up ${step} octave${step > 1 ? "s" : ""}`;
  djReadout.textContent = state.scratchOn ? "On · record is scratching" : "Off · tap the knob";
  dj.classList.toggle("is-on", state.scratchOn);
  dj.setAttribute("aria-pressed", String(state.scratchOn));
  const pulse = (1.15 - state.scratchAmt * 0.7).toFixed(2);
  dj.style.setProperty("--pulse", `${pulse}s`);
  dj.style.setProperty("--spin", `${(1.4 - state.scratchAmt * 0.8).toFixed(2)}s`);
  saber.classList.toggle("is-on", state.sustain);
  saber.setAttribute("aria-pressed", String(state.sustain));
  if (!state.sustain) saberReadout.textContent = "Off · tap to hold the note forever";
}

function buildNeck() {
  OPEN.forEach((freq, stringIndex) => {
    const line = document.createElement("div");
    line.className = "string";
    line.style.top = `${18 + stringIndex * 24}px`;
    line.dataset.string = String(stringIndex);
    fretboard.appendChild(line);
  });

  const playAt = (event) => {
    const rect = fretboard.getBoundingClientRect();
    const x = Math.min(Math.max(0, event.clientX - rect.left), rect.width);
    const y = Math.min(Math.max(0, event.clientY - rect.top), rect.height);
    const fret = Math.min(12, Math.max(0, Math.floor((x / rect.width) * 13)));
    const stringIndex = Math.min(5, Math.max(0, Math.round((y - 18) / 24)));
    const freq = OPEN[stringIndex] * 2 ** (fret / 12);
    const line = fretboard.querySelector(`[data-string="${stringIndex}"]`);
    line.classList.remove("hit");
    void line.offsetWidth;
    line.classList.add("hit");
    noteName.textContent = `${noteLabel(freq)} · fret ${fret}`;
    send({ type: "pluck", freq, vel: 0.9 });
  };

  fretboard.addEventListener("pointerdown", (event) => {
    fretboard.setPointerCapture(event.pointerId);
    if (!state.running) start().then(() => playAt(event));
    else playAt(event);
  });
}

async function start() {
  if (state.running) return;
  const ctx = new AudioContext();
  await ctx.resume();
  state.ctx = ctx;
  await ctx.audioWorklet.addModule(new URL("./crowd-processor.js", import.meta.url));
  const node = new AudioWorkletNode(ctx, "crowd-fx", { outputChannelCount: [2] });
  const master = ctx.createGain();
  master.gain.value = Number(volume.value);
  node.connect(master).connect(ctx.destination);
  state.node = node;
  state.master = master;
  node.port.onmessage = (event) => {
    const data = event.data;
    meter.style.width = `${Math.min(100, data.meter * 140)}%`;
    if (data.pitch) {
      const label = noteLabel(data.pitch);
      if (state.sustain) {
        saberReadout.textContent = `On · holding ${label} until the next note`;
        saber.style.setProperty("--saber", hueFor(data.pitch));
      }
      if (noteName.textContent.startsWith("Pluck") || noteName.textContent === "Listening") {
        noteName.textContent = label;
      }
    }
  };
  pushParams();
  state.running = true;
  power.textContent = "Amp live";
  power.classList.add("live");

  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
      video: false,
    });
    state.micStream = stream;
    const mic = ctx.createMediaStreamSource(stream);
    mic.connect(node);
    setStatus("Amp is live. Play into the phone, or pluck the strings. Crowd Fx sits after the amp.");
  } catch {
    setStatus("Microphone is off. Pluck the strings below. On iPhone, allow the mic and tap Start amp again.");
  }
}

function hueFor(hz) {
  const midi = 69 + 12 * Math.log2(hz / 440);
  const hue = (midi * 18) % 360;
  return `hsl(${hue} 100% 70%)`;
}

power.addEventListener("click", () => {
  start().catch((error) => setStatus(error.message || "The amp could not start."));
});

dj.addEventListener("pointerdown", (event) => {
  dj.setPointerCapture(event.pointerId);
  dj.dataset.x = String(event.clientX);
  dj.dataset.moved = "0";
  if (!state.running) start();
});

dj.addEventListener("pointermove", (event) => {
  if (!dj.hasPointerCapture(event.pointerId)) return;
  const prev = Number(dj.dataset.x);
  const delta = event.clientX - prev;
  dj.dataset.x = String(event.clientX);
  if (Math.abs(delta) > 1) dj.dataset.moved = "1";
  state.scratchOn = true;
  state.scratchAmt = Math.min(1, 0.45 + Math.abs(delta) / 40);
  pushParams();
  send({ type: "spin", delta: -delta / 90 });
});

dj.addEventListener("pointerup", () => {
  if (dj.dataset.moved !== "1") {
    state.scratchOn = !state.scratchOn;
    pushParams();
  }
});

function setOctave(value) {
  octave.value = String(Math.max(0, Math.min(4, value)));
  pushParams();
}

octave.addEventListener("input", () => {
  if (!state.running) start();
  pushParams();
});
octUp.addEventListener("click", () => setOctave(Number(octave.value) + 1));
octDown.addEventListener("click", () => setOctave(Number(octave.value) - 1));

saber.addEventListener("click", () => {
  if (!state.running) start();
  state.sustain = !state.sustain;
  pushParams();
  if (state.sustain) saberReadout.textContent = "On · play a note. It stays until the next one.";
});

for (const slider of [drive, tone, volume]) {
  slider.addEventListener("input", () => {
    if (slider === volume && state.master) state.master.gain.value = Number(volume.value);
    pushParams();
  });
}

buildNeck();
pushParams();
