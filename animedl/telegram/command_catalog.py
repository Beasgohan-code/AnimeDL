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
        ("/tupload <url>", "Download any link and get the file in your DM"),
        ("/gdupload <url>", "Mirror a download link to Google Drive"),
        ("/drupload <path>", "Upload a local directory"),
        ("/ytupload <url>", "Download any video link with quality choice"),
        ("/glupload <url>", "Download an image gallery"),
        ("/formats <url>", "Owner: list available formats for a video URL"),
        ("/preview <url>", "Owner: preview a link before downloading"),
        ("/setname <name>", "Set a custom filename"),
        ("/format", "Owner: choose a video quality"),
        ("/speed <limit>", "Owner: set a bandwidth limit; empty clears it"),
        ("/zipaswd <password>", "Set a zip password"),
        ("/unzipaswd <password>", "Set an extraction password"),
        ("/autorename <template>", "Set an automatic rename template"),
        ("/queue", "Owner & allowed users: view the active task and queue"),
        ("/cancel", "Cancel the active task"),
        ("/cancel_all", "Owner: cancel the task and clear the queue"),
        ("/status", "Owner & allowed users: view transfer and queue status"),
        ("/sysstats", "View lifetime transfer and system statistics"),
        ("/screenshot [count]", "Create a manual screenshot"),
        ("/setwm <text>", "Owner: set the screenshot watermark"),
        ("/logs [count]", "Owner: show recent diagnostic log lines"),
        ("/update", "Owner: check for bot updates"),
    )),
    ("Media, feeds & shortcuts", (
        ("/nyaasearch <query>", "Owner: search Nyaa and choose a torrent"),
        ("/nyaa <query>", "Owner: alias for /nyaasearch"),
        ("/tosho <query>", "Owner: search Tokyo Toshokan"),
        ("/cookies", "Check saved video-site authentication"),
        ("/setcookies", "Owner: upload a cookies.txt file"),
        ("/clearcookies", "Owner: delete the saved cookies file"),
        ("/alias <name> <command>", "Owner: create a command shortcut"),
        ("/aliases", "Owner: list command shortcuts"),
        ("/unalias <name>", "Owner: remove a command shortcut"),
        ("/rss_add <url> <command> [minutes]", "Owner: add an RSS auto-download feed"),
        ("/rss_list", "Owner: list RSS auto-download feeds"),
        ("/rss_remove <id>", "Owner: remove an RSS feed"),
        ("/rss_check", "Owner: check all RSS feeds now"),
    )),
    ("Settings & account", (
        ("/settings", "Owner: open the global leech settings panel"),
        ("/autodel <seconds>", "Admin: set global auto-delete timing"),
        ("/admin", "Owner: manage allowed users"),
    )),
    ("Owner & moderation", (
        ("/setmap <anime> <channel>", "Admin: map an anime to a channel"),
        ("/maplist", "Admin: list anime channel mappings"),
        ("/unmap <anime>", "Admin: remove an anime mapping"),
        ("/add_admin <user_id>", "Owner: add an administrator"),
        ("/rm_admin <user_id>", "Owner: remove an administrator"),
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
        ("/setrestart <time>", "Owner: schedule a daily restart"),
    )),
)


def all_commands():
    """Yield ``(group, command, description)`` in stable display order."""
    for group, entries in COMMAND_GROUPS:
        for command, description in entries:
            yield group, command, description


def command_count() -> int:
    return sum(len(entries) for _group, entries in COMMAND_GROUPS)
