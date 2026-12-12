-- What the security team's decision of an approval weighed (Latet 0.18.0; ruling 21 of
-- notes/drift-and-minors-rulings.md; latet.ee.new_parts): the inputs of the requesters' rule an approval keeps so that
-- a renewal weighs the rule again as its decision did (whom each requester stood for, what the record of who met each
-- company field said of the part), kept apart from the approval's own data, so that the reads of the approvals, at
-- every refresh of every instance, never fetch them: the security team's Renew alone reads them, one approval at a
-- time. Sealed with the master key (purpose new-parts), bound to the approval's id; the approval's data, sealed too,
-- names them by the SHA-256 of their text, so that no other text is ever weighed for it. NULL for an approval that
-- keeps none (one made by 0.17.0 or earlier, or by no requesters' rule). A later write of the approval leaves it as it
-- is; the approval's row takes it when it goes.
ALTER TABLE ee_approved_parts ADD COLUMN weighed BYTEA;
