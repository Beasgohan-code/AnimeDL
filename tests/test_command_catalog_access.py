"""Keep the command reference honest about who may run each command."""
import re
from pathlib import Path

from animedl.telegram.command_catalog import all_commands, command_count

ROOT = Path(__file__).resolve().parents[1]

# Gated to the owner in code (chat.id / OWNER_ID checks).
OWNER_ONLY = {
    "add_admin", "rm_admin", "setrestart", "admin", "alias", "aliases", "unalias",
    "format", "speed", "formats", "preview", "setwm", "logs", "update", "cancel_all",
    "setcookies", "clearcookies", "nyaa", "nyaasearch", "tosho", "rss_add", "rss_list",
    "rss_remove", "rss_check", "settings",
}
OWNER_OR_ALLOWED = {"queue", "status"}


def _entries():
    return {c.split()[0].lstrip("/"): (c, d) for _g, c, d in all_commands()}


def test_owner_gated_commands_are_labelled_owner():
    entries = _entries()
    for name in OWNER_ONLY:
        assert name in entries, name
        assert entries[name][1].startswith("Owner"), (name, entries[name][1])


def test_owner_or_allowed_commands_are_labelled():
    entries = _entries()
    for name in OWNER_OR_ALLOWED:
        assert entries[name][1].startswith("Owner & allowed users"), name


def test_catalog_matches_registered_handlers_and_telegram_limits():
    sources = "\n".join(
        p.read_text(encoding="utf-8")
        for p in list((ROOT / "animedl" / "telegram").rglob("*.py")) + list((ROOT / "leechbot").rglob("*.py"))
    )
    registered = set()
    for match in re.finditer(r'filters\.command\((\[[^\]]*\]|"[^"]*")\)', sources):
        registered.update(re.findall(r'"([^"]+)"', match.group(1)))
    documented = {c.split()[0].lstrip("/") for _g, c, _d in all_commands()}
    assert registered == documented
    assert command_count() <= 100
    for _g, _c, description in all_commands():
        assert len(description) <= 100, description


def test_help_pages_cover_every_command():
    from animedl.telegram import rich_cards
    pages = rich_cards.help_pages(None)
    text = "\n".join(pages)
    for _g, command, _d in all_commands():
        assert command.split()[0].replace("<", "&lt;") in text or command.split()[0] in text, command
    assert all(len(p) < 4096 for p in pages)
