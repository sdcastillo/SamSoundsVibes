/* Dial knobs for the amp controls.
 *
 * Every visible <input type="range"> inside #rig-panels gets an SVG dial.
 * The original slider stays in the page (visually hidden), so app.js keeps
 * reading and writing its value and listening for its "input" event.
 *
 * Load with knobs.css. If song-catalog.js is not what loads this for you, add
 * these to index.html instead:
 *   <link rel="stylesheet" href="static/knobs.css">
 *   <script src="static/knobs.js"></script>
 *
 * Drag up/down (Shift = fine), mouse wheel, arrow keys, Home/End,
 * double-click to reset to the slider's default.
 */
(function () {
  "use strict";

  var START = -135;
  var SWEEP = 270;
  var NS = "http://www.w3.org/2000/svg";
  var nativeValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");

  function polar(radius, degrees) {
    var a = (degrees * Math.PI) / 180;
    return [50 + radius * Math.sin(a), 50 - radius * Math.cos(a)];
  }

  function arcPath(radius, from, to) {
    if (to - from < 0.5) return "";
    var s = polar(radius, from);
    var e = polar(radius, to);
    var large = to - from > 180 ? 1 : 0;
    return "M" + s[0].toFixed(2) + " " + s[1].toFixed(2) +
      " A" + radius + " " + radius + " 0 " + large + " 1 " +
      e[0].toFixed(2) + " " + e[1].toFixed(2);
  }

  function el(tag, attrs, cls) {
    var node = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (cls) node.setAttribute("class", cls);
    return node;
  }

  function decimals(step) {
    var s = String(step);
    var i = s.indexOf(".");
    return i < 0 ? 0 : s.length - i - 1;
  }

  function build(input) {
    if (input.dataset.knob) return;
    var control = input.closest(".control");
    if (!control) return;
    input.dataset.knob = "1";

    var min = parseFloat(input.min);
    var max = parseFloat(input.max);
    var step = parseFloat(input.step);
    if (isNaN(min)) min = 0;
    if (isNaN(max)) max = 100;
    if (isNaN(step) || step <= 0) step = 1;
    var fallback = parseFloat(input.defaultValue);
    if (isNaN(fallback)) fallback = min;

    var head = control.querySelector(".control-head");
    var labelNode = head && head.querySelector("span");
    var label = labelNode ? labelNode.textContent : input.id;
    var output = control.querySelector("output");

    var wrap = document.createElement("div");
    wrap.className = "knob-wrap";
    var knob = document.createElement("div");
    knob.className = "knob";
    knob.tabIndex = 0;
    knob.setAttribute("role", "slider");
    knob.setAttribute("aria-label", label);
    knob.setAttribute("aria-valuemin", String(min));
    knob.setAttribute("aria-valuemax", String(max));

    var svg = el("svg", { viewBox: "0 0 100 100", "aria-hidden": "true" });
    svg.appendChild(el("path", { d: arcPath(40, START, START + SWEEP) }, "k-track"));
    var valueArc = el("path", { d: "" }, "k-value");
    svg.appendChild(valueArc);
    for (var t = 0; t <= 10; t++) {
      var deg = START + (SWEEP * t) / 10;
      var p1 = polar(46, deg);
      var p2 = polar(t % 5 === 0 ? 49.5 : 48, deg);
      svg.appendChild(el("line", { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1] }, "k-tick"));
    }
    svg.appendChild(el("circle", { cx: 50, cy: 50, r: 31 }, "k-body"));
    svg.appendChild(el("circle", { cx: 50, cy: 50, r: 22 }, "k-cap"));
    var indicator = el("line", { x1: 50, y1: 33, x2: 50, y2: 20 }, "k-ind");
    svg.appendChild(indicator);
    knob.appendChild(svg);
    wrap.appendChild(knob);

    function current() {
      var v = parseFloat(nativeValue.get.call(input));
      return isNaN(v) ? min : v;
    }

    function update() {
      var v = current();
      var frac = max > min ? Math.min(1, Math.max(0, (v - min) / (max - min))) : 0;
      var angle = START + SWEEP * frac;
      valueArc.setAttribute("d", arcPath(40, START, angle));
      indicator.setAttribute("transform", "rotate(" + angle.toFixed(2) + " 50 50)");
      knob.setAttribute("aria-valuenow", String(v));
      knob.setAttribute("aria-valuetext", output ? output.textContent : String(v));
      knob.classList.toggle("is-min", frac <= 0.001);
    }

    function commit(next) {
      next = Math.min(max, Math.max(min, next));
      next = Math.round((next - min) / step) * step + min;
      next = Math.min(max, Math.max(min, next));
      next = Number(next.toFixed(decimals(step) + 1));
      if (next === current()) return;
      nativeValue.set.call(input, String(next));
      update();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }

    // app.js sets slider.value from server status; keep the dial in step with it.
    Object.defineProperty(input, "value", {
      configurable: true,
      get: function () { return nativeValue.get.call(input); },
      set: function (v) { nativeValue.set.call(input, v); update(); }
    });

    var dragging = false;
    var startY = 0;
    var startValue = 0;

    knob.addEventListener("pointerdown", function (event) {
      if (event.pointerType === "mouse" && event.button !== 0) return;
      dragging = true;
      startY = event.clientY;
      startValue = current();
      try { knob.setPointerCapture(event.pointerId); } catch (e) {}
      knob.classList.add("is-active");
      knob.focus();
      event.preventDefault();
    });
    knob.addEventListener("pointermove", function (event) {
      if (!dragging) return;
      var travel = event.shiftKey ? 900 : 180;
      commit(startValue + ((startY - event.clientY) / travel) * (max - min));
      event.preventDefault();
    });
    function release(event) {
      if (!dragging) return;
      dragging = false;
      try { knob.releasePointerCapture(event.pointerId); } catch (e) {}
      knob.classList.remove("is-active");
    }
    knob.addEventListener("pointerup", release);
    knob.addEventListener("pointercancel", release);

    knob.addEventListener("wheel", function (event) {
      event.preventDefault();
      var unit = event.shiftKey ? step : Math.max(step, (max - min) / 50);
      commit(current() + (event.deltaY < 0 ? unit : -unit));
    }, { passive: false });

    knob.addEventListener("keydown", function (event) {
      var big = (max - min) / 10;
      var handled = true;
      if (event.key === "ArrowUp" || event.key === "ArrowRight") commit(current() + (event.shiftKey ? big : step));
      else if (event.key === "ArrowDown" || event.key === "ArrowLeft") commit(current() - (event.shiftKey ? big : step));
      else if (event.key === "PageUp") commit(current() + big);
      else if (event.key === "PageDown") commit(current() - big);
      else if (event.key === "Home") commit(min);
      else if (event.key === "End") commit(max);
      else handled = false;
      if (handled) {
        event.preventDefault();
        // The page has global Left/Right shortcuts for presets; keep them out of the dial.
        event.stopPropagation();
      }
    });

    knob.addEventListener("dblclick", function () { commit(fallback); });

    var others = Array.prototype.filter.call(control.children, function (child) {
      return child !== head && child !== input && !child.hidden;
    });
    control.insertBefore(wrap, control.firstChild);
    control.classList.add("has-knob");
    if (others.length) control.classList.add("knob-wide");
    input.classList.add("knob-source");
    input.tabIndex = -1;
    input.setAttribute("aria-hidden", "true");
    var card = control.closest(".tone-card, .play-strip");
    if (card) card.classList.add("has-knobs");

    // Keep the dial's spoken value fresh when app.js rewrites the readout text.
    if (output && window.MutationObserver) {
      new MutationObserver(update).observe(output, { childList: true, characterData: true, subtree: true });
    }
    update();
  }

  function init() {
    var scope = document.querySelector("#rig-panels") || document;
    scope.querySelectorAll(".control input[type=\"range\"]:not([hidden])").forEach(build);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
