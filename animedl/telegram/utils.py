import logging

from wzgram import Client
from wzgram.types import BotCommand

from animedl.telegram.command_catalog import all_commands

logger = logging.getLogger(__name__)


def bot_command_inventory() -> list[BotCommand]:
    """Build Telegram's command menu from the complete in-chat catalog.

    Telegram accepts at most 100 commands and descriptions are limited to 100
    characters.  Argument placeholders belong in /help, not command names.
    """
    commands = []
    for _group, command, description in all_commands():
        name = command.split()[0].lstrip("/")
        commands.append(BotCommand(name, description[:100]))
    return commands


async def set_bot_commands(client: Client):
    """Register every unified AnimeDL/leech command on bot startup."""
    commands = bot_command_inventory()
    if len(commands) > 100:
        raise ValueError("Telegram supports at most 100 bot commands")
    try:
        await client.set_bot_commands(commands)
        logger.info("Registered %d bot commands", len(commands))
    except Exception as exc:
        # A BotFather/menu failure must not prevent the bot from starting or
        # expose credentials/provider responses in the user-facing console.
        logger.warning("Failed to setup bot commands: %s", exc)
