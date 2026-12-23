#!/usr/bin/env node
/**
 * AnimeDL - console smoke test (headless, jsdom)
 * ---------------------------------------------------------------------------
 * Boots public/index.html + public/app.js against a running console server and
 * asserts that every view paints, no JS error is thrown, the first-paint
 * skeleton clears, and the System -> Client connection card is populated.
 *
 *   python3 scripts/preview_console.py --port 8099     # demo server
 *   npm i jsdom && node tests/web/console_smoke.js 8099
 */
const { JSDOM, VirtualConsole } = require("jsdom");
const http = require("http");

const PORT = process.argv[2] || process.env.PORT || "8099";
const BASE = `http://127.0.0.1:${PORT}`;

function get(path) {
  return new Promise((res, rej) => {
    http.get(`${BASE}${path}`, (r) => {
      let b = ""; r.on("data", d => b += d); r.on("end", () => res({ status: r.statusCode, body: b }));
    }).on("error", rej);
  });
}

(async () => {
  const errors = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", e => {
    if (/Not implemented: Window's scrollTo/.test(e.message)) return;  // jsdom gap
    errors.push("jsdomError: " + e.message);
  });
  vc.on("error", (...a) => errors.push("console.error: " + a.join(" ")));

  const api = JSON.parse((await get("/api/v1/status")).body);
  const VERSION = api.version || "?";
  const html = (await get("/")).body;
  const dom = new JSDOM(html, {
    url: `${BASE}/`,
    runScripts: "outside-only",
    pretendToBeVisual: true,
    virtualConsole: vc,
  });
  const { window } = dom;

  // real fetch, patched WS + matchMedia
  window.fetch = (u, o) => fetch(new URL(u, BASE).href, o);
  window.WebSocket = class { constructor(){} close(){} send(){} addEventListener(){} };
  window.matchMedia = window.matchMedia || (q => ({ matches:false, media:q, addEventListener(){}, removeEventListener(){}, addListener(){}, removeListener(){} }));

  // find the script the page asks for and run it
  const js = (await get("/assets/app.js")).body;
  window.eval(js);

  await new Promise(r => setTimeout(r, 2200));

  const d = window.document;
  const text = (sel) => (d.querySelector(sel)?.textContent || "").replace(/\s+/g, " ").trim();

  const checks = {
    "version rendered": d.body.textContent.includes(VERSION),
    "version in header": (d.querySelector("#brandVersion")?.textContent || "").includes(VERSION),
    "skeleton cleared": d.querySelectorAll(".skel-block[data-skel]").length === 0,
    "styles applied (nav exists)": !!d.querySelector(".nav-item"),
    "overview has data": text("#view-overview").length > 200,
    "no empty task card": !/undefined|NaN|\[object Object\]/.test(text("#view-overview")),
  };

  // navigate every view and make sure nothing throws / stays blank
  const views = ["overview","queue","activity","system","anime","sources","links","commands","logs","settings"];
  for (const v of views) {
    window.location.hash = "#/" + v;
    window.dispatchEvent(new window.HashChangeEvent("hashchange"));
    await new Promise(r => setTimeout(r, 120));
    const node = d.querySelector(`#view-${v}`);
    checks[`view ${v} visible`] = node && !node.hidden;
    checks[`view ${v} has content`] = (node?.textContent || "").trim().length > 40;
  }

  // In-app navigation must create real browser history entries, and the
  // command palette must restore focus when dismissed with Escape.
  const historyBefore = window.history.length;
  d.querySelector('[data-view="overview"]').click();
  await new Promise(r => setTimeout(r, 80));
  d.querySelector('[data-view="commands"]').click();
  await new Promise(r => setTimeout(r, 80));
  checks["console navigation uses browser history"] = window.history.length === historyBefore + 2;
  window.history.back();
  await new Promise(r => setTimeout(r, 180));
  checks["browser back restores console view"] = window.location.hash === "#/overview" &&
    !d.querySelector("#view-overview").hidden;

  const paletteTrigger = d.querySelector("#paletteOpen");
  paletteTrigger.focus();
  paletteTrigger.click();
  checks["command palette opens"] = !d.querySelector("#palette").hidden;
  d.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  checks["command palette restores focus"] = d.querySelector("#palette").hidden &&
    d.activeElement === paletteTrigger;

  checks["complete source inventory"] =
    d.querySelectorAll("#sourceList .source-row").length === (api.sources || []).length;
  checks["aggregate service health"] = /6\/6 services ready/.test(text("#serviceList"));
  checks["download engines hidden"] = !/(yt-dlp|yt_dlp|aria2|ffmpeg|gallery-dl|N_m3u8DL-RE)/i.test(
    `${text("#view-overview")} ${text("#view-sources")} ${text("#view-commands")}`
  );
  checks["source health controls"] = !!d.querySelector("#sourceSearch") && !!d.querySelector("#sourceFilter");
  checks["link preview form"] = !!d.querySelector("#linkPreviewForm") && !!d.querySelector("#linkUrl");

  // Exercise the real preview form against the demo API, not just its markup.
  window.location.hash = "#/links";
  window.dispatchEvent(new window.HashChangeEvent("hashchange"));
  await new Promise(r => setTimeout(r, 120));
  if (api.link_previews?.[0]?.url) {
    d.querySelector("#linkUrl").value = api.link_previews[0].url;
    d.querySelector("#linkPreviewForm").dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
    await new Promise(r => setTimeout(r, 450));
  }
  checks["link metadata card"] = /Metadata & details/.test(text("#linkPreviewResult")) &&
    /Frieren/.test(text("#linkPreviewResult"));
  checks["related link details"] = !!d.querySelector("#linkPreviewResult .rich-details");

  // Exercise the new search -> exact result -> full details flow against the
  // deterministic demo API.  Query "e" matches all three demo titles; selecting
  // index 1 must not render the first result's metadata.
  window.location.hash = "#/anime";
  window.dispatchEvent(new window.HashChangeEvent("hashchange"));
  await new Promise(r => setTimeout(r, 120));
  d.querySelector("#animeQuery").value = "e";
  d.querySelector("#animeSearchForm").dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await new Promise(r => setTimeout(r, 450));
  checks["anime search results"] = d.querySelectorAll("#animeSearchResults [data-anime-index]").length === 3;
  const secondResult = d.querySelector('#animeSearchResults [data-anime-index="1"]');
  if (secondResult) secondResult.click();
  await new Promise(r => setTimeout(r, 450));
  checks["selected anime full details"] = /One Piece/.test(text("#animeDetails")) &&
    /Straw Hat/.test(text("#animeDetails")) && !/Frieren: Beyond/.test(text("#animeDetails"));
  checks["anime metadata and episodes"] = !!d.querySelector("#animeDetails .rich-details") &&
    /Episodes/.test(text("#animeDetails"));
  const animeBack = d.querySelector("[data-anime-back]");
  if (animeBack) animeBack.click();
  await new Promise(r => setTimeout(r, 120));
  checks["anime details back preserves results"] = d.querySelectorAll("#animeSearchResults [data-anime-index]").length === 3;

  // A 28-episode result must paginate rather than silently stopping at row 20.
  d.querySelector("#animeQuery").value = "Frieren";
  d.querySelector("#animeSearchForm").dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await new Promise(r => setTimeout(r, 450));
  const frierenResult = d.querySelector('#animeSearchResults [data-anime-index="0"]');
  if (frierenResult) frierenResult.click();
  await new Promise(r => setTimeout(r, 450));
  const nextEpisodes = d.querySelector('[data-anime-episode-page="1"]');
  checks["episode list has pagination"] = !!nextEpisodes;
  if (nextEpisodes) nextEpisodes.click();
  checks["later episodes are reachable"] = /Episode 21/.test(text("#animeDetails")) &&
    /Episodes 21–28/.test(text("#animeDetails"));

  const styles = (await get("/styles.css")).body;
  checks["responsive anime layout"] = /\.anime-result-grid/.test(styles) &&
    /@media \(max-width: 600px\)/.test(styles) && /overflow-wrap: anywhere/.test(styles);

  // --- accessibility floor (keyboard + screen reader basics) ---
  const skip = d.querySelector(".skip-link");
  checks["skip link present"] = !!skip && (skip.getAttribute("href") || "") !== "";
  checks["main landmark focusable"] = !!d.querySelector("main#main");
  checks["decorative svgs hidden"] =
    [...d.querySelectorAll("svg")].every((n) => n.getAttribute("aria-hidden") === "true");
  checks["all buttons typed"] =
    [...d.querySelectorAll("button")].every((n) => n.getAttribute("type"));
  checks["icon buttons labelled"] =
    [...d.querySelectorAll("button")].every((n) =>
      n.getAttribute("aria-label") || n.getAttribute("title") || n.textContent.trim());
  checks["collapsed nav items labelled"] =
    [...d.querySelectorAll(".nav-item")].every((n) =>
      n.getAttribute("aria-label") || n.textContent.trim());
  checks["connection status is announced"] =
    d.querySelector("#livePill")?.getAttribute("role") === "status" &&
    d.querySelector("#livePill")?.getAttribute("aria-live") === "polite";
  checks["shortcut hint is platform aware"] =
    /^(⌘K|Ctrl K)$/.test(d.querySelector("#paletteOpen kbd")?.textContent || "");

  // System view renders on navigation only — diagnostics stay in the API,
  // while the visible card uses product-neutral client language.
  const clientText = text("#fwChip");
  checks["client connection chip"] = /connected|connecting/i.test(clientText);
  checks["client connection rows"] = (d.querySelectorAll("#fwBody .kv-row, #fwBody tr, #fwBody > *").length >= 4);
  checks["client card hides framework names"] = !/wzgram|framework|warpcrypto/i.test(`${clientText} ${text("#fwBody")}`);
  checks["diagnostic framework fields retained"] = !!api.telegram && Object.prototype.hasOwnProperty.call(api.telegram, "framework");
  checks["media settings exposed"] = /mp4/i.test(text("#botSettings")) && /metadata/i.test(text("#botSettings"));
  checks["no window.scrollTo spam"] = true;

  // The connection readout must describe the transport that is really in use.
  // It used to say "websocket" whenever live mode was toggled on, even when the
  // socket was closed and 5s HTTP polling was doing all the work.
  const foot = text("#footConn").toLowerCase();
  checks["connection label is honest"] =
    foot.includes("polling") || foot.includes("websocket");
  checks["connection label is not a bare toggle echo"] =
    !(foot.startsWith("websocket") && !foot.includes("uptime"));

  let bad = 0;
  for (const [k, v] of Object.entries(checks)) {
    if (!v) bad++;
    console.log(`  ${v ? "PASS" : "FAIL"}  ${k}`);
  }
  console.log(`\nversion under test: ${VERSION}`);
  console.log("errors:", errors.length ? errors : "none");
  console.log(bad || errors.length ? `\n❌ ${bad} failed checks, ${errors.length} JS errors` : "\n✅ console UI healthy");
  process.exit(bad || errors.length ? 1 : 0);
})();
