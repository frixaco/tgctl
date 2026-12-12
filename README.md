# tgctl

Manage your Telegram chats and folders from the command line. It uses [Telethon](https://docs.telethon.dev) to talk to Telegram as your user account, so it does not need the desktop app.

## Setup

1. Create an app at https://my.telegram.org/apps.
2. Copy `.env.example` to `.env` and set `TG_API_ID` and `TG_API_HASH` from that app. tgctl reads `.env` from the current directory or a parent. Git ignores `.env`.
3. Install and log in:

```sh
uv sync
uv run tgctl login   # asks for your phone number and the code Telegram sends
```

The session is saved to `~/.config/tgctl/tgctl.session` (set `TGCTL_SESSION` to change it). **The session file gives full access to your account.** Keep it private and delete it when you are done.

## Usage

```sh
uv run tgctl chats daryo                      # find a chat: id, type, title, @username
uv run tgctl folders                          # list folders
uv run tgctl export                           # write every chat with tags to exports/chats.csv
uv run tgctl folder-create News --chat @daryo # create a folder with chats
uv run tgctl folder-add News --chat "Kun.uz"  # add chats to a folder
```

`export` tags each chat with its type (`saved`, `private`, `bot`, `group`, `supergroup`, `channel`, `forum`), `contact`/`non-contact`/`deleted`, `public`/`private-link`, `owner`/`admin`, `archived`, `pinned`, `muted`, `unread`, last activity (`active-30d`, `active-1y`, `stale-1y+`), and `folder:<name>`. Git ignores `exports/`.

`--chat` takes an `@username`, a chat ID from `tgctl chats`, or an exact chat title. Repeat it to pass more chats.
