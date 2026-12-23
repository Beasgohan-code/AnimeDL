"""Single source of truth for the user-facing command reference.

The help card is rendered from this inventory instead of a short hand-written
list.  Keep aliases visible: they are real commands users can type, even when
they share a handler with another command.
"""

# (command, description).  Access notes are deliberately user-facing; internal
# module and framework names do not belong in the help UI.
COMMAND_GROUPS = (
    ("Anime & search", (
        ("/start", "Open the simple start card"),
        ("/help", "Show every available command"),
        ("/search <title>", "Search every installed source at once"),
        ("/anime <title>", "Open an anime information card"),
        ("/nextep <title>", "Check the next episode countdown"),
        ("/history", "Continue watching from your history"),
        ("/ongoing", "Browse today's anime schedule"),
        ("/schedule", "Alias for /ongoing"),
        ("/usettings", "Open your personal source and media settings"),
        ("/premium", "View your Premium status and 18+ access"),
        ("/favorites", "Admin: browse saved anime"),
        ("/sources", "Admin: browse installed sources"),
        ("/source_health", "Admin: check source availability"),
        ("/engines", "Admin: view aggregate service readiness"),
        ("/adult <on|off>", "Admin: control the global 18+ switch"),
        ("/manage", "Admin: open the global settings panel"),
        ("/health", "Admin: open reliability and health details"),
        ("/diag", "Admin: run a download-pipeline diagnostic"),
    )),
    ("Downloads & files", (
        ("/tupload <url>", "Send a download link to Telegram"),
        ("/gdupload <url>", "Mirror a download link to Google Drive"),
        ("/drupload <path>", "Upload a local directory"),
        ("/ytupload <url>", "Download a supported video link"),
        ("/glupload <url>", "Download an image gallery"),
        ("/formats <url>", "List available formats for a video URL"),
        ("/preview <url>", "Preview a link before downloading"),
        ("/setname <name>", "Set a custom filename"),
        ("/format", "Choose a video quality"),
        ("/speed <limit>", "Set a bandwidth limit; empty clears it"),
        ("/zipaswd <password>", "Set a zip password"),
        ("/unzipaswd <password>", "Set an extraction password"),
        ("/autorename <template>", "Set an automatic rename template"),
        ("/queue", "View the active task and queued links"),
        ("/cancel", "Cancel the active task"),
        ("/cancel_all", "Cancel the task and clear the queue"),
        ("/status", "View transfer and queue status"),
        ("/sysstats", "View lifetime transfer and system statistics"),
        ("/screenshot [count]", "Create a manual screenshot"),
        ("/setwm <text>", "Set the screenshot watermark"),
        ("/logs [count]", "Show recent diagnostic log lines"),
        ("/update", "Check for bot updates"),
    )),
    ("Media, feeds & shortcuts", (
        ("/nyaasearch <query>", "Search Nyaa and choose a torrent"),
        ("/nyaa <query>", "Alias for /nyaasearch"),
        ("/tosho <query>", "Search Tokyo Toshokan"),
        ("/cookies", "Check saved video-site authentication"),
        ("/setcookies", "Upload a cookies.txt file"),
        ("/clearcookies", "Delete the saved cookies file"),
        ("/alias <name> <command>", "Create a command shortcut"),
        ("/aliases", "List command shortcuts"),
        ("/unalias <name>", "Remove a command shortcut"),
        ("/rss_add <url> <command> [minutes]", "Add an RSS auto-download feed"),
        ("/rss_list", "List RSS auto-download feeds"),
        ("/rss_remove <id>", "Remove an RSS feed"),
        ("/rss_check", "Check all RSS feeds now"),
    )),
    ("Settings & account", (
        ("/settings", "Owner: open the global leech settings panel"),
        ("/autodel <seconds>", "Admin: set global auto-delete timing"),
        ("/admin", "Admin: manage allowed users"),
    )),
    ("Owner & moderation", (
        ("/setmap <anime> <channel>", "Admin: map an anime to a channel"),
        ("/maplist", "Admin: list anime channel mappings"),
        ("/unmap <anime>", "Admin: remove an anime mapping"),
        ("/add_admin <user_id>", "Admin: add an administrator"),
        ("/rm_admin <user_id>", "Admin: remove an administrator"),
        ("/admins", "Admin: list administrators"),
        ("/users", "Admin: view user totals"),
        ("/stats", "Admin: view bot statistics"),
        ("/ping", "Check response latency and uptime"),
        ("/restart", "Admin: restart the bot"),
        ("/broadcast <ids>", "Admin: send the last file to chats"),
        ("/ban <user_id>", "Admin: ban a user"),
        ("/unban <user_id>", "Admin: unban a user"),
        ("/banlist", "Admin: list banned users"),
        ("/addpremium <user_id>", "Admin: grant Premium access"),
        ("/delpremium <user_id>", "Admin: revoke Premium access"),
        ("/premiumlist", "Admin: list Premium users"),
        ("/setrestart <time>", "Admin: schedule a daily restart"),
    )),
)


def all_commands():
    """Yield ``(group, command, description)`` in stable display order."""
    for group, entries in COMMAND_GROUPS:
        for command, description in entries:
            yield group, command, description


def command_count() -> int:
    return sum(len(entries) for _group, entries in COMMAND_GROUPS)
