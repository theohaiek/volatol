(function () {
  "use strict";

  var STORAGE_KEY = "volatol.state.v1";
  var REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var el = {
    stage: document.getElementById("stage"),
    bubbles: document.getElementById("bubbles"),
    overlay: document.getElementById("overlay"),
    overlayTitle: document.getElementById("overlay-title"),
    overlayNote: document.getElementById("overlay-note"),
    overlayRetry: document.getElementById("overlay-retry"),
    marketToggle: document.getElementById("market-toggle"),
    sizingToggle: document.getElementById("sizing-toggle"),
    settingsBtn: document.getElementById("settings-btn"),
    settings: document.getElementById("settings"),
    settingsClose: document.getElementById("settings-close"),
    settingsNote: document.getElementById("settings-note"),
    scrim: document.getElementById("scrim"),
    detail: document.getElementById("detail"),
    detailBody: document.getElementById("detail-body"),
    detailClose: document.getElementById("detail-close"),
    legendRamp: document.getElementById("legend-ramp"),
    legendMin: document.getElementById("legend-min"),
    legendMax: document.getElementById("legend-max"),
    legendSizeHint: document.getElementById("legend-size-hint"),
    statusState: document.getElementById("status-state"),
    statusCount: document.getElementById("status-count"),
    statusNotional: document.getElementById("status-notional"),
    statusSource: document.getElementById("status-source"),
    statusBasis: document.getElementById("status-basis"),
    statusAge: document.getElementById("status-age"),
    pulse: document.getElementById("pulse"),
    optLimit: document.getElementById("opt-limit"),
    optRefresh: document.getElementById("opt-refresh"),
    optLabels: document.getElementById("opt-labels"),
    optMotion: document.getElementById("opt-motion"),
    limitOut: document.getElementById("limit-out"),
    refreshOut: document.getElementById("refresh-out")
  };

  var state = {
    market: "crypto",
    candle: "1h",
    window: "24h",
    metric: "atr14",
    quote: "USD",
    limit: 28,
    refresh: 30,
    sizing: "weighted",
    labels: true,
    motion: !REDUCED
  };

  var config = null;
  var snapshot = null;
  var pickers = {};
  var bubbleMap = new Map();
  var selectedId = null;
  var timer = null;
  var ageTimer = null;
  var inflight = null;
  var firstPaint = true;
  var lastFetchAt = 0;

  var packing = new BubblePacking({ drift: state.motion });

  /* ---------------- helpers ---------------- */

  function saveState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (e) { /* private mode */ }
  }

  function loadState() {
    try {
      var raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      var saved = JSON.parse(raw);
      Object.keys(state).forEach(function (k) {
        if (saved[k] !== undefined && saved[k] !== null) state[k] = saved[k];
      });
      if (REDUCED) state.motion = false;
    } catch (e) { /* ignore */ }
  }

  function fmtMoney(value, currency) {
    if (value === null || value === undefined || !isFinite(value)) return "—";
    var symbol = { USD: "$", EUR: "€", BRL: "R$", GBP: "£", JPY: "¥" }[currency] || "";
    var abs = Math.abs(value);
    var unit = "";
    var scaled = value;

    if (abs >= 1e12) { scaled = value / 1e12; unit = "T"; }
    else if (abs >= 1e9) { scaled = value / 1e9; unit = "B"; }
    else if (abs >= 1e6) { scaled = value / 1e6; unit = "M"; }
    else if (abs >= 1e3) { scaled = value / 1e3; unit = "K"; }

    var digits = Math.abs(scaled) >= 100 ? 0 : Math.abs(scaled) >= 10 ? 1 : 2;
    return symbol + scaled.toFixed(digits) + unit;
  }

  function fmtPct(value, digits) {
    if (value === null || value === undefined || !isFinite(value)) return "—";
    return value.toFixed(digits === undefined ? 2 : digits) + "%";
  }

  function fmtPrice(value) {
    if (value === null || value === undefined || !isFinite(value)) return "—";
    var abs = Math.abs(value);
    var digits = abs >= 1000 ? 2 : abs >= 1 ? 4 : abs >= 0.01 ? 6 : 8;
    return value.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: digits });
  }

  function fmtAge(seconds) {
    if (seconds < 60) return seconds + "s atrás";
    var m = Math.floor(seconds / 60);
    if (m < 60) return m + "min atrás";
    return Math.floor(m / 60) + "h atrás";
  }

  function svgNS(name, attrs) {
    var node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    return node;
  }

  /* ---------------- segmented controls ---------------- */

  function initSegmented(root, value, onChange) {
    var thumb = root.querySelector(".seg-thumb");
    var buttons = Array.prototype.slice.call(root.querySelectorAll(".seg"));

    function place(animate) {
      var active = root.querySelector(".seg.is-active");
      if (!active || !thumb) return;
      if (!animate) thumb.style.transitionDuration = "0ms";
      thumb.style.width = active.offsetWidth + "px";
      thumb.style.transform = "translateX(" + active.offsetLeft + "px)";
      if (!animate) {
        void thumb.offsetWidth;
        thumb.style.transitionDuration = "";
      }
    }

    function select(next, animate) {
      buttons.forEach(function (btn) {
        var on = btn.dataset.value === next;
        btn.classList.toggle("is-active", on);
        btn.setAttribute("aria-checked", on ? "true" : "false");
        btn.tabIndex = on ? 0 : -1;
      });
      place(animate);
    }

    buttons.forEach(function (btn, i) {
      btn.addEventListener("click", function () {
        if (btn.classList.contains("is-active")) return;
        select(btn.dataset.value, true);
        onChange(btn.dataset.value);
      });
      btn.addEventListener("keydown", function (event) {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
        event.preventDefault();
        var dir = event.key === "ArrowRight" ? 1 : -1;
        var next = buttons[(i + dir + buttons.length) % buttons.length];
        next.focus();
        next.click();
      });
    });

    select(value, false);
    window.addEventListener("resize", function () { place(false); });
    return { select: select, place: place };
  }

  /* ---------------- picker ---------------- */

  function createPicker(root, options, value, onChange) {
    root.innerHTML = "";

    var trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "picker-trigger";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    if (root.dataset.labelledby) trigger.setAttribute("aria-labelledby", root.dataset.labelledby);

    var label = document.createElement("span");
    label.className = "picker-value";

    var caret = svgNS("svg", { viewBox: "0 0 24 24", fill: "none", "aria-hidden": "true" });
    caret.setAttribute("class", "picker-caret");
    caret.appendChild(svgNS("path", {
      d: "m6 9.5 6 6 6-6", stroke: "currentColor", "stroke-width": "1.8",
      "stroke-linecap": "round", "stroke-linejoin": "round"
    }));

    trigger.appendChild(label);
    trigger.appendChild(caret);

    var menu = document.createElement("ul");
    menu.className = "picker-menu";
    menu.setAttribute("role", "listbox");
    menu.tabIndex = -1;

    root.appendChild(trigger);
    document.body.appendChild(menu);

    var current = value;
    var items = [];
    var cursor = 0;
    var scroller = root.closest(".topbar-inner");

    function renderOptions(list) {
      menu.innerHTML = "";
      items = list.map(function (opt, i) {
        var li = document.createElement("li");
        li.className = "picker-option";
        li.setAttribute("role", "option");
        li.dataset.value = opt.id;
        li.setAttribute("aria-selected", opt.id === current ? "true" : "false");

        var text = document.createElement("span");
        text.textContent = opt.label;
        li.appendChild(text);

        if (opt.hint) {
          var hint = document.createElement("span");
          hint.className = "picker-option-hint";
          hint.textContent = opt.hint;
          li.appendChild(hint);
        }

        var tick = svgNS("svg", { viewBox: "0 0 16 16", fill: "none", "aria-hidden": "true" });
        tick.setAttribute("class", "picker-option-tick");
        tick.appendChild(svgNS("path", {
          d: "m3.2 8.4 3 3 6.6-7.4", stroke: "currentColor", "stroke-width": "2",
          "stroke-linecap": "round", "stroke-linejoin": "round"
        }));
        li.appendChild(tick);

        li.addEventListener("click", function () { pick(opt.id); });
        li.addEventListener("mousemove", function () { setCursor(i); });
        menu.appendChild(li);
        return { opt: opt, node: li };
      });
    }

    function setCursor(i) {
      cursor = Math.max(0, Math.min(i, items.length - 1));
      items.forEach(function (it, idx) { it.node.classList.toggle("is-cursor", idx === cursor); });
      if (items[cursor]) items[cursor].node.scrollIntoView({ block: "nearest" });
    }

    function syncLabel(list) {
      var found = list.filter(function (o) { return o.id === current; })[0];
      label.textContent = found ? found.label : "—";
    }

    /* The closed menu keeps its layout box (only opacity and visibility drop),
       so it can be measured without being shown. */
    function place() {
      var rect = trigger.getBoundingClientRect();
      menu.style.minWidth = rect.width + "px";

      var height = menu.offsetHeight;
      var width = menu.offsetWidth;
      var below = window.innerHeight - rect.bottom - 12;
      var flip = below < height && rect.top - 12 > below;

      menu.classList.toggle("is-above", flip);
      menu.style.top = (flip ? Math.max(rect.top - 8 - height, 8) : rect.bottom + 8) + "px";
      menu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 12)) + "px";
    }

    function open() {
      closeAllPickers(root);
      place();
      root.classList.add("is-open");
      menu.classList.add("is-open");
      trigger.setAttribute("aria-expanded", "true");
      var idx = items.findIndex(function (it) { return it.opt.id === current; });
      setCursor(idx < 0 ? 0 : idx);
      document.addEventListener("mousedown", onOutside, true);
      window.addEventListener("resize", close);
      /* Only the topbar scrolls, and only its scrolling can strand a menu
         anchored to a trigger inside it. */
      if (scroller) scroller.addEventListener("scroll", close);
    }

    function close() {
      root.classList.remove("is-open");
      menu.classList.remove("is-open");
      trigger.setAttribute("aria-expanded", "false");
      document.removeEventListener("mousedown", onOutside, true);
      window.removeEventListener("resize", close);
      if (scroller) scroller.removeEventListener("scroll", close);
    }

    function onOutside(event) {
      if (!root.contains(event.target) && !menu.contains(event.target)) close();
    }

    function pick(id) {
      close();
      trigger.focus();
      if (id === current) return;
      current = id;
      items.forEach(function (it) {
        it.node.setAttribute("aria-selected", it.opt.id === id ? "true" : "false");
      });
      syncLabel(items.map(function (it) { return it.opt; }));
      onChange(id);
    }

    trigger.addEventListener("click", function () {
      if (root.classList.contains("is-open")) close(); else open();
    });

    trigger.addEventListener("keydown", function (event) {
      if (event.key === "ArrowDown" || event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (!root.classList.contains("is-open")) open();
        else if (items[cursor]) pick(items[cursor].opt.id);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        if (root.classList.contains("is-open")) setCursor(cursor - 1);
      } else if (event.key === "Escape") {
        close();
      }
    });

    menu.addEventListener("keydown", function (event) {
      if (event.key === "ArrowDown") { event.preventDefault(); setCursor(cursor + 1); }
      else if (event.key === "ArrowUp") { event.preventDefault(); setCursor(cursor - 1); }
    });

    root.addEventListener("keydown", function (event) {
      if (!root.classList.contains("is-open")) return;
      if (event.key === "ArrowDown") { event.preventDefault(); setCursor(cursor + 1); }
      else if (event.key === "ArrowUp") { event.preventDefault(); setCursor(cursor - 1); }
      else if (event.key === "Enter") { event.preventDefault(); if (items[cursor]) pick(items[cursor].opt.id); }
      else if (event.key === "Escape") { event.preventDefault(); close(); trigger.focus(); }
    });

    renderOptions(options);
    syncLabel(options);

    return {
      root: root,
      close: close,
      get value() { return current; },
      setOptions: function (list, nextValue) {
        current = nextValue !== undefined ? nextValue : current;
        renderOptions(list);
        syncLabel(list);
      },
      setValue: function (id) {
        current = id;
        items.forEach(function (it) {
          it.node.setAttribute("aria-selected", it.opt.id === id ? "true" : "false");
        });
        syncLabel(items.map(function (it) { return it.opt; }));
      }
    };
  }

  function closeAllPickers(except) {
    Object.keys(pickers).forEach(function (key) {
      if (pickers[key] && pickers[key].root !== except) pickers[key].close();
    });
  }

  /* ---------------- bubbles ---------------- */

  function buildBubble(asset) {
    var node = document.createElement("div");
    node.className = "bubble";
    node.setAttribute("role", "listitem");
    node.tabIndex = 0;
    node.dataset.id = asset.id;

    var skin = document.createElement("div");
    skin.className = "bubble-skin";

    var label = document.createElement("div");
    label.className = "bubble-label";

    var ticker = document.createElement("span");
    ticker.className = "bubble-ticker";

    var value = document.createElement("span");
    value.className = "bubble-value";

    label.appendChild(ticker);
    label.appendChild(value);
    node.appendChild(skin);
    node.appendChild(label);

    node.addEventListener("click", function () { selectAsset(asset.id); });
    node.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        selectAsset(asset.id);
      }
    });

    return { node: node, ticker: ticker, value: value, label: label };
  }

  function renderBubbles(data) {
    var assets = data.assets || [];
    var rect = el.stage.getBoundingClientRect();
    var width = rect.width;
    var height = rect.height;

    packing.resize(width, height);

    var basis = state.sizing === "weighted" ? "score" : "volScore";
    var scores = assets.map(function (a) {
      var v = basis === "score" ? a.score : a.volScore;
      return isFinite(v) ? v : 0;
    });

    var radii = computeBubbleRadii(scores, width, height, {
      fill: assets.length > 34 ? 0.31 : 0.27,
      minR: Math.max(12, Math.min(width, height) * 0.02),
      maxR: Math.min(width * 0.16, height * 0.3)
    });

    var seen = new Set();
    var items = [];
    var enterIndex = 0;

    assets.forEach(function (asset, i) {
      seen.add(asset.id);
      var entry = bubbleMap.get(asset.id);
      var isNew = !entry;

      if (isNew) {
        entry = buildBubble(asset);
        el.bubbles.appendChild(entry.node);
        bubbleMap.set(asset.id, entry);
      }

      var r = radii[i];
      var palette = VolatolColor.bubblePalette(asset.heat);
      var node = entry.node;

      node.style.setProperty("--c-base", palette.base);
      node.style.setProperty("--c-hi", palette.hi);
      node.style.setProperty("--c-deep", palette.deep);
      node.style.setProperty("--c-rim", palette.rim);
      node.style.setProperty("--c-rim-hi", palette.rimHi);
      node.style.setProperty("--c-glow", palette.glow);
      node.style.setProperty("--c-glow-hi", palette.glowHi);
      node.style.setProperty("--c-text", palette.text);
      /* The label has to fit inside the circle, so the ticker is capped both by
         the radius and by how many characters it has to carry. A glyph in this
         weight averages ~0.6em, and the chord available at the label's height
         is about 1.5r, hence the 2.5 factor. */
      var chars = Math.max(asset.symbol.length, 3);
      var tickerSize = Math.min(r * 0.34, (r * 2.5) / chars, 46);
      var valueSize = Math.min(tickerSize * 0.7, r * 0.21, 26);

      node.style.setProperty("--glow-size", (r * 0.85).toFixed(1) + "px");
      node.style.setProperty("--fs-ticker", tickerSize.toFixed(1) + "px");
      node.style.setProperty("--fs-value", valueSize.toFixed(1) + "px");

      entry.ticker.textContent = asset.symbol;
      entry.value.textContent = fmtPct(asset.volatility);
      entry.value.style.display = valueSize < 6.5 ? "none" : "";
      entry.label.style.display =
        tickerSize < 7 || (!state.labels && r < 30) ? "none" : "";
      node.title = asset.symbol + " · " + fmtPct(asset.volatility) + " · " + fmtMoney(asset.notional, data.quote);
      node.setAttribute("aria-label",
        asset.symbol + ", volatilidade " + fmtPct(asset.volatility) + ", notional " + fmtMoney(asset.notional, data.quote));
      node.classList.toggle("is-selected", asset.id === selectedId);
      entry.asset = asset;

      if (isNew && !document.hidden) {
        node.classList.add("is-entering");
        node.style.setProperty("--enter-delay", Math.min(enterIndex * 18, 520) + "ms");
        enterIndex++;
        node.addEventListener("animationend", function handler() {
          node.classList.remove("is-entering");
          node.style.removeProperty("--enter-delay");
          node.removeEventListener("animationend", handler);
        });
      }

      items.push({ id: asset.id, radius: r, weight: assets.length > 1 ? 1 - i / (assets.length - 1) : 1, el: node });
    });

    bubbleMap.forEach(function (entry, id) {
      if (seen.has(id)) return;
      bubbleMap.delete(id);
      entry.node.classList.add("is-leaving");
      setTimeout(function () { entry.node.remove(); }, 280);
      if (id === selectedId) closeDetail();
    });

    packing.setNodes(items);
    packing.settle(firstPaint ? 220 : 90);
    packing.kick();
    packing.start();

    if (firstPaint) firstPaint = false;
  }

  /* ---------------- detail ---------------- */

  function sparkline(values, color) {
    var svg = svgNS("svg", { class: "spark", viewBox: "0 0 300 54", preserveAspectRatio: "none", "aria-hidden": "true" });
    if (!values || values.length < 2) return svg;

    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    var range = max - min || 1;
    var stepX = 300 / (values.length - 1);

    var pts = values.map(function (v, i) {
      return [i * stepX, 50 - ((v - min) / range) * 44];
    });

    var d = pts.map(function (p, i) {
      return (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1);
    }).join(" ");

    var gradId = "spark-grad-" + Math.random().toString(36).slice(2, 8);
    var defs = svgNS("defs", {});
    var grad = svgNS("linearGradient", { id: gradId, x1: "0", y1: "0", x2: "0", y2: "1" });
    grad.appendChild(svgNS("stop", { offset: "0", "stop-color": color, "stop-opacity": "0.32" }));
    grad.appendChild(svgNS("stop", { offset: "1", "stop-color": color, "stop-opacity": "0" }));
    defs.appendChild(grad);
    svg.appendChild(defs);

    svg.appendChild(svgNS("path", {
      d: d + " L300 54 L0 54 Z", fill: "url(#" + gradId + ")"
    }));
    svg.appendChild(svgNS("path", {
      d: d, fill: "none", stroke: color, "stroke-width": "1.6",
      "stroke-linecap": "round", "stroke-linejoin": "round",
      "vector-effect": "non-scaling-stroke"
    }));

    return svg;
  }

  function cell(key, value, cls) {
    var wrap = document.createElement("div");
    wrap.className = "detail-cell";
    var k = document.createElement("span");
    k.className = "detail-cell-k";
    k.textContent = key;
    var v = document.createElement("span");
    v.className = "detail-cell-v" + (cls ? " " + cls : "");
    v.textContent = value;
    wrap.appendChild(k);
    wrap.appendChild(v);
    return wrap;
  }

  function selectAsset(id) {
    if (selectedId === id) { closeDetail(); return; }
    selectedId = id;
    bubbleMap.forEach(function (entry, key) {
      entry.node.classList.toggle("is-selected", key === id);
      entry.node.classList.toggle("is-dimmed", key !== id);
    });
    renderDetail();
  }

  function closeDetail() {
    selectedId = null;
    bubbleMap.forEach(function (entry) {
      entry.node.classList.remove("is-selected");
      entry.node.classList.remove("is-dimmed");
    });
    el.detail.classList.remove("is-open");
    el.detail.setAttribute("aria-hidden", "true");
  }

  function renderDetail() {
    if (!selectedId || !snapshot) return;
    var asset = (snapshot.assets || []).filter(function (a) { return a.id === selectedId; })[0];
    if (!asset) { closeDetail(); return; }

    var palette = VolatolColor.bubblePalette(asset.heat);
    var body = el.detailBody;
    body.innerHTML = "";

    var head = document.createElement("div");
    head.className = "detail-head";
    var dot = document.createElement("span");
    dot.className = "detail-dot";
    dot.style.background = palette.pure;
    dot.style.color = palette.pure;
    var sym = document.createElement("span");
    sym.className = "detail-symbol";
    sym.textContent = asset.symbol;
    head.appendChild(dot);
    head.appendChild(sym);
    body.appendChild(head);

    var name = document.createElement("p");
    name.className = "detail-name";
    name.textContent = asset.name + (asset.pair ? " · " + asset.pair : "");
    body.appendChild(name);

    var hero = document.createElement("div");
    hero.className = "detail-hero";
    var heroValue = document.createElement("span");
    heroValue.className = "detail-hero-value";
    heroValue.style.color = palette.text;
    heroValue.textContent = fmtPct(asset.volatility);
    var heroUnit = document.createElement("span");
    heroUnit.className = "detail-hero-unit";
    heroUnit.textContent = (snapshot.metricLabel || "").toUpperCase() + " · " + (snapshot.candle || "").toUpperCase();
    hero.appendChild(heroValue);
    hero.appendChild(heroUnit);
    body.appendChild(hero);

    body.appendChild(sparkline(asset.spark, palette.pure));

    var grid = document.createElement("div");
    grid.className = "detail-grid";
    grid.appendChild(cell("PREÇO", fmtPrice(asset.price)));
    grid.appendChild(cell("VARIAÇÃO " + (snapshot.window || "").toUpperCase(),
      (asset.change >= 0 ? "+" : "") + fmtPct(asset.change),
      asset.change >= 0 ? "is-up" : "is-down"));
    grid.appendChild(cell(asset.measured ? "VOLUME " + (snapshot.window || "").toUpperCase() : "NOTIONAL EST.",
      fmtMoney(asset.notional, snapshot.quote)));
    grid.appendChild(cell("RANGE " + (snapshot.window || "").toUpperCase(), fmtPct(asset.rangePct)));
    grid.appendChild(cell("MÁXIMA", fmtPrice(asset.high)));
    grid.appendChild(cell("MÍNIMA", fmtPrice(asset.low)));
    grid.appendChild(cell("CANDLES", String(asset.candles || 0)));
    grid.appendChild(cell("SCORE", (asset.score * 100).toFixed(0)));
    body.appendChild(grid);

    var foot = document.createElement("p");
    foot.className = "detail-foot";
    var tag = document.createElement("span");
    tag.className = "tag " + (asset.measured ? "tag--measured" : "tag--estimated");
    tag.textContent = asset.measured ? "VOLUME MEDIDO" : "NOTIONAL ESTIMADO";
    foot.appendChild(tag);
    foot.appendChild(document.createTextNode(" " + (asset.note || "")));
    if (asset.source) {
      var srcLine = document.createElement("span");
      srcLine.textContent = " Fonte: " + asset.source + ".";
      foot.appendChild(srcLine);
    }
    body.appendChild(foot);

    el.detail.classList.add("is-open");
    el.detail.setAttribute("aria-hidden", "false");
  }

  /* ---------------- status ---------------- */

  function setStatus(kind, text) {
    el.pulse.dataset.state = kind;
    el.statusState.textContent = text;
  }

  function updateAge() {
    if (!snapshot) return;
    var seconds = Math.max(0, Math.round((Date.now() - lastFetchAt) / 1000));
    el.statusAge.textContent = fmtAge(seconds);
  }

  function renderStatus(data) {
    el.statusCount.textContent = String((data.assets || []).length);
    var total = (data.assets || []).reduce(function (acc, a) { return acc + (a.notional || 0); }, 0);
    el.statusNotional.textContent = fmtMoney(total, data.quote);
    el.statusSource.textContent = (data.sources || []).join(" · ") || "—";
    el.statusBasis.textContent = data.notionalBasis === "measured"
      ? "volume medido em exchange"
      : (data.notice || "notional estimado");

    var vols = (data.assets || []).map(function (a) { return a.volatility; }).filter(isFinite);
    el.legendMin.textContent = vols.length ? fmtPct(Math.min.apply(null, vols)) : "—";
    el.legendMax.textContent = vols.length ? fmtPct(Math.max.apply(null, vols)) : "—";
    el.legendSizeHint.textContent = state.sizing === "weighted"
      ? "volatilidade × notional " + data.quote
      : "somente volatilidade";
  }

  /* ---------------- data ---------------- */

  function showOverlay(title, note, retry) {
    el.overlayTitle.textContent = title;
    el.overlayNote.textContent = note;
    el.overlayRetry.hidden = !retry;
    el.overlay.hidden = false;
  }

  function hideOverlay() { el.overlay.hidden = true; }

  function query() {
    return "market=" + state.market +
      "&candle=" + state.candle +
      "&window=" + state.window +
      "&metric=" + state.metric +
      "&quote=" + state.quote +
      "&limit=" + state.limit +
      "&sizing=" + state.sizing;
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(refresh, Math.max(state.refresh, 10) * 1000);
  }

  function refresh(force) {
    if (inflight) inflight.abort();
    var controller = new AbortController();
    inflight = controller;

    setStatus("loading", "atualizando");

    fetch("api/snapshot?" + query(), { signal: controller.signal })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (data) {
        if (data.error) throw new Error(data.error);
        inflight = null;
        snapshot = data;
        lastFetchAt = Date.now();
        hideOverlay();
        renderBubbles(data);
        renderStatus(data);
        updateAge();
        if (selectedId) renderDetail();
        setStatus("live", data.stale ? "cache" : "ao vivo");
        schedule();
      })
      .catch(function (err) {
        if (err.name === "AbortError") return;
        inflight = null;
        setStatus("error", "falha");
        if (!snapshot) {
          showOverlay("Não foi possível carregar os dados",
            String(err.message || err) + ". As fontes públicas podem estar bloqueadas nesta rede.", true);
        }
        schedule();
      });

    if (force) packing.kick();
  }

  /* ---------------- wiring ---------------- */

  function candleOptions() {
    return (config.candles || []).map(function (c) {
      return { id: c.id, label: c.label, hint: c.hint };
    });
  }

  function windowOptionsFor(candleId) {
    var candle = (config.candles || []).filter(function (c) { return c.id === candleId; })[0];
    var allowed = candle ? candle.windows : [];
    return (config.windows || []).filter(function (w) {
      return allowed.indexOf(w.id) >= 0;
    }).map(function (w) {
      return { id: w.id, label: w.label, hint: w.hint };
    });
  }

  function syncWindowPicker() {
    var options = windowOptionsFor(state.candle);
    var ids = options.map(function (o) { return o.id; });
    if (ids.indexOf(state.window) < 0) state.window = ids[ids.length - 1] || state.window;
    pickers.window.setOptions(options, state.window);
  }

  function applyMarketCopy() {
    var market = (config.markets || []).filter(function (m) { return m.id === state.market; })[0];
    el.settingsNote.textContent = market ? market.note : "";
  }

  function boot(cfg) {
    config = cfg;

    pickers.candle = createPicker(
      document.querySelector('[data-picker="candle"]'), candleOptions(), state.candle,
      function (value) {
        state.candle = value;
        syncWindowPicker();
        saveState();
        refresh(true);
      });

    pickers.window = createPicker(
      document.querySelector('[data-picker="window"]'), windowOptionsFor(state.candle), state.window,
      function (value) { state.window = value; saveState(); refresh(true); });

    pickers.metric = createPicker(
      document.querySelector('[data-picker="metric"]'),
      (config.metrics || []).map(function (m) { return { id: m.id, label: m.label, hint: m.hint }; }),
      state.metric,
      function (value) { state.metric = value; saveState(); refresh(true); });

    pickers.quote = createPicker(
      document.querySelector('[data-picker="quote"]'),
      (config.quotes || []).map(function (q) { return { id: q.id, label: q.label }; }),
      state.quote,
      function (value) { state.quote = value; saveState(); refresh(true); });

    syncWindowPicker();

    initSegmented(el.marketToggle, state.market, function (value) {
      state.market = value;
      closeDetail();
      bubbleMap.forEach(function (entry) { entry.node.remove(); });
      bubbleMap.clear();
      packing.setNodes([]);
      applyMarketCopy();
      showOverlay("Carregando " + value.toUpperCase() + "…", "Buscando candles nas fontes públicas.", false);
      saveState();
      refresh(true);
    });

    initSegmented(el.sizingToggle, state.sizing, function (value) {
      state.sizing = value;
      saveState();
      if (snapshot) { renderBubbles(snapshot); renderStatus(snapshot); }
    });

    applyMarketCopy();

    el.optLimit.value = state.limit;
    el.limitOut.textContent = state.limit;
    el.optRefresh.value = state.refresh;
    el.refreshOut.textContent = state.refresh + "s";
    el.optLabels.checked = state.labels;
    el.optMotion.checked = state.motion;

    el.optLimit.addEventListener("input", function () {
      state.limit = Number(el.optLimit.value);
      el.limitOut.textContent = state.limit;
    });
    el.optLimit.addEventListener("change", function () { saveState(); refresh(true); });

    el.optRefresh.addEventListener("input", function () {
      state.refresh = Number(el.optRefresh.value);
      el.refreshOut.textContent = state.refresh + "s";
    });
    el.optRefresh.addEventListener("change", function () { saveState(); schedule(); });

    el.optLabels.addEventListener("change", function () {
      state.labels = el.optLabels.checked;
      saveState();
      if (snapshot) renderBubbles(snapshot);
    });

    el.optMotion.addEventListener("change", function () {
      state.motion = el.optMotion.checked;
      packing.drift = state.motion;
      packing.kick();
      saveState();
    });

    el.legendRamp.style.background = VolatolColor.rampGradient(14);

    refresh(true);
    ageTimer = setInterval(updateAge, 1000);
  }

  function toggleSettings(open) {
    var next = open === undefined ? el.settings.hidden : open;
    el.settings.hidden = !next;
    el.scrim.hidden = !next;
    el.settingsBtn.setAttribute("aria-expanded", next ? "true" : "false");
    if (next) el.settings.querySelector("input").focus();
  }

  el.settingsBtn.addEventListener("click", function () { toggleSettings(); });
  el.settingsClose.addEventListener("click", function () { toggleSettings(false); el.settingsBtn.focus(); });
  el.scrim.addEventListener("click", function () { toggleSettings(false); });
  el.detailClose.addEventListener("click", function () { closeDetail(); });
  el.overlayRetry.addEventListener("click", function () { refresh(true); });

  el.stage.addEventListener("click", function (event) {
    if (event.target === el.stage || event.target === el.bubbles) closeDetail();
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (!el.settings.hidden) { toggleSettings(false); el.settingsBtn.focus(); return; }
    if (selectedId) closeDetail();
  });

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (snapshot) renderBubbles(snapshot);
    }, 140);
  });

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      packing.stop();
      clearTimeout(timer);
    } else {
      packing.start();
      var elapsed = (Date.now() - lastFetchAt) / 1000;
      if (elapsed >= state.refresh) refresh(); else schedule();
    }
  });

  loadState();
  packing.drift = state.motion;
  showOverlay("Carregando mercado…", "Buscando candles nas fontes públicas.", false);

  fetch("api/config")
    .then(function (res) { return res.json(); })
    .then(boot)
    .catch(function (err) {
      showOverlay("Servidor VOLATOL indisponível", String(err.message || err), true);
    });
})();
