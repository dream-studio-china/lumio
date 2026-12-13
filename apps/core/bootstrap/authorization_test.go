package bootstrap

import (
	"encoding/base64"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	laravel "go.laravel.com"
	"go.laravel.com/auth"
	"go.laravel.com/config"
	"go.laravel.com/routing"
	"go.laravel.com/web"
)

const (
	authorizationTestPath = "/_test/authorization"
	authorizationAction   = "submission.edit"
	authorizationRealm    = "channel"
	authorizationTarget   = "submission-authz-1"
	authorizationChannel  = "channel-authz-1"
	authorizationCacheKey = "authorization:protected"

	authorizationOwnerID        = "principal-owner"
	authorizationViewerID       = "principal-viewer"
	authorizationForeignOwnerID = "principal-foreign-owner"
	authorizationForeignScopeID = "principal-foreign-scope"
	authorizationForeignRealmID = "principal-foreign-realm"

	authorizationOwnerToken        = "owner-token-authorized"
	authorizationViewerToken       = "viewer-token-authorized"
	authorizationForeignOwnerToken = "owner-token-not-author"
	authorizationForeignScopeToken = "owner-token-foreign-channel"
	authorizationForeignRealmToken = "owner-token-foreign-realm"
	authorizationUnknownToken      = "unknown-token-synthetic"

	authorizationClaimCanary       = "authorization-claim-canary-7f3c"
	authorizationOutageCanary      = "authorization-authority-outage-canary-2b91"
	authorizationRoleMissing       = "role_missing"
	authorizationRealmMismatch     = "realm_mismatch"
	authorizationNotAuthor         = "not_author"
	authorizationScopeMismatch     = "scope_mismatch"
	authorizationMembershipMissing = "membership_missing"
	authorizationChannelInactive   = "channel_inactive"
	authorizationTargetNotEditable = "target_not_editable"
	authorizationAuthUnavailable   = "authentication_authority_unavailable"
	authorizationUnavailableReason = "authority_unavailable"
)

// authorizationUser is the test-only user type resolved by auth.Via.
type authorizationUser struct {
	id string
}

func (u authorizationUser) AuthIdentifier() string { return u.id }
func (u authorizationUser) AuthPassword() string   { return "" }
func (u authorizationUser) AuthRememberToken() string {
	return ""
}

type authorizationMembership struct {
	realm   string
	channel string
	role    string
}

type authorizationRouteFacts struct {
	action  string
	realm   string
	target  string
	channel string
}

// authorizationAuthority is a synthetic, process-local authority. Every
// request resolves the bearer token and reads the current membership and
// channel state again; nothing in the request can supply these facts.
type authorizationAuthority struct {
	mu sync.Mutex

	tokens         map[string]string
	accounts       map[string]bool
	memberships    map[string]authorizationMembership
	channelOpen    bool
	authOutage     bool
	authzOutage    bool
	targetAuthor   string
	targetEditable bool

	authAttempts  int
	authzAttempts int
	lastReason    string
}

func newAuthorizationAuthority() *authorizationAuthority {
	return &authorizationAuthority{
		tokens: map[string]string{
			authorizationOwnerToken:        authorizationOwnerID,
			authorizationViewerToken:       authorizationViewerID,
			authorizationForeignOwnerToken: authorizationForeignOwnerID,
			authorizationForeignScopeToken: authorizationForeignScopeID,
			authorizationForeignRealmToken: authorizationForeignRealmID,
		},
		accounts: map[string]bool{
			authorizationOwnerID:        true,
			authorizationViewerID:       true,
			authorizationForeignOwnerID: true,
			authorizationForeignScopeID: true,
			authorizationForeignRealmID: true,
		},
		memberships: map[string]authorizationMembership{
			authorizationOwnerID: {
				realm: authorizationRealm, channel: authorizationChannel, role: "owner",
			},
			authorizationViewerID: {
				realm: authorizationRealm, channel: authorizationChannel, role: "viewer",
			},
			authorizationForeignOwnerID: {
				realm: authorizationRealm, channel: authorizationChannel, role: "owner",
			},
			authorizationForeignScopeID: {
				realm: authorizationRealm, channel: "channel-foreign", role: "owner",
			},
			authorizationForeignRealmID: {
				realm: "service", channel: authorizationChannel, role: "owner",
			},
		},
		channelOpen:    true,
		targetAuthor:   authorizationOwnerID,
		targetEditable: true,
	}
}

func (a *authorizationAuthority) Authenticate(r *web.Request) (*authorizationUser, error) {
	a.mu.Lock()
	defer a.mu.Unlock()

	a.authAttempts++
	if a.authOutage {
		a.lastReason = authorizationAuthUnavailable
		return nil, authorizationUnavailable{}
	}
	id, ok := a.tokens[r.BearerToken()]
	if !ok || !a.accounts[id] {
		return nil, nil
	}

	return &authorizationUser{id: id}, nil
}

func (a *authorizationAuthority) Authorize(user *authorizationUser, facts authorizationRouteFacts) error {
	a.mu.Lock()
	defer a.mu.Unlock()

	a.authzAttempts++
	a.lastReason = ""

	if a.authzOutage {
		a.lastReason = authorizationUnavailableReason
		return authorizationUnavailable{}
	}
	if user == nil || !a.accounts[user.id] {
		a.lastReason = "unauthenticated"
		return authorizationDeny(http.StatusUnauthorized)
	}
	if facts.action != authorizationAction || facts.realm != authorizationRealm ||
		facts.target != authorizationTarget || facts.channel != authorizationChannel {
		a.lastReason = authorizationScopeMismatch
		return authorizationDeny(http.StatusNotFound)
	}

	membership, ok := a.memberships[user.id]
	if !ok {
		a.lastReason = authorizationMembershipMissing
		return authorizationDeny(http.StatusForbidden)
	}
	if membership.realm != facts.realm {
		a.lastReason = authorizationRealmMismatch
		return authorizationDeny(http.StatusForbidden)
	}
	if membership.channel != facts.channel {
		a.lastReason = authorizationScopeMismatch
		return authorizationDeny(http.StatusForbidden)
	}
	if !a.channelOpen {
		a.lastReason = authorizationChannelInactive
		return authorizationDeny(http.StatusNotFound)
	}
	if membership.role != "owner" && membership.role != "editor" {
		a.lastReason = authorizationRoleMissing
		return authorizationDeny(http.StatusForbidden)
	}
	if user.id != a.targetAuthor {
		a.lastReason = authorizationNotAuthor
		return authorizationDeny(http.StatusForbidden)
	}
	if !a.targetEditable {
		a.lastReason = authorizationTargetNotEditable
		return authorizationDeny(http.StatusConflict)
	}

	a.lastReason = "allow"
	return nil
}

func (a *authorizationAuthority) revokeMembership(id string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	delete(a.memberships, id)
}

func (a *authorizationAuthority) restoreMembership(id string, membership authorizationMembership) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.memberships[id] = membership
}

func (a *authorizationAuthority) setChannelOpen(open bool) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.channelOpen = open
}

func (a *authorizationAuthority) setTargetAuthor(id string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.targetAuthor = id
}

func (a *authorizationAuthority) setTargetEditable(editable bool) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.targetEditable = editable
}

func (a *authorizationAuthority) setAuthenticationOutage(outage bool) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.authOutage = outage
}

func (a *authorizationAuthority) setAuthorizationOutage(outage bool) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.authzOutage = outage
}

func (a *authorizationAuthority) counts() (auth, authz int, reason string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.authAttempts, a.authzAttempts, a.lastReason
}

// authorizationEffects models the protected work with test-only counters and
// an in-process map. It touches no framework cache, key service, storage,
// provider or listener; the checks prove that denied requests never enter the
// handler that would change it.
type authorizationEffects struct {
	mu sync.Mutex

	cache map[string]string

	entries     atomic.Int64
	cacheReads  atomic.Int64
	cacheWrites atomic.Int64
	keyAccesses atomic.Int64
	writes      atomic.Int64
}

func newAuthorizationEffects() *authorizationEffects {
	return &authorizationEffects{cache: make(map[string]string)}
}

func (e *authorizationEffects) handler() web.Handler {
	return func(r *web.Request) *web.Response {
		e.entries.Add(1)

		e.mu.Lock()
		_, _ = e.cache[authorizationCacheKey]
		e.cacheReads.Add(1)
		e.cache[authorizationCacheKey] = "protected"
		e.cacheWrites.Add(1)
		e.keyAccesses.Add(1)
		e.writes.Add(1)
		e.mu.Unlock()

		return web.NoContent()
	}
}

type authorizationMiddleware struct {
	authority *authorizationAuthority
}

func (m authorizationMiddleware) Handle(r *web.Request, next web.Next) *web.Response {
	user := auth.User[authorizationUser](r.Context())
	facts := authorizationRouteFacts{
		action:  authorizationAction,
		realm:   authorizationRealm,
		target:  authorizationTarget,
		channel: authorizationChannel,
	}
	if err := m.authority.Authorize(user, facts); err != nil {
		return web.Fail(err)
	}
	return next(r)
}

// authorizationUnavailable carries no visitor-facing detail. It is a 5xx
// fault, so the framework may log it to the configured logger; the test
// application discards every log record.
type authorizationUnavailable struct{}

func (authorizationUnavailable) Error() string   { return authorizationOutageCanary }
func (authorizationUnavailable) StatusCode() int { return http.StatusServiceUnavailable }

func authorizationDeny(status int) error {
	return &web.Error{Status: status}
}

func authorizationKey(seed byte) string {
	raw := make([]byte, 32)
	for i := range raw {
		raw[i] = seed + byte(i)
	}
	return "base64:" + base64.StdEncoding.EncodeToString(raw)
}

func newAuthorizationApp(t *testing.T, authority *authorizationAuthority, effects *authorizationEffects) *laravel.App {
	t.Helper()

	key := authorizationKey(53)
	env := config.NewEnv(map[string]string{"APP_KEY": key})
	app, err := laravel.New(laravel.Options{
		Config: healthConfig(env),
		Env:    env,
		// The health entry point also owns all logging. This test checks
		// responses and test-local effects, not a log pipeline.
		Logger: slog.New(slog.DiscardHandler),
		Routes: laravel.Routes{
			Bare: func(route *routing.Router, _ *config.Config) {
				route.Get(authorizationTestPath, effects.handler()).
					Middleware(
						auth.Via[authorizationUser](authority.Authenticate),
						authorizationMiddleware{authority: authority},
					)
			},
		},
	})
	if err != nil {
		t.Fatal("authorization test application initialization failed")
	}
	t.Cleanup(func() {
		if err := app.Close(); err != nil {
			t.Error("authorization test application close failed")
		}
	})

	routes := app.Routes()
	if len(routes) != 1 || routes[0].URI != authorizationTestPath {
		t.Fatalf("authorization test application registered %d unexpected routes", len(routes))
	}

	return app
}

// authorizationRequest carries conflicting authority claims on every request.
// The route facts, target author and editable state come from the synthetic
// authority, never from these headers or the query string.
func authorizationRequest(t *testing.T, app *laravel.App, token, authorClaim string) *httptest.ResponseRecorder {
	t.Helper()

	req := httptest.NewRequest(
		http.MethodGet,
		authorizationTestPath+"?action=publication.withdraw&realm=service&target=spoofed-target&channel=spoofed-channel&editable=true&state=editable",
		nil,
	)
	req.Host = "localhost"
	req.Header.Set("Accept", "application/json")
	req.Header.Set("X-Action", "publication.withdraw")
	req.Header.Set("X-Realm", "service")
	req.Header.Set("X-Target", "spoofed-target")
	req.Header.Set("X-Channel", "spoofed-channel")
	req.Header.Set("X-Editable", "true")
	req.Header.Set("X-Target-State", "editable")
	req.Header.Set("X-Role", "owner")
	req.Header.Set("X-Principal-ID", authorizationForeignOwnerID)
	req.Header.Set("X-Author", authorClaim)
	req.Header.Set("X-Policy-Version", authorizationClaimCanary)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}

	rec := httptest.NewRecorder()
	app.ServeHTTP(rec, req)
	return rec
}

type authorizationSnapshot struct {
	entries       int64
	cacheReads    int64
	cacheWrites   int64
	keyAccesses   int64
	writes        int64
	authAttempts  int
	authzAttempts int
	reason        string
}

func (a *authorizationAuthority) snapshot(effects *authorizationEffects) authorizationSnapshot {
	auth, authz, reason := a.counts()
	return authorizationSnapshot{
		entries:       effects.entries.Load(),
		cacheReads:    effects.cacheReads.Load(),
		cacheWrites:   effects.cacheWrites.Load(),
		keyAccesses:   effects.keyAccesses.Load(),
		writes:        effects.writes.Load(),
		authAttempts:  auth,
		authzAttempts: authz,
		reason:        reason,
	}
}

func authorizationAssertNoEffects(t *testing.T, before, after authorizationSnapshot) {
	t.Helper()
	if after.entries != before.entries ||
		after.cacheReads != before.cacheReads ||
		after.cacheWrites != before.cacheWrites ||
		after.keyAccesses != before.keyAccesses ||
		after.writes != before.writes {
		t.Fatal("denied request changed protected entries, cache, key access or writes")
	}
}

func authorizationAssertEffects(t *testing.T, before, after authorizationSnapshot) {
	t.Helper()
	for name, got := range map[string][2]int64{
		"entries":          {before.entries, after.entries},
		"cache reads":      {before.cacheReads, after.cacheReads},
		"cache writes":     {before.cacheWrites, after.cacheWrites},
		"key accesses":     {before.keyAccesses, after.keyAccesses},
		"protected writes": {before.writes, after.writes},
	} {
		if delta := got[1] - got[0]; delta != 1 {
			t.Fatalf("%s delta = %d, want 1", name, delta)
		}
	}
}

func authorizationAssertNoLeak(t *testing.T, rec *httptest.ResponseRecorder) {
	t.Helper()

	var output strings.Builder
	output.WriteString(rec.Body.String())
	for name, values := range rec.Header() {
		output.WriteString(name)
		output.WriteString(strings.Join(values, " "))
	}
	for i, marker := range []string{
		authorizationOwnerToken,
		authorizationViewerToken,
		authorizationForeignOwnerToken,
		authorizationForeignScopeToken,
		authorizationForeignRealmToken,
		authorizationUnknownToken,
		authorizationOwnerID,
		authorizationForeignOwnerID,
		authorizationClaimCanary,
		authorizationOutageCanary,
		authorizationRoleMissing,
		authorizationRealmMismatch,
		authorizationNotAuthor,
		authorizationScopeMismatch,
		authorizationMembershipMissing,
		authorizationChannelInactive,
		authorizationTargetNotEditable,
		authorizationAuthUnavailable,
		authorizationUnavailableReason,
		"panic:",
		"goroutine",
	} {
		if strings.Contains(output.String(), marker) {
			t.Fatalf("authorization response leaked marker %d", i)
		}
	}
}

func authorizationAssertAllowed(t *testing.T, before, after authorizationSnapshot, rec *httptest.ResponseRecorder) {
	t.Helper()
	if rec.Code != http.StatusNoContent {
		t.Fatalf("allowed request status = %d, want 204", rec.Code)
	}
	if rec.Body.Len() != 0 {
		t.Fatal("allowed request returned a body")
	}
	if after.reason != "allow" {
		t.Fatalf("authorization reason = %q, want allow", after.reason)
	}
	if after.authAttempts-before.authAttempts != 1 || after.authzAttempts-before.authzAttempts != 1 {
		t.Fatal("allowed request did not perform fresh authority lookups")
	}
	authorizationAssertEffects(t, before, after)
	authorizationAssertNoLeak(t, rec)
}

func authorizationAssertDenied(t *testing.T, before, after authorizationSnapshot, rec *httptest.ResponseRecorder, status, authzTries int, reason string) {
	t.Helper()
	if rec.Code != status {
		t.Fatalf("denied request status = %d, want %d", rec.Code, status)
	}
	authorizationAssertNoEffects(t, before, after)
	if got := after.authAttempts - before.authAttempts; got != 1 {
		t.Fatalf("authority authentication lookups = %d, want 1", got)
	}
	if got := after.authzAttempts - before.authzAttempts; got != authzTries {
		t.Fatalf("authority authorization lookups = %d, want %d", got, authzTries)
	}
	if reason != "" && after.reason != reason {
		t.Fatalf("authorization reason = %q, want %q", after.reason, reason)
	}
	authorizationAssertNoLeak(t, rec)
}

func TestAuthorizationKernelFailsClosed(t *testing.T) {
	authority := newAuthorizationAuthority()
	effects := newAuthorizationEffects()
	app := newAuthorizationApp(t, authority, effects)

	// Positive control: the token belongs to the target author, but the request
	// claims a foreign author. The allow comes from the synthetic authority,
	// not the X-Author header.
	before := authority.snapshot(effects)
	rec := authorizationRequest(t, app, authorizationOwnerToken, authorizationForeignOwnerID)
	after := authority.snapshot(effects)
	authorizationAssertAllowed(t, before, after, rec)

	// Editable is an authoritative guard, not a request claim. The same
	// owner credential is denied with 409 while the stored target is not
	// editable and succeeds after the state returns to editable.
	authority.setTargetEditable(false)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertDenied(t, before, after, rec, http.StatusConflict, 1, authorizationTargetNotEditable)

	authority.setTargetEditable(true)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertAllowed(t, before, after, rec)

	// The role, channel and realm cases keep the authoritative target author
	// equal to the acting principal, so only the named guard differs.
	denials := []struct {
		name         string
		token        string
		authorClaim  string
		targetAuthor string
		status       int
		authzTries   int
		reason       string
	}{
		{name: "missing credentials", authorClaim: authorizationOwnerID, targetAuthor: authorizationOwnerID, status: http.StatusUnauthorized},
		{name: "invalid credentials", token: authorizationUnknownToken, authorClaim: authorizationOwnerID, targetAuthor: authorizationOwnerID, status: http.StatusUnauthorized},
		{name: "wrong role", token: authorizationViewerToken, authorClaim: authorizationOwnerID, targetAuthor: authorizationViewerID, status: http.StatusForbidden, authzTries: 1, reason: authorizationRoleMissing},
		{name: "wrong owner", token: authorizationForeignOwnerToken, authorClaim: authorizationOwnerID, targetAuthor: authorizationOwnerID, status: http.StatusForbidden, authzTries: 1, reason: authorizationNotAuthor},
		{name: "wrong channel", token: authorizationForeignScopeToken, authorClaim: authorizationOwnerID, targetAuthor: authorizationForeignScopeID, status: http.StatusForbidden, authzTries: 1, reason: authorizationScopeMismatch},
		{name: "wrong realm", token: authorizationForeignRealmToken, authorClaim: authorizationOwnerID, targetAuthor: authorizationForeignRealmID, status: http.StatusForbidden, authzTries: 1, reason: authorizationRealmMismatch},
	}
	for _, tc := range denials {
		t.Run(tc.name, func(t *testing.T) {
			authority.setTargetAuthor(tc.targetAuthor)
			defer authority.setTargetAuthor(authorizationOwnerID)

			before := authority.snapshot(effects)
			rec := authorizationRequest(t, app, tc.token, tc.authorClaim)
			after := authority.snapshot(effects)
			authorizationAssertDenied(t, before, after, rec, tc.status, tc.authzTries, tc.reason)
		})
	}

	// The same credential already allowed above must be denied immediately
	// after its membership is revoked. The authority is consulted again.
	authority.revokeMembership(authorizationOwnerID)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertDenied(t, before, after, rec, http.StatusForbidden, 1, authorizationMembershipMissing)

	// Restore the membership, then suspend the channel. The same credential
	// must fail on the changed channel state rather than a stale decision.
	authority.restoreMembership(authorizationOwnerID, authorizationMembership{
		realm: authorizationRealm, channel: authorizationChannel, role: "owner",
	})
	authority.setChannelOpen(false)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertDenied(t, before, after, rec, http.StatusNotFound, 1, authorizationChannelInactive)
	authority.setChannelOpen(true)

	// Authentication authority failure: the credential cannot be resolved, so
	// authorization is never consulted and nothing protected runs. Retrying
	// the same credential after recovery succeeds.
	authority.setAuthenticationOutage(true)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertDenied(t, before, after, rec, http.StatusServiceUnavailable, 0, authorizationAuthUnavailable)

	authority.setAuthenticationOutage(false)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertAllowed(t, before, after, rec)

	// Authorization authority failure is a separate outage. It runs after
	// authentication, still fails closed, and permits a safe retry.
	authority.setAuthorizationOutage(true)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertDenied(t, before, after, rec, http.StatusServiceUnavailable, 1, authorizationUnavailableReason)

	authority.setAuthorizationOutage(false)
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertAllowed(t, before, after, rec)

	// Editor is an allowed role for submission.edit. Reuse the existing
	// owner token, authoritative author, editable target and assertions.
	authority.restoreMembership(authorizationOwnerID, authorizationMembership{
		realm: authorizationRealm, channel: authorizationChannel, role: "editor",
	})
	before = authority.snapshot(effects)
	rec = authorizationRequest(t, app, authorizationOwnerToken, authorizationOwnerID)
	after = authority.snapshot(effects)
	authorizationAssertAllowed(t, before, after, rec)
}
