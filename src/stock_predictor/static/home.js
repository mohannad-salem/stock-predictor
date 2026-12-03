/* The home page: stock chooser, Predict, readout and "Your predictions".
   No framework (D-014). The timeframe picker is built by the server; htmx rebuilds it. */
(function () {
  "use strict";
  var $ = function (s) { return document.querySelector(s); };
  var cfg = JSON.parse($("#home-config").textContent);
  var STORE_KEY = "stockpredictor.predictions";

  /* ---- browser storage (D-037, D-048): the newest ids first, at most cfg.maxSaved ---- */
  function storageOk() {
    try {
      var probe = STORE_KEY + ".probe";
      window.localStorage.setItem(probe, "1");
      window.localStorage.removeItem(probe);
      return true;
    } catch (e) { return false; }
  }
  function readIds() {
    try {
      var list = JSON.parse(window.localStorage.getItem(STORE_KEY) || "[]");
      if (!Array.isArray(list)) return [];
      return list.filter(function (x) { return typeof x === "string"; }).slice(0, cfg.maxSaved);
    } catch (e) { return []; }
  }
  function writeIds(ids) {
    try { window.localStorage.setItem(STORE_KEY, JSON.stringify(ids.slice(0, cfg.maxSaved))); } catch (e) { /* full or blocked */ }
  }

  /* ---- 01 Stock chooser ---- */
  var inp = $("#stock"), box = $("#stock-list");
  var picked = null, matches = [], active = -1;

  function filterStocks(showAll) {
    var q = showAll ? "" : inp.value.trim().toLowerCase();
    matches = cfg.stocks.filter(function (s) {
      return !q || s[0].toLowerCase().indexOf(q) === 0 || s[1].toLowerCase().indexOf(q) !== -1;
    }).slice(0, 8);
    active = matches.length ? 0 : -1;
    drawOptions();
  }
  function drawOptions() {
    box.replaceChildren();
    if (!matches.length) {
      var none = document.createElement("li");
      none.className = "none";
      none.textContent = "No S&P 500 stock matches “" + inp.value + "”. Try the ticker, like AAPL.";
      box.appendChild(none);
    }
    matches.forEach(function (s, i) {
      var li = document.createElement("li");
      li.setAttribute("role", "option");
      li.id = "opt-" + i;
      li.dataset.i = String(i);
      li.setAttribute("aria-selected", String(i === active));
      var b = document.createElement("b"); b.textContent = s[0];
      var n = document.createElement("span"); n.textContent = s[1];
      li.append(b, n);
      box.appendChild(li);
    });
    box.hidden = false;
    inp.setAttribute("aria-expanded", "true");
    if (active >= 0) {
      inp.setAttribute("aria-activedescendant", "opt-" + active);
      var el = document.getElementById("opt-" + active);
      if (el) el.scrollIntoView({ block: "nearest" });
    } else { inp.removeAttribute("aria-activedescendant"); }
  }
  function closeOptions() {
    box.hidden = true;
    inp.setAttribute("aria-expanded", "false");
    inp.removeAttribute("aria-activedescendant");
  }
  function pick(i) {
    picked = { t: matches[i][0], n: matches[i][1] };
    inp.value = picked.t + " · " + picked.n;
    closeOptions();
    clearError();
  }
  inp.addEventListener("input", function () { picked = null; filterStocks(false); });
  inp.addEventListener("focus", function () {
    if (picked) inp.select();
    filterStocks(!!picked);
    /* Phones: bring the box near the top so the list isn't under the on-screen keyboard. */
    if (window.matchMedia("(max-width: 640px)").matches) {
      setTimeout(function () { inp.scrollIntoView({ block: "start", behavior: "smooth" }); }, 150);
    }
  });
  inp.addEventListener("blur", function () { setTimeout(closeOptions, 120); });
  inp.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (box.hidden) { filterStocks(!!picked); return; }
      active = Math.min(active + 1, matches.length - 1); drawOptions();
    } else if (e.key === "ArrowUp") {
      e.preventDefault(); active = Math.max(active - 1, 0); drawOptions();
    } else if (e.key === "Enter" && !box.hidden && active >= 0) {
      e.preventDefault(); pick(active);
    } else if (e.key === "Escape") { closeOptions(); }
  });
  box.addEventListener("mousedown", function (e) {
    var li = e.target.closest("li[data-i]");
    if (li) { e.preventDefault(); pick(Number(li.dataset.i)); }
  });

  /* ---- 02 Timeframe: remember the choice when htmx rebuilds the picker ---- */
  var lastTf = null;
  var form = $("#predict-form");
  form.addEventListener("change", function (e) {
    if (e.target && e.target.name === "tf") { lastTf = e.target.value; clearError(); }
  });
  document.addEventListener("htmx:load", function (e) {
    if (e.target && e.target.id === "picker" && lastTf) {
      var radio = e.target.querySelector('input[name="tf"][value="' + lastTf + '"]');
      if (radio) radio.checked = true; else lastTf = null;
    }
  });
  function refreshPicker() {
    if (window.htmx) window.htmx.ajax("GET", "/picker", { target: "#picker", swap: "outerHTML" });
  }

  /* ---- 03 Predict ---- */
  var button = $("#predict"), label = button.querySelector(".lbl"), errorBox = $("#form-error");
  var busy = false;
  function showError(message) { errorBox.textContent = message; errorBox.hidden = false; }
  function clearError() { errorBox.hidden = true; errorBox.textContent = ""; }
  function setBusy(on) {
    busy = on;
    button.disabled = on;
    if (on) button.setAttribute("aria-busy", "true"); else button.removeAttribute("aria-busy");
    label.textContent = on ? "Predicting…" : "Predict";
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (busy) return;
    clearError();
    if (!picked) { showError("Choose a stock from the list first."); inp.focus(); return; }
    var radio = form.querySelector('input[name="tf"]:checked');
    if (!radio) { showError("Choose a timeframe."); return; }
    setBusy(true);
    fetch("/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker: picked.t, timeframe: radio.value })
    }).then(function (response) {
      return response.json().catch(function () { return null; }).then(function (body) {
        if (response.status === 201 && body && body.id) {
          showReadout(body);
          afterPredict(body.id);
          return;
        }
        showError(body && body.message ? body.message : cfg.serverError);
        var code = body && body.error;
        if (code === "timeframe_not_allowed" || code === "invalid_stock" || code === "calendar_unavailable") {
          refreshPicker();
        }
      });
    }).catch(function () {
      showError(cfg.serverError);
    }).then(function () { setBusy(false); });
  });

  /* ---- the readout (criteria 19 and 20): built from the Predict response, not kept ---- */
  function showReadout(p) {
    var section = $("#readout");
    var node = $("#readout-done").content.cloneNode(true);
    var f = function (name) { return node.querySelector('[data-f="' + name + '"]'); };
    f("call-label").textContent = "Call · " + p.ticker + " · " + (cfg.timeframeNames[p.timeframe] || p.timeframe);
    node.querySelectorAll(".arrow").forEach(function (a) { a.hidden = a.dataset.dir !== p.direction; });
    f("direction").textContent = p.direction;
    f("confidence").textContent = p.confidence_percent + "%";
    f("due").textContent = p.result_due_text;
    var rows = node.querySelectorAll(".g-row");
    rows[0].querySelector(".g-fill").style.width = p.confidence_percent + "%";
    rows[0].querySelector(".n").textContent = p.confidence_percent + "%";
    if (p.accuracy_percent === null || p.accuracy_percent === undefined) {
      f("accuracy").textContent = "—";
      f("accuracy").classList.add("none");
      rows[1].remove(); /* D-060: no Tested accuracy bar; the 50% line stays */
    } else {
      f("accuracy").textContent = p.accuracy_percent + "%";
      rows[1].querySelector(".g-fill").style.width = p.accuracy_percent + "%";
      rows[1].querySelector(".n").textContent = p.accuracy_percent + "%";
    }
    f("notice").textContent = p.notice;
    var link = f("link");
    link.href = p.url;
    link.textContent = p.url + " →";
    section.replaceChildren(node);
    section.classList.remove("in");
    void section.offsetWidth;
    section.classList.add("in");
    section.focus();
  }

  /* ---- Your predictions (criterion 22, D-047, D-048, D-049) ---- */
  var states = {
    empty: $("#mine-empty"), loading: $("#mine-loading"), failed: $("#mine-failed"),
    unavailable: $("#mine-unavailable"), list: $("#mine-table")
  };
  var mine = $("#mine"), count = $("#count"), timer = null;
  function showState(name) {
    Object.keys(states).forEach(function (k) { states[k].hidden = k !== name; });
    var n = mine.children.length;
    count.textContent = name === "list" && n ? n + " in this browser" : "";
  }
  function fetchRows(ids) {
    return fetch("/predictions/status?ids=" + ids.map(encodeURIComponent).join(","), {
      headers: { Accept: "text/html" }
    }).then(function (r) {
      if (!r.ok) throw new Error("status");
      return r.text();
    }).then(function (html) {
      var t = document.createElement("template");
      t.innerHTML = html;
      return Array.prototype.slice.call(t.content.querySelectorAll("li[data-id]"));
    });
  }
  function forget(rows) {
    var gone = rows.filter(function (li) { return li.dataset.missing; }).map(function (li) { return li.dataset.id; });
    if (gone.length) writeIds(readIds().filter(function (id) { return gone.indexOf(id) === -1; }));
  }
  function loadList() {
    if (!storageOk()) { showState("unavailable"); return; }
    var ids = readIds();
    if (!ids.length) { showState("empty"); return; }
    showState("loading");
    fetchRows(ids).then(function (rows) {
      mine.replaceChildren.apply(mine, rows);
      forget(rows); /* a "Not found" row shows this once, then its id is gone */
      showState("list");
      startPolling();
    }).catch(function () { showState("failed"); });
  }
  $("#mine-retry").addEventListener("click", loadList);

  function pendingRows() { return Array.prototype.slice.call(mine.querySelectorAll('li[data-state="pending"]')); }
  function startPolling() {
    if (!timer && pendingRows().length) timer = setInterval(poll, cfg.pollSeconds * 1000);
  }
  function stopPollingIfDone() {
    if (timer && !pendingRows().length) { clearInterval(timer); timer = null; }
  }
  function poll() { /* D-047: only while the tab is visible; a failed check keeps the last state */
    if (document.visibilityState !== "visible") return;
    var rows = pendingRows();
    if (!rows.length) { stopPollingIfDone(); return; }
    fetchRows(rows.map(function (li) { return li.dataset.id; })).then(function (fresh) {
      fresh.forEach(function (next) {
        var old = Array.prototype.find.call(mine.children, function (li) { return li.dataset.id === next.dataset.id; });
        if (old) old.replaceWith(next);
      });
      forget(fresh);
      stopPollingIfDone();
    }).catch(function () { /* the next check tries again */ });
  }

  function afterPredict(id) {
    if (!storageOk()) return; /* Predict still works; the list says it can't keep predictions */
    writeIds([id].concat(readIds().filter(function (x) { return x !== id; })));
    var listShowing = !states.list.hidden || !states.empty.hidden;
    if (!listShowing) { loadList(); return; }
    fetchRows([id]).then(function (rows) {
      if (!rows.length) return;
      mine.prepend(rows[0]);
      while (mine.children.length > cfg.maxSaved) mine.lastElementChild.remove();
      showState("list");
      startPolling();
    }).catch(function () { loadList(); });
  }

  loadList();
})();
