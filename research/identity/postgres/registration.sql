-- TASK-29 native PostgreSQL registration-race fixture. Research only.
-- races.py substitutes __SCHEMA__ with a validated unique identifier, runs this
-- file, then drops the schema. Subjects and identifiers are synthetic. There
-- are no credentials, tokens or production migrations here. Provider proof is
-- already verified by the caller; this fixture rechecks the protected evidence
-- recorded on the challenge.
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
