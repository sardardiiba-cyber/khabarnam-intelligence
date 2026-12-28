# Khabarnam Intelligence

Independent, extensible ingestion and editorial-preparation engine for the Khabarnam PWA. This repository does not deploy or modify the PWA itself.

## Source coverage

The registry is open-ended, not limited to 18 entries. It includes the 18 user-approved publishers, news applications/aggregators (Khabarfori, Akharin Khabar, Bartarinha), two user-specified Eitaa channels, platform slots for Telegram/Rubika/Bale/Virasti, and a cooking topic collection. See [the full source catalog](docs/source-catalog.md).

All entries are disabled until a working endpoint and permitted access method are verified. BBC and BBC Persian are excluded.

## Current pipeline

1. **Collection:** RSS/Atom support, experimental public HTML/Eitaa extraction, ETag/Last-Modified conditional requests, per-host concurrency, retry/backoff, response-size limits, and source health state.
2. **Raw inbox:** preserves original text, publisher/discovery source identifiers, canonical URL, content hash, timestamps and media metadata.
3. **Editorial preparation:** deterministic Persian normalization, duplicate clustering, source diversity, importance score, hashtag suggestions and media classification.
4. **Editorial queue:** stores candidate stories for review. The engine does not auto-publish unreviewed content.
5. **Messaging:** optional Telegram channel webhook stores channel posts and edits in a raw inbox. Other messaging adapters are not yet production-ready.

## Database setup

Apply SQL in this order to a new Cloudflare D1 database:

1. `schema/d1.sql`
2. `migrations/0002_source_registry_and_media.sql`
3. `migrations/0003_messenger_updates.sql`

For an existing database, inspect its schema first and apply only missing migrations. Do not blindly re-run ALTER TABLE statements.

## GitHub Actions secrets

Add these repository secrets before enabling actual collection:

- `CF_ACCOUNT_ID`
- `CF_D1_DATABASE_ID`
- `CF_D1_API_TOKEN` (D1 read/write permissions)

The scheduled workflow runs every five minutes. It is not a real-time guarantee. With no enabled endpoints or missing D1 secrets, collection safely skips.

## Telegram webhook

See [messenger setup](messenger/README.md). Never commit bot tokens or webhook secrets. The bot must be a member of each channel it should read.

## Important boundaries

- No paid services are required by the core code.
- No credentials belong in source files or chat.
- Preserve original publisher attribution when aggregators or channels repost stories.
- Media metadata is recorded; protected media is not downloaded by the collector.
- Eitaa HTML parsing is experimental until live tests confirm extraction quality.
- No automatic public publishing until review and editorial policy are complete.
