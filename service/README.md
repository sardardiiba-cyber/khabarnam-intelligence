# Service Worker and source administration

Deploy `service/worker.js` as a separate Cloudflare Worker. It is not the existing Khabarnam PWA Worker.

## Bindings and secrets

- D1 binding: `DB` -> the Khabarnam Intelligence D1 database.
- Secret: `ADMIN_API_TOKEN` -> a long random token. Add it as a GitHub repository Actions secret with the same name before running the deployment workflow; the workflow installs it on the Worker.
- Secret: `TELEGRAM_WEBHOOK_SECRET` -> optional Telegram webhook secret token. Add it as a GitHub repository Actions secret only if Telegram webhook intake is being configured; the workflow installs it when present.

The **Deploy intelligence service** GitHub Actions workflow runs on qualifying pushes to `main` and can also be started manually. It first migrates D1, then deploys the separate Worker and admin assets. Ensure the D1 database exists and add `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `CF_D1_API_TOKEN`, `CF_D1_DATABASE_ID`, and `ADMIN_API_TOKEN` as repository Actions secrets. It first runs the idempotent D1 migration runner, then deploys the Worker and static admin page.
- Optional variable: `ENVIRONMENT=production`.

`wrangler.toml` serves `admin/index.html` as Worker static assets at `/` and `/admin`. The admin page keeps the token only in page memory.

## Routes

- `GET /api/feed?limit=50&before=<ISO timestamp>`: public, read-only published feed.
- `POST /webhooks/telegram`: Telegram channel update receiver; validates `X-Telegram-Bot-Api-Secret-Token` and stores posts in `raw_items`.
- `/` and `/admin`: source-management browser panel.
- `GET /api/admin/sources`: list source registry (Bearer token required).
- `POST /api/admin/sources`: add source (Bearer token required).
- `GET /api/admin/queue`: list pending editorial items (Bearer token required).
- `GET /api/admin/health`: source last-success/failure state and the 20 most recent collector/editorial runs (Bearer token required).
- `POST /api/admin/queue/:id/publish`: approve and publish one queue item (Bearer token required).
- `POST /api/admin/queue/:id/reject`: reject one queue item (Bearer token required).
- `PATCH /api/admin/sources/:id`: update verification/enabled state (Bearer token required).

Sources cannot be enabled unless they have an endpoint and are marked verified. BBC and BBC Persian names/domains are blocked. Disable rather than delete sources so historical attribution remains intact.

## Publication boundary

Only rows already present in `published_feed` with `status='published'` are returned by the public feed. All publisher and messenger items enter the same editorial queue. The Worker AI quality gate may publish only clear, technically complete news reports; ambiguous or incomplete items move to `needs-review` for a manager. Messenger posts are never published directly from the ingestion path.
