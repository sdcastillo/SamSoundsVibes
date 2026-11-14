#!/usr/bin/env node
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const theory = require("../static/practice-theory.js");

function eq(actual, expected, label) {
  assert.deepStrictEqual(actual, expected, label || "");
}

function pcsOf(notes) {
  return notes.map(function (name) {
    return theory.parseNote(name).pc;
  });
}

eq(theory.spellScale("A", [0, 3, 5, 7, 10]), ["A", "C", "D", "E", "G"], "A minor pentatonic");
eq(theory.spellScale("A", [0, 3, 5, 6, 7, 10]), ["A", "C", "D", "Eb", "E", "G"], "A blues");
eq(theory.spellScale("A", [0, 2, 3, 5, 7, 8, 10]), ["A", "B", "C", "D", "E", "F", "G"], "A natural minor");
eq(theory.spellScale("A", [0, 2, 3, 5, 7, 9, 10]), ["A", "B", "C", "D", "E", "F#", "G"], "A dorian");
eq(theory.spellScale("E", [0, 3, 5, 7, 10]), ["E", "G", "A", "B", "D"], "E minor pentatonic");
eq(theory.spellScale("E", [0, 2, 3, 5, 7, 8, 10]), ["E", "F#", "G", "A", "B", "C", "D"], "E natural minor");
eq(theory.spellScale("E", [0, 3, 5, 6, 7, 10]), ["E", "G", "A", "Bb", "B", "D"], "E blues");
eq(theory.spellScale("E", [0, 2, 3, 5, 7, 9, 10]), ["E", "F#", "G", "A", "B", "C#", "D"], "E dorian");
eq(theory.spellScale("G", [0, 2, 4, 5, 7, 9, 11]), ["G", "A", "B", "C", "D", "E", "F#"], "G major");
eq(theory.spellScale("G", [0, 2, 4, 7, 9]), ["G", "A", "B", "D", "E"], "G major pentatonic");
eq(theory.spellScale("E", [0, 3, 5, 7, 10]), ["E", "G", "A", "B", "D"], "relative minor pent of G");
eq(theory.spellScale("G", [0, 2, 4, 5, 7, 9, 10]), ["G", "A", "B", "C", "D", "E", "F"], "G mixolydian");
eq(theory.spellScale("D", [0, 2, 3, 5, 7, 9, 10]), ["D", "E", "F", "G", "A", "B", "C"], "D dorian");
eq(theory.spellScale("D", [0, 3, 5, 7, 10]), ["D", "F", "G", "A", "C"], "D minor pentatonic");
eq(theory.spellScale("D", [0, 3, 5, 6, 7, 10]), ["D", "F", "G", "Ab", "A", "C"], "D blues");
eq(theory.spellScale("D", [0, 2, 3, 5, 7, 8, 10]), ["D", "E", "F", "G", "A", "Bb", "C"], "D natural minor");
eq(theory.spellScale("Bb", [0, 2, 4, 5, 7, 9, 11]), ["Bb", "C", "D", "Eb", "F", "G", "A"], "Bb major");
eq(theory.spellScale("F#", [0, 2, 3, 5, 7, 8, 10]), ["F#", "G#", "A", "B", "C#", "D", "E"], "F# minor");
eq(theory.spellScale("Eb", [0, 2, 4, 5, 7, 9, 11]), ["Eb", "F", "G", "Ab", "Bb", "C", "D"], "Eb major");
eq(theory.spellScale("D", [0, 2, 4, 6, 7, 9, 11]), ["D", "E", "F#", "G#", "A", "B", "C#"], "D lydian");
eq(theory.spellScale("D", [0, 2, 3, 5, 7, 8, 11]), ["D", "E", "F", "G", "A", "Bb", "C#"], "D harmonic minor");
eq(theory.spellScale("G", [0, 2, 3, 4, 7, 9]), ["G", "A", "Bb", "B", "D", "E"], "G pentatonic plus flat 3");
eq(theory.spellScale("E", [0, 2, 4, 5, 7, 9, 10]), ["E", "F#", "G#", "A", "B", "C#", "D"], "E mixolydian");
eq(theory.parseChord("E5").intervals, [0, 7]);
eq(theory.assetBaseFromScript("http://127.0.0.1:8790/static/practice.js?v=practice3"), "http://127.0.0.1:8790/static/");
eq(theory.assetBaseFromScript("http://127.0.0.1:8790/static/practice.js?v=phone1"), "http://127.0.0.1:8790/static/");
eq(theory.assetBaseFromScript("https://host/amp/static/practice.js"), "https://host/amp/static/");
eq(theory.assetBaseFromScript(""), "/static/");

eq(theory.parseChord("Am7").intervals, [0, 3, 7, 10]);
eq(theory.spellScale("D", theory.parseChord("Dm7").intervals), ["D", "F", "A", "C"]);
eq(theory.spellScale("G", theory.parseChord("G7").intervals), ["G", "B", "D", "F"]);
eq(theory.spellScale("Bb", theory.parseChord("Bb").intervals), ["Bb", "D", "F"]);
eq(theory.spellScale("F#", theory.parseChord("F#m").intervals), ["F#", "A", "C#"]);
eq(theory.spellScale("E", theory.parseChord("Em").intervals), ["E", "G", "B"]);

function scaleFrom(root, intervals) {
  return { id: "s", name: root, root: root, intervals: intervals, notes: theory.spellScale(root, intervals) };
}

const aPent = scaleFrom("A", [0, 3, 5, 7, 10]);
const aMinor = scaleFrom("A", [0, 2, 3, 5, 7, 8, 10]);
const ePent = scaleFrom("E", [0, 3, 5, 7, 10]);
const eMinor = scaleFrom("E", [0, 2, 3, 5, 7, 8, 10]);
const gPent = scaleFrom("G", [0, 2, 4, 7, 9]);
const gMajor = scaleFrom("G", [0, 2, 4, 5, 7, 9, 11]);
const dPent = scaleFrom("D", [0, 3, 5, 7, 10]);
const dDorian = scaleFrom("D", [0, 2, 3, 5, 7, 9, 10]);

function names(report) {
  return report.inScale;
}

eq(names(theory.analyzeChord("Am7", aPent)), ["A", "C", "E", "G"]);
eq(theory.analyzeChord("Am7", aPent).missing, []);
eq(names(theory.analyzeChord("Dm7", aPent)), ["D", "A", "C"]);
eq(theory.analyzeChord("Dm7", aPent).missing, ["F"]);
eq(names(theory.analyzeChord("Em7", aPent)), ["E", "G", "D"]);
eq(theory.analyzeChord("Em7", aPent).missing, ["B"]);
eq(names(theory.analyzeChord("Dm7", aMinor)).sort(), ["A", "C", "D", "F"].sort());
eq(theory.analyzeChord("Em7", aMinor).missing, []);
eq(names(theory.analyzeChord("Em", ePent)), ["E", "G", "B"]);
eq(theory.analyzeChord("C", ePent).missing, ["C"]);
eq(names(theory.analyzeChord("C", eMinor)), ["C", "E", "G"]);
eq(theory.analyzeChord("D", ePent).missing, ["F#"]);
eq(theory.analyzeChord("D", eMinor).missing, []);
eq(names(theory.analyzeChord("G", gPent)), ["G", "B", "D"]);
eq(theory.analyzeChord("D", gPent).missing, ["F#"]);
eq(theory.analyzeChord("C", gPent).missing, ["C"]);
eq(theory.analyzeChord("D", gMajor).missing, []);
eq(theory.analyzeChord("C", gMajor).missing, []);
eq(names(theory.analyzeChord("G7", dDorian)), ["G", "B", "D", "F"]);
eq(theory.analyzeChord("G7", dPent).missing, ["B"]);
eq(theory.analyzeChord("Dm7", dDorian).missing, []);

["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"].forEach(function (tonic) {
  [ [0, 3, 5, 7, 10], [0, 2, 4, 7, 9] ].forEach(function (intervals) {
    const scale = scaleFrom(tonic, intervals);
    const boxes = theory.boxesForScale(scale);
    assert.strictEqual(boxes.length, 5, tonic + " box count");
    const rootPc = theory.parseNote(tonic).pc;
    const seenRootOnLowE = {};
    boxes.forEach(function (box) {
      assert.ok(box.end >= box.start, tonic + " box order");
      assert.ok(box.end - box.start <= 8, tonic + " box width");
      const notes = theory.notesOnFretboard(scale, box.start, box.end);
      notes.forEach(function (note) {
        assert.ok(scale.intervals.indexOf(note.interval) >= 0, "foreign note");
      });
      const roots = notes.filter(function (note) { return note.root; });
      assert.ok(roots.length >= 1, tonic + " " + intervals.join(",") + " box " + box.box + " has no root (" + box.start + "-" + box.end + ")");
      roots.forEach(function (note) {
        assert.strictEqual(note.pc, rootPc);
        if (note.string === "E") seenRootOnLowE[note.fret] = true;
      });
    });
  });
});

function readWavMono(file) {
  const buf = fs.readFileSync(file);
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  let offset = 12;
  let channels = 1;
  let rate = 44100;
  let bits = 16;
  let dataStart = 0;
  let dataBytes = 0;
  while (offset + 8 <= buf.length) {
    const id = buf.toString("ascii", offset, offset + 4);
    const size = view.getUint32(offset + 4, true);
    if (id === "fmt ") {
      channels = view.getUint16(offset + 10, true);
      rate = view.getUint32(offset + 12, true);
      bits = view.getUint16(offset + 22, true);
    } else if (id === "data") {
      dataStart = offset + 8;
      dataBytes = size;
      break;
    }
    offset += 8 + size + (size % 2);
  }
  assert.strictEqual(bits, 16);
  const frames = Math.floor(dataBytes / (channels * 2));
  const samples = new Float64Array(frames);
  for (let i = 0; i < frames; i += 1) {
    let sum = 0;
    for (let c = 0; c < channels; c += 1) {
      sum += view.getInt16(dataStart + (i * channels + c) * 2, true) / 32768;
    }
    samples[i] = sum / channels;
  }
  return { samples: samples, sr: rate, frames: frames, channels: channels };
}

function ffprobeAudio(file) {
  const out = execFileSync(
    "ffprobe",
    ["-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels,sample_rate,duration", "-of", "json", file],
    { encoding: "utf8" }
  );
  const data = JSON.parse(out);
  const stream = data.streams[0];
  return {
    sr: Number(stream.sample_rate),
    channels: Number(stream.channels),
    duration: Number(stream.duration),
    frames: Math.round(Number(stream.duration) * Number(stream.sample_rate)),
  };
}

const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, "../static/practice/tracks.json"), "utf8"));
const audioDir = path.join(__dirname, "../static/practice/audio");
const renderReportPath = path.join(audioDir, "render_report.json");
const renderReport = fs.existsSync(renderReportPath) ? JSON.parse(fs.readFileSync(renderReportPath, "utf8")) : { tracks: {} };

catalog.tracks.forEach(function (track) {
  const home = track.scales.filter(function (scale) { return scale.home; });
  assert.strictEqual(home.length, 1, track.id + " home scale");
  const homePcs = {};
  const root = theory.parseNote(home[0].root).pc;
  home[0].intervals.forEach(function (interval) {
    homePcs[(root + interval) % 12] = true;
  });
  track.progression.forEach(function (symbol) {
    const chord = theory.parseChord(symbol);
    assert.ok(chord, track.id + " chord " + symbol);
    chord.intervals.forEach(function (interval) {
      const pc = (chord.rootPc + (interval % 12)) % 12;
      assert.ok(homePcs[pc], track.id + " " + symbol + " tone outside home scale");
    });
  });
  track.scales.forEach(function (scale) {
    const spelled = theory.spellScale(scale.root, scale.intervals);
    eq(pcsOf(scale.notes), pcsOf(spelled), track.id + " " + scale.name + " spelling");
    eq(scale.notes, spelled, track.id + " " + scale.name + " note names");
  });
  const audioPath = path.join(audioDir, path.basename(track.file));
  assert.ok(fs.existsSync(audioPath), audioPath);
  const ext = path.extname(audioPath).toLowerCase();
  const legacy = track.feel === "house" || track.feel === "hard-rock" || track.feel === "strings" || track.feel === "bluegrass" || track.feel === "ambient";
  let peak;
  let rms;
  let duration;
  let channels;
  let sr;
  if (ext === ".mp3") {
    const probed = ffprobeAudio(audioPath);
    duration = probed.duration;
    channels = probed.channels;
    sr = probed.sr;
    const meta = renderReport.tracks[track.id] || {};
    peak = Number(meta.peak);
    rms = Number(meta.rms);
    assert.ok(peak > 0.2 && peak <= 1, track.id + " peak " + peak);
    assert.ok(rms > 0.02, track.id + " rms " + rms);
    assert.ok(fs.statSync(audioPath).size < 6000000, track.id + " mp3 size");
    assert.ok(channels >= 1 && channels <= 2, track.id + " channels");
    if (legacy) {
      assert.ok(sr === 22050 || sr === 44100, track.id + " rate");
    } else {
      assert.ok(sr >= 44100, track.id + " rate");
    }
  } else {
    const audio = readWavMono(audioPath);
    duration = audio.frames / audio.sr;
    channels = audio.channels;
    sr = audio.sr;
    if (legacy) {
      assert.strictEqual(audio.channels, 1, track.id + " channels");
      assert.strictEqual(audio.sr, 22050, track.id + " rate");
    }
    assert.ok(fs.statSync(audioPath).size < 6000000, track.id + " wav size");
    let peakLocal = 0;
    let sum = 0;
    for (let i = 0; i < audio.samples.length; i += 8) {
      const value = Math.abs(audio.samples[i]);
      if (value > peakLocal) peakLocal = value;
      sum += audio.samples[i] * audio.samples[i];
    }
    peak = peakLocal;
    rms = Math.sqrt(sum / (audio.samples.length / 8));
    assert.ok(peak > 0.2 && peak <= 1, track.id + " peak " + peak);
    assert.ok(rms > 0.02, track.id + " rms " + rms);
  }
  const expected = track.progression.length * 4 * 60 / track.bpm;
  const durTol = ext === ".mp3" ? 0.12 : 0.05;
  assert.ok(Math.abs(duration - expected) < durTol, track.id + " duration " + duration + " vs " + expected);
  assert.ok(duration >= 90, track.id + " min duration");
});

catalog.tracks.forEach(function (track) {
  const lessons = theory.resolveLessons(track, track.scales);
  assert.ok(lessons.length >= 1, track.id + " lessons");
  const ids = {};
  lessons.forEach(function (lesson) {
    assert.ok(lesson.steps.length, lesson.id);
    lesson.steps.forEach(function (step) {
      const key = lesson.id + ":" + step.id;
      assert.ok(!ids[key], "duplicate " + key);
      ids[key] = true;
      const scale = track.scales.filter(function (item) { return item.id === (step.scaleId || lesson.scaleId); })[0];
      assert.ok(scale, "missing scale for " + key);
      const allowed = {};
      theory.scalePitchClasses(scale).forEach(function (pc) { allowed[pc] = true; });
      const tab = step.tab || (step.notes ? theory.renderTab(step.notes) : null);
      if (tab) {
        theory.tabPitchClasses(tab).forEach(function (pc) {
          assert.ok(allowed[pc], key + " tab note outside " + scale.name);
        });
      }
      if (step.bend) {
        const from = theory.pitchClassAt(step.bend.string, step.bend.fret);
        const to = (from + step.bend.semitones) % 12;
        assert.ok(allowed[from], key + " bend source");
        assert.ok(allowed[to], key + " bend target");
      }
      if (step.box) {
        assert.ok(step.fretEnd >= step.fretStart, key + " frets");
        const roots = theory.notesOnFretboard(scale, step.fretStart, step.fretEnd).filter(function (note) {
          return note.root;
        });
        assert.ok(roots.length >= 1, key + " box has a root");
      }
    });
  });
});

const localScales = theory.suggestScales("F#", "minor");
eq(localScales[0].notes, ["F#", "A", "B", "C#", "E"]);
const localLessons = theory.buildLessons(localScales[0], ["F#m", "Bm", "C#m"]);
const lick = localLessons.filter(function (lesson) { return lesson.id === "lick"; })[0];
const lickPcs = theory.tabPitchClasses(theory.renderTab(lick.steps[0].notes));
const allowed = {};
theory.scalePitchClasses(localScales[0]).forEach(function (pc) { allowed[pc] = true; });
lickPcs.forEach(function (pc) { assert.ok(allowed[pc], "generated lick"); });
const bendLesson = localLessons.filter(function (lesson) { return lesson.id === "phrasing"; })[0];
const bendStep = bendLesson.steps.filter(function (step) { return step.bend; })[0];
assert.ok(bendStep, "generated bend");
assert.ok(allowed[theory.pitchClassAt(bendStep.bend.string, bendStep.bend.fret)]);

const byId = {};
catalog.tracks.forEach(function (track) { byId[track.id] = track; });
["a-dorian-house", "e-hard-rock", "d-string-score", "g-bluegrass", "d-lydian-ambient"].forEach(function (id) {
  assert.ok(byId[id], id);
  assert.ok(byId[id].genre, id + " genre");
  const lessons = theory.resolveLessons(byId[id], byId[id].scales);
  const kinds = lessons.map(function (lesson) { return lesson.kind; });
  ["boxes", "chord-tones", "tab", "tip"].forEach(function (kind) {
    assert.ok(kinds.indexOf(kind) >= 0, id + " missing " + kind);
  });
});

function scaleNamed(track, id) {
  return track.scales.filter(function (scale) { return scale.id === id; })[0];
}

const house = byId["a-dorian-house"];
eq(theory.analyzeChord("D", scaleNamed(house, "a-dorian")).missing, []);
eq(theory.analyzeChord("D", scaleNamed(house, "a-natural-minor")).missing, ["F#"]);
eq(theory.analyzeChord("Am7", scaleNamed(house, "a-minor-pentatonic")).missing, []);

const rock = byId["e-hard-rock"];
eq(theory.analyzeChord("E5", scaleNamed(rock, "e-mixolydian")).missing, []);
eq(theory.analyzeChord("D5", scaleNamed(rock, "e-minor-pentatonic")).missing, []);
eq(theory.analyzeChord("A5", scaleNamed(rock, "e-minor-pentatonic")).missing, []);
eq(theory.analyzeChord("E5", scaleNamed(rock, "e-blues")).missing, []);

const strings = byId["d-string-score"];
eq(theory.analyzeChord("A", scaleNamed(strings, "d-harmonic-minor")).missing, []);
eq(theory.analyzeChord("A", scaleNamed(strings, "d-natural-minor")).missing, ["C#"]);
eq(theory.analyzeChord("Gm", scaleNamed(strings, "d-minor-pentatonic")).missing, ["Bb"]);
eq(theory.analyzeChord("Bb", scaleNamed(strings, "d-harmonic-minor")).missing, []);

const grass = byId["g-bluegrass"];
eq(theory.analyzeChord("C", scaleNamed(grass, "g-major")).missing, []);
eq(theory.analyzeChord("D", scaleNamed(grass, "g-major")).missing, []);
eq(theory.analyzeChord("C", scaleNamed(grass, "g-major-pentatonic")).missing, ["C"]);
eq(theory.analyzeChord("D", scaleNamed(grass, "g-major-pentatonic")).missing, ["F#"]);
eq(theory.analyzeChord("D", scaleNamed(grass, "g-pent-b3")).missing, ["F#"]);
assert.ok(scaleNamed(grass, "g-major").notes.indexOf("Bb") < 0);

const ambient = byId["d-lydian-ambient"];
eq(theory.analyzeChord("E", scaleNamed(ambient, "d-lydian")).missing, []);
eq(theory.analyzeChord("F#m", scaleNamed(ambient, "d-lydian")).missing, []);
eq(theory.analyzeChord("E", scaleNamed(ambient, "d-major")).missing, ["G#"]);
eq(theory.analyzeChord("A", scaleNamed(ambient, "d-major-pentatonic")).missing, ["C#"]);
eq(theory.pitchClassAt("G", 11), theory.parseNote("F#").pc);
eq((theory.pitchClassAt("G", 11) + 2) % 12, theory.parseNote("G#").pc);

console.log("theory tests passed");
