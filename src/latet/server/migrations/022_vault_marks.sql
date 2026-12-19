-- The marks of an identity's vault (Latet 0.19.0, notes/tool-numbers-design.md section 3: "The mark";
-- latet.server.vault.PgVaultStore): the entries whose value was given back to an agent, by their id alone, each with the
-- count of the transaction that marked it (counted), from the marks' own counter (change_counters, owner
-- `<identity>:marks`), moved last in that transaction and locked until it commits, so that another instance reads the
-- marks by that count (marks_since) and never misses one committed after a later one. A table of its own beside the
-- entries, not a column of theirs: a mark changes no entry, and moves no count of the vault's. A mark goes with its
-- entry (the foreign key), whichever instance forgets it. A reader of the database learns which entries of an identity
-- were given back, and when, in the order of the count: nothing of a value.
CREATE TABLE vault_marks (
    identity_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    counted BIGINT NOT NULL,        -- the marks' count of the transaction that marked it
    PRIMARY KEY (identity_id, entity_id),
    FOREIGN KEY (identity_id, entity_id) REFERENCES vault_entities (identity_id, id) ON DELETE CASCADE
);
-- The marks counted past what an instance read: what it reads (marks_since).
CREATE INDEX vault_marks_counted ON vault_marks (identity_id, counted);
