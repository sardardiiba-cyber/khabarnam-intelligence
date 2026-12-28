# Khabarnam Intelligence

Independent, extensible intake and editorial engine for the Khabarnam PWA.

This repository is separate from `sardardiiba-cyber/khabarnam`. It does not deploy or modify the PWA by itself.

## Source coverage: not limited to 18

The 18 publisher entries are only an initial approved seed set, not a maximum. The registry is designed to grow and currently has distinct intake classes:

- News agencies, newspapers, and news websites.
- News applications and aggregators, including Khabarfori, Akharin Khabar, and Bartarinha. Their own feeds and the original publishers they cite must be tracked separately to preserve provenance and avoid counting a repost as an original source.
- Messaging channels and accounts: Telegram, Eitaa, Rubika, Bale, and Virasti.
- User-managed topic collections, including cooking sources.
- Additional websites and channels can be registered as they are identified and approved.

The registry distinguishes approved seed publishers from publishers still awaiting verification. A source is not activated until its endpoint and lawful/reliable access method are verified. No BBC or BBC Persian content is permitted.

## Current implementation status

The starter pipeline currently supports basic RSS/Atom collection and persistence to Cloudflare D1. All entries remain disabled and have empty URLs until verified endpoints and access methods are configured.

Not implemented yet: HTML/API adapters for news apps, Telegram/Eitaa/Rubika/Bale/Virasti adapters, editorial/LLM processing, semantic clustering, robust retry/conditional requests, and publisher API integration.

## Setup

1. Configure a Cloudflare D1 database using `schema/d1.sql`.
2. Add GitHub Actions repository secrets:
   - `CF_ACCOUNT_ID`
   - `CF_D1_DATABASE_ID`
   - `CF_D1_API_TOKEN` (D1 edit permission)
3. Add verified endpoints to `config/sources.json` and enable only the sources whose access method has been tested.
4. Run **Collect news** manually from the Actions tab before enabling production collection.

The workflow runs every five minutes. GitHub scheduled workflows can be delayed, so this is not a real-time guarantee.

## Data handling

- Preserve original publisher attribution even when an item is discovered through an aggregator or messenger.
- Keep raw source content and retrieval metadata.
- Deduplicate copies without erasing distinct publisher references.
- Never commit API tokens, bot tokens, cookies, or personal session credentials.
- Respect source terms, robots policies, rate limits, and applicable copyright rules.

## Scope

The engine prepares a stable, precomputed feed for the PWA. The PWA should not fan out requests to individual news sites or messaging services.
