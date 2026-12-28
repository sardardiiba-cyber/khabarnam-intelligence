# Khabarnam Intelligence

Independent ingestion and editorial-processing engine for the Khabarnam PWA.

This repository is separate from `sardardiiba-cyber/khabarnam`. It does not deploy or modify the PWA by itself.

## Initial status

The starter pipeline currently supports basic RSS/Atom collection and persistence to Cloudflare D1. All source entries are deliberately disabled and have empty URLs until verified feed endpoints are configured.

Not implemented yet: editorial/LLM processing, semantic clustering, Eitaa ingestion, Telegram webhook ingestion, publisher API integration, and production-grade conditional requests/backoff.

## Setup

1. Configure a Cloudflare D1 database using `schema/d1.sql`.
2. Add GitHub Actions repository secrets:
   - `CF_ACCOUNT_ID`
   - `CF_D1_DATABASE_ID`
   - `CF_D1_API_TOKEN` (D1 edit permission)
3. Add verified RSS/Atom URLs to `config/sources.json` and set only those sources to `"enabled": true`.
4. Run **Collect news** manually from the Actions tab to test before enabling scheduled collection.

The workflow runs every five minutes. GitHub scheduled workflows can be delayed, so this is not a real-time guarantee.

## Data handling

- Raw source content is retained in `raw_items`.
- Canonical URLs and content hashes are used for basic duplicate prevention.
- No source is activated by default.
- Never commit API tokens, bot tokens, cookies, or personal session credentials.
- Respect source terms, robots policies, rate limits, and applicable copyright rules.

## Scope

The engine is intended to prepare a stable, precomputed feed for the PWA. The PWA should not fan out requests to individual news sites or messaging services.
