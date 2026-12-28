# Implementation status

## Completed in starter

- Separate repository created.
- D1 schema drafted.
- GitHub Actions workflow for manual and five-minute scheduled runs.
- Basic RSS/Atom parser and D1 persistence.
- Allowlist scaffold for the 18 approved news publishers.

## Not yet completed

- Verified feed URLs and source activation.
- ETag / Last-Modified conditional fetching.
- Per-host concurrency enforcement, jittered exponential backoff, and circuit breaker.
- Editorial review, story clustering, importance scoring, and Persian rewriting.
- Telegram and Eitaa adapters.
- Read-only feed endpoint and integration with the Khabarnam PWA.
- End-to-end tests against a configured D1 database.

## Safety gates

Do not activate a source until its URL and content format are verified. Do not publish automatically until editorial rules and review thresholds are implemented and tested.
