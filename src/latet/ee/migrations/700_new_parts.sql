-- One approval for every person (Latet Enterprise, 0.16.0, notes/unknown-values-design.md section 4; latet.ee.new_parts):
-- the company's cards of what requests carry that Latet does not know yet, their parts' tallies, the refused parts'
-- records and the company's approved new parts, which its security team decides for every person and API key (and,
-- for a destination of a person's own, for that person alone: their rows say whose own they are). Each row is sealed
-- whole with the master key (purpose new-parts: it holds the client's text, a value, a member's name, an ID's example,
-- the place it was met at), bound to its id and the counter it was written at; what is in clear holds none of it: ids
-- of Latet's own shape, counters, states, times, and whose own a row is (an identity's id, which takes the row with
-- it; none for the company's). ee_new_part_counters keeps, sealed, the highest counter written for each row, so that a
-- row written back below it (a decided card, a revoked approval) is never read; a decided or dropped card's row goes,
-- its counter row kept 30 days. Every write takes ee_new_parts_state's one row FOR UPDATE first and moves its version,
-- which the instances read with the database's clock before a request is judged.
CREATE TABLE ee_new_parts_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version BIGINT NOT NULL
);
INSERT INTO ee_new_parts_state (id, version) VALUES (1, 0);

CREATE TABLE ee_new_part_cards (
    card TEXT PRIMARY KEY CHECK (card ~ '^c[0-9a-f]{10}$'),
    owner TEXT REFERENCES identities (id) ON DELETE CASCADE,
    counter BIGINT NOT NULL CHECK (counter >= 1),
    -- a card's row lasts while it waits: decided or dropped, it goes
    state TEXT NOT NULL CHECK (state IN ('waiting')),
    data BYTEA NOT NULL,
    opened TIMESTAMPTZ NOT NULL
);

CREATE TABLE ee_new_part_counters (
    -- a card's, a tally's, a refused part's or an approval's id
    id TEXT PRIMARY KEY CHECK (id ~ '^[ctra][0-9a-f]{10}$'),
    owner TEXT REFERENCES identities (id) ON DELETE CASCADE,
    counter BIGINT NOT NULL CHECK (counter >= 1),
    ended TIMESTAMPTZ,              -- when its card was decided or dropped, kept 30 days; NULL while its row lasts
    data BYTEA NOT NULL             -- sealed: the counter and whether it ended
);

CREATE TABLE ee_new_part_tally (
    tally TEXT PRIMARY KEY CHECK (tally ~ '^t[0-9a-f]{10}$'),
    owner TEXT REFERENCES identities (id) ON DELETE CASCADE,
    counter BIGINT NOT NULL CHECK (counter >= 1),
    data BYTEA NOT NULL
);

CREATE TABLE ee_refused_parts (
    refused TEXT PRIMARY KEY CHECK (refused ~ '^r[0-9a-f]{10}$'),
    owner TEXT REFERENCES identities (id) ON DELETE CASCADE,
    counter BIGINT NOT NULL CHECK (counter >= 1),
    ends TIMESTAMPTZ NOT NULL,      -- 30 days after it was refused
    data BYTEA NOT NULL
);

CREATE TABLE ee_approved_parts (
    approval TEXT PRIMARY KEY CHECK (approval ~ '^a[0-9a-f]{10}$'),
    owner TEXT REFERENCES identities (id) ON DELETE CASCADE,
    counter BIGINT NOT NULL CHECK (counter >= 1),
    state TEXT NOT NULL CHECK (state IN ('active', 'suspended', 'declared', 'revoked')),
    ends TIMESTAMPTZ NOT NULL,
    data BYTEA NOT NULL
);
