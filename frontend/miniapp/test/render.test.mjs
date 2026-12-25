// Render check for the Mini App search rail.
// Loads the real public/app.html and the compiled public/miniapp/app.js in jsdom.
// The network is stubbed: session, sources, and the SSE search stream.
// Every event is built with Node's own TextEncoder, so no realm mismatch.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { TextEncoder, TextDecoder } from "node:util";
import { JSDOM } from "jsdom";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
// Drop the external <script src> tags (Telegram SDK, vendor, app.js); app.js is evaluated directly.
const html = readFileSync(resolve(root, "public/app.html"), "utf8").replace(/<script[^>]*src=[^>]*><\/script>/g, "");
const appJs = readFileSync(resolve(root, "public/miniapp/app.js"), "utf8");

function jsonRes(status, body) {
  return { status, ok: status >= 200 && status < 300, json: async () => body, body: null };
}

function sseRes(events) {
  const bytes = new TextEncoder().encode(
    events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(""),
  );
  let sent = false;
  return {
    status: 200,
    ok: true,
    body: { getReader: () => ({ read: async () => (sent ? { done: true, value: undefined } : ((sent = true), { done: false, value: bytes })) }) },
  };
}

function boot(searchEvents, seen = []) {
  const dom = new JSDOM(html, { url: "https://app.test/app", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.TextEncoder = TextEncoder;
  w.TextDecoder = TextDecoder;
  w.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  w.animeCalls = [];
  w.anime = Object.assign((p) => { w.animeCalls.push(p); return p; }, { stagger: () => 0 });
  w.Telegram = { WebApp: { initData: "signed", ready() {}, expand() {}, HapticFeedback: { impactOccurred() {} } } };
  w.fetch = async (url, init = {}) => {
    seen.push({ url, auth: init.headers && init.headers.Authorization });
    if (url.startsWith("/api/v1/app/session"))
      return jsonRes(200, { ok: true, token: "tok", user: { id: 1, first_name: "Ana", username: "ana" }, is_admin: false });
    if (url.startsWith("/api/v1/app/sources"))
      return jsonRes(200, { ok: true, adult_allowed: false, sources: [{ key: "animepahe", name: "AnimePahe", adult: false }] });
    if (url.startsWith("/api/v1/app/search/stream")) return sseRes(searchEvents);
    return jsonRes(404, { ok: false });
  };
  w.eval(appJs);
  return w;
}

async function waitFor(check, timeout = 4000) {
  const end = Date.now() + timeout;
  for (;;) {
    const value = check();
    if (value) return value;
    if (Date.now() > end) throw new Error("timed out waiting for the UI");
    await new Promise((r) => setTimeout(r, 25));
  }
}

async function search(w, q) {
  await waitFor(() => w.document.getElementById("sq") && !w.document.getElementById("app").classList.contains("hidden"));
  const input = w.document.getElementById("sq");
  input.value = q;
  input.dispatchEvent(new w.Event("input", { bubbles: true }));
}

const RESULTS = [
  { id: "p:1", title: "Frieren", source: "AnimePahe", type: "TV", cover: "https://img.test/a.jpg", provider: "animepahe", adult: false },
  { id: "p:2", title: "Blue Lock", source: "AnimePahe", type: "TV", cover: "", provider: "animepahe", adult: false },
  { id: "p:3", title: "Adult title", source: "AnimePahe", type: "OVA", cover: "", provider: "animepahe", adult: true },
];

test("search rail renders one poster per streamed result, with no skeletons left", async () => {
  const seen = [];
  const w = boot([
    ["source", { key: "animepahe", outcome: "ok", done: 1, total: 1 }],
    ["result", RESULTS[0]],
    ["result", RESULTS[1]],
    ["result", RESULTS[2]],
    ["done", { count: 3 }],
  ], seen);
  await search(w, "frieren");
  const rail = await waitFor(() => {
    const live = w.document.getElementById("livebar").textContent;
    return live.includes("done") ? w.document.querySelector("#sresults .rail") : null;
  });
  const posters = rail.querySelectorAll(".poster:not(.skeleton)");
  assert.equal(posters.length, 3);
  assert.equal(rail.querySelectorAll(".skeleton").length, 0);
  assert.equal(w.document.getElementById("livebar").textContent, "3 results · done");

  // Cover image when present, a letter fallback when not, and the 18+ badge on the adult card.
  assert.equal(posters[0].querySelector("img.poster-img").getAttribute("src"), "https://img.test/a.jpg");
  assert.equal(posters[1].querySelector(".fallback").textContent, "B");
  assert.equal(posters[2].querySelector(".badge18").textContent, "18+");

  // The request carried the signed-in token.
  const stream = seen.find((r) => r.url.startsWith("/api/v1/app/search/stream"));
  assert.equal(stream.auth, "Bearer tok");
});

test("a search with no results says so and clears the skeletons", async () => {
  const w = boot([["done", { count: 0 }]]);
  await search(w, "zzzz");
  await waitFor(() => w.document.querySelector("#sresults .note"));
  assert.equal(w.document.querySelectorAll("#sresults .skeleton").length, 0);
  assert.match(w.document.querySelector("#sresults .note").textContent, /No results for “zzzz”/);
});

test("a stream error is shown in the live bar, not as a blank page", async () => {
  const w = boot([["error", { error: "sources unavailable" }]]);
  await search(w, "frieren");
  const live = await waitFor(() => {
    const t = w.document.getElementById("livebar").textContent;
    return t.includes("stopped") ? t : null;
  });
  assert.equal(live, "Search stopped: sources unavailable");
});

// ── Episode sheet and the Download button ──────────────────────────────────

const SERIES = {
  ok: true,
  title: "Frieren",
  cover: "",
  adult: false,
  details: { description: "A mage's journey.", status: "Finished", type: "TV", year: "2023", score: "9.3", source: "AnimePahe", genres: ["Fantasy"] },
  episode_count: 2,
  episodes: [
    { index: 0, number: "1", title: "The Journey's End" },
    { index: 1, number: "2", title: "Killing Magic" },
  ],
};

function bootWithRoutes(extra) {
  const seen = [];
  const w = boot([["result", RESULTS[0]], ["done", { count: 1 }]], seen);
  const base = w.fetch;
  w.fetch = async (url, init = {}) => {
    seen.push({ url, method: init.method || "GET", body: init.body, auth: init.headers && init.headers.Authorization });
    const hit = extra(url, init);
    return hit || base(url, init);
  };
  return { w, seen };
}

async function openFirstTitle(w) {
  await search(w, "frieren");
  const poster = await waitFor(() => w.document.querySelector("#sresults .poster:not(.skeleton)"));
  poster.click();
  await waitFor(() => w.document.querySelector("#sheet-eps .ep .ep-dl"));
}

test("episode rows show a Download button that hands off to the bot", async () => {
  const { w, seen } = bootWithRoutes((url, init) => {
    if (url.startsWith("/api/v1/app/series")) return jsonRes(200, SERIES);
    if (url === "/api/v1/app/download-link" && init.method === "POST")
      return jsonRes(200, { ok: true, url: "https://t.me/animedl_bot?start=dl_abc", expires_in: 600 });
    return null;
  });
  let opened = null;
  w.Telegram.WebApp.openTelegramLink = (u) => { opened = u; };
  await openFirstTitle(w);

  const buttons = w.document.querySelectorAll("#sheet-eps .ep .ep-dl");
  assert.equal(buttons.length, 2);
  assert.equal(buttons[1].getAttribute("aria-label"), "Download episode 2 in Telegram");

  buttons[1].click();
  await waitFor(() => opened);
  assert.equal(opened, "https://t.me/animedl_bot?start=dl_abc");

  const post = seen.find((r) => r.url === "/api/v1/app/download-link");
  assert.equal(post.auth, "Bearer tok");
  assert.deepEqual(JSON.parse(post.body), { id: "p:1", index: 1 });
  assert.match(w.document.getElementById("toast").textContent, /Opened in Telegram/);
});

test("a member who hits a missing BOT_USERNAME gets the plain message, not server setup detail", async () => {
  const { w } = bootWithRoutes((url, init) => {
    if (url.startsWith("/api/v1/app/series")) return jsonRes(200, SERIES);
    if (url === "/api/v1/app/download-link" && init.method === "POST")
      return jsonRes(503, { ok: false, error: "bot_username_missing" });
    return null;
  });
  await openFirstTitle(w);
  w.document.querySelector("#sheet-eps .ep .ep-dl").click();
  const toast = await waitFor(() => {
    const t = w.document.getElementById("toast");
    return t.classList.contains("show") ? t.textContent : null;
  });
  assert.equal(toast, "Downloads are not available right now. Please try again later.");
  assert.doesNotMatch(toast, /BOT_USERNAME|restart/);
});

test("an admin sees the setup hint from the server", async () => {
  const { w } = bootWithRoutes((url, init) => {
    if (url.startsWith("/api/v1/app/series")) return jsonRes(200, SERIES);
    if (url === "/api/v1/app/download-link" && init.method === "POST")
      return jsonRes(503, { ok: false, error: "bot_username_missing", hint: "Set BOT_USERNAME, then restart." });
    return null;
  });
  await openFirstTitle(w);
  w.document.querySelector("#sheet-eps .ep .ep-dl").click();
  const toast = await waitFor(() => {
    const t = w.document.getElementById("toast");
    return t.classList.contains("show") ? t.textContent : null;
  });
  assert.equal(toast, "Set BOT_USERNAME, then restart.");
});

// ── Regressions from the polish pass ───────────────────────────────────────

test("the search results animate in when the search tab opens (stagger targets real cards)", async () => {
  const w = boot([["result", RESULTS[0]], ["done", { count: 1 }]]);
  await search(w, "frieren");
  await waitFor(() => w.document.querySelector("#sresults .poster:not(.skeleton)"));
  w.document.querySelector('[data-tab="search"]').click();
  assert.ok(
    w.animeCalls.some((p) => p.targets === "#sresults .poster"),
    "stagger should target .poster, the class results actually use",
  );
});

test("the episode sheet takes focus on open and returns it to the card on Escape", async () => {
  const { w } = bootWithRoutes((url) => (url.startsWith("/api/v1/app/series") ? jsonRes(200, SERIES) : null));
  await search(w, "frieren");
  const poster = await waitFor(() => w.document.querySelector("#sresults .poster:not(.skeleton)"));
  poster.focus();
  poster.click();
  await waitFor(() => w.document.querySelector("#sheet-eps .ep"));
  assert.equal(w.document.activeElement.id, "sheet-close");

  w.document.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Escape" }));
  assert.ok(w.document.getElementById("sheet").classList.contains("hidden"));
  assert.equal(w.document.activeElement, poster);
});
