/* Staff Lab core extensions. Load after staff-core.js and before staff-record.js and staff-lab.js.
   Adds: more time signatures, bar helpers, note-duration detection and scoring, and a session recorder.
   Nothing in staff-core.js is modified. */
(function () {
  "use strict";
  var SC = window.StaffCore;
  if (!SC) {
    console.warn("staff-core-ext.js: staff-core.js must load first.");
    return;
  }
  var DUR_BEATS = SC.DUR_BEATS;

  /* [beats, unit] -> length of a bar in quarter-note beats. 6/8 = 3, 7/8 = 3.5, 2/2 = 4. */
  SC.barLength = function (meter) {
    return meter[0] * (4 / meter[1]);
  };

  /* More time signatures for the metronome. accents: 2 = downbeat, 1 = secondary pulse, 0 = plain.
     unit is the note value that gets the click (2 = half, 4 = quarter, 8 = eighth). */
  [
    { id: "5/4", beats: 5, unit: 4, accents: [2, 0, 0, 1, 0] },
    { id: "2/2", beats: 2, unit: 2, accents: [2, 0] },
    { id: "3/8", beats: 3, unit: 8, accents: [2, 0, 0] },
    { id: "5/8", beats: 5, unit: 8, accents: [2, 0, 1, 0, 0] },
    { id: "7/8", beats: 7, unit: 8, accents: [2, 0, 1, 0, 1, 0, 0] },
    { id: "9/8", beats: 9, unit: 8, accents: [2, 0, 0, 1, 0, 0, 1, 0, 0] },
    { id: "12/8", beats: 12, unit: 8, accents: [2, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0] },
  ].forEach(function (m) {
    var have = SC.METERS.some(function (x) { return x.id === m.id; });
    if (!have) SC.METERS.push(m);
  });

  /* Returns bars whose note lengths do not add up to the bar length. Skip a pickup bar and the last bar. */
  SC.checkBars = function (notes, perBar) {
    var sums = {};
    notes.forEach(function (n) {
      sums[n.bar] = (sums[n.bar] || 0) + n.beats;
    });
    return Object.keys(sums)
      .filter(function (b) {
        return Math.abs(sums[b] - perBar) > 1e-6;
      })
      .map(function (b) {
        return { bar: Number(b), beats: sums[b], expected: perBar };
      });
  };

  /* Measures how long each note rings. A plucked note decays, so it ends when its level falls
     below dropRatio of its peak (or the pitch drops out) for silenceMs, or when the next onset
     arrives. Feed it the same frames as the onset detector and call start() on each onset.
     Emits {midi, start, end, ms}. */
  SC.createDurationDetector = function (opts) {
    opts = opts || {};
    var dropRatio = opts.dropRatio || 0.18;
    var silenceMs = opts.silenceMs || 60;
    var cur = null;
    var lowSince = null;
    function finish(t) {
      var out = { midi: cur.midi, start: cur.start, end: t, ms: t - cur.start };
      cur = null;
      lowSince = null;
      return out;
    }
    return {
      start: function (midi, t) {
        var prev = cur ? finish(t) : null;
        cur = { midi: midi, start: t, peak: 0 };
        lowSince = null;
        return prev;
      },
      push: function (frame, now) {
        if (!cur) return null;
        var level = Number(frame && frame.level) || 0;
        var active = frame && frame.active && Number(frame.midi) > 0;
        if (level > cur.peak) cur.peak = level;
        var low = !active || level < cur.peak * dropRatio;
        if (!low) {
          lowSince = null;
          return null;
        }
        if (lowSince == null) lowSince = now;
        return now - lowSince >= silenceMs ? finish(lowSince) : null;
      },
      flush: function (now) {
        return cur ? finish(now) : null;
      },
      reset: function () {
        cur = null;
        lowSince = null;
      },
    };
  };

  /* Nearest written duration for a measured length at a tempo given in quarter-note bpm. */
  SC.classifyDuration = function (ms, bpm, allowed) {
    var beats = ms / 1000 / (60 / bpm);
    var names = allowed || ["s", "e", "e.", "q", "q.", "h", "h.", "w"];
    var best = null;
    names.forEach(function (d) {
      var err = Math.abs(Math.log(Math.max(beats, 1e-6) / DUR_BEATS[d]));
      if (!best || err < best.err) best = { dur: d, beats: DUR_BEATS[d], measured: beats, err: err };
    });
    return best;
  };

  /* Adds duration(index, ms) and durationStatus(i) to the timed judge. A held note is "ok" when it
     rings for holdMin..holdMax of its written length (defaults 0.6 to 1.6). stats() gains
     durOk, durShort, durLong and durAccuracy. */
  var origJudge = SC.createTimedJudge;
  SC.createTimedJudge = function (notes, opts) {
    opts = opts || {};
    var j = origJudge.call(SC, notes, opts);
    var secPerBeat = opts.secPerBeat || 0.5;
    var holdMin = opts.holdMin == null ? 0.6 : opts.holdMin;
    var holdMax = opts.holdMax == null ? 1.6 : opts.holdMax;
    var held = {};
    var c = { ok: 0, short: 0, long: 0 };
    var stats = j.stats;
    var reset = j.reset;
    j.duration = function (index, ms) {
      if (held[index]) return { index: index, ratio: 0, verdict: held[index] };
      var want = notes[index].beats * secPerBeat * 1000;
      var ratio = want > 0 ? ms / want : 0;
      var verdict = ratio < holdMin ? "short" : ratio > holdMax ? "long" : "ok";
      held[index] = verdict;
      c[verdict] += 1;
      return { index: index, ratio: ratio, verdict: verdict };
    };
    j.durationStatus = function (i) {
      return held[i] || "";
    };
    j.stats = function () {
      var s = stats.call(j);
      var total = c.ok + c.short + c.long;
      s.durOk = c.ok;
      s.durShort = c.short;
      s.durLong = c.long;
      s.durAccuracy = total ? c.ok / total : 0;
      return s;
    };
    j.reset = function () {
      held = {};
      c = { ok: 0, short: 0, long: 0 };
      return reset.call(j);
    };
    return j;
  };

  /* Logs everything played in a session and renders it as JSON, text or CSV.
     Times are in seconds from start(). Pass the same clock (ms) to every call. */
  SC.createSessionRecorder = function (opts) {
    opts = opts || {};
    var events = [];
    var t0 = null;
    var meta = {
      title: opts.title || "Free play",
      bpm: opts.bpm || null,
      meter: opts.meter || null,
      startedAt: null,
      endedAt: null,
    };
    function stamp(now) {
      return t0 == null ? 0 : Math.max(0, (now - t0) / 1000);
    }
    function log(type, now, data) {
      if (t0 == null) return null;
      var e = { t: Math.round(stamp(now) * 1000) / 1000, type: type };
      for (var k in data) e[k] = data[k];
      events.push(e);
      return e;
    }
    return {
      start: function (nowMs, info) {
        events = [];
        t0 = nowMs;
        if (info) for (var k in info) meta[k] = info[k];
        meta.startedAt = new Date().toISOString();
        meta.endedAt = null;
        delete meta.durationSec;
      },
      stop: function (nowMs) {
        if (t0 == null) return;
        meta.endedAt = new Date().toISOString();
        meta.durationSec = Math.round(stamp(nowMs) * 100) / 100;
        t0 = null;
      },
      isRecording: function () {
        return t0 != null;
      },
      note: function (ev, now, judged) {
        var n = SC.noteFromMidi(ev.midi, false);
        var d = { midi: ev.midi, name: SC.noteName(n), cents: Math.round(ev.cents) };
        var fp = SC.fretPositions(ev.midi, 15)[0];
        if (fp) {
          d.string = fp.string;
          d.fret = fp.fret;
        }
        if (judged) {
          d.result = judged.type;
          if (judged.index >= 0) d.target = judged.index;
          if (judged.type !== "stray") d.offsetMs = Math.round(judged.offset * 1000);
        }
        return log("note", now, d);
      },
      duration: function (done, now, classified, verdict) {
        var d = { midi: done.midi, ms: Math.round(done.ms) };
        if (classified) d.dur = classified.dur;
        if (verdict) d.verdict = verdict;
        return log("duration", now, d);
      },
      miss: function (index, now) {
        return log("miss", now, { target: index });
      },
      mark: function (text, now) {
        return log("mark", now, { text: String(text) });
      },
      events: function () {
        return events.slice();
      },
      meta: function () {
        return JSON.parse(JSON.stringify(meta));
      },
      toRawJSON: function () {
        return JSON.stringify({ meta: meta, events: events }, null, 2);
      },
      toObject: function () {
        var notes = [];
        var marks = [];
        var misses = [];
        var open = null;
        var c = { hits: 0, misses: 0, strays: 0, ok: 0, short: 0, long: 0 };
        var offSum = 0;
        var offN = 0;
        var centSum = 0;
        events.forEach(function (e) {
          if (e.type === "note") {
            var n = { t: e.t, name: e.name, midi: e.midi };
            if (e.string) n.position = { string: e.string, fret: e.fret };
            n.cents = e.cents;
            if (e.result) n.result = e.result;
            if (e.target != null) n.target = e.target;
            if (e.offsetMs != null) {
              n.offsetMs = e.offsetMs;
              offSum += e.offsetMs;
              offN++;
            }
            centSum += Math.abs(e.cents);
            if (e.result === "hit") c.hits++;
            if (e.result === "stray") c.strays++;
            notes.push(n);
            open = n;
          } else if (e.type === "duration") {
            if (open && open.midi === e.midi && !open.held) {
              open.held = { ms: e.ms };
              if (e.dur) open.held.dur = e.dur;
              if (e.verdict) {
                open.held.verdict = e.verdict;
                c[e.verdict]++;
              }
            }
          } else if (e.type === "miss") {
            c.misses++;
            misses.push({ t: e.t, target: e.target });
          } else if (e.type === "mark") {
            marks.push({ t: e.t, text: e.text });
          }
        });
        var scored = c.hits + c.misses;
        return {
          schema: "staff-lab.session/1",
          session: {
            title: meta.title,
            startedAt: meta.startedAt,
            endedAt: meta.endedAt,
            durationSec: meta.durationSec == null ? null : meta.durationSec,
            bpm: meta.bpm,
            meter: meta.meter,
            tuning: SC.STRINGS.slice()
              .reverse()
              .map(function (s) {
                return SC.noteName(SC.noteFromMidi(s.midi, false));
              }),
          },
          summary: {
            notes: notes.length,
            hits: c.hits,
            misses: c.misses,
            strays: c.strays,
            accuracy: scored ? Math.round((c.hits / scored) * 1000) / 1000 : null,
            avgOffsetMs: offN ? Math.round(offSum / offN) : null,
            avgAbsCents: notes.length ? Math.round((centSum / notes.length) * 10) / 10 : null,
            durations: { ok: c.ok, short: c.short, long: c.long },
          },
          marks: marks,
          notes: notes,
          misses: misses,
        };
      },
      toJSON: function (pretty) {
        return JSON.stringify(this.toObject(), null, pretty === false ? 0 : 2);
      },
      toCSV: function () {
        var cols = ["t", "type", "name", "midi", "string", "fret", "cents", "result", "target", "offsetMs", "ms", "dur", "verdict", "text"];
        var rows = [cols.join(",")];
        events.forEach(function (e) {
          rows.push(
            cols
              .map(function (c) {
                var v = e[c] == null ? "" : String(e[c]);
                return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
              })
              .join(",")
          );
        });
        return rows.join("\n");
      },
      toText: function () {
        var lines = [];
        lines.push("Staff Lab session: " + meta.title);
        if (meta.startedAt) lines.push("Started: " + meta.startedAt);
        if (meta.bpm) lines.push("Tempo: " + meta.bpm + " bpm" + (meta.meter ? ", " + meta.meter.join("/") : ""));
        if (meta.durationSec != null) lines.push("Length: " + meta.durationSec + " s");
        lines.push("");
        var hits = 0;
        var misses = 0;
        var strays = 0;
        var notes = 0;
        events.forEach(function (e) {
          var mm = Math.floor(e.t / 60);
          var ss = (e.t - mm * 60).toFixed(2);
          var time = (mm < 10 ? "0" : "") + mm + ":" + (Number(ss) < 10 ? "0" : "") + ss;
          if (e.type === "note") {
            notes++;
            if (e.result === "hit") hits++;
            if (e.result === "stray") strays++;
            var pos = e.string ? " (string " + e.string + ", fret " + e.fret + ")" : "";
            var tail = e.result ? " - " + e.result + (e.offsetMs != null ? ", " + (e.offsetMs >= 0 ? "+" : "") + e.offsetMs + " ms" : "") : "";
            lines.push(time + "  " + e.name + pos + ", " + (e.cents >= 0 ? "+" : "") + e.cents + " cents" + tail);
          } else if (e.type === "duration") {
            lines.push(time + "  held " + e.ms + " ms" + (e.dur ? " (~" + e.dur + ")" : "") + (e.verdict ? " - " + e.verdict : ""));
          } else if (e.type === "miss") {
            misses++;
            lines.push(time + "  missed note #" + e.target);
          } else if (e.type === "mark") {
            lines.push(time + "  -- " + e.text);
          }
        });
        lines.push("");
        lines.push("Notes played: " + notes + "  Hits: " + hits + "  Misses: " + misses + "  Strays: " + strays);
        return lines.join("\n");
      },
    };
  };
})();
