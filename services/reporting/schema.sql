CREATE TABLE synthetic_reports (
  submission_id TEXT PRIMARY KEY NOT NULL,
  report TEXT NOT NULL CHECK (json_valid(report)),
  expires_ms INTEGER NOT NULL
) STRICT;

CREATE INDEX synthetic_expiry ON synthetic_reports(expires_ms);
