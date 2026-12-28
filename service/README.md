# Service Worker and source administration

Deploy `service/worker.js` as a separate Cloudflare Worker. It is not the existing Khabarnam PWA Worker.

## Bindings and secrets

- D1 binding: `DB` -> the Khabarnam Intelligence D1 database.
- Secret: `ADMIN_API_TOKEN` -> a long random token.
- Secret: `TELEGRAM_WEBHOOK_SECRET` -> Telegram webhook secret token.
- Optional variable: `ENVIRONMENT=production`.

Serve `admin/index.html` from the same origin (for example via a Cloudflare Pages static site with the API Worker routed under the same hostname). The admin page keeps the token only in page memory.

## Routes

- `GET /api/feed?limit=50&before=<ISO timestamp>`: public, read-only published feed.
- `POST /webhooks/telegram`: Telegram channel update receiver; validates `X-Telegram-Bot-Api-Secret-Token` and stores posts in `raw_items`.
- `GET /api/admin/sources`: list source registry (Bearer token required).
- `POST /api/admin/sources`: add source (Bearer token required).
- `GET /api/admin/queue`: list pending editorial items (Bearer token required).
- `POST /api/admin/queue/:id/publish`: approve and publish one queue item (Bearer token required).
- `POST /api/admin/queue/:id/reject`: reject one queue item (Bearer token required).
- `PATCH /api/admin/sources/:id`: update verification/enabled state (Bearer token required).

Sources cannot be enabled unless they have an endpoint and are marked verified. BBC and BBC Persian names/domains are blocked. Disable rather than delete sources so historical attribution remains intact.

## Publication boundary

Only rows already present in `published_feed` with `status='published'` are returned by the public feed. The editorial pipeline only creates review-queue records; it does not publish automatically. A manager must explicitly approve a pending item in the admin panel.
