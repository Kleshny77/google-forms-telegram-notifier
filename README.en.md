# Google Forms → Telegram

[Русский](README.md) · **English**

Get a Telegram notification when a new Google Forms response appears in Google Sheets. Connect several spreadsheets to one bot and receive responses in a direct chat or a group approved by the bot owner.

**Google Forms → Google Sheets → Telegram**

The bot polls spreadsheets on a schedule through read-only OAuth access and stores the last processed row for each worksheet in SQLite. You can configure the polling interval and time zone.

## Quick start

You need Python 3.11 or later, a bot from [@BotFather](https://t.me/BotFather), and a Google Cloud desktop OAuth client in a project with the Google Sheets API enabled. Save the OAuth client JSON as `client_secret.json` in the project root.

```bash
git clone https://github.com/Kleshny77/google-forms-telegram-notifier.git
cd google-forms-telegram-notifier
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python auth_google.py
```

Sign in with a Google account that can access the spreadsheets. In `.env`, set the BotFather token and your numeric Telegram user ID.

```bash
python run.py
```

In a direct chat with the bot, send `/start`, then add the form's response spreadsheet. The bot subscribes to all worksheets in the spreadsheet and starts watching for new rows.

```text
/add https://docs.google.com/spreadsheets/d/YOUR_SHEET_ID/edit
/list
```

Submit one test response through the form. A notification should arrive on the next poll. Set the interval with `POLL_INTERVAL` in `.env`.

## Commands

| Command | Action |
| --- | --- |
| `/add <link>` | Connect a spreadsheet |
| `/list` | List connected spreadsheets |
| `/sheets <link>` | List worksheet names |
| `/remove` | Choose which spreadsheet to disconnect |
| `/settings` | Configure notifications |
| `/allow` and `/disallow` | Allow or disable notifications in a group |

After `/allow`, members of that group can connect spreadsheets accessible to the bot's Google account. Use it in groups where you are comfortable sharing form responses.

See [`.env.example`](.env.example) for settings. Keep the working `.env`, OAuth files, and SQLite database local. For continuous operation, see the [Docker Compose instructions](deploy/DEPLOY.md).

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
