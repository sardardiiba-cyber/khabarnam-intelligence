# Khabarnam Intelligence

Independent, extensible ingestion and editorial-preparation engine for the Khabarnam PWA. This repository does not deploy or modify the PWA itself.

## Source coverage

The registry is open-ended, not limited to 18 entries. It includes the 18 user-approved publishers, news applications/aggregators (Khabarfori, Akharin Khabar, Bartarinha), two user-specified Eitaa channels, platform slots for Telegram/Rubika/Bale/Virasti, and a cooking topic collection. See [the full source catalog](docs/source-catalog.md).

At the latest live collector verification, 11 domestic publishers and the two user-selected Eitaa channels have successfully returned feed/post entries and been processed against D1. The latest run fetched 365 entries and inserted 30 new raw records; editorial processing added 30 review items (371 pending at that run). Tasnim remains enabled for retry but its host DNS failed in the last observed run. Other entries remain disabled until a working endpoint and permitted access method are verified. All Persian-language news media based outside Iran are excluded.

## Current pipeline

1. **Collection:** RSS/Atom support, experimental public HTML/Eitaa extraction, ETag/Last-Modified conditional requests, per-host concurrency, retry/backoff, response-size limits, and source health state.
2. **Raw inbox:** preserves original text, publisher/discovery source identifiers, canonical URL, content hash, timestamps and media metadata.
3. **Editorial preparation:** Persian-aware normalization and paraphrase matching, duplicate clustering across separate collection runs, source diversity, importance score, hashtag suggestions and media classification. Candidate matching is limited to recent stories to control D1 reads.
4. **Editorial queue:** publisher and selected messenger items share one editorial policy. The Worker AI quality gate may publish only clear, technically complete reports; ambiguous or incomplete items remain in the human-review queue. Messenger intake never writes directly to the public feed.
5. **Messaging:** optional Telegram channel webhook stores channel posts and edits in a raw inbox. Other messaging adapters are not yet production-ready.

## Database and deployment

Create a Cloudflare D1 database, then set the GitHub Actions secrets described below. The idempotent migration runner applies the base schema and missing migrations: `python scripts/migrate_d1.py`.

The admin panel also exposes source last-success/failure state and recent pipeline runs through the protected `/api/admin/health` endpoint. The manual workflow `.github/workflows/deploy-service.yml` deploys the separate API Worker, admin panel and Telegram webhook. It does not deploy or modify the main Khabarnam PWA Worker. The `wrangler.toml` database ID is filled from the GitHub secret during deployment.

## GitHub Actions secrets

Add these repository secrets before enabling actual collection:

- `CF_ACCOUNT_ID`
- `CF_D1_DATABASE_ID`
- `CF_D1_API_TOKEN` (D1 read/write permissions)
- `CF_API_TOKEN` (Cloudflare Workers deployment permission; used only by the manual deploy workflow)
- `ADMIN_API_TOKEN` (a long random admin bearer token; required by the manual deploy workflow and installed as a Worker secret)
- `TELEGRAM_WEBHOOK_SECRET` (optional; required only if the Telegram webhook is configured)

The scheduled workflow runs every five minutes. It is not a real-time guarantee. With no enabled endpoints or missing D1 secrets, collection safely skips.

## Admin panel and Telegram webhook

After deploying the intelligence service, open its root URL for the source-management panel. Configure Worker secrets `ADMIN_API_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` in Cloudflare. See [service deployment](service/README.md) and [messenger setup](messenger/README.md). Never commit bot tokens or webhook secrets. The bot must be a member of each channel it should read.

## Important boundaries

- No paid services are required by the core code.
- No credentials belong in source files or chat.
- Preserve original publisher attribution when aggregators or channels repost stories.
- Media metadata is recorded; protected media is not downloaded by the collector.
- Eitaa HTML parsing is experimental until live tests confirm extraction quality.
- No automatic public publishing until review and editorial policy are complete.
