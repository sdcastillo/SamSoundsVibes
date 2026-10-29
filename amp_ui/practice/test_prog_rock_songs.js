#!/usr/bin/env node
"use strict";

var assert = require("assert");
var path = require("path");
var catalog = require(path.join(__dirname, "..", "static", "song-catalog.js"));
var studio = require(path.join(__dirname, "..", "static", "song-studio.js"));

var listed = catalog.list().filter(function (entry) { return entry.songType === "prog rock"; });
assert.deepStrictEqual(
  listed.map(function (entry) { return entry.id; }),
  ["glass-observatory", "seven-gates"],
  "Song Studio lists both prog rock songs"
);

function syllables(words) {
  return words.join(" ").replace(/-/g, "");
}

function checkSong(id, expect) {
  studio.loadSongById(id);
  var data = studio.SONG_DATA;
  assert.strictEqual(data.id, id);
  assert.strictEqual(data.songType, "prog rock");
  assert.strictEqual(data.bars, 16);
  assert.strictEqual(data.chords.length, 16, id + " has one chord per bar");
  assert.strictEqual(data.bpm, expect.bpm);
  assert.strictEqual(data.key, expect.key);
  assert.ok(data.lede && data.lede.length > 40, id + " has a studio lede");

  var summary = studio.validateSong();
  ["rhythm", "lead", "bass", "drums", "vocals"].forEach(function (partId) {
    assert.strictEqual(summary[partId].bars, 16, id + " " + partId + " is 16 bars");
  });
  assert.strictEqual(data.parts.bass.octaveDown, true, id + " bass uses octave-down");
  assert.strictEqual(data.parts.rhythm.octaveDown, false);
  assert.strictEqual(data.parts.lead.octaveDown, false);
  assert.strictEqual(data.drumProgram.barPatternKeys.length, 16, id + " drum program covers every bar");

  var vocals = studio.parsePartNotes("vocals");
  var byBar = {};
  vocals.notes.forEach(function (n) {
    if (n.rest) return;
    (byBar[n.bar] = byBar[n.bar] || []).push(n);
  });
  data.parts.vocals.lyricsByBar.forEach(function (words, bar) {
    assert.strictEqual(byBar[bar].length, words.length, id + " vocal bar " + (bar + 1) + " has one syllable per note");
    byBar[bar].forEach(function (n, idx) {
      assert.strictEqual(n.lyric, words[idx], id + " lyric attaches to vocal note");
    });
  });

  var leadBars = data.parts.lead.tab.split(" | ");
  assert.ok(/b\d/.test(leadBars[expect.bendBar]), id + " solo uses a bend");
  assert.ok(/s\d/.test(leadBars[expect.slideBar]), id + " solo uses a slide");

  var rhythmBars = data.parts.rhythm.tab.split(" | ");
  assert.strictEqual(rhythmBars[0].split(" ").length, 8, id + " opens with an eighth-note riff");

  Object.keys(data.drumPatterns).forEach(function (key) {
    ["kick", "snare", "hihat", "crash", "ride"].forEach(function (row) {
      assert.strictEqual(data.drumPatterns[key].rows[row].length, 16, id + " " + key + " " + row);
    });
  });

  var playable = data.sections.filter(function (sec) { return sec.id !== "all"; });
  assert.strictEqual(playable[0].startBar, 0);
  assert.strictEqual(playable[playable.length - 1].endBar, 16);
  for (var i = 1; i < playable.length; i++) {
    assert.strictEqual(playable[i].startBar, playable[i - 1].endBar, id + " sections meet");
  }
  assert.deepStrictEqual(
    playable.map(function (sec) { return sec.endBar - sec.startBar; }),
    expect.phraseBars,
    id + " uses odd prog phrases"
  );

  assert.ok(summary.drumHitCount > 80, id + " drum timeline has hits");
  assert.ok(syllables(data.parts.vocals.lyricsByBar[0]).length > 0);
}

checkSong("glass-observatory", {
  bpm: 104,
  key: "D Dorian",
  bendBar: 10,
  slideBar: 11,
  phraseBars: [5, 5, 6]
});

checkSong("seven-gates", {
  bpm: 128,
  key: "E Mixolydian",
  bendBar: 12,
  slideBar: 13,
  phraseBars: [7, 5, 4]
});

var ids = catalog.list().map(function (entry) { return entry.id; });
assert.ok(ids.indexOf("sunrise-redline") === 0, "existing songs stay in the catalog");
assert.ok(ids.indexOf("sams-neo-classical") >= 0, "neo-classical stays in the catalog");

console.log("prog rock songs: all checks passed");
