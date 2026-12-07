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


def main():
    print("=" * 62)
    print("  AnimeDL - UX regression guards")
    print("=" * 62)
    test_no_dead_buttons()
    test_no_shadowed_globals()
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
