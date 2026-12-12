"""Manage Telegram chats and folders from the command line with Telethon."""

import argparse
import asyncio
import csv
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from telethon import TelegramClient, functions, types, utils

load_dotenv(find_dotenv(usecwd=True))

SESSION = Path(os.environ.get("TGCTL_SESSION", Path.home() / ".config/tgctl/tgctl"))


def client() -> TelegramClient:
    api_id, api_hash = os.environ.get("TG_API_ID"), os.environ.get("TG_API_HASH")
    if not (api_id and api_hash):
        sys.exit("Set TG_API_ID and TG_API_HASH in .env (get them at https://my.telegram.org/apps)")
    SESSION.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return TelegramClient(str(SESSION), int(api_id), api_hash)


def kind(entity) -> str:
    if isinstance(entity, types.User):
        return "bot" if entity.bot else "user"
    if isinstance(entity, types.Channel):
        return "channel" if entity.broadcast else "group"
    return "group"


async def resolve(tg: TelegramClient, query: str):
    """Find a chat by @username, numeric ID, or exact title among your dialogs."""
    if query.startswith("@"):
        return await tg.get_input_entity(query)

    def match(d) -> bool:
        return str(d.id) == query if query.lstrip("-").isdigit() else d.name == query

    matches = [d for d in await tg.get_dialogs() if match(d)]
    if len(matches) != 1:
        found = "No chat" if not matches else f"{len(matches)} chats"
        sys.exit(f"{found} named {query!r}. Use @username or the ID from `tgctl chats`.")
    return matches[0].input_entity


async def folders(tg: TelegramClient) -> list:
    result = await tg(functions.messages.GetDialogFiltersRequest())
    return [f for f in getattr(result, "filters", result) if isinstance(f, types.DialogFilter)]


def title(folder) -> str:
    return getattr(folder.title, "text", folder.title)


async def cmd_login(tg, args):
    me = await tg.get_me()
    print(f"Logged in as {utils.get_display_name(me)} (session: {SESSION}.session)")


async def cmd_chats(tg, args):
    for d in await tg.get_dialogs():
        if args.query and args.query.lower() not in d.name.lower():
            continue
        username = getattr(d.entity, "username", None)
        print(f"{d.id}\t{kind(d.entity)}\t{d.name}" + (f"\t@{username}" if username else ""))


async def cmd_folders(tg, args):
    for f in await folders(tg):
        print(f"{f.id}\t{title(f)}\t{len(f.include_peers)} chats")


def tags(d, me_id: int, folder_names: list[str], now: datetime) -> list[str]:
    """Facts about a chat that are useful to sort and group by."""
    e = d.entity
    out = []
    if isinstance(e, types.User):
        if e.id == me_id:
            out.append("saved")
        elif e.bot:
            out.append("bot")
        else:
            out.append("private")
            out.append("deleted" if e.deleted else "contact" if e.contact else "non-contact")
    elif isinstance(e, types.Channel):
        out.append("channel" if e.broadcast else "supergroup")
        if e.forum:
            out.append("forum")
        out.append("public" if e.username or e.usernames else "private-link")
        if e.creator:
            out.append("owner")
        elif e.admin_rights:
            out.append("admin")
    else:
        out.append("group")
        if getattr(e, "creator", False):
            out.append("owner")
    mute_until = d.dialog.notify_settings.mute_until
    out += [t for t, on in [
        ("archived", d.archived),
        ("pinned", d.pinned),
        ("muted", bool(mute_until and mute_until > now)),
        ("unread", d.unread_count > 0 or d.dialog.unread_mark),
    ] if on]
    age = (now - d.date).days if d.date else None
    out.append("no-messages" if age is None else
               "active-30d" if age <= 30 else "active-1y" if age <= 365 else "stale-1y+")
    out += [f"folder:{name}" for name in folder_names]
    return out


async def cmd_export(tg, args):
    me = await tg.get_me()
    now = datetime.now(timezone.utc)
    in_folder: dict[int, list[str]] = {}
    for f in await folders(tg):
        for p in f.include_peers + f.pinned_peers:
            in_folder.setdefault(utils.get_peer_id(p), []).append(title(f))
    dialogs = await tg.get_dialogs()  # without a folder, Telegram returns archived chats too
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "title", "username", "tags", "unread", "last_message"])
        for d in dialogs:
            username = getattr(d.entity, "username", None) or ""
            w.writerow([
                d.id,
                "Saved Messages" if d.entity.id == me.id and d.is_user else d.name,
                f"@{username}" if username else "",
                " ".join(tags(d, me.id, in_folder.get(d.id, []), now)),
                d.unread_count,
                d.date.date().isoformat() if d.date else "",
            ])
    print(f"Wrote {len(dialogs)} chats to {args.out}")


async def cmd_folder_create(tg, args):
    existing = await folders(tg)
    if any(title(f) == args.title for f in existing):
        sys.exit(f"Folder {args.title!r} already exists. Use `tgctl folder-add`.")
    peers = [await resolve(tg, c) for c in args.chat]
    # IDs 0 and 1 are reserved for "All chats" and archive.
    new_id = max([f.id for f in existing] + [1]) + 1
    folder = types.DialogFilter(
        id=new_id,
        title=types.TextWithEntities(text=args.title, entities=[]),
        pinned_peers=[],
        include_peers=peers,
        exclude_peers=[],
    )
    await tg(functions.messages.UpdateDialogFilterRequest(id=new_id, filter=folder))
    print(f"Created folder {args.title!r} (id {new_id}) with {len(peers)} chats")


async def cmd_folder_add(tg, args):
    folder = next((f for f in await folders(tg) if title(f) == args.title), None)
    if folder is None:
        sys.exit(f"No folder named {args.title!r}. Use `tgctl folder-create`.")
    have = {utils.get_peer_id(p) for p in folder.include_peers}
    for chat in args.chat:
        peer = await resolve(tg, chat)
        if utils.get_peer_id(peer) not in have:
            folder.include_peers.append(peer)
    await tg(functions.messages.UpdateDialogFilterRequest(id=folder.id, filter=folder))
    print(f"Folder {args.title!r} now has {len(folder.include_peers)} chats")


def main() -> None:
    parser = argparse.ArgumentParser(prog="tgctl", description=__doc__)
    sub = parser.add_subparsers(required=True)

    sub.add_parser("login", help="log in and save the session").set_defaults(run=cmd_login)

    p = sub.add_parser("chats", help="list chats: id, type, title, username")
    p.add_argument("query", nargs="?", help="filter by title substring")
    p.set_defaults(run=cmd_chats)

    sub.add_parser("folders", help="list folders").set_defaults(run=cmd_folders)

    p = sub.add_parser("export", help="write every chat with tags to a CSV file")
    p.add_argument("-o", "--out", type=Path, default=Path("exports/chats.csv"))
    p.set_defaults(run=cmd_export)

    for name, run, text in [
        ("folder-create", cmd_folder_create, "create a folder with the given chats"),
        ("folder-add", cmd_folder_add, "add chats to an existing folder"),
    ]:
        p = sub.add_parser(name, help=text)
        p.add_argument("title")
        p.add_argument("--chat", action="append", required=True,
                       help="@username, chat ID, or exact title; repeat for more chats")
        p.set_defaults(run=run)

    args = parser.parse_args()

    async def run():
        async with client() as tg:  # starts the client; asks for phone and code on first run
            await args.run(tg, args)

    asyncio.run(run())
