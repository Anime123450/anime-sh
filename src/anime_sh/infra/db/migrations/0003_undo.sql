-- What a deliberate change to one show replaced, so that it can be put back.
-- before_json holds that show's progress rows and favorite as they were.
CREATE TABLE IF NOT EXISTS undo (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    anilist_id       INTEGER NOT NULL,
    label            TEXT    NOT NULL,
    made_at          TEXT    NOT NULL,
    before_json      TEXT    NOT NULL,
    tracker_progress INTEGER
);
