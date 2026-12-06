-- Who met each company field, reopened (Latet Enterprise, 0.17.0, notes/company-met-record-design.md addendum A.4;
-- latet.ee.new_part_met): `latet server approvals reopen PERSON_OR_KEY` ends a requester's closed record (701's
-- ee_new_part_met_full) 25 hours later at the latest and writes the time of that reopen here, one row per requester,
-- so that from then both bounds of their record (701's rows and 702's field rows) count only the rows met at or after
-- it, under a hard cap of twice each bound whatever the reopens. A row says only that some requester's record was
-- reopened at some time: who is the keyed hash (purpose new-part-met) of the requester's id that ee_new_part_met's rows
-- hold, made with the first version of the master key, which every instance holds while the instances take a new one
-- (version names it); data, sealed with that version and bound to that hash and that version (so that it opens nowhere
-- else), holds the requester's id. What is in clear: a hash, a key version, a time; never a requester's id. A row counts
-- for 31 days after at, and is swept past them. The table refers to no identity, as 701's do: a key since deleted can
-- be reopened by its id.
CREATE TABLE ee_new_part_met_reopened (
    who BYTEA PRIMARY KEY CHECK (octet_length(who) = 32),
    version SMALLINT NOT NULL CHECK (version BETWEEN 1 AND 255),
    at TIMESTAMPTZ NOT NULL,
    data BYTEA NOT NULL
);
-- The hourly sweep of the reopens past the window.
CREATE INDEX ee_new_part_met_reopened_at ON ee_new_part_met_reopened (at);
