/* ==========================================================================
   AnimeDL Console — app
   Vanilla, dependency-free. Talks to the bot's REST API + WebSocket, renders
   every view, and degrades gracefully when a field is missing.
   ========================================================================== */
(() => {
  "use strict";

  /* ------------------------------------------------------------------ utils */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const el = (tag, attrs = {}, html) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "dataset") Object.assign(node.dataset, v);
      else node.setAttribute(k, v === true ? "" : v);
    }
    if (html !== undefined) node.innerHTML = html;
    return node;
  };
  const icon = (id, cls = "") =>
    `<svg class="${cls}" aria-hidden="true"><use href="#${id}"/></svg>`;
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
  // Defense in depth for raw log/demo responses.  The API also sanitizes its
  // public log endpoint; internal diagnostics remain untouched there.
  const neutralize = (value) => String(value ?? "")
    .replace(/N[_-]?m3u8DL(?:-RE)?|yt[-_]dlp|youtube-dl|aria2c|aria2|gallery[_-]dl|megadl|libtorrent|ffprobe|ffmpeg|moviepy|wzgram|pyrogram|warpcrypto/gi, "download service")
    .replace(/\bframeworks?\b/gi, "runtime")
    .replace(/\bengines?\b/gi, "service");

  const CARD_EMOJI = {
    "i-dl": "📥", "i-up": "📤", "i-heart": "💓", "i-clock": "🕘", "i-queue": "🗂️",
    "i-scroll": "📜", "i-cpu": "🖥️", "i-mem": "🧠", "i-disk": "💽", "i-shield": "🛡️",
    "i-fork": "🌿", "i-layers": "🛰️", "i-plug": "🔌", "i-key": "🔑", "i-term": "⌨️",
    "i-clip": "📋", "i-sliders": "🎛️", "i-sun": "☀️", "i-star": "✨", "i-search": "🔍",
  };
  const NAV_EMOJI = { overview: "🏠", queue: "🗂️", activity: "📜", system: "🖥️", anime: "🔍", sources: "🛰️", links: "🔗", commands: "⌨️", logs: "📋", settings: "🎛️" };

  function decorateRichUI() {
    // A single decoration pass keeps the original dependency-free shell while
    // giving every existing card the same premium visual language.
    $$(".card").forEach((card) => card.classList.add("rich-card"));
    $$(".card-title").forEach((title) => {
      if (title.querySelector(".title-emoji")) return;
      const use = title.querySelector("use");
      const emoji = CARD_EMOJI[(use?.getAttribute("href") || "").replace("#", "")];
      if (emoji) title.insertAdjacentHTML("afterbegin", `<span class="title-emoji" aria-hidden="true">${emoji}</span>`);
    });
    $$(".nav-item").forEach((item) => {
      if (item.querySelector(".nav-emoji")) return;
      const emoji = NAV_EMOJI[item.dataset.view];
      if (emoji) item.querySelector("span")?.insertAdjacentHTML("beforeend", ` <b class="nav-emoji" aria-hidden="true">${emoji}</b>`);
    });
    $$(".empty").forEach((empty) => {
      if (empty.querySelector(".empty-emoji")) return;
      const title = empty.querySelector("b");
      if (title) title.insertAdjacentHTML("beforebegin", '<span class="empty-emoji" aria-hidden="true">✨</span>');
    });
  }

  const fmtBytes = (n) => {
    n = Number(n) || 0;
    if (n <= 0) return "0 B";
    const u = ["B", "KB", "MB", "GB", "TB"];
    const i = Math.min(u.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
    const v = n / 1024 ** i;
    return `${v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(v >= 10 ? 1 : 2)} ${u[i]}`;
  };
  const fmtUptime = (s) => {
    s = Math.max(0, Math.floor(Number(s) || 0));
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (d) return `${d}d ${h}h`;
    if (h) return `${h}h ${m}m`;
    if (m) return `${m}m ${sec}s`;
    return `${sec}s`;
  };
  const fmtAgo = (tsSeconds) => {
    const s = Math.max(0, Math.round(Date.now() / 1000 - tsSeconds));
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
    return `${Math.floor(s / 86400)}d ago`;
  };
  const fmtTime = (tsSeconds) =>
    new Date(tsSeconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  /* ---------------------------------------------------------------- storage */
  const store = {
    get(key, fallback = null) {
      try {
        const raw = localStorage.getItem(`animedl.${key}`);
        return raw === null ? fallback : JSON.parse(raw);
      } catch { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem(`animedl.${key}`, JSON.stringify(value)); } catch { /* ignore */ }
    },
  };

  /* --------------------------------------------------------------- app state */
  const state = {
    token: "",
    data: null,
    history: { cpu: [], ram: [], disk: [], queue: [], down: [] },
    live: store.get("live", true),
    theme: store.get("theme", "auto"),
    accent: store.get("accent", "violet"),
    route: "overview",
    feedFilter: "all",
    logLevel: "all",
    sourceQuery: "",
    sourceFilter: "all",
    animeQuery: "",
    animeSource: "all",
    animeResults: [],
    animePage: 0,
    animePageSize: 12,
    animeDetails: null,
    animeEpisodePage: 0,
    animeEpisodePageSize: 20,
    animeSearchSeq: 0,
    animeDetailsSeq: 0,
    animeLoading: false,
    animeError: "",
    activePreview: null,
    logs: [],
    ws: null,
    wsOpen: false,
    wsRetries: 0,
    pollTimer: null,
    lastSync: 0,
    connected: false,
  };

  const API = {
    async call(path, opts = {}) {
      const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
      if (state.token) headers.Authorization = `Bearer ${state.token}`;
      const res = await fetch(path, Object.assign({ cache: "no-store" }, opts, { headers }));
      if (res.status === 401) { const err = new Error("unauthorized"); err.code = 401; throw err; }
      if (!res.ok) {
        let payload = {};
        try { payload = await res.json(); } catch { /* non-JSON upstream */ }
        const err = new Error(payload.error || payload.message || `HTTP ${res.status}`);
        err.status = res.status;
        throw err;
      }
      return res.json();
    },
    status: () => API.call("/api/v1/status"),
    logs: (n = 200) => API.call(`/api/v1/logs?n=${n}`),
    cancel: () => API.call("/api/v1/cancel", { method: "POST" }),
    clearQueue: () => API.call("/api/v1/queue/clear", { method: "POST" }),
    probeSources: (all = true) => API.call(`/api/v1/sources/probe${all ? "?all=1" : ""}`, { method: "POST" }),
    sources: () => API.call("/api/v1/sources"),
    links: () => API.call("/api/v1/links"),
    previewLink: (url) => API.call("/api/v1/links/preview", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
    }),
    animeSearch: (query, source = "all") => API.call("/api/v1/anime/search", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q: query, source }),
    }),
    animeDetails: (result) => API.call("/api/v1/anime/details", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ result }),
    }),
  };

  /* ------------------------------------------------------------------ toasts */
  function toast(text, kind = "info") {
    const map = { ok: "i-check", bad: "i-alert", info: "i-info", warn: "i-alert" };
    const node = el("div", { class: `toast ${kind}` },
      `${icon(map[kind] || "i-info")}<span>${esc(text)}</span>`);
    $("#toasts").appendChild(node);
    setTimeout(() => {
      node.classList.add("out");
      setTimeout(() => node.remove(), 240);
    }, 3600);
  }

  /* -------------------------------------------------------------- theme/acc */
  const ACCENTS = ["violet", "cyan", "sakura", "emerald", "ember", "gold"];
  const ACCENT_SWATCH = {
    violet: "linear-gradient(135deg,#7c5cff,#22d3ee)",
    cyan: "linear-gradient(135deg,#22d3ee,#7c5cff)",
    sakura: "linear-gradient(135deg,#ff6fae,#a78bfa)",
    emerald: "linear-gradient(135deg,#2fd07f,#22d3ee)",
    ember: "linear-gradient(135deg,#ff8a4c,#ff5470)",
    gold: "linear-gradient(135deg,#f2c14e,#ff9f43)",
  };

  function applyTheme() {
    const resolved = state.theme === "auto"
      ? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark")
      : state.theme;
    document.documentElement.dataset.theme = resolved;
    document.documentElement.dataset.accent = state.accent;
    const meta = $('meta[name="theme-color"]');
    if (meta) meta.content = resolved === "light" ? "#f4f5fb" : "#08090f";
    const btn = $("#btnTheme use");
    if (btn) btn.setAttribute("href", resolved === "light" ? "#i-sun" : "#i-moon");
    $$("#themeSel button").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.theme === state.theme)));
    $$("#accentSel .swatch").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.accent === state.accent)));
  }

  function updateShortcutHints() {
    const isMac = /Mac|iPhone|iPad|iPod/.test(navigator.userAgent || "");
    const shortcut = isMac ? "⌘K" : "Ctrl K";
    const key = $("#paletteOpen kbd");
    if (key) key.textContent = shortcut;
    const tip = $("#sidebarNote code");
    if (tip) tip.textContent = shortcut;
    const search = $("#paletteOpen");
    if (search) search.setAttribute("aria-label", `Search console (${shortcut})`);
  }

  matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => {
    if (state.theme === "auto") applyTheme();
  });

  /* ------------------------------------------------------------- primitives */
  function gauge(pct, { size = 96, width = 9, label = "", unit = "%", color } = {}) {
    const r = (size - width) / 2;
    const c = 2 * Math.PI * r;
    const v = clamp(Number(pct) || 0, 0, 100);
    const off = c * (1 - v / 100);
    const stroke = color || "url(#gaugeGrad)";
    return `
      <div class="gauge" style="width:${size}px;height:${size}px">
        <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" aria-hidden="true">
          <defs><linearGradient id="gaugeGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stop-color="var(--acc)"/><stop offset="100%" stop-color="var(--acc-2)"/>
          </linearGradient></defs>
          <circle class="track" cx="${size / 2}" cy="${size / 2}" r="${r}" stroke-width="${width}"/>
          <circle class="value" cx="${size / 2}" cy="${size / 2}" r="${r}" stroke-width="${width}"
            stroke="${stroke}" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${off.toFixed(2)}"/>
        </svg>
        <div class="center">
          <div class="num">${label || Math.round(v)}</div>
          <div class="unit">${unit}</div>
        </div>
      </div>`;
  }

  function sparkline(values, { width = 96, height = 34, color = "var(--acc)" } = {}) {
    const vals = (values || []).filter((v) => Number.isFinite(v));
    if (vals.length < 2) {
      return `<svg class="spark" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
        <line x1="0" y1="${height / 2}" x2="${width}" y2="${height / 2}"
          stroke="var(--line-strong)" stroke-width="1.5" stroke-dasharray="3 4"/></svg>`;
    }
    const max = Math.max(...vals), min = Math.min(...vals);
    const span = max - min || 1;
    const step = width / (vals.length - 1);
    const pts = vals.map((v, i) => [i * step, height - 3 - ((v - min) / span) * (height - 7)]);
    const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const area = `${line} L${width},${height} L0,${height} Z`;
    const gid = `sp${Math.random().toString(36).slice(2, 8)}`;
    const last = pts[pts.length - 1];
    return `<svg class="spark" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="${color}" stop-opacity="0.28"/>
        <stop offset="100%" stop-color="${color}" stop-opacity="0"/>
      </linearGradient></defs>
      <path d="${area}" fill="url(#${gid})"/>
      <path d="${line}" fill="none" stroke="${color}" stroke-width="1.8"
        stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="2.2" fill="${color}"/>
    </svg>`;
  }

  const pushHist = (key, val, cap = 32) => {
    if (!Number.isFinite(Number(val))) return;
    const arr = state.history[key];
    arr.push(Number(val));
    if (arr.length > cap) arr.shift();
  };

  function kvRows(pairs) {
    return `<div class="kv">${pairs
      .filter((p) => p && p[1] !== undefined && p[1] !== null && p[1] !== "")
      .map(([k, v, cls = ""]) => `
        <div class="kv-row"><span class="kv-key">${esc(k)}</span>
        <span class="kv-val ${cls}">${v}</span></div>`)
      .join("")}</div>`;
  }

  /* kvRows() renders its own .kv wrapper; containers that ARE a .kv (like
     #configBody) need the rows only, or they end up nested and unstyled. */
  function kvRowsInner(pairs) {
    return pairs
      .filter((p) => p && p[1] !== undefined && p[1] !== null && p[1] !== "")
      .map(([k, v, cls = ""]) => `
        <div class="kv-row"><span class="kv-key">${esc(k)}</span>
        <span class="kv-val ${cls}">${v}</span></div>`)
      .join("");
  }

  function setChip(node, kind, text) {
    if (!node) return;
    node.className = `chip ${kind || ""}`.trim();
    node.innerHTML = `<i class="dot"></i>${esc(text)}`;
  }
  function hostOf(url) {
    try { return new URL(url).host; } catch { return String(url || ""); }
  }

  const chipState = (ok, textOk = "healthy", textBad = "issue") =>
    `<span class="chip ${ok ? "ok" : "bad"}"><i class="dot"></i>${esc(ok ? textOk : textBad)}</span>`;

  /* ----------------------------------------------------------------- routing */
  const VIEWS = {
    overview: ["Overview", "Live bot operations"],
    queue: ["Queue", "Pending work and delivered files"],
    activity: ["Activity", "Everything the bot has done"],
    system: ["System", "Host vitals, keep-alive and watchdog"],
    anime: ["Anime search", "Search results and full series details"],
    sources: ["Sources", "Complete source health and catalog tools"],
    links: ["Links", "Safe previews, metadata and link details"],
    commands: ["Commands", "Full Telegram command reference"],
    logs: ["Logs", "Tail of the bot log"],
    settings: ["Settings", "Runtime values · managed in Telegram"],
  };

  function navigate(route, { push = true } = {}) {
    if (!VIEWS[route]) route = "overview";
    state.route = route;
    $$(".view").forEach((v) => (v.hidden = v.id !== `view-${route}`));
    $$(".nav-item").forEach((a) =>
      a.setAttribute("aria-current", a.dataset.view === route ? "page" : "false"));
    const [title, sub] = VIEWS[route];
    $("#pageTitle").textContent = title;
    $("#pageSub").textContent = sub;
    document.title = `AnimeDL — ${title}`;
    if (push && location.hash !== `#/${route}`) history.pushState(null, "", `#/${route}`);
    if (route === "logs") loadLogs();
    if (route === "links") loadLinkHistory();
    // Render the destination immediately — never leave a tab blank until the
    // next poll tick. Anime search also works while the status API is offline.
    if (state.data) render();
    else if (route === "anime") renderAnime();
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  const routeFromHash = () => (location.hash.replace(/^#\/?/, "") || "overview").split("?")[0];

  /* ------------------------------------------------------------------ header */
  function renderHeader(d) {
    const connected = state.connected && d;
    const pill = $("#livePill");
    const degraded = d && (d.status !== "ok");
    pill.dataset.state = !connected ? "offline" : degraded ? "degraded" : "online";
    $("#liveText").textContent = !connected ? "offline"
      : degraded ? (d.status === "degraded" ? "degraded" : d.status)
      : "live";

    if (!d) return;
    $("#brandVersion").textContent = `v${d.version || "?"}`;
    $("#footVersion").textContent = `AnimeDL v${d.version || "?"}`;
    $("#footConn").textContent = `${connectionLabel()} · ${fmtUptime(d.uptime_s)} uptime`;
    $("#connDesc").textContent = state.connected
      ? `${connectionLabel()} connected · last sync ${fmtAgo(Math.floor(state.lastSync / 1000))}`
      : "Disconnected — retrying…";
  }

  /* --------------------------------------------------------------- overview */
  function renderOverview(d) {
    const hour = new Date().getHours();
    const greet = hour < 5 ? "Still up?" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
    $("#heroTitle").textContent = `${greet} 👋`;
    $("#heroSub").textContent = d.task?.active
      ? `Working on “${d.task.name || "a transfer"}” — ${d.queue?.pending || 0} more waiting in the queue.`
      : `Idle and healthy. ${d.queue?.pending || 0} item(s) queued · ${fmtUptime(d.uptime_s)} uptime.`;

    const badges = [];
    badges.push(`<span class="chip ${d.telegram?.connected === false ? "bad" : "ok"}"><i class="dot"></i>Telegram ${d.telegram?.connected === false ? "offline" : "connected"}</span>`);
    const sourceHealth = d.source_health || _sourceSummaryLocal(d.sources || []);
    badges.push(`<span class="chip ${sourceHealth.down ? "bad" : sourceHealth.probed ? "ok" : ""}"><span aria-hidden="true">🩺</span>${esc(sourceHealth.probed || 0)}/${esc(sourceHealth.total || d.sources?.length || 0)} sources probed</span>`);
    badges.push(`<span class="chip acc"><span aria-hidden="true">🔗</span>${esc((d.link_previews || []).length)} previews</span>`);
    badges.push(`<span class="chip acc">${icon("i-bolt")}${d.task?.active ? "transfer active" : "service idle"}</span>`);
    badges.push(`<span class="chip">${icon("i-clock")}up ${esc(fmtUptime(d.uptime_s))}</span>`);
    if (d.system?.disk_percent >= 90) badges.push(`<span class="chip bad">${icon("i-disk")}disk ${Math.round(d.system.disk_percent)}%</span>`);
    if (d.watchdog?.disk_pressure) badges.push(`<span class="chip warn">${icon("i-alert")}disk pressure</span>`);
    $("#heroBadges").innerHTML = badges.join("");

    const taskPct = Number(d.task?.percent);
    $("#heroGauge").innerHTML = d.task?.active && Number.isFinite(taskPct)
      ? gauge(taskPct, { size: 112, width: 10, label: `${Math.round(taskPct)}`, unit: `${esc(d.task.mode || "task")} %` })
      : gauge(Number(d.system?.cpu) || 0, { size: 112, width: 10, label: `${Math.round(Number(d.system?.cpu) || 0)}`, unit: "cpu %" });

    /* KPIs */
    pushHist("down", d.transfer?.total_down_bytes || 0);
    pushHist("queue", d.queue?.pending || 0);
    pushHist("cpu", d.system?.cpu || 0);

    const kpis = [
      {
        label: "Downloaded", icon: "i-dl", emoji: "📥",
        value: fmtBytes(d.transfer?.total_down_bytes),
        foot: `${d.stats?.total_tasks || 0} lifetime tasks`,
        spark: sparkline(state.history.down, { color: "var(--acc)" }),
      },
      {
        label: "Files delivered", icon: "i-up", emoji: "📤",
        value: String(d.transfer?.files_sent ?? 0), small: "files",
        foot: `${fmtBytes(d.stats?.total_uploaded_bytes)} uploaded`,
        spark: sparkline(state.history.queue, { color: "var(--acc-2)" }),
      },
      {
        label: "Queue", icon: "i-queue", emoji: "🗂️",
        value: String(d.queue?.pending ?? 0), small: d.queue?.pending === 1 ? "task" : "tasks",
        foot: d.queue?.current ? "1 running now" : "nothing running",
        spark: sparkline(state.history.queue, { color: "var(--info)" }),
      },
      {
        label: "CPU load", icon: "i-cpu", emoji: "🖥️",
        value: `${Math.round(Number(d.system?.cpu) || 0)}`, small: "%",
        foot: `RAM ${Math.round(Number(d.system?.ram_percent) || 0)}% · disk ${Math.round(Number(d.system?.disk_percent) || 0)}%`,
        spark: sparkline(state.history.cpu, { color: "var(--warn)" }),
      },
    ];

    $("#kpis").innerHTML = kpis.map((k) => `
      <article class="card kpi rich-card">
        <div class="kpi-label"><span class="kpi-emoji" aria-hidden="true">${k.emoji || "✨"}</span>${esc(k.label)}</div>
        <div class="kpi-value">${esc(k.value)}${k.small ? `<small>${esc(k.small)}</small>` : ""}</div>
        <div class="kpi-foot">
          <span class="kpi-delta">${esc(k.foot)}</span>
          ${k.spark}
        </div>
      </article>`).join("");

    /* active task */
    renderTaskCard(d);
    renderVitals(d);
    renderFeed($("#feedPreview"), d.activity, 5);
    renderQueueList($("#queuePreview"), d.queue, 4);
    $("#queueChip").textContent = `${d.queue?.pending ?? 0} queued`;
    const badge = $("#navQueueBadge");
    if (d.queue?.pending > 0) { badge.hidden = false; badge.textContent = d.queue.pending; }
    else badge.hidden = true;
  }

  function renderTaskCard(d) {
    const t = d.task || {};
    const body = $("#taskBody");
    $("#btnCancel").hidden = !t.active;
    if (!t.active) {
      body.innerHTML = `
        <div class="empty">
          ${icon("i-check")}
          <b>No active transfer</b>
          <span>The download service is idle. Send a link or an anime name to the bot to start one.</span>
        </div>`;
      return;
    }
    const pct = Number(t.percent);
    const hasPct = Number.isFinite(pct);
    body.innerHTML = `
      <div class="task">
        <div class="task-ring">
          ${hasPct ? gauge(pct, { size: 104, width: 10, label: `${Math.round(pct)}`, unit: "percent" })
                   : gauge(Number(d.system?.cpu) || 0, { size: 104, width: 10, label: "••", unit: t.mode || "busy" })}
        </div>
        <div class="task-body">
          <div class="task-mode">
            <span class="chip acc">${icon("i-bolt")}${esc(t.mode || "transfer")}</span>
            ${t.type ? `<span class="chip">${esc(t.type)}</span>` : ""}
            <span class="chip">live transfer</span>
          </div>
          <div class="task-name" title="${esc(t.name || "")}">${esc(t.name || "Untitled transfer")}</div>
          <div class="progress ${hasPct ? "" : "indet"}" style="margin-top:12px">
            <i style="width:${hasPct ? clamp(pct, 0, 100) : 35}%"></i>
          </div>
          <div class="task-meta">
            ${metaItem("Speed", t.speed || "—")}
            ${metaItem("ETA", t.eta || "—")}
            ${metaItem("Size", t.total ? `${t.downloaded || "0"} / ${t.total}` : (t.downloaded || "—"))}
            ${metaItem("Elapsed", t.elapsed_human || "—")}
            ${metaItem("Files", t.files_total ? `${t.files_done || 0} / ${t.files_total}` : "—")}
          </div>
        </div>
      </div>`;
  }
  const metaItem = (k, v) =>
    `<div class="meta-item"><span class="meta-k">${esc(k)}</span><span class="meta-v">${esc(v)}</span></div>`;

  function renderVitals(d) {
    const s = d.system || {};
    const cpu = Number(s.cpu) || 0, ram = Number(s.ram_percent) || 0, disk = Number(s.disk_percent) || 0;
    pushHist("ram", ram); pushHist("disk", disk);
    const cell = (name, pct, meta) => `
      <div class="vital">
        ${gauge(pct, { size: 84, width: 8, label: `${Math.round(pct)}`, unit: "%" })}
        <div class="vital-name">${esc(name)}</div>
        <div class="vital-meta">${meta}</div>
      </div>`;
    $("#vitals").innerHTML = [
      cell("CPU", cpu, `${s.cpu_cores || "—"} cores`),
      cell("RAM", ram, `${fmtBytes(s.ram_used)} / ${fmtBytes(s.ram_total)}`),
      cell("Disk", disk, `${fmtBytes(s.disk_free)} free`),
    ].join("");
    $("#vitalsHint").textContent = `Process RSS ${fmtBytes(d.watchdog?.mem_rss_mb ? d.watchdog.mem_rss_mb * 1024 * 1024 : s.process_rss)} · load ${s.load ?? "—"}`;
  }

  /* ------------------------------------------------------------------- queue */
  function renderQueueList(target, queue, limit = Infinity) {
    const items = (queue?.items || []).slice(0, limit);
    if (!items.length) {
      target.innerHTML = `
        <div class="empty">
          ${icon("i-queue")}
          <b>Queue is empty</b>
          <span>Nothing waiting. New tasks appear here the moment they're added.</span>
        </div>`;
      return;
    }
    target.innerHTML = items.map((it) => `
      <div class="row">
        <span class="row-idx">${it.index}</span>
        <div class="row-main">
          <div class="row-title" title="${esc(it.first_link || it.title || "")}">${esc(it.title || it.first_link || "Queued task")}</div>
          <div class="row-sub">${esc(it.mode || "leech")}${it.links ? ` · ${it.links} link${it.links > 1 ? "s" : ""}` : ""}${it.added_at ? ` · added ${fmtAgo(it.added_at)}` : ""}</div>
        </div>
        <div class="row-meta">${safeWebUrl(it.first_link) ? `<button type="button" class="btn sm ghost" data-preview-url="${esc(it.first_link)}" aria-label="Preview ${esc(it.title || it.first_link)}">🔗 Preview</button>` : ""}<span class="chip">${esc(it.mode || "leech")}</span></div>
      </div>`).join("");
  }

  function renderQueueView(d) {
    $("#qPending").textContent = String(d.queue?.pending ?? 0);
    $("#qCurrent").textContent = d.queue?.current ? "running" : "idle";
    $("#qFiles").textContent = String(d.transfer?.files_sent ?? 0);
    renderQueueList($("#queueList"), d.queue);
    const files = d.transfer?.files || [];
    const t = $("#sentList");
    if (!files.length) {
      t.innerHTML = `<div class="empty">${icon("i-clip")}<b>No files yet</b>
        <span>Completed uploads are listed here for this session.</span></div>`;
    } else {
      t.innerHTML = files.slice().reverse().map((f, i) => `
        <div class="row">
          <span class="row-idx">${files.length - i}</span>
          <div class="row-main">
            <div class="row-title" title="${esc(f.name)}">${esc(f.name || "file")}</div>
            <div class="row-sub">${esc(f.size_human || fmtBytes(f.size))}${f.chat ? ` · ${esc(f.chat)}` : ""}</div>
          </div>
          <div class="row-meta">${chipState(true, "sent", "sent")}</div>
        </div>`).join("");
    }
  }

  /* ---------------------------------------------------------------- activity */
  function renderFeed(target, activity, limit = Infinity) {
    const items = (activity || [])
      .filter((a) => state.feedFilter === "all" || a.level === state.feedFilter)
      .slice(0, limit);
    if (!items.length) {
      target.innerHTML = `<div class="empty">${icon("i-scroll")}<b>Nothing yet</b>
        <span>Bot events — starts, warnings, transfers — stream in here.</span></div>`;
      return;
    }
    target.innerHTML = items.map((a) => `
      <div class="feed-item">
        <i class="feed-dot ${esc(a.level || "info")}"></i>
        <div class="feed-body">
          <div class="feed-text">${esc(neutralize(a.text))}</div>
          <div class="feed-time">${esc(fmtTime(a.ts))} · ${esc(fmtAgo(a.ts))}</div>
        </div>
      </div>`).join("");
  }

  /* ------------------------------------------------------------------ system */
  function renderSystem(d) {
    try { return renderSystemUnsafe(d); }
    catch (err) { console.error("[console] renderSystem failed:", err); }
  }

  function renderSystemUnsafe(d) {
    const s = d.system || {};
    const bigGauge = (target, pct, unit, note) => {
      target.innerHTML = `
        <div style="display:flex;justify-content:center;padding:6px 0 14px">
          ${gauge(pct, { size: 148, width: 13, label: `${Math.round(pct)}`, unit })}
        </div>`;
      void note;
    };
    bigGauge($("#sysCpu"), Number(s.cpu) || 0, "cpu %", `${s.cpu_cores || "—"} cores · load ${s.load ?? "—"}`);
    bigGauge($("#sysRam"), Number(s.ram_percent) || 0, "ram %", `${fmtBytes(s.ram_used)} of ${fmtBytes(s.ram_total)}`);
    bigGauge($("#sysDisk"), Number(s.disk_percent) || 0, "disk %", `${fmtBytes(s.disk_free)} free of ${fmtBytes(s.disk_total)}`);
    $("#sysCpuNote").textContent = `${s.cpu_cores || "—"} cores · load ${s.load ?? "—"}`;
    $("#sysRamNote").textContent = `${fmtBytes(s.ram_used)} of ${fmtBytes(s.ram_total)}`;
    $("#sysDiskNote").textContent = `${fmtBytes(s.disk_free)} free of ${fmtBytes(s.disk_total)}`;

    const ka = d.keepalive || {};
    setChip($("#kaChip"), ka.enabled === false ? "" : ka.failed_pings ? "warn" : "ok",
      ka.enabled === false ? "disabled" : ka.failed_pings ? "flaky" : "pinging");
    $("#kaBody").innerHTML = kvRows([
      ["Total pings", esc(ka.total_pings ?? "—")],
      ["Failed", `<span class="${ka.failed_pings ? "warn-t" : "ok-t"}">${esc(ka.failed_pings ?? "—")}</span>`],
      ["Last success", ka.last_ok_ago_s != null ? `${esc(ka.last_ok_ago_s)}s ago` : "pending"],
      ["Interval", ka.interval ? `${esc(ka.interval)}s` : "—"],
      ["External URL", ka.external_url
        ? `<a href="${esc(ka.external_url)}" target="_blank" rel="noopener">${esc(hostOf(ka.external_url))}</a>`
        : `<span class="bad-t">not set</span>`],
      ["Last error", ka.last_error ? `<span class="warn-t">${esc(ka.last_error)}</span>` : "none"],
    ]);

    const wd = d.watchdog || {};
    setChip($("#wdChip"), wd.disk_pressure ? "warn" : "ok",
      wd.disk_pressure ? "pressure" : "watching");
    $("#wdBody").innerHTML = kvRows([
      ["Checks run", esc(wd.checks ?? "—")],
      ["Interval", wd.interval ? `${esc(wd.interval)}s` : "—"],
      ["Process RSS", wd.mem_rss_mb != null ? `${esc(wd.mem_rss_mb)} MB` : "—"],
      ["Memory guard", `<span class="${wd.mem_action === "ok" || !wd.mem_action ? "ok-t" : "warn-t"}">${esc(wd.mem_action || "ok")}</span>`],
      ["Disk free", wd.disk_free_mb != null ? fmtBytes(wd.disk_free_mb * 1024 * 1024) : "—"],
      ["Stall actions", esc(wd.stall_actions ?? 0)],
      ["Restarts", esc(wd.restarts ?? 0)],
      ["Heartbeat", wd.heartbeat_age_s != null ? `${esc(wd.heartbeat_age_s)}s ago` : "—"],
    ]);

    $("#rtBody").innerHTML = kvRows([
      ["Version", `<code>v${esc(d.version || "?")}</code>`],
      ["Uptime", esc(fmtUptime(d.uptime_s))],
      ["Started", d.started_at ? esc(d.started_at) : "—"],
      ["Status", d.status === "ok" ? `<span class="ok-t">healthy</span>` : `<span class="warn-t">${esc(d.status)}</span>`],
      ["Telegram", d.telegram?.connected === false ? `<span class="bad-t">offline</span>` : `<span class="ok-t">connected</span>`],
      ["Bot user", d.telegram?.username ? `<a href="https://t.me/${esc(d.telegram.username)}" target="_blank" rel="noopener">@${esc(d.telegram.username)}</a>` : "—"],
      ["Host", d.session?.host ? esc(d.session.host) : "—"],
      ["Platform", d.session?.platform ? esc(d.session.platform) : "—"],
    ]);

    const tg = d.telegram || {};
    setChip($("#fwChip"), "acc", tg.connected ? "connected" : "connecting");
    $("#fwBody").innerHTML = kvRows([
      ["Connection", tg.connected ? `<span class="ok-t">ready</span>` : `<span class="warn-t">connecting…</span>`],
      ["Client workers", esc(tg.workers || "—")],
      ["Automatic retry", tg.sleep_threshold ? `${esc(tg.sleep_threshold)}s` : "off"],
      ["Session", tg.connected ? `<span class="ok-t">connected</span>` : `<span class="warn-t">connecting…</span>`],
    ]);

    $("#tpBody").innerHTML = kvRows([
      ["Downloaded (session)", fmtBytes(d.transfer?.total_down_bytes)],
      ["Uploaded (session)", fmtBytes(d.stats?.total_uploaded_bytes)],
      ["Lifetime downloaded", fmtBytes(d.stats?.total_downloaded_bytes)],
      ["Files delivered", esc(d.transfer?.files_sent ?? 0)],
      ["Failed tasks", `<span class="${d.stats?.failed_tasks ? "warn-t" : "ok-t"}">${esc(d.stats?.failed_tasks ?? 0)}</span>`],
      ["Queue depth", esc(d.queue?.pending ?? 0)],
    ]);
  }

  /* -------------------------------------------------------------- anime search */
  function animeMetadata(detail) {
    return detail?.details || detail?.result || detail || {};
  }

  function renderAnimeDetails(detail) {
    if (detail?.loading) {
      return `<article class="card rich-card anime-detail-card"><div class="empty">
        <span class="empty-emoji loading-emoji" aria-hidden="true">✨</span>
        <b>Opening full details…</b><span>${esc(detail.title || "Selected anime")}</span></div></article>`;
    }
    const data = animeMetadata(detail);
    const title = data.title || detail.title || "Untitled anime";
    const image = safeWebUrl(data.cover || data.image);
    const canonical = safeWebUrl(data.canonical || data.url);
    const description = data.description || "";
    const genres = Array.isArray(data.genres) ? data.genres.join(", ") : (data.genres || "");
    const episodes = Array.isArray(data.episodes) ? data.episodes : [];
    const rows = [
      ["Source", esc(data.source || data.site || "AnimeDL")],
      ["Type", esc(data.type || "ANIME")],
      ["Year", esc(data.year)],
      ["Rating", esc(data.rating)],
      ["Status", esc(data.status)],
      ["Episodes", esc(data.episode_count)],
      ["Genres", esc(genres)],
      ["Provider", esc(data.provider)],
      ["Result ID", `<code>${esc(data.id)}</code>`],
    ].filter((row) => row[1] !== undefined && row[1] !== null && row[1] !== "");
    const episodePageCount = Math.max(1, Math.ceil(episodes.length / state.animeEpisodePageSize));
    state.animeEpisodePage = Math.max(0, Math.min(state.animeEpisodePage, episodePageCount - 1));
    const episodeStart = state.animeEpisodePage * state.animeEpisodePageSize;
    const visibleEpisodes = episodes.slice(episodeStart, episodeStart + state.animeEpisodePageSize);
    const episodeRows = visibleEpisodes.map((episode, offset) => {
      const index = episodeStart + offset;
      const item = episode || {};
      const number = item.num || item.number || item.ep_number || index + 1;
      return `<div class="anime-episode-row"><span>${esc(number)}</span><b>${esc(item.title || `Episode ${number}`)}</b></div>`;
    }).join("");
    const reportedEpisodes = Number(data.episode_count || episodes.length || 0);
    const totalEpisodes = Number.isFinite(reportedEpisodes) && reportedEpisodes >= 0
      ? reportedEpisodes : episodes.length;
    const episodeNavigation = episodePageCount > 1 ? `<div class="anime-pagination anime-episode-pagination"><button type="button" class="btn sm ghost" data-anime-episode-page="${state.animeEpisodePage - 1}" ${state.animeEpisodePage === 0 ? "disabled" : ""}>← Previous episodes</button><span>Episodes ${episodeStart + 1}–${episodeStart + visibleEpisodes.length} of ${episodes.length}</span><button type="button" class="btn sm ghost" data-anime-episode-page="${state.animeEpisodePage + 1}" ${state.animeEpisodePage + 1 >= episodePageCount ? "disabled" : ""}>Next episodes →</button></div>` : "";
    return `<article class="card rich-card anime-detail-card">
      <div class="anime-detail-hero ${image ? "has-image" : ""}">
        ${image ? `<img class="anime-cover" src="${esc(image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<div class="anime-cover-fallback" aria-hidden="true">🎬</div>`}
        <div class="anime-detail-heading">
          <div class="link-eyebrow"><span aria-hidden="true">ℹ️</span> Full result details</div>
          <h3>${esc(title)}</h3>
          <div class="link-actions">
            <button type="button" class="btn sm ghost" data-anime-back>← Back to results</button>
            ${canonical ? `<a class="btn sm primary" href="${esc(canonical)}" target="_blank" rel="noopener noreferrer">Open source ↗</a>` : ""}
          </div>
        </div>
      </div>
      ${description ? `<details class="rich-details" open><summary><span aria-hidden="true">📖</span> Synopsis</summary><p class="anime-synopsis">${esc(description)}</p></details>` : ""}
      <details class="rich-details" open><summary><span aria-hidden="true">📋</span> Metadata <span class="chip">${rows.length} fields</span></summary><div class="kv">${kvRowsInner(rows)}</div></details>
      ${episodes.length ? `<details class="rich-details"><summary><span aria-hidden="true">📺</span> Episodes <span class="chip">${esc(totalEpisodes)}</span></summary><div class="anime-episode-list">${episodeRows}</div>${episodeNavigation}${totalEpisodes > episodes.length ? `<p class="card-hint">Showing ${episodes.length} episode(s) supplied by this source. Open the source for the complete list.</p>` : ""}</details>` : ""}
      ${detail.error ? `<div class="anime-warning" role="status">${esc(detail.error)}</div>` : ""}
    </article>`;
  }

  function renderAnimeSourceFilter() {
    const select = $("#animeSourceFilter");
    if (!select) return;
    const sources = (state.data?.sources || []).filter((source) => !source.adult && !(source.disabled || source.enabled === false));
    const current = sources.some((source) => source.key === state.animeSource) ? state.animeSource : "all";
    state.animeSource = current;
    select.innerHTML = `<option value="all">🌐 All enabled sources (${sources.length})</option>` +
      sources.map((source) => `<option value="${esc(source.key)}">${esc(source.label || source.name || source.key)}</option>`).join("");
    select.value = current;
  }

  function animeCardMeta(result) {
    const bits = [];
    if (result.type) bits.push(String(result.type).toUpperCase());
    if (result.year) bits.push(String(result.year));
    if (result.rating) bits.push(`★ ${result.rating}`);
    if (result.episode_count) bits.push(`${result.episode_count} ep`);
    return bits;
  }

  function renderAnimeResults() {
    const host = $("#animeSearchResults");
    const detailsHost = $("#animeDetails");
    if (state.animeDetails) {
      host.innerHTML = "";
      detailsHost.innerHTML = renderAnimeDetails(state.animeDetails);
      return;
    }
    detailsHost.innerHTML = "";
    if (state.animeLoading) {
      host.innerHTML = `<div class="anime-results-head"><div><b>${esc(state.animeQuery)}</b><span>Searching enabled sources in parallel…</span></div><span class="chip acc">Live search</span></div>
        <div class="anime-result-grid" aria-busy="true">${Array.from({ length: 6 }, () => `<div class="anime-result anime-result-skeleton" aria-hidden="true"><span class="anime-result-poster skeleton-block"></span><span class="anime-result-body"><span class="skeleton-line wide"></span><span class="skeleton-line"></span><span class="skeleton-line short"></span></span></div>`).join("")}</div>`;
      return;
    }
    if (!state.animeQuery) {
      host.innerHTML = `<div class="empty"><span class="empty-emoji" aria-hidden="true">🎬</span><b>Find your next anime</b><span>Search above, then tap one result for its full details.</span></div>`;
      return;
    }
    if (!state.animeResults.length) {
      host.innerHTML = `<div class="empty anime-error"><span class="empty-emoji" aria-hidden="true">🔎</span><b>No matching anime</b><span>${esc(state.animeError || "Try another title or pick a different source.")}</span>${state.animeQuery ? `<button type="button" class="btn sm ghost" data-anime-retry>↻ Try again</button>` : ""}</div>`;
      return;
    }
    const pageCount = Math.max(1, Math.ceil(state.animeResults.length / state.animePageSize));
    state.animePage = Math.max(0, Math.min(state.animePage, pageCount - 1));
    const start = state.animePage * state.animePageSize;
    const visible = state.animeResults.slice(start, start + state.animePageSize);
    host.innerHTML = `<div class="anime-results-head"><div><b>${esc(state.animeQuery)}</b><span>${state.animeResults.length} result(s) · page ${state.animePage + 1}/${pageCount}</span></div><span class="chip acc">Tap for full details</span></div>
      <div class="anime-result-grid">${visible.map((result, offset) => {
        const index = start + offset;
        const title = result.title || result.id || "Untitled";
        const source = result.source || result.site || result.provider || "AnimeDL";
        const image = safeWebUrl(result.cover || result.poster || result.image);
        const meta = animeCardMeta(result);
        const synopsis = result.description ? String(result.description).replace(/\s+/g, " ").trim().slice(0, 150) : "";
        return `<button type="button" class="anime-result" data-anime-index="${index}">
          <span class="anime-result-poster">${image ? `<img src="${esc(image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="anime-result-fallback" aria-hidden="true">${esc((title || "?").charAt(0).toUpperCase())}</span>`}</span>
          <span class="anime-result-body">
            <b>${esc(title)}</b>
            <span class="anime-result-tags"><span class="chip acc source-chip">${esc(source)}</span>${meta.map((item) => `<span class="chip">${esc(item)}</span>`).join("")}${result.adult ? `<span class="chip warn">🔞 18+</span>` : ""}</span>
            ${synopsis ? `<small>${esc(synopsis)}</small>` : `<small>${esc(source)} · ${esc(result.type || "ANIME")}</small>`}
          </span>
          <span class="anime-result-action">Details →</span>
        </button>`;
      }).join("")}</div>
      ${pageCount > 1 ? `<div class="anime-pagination"><button type="button" class="btn sm ghost" data-anime-page="${state.animePage - 1}" ${state.animePage === 0 ? "disabled" : ""}>← Previous</button><span>Page ${state.animePage + 1} of ${pageCount}</span><button type="button" class="btn sm ghost" data-anime-page="${state.animePage + 1}" ${state.animePage + 1 >= pageCount ? "disabled" : ""}>Next →</button></div>` : ""}`;
  }

  function renderAnime() {
    renderAnimeSourceFilter();
    const status = $("#animeSearchStatus");
    if (status) {
      if (state.animeLoading) status.textContent = `Searching for “${state.animeQuery}”…`;
      else if (state.animeDetails) status.textContent = "Full details for the selected result.";
      else if (state.animeQuery) status.textContent = `${state.animeResults.length} result(s) for “${state.animeQuery}”.`;
      else status.textContent = "Search across enabled anime sources, or pick one above.";
    }
    renderAnimeResults();
  }

  async function searchAnime(query) {
    query = String(query || "").trim();
    if (!query) { toast("Enter an anime title", "info"); return; }
    const requestId = ++state.animeSearchSeq;
    ++state.animeDetailsSeq;  // invalidate any details request from the old search
    state.animeQuery = query;
    state.animeResults = [];
    state.animePage = 0;
    state.animeDetails = null;
    state.animeError = "";
    state.animeLoading = true;
    const filter = $("#animeSourceFilter");
    if (filter) state.animeSource = filter.value || "all";
    renderAnime();
    const button = $("#btnAnimeSearch");
    if (button) { button.disabled = true; button.setAttribute("aria-busy", "true"); }
    try {
      const response = await API.animeSearch(query, state.animeSource || "all");
      if (requestId !== state.animeSearchSeq) return;
      state.animeResults = Array.isArray(response.results) ? response.results : [];
      if (!state.animeResults.length) state.animeError = "No results were returned by the configured sources.";
    } catch (error) {
      if (requestId === state.animeSearchSeq) state.animeError = error.message || String(error);
    } finally {
      if (requestId === state.animeSearchSeq) {
        state.animeLoading = false;
        if (button) { button.disabled = false; button.removeAttribute("aria-busy"); }
        renderAnime();
      }
    }
  }

  async function openAnimeDetails(index) {
    const row = state.animeResults[index];
    if (!row) return;
    const requestId = ++state.animeDetailsSeq;
    state.animeEpisodePage = 0;
    state.animeDetails = { ...row, loading: true };
    renderAnime();
    try {
      const response = await API.animeDetails(row);
      const details = response.details || response.result || row;
      // Do not overwrite a newer selection or an older request for the same id.
      if (requestId === state.animeDetailsSeq && state.animeDetails && state.animeDetails.id === row.id) {
        state.animeDetails = { ...row, ...details };
      }
    } catch (error) {
      if (requestId === state.animeDetailsSeq && state.animeDetails && state.animeDetails.id === row.id) {
        state.animeDetails = { ...row, error: `Extra metadata unavailable: ${error.message || error}` };
      }
    }
    if (requestId === state.animeDetailsSeq) renderAnime();
  }

  /* ----------------------------------------------------------------- sources */
  const SOURCE_FAIL_HINT = "unreachable";
  const SOURCE_EMOJI = { good: "✅", shaky: "🟡", down: "🔴", restricted: "🔒", unknown: "❓", disabled: "⛔" };

  function sourceState(source) {
    if (source.disabled || source.enabled === false) return "disabled";
    if (source.state) return source.state;
    if (source.adult) return "restricted";
    if (!source.probed && (source.probe === "not_probed" || /not probed/i.test(source.note || ""))) return "unknown";
    return source.ok ? "good" : source.breaker ? "down" : "shaky";
  }

  function renderSources(d) {
    const sources = d.sources || [];
    const health = d.source_health || _sourceSummaryLocal(sources);
    const query = (state.sourceQuery || "").trim().toLowerCase();
    const filter = state.sourceFilter || "all";
    const visible = sources.filter((source) => {
      const stateName = sourceState(source);
      const haystack = `${source.label || ""} ${source.name || ""} ${source.id || ""} ${source.host || ""}`.toLowerCase();
      const matchesFilter = filter === "all" || stateName === filter
        || (filter === "enabled" && stateName !== "disabled")
        || (filter === "adult" && Boolean(source.adult));
      return (!query || haystack.includes(query)) && matchesFilter;
    });

    const disabledCount = health.disabled ?? sources.filter((source) => sourceState(source) === "disabled").length;
    const enabledCount = health.enabled ?? Math.max(0, (health.total ?? sources.length) - disabledCount);
    const kpis = [
      { label: "Configured", value: health.total ?? sources.length, note: `${enabledCount} enabled · ${disabledCount} disabled`, emoji: "🗂️", kind: "" },
      { label: "Healthy", value: health.good || 0, note: `${health.probed || 0} live probes`, emoji: "✅", kind: "ok" },
      { label: "Attention", value: (health.shaky || 0) + (health.down || 0), note: `${health.down || 0} down · ${health.shaky || 0} shaky`, emoji: "🟡", kind: "warn" },
      { label: "Not probed", value: health.unknown || 0, note: `${health.restricted || 0} restricted · ${disabledCount} disabled`, emoji: "❓", kind: "" },
    ];
    $("#sourceKpis").innerHTML = kpis.map((kpi) => `
      <article class="card kpi rich-card source-kpi ${kpi.kind}">
        <div class="kpi-label"><span aria-hidden="true">${kpi.emoji}</span>${esc(kpi.label)}</div>
        <div class="kpi-value">${esc(kpi.value)}</div>
        <div class="kpi-foot"><span class="kpi-delta">${esc(kpi.note)}</span></div>
      </article>`).join("");

    const list = $("#sourceList");
    if (!sources.length) {
      list.innerHTML = `<div class="empty"><span class="empty-emoji" aria-hidden="true">🛰️</span><b>No source registry</b>
        <span>The catalog could not be loaded. Existing download behavior is unchanged.</span></div>`;
    } else if (!visible.length) {
      list.innerHTML = `<div class="empty"><span class="empty-emoji" aria-hidden="true">🔎</span><b>No matching sources</b>
        <span>Try a different name, host, or health filter.</span></div>`;
    } else {
      list.innerHTML = visible.map((source) => {
        const stateName = sourceState(source);
        const label = source.label || source.name || source.id;
        const disabled = stateName === "disabled";
        const note = disabled ? `disabled · ${source.disabled_reason || "failed live audit"}` : (source.note || (source.probed ? (source.ok ? "reachable" : SOURCE_FAIL_HINT) : "not probed yet"));
        return `<div class="row source-row state-${esc(stateName)}" data-source-id="${esc(source.id)}">
          <span class="source-emoji" aria-hidden="true">${SOURCE_EMOJI[stateName] || "❓"}</span>
          <div class="row-main">
            <div class="row-title">${esc(label)} ${source.adult ? `<span class="chip warn">🔒 18+</span>` : ""} ${disabled ? `<span class="chip bad">⛔ disabled</span>` : ""}</div>
            <div class="row-sub">${esc(note)}${source.host ? ` · ${esc(source.host)}` : ""}</div>
          </div>
          <div class="row-meta">
            ${source.latency_ms != null ? `<span class="chip">${Math.round(source.latency_ms)} ms</span>` : ""}
            ${source.breaker ? `<span class="chip warn">breaker open</span>` : ""}
            <span class="chip ${stateName === "good" ? "ok" : stateName === "down" || stateName === "disabled" ? "bad" : stateName === "shaky" ? "warn" : ""}">${SOURCE_EMOJI[stateName] || "❓"} ${esc(stateName)}</span>
            ${disabled ? "" : `<button type="button" class="btn sm ghost source-probe" data-source-probe="${esc(source.id)}" aria-label="Probe ${esc(label)}">↻</button>`}
          </div>
        </div>`;
      }).join("");
    }
    $("#sourceVisibleCount").textContent = `${visible.length} of ${sources.length} shown`;

    const serviceHealth = d.service_health || {};
    const serviceTotal = Math.max(0, Number(serviceHealth.total) || 0);
    const readyServices = Math.max(0, Number(serviceHealth.ready) || 0);
    const serviceReady = serviceTotal > 0 && readyServices === serviceTotal;
    $("#serviceList").innerHTML = serviceTotal
      ? `<div class="row service-summary">
          <span class="source-emoji" aria-hidden="true">${serviceReady ? "✅" : "⚠️"}</span>
          <div class="row-main">
            <div class="row-title">${readyServices}/${serviceTotal} services ready</div>
            <div class="row-sub">Internal components are managed automatically. Downloads continue with fallback when needed.</div>
          </div>
          <div class="row-meta">${chipState(serviceReady, "ready", "attention")}</div>
        </div>`
      : `<div class="empty"><span class="empty-emoji" aria-hidden="true">🛠️</span><b>Service health unavailable</b><span>Download status will appear here when the service reports in.</span></div>`;

    $("#configBody").innerHTML = kvRowsInner([
      ["Anime sources", `${esc((health.good || 0))} healthy / ${esc(enabledCount)} enabled / ${esc(health.total ?? sources.length)} total`],
      ["Disabled sources", `${esc(disabledCount)} skipped during search`],
      ["Anime catalog", esc(d.catalog?.sources ?? sources.length)],
      ["Live probes", esc(health.probed || 0)],
      ["Mongo", d.session?.mongo ? `<span class="ok-t">connected</span>` : `<span class="warn-t">unknown</span>`],
      ["Upload mode", esc(d.settings?.stream_upload || "media")],
      ["Convert video", esc(d.settings?.convert_video ?? "—")],
      ["Output", esc(String(d.settings?.video_out || "mp4").toUpperCase())],
      ["Split", esc(d.settings?.split_video ?? "—")],
      ["Pictures", esc(d.settings?.file_picture_mode || "Auto")],
      ["Metadata", d.settings?.metadata_enabled ? "on" : "off"],
      ["Thumbnail", d.settings?.thumbnail ? "on" : "off"],
      ["Auto delete", d.settings?.auto_delete ? `${esc(d.settings.auto_delete_delay)}s` : "off"],
      ["Bandwidth limit", esc(d.settings?.bandwidth_limit || "unlimited")],
      ["Config", configHealthChip(d.config)],
    ]);
    decorateRichUI();
  }

  function _sourceSummaryLocal(sources) {
    return {
      total: sources.length,
      good: sources.filter((source) => sourceState(source) === "good").length,
      shaky: sources.filter((source) => sourceState(source) === "shaky").length,
      down: sources.filter((source) => sourceState(source) === "down").length,
      unknown: sources.filter((source) => sourceState(source) === "unknown").length,
      restricted: sources.filter((source) => sourceState(source) === "restricted").length,
      disabled: sources.filter((source) => sourceState(source) === "disabled").length,
      enabled: sources.filter((source) => sourceState(source) !== "disabled").length,
      probed: sources.filter((source) => source.probed).length,
    };
  }

  function configHealthChip(cfg) {
    if (!cfg) return `<span class="dim-t">unknown</span>`;
    const problems = (cfg.problems || []).length;
    const missing = (cfg.missing || []).length;
    if (!problems && !missing) return `<span class="ok-t">healthy</span>`;
    const bits = [];
    if (problems) bits.push(`${problems} warning${problems === 1 ? "" : "s"}`);
    if (missing) bits.push(`${missing} missing`);
    return `<span class="warn-t" title="${esc((cfg.problems || []).join(" · ") || "required settings unset")}">${esc(bits.join(" · "))}</span>`;
  }

  /* ------------------------------------------------------------------- links */
  function safeWebUrl(value) {
    const raw = String(value || "").trim();
    if (!raw) return "";
    try {
      const url = new URL(raw.startsWith("//") ? `${location.protocol}${raw}` : raw);
      return url.protocol === "http:" || url.protocol === "https:" ? url.href : "";
    } catch { return ""; }
  }

  function renderLinkCard(preview) {
    if (!preview) return "";
    if (preview.error) {
      return `<article class="card rich-card link-card link-error"><div class="card-head"><div class="card-title"><span class="title-emoji" aria-hidden="true">⚠️</span> Preview unavailable</div></div><p class="rich-lead">${esc(preview.error)}</p><code>${esc(preview.url || "")}</code></article>`;
    }
    if (preview.loading) {
      return `<article class="card rich-card link-card"><div class="empty"><span class="empty-emoji loading-emoji" aria-hidden="true">✨</span><b>Reading public metadata…</b><span>${esc(preview.url || "")}</span></div></article>`;
    }
    const metadata = preview.metadata || preview || {};
    const title = metadata.title || preview.url || "Untitled link";
    const image = safeWebUrl(metadata.image);
    const canonical = safeWebUrl(metadata.canonical || metadata.url || preview.url);
    const keywords = Array.isArray(metadata.keywords) ? metadata.keywords.join(", ") : metadata.keywords;
    const genres = Array.isArray(metadata.genres) ? metadata.genres.join(", ") : metadata.genres;
    const rows = [
      ["Site", esc(metadata.site_name || hostOf(preview.url || metadata.url))],
      ["Type", esc(metadata.type)],
      ["Canonical", canonical ? `<a href="${esc(canonical)}" target="_blank" rel="noopener noreferrer">${esc(hostOf(canonical))}</a>` : ""],
      ["Author", esc(metadata.author)],
      ["Published", esc(metadata.published)],
      ["Modified", esc(metadata.modified)],
      ["Year", esc(metadata.year)],
      ["Rating", esc(metadata.rating)],
      ["Duration", esc(metadata.duration)],
      ["Keywords", esc(keywords)],
      ["Genres", esc(genres)],
    ].filter((row) => row[1] !== undefined && row[1] !== null && row[1] !== "");
    const related = (Array.isArray(preview.links) ? preview.links : []).filter((link) => link && safeWebUrl(link.url)).slice(0, 12);
    const media = (Array.isArray(preview.media) ? preview.media : []).filter((item) => item && safeWebUrl(item.url)).slice(0, 8);
    return `<article class="card rich-card link-card">
      <div class="link-card-hero ${image ? "has-image" : ""}">
        ${image ? `<img class="link-cover" src="${esc(image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<div class="link-cover-fallback" aria-hidden="true">🎬</div>`}
        <div class="link-card-heading">
          <div class="link-eyebrow"><span aria-hidden="true">🔗</span>${esc(metadata.site_name || hostOf(preview.url || metadata.url) || "web preview")}</div>
          <h3>${esc(title)}</h3>
          ${metadata.description ? `<p>${esc(metadata.description)}</p>` : ""}
          <div class="link-actions">
            ${canonical ? `<a class="btn sm primary" href="${esc(canonical)}" target="_blank" rel="noopener noreferrer">Open original ↗</a>` : ""}
            <button type="button" class="btn sm ghost" data-copy-url="${esc(preview.url || metadata.url || "")}">Copy URL</button>
          </div>
        </div>
      </div>
      <details class="rich-details" open>
        <summary><span aria-hidden="true">📋</span> Metadata & details <span class="chip">${rows.length} fields</span></summary>
        <div class="kv">${kvRowsInner(rows)}</div>
      </details>
      ${related.length ? `<details class="rich-details"><summary><span aria-hidden="true">🧭</span> Related links <span class="chip">${related.length}</span></summary><div class="link-related">${related.map((link) => `<a href="${esc(safeWebUrl(link.url))}" target="_blank" rel="noopener noreferrer"><span>${esc(link.text || hostOf(link.url))}</span><small>${esc(hostOf(link.url))}</small></a>`).join("")}</div></details>` : ""}
      ${media.length ? `<details class="rich-details"><summary><span aria-hidden="true">🎞️</span> Media discovered <span class="chip">${media.length}</span></summary><div class="media-list">${media.map((item) => `<a href="${esc(safeWebUrl(item.url))}" target="_blank" rel="noopener noreferrer"><span aria-hidden="true">${item.type === "video" ? "▶️" : "🖼️"}</span>${esc(hostOf(item.url))}</a>`).join("")}</div></details>` : ""}
    </article>`;
  }

  function renderLinks(d) {
    const previewData = d?.link_previews || state.data?.link_previews || [];
    const previews = Array.isArray(previewData) ? previewData.filter(Boolean) : [];
    const active = state.activePreview;
    $("#linkPreviewResult").innerHTML = active ? renderLinkCard(active) : "";
    const history = $("#linkHistory");
    if (!previews.length) {
      history.innerHTML = `<div class="empty"><span class="empty-emoji" aria-hidden="true">🔗</span><b>No previews yet</b><span>Paste a public link above. Previews stay in this dashboard session.</span></div>`;
      return;
    }
    history.innerHTML = `<div class="link-history-grid">${previews.map((preview) => {
      const metadata = preview.metadata || preview;
      const url = safeWebUrl(preview.url || metadata.url);
      return `<button type="button" class="history-card" data-preview-url="${esc(url)}">
        <span class="history-emoji" aria-hidden="true">${metadata.image ? "🖼️" : "🔗"}</span>
        <span class="history-body"><b>${esc(metadata.title || hostOf(url) || "Link preview")}</b><small>${esc(hostOf(url))}</small></span><span aria-hidden="true">↗</span>
      </button>`;
    }).join("")}</div>`;
  }

  async function previewLink(url) {
    url = String(url || "").trim();
    if (!url) { toast("Paste a link first", "info"); return; }
    if (!safeWebUrl(url)) { toast("Only HTTP and HTTPS links are supported", "bad"); return; }
    state.activePreview = { url, loading: true };
    $("#linkPreviewStatus").textContent = "Fetching public metadata…";
    const button = $("#btnLinkPreview");
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    renderLinks(state.data);
    try {
      const response = await API.previewLink(url);
      const preview = response.preview || response;
      if (!preview || typeof preview !== "object") throw new Error("Invalid preview response");
      state.activePreview = preview;
      const existing = (Array.isArray(state.data?.link_previews) ? state.data.link_previews : []).filter((item) => item && item.url !== preview.url);
      state.data = state.data || {};
      state.data.link_previews = [preview, ...existing].slice(0, 20);
      $("#linkPreviewStatus").textContent = "Preview ready — metadata and related links are below.";
      renderLinks(state.data);
      toast("Link preview ready", "ok");
    } catch (error) {
      state.activePreview = { url, error: error.message || String(error) };
      $("#linkPreviewStatus").textContent = error.message || "Preview failed";
      renderLinks(state.data);
      toast(`Preview failed: ${error.message || error}`, "bad");
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  async function loadLinkHistory() {
    try {
      const response = await API.links();
      if (state.data) state.data.link_previews = response.links || response.previews || [];
      renderLinks(state.data);
    } catch (error) {
      // A missing history endpoint on an older compatible server must not
      // prevent the manual preview form from working.
      $("#linkPreviewStatus").textContent = "Preview form is ready; history is unavailable.";
    }
  }

  async function probeOneSource(sourceId, button) {
    if (!sourceId) return;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    toast(`Probing ${sourceId}…`, "info");
    try {
      const response = await API.call(`/api/v1/sources/${encodeURIComponent(sourceId)}/probe`, { method: "POST" });
      state.data = response.state || state.data;
      render();
      toast(response.source?.ok ? `${sourceId} is reachable` : `${sourceId}: ${response.source?.note || "needs attention"}`, response.source?.ok ? "ok" : "warn");
    } catch (error) { toast(`Probe failed: ${error.message}`, "bad"); }
    finally { button.disabled = false; button.removeAttribute("aria-busy"); }
  }

  /* ---------------------------------------------------------------- commands */
  function renderCommands(d) {
    const groups = Array.isArray(d.commands) ? d.commands.filter(Boolean) : [];
    const q = ($("#cmdSearch").value || "").toLowerCase().trim();
    const host = $("#cmdGroups");
    if (!groups.length) {
      host.innerHTML = `<div class="empty">${icon("i-term")}<b>Command list unavailable</b>
        <span>The bot publishes its command reference at runtime.</span></div>`;
      return;
    }
    const filtered = groups
      .map((g) => ({
        ...g,
        items: (Array.isArray(g.items) ? g.items : []).filter((c) => {
          const command = String(c?.cmd || "").toLowerCase();
          const description = String(c?.desc || "").toLowerCase();
          return !q || command.includes(q) || description.includes(q);
        }),
      }))
      .filter((g) => g.items.length);
    if (!filtered.length) {
      host.innerHTML = `<div class="empty">${icon("i-search")}<b>No match</b><span>Try a shorter query.</span></div>`;
      return;
    }
    host.innerHTML = filtered.map((g) => `
      <div style="padding:12px 0 10px">
        <div class="nav-label" style="padding:0 0 8px">${esc(g.name)} · ${g.items.length}</div>
        <div class="list" style="grid-template-columns:repeat(auto-fill,minmax(280px,1fr));display:grid">
          ${g.items.map((c) => `
            <div class="row">
              <div class="row-main">
                <div class="row-title mono" style="color:var(--acc-2)">${esc(c?.cmd)}</div>
                <div class="row-sub">${esc(c?.desc || "")}</div>
              </div>
              ${c?.admin ? `<div class="row-meta"><span class="chip warn">admin</span></div>` : ""}
            </div>`).join("")}
        </div>
      </div>`).join("");
  }

  /* -------------------------------------------------------------------- logs */
  async function loadLogs() {
    try {
      const res = await API.logs(300);
      state.logs = res.lines || [];
      renderLogs();
    } catch (e) {
      $("#logList").innerHTML = `<div class="empty">${icon("i-alert")}<b>Could not load logs</b>
        <span>${esc(e.message || e)}</span></div>`;
    }
  }

  function renderLogs() {
    const lvl = state.logLevel;
    const lines = (Array.isArray(state.logs) ? state.logs : []).filter(
      (l) => l && (lvl === "all" || String(l.level || "info") === lvl),
    );
    const host = $("#logList");
    if (!lines.length) {
      host.innerHTML = `<div class="empty">${icon("i-clip")}<b>No log lines</b><span>Nothing matches this filter.</span></div>`;
      return;
    }
    host.innerHTML = lines.map((l) => `
      <div class="row" style="align-items:flex-start">
        <span class="chip ${l.level === "error" ? "bad" : l.level === "warning" ? "warn" : ""}" style="flex:none">
          ${esc(String(l.level || "info").slice(0, 4).toUpperCase())}</span>
        <div class="row-main">
          <div class="row-title" style="white-space:pre-wrap;font-weight:450">${esc(neutralize(l.text))}</div>
        </div>
        <div class="row-meta"><span class="row-sub mono">${esc(l.ts || "")}</span></div>
      </div>`).join("");
    $("#logHint").textContent = `${lines.length} line(s) · newest first · auto-refreshes every 5s while open`;
  }

  /* ----------------------------------------------------------------- settings */
  function renderSettings(d) {
    const s = d.settings || {};
    $("#botSettings").innerHTML = kvRows([
      ["Upload as", esc(s.stream_upload || "media")],
      ["Convert video", esc(s.convert_video ?? "—")],
      ["Output container", esc(String(s.video_out || "mp4").toUpperCase())],
      ["File pictures", esc(s.file_picture_mode || "Auto")],
      ["Metadata", s.metadata_enabled ? "on" : "off"],
      ["Split large files", esc(s.split_video ?? "—")],
      ["Caption style", esc(s.caption || "regular")],
      ["Prefix", s.prefix ? esc(s.prefix) : "<span class='dim-t'>none</span>"],
      ["Suffix", s.suffix ? esc(s.suffix) : "<span class='dim-t'>none</span>"],
      ["Thumbnail", s.thumbnail ? "on" : "off"],
      ["Photo mode", esc(s.photo_mode || "group")],
      ["Auto-delete", s.auto_delete ? `${esc(s.auto_delete_delay)}s` : "off"],
      ["Bandwidth", esc(s.bandwidth_limit || "unlimited")],
    ]);
    $("#sessionBody").innerHTML = kvRows([
      ["Version", `<code>v${esc(d.version || "?")}</code>`],
      ["Uptime", esc(fmtUptime(d.uptime_s))],
      ["Bot", d.telegram?.username ? `@${esc(d.telegram.username)}` : "—"],
      ["Owner configured", d.session?.owner_set ? `<span class="ok-t">yes</span>` : `<span class="warn-t">no</span>`],
      ["Mongo", d.session?.mongo ? `<span class="ok-t">connected</span>` : `<span class="warn-t">unknown</span>`],
      ["Dashboard auth", d.session?.auth ? `<span class="ok-t">token required</span>` : `<span class="warn-t">open</span>`],
      ["API", `<a href="/api/v1/status" target="_blank" rel="noopener">/api/v1/status</a>`],
      ["Logs", `<a href="/api/v1/logs" target="_blank" rel="noopener">/api/v1/logs</a>`],
    ]);
  }

  /* ------------------------------------------------------------------- render */
  function render() {
    const d = state.data;
    renderHeader(d);
    if (!d) return;

    // Announce task lifecycle transitions — the console should tell you when
    // a download starts or finishes without you staring at the gauge.
    const active = Boolean(d.task && d.task.active);
    if (state.lastTaskActive !== undefined && active !== state.lastTaskActive) {
      if (active) toast(`Transfer started — ${d.task.name || "download"}`, "info");
      else toast("Transfer finished", "ok");
    }
    state.lastTaskActive = active;
    if (state.route === "overview") renderOverview(d);
    if (state.route === "queue") renderQueueView(d);
    if (state.route === "activity") renderFeed($("#feedFull"), d.activity);
    if (state.route === "system") renderSystem(d);
    if (state.route === "anime") renderAnime();
    if (state.route === "sources") renderSources(d);
    if (state.route === "links") renderLinks(d);
    if (state.route === "commands") renderCommands(d);
    if (state.route === "settings") renderSettings(d);
    // keep background widgets warm even when hidden
    if (state.route !== "overview") {
      renderTaskCard(d); renderVitals(d); renderQueueView(d);
    }
    decorateRichUI();
  }

  /* -------------------------------------------------------------- data layer */
  async function refresh({ silent = true } = {}) {
    try {
      const d = await API.status();
      state.data = d;
      state.connected = true;
      state.lastSync = Date.now();
      hideGate();
      $$(".skel-block[data-skel]").forEach((n) => n.remove());
      render();
      const btn = $("#btnRefresh");
      btn.disabled = false;
    } catch (err) {
      if (err.code === 401) {
        showGate();
        state.connected = false;
        renderHeader(state.data);
        return;
      }
      state.connected = false;
      renderHeader(state.data);
      if (!silent) toast(`Refresh failed: ${err.message}`, "bad");
    }
  }

  function startPolling() {
    stopPolling();
    const tick = () => {
      if (!$("#gate").hidden) return;   // locked — don't hammer the API
      refresh({ silent: true });
    };
    state.pollTimer = setInterval(tick, state.live ? 5000 : 8000);
  }
  function stopPolling() {
    if (state.pollTimer) clearInterval(state.pollTimer);
    state.pollTimer = null;
  }

  function connectWS() {
    if (!state.live) return;
    if (!$("#gate").hidden) return;    // wait until the console is unlocked
    if (state.ws && (state.ws.readyState === 0 || state.ws.readyState === 1)) return;
    try {
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const qs = state.token ? `?token=${encodeURIComponent(state.token)}` : "";
      const ws = new WebSocket(`${proto}//${location.host}/ws${qs}`);
      state.ws = ws;
      ws.onopen = () => { state.wsRetries = 0; state.wsOpen = true; };
      ws.onmessage = (ev) => {
        if (ev.data === "pong") return;
        try {
          const msg = JSON.parse(ev.data);
          const payload = msg && msg.type === "state" && msg.data ? msg.data : msg;
          if (payload && typeof payload === "object" && "version" in payload) {
            state.data = payload;
            state.connected = true;
            state.lastSync = Date.now();
            hideGate();
            render();
          }
        } catch { /* ignore malformed frame */ }
      };
      ws.onclose = () => {
        state.ws = null;
        state.wsOpen = false;
        state.wsRetries += 1;
        if (state.live) {
          const delay = Math.min(15000, 1200 * 2 ** Math.min(state.wsRetries, 4));
          setTimeout(connectWS, delay);
        }
      };
      ws.onerror = () => { try { ws.close(); } catch { /* ignore */ } };
    } catch { /* WS unavailable — polling covers us */ }
  }

  /* Report what is actually carrying the updates. The footer used to say
     "websocket" whenever live mode was toggled on, even if the socket had
     closed and 5s HTTP polling was silently doing all the work. */
  function connectionLabel() {
    if (!state.live) return "HTTP polling";
    return state.wsOpen ? "WebSocket" : "reconnecting (polling)";
  }

  function disconnectWS() {
    if (state.ws) { try { state.ws.close(); } catch { /* ignore */ } }
    state.ws = null;
  }

  /* --------------------------------------------------------------- auth gate */
  function tokenFromURL() {
    const params = new URLSearchParams(location.search);
    const t = params.get("token");
    if (t) {
      state.token = t;
      store.set("token", t);
      params.delete("token");
      const clean = location.pathname + (params.toString() ? `?${params}` : "") + location.hash;
      history.replaceState(null, "", clean);
      return true;
    }
    return false;
  }

  function showGate() {
    $("#gate").hidden = false;
    setTimeout(() => $("#gateInput").focus(), 60);
  }
  function hideGate() { $("#gate").hidden = true; }

  async function unlock(token) {
    state.token = token.trim();
    try {
      const d = await API.status();
      store.set("token", state.token);
      hideGate();
      state.data = d;
      state.connected = true;
      state.lastSync = Date.now();
      render();
      connectWS();
      startPolling();
      toast("Console unlocked", "ok");
    } catch (e) {
      $("#gateErr").textContent = e.code === 401
        ? "That token was rejected." : "Connection error; please try again.";
      state.token = "";
      store.set("token", "");
    }
  }

  /* ---------------------------------------------------------- command palette */
  const PALETTE_ACTIONS = [];
  function buildPalette() {
    PALETTE_ACTIONS.length = 0;
    Object.entries(VIEWS).forEach(([route, [title]]) => {
      PALETTE_ACTIONS.push({
        group: "Navigate", label: title, hint: `#/${route}`, icon: "i-grid",
        run: () => navigate(route),
      });
    });
    PALETTE_ACTIONS.push(
      { group: "Actions", label: "Refresh data now", hint: "R", icon: "i-refresh", run: () => { refresh({ silent: false }); toast("Refreshed", "ok"); } },
      { group: "Actions", label: "Toggle theme", hint: "T", icon: "i-sun", run: () => { state.theme = document.documentElement.dataset.theme === "light" ? "dark" : "light"; store.set("theme", state.theme); applyTheme(); } },
      { group: "Actions", label: "Cancel active transfer", icon: "i-x", run: cancelTask },
      { group: "Actions", label: "Clear download queue", icon: "i-queue", run: clearQueue },
      { group: "Actions", label: "Probe anime sources", icon: "i-plug", run: probeSources },
      { group: "Actions", label: "Reload logs", icon: "i-clip", run: () => { navigate("logs"); loadLogs(); } },
      { group: "Actions", label: "Open /health JSON", icon: "i-heart", run: () => window.open("/health", "_blank", "noopener") },
      { group: "Actions", label: "Sign out of console", icon: "i-key", run: () => { store.set("token", ""); state.token = ""; showGate(); } },
    );
    const commandGroups = state.data && Array.isArray(state.data.commands)
      ? state.data.commands.filter(Boolean) : [];
    commandGroups.forEach((g) => {
      (Array.isArray(g.items) ? g.items : []).forEach((c) => {
        const command = String(c?.cmd || "").trim();
        if (!command) return;
        PALETTE_ACTIONS.push({
          group: "Telegram", label: command,
          hint: String(c?.desc || g.name || ""), icon: "i-term",
          run: () => copy(command, `Copied ${command}`),
        });
      });
    });
  }

  let paletteSel = 0, paletteItems = [];
  let paletteReturnFocus = null;

  function openPalette() {
    const palette = $("#palette");
    if (palette.hidden) paletteReturnFocus = document.activeElement;
    buildPalette();
    palette.hidden = false;
    const input = $("#paletteInput");
    input.value = "";
    paletteSel = 0;
    renderPalette("");
    setTimeout(() => input.focus(), 40);
  }
  function closePalette() {
    const palette = $("#palette");
    if (palette.hidden) return;
    palette.hidden = true;
    if (paletteReturnFocus?.isConnected) paletteReturnFocus.focus();
    paletteReturnFocus = null;
  }

  function renderPalette(q) {
    q = q.toLowerCase().trim();
    paletteItems = PALETTE_ACTIONS.filter((a) => {
      const label = String(a.label || "").toLowerCase();
      const group = String(a.group || "").toLowerCase();
      const hint = String(a.hint || "").toLowerCase();
      return !q || label.includes(q) || group.includes(q) || hint.includes(q);
    }).slice(0, 40);
    paletteSel = clamp(paletteSel, 0, Math.max(0, paletteItems.length - 1));
    const host = $("#paletteList");
    if (!paletteItems.length) {
      host.innerHTML = `<div class="palette-empty">No matches for “${esc(q)}”</div>`;
      return;
    }
    let lastGroup = null;
    host.innerHTML = paletteItems.map((a, i) => {
      const head = a.group !== lastGroup ? `<div class="palette-group">${esc(a.group)}</div>` : "";
      lastGroup = a.group;
      return `${head}<button type="button" class="palette-item" data-idx="${i}" aria-selected="${i === paletteSel}">
        ${icon(a.icon || "i-info")}<span>${esc(a.label)}</span>
        ${a.hint ? `<span class="hint">${esc(a.hint)}</span>` : ""}</button>`;
    }).join("");
  }

  function runPalette(idx) {
    const a = paletteItems[idx];
    if (!a) return;
    closePalette();
    a.run();
  }

  /* ------------------------------------------------------------------ actions */
  async function copy(text, okMsg = "Copied") {
    try {
      await navigator.clipboard.writeText(text);
      toast(`${okMsg}: ${text}`, "ok");
    } catch {
      toast(`${text} (copy manually)`, "info");
    }
  }

  async function cancelTask() {
    try {
      const res = await API.cancel();
      toast(res.ok ? "Transfer cancelled" : (res.message || "Nothing to cancel"), res.ok ? "ok" : "info");
      refresh();
    } catch (e) { toast(`Cancel failed: ${e.message}`, "bad"); }
  }

  async function clearQueue() {
    try {
      const res = await API.clearQueue();
      toast(res.ok ? "Queue cleared" : (res.message || "Nothing to clear"), res.ok ? "ok" : "info");
      refresh();
    } catch (e) { toast(`Clear failed: ${e.message}`, "bad"); }
  }

  async function probeSources() {
    const button = $("#btnSourcePing");
    if (button) { button.disabled = true; button.setAttribute("aria-busy", "true"); }
    toast("Probing the complete source registry…", "info");
    try {
      const res = await API.probeSources(true);
      state.data = res.state || state.data;
      render();
      const health = state.data?.source_health || {};
      toast(`Probe finished — ${health.good || 0} healthy, ${health.down || 0} down`, health.down ? "warn" : "ok");
    } catch (e) { toast(`Probe failed: ${e.message}`, "bad"); }
    finally {
      if (button) { button.disabled = false; button.removeAttribute("aria-busy"); }
    }
  }

  /* -------------------------------------------------------------------- wiring */
  function wire() {
    $$(".nav-item").forEach((a) =>
      a.addEventListener("click", (ev) => { ev.preventDefault(); navigate(a.dataset.view); }));
    $$("[data-nav]").forEach((b) =>
      b.addEventListener("click", () => navigate(b.dataset.nav)));
    window.addEventListener("hashchange", () => navigate(routeFromHash(), { push: false }));
    window.addEventListener("popstate", () => navigate(routeFromHash(), { push: false }));

    $("#btnRefresh").addEventListener("click", async () => {
      const button = $("#btnRefresh");
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      try {
        await refresh({ silent: false });
      } finally {
        button.disabled = false;
        button.removeAttribute("aria-busy");
      }
    });
    $("#btnTheme").addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme;
      state.theme = cur === "light" ? "dark" : "light";
      store.set("theme", state.theme);
      applyTheme();
    });

    $("#btnCancel").addEventListener("click", cancelTask);
    $("#btnQueueClear").addEventListener("click", clearQueue);
    $("#btnQueueRefresh").addEventListener("click", async () => {
      const b = $("#btnQueueRefresh");
      b.disabled = true;
      b.setAttribute("aria-busy", "true");
      try {
        await Promise.all([
          refresh({ silent: false }),
          state.route === "logs" ? loadLogs() : Promise.resolve(),
        ]);
      } finally {
        b.disabled = false;
        b.removeAttribute("aria-busy");
      }
    });
    $("#btnSourcePing")?.addEventListener("click", probeSources);
    $("#btnLogRefresh")?.addEventListener("click", loadLogs);
    $("#btnReconnect")?.addEventListener("click", () => {
      disconnectWS(); connectWS(); refresh({ silent: false }); toast("Reconnecting…", "info");
    });

    $("#cmdSearch")?.addEventListener("input", () => state.data && renderCommands(state.data));
    $("#sourceSearch")?.addEventListener("input", (event) => {
      state.sourceQuery = event.target.value;
      if (state.data) renderSources(state.data);
    });
    $("#sourceFilter")?.addEventListener("change", (event) => {
      state.sourceFilter = event.target.value;
      if (state.data) renderSources(state.data);
    });
    $("#linkPreviewForm")?.addEventListener("submit", (event) => {
      event.preventDefault();
      previewLink($("#linkUrl").value);
    });
    $("#animeSearchForm")?.addEventListener("submit", (event) => {
      event.preventDefault();
      searchAnime($("#animeQuery").value);
    });
    $("#animeSourceFilter")?.addEventListener("change", (event) => {
      state.animeSource = event.target.value || "all";
      if (state.animeQuery && !state.animeLoading) searchAnime(state.animeQuery);
    });
    $("#btnLinkRefresh")?.addEventListener("click", loadLinkHistory);

    // Preview and probe buttons are rendered inside lists, so use one delegated
    // listener instead of rebinding them on every five-second snapshot.
    document.addEventListener("click", (event) => {
      const animeEpisodePage = event.target.closest("[data-anime-episode-page]");
      if (animeEpisodePage && !animeEpisodePage.disabled) {
        state.animeEpisodePage = Number(animeEpisodePage.dataset.animeEpisodePage);
        renderAnime();
        return;
      }
      const animePage = event.target.closest("[data-anime-page]");
      if (animePage && !animePage.disabled) {
        state.animePage = Number(animePage.dataset.animePage);
        state.animeDetails = null;
        renderAnime();
        return;
      }
      const animeResult = event.target.closest("[data-anime-index]");
      if (animeResult) {
        openAnimeDetails(Number(animeResult.dataset.animeIndex));
        return;
      }
      const animeRetry = event.target.closest("[data-anime-retry]");
      if (animeRetry) {
        searchAnime(state.animeQuery);
        return;
      }
      const animeBack = event.target.closest("[data-anime-back]");
      if (animeBack) {
        ++state.animeDetailsSeq;
        state.animeDetails = null;
        state.animeEpisodePage = 0;
        renderAnime();
        return;
      }
      const previewButton = event.target.closest("[data-preview-url]");
      if (previewButton) {
        const url = previewButton.dataset.previewUrl;
        navigate("links");
        $("#linkUrl").value = url;
        previewLink(url);
        return;
      }
      const sourceButton = event.target.closest("[data-source-probe]");
      if (sourceButton) {
        probeOneSource(sourceButton.dataset.sourceProbe, sourceButton);
        return;
      }
      const copyButton = event.target.closest("[data-copy-url]");
      if (copyButton) copy(copyButton.dataset.copyUrl, "Copied link");
    });

    $$("#feedFilter button").forEach((b) => b.addEventListener("click", () => {
      state.feedFilter = b.dataset.filter;
      $$("#feedFilter button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      renderFeed($("#feedFull"), state.data?.activity);
    }));
    $$("#logLevel button").forEach((b) => b.addEventListener("click", () => {
      state.logLevel = b.dataset.level;
      $$("#logLevel button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      renderLogs();
    }));

    // theme + accent controls
    $$("#themeSel button").forEach((b) => b.addEventListener("click", () => {
      state.theme = b.dataset.theme; store.set("theme", state.theme); applyTheme();
    }));
    $("#accentSel").innerHTML = ACCENTS.map((a) => `
      <button type="button" class="swatch" data-accent="${a}" aria-pressed="false" title="${a}"
        style="background:${ACCENT_SWATCH[a]}" aria-label="${a} accent"></button>`).join("");
    $$("#accentSel .swatch").forEach((b) => b.addEventListener("click", () => {
      state.accent = b.dataset.accent; store.set("accent", state.accent); applyTheme();
    }));

    $("#toggleLive").addEventListener("click", () => {
      state.live = !state.live;
      store.set("live", state.live);
      $("#toggleLive").setAttribute("aria-checked", String(state.live));
      if (state.live) { connectWS(); startPolling(); toast("Live updates on", "ok"); }
      else {
        state.wsOpen = false;
        disconnectWS();
        startPolling();
        renderHeader(state.data);
        toast("Live updates paused — polling only", "info");
      }
    });

    // palette
    $("#paletteOpen").addEventListener("click", openPalette);
    $("#palette").addEventListener("click", (ev) => { if (ev.target.id === "palette") closePalette(); });
    $("#paletteInput").addEventListener("input", (ev) => { paletteSel = 0; renderPalette(ev.target.value); });
    $("#paletteList").addEventListener("click", (ev) => {
      const item = ev.target.closest(".palette-item");
      if (item) runPalette(Number(item.dataset.idx));
    });
    $("#paletteInput").addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowDown") { ev.preventDefault(); paletteSel = Math.min(paletteItems.length - 1, paletteSel + 1); renderPalette($("#paletteInput").value); scrollPalette(); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); paletteSel = Math.max(0, paletteSel - 1); renderPalette($("#paletteInput").value); scrollPalette(); }
      else if (ev.key === "Enter") { ev.preventDefault(); runPalette(paletteSel); }
      else if (ev.key === "Escape") closePalette();
    });

    document.addEventListener("keydown", (ev) => {
      const mod = ev.metaKey || ev.ctrlKey;
      if (mod && ev.key.toLowerCase() === "k") { ev.preventDefault(); openPalette(); return; }
      if (ev.key === "Escape") { closePalette(); return; }
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "");
      if (!typing && ev.key === "/") { ev.preventDefault(); openPalette(); }
      if (!typing && mod && ev.key.toLowerCase() === "r") { ev.preventDefault(); refresh({ silent: false }); }
    });

    $("#gateForm").addEventListener("submit", (ev) => {
      ev.preventDefault();
      $("#gateErr").textContent = "";
      unlock($("#gateInput").value);
    });

    // pause polling when tab hidden, resume when visible
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stopPolling();
      else { refresh(); startPolling(); }
    });
  }

  function paintSkeleton() {
    if (state.data) return;               // already painted real data
    const rows = (n) => Array.from({ length: n }, (_, i) =>
      `<div class="skel-row"><div class="skel skel-w${40 + ((i * 17) % 45)}"></div>` +
      `<div class="skel skel-sm"></div></div>`).join("");
    ["#view-overview", "#view-system", "#view-anime", "#view-sources", "#view-links", "#view-commands"].forEach((sel) => {
      const node = $(sel);
      if (node && !node.querySelector(".skel")) {
        node.insertAdjacentHTML("afterbegin",
          `<div class="skel-block" data-skel>${rows(4)}</div>`);
      }
    });
    const task = $("#taskBody");
    if (task && !task.textContent.trim()) {
      task.innerHTML = `<div class="skel-block"><div class="skel skel-lg"></div>` +
                       `<div class="skel skel-w70"></div><div class="skel skel-w50"></div></div>`;
    }
  }

  function scrollPalette() {
    const sel = $("#paletteList .palette-item[aria-selected='true']");
    if (sel) sel.scrollIntoView({ block: "nearest" });
  }

  /* ---------------------------------------------------------------------- boot */
  async function boot() {
    state.theme = store.get("theme", "auto");
    state.accent = store.get("accent", "violet");
    state.live = store.get("live", true);
    $("#toggleLive").setAttribute("aria-checked", String(state.live));
    applyTheme();
    updateShortcutHints();

    state.token = store.get("token", "") || "";
    tokenFromURL();

    decorateRichUI();
    wire();
    buildPalette();
    navigate(routeFromHash(), { push: false });

    // First paint: skeleton placeholders while the first snapshot is in flight,
    // so a cold/slow console never shows a blank page.
    paintSkeleton();
    await refresh({ silent: true });
    connectWS();
    startPolling();

    // slow cadence for logs
    setInterval(() => { if (state.route === "logs" && !document.hidden) loadLogs(); }, 5000);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
