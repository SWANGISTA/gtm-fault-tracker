/* Hover and keyboard tooltips for the server-drawn charts on the reports page.
 * Tooltips only add convenience: every value is also in the chart's table view. */
(function () {
  "use strict";

  var tip;

  function tooltip() {
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "chart-tooltip";
      tip.hidden = true;
      document.body.appendChild(tip);
    }
    return tip;
  }

  function show(value, label, x, y, keyColor) {
    var t = tooltip();
    t.replaceChildren();
    var strong = document.createElement("strong");
    strong.textContent = value;
    var line = document.createElement("span");
    if (keyColor) {
      var key = document.createElement("span");
      key.className = "key";
      key.style.background = keyColor;
      line.appendChild(key);
    }
    line.appendChild(document.createTextNode(label));
    t.append(strong, line);
    t.hidden = false;
    var w = t.offsetWidth, h = t.offsetHeight;
    var left = Math.min(window.innerWidth - w - 8, x + 12);
    var top = y - h - 12 < 8 ? y + 16 : y - h - 12;
    t.style.left = left + "px";
    t.style.top = top + "px";
  }

  function hide() { if (tip) tip.hidden = true; }

  // Bars and meters: each mark is its own hit target (pointer and keyboard).
  function markTooltips() {
    document.querySelectorAll("[data-tip]").forEach(function (mark) {
      mark.tabIndex = 0;
      var color = getComputedStyle(mark).backgroundColor;
      mark.addEventListener("pointermove", function (e) { show(mark.dataset.tip, mark.dataset.tipLabel, e.clientX, e.clientY, color); });
      mark.addEventListener("pointerleave", hide);
      mark.addEventListener("focus", function () {
        var r = mark.getBoundingClientRect();
        show(mark.dataset.tip, mark.dataset.tipLabel, r.right, r.top, color);
      });
      mark.addEventListener("blur", hide);
    });
  }

  // Line chart: a crosshair snaps to the nearest day; arrow keys step through days.
  function lineCharts() {
    document.querySelectorAll("svg[data-points]").forEach(function (svg) {
      var points = JSON.parse(document.getElementById(svg.dataset.points).textContent);
      if (!points.length) return;
      // On a phone the chart scrolls sideways: start at the newest days.
      var scroller = svg.closest(".chart-scroll");
      if (scroller) scroller.scrollLeft = scroller.scrollWidth;
      var cross = svg.querySelector(".crosshair"), dot = svg.querySelector(".hover-dot");
      var color = getComputedStyle(svg.querySelector(".series")).stroke;
      var index = points.length - 1;

      function place(i) {
        index = Math.max(0, Math.min(points.length - 1, i));
        var p = points[index];
        cross.setAttribute("x1", p.x); cross.setAttribute("x2", p.x);
        dot.setAttribute("cx", p.x); dot.setAttribute("cy", p.y);
        cross.style.display = dot.style.display = "";
        var m = svg.getScreenCTM();
        var pt = new DOMPoint(p.x, p.y).matrixTransform(m);
        show(p.n + (p.n === 1 ? " fault" : " faults"), p.label, pt.x, pt.y, color);
      }
      function clear() { cross.style.display = dot.style.display = "none"; hide(); }

      svg.addEventListener("pointermove", function (e) {
        var inv = svg.getScreenCTM().inverse();
        var x = new DOMPoint(e.clientX, e.clientY).matrixTransform(inv).x;
        var nearest = 0, best = Infinity;
        points.forEach(function (p, i) { var d = Math.abs(p.x - x); if (d < best) { best = d; nearest = i; } });
        place(nearest);
      });
      svg.addEventListener("pointerleave", clear);
      svg.addEventListener("focus", function () { place(index); });
      svg.addEventListener("blur", clear);
      svg.addEventListener("keydown", function (e) {
        if (e.key === "ArrowLeft") { place(index - 1); e.preventDefault(); }
        if (e.key === "ArrowRight") { place(index + 1); e.preventDefault(); }
      });
      clear();
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    markTooltips();
    lineCharts();
    window.addEventListener("scroll", hide, { passive: true });
  });
})();
