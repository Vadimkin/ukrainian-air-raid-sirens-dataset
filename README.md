# Air Raid Datasets

[Russia invaded Ukraine](https://war.ukraine.ua) on February 24, 2022.
This repository contains datasets with information about
the air raid sirens in Ukraine by each region.


## Datasets
There are two sources of alerts: official
and unofficial (collected by volunteers from [eTryvoga](https://app.etryvoga.com) channel).

For additional information please look into [datasets/README.md](datasets/README.md) inside of datasets directory.


### How the datasets are updated

A small Flask server (`server/`) collects alerts; a GitHub Action fetches the CSV files from it over SSH and commits them here:

- official alerts from the [ukrainealarm API](https://api.ukrainealarm.com) (webhooks),
- volunteer alerts from the [eTryvoga](https://app.etryvoga.com) API (polled every 30 seconds).

To run it yourself:

```shell
python3 -m venv .venv
. .venv/bin/activate
pip install -r server/requirements.txt
cp .env.example .env   # fill in UKRAINEALARM_TOKEN, ETRYVOGA_BASE_URL and the other settings
flask --app server.app backfill import-csv   # load the existing datasets
flask --app server.app export --out datasets
waitress-serve --threads=8 --call server.app:create_app
```

How the sources behave and why the pipeline works this way: [docs/](docs/).

### Слава Україні! 🇺🇦
