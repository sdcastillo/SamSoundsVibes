#!/usr/bin/env node
"use strict";

const fs = require("fs");
const path = require("path");
const core = require("../static/staff-core.js");
const theory = require("../static/practice-theory.js");

const catalogPath = path.join(__dirname, "..", "static", "practice", "tracks.json");
const riffsPath = path.join(__dirname, "..", "static", "practice", "riffs.json");
const basePath = path.join(__dirname, "base_progressions.json");
const baseRiffsPath = path.join(__dirname, "base_riffs.json");

const catalog = JSON.parse(fs.readFileSync(catalogPath, "utf8"));
const riffs = JSON.parse(fs.readFileSync(riffsPath, "utf8"));
const base = JSON.parse(fs.readFileSync(basePath, "utf8"));
const baseRiffs = JSON.parse(fs.readFileSync(baseRiffsPath, "utf8"));
const perBar = 4;

function splitTabBars(tab) {
  const parts = String(tab || "").split("|").map((s) => s.trim());
  return parts;
}

function midiFrom(letter, fret) {
  const p = core.parseTab(letter + fret + "q", 4);
  return p.notes[0].midi;
}

function fretForPc(stringLetter, targetPc, hintFret) {
  let best = hintFret;
  let bestDist = 99;
  for (let f = 0; f <= 15; f += 1) {
    const midi = midiFrom(stringLetter, f);
    if (midi % 12 !== targetPc) continue;
    const d = Math.abs(f - hintFret);
    if (d < bestDist) {
      bestDist = d;
      best = f;
    }
  }
  return best;
}

function chordTonePcs(chord) {
  return new Set(chord.intervals.map(function (iv) { return (chord.rootPc + iv) % 12; }));
}

function snapFret(letter, hint, allowedPcs) {
  let best = hint;
  let bestDist = 99;
  for (let f = 0; f <= 15; f += 1) {
    const midi = midiFrom(letter, f);
    if (!allowedPcs.has(midi % 12)) continue;
    const d = Math.abs(f - hint);
    if (d < bestDist) {
      bestDist = d;
      best = f;
    }
  }
  return best;
}

function shiftFret(letter, fret, delta) {
  const oldMidi = midiFrom(letter, fret);
  const newPc = (oldMidi % 12 + delta) % 12;
  return fretForPc(letter, newPc, fret);
}

function remapToken(token, oldChord, newChord, chordAllowed, scalePcs) {
  if (/^r/.test(token)) return token;
  const delta = (newChord.rootPc - oldChord.rootPc + 12) % 12;
  const m = token.match(/^([eBGDAe])(\d+)(.*)$/i);
  if (!m) return token;
  const letter = m[1];
  const primary = shiftFret(letter, Number(m[2]), delta);
  const primaryOut = chordAllowed ? snapFret(letter, primary, chordAllowed) : primary;
  const scaleSnap = scalePcs && scalePcs.size ? scalePcs : chordAllowed;
  let tail = m[3].replace(/([hpbs])(\d+)/gi, function (_x, tech, fretStr) {
    let f = shiftFret(letter, Number(fretStr), delta);
    if (scaleSnap) f = snapFret(letter, f, scaleSnap);
    const low = tech.toLowerCase();
    if (low === "b" && f <= primaryOut) f = primaryOut + Math.max(1, Number(fretStr) - Number(m[2]));
    if ((low === "h" || low === "s") && f === primaryOut) f = primaryOut + 1;
    if (low === "p" && f === primaryOut) f = Math.max(0, primaryOut - 1);
    return tech + String(f);
  });
  tail = tail.replace(/\/(\d+)/g, function (_x, fretStr) {
    let f = shiftFret(letter, Number(fretStr), delta);
    if (scaleSnap) f = snapFret(letter, f, scaleSnap);
    return "/" + String(f);
  });
  return letter + String(primaryOut) + tail;
}

function trackScalePcs(track) {
  const pcs = new Set();
  (track.scales || []).forEach(function (s) {
    theory.scalePitchClasses(s).forEach(function (pc) { pcs.add(pc); });
  });
  return pcs;
}

function expandPhrase(tab, oldProg, newProg, track) {
  const scalePcs = trackScalePcs(track);
  const bars = splitTabBars(tab);
  const oldLen = bars.length;
  function templateFor(symbol) {
    const idx = oldProg.indexOf(symbol);
    return idx >= 0 ? bars[idx] : null;
  }

  function mapBar(src, oldSym, newSym) {
    if (newSym === oldSym) return src;
    const tmpl = templateFor(newSym);
    if (tmpl) return tmpl;
    const oldChord = theory.parseChord(oldSym);
    const newChord = theory.parseChord(newSym);
    if (!oldChord || !newChord) return src;
    const allowed = new Set();
    chordTonePcs(newChord).forEach(function (pc) {
      if (scalePcs.has(pc)) allowed.add(pc);
    });
    return src
      .split(/\s+/)
      .filter(Boolean)
      .map(function (tok) {
        return remapToken(tok, oldChord, newChord, allowed.size ? allowed : null, scalePcs);
      })
      .join(" ");
  }

  const parsed = core.parseTab(bars.join(" | "), perBar);
  const vibeBars = new Set();
  parsed.notes.forEach(function (n) {
    if (core.tabTechniqueKinds(n).indexOf("vibrato") >= 0) vibeBars.add(n.bar);
  });

  const out = [];
  for (let b = 0; b < newProg.length; b += 1) {
    const oldBar = b % oldLen;
    out.push(mapBar(bars[oldBar], oldProg[oldBar], newProg[b]));
  }
  vibeBars.forEach(function (oldBar) {
    const sym = oldProg[oldBar];
    for (let b = 0; b < newProg.length; b += 1) {
      if (newProg[b] === sym) {
        out[b] = bars[oldBar];
        break;
      }
    }
  });
  return out.join(" | ");
}

catalog.tracks.forEach(function (track) {
  const entry = riffs.tracks[track.id];
  if (!entry) return;
  const oldProg = base[track.id].progression;
  const seed = baseRiffs.tracks[track.id];
  if (!seed) return;
  entry.phrases.forEach(function (phrase, idx) {
    const src = seed.phrases[idx];
    if (!src) return;
    phrase.tab = expandPhrase(src.tab, oldProg, track.progression, track);
  });
});

riffs.version = 2;
fs.writeFileSync(riffsPath, JSON.stringify(riffs, null, 2) + "\n");
console.log("expanded riffs for", catalog.tracks.length, "tracks");