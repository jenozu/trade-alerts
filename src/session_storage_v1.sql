-- v1: authoritative append-only recording ledger. JSON is canonical UTF-8 BLOB.
CREATE TABLE sessions(
 session_id TEXT PRIMARY KEY, instrument BLOB NOT NULL, trading_date TEXT NOT NULL,
 opened_at TEXT NOT NULL, analysis_origin TEXT, dataset_id TEXT
);
CREATE TABLE snapshots(
 snapshot_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
 sequence INTEGER NOT NULL CHECK(sequence>0), as_of TEXT NOT NULL, published TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>=0), supersedes_id TEXT UNIQUE REFERENCES snapshots(snapshot_id),
 payload BLOB NOT NULL, digest TEXT NOT NULL, UNIQUE(session_id,sequence)
);
CREATE TABLE events(
 event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
 sequence INTEGER NOT NULL CHECK(sequence>0), kind TEXT NOT NULL, available TEXT NOT NULL,
 occurred TEXT NOT NULL, origin TEXT NOT NULL, snapshot_id TEXT REFERENCES snapshots(snapshot_id),
 related_event_id TEXT REFERENCES events(event_id), trade_id TEXT, payload BLOB NOT NULL,
 digest TEXT NOT NULL, UNIQUE(session_id,sequence)
);
CREATE INDEX events_visibility ON events(session_id,available,sequence);
CREATE INDEX events_trades ON events(session_id,kind,trade_id);
CREATE UNIQUE INDEX snapshot_publication ON events(snapshot_id) WHERE kind IN ('snapshot','revision');
CREATE TABLE candles(
 event_id TEXT PRIMARY KEY REFERENCES events(event_id), session_id TEXT NOT NULL REFERENCES sessions(session_id),
 timeframe TEXT NOT NULL, bar_open TEXT NOT NULL, completed INTEGER NOT NULL,
 receipt TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(session_id,digest)
);
CREATE INDEX candles_lookup ON candles(session_id,timeframe,bar_open);
CREATE TABLE fills(
 session_id TEXT NOT NULL REFERENCES sessions(session_id), kind TEXT NOT NULL,
 fill_id TEXT NOT NULL, event_id TEXT NOT NULL REFERENCES events(event_id),
 PRIMARY KEY(session_id,kind,fill_id)
);
CREATE TABLE bundle_extras(
 snapshot_id TEXT PRIMARY KEY REFERENCES snapshots(snapshot_id), payload BLOB NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE active_sessions(session_id TEXT PRIMARY KEY REFERENCES sessions(session_id));
CREATE TABLE gaps(
 gap_id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
 after_sequence INTEGER NOT NULL, last_known TEXT NOT NULL, detected TEXT NOT NULL,
 reason TEXT NOT NULL
);
CREATE TABLE session_ends(
 session_id TEXT PRIMARY KEY REFERENCES sessions(session_id),
 event_id TEXT NOT NULL REFERENCES events(event_id)
);
