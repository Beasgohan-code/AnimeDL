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
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    },
    status: () => API.call("/api/v1/status"),
    logs: (n = 200) => API.call(`/api/v1/logs?n=${n}`),
    cancel: () => API.call("/api/v1/cancel", { method: "POST" }),
    clearQueue: () => API.call("/api/v1/queue/clear", { method: "POST" }),
    probeSources: () => API.call("/api/v1/sources/probe", { method: "POST" }),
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
    sources: ["Sources", "Provider reachability and engines"],
    commands: ["Commands", "Full Telegram command reference"],
    logs: ["Logs", "Tail of the bot log"],
    settings: ["Settings", "Console preferences"],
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
    if (push && location.hash !== `#/${route}`) history.replaceState(null, "", `#/${route}`);
    if (route === "logs") loadLogs();
    // Render the destination immediately — never leave a tab blank until the
    // next poll tick.
    if (state.data) render();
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
    badges.push(`<span class="chip acc">${icon("i-bolt")}${esc(d.task?.engine || "idle engine")}</span>`);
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
        label: "Downloaded", icon: "i-dl",
        value: fmtBytes(d.transfer?.total_down_bytes),
        foot: `${d.stats?.total_tasks || 0} lifetime tasks`,
        spark: sparkline(state.history.down, { color: "var(--acc)" }),
      },
      {
        label: "Files delivered", icon: "i-up",
        value: String(d.transfer?.files_sent ?? 0), small: "files",
        foot: `${fmtBytes(d.stats?.total_uploaded_bytes)} uploaded`,
        spark: sparkline(state.history.queue, { color: "var(--acc-2)" }),
      },
      {
        label: "Queue", icon: "i-queue",
        value: String(d.queue?.pending ?? 0), small: d.queue?.pending === 1 ? "task" : "tasks",
        foot: d.queue?.current ? "1 running now" : "nothing running",
        spark: sparkline(state.history.queue, { color: "var(--info)" }),
      },
      {
        label: "CPU load", icon: "i-cpu",
        value: `${Math.round(Number(d.system?.cpu) || 0)}`, small: "%",
        foot: `RAM ${Math.round(Number(d.system?.ram_percent) || 0)}% · disk ${Math.round(Number(d.system?.disk_percent) || 0)}%`,
        spark: sparkline(state.history.cpu, { color: "var(--warn)" }),
      },
    ];

    $("#kpis").innerHTML = kpis.map((k) => `
      <article class="card kpi">
        <div class="kpi-label">${icon(k.icon)}${esc(k.label)}</div>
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
          <span>The engine is idle. Send a link or an anime name to the bot to start one.</span>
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
            ${t.engine ? `<span class="chip">${esc(t.engine)}</span>` : ""}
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
        <div class="row-meta"><span class="chip">${esc(it.mode || "leech")}</span></div>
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
          <div class="feed-text">${esc(a.text)}</div>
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
    setChip($("#fwChip"), "acc", `${tg.framework || "Wzgram"} ${tg.framework_version || ""}`.trim());
    $("#fwBody").innerHTML = kvRows([
      ["Framework", `${esc(tg.framework || "Wzgram")} <span class="dim-t">${esc(tg.framework_version || "")}</span>`],
      ["Module", `<code>wzgram</code> <span class="dim-t">(direct import)</span>`],
      ["Crypto core", "warpcrypto"],
      ["Client workers", esc(tg.workers || "—")],
      ["FloodWait auto-sleep", tg.sleep_threshold ? `${esc(tg.sleep_threshold)}s` : "off"],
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

  /* ----------------------------------------------------------------- sources */
  const SOURCE_FAIL_HINT = "unreachable";

  function renderSources(d) {
    const sources = d.sources || [];
    const list = $("#sourceList");
    if (!sources.length) {
      list.innerHTML = `<div class="empty">${icon("i-layers")}<b>No probe data</b>
        <span>Hit “Test now” to probe every provider with a live search.</span></div>`;
    } else {
      list.innerHTML = sources.map((s) => `
        <div class="row">
          <span class="row-idx" style="background:${s.ok ? "color-mix(in srgb, var(--ok) 20%, transparent)" : "color-mix(in srgb, var(--bad) 20%, transparent)"};color:${s.ok ? "var(--ok)" : "var(--bad)"}">
            ${s.ok ? "✓" : "✕"}</span>
          <div class="row-main">
            <div class="row-title">${esc(s.label || s.id)}</div>
            <div class="row-sub">${esc(s.note || (s.ok ? "reachable" : SOURCE_FAIL_HINT))}${
              s.host ? ` · ${esc(s.host)}` : ""}</div>
          </div>
          <div class="row-meta">
            ${s.latency_ms != null ? `<span class="chip">${Math.round(s.latency_ms)} ms</span>` : ""}
            ${s.breaker ? `<span class="chip warn">breaker open</span>` : ""}
            ${s.ok ? `<span class="chip ok"><i class="dot"></i>up</span>` : `<span class="chip bad"><i class="dot"></i>down</span>`}
          </div>
        </div>`).join("");
    }

    const engines = d.engines || [];
    $("#engineList").innerHTML = engines.length
      ? engines.map((e) => `
        <div class="row">
          <div class="row-main">
            <div class="row-title">${esc(e.name)}</div>
            <div class="row-sub">${esc(e.note || "")}</div>
          </div>
          <div class="row-meta">${chipState(e.ok !== false, "ready", "missing")}</div>
        </div>`).join("")
      : `<div class="empty">${icon("i-plug")}<b>No engine data</b><span>Binary, ffmpeg and downloader status appear here.</span></div>`;

    $("#configBody").innerHTML = kvRowsInner([
      ["Anime sources", esc(sources.filter((s) => s.ok).length) + " / " + esc(sources.length)],
      ["Anime catalog", esc(d.catalog?.sources ?? "133")],
      ["Mongo", d.session?.mongo ? `<span class="ok-t">connected</span>` : `<span class="warn-t">unknown</span>`],
      ["Upload mode", esc(d.settings?.stream_upload || "media")],
      ["Convert video", esc(d.settings?.convert_video ?? "—")],
      ["Split", esc(d.settings?.split_video ?? "—")],
      ["Thumbnail", d.settings?.thumbnail ? "on" : "off"],
      ["Auto delete", d.settings?.auto_delete ? `${esc(d.settings.auto_delete_delay)}s` : "off"],
      ["Bandwidth limit", esc(d.settings?.bandwidth_limit || "unlimited")],
      ["Config", configHealthChip(d.config)],
    ]);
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

  /* ---------------------------------------------------------------- commands */
  function renderCommands(d) {
    const groups = d.commands || [];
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
        items: (g.items || []).filter(
          (c) => !q || c.cmd.toLowerCase().includes(q) || (c.desc || "").toLowerCase().includes(q)),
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
                <div class="row-title mono" style="color:var(--acc-2)">${esc(c.cmd)}</div>
                <div class="row-sub">${esc(c.desc || "")}</div>
              </div>
              ${c.admin ? `<div class="row-meta"><span class="chip warn">admin</span></div>` : ""}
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
    const lines = state.logs.filter((l) => lvl === "all" || l.level === lvl);
    const host = $("#logList");
    if (!lines.length) {
      host.innerHTML = `<div class="empty">${icon("i-clip")}<b>No log lines</b><span>Nothing matches this filter.</span></div>`;
      return;
    }
    host.innerHTML = lines.map((l) => `
      <div class="row" style="align-items:flex-start">
        <span class="chip ${l.level === "error" ? "bad" : l.level === "warning" ? "warn" : ""}" style="flex:none">
          ${esc((l.level || "info").slice(0, 4).toUpperCase())}</span>
        <div class="row-main">
          <div class="row-title" style="white-space:pre-wrap;font-weight:450">${esc(l.text)}</div>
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
    if (state.route === "sources") renderSources(d);
    if (state.route === "commands") renderCommands(d);
    if (state.route === "settings") renderSettings(d);
    // keep background widgets warm even when hidden
    if (state.route !== "overview") {
      renderTaskCard(d); renderVitals(d); renderQueueView(d);
    }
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
      $("#gateErr").textContent = e.code === 401 ? "That token was rejected." : `Connection error: ${e.message}`;
      state.token = "";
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
    ((state.data && state.data.commands) || []).forEach((g) => {
      (g.items || []).forEach((c) => {
        PALETTE_ACTIONS.push({
          group: "Telegram", label: c.cmd, hint: c.desc || g.name, icon: "i-term",
          run: () => copy(c.cmd, `Copied ${c.cmd}`),
        });
      });
    });
  }

  let paletteSel = 0, paletteItems = [];

  function openPalette() {
    buildPalette();
    $("#palette").hidden = false;
    const input = $("#paletteInput");
    input.value = "";
    paletteSel = 0;
    renderPalette("");
    setTimeout(() => input.focus(), 40);
  }
  function closePalette() { $("#palette").hidden = true; }

  function renderPalette(q) {
    q = q.toLowerCase().trim();
    paletteItems = PALETTE_ACTIONS.filter(
      (a) => !q || a.label.toLowerCase().includes(q) || (a.group || "").toLowerCase().includes(q) || (a.hint || "").toLowerCase().includes(q),
    ).slice(0, 40);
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
      return `${head}<button class="palette-item" data-idx="${i}" aria-selected="${i === paletteSel}">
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
    toast("Probing sources…", "info");
    try {
      const res = await API.probeSources();
      state.data = res.state || state.data;
      render();
      toast("Source probe finished", "ok");
    } catch (e) { toast(`Probe failed: ${e.message}`, "bad"); }
  }

  /* -------------------------------------------------------------------- wiring */
  function wire() {
    $$(".nav-item").forEach((a) =>
      a.addEventListener("click", (ev) => { ev.preventDefault(); navigate(a.dataset.view); }));
    $$("[data-nav]").forEach((b) =>
      b.addEventListener("click", () => navigate(b.dataset.nav)));
    window.addEventListener("hashchange", () => navigate(routeFromHash(), { push: false }));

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
    ["#view-overview", "#view-system", "#view-sources", "#view-commands"].forEach((sel) => {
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
