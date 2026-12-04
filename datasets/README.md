## 🚨 About Datasets

There are two sources of alerts: official
and unofficial (collected by volunteers from [eTryvoga](https://app.etryvoga.com) channel).

Both datasets will be updated daily. All times are in UTC.

### Official dataset

You may see `official_data_en.csv` (🇬🇧) and `official_data_uk.csv` (🇺🇦) files.
They're identical but in different language.

Official dataset contains information from 15th of March 2022 – it's the first day when siren record occurs.
Since December, 2025th there is mostly air raid alerts on raion (district) level ([see post in the media](https://texty.org.ua/fragments/116501/v-ukrayini-zaprovadzhuyetsya-novyj-pidxid-do-oholoshennya-povitryanyx-tryvoh-svyrydenko/)), before sirens were applied to the whole oblast (region). You may find them on [wikipedia](https://en.wikipedia.org/wiki/Raions_of_Ukraine).
On some .geojson files they're Subnational Administrative Boundaries (Admin 2: 139 Raion (District))

Until September 2026 the official data came from the [@air_alert_ua](https://t.me/air_alert_ua) channel, since then from the [ukrainealarm API](https://api.ukrainealarm.com) (the same system).
Two columns describe the alert level, Yellow or Red:

- `alert_level` – `red` if the alert reached Red at any point, otherwise `yellow`; empty when unknown (all alerts before September 2026).
- `alert_level_source` – `official` (from ukrainealarm) or `etryvoga` (September–October 2026: the official history has no levels there, so the level of the matching eTryvoga alert is used; it agreed with the official level in 99.4% of cases where both are known).

### Volunteer datasets

Data by volunteers are stored in `volunteer_data_uk.csv` (🇺🇦) and `volunteer_data_en.csv` (🇬🇧).

It contains more data (starts from 25th of February – second day of war!) and only on oblast (region) level.

Until 5 September 2026 it was parsed from the eTryvoga Telegram channel. If there were no messages about the end of a siren,
you may see it with `naive=True` and `finished_at = started_at + 30 minutes`.
Since then it comes from the eTryvoga API, which has real end times (`naive=False`), districts and alert levels:
an oblast is under alert while any of its districts is, and `alert_level` is `red` if any of them reached Red.

Thanks to [eTryvoga](https://app.etryvoga.com) for this data.

## ⚠️ Known gaps

Some alerts are missing while the data source changes from Telegram to the APIs. **TODO:** these gaps will be filled soon; this section will be removed then.

| Dataset | Missing (UTC) | Why | Fix |
|---|---|---|---|
| Official | 2026-08-29 04:55 – 2026-09-02 13:48 | the @air_alert_ua channel paused | backfill from the ukrainealarm alert history |
| Official | 2026-09-07 05:28 – 2026-11-01 17:20 | the channel stopped; the API data we have starts on 2026-11-01 | backfill from the ukrainealarm alert history, with levels from eTryvoga |
| Volunteer | 2026-12-03 – 2026-12-04 15:48 | between the one-time eTryvoga export and the start of live collection | import a newer eTryvoga export |

## 🤔 Good to Know

There are two permanent sirens:

1. In **Luhansk region** from April 4 at 04:45 PM (UTC+00) or April 4 at 07:45 PM (local time)
2. In **Crimea** from December 10 at 10:22 PM (UTC+00) or December 11 at 12:22 AM (local time)

They are not listed in datasets, so you may want to process them manually.
