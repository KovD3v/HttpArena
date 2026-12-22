-- Anonymous votes on the tier a framework entry belongs in - flagship, emerging or experimental,
-- its meta.json type - cast on the site's /tiers/ page (TierVotes.cs). One row per browser and
-- entry: voter_hash is the SHA-256 of the entry's name and a random token the browser keeps,
-- never the token itself, so the same browser cannot be followed from one entry to the next.
-- Nothing else about a voter is kept. framework is the entry's name in frameworks; publishes
-- leave this table alone, so a vote outlives a publish that drops its entry, and counts again
-- if the entry comes back.

CREATE TABLE tier_votes (
    framework   TEXT    NOT NULL,
    voter_hash  TEXT    NOT NULL,
    tier        TEXT    NOT NULL,
    cast_at     TEXT    NOT NULL,
    changed_at  TEXT    NOT NULL,
    PRIMARY KEY (framework, voter_hash)
);
