# Khabarnam source catalog

This is an open-ended registry. The current entries are not a cap on future sources.
Publisher, news-site, news-app, aggregator, and topic-source discovery is intended to be broad and is not limited to the initial examples below. New eligible Iran-based sources can be added after endpoint/access and location verification.

Messenger policy is intentionally different: platform names below are adapter capabilities only. No channel/group is discovered, selected, or collected automatically. Only a channel explicitly supplied/selected by the user may be registered for collection.

## Publisher and news-site sources (18 user-approved entries)

- روزنامه کیهان
- مشرق
- فرهیختگان
- جوان
- خراسان
- فارس
- تسنیم
- جهان‌نیوز
- شرق
- اعتماد
- سازندگی
- آرمان
- روزنامه ایران
- خبرگزاری دانشجو
- صداوسیما
- باشگاه خبرنگاران جوان
- خبرفوری
- آخرین خبر

## News apps / aggregators

- خبرفوری
- آخرین خبر
- برترین‌ها

These are kept separate from publisher entries. When an aggregator republishes an article, the discovery source and original publisher should both be recorded where available.

## User-specified Eitaa channels

- ایران بیدار — https://eitaa.com/irane_bidar
- بیداری ملت — https://eitaa.com/bidariymelat

The public channel pages are reachable and show post entries. Automated HTML extraction is still experimental and must pass a live collector test before activation.

## Other messenger platforms

- Telegram
- Rubika
- Bale
- Virasti

Telegram has an optional webhook adapter in this repository. A bot must be added to each user-selected channel it is expected to read. Other platforms remain adapter capabilities to be implemented after their access methods are verified. Listing a platform does not authorize collection from any channel.

## Topic collections

- Cooking / آشپزی — collection registered; individual sources are not yet specified.

## Exclusions and geographic scope

Only news publishers, websites, channels, and news feeds based in Iran are eligible. All Persian-language news media based outside Iran are prohibited, regardless of editorial position or platform. BBC Persian, Iran International, Manoto, Voice of America Persian, and all other Persian-language news outlets and channels based outside Iran must not be searched for, recommended, registered, fetched, or activated.

## Activation policy

A source must have a verified endpoint, permitted access method, and verified Iran-based status before activation. Runtime collection fails closed unless an enabled source explicitly carries country_code=IR and country_verified=true. Messenger channels additionally require user_selected=true; messenger-platform entries are never collected. The collector must not infer a feed URL from a homepage. Unverified entries remain disabled. The registry can accept more Iran-based publishers, app sources, public channels, feeds, or topic collections without a fixed count limit.
