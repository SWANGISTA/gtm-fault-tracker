/* GTM Fault Tracker: small progressive enhancements. Every page also works without JavaScript. */
(function () {
  "use strict";

  // Village list: show only villages in the chosen ward.
  function linkWardAndVillage() {
    var ward = document.getElementById("id_ward");
    var village = document.getElementById("id_village");
    if (!ward || !village) return;
    var options = Array.prototype.slice.call(village.options);
    function filter() {
      options.forEach(function (opt) {
        var match = !opt.dataset.ward || opt.dataset.ward === ward.value;
        opt.hidden = !match;
        opt.disabled = !match;
        if (!match && opt.selected) village.value = "";
      });
    }
    ward.addEventListener("change", filter);
    filter();
  }

  // "Use my location" fills the hidden latitude and longitude fields.
  function locationButton() {
    var btn = document.getElementById("use-location");
    if (!btn) return;
    if (!("geolocation" in navigator)) { btn.hidden = true; return; }
    var status = document.getElementById("location-status");
    btn.addEventListener("click", function () {
      status.textContent = "Finding your location…";
      navigator.geolocation.getCurrentPosition(function (pos) {
        document.getElementById("id_latitude").value = pos.coords.latitude.toFixed(6);
        document.getElementById("id_longitude").value = pos.coords.longitude.toFixed(6);
        status.textContent = "Location added (accurate to about " + Math.round(pos.coords.accuracy) + " m).";
      }, function () {
        status.textContent = "Couldn't get your location. Please describe the address instead.";
      }, { enableHighAccuracy: true, timeout: 15000 });
    });
  }

  // Shrink photos in the browser before upload, to save mobile data.
  var MAX_SIDE = 1600, QUALITY = 0.8;

  function shrink(file) {
    return new Promise(function (resolve) {
      if (!/^image\//.test(file.type) || !window.createImageBitmap) return resolve(file);
      createImageBitmap(file).then(function (img) {
        var scale = Math.min(1, MAX_SIDE / Math.max(img.width, img.height));
        var canvas = document.createElement("canvas");
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(function (blob) {
          if (!blob || blob.size >= file.size) return resolve(file);
          var name = file.name.replace(/\.[^.]+$/, "") + ".jpg";
          resolve(new File([blob], name, { type: "image/jpeg", lastModified: Date.now() }));
        }, "image/jpeg", QUALITY);
      }).catch(function () { resolve(file); });
    });
  }

  function compressInputs() {
    var inputs = document.querySelectorAll('input[type=file][data-compress]');
    Array.prototype.forEach.call(inputs, function (input) {
      if (!window.DataTransfer) return;
      var status = document.createElement("div");
      status.className = "photo-status";
      input.insertAdjacentElement("afterend", status);
      var submit = input.form && input.form.querySelector("[type=submit]");
      input.addEventListener("change", function () {
        if (input.dataset.busy || !input.files.length) { status.textContent = ""; return; }
        var files = Array.prototype.slice.call(input.files);
        var before = files.reduce(function (n, f) { return n + f.size; }, 0);
        input.dataset.busy = "1";
        if (submit) submit.disabled = true;
        status.textContent = "Preparing " + files.length + " photo(s)…";
        Promise.all(files.map(shrink)).then(function (small) {
          var dt = new DataTransfer();
          small.forEach(function (f) { dt.items.add(f); });
          input.files = dt.files;
          var after = small.reduce(function (n, f) { return n + f.size; }, 0);
          status.textContent = small.length + " photo(s) ready, " + kb(after) +
            (after < before ? " (was " + kb(before) + ")" : "") + ".";
        }).finally(function () {
          delete input.dataset.busy;
          if (submit) submit.disabled = false;
        });
      });
    });
  }

  function kb(bytes) {
    return bytes > 1048576 ? (bytes / 1048576).toFixed(1) + " MB" : Math.round(bytes / 1024) + " KB";
  }

  // Buttons with data-confirm ask first.
  function confirmButtons() {
    document.addEventListener("click", function (e) {
      var el = e.target.closest("[data-confirm]");
      if (el && !window.confirm(el.dataset.confirm)) e.preventDefault();
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    linkWardAndVillage();
    locationButton();
    compressInputs();
    confirmButtons();
  });
})();
