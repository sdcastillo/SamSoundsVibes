#!/usr/bin/env node
"use strict";

var assert = require("assert");
var path = require("path");
var studio = require(path.join(__dirname, "..", "static", "song-studio.js"));
var SongForm = studio.SongForm;

assert.ok(SongForm, "SongForm is loaded with Song Studio");
assert.strictEqual(typeof SongForm.playheadRowIndex, "function");
assert.strictEqual(typeof studio.shouldFollowPlayhead, "function");

/* Follow only while something is actually playing, and never when the
   player unchecks Follow playhead or scrolls the tab away. */
assert.strictEqual(studio.shouldFollowPlayhead({}), false);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true }), false);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true, playing: false }), false);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: false, playing: true }), false);
assert.strictEqual(studio.shouldFollowPlayhead({
  follow: true, playing: true, userPinned: true
}), false);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true, playing: true }), true);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true, midiPlaying: true }), true);

/* Scroll math: keep the current row in view, clamp to the content. */
assert.strictEqual(studio.scoreScrollTop(0, 146, 420, 2200, 0.28), 0);
assert.ok(studio.scoreScrollTop(6, 146, 420, 2200, 0.28) > 600);
assert.ok(studio.scoreScrollTop(6, 146, 420, 2200, 0.28) < 6 * 146);
assert.strictEqual(studio.scoreScrollTop(20, 146, 420, 800, 0.28), 800 - 420);
assert.strictEqual(SongForm.playheadNeedsScroll(10, 150, 0, 420, 24), false, "first row already in view");
assert.strictEqual(SongForm.playheadNeedsScroll(500, 640, 0, 420, 24), true, "row below the viewport");
assert.strictEqual(SongForm.playheadNeedsScroll(10, 150, 200, 620, 24), true, "row above the viewport");

/* Sunrise Redline: 16 bars, 4 bars per row. Catalog default. */
assert.strictEqual(studio.SONG_DATA.id, "sunrise-redline");
assert.strictEqual(studio.SONG_DATA.bars, 16);
assert.strictEqual(studio.playheadRowIndex(0, 0, 16), 0);
assert.strictEqual(studio.playheadRowIndex(15.9, 0, 16), 0);
assert.strictEqual(studio.playheadRowIndex(16, 0, 16), 1);
assert.strictEqual(studio.playheadRowIndex(48, 0, 16), 3);
assert.strictEqual(studio.playheadRowIndex(60, 0, 16), 3);
assert.strictEqual(studio.playheadRowIndex(63.9, 0, 16), 3);

/* Sam's Neo-Classical 60-bar form, including the empty Your Solo hole. */
studio.loadSongById("sams-neo-classical");
var neo = studio.SONG_DATA;
assert.strictEqual(neo.bars, 60);
assert.strictEqual(neo.emptySolo.startBar, 24);
assert.strictEqual(neo.emptySolo.endBar, 36);
assert.strictEqual(SongForm.scoreRowCount(0, 60), 15);

assert.strictEqual(studio.playheadRowIndex(0, 0, 60), 0);
assert.strictEqual(studio.playheadRowIndex(16, 0, 60), 1);
assert.strictEqual(studio.playheadBarIndex(96), 24);
assert.strictEqual(studio.playheadRowIndex(96, 0, 60), 6, "Your Solo (bar 25) is row 6 of Full Song");
assert.strictEqual(studio.playheadRowIndex(140, 0, 60), 8, "last hole bar still has a row");
assert.strictEqual(studio.playheadRowIndex(236, 0, 60), 14);
assert.strictEqual(studio.playheadRowIndex(239.9, 0, 60), 14);

var hole = neo.sections.filter(function (s) { return s.id === "your-solo"; })[0];
assert.strictEqual(studio.playheadRowIndex(96, hole.startBar, hole.endBar), 0);
assert.strictEqual(studio.playheadRowIndex(112, hole.startBar, hole.endBar), 1);
assert.strictEqual(studio.playheadRowIndex(140, hole.startBar, hole.endBar), 2);

var leadHole = studio.parsePartNotes("lead").notes.filter(function (n) {
  return n.bar >= 24 && n.bar < 36;
});
assert.ok(leadHole.every(function (n) { return n.rest; }), "lead is empty in the hole");
assert.ok(studio.playheadRowIndex(100, 0, 60) >= 6, "scroll still advances through empty lead bars");

assert.strictEqual(studio.playheadRowIndex(null, 0, 60), -1);
assert.strictEqual(studio.shouldFollowPlayhead({ follow: true, playing: false, midiPlaying: false }), false);

console.log("song-studio-autoscroll: all checks passed");
