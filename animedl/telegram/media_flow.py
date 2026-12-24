"""Quality → audio → subtitles → ready flow built from real provider options.

Selection state lives in a small in-memory session keyed by a short token.
The session holds the provider's option summary and the media URLs needed for
download, but never reaches Telegram: callback data carries only the token and
an index into the option lists (well under the 64-byte limit).

Stages are only shown when the provider reported something to choose:
* quality  - always shown (numeric heights and/or auto that the provider listed)
* audio    - shown when the provider reports more than one audio label; a single
             reported label is selected automatically and the stage is skipped;
             no reported label means "not reported" and is shown as such
* subtitles - shown when the provider returned subtitle tracks; "No subtitles"
             is always offered as an explicit choice
"""

from __future__ import annotations

import secrets
import threading
import time

import uikit
from animedl import ui
from animedl.telegram.workflow import quality_label

SESSION_TTL_SECONDS = 15 * 60
MAX_SESSIONS = 500

_lock = threading.Lock()
_sessions: dict = {}


# ── session store ────────────────────────────────────────────────────────────
def _prune(now: float) -> None:
    expired = [t for t, s in _sessions.items() if now - s["created"] > SESSION_TTL_SECONDS]
    for token in expired:
        _sessions.pop(token, None)
    while len(_sessions) > MAX_SESSIONS:
        oldest = min(_sessions, key=lambda t: _sessions[t]["created"])
        _sessions.pop(oldest, None)


def create_session(user_id, ep_idx: int, ep_url: str, options) -> str:
    now = time.time()
    with _lock:
        _prune(now)
        token = secrets.token_hex(4)
        while token in _sessions:
            token = secrets.token_hex(4)
        _sessions[token] = {
            "user": user_id,
            "created": now,
            "ep_idx": ep_idx,
            "ep_url": ep_url,
            "options": options,
            "quality": None,
            "audio": None,          # None = not chosen / not reported
            "subtitle_urls": None,  # None = not chosen; [] = explicitly none
            "editing": False,       # True while changing a setting from Ready
            "started": False,       # duplicate-tap guard for Start download
        }
    return token


def get_session(token: str, user_id):
    """Return the live session for this user, else ``None`` (expired/foreign)."""
    with _lock:
        session = _sessions.get(str(token))
        if session is None:
            return None
        if time.time() - session["created"] > SESSION_TTL_SECONDS:
            _sessions.pop(str(token), None)
            return None
        if session["user"] != user_id:
            return None
        return session


def discard_session(token: str) -> None:
    with _lock:
        _sessions.pop(str(token), None)


# ── option lists (only what the provider reported) ───────────────────────────
def quality_choices(options) -> list:
    choices = list(options.qualities)
    if options.has_auto:
        choices.append("auto")
    return choices


def audio_choices(options) -> list:
    return list(options.audio)


def subtitle_choices(options) -> list:
    return list(options.subtitles)


# ── stage logic ──────────────────────────────────────────────────────────────
def settle_audio(session) -> None:
    """A single reported audio label is chosen automatically; none stays None."""
    labels = audio_choices(session["options"])
    if session["audio"] is None and len(labels) == 1:
        session["audio"] = labels[0]


def next_stage(session) -> str:
    """Return the next stage to show: quality, audio, subtitles or ready."""
    options = session["options"]
    if session["quality"] is None:
        return "quality"
    settle_audio(session)
    if session["editing"]:
        return "ready"
    if len(audio_choices(options)) > 1 and session["audio"] is None:
        return "audio"
    if subtitle_choices(options) and session["subtitle_urls"] is None:
        return "subtitles"
    return "ready"


def media_choice(session) -> dict:
    """The choice handed to the downloader: real values or nothing."""
    return {
        "audio": session["audio"],
        "subtitle_urls": session["subtitle_urls"],
    }


# ── cards ────────────────────────────────────────────────────────────────────
def _audio_text(session) -> str:
    options = session["options"]
    if session["audio"]:
        from anime_sources.media import audio_label
        return audio_label(session["audio"])
    if not audio_choices(options):
        return "not reported by source"
    return "not chosen"


def _subtitle_text(session) -> str:
    urls = session["subtitle_urls"]
    if urls is None:
        return "not chosen"
    if not urls:
        return "none"
    names = [t.label for t in subtitle_choices(session["options"]) if t.url in urls]
    return ", ".join(names) if names else "none"


def stage_card(stage: str, session, anime_title: str, ep_label: str) -> str:
    from animedl.telegram.rich_cards import download_status_card
    from animedl.telegram.workflow import ready_body
    options = session["options"]
    if stage == "quality":
        note = (
            "Choose a video quality.<br>"
            f"Source: <b>{options.provider_id}</b> · "
            f"{len(quality_choices(options))} option(s) reported"
        )
        return download_status_card(note, title=f"⚙️ Video quality · {ep_label}")
    if stage == "audio":
        return download_status_card(
            "Choose an audio track.<br>Only labels the source reported are listed.",
            title=f"🔊 Audio · {ep_label}",
        )
    if stage == "subtitles":
        return download_status_card(
            "Choose a subtitle track, or none.<br>Only tracks the source returned are listed.",
            title=f"💬 Subtitles · {ep_label}",
        )
    body = ready_body(anime_title, ep_label, session["quality"] or "auto")
    body += (
        f"<br>🔊 Audio: <b>{uikit.esc(_audio_text(session))}</b>"
        f"<br>💬 Subtitles: <b>{uikit.esc(_subtitle_text(session))}</b>"
        "<br>📦 Size: <b>not reported before download</b>"
    )
    return download_status_card(body, title="✔️ Ready to download")


def keyboard(stage: str, token: str, session, ep_idx: int):
    rows = []
    options = session["options"]
    if stage == "quality":
        for index, value in enumerate(quality_choices(options)):
            rows.append([ui.btn(quality_label(value), f"mq_{token}_{index}", icon="🖥")])
        rows.append([ui.btn("Back", f"ep_{ep_idx}", icon="🔙")])
    elif stage == "audio":
        for index, label in enumerate(audio_choices(options)):
            rows.append([ui.btn(_audio_name(label), f"ma_{token}_{index}", icon="🔊")])
        rows.append([ui.btn("Back", f"mc_{token}_q", icon="🔙")])
    elif stage == "subtitles":
        for index, track in enumerate(subtitle_choices(options)):
            rows.append([ui.btn(track.label, f"ms_{token}_{index}", icon="💬")])
        rows.append([ui.btn("No subtitles", f"ms_{token}_n", icon="🚫")])
        back = f"mc_{token}_a" if len(audio_choices(options)) > 1 else f"mc_{token}_q"
        rows.append([ui.btn("Back", back, icon="🔙")])
    else:  # ready
        rows.append([ui.btn("Start download", f"mgo_{token}", icon="▶️", color="success")])
        rows.append([
            ui.btn("Change quality", f"mc_{token}_q", icon="⚙️"),
            ui.btn("Change audio", f"mc_{token}_a", icon="🔊"),
        ])
        rows.append([ui.btn("Change subtitles", f"mc_{token}_s", icon="💬")])
        rows.append([ui.btn("Back", f"ep_{ep_idx}", icon="🔙")])
    return ui.kb(*rows)


def _audio_name(label: str) -> str:
    from anime_sources.media import audio_label
    return audio_label(label)
