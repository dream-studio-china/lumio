-- Disposable integrity experiment. Fixture IDs are integers for readability.
-- Run in a fresh connection. No permanent tables, fixtures, or functions.
BEGIN;
SET LOCAL search_path = pg_temp, pg_catalog;

CREATE TEMP TABLE videos (
    id int PRIMARY KEY,
    current_release_id int,
    generation bigint NOT NULL DEFAULT 0 CHECK (generation >= 0)
);
CREATE TEMP TABLE revisions (
    id int PRIMARY KEY,
    video_id int NOT NULL REFERENCES videos,
    revision_no int NOT NULL CHECK (revision_no > 0),
    UNIQUE (video_id, revision_no),
    UNIQUE (video_id, id)
);
CREATE TEMP TABLE asset_sets (
    id int PRIMARY KEY,
    video_id int NOT NULL,
    revision_id int NOT NULL,
    FOREIGN KEY (video_id, revision_id) REFERENCES revisions (video_id, id),
    UNIQUE (video_id, revision_id, id)
);
CREATE TEMP TABLE releases (
    id int PRIMARY KEY,
    video_id int NOT NULL,
    revision_id int NOT NULL,
    asset_set_id int NOT NULL,
    FOREIGN KEY (video_id, revision_id, asset_set_id)
      REFERENCES asset_sets (video_id, revision_id, id),
    UNIQUE (video_id, id)
);
ALTER TABLE videos ADD FOREIGN KEY (id, current_release_id)
    REFERENCES releases (video_id, id);

CREATE TEMP TABLE orders (id int PRIMARY KEY);
CREATE TEMP TABLE order_lines (
    id int PRIMARY KEY,
    order_id int NOT NULL REFERENCES orders,
    UNIQUE (order_id, id)
);
CREATE TEMP TABLE receipts (
    id int PRIMARY KEY,
    order_id int NOT NULL REFERENCES orders,
    merchant text NOT NULL,
    provider_receipt text NOT NULL,
    UNIQUE (merchant, provider_receipt),
    UNIQUE (order_id, id)
);
CREATE TEMP TABLE funding (
    order_id int PRIMARY KEY REFERENCES orders,
    receipt_id int NOT NULL UNIQUE,
    FOREIGN KEY (order_id, receipt_id) REFERENCES receipts (order_id, id)
);
CREATE TEMP TABLE fulfillments (
    id int PRIMARY KEY,
    order_id int NOT NULL REFERENCES funding (order_id),
    line_id int NOT NULL,
    effect text NOT NULL,
    FOREIGN KEY (order_id, line_id) REFERENCES order_lines (order_id, id),
    UNIQUE (line_id, effect)
);
CREATE TEMP TABLE points_accounts (
    account_id int PRIMARY KEY,
    balance bigint NOT NULL CHECK (balance >= 0)
);
CREATE TEMP TABLE ledger_entries (
    id int PRIMARY KEY,
    account_id int NOT NULL REFERENCES points_accounts,
    operation_key text NOT NULL,
    delta bigint NOT NULL CHECK (delta <> 0),
    UNIQUE (account_id, operation_key),
    UNIQUE (account_id, id)
);
CREATE TEMP TABLE credit_lots (
    id int PRIMARY KEY,
    account_id int NOT NULL,
    credit_entry_id int NOT NULL UNIQUE,
    remaining bigint NOT NULL CHECK (remaining >= 0),
    UNIQUE (account_id, id),
    FOREIGN KEY (account_id, credit_entry_id) REFERENCES ledger_entries (account_id, id)
);
CREATE TEMP TABLE lot_allocations (
    account_id int NOT NULL,
    debit_id int NOT NULL,
    lot_id int NOT NULL,
    units bigint NOT NULL CHECK (units > 0),
    PRIMARY KEY (debit_id, lot_id),
    FOREIGN KEY (account_id, debit_id) REFERENCES ledger_entries (account_id, id),
    FOREIGN KEY (account_id, lot_id) REFERENCES credit_lots (account_id, id)
);
CREATE TEMP TABLE grants (
    id int PRIMARY KEY,
    fulfillment_id int UNIQUE REFERENCES fulfillments,
    debit_id int UNIQUE REFERENCES ledger_entries,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz,
    CHECK (num_nonnulls(fulfillment_id, debit_id) = 1),
    CHECK (ends_at IS NULL OR ends_at > starts_at)
);
CREATE TEMP TABLE viewing_passes (
    grant_id int PRIMARY KEY REFERENCES grants,
    viewing_id int UNIQUE
);
CREATE TEMP TABLE settlement_items (
    batch_id int NOT NULL,
    assessment_id int PRIMARY KEY
);

-- An unexpected success or a different SQLSTATE fails the whole experiment.
CREATE FUNCTION pg_temp.must_reject(statement text, expected text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE statement;
    RAISE EXCEPTION 'Expected %, accepted %', expected, statement;
EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE <> expected THEN RAISE; END IF;
END;
$$;

INSERT INTO videos (id) VALUES (1),(2);
INSERT INTO revisions VALUES (10,1,1),(11,1,2),(20,2,1);
INSERT INTO asset_sets VALUES (100,1,10),(200,2,20);
INSERT INTO releases VALUES (101,1,10,100),(201,2,20,200);
UPDATE videos SET current_release_id = 101, generation = generation + 1
    WHERE id = 1 AND generation = 0;
SELECT pg_temp.must_reject('UPDATE videos SET current_release_id=201 WHERE id=1','23503');
SELECT pg_temp.must_reject('INSERT INTO releases VALUES (102,1,11,100)','23503');
SELECT pg_temp.must_reject('INSERT INTO revisions VALUES (12,1,2)','23505');
DO $$
BEGIN
    UPDATE videos SET current_release_id=NULL WHERE id=1 AND generation=0;
    IF FOUND OR (SELECT current_release_id FROM videos WHERE id=1) IS DISTINCT FROM 101
    THEN RAISE EXCEPTION 'Stale publication changed the pointer'; END IF;
END;
$$;

INSERT INTO orders VALUES (1),(2);
INSERT INTO order_lines VALUES (11,1),(22,2);
INSERT INTO receipts VALUES (1,1,'M','R1'),(2,1,'M','R2'),(3,2,'M','R3');
INSERT INTO funding VALUES (1,1);
INSERT INTO fulfillments VALUES (1,1,11,'grant');
SELECT pg_temp.must_reject($q$INSERT INTO receipts VALUES (4,1,'M','R1')$q$,'23505');
SELECT pg_temp.must_reject('INSERT INTO funding VALUES (1,2)','23505');
SELECT pg_temp.must_reject('INSERT INTO funding VALUES (2,2)','23503');
SELECT pg_temp.must_reject($q$INSERT INTO fulfillments VALUES (2,1,22,'grant')$q$,'23503');
SELECT pg_temp.must_reject($q$INSERT INTO fulfillments VALUES (3,1,11,'grant')$q$,'23505');

INSERT INTO points_accounts VALUES (1,10),(2,10);
INSERT INTO ledger_entries VALUES (1,1,'credit',10),(4,2,'credit',10);
INSERT INTO credit_lots VALUES (1,1,1,10),(2,2,4,10);
SELECT pg_temp.must_reject('UPDATE points_accounts SET balance=-1 WHERE account_id=1','23514');
DO $$
BEGIN
    BEGIN
        UPDATE points_accounts SET balance=0 WHERE account_id=1;
        INSERT INTO ledger_entries VALUES (2,1,'spend',-10);
        INSERT INTO grants VALUES (1,NULL,2,now(),now());
        RAISE EXCEPTION 'Invalid grant was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    IF (SELECT balance FROM points_accounts WHERE account_id=1) IS DISTINCT FROM 10
       OR EXISTS (SELECT FROM ledger_entries WHERE id=2)
    THEN RAISE EXCEPTION 'Partial debit survived rollback'; END IF;
END;
$$;
UPDATE points_accounts SET balance=0 WHERE account_id=1;
INSERT INTO ledger_entries VALUES (2,1,'spend',-10);
SELECT pg_temp.must_reject('INSERT INTO lot_allocations VALUES (1,2,2,10)','23503');
SELECT pg_temp.must_reject('INSERT INTO lot_allocations VALUES (2,2,2,10)','23503');
INSERT INTO lot_allocations VALUES (1,2,1,10);
UPDATE credit_lots SET remaining=0 WHERE id=1;
INSERT INTO grants VALUES (1,NULL,2,now(),NULL),(2,1,NULL,now(),NULL);
SELECT pg_temp.must_reject($q$INSERT INTO ledger_entries VALUES (3,1,'spend',-10)$q$,'23505');
SELECT pg_temp.must_reject('INSERT INTO grants VALUES (3,NULL,NULL,now(),NULL)','23514');
SELECT pg_temp.must_reject('INSERT INTO grants VALUES (3,NULL,2,now(),NULL)','23505');
INSERT INTO viewing_passes VALUES (1,NULL),(2,NULL);
UPDATE viewing_passes SET viewing_id=31 WHERE grant_id=1 AND viewing_id IS NULL;
DO $$
BEGIN
    UPDATE viewing_passes SET viewing_id=32 WHERE grant_id=1 AND viewing_id IS NULL;
    IF FOUND OR (SELECT viewing_id FROM viewing_passes WHERE grant_id=1) IS DISTINCT FROM 31
    THEN RAISE EXCEPTION 'Pass rebound'; END IF;
END;
$$;
SELECT pg_temp.must_reject('UPDATE viewing_passes SET viewing_id=31 WHERE grant_id=2','23505');
INSERT INTO settlement_items VALUES (1,42);
SELECT pg_temp.must_reject('INSERT INTO settlement_items VALUES (2,42)','23505');
SELECT 'PASS: publication, funding, fulfillment, points, pass binding, settlement' AS result;
ROLLBACK;
