# Air Raid Datasets

[Russia invaded Ukraine](https://war.ukraine.ua) on February 24, 2022.
This repository contains datasets with information about
the air raid sirens in Ukraine by each region.

## Datasets at a glance

| File | Source | From | Places |
|---|---|---|---|
| [`official_data_en.csv`](datasets/official_data_en.csv) / [`official_data_uk.csv`](datasets/official_data_uk.csv) | the official alert system ([ukrainealarm](https://api.ukrainealarm.com)) | 2022-03-15 | oblast, raion and hromada |
| [`volunteer_data_en.csv`](datasets/volunteer_data_en.csv) / [`volunteer_data_uk.csv`](datasets/volunteer_data_uk.csv) | volunteers of [eTryvoga](https://app.etryvoga.com) | 2022-02-25 | oblast |

- `_en` and `_uk` files have the same rows, with place names in English (transliterated) or Ukrainian.
- All times are UTC.
- Updated every day at 00:30 UTC.

More about each dataset: [datasets/README.md](datasets/README.md).

## Download

Direct links, for `pandas.read_csv`, R, Excel or `curl`:

- https://raw.githubusercontent.com/Vadimkin/ukrainian-air-raid-sirens-dataset/main/datasets/official_data_en.csv
- https://raw.githubusercontent.com/Vadimkin/ukrainian-air-raid-sirens-dataset/main/datasets/official_data_uk.csv
- https://raw.githubusercontent.com/Vadimkin/ukrainian-air-raid-sirens-dataset/main/datasets/volunteer_data_en.csv
- https://raw.githubusercontent.com/Vadimkin/ukrainian-air-raid-sirens-dataset/main/datasets/volunteer_data_uk.csv

## Who uses the data

<table>
  <tr>
    <td width="33%" valign="top">
      <a href="https://www.nytimes.com/interactive/2022/05/03/opinion/ukraine-air-raid-sirens.html#g-calendar-box"><img src="https://static01.nyt.com/images/2022/05/03/autossell/cinema_still/cinema_still-facebookJumbo.jpg" alt="The New York Times" width="100%"></a><br>
      <b>The New York Times</b><br>The Piercing Sound of Ukraine's New Reality
    </td>
    <td width="33%" valign="top">
      <a href="https://english.elpais.com/international/2023-02-23/after-a-year-of-war-air-raid-sirens-have-sounded-more-than-15000-times-in-ukraine.html"><img src="https://imagenes.elpais.com/resizer/v2/EHFW6HABMJH5VIXEGRPXSJ62FE.png?auth=039bf7b8382a2a8c5564879b26ec6698c4710ce2a1ba8b6357c564d5d506c2a8&width=1200" alt="El País" width="100%"></a><br>
      <b>El País</b><br>After a year of war, air raid sirens have sounded more than 15,000 times in Ukraine
    </td>
    <td width="33%" valign="top">
      <a href="https://texty.org.ua/fragments/113579/kilkist-ta-chas-tryvoh-zrostayut-infohrafika/"><img src="https://texty.org.ua/media/images/alerts2023-24.width-1600.webp" alt="Texty.org.ua" width="100%"></a><br>
      <b>Texty.org.ua</b><br>Air raid alerts in 2023–2024
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <a href="https://fedir.gontsa.com/maps/30dmc-2026-11/"><img src="https://fedir.gontsa.com/images/maps/2026-11.webp" alt="Fedir Gontsa" width="100%"></a><br>
      <b>Fedir Gontsa</b><br>30 Day Map Challenge, day 11: Senses: Sound
    </td>
    <td width="33%" valign="top">
      <a href="https://mariuscomper.uk/noaptea-de-la-dunare/"><img src="https://mariuscomper.uk/noaptea-de-la-dunare/assets/img/social-ro.jpg?v=a4336aa5bc" alt="Marius Comper" width="100%"></a><br>
      <b>Marius Comper</b><br>Drones on the Danube, 2023–2026 (in Romanian)
    </td>
    <td width="33%"></td>
  </tr>
</table>

Papers:

- [Predictive Analytics of Air Alerts in the Russian-Ukrainian War](https://www.researchgate.net/publication/386094026_Predictive_Analytics_of_Air_Alerts_in_the_Russian-Ukrainian_War)
- [A Per-Region Precision-Constrained Calibration Framework for Rare Critical Event Prediction in Spatially Heterogeneous Environments](https://www.researchgate.net/publication/410674866_A_Per-Region_Precision-Constrained_Calibration_Framework_for_Rare_Critical_Event_Prediction_in_Spatially_Heterogeneous_Environments)
- [Sleepless Nights, Safer Roads? Night-time Air Alerts and Behavioural Risk Avoidance](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6965898)
- [Ukraine: Firms through the War 2.0](https://documents1.worldbank.org/curated/en/099061924125589588/pdf/P177312124626806b1aa081021aad774db2.pdf) (World Bank)
- [Analysis of the Blood Donation Sector in the Context of War](https://er.ucu.edu.ua/server/api/core/bitstreams/749e5d64-149f-424b-8a87-26a63bde23ab/content) (Ukrainian Catholic University)

Have you seen the data used somewhere else, or used it yourself? I'd love to know: [datasets@vadymklymenko.com](mailto:datasets@vadymklymenko.com) 💛

## Quick start

Hours under alert per oblast in 2024:

```python
import pandas as pd

url = "https://raw.githubusercontent.com/Vadimkin/ukrainian-air-raid-sirens-dataset/main/datasets/official_data_en.csv"
df = pd.read_csv(url, parse_dates=["started_at", "finished_at"], low_memory=False)

# oblast-wide alerts only: raion and hromada alerts of the same oblast overlap
oblast = df[(df["level"] == "oblast") & (df["started_at"].dt.year == 2024)]
hours = (oblast["finished_at"] - oblast["started_at"]).dt.total_seconds() / 3600
print(hours.groupby(oblast["oblast"]).sum().sort_values(ascending=False).round().head())
```

## Columns

Official (`official_data_*.csv`):

| Column | Meaning |
|---|---|
| `oblast`, `raion`, `hromada` | the place; `raion` and `hromada` are empty for an oblast-wide alert |
| `level` | `oblast`, `raion` or `hromada`: which of the three the alert was for |
| `started_at`, `finished_at` | UTC, `YYYY-MM-DD HH:MM:SS+00:00` |
| `source` | always `official` |
| `alert_level` | `red` if the alert reached Red, otherwise `yellow`; empty before September 2026 |
| `alert_level_source` | `official`, or `etryvoga` where the level was taken from the volunteer data |

Volunteer (`volunteer_data_*.csv`):

| Column | Meaning |
|---|---|
| `region` | oblast (or Kyiv city) |
| `started_at`, `finished_at` | UTC |
| `naive` | `True` if the end was not announced and was set to start + 30 minutes (Telegram era only) |
| `alert_level` | `red` or `yellow`, from September 2026 |

## Good to know

- **Permanent alerts are not included:** Luhansk oblast (since 2022-04-04) and Crimea (since 2022-12-10). See [datasets/README.md](datasets/README.md#-good-to-know) to add them yourself.
- **Raion-level alerts since December 2025.** Most alerts are announced per raion now, so one oblast can have several overlapping rows.
- **New sources since September 2026.** Until then both datasets were parsed from Telegram channels; now they come from the ukrainealarm and eTryvoga APIs, and Yellow/Red levels were added. Why: [docs/decisions.md](docs/decisions.md).
- **Known gaps** around the switch, to be filled soon: [datasets/README.md](datasets/README.md).

## Sources and thanks

- Official alerts: [ukrainealarm](https://api.ukrainealarm.com), before September 2026 the [@air_alert_ua](https://t.me/air_alert_ua) channel.
- Volunteer alerts: [eTryvoga](https://app.etryvoga.com).

## How it's built

A small server collects the alerts and a GitHub Action publishes them here every day: [server/README.md](server/README.md).

## License

[MIT](LICENSE). If you use the data in a publication, please link to this repository.

### Слава Україні! 🇺🇦
