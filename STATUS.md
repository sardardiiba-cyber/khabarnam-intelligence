# Implementation status

## Implemented in repository

- Open-ended source registry with 18 user-approved publishers, three news-app/aggregator entries, two named Eitaa channels, four other messenger platform slots and a cooking topic collection.
- Source registry synchronization to D1.
- RSS/Atom collector and experimental public HTML parser for Eitaa-style channel post URLs.
- Conditional HTTP requests (ETag / Last-Modified), per-host concurrency limits, retry/backoff, response-size limits and source health state.
- Raw item storage with canonical URL, hash, timestamps, publisher/discovery attribution and media metadata.
- Deterministic editorial preparation helpers: Persian text normalization, duplicate clustering, source interleaving, importance score, hashtag suggestions and media classification.
- D1 editorial review queue; no automatic publication.
- Integrated Telegram webhook route for channel_post and edited_channel_post, writing directly into the raw news inbox.
- Source-management admin API and browser panel, with endpoint-verification gate before activation.
- Read-only public feed API for already-published items.
- Unit-test and validation workflow.
- Idempotent D1 migration runner and manual Cloudflare deploy workflow.
- Unified Worker serves the admin panel, protected source/queue management API, public published-feed API and Telegram webhook.

## Still requires configuration or implementation

- D1 database creation, GitHub Actions secrets and manual service deployment.
- Verification of feed endpoints for the 18 publisher entries and news applications.
- Live end-to-end testing of the two Eitaa channels; the public HTML adapter remains experimental.
- Telegram webhook deployment, bot token and channel membership.
- Rubika, Bale and Virasti adapters after verifying their supported access methods.
- Individual cooking sources.
- Full article extraction, audio/video file retrieval/transcoding and AI-assisted rewriting.
- Editorial moderation UI and approved-feed API.
- Integration with the existing Khabarnam PWA (not changed in this repository).

## Safety and publishing rules

- All source entries are disabled until verified.
- BBC and BBC Persian are excluded.
- Keep original and discovery sources distinguishable.
- Deduplication groups copies but retains every source record.
- Low-confidence or new stories go to editorial review; no automatic publishing.
