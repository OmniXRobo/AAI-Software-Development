-- One file for each change of the database, applied once and in order. Never edit a file that was already released:
-- add the next number instead.
CREATE TABLE items (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_items_name ON items (name);
