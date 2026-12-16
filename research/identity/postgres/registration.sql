-- TASK-29 native PostgreSQL identity, session and recovery fixture.
-- Research only. races.py substitutes __SCHEMA__ with a validated unique
-- identifier, runs this file, then drops the schema. Subjects and identifiers
-- are synthetic. There are no credentials, tokens, cookies or production
-- migrations here. Provider proof is already verified by the caller; this
-- fixture rechecks the protected evidence recorded on the challenge.
--
-- The command_identity table stores only opaque outcome references and request
-- digests. It is a reduced fixture for committed successful outcomes; rejected,
-- denied and conflict responses are rolled back by the driver (except race
-- losers, which commit the returned outcome) so pending claims or denial rows
-- are not committed. No retention TTL policy or credential transport is modeled.
--
-- account_challenge stores no raw proof or credential columns. Session and
-- recovery functions use fresh clock_timestamp() checks, exclusive expiry and
-- an account-first lock order. This reduced fixture does not model token/cookie
-- transport, real provider or recovery delivery, locales, multi-node behavior
-- or a production schema.
BEGIN;

CREATE SCHEMA __SCHEMA__;
SET LOCAL search_path = __SCHEMA__, pg_catalog;
SET LOCAL TIME ZONE 'UTC';

CREATE TABLE __SCHEMA__.account (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended')),
    session_generation bigint NOT NULL DEFAULT 1
        CHECK (session_generation > 0)
);

-- The unique provider+subject key is the only registration collision point.
CREATE TABLE __SCHEMA__.provider_identity (
    provider text NOT NULL,
    subject text NOT NULL,
    account_id bigint NOT NULL REFERENCES __SCHEMA__.account(id),
    verified_at timestamptz NOT NULL,
    CONSTRAINT provider_identity_pkey PRIMARY KEY (provider, subject)
);

CREATE TABLE __SCHEMA__.registration_challenge (
    id uuid PRIMARY KEY,
    purpose text NOT NULL CHECK (purpose IN ('registration', 'signin')),
    method text NOT NULL CHECK (method IN ('email', 'google')),
    context_ref text NOT NULL,
    subject text NOT NULL,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK (consumed_at IS NULL OR consumed_at < expires_at)
);
CREATE INDEX registration_challenge_pending
    ON __SCHEMA__.registration_challenge (expires_at)
    WHERE consumed_at IS NULL;

CREATE TABLE __SCHEMA__.channel (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES __SCHEMA__.account(id),
    handle text NOT NULL UNIQUE,
    state text NOT NULL DEFAULT 'active'
        CHECK (state IN ('active', 'suspended'))
);

CREATE TABLE __SCHEMA__.default_channel (
    account_id bigint PRIMARY KEY REFERENCES __SCHEMA__.account(id),
    channel_id bigint NOT NULL UNIQUE REFERENCES __SCHEMA__.channel(id)
);

CREATE TABLE __SCHEMA__.channel_member (
    channel_id bigint NOT NULL REFERENCES __SCHEMA__.channel(id),
    account_id bigint NOT NULL REFERENCES __SCHEMA__.account(id),
    role text NOT NULL CHECK (role IN ('owner', 'editor')),
    revoked_at timestamptz,
    PRIMARY KEY (channel_id, account_id)
);
CREATE UNIQUE INDEX channel_member_one_active_owner
    ON __SCHEMA__.channel_member (channel_id)
    WHERE role = 'owner' AND revoked_at IS NULL;

CREATE TABLE __SCHEMA__.account_session (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES __SCHEMA__.account(id),
    generation bigint NOT NULL CHECK (generation > 0),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL
);
CREATE INDEX account_session_active
    ON __SCHEMA__.account_session (account_id)
    WHERE revoked_at IS NULL;

-- Reduced account challenge fixture for signin and recovery. It contains no
-- raw proof or credential columns; the caller supplies already-verified
-- evidence and this fixture rechecks the protected binding fields.
CREATE TABLE __SCHEMA__.account_challenge (
    id uuid PRIMARY KEY,
    purpose text NOT NULL CHECK (purpose IN ('signin', 'recovery')),
    method text NOT NULL CHECK (method IN ('email')),
    context_ref text NOT NULL,
    subject text NOT NULL,
    account_id bigint NOT NULL REFERENCES __SCHEMA__.account(id),
    observed_generation bigint NOT NULL CHECK (observed_generation > 0),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK (consumed_at IS NULL OR consumed_at < expires_at)
);
CREATE INDEX account_challenge_pending
    ON __SCHEMA__.account_challenge (account_id, expires_at)
    WHERE consumed_at IS NULL;

-- Server-recognized pre-login initiation context. A negative TTL seeds an
-- already-expired context for authority-recheck cases.
CREATE TABLE __SCHEMA__.initiation_context (
    ref text PRIMARY KEY,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);

CREATE FUNCTION __SCHEMA__.seed_context(
    p_ref text,
    p_ttl_seconds integer DEFAULT 3600
) RETURNS timestamptz
LANGUAGE sql
AS $fn$
    INSERT INTO __SCHEMA__.initiation_context (ref, expires_at)
    VALUES
        (p_ref,
         clock_timestamp()
             + make_interval(secs => p_ttl_seconds::double precision))
    RETURNING expires_at;
$fn$;

CREATE FUNCTION __SCHEMA__.revoke_context(p_ref text) RETURNS timestamptz
LANGUAGE sql
AS $fn$
    UPDATE __SCHEMA__.initiation_context
       SET revoked_at = clock_timestamp()
     WHERE ref = p_ref
       AND revoked_at IS NULL
    RETURNING revoked_at;
$fn$;

-- Command identity stores only opaque references, never credentials, cookies
-- or proof material. The unique key is (context_ref, action, operation_key) so
-- concurrent duplicates wait on one command identity before business locks.
CREATE TABLE __SCHEMA__.command_identity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    context_ref text NOT NULL REFERENCES __SCHEMA__.initiation_context(ref),
    action text NOT NULL
        CHECK (action IN ('guest.start', 'registration.start', 'identity.exchange')),
    operation_key text NOT NULL
        CHECK (operation_key ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
    request_digest text NOT NULL
        CHECK (request_digest ~ '^[0-9a-f]{64}$'),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed')),
    outcome_account bigint REFERENCES __SCHEMA__.account(id),
    outcome_channel bigint REFERENCES __SCHEMA__.channel(id),
    outcome_session bigint REFERENCES __SCHEMA__.account_session(id),
    outcome_expires_at timestamptz,
    created_at timestamptz NOT NULL,
    completed_at timestamptz,
    UNIQUE (context_ref, action, operation_key),
    CHECK (
        (status = 'pending'
            AND outcome_account IS NULL
            AND outcome_channel IS NULL
            AND outcome_session IS NULL
            AND outcome_expires_at IS NULL
            AND completed_at IS NULL)
        OR
        (status = 'completed'
            AND outcome_account IS NOT NULL
            AND outcome_channel IS NOT NULL
            AND outcome_session IS NOT NULL
            AND outcome_expires_at IS NOT NULL
            AND completed_at IS NOT NULL)
    )
);

-- Validate private command inputs, check authority, and claim command identity
-- with INSERT ... ON CONFLICT DO NOTHING before any business locks. A
-- concurrent duplicate waits on the unique key. Both a successful INSERT
-- (including after waiting on a rolled-back holder) and an existing-row read
-- recheck context authority in a separate SQL statement with a fresh clock;
-- this VOLATILE PL/pgSQL function therefore observes authority changes
-- committed during a wait under READ COMMITTED. A denied post-insert recheck
-- deletes the just-claimed pending row before returning, since no business
-- effects exist yet. Existing rows then compare the request digest before
-- exposing status or outcome references. Replay output contains opaque
-- references only and never a session credential.
CREATE FUNCTION __SCHEMA__.claim_command(
    p_context text,
    p_action text,
    p_key text,
    p_digest text
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_context __SCHEMA__.initiation_context%ROWTYPE;
    v_command __SCHEMA__.command_identity%ROWTYPE;
    v_id bigint;
    v_now timestamptz;
BEGIN
    IF p_action IS NULL
       OR p_action NOT IN ('guest.start', 'registration.start', 'identity.exchange')
       OR p_key IS NULL
       OR p_key !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
       OR p_digest IS NULL
       OR p_digest !~ '^[0-9a-f]{64}$'
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'invalid_request'
        );
    END IF;

    SELECT * INTO v_context
      FROM __SCHEMA__.initiation_context
     WHERE ref = p_context;
    v_now := clock_timestamp();
    IF v_context.ref IS NULL
       OR v_context.revoked_at IS NOT NULL
       OR NOT (v_now < v_context.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    v_id := NULL;
    INSERT INTO __SCHEMA__.command_identity
        (context_ref, action, operation_key, request_digest, status, created_at)
    VALUES
        (p_context, p_action, p_key, p_digest, 'pending', clock_timestamp())
    ON CONFLICT (context_ref, action, operation_key) DO NOTHING
    RETURNING id INTO v_id;

    IF v_id IS NOT NULL THEN
        -- Separate statement recheck with a fresh clock. This runs after any
        -- insert wait, so READ COMMITTED observes authority committed while
        -- waiting even though the INSERT then succeeded after a rollback.
        SELECT * INTO v_context
          FROM __SCHEMA__.initiation_context
         WHERE ref = p_context;
        v_now := clock_timestamp();
        IF v_context.ref IS NULL
           OR v_context.revoked_at IS NOT NULL
           OR NOT (v_now < v_context.expires_at)
        THEN
            -- Remove only the pending claim just inserted by this call. No
            -- business effect has run yet.
            DELETE FROM __SCHEMA__.command_identity
             WHERE id = v_id;
            RETURN jsonb_build_object(
                'outcome', 'denied',
                'code', 'authentication_required'
            );
        END IF;
        RETURN jsonb_build_object(
            'outcome', 'claimed',
            'command_id', v_id
        );
    END IF;

    SELECT * INTO v_command
      FROM __SCHEMA__.command_identity
     WHERE context_ref = p_context
       AND action = p_action
       AND operation_key = p_key
     FOR UPDATE;

    IF v_command.id IS NULL THEN
        -- Defensive transient response if a record disappears between wait and
        -- lock (outside this reduced fixture's modeled flows).
        RETURN jsonb_build_object(
            'outcome', 'pending',
            'code', 'temporarily_unavailable',
            'retryable', true
        );
    END IF;

    -- Separate statement recheck with a fresh clock after any wait, so
    -- committed revocation or expiry is observed before returning a result.
    SELECT * INTO v_context
      FROM __SCHEMA__.initiation_context
     WHERE ref = p_context;
    v_now := clock_timestamp();
    IF v_context.ref IS NULL
       OR v_context.revoked_at IS NOT NULL
       OR NOT (v_now < v_context.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    IF v_command.request_digest IS DISTINCT FROM p_digest THEN
        RETURN jsonb_build_object(
            'outcome', 'conflict',
            'code', 'idempotency_conflict'
        );
    END IF;

    IF v_command.status = 'pending' THEN
        RETURN jsonb_build_object(
            'outcome', 'pending',
            'code', 'temporarily_unavailable',
            'retryable', true
        );
    END IF;

    RETURN jsonb_build_object(
        'outcome', 'replayed',
        'outcome_account', v_command.outcome_account,
        'outcome_channel', v_command.outcome_channel,
        'outcome_session', v_command.outcome_session,
        'expires_at', v_command.outcome_expires_at
    );
END;
$fn$;

-- Transition a pending command to completed only when the initiation context
-- is still recognized, unrevoked and unexpired, and account/session/channel
-- and default_channel form one coherent graph and the session belongs to the
-- account. The authority linearization point is the claim plus this fresh
-- completion recheck under the same transaction. Callers MUST roll back the
-- entire transaction when completion returns denied authentication_required so
-- no business writes, challenge consumption or pending command row commit.
-- Validation happens before a single atomic UPDATE; invalid or denied calls
-- leave the row untouched. Results contain no secrets.
CREATE FUNCTION __SCHEMA__.complete_command(
    p_command_id bigint,
    p_account bigint,
    p_channel bigint,
    p_session bigint
) RETURNS jsonb
LANGUAGE plpgsql
AS $fn$
DECLARE
    v_command __SCHEMA__.command_identity%ROWTYPE;
    v_context __SCHEMA__.initiation_context%ROWTYPE;
    v_expires_at timestamptz;
    v_now timestamptz;
BEGIN
    IF p_command_id IS NULL
       OR p_account IS NULL
       OR p_channel IS NULL
       OR p_session IS NULL
    THEN
        RETURN jsonb_build_object('outcome', 'invalid_state');
    END IF;

    SELECT * INTO v_command
      FROM __SCHEMA__.command_identity
     WHERE id = p_command_id
     FOR UPDATE;
    IF v_command.id IS NULL OR v_command.status IS DISTINCT FROM 'pending' THEN
        RETURN jsonb_build_object('outcome', 'invalid_state');
    END IF;

    -- Fresh separate-statement context read after any command-row wait. This
    -- rechecks authority after business lock waits in challenge or
    -- provider_identity before the pending-to-completed transition.
    SELECT * INTO v_context
      FROM __SCHEMA__.initiation_context
     WHERE ref = v_command.context_ref;
    v_now := clock_timestamp();
    IF v_context.ref IS NULL
       OR v_context.revoked_at IS NOT NULL
       OR NOT (v_now < v_context.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT s.expires_at INTO v_expires_at
      FROM __SCHEMA__.account_session s
      JOIN __SCHEMA__.account a ON a.id = s.account_id
      JOIN __SCHEMA__.channel c
        ON c.id = p_channel AND c.account_id = a.id
      JOIN __SCHEMA__.default_channel d
        ON d.account_id = a.id AND d.channel_id = c.id
     WHERE s.id = p_session
       AND s.account_id = p_account
       AND a.id = p_account;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('outcome', 'invalid_state');
    END IF;

    UPDATE __SCHEMA__.command_identity
       SET status = 'completed',
           outcome_account = p_account,
           outcome_channel = p_channel,
           outcome_session = p_session,
           outcome_expires_at = v_expires_at,
           completed_at = clock_timestamp()
     WHERE id = p_command_id
       AND status = 'pending';
    IF NOT FOUND THEN
        RETURN jsonb_build_object('outcome', 'invalid_state');
    END IF;

    RETURN jsonb_build_object('outcome', 'completed');
END;
$fn$;

-- One challenge per scenario. A negative TTL creates an already-expired row.
CREATE FUNCTION __SCHEMA__.seed_challenge(
    p_id uuid,
    p_purpose text,
    p_method text,
    p_context text,
    p_subject text,
    p_ttl_seconds integer DEFAULT 600
) RETURNS timestamptz
LANGUAGE sql
AS $fn$
    INSERT INTO __SCHEMA__.registration_challenge
        (id, purpose, method, context_ref, subject, expires_at)
    VALUES
        (p_id, p_purpose, p_method, p_context, p_subject,
         clock_timestamp()
             + make_interval(secs => p_ttl_seconds::double precision))
    RETURNING expires_at;
$fn$;

-- Reduced account challenge seed for session/recovery cases.
CREATE FUNCTION __SCHEMA__.seed_account_challenge(
    p_id uuid,
    p_purpose text,
    p_context text,
    p_subject text,
    p_account bigint,
    p_observed_generation bigint,
    p_ttl_seconds integer DEFAULT 600
) RETURNS timestamptz
LANGUAGE sql
AS $fn$
    INSERT INTO __SCHEMA__.account_challenge
        (id, purpose, method, context_ref, subject, account_id,
         observed_generation, expires_at)
    VALUES
        (p_id, p_purpose, 'email', p_context, p_subject, p_account,
         p_observed_generation,
         clock_timestamp()
             + make_interval(secs => p_ttl_seconds::double precision))
    RETURNING expires_at;
$fn$;

-- The caller supplies the already-verified provider/subject pair. The function
-- locks the challenge, samples clock_timestamp() after the lock, and rechecks
-- purpose, method, context, subject, consumption and the exclusive deadline.
-- All writes are inside one subtransaction so a unique collision rolls back the
-- account, identity, challenge claim, channel, membership and session together.
CREATE FUNCTION __SCHEMA__.exchange_registration(
    p_challenge uuid,
    p_context text,
    p_provider text,
    p_subject text,
    p_fault_stage text DEFAULT NULL
) RETURNS jsonb
LANGUAGE plpgsql
AS $fn$
DECLARE
    v_challenge __SCHEMA__.registration_challenge%ROWTYPE;
    v_now timestamptz;
    v_reason text;
    v_constraint text;
    v_account bigint;
    v_channel bigint;
    v_session bigint;
BEGIN
    IF p_fault_stage IS NOT NULL AND p_fault_stage NOT IN (
        'claim', 'account', 'identity', 'channel',
        'default_channel', 'membership', 'session'
    ) THEN
        RAISE EXCEPTION 'unknown fault stage' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_challenge
      FROM __SCHEMA__.registration_challenge
     WHERE id = p_challenge
     FOR UPDATE;
    v_now := clock_timestamp();

    IF v_challenge.id IS NULL THEN
        v_reason := 'not_found';
    ELSIF v_challenge.consumed_at IS NOT NULL THEN
        v_reason := 'consumed';
    ELSIF v_challenge.purpose IS DISTINCT FROM 'registration' THEN
        v_reason := 'purpose';
    ELSIF v_challenge.method IS DISTINCT FROM 'email'
       OR v_challenge.method IS DISTINCT FROM p_provider THEN
        v_reason := 'method';
    ELSIF v_challenge.context_ref IS DISTINCT FROM p_context THEN
        v_reason := 'context';
    ELSIF v_challenge.subject IS DISTINCT FROM p_subject THEN
        v_reason := 'subject';
    ELSIF NOT (v_now < v_challenge.expires_at) THEN
        v_reason := 'expired';
    END IF;

    IF v_reason IS NOT NULL THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required',
            'reason', v_reason
        );
    END IF;

    BEGIN
        UPDATE __SCHEMA__.registration_challenge
           SET consumed_at = v_now
         WHERE id = p_challenge
           AND consumed_at IS NULL;
        IF NOT FOUND THEN
            RETURN jsonb_build_object(
                'outcome', 'denied',
                'code', 'authentication_required',
                'reason', 'consumed'
            );
        END IF;
        IF p_fault_stage = 'claim' THEN
            RAISE EXCEPTION 'injected failure after claim';
        END IF;

        INSERT INTO __SCHEMA__.account DEFAULT VALUES
        RETURNING id INTO v_account;
        IF p_fault_stage = 'account' THEN
            RAISE EXCEPTION 'injected failure after account';
        END IF;

        INSERT INTO __SCHEMA__.provider_identity
            (provider, subject, account_id, verified_at)
        VALUES
            (p_provider, p_subject, v_account, v_now);
        -- The identity insert can wait on a concurrent subject collision. Check
        -- the deadline again after that wait; a failure rolls back every write.
        IF NOT (clock_timestamp() < v_challenge.expires_at) THEN
            RAISE EXCEPTION 'challenge expired during exchange'
                USING ERRCODE = 'P2902';
        END IF;
        IF p_fault_stage = 'identity' THEN
            RAISE EXCEPTION 'injected failure after identity';
        END IF;

        INSERT INTO __SCHEMA__.channel (account_id, handle)
        VALUES (v_account, 'channel-' || v_account)
        RETURNING id INTO v_channel;
        IF p_fault_stage = 'channel' THEN
            RAISE EXCEPTION 'injected failure after channel';
        END IF;

        INSERT INTO __SCHEMA__.default_channel (account_id, channel_id)
        VALUES (v_account, v_channel);
        IF p_fault_stage = 'default_channel' THEN
            RAISE EXCEPTION 'injected failure after default_channel';
        END IF;

        INSERT INTO __SCHEMA__.channel_member
            (channel_id, account_id, role)
        VALUES
            (v_channel, v_account, 'owner');
        IF p_fault_stage = 'membership' THEN
            RAISE EXCEPTION 'injected failure after membership';
        END IF;

        INSERT INTO __SCHEMA__.account_session
            (account_id, generation, expires_at, created_at)
        VALUES
            (v_account, 1, v_now + interval '1 hour', v_now)
        RETURNING id INTO v_session;
        IF p_fault_stage = 'session' THEN
            RAISE EXCEPTION 'injected failure after session';
        END IF;

        RETURN jsonb_build_object(
            'outcome', 'created',
            'account_id', v_account,
            'channel_id', v_channel,
            'session_id', v_session
        );
    EXCEPTION
        WHEN unique_violation THEN
            GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
            IF v_constraint = 'provider_identity_pkey' THEN
                RETURN jsonb_build_object(
                    'outcome', 'conflict',
                    'code', 'state_conflict'
                );
            END IF;
            RAISE;
        WHEN SQLSTATE 'P2902' THEN
            RETURN jsonb_build_object(
                'outcome', 'denied',
                'code', 'authentication_required',
                'reason', 'expired'
            );
    END;
END;
$fn$;

-- Session and recovery operations. All functions sample clock_timestamp() after
-- acquiring locks, use exclusive expiry and lock the account before a session
-- or challenge. Denials return only outcome and code with no state change.
CREATE FUNCTION __SCHEMA__.issue_account_session(
    p_account bigint,
    p_ttl_seconds integer DEFAULT 3600
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_account __SCHEMA__.account%ROWTYPE;
    v_now timestamptz;
    v_session bigint;
    v_expires_at timestamptz;
BEGIN
    SELECT * INTO v_account
      FROM __SCHEMA__.account
     WHERE id = p_account
     FOR UPDATE;
    v_now := clock_timestamp();
    IF v_account.id IS NULL THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;
    IF v_account.status IS DISTINCT FROM 'active' THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    END IF;

    v_expires_at := v_now
        + make_interval(secs => p_ttl_seconds::double precision);
    INSERT INTO __SCHEMA__.account_session
        (account_id, generation, expires_at, created_at)
    VALUES
        (v_account.id, v_account.session_generation, v_expires_at, v_now)
    RETURNING id INTO v_session;
    RETURN jsonb_build_object(
        'outcome', 'issued',
        'session_id', v_session,
        'generation', v_account.session_generation,
        'expires_at', v_expires_at
    );
END;
$fn$;

CREATE FUNCTION __SCHEMA__.resolve_account_session(
    p_session bigint
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_session __SCHEMA__.account_session%ROWTYPE;
    v_account __SCHEMA__.account%ROWTYPE;
    v_now timestamptz;
BEGIN
    SELECT * INTO v_session
      FROM __SCHEMA__.account_session
     WHERE id = p_session;
    v_now := clock_timestamp();
    IF v_session.id IS NULL
       OR v_session.revoked_at IS NOT NULL
       OR NOT (v_now < v_session.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_account
      FROM __SCHEMA__.account
     WHERE id = v_session.account_id;
    IF v_account.id IS NULL THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;
    IF v_account.status IS DISTINCT FROM 'active' THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    END IF;
    IF v_session.generation IS DISTINCT FROM v_account.session_generation THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    RETURN jsonb_build_object(
        'outcome', 'allowed',
        'account_id', v_account.id,
        'generation', v_session.generation
    );
END;
$fn$;

CREATE FUNCTION __SCHEMA__.end_session(
    p_session bigint
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_account_id bigint;
    v_account __SCHEMA__.account%ROWTYPE;
    v_session __SCHEMA__.account_session%ROWTYPE;
    v_now timestamptz;
BEGIN
    SELECT s.account_id INTO v_account_id
      FROM __SCHEMA__.account_session s
     WHERE s.id = p_session;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_account
      FROM __SCHEMA__.account
     WHERE id = v_account_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_session
      FROM __SCHEMA__.account_session
     WHERE id = p_session
     FOR UPDATE;
    v_now := clock_timestamp();
    IF v_session.id IS NULL
       OR v_session.account_id IS DISTINCT FROM v_account_id
       OR v_session.revoked_at IS NOT NULL
       OR NOT (v_now < v_session.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;
    IF v_account.status IS DISTINCT FROM 'active' THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    END IF;
    IF v_session.generation IS DISTINCT FROM v_account.session_generation THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    UPDATE __SCHEMA__.account_session
       SET revoked_at = v_now
     WHERE id = p_session
       AND revoked_at IS NULL;
    RETURN jsonb_build_object('outcome', 'closed');
END;
$fn$;

CREATE FUNCTION __SCHEMA__.revoke_all_sessions(
    p_session bigint,
    p_recent_auth boolean
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_account_id bigint;
    v_account __SCHEMA__.account%ROWTYPE;
    v_session __SCHEMA__.account_session%ROWTYPE;
    v_now timestamptz;
BEGIN
    IF p_recent_auth IS FALSE THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    ELSIF p_recent_auth IS NULL THEN
        RETURN jsonb_build_object(
            'outcome', 'unavailable',
            'code', 'temporarily_unavailable'
        );
    END IF;

    SELECT s.account_id INTO v_account_id
      FROM __SCHEMA__.account_session s
     WHERE s.id = p_session;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_account
      FROM __SCHEMA__.account
     WHERE id = v_account_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_session
      FROM __SCHEMA__.account_session
     WHERE id = p_session
     FOR UPDATE;
    v_now := clock_timestamp();
    IF v_session.id IS NULL
       OR v_session.account_id IS DISTINCT FROM v_account_id
       OR v_session.revoked_at IS NOT NULL
       OR NOT (v_now < v_session.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;
    IF v_account.status IS DISTINCT FROM 'active' THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    END IF;
    IF v_session.generation IS DISTINCT FROM v_account.session_generation THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    UPDATE __SCHEMA__.account
       SET session_generation = session_generation + 1
     WHERE id = v_account.id;
    RETURN jsonb_build_object('outcome', 'closed');
END;
$fn$;

CREATE FUNCTION __SCHEMA__.finish_recovery(
    p_challenge uuid,
    p_context text,
    p_subject text
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_account_id bigint;
    v_account __SCHEMA__.account%ROWTYPE;
    v_challenge __SCHEMA__.account_challenge%ROWTYPE;
    v_now timestamptz;
BEGIN
    SELECT c.account_id INTO v_account_id
      FROM __SCHEMA__.account_challenge c
     WHERE c.id = p_challenge;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_account
      FROM __SCHEMA__.account a
     WHERE a.id = v_account_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_challenge
      FROM __SCHEMA__.account_challenge c
     WHERE c.id = p_challenge
     FOR UPDATE;
    v_now := clock_timestamp();
    IF v_challenge.id IS NULL
       OR v_challenge.account_id IS DISTINCT FROM v_account.id
       OR v_challenge.purpose IS DISTINCT FROM 'recovery'
       OR v_challenge.method IS DISTINCT FROM 'email'
       OR v_challenge.context_ref IS DISTINCT FROM p_context
       OR v_challenge.subject IS DISTINCT FROM p_subject
       OR v_challenge.consumed_at IS NOT NULL
       OR NOT (v_now < v_challenge.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;
    IF v_account.status IS DISTINCT FROM 'active' THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    END IF;
    IF v_challenge.observed_generation
         IS DISTINCT FROM v_account.session_generation
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    UPDATE __SCHEMA__.account_challenge
       SET consumed_at = v_now
     WHERE account_id = v_account.id
       AND consumed_at IS NULL
       AND expires_at > v_now;

    UPDATE __SCHEMA__.account
       SET session_generation = session_generation + 1
     WHERE id = v_account.id;

    RETURN jsonb_build_object('outcome', 'reauthenticate');
END;
$fn$;

CREATE FUNCTION __SCHEMA__.exchange_signin(
    p_challenge uuid,
    p_context text,
    p_subject text
) RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $fn$
DECLARE
    v_account_id bigint;
    v_account __SCHEMA__.account%ROWTYPE;
    v_challenge __SCHEMA__.account_challenge%ROWTYPE;
    v_now timestamptz;
    v_session bigint;
    v_expires_at timestamptz;
BEGIN
    SELECT c.account_id INTO v_account_id
      FROM __SCHEMA__.account_challenge c
     WHERE c.id = p_challenge;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_account
      FROM __SCHEMA__.account a
     WHERE a.id = v_account_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    SELECT * INTO v_challenge
      FROM __SCHEMA__.account_challenge c
     WHERE c.id = p_challenge
     FOR UPDATE;
    v_now := clock_timestamp();
    IF v_challenge.id IS NULL
       OR v_challenge.account_id IS DISTINCT FROM v_account.id
       OR v_challenge.purpose IS DISTINCT FROM 'signin'
       OR v_challenge.method IS DISTINCT FROM 'email'
       OR v_challenge.context_ref IS DISTINCT FROM p_context
       OR v_challenge.subject IS DISTINCT FROM p_subject
       OR v_challenge.consumed_at IS NOT NULL
       OR NOT (v_now < v_challenge.expires_at)
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;
    IF v_account.status IS DISTINCT FROM 'active' THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'forbidden'
        );
    END IF;
    IF v_challenge.observed_generation
         IS DISTINCT FROM v_account.session_generation
    THEN
        RETURN jsonb_build_object(
            'outcome', 'denied',
            'code', 'authentication_required'
        );
    END IF;

    UPDATE __SCHEMA__.account_challenge
       SET consumed_at = v_now
     WHERE id = p_challenge
       AND consumed_at IS NULL;

    v_expires_at := v_now + interval '1 hour';
    INSERT INTO __SCHEMA__.account_session
        (account_id, generation, expires_at, created_at)
    VALUES
        (v_account.id, v_account.session_generation, v_expires_at, v_now)
    RETURNING id INTO v_session;

    RETURN jsonb_build_object(
        'outcome', 'authenticated',
        'session_id', v_session,
        'generation', v_account.session_generation,
        'expires_at', v_expires_at
    );
END;
$fn$;

CREATE VIEW __SCHEMA__.registration_counts AS
SELECT 'accounts' AS rel, count(*)::bigint AS n FROM __SCHEMA__.account
UNION ALL
SELECT 'identities', count(*) FROM __SCHEMA__.provider_identity
UNION ALL
SELECT 'challenges', count(*) FROM __SCHEMA__.registration_challenge
UNION ALL
SELECT 'consumed_challenges', count(*)
    FROM __SCHEMA__.registration_challenge WHERE consumed_at IS NOT NULL
UNION ALL
SELECT 'channels', count(*) FROM __SCHEMA__.channel
UNION ALL
SELECT 'default_channels', count(*) FROM __SCHEMA__.default_channel
UNION ALL
SELECT 'memberships', count(*) FROM __SCHEMA__.channel_member
UNION ALL
SELECT 'active_owner_memberships', count(*)
    FROM __SCHEMA__.channel_member
    WHERE role = 'owner' AND revoked_at IS NULL
UNION ALL
SELECT 'sessions', count(*) FROM __SCHEMA__.account_session
UNION ALL
SELECT 'active_sessions', count(*)
    FROM __SCHEMA__.account_session s
    JOIN __SCHEMA__.account a ON a.id = s.account_id
    WHERE s.revoked_at IS NULL
      AND s.expires_at > clock_timestamp()
      AND a.status = 'active'
      AND s.generation = a.session_generation;

COMMIT;
