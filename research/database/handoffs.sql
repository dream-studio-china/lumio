-- TASK-27. Reduced PostgreSQL fixtures with integer IDs and synthetic timestamps.
-- Run in a dedicated connection. No real identities, credentials or money.
BEGIN;
SET LOCAL search_path = pg_temp, pg_catalog;
SET LOCAL timezone = 'UTC';

CREATE FUNCTION pg_temp.reject(command text, expected text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE command;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE = expected THEN RETURN; END IF;
        RAISE;
    END;
    RAISE EXCEPTION 'Expected rejection %', expected;
END;
$$;

CREATE TEMP TABLE accounts (
    id integer PRIMARY KEY,
    session_generation bigint NOT NULL DEFAULT 1 CHECK (session_generation > 0)
);
INSERT INTO accounts(id) VALUES (1),(2);
CREATE TEMP TABLE identity_challenges (
    id integer PRIMARY KEY,
    context_ref integer NOT NULL,
    account_id integer REFERENCES accounts,
    purpose text NOT NULL CHECK (purpose IN ('register','signin','recover')),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK (consumed_at IS NULL OR consumed_at < expires_at)
);
CREATE TEMP TABLE account_sessions (
    id integer PRIMARY KEY,
    account_id integer NOT NULL REFERENCES accounts,
    generation bigint NOT NULL CHECK (generation > 0),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE INDEX ix20 ON identity_challenges(expires_at,id) WHERE consumed_at IS NULL;
CREATE INDEX ix21 ON account_sessions(account_id,generation,id) WHERE revoked_at IS NULL;
INSERT INTO identity_challenges VALUES (1,71,1,'recover','2026-12-13',NULL);
INSERT INTO account_sessions VALUES (1,1,1,'2026-12-14',NULL),(2,2,1,'2026-12-14',NULL);
-- Assumes proof already checked. The caller holds the affected account lock first.
CREATE FUNCTION pg_temp.consume(ctx integer, intent text, at_time timestamptz)
RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    UPDATE identity_challenges SET consumed_at=at_time
    WHERE id=1 AND account_id=1 AND context_ref=ctx AND purpose=intent
      AND consumed_at IS NULL AND expires_at>at_time;
    RETURN FOUND;
END;
$$;
DO $$
BEGIN
    PERFORM FROM accounts WHERE id=1 FOR UPDATE;
    IF pg_temp.consume(72,'recover','2026-12-12') OR pg_temp.consume(71,'signin','2026-12-12')
       OR pg_temp.consume(71,'recover','2026-12-13') THEN
        RAISE EXCEPTION 'Wrong context, purpose or deadline accepted';
    END IF;
    IF NOT pg_temp.consume(71,'recover','2026-12-12') THEN RAISE EXCEPTION 'Recovery failed'; END IF;
    UPDATE accounts SET session_generation=session_generation+1 WHERE id=1;
    IF pg_temp.consume(71,'recover','2026-12-12') THEN RAISE EXCEPTION 'Proof reused'; END IF;
    IF (SELECT array_agg(s.id) FROM account_sessions s JOIN accounts a ON a.id=s.account_id
        WHERE s.generation=a.session_generation AND s.revoked_at IS NULL AND s.expires_at>'2026-12-12')
        IS DISTINCT FROM ARRAY[2] THEN RAISE EXCEPTION 'Session isolation failed'; END IF;
END;
$$;

CREATE TEMP TABLE submissions (
    id integer PRIMARY KEY, actor_id integer NOT NULL REFERENCES accounts
);
CREATE TEMP TABLE submission_drafts (
    submission_id integer PRIMARY KEY REFERENCES submissions,
    version bigint NOT NULL CHECK (version > 0), title text NOT NULL
);
CREATE TEMP TABLE upload_reservations (
    id integer PRIMARY KEY, submission_id integer NOT NULL REFERENCES submissions,
    version bigint NOT NULL CHECK (version > 0),
    state text NOT NULL CHECK (state IN ('reserved','verifying','verified','expired','rejected')),
    expires_at timestamptz NOT NULL,
    expected_bytes bigint NOT NULL CHECK (expected_bytes > 0),
    expected_digest text NOT NULL,
    UNIQUE (submission_id,id)
);
CREATE INDEX ix22 ON upload_reservations(expires_at,id) WHERE state='verifying';
CREATE TEMP TABLE sources (
    id integer PRIMARY KEY, submission_id integer NOT NULL,
    reservation_id integer NOT NULL UNIQUE, object_version text NOT NULL,
    FOREIGN KEY (submission_id,reservation_id) REFERENCES upload_reservations(submission_id,id),
    UNIQUE (submission_id,id)
);
CREATE TEMP TABLE revisions (
    id integer PRIMARY KEY, submission_id integer NOT NULL, source_id integer NOT NULL,
    draft_version bigint NOT NULL CHECK (draft_version>0),
    UNIQUE (submission_id,draft_version),
    FOREIGN KEY (submission_id,source_id) REFERENCES sources(submission_id,id)
);
INSERT INTO submissions VALUES (1,1),(2,2);
INSERT INTO submission_drafts VALUES (1,1,'Draft');
INSERT INTO upload_reservations VALUES (7,1,1,'reserved','2026-12-13',42,'digest');
UPDATE submission_drafts SET title='Edited',version=version+1 WHERE submission_id=1 AND version=1;
UPDATE upload_reservations SET state='verifying',version=version+1
WHERE id=7 AND state='reserved' AND version=1 AND expires_at>'2026-12-12';

-- A verified storage observation is a trusted input, never a client assertion.
CREATE FUNCTION pg_temp.verify_upload(observed bigint, digest text, at_time timestamptz)
RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    UPDATE upload_reservations SET state='verified',version=version+1
    WHERE id=7 AND submission_id=1 AND state='verifying' AND version=2
      AND expected_bytes=observed AND expected_digest=digest AND expires_at>at_time;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO sources VALUES (10,1,7,'object-v1');
    RETURN true;
END;
$$;
SELECT pg_temp.reject($q$INSERT INTO sources VALUES (11,2,7,'other')$q$,'23503');
DO $$
BEGIN
    IF pg_temp.verify_upload(41,'digest','2026-12-12') OR pg_temp.verify_upload(42,'other','2026-12-12')
       OR pg_temp.verify_upload(42,'digest','2026-12-13') THEN RAISE EXCEPTION 'Invalid source'; END IF;
    IF NOT pg_temp.verify_upload(42,'digest','2026-12-12') THEN RAISE EXCEPTION 'Verification failed'; END IF;
    IF pg_temp.verify_upload(42,'digest','2026-12-12') THEN RAISE EXCEPTION 'Duplicate verification'; END IF;
END;
$$;
SELECT pg_temp.reject($q$INSERT INTO sources VALUES (11,1,7,'other')$q$,'23505');
SELECT pg_temp.reject('INSERT INTO revisions VALUES (1,2,10,2)','23503');
INSERT INTO revisions SELECT 1,submission_id,10,version FROM submission_drafts WHERE submission_id=1 AND version=2;
SELECT pg_temp.reject('INSERT INTO revisions VALUES (2,1,10,2)','23505');

CREATE TEMP TABLE quotes (
    id integer PRIMARY KEY, account_id integer NOT NULL REFERENCES accounts,
    confirmation_id integer NOT NULL UNIQUE, offer_version_id integer NOT NULL,
    tender text NOT NULL CHECK (tender IN ('cash','points')),
    units bigint NOT NULL CHECK (units>=0), currency text,
    expires_at timestamptz NOT NULL,
    CHECK ((tender='cash' AND currency IS NOT NULL AND currency ~ '^[A-Z]{3}$')
        OR (tender='points' AND currency IS NULL AND units>0)),
    UNIQUE (account_id,id,tender)
);
CREATE TEMP TABLE orders (
    id integer PRIMARY KEY, account_id integer NOT NULL, quote_id integer NOT NULL UNIQUE,
    tender text NOT NULL DEFAULT 'cash' CHECK (tender='cash'),
    FOREIGN KEY (account_id,quote_id,tender) REFERENCES quotes(account_id,id,tender)
);
CREATE TEMP TABLE points_accounts (
    account_id integer PRIMARY KEY REFERENCES accounts, balance bigint NOT NULL CHECK (balance>=0)
);
CREATE TEMP TABLE ledger_entries (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id integer NOT NULL, quote_id integer NOT NULL UNIQUE,
    tender text NOT NULL DEFAULT 'points' CHECK (tender='points'),
    operation_key integer NOT NULL, delta bigint NOT NULL CHECK (delta<0),
    UNIQUE (account_id,operation_key), UNIQUE (account_id,id),
    FOREIGN KEY (account_id,quote_id,tender) REFERENCES quotes(account_id,id,tender)
);
-- Reduced command results for points.spend. Alias keys bind to the original debit.
CREATE TEMP TABLE command_results (
    account_id integer NOT NULL, operation_key integer NOT NULL, debit_id integer NOT NULL,
    PRIMARY KEY (account_id,operation_key),
    FOREIGN KEY (account_id,debit_id) REFERENCES ledger_entries(account_id,id)
);
CREATE TEMP TABLE grants (
    account_id integer NOT NULL, debit_id integer PRIMARY KEY,
    FOREIGN KEY (account_id,debit_id) REFERENCES ledger_entries(account_id,id)
);
CREATE TEMP TABLE outbox (debit_id integer PRIMARY KEY REFERENCES grants(debit_id));
INSERT INTO quotes VALUES
    (1,1,101,8,'cash',299,'USD','2026-12-13'),
    (2,1,102,9,'points',30,NULL,'2026-12-13'),
    (3,1,103,10,'points',31,NULL,'2026-12-13');
SELECT pg_temp.reject($q$INSERT INTO quotes VALUES (4,1,104,8,'cash',299,NULL,'2026-12-13')$q$,'23514');
SELECT pg_temp.reject($q$INSERT INTO quotes VALUES (4,1,104,8,'points',30,'USD','2026-12-13')$q$,'23514');
SELECT pg_temp.reject($q$INSERT INTO quotes VALUES (4,1,101,8,'cash',299,'USD','2026-12-13')$q$,'23505');
SELECT pg_temp.reject('INSERT INTO orders VALUES (1,2,1)','23503');
SELECT pg_temp.reject('INSERT INTO orders VALUES (1,1,2)','23503');
-- Price and currency checks require a trusted quote read in addition to FKs.
CREATE FUNCTION pg_temp.prepare_order(expected bigint, unit text, at_time timestamptz)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE existing integer;
BEGIN
    PERFORM FROM accounts WHERE id=1 FOR UPDATE;
    PERFORM FROM quotes WHERE id=1 AND account_id=1 AND tender='cash'
        AND currency=unit AND units=expected FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Total mismatch' USING ERRCODE='P1001'; END IF;
    SELECT id INTO existing FROM orders WHERE quote_id=1;
    IF FOUND THEN RETURN existing; END IF;
    IF (SELECT expires_at FROM quotes WHERE id=1)<=at_time THEN
        RAISE EXCEPTION 'Expired quote' USING ERRCODE='P1003';
    END IF;
    INSERT INTO orders VALUES (1,1,1);
    RETURN 1;
END;
$$;
SELECT pg_temp.reject($q$SELECT pg_temp.prepare_order(298,'USD','2026-12-12')$q$,'P1001');
SELECT pg_temp.reject($q$SELECT pg_temp.prepare_order(299,'EUR','2026-12-12')$q$,'P1001');
SELECT pg_temp.reject($q$SELECT pg_temp.prepare_order(299,'USD','2026-12-13')$q$,'P1003');
DO $$
BEGIN
    IF pg_temp.prepare_order(299,'USD','2026-12-12') IS DISTINCT FROM 1
    THEN RAISE EXCEPTION 'Order creation failed'; END IF;
    IF pg_temp.prepare_order(299,'USD','2026-12-14') IS DISTINCT FROM 1
    THEN RAISE EXCEPTION 'Order retry failed'; END IF;
END;
$$;
SELECT pg_temp.reject('INSERT INTO orders VALUES (2,1,1)','23505');
SELECT pg_temp.reject('INSERT INTO ledger_entries(account_id,quote_id,operation_key,delta) VALUES (1,1,9,-1)','23503');
INSERT INTO points_accounts VALUES (1,30);
-- Single-lot purchase model. Use one lock order even on retries.
CREATE TEMP TABLE credit_lots (
    account_id integer PRIMARY KEY REFERENCES points_accounts,
    remaining bigint NOT NULL CHECK (remaining>=0)
);
CREATE TEMP TABLE lot_allocations (
    account_id integer NOT NULL REFERENCES credit_lots, debit_id integer PRIMARY KEY,
    units bigint NOT NULL CHECK (units>0),
    FOREIGN KEY (account_id,debit_id) REFERENCES ledger_entries(account_id,id)
);
INSERT INTO credit_lots VALUES (1,30);
CREATE FUNCTION pg_temp.spend(qid integer, confirmation integer, op integer, price bigint,
                              at_time timestamptz, interrupt boolean DEFAULT false)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    previous ledger_entries%ROWTYPE;
    debit integer;
BEGIN
    PERFORM FROM accounts WHERE id=1 FOR UPDATE;
    PERFORM FROM quotes WHERE id=qid AND account_id=1 AND confirmation_id=confirmation
        AND tender='points' AND units=price FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Quote mismatch' USING ERRCODE='P1001'; END IF;
    SELECT l.* INTO previous FROM command_results r JOIN ledger_entries l ON l.id=r.debit_id
        WHERE r.account_id=1 AND r.operation_key=op;
    IF FOUND THEN
        IF previous.quote_id<>qid THEN RAISE EXCEPTION 'Operation conflict' USING ERRCODE='P1002'; END IF;
        RETURN previous.id;
    END IF;
    SELECT id INTO debit FROM ledger_entries WHERE quote_id=qid;
    IF FOUND THEN
        INSERT INTO command_results VALUES (1,op,debit);
        RETURN debit;
    END IF;
    IF (SELECT expires_at FROM quotes WHERE id=qid)<=at_time THEN
        RAISE EXCEPTION 'Expired quote' USING ERRCODE='P1003';
    END IF;
    UPDATE points_accounts SET balance=balance-price WHERE account_id=1 AND balance>=price;
    IF NOT FOUND THEN RAISE EXCEPTION 'Low balance' USING ERRCODE='P1004'; END IF;
    UPDATE credit_lots SET remaining=remaining-price WHERE account_id=1 AND remaining>=price;
    IF NOT FOUND THEN RAISE EXCEPTION 'Lot shortfall' USING ERRCODE='P1005'; END IF;
    INSERT INTO ledger_entries(account_id,quote_id,operation_key,delta)
        VALUES (1,qid,op,-price) RETURNING id INTO debit;
    INSERT INTO lot_allocations VALUES (1,debit,price);
    INSERT INTO grants VALUES (1,debit);
    INSERT INTO outbox VALUES (debit);
    INSERT INTO command_results VALUES (1,op,debit);
    IF interrupt THEN RAISE EXCEPTION 'Injected failure' USING ERRCODE='P1006'; END IF;
    RETURN debit;
END;
$$;
SELECT pg_temp.reject($q$SELECT pg_temp.spend(2,101,1,30,'2026-12-12')$q$,'P1001');
SELECT pg_temp.reject($q$SELECT pg_temp.spend(2,102,1,29,'2026-12-12')$q$,'P1001');
SELECT pg_temp.reject($q$SELECT pg_temp.spend(2,102,1,30,'2026-12-13')$q$,'P1003');
SELECT pg_temp.reject($q$SELECT pg_temp.spend(3,103,1,31,'2026-12-12')$q$,'P1004');
UPDATE credit_lots SET remaining=29;
SELECT pg_temp.reject($q$SELECT pg_temp.spend(2,102,1,30,'2026-12-12')$q$,'P1005');
UPDATE credit_lots SET remaining=30;
SELECT pg_temp.reject($q$SELECT pg_temp.spend(2,102,1,30,'2026-12-12',true)$q$,'P1006');
DO $$
DECLARE original integer;
BEGIN
    IF (SELECT balance FROM points_accounts) IS DISTINCT FROM 30
       OR (SELECT remaining FROM credit_lots) IS DISTINCT FROM 30
       OR EXISTS (SELECT FROM ledger_entries) OR EXISTS (SELECT FROM lot_allocations)
       OR EXISTS (SELECT FROM grants) OR EXISTS (SELECT FROM outbox) OR EXISTS (SELECT FROM command_results)
    THEN RAISE EXCEPTION 'Partial effect survived'; END IF;
    original := pg_temp.spend(2,102,1,30,'2026-12-12');
    IF pg_temp.spend(2,102,1,30,'2026-12-14') IS DISTINCT FROM original
       OR pg_temp.spend(2,102,2,30,'2026-12-12') IS DISTINCT FROM original
    THEN RAISE EXCEPTION 'Replay mismatch'; END IF;
    IF (SELECT balance FROM points_accounts) IS DISTINCT FROM 0
       OR (SELECT remaining FROM credit_lots) IS DISTINCT FROM 0
       OR (SELECT delta FROM ledger_entries) IS DISTINCT FROM -30
       OR (SELECT units FROM lot_allocations) IS DISTINCT FROM 30
       OR (SELECT debit_id FROM grants) IS DISTINCT FROM original
       OR (SELECT count(*) FROM command_results WHERE debit_id=original)<>2
       OR (SELECT debit_id FROM outbox) IS DISTINCT FROM original
    THEN RAISE EXCEPTION 'Incomplete posted effect'; END IF;
END;
$$;
SELECT pg_temp.reject($q$SELECT pg_temp.spend(3,103,1,31,'2026-12-12')$q$,'P1002');
SELECT pg_temp.reject($q$SELECT pg_temp.spend(3,103,2,31,'2026-12-12')$q$,'P1002');
-- PLAN FIXTURE
INSERT INTO identity_challenges
SELECT i,71,1,'signin',timestamptz '2026-12-12' + i * interval '1 second',
       CASE WHEN i%10=0 THEN NULL ELSE timestamptz '2026-12-11' END
FROM generate_series(10,10009) i;
INSERT INTO account_sessions
SELECT i,CASE WHEN i%100=0 THEN 2 ELSE 1 END,1,'2026-12-14',
       CASE WHEN i%5=0 THEN NULL ELSE timestamptz '2026-12-11' END
FROM generate_series(10,10009) i;
INSERT INTO upload_reservations
SELECT i,1,1,CASE WHEN i%10=0 THEN 'verifying' ELSE 'rejected' END,
       timestamptz '2026-12-12' + i * interval '1 second',42,'digest'
FROM generate_series(10,10009) i;
ANALYZE identity_challenges;
ANALYZE account_sessions;
ANALYZE upload_reservations;
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT id FROM identity_challenges WHERE consumed_at IS NULL AND expires_at<='2026-12-12 01:00Z'
ORDER BY expires_at,id LIMIT 25;
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT id FROM account_sessions WHERE account_id=2 AND generation=1 AND revoked_at IS NULL
ORDER BY id LIMIT 25;
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT id FROM upload_reservations WHERE state='verifying' AND expires_at<='2026-12-12 01:00Z'
ORDER BY expires_at,id LIMIT 25;
SELECT
    (SELECT count(*) FROM identity_challenges WHERE consumed_at IS NULL AND expires_at<='2026-12-12 01:00Z') AS challenges,
    (SELECT count(*) FROM account_sessions WHERE account_id=2 AND generation=1 AND revoked_at IS NULL) AS sessions,
    (SELECT count(*) FROM upload_reservations WHERE state='verifying' AND expires_at<='2026-12-12 01:00Z') AS reservations;
SELECT 'PASS: challenge, session, upload, revision, quote, debit, grant, outbox' AS result;
ROLLBACK;
