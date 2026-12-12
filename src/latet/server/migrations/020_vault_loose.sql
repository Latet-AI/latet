-- The loose keys of an identity's vault (Latet 0.18.0, notes/leftover-fakes-design.md section 1: "In a server's vault",
-- "Parts of a person's fake", "Forget retires loose keys too"; latet.server.vault.PgVaultStore): for an entry of a kind
-- people regroup (engine.loose.LOOSE_TYPES: a phone, an IBAN, a card, an id), the letters and digits of its fake and of
-- its value in order (`393475551234` for `+39 347 555 1234`), and a phone's national number; for a person, each word of
-- its fake of 3 letters or more, never its value's. Each row is a keyed hash, under a label of its own kind (a value's
-- key and a fake's are never one hash), with its print (latet.server.prints: a key's four keyed fingerprints, of which
-- the row keeps its kind's; a word of a person's fake one of its own) and the change count of the transaction that wrote
-- it last (counted), as the word rows have theirs (migration 013), by which each instance's index of prints holds them
-- and catches up (the revision of 2026-12-09, item 4c). A fake key's row holds the keyed hash of its value's key as well
-- (value_key), so that two entries of one value in two layouts read as one value. A fake that leaves its entry (its
-- value forgotten, or the fake given anew) keeps its keys, of no entry (retired-full, retired-national, under its fake
-- row's hash and print), as long as the vault, as vault_strings keeps its string retired (migration 012): no new fake
-- takes them, and a regrouped one is never restored to the value that took the number later. An entry with no key (a
-- person whose fake has no such word, `Li Wu`; an entry that does not open) has one row of the kind fake-part whose hash
-- and print no word gives, so that every entry of those kinds has a row once its keys are made. version:
-- engine.loose.LOOSE_VERSION; an entry kept before (or with the keys of an older version) gets its rows once, in the
-- background (backfill_loose), when a count says some are missing (loose_complete). A reader of the database learns
-- which entries of one identity share a key or a part of a fake, and how many each has, nothing of a value. Every row
-- has its print (NOT NULL): an index that holds the prints of every row of its snapshot misses no row.
CREATE TABLE vault_loose (
    identity_id TEXT NOT NULL REFERENCES identities (id) ON DELETE CASCADE,
    entity_id TEXT,                 -- NULL: a retired fake's key
    kind TEXT NOT NULL CHECK (kind IN ('fake-full', 'fake-national', 'value-full', 'value-national', 'fake-part',
                                       'retired-full', 'retired-national')),
    key BYTEA NOT NULL,             -- keyed hash, under the label of its kind (a retired key under its fake kind's)
    value_key BYTEA,                -- a fake key's row: the keyed hash of its entry's value-full key
    version SMALLINT NOT NULL,
    print BIGINT NOT NULL,          -- its kind's print of its key (a retired key its fake kind's), or its word's
    counted BIGINT,                 -- the change count of the transaction that wrote it last
    CHECK ((kind LIKE 'retired-%') = (entity_id IS NULL)),
    FOREIGN KEY (identity_id, entity_id) REFERENCES vault_entities (identity_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX vault_loose_row ON vault_loose (identity_id, COALESCE(entity_id, ''), kind, key);
CREATE INDEX vault_loose_key ON vault_loose (identity_id, key);
-- An entry's rows, by its id: what its foreign key deletes with it (each forgotten entry would otherwise read the whole
-- table), a forget retires and the backfill looks for; with their version, so that the count of the entries with rows
-- (loose_complete) reads this index alone.
CREATE INDEX vault_loose_entity ON vault_loose (identity_id, entity_id, version) WHERE entity_id IS NOT NULL;
-- The rows stamped past an index's watermark, as vault_words_counted finds the word rows: what a catch-up reads.
CREATE INDEX vault_loose_counted ON vault_loose (identity_id, counted) WHERE counted IS NOT NULL;
-- The entries of a vault by their type: the count of those of a loose kind or persons (loose_complete) goes through
-- this index, never a walk of the vault's sealed rows, whatever its size.
CREATE INDEX vault_entities_type ON vault_entities (identity_id, etype);
