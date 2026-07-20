# BookMyShow showtime watcher

Polls BookMyShow’s showtime API for one configured movie and date, compares results to `state.json`, and sends a Telegram message when a new theater or showtime appears. GitHub Actions runs the check every five minutes and commits updated state when something changes.

## GitHub Actions secrets

In the repository **Settings → Secrets and variables → Actions**, add:

| Secret | Description |
|--------|-------------|
| `TELEGRAM_BOT_TOKEN` | Token from [@BotFather](https://t.me/BotFather) after creating a bot |
| `TELEGRAM_CHAT_ID` | Chat ID where the bot should post (your user ID or a group ID) |

To find your chat ID: send a message to your bot, then open  
`https://api.telegram.org/bot<TOKEN>/getUpdates` and read `message.chat.id`.

Scheduled runs use cron `*/5 * * * *`. GitHub may start runs a few minutes late under load; that is normal.

## Local secrets (`.env`)

1. `cp .env.example .env`
2. Edit `.env` and set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (same names as GitHub secrets).
3. `.env` is gitignored — keep real tokens only there or in GitHub Actions secrets.

## Run locally

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv run check_showtimes.py
```

With `.env` present, the script loads it automatically. Or export the variables yourself.

The first run (or after deleting `state.json`, or after changing event/date in the script) writes a baseline to `state.json` and does **not** send Telegram. Later runs notify only when a new `venueCode` or `sessionId` shows up.

To test notifications without waiting for BMS: remove one `sessionId` from `state.json`, run again, then state is restored after the run.

## Manual workflow run

**Actions → Poll showtimes → Run workflow.**

Ensure the two secrets above are set. If new showtimes were detected, the job commits `chore: update showtime state` to `state.json`.

## Config

Edit the constants at the top of [`check_showtimes.py`](check_showtimes.py):

- `EVENT_CODE`, `DATE_CODE`, `REGION_CODE`, `LAT`, `LON`

Changing event or date resets baseline on the next run (no notification spam for the full listing).
