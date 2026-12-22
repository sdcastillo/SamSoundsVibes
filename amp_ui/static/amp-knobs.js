/* Amp knobs: turns every <input type="range"> in the amp into a matching rotary knob.
   The original input stays in the page (visually hidden), so app.js keeps reading and writing it.
   Drag up/down, scroll, or use the arrow keys. Shift = fine. Double-click resets. */
(function () {
  "use strict";
  var SKIP = { "practice-seek": 1 };
  var NO_READOUT = { "lab-bpm-range": 1 };
  var SVG = "http://www.w3.org/2000/svg";
  var SWEEP = 270, START = -135, C = 28, R = 20, TICKS = 11;
  var knobs = [];

  function polar(deg, r) {
    var a = ((deg - 90) * Math.PI) / 180;
    return [C + r * Math.cos(a), C + r * Math.sin(a)];
  }
  function arc(from, to) {
    var s = polar(from, R), e = polar(to, R);
    return "M" + s[0].toFixed(2) + " " + s[1].toFixed(2) + " A" + R + " " + R + " 0 " + (to - from > 180 ? 1 : 0) + " 1 " + e[0].toFixed(2) + " " + e[1].toFixed(2);
  }
  function el(name, attrs, parent) {
    var n = document.createElementNS(SVG, name);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function addDefs() {
    if (document.getElementById("knob-defs")) return;
    var svg = el("svg", { id: "knob-defs", width: 0, height: 0, "aria-hidden": "true", style: "position:absolute" }, document.body);
    var defs = el("defs", {}, svg);
    var g = el("linearGradient", { id: "knobGrad", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0", "stop-color": "#3a4157" }, g);
    el("stop", { offset: "0.55", "stop-color": "#1a1e2c" }, g);
    el("stop", { offset: "1", "stop-color": "#0d1019" }, g);
  }

  function build(input) {
    var min = parseFloat(input.min || 0), max = parseFloat(input.max || 100);
    var step = parseFloat(input.step) || 1;
    var dflt = parseFloat(input.defaultValue);
    var label = input.getAttribute("aria-label") || "";
    var ctl = input.closest(".control");
    if (!label && ctl) {
      var span = ctl.querySelector(".control-head span");
      if (span) label = span.textContent;
    }
    var wrap = document.createElement("div");
    wrap.className = "knob";
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "slider");
    wrap.setAttribute("aria-label", label || input.id);
    wrap.setAttribute("aria-valuemin", min);
    wrap.setAttribute("aria-valuemax", max);
    wrap.title = "Drag up/down, scroll, or arrow keys. Shift = fine. Double-click = reset.";

    var svg = el("svg", { viewBox: "0 0 56 56", width: 56, height: 56, "aria-hidden": "true" }, wrap);
    var ticks = [];
    for (var i = 0; i < TICKS; i++) {
      var ang = START + (SWEEP * i) / (TICKS - 1);
      var a = polar(ang, 24), b = polar(ang, i % 5 === 0 ? 28 : 26.5);
      ticks.push({ t: i / (TICKS - 1), node: el("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: "knob-mark", "stroke-width": i % 5 === 0 ? 1.8 : 1.2, "stroke-linecap": "round" }, svg) });
    }
    el("path", { d: arc(START, START + SWEEP), class: "knob-track", fill: "none", "stroke-width": 3, "stroke-linecap": "round" }, svg);
    var val = el("path", { class: "knob-value", fill: "none", "stroke-width": 3, "stroke-linecap": "round" }, svg);
    el("circle", { cx: C, cy: C, r: 14.5, class: "knob-cap" }, svg);
    el("circle", { cx: C, cy: C, r: 10, class: "knob-cap-inner" }, svg);
    var tick = el("line", { x1: C, y1: C - 4, x2: C, y2: C - 12.5, class: "knob-tick", "stroke-width": 2.6, "stroke-linecap": "round" }, svg);

    var readout = null;
    if (!ctl && !NO_READOUT[input.id]) {
      readout = document.createElement("output");
      readout.className = "knob-readout";
    }

    function snap(v) {
      v = Math.min(max, Math.max(min, v));
      var out = min + Math.round((v - min) / step) * step;
      var dec = (String(step).split(".")[1] || "").length;
      return parseFloat(out.toFixed(dec));
    }
    var state = { input: input, last: null };
    function draw() {
      var v = parseFloat(input.value);
      if (isNaN(v)) v = min;
      state.last = input.value;
      var t = max > min ? (v - min) / (max - min) : 0;
      var ang = START + SWEEP * t;
      tick.setAttribute("transform", "rotate(" + ang + " " + C + " " + C + ")");
      val.setAttribute("d", t <= 0.002 ? "" : arc(START, ang));
      ticks.forEach(function (k) { k.node.classList.toggle("on", k.t <= t + 1e-6 && t > 0.002); });
      var o = ctl && ctl.querySelector("output");
      wrap.setAttribute("aria-valuenow", v);
      wrap.setAttribute("aria-valuetext", o ? o.textContent : String(v));
      if (readout) readout.textContent = input.value;
      wrap.classList.toggle("is-off", t <= 0.002);
    }
    function set(v) {
      v = snap(v);
      if (String(v) === input.value) return;
      input.value = v;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      draw();
    }
    function commit() { input.dispatchEvent(new Event("change", { bubbles: true })); }

    var drag = null;
    wrap.addEventListener("pointerdown", function (e) {
      if (input.disabled) return;
      wrap.setPointerCapture(e.pointerId);
      drag = { y: e.clientY, x: e.clientX, v: parseFloat(input.value) || min };
      wrap.classList.add("is-active");
      input.dispatchEvent(new Event("pointerdown")); /* app.js freezes the octaver while touched */
      e.preventDefault();
      wrap.focus();
    });
    wrap.addEventListener("pointermove", function (e) {
      if (!drag) return;
      var fine = e.shiftKey ? 0.25 : 1;
      var dy = drag.y - e.clientY + (e.clientX - drag.x) * 0.5;
      set(drag.v + ((dy * fine) / 150) * (max - min));
    });
    function end() {
      if (!drag) return;
      drag = null;
      wrap.classList.remove("is-active");
      commit();
    }
    wrap.addEventListener("pointerup", end);
    wrap.addEventListener("pointercancel", end);
    wrap.addEventListener("wheel", function (e) {
      e.preventDefault();
      var amt = Math.max(step, ((max - min) / 50) * (e.shiftKey ? 0.25 : 1));
      set((parseFloat(input.value) || min) + (e.deltaY < 0 ? 1 : -1) * amt);
      commit();
    }, { passive: false });
    wrap.addEventListener("keydown", function (e) {
      var v = parseFloat(input.value) || min;
      var big = Math.max(step, (max - min) / 10);
      var k = e.key, nv = null;
      if (k === "ArrowUp" || k === "ArrowRight") nv = v + step;
      else if (k === "ArrowDown" || k === "ArrowLeft") nv = v - step;
      else if (k === "PageUp") nv = v + big;
      else if (k === "PageDown") nv = v - big;
      else if (k === "Home") nv = min;
      else if (k === "End") nv = max;
      if (nv == null) return;
      e.preventDefault();
      e.stopPropagation(); /* arrow keys also switch presets; keep them on the knob */
      set(nv);
      commit();
    });
    wrap.addEventListener("dblclick", function () {
      if (!isNaN(dflt)) { set(dflt); commit(); }
    });

    input.classList.add("knob-src");
    input.tabIndex = -1;
    input.parentNode.insertBefore(wrap, input);
    if (readout) input.parentNode.insertBefore(readout, input);
    if (ctl) {
      ctl.classList.add("knob-ctl");
      if (ctl.querySelector("select, button, p, label")) ctl.classList.add("knob-wide");
    }
    state.draw = draw;
    draw();
    knobs.push(state);
  }

  function init() {
    addDefs();
    Array.prototype.forEach.call(document.querySelectorAll('main input[type="range"]'), function (input) {
      if (input.hidden || SKIP[input.id] || input.dataset.knob === "off" || input.classList.contains("knob-src")) return;
      build(input);
    });
    setInterval(function () {
      for (var i = 0; i < knobs.length; i++) {
        if (knobs[i].last !== knobs[i].input.value) knobs[i].draw();
      }
    }, 100);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
