-- An API key's own setting (latet.server.identities.Identities.check_every_unmask): every unmask of the key is checked,
-- as if it sent "check": true (latet.bridge.apps), so that an application written for Latet 0.17 (an n8n node of
-- version 1, latet-client 0.1.0) gets the loose restore and the places where a fake may be left without a change of
-- its own. False for every identity made before, and for a person, who has no applications API.
ALTER TABLE identities ADD COLUMN check_every_unmask BOOLEAN NOT NULL DEFAULT FALSE
    CHECK (NOT check_every_unmask OR kind = 'key');
