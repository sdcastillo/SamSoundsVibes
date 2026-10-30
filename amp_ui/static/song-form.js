/* Song Studio form helpers — expand a cycle to a longer form, compute export
   length, tile recorded takes across that form (with mute ranges), and map
   the playhead to a tab/notation row for auto-scroll.
   Browser: window.SongForm. Node: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SongForm = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var EXPORT_TAIL_SEC = 1.5;
  var REST_BAR_TAB = "rw";

  function songCycleBars(data) {
    data = data || {};
    return Number(data.cycleBars) || Number(data.bars) || 16;
  }

  function songFormBars(data) {
    data = data || {};
    return Number(data.bars) || songCycleBars(data);
  }

  function beatsPerBar(data) {
    var meter = (data && data.meter) || [4, 4];
    var top = Number(meter[0]) || 4;
    var bottom = Number(meter[1]) || 4;
    return top * (4 / bottom);
  }

  function songSectionById(data, sectionId) {
    data = data || {};
    var sections = data.sections || [];
    var i;
    if (sectionId) {
      for (i = 0; i < sections.length; i++) {
        if (sections[i].id === sectionId) return sections[i];
      }
    }
    for (i = 0; i < sections.length; i++) {
      if (sections[i].id === "all") return sections[i];
    }
    return sections[0] || { id: "all", startBar: 0, endBar: songFormBars(data) };
  }

  function songExportDurationSec(data, sectionId, tailSec) {
    data = data || {};
    var sec = songSectionById(data, sectionId || "all");
    var startBar = Number(sec.startBar) || 0;
    var endBar = sec.endBar != null ? Number(sec.endBar) : songFormBars(data);
    var bpm = Number(data.bpm) || 120;
    var spb = 60 / bpm;
    var tail = tailSec == null ? EXPORT_TAIL_SEC : Number(tailSec);
    return (endBar - startBar) * beatsPerBar(data) * spb + tail;
  }

  function songMuteRanges(data, partId) {
    data = data || {};
    var hole = data.emptySolo;
    if (!hole) return [];
    var mute = hole.muteParts || ["lead"];
    if (partId && mute.indexOf(partId) < 0) return [];
    var startBar = Number(hole.startBar) || 0;
    var endBar = Number(hole.endBar) || startBar;
    var bpb = beatsPerBar(data);
    return [{
      startBar: startBar,
      endBar: endBar,
      startBeat: startBar * bpb,
      endBeat: endBar * bpb
    }];
  }

  function subtractMutes(fromBeat, toBeat, mutes) {
    var pieces = [{ from: fromBeat, to: toBeat }];
    (mutes || []).forEach(function (m) {
      var m0 = m.startBeat != null ? Number(m.startBeat) : Number(m.startBar) * 4;
      var m1 = m.endBeat != null ? Number(m.endBeat) : Number(m.endBar) * 4;
      var next = [];
      pieces.forEach(function (p) {
        var a = p.from;
        var b = p.to;
        if (b <= m0 || a >= m1) {
          next.push(p);
          return;
        }
        if (a < m0) next.push({ from: a, to: Math.min(b, m0) });
        if (b > m1) next.push({ from: Math.max(a, m1), to: b });
      });
      pieces = next;
    });
    return pieces.filter(function (p) { return p.to - p.from > 1e-9; });
  }

  function takeBarRange(data, meta, bufDuration) {
    var cycle = songCycleBars(data);
    var startBar = Number(meta && meta.start_bar) || 0;
    var endBar = meta && meta.end_bar != null && meta.end_bar !== "" ? Number(meta.end_bar) : 0;
    if (!endBar) {
      if (bufDuration) {
        var bpm = Number((meta && meta.bpm) || (data && data.bpm)) || 120;
        var spb = 60 / bpm;
        var countIn = meta && meta.count_in_beats != null ? Number(meta.count_in_beats) : 4;
        var musicalSec = Math.max(0, Number(bufDuration) - countIn * spb);
        endBar = startBar + Math.max(1, Math.round(musicalSec / (spb * beatsPerBar(data))));
      } else {
        endBar = startBar + cycle;
      }
    }
    return { startBar: startBar, endBar: endBar };
  }

  function takeCoversHole(range, hole) {
    return !!(hole && range.startBar <= hole.startBar && range.endBar >= hole.endBar);
  }

  function shouldTileTake(data, range) {
    var cycle = songCycleBars(data);
    var form = songFormBars(data);
    var len = range.endBar - range.startBar;
    if (form <= cycle) return false;
    if (len >= form - 0.5) return false;
    return len <= cycle + 0.5;
  }

  function loopedTakeWindows(data, partId, startBeat, endBeat, meta, bufDuration) {
    data = data || {};
    var bpb = beatsPerBar(data);
    var cycle = songCycleBars(data);
    var cycleBeats = cycle * bpb;
    var formBeats = songFormBars(data) * bpb;
    var range = takeBarRange(data, meta || {}, bufDuration);
    var takeStart = range.startBar * bpb;
    var takeEnd = range.endBar * bpb;
    var takeLen = takeEnd - takeStart;
    var hole = data.emptySolo;
    var applyMute = !takeCoversHole(range, hole);
    var mutes = applyMute ? songMuteRanges(data, partId) : [];
    var windows = [];

    function addClipped(songFrom, songTo, takeOriginBeat, songOrigin) {
      subtractMutes(songFrom, songTo, mutes).forEach(function (p) {
        windows.push({
          songFromBeat: p.from,
          songToBeat: p.to,
          takeFromBeat: takeOriginBeat + (p.from - songOrigin)
        });
      });
    }

    if (takeLen <= 0 || endBeat <= startBeat) return windows;

    var holeOnly = hole && range.startBar === hole.startBar && range.endBar === hole.endBar;
    if (holeOnly || !shouldTileTake(data, range)) {
      addClipped(
        Math.max(startBeat, takeStart),
        Math.min(endBeat, takeEnd),
        takeStart,
        takeStart
      );
      return windows;
    }

    var phase = ((takeStart % cycleBeats) + cycleBeats) % cycleBeats;
    var k0 = Math.floor(startBeat / cycleBeats) - 1;
    var k1 = Math.ceil(endBeat / cycleBeats) + 1;
    var k;
    for (k = k0; k <= k1; k++) {
      var songFrom = k * cycleBeats + phase;
      var songTo = songFrom + takeLen;
      var from = Math.max(startBeat, songFrom);
      var to = Math.min(endBeat, songTo, formBeats);
      if (to <= from) continue;
      addClipped(from, to, takeStart, songFrom);
    }
    return windows;
  }

  function splitTabBars(tab) {
    return String(tab || "").split(/\s*\|\s*/).filter(function (bar, idx, arr) {
      return bar.length > 0 || idx < arr.length - 1;
    });
  }

  function tileArray(list, total) {
    var src = list || [];
    if (!src.length) return [];
    if (src.length >= total) return src.slice(0, total);
    var out = [];
    var i;
    for (i = 0; i < total; i++) out.push(src[i % src.length]);
    return out;
  }

  function tileTab(tab, totalBars) {
    var bars = splitTabBars(tab);
    if (!bars.length || bars.length === totalBars) return tab;
    return tileArray(bars, totalBars).join(" | ");
  }

  function restTabRange(tab, startBar, endBar) {
    var bars = splitTabBars(tab);
    var i;
    for (i = startBar; i < endBar && i < bars.length; i++) {
      bars[i] = REST_BAR_TAB;
    }
    return bars.join(" | ");
  }

  function ensureSongForm(data) {
    if (!data || data._formExpanded) return data;
    var cycle = Number(data.cycleBars) || 0;
    var form = Number(data.bars) || 0;
    if (!cycle || !form || form <= cycle) {
      data._formExpanded = true;
      return data;
    }
    var hole = data.emptySolo || null;
    var restParts = (hole && (hole.restParts || hole.muteParts)) || ["lead"];
    var parts = data.parts || {};
    Object.keys(parts).forEach(function (partId) {
      var part = parts[partId];
      if (!part || part.tab == null) return;
      part.tab = tileTab(part.tab, form);
      if (hole && restParts.indexOf(partId) >= 0) {
        part.tab = restTabRange(part.tab, hole.startBar, hole.endBar);
      }
    });
    if (data.chords && data.chords.length) {
      data.chords = tileArray(data.chords, form);
    }
    if (data.drumProgram && data.drumProgram.barPatternKeys && data.drumProgram.barPatternKeys.length) {
      data.drumProgram.barPatternKeys = tileArray(data.drumProgram.barPatternKeys, form);
    }
    var vocals = parts.vocals;
    if (vocals && vocals.lyricsByBar && vocals.lyricsByBar.length) {
      vocals.lyricsByBar = tileArray(vocals.lyricsByBar, form);
      if (hole) {
        var b;
        for (b = hole.startBar; b < hole.endBar && b < vocals.lyricsByBar.length; b++) {
          vocals.lyricsByBar[b] = [];
        }
      }
    }
    data._formExpanded = true;
    return data;
  }

  var SCORE_BARS_PER_ROW = 4;
  var STAFF_ROW_H = 118;
  var TAB_ROW_H = 146;

  function scoreBarsPerRow() {
    return SCORE_BARS_PER_ROW;
  }

  function playheadBarIndex(cursorBeat, beatsPerBarValue) {
    var bpb = beatsPerBarValue || 4;
    if (cursorBeat == null || !isFinite(Number(cursorBeat))) return -1;
    return Math.floor(Number(cursorBeat) / bpb);
  }

  function playheadRowIndex(cursorBeat, startBar, endBar, perRow, beatsPerBarValue) {
    perRow = perRow || SCORE_BARS_PER_ROW;
    var bar = playheadBarIndex(cursorBeat, beatsPerBarValue);
    if (bar < 0) return -1;
    startBar = Number(startBar) || 0;
    endBar = endBar == null ? startBar + 1 : Number(endBar);
    if (endBar <= startBar) return 0;
    var lastBar = endBar - 1;
    if (bar < startBar) bar = startBar;
    if (bar > lastBar) bar = lastBar;
    return Math.floor((bar - startBar) / perRow);
  }

  function scoreRowCount(startBar, endBar, perRow) {
    perRow = perRow || SCORE_BARS_PER_ROW;
    startBar = Number(startBar) || 0;
    endBar = endBar == null ? startBar : Number(endBar);
    return Math.max(1, Math.ceil(Math.max(0, endBar - startBar) / perRow));
  }

  function scoreScrollTopAt(rowTop, rowH, viewH, contentH, align) {
    rowTop = Number(rowTop) || 0;
    rowH = Number(rowH) || 0;
    viewH = Number(viewH) || 0;
    contentH = Number(contentH) || 0;
    if (align == null) align = 0.28;
    var slack = Math.max(0, viewH - rowH);
    var target = rowTop - slack * align;
    var max = Math.max(0, contentH - viewH);
    if (target < 0) return 0;
    if (target > max) return max;
    return target;
  }

  function scoreScrollTop(rowIndex, rowH, viewH, contentH, align) {
    return scoreScrollTopAt((Number(rowIndex) || 0) * (Number(rowH) || 0), rowH, viewH, contentH, align);
  }

  function playheadNeedsScroll(rowTop, rowBottom, viewTop, viewBottom, pad) {
    pad = pad == null ? 24 : Number(pad);
    if (rowTop < viewTop) return true;
    if (rowBottom > viewBottom) return true;
    if (viewTop > 0 && rowTop < viewTop + pad) return true;
    if (rowBottom > viewBottom - pad) return true;
    return false;
  }

  function shouldFollowPlayhead(opts) {
    opts = opts || {};
    if (!opts.follow) return false;
    if (opts.userPinned) return false;
    return !!(opts.playing || opts.midiPlaying);
  }

  return {
    EXPORT_TAIL_SEC: EXPORT_TAIL_SEC,
    REST_BAR_TAB: REST_BAR_TAB,
    SCORE_BARS_PER_ROW: SCORE_BARS_PER_ROW,
    STAFF_ROW_H: STAFF_ROW_H,
    TAB_ROW_H: TAB_ROW_H,
    songCycleBars: songCycleBars,
    songFormBars: songFormBars,
    beatsPerBar: beatsPerBar,
    songSectionById: songSectionById,
    songExportDurationSec: songExportDurationSec,
    songMuteRanges: songMuteRanges,
    subtractMutes: subtractMutes,
    takeBarRange: takeBarRange,
    loopedTakeWindows: loopedTakeWindows,
    ensureSongForm: ensureSongForm,
    tileTab: tileTab,
    restTabRange: restTabRange,
    scoreBarsPerRow: scoreBarsPerRow,
    playheadBarIndex: playheadBarIndex,
    playheadRowIndex: playheadRowIndex,
    scoreRowCount: scoreRowCount,
    scoreScrollTop: scoreScrollTop,
    scoreScrollTopAt: scoreScrollTopAt,
    playheadNeedsScroll: playheadNeedsScroll,
    shouldFollowPlayhead: shouldFollowPlayhead
  };
});
