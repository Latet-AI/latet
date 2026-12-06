-- Who met each company field, past the bound of new parts (Latet Enterprise, 0.17.0, notes/company-met-record-design.md
-- addendum A.2; latet.ee.new_part_met): once a requester holds 1,024 live rows of ee_new_part_met, a new part they meet
-- writes or moves their row of its field here instead of closing their record, so that the record still keeps that they
-- met some value of that field. A row says only that some requester met some value of some field at some time: who and
-- field are the keyed hashes (purpose new-part-met) ee_new_part_met's rows hold, of the requester's id and of the
-- scope, destination and request profile the part was met for with the part's field, each made with the version of the
-- master key the row names; data, sealed with the master key and bound to both hashes and that version (so that it
-- opens nowhere else), holds the requester's id and, for an API key, the people who controlled it at any of its
-- meetings. What is in clear: hashes, a key version, times; never a value, a field's name, a place, a profile or a
-- requester's id. A row counts while last, the database's time of its last meeting, is within 31 days of the database's
-- time. A requester holds 1,024 live rows here at most: past that bound, their record closes (ee_new_part_met_full),
-- for the parts they meet by value only past the bound of ee_new_part_met too. The table refers to no identity, as
-- 701's do. Its name is that of 701's index of ee_new_part_met by field, which is renamed first: a table and an index
-- share one namespace.
ALTER INDEX ee_new_part_met_field RENAME TO ee_new_part_met_by_field;
CREATE TABLE ee_new_part_met_field (
    who BYTEA NOT NULL CHECK (octet_length(who) = 32),
    field BYTEA NOT NULL CHECK (octet_length(field) = 32),
    version SMALLINT NOT NULL CHECK (version BETWEEN 1 AND 255),
    last TIMESTAMPTZ NOT NULL,
    data BYTEA NOT NULL,
    PRIMARY KEY (who, field)
);
CREATE INDEX ee_new_part_met_field_field ON ee_new_part_met_field (field);
CREATE INDEX ee_new_part_met_field_who_last ON ee_new_part_met_field (who, last);
CREATE INDEX ee_new_part_met_field_last ON ee_new_part_met_field (last);  -- the hourly sweep of the rows past the window
