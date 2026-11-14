/** Video Takes — iPhone camera + server FX audio mux. */

const vtStatus = document.querySelector("#vt-status");
const vtTimer = document.querySelector("#vt-timer");
const vtRecord = document.querySelector("#vt-record");
const vtStop = document.querySelector("#vt-stop");
const vtPreview = document.querySelector("#vt-preview");
const vtResult = document.querySelector("#vt-result");
const vtNudgeLabel = document.querySelector("#vt-nudge-ms");
const vtExternal = document.querySelector("#vt-external");
const vtExternalFile = document.querySelector("#vt-external-file");
const vtFlip = document.querySelector("#vt-flip");
const vtShare = document.querySelector("#vt-share");
const vtDownload = document.querySelector("#vt-download");
const vtDelete = document.querySelector("#vt-delete");
const vtNudgeMinus = document.querySelector("#vt-nudge-minus");
const vtNudgePlus = document.querySelector("#vt-nudge-plus");
const vtNudgeCoarseMinus = document.querySelector("#vt-nudge-coarse-minus");
const vtNudgeCoarsePlus = document.querySelector("#vt-nudge-coarse-plus");
const vtRecordTop = document.querySelector("#vt-record-top");
const vtTakeSection = document.querySelector("#video-take");
const vtTakeCard = document.querySelector(".video-take-card");
const vtRetryMux = document.querySelector("#vt-retry-mux");

const RECORDER_MIME_PRIORITY = [
  "video/mp4;codecs=avc1.42E01E,mp4a.40.2",
  "video/mp4;codecs=h264,aac",
  "video/mp4",
  "video/webm;codecs=h264,opus",
  "video/webm;codecs=vp9,opus",
  "video/webm;codecs=vp8,opus",
  "video/webm",
];

let clockOffsetMs = 0;
let takeId = null;
let clientVideoStartMs = 0;
let mediaRecorder = null;
let mediaStream = null;
let chunks = [];
let timerHandle = null;
let recordStartedAt = 0;
let facingMode = "environment";

function paintStatus(text, warn = false) {
  if (!vtStatus) return;
  vtStatus.textContent = text;
  vtStatus.classList.toggle("warn", warn);
}

function pickRecorderMimeType() {
  if (!window.MediaRecorder || typeof MediaRecorder.isTypeSupported !== "function") {
    return "";
  }
  for (const mime of RECORDER_MIME_PRIORITY) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return "";
}

function uploadFilenameForMime(mimeType) {
  const mime = String(mimeType || "").toLowerCase();
  if (mime.includes("mp4")) return "take.mp4";
  return "take.webm";
}

function setRetryMuxVisible(show) {
  if (!vtRetryMux) return;
  vtRetryMux.hidden = !show;
}

function fmtElapsed(ms) {
  const s = Math.floor(ms / 1000);
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, "0")}`;
}

async function syncClock() {
  const samples = [];
  for (let i = 0; i < 6; i += 1) {
    const t0 = Date.now();
    const response = await fetch("/api/video/ping", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_ms: Date.now() }),
    });
    const t2 = Date.now();
    if (!response.ok) throw new Error("Clock sync failed");
    const payload = await response.json();
    samples.push({ t0: t0, t1: payload.server_ms, t2: t2 });
    await new Promise((r) => setTimeout(r, 40));
  }
  const sync = await fetch("/api/video/sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ samples }),
  });
  if (!sync.ok) throw new Error("Clock offset failed");
  const data = await sync.json();
  clockOffsetMs = Number(data.offset_ms) || 0;
}

async function ensureAmpRunning() {
  const state = await fetch("/api/status").then((r) => r.json());
  if (!state.running) {
    throw new Error("Start the amp on the PC first.");
  }
  return state;
}

function setRecordingUi(active) {
  if (vtRecord) vtRecord.disabled = active;
  if (vtStop) vtStop.disabled = !active;
  if (vtExternal) vtExternal.disabled = active;
  if (vtRecordTop) {
    vtRecordTop.textContent = active ? "🎥 Recording… tap to view" : "🎥 Record Video";
    vtRecordTop.classList.toggle("is-recording", active);
  }
}

function isVideoTakeRecording() {
  return Boolean(mediaRecorder && mediaRecorder.state === "recording");
}

function pulseVideoTakeCard() {
  if (!vtTakeCard) return;
  vtTakeCard.classList.remove("vt-pulse");
  void vtTakeCard.offsetWidth;
  vtTakeCard.classList.add("vt-pulse");
  window.setTimeout(() => vtTakeCard.classList.remove("vt-pulse"), 1400);
}

function scrollToVideoTake() {
  if (!vtTakeSection) return;
  vtTakeSection.scrollIntoView({ behavior: "smooth", block: "start" });
  pulseVideoTakeCard();
}

async function startTake(source = "browser") {
  await ensureAmpRunning();
  paintStatus("Syncing clock…");
  await syncClock();
  paintStatus("Arming server audio…");
  const body = { source, clock_offset_ms: clockOffsetMs };
  const response = await fetch("/api/video/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "Could not start take");
  takeId = payload.take_id;
  clientVideoStartMs = Date.now();
  if (source === "external") {
    paintStatus(`Armed take ${takeId}. Record in Camera, then upload the clip.`);
    setRecordingUi(true);
    recordStartedAt = Date.now();
    timerHandle = setInterval(() => {
      if (vtTimer) vtTimer.textContent = fmtElapsed(Date.now() - recordStartedAt);
    }, 250);
    return;
  }
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    throw new Error("In-browser video not available — use Camera app instead.");
  }
  mediaStream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode },
    audio: true,
  });
  const mime = pickRecorderMimeType();
  const options = mime ? { mimeType: mime } : undefined;
  mediaRecorder = new MediaRecorder(mediaStream, options);
  chunks = [];
  mediaRecorder.ondataavailable = (event) => {
    if (event.data && event.data.size) chunks.push(event.data);
  };
  if (vtPreview) {
    vtPreview.srcObject = mediaStream;
    vtPreview.muted = true;
    vtPreview.playsInline = true;
    vtPreview.play().catch(() => {});
  }
  clientVideoStartMs = Date.now();
  mediaRecorder.start(1000);
  recordStartedAt = Date.now();
  timerHandle = setInterval(() => {
    if (vtTimer) vtTimer.textContent = fmtElapsed(Date.now() - recordStartedAt);
  }, 250);
  setRecordingUi(true);
  paintStatus(`Recording… take ${takeId}`);
}

async function retryMux(shiftMs = 0) {
  if (!takeId) return;
  paintStatus("Retrying mux…");
  setRetryMuxVisible(false);
  try {
    const response = await fetch(`/api/video/${takeId}/remux`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ shift_ms: shiftMs }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Remux failed");
    showResult(payload.take);
    paintStatus("Take ready — nudge if lip-sync is off.");
  } catch (error) {
    paintStatus(error.message, true);
    setRetryMuxVisible(true);
  }
}

async function stopTakeAndUpload(blob) {
  paintStatus("Uploading & muxing…");
  setRetryMuxVisible(false);
  await fetch(`/api/video/${takeId}/stop`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_video_start_ms: clientVideoStartMs }),
  });
  const form = new FormData();
  const uploadMime = blob.type || (mediaRecorder && mediaRecorder.mimeType) || "";
  form.append("file", blob, uploadFilenameForMime(uploadMime));
  form.append("client_video_start_ms", String(clientVideoStartMs));
  const response = await fetch(`/api/video/${takeId}/upload`, { method: "POST", body: form });
  const payload = await response.json();
  if (!response.ok) {
    setRetryMuxVisible(true);
    throw new Error(payload.error || "Upload failed");
  }
  showResult(payload.take);
  paintStatus("Take ready — nudge if lip-sync is off.");
}

function cleanupMedia() {
  if (mediaRecorder && mediaRecorder.state !== "inactive") {
    try {
      mediaRecorder.stop();
    } catch (error) {}
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
  }
  mediaRecorder = null;
  mediaStream = null;
  if (vtPreview) vtPreview.srcObject = null;
}

async function stopTake() {
  if (!takeId) return;
  clearInterval(timerHandle);
  setRecordingUi(false);
  let blob;
  if (mediaRecorder) {
    await new Promise((resolve) => {
      mediaRecorder.onstop = resolve;
      mediaRecorder.stop();
    });
    blob = new Blob(chunks, { type: mediaRecorder.mimeType || "video/webm" });
    cleanupMedia();
  } else {
    blob = null;
  }
  if (!blob || !blob.size) {
    paintStatus("No video — upload from Camera app if you recorded externally.", true);
    return;
  }
  try {
    await stopTakeAndUpload(blob);
  } catch (error) {
    paintStatus(error.message, true);
    if (takeId) setRetryMuxVisible(true);
  }
}

function showResult(take) {
  if (!take || !take.mp4_url) return;
  if (vtResult) {
    vtResult.src = `${take.mp4_url}?t=${Date.now()}`;
    vtResult.load();
  }
  if (vtDownload) vtDownload.href = take.mp4_url;
  if (vtNudgeLabel) vtNudgeLabel.textContent = `${take.nudge_ms || 0} ms`;
  if (vtShare) vtShare.disabled = false;
  if (vtDelete) vtDelete.disabled = false;
}

async function nudge(delta) {
  if (!takeId) return;
  const response = await fetch(`/api/video/${takeId}/nudge`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ shift_ms: delta }),
  });
  const payload = await response.json();
  if (!response.ok) {
    paintStatus(payload.error || "Nudge failed", true);
    return;
  }
  showResult(payload.take);
  if (vtNudgeLabel) vtNudgeLabel.textContent = `${payload.nudge_ms} ms`;
}

if (vtRecord) {
  vtRecord.addEventListener("click", () => {
    startTake("browser").catch((error) => paintStatus(error.message, true));
  });
}
if (vtStop) {
  vtStop.addEventListener("click", () => stopTake());
}
if (vtExternal) {
  vtExternal.addEventListener("click", () => {
    startTake("external").catch((error) => paintStatus(error.message, true));
  });
}
if (vtExternalFile) {
  vtExternalFile.addEventListener("change", async () => {
    const file = vtExternalFile.files && vtExternalFile.files[0];
    if (!file || !takeId) return;
    try {
      await stopTakeAndUpload(file);
    } catch (error) {
      paintStatus(error.message, true);
    } finally {
      clearInterval(timerHandle);
      setRecordingUi(false);
      vtExternalFile.value = "";
    }
  });
}
if (vtFlip) {
  vtFlip.addEventListener("click", () => {
    facingMode = facingMode === "environment" ? "user" : "environment";
    paintStatus(`Camera: ${facingMode === "environment" ? "back" : "front"}`);
  });
}
if (vtNudgeMinus) vtNudgeMinus.addEventListener("click", () => nudge(-10));
if (vtNudgePlus) vtNudgePlus.addEventListener("click", () => nudge(10));
if (vtNudgeCoarseMinus) vtNudgeCoarseMinus.addEventListener("click", () => nudge(-100));
if (vtNudgeCoarsePlus) vtNudgeCoarsePlus.addEventListener("click", () => nudge(100));
if (vtDelete) {
  vtDelete.addEventListener("click", async () => {
    if (!takeId) return;
    await fetch(`/api/video/${takeId}`, { method: "DELETE" });
    takeId = null;
    if (vtResult) vtResult.removeAttribute("src");
    paintStatus("Take deleted.");
  });
}
if (vtRetryMux) {
  vtRetryMux.addEventListener("click", () => retryMux(0));
  vtRetryMux.hidden = true;
}
if (vtShare) {
  vtShare.addEventListener("click", async () => {
    if (!takeId) return;
    const url = `/api/video/${takeId}/take.mp4`;
    try {
      if (navigator.share) {
        const response = await fetch(url);
        const blob = await response.blob();
        const file = new File([blob], `sam-video-take-${takeId}.mp4`, { type: "video/mp4" });
        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file], title: "Guitar video take" });
          return;
        }
        await navigator.share({ title: "Guitar video take", url: new URL(url, location.href).href });
        return;
      }
    } catch (error) {
      paintStatus("Share unavailable — use Download.", true);
    }
  });
}

function handleDeepLinkHash() {
  if (location.hash !== "#video-take") return;
  window.setTimeout(scrollToVideoTake, 80);
}

if (vtRecordTop) {
  vtRecordTop.addEventListener("click", () => {
    if (isVideoTakeRecording() || (vtStop && !vtStop.disabled)) {
      scrollToVideoTake();
      return;
    }
    if (vtRecord && !vtRecord.disabled) {
      vtRecord.click();
      scrollToVideoTake();
      return;
    }
    scrollToVideoTake();
  });
}

handleDeepLinkHash();
window.addEventListener("hashchange", handleDeepLinkHash);

setRecordingUi(false);
paintStatus("Video Takes: arm when the amp is running.");