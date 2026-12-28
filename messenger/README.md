# Telegram channel intake (optional adapter)

The webhook is mounted at `/webhooks/telegram` in the separate Khabarnam Intelligence service Worker (`service/worker.js`). It does not change or deploy the Khabarnam PWA Worker.

## Requirements

- A Telegram bot token stored only as a secret in the deployment environment.
- Add the bot to each channel it should read. Telegram bots receive channel posts from channels where they are members.
- Bind the Khabarnam Intelligence Cloudflare D1 database as `DB` in `wrangler.toml`.
- Set Worker secret `TELEGRAM_WEBHOOK_SECRET` to a random high-entropy value.
- Apply `migrations/0003_messenger_updates.sql`.

## Configure webhook

Use Telegram's official Bot API `setWebhook` method and set the `secret_token` value to the same secret. Do not paste the bot token into this repository or chat. Subscribe to `channel_post` and `edited_channel_post` updates.

The handler validates Telegram's secret-token header, stores raw updates idempotently, preserves edit updates, and records text/captions and media file identifiers. It does not download media files or publish content.

## Important limits

This adapter is Telegram-only. Eitaa's two user-specified public channel URLs are registered separately and the HTML adapter remains experimental until live tests confirm that channel posts can be extracted reliably. Rubika, Bale and Virasti are registry placeholders, not claimed working integrations.
