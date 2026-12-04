-- Raw inputs exactly as received. Append-only; derived tables are rebuilt from here.
CREATE TABLE IF NOT EXISTS raw_events (
    id           INTEGER PRIMARY KEY,
    source       TEXT NOT NULL,      -- ukrainealarm_webhook | ukrainealarm_date_history | etryvoga_snapshot
    external_ts  TEXT,               -- event time (webhook createdAt, dateHistory day, eTryvoga statusAt)
    received_at  TEXT NOT NULL,
    body         TEXT NOT NULL,
    headers_json TEXT,
    sig_ok       INTEGER,
    body_hash    TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS raw_events_source_ts ON raw_events (source, external_ts, id);

-- Region id/slug -> place names used in the CSVs.
CREATE TABLE IF NOT EXISTS regions (
    source      TEXT NOT NULL,       -- ukrainealarm | etryvoga
    region_id   TEXT NOT NULL,
    region_type TEXT,
    parent_id   TEXT,
    name_uk     TEXT,
    name_en     TEXT,
    oblast      TEXT NOT NULL DEFAULT '',
    raion       TEXT NOT NULL DEFAULT '',
    hromada     TEXT NOT NULL DEFAULT '',
    level       TEXT,                -- oblast | raion | hromada | city
    PRIMARY KEY (source, region_id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id                 INTEGER PRIMARY KEY,
    dataset            TEXT NOT NULL,     -- ukrainealarm | etryvoga
    region_id          TEXT,
    oblast             TEXT NOT NULL DEFAULT '',
    raion              TEXT NOT NULL DEFAULT '',
    hromada            TEXT NOT NULL DEFAULT '',
    level              TEXT,
    alarm_type         TEXT NOT NULL DEFAULT 'AIR',
    started_at         TEXT NOT NULL,     -- 'YYYY-MM-DD HH:MM:SS+00:00'
    finished_at        TEXT,              -- NULL while active
    alert_level        TEXT,              -- yellow | red | NULL
    alert_level_source TEXT,              -- official | etryvoga | NULL
    naive              INTEGER NOT NULL DEFAULT 0,
    origin             TEXT NOT NULL,     -- csv_import | date_history | webhook | etryvoga_import | etryvoga_poll
    UNIQUE (dataset, oblast, raion, hromada, alarm_type, started_at)
);
CREATE INDEX IF NOT EXISTS alerts_export ON alerts (dataset, started_at);
CREATE INDEX IF NOT EXISTS alerts_origin ON alerts (origin);

-- Live per-region state for the event builders.
CREATE TABLE IF NOT EXISTS region_state (
    source        TEXT NOT NULL,
    region_id     TEXT NOT NULL,
    alarm_type    TEXT NOT NULL,
    active_json   TEXT NOT NULL DEFAULT '[]',
    open_alert_id INTEGER,
    updated_at    TEXT,
    PRIMARY KEY (source, region_id, alarm_type)
);

-- Every Yellow/Red (+reason) span inside an alert. The CSV only shows the summary level.
CREATE TABLE IF NOT EXISTS level_segments (
    id          INTEGER PRIMARY KEY,
    alert_id    INTEGER NOT NULL REFERENCES alerts (id) ON DELETE CASCADE,
    alert_level TEXT NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    started_at  TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS level_segments_alert ON level_segments (alert_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
