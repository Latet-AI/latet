-- What each identity's requests carried that Latet does not know yet (Latet 0.16.0, notes/unknown-values-design.md
-- sections 3 and 4; latet.server.space_parts): the cards that wait for someone to decide them, their parts' tallies,
-- the refused parts' records and the approved new parts. Each row is the identity's alone, sealed whole with its root
-- key (the client's text: a value, a member's name, an ID's example, the place it was met at), bound to its scope, its
-- id and the counter it was written at; what is in clear holds none of it: ids of Latet's own shape, counters, states,
-- times. new_part_card_counters keeps, sealed, the highest counter written for each row, so that a row written back
-- below it (a decided card, a revoked approval) is never read; a decided or dropped card's row goes, its counter row kept
-- 30 days. Every write moves the identity's counter of change_counters (owner '<id>:parts') in its transaction, which
-- the instances read with the database's clock before a request is judged. Everything goes with its identity.
CREATE TABLE new_part_cards (
    identity TEXT NOT NULL REFERENCES identities (id) ON DELETE CASCADE,
    card TEXT NOT NULL CHECK (card ~ '^c[0-9a-f]{10}$'),
    counter BIGINT NOT NULL CHECK (counter >= 1),
    -- a card's row lasts while it waits: decided or dropped, it goes
    state TEXT NOT NULL CHECK (state IN ('waiting')),
    data BYTEA NOT NULL,
    opened TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (identity, card)
);
CREATE INDEX new_part_cards_card ON new_part_cards (card);

CREATE TABLE new_part_card_counters (
    identity TEXT NOT NULL REFERENCES identities (id) ON DELETE CASCADE,
    -- a card's, a tally's, a refused part's or an approval's id
    id TEXT NOT NULL CHECK (id ~ '^[ctra][0-9a-f]{10}$'),
    counter BIGINT NOT NULL CHECK (counter >= 1),
    ended TIMESTAMPTZ,              -- when its card was decided or dropped, kept 30 days; NULL while its row lasts
    data BYTEA NOT NULL,            -- sealed: the counter and whether it ended
    PRIMARY KEY (identity, id)
);

CREATE TABLE new_part_tally (
    identity TEXT NOT NULL REFERENCES identities (id) ON DELETE CASCADE,
    tally TEXT NOT NULL CHECK (tally ~ '^t[0-9a-f]{10}$'),
    counter BIGINT NOT NULL CHECK (counter >= 1),
    data BYTEA NOT NULL,
    PRIMARY KEY (identity, tally)
);

CREATE TABLE refused_parts (
    identity TEXT NOT NULL REFERENCES identities (id) ON DELETE CASCADE,
    refused TEXT NOT NULL CHECK (refused ~ '^r[0-9a-f]{10}$'),
    counter BIGINT NOT NULL CHECK (counter >= 1),
    ends TIMESTAMPTZ NOT NULL,      -- 30 days after it was refused
    data BYTEA NOT NULL,
    PRIMARY KEY (identity, refused)
);

CREATE TABLE approved_parts (
    identity TEXT NOT NULL REFERENCES identities (id) ON DELETE CASCADE,
    approval TEXT NOT NULL CHECK (approval ~ '^a[0-9a-f]{10}$'),
    counter BIGINT NOT NULL CHECK (counter >= 1),
    state TEXT NOT NULL CHECK (state IN ('active', 'suspended', 'declared', 'revoked')),
    ends TIMESTAMPTZ NOT NULL,
    data BYTEA NOT NULL,
    PRIMARY KEY (identity, approval)
);
