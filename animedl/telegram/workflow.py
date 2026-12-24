"""Card builders for the search → download workflow.

Each builder returns Telegram-safe HTML (or a keyboard) and never invents data:
callers pass only values the providers actually supplied.
"""

from __future__ import annotations

import re

import uikit
from animedl import ui

LIVE_TITLE_DOWNLOAD = "⬇️ Downloading…"
LIVE_TITLE_UPLOAD = "♻️ Uploading…"
# Titles used by the progress coordinator to recognise a live transfer card.
LIVE_TITLES = frozenset({LIVE_TITLE_DOWNLOAD, LIVE_TITLE_UPLOAD})

_BAR_WIDTH = 10
_SIZE_RE = re.compile(r"^\s*([\d.]+)\s*([KMGT]?i?B)\s*$", re.I)


def quality_label(quality: str) -> str:
    """Human label for a quality token used in callback data."""
    value = str(quality or "").strip().lower()
    if value in ("", "auto"):
        return "Auto (best)"
    if value == "all":
        return "All qualities"
    if value.isdigit():
        return f"{value}p"
    return value


def live_bar(percent) -> str:
    """Ten-segment bar that never exceeds its width."""
    percent = uikit.clamp_percent(percent)
    filled = round(_BAR_WIDTH * percent / 100)
    filled = max(0, min(_BAR_WIDTH, filled))
    return "▰" * filled + "▱" * (_BAR_WIDTH - filled)


def size_text(value) -> str:
    """Render ``56.5MiB`` as ``56.50 MiB``; unknown values pass through."""
    text = str(value or "").strip()
    if not text or text == "-":
        return "—"
    match = _SIZE_RE.match(text)
    if not match:
        return uikit.esc(text)
    try:
        number = float(match.group(1))
    except ValueError:
        return uikit.esc(text)
    return f"{number:.2f} {match.group(2)}"


def stage_rail(active: str) -> str:
    """Show the transfer stages, bolding the active one.

    Only stages the engine actually reports are listed.  Decrypting and merging
    are not emitted by the downloader, so they are not shown.
    """
    stages = [("download", "⬇️ Downloading"), ("upload", "♻️ Uploading")]
    parts = []
    for key, label in stages:
        parts.append(f"<b>{label}</b>" if key == active else label)
    return " › ".join(parts)


def transfer_body(file_title, percent, speed, downloaded, total, *, upload=False,
                  eta: str = "") -> str:
    """Body of the one live transfer card (the heading is the card title)."""
    pct = uikit.clamp_percent(percent)
    speed_text = uikit.esc(str(speed or "").strip() or "—")
    eta_text = uikit.esc(str(eta or "").strip() or "Calculating…")
    lines = [
        f"📄 {uikit.code(file_title or 'Anime episode')}",
        f"🟨 <code>{live_bar(pct)}</code> <b>{pct:.1f}%</b>",
        f"💾 {size_text(downloaded)} of {size_text(total)}",
        f"⚡ {speed_text} · ⏳ {eta_text} left",
        stage_rail("upload" if upload else "download"),
    ]
    return "<br>".join(lines)


def ready_body(anime_title, episode_label, quality, *, episode_count=1,
               source: str = "") -> str:
    """Body of the 'Ready to download' card.  Only real values are shown."""
    rows = [
        f"💚 <b>{uikit.esc(anime_title or 'Untitled')}</b>",
        f"📄 {episode_count} episode{'s' if episode_count != 1 else ''}"
        + (f" · {uikit.esc(episode_label)}" if episode_label else ""),
        f"🖥 {uikit.esc(quality_label(quality))}",
    ]
    if source:
        rows.append(f"🌐 {uikit.esc(source)}")
    return "<br>".join(rows)


def cancel_keyboard(token_id: str):
    """One Cancel button for a live download card."""
    return ui.kb([ui.btn("Cancel", f"dlcancel_{token_id}", icon="❌", color="danger")])


def ready_keyboard(quality: str, ep_idx: int):
    """Start download / change choice buttons for the Ready card."""
    return ui.kb(
        [ui.btn("Start download", f"go_{quality}_{ep_idx}", icon="▶️", color="success")],
        [ui.btn("Change", f"ep_{ep_idx}", icon="⚙️")],
    )
