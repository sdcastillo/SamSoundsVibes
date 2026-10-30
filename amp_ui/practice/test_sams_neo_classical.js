#!/usr/bin/env node
"use strict";

var assert = require("assert");
var path = require("path");
var studio = require(path.join(__dirname, "..", "static", "song-studio.js"));

studio.loadSongById("sams-neo-classical");
var data = studio.SONG_DATA;
assert.strictEqual(data.id, "sams-neo-classical");
assert.strictEqual(data.songType, "neo-classical");
assert.strictEqual(data.cycleBars, 12);
assert.strictEqual(data.bars, 60);
assert.strictEqual(data.bpm, 120);
assert.strictEqual(data.emptySolo.startBar, 24);
assert.strictEqual(data.emptySolo.endBar, 36);
assert.deepStrictEqual(data.emptySolo.muteParts, ["lead"]);

var summary = studio.validateSong();
assert.strictEqual(summary.rhythm.bars, 60);
assert.strictEqual(summary.lead.bars, 60);
assert.strictEqual(summary.bass.bars, 60);
assert.strictEqual(summary.drums.bars, 60);
assert.strictEqual(summary.vocals.bars, 60);
assert.ok(summary.drumHitCount > 200, "looped drum program covers the 60-bar form");

var leadBars = data.parts.lead.tab.split(" | ");
assert.strictEqual(leadBars.length, 60);
assert.ok(/b\d/.test(leadBars[3]), "theme lead uses bend technique");
assert.ok(/s\d/.test(leadBars[8]), "solo lead uses slide technique");
assert.ok(/b\d/.test(leadBars[15]), "second-pass lead still has the written theme");
for (var holeBar = 24; holeBar < 36; holeBar++) {
  assert.strictEqual(leadBars[holeBar], "rw", "lead bar " + (holeBar + 1) + " is the empty solo hole");
}
assert.ok(/s\d/.test(leadBars[44]), "recap pass still has the written shred");

var rhythmBars = data.parts.rhythm.tab.split(" | ");
assert.strictEqual(rhythmBars.length, 60);
assert.notStrictEqual(rhythmBars[24], "rw", "rhythm keeps looping through the solo hole");
assert.strictEqual(rhythmBars[0], rhythmBars[24], "solo-hole rhythm is the theme cycle, not silence");

var bassBars = data.parts.bass.tab.split(" | ");
assert.strictEqual(bassBars[0], bassBars[24], "bass keeps looping through the solo hole");

var leadNotes = studio.parsePartNotes("lead").notes;
var holeLead = leadNotes.filter(function (n) { return n.bar >= 24 && n.bar < 36; });
assert.ok(holeLead.length > 0, "empty solo hole has rest events");
assert.ok(holeLead.every(function (n) { return n.rest; }), "every lead event in the hole is a rest");

var yourSolo = data.sections.filter(function (s) { return s.id === "your-solo"; })[0];
assert.ok(yourSolo, "dedicated Your Solo section exists");
assert.strictEqual(yourSolo.startBar, 24);
assert.strictEqual(yourSolo.endBar, 36);
assert.strictEqual(yourSolo.emptyLead, true);

var full = data.sections.filter(function (s) { return s.id === "all"; })[0];
assert.strictEqual(full.startBar, 0);
assert.strictEqual(full.endBar, 60);

var fullSec = studio.songExportDurationSec(data, "all");
assert.ok(Math.abs(fullSec - 121.5) < 1e-9, "full mix is 60 bars at 120 BPM + 1.5s tail = 121.5s, got " + fullSec);
var holeSec = studio.songExportDurationSec(data, "your-solo");
assert.ok(Math.abs(holeSec - 25.5) < 1e-9, "Your Solo export is 12 bars + tail = 25.5s, got " + holeSec);
assert.ok(fullSec >= 120, "exported full mix is a complete ~2 minute song");

var mutes = studio.songMuteRanges(data, "lead");
assert.strictEqual(mutes.length, 1);
assert.strictEqual(mutes[0].startBar, 24);
assert.strictEqual(mutes[0].endBar, 36);
assert.strictEqual(studio.songMuteRanges(data, "rhythm").length, 0, "rhythm is not muted in the hole");

var cycleTake = { start_bar: 0, end_bar: 12, bpm: 120, count_in_beats: 4 };
var formBeats = 60 * 4;
var leadWins = studio.loopedTakeWindows(data, "lead", 0, formBeats, cycleTake, 26);
var rhythmWins = studio.loopedTakeWindows(data, "rhythm", 0, formBeats, cycleTake, 26);

function coveredBeats(wins) {
  return wins.reduce(function (sum, w) { return sum + (w.songToBeat - w.songFromBeat); }, 0);
}
function overlapsHole(wins) {
  return wins.some(function (w) { return w.songFromBeat < 144 && w.songToBeat > 96; });
}

assert.strictEqual(coveredBeats(leadWins), 48 * 4, "12-bar lead take tiles four written cycles (48 bars)");
assert.strictEqual(coveredBeats(rhythmWins), 48 * 5, "12-bar rhythm take tiles all five cycles");
assert.ok(!overlapsHole(leadWins), "looped lead take is silent in the empty solo hole");
assert.ok(overlapsHole(rhythmWins), "looped rhythm take continues through the empty solo hole");

var holeTake = { start_bar: 24, end_bar: 36, bpm: 120, count_in_beats: 4 };
var holeWins = studio.loopedTakeWindows(data, "lead", 0, formBeats, holeTake, 26);
assert.strictEqual(holeWins.length, 1, "a take recorded in Your Solo stays in that hole");
assert.strictEqual(holeWins[0].songFromBeat, 96);
assert.strictEqual(holeWins[0].songToBeat, 144);

var fullTake = { start_bar: 0, end_bar: 60, bpm: 120, count_in_beats: 4 };
var fullLead = studio.loopedTakeWindows(data, "lead", 0, formBeats, fullTake, 122);
assert.strictEqual(fullLead.length, 1);
assert.strictEqual(fullLead[0].songFromBeat, 0);
assert.strictEqual(fullLead[0].songToBeat, 240);

var pats = data.drumPatterns;
assert.deepStrictEqual(
  ["theme", "variation", "solo"].map(function (k) { return pats[k].name; }),
  ["Theme: Classical March", "Variation: Arpeggio Pulse", "Solo: Driving Ride"]
);
assert.strictEqual(data.drumProgram.barPatternKeys.length, 60);

assert.strictEqual(studio.playheadRowIndex(96, 0, 60), 6, "Full Song playhead row at Your Solo");
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true, playing: true }), true);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true, playing: false }), false);

console.log("sams-neo-classical: all checks passed");
