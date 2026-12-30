"use strict";
/*
 * AnimeDL Telegram Mini App: browser logic.
 *
 * Compiled by `npm run build` (frontend/miniapp) into public/miniapp/app.js.
 * Plain global script, no imports, so the server only needs to serve the file.
 *
 * All user- and provider-supplied text is written with textContent, never innerHTML.
 */
// ── Helpers ────────────────────────────────────────────────────────────────
const PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 340;
const USERS_DEBOUNCE_MS = 320;
function byId(id) {
    const node = document.getElementById(id);
    if (!node)
        throw new Error(`missing element #${id}`);
    return node;
}
function make(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls)
        node.className = cls;
    if (text !== undefined)
        node.textContent = text;
    return node;
}
function initials(name) {
    const s = (name || "?").trim();
    return s ? s.charAt(0).toUpperCase() : "?";
}
function setHidden(id, hidden) {
    byId(id).classList.toggle("hidden", hidden);
}
const tg = (window.Telegram && window.Telegram.WebApp) || null;
function haptic(style = "light") {
    var _a;
    try {
        (_a = tg === null || tg === void 0 ? void 0 : tg.HapticFeedback) === null || _a === void 0 ? void 0 : _a.impactOccurred(style);
    }
    catch {
        /* not inside Telegram */
    }
}
const reducedMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
function animate(params) {
    if (reducedMotion || !window.anime)
        return;
    window.anime(params);
}
function stagger(selector, opts = {}) {
    var _a, _b, _c;
    if (reducedMotion || !window.anime)
        return;
    window.anime({
        targets: selector,
        opacity: (_a = opts.opacity) !== null && _a !== void 0 ? _a : [0, 1],
        translateY: (_b = opts.translateY) !== null && _b !== void 0 ? _b : [16, 0],
        delay: window.anime.stagger(55),
        duration: (_c = opts.duration) !== null && _c !== void 0 ? _c : 560,
        easing: "easeOutCubic",
    });
}
function burst() {
    if (reducedMotion || !window.mojs)
        return;
    try {
        new window.mojs.Burst({
            parent: document.body, x: "50%", y: "42%", radius: { 0: 130 }, count: 14, duration: 900,
            children: { fill: ["#7dd3fc", "#c4b5fd", "#86efac"], radius: { 7: 0 }, easing: "quad.out", duration: 800 },
        }).play();
    }
    catch {
        /* animation is decorative */
    }
}
// ── API ────────────────────────────────────────────────────────────────────
const state = {
    token: "",
    user: null,
    isAdmin: false,
    source: "all",
    adultAllowed: false,
    users: { page: 1, q: "", total: 0, timer: null, ctl: null },
    search: { ctl: null, timer: null },
};
async function api(path, init = {}) {
    const headers = { "Content-Type": "application/json" };
    if (state.token)
        headers["Authorization"] = "Bearer " + state.token;
    const res = await fetch(path, {
        method: init.method || "GET",
        headers,
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
        signal: init.signal,
    });
    const body = (await res.json().catch(() => ({})));
    return { status: res.status, body };
}
// ── Gate (sign-in) ─────────────────────────────────────────────────────────
function showGate(title, text, spinning, retry = false) {
    byId("gate-title").textContent = title;
    byId("gate-text").textContent = text;
    setHidden("gate-spin", !spinning);
    setHidden("gate", false);
    byId("gate-retry").hidden = !retry;
    setHidden("app", true);
}
async function signIn() {
    const initData = (tg === null || tg === void 0 ? void 0 : tg.initData) || "";
    if (!initData) {
        showGate("Open this from Telegram", "Tap the 📱 Open AnimeDL app button in the bot's /start menu. The app only works inside Telegram.", false);
        return;
    }
    showGate("Signing you in…", "Checking your Telegram session.", true);
    try {
        const res = await api("/api/v1/app/session", { method: "POST", body: { init_data: initData } });
        if (res.status === 403)
            return showGate("Access blocked", "This account is not allowed to use AnimeDL.", false);
        if (res.status !== 200 || !res.body.ok)
            return showGate("Could not sign in", "Reopen the app from the bot.", false, true);
        state.token = res.body.token;
        state.user = res.body.user;
        state.isAdmin = res.body.is_admin;
        enter();
    }
    catch {
        showGate("Offline", "Check your connection, then try again.", false, true);
    }
}
function enter() {
    const u = state.user;
    const name = (u === null || u === void 0 ? void 0 : u.first_name) || "there";
    byId("greet").textContent = `Hi, ${name} 👋`;
    byId("me-avatar").textContent = initials(name);
    byId("me-name").textContent = (u === null || u === void 0 ? void 0 : u.first_name) || "Signed in";
    byId("me-handle").textContent = (u === null || u === void 0 ? void 0 : u.username) ? `@${u.username}` : "No username set";
    byId("stat-id").textContent = u ? String(u.id) : "—";
    byId("stat-role").textContent = state.isAdmin ? "Admin" : "Member";
    byId("me-role").textContent = state.isAdmin ? "🛡 Admin" : "✓ Signed in";
    byId("me-role").classList.toggle("admin", state.isAdmin);
    setHidden("gate", true);
    setHidden("app", false);
    byId("tabs").hidden = false;
    byId("tab-users").hidden = !state.isAdmin;
    tg === null || tg === void 0 ? void 0 : tg.ready();
    tg === null || tg === void 0 ? void 0 : tg.expand();
    loadSources();
    stagger("#panel-home .glass");
    burst();
    haptic("medium");
}
// ── Tabs ───────────────────────────────────────────────────────────────────
function selectTab(name) {
    if (name === "users" && !state.isAdmin)
        return;
    document.querySelectorAll("[data-panel]").forEach((p) => {
        p.classList.toggle("hidden", p.dataset.panel !== name);
    });
    document.querySelectorAll("[data-tab]").forEach((b) => {
        b.setAttribute("aria-selected", String(b.dataset.tab === name));
    });
    haptic("light");
    if (name === "search") {
        stagger("#sresults .poster");
        byId("sq").focus({ preventScroll: true });
    }
    if (name === "users") {
        stagger("#panel-users .glass");
        loadUsers();
    }
}
// ── Sources ────────────────────────────────────────────────────────────────
async function loadSources() {
    try {
        const res = await api("/api/v1/app/sources");
        if (res.status !== 200 || !res.body.ok)
            return;
        state.adultAllowed = res.body.adult_allowed;
        const box = byId("schips");
        box.textContent = "";
        const enabledSources = res.body.sources.filter((src) => !src.disabled && src.enabled !== false);
        const list = [{ key: "all", name: "All sites", adult: false }, ...enabledSources];
        for (const src of list) {
            const b = make("button", "chip" + (src.adult ? " adult" : "") + (src.disabled ? " disabled" : ""), (src.adult ? "🔞 " : "") + src.name);
            b.type = "button";
            if (src.disabled_reason)
                b.title = `Disabled: ${src.disabled_reason}`;
            b.setAttribute("role", "radio");
            b.setAttribute("aria-checked", String(src.key === state.source));
            b.addEventListener("click", () => {
                state.source = src.key;
                box.querySelectorAll("button").forEach((c) => c.setAttribute("aria-checked", "false"));
                b.setAttribute("aria-checked", "true");
                haptic("light");
                runSearch(byId("sq").value.trim());
            });
            box.appendChild(b);
        }
    }
    catch {
        /* the picker is optional; search still works with "All sites" */
    }
}
// ── Live search (server-sent events) ───────────────────────────────────────
function setLive(text, finished) {
    const b = byId("livebar");
    b.className = "livebar" + (finished ? " done" : "");
    b.textContent = "";
    if (text) {
        b.appendChild(make("span", "dot"));
        b.appendChild(make("span", undefined, text));
    }
}
function resultCard(r) {
    const card = make("div", "poster");
    card.title = [r.title, r.source, r.year, r.rating ? `★ ${r.rating}` : ""].filter(Boolean).join(" · ");
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    card.addEventListener("click", () => openSeries(r.id, r.title, r.cover));
    card.addEventListener("keydown", (ev) => { if (ev.key === "Enter")
        openSeries(r.id, r.title, r.cover); });
    if (r.adult)
        card.appendChild(make("span", "badge18", "18+"));
    if (r.cover) {
        const img = make("img", "poster-img");
        img.loading = "lazy";
        img.alt = "";
        img.referrerPolicy = "no-referrer";
        img.src = r.cover;
        card.appendChild(img);
    }
    else {
        card.appendChild(make("div", "poster-img fallback", (r.title || "?").charAt(0).toUpperCase()));
    }
    const shade = make("div", "poster-shade");
    shade.appendChild(make("div", "t", r.title || "Untitled"));
    shade.appendChild(make("div", "s", (r.source || "AnimeDL") + (r.type ? " · " + r.type : "")));
    const meta = [r.year, r.rating ? `★ ${r.rating}` : "", r.episode_count ? `${r.episode_count} ep` : ""].filter(Boolean).join(" · ");
    if (meta)
        shade.appendChild(make("div", "m", meta));
    card.appendChild(shade);
    return card;
}
function parseEvent(block) {
    let name = "message";
    let data = "";
    for (const line of block.split("\n")) {
        if (line.startsWith("event: "))
            name = line.slice(7);
        else if (line.startsWith("data: "))
            data += line.slice(6);
    }
    if (!data)
        return null;
    try {
        return { event: name, data: JSON.parse(data) };
    }
    catch {
        return null;
    }
}
function runSearch(q) {
    var _a;
    const out = byId("sresults");
    (_a = state.search.ctl) === null || _a === void 0 ? void 0 : _a.abort();
    out.textContent = "";
    if (q.length < 2) {
        setLive("", true);
        return;
    }
    const ctl = new AbortController();
    state.search.ctl = ctl;
    const grid = make("div", "rail");
    out.appendChild(grid);
    for (let i = 0; i < 6; i++)
        grid.appendChild(make("div", "poster skeleton"));
    let found = 0;
    setLive("Searching…", false);
    const url = `/api/v1/app/search/stream?q=${encodeURIComponent(q)}&source=${encodeURIComponent(state.source)}`;
    fetch(url, { headers: { Authorization: "Bearer " + state.token }, signal: ctl.signal })
        .then(async (res) => {
        var _a;
        if (res.status === 400) {
            state.source = "all";
            throw new Error("That source is not available. Pick another.");
        }
        if (!res.ok || !res.body)
            throw new Error("Could not search right now.");
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        for (;;) {
            const chunk = await reader.read();
            if (chunk.done)
                break;
            buf += decoder.decode(chunk.value, { stream: true });
            const parts = buf.split("\n\n");
            buf = (_a = parts.pop()) !== null && _a !== void 0 ? _a : "";
            for (const block of parts) {
                const ev = parseEvent(block);
                if (!ev)
                    continue;
                if (ev.event === "result") {
                    found++;
                    grid.querySelectorAll(".skeleton").forEach((n) => n.remove());
                    grid.appendChild(resultCard(ev.data));
                    const last = grid.lastElementChild;
                    if (last)
                        animate({ targets: last, opacity: [0, 1], translateY: [14, 0], scale: [0.97, 1], duration: 420, easing: "easeOutCubic" });
                    setLive(`Found ${found} so far…`, false);
                }
                else if (ev.event === "source") {
                    setLive(`Searching sources ${ev.data.done}/${ev.data.total} · ${found} found`, false);
                }
                else if (ev.event === "done") {
                    grid.querySelectorAll(".skeleton").forEach((n) => n.remove());
                    if (!found)
                        out.insertBefore(make("p", "note", `No results for “${q}”. Try another title or switch source.`), grid);
                    setLive(`${found} result${found === 1 ? "" : "s"} · done`, true);
                }
                else if (ev.event === "error") {
                    setLive("Search stopped: sources unavailable", true);
                }
            }
        }
    })
        .catch((err) => {
        if (ctl.signal.aborted)
            return;
        setLive("", true);
        const msg = err instanceof Error ? err.message : "Offline.";
        out.insertBefore(make("p", undefined, msg), grid);
    });
}
// ── Title sheet (details + episodes) ───────────────────────────────────────
function renderDetails(det) {
    const box = byId("sheet-details");
    box.textContent = "";
    if (det.description)
        box.appendChild(make("p", undefined, det.description));
    const facts = make("div", "facts");
    const values = [det.type, det.status, det.year, det.score ? `★ ${det.score}` : "", det.source, ...(det.genres || [])];
    for (const f of values)
        if (f)
            facts.appendChild(make("span", "fact", f));
    if (facts.childNodes.length)
        box.appendChild(facts);
}
function openSeries(id, title, cover) {
    sheetReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    byId("sheet-title").textContent = title || "Episodes";
    byId("sheet-meta").textContent = "Loading…";
    const img = byId("sheet-cover");
    const backdrop = byId("sheet-backdrop");
    if (cover) {
        img.src = cover;
        img.hidden = false;
        backdrop.style.backgroundImage = `url("${cover.replace(/["\\)]/g, "")}")`;
    }
    else {
        img.removeAttribute("src");
        img.hidden = true;
        backdrop.style.backgroundImage = "";
    }
    const eps = byId("sheet-eps");
    eps.textContent = "";
    byId("sheet-details").textContent = "";
    eps.appendChild(make("div", "spinner"));
    setHidden("sheet", false);
    byId("sheet-close").focus({ preventScroll: true });
    haptic("medium");
    animate({ targets: "#sheet .sheet", translateY: [60, 0], opacity: [0, 1], duration: 380, easing: "easeOutCubic" });
    api(`/api/v1/app/series?id=${encodeURIComponent(id)}`)
        .then((res) => {
        var _a;
        eps.textContent = "";
        if (res.status !== 200 || !res.body.ok) {
            byId("sheet-meta").textContent = "";
            const msg = res.status === 404 ? "This title is not available." : "Could not load episodes right now.";
            eps.appendChild(make("p", "note", msg));
            return;
        }
        const d = res.body;
        renderDetails(d.details);
        byId("sheet-title").textContent = d.title || title || "Episodes";
        const count = d.episode_count;
        byId("sheet-meta").textContent = `${count} episode${count === 1 ? "" : "s"}${d.adult ? " · 18+" : ""}`;
        if (!d.episodes.length) {
            eps.appendChild(make("p", "note", "No episodes listed for this title."));
            return;
        }
        for (const e of d.episodes) {
            const row = make("div", "ep");
            row.appendChild(make("span", "n", `Ep ${e.number}`));
            row.appendChild(make("span", "tt", e.title || `Episode ${e.number}`));
            const dl = make("button", "btn ep-dl", "Download");
            dl.type = "button";
            dl.setAttribute("aria-label", `Download episode ${e.number} in Telegram`);
            dl.addEventListener("click", () => { void requestDownload(id, e.index, dl); });
            row.appendChild(dl);
            eps.appendChild(row);
        }
        animate({ targets: "#sheet .ep", opacity: [0, 1], translateY: [10, 0], delay: (_a = window.anime) === null || _a === void 0 ? void 0 : _a.stagger(28), duration: 320, easing: "easeOutQuad" });
    })
        .catch(() => {
        eps.textContent = "";
        eps.appendChild(make("p", "note", "Offline. Check your connection and reopen this title."));
    });
}
const DOWNLOAD_ERRORS = {
    unauthorized: "Your session ended. Reopen the app from the bot.",
    bad_index: "This episode can't be queued.",
    bad_id: "This title can't be queued.",
    bot_username_missing: "Downloads are not available right now. Please try again later.",
};
async function requestDownload(seriesId, index, button) {
    button.disabled = true;
    button.textContent = "Opening…";
    try {
        const res = await api("/api/v1/app/download-link", {
            method: "POST",
            body: { id: seriesId, index },
        });
        const url = res.body.url;
        if (res.status !== 200 || !res.body.ok || !url) {
            const body = res.body;
            // The server sends setup detail only to admins; members get the plain message.
            toast(body.hint || DOWNLOAD_ERRORS[body.error || ""] || "Could not start the download. Try again.");
            return;
        }
        haptic("medium");
        if (tg && typeof tg.openTelegramLink === "function")
            tg.openTelegramLink(url);
        else
            window.open(url, "_blank", "noopener");
        toast("Opened in Telegram. Continue in the chat to download.");
    }
    catch {
        toast("Offline. Check your connection and try again.");
    }
    finally {
        button.disabled = false;
        button.textContent = "Download";
    }
}
function toast(message) {
    const node = byId("toast");
    node.textContent = message;
    node.classList.add("show");
    if (window.anime && !reducedMotion) {
        window.anime({ targets: node, opacity: [0, 1], translateY: [-10, 0], duration: 260, easing: "easeOutQuad" });
    }
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => node.classList.remove("show"), 2600);
}
let toastTimer = 0;
// The card or button that opened the episode sheet gets focus back on close.
let sheetReturnFocus = null;
function closeSheet() {
    if (byId("sheet").classList.contains("hidden"))
        return;
    setHidden("sheet", true);
    const back = sheetReturnFocus;
    sheetReturnFocus = null;
    if (back && back.isConnected)
        back.focus({ preventScroll: true });
}
// ── Admin: all users ───────────────────────────────────────────────────────
function userRow(u) {
    const row = make("div", "glass row");
    row.appendChild(make("div", "avatar", initials(u.first_name)));
    const txt = make("div");
    txt.style.minWidth = "0";
    txt.appendChild(make("div", "name", u.first_name || "(no name)"));
    txt.appendChild(make("div", "sub", `${u.username ? `@${u.username} · ` : ""}${u.id}`));
    row.appendChild(txt);
    return row;
}
function loadUsers() {
    var _a;
    const list = byId("list");
    (_a = state.users.ctl) === null || _a === void 0 ? void 0 : _a.abort();
    const ctl = new AbortController();
    state.users.ctl = ctl;
    list.textContent = "";
    list.appendChild(make("div", "spinner"));
    const qs = `?page=${state.users.page}&size=${PAGE_SIZE}&q=${encodeURIComponent(state.users.q)}`;
    api(`/api/v1/app/users${qs}`, { signal: ctl.signal })
        .then((res) => {
        list.textContent = "";
        if (res.status === 403) {
            list.appendChild(make("p", "note", "Admins only."));
            return;
        }
        if (res.status !== 200 || !res.body.ok) {
            list.appendChild(make("p", "note", "Could not load users right now."));
            return;
        }
        state.users.total = res.body.total;
        const items = res.body.items;
        if (!items.length)
            list.appendChild(make("p", "note", state.users.q ? "No users match that search." : "No users yet."));
        for (const u of items)
            list.appendChild(userRow(u));
        const pages = Math.max(1, Math.ceil(state.users.total / PAGE_SIZE));
        byId("page-info").textContent = `Page ${state.users.page} of ${pages} · ${state.users.total} users`;
        byId("prev").disabled = state.users.page <= 1;
        byId("next").disabled = state.users.page >= pages;
        stagger("#list .row");
    })
        .catch((err) => {
        if (ctl.signal.aborted)
            return;
        list.textContent = "";
        list.appendChild(make("p", "note", "Offline."));
        void err;
    });
}
// ── Decorative 3D backdrop (optional; degrades to the CSS aurora) ──────────
function startOrb() {
    if (reducedMotion)
        return;
    const script = document.createElement("script");
    script.src = "https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js";
    script.async = true;
    script.onload = () => {
        const THREE = window.THREE;
        if (!THREE)
            return;
        const canvas = byId("orb");
        const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        const scene = new THREE.Scene();
        const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
        camera.position.z = 6;
        const mesh = new THREE.Mesh(new THREE.IcosahedronGeometry(1.6, 3), new THREE.MeshPhysicalMaterial({ color: 0x7dd3fc, roughness: 0.15, metalness: 0.1, transmission: 0.6, thickness: 1, transparent: true, opacity: 0.55 }));
        const light = new THREE.DirectionalLight(0xffffff, 1.2);
        light.position.set(2, 3, 4);
        scene.add(mesh, light, new THREE.AmbientLight(0x8899ff, 0.6));
        const resize = () => {
            const w = window.innerWidth;
            const h = window.innerHeight;
            renderer.setSize(w, h, false);
            camera.aspect = w / h;
            camera.updateProjectionMatrix();
        };
        resize();
        window.addEventListener("resize", resize);
        const tick = (t) => {
            mesh.rotation.x = t * 0.00012;
            mesh.rotation.y = t * 0.00018;
            mesh.position.x = Math.sin(t * 0.0003) * 1.2;
            renderer.render(scene, camera);
            requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
    };
    script.onerror = () => { };
    document.head.appendChild(script);
}
// ── Wiring ─────────────────────────────────────────────────────────────────
function wire() {
    document.querySelectorAll("[data-tab]").forEach((b) => {
        b.addEventListener("click", () => selectTab(b.dataset.tab || "home"));
    });
    const sq = byId("sq");
    sq.addEventListener("input", () => {
        if (state.search.timer !== null)
            window.clearTimeout(state.search.timer);
        const q = sq.value.trim().slice(0, 120);
        state.search.timer = window.setTimeout(() => runSearch(q), SEARCH_DEBOUNCE_MS);
    });
    byId("sheet-close").addEventListener("click", closeSheet);
    byId("sheet").addEventListener("click", (e) => { if (e.target === e.currentTarget)
        closeSheet(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape")
        closeSheet(); });
    const uq = byId("q");
    uq.addEventListener("input", () => {
        if (state.users.timer !== null)
            window.clearTimeout(state.users.timer);
        state.users.timer = window.setTimeout(() => {
            state.users.q = uq.value.trim().slice(0, 64);
            state.users.page = 1;
            loadUsers();
        }, USERS_DEBOUNCE_MS);
    });
    byId("prev").addEventListener("click", () => { if (state.users.page > 1) {
        state.users.page--;
        loadUsers();
    } });
    byId("next").addEventListener("click", () => { state.users.page++; loadUsers(); });
    byId("gate-retry").addEventListener("click", () => { void signIn(); });
    // Cursor / touch light across glass cards.
    document.addEventListener("pointermove", (e) => {
        const target = e.target instanceof Element ? e.target : null;
        const card = target === null || target === void 0 ? void 0 : target.closest(".glass");
        if (!card)
            return;
        const r = card.getBoundingClientRect();
        card.style.setProperty("--mx", `${((e.clientX - r.left) / r.width) * 100}%`);
        card.style.setProperty("--my", `${((e.clientY - r.top) / r.height) * 100}%`);
    });
}
wire();
startOrb();
void signIn();
