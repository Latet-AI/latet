-- Who met each company field, kept 30 days (Latet Enterprise, 0.17.0, notes/company-met-record-design.md section 5;
-- latet.ee.new_part_met): for every request a server with the company's book held back, one row per requester and new
-- part, so that the requesters' rule (latet.ee.new_parts.may_approve) counts everyone who met a part in the last 30
-- days, whatever became of their card, and even where no card was opened. A row says only that some requester met some
-- part at some time: who, value and field are keyed hashes (purpose new-part-met) of the requester's id, of the scope,
-- destination and request profile the part was met for with the whole part, and of the same with the part's field,
-- each made with the version of the master key the row names; data, sealed with the master key and bound to those
-- three hashes and that version (so that it opens nowhere else), holds the requester's id and, for an API key, the
-- people who controlled it at any of its meetings. What is in clear: hashes, a key version, times; never a value, a
-- field's name, a place, a profile or a requester's id. A row counts while last, the database's time of its last
-- meeting, is within 31 days of the database's time. ee_new_part_met_full keeps, the same way, each requester whose
-- record is closed (past 1,024 live rows), who counts as having met every part while until is ahead. Neither table
-- refers to identities: the rows of a deleted API key must outlive it, so that whoever stood behind it still counts.
CREATE TABLE ee_new_part_met (
    who BYTEA NOT NULL CHECK (octet_length(who) = 32),
    value BYTEA NOT NULL CHECK (octet_length(value) = 32),
    field BYTEA NOT NULL CHECK (octet_length(field) = 32),
    version SMALLINT NOT NULL CHECK (version BETWEEN 1 AND 255),
    last TIMESTAMPTZ NOT NULL,
    data BYTEA NOT NULL,
    PRIMARY KEY (who, value)
);
CREATE INDEX ee_new_part_met_value ON ee_new_part_met (value);
CREATE INDEX ee_new_part_met_field ON ee_new_part_met (field);
CREATE INDEX ee_new_part_met_who_last ON ee_new_part_met (who, last);
CREATE INDEX ee_new_part_met_last ON ee_new_part_met (last);  -- the hourly sweep of the rows past the window
CREATE TABLE ee_new_part_met_full (
    who BYTEA PRIMARY KEY CHECK (octet_length(who) = 32),
    version SMALLINT NOT NULL CHECK (version BETWEEN 1 AND 255),
    until TIMESTAMPTZ NOT NULL,
    data BYTEA NOT NULL
);
