package probe

// This is a test-only recorder experiment. It never opens a listener and
// never calls a business route. A synthetic gate fixes one action and one
// realm, resolves the principal and target from a store rather than request
// fields, and records whether the protected operation ran. See
// phase0-scope.md for the boundary and the evidence.

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

const (
	scopeAction        = "submission.edit"
	scopeRealm         = "channel"
	scopePolicyVersion = "synthetic-scope-v1"
	scopePath          = "/synthetic/submission/"
)

const (
	scopeValidToken        = "synthetic-valid-session-token"
	scopeForgedToken       = "synthetic-forged-role-session-token"
	scopeRealmToken        = "synthetic-wrong-realm-session-token"
	scopeExpiredToken      = "synthetic-expired-session-token"
	scopeEmptyAuthorToken  = "synthetic-empty-author-session-token"
	scopeEmptyChannelToken = "synthetic-empty-channel-session-token"
	scopeRequestSecret     = "synthetic-request-secret"
	scopeAuthoritySecret   = "synthetic-authority-secret"
	scopePanicSecret       = "synthetic-panic-secret"
)

var scopeSecrets = []struct{ name, value string }{
	{"valid session token", scopeValidToken},
	{"forged-role session token", scopeForgedToken},
	{"wrong-realm session token", scopeRealmToken},
	{"expired session token", scopeExpiredToken},
	{"empty-author session token", scopeEmptyAuthorToken},
	{"empty-channel session token", scopeEmptyChannelToken},
	{"request secret", scopeRequestSecret},
	{"authority error secret", scopeAuthoritySecret},
	{"panic secret", scopePanicSecret},
}

func scopeRedact(text string) string {
	for _, secret := range scopeSecrets {
		text = strings.ReplaceAll(text, secret.value, "[redacted]")
	}
	return text
}

// scopeSession is the server-resolved principal. The token is the map key and
// is deliberately not stored here, so it cannot be logged with a session.
type scopeSession struct {
	PrincipalID string
	Realm       string
	TargetID    string
	ChannelID   string
	ExpiresAt   time.Time
	Revoked     bool
	Suspended   bool
}

type scopeTarget struct {
	ID        string
	ChannelID string
	AuthorID  string
	Editable  bool
	Revoked   bool
}

type scopeChannel struct {
	ID     string
	Active bool
}

type scopeMembership struct {
	PrincipalID string
	ChannelID   string
	Role        string
	Revoked     bool
}

type scopeMembershipID struct {
	PrincipalID string
	ChannelID   string
}

func scopeMembershipKey(principal, channel string) scopeMembershipID {
	return scopeMembershipID{PrincipalID: principal, ChannelID: channel}
}

type scopeAuthority struct {
	mu          sync.Mutex
	sessions    map[string]scopeSession
	targets     map[string]scopeTarget
	channels    map[string]scopeChannel
	memberships map[scopeMembershipID]scopeMembership
	err         error
}

// scopeFacts is the complete, explicit input to the pure decision function.
// The action and realm are constants in the caller, never request values.
type scopeFacts struct {
	Now             time.Time
	Action          string
	Realm           string
	RequestedTarget string
	Session         scopeSession
	SessionFound    bool
	Target          scopeTarget
	TargetFound     bool
	Channel         scopeChannel
	ChannelFound    bool
	Membership      scopeMembership
	MembershipFound bool
}

type scopeDecision struct {
	Status int
	Code   string
	Reason string
}

func scopeAuthorize(f scopeFacts) scopeDecision {
	switch {
	case f.Action != scopeAction || f.Realm != scopeRealm:
		return scopeDecision{http.StatusInternalServerError, "internal_error", "action_realm_not_fixed"}
	case !f.SessionFound:
		return scopeDecision{http.StatusUnauthorized, "unauthenticated", "session_missing"}
	case !f.Session.ExpiresAt.After(f.Now), f.Session.Revoked, f.Session.Suspended:
		return scopeDecision{http.StatusUnauthorized, "unauthenticated", "session_inactive"}
	case f.Session.Realm != scopeRealm:
		return scopeDecision{http.StatusForbidden, "forbidden", "realm_mismatch"}
	case !f.TargetFound || f.Session.TargetID == "" || f.Target.ID == "" ||
		f.Target.ID != f.RequestedTarget || f.Target.ID != f.Session.TargetID:
		return scopeDecision{http.StatusNotFound, "not_found", "target_out_of_scope"}
	case f.Target.Revoked:
		return scopeDecision{http.StatusNotFound, "not_found", "target_inactive"}
	case f.Session.ChannelID == "" || f.Target.ChannelID == "" ||
		f.Session.ChannelID != f.Target.ChannelID:
		return scopeDecision{http.StatusNotFound, "not_found", "channel_mismatch"}
	case !f.ChannelFound || f.Channel.ID == "" ||
		f.Channel.ID != f.Target.ChannelID || !f.Channel.Active:
		return scopeDecision{http.StatusNotFound, "not_found", "channel_inactive"}
	case f.Session.PrincipalID == "" || f.Target.AuthorID == "" ||
		f.Session.PrincipalID != f.Target.AuthorID:
		return scopeDecision{http.StatusForbidden, "forbidden", "not_author"}
	case !f.MembershipFound:
		return scopeDecision{http.StatusForbidden, "forbidden", "membership_missing"}
	case f.Membership.Revoked:
		return scopeDecision{http.StatusForbidden, "forbidden", "membership_revoked"}
	case f.Membership.PrincipalID == "" || f.Membership.ChannelID == "" ||
		f.Membership.PrincipalID != f.Session.PrincipalID ||
		f.Membership.ChannelID != f.Target.ChannelID:
		return scopeDecision{http.StatusForbidden, "forbidden", "membership_out_of_scope"}
	case f.Membership.Role != "owner" && f.Membership.Role != "editor":
		return scopeDecision{http.StatusForbidden, "forbidden", "role_missing"}
	case !f.Target.Editable:
		return scopeDecision{http.StatusConflict, "state_conflict", "target_not_editable"}
	default:
		return scopeDecision{http.StatusNoContent, "", "allow"}
	}
}

func (a *scopeAuthority) facts(token, target string, now time.Time) (scopeFacts, error) {
	a.mu.Lock()
	defer a.mu.Unlock()

	if a.err != nil {
		return scopeFacts{}, a.err
	}

	f := scopeFacts{
		Now:             now,
		Action:          scopeAction,
		Realm:           scopeRealm,
		RequestedTarget: target,
	}
	f.Session, f.SessionFound = a.sessions[token]
	f.Target, f.TargetFound = a.targets[target]
	if f.TargetFound {
		f.Channel, f.ChannelFound = a.channels[f.Target.ChannelID]
		f.Membership, f.MembershipFound = a.memberships[scopeMembershipKey(f.Session.PrincipalID, f.Target.ChannelID)]
	}
	return f, nil
}

func (a *scopeAuthority) revoke(token string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	s := a.sessions[token]
	s.Revoked = true
	a.sessions[token] = s
}

func (a *scopeAuthority) revokeMembership(principal, channel string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	key := scopeMembershipKey(principal, channel)
	m := a.memberships[key]
	m.Revoked = true
	a.memberships[key] = m
}

func (a *scopeAuthority) suspendChannel(id string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	ch := a.channels[id]
	ch.Active = false
	a.channels[id] = ch
}

func (a *scopeAuthority) fail(err error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.err = err
}

func (a *scopeAuthority) recover() {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.err = nil
}

type scopeProblem struct {
	Code          string `json:"code"`
	Message       string `json:"message"`
	CorrelationID string `json:"correlation_id"`
}

var scopeMessages = map[string]string{
	"unauthenticated":       "Authentication is required.",
	"forbidden":             "The request is not permitted.",
	"not_found":             "The resource is unavailable.",
	"state_conflict":        "The resource changed; read it again.",
	"authority_unavailable": "The authorization service is temporarily unavailable; retry the same request.",
	"internal_error":        "The request failed.",
}

// scopeWriter prevents a recovered panic from writing a second status after
// a handler has already started a response.
type scopeWriter struct {
	http.ResponseWriter
	wrote bool
}

func (w *scopeWriter) WriteHeader(status int) {
	w.wrote = true
	w.ResponseWriter.WriteHeader(status)
}

func (w *scopeWriter) Write(body []byte) (int, error) {
	w.wrote = true
	return w.ResponseWriter.Write(body)
}

type scopeFixture struct {
	t           *testing.T
	authority   *scopeAuthority
	logger      *slog.Logger
	logs        bytes.Buffer
	requestLogs map[string]string
	seenIDs     map[string]bool
	now         time.Time
	next        func(*http.Request)
	effects     []string
}

var scopeCorrelationSequence atomic.Uint64

func newScopeFixture(t *testing.T, next func(*http.Request)) *scopeFixture {
	t.Helper()

	now := time.Date(2026, 12, 12, 12, 0, 0, 0, time.UTC)
	f := &scopeFixture{
		t:   t,
		now: now,
		authority: &scopeAuthority{
			sessions: map[string]scopeSession{
				scopeValidToken: {
					PrincipalID: "account-1", Realm: scopeRealm,
					TargetID: "submission-a", ChannelID: "channel-1", ExpiresAt: now.Add(time.Hour),
				},
				scopeForgedToken: {
					PrincipalID: "account-2", Realm: scopeRealm,
					TargetID: "submission-c", ChannelID: "channel-1", ExpiresAt: now.Add(time.Hour),
				},
				scopeRealmToken: {
					PrincipalID: "account-1", Realm: "service",
					TargetID: "submission-a", ChannelID: "channel-1", ExpiresAt: now.Add(time.Hour),
				},
				scopeExpiredToken: {
					PrincipalID: "account-1", Realm: scopeRealm,
					TargetID: "submission-a", ChannelID: "channel-1", ExpiresAt: now,
				},
				scopeEmptyAuthorToken: {
					PrincipalID: "", Realm: scopeRealm,
					TargetID: "submission-empty-author", ChannelID: "channel-1", ExpiresAt: now.Add(time.Hour),
				},
				scopeEmptyChannelToken: {
					PrincipalID: "account-1", Realm: scopeRealm,
					TargetID: "submission-empty-channel", ChannelID: "", ExpiresAt: now.Add(time.Hour),
				},
			},
			targets: map[string]scopeTarget{
				"submission-a": {
					ID: "submission-a", ChannelID: "channel-1", AuthorID: "account-1", Editable: true,
				},
				"submission-b": {
					ID: "submission-b", ChannelID: "channel-1", AuthorID: "account-1", Editable: true,
				},
				"submission-c": {
					ID: "submission-c", ChannelID: "channel-1", AuthorID: "account-2", Editable: true,
				},
				"submission-empty-author": {
					ID: "submission-empty-author", ChannelID: "channel-1", AuthorID: "", Editable: true,
				},
				"submission-empty-channel": {
					ID: "submission-empty-channel", ChannelID: "", AuthorID: "account-1", Editable: true,
				},
			},
			channels: map[string]scopeChannel{
				"channel-1": {ID: "channel-1", Active: true},
				// Active empty IDs are synthetic bait: the pair guards, not a
				// missing record, must deny them.
				"": {ID: "", Active: true},
			},
			memberships: map[scopeMembershipID]scopeMembership{
				scopeMembershipKey("account-1", "channel-1"): {
					PrincipalID: "account-1", ChannelID: "channel-1", Role: "owner",
				},
				scopeMembershipKey("account-2", "channel-1"): {
					PrincipalID: "account-2", ChannelID: "channel-1", Role: "viewer",
				},
				scopeMembershipKey("", "channel-1"): {
					PrincipalID: "", ChannelID: "channel-1", Role: "owner",
				},
				scopeMembershipKey("account-1", ""): {
					PrincipalID: "account-1", ChannelID: "", Role: "owner",
				},
			},
		},
	}
	f.requestLogs = map[string]string{}
	f.seenIDs = map[string]bool{}
	f.logger = slog.New(slog.NewJSONHandler(&f.logs, &slog.HandlerOptions{Level: slog.LevelDebug}))
	if next == nil {
		next = func(r *http.Request) {
			f.effects = append(f.effects, strings.TrimPrefix(r.URL.Path, scopePath))
		}
	}
	f.next = next
	return f
}

func (f *scopeFixture) serveHTTP(w http.ResponseWriter, r *http.Request) {
	id := f.correlation()
	sw := &scopeWriter{ResponseWriter: w}
	sw.Header().Set("X-Correlation-ID", id)
	sw.Header().Set("Cache-Control", "no-store")

	defer func() {
		if value := recover(); value != nil {
			// Never log the panic value or a stack: both can contain secrets.
			f.logger.Error("scope panic recovered",
				"correlation_id", id, "action", scopeAction, "realm", scopeRealm,
				"policy_version", scopePolicyVersion, "outcome", "internal_error")
			if !sw.wrote {
				f.problem(sw, http.StatusInternalServerError, "internal_error", id)
			}
		}
	}()

	f.logger.Info("scope request",
		"correlation_id", id, "action", scopeAction, "realm", scopeRealm,
		"policy_version", scopePolicyVersion)

	target := strings.TrimPrefix(r.URL.Path, scopePath)
	facts, err := f.authority.facts(scopeBearer(r), target, f.now)
	if err != nil {
		// The raw cause is intentionally not logged. A real adapter would map
		// a typed unavailable error here and keep its details out of the reply.
		f.logger.Error("scope authority unavailable",
			"correlation_id", id, "action", scopeAction, "realm", scopeRealm,
			"policy_version", scopePolicyVersion, "outcome", "authority_unavailable")
		sw.Header().Set("Retry-After", "1")
		f.problem(sw, http.StatusServiceUnavailable, "authority_unavailable", id)
		return
	}

	decision := scopeAuthorize(facts)
	f.logger.Info("scope decision",
		"correlation_id", id, "action", scopeAction, "realm", scopeRealm,
		"policy_version", scopePolicyVersion, "outcome", decision.Reason)

	if decision.Status != http.StatusNoContent {
		f.problem(sw, decision.Status, decision.Code, id)
		return
	}

	f.next(r)
	sw.WriteHeader(http.StatusNoContent)
}

func (f *scopeFixture) problem(w http.ResponseWriter, status int, code, id string) {
	w.Header().Set("Content-Type", "application/problem+json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(scopeProblem{
		Code:          code,
		Message:       scopeMessages[code],
		CorrelationID: id,
	})
}

func (f *scopeFixture) correlation() string {
	return fmt.Sprintf("scope-test-%06d", scopeCorrelationSequence.Add(1))
}

func (f *scopeFixture) call(target, token string, mutate func(*http.Request)) (*httptest.ResponseRecorder, string) {
	f.t.Helper()
	start := f.logs.Len()
	req := httptest.NewRequest(http.MethodPost, scopePath+target, strings.NewReader(`{"field":"`+scopeRequestSecret+`"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("X-Synthetic-Secret", scopeRequestSecret)
	if mutate != nil {
		mutate(req)
	}
	rec := httptest.NewRecorder()
	http.HandlerFunc(f.serveHTTP).ServeHTTP(rec, req)

	id := rec.Header().Get("X-Correlation-ID")
	if id == "" {
		f.t.Fatalf("response has no correlation id")
	}
	if f.seenIDs[id] {
		f.t.Fatalf("correlation id was reused within the fixture")
	}
	f.seenIDs[id] = true
	f.requestLogs[id] = string(f.logs.Bytes()[start:])
	return rec, id
}

func scopeBearer(r *http.Request) string {
	scheme, token, ok := strings.Cut(r.Header.Get("Authorization"), " ")
	if !ok || !strings.EqualFold(scheme, "Bearer") {
		return ""
	}
	return strings.TrimSpace(token)
}

func scopeAssertProblem(t *testing.T, rec *httptest.ResponseRecorder, status int, code string) {
	t.Helper()
	if rec.Code != status {
		t.Fatalf("status = %d, want %d", rec.Code, status)
	}
	if got := rec.Header().Get("Content-Type"); got != "application/problem+json" {
		t.Fatalf("content type %q differs from application/problem+json", scopeRedact(got))
	}
	if got := rec.Header().Get("Cache-Control"); got != "no-store" {
		t.Fatalf("Cache-Control %q differs from no-store", scopeRedact(got))
	}
	var p scopeProblem
	if err := json.Unmarshal(rec.Body.Bytes(), &p); err != nil {
		t.Fatalf("problem body is not valid JSON")
	}
	if p.Code != code {
		t.Fatalf("problem code does not match the expected fixed code")
	}
	if p.Message != scopeMessages[code] || p.CorrelationID == "" {
		t.Fatalf("problem lacks the expected fixed message or correlation")
	}
	if strings.Contains(rec.Body.String(), "role_missing") ||
		strings.Contains(rec.Body.String(), "target_out_of_scope") ||
		strings.Contains(rec.Body.String(), "realm_mismatch") ||
		strings.Contains(rec.Body.String(), "session_inactive") ||
		strings.Contains(rec.Body.String(), "channel_inactive") ||
		strings.Contains(rec.Body.String(), "channel_mismatch") ||
		strings.Contains(rec.Body.String(), "target_inactive") ||
		strings.Contains(rec.Body.String(), "membership_missing") ||
		strings.Contains(rec.Body.String(), "membership_revoked") ||
		strings.Contains(rec.Body.String(), "membership_out_of_scope") ||
		strings.Contains(rec.Body.String(), "not_author") {
		t.Fatalf("response disclosed an internal reason")
	}
}

func (f *scopeFixture) assertCorrelated(t *testing.T, rec *httptest.ResponseRecorder, id, outcome string) {
	t.Helper()
	if id == "" || rec.Header().Get("X-Correlation-ID") != id {
		t.Fatalf("X-Correlation-ID is missing or does not match the server-generated id")
	}

	var body scopeProblem
	if strings.HasPrefix(rec.Header().Get("Content-Type"), "application/problem+json") {
		if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
			t.Fatalf("problem body is not valid JSON")
		}
		if body.CorrelationID != id {
			t.Fatalf("problem correlation does not match the response header")
		}
	}

	logs, ok := f.requestLogs[id]
	if !ok || logs == "" {
		t.Fatalf("no request-scoped log slice was captured")
	}
	found := false
	lines := 0
	for _, line := range strings.Split(logs, "\n") {
		if line == "" {
			continue
		}
		lines++
		var entry map[string]any
		if err := json.Unmarshal([]byte(line), &entry); err != nil {
			t.Fatalf("request-scoped log line is not valid JSON")
		}
		if entry["correlation_id"] != id {
			t.Fatalf("request-scoped log contains another correlation id")
		}
		if entry["action"] != scopeAction || entry["realm"] != scopeRealm {
			t.Fatalf("log line does not use fixed action/realm")
		}
		if entry["policy_version"] != scopePolicyVersion {
			t.Fatalf("log line does not use the fixed policy version")
		}
		if entry["outcome"] == outcome {
			found = true
		}
	}
	if lines == 0 {
		t.Fatalf("request-scoped log slice is empty")
	}
	if !found {
		t.Fatalf("request-scoped logs lack the expected outcome")
	}
}

func (f *scopeFixture) assertNoSecrets(t *testing.T, rec *httptest.ResponseRecorder) {
	t.Helper()
	observed := rec.Body.String() + "\n" + fmt.Sprint(rec.Header()) + "\n" + f.logs.String()
	for _, secret := range scopeSecrets {
		if strings.Contains(observed, secret.value) {
			t.Fatalf("response or logs exposed the synthetic %s", secret.name)
		}
	}
}

func TestScopeRecorder(t *testing.T) {
	t.Run("valid request runs one protected operation", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-a", scopeValidToken, func(r *http.Request) {
			// These request fields must not select authority.
			r.Header.Set("X-Action", "release.commit")
			r.Header.Set("X-Realm", "service")
			r.Header.Set("X-Role", "publisher")
			r.Header.Set("X-Principal-ID", "account-2")
			q := r.URL.Query()
			q.Set("role", "publisher")
			q.Set("realm", "service")
			q.Set("action", "release.commit")
			r.URL.RawQuery = q.Encode()
		})
		if rec.Code != http.StatusNoContent {
			t.Fatalf("status = %d, want 204", rec.Code)
		}
		if got := rec.Header().Get("Cache-Control"); got != "no-store" {
			t.Fatalf("Cache-Control %q differs from no-store", scopeRedact(got))
		}
		if len(f.effects) != 1 || f.effects[0] != "submission-a" {
			t.Fatalf("unexpected protected effects")
		}
		f.assertCorrelated(t, rec, id, "allow")
		f.assertNoSecrets(t, rec)
	})

	t.Run("missing principal denies without an operation", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-a", "", nil)
		scopeAssertProblem(t, rec, http.StatusUnauthorized, "unauthenticated")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "session_missing")
		f.assertNoSecrets(t, rec)
	})

	t.Run("forged role is ignored", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-c", scopeForgedToken, func(r *http.Request) {
			r.Header.Set("X-Role", "owner")
			r.Header.Set("X-Action", scopeAction)
			r.Header.Set("X-Realm", scopeRealm)
		})
		scopeAssertProblem(t, rec, http.StatusForbidden, "forbidden")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "role_missing")
		f.assertNoSecrets(t, rec)
	})

	t.Run("wrong realm is denied", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-a", scopeRealmToken, func(r *http.Request) {
			r.Header.Set("X-Realm", scopeRealm)
		})
		scopeAssertProblem(t, rec, http.StatusForbidden, "forbidden")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "realm_mismatch")
		f.assertNoSecrets(t, rec)
	})

	t.Run("target outside the session scope is hidden", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		existing, existingID := f.call("submission-b", scopeValidToken, nil)
		unknown, unknownID := f.call("submission-does-not-exist", scopeValidToken, nil)

		scopeAssertProblem(t, existing, http.StatusNotFound, "not_found")
		scopeAssertProblem(t, unknown, http.StatusNotFound, "not_found")

		var a, b scopeProblem
		_ = json.Unmarshal(existing.Body.Bytes(), &a)
		_ = json.Unmarshal(unknown.Body.Bytes(), &b)
		if a.Code != b.Code || a.Message != b.Message {
			t.Fatalf("existing and unknown targets returned different public problem fields")
		}
		if existingID == unknownID {
			t.Fatalf("repeated out-of-scope requests reused a correlation id")
		}
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, existing, existingID, "target_out_of_scope")
		f.assertCorrelated(t, unknown, unknownID, "target_out_of_scope")
		f.assertNoSecrets(t, existing)
		f.assertNoSecrets(t, unknown)
	})

	t.Run("empty principal and author do not match", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-empty-author", scopeEmptyAuthorToken, nil)
		scopeAssertProblem(t, rec, http.StatusForbidden, "forbidden")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "not_author")
		f.assertNoSecrets(t, rec)
	})

	t.Run("empty channel IDs do not match", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-empty-channel", scopeEmptyChannelToken, nil)
		scopeAssertProblem(t, rec, http.StatusNotFound, "not_found")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "channel_mismatch")
		f.assertNoSecrets(t, rec)
	})

	t.Run("expired session is denied", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		rec, id := f.call("submission-a", scopeExpiredToken, nil)
		scopeAssertProblem(t, rec, http.StatusUnauthorized, "unauthenticated")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "session_inactive")
		f.assertNoSecrets(t, rec)
	})

	t.Run("revocation after success blocks a second operation", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		first, firstID := f.call("submission-a", scopeValidToken, nil)
		if first.Code != http.StatusNoContent || len(f.effects) != 1 {
			t.Fatalf("first request did not return 204 with one effect")
		}
		f.assertCorrelated(t, first, firstID, "allow")

		f.authority.revoke(scopeValidToken)
		second, secondID := f.call("submission-a", scopeValidToken, nil)
		scopeAssertProblem(t, second, http.StatusUnauthorized, "unauthenticated")
		if len(f.effects) != 1 {
			t.Fatalf("revocation changed the earlier protected effect")
		}
		f.assertCorrelated(t, second, secondID, "session_inactive")
		f.assertNoSecrets(t, second)
	})

	t.Run("membership revocation after success blocks a second operation", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		first, firstID := f.call("submission-a", scopeValidToken, nil)
		if first.Code != http.StatusNoContent || len(f.effects) != 1 {
			t.Fatalf("first request did not return 204 with one effect")
		}
		f.assertCorrelated(t, first, firstID, "allow")

		f.authority.revokeMembership("account-1", "channel-1")
		second, secondID := f.call("submission-a", scopeValidToken, nil)
		scopeAssertProblem(t, second, http.StatusForbidden, "forbidden")
		if len(f.effects) != 1 {
			t.Fatalf("membership revocation changed the earlier protected effect")
		}
		f.assertCorrelated(t, second, secondID, "membership_revoked")
		f.assertNoSecrets(t, second)
	})

	t.Run("suspended channel is denied", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		f.authority.suspendChannel("channel-1")
		rec, id := f.call("submission-a", scopeValidToken, nil)
		scopeAssertProblem(t, rec, http.StatusNotFound, "not_found")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "channel_inactive")
		f.assertNoSecrets(t, rec)
	})

	t.Run("unavailable authority is retryable and performs no operation", func(t *testing.T) {
		f := newScopeFixture(t, nil)
		f.authority.fail(errors.New("authority lookup failed: " + scopeAuthoritySecret))

		rec, id := f.call("submission-a", scopeValidToken, nil)
		scopeAssertProblem(t, rec, http.StatusServiceUnavailable, "authority_unavailable")
		if got := rec.Header().Get("Retry-After"); got != "1" {
			t.Fatalf("Retry-After %q differs from 1", scopeRedact(got))
		}
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "authority_unavailable")
		f.assertNoSecrets(t, rec)

		f.authority.recover()
		retry, retryID := f.call("submission-a", scopeValidToken, nil)
		if retry.Code != http.StatusNoContent || len(f.effects) != 1 {
			t.Fatalf("retry did not return 204 with one effect")
		}
		f.assertCorrelated(t, retry, retryID, "allow")
		f.assertNoSecrets(t, retry)
	})

	t.Run("panic is recovered with a correlated sanitized error", func(t *testing.T) {
		f := newScopeFixture(t, func(*http.Request) {
			panic("protected operation failed: " + scopePanicSecret)
		})
		rec, id := f.call("submission-a", scopeValidToken, nil)
		scopeAssertProblem(t, rec, http.StatusInternalServerError, "internal_error")
		if len(f.effects) != 0 {
			t.Fatalf("unexpected protected effect")
		}
		f.assertCorrelated(t, rec, id, "internal_error")
		f.assertNoSecrets(t, rec)
	})
}

// TestScopePolicyDenialBranches covers the remaining closed-by-default checks
// without adding more HTTP cases. Each case starts from facts that would allow
// the request and changes exactly one condition.
func TestScopePolicyDenialBranches(t *testing.T) {
	now := time.Date(2026, 12, 12, 12, 0, 0, 0, time.UTC)
	base := scopeFacts{
		Now: now, Action: scopeAction, Realm: scopeRealm, RequestedTarget: "submission-a",
		Session: scopeSession{
			PrincipalID: "account-1", Realm: scopeRealm,
			TargetID: "submission-a", ChannelID: "channel-1", ExpiresAt: now.Add(time.Hour),
		},
		SessionFound: true,
		Target: scopeTarget{
			ID: "submission-a", ChannelID: "channel-1", AuthorID: "account-1", Editable: true,
		},
		TargetFound:  true,
		Channel:      scopeChannel{ID: "channel-1", Active: true},
		ChannelFound: true,
		Membership: scopeMembership{
			PrincipalID: "account-1", ChannelID: "channel-1", Role: "owner",
		},
		MembershipFound: true,
	}

	cases := []struct {
		name   string
		mutate func(*scopeFacts)
		status int
		reason string
	}{
		{"action is not fixed", func(f *scopeFacts) { f.Action = "release.commit" }, 500, "action_realm_not_fixed"},
		{"realm is not fixed", func(f *scopeFacts) { f.Realm = "service" }, 500, "action_realm_not_fixed"},
		{"suspended session", func(f *scopeFacts) { f.Session.Suspended = true }, 401, "session_inactive"},
		{"revoked target", func(f *scopeFacts) { f.Target.Revoked = true }, 404, "target_inactive"},
		{"channel mismatch", func(f *scopeFacts) { f.Target.ChannelID = "channel-2" }, 404, "channel_mismatch"},
		{"suspended channel", func(f *scopeFacts) { f.Channel.Active = false }, 404, "channel_inactive"},
		{"foreign author", func(f *scopeFacts) { f.Target.AuthorID = "account-2" }, 403, "not_author"},
		{"missing membership", func(f *scopeFacts) { f.MembershipFound = false }, 403, "membership_missing"},
		{"revoked membership", func(f *scopeFacts) { f.Membership.Revoked = true }, 403, "membership_revoked"},
		{"membership is out of scope", func(f *scopeFacts) { f.Membership.ChannelID = "channel-2" }, 403, "membership_out_of_scope"},
		{"target is not editable", func(f *scopeFacts) { f.Target.Editable = false }, 409, "target_not_editable"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			facts := base
			tc.mutate(&facts)
			decision := scopeAuthorize(facts)
			if decision.Status != tc.status || decision.Reason != tc.reason || decision.Code == "" {
				t.Fatalf("decision did not return the expected status and reason")
			}
		})
	}

	if decision := scopeAuthorize(base); decision.Status != http.StatusNoContent || decision.Code != "" {
		t.Fatalf("unchanged facts did not produce the explicit allow")
	}
}

func TestScopeDiagnosticRedaction(t *testing.T) {
	for _, secret := range scopeSecrets {
		got := scopeRedact("captured:" + secret.value + ":end")
		if strings.Contains(got, secret.value) {
			t.Fatalf("diagnostic redaction left the synthetic %s visible", secret.name)
		}
		if !strings.Contains(got, "[redacted]") {
			t.Fatalf("diagnostic redaction did not mark the synthetic %s", secret.name)
		}
	}
}
