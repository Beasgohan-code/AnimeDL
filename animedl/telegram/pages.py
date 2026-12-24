import html as html_lib
import logging
from wzgram.enums import ParseMode
from wzgram import Client

from wzgram.types import InlineKeyboardMarkup, Message
from animedl.button import Button as InlineKeyboardButton
from animedl.core.anilist import TextEditor, CAPTION_FORMAT
from animedl.core.utils import encode_data
import config
from config import MAIN_CHANNEL, BOT_TOKEN
import re

logger = logging.getLogger(__name__)


def _plain_upload_title(value) -> str:
    """Return a bounded plain title without caption markup or HTML entities."""
    text = html_lib.unescape(re.sub(r"</?[A-Za-z][^>]*>", "", str(value or "")))
    return " ".join(text.split())[:180]


def _title_from_upload(message) -> str:
    """Recover the episode title used for the upload's caption/file name.

    The default caption is simply ``{FORMAT}`` and the explicit file name is
    also just the title.  Older code only understood ``[season] title [quality]``
    strings, which made ordinary uploads search AniList for the literal word
    "Anime".  Prefer the structured bracket form, then the real media file
    name, and finally the plain caption.
    """
    if message is None:
        return "Anime"
    caption = str(getattr(message, "caption", None) or "")
    match = re.search(r"\]\s*(.*?)\s*\[", caption, re.S)
    if match:
        title = _plain_upload_title(match.group(1))
        if title:
            return title

    media = (
        getattr(message, "document", None)
        or getattr(message, "video", None)
    )
    file_name = str(getattr(media, "file_name", None) or "")
    if file_name:
        match = re.search(r"\]\s*(.*?)\s*\[", file_name, re.S)
        if match:
            title = _plain_upload_title(match.group(1))
            if title:
                return title
        title = _plain_upload_title(re.sub(
            r"\.(?:mp4|mkv|webm|m4v|avi|mov|ts|m2ts|flv|wmv|mpeg?|vob|ogv)$",
            "", file_name, flags=re.I,
        ))
        if title:
            return title

    title = _plain_upload_title(caption)
    return title or "Anime"


async def _send_channel_post(client, chat_id, poster, caption, reply_markup):
    """Send a channel post, degrading to text when no real poster exists."""
    if poster:
        try:
            return await client.send_photo(
                chat_id=chat_id,
                photo=poster,
                caption=caption,
                reply_markup=reply_markup,
                parse_mode=ParseMode.HTML,
            )
        except Exception as exc:
            # A stale CDN URL or an unsupported image must not discard the
            # metadata and download buttons from the channel announcement.
            logger.warning("Channel photo failed; sending text instead: %s", exc)
    return await client.send_message(
        chat_id, caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup,
    )


async def post_to_main_channel(client: Client, anime_url: str, uploaded_messages: list, quality_map: dict, batch_ep_range: str = None, season_override: str = "1", ep_num_override: str = "1", user_id: int | None = None):
    """
    Creates a post in the MAIN_CHANNEL with AniList metadata and quality buttons.
    uploaded_messages: list of Pyrogram Message objects that were uploaded to TARGET_CHAT_ID.
    quality_map: { '720p': msg_id, '1080p': msg_id, ... }
    batch_ep_range: str, if provided, sets ep_no to this value (e.g., '1-25')
    """
    if not MAIN_CHANNEL:
        return

    # 1. Fetch metadata
    # We need a name to search on AniList. Let's try to extract it from the anime_url or first message title.
    sample_title = (
        _title_from_upload(uploaded_messages[0]) if uploaded_messages else "Anime"
    )

    te = TextEditor(sample_title)
    try:
        await te.load_anilist()
    except Exception as exc:  # AniList outages must not block the channel post
        logger.warning("AniList lookup failed; using site metadata: %s", exc)
        te.adata = None
    data = te.adata or {}

    # 2. Format Caption
    # CAPTION_FORMAT: title, anime_season, ep_no, audio, status, t_eps, genres
    # User requested ONLY English name where possible
    anilist_title = data.get('title') or {}
    title = anilist_title.get('english') or anilist_title.get('romaji') or sample_title

    # Robustness check: if AniList title is completely different from site title,
    # fallback to site title to avoid wrong identification
    from difflib import SequenceMatcher
    similarity = SequenceMatcher(None, sample_title.lower(), title.lower()).ratio()
    # Threshold increased to 0.5 for stricter matching
    if similarity < 0.5:
        title = sample_title
    # get_anidata() now normalises, but be defensive: a cached/older payload may
    # still carry the raw enum, and `.get('episodes', default)` returns None (not
    # the default) when AniList has null — which for an airing show it always
    # does, so the caption used to read "None".
    from animedl.core.anilist import normalize_media, normalize_status
    data = normalize_media(data) if data else {}
    status = normalize_status(data.get('status'))
    t_eps = data.get('episodes') or "Ongoing"
    genres = ", ".join(data.get('genres') or []) or "Unknown"

    # Try to get season and ep_no from the first message
    anime_season = season_override
    ep_no = batch_ep_range if batch_ep_range else ep_num_override

    audio = "Dual Audio"
    if uploaded_messages:
        m = re.search(r'\[S(\d+)-E(\d+)\]', uploaded_messages[0].caption or "")
        if not m:
            m = re.search(r'\[S(\d+) - E(\d+)\]', uploaded_messages[0].caption or "")
        if m:
            anime_season = m.group(1)
            if not batch_ep_range:
                ep_no = m.group(2)
        if "JP" in (uploaded_messages[0].caption or ""):
            audio = "Japanese"
        elif "EN" in (uploaded_messages[0].caption or ""):
            audio = "English"

    # The caption is sent with HTML parse mode, so escape every value that can
    # come from AniList, site titles, or filenames before it is interpolated.
    caption = CAPTION_FORMAT.format(
        title=html_lib.escape(str(title), quote=False),
        anime_season=html_lib.escape(str(anime_season), quote=False),
        ep_no=html_lib.escape(str(ep_no), quote=False),
        audio=html_lib.escape(str(audio), quote=False),
        status=html_lib.escape(str(status), quote=False),
        t_eps=html_lib.escape(str(t_eps), quote=False),
        genres=html_lib.escape(str(genres), quote=False),
    )

    # 3. Create Quality Buttons
    # Each button will be a deep link: t.me/bot?start=base64(msgid_chatid)
    bot_username = (await client.get_me()).username
    buttons = []

    row = []
    for q_label, msg_id in quality_map.items():
        # Encode msg_id and chat_id (TARGET_CHAT_ID)
        chat_id = uploaded_messages[0].chat.id
        payload = encode_data(f"{msg_id}_{chat_id}")
        url = f"https://t.me/{bot_username}?start={payload}"
        row.append(InlineKeyboardButton(q_label, url=url))

        if len(row) == 2:
            buttons.append(row)
            row = []

    if row:
        buttons.append(row)

    # 4. Handle Mapped Channel Feature
    from animedl.core.database import db
    mapped_channel_id = await db.get_mapped_channel(title)

    try:
        poster = await te.get_poster()
    except Exception as exc:
        logger.warning("AniList poster lookup failed; posting text: %s", exc)
        poster = None

    # User requirements:
    # 1. Mapped channels upload krke with quality buttons kr
    # 2. Main_channel me sirf download button de kr batch download me aisa hona chahiye ki bot posts me episodes ko 1-12 etc iss trhe hi show kr
    # 3. But mapping channel m har episode ki single post ho or ek settings me toggle button add Krna h ki mapping channels channel me single ki episode post create hogi ya batch me hi upload trke de like 1-12 batch function

    if mapped_channel_id:
        batch_mode = await db.get_user_setting(user_id, "mapping_batch_mode", None) if user_id is not None else None
        if batch_mode is None:
            batch_mode = await db.get_user_setting(0, "mapping_batch_mode", True)

        # 4b. Post to Mapped Channel (With Quality Buttons)
        mapped_channel_id_int = int(mapped_channel_id)

        mapped_msg_id = None

        try:
            if batch_mode and batch_ep_range:
                # If batch mode is active and we are in a batch, post the single batch post to the mapped channel with quality buttons
                m_msg = await _send_channel_post(
                    client, mapped_channel_id_int, poster, caption,
                    InlineKeyboardMarkup(buttons),
                )
                mapped_msg_id = m_msg.id
            elif not batch_ep_range:
                # Single episode download, post single post with quality buttons
                m_msg = await _send_channel_post(
                    client, mapped_channel_id_int, poster, caption,
                    InlineKeyboardMarkup(buttons),
                )
                mapped_msg_id = m_msg.id
            else:
                # Batch download, but batch_mode is False (User wants single episode posts in mapped channel)

                # Here we need to split the batch into single episodes and post them with their own quality buttons
                # The uploaded_messages might contain multiple qualities for multiple episodes.
                # Group by episode number
                ep_groups = {}
                for msg in uploaded_messages:
                    # Extract episode number
                    m = re.search(r'\[S\d+ - E(\d+)\]', msg.caption or "")
                    if not m:
                        m = re.search(r'\[S\d+-E(\d+)\]', msg.caption or "")

                    if m:
                        ep_idx = m.group(1)
                        if ep_idx not in ep_groups:
                            ep_groups[ep_idx] = []
                        ep_groups[ep_idx].append(msg)
                    else:
                        # Fallback if no episode number found
                        if "unknown" not in ep_groups:
                            ep_groups["unknown"] = []
                        ep_groups["unknown"].append(msg)

                # Now create a post for each episode group
                for ep_idx, msgs in ep_groups.items():
                    # Generate quality buttons for this specific episode
                    ep_quality_map = {}
                    for msg in msgs:
                        # Extract quality
                        q_match = re.search(r'\[(\d+p)\]', msg.caption or "")
                        q_label = q_match.group(1) if q_match else "Auto"
                        ep_quality_map[q_label] = msg.id

                    ep_buttons = []
                    ep_row = []
                    for q_label, msg_id in ep_quality_map.items():
                        chat_id_target = msgs[0].chat.id
                        payload = encode_data(f"{msg_id}_{chat_id_target}")
                        url = f"https://t.me/{bot_username}?start={payload}"
                        ep_row.append(InlineKeyboardButton(q_label, url=url))

                        if len(ep_row) == 2:
                            ep_buttons.append(ep_row)
                            ep_row = []

                    if ep_row:
                        ep_buttons.append(ep_row)

                    # Create a specific caption for this episode
                    ep_caption = CAPTION_FORMAT.format(
                        title=title,
                        anime_season=anime_season,
                        ep_no=ep_idx if ep_idx != "unknown" else ep_no,
                        audio=audio,
                        status=status,
                        t_eps=t_eps,
                        genres=genres
                    )

                    m_msg = await _send_channel_post(
                        client, mapped_channel_id_int, poster, ep_caption,
                        InlineKeyboardMarkup(ep_buttons),
                    )
                    if mapped_msg_id is None:
                        mapped_msg_id = m_msg.id

        except Exception as e:
            logger.warning(f"Error handling mapped channel: {e}")

        # 4a. Post to Main Channel (Download Only)
        # User requested channel invite link instead of direct message link
        try:
            chat = await client.get_chat(mapped_channel_id_int)
            if chat.username:
                # Public channel link
                mapped_channel_link = f"https://t.me/{chat.username}"
            else:
                # Private channel link (Invite link)
                invite_link = await client.export_chat_invite_link(mapped_channel_id_int)
                mapped_channel_link = invite_link

            # The invite-link export can fail and yield None; an empty url makes
            # Telegram reject the whole post (Button_url_invalid). Fall back to
            # the closest public link, and drop the button rather than the post.
            if not mapped_channel_link:
                _user = getattr(chat, "username", None)
                mapped_channel_link = (f"https://t.me/{_user}" if _user
                                       else config.channel_url())
            main_buttons = ([[InlineKeyboardButton("📥 Download",
                                                   url=mapped_channel_link)]]
                            if mapped_channel_link else None)

            await _send_channel_post(
                client, int(MAIN_CHANNEL), poster, caption,
                InlineKeyboardMarkup(main_buttons),
            )
        except Exception as e:
            logger.warning(f"Error posting to main channel: {e}")

    else:
        # Normal behavior if no mapped channel is found
        try:
            await _send_channel_post(
                client, int(MAIN_CHANNEL), poster, caption,
                InlineKeyboardMarkup(buttons),
            )
        except Exception as e:
            logger.warning(f"Error posting to main channel: {e}")
