"""Every module-level name a bot module uses must be defined or imported.

A missing import (for example `uikit` in anime.py) only fails when that handler
runs, so this catches it at test time. Static scan of the module's global names;
`from config import *` names come from config itself.
MOCK: no Telegram, no network.
"""

import ast
import builtins
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULES = [
    "animedl/telegram/plugins/callbacks/anime.py",
    "animedl/telegram/plugins/callbacks/download.py",
    "animedl/telegram/plugins/callbacks/media.py",
    "animedl/telegram/plugins/commands.py",
    "animedl/telegram/plugins/search.py",
    "animedl/telegram/plugins/usettings.py",
    "animedl/telegram/download.py",
    "animedl/telegram/rich_cards.py",
    "uikit.py",
]


def _star_names(tree):
    import importlib
    names = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            mod = importlib.import_module(node.module)
            names |= {n for n in vars(mod) if not n.startswith("__")}
    return names


def _bound_at_module_level(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Import):
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {a.asname or a.name for a in node.names if a.name != "*"}
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return names


def undefined_names(path):
    tree = ast.parse(path.read_text(encoding="utf8"), filename=str(path))
    known = _bound_at_module_level(tree) | _star_names(tree) | set(dir(builtins))
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    return sorted(used - known)


@pytest.mark.parametrize("rel", MODULES)
def test_no_undefined_global_names(rel):
    assert undefined_names(ROOT / rel) == []
