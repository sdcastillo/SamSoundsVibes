/* Staff Lab session recorder with a record bar. Load after staff-core.js and BEFORE staff-lab.js.
   It wraps StaffCore.createOnsetDetector and createTimedJudge so every note, hit, and miss the lab
   sees is logged, then saves the session as JSON (and optionally TXT or CSV). */
(function () {
  "use strict";
  var SC = window.StaffCore;
  if (!SC || !SC.createSessionRecorder) {
    console.warn("staff-record.js: update static/staff-core.js (createSessionRecorder is missing).");
    return;
  }
  var rec = SC.createSessionRecorder();
  var lastLogged = 0;
  var pending = null;
  var ui = null;

  function logNote(ev, t, judged) {
    lastLogged = performance.now();
    var e = rec.note(ev, t, judged || null);
    if (e && ui) ui.ticker(e);
  }

  var origOnset = SC.createOnsetDetector;
  SC.createOnsetDetector = function (opts) {
    var det = origOnset.call(SC, opts);
    var push = det.push;
    det.push = function (frame, now) {
      var ev = push.call(det, frame, now);
      if (ev && rec.isRecording()) {
        var p = { ev: ev, t: performance.now(), claimed: false };
        pending = p;
        setTimeout(function () { if (!p.claimed) logNote(p.ev, p.t, null); }, 40);
      }
      return ev;
    };
    return det;
  };

  var origJudge = SC.createTimedJudge;
  SC.createTimedJudge = function (notes, opts) {
    var j = origJudge.call(SC, notes, opts);
    var onset = j.onset;
    var sweep = j.sweep;
    j.onset = function (midi, t) {
      var r = onset.call(j, midi, t);
      if (rec.isRecording()) {
        var p = pending;
        if (p && !p.claimed && Math.abs(p.ev.midi - midi) < 1 && performance.now() - p.t < 200) {
          p.claimed = true;
          logNote(p.ev, p.t, r);
        } else {
          logNote({ midi: midi, cents: 0 }, performance.now(), r);
        }
      }
      return r;
    };
    j.sweep = function (t) {
      var missed = sweep.call(j, t);
      if (rec.isRecording()) {
        missed.forEach(function (i) {
          var e = rec.miss(i, performance.now());
          if (e && ui) ui.ticker(e);
        });
      }
      return missed;
    };
    if (j.duration) {
      var dur = j.duration;
      j.duration = function (index, ms) {
        var r = dur.call(j, index, ms);
        if (rec.isRecording()) {
          rec.duration({ midi: notes[index].midi, ms: ms }, performance.now(),
            SC.classifyDuration ? SC.classifyDuration(ms, currentBpm()) : null, r && r.verdict);
        }
        return r;
      };
    }
    return j;
  };

  function currentBpm() {
    var b = document.getElementById("lab-bpm");
    return (b && parseFloat(b.value)) || 100;
  }
  function currentMeter() {
    var m = document.getElementById("lab-meter");
    var parts = m && m.value ? String(m.value).split("/") : null;
    return parts && parts.length === 2 ? [parseInt(parts[0], 10), parseInt(parts[1], 10)] : null;
  }
  function selText(id) {
    var s = document.getElementById(id);
    return s && s.selectedOptions && s.selectedOptions[0] ? s.selectedOptions[0].textContent.trim() : "";
  }
  function lessonLabel() {
    var b = document.querySelector('.lab-modes [aria-selected="true"]');
    var name = b ? b.textContent.trim() : "Free play";
    var mode = b && b.dataset ? b.dataset.mode : "free";
    var pick = { quest: "lab-level", scale: "lab-scale", song: "lab-song", riff: "lab-riff-phrase" }[mode];
    return name + (pick && selText(pick) ? ": " + selText(pick) : "");
  }

  /* Free play fallback: read the Staff Lab readout when the detector is not used. */
  var lastCount = null;
  function parseHud() {
    var hud = document.getElementById("lab-hud");
    if (!rec.isRecording() || !hud) return;
    var text = hud.textContent || "";
    var cm = /Notes played\s*(\d+)/i.exec(text);
    var nm = /Last note\s*([A-Ga-g][#b\u266F\u266D]?\d)/i.exec(text);
    if (!cm) return;
    var count = parseInt(cm[1], 10);
    if (lastCount == null) { lastCount = count; return; }
    if (count > lastCount && nm && performance.now() - lastLogged > 400) {
      try {
        var n = SC.parseNote(nm[1].replace("\u266F", "#").replace("\u266D", "b"));
        logNote({ midi: n.midi, cents: 0 }, performance.now(), null);
      } catch (e) { /* unreadable note */ }
    }
    lastCount = count;
  }

  function download(name, text, type) {
    var url = URL.createObjectURL(new Blob([text], { type: type || "application/json" }));
    var a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  }
  function stampName() { return new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19); }
  function clock(sec) {
    sec = Math.max(0, Math.floor(sec));
    return ("0" + Math.floor(sec / 60)).slice(-2) + ":" + ("0" + (sec % 60)).slice(-2);
  }

  function init() {
    var bar = document.getElementById("rec-bar");
    var btn = document.getElementById("lab-record");
    if (!btn) return;
    var $ = function (id) { return document.getElementById(id); };
    var timeEl = $("rec-time"), notesEl = $("rec-notes"), hitsEl = $("rec-hits"), missEl = $("rec-miss"), accEl = $("rec-acc");
    var tickEl = $("rec-ticker"), statusEl = $("lab-rec-status");
    var saveBtns = [$("rec-save-json"), $("rec-save-txt"), $("rec-save-csv")];
    var timer = null, started = 0;

    function setSave(on) { saveBtns.forEach(function (b) { if (b) b.disabled = !on; }); }
    function counts() {
      var n = 0, h = 0, m = 0;
      rec.events().forEach(function (e) {
        if (e.type === "note") { n++; if (e.result === "hit") h++; }
        else if (e.type === "miss") m++;
      });
      return { n: n, h: h, m: m };
    }
    function paint() {
      var c = counts();
      notesEl.textContent = c.n;
      hitsEl.textContent = c.h;
      missEl.textContent = c.m;
      accEl.textContent = c.h + c.m ? Math.round((c.h / (c.h + c.m)) * 100) + "%" : "--";
    }
    function tick() {
      timeEl.textContent = clock((performance.now() - started) / 1000);
      paint();
    }
    ui = {
      ticker: function (e) {
        if (!tickEl) return;
        if (e.type === "miss") tickEl.textContent = "MISS \u00B7 note #" + e.target;
        else {
          var tail = e.result ? " \u00B7 " + e.result.toUpperCase() + (e.offsetMs != null ? " " + (e.offsetMs >= 0 ? "+" : "") + e.offsetMs + "ms" : "") : "";
          var pos = e.string ? " \u00B7 s" + e.string + " f" + e.fret : "";
          tickEl.textContent = e.name + pos + tail;
        }
        paint();
      },
    };

    function startRec() {
      started = performance.now();
      lastCount = null;
      rec.start(started, { title: lessonLabel(), bpm: currentBpm(), meter: currentMeter() || [4, 4] });
      bar.classList.add("is-recording");
      btn.classList.add("is-recording");
      btn.textContent = "\u25A0 STOP & SAVE";
      btn.setAttribute("aria-pressed", "true");
      setSave(false);
      statusEl.textContent = "";
      tickEl.textContent = "Recording \u00B7 " + lessonLabel();
      timer = setInterval(tick, 250);
      tick();
    }
    function stopRec() {
      rec.stop(performance.now());
      clearInterval(timer);
      bar.classList.remove("is-recording");
      btn.classList.remove("is-recording");
      btn.textContent = "\u25CF REC";
      btn.setAttribute("aria-pressed", "false");
      paint();
      var obj = rec.toObject();
      window.lastStaffSession = obj;
      if (obj.summary.notes === 0 && obj.marks.length === 0) {
        statusEl.textContent = "Nothing played, nothing saved.";
        setSave(false);
        return;
      }
      setSave(true);
      download("staff-lab-" + stampName() + ".json", rec.toJSON());
      statusEl.textContent = "Saved JSON \u00B7 " + obj.summary.notes + " notes" +
        (obj.summary.accuracy != null ? " \u00B7 " + Math.round(obj.summary.accuracy * 100) + "%" : "");
    }

    btn.addEventListener("click", function () { if (rec.isRecording()) stopRec(); else startRec(); });
    if (saveBtns[0]) saveBtns[0].addEventListener("click", function () { download("staff-lab-" + stampName() + ".json", rec.toJSON()); });
    if (saveBtns[1]) saveBtns[1].addEventListener("click", function () { download("staff-lab-" + stampName() + ".txt", rec.toText(), "text/plain"); });
    if (saveBtns[2]) saveBtns[2].addEventListener("click", function () { download("staff-lab-" + stampName() + ".csv", rec.toCSV(), "text/csv"); });
    setSave(false);

    var hud = document.getElementById("lab-hud");
    if (hud) new MutationObserver(parseHud).observe(hud, { childList: true, subtree: true, characterData: true });

    document.addEventListener("click", function (e) {
      if (!rec.isRecording()) return;
      var t = e.target.closest && e.target.closest("button");
      if (!t) return;
      if (t.id === "lab-go") rec.mark("Start " + lessonLabel(), performance.now());
      else if (t.id === "lab-stop") rec.mark("Stop lesson", performance.now());
      else if (t.id === "lab-metro-go") rec.mark("Metronome " + (t.getAttribute("aria-pressed") === "true" ? "stopped" : "started") + " at " + currentBpm() + " BPM", performance.now());
    }, true);

    window.addEventListener("beforeunload", function (e) {
      if (rec.isRecording()) { e.preventDefault(); e.returnValue = ""; }
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
