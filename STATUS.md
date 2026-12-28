# Implementation status

## Corrected source scope

The engine is not restricted to 18 sources. The 18 publisher entries are an initial seed set only.

The registry now separates:
- Publishers/news websites and newspapers.
- News applications and aggregators (Khabarfori, Akharin Khabar, Bartarinha).
- Messaging platforms (Telegram, Eitaa, Rubika, Bale, Virasti); channel/account URLs are to be supplied and managed separately.
- Topic collections such as cooking.
- Additional user-approved sources as an open-ended registry.

The previously named 12 publishers remain marked for endpoint/access verification. BBC and BBC Persian are excluded.

## Implemented

- Extensible source registry scaffold with source kind, category, status, adapter, URL, and enabled fields.
- D1 schema draft.
- GitHub Actions workflow for manual and five-minute scheduled runs.
- Basic RSS/Atom parser and D1 persistence.

## Not yet implemented

- Verified endpoint discovery and activation for every source.
- News-app/aggregator-specific API or web adapters.
- Telegram, Eitaa, Rubika, Bale, and Virasti ingestion adapters.
- ETag / Last-Modified, per-host concurrency enforcement, jittered exponential backoff, and circuit breaker.
- Editorial review, story clustering, importance scoring, and Persian rewriting.
- Read-only feed endpoint and integration with the Khabarnam PWA.
- End-to-end tests against a configured D1 database.

## Safety gates

Do not activate a source until its endpoint and access method are verified. Preserve original attribution when aggregators or messaging channels republish news. Do not publish automatically until editorial rules and review thresholds are implemented and tested.
