/* GTM Field: offline queue for job updates.
 *
 * Every update a technician saves goes into this queue (IndexedDB) first, then is sent.
 * With signal it is sent at once; without, it waits and is sent when the connection
 * returns: on the "online" event, when the app opens, from the "Send now" button, or by
 * the service worker's Background Sync. Each update carries a unique client_ref, so the
 * server never applies the same update twice.
 *
 * The first part works in pages and in the service worker; the UI part runs in pages only.
 */
(function (root) {
  "use strict";

  var DB_NAME = "gtm-field", STORE = "queue", SYNC_TAG = "gtm-field-queue";

  function openDb() {
    return new Promise(function (resolve, reject) {
      var req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = function () { req.result.createObjectStore(STORE, { keyPath: "id" }); };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }

  function withStore(mode, work) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, mode);
        var request = work(tx.objectStore(STORE));
        tx.oncomplete = function () { db.close(); resolve(request ? request.result : undefined); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }

  function newId() {
    if (root.crypto && root.crypto.randomUUID) return root.crypto.randomUUID();
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
  }

  var Queue = {
    SYNC_TAG: SYNC_TAG,
    newId: newId,
    all: function () {
      return withStore("readonly", function (s) { return s.getAll(); }).then(function (items) {
        return (items || []).sort(function (a, b) { return a.savedAt < b.savedAt ? -1 : 1; });
      });
    },
    put: function (item) { return withStore("readwrite", function (s) { return s.put(item); }); },
    remove: function (id) { return withStore("readwrite", function (s) { return s.delete(id); }); },

    /* Send one item. Resolves with the server's JSON on success. Rejects with
     * {retry: true} to try again later, or {retry: false, error} if the server refused it. */
    send: function (item, csrfToken, immediate) {
      var body = new FormData();
      item.fields.forEach(function (pair) { body.append(pair[0], pair[1]); });
      item.files.forEach(function (f) { body.append(f.field, f.blob, f.filename); });
      body.append("client_ref", item.id);
      body.append("saved_at", item.savedAt);
      if (immediate) body.append("immediate", "1");
      return fetch(item.url, {
        method: "POST", body: body, credentials: "same-origin",
        headers: { "X-CSRFToken": csrfToken || item.csrf || "" },
      }).then(function (response) {
        var isJson = (response.headers.get("Content-Type") || "").indexOf("application/json") === 0;
        if (!isJson) throw { retry: true, error: "The server did not answer properly. We will try again." };
        return response.json().then(function (data) {
          if (response.ok) return data;
          if (response.status === 401) throw { retry: true, needsLogin: true, error: data.error };
          throw { retry: false, error: data.error || "The server refused this update." };
        });
      }, function () {
        throw { retry: true, error: "No connection." };
      });
    },

    /* Send every waiting item for this user, oldest first. Stops at the first item that must
     * wait (no signal, logged out), so updates for a job keep their order. */
    flush: function (user, csrfToken) {
      var result = { sent: 0, failed: 0, waiting: 0, needsLogin: false };
      return Queue.all().then(function (items) {
        // Pages pass the logged-in user; the service worker passes none and sends everything
        // (the server only accepts updates for the logged-in technician's own jobs).
        var mine = items.filter(function (i) { return (!user || i.user === user) && i.state !== "failed"; });
        return mine.reduce(function (chain, item, index) {
          return chain.then(function (stop) {
            if (stop) { result.waiting++; return true; }
            return Queue.send(item, csrfToken).then(function () {
              result.sent++;
              return Queue.remove(item.id).then(function () { return false; });
            }, function (problem) {
              if (problem && problem.retry) {
                result.waiting++;
                result.needsLogin = result.needsLogin || !!problem.needsLogin;
                return true;
              }
              result.failed++;
              item.state = "failed";
              item.error = problem && problem.error;
              return Queue.put(item).then(function () { return false; });
            });
          });
        }, Promise.resolve(false));
      }).then(function () { return result; });
    },
  };

  root.GTMQueue = Queue;

  if (typeof document === "undefined") return;  // service worker: core only

  // ---------------------------------------------------------------- page UI

  var body = document.body;
  var user = body.dataset.user;

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function requestBackgroundSync() {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.ready.then(function (reg) {
      if (reg.sync) reg.sync.register(SYNC_TAG).catch(function () {});
    });
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text) node.textContent = text;  // queued text is user input: never innerHTML
    return node;
  }

  function render() {
    return Queue.all().then(function (items) {
      var mine = items.filter(function (i) { return i.user === user; });
      var waiting = mine.filter(function (i) { return i.state !== "failed"; });
      var failed = mine.filter(function (i) { return i.state === "failed"; });
      var banner = document.getElementById("queue-banner");
      if (banner) {
        banner.replaceChildren();
        banner.hidden = !mine.length;
        if (waiting.length) {
          var row = el("div", "row between");
          row.appendChild(el("span", "", waiting.length + " update" + (waiting.length > 1 ? "s" : "") +
            " saved on this phone, waiting to send."));
          var btn = el("button", "btn secondary", "Send now");
          btn.type = "button";
          btn.addEventListener("click", function () { flushNow(true); });
          row.appendChild(btn);
          banner.appendChild(row);
        }
        failed.forEach(function (item) {
          var box = el("div", "queue-failed");
          box.appendChild(el("strong", "", item.ref + ": not saved"));
          box.appendChild(el("div", "", item.error || "The server refused this update."));
          box.appendChild(el("div", "muted", "Your note: " + (item.summary || "(no note)")));
          var discard = el("button", "linklike", "Remove it");
          discard.type = "button";
          discard.addEventListener("click", function () { Queue.remove(item.id).then(render); });
          box.appendChild(discard);
          banner.appendChild(box);
        });
      }
      // Mark job cards that have something waiting.
      document.querySelectorAll("[data-job-id]").forEach(function (card) {
        var pending = waiting.some(function (i) { return String(i.jobId) === card.dataset.jobId; });
        var badge = card.querySelector(".pending-badge");
        if (pending && !badge) card.querySelector(".row").appendChild(el("span", "badge pending-badge", "Update waiting"));
        if (!pending && badge) badge.remove();
      });
      return { waiting: waiting.length, failed: failed.length };
    });
  }

  function flushNow(fromButton) {
    if (!navigator.onLine && !fromButton) return render();
    return Queue.flush(user, csrfToken()).then(function (r) {
      if (fromButton && r.needsLogin) alert("Please log in again. Your saved updates stay on this phone.");
      else if (fromButton && r.waiting && !r.sent) alert("Still no connection. Your updates stay saved on this phone.");
      return render();
    });
  }

  function itemFromForm(form, submitter) {
    var data = new FormData(form);
    if (submitter && submitter.name) data.set(submitter.name, submitter.value);
    var fields = [], files = [], comment = "";
    data.forEach(function (value, name) {
      if (name === "csrfmiddlewaretoken") return;
      if (typeof value === "string") {
        fields.push([name, value]);
        if (name === "comment") comment = value;
      } else if (value && value.size) {
        files.push({ field: name, blob: value, filename: value.name || "photo.jpg" });
      }
    });
    var status = data.get("status");
    return {
      id: newId(), user: user, jobId: form.dataset.jobId, ref: form.dataset.ref, url: form.dataset.syncUrl,
      fields: fields, files: files, csrf: csrfToken(), savedAt: new Date().toISOString(), state: "waiting",
      summary: (status ? "[" + status.replace("_", " ") + "] " : "") + (comment || "") +
        (files.length ? " (+" + files.length + " photo" + (files.length > 1 ? "s" : "") + ")" : ""),
    };
  }

  function showFormError(form, text) {
    var box = form.querySelector(".form-sync-error");
    if (!box) {
      box = el("div", "msg error form-sync-error");
      var heading = form.querySelector("h2");
      if (heading) heading.after(box); else form.prepend(box);
    }
    box.textContent = text;
    box.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function enhanceJobForm() {
    var form = document.getElementById("job-update-form");
    if (!form || !window.indexedDB || !window.fetch) return;  // no support: the normal form post still works
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var item = itemFromForm(form, event.submitter);
      var buttons = form.querySelectorAll("button");
      buttons.forEach(function (b) { b.disabled = true; });
      // Save on the phone first, so nothing is lost if the send fails half-way.
      Queue.put(item).then(function () {
        return Queue.send(item, csrfToken(), true).then(function (data) {
          return Queue.remove(item.id).then(function () { window.location.href = data.next; });
        }, function (problem) {
          if (problem && problem.retry) {
            requestBackgroundSync();
            form.reset();
            return render().then(function () {
              showFormError(form, problem.needsLogin
                ? "You are logged out. The update is saved on this phone and will be sent after you log in."
                : "No signal. The update is saved on this phone and will be sent when you are back online.");
            });
          }
          // Refused by the rules: keep the form filled in so the technician can fix it.
          return Queue.remove(item.id).then(function () { showFormError(form, problem.error); });
        });
      }).finally(function () {
        buttons.forEach(function (b) { b.disabled = false; });
      });
    });
  }

  function guardLogout() {
    document.querySelectorAll("form[data-logout]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        render().then(function (counts) {
          if (counts.waiting && !confirm(counts.waiting + " update(s) have not been sent yet. They stay on this " +
              "phone and are sent the next time you log in. Log out anyway?")) return;
          form.submit();
        });
        event.preventDefault();
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (!window.indexedDB || !user) return;
    enhanceJobForm();
    guardLogout();
    render().then(function () { if (navigator.onLine) flushNow(false); });
    window.addEventListener("online", function () { flushNow(false); });
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.addEventListener("message", function (event) {
        if (event.data === "gtm-queue-changed") render();
      });
    }
  });
})(self);
