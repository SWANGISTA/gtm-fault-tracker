/* Leaflet maps for the Control Centre: the open-faults map and the small map on a fault page.
 * Tiles come from OpenStreetMap; marker colours: blue = open within SLA, red = overdue. */
(function () {
  "use strict";

  var TZANEEN = [-23.833, 30.163];
  var COLORS = { onTime: "#257de0", overdue: "#dc3c3d" };
  var TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  var ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

  function baseMap(el, options) {
    var map = L.map(el, options || {}).setView(TZANEEN, 11);
    L.tileLayer(TILES, { maxZoom: 19, attribution: ATTRIBUTION }).addTo(map);
    return map;
  }

  function textNode(text) {
    var span = document.createElement("span");
    span.textContent = text;  // Leaflet treats strings as HTML; an element is safe
    return span;
  }

  function popup(f) {
    var box = document.createElement("div");
    var link = document.createElement("a");
    link.href = f.url;
    link.textContent = f.ref;
    link.style.fontWeight = "600";
    var lines = [
      f.category + " · Ward " + f.ward,
      f.status_label + " · " + f.priority + " priority" + (f.overdue ? " · OVERDUE" : ""),
      "Assigned to " + (f.assigned || "nobody"),
    ];
    box.appendChild(link);
    lines.forEach(function (text) {
      var div = document.createElement("div");
      div.textContent = text;  // fault data is never inserted as HTML
      box.appendChild(div);
    });
    return box;
  }

  function faultsMap(el) {
    var map = baseMap(el);
    var layer = L.layerGroup().addTo(map);
    var form = document.getElementById("map-filters");
    var count = document.getElementById("map-count");
    var firstLoad = true;

    function load() {
      var params = new URLSearchParams(new FormData(form));
      el.style.opacity = 0.6;  // keep the previous markers while loading
      fetch(el.dataset.url + "?" + params.toString(), { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          layer.clearLayers();
          if (data.error) { count.textContent = data.error; return; }
          var bounds = [];
          data.faults.forEach(function (f) {
            var urgent = f.priority === "Urgent";
            L.circleMarker([f.lat, f.lng], {
              radius: urgent ? 9 : 7, weight: 2, color: "#ffffff", fillOpacity: 0.9,
              fillColor: f.overdue ? COLORS.overdue : COLORS.onTime,
            }).bindPopup(popup(f)).bindTooltip(textNode(f.ref + " · " + f.category)).addTo(layer);
            bounds.push([f.lat, f.lng]);
          });
          count.textContent = data.shown + " fault" + (data.shown === 1 ? "" : "s") + " on the map" +
            (data.total > data.shown ? " (first " + data.shown + " of " + data.total + ")" : "") + ".";
          if (bounds.length && firstLoad) map.fitBounds(bounds, { padding: [24, 24], maxZoom: 14 });
          firstLoad = false;
        })
        .catch(function () { count.textContent = "Could not load faults. Check your connection."; })
        .finally(function () { el.style.opacity = 1; });
    }

    form.addEventListener("change", load);
    form.addEventListener("submit", function (e) { e.preventDefault(); load(); });
    load();
  }

  function miniMap(el) {
    var lat = parseFloat(el.dataset.lat), lng = parseFloat(el.dataset.lng);
    var map = baseMap(el, { scrollWheelZoom: false });
    map.setView([lat, lng], 15);
    L.circleMarker([lat, lng], {
      radius: 9, weight: 2, color: "#ffffff", fillOpacity: 0.9,
      fillColor: el.dataset.overdue === "true" ? COLORS.overdue : COLORS.onTime,
    }).addTo(map);
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (!window.L) return;
    var full = document.getElementById("fault-map");
    if (full) faultsMap(full);
    document.querySelectorAll(".js-mini-map").forEach(miniMap);
  });
})();
