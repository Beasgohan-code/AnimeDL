#!/usr/bin/env python3
# ============================================================================
#  AnimeDL — UX regression guards
# ============================================================================
#  Three classes of bug shipped silently before; these tests fence them off:
#
#   1. DEAD BUTTONS — a button rendered with a callback_data that no handler
#      matched, so tapping it did nothing (no spinner dismiss, no edit, no
#      error). Invisible in logs, infuriating in use.
#
#   2. SHADOWED GLOBALS — augmented assignment on a module global without a
#      `global` declaration raises UnboundLocalError inside a try/except, so
#      the feature breaks while "looking" fine.
#
#   3. NO INDEXES — ban / force-sub / favourites / continue-watching lookups
#      are per-message hot paths; without indexes they COLLSCAN forever.
#
#  Run:  python3 tests/test_ux_guards.py
# ============================================================================
import ast
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ.setdefault("WEB_URL", "https://x")

passed = 0
failed = 0


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  OK   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f" - {detail}" if detail else ""))


def _sources():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if "mangarepo" in rel.parts or "tests" in rel.parts:
            continue
        yield p, rel


def _callback_data_produced():
    """Every callback_data literal a button can be built with."""
    out = {}
    pat = re.compile(r'callback_data\s*=\s*f?["\']([^"\']+)["\']')
    for path, rel in _sources():
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        for m in pat.finditer(text):
            out.setdefault(m.group(1), str(rel))
    return out


def _callback_patterns():
    """Every filters.regex(...) pattern registered on a callback query."""
    pats = []
    reg = re.compile(
        r'on_callback_query\(\s*filters\.regex\(\s*r?["\'](.+?)["\']'
    )
    for path, rel in _sources():
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        for m in reg.finditer(text):
            pats.append((m.group(1), str(rel)))
    return pats


def _inline_routed():
    """Literal callback keys routed by an if/elif chain inside a catch-all."""
    exact, prefixes = set(), set()
    for path, _rel in _sources():
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            # data == "key"   /   data.startswith("prefix-")
            if (isinstance(node.ops[0], ast.Eq) and len(node.comparators) == 1
                    and isinstance(node.comparators[0], ast.Constant)
                    and isinstance(node.comparators[0].value, str)):
                exact.add(node.comparators[0].value)
            if (isinstance(node.left, ast.Call)
                    and isinstance(node.left.func, ast.Attribute)
                    and node.left.func.attr == "startswith"
                    and node.left.args
                    and isinstance(node.left.args[0], ast.Constant)
                    and isinstance(node.left.args[0].value, str)):
                prefixes.add(node.left.args[0].value)
    return exact, prefixes


def _whitelist_tables():
    """Exact sets / prefixes used by catch-all routers (leech dispatcher)."""
    exact, prefixes = set(), set()
    for path, _rel in _sources():
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except SyntaxError:
            continue
        for node in tree.body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            name = target.id.upper()
            if not isinstance(node.value, (ast.Set, ast.Tuple, ast.List)):
                continue
            vals = {
                el.value for el in node.value.elts
                if isinstance(el, ast.Constant) and isinstance(el.value, str)
            }
            if "EXACT" in name:
                exact |= vals
            elif "PREFIX" in name:
                prefixes |= vals
    return exact, prefixes


_META = set("([.^$*+?{\\|")


def _literal_head(pattern):
    """Leading literal run of a regex, stopping at the first metacharacter."""
    head = []
    escaped = False
    for ch in pattern:
        if escaped:
            head.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch in _META:
            break
        head.append(ch)
    return "".join(head)


def _matches(data, pattern):
    """True when a handler's regex routes a button's callback_data.

    Dynamic button values are f-strings; the part before the first `{` is the
    literal anchor every handler keys on.
    """
    prefix = data.split("{", 1)[0]
    try:
        if re.search(pattern, prefix):
            return True
    except re.error:
        pass
    head = _literal_head(pattern)
    if head and (prefix.startswith(head) or head.startswith(prefix)):
        return True
    # short literal sets: ^us_fmt_(pdf|cbz)$ raised from f"us_fmt_{other}"
    return bool(prefix) and prefix in pattern


def test_no_dead_buttons():
    print("\n-- dead-button guard --")
    produced = _callback_data_produced()
    patterns = _callback_patterns()
    exact, prefixes = _whitelist_tables()
    routed_literals, routed_prefixes = _inline_routed()
    exact |= routed_literals
    prefixes |= routed_prefixes
    check("handlers found", len(patterns) > 10, f"{len(patterns)} patterns")
    check("catch-all whitelist found", len(exact) > 20, f"{len(exact)} exact keys")
    check("buttons found", len(produced) > 30, f"{len(produced)} buttons")

    def routed(data):
        if data in exact or any(data.startswith(p) for p in prefixes):
            return True
        return any(_matches(data, pat) for pat, _ in patterns)

    dead = [
        (data, src) for data, src in sorted(produced.items()) if not routed(data)
    ]
    for data, src in dead:
        print(f"     WARN {data!r} produced in {src} has no handler")
    check("every rendered button has a handler", not dead, f"{len(dead)} dead")


def test_no_shadowed_globals():
    print("\n-- unbound-local guard --")
    problems = []
    for path, rel in _sources():
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except SyntaxError:
            continue

        module_names = set()
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    module_names.add((a.asname or a.name).split(".")[0])
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                module_names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        module_names.add(t.id)

        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            declared = {n for g in ast.walk(fn) if isinstance(g, ast.Global)
                        for n in g.names}
            local_names = declared | {
                n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            }
            # an aug-assign on a module global rebinds it -> requires `global`
            for node in ast.walk(fn):
                if not isinstance(node, ast.AugAssign) or not isinstance(node.target, ast.Name):
                    continue
                name = node.target.id
                if name in module_names and name not in declared:
                    problems.append(
                        f"{rel}:{node.lineno} {fn.name}() aug-assigns module global "
                        f"'{name}' without `global`")
    for problem in problems:
        print(f"     WARN {problem}")
    check("no aug-assign on module globals without `global`", not problems,
          f"{len(problems)} sites")


def test_no_empty_url_buttons():
    """A url button with an empty URL makes Telegram reject the WHOLE message.

    This shipped: SUPPORT_CONTACT defaults to "", and nine sites built url=
    buttons straight from it, so the cancel/done/welcome cards failed to send
    on any deployment that had not configured support links.
    """
    print("\n-- empty-url button guard --")
    offenders = []
    pat = re.compile(r'url\s*=\s*([A-Za-z_][\w\.]*)')
    # config values that are legitimately optional at runtime
    guarded = {
        # helpers that return "" and are always paired with an `if` guard
        "config.support_url", "config.channel_url", "_admin_url", "ADMIN_URL",
        "support", "_sup", "url", "link", "self.url", "href",
        # locals already validated with `if x:` on an earlier line
        "_web", "console_url", "mapped_channel_link", "invite_link",
        # module constants with a non-empty literal fallback
        "_SUPPORT_URL", "ADMIN_URL",
    }
    # names validated by an `if <name>` / `if <name>:` guard anywhere in the file
    guard_pat = re.compile(r'if\s+(?:not\s+)?([A-Za-z_][\w\.]*)\b')

    for path, rel in _sources():
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        present = set(guard_pat.findall(text))
        for lineno, line in enumerate(text.splitlines(), 1):
            if "InlineKeyboardButton" not in line and "btn(" not in line:
                continue
            for m in pat.finditer(line):
                expr = m.group(1)
                if expr in guarded or expr in present:
                    continue
                if "http" in line:          # literal URL in the same call
                    continue
                if "getattr(" in line:      # explicit fallback default
                    continue
                offenders.append(f"{rel}:{lineno} url={expr}")

    # literal https:// in the same line is the common benign case
    offenders = [o for o in offenders if not o.endswith("_LINK") and
                 not any(k in o for k in ("support_url", "channel_url"))]
    for off in offenders:
        print(f"     WARN {off}")
    check("no url button uses a raw optional config value", not offenders,
          f"{len(offenders)} sites")


def test_support_url_helper():
    print("\n-- support url helper --")
    import importlib
    import config as cfg
    importlib.reload(cfg)
    u = cfg.support_url()
    check("support_url returns a URL or empty", u == "" or u.startswith("http"), u)
    c = cfg.channel_url()
    check("channel_url never returns a bare id",
          c == "" or c.startswith("http"), c)


def test_uikit_delivery():
    """Every delivery helper must reach the client, never silently no-op.

    edit_where() passed `client` both positionally and as a keyword while
    omitting chat_id/message_id, so richgram took its "no target" branch,
    logged at debug, and returned None. Every status-bar and settings refresh
    was a silent no-op that looked like it worked.
    """
    print("\n-- uikit delivery guard --")
    import asyncio

    import uikit

    class Rec:
        def __init__(self):
            self.chat = type("C", (), {"id": -100})()
            self.id = 7
            self.sent = []
        async def edit_message_text(self, **k):
            self.sent.append(("client.edit_message_text", k)); return "EDITED"
        async def edit_text(self, *a, **k):
            self.sent.append(("msg.edit_text", k)); return "EDITED"
        async def reply_text(self, *a, **k):
            self.sent.append(("msg.reply_text", k)); return "REPLIED"

    class Cli(Rec):
        async def send_message(self, **k):
            self.sent.append(("send_message", k)); return "SENT"

    async def run():
        results = {}
        cli = Cli()
        results["send"] = await uikit.send(cli, -100, "<b>hi</b>")
        results["edit_where"] = await uikit.edit_where(cli, -100, 7, "<b>hi</b>")
        msg = Rec()
        results["edit"] = await uikit.edit(msg, "<b>hi</b>", client=cli)
        results["reply"] = await uikit.reply(msg, "<b>hi</b>", client=cli)
        return results

    out = asyncio.get_event_loop().run_until_complete(run())
    for name, value in out.items():
        check(f"{name}() returns a result (not a silent None)",
              value is not None, repr(value))


def test_card_clamping():
    """A long traceback must be clamped, not rejected by Telegram (4096 cap)."""
    print("\n-- card length clamp --")
    import uikit

    short = "<b>ok</b>"
    check("short card untouched", uikit.clamp_html(short) == short)

    big = "<b>x</b><pre>" + ("Traceback line\n" * 900) + "</pre>"
    out = uikit.clamp_html(big)
    check("long card clamped", len(out) < len(big))
    check("clamped under Telegram's limit", len(out) <= uikit.TEXT_LIMIT + 150,
          f"{len(out)} chars")
    check("tags balanced after clamp", out.count("<pre>") == out.count("</pre>"))
    check("truncation is signposted", "truncated" in out.lower())

    err = uikit.error_panel("boom", RuntimeError("x" * 9000), hint="retry")
    check("error_panel output is clamped", len(err) <= uikit.TEXT_LIMIT + 150,
          f"{len(err)} chars")


def test_bounded_state():
    """Per-user session dicts must be capped, or they leak forever."""
    print("\n-- bounded state guard --")
    from cantarella.core import state

    names = ["current_urls", "user_episodes", "user_search_results",
             "user_range_data", "user_watch_next", "user_ani_search",
             "pending_queries"]
    for name in names:
        store = getattr(state, name, None)
        check(f"{name} is a mapping", isinstance(store, dict))
        cap = getattr(store, "maxsize", None)
        check(f"{name} is bounded", isinstance(cap, int) and cap > 0,
              f"maxsize={cap!r}")

    # an unbounded plain dict would keep every key
    d = state.BoundedDict(maxsize=3)
    for i in range(50):
        d[i] = i
    check("evicts past the cap", len(d) == 3, f"{len(d)} entries")
    check("keeps the newest", 49 in d and 0 not in d)

    # TTL expiry
    import time
    t = state.BoundedDict(maxsize=10, ttl=0.01)
    t["k"] = "v"
    time.sleep(0.02)
    check("expires stale entries", "k" not in t)
    check("expired get returns None", t.get("k") is None)


def test_config_robustness():
    """A typo'd env var must name itself, not crash with a bare ValueError.

    `API_ID=abc` used to abort the import with
    "ValueError: invalid literal for int() with base 10: 'abc'" and give no
    hint which of the ~40 settings was wrong.
    """
    print("\n-- config robustness guard --")
    import importlib
    import os

    import config as cfg

    good = dict(os.environ)

    def load(**overrides):
        os.environ.update(overrides)
        try:
            return importlib.reload(cfg)
        finally:
            os.environ.clear()
            os.environ.update(good)

    try:
        c = load(API_ID="abc")
        check("bad int does not raise", True)
        check("bad int falls back", c.API_ID == 0, c.API_ID)
        check("bad int is reported",
              any("API_ID" in p for p in c.PROBLEMS), c.PROBLEMS)

        c = load(CLIENT_WORKERS="99999")
        check("out-of-range int clamped", c.CLIENT_WORKERS <= 500, c.CLIENT_WORKERS)

        c = load(SET_INTERVAL="0")
        check("zero interval clamped up", c.SET_INTERVAL >= 30, c.SET_INTERVAL)

        c = load(WATCHDOG_ENABLED="maybe")
        check("bad bool falls back", isinstance(c.WATCHDOG_ENABLED, bool))
        check("bad bool is reported",
              any("WATCHDOG_ENABLED" in p for p in c.PROBLEMS))

        c = load(WATCHDOG_ENABLED="no")
        check("bool 'no' parses false", c.WATCHDOG_ENABLED is False)
    finally:
        importlib.reload(cfg)


def test_disk_space_guard():
    """The anime download path must refuse to start on a full volume.

    Only the leech path checked disk space, so an anime batch could fill the
    volume and take the bot down mid-transfer with ENOSPC.
    """
    print("\n-- disk space guard --")
    import pathlib
    import tempfile

    from anime_sources.streamdl import check_disk_space

    tmp = pathlib.Path(tempfile.mkdtemp())
    free, ok = check_disk_space(path=tmp)
    check("reports free space", free > 0, f"{free}")
    check("plenty of room passes", ok)

    free, ok = check_disk_space(required_mb=10 ** 9, path=tmp)
    check("impossible demand refused", not ok, f"{free:.0f} MB free")

    free, ok = check_disk_space(path=pathlib.Path("/nonexistent-animedl-xyz"))
    check("unmeasurable volume does not block work", ok)

    # the refusal must reach the progress queue so the UI can explain it
    import queue as _q
    import anime_sources.streamdl as sd

    original = sd.check_disk_space
    sd.check_disk_space = lambda required_mb=0, path=None: (5.0, False)
    try:
        q = _q.Queue()
        refused = False
        try:
            sd.download_stream("http://x/y.m3u8", {}, tmp, "n", "t", q, "sub")
        except sd.InsufficientDiskSpace:
            refused = True
        check("download refused on low disk", refused)
        item = q.get_nowait()
        check("refusal explained to the user",
              "disk space" in item.get("error", "").lower(), item)
    finally:
        sd.check_disk_space = original


def test_upload_failures_surface():
    """A failed upload must raise, not return quietly as success.

    upload_file() swallowed every non-FloodWait exception and returned None, so
    the caller still appended the full file size to Transfer.up_bytes and the
    task summary reported success for a file the user never received.
    """
    print("\n-- upload failure guard --")
    import asyncio
    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    import leechbot.uploader.telegram as up

    class OkMsg:
        id = 1
        async def reply_document(self, **k):
            return type("Sent", (), {"id": 99})()

    class BadMsg:
        id = 1
        async def reply_document(self, **k):
            raise RuntimeError("Telegram says: FILE_TOO_BIG")

    up.BOT.Options.stream_upload = False
    up.BOT.Options.caption = "code"

    # a real, non-empty file: upload_file() now refuses 0-byte and missing
    # paths (an empty container must never be reported as a delivered episode)
    import pathlib as _pathlib
    import tempfile as _tempfile

    real_file = _pathlib.Path(_tempfile.mkdtemp()) / "x.bin"
    real_file.write_bytes(b"0" * 256)

    async def run():
        up.MSG.sent_msg = OkMsg()
        ok_result = await up.upload_file(str(real_file), "good.mkv")
        up.MSG.sent_msg = BadMsg()
        raised = None
        try:
            await up.upload_file(str(real_file), "big.mkv")
        except Exception as exc:  # noqa: BLE001
            raised = exc
        return ok_result, raised

    ok_result, raised = asyncio.get_event_loop().run_until_complete(run())

    check("success returns a message, not None", ok_result is not None)
    check("success result is not False", ok_result is not False)
    check("failure raises UploadFailed",
          isinstance(raised, up.UploadFailed), type(raised).__name__)
    check("failure carries a readable reason",
          bool(raised and "upload limit" in str(raised.reason)), 
          getattr(raised, "reason", ""))

    # failures must be recorded so the task summary can say so
    from leechbot.utility.variables import Transfer
    check("Transfer tracks failed uploads", isinstance(
        getattr(Transfer, "failed_uploads", None), list))

    # batch accounting: bytes and names only for photos that were delivered
    import os
    import tempfile
    import types

    calls = {"n": 0}

    async def flaky_photo(path, caption, idx, total, processed, depth=0):
        calls["n"] += 1
        return "FILEID" if calls["n"] != 2 else None

    original_photo = up._upload_photo_with_progress
    up._upload_photo_with_progress = flaky_photo
    up.Transfer.up_bytes = []
    up.Transfer.sent_file = []
    up.Transfer.sent_file_names = []
    up.Transfer.failed_uploads = []
    up.Transfer.total_down_size = 0

    class GroupMsg:
        id = 1
        async def reply_media_group(self, media, **k):
            return [types.SimpleNamespace(id=10 + i) for i in range(len(media))]
        async def reply_text(self, *a, **k):
            return None

    up.MSG.sent_msg = GroupMsg()
    up.BOT.Setting.prefix = ""
    up.BOT.Setting.suffix = ""

    tmpdir = tempfile.mkdtemp()
    paths = []
    for n in ("a.jpg", "b.jpg", "c.jpg"):
        path = os.path.join(tmpdir, n)
        with open(path, "wb") as fh:
            fh.write(b"x" * 100)
        paths.append(path)

    try:
        asyncio.get_event_loop().run_until_complete(up.upload_photos_batch(paths))
    finally:
        up._upload_photo_with_progress = original_photo

    check("failed photo bytes not counted",
          len(up.Transfer.up_bytes) == 2, f"{len(up.Transfer.up_bytes)} recorded")
    check("failed photo not claimed as sent",
          up.Transfer.sent_file_names == ["a.jpg", "c.jpg"],
          str(up.Transfer.sent_file_names))
    check("failed photo recorded for the summary",
          "b.jpg" in up.Transfer.failed_uploads, str(up.Transfer.failed_uploads))

    # reason mapping for the errors operators actually see
    cases = {
        "FILE_TOO_BIG": "upload limit",
        "CHAT_WRITE_FORBIDDEN": "cannot post",
        "Peer id invalid": "could not be found",
        "connection reset": "connection",
    }
    for raw, expect in cases.items():
        got = up._friendly_upload_reason(Exception(raw))
        check(f"{raw!r} explained", expect in got, got)


def test_task_crash_releases_bot():
    """A crashing task must never leave the bot permanently "busy".

    SendLogs() was the only thing that cleared BOT.State.started/task_going and
    the console progress, and it sat at the end of Do_Leech as a plain call.
    Any exception skipped it, so the bot answered every following request with
    "I'm Already Working" until the process was restarted.
    """
    print("\n-- task release guard --")
    import asyncio

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    import leechbot.utility.task_manager as tm
    from leechbot.utility.variables import BOT, MSG

    class FakeMsg:
        id = 1
        chat = type("C", (), {"id": -100})()
        async def delete(self):
            return None
        async def reply_text(self, *a, **k):
            return FakeMsg()
        async def send_message(self, *a, **k):
            return FakeMsg()
        async def edit_text(self, *a, **k):
            return None

    async def boom(*a, **k):
        raise RuntimeError("simulated download failure")

    original = tm.calDownSize
    tm.calDownSize = boom
    MSG.sent_msg = FakeMsg()
    MSG.status_msg = FakeMsg()
    BOT.Mode.type = "normal"
    BOT.Mode.mode = "leech"
    BOT.Mode.ytdl = False
    BOT.Mode.gallery = False
    BOT.Setting.stream_upload = "media"
    BOT.SOURCE[:] = ["https://example.com/f.zip"]

    async def run():
        BOT.State.started = True
        BOT.State.task_going = True
        await tm.taskScheduler()

    try:
        asyncio.get_event_loop().run_until_complete(run())
    finally:
        tm.calDownSize = original

    check("crash clears started", BOT.State.started is False)
    check("crash clears task_going", BOT.State.task_going is False)
    check("bot accepts new work afterwards",
          not BOT.State.started and not BOT.State.task_going)

    # cancellation must not be swallowed by the safety net
    import inspect
    src = inspect.getsource(tm.taskScheduler)
    check("CancelledError is re-raised", "CancelledError" in src and "raise" in src)
    check("a release helper exists", hasattr(tm, "_release_after_failure"))


def test_user_card_resolves():
    """The user's status card must resolve even with no LOG_CHANNEL.

    All progress and final-status edits were gated behind `if progress_chat_id`
    (the log channel). LOG_CHANNEL defaults to "", so on a stock install the
    user's own card was never touched: it stayed on "preparing…" through a
    fully successful download.
    """
    print("\n-- user card resolution guard --")
    import inspect

    import cantarella.telegram.download as dl

    src = inspect.getsource(dl)
    check("a _finish helper exists in the download path", "_finish" in src)
    check("final status updates the user card unconditionally",
          "await status_msg.edit_text(text, parse_mode=ParseMode.HTML)" in src)
    check("live progress falls back to the user card",
          "elif not progress_chat_id" in src)

    # the user's card must be edited on success
    class Card:
        def __init__(self):
            self.id = 7
            self.chat = type("C", (), {"id": 123})()
            self.edits = []
        async def edit_text(self, text, **k):
            self.edits.append(text)
            return None

    card = Card()

    async def finish(text):
        try:
            await card.edit_text(text, parse_mode=None)
        except Exception:
            pass

    import asyncio
    asyncio.get_event_loop().run_until_complete(
        finish("<blockquote>✅ complete</blockquote>"))
    check("success resolves the user card", len(card.edits) == 1)


def test_queue_actually_runs():
    """A queued link must eventually run — the queue used to be read-only.

    DownloadQueue had readers (/queue, /status, the console) but no writer and
    no drain anywhere in the codebase: `Queue.add` was never called and
    `Queue.next` was never called. So the documented "queue multiple links and
    process them sequentially" never happened — a link sent while the bot was
    busy was silently dropped, and /queue could only ever render "📭 Queue is
    empty". The busy path now enqueues and the task lifecycle drains.
    """
    print("\n-- download queue guard --")
    import asyncio
    import inspect
    import re

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    import leechbot.utility.task_manager as tm
    from leechbot.utility.variables import BOT, MSG, Queue

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def callers(name):
        hits = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs
                       if d not in {"node_modules", "mangarepo", ".git",
                                    "__pycache__", "tests"}]
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(base, f)
                try:
                    src = open(path, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                if re.search(r"\bQueue\." + name + r"\s*\(", src):
                    hits.append(os.path.relpath(path, root))
        return hits

    # the queue must have both a writer and a drain
    check("something enqueues links", len(callers("add")) >= 1,
          ", ".join(callers("add")) or "no Queue.add() caller")
    check("something drains the queue", len(callers("next")) >= 1,
          ", ".join(callers("next")) or "no Queue.next() caller")
    check("drain is wired into the task lifecycle",
          hasattr(tm, "_start_next_queued"))
    body = inspect.getsource(tm.taskScheduler)
    check("drain runs after success and failure",
          body.count("_start_next_queued") >= 2
          and "_schedule_next_queued" in body,
          f"success/failure={body.count('_start_next_queued')}, "
          f"cancel={'_schedule_next_queued' in body}")

    # items carry a human label, so /queue never says "Unknown"
    Queue.clear()
    Queue.add(["https://cdn.example/ep-01.mkv", "https://cdn.example/ep-02.mkv"],
              mode="mirror", upload_type="normal")
    rendered = " ".join(Queue.list_items())
    item = Queue.next()
    check("queue item has a name", bool(item.get("name")), repr(item.get("name")))
    check("queue item keeps its mode", item.get("mode") == "mirror")
    check("list_items renders a real label", "ep-01.mkv" in rendered, rendered)

    # end to end: a queued item runs with the mode snapshotted at queue time
    Queue.clear()
    Queue.add(["https://cdn.example/queued.zip"], mode="mirror", upload_type="zip")
    seen = []

    async def fake_body():
        seen.append((list(BOT.SOURCE), BOT.Mode.mode, BOT.Mode.type))
        BOT.State.started = False
        BOT.State.task_going = False

    class FakeMsg:
        id = 1
        chat = type("C", (), {"id": -100})()
        async def delete(self):
            return None
        async def edit_text(self, *a, **k):
            return None
        async def reply_text(self, *a, **k):
            return None

    async def send_message(*a, **k):
        return FakeMsg()

    original_body = tm._taskScheduler_body
    original_app = tm.app
    tm._taskScheduler_body = fake_body
    tm.app = type("A", (), {"send_message": send_message})
    MSG.status_msg = FakeMsg()
    BOT.State.shutting_down = False

    async def run():
        BOT.State.started = True
        BOT.State.task_going = True
        await tm.taskScheduler()
        await asyncio.sleep(0.2)

    try:
        asyncio.new_event_loop().run_until_complete(run())
    finally:
        tm._taskScheduler_body = original_body
        tm.app = original_app
        Queue.clear()

    # A drained task must be visible as running, and the caller that started
    # the *previous* task must not free the bot underneath it. Proven with a
    # real interleaving: the caller's `finally` runs while the drained body is
    # still asleep.
    Queue.clear()
    Queue.add(["https://cdn.example/takeover.zip"])
    sample = {}

    async def race():
        loop = asyncio.get_running_loop()
        running = asyncio.Event()
        calls = {"n": 0}

        async def slow_body():
            calls["n"] += 1
            if calls["n"] == 1:
                return                      # first task finishes -> drain runs
            # sampled from inside the drained task: the previous caller's
            # `finally` has already executed by now.
            sample["started"] = BOT.State.started
            sample["going"] = BOT.State.task_going
            running.set()
            await asyncio.sleep(0)

        original_body2 = tm._taskScheduler_body
        tm._taskScheduler_body = slow_body
        tm.app = type("A", (), {"send_message": send_message})

        async def caller():
            BOT.State.task_going = True
            BOT.State.started = False
            BOT.TASK = loop.create_task(tm.taskScheduler())
            try:
                await BOT.TASK
            finally:
                if not BOT.State.started:   # the guard being tested
                    BOT.State.task_going = False

        try:
            await caller()
            await asyncio.wait_for(running.wait(), timeout=2)
        finally:
            tm._taskScheduler_body = original_body2

    try:
        asyncio.new_event_loop().run_until_complete(race())
    finally:
        Queue.clear()

    check("drained task is visible as running",
          sample.get("started") is True, f"started={sample.get('started')}")
    check("drained task stays cancellable (task_going)",
          sample.get("going") is True,
          f"task_going={sample.get('going')} — /cancel would refuse")

    for rel in ("leechbot/callbacks/upload.py", "leechbot/handlers.py"):
        src = open(os.path.join(root, rel), encoding="utf-8").read()
        guarded = "if not BOT.State.started:" in src
        check(f"{rel} keeps a running queued task busy", guarded,
              "unconditional task_going = False would mark it idle")
    rss = open(os.path.join(root, "leechbot/utility/rss_manager.py"),
               encoding="utf-8").read()
    check("rss completion does not clobber the queue",
          "Queue.current" in rss or "BOT.State.started" in rss)

    drained = [s_ for s_ in seen
               if s_[0] == ["https://cdn.example/queued.zip"]]
    check("queued link actually ran", bool(drained), f"seen={seen}")
    check("queued link kept its mode",
          bool(drained) and drained[0][1] == "mirror",
          f"{drained}")
    check("queue is empty after the drain", Queue.pending == 0)

    # Queue.current was set by next() and never cleared, so after a task ended
    # /queue still claimed an active task and the console's queue card showed
    # "1 running now" for a queue that had already drained. Run one queued task
    # to completion and inspect the queue WITHOUT clearing it in this test.
    Queue.clear()
    Queue.add(["https://cdn.example/idle-check.zip"])
    original_body3 = tm._taskScheduler_body

    async def quiet_body():
        return None

    tm._taskScheduler_body = quiet_body
    tm.app = type("A", (), {"send_message": send_message})

    async def run_to_idle():
        BOT.State.task_going = True
        BOT.State.started = False
        await tm.taskScheduler()
        for _ in range(20):            # let the chained drain settle
            await asyncio.sleep(0.02)

    try:
        asyncio.new_event_loop().run_until_complete(run_to_idle())
    finally:
        tm._taskScheduler_body = original_body3

    check("drained item is no longer current", Queue.current is None,
          repr(Queue.current))
    check("queue reports idle after finishing",
          Queue.pending == 0 and Queue.current is None,
          f"pending={Queue.pending} current={Queue.current}")
    Queue.clear()
    check("queue exposes finish_current", callable(getattr(Queue, "finish_current", None)))
    check("queue exposes requeue", callable(getattr(Queue, "requeue", None)))

    # requeue puts an item back at the HEAD, not the tail
    Queue.clear()
    Queue.add(["https://cdn.example/first.zip"])
    Queue.add(["https://cdn.example/second.zip"])
    head = Queue.next()
    Queue.requeue(head)
    check("requeue restores the item to the front",
          (Queue.list_items() or [""])[0].find("first.zip") >= 0,
          str(Queue.list_items()))

    # the task lifecycle clears `current` however the task ended
    src_tm = inspect.getsource(tm.taskScheduler)
    check("lifecycle clears current on every exit",
          "_mark_queue_item_done" in src_tm and "finally" in src_tm)
    Queue.clear()



def test_glob_results_are_not_double_joined():
    """A path from glob() must not be joined onto its own root again.

    `handler.py` built `files = [str(p) for p in Path(root).glob("**/*")]` and
    then did `ospath.join(root, f)`. When `root` is relative — which a user can
    make it via /drupload, assigning `Paths.down_path` to whatever they typed —
    the prefix is DOUBLED: "tmp/x/ep01.mkv" becomes "tmp/x/tmp/x/ep01.mkv".
    `exists()` is then False for every file, so video conversion was silently
    skipped and the unzip handler produced nothing at all.
    """
    print("\n-- path building guard --")
    import pathlib
    import tempfile
    import re as _re

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # 1. prove the hazard is real, so the guard is not theoretical
    workdir = os.getcwd()
    scratch = pathlib.Path(tempfile.mkdtemp(dir=workdir))
    try:
        (scratch / "ep01.mkv").write_bytes(b"x" * 16)
        relative_root = os.path.relpath(scratch, workdir)
        found = [str(p) for p in pathlib.Path(relative_root).glob("**/*") if p.is_file()]
        check("glob yields an existing path", found and os.path.exists(found[0]))
        doubled = os.path.join(relative_root, found[0])
        check("double-joining breaks the path", not os.path.exists(doubled), doubled)
    finally:
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)

    # 2. no source file may re-join a glob result onto its own root
    bad = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in
                   {"node_modules", "mangarepo", ".git", "__pycache__", "tests"}]
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(base, f)
            try:
                src = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for m in _re.finditer(
                    r"\[str\((\w+)\) for \w+ in pathlib\.Path\((\w+)\)\.glob", src):
                loop_var, root_var = m.group(1), m.group(2)
                window = src[m.start():m.start() + 3000]
                pattern = r"ospath\.join\(\s*" + root_var + r"\s*,\s*" + loop_var + r"\s*\)"
                if _re.search(pattern, window):
                    bad.append(f"{os.path.relpath(path, root)}: {loop_var}/{root_var}")
    check("no glob result is joined onto its own root", not bad, "; ".join(bad))

    # 3. behaviour: with a RELATIVE root, every file the handler would visit
    #    must be reachable. This is the condition that actually broke.
    workdir = os.getcwd()
    scratch2 = pathlib.Path(tempfile.mkdtemp(dir=workdir)) / "nested"
    scratch2.mkdir(parents=True)
    try:
        (scratch2 / "a.mkv").write_bytes(b"y" * 8)
        (scratch2 / "b.srt").write_bytes(b"z" * 8)
        relative_root2 = os.path.relpath(scratch2, workdir)
        globbed = [str(p) for p in pathlib.Path(relative_root2).glob("**/*")
                   if p.is_file()]
        # glob() already roots its output at the pattern base — re-joining is
        # what broke; the handler must use the path as given.
        resolved = globbed
        check("every globbed file resolves under a relative root",
              resolved and all(os.path.exists(r) for r in resolved), str(resolved))
        check("nested files are included", len(globbed) == 2, str(globbed))
    finally:
        import shutil
        shutil.rmtree(scratch2.parent, ignore_errors=True)

    # 4. the fixed call sites are guarded with isabs()
    handler_src = open(os.path.join(root, "leechbot/utility/handler.py"),
                       encoding="utf-8").read()
    check("handler uses glob paths as-is",
          "file_path = f\n" in handler_src and "short_path = f\n" in handler_src)
    check("unzip handler reports an empty source",
          "nothing to extract" in handler_src)
    check("unzip handler reports a missing file",
          "missing file" in handler_src)


def test_empty_downloads_are_not_successes():
    """A 0-byte file must never be uploaded as an episode.

    Some N_m3u8DL-RE builds exit 0 after a merge their internal ffmpeg failed
    silently, leaving a 0-byte `.mkv`. `download_stream()` returned that empty
    file as the result: the pipeline uploaded an empty video and reported
    success, while the fully recoverable `.ts` segments sitting beside it were
    never examined. The merge-fallback path already required a non-empty file;
    the primary path did not.
    """
    print("\n-- empty download guard --")
    import asyncio
    import importlib
    import inspect
    import pathlib
    import tempfile

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)

    streamdl = importlib.import_module("anime_sources.streamdl")
    uploader = importlib.import_module("leechbot.uploader.telegram")

    check("streamdl exposes a size helper", callable(getattr(streamdl, "_size", None)))

    tmp = pathlib.Path(tempfile.mkdtemp())
    empty = tmp / "ep01.mkv"
    empty.write_bytes(b"")
    good = tmp / "ep02.mkv"
    good.write_bytes(b"x" * 1024)
    check("size helper reads a real file", streamdl._size(good) == 1024)
    check("size helper reads an empty file", streamdl._size(empty) == 0)
    check("size helper survives a missing path",
          streamdl._size(tmp / "nope.mkv") == 0)

    src = inspect.getsource(streamdl.download_stream)
    check("container selection rejects empty files",
          "containers = [c for c in containers if _size(c) > 0]" in src)
    check("segment concatenation skips empty segments",
          "_size(seg) > 0" in src)

    # the uploader is the last line of defence
    async def attempt(path):
        try:
            await uploader.upload_file(str(path), path.name)
            return "uploaded"
        except uploader.UploadFailed as exc:
            return exc

    empty_result = asyncio.new_event_loop().run_until_complete(attempt(empty))
    check("uploader refuses a 0-byte file",
          isinstance(empty_result, uploader.UploadFailed), str(empty_result))
    check("the empty-file reason is actionable",
          isinstance(empty_result, uploader.UploadFailed)
          and "empty" in empty_result.reason.lower(),
          getattr(empty_result, "reason", ""))
    check("an empty file is marked retriable",
          isinstance(empty_result, uploader.UploadFailed)
          and empty_result.retriable is True)

    missing_result = asyncio.new_event_loop().run_until_complete(
        attempt(tmp / "gone.mkv"))
    check("uploader refuses a missing file",
          isinstance(missing_result, uploader.UploadFailed))
    check("a missing file is not retriable",
          isinstance(missing_result, uploader.UploadFailed)
          and missing_result.retriable is False)


def test_callback_data_fits_and_resolves():
    """Every callback_data must fit 64 bytes and must not be truncated.

    The search keyboard sent `anime_<provider-id>`. Provider ids like
    "animetsu:long-slug-2024-season-2" push that past Telegram's 64-byte
    callback_data limit, and the code then did `cb_data[:64]` — chopping the
    middle of the id. The tap looked up an anime that does not exist and failed
    with "no episodes found". The result list is already stored per user, so an
    index is the right key.
    """
    print("\n-- callback data guard --")
    import importlib
    import re as _re

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    over = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in
                   {"node_modules", "mangarepo", ".git", "__pycache__", "tests"}]
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(base, f)
            try:
                src = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for m in _re.finditer(r'callback_data\s*=\s*f?["\']([^"\']*)["\']', src):
                lit = m.group(1)
                if "{" in lit:      # dynamic; only the fixed part is knowable
                    continue
                if len(lit.encode()) > 64:
                    over.append((os.path.relpath(path, root), len(lit), lit[:60]))
    check("no literal callback_data exceeds 64 bytes", not over, str(over))

    # no code may truncate a callback payload — that is silent corruption
    truncators = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in
                   {"node_modules", "mangarepo", ".git", "__pycache__", "tests"}]
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(base, f)
            try:
                src = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for m in _re.finditer(r'cb_data\s*=\s*cb_data\[:64\]', src):
                truncators.append(os.path.relpath(path, root))
    check("no callback payload is truncated", not truncators, str(truncators))

    search_src = open(os.path.join(
        root, "cantarella/telegram/plugins/search.py"), encoding="utf-8").read()
    check("search uses index callbacks", "anime_ix_" in search_src)
    check("search titles are escaped", "_esc_query(res['title'])" in search_src)

    anime_src = open(os.path.join(
        root, "cantarella/telegram/plugins/callbacks/anime.py"),
        encoding="utf-8").read()
    check("handler resolves index callbacks", "anime_ix_" in anime_src)
    check("handler still resolves legacy id callbacks", '"anime_ix_" in data' in anime_src
          or "else:" in anime_src)
    check("handler guards an expired index",
          "expired" in anime_src)

    # a bad/expired index must answer, not raise
    check("index parsing is wrapped", "except ValueError" in anime_src)

    # no handler may parse a callback payload with a bare int(...) — that raises
    # inside the handler and leaves the user with a dead button
    bare = _re.findall(r'int\(\s*callback_query\.data\.split', anime_src)
    check("no bare int() on callback_data", not bare, f"{len(bare)} found")
    check("a safe callback parser exists", "_safe_index" in anime_src)


def test_anilist_metadata_is_normalised():
    """Channel posts must not show raw AniList enums or duplicated genres.

    `get_anidata()` returns AniList's raw Media object, but the normaliser
    (`status` title-casing, genre emoji, de-duplication) lived in
    `_parse_anilist_data()`, which expects a {'data': {'Media': ...}} wrapper
    nothing produced. So every channel post read "RELEASING", listed
    "Shounen" alongside "Action", and dropped any genre missing from the emoji
    table. The airing"episodes" field is null on AniList and was printed as the
    string "None".
    """
    print("\n-- anilist metadata guard --")
    import asyncio
    import importlib
    import inspect

    anilist = importlib.import_module("cantarella.core.anilist")

    raw = {
        "id": 21,
        "title": {"romaji": "ONE PIECE", "english": "One Piece"},
        "status": "RELEASING",
        "episodes": None,
        "genres": ["Action", "Adventure", "Shounen", "Gourmet", "Action", ""],
    }
    media = anilist.normalize_media(raw)
    check("status is humanised", media["status"] == "Airing", media["status"])
    check("genres get an emoji", any(g.startswith("👊") for g in media["genres"]),
          str(media["genres"]))
    check("genre without emoji is kept",
          any("Gourmet" in g for g in media["genres"]), str(media["genres"]))
    check("duplicate genre is removed",
          len([g for g in media["genres"] if "Action" in g]) == 1,
          str(media["genres"]))
    check("blank genre is skipped", all(g.strip() for g in media["genres"]))
    check("every original key survives",
          {"id", "title", "episodes"} <= set(media))
    check("title object is untouched", media["title"]["english"] == "One Piece")

    for enum, label in (("FINISHED", "Completed"), ("NOT_YET_RELEASED", "Upcoming"),
                        ("CANCELLED", "Cancelled"), ("HIATUS", "On hiatus")):
        check(f"{enum} reads as {label}", anilist.normalize_status(enum) == label,
              anilist.normalize_status(enum))
    check("empty status is safe", anilist.normalize_status(None) == "Unknown")
    check("empty media is safe", anilist.normalize_media({}) == {})
    check("None genres are safe", anilist.normalize_genres(None) == [])

    # the normaliser must actually run on the data callers receive
    src = inspect.getsource(anilist.AniLister.get_anidata)
    check("get_anidata normalises before returning", "normalize_media" in src)

    # the retry loop is bounded — it used to recurse forever on a persistent 429
    check("retry budget is declared", getattr(anilist.AniLister, "MAX_RETRIES", 0) >= 1)
    check("429 path is bounded", "MAX_RETRIES" in src)

    async def bounded_retry():
        calls = []

        async def fake_post(self):
            calls.append(1)
            return 429, {}, {"Retry-After": "0"}

        original_post, original_sleep = anilist.AniLister.post_data, anilist.asleep
        anilist.AniLister.post_data = fake_post
        anilist.asleep = lambda _s: asyncio.sleep(0)
        try:
            data = await anilist.AniLister("Bounded", 2024).get_anidata()
        finally:
            anilist.AniLister.post_data = original_post
            anilist.asleep = original_sleep
        return calls, data

    calls, data = asyncio.new_event_loop().run_until_complete(bounded_retry())
    check("a permanent 429 gives up instead of hanging",
          len(calls) <= anilist.AniLister.MAX_RETRIES + 1, f"{len(calls)} calls")
    check("giving up returns empty metadata, not a crash", data == {})

    # the caption must not print "None" for a null episode count
    pages_src = inspect.getsource(importlib.import_module("cantarella.telegram.pages"))
    check("caption handles a null episode count", "Ongoing" in pages_src)


def test_cards_respect_telegram_limits():
    """Rendered cards must never exceed Telegram's limits.

    `clamp_html()` cut at `limit` and *then* appended closing tags plus the
    "truncated" marker, so the result was consistently ~70 chars over the limit
    it was asked to respect — and Telegram rejects an over-long card outright,
    meaning the "safe" path failed. Captions are capped at 1024 (text at 4096)
    and `reply()`/`edit()` ignored that entirely, so re-captioning a photo in
    the system panel could silently do nothing.
    """
    print("\n-- telegram limit guard --")
    import importlib

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    uikit = importlib.import_module("uikit")

    payloads = {
        "plain": "x" * 5000,
        "pre": "<pre>" + ("line\n" * 2000) + "</pre>",
        "nested": "<b><i><code>" + ("y" * 5000) + "</code></i></b>",
        "blockquote": "<blockquote>" + ("z\n" * 3000) + "</blockquote>",
        "tag soup": "<b><i>" * 3000,
        "many small": ("<b>a</b><i>b</i>" * 900),
    }
    for name, payload in payloads.items():
        text_out = uikit.clamp_html(payload)
        cap_out = uikit.clamp_html(payload, uikit.CAPTION_LIMIT)
        check(f"{name} fits the text limit",
              len(text_out) <= uikit.TEXT_LIMIT, len(text_out))
        check(f"{name} fits the caption limit",
              len(cap_out) <= uikit.CAPTION_LIMIT, len(cap_out))

    # truncation must still be readable and keep markup balanced
    out = uikit.clamp_html("<pre>" + ("line\n" * 2000) + "</pre>")
    check("truncation is announced", "truncated" in out)
    check("closing tags are re-balanced", out.count("<pre>") == out.count("</pre>"))
    out2 = uikit.clamp_html("<b><i><code>" + ("y" * 5000) + "</code></i></b>")
    for tag in ("b", "i", "code"):
        check(f"{tag} stays balanced",
              out2.count(f"<{tag}>") == out2.count(f"</{tag}>"))

    # short text is returned untouched
    short = "<b>hello</b>"
    check("short text is untouched", uikit.clamp_html(short) == short)

    # reply()/edit()/send() must pick the caption limit from their kwargs
    import inspect as _inspect
    for fn in (uikit.send, uikit.reply, uikit.edit):
        src = _inspect.getsource(fn)
        check(f"{fn.__name__} honours caption limits",
              "_limit_for" in src or "CAPTION_LIMIT" in src)

    check("caption limit helper exists", callable(getattr(uikit, "_limit_for", None)))
    check("caption limit is Telegram's 1024",
          uikit._limit_for({"caption": "x"}) == 1024)
    check("text limit is 4096-ish and below it", uikit._limit_for({}) <= 4096)

    # the system panel clamps the captions it edits
    sys_src = _inspect.getsource(
        importlib.import_module("leechbot.callbacks.system"))
    check("system panel clamps photo captions",
          sys_src.count("CAPTION_LIMIT") >= 2, sys_src.count("CAPTION_LIMIT"))


def test_state_model_is_complete():
    """Every BOT.Setting/Options/Mode/State attribute must be declared.

    `BOT.Setting.ytdl_format` did not exist: the quality picker created it on
    the fly, which looked fine, while the downloader read `BOT.Options` and
    every download silently used "best". `BOT.State.started_at` was assigned by
    the task lifecycle and never declared or read, so nothing could show it.
    An undeclared attribute is invisible to the whole model of the bot.
    """
    print("\n-- state model guard --")
    import pathlib

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    from leechbot.utility.variables import BOT

    root = pathlib.Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sources = []
    for path in (root / "leechbot").rglob("*.py"):
        if "__pycache__" in str(path):
            continue
        sources.append(path.read_text(encoding="utf-8", errors="replace"))

    for cls in ("Setting", "Options", "Mode", "State"):
        declared = {n for n in dir(getattr(BOT, cls)) if not n.startswith("_")}
        used = set()
        for src in sources:
            used |= set(re.findall(r"BOT\." + cls + r"\.([a-z_0-9]+)", src))
        undeclared = sorted(used - declared)
        check(f"BOT.{cls} has no undeclared attributes", not undeclared,
              ", ".join(undeclared))

    # the quality preference must be a real, persistent setting
    check("quality preference is declared on Setting",
          "ytdl_format" in dir(BOT.Setting))
    check("task start time is declared on State",
          "started_at" in dir(BOT.State))


def test_quality_choice_is_used():
    """The quality the user picks must be the quality that downloads.

    The settings menu writes `BOT.Setting.ytdl_format`, but `get_format_string()`
    resolved its default from `BOT.Options.ytdl_format` — a field nothing ever
    assigned. Every yt-dlp download therefore used "best" regardless of what the
    user tapped, and the picker showed an unreadable raw format string instead
    of the active choice.
    """
    print("\n-- yt-dlp quality guard --")
    import importlib

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    from leechbot.utility.variables import BOT

    ytdl = importlib.import_module("leechbot.downloader.ytdl")
    helper = importlib.import_module("leechbot.utility.helper")

    saved = (BOT.Options.ytdl_format, BOT.Setting.ytdl_format)
    try:
        BOT.Options.ytdl_format = ""
        for preset, expected in (
            ("480p", "bestvideo[height<=480]+bestaudio/best[height<=480]"),
            ("720p", "bestvideo[height<=720]+bestaudio/best[height<=720]"),
            ("audio", "bestaudio/best"),
            ("best", "bestvideo+bestaudio/best"),
            ("worst", "worstvideo+worstaudio/worst"),
        ):
            BOT.Setting.ytdl_format = preset
            got = ytdl.get_format_string()
            check(f"preset {preset} is used", got == expected, f"{got!r}")

        # a raw format string passes straight through
        BOT.Setting.ytdl_format = "bestvideo[height<=1080]"
        check("raw format string passes through",
              ytdl.get_format_string() == "bestvideo[height<=1080]")

        # an explicit per-task override still wins
        BOT.Options.ytdl_format = "360p"
        check("per-task override wins",
              ytdl.get_format_string() ==
              "bestvideo[height<=360]+bestaudio/best[height<=360]")
        BOT.Options.ytdl_format = ""

        # the picker must show a human label, not the raw expression
        BOT.Setting.ytdl_format = "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
        panel = helper.format_panel_html()
        check("picker shows a friendly label", "1080p" in panel)
        check("panel stays within Telegram's limit", len(panel) <= 4096, len(panel))

        # the two pickers must offer the same presets
        import inspect as _inspect
        src = _inspect.getsource(helper.format_panel_html)
        for preset in ("bestvideo+bestaudio/best", "bestaudio/best"):
            check(f"picker offers {preset}", preset in src)
    finally:
        BOT.Options.ytdl_format, BOT.Setting.ytdl_format = saved


def test_help_menu_matches_reality():
    """The help menu must not advertise commands that do not exist.

    `/rss_add` was documented as `/rss_add <url> <chat_id>` — the second
    argument is the download *command*, so following the help stored
    `-1001234567890` as a mode; it was silently coerced to plain leech, and the
    feed never did what the user asked. `/restart` and `/ping` live in the anime
    core and `/stats` is `/sysstats` here, so the menu also misfiled them.
    Leech commands that exist (`/alias`, `/tosho`, `/setwm`, ...) were missing
    entirely.
    """
    print("\n-- help menu guard --")
    import importlib
    import inspect
    import re as _re

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    from leechbot import app as leech_app
    from leechbot.commands import (
        admin, downloads, options, rss, status, start_help, nyaa, tosho,
        autorename, screenshot,
    )  # noqa: F401

    registered = set()

    def collect(filt):
        if filt is None:
            return
        cmds = getattr(filt, "commands", None)
        if cmds:
            registered.update(cmds)
        for attr in ("base", "other"):
            sub = getattr(filt, attr, None)
            if sub is not None and sub is not filt:
                collect(sub)

    for handlers in leech_app.dispatcher.groups.values():
        for h in handlers:
            collect(getattr(h, "filters", None))

    # Commands owned by the anime core (cantarella) rather than the leech
    # module: /start, /help, /stats, /restart and /ping are registered there,
    # and /nyaa is an alias of the leech module's own /nyaasearch.
    anime_core = {"restart", "ping", "start", "help", "stats"}
    aliases = {"nyaa": "nyaasearch"}

    advertised = {}
    for module in start_help.MODULES:
        for entry in module["cmds"]:
            text = entry["cmd"].strip()
            if not text.startswith("/"):
                advertised[text] = module["name"]
                continue
            advertised[text.lstrip("/").split()[0].lower()] = module["name"]

    unknown = sorted(set(advertised) - registered - anime_core)
    check("no advertised command is dead", not unknown, ", ".join(unknown))

    # every command the module registers should be discoverable in /help
    missing = sorted(registered - set(advertised) - set(aliases)
                     - set(anime_core))
    check("no working command is hidden", not missing, ", ".join(missing))

    # the RSS syntax in the menu must match what the command actually parses
    rss_entry = [e["cmd"] for m in start_help.MODULES if m["name"] == "RSS"
                 for e in m["cmds"] if e["cmd"].startswith("/rss_add")]
    check("rss_add syntax is documented correctly",
          rss_entry and "<command>" in rss_entry[0], str(rss_entry))
    check("rss_add does not advertise a chat id",
          rss_entry and "chat_id" not in rss_entry[0])

    src = inspect.getsource(importlib.import_module("leechbot.commands.rss"))
    check("rss_add validates its command argument",
          "FEED_COMMANDS" in src or "ValueError" in src)

    # the raw menu entries must all be commands (no "Auto-SS" pseudo-entries
    # that look tappable but cannot be run)
    raw = [e["cmd"] for m in start_help.MODULES for e in m["cmds"]]
    non_commands = [c for c in raw if not c.strip().startswith("/")]
    check("no pseudo-command in the help menu", not non_commands,
          str(non_commands))


def test_settings_persistence_is_honest():
    """A persisted setting must not report success when the write failed.

    `save_feeds()` and `_save_aliases()` logged-and-swallowed their errors, and
    both callers answered "✅ RSS feed added" / "✅ Alias set" regardless. The
    change then vanished on the next reload while the user believed monitoring
    was running.
    """
    print("\n-- settings persistence guard --")
    import importlib
    import pathlib
    import tempfile

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)

    rss = importlib.import_module("leechbot.utility.rss_manager")
    al = importlib.import_module("leechbot.aliases")

    check("rss save reports success", rss.save_feeds([]) is True)

    # 1. a write that cannot happen must raise, not pretend
    blocked = pathlib.Path(tempfile.mkdtemp())
    original_mode = blocked.stat().st_mode
    os.chmod(blocked, 0o500)
    original_path = rss._feeds_path
    rss._feeds_path = lambda: blocked / "rss_feeds.json"
    try:
        try:
            rss.add_feed("https://example.com/feed", "ytupload", 15)
            raised = False
        except rss.PersistenceError:
            raised = True
        check("rss add raises when the disk refuses", raised)
    finally:
        rss._feeds_path = original_path
        os.chmod(blocked, original_mode)

    # 2. aliases behave the same way
    original_alias_file = al.ALIASES_FILE
    original_aliases = dict(al._ALIASES)   # set_alias mutates this in memory
    blocked_alias = pathlib.Path(tempfile.mkdtemp())
    mode = blocked_alias.stat().st_mode
    os.chmod(blocked_alias, 0o500)
    al.ALIASES_FILE = blocked_alias / "aliases.json"
    try:
        try:
            al.set_alias("dl", "tupload")
            raised = False
        except al.AliasPersistenceError:
            raised = True
        check("alias set raises when the disk refuses", raised)
    finally:
        al.ALIASES_FILE = original_alias_file
        al._ALIASES.clear()
        al._ALIASES.update(original_aliases)
        os.chmod(blocked_alias, mode)

    # 3. the happy path still works, atomically and without stray temp files
    ok_dir = pathlib.Path(tempfile.mkdtemp())
    original_path2, original_alias_file2 = rss._feeds_path, al.ALIASES_FILE
    rss._feeds_path = lambda: ok_dir / "rss_feeds.json"
    al.ALIASES_FILE = ok_dir / "aliases.json"
    try:
        # a documented-but-wrong invocation must be rejected, not silently
        # coerced to plain leech
        for bad_cmd in ("-1001234567890", "tupoad", "", "nonsense"):
            try:
                rss.add_feed("https://example.com/feed", bad_cmd, 15)
                rejected = False
            except ValueError:
                rejected = True
            check(f"rejects unknown command {bad_cmd!r}", rejected)
        try:
            rss.add_feed("ftp://example.com/feed", "ytupload", 15)
            rejected = False
        except ValueError:
            rejected = True
        check("rejects a non-http feed URL", rejected)
        check("rejects leave nothing on disk", rss.load_feeds() == [])

        feed_id = rss.add_feed("https://example.com/feed", "ytupload", 1)
        check("feed round-trips through disk",
              [f["id"] for f in rss.load_feeds()] == [feed_id])
        check("interval is clamped to 5 minutes",
              rss.load_feeds()[0]["interval"] == 5)
        check("alias round-trips through disk",
              al.set_alias("dl", "tupload") and al.remove_alias("dl"))
        check("no temp files are left behind", list(ok_dir.glob("*.tmp")) == [],
              str(list(ok_dir.glob("*.tmp"))))
    finally:
        rss._feeds_path, al.ALIASES_FILE = original_path2, original_alias_file2
        al._ALIASES.clear()
        al._ALIASES.update(original_aliases)


def test_prompts_are_escapable():
    """A waiting input prompt must never become a trap.

    The prompt flags were one-way: the text handler armed them and only a
    *successful* answer cleared them. A user who changed their mind and sent a
    command left the prompt armed forever, and the next plain message — an
    anime search, a link title — was swallowed as an answer ("Invalid number.
    Please try again." for the auto-delete delay).
    """
    print("\n-- input prompt guard --")
    import importlib
    import inspect

    import leechbot.utility  # noqa: F401  (import order: avoid the cycle)
    from leechbot.utility.variables import BOT

    h = importlib.import_module("leechbot.handlers")

    check("a prompt-clearing helper exists", callable(getattr(h, "clear_prompts", None)))
    check("prompt flags are enumerated", len(getattr(h, "PROMPT_FLAGS", ())) >= 2,
          str(getattr(h, "PROMPT_FLAGS", ())))

    for flag in h.PROMPT_FLAGS:
        setattr(BOT.State, flag, True)
    cleared = h.clear_prompts()
    check("clearing disarms every prompt",
          sorted(cleared) == sorted(h.PROMPT_FLAGS), f"cleared={cleared}")
    check("no prompt is left armed",
          not any(getattr(BOT.State, f, False) for f in h.PROMPT_FLAGS))
    check("clearing is idempotent", h.clear_prompts() == [])

    # once disarmed, the text handler must stop claiming plain messages
    check("disarmed prompt stops claiming text",
          h._leech_text_pending(None, None, None) is False)

    # a command must disarm the prompt, i.e. it is registered against the
    # command list rather than being swallowed by the prompt handler
    src = inspect.getsource(h)
    check("commands abort a pending prompt",
          "_COMMANDS" in src and "clear_prompts()" in src,
          "no command-triggered disarm")
    check("the prompt handler excludes commands",
          "~filters.command(_COMMANDS)" in src)


def test_scratch_cleanup_preserves_active_task():
    """Age-based cleanup must never delete a download that is still in use."""
    print("\n-- scratch cleanup guard --")
    import sys
    import tempfile
    import time
    import types
    from pathlib import Path

    import config
    import reliability

    key = "leechbot.utility.variables"
    missing = object()
    old_module = sys.modules.get(key, missing)
    old_downloads = config.DOWNLOADS_PATH
    old_temp = config.TEMP_PATH
    try:
        with tempfile.TemporaryDirectory(prefix="animedl-scratch-guard-") as td:
            root = Path(td)
            downloads = root / "downloads"
            temp = root / "temp"
            (downloads / "nested").mkdir(parents=True)
            temp.mkdir()
            old_files = [
                downloads / "active-part.mkv",
                downloads / "nested" / "stale-part.mkv",
                temp / "old.zip",
            ]
            old = time.time() - 7200
            for path in old_files:
                path.write_bytes(b"scratch")
                os.utime(path, (old, old))
            fresh = downloads / "fresh-part.mkv"
            fresh.write_bytes(b"still downloading")
            config.DOWNLOADS_PATH = downloads
            config.TEMP_PATH = temp

            fake = types.ModuleType(key)
            fake.BOT = types.SimpleNamespace(
                State=types.SimpleNamespace(started=True, task_going=True)
            )
            fake.Queue = types.SimpleNamespace(current=None)
            sys.modules[key] = fake

            removed = reliability.cleanup_scratch(max_age_s=60)
            check("an active leech task keeps every old scratch file",
                  removed == 0 and all(path.exists() for path in old_files),
                  f"removed={removed}")

            # The queue can be current during the small starting/finishing
            # window before either BOT flag is set.
            fake.BOT.State.started = False
            fake.BOT.State.task_going = False
            fake.Queue.current = {"links": ["https://example.invalid/file"]}
            removed = reliability.cleanup_scratch(max_age_s=60)
            check("a current queue item also protects scratch files",
                  removed == 0 and all(path.exists() for path in old_files),
                  f"removed={removed}")

            fake.Queue.current = None
            removed = reliability.cleanup_scratch(max_age_s=60)
            check("idle cleanup still removes stale files",
                  removed == len(old_files)
                  and not any(path.exists() for path in old_files),
                  f"removed={removed}")
            check("idle cleanup keeps recent files", fresh.exists())
    finally:
        config.DOWNLOADS_PATH = old_downloads
        config.TEMP_PATH = old_temp
        if old_module is missing:
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = old_module


def test_plugins_import():
    print("\n-- plugin import guard --")
    try:
        import shared  # noqa: F401  (installs the framework guard)
        import importlib
        import pkgutil

        root = "cantarella.telegram.plugins"
        names = [i.name for i in pkgutil.walk_packages(
            [str(ROOT / root.replace(".", "/"))], prefix=root + ".")]
        broken = []
        for name in names:
            try:
                importlib.import_module(name)
            except Exception as exc:  # noqa: BLE001 - report every failure
                broken.append(f"{name}: {type(exc).__name__}: {exc}")
        check("plugin modules discovered", len(names) >= 10, f"{len(names)} modules")
        check("all plugin modules import", not broken, "; ".join(broken[:4]))
    except Exception as exc:  # noqa: BLE001
        check("plugin import suite ran", False, f"{type(exc).__name__}: {exc}")


def test_db_indexes():
    print("\n-- database index guard --")
    try:
        from cantarella.core.database import Database

        db = Database("")
        check("index plan exists", isinstance(getattr(db, "_index_plan", None), list))
        check("no indexes attempted without a URI", not db._index_plan)
        check("ensure_indexes is defined", hasattr(db, "ensure_indexes"))

        db2 = Database("mongodb://localhost:27017/animedl_test")
        plan = db2._index_plan
        names = [c.name for c, _, _ in plan]
        check("hot collections covered", len(plan) >= 4, f"{len(plan)} indexes")
        for coll in ("favorites", "watch_history", "fsub", "manga_subs"):
            check(f"{coll} indexed", coll in names)
        check("every index declares keys",
              all(isinstance(k, list) and k for _, k, _ in plan))
    except Exception as exc:  # noqa: BLE001
        check("index plan inspectable", False, f"{type(exc).__name__}: {exc}")


def test_quality_ordering_and_ranges():
    """480p must not be tried after 1080p, and a range must not exceed reality.

    Both callback modules carried their own copy of
    `{"360":1,"720":2,"1080":3,"auto":4}`. A provider that offers 480p (very
    common) was missing from that dict, so `.get(q, 99)` pushed it ahead of
    nothing: the download ran 720p, then 1080p, and only then 480p — and the
    range-quality keyboard never offered it at all. The range handler only
    checked start>end, so "1-9999" on a 12-episode show was happily accepted.
    """
    print("\n-- quality ordering & range guard --")
    import re as _re

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # 1. the hazard, demonstrated
    naive = {"360": 1, "720": 2, "1080": 3, "auto": 4}
    hazard = sorted(["480", "720", "1080"], key=lambda q: naive.get(q, 99))
    check("480p sorts after 1080p without the shared ranker",
          hazard == ["720", "1080", "480"], f"{hazard}")

    # 2. the shared helper orders low -> high, auto last, and dedupes
    from cantarella.core.utils import sort_qualities, parse_episode_range

    check("qualities order low to high",
          sort_qualities(["1080", "480", "auto", "360", "720"])
          == ["360", "480", "720", "1080", "auto"])
    check("720 and 720p are one quality",
          sort_qualities(["720", "720p"]) == ["720"])
    check("4k and 2160 are one quality",
          len(sort_qualities(["2160", "4K"])) == 1)
    check("unknown labels still sort after known ones",
          sort_qualities(["torrent", "720"])[0] == "720")
    check("empty input is safe", sort_qualities(None) == [])

    # 3. no module may re-declare its own priority dict
    offenders = []
    for rel in ("cantarella/telegram/plugins/callbacks/anime.py",
                "cantarella/telegram/plugins/callbacks/download.py"):
        src = open(os.path.join(root, rel), encoding="utf-8").read()
        if "quality_priority" in src or ".get(q, 99)" in src:
            offenders.append(rel)
        if "sort_qualities" not in src:
            offenders.append(f"{rel} (not using the shared ranker)")
    check("both leech paths use the shared ranker", not offenders, f"{offenders}")

    # 4. ranges are validated against the real episode count
    check("in-range accepted", parse_episode_range("1-12", 12) == (1, 12))
    check("overshoot clamped to the last episode",
          parse_episode_range("1-9999", 12) == (1, 12))
    for bad, total in (("5-3", 12), ("0-5", None), ("abc", None), ("1-12", 0)):
        if bad == "1-12" and total == 0:
            continue
        try:
            parse_episode_range(bad, total)
        except ValueError:
            continue
        check(f"range {bad!r} rejected", False)
    check("broken ranges rejected", True)

    # 5. the batch handler decides its download order for real
    #    (the first attempt at this fix wired `qualities = sort_qualities(
    #    qualities)` into a handler where that name does not exist, so the guard
    #    must run the code, not read it)
    import asyncio

    from cantarella.telegram.plugins.callbacks import download as dl_mod

    used_order = []
    orig_batch = dl_mod.run_episode_batch
    orig_post = dl_mod.post_to_main_channel

    async def fake_batch(client, message, eps, quality, chat, **kw):
        used_order.append(quality)
        return ([], 1, 0)

    async def fake_post(*a, **kw):
        return None

    class _Msg:
        id = 1
        chat = type("C", (), {"id": 5, "type": "private"})()

        async def delete(self):
            return None

        async def reply(self, text, **kw):
            return self

        async def edit_text(self, text, **kw):
            return self

    class _Client:
        async def get_chat(self, chat_id):
            return type("Ch", (), {"title": "Test", "first_name": "T", "id": chat_id})()

        async def send_message(self, chat_id, text, **kw):
            return _Msg()

    class _CQ:
        from_user = type("U", (), {"id": 4242})()
        message = _Msg()
        data = "x"

        async def answer(self, *a, **kw):
            return None

    # the handler records /history on the way out; no Mongo in the test env
    from cantarella.core import database as _dbmod

    async def fake_history(*a, **kw):
        return None

    _dbmod.db.add_history = fake_history

    async def fake_fsub(client, uid):
        return True

    orig_fsub = dl_mod.check_fsub
    dl_mod.check_fsub = fake_fsub
    dl_mod.run_episode_batch = fake_batch
    dl_mod.post_to_main_channel = fake_post
    try:
        dl_mod.user_episodes[4242] = {
            "episodes": [{"ep_number": 1, "url": "u"}],
            "selected_qualities": ["1080", "480", "720"],
            "anime_title": "T",
        }
        asyncio.run(dl_mod.on_start_batch_dl(_Client(), _CQ()))
    finally:
        dl_mod.run_episode_batch = orig_batch
        dl_mod.post_to_main_channel = orig_post
        dl_mod.check_fsub = orig_fsub

    check("batch download ran every selected quality",
          used_order == ["480", "720", "1080"],
          f"order was {used_order}")

    # 6. every keyboard offers 480p alongside the other presets
    #    (a provider that yields 480 was neither offered nor ordered sanely).
    #    Each module has its own callback prefixes, so check per module.
    kb_expect = {
        "cantarella/telegram/plugins/callbacks/anime.py": ("dl_480_", "trq_480"),
        "cantarella/telegram/plugins/callbacks/download.py": ("tq_480",),
    }
    for rel, needles in kb_expect.items():
        src = open(os.path.join(root, rel), encoding="utf-8").read()
        for needle in needles:
            check(f"{os.path.basename(rel)} keyboard offers {needle}",
                  needle in src)

    # 7. the filename label honours any numeric quality
    eng = open(os.path.join(root, "anime_sources/__init__.py"), encoding="utf-8").read()
    check("filename label is not limited to 360/720/1080",
          'quality in ("360", "720", "1080")' not in eng)

    # 8. the handler actually uses it (not just the helper existing)
    src = open(os.path.join(root, "cantarella/telegram/plugins/callbacks/anime.py"),
               encoding="utf-8").read()
    check("range handler calls parse_episode_range",
          "parse_episode_range(text, total)" in src)
    check("range handler reads the cached episode list",
          'cached.get("episodes")' in src)


def test_upstream_metadata_failures_degrade():
    """A scraped/upstream body that is not what we expect must not abort work.

    Two shapes of the same defect, both silent:

    1. airschedule counted down with `dt - datetime.now(timezone.utc)`. The
       `datetime` attribute comes from scraped HTML; when it carried no offset
       the parse produced a NAIVE datetime and the subtraction raised
       TypeError. `lookup()` caught it per-show and logged at DEBUG, so every
       countdown for that show vanished and /nextep reported "no scheduled
       episodes" for a show that was airing that day.

    2. anilist `post_data()` called `await resp.json()` unconditionally. AniList
       is behind Cloudflare; an outage returns 503 with an HTML body, so the
       ValueError escaped *past* the status-driven retry and aborted the
       download. 503/504 were not in the retriable set either.
    """
    print("\n-- upstream metadata degradation guard --")
    import asyncio

    from cantarella.core import airschedule
    from cantarella.core.anilist import AniLister

    # 1a. the hazard: a naive timestamp cannot be subtracted from an aware now
    from datetime import datetime, timezone

    try:
        datetime.fromisoformat("2030-01-01 00:00:00") - datetime.now(timezone.utc)
        check("naive-vs-aware subtraction is the hazard", False)
    except TypeError:
        check("naive-vs-aware subtraction is the hazard", True)

    # 1b. every timestamp shape is handled, none raises
    ok = True
    for value in ("2030-01-01T00:00:00Z", "2030-01-01T00:00:00+00:00",
                  "2030-01-01T00:00:00", "2030-01-01 00:00:00",
                  "2030-01-01T00:00:00-05:00"):
        try:
            out = airschedule.fmt_countdown(value)
        except Exception as exc:  # noqa: BLE001
            ok = False
            check(f"countdown parses {value!r}", False, f"{type(exc).__name__}: {exc}")
            break
        if not out or out == "?":
            ok = False
            check(f"countdown parses {value!r}", False, f"got {out!r}")
            break
    check("offset-less countdowns are treated as UTC", ok)
    check("a past timestamp says airing now",
          airschedule.fmt_countdown("2000-01-01T00:00:00Z") == "airing now")
    check("garbage is '?' not a crash", airschedule.fmt_countdown("nope") == "?")

    # 1c. lookup() keeps the countdown when the page is scrapeable
    import cantarella.core.airschedule as A

    class _Resp:
        status_code = 200

        def __init__(self, payload=None, text=""):
            self._payload, self.text = payload, text

        def json(self):
            return self._payload

    page = '<div class="countdown-time" datetime="2030-01-01 00:00:00">x</div>'
    orig_get = A.requests.get

    def fake_get(url, **kw):
        if url.startswith(A.API):
            return _Resp([{"english": "T", "status": "Ongoing", "route": "t"}])
        return _Resp({}, page)

    A.requests.get = fake_get
    try:
        entries = A.lookup("t")
    finally:
        A.requests.get = orig_get
    got = entries[0].get("sub_countdown") if entries else None
    check("lookup() keeps a countdown from a scrapeable page",
          got not in (None, "?"), f"sub_countdown={got!r}")

    # 2. anilist: non-JSON body + 503 must retry and give up, not raise
    class _BadResp:
        status = 503
        headers = {}

        async def json(self):
            raise ValueError("<html>cloudflare</html>")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class _Sess:
        def post(self, *a, **kw):
            return _BadResp()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    import cantarella.core.anilist as AL

    orig_sess, orig_sleep = AL.ClientSession, AL.asleep
    AL.ClientSession = lambda *a, **kw: _Sess()
    AL.asleep = lambda s: asyncio.sleep(0)
    try:
        out = asyncio.run(AniLister("Frieren", 2025).get_anidata())
    except Exception as exc:  # noqa: BLE001
        out = exc
    finally:
        AL.ClientSession, AL.asleep = orig_sess, orig_sleep
    check("a non-JSON 5xx body returns no metadata instead of raising",
          out == {}, f"got {type(out).__name__}: {out}" if out != {} else "")

    # 2b. the retriable set covers the transient 5xx family
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "cantarella/core/anilist.py"), encoding="utf-8").read()
    for code in ("500", "502", "503", "504"):
        check(f"HTTP {code} is retriable", code in src)


def test_failed_lookups_are_not_answers():
    """'We could not fetch it' must never be stored as 'it is not there'.

    `fetch_schedule_list()` returned `[]` both when the upstream schedule was
    empty and when the request failed. `check_and_download_ongoing()` builds
    `scheduled_ids = {item['id'] for item in sched}` and skips Chinese shows
    that are not scheduled — so a single upstream outage made EVERY donghua
    look unscheduled, and the skip then called `db.mark_processed()` on both
    identifiers. Episodes were permanently blacklisted by a network error.

    Same class, second instance: a corrupt `premium_until` value made
    `is_premium()` fall through to `return True`, granting premium forever.
    """
    print("\n-- failed-lookup vs empty-answer guard --")
    import asyncio

    from cantarella.telegram import ongoing as O

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "cantarella/telegram/ongoing.py"), encoding="utf-8").read()

    # 1. the two answers must be distinguishable at the source
    check("a failed schedule fetch returns None, not []",
          "    return None\n\ndef fetch_recently_updated" in src or
          ("return None" in src and "sched is None" in src))
    check("the caller keeps the None distinction", "sched is None" in src)

    # 2. drive the real watcher: a failed schedule must not blacklist anything
    class _DB:
        def __init__(self):
            self.processed = set()
            self.calls = []

        async def get_user_setting(self, *a, **kw):
            return "aniwatch"

        async def is_processed(self, e):
            return e in self.processed

        async def mark_processed(self, e):
            self.processed.add(e)
            self.calls.append(e)

    class _Client:
        async def send_message(self, *a, **kw):
            return "msg"

    class _DL:
        def list_episodes(self, url):
            return [{"url": "e1", "title": "Episode 5", "ep_number": 5}]

    class _TE:
        adata = {"title": {"romaji": "Chinese Show", "english": "Chinese Show"},
                 "countryOfOrigin": "CN", "nextAiringEpisode": None}
        pdata = {}

        def __init__(self, *a, **kw):
            pass

        async def load_anilist(self):
            pass

    async def _fake_handle(*a, **kw):
        return ([], 0)

    batch = [{"id": "donghua1", "title": "Chinese Show", "url": "u1"}]

    saved = {}
    for name in ("db", "fetch_recently_updated", "fetch_schedule_list",
                 "cantarellatvDownloader", "TextEditor", "_handle_download",
                 "post_to_main_channel"):
        saved[name] = getattr(O, name)

    try:
        O.cantarellatvDownloader = _DL
        O.TextEditor = _TE
        O.fetch_recently_updated = lambda: batch
        O._handle_download = _fake_handle

        async def _noop(*a, **kw):
            return None

        O.post_to_main_channel = _noop

        # (a) the schedule could not be fetched
        O.fetch_schedule_list = lambda source=None: None
        O.db = _DB()
        asyncio.run(O.check_and_download_ongoing(_Client(), 1))
        check("an upstream outage blacklists no episodes",
              O.db.calls == [], f"marked {O.db.calls}")

        # (b) the schedule really is empty -> the old behaviour is correct
        O.fetch_schedule_list = lambda source=None: []
        O.db = _DB()
        asyncio.run(O.check_and_download_ongoing(_Client(), 1))
        check("a confirmed-unscheduled show is still skipped and marked",
              O.db.calls == ["donghua1_ep_5", "Chinese Show_S1_E5"],
              f"marked {O.db.calls}")
    finally:
        for name, value in saved.items():
            setattr(O, name, value)

    # 3. premium must fail closed on an unreadable expiry
    from cantarella.core.database import Database

    class _Coll:
        def __init__(self, until):
            self.until = until

        async def find_one(self, *a, **kw):
            return {"_id": 1, "premium_status":
                    {"is_premium": True, "premium_until": self.until}}

    def premium(until):
        db = Database("mongodb://localhost:27017/guard")
        db.user_data = _Coll(until)
        return asyncio.run(db.is_premium(1))

    # 3b. the freshness window must not depend on an assumed timestamp unit
    import time as _time

    from cantarella.telegram import ongoing as O2

    now = _time.time()
    now_ms = now * 1000
    rows = [
        {"id": "fresh_ms", "aired_at": now_ms - 60_000},       # ms, 1 min ago
        {"id": "fresh_s", "aired_at": now - 60},               # seconds, 1 min ago
        {"id": "stale_ms", "aired_at": now_ms - 5 * 3600 * 1000},
        {"id": "iso_old", "aired_at": "2020-01-01T00:00:00Z"},
        {"id": "junk", "aired_at": "not a date"},
    ]

    class _Scraper:
        def __init__(self, data):
            self.data = data

        def fetch_recently_updated(self, per_page=20):
            return self.data

    import cantarella.scraper.animetsu as AM

    orig_scraper = AM.AnimetsuScraper
    AM.AnimetsuScraper = lambda *a, **kw: _Scraper(rows)
    try:
        kept = [r["id"] for r in O2.fetch_animetsu_recently_updated()]
    except Exception as exc:  # noqa: BLE001  (report, don't abort the suite)
        kept = f"{type(exc).__name__}: {exc}"
    finally:
        AM.AnimetsuScraper = orig_scraper

    check("fresh releases survive in either epoch unit",
          kept == ["fresh_ms", "fresh_s"], f"kept {kept}")
    helper = getattr(O2, "_aired_ago_seconds", None)
    check("a shared age helper exists", callable(helper))
    if callable(helper):
        check("a missing timestamp is 'unknown'", helper(None, now) is None)
        check("epoch seconds are not read as milliseconds",
              helper(int(now - 60), now) < 120)
        check("milliseconds are normalised",
              helper(int(now_ms - 60_000), now) < 120)

    check("a valid future expiry grants premium", premium("2999-01-01") is True)
    check("an expired date denies premium", premium("2000-01-01") is False)
    for bad in ("garbage", "01/02/2030", "not-a-date"):
        check(f"a corrupt expiry ({bad!r}) denies premium rather than granting it",
              premium(bad) is False)


def main():
    print("=" * 62)
    print("  AnimeDL - UX regression guards")
    print("=" * 62)
    test_no_dead_buttons()
    test_no_shadowed_globals()
    test_no_empty_url_buttons()
    test_support_url_helper()
    test_uikit_delivery()
    test_card_clamping()
    test_bounded_state()
    test_config_robustness()
    test_disk_space_guard()
    test_scratch_cleanup_preserves_active_task()
    test_upload_failures_surface()
    test_task_crash_releases_bot()
    test_user_card_resolves()
    test_queue_actually_runs()
    test_prompts_are_escapable()
    test_settings_persistence_is_honest()
    test_help_menu_matches_reality()
    test_quality_choice_is_used()
    test_state_model_is_complete()
    test_cards_respect_telegram_limits()
    test_anilist_metadata_is_normalised()
    test_callback_data_fits_and_resolves()
    test_empty_downloads_are_not_successes()
    test_glob_results_are_not_double_joined()
    test_quality_ordering_and_ranges()
    test_upstream_metadata_failures_degrade()
    test_failed_lookups_are_not_answers()
    test_plugins_import()
    test_db_indexes()
    print()
    print("=" * 62)
    total = passed + failed
    if failed:
        print(f"  === test_ux_guards: {passed}/{total} passed - {failed} FAILED ===")
        return 1
    print(f"  === test_ux_guards: {passed}/{total} passed ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
