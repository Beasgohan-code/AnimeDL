"""The /anime usage, /history empty and /history list replies use the card style.

Source checks only (no Telegram): each reply must go through uikit.panel,
keep its callback data, and keep the usage/empty text a user needs.
"""

import ast
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent
       / "animedl" / "telegram" / "plugins" / "commands.py").read_text(encoding="utf-8")


def _function_source(name: str) -> str:
    tree = ast.parse(SRC)
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            return ast.get_source_segment(SRC, node)
    raise AssertionError(f"{name} not found")


def test_anime_usage_is_a_panel():
    body = _function_source("handle_anime_info")
    assert 'uikit.panel(\n            "📺 Anime Info"' in body
    assert "/anime solo leveling" in body
    assert "<blockquote>📺 <b>Usage:" not in body


def test_history_empty_state_is_a_panel_and_keeps_guidance():
    body = _function_source("handle_history")
    assert '"🕘 Watch History"' in body
    assert "No watch history yet" in body
    assert "<blockquote>📭" not in body


def test_history_list_keeps_callbacks_and_gets_a_panel():
    body = _function_source("handle_history")
    assert 'callback_data=f"wnext_{i}"' in body
    assert 'callback_data="wclear"' in body
    assert '"🕘 Continue Watching"' in body
    assert "ᴛᴀᴘ ᴀɴ ᴇɴᴛʀʏ" not in body
