# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
All /command handlers for the bot.
"""

import logging
import os
import signal
import sys
from datetime import datetime
from wzgram import filters
from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup
from leechbot import app, OWNER, LOG_FILE
from leechbot.utility.variables import BOT, BotStats, BotTimes, Transfer, Messages, Queue, Paths
from leechbot.utility.task_manager import task_starter
from leechbot.utility.helper import (
    send_settings, message_deleter, format_stats, sysINFO, getTime, sizeUnit,
)
from leechbot.utility.handler import cancelTask
import config
import uikit

logger = logging.getLogger(__name__)


def _request_card(title: str, pattern: str, sections) -> str:
    """Prompt card for the upload commands.

    `pattern` is shown in a code block (escaped by uikit.code); `sections` is
    a list of (heading, [bullet, ...]) pairs with plain-text bullets.
    """
    body = uikit.heading("📋 Follow the pattern below", level=4)
    body += uikit.note(uikit.code(pattern))
    for head, bullets in sections:
        body += uikit.heading(head, level=4)
        body += uikit.note("\n".join(f"• {uikit.esc(b)}" for b in bullets))
    return uikit.panel(title, body, level=3)


# =============================================================================
# /tupload
# =============================================================================
@app.on_message(filters.command("tupload") & filters.private)
async def telegram_upload_command(client, message):
    BOT.Mode.mode = "leech"
    BOT.Mode.ytdl = False
    BOT.Mode.gallery = False

    text = _request_card(
        '⚡ Send download link(s)',
        'https://example.com/file1.mp4\nhttps://example.com/file2.mp4\n[Custom Name.mp4]\n{Zip Password}\n(Unzip Password)',
        [('💡 Tips', ['Multiple links supported', 'Use [ ] for a custom filename', 'Use { } for a zip password', 'Use ( ) for an extract password'])],
    )
    src_request_msg = await task_starter(message, text, client=client)
    BOT._src_request_msg = src_request_msg

# =============================================================================
# /gdupload
# =============================================================================
@app.on_message(filters.command("gdupload") & filters.private)
async def gdrive_upload_command(client, message):
    BOT.Mode.mode = "mirror"
    BOT.Mode.ytdl = False
    BOT.Mode.gallery = False

    text = _request_card(
        '♻️ Send download link(s)',
        'https://example.com/file1.mp4\nhttps://example.com/file2.mp4\n[Custom Name.mp4]\n{Zip Password}\n(Unzip Password)',
        [('💡 Tips', ['Multiple links supported', 'Files will be mirrored to your Google Drive', 'Make sure Google Drive is mounted'])],
    )
    src_request_msg = await task_starter(message, text, client=client)
    BOT._src_request_msg = src_request_msg

# =============================================================================
# /drupload
# =============================================================================
@app.on_message(filters.command("drupload") & filters.private)
async def directory_upload_command(client, message):
    BOT.Mode.mode = "dir-leech"
    BOT.Mode.ytdl = False
    BOT.Mode.gallery = False

    text = _request_card(
        '📁 Send folder path',
        '/home/user/Downloads/myfolder',
        [('📝 Note', ['Provide the absolute path to the folder', 'Make sure the bot has read permissions'])],
    )
    src_request_msg = await task_starter(message, text, client=client)
    BOT._src_request_msg = src_request_msg

# =============================================================================
# /ytupload
# =============================================================================
@app.on_message(filters.command("ytupload") & filters.private)
async def ytdl_upload_command(client, message):
    BOT.Mode.mode = "leech"
    BOT.Mode.ytdl = True
    BOT.Mode.gallery = False

    text = _request_card(
        '🏮 Send video link(s)',
        'https://youtube.com/watch?v=xxxxx\nhttps://youtu.be/xxxxx\n[Custom Name.mp4]\n{Zip Password}',
        [('🌐 Supported sites', ['YouTube, Facebook', 'Twitter, TikTok, Vimeo, Dailymotion', 'And 2000+ more sites'])],
    )
    src_request_msg = await task_starter(message, text, client=client)
    BOT._src_request_msg = src_request_msg

# =============================================================================
# /glupload
# =============================================================================
@app.on_message(filters.command("glupload") & filters.private)
async def gallery_upload_command(client, message):
    BOT.Mode.mode = "leech"
    BOT.Mode.ytdl = False
    BOT.Mode.gallery = True

    text = _request_card(
        '📸 Send gallery link(s)',
        'https://twitter.com/username\nhttps://pinterest.com/user/board\nhttps://pixiv.net/users/123456\n[Custom Name]\n{Zip Password}',
        [('🌐 Supported sites', ['Twitter / X, Pinterest', 'Pixiv, DeviantArt, ArtStation, Flickr', 'Reddit, Tumblr, Imgur, TikTok', 'Bluesky, Newgrounds, Danbooru', 'And 100+ more gallery sites']), ('💡 Tips', ['Multiple links supported', 'Use [ ] for a custom folder name', 'Use { } for a zip password'])],
    )
    src_request_msg = await task_starter(message, text, client=client)
    BOT._src_request_msg = src_request_msg

